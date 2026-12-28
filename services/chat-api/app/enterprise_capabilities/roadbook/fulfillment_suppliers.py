"""Contracts and pluggable supplier adapters for roadbook pre-trip fulfillment.

This module owns the unified ``FulfillmentRequirement`` / ``Offer`` contracts, the
supplier protocol + registry + gateway, and the offline mock adapters used in this
round. Everything is deterministic, offline and JSON-serialisable. Real MCP suppliers
only need to implement ``SupplierAdapter.search(requirement)`` and register in a
``SupplierRegistry``; ``SupplierGateway`` isolates failures and falls back to other
adapters so a broken supplier never aborts the checklist.
"""
from __future__ import annotations

import hashlib
import inspect
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Callable, Iterable, Literal, Protocol, Sequence, runtime_checkable

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator

logger = logging.getLogger(__name__)

CATEGORIES: tuple[str, ...] = ("hotel", "train", "ticket", "transport")
CATEGORY_LABELS = {"hotel": "酒店", "train": "火车票", "ticket": "门票 / 体验", "transport": "交通"}
CATEGORY_UNITS = {"hotel": "晚", "train": "张", "ticket": "张", "transport": "趟"}
DEFAULT_CURRENCY = "CNY"
CURRENCY_SYMBOLS = {"CNY": "¥", "USD": "$", "EUR": "€", "JPY": "JP¥", "GBP": "£", "HKD": "HK$"}
DEFAULT_OFFER_TTL_MINUTES = 30
AVAILABILITY_IN_STOCK = "in_stock"
AVAILABILITY_LIMITED = "limited"
AVAILABILITY_SOLD_OUT = "sold_out"
AVAILABILITY_UNKNOWN = "unknown"
AVAILABILITY_LABELS = {
    AVAILABILITY_IN_STOCK: "可订",
    AVAILABILITY_LIMITED: "库存紧张",
    AVAILABILITY_SOLD_OUT: "已售罄",
    AVAILABILITY_UNKNOWN: "库存未知",
}
MOCK_TITLE = "行前费用与待预定清单（Mock 模拟报价）"
MOCK_NOTE = (
    "本清单中的报价、库存、地址、图片与链接均由离线 mock 供应商适配器生成，是模拟数据而非实时价格，"
    "仅用于行前预算参考，不构成预订或库存承诺；请以官方渠道实际查询与下单为准。"
)
LIVE_NOTE = "报价由已注册供应商适配器返回，价格与库存可能变动，请以下单时官方渠道为准。"
MOCK_DOMAIN = "mock.movo.example"
PRODUCER_NAME = "roadbook_fulfillment"


# -- small shared helpers ---------------------------------------------------------

def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _utc(value: datetime | None = None) -> datetime:
    moment = value or _utcnow()
    if moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _iso(value: datetime | None) -> str:
    if value is None:
        return ""
    return _utc(value).isoformat().replace("+00:00", "Z")


def _text(value: Any, limit: int = 400) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        value = "、".join(_text(item, limit) for item in value if _text(item, limit))
    return " ".join(str(value).split()).strip()[:limit]


def _int(value: Any, default: int = 0) -> int:
    try:
        return int(float(str(value).strip().split()[0]))
    except (TypeError, ValueError, IndexError):
        return default


def _digest(*parts: Any, length: int = 10) -> str:
    raw = "|".join(str(part) for part in parts)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:length]


def _round_money(value: Decimal | float) -> float:
    return float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _unique_text(values: Iterable[Any] | None) -> list[str]:
    out: list[str] = []
    for value in values or []:
        text = _text(value, 80)
        if text and text not in out:
            out.append(text)
    return out


def _optional_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


# -- unified contracts -----------------------------------------------------------

def _requirement_key(req: "FulfillmentRequirement") -> str:
    """Stable content key used for deterministic requirement ids and de-duplication."""
    category = req.category
    if category == "hotel":
        return "|".join([category, req.city, req.check_in or req.date or (f"d{req.day}" if req.day is not None else "")])
    if category == "ticket":
        return "|".join([category, req.date or (f"d{req.day}" if req.day is not None else ""), req.city, req.title])
    if req.from_ or req.to:
        return "|".join([category, req.from_, req.to])
    return "|".join([category, req.title, req.city])


