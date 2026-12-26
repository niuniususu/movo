"""Platform attachment parsing for chat uploads (T-0099 §1.1).

``POST /api/chat/upload-document`` stores the original file exactly as before
and then schedules :func:`parse_upload` on the event loop (bounded by a
semaphore, never blocking the upload response).  The parser is the existing
``DocumentParserService.parse_document`` (the one knowledge already uses) with
a local fast path for plain-text/markdown/html/delimited files; images are
marked ``unsupported`` (OCR is not wired into this layer yet).

The result lives on the ``chat_uploads`` document:
``parse_status`` (pending|parsing|done|failed|unsupported), ``parse_markdown``
(≤ 200 000 chars, ``parse_truncated=true`` when cut), ``parse_chars`` (chars
before truncation), ``parse_pages``, ``parse_engine``, ``parse_error``
(≤ 500 chars), ``parse_started_at``, ``parse_finished_at``.

Nothing in here raises into the upload response or the turn: every failure is
recorded on the document and logged.
"""
from __future__ import annotations

import asyncio
import html as _html_lib
import logging
import re
from datetime import datetime, timedelta
from typing import Any

from pymongo import ReturnDocument

from app.core.db import get_db
from app.services.document_parser import DocumentParserService
from app.utils.object_storage import ObjectStorageClient

logger = logging.getLogger(__name__)

COLLECTION = "chat_uploads"
MAX_MARKDOWN_CHARS = 200_000
MAX_ERROR_CHARS = 500
PARSE_TIMEOUT_SECONDS = 180.0
STALE_PARSING_SECONDS = 240.0
MAX_CONCURRENT_PARSES = 2

STATUS_PENDING = "pending"
STATUS_PARSING = "parsing"
STATUS_DONE = "done"
STATUS_FAILED = "failed"
STATUS_UNSUPPORTED = "unsupported"
PARSE_STATUSES = (STATUS_PENDING, STATUS_PARSING, STATUS_DONE, STATUS_FAILED, STATUS_UNSUPPORTED)

TEXT_EXTS = {"txt", "md", "markdown"}
HTML_EXTS = {"html", "htm"}
DELIMITED_EXTS = {"csv", "tsv"}
IMAGE_EXTS = {"png", "jpg", "jpeg", "webp", "gif", "bmp", "tif", "tiff", "heic", "heif"}
# Formats DocumentParserService can parse locally from the stored bytes.
LOCAL_PARSER_EXTS = {"pdf", "docx", "pptx", "xlsx", "xlsm", "xls", "csv", "tsv"}
UNSUPPORTED_ERROR_MARKERS = {"local_fallback_unsupported", "missing_DOC_PARSER_API_URL"}

_tasks: set[asyncio.Task[Any]] = set()
_active_by_path: dict[str, asyncio.Task[Any]] = {}
_semaphores: dict[int, asyncio.Semaphore] = {}

