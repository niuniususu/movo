"""Personal memory item management and tenant/user isolation without a live server.

These tests drive the real route and store code against an in-memory collection
that implements only the Mongo query subset used by the memory module. They are
hermetic: no MongoDB server, network, login service or LLM is required.
Real-server coverage lives in test_personal_memory.py (requires a real MongoDB).
"""
import asyncio
from copy import deepcopy
from datetime import datetime, timezone

from bson import ObjectId
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from pymongo.errors import DuplicateKeyError

from app.memory import digest, provenance, reconcile, routes
from app.memory.personal import Personal


def _matches(doc, query):
    for key, expected in query.items():
        value = doc.get(key)
        if isinstance(expected, dict):
            if "$in" in expected:
                if value not in expected["$in"]:
                    return False
            else:
                return False
        elif value != expected:
            return False
    return True


class _Result:
    def __init__(self, matched=0, upserted=None):
        self.matched_count = matched
        self.upserted_id = upserted


class _Cursor:
    def __init__(self, rows):
        self.rows = rows

    def __aiter__(self):
        self._iter = iter(self.rows)
        return self

    async def __anext__(self):
        try:
            return next(self._iter)
        except StopIteration:
            raise StopAsyncIteration

    async def to_list(self, length=None):
        return list(self.rows) if length is None else list(self.rows[:length])


def _project(doc, projection):
    if not projection:
        return doc
    kept = {key: doc[key] for key in projection if key in doc}
    kept.setdefault("_id", doc["_id"])
    return kept


class _Collection:
    def __init__(self):
        self.docs = {}

    def _find(self, query):
        return [doc for doc in self.docs.values() if _matches(doc, query)]

    async def find_one(self, query, projection=None):
        rows = self._find(query)
        return _project(deepcopy(rows[0]), projection) if rows else None

    def find(self, query, projection=None):
        return _Cursor([_project(deepcopy(doc), projection) for doc in self._find(query)])

    async def replace_one(self, query, doc, upsert=False):
        rows = self._find(query)
        if rows:
            stored = deepcopy(doc)
            stored["_id"] = rows[0]["_id"]
            self.docs[stored["_id"]] = stored
            return _Result(matched=1)
        if not upsert:
            return _Result()
        if doc.get("_id") in self.docs:
            raise DuplicateKeyError("duplicate _id")
        self.docs[doc["_id"]] = deepcopy(doc)
        return _Result(upserted=doc["_id"])


class _DB:
    def __init__(self):
        self.personal_memory = _Collection()
        self.chat_sessions = _Collection()


def _run(coro):
    return asyncio.run(coro)


def _session(db, tenant, user, title):
    sid = ObjectId()
    db.chat_sessions.docs[sid] = {"_id": sid, "main_id": tenant, "user_id": user, "title": title}
    return str(sid)


def _seed(db, tenant, user, *, enabled=True, version=1, items=None, **extra):
    doc = {"_id": digest.identity(tenant, user), "main_id": tenant, "user_id": user,
           "enabled": enabled, "version": version, "items": [] if items is None else items, **extra}
    db.personal_memory.docs[doc["_id"]] = doc
    return doc


def _leaf(**overrides):
    base = {
        "id": "auto-1", "source": "automatic", "event": "evt-1", "headline": "Concise replies",
        "content": "Keep replies short and lead with the answer.",
        "episode": "User asked for shorter updates during a budget review.",
        "session": None, "seq": 3, "at": 1766000000.0, "quote": "Please keep it brief",
        "kind": "preference", "support": 1, "action": "add", "uncertain": False,
        "outcome": "uncertain", "core": True, "updated": "2026-12-18T10:00:00+00:00",
    }
    base.update(overrides)
    return base


