"""Mongo persistence for ``movo.ui`` payloads and the interaction state machine.

Collections (database ``gragentic``; see t95-design §3.1–3.2):

* ``movo_ui_payloads``  — oversized directive/form data, addressed by ``uip_<hex>``
* ``movo_interactions`` — one document per pending form, with an atomic
  ``pending -> submitted | expired | cancelled`` state machine.

Every transition is a single ``find_one_and_update`` guarded by
``{_id, status: "pending"}``; expiry is evaluated lazily on read and persisted
the moment it is observed (no background job required).
"""

from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from pymongo import ReturnDocument

from app.core.db import get_db
from app.movo_ui.protocol import (
    DEFAULT_TTL_SECONDS,
    INLINE_DATA_LIMIT,
    PAYLOAD_TTL_SECONDS,
    PROTOCOL_VERSION,
    clamp_ttl,
    compact_json,
    json_chars,
)

logger = logging.getLogger(__name__)

PAYLOADS = "movo_ui_payloads"
INTERACTIONS = "movo_interactions"

STATUSES = ("pending", "submitted", "expired", "cancelled")
TERMINAL_STATUSES = frozenset({"submitted", "expired", "cancelled"})

# Internal transition codes -> API error codes (409).
ERROR_CODES = {
    "already_submitted": "interaction_already_submitted",
    "submitted": "interaction_already_submitted",
    "expired": "interaction_expired",
    "cancelled": "interaction_cancelled",
    "conflict": "interaction_conflict",
}

_PAYLOAD_REF_RE = re.compile(r"^uip_[0-9a-f]{16,64}$")
_INTERACTION_ID_RE = re.compile(r"^itx_[0-9a-f]{16}$")
MAX_SUBMISSION_CHARS = 64_000


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _utc(value: Any) -> datetime | None:
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def iso(value: Any) -> str | None:
    moment = _utc(value)
    return moment.isoformat() if moment is not None else None


def epoch_ms(value: Any) -> int | None:
    moment = _utc(value)
    return int(moment.timestamp() * 1000) if moment is not None else None


# ---------------------------------------------------------------------------
# Indexes
# ---------------------------------------------------------------------------


async def ensure_indexes(db: Any = None) -> None:
    """Create the collections' indexes (idempotent; called at app startup)."""
    database = db if db is not None else get_db()
    await database[PAYLOADS].create_index(
        [("main_id", 1), ("session_id", 1)], name="movo_ui_payloads_scope"
    )
    await database[INTERACTIONS].create_index(
        [("main_id", 1), ("session_id", 1), ("status", 1)],
        name="movo_interactions_scope_status",
    )
    await database[INTERACTIONS].create_index(
        [("main_id", 1), ("page_id", 1), ("created_at", -1)],
        name="movo_interactions_page_recent",
    )
    await database[INTERACTIONS].create_index(
        [("expires_at", 1)], name="movo_interactions_expires"
    )


# ---------------------------------------------------------------------------
# Payloads
# ---------------------------------------------------------------------------


async def put_payload(
    *,
    main_id: str,
    user_id: str,
    session_id: str,
    kind: str,
    data: Any,
    now: datetime | None = None,
) -> tuple[str, int]:
    """Persist a payload for 7 days; returns ``(ref, byte_size)``."""
    moment = now or _now()
    text = compact_json(data)  # raises TypeError for non-JSON values
    ref = f"uip_{uuid.uuid4().hex}"
    doc = {
        "_id": ref,
        "main_id": main_id,
        "user_id": user_id,
        "session_id": session_id,
        "kind": kind,
        "data": data,
        "bytes": len(text.encode("utf-8")),
        "created_at": moment,
        "expires_at": moment + timedelta(seconds=PAYLOAD_TTL_SECONDS),
    }
    await get_db()[PAYLOADS].insert_one(doc)
    return ref, int(doc["bytes"])


async def get_payload(ref: str, *, now: datetime | None = None) -> dict[str, Any] | None:
    """Return a live payload document (logically expired payloads are unreadable)."""
    if not isinstance(ref, str) or not _PAYLOAD_REF_RE.match(ref):
        return None
    doc = await get_db()[PAYLOADS].find_one({"_id": ref})
    if doc is None:
        return None
    expires_at = _utc(doc.get("expires_at"))
    if expires_at is not None and expires_at <= (now or _now()):
        return None
    return doc


