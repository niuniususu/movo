"""roadbook_generate: render an editable HTML roadbook from a confirmed config drawer + a structured plan.

Flow (standard MOVO blocks):
  optional task (parse progress) -> config-drawer (template previews + dynamic trip form)
  -> [block submission] -> task (planning) -> roadbook_generate -> artifact (editable HTML roadbook).

The tool reads config values from chat-confirmed `fields` (highest priority), the submitted
config-drawer response ({templateId, fields}) or the confirmed plan's trip metadata, normalises an
optional model-authored plan (days / route / navigation / practical info / sources) and renders one
of the five preset HTML templates (journal / route / film / ink / pop). The returned __movo_ui
artifact directive makes the
existing artifact pipeline persist it as an editable HTML document (artefact drawer: edit, comment,
versions, export).
"""
from __future__ import annotations

import html
import logging
import os
import re
import time
from datetime import date, datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

from app.movo_ui import blocks as block_hub
from . import templates as roadbook_templates

if TYPE_CHECKING:
    from app.enterprise_capabilities.runtime.contracts import CapabilityExecutionContext

logger = logging.getLogger(__name__)

DEFAULT_DRAWER_BLOCK_ID = "roadbook_config_drawer"
MAX_PLAN_DAYS = 30
MAX_DAYS_ITEMS = 12
MAX_SOURCE_ITEMS = 12
MAX_ROUTE_STOPS = 8
MAX_NAV_ITEMS = 12
TZ_CN = timezone(timedelta(hours=8))

DISCLAIMER = "行程为规划建议，票价、开放时间、班次与天气以官方最新公告为准；页面插画为示意，非实景照片。"
WEEKDAYS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")


def _text(value: Any, limit: int = 400) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        value = "、".join(_text(item, limit) for item in value if _text(item, limit))
    elif isinstance(value, dict):
        value = "；".join(f"{k}：{_text(v, 80)}" for k, v in list(value.items())[:12])
    return " ".join(str(value).split()).strip()[:limit]


def _lines(value: Any, limit: int = 20, each: int = 200) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        raw = [line.strip(" -•·*\t") for line in value.splitlines()]
        raw = [item for item in raw if item]
    elif isinstance(value, (list, tuple)):
        raw = list(value)
    else:
        raw = [value]
    out: list[str] = []
    for item in raw[:limit]:
        text = _text(item, each)
        if text:
            out.append(text)
    return out


def _tags(value: Any, limit: int = 10) -> list[str]:
    out: list[str] = []
    for item in _lines(value, limit=limit, each=30):
        text = item.strip(" #")
        if text and text not in out:
            out.append(text[:20])
    return out[:limit]


def _known(value: Any) -> str:
    text = _text(value, 20)
    if text in ("待定", "未知", "不确定", "未定", "无", "暂无", "-", "/"):
        return ""
    return text


def _int(value: Any, default: int = 0) -> int:
    try:
        return int(float(str(value).strip().split()[0]))
    except (TypeError, ValueError, IndexError):
        return default


def _parse_date(value: Any) -> date | None:
    raw = _text(value, 40)
    m = re.search(r"(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})", raw)
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def _fields_from_response(values: dict[str, Any]) -> dict[str, Any]:
    """Normalise the config-drawer form fields (destination/startDate/days/...)."""
    raw = values.get("fields") if isinstance(values.get("fields"), dict) else {}
    if not raw and isinstance(values.get("values"), dict):
        raw = values["values"]
    interests = raw.get("interests")
    if isinstance(interests, str):
        parts = re.split(r"[,，、;/；\n]+", interests)
        interest_list = [item.strip() for item in parts if item.strip()]
    elif isinstance(interests, (list, tuple)):
        interest_list = [str(item).strip() for item in interests if str(item).strip()]
    else:
        interest_list = []
    days = _int(raw.get("days"), 0)
    if days <= 0:
        days = len(raw.get("days")) if isinstance(raw.get("days"), list) else 0
    return {
        "title": _text(raw.get("title"), 100),
        "destination": _text(raw.get("destination"), 80),
        "startDate": _text(raw.get("startDate") or raw.get("start_date"), 60),
        "days": max(0, min(MAX_PLAN_DAYS, days)),
        "travelers": _text(raw.get("travelers"), 20),
        "budget": _known(raw.get("budget")),
        "interests": [item for item in interest_list[:10] if item not in ("待定", "无", "暂无")],
        "pace": _known(raw.get("pace")),
        "transport": _known(raw.get("transport")),
        "notes": _text(raw.get("notes"), 1000),
    }


def _template_lookup() -> dict[str, dict[str, Any]]:
    table: dict[str, dict[str, Any]] = {}
    for item in roadbook_templates.ROADBOOK_TEMPLATES:
        table[str(item.get("id") or "").lower()] = item
        table[str(item.get("name") or "").lower()] = item
    return table


