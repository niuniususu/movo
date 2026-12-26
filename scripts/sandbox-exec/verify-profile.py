#!/usr/bin/env python3
"""T-0105c real-compiler verification, run *inside* the chat-api container.

The wrapper ``verify-profile.mjs`` copies this file into the container and
runs it with ``docker exec -w /app python /tmp/...``. It compiles the real
runtime profile for the data-analyst agent, every other active business
agent, and a non-agent chat, then checks the restricted ``sandbox_exec``
visibility:

  active mode : data-analyst has sandbox_exec; nobody else does.
  staged mode : nobody has it yet (tool still disabled until chat-api is
                rebuilt with the restricted gate).

Why the availability stub: chat-api's vision capability check decrypts stored
model credentials with MODEL_CONFIG_SECRET, which is not present in the
running chat-api container's env. That check is unrelated to external tool
visibility, so this verification swaps only ``internal_availability`` for a
stub that reports no unavailable capabilities. Everything else (tool compile,
agent allowlist policy, restricted gate, plugin filter, skill compile) is the
real production code.

Env: MOVO_VERIFY_TENANT, MOVO_VERIFY_USER, MOVO_VERIFY_MODE,
     MOVO_VERIFY_EXPECT (compiled sandbox tool name), MOVO_VERIFY_AGENT
Prints one ``VERIFY_RESULT=<json>`` line; exit 0 iff all checks pass.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import traceback

TENANT = os.environ.get("MOVO_VERIFY_TENANT", "")
USER = os.environ.get("MOVO_VERIFY_USER", "")
MODE = os.environ.get("MOVO_VERIFY_MODE", "active")
EXPECT = os.environ.get("MOVO_VERIFY_EXPECT", "")
AGENT_KEY = os.environ.get("MOVO_VERIFY_AGENT", "data-analyst")
SANDBOX_RE = re.compile(r"^askai_http_sandbox_exec_[0-9a-f]{10}$")


class AvailabilityStub:
    """No-op for the vision capability check (needs MODEL_CONFIG_SECRET)."""

    async def unavailable_for_profile(self, refs, tenant_id, user_id):
        return set()


def sandbox_names(names):
    return sorted(n for n in names if n == EXPECT or SANDBOX_RE.match(n) or n == "sandbox_exec")


async def main() -> int:
    from app.core.db import get_db, init_db
    from app.dsh_runtime.profile.catalog import MongoModelCatalog
    from app.dsh_runtime.profile.compiler import ModelProfileCompiler
    from app.dsh_runtime.profile.plugins import MongoPluginCatalog
    from app.dsh_runtime.profile.skills import MongoSkillCatalog, SkillProfileCompiler
    from app.dsh_runtime.profile.tools import (
        MongoToolCatalog, ToolProfileCompiler,
    )
    from app.enterprise_capabilities.runtime import InternalCapabilityCatalog
    from app.governance.position_policy import MongoEmployeePolicyResolver
    from app.product.extensions import get_product_extension

    checks = []
    details = {}

    def check(name, ok, detail=""):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})
        return bool(ok)

    init_db()
    db = get_db()
    ext = get_product_extension()
    tool_compiler = ToolProfileCompiler(
        MongoToolCatalog(), InternalCapabilityCatalog(), MongoEmployeePolicyResolver(),
        internal_availability=AvailabilityStub(),
    )
    compiler = ModelProfileCompiler(
        MongoModelCatalog(), tool_compiler, SkillProfileCompiler(MongoSkillCatalog()),
        ext.model_access_policy, MongoPluginCatalog(),
        agent_presentation_resolver=ext.agent_presentation_resolver,
    )

    keys = []
    async for doc in db["business_agents"].find({"main_id": TENANT, "status": "active"}):
        key = str(doc.get("key") or "")
        if key:
            keys.append(key)
    keys = sorted(set(keys))
    details["agentKeys"] = keys

    # Raw external tool definitions (before any agent policy) — shows the gate flag.
    raw_tools = await tool_compiler.compile(tenant_id=TENANT, user_id=USER)
    raw_by_name = {t.name: t for t in raw_tools}
    details["rawToolCount"] = len(raw_tools)
    restricted_now = sorted(name for name, t in raw_by_name.items() if getattr(t, "restricted", False))
    details["restrictedToolNames"] = restricted_now
    details["rawSandboxNames"] = sandbox_names(list(raw_by_name))

    snapshots = {}
    failures = []
    for key in keys:
        snap = await compiler.compile(tenant_id=TENANT, user_id=USER, agent_key=key)
        names = [t.name for t in snap.tools]
        snapshots[key] = {"count": len(names), "sandbox": sandbox_names(names)}
        # Every non-data-analyst agent — including the ones with an EMPTY
        # toolAllowlist (which normally means "all tools") — must not see it.
        if key != AGENT_KEY:
            bad = sandbox_names(names)
            if not check(f"agent:{key}:no_sandbox", not bad, bad):
                failures.append(key)

    no_agent = await compiler.compile(tenant_id=TENANT, user_id=USER, agent_key=None)
    no_agent_names = [t.name for t in no_agent.tools]
    snapshots["<no-agent>"] = {"count": len(no_agent_names), "sandbox": sandbox_names(no_agent_names)}
    check("nonAgent:no_sandbox", not sandbox_names(no_agent_names), sandbox_names(no_agent_names))

    target = snapshots.get(AGENT_KEY, {"count": 0, "sandbox": []})
    if MODE == "active":
        check("raw:expectIsRestricted", EXPECT in raw_by_name and getattr(raw_by_name[EXPECT], "restricted", False),
              {"expect": EXPECT, "restricted": restricted_now})
        check("dataAnalyst:hasSandbox", EXPECT in target["sandbox"], target)
        details["mode"] = "active"
    else:
        check("dataAnalyst:noSandboxWhileStaged", not target["sandbox"], target)
        details["mode"] = "staged"

    # Profile serialization must not leak the compile-only flag to runtime-host.
    one = next((t for t in raw_tools if t.name == EXPECT), None)
    if one is not None:
        dumped = one.model_dump(mode="json")
        check("serialized:noRestrictedField", "restricted" not in dumped, sorted(dumped)[:8])

    details["dataAnalyst"] = target
    details["snapshots"] = snapshots
    details["expect"] = EXPECT
    details["agentKey"] = AGENT_KEY
    details["tenant"] = TENANT
    ok = all(c["ok"] for c in checks)
    print("VERIFY_RESULT=" + json.dumps({"ok": ok, "checks": checks, "details": details}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    try:
        raise SystemExit(asyncio.run(main()))
    except SystemExit:
        raise
    except Exception:  # pragma: no cover - report and fail
        print("VERIFY_RESULT=" + json.dumps({"ok": False, "error": traceback.format_exc()[-3000:]}, ensure_ascii=False))
        raise SystemExit(1)
