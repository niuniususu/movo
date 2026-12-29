"""Business-agent chaining: the handler behind ``business_agent.invoke@v1``.

An agent may delegate a sub-task to another *published* business agent that is
listed in its own ``sub_agents`` binding. The sub-agent runs a normal turn in
its own conversation (its own instructions, skill, knowledge scope, tools and
model), and only its final answer is returned to the caller. Depth is bounded
and cycles are rejected using the per-conversation chain recorded when a
conversation is bound to an agent.

Two tools share this handler (agent-as-tool, ADR-0045):

* ``call_business_agent`` — the generic dispatcher. The model passes
  ``agent_key`` + ``task``. Kept for backwards compatibility with older agents
  whose instructions still reference it.
* ``delegate_to_<key>`` — one dedicated tool per bound sub-agent. The model
  passes only ``task``; the target is resolved from ``context.tool_name``
  against the calling agent's own ``sub_agents`` bindings. A delegate tool is
  only kept in a profile when it is allowed by ``tool_allowlist`` (empty
  allowlist = all tools; non-empty = the name must be listed), exactly like
  the generic tool.
"""
from __future__ import annotations

import json
from typing import Any

from .contracts import (
    DELEGATE_TOOL_PREFIX,
    CapabilityExecutionContext,
    delegate_tool_name,
)
from .subagent_progress import SubagentProgress, summary_for_subagent_event

MAX_CHAIN_DEPTH = 3