def _day_date(start: date | None, index: int, fallback: str = "") -> tuple[str, str]:
    """Return (iso date, human label like 1月10日 周日)."""
    if fallback:
        parsed = _parse_date(fallback)
        if parsed:
            return parsed.isoformat(), f"{parsed.month}月{parsed.day}日 {WEEKDAYS[parsed.weekday()]}"
        return fallback, _text(fallback, 40)
    if start is None:
        return "", ""
    current = start + timedelta(days=max(0, index))
    return current.isoformat(), f"{current.month}月{current.day}日 {WEEKDAYS[current.weekday()]}"


def _route_from_days(trip_days: list[dict[str, Any]], destination: str) -> list[dict[str, str]]:
    stops: list[dict[str, Any]] = []
    for day in trip_days:
        city = _text(day.get("city"), 40)
        if not city:
            continue
        if stops and stops[-1]["name"] == city:
            stops[-1]["end"] = day["day"]
        else:
            stops.append({"name": city, "start": day["day"], "end": day["day"], "note": _text(day.get("theme"), 60)})
    out: list[dict[str, str]] = []
    for stop in stops[:MAX_ROUTE_STOPS]:
        start_day, end_day = stop["start"], stop["end"]
        days_label = f"D{start_day}" if start_day == end_day else f"D{start_day}-D{end_day}"
        out.append({"name": stop["name"], "days": days_label, "note": stop.get("note", "")})
    if not out and destination:
        out.append({"name": destination, "days": "全程", "note": "目的地"})
    return out


