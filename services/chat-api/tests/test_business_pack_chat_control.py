"""Conversational control of business-pack forms and gates (no pytest needed).

Run inside the chat-api container:
    python tests/test_business_pack_chat_control.py
"""
import copy
import os
import sys
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

_SERVICE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SERVICE_ROOT not in sys.path:
    sys.path.insert(0, _SERVICE_ROOT)

from app.business_pack_runtime import chat, guard
from app.enterprise_capabilities.roadbook import service
from app.enterprise_capabilities.runtime.contracts import CapabilityExecutionContext


def _context(tool_name: str = "") -> CapabilityExecutionContext:
    return CapabilityExecutionContext(
        tenant_id="tenant-a",
        user_id="user-a",
        conversation_id="conv-a",
        kernel_session_id="session-a",
        profile_version="profile-a",
        action_id="action-a",
        message_id="msg-a",
        tool_name=tool_name,
        turn_context={"agent_key": "travel-roadbook", "agent_version": 1},
    )


META = {
    "schemaVersion": 1, "packId": "travel-roadbook", "packVersion": "1.3.0", "fingerprint": "fp-chat",
    "mode": "composed",
    # Chat-edit linkage is declared by the pack manifest; the shared runtime
    # only executes it. This mirrors packs/travel-roadbook.json.
    "linkages": [{
        "id": "roadbook-config-plan", "source": "config-drawer", "target": "itinerary-plan",
        "fields": ["destination", "startDate", "days", "travelers", "budget", "pace", "transport", "notes", "interests"],
        "listFields": ["interests"], "templateField": "templateId", "templatePrefixes": ["rb-"],
        "dateRange": True, "reverse": True,
    }],
    "stages": [
        {"id": "plan-itinerary", "title": "确认行程", "role": "", "baseAgent": "", "tools": ["ui_block"], "uiBlocks": ["task", "config-drawer", "itinerary-plan"],
         "gate": {"type": "block-submitted", "blockType": "itinerary-plan", "actionKeys": ["confirm"], "description": "confirm"}},
        {"id": "generate-roadbook", "title": "生成路书", "role": "", "baseAgent": "", "tools": ["ui_block", "roadbook_generate"], "uiBlocks": ["task", "table"]},
    ],
}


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


def _setup(meta=META):
    db = FakeDB()
    state = {"blocks": []}

    async def fake_binding(tenant_id, conversation_id):
        return {"agent_key": "travel-roadbook", "agent_version": 1}

    async def fake_load(tenant_id, key):
        return {
            "key": key, "agent_id": "agent-1", "published_version": 1,
            "entry": {"businessPack": copy.deepcopy(meta)},
        }

    async def fake_blocks(conversation_id, **kwargs):
        return copy.deepcopy(state["blocks"])

    patches = [
        patch.object(guard, "get_db", lambda: db),
        patch.object(guard, "conversation_agent", fake_binding),
        patch.object(guard, "load_published_agent", fake_load),
        patch.object(guard.block_hub, "list_blocks", fake_blocks),
    ]
    for item in patches:
        item.start()
    return db, state, patches


def _stop(patches):
    for item in patches:
        item.stop()


class ConfirmStageTests(unittest.IsolatedAsyncioTestCase):
    async def test_chat_confirm_advances_gate_without_any_block(self):
        db, state, patches = _setup()
        try:
            result = await chat.confirm_stage(_context(), {"note": "用户说：确认，就这样"})
        finally:
            _stop(patches)
        self.assertTrue(result["success"], result)
        self.assertTrue(result["confirmed"])
        self.assertEqual(result["stageIndex"], 1)
        self.assertEqual(result["previousStageId"], "plan-itinerary")
        run = next(iter(db.runs.docs.values()))
        self.assertEqual(run["completedStages"][0]["source"], "chat")
        self.assertEqual(run["completedStages"][0]["actionKey"], "confirm")

    async def test_chat_confirm_marks_pending_plan_submitted_with_payload_values(self):
        db, state, patches = _setup()
        plan_payload = {"plan": {"title": "云南 6 天", "days": [{"title": "D1"}]}, "trip": {"destination": "云南", "days": 6}}
        state["blocks"] = [{
            "id": "plan-1", "type": "itinerary-plan", "family": "interaction", "state": "pending",
            "payload": plan_payload, "response": None,
        }]
        raw_doc = {
            "_id": "plan-1", "type": "itinerary-plan", "family": "interaction", "state": "pending",
            "main_id": "tenant-a", "user_id": "user-a", "conversationId": "conv-a", "payload": plan_payload,
        }
        recorded = {}

        async def fake_record(block_id, values, **kwargs):
            recorded.update({"block_id": block_id, "values": values, **kwargs})
            return {"id": block_id, "state": "submitted"}

        with patch.object(chat.block_hub, "get_block", AsyncMock(return_value=raw_doc)), \
                patch.object(chat.block_hub, "record_chat_submission", side_effect=fake_record):
            try:
                result = await chat.confirm_stage(_context(), {"blockId": "plan-1", "note": "确认"})
            finally:
                _stop(patches)
        self.assertTrue(result["success"], result)
        self.assertEqual(result["stageIndex"], 1)
        self.assertEqual(recorded["block_id"], "plan-1")
        self.assertEqual(recorded["action_key"], "confirm")
        self.assertEqual(recorded["values"]["decision"], "confirm")
        self.assertEqual(recorded["values"]["plan"], plan_payload["plan"])
        self.assertEqual(recorded["values"]["trip"]["days"], 6)

    async def test_chat_confirm_rejects_action_outside_gate(self):
        db, state, patches = _setup()
        try:
            result = await chat.confirm_stage(_context(), {"actionKey": "revise"})
        finally:
            _stop(patches)
        self.assertFalse(result["success"])
        self.assertEqual(result["code"], "invalid_action_key")
        self.assertEqual(result["allowedActionKeys"], ["confirm"])


