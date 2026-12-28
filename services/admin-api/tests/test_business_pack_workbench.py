"""Workbench APIs: manifest diff, edited apply, and sanitized runtime state."""
from __future__ import annotations

import copy

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes import business_agents, business_packs
from app.business_packs import get_pack
from app.business_packs import registry as base_agent_registry


def _client() -> TestClient:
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


def test_workbench_diff_apply_edited_manifest_as_draft_then_publish(monkeypatch):
    db = _db()
    monkeypatch.setattr(business_agents, "get_db", lambda: db)
    monkeypatch.setattr(business_packs, "get_db", lambda: db)
    pack = get_pack("image-design").model_dump()
    pack["stages"][0]["title"] = "Edited brief stage"
    client = _client()
    with client:
        before = client.post("/api/business-packs/diff", json={"pack": pack})
        assert before.status_code == 200, before.text
        baseline = before.json()
        assert baseline["exists"] is False and baseline["identical"] is False
        assert "entry.businessPack" in baseline["changedFields"]
        assert baseline["draftFingerprint"] == ""

        drafted = client.post("/api/business-packs/apply-draft", json={"pack": pack})
        assert drafted.status_code == 200, drafted.text
        body = drafted.json()
        assert body["created"] is True and body["published"] is False and body["publishedVersion"] == 0
        assert body["agent"]["status"] == "draft"
        agent_id = body["agent"]["id"]
        first_fingerprint = body["fingerprint"]
        assert body["agent"]["entry"]["businessPack"]["mode"] == "composed"
        assert len(db[business_packs.PACK_RUNS].rows) == 0

        row = db[business_agents.AGENTS].rows[0]
        row["plugin_ids"] = ["plugin-bound"]
        row["model_instance_id"] = "model-bound"
        row["entry"]["customEntry"] = "keep-me"

        unchanged = client.post("/api/business-packs/diff", json={"pack": pack}).json()
        assert unchanged["exists"] is True and unchanged["identical"] is True
        assert unchanged["changes"] == [] and unchanged["agentId"] == agent_id
        assert unchanged["draftFingerprint"] == first_fingerprint
        assert unchanged["draftRevision"] == 1

        edited = copy.deepcopy(pack)
        edited["stages"][0]["gate"]["description"] = "Wait for the edited drawer submit."
        edited["agentDescription"] = "Edited edition for the workbench acceptance."
        diff = client.post("/api/business-packs/diff", json={"pack": edited}).json()
        assert diff["identical"] is False and diff["exists"] is True
        assert "instructions" in diff["changedFields"] and "description" in diff["changedFields"]
        assert "entry.businessPack" in diff["changedFields"]
        changed = {item["field"]: item for item in diff["changes"]}
        assert "Edited brief stage" in changed["instructions"]["before"]
        assert "Edited brief stage" in changed["instructions"]["after"]
        assert changed["entry.businessPack"]["before"]["fingerprint"] == first_fingerprint
        assert changed["entry.businessPack"]["after"]["fingerprint"] != first_fingerprint

        published = client.post("/api/business-packs/apply-draft", json={"pack": edited, "publish": True})
        assert published.status_code == 200, published.text
        final = published.json()
        assert final["created"] is False and final["published"] is True and final["publishedVersion"] == 1
        assert final["agent"]["id"] == agent_id and final["agent"]["status"] == "active"
        assert final["agent"]["description"] == "Edited edition for the workbench acceptance."
        assert len(db[business_agents.AGENTS].rows) == 1
        stored = db[business_agents.AGENTS].rows[0]
        assert stored["plugin_ids"] == ["plugin-bound"] and stored["model_instance_id"] == "model-bound"
        assert stored["entry"]["customEntry"] == "keep-me"
        assert stored["entry"]["businessPack"]["fingerprint"] == final["fingerprint"]
        snapshot = db[business_agents.VERSIONS].rows[0]["snapshot"]
        assert snapshot["entry"]["businessPack"]["fingerprint"] == final["fingerprint"]
        assert snapshot["plugin_ids"] == ["plugin-bound"]


