"""Business pack compiler and admin preview APIs."""
from __future__ import annotations

import copy

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api.routes import business_agents, business_packs
from app.business_packs import (
    PackCompileError,
    compile_pack,
    get_base_agent,
    get_pack,
    list_base_agents,
    list_packs,
)
from app.business_packs.models import STANDARD_BLOCKS, BusinessPackSpec
from app.business_packs import registry as base_agent_registry


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(business_packs.router, prefix="/api/business-packs")
    app.dependency_overrides[business_packs.get_current_admin_user] = lambda: {"main_id": "tenant-a", "username": "admin"}
    return TestClient(app)


def _minimal_pack(**overrides):
    pack = {
        "schemaVersion": 1,
        "id": "sample-business",
        "name": "Sample Business",
        "version": "1.0.0",
        "description": "A minimal reference pack.",
        "agentKey": "sample-agent",
        "agentName": "Sample Agent",
        "agentDescription": "Minimal agent.",
        "stages": [
            {
                "id": "confirm-brief",
                "title": "Confirm brief",
                "baseAgent": "intake",
                "goal": "Confirm the brief with a standard drawer.",
                "tools": ["ui_block"],
                "uiBlocks": ["config-drawer"],
                "gate": {"blockType": "config-drawer", "actionKeys": ["submit"], "description": "Wait for submit."},
                "instructions": "Render a config-drawer from the supplied brief.",
            }
        ],
        "constraints": ["Do not invent facts."],
    }
    pack.update(overrides)
    return pack


def test_base_agent_catalog_is_domain_agnostic_and_uses_only_standard_blocks():
    agents = list_base_agents()
    assert [item.id for item in agents] == ["intake", "visual", "planner", "research", "document", "reviewer", "trade"]
    names = [item.name for item in agents]
    assert all(name not in ("旅游", "餐饮", "科技", "路演") for name in names)
    standard = set(STANDARD_BLOCKS)
    for agent in agents:
        assert agent.version == "1.0.0"
        assert agent.responsibility and agent.instructions
        assert agent.inputContract.get("type") == "object"
        assert agent.outputContract.get("type") == "object"
        assert set(agent.uiBlocks).issubset(standard), agent.id
        assert "ui_block" in agent.tools
        assert get_base_agent(agent.id) is agent
    visual = get_base_agent("visual")
    assert {"image_design_prepare", "image_design_generate"}.issubset(visual.tools)
    assert "itinerary-plan" in get_base_agent("planner").uiBlocks
    assert "external_search" in get_base_agent("research").tools
    assert "artifact_export" in get_base_agent("document").tools
    assert "intake_extract_brief" in get_base_agent("intake").tools
    assert "review_check" in get_base_agent("reviewer").tools
    assert "trade_compare_offers" in get_base_agent("trade").tools
    assert get_base_agent("unknown") is None


def test_builtin_packs_compile_to_create_payload_ready_agents_without_warnings():
    packs = list_packs()
    assert [pack.id for pack in packs] == ["image-design", "research-brief", "travel-roadbook"]
    for pack in packs:
        compiled = compile_pack(pack)
        assert compiled["warnings"] == [], (pack.id, compiled["warnings"])
        if pack.mode == "composed":
            assert compiled["baseAgents"]
        else:
            assert compiled["baseAgents"] == []
        agent = compiled["agent"]
        assert agent["key"] == pack.agentKey
        assert agent["name"] == pack.agentName
        assert agent["pages"] == [] and agent["flows"] == [] and agent["uiBindings"] == []
        assert agent["entry"]["businessPack"]["schemaVersion"] == 1
        assert agent["entry"]["businessPack"]["packId"] == pack.id
        assert agent["entry"]["businessPack"]["fingerprint"] == compiled["fingerprint"]
        assert [stage["id"] for stage in agent["entry"]["businessPack"]["stages"]] == [stage["id"] for stage in compiled["ui"]["stages"]]
        assert agent["toolAllowlist"]
        assert len(agent["instructions"]) <= 20000
        assert "## 统一交互规范" in agent["instructions"]
        # Runtime prompt: one business sub-agent with its own stages. Authoring
        # concepts (base agents / business packs) must not leak into it.
        assert "基础 Agent" not in agent["instructions"]
        assert "业务包" not in agent["instructions"]
        assert "## 工作流程" in agent["instructions"]
        assert "不要编造" in agent["instructions"]
        assert "全局验收" in agent["instructions"]
        # Generated output is accepted by the existing business-agent create model.
        validated = business_agents.BusinessAgentPayload(**agent)
        assert validated.key == agent["key"]
        assert validated.toolAllowlist == agent["toolAllowlist"]
        # Determinism and idempotency preview.
        assert compile_pack(pack)["fingerprint"] == compiled["fingerprint"]
        assert compile_pack(pack)["agent"]["instructions"] == agent["instructions"]


