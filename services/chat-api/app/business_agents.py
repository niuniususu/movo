"""Read-side access to published business sub-agent profiles (chat runtime)."""
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

from app.core.db import get_db

AGENTS = "business_agents"
VERSIONS = "business_agent_versions"


async def load_published_agent(tenant_id: str, key: str) -> dict[str, Any] | None:
    """Return the pinned published snapshot of a business agent, or None.

    The snapshot is the immutable unit a conversation runs against: editing the
    draft afterwards never changes what an already-started conversation uses
    until the next turn re-resolves the current published version.
    """
    key = str(key or "").strip()
    if not key:
        return None
    db = get_db()
    doc = await db[AGENTS].find_one({"main_id": tenant_id, "key": key})
    if doc is None or doc.get("status") != "active":
        return None
    version = int(doc.get("published_version") or 0)
    if version < 1:
        return None
    row = await db[VERSIONS].find_one(
        {"main_id": tenant_id, "agent_id": doc["_id"], "version": version}
    )
    if row is None:
        return None
    snapshot = dict(row.get("snapshot") or {})
    snapshot["key"] = str(doc.get("key") or key)
    snapshot["agent_id"] = str(doc["_id"])
    snapshot["published_version"] = version
    return snapshot


async def bind_conversation_agent(tenant_id: str, conversation_id: str, agent: dict[str, Any], *, chain: list[str] | None = None) -> None:
    """Record which business agent owns a conversation (used by chaining + UI)."""
    from datetime import datetime, timezone

    db = get_db()
    now = datetime.now(timezone.utc)
    await db["business_agent_sessions"].update_one(
        {"main_id": tenant_id, "conversation_id": conversation_id},
        {"$set": {
            "main_id": tenant_id,
            "conversation_id": conversation_id,
            "agent_key": str(agent.get("key") or ""),
            "agent_id": str(agent.get("agent_id") or ""),
            "agent_version": int(agent.get("published_version") or 0),
            "chain": list(chain or [str(agent.get("key") or "")]),
            "updated_at": now,
        }, "$setOnInsert": {"created_at": now}},
        upsert=True,
    )


async def conversation_agent(tenant_id: str, conversation_id: str) -> dict[str, Any] | None:
    return await get_db()["business_agent_sessions"].find_one(
        {"main_id": tenant_id, "conversation_id": conversation_id}
    )


# ---------------------------------------------------------------------------
# Default chat (no agent selected) → business agent handoff
# ---------------------------------------------------------------------------

#: User messages produced by MOVO standard-block submissions (drawer confirm,
#: choice submit, artifact comment …). They continue the flow that owns the
#: submitted block.
CONTINUATION_MARKERS: tuple[str, ...] = ("[块提交]", "[交互页提交]", "[路书批注]", "[组件操作]", "[A2UI action]")


def routing_metadata(agent: dict[str, Any]) -> dict[str, Any]:
    """Public routing/presentation contract stored on a published agent entry."""
    entry = agent.get("entry") if isinstance(agent.get("entry"), dict) else {}
    routing = entry.get("routing") if isinstance(entry.get("routing"), dict) else {}
    keywords: list[str] = []
    for raw in routing.get("keywords") or []:
        text = str(raw or "").strip()
        if text and text not in keywords:
            keywords.append(text)
    capabilities = [
        dict(item) for item in (entry.get("capabilities") or [])
        if isinstance(item, dict) and str(item.get("prompt") or "").strip()
    ]
    examples = [str(item).strip() for item in (entry.get("examples") or []) if str(item or "").strip()]
    return {
        "enabled": bool(routing.get("enabled")),
        "keywords": keywords,
        "capabilities": capabilities,
        "examples": examples,
    }


async def routing_candidates(tenant_id: str) -> list[dict[str, Any]]:
    """All active published agents that opted into default-chat auto routing."""
    db = get_db()
    rows = await db[AGENTS].find({
        "main_id": tenant_id,
        "status": "active",
        "published_version": {"$gte": 1},
    }).sort("updated_at", -1).to_list(length=200)
    candidates: list[dict[str, Any]] = []
    for row in rows:
        agent = await load_published_agent(tenant_id, str(row.get("key") or ""))
        if not agent:
            continue
        meta = routing_metadata(agent)
        if not meta["enabled"]:
            continue
        candidates.append({"agent": agent, "meta": meta})
    return candidates


