"""Business agent <-> DSH plugin binding through the admin API.

``pluginIds`` on create/patch binds installation ids from the tenant's
``dsh_plugin_installations``. Unknown / cross-tenant ids are rejected with 400;
the publish snapshot pins the binding so activating an older version restores
the old plugin binding. An empty list means "no binding" (all enabled plugins).
"""

from __future__ import annotations

from copy import deepcopy

from bson import ObjectId
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes import business_agents


def _matches(row: dict, query: dict) -> bool:
    for key, expected in query.items():
        value = row.get(key)
        if isinstance(expected, dict):
            if "$in" not in expected:
                raise AssertionError(f"unsupported query operator: {expected}")
            if value not in expected["$in"]:
                return False
        elif value != expected:
            return False
    return True


class Cursor:
    def __init__(self, rows):
        self.rows = list(rows)

    def sort(self, key_or_list, direction=None):
        specs = key_or_list if isinstance(key_or_list, list) else [(key_or_list, direction or 1)]
        for key, order in reversed(specs):
            self.rows.sort(key=lambda row: row.get(key), reverse=(order == -1))
        return self

    async def to_list(self, length=None):
        return self.rows if length is None else self.rows[:length]

    def __aiter__(self):
        async def generate():
            for row in self.rows:
                yield row

        return generate()


class Collection:
    def __init__(self, rows=None):
        self.rows = list(rows or [])

    def find(self, query, projection=None):
        return Cursor([deepcopy(row) for row in self.rows if _matches(row, query)])

    async def find_one(self, query):
        return next((deepcopy(row) for row in self.rows if _matches(row, query)), None)

    async def insert_one(self, doc):
        self.rows.append(deepcopy(doc))

    async def update_one(self, query, update):
        for row in self.rows:
            if _matches(row, query):
                row.update(deepcopy(update.get("$set", {})))
                return


P1 = ObjectId()
P2 = ObjectId()
FOREIGN = ObjectId()
OTHER_ENGINE = ObjectId()


def _client(monkeypatch):
    db = {
        business_agents.AGENTS: Collection(),
        business_agents.VERSIONS: Collection(),
        business_agents.PLUGINS: Collection([
            {"_id": P1, "main_id": "tenant-a", "owner_user_id": "", "engine": "dsh", "name": "alpha", "version": "1.0.0"},
            {"_id": P2, "main_id": "tenant-a", "owner_user_id": "", "engine": "dsh", "name": "beta", "version": "1.0.0"},
            {"_id": FOREIGN, "main_id": "tenant-b", "owner_user_id": "", "engine": "dsh", "name": "foreign", "version": "1.0.0"},
            {"_id": OTHER_ENGINE, "main_id": "tenant-a", "owner_user_id": "", "engine": "other", "name": "other", "version": "1.0.0"},
        ]),
    }
    monkeypatch.setattr(business_agents, "get_db", lambda: db)
    app = FastAPI()
    app.include_router(business_agents.router, prefix="/api/business-agents")
    app.dependency_overrides[business_agents.get_current_admin_user] = lambda: {"main_id": "tenant-a", "username": "admin"}
    return TestClient(app), db


def _published_snapshot(db, key: str) -> dict:
    """Mirror chat-api ``load_published_agent``: the active agent's published version snapshot."""
    agent = next(row for row in db[business_agents.AGENTS].rows if row["key"] == key)
    assert agent["status"] == "active"
    version = int(agent["published_version"])
    row = next(
        r for r in db[business_agents.VERSIONS].rows
        if r["agent_id"] == agent["_id"] and r["version"] == version
    )
    return row["snapshot"]


