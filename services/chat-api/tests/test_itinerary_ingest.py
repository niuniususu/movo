"""Unit tests for roadbook_extract_plan (uploaded itinerary -> itinerary-plan card).

Uses an in-memory chat_uploads fake, a fake LLM and an in-memory block validator; no Mongo,
no network and no real model are involved.
"""
from __future__ import annotations

import asyncio
import copy
import json
import re
import sys
import types
from types import SimpleNamespace

import pytest

if sys.platform == "win32":
    # The runtime package imports the POSIX-only script executor eagerly.
    for _posix_only in ("resource", "fcntl"):
        sys.modules.setdefault(_posix_only, types.ModuleType(_posix_only))

from app.enterprise_capabilities.roadbook import itinerary_ingest as ingest
from app.llm.configured_models import get_configured_model_context
from app.movo_ui import blocks as block_hub

CAPABILITY_REF = "roadbook.extract_plan@v1"
TOOL_NAME = "roadbook_extract_plan"
UPLOAD_KEY = "chat_uploads/trip-2027.pdf"
ASSET_ID = "asset_source_123"
FILENAME = "云南行程.pdf"


def _context(*, tenant: str = "tenant-a", user: str = "user-a", model_instance_id: str = ""):
    return SimpleNamespace(
        tenant_id=tenant,
        user_id=user,
        conversation_id="conversation-a",
        message_id="message-a",
        action_id="action-a",
        model_instance_id=model_instance_id,
        turn_context={},
    )


class FakeUploads:
    def __init__(self, docs):
        self.docs = [copy.deepcopy(doc) for doc in docs]
        self.queries = []

    async def find_one(self, query, *args, **kwargs):
        self.queries.append(copy.deepcopy(query))
        for doc in self.docs:
            if all(doc.get(key) == value for key, value in query.items()):
                return copy.deepcopy(doc)
        return None


class FakeDB:
    def __init__(self, docs):
        self.chat_uploads = FakeUploads(docs)


class FakeLLM:
    def __init__(self, *, content=None, error=None):
        self.content = content
        self.error = error
        self.calls = []

    async def ainvoke(self, messages, **kwargs):
        self.calls.append(messages)
        if self.error is not None:
            raise self.error
        return SimpleNamespace(content=self.content)


class FakeBlockStore:
    """Validates each block with the real block validator and records it in memory."""

    def __init__(self):
        self.blocks = []

    async def __call__(self, raw):
        validated = block_hub.validate_block(copy.deepcopy(raw))
        self.blocks.append({"raw": copy.deepcopy(raw), "validated": validated})
        return {
            "id": validated["id"],
            "type": validated["type"],
            "family": validated["family"],
            "state": validated["state"],
            "seq": 1,
            "version": 1,
        }


def _upload_doc(**overrides):
    doc = {
        "_id": UPLOAD_KEY,
        "main_id": "tenant-a",
        "user_id": "user-a",
        "filename": FILENAME,
        "content_type": "application/pdf",
        "source_asset_id": ASSET_ID,
        "parse_status": "done",
        "parse_markdown": "# 云南 5 天 4 晚\nDay 1: arrive in Kunming.\nDay 2: train to Dali.",
        "parse_chars": 60,
        "parse_pages": 2,
        "parse_error": "",
    }
    doc.update(overrides)
    return doc