class FulfillmentRequirement(BaseModel):
    """One pre-trip booking need (hotel / train / ticket / transport).

    Accepts plain dicts or keyword args, exposes the JSON-friendly ``to_dict()`` and
    uses ``from`` as the external alias for ``from_``. Quantity semantics: hotel =
    nights (an alias of ``nights``), train/ticket = number of travellers, transport =
    number of vehicles/trips.
    """

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    id: str = ""
    category: Literal["hotel", "train", "ticket", "transport"]
    title: str = ""
    day: int | None = None
    date: str = ""
    city: str = ""
    from_: str = Field(default="", alias="from")
    to: str = ""
    query: str = ""
    quantity: int = Field(default=1, ge=1)
    reason: str = ""
    source_day: int | None = None
    source_item: str = ""
    nights: int = Field(default=0, ge=0)
    check_in: str = ""
    check_out: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("date", "check_in", "check_out", mode="before")
    @classmethod
    def _date_text(cls, value: Any) -> str:
        if value is None:
            return ""
        if isinstance(value, datetime):
            return value.date().isoformat()
        if hasattr(value, "isoformat") and not isinstance(value, str):
            return str(value.isoformat())[:40]
        return _text(value, 40)

    @field_validator("from_", "to", mode="before")
    @classmethod
    def _place_text(cls, value: Any) -> str:
        return _text(value, 80)

    @field_validator("metadata", mode="before")
    @classmethod
    def _metadata_dict(cls, value: Any) -> dict[str, Any]:
        return dict(value) if isinstance(value, dict) else {}

    def model_post_init(self, __context: Any) -> None:
        if self.source_day is None and self.day is not None:
            self.source_day = self.day
        if self.day is None and self.source_day is not None:
            self.day = self.source_day
        if self.category == "hotel":
            if self.nights <= 0:
                self.nights = max(1, int(self.quantity or 1))
            self.quantity = max(1, int(self.nights or 1))
        if not self.title:
            if self.category == "hotel":
                self.title = f"{self.city or '目的地'} {self.nights} 晚住宿"
            elif self.category == "train":
                self.title = f"{self.from_ or '出发地'} → {self.to or '目的地'} 火车票"
            elif self.category == "transport":
                route = f"{self.from_} → {self.to}".strip(" →")
                self.title = f"{route or self.city or '当地'} 交通"
            else:
                self.title = f"{self.city + ' ' if self.city else ''}门票"
        if not self.query:
            if self.category == "hotel":
                self.query = f"{self.city or '目的地'} 酒店 {self.check_in or '待定'} 入住 {self.nights} 晚"
            elif self.category == "train":
                self.query = f"{self.from_ or self.city} 到 {self.to or self.city} 火车票".strip()
            elif self.category == "ticket":
                self.query = f"{self.city} {self.title} 门票".strip()
            else:
                self.query = self.title
        if not self.id:
            self.id = f"req_{self.category}_{_digest(_requirement_key(self))}"

    @property
    def from_city(self) -> str:
        return self.from_

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(by_alias=True, mode="json")

    def get(self, key: str, default: Any = None) -> Any:
        return self.to_dict().get(key, default)

    def __getitem__(self, key: str) -> Any:
        return self.to_dict()[key]