def test_image_design_pack_composes_intake_and_visual_with_precise_stage_tools():
    pack = get_pack("image-design")
    assert pack is not None
    compiled = compile_pack(pack)
    assert compiled["baseAgents"] == [
        {"id": "intake", "name": "需求官", "version": "1.1.0"},
        {"id": "visual", "name": "视觉官", "version": "1.1.0"},
    ]
    assert compiled["agent"]["toolAllowlist"] == ["image_design_prepare", "image_design_generate", "business_pack_status", "business_pack_restart", "business_pack_confirm", "business_pack_update_block"]
    assert compiled["ui"]["standardBlocks"] == ["config-drawer", "image"]
    stages = {stage["id"]: stage for stage in compiled["ui"]["stages"]}
    assert stages["prepare-brief"]["tools"] == ["image_design_prepare"]
    assert stages["prepare-brief"]["uiBlocks"] == ["config-drawer"]
    assert stages["prepare-brief"]["gate"]["actionKeys"] == ["submit"]
    assert stages["generate-image"]["tools"] == ["image_design_generate"]
    assert stages["generate-image"]["uiBlocks"] == ["image"]
    assert [gate["stageId"] for gate in compiled["ui"]["gates"]] == ["prepare-brief"]
    text = compiled["agent"]["instructions"]
    assert "阶段 1 · 收集需求并确认设计配置" in text
    assert "阶段 2 · 按已确认需求生成图片" in text
    assert "image_design_prepare" in text and "image_design_generate" in text
    assert "actionKey=submit" in text
    assert "tourist" not in text.lower()


def test_roadbook_pack_reuses_planner_and_document_with_confirmation_gate():
    pack = get_pack("travel-roadbook")
    assert pack is not None
    compiled = compile_pack(pack, sub_agents={"web-scout": {"key": "web-scout", "name": "web-scout", "description": "research"}})
    assert [item["id"] for item in compiled["baseAgents"]] == ["planner", "document"]
    assert compiled["agent"]["toolAllowlist"] == ["ui_block", "roadbook_extract_plan", "delegate_to_web_scout", "roadbook_generate", "roadbook_fulfillment", "business_pack_status", "business_pack_restart", "business_pack_confirm", "business_pack_update_block"]
    stages = {stage["id"]: stage for stage in compiled["ui"]["stages"]}
    assert stages["plan-itinerary"]["gate"]["blockType"] == "itinerary-plan"
    assert stages["plan-itinerary"]["gate"]["actionKeys"] == ["confirm"]
    assert "revise" in compiled["agent"]["instructions"]
    assert "mock" in compiled["agent"]["instructions"]
    assert "不执行真实供应商下单" in compiled["agent"]["instructions"]
    assert "artifact" in compiled["ui"]["standardBlocks"]
    assert "roadbook_generate" in compiled["agent"]["instructions"]
    assert "travel_save_roadbook" not in compiled["agent"]["toolAllowlist"]