def _normalize_plan(plan: Any, fields: dict[str, Any], title: str) -> dict[str, Any]:
    raw = plan if isinstance(plan, dict) else {}
    destination = fields.get("destination") or _text(raw.get("destination"), 80)
    start = _parse_date(fields.get("startDate")) or _parse_date(raw.get("startDate") or raw.get("start_date"))
    days_count = fields.get("days") or 0
    raw_days = raw.get("days") if isinstance(raw.get("days"), list) else []
    if days_count > 0:
        # Chat-confirmed / edited days win over the stored plan length: the
        # conversation is the source of truth.
        count = max(1, min(MAX_PLAN_DAYS, days_count))
    elif raw_days:
        count = min(MAX_PLAN_DAYS, len(raw_days))
    else:
        count = 3

    trip_days: list[dict[str, Any]] = []
    for index in range(count):
        entry = raw_days[index] if index < len(raw_days) and isinstance(raw_days[index], dict) else {}
        day_no = _int(entry.get("day"), index + 1) or index + 1
        iso_date, human_date = _day_date(start, index, _text(entry.get("date"), 40))
        city = _text(entry.get("city"), 40) or destination or "目的地"
        theme = _text(entry.get("theme") or entry.get("title"), 80)
        if not theme:
            theme = {0: "抵达与安顿", count - 1: "慢游与返程"}.get(index, f"{destination or '目的地'} 探索")
        items: list[dict[str, str]] = []
        raw_items = entry.get("items") if isinstance(entry.get("items"), list) else []
        for item in raw_items[:MAX_DAYS_ITEMS]:
            if isinstance(item, str):
                if _text(item, 200):
                    items.append({"time": "", "title": _text(item, 80), "detail": "", "kind": "other"})
                continue
            if not isinstance(item, dict):
                continue
            item_title = _text(item.get("title") or item.get("name"), 100)
            item_detail = _text(item.get("detail") or item.get("desc") or item.get("description"), 600)
            if not item_title and item_detail:
                item_title, item_detail = item_detail[:40], item_detail
            if not item_title:
                continue
            kind = _text(item.get("kind") or item.get("type"), 20).lower()
            if kind not in ("traffic", "spot", "food", "stay", "show", "tip", "other"):
                kind = "other"
            items.append({"time": _text(item.get("time"), 24), "title": item_title, "detail": item_detail, "kind": kind,
                          "imageQuery": _text(item.get("imageQuery") or item.get("image_query"), 80)})
        if not items:
            for key, label in (("morning", "上午"), ("afternoon", "下午"), ("evening", "晚上")):
                part = _text(entry.get(key), 400)
                if part:
                    items.append({"time": label, "title": part[:40], "detail": part, "kind": "other"})
        if not items:
            if index == 0:
                items = [
                    {"time": "上午", "title": f"抵达{city}", "detail": "按你的交通方式抵达后入住，先安顿下来。", "kind": "traffic"},
                    {"time": "下午", "title": "街区漫步", "detail": "熟悉周边环境，逛一逛老城或特色街区。", "kind": "spot"},
                    {"time": "晚上", "title": "品尝当地味道", "detail": "选一家口碑本地菜馆，早点休息。", "kind": "food"},
                ]
            elif index == count - 1:
                items = [
                    {"time": "上午", "title": "收尾打卡", "detail": "把还没去的心愿地点补上，或找一家咖啡馆慢慢告别。", "kind": "spot"},
                    {"time": "下午", "title": "返程", "detail": "预留充足时间前往车站 / 机场，结束旅程。", "kind": "traffic"},
                ]
            else:
                items = [
                    {"time": "上午", "title": f"{city} 核心景点", "detail": "从你感兴趣的景点中选择一处深度游览。", "kind": "spot"},
                    {"time": "下午", "title": "自由探索", "detail": "按节奏安排一段慢游或体验活动。", "kind": "spot"},
                    {"time": "晚上", "title": "当地晚餐", "detail": "尝试当地特色菜，早点回住处休息。", "kind": "food"},
                ]
        tip = _text(entry.get("tip") or entry.get("tips"), 400)
        trip_days.append({
            "day": day_no,
            "date": iso_date,
            "dateLabel": human_date or iso_date,
            "city": city,
            "theme": theme,
            "items": items,
            "tip": tip,
        })

    route: list[dict[str, str]] = []
    raw_route = raw.get("route") if isinstance(raw.get("route"), list) else []
    for item in raw_route[:MAX_ROUTE_STOPS]:
        if isinstance(item, str):
            name = _text(item, 40)
            if name:
                route.append({"name": name, "days": "", "note": ""})
        elif isinstance(item, dict):
            name = _text(item.get("name") or item.get("city") or item.get("title"), 40)
            if name:
                route.append({"name": name, "days": _text(item.get("days") or item.get("day"), 20), "note": _text(item.get("note"), 60)})
    if not route:
        route = _route_from_days(trip_days, destination)

    navigation: list[dict[str, str]] = []
    raw_nav = raw.get("navigation") if isinstance(raw.get("navigation"), list) else []
    for item in raw_nav[:MAX_NAV_ITEMS]:
        if not isinstance(item, dict):
            continue
        from_city = _text(item.get("from"), 40)
        to_city = _text(item.get("to"), 40)
        if not from_city and not to_city:
            continue
        navigation.append({
            "from": from_city or "上一站",
            "to": to_city or "下一站",
            "mode": _text(item.get("mode") or item.get("transport"), 30) or (fields.get("transport") or "城际交通"),
            "duration": _text(item.get("duration") or item.get("time"), 40),
            "distance": _text(item.get("distance"), 40),
            "tip": _text(item.get("tip") or item.get("note"), 300),
        })
    if not navigation and len(route) > 1:
        mode = fields.get("transport") or "城际交通"
        for idx in range(len(route) - 1):
            navigation.append({
                "from": route[idx]["name"], "to": route[idx + 1]["name"], "mode": mode,
                "duration": "", "distance": "", "tip": "用时与班次以当地实时导航 / 官方购票渠道为准。",
            })

    practical_raw = raw.get("practical") if isinstance(raw.get("practical"), dict) else {}
    budget: list[dict[str, str]] = []
    raw_budget = practical_raw.get("budget") if isinstance(practical_raw.get("budget"), list) else []
    for item in raw_budget[:20]:
        if isinstance(item, dict):
            label = _text(item.get("item") or item.get("label") or item.get("name"), 40)
            amount = _text(item.get("amount") or item.get("subtotal") or item.get("value"), 40)
            note = _text(item.get("note") or item.get("detail"), 140)
            if label or amount:
                budget.append({"item": label or "项目", "note": note, "amount": amount})
        elif isinstance(item, str) and _text(item, 120):
            budget.append({"item": _text(item, 120), "note": "", "amount": ""})
    practical = {
        "weather": _text(practical_raw.get("weather"), 600),
        "packing": _lines(practical_raw.get("packing"), limit=20, each=80),
        "booking": _lines(practical_raw.get("booking"), limit=12, each=160),
        "tips": _lines(practical_raw.get("tips"), limit=12, each=160),
        "budgetNote": _text(practical_raw.get("budgetNote") or practical_raw.get("budget_note"), 300),
        "budget": budget,
    }

    sources: list[dict[str, str]] = []
    raw_sources = raw.get("sources") if isinstance(raw.get("sources"), list) else []
    for item in raw_sources[:MAX_SOURCE_ITEMS]:
        if not isinstance(item, dict):
            continue
        src_title = _text(item.get("title"), 140)
        src_url = _text(item.get("url"), 600)
        if not src_title and not src_url:
            continue
        if not re.match(r"^https?://", src_url, re.IGNORECASE):
            src_url = ""
        sources.append({"title": src_title or src_url, "url": src_url})

    tags: list[str] = []
    for candidate in [*_tags(raw.get("tags"), 10), *fields.get("interests", []), fields.get("budget"), fields.get("pace"), fields.get("transport")]:
        text = _text(candidate, 24).strip(" #")
        if text and text not in tags:
            tags.append(text)
    tags = tags[:8]

    date_range = ""
    if start is not None:
        end = start + timedelta(days=max(0, count - 1))
        date_range = f"{start.isoformat()} — {end.isoformat()}"
    else:
        date_range = _text(fields.get("startDate"), 60)

    return {
        "title": title,
        "destination": destination,
        "dateRange": date_range,
        "days": count,
        "travelers": fields.get("travelers") or "",
        "budget": fields.get("budget") or _text(raw.get("budget"), 20),
        "pace": fields.get("pace") or _text(raw.get("pace"), 20),
        "transport": fields.get("transport") or _text(raw.get("transport"), 20),
        "interests": fields.get("interests") or [],
        "notes": fields.get("notes") or "",
        "tags": tags,
        "tripDays": trip_days,
        "route": route,
        "navigation": navigation,
        "practical": practical,
        "sources": sources,
        "generatedAt": datetime.now(TZ_CN).strftime("%Y-%m-%d"),
        "disclaimer": DISCLAIMER,
        "templateName": "",
    }