def _model_output():
    return {
        "title": "云南 5 天 4 晚行程",
        "subtitle": "昆明进、丽江出，节奏舒缓",
        "trip": {
            "destination": "云南 · 昆明 / 大理 / 丽江",
            "dateRange": "2027-03-18 至 2027-03-22",
            "days": 5,
            "travelers": "2 人",
            "budget": "人均 ¥4,500",
            "pace": "轻松慢游",
            "transport": "高铁 + 包车",
            "interests": "洱海骑行, 古城人文, 雪山风光",
        },
        "plan": {
            "days": [
                {
                    "day": 1,
                    "date": "2027-03-18",
                    "city": "昆明",
                    "theme": "抵达春城",
                    "items": [
                        {"time": "10:30", "kind": "traffic", "title": "抵达昆明长水机场", "detail": "乘地铁进城"},
                        {"time": "12:30", "kind": "food", "title": "午餐：过桥米线", "detail": "文林街老店"},
                        {"time": "15:00", "kind": "weird-kind", "title": "翠湖公园", "detail": "散步看海鸥"},
                    ],
                    "tip": "第一天别排太满",
                },
                {
                    "day": 2,
                    "date": "2027年3月19日",
                    "city": "昆明 → 大理",
                    "theme": "高铁去大理",
                    "items": [
                        {"time": "08:30", "kind": "traffic", "title": "昆明站 → 大理站", "detail": "高铁约 2 小时"}
                    ],
                    "tip": "",
                },
            ],
            "route": [
                {"name": "昆明", "days": "D1", "note": "抵达"},
                {"name": "大理", "days": "D2", "note": "古城"},
            ],
            "navigation": [
                {"from": "昆明站", "to": "大理站", "mode": "高铁", "duration": "2 小时", "distance": "328 km", "tip": "提前购票"}
            ],
            "practical": {
                "weather": "早晚温差大",
                "packing": ["防晒霜", "舒适步行鞋"],
                "booking": ["提前预订高铁票"],
                "tips": ["多喝水"],
                "budgetNote": "不含往返大交通",
                "budget": [{"item": "住宿 4 晚", "amount": "¥1,600", "note": "中档民宿"}],
            },
            "sources": [
                {"title": "云南省文化和旅游厅", "url": "https://example.com/yunnan"},
                {"title": "离线摘录", "url": "javascript:alert(1)"},
            ],
        },
    }


def _fenced(value: dict) -> str:
    fence = chr(96) * 3
    return fence + "json\n" + json.dumps(value, ensure_ascii=False) + "\n" + fence


def _run(args, ctx, *, db, llm, store, wait=0.0, **kwargs):
    return asyncio.run(
        ingest.extract_itinerary_plan(
            args,
            ctx,
            db=db,
            llm=llm,
            save_block=store,
            parse_wait_seconds=wait,
            **kwargs,
        )
    )


async def _async_value(value):
    return value


# ---------------------------------------------------------------------------
# Capability registration
# ---------------------------------------------------------------------------


def test_capability_is_registered_in_catalog_and_adapter_registry():
    from app.enterprise_capabilities.runtime.adapters import build_default_registry, roadbook_extract_plan
    from app.enterprise_capabilities.runtime.catalog import InternalCapabilityCatalog

    definitions = {item.capability_ref: item for item in InternalCapabilityCatalog().definitions()}
    definition = definitions[CAPABILITY_REF]
    assert definition.tool_name == TOOL_NAME
    assert definition.domain == "artifact"
    assert definition.risk_level == "write"
    assert definition.timeout_ms == 120_000
    assert definition.idempotent is False
    assert "itinerary-plan" in definition.description
    assert "parse_pending" in definition.description
    assert "confirm" in definition.description.lower()
    schema = definition.input_schema
    assert set(schema["properties"]) == {"uploadKey", "sourceArtifactId"}
    assert schema["additionalProperties"] is False
    assert {"required": ["uploadKey"]} in schema["anyOf"]
    assert {"required": ["sourceArtifactId"]} in schema["anyOf"]
    assert callable(roadbook_extract_plan)
    registry = build_default_registry()
    assert registry.require(CAPABILITY_REF) is roadbook_extract_plan


# ---------------------------------------------------------------------------
# Success path: extraction + standard pending itinerary-plan directive
# ---------------------------------------------------------------------------


