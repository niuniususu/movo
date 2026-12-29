"""ui_block capability: let the model render MOVO business blocks.

One call renders (or updates / removes) exactly one block. The block is
validated and stored by `app.movo_ui.blocks`; the tool result carries
`__movo_ui:{type:'block', blockId}` so the existing chat-api pipeline
(`handle_tool_ui`) attaches a small public directive to the tool event.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from app.movo_ui import blocks as block_hub

if TYPE_CHECKING:  # runtime/__init__ imports catalog, which imports this module's schema
    from app.enterprise_capabilities.runtime.contracts import CapabilityExecutionContext

logger = logging.getLogger(__name__)

BLOCK_ID_SCHEMA = {
    "type": "string",
    "pattern": "^[A-Za-z0-9_-]{3,64}$",
    "description": "Stable block id. Reuse the same id to update a block in place; a new id creates a new block.",
}


def _action_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "key": {
                "type": "string",
                "minLength": 1,
                "maxLength": block_hub.MAX_ACTION_KEY_CHARS,
                "description": "Action key, unique inside this block. For interaction blocks the user's submission arrives with this actionKey.",
            },
            "label": {"type": "string", "minLength": 1, "maxLength": block_hub.MAX_ACTION_LABEL_CHARS},
            "style": {"type": "string", "enum": list(block_hub.BLOCK_ACTION_STYLES), "default": "default"},
            "kind": {"type": "string", "enum": list(block_hub.BLOCK_ACTION_KINDS)},
            "prompt": {"type": "string", "maxLength": block_hub.MAX_ACTION_PROMPT_CHARS, "description": "send_prompt: the follow-up user prompt to send to the Agent."},
            "artifactId": {"type": "string", "maxLength": block_hub.MAX_ARTIFACT_ID_CHARS, "description": "open_artifact / export_artifact: the MOVO artifact id."},
            "version": {"type": "integer", "minimum": 1, "description": "open_artifact / export_artifact: optional artifact version."},
            "format": {"type": "string", "maxLength": block_hub.MAX_ACTION_FORMAT_CHARS, "description": "export_artifact: required export format (for example pdf/docx/xlsx/html/md); optional for open_artifact."},
            "url": {"type": "string", "maxLength": block_hub.MAX_URL_CHARS, "description": "open_url: plain http/https URL only (javascript:/data: are rejected)."},
            "text": {"type": "string", "maxLength": block_hub.MAX_COPY_TEXT_CHARS, "description": "copy: text to put on the clipboard."},
            "panel": {
                "type": "object",
                "description": "open_panel: inline panel definition.",
                "properties": {
                    "kind": {"type": "string", "enum": list(block_hub.BLOCK_PANEL_KINDS)},
                    "title": {"type": "string", "maxLength": block_hub.MAX_META_TITLE_CHARS},
                    "subtitle": {"type": "string", "maxLength": block_hub.MAX_META_SUBTITLE_CHARS},
                    "payload": {"type": "object"},
                },
                "required": ["kind", "payload"],
                "additionalProperties": False,
            },
        },
        "required": ["key", "label", "kind"],
        "additionalProperties": False,
    }


def ui_block_input_schema() -> dict[str, Any]:
    """JSON schema for the `ui_block` tool (complete envelope + op/remove)."""
    block_schema: dict[str, Any] = {
        "type": "object",
        "description": "One complete block envelope. For upsert the same id replaces the block in place.",
        "properties": {
            "id": BLOCK_ID_SCHEMA,
            "type": {
                "type": "string",
                "enum": [spec["type"] for spec in block_hub.BLOCK_SPECS],
                "description": "One of the 48 whitelisted block types (metrics, table, chart, task, confirm, form, choice, action-entry, ...).",
            },
            "family": {
                "type": "string",
                "enum": list(block_hub.BLOCK_FAMILIES),
                "description": "Optional; must equal the family of the chosen type (server fills it when omitted).",
            },
            "meta": {
                "type": "object",
                "description": "Optional display meta: title/subtitle/icon/tone.",
                "properties": {
                    "title": {"type": "string", "maxLength": block_hub.MAX_META_TITLE_CHARS},
                    "subtitle": {"type": "string", "maxLength": block_hub.MAX_META_SUBTITLE_CHARS},
                    "icon": {"type": "string", "maxLength": block_hub.MAX_META_ICON_CHARS},
                    "tone": {"type": "string", "enum": list(block_hub.BLOCK_TONES)},
                },
                "additionalProperties": False,
            },
            "state": {
                "type": "string",
                "enum": list(block_hub.BLOCK_STATES),
                "description": "Shared state; must also be allowed for the chosen type. Omit to use the type's default state.",
            },
            "payload": {
                "type": "object",
                "description": "Type-specific JSON data (max 200000 chars). Follow the type's payload contract; never include HTML shells or scripts.",
                "additionalProperties": True,
            },
            "actions": {
                "type": "array",
                "maxItems": block_hub.MAX_ACTIONS,
                "description": "Optional action buttons (at most 8).",
                "items": _action_schema(),
            },
        },
        "required": ["id", "type", "payload"],
        "additionalProperties": True,
    }
    return {
        "type": "object",
        "properties": {
            "op": {
                "type": "string",
                "enum": ["upsert", "remove"],
                "default": "upsert",
                "description": "upsert (default): create or replace the block; remove: delete it by blockId.",
            },
            "block": block_schema,
            "blockId": {
                **BLOCK_ID_SCHEMA,
                "description": "For remove: the block id to delete. For upsert it may supply the id when block.id is omitted.",
            },
            # Models sometimes pass the envelope fields at the top level
            # instead of nesting them under `block`. Accept that shape so a
            # harmless wrapping difference does not fail a user-visible card.
            "id": block_schema["properties"]["id"],
            "type": block_schema["properties"]["type"],
            "family": block_schema["properties"]["family"],
            "meta": block_schema["properties"]["meta"],
            "state": block_schema["properties"]["state"],
            "payload": block_schema["properties"]["payload"],
            "actions": block_schema["properties"]["actions"],
        },
        "additionalProperties": False,
    }


def _next_hint(block: dict[str, Any]) -> str:
    family = str(block.get("family") or "")
    state = str(block.get("state") or "")
    if family == block_hub.INTERACTION_FAMILY and state == "pending":
        return (
            "块已渲染，等待用户在卡片上提交。不要重复 upsert 同一 blockId，也不要伪造用户提交；"
            "用户提交后服务端会记录 response 并把 state 改为 submitted。请用简短文字提示用户确认或填写，不要复述整块 payload。"
        )
    if family == block_hub.INTERACTION_FAMILY and state == "submitted":
        return "该交互块已提交并锁定，不要再次提交同一 blockId；需要新交互时创建新的 blockId。"
    if state not in block_hub.BLOCK_TERMINAL_STATES:
        return (
            "块已渲染，前端会轮询同一 blockId。继续用相同 blockId 调用 ui_block 原地更新进度/状态/数据"
            "（seq/version 自动递增）；完成后把 state 设为终态（如 done/failed），不要新建另一个块。"
        )
    return (
        "块已渲染。用一两句简短文字补充要点即可，不要在回复里逐字复述整块 payload，也不要为同一内容再建一个块；"
        "需要更新时用同一 blockId 再次调用 ui_block。"
    )


def _error_result(exc: block_hub.BlockError) -> dict[str, Any]:
    return {
        "success": False,
        "ok": False,
        "code": exc.code,
        "message": exc.message,
        "next": "修正参数后重试；若该交互块已提交或过期，不能再次提交，请创建新的 blockId。",
    }


_ENVELOPE_KEYS = ("id", "type", "family", "meta", "state", "payload", "actions")


def _block_envelope(args: dict[str, Any]) -> dict[str, Any] | None:
    """Return the block envelope from the nested or flat tool-argument shape."""
    nested = args.get("block")
    if isinstance(nested, dict):
        return nested
    flat = {key: args[key] for key in _ENVELOPE_KEYS if key in args}
    if "id" in flat or "type" in flat or "payload" in flat:
        return flat
    return None


async def _upsert_in_current_scope(
    raw: dict[str, Any],
    *,
    context: "CapabilityExecutionContext",
    agent_key: str,
    agent_version: int | None,
) -> tuple[dict[str, Any], str]:
    """Upsert a model-chosen block id, scoping it to this conversation on conflict.

    Returns the saved block and the original requested id (which differs from
    the saved id when a remap happened). The first write keeps the readable id;
    only a real cross-scope collision pays the scoped suffix.
    """
    kwargs = dict(
        main_id=context.tenant_id,
        user_id=context.user_id,
        conversation_id=context.conversation_id,
        message_id=context.message_id,
        tool_call_id=context.action_id,
        action_id=context.action_id,
        agent_key=agent_key,
        agent_version=agent_version,
    )
    requested_id = str(raw.get("id") or "").strip()
    try:
        return await block_hub.upsert_block(raw, **kwargs), requested_id
    except block_hub.BlockError as exc:
        if exc.code != "block_id_conflict" or not str(context.conversation_id or "").strip():
            raise
        scoped_id = block_hub.scoped_block_id(requested_id, conversation_id=context.conversation_id)
        if not scoped_id or scoped_id == requested_id:
            raise
        saved = await block_hub.upsert_block({**raw, "id": scoped_id}, **kwargs)
        return saved, requested_id


async def ui_block(arguments: dict[str, Any], context: "CapabilityExecutionContext") -> dict[str, Any]:
    """Render/update/remove exactly one business block in the current conversation."""
    args = arguments if isinstance(arguments, dict) else {}
    op = str(args.get("op") or "upsert").strip().lower()
    if op not in ("upsert", "remove"):
        return {
            "success": False,
            "ok": False,
            "code": "invalid_op",
            "message": "op must be 'upsert' or 'remove'",
            "next": "Use op='upsert' with block, or op='remove' with blockId.",
        }
    raw_block_id = args.get("blockId")
    if raw_block_id is not None and not isinstance(raw_block_id, str):
        return {
            "success": False,
            "ok": False,
            "code": "invalid_block_id",
            "message": "blockId must be a string",
            "next": "Pass a blockId matching ^[A-Za-z0-9_-]{3,64}$.",
        }
    block_id_arg = (raw_block_id or "").strip()
    turn = context.turn_context if isinstance(context.turn_context, dict) else {}
    agent_key = str(turn.get("agent_key") or turn.get("agentKey") or "").strip()
    agent_version = turn.get("agent_version")
    if isinstance(agent_version, bool) or not isinstance(agent_version, int):
        agent_version = None

    try:
        if op == "remove":
            raw_block = _block_envelope(args)
            if not block_id_arg and isinstance(raw_block, dict) and isinstance(raw_block.get("id"), str):
                block_id_arg = raw_block["id"].strip()
            if not block_id_arg:
                raise block_hub.BlockError("invalid_block_id", 400, "blockId is required for remove")
            conversation_id = str(context.conversation_id or "").strip()
            removed = await block_hub.remove_block(
                block_id_arg,
                main_id=context.tenant_id,
                user_id=context.user_id,
                conversation_id=conversation_id,
            )
            if removed is None and conversation_id:
                scoped_id = block_hub.scoped_block_id(block_id_arg, conversation_id=conversation_id)
                if scoped_id != block_id_arg:
                    removed = await block_hub.remove_block(
                        scoped_id,
                        main_id=context.tenant_id,
                        user_id=context.user_id,
                        conversation_id=conversation_id,
                    )
                    if removed is not None:
                        block_id_arg = scoped_id
            return {
                "success": True,
                "ok": True,
                "removed": removed is not None,
                "blockId": block_id_arg,
                "next": (
                    "该块已从会话移除，不要再引用它的 blockId。"
                    if removed is not None
                    else "该块不存在或已移除，无需继续处理。"
                ),
            }

        raw = _block_envelope(args)
        if not isinstance(raw, dict):
            raise block_hub.BlockError("invalid_block", 400, "block is required for upsert and must be an object")
        raw = dict(raw)
        if block_id_arg:
            raw_id = raw.get("id")
            if raw_id is None or (isinstance(raw_id, str) and not raw_id.strip()):
                raw = {**raw, "id": block_id_arg}
            elif str(raw_id).strip() != block_id_arg:
                raise block_hub.BlockError("invalid_block_id", 400, "blockId does not match block.id")
        saved, requested_id = await _upsert_in_current_scope(
            raw,
            context=context,
            agent_key=agent_key,
            agent_version=agent_version,
        )
    except block_hub.BlockError as exc:
        return _error_result(exc)

    block_id = saved["id"]
    next_hint = _next_hint(saved)
    if requested_id and block_id != requested_id:
        next_hint = (
            f"原 blockId {requested_id} 已被其他会话占用，已自动改用 {block_id}；"
            f"后续更新或移除必须使用返回的 blockId {block_id}。{next_hint}"
        )
    return {
        "success": True,
        "ok": True,
        "blockId": block_id,
        "type": saved["type"],
        "state": saved["state"],
        "seq": saved["seq"],
        "version": saved["version"],
        "next": next_hint,
        "__movo_ui": {"v": 2, "type": "block", "blockId": block_id},
    }
