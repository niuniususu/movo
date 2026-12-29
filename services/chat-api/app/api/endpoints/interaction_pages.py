"""Agent-bound interaction pages + persistent Job Hub / job artifacts router.

Interaction pages are self-contained HTML documents bound to a published
business agent (``business_agents.pages`` -> frozen into the version snapshot).
The chat UI loads a page into the right-hand drawer, fills its placeholders
from the server-side interaction record and posts the user's submission back
into the conversation as a normal user message.

Job Hub (persistent): the authoritative state lives in Mongo ``movo_jobs``;
Redis pub/sub (``movo:job:<jobId>``) fans ``JobState`` snapshots out to SSE
subscribers, with a ~1.5s Mongo re-read as the fallback (also the only source
when Redis is unavailable).  Job result images are persisted as conversation
artifacts (``movo_job_artifacts`` + local object storage).  Push tokens are
only stored as sha256 hashes and are never returned to the browser.
"""
from __future__ import annotations

import logging
import re
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import StreamingResponse

from app.api.principal import ApiPrincipal, require_api_principal
from app.business_agents import conversation_agent, load_published_agent
from app.core.db import get_db
from app.movo_ui.service import normalize_page_actions

logger = logging.getLogger(__name__)

router = APIRouter(tags=["interaction-pages"])

PAGE_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{1,47}$")
MIN_TTL_SECONDS = 5
MAX_TTL_SECONDS = 86400


def _page_meta(page: dict[str, Any]) -> dict[str, Any]:
    # T-0099: ``kind`` = "component" for custom HTML components, else "form".
    # Components default to inline presentation; form pages keep drawer.
    kind = "component" if page.get("kind") == "component" else "form"
    display = page.get("display")
    if display not in ("inline", "drawer"):
        display = "inline" if kind == "component" else "drawer"
    meta: dict[str, Any] = {
        "id": str(page.get("id") or ""),
        "title": str(page.get("title") or ""),
        "description": str(page.get("description") or ""),
        "kind": kind,
        # T-0097: where the page is presented — `inline` renders in the message
        # stream, everything else keeps the right-side drawer. Form pages default
        # to drawer so existing agents keep their behaviour.
        "display": display,
    }
    schema = page.get("schema")
    if isinstance(schema, dict):
        meta["schema"] = schema
    ttl = page.get("ttlSeconds")
    if isinstance(ttl, int) and not isinstance(ttl, bool) and MIN_TTL_SECONDS <= ttl <= MAX_TTL_SECONDS:
        meta["ttlSeconds"] = ttl
    if kind == "component":
        actions = normalize_page_actions(page.get("actions"))
        if actions:
            meta["actions"] = actions
    return meta


def _flows_of(agent: dict[str, Any]) -> list[dict[str, Any]]:
    flows = agent.get("flows")
    if not isinstance(flows, list):
        return []
    return [flow for flow in flows if isinstance(flow, dict)]


async def _resolve_agent_candidates(principal: ApiPrincipal, session_id: str, agent_key: str) -> list[dict[str, Any]]:
    """Resolve pages from the current published agent, then the conversation's bound version.

    Old messages replay with their original pageId. Re-publishing an agent can
    drop pages that the conversation was created with, so a historical session
    must still find them in the version snapshot it was bound to.
    """
    main_id = principal.main_id
    key = str(agent_key or "").strip()
    binding: dict[str, Any] | None = None
    if session_id:
        try:
            binding = await conversation_agent(main_id, session_id)
        except Exception:  # pragma: no cover - defensive for non-mongo tests
            binding = None
        if binding and binding.get("agent_key"):
            key = str(binding["agent_key"])
    if not key:
        return []
    candidates: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    try:
        current = await load_published_agent(main_id, key)
    except Exception:  # pragma: no cover
        current = None
    if current:
        candidates.append(current)
    agent_id = str((binding or {}).get("agent_id") or "").strip()
    try:
        version = int((binding or {}).get("agent_version") or 0)
    except (TypeError, ValueError):
        version = 0
    current_version = int((current or {}).get("published_version") or 0)
    if agent_id and version > 0 and version != current_version:
        try:
            row = await get_db()["business_agent_versions"].find_one({
                "main_id": main_id, "agent_id": agent_id, "version": version,
            })
        except Exception:  # pragma: no cover
            row = None
        snapshot = row.get("snapshot") if isinstance(row, dict) else None
        if isinstance(snapshot, dict):
            historical = dict(snapshot)
            historical["key"] = key
            historical["published_version"] = version
            candidates.append(historical)
    return candidates


