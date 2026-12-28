"""Generic base-agent runtime tools: schema intake, criteria reviewer, offer comparison."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from app.enterprise_capabilities import base_agent_llm
from app.enterprise_capabilities.intake import intake_extract_brief
from app.enterprise_capabilities.reviewer import review_check
from app.enterprise_capabilities.trade import trade_compare_offers


class FakeLLM:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    async def ainvoke(self, messages):
        self.calls.append(messages)
        return SimpleNamespace(content=json.dumps(self.payload, ensure_ascii=False))


def _ctx():
    return SimpleNamespace(
        tenant_id="t1", user_id="u1", conversation_id="c1",
        tool_name="", model_instance_id="", turn_context={},
    )


SCHEMA = {
    "fields": [
        {"name": "title", "label": "标题", "type": "text", "required": True},
        {"name": "budget", "label": "预算", "type": "number", "required": True},
        {"name": "notes", "label": "补充", "type": "textarea"},
        {"name": "urgent", "label": "加急", "type": "checkbox"},
    ]
}


async def _no_model(context):
    return None


@pytest.mark.anyio
async def test_intake_schema_llm_fill_explicit_wins_and_normalizes_types():
    llm = FakeLLM({"fields": {
        "title": "模型标题", "budget": "约 2,500.5 元", "notes": ["要点一", "要点二"], "urgent": "是", "unknown": "x",
    }})
    result = await intake_extract_brief({
        "schema": SCHEMA,
        "request": "做一个春季活动页面，预算 3000，加急",
        "fields": {"title": "用户标题"},
    }, _ctx(), llm=llm)
    assert result["success"] is True
    assert result["schemaVersion"] == "intake.v1"
    assert result["extraction"]["mode"] == "llm"
    assert result["fields"] == {
        "title": "用户标题", "budget": 2500.5, "notes": "要点一，要点二", "urgent": True,
    }
    assert result["missingRequired"] == []
    assert result["complete"] is True
    assert "budget" in llm.calls[0][1].content


@pytest.mark.anyio
async def test_intake_without_model_degrades_to_explicit_fields_and_missing(monkeypatch):
    monkeypatch.setattr(base_agent_llm, "_resolve_model_config", _no_model)
    result = await intake_extract_brief({"schema": SCHEMA, "request": "预算 3000，加急"}, _ctx())
    assert result["success"] is True
    assert result["extraction"]["mode"] == "explicit"
    assert result["fields"] == {"title": "", "budget": ""}
    assert {item["name"] for item in result["missingRequired"]} == {"title", "budget"}
    assert result["complete"] is False
    assert any("模型" in warning for warning in result["warnings"])


@pytest.mark.anyio
async def test_intake_reads_owned_document_material_and_ignores_unknown_fields(monkeypatch):
    from app.enterprise_capabilities.image_design import sources

    async def fake_resolve(arguments, context, **kwargs):
        assert arguments["uploadKey"] == "owned-upload"
        return {
            "markdown": "项目名：春日市集；预算：5000",
            "source": {"kind": "document", "label": "plan.md", "filename": "plan.md"},
        }, None

    monkeypatch.setattr(sources, "resolve_document_source", fake_resolve)
    llm = FakeLLM({"fields": {"title": "春日市集", "budget": 5000, "notes": "来自文档"}})
    result = await intake_extract_brief({
        "schema": SCHEMA, "uploadKey": "owned-upload", "fields": {"not_in_schema": "x"},
    }, _ctx(), llm=llm)
    assert result["fields"]["title"] == "春日市集"
    assert result["fields"]["budget"] == 5000
    assert any(source["kind"] == "document" for source in result["sources"])
    assert any("not_in_schema" in warning for warning in result["warnings"])


@pytest.mark.anyio
async def test_intake_rejects_empty_schema_and_reports_source_errors(monkeypatch):
    bad = await intake_extract_brief({"schema": {"fields": []}}, _ctx())
    assert bad["success"] is False and bad["code"] == "invalid_schema"

    from app.enterprise_capabilities.image_design import sources

    async def fail_resolve(arguments, context, **kwargs):
        return None, {"code": "parse_pending", "message": "still parsing", "retryable": True}

    monkeypatch.setattr(sources, "resolve_document_source", fail_resolve)
    failed = await intake_extract_brief({"schema": SCHEMA, "uploadKey": "u1"}, _ctx())
    assert failed["success"] is False and failed["code"] == "parse_pending" and failed["retryable"] is True


@pytest.mark.anyio
async def test_reviewer_fails_required_with_fabricated_evidence_stripped():
    llm = FakeLLM({"summary": "存在缺口", "items": [
        {"id": "complete", "status": "pass", "reason": "包含预算", "evidence": "预算：3000"},
        {"id": "source", "status": "fail", "reason": "没有来源", "evidence": "这行不在原文"},
        {"id": "optional", "status": "warn", "reason": "可选提醒", "evidence": ""},
    ]})
    result = await review_check({
        "content": "活动方案：预算：3000。",
        "criteria": [
            {"id": "complete", "label": "包含预算"},
            {"id": "source", "label": "标注来源"},
            {"id": "optional", "label": "语气", "required": False},
        ],
    }, _ctx(), llm=llm)
    assert result["success"] is True
    assert result["verdict"] == "fail" and result["passed"] is False
    assert [item["id"] for item in result["blocking"]] == ["source"]
    by_id = {item["id"]: item for item in result["items"]}
    assert by_id["complete"]["evidence"] == "预算：3000"
    assert by_id["source"]["evidence"] == ""
    assert any(item["id"] == "optional" for item in result["warnings"])


@pytest.mark.anyio
async def test_reviewer_warn_missing_item_and_unavailable_model_never_pass():
    llm = FakeLLM({"items": [{"id": "tone", "status": "warn", "reason": "略显生硬"}]})
    result = await review_check({
        "content": "一份草稿", "criteria": [{"id": "tone", "label": "语气"}, {"id": "accuracy", "label": "准确"}],
    }, _ctx(), llm=llm)
    assert result["verdict"] == "needs_review" and result["passed"] is False
    assert {item["status"] for item in result["items"]} == {"warn", "unknown"}
    assert result["blocking"] == []

    monkeypatch = pytest.MonkeyPatch()
    try:
        monkeypatch.setattr(base_agent_llm, "_resolve_model_config", _no_model)
        degraded = await review_check({"content": "草稿", "criteria": ["完整"]}, _ctx())
    finally:
        monkeypatch.undo()
    assert degraded["verdict"] == "needs_review" and degraded["degraded"] is True
    assert degraded["items"][0]["status"] == "unknown"
    assert any("不代表通过" in note for note in degraded["notes"])


@pytest.mark.anyio
async def test_trade_selects_cheapest_available_offer_within_budget_and_flags_gaps():
    result = await trade_compare_offers({"offers": [
        {"id": "cheap_unavailable", "supplier": "A", "title": "酒店 A", "category": "hotel", "amount": 500, "currency": "CNY", "availability": "unavailable"},
        {"id": "expired", "supplier": "B", "title": "酒店 B", "category": "hotel", "amount": 600, "currency": "CNY", "availability": "available", "validUntil": "2020-01-01T00:00:00Z"},
        {"id": "over_budget", "supplier": "C", "title": "酒店 C", "category": "hotel", "amount": 900, "currency": "CNY", "availability": "available", "quantity": 2},
        {"id": "best", "supplier": "D", "title": "酒店 D", "category": "hotel", "amount": 900, "currency": "CNY", "availability": "available", "quantity": 1},
        {"id": "usd", "supplier": "E", "title": "酒店 E", "category": "hotel", "amount": 100, "currency": "USD", "availability": "available"},
    ], "requirements": [
        {"id": "stay", "label": "两晚住宿", "category": "hotel", "currency": "CNY", "maxTotal": 1000},
        {"id": "flight", "label": "机票", "category": "flight", "currency": "CNY"},
    ]}, _ctx())
    assert result["success"] is True and result["liveQueried"] is False and result["orderPlaced"] is False
    by_req = {choice["requirementId"]: choice for choice in result["choices"]}
    assert by_req["stay"]["offerId"] == "best"
    assert by_req["stay"]["rankedOfferIds"] == ["best"]
    assert result["pendingRequirementIds"] == ["flight"]
    assert any(action["action"] == "collect_more_offers" for action in result["pendingActions"])
    assert any("过期" in warning for warning in result["warnings"])
    assert all(offer["id"] != "expired" for offer in result["offers"] if offer["eligible"])


@pytest.mark.anyio
async def test_trade_groups_without_requirements_and_rejects_invalid_input():
    grouped = await trade_compare_offers({"offers": [
        {"id": "o1", "supplier": "S1", "title": "A", "category": "venue", "amount": 100, "availability": "in_stock"},
        {"id": "o2", "supplier": "S2", "title": "B", "category": "venue", "amount": 80, "availability": "available"},
    ]}, _ctx())
    assert len(grouped["choices"]) == 1 and grouped["choices"][0]["offerId"] == "o2"
    assert grouped["choices"][0]["total"] == 80
    bad = await trade_compare_offers({"offers": [{"amount": "nan"}]}, _ctx())
    assert bad["success"] is False and bad["code"] == "no_valid_offers"