async def store_form_data(
    *,
    main_id: str,
    user_id: str,
    session_id: str,
    data: Any,
    now: datetime | None = None,
) -> tuple[str | None, Any]:
    """Split interaction data into ``(data_ref, data_inline)``.

    Data whose compact JSON exceeds ``INLINE_DATA_LIMIT`` characters becomes a
    ``form_data`` payload; smaller data stays inline on the interaction.
    """
    chars = json_chars(data)
    if chars is None:
        raise ValueError("interaction data must be JSON serializable")
    if chars > INLINE_DATA_LIMIT:
        ref, _ = await put_payload(
            main_id=main_id,
            user_id=user_id,
            session_id=session_id,
            kind="form_data",
            data=data,
            now=now,
        )
        return ref, None
    return None, data


async def load_interaction_data(doc: dict[str, Any]) -> Any:
    """Resolve an interaction's data from its payload or inline copy."""
    ref = doc.get("data_ref")
    if isinstance(ref, str) and ref:
        payload = await get_payload(ref)
        return payload.get("data") if payload is not None else None
    return doc.get("data_inline")


# ---------------------------------------------------------------------------
# Interaction reads (lazy expiry)
# ---------------------------------------------------------------------------


async def _expire_if_due(doc: dict[str, Any], now: datetime) -> dict[str, Any]:
    """Persist expiry when a pending interaction is past its deadline."""
    if doc.get("status") != "pending":
        return doc
    expires_at = _utc(doc.get("expires_at"))
    if expires_at is None or expires_at > now:
        return doc
    updated = await get_db()[INTERACTIONS].find_one_and_update(
        {"_id": doc["_id"], "status": "pending"},
        {"$set": {"status": "expired", "resolved_at": now, "updated_at": now}},
        return_document=ReturnDocument.AFTER,
    )
    if updated is not None:
        return updated
    fresh = await get_db()[INTERACTIONS].find_one({"_id": doc["_id"]})
    return fresh or doc


async def expire_due(
    *,
    main_id: str,
    session_id: str | None = None,
    page_id: str | None = None,
    now: datetime | None = None,
) -> int:
    """Lazily persist expiry for every due pending interaction in scope."""
    moment = now or _now()
    query: dict[str, Any] = {
        "main_id": main_id,
        "status": "pending",
        "expires_at": {"$lte": moment},
    }
    if session_id:
        query["session_id"] = session_id
    if page_id:
        query["page_id"] = page_id
    result = await get_db()[INTERACTIONS].update_many(
        query,
        {"$set": {"status": "expired", "resolved_at": moment, "updated_at": moment}},
    )
    return int(getattr(result, "modified_count", 0) or 0)


async def get_interaction(
    interaction_id: str, *, now: datetime | None = None
) -> dict[str, Any] | None:
    """Fetch one interaction by id, persisting expiry first when due."""
    if not isinstance(interaction_id, str) or not _INTERACTION_ID_RE.match(interaction_id):
        return None
    doc = await get_db()[INTERACTIONS].find_one({"_id": interaction_id})
    if doc is None:
        return None
    return await _expire_if_due(doc, now or _now())


