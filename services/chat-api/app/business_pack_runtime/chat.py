"""Conversational control of business-pack forms and stage gates.

The user talks to the agent, not only to cards. Two runtime capabilities let the
model turn a natural-language decision into the same durable state a card click
would produce:

* ``business_pack_confirm`` — the user confirmed / approved / asked to skip a
  confirmation in chat. When a matching gate block exists it is recorded as
  submitted (``response.via = "chat"``); a run-level ``chatConfirms`` entry
  makes the gate pass even when the block was never rendered.
* ``business_pack_update_block`` — the user changed form values in chat. The
  block payload (what the card shows) and its response values (what downstream
  tools read) are patched in place, so the conversation is the source of truth.

Both are best-effort about the presentation layer but strict about ownership:
a block can only be changed inside the caller's tenant/user/conversation.
"""
from __future__ import annotations

import copy
import logging
from typing import Any

from app.movo_ui import blocks as block_hub

logger = logging.getLogger(__name__)


def _failure(code: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"success": False, "ok": False, "code": code, "message": message, **extra}


def _values_from_config_drawer(payload: dict[str, Any]) -> dict[str, Any]:
    """Rebuild the drawer's submitted values from what the card currently shows."""
    values: dict[str, Any] = {"templateId": "", "options": {}, "fields": {}}
    steps = payload.get("steps") if isinstance(payload.get("steps"), list) else []
    for step in steps:
        if not isinstance(step, dict):
            continue
        kind = str(step.get("kind") or "")
        if kind == "template-gallery" or isinstance(step.get("items"), list):
            items = [item for item in (step.get("items") or []) if isinstance(item, dict)]
            chosen = next((item for item in items if item.get("recommended")), items[0] if items else None)
            if chosen is not None:
                values["templateId"] = str(chosen.get("id") or "")
            for field in step.get("optionFields") or []:
                if isinstance(field, dict) and field.get("name"):
                    values["options"][str(field["name"])] = copy.deepcopy(
                        field.get("value", field.get("initial", ""))
                    )
        raw_fields = step.get("fields") if isinstance(step.get("fields"), list) else []
        for field in raw_fields:
            if isinstance(field, dict) and field.get("name"):
                values["fields"][str(field["name"])] = copy.deepcopy(field.get("value", ""))
    if not values["fields"] and isinstance(payload.get("fields"), dict):
        values["fields"] = copy.deepcopy(payload["fields"])
    return values


def values_from_block_payload(block: dict[str, Any], action_key: str = "") -> dict[str, Any]:
    """Default submission values derived from the block the user is confirming."""
    block_type = str(block.get("type") or "")
    payload = block.get("payload") if isinstance(block.get("payload"), dict) else {}
    if block_type == "config-drawer":
        return _values_from_config_drawer(payload)
    if block_type == "itinerary-plan":
        values: dict[str, Any] = {}
        if action_key == "confirm":
            values["decision"] = "confirm"
        if isinstance(payload.get("plan"), dict):
            values["plan"] = copy.deepcopy(payload["plan"])
        if isinstance(payload.get("trip"), dict):
            values["trip"] = copy.deepcopy(payload["trip"])
        return values
    values = {}
    if action_key:
        values["decision"] = action_key
    # Generic confirm/form blocks: carry small scalar payload values through.
    for key, value in payload.items():
        if isinstance(value, (str, int, float, bool)) and len(str(value)) <= 500:
            values[str(key)] = value
    return values


