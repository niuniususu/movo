"""Unit tests for roadbook pre-trip fulfillment (requirements, Offer contract, mock suppliers, AssetHub)."""
from __future__ import annotations

import copy
import hashlib
import json
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

_SERVICE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SERVICE_ROOT not in sys.path:
    sys.path.insert(0, _SERVICE_ROOT)

from app.assets import hub as asset_hub  # noqa: E402
from app.enterprise_capabilities.roadbook import fulfillment as f  # noqa: E402

NOW = datetime(2027, 3, 1, 8, 0, 0, tzinfo=timezone.utc)


def _ctx() -> SimpleNamespace:
    return SimpleNamespace(
        tenant_id="tenant-1", user_id="user-1", conversation_id="conv-1",
        message_id="msg-1", action_id="call-1", profile_version="pv-1", tool_name="roadbook_fulfillment",
    )


def _trip_plan() -> dict:
    return {
        "title": "云南 5 天 4 晚慢游行程",
        "travelers": "2 人",
        "destination": "云南 · 昆明 / 大理 / 丽江",
        "days": [
            {"day": 1, "date": "2027-03-18", "city": "昆明", "items": [
                {"kind": "traffic", "title": "抵达昆明长水机场", "detail": "乘地铁 6 号线转 3 号线到市区，约 50 分钟；行李多可打车。"},
                {"kind": "food", "title": "午餐：过桥米线", "detail": "人均约 ¥35。"},
                {"kind": "spot", "title": "翠湖公园", "detail": "免费漫步，3 月可见红嘴鸥。"},
                {"kind": "stay", "title": "入住翠湖旁酒店", "detail": "步行可达夜市。"},
            ]},
            {"day": 2, "date": "2027-03-19", "city": "昆明 → 大理", "items": [
                {"kind": "traffic", "title": "昆明站 → 大理站", "detail": "高铁约 2 小时 05 分，建议提前购票。"},
                {"kind": "spot", "title": "大理古城", "detail": "复兴路 → 人民路，慢慢逛小店。"},
                {"kind": "spot", "title": "崇圣寺三塔倒影公园", "detail": "拍三塔全景。"},
                {"kind": "stay", "title": "入住洱海西岸才村客栈", "detail": "临海房看洱海日落。"},
            ]},
            {"day": 3, "date": "2027-03-20", "city": "大理 · 环洱海", "items": [
                {"kind": "traffic", "title": "才村租电动车 / 包车出发", "detail": "环洱海西线约 40 公里，包车约 ¥350 / 天。"},
                {"kind": "spot", "title": "喜洲古镇", "detail": "严家大院与稻田。"},
                {"kind": "spot", "title": "海舌生态公园", "detail": "洱海边的湿地步道。"},
                {"kind": "show", "title": "大理古城夜游", "detail": "人民路街头艺人表演与灯光夜市。"},
                {"kind": "stay", "title": "返回才村客栈", "detail": "夜路较暗，骑行请开灯。"},
                {"kind": "tip", "title": "防晒与补水", "detail": "紫外线强，务必防晒。"},
            ]},
            {"day": 4, "date": "2027-03-21", "city": "大理 → 丽江", "items": [
                {"kind": "traffic", "title": "大理站 → 丽江站", "detail": "高铁约 1 小时 22 分。"},
                {"kind": "stay", "title": "入住大研古城客栈", "detail": "先放行李、稍作休息。"},
                {"kind": "spot", "title": "黑龙潭公园", "detail": "晴天可拍玉龙雪山倒影。"},
                {"kind": "show", "title": "《丽水金沙》民族歌舞演出", "detail": "约 70 分钟，建议提前一天订票。"},
            ]},
            {"day": 5, "date": "2027-03-22", "city": "丽江 · 玉龙雪山", "items": [
                {"kind": "traffic", "title": "包车前往玉龙雪山景区", "detail": "车程约 40 分钟。"},
                {"kind": "spot", "title": "玉龙雪山冰川公园大索道", "detail": "大索道票需提前实名预约。"},
                {"kind": "spot", "title": "蓝月谷", "detail": "雪山融水形成的蓝色湖泊。"},
                {"kind": "food", "title": "午餐：景区简餐", "detail": "选择不多，可自带干粮。"},
                {"kind": "traffic", "title": "返回丽江三义机场 / 丽江站", "detail": "建议预留 2 小时到机场。"},
            ]},
        ],
        "navigation": [
            {"from": "昆明站", "to": "大理站", "mode": "高铁", "duration": "2 小时 05 分"},
            {"from": "大理古城", "to": "喜洲古镇", "mode": "自驾 / 包车", "duration": "35 分钟"},
            {"from": "大理站", "to": "丽江站", "mode": "高铁", "duration": "1 小时 22 分"},
        ],
    }


