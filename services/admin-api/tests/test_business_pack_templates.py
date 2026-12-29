"""Business template market: service round-trip and HTTP routes on fake DB."""
from __future__ import annotations

import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes import business_agents, business_packs
from app.business_packs import templates as template_service
from app.business_packs.models import BusinessPackSpec
from app.business_packs.templates import (
    CUSTOM_PREFIX,
    InstallTemplateRequest,
    TemplateError,
    delete_template,
    get_template_record,
    instantiate_template,
    list_templates,
    save_template,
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
        "presentation": {"displayName": "Sample Concierge", "profession": "Briefing"},
    }
    pack.update(overrides)
    return pack


def _fake_db(**collections):
    from tests import _business_pack_db as fake_db

    db = {}
    for name, rows in collections.items():
        db[name] = fake_db.Collection(rows)
    return db


def _identity(**overrides):
    identity = {
        "id": "sample-business-clone",
        "name": "Sample Business Clone",
        "agentKey": "sample-agent-clone",
        "agentName": "Sample Agent Clone",
        "version": "1.0.0",
    }
    identity.update(overrides)
    return identity


def test_template_service_save_list_install_delete_roundtrip():
    db = _fake_db(business_pack_templates=[])
    pack = BusinessPackSpec.model_validate(_minimal_pack())

    async def scenario():
        saved = await save_template(
            db, "tenant-a", pack,
            name="My reusable template", description="Reusable snapshot", tags=["brief", "brief", " ops "], created_by="admin",
        )
        assert saved["id"].startswith(CUSTOM_PREFIX)
        assert saved["source"] == "custom"
        assert saved["name"] == "My reusable template"
        assert saved["description"] == "Reusable snapshot"
        assert saved["tags"] == ["brief", "ops"]
        assert saved["stages"] == 1
        assert saved["packPreview"]["agentKey"] == "sample-agent"
        assert saved["packPreview"]["stages"][0]["title"] == "Confirm brief"
        assert saved["uiKit"]["name"] == ""

        # Built-in templates come first, then the tenant's custom template.
        listed = await list_templates(db, "tenant-a")
        assert [item["id"] for item in listed if item["source"] == "builtin"] == [
            "image-design", "research-brief", "travel-roadbook",
        ]
        custom = [item for item in listed if item["source"] == "custom"]
        assert [item["id"] for item in custom] == [saved["id"]]
        assert custom[0]["name"] == "My reusable template"
        assert custom[0]["tags"] == ["brief", "ops"]
        assert custom[0]["packPreview"]["displayName"] == "Sample Concierge"

        # Another tenant neither sees nor deletes the template.
        other = await list_templates(db, "tenant-b")
        assert all(item["source"] == "builtin" for item in other)
        with pytest.raises(TemplateError) as exc_info:
            await get_template_record(db, "tenant-b", saved["id"])
        assert exc_info.value.status_code == 404 and exc_info.value.code == "template_not_found"
        with pytest.raises(TemplateError) as exc_info:
            await delete_template(db, "tenant-b", saved["id"])
        assert exc_info.value.status_code == 404

        # Built-in lookup + install clones under a new identity.
        builtin = await get_template_record(db, "tenant-a", "research-brief")
        assert builtin["source"] == "builtin" and builtin["pack"].id == "research-brief"
        installed = instantiate_template(
            builtin["pack"], "research-brief", InstallTemplateRequest(**_identity()),
            reserved_pack_ids=[item.id for item in template_service.list_packs()],
        )
        assert installed.id == "sample-business-clone"
        assert installed.agentKey == "sample-agent-clone"
        assert installed.agentName == "Sample Agent Clone"
        assert installed.version == "1.0.0"
        assert [stage.id for stage in installed.stages] == [stage.id for stage in builtin["pack"].stages]

        # Custom lookup returns the stored snapshot, ready to install again.
        record = await get_template_record(db, "tenant-a", saved["id"])
        assert record["source"] == "custom" and record["pack"].id == "sample-business"
        reinstalled = instantiate_template(record["pack"], saved["id"], InstallTemplateRequest(**_identity()))
        assert reinstalled.name == "Sample Business Clone"

        # Identity collisions are rejected with 409.
        with pytest.raises(TemplateError) as exc_info:
            instantiate_template(builtin["pack"], "research-brief", InstallTemplateRequest(**_identity(id="research-brief")),
                                 reserved_pack_ids=["research-brief"])
        assert exc_info.value.status_code == 409 and exc_info.value.code == "template_id_conflict"
        with pytest.raises(TemplateError) as exc_info:
            instantiate_template(builtin["pack"], "research-brief", InstallTemplateRequest(**_identity()),
                                 existing_agent_key="sample-agent-clone")
        assert exc_info.value.status_code == 409 and exc_info.value.code == "template_agent_key_conflict"

        # Built-in templates are read-only; custom deletion removes the row.
        with pytest.raises(TemplateError) as exc_info:
            await delete_template(db, "tenant-a", "research-brief")
        assert exc_info.value.status_code == 403 and exc_info.value.code == "template_builtin_readonly"
        removed = await delete_template(db, "tenant-a", saved["id"])
        assert removed == {"deleted": True, "id": saved["id"]}
        assert [item["source"] for item in await list_templates(db, "tenant-a")] == ["builtin", "builtin", "builtin"]
        with pytest.raises(TemplateError) as exc_info:
            await delete_template(db, "tenant-a", saved["id"])
        assert exc_info.value.status_code == 404
        with pytest.raises(TemplateError) as exc_info:
            await get_template_record(db, "tenant-a", "unknown-template")
        assert exc_info.value.status_code == 404

    asyncio.run(scenario())


