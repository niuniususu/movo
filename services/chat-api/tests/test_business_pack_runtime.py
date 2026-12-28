"""Runtime business-pack stage guard, gates, custom mode and service integration."""
from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.business_pack_runtime import guard


def _stamp(seconds: float = 0) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()


def _context(tool_name: str, **overrides):
    base = dict(tenant_id="t1", user_id="u1", conversation_id="c1", tool_name=tool_name, turn_context={})
    base.update(overrides)
    return SimpleNamespace(**base)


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


def _stage(stage_id, title, tools, blocks, gate=None, role="", base_agent=""):
    return {
        "id": stage_id,
        "title": title,
        "role": role,
        "baseAgent": base_agent,
        "tools": tools,
        "uiBlocks": blocks,
        "gate": gate,
    }


IMAGE_META = {
    "schemaVersion": 1, "packId": "image-design", "packVersion": "1.0.0", "fingerprint": "fp-image",
    "mode": "composed",
    "stages": [
        _stage("prepare-brief", "准备设计配置", ["image_design_prepare"], ["config-drawer"], {
            "type": "block-submitted", "blockType": "config-drawer", "actionKeys": ["submit"], "description": "wait",
        }, role="需求官", base_agent="intake"),
        _stage("generate-image", "生成", ["image_design_generate"], ["image"], role="视觉官", base_agent="visual"),
    ],
}

ROADBOOK_META = {
    "schemaVersion": 1, "packId": "travel-roadbook", "packVersion": "1.0.0", "fingerprint": "fp-roadbook",
    "mode": "composed",
    "stages": [
        _stage("plan-itinerary", "确认行程", ["ui_block", "roadbook_extract_plan"], ["task", "config-drawer", "itinerary-plan"], {
            "type": "block-submitted", "blockType": "itinerary-plan", "actionKeys": ["confirm"], "description": "confirm only",
        }, role="规划官", base_agent="planner"),
        _stage("generate-roadbook", "生成路书", ["ui_block", "roadbook_generate"], ["artifact"], role="文档官", base_agent="document"),
    ],
}

CUSTOM_META = {
    "schemaVersion": 1, "packId": "legal-review", "packVersion": "1.0.0", "fingerprint": "fp-custom",
    "mode": "custom",
    "stages": [
        _stage("legal-review", "法务审阅", ["custom_a"], ["checklist", "confirm"], {
            "type": "block-submitted", "blockType": "confirm", "actionKeys": ["confirm"], "description": "wait",
        }, role="法务审阅官"),
        _stage("deliver", "交付", ["custom_b"], ["artifact"], role="交付专员"),
    ],
}


def _setup(monkeypatch, meta=IMAGE_META):
    db = FakeDB()
    state = {"blocks": [], "binding_fails": False}

    async def fake_binding(tenant_id, conversation_id):
        if state["binding_fails"]:
            raise RuntimeError("no database")
        return {"agent_key": "agent-under-test", "agent_version": 1}

    async def fake_load(tenant_id, key):
        return {
            "key": key, "agent_id": "agent-1", "published_version": 1,
            "entry": {"businessPack": copy.deepcopy(meta)} if meta is not None else {},
        }

    async def fake_blocks(conversation_id, **kwargs):
        return copy.deepcopy(state["blocks"])

    monkeypatch.setattr(guard, "get_db", lambda: db)
    monkeypatch.setattr(guard, "conversation_agent", fake_binding)
    monkeypatch.setattr(guard, "load_published_agent", fake_load)
    monkeypatch.setattr(guard.block_hub, "list_blocks", fake_blocks)
    return db, state


def _submitted_block(block_id, block_type, action_key, submitted_at):
    return {
        "id": block_id, "type": block_type, "state": "submitted", "updatedAt": submitted_at,
        "response": {"actionKey": action_key, "values": {}, "submittedAt": submitted_at},
    }


@pytest.mark.anyio
async def test_pack_stage_allows_only_current_tools_and_advances_after_gate(monkeypatch):
    db, state = _setup(monkeypatch)
    ctx = _context("image_design_prepare")
    assert await guard.enforce_capability("image_design.prepare@v1", {}, ctx) is None
    assert len(db.runs.docs) == 1
    run = next(iter(db.runs.docs.values()))
    assert run["packId"] == "image-design" and run["currentStageIndex"] == 0

    blocked = await guard.enforce_capability("image_design.generate@v1", {}, _context("image_design_generate"))
    assert blocked["success"] is False and blocked["code"] == guard.STAGE_BLOCKED
    assert blocked["allowedTools"] == ["image_design_prepare"]
    assert blocked["currentStage"]["id"] == "prepare-brief"

    state["blocks"] = [_submitted_block("drawer-1", "config-drawer", "submit", _stamp(2))]
    assert await guard.enforce_capability("image_design.generate@v1", {}, _context("image_design_generate")) is None
    run = next(iter(db.runs.docs.values()))
    assert run["currentStageIndex"] == 1
    assert run["completedStages"][0]["blockId"] == "drawer-1"
    assert run["completedStages"][0]["actionKey"] == "submit"
    back = await guard.enforce_capability("image_design.prepare@v1", {}, _context("image_design_prepare"))
    assert back["code"] == guard.STAGE_BLOCKED and back["currentStage"]["id"] == "generate-image"

    status = await guard.status_snapshot(_context("business_pack_status"))
    assert status["success"] is True and status["stageIndex"] == 1
    # Runtime status is model-facing: authoring concepts stay out of it.
    assert "mode" not in status and "packId" not in status and "baseAgent" not in status["currentStage"]
    assert status["completedStages"][0]["blockId"] == "drawer-1"

    state["blocks"] = []  # previous confirmation belongs to the old run
    restarted = await guard.restart_run(_context("business_pack_restart"))
    assert restarted["success"] is True and restarted["restarted"] is True
    assert restarted["stageIndex"] == 0 and restarted["completedStages"] == []
    run = next(iter(db.runs.docs.values()))
    assert run["restartCount"] == 1 and run["currentStageIndex"] == 0
    assert await guard.enforce_capability("image_design.prepare@v1", {}, _context("image_design_prepare")) is None


