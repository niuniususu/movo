"""Model-decided business-agent routing for the default MOVO chat.

The platform must not guess a business agent from keywords or bigram overlap:
whether a message belongs to a specialised agent is a semantic decision. This
module asks the configured chat model to pick one routing-enabled agent (or
stay on the generic assistant) from a compact catalog of public metadata.
Deterministic block continuations stay in business_agents.py.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any

from app.core.db import get_db

logger = logging.getLogger(__name__)

ROUTING_TIMEOUT_SECONDS = 12.0

ROUTING_SYSTEM_PROMPT = """You are the routing decision model for the MOVO assistant.

Given the latest user message, the recent conversation, the currently bound agent
and the catalog of available business agents, decide who should answer this turn.

Rules:
1. Choose a business agent only when the user clearly needs that agent's specialised
   workflow/capabilities (for example poster/cover visual design, or a travel
   roadmap). A generic request for tables, charts, spreadsheets, documents, files,
   code, search, summaries, explanations or ordinary Q&A must go to the generic
   assistant (agentKey = null). Never select an agent just because the message
   contains a word like 图, 表, 生成 or 设计.
2. If currentAgentKey is set and this message is a follow-up, revision, answer or
   acknowledgement for that agent's ongoing task, keep currentAgentKey.
3. If the user explicitly switches topic, says they do not want that agent, or asks
   something the agent cannot do, choose another agent only when clearly appropriate;
   otherwise choose the generic assistant (null).
4. Choose only from the provided catalog keys, or null for the generic assistant.
   Never invent a key. When uncertain, prefer null.
5. Output strict JSON only, no markdown: {"agentKey": "<key>"|null, "reason": "<short reason>"}
"""


def routing_system_prompt() -> str:
    return ROUTING_SYSTEM_PROMPT


def build_agent_option(agent: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
    """Compact, public-only view of one routing option for the routing model."""
    entry = agent.get("entry") if isinstance(agent.get("entry"), dict) else {}
    capabilities: list[dict[str, str]] = []
    for item in (meta.get("capabilities") or [])[:6]:
        if not isinstance(item, dict):
            continue
        capabilities.append({
            "title": str(item.get("title") or "")[:80],
            "description": str(item.get("description") or "")[:240],
            "prompt": str(item.get("prompt") or "")[:400],
        })
    examples = [str(item)[:400] for item in (meta.get("examples") or [])[:6]]
    keywords = [str(item)[:40] for item in (meta.get("keywords") or [])[:20]]
    return {
        "key": str(agent.get("key") or ""),
        "name": str(agent.get("name") or "")[:120],
        "description": str(agent.get("description") or entry.get("description") or "")[:500],
        "keywords": keywords,
        "capabilities": capabilities,
        "examples": examples,
    }


def build_routing_payload(
    *,
    text: str,
    options: list[dict[str, Any]],
    current_agent_key: str = "",
    recent_messages: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """The user-role payload sent to the routing model."""
    return {
        "userMessage": str(text or "")[:4000],
        "currentAgentKey": str(current_agent_key or "") or None,
        "recentMessages": list(recent_messages or [])[-6:],
        "candidates": [build_agent_option(item["agent"], item["meta"]) for item in options],
    }


def parse_agent_decision(raw: Any, allowed_keys: set[str]) -> tuple[bool, str]:
    """Parse the model's strict-JSON decision.

    Returns (ok, agent_key). ``ok=False`` means the answer was not a valid
    decision (caller falls back to the current binding / generic assistant).
    An empty agent_key means the generic assistant.
    """
    text = str(raw or "").strip()
    if not text:
        return False, ""
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return False, ""
    try:
        data = json.loads(text[start:end + 1])
    except (TypeError, ValueError):
        return False, ""
    if not isinstance(data, dict):
        return False, ""
    value = data.get("agentKey", data.get("agent_key", data.get("key")))
    if value is None:
        return True, ""
    key = str(value).strip()
    if not key or key.lower() in {"null", "none", "generic", "general", "default", "assistant"}:
        return True, ""
    if key not in allowed_keys:
        return False, ""
    return True, key


async def recent_routing_messages(tenant_id: str, conversation_id: str | None, limit: int = 6) -> list[dict[str, str]]:
    """Last few user/assistant messages of this conversation (bounded, text only)."""
    if not conversation_id:
        return []
    try:
        from bson import ObjectId
        from bson.errors import InvalidId
        try:
            session_value: Any = ObjectId(str(conversation_id))
        except (InvalidId, TypeError):
            session_value = str(conversation_id)
        rows = await get_db()["chat_messages"].find({
            "main_id": tenant_id,
            "session_id": session_value,
            "role": {"$in": ["user", "assistant"]},
        }).sort("seq", -1).limit(limit).to_list(length=limit)
        out: list[dict[str, str]] = []
        for row in reversed(rows or []):
            content = row.get("content")
            if not isinstance(content, str):
                continue
            content = content.strip()
            if not content:
                continue
            out.append({"role": str(row.get("role") or ""), "content": content[:600]})
        return out
    except Exception:  # noqa: BLE001 - routing context is best effort
        logger.warning("failed to load recent messages for agent routing", exc_info=True)
        return []


async def classify_agent_with_model(
    *,
    tenant_id: str,
    text: str,
    options: list[dict[str, Any]],
    current_agent_key: str = "",
    recent_messages: list[dict[str, str]] | None = None,
    model_instance_id: str | None = None,
) -> tuple[bool, str, str]:
    """Ask the configured chat model to choose an agent.

    Returns (ok, agent_key, reason). An empty key means the generic assistant.
    """
    from app.llm.configured_models import get_llm_client_by_model_id
    from app.llm.types import Message, Role

    payload = build_routing_payload(
        text=text,
        options=options,
        current_agent_key=current_agent_key,
        recent_messages=recent_messages,
    )
    client = await get_llm_client_by_model_id(
        model_instance_id,
        main_id=tenant_id,
        streaming=False,
        intent="routing",
        stage="business_agent_routing",
    )
    response = await asyncio.wait_for(
        client.ainvoke([
            Message(role=Role.SYSTEM, content=routing_system_prompt()),
            Message(role=Role.USER, content=json.dumps(payload, ensure_ascii=False)),
        ]),
        timeout=ROUTING_TIMEOUT_SECONDS,
    )
    allowed = {str(item["agent"].get("key") or "") for item in options}
    raw = getattr(response, "content", "")
    ok, key = parse_agent_decision(raw, allowed)
    reason = ""
    try:
        start = str(raw).find("{"); end = str(raw).rfind("}")
        if start >= 0 and end > start:
            reason = str(json.loads(str(raw)[start:end + 1]).get("reason") or "")[:240]
    except Exception:  # noqa: BLE001
        reason = ""
    return ok, key, reason