def _iso(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat()


def test_owner_view_exposes_sources_and_degrades_unknown_fields():
    db = _DB()
    own_session = _session(db, "tenant-a", "u1", "Budget review")
    foreign_session = _session(db, "tenant-b", "u1", "Other tenant secret")
    items = [
        _leaf(id="auto-1", session=own_session),
        _leaf(id="auto-2", session=foreign_session, headline="Uses tables",
              content="Weekly reports should use tables.", kind="mystery_kind"),
        _leaf(id="auto-3", headline="Undecided format", content="The format is unresolved.",
              kind="preference", action="conflict", uncertain=True, support=1),
        _leaf(id="auto-4", headline="Tentative observation", content="One task used bullets.",
              kind="experience", action="provisional", support=1),
        _leaf(id="auto-5", headline="Confirmed habit", content="Starts with a summary.",
              support=2, action="confirm"),
        {"id": "manual-1", "content": "Manual line", "core": True, "source": "manual"},
    ]
    _seed(db, "tenant-a", "u1", version=3, items=items)
    store = Personal(db, "tenant-a", "u1")

    async def check():
        return await store.present(await store.read())

    payload = _run(check())
    assert payload["enabled"] is True and payload["version"] == 3
    assert payload["summary"].splitlines() == [
        "Concise replies", "Uses tables", "Undecided format",
        "Tentative observation", "Confirmed habit", "Manual line"]
    first, second, conflict, provisional, confirmed, manual = payload["items"]
    assert first["origin"] == "automatic" and first["kind"] == "preference"
    assert first["status"] == "active" and first["confirmed"] is False and first["support"] == 1
    assert first["episode"].startswith("User asked for shorter updates")
    assert first["sources"] == [{
        "session_id": own_session, "title": "Budget review", "time": _iso(1766000000.0),
        "kind": "preference", "status": "active", "support": 1, "confirmed": False,
        "outcome": "uncertain", "quote": "Please keep it brief",
        "episode": "User asked for shorter updates during a budget review.",
    }]
    # A title lookup is scoped to the owner; a corrupt foreign reference stays blank.
    assert second["kind"] is None and second["sources"][0]["kind"] is None
    assert second["sources"][0]["session_id"] == foreign_session
    assert second["sources"][0]["title"] is None
    assert conflict["status"] == "unresolved" and conflict["confirmed"] is False
    assert provisional["status"] == "provisional"
    assert confirmed["status"] == "active" and confirmed["confirmed"] is True and confirmed["support"] == 2
    # Manual text never pretends to know where it came from.
    assert manual["origin"] == "manual" and manual["sources"] == [] and manual["kind"] is None
    assert manual["episode"] == "" and manual["updated"] is None


def test_http_item_management_is_isolated_by_tenant_and_user(monkeypatch):
    db = _DB()
    alice_session = _session(db, "tenant-a", "u1", "Budget review")
    _seed(db, "tenant-a", "u1", version=3, items=[
        _leaf(id="alice-item", session=alice_session),
        {"id": "alice-second", "content": "Second memory", "core": True, "source": "manual"},
    ])
    _seed(db, "tenant-a", "u2", version=1, items=[_leaf(id="u2-item", headline="Sibling fact",
                                                     content="Sibling fact", session=None)])
    _seed(db, "tenant-b", "u1", version=1, items=[_leaf(id="bob-item", session=alice_session)])
    before = {key: deepcopy(doc) for key, doc in db.personal_memory.docs.items()}

    app = FastAPI()
    app.include_router(routes.router, prefix="/api")
    identities = {"alice": ("tenant-a", "u1"), "sibling": ("tenant-a", "u2"),
                  "bob": ("tenant-b", "u1")}

    async def auth(token):
        token = str(token or "").removeprefix("Bearer ").strip()
        if token not in identities:
            raise HTTPException(401)
        tenant, user = identities[token]
        return {"main_id": tenant, "user": {"_id": user}}

    monkeypatch.setattr(routes, "get_db", lambda: db)
    monkeypatch.setattr(routes, "resolve_session_user", auth)

    async def check():
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            path = "/api/memory"
            assert (await client.get(path)).status_code == 401
            client.headers["Authorization"] = "Bearer alice"
            got = (await client.get(path)).json()
            assert got["enabled"] is True and got["version"] == 3
            assert [item["id"] for item in got["items"]] == ["alice-item", "alice-second"]
            assert got["items"][0]["sources"][0]["title"] == "Budget review"
            assert got["items"][1]["sources"] == []
            version = got["version"]

            # Forged identity fields and malformed payloads are rejected.
            for extra in ({"user_id": "u2"}, {"main_id": "tenant-b"}, {"owner": "u2"}):
                body = {"action": "summary", "version": version, "content": "Forged", **extra}
                assert (await client.post(path, json=body)).status_code == 422
            for body in (
                {"action": "forget", "version": version},
                {"action": "edit_item", "version": version, "item_id": "alice-item", "content": "   "},
                {"action": "edit_item", "version": version, "item_id": "alice-item", "content": "x" * 2401},
                {"action": "edit_item", "version": version, "item_id": "", "content": "Valid"},
                {"action": "edit_item", "version": version, "item_id": "alice-item", "content": "Second memory"},
                {"action": "delete_item", "version": version, "item_id": ""},
                {"action": "delete_item", "version": version, "item_id": ["alice-item"]},
                {"action": "edit_item", "version": -1, "item_id": "alice-item", "content": "Valid"},
                {"action": "edit_item", "version": version, "item_id": "missing", "content": "Valid"},
            ):
                response = await client.post(path, json=body)
                expected = 404 if body.get("item_id") == "missing" else 422
                assert response.status_code == expected, body
            assert (await client.get(path)).json()["items"][0]["content"] == ("Keep replies short and lead "
                                                                             "with the answer.")

            # A sibling user cannot read or address Alice's entries.
            client.headers["Authorization"] = "Bearer sibling"
            sibling = (await client.get(path)).json()
            assert [item["id"] for item in sibling["items"]] == ["u2-item"]
            assert "Budget review" not in str(sibling) and "alice-item" not in str(sibling)
            for key in ("edit_item", "delete_item"):
                body = {"action": key, "version": sibling["version"], "item_id": "alice-item"}
                if key == "edit_item":
                    body["content"] = "Hijacked"
                assert (await client.post(path, json=body)).status_code == 404
                body["version"] = version
                assert (await client.post(path, json=body)).status_code == 409
            # Same user id in another tenant sees only its own row and no foreign title.
            client.headers["Authorization"] = "Bearer bob"
            bob = (await client.get(path)).json()
            assert [item["id"] for item in bob["items"]] == ["bob-item"]
            assert bob["items"][0]["sources"][0]["title"] is None
            body = {"action": "delete_item", "version": bob["version"], "item_id": "alice-item"}
            assert (await client.post(path, json=body)).status_code == 404
            body["version"] = version
            assert (await client.post(path, json=body)).status_code == 409
            for key, expected in (("tenant-a", "u1"), ("tenant-a", "u2"), ("tenant-b", "u1")):
                assert db.personal_memory.docs[digest.identity(key, expected)] == before[
                    digest.identity(key, expected)]

            # The owner can edit one entry; version, summary line and detail move together.
            client.headers["Authorization"] = "Bearer alice"
            response = await client.post(path, json={
                "action": "edit_item", "version": version, "item_id": "alice-item",
                "content": "  Lead   with the   answer  "})
            assert response.status_code == 200
            edited = response.json()
            assert edited["version"] == version + 1
            assert edited["summary"] == "Lead with the answer\nSecond memory"
            item = edited["items"][0]
            assert item["headline"] == item["content"] == "Lead with the answer"
            assert item["edited"] is True and item["status"] == "active" and item["confirmed"] is True
            assert item["sources"][0]["title"] == "Budget review"
            assert item["sources"][0]["quote"] == "Please keep it brief"
            # A stale version cannot overwrite the edit.
            stale = await client.post(path, json={
                "action": "edit_item", "version": version, "item_id": "alice-item", "content": "Stale"})
            assert stale.status_code == 409
            assert (await client.get(path)).json()["items"][0]["content"] == "Lead with the answer"

            # Turning memory off stops learning/recall but keeps every item visible.
            response = await client.post(path, json={"action": "disable", "version": edited["version"]})
            assert response.status_code == 200
            disabled = response.json()
            assert disabled["enabled"] is False
            assert [item["id"] for item in disabled["items"]] == ["alice-item", "alice-second"]
            assert await Personal(db, "tenant-a", "u1").active() == {}
            response = await client.post(path, json={"action": "enable", "version": disabled["version"]})
            restored = response.json()
            assert restored["enabled"] is True
            assert [item["id"] for item in restored["items"]] == ["alice-item", "alice-second"]

            # Deleting one entry removes only that line; legacy summary actions still work.
            response = await client.post(path, json={
                "action": "delete_item", "version": restored["version"], "item_id": "alice-item"})
            assert response.status_code == 200
            remaining = response.json()
            assert [item["id"] for item in remaining["items"]] == ["alice-second"]
            assert remaining["summary"] == "Second memory"
            response = await client.post(path, json={
                "action": "delete_item", "version": remaining["version"], "item_id": "missing"})
            assert response.status_code == 404
            response = await client.post(path, json={
                "action": "summary", "version": remaining["version"], "content": "Alpha\nBeta"})
            assert response.status_code == 200
            summary_state = response.json()
            assert [item["origin"] for item in summary_state["items"]] == ["manual", "manual"]
            assert all(item["sources"] == [] for item in summary_state["items"])
            assert summary_state["summary"] == "Alpha\nBeta"
            response = await client.post(path, json={
                "action": "summary", "version": summary_state["version"], "content": "Alpha"})
            assert response.json()["summary"] == "Alpha"
            response = await client.post(path, json={
                "action": "clear", "version": response.json()["version"]})
            cleared = response.json()
            assert cleared["items"] == [] and cleared["summary"] == ""
            bob_doc = db.personal_memory.docs[digest.identity("tenant-b", "u1")]
            assert bob_doc["items"][0]["id"] == "bob-item"

    _run(check())


def test_edit_and_delete_conflicts_do_not_mutate_state():
    db = _DB()
    sid = _session(db, "a", "u", "Notes")
    _seed(db, "a", "u", version=4, items=[_leaf(id="one", session=sid)])
    store = Personal(db, "a", "u")
    before = deepcopy(db.personal_memory.docs[digest.identity("a", "u")])

    async def check():
        for action in ("edit_item", "delete_item"):
            kwargs = {"content": "New"} if action == "edit_item" else {}
            try:
                await store.change(3, action, item_id="one", **kwargs)
                raise AssertionError("stale version must fail")
            except HTTPException as exc:
                assert exc.status_code == 409
        assert db.personal_memory.docs[digest.identity("a", "u")] == before
        state = await store.change(4, "edit_item", item_id="one", content="Replacement")
        assert state["version"] == 5 and state["changed_at"] > 0
        try:
            await store.change(4, "delete_item", item_id="one")
            raise AssertionError("old version must fail after edit")
        except HTTPException as exc:
            assert exc.status_code == 409
        state = await store.change(5, "delete_item", item_id="one")
        assert state["items"] == [] and state["version"] == 6
        payload = await store.present(state)
        assert payload["summary"] == "" and payload["items"] == []

    _run(check())


def test_edit_aligns_summary_details_and_blocks_automated_overwrite():
    db = _DB()
    sid = _session(db, "a", "u", "Reports")
    leaf = _leaf(id="leaf-1", session=sid)
    other = _leaf(id="leaf-2", session=sid, headline="Include dates", content="Include dates.")
    _seed(db, "a", "u", version=1, items=[
        _leaf(id="edited-auto", session=sid, headline="Old headline", content="Old detail",
              episode="Old reason", action="provisional", uncertain=True),
        {"id": "group-1", "source": "automatic", "core": False, "headline": "Grouped",
         "content": "Grouped", "sources": [leaf, other]},
    ])
    store = Personal(db, "a", "u")

    async def check():
        state = await store.change(1, "edit_item", item_id="edited-auto", content="User wording")
        item = next(row for row in state["items"] if row["id"] == "edited-auto")
        assert item["headline"] == item["content"] == "User wording"
        assert item["edited"] is True and item["uncertain"] is False and item["action"] == "confirm"
        assert item["episode"] == "Old reason" and item["quote"] == "Please keep it brief"
        assert digest.summary(state).splitlines() == ["User wording", "Grouped"]
        facts = [{"action": "update", "replace": 0, "headline": "Automated override",
                  "quote": "Please keep it brief", "kind": "preference", "core": True}]
        updated, saved = reconcile.apply(state["items"], facts, "evt-new", "conv",
                                         {0: {"user": "Please keep it brief", "at": 1800000000.0}})
        assert saved == []
        assert not any(digest.line(row) == "Automated override" for row in updated)
        state = await store.change(2, "edit_item", item_id="group-1", content="User grouped wording")
        group = next(row for row in state["items"] if row["id"] == "group-1")
        assert group["headline"] == group["content"] == "User grouped wording"
        assert group["edited"] is True and len(group["sources"]) == 2
        assert all(child["content"] == "User grouped wording" and child["edited"] for child in group["sources"])
        assert all(child["quote"] and child["episode"] for child in group["sources"])
        assert digest.summary(state).splitlines() == ["User wording", "User grouped wording"]
        # Every underlying leaf is protected from automatic updates as well.
        group = next(row for row in state["items"] if row["id"] == "group-1")
        facts = [{"action": "update", "replace": 0, "headline": "Automated override",
                  "quote": "Please keep it brief", "kind": "preference", "core": True}]
        updated, saved = reconcile.apply(group["sources"], facts, "evt-new", "conv",
                                         {0: {"user": "Please keep it brief", "at": 1800000000.0}})
        assert saved == []
        assert not any(digest.line(row) == "Automated override" for row in updated)
        # A later summary revision keeps provenance for unchanged lines and drops removed ones.
        rows = digest.revise(state["items"], "User grouped wording\nA new manual line")
        assert [digest.line(row) for row in rows] == ["User grouped wording", "A new manual line"]
        assert rows[0]["sources"][0]["session"] == sid and rows[1]["source"] == "manual"

    _run(check())


def test_legacy_summary_only_and_unstructured_rows_degrade_honestly():
    db = _DB()
    key = digest.identity("a", "u")
    db.personal_memory.docs[key] = {
        "_id": key, "main_id": "a", "user_id": "u", "enabled": True, "version": 7,
        "summary": "Old one\n\nOld two",
    }
    store = Personal(db, "a", "u")

    async def check():
        payload = await store.present(await store.read())
        assert payload["version"] == 7 and payload["enabled"] is True
        assert payload["summary"] == "Old one\nOld two"
        assert [item["headline"] for item in payload["items"]] == ["Old one", "Old two"]
        for item in payload["items"]:
            assert item["origin"] == "legacy" and item["sources"] == [] and item["kind"] is None
            assert item["episode"] == "" and item["updated"] is None
        # Reading never rewrites the stored legacy document.
        assert "items" not in db.personal_memory.docs[key]
        first, second = (item["id"] for item in payload["items"])
        state = await store.change(7, "edit_item", item_id=first, content="Old one fixed")
        payload = await store.present(state)
        assert payload["version"] == 8 and payload["summary"] == "Old one fixed\nOld two"
        assert payload["items"][0]["origin"] == "legacy" and payload["items"][0]["edited"] is True
        assert "summary" not in db.personal_memory.docs[key]
        state = await store.change(8, "delete_item", item_id=second)
        assert [item["headline"] for item in state["items"]] == ["Old one fixed"]
        await store.change(9, "clear")
        assert "summary" not in db.personal_memory.docs[key]
        assert (await store.present(await store.read()))["summary"] == ""

    _run(check())

    # Mixed documents: missing ids/sources, plain strings and unknown kinds never crash.
    other_key = digest.identity("b", "u")
    db.personal_memory.docs[other_key] = {
        "_id": other_key, "main_id": "b", "user_id": "u", "enabled": True, "version": 2,
        "items": ["Plain legacy string", {"content": "No id or source", "core": True},
                  {"id": "unknown", "source": "automatic", "headline": "Mystery",
                   "content": "Mystery detail", "kind": "mystery_kind", "updated": "not-a-date"}],
    }
    second_store = Personal(db, "b", "u")
    payload = _run(second_store.present(_run(second_store.read())))
    assert [item["headline"] for item in payload["items"]] == ["Plain legacy string", "No id or source", "Mystery"]
    assert [item["origin"] for item in payload["items"]] == ["legacy", "unknown", "automatic"]
    assert all(item["sources"] == [] and item["kind"] is None for item in payload["items"])
    assert all(item["id"] for item in payload["items"])
    assert payload["items"][2]["updated"] is None
    assert digest.summary({"items": [], "summary": "Fallback"}) == "Fallback"
    assert _run(second_store.present(_run(second_store.read()))) == payload


def test_disable_preserves_items_and_clears_active_recall_state():
    db = _DB()
    _seed(db, "a", "u", enabled=True, version=0, items=[_leaf(id="kept")])
    store = Personal(db, "a", "u")

    async def check():
        assert (await store.active())["items"][0]["id"] == "kept"
        state = await store.change(0, "disable")
        assert state["enabled"] is False and state["items"][0]["id"] == "kept"
        assert await store.active() == {}
        state = await store.change(1, "enable")
        assert state["enabled"] is True and (await store.active())["items"][0]["id"] == "kept"

    _run(check())
