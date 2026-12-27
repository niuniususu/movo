"""Persistent Job Hub: Mongo is the source of truth, Redis pub/sub is fan-out.

* ``movo_jobs`` (Mongo) stores the authoritative job state.
* ``movo:job:<jobId>`` (Redis) carries ``JobState`` JSON snapshots to SSE
  subscribers.  Redis is strictly best-effort: when it is unavailable progress
  updates still land in Mongo and SSE falls back to polling Mongo every ~1.5s.
* The job push token is never stored or returned in clear text: Mongo keeps
  ``push_token_hash = sha256hex(pushToken)`` and public views (directive /
  JobState / SSE) never contain the token.

Public API used by other modules:
    ``async register_job(ctx: UiContext, directive: dict) -> dict``
    ``async apply_job_progress(job_id, token, payload) -> dict``
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import inspect
import json
import logging
import os
import re
import time
from datetime import datetime, timezone
from typing import Any, TYPE_CHECKING

from pymongo.errors import DuplicateKeyError

from app.core.db import get_db
from app.movo_ui.artifacts import (
    COLLECTION as ARTIFACTS_COLLECTION,
    ArtifactError,
    artifact_brief,
    artifact_public_url,
    ensure_artifact_indexes,
    persist_job_artifact,
    utcnow,
)

if TYPE_CHECKING:  # pragma: no cover - protocol.py is owned by backend-interactions
    from app.movo_ui.protocol import UiContext

logger = logging.getLogger(__name__)

JOBS_COLLECTION = "movo_jobs"
JOB_ID_RE = re.compile(r"^[A-Za-z0-9_.:\-]{4,128}$")
PROTOCOL_VERSION = 2
PUSH_TOKEN_MAX = 256
MAX_JOB_TEXT = 2000
MAX_DETAIL_BYTES = 16 * 1024
# Local decoded image cap is 20 MB (see artifacts.MAX_ARTIFACT_BYTES); its
# base64 data URI is ~27 MB characters, plus a small header.
MAX_IMAGE_URL = 32_000_000
# Inline images pushed before the job is ``done`` are stored in the job doc;
# keep them small so the doc never approaches Mongo's 16MB limit.
MAX_INLINE_IMAGE_CHARS = 1_000_000
# Progressive report preview (T-0115): an in-progress, HTML-based draft the
# browser can open as soon as the structured outline exists. The html never
# travels in SSE snapshots; it is fetched via GET /api/jobs/{jobId}/preview.
MAX_PREVIEW_HTML_CHARS = 250_000
MAX_PREVIEW_SECTIONS = 50
MAX_PREVIEW_SUMMARY_CHARS = 8_000
PREVIEW_SECTION_STATUSES = {"pending", "running", "done", "failed", "skipped"}
JOB_STATUSES = {"queued", "running", "rendering", "done", "failed", "cancelled"}
TERMINAL_STATUSES = {"done", "failed", "cancelled"}
REDIS_CHANNEL_PREFIX = "movo:job:"
MONGO_FALLBACK_SECONDS = 1.5
SSE_PING_SECONDS = 15.0
REDIS_RETRY_SECONDS = 5.0


class JobError(Exception):
    """Job Hub error mapped to an HTTP error by the router."""

    def __init__(self, code: str, status_code: int = 400, message: str | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.status_code = status_code
        self.message = message or code


# ---------------------------------------------------------------------------
# Time helpers
# ---------------------------------------------------------------------------

def _epoch_ms(value: Any) -> int:
    if isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return int(dt.timestamp() * 1000)
    return int(time.time() * 1000)


def _hash_token(token: str) -> str:
    return hashlib.sha256(str(token or "").encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Indexes (best effort, once per process)
# ---------------------------------------------------------------------------

_job_indexes_ready = False


async def ensure_job_indexes() -> None:
    global _job_indexes_ready
    if _job_indexes_ready:
        return
    try:
        coll = get_db()[JOBS_COLLECTION]
        await coll.create_index(
            [("main_id", 1), ("session_id", 1), ("created_at", 1)],
            name="scope_created",
        )
        await coll.create_index([("status", 1)], name="status")
        await ensure_artifact_indexes()
        _job_indexes_ready = True
    except Exception as exc:  # pragma: no cover - best effort
        logger.warning("movo_jobs index ensure failed: %s", exc)


# ---------------------------------------------------------------------------
# Redis (lazy, best effort)
# ---------------------------------------------------------------------------

_redis_client: Any = None
_redis_client_url = ""
_redis_retry_after = 0.0


def redis_url() -> str:
    url = str(os.getenv("MOVO_REDIS_URL") or os.getenv("REDIS_URL") or "").strip()
    if url:
        return url
    try:
        from app.core.config import get_settings

        url = str(getattr(get_settings(), "MOVO_REDIS_URL", "") or "").strip()
    except Exception:  # pragma: no cover - defensive
        url = ""
    return url or "redis://redis:6379/0"


def _get_redis() -> Any:
    global _redis_client, _redis_client_url
    try:
        import redis.asyncio as aioredis
    except Exception:  # redis-py not installed -> Mongo-only degrade
        return None
    url = redis_url()
    if _redis_client is not None and _redis_client_url == url:
        return _redis_client
    try:
        _redis_client = aioredis.from_url(
            url,
            decode_responses=True,
            socket_connect_timeout=1.0,
            socket_timeout=1.0,
            health_check_interval=30,
        )
        _redis_client_url = url
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("movo job redis client unavailable: %s", exc)
        _redis_client = None
        return None
    return _redis_client


async def _publish_state(job_id: str, state: dict[str, Any]) -> None:
    """Publish a JobState snapshot; never raises, never blocks progress."""
    global _redis_retry_after
    now = time.monotonic()
    if now < _redis_retry_after:
        return
    client = _get_redis()
    if client is None:
        _redis_retry_after = now + REDIS_RETRY_SECONDS
        return
    try:
        payload = json.dumps(state, ensure_ascii=False)
        await asyncio.wait_for(
            client.publish(f"{REDIS_CHANNEL_PREFIX}{job_id}", payload),
            timeout=1.5,
        )
    except Exception as exc:
        _redis_retry_after = time.monotonic() + REDIS_RETRY_SECONDS
        logger.warning("movo job redis publish failed (Mongo remains authoritative): %s", exc)


async def _close_pubsub(pubsub: Any) -> None:
    if pubsub is None:
        return
    for name in ("aclose", "close"):
        fn = getattr(pubsub, name, None)
        if not callable(fn):
            continue
        try:
            result = fn()
            if inspect.isawaitable(result):
                await result
        except Exception:  # pragma: no cover - best effort
            pass
        return


async def _open_pubsub(job_id: str) -> Any:
    client = _get_redis()
    if client is None:
        return None
    pubsub = None
    try:
        pubsub = client.pubsub(ignore_subscribe_messages=True)
        await asyncio.wait_for(
            pubsub.subscribe(f"{REDIS_CHANNEL_PREFIX}{job_id}"),
            timeout=1.5,
        )
        return pubsub
    except Exception as exc:
        logger.info("movo job redis subscribe unavailable, polling mongo: %s", exc)
        await _close_pubsub(pubsub)
        return None


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

def public_job_directive(directive: dict[str, Any], job_id: str, title: str) -> dict[str, Any]:
    """Browser-safe job directive: no pushToken, no server-only fields."""
    out: dict[str, Any] = {
        "v": PROTOCOL_VERSION,
        "type": "job",
        "jobId": job_id,
        "title": title,
    }
    if directive.get("id"):
        out["id"] = str(directive["id"])
    return out


def _new_job_doc(
    job_id: str,
    main_id: str,
    user_id: str,
    session_id: str,
    title: str,
    token_hash: str,
    message_id: str | None = None,
    tool_call_id: str | None = None,
) -> dict[str, Any]:
    now = utcnow()
    return {
        "_id": job_id,
        "main_id": main_id,
        "user_id": user_id,
        "session_id": session_id,
        "message_id": message_id,
        "tool_call_id": tool_call_id,
        "title": title,
        "push_token_hash": token_hash,
        "status": "queued",
        "percent": 0,
        "stage": "",
        "detail": None,
        "image_url": None,
        "artifact_id": None,
        "seq": 0,
        "created_at": now,
        "updated_at": now,
        "finished_at": None,
    }


async def _backfill_existing(
    coll: Any,
    doc: dict[str, Any],
    *,
    main_id: str,
    user_id: str,
    token_hash: str,
    session_id: str,
) -> dict[str, Any]:
    """Shared handling for an already-existing jobId (idempotent or conflict)."""
    job_id = str(doc.get("_id") or "")
    if doc.get("main_id") != main_id or doc.get("user_id") != user_id:
        logger.warning("movo job register ignored: jobId=%s already owned by another scope", job_id)
        raise JobError("job_id_conflict", 409)
    sets: dict[str, Any] = {}
    if not doc.get("push_token_hash") and token_hash:
        sets["push_token_hash"] = token_hash
    if session_id and not doc.get("session_id"):
        sets["session_id"] = session_id
    if sets:
        sets["updated_at"] = utcnow()
        # Only fill empty fields; never overwrite an existing token hash/scope.
        flt: dict[str, Any] = {"_id": job_id, "main_id": main_id, "user_id": user_id}
        if "push_token_hash" in sets:
            flt["push_token_hash"] = {"$in": [None, ""]}
        if "session_id" in sets:
            flt["session_id"] = {"$in": [None, ""]}
        await coll.update_one(flt, {"$set": sets})
    return doc


async def register_job(ctx: "UiContext", directive: dict[str, Any]) -> dict[str, Any]:
    """Persistently register a job announced by a ``movo.ui`` job directive.

    Idempotent for the same jobId/scope.  A jobId already owned by another
    ``main_id``/``user_id`` is rejected with ``JobError("job_id_conflict", 409)``
    (the caller logs and ignores it, never blocking the turn).
    Returns the browser-safe directive (never includes ``pushToken``).
    """
    directive = dict(directive or {})
    job_id = str(directive.get("jobId") or "").strip()
    if not JOB_ID_RE.match(job_id):
        raise JobError("invalid_job_id", 400)
    main_id = str(getattr(ctx, "main_id", "") or "")
    user_id = str(getattr(ctx, "user_id", "") or "")
    session_id = str(getattr(ctx, "session_id", "") or "")
    message_id = getattr(ctx, "message_id", None)
    tool_call_id = getattr(ctx, "tool_call_id", None)
    title = str(directive.get("title") or "")[:200]
    token = str(directive.get("pushToken") or "")
    if len(token) > PUSH_TOKEN_MAX:
        raise JobError("invalid_push_token", 400)
    token_hash = _hash_token(token) if token else ""

    await ensure_job_indexes()
    coll = get_db()[JOBS_COLLECTION]
    doc = await coll.find_one({"_id": job_id})
    if doc is None:
        new_doc = _new_job_doc(
            job_id, main_id, user_id, session_id, title, token_hash, message_id, tool_call_id
        )
        try:
            await coll.insert_one(new_doc)
            doc = new_doc
        except DuplicateKeyError:
            doc = await coll.find_one({"_id": job_id}) or new_doc
    doc = await _backfill_existing(
        coll, doc, main_id=main_id, user_id=user_id, token_hash=token_hash, session_id=session_id
    )
    return public_job_directive(directive, job_id, title or str(doc.get("title") or ""))


async def register_job_legacy(
    main_id: str, user_id: str, job_id: str, payload: dict[str, Any]
) -> dict[str, Any]:
    """Legacy ``POST /jobs/{jobId}/register`` (browser path for v1 messages)."""
    if not JOB_ID_RE.match(str(job_id or "")):
        raise JobError("invalid_job_id", 400)
    token = str(payload.get("pushToken") or "").strip()
    if not token or len(token) > PUSH_TOKEN_MAX:
        raise JobError("invalid_push_token", 400)
    session_id = str(payload.get("sessionId") or "").strip()[:128]
    title = str(payload.get("title") or "")[:200]
    token_hash = _hash_token(token)

    await ensure_job_indexes()
    coll = get_db()[JOBS_COLLECTION]
    doc = await coll.find_one({"_id": job_id})
    if doc is None:
        new_doc = _new_job_doc(job_id, main_id, user_id, session_id, title, token_hash)
        try:
            await coll.insert_one(new_doc)
            doc = new_doc
        except DuplicateKeyError:
            doc = await coll.find_one({"_id": job_id})
            if doc is None:
                raise JobError("job_register_failed", 500)
    await _backfill_existing(
        coll, doc, main_id=main_id, user_id=user_id, token_hash=token_hash, session_id=session_id
    )
    return {"ok": True, "jobId": job_id}


# ---------------------------------------------------------------------------
# Progress
# ---------------------------------------------------------------------------

def validate_progress_payload(payload: Any) -> dict[str, Any]:
    """Validate a progress push.  Returns normalised update fields.

    status (enum) / percent (0-100) / stage,title (<=2000 chars) /
    detail (JSON object, compact JSON <=16KB) / imageUrl (data:image or http(s)).
    """
    if not isinstance(payload, dict):
        raise JobError("invalid_payload", 400)
    out: dict[str, Any] = {}
    status = str(payload.get("status") or "").strip()
    if status:
        if status not in JOB_STATUSES:
            raise JobError("invalid_job_status", 400)
        out["status"] = status
    for name in ("stage", "title"):
        value = payload.get(name)
        if value is not None:
            text = str(value)
            if len(text) > MAX_JOB_TEXT:
                raise JobError(f"{name}_too_long", 400)
            out[name] = text
    detail = payload.get("detail")
    if detail is not None:
        if not isinstance(detail, dict):
            raise JobError("invalid_detail", 400)
        try:
            encoded = json.dumps(detail, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise JobError("invalid_detail", 400) from exc
        if len(encoded) > MAX_DETAIL_BYTES:
            raise JobError("detail_too_large", 400)
        out["detail"] = json.loads(encoded.decode("utf-8"))
    percent = payload.get("percent")
    if percent is not None:
        if isinstance(percent, bool):
            raise JobError("invalid_percent", 400)
        try:
            number = float(percent)
        except (TypeError, ValueError) as exc:
            raise JobError("invalid_percent", 400) from exc
        if number != number:  # NaN
            raise JobError("invalid_percent", 400)
        out["percent"] = max(0.0, min(100.0, number))
    image = payload.get("imageUrl")
    if image is not None:
        if not isinstance(image, str):
            raise JobError("invalid_imageUrl", 400)
        if len(image) > MAX_IMAGE_URL:
            raise JobError("imageUrl_too_long", 400)
        if not (image.startswith("data:image/") or image.startswith("https://") or image.startswith("http://")):
            raise JobError("invalid_imageUrl", 400)
        out["imageUrl"] = image
    preview = payload.get("preview")
    if preview is not None:
        out["preview"] = validate_preview_payload(preview)
    return out


def validate_preview_payload(preview: Any) -> dict[str, Any]:
    """Validate a progressive preview snapshot (html + outline section states).

    The preview is the *draft* document, not the final artifact: sections that
    are still being generated are listed with status pending/running so the
    browser can render explicit loading placeholders. ``html`` is optional on
    later pushes (keeps the previous html), while ``sections`` always replaces
    the previous list when present.
    """
    if not isinstance(preview, dict):
        raise JobError("invalid_preview", 400)
    clean: dict[str, Any] = {}
    if "html" in preview:
        html = preview.get("html")
        if not isinstance(html, str):
            raise JobError("invalid_preview_html", 400)
        if len(html) > MAX_PREVIEW_HTML_CHARS:
            raise JobError("preview_html_too_large", 400)
        clean["html"] = html
    for name, limit in (("title", 200), ("summary", MAX_PREVIEW_SUMMARY_CHARS)):
        if name in preview and preview.get(name) is not None:
            value = preview.get(name)
            if not isinstance(value, str):
                raise JobError(f"invalid_preview_{name}", 400)
            clean[name] = value[:limit]
    if "sections" in preview:
        sections = preview.get("sections")
        if not isinstance(sections, list) or len(sections) > MAX_PREVIEW_SECTIONS:
            raise JobError("invalid_preview_sections", 400)
        cleaned_sections: list[dict[str, Any]] = []
        for item in sections:
            if not isinstance(item, dict):
                raise JobError("invalid_preview_sections", 400)
            section_id = item.get("id")
            title = item.get("title")
            status_value = item.get("status")
            if not isinstance(section_id, str) or not section_id.strip() or len(section_id) > 64:
                raise JobError("invalid_preview_sections", 400)
            if not isinstance(title, str):
                raise JobError("invalid_preview_sections", 400)
            status_text = str(status_value or "pending")
            if status_text not in PREVIEW_SECTION_STATUSES:
                raise JobError("invalid_preview_section_status", 400)
            entry: dict[str, Any] = {"id": section_id.strip(), "title": title[:200], "status": status_text}
            note = item.get("note")
            if isinstance(note, str) and note.strip():
                entry["note"] = note[:300]
            cleaned_sections.append(entry)
        clean["sections"] = cleaned_sections
    return clean


async def apply_job_progress(job_id: str, token: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Authenticate, persist and fan out one progress push.

    Mongo update is atomic (``$inc seq`` / ``updated_at``).  When the job
    becomes ``done`` with an image the artifact is persisted *before* the job
    update so the job document only ever stores the artifact's public URL
    (never a huge data URI, which could exceed Mongo's 16MB document limit).
    """
    if not JOB_ID_RE.match(str(job_id or "")):
        raise JobError("invalid_job_id", 400)
    update = validate_progress_payload(payload)
    coll = get_db()[JOBS_COLLECTION]
    doc = await coll.find_one({"_id": job_id})
    if doc is None:
        raise JobError("job_not_found", 404)
    expected = str(doc.get("push_token_hash") or "")
    presented = _hash_token(token) if token else ""
    if not expected or not token or not hmac.compare_digest(presented, expected):
        raise JobError("job_token_invalid", 403)

    now = utcnow()
    existing_status = str(doc.get("status") or "queued")
    new_status = str(update.get("status") or existing_status)
    percent_value = update.get("percent", doc.get("percent") or 0)
    if "status" not in update:
        try:
            percent_number = float(percent_value or 0)
        except (TypeError, ValueError):
            percent_number = 0.0
        if percent_number >= 100:
            new_status = "done"
        elif existing_status in {"queued", ""}:
            new_status = "running"
    update["status"] = new_status

    merged_detail = update["detail"] if "detail" in update else doc.get("detail")
    if not isinstance(merged_detail, dict):
        merged_detail = {}
    candidate_image = update.get("imageUrl") or doc.get("image_url")

    if new_status == "done" and candidate_image:
        try:
            artifact = await persist_job_artifact(
                {
                    "_id": job_id,
                    "main_id": doc.get("main_id"),
                    "user_id": doc.get("user_id"),
                    "session_id": doc.get("session_id"),
                    "title": update.get("title") or doc.get("title") or "",
                    "detail": merged_detail,
                },
                str(candidate_image),
                merged_detail,
            )
        except ArtifactError as exc:
            raise JobError(exc.code, exc.status_code, exc.message) from exc
        update["artifact_id"] = artifact.get("_id")
        update.pop("imageUrl", None)
        update["image_url"] = artifact_public_url(artifact)
    elif "imageUrl" in update:
        image_value = update.pop("imageUrl")
        # Mongo documents are capped at 16MB: a large inline (data URI) image
        # is only meaningful as the final result and is persisted as an
        # artifact on ``done``; never write it verbatim into the job document.
        if image_value.startswith("data:") and len(image_value) > MAX_INLINE_IMAGE_CHARS:
            raise JobError("image_too_large", 400, "inline image is only accepted as the final (done) result")
        update["image_url"] = image_value
    else:
        update.pop("imageUrl", None)

    set_fields: dict[str, Any] = {"status": new_status, "updated_at": now}
    for key in ("percent", "stage", "title", "detail", "image_url", "artifact_id"):
        if key in update:
            set_fields[key] = update[key]
    if "preview" in update:
        existing_preview = doc.get("preview") if isinstance(doc.get("preview"), dict) else {}
        merged_preview = dict(existing_preview)
        merged_preview.update(update["preview"])
        merged_preview["updated_at"] = now
        set_fields["preview"] = merged_preview
        set_fields["preview_version"] = int(doc.get("preview_version") or 0) + 1
    if new_status in TERMINAL_STATUSES and not doc.get("finished_at"):
        set_fields["finished_at"] = now

    updated = await coll.find_one_and_update(
        {"_id": job_id},
        {"$set": set_fields, "$inc": {"seq": 1}},
        return_document=True,  # ReturnDocument.AFTER (True == AFTER in pymongo/motor)
    )
    if updated is None:
        raise JobError("job_not_found", 404)
    state = await job_state_from_doc(updated)
    await _publish_state(job_id, state)
    if new_status == "done":
        # T-0098 §3: a job reaching ``done`` completes its flow step.  The hook
        # is best-effort: ledger trouble must never fail the progress push.
        try:
            from app.movo_ui import runs as movo_runs

            await movo_runs.on_job_done(updated)
        except Exception:
            logger.exception(
                "movo.runs advance failed after job done",
                extra={"event": "movo.runs.advance_failed", "job_id": job_id},
            )
    return {"ok": True, "jobId": job_id, "seq": int(updated.get("seq") or 0)}


