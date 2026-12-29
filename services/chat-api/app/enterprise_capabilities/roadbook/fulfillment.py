"""Roadbook pre-trip fulfillment: requirements -> mock supplier offers -> cost / booking checklist -> AssetHub.

Pipeline (offline this round):
    confirmed TripPlan -> build_requirements() -> SupplierGateway.search() with mock adapters
    -> pick the cheapest bookable Offer per requirement -> totals grouped by currency
    -> markdown/json checklist -> AssetHub deliverable (role=deliverable).

The public contracts live in ``fulfillment_suppliers`` and are re-exported here.
``generate_fulfillment(plan, ..., context)`` is the integration entry point;
``roadbook_fulfillment(arguments, context)`` is a ready-to-register capability handler.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Sequence

from app.assets import hub as asset_hub

from .fulfillment_suppliers import (
    AVAILABILITY_LABELS,
    BaseSupplierAdapter,
    CATEGORIES,
    CATEGORY_LABELS,
    CATEGORY_UNITS,
    CURRENCY_SYMBOLS,
    DEFAULT_CURRENCY,
    DEFAULT_OFFER_TTL_MINUTES,
    FulfillmentRequirement,
    LIVE_NOTE,
    MOCK_ADAPTER_TYPES,
    MOCK_NOTE,
    MOCK_TITLE,
    MockHotelAdapter,
    MockSupplierAdapter,
    MockTicketAdapter,
    MockTrainAdapter,
    MockTransportAdapter,
    Offer,
    PRODUCER_NAME,
    SupplierAdapter,
    SupplierGateway,
    SupplierRegistry,
    SupplierSearchResult,
    _failure,
    _int,
    _iso,
    _optional_int,
    _text,
    _utc,
    _utcnow,
    build_mock_registry,
    compute_totals,
    normalize_offers,
    select_offer,
)

logger = logging.getLogger(__name__)

_TRAIN_RE = re.compile(r"高铁|(?<!电)动车|火车|铁路|列车|城际列车|复兴号|和谐号")
_ROUTE_RE = re.compile(r"^(.+?)\s*(?:→|->|—>|=>|⇒|至)\s*(.+)$")
_FREE_RE = re.compile(r"免费|免票|无需门票|不要门票|免门票")


# -- TripPlan parsing -------------------------------------------------------------

def _unwrap_plan(plan: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    """Accept TripPlan dicts, itinerary-plan payloads/wrappers and block documents."""
    raw: Any = plan
    if hasattr(raw, "model_dump"):
        try:
            raw = raw.model_dump()
        except Exception:  # noqa: BLE001 - fall back to the original object
            pass
    if isinstance(raw, (list, tuple)):
        return {"days": list(raw)}, {}
    if not isinstance(raw, dict):
        return {}, {}
    trip: dict[str, Any] = {}
    if isinstance(raw.get("payload"), dict) and "days" not in raw and "plan" not in raw:
        raw = raw["payload"]
    if isinstance(raw.get("plan"), dict) and not isinstance(raw.get("days"), list):
        source = raw
        if isinstance(source.get("trip"), dict):
            trip.update(source["trip"])
        for key in ("title", "travelers", "destination", "dateRange", "budget", "transport"):
            if source.get(key) not in (None, "", [], {}) and key not in trip:
                trip[key] = source[key]
        raw = raw["plan"]
    if isinstance(raw.get("trip"), dict):
        trip = {**trip, **raw["trip"]}
    for key in ("title", "travelers", "destination", "dateRange", "budget", "transport"):
        if raw.get(key) not in (None, "", [], {}) and key not in trip:
            trip[key] = raw[key]
    return raw, trip


def _clean_city(value: Any, default: str = "") -> str:
    text = _text(value, 80)
    if not text:
        return default
    for arrow in ("→", "->", "—>", "=>", "—", "–", " 至 ", "至"):
        if arrow in text:
            text = text.split(arrow)[-1].strip()
    for separator in ("·", "•", "|", "/", "，", ",", "、"):
        if separator in text:
            text = text.split(separator)[0].strip()
    return text or default


def _clean_place(value: Any) -> str:
    text = _text(value, 80).strip(" -—–:：,，。.;；")
    text = re.sub(r"^(?:从|由|在)\s*", "", text)
    text = re.sub(r"(?:出发|启程|乘车|坐车)$", "", text).strip()
    return text


def _place_city(value: Any) -> str:
    text = _clean_city(value)
    text = re.sub(r"(?:火车站|高铁站|站|机场)$", "", text)
    return text.strip()


def _parse_route(value: Any) -> tuple[str, str]:
    text = _text(value, 140)
    if not text:
        return "", ""
    match = _ROUTE_RE.match(text)
    if not match:
        return "", ""
    return _clean_place(match.group(1)), _clean_place(match.group(2))


def _transport_hint(title: str, city: str) -> tuple[str, str, str]:
    """Return (from_place, to_place, hint) for a non-train traffic item."""
    text = _text(title, 120)
    from_place, to_place = _parse_route(text)
    if from_place and to_place:
        return from_place, to_place, ""
    arrived = re.match(r"^抵达\s*(.+)$", text)
    if arrived:
        place = _clean_place(arrived.group(1))
        return place, (city if place != city else ""), "接驳"
    returned = re.match(r"^(?:返程|返回|回程)\s*(.+)$", text)
    if returned:
        return city, _clean_place(returned.group(1)), "送站/送机"
    if not re.search(r"(?:出发|启程)$", text):
        heading = re.search(r"(?:前往|去往|到达|到|至)\s*(.+)$", text)
        if heading:
            destination = _clean_place(heading.group(1))
            if destination and destination not in ("站", "机场"):
                return city, destination, "包车/前往"
    return city, "", "当地交通"


def _parse_iso_date(value: Any) -> date | None:
    raw = _text(value, 40)
    match = re.search(r"(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})", raw)
    if not match:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def _traveler_count(trip: dict[str, Any]) -> int:
    raw = _text(trip.get("travelers") or trip.get("people") or trip.get("party"), 40)
    numbers = [int(part) for part in re.findall(r"\d+", raw)]
    if not numbers:
        return 1
    if re.search(r"大.*小|成人.*儿童|成人.*小孩", raw):
        total = sum(numbers)
    else:
        total = numbers[0]
    return max(1, min(20, total))


def build_requirements(plan: Any) -> list[FulfillmentRequirement]:
    """Derive hotel / train / ticket / transport requirements from a TripPlan.

    - ``stay`` items -> one hotel requirement per city stay block, nights merged;
    - ``traffic`` items mentioning trains or station-to-station routes -> train;
      other traffic items -> local transport;
    - ``spot`` / ``show`` items -> ticket (free hints are carried in metadata);
    - ``navigation`` entries -> train/transport, de-duplicated against traffic items.

    Requirements have deterministic ids and keep their source day/item.
    ``food`` / ``tip`` / ``other`` items are ignored rather than forced.
    """
    raw, trip = _unwrap_plan(plan)
    days = raw.get("days") if isinstance(raw.get("days"), list) else []
    travelers = _traveler_count(trip)
    default_city = _clean_city(trip.get("destination"))
    requirements: list[FulfillmentRequirement] = []
    seen: set[str] = set()
    last_hotel: FulfillmentRequirement | None = None
    last_hotel_day: int | None = None
    previous_city = ""

    def add(req: FulfillmentRequirement) -> FulfillmentRequirement | None:
        if req.id in seen:
            return None
        seen.add(req.id)
        requirements.append(req)
        return req

    for index, day in enumerate(days):
        if not isinstance(day, dict):
            continue
        day_no = _int(day.get("day"), index + 1) or index + 1
        day_date = _text(day.get("date"), 40)
        city = _clean_city(day.get("city"), default_city)
        items = day.get("items") if isinstance(day.get("items"), list) else []
        stay_handled = False
        for item_index, item in enumerate(items):
            if isinstance(item, str):
                item = {"title": item, "kind": "other"}
            if not isinstance(item, dict):
                continue
            kind = _text(item.get("kind") or item.get("type"), 20).lower()
            title = _text(item.get("title") or item.get("name"), 120)
            detail = _text(item.get("detail") or item.get("desc") or item.get("description"), 600)
            if not title and not detail:
                continue
            if not title:
                title = detail[:60]
            base_meta = {
                "source_type": "item", "item_kind": kind, "source_days": [day_no], "source_items": [title],
                "travelers": travelers, "item_index": item_index,
            }
            if kind == "stay":
                if stay_handled:
                    continue
                stay_handled = True
                if last_hotel is not None and last_hotel_day == day_no - 1 and last_hotel.city == city and city:
                    night = last_hotel.nights + 1
                    last_hotel.nights = night
                    last_hotel.quantity = night
                    last_hotel.metadata.setdefault("source_days", []).append(day_no)
                    last_hotel.metadata.setdefault("source_items", []).append(title)
                    parsed = _parse_iso_date(day_date)
                    if parsed:
                        last_hotel.check_out = (parsed + timedelta(days=1)).isoformat()
                    first_day = int(last_hotel.day or day_no)
                    last_hotel.title = f"{city} {night} 晚住宿"
                    last_hotel.query = f"{city} 酒店 {last_hotel.check_in or '待定'} 入住 {night} 晚 {travelers} 人".strip()
                    last_hotel.reason = (f"第 {first_day} 天住宿安排（{city}）" if first_day == day_no
                                         else f"第 {first_day}–{day_no} 天连续住宿（{night} 晚，{city}）")
                    last_hotel_day = day_no
                    continue
                check_in = day_date
                parsed = _parse_iso_date(day_date)
                check_out = (parsed + timedelta(days=1)).isoformat() if parsed else ""
                req = FulfillmentRequirement(
                    category="hotel",
                    title=f"{city or '目的地'} 1 晚住宿",
                    day=day_no, date=day_date, city=city,
                    query=f"{city or '目的地'} 酒店 {check_in or '待定'} 入住 1 晚 {travelers} 人".strip(),
                    quantity=1, nights=1, check_in=check_in, check_out=check_out,
                    reason=f"第 {day_no} 天住宿安排（{city or '目的地'}）",
                    source_day=day_no, source_item=title,
                    metadata={**base_meta, "item_kind": "stay"},
                )
                if add(req) is not None:
                    last_hotel, last_hotel_day = req, day_no
                continue
            if kind == "traffic":
                route_from, route_to = _parse_route(title)
                if not (route_from and route_to):
                    route_from, route_to = _parse_route(detail)
                if _TRAIN_RE.search(f"{title} {detail}") or (route_from.endswith("站") and route_to.endswith("站") and route_from and route_to):
                    if not route_from and not route_to:
                        route_to = city
                        route_from = previous_city if previous_city and previous_city != city else ""
                    if not route_from and not route_to:
                        continue
                    req = FulfillmentRequirement(
                        category="train",
                        title=f"{route_from or '出发地'} → {route_to or '目的地'} 火车票",
                        day=day_no, date=day_date, city=city,
                        from_=route_from, to=route_to,
                        query=f"{route_from or city} 到 {route_to or city} 火车票".strip(),
                        quantity=travelers,
                        reason=f"城际火车出行（第 {day_no} 天）",
                        source_day=day_no, source_item=title,
                        metadata={**base_meta, "item_kind": "traffic"},
                    )
                    add(req)
                else:
                    from_place, to_place, transfer_hint = _transport_hint(title, city)
                    req = FulfillmentRequirement(
                        category="transport",
                        title=title,
                        day=day_no, date=day_date, city=city,
                        from_=from_place, to=to_place,
                        query=" ".join(part for part in [city, title, "包车 打车 接送"] if part)[:160],
                        quantity=1,
                        reason=f"第 {day_no} 天当地交通（{transfer_hint}）",
                        source_day=day_no, source_item=title,
                        metadata={**base_meta, "item_kind": "traffic", "transfer_hint": transfer_hint},
                    )
                    add(req)
                continue
            if kind in ("spot", "show"):
                is_free = bool(_FREE_RE.search(f"{title} {detail}"))
                req = FulfillmentRequirement(
                    category="ticket",
                    title=title,
                    day=day_no, date=day_date, city=city,
                    query=f"{city} {title} {'演出票' if kind == 'show' else '门票'}".strip(),
                    quantity=travelers,
                    reason=f"第 {day_no} 天{'演出/体验' if kind == 'show' else '景点'}门票",
                    source_day=day_no, source_item=title,
                    metadata={**base_meta, "item_kind": kind, "free": is_free},
                )
                add(req)
        previous_city = city or previous_city

    navigation = raw.get("navigation") if isinstance(raw.get("navigation"), list) else []
    for nav_index, entry in enumerate(navigation):
        if not isinstance(entry, dict):
            continue
        start = _clean_place(entry.get("from") or entry.get("from_city"))
        end = _clean_place(entry.get("to") or entry.get("to_city"))
        if not start or not end:
            continue
        mode = _text(entry.get("mode") or entry.get("transport"), 40)
        base_meta = {
            "source_type": "navigation", "navigation_index": nav_index, "mode": mode,
            "travelers": travelers, "duration": _text(entry.get("duration") or entry.get("time"), 40),
            "distance": _text(entry.get("distance"), 40),
        }
        if _TRAIN_RE.search(mode):
            req = FulfillmentRequirement(
                category="train", title=f"{start} → {end} 火车票", city=_place_city(end),
                from_=start, to=end, query=f"{start} 到 {end} 火车票 {mode}".strip(),
                quantity=travelers, reason=f"城际火车交通（{mode or '火车'}）",
                source_day=None, source_item=f"navigation: {start} → {end}", metadata=base_meta,
            )
        else:
            req = FulfillmentRequirement(
                category="transport", title=f"{start} → {end} 交通", city=_place_city(end),
                from_=start, to=end, query=f"{start} 到 {end} {mode or '交通'} 包车 打车".strip(),
                quantity=1, reason=f"当地/城际交通（{mode or '导航路段'}）",
                source_day=None, source_item=f"navigation: {start} → {end}", metadata=base_meta,
            )
        add(req)
    return requirements


def _coerce_requirements(source: Sequence[Any]) -> list[FulfillmentRequirement]:
    out: list[FulfillmentRequirement] = []
    seen: set[str] = set()
    for index, item in enumerate(source or []):
        if isinstance(item, FulfillmentRequirement):
            req = item.model_copy(deep=True)
        elif isinstance(item, dict):
            req = FulfillmentRequirement.model_validate(item)
        elif hasattr(item, "model_dump"):
            req = FulfillmentRequirement.model_validate(item.model_dump())
        else:
            raise ValueError(f"requirements[{index}] must be a FulfillmentRequirement or dict")
        if req.id in seen:
            continue
        seen.add(req.id)
        out.append(req)
    return out


# -- rendering -------------------------------------------------------------------

def _normalize_format(value: Any) -> str:
    return "json" if _text(value, 20).lower() == "json" else "markdown"


def _format_money(value: Any, currency: str = "") -> str:
    try:
        amount = float(value)
    except (TypeError, ValueError):
        return "—"
    code = _text(currency, 12).upper()
    symbol = CURRENCY_SYMBOLS.get(code, "")
    if symbol:
        return f"{symbol}{amount:,.2f}"
    return f"{amount:,.2f} {code}".strip()


def _availability_text(offer: dict[str, Any]) -> str:
    raw = _text(offer.get("availability"), 40)
    label = AVAILABILITY_LABELS.get(raw, raw or "库存未知")
    stock = offer.get("stock")
    return f"{label}（库存 {stock}）" if stock is not None else f"{label}（库存未知）"


def _render_markdown(document: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append(f"# {document.get('title') or MOCK_TITLE}")
    lines.append("")
    lines.append(f"> ⚠️ {document.get('note') or MOCK_NOTE}")
    lines.append("")
    requirements = document.get("requirements") or []
    items = document.get("items") or []
    fulfilled = sum(1 for item in items if item.get("selected"))
    lines.append(f"- 生成时间：{document.get('generatedAt') or ''}")
    lines.append(f"- 需求项：{len(requirements)} 项；已匹配最低可订报价：{fulfilled} 项；未匹配：{len(requirements) - fulfilled} 项")
    by_currency = (document.get("totals") or {}).get("by_currency") or {}
    lines.append("")
    lines.append("## 费用汇总")
    lines.append("")
    lines.append("| 币种 | 预估合计 |")
    lines.append("| --- | ---: |")
    if by_currency:
        for currency, amount in by_currency.items():
            lines.append(f"| {currency} | {_format_money(amount, currency)} |")
    else:
        lines.append("| — | 暂无可预订报价 |")
    lines.append("")
    lines.append("> 合计 = 每个需求项选中的最低可订报价 × 数量，按币种分别累加；不含税费、手续费与个人消费。")
    grouped: dict[str, list[tuple[int, dict[str, Any]]]] = {}
    for number, item in enumerate(items, start=1):
        grouped.setdefault(str(item.get("category") or ""), []).append((number, item))
    for category in CATEGORIES:
        entries = grouped.get(category) or []
        if not entries:
            continue
        lines.append("")
        lines.append(f"## {CATEGORY_LABELS[category]}")
        unit = CATEGORY_UNITS[category]
        for number, item in entries:
            req = item.get("requirement") or {}
            selected = item.get("selected") or {}
            lines.append("")
            lines.append(f"### {number}. {req.get('title') or CATEGORY_LABELS[category]}")
            where = []
            if req.get("day") is not None:
                where.append(f"第 {req['day']} 天")
            if req.get("date"):
                where.append(str(req["date"]))
            if req.get("city"):
                where.append(str(req["city"]))
            if where:
                lines.append(f"- 行程位置：{' · '.join(where)}")
            qty = max(1, int(req.get("quantity") or 1))
            lines.append(f"- 需求数量：{qty} {unit}")
            if category == "hotel" and (req.get("check_in") or req.get("check_out")):
                lines.append(f"- 入住 / 退房：{req.get('check_in') or '待定'} → {req.get('check_out') or '待定'}")
            if req.get("reason"):
                lines.append(f"- 需求说明：{req['reason']}")
            if req.get("source_item"):
                prefix = f"第 {req['source_day']} 天 · " if req.get("source_day") is not None else ""
                lines.append(f"- 需求来源：{prefix}{req['source_item']}")
            if not selected:
                lines.append("- 选中报价：未找到可订报价（全部售罄、库存不足或供应商无结果）")
                candidates = item.get("offers") or []
                if candidates:
                    preview = "；".join(
                        f"{offer.get('name')} {_format_money(offer.get('price'), offer.get('currency') or '')}（{_availability_text(offer)}）"
                        for offer in candidates[:3]
                    )
                    lines.append(f"- 候选报价：{preview}")
                continue
            supplier = selected.get("supplier") or ""
            marker = "mock 模拟" if selected.get("mock") else "供应商报价"
            lines.append(f"- 选中报价：**{selected.get('name') or ''}**（{supplier} · {marker}）")
            lines.append(f"- 地址：{selected.get('address') or '—'}")
            lines.append(f"- 图片：{selected.get('image_url') or '—'}")
            currency = selected.get("currency") or ""
            lines.append(
                f"- 价格：{_format_money(selected.get('price'), currency)} / {unit} × {qty} = "
                f"**{_format_money(item.get('subtotal'), currency)}**"
            )
            lines.append(f"- 库存 / 可订状态：{_availability_text(selected)}")
            lines.append(f"- 来源链接：{selected.get('source_url') or '—'}")
            lines.append(f"- 预订链接：{selected.get('deep_link') or '—'}")
            lines.append(f"- 查询时间：{selected.get('queried_at') or '—'}")
            lines.append(f"- 报价有效期至：{selected.get('expires_at') or '—'}")
            alternatives = [offer for offer in (item.get("offers") or []) if offer.get("id") != selected.get("id")]
            if alternatives:
                preview = "；".join(
                    f"{offer.get('name')} {_format_money(offer.get('price'), offer.get('currency') or '')}（{_availability_text(offer)}）"
                    for offer in alternatives[:3]
                )
                lines.append(f"- 备选报价：{preview}")
    failures = document.get("failures") or []
    if failures:
        lines.append("")
        lines.append("## 供应商降级与未匹配记录")
        lines.append("")
        for failure in failures:
            lines.append(
                f"- [{failure.get('stage') or '—'}] {failure.get('category') or '—'} / {failure.get('supplier') or '—'}："
                f"{failure.get('error') or ''} — {failure.get('message') or ''}"
            )
    lines.append("")
    lines.append("---")
    lines.append("本清单由 MOVO 路书行前履约模块生成；mock 报价在本地生成，未调用任何外部供应商、支付或预订接口。")
    return "\n".join(lines).rstrip() + "\n"


# -- build & generate ------------------------------------------------------------

def _clock_for(now: datetime | None) -> Any:
    if now is not None:
        fixed = _utc(now)
        return lambda: fixed
    return _utcnow


async def build_fulfillment_plan(
    source: Any,
    *,
    gateway: SupplierGateway | None = None,
    registry: SupplierRegistry | None = None,
    suppliers: Sequence[str] | None = None,
    now: datetime | None = None,
    title: str = "",
    fmt: str = "markdown",
    filename: str = "",
) -> dict[str, Any]:
    """Query suppliers for a TripPlan (or explicit requirements) and render the checklist.

    No persistence happens here; ``generate_fulfillment`` adds the AssetHub save.
    """
    clock = _clock_for(now)
    moment = clock()
    normalized_fmt = _normalize_format(fmt)
    asset_filename = _text(filename, 200) or f"fulfillment-checklist.{'json' if normalized_fmt == 'json' else 'md'}"
    trip: dict[str, Any] = {}
    if isinstance(source, FulfillmentRequirement):
        requirements = [source.model_copy(deep=True)]
    elif isinstance(source, (list, tuple)):
        requirements = _coerce_requirements(source)
    elif isinstance(source, dict) and "category" in source and "days" not in source and "requirements" not in source:
        requirements = _coerce_requirements([source])
    elif isinstance(source, dict) and not isinstance(source.get("days"), list) and isinstance(source.get("requirements"), list) and "plan" not in source:
        requirements = _coerce_requirements(source["requirements"])
    else:
        requirements = build_requirements(source)
        _raw_plan, trip = _unwrap_plan(source)
    base_title = _text(title, 120)
    if not base_title:
        trip_title = _text(trip.get("title"), 60)
        if not trip_title:
            destination = _text(trip.get("destination"), 40)
            trip_title = f"{destination} 行程" if destination else ""
        base_title = f"{trip_title} · {MOCK_TITLE}" if trip_title else MOCK_TITLE
    if not requirements:
        return {
            "success": False, "ok": False, "code": "no_requirements",
            "mock": True, "title": base_title, "format": normalized_fmt, "filename": asset_filename,
            "generatedAt": _iso(moment), "requirements": [], "offers": [], "items": [],
            "totals": compute_totals([]), "failures": [], "artifact": None,
            "note": "行程中没有可拆解的行前需求（需包含 stay/traffic/spot/show 条目或 navigation 路段）；未生成清单与资产。",
            "content": "",
        }
    if gateway is None:
        active_registry = registry if registry is not None else build_mock_registry(clock=clock)
        gateway = SupplierGateway(active_registry, suppliers=suppliers, clock=clock)
    items: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    selected_pairs: list[tuple[Offer, int]] = []
    selected_offers: list[dict[str, Any]] = []
    all_offers: list[Offer] = []
    for requirement in requirements:
        try:
            search = await gateway.search(requirement, suppliers=list(suppliers) if suppliers is not None else None)
        except Exception as exc:  # noqa: BLE001 - a gateway bug must not abort the checklist
            failures.append(_failure(requirement.id, requirement.category, "", "gateway", "gateway_error",
                                     f"{type(exc).__name__}: {exc}"))
            search = SupplierSearchResult(requirement_id=requirement.id)
        failures.extend(search.failures)
        offered = list(search.offers)
        all_offers.extend(offered)
        chosen = select_offer(offered, requirement.quantity)
        ordered = sorted(
            offered,
            key=lambda offer: (offer.currency, not offer.is_available(requirement.quantity), Decimal(str(offer.price)), offer.id),
        )
        item: dict[str, Any] = {
            "requirementId": requirement.id,
            "category": requirement.category,
            "requirement": requirement.to_dict(),
            "offers": [offer.to_dict() for offer in ordered],
            "selectedOfferId": chosen.id if chosen else "",
            "selected": chosen.to_dict() if chosen else None,
            "subtotal": chosen.total_price(requirement.quantity) if chosen else None,
            "currency": chosen.currency if chosen else "",
        }
        if chosen is None:
            failures.append(_failure(requirement.id, requirement.category, "", "matching", "no_available_offer",
                                     "no bookable offer (all sold out, out of stock or suppliers returned nothing)"))
        else:
            selected_pairs.append((chosen, requirement.quantity))
            selected_offers.append(chosen.to_dict())
        items.append(item)
    totals = compute_totals(selected_pairs)
    mock = all(offer.mock for offer in all_offers) if all_offers else True
    note = MOCK_NOTE if mock else LIVE_NOTE
    document: dict[str, Any] = {
        "title": base_title, "generatedAt": _iso(moment), "mock": mock, "note": note,
        "requirements": [requirement.to_dict() for requirement in requirements],
        "offers": selected_offers, "items": items, "totals": totals, "failures": failures,
    }
    if normalized_fmt == "json":
        content = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
    else:
        content = _render_markdown(document)
    return {
        "success": True, "ok": True, "mock": mock, "title": base_title, "format": normalized_fmt,
        "filename": asset_filename, "generatedAt": document["generatedAt"],
        "requirements": document["requirements"], "offers": selected_offers, "items": items,
        "totals": totals, "failures": failures, "note": note, "content": content,
    }


async def generate_fulfillment(
    plan: Any = None,
    context: Any = None,
    *,
    requirements: Sequence[Any] | None = None,
    hub: Any = None,
    gateway: SupplierGateway | None = None,
    registry: SupplierRegistry | None = None,
    suppliers: Sequence[str] | None = None,
    now: datetime | None = None,
    title: str = "",
    fmt: str = "markdown",
    filename: str = "",
    summary: str = "",
    plan_block_id: str = "",
    roadbook_asset_id: str = "",
    roadbook_version: int | None = None,
    save: bool = True,
) -> dict[str, Any]:
    """Build the checklist and persist it to AssetHub as a user-visible deliverable.

    ``context`` supplies tenant/user/conversation/message/tool_call scope. On an
    AssetHub failure the result keeps the computed checklist data and returns
    ``success=False`` with ``code=asset_save_failed`` and a failure record.
    """
    source: Any = requirements if requirements is not None else plan
    result = await build_fulfillment_plan(
        source, gateway=gateway, registry=registry, suppliers=suppliers, now=now,
        title=title, fmt=fmt, filename=filename,
    )
    if not result.get("success"):
        result.setdefault("artifact", None)
        return result
    if not save or context is None:
        result["artifact"] = None
        if save and context is None:
            result["note"] = f"{result.get('note') or ''} 未提供 CapabilityExecutionContext，清单未保存到 AssetHub。".strip()
        return result
    asset_title = _text(result.get("title"), 240) or MOCK_TITLE
    asset_filename = result.get("filename") or f"fulfillment-checklist.{'json' if result.get('format') == 'json' else 'md'}"
    totals = result.get("totals") or {}
    by_currency = totals.get("by_currency") or {}
    total_text = "、".join(_format_money(amount, currency) for currency, amount in by_currency.items()) or "暂无报价"
    fulfilled = len(result.get("offers") or [])
    base_summary = (
        f"行前需求 {len(result.get('requirements') or [])} 项，已匹配 {fulfilled} 项；预估合计 {total_text}；"
        f"{'mock 模拟报价，非实时价格' if result.get('mock') else '供应商报价，以下单时为准'}。"
    )
    asset_summary = _text(summary, 500) or base_summary
    producer: dict[str, Any] = {
        "type": "tool", "name": PRODUCER_NAME,
        "version": str(getattr(context, "profile_version", "") or ""),
        "mock": bool(result.get("mock")), "format": result.get("format"),
        "requirementCount": len(result.get("requirements") or []),
        "offerCount": fulfilled, "currencies": sorted(by_currency.keys()),
    }
    if plan_block_id:
        producer["planBlockId"] = plan_block_id
    if roadbook_asset_id:
        producer["roadbookAssetId"] = roadbook_asset_id
    if roadbook_version is not None:
        producer["roadbookVersion"] = int(roadbook_version)
    tenant = str(getattr(context, "tenant_id", "") or "")
    user = str(getattr(context, "user_id", "") or "")
    session = str(getattr(context, "conversation_id", "") or "")
    message_id = str(getattr(context, "message_id", "") or "")
    tool_call_id = str(getattr(context, "action_id", "") or "")
    try:
        active_hub = hub if hub is not None else asset_hub.get_hub()
        asset, version = await active_hub.create_asset(
            main_id=tenant, user_id=user, session_id=session,
            role="deliverable", kind=result.get("format") or "markdown", title=asset_title,
            content=result["content"], filename=asset_filename, author="agent",
            agent_key=PRODUCER_NAME, summary=asset_summary, producer=producer,
            message_id=message_id or None, tool_call_id=tool_call_id or None, visible=True,
            source_asset_id=roadbook_asset_id or "", source_version=roadbook_version,
            relation="derived_from" if roadbook_asset_id else "",
        )
    except Exception as exc:  # noqa: BLE001 - report the persistence gap without losing the checklist
        logger.warning("roadbook fulfillment asset save failed: %s", str(exc)[:240])
        failures = list(result.get("failures") or [])
        failures.append({
            "requirementId": "", "category": "fulfillment", "supplier": "asset_hub",
            "stage": "asset_hub", "error": "asset_save_failed",
            "message": f"{type(exc).__name__}: {exc}"[:300],
        })
        result.update({
            "success": False, "ok": False, "code": "asset_save_failed", "artifact": None,
            "artifactError": f"{type(exc).__name__}: {str(exc)[:300]}", "failures": failures,
            "note": f"{result.get('note') or ''} 但清单保存到 AssetHub 失败，资产未创建。".strip(),
        })
        return result
    artifact = {
        "assetId": str(asset.get("_id") or ""),
        "assetVersion": int(version.get("version") or 0),
        "objectPath": str(version.get("object_key") or ""),
        # Canonical deliverable fields read by the execution artifact projection
        # (event payload.artifacts) and by the unified 'this turn's outputs' list.
        "object_path": str(version.get("object_key") or ""),
        "content_type": str(version.get("mime") or asset.get("mime") or ""),
        "filename": str(version.get("filename") or asset.get("filename") or asset_filename),
        "title": str(asset.get("title") or asset_title),
        "kind": str(asset.get("kind") or result.get("format") or "markdown"),
        "mime": str(version.get("mime") or asset.get("mime") or ""),
        "size": int(version.get("size") or asset.get("size") or 0),
        "sha256": str(version.get("sha256") or asset.get("sha256") or ""),
        "role": str(asset.get("role") or "deliverable"),
        "summary": str(asset.get("latest_summary") or asset_summary),
        "messageId": message_id,
        "toolCallId": tool_call_id,
    }
    result["artifact"] = artifact
    # The checklist card is rendered by the tool itself, exactly once, so the
    # model never needs to (and must not) re-list the same checklist with
    # ui_block. Failure to write the card never loses the persisted asset.
    try:
        import hashlib

        from app.enterprise_capabilities.runtime.contracts import CapabilityExecutionContext
        from app.enterprise_capabilities.blocks.service import ui_block

        digest = hashlib.sha1(
            f"{artifact.get('assetId')}:{artifact.get('assetVersion')}".encode("utf-8")
        ).hexdigest()[:10]
        block_id = f"fulfill_checklist_{digest}"
        # Only the real runtime context carries a conversation scope; tests and
        # other integrations that pass a plain object skip the UI side effect.
        saved = (
            await ui_block({"block": _fulfillment_checklist_block(block_id, result)}, context)
            if isinstance(context, CapabilityExecutionContext) else None
        )
        if isinstance(saved, dict) and saved.get("success"):
            result["__movo_ui"] = {"v": 2, "type": "block", "blockId": block_id}
            result["checklistBlockId"] = block_id
    except Exception as exc:  # noqa: BLE001 - the asset is already saved
        logger.warning("roadbook fulfillment checklist block failed: %s", str(exc)[:240])
    result["next"] = (
        "行前清单卡片由本工具自动渲染，不要再用 ui_block 写 checklist/artifact/deliverables "
        "或任何卡复述同一份清单；用 1–2 句话说明要点并提示可打开清单即可。"
    )
    return result


def _fulfillment_checklist_block(block_id: str, result: dict[str, Any]) -> dict[str, Any]:
    """One standard checklist block summarising the generated fulfilment plan."""
    items = result.get("items") or []
    entries: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        requirement = item.get("requirement") if isinstance(item.get("requirement"), dict) else {}
        category = str(item.get("category") or "")
        title = _text(requirement.get("title"), 120) or CATEGORY_LABELS.get(category, "行前事项")
        selected = item.get("selected") if isinstance(item.get("selected"), dict) else {}
        if selected:
            currency = str(item.get("currency") or selected.get("currency") or "")
            price = _format_money(item.get("subtotal"), currency)
            marker = "mock 模拟报价" if selected.get("mock") else "供应商报价"
            detail = f"{selected.get('name') or ''} · {price}（{marker}）"
        else:
            detail = "暂未匹配到可订报价，请以官方渠道为准"
        entries.append({"label": title, "detail": detail, "checked": False})
    totals = result.get("totals") if isinstance(result.get("totals"), dict) else {}
    by_currency = totals.get("by_currency") if isinstance(totals.get("by_currency"), dict) else {}
    total_text = "、".join(_format_money(amount, currency) for currency, amount in by_currency.items()) or "暂无报价"
    requirements = result.get("requirements") or []
    subtitle = f"需求 {len(requirements)} 项 · 预估 {total_text} · 模拟报价，以下单时为准"
    title = _text(result.get("title"), 120) or MOCK_TITLE
    return {
        "id": block_id,
        "type": "checklist",
        "state": "done",
        "meta": {"title": "行前准备与待预订清单", "subtitle": subtitle},
        "payload": {"title": title, "subtitle": subtitle, "items": entries},
    }


async def roadbook_fulfillment(arguments: dict[str, Any], context: Any) -> dict[str, Any]:
    """Capability handler with the runtime ``(arguments, context)`` convention.

    The caller is responsible for resolving the user-CONFIRMED itinerary-plan
    (confirmation gate) and passing its ``plan`` payload here.
    """
    args = arguments if isinstance(arguments, dict) else {}
    plan = args.get("plan")
    requirements = args.get("requirements")
    if plan is None and requirements is None:
        return {"success": False, "ok": False, "code": "plan_required", "artifact": None,
                "message": "roadbook_fulfillment requires the confirmed TripPlan in arguments.plan."}
    if plan is not None and not isinstance(plan, dict):
        if hasattr(plan, "model_dump"):
            try:
                plan = plan.model_dump()
            except Exception:  # noqa: BLE001
                plan = None
        if not isinstance(plan, dict):
            return {"success": False, "ok": False, "code": "invalid_plan", "artifact": None,
                    "message": "arguments.plan must be a TripPlan object."}
    if requirements is not None and not isinstance(requirements, list):
        return {"success": False, "ok": False, "code": "invalid_requirements", "artifact": None,
                "message": "arguments.requirements must be an array of requirement objects."}
    suppliers = args.get("suppliers")
    if isinstance(suppliers, str):
        suppliers = [item.strip() for item in suppliers.split(",") if item.strip()]
    elif not isinstance(suppliers, (list, tuple)):
        suppliers = None
    version_raw = args.get("roadbookVersion") if args.get("roadbookVersion") is not None else args.get("roadbook_version")
    try:
        return await generate_fulfillment(
            plan, context=context, requirements=requirements if requirements is not None else None,
            suppliers=suppliers, title=str(args.get("title") or ""),
            fmt=str(args.get("format") or args.get("fmt") or "markdown"),
            filename=str(args.get("filename") or ""),
            plan_block_id=str(args.get("planBlockId") or args.get("plan_block_id") or ""),
            roadbook_asset_id=str(args.get("roadbookAssetId") or args.get("roadbook_asset_id") or ""),
            roadbook_version=_optional_int(version_raw),
        )
    except Exception as exc:  # noqa: BLE001 - capability handlers return structured errors
        logger.exception("roadbook_fulfillment failed: %s", str(exc)[:300])
        return {"success": False, "ok": False, "code": "fulfillment_failed", "artifact": None,
                "message": f"行前清单生成失败：{type(exc).__name__}: {str(exc)[:200]}"}


def roadbook_fulfillment_input_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "plan": {
                "type": "object",
                "description": "Confirmed TripPlan (same shape as itinerary-plan payload.plan: days[].items[] with kind stay/traffic/spot/show, navigation[]).",
            },
            "requirements": {
                "type": "array", "items": {"type": "object"},
                "description": "Optional explicit FulfillmentRequirement objects (hotel/train/ticket/transport) to price instead of deriving from plan.",
            },
            "title": {"type": "string", "maxLength": 120, "description": "Optional checklist title."},
            "format": {"type": "string", "enum": ["markdown", "json"], "description": "Checklist format (default markdown)."},
            "filename": {"type": "string", "maxLength": 200, "description": "Optional asset filename override."},
            "suppliers": {"type": "array", "items": {"type": "string"}, "description": "Preferred registered supplier adapter names; omitted uses all mock adapters."},
            "planBlockId": {"type": "string", "description": "Optional confirmed itinerary-plan block id, stored in producer metadata."},
            "roadbookAssetId": {"type": "string", "description": "Optional roadbook asset id to link this checklist to."},
            "roadbookVersion": {"type": "integer", "minimum": 1, "description": "Optional roadbook asset version."},
        },
        "required": ["plan"],
        "additionalProperties": False,
    }


__all__ = [
    "CATEGORIES", "CATEGORY_LABELS", "CATEGORY_UNITS", "DEFAULT_CURRENCY", "DEFAULT_OFFER_TTL_MINUTES",
    "MOCK_TITLE", "MOCK_NOTE", "LIVE_NOTE", "PRODUCER_NAME",
    "FulfillmentRequirement", "Offer", "SupplierAdapter", "BaseSupplierAdapter", "SupplierRegistry",
    "SupplierSearchResult", "SupplierGateway", "normalize_offers", "MockSupplierAdapter", "MockHotelAdapter",
    "MockTrainAdapter", "MockTicketAdapter", "MockTransportAdapter", "MOCK_ADAPTER_TYPES",
    "build_mock_registry", "select_offer", "compute_totals",
    "build_requirements", "build_fulfillment_plan", "generate_fulfillment",
    "roadbook_fulfillment", "roadbook_fulfillment_input_schema",
]
