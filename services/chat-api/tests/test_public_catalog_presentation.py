"""Public business-agent catalog: presentation fields and fallbacks."""
from __future__ import annotations

import json

import pytest

from app.business_agents import routing_metadata

import sys
import types


def _stub_missing(name, **attrs):
    """Allow importing the endpoint module without optional runtime packages."""
    try:
        __import__(name)
    except ModuleNotFoundError:
        module = types.ModuleType(name)
        for attr, value in attrs.items():
            setattr(module, attr, value)
        sys.modules[name] = module


# Local unit-test environments may not install the OSS SDK or multipart parser.
_stub_missing("oss2")
_stub_missing("python_multipart", __version__="0.0.20")

try:
    from app.api.endpoints import events_v1  # noqa: E402
except ModuleNotFoundError as exc:  # minimal local env lacks the LLM SDK transitively
    if exc.name != "openai":
        raise
    from pydantic import BaseModel

    class _ChatRequest(BaseModel):
        pass

    async def _unused(*_args, **_kwargs):
        return None

    _dsh_chat = types.ModuleType("app.api.endpoints.dsh_chat")
    _dsh_chat.ChatRequest = _ChatRequest
    _dsh_chat._accepted_user_message_id = _unused
    _dsh_chat._start_chat_completions = _unused
    sys.modules["app.api.endpoints.dsh_chat"] = _dsh_chat
    from app.api.endpoints import events_v1  # noqa: E402
    del sys.modules["app.api.endpoints.dsh_chat"]


def _candidate(agent, meta=None):
    return {"agent": agent, "meta": routing_metadata(agent) if meta is None else meta}


def _agent(**overrides):
    base = {
        "key": "bid-review",
        "name": "投标审阅助手",
        "description": "审阅招标文件",
        "icon": "shield",
        "entry": {
            "welcome": "欢迎",
            "routing": {"enabled": True, "keywords": ["审标"]},
            "examples": ["帮我审一份招标文件"],
            "capabilities": [{"title": "审阅", "description": "找出风险", "prompt": "审阅这份标书"}],
        },
    }
    base.update(overrides)
    return base


async def _catalog(monkeypatch, candidates):
    async def fake_user(authorization):
        return {"main_id": "tenant-1"}

    async def fake_candidates(tenant_id):
        assert tenant_id == "tenant-1"
        return candidates

    monkeypatch.setattr(events_v1, "_resolve_session_user", fake_user)
    monkeypatch.setattr(events_v1, "routing_candidates", fake_candidates)
    return await events_v1.public_business_agent_catalog(authorization="Bearer test")


@pytest.mark.anyio
async def test_catalog_exposes_snapshot_presentation_without_private_fields(monkeypatch):
    agent = _agent(
        instructions="SECRET_INSTRUCTIONS",
        toolAllowlist=["secret_tool"],
    )
    agent["entry"].update({
        "instructions": "SECRET_ENTRY_INSTRUCTIONS",
        "toolAllowlist": ["secret_entry_tool"],
        "presentation": {
            "displayName": "投标审阅专家",
            "profession": "招投标顾问",
            "displayDescription": "帮你提前发现标书风险",
            "avatar": "https://cdn.example.com/avatars/bid-review.png",
            "examplePrompts": [f"示例问题 {i}" for i in range(8)] + ["", 42, None],
        },
    })

    body = await _catalog(monkeypatch, [_candidate(agent)])
    assert len(body["agents"]) == 1
    item = body["agents"][0]
    assert item["avatar"] == "https://cdn.example.com/avatars/bid-review.png"
    assert item["examplePrompts"] == [f"示例问题 {i}" for i in range(6)]
    assert item["profession"] == "招投标顾问"
    assert item["displayName"] == "投标审阅专家"
    assert item["displayDescription"] == "帮你提前发现标书风险"
    # Existing public catalog fields are unchanged.
    assert item["welcome"] == "欢迎"
    assert item["capabilities"] == [{"title": "审阅", "description": "找出风险", "prompt": "审阅这份标书"}]
    assert set(item) == {
        "key", "name", "description", "icon", "welcome", "capabilities",
        "avatar", "profession", "displayName", "displayDescription", "examplePrompts",
    }
    serialized = json.dumps(body, ensure_ascii=False)
    for secret in ("SECRET_INSTRUCTIONS", "SECRET_ENTRY_INSTRUCTIONS", "secret_tool", "secret_entry_tool"):
        assert secret not in serialized
    assert "instructions" not in item and "toolAllowlist" not in item