class Offer(BaseModel):
    """Unified supplier offer (price, stock, links, timestamps, mock flag, metadata).

    ``image`` is accepted as an input alias for ``image_url``; ``queried_at`` and
    ``expires_at`` are timezone-aware UTC datetimes serialised as ISO-8601 strings.
    """

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    id: str = ""
    category: str = ""
    supplier: str = ""
    name: str = ""
    address: str = ""
    image_url: str = Field(default="", validation_alias=AliasChoices("image_url", "image"))
    price: float = Field(default=0.0, ge=0)
    currency: str = DEFAULT_CURRENCY
    availability: str = AVAILABILITY_UNKNOWN
    stock: int | None = None
    source_url: str = ""
    deep_link: str = ""
    queried_at: datetime = Field(default_factory=_utcnow)
    expires_at: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    mock: bool = False

    @field_validator("category", mode="before")
    @classmethod
    def _category(cls, value: Any) -> str:
        return _text(value, 20).lower()

    @field_validator("currency", mode="before")
    @classmethod
    def _currency(cls, value: Any) -> str:
        return _text(value, 12).upper() or DEFAULT_CURRENCY

    @field_validator("availability", mode="before")
    @classmethod
    def _availability(cls, value: Any) -> str:
        if isinstance(value, bool):
            return AVAILABILITY_IN_STOCK if value else AVAILABILITY_SOLD_OUT
        if value is None:
            return AVAILABILITY_UNKNOWN
        raw = _text(value, 40).lower().replace("-", "_").replace(" ", "_")
        aliases = {
            "available": AVAILABILITY_IN_STOCK, "in_stock": AVAILABILITY_IN_STOCK, "yes": AVAILABILITY_IN_STOCK,
            "limited": AVAILABILITY_LIMITED, "low_stock": AVAILABILITY_LIMITED, "few_left": AVAILABILITY_LIMITED,
            "sold_out": AVAILABILITY_SOLD_OUT, "unavailable": AVAILABILITY_SOLD_OUT, "none": AVAILABILITY_SOLD_OUT,
            "out_of_stock": AVAILABILITY_SOLD_OUT, "unknown": AVAILABILITY_UNKNOWN, "": AVAILABILITY_UNKNOWN,
        }
        return aliases.get(raw, raw or AVAILABILITY_UNKNOWN)

    @field_validator("stock", mode="before")
    @classmethod
    def _stock(cls, value: Any) -> int | None:
        if value is None or value == "":
            return None
        try:
            return max(0, int(float(value)))
        except (TypeError, ValueError):
            return None

    @field_validator("queried_at", mode="before")
    @classmethod
    def _parse_queried_at(cls, value: Any) -> datetime:
        moment = _offer_moment(value)
        return moment if moment is not None else _utcnow()

    @field_validator("expires_at", mode="before")
    @classmethod
    def _parse_expires_at(cls, value: Any) -> datetime | None:
        return _offer_moment(value) if value not in (None, "") else None

    @field_validator("metadata", mode="before")
    @classmethod
    def _metadata_dict(cls, value: Any) -> dict[str, Any]:
        return dict(value) if isinstance(value, dict) else {}

    def model_post_init(self, __context: Any) -> None:
        if self.expires_at is None:
            self.expires_at = self.queried_at + timedelta(minutes=DEFAULT_OFFER_TTL_MINUTES)

    def is_available(self, quantity: int = 1) -> bool:
        if self.availability == AVAILABILITY_SOLD_OUT:
            return False
        required = max(1, int(quantity or 1))
        return self.stock is None or self.stock >= required

    def total_price(self, quantity: int = 1) -> float:
        return _round_money(Decimal(str(self.price)) * Decimal(max(1, int(quantity or 1))))

    @property
    def image(self) -> str:
        return self.image_url

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(by_alias=True, mode="json")

    def get(self, key: str, default: Any = None) -> Any:
        return self.to_dict().get(key, default)

    def __getitem__(self, key: str) -> Any:
        return self.to_dict()[key]


