"""Declarative dependency precheck for business pack manifests (``requires[]``).

A pack manifest only names the plugins, models, knowledge bases, skills, tools,
UI components and published sub-agents it needs. This module resolves those
names against the tenant's own admin database and reports, per requirement,
whether it is satisfied. It never raises for an unknown or unavailable
collection: such requirements come back as ``unverifiable`` instead.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable

from .models import BusinessPackSpec, Requirement

PLUGIN_COLLECTION = "dsh_plugin_installations"
MODEL_COLLECTION = "admin_model_instances"
KNOWLEDGE_COLLECTION = "knowledge_directories"
SKILL_COLLECTION = "skills"
UI_COMPONENT_COLLECTION = "ui_components"
EXTERNAL_TOOL_COLLECTION = "external_tools"
AGENT_COLLECTION = "business_agents"

# Mirrors app.services.tool_catalog.PLUGIN_USABLE_AVAILABILITY: an installed
# plugin only counts as available when it is enabled and runtime-ready.
PLUGIN_USABLE_AVAILABILITY = frozenset({"session_exposed", "runtime_active", "verified"})
MAX_ROWS = 5000


@dataclass
class DependencyIndex:
    """Tenant dependency snapshot consumed by :func:`evaluate_requirements`."""

    # kind -> identifiers that currently satisfy a requirement
    available: dict[str, set[str]] = field(default_factory=dict)
    # kind -> identifiers that exist but are not usable right now
    unusable: dict[str, str] = field(default_factory=dict)
    # kind -> reason the underlying collection could not be read
    unverifiable: dict[str, str] = field(default_factory=dict)


def _text(value: Any) -> str:
    return str(value or "").strip()


def _add(index: DependencyIndex, kind: str, *values: Any) -> None:
    bucket = index.available.setdefault(kind, set())
    for value in values:
        text = _text(value)
        if text:
            bucket.add(text)


def _mark_unusable(index: DependencyIndex, kind: str, detail: str, *values: Any) -> None:
    for value in values:
        text = _text(value)
        if text:
            index.unusable[f"{kind}:{text}"] = detail


async def _rows(db: Any, collection: str, main_id: str) -> list[dict[str, Any]]:
    cursor = db[collection].find({"main_id": main_id})
    rows = await cursor.to_list(length=MAX_ROWS)
    return [row for row in rows if isinstance(row, dict)]


async def _index_plugins(db: Any, main_id: str, index: DependencyIndex) -> None:
    for row in await _rows(db, PLUGIN_COLLECTION, main_id):
        name = _text(row.get("name"))
        if not name:
            continue
        # Personal installs are per-user and not part of the tenant capability set.
        if _text(row.get("owner_user_id")):
            continue
        availability = _text((row.get("availability") or {}).get("status") if isinstance(row.get("availability"), dict) else "")
        usable = bool(row.get("enabled")) and availability in PLUGIN_USABLE_AVAILABILITY
        if usable:
            _add(index, "plugin", name)
        else:
            _mark_unusable(index, "plugin", f"plugin '{name}' is installed but disabled or not runtime-ready", name)


async def _index_models(db: Any, main_id: str, index: DependencyIndex) -> None:
    for row in await _rows(db, MODEL_COLLECTION, main_id):
        identifiers = (row.get("_id"), row.get("model_name"), row.get("display_name"))
        if _text(row.get("status") or "active") == "active":
            _add(index, "model", *identifiers)
        else:
            _mark_unusable(index, "model", "model instance exists but is not active", *identifiers)


async def _index_knowledge(db: Any, main_id: str, index: DependencyIndex) -> None:
    for row in await _rows(db, KNOWLEDGE_COLLECTION, main_id):
        if row.get("deleted_at") is not None:
            continue
        _add(index, "knowledge", row.get("_id"), row.get("name"))


async def _index_skills(db: Any, main_id: str, index: DependencyIndex) -> None:
    for row in await _rows(db, SKILL_COLLECTION, main_id):
        identifiers = (row.get("_id"), row.get("name"), row.get("package_slug"))
        if row.get("enabled") is not None and not row.get("enabled"):
            _mark_unusable(index, "skill", "skill exists but is disabled", *identifiers)
        else:
            _add(index, "skill", *identifiers)


async def _index_ui_components(db: Any, main_id: str, index: DependencyIndex) -> None:
    for row in await _rows(db, UI_COMPONENT_COLLECTION, main_id):
        _add(index, "ui-component", row.get("key"), row.get("_id"))


async def _index_agents(db: Any, main_id: str, index: DependencyIndex) -> None:
    for row in await _rows(db, AGENT_COLLECTION, main_id):
        key = _text(row.get("key"))
        if not key:
            continue
        try:
            published = int(row.get("published_version") or 0)
        except (TypeError, ValueError):
            published = 0
        if published >= 1:
            _add(index, "subagent", key)
        else:
            _mark_unusable(index, "subagent", "business agent exists but has no published version", key)


def _builtin_tool_names() -> set[str]:
    """Names of the platform tools compiled by chat-api (static metadata)."""
    from app.services.tool_catalog import BASE_TOOL_META

    return {_text(item.get("key")) for item in BASE_TOOL_META if _text(item.get("key"))}


async def _index_tools(db: Any, main_id: str, index: DependencyIndex) -> None:
    from app.services.tool_catalog import compiled_http_tool_name, compiled_mcp_tool_names

    _add(index, "tool", *_builtin_tool_names())
    for row in await _rows(db, EXTERNAL_TOOL_COLLECTION, main_id):
        tool_id = _text(row.get("_id"))
        name = _text(row.get("name"))
        identifiers: list[Any] = [tool_id, name, row.get("display_name")]
        try:
            if _text(row.get("type") or "http").lower() == "mcp":
                identifiers.extend(compiled_mcp_tool_names(tool_id, row.get("discovered_tools")))
            elif tool_id:
                identifiers.append(compiled_http_tool_name(tool_id, name))
        except Exception:  # noqa: BLE001 - naming helpers must never break the precheck
            pass
        if _text(row.get("status") or "disabled").lower() == "active":
            _add(index, "tool", *identifiers)
        else:
            _mark_unusable(index, "tool", "external tool exists but is not active", *identifiers)


INDEXERS = {
    "plugin": _index_plugins,
    "model": _index_models,
    "knowledge": _index_knowledge,
    "skill": _index_skills,
    "tool": _index_tools,
    "ui-component": _index_ui_components,
    "subagent": _index_agents,
}


async def build_dependency_index(db: Any, main_id: str) -> DependencyIndex:
    """Read the tenant dependency snapshot; unreadable sources become unverifiable."""
    index = DependencyIndex()
    for kind, loader in INDEXERS.items():
        try:
            await loader(db, str(main_id or "default"), index)
        except Exception as exc:  # noqa: BLE001 - a broken source must not break the precheck
            index.available.pop(kind, None)
            index.unverifiable[kind] = f"collection for {kind} is unavailable ({type(exc).__name__})"
    return index


def _as_requirement(item: Requirement | dict[str, Any]) -> Requirement:
    return item if isinstance(item, Requirement) else Requirement.model_validate(item)


def evaluate_requirements(
    requirements: Iterable[Requirement | dict[str, Any]],
    index: DependencyIndex,
) -> dict[str, Any]:
    """Resolve each declared requirement against a prebuilt dependency index."""
    items: list[dict[str, Any]] = []
    missing: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    unverifiable: list[dict[str, str]] = []
    for raw in requirements:
        requirement = _as_requirement(raw)
        kind = requirement.kind
        key = requirement.key
        reason = index.unverifiable.get(kind)
        if reason:
            status, detail = "unverifiable", reason
        elif key in index.available.get(kind, set()):
            status, detail = "ok", f"{kind} '{key}' is available"
        else:
            unusable = index.unusable.get(f"{kind}:{key}")
            status = "missing"
            detail = unusable or f"{kind} '{key}' was not found"
        entry = {
            "kind": kind,
            "key": key,
            "label": requirement.label,
            "required": requirement.required,
            "status": status,
            "detail": detail,
        }
        items.append(entry)
        brief = {"kind": kind, "key": key, "label": requirement.label}
        if status == "missing":
            if requirement.required:
                missing.append(brief)
            else:
                warnings.append(brief)
        elif status == "unverifiable" and requirement.required:
            unverifiable.append(brief)
    ok = not missing and not unverifiable
    return {
        "items": items,
        "summary": {
            "ok": ok,
            "missing": missing,
            "warnings": warnings,
            "unverifiable": unverifiable,
            "checkedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        },
    }


async def check_requirements(
    db: Any, main_id: str, requirements: Iterable[Requirement | dict[str, Any]]
) -> dict[str, Any]:
    """Build the tenant index and evaluate the given requirements."""
    declared = [_as_requirement(item) for item in requirements]
    index = await build_dependency_index(db, main_id)
    return evaluate_requirements(declared, index)


async def check_pack_requirements(db: Any, main_id: str, pack: BusinessPackSpec) -> dict[str, Any]:
    """Evaluate the ``requires[]`` declared by a validated pack manifest."""
    return await check_requirements(db, main_id, pack.requires)
