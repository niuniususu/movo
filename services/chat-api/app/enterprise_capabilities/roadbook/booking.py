"""Roadbook booking (mock): post-roadbook booking choices and completion receipt.

Two-step capability:
  1. op="options" renders a standard ``choice`` block (multiple) listing the
     pre-trip requirements grouped by category (traffic / tickets / hotels),
     with mock offer prices. The block carries ``followUpPrompt`` so the chat
     UI continues the conversation with the submitted selection.
  2. op="book" reads that submitted choice block and renders a terminal
     ``result-receipt`` block (state=done) describing the mock booking result.

Nothing here contacts a real supplier, charges money or issues a ticket. Every
price is a local mock quote and the receipt says so explicitly.
"""
from __future__ import annotations

import logging
import os
import secrets
from datetime import datetime, timezone
from typing import Any

from app.movo_ui import blocks as block_hub

from .fulfillment import build_requirements, build_mock_registry
from .fulfillment_suppliers import (
    CATEGORY_LABELS,
    MOCK_NOTE,
    SupplierGateway,
    select_offer,
)

logger = logging.getLogger(__name__)

OPTIONS_PREFIX = "roadbook_booking_"
RECEIPT_PREFIX = "roadbook_booking_done_"
FOLLOW_UP_PROMPT = "我已选择要预订的项目（见 [块提交]），请为所选项目生成模拟预订结果。"
BOOKING_ENABLED_ENV = "MOVO_ROADBOOK_BOOKING"


def booking_enabled() -> bool:
    """Pre-trip booking cards are temporarily retired; opt back in via env."""
    return os.environ.get(BOOKING_ENABLED_ENV, "0").strip().lower() in ("1", "true", "yes", "on")


def _failure(code: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"success": False, "ok": False, "code": code, "message": message, **extra}


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


async def _persist_block(raw: dict[str, Any], context: Any) -> dict[str, Any]:
    turn = context.turn_context if isinstance(getattr(context, "turn_context", None), dict) else {}
    agent_key = str(turn.get("agent_key") or turn.get("agentKey") or "").strip()
    agent_version = turn.get("agent_version")
    if isinstance(agent_version, bool) or not isinstance(agent_version, int):
        agent_version = None
    return await block_hub.upsert_block(
        raw,
        main_id=str(context.tenant_id or ""),
        user_id=str(context.user_id or ""),
        conversation_id=str(context.conversation_id or ""),
        message_id=str(getattr(context, "message_id", "") or ""),
        tool_call_id=str(getattr(context, "action_id", "") or ""),
        action_id=str(getattr(context, "action_id", "") or ""),
        agent_key=agent_key,
        agent_version=agent_version,
    )


async def _read_owned_block(block_id: str, context: Any) -> dict[str, Any] | None:
    doc = await block_hub.get_block(block_id)
    if not isinstance(doc, dict):
        return None
    if str(doc.get("main_id") or "") != str(context.tenant_id or ""):
        return None
    if str(doc.get("user_id") or "") != str(context.user_id or ""):
        return None
    conversation = str(context.conversation_id or "")
    if conversation and str(doc.get("conversationId") or "") != conversation:
        return None
    return doc


async def _latest_block_of_type(context: Any, types: tuple[str, ...]) -> dict[str, Any] | None:
    try:
        blocks = await block_hub.list_blocks(
            context.conversation_id,
            main_id=context.tenant_id,
            user_id=context.user_id,
            limit=200,
        )
    except Exception:  # noqa: BLE001 - discovery is best effort
        return None
    candidates = [item for item in blocks if isinstance(item, dict) and str(item.get("type") or "") in types]
    if not candidates:
        return None
    submitted = [item for item in candidates if isinstance(item.get("response"), dict)]
    pool = submitted or candidates
    return pool[-1]


async def _confirmed_plan(context: Any, plan_block_id: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None, str]:
    doc_id = str(plan_block_id or "").strip()
    doc: dict[str, Any] | None
    if doc_id:
        doc = await _read_owned_block(doc_id, context)
        if doc is None:
            return None, None, "plan_block_not_found"
    else:
        doc = await _latest_block_of_type(context, ("itinerary-plan",))
        if doc is None:
            return None, None, "plan_not_confirmed"
    response = doc.get("response")
    if not isinstance(response, dict):
        return doc, None, "plan_not_confirmed"
    values = response.get("values") if isinstance(response.get("values"), dict) else {}
    if str(response.get("actionKey") or "") != "confirm" and str(values.get("decision") or "") != "confirm":
        return doc, None, "plan_not_confirmed"
    payload = doc.get("payload") if isinstance(doc.get("payload"), dict) else {}
    plan = payload.get("plan") if isinstance(payload.get("plan"), dict) else {}
    edited = values.get("plan") if isinstance(values.get("plan"), dict) else None
    if isinstance(edited, dict) and isinstance(edited.get("days"), list) and edited.get("days"):
        plan = edited
    if not isinstance(plan, dict) or not isinstance(plan.get("days"), list):
        return doc, None, "invalid_plan"
    return doc, plan, ""