# ---------------------------------------------------------------------------
# Read side (public state, never includes pushToken)
# ---------------------------------------------------------------------------

async def get_job_doc(job_id: str) -> dict[str, Any] | None:
    if not JOB_ID_RE.match(str(job_id or "")):
        return None
    return await get_db()[JOBS_COLLECTION].find_one({"_id": job_id})


def job_visible(doc: dict[str, Any], principal: Any) -> bool:
    if str(doc.get("main_id") or "") != str(getattr(principal, "main_id", "") or ""):
        return False
    if getattr(principal, "kind", "") == "end_user":
        if str(doc.get("user_id") or "") != str(getattr(principal, "user_id", "") or ""):
            return False
    return True


async def job_state_from_doc(doc: dict[str, Any]) -> dict[str, Any]:
    artifact = None
    artifact_id = doc.get("artifact_id")
    if artifact_id:
        art_doc = await get_db()[ARTIFACTS_COLLECTION].find_one({"_id": str(artifact_id)})
        if art_doc is not None:
            artifact = artifact_brief(art_doc)
    image_url = doc.get("image_url")
    if artifact and artifact.get("url"):
        image_url = artifact["url"]
    return {
        "jobId": str(doc.get("_id") or ""),
        "status": str(doc.get("status") or "queued"),
        "percent": doc.get("percent") or 0,
        "stage": str(doc.get("stage") or ""),
        "title": str(doc.get("title") or ""),
        "imageUrl": image_url,
        "detail": doc.get("detail") if isinstance(doc.get("detail"), dict) else None,
        "seq": int(doc.get("seq") or 0),
        "updatedAt": _epoch_ms(doc.get("updated_at")),
        "artifact": artifact,
        # Preview metadata only (never the html itself): the browser fetches
        # the draft from GET /api/jobs/{jobId}/preview when ``version`` moves.
        "preview": preview_meta_from_doc(doc),
    }