def test_builtin_custom_research_brief_pack_runs_without_any_base_agent():
    pack = get_pack("research-brief")
    assert pack is not None and pack.mode == "custom"
    compiled = compile_pack(pack)
    assert compiled["baseAgents"] == [] and compiled["warnings"] == []
    agent = compiled["agent"]
    assert agent["key"] == "research-brief-agent"
    assert agent["toolAllowlist"] == [
        "ui_block", "external_search", "web_collect", "report_start", "report_section", "report_finish",
        "business_pack_status", "business_pack_restart", "business_pack_confirm", "business_pack_update_block",
    ]
    stages = compiled["ui"]["stages"]
    assert [stage["role"] for stage in stages] == ["调研策划", "调研撰稿", "报告交付"]
    assert all(stage["baseAgent"] == "" for stage in stages)
    assert stages[0]["gate"]["blockType"] == "config-drawer"
    assert stages[1]["gate"]["blockType"] == "confirm"
    assert "基础 Agent" not in agent["instructions"] and "## 工作流程" in agent["instructions"]
    assert agent["entry"]["businessPack"]["mode"] == "custom"
    validated = business_agents.BusinessAgentPayload(**agent)
    assert validated.entry["businessPack"]["packId"] == "research-brief"


def test_stage_tools_override_base_defaults_and_unknown_tools_warn_only():
    pack = _minimal_pack(stages=[
        {
            "id": "prepare", "title": "Prepare", "baseAgent": "intake", "goal": "Prepare.",
            "tools": ["custom_tool"], "uiBlocks": ["config-drawer"],
            "gate": {"blockType": "config-drawer", "actionKeys": ["submit"]},
        },
        {
            "id": "produce", "title": "Produce", "baseAgent": "visual", "goal": "Produce.",
            "uiBlocks": ["image"],
        },
    ])
    compiled = compile_pack(pack)
    # Stage 1 overrides intake defaults; stage 2 inherits visual's defaults.
    assert compiled["ui"]["stages"][0]["tools"] == ["custom_tool"]
    assert compiled["ui"]["stages"][1]["tools"] == ["ui_block", "image_design_prepare", "image_design_generate"]
    assert compiled["agent"]["toolAllowlist"] == ["custom_tool", "ui_block", "image_design_prepare", "image_design_generate", "business_pack_status", "business_pack_restart", "business_pack_confirm", "business_pack_update_block"]
    assert any("custom_tool" in warning for warning in compiled["warnings"])
    assert "本阶段唯一允许的工具" in compiled["agent"]["instructions"]


def test_compile_errors_unknown_base_unknown_block_and_gate_outside_stage_ui():
    unknown_base = _minimal_pack(stages=[{
        "id": "bad", "title": "Bad", "baseAgent": "does-not-exist", "goal": "x",
    }])
    with pytest.raises(PackCompileError) as error:
        compile_pack(unknown_base)
    assert any("unknown baseAgent" in message for message in error.value.errors)

    wrong_block = _minimal_pack(stages=[{
        "id": "bad", "title": "Bad", "baseAgent": "intake", "goal": "x",
        "uiBlocks": ["image"],
    }])
    with pytest.raises(PackCompileError) as error:
        compile_pack(wrong_block)
    assert any("not allowed for base agent" in message for message in error.value.errors)

    unknown_block = _minimal_pack(stages=[{
        "id": "bad", "title": "Bad", "baseAgent": "intake", "goal": "x",
        "uiBlocks": ["not-a-standard-block"],
    }])
    with pytest.raises(PackCompileError) as error:
        compile_pack(unknown_block)
    assert any("unknown standard block" in message for message in error.value.errors)

    bad_gate = _minimal_pack(stages=[{
        "id": "bad", "title": "Bad", "baseAgent": "intake", "goal": "x",
        "uiBlocks": ["config-drawer"],
        "gate": {"blockType": "confirm"},
    }])
    with pytest.raises(PackCompileError) as error:
        compile_pack(bad_gate)
    assert any("gate block 'confirm' is not in the stage uiBlocks" in message for message in error.value.errors)