async def _read_owned_block(block_id: str, context: "CapabilityExecutionContext") -> dict[str, Any] | None:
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


async def _latest_block_of_type(context: "CapabilityExecutionContext", types: tuple[str, ...]) -> dict[str, Any] | None:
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


async def roadbook_generate(arguments: dict[str, Any], context: "CapabilityExecutionContext") -> dict[str, Any]:
    """Render an editable roadbook HTML artifact from a submitted config drawer and a plan."""
    args = arguments if isinstance(arguments, dict) else {}
    # The config-drawer is an optional confirmation surface, not a prerequisite:
    # the user may give or change every value directly in chat. Fields resolve
    # from a submitted drawer when present, then from the confirmed plan's trip
    # metadata, and finally from the chat-confirmed `fields` argument (highest).
    args_fields = args.get("fields") if isinstance(args.get("fields"), dict) else {}
    chat_days = _int(args_fields.get("days"), 0)
    drawer_explicit = _text(args.get("drawerBlockId"), 64)
    drawer_doc: dict[str, Any] | None = None
    if drawer_explicit:
        drawer_doc = await _read_owned_block(drawer_explicit, context)
        if drawer_doc is None:
            return {"success": False, "ok": False, "code": "config_drawer_not_found",
                    "message": f"未找到路书配置抽屉块 {drawer_explicit}，可省略 drawerBlockId 改用对话中确认的配置。"}
    else:
        drawer_doc = await _latest_block_of_type(context, ("config-drawer",))
    values: dict[str, Any] = {}
    if drawer_doc is not None:
        response = drawer_doc.get("response")
        if isinstance(response, dict) and isinstance(response.get("values"), dict):
            values = response["values"]
    fields = _fields_from_response(values) if values else {}

    # Confirmed-plan gate: the itinerary must be rendered as a standard
    # `itinerary-plan` block and explicitly confirmed by the user before any
    # roadbook HTML is produced. The plan data always comes from that block.
    plan_block_id = _text(args.get("planBlockId"), 64)
    plan_doc: dict[str, Any] | None = None
    if plan_block_id:
        plan_doc = await _read_owned_block(plan_block_id, context)
        if plan_doc is None:
            return {"success": False, "ok": False, "code": "plan_block_not_found",
                    "message": f"未找到行程规划卡 {plan_block_id}，请先渲染 itinerary-plan 并等待用户确认。"}
    else:
        plan_doc = await _latest_block_of_type(context, ("itinerary-plan",))
    if plan_doc is None:
        return {"success": False, "ok": False, "code": "plan_not_confirmed",
                "message": "尚未生成行程规划，用户还没有确认行程，不能直接生成路书。",
                "next": "请先用 ui_block 渲染 itinerary-plan（行程规划卡，state=pending），等用户点「确认行程，生成路书」收到 [块提交] 后再调用 roadbook_generate。"}
    plan_response = plan_doc.get("response")
    plan_action = str(plan_response.get("actionKey") or "") if isinstance(plan_response, dict) else ""
    plan_values = plan_response.get("values") if isinstance(plan_response, dict) and isinstance(plan_response.get("values"), dict) else {}
    if not isinstance(plan_response, dict):
        return {"success": False, "ok": False, "code": "plan_not_confirmed", "blockId": str(plan_doc.get("id") or ""),
                "message": "行程规划尚未经用户确认，不能直接生成路书。",
                "next": "请等待用户在行程规划卡上点「确认行程，生成路书」；不要先调用 roadbook_generate。"}
    if plan_action != "confirm" and str(plan_values.get("decision") or "") != "confirm":
        return {"success": False, "ok": False, "code": "plan_not_confirmed", "blockId": str(plan_doc.get("id") or ""),
                "actionKey": plan_action, "message": "用户没有确认当前行程规划，不能生成路书。",
                "next": "用户提交了修改意见或取消了行程：请按意见调整行程并重新渲染新的 itinerary-plan 块（新 id、state=pending）后再次等待确认；不要调用 roadbook_generate。"}
    plan_payload = plan_doc.get("payload") if isinstance(plan_doc.get("payload"), dict) else {}
    original_plan = plan_payload.get("plan") if isinstance(plan_payload.get("plan"), dict) else {}
    plan = original_plan
    # A user may have manually edited the itinerary in the card before confirming:
    # the edited plan travels in response.values.plan and takes precedence.
    edited_plan = plan_values.get("plan") if isinstance(plan_values, dict) else None
    edited_trip = plan_values.get("trip") if isinstance(plan_values, dict) and isinstance(plan_values.get("trip"), dict) else {}
    edited_title = ""
    response_days = 0
    if isinstance(edited_plan, dict) and isinstance(edited_plan.get("days"), list) and edited_plan.get("days"):
        plan = edited_plan
        # An explicit user edit of the plan title must win over the title the
        # agent passes in arguments (it usually repeats the previous roadbook
        # title, which would silently discard the user's change).
        candidate_title = _text(edited_plan.get("title"), 120)
        if candidate_title and candidate_title != _text(original_plan.get("title"), 120):
            edited_title = candidate_title
        if edited_trip:
            plan_payload = {**plan_payload, "trip": edited_trip}
            # 用户在行程规划卡里手改过的行程字段优先于配置抽屉里的旧值：
            # _normalize_plan 先读 fields，不合并的话目的地 / 预算 / 节奏会被旧值盖回去。
            merged_fields = dict(fields)
            for key in ("destination", "travelers", "budget", "pace", "transport"):
                value = _text(edited_trip.get(key), 80)
                if value:
                    merged_fields[key] = value
            edited_days = _int(edited_trip.get("days"), 0)
            if edited_days > 0:
                merged_fields["days"] = min(MAX_PLAN_DAYS, edited_days)
                response_days = min(MAX_PLAN_DAYS, edited_days)
            edited_interests = edited_trip.get("interests")
            if isinstance(edited_interests, (list, tuple)):
                merged_fields["interests"] = [str(item).strip() for item in edited_interests if str(item).strip()][:10]
            elif isinstance(edited_interests, str):
                merged_fields["interests"] = [item.strip() for item in re.split(r"[,，、;/；\n]+", edited_interests) if item.strip()][:10]
            edited_range = _text(edited_trip.get("dateRange"), 60)
            edited_start = re.search(r"\d{4}[-/.]\d{1,2}[-/.]\d{1,2}", edited_range or "")
            if edited_start:
                merged_fields["startDate"] = edited_start.group(0)
            fields = merged_fields
    if not isinstance(plan.get("days"), list) or not plan.get("days"):
        return {"success": False, "ok": False, "code": "plan_empty", "blockId": str(plan_doc.get("id") or ""),
                "message": "已确认的行程规划缺少每日行程数据，无法生成路书。",
                "next": "请重新渲染 itinerary-plan，payload.plan.days 至少包含一天完整安排，再让用户确认。"}
    plan_meta = plan_payload.get("trip") if isinstance(plan_payload.get("trip"), dict) else {}
    if not values:
        # No submitted drawer (upload-entry flow, or the user skipped the config
        # form and talked to the agent): derive the fields from the confirmed
        # itinerary-plan trip metadata (same keys the config drawer submits).
        trip_fallback = {
            "destination": plan_meta.get("destination") or plan.get("destination") or "",
            "startDate": plan_meta.get("dateRange") or plan_meta.get("startDate") or plan.get("startDate") or "",
            "days": plan_meta.get("days") or len(plan.get("days") or []),
            "travelers": plan_meta.get("travelers") or "",
            "budget": plan_meta.get("budget") or "",
            "pace": plan_meta.get("pace") or "",
            "transport": plan_meta.get("transport") or "",
            "interests": plan_meta.get("interests") if isinstance(plan_meta.get("interests"), list) else "",
            "notes": plan_meta.get("notes") or "",
        }
        if isinstance(edited_trip, dict):
            for key in ("destination", "dateRange", "startDate", "days", "travelers", "budget", "pace", "transport", "interests", "notes"):
                if edited_trip.get(key) not in (None, "", []):
                    trip_fallback[key] = edited_trip[key]
        fields = _fields_from_response({"fields": trip_fallback})
    if args_fields:
        # The latest values the user confirmed/changed in chat win over every
        # stored form or plan value ("conversation is the source of truth").
        overlay = _fields_from_response({"fields": args_fields})
        for key in ("title", "destination", "startDate", "days", "travelers", "budget", "interests", "pace", "transport", "notes"):
            value = overlay.get(key)
            if value not in (None, "", []):
                fields[key] = value
    if not fields.get("destination") and not fields.get("days"):
        return {
            "success": False, "ok": False, "code": "config_fields_missing",
            "message": "缺少目的地或天数，无法生成路书。",
            "next": "请让用户在对话中补充目的地、出发日期和天数，或填写配置卡后再生成；也可在 fields 参数里带上已确认的值。",
        }
    plan_block_id = str(plan_doc.get("id") or "")
    template_raw = (_text(args.get("templateId"), 60) or _text(args_fields.get("templateId"), 60)
                    or _text(values.get("templateId"), 60)
                    or _text(plan_payload.get("templateId"), 60) or _text(plan_meta.get("templateId"), 60))
    lookup = _template_lookup()
    template = lookup.get(template_raw.lower()) if template_raw else None
    if template is None and template_raw:
        for item in roadbook_templates.ROADBOOK_TEMPLATES:
            name = str(item.get("name") or "")
            if name and (template_raw.lower() in name.lower() or name in template_raw):
                template = item
                break
    template_note = ""
    if template is None:
        template = next((item for item in roadbook_templates.ROADBOOK_TEMPLATES if item.get("recommended")),
                        roadbook_templates.ROADBOOK_TEMPLATES[0])
        if template_raw:
            template_note = f"未识别的模板 {template_raw}，已回退到推荐模板"
        else:
            template_note = "未指定模板，使用推荐模板"

    # Only a day count the user gave/changed in conversation (chat fields or an
    # edited confirmed plan) overrides the length of the confirmed plan; a stale
    # drawer value never silently truncates or pads the itinerary.
    override_days = chat_days or response_days
    days = (override_days
            or (len(plan.get("days")) if isinstance(plan.get("days"), list) else 0)
            or fields.get("days") or 3)
    title = (edited_title or _text(args.get("title"), 120) or _text(plan.get("title"), 120)
             or _text(plan_payload.get("title"), 120) or fields.get("title")
             or f"{fields.get('destination') or '我的旅行'} {days} 天路书")
    plan_fields = dict(fields)
    plan_fields["days"] = override_days if override_days > 0 else 0
    data = _normalize_plan(plan, plan_fields, title)
    data["templateName"] = str(template.get("name") or "")
    data["templateId"] = str(template.get("id") or "")

    # Live progress card: one `task` block updated in place while the roadbook
    # renders (route lookup -> template -> illustrations). Best-effort only.
    started_at = time.monotonic()
    progress_block_id = ""
    roadbook_progress = None
    try:
        from . import progress as roadbook_progress
        progress_block_id = roadbook_progress.task_block_id(
            message_id=str(context.message_id or ""), plan_block_id=plan_block_id,
        )
    except Exception as exc:  # noqa: BLE001 - progress is optional
        logger.warning("roadbook progress init failed: %s", str(exc)[:200])

    async def _progress(
        *,
        state: str,
        percent: int,
        stage: str,
        detail: str,
        sections: list[dict[str, Any]],
    ) -> None:
        if not progress_block_id or roadbook_progress is None:
            return
        try:
            block = roadbook_progress.build_task_block(
                progress_block_id, title=title, state=state, percent=percent,
                stage=stage, detail=detail, sections=sections,
                elapsed_seconds=time.monotonic() - started_at,
            )
            turn = context.turn_context if isinstance(context.turn_context, dict) else {}
            agent_version = turn.get("agent_version")
            await roadbook_progress.write_task_block(
                block,
                main_id=str(context.tenant_id or ""),
                user_id=str(context.user_id or ""),
                conversation_id=str(context.conversation_id or ""),
                message_id=str(context.message_id or ""),
                tool_call_id=str(context.action_id or ""),
                agent_key=str(turn.get("agent_key") or turn.get("agentKey") or ""),
                agent_version=agent_version if isinstance(agent_version, int) and not isinstance(agent_version, bool) else None,
            )
        except Exception as exc:  # noqa: BLE001 - never fail the roadbook for a progress write
            logger.warning("roadbook progress update failed: %s", str(exc)[:200])

    def _sections(
        geo: str, render: str, media: str, finish: str,
        *, geo_note: str = "", render_note: str = "", media_note: str = "",
    ) -> list[dict[str, Any]]:
        rows = [
            ("geo", "真实路线与里程", geo, geo_note),
            ("render", "渲染路书模板", render, render_note),
            ("media", "AI 插画配图", media, media_note),
            ("finish", "整理产出物", finish, ""),
        ]
        return [
            {"id": sid, "title": label, "status": status, **(({"note": note}) if note else {})}
            for sid, label, status, note in rows
        ]

    await _progress(
        state="running", percent=10, stage="geo",
        detail="正在规划真实路线与里程…",
        sections=_sections("running", "pending", "pending", "pending"),
    )

    # Real driving geometry: Photon geocoding + OSRM route (best effort; falls back to the sketch map).
    route_stops = [str(item.get("name") or "") for item in data.get("route") or [] if isinstance(item, dict)]
    geo: dict[str, Any] = {"status": "unavailable", "reason": "disabled"}
    if os.environ.get("MOVO_ROADBOOK_GEO", "1").strip().lower() not in ("0", "false", "off", "no"):
        try:
            from . import geo as roadbook_geo
            geo = await roadbook_geo.build_route_geo(route_stops, str(fields.get("destination") or ""))
        except Exception as exc:  # noqa: BLE001 - geo is best effort and must never block the roadbook
            logger.warning("roadbook geo lookup failed: %s", str(exc)[:200])
            geo = {"status": "unavailable", "reason": "error"}
    data["geo"] = geo
    await _progress(
        state="running", percent=30, stage="render",
        detail="正在渲染路书模板…",
        sections=_sections(
            "done", "running", "pending", "pending",
            geo_note=("已接入真实路线" if isinstance(geo, dict) and geo.get("status") == "ok" else "已使用示意路线"),
        ),
    )

    # Decide which itinerary items get an illustration BEFORE the first render, so that only
    # those image areas show the loading placeholder (the rest stay text-only).
    media_limit = max(0, min(12, _int(args.get("mediaLimit"), 6)))
    try:
        from . import media as roadbook_media_selector
        data["imageSlots"] = [str(s.get("slot") or "") for s in roadbook_media_selector.select_image_slots(data, media_limit)
                              if isinstance(s, dict) and s.get("slot")]
    except Exception as exc:  # noqa: BLE001 - slot selection is optional
        logger.warning("roadbook media slot selection failed: %s", str(exc)[:200])
        data["imageSlots"] = []
    try:
        html_text = roadbook_templates.render_roadbook(str(template.get("id") or ""), data)
    except Exception as exc:  # noqa: BLE001 - renderer must never crash the turn
        logger.exception("roadbook render failed: %s", str(exc)[:300])
        await _progress(
            state="failed", percent=100, stage="render",
            detail="路书模板渲染失败，请稍后重试。",
            sections=_sections("done", "failed", "pending", "pending"),
        )
        return {"success": False, "ok": False, "code": "render_failed", "message": "路书模板渲染失败，请稍后重试。"}
    if not isinstance(html_text, str) or not html_text.strip():
        await _progress(
            state="failed", percent=100, stage="render",
            detail="路书模板渲染为空。",
            sections=_sections("done", "failed", "pending", "pending"),
        )
        return {"success": False, "ok": False, "code": "render_failed", "message": "路书模板渲染为空。"}
    if len(html_text) > 250000:
        await _progress(
            state="failed", percent=100, stage="render",
            detail=f"路书 HTML 超过 250000 字符（{len(html_text)}），请精简行程条目后重试。",
            sections=_sections("done", "failed", "pending", "pending"),
        )
        return {"success": False, "ok": False, "code": "html_too_large",
                "message": f"路书 HTML 超过 250000 字符（{len(html_text)}），请精简行程条目或实用信息后重试。"}

    route_names = [item["name"] for item in data["route"] if item.get("name")]
    summary = _text(args.get("summary"), 160) or " · ".join(
        part for part in [f"{data['days']} 天", " → ".join(route_names[:4]), str(template.get("name") or "")] if part
    )
    directive = {
        "v": 2, "type": "artifact", "title": title, "kind": "html",
        "data": {"html": html_text, "summary": summary},
    }
    # Async image fill: AI illustration first, open-web image search as fallback. Never blocks the roadbook.
    media_scheduled = False
    turn_ctx = context.turn_context if isinstance(context.turn_context, dict) else {}
    try:
        from . import media as roadbook_media
        media_task = roadbook_media.start_fill(
            main_id=str(context.tenant_id or ""),
            user_id=str(context.user_id or ""),
            session_id=str(context.conversation_id or ""),
            title=title,
            template_id=str(template.get("id") or ""),
            data=data,
            base_version=1,
            message_id=str(context.message_id or ""),
            tool_call_id=str(context.action_id or ""),
            limit=media_limit,
            task_block_id=progress_block_id,
            agent_key=str(turn_ctx.get("agent_key") or turn_ctx.get("agentKey") or ""),
            agent_version=(turn_ctx.get("agent_version") if isinstance(turn_ctx.get("agent_version"), int) and not isinstance(turn_ctx.get("agent_version"), bool) else None),
        )
        media_scheduled = media_task is not None
    except Exception as exc:  # noqa: BLE001 - image fill is optional
        logger.warning("roadbook media scheduling failed: %s", str(exc)[:200])

    geo_ok = isinstance(geo, dict) and geo.get("status") == "ok"
    if media_scheduled:
        await _progress(
            state="running", percent=65, stage="media",
            detail=f"路书已生成，正在补齐配图（0/{max(0, len(data.get('imageSlots') or []))} 张）…",
            sections=_sections("done", "done", "running", "done",
                                geo_note=("已接入真实路线" if geo_ok else "已使用示意路线")),
        )
    else:
        await _progress(
            state="done", percent=100, stage="done",
            detail="路书已生成。",
            sections=_sections("done", "done", "done", "done",
                                geo_note=("已接入真实路线" if geo_ok else "已使用示意路线")),
        )
    return {
        "success": True, "ok": True, "title": title, "chars": len(html_text),
        "templateId": template.get("id"), "templateName": template.get("name"),
        "planBlockId": plan_block_id, "days": data["days"], "route": route_names, "templateNote": template_note,
        "summary": summary,
        "geo": ({"status": "ok", "source": geo.get("attribution") or "", "legs": geo.get("legs") or [], "total": geo.get("total") or {}}
                if geo_ok else {"status": "unavailable", "reason": str((geo or {}).get("reason") or "")}),
        "media": {"scheduled": media_scheduled, "note": "配图在后台异步补齐：默认优先生成 AI 插画，失败时回退网络图片搜索；初始 HTML 的图片区显示加载占位，不阻塞路书。"},
        "disclaimer": DISCLAIMER,
        "next": "路书已渲染并保存为可编辑 HTML 产出物（artifact 卡片），真实路线图与里程已尽力接入 OSRM。配图（AI 插画优先）将在后台补齐，进度会更新在 task 卡片上，图片区先显示加载占位，不要等待配图、不要向用户说图片已经完成；用 2–3 句话告诉用户亮点、模板，以及点击路书卡片可在线编辑文字、圈选评论、查看版本与导出。不要复述整份 HTML。",
        "__movo_ui": directive,
        # The progress task card is written directly to the block store while the
        # roadbook renders. Reference it as a second directive on this tool
        # result so the block stays part of the assistant message after a reload
        # (live discovery alone only renders it while the turn is running).
        **(
            {"__movo_ui_extra": [{"v": 2, "type": "block", "blockId": progress_block_id}]}
            if progress_block_id else {}
        ),
    }