class UpdateBlockTests(unittest.IsolatedAsyncioTestCase):
    async def test_chat_edit_updates_config_drawer_payload_and_values(self):
        raw_doc = {
            "_id": "cfg-1", "type": "config-drawer", "family": "interaction", "state": "pending",
            "main_id": "tenant-a", "user_id": "user-a", "conversationId": "conv-a",
            "payload": {
                "steps": [
                    {"id": "template", "kind": "template-gallery", "items": [
                        {"id": "rb-journal", "recommended": True}, {"id": "rb-ink", "recommended": False},
                    ]},
                    {"id": "config", "kind": "form", "fields": [
                        {"name": "days", "value": 5}, {"name": "budget", "value": ""},
                    ]},
                ],
            },
        }
        captured = {}

        async def fake_patch(block_id, **kwargs):
            captured.update({"block_id": block_id, **kwargs})
            return {"id": block_id, "type": "config-drawer", "state": "pending", "version": 2, "seq": 2}

        with patch.object(chat.block_hub, "get_block", AsyncMock(return_value=raw_doc)), \
                patch.object(chat.block_hub, "list_blocks", AsyncMock(return_value=[])), \
                patch.object(guard, "record_chat_edit", AsyncMock(return_value=True)), \
                patch.object(chat.block_hub, "patch_block_from_chat", side_effect=fake_patch):
            result = await chat.update_block_from_chat(_context(), {
                "blockId": "cfg-1", "fields": {"days": 6, "budget": "8000"}, "templateId": "rb-ink",
            })
        self.assertTrue(result["success"], result)
        steps = captured["payload_patch"]["steps"]
        self.assertEqual(steps[1]["fields"][0]["value"], 6)
        self.assertEqual(steps[1]["fields"][1]["value"], "8000")
        self.assertEqual(steps[0]["items"][1]["recommended"], True)
        self.assertEqual(captured["values_patch"]["templateId"], "rb-ink")
        self.assertEqual(captured["values_patch"]["fields"]["days"], 6)

    async def test_chat_edit_plan_replaces_plan_and_trip(self):
        raw_doc = {
            "_id": "plan-1", "type": "itinerary-plan", "family": "interaction", "state": "submitted",
            "main_id": "tenant-a", "user_id": "user-a", "conversationId": "conv-a",
            "payload": {"plan": {"days": [{"title": "D1"}]}, "trip": {"days": 5}},
        }
        captured = {}

        async def fake_patch(block_id, **kwargs):
            captured.update({"block_id": block_id, **kwargs})
            return {"id": block_id, "type": "itinerary-plan", "state": "submitted", "version": 3, "seq": 3}

        with patch.object(chat.block_hub, "get_block", AsyncMock(return_value=raw_doc)), \
                patch.object(chat.block_hub, "list_blocks", AsyncMock(return_value=[])), \
                patch.object(guard, "record_chat_edit", AsyncMock(return_value=True)), \
                patch.object(chat.block_hub, "patch_block_from_chat", side_effect=fake_patch):
            result = await chat.update_block_from_chat(_context(), {
                "blockId": "plan-1", "plan": {"days": [{"title": "D1"}, {"title": "D2"}]}, "trip": {"days": 6},
            })
        self.assertTrue(result["success"], result)
        self.assertEqual(len(captured["payload_patch"]["plan"]["days"]), 2)
        self.assertEqual(captured["payload_patch"]["trip"]["days"], 6)
        self.assertEqual(len(captured["values_patch"]["plan"]["days"]), 2)

    async def test_chat_edit_applies_payload_mirrors_declaration(self):
        """A drawer payload can declare derived views to keep in sync (no business code)."""
        raw_doc = {
            "_id": "cfg-2", "type": "config-drawer", "family": "interaction", "state": "submitted",
            "main_id": "tenant-a", "user_id": "user-a", "conversationId": "conv-a",
            "payload": {
                "steps": [
                    {"id": "template", "kind": "template-gallery", "items": [{"id": "tpl-a", "recommended": True}]},
                    {"id": "config", "kind": "form", "fields": [{"name": "title", "value": "old"}]},
                ],
                "brief": {"templateId": "tpl-a", "fields": {"title": "old", "secret": "keep"}, "styleHint": "old", "options": {"ratio": "1:1"}},
                "mirrors": {
                    "brief": {
                        "templateId": {"source": "templateId"},
                        "fields": {"source": "fields", "exclude": ["secret", "styleHint"]},
                        "styleHint": {"source": "fields.styleHint"},
                        "options": {"source": "options"},
                    },
                },
            },
        }
        captured = {}

        async def fake_patch(block_id, **kwargs):
            captured.update({"block_id": block_id, **kwargs})
            return {"id": block_id, "type": "config-drawer", "state": "pending", "version": 2, "seq": 2}

        with patch.object(chat.block_hub, "get_block", AsyncMock(return_value=raw_doc)), \
                patch.object(chat.block_hub, "list_blocks", AsyncMock(return_value=[])), \
                patch.object(guard, "record_chat_edit", AsyncMock(return_value=True)), \
                patch.object(chat.block_hub, "patch_block_from_chat", side_effect=fake_patch):
            result = await chat.update_block_from_chat(_context(), {
                "blockId": "cfg-2",
                "fields": {"title": "new", "styleHint": "calm", "secret": "should-not-mirror"},
                "templateId": "tpl-b",
                "options": {"ratio": "4:3"},
            })
        self.assertTrue(result["success"], result)
        brief = captured["payload_patch"]["brief"]
        self.assertEqual(brief["templateId"], "tpl-b")
        self.assertEqual(brief["fields"]["title"], "new")
        self.assertEqual(brief["fields"]["secret"], "keep")   # excluded key keeps its own value
        self.assertNotIn("styleHint", brief["fields"])        # excluded from the nested merge
        self.assertEqual(brief["styleHint"], "calm")       # dotted source path
        self.assertEqual(brief["options"]["ratio"], "4:3")

    async def test_chat_edit_skips_mirrors_when_payload_declares_none(self):
        raw_doc = {
            "_id": "cfg-3", "type": "config-drawer", "family": "interaction", "state": "pending",
            "main_id": "tenant-a", "user_id": "user-a", "conversationId": "conv-a",
            "payload": {"steps": [{"id": "config", "kind": "form", "fields": [{"name": "title", "value": "old"}]}]},
        }
        captured = {}

        async def fake_patch(block_id, **kwargs):
            captured.update({"block_id": block_id, **kwargs})
            return {"id": block_id, "type": "config-drawer", "state": "pending", "version": 2, "seq": 2}

        with patch.object(chat.block_hub, "get_block", AsyncMock(return_value=raw_doc)), \
                patch.object(chat.block_hub, "list_blocks", AsyncMock(return_value=[])), \
                patch.object(guard, "record_chat_edit", AsyncMock(return_value=True)), \
                patch.object(chat.block_hub, "patch_block_from_chat", side_effect=fake_patch):
            result = await chat.update_block_from_chat(_context(), {"blockId": "cfg-3", "fields": {"title": "new"}})
        self.assertTrue(result["success"], result)
        self.assertEqual(set(captured["payload_patch"].keys()), {"steps"})

    async def test_chat_edit_without_declared_linkage_leaves_siblings_untouched(self):
        """No linkage in the pack manifest → the shared runtime syncs nothing."""
        meta = copy.deepcopy(META)
        meta["linkages"] = []
        _db, state, patches = _setup(meta=meta)
        drawer_payload = {"steps": [{"id": "config", "kind": "form", "fields": [{"name": "days", "value": 5}]}]}
        raw_doc = {
            "_id": "cfg-1", "type": "config-drawer", "family": "interaction", "state": "submitted",
            "main_id": "tenant-a", "user_id": "user-a", "conversationId": "conv-a",
            "payload": drawer_payload,
            "response": {"actionKey": "submit", "values": {"fields": {"days": 5}}},
        }
        state["blocks"] = [
            {"id": "cfg-1", "type": "config-drawer", "state": "submitted", "payload": drawer_payload},
            {"id": "plan-1", "type": "itinerary-plan", "state": "submitted", "payload": {"trip": {"days": 5}}},
        ]
        calls = []

        async def fake_patch(block_id, **kwargs):
            calls.append(block_id)
            return {"id": block_id, "state": "pending", "version": 3, "seq": 3}

        with patch.object(chat.block_hub, "get_block", AsyncMock(return_value=raw_doc)), \
                patch.object(chat.block_hub, "patch_block_from_chat", side_effect=fake_patch), \
                patch.object(guard, "record_chat_edit", AsyncMock(return_value=True)):
            try:
                result = await chat.update_block_from_chat(_context(), {"blockId": "cfg-1", "fields": {"days": 6}})
            finally:
                _stop(patches)
        self.assertTrue(result["success"], result)
        self.assertEqual(calls, ["cfg-1"])
        self.assertNotIn("linked", result)

    async def test_chat_edit_follows_pack_declared_generic_linkage(self):
        """Linkage field names come from the manifest, not from shared runtime code."""
        meta = copy.deepcopy(META)
        meta["linkages"] = [{
            "id": "generic-pair", "source": "config-drawer", "target": "itinerary-plan",
            "fields": ["origin", "nights"], "listFields": [], "templateField": "",
            "templatePrefixes": [], "dateRange": False, "reverse": False,
        }]
        _db, state, patches = _setup(meta=meta)
        drawer_payload = {"steps": [{"id": "config", "kind": "form", "fields": [
            {"name": "origin", "value": "上海"}, {"name": "nights", "value": 2},
        ]}]}
        raw_doc = {
            "_id": "cfg-1", "type": "config-drawer", "family": "interaction", "state": "submitted",
            "main_id": "tenant-a", "user_id": "user-a", "conversationId": "conv-a",
            "payload": drawer_payload,
            "response": {"actionKey": "submit", "values": {"fields": {"origin": "上海", "nights": 2}}},
        }
        state["blocks"] = [
            {"id": "cfg-1", "type": "config-drawer", "state": "submitted", "payload": drawer_payload},
            {"id": "plan-1", "type": "itinerary-plan", "state": "submitted", "payload": {"trip": {"origin": "上海", "nights": 2}}},
        ]
        calls = []

        async def fake_patch(block_id, **kwargs):
            calls.append({"block_id": block_id, **kwargs})
            return {"id": block_id, "type": "itinerary-plan", "state": "pending", "version": 4, "seq": 4}

        with patch.object(chat.block_hub, "get_block", AsyncMock(return_value=raw_doc)), \
                patch.object(chat.block_hub, "patch_block_from_chat", side_effect=fake_patch), \
                patch.object(guard, "record_chat_edit", AsyncMock(return_value=True)):
            try:
                result = await chat.update_block_from_chat(_context(), {
                    "blockId": "cfg-1", "fields": {"origin": "北京", "nights": 3},
                })
            finally:
                _stop(patches)
        self.assertTrue(result["success"], result)
        self.assertEqual([call["block_id"] for call in calls], ["cfg-1", "plan-1"])
        trip_patch = calls[1]["payload_patch"]["trip"]
        self.assertEqual(trip_patch, {"origin": "北京", "nights": 3})
        self.assertEqual(calls[1]["values_patch"]["trip"], {"origin": "北京", "nights": 3})
        self.assertEqual(result["linked"][0]["blockId"], "plan-1")


