"""Tests for model-decided default-chat business-agent routing."""
from __future__ import annotations

import json
import unittest
from unittest.mock import AsyncMock, patch

from app.business_agent_routing import (
    build_routing_payload,
    parse_agent_decision,
    routing_system_prompt,
)
from app.business_agents import auto_route_agent, routing_metadata


def _agent(key="image-designer", name="视觉设计师"):
    return {
        "key": key,
        "name": name,
        "description": "海报、封面等视觉设计",
        "entry": {
            "routing": {"enabled": True, "keywords": ["海报", "封面"]},
            "capabilities": [{"title": "旅行海报", "description": "生成旅行海报", "prompt": "帮我做一张旅行海报"}],
            "examples": ["给云南线路做一张旅行海报"],
        },
    }


def _candidate(agent):
    return {"agent": agent, "meta": routing_metadata(agent)}


class RoutingPromptTests(unittest.TestCase):
    def test_prompt_tells_model_generic_chart_and_table_go_to_generic(self):
        prompt = routing_system_prompt()
        self.assertIn("tables, charts", prompt)
        self.assertIn("generic", prompt)
        self.assertIn("agentKey", prompt)

    def test_payload_contains_catalog_message_context_and_binding(self):
        payload = build_routing_payload(
            text="帮我做一个表格",
            options=[_candidate(_agent())],
            current_agent_key="image-designer",
            recent_messages=[{"role": "user", "content": "你好"}],
        )
        self.assertEqual(payload["userMessage"], "帮我做一个表格")
        self.assertEqual(payload["currentAgentKey"], "image-designer")
        self.assertEqual(payload["candidates"][0]["key"], "image-designer")
        self.assertEqual(payload["recentMessages"][0]["content"], "你好")


class DecisionParseTests(unittest.TestCase):
    def test_valid_agent_key(self):
        ok, key = parse_agent_decision('{"agentKey":"image-designer","reason":"poster"}', {"image-designer"})
        self.assertTrue(ok)
        self.assertEqual(key, "image-designer")

    def test_null_or_generic_means_generic_assistant(self):
        for raw in ('{"agentKey":null}', '{"agentKey":"null"}', '{"agentKey":"generic"}', '{"agentKey":""}'):
            ok, key = parse_agent_decision(raw, {"image-designer"})
            self.assertTrue(ok, raw)
            self.assertEqual(key, "", raw)

    def test_fenced_json_is_accepted(self):
        raw = '```json\n{"agentKey":"image-designer"}\n```'
        self.assertEqual(parse_agent_decision(raw, {"image-designer"}), (True, "image-designer"))

    def test_unknown_key_or_garbage_is_invalid(self):
        self.assertEqual(parse_agent_decision('{"agentKey":"made-up"}', {"image-designer"}), (False, ""))
        self.assertEqual(parse_agent_decision("I think poster", {"image-designer"}), (False, ""))


class AutoRouteTests(unittest.IsolatedAsyncioTestCase):
    async def test_model_decision_selects_business_agent(self):
        agent = _agent()
        with (
            patch("app.business_agents._continuation_agent", AsyncMock(return_value=None)),
            patch("app.business_agents.conversation_agent", AsyncMock(return_value=None)),
            patch("app.business_agents.routing_candidates", AsyncMock(return_value=[_candidate(agent)])),
            patch("app.business_agent_routing.recent_routing_messages", AsyncMock(return_value=[])),
            patch("app.business_agent_routing.classify_agent_with_model", AsyncMock(return_value=(True, "image-designer", "poster"))) as classify,
        ):
            picked = await auto_route_agent("tenant", "conv", "帮我做一张云南旅行海报", model_instance_id="model-1")
        self.assertEqual(picked, agent)
        self.assertEqual(classify.await_args.kwargs["model_instance_id"], "model-1")

    async def test_model_can_keep_generic_assistant(self):
        agent = _agent()
        with (
            patch("app.business_agents._continuation_agent", AsyncMock(return_value=None)),
            patch("app.business_agents.conversation_agent", AsyncMock(return_value=None)),
            patch("app.business_agents.routing_candidates", AsyncMock(return_value=[_candidate(agent)])),
            patch("app.business_agent_routing.recent_routing_messages", AsyncMock(return_value=[])),
            patch("app.business_agent_routing.classify_agent_with_model", AsyncMock(return_value=(True, "", "generic table"))),
        ):
            picked = await auto_route_agent("tenant", "conv", "帮我做一个表格 盘点今年最热门的游戏榜单")
        self.assertIsNone(picked)

    async def test_invalid_model_answer_keeps_current_binding_without_guessing(self):
        bound = _agent("travel-roadbook", "路书规划师")
        with (
            patch("app.business_agents._continuation_agent", AsyncMock(return_value=None)),
            patch("app.business_agents.conversation_agent", AsyncMock(return_value={"agent_key": "travel-roadbook"})),
            patch("app.business_agents.load_published_agent", AsyncMock(return_value=bound)),
            patch("app.business_agents.routing_candidates", AsyncMock(return_value=[])),
            patch("app.business_agent_routing.recent_routing_messages", AsyncMock(return_value=[])),
            patch("app.business_agent_routing.classify_agent_with_model", AsyncMock(return_value=(False, "", ""))),
        ):
            picked = await auto_route_agent("tenant", "conv", "再来一张")
        self.assertEqual(picked, bound)

    async def test_model_failure_keeps_current_binding(self):
        bound = _agent("travel-roadbook", "路书规划师")
        with (
            patch("app.business_agents._continuation_agent", AsyncMock(return_value=None)),
            patch("app.business_agents.conversation_agent", AsyncMock(return_value={"agent_key": "travel-roadbook"})),
            patch("app.business_agents.load_published_agent", AsyncMock(return_value=bound)),
            patch("app.business_agents.routing_candidates", AsyncMock(return_value=[])),
            patch("app.business_agent_routing.recent_routing_messages", AsyncMock(return_value=[])),
            patch("app.business_agent_routing.classify_agent_with_model", AsyncMock(side_effect=TimeoutError("slow"))),
        ):
            picked = await auto_route_agent("tenant", "conv", "继续")
        self.assertEqual(picked, bound)

    async def test_block_submission_goes_to_block_owner_without_model_call(self):
        owner = _agent("travel-roadbook", "路书规划师")
        with (
            patch("app.business_agents._continuation_agent", AsyncMock(return_value=owner)) as cont,
            patch("app.business_agents.routing_candidates", AsyncMock(return_value=[])) as candidates,
            patch("app.business_agent_routing.classify_agent_with_model", AsyncMock()) as classify,
        ):
            picked = await auto_route_agent("tenant", "conv", '[块提交] {"blockId":"roadbook_x","actionKey":"confirm"}')
        self.assertEqual(picked, owner)
        cont.assert_awaited_once()
        candidates.assert_not_awaited()
        classify.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
