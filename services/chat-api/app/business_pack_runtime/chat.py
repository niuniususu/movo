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
import re
from datetime import date, timedelta
from typing import Any

from app.movo_ui import blocks as block_hub

logger = logging.getLogger(__name__)


def _failure(code: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"success": False, "ok": False, "code": code, "message": message, **extra}


# Phrases that show the user wants to confirm / (re)generate right away.
_CONFIRM_HINTS = (
    "确认", "确定", "同意", "可以", "好的", "好吧", "没问题", "就这样", "继续",
    "重新生成", "直接生成", "开始生成", "马上生成", "立即生成", "并生成", "然后生成",
    "生成吧", "生成一张", "生成海报", "生成图片", "重新出", "出一张", "出图",
    "重新做", "直接做", "按这个", "就按这个", "不用再问", "不用问我", "跳过确认",
    "yes", "ok", "okay", "confirm", "go ahead", "proceed", "approve", "generate",
)
# Phrases that explicitly hold generation back, even when a hint word appears.
_HOLD_HINTS = (
    "不要生成", "不用生成", "先别生成", "先不要生成", "别生成", "暂不生成", "先不生成",
    "不要重新生成", "不用重新生成", "先别重新生成", "先只改", "只改配置", "只修改配置",
    "仅修改配置", "等我确认", "先给我看", "先看看", "先不要动", "先别动",
)


def user_asked_to_generate(text: Any) -> bool:
    """True when the user's own message asks to confirm / (re)generate now.

    A message that only requests a configuration change ("修改主标题：1234567",
    "天数改成 4 天") returns False: the agent must stop after the edit and wait
    for a separate confirmation.
    """
    value = str(text or "").strip().lower()
    if not value:
        return False
    if any(hint in value for hint in _HOLD_HINTS):
        return False
    return any(hint in value for hint in _CONFIRM_HINTS)


async def latest_user_message_text(context: Any) -> str:
    """Best-effort text of the user message that started the current turn."""
    try:
        from bson import ObjectId
        from app.core.db import get_db

        conversation = str(getattr(context, "conversation_id", "") or "")
        tenant = str(getattr(context, "tenant_id", "") or "")
        if not conversation or not tenant:
            return ""
        try:
            session_value: Any = ObjectId(conversation)
        except Exception:  # noqa: BLE001 - non-ObjectId ids stay strings
            session_value = conversation
        doc = await get_db()["chat_messages"].find_one(
            {"main_id": tenant, "session_id": session_value, "role": "user"},
            sort=[("seq", -1)],
        )
        if not isinstance(doc, dict):
            return ""
        content = doc.get("content")
        return content.strip() if isinstance(content, str) else ""
    except Exception:  # noqa: BLE001 - the guard must never crash a confirmation
        logger.warning("confirm_stage: could not read the latest user message", exc_info=True)
        return ""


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
        # A configuration edit made in this very turn resets the block to
        # pending. The assistant must not confirm on the user's behalf right
        # after editing: the user has to see the change and confirm first,
        # unless the user's own message already asked to (re)generate.
        last_edit = run.get("lastChatEdit") if isinstance(run.get("lastChatEdit"), dict) else None
        current_message = str(getattr(context, "message_id", "") or "")
        if last_edit and current_message and str(last_edit.get("messageId") or "") == current_message:
            user_text = await latest_user_message_text(context)
            if not user_asked_to_generate(user_text):
                return _failure(
                    "confirmation_required_after_edit",
                    "配置刚在对话中修改并重置为未提交，助手不能自行确认；请等用户明确确认或要求按新值生成后再继续。",
                    blockId=str(last_edit.get("blockId") or ""),
                    blockType=str(last_edit.get("blockType") or ""),
                    userMessage=user_text[:200],
                    next=(
                        "请停止调用后续工具，不要生成图片/路书。用一两句话向用户复述已修改的配置"
                        "（当前为未提交状态），请用户确认或点击卡片提交；等用户下一条消息明确确认后，"
                        "再调用 business_pack_confirm 并继续生成。"
                    ),
                )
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
    # Keep the design brief snapshot (image_design config-drawers) in sync with
    # the edited form values so the drawer's own data and the steps never
    # disagree.
    marker = payload.get("imageDesign")
    if isinstance(marker, dict) and (fields or template_id or options):
        updated_marker = copy.deepcopy(marker)
        if template_id:
            updated_marker["templateId"] = template_id
        if fields:
            merged_fields = updated_marker.get("fields") if isinstance(updated_marker.get("fields"), dict) else {}
            merged_fields = copy.deepcopy(merged_fields)
            for key, value in fields.items():
                if key == "styleHint":
                    updated_marker["styleHint"] = value
                else:
                    merged_fields[str(key)] = value
            updated_marker["fields"] = merged_fields
        if options:
            merged_options = updated_marker.get("options") if isinstance(updated_marker.get("options"), dict) else {}
            merged_options = copy.deepcopy(merged_options)
            merged_options.update(options)
            updated_marker["options"] = merged_options
        patch["imageDesign"] = updated_marker
    return patch