async def _resolve_agent(principal: ApiPrincipal, session_id: str, agent_key: str) -> dict[str, Any] | None:
    candidates = await _resolve_agent_candidates(principal, session_id, agent_key)
    return candidates[0] if candidates else None


@router.get("/interaction-pages")
async def list_interaction_pages(
    sessionId: str = Query(default=""),
    agentKey: str = Query(default=""),
    principal: ApiPrincipal = Depends(require_api_principal),
) -> dict[str, Any]:
    agents = await _resolve_agent_candidates(principal, sessionId.strip(), agentKey)
    if not agents:
        return {"pages": [], "agentKey": "", "flows": []}
    # Current pages first, then pages that only exist in the bound historical
    # version (so old interaction entries keep working after a re-publish).
    seen: set[str] = set()
    pages: list[dict[str, Any]] = []
    for agent in agents:
        for page in agent.get("pages") or []:
            if not isinstance(page, dict) or not page.get("id"):
                continue
            page_id = str(page.get("id"))
            if page_id in seen:
                continue
            seen.add(page_id)
            pages.append(_page_meta(page))
    return {
        "agentKey": str(agents[0].get("key") or ""),
        "pages": pages,
        "flows": _flows_of(agents[0]),
    }


@router.get("/interaction-pages/{page_id}")
async def get_interaction_page(
    page_id: str,
    sessionId: str = Query(default=""),
    agentKey: str = Query(default=""),
    principal: ApiPrincipal = Depends(require_api_principal),
) -> dict[str, Any]:
    if not PAGE_ID_RE.match(page_id):
        raise HTTPException(status_code=404, detail={"code": "interaction_page_not_found", "message": "interaction page not found"})
    agents = await _resolve_agent_candidates(principal, sessionId.strip(), agentKey)
    if not agents:
        raise HTTPException(status_code=404, detail={"code": "interaction_page_not_found", "message": "interaction page not found"})
    for agent in agents:
        page = next((p for p in (agent.get("pages") or []) if isinstance(p, dict) and str(p.get("id") or "") == page_id), None)
        if page is not None:
            return {
                "page": {**_page_meta(page), "html": str(page.get("html") or "")},
                "agentKey": str(agent.get("key") or ""),
                "version": int(agent.get("published_version") or 0),
                "flows": _flows_of(agent),
            }
    raise HTTPException(status_code=404, detail={"code": "interaction_page_not_found", "message": "interaction page not found"})


# --------------------------------------------------------------------------
# Job Hub (persistent: Mongo authoritative + Redis pub/sub fan-out)
# --------------------------------------------------------------------------

def _http_error(exc: Any) -> HTTPException:
    return HTTPException(
        status_code=int(getattr(exc, "status_code", 400) or 400),
        detail={
            "code": str(getattr(exc, "code", "job_error") or "job_error"),
            "message": str(getattr(exc, "message", "") or getattr(exc, "code", "job error")),
        },
    )


def _job_hub():
    # Lazy import: keeps this router importable even while the movo_ui package
    # (owned by the interactions workstream) is still being assembled.
    from app.movo_ui import jobs as job_hub

    return job_hub


def _artifact_hub():
    from app.movo_ui import artifacts as artifact_hub

    return artifact_hub


