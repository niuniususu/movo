"""Agent-bound interaction pages + in-process job progress hub (base version).

Interaction pages are self-contained HTML documents bound to a published
business agent (``business_agents.pages`` -> frozen into the version snapshot).
The chat UI loads a page into the right-hand drawer, fills its placeholders
from a tool result and posts the user's submission back into the conversation
as a normal user message.

Job progress hub: the target application registers a render job (jobId +
job-scoped push token) and pushes progress/result updates.  The browser
subscribes through SSE and updates the same progress card in place.  This is
an in-process MVP: state is not persisted and is not shared across replicas.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import re
import time
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import StreamingResponse

from app.api.principal import ApiPrincipal, require_api_principal
from app.business_agents import conversation_agent, load_published_agent

router = APIRouter(tags=["interaction-pages"])

PAGE_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{1,47}$")
MAX_PUSH_TOKEN = 256
MAX_JOB_TEXT = 2000
MAX_IMAGE_URL = 4_000_000  # data: URIs for MOCK previews


def _page_meta(page: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(page.get("id") or ""),
        "title": str(page.get("title") or ""),
        "description": str(page.get("description") or ""),
    }


async def _resolve_agent(principal: ApiPrincipal, session_id: str, agent_key: str) -> dict[str, Any] | None:
    main_id = principal.main_id
    key = str(agent_key or "").strip()
    if session_id:
        try:
            binding = await conversation_agent(main_id, session_id)
        except Exception:  # pragma: no cover - defensive for non-mongo tests
            binding = None
        if binding and binding.get("agent_key"):
            key = str(binding["agent_key"])
    if not key:
        return None
    try:
        return await load_published_agent(main_id, key)
    except Exception:  # pragma: no cover
        return None


@router.get("/interaction-pages")
async def list_interaction_pages(
    sessionId: str = Query(default=""),
    agentKey: str = Query(default=""),
    principal: ApiPrincipal = Depends(require_api_principal),
) -> dict[str, Any]:
    agent = await _resolve_agent(principal, sessionId.strip(), agentKey)
    if not agent:
        return {"pages": [], "agentKey": ""}
    pages = [_page_meta(p) for p in (agent.get("pages") or []) if isinstance(p, dict) and p.get("id")]
    return {"agentKey": str(agent.get("key") or ""), "pages": pages}


@router.get("/interaction-pages/{page_id}")
async def get_interaction_page(
    page_id: str,
    sessionId: str = Query(default=""),
    agentKey: str = Query(default=""),
    principal: ApiPrincipal = Depends(require_api_principal),
) -> dict[str, Any]:
    if not PAGE_ID_RE.match(page_id):
        raise HTTPException(status_code=404, detail="interaction_page_not_found")
    agent = await _resolve_agent(principal, sessionId.strip(), agentKey)
    if not agent:
        raise HTTPException(status_code=404, detail="interaction_page_not_found")
    page = next((p for p in (agent.get("pages") or []) if isinstance(p, dict) and str(p.get("id") or "") == page_id), None)
    if page is None:
        raise HTTPException(status_code=404, detail="interaction_page_not_found")
    return {"page": {**_page_meta(page), "html": str(page.get("html") or "")},
            "agentKey": str(agent.get("key") or ""),
            "version": int(agent.get("published_version") or 0)}


# --------------------------------------------------------------------------
# Job progress hub (in-process MVP)
# --------------------------------------------------------------------------

class _JobEntry:
    __slots__ = ("main_id", "user_id", "session_id", "push_token", "state", "seq", "subscribers", "closed")

    def __init__(self, main_id: str, user_id: str, session_id: str, push_token: str) -> None:
        self.main_id = main_id
        self.user_id = user_id
        self.session_id = session_id
        self.push_token = push_token
        self.seq = 0
        self.closed = False
        self.subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self.state: dict[str, Any] = {
            "jobId": "", "status": "queued", "percent": 0, "stage": "", "title": "",
            "imageUrl": None, "detail": None, "seq": 0, "updatedAt": int(time.time() * 1000),
        }


_jobs: dict[str, _JobEntry] = {}


def _broadcast(entry: _JobEntry) -> None:
    payload = json.loads(json.dumps(entry.state))
    for queue in list(entry.subscribers):
        try:
            queue.put_nowait(payload)
        except asyncio.QueueFull:  # pragma: no cover
            pass


TERMINAL_STATUSES = {"done", "failed", "cancelled"}


@router.post("/jobs/{job_id}/register")
async def register_job(
    job_id: str,
    payload: dict[str, Any],
    principal: ApiPrincipal = Depends(require_api_principal),
) -> dict[str, Any]:
    """Bind a target-application job to this user/session with a job-scoped push token."""
    if not re.match(r"^[A-Za-z0-9_.:-]{4,128}$", job_id):
        raise HTTPException(status_code=400, detail="invalid_job_id")
    push_token = str(payload.get("pushToken") or "").strip()
    if not push_token or len(push_token) > MAX_PUSH_TOKEN:
        raise HTTPException(status_code=400, detail="invalid_push_token")
    session_id = str(payload.get("sessionId") or "").strip()[:128]
    existing = _jobs.get(job_id)
    if existing is not None and (existing.main_id != principal.main_id or existing.user_id != principal.user_id):
        raise HTTPException(status_code=409, detail="job_id_conflict")
    entry = existing or _JobEntry(principal.main_id, principal.user_id, session_id, push_token)
    if existing is None:
        _jobs[job_id] = entry
    entry.state["jobId"] = job_id
    _broadcast(entry)
    return {"ok": True, "jobId": job_id}


def _validate_progress(payload: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    status = str(payload.get("status") or "").strip()
    if status:
        if status not in {"queued", "running", "rendering", "done", "failed", "cancelled"}:
            raise HTTPException(status_code=400, detail="invalid_job_status")
        out["status"] = status
    for name in ("stage", "title", "detail"):
        value = payload.get(name)
        if value is not None:
            text = str(value)
            if len(text) > MAX_JOB_TEXT:
                raise HTTPException(status_code=400, detail=f"{name}_too_long")
            out[name] = text
    percent = payload.get("percent")
    if percent is not None:
        try:
            number = float(percent)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="invalid_percent")
        out["percent"] = max(0.0, min(100.0, number))
    image = payload.get("imageUrl")
    if image is not None:
        text = str(image)
        if len(text) > MAX_IMAGE_URL:
            raise HTTPException(status_code=400, detail="imageUrl_too_long")
        if not (text.startswith("data:image/") or text.startswith("https://") or text.startswith("http://")):
            raise HTTPException(status_code=400, detail="invalid_imageUrl")
        out["imageUrl"] = text
    return out


@router.post("/jobs/{job_id}/progress")
async def push_job_progress(
    job_id: str,
    payload: dict[str, Any],
    x_movo_job_token: str = Header(default=""),
) -> dict[str, Any]:
    """Target applications push progress/result updates for a registered job."""
    entry = _jobs.get(job_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="job_not_registered")
    if not x_movo_job_token or not hmac.compare_digest(x_movo_job_token, entry.push_token):
        raise HTTPException(status_code=403, detail="job_token_invalid")
    update = _validate_progress(payload)
    entry.state.update(update)
    if "status" not in update:
        if entry.state.get("percent", 0) >= 100:
            entry.state["status"] = "done"
        elif entry.state.get("status") in {"queued", ""}:
            entry.state["status"] = "running"
    entry.seq += 1
    entry.state["seq"] = entry.seq
    entry.state["updatedAt"] = int(time.time() * 1000)
    if entry.state["status"] in TERMINAL_STATUSES:
        entry.closed = True
    _broadcast(entry)
    return {"ok": True, "jobId": job_id, "seq": entry.seq}


async def _job_events(job_id: str, entry: _JobEntry):
    queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=32)
    entry.subscribers.add(queue)
    try:
        yield f"event: state\ndata: {json.dumps(entry.state, ensure_ascii=False)}\n\n"
        if entry.closed:
            return
        while True:
            try:
                state = await asyncio.wait_for(queue.get(), timeout=15.0)
            except asyncio.TimeoutError:
                yield ": ping\n\n"
                continue
            yield f"event: state\ndata: {json.dumps(state, ensure_ascii=False)}\n\n"
            if state.get("status") in TERMINAL_STATUSES:
                return
    finally:
        entry.subscribers.discard(queue)


@router.get("/jobs/{job_id}/events")
async def job_events(
    job_id: str,
    principal: ApiPrincipal = Depends(require_api_principal),
) -> StreamingResponse:
    entry = _jobs.get(job_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="job_not_found")
    if entry.main_id != principal.main_id or (principal.kind == "end_user" and entry.user_id != principal.user_id):
        raise HTTPException(status_code=404, detail="job_not_found")
    return StreamingResponse(
        _job_events(job_id, entry),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )
