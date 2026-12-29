"""Runtime guard for key-scoped component:<key> UI capability tokens."""
from __future__ import annotations

import copy
from types import SimpleNamespace

import pytest

from app.business_pack_runtime import guard


class FakeRuns:
    def __init__(self):
        self.docs = {}

    async def find_one(self, query):
        return copy.deepcopy(self.docs.get(query.get("_id")))

    async def update_one(self, query, update, upsert=False):
        key = query.get("_id")
        doc = self.docs.get(key)
        if doc is None and not upsert:
            return
        if doc is None:
            doc = {"_id": key}
        doc.update(copy.deepcopy(update.get("$set", {})))
        self.docs[key] = doc


class FakeDB:
    def __init__(self):
        self.runs = FakeRuns()

    def __getitem__(self, name):
        assert name == guard.RUNS_COLLECTION
        return self.runs


def _context(tool_name: str = "ui_block"):
    return SimpleNamespace(
        tenant_id="t1", user_id="u1", conversation_id="c1",
        tool_name=tool_name, turn_context={},
    )


def _setup(monkeypatch, ui_blocks):
    db = FakeDB()
    meta = {
        "schemaVersion": 1, "packId": "bid-pack", "packVersion": "1.0.0",
        "fingerprint": "fp-bid", "mode": "custom",
        "stages": [
            {"id": "bid", "title": "评标", "role": "评标专家", "tools": ["ui_block", "a2ui", "custom_a"],
             "uiBlocks": list(ui_blocks), "gate": None},
        ],
    }

    async def fake_binding(tenant_id, conversation_id):
        return {"agent_key": "agent-under-test", "agent_version": 1}

    async def fake_load(tenant_id, key):
        return {
            "key": key, "agent_id": "agent-1", "published_version": 1,
            "entry": {"businessPack": copy.deepcopy(meta)},
        }

    async def fake_blocks(conversation_id, **kwargs):
        return []

    monkeypatch.setattr(guard, "get_db", lambda: db)
    monkeypatch.setattr(guard, "conversation_agent", fake_binding)
    monkeypatch.setattr(guard, "load_published_agent", fake_load)
    monkeypatch.setattr(guard.block_hub, "list_blocks", fake_blocks)
    return db


def _component_args(component_id=..., *, payload=...) -> dict:
    block = {"id": "bid-card-1", "type": "component"}
    if payload is not ...:
        block["payload"] = payload
    elif component_id is not ...:
        block["payload"] = {"componentId": component_id}
    return {"op": "upsert", "block": block}


KEYED_UI = ["component:bid-review", "markdown"]


@pytest.mark.anyio
async def test_keyed_component_allows_matching_component_id_for_create_and_update(monkeypatch):
    _setup(monkeypatch, KEYED_UI)
    assert await guard.enforce_capability("ui.block@v1", _component_args("bid-review"), _context()) is None
    update = {"op": "upsert", "blockId": "bid-card-1", "block": {
        "id": "bid-card-1", "type": "component", "payload": {"componentId": "bid-review", "rows": []},
    }}
    assert await guard.enforce_capability("ui.block@v1", update, _context()) is None


@pytest.mark.anyio
async def test_keyed_component_allows_every_declared_key(monkeypatch):
    _setup(monkeypatch, ["component:bid-review", "component:quote-compare"])
    for key in ("bid-review", "quote-compare"):
        assert await guard.enforce_capability("ui.block@v1", _component_args(key), _context()) is None


@pytest.mark.anyio
async def test_keyed_component_rejects_undeclared_component_id_with_clear_error(monkeypatch):
    _setup(monkeypatch, KEYED_UI)
    blocked = await guard.enforce_capability("ui.block@v1", _component_args("other-component"), _context())
    assert blocked["success"] is False and blocked["ok"] is False
    assert blocked["code"] == guard.UI_BLOCKED
    assert blocked["tool"] == "ui_block"
    assert blocked["currentStage"] == {"id": "bid", "title": "评标"}
    assert blocked["allowedUiBlocks"] == KEYED_UI
    assert blocked["allowedComponents"] == ["bid-review"]
    assert blocked["actualComponentId"] == "other-component"
    assert "bid-review" in blocked["message"] and "other-component" in blocked["message"]
    assert "componentId" in blocked["message"]


@pytest.mark.anyio
async def test_keyed_component_rejects_missing_or_non_string_component_id(monkeypatch):
    _setup(monkeypatch, KEYED_UI)
    cases = [
        {"id": "bid-card-1", "type": "component"},
        {"id": "bid-card-1", "type": "component", "payload": {}},
        {"id": "bid-card-1", "type": "component", "payload": {"componentId": ""}},
        {"id": "bid-card-1", "type": "component", "payload": {"componentId": "   "}},
        {"id": "bid-card-1", "type": "component", "payload": {"componentId": None}},
        {"id": "bid-card-1", "type": "component", "payload": {"componentId": 123}},
        {"id": "bid-card-1", "type": "component", "payload": None},
        {"id": "bid-card-1", "type": "component", "payload": "not-an-object"},
    ]
    for block in cases:
        blocked = await guard.enforce_capability("ui.block@v1", {"op": "upsert", "block": block}, _context())
        assert blocked is not None, block
        assert blocked["code"] == guard.UI_BLOCKED, block
        assert blocked["actualComponentId"] == "", block
        assert "bid-review" in blocked["message"] and "componentId" in blocked["message"], block


@pytest.mark.anyio
async def test_bare_component_token_keeps_legacy_unrestricted_behavior(monkeypatch):
    _setup(monkeypatch, ["component", "markdown"])
    assert await guard.enforce_capability("ui.block@v1", _component_args("any-component"), _context()) is None
    assert await guard.enforce_capability("ui.block@v1", _component_args(...), _context()) is None


@pytest.mark.anyio
async def test_bare_component_token_plus_keyed_tokens_keeps_legacy_behavior(monkeypatch):
    _setup(monkeypatch, ["component", "component:bid-review"])
    assert await guard.enforce_capability("ui.block@v1", _component_args("anything"), _context()) is None
    assert await guard.enforce_capability("ui.block@v1", _component_args(...), _context()) is None


@pytest.mark.anyio
async def test_stage_without_any_component_token_still_blocks_component_blocks(monkeypatch):
    _setup(monkeypatch, ["markdown"])
    blocked = await guard.enforce_capability("ui.block@v1", _component_args("bid-review"), _context())
    assert blocked["code"] == guard.UI_BLOCKED
    assert "不允许渲染标准块 component" in blocked["message"]
    assert "allowedComponents" not in blocked
    assert await guard.enforce_capability("ui.block@v1", {"block": {"type": "markdown"}}, _context()) is None


@pytest.mark.anyio
async def test_non_component_ui_blocks_are_unaffected_by_keyed_tokens(monkeypatch):
    _setup(monkeypatch, KEYED_UI)
    assert await guard.enforce_capability("ui.block@v1", {"block": {"type": "markdown"}}, _context()) is None
    blocked = await guard.enforce_capability("ui.block@v1", {"block": {"type": "table"}}, _context())
    assert blocked["code"] == guard.UI_BLOCKED
    assert "标准块 table" in blocked["message"]
    assert "componentId" not in blocked["message"]


@pytest.mark.anyio
async def test_keyed_component_requires_key_when_no_other_block_type_declared(monkeypatch):
    _setup(monkeypatch, ["component:bid-review"])
    assert await guard.enforce_capability("ui.block@v1", _component_args("bid-review"), _context()) is None
    blocked = await guard.enforce_capability("ui.block@v1", _component_args("other"), _context())
    assert blocked["code"] == guard.UI_BLOCKED
    blocked = await guard.enforce_capability("ui.block@v1", {"block": {"type": "markdown"}}, _context())
    assert blocked["code"] == guard.UI_BLOCKED and "标准块 markdown" in blocked["message"]


@pytest.mark.anyio
async def test_malformed_arguments_fail_closed_instead_of_crashing(monkeypatch):
    _setup(monkeypatch, KEYED_UI)
    for raw in (None, [], ["block"], "truncated", 42, True):
        blocked = await guard.enforce_capability("ui.block@v1", raw, _context())
        assert blocked is not None, raw
        assert blocked["code"] == guard.UI_BLOCKED, raw
        assert "bid-review" in blocked["message"] and "componentId" in blocked["message"], raw
    for args in ({}, {"block": None}, {"block": "truncated"}, {"block": []}, {"op": "upsert"}):
        blocked = await guard.enforce_capability("ui.block@v1", args, _context())
        assert blocked is not None, args
        assert blocked["code"] == guard.UI_BLOCKED, args
        assert "bid-review" in blocked["message"], args


@pytest.mark.anyio
async def test_remove_op_is_not_subject_to_component_key_check(monkeypatch):
    _setup(monkeypatch, KEYED_UI)
    assert await guard.enforce_capability("ui.block@v1", {"op": "remove", "blockId": "bid-card-1"}, _context()) is None
    other = {"op": "remove", "blockId": "bid-card-2", "block": {"type": "component", "payload": {"componentId": "other"}}}
    assert await guard.enforce_capability("ui.block@v1", other, _context()) is None


@pytest.mark.anyio
async def test_a2ui_gate_still_requires_its_own_token(monkeypatch):
    _setup(monkeypatch, KEYED_UI)
    blocked = await guard.enforce_capability("a2ui@v1", {}, _context("a2ui"))
    assert blocked["code"] == guard.UI_BLOCKED and "A2UI" in blocked["message"]
    _setup(monkeypatch, ["a2ui", "component:bid-review"])
    assert await guard.enforce_capability("a2ui@v1", {}, _context("a2ui")) is None