@router.post("/jobs/{job_id}/register")
async def register_job(
    job_id: str,
    payload: dict[str, Any],
    principal: ApiPrincipal = Depends(require_api_principal),
) -> dict[str, Any]:
    """Legacy (v1) browser registration; new flows register server-side from the directive."""
    job_hub = _job_hub()
    try:
        return await job_hub.register_job_legacy(
            principal.main_id, principal.user_id, job_id, payload if isinstance(payload, dict) else {}
        )
    except job_hub.JobError as exc:
        raise _http_error(exc)


@router.post("/jobs/{job_id}/progress")
async def push_job_progress(
    job_id: str,
    payload: dict[str, Any],
    x_movo_job_token: str = Header(default="", alias="x-movo-job-token"),
) -> dict[str, Any]:
    """Target applications push progress/result updates (token checked against the stored hash)."""
    job_hub = _job_hub()
    try:
        return await job_hub.apply_job_progress(job_id, x_movo_job_token, payload)
    except job_hub.JobError as exc:
        raise _http_error(exc)


@router.get("/jobs/{job_id}")
async def get_job(
    job_id: str,
    principal: ApiPrincipal = Depends(require_api_principal),
) -> dict[str, Any]:
    job_hub = _job_hub()
    doc = await job_hub.get_job_doc(job_id)
    if doc is None or not job_hub.job_visible(doc, principal):
        raise HTTPException(status_code=404, detail={"code": "job_not_found", "message": "job not found"})
    return {"job": await job_hub.job_state_from_doc(doc)}


@router.get("/jobs/{job_id}/preview")
async def get_job_preview(
    job_id: str,
    principal: ApiPrincipal = Depends(require_api_principal),
) -> dict[str, Any]:
    """The in-progress HTML draft of a progressive job (same visibility as the job).

    Returns 404 ``preview_not_ready`` until the target application has pushed
    the first structured outline; the job itself is still ``running``.
    """
    job_hub = _job_hub()
    doc = await job_hub.get_job_doc(job_id)
    if doc is None or not job_hub.job_visible(doc, principal):
        raise HTTPException(status_code=404, detail={"code": "job_not_found", "message": "job not found"})
    preview = job_hub.job_preview_from_doc(doc)
    if preview is None:
        raise HTTPException(status_code=404, detail={"code": "preview_not_ready", "message": "preview not ready"})
    return {"preview": preview}


@router.get("/jobs/{job_id}/events")
async def job_events(
    job_id: str,
    principal: ApiPrincipal = Depends(require_api_principal),
) -> StreamingResponse:
    job_hub = _job_hub()
    doc = await job_hub.get_job_doc(job_id)
    if doc is None or not job_hub.job_visible(doc, principal):
        raise HTTPException(status_code=404, detail={"code": "job_not_found", "message": "job not found"})
    initial_state = await job_hub.job_state_from_doc(doc)
    return StreamingResponse(
        job_hub.job_event_stream(job_id, initial_state),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )


# --------------------------------------------------------------------------
# Job artifacts (durable conversation outputs)
# --------------------------------------------------------------------------

@router.get("/job-artifacts")
async def list_job_artifacts(
    sessionId: str = Query(default=""),
    limit: int = Query(default=100, ge=1, le=200),
    principal: ApiPrincipal = Depends(require_api_principal),
) -> dict[str, Any]:
    artifact_hub = _artifact_hub()
    user_id = principal.user_id if principal.kind == "end_user" else None
    items = await artifact_hub.list_artifacts(
        principal.main_id, sessionId.strip(), user_id=user_id, limit=limit
    )
    return {"items": items}


@router.get("/job-artifacts/{artifact_id}")
async def get_job_artifact(
    artifact_id: str,
    principal: ApiPrincipal = Depends(require_api_principal),
) -> dict[str, Any]:
    artifact_hub = _artifact_hub()
    user_id = principal.user_id if principal.kind == "end_user" else None
    doc = await artifact_hub.get_artifact_doc(artifact_id, principal.main_id, user_id=user_id)
    if doc is None:
        raise HTTPException(status_code=404, detail={"code": "artifact_not_found", "message": "artifact not found"})
    return {"artifact": artifact_hub.artifact_public(doc)}
