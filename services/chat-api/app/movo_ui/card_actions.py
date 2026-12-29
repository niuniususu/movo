"""User-message card action parsing (one contract + legacy compatibility).

New frontend turns send every card event as ``[块提交] {blockId, actionKey, values}``
(standard blocks, A2UI action.event buttons and custom component emits alike).
Messages created before this change still carry ``[A2UI action] ...`` or
``[组件操作] {componentId, action, data}``; this module keeps ONE version of
read compatibility by translating them into the same normalized event shape.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

BLOCK_SUBMISSION_MARKER = "[块提交]"
LEGACY_COMPONENT_MARKER = "[组件操作]"
LEGACY_A2UI_PREFIX = "[A2UI action]"
LEGACY_CARD_MARKERS = (LEGACY_COMPONENT_MARKER, LEGACY_A2UI_PREFIX)

_BLOCK_ID_RE = re.compile(r"^[A-Za-z0-9_-]{3,64}$")


def _decode_object(text: str, start: int) -> dict[str, Any] | None:
    try:
        value, _ = json.JSONDecoder().raw_decode(text[start:])
    except (TypeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def parse_block_submission(text: Any) -> dict[str, Any] | None:
    """Parse the standard ``[块提交] {blockId, actionKey, values}`` message."""
    raw = str(text or "")
    for match in re.finditer(re.escape(BLOCK_SUBMISSION_MARKER) + r"\s*\{", raw):
        payload = _decode_object(raw, match.end() - 1)
        if payload is None:
            continue
        block_id = str(payload.get("blockId") or "").strip()
        action_key = str(payload.get("actionKey") or "").strip()
        if not block_id or not action_key:
            continue
        values = payload.get("values")
        return {
            "blockId": block_id,
            "actionKey": action_key,
            "values": values if isinstance(values, dict) else {},
            "source": "block",
            "legacy": False,
        }
    return None


def parse_legacy_component_action(text: Any) -> dict[str, Any] | None:
    """Translate a historic ``[组件操作] {componentId, action, data}`` message."""
    raw = str(text or "").strip()
    if not raw.startswith(LEGACY_COMPONENT_MARKER):
        return None
    rest = raw[len(LEGACY_COMPONENT_MARKER):].lstrip()
    if not rest.startswith("{"):
        return None
    payload = _decode_object(rest, 0)
    if payload is None:
        return None
    component_id = str(payload.get("componentId") or "").strip()
    action = str(payload.get("action") or "").strip()
    if not component_id or not action:
        return None
    data = payload.get("data")
    return {
        "blockId": "",
        "actionKey": action,
        "values": {"componentId": component_id, "action": action, "data": data},
        "source": "component",
        "legacy": True,
        "componentId": component_id,
    }


def parse_legacy_a2ui_action(text: Any) -> dict[str, Any] | None:
    """Translate a historic ``[A2UI action] ...```json {...}`` message."""
    raw = str(text or "").strip()
    if not raw.startswith(LEGACY_A2UI_PREFIX):
        return None
    rest = raw[len(LEGACY_A2UI_PREFIX):]
    open_match = re.search(r"(?:^|\r?\n)[ \t]*```json[^\S\r\n]*\r?\n", rest, re.IGNORECASE)
    if open_match is None:
        return None
    body_start = open_match.end()
    close = rest.rfind("```")
    if close < body_start:
        return None
    try:
        block = json.loads(rest[body_start:close].strip())
    except (TypeError, ValueError):
        return None
    action = block.get("action") if isinstance(block, dict) else None
    if not isinstance(action, dict):
        return None
    name = str(action.get("name") or "").strip()
    if not name:
        return None
    user_message = str(action.get("userMessage") or "").strip() or rest[: open_match.start()].strip()
    values: dict[str, Any] = {
        "surfaceId": str(action.get("surfaceId") or "").strip(),
        "sourceComponentId": str(action.get("sourceComponentId") or "").strip(),
        "context": action.get("context") if isinstance(action.get("context"), dict) else {},
    }
    if action.get("timestamp"):
        values["timestamp"] = str(action.get("timestamp"))
    if user_message:
        values["userMessage"] = user_message
    return {
        "blockId": "",
        "actionKey": name,
        "values": values,
        "source": "a2ui",
        "legacy": True,
    }


def parse_card_action(text: Any) -> dict[str, Any] | None:
    """One normalized event for new ``[块提交]`` and the two legacy card formats."""
    parsed = parse_block_submission(text)
    if parsed is not None:
        return parsed
    parsed = parse_legacy_component_action(text)
    if parsed is not None:
        return parsed
    return parse_legacy_a2ui_action(text)


def block_id_from_text(text: Any) -> str:
    """Synchronous blockId extraction for the standard message (legacy has none)."""
    parsed = parse_block_submission(text)
    return parsed["blockId"] if parsed else ""


async def resolve_block_id(tenant_id: str, conversation_id: str | None, text: Any) -> str:
    """Resolve the owning block for new AND legacy card action messages."""
    parsed = parse_card_action(text)
    if parsed is None:
        return ""
    block_id = str(parsed.get("blockId") or "").strip()
    if block_id and _BLOCK_ID_RE.match(block_id):
        return block_id
    if not conversation_id:
        return ""
    try:
        from app.core.db import get_db

        coll = get_db()["movo_ui_blocks"]
        base = {"main_id": tenant_id, "conversationId": conversation_id}
        if parsed.get("source") == "component":
            component_id = str(parsed.get("componentId") or "")
            doc = await coll.find_one({**base, "type": "component", "payload.componentId": component_id})
            return str((doc or {}).get("_id") or "") if isinstance(doc, dict) else ""
        if parsed.get("source") == "a2ui":
            surface_id = str((parsed.get("values") or {}).get("surfaceId") or "")
            if not surface_id:
                return ""
            cursor = coll.find({**base, "type": "a2ui"})
            async for doc in cursor:
                payload = doc.get("payload") if isinstance(doc, dict) else None
                surfaces = payload.get("surfaces") if isinstance(payload, dict) else None
                if isinstance(surfaces, list) and any(isinstance(s, dict) and str(s.get("surfaceId") or "") == surface_id for s in surfaces):
                    return str(doc.get("_id") or "")
    except Exception:  # noqa: BLE001 - routing must never break the turn
        logger.exception("failed to resolve legacy card action block")
    return ""
