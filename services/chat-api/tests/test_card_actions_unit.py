"""Pure-logic tests for card action parsing and A2UI folding (no DB needed)."""
from __future__ import annotations

import json
import unittest

from app.movo_ui import a2ui_blocks
from app.movo_ui import card_actions


class CardActionParseTests(unittest.TestCase):
    def test_standard_block_submission(self):
        text = "继续\n\n[块提交] " + json.dumps({"blockId": "blk_1", "actionKey": "confirm", "values": {"ok": True}})
        parsed = card_actions.parse_card_action(text)
        self.assertEqual(parsed["blockId"], "blk_1")
        self.assertEqual(parsed["actionKey"], "confirm")
        self.assertEqual(parsed["values"], {"ok": True})
        self.assertFalse(parsed["legacy"])

    def test_marker_only_message(self):
        text = "[块提交] " + json.dumps({"blockId": "a2ui_abc", "actionKey": "confirm", "values": {"surfaceId": "s1"}})
        parsed = card_actions.parse_card_action(text)
        self.assertEqual(parsed["blockId"], "a2ui_abc")
        self.assertEqual(parsed["actionKey"], "confirm")
        self.assertEqual(parsed["values"]["surfaceId"], "s1")

    def test_legacy_component_action(self):
        text = "[组件操作] " + json.dumps({"componentId": "trip-options", "action": "select", "data": {"id": "A"}})
        parsed = card_actions.parse_card_action(text)
        self.assertTrue(parsed["legacy"])
        self.assertEqual(parsed["source"], "component")
        self.assertEqual(parsed["actionKey"], "select")
        self.assertEqual(parsed["values"], {"componentId": "trip-options", "action": "select", "data": {"id": "A"}})
        self.assertEqual(parsed["blockId"], "")

    def test_legacy_a2ui_action(self):
        action = {
            "name": "confirm",
            "surfaceId": "s1",
            "sourceComponentId": "btn",
            "timestamp": "2026-12-29T00:00:00Z",
            "context": {"range": "H1"},
            "userMessage": "按此口径生成",
        }
        text = "[A2UI action] 按此口径生成\n\n```json\n" + json.dumps({"version": "1.0", "action": action}) + "\n```"
        parsed = card_actions.parse_card_action(text)
        self.assertTrue(parsed["legacy"])
        self.assertEqual(parsed["source"], "a2ui")
        self.assertEqual(parsed["actionKey"], "confirm")
        self.assertEqual(parsed["values"]["surfaceId"], "s1")
        self.assertEqual(parsed["values"]["context"], {"range": "H1"})
        self.assertEqual(parsed["values"]["userMessage"], "按此口径生成")

    def test_ordinary_text_is_not_an_action(self):
        self.assertIsNone(card_actions.parse_card_action("帮我做一张海报"))
        self.assertEqual(card_actions.block_id_from_text("见 [块提交] 里的说明"), "")


class A2uiFoldTests(unittest.TestCase):
    def test_create_update_delete(self):
        messages = [
            {"createSurface": {"surfaceId": "s1", "catalogId": "dsh-a2ui/catalog/v1", "components": [
                {"id": "root", "component": "Column", "children": ["t"]},
                {"id": "t", "component": "Text", "text": "hello"},
            ], "dataModel": {"a": 1}}},
            {"updateComponents": {"surfaceId": "s1", "components": [{"id": "btn", "component": "Button", "action": {"event": {"name": "go"}}}]}},
            {"updateDataModel": {"surfaceId": "s1", "path": "/a", "value": 2}},
        ]
        surfaces = a2ui_blocks.fold_a2ui_messages(messages)
        self.assertEqual(len(surfaces), 1)
        surface = surfaces[0]
        self.assertEqual(set(surface["components"]), {"root", "t", "btn"})
        self.assertEqual(surface["dataModel"]["a"], 2)
        self.assertTrue(a2ui_blocks.has_event_action(surfaces))
        surfaces2 = a2ui_blocks.fold_a2ui_messages([*messages, {"deleteSurface": {"surfaceId": "s1"}}])
        self.assertEqual(surfaces2, [])

    def test_extract_payload_and_directive_shape(self):
        args = {"title": "收入", "messages": [{"createSurface": {"surfaceId": "s1", "components": [{"id": "root", "component": "Text", "text": "hi"}]}}]}
        payload = {"name": "a2ui", "ok": True, "callId": "call_1", "args": json.dumps(args)}
        extracted = a2ui_blocks.extract_a2ui_payload(payload)
        self.assertEqual(extracted["title"], "收入")
        self.assertEqual(extracted["surfaces"][0]["surfaceId"], "s1")
        self.assertFalse(a2ui_blocks.has_event_action(extracted["surfaces"]))

        class Ctx:
            main_id = "m"
            user_id = "u"
            session_id = "c"
            message_id = "msg-1"
            tool_call_id = "call:1/2"
            tool_name = "a2ui"
            agent_key = "travel-roadbook"
            agent_version = 1

        self.assertEqual(a2ui_blocks.a2ui_block_id(Ctx()), "a2ui_call12")


if __name__ == "__main__":
    unittest.main()