def test_extract_success_returns_pending_itinerary_plan_directive_with_normalized_payload():
    ctx = _context()
    db = FakeDB([_upload_doc()])
    llm = FakeLLM(content=_fenced(_model_output()))
    store = FakeBlockStore()

    result = _run({"uploadKey": UPLOAD_KEY}, ctx, db=db, llm=llm, store=store)

    assert result["success"] is True
    assert result["ok"] is True
    assert "code" not in result
    assert result["blockType"] == "itinerary-plan"
    assert result["state"] == "pending"
    block_id = result["blockId"]
    assert block_id == result["planBlockId"]
    assert re.fullmatch(r"roadbook_plan_[0-9a-f]{8}", block_id)
    assert result["__movo_ui"] == {"v": 2, "type": "block", "blockId": block_id}
    assert result["title"] == "云南 5 天 4 晚行程"
    assert result["destination"] == "云南 · 昆明 / 大理 / 丽江"
    assert result["days"] == 2
    assert result["source"] == {
        "uploadKey": UPLOAD_KEY,
        "assetId": ASSET_ID,
        "filename": FILENAME,
        "parse_status": "done",
    }
    assert result["warnings"] == []
    assert "roadbook_generate" in result["next"]
    assert "pending" in result["next"]

    # Exactly one validated block was stored, as the standard interaction block in pending state.
    assert len(store.blocks) == 1
    stored = store.blocks[0]
    assert "response" not in stored["raw"]
    assert stored["raw"]["state"] == "pending"
    block = stored["validated"]
    assert block["id"] == block_id
    assert block["type"] == "itinerary-plan"
    assert block["family"] == "interaction"
    assert block["state"] == "pending"
    assert block["meta"]["icon"] == "🗺️"
    assert block["meta"]["tone"] == "info"

    payload = block["payload"]
    assert payload["confirmLabel"] == "确认行程，生成路书"
    assert payload["reviseLabel"] == "按意见修改行程"
    assert "feedbackPlaceholder" in payload
    assert payload["followUpPrompt"]
    assert payload["revisePrompt"]
    assert payload["templateId"] == "rb-route"
    assert payload["templateName"] == "路线图攻略"
    assert payload["source"]["filename"] == FILENAME

    trip = payload["trip"]
    assert trip["destination"] == "云南 · 昆明 / 大理 / 丽江"
    assert trip["dateRange"] == "2027-03-18 至 2027-03-22"
    assert trip["days"] == 2
    assert trip["travelers"] == "2 人"
    assert trip["budget"] == "人均 ¥4,500"
    assert trip["pace"] == "轻松慢游"
    assert trip["transport"] == "高铁 + 包车"
    assert trip["interests"] == ["洱海骑行", "古城人文", "雪山风光"]

    plan = payload["plan"]
    days = plan["days"]
    assert [day["day"] for day in days] == [1, 2]
    assert days[0]["date"] == "2027-03-18"
    assert days[1]["date"] == "2027-03-19"
    assert days[0]["city"] == "昆明"
    assert days[0]["theme"] == "抵达春城"
    assert days[0]["tip"] == "第一天别排太满"
    assert days[0]["items"][0] == {
        "time": "10:30",
        "title": "抵达昆明长水机场",
        "detail": "乘地铁进城",
        "kind": "traffic",
    }
    assert days[0]["items"][2]["kind"] == "other"
    assert plan["route"][0] == {"name": "昆明", "days": "D1", "note": "抵达"}
    assert plan["navigation"][0]["from"] == "昆明站"
    assert plan["navigation"][0]["mode"] == "高铁"
    practical = plan["practical"]
    assert practical["weather"] == "早晚温差大"
    assert practical["packing"] == ["防晒霜", "舒适步行鞋"]
    assert practical["booking"] == ["提前预订高铁票"]
    assert practical["tips"] == ["多喝水"]
    assert practical["budgetNote"] == "不含往返大交通"
    assert practical["budget"] == [{"item": "住宿 4 晚", "amount": "¥1,600", "note": "中档民宿"}]
    assert plan["sources"] == [
        {"title": "云南省文化和旅游厅", "url": "https://example.com/yunnan"},
        {"title": "离线摘录"},
    ]

    # The configured-chat-LLM call received the parsed markdown and filename, not object storage bytes.
    assert len(llm.calls) == 1
    messages = llm.calls[0]
    assert len(messages) == 2
    assert "plan.days" in str(messages[0].content)
    user_payload = json.loads(messages[1].content)
    assert user_payload["filename"] == FILENAME
    assert "Day 1: arrive in Kunming." in user_payload["markdown"]
    assert user_payload["truncated"] is False

    # Ownership was part of the chat_uploads lookup.
    assert db.chat_uploads.queries == [{"main_id": "tenant-a", "user_id": "user-a", "_id": UPLOAD_KEY}]


def test_source_artifact_id_lookup_resolves_the_same_upload():
    ctx = _context()
    db = FakeDB([_upload_doc()])
    llm = FakeLLM(content=json.dumps(_model_output(), ensure_ascii=False))
    store = FakeBlockStore()

    result = _run({"sourceArtifactId": ASSET_ID}, ctx, db=db, llm=llm, store=store)

    assert result["success"] is True
    assert result["source"]["uploadKey"] == UPLOAD_KEY
    assert result["source"]["assetId"] == ASSET_ID
    assert db.chat_uploads.queries == [
        {"main_id": "tenant-a", "user_id": "user-a", "source_asset_id": ASSET_ID}
    ]
    assert len(store.blocks) == 1


