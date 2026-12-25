"""Business agent -> DSH plugin binding reaches the compiled runtime profile.

A published business agent may bind ``plugin_ids`` (installation ids from
``dsh_plugin_installations``). The compiler must then keep only those enabled
plugins; an empty binding keeps the previous behaviour (every enabled plugin).
"""

from __future__ import annotations

import asyncio
import logging
from copy import deepcopy

import pytest

from app.dsh_runtime.profile import compiler as compiler_module
from app.dsh_runtime.profile.compiler import ModelProfileCompiler
from app.dsh_runtime.profile.plugins import filter_plugins_for_agent, plugin_versions
from app.dsh_runtime.profile.tools import ToolProfileDefinition


class FakeCatalog:
    async def resolve(self, tenant_id, model_instance_id):
        instance = {
            "_id": "model-a", "main_id": tenant_id, "provider_id": "provider-a",
            "model_name": "deepseek-chat", "display_name": "Default A", "status": "active",
            "capabilities": ["chat", "tools"], "max_context_tokens": 64_000,
            "settings": {"max_output_tokens": 4096},
        }
        provider = {"_id": "provider-a", "name": "provider", "provider_type": "openai_compatible", "status": "active"}
        return deepcopy(instance), deepcopy(provider)


class FakeToolCompiler:
    def __init__(self, tools):
        self._tools = tools

    async def compile(self, *, tenant_id, user_id):
        return tuple(self._tools)


def _tool(name: str) -> ToolProfileDefinition:
    return ToolProfileDefinition(
        name=name, version="1", source_type="internal", external_tool_id=name,
        description=name, risk_level="read",
    )


def _plugin(installation_id: str, name: str, tool: str) -> dict:
    return {
        "installation_id": installation_id,
        "name": name,
        "version": "1.0.0",
        "spec": f"{name}@1.0.0",
        "source_scope": "organization",
        "tool_names": [tool],
        "skills": [],
        "commands": [],
        "web_routes": [],
        "client_modules": [],
        "remote_endpoints": [],
        "deferred_tool_contracts": [{"name": tool, "description": f"{tool} contract"}],
    }


P1 = _plugin("650000000000000000000001", "alpha", "alpha_tool")
P2 = _plugin("650000000000000000000002", "beta", "beta_tool")


class FakePluginCatalog:
    def __init__(self, plugins):
        self._plugins = plugins

    async def list_enabled(self, tenant_id, user_id):
        return tuple(deepcopy(self._plugins))


def _install_agents(monkeypatch, agents: dict[str, dict]) -> None:
    """Patch the published-agent reader the compiler calls by agent key."""

    async def load_published_agent(tenant_id: str, key: str):
        agent = agents.get(key)
        return deepcopy(agent) if agent is not None else None

    import app.business_agents as business_agents

    monkeypatch.setattr(business_agents, "load_published_agent", load_published_agent)


def _compiler(tools=()) -> ModelProfileCompiler:
    return ModelProfileCompiler(
        FakeCatalog(),
        tool_compiler=FakeToolCompiler(tools) if tools else None,
        plugin_catalog=FakePluginCatalog([P1, P2]),
    )


def test_bound_agent_compiles_only_its_plugin_and_unbound_agent_keeps_all(monkeypatch) -> None:
    _install_agents(monkeypatch, {
        "agent-a": {"key": "agent-a", "name": "A", "plugin_ids": [P1["installation_id"]]},
        "agent-b": {"key": "agent-b", "name": "B", "plugin_ids": []},
    })

    async def run():
        compiler = _compiler()
        a = await compiler.compile(tenant_id="tenant-a", user_id="user-a", agent_key="agent-a")
        b = await compiler.compile(tenant_id="tenant-a", user_id="user-a", agent_key="agent-b")
        plain = await compiler.compile(tenant_id="tenant-a", user_id="user-a")
        return a, b, plain

    a, b, plain = asyncio.run(run())
    assert [p["installation_id"] for p in a.plugins] == [P1["installation_id"]]
    assert a.plugins[0]["tool_names"] == ["alpha_tool"]
    assert "deferred_tool_contracts" not in a.plugins[0]
    assert a.plugin_versions == plugin_versions(({k: v for k, v in P1.items() if k != "deferred_tool_contracts"},))
    assert "alpha@1.0.0" in a.plugin_versions[0] and "beta@1.0.0" not in "".join(a.plugin_versions)

    for full in (b, plain):
        assert [p["installation_id"] for p in full.plugins] == [P1["installation_id"], P2["installation_id"]]
        assert len(full.plugin_versions) == 2
    assert a.profile_version != b.profile_version


