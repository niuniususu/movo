"""REST API for ``movo.ui`` v2 interactions, payloads and the protocol manifest.

Contract: t95-design §4.1.  Every error is ``HTTPException(status, detail={code,
message})``; scope is enforced through ``require_api_principal`` (``main_id``
always, plus ``user_id`` for end-user principals).

Submitting never starts a turn here: the response carries ``continuation.text``
which the browser posts through the existing ``/api/chat/completions`` endpoint.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.principal import ApiPrincipal, require_api_principal
from app.movo_ui import interactions
from app.movo_ui import runs as movo_runs
from app.movo_ui.interactions import ERROR_CODES
from app.movo_ui.protocol import (
    MAX_TTL_SECONDS,
    MIN_TTL_SECONDS,
    PAGE_ID_RE,
    compact_json,
    protocol_info,
)
from app.movo_ui.service import (
    agent_flows,
    agent_identity,
    find_page,
    page_public_meta,
    resolve_agent_for_scope,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["interactions"])

MAX_VALUES_CHARS = 64_000
MAX_LABEL_ITEMS = 500


def _fail(status_code: int, code: str, message: str, **extra: Any) -> HTTPException:
    detail: dict[str, Any] = {"code": code, "message": message}
    detail.update(extra)
    return HTTPException(status_code=status_code, detail=detail)


def _not_found(code: str = "interaction_not_found") -> HTTPException:
    return _fail(404, code, "interaction not found")


def _visible(doc: dict[str, Any], principal: ApiPrincipal) -> bool:
    if str(doc.get("main_id") or "") != principal.main_id:
        return False
    if principal.kind == "end_user" and str(doc.get("user_id") or "") != principal.user_id:
        return False
    return True


async def _public_doc(doc: dict[str, Any]) -> dict[str, Any]:
    data = await interactions.load_interaction_data(doc)
    return interactions.public_interaction(doc, data)


def _conflict(code: str, doc: dict[str, Any] | None = None) -> HTTPException:
    api_code = ERROR_CODES.get(code, code)
    messages = {
        "expired": "interaction has expired; create a new interaction to retry",
        "cancelled": "interaction has been cancelled",
        "already_submitted": "interaction has already been submitted",
    }
    current = str((doc or {}).get("status") or code)
    return _fail(409, api_code, messages.get(code, "interaction is not pending"), status=current)


# ---------------------------------------------------------------------------
# Interactions
# ---------------------------------------------------------------------------


@router.get("/interactions")
async def list_interactions(
    sessionId: str = Query(default=""),
    status: str = Query(default=""),
    pageId: str = Query(default=""),
    limit: int = Query(default=20),
    principal: ApiPrincipal = Depends(require_api_principal),
) -> dict[str, Any]:
    status_filter = status.strip()
    if status_filter and status_filter not in interactions.STATUSES:
        raise _fail(400, "invalid_status", "status must be pending, submitted, expired or cancelled")
    page_filter = pageId.strip()
    if page_filter and not PAGE_ID_RE.match(page_filter):
        raise _fail(400, "invalid_page_id", "invalid pageId")
    docs = await interactions.list_interactions(
        main_id=principal.main_id,
        user_id=principal.user_id if principal.kind == "end_user" else None,
        session_id=sessionId.strip() or None,
        status=status_filter or None,
        page_id=page_filter or None,
        limit=max(1, min(int(limit or 20), 100)),
    )
    items = [await _public_doc(doc) for doc in docs]
    return {"items": items}


@router.get("/interactions/{interaction_id}")
async def get_interaction(
    interaction_id: str,
    principal: ApiPrincipal = Depends(require_api_principal),
) -> dict[str, Any]:
    doc = await interactions.get_interaction(interaction_id)
    if doc is None or not _visible(doc, principal):
        raise _not_found()
    return {"interaction": await _public_doc(doc)}


@router.post("/interactions")
async def create_interaction(
    payload: dict[str, Any],
    principal: ApiPrincipal = Depends(require_api_principal),
) -> dict[str, Any]:
    """Manually open a page, or reopen it by cloning the latest data."""
    if not isinstance(payload, dict):
        raise _fail(400, "invalid_body", "request body must be an object")
    session_id = str(payload.get("sessionId") or "").strip()
    if not session_id or len(session_id) > 128:
        raise _fail(400, "invalid_session_id", "sessionId is required")
    page_id = str(payload.get("pageId") or "").strip()
    if not PAGE_ID_RE.match(page_id):
        raise _fail(400, "invalid_page_id", "pageId must match ^[a-z][a-z0-9_-]{1,47}$")
    requested_ttl = payload.get("ttlSeconds")
    ttl_override: int | None = None
    if requested_ttl is not None:
        if isinstance(requested_ttl, bool) or not isinstance(requested_ttl, (int, float)):
            raise _fail(400, "invalid_ttl_seconds", "ttlSeconds must be an integer between 5 and 86400")
        try:
            ttl_override = int(requested_ttl)
        except (TypeError, ValueError):
            raise _fail(400, "invalid_ttl_seconds", "ttlSeconds must be an integer between 5 and 86400")
        if ttl_override != requested_ttl or not (MIN_TTL_SECONDS <= ttl_override <= MAX_TTL_SECONDS):
            raise _fail(400, "invalid_ttl_seconds", "ttlSeconds must be an integer between 5 and 86400")

    user_scope = principal.user_id if principal.kind == "end_user" else None
    agent = await resolve_agent_for_scope(
        principal.main_id, session_id, str(payload.get("agentKey") or "").strip()
    )
    agent_key, agent_version = agent_identity(agent)
    page = find_page(agent, page_id)

    # Already pending for this session+page -> return it untouched.
    existing = await interactions.find_pending(
        main_id=principal.main_id,
        session_id=session_id,
        page_id=page_id,
        user_id=user_scope,
    )
    if existing is not None:
        return {"interaction": await _public_doc(existing)}

    # Otherwise clone the most recent interaction's data for this page.
    recent = await interactions.find_recent_for_page(
        main_id=principal.main_id,
        session_id=session_id,
        page_id=page_id,
        user_id=user_scope,
    )
    data: Any = {}
    cloned_schema: dict[str, Any] | None = None
    if recent is not None:
        loaded = await interactions.load_interaction_data(recent)
        if loaded is not None:
            data = loaded
        if isinstance(recent.get("schema"), dict):
            cloned_schema = recent["schema"]
    if agent_key is None and recent is not None:
        agent_key = str(recent.get("agent_key") or "") or None
        try:
            agent_version = int(recent.get("agent_version") or 0) or None
        except (TypeError, ValueError):
            agent_version = None

    page_title = (
        (str(page.get("title") or "").strip() if isinstance(page, dict) else "")
        or (str((recent or {}).get("page_title") or "").strip() if recent is not None else "")
        or page_id
    )
    schema = page.get("schema") if isinstance(page, dict) and isinstance(page.get("schema"), dict) else cloned_schema
    if ttl_override is not None:
        ttl = ttl_override
    elif isinstance(page, dict) and page.get("ttlSeconds") is not None:
        ttl = int(page["ttlSeconds"])
    else:
        ttl = None  # create_interaction falls back to DEFAULT_TTL_SECONDS (1800)

    doc = await interactions.create_interaction(
        main_id=principal.main_id,
        user_id=principal.user_id if principal.kind == "end_user" else "",
        session_id=session_id,
        page_id=page_id,
        page_title=page_title,
        source="manual",
        agent_key=agent_key,
        agent_version=agent_version,
        data=data,
        schema=schema,
        message_id=None,
        tool_call_id=None,
        directive_id=None,
        ttl_seconds=ttl,
    )
    return {"interaction": await _public_doc(doc)}


@router.post("/interactions/{interaction_id}/submit")
async def submit_interaction(
    interaction_id: str,
    payload: dict[str, Any],
    principal: ApiPrincipal = Depends(require_api_principal),
) -> dict[str, Any]:
    doc = await interactions.get_interaction(interaction_id)
    if doc is None or not _visible(doc, principal):
        raise _not_found()

    if not isinstance(payload, dict):
        raise _fail(400, "invalid_body", "request body must be an object")
    values = payload.get("values")
    if not isinstance(values, dict):
        raise _fail(400, "invalid_values", "values must be a JSON object")
    try:
        values_chars = len(compact_json(values))
    except (TypeError, ValueError):
        raise _fail(400, "invalid_values", "values must be JSON serializable")
    if values_chars > MAX_VALUES_CHARS:
        raise _fail(400, "values_too_large", "values exceed 64 KB")

    action = payload.get("action")
    if action is None:
        action = ""
    if not isinstance(action, str) or len(action) > 200:
        raise _fail(400, "invalid_action", "action must be a string (max 200 chars)")

    labels_raw = payload.get("labels")
    if labels_raw is None:
        labels_raw = {}
    if not isinstance(labels_raw, dict) or len(labels_raw) > MAX_LABEL_ITEMS:
        raise _fail(400, "invalid_labels", "labels must be a JSON object")
    labels = {str(key): str(value) for key, value in labels_raw.items()}

    option_keys_raw = payload.get("optionKeys")
    if option_keys_raw is None:
        option_keys_raw = []
    if not isinstance(option_keys_raw, list) or len(option_keys_raw) > MAX_LABEL_ITEMS:
        raise _fail(400, "invalid_option_keys", "optionKeys must be an array of strings")
    option_keys = [str(item) for item in option_keys_raw]

    code, updated, missing = await interactions.submit_interaction(
        interaction_id,
        action=action,
        values=values,
        labels=labels,
        option_keys=option_keys,
    )
    if code == "not_found":
        raise _not_found()
    if code == "invalid":
        raise _fail(
            400,
            "missing_required_fields",
            "missing required fields: " + ", ".join(missing),
            fields=missing,
        )
    if code == "invalid_files":
        # T-0098 §4.1: file references must be well-formed uploads owned by the
        # same main/user, within the field's maxFiles / maxSizeMb / accept.
        file_errors = [item for item in missing if isinstance(item, dict)]
        fields = sorted({str(item.get("field") or "") for item in file_errors if item.get("field")})
        summary = ", ".join(
            f"{item.get('field') or '?'}: {item.get('reason') or 'invalid'}" for item in file_errors
        )
        raise _fail(
            400,
            "invalid_file_references",
            "invalid file references: " + (summary or "rejected"),
            fields=fields,
            errors=file_errors,
        )
    if code != "ok" or updated is None:
        raise _conflict(code, updated)

    # T-0098 §3: a submitted interaction completes its open_form flow step.
    # Only the pending -> submitted transition reaches here, so expired or
    # cancelled interactions never advance the run (the page can be reopened).
    try:
        await movo_runs.on_interaction_submitted(updated)
    except Exception:
        logger.exception(
            "movo.runs advance failed after interaction submit",
            extra={"event": "movo.runs.advance_failed", "interaction_id": interaction_id},
        )

    submission = updated.get("submission") or {}
    return {
        "ok": True,
        "interaction": await _public_doc(updated),
        "continuation": {
            "text": str(submission.get("text") or ""),
            "agentKey": str(updated.get("agent_key") or ""),
            "sessionId": str(updated.get("session_id") or ""),
        },
    }


@router.post("/interactions/{interaction_id}/cancel")
async def cancel_interaction(
    interaction_id: str,
    principal: ApiPrincipal = Depends(require_api_principal),
) -> dict[str, Any]:
    doc = await interactions.get_interaction(interaction_id)
    if doc is None or not _visible(doc, principal):
        raise _not_found()
    code, updated = await interactions.cancel_interaction(interaction_id)
    if code == "not_found":
        raise _not_found()
    if code != "ok" or updated is None:
        raise _conflict(code, updated)
    return {"ok": True, "interaction": await _public_doc(updated)}


# ---------------------------------------------------------------------------
# Payloads + manifest
# ---------------------------------------------------------------------------


@router.get("/ui/payloads/{ref}")
async def get_ui_payload(
    ref: str,
    principal: ApiPrincipal = Depends(require_api_principal),
) -> dict[str, Any]:
    doc = await interactions.get_payload(ref)
    if doc is None:
        raise _fail(404, "payload_not_found", "payload not found")
    if str(doc.get("main_id") or "") != principal.main_id:
        raise _fail(404, "payload_not_found", "payload not found")
    if principal.kind == "end_user" and str(doc.get("user_id") or "") != principal.user_id:
        raise _fail(404, "payload_not_found", "payload not found")
    return {"ref": ref, "data": doc.get("data")}


@router.get("/ui/manifest")
async def get_ui_manifest(
    sessionId: str = Query(default=""),
    agentKey: str = Query(default=""),
    principal: ApiPrincipal = Depends(require_api_principal),
) -> dict[str, Any]:
    agent = await resolve_agent_for_scope(
        principal.main_id, sessionId.strip(), agentKey.strip()
    )
    pages = [
        page_public_meta(page)
        for page in ((agent or {}).get("pages") or [])
        if isinstance(page, dict) and page.get("id")
    ]
    agent_block = None
    if isinstance(agent, dict):
        key, version = agent_identity(agent)
        agent_block = {"key": key or "", "version": version or 0}
    return {
        "protocol": protocol_info(),
        "agent": agent_block,
        "pages": pages,
        "flows": agent_flows(agent),
    }