def test_missing_upload_selector_is_rejected_without_touching_storage():
    ctx = _context()
    db = FakeDB([_upload_doc()])
    llm = FakeLLM(content="{}")
    store = FakeBlockStore()

    result = _run({}, ctx, db=db, llm=llm, store=store)

    assert result["success"] is False
    assert result["code"] == "upload_key_required"
    assert db.chat_uploads.queries == []
    assert llm.calls == []
    assert store.blocks == []


# ---------------------------------------------------------------------------
# Ownership / permission isolation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("args", "ctx"),
    [
        ({"uploadKey": UPLOAD_KEY}, _context(tenant="tenant-b")),
        ({"uploadKey": UPLOAD_KEY}, _context(user="user-b")),
        ({"uploadKey": "chat_uploads/not-mine.pdf"}, _context()),
        ({"sourceArtifactId": ASSET_ID}, _context(tenant="tenant-b")),
        ({"sourceArtifactId": ASSET_ID}, _context(user="user-b")),
    ],
)
def test_upload_lookup_is_scoped_to_current_tenant_and_user(args, ctx):
    own_doc = _upload_doc()
    db = FakeDB([own_doc])
    llm = FakeLLM(content=json.dumps(_model_output(), ensure_ascii=False))
    store = FakeBlockStore()

    result = _run(args, ctx, db=db, llm=llm, store=store)

    assert result["success"] is False
    assert result["ok"] is False
    assert result["code"] == "upload_not_found"
    assert "source" not in result
    assert llm.calls == []
    assert store.blocks == []
    assert db.chat_uploads.queries
    for query in db.chat_uploads.queries:
        assert query["main_id"] == ctx.tenant_id
        assert query["user_id"] == ctx.user_id


def test_db_failure_is_reported_without_leaking_details():
    class BrokenUploads:
        async def find_one(self, query, *args, **kwargs):
            raise RuntimeError("mongo down")

    db = SimpleNamespace(chat_uploads=BrokenUploads())
    llm = FakeLLM(content="{}")
    store = FakeBlockStore()

    result = _run({"uploadKey": UPLOAD_KEY}, _context(), db=db, llm=llm, store=store)

    assert result["success"] is False
    assert result["code"] == "upload_lookup_failed"
    assert "mongo down" not in result["message"]
    assert llm.calls == []
    assert store.blocks == []


# ---------------------------------------------------------------------------
# Primary parse status handling (pending -> arm + bounded wait, failed, unsupported, empty)
# ---------------------------------------------------------------------------


def test_pending_parse_arms_shared_pipeline_and_returns_parse_pending(monkeypatch):
    armed = []
    fake_parser = SimpleNamespace(
        is_parse_task_active=lambda key: False,
        is_stale_parsing=lambda doc: False,
        start_parse_task=lambda key, **kwargs: armed.append((key, kwargs)),
    )
    monkeypatch.setattr(ingest, "attachment_parse", fake_parser)
    db = FakeDB([_upload_doc(parse_status="pending", parse_markdown="")])
    llm = FakeLLM(content="{}")
    store = FakeBlockStore()

    result = _run({"uploadKey": UPLOAD_KEY}, _context(), db=db, llm=llm, store=store, wait=0.0)

    assert result["success"] is False
    assert result["ok"] is False
    assert result["code"] == "parse_pending"
    assert result["retryable"] is True
    assert result["parseStatus"] == "pending"
    assert result["source"]["parse_status"] == "pending"
    assert result["source"]["uploadKey"] == UPLOAD_KEY
    assert "解析" in result["message"]
    assert armed == [(UPLOAD_KEY, {"main_id": "tenant-a", "user_id": "user-a"})]
    assert llm.calls == []
    assert store.blocks == []