def test_workbench_apply_draft_rejects_invalid_manifest(monkeypatch):
    db = _db()
    monkeypatch.setattr(business_agents, "get_db", lambda: db)
    monkeypatch.setattr(business_packs, "get_db", lambda: db)
    pack = get_pack("image-design").model_dump()
    pack["stages"][0]["baseAgent"] = "unknown-agent"
    with _client() as client:
        invalid = client.post("/api/business-packs/apply-draft", json={"pack": pack})
        assert invalid.status_code == 400
        assert invalid.json()["detail"]["code"] == "business_pack_invalid"
        assert db[business_agents.AGENTS].rows == []


def test_workbench_runtime_state_maps_stages_and_hides_private_fields(monkeypatch):
    db = _db()
    monkeypatch.setattr(business_agents, "get_db", lambda: db)
    monkeypatch.setattr(business_packs, "get_db", lambda: db)
    pack = get_pack("image-design").model_dump()
    with _client() as client:
        applied = client.post("/api/business-packs/apply-draft", json={"pack": pack})
        assert applied.status_code == 200, applied.text
        agent = applied.json()["agent"]
        fingerprint = applied.json()["fingerprint"]
        db[business_packs.PACK_RUNS].rows.extend([
            {
                "_id": "tenant-a:conv-old:image-designer", "main_id": "tenant-a", "user_id": "private-user",
                "conversation_id": "conv-old", "agent_key": "image-designer", "agent_id": agent["id"],
                "agent_version": 0, "packId": "image-design", "packVersion": "1.0.0", "fingerprint": "old-fingerprint",
                "mode": "composed", "currentStageIndex": 0, "completedStages": [], "status": "active",
                "restartCount": 1, "stageStartedAt": "2026-01-01T00:00:00Z", "createdAt": "2026-01-01T00:00:00Z",
                "updatedAt": "2026-01-01T00:00:00Z",
            },
            {
                "_id": "tenant-a:conv-new:image-designer", "main_id": "tenant-a", "user_id": "private-user",
                "conversation_id": "conv-new", "agent_key": "image-designer", "agent_id": agent["id"],
                "agent_version": 0, "packId": "image-design", "packVersion": "1.0.0", "fingerprint": fingerprint,
                "mode": "composed", "currentStageIndex": 1, "completedStages": [0], "status": "active",
                "restartCount": 0, "stageStartedAt": "2026-02-02T00:00:00Z", "createdAt": "2026-02-02T00:00:00Z",
                "updatedAt": "2026-02-02T00:00:00Z",
            },
            {
                "_id": "tenant-b:conv-other:image-designer", "main_id": "tenant-b", "conversation_id": "conv-other",
                "agent_key": "image-designer", "currentStageIndex": 0, "updatedAt": "2026-03-03T00:00:00Z",
            },
        ])
        runtime = client.get("/api/business-packs/runtime/image-designer")
        assert runtime.status_code == 200, runtime.text
        body = runtime.json()
        assert body["agentKey"] == "image-designer" and body["mode"] == "composed"
        assert body["fingerprint"] == fingerprint
        assert [run["conversationId"] for run in body["runs"]] == ["conv-new", "conv-old"]
        newest, old = body["runs"]
        assert newest["currentStageIndex"] == 1
        assert newest["currentStage"]["title"] == pack["stages"][1]["title"]
        assert newest["totalStages"] == len(pack["stages"])
        assert newest["completedStages"] == [{"index": 0, "id": pack["stages"][0]["id"], "title": pack["stages"][0]["title"]}]
        assert newest["staleFingerprint"] is False and old["staleFingerprint"] is True
        assert "user_id" not in newest and "private-user" not in runtime.text
        limited = client.get("/api/business-packs/runtime/image-designer?limit=1").json()
        assert [run["conversationId"] for run in limited["runs"]] == ["conv-new"]
        missing = client.get("/api/business-packs/runtime/not-an-agent")
        assert missing.status_code == 404
