#!/usr/bin/env python3
"""T-0105c · compiler/restricted gate unit test (pure functions, no DB/network).

Runs the REAL chat-api profile code mounted from the current source tree (inside
a short-lived container, see selftest.mjs) and asserts the restricted visibility
gate added for sandbox_exec:

  * restricted tool + empty allowlist      -> hidden
  * restricted tool + explicit allowlist   -> visible
  * unrestricted tool + empty allowlist    -> visible (old behaviour unchanged)
  * unrestricted tool + non-matching allow -> hidden (old allowlist semantics)
  * agent is None                          -> restricted hidden, plain kept
  * _compile_http reads config.restricted  -> True, serialized profile has no
    'restricted' key (excluded from model_dump; runtime host untouched)
  * a restricted/unrestricted pair round-trips through _apply_agent_tool_policy
  * the agent's non-tool fields / sub-agent chaining behaviour is untouched

Exit 0 iff all assertions pass. Prints one JSON line prefixed COMPILER_SELFTEST=.
"""
from __future__ import annotations

import json
import sys
import traceback

results = []
failures = []


def check(name, cond, detail=""):
    ok = bool(cond)
    results.append({"name": name, "ok": ok, "detail": str(detail)[:500]})
    if not ok:
        failures.append(name + (": " + str(detail)[:500] if detail else ""))