# ---------------------------------------------------------------------------
# options
# ---------------------------------------------------------------------------


async def _category_groups(plan: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    requirements = build_requirements(plan)
    if not requirements:
        return [], []
    registry = build_mock_registry()
    gateway = SupplierGateway(registry)
    groups: dict[str, dict[str, Any]] = {}
    for requirement in requirements:
        try:
            search = await gateway.search(requirement)
        except Exception as exc:  # noqa: BLE001 - one supplier failure must not kill the options card
            logger.warning("roadbook booking: search failed: %s", str(exc)[:200])
            continue
        offers = sorted(search.offers, key=lambda offer: (not offer.is_available(requirement.quantity), float(offer.price), offer.id))
        chosen = select_offer(offers, requirement.quantity)
        total = chosen.total_price(requirement.quantity) if chosen is not None else 0.0
        group = groups.setdefault(requirement.category, {
            "category": requirement.category,
            "label": CATEGORY_LABELS.get(requirement.category, requirement.category),
            "items": [],
            "total": 0.0,
            "currency": chosen.currency if chosen is not None else "CNY",
            "offerIds": [],
        })
        group["total"] += total
        if chosen is not None:
            group["offerIds"].append(str(chosen.id))
            group["items"].append({
                "requirementId": requirement.id,
                "title": requirement.title or CATEGORY_LABELS.get(requirement.category, requirement.category),
                "quantity": requirement.quantity,
                "date": requirement.date or requirement.check_in or "",
                "offerId": str(chosen.id),
                "offerName": chosen.name,
                "supplier": chosen.supplier,
                "price": chosen.price,
                "subtotal": total,
                "mock": True,
            })
        else:
            group["items"].append({
                "requirementId": requirement.id,
                "title": requirement.title or CATEGORY_LABELS.get(requirement.category, requirement.category),
                "quantity": requirement.quantity,
                "date": requirement.date or requirement.check_in or "",
                "offerId": "",
                "offerName": "暂无可订（mock 无可用报价）",
                "supplier": "",
                "price": 0.0,
                "subtotal": 0.0,
                "mock": True,
            })
    ordered = [groups[key] for key in ("transport", "train", "ticket", "hotel") if key in groups]
    return ordered, requirements


async def _render_options(args: dict[str, Any], context: Any) -> dict[str, Any]:
    plan_block_id = str(args.get("planBlockId") or args.get("plan_block_id") or "").strip()
    plan_doc, plan, error = await _confirmed_plan(context, plan_block_id)
    if error == "plan_not_confirmed":
        return _failure(
            "plan_not_confirmed",
            "行程规划尚未经用户确认，不能给出预订选项。",
            next="请等待用户在行程规划卡上点「确认行程，生成路书」后再调用。",
        )
    if error or plan is None:
        return _failure(error or "invalid_plan", "未找到已确认的行程规划，不能给出预订选项。")
    groups, _requirements = await _category_groups(plan)
    if not groups:
        return _failure("no_bookable_items", "已确认的行程里没有可拆解的交通、门票或酒店需求。")
    options: list[dict[str, Any]] = []
    for group in groups:
        bookable = [item for item in group["items"] if item.get("offerId")]
        if not bookable:
            continue
        options.append({
            "value": group["category"],
            "label": f"{group['label']} · {len(bookable)} 项 · 约 {group['currency']} {group['total']:.0f} 起（模拟）",
            "description": "；".join(item["title"] for item in bookable[:4])[:240],
        })
    if not options:
        return _failure("no_bookable_items", "当前行程的交通、门票与酒店都没有可用的模拟报价。")
    block_id = f"{OPTIONS_PREFIX}{secrets.token_hex(4)}"
    roadbook_asset_id = str(args.get("roadbookAssetId") or args.get("roadbook_asset_id") or "").strip()
    block = {
        "id": block_id,
        "type": "choice",
        "state": "pending",
        "meta": {
            "title": "路书已生成 · 行前预订（模拟）",
            "subtitle": "选择想预订的交通、门票或酒店；当前为模拟，不会真实扣款",
            "tone": "info",
        },
        "payload": {
            "question": "路书已经生成完成。接下来想直接预订哪些项目？（可多选，当前为模拟预订，不调用真实供应商、不扣款、不出票）",
            "multiple": True,
            "options": options,
            "submitLabel": "确认预订所选项目（模拟）",
            "followUpPrompt": FOLLOW_UP_PROMPT,
            "roadbookAssetId": roadbook_asset_id,
            "planBlockId": str(plan_doc.get("id") or "") if isinstance(plan_doc, dict) else "",
            "groups": [
                {k: v for k, v in group.items() if k != "offerIds"}
                for group in groups
            ],
        },
        # No explicit actions: the default interaction action keys include
        # ``submit`` so the standard choice card renders its submit button.
    }
    try:
        saved = await _persist_block(block, context)
    except block_hub.BlockError as exc:
        logger.warning("roadbook booking: block rejected: %s", exc.code)
        return _failure("block_persist_failed", f"预订选项卡保存失败：{exc.message or exc.code}")
    saved_id = str((saved or {}).get("id") or block_id) if isinstance(saved, dict) else block_id
    return {
        "success": True,
        "ok": True,
        "blockId": saved_id,
        "blockType": "choice",
        "state": "pending",
        "mock": True,
        "options": options,
        "groups": block["payload"]["groups"],
        "next": "已渲染标准 choice 预订选项卡（state=pending）。请用一两句话告诉用户路书已完成，可以在卡片上勾选想预订的交通/门票/酒店并提交；收到该卡的 [块提交] 后再调用 roadbook_booking(op='book')。不要自己创建预订结果或假称已预订。",
        "__movo_ui": {"v": 2, "type": "block", "blockId": saved_id},
    }


# ---------------------------------------------------------------------------
# book
# ---------------------------------------------------------------------------


async def _render_book(args: dict[str, Any], context: Any) -> dict[str, Any]:
    choice_block_id = str(args.get("blockId") or args.get("choiceBlockId") or "").strip()
    choice_doc: dict[str, Any] | None = None
    if choice_block_id:
        choice_doc = await _read_owned_block(choice_block_id, context)
        if choice_doc is None:
            return _failure("choice_block_not_found", f"未找到预订选项卡 {choice_block_id}，请先生成预订选项卡。")
    else:
        choice_doc = await _latest_block_of_type(context, ("choice",))
        if choice_doc is None:
            return _failure("choice_block_not_found", "会话里还没有预订选项卡，请先调用 roadbook_booking(op='options') 并等待用户提交。")
    if str(choice_doc.get("type") or "") != "choice":
        return _failure("invalid_choice_block", "blockId 指向的不是标准 choice 预订选项卡。")
    response = choice_doc.get("response")
    if not isinstance(response, dict):
        return _failure(
            "choice_not_submitted",
            "用户尚未在预订选项卡上提交选择，不能生成预订结果。",
            blockId=str(choice_doc.get("id") or ""),
            next="请让用户在预订选项卡上勾选想预订的项目并点击提交；收到 [块提交] 后再调用 roadbook_booking(op='book')。",
        )
    values = response.get("values") if isinstance(response.get("values"), dict) else {}
    selected_raw = values.get("selected")
    if isinstance(selected_raw, str):
        selected = [selected_raw]
    elif isinstance(selected_raw, list):
        selected = [str(item) for item in selected_raw]
    else:
        selected = []
    payload = choice_doc.get("payload") if isinstance(choice_doc.get("payload"), dict) else {}
    groups = [group for group in (payload.get("groups") or []) if isinstance(group, dict)]
    if not selected:
        return _failure("selection_required", "用户没有选择任何预订项目，无法生成预订结果。", blockId=str(choice_doc.get("id") or ""))
    selected_groups = [group for group in groups if str(group.get("category") or "") in set(selected)]
    if not selected_groups:
        return _failure("selection_invalid", "提交的选择与选项卡内容不匹配，请重新选择。", blockId=str(choice_doc.get("id") or ""))
    receipt_fields: list[dict[str, Any]] = []
    booked: list[dict[str, Any]] = []
    currency = "CNY"
    grand_total = 0.0
    for group in selected_groups:
        currency = str(group.get("currency") or currency)
        group_total = float(group.get("total") or 0.0)
        grand_total += group_total
        label = str(group.get("label") or group.get("category") or "")
        items = [item for item in (group.get("items") or []) if isinstance(item, dict) and item.get("offerId")]
        lines = []
        for item in items:
            reference = "MOCK-" + group.get("category", "BK").upper()[:4] + "-" + secrets.token_hex(3).upper()
            booked.append({
                "reference": reference,
                "category": group.get("category"),
                "requirementId": item.get("requirementId"),
                "title": item.get("title"),
                "date": item.get("date"),
                "offerId": item.get("offerId"),
                "offerName": item.get("offerName"),
                "supplier": item.get("supplier"),
                "quantity": item.get("quantity"),
                "subtotal": item.get("subtotal"),
                "status": "mock_booked",
                "mock": True,
            })
            lines.append(f"{item.get('title')}（{reference}）")
        receipt_fields.append({
            "label": label,
            "value": "；".join(lines) + f"\n合计约 {currency} {group_total:.0f}（模拟报价）",
        })
    receipt_fields.append({"label": "合计", "value": f"{currency} {grand_total:.0f}（模拟报价，非真实应付金额）"})
    receipt_fields.append({"label": "状态", "value": "已完成模拟预订（unpaid / 未出票 / 未扣款）"})
    receipt_fields.append({"label": "说明", "value": MOCK_NOTE or "本结果为 mock 模拟数据，不代表任何供应商真实库存或可订状态。"})
    receipt_id = f"{RECEIPT_PREFIX}{secrets.token_hex(4)}"
    now_iso = _iso_now()
    receipt = {
        "id": receipt_id,
        "type": "result-receipt",
        "state": "done",
        "meta": {"title": "模拟预订完成", "tone": "positive"},
        "payload": {
            "ok": True,
            "title": "模拟预订完成",
            "message": "已按你在预订选项卡上的选择生成模拟预订结果。当前仅为 mock 演示，未调用任何真实供应商，未扣款，未出票。",
            "fields": receipt_fields,
            "at": now_iso,
            "mock": True,
            "bookings": booked,
            "totals": {"currency": currency, "amount": grand_total, "mock": True},
            "choiceBlockId": str(choice_doc.get("id") or ""),
        },
    }
    try:
        saved = await _persist_block(receipt, context)
    except block_hub.BlockError as exc:
        logger.warning("roadbook booking: receipt rejected: %s", exc.code)
        return _failure("block_persist_failed", f"预订完成回执保存失败：{exc.message or exc.code}")
    saved_id = str((saved or {}).get("id") or receipt_id) if isinstance(saved, dict) else receipt_id
    return {
        "success": True,
        "ok": True,
        "blockId": saved_id,
        "blockType": "result-receipt",
        "state": "done",
        "mock": True,
        "booked": booked,
        "totals": receipt["payload"]["totals"],
        "next": "已生成完成态 result-receipt 回执（state=done）。请用一两句话告诉用户哪些项目已模拟预订成功、总价与「模拟预订、未真实扣款出票」的说明；不要粘贴原始 JSON。",
        "__movo_ui": {"v": 2, "type": "block", "blockId": saved_id},
    }


async def roadbook_booking(arguments: dict[str, Any], context: Any) -> dict[str, Any]:
    args = arguments if isinstance(arguments, dict) else {}
    if not booking_enabled():
        return _failure(
            "booking_disabled",
            "行前预订（模拟）暂时下线，不生成预订选项卡或回执。",
            next=(
                "不要调用本工具，也不要向用户提及预订卡；路书完成后用 2–3 句话说明亮点并提示可打开路书编辑、评论或导出。"
                "用户主动询问预订时，如实说明该功能暂时不可用。"
            ),
        )
    op = str(args.get("op") or "options").strip().lower()
    try:
        if op in ("options", "show", "offer", "offers"):
            return await _render_options(args, context)
        if op in ("book", "confirm", "submit"):
            return await _render_book(args, context)
        return _failure("invalid_op", f"不支持的 op：{op!r}，只能是 options 或 book。")
    except Exception as exc:  # noqa: BLE001 - capability handlers return structured errors
        logger.exception("roadbook booking failed: %s", str(exc)[:300])
        return _failure("booking_failed", f"预订选项/回执生成失败：{type(exc).__name__}: {str(exc)[:200]}")


def roadbook_booking_input_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "op": {
                "type": "string", "enum": ["options", "book"], "default": "options",
                "description": "options: render the pending booking choice card; book: render the done mock receipt from the submitted choice card.",
            },
            "planBlockId": {"type": "string", "maxLength": 64, "description": "Optional confirmed itinerary-plan block id (defaults to the newest confirmed plan)."},
            "blockId": {"type": "string", "maxLength": 64, "description": "For op=book: the submitted booking choice block id returned by op=options."},
            "roadbookAssetId": {"type": "string", "maxLength": 120, "description": "Optional roadbook artifact asset id to link the booking flow."},
        },
        "required": ["op"],
        "additionalProperties": False,
    }


__all__ = ["roadbook_booking", "roadbook_booking_input_schema"]