@pytest.mark.anyio
async def test_gate_requires_allowed_action_key_and_submission_after_stage_start(monkeypatch):
    db, state = _setup(monkeypatch, ROADBOOK_META)
    assert await guard.enforce_capability("ui.block@v1", {"block": {"type": "task"}}, _context("ui_block")) is None

    state["blocks"] = [
        _submitted_block("revise-1", "itinerary-plan", "revise", _stamp(2)),
        _submitted_block("wrong-action", "itinerary-plan", "submit", _stamp(2)),
        {"id": "pending", "type": "itinerary-plan", "state": "pending", "updatedAt": _stamp(2)},
        _submitted_block("old-confirm", "itinerary-plan", "confirm", _stamp(-30)),
    ]
    status = await guard.status_snapshot(_context("business_pack_status"))
    assert status["stageIndex"] == 0 and status["completedStages"] == []
    run = next(iter(db.runs.docs.values()))
    assert run["currentStageIndex"] == 0

    state["blocks"].append(_submitted_block("confirm-1", "itinerary-plan", "confirm", _stamp(2)))
    status = await guard.status_snapshot(_context("business_pack_status"))
    assert status["stageIndex"] == 1
    assert status["completedStages"][0]["stageId"] == "plan-itinerary"
    assert status["completedStages"][0]["blockId"] == "confirm-1"


@pytest.mark.anyio
async def test_ui_block_type_must_belong_to_current_stage(monkeypatch):
    db, state = _setup(monkeypatch, ROADBOOK_META)
    blocked = await guard.enforce_capability("ui.block@v1", {"block": {"type": "image"}}, _context("ui_block"))
    assert blocked["code"] == guard.UI_BLOCKED
    assert blocked["currentStage"]["id"] == "plan-itinerary"
    assert blocked["allowedUiBlocks"] == ["task", "config-drawer", "itinerary-plan"]
    assert await guard.enforce_capability("ui.block@v1", {"block": {"type": "config-drawer"}}, _context("ui_block")) is None

    state["blocks"] = [_submitted_block("confirm-1", "itinerary-plan", "confirm", _stamp(2))]
    assert await guard.enforce_capability("ui.block@v1", {"block": {"type": "artifact"}}, _context("ui_block")) is None
    after = await guard.enforce_capability("ui.block@v1", {"block": {"type": "config-drawer"}}, _context("ui_block"))
    assert after["code"] == guard.UI_BLOCKED and after["currentStage"]["id"] == "generate-roadbook"
    assert after["allowedUiBlocks"] == ["artifact"]


@pytest.mark.anyio
async def test_fully_custom_pack_runtime_enforces_its_own_roles_tools_and_gate(monkeypatch):
    db, state = _setup(monkeypatch, CUSTOM_META)
    assert db.runs.docs == {}
    blocked = await guard.enforce_capability("custom.b@v1", {}, _context("custom_b"))
    assert blocked["code"] == guard.STAGE_BLOCKED and blocked["currentStage"]["id"] == "legal-review"
    assert blocked["allowedTools"] == ["custom_a"]
    assert await guard.enforce_capability("custom.a@v1", {}, _context("custom_a")) is None
    run = next(iter(db.runs.docs.values()))
    assert run["mode"] == "custom" and run["currentStageIndex"] == 0
    state["blocks"] = [_submitted_block("confirm-1", "confirm", "confirm", _stamp(2))]
    assert await guard.enforce_capability("custom.b@v1", {}, _context("custom_b")) is None
    run = next(iter(db.runs.docs.values()))
    assert run["currentStageIndex"] == 1 and run["completedStages"][0]["stageId"] == "legal-review"
    status = await guard.status_snapshot(_context("business_pack_status"))
    assert "mode" not in status and status["currentStage"]["role"] == "交付专员"


@pytest.mark.anyio
async def test_normal_agents_noop_and_fingerprint_change_resets_run(monkeypatch):
    db, state = _setup(monkeypatch, None)
    assert await guard.enforce_capability("image_design.prepare@v1", {}, _context("image_design_prepare")) is None
    assert db.runs.docs == {}

    db, state = _setup(monkeypatch, IMAGE_META)
    assert await guard.enforce_capability("image_design.prepare@v1", {}, _context("image_design_prepare")) is None
    run_key = next(iter(db.runs.docs))
    db.runs.docs[run_key]["currentStageIndex"] = 1
    db.runs.docs[run_key]["fingerprint"] = "old-fp"
    state["blocks"] = []
    assert await guard.enforce_capability("image_design.prepare@v1", {}, _context("image_design_prepare")) is None
    run = db.runs.docs[run_key]
    assert run["fingerprint"] == "fp-image" and run["currentStageIndex"] == 0


@pytest.mark.anyio
async def test_initial_binding_lookup_failure_is_backward_compatible_noop(monkeypatch):
    db, state = _setup(monkeypatch)
    state["binding_fails"] = True
    assert await guard.enforce_capability("image_design.prepare@v1", {}, _context("image_design_prepare")) is None
    assert db.runs.docs == {}