def preview_meta_from_doc(doc: dict[str, Any]) -> dict[str, Any] | None:
    preview = doc.get("preview")
    if not isinstance(preview, dict):
        return None
    if not preview.get("html") and not preview.get("sections"):
        return None
    sections = preview.get("sections") if isinstance(preview.get("sections"), list) else []
    return {
        "version": int(doc.get("preview_version") or 0),
        "title": str(preview.get("title") or doc.get("title") or ""),
        "summary": str(preview.get("summary") or ""),
        "sections": [item for item in sections if isinstance(item, dict)],
        "updatedAt": _epoch_ms(preview.get("updated_at") or doc.get("updated_at") or utcnow()),
    }


def job_preview_from_doc(doc: dict[str, Any]) -> dict[str, Any] | None:
    """The full in-progress draft html (for the preview endpoint only)."""
    preview = doc.get("preview")
    if not isinstance(preview, dict) or not preview.get("html"):
        return None
    sections = preview.get("sections") if isinstance(preview.get("sections"), list) else []
    return {
        "jobId": str(doc.get("_id") or ""),
        "version": int(doc.get("preview_version") or 0),
        "title": str(preview.get("title") or doc.get("title") or ""),
        "summary": str(preview.get("summary") or ""),
        "sections": [item for item in sections if isinstance(item, dict)],
        "html": str(preview.get("html") or ""),
        "status": str(doc.get("status") or "queued"),
        "percent": doc.get("percent") or 0,
        "stage": str(doc.get("stage") or ""),
        "updatedAt": _epoch_ms(preview.get("updated_at") or doc.get("updated_at") or utcnow()),
    }