_TRIP_FIELD_KEYS = ("destination", "startDate", "days", "travelers", "budget", "pace", "transport", "notes")


def _interests_list(value: Any) -> list[str]:
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str):
        return [item.strip() for item in re.split(r"[,，、;/；\n]+", value) if item.strip()]
    return []


def _parse_iso_date(value: Any) -> date | None:
    match = re.search(r"\d{4}[-/.]\d{1,2}[-/.]\d{1,2}", str(value or ""))
    if not match:
        return None
    try:
        return date.fromisoformat(match.group(0).replace("/", "-").replace(".", "-"))
    except ValueError:
        return None


def _trip_patch_from_drawer(fields: dict[str, Any] | None, template_id: str) -> dict[str, Any]:
    """Map config-drawer fields onto the itinerary-plan trip metadata."""
    trip: dict[str, Any] = {}
    for key in _TRIP_FIELD_KEYS:
        if fields and key in fields and fields[key] not in (None, ""):
            trip[key] = copy.deepcopy(fields[key])
    if fields and "interests" in fields:
        interests = _interests_list(fields["interests"])
        if interests:
            trip["interests"] = interests
    if template_id and str(template_id).startswith("rb-"):
        trip["templateId"] = template_id
    return trip


def _drawer_fields_from_trip(trip: dict[str, Any]) -> dict[str, Any]:
    """Map itinerary-plan trip metadata back onto config-drawer form fields."""
    fields: dict[str, Any] = {}
    for key in _TRIP_FIELD_KEYS:
        if key in trip and trip[key] not in (None, ""):
            fields[key] = trip[key]
    if "interests" in trip:
        interests = _interests_list(trip["interests"])
        if interests:
            fields["interests"] = ", ".join(interests)
    if "startDate" not in fields:
        parsed = _parse_iso_date(trip.get("dateRange"))
        if parsed is not None:
            fields["startDate"] = parsed.isoformat()
    return fields


def _augment_trip_dates(trip_patch: dict[str, Any], existing_trip: dict[str, Any]) -> None:
    """Recompute endDate/dateRange when a chat edit changes startDate or days."""
    if "startDate" not in trip_patch and "days" not in trip_patch:
        return
    start = _parse_iso_date(trip_patch.get("startDate")) or _parse_iso_date(existing_trip.get("startDate"))
    try:
        days = int(trip_patch.get("days") or existing_trip.get("days") or 0)
    except (TypeError, ValueError):
        days = 0
    if start is None or days <= 0:
        return
    end = start + timedelta(days=days - 1)
    trip_patch["startDate"] = start.isoformat()
    trip_patch["endDate"] = end.isoformat()
    trip_patch["dateRange"] = f"{start.isoformat()} – {end.isoformat()}"


