"""Business pack requires[] precheck: model, pure evaluation, DB index and routes."""
from __future__ import annotations

import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api.routes import business_packs
from app.business_packs.models import BusinessPackSpec, Requirement
from app.business_packs.requires import (
    DependencyIndex,
    build_dependency_index,
    check_pack_requirements,
    check_requirements,
    evaluate_requirements,
)


def _minimal_pack(**overrides):
    pack = {
        "schemaVersion": 1,
        "id": "sample-business",
        "name": "Sample Business",
        "version": "1.0.0",
        "description": "A minimal reference pack.",
        "agentKey": "sample-agent",
        "agentName": "Sample Agent",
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
    }
    pack.update(overrides)
    return pack


def _fake_db(**collections):
    from tests import _business_pack_db as fake_db

    db = {}
    for name, rows in collections.items():
        db[name] = fake_db.Collection(rows)
    return db


def test_requirement_model_is_optional_and_validates_shape():
    legacy = BusinessPackSpec.model_validate(_minimal_pack())
    assert legacy.requires == []

    pack = BusinessPackSpec.model_validate(_minimal_pack(requires=[
        {"kind": "plugin", "key": "weather-suite", "label": "Weather"},
        {"kind": "tool", "key": "external_search", "required": False},
        {"kind": "ui-component", "key": "travel-form"},
        {"kind": "subagent", "key": "research-helper"},
    ]))
    assert [item.kind for item in pack.requires] == ["plugin", "tool", "ui-component", "subagent"]
    assert pack.requires[1].required is False
    assert pack.requires[0].label == "Weather"
    assert pack.model_dump()["requires"][0] == {
        "kind": "plugin", "key": "weather-suite", "label": "Weather", "required": True,
    }

    with pytest.raises(ValidationError):
        Requirement.model_validate({"kind": "database", "key": "main"})
    with pytest.raises(ValidationError):
        Requirement.model_validate({"kind": "plugin", "key": "bad key with spaces"})
    with pytest.raises(ValidationError):
        Requirement.model_validate({"kind": "plugin", "key": "ok", "extra": True})
    with pytest.raises(ValidationError):
        BusinessPackSpec.model_validate(_minimal_pack(requires=[
            {"kind": "plugin", "key": "dup"}, {"kind": "plugin", "key": "dup"},
        ]))


def test_evaluate_requirements_covers_ok_missing_optional_and_unverifiable():
    index = DependencyIndex(
        available={"plugin": {"weather-suite"}, "tool": {"external_search"}},
        unusable={"skill:disabled-skill": "skill exists but is disabled"},
        unverifiable={"knowledge": "collection for knowledge is unavailable (RuntimeError)"},
    )
    result = evaluate_requirements([
        {"kind": "plugin", "key": "weather-suite", "label": "Weather"},
        {"kind": "tool", "key": "external_search"},
        {"kind": "model", "key": "deepseek-chat", "label": "Chat model"},
        {"kind": "skill", "key": "disabled-skill", "required": False},
        {"kind": "knowledge", "key": "policies", "required": False},
    ], index)

    statuses = [(item["kind"], item["status"]) for item in result["items"]]
    assert statuses == [
        ("plugin", "ok"),
        ("tool", "ok"),
        ("model", "missing"),
        ("skill", "missing"),
        ("knowledge", "unverifiable"),
    ]
    model = result["items"][2]
    assert model["required"] is True and "not found" in model["detail"]
    skill = result["items"][3]
    assert skill["required"] is False and "disabled" in skill["detail"]
    knowledge = result["items"][4]
    assert "unavailable" in knowledge["detail"]

    summary = result["summary"]
    assert summary["ok"] is False
    assert summary["missing"] == [{"kind": "model", "key": "deepseek-chat", "label": "Chat model"}]
    assert summary["warnings"] == [{"kind": "skill", "key": "disabled-skill", "label": ""}]
    assert summary["unverifiable"] == []  # optional unverifiable entry does not block readiness
    assert summary["checkedAt"].endswith("Z")

    # Optional gaps alone never make the precheck fail.
    optional_only = evaluate_requirements([
        {"kind": "skill", "key": "missing-skill", "required": False},
        {"kind": "knowledge", "key": "policies", "required": False},
    ], index)
    assert optional_only["summary"]["ok"] is True
    assert len(optional_only["summary"]["warnings"]) == 1
    assert [item["status"] for item in optional_only["items"]] == ["missing", "unverifiable"]

    # A required unverifiable entry blocks readiness and is reported separately.
    blocked = evaluate_requirements([{"kind": "knowledge", "key": "policies"}], index)
    assert blocked["summary"]["ok"] is False
    assert blocked["summary"]["missing"] == []
    assert blocked["summary"]["unverifiable"] == [{"kind": "knowledge", "key": "policies", "label": ""}]

    empty = evaluate_requirements([], index)
    assert empty == {
        "items": [],
        "summary": {
            "ok": True, "missing": [], "warnings": [], "unverifiable": [],
            "checkedAt": empty["summary"]["checkedAt"],
        },
    }