def main() -> int:
    from app.dsh_runtime.profile.tools import ToolProfileDefinition, ToolProfileCompiler
    from app.dsh_runtime.profile.compiler import ModelProfileCompiler

    def grab(name, **kw):
        base = dict(
            version="v1", source_type="http", external_tool_id="t-" + name,
            display_name=name, description="test tool " + name,
            input_schema={"type": "object", "properties": {}}, output_schema={},
            output_validation="none", risk_level="write", approval_required=False,
            timeout_ms=15000,
        )
        base.update(kw)
        return ToolProfileDefinition(name=name, **base)

    restricted = grab("askai_http_sandbox_exec_0123456789", restricted=True)
    plain = grab("askai_http_plain_aaaaaaaaaa")

    apply = ModelProfileCompiler._apply_agent_tool_policy

    names = lambda items: sorted(t.name for t in items)

    # 1) non-agent chats: restricted never visible, plain kept, chaining tool hidden
    out = apply((restricted, plain), None)
    check("none:restrictedHidden", [t.name for t in out] == [plain.name], names(out))

    chaining = grab("call_business_agent")
    out = apply((restricted, plain, chaining), None)
    check("none:chainingHiddenToo", sorted(t.name for t in out) == sorted([plain.name]), names(out))

    # 2) empty allowlist = "all tools" for plain tools, but NOT for restricted ones
    empty_agent = {"tool_allowlist": [], "sub_agents": []}
    out = apply((restricted, plain), empty_agent)
    check("emptyAllowlist:restrictedHidden", [t.name for t in out] == [plain.name], names(out))

    # 3) explicit allowlist naming the restricted tool -> only that one
    allow_r = {"tool_allowlist": [restricted.name], "sub_agents": []}
    out = apply((restricted, plain), allow_r)
    check("allowRestrictedOnly:seesRestricted", [t.name for t in out] == [restricted.name], names(out))

    # 4) explicit allowlist naming a plain tool -> restricted stays hidden
    allow_p = {"tool_allowlist": [plain.name], "sub_agents": []}
    out = apply((restricted, plain), allow_p)
    check("allowPlainOnly:restrictedHidden", [t.name for t in out] == [plain.name], names(out))

    # 5) both allowed -> both visible
    allow_both = {"tool_allowlist": [restricted.name, plain.name], "sub_agents": []}
    out = apply((restricted, plain), allow_both)
    check("allowBoth:bothVisible", names(out) == sorted([restricted.name, plain.name]), names(out))

    # 6) a NON-restricted tool with empty allowlist must still be visible (regression)
    out = apply((plain,), empty_agent)
    check("regression:plainVisibleWithEmptyAllowlist", [t.name for t in out] == [plain.name], names(out))

    # 7) a restricted internal-like object without the attribute behaves as before
    class Legacy:
        name = "legacy_tool"

    out = apply((Legacy(),), empty_agent)
    check("regression:legacyObjectNoRestrictedAttr", [getattr(t, "name", "") for t in out] == ["legacy_tool"])

    # 8) _compile_http fake database row with config.restricted -> restricted True
    compiler = ToolProfileCompiler(None)
    schema_nodes = [
        {"name": "code", "type": "String", "location": "Body", "required": True, "description": "source"},
        {"name": "language", "type": "String", "location": "Body", "required": True, "description": "python|node"},
        {"name": "stdin", "type": "String", "location": "Body", "required": False, "description": "stdin"},
        {"name": "timeout_seconds", "type": "Number", "location": "Body", "required": False, "description": "seconds"},
    ]
    row_restricted = {
        "id": "0123456789abcdef01234567", "name": "sandbox_exec", "type": "http",
        "description": "run code in a sandbox",
        # list_enabled_descriptors lifts config.inputSchema to the row's top level;
        # _compile_http reads row["inputSchema"] (not config's).
        "inputSchema": schema_nodes,
        "config": {
            "url": "http://host.docker.internal:17897/exec", "method": "POST",
            "restricted": True, "riskLevel": "dangerous", "timeoutSeconds": 45,
            "inputSchema": schema_nodes,
        },
    }
    compiled = compiler._compile_http(row_restricted)
    check("compileHttp:restrictedTrue", compiled.restricted is True, compiled.restricted)
    check("compileHttp:expectedName", compiled.name.startswith("askai_http_sandbox_exec_"), compiled.name)
    check("compileHttp:requiredArgs",
          set(compiled.input_schema.get("required") or []) == {"code", "language"},
          compiled.input_schema.get("required"))
    check("compileHttp:timeoutMs45000", compiled.timeout_ms == 45000, compiled.timeout_ms)
    check("compileHttp:riskDangerous", compiled.risk_level == "dangerous", compiled.risk_level)
    dumped = compiled.model_dump(mode="json")
    check("compileHttp:restrictedNotSerialized", "restricted" not in dumped, sorted(dumped)[:6])
    check("compileHttp:noRestrictedInJson", "restricted" not in json.dumps(dumped), "")

    # 9) row without restricted flag stays False (legacy rows unaffected)
    row_plain = dict(row_restricted)
    row_plain["id"] = "fedcba9876543210fedcba98"
    row_plain["name"] = "plain_tool"
    row_plain["config"] = {k: v for k, v in row_restricted["config"].items() if k != "restricted"}
    plain_compiled = compiler._compile_http(row_plain)
    check("compileHttp:defaultRestrictedFalse", plain_compiled.restricted is False, plain_compiled.restricted)
    check("compileHttp:plainName", plain_compiled.name.startswith("askai_http_plain_tool_"), plain_compiled.name)
    # and the default-model path leaves the serialized shape exactly classic
    check("compileHttp:plainFieldsUnchanged",
          {"name", "version", "source_type", "external_tool_id", "input_schema", "risk_level"} <= set(dumped),
          sorted(dumped)[:6])

    # 10) a restricted object produced by _compile_http is filtered exactly like the handmade one
    out = apply((compiled, plain_compiled), {"tool_allowlist": [], "sub_agents": []})
    check("compiledEmptyAllowlist:restrictedHidden", [t.name for t in out] == [plain_compiled.name], names(out))
    out = apply((compiled, plain_compiled), {"tool_allowlist": [compiled.name], "sub_agents": []})
    check("compiledExplicit:restrictedVisible", [t.name for t in out] == [compiled.name], names(out))

    # 11) sub-agent chaining still works as before for non-restricted tools
    agent_with_subs = {
        "tool_allowlist": [], "sub_agents": [{"key": "helper", "name": "Helper", "description": "helps"}],
    }
    chaining_tool = grab("call_business_agent", source_type="internal")
    out = apply((plain, chaining_tool), agent_with_subs)
    out_names = [t.name for t in out]
    check("chaining:delegateStillAdded", any(n.startswith("delegate_to_") for n in out_names), out_names)
    check("chaining:callBusinessAgentStillAdded", "call_business_agent" in out_names, out_names)

    ok = not failures
    print("COMPILER_SELFTEST=" + json.dumps({"ok": ok, "passed": sum(1 for r in results if r['ok']), "total": len(results),
                                              "failures": failures, "results": results}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        print("COMPILER_SELFTEST=" + json.dumps({"ok": False, "error": traceback.format_exc()[-3000:]}))
        raise SystemExit(2)