def test_conversation_on_demand_defers_only_the_bound_plugin(monkeypatch) -> None:
    _install_agents(monkeypatch, {
        "agent-a": {"key": "agent-a", "plugin_ids": [P1["installation_id"]]},
        "agent-b": {"key": "agent-b", "plugin_ids": []},
    })

    async def on_demand() -> bool:
        return True

    monkeypatch.setattr(compiler_module, "uses_on_demand_runtime", on_demand)

    async def run():
        compiler = _compiler()
        a = await compiler.compile(tenant_id="tenant-a", user_id="user-a", agent_key="agent-a", conversation=True)
        b = await compiler.compile(tenant_id="tenant-a", user_id="user-a", agent_key="agent-b", conversation=True)
        return a, b

    a, b = asyncio.run(run())
    assert a.plugins == ()
    assert a.plugin_versions == ()
    assert [p["installation_id"] for p in a.deferred_plugins] == [P1["installation_id"]]
    assert a.deferred_plugins[0]["tool_names"] == ["alpha_tool"]
    assert a.deferred_plugins[0]["deferred_tool_contracts"] == [{"name": "alpha_tool", "description": "alpha_tool contract"}]
    host = a.host_payload(gateway_url="http://model", access_token="token")
    assert [p["installation_id"] for p in host["deferredPlugins"]] == [P1["installation_id"]]

    assert b.plugins == ()
    assert [p["installation_id"] for p in b.deferred_plugins] == [P1["installation_id"], P2["installation_id"]]


def test_bound_but_unavailable_plugin_is_absent_and_warned(monkeypatch, caplog) -> None:
    _install_agents(monkeypatch, {"agent-a": {"key": "agent-a", "plugin_ids": [P1["installation_id"]]}})

    async def run():
        compiler = ModelProfileCompiler(
            FakeCatalog(), plugin_catalog=FakePluginCatalog([P2]),
        )
        return await compiler.compile(tenant_id="tenant-a", user_id="user-a", agent_key="agent-a")

    with caplog.at_level(logging.WARNING):
        snapshot = asyncio.run(run())
    assert snapshot.plugins == ()
    assert snapshot.plugin_versions == ()
    assert "business_agent_bound_plugins_absent" in caplog.text
    assert P1["installation_id"] in caplog.text


def test_selected_plugin_cannot_escape_the_agent_binding(monkeypatch) -> None:
    _install_agents(monkeypatch, {"agent-a": {"key": "agent-a", "plugin_ids": [P1["installation_id"]]}})

    async def run():
        compiler = _compiler()
        return await compiler.compile(
            tenant_id="tenant-a", user_id="user-a", agent_key="agent-a",
            selected_plugin_id=P2["installation_id"],
        )

    with pytest.raises(PermissionError):
        asyncio.run(run())


def test_tool_allowlist_still_filters_tools_while_plugin_tools_survive(monkeypatch) -> None:
    _install_agents(monkeypatch, {
        "agent-a": {
            "key": "agent-a", "plugin_ids": [P1["installation_id"]],
            "tool_allowlist": ["allowed_tool"], "sub_agents": [],
        },
    })

    async def run():
        compiler = _compiler(tools=[_tool("allowed_tool"), _tool("blocked_tool"), _tool("call_business_agent")])
        return await compiler.compile(tenant_id="tenant-a", user_id="user-a", agent_key="agent-a")

    snapshot = asyncio.run(run())
    assert [t.name for t in snapshot.tools] == ["allowed_tool"]
    assert [p["installation_id"] for p in snapshot.plugins] == [P1["installation_id"]]
    assert snapshot.plugins[0]["tool_names"] == ["alpha_tool"]


def test_filter_helper_is_a_noop_without_agent_or_binding() -> None:
    plugins = (P1, P2)
    assert filter_plugins_for_agent(plugins, None) == plugins
    assert filter_plugins_for_agent(plugins, {"key": "x"}) == plugins
    assert filter_plugins_for_agent(plugins, {"key": "x", "plugin_ids": []}) == plugins
    assert filter_plugins_for_agent(plugins, {"key": "x", "plugin_ids": ["", "  "]}) == plugins
    assert filter_plugins_for_agent(plugins, {"key": "x", "plugin_ids": [P2["installation_id"], P2["installation_id"]]}) == (P2,)
