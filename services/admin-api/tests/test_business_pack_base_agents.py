"""Editable, deletable, tenant-scoped base-agent registry and compiler integration."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes import business_agents, business_packs
from app.business_packs import registry as base_agent_registry


def _client():
    app = FastAPI()
    app.include_router(business_packs.router, prefix="/api/business-packs")
    app.dependency_overrides[business_packs.get_current_admin_user] = lambda: {"main_id": "tenant-a", "username": "admin"}
    return TestClient(app)


def _db():
    from tests import _business_pack_db as fake_db

    return {
        business_agents.AGENTS: fake_db.Collection(),
        business_agents.VERSIONS: fake_db.Collection(),
        business_agents.PLUGINS: fake_db.Collection(),
        business_packs.PACK_RUNS: fake_db.Collection(),
        base_agent_registry.COLLECTION: fake_db.Collection(),
    }


def _trade_pack():
    return {
        "schemaVersion": 1, "id": "trade-demo", "name": "Trade demo", "version": "1.0.0",
        "description": "Trade base agent check.", "agentKey": "trade-demo-agent", "agentName": "Trade Agent",
        "agentDescription": "", "mode": "composed",
        "stages": [{
            "id": "compare-offers", "title": "Compare offers", "baseAgent": "trade",
            "goal": "Compare offers.", "tools": [], "uiBlocks": ["table"], "gate": None,
            "instructions": "Use the trade tools.", "inputs": [], "outputs": [],
        }],
        "constraints": [], "domain": {}, "examples": [],
    }


def test_base_agent_registry_seeds_builtins_and_supports_edit_duplicate_delete(monkeypatch):
    db = _db()
    monkeypatch.setattr(business_packs, "get_db", lambda: db)
    monkeypatch.setattr(business_agents, "get_db", lambda: db)
    with _client() as client:
        listed = client.get("/api/business-packs/base-agents")
        assert listed.status_code == 200, listed.text
        body = listed.json()
        assert body["builtinCount"] == 7 and body["customCount"] == 0
        assert [item["id"] for item in body["baseAgents"]] == ["intake", "visual", "planner", "research", "document", "reviewer", "trade"]
        assert all(item["source"] == "builtin" and item["revision"] == 1 for item in body["baseAgents"])

        trade = next(item for item in body["baseAgents"] if item["id"] == "trade")
        edited = dict(trade)
        edited["name"] = "交易与质检官"
        edited["version"] = "1.1.0"
        edited["tools"] = ["ui_block", "trade_compare_offers", "review_check"]
        edited["instructions"] = "CUSTOM_TRADE_MARKER 先比较报价，再由 review_check 检查。"
        updated = client.put("/api/business-packs/base-agents/trade", json=edited)
        assert updated.status_code == 200, updated.text
        saved = updated.json()
        assert saved["name"] == "交易与质检官" and saved["revision"] == 2 and saved["source"] == "builtin"
        assert saved["contentDigest"] != trade["contentDigest"]

        duplicated = client.post(
            "/api/business-packs/base-agents/trade/duplicate",
            json={"newId": "trade-custom", "name": "交易定制版"},
        )
        assert duplicated.status_code == 201, duplicated.text
        copy = duplicated.json()
        assert copy["id"] == "trade-custom" and copy["source"] == "custom" and copy["name"] == "交易定制版"
        assert copy["revision"] == 1 and copy["instructions"] == edited["instructions"]
        duplicate_again = client.post(
            "/api/business-packs/base-agents/trade/duplicate", json={"newId": "trade-custom"},
        )
        assert duplicate_again.status_code == 409

        # A deleted built-in must stay deleted: registry meta prevents re-seeding.
        removed = client.delete("/api/business-packs/base-agents/reviewer")
        assert removed.status_code == 200, removed.text
        assert removed.json()["deleted"] is True and removed.json()["id"] == "reviewer"
        after_delete = client.get("/api/business-packs/base-agents").json()
        assert "reviewer" not in [item["id"] for item in after_delete["baseAgents"]]
        assert "trade" in [item["id"] for item in after_delete["baseAgents"]]
        assert after_delete["customCount"] == 1
        missing = client.put("/api/business-packs/base-agents/reviewer", json=edited | {"id": "reviewer"})
        assert missing.status_code == 404
        wrong_id = client.put("/api/business-packs/base-agents/trade", json=edited | {"id": "other"})
        assert wrong_id.status_code == 400


def test_compiling_and_fingerprinting_use_edited_base_agent_and_deleted_base_fails(monkeypatch):
    db = _db()
    monkeypatch.setattr(business_packs, "get_db", lambda: db)
    monkeypatch.setattr(business_agents, "get_db", lambda: db)
    pack = _trade_pack()
    with _client() as client:
        before = client.post("/api/business-packs/compile", json={"pack": pack})
        assert before.status_code == 200, before.text
        first = before.json()
        assert "trade_compare_offers" in first["ui"]["stages"][0]["tools"]
        base_trade = next(item for item in client.get("/api/business-packs/base-agents").json()["baseAgents"] if item["id"] == "trade")

        edited = dict(base_trade)
        edited["tools"] = ["ui_block", "trade_compare_offers", "review_check"]
        edited["instructions"] = "CUSTOM_TRADE_MARKER 新增质检步骤。"
        edit = client.put("/api/business-packs/base-agents/trade", json=edited)
        assert edit.status_code == 200, edit.text
        after = client.post("/api/business-packs/compile", json={"pack": pack})
        assert after.status_code == 200, after.text
        second = after.json()
        assert second["fingerprint"] != first["fingerprint"]
        assert "CUSTOM_TRADE_MARKER" in second["agent"]["instructions"]
        assert "review_check" in second["ui"]["stages"][0]["tools"]
        assert "review_check" in second["agent"]["toolAllowlist"]
        assert second["baseAgents"][0]["version"] == "1.0.0"

        # Changing only the base-agent version also changes the fingerprint.
        versioned = dict(edited)
        versioned["version"] = "1.2.0"
        assert client.put("/api/business-packs/base-agents/trade", json=versioned).status_code == 200
        third = client.post("/api/business-packs/compile", json={"pack": pack}).json()
        assert third["fingerprint"] not in {first["fingerprint"], second["fingerprint"]}
        assert third["baseAgents"][0]["version"] == "1.2.0"

        delete = client.delete("/api/business-packs/base-agents/trade")
        assert delete.status_code == 200, delete.text
        broken = client.post("/api/business-packs/compile", json={"pack": pack})
        assert broken.status_code == 400
        detail = broken.json()["detail"]
        assert detail["code"] == "business_pack_invalid"
        assert any("unknown baseAgent 'trade'" in error for error in detail["errors"])