@pytest.mark.anyio
async def test_catalog_defaults_when_presentation_is_missing_or_empty(monkeypatch):
    agent = _agent()
    body = await _catalog(monkeypatch, [_candidate(agent)])
    item = body["agents"][0]
    assert item["avatar"] == ""
    assert item["profession"] == ""
    assert item["displayName"] == "投标审阅助手"
    assert item["displayDescription"] == "审阅招标文件"
    # No presentation.examplePrompts: fall back to meta['examples'] (entry.examples).
    assert item["examplePrompts"] == ["帮我审一份招标文件"]

    sparse = _agent(key="sparse", name="稀疏", description="")
    sparse["entry"] = {
        "routing": {"enabled": True},
        "capabilities": [{"title": "t", "prompt": "p"}],
        "presentation": {"avatar": None, "examplePrompts": None},
    }
    body = await _catalog(monkeypatch, [_candidate(sparse)])
    item = body["agents"][0]
    assert item["avatar"] == ""
    assert item["examplePrompts"] == []
    assert item["profession"] == ""
    assert item["displayName"] == "稀疏"
    assert item["displayDescription"] == ""


@pytest.mark.anyio
async def test_catalog_reads_top_level_presentation_and_prefers_entry_presentation(monkeypatch):
    top_only = _agent(key="top-only", name="Top", description="Top desc")
    top_only["entry"].pop("examples")
    top_only["presentation"] = {
        "avatar": "https://cdn.example.com/top.png",
        "displayName": "Top 展示名",
        "profession": "Top 职业",
        "displayDescription": "Top 展示描述",
        "examplePrompts": ["top 示例 1", " top 示例 2 "],
    }
    body = await _catalog(monkeypatch, [_candidate(top_only)])
    item = body["agents"][0]
    assert item["avatar"] == "https://cdn.example.com/top.png"
    assert item["displayName"] == "Top 展示名"
    assert item["profession"] == "Top 职业"
    assert item["displayDescription"] == "Top 展示描述"
    assert item["examplePrompts"] == ["top 示例 1", "top 示例 2"]

    both = _agent(key="both", name="Both")
    both["presentation"] = {"avatar": "top.png", "profession": "top", "examplePrompts": ["top"]}
    both["entry"]["presentation"] = {"avatar": "entry.png", "profession": "entry", "examplePrompts": ["entry"]}
    body = await _catalog(monkeypatch, [_candidate(both)])
    item = body["agents"][0]
    assert item["avatar"] == "entry.png"
    assert item["profession"] == "entry"
    assert item["examplePrompts"] == ["entry"]


@pytest.mark.anyio
async def test_catalog_example_prompts_fallback_limit_and_shape(monkeypatch):
    # Empty / non-list presentation.examplePrompts falls back to meta examples.
    for raw in ([], "not-a-list", [None, 3, "  "]):
        agent = _agent(key="fallback", name="Fallback")
        agent["entry"]["examples"] = ["ex-1", " ex-2 ", "ex-3", "ex-1", "ex-4", "ex-5", "ex-6", "ex-7"]
        agent["entry"]["presentation"] = {"avatar": "", "examplePrompts": raw}
        body = await _catalog(monkeypatch, [_candidate(agent)])
        item = body["agents"][0]
        assert item["examplePrompts"] == ["ex-1", "ex-2", "ex-3", "ex-4", "ex-5", "ex-6"]
        assert all(isinstance(prompt, str) for prompt in item["examplePrompts"])

    # Presentation prompts win over meta examples, are deduped and capped at 6.
    agent = _agent(key="dedupe", name="Dedupe")
    agent["entry"]["presentation"] = {
        "examplePrompts": ["a", "a", "b", "c", "d", "e", "f", "g", "h"],
    }
    body = await _catalog(monkeypatch, [_candidate(agent)])
    assert body["agents"][0]["examplePrompts"] == ["a", "b", "c", "d", "e", "f"]


@pytest.mark.anyio
async def test_catalog_keeps_examples_fallback_capabilities_and_skips_empty_agents(monkeypatch):
    examples_only = _agent(key="examples-only", name="Examples only")
    examples_only["entry"]["capabilities"] = []
    examples_only["entry"]["examples"] = ["给我做张海报", "换一个风格"]
    examples_only["entry"]["presentation"] = {"examplePrompts": ["海报提示"]}
    empty = _agent(key="empty", name="Empty")
    empty["entry"]["capabilities"] = []
    empty["entry"]["examples"] = []

    body = await _catalog(monkeypatch, [_candidate(examples_only), _candidate(empty)])
    assert [item["key"] for item in body["agents"]] == ["examples-only"]
    item = body["agents"][0]
    assert [cap["prompt"] for cap in item["capabilities"]] == ["给我做张海报", "换一个风格"]
    assert item["examplePrompts"] == ["海报提示"]


@pytest.mark.anyio
async def test_catalog_tolerates_presentation_values_of_wrong_type(monkeypatch):
    agent = _agent(key="weird", name="Weird")
    agent["entry"]["presentation"] = "not-a-dict"
    agent["presentation"] = {"avatar": 123, "examplePrompts": "nope", "profession": ["x"]}
    body = await _catalog(monkeypatch, [_candidate(agent)])
    item = body["agents"][0]
    assert item["avatar"] == ""
    assert item["profession"] == ""
    assert item["examplePrompts"] == ["帮我审一份招标文件"]
    assert item["displayName"] == "Weird"