def test_pending_parse_finishes_within_bounded_wait(monkeypatch):
    fake_parser = SimpleNamespace(
        is_parse_task_active=lambda key: False,
        is_stale_parsing=lambda doc: False,
        start_parse_task=lambda key, **kwargs: None,
    )
    monkeypatch.setattr(ingest, "attachment_parse", fake_parser)
    db = FakeDB([_upload_doc(parse_status="pending", parse_markdown="")])
    sleeps = []

    async def fake_sleep(seconds):
        sleeps.append(seconds)
        db.chat_uploads.docs[0]["parse_status"] = "done"
        db.chat_uploads.docs[0]["parse_markdown"] = "# 云南\nDay 1: arrive in Kunming."

    llm = FakeLLM(content=json.dumps(_model_output(), ensure_ascii=False))
    store = FakeBlockStore()
    result = _run(
        {"uploadKey": UPLOAD_KEY},
        _context(),
        db=db,
        llm=llm,
        store=store,
        wait=2.0,
        sleep=fake_sleep,
    )

    assert result["success"] is True
    assert result["state"] == "pending"
    assert sleeps and sleeps[0] <= ingest.PARSE_POLL_INTERVAL_SECONDS
    assert len(store.blocks) == 1


def test_stale_parsing_row_is_rearmed_and_then_reported_pending(monkeypatch):
    armed = []
    fake_parser = SimpleNamespace(
        is_parse_task_active=lambda key: False,
        is_stale_parsing=lambda doc: True,
        start_parse_task=lambda key, **kwargs: armed.append(key),
    )
    monkeypatch.setattr(ingest, "attachment_parse", fake_parser)
    db = FakeDB([_upload_doc(parse_status="parsing", parse_markdown="")])
    llm = FakeLLM(content="{}")
    store = FakeBlockStore()

    result = _run({"uploadKey": UPLOAD_KEY}, _context(), db=db, llm=llm, store=store, wait=0.0)

    assert result["code"] == "parse_pending"
    assert result["parseStatus"] == "parsing"
    assert armed == [UPLOAD_KEY]
    assert llm.calls == []
    assert store.blocks == []


@pytest.mark.parametrize(
    ("status", "code", "error"),
    [
        ("failed", "parse_failed", "parser exploded"),
        ("unsupported", "parse_unsupported", "unsupported format"),
    ],
)
def test_failed_or_unsupported_parse_returns_clear_error(status, code, error):
    db = FakeDB([_upload_doc(parse_status=status, parse_error=error, parse_markdown="")])
    llm = FakeLLM(content="{}")
    store = FakeBlockStore()

    result = _run({"uploadKey": UPLOAD_KEY}, _context(), db=db, llm=llm, store=store, wait=0.0)

    assert result["success"] is False
    assert result["code"] == code
    assert result["parseStatus"] == status
    assert result["error"] == error
    assert error in result["message"]
    assert result["source"]["parse_status"] == status
    assert llm.calls == []
    assert store.blocks == []


def test_done_parse_with_empty_markdown_returns_parse_empty():
    db = FakeDB([_upload_doc(parse_status="done", parse_markdown="   ", parse_asset_id="parse_asset_1")])
    llm = FakeLLM(content="{}")
    store = FakeBlockStore()

    result = _run({"uploadKey": UPLOAD_KEY}, _context(), db=db, llm=llm, store=store, wait=0.0)

    assert result["success"] is False
    assert result["code"] == "parse_empty"
    assert result["source"]["parseAssetId"] == "parse_asset_1"
    assert llm.calls == []
    assert store.blocks == []


def test_markdown_is_capped_before_the_llm_call():
    long_markdown = "A" * (ingest.MAX_MARKDOWN_CHARS + 100)
    db = FakeDB([_upload_doc(parse_markdown=long_markdown)])
    llm = FakeLLM(content=json.dumps(_model_output(), ensure_ascii=False))
    store = FakeBlockStore()

    result = _run({"uploadKey": UPLOAD_KEY}, _context(), db=db, llm=llm, store=store, wait=0.0)

    assert result["success"] is True
    assert result["warnings"] == ["markdown_truncated"]
    user_payload = json.loads(llm.calls[0][1].content)
    assert user_payload["truncated"] is True
    assert len(user_payload["markdown"]) == ingest.MAX_MARKDOWN_CHARS


# ---------------------------------------------------------------------------
# LLM selection and failure modes
# ---------------------------------------------------------------------------