def _find_gate_block(
    blocks: list[dict[str, Any]],
    block_type: str,
    explicit_id: str,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Return (target block, error result)."""
    if explicit_id:
        target = next((b for b in blocks if str(b.get("id") or "") == explicit_id), None)
        if target is None:
            return None, _failure(
                "block_not_found",
                f"未找到 blockId {explicit_id}，请先确认该确认卡是否已经渲染。",
            )
        if block_type and str(target.get("type") or "") != block_type:
            return None, _failure(
                "block_type_mismatch",
                f"当前阶段闸门需要 {block_type} 块，但 {explicit_id} 是 {target.get('type') or '未知类型'}。",
            )
        return target, None
    if not block_type:
        return None, None
    candidates = [b for b in blocks if str(b.get("type") or "") == block_type]
    return (candidates[-1] if candidates else None), None


async def confirm_stage(context: Any, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    """Apply a conversational confirmation to the current stage gate."""
    args = arguments if isinstance(arguments, dict) else {}
    from . import guard

    agent_key, agent, meta = await guard.resolve_active_pack(context)
    if not meta or not agent_key or not isinstance(agent, dict):
        return _failure("not_business_pack_agent", "当前会话绑定的不是带业务包运行时的 Agent。")
    try:
        now = guard._utc_now()
        run, _ = await guard.get_or_create_run(context, agent_key, agent, meta, now)
        blocks = await guard._load_blocks(context)
        guard._advance_run(run, meta, blocks, now)
        stages = [stage for stage in (meta.get("stages") or []) if isinstance(stage, dict)]
        if not stages:
            return _failure("no_stages", "当前流程没有可推进的阶段。")
        index = max(0, min(int(run.get("currentStageIndex") or 0), len(stages) - 1))
        stage = stages[index]
        stage_id = str(stage.get("id") or "")
        gate = stage.get("gate") if isinstance(stage.get("gate"), dict) else None
        if not gate:
            snapshot = guard._snapshot(meta, run)
            return {
                "success": True,
                "ok": True,
                "confirmed": False,
                "stageId": stage_id,
                "message": "当前阶段没有需要确认的闸门，可以直接继续下一阶段的工具调用。",
                **snapshot,
            }
        block_type = str(gate.get("blockType") or "")
        allowed = [str(item) for item in gate.get("actionKeys") or []]
        action_key = str(args.get("actionKey") or (allowed[0] if allowed else "confirm")).strip()
        if allowed and action_key not in allowed:
            return _failure(
                "invalid_action_key",
                f"该阶段闸门只接受动作 {', '.join(allowed)}，收到 {action_key!r}。",
                allowedActionKeys=allowed,
            )
        explicit = str(args.get("blockId") or "").strip()
        target, error = _find_gate_block(blocks, block_type, explicit)
        if error is not None:
            return error
        raw_values = args.get("values") if isinstance(args.get("values"), dict) else {}
        note = str(args.get("note") or "").strip()[:300]
        block_id = ""
        if isinstance(target, dict):
            block_id = str(target.get("id") or "")
            doc = await block_hub.get_block(block_id)
            owned = bool(
                isinstance(doc, dict)
                and str(doc.get("main_id") or "") == str(context.tenant_id or "")
                and str(doc.get("user_id") or "") == str(context.user_id or "")
                and (
                    not str(context.conversation_id or "")
                    or str(doc.get("conversationId") or "") == str(context.conversation_id or "")
                )
            )
            if not owned:
                return _failure("block_not_found", f"未找到当前会话的 {block_type} 块 {block_id}。")
            response = doc.get("response") if isinstance(doc.get("response"), dict) else None
            if response is not None and isinstance(response.get("values"), dict):
                values = copy.deepcopy(response["values"])
            else:
                values = values_from_block_payload(target, action_key)
            chat_values = doc.get("chat_values") if isinstance(doc.get("chat_values"), dict) else None
            if chat_values:
                values = block_hub.deep_merge(values, chat_values)
            if raw_values:
                values = block_hub.deep_merge(values, raw_values)
            if action_key == "confirm":
                values["decision"] = "confirm"
            try:
                await block_hub.record_chat_submission(
                    block_id,
                    values,
                    action_key=action_key,
                    main_id=str(context.tenant_id or ""),
                    user_id=str(context.user_id or ""),
                    conversation_id=str(context.conversation_id or ""),
                    note=note,
                    now=now,
                )
            except block_hub.BlockError as exc:
                return _failure(exc.code, exc.message)
        confirms = [item for item in (run.get("chatConfirms") or []) if isinstance(item, dict)]
        confirms.append({
            "stageId": stage_id,
            "actionKey": action_key,
            "at": guard._iso(now),
            "messageId": str(getattr(context, "message_id", "") or ""),
            "blockId": block_id,
            "note": note,
            "values": raw_values,
        })
        run["chatConfirms"] = confirms[-50:]
        guard._advance_run(run, meta, blocks, now)
        await guard._save_run(run)
        snapshot = guard._snapshot(meta, run)
        return {
            "success": True,
            "ok": True,
            "confirmed": True,
            "via": "chat",
            "previousStageId": stage_id,
            "actionKey": action_key,
            "blockId": block_id,
            **snapshot,
            "next": (
                "用户已在对话中确认，当前阶段闸门已通过。请直接继续下一阶段的工具调用，"
                "不要再要求用户点击卡片或重复确认；如还有下一道闸门，按流程在需要时再向用户确认。"
            ),
        }
    except guard.PackRuntimeError as exc:
        return guard._runtime_failure(exc.code, exc.message)
    except Exception as exc:  # noqa: BLE001 - capability handlers return structured errors
        logger.exception("business_pack_confirm failed: %s", str(exc)[:300])
        return _failure("confirm_failed", f"对话确认处理失败：{type(exc).__name__}: {str(exc)[:200]}")


def _apply_config_drawer_patch(
    payload: dict[str, Any],
    *,
    fields: dict[str, Any] | None,
    template_id: str,
    options: dict[str, Any] | None,
) -> dict[str, Any]:
    steps = copy.deepcopy(payload.get("steps")) if isinstance(payload.get("steps"), list) else []
    for step in steps:
        if not isinstance(step, dict):
            continue
        if template_id and isinstance(step.get("items"), list):
            for item in step.get("items") or []:
                if isinstance(item, dict):
                    item["recommended"] = str(item.get("id") or "") == template_id
        if options and isinstance(step.get("optionFields"), list):
            for option_field in step.get("optionFields") or []:
                if isinstance(option_field, dict) and str(option_field.get("name") or "") in options:
                    value = options[str(option_field["name"])]
                    option_field["value"] = value
                    option_field["initial"] = value
        if fields and isinstance(step.get("fields"), list):
            for field in step.get("fields") or []:
                if isinstance(field, dict) and str(field.get("name") or "") in fields:
                    field["value"] = fields[str(field["name"])]
    patch: dict[str, Any] = {"steps": steps} if steps else {}
    top_fields = payload.get("fields")
    if fields and isinstance(top_fields, list):
        updated_fields = copy.deepcopy(top_fields)
        for field in updated_fields:
            if isinstance(field, dict) and str(field.get("name") or "") in fields:
                field["value"] = fields[str(field["name"])]
        patch["fields"] = updated_fields
    return patch


async def update_block_from_chat(context: Any, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    """Patch one interaction block (form values / plan / payload) from chat."""
    args = arguments if isinstance(arguments, dict) else {}
    block_id = str(args.get("blockId") or "").strip()
    if not block_id:
        return _failure("invalid_block_id", "blockId is required.")
    doc = await block_hub.get_block(block_id)
    if not isinstance(doc, dict):
        return _failure("block_not_found", f"未找到块 {block_id}。")
    if (
        str(doc.get("main_id") or "") != str(context.tenant_id or "")
        or str(doc.get("user_id") or "") != str(context.user_id or "")
        or (
            str(context.conversation_id or "")
            and str(doc.get("conversationId") or "") != str(context.conversation_id or "")
        )
    ):
        return _failure("block_not_found", f"未找到当前会话的块 {block_id}。")
    block_type = str(doc.get("type") or "")
    if str(doc.get("family") or "") != block_hub.INTERACTION_FAMILY:
        return _failure("block_not_editable", "只有表单/交互类块支持对话修改。")
    payload_patch = copy.deepcopy(args.get("payload")) if isinstance(args.get("payload"), dict) else {}
    meta_patch = copy.deepcopy(args.get("meta")) if isinstance(args.get("meta"), dict) else {}
    values_patch = copy.deepcopy(args.get("values")) if isinstance(args.get("values"), dict) else {}
    fields = args.get("fields") if isinstance(args.get("fields"), dict) else None
    template_id = str(args.get("templateId") or "").strip()
    options = args.get("options") if isinstance(args.get("options"), dict) else None
    plan = args.get("plan") if isinstance(args.get("plan"), dict) else None
    trip = args.get("trip") if isinstance(args.get("trip"), dict) else None
    if block_type == "config-drawer":
        if fields or template_id or options:
            current_payload = doc.get("payload") if isinstance(doc.get("payload"), dict) else {}
            payload_patch = block_hub.deep_merge(
                payload_patch,
                _apply_config_drawer_patch(
                    current_payload, fields=fields, template_id=template_id, options=options,
                ),
            )
        if template_id:
            values_patch = block_hub.deep_merge(values_patch, {"templateId": template_id})
        if options:
            values_patch = block_hub.deep_merge(values_patch, {"options": options})
        if fields:
            values_patch = block_hub.deep_merge(values_patch, {"fields": fields})
    elif block_type == "itinerary-plan":
        if plan is not None:
            payload_patch = block_hub.deep_merge(payload_patch, {"plan": plan})
            values_patch = block_hub.deep_merge(values_patch, {"plan": plan})
        if trip is not None:
            payload_patch = block_hub.deep_merge(payload_patch, {"trip": trip})
            values_patch = block_hub.deep_merge(values_patch, {"trip": trip})
    if not payload_patch and not meta_patch and not values_patch:
        return _failure(
            "nothing_to_update",
            "没有提供要修改的内容。请传 fields / templateId / options（配置表单）、plan / trip（行程）或 payload / values。",
        )
    try:
        saved = await block_hub.patch_block_from_chat(
            block_id,
            payload_patch=payload_patch or None,
            meta_patch=meta_patch or None,
            values_patch=values_patch or None,
            main_id=str(context.tenant_id or ""),
            user_id=str(context.user_id or ""),
            conversation_id=str(context.conversation_id or ""),
            note=str(args.get("note") or "").strip()[:300],
        )
    except block_hub.BlockError as exc:
        return _failure(exc.code, exc.message)
    return {
        "success": True,
        "ok": True,
        "blockId": str(saved.get("id") or block_id),
        "type": block_type,
        "state": str(saved.get("state") or ""),
        "version": int(saved.get("version") or 0),
        "seq": int(saved.get("seq") or 0),
        "updated": {
            key: True
            for key, value in (
                ("payload", payload_patch), ("meta", meta_patch), ("values", values_patch),
            )
            if value
        },
        "next": (
            "已按用户在对话中的要求原地更新该表单/块。后续工具必须使用更新后的值；"
            "如果用户已经确认，调用 business_pack_confirm 推进闸门；如果只是修改，用一两句话向用户复述改动并询问是否继续。"
        ),
    }


__all__ = ["confirm_stage", "update_block_from_chat", "values_from_block_payload"]
