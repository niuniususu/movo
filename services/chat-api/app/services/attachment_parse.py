"""Platform attachment parsing for chat uploads (T-0099 §1.1).

``POST /api/chat/upload-document`` and ``upload-image`` schedule
:func:`parse_upload` on the event loop (bounded by a semaphore, never blocking
the upload response).  Document uploads first use the shared document-parser
**parse-only** sync endpoint, then fall back to local text/HTML/CSV parsing or
the local DocumentParserService. Image uploads first use the configured
multimodal vision model for OCR, then fall back to document-parser OCR. None of
these paths touch the knowledge indexing/wiki/graph pipeline.

The result lives on the ``chat_uploads`` document:
``parse_status`` (pending|parsing|done|failed|unsupported), ``parse_markdown``
(≤ 200 000 chars, ``parse_truncated=true`` when cut), ``parse_chars`` (chars
before truncation), ``parse_pages``, ``parse_engine``, ``parse_error``
(≤ 500 chars), ``parse_started_at``, ``parse_finished_at``, ``parse_fallback``
and ``parse_fallback_reason`` (why the primary parser was not used).

Nothing in here raises into the upload response or the turn: every failure is
recorded on the document and logged.
"""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timedelta
from typing import Any

from pymongo import ReturnDocument

from app.assets import hub as asset_hub
from app.core.db import get_db
from app.services.document_parse_pipeline import (
    DELIMITED_EXTS,
    FALLBACK_TIMEOUT_SECONDS,
    HTML_EXTS,
    IMAGE_EXTS,
    LOCAL_PARSER_EXTS,
    TEXT_EXTS,
    UNSUPPORTED_ERROR_MARKERS,
    VISION_OCR_TIMEOUT_SECONDS,
    _decode_bytes,
    _html_to_markdown,
    count_parse_pages,
    document_processing_parse_client,
    parse_ext,
    parse_with_fallback,
)

logger = logging.getLogger(__name__)

COLLECTION = "chat_uploads"
MAX_MARKDOWN_CHARS = 200_000
MAX_ERROR_CHARS = 500
PARSE_TIMEOUT_SECONDS = 180.0
TOTAL_PARSE_TIMEOUT_SECONDS = max(
    PARSE_TIMEOUT_SECONDS + FALLBACK_TIMEOUT_SECONDS,
    VISION_OCR_TIMEOUT_SECONDS + PARSE_TIMEOUT_SECONDS,
)
STALE_PARSING_SECONDS = 600.0
MAX_CONCURRENT_PARSES = 2

STATUS_PENDING = "pending"
STATUS_PARSING = "parsing"
STATUS_DONE = "done"
STATUS_FAILED = "failed"
STATUS_UNSUPPORTED = "unsupported"
PARSE_STATUSES = (STATUS_PENDING, STATUS_PARSING, STATUS_DONE, STATUS_FAILED, STATUS_UNSUPPORTED)

_tasks: set[asyncio.Task[Any]] = set()
_active_by_path: dict[str, asyncio.Task[Any]] = {}
_semaphores: dict[int, asyncio.Semaphore] = {}

_WS_RE = re.compile(r"\s+")


def _now() -> datetime:
    return datetime.utcnow()


def clip_parse_error(value: Any, limit: int = MAX_ERROR_CHARS) -> str:
    text = _WS_RE.sub(" ", str(value or "")).strip()
    if not text:
        text = "unknown_parse_error"
    return text[: max(1, int(limit))]


# ---------------------------------------------------------------------------
# chat_uploads field bundles
# ---------------------------------------------------------------------------


def pending_fields() -> dict[str, Any]:
    return {
        "parse_status": STATUS_PENDING,
        "parse_markdown": "",
        "parse_chars": 0,
        "parse_pages": 0,
        "parse_engine": "",
        "parse_error": "",
        "parse_truncated": False,
        "parse_started_at": None,
        "parse_finished_at": None,
        "parse_asset_id": "",
        "parse_asset_version": 0,
        "parse_fallback": False,
        "parse_fallback_reason": "",
    }


def unsupported_fields(reason: Any, *, finished_at: datetime | None = None) -> dict[str, Any]:
    return {
        **pending_fields(),
        "parse_status": STATUS_UNSUPPORTED,
        "parse_error": clip_parse_error(reason),
        "parse_finished_at": finished_at or _now(),
    }


def failed_fields(error: Any, *, finished_at: datetime | None = None) -> dict[str, Any]:
    return {
        **pending_fields(),
        "parse_status": STATUS_FAILED,
        "parse_error": clip_parse_error(error),
        "parse_finished_at": finished_at or _now(),
    }


