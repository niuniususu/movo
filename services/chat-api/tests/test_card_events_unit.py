"""Event block validation + submit_action for a2ui/component blocks (in-memory fake DB)."""
from __future__ import annotations

import copy
import unittest
from datetime import datetime, timezone

from app.movo_ui import blocks


class FakeCollection:
    def __init__(self):
        self.docs: dict[str, dict] = {}

    def _match(self, doc, query):
        for key, value in query.items():
            if "." in key:
                cur = doc
                for part in key.split("."):
                    cur = cur.get(part) if isinstance(cur, dict) else None
                if cur != value:
                    return False
            elif doc.get(key) != value:
                return False
        return True

    async def find_one(self, query):
        for doc in self.docs.values():
            if self._match(doc, query):
                return copy.deepcopy(doc)
        return None

    async def find_one_and_update(self, flt, update, upsert=False, return_document=None):
        target = None
        for doc in self.docs.values():
            if self._match(doc, flt):
                target = doc
                break
        if target is None:
            if not upsert:
                return None
            target = copy.deepcopy(flt)
            self.docs[target["_id"]] = target
        doc = target
        for field, value in (update.get("$set") or {}).items():
            doc[field] = copy.deepcopy(value)
        for field, value in (update.get("$inc") or {}).items():
            doc[field] = int(doc.get(field) or 0) + value
        for field, spec in (update.get("$push") or {}).items():
            doc.setdefault(field, []).extend(copy.deepcopy(spec.get("$each") or []))
        for field, value in (update.get("$setOnInsert") or {}).items():
            doc.setdefault(field, copy.deepcopy(value))
        return copy.deepcopy(doc)


class EventBlockTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.coll = FakeCollection()
        self._orig = blocks._collection
        blocks._collection = lambda: self.coll

    async def asyncTearDown(self):
        blocks._collection = self._orig

    def _a2ui(self, **over):
        raw = {
            "id": "a2ui_call_1", "type": "a2ui", "state": "pending",
            "meta": {"title": "收入"},
            "payload": {"surfaces": [{"surfaceId": "s1", "components": {"root": {"id": "root", "component": "Text", "text": "hi"}}}], "presentation": "card"},
        }
        raw.update(over)
        return raw

    def _component(self, **over):
        raw = {
            "id": "comp_trip_1", "type": "component", "state": "pending",
            "meta": {"title": "出行方案比选"},
            "payload": {"componentId": "trip-options", "dataRef": "pay_1"},
        }
        raw.update(over)
        return raw

    async def _upsert(self, raw):
        return await blocks.upsert_block(raw, main_id="m1", user_id="u1", conversation_id="c1", message_id="msg1", agent_key="travel-roadbook")

    async def test_a2ui_block_roundtrip_and_event(self):
        saved = await self._upsert(self._a2ui())
        self.assertEqual(saved["type"], "a2ui")
        self.assertEqual(saved["state"], "pending")
        updated = await blocks.submit_action(
            "a2ui_call_1",
            {"actionKey": "confirm", "values": {"surfaceId": "s1", "sourceComponentId": "btn", "context": {"range": "H1"}}},
            principal=type("P", (), {"main_id": "m1", "user_id": "u1", "kind": "user"})(),
        )
        self.assertEqual(updated["state"], "submitted")
        self.assertEqual(updated["response"]["actionKey"], "confirm")
        self.assertEqual(updated["response"]["values"]["context"], {"range": "H1"})
        self.assertEqual(updated["version"], 2)
        # resubmission replaces the response and stays submitted
        again = await blocks.submit_action(
            "a2ui_call_1",
            {"actionKey": "confirm", "values": {"surfaceId": "s1"}},
            principal=type("P", (), {"main_id": "m1", "user_id": "u1", "kind": "user"})(),
        )
        self.assertEqual(again["state"], "submitted")
        self.assertEqual(again["version"], 3)
        self.assertEqual(again["response"]["values"], {"surfaceId": "s1"})

    async def test_component_event_and_validation(self):
        await self._upsert(self._component())
        principal = type("P", (), {"main_id": "m1", "user_id": "u1", "kind": "user"})()
        updated = await blocks.submit_action(
            "comp_trip_1",
            {"actionKey": "select", "values": {"componentId": "trip-options", "action": "select", "data": {"id": "A"}}},
            principal=principal,
        )
        self.assertEqual(updated["state"], "submitted")
        self.assertEqual(updated["response"]["values"]["data"], {"id": "A"})
        with self.assertRaises(blocks.BlockError) as ctx:
            await blocks.submit_action("comp_trip_1", {"actionKey": "select", "values": {"componentId": "other"}}, principal=principal)
        self.assertEqual(ctx.exception.code, "component_mismatch")

    async def test_a2ui_surface_validation(self):
        await self._upsert(self._a2ui())
        principal = type("P", (), {"main_id": "m1", "user_id": "u1", "kind": "user"})()
        with self.assertRaises(blocks.BlockError) as ctx:
            await blocks.submit_action("a2ui_call_1", {"actionKey": "confirm", "values": {"surfaceId": "nope"}}, principal=principal)
        self.assertEqual(ctx.exception.code, "surface_mismatch")

    async def test_display_only_a2ui_can_still_receive_event(self):
        await self._upsert(self._a2ui(id="a2ui_call_2", state="done"))
        principal = type("P", (), {"main_id": "m1", "user_id": "u1", "kind": "user"})()
        updated = await blocks.submit_action("a2ui_call_2", {"actionKey": "confirm", "values": {"surfaceId": "s1"}}, principal=principal)
        self.assertEqual(updated["state"], "submitted")

    async def test_component_event_action_kind_is_valid(self):
        raw = self._component(actions=[{"key": "select", "label": "选择", "kind": "component_event"}])
        saved = await self._upsert(raw)
        self.assertEqual(saved["actions"][0]["kind"], "component_event")


if __name__ == "__main__":
    unittest.main()
