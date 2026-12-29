"""Regression: an a2ui tool result (no uiBinding) must reach block persistence."""
from __future__ import annotations

import json
import unittest
from unittest import mock

from app.dsh_runtime.turn_runner import DshTurnRunner
from app.movo_ui import a2ui_blocks


class A2uiDirectiveFlowTests(unittest.IsolatedAsyncioTestCase):
    async def test_a2ui_tool_without_ui_binding_reaches_block_persistence(self):
        captured: dict = {}

        async def fake_persist(ctx, tool_payload):
            captured["ctx"] = ctx
            captured["tool_payload"] = tool_payload
            return {
                "v": 2, "type": "block", "blockId": "a2ui_call_x",
                "blockType": "a2ui", "seq": 1, "state": "pending", "version": 1,
            }

        messages = [{
            "version": "1.0",
            "createSurface": {
                "surfaceId": "s1",
                "components": [{"id": "root", "component": "Text", "text": "hi"}],
            },
        }]
        tool_payload = {
            "callId": "call_x",
            "name": "a2ui",
            "ok": True,
            "args": {"messages": messages},
        }
        # The raw kernel event carries the same JSON result the plugin returned.
        event_payload = {
            "message": {"content": [{"type": "text", "text": json.dumps({"ok": True, "surfaces": []})}]}
        }
        binding = {"tenant_id": "t1", "user_id": "u1", "conversation_id": "c1"}
        with mock.patch.object(a2ui_blocks, "persist_a2ui_block", fake_persist):
            directive, extras, agent_key, agent_version = await DshTurnRunner._tool_ui_directive(
                event_payload,
                tool_payload,
                binding=binding,
                message_id="m1",
                user_id="u1",
                agent_key="a2ui-demo",
                agent_version=3,
            )
        self.assertIsNotNone(directive)
        self.assertEqual(directive.get("type"), "block")
        self.assertEqual(directive.get("blockType"), "a2ui")
        self.assertEqual(extras, [])
        self.assertEqual(agent_key, "a2ui-demo")
        self.assertEqual(agent_version, 3)
        self.assertEqual(captured["ctx"].tool_name, "a2ui")
        self.assertEqual(captured["ctx"].tool_call_id, "call_x")
        self.assertEqual(captured["ctx"].session_id, "c1")
        self.assertEqual(captured["tool_payload"]["args"]["messages"], messages)

    async def test_non_a2ui_tool_without_directive_stays_none(self):
        event_payload = {
            "message": {"content": [{"type": "text", "text": json.dumps({"ok": True})}]}
        }
        binding = {"tenant_id": "t1", "user_id": "u1", "conversation_id": "c1"}
        directive, extras, _key, _version = await DshTurnRunner._tool_ui_directive(
            event_payload,
            {"callId": "", "name": "external_search", "ok": True, "args": {}},
            binding=binding,
            message_id="m1",
            user_id="u1",
            agent_key="a2ui-demo",
            agent_version=3,
        )
        self.assertIsNone(directive)
        self.assertEqual(extras, [])


if __name__ == "__main__":
    unittest.main()