class FakeHub:
    def __init__(self, *, error=None, asset_id="ast_fulfill0000001"):
        self.calls = []
        self.error = error
        self.asset_id = asset_id

    async def create_asset(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        raw = kwargs.get("content") or ""
        data = raw.encode("utf-8") if isinstance(raw, str) else bytes(raw)
        digest = hashlib.sha256(data).hexdigest()
        kind = kwargs.get("kind") or "markdown"
        mime = "application/json; charset=utf-8" if kind == "json" else "text/markdown; charset=utf-8"
        filename = kwargs.get("filename") or f"fulfillment.{kind}"
        asset = {
            "_id": self.asset_id, "role": kwargs.get("role"), "kind": kind, "title": kwargs.get("title"),
            "filename": filename, "latest_summary": kwargs.get("summary"), "mime": mime,
            "size": len(data), "sha256": digest, "current_version": 1,
        }
        version = {
            "asset_id": self.asset_id, "version": 1,
            "object_key": f"assets/{kwargs.get('main_id')}/{self.asset_id}/v1-{digest[:12]}",
            "filename": filename, "mime": mime, "size": len(data), "sha256": digest,
            "author": kwargs.get("author"), "summary": kwargs.get("summary"),
            "producer": kwargs.get("producer"),
            "message_id": kwargs.get("message_id"), "tool_call_id": kwargs.get("tool_call_id"),
        }
        return asset, version


class _MemoryCollection:
    def __init__(self):
        self.docs = []

    async def insert_one(self, doc):
        self.docs.append(copy.deepcopy(doc))
        return SimpleNamespace(inserted_id=doc.get("_id"))

    async def find_one(self, query, *args, **kwargs):
        for row in self.docs:
            if all(row.get(key) == value for key, value in query.items()):
                return copy.deepcopy(row)
        return None

    async def delete_one(self, query):
        for index, row in enumerate(self.docs):
            if all(row.get(key) == value for key, value in query.items()):
                self.docs.pop(index)
                return SimpleNamespace(deleted_count=1)
        return SimpleNamespace(deleted_count=0)

    async def delete_many(self, query):
        self.docs = [row for row in self.docs if not all(row.get(key) == value for key, value in query.items())]
        return SimpleNamespace(deleted_count=0)


class _MemoryDB:
    def __init__(self):
        self.collections = {
            asset_hub.ASSETS: _MemoryCollection(),
            asset_hub.VERSIONS: _MemoryCollection(),
            asset_hub.LINKS: _MemoryCollection(),
        }

    def __getitem__(self, name):
        return self.collections.setdefault(name, _MemoryCollection())


class _MemoryStorage:
    storage_backend = "memory"

    def __init__(self):
        self.objects = {}

    def write_bytes(self, key, data, content_type=None):
        self.objects[key] = bytes(data)
        return key

    def read_bytes(self, key):
        return self.objects[key]

    def delete_bytes(self, key):
        self.objects.pop(key, None)

    def sign_url(self, key, expires=None):
        return f"memory://{key}"


class _BrokenHotelAdapter(f.BaseSupplierAdapter):
    name = "broken_hotel"
    categories = ("hotel",)

    async def search(self, requirement):
        raise RuntimeError("supplier down")


class _BadPayloadAdapter(f.BaseSupplierAdapter):
    name = "partial_hotel"
    categories = ("hotel",)

    async def search(self, requirement):
        return [
            {"name": "", "price": 10},
            {"name": "有效报价", "price": 66, "stock": 5, "availability": "available"},
        ]


class _FixedAdapter(f.BaseSupplierAdapter):
    def __init__(self, name, category, raw_offers):
        self.name = name
        self.categories = (category,)
        self.raw_offers = raw_offers

    async def search(self, requirement):
        return [f.Offer.model_validate(item) for item in self.raw_offers]


def _hotel_req(**overrides) -> f.FulfillmentRequirement:
    data = {"category": "hotel", "city": "昆明", "date": "2027-03-18", "check_in": "2027-03-18", "nights": 1}
    data.update(overrides)
    return f.FulfillmentRequirement(**data)


class FulfillmentTests(unittest.IsolatedAsyncioTestCase):
    def test_build_requirements_covers_categories_with_stable_ids_and_provenance(self):
        reqs = f.build_requirements(_trip_plan())
        self.assertEqual({r.category for r in reqs}, set(f.CATEGORIES))
        hotels = [r for r in reqs if r.category == "hotel"]
        self.assertEqual(
            [(h.city, h.nights, h.quantity, h.check_in, h.check_out) for h in hotels],
            [
                ("昆明", 1, 1, "2027-03-18", "2027-03-19"),
                ("大理", 2, 2, "2027-03-19", "2027-03-21"),
                ("丽江", 1, 1, "2027-03-21", "2027-03-22"),
            ],
        )
        dali = hotels[1]
        self.assertEqual((dali.day, dali.source_day), (2, 2))
        self.assertEqual(dali.metadata["source_days"], [2, 3])
        self.assertEqual(dali.metadata["source_items"], ["入住洱海西岸才村客栈", "返回才村客栈"])
        self.assertEqual(dali.source_item, "入住洱海西岸才村客栈")
        trains = [r for r in reqs if r.category == "train"]
        self.assertEqual([(t.from_, t.to, t.quantity) for t in trains], [("昆明站", "大理站", 2), ("大理站", "丽江站", 2)])
        self.assertTrue(all(t.id.startswith("req_train_") for t in trains))
        tickets = [r for r in reqs if r.category == "ticket"]
        titles = [t.title for t in tickets]
        for expected in ("翠湖公园", "大理古城", "大理古城夜游", "喜洲古镇", "《丽水金沙》民族歌舞演出", "玉龙雪山冰川公园大索道"):
            self.assertIn(expected, titles)
        self.assertNotIn("午餐：过桥米线", titles)
        self.assertNotIn("防晒与补水", titles)
        self.assertTrue(all(t.quantity == 2 and t.source_day is not None for t in tickets))
        self.assertTrue(next(t for t in tickets if t.title == "翠湖公园").metadata["free"])
        transports = [r for r in reqs if r.category == "transport"]
        self.assertTrue(any(r.from_ == "昆明长水机场" and r.to == "昆明" for r in transports))
        self.assertTrue(any(r.from_ == "丽江" and r.to == "玉龙雪山景区" for r in transports))
        self.assertTrue(any(r.from_ == "丽江" and r.to == "丽江三义机场 / 丽江站" for r in transports))
        self.assertTrue(any(r.source_item == "才村租电动车 / 包车出发" and r.from_ == "大理" and r.to == "" for r in transports))
        nav = next(r for r in transports if r.source_item == "navigation: 大理古城 → 喜洲古镇")
        self.assertEqual((nav.from_, nav.to, nav.source_day), ("大理古城", "喜洲古镇", None))
        self.assertEqual(nav.metadata["source_type"], "navigation")
        self.assertTrue(all(r.quantity == 1 for r in transports))
        ids = [r.id for r in reqs]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(i.startswith("req_") for i in ids))
        again = f.build_requirements(_trip_plan())
        self.assertEqual([r.to_dict() for r in again], [r.to_dict() for r in reqs])

    def test_build_requirements_accepts_wrappers_and_dedupes_duplicate_items(self):
        reqs = f.build_requirements(_trip_plan())
        base = _trip_plan()
        wrapped = {
            "plan": {"days": base["days"], "navigation": base["navigation"]},
            "trip": {"title": base["title"], "travelers": base["travelers"], "destination": base["destination"]},
        }
        self.assertEqual([r.id for r in f.build_requirements(wrapped)], [r.id for r in reqs])
        self.assertEqual([r.id for r in f.build_requirements({"payload": wrapped})], [r.id for r in reqs])
        duplicated = copy.deepcopy(base)
        duplicated["days"][0]["items"].extend(copy.deepcopy(duplicated["days"][0]["items"][:2]))
        self.assertEqual([r.id for r in f.build_requirements(duplicated)], [r.id for r in reqs])
        self.assertEqual(f.build_requirements({"days": [{"day": 1, "items": [{"kind": "food", "title": "午餐"}]}]}), [])

    def test_contracts_are_easy_to_serialize_and_accept_dicts(self):
        req = f.FulfillmentRequirement.model_validate({
            "category": "train", "from": "成都东站", "to": "重庆北站", "day": 2,
            "date": "2027-04-02", "quantity": 2,
        })
        data = req.to_dict()
        self.assertEqual((data["from"], data["to"]), ("成都东站", "重庆北站"))
        self.assertNotIn("from_", data)
        self.assertEqual(data["date"], "2027-04-02")
        self.assertTrue(data["id"].startswith("req_train_"))
        self.assertEqual(req["category"], "train")
        self.assertEqual(req.source_day, 2)
        self.assertEqual(json.loads(json.dumps(data)), data)
        cjk = f.FulfillmentRequirement(category="ticket", title="杜甫草堂", city="成都", date="2027-04-02", quantity=3)
        self.assertEqual(cjk.quantity, 3)
        self.assertEqual(cjk.to_dict()["quantity"], 3)

        offer = f.Offer.model_validate({
            "id": "off-1", "category": "hotel", "supplier": "s", "name": "Hotel",
            "image": "https://example.invalid/img.jpg", "price": "328.5", "currency": "cny",
            "stock": "6", "availability": "available", "queried_at": "2027-03-01T08:00:00Z",
            "address": "地址", "source_url": "https://example.invalid/source", "deep_link": "https://example.invalid/book",
        })
        self.assertEqual(offer.image_url, "https://example.invalid/img.jpg")
        self.assertEqual(offer.image, "https://example.invalid/img.jpg")
        self.assertEqual(offer.currency, "CNY")
        self.assertEqual(offer.price, 328.5)
        self.assertEqual(offer.stock, 6)
        self.assertEqual(offer.availability, "in_stock")
        self.assertEqual(offer.queried_at, NOW)
        self.assertEqual(offer.expires_at, NOW + timedelta(minutes=30))
        dumped = offer.to_dict()
        self.assertEqual(dumped["queried_at"], "2027-03-01T08:00:00Z")
        self.assertEqual(dumped["expires_at"], "2027-03-01T08:30:00Z")
        self.assertEqual(dumped["image_url"], "https://example.invalid/img.jpg")
        self.assertEqual(json.loads(json.dumps(dumped)), dumped)
        required = {"id", "category", "supplier", "name", "address", "image_url", "price", "currency",
                    "availability", "stock", "source_url", "deep_link", "queried_at", "expires_at", "metadata", "mock"}
        self.assertTrue(required.issubset(dumped))
        naive = f.Offer(id="off-2", name="naive", queried_at="2027-03-01T08:00:00")
        self.assertEqual(naive.queried_at.tzinfo, timezone.utc)
        self.assertGreaterEqual(naive.expires_at, naive.queried_at)

    async def test_mock_adapters_produce_uniform_offers_and_times(self):
        registry = f.build_mock_registry(clock=lambda: NOW)
        self.assertEqual(set(registry.names()), {"mock_hotel", "mock_train", "mock_ticket", "mock_transport"})
        gateway = f.SupplierGateway(registry, clock=lambda: NOW)
        reqs = f.build_requirements(_trip_plan())
        seen_categories = set()
        for req in reqs:
            result = await gateway.search(req)
            self.assertTrue(result.offers, msg=f"no mock offer for {req.id}")
            seen_categories.add(req.category)
            for offer in result.offers:
                self.assertIsInstance(offer, f.Offer)
                self.assertEqual(offer.category, req.category)
                self.assertTrue(offer.supplier.startswith("mock_"))
                self.assertTrue(offer.mock)
                self.assertTrue(offer.metadata["mock"])
                self.assertEqual(offer.currency, "CNY")
                self.assertEqual(offer.queried_at, NOW)
                self.assertEqual(offer.expires_at, NOW + timedelta(minutes=30))
                self.assertTrue(offer.address and offer.image_url and offer.source_url and offer.deep_link)
                self.assertIn("mock.movo.example", offer.source_url)
                self.assertIn("mock.movo.example", offer.image_url)
                self.assertIn(offer.availability, {"in_stock", "limited", "sold_out", "unknown"})
            chosen = f.select_offer(result.offers, req.quantity)
            self.assertIsNotNone(chosen)
        self.assertEqual(seen_categories, set(f.CATEGORIES))

    def test_selection_skips_sold_out_and_respects_stock_and_currency(self):
        def make(offer_id, price, stock, availability="in_stock", currency="CNY"):
            return f.Offer(id=offer_id, category="ticket", supplier="s", name=offer_id, price=price,
                           stock=stock, availability=availability, currency=currency)

        offers = [
            make("sold", 10, 0, "sold_out"),
            make("limited", 20, 2, "limited"),
            make("a", 30, 5, "in_stock"),
            make("c", 30, 9, "in_stock"),
        ]
        self.assertEqual(f.select_offer(offers, 2).id, "limited")
        self.assertEqual(f.select_offer(offers, 3).id, "a")
        self.assertEqual(f.select_offer(offers, 2).total_price(2), 40.0)
        self.assertIsNone(f.select_offer([make("sold", 1, 0, "sold_out")], 1))
        mixed = [make("usd", 10, 10, currency="USD"), make("cny", 50, 10, currency="CNY")]
        self.assertEqual(f.select_offer(mixed, 1).id, "usd")
        usd = make("usd", 10, 10, currency="USD")
        cny = make("cny", 20, 10, currency="CNY")
        self.assertAlmostEqual(usd.total_price(3), 30.0)
        totals = f.compute_totals([(usd, 2), (cny, 3), (cny, 1)])
        self.assertEqual(totals["by_currency"], {"CNY": 80.0, "USD": 20.0})
        self.assertEqual(totals["currency"], "")
        self.assertIsNone(totals["amount"])
        self.assertEqual(totals["item_count"], 3)
        single = f.compute_totals([(cny, 2)])
        self.assertEqual((single["currency"], single["amount"]), ("CNY", 40.0))

    async def test_gateway_degrades_on_unknown_and_failing_suppliers(self):
        registry = f.build_mock_registry(clock=lambda: NOW)
        registry.register(_BrokenHotelAdapter())
        gateway = f.SupplierGateway(registry, clock=lambda: NOW)
        req = _hotel_req()
        result = await gateway.search(req, suppliers=["no_such_supplier", "broken_hotel"])
        self.assertTrue(result.offers)
        self.assertTrue(all(o.supplier == "mock_hotel" for o in result.offers))
        errors = {item["error"] for item in result.failures}
        self.assertIn("supplier_not_registered", errors)
        self.assertIn("adapter_error", errors)
        self.assertIn("broken_hotel", result.suppliers_tried)
        self.assertIn("mock_hotel", result.suppliers_tried)
        broke_only = f.SupplierRegistry()
        broke_only.register(_BrokenHotelAdapter())
        empty = await f.SupplierGateway(broke_only, clock=lambda: NOW).search(req)
        self.assertEqual(empty.offers, [])
        self.assertTrue(any(item["stage"] == "search" and item["error"] == "adapter_error" for item in empty.failures))
        unsupported = await f.SupplierGateway(f.build_mock_registry(), clock=lambda: NOW).search(req, suppliers=["mock_train"], fallback=False)
        self.assertEqual(unsupported.offers, [])
        self.assertTrue(any(item["error"] == "supplier_not_supported" for item in unsupported.failures))

    async def test_gateway_invalid_offer_payload_is_recorded_not_fatal(self):
        registry = f.SupplierRegistry()
        registry.register(_BadPayloadAdapter())
        result = await f.SupplierGateway(registry, clock=lambda: NOW).search(_hotel_req())
        self.assertEqual([offer.name for offer in result.offers], ["有效报价"])
        offer = result.offers[0]
        self.assertEqual(offer.category, "hotel")
        self.assertEqual(offer.supplier, "partial_hotel")
        self.assertEqual(offer.currency, "CNY")
        self.assertEqual(offer.queried_at, NOW)
        self.assertEqual(offer.expires_at, NOW + timedelta(minutes=30))
        self.assertTrue(offer.id.startswith("offer_hotel_"))
        self.assertTrue(any(item["error"] == "invalid_offer" and item["stage"] == "normalize" for item in result.failures))

    async def test_generate_fulfillment_saves_deliverable_via_fake_hub(self):
        hub = FakeHub(asset_id="ast_fulfill0000001")
        result = await f.generate_fulfillment(_trip_plan(), context=_ctx(), hub=hub, now=NOW)
        self.assertTrue(result["success"])
        self.assertTrue(result["ok"])
        self.assertTrue(result["mock"])
        self.assertIn("非实时", result["note"])
        self.assertIn("mock", result["note"].lower())
        self.assertEqual(len(result["requirements"]), len(result["items"]))
        self.assertEqual(len(result["offers"]), sum(1 for item in result["items"] if item["selected"]))
        self.assertTrue(all(offer["mock"] for offer in result["offers"]))
        self.assertEqual(result["totals"]["currency"], "CNY")
        selected_items = [item for item in result["items"] if item["selected"]]
        expected = sum(Decimal(str(item["selected"]["price"])) * Decimal(str(item["requirement"]["quantity"]))
                       for item in selected_items)
        self.assertAlmostEqual(result["totals"]["amount"], float(expected), places=2)
        self.assertAlmostEqual(result["totals"]["by_currency"]["CNY"], float(expected), places=2)
        self.assertEqual(result["totals"]["item_count"], len(selected_items))
        free_item = next(item for item in result["items"] if item["requirement"]["title"] == "翠湖公园")
        self.assertTrue(free_item["requirement"]["metadata"]["free"])
        self.assertEqual(free_item["selected"]["price"], 0.0)
        content = result["content"]
        for needle in ("mock", "非实时", "费用汇总", "地址：", "图片：", "库存 / 可订状态：", "来源链接：", "查询时间：", "报价有效期至："):
            self.assertIn(needle, content)
        self.assertIn("mock.movo.example", content)
        self.assertIn("翠湖公园", content)
        self.assertTrue(len(hub.calls) == 1)
        call = hub.calls[0]
        self.assertEqual(call["main_id"], "tenant-1")
        self.assertEqual(call["user_id"], "user-1")
        self.assertEqual(call["session_id"], "conv-1")
        self.assertEqual(call["message_id"], "msg-1")
        self.assertEqual(call["tool_call_id"], "call-1")
        self.assertEqual(call["role"], "deliverable")
        self.assertEqual(call["kind"], "markdown")
        self.assertTrue(call["visible"])
        self.assertEqual(call["producer"]["name"], "roadbook_fulfillment")
        self.assertTrue(call["producer"]["mock"])
        self.assertEqual(call["producer"]["requirementCount"], len(result["requirements"]))
        self.assertEqual(call["content"], content)
        artifact = result["artifact"]
        self.assertEqual(artifact["assetId"], "ast_fulfill0000001")
        self.assertEqual(artifact["assetVersion"], 1)
        self.assertTrue(artifact["objectPath"].startswith("assets/tenant-1/ast_fulfill0000001/v1-"))
        self.assertEqual(artifact["filename"], "fulfillment-checklist.md")
        self.assertEqual(artifact["title"], result["title"])
        self.assertEqual(artifact["role"], "deliverable")
        self.assertEqual(artifact["kind"], "markdown")

    async def test_generate_fulfillment_saves_to_real_asset_hub_with_fake_db(self):
        hub = asset_hub.AssetHub(db=_MemoryDB(), storage=_MemoryStorage())
        result = await f.generate_fulfillment(_trip_plan(), context=_ctx(), hub=hub, now=NOW)
        self.assertTrue(result["success"])
        artifact = result["artifact"]
        self.assertTrue(artifact["assetId"].startswith("ast_"))
        self.assertEqual(artifact["assetVersion"], 1)
        raw = await hub.read_content(artifact["assetId"], main_id="tenant-1", user_id="user-1")
        self.assertEqual(raw.decode("utf-8"), result["content"])
        asset_doc = await hub.get_asset(artifact["assetId"], main_id="tenant-1", user_id="user-1")
        self.assertEqual(asset_doc["role"], "deliverable")
        self.assertEqual(asset_doc["kind"], "markdown")
        self.assertEqual(asset_doc["producer"]["name"], "roadbook_fulfillment")
        self.assertEqual(asset_doc["main_id"], "tenant-1")
        _asset, version_doc = await hub.get_version(artifact["assetId"], main_id="tenant-1", user_id="user-1")
        self.assertEqual(version_doc["message_id"], "msg-1")
        self.assertEqual(version_doc["tool_call_id"], "call-1")
        self.assertEqual(version_doc["object_key"], artifact["objectPath"])
        links = hub.db[asset_hub.LINKS].docs
        self.assertEqual(len(links), 1)
        self.assertTrue(links[0]["visible"])
        self.assertEqual(links[0]["asset_id"], artifact["assetId"])
        self.assertEqual(links[0]["session_id"], "conv-1")

    async def test_generate_fulfillment_uses_get_hub_by_default_and_supports_json(self):
        hub = FakeHub(asset_id="ast_default000001")
        with patch.object(asset_hub, "get_hub", return_value=hub):
            result = await f.generate_fulfillment(_trip_plan(), context=_ctx(), now=NOW, title="云南行前清单",
                                                  fmt="json", filename="custom.json")
        self.assertTrue(result["success"])
        self.assertEqual(len(hub.calls), 1)
        document = json.loads(result["content"])
        self.assertEqual(document["title"], "云南行前清单")
        self.assertTrue(document["mock"])
        self.assertIn("非实时", document["note"])
        self.assertTrue(document["offers"])
        self.assertTrue(document["items"])
        self.assertEqual(document["totals"], result["totals"])
        self.assertEqual(result["artifact"]["assetId"], "ast_default000001")
        self.assertEqual(result["artifact"]["filename"], "custom.json")
        self.assertEqual(result["artifact"]["kind"], "json")
        self.assertEqual(hub.calls[0]["kind"], "json")

    async def test_asset_hub_failure_is_recorded_and_propagated(self):
        result = await f.generate_fulfillment(_trip_plan(), context=_ctx(), hub=FakeHub(error=RuntimeError("mongo down")), now=NOW)
        self.assertFalse(result["success"])
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "asset_save_failed")
        self.assertIsNone(result["artifact"])
        self.assertIn("mongo down", result["artifactError"])
        last = result["failures"][-1]
        self.assertEqual((last["stage"], last["error"]), ("asset_hub", "asset_save_failed"))
        self.assertIn("mongo down", last["message"])
        self.assertTrue(result["offers"])
        self.assertTrue(result["requirements"])
        self.assertTrue(result["content"])
        self.assertIn("AssetHub", result["note"])
        with patch.object(asset_hub, "get_hub", side_effect=RuntimeError("hub unavailable")):
            missing = await f.generate_fulfillment(_trip_plan(), context=_ctx(), now=NOW)
        self.assertFalse(missing["success"])
        self.assertEqual(missing["code"], "asset_save_failed")
        self.assertEqual(missing["failures"][-1]["stage"], "asset_hub")

    async def test_no_requirements_returns_failure_without_saving_asset(self):
        hub = FakeHub()
        plan = {"days": [{"day": 1, "items": [{"kind": "food", "title": "午餐"}, {"kind": "tip", "title": "带伞"}]}]}
        result = await f.generate_fulfillment(plan, context=_ctx(), hub=hub, now=NOW)
        self.assertFalse(result["success"])
        self.assertEqual(result["code"], "no_requirements")
        self.assertIsNone(result["artifact"])
        self.assertEqual(hub.calls, [])
        self.assertEqual(result["requirements"], [])
        self.assertEqual(result["totals"]["item_count"], 0)

    async def test_explicit_requirements_and_handler_wrapper(self):
        reqs = [
            {"category": "hotel", "city": "成都", "check_in": "2027-04-01", "nights": 2},
            {"category": "train", "from": "成都东站", "to": "重庆北站", "date": "2027-04-03", "day": 3, "quantity": 1},
            {"category": "ticket", "title": "杜甫草堂", "city": "成都", "date": "2027-04-02", "quantity": 2},
            {"category": "transport", "from": "成都东站", "to": "市区", "city": "成都", "date": "2027-04-01", "title": "成都东站接站"},
        ]
        hub = FakeHub(asset_id="ast_explicit000001")
        result = await f.generate_fulfillment(requirements=reqs, context=_ctx(), hub=hub, now=NOW)
        self.assertTrue(result["success"])
        self.assertEqual(len(result["requirements"]), 4)
        self.assertTrue(all(item["selected"] for item in result["items"]))
        self.assertTrue(all(r["id"].startswith("req_") for r in result["requirements"]))
        self.assertEqual(result["requirements"][0]["quantity"], 2)
        self.assertEqual(result["totals"]["currency"], "CNY")
        self.assertGreater(result["totals"]["amount"], 0)

        handler_hub = FakeHub(asset_id="ast_handler0000001")
        args = {
            "plan": _trip_plan(), "format": "json", "title": "自定义清单",
            "planBlockId": "plan-block-1", "roadbookAssetId": "ast_roadbook000001", "roadbookVersion": 2,
        }
        with patch.object(asset_hub, "get_hub", return_value=handler_hub):
            handled = await f.roadbook_fulfillment(args, _ctx())
        self.assertTrue(handled["success"])
        self.assertEqual(handled["title"], "自定义清单")
        call = handler_hub.calls[0]
        self.assertEqual(call["source_asset_id"], "ast_roadbook000001")
        self.assertEqual(call["source_version"], 2)
        self.assertEqual(call["relation"], "derived_from")
        self.assertEqual(call["producer"]["planBlockId"], "plan-block-1")
        self.assertEqual(call["producer"]["roadbookAssetId"], "ast_roadbook000001")
        self.assertEqual(call["producer"]["roadbookVersion"], 2)
        missing = await f.roadbook_fulfillment({}, _ctx())
        self.assertFalse(missing["success"])
        self.assertEqual(missing["code"], "plan_required")
        self.assertIn("plan", f.roadbook_fulfillment_input_schema()["properties"])

    async def test_build_fulfillment_plan_accepts_requirements_without_persisting(self):
        req = _hotel_req(nights=2)
        built = await f.build_fulfillment_plan([req], now=NOW)
        self.assertTrue(built["success"])
        self.assertEqual(len(built["requirements"]), 1)
        self.assertEqual(len(built["offers"]), 1)
        self.assertNotIn("artifact", built)
        self.assertEqual(built["offers"][0]["mock"], True)
        self.assertEqual(built["requirements"][0]["nights"], 2)
        self.assertEqual(built["requirements"][0]["quantity"], 2)
        self.assertEqual(built["totals"]["amount"], built["offers"][0]["price"] * 2)
        self.assertIn("mock", built["content"].lower())


if __name__ == "__main__":
    unittest.main()