class GuardChatControlTests(unittest.IsolatedAsyncioTestCase):
    async def test_ui_block_can_edit_existing_form_type_in_later_stage(self):
        db, state, patches = _setup()
        state["blocks"] = [{"id": "plan-1", "type": "itinerary-plan", "family": "interaction", "state": "pending"}]
        raw_plan = {
            "_id": "plan-1", "type": "itinerary-plan", "family": "interaction", "state": "pending",
            "main_id": "tenant-a", "user_id": "user-a", "conversationId": "conv-a",
            "payload": {"plan": {"days": [{"title": "D1"}]}},
        }
        # Advance to stage 2 through a conversational confirmation.
        with patch.object(chat.block_hub, "get_block", AsyncMock(return_value=raw_plan)), \
                patch.object(chat.block_hub, "record_chat_submission", AsyncMock(return_value={"id": "plan-1"})):
            advanced = await chat.confirm_stage(_context(), {})
        try:
            ctx = _context("ui_block")
            allowed = await guard.enforce_capability(
                "ui.block@v1",
                {"block": {"id": "plan-1", "type": "itinerary-plan", "state": "pending", "payload": {"plan": {"days": []}}}},
                ctx,
            )
            blocked = await guard.enforce_capability(
                "ui.block@v1",
                {"block": {"id": "plan-new", "type": "itinerary-plan", "state": "pending", "payload": {}}},
                ctx,
            )
        finally:
            _stop(patches)
        self.assertTrue(advanced.get("confirmed"), advanced)
        self.assertEqual(advanced.get("stageIndex"), 1)
        self.assertIsNone(allowed)
        self.assertIsInstance(blocked, dict)
        self.assertEqual(blocked["code"], guard.UI_BLOCKED)


