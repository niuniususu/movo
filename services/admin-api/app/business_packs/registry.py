"""Tenant-scoped registry for reusable base agents.

Built-in base agents are seeded once per tenant as editable records. Editing or
deleting a built-in never mutates the code defaults; a missing record falls back
to the code contract only for direct compiler calls (unit tests), not for tenant
APIs. Compiled pack fingerprints include the resolved base-agent content.
"""
from __future__ import annotations

import copy
import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Any

from .base_agents import list_base_agents as builtin_base_agents
from .models import BaseAgentSpec

COLLECTION = "business_base_agents"
KIND_AGENT = "agent"
KIND_META = "meta"
SPEC_FIELDS = tuple(BaseAgentSpec.model_fields)
BUILTIN_REV = 2

# v1 built-in uiBlocks (before the shared baseline was introduced). A stored
# built-in is upgraded only when it still carries exactly the old v1 values, so
# operator edits are never overwritten.
_V1_UI_BLOCKS: dict[str, list[str]] = {
    "intake": ["task", "config-drawer", "clarify", "confirm"],
    "visual": ["task", "config-drawer", "image"],
    "planner": ["task", "config-drawer", "itinerary-plan", "outline-plan", "confirm", "risk-list", "checklist"],
    "research": ["task", "table", "citations", "link-card", "checklist", "risk-list"],
    "document": ["task", "table", "checklist", "artifact", "artifact-editor", "deliverables", "revision-request", "receipt", "export-menu"],
    "reviewer": ["task", "checklist", "risk-list", "table", "compare-table", "receipt"],
    "trade": ["task", "table", "checklist", "confirm", "choice", "risk-list"],
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def content_digest(spec: BaseAgentSpec) -> str:
    canonical = json.dumps(spec.model_dump(), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _spec_from_doc(doc: dict[str, Any]) -> BaseAgentSpec:
    raw = doc.get("spec") if isinstance(doc.get("spec"), dict) else {}
    return BaseAgentSpec(**{key: raw.get(key) for key in SPEC_FIELDS if key in raw})


def record_view(doc: dict[str, Any]) -> dict[str, Any]:
    spec = _spec_from_doc(doc)
    data = spec.model_dump()
    data.update({
        "source": str(doc.get("source") or "custom"),
        "builtin": str(doc.get("source") or "") == "builtin",
        "revision": int(doc.get("revision") or 1),
        "contentDigest": content_digest(spec),
        "createdAt": str(doc.get("created_at") or ""),
        "updatedAt": str(doc.get("updated_at") or ""),
        "updatedBy": str(doc.get("updated_by") or ""),
    })
    return data


def _record_doc(spec: BaseAgentSpec, *, main_id: str, source: str, revision: int = 1,
                created_at: str = "", username: str = "", doc_id: str = "") -> dict[str, Any]:
    now = _now()
    return {
        "_id": doc_id or uuid.uuid4().hex,
        "main_id": main_id,
        "kind": KIND_AGENT,
        "agent_id": spec.id,
        "spec": spec.model_dump(),
        "source": source,
        "revision": revision,
        "created_at": created_at or now,
        "updated_at": now,
        "updated_by": username,
    }


async def _find_doc(db: Any, main_id: str, agent_id: str) -> dict[str, Any] | None:
    return await db[COLLECTION].find_one({"main_id": main_id, "kind": KIND_AGENT, "agent_id": agent_id})


async def ensure_seeded(db: Any, main_id: str, username: str = "") -> None:
    meta = await db[COLLECTION].find_one({"main_id": main_id, "kind": KIND_META})
    if meta is not None:
        await _upgrade_builtins(db, main_id, meta)
        return
    for spec in builtin_base_agents():
        if await _find_doc(db, main_id, spec.id) is None:
            await db[COLLECTION].insert_one(_record_doc(spec, main_id=main_id, source="builtin", username=username))
    await db[COLLECTION].insert_one({
        "_id": f"{main_id}:__meta__", "main_id": main_id, "kind": KIND_META,
        "builtinRev": BUILTIN_REV,
        "created_at": _now(), "updated_at": _now(),
    })


async def _upgrade_builtins(db: Any, main_id: str, meta: dict[str, Any]) -> None:
    """Upgrade untouched v1 built-in contracts to the current defaults once."""
    if int(meta.get("builtinRev") or 1) >= BUILTIN_REV:
        return
    for spec in builtin_base_agents():
        doc = await _find_doc(db, main_id, spec.id)
        if not isinstance(doc, dict) or doc.get("source") != "builtin":
            continue
        raw_spec = dict(doc.get("spec") or {})
        if raw_spec.get("uiBlocks") != _V1_UI_BLOCKS.get(spec.id):
            continue
        await db[COLLECTION].update_one(
            {"_id": doc["_id"]},
            {"$set": {
                "spec": spec.model_dump(),
                "revision": int(doc.get("revision") or 1) + 1,
                "updated_at": _now(),
                "updated_by": "builtin-upgrade",
            }},
        )
    await db[COLLECTION].update_one(
        {"_id": meta["_id"]},
        {"$set": {"builtinRev": BUILTIN_REV, "updated_at": _now()}},
    )


async def list_records(db: Any, main_id: str) -> list[dict[str, Any]]:
    await ensure_seeded(db, main_id)
    rows = await db[COLLECTION].find({"main_id": main_id, "kind": KIND_AGENT}).to_list(length=500)
    views = [record_view(row) for row in rows if isinstance(row, dict)]
    builtin_order = {spec.id: index for index, spec in enumerate(builtin_base_agents())}
    views.sort(key=lambda item: (
        0 if item.get("source") == "builtin" else 1,
        builtin_order.get(str(item.get("id") or ""), 999),
        str(item.get("name") or ""),
        str(item.get("id") or ""),
    ))
    return views


async def get_record(db: Any, main_id: str, agent_id: str) -> dict[str, Any] | None:
    await ensure_seeded(db, main_id)
    doc = await _find_doc(db, main_id, agent_id)
    return record_view(doc) if doc else None


async def get_registry(db: Any, main_id: str) -> list[BaseAgentSpec]:
    rows = await db[COLLECTION].find({"main_id": main_id, "kind": KIND_AGENT}).to_list(length=500)
    if not rows:
        await ensure_seeded(db, main_id)
        rows = await db[COLLECTION].find({"main_id": main_id, "kind": KIND_AGENT}).to_list(length=500)
    return [_spec_from_doc(row) for row in rows if isinstance(row, dict)]


async def create_record(db: Any, main_id: str, payload: dict[str, Any], username: str = "") -> dict[str, Any]:
    await ensure_seeded(db, main_id, username)
    spec = BaseAgentSpec(**{**{key: payload.get(key) for key in SPEC_FIELDS if key in payload}, "id": payload.get("id")})
    if await _find_doc(db, main_id, spec.id) is not None:
        raise ValueError(f"base agent id already exists: {spec.id}")
    doc = _record_doc(spec, main_id=main_id, source="custom", username=username)
    await db[COLLECTION].insert_one(doc)
    return record_view(doc)


async def update_record(db: Any, main_id: str, agent_id: str, payload: dict[str, Any], username: str = "") -> dict[str, Any] | None:
    await ensure_seeded(db, main_id, username)
    doc = await _find_doc(db, main_id, agent_id)
    if doc is None:
        return None
    raw_spec = dict(doc.get("spec") or {})
    for key in SPEC_FIELDS:
        if key in payload and key != "id":
            raw_spec[key] = payload[key]
    raw_spec["id"] = agent_id
    spec = BaseAgentSpec(**raw_spec)
    updated = {**doc, "spec": spec.model_dump(), "revision": int(doc.get("revision") or 1) + 1,
               "updated_at": _now(), "updated_by": username}
    await db[COLLECTION].update_one({"_id": doc["_id"]}, {"$set": updated})
    return record_view(await _find_doc(db, main_id, agent_id))


async def delete_record(db: Any, main_id: str, agent_id: str) -> dict[str, Any] | None:
    await ensure_seeded(db, main_id)
    doc = await _find_doc(db, main_id, agent_id)
    if doc is None:
        return None
    await db[COLLECTION].delete_one({"_id": doc["_id"]})
    return record_view(doc)


async def duplicate_record(db: Any, main_id: str, source_id: str, new_id: str, name: str = "", username: str = "") -> dict[str, Any] | None:
    await ensure_seeded(db, main_id, username)
    source_doc = await _find_doc(db, main_id, source_id)
    if source_doc is None:
        return None
    source = _spec_from_doc(source_doc)
    copied = source.model_dump()
    copied["id"] = new_id
    if name.strip():
        copied["name"] = name.strip()
    spec = BaseAgentSpec(**copied)
    if await _find_doc(db, main_id, spec.id) is not None:
        raise ValueError(f"base agent id already exists: {spec.id}")
    doc = _record_doc(spec, main_id=main_id, source="custom", username=username)
    await db[COLLECTION].insert_one(doc)
    return record_view(doc)


def pack_references(pack: Any) -> set[str]:
    """Return base-agent ids referenced by a built-in pack."""
    ids: set[str] = set()
    for stage in getattr(pack, "stages", []) or []:
        base = getattr(stage, "baseAgent", None) or (stage.get("baseAgent") if isinstance(stage, dict) else None)
        if base:
            ids.add(str(base))
    return ids


__all__ = [
    "COLLECTION", "content_digest", "record_view", "ensure_seeded", "list_records", "get_record",
    "get_registry", "create_record", "update_record", "delete_record", "duplicate_record", "pack_references",
]