def _block_id_from_text(text: str) -> str:
    # Single parser (app.movo_ui.card_actions): prose may itself mention
    # "[块提交]", so every marker is scanned for the first JSON with a blockId.
    from app.movo_ui.card_actions import block_id_from_text

    return block_id_from_text(text)


async def _continuation_agent(tenant_id: str, conversation_id: str | None, text: str) -> dict[str, Any] | None:
    """Route a standard-block submission back to the agent that owns the block."""
    if not conversation_id:
        return None
    # One parser for new [块提交] messages AND the legacy [A2UI action] /
    # [组件操作] formats (one-version read compatibility).
    from app.movo_ui.card_actions import resolve_block_id

    block_id = await resolve_block_id(tenant_id, conversation_id, text)
    if not block_id:
        return None
    try:
        block = await get_db()["movo_ui_blocks"].find_one({
            "_id": block_id,
            "main_id": tenant_id,
            "conversationId": conversation_id,
        })
    except Exception:  # noqa: BLE001 - routing must never break the turn
        return None
    key = str((block or {}).get("agent_key") or "").strip() if isinstance(block, dict) else ""
    if not key:
        # Blocks created before the current turn carried the active agent have
        # an empty agent_key. Recognise the stable block-id families of the
        # built-in flows so submissions still reach their owner after a switch.
        legacy_key = ""
        if block_id.startswith(("roadbook_", "itinerary_plan_")):
            legacy_key = "travel-roadbook"
        elif block_id.startswith("image_design_"):
            legacy_key = "image-designer"
        key = legacy_key
    if not key:
        return None
    return await load_published_agent(tenant_id, key)


def is_pack_continuation(text: str) -> bool:
    value = str(text or "")
    return any(marker in value for marker in CONTINUATION_MARKERS)


async def auto_route_agent(
    tenant_id: str,
    conversation_id: str | None,
    text: str,
    *,
    model_instance_id: str | None = None,
) -> dict[str, Any] | None:
    """Choose a business sub-agent for a default-chat turn, or None for generic chat.

    There is no keyword / bigram matching here. The decision is made by the
    configured chat model from the user's message, the recent conversation and
    the public catalog of routing-enabled agents:

    1. A standard-block submission (``[块提交]`` and its legacy forms) is not an
       intent decision: it always returns to the agent that produced the block.
    2. Everything else is classified by the model; an invalid/unavailable model
       answer never guesses an agent — it keeps the current binding (if any) or
       stays on the generic assistant.
    3. The conversation's current binding is passed to the model as context so
       follow-ups/revisions stay with the agent that owns the ongoing task.
    """
    if conversation_id and is_pack_continuation(text):
        owner = await _continuation_agent(tenant_id, conversation_id, text)
        if owner is not None:
            return owner

    binding = await conversation_agent(tenant_id, conversation_id) if conversation_id else None
    bound_key = str((binding or {}).get("agent_key") or "").strip()
    bound_agent = await load_published_agent(tenant_id, bound_key) if bound_key else None

    candidates = await routing_candidates(tenant_id)
    options = list(candidates)
    if bound_agent is not None:
        keys = {str(item["agent"].get("key") or "") for item in options}
        if bound_key not in keys:
            options.append({"agent": bound_agent, "meta": routing_metadata(bound_agent)})
    if not options:
        return bound_agent

    from app.business_agent_routing import classify_agent_with_model, recent_routing_messages

    recent = await recent_routing_messages(tenant_id, conversation_id)
    try:
        ok, key, reason = await classify_agent_with_model(
            tenant_id=tenant_id,
            text=text,
            options=options,
            current_agent_key=bound_key,
            recent_messages=recent,
            model_instance_id=model_instance_id,
        )
    except Exception:  # noqa: BLE001 - routing must never break the turn
        logger.warning("business agent routing model call failed; keeping current binding", exc_info=True)
        return bound_agent

    if not ok:
        logger.warning("business agent routing model returned an invalid decision; keeping current binding")
        return bound_agent

    logger.info(
        "business agent routing decision",
        extra={"event": "movo.routing.decision", "agentKey": key, "currentAgentKey": bound_key, "reason": reason},
    )
    if not key:
        return None
    for item in options:
        if str(item["agent"].get("key") or "") == key:
            return item["agent"]
    return bound_agent