class ChatEditResetTests(unittest.IsolatedAsyncioTestCase):
    async def test_chat_edit_resets_state_to_pending_and_rewinds_gate(self):
        db, state, patches = _setup()
        db.runs.docs["tenant-a:conv-a:travel-roadbook"] = {
            "_id": "tenant-a:conv-a:travel-roadbook",
            "main_id": "tenant-a", "user_id": "user-a", "conversation_id": "conv-a",
            "agent_key": "travel-roadbook", "fingerprint": "fp-chat",
            "currentStageIndex": 1,
            "completedStages": [{"stageId": "plan-itinerary", "blockId": "plan-1", "actionKey": "confirm"}],
            "chatConfirms": [{"stageId": "plan-itinerary", "actionKey": "confirm", "at": "2026-12-29T00:00:00+00:00"}],
            "stageStartedAt": "2026-12-29T00:00:00+00:00",
        }
        raw_doc = {
            "_id": "plan-1", "type": "itinerary-plan", "family": "interaction", "state": "submitted",
            "main_id": "tenant-a", "user_id": "user-a", "conversationId": "conv-a", "agent_key": "travel-roadbook",
            "payload": {"plan": {"title": "云南 5 天", "days": [{"title": "D1"}]}, "trip": {"days": 5}},
            "response": {"actionKey": "confirm", "values": {"decision": "confirm", "trip": {"days": 5}}},
        }
        captured = {}

        async def fake_patch(block_id, **kwargs):
            captured.update({"block_id": block_id, **kwargs})
            return {"id": block_id, "type": "itinerary-plan", "state": "pending", "version": 4, "seq": 4}

        with patch.object(chat.block_hub, "get_block", AsyncMock(return_value=raw_doc)), \
                patch.object(chat.block_hub, "patch_block_from_chat", side_effect=fake_patch):
            try:
                result = await chat.update_block_from_chat(_context(), {"blockId": "plan-1", "trip": {"days": 4}})
            finally:
                _stop(patches)
        self.assertTrue(result["success"], result)
        self.assertEqual(result["state"], "pending")
        self.assertEqual(result["previousState"], "submitted")
        self.assertTrue(result["resetToPending"])
        self.assertTrue(result["rewound"])
        self.assertIn("未提交", result["next"])
        self.assertEqual(captured["payload_patch"]["trip"]["days"], 4)
        self.assertEqual(captured["values_patch"]["trip"]["days"], 4)
        run = db.runs.docs["tenant-a:conv-a:travel-roadbook"]
        self.assertEqual(run["currentStageIndex"], 0)
        self.assertEqual(run["completedStages"], [])
        self.assertEqual(run["chatConfirms"], [])

    async def test_chat_edit_of_config_drawer_propagates_to_itinerary_plan(self):
        db, state, patches = _setup()
        db.runs.docs["tenant-a:conv-a:travel-roadbook"] = {
            "_id": "tenant-a:conv-a:travel-roadbook",
            "main_id": "tenant-a", "user_id": "user-a", "conversation_id": "conv-a",
            "agent_key": "travel-roadbook", "fingerprint": "fp-chat",
            "currentStageIndex": 1,
            "completedStages": [{"stageId": "plan-itinerary", "blockId": "plan-1", "actionKey": "confirm"}],
            "chatConfirms": [], "stageStartedAt": "2026-12-29T00:00:00+00:00",
        }
        drawer_payload = {
            "entryLabel": "路书配置",
            "steps": [
                {"id": "template", "kind": "template-gallery", "items": [
                    {"id": "rb-journal", "name": "手账拼贴", "recommended": True},
                    {"id": "rb-ink", "name": "水墨山河", "recommended": False},
                ]},
                {"id": "config", "kind": "form", "fields": [
                    {"name": "destination", "value": "云南"},
                    {"name": "startDate", "value": "2027-03-18"},
                    {"name": "days", "value": 5},
                    {"name": "budget", "value": "5000"},
                ]},
            ],
        }
        plan_payload = {
            "title": "云南 5 天", "plan": {"title": "云南 5 天", "days": [{"title": "D1"}]},
            "trip": {"destination": "云南", "startDate": "2027-03-18", "endDate": "2027-03-22", "days": 5, "budget": "5000"},
        }
        raw_doc = {
            "_id": "cfg-1", "type": "config-drawer", "family": "interaction", "state": "submitted",
            "main_id": "tenant-a", "user_id": "user-a", "conversationId": "conv-a", "agent_key": "travel-roadbook",
            "payload": drawer_payload,
            "response": {"actionKey": "submit", "values": {"templateId": "rb-journal", "fields": {"destination": "云南", "days": 5}}},
        }
        state["blocks"] = [
            {"id": "cfg-1", "type": "config-drawer", "state": "submitted", "payload": drawer_payload, "response": raw_doc["response"]},
            {"id": "plan-1", "type": "itinerary-plan", "state": "submitted", "payload": plan_payload, "response": {"actionKey": "confirm"}},
        ]
        calls = []

        async def fake_patch(block_id, **kwargs):
            calls.append({"block_id": block_id, **kwargs})
            return {"id": block_id, "type": kwargs.get("_type", ""), "state": "pending", "version": 5, "seq": 5}

        with patch.object(chat.block_hub, "get_block", AsyncMock(return_value=raw_doc)), \
                patch.object(chat.block_hub, "patch_block_from_chat", side_effect=fake_patch):
            try:
                result = await chat.update_block_from_chat(_context(), {
                    "blockId": "cfg-1", "fields": {"days": 6, "budget": "8000"}, "templateId": "rb-ink",
                })
            finally:
                _stop(patches)
        self.assertTrue(result["success"], result)
        self.assertEqual(result["state"], "pending")
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0]["block_id"], "cfg-1")
        linked_call = calls[1]
        self.assertEqual(linked_call["block_id"], "plan-1")
        trip_patch = linked_call["payload_patch"]["trip"]
        self.assertEqual(trip_patch["days"], 6)
        self.assertEqual(trip_patch["budget"], "8000")
        self.assertEqual(trip_patch["templateId"], "rb-ink")
        self.assertEqual(trip_patch["endDate"], "2027-03-23")
        self.assertIn("2027-03-18", trip_patch["dateRange"])
        self.assertEqual(linked_call["payload_patch"]["templateId"], "rb-ink")
        self.assertEqual(linked_call["values_patch"]["trip"]["days"], 6)
        self.assertEqual(result["linked"][0]["blockId"], "plan-1")
        self.assertEqual(result["linked"][0]["type"], "itinerary-plan")
        self.assertEqual(result["linked"][0]["state"], "pending")
        run = db.runs.docs["tenant-a:conv-a:travel-roadbook"]
        self.assertEqual(run["currentStageIndex"], 0)
        self.assertEqual(run["completedStages"], [])

    async def test_chat_edit_of_itinerary_plan_updates_config_drawer_fields(self):
        db, state, patches = _setup()
        drawer_payload = {
            "entryLabel": "路书配置",
            "steps": [
                {"id": "template", "kind": "template-gallery", "items": [
                    {"id": "rb-journal", "name": "手账拼贴", "recommended": True},
                    {"id": "rb-pop", "name": "晴空假日", "recommended": False},
                ]},
                {"id": "config", "kind": "form", "fields": [
                    {"name": "destination", "value": "云南"},
                    {"name": "days", "value": 5},
                    {"name": "budget", "value": "5000"},
                    {"name": "interests", "value": "自然风光"},
                ]},
            ],
        }
        plan_payload = {"plan": {"title": "云南 5 天", "days": [{"title": "D1"}]},
                        "trip": {"destination": "云南", "startDate": "2027-03-18", "days": 5, "budget": "5000"}}
        raw_doc = {
            "_id": "plan-1", "type": "itinerary-plan", "family": "interaction", "state": "submitted",
            "main_id": "tenant-a", "user_id": "user-a", "conversationId": "conv-a", "agent_key": "travel-roadbook",
            "payload": plan_payload, "response": {"actionKey": "confirm", "values": {"decision": "confirm"}},
        }
        state["blocks"] = [
            {"id": "cfg-1", "type": "config-drawer", "state": "submitted", "payload": drawer_payload},
            {"id": "plan-1", "type": "itinerary-plan", "state": "submitted", "payload": plan_payload},
        ]
        calls = []

        async def fake_patch(block_id, **kwargs):
            calls.append({"block_id": block_id, **kwargs})
            return {"id": block_id, "state": "pending", "version": 4, "seq": 4}

        with patch.object(chat.block_hub, "get_block", AsyncMock(return_value=raw_doc)), \
                patch.object(chat.block_hub, "patch_block_from_chat", side_effect=fake_patch):
            try:
                result = await chat.update_block_from_chat(_context(), {
                    "blockId": "plan-1", "trip": {"days": 4, "budget": "9000", "interests": ["自然风光", "美食"]},
                    "templateId": "rb-pop",
                })
            finally:
                _stop(patches)
        self.assertTrue(result["success"], result)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[1]["block_id"], "cfg-1")
        steps = calls[1]["payload_patch"]["steps"]
        field_map = {f["name"]: f["value"] for f in steps[1]["fields"]}
        self.assertEqual(field_map["days"], 4)
        self.assertEqual(field_map["budget"], "9000")
        self.assertEqual(field_map["interests"], "自然风光, 美食")
        self.assertEqual(steps[0]["items"][1]["recommended"], True)
        self.assertEqual(calls[1]["values_patch"]["fields"]["days"], 4)
        self.assertEqual(calls[1]["values_patch"]["templateId"], "rb-pop")


