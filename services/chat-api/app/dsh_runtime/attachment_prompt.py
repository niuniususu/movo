"""Attachment parse summaries for the model prompt (T-0099 §1.1).

The DSH runtime host renders ``turn_context`` attachments through its own
strict whitelist (object_path/filename/content_type/size/local_path), so the
parse status/excerpt is appended to the text of the outgoing user turn by the
chat-api side instead.  This does not touch the persisted message structure:
the user message keeps the original ``documents[]``; only the prompt sent to
the kernel carries the extra section.

Excerpt limits: at most 4000 characters per document and 12000 characters per
turn across ``parsed_excerpt`` values.  When an excerpt is cut a ``note`` says
"已截断，共 N 字，可用 document_parse 获取全文".  ``failed`` / ``pending`` /
``parsing`` / ``unsupported`` entries get a short explanation instead of
content.  Every lookup or formatting failure only means "no section".
"""
from __future__ import annotations

import json
import logging
from typing import Any

from app.core.db import get_db

logger = logging.getLogger(__name__)

COLLECTION = "chat_uploads"
PER_DOCUMENT_EXCERPT_CHARS = 4000
TURN_EXCERPT_CHARS = 12000
MAX_PROMPT_DOCUMENTS = 20

_HEADER = (
    "\n\nMOVO attachment parse summaries for this turn"
    " (platform pre-parsed the uploaded attachments; each entry carries parse_status and parsed_excerpt. "
    "Excerpts are limited to 4000 characters per document and 12000 characters per turn; "
    "when note says 已截断, call document_parse for the full content. Do not invent file contents):\n"
)


def _status_message(status: str, error: str) -> str:
    if status in {"pending", "parsing"}:
        return "附件仍在后台解析中，暂无可用摘要；请稍后重试或调用 document_parse 获取内容。"
    if status == "failed":
        return f"附件解析失败：{error or '未知原因'}；可调用 document_parse 重试解析。"
    if status == "unsupported":
        return f"平台暂不支持解析该附件（{error or 'unsupported'}）；可调用 document_parse 尝试解析。"
    return "未找到该附件的平台解析记录；可调用 document_parse 获取内容。"


def build_parse_entries(
    documents: Any,
    records_by_path: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Pure builder for the per-attachment prompt entries (budget-bounded)."""
    entries: list[dict[str, Any]] = []
    remaining = TURN_EXCERPT_CHARS
    for item in list(documents or [])[:MAX_PROMPT_DOCUMENTS]:
        if not isinstance(item, dict):
            continue
        object_path = str(item.get("object_path") or "").strip()
        if not object_path:
            continue
        filename = str(item.get("filename") or "")[:200]
        record = records_by_path.get(object_path)
        if not isinstance(record, dict):
            status = "missing"
            error = ""
            markdown = ""
            total_chars = 0
        else:
            status = str(record.get("parse_status") or "pending")
            if status not in {"pending", "parsing", "done", "failed", "unsupported"}:
                status = "pending"
            error = str(record.get("parse_error") or "")[:500]
            markdown = str(record.get("parse_markdown") or "") if status == "done" else ""
            total_chars = int(record.get("parse_chars") or len(markdown))
        entry: dict[str, Any] = {
            "filename": filename,
            "object_path": object_path,
            "parse_status": status,
        }
        if status == "done":
            entry["chars"] = total_chars
            entry["pages"] = int((record or {}).get("parse_pages") or 0)
            allowed = min(PER_DOCUMENT_EXCERPT_CHARS, max(0, remaining))
            excerpt = markdown[:allowed]
            remaining -= len(excerpt)
            entry["parsed_excerpt"] = excerpt
            if allowed < len(markdown):
                entry["truncated"] = True
                entry["note"] = f"已截断，共 {total_chars} 字，可用 document_parse 获取全文"
        else:
            if error and status in {"failed", "unsupported"}:
                entry["error"] = error
            message = _status_message(status, error)
            allowed = min(len(message), max(0, remaining))
            entry["parsed_excerpt"] = message[:allowed]
            remaining -= len(entry["parsed_excerpt"])
            if status == "missing" and allowed == 0:
                entry["note"] = "本回合附件摘要额度已用尽，可用 document_parse 获取全文"
        entries.append(entry)
    return entries


def render_attachment_prompt(entries: list[dict[str, Any]]) -> str:
    if not entries:
        return ""
    return _HEADER + json.dumps(entries, ensure_ascii=False)


def compose_outgoing_text(
    text: str,
    prompt: str,
    references: str,
    delivery_prompt: str,
    attachment_context: str = "",
) -> str:
    """Assemble the kernel-facing user text; ``/compact`` stays untouched."""
    if str(text or "").strip() == "/compact":
        return text
    return f"{prompt or ''}{references or ''}{delivery_prompt or ''}{attachment_context or ''}"


async def attachment_parse_prompt(
    documents: Any,
    *,
    main_id: str,
    user_id: str,
) -> str:
    """Look up parse records owned by main/user and render the prompt section."""
    docs = [item for item in list(documents or []) if isinstance(item, dict)]
    paths: list[str] = []
    for item in docs[:MAX_PROMPT_DOCUMENTS]:
        path = str(item.get("object_path") or "").strip()
        if path and path not in paths:
            paths.append(path)
    if not paths:
        return ""
    records: dict[str, dict[str, Any]] = {}
    try:
        cursor = get_db()[COLLECTION].find(
            {"_id": {"$in": paths}, "main_id": str(main_id or ""), "user_id": str(user_id or "")}
        )
        async for record in cursor:
            records[str(record.get("_id") or "")] = record
    except Exception:  # noqa: BLE001 - prompt enrichment must never break the turn
        logger.warning(
            "attachment parse summary lookup failed",
            extra={"event": "attachment.parse_prompt_lookup_failed"},
            exc_info=True,
        )
        return ""
    try:
        return render_attachment_prompt(build_parse_entries(docs, records))
    except Exception:  # noqa: BLE001
        logger.warning(
            "attachment parse summary rendering failed",
            extra={"event": "attachment.parse_prompt_render_failed"},
            exc_info=True,
        )
        return ""