async def list_interactions(
    *,
    main_id: str,
    user_id: str | None = None,
    session_id: str | None = None,
    status: str | None = None,
    page_id: str | None = None,
    limit: int = 20,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """List interactions newest-first; expires due pending rows first."""
    moment = now or _now()
    await expire_due(main_id=main_id, session_id=session_id or None, page_id=page_id or None, now=moment)
    query: dict[str, Any] = {"main_id": main_id}
    if user_id is not None:
        query["user_id"] = user_id
    if session_id:
        query["session_id"] = session_id
    if status:
        query["status"] = status
    if page_id:
        query["page_id"] = page_id
    bounded = max(1, min(int(limit or 20), 100))
    cursor = (
        get_db()[INTERACTIONS]
        .find(query)
        .sort([("created_at", -1), ("_id", -1)])
        .limit(bounded)
    )
    return [doc async for doc in cursor]


async def find_pending(
    *,
    main_id: str,
    session_id: str,
    page_id: str,
    user_id: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any] | None:
    """Return the live pending interaction for a session+page, if any."""
    list_docs = await list_interactions(
        main_id=main_id,
        user_id=user_id,
        session_id=session_id,
        page_id=page_id,
        status="pending",
        limit=1,
        now=now,
    )
    return list_docs[0] if list_docs else None


async def find_recent_for_page(
    *,
    main_id: str,
    session_id: str,
    page_id: str,
    user_id: str | None = None,
) -> dict[str, Any] | None:
    """Most recent interaction (any status) for a session+page."""
    query: dict[str, Any] = {"main_id": main_id, "session_id": session_id, "page_id": page_id}
    if user_id is not None:
        query["user_id"] = user_id
    cursor = (
        get_db()[INTERACTIONS]
        .find(query)
        .sort([("created_at", -1), ("_id", -1)])
        .limit(1)
    )
    docs = [doc async for doc in cursor]
    return docs[0] if docs else None


async def find_by_directive(
    *,
    main_id: str,
    message_id: str | None,
    directive_id: str,
) -> dict[str, Any] | None:
    """Same-turn idempotency lookup for a tool-supplied directive id."""
    if not message_id or not directive_id:
        return None
    return await get_db()[INTERACTIONS].find_one(
        {"main_id": main_id, "message_id": message_id, "directive_id": directive_id}
    )


# ---------------------------------------------------------------------------
# Interaction creation
# ---------------------------------------------------------------------------


async def create_interaction(
    *,
    main_id: str,
    user_id: str,
    session_id: str,
    page_id: str,
    page_title: str,
    source: str = "agent",
    agent_key: str | None = None,
    agent_version: int | None = None,
    data: Any = None,
    schema: dict[str, Any] | None = None,
    message_id: str | None = None,
    tool_call_id: str | None = None,
    directive_id: str | None = None,
    ttl_seconds: Any = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Insert a new pending interaction (data split into dataRef/inline)."""
    moment = now or _now()
    ttl = clamp_ttl(ttl_seconds, DEFAULT_TTL_SECONDS)
    payload = {} if data is None else data
    data_ref, data_inline = await store_form_data(
        main_id=main_id, user_id=user_id, session_id=session_id, data=payload, now=moment
    )
    doc: dict[str, Any] = {
        "_id": f"itx_{uuid.uuid4().hex[:16]}",
        "main_id": main_id,
        "user_id": user_id,
        "session_id": session_id,
        "agent_key": agent_key,
        "agent_version": agent_version,
        "page_id": page_id,
        "page_title": page_title,
        "source": source if source in {"agent", "manual"} else "agent",
        "status": "pending",
        "data_ref": data_ref,
        "data_inline": data_inline,
        "schema": schema if isinstance(schema, dict) else None,
        "message_id": message_id,
        "tool_call_id": tool_call_id,
        "directive_id": directive_id or f"uid_{uuid.uuid4().hex[:16]}",
        "ttl_seconds": ttl,
        "created_at": moment,
        "expires_at": moment + timedelta(seconds=ttl),
        "resolved_at": None,
        "submission": None,
        "updated_at": moment,
    }
    await get_db()[INTERACTIONS].insert_one(doc)
    return doc


# ---------------------------------------------------------------------------
# Atomic state machine
# ---------------------------------------------------------------------------


def _terminal_code(status: Any) -> str:
    if status == "submitted":
        return "already_submitted"
    if status == "expired":
        return "expired"
    if status == "cancelled":
        return "cancelled"
    if status == "pending":
        # Only reachable if every CAS retry lost a race while the row stayed
        # pending; never surface "pending" as a conflict code to the API layer.
        return "conflict"
    return str(status or "unknown")


def _has_file_reference(value: Any) -> bool:
    """T-0098 §4.1: a file value is valid only as a non-empty array of
    objects that each carry a non-empty string ``fileId``."""
    if not isinstance(value, list) or not value:
        return False
    for item in value:
        if not isinstance(item, dict):
            return False
        file_id = item.get("fileId")
        if not isinstance(file_id, str) or not file_id.strip():
            return False
    return True


def missing_required_fields(values: dict[str, Any], schema: Any) -> list[str]:
    """Names of schema-required fields that are absent or empty in ``values``."""
    if not isinstance(schema, dict):
        return []
    fields = schema.get("fields")
    if not isinstance(fields, list):
        return []
    missing: list[str] = []
    for field in fields:
        if not isinstance(field, dict) or field.get("required") is not True:
            continue
        name = field.get("name")
        if not isinstance(name, str) or not name:
            continue
        if name not in values:
            missing.append(name)
            continue
        value = values.get(name)
        if value is None:
            missing.append(name)
        elif isinstance(value, str) and not value.strip():
            missing.append(name)
        elif isinstance(value, list) and len(value) == 0:
            missing.append(name)
        elif field.get("type") == "file" and not _has_file_reference(value):
            missing.append(name)
    return missing


def submission_text(
    doc: dict[str, Any],
    *,
    action: str,
    values: dict[str, Any],
    labels: dict[str, Any],
    option_keys: list[str],
) -> str:
    """Build the continuation message posted back through the chat endpoint.

    Mirrors the legacy frontend format (``[交互页提交] {json}``) so the chat
    submission card keeps recognising it.
    """
    payload = {
        "interactionId": doc["_id"],
        "pageId": doc.get("page_id") or "",
        "action": action,
        "pageTitle": doc.get("page_title") or "",
        "labels": labels,
        "optionKeys": option_keys,
        "values": values,
    }
    return "[交互页提交] " + compact_json(payload)


async def submit_interaction(
    interaction_id: str,
    *,
    action: str = "",
    values: dict[str, Any],
    labels: dict[str, Any] | None = None,
    option_keys: list[str] | None = None,
    now: datetime | None = None,
) -> tuple[str, dict[str, Any] | None, list[Any]]:
    """Atomically move pending -> submitted.

    Returns ``(code, doc, details)`` where code is one of ``ok``,
    ``not_found``, ``invalid`` (details = missing field names),
    ``invalid_files`` (details = file reference problems, T-0098 §4.1),
    ``already_submitted``, ``expired``, ``cancelled``.  A terminal
    interaction is never submitted twice.

    The CAS filter is ``{_id, status: "pending", expires_at: {$gt: cas_now}}``
    with ``cas_now`` read from the CURRENT clock right before the update, so a
    deadline that passes between the read and the write makes the CAS miss.
    After a miss the row is re-read with a fresh clock (``get_interaction``
    persists expiry) and the real terminal state is returned.
    """
    fixed_clock = now is not None
    clean_labels = dict(labels or {})
    clean_option_keys = [str(item) for item in (option_keys or [])]
    for _ in range(5):
        probe = now if fixed_clock else _now()
        doc = await get_interaction(interaction_id, now=probe)
        if doc is None:
            return "not_found", None, []
        if doc.get("status") != "pending":
            return _terminal_code(doc.get("status")), doc, []
        missing = missing_required_fields(values, doc.get("schema"))
        if missing:
            return "invalid", doc, missing
        # T-0098 §4.1: every submitted fileId must be an upload owned by the
        # interaction's own main/user and stay within the field's options.
        # Checked before the CAS so a rejected submission never transitions.
        from app.services.uploads import validate_submission_files

        file_errors = await validate_submission_files(
            doc.get("schema"),
            values,
            main_id=str(doc.get("main_id") or ""),
            user_id=str(doc.get("user_id") or ""),
        )
        if file_errors:
            return "invalid_files", doc, file_errors
        cas_now = probe if fixed_clock else _now()
        submission = {
            "action": action,
            "values": values,
            "labels": clean_labels,
            "option_keys": clean_option_keys,
            "text": submission_text(
                doc,
                action=action,
                values=values,
                labels=clean_labels,
                option_keys=clean_option_keys,
            ),
            "submitted_at": cas_now,
        }
        updated = await get_db()[INTERACTIONS].find_one_and_update(
            {"_id": doc["_id"], "status": "pending", "expires_at": {"$gt": cas_now}},
            {
                "$set": {
                    "status": "submitted",
                    "submission": submission,
                    "resolved_at": cas_now,
                    "updated_at": cas_now,
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        if updated is not None:
            return "ok", updated, []
        # CAS missed: either the deadline passed or another transition won.
        # Loop again and re-evaluate with a fresh clock.
    doc = await get_interaction(interaction_id, now=now if fixed_clock else _now())
    if doc is None:
        return "not_found", None, []
    return _terminal_code(doc.get("status")), doc, []


async def cancel_interaction(
    interaction_id: str, *, now: datetime | None = None
) -> tuple[str, dict[str, Any] | None]:
    """Atomically move pending -> cancelled; terminal states stay terminal.

    Same CAS contract as ``submit_interaction``: ``expires_at > cas_now`` with
    the current clock, so a cancel that lands after the deadline resolves as
    ``expired`` (and is persisted) instead of cancelling an expired row.
    """
    fixed_clock = now is not None
    for _ in range(5):
        probe = now if fixed_clock else _now()
        doc = await get_interaction(interaction_id, now=probe)
        if doc is None:
            return "not_found", None
        if doc.get("status") != "pending":
            return _terminal_code(doc.get("status")), doc
        cas_now = probe if fixed_clock else _now()
        updated = await get_db()[INTERACTIONS].find_one_and_update(
            {"_id": doc["_id"], "status": "pending", "expires_at": {"$gt": cas_now}},
            {"$set": {"status": "cancelled", "resolved_at": cas_now, "updated_at": cas_now}},
            return_document=ReturnDocument.AFTER,
        )
        if updated is not None:
            return "ok", updated
    doc = await get_interaction(interaction_id, now=now if fixed_clock else _now())
    if doc is None:
        return "not_found", None
    return _terminal_code(doc.get("status")), doc


# ---------------------------------------------------------------------------
# Public views
# ---------------------------------------------------------------------------


def public_interaction(doc: dict[str, Any], data: Any = None) -> dict[str, Any]:
    """``InteractionPublic`` wire shape (never includes storage refs/ids)."""
    raw_submission = doc.get("submission")
    submission: dict[str, Any] | None = None
    if isinstance(raw_submission, dict):
        submission = {
            "action": raw_submission.get("action") or "",
            "values": raw_submission.get("values") if isinstance(raw_submission.get("values"), dict) else {},
            "labels": raw_submission.get("labels") if isinstance(raw_submission.get("labels"), dict) else {},
            "optionKeys": list(raw_submission.get("option_keys") or []),
            "text": raw_submission.get("text") or "",
            "submittedAt": iso(raw_submission.get("submitted_at")),
        }
    return {
        "id": doc.get("_id") or "",
        "sessionId": doc.get("session_id") or "",
        "pageId": doc.get("page_id") or "",
        "pageTitle": doc.get("page_title") or "",
        "agentKey": doc.get("agent_key") or "",
        "status": doc.get("status") or "pending",
        "source": doc.get("source") or "agent",
        "createdAt": iso(doc.get("created_at")),
        "expiresAt": iso(doc.get("expires_at")),
        "resolvedAt": iso(doc.get("resolved_at")),
        "ttlSeconds": int(doc.get("ttl_seconds") or DEFAULT_TTL_SECONDS),
        "data": data,
        "schema": doc.get("schema") if isinstance(doc.get("schema"), dict) else None,
        "submission": submission,
    }


def public_open_form_directive(doc: dict[str, Any], *, title: str | None = None) -> dict[str, Any]:
    """Public ``payload.ui`` directive for an open_form interaction.

    Deliberately has no ``data``/``dataRef``: browsers load data through
    ``GET /api/interactions/{id}``.
    """
    page_title = str(doc.get("page_title") or "")
    return {
        "v": PROTOCOL_VERSION,
        "type": "open_form",
        "interactionId": doc.get("_id") or "",
        "pageId": doc.get("page_id") or "",
        "pageTitle": page_title,
        "status": doc.get("status") or "pending",
        "expiresAt": epoch_ms(doc.get("expires_at")),
        "title": (str(title).strip() if isinstance(title, str) and title.strip() else page_title),
    }


def public_job_directive(directive: dict[str, Any]) -> dict[str, Any]:
    """Safe fallback view for a job directive (never includes ``pushToken``)."""
    out: dict[str, Any] = {"v": PROTOCOL_VERSION, "type": "job"}
    if directive.get("jobId"):
        out["jobId"] = str(directive["jobId"])
    if directive.get("title") is not None:
        out["title"] = str(directive["title"])
    return out