async def get_job_state(job_id: str) -> dict[str, Any] | None:
    doc = await get_job_doc(job_id)
    if doc is None:
        return None
    return await job_state_from_doc(doc)


# ---------------------------------------------------------------------------
# SSE: Mongo snapshot + Redis pub/sub + ~1.5s Mongo fallback + 15s ping
# ---------------------------------------------------------------------------

def _sse_event(state: dict[str, Any]) -> str:
    return f"event: state\ndata: {json.dumps(state, ensure_ascii=False)}\n\n"


async def job_event_stream(job_id: str, initial_state: dict[str, Any]):
    """Async generator yielding SSE frames.

    Emits the current Mongo state first (and stops if terminal), then merges
    Redis pub/sub snapshots with a periodic Mongo re-read as the safety net.
    Redis being unavailable simply means the Mongo poll is the only source.
    """
    state = initial_state
    yield _sse_event(state)
    if state.get("status") in TERMINAL_STATUSES:
        return
    last_seq = int(state.get("seq") or 0)
    pubsub = await _open_pubsub(job_id)
    loop = asyncio.get_running_loop()
    next_tick = loop.time() + MONGO_FALLBACK_SECONDS
    next_ping = loop.time() + SSE_PING_SECONDS
    try:
        while True:
            now = loop.time()
            wait_for = max(0.05, min(next_tick, next_ping) - now)
            if pubsub is not None:
                try:
                    message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=wait_for)
                except Exception as exc:
                    logger.info("movo job redis subscribe lost, polling mongo: %s", exc)
                    await _close_pubsub(pubsub)
                    pubsub = None
                    message = None
                if message and message.get("type") == "message":
                    try:
                        pushed = json.loads(message.get("data") or "")
                    except (TypeError, ValueError):
                        pushed = None
                    if isinstance(pushed, dict):
                        pushed_seq = int(pushed.get("seq") or 0)
                        if pushed_seq > last_seq:
                            last_seq = pushed_seq
                            state = pushed
                            yield _sse_event(pushed)
                            if pushed.get("status") in TERMINAL_STATUSES:
                                return
            else:
                await asyncio.sleep(wait_for)

            now = loop.time()
            if now >= next_tick:
                next_tick = now + MONGO_FALLBACK_SECONDS
                latest = await get_job_state(job_id)
                if latest is not None:
                    latest_seq = int(latest.get("seq") or 0)
                    if latest_seq > last_seq:
                        last_seq = latest_seq
                        state = latest
                        yield _sse_event(latest)
                        if latest.get("status") in TERMINAL_STATUSES:
                            return
            if now >= next_ping:
                next_ping = now + SSE_PING_SECONDS
                yield ": ping\n\n"
    finally:
        await _close_pubsub(pubsub)