def parse_public_view(document: dict[str, Any], object_path: str = "") -> dict[str, Any]:
    """GET /api/chat/uploads/parse response; markdown only for ``done``."""
    status = str(document.get("parse_status") or "")
    if status not in PARSE_STATUSES:
        # Legacy rows written before T-0099 have no parse_* fields yet.
        status = STATUS_PENDING
    view: dict[str, Any] = {
        "object_path": str(object_path or document.get("_id") or ""),
        "status": status,
        "chars": int(document.get("parse_chars") or 0),
        "pages": int(document.get("parse_pages") or 0),
        "truncated": bool(document.get("parse_truncated")),
        "error": str(document.get("parse_error") or ""),
    }
    if status == STATUS_DONE:
        view["markdown"] = str(document.get("parse_markdown") or "")[:MAX_MARKDOWN_CHARS]
        view["fallback"] = bool(document.get("parse_fallback"))
        if view["fallback"]:
            view["fallbackReason"] = str(document.get("parse_fallback_reason") or "")
        if document.get("parse_asset_id"):
            view["assetId"] = str(document.get("parse_asset_id") or "")
            view["assetVersion"] = int(document.get("parse_asset_version") or 0)
    return view


def is_stale_parsing(document: dict[str, Any], *, now: datetime | None = None) -> bool:
    """A ``parsing`` row with no finishing worker (e.g. after a restart)."""
    if str(document.get("parse_status") or "") != STATUS_PARSING:
        return False
    started = document.get("parse_started_at")
    if not isinstance(started, datetime):
        return True
    if started.tzinfo is not None:
        started = started.replace(tzinfo=None)
    current = now or _now()
    if current.tzinfo is not None:
        current = current.replace(tzinfo=None)
    return (current - started).total_seconds() > STALE_PARSING_SECONDS


# ---------------------------------------------------------------------------
# Parsing selection lives in app.services.document_parse_pipeline
# ---------------------------------------------------------------------------


async def _parse_upload_document(document: dict[str, Any]) -> dict[str, Any]:
    """Return {status, markdown?, pages?, engine?, error?, fallback?} for one upload."""
    return await parse_with_fallback(document, timeout_seconds=PARSE_TIMEOUT_SECONDS)


def _semaphore() -> asyncio.Semaphore:
    loop_id = id(asyncio.get_running_loop())
    semaphore = _semaphores.get(loop_id)
    if semaphore is None:
        semaphore = asyncio.Semaphore(MAX_CONCURRENT_PARSES)
        _semaphores[loop_id] = semaphore
    return semaphore


async def _finish_failed(db: Any, object_path: str, error: Any) -> None:
    try:
        await db[COLLECTION].update_one(
            {"_id": object_path},
            {"$set": failed_fields(error)},
        )
    except Exception:  # pragma: no cover - storage failure must not escape
        logger.exception(
            "attachment parse: failed to persist failure",
            extra={"event": "attachment.parse_fail_persist_failed", "object_path": object_path},
        )