def _offer_moment(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return _utc(value)
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(float(value), tz=timezone.utc)
    raw = _text(value, 60)
    if not raw:
        return None
    try:
        return _utc(datetime.fromisoformat(raw.replace("Z", "+00:00")))
    except ValueError:
        return None


# -- supplier protocol, registry and gateway -------------------------------------

@runtime_checkable
class SupplierAdapter(Protocol):
    """Minimal interface a supplier adapter (mock or future MCP bridge) implements."""

    name: str

    def supports(self, category: str) -> bool: ...

    async def search(self, requirement: FulfillmentRequirement) -> list[Offer]: ...


class BaseSupplierAdapter:
    """Convenience base class: set ``name``/``categories`` and implement ``search``."""

    name = "base_supplier"
    categories: tuple[str, ...] = CATEGORIES

    def supports(self, category: str) -> bool:
        return category in self.categories

    async def search(self, requirement: FulfillmentRequirement) -> list[Offer]:
        raise NotImplementedError


def _adapter_supports(adapter: Any, category: str) -> bool:
    supports = getattr(adapter, "supports", None)
    if callable(supports):
        try:
            return bool(supports(category))
        except Exception:  # noqa: BLE001 - fall through to declared categories
            pass
    declared = getattr(adapter, "category", None) or getattr(adapter, "categories", None)
    if isinstance(declared, str):
        return declared == category
    if isinstance(declared, (list, tuple, set, frozenset)):
        return category in declared
    return True


class SupplierRegistry:
    """Ordered name -> adapter registry; the seam for plugging real MCP suppliers."""

    def __init__(self) -> None:
        self._adapters: dict[str, SupplierAdapter] = {}

    def register(self, adapter: SupplierAdapter, *, replace: bool = False) -> SupplierAdapter:
        name = _text(getattr(adapter, "name", ""), 80)
        if not name:
            raise ValueError("supplier adapter needs a non-empty name")
        if name in self._adapters and not replace:
            raise ValueError(f"supplier already registered: {name}")
        self._adapters[name] = adapter
        return adapter

    def unregister(self, name: str) -> bool:
        return self._adapters.pop(_text(name, 80), None) is not None

    def get(self, name: str) -> SupplierAdapter | None:
        return self._adapters.get(_text(name, 80))

    def for_category(self, category: str) -> list[SupplierAdapter]:
        wanted = _text(category, 20).lower()
        return [adapter for adapter in self._adapters.values() if _adapter_supports(adapter, wanted)]

    def names(self) -> list[str]:
        return list(self._adapters.keys())

    def __contains__(self, name: object) -> bool:
        return _text(name, 80) in self._adapters

    def __len__(self) -> int:
        return len(self._adapters)


@dataclass
class SupplierSearchResult:
    """Outcome of one requirement search: unified offers plus isolated failures."""

    requirement_id: str
    offers: list[Offer] = field(default_factory=list)
    failures: list[dict[str, Any]] = field(default_factory=list)
    suppliers_tried: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.offers)


def _failure(requirement_id: str, category: str, supplier: str, stage: str, error: str, message: str) -> dict[str, Any]:
    return {
        "requirementId": requirement_id,
        "category": category,
        "supplier": supplier,
        "stage": stage,
        "error": error,
        "message": _text(message, 300),
    }


def normalize_offers(
    raw: Any,
    requirement: FulfillmentRequirement,
    *,
    supplier: str = "",
    now: datetime | None = None,
) -> tuple[list[Offer], list[dict[str, Any]]]:
    """Normalise adapter output (Offer/dict/list/wrapper) into validated Offer models.

    Missing ids/timestamps/currency are filled deterministically; invalid entries are
    skipped and reported as ``invalid_offer`` failures so one bad row is not fatal.
    """
    if raw is None:
        return [], []
    if isinstance(raw, dict) and isinstance(raw.get("offers"), list) and "name" not in raw:
        raw = raw["offers"]
    if isinstance(raw, (dict, BaseModel)):
        items: list[Any] = [raw]
    elif isinstance(raw, (list, tuple)):
        items = list(raw)
    else:
        items = [raw]
    now_value = _utc(now) if now else _utcnow()
    offers: list[Offer] = []
    failures: list[dict[str, Any]] = []
    for index, item in enumerate(items):
        try:
            if isinstance(item, BaseModel):
                data = item.model_dump()
            elif isinstance(item, dict):
                data = dict(item)
            else:
                raise TypeError(f"unsupported offer payload: {type(item).__name__}")
            name = _text(data.get("name"), 160)
            if not name:
                raise ValueError("offer name is required")
            if data.get("price") is None or _text(data.get("price"), 30) == "":
                raise ValueError("offer price is required")
            supplier_name = _text(data.get("supplier") or supplier, 80) or "unknown"
            metadata = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
            data["name"] = name
            data["supplier"] = supplier_name
            data["category"] = requirement.category
            data["currency"] = _text(data.get("currency"), 12).upper() or DEFAULT_CURRENCY
            data["id"] = _text(data.get("id"), 120) or f"offer_{requirement.category}_{_digest(supplier_name, requirement.id, name, index, length=12)}"
            if "mock" not in data:
                data["mock"] = bool(metadata.get("mock")) or supplier_name.lower().startswith("mock")
            queried = _offer_moment(data.get("queried_at")) or now_value
            data["queried_at"] = queried
            data["expires_at"] = _offer_moment(data.get("expires_at")) or (queried + timedelta(minutes=DEFAULT_OFFER_TTL_MINUTES))
            offers.append(Offer.model_validate(data))
        except Exception as exc:  # noqa: BLE001 - one invalid offer must not break the search
            failures.append(_failure(requirement.id, requirement.category, supplier or "unknown", "normalize", "invalid_offer",
                                     f"offer[{index}]: {type(exc).__name__}: {exc}"))
    return offers, failures


