"""Generic Offer/trade comparison. Pure deterministic normalization and ranking.

Input is an explicit list of offers (from MCP tools, supplier feeds, or manual input).
This capability does not request live quotes, reserve inventory, place orders or take
payments. Every recommendation requires a human confirmation and an external trade tool.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.enterprise_capabilities.runtime.contracts import CapabilityExecutionContext

logger = logging.getLogger(__name__)
SCHEMA_VERSION = "trade.v1"
MAX_OFFERS = 100
MAX_REQUIREMENTS = 20
_AVAILABILITY = {
    "available": "available", "in_stock": "available", "in-stock": "available", "有货": "available", "可订": "available",
    "on_request": "on_request", "on-request": "on_request", "request": "on_request", "询价": "on_request",
    "unavailable": "unavailable", "sold_out": "unavailable", "sold-out": "unavailable", "售罄": "unavailable",
    "unknown": "unknown",
}


def _text(value: Any, limit: int = 500) -> str:
    return " ".join(str(value or "").split())[:limit]


def _money(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(str(value).replace(",", "").strip()) if not isinstance(value, (int, float)) else float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number < 0 or number == float("inf"):
        return None
    return round(number, 2)


def _positive(value: Any, default: float = 1.0) -> float | None:
    if value is None:
        return default
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 and number != float("inf") else None


def _availability(value: Any) -> str:
    return _AVAILABILITY.get(_text(value, 30).lower(), "unknown")


def _date_expired(value: Any) -> bool:
    raw = _text(value, 40)
    if not raw:
        return False
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return False
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed <= datetime.now(timezone.utc)


def _normalize_offer(raw: Any, index: int, warnings: list[str]) -> tuple[dict[str, Any] | None, str]:
    if not isinstance(raw, dict):
        warnings.append(f"offers[{index}] 不是对象，已忽略。")
        return None, "invalid_offer"
    identifier = _text(raw.get("id"), 80) or f"offer_{index + 1}"
    amount = _money(raw.get("amount") if raw.get("amount") is not None else raw.get("unitPrice"))
    quantity = _positive(raw.get("quantity", 1))
    if amount is None:
        warnings.append(f"报价 {identifier} 缺少有效的 amount，已忽略。")
        return None, "invalid_amount"
    if quantity is None:
        warnings.append(f"报价 {identifier} 的 quantity 非法，已按 1 处理。")
        quantity = 1.0
    currency = (_text(raw.get("currency"), 8) or "CNY").upper()
    availability = _availability(raw.get("availability"))
    expired = _date_expired(raw.get("validUntil"))
    if expired:
        availability = "unavailable"
        warnings.append(f"报价 {identifier} 已过期（validUntil={_text(raw.get('validUntil'), 40)}），已排除。")
    elif availability == "unavailable":
        warnings.append(f"报价 {identifier} 当前不可订，已排除。")
    elif availability == "unknown":
        warnings.append(f"报价 {identifier} 的可得性未知，推荐前需要人工确认。")
    total = round(amount * quantity, 2)
    return {
        "id": identifier,
        "supplier": _text(raw.get("supplier"), 160) or "未知供应商",
        "title": _text(raw.get("title"), 200) or identifier,
        "category": _text(raw.get("category") or raw.get("kind"), 80).lower(),
        "unitAmount": amount,
        "quantity": int(quantity) if float(quantity).is_integer() else quantity,
        "total": total,
        "currency": currency,
        "availability": availability,
        "eligible": availability == "available",
        "expired": expired,
        "validUntil": _text(raw.get("validUntil"), 40) or None,
        "sourceUrl": _text(raw.get("sourceUrl"), 1000) or None,
        "attributes": raw.get("attributes") if isinstance(raw.get("attributes"), dict) else {},
        "rawIndex": index,
    }, ""


def _normalize_requirements(raw: Any, warnings: list[str]) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    requirements: list[dict[str, Any]] = []
    for index, item in enumerate(raw[:MAX_REQUIREMENTS]):
        if not isinstance(item, dict):
            warnings.append(f"requirements[{index}] 不是对象，已忽略。")
            continue
        label = _text(item.get("label") or item.get("title") or item.get("id"), 160) or f"需求 {index + 1}"
        requirement: dict[str, Any] = {
            "id": _text(item.get("id"), 80) or f"req_{index + 1}",
            "label": label,
            "category": _text(item.get("category") or item.get("kind"), 80).lower(),
            "quantity": _positive(item.get("quantity"), 1.0),
            "currency": _text(item.get("currency"), 8).upper() or None,
            "maxTotal": _money(item.get("maxTotal")) if item.get("maxTotal") is not None else None,
            "maxUnitAmount": _money(item.get("maxUnitAmount")) if item.get("maxUnitAmount") is not None else None,
        }
        requirements.append(requirement)
    if len(raw) > MAX_REQUIREMENTS:
        warnings.append(f"需求超过 {MAX_REQUIREMENTS} 个，只处理前 {MAX_REQUIREMENTS} 个。")
    return requirements


def _choose(offers: list[dict[str, Any]], requirement: dict[str, Any] | None, warnings: list[str]) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    eligible = [offer for offer in offers if offer["eligible"]]
    candidates: list[dict[str, Any]] = []
    pending: list[str] = []
    if requirement is None:
        groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for offer in eligible:
            groups.setdefault((offer["category"] or "未分类", offer["currency"]), []).append(offer)
        for (category, currency), group in groups.items():
            candidates.extend(sorted(group, key=lambda offer: (offer["total"], offer["supplier"], offer["id"]))[:3])
        return candidates, pending, [f"按类别/币种分组推荐：{category}/{currency}" for category, currency in groups]
    for offer in eligible:
        if requirement["category"] and offer["category"] != requirement["category"]:
            continue
        if requirement["currency"] and offer["currency"] != requirement["currency"]:
            continue
        if requirement["maxTotal"] is not None and offer["total"] > requirement["maxTotal"]:
            continue
        if requirement["maxUnitAmount"] is not None and offer["unitAmount"] > requirement["maxUnitAmount"]:
            continue
        candidates.append(offer)
    if not candidates:
        pending.append(requirement["id"])
        warnings.append(f"需求「{requirement['label']}」没有满足条件且当前可订的报价。")
        return [], pending, []
    candidates.sort(key=lambda offer: (offer["total"], offer["supplier"], offer["id"]))
    return candidates[:3], pending, []


def trade_compare_offers_input_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "offers": {
                "type": "array", "minItems": 1, "maxItems": 100,
                "description": "待比较报价；每项 {id?,supplier,title,category?,amount,currency?,quantity?,availability?,validUntil?,sourceUrl?,attributes?}。amount 是单价。",
                "items": {"type": "object"},
            },
            "requirements": {
                "type": "array", "maxItems": 20,
                "description": "可选采购/预订需求；每项 {id?,label,category?,quantity?,currency?,maxTotal?,maxUnitAmount?}。不传则按类别/币种分组推荐。",
                "items": {"type": "object"},
            },
            "preference": {"type": "string", "description": "排序偏好；当前仅支持 lowest_total（默认）。"},
        },
        "required": ["offers"],
        "additionalProperties": False,
    }


async def trade_compare_offers(
    arguments: dict[str, Any],
    context: "CapabilityExecutionContext",
) -> dict[str, Any]:
    del context  # deterministic capability; no model or network call
    warnings: list[str] = []
    raw_offers = arguments.get("offers")
    if not isinstance(raw_offers, list) or not raw_offers:
        return {"success": False, "ok": False, "code": "offers_required", "message": "需要至少一个报价（offers）。"}
    if len(raw_offers) > MAX_OFFERS:
        return {"success": False, "ok": False, "code": "too_many_offers", "message": f"一次最多比较 {MAX_OFFERS} 个报价。"}
    preference = _text(arguments.get("preference"), 40).lower() or "lowest_total"
    if preference != "lowest_total":
        warnings.append(f"不支持的排序偏好 {preference}，已按 lowest_total 处理。")
    offers: list[dict[str, Any]] = []
    for index, raw in enumerate(raw_offers):
        normalized, _ = _normalize_offer(raw, index, warnings)
        if normalized:
            offers.append(normalized)
    if not offers:
        return {"success": False, "ok": False, "code": "no_valid_offers", "message": "没有可比较的有效报价。", "warnings": warnings}

    requirements = _normalize_requirements(arguments.get("requirements"), warnings)
    choices: list[dict[str, Any]] = []
    pending_ids: list[str] = []
    if requirements:
        for requirement in requirements:
            candidates, pending, _ = _choose(offers, requirement, warnings)
            pending_ids.extend(pending)
            if candidates:
                best = candidates[0]
                choices.append({
                    "requirementId": requirement["id"], "requirementLabel": requirement["label"],
                    "offerId": best["id"], "supplier": best["supplier"], "title": best["title"],
                    "total": best["total"], "currency": best["currency"], "rankedOfferIds": [item["id"] for item in candidates],
                    "reason": "满足条件且当前可订的报价中总价最低。",
                })
    else:
        candidates, _, _ = _choose(offers, None, warnings)
        grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for offer in candidates:
            grouped.setdefault((offer["category"] or "未分类", offer["currency"]), []).append(offer)
        for (category, currency), group in grouped.items():
            best = group[0]
            choices.append({
                "requirementId": None, "requirementLabel": category, "offerId": best["id"],
                "supplier": best["supplier"], "title": best["title"], "total": best["total"],
                "currency": currency, "rankedOfferIds": [item["id"] for item in group],
                "reason": "同类别、同币种、当前可订报价中总价最低。",
            })

    return {
        "success": True,
        "ok": True,
        "schemaVersion": SCHEMA_VERSION,
        "offers": offers,
        "choices": choices,
        "pendingRequirementIds": pending_ids,
        "pendingActions": [
            {
                "action": "confirm_and_execute_externally", "offerId": choice["offerId"],
                "reason": "本工具只比较报价，不询价、不预留库存、不下单、不支付。请人工确认后通过对应的供应商/MCP/交易工具执行。",
            }
            for choice in choices
        ] + [
            {"action": "collect_more_offers", "requirementId": identifier, "reason": "没有满足条件的可订报价，需要补充报价或放宽约束。"}
            for identifier in pending_ids
        ],
        "warnings": warnings,
        "summary": f"共 {len(offers)} 个报价，{sum(1 for offer in offers if offer['eligible'])} 个当前可订，生成 {len(choices)} 条推荐，{len(pending_ids)} 项待补报价。",
        "liveQueried": False,
        "orderPlaced": False,
        "note": "仅基于调用方提供的报价做确定性比较；不代表实时库存或成交价。",
    }