async def parse_upload(object_path: str, *, main_id: str = "", user_id: str = "") -> None:
    """Background worker for one upload. Never raises."""
    key = str(object_path or "").strip()
    if not key:
        return
    try:
        db = get_db()
        document = await db[COLLECTION].find_one({"_id": key})
        if not isinstance(document, dict):
            return
        if main_id and str(document.get("main_id") or "") != str(main_id):
            return
        if user_id and str(document.get("user_id") or "") != str(user_id):
            return
        status = str(document.get("parse_status") or "")
        if status in {STATUS_DONE, STATUS_UNSUPPORTED, STATUS_FAILED}:
            return
        stale_cutoff = _now() - timedelta(seconds=STALE_PARSING_SECONDS)
        claimed = await db[COLLECTION].find_one_and_update(
            {
                "_id": key,
                "$or": [
                    {"parse_status": {"$in": [STATUS_PENDING, None]}},
                    {"parse_status": {"$exists": False}},
                    # Recovery: a previous worker died mid-parse (past the
                    # 180 s timeout, so no live worker can still own this row).
                    {"parse_status": STATUS_PARSING, "parse_started_at": {"$lt": stale_cutoff}},
                ],
            },
            {
                "$set": {
                    "parse_status": STATUS_PARSING,
                    "parse_started_at": _now(),
                    "parse_finished_at": None,
                    "parse_error": "",
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        if not isinstance(claimed, dict):
            # Already parsing/done/unsupported (idempotent) or removed.
            return
        async with _semaphore():
            try:
                parsed = await asyncio.wait_for(
                    _parse_upload_document(claimed),
                    timeout=TOTAL_PARSE_TIMEOUT_SECONDS,
                )
            except asyncio.TimeoutError:
                await _finish_failed(db, key, f"parse timeout after {int(TOTAL_PARSE_TIMEOUT_SECONDS)}s")
                logger.warning(
                    "attachment parse timed out",
                    extra={"event": "attachment.parse_timeout", "object_path": key},
                )
                return
            except Exception as exc:  # noqa: BLE001 - parser failures are recorded, never raised
                await _finish_failed(db, key, f"{type(exc).__name__}: {exc}")
                logger.warning(
                    "attachment parse failed",
                    extra={"event": "attachment.parse_failed", "object_path": key, "error": str(exc)[:300]},
                )
                return
        outcome = str((parsed or {}).get("status") or "")
        if outcome == STATUS_DONE:
            markdown = str(parsed.get("markdown") or "").strip()
            if not markdown:
                await _finish_failed(db, key, "empty_content")
                return
            total_chars = len(markdown)
            truncated = total_chars > MAX_MARKDOWN_CHARS
            pages = int(parsed.get("pages") or 0)
            engine = str(parsed.get("engine") or "document_parser")[:100]
            used_fallback = bool(parsed.get("fallback"))
            fallback_reason = str(parsed.get("primary_error") or "")[:MAX_ERROR_CHARS] if used_fallback else ""
            # The full parsed text lives in object storage as a derived asset
            # whose parent is the uploaded source. The preview on chat_uploads
            # stays truncated for backwards compatibility.
            source_asset_id = str(document.get("source_asset_id") or "")
            try:
                stem = str(document.get("filename") or "document")
                if "." in stem:
                    stem = stem.rsplit(".", 1)[0]
                derived, derived_version = await asset_hub.get_hub().create_asset(
                    main_id=str(document.get("main_id") or main_id or ""),
                    user_id=str(document.get("user_id") or user_id or ""),
                    role="derived",
                    kind="markdown",
                    title=f"{document.get('filename') or '文档'} · 解析文本",
                    content=markdown,
                    mime="text/markdown; charset=utf-8",
                    filename=f"{stem}.md",
                    author="parser",
                    summary=f"解析自 {document.get('filename') or '文档'} · {pages} 页",
                    producer={
                        "type": "parser", "name": engine, "version": str(parsed.get("parser_version") or ""),
                        "fallback": used_fallback, "primary_error": fallback_reason,
                    },
                    source_asset_id=source_asset_id,
                    source_version=1 if source_asset_id else None,
                    relation="parsed_from" if source_asset_id else "",
                    visible=False,
                )
            except Exception as exc:  # noqa: BLE001
                logger.exception("attachment parse asset persist failed object_path=%s", key)
                await _finish_failed(db, key, f"parse_asset_persist_failed: {type(exc).__name__}: {str(exc)[:200]}")
                return
            parse_asset_id = str(derived["_id"])
            parse_asset_version = int(derived_version["version"])
            await db[COLLECTION].update_one(
                {"_id": key},
                {
                    "$set": {
                        "parse_status": STATUS_DONE,
                        "parse_markdown": markdown[:MAX_MARKDOWN_CHARS],
                        "parse_chars": total_chars,
                        "parse_pages": pages,
                        "parse_engine": engine,
                        "parse_error": "",
                        "parse_truncated": truncated,
                        "parse_finished_at": _now(),
                        "parse_asset_id": parse_asset_id,
                        "parse_asset_version": parse_asset_version,
                        "parse_fallback": used_fallback,
                        "parse_fallback_reason": fallback_reason,
                    }
                },
            )
            logger.info(
                "attachment parsed",
                extra={
                    "event": "attachment.parse_done",
                    "object_path": key,
                    "chars": total_chars,
                    "pages": pages,
                    "truncated": truncated,
                    "engine": engine,
                    "asset_id": parse_asset_id,
                    "fallback": used_fallback,
                    "primary_error": fallback_reason,
                },
            )
            return
        if outcome == STATUS_UNSUPPORTED:
            await db[COLLECTION].update_one(
                {"_id": key},
                {"$set": unsupported_fields(str((parsed or {}).get("error") or "unsupported"))},
            )
            logger.info(
                "attachment parse unsupported",
                extra={"event": "attachment.parse_unsupported", "object_path": key},
            )
            return
        await _finish_failed(db, key, str((parsed or {}).get("error") or "missing_markdown"))
    except Exception as exc:  # noqa: BLE001 - the background task must never surface an exception
        logger.exception(
            "attachment parse worker crashed",
            extra={"event": "attachment.parse_crashed", "object_path": key, "error": str(exc)[:300]},
        )
        try:
            await _finish_failed(get_db(), key, f"{type(exc).__name__}: {exc}")
        except Exception:  # pragma: no cover
            pass


def start_parse_task(object_path: str, *, main_id: str = "", user_id: str = "") -> asyncio.Task[Any] | None:
    """Schedule :func:`parse_upload` once per object_path on this event loop."""
    key = str(object_path or "").strip()
    if not key:
        return None
    existing = _active_by_path.get(key)
    if existing is not None and not existing.done():
        return existing
    try:
        task = asyncio.create_task(parse_upload(key, main_id=main_id, user_id=user_id), name=f"attachment-parse:{key[-32:]}")
    except RuntimeError:  # no running loop (sync callers): nothing scheduled
        return None
    _active_by_path[key] = task
    _tasks.add(task)

    def _on_done(done: asyncio.Task[Any]) -> None:
        _tasks.discard(done)
        if _active_by_path.get(key) is done:
            _active_by_path.pop(key, None)
        if done.cancelled():
            return
        exc = done.exception()
        if exc is not None:  # pragma: no cover - parse_upload swallows its own errors
            logger.error(
                "attachment parse task raised",
                extra={"event": "attachment.parse_task_raised", "object_path": key, "error": str(exc)[:300]},
            )

    task.add_done_callback(_on_done)
    return task


def is_parse_task_active(object_path: str) -> bool:
    task = _active_by_path.get(str(object_path or "").strip())
    return task is not None and not task.done()