def test_configured_chat_llm_is_used_with_model_context_and_reset(monkeypatch):
    seen = {}
    fake_llm = FakeLLM(content=json.dumps(_model_output(), ensure_ascii=False))

    async def fake_default_model_config(main_id):
        assert main_id == "tenant-a"
        return {"id": "model-a", "model_name": "fake-chat-model", "capabilities": ["chat"]}

    class SpyLLM:
        async def ainvoke(self, messages):
            seen["configured"] = get_configured_model_context()
            seen["messages"] = messages
            return SimpleNamespace(content=fake_llm.content)

    monkeypatch.setattr(ingest, "get_default_model_config", fake_default_model_config)
    monkeypatch.setattr(ingest, "_build_llm_client", lambda: SpyLLM())
    db = FakeDB([_upload_doc()])
    store = FakeBlockStore()

    result = asyncio.run(
        ingest.extract_itinerary_plan({"uploadKey": UPLOAD_KEY}, _context(), db=db, save_block=store)
    )

    assert result["success"] is True
    assert seen["configured"] == {"id": "model-a", "model_name": "fake-chat-model", "capabilities": ["chat"]}
    assert len(seen["messages"]) == 2
    assert get_configured_model_context() is None
    assert len(store.blocks) == 1


def test_missing_chat_model_returns_chat_model_unavailable(monkeypatch):
    async def no_model(main_id):
        return None

    monkeypatch.setattr(ingest, "get_default_model_config", no_model)

    def no_client():
        raise AssertionError("no LLM client should be built without a configured model")

    monkeypatch.setattr(ingest, "_build_llm_client", no_client)
    db = FakeDB([_upload_doc()])
    store = FakeBlockStore()

    result = asyncio.run(
        ingest.extract_itinerary_plan({"uploadKey": UPLOAD_KEY}, _context(), db=db, save_block=store)
    )

    assert result["success"] is False
    assert result["code"] == "chat_model_unavailable"
    assert result["source"]["parse_status"] == "done"
    assert store.blocks == []


def test_llm_non_json_response_returns_clear_error():
    db = FakeDB([_upload_doc()])
    llm = FakeLLM(content="I am sorry, I cannot extract that.")
    store = FakeBlockStore()

    result = _run({"uploadKey": UPLOAD_KEY}, _context(), db=db, llm=llm, store=store)

    assert result["success"] is False
    assert result["ok"] is False
    assert result["code"] == "llm_invalid_json"
    assert "JSON" in result["message"]
    assert result["source"]["filename"] == FILENAME
    assert store.blocks == []


def test_llm_empty_response_and_json_array_are_invalid_json():
    for raw in ["   ", "[1, 2, 3]"]:
        db = FakeDB([_upload_doc()])
        llm = FakeLLM(content=raw)
        store = FakeBlockStore()

        result = _run({"uploadKey": UPLOAD_KEY}, _context(), db=db, llm=llm, store=store)

        assert result["code"] == "llm_invalid_json"
        assert store.blocks == []


def test_llm_json_without_usable_plan_returns_llm_invalid_plan():
    db = FakeDB([_upload_doc()])
    llm = FakeLLM(content=json.dumps({"trip": {"destination": "云南"}, "plan": {"days": []}}))
    store = FakeBlockStore()

    result = _run({"uploadKey": UPLOAD_KEY}, _context(), db=db, llm=llm, store=store)

    assert result["success"] is False
    assert result["code"] == "llm_invalid_plan"
    assert "plan.days" in result["message"]
    assert store.blocks == []


def test_llm_exception_returns_llm_request_failed():
    db = FakeDB([_upload_doc()])
    llm = FakeLLM(error=RuntimeError("upstream timeout"))
    store = FakeBlockStore()

    result = _run({"uploadKey": UPLOAD_KEY}, _context(), db=db, llm=llm, store=store)

    assert result["success"] is False
    assert result["code"] == "llm_request_failed"
    assert "upstream timeout" in result["message"]
    assert result["source"]["uploadKey"] == UPLOAD_KEY
    assert store.blocks == []


def test_block_store_failure_is_reported_cleanly():
    class BrokenStore:
        async def __call__(self, raw):
            raise RuntimeError("db write failed")

    db = FakeDB([_upload_doc()])
    llm = FakeLLM(content=json.dumps(_model_output(), ensure_ascii=False))

    result = _run({"uploadKey": UPLOAD_KEY}, _context(), db=db, llm=llm, store=BrokenStore())

    assert result["success"] is False
    assert result["code"] == "block_persist_failed"
    assert "db write failed" not in result["message"]