def roadbook_generate_input_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "drawerBlockId": {
                "type": "string",
                "description": "Block id of the submitted roadbook config-drawer (for example roadbook_config_drawer_ab12). Omit to let the tool find the newest submitted config-drawer in this conversation.",
            },
            "planBlockId": {
                "type": "string",
                "description": "Block id of the CONFIRMED itinerary-plan block you rendered with ui_block (for example roadbook_plan_ab12) and the user confirmed by clicking its confirm button. The tool reads payload.plan from that block. Omit to let the tool find the newest itinerary-plan block in this conversation; it must be state=submitted with actionKey=confirm, otherwise the tool refuses (plan_not_confirmed) and you must first render/re-render an itinerary-plan card and wait for confirmation.",
            },
            "templateId": {"type": "string", "description": "Optional template id override (rb-journal / rb-route / rb-film / rb-ink / rb-pop). Normally omit: read from the chat-confirmed fields / submitted drawer / itinerary-plan block."},
            "fields": {
                "type": "object",
                "description": "Config values the user gave, changed or confirmed in chat; highest priority over the stored drawer and plan. Keys: destination, startDate, days, travelers, budget, interests (string or list), pace, transport, notes, templateId. The config-drawer is optional: when the user talked through the requirements, pass the final values here (or ensure payload.trip of the confirmed plan carries them).",
                "additionalProperties": True,
            },
            "title": {"type": "string", "maxLength": 120, "description": "Optional roadbook title; default is the confirmed plan title or '<destination> <days> 天路书'."},
            "summary": {"type": "string", "maxLength": 160, "description": "Optional version summary."},
            "mediaLimit": {"type": "integer", "minimum": 0, "maximum": 12, "description": "How many itinerary items get an illustration (default 6; 0 disables). Images are filled asynchronously after the roadbook is shown; the image areas show a loading placeholder first."},
        },
        "additionalProperties": False,
    }


__all__ = ["roadbook_generate", "roadbook_generate_input_schema", "DISCLAIMER"]