class SupplierGateway:
    """Query registered suppliers for a requirement with failure isolation and fallback."""

    def __init__(
        self,
        registry: SupplierRegistry | None = None,
        *,
        suppliers: Sequence[str] | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.registry = registry if registry is not None else build_mock_registry()
        self.suppliers = _unique_text(suppliers)
        self._clock = clock or _utcnow

    async def search(
        self,
        requirement: Any,
        *,
        supplier: str | None = None,
        suppliers: Sequence[str] | None = None,
        fallback: bool = True,
    ) -> SupplierSearchResult:
        """Search preferred suppliers; when they fail or return nothing, fall back to all.

        Unknown names, unsupported categories, raised exceptions and invalid offer
        payloads are recorded in ``failures`` and never propagated to the caller.
        """
        req = requirement if isinstance(requirement, FulfillmentRequirement) else FulfillmentRequirement.model_validate(requirement)
        result = SupplierSearchResult(requirement_id=req.id)
        preferred_raw = [supplier] if supplier else (list(suppliers) if suppliers is not None else list(self.suppliers))
        preferred = _unique_text(preferred_raw)
        candidates: list[tuple[str, SupplierAdapter]] = []
        for name in preferred:
            adapter = self.registry.get(name)
            if adapter is None:
                result.failures.append(_failure(req.id, req.category, name, "registry", "supplier_not_registered",
                                                f"supplier {name!r} is not registered; falling back to other adapters"))
                continue
            if not _adapter_supports(adapter, req.category):
                result.failures.append(_failure(req.id, req.category, name, "registry", "supplier_not_supported",
                                                f"supplier {name!r} does not serve category {req.category!r}"))
                continue
            candidates.append((name, adapter))
        tried: set[str] = set()

        async def attempt(name: str, adapter: SupplierAdapter) -> list[Offer]:
            if name in tried:
                return []
            tried.add(name)
            result.suppliers_tried.append(name)
            try:
                raw = adapter.search(req)
                if inspect.isawaitable(raw):
                    raw = await raw
                offers, failures = normalize_offers(raw, req, supplier=name, now=self._clock())
                result.failures.extend(failures)
                return offers
            except Exception as exc:  # noqa: BLE001 - isolate broken suppliers
                result.failures.append(_failure(req.id, req.category, name, "search", "adapter_error",
                                                f"{type(exc).__name__}: {exc}"))
                logger.warning("supplier %s failed for %s: %s", name, req.id, str(exc)[:200])
                return []

        collected: list[Offer] = []
        for name, adapter in candidates:
            collected.extend(await attempt(name, adapter))
        if not collected and fallback:
            for adapter in self.registry.for_category(req.category):
                name = _text(getattr(adapter, "name", ""), 80) or "unnamed_supplier"
                if name in tried:
                    continue
                collected.extend(await attempt(name, adapter))
        deduped: dict[str, Offer] = {}
        for offer in collected:
            deduped.setdefault(offer.id, offer)
        result.offers = list(deduped.values())
        return result


# -- offline mock adapters -------------------------------------------------------

def _mock_offer(
    adapter: "MockSupplierAdapter",
    requirement: FulfillmentRequirement,
    now: datetime,
    *,
    key: str,
    name: str,
    address: str,
    price: float,
    stock: int | None,
    availability: str,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    offer_id = f"mock_{requirement.category}_{_digest(requirement.id, key)}"
    image_id = _digest(requirement.category, key, requirement.id, length=12)
    merged = {"mock": True, "adapter": adapter.name, "notice": "离线 mock 数据，非实时报价"}
    merged.update(metadata or {})
    return {
        "id": offer_id,
        "category": requirement.category,
        "supplier": adapter.name,
        "name": name,
        "address": address,
        "image_url": f"https://{MOCK_DOMAIN}/images/{requirement.category}/{image_id}.jpg",
        "price": round(float(price), 2),
        "currency": adapter.currency,
        "availability": availability,
        "stock": stock,
        "source_url": f"https://{MOCK_DOMAIN}/{adapter.name}/offers/{offer_id}",
        "deep_link": f"https://{MOCK_DOMAIN}/{adapter.name}/book/{offer_id}?mock=1",
        "queried_at": now,
        "expires_at": now + timedelta(minutes=DEFAULT_OFFER_TTL_MINUTES),
        "metadata": merged,
        "mock": True,
    }


class MockSupplierAdapter(BaseSupplierAdapter):
    """Deterministic offline supplier. Subclasses build category-specific mock offers."""

    category = "hotel"

    def __init__(
        self,
        *,
        name: str | None = None,
        currency: str = DEFAULT_CURRENCY,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.name = name or f"mock_{self.category}"
        self.categories = (self.category,)
        self.currency = _text(currency, 12).upper() or DEFAULT_CURRENCY
        self._clock = clock or _utcnow

    def supports(self, category: str) -> bool:
        return _text(category, 20).lower() == self.category

    async def search(self, requirement: FulfillmentRequirement) -> list[Offer]:
        req = requirement if isinstance(requirement, FulfillmentRequirement) else FulfillmentRequirement.model_validate(requirement)
        if req.category != self.category:
            return []
        now = _utc(self._clock())
        return [Offer.model_validate(raw) for raw in self._build_offers(req, now)]

    def _build_offers(self, requirement: FulfillmentRequirement, now: datetime) -> list[dict[str, Any]]:
        raise NotImplementedError


class MockHotelAdapter(MockSupplierAdapter):
    category = "hotel"
    _NEIGHBORHOODS = ("古城旁", "市中心", "景区旁", "地铁站旁", "湖畔")
    _BRANDS = ("轻居酒店", "设计师民宿", "精选酒店")

    def _build_offers(self, requirement: FulfillmentRequirement, now: datetime) -> list[dict[str, Any]]:
        seed = int(_digest(requirement.id, "hotel-price", length=8), 16)
        city = requirement.city or "目的地"
        neighborhood = self._NEIGHBORHOODS[seed % len(self._NEIGHBORHOODS)]
        brand = self._BRANDS[(seed // 7) % len(self._BRANDS)]
        base = 288 + (seed % 240)
        if city in {"北京", "上海", "广州", "深圳", "杭州", "香港", "澳门", "三亚"}:
            base = int(base * 1.3)
        address = f"{city} · {neighborhood}模拟路{10 + seed % 80}号（模拟地址）"
        common = {"city": city, "room_nights": requirement.nights}
        return [
            _mock_offer(self, requirement, now, key="standard", name=f"{city}·{neighborhood}{brand} · 标准双床房",
                        address=address, price=base + 60, stock=16 + seed % 9, availability=AVAILABILITY_IN_STOCK,
                        metadata={**common, "room_type": "标准双床房", "bed": "双床"}),
            _mock_offer(self, requirement, now, key="limited", name=f"{city}·{neighborhood}{brand} · 特惠大床房",
                        address=address, price=base, stock=2 + seed % 3, availability=AVAILABILITY_LIMITED,
                        metadata={**common, "room_type": "特惠大床房", "bed": "大床"}),
            _mock_offer(self, requirement, now, key="sold-out", name=f"{city}·{neighborhood}{brand} · 限量特价房",
                        address=address, price=max(0, base - 30), stock=0, availability=AVAILABILITY_SOLD_OUT,
                        metadata={**common, "room_type": "限量特价房", "bed": "大床"}),
        ]


class MockTrainAdapter(MockSupplierAdapter):
    category = "train"

    def _build_offers(self, requirement: FulfillmentRequirement, now: datetime) -> list[dict[str, Any]]:
        seed = int(_digest(requirement.id, "train-price", length=8), 16)
        start = requirement.from_ or f"{requirement.city or '出发地'}站"
        end = requirement.to or f"{requirement.city or '目的地'}站"
        base = 88 + (seed % 260)
        train_no = f"G{500 + seed % 400}"
        second_no = f"D{100 + (seed // 3) % 800}"
        address = f"{start} → {end}（模拟车站）"
        return [
            _mock_offer(self, requirement, now, key=f"{train_no}-second", name=f"{train_no} 次 {start} → {end} 二等座",
                        address=address, price=base, stock=48, availability=AVAILABILITY_IN_STOCK,
                        metadata={"train_no": train_no, "seat_class": "二等座", "from": start, "to": end}),
            _mock_offer(self, requirement, now, key=f"{second_no}-second", name=f"{second_no} 次 {start} → {end} 二等座（早鸟）",
                        address=address, price=max(0, base - 10 - seed % 12), stock=2 + seed % 4, availability=AVAILABILITY_LIMITED,
                        metadata={"train_no": second_no, "seat_class": "二等座", "from": start, "to": end}),
            _mock_offer(self, requirement, now, key=f"{train_no}-first", name=f"{train_no} 次 {start} → {end} 一等座",
                        address=address, price=base + 138, stock=12, availability=AVAILABILITY_IN_STOCK,
                        metadata={"train_no": train_no, "seat_class": "一等座", "from": start, "to": end}),
            _mock_offer(self, requirement, now, key=f"{train_no}-business", name=f"{train_no} 次 {start} → {end} 商务座",
                        address=address, price=base + 360, stock=0, availability=AVAILABILITY_SOLD_OUT,
                        metadata={"train_no": train_no, "seat_class": "商务座", "from": start, "to": end}),
        ]


class MockTicketAdapter(MockSupplierAdapter):
    category = "ticket"

    def _build_offers(self, requirement: FulfillmentRequirement, now: datetime) -> list[dict[str, Any]]:
        seed = int(_digest(requirement.id, "ticket-price", length=8), 16)
        title = requirement.title or f"{requirement.city or '目的地'}景点"
        city = requirement.city or "目的地"
        address = f"{city} · {title}游客中心（模拟地址）"
        kind = _text(requirement.metadata.get("item_kind"), 20) or "spot"
        unit_label = "演出票" if kind == "show" else "门票"
        if requirement.metadata.get("free"):
            return [
                _mock_offer(self, requirement, now, key="free", name=f"{title} · 免费预约",
                            address=address, price=0.0, stock=999, availability=AVAILABILITY_IN_STOCK,
                            metadata={"ticket_type": "免费预约", "item_kind": kind, "free": True}),
                _mock_offer(self, requirement, now, key="guide", name=f"{title} · 讲解套票",
                            address=address, price=49 + seed % 80, stock=30, availability=AVAILABILITY_IN_STOCK,
                            metadata={"ticket_type": "讲解套票", "item_kind": kind}),
            ]
        base = 49 + (seed % 180)
        return [
            _mock_offer(self, requirement, now, key="adult", name=f"{title} · 成人{unit_label}",
                        address=address, price=base, stock=120, availability=AVAILABILITY_IN_STOCK,
                        metadata={"ticket_type": f"成人{unit_label}", "item_kind": kind}),
            _mock_offer(self, requirement, now, key="guide", name=f"{title} · {unit_label}+讲解",
                        address=address, price=base + 60, stock=40, availability=AVAILABILITY_IN_STOCK,
                        metadata={"ticket_type": f"{unit_label}+讲解", "item_kind": kind}),
            _mock_offer(self, requirement, now, key="limited", name=f"{title} · 早鸟特惠{unit_label}",
                        address=address, price=max(0, base - 10), stock=2 + seed % 3, availability=AVAILABILITY_LIMITED,
                        metadata={"ticket_type": f"早鸟特惠{unit_label}", "item_kind": kind}),
            _mock_offer(self, requirement, now, key="sold-out", name=f"{title} · 限量特价{unit_label}",
                        address=address, price=max(0, base - 20), stock=0, availability=AVAILABILITY_SOLD_OUT,
                        metadata={"ticket_type": f"限量特价{unit_label}", "item_kind": kind}),
        ]


class MockTransportAdapter(MockSupplierAdapter):
    category = "transport"

    def _build_offers(self, requirement: FulfillmentRequirement, now: datetime) -> list[dict[str, Any]]:
        seed = int(_digest(requirement.id, "transport-price", length=8), 16)
        city = requirement.city or "当地"
        start = requirement.from_ or city
        end = requirement.to or "当地目的地"
        text = f"{requirement.title} {requirement.query} {requirement.metadata.get('mode') or ''}"
        charter = bool(re.search(r"包车|租车|租电动车|自驾|一日游", text))
        base = (368 + seed % 280) if charter else (58 + seed % 120)
        address = f"{start} 出发（模拟上车点）"
        return [
            _mock_offer(self, requirement, now, key="economy", name=f"{start} → {end} 经济型专车（舒适 5 座）",
                        address=address, price=base, stock=9, availability=AVAILABILITY_IN_STOCK,
                        metadata={"vehicle": "经济型专车", "charter": charter, "from": start, "to": end}),
            _mock_offer(self, requirement, now, key="comfort", name=f"{start} → {end} 舒适型专车（舒适 5 座）",
                        address=address, price=base + 88, stock=6, availability=AVAILABILITY_IN_STOCK,
                        metadata={"vehicle": "舒适型专车", "charter": charter, "from": start, "to": end}),
            _mock_offer(self, requirement, now, key="business", name=f"{start} → {end} 7 座商务车",
                        address=address, price=base + 188, stock=4, availability=AVAILABILITY_LIMITED,
                        metadata={"vehicle": "7 座商务车", "charter": charter, "from": start, "to": end}),
        ]


MOCK_ADAPTER_TYPES = (MockHotelAdapter, MockTrainAdapter, MockTicketAdapter, MockTransportAdapter)


def build_mock_registry(
    *,
    currency: str = DEFAULT_CURRENCY,
    clock: Callable[[], datetime] | None = None,
) -> SupplierRegistry:
    """Fresh registry with the four offline mock adapters (hotel/train/ticket/transport)."""
    registry = SupplierRegistry()
    for adapter_type in MOCK_ADAPTER_TYPES:
        registry.register(adapter_type(currency=currency, clock=clock))
    return registry


# -- selection and totals ---------------------------------------------------------

def select_offer(offers: Sequence[Offer], quantity: int = 1) -> Offer | None:
    """Pick the cheapest bookable offer for a requirement.

    Sold-out offers or offers with insufficient stock are ignored. Offers quoted in
    different currencies are not compared across currencies: the first bookable
    offer's currency wins and the cheapest offer in that currency is selected.
    """
    usable = [offer for offer in offers if offer.is_available(quantity)]
    if not usable:
        return None
    currency = usable[0].currency
    same_currency = [offer for offer in usable if offer.currency == currency]
    return min(same_currency, key=lambda offer: (Decimal(str(offer.price)), offer.id))


def compute_totals(selected: Sequence[tuple[Offer, int]]) -> dict[str, Any]:
    """Sum selected offers by currency (price x quantity per requirement)."""
    sums: dict[str, Decimal] = {}
    for offer, quantity in selected:
        units = max(1, int(quantity or 1))
        amount = Decimal(str(offer.price)) * Decimal(units)
        sums[offer.currency] = sums.get(offer.currency, Decimal("0")) + amount
    by_currency = {currency: _round_money(amount) for currency, amount in sorted(sums.items())}
    currencies = list(by_currency.keys())
    return {
        "by_currency": by_currency,
        "currency": currencies[0] if len(currencies) == 1 else "",
        "amount": by_currency[currencies[0]] if len(currencies) == 1 else None,
        "item_count": len(selected),
    }


__all__ = [
    "CATEGORIES", "CATEGORY_LABELS", "CATEGORY_UNITS", "DEFAULT_CURRENCY", "DEFAULT_OFFER_TTL_MINUTES",
    "AVAILABILITY_IN_STOCK", "AVAILABILITY_LIMITED", "AVAILABILITY_SOLD_OUT", "AVAILABILITY_UNKNOWN",
    "MOCK_TITLE", "MOCK_NOTE", "LIVE_NOTE", "MOCK_DOMAIN", "PRODUCER_NAME",
    "FulfillmentRequirement", "Offer", "SupplierAdapter", "BaseSupplierAdapter", "SupplierRegistry",
    "SupplierSearchResult", "SupplierGateway", "normalize_offers", "MockSupplierAdapter", "MockHotelAdapter",
    "MockTrainAdapter", "MockTicketAdapter", "MockTransportAdapter", "MOCK_ADAPTER_TYPES",
    "build_mock_registry", "select_offer", "compute_totals",
]