class RewindUnsubmittedTests(unittest.IsolatedAsyncioTestCase):
    async def test_rewind_drops_completed_gate_and_old_chat_confirm(self):
        db, state, patches = _setup()
        db.runs.docs["tenant-a:conv-a:travel-roadbook"] = {
            "_id": "tenant-a:conv-a:travel-roadbook",
            "main_id": "tenant-a", "fingerprint": "fp-chat",
            "currentStageIndex": 1,
            "completedStages": [{"stageId": "plan-itinerary", "blockId": "plan-1", "actionKey": "confirm", "source": "chat"}],
            "chatConfirms": [{"stageId": "plan-itinerary", "actionKey": "confirm", "at": "2026-12-29T00:00:00+00:00"}],
            "stageStartedAt": "2026-12-29T00:00:00+00:00",
        }
        try:
            rewound = await guard.rewind_for_unsubmitted_block({
                "main_id": "tenant-a", "conversationId": "conv-a", "agent_key": "travel-roadbook",
                "type": "itinerary-plan", "id": "plan-1",
            })
        finally:
            _stop(patches)
        self.assertTrue(rewound)
        run = db.runs.docs["tenant-a:conv-a:travel-roadbook"]
        self.assertEqual(run["currentStageIndex"], 0)
        self.assertEqual(run["completedStages"], [])
        self.assertEqual(run["chatConfirms"], [])
        # A non-gate block type never rewinds a run.
        db2, _state2, patches2 = _setup()
        db2.runs.docs["tenant-a:conv-a:travel-roadbook"] = dict(run)
        try:
            again = await guard.rewind_for_unsubmitted_block({
                "main_id": "tenant-a", "conversationId": "conv-a", "agent_key": "travel-roadbook",
                "type": "choice", "id": "choice-1",
            })
        finally:
            _stop(patches2)
        self.assertFalse(again)


