"""Business-agent chaining: the `call_business_agent` capability handler.

An agent may delegate a sub-task to another *published* business agent that is
listed in its own ``sub_agents`` binding. The sub-agent runs a normal turn in
its own conversation (its own instructions, skill, knowledge scope, tools and
model), and only its final answer is returned to the caller. Depth is bounded
and cycles are rejected using the per-conversation chain recorded when a
conversation is bound to an agent.
"""
from __future__ import annotations

import json
from typing import Any

from .contracts import CapabilityExecutionContext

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
    if not target_key or not task:
        return {"success": False, "error": "agent_key and task are required"}

    caller = await conversation_agent(context.tenant_id, context.conversation_id)
    if caller is None:
        return {"success": False, "error": "this conversation is not bound to a business agent"}
    caller_agent = await load_published_agent(context.tenant_id, str(caller.get("agent_key") or ""))
    if caller_agent is None:
        return {"success": False, "error": "the calling business agent is no longer available"}
    bound = {
        str(item.get("key")) for item in (caller_agent.get("sub_agents") or [])
        if isinstance(item, dict) and item.get("key")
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
        )
    except Exception as exc:  # noqa: BLE001 - surface a bounded tool error, never crash the caller turn
        return {"success": False, "error": f"failed to start sub-agent turn: {str(exc)[:500]}"}

    await bind_conversation_agent(
        context.tenant_id, turn.conversation_id, target, chain=chain + [target_key]
    )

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
            if event_type == "item.completed" and event.get("item_kind") in {"final_answer", "text"}:
                payload_text = (event.get("payload") or {}).get("text")
                if isinstance(payload_text, str) and payload_text.strip():
                    answer = payload_text
            elif event_type in {"run.completed", "run.failed", "run.cancelled"}:
                final_status = event_type.removeprefix("run.")
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": f"sub-agent stream failed: {str(exc)[:500]}", "conversation_id": turn.conversation_id}

    if final_status != "completed" or not answer:
        return {
            "success": False,
            "error": f"sub-agent run ended with status {final_status}",
            "answer": answer[:8000],
            "conversation_id": turn.conversation_id,
        }
    return {
        "success": True,
        "agent_key": target_key,
        "answer": answer[:16000],
        "conversation_id": turn.conversation_id,
    }
