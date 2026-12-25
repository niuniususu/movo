"""Read-side access to published business sub-agent profiles (chat runtime)."""
from __future__ import annotations

from typing import Any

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