class RoadbookConversationalTests(unittest.IsolatedAsyncioTestCase):
    async def _generate(self, *, drawer, plan, args):
        async def read_block(block_id, context):
            return {"drawer-1": drawer, "plan-1": plan}.get(block_id)

        captured = {}

        def fake_normalize(plan_arg, fields, title):
            captured["fields"] = dict(fields)
            captured["title"] = title
            return {"days": fields.get("days") or 5, "route": [{"name": "昆明"}], "title": title}

        with (
            patch.object(service, "_read_owned_block", side_effect=read_block),
            patch.object(service, "_normalize_plan", side_effect=fake_normalize),
            patch.object(service.roadbook_templates, "render_roadbook", return_value="<html>ok</html>"),
            patch("app.enterprise_capabilities.roadbook.geo.build_route_geo",
                  new=AsyncMock(return_value={"status": "unavailable", "reason": "test"})),
            patch("app.enterprise_capabilities.roadbook.media.select_image_slots", return_value=[]),
            patch("app.enterprise_capabilities.roadbook.media.start_fill", return_value=None),
            patch("app.enterprise_capabilities.roadbook.progress.write_task_block", new=AsyncMock(return_value=True)),
        ):
            result = await service.roadbook_generate(args, _context())
        return result, captured

    async def test_generate_without_drawer_uses_chat_fields_with_highest_priority(self):
        plan = {
            "id": "plan-1", "type": "itinerary-plan",
            "payload": {"plan": {"title": "云南 5 天", "days": [{"title": "D1"}]},
                        "trip": {"destination": "云南", "days": 5, "pace": "轻松"}},
            "response": {"actionKey": "confirm", "values": {"decision": "confirm"}},
        }
        result, captured = await self._generate(
            drawer=None, plan=plan,
            args={"planBlockId": "plan-1", "fields": {"days": 6, "budget": "8000", "templateId": "rb-ink"}},
        )
        self.assertTrue(result.get("success"), result)
        self.assertEqual(result["templateId"], "rb-ink")
        self.assertEqual(captured["fields"]["days"], 6)
        self.assertEqual(captured["fields"]["budget"], "8000")
        self.assertEqual(captured["fields"]["destination"], "云南")

    async def test_generate_ignores_unsubmitted_drawer_and_uses_plan_trip(self):
        drawer = {"id": "drawer-1", "type": "config-drawer", "payload": {}, "response": None}
        plan = {
            "id": "plan-1", "type": "itinerary-plan",
            "payload": {"plan": {"title": "云南 5 天", "days": [{"title": "D1"}]},
                        "trip": {"destination": "云南", "days": 5, "pace": "轻松", "templateId": "rb-pop"}},
            "response": {"actionKey": "confirm", "values": {"decision": "confirm"}},
        }
        result, captured = await self._generate(
            drawer=drawer, plan=plan,
            args={"drawerBlockId": "drawer-1", "planBlockId": "plan-1"},
        )
        self.assertTrue(result.get("success"), result)
        self.assertEqual(result["templateId"], "rb-pop")
        self.assertEqual(captured["fields"]["destination"], "云南")


