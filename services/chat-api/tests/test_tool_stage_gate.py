"""External/plugin stage-check bridge: ownership check, claims binding, guard forwarding."""
from __future__ import annotations

import sys
import types
from types import SimpleNamespace

import pytest

if "resource" not in sys.modules:
    resource = types.ModuleType("resource")
    resource.RLIMIT_CPU = resource.RLIMIT_AS = resource.RLIMIT_FSIZE = 1
    resource.setrlimit = lambda *args: None
    resource.getrlimit = lambda *args: (1, 1)
    sys.modules["resource"] = resource
if "fcntl" not in sys.modules:
    fcntl = types.ModuleType("fcntl")
    fcntl.LOCK_EX = fcntl.LOCK_SH = fcntl.LOCK_NB = fcntl.LOCK_UN = 1
    fcntl.flock = fcntl.lockf = lambda *args: None
    sys.modules["fcntl"] = fcntl

from app.enterprise_capabilities.tools import service as tool_service
from app.enterprise_capabilities.tools.service import EnterpriseToolService, ToolPolicyDenied


class FakeRepository:
    def __init__(self, binding):
        self.binding = binding

    async def session_binding(self, session_id):
        assert session_id == "session-1"
        return self.binding


def _service(binding):
    service = object.__new__(EnterpriseToolService)
    service._repository = FakeRepository(binding)
    return service


CLAIMS = SimpleNamespace(tenant_id="t1", user_id="u1")


class GuardContext:
    def __init__(self, context):
        self.__dict__.update(vars(context))


@pytest.mark.anyio
async def test_plugin_stage_check_forwards_binding_context_and_returns_block(monkeypatch):
    captured = {}

    async def fake_guard(capability_ref, arguments, context):
        captured.update(ref=capability_ref, arguments=arguments, context=context)
        return {"success": False, "code": "business_pack_stage_blocked", "message": "wrong stage"}

    monkeypatch.setattr(tool_service, "enforce_business_pack_stage", fake_guard)
    binding = {
        "tenant_id": "t1", "user_id": "u1", "conversation_id": "conv-1",
        "active_turn": {"turn_context": {"agent_key": "agent-x"}, "turn_metadata": {"model": "m"}},
    }
    result = await _service(binding).check_business_pack_stage(
        session_id="session-1", tool_name="plugin_tool", arguments={"q": "x"}, claims=CLAIMS,
    )
    assert result["blocked"] is True and result["result"]["code"] == "business_pack_stage_blocked"
    assert captured["ref"] == "plugin_tool" and captured["arguments"] == {"q": "x"}
    assert captured["context"].conversation_id == "conv-1" and captured["context"].tool_name == "plugin_tool"
    assert captured["context"].tenant_id == "t1" and captured["context"].user_id == "u1"
    assert captured["context"].turn_context == {"agent_key": "agent-x", "model": "m"}


@pytest.mark.anyio
async def test_plugin_stage_check_allows_when_guard_returns_none_and_rejects_foreign_binding(monkeypatch):
    async def allow_guard(capability_ref, arguments, context):
        return None

    monkeypatch.setattr(tool_service, "enforce_business_pack_stage", allow_guard)
    allowed = await _service({"tenant_id": "t1", "user_id": "u1", "conversation_id": "conv-1"}).check_business_pack_stage(
        session_id="session-1", tool_name="plugin_tool", arguments={}, claims=CLAIMS,
    )
    assert allowed == {"blocked": False, "result": None}
    missing = await _service(None).check_business_pack_stage(
        session_id="session-1", tool_name="plugin_tool", arguments={}, claims=CLAIMS,
    )
    assert missing == {"blocked": False, "result": None}
    with pytest.raises(ToolPolicyDenied, match="does not match"):
        await _service({"tenant_id": "other", "user_id": "u1"}).check_business_pack_stage(
            session_id="session-1", tool_name="plugin_tool", arguments={}, claims=CLAIMS,
        )


@pytest.mark.anyio
async def test_new_base_agent_capabilities_are_registered_with_safe_schemas():
    from app.enterprise_capabilities.runtime.adapters import build_default_registry
    from app.enterprise_capabilities.runtime.catalog import InternalCapabilityCatalog

    registry = build_default_registry()
    definitions = {item.tool_name: item for item in InternalCapabilityCatalog().definitions()}
    for ref, tool, schema_key in [
        ("intake.extract_brief@v1", "intake_extract_brief", "schema"),
        ("review.check@v1", "review_check", "criteria"),
        ("trade.compare_offers@v1", "trade_compare_offers", "offers"),
    ]:
        assert ref in registry.refs(), ref
        definition = definitions[tool]
        assert definition.capability_ref == ref
        assert schema_key in definition.input_schema["properties"]
    assert definitions["trade_compare_offers"].risk_level == "read"
    assert definitions["review_check"].risk_level == "read"


def test_plugin_stage_check_endpoint_is_registered_on_the_internal_router():
    from app.api.endpoints import dsh_tool_gateway

    paths = {route.path for route in dsh_tool_gateway.internal_router.routes}
    assert "/internal/dsh/tools/stage-check" in paths