def test_build_dependency_index_resolves_each_kind_from_tenant_rows():
    db = _fake_db(
        dsh_plugin_installations=[
            {"main_id": "tenant-a", "name": "weather-suite", "enabled": True, "availability": {"status": "runtime_active"}},
            {"main_id": "tenant-a", "name": "sleepy-plugin", "enabled": False, "availability": {"status": "runtime_active"}},
        ],
        admin_model_instances=[
            {"main_id": "tenant-a", "_id": "m1", "model_name": "deepseek-chat", "display_name": "Chat", "status": "active"},
            {"main_id": "tenant-a", "_id": "m2", "model_name": "paused-model", "display_name": "Paused", "status": "disabled"},
        ],
        knowledge_directories=[
            {"main_id": "tenant-a", "_id": "kb1", "name": "Policies", "deleted_at": None},
            {"main_id": "tenant-a", "_id": "kb2", "name": "Trash", "deleted_at": "2026-01-01T00:00:00Z"},
        ],
        skills=[
            {"main_id": "tenant-a", "_id": "s1", "name": "brief-writer", "enabled": True},
            {"main_id": "tenant-a", "_id": "s2", "name": "sleeping-skill", "enabled": False},
        ],
        ui_components=[{"main_id": "tenant-a", "key": "travel-form", "_id": "c1"}],
        business_agents=[
            {"main_id": "tenant-a", "key": "research-helper", "published_version": 2},
            {"main_id": "tenant-a", "key": "draft-helper", "published_version": 0},
        ],
        external_tools=[
            {"main_id": "tenant-a", "_id": "t1", "name": "crm_lookup", "display_name": "CRM lookup", "type": "http", "status": "active"},
            {"main_id": "tenant-a", "_id": "t2", "name": "crm_disabled", "display_name": "Disabled", "type": "http", "status": "disabled"},
        ],
    )
    # Another tenant row must not leak into tenant-a.
    db["dsh_plugin_installations"].rows.append({
        "main_id": "tenant-b", "name": "other-tenant", "enabled": True, "availability": {"status": "runtime_active"},
    })

    result = asyncio.run(check_requirements(db, "tenant-a", [
        {"kind": "plugin", "key": "weather-suite"},
        {"kind": "plugin", "key": "other-tenant"},
        {"kind": "plugin", "key": "sleepy-plugin"},
        {"kind": "model", "key": "deepseek-chat"},
        {"kind": "model", "key": "m1"},
        {"kind": "model", "key": "paused-model"},
        {"kind": "knowledge", "key": "kb1"},
        {"kind": "knowledge", "key": "Policies"},
        {"kind": "knowledge", "key": "Trash"},
        {"kind": "skill", "key": "s1"},
        {"kind": "skill", "key": "sleeping-skill"},
        {"kind": "ui-component", "key": "travel-form"},
        {"kind": "ui-component", "key": "missing-component"},
        {"kind": "subagent", "key": "research-helper"},
        {"kind": "subagent", "key": "draft-helper"},
        {"kind": "tool", "key": "external_search"},
        {"kind": "tool", "key": "crm_lookup"},
        {"kind": "tool", "key": "crm_disabled"},
        {"kind": "tool", "key": "nonexistent_tool"},
    ]))

    statuses = [(item["kind"], item["key"], item["status"]) for item in result["items"]]
    assert statuses == [
        ("plugin", "weather-suite", "ok"),
        ("plugin", "other-tenant", "missing"),
        ("plugin", "sleepy-plugin", "missing"),
        ("model", "deepseek-chat", "ok"),
        ("model", "m1", "ok"),
        ("model", "paused-model", "missing"),
        ("knowledge", "kb1", "ok"),
        ("knowledge", "Policies", "ok"),
        ("knowledge", "Trash", "missing"),
        ("skill", "s1", "ok"),
        ("skill", "sleeping-skill", "missing"),
        ("ui-component", "travel-form", "ok"),
        ("ui-component", "missing-component", "missing"),
        ("subagent", "research-helper", "ok"),
        ("subagent", "draft-helper", "missing"),
        ("tool", "external_search", "ok"),
        ("tool", "crm_lookup", "ok"),
        ("tool", "crm_disabled", "missing"),
        ("tool", "nonexistent_tool", "missing"),
    ]
    details = {(item["kind"], item["key"]): item["detail"] for item in result["items"]}
    assert "not active" in details[("model", "paused-model")]
    assert "not active" in details[("tool", "crm_disabled")]
    assert "disabled" in details[("skill", "sleeping-skill")]
    assert "not runtime-ready" in details[("plugin", "sleepy-plugin")]
    assert "no published version" in details[("subagent", "draft-helper")]
    assert result["summary"]["ok"] is False
    assert len(result["summary"]["missing"]) == 9
    assert result["summary"]["unverifiable"] == []