def test_save_template_validates_name_and_tags():
    db = _fake_db(business_pack_templates=[])
    pack = BusinessPackSpec.model_validate(_minimal_pack())

    async def scenario():
        with pytest.raises(TemplateError) as exc_info:
            await save_template(db, "tenant-a", pack, tags=["x" * 41])
        assert exc_info.value.status_code == 422 and exc_info.value.code == "template_invalid_tag"
        with pytest.raises(TemplateError) as exc_info:
            await save_template(db, "tenant-a", pack, name="n" * 121)
        assert exc_info.value.status_code == 422 and exc_info.value.code == "template_invalid_name"
        # Defaults come from the manifest.
        saved = await save_template(db, "tenant-a", pack)
        assert saved["name"] == "Sample Business"
        assert saved["description"] == "A minimal reference pack."
        assert saved["tags"] == []
        assert saved["createdBy"] == ""

    asyncio.run(scenario())


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(business_packs.router, prefix="/api/business-packs")
    app.dependency_overrides[business_packs.get_current_admin_user] = lambda: {"main_id": "tenant-a", "username": "admin"}
    return TestClient(app)


def test_template_routes_roundtrip(monkeypatch):
    db = _fake_db(
        business_pack_templates=[],
        business_base_agents=[],
        ui_components=[],
        business_agents=[{"_id": "agent-1", "main_id": "tenant-a", "key": "existing-agent", "name": "Existing"}],
    )
    monkeypatch.setattr(business_packs, "get_db", lambda: db)
    monkeypatch.setattr(business_agents, "get_db", lambda: db)
    client = _client()

    listed = client.get("/api/business-packs/templates")
    assert listed.status_code == 200, listed.text
    builtin_ids = [item["id"] for item in listed.json()["templates"]]
    assert builtin_ids == ["image-design", "research-brief", "travel-roadbook"]
    first = listed.json()["templates"][0]
    assert first["source"] == "builtin" and first["stages"] >= 1 and first["uiKit"]["name"]
    assert first["packPreview"]["agentKey"]

    # Save the unsaved draft manifest as a custom template.
    draft = _minimal_pack()
    created = client.post("/api/business-packs/templates", json={
        "pack": draft, "name": "Draft snapshot", "description": "Saved from the workbench", "tags": ["draft"],
    })
    assert created.status_code == 201, created.text
    saved = created.json()
    template_id = saved["id"]
    assert template_id.startswith(CUSTOM_PREFIX) and saved["source"] == "custom"
    assert saved["name"] == "Draft snapshot" and saved["tags"] == ["draft"]

    # Save by saved pack id as well (built-in pack manifest).
    by_pack_id = client.post("/api/business-packs/templates", json={"packId": "research-brief"})
    assert by_pack_id.status_code == 201, by_pack_id.text
    assert by_pack_id.json()["name"] == "调研简报"
    assert client.post("/api/business-packs/templates", json={"packId": "missing-pack"}).status_code == 404
    assert client.post("/api/business-packs/templates", json={}).status_code == 400

    # A manifest that validates but does not compile is rejected (400).
    uncompilable = _minimal_pack(uiComponents=["missing-widget"])
    rejected = client.post("/api/business-packs/templates", json={"pack": uncompilable})
    assert rejected.status_code == 400, rejected.text
    assert rejected.json()["detail"]["code"] == "business_pack_invalid"

    # The listing now includes both custom templates.
    after_save = client.get("/api/business-packs/templates").json()["templates"]
    custom = [item for item in after_save if item["source"] == "custom"]
    assert {item["id"] for item in custom} == {template_id, by_pack_id.json()["id"]}

    # Install the draft template under a new identity.
    installed = client.post(f"/api/business-packs/templates/{template_id}/install", json=_identity())
    assert installed.status_code == 200, installed.text
    body = installed.json()
    assert body["templateId"] == template_id and body["source"] == "custom"
    assert body["pack"]["id"] == "sample-business-clone"
    assert body["pack"]["agentKey"] == "sample-agent-clone"
    compiled = client.post("/api/business-packs/compile", json={"pack": body["pack"]})
    assert compiled.status_code == 200, compiled.text

    # Built-in install works too, and cloning does not mutate the template.
    builtin_install = client.post("/api/business-packs/templates/research-brief/install", json=_identity(
        id="research-clone", name="Research Clone", agentKey="research-clone-agent", agentName="Research Clone Agent",
    ))
    assert builtin_install.status_code == 200, builtin_install.text
    assert builtin_install.json()["source"] == "builtin"
    assert builtin_install.json()["pack"]["id"] == "research-clone"
    assert builtin_install.json()["pack"]["presentation"]["displayName"] == "调研简报官"
    assert client.post("/api/business-packs/compile", json={"pack": builtin_install.json()["pack"]}).status_code == 200
    again = client.get("/api/business-packs/templates").json()["templates"]
    assert [item["id"] for item in again if item["source"] == "builtin"] == builtin_ids

    # Conflicts: existing pack id, existing agent key; unknown template; bad identity.
    conflict = client.post("/api/business-packs/templates/research-brief/install", json=_identity(id="travel-roadbook"))
    assert conflict.status_code == 409, conflict.text
    assert conflict.json()["detail"]["code"] == "template_id_conflict"
    key_conflict = client.post(f"/api/business-packs/templates/{template_id}/install", json=_identity(agentKey="existing-agent"))
    assert key_conflict.status_code == 409, key_conflict.text
    assert key_conflict.json()["detail"]["code"] == "template_agent_key_conflict"
    assert client.post("/api/business-packs/templates/unknown-template/install", json=_identity()).status_code == 404
    assert client.post(f"/api/business-packs/templates/{template_id}/install", json=_identity(id="Bad Id")).status_code == 422

    # Delete: built-in read-only, custom allowed once, then 404.
    assert client.delete("/api/business-packs/templates/research-brief").status_code == 403
    deleted = client.delete(f"/api/business-packs/templates/{template_id}")
    assert deleted.status_code == 200, deleted.text
    assert deleted.json() == {"deleted": True, "id": template_id}
    assert client.delete(f"/api/business-packs/templates/{template_id}").status_code == 404
    remaining = client.get("/api/business-packs/templates").json()["templates"]
    assert template_id not in [item["id"] for item in remaining]


def test_template_model_request_rejects_unknown_fields():
    with pytest.raises(Exception):
        template_service.SaveTemplateRequest.model_validate({"packId": "research-brief", "unknown": True})
    with pytest.raises(Exception):
        InstallTemplateRequest.model_validate({**_identity(), "extraField": 1})
    request = template_service.SaveTemplateRequest.model_validate({"packId": "research-brief", "tags": ["a"]})
    assert request.pack is None and request.name == "" and request.tags == ["a"]