def test_pack_model_rejects_duplicate_stages_unknown_fields_and_bad_versions():
    duplicate = _minimal_pack()
    duplicate["stages"].append(copy.deepcopy(duplicate["stages"][0]))
    with pytest.raises(ValidationError):
        BusinessPackSpec.model_validate(duplicate)

    with pytest.raises(ValidationError):
        BusinessPackSpec.model_validate({**_minimal_pack(), "surprise": True})

    with pytest.raises(ValidationError):
        BusinessPackSpec.model_validate({**_minimal_pack(), "version": "v1"})


def test_compile_reports_instruction_length_and_missing_gate_warning():
    long_text = "规则" * 3400
    pack = _minimal_pack(stages=[
        {"id": "one", "title": "One", "baseAgent": "intake", "goal": "x", "instructions": long_text},
        {"id": "two", "title": "Two", "baseAgent": "document", "goal": "y", "instructions": long_text},
        {"id": "three", "title": "Three", "baseAgent": "research", "goal": "z", "instructions": long_text},
    ])
    with pytest.raises(PackCompileError) as error:
        compile_pack(pack)
    assert any("exceed 20000" in message for message in error.value.errors)

    no_gate = compile_pack(_minimal_pack(stages=[
        {"id": "one", "title": "One", "baseAgent": "intake", "goal": "x", "uiBlocks": ["config-drawer"]}
    ]))
    assert any("no block-submitted gate" in warning for warning in no_gate["warnings"])


def test_admin_catalog_and_compile_endpoints_are_read_only_previews(monkeypatch):
    from tests import _business_pack_db as fake_db

    db = {
        business_agents.AGENTS: fake_db.Collection(),
        business_agents.VERSIONS: fake_db.Collection(),
        business_agents.PLUGINS: fake_db.Collection(),
        business_packs.PACK_RUNS: fake_db.Collection(),
        base_agent_registry.COLLECTION: fake_db.Collection(),
    }
    monkeypatch.setattr(business_agents, "get_db", lambda: db)
    monkeypatch.setattr(business_packs, "get_db", lambda: db)
    client = _client()
    with client:
        catalog = client.get("/api/business-packs/catalog")
        assert catalog.status_code == 200
        body = catalog.json()
        assert [agent["id"] for agent in body["baseAgents"]] == ["intake", "visual", "planner", "research", "document", "reviewer", "trade"]
        assert [pack["id"] for pack in body["packs"]] == ["image-design", "research-brief", "travel-roadbook"]
        assert "config-drawer" in body["standardBlocks"]
        assert "image_design_prepare" in body["baseAgents"][1]["tools"]

        detail = client.get("/api/business-packs/packs/image-design")
        assert detail.status_code == 200 and detail.json()["id"] == "image-design"

        compiled = client.post("/api/business-packs/packs/image-design/compile")
        assert compiled.status_code == 200, compiled.text
        data = compiled.json()
        assert data["agent"]["key"] == "image-designer"
        assert data["agent"]["toolAllowlist"] == ["image_design_prepare", "image_design_generate", "business_pack_status", "business_pack_restart", "business_pack_confirm", "business_pack_update_block"]
        assert business_agents.BusinessAgentPayload(**data["agent"]).key == "image-designer"

        draft = client.post("/api/business-packs/compile", json={"pack": _minimal_pack()})
        assert draft.status_code == 200, draft.text
        assert draft.json()["agent"]["key"] == "sample-agent"

        missing = client.get("/api/business-packs/packs/nope")
        assert missing.status_code == 404

        invalid = client.post("/api/business-packs/compile", json={"pack": _minimal_pack(stages=[{
            "id": "bad", "title": "Bad", "baseAgent": "nope", "goal": "x",
        }])})
        assert invalid.status_code == 400
        assert invalid.json()["detail"]["code"] == "business_pack_invalid"
        assert invalid.json()["detail"]["errors"]