class EditDoesNotAutoConfirmTests(unittest.IsolatedAsyncioTestCase):
    """修改配置 != 确认：改完必须停下等用户确认，助手不能在同一轮自行确认并生成。"""

    def test_user_message_intent_detection(self):
        cases = [
            ("修改主标题：1234567", False),
            ("把天数改成4天", False),
            ("主标题换成「周末去露营」，其他配置保持不变", False),
            ("修改主标题为「测试」，不要重新生成，先只改配置", False),
            ("先别生成，等我确认", False),
            ("", False),
            ("确认", True),
            ("可以，就这样，重新生成一张", True),
            ("改完直接重新生成", True),
            ("把主标题改成「1234567」，然后重新生成一张海报", True),
            ("修改主标题：1234567，确认", True),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(chat.user_asked_to_generate(text), expected)

    async def test_confirm_same_turn_after_edit_is_rejected_without_user_confirmation(self):
        db, state, patches = _setup()
        db.runs.docs["tenant-a:conv-a:travel-roadbook"] = {
            "_id": "tenant-a:conv-a:travel-roadbook",
            "main_id": "tenant-a", "user_id": "user-a", "conversation_id": "conv-a",
            "agent_key": "travel-roadbook", "fingerprint": "fp-chat",
            "currentStageIndex": 0, "completedStages": [], "chatConfirms": [],
            "stageStartedAt": "2026-12-29T00:00:00+00:00",
            "lastChatEdit": {
                "messageId": "msg-a", "blockId": "cfg-1", "blockType": "config-drawer",
                "resetToPending": True,
            },
        }
        try:
            with patch.object(chat, "latest_user_message_text", AsyncMock(return_value="修改主标题：1234567")):
                result = await chat.confirm_stage(_context(), {"note": "用户已确认"})
        finally:
            _stop(patches)
        self.assertFalse(result["success"])
        self.assertEqual(result["code"], "confirmation_required_after_edit")
        self.assertEqual(result["blockId"], "cfg-1")
        self.assertIn("未提交", result["next"])
        run = db.runs.docs["tenant-a:conv-a:travel-roadbook"]
        self.assertEqual(run["currentStageIndex"], 0)
        self.assertEqual(run.get("chatConfirms"), [])
        self.assertEqual(run.get("completedStages"), [])

    async def test_confirm_same_turn_allowed_when_user_asked_to_regenerate(self):
        db, state, patches = _setup()
        db.runs.docs["tenant-a:conv-a:travel-roadbook"] = {
            "_id": "tenant-a:conv-a:travel-roadbook",
            "main_id": "tenant-a", "user_id": "user-a", "conversation_id": "conv-a",
            "agent_key": "travel-roadbook", "fingerprint": "fp-chat",
            "currentStageIndex": 0, "completedStages": [], "chatConfirms": [],
            "stageStartedAt": "2026-12-29T00:00:00+00:00",
            "lastChatEdit": {
                "messageId": "msg-a", "blockId": "cfg-1", "blockType": "config-drawer",
                "resetToPending": True,
            },
        }
        try:
            with patch.object(
                chat, "latest_user_message_text",
                AsyncMock(return_value="把主标题改成「1234567」，改完直接重新生成一张"),
            ):
                result = await chat.confirm_stage(_context(), {})
        finally:
            _stop(patches)
        self.assertTrue(result["success"], result)
        self.assertTrue(result["confirmed"])
        self.assertEqual(result["stageIndex"], 1)

    async def test_confirm_on_next_turn_after_edit_is_allowed(self):
        db, state, patches = _setup()
        db.runs.docs["tenant-a:conv-a:travel-roadbook"] = {
            "_id": "tenant-a:conv-a:travel-roadbook",
            "main_id": "tenant-a", "user_id": "user-a", "conversation_id": "conv-a",
            "agent_key": "travel-roadbook", "fingerprint": "fp-chat",
            "currentStageIndex": 0, "completedStages": [], "chatConfirms": [],
            "stageStartedAt": "2026-12-29T00:00:00+00:00",
            "lastChatEdit": {
                "messageId": "msg-previous-turn", "blockId": "cfg-1", "blockType": "config-drawer",
                "resetToPending": True,
            },
        }
        try:
            with patch.object(chat, "latest_user_message_text", AsyncMock(return_value="确认")):
                result = await chat.confirm_stage(_context(), {})
        finally:
            _stop(patches)
        self.assertTrue(result["success"], result)
        self.assertTrue(result["confirmed"])

    async def test_edit_then_confirm_in_same_turn_is_rejected_end_to_end(self):
        db, state, patches = _setup()
        raw_doc = {
            "_id": "cfg-1", "type": "config-drawer", "family": "interaction", "state": "submitted",
            "main_id": "tenant-a", "user_id": "user-a", "conversationId": "conv-a", "agent_key": "travel-roadbook",
            "payload": {"steps": [
                {"id": "template", "kind": "template-gallery", "items": [{"id": "rb-journal", "recommended": True}]},
                {"id": "config", "kind": "form", "fields": [{"name": "days", "value": 5}]},
            ]},
            "response": {"actionKey": "submit", "values": {"templateId": "rb-journal", "fields": {"days": 5}}},
        }

        async def fake_patch(block_id, **kwargs):
            return {"id": block_id, "type": "config-drawer", "state": "pending", "version": 3, "seq": 3}

        try:
            with patch.object(chat.block_hub, "get_block", AsyncMock(return_value=raw_doc)), \
                    patch.object(chat.block_hub, "patch_block_from_chat", side_effect=fake_patch), \
                    patch.object(chat, "latest_user_message_text", AsyncMock(return_value="把天数改成 4 天")):
                edited = await chat.update_block_from_chat(_context(), {"blockId": "cfg-1", "fields": {"days": 4}})
                self.assertTrue(edited["success"], edited)
                self.assertIn("不要调用 business_pack_confirm", edited["next"])
                run = db.runs.docs["tenant-a:conv-a:travel-roadbook"]
                self.assertEqual(run["lastChatEdit"]["messageId"], "msg-a")
                self.assertEqual(run["lastChatEdit"]["blockId"], "cfg-1")
                self.assertTrue(run["lastChatEdit"]["resetToPending"])
                confirmed = await chat.confirm_stage(_context(), {})
        finally:
            _stop(patches)
        self.assertFalse(confirmed["success"])
        self.assertEqual(confirmed["code"], "confirmation_required_after_edit")


if __name__ == "__main__":
    unittest.main()