async def call_business_agent(arguments: dict[str, Any], context: CapabilityExecutionContext) -> dict[str, Any]:
    from app.business_agents import (
        bind_conversation_agent,
        conversation_agent,
        load_published_agent,
    )
    from app.dsh_runtime.application import dsh_runtime_application

    target_key = str(arguments.get("agent_key") or "").strip()
    task = str(arguments.get("task") or "").strip()
    # context.tool_name is the Tool the model actually invoked (set by the
    # capability service from trusted state, never from model arguments).
    tool_name = str(getattr(context, "tool_name", "") or "").strip()
    via_delegate_tool = not target_key and tool_name.startswith(DELEGATE_TOOL_PREFIX)
    if not task:
        return {
            "success": False,
            "error": "task is required" if via_delegate_tool else "agent_key and task are required",
        }
    if not target_key and not via_delegate_tool:
        # Generic call_business_agent (or a direct handler call without any
        # tool context): agent_key is mandatory and the original error stays.
        return {"success": False, "error": "agent_key and task are required"}

    caller = await conversation_agent(context.tenant_id, context.conversation_id)
    if caller is None:
        return {"success": False, "error": "this conversation is not bound to a business agent"}
    caller_agent = await load_published_agent(context.tenant_id, str(caller.get("agent_key") or ""))
    if caller_agent is None:
        return {"success": False, "error": "the calling business agent is no longer available"}
    subs = [
        item for item in (caller_agent.get("sub_agents") or [])
        if isinstance(item, dict) and item.get("key")
    ]
    bound = {str(item.get("key")) for item in subs}
    if not target_key:
        # agent-as-tool: derive the target from the dedicated tool name using
        # the *calling* agent's bindings (normalised: '-' -> '_'). A tool name
        # that matches no bound sub-agent (or a foreign/forged one) is refused.
        target_key = next(
            (
                str(item["key"]) for item in subs
                if delegate_tool_name(str(item["key"])) == tool_name
            ),
            "",
        )
        if not target_key:
            return {
                "success": False,
                "error": f"tool '{tool_name}' does not match any business agent bound to this agent",
                "available": sorted(bound),
            }
    if target_key not in bound:
        return {
            "success": False,
            "error": f"business agent '{target_key}' is not bound to this agent",
            "available": sorted(bound),
        }
    target = await load_published_agent(context.tenant_id, target_key)
    if target is None:
        return {"success": False, "error": f"business agent '{target_key}' is unavailable"}

    chain = [str(item) for item in (caller.get("chain") or [])]
    if target_key in chain:
        return {"success": False, "error": "chaining cycle detected"}
    if len(chain) >= MAX_CHAIN_DEPTH:
        return {"success": False, "error": f"chaining depth limit ({MAX_CHAIN_DEPTH}) reached"}

    chat = dsh_runtime_application.require_chat()
    # Pass-through tool credentials travel with the caller's turn; a chained
    # sub-agent inherits them so its own external tools can authenticate too.
    inherited_tool_auth = dict((context.turn_context or {}).get("tool_auth") or {}) or None
    try:
        turn = await chat.prepare_turn(
            tenant_id=context.tenant_id,
            user_id=context.user_id,
            conversation_id=None,
            text=task,
            model_instance_id=str(target.get("model_instance_id") or "").strip() or None,
            timezone_name=None,
            images=[],
            documents=[],
            knowledge_references=[],
            knowledge_qa_enabled=bool(target.get("knowledge_qa_enabled")),
            knowledge_base_ids=target.get("knowledge_base_ids") or None,
            selected_skill_id=str(target.get("default_skill_id") or "").strip() or None,
            agent_key=target_key,
            tool_auth=inherited_tool_auth,
            # Keep this delegated conversation out of the user's chat list:
            # the delegation is part of the caller's turn, not a second chat.
            subagent_parent_conversation_id=str(context.conversation_id or ""),
            subagent_agent_key=target_key,
        )
    except Exception as exc:  # noqa: BLE001 - surface a bounded tool error, never crash the caller turn
        return {"success": False, "error": f"failed to start sub-agent turn: {str(exc)[:500]}"}

    await bind_conversation_agent(
        context.tenant_id, turn.conversation_id, target, chain=chain + [target_key]
    )

    # The delegation is part of the caller's turn: surface it in the parent
    # timeline as one live ``subagent`` row whose summary follows the child.
    progress = SubagentProgress(
        action_id=str(getattr(context, "action_id", "") or ""),
        message_id=str(getattr(context, "message_id", "") or ""),
        agent_key=target_key,
        agent_name=str(target.get("name") or target_key),
        goal=task,
    )

    async def emit(row: dict[str, Any] | None) -> None:
        if row is None:
            return
        try:
            await context.publish_progress(row)
        except Exception:  # noqa: BLE001 - progress is best effort, never the tool's outcome
            pass

    await emit(progress.started("已委派，正在准备"))
    last_summary = ""
    answer = ""
    final_status = "unknown"
    try:
        async for line in chat.stream(turn, tenant_id=context.tenant_id, user_id=context.user_id):
            text = str(line).strip()
            if not text:
                continue
            try:
                event = json.loads(text)
            except ValueError:
                continue
            event_type = str(event.get("type") or "")
            summary = summary_for_subagent_event(event)
            if summary and summary != last_summary:
                last_summary = summary
                await emit(progress.progress(summary))
            if event_type == "item.completed" and event.get("item_kind") in {"final_answer", "text"}:
                payload_text = (event.get("payload") or {}).get("text")
                if isinstance(payload_text, str) and payload_text.strip():
                    answer = payload_text
            elif event_type in {"run.completed", "run.failed", "run.cancelled"}:
                final_status = event_type.removeprefix("run.")
    except Exception as exc:  # noqa: BLE001
        await emit(progress.failed(f"执行中断：{str(exc)[:160]}"))
        return {"success": False, "error": f"sub-agent stream failed: {str(exc)[:500]}", "conversation_id": turn.conversation_id}

    if final_status != "completed" or not answer:
        await emit(progress.failed(f"执行未完成（{final_status}）"))
        return {
            "success": False,
            "error": f"sub-agent run ended with status {final_status}",
            "answer": answer[:8000],
            "conversation_id": turn.conversation_id,
        }
    await emit(progress.completed(f"已完成：{answer[:120]}"))
    return {
        "success": True,
        "agent_key": target_key,
        "answer": answer[:16000],
        "conversation_id": turn.conversation_id,
    }