_PAGE_HEADING_RE = re.compile(r"(?m)^#{1,3}\s*Page\s+\d+\b")
_SCRIPT_STYLE_RE = re.compile(r"<(script|style)\b[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
_BLOCK_END_RE = re.compile(r"</(?:p|div|h[1-6]|li|tr|section|article|table|ul|ol|blockquote|pre)\s*>", re.IGNORECASE)
_BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def _now() -> datetime:
    return datetime.utcnow()


def parse_ext(filename: Any, object_path: Any = "") -> str:
    token = str(filename or "").strip().lower()
    if "." in token:
        return token.rsplit(".", 1)[-1]
    name = str(object_path or "").strip().lower().rsplit("/", 1)[-1]
    return name.rsplit(".", 1)[-1] if "." in name else ""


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
# Parsing (pure-ish helpers)
# ---------------------------------------------------------------------------


def _decode_bytes(content: bytes) -> str:
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return content.decode(encoding)
        except (UnicodeDecodeError, UnicodeError):
            continue
    return content.decode("utf-8", errors="replace")


def _html_to_markdown(text: str) -> str:
    cleaned = _SCRIPT_STYLE_RE.sub("", str(text or ""))
    cleaned = _BR_RE.sub("\n", cleaned)
    cleaned = _BLOCK_END_RE.sub("\n", cleaned)
    cleaned = _TAG_RE.sub("", cleaned)
    cleaned = _html_lib.unescape(cleaned)
    lines = [line.strip() for line in cleaned.splitlines()]
    return "\n".join(line for line in lines if line).strip()


def _pages_from_mapping(mapping: Any) -> int:
    if not isinstance(mapping, dict):
        return 0
    pages = mapping.get("pages")
    if isinstance(pages, list) and pages:
        return len(pages)
    nested = mapping.get("structured_content")
    if isinstance(nested, dict):
        inner = nested.get("pages")
        if isinstance(inner, list) and inner:
            return len(inner)
    original = mapping.get("original_parsed_content")
    if isinstance(original, dict):
        chunks = original.get("pageChunkData")
        if isinstance(chunks, list) and chunks:
            return len(chunks)
    return 0


def _pages_from_raw_chunks(mapping: Any) -> int:
    """Page count from parser chunks (T-0101 F2): the synchronous document
    parser (docling) reports markdown + rawChunks with ``pageNo`` but no
    ``pages`` list, so ``_pages_from_mapping`` alone falls back to 1."""
    if not isinstance(mapping, dict):
        return 0
    chunk_lists: list[Any] = [mapping.get("raw_chunks"), mapping.get("rawChunks")]
    nested = mapping.get("structured_content")
    if isinstance(nested, dict):
        chunk_lists.extend([nested.get("raw_chunks"), nested.get("rawChunks")])
    pages: set[int] = set()
    for chunks in chunk_lists:
        if not isinstance(chunks, list):
            continue
        for chunk in chunks:
            if not isinstance(chunk, dict):
                continue
            raw_page = chunk.get("pageNo")
            if raw_page is None:
                metadata = chunk.get("metadata")
                anchor = metadata.get("sourceAnchor") if isinstance(metadata, dict) else None
                raw_page = anchor.get("pageNo") if isinstance(anchor, dict) else None
            try:
                page_no = int(raw_page)
            except (TypeError, ValueError):
                continue
            if page_no > 0:
                pages.add(page_no)
    return len(pages)


def count_parse_pages(result: dict[str, Any], markdown: str) -> int:
    for candidate in (result, result.get("structured_content"), result.get("raw_response")):
        count = _pages_from_mapping(candidate)
        if count:
            return count
    for candidate in (result, result.get("structured_content"), result.get("raw_response")):
        count = _pages_from_raw_chunks(candidate)
        if count:
            return count
    headings = len(_PAGE_HEADING_RE.findall(str(markdown or "")))
    if headings:
        return headings
    return 1 if str(markdown or "").strip() else 0


async def _parse_upload_document(document: dict[str, Any]) -> dict[str, Any]:
    """Return {status, markdown?, pages?, engine?, error?} for one upload."""
    object_path = str(document.get("_id") or "")
    filename = str(document.get("filename") or "").strip()
    content_type = str(document.get("content_type") or "").strip()
    ext = parse_ext(filename, object_path)

    if content_type.lower().startswith("image/") or ext in IMAGE_EXTS:
        return {"status": STATUS_UNSUPPORTED, "error": "image_ocr_unsupported"}

    uploader = ObjectStorageClient()
    if ext in TEXT_EXTS or ext in HTML_EXTS or ext in DELIMITED_EXTS:
        content = await asyncio.to_thread(uploader.read_bytes, object_path)
        if ext in TEXT_EXTS:
            markdown = _decode_bytes(content).strip()
            engine = "local_text"
        elif ext in HTML_EXTS:
            markdown = _html_to_markdown(_decode_bytes(content))
            engine = "local_html"
        else:
            delimiter = "\t" if ext == "tsv" else ","
            built = await asyncio.to_thread(
                DocumentParserService._build_markdown_from_local_delimited_bytes,
                content,
                filename=filename or f"document.{ext}",
                delimiter=delimiter,
            )
            markdown = str(built or "").strip() or _decode_bytes(content).strip()
            engine = "local_delimited"
        if not markdown:
            return {"status": STATUS_FAILED, "error": "empty_content"}
        return {"status": STATUS_DONE, "markdown": markdown, "pages": 1, "engine": engine}

    result: Any = await DocumentParserService().parse_document(
        document={
            "object_path": object_path,
            "filename": filename or "document",
            "content_type": content_type,
        },
        enable_ocr=False,
        timeout_seconds=PARSE_TIMEOUT_SECONDS,
    )
    if not isinstance(result, dict):
        return {"status": STATUS_FAILED, "error": "parser_returned_no_result"}
    markdown = str(result.get("markdown") or "").strip()
    if not result.get("ok") or not markdown:
        raw_error = str(result.get("error") or "").strip()
        if raw_error in UNSUPPORTED_ERROR_MARKERS and ext not in LOCAL_PARSER_EXTS:
            return {"status": STATUS_UNSUPPORTED, "error": raw_error}
        return {"status": STATUS_FAILED, "error": raw_error or "missing_markdown"}
    engine = str(result.get("parser") or "document_parser").strip()[:100] or "document_parser"
    return {
        "status": STATUS_DONE,
        "markdown": markdown,
        "pages": count_parse_pages(result, markdown),
        "engine": engine,
    }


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
                parsed = await asyncio.wait_for(_parse_upload_document(claimed), timeout=PARSE_TIMEOUT_SECONDS)
            except asyncio.TimeoutError:
                await _finish_failed(db, key, f"parse timeout after {int(PARSE_TIMEOUT_SECONDS)}s")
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