def test_admin_apply_pack_is_draft_by_default_preserves_bindings_and_can_publish(monkeypatch):
    from tests import _business_pack_db as fake_db

    db = {
        business_agents.AGENTS: fake_db.Collection(),
        business_agents.VERSIONS: fake_db.Collection(),
        business_agents.PLUGINS: fake_db.Collection(),
        business_packs.PACK_RUNS: fake_db.Collection(),
        base_agent_registry.COLLECTION: fake_db.Collection(),
    }
    monkeypatch.setattr(business_agents, "get_db", lambda: db)
    monkeypatch.setattr(business_packs, "get_db", lambda: db)
    client = _client()
    with client:
        created = client.post("/api/business-packs/packs/image-design/apply")
        assert created.status_code == 200, created.text
        first = created.json()
        assert first["applied"] is True and first["created"] is True
        assert first["published"] is False and first["publishedVersion"] == 0
        assert first["agent"]["status"] == "draft"
        assert first["agent"]["toolAllowlist"] == ["image_design_prepare", "image_design_generate", "business_pack_status", "business_pack_restart", "business_pack_confirm", "business_pack_update_block"]
        assert first["agent"]["entry"]["businessPack"]["mode"] == "composed"
        agent_id = first["agent"]["id"]
        assert len(db[business_agents.AGENTS].rows) == 1

        # Simulate bindings that the pack does not own. A pack update must keep them.
        row = db[business_agents.AGENTS].rows[0]
        row["plugin_ids"] = ["plugin-bound-by-admin"]
        row["model_instance_id"] = "model-chosen-by-admin"
        row["entry"]["customEntry"] = "keep-me"
        updated = client.post("/api/business-packs/packs/image-design/apply")
        assert updated.status_code == 200, updated.text
        second = updated.json()
        assert second["created"] is False and second["agent"]["id"] == agent_id
        assert len(db[business_agents.AGENTS].rows) == 1
        assert db[business_agents.AGENTS].rows[0]["plugin_ids"] == ["plugin-bound-by-admin"]
        assert db[business_agents.AGENTS].rows[0]["model_instance_id"] == "model-chosen-by-admin"
        assert db[business_agents.AGENTS].rows[0]["entry"]["customEntry"] == "keep-me"
        assert db[business_agents.AGENTS].rows[0]["entry"]["businessPack"]["packId"] == "image-design"
        assert db[business_agents.AGENTS].rows[0]["draft_revision"] >= 2

        published = client.post("/api/business-packs/packs/image-design/apply?publish=true")
        assert published.status_code == 200, published.text
        third = published.json()
        assert third["applied"] is True and third["published"] is True
        assert third["publishedVersion"] == 1
        assert third["agent"]["status"] == "active"
        assert db[business_agents.VERSIONS].rows[0]["version"] == 1
        snapshot = db[business_agents.VERSIONS].rows[0]["snapshot"]
        assert snapshot["tool_allowlist"] == ["image_design_prepare", "image_design_generate", "business_pack_status", "business_pack_restart", "business_pack_confirm", "business_pack_update_block"]
        assert snapshot["entry"]["businessPack"]["packId"] == "image-design"
        assert snapshot["plugin_ids"] == ["plugin-bound-by-admin"]