def test_unreadable_collections_become_unverifiable_without_raising():
    db = _fake_db(ui_components=[{"main_id": "tenant-a", "key": "travel-form"}])
    result = asyncio.run(check_requirements(db, "tenant-a", [
        {"kind": "ui-component", "key": "travel-form"},
        {"kind": "plugin", "key": "weather-suite"},
        {"kind": "model", "key": "deepseek-chat"},
        {"kind": "knowledge", "key": "Policies"},
        {"kind": "skill", "key": "s1"},
        {"kind": "subagent", "key": "research-helper"},
        {"kind": "tool", "key": "external_search"},
    ]))
    by_kind = {item["kind"]: item for item in result["items"]}
    assert by_kind["ui-component"]["status"] == "ok"
    for kind in ("plugin", "model", "knowledge", "skill", "subagent", "tool"):
        assert by_kind[kind]["status"] == "unverifiable"
        assert "unavailable" in by_kind[kind]["detail"]
    assert result["summary"]["ok"] is False
    assert result["summary"]["missing"] == []
    assert len(result["summary"]["unverifiable"]) == 6

    # A collection that raises during iteration is also contained.
    class BrokenCollection:
        def find(self, query):
            raise RuntimeError("mongo down")

    db["dsh_plugin_installations"] = BrokenCollection()
    broken = asyncio.run(check_requirements(db, "tenant-a", [
        {"kind": "plugin", "key": "weather-suite", "required": False},
    ]))
    assert broken["items"][0]["status"] == "unverifiable"
    assert "RuntimeError" in broken["items"][0]["detail"]
    assert broken["summary"]["ok"] is True


def test_pack_requirements_helper_reads_only_declared_items():
    db = _fake_db(ui_components=[{"main_id": "tenant-a", "key": "travel-form"}])
    pack = BusinessPackSpec.model_validate(_minimal_pack(requires=[
        {"kind": "ui-component", "key": "travel-form"},
        {"kind": "tool", "key": "external_search", "required": False},
    ]))
    result = asyncio.run(check_pack_requirements(db, "tenant-a", pack))
    assert [item["status"] for item in result["items"]] == ["ok", "unverifiable"]
    assert result["summary"]["ok"] is True
    assert result["summary"]["unverifiable"] == []


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(business_packs.router, prefix="/api/business-packs")
    app.dependency_overrides[business_packs.get_current_admin_user] = lambda: {"main_id": "tenant-a", "username": "admin"}
    return TestClient(app)


def test_requires_check_routes_for_saved_pack_and_draft_manifest(monkeypatch):
    db = _fake_db(
        dsh_plugin_installations=[],
        admin_model_instances=[],
        knowledge_directories=[],
        skills=[],
        ui_components=[{"main_id": "tenant-a", "key": "travel-form"}],
        business_agents=[],
        external_tools=[],
    )
    monkeypatch.setattr(business_packs, "get_db", lambda: db)
    client = _client()

    draft = _minimal_pack(requires=[
        {"kind": "ui-component", "key": "travel-form", "label": "Travel form"},
        {"kind": "tool", "key": "external_search"},
        {"kind": "model", "key": "deepseek-chat", "label": "Chat model"},
        {"kind": "skill", "key": "nice-to-have", "required": False},
    ])
    response = client.post("/api/business-packs/requires-check", json=draft)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["packId"] == "sample-business"
    assert [(item["kind"], item["status"]) for item in body["items"]] == [
        ("ui-component", "ok"), ("tool", "ok"), ("model", "missing"), ("skill", "missing"),
    ]
    assert body["summary"]["ok"] is False
    assert body["summary"]["missing"] == [{"kind": "model", "key": "deepseek-chat", "label": "Chat model"}]
    assert body["summary"]["warnings"] == [{"kind": "skill", "key": "nice-to-have", "label": ""}]
    assert body["summary"]["checkedAt"].endswith("Z")

    # Saved packs without requires[] stay valid and pass the precheck.
    saved = client.get("/api/business-packs/packs/research-brief/requires-check")
    assert saved.status_code == 200, saved.text
    assert saved.json()["packId"] == "research-brief"
    assert saved.json()["items"] == [] and saved.json()["summary"]["ok"] is True

    # Saved packs that declare requires[] are evaluated from the stored manifest.
    stored = BusinessPackSpec.model_validate(_minimal_pack(requires=[
        {"kind": "model", "key": "deepseek-chat"},
    ]))
    monkeypatch.setattr(business_packs, "get_pack", lambda pack_id: stored if pack_id == "sample-business" else None)
    checked = client.get("/api/business-packs/packs/sample-business/requires-check")
    assert checked.status_code == 200, checked.text
    assert checked.json()["items"][0]["status"] == "missing"
    assert checked.json()["summary"]["ok"] is False

    assert client.get("/api/business-packs/packs/unknown-pack/requires-check").status_code == 404
    invalid = client.post("/api/business-packs/requires-check", json=_minimal_pack(requires=[
        {"kind": "not-a-kind", "key": "x"},
    ]))
    assert invalid.status_code == 422
