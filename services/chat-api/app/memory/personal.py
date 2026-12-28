from datetime import datetime, timezone

from bson import ObjectId
from fastapi import HTTPException
from pymongo.errors import DuplicateKeyError

from . import provenance
from .digest import identity, line, revise, summary

LEGACY_SOURCE = "legacy"


def _materialize(state):
    """Give legacy summary-only rows stable ids and an honest `legacy` origin."""
    items = []
    raw = state.get("items")
    for index, row in enumerate(raw if isinstance(raw, list) else []):
        if isinstance(row, dict):
            headline = row.get("headline")
            text = headline if isinstance(headline, str) and headline.strip() else row.get("content")
            if not isinstance(text, str) or not text.strip():
                continue
            if not isinstance(row.get("id"), str) or not row["id"]:
                row["id"] = identity("memory-item", index, text.strip())
            items.append(row)
        elif isinstance(row, str) and row.strip():
            text = row.strip()
            items.append({"id": identity("legacy-item", index, text), "headline": text,
                          "content": text, "core": True, "source": LEGACY_SOURCE})
    if not items and isinstance(state.get("summary"), str):
        lines = dict.fromkeys(x.strip() for x in state["summary"].splitlines() if x.strip())
        items = [{"id": identity("legacy-summary", index, text), "headline": text,
                  "content": text, "core": True, "source": LEGACY_SOURCE}
                 for index, text in enumerate(lines)]
    state["items"] = items
    return state


class Personal:
    def __init__(self, db, tenant, user):
        self.db = db
        self.rows = db.personal_memory
        self.scope = {"_id": identity(tenant, user), "main_id": tenant, "user_id": user}

    async def active(self):
        state = await self.rows.find_one({**self.scope, "enabled": True})
        return _materialize(state) if state else {}

    async def read(self):
        state = await self.rows.find_one(self.scope)
        if not state:
            return {**self.scope, "enabled": False, "version": 0, "items": []}
        return _materialize(state)

    async def commit(self, state):
        version = state["version"]
        state["version"] += 1
        # Structured items are canonical; a legacy summary string never lingers.
        state.pop("summary", None)
        try:
            result = await self.rows.replace_one({**self.scope, "version": version}, state, upsert=version == 0)
        except DuplicateKeyError:
            raise HTTPException(409, "Concurrent memory update")
        if not result.matched_count and not result.upserted_id:
            raise HTTPException(409, "Concurrent memory update")
        return state

    async def _titles(self, items):
        sessions = [value for value in provenance.source_sessions(items) if ObjectId.is_valid(value)]
        if not sessions:
            return {}
        rows = await self.db.chat_sessions.find({
            "_id": {"$in": [ObjectId(value) for value in sessions]},
            "main_id": self.scope["main_id"], "user_id": self.scope["user_id"],
        }, {"title": 1}).to_list(length=None)
        titles = {}
        for row in rows:
            title = row.get("title")
            if isinstance(title, str) and title.strip():
                titles[str(row["_id"])] = title.strip()
        return titles

    async def present(self, state):
        items = state.get("items") or []
        payload = view(state)
        payload["items"] = provenance.build(items, await self._titles(items))
        return payload

    async def change(self, version, action, *, content="", item_id=""):
        state = await self.read()
        if state["version"] != version:
            raise HTTPException(409, "Memory changed. Refresh and retry.")
        now = datetime.now(timezone.utc).timestamp()
        if action in ("enable", "disable"):
            state["enabled"] = action == "enable"
        elif action == "clear":
            state["items"] = []
            state.pop("learned", None)
            state.pop("organized", None)
            state.pop("summary", None)
        elif action == "summary":
            rows = revise(state.get("items") or [], content)
            if not rows or len(rows) > 300 or any(len(x["content"]) > 2400 for x in rows):
                raise HTTPException(422, "Invalid memory summary")
            state["items"] = rows
            state.pop("summary", None)
        elif action == "edit_item":
            text = " ".join(content.split()) if isinstance(content, str) else ""
            if not isinstance(item_id, str) or not item_id or len(item_id) > 128 or not text or len(text) > 2400:
                raise HTTPException(422, "Invalid memory item")
            target = next((x for x in state["items"] if x.get("id") == item_id), None)
            if target is None:
                raise HTTPException(404, "Memory item not found")
            if any(x is not target and line(x) == text for x in state["items"]):
                raise HTTPException(422, "Duplicate memory item")
            # One edited statement replaces both the summary line and the detail.
            target["headline"] = text
            target["content"] = text
            target["edited"] = True
            target["uncertain"] = False
            target["action"] = "confirm"
            target["updated"] = datetime.now(timezone.utc).isoformat()
            for child in target.get("sources") or []:
                if isinstance(child, dict):
                    child["headline"] = text
                    child["content"] = text
                    child["edited"] = True
                    child["uncertain"] = False
                    child["action"] = "confirm"
            state.pop("summary", None)
        elif action == "delete_item":
            if not isinstance(item_id, str) or not item_id or len(item_id) > 128:
                raise HTTPException(422, "Invalid memory item")
            rows = [x for x in state["items"] if x.get("id") != item_id]
            if len(rows) == len(state["items"]):
                raise HTTPException(404, "Memory item not found")
            state["items"] = rows
            state.pop("summary", None)
        else:
            raise HTTPException(422, "Invalid action")
        state["changed_at"] = now
        return await self.commit(state)


def view(state):
    return {"enabled": bool(state.get("enabled")), "version": state.get("version", 0), "summary": summary(state)}