def _custom_pack():
    return {
        "schemaVersion": 1,
        "id": "legal-review",
        "name": "Legal Review",
        "version": "1.0.0",
        "description": "A fully custom flow with no base agent dependencies.",
        "agentKey": "legal-review-agent",
        "agentName": "Contract Reviewer",
        "agentDescription": "Review a contract with a custom legal role.",
        "mode": "custom",
        "stages": [
            {
                "id": "legal-review",
                "title": "Review contract",
                "role": "法务审阅官",
                "goal": "Review the contract against the user's criteria.",
                "tools": ["custom_legal_check"],
                "uiBlocks": ["checklist", "confirm"],
                "gate": {"blockType": "confirm", "actionKeys": ["confirm"], "description": "Wait for legal review confirmation."},
                "instructions": "Use custom_legal_check and present a checklist.",
            },
            {
                "id": "deliver",
                "title": "Deliver reviewed contract",
                "role": "交付专员",
                "goal": "Deliver the reviewed result.",
                "tools": ["custom_legal_export"],
                "uiBlocks": ["artifact"],
                "instructions": "Call custom_legal_export only after the review is confirmed.",
            },
        ],
        "constraints": ["Never invent legal citations."],
    }


def test_custom_mode_allows_no_base_agent_but_keeps_standard_blocks_and_gates():
    compiled = compile_pack(_custom_pack())
    assert compiled["mode"] == "custom" and compiled["baseAgents"] == []
    agent = compiled["agent"]
    assert agent["key"] == "legal-review-agent"
    assert agent["toolAllowlist"] == ["custom_legal_check", "custom_legal_export", "business_pack_status", "business_pack_restart", "business_pack_confirm", "business_pack_update_block"]
    assert any("custom_legal_check" in warning for warning in compiled["warnings"])
    assert compiled["ui"]["standardBlocks"] == ["checklist", "confirm", "artifact"]
    stages = compiled["ui"]["stages"]
    assert stages[0]["role"] == "法务审阅官" and stages[0]["baseAgent"] == ""
    assert stages[1]["role"] == "交付专员" and stages[1]["baseAgent"] == ""
    text = agent["instructions"]
    assert "基础 Agent" not in text and "业务包" not in text
    assert "## 工作流程" in text
    assert "法务审阅官" in text and "交付专员" in text
    assert "custom_legal_check" in text and "custom_legal_export" in text
    assert "actionKeys" not in text
    pack_meta = agent["entry"]["businessPack"]
    assert pack_meta["mode"] == "custom"
    assert pack_meta["stages"][0]["gate"]["blockType"] == "confirm"
    assert pack_meta["stages"][0]["tools"] == ["custom_legal_check"]
    # Still accepted by the existing business-agent payload and publish surface.
    validated = business_agents.BusinessAgentPayload(**agent)
    assert validated.entry["businessPack"]["packId"] == "legal-review"


def test_composed_and_custom_modes_reject_mixing_and_missing_custom_contract_fields():
    missing_base = _minimal_pack(stages=[{
        "id": "bad", "title": "Bad", "goal": "x", "tools": ["ui_block"],
    }])
    with pytest.raises(PackCompileError) as error:
        compile_pack(missing_base)
    assert any("baseAgent is required in composed mode" in message for message in error.value.errors)

    mixed = _custom_pack()
    mixed["stages"][0]["baseAgent"] = "intake"
    with pytest.raises(PackCompileError) as error:
        compile_pack(mixed)
    assert any("custom mode stage must not set baseAgent" in message for message in error.value.errors)

    no_role = _custom_pack()
    no_role["stages"][0]["role"] = "   "
    with pytest.raises(PackCompileError) as error:
        compile_pack(no_role)
    assert any("requires a non-empty role" in message for message in error.value.errors)

    no_tools = _custom_pack()
    no_tools["stages"][0]["tools"] = []
    with pytest.raises(PackCompileError) as error:
        compile_pack(no_tools)
    assert any("requires explicit non-empty tools" in message for message in error.value.errors)


def test_custom_mode_warns_when_a_non_final_stage_has_no_gate():
    pack = _custom_pack()
    pack["stages"][0]["gate"] = None
    compiled = compile_pack(pack)
    assert any("non-final stage has no block-submitted gate" in warning for warning in compiled["warnings"])