def test_plugin_ids_create_patch_publish_and_activate_roundtrip(monkeypatch):
    client, db = _client(monkeypatch)
    with client:
        created = client.post("/api/business-agents", json={
            "key": "agent-a", "name": "Agent A", "pluginIds": [str(P1)],
        })
        assert created.status_code == 201, created.text
        body = created.json()
        assert body["pluginIds"] == [str(P1)]
        agent_id = body["id"]
        assert db[business_agents.AGENTS].rows[0]["plugin_ids"] == [str(P1)]

        patched = client.patch(f"/api/business-agents/{agent_id}", json={
            "pluginIds": [str(P2), str(P1), str(P1)],
        })
        assert patched.status_code == 200, patched.text
        assert patched.json()["pluginIds"] == [str(P2), str(P1)]
        assert client.get(f"/api/business-agents/{agent_id}").json()["pluginIds"] == [str(P2), str(P1)]

        # v1 binds only P1
        assert client.patch(f"/api/business-agents/{agent_id}", json={"pluginIds": [str(P1)]}).status_code == 200
        v1 = client.post(f"/api/business-agents/{agent_id}/publish")
        assert v1.status_code == 200 and v1.json()["publishedVersion"] == 1
        assert _published_snapshot(db, "agent-a")["plugin_ids"] == [str(P1)]

        # v2 binds P2 only
        assert client.patch(f"/api/business-agents/{agent_id}", json={"pluginIds": [str(P2)]}).status_code == 200
        v2 = client.post(f"/api/business-agents/{agent_id}/publish")
        assert v2.status_code == 200 and v2.json()["publishedVersion"] == 2
        assert _published_snapshot(db, "agent-a")["plugin_ids"] == [str(P2)]

        # activating v1 restores the old plugin binding for the runtime
        activated = client.post(f"/api/business-agents/{agent_id}/activate/1")
        assert activated.status_code == 200 and activated.json()["publishedVersion"] == 1
        assert _published_snapshot(db, "agent-a")["plugin_ids"] == [str(P1)]
        # ...without touching the draft's own binding
        assert client.get(f"/api/business-agents/{agent_id}").json()["pluginIds"] == [str(P2)]

        # disable / enable keep the binding untouched
        assert client.post(f"/api/business-agents/{agent_id}/disable").json()["status"] == "disabled"
        enabled = client.post(f"/api/business-agents/{agent_id}/enable")
        assert enabled.status_code == 200 and enabled.json()["status"] == "active"
        assert enabled.json()["pluginIds"] == [str(P2)]
        assert _published_snapshot(db, "agent-a")["plugin_ids"] == [str(P1)]


def test_empty_plugin_ids_means_unbound(monkeypatch):
    client, db = _client(monkeypatch)
    with client:
        body = client.post("/api/business-agents", json={"key": "agent-b", "name": "Agent B"}).json()
        assert body["pluginIds"] == []
        assert db[business_agents.AGENTS].rows[0]["plugin_ids"] == []
        agent_id = body["id"]
        assert client.patch(f"/api/business-agents/{agent_id}", json={"pluginIds": [str(P1)]}).json()["pluginIds"] == [str(P1)]
        cleared = client.patch(f"/api/business-agents/{agent_id}", json={"pluginIds": []})
        assert cleared.status_code == 200 and cleared.json()["pluginIds"] == []
        assert client.post(f"/api/business-agents/{agent_id}/publish").status_code == 200
        assert _published_snapshot(db, "agent-b")["plugin_ids"] == []


def test_unknown_or_foreign_plugin_id_is_rejected(monkeypatch):
    client, db = _client(monkeypatch)
    with client:
        for bad in [str(ObjectId()), str(FOREIGN), str(OTHER_ENGINE), "not-an-object-id"]:
            response = client.post("/api/business-agents", json={
                "key": "agent-c", "name": "Agent C", "pluginIds": [str(P1), bad],
            })
            assert response.status_code == 400, (bad, response.text)
            assert "unknown plugin id" in response.json()["detail"]
            assert db[business_agents.AGENTS].rows == []

        created = client.post("/api/business-agents", json={"key": "agent-c", "name": "Agent C", "pluginIds": [str(P1)]})
        agent_id = created.json()["id"]
        for bad in [str(ObjectId()), str(FOREIGN), "not-an-object-id"]:
            response = client.patch(f"/api/business-agents/{agent_id}", json={"pluginIds": [bad]})
            assert response.status_code == 400, (bad, response.text)
        assert db[business_agents.AGENTS].rows[0]["plugin_ids"] == [str(P1)]
        assert db[business_agents.AGENTS].rows[0]["draft_revision"] == 1
