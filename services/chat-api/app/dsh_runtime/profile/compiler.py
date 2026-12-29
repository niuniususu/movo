"""Deterministic compiler from mutable admin rows to an immutable profile."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from typing import Any

from app.context_engine.model_capacity import resolve_capacity
from app.enterprise_capabilities.runtime.contracts import DELEGATE_TOOL_PREFIX, delegate_tool_name
from app.execution_isolation.runtime_policy import uses_on_demand_runtime
from app.dsh_runtime.presentation_prompt import PRESENTATION_VERSION

from .catalog import ModelCatalog, UnavailableModel
from .models import RuntimeProfileSnapshot
from .tools import ToolProfileCompiler, ToolProfileDefinition, apply_agent_tool_approval
from .skills import SkillProfileCompiler
from .plugins import MongoPluginCatalog, filter_plugins_for_agent, plugin_versions


logger = logging.getLogger(__name__)

#: Legacy DSH plugins whose tools only work inside their original agent-bound
#: interaction pages. In the default chat they are dead ends (the travel form
#: page is no longer bound by any agent; the poster mock endpoint is gone), so
#: the generic assistant must not see them. Business agents that bind these
#: plugin ids keep their tools unchanged.
LEGACY_DEFAULT_CHAT_PLUGINS: frozenset[str] = frozenset({"movo-travel-tools", "movo-poster-mock-tools"})

#: Wire contract shared with the generic ``call_business_agent`` capability
#: (business_agent.invoke@v1): ``{"success": bool, ...}``.
_BUSINESS_AGENT_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"success": {"type": "boolean"}},
    "required": ["success"],
    "additionalProperties": True,
}


class ModelProfileCompiler:
    def __init__(
        self,
        catalog: ModelCatalog,
        tool_compiler: ToolProfileCompiler | None = None,
        skill_compiler: SkillProfileCompiler | None = None,
        model_access_policy: Any | None = None,
        plugin_catalog: MongoPluginCatalog | None = None,
        agent_presentation_resolver: Any | None = None,
    ) -> None:
        self._catalog = catalog
        self._tool_compiler = tool_compiler
        self._skill_compiler = skill_compiler
        self._model_access_policy = model_access_policy
        self._plugin_catalog = plugin_catalog
        self._agent_presentation_resolver = agent_presentation_resolver

    async def compile(
        self,
        *,
        tenant_id: str,
        user_id: str = "",
        model_instance_id: str | None = None,
        conversation: bool = False,
        local_workspace: bool = False,
        selected_plugin_id: str = "",
        agent_key: str | None = None,
    ) -> RuntimeProfileSnapshot:
        agent: dict[str, Any] | None = None
        if agent_key:
            from app.business_agents import load_published_agent
            agent = await load_published_agent(tenant_id, agent_key)
        if agent is not None and not model_instance_id:
            model_instance_id = str(agent.get("model_instance_id") or "").strip() or None
        authorized_model_id = model_instance_id
        if self._model_access_policy is not None and user_id:
            authorized_model_id = await self._model_access_policy.resolve_model_id(
                main_id=tenant_id,
                user_id=user_id,
                model_id=model_instance_id,
                capability="chat",
            )
        instance, provider = await self._catalog.resolve(tenant_id, authorized_model_id)
        self._validate(instance, provider, tenant_id)
        raw_capabilities = instance.get("capabilities", [])
        if isinstance(raw_capabilities, str):
            raw_capabilities = [raw_capabilities]
        capabilities = tuple(sorted({str(value) for value in raw_capabilities if str(value)}))

        async def compile_tools_and_skills():
            tools = await self._tool_compiler.compile(tenant_id=tenant_id, user_id=user_id) if self._tool_compiler else ()
            tools = self._apply_agent_tool_policy(tools, agent)
            skills = await self._skill_compiler.compile(
                tenant_id=tenant_id, user_id=user_id, tools=tools, agent=agent,
            ) if self._skill_compiler else None
            return tools, skills

        async def load_plugins():
            if self._plugin_catalog is None:
                return ()
            enabled = await self._plugin_catalog.list_enabled(tenant_id, user_id)
            return filter_plugins_for_agent(enabled, agent)

        (tools, skill_profile), plugins = await asyncio.gather(compile_tools_and_skills(), load_plugins())
        if agent is None:
            # Default chat (no business agent): legacy travel/poster plugins are
            # dead ends now that the standard-block business agents own those
            # flows. Roadbook/poster requests are routed to those agents; the
            # generic assistant must not call travel_plan_form / poster_*.
            plugins = tuple(
                plugin for plugin in plugins
                if str(plugin.get("name") or "") not in LEGACY_DEFAULT_CHAT_PLUGINS
            )
        if agent is not None:
            # An Agent with an explicit tool allowlist must not see unrelated
            # plugin tools. Keep only plugins that are bound explicitly or
            # provide at least one tool named in the allowlist.
            allowed_names = {str(name) for name in (agent.get("tool_allowlist") or []) if str(name).strip()}
            if allowed_names:
                bound_plugin_ids = {str(item) for item in (agent.get("plugin_ids") or []) if str(item).strip()}

                def _plugin_tool_names(plugin: dict[str, Any]) -> set[str]:
                    names: set[str] = {str(name) for name in (plugin.get("tool_names") or [])}
                    for key in ("deferred_tool_contracts", "tool_contracts", "tools"):
                        for contract in plugin.get(key) or []:
                            if isinstance(contract, dict):
                                for field in ("name", "tool_name", "function_name"):
                                    if contract.get(field):
                                        names.add(str(contract[field]))
                            elif isinstance(contract, str):
                                names.add(contract)
                    return names

                def _plugin_visible(plugin: dict[str, Any]) -> bool:
                    if str(plugin.get("installation_id") or "") in bound_plugin_ids:
                        return True
                    return bool(_plugin_tool_names(plugin) & allowed_names)

                plugins = tuple(plugin for plugin in plugins if _plugin_visible(plugin))
        on_demand = bool(user_id) and await uses_on_demand_runtime()
        selected_plugin = None
        if selected_plugin_id:
            selected_plugin = next((p for p in plugins if p["installation_id"] == selected_plugin_id), None)
            if selected_plugin is None:
                raise PermissionError("Selected plugin is unavailable")
        deferred_plugins = plugins if conversation and on_demand and selected_plugin is None else ()
        if selected_plugin is not None:
            plugins = (selected_plugin,)
        elif conversation and on_demand:
            plugins = ()
        plugins = tuple({key: value for key, value in plugin.items()
                         if key not in {"standalone_ui_candidate", "deferred_tool_contracts"}}
                        for plugin in plugins)
        # A plugin registers its tools in the DSH runtime's single tool registry,
        # and so does the gateway tool bridge for every built-in capability in
        # ``tools``. The registry rejects a second registration of the same
        # name, which used to surface as "tool ... is already registered" at
        # session start. When an explicitly bound plugin provides a tool, the
        # plugin's definition wins: drop the same-named built-in descriptor.
        plugin_tool_names: set[str] = set()
        for plugin in plugins:
            plugin_tool_names.update(str(name) for name in (plugin.get("tool_names") or []) if str(name).strip())
        if plugin_tool_names:
            builtin_names = {tool.name for tool in tools}
            shadowed = sorted(builtin_names & plugin_tool_names)
            if shadowed:
                logger.warning("runtime profile: plugin tools shadow built-in tools: %s", ", ".join(shadowed))
                tools = tuple(tool for tool in tools if tool.name not in plugin_tool_names)
        presentation = await self._agent_presentation_resolver(tenant_id) if self._agent_presentation_resolver else None
        output_limit = int((instance.get("settings") or {}).get("max_output_tokens") or 0)
        capacity = resolve_capacity(instance["model_name"], instance.get("max_context_tokens"), output_limit)
        payload: dict[str, Any] = {
            "schema_version": "askai.runtime-profile.v1",
            "presentation_version": PRESENTATION_VERSION,
            "tenant_id": tenant_id,
            "subject_user_id": user_id,
            "model_source_tenant_id": str(instance.get("main_id")),
            "model_instance_id": str(instance.get("_id")),
            "provider_id": str(provider.get("_id")),
            "provider_type": str(provider.get("provider_type") or "openai_compatible"),
            "provider_name": str(provider.get("name") or provider.get("code") or "model-provider"),
            "model_name": str(instance.get("model_name") or "").strip(),
            "display_name": str(instance.get("display_name") or instance.get("model_name") or "").strip(),
            "capabilities": capabilities,
            "context_window": capacity.tokens,
            "max_output_tokens": output_limit,
            "tool_versions": tuple(item.version for item in tools),
            "tools": tuple(item.model_dump(mode="json") for item in tools),
            "skills": tuple(item.model_dump(mode="json") for item in (skill_profile.skills if skill_profile else ())),
            "writing_styles": tuple(item.model_dump(mode="json") for item in (skill_profile.writing_styles if skill_profile else ())),
            "skill_versions": tuple(item.version for item in (skill_profile.skills if skill_profile else ())),
            "workflow_versions": tuple(
                item.version for item in (skill_profile.skills if skill_profile else ()) if item.kind == "workflow"
            ),
            "business_instructions": self._agent_instructions(agent),
        }
        # Server placement policy must not restrict a desktop workspace session.
        if not plugins and on_demand and not local_workspace:
            payload["runtime_placement"] = "enterprise-host"
        if deferred_plugins:
            payload["deferred_plugins"] = deferred_plugins
        if plugins:
            payload["plugins"] = plugins
            payload["plugin_versions"] = plugin_versions(plugins)
        agent_name = ""
        if agent is not None:
            agent_name = str(agent.get("name") or "").strip()
        if not agent_name and presentation:
            agent_name = str(presentation.get("name") or "").strip()
        if agent_name:
            payload["agent_name"] = agent_name[:80]
        content_hash = self.content_hash(payload)
        return RuntimeProfileSnapshot(
            **payload,
            content_hash=content_hash,
            profile_version=f"rp-{content_hash[:24]}",
        )

    #: The single built-in chaining tool exposed to business agents that bind sub-agents.
    BUSINESS_AGENT_TOOL_NAME = "call_business_agent"

    @classmethod
    def _apply_agent_tool_policy(
        cls,
        tools: tuple[Any, ...],
        agent: dict[str, Any] | None,
    ) -> tuple[Any, ...]:
        """Apply the business agent's tool policy on top of the user's tool profile.

        * Non-agent chats never see the chaining tool.
        * Restricted tools (external tool rows compiled with
          ``config.restricted = true``) are visible only when the agent's
          ``tool_allowlist`` explicitly names them. An empty allowlist never
          grants a restricted tool, and non-agent chats never see one.
        * A non-empty ``tool_allowlist`` restricts the effective tool set to the
          listed names (so an agent can be given only its own business tools,
          or an explicit allowlist that includes base tools).
        * An agent without bound sub-agents never sees the chaining tool.
        * agent-as-tool (ADR-0045): every bound sub-agent gets its own
          ``delegate_to_<key>`` tool whose description comes from the binding.
          The delegate tools obey the same allowlist rule as
          ``call_business_agent``: empty allowlist keeps them; a non-empty
          allowlist must include the delegate tool name. For older agents whose
          allowlist omits the delegate tools but includes
          ``call_business_agent``, the generic dispatcher (agent_key + task)
          stays available and reaches every bound sub-agent.
        * A binding whose normalised tool name collides with an already selected
          tool or an earlier binding is skipped and logged; the compiled
          profile never contains duplicate names.
        * The agent's explicit ``tool_approval`` policy is applied to the final
          tool set by ``apply_agent_tool_approval`` (T-0077, profile/tools.py).
        """
        def visible(item: Any, allow: set[str]) -> bool:
            name = getattr(item, "name", "")
            if getattr(item, "restricted", False) and name not in allow:
                return False
            return not allow or name in allow

        if agent is None:
            return tuple(
                item for item in tools
                if getattr(item, "name", "") != cls.BUSINESS_AGENT_TOOL_NAME
                and not getattr(item, "restricted", False)
            )
        allow = {str(name) for name in (agent.get("tool_allowlist") or []) if str(name).strip()}
        selected = [item for item in tools if visible(item, allow)]
        subs = [
            item for item in (agent.get("sub_agents") or [])
            if isinstance(item, dict) and str(item.get("key") or "").strip()
        ]
        if not subs:
            selected = [item for item in selected if getattr(item, "name", "") != cls.BUSINESS_AGENT_TOOL_NAME]
        else:
            taken = {getattr(item, "name", "") for item in selected}
            for binding in subs:
                definition = cls._delegate_tool_definition(binding)
                if allow and definition.name not in allow:
                    # Published snapshots compiled before the naming fix list
                    # the raw key spelling (``delegate_to_web-scout``) while
                    # the runtime registers ``delegate_to_web_scout`` (tool
                    # names admit no hyphen). Accept the legacy allowlist
                    # entry so those agents keep their delegate tools; the
                    # runtime normalises the same alias in the prompt.
                    legacy_name = f"{DELEGATE_TOOL_PREFIX}{str(binding.get('key') or '').strip()}"
                    if legacy_name == definition.name or legacy_name not in allow:
                        continue
                if definition.name in taken:
                    logger.warning(
                        "delegate_tool_name_conflict skipped=%s agent_key=%s binding_key=%s",
                        definition.name, agent.get("key"), binding.get("key"),
                    )
                    continue
                selected.append(definition)
                taken.add(definition.name)
        return apply_agent_tool_approval(tuple(selected), agent)

    @classmethod
    def _delegate_tool_definition(cls, binding: dict[str, Any]) -> ToolProfileDefinition:
        """Compile one ``sub_agents`` binding into a dedicated agent-as-tool."""
        key = str(binding.get("key") or "").strip()
        name = delegate_tool_name(key)
        display_name = str(binding.get("name") or key).strip() or key
        binding_description = str(binding.get("description") or "").strip()
        description = (
            f"把子任务委派给已绑定的业务子 Agent「{display_name}」（key: {key}）。"
            + (f"{binding_description}。" if binding_description else "")
            + "子 Agent 在独立会话里用自己的 instructions/skills/knowledge/tools 运行，只返回最终答复；"
            "调用方保留对话控制权，拿到答复后继续处理或汇总给用户。"
        )[:4000]
        payload: dict[str, Any] = {
            "name": name,
            "source_type": "internal",
            "capability_ref": "business_agent.invoke@v1",
            "external_tool_id": name,
            "display_name": display_name[:512],
            "description": description,
            "input_schema": {
                "type": "object",
                "properties": {
                    "task": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": 20000,
                        "description": "交给该子 Agent 的清晰、自包含的任务说明（子 Agent 看不到当前对话）",
                    },
                },
                "required": ["task"],
                "additionalProperties": False,
            },
            "output_schema": _BUSINESS_AGENT_OUTPUT_SCHEMA,
            "output_validation": "strict",
            "risk_level": "write",
            "required_scopes": ("capabilities:write",),  # same as call_business_agent
            "timeout_ms": 300_000,
            "idempotent": False,
        }
        digest = hashlib.sha256(
            json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()[:24]
        return ToolProfileDefinition(version=f"delegate-{digest}", **payload)

    @classmethod
    def _agent_instructions(cls, agent: dict[str, Any] | None) -> str:
        """Compose the business instructions, including the bound sub-agent roster."""
        if agent is None:
            return ""
        text = str(agent.get("instructions") or "").strip()
        subs = [item for item in (agent.get("sub_agents") or []) if isinstance(item, dict) and item.get("key")]
        # Business-pack prompts are compiled with the same roster section, so
        # the stored prompt already is the final runtime prompt. Only legacy
        # hand-written agents need the roster appended here.
        if subs and "## 可调用的业务子 Agent" not in text:
            roster = "\n".join(
                f"- {item.get('key')}（工具 {delegate_tool_name(str(item.get('key')))}）："
                f"{str(item.get('description') or '').strip()}"
                for item in subs
            )
            block = (
                "## 可调用的业务子 Agent\n"
                "下列每个已绑定的业务 Agent 都有一个专用工具 delegate_to_<key>（名称见每行括号）。"
                "优先直接调用对应的专用工具，传入清晰的任务说明 task；子 Agent 会返回它的最终答复，"
                "你据此继续处理或汇总给用户。\n"
                "兼容说明：旧的通用工具 call_business_agent（传入 agent_key 与 task）仍可使用。\n"
                f"{roster}"
            )
            text = (text + "\n\n" + block).strip() if text else block
        # Normalise legacy hyphenated delegate spellings that older published
        # snapshots carry in their prompt roster / per-stage tool lists to the
        # canonical registered tool name.
        for item in subs:
            raw_key = str(item.get("key") or "").strip()
            canonical = delegate_tool_name(raw_key)
            legacy = f"{DELEGATE_TOOL_PREFIX}{raw_key}"
            if legacy != canonical and legacy in text:
                text = text.replace(legacy, canonical)
        return text[:20000]

    @staticmethod
    def content_hash(payload: dict[str, Any]) -> str:
        canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @staticmethod
    def _validate(instance: dict[str, Any], provider: dict[str, Any], tenant_id: str) -> None:
        if str(instance.get("main_id")) != tenant_id:
            raise ValueError("cross-tenant model access is forbidden")
        if instance.get("status") != "active":
            raise UnavailableModel("model instance is disabled")
        if provider.get("status", "active") != "active":
            raise UnavailableModel("model provider is disabled")
        raw_capabilities = instance.get("capabilities", [])
        if isinstance(raw_capabilities, str):
            raw_capabilities = [raw_capabilities]
        capabilities = {str(value) for value in raw_capabilities}
        if not capabilities.intersection({"chat", "text"}):
            raise UnavailableModel("model instance has no chat capability")
        if not str(instance.get("model_name") or "").strip():
            raise UnavailableModel("model name is empty")