async def _sync_linked_blocks(
    context: Any,
    source: dict[str, Any],
    *,
    fields: dict[str, Any] | None,
    template_id: str,
    trip: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Propagate a conversational edit to the sibling configuration block.

    In the travel-roadbook flow the config-drawer and the itinerary-plan carry
    the same trip configuration (destination / dates / days / budget / pace /
    template). Editing either one from chat updates the other block of the same
    conversation so the two cards never disagree. The linked block goes through
    the same chat-edit path (it returns to pending when it was submitted) and
    its gate run is rewound as needed.
    """
    linked: list[dict[str, Any]] = []
    block_type = str(source.get("type") or "")
    if block_type not in ("config-drawer", "itinerary-plan"):
        return linked
    conversation = str(getattr(context, "conversation_id", "") or "")
    if not conversation:
        return linked
    try:
        blocks = await block_hub.list_blocks(
            conversation,
            main_id=str(getattr(context, "tenant_id", "") or ""),
            user_id=str(getattr(context, "user_id", "") or ""),
            limit=500,
        )
    except Exception:  # noqa: BLE001 - linkage is best effort
        logger.warning("chat edit: linked block lookup failed", exc_info=True)
        return linked
    turn = context.turn_context if isinstance(getattr(context, "turn_context", None), dict) else {}
    agent_key = str(turn.get("agent_key") or turn.get("agentKey") or source.get("agent_key") or "")
    target: dict[str, Any] | None = None
    target_type = ""
    linked_payload: dict[str, Any] = {}
    linked_values: dict[str, Any] = {}
    if block_type == "config-drawer":
        trip_patch = _trip_patch_from_drawer(fields, template_id)
        if not trip_patch:
            return linked
        target = next((item for item in reversed(blocks) if str(item.get("type") or "") == "itinerary-plan"), None)
        if target is None:
            return linked
        target_payload = target.get("payload") if isinstance(target.get("payload"), dict) else {}
        existing_trip = target_payload.get("trip") if isinstance(target_payload.get("trip"), dict) else {}
        _augment_trip_dates(trip_patch, existing_trip)
        linked_payload = {"trip": trip_patch}
        linked_values = {"trip": trip_patch}
        if template_id and str(template_id).startswith("rb-"):
            linked_payload["templateId"] = template_id
            linked_values["templateId"] = template_id
        target_type = "itinerary-plan"
    else:
        plan_trip = dict(trip or {})
        plan_template = str(template_id or plan_trip.get("templateId") or "").strip()
        if plan_trip.get("templateId"):
            plan_template = str(plan_trip.get("templateId") or "").strip()
        fields_patch = _drawer_fields_from_trip(plan_trip)
        if not fields_patch and not plan_template:
            return linked
        target = next((item for item in reversed(blocks) if str(item.get("type") or "") == "config-drawer"), None)
        if target is None:
            return linked
        target_payload = target.get("payload") if isinstance(target.get("payload"), dict) else {}
        known_fields = set()
        known_templates = set()
        for step in target_payload.get("steps") or []:
            if not isinstance(step, dict):
                continue
            for field in step.get("fields") or []:
                if isinstance(field, dict) and field.get("name"):
                    known_fields.add(str(field["name"]))
            for item in step.get("items") or []:
                if isinstance(item, dict) and item.get("id"):
                    known_templates.add(str(item["id"]))
        # Only a roadbook-style config drawer shares these fields; unrelated
        # drawers (for example image design) are left untouched.
        fields_patch = {key: value for key, value in fields_patch.items() if key in known_fields}
        if plan_template and known_templates and plan_template not in known_templates:
            plan_template = ""
        if not fields_patch and not plan_template:
            return linked
        linked_payload = _apply_config_drawer_patch(
            target_payload, fields=fields_patch or None, template_id=plan_template, options=None,
        )
        if not linked_payload:
            return linked
        linked_values = {}
        if fields_patch:
            linked_values["fields"] = fields_patch
        if plan_template:
            linked_values["templateId"] = plan_template
        target_type = "config-drawer"
    target_id = str(target.get("id") or "")
    if not target_id:
        return linked
    try:
        patched = await block_hub.patch_block_from_chat(
            target_id,
            payload_patch=linked_payload or None,
            values_patch=linked_values or None,
            main_id=str(getattr(context, "tenant_id", "") or ""),
            user_id=str(getattr(context, "user_id", "") or ""),
            conversation_id=conversation,
            note=f"linked from {block_type} chat edit",
        )
    except block_hub.BlockError as exc:
        logger.warning("chat edit: linked block sync failed target=%s code=%s", target_id, exc.code)
        return linked
    linked.append({
        "blockId": str(patched.get("id") or target_id),
        "type": target_type,
        "state": str(patched.get("state") or ""),
        "version": int(patched.get("version") or 0),
    })
    if str(patched.get("state") or "") == "pending":
        from . import guard

        try:
            await guard.rewind_for_unsubmitted_block({
                "main_id": str(getattr(context, "tenant_id", "") or ""),
                "conversationId": conversation,
                "agent_key": agent_key,
                "type": target_type,
                "id": target_id,
            })
        except Exception:  # noqa: BLE001 - rewind is best effort
            logger.warning("chat edit: linked block rewind failed", exc_info=True)
    return linked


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
    previous_state = str(doc.get("state") or "")
    was_submitted = isinstance(doc.get("response"), dict) or previous_state in ("submitted", "done")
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
        trip_patch: dict[str, Any] = {}
        if trip is not None:
            trip_patch = block_hub.deep_merge(trip_patch, trip)
        if fields:
            for key in _TRIP_FIELD_KEYS + ("interests",):
                if key in fields and fields[key] not in (None, ""):
                    trip_patch[key] = copy.deepcopy(fields[key])
        if template_id:
            payload_patch = block_hub.deep_merge(payload_patch, {"templateId": template_id})
            values_patch = block_hub.deep_merge(values_patch, {"templateId": template_id})
            trip_patch["templateId"] = template_id
        if trip_patch:
            payload_patch = block_hub.deep_merge(payload_patch, {"trip": trip_patch})
            values_patch = block_hub.deep_merge(values_patch, {"trip": trip_patch})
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
    from . import guard

    saved_state = str(saved.get("state") or "")
    rewound = False
    if saved_state == "pending" and was_submitted:
        try:
            rewound = await guard.rewind_for_unsubmitted_block({
                **doc,
                "type": block_type,
                "state": saved_state,
                "agent_key": doc.get("agent_key") or str((context.turn_context or {}).get("agent_key") or ""),
            })
        except Exception:  # noqa: BLE001 - rewind is best effort
            logger.warning("chat edit: gate rewind failed block=%s", block_id, exc_info=True)
    linked = await _sync_linked_blocks(
        context, doc, fields=fields, template_id=template_id, trip=trip if isinstance(trip, dict) else None,
    )
    # Mark this turn as an edit turn: business_pack_confirm refuses an
    # assistant-initiated confirmation in the same turn unless the user's own
    # message explicitly asked to confirm / regenerate.
    try:
        await guard.record_chat_edit(
            context,
            block_id=str(saved.get("id") or block_id),
            block_type=block_type,
            reset_to_pending=saved_state == "pending" and was_submitted,
        )
    except Exception:  # noqa: BLE001 - recording must never break an edit
        logger.warning("chat edit: recording the edit failed", exc_info=True)
    result: dict[str, Any] = {
        "success": True,
        "ok": True,
        "blockId": str(saved.get("id") or block_id),
        "type": block_type,
        "state": saved_state,
        "previousState": previous_state,
        "resetToPending": saved_state == "pending" and was_submitted,
        "rewound": rewound,
        "version": int(saved.get("version") or 0),
        "seq": int(saved.get("seq") or 0),
        "updated": {
            key: True
            for key, value in (
                ("payload", payload_patch), ("meta", meta_patch), ("values", values_patch),
            )
            if value
        },
    }
    if linked:
        result["linked"] = linked
    if saved_state == "pending":
        result["next"] = (
            "已按用户在对话中的要求更新该表单/块，并已重置为未提交（state=pending）；同一会话里的关联配置已联动更新。"
            "本轮到此为止：不要调用 business_pack_confirm，也不要调用 roadbook_generate / image_design_generate 等生成工具"
            "（未获用户明确确认时运行时会拒绝）。请用一两句话向用户说明修改后的配置现在是未提交状态，"
            "请用户确认或点击卡片提交后再生成。只有用户本条消息已经明确说“改完直接生成/重新生成/确认”，"
            "才可以在本轮调用 business_pack_confirm 后继续。"
        )
    else:
        result["next"] = (
            "已按用户在对话中的要求原地更新该表单/块（state=pending，未提交）。后续工具必须使用更新后的值。"
            "本轮请停在这里：用一两句话向用户复述改动并请其确认，不要调用 business_pack_confirm 或任何生成工具；"
            "只有用户本条消息已经明确要求按新值直接生成时，才可调用 business_pack_confirm 后继续。"
        )
    return result


__all__ = ["confirm_stage", "update_block_from_chat", "values_from_block_payload"]
