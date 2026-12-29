"""Admin APIs for reusable base agents, business packs and the pack workbench.

Built-in packs remain read-only authoring artifacts. The workbench can compile a
draft manifest, diff it against the existing Agent draft, apply it as a draft or
published version, and inspect sanitized business-pack runtime state.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.api.deps import get_current_admin_user
from app.api.routes import business_agents
from app.business_packs import (
    PackCompileError,
    PackDefinitionError,
    compile_pack,
    get_pack,
    list_base_agents,
    list_packs,
    pack_summary,
)
from app.business_packs.models import STANDARD_BLOCKS, BusinessPackSpec, CompileRequest, PackCloneRequest
from app.business_packs.requires import check_pack_requirements, check_requirements
from app.business_packs.ui_capabilities import ui_capabilities
from app.business_packs.models import BaseAgentSpec
from app.business_packs import registry as base_agent_registry
from app.business_packs import templates as pack_templates
from app.core.db import get_db

router = APIRouter()
PACK_RUNS = "movo_business_pack_runs"
UI_COMPONENTS = "ui_components"
DIFF_AGENT_FIELDS = ("name", "description", "instructions", "toolAllowlist", "pages", "flows", "uiBindings", "subAgents")


class ApplyDraftRequest(CompileRequest):
    publish: bool = Field(default=False, description="Publish after creating or updating the draft.")
    confirmOverwrite: bool = Field(default=False, description="Confirm overwriting an active or non-pack-managed Agent.")


class BaseAgentDuplicateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    newId: str = Field(pattern=r"^[a-z][a-z0-9-]{1,47}$")
    name: str = Field(default="", max_length=80)


def _main_id(current_user: dict) -> str:
    return str(current_user.get("main_id") or "default")


async def _registry(current_user: dict) -> list[BaseAgentSpec]:
    return await base_agent_registry.get_registry(get_db(), _main_id(current_user))


async def _ui_component_map(current_user: dict) -> dict[str, dict[str, Any]]:
    """Tenant UI component library keyed by component key (page id)."""
    rows = await get_db()[UI_COMPONENTS].find({"main_id": _main_id(current_user)}).to_list(length=500)
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = str(row.get("key") or "")
        if not key:
            continue
        out[key] = {
            "key": key,
            "name": str(row.get("name") or row.get("title") or key),
            "title": str(row.get("title") or row.get("name") or key),
            "description": str(row.get("description") or ""),
            "kind": str(row.get("kind") or "form"),
            "display": str(row.get("display") or "inline"),
            "schema": row.get("schema") if isinstance(row.get("schema"), dict) else {},
            "actions": list(row.get("actions") or []),
            "html": str(row.get("html") or ""),
            "ttlSeconds": row.get("ttlSeconds") if isinstance(row.get("ttlSeconds"), int) else None,
            "version": int(row.get("version") or 1),
        }
    return out


async def _sub_agent_map(current_user: dict) -> dict[str, dict[str, Any]]:
    rows = await business_agents.list_agents(current_user)
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        key = str(row.get("key") or "")
        if key:
            out[key] = {"key": key, "name": row.get("name") or key, "description": row.get("description") or ""}
    return out


async def _compiled(pack: Any, current_user: dict, base_agents: list[BaseAgentSpec] | None = None) -> dict[str, Any]:
    registry = base_agents if base_agents is not None else await _registry(current_user)
    try:
        return compile_pack(
            pack,
            base_agents=registry,
            ui_components=await _ui_component_map(current_user),
            sub_agents=await _sub_agent_map(current_user),
        )
    except PackCompileError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "business_pack_invalid", "errors": exc.errors},
        ) from exc


def _existing_agent(rows: list[dict[str, Any]], key: str) -> dict[str, Any] | None:
    return next((item for item in rows if item.get("key") == key), None)


def _dedupe(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


def _pack_meta(agent: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(agent, dict):
        return {}
    entry = agent.get("entry") if isinstance(agent.get("entry"), dict) else {}
    meta = entry.get("businessPack") if isinstance(entry.get("businessPack"), dict) else {}
    return meta


def _is_busy(agent: dict[str, Any]) -> bool:
    return str(agent.get("status") or "draft") == "active" or int(agent.get("publishedVersion") or 0) > 0


def _conflict_info(existing: dict[str, Any], compiled: dict[str, Any]) -> dict[str, Any] | None:
    """Return conflict details when apply would overwrite a live or foreign Agent."""
    previous = _pack_meta(existing)
    same_pack = str(previous.get("packId") or "") == str(compiled["packId"])
    if same_pack and not _is_busy(existing):
        return None
    reasons: list[str] = []
    if not same_pack and previous.get("packId"):
        reasons.append(f"目标 Agent 由另一个业务包 {previous.get('packId')} 管理")
    elif not same_pack:
        reasons.append("目标 Agent 不是由业务包生成的，手工配置的指令与工具会被业务包覆盖")
    if _is_busy(existing):
        reasons.append(f"目标 Agent 当前在线（状态 {existing.get('status') or 'draft'}，已发布 v{int(existing.get('publishedVersion') or 0)}）")
    return {
        "code": "agent_key_conflict",
        "message": "；".join(reasons) + "。确认覆盖后才能应用。",
        "reasons": reasons,
        "agentId": existing.get("id"),
        "agentKey": existing.get("key") or compiled["agent"]["key"],
        "agentName": existing.get("name") or compiled["agent"]["name"],
        "agentStatus": existing.get("status") or "draft",
        "publishedVersion": int(existing.get("publishedVersion") or 0),
        "existingPackId": str(previous.get("packId") or ""),
        "packId": compiled["packId"],
    }


def _merge_with_existing(compiled: dict[str, Any], existing: dict[str, Any] | None) -> dict[str, Any]:
    """Fields to write, without destroying operator bindings.

    * prompts / name / compiled tools are owned by the pack
    * tools added manually beyond the previous pack compile are preserved
    * pages not managed by the pack are preserved; pack-managed pages refresh
    * flows / uiBindings / other sub-agent bindings are preserved
    """
    agent_cfg = compiled["agent"]
    new_meta = dict(agent_cfg["entry"]["businessPack"])
    compiled_entry = {
        key: value for key, value in (agent_cfg.get("entry") or {}).items()
        if key != "businessPack"
    }
    fields: dict[str, Any] = {
        "name": agent_cfg["name"],
        "description": agent_cfg["description"],
        "instructions": agent_cfg["instructions"],
        "toolAllowlist": list(agent_cfg["toolAllowlist"]),
        "pages": list(agent_cfg.get("pages") or []),
        "flows": [],
        "uiBindings": [],
        "subAgents": list(agent_cfg.get("subAgents") or []),
    }
    preserved = {"manualTools": [], "pages": 0, "flows": 0, "uiBindings": 0, "subAgents": 0}
    if existing is None:
        fields["entry"] = {**compiled_entry, "businessPack": new_meta}
        return {"fields": fields, "preserved": preserved}
    # The theme picked by an operator is theirs: re-applying a pack must not
    # overwrite it (only a brand-new agent receives uiKit.theme as its default).
    fields.pop("themeId", None)
    previous = _pack_meta(existing)
    old_allow = [str(item) for item in (existing.get("toolAllowlist") or []) if str(item).strip()]
    previous_compiled = previous.get("compiledToolAllowlist")
    if not isinstance(previous_compiled, list):
        previous_compiled = [str(item) for item in (previous.get("toolAllowlist") or [])] if previous else None
    if previous_compiled is not None:
        manual_tools = [tool for tool in old_allow if tool not in set(str(x) for x in previous_compiled)]
    else:
        # Taking over a hand-built agent: keep every tool the pack does not own.
        manual_tools = [tool for tool in old_allow if tool not in set(fields["toolAllowlist"])]
    fields["toolAllowlist"] = _dedupe(fields["toolAllowlist"] + manual_tools)
    preserved["manualTools"] = manual_tools

    compiled_pages = list(fields["pages"])
    compiled_ids = {str(page.get("id") or "") for page in compiled_pages}
    managed_prev = {str(item) for item in (previous.get("uiComponents") or [])} if previous else set()
    kept_pages = [
        page for page in (existing.get("pages") or [])
        if isinstance(page, dict) and str(page.get("id") or "") not in compiled_ids
        and str(page.get("id") or "") not in managed_prev
    ]
    fields["pages"] = compiled_pages + kept_pages
    preserved["pages"] = len(kept_pages)

    fields["flows"] = list(existing.get("flows") or [])
    fields["uiBindings"] = list(existing.get("uiBindings") or [])
    preserved["flows"] = len(fields["flows"])
    preserved["uiBindings"] = len(fields["uiBindings"])

    existing_subs = [item for item in (existing.get("subAgents") or []) if isinstance(item, dict) and item.get("key")]
    merged_subs: dict[str, dict[str, Any]] = {str(item.get("key")): dict(item) for item in existing_subs}
    for item in fields["subAgents"]:
        merged_subs[str(item.get("key"))] = dict(item)
    fields["subAgents"] = list(merged_subs.values())
    packed_sub_keys = {str(i.get("key")) for i in (agent_cfg.get("subAgents") or [])}
    preserved["subAgents"] = len([key for key in merged_subs if key not in packed_sub_keys])

    # Operator-owned entry keys win; pack-provided presentation/routing keys
    # seed values the agent does not have yet, so an apply also enables the
    # default capability entries + intent routing for pack-built agents.
    entry = {**compiled_entry, **(dict(existing.get("entry") or {}) if isinstance(existing.get("entry"), dict) else {})}
    entry["businessPack"] = new_meta
    fields["entry"] = entry
    return {"fields": fields, "preserved": preserved}


async def _apply_compiled(compiled: dict[str, Any], current_user: dict, *, publish: bool, confirm_overwrite: bool = False) -> dict[str, Any]:
    agent_cfg = compiled["agent"]
    existing = _existing_agent(await business_agents.list_agents(current_user), agent_cfg["key"])
    conflict = _conflict_info(existing, compiled) if existing else None
    if conflict and not confirm_overwrite:
        raise HTTPException(status_code=409, detail=conflict)
    merged = _merge_with_existing(compiled, existing)
    fields = dict(merged["fields"])
    if existing:
        entry = fields.pop("entry")
        saved = await business_agents.update_agent(
            existing["id"], business_agents.BusinessAgentPatch(**fields, entry=entry), current_user,
        )
        created = False
    else:
        payload = {**agent_cfg, **fields}
        saved = await business_agents.create_agent(business_agents.BusinessAgentPayload(**payload), current_user)
        created = True
    published_version = int(saved.get("publishedVersion") or 0)
    if publish:
        pub = await business_agents.publish_agent(saved["id"], current_user)
        published_version = int(pub.get("publishedVersion") or 0)
        saved = await business_agents.get_agent(saved["id"], current_user)
    return {
        "applied": True,
        "created": created,
        "published": bool(publish),
        "publishedVersion": published_version,
        "packId": compiled["packId"],
        "packVersion": compiled["packVersion"],
        "fingerprint": compiled["fingerprint"],
        "warnings": compiled["warnings"],
        "overwritten": bool(existing is not None and conflict),
        "preserved": merged["preserved"],
        "agent": saved,
    }


@router.get("/base-agents")
async def list_base_agent_contracts(
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    rows = await base_agent_registry.list_records(get_db(), _main_id(current_user))
    agents = await business_agents.list_agents(current_user)
    for row in rows:
        row["usage"] = _base_agent_usage(str(row.get("id") or ""), list_packs(), agents)
    return {
        "baseAgents": rows,
        "builtinCount": sum(1 for item in rows if item.get("source") == "builtin"),
        "customCount": sum(1 for item in rows if item.get("source") != "builtin"),
    }


@router.post("/base-agents", status_code=201)
async def create_base_agent(
    payload: BaseAgentSpec,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    db = get_db()
    main_id = _main_id(current_user)
    try:
        saved = await base_agent_registry.create_record(
            db, main_id, payload.model_dump(), str(current_user.get("username") or ""),
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return saved


@router.put("/base-agents/{agent_id}")
async def update_base_agent(
    agent_id: str,
    payload: dict[str, Any],
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    if str(payload.get("id") or "") != agent_id:
        raise HTTPException(status_code=400, detail="base agent id cannot be changed")
    db = get_db()
    main_id = _main_id(current_user)
    try:
        saved = await base_agent_registry.update_record(
            db, main_id, agent_id, payload, str(current_user.get("username") or ""),
        )
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors()) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if saved is None:
        raise HTTPException(status_code=404, detail="base agent not found")
    usage = _base_agent_usage(agent_id, list_packs(), await business_agents.list_agents(current_user))
    saved["affectedPacks"] = usage["packs"]
    saved["affectedAgentKeys"] = usage["agents"]
    saved["needsRecompile"] = bool(usage["packs"] or usage["agents"])
    return saved


@router.post("/base-agents/{agent_id}/duplicate", status_code=201)
async def duplicate_base_agent(
    agent_id: str,
    payload: BaseAgentDuplicateRequest,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    db = get_db()
    main_id = _main_id(current_user)
    try:
        saved = await base_agent_registry.duplicate_record(
            db, main_id, agent_id, payload.newId, payload.name, str(current_user.get("username") or ""),
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if saved is None:
        raise HTTPException(status_code=404, detail="base agent not found")
    return saved


def _base_agent_usage(agent_id: str, packs: list[Any], agents: list[dict[str, Any]]) -> dict[str, list[str]]:
    pack_refs = [pack.id for pack in packs if agent_id in base_agent_registry.pack_references(pack)]
    agent_refs: list[str] = []
    for agent in agents:
        entry = agent.get("entry") if isinstance(agent.get("entry"), dict) else {}
        meta = entry.get("businessPack") if isinstance(entry.get("businessPack"), dict) else {}
        stages = meta.get("stages") if isinstance(meta.get("stages"), list) else []
        if any(isinstance(stage, dict) and str(stage.get("baseAgent") or "") == agent_id for stage in stages):
            agent_refs.append(str(agent.get("key") or agent.get("id") or ""))
    return {"packs": pack_refs, "agents": agent_refs}


@router.delete("/base-agents/{agent_id}")
async def delete_base_agent(
    agent_id: str,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    db = get_db()
    main_id = _main_id(current_user)
    usage = _base_agent_usage(agent_id, list_packs(), await business_agents.list_agents(current_user))
    if usage["packs"] or usage["agents"]:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "base_agent_in_use",
                "message": "该基础 Agent 仍被业务包或业务 Agent 引用，不能删除。请先修改或删除引用它的业务包 / 业务 Agent。",
                "packs": usage["packs"],
                "agents": usage["agents"],
            },
        )
    removed = await base_agent_registry.delete_record(db, main_id, agent_id)
    if removed is None:
        raise HTTPException(status_code=404, detail="base agent not found")
    return {"deleted": True, "id": agent_id, "affectedPacks": usage["packs"], "affectedAgentKeys": usage["agents"]}


@router.get("/catalog")
async def business_pack_catalog(
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    try:
        packs = [pack_summary(item) for item in list_packs()]
    except PackDefinitionError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {
        "baseAgents": await base_agent_registry.list_records(get_db(), _main_id(current_user)),
        "packs": packs,
        "standardBlocks": list(STANDARD_BLOCKS),
        # Unified capability catalog: standard blocks + A2UI (rendered/unsupported)
        # + renderer protocols, shared by admin pickers and prompt authoring.
        "uiCapabilities": ui_capabilities(),
    }


@router.get("/packs")
async def business_packs_list(
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    try:
        return {"packs": [pack_summary(item) for item in list_packs()]}
    except PackDefinitionError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/packs/{pack_id}")
async def business_pack_detail(
    pack_id: str,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    try:
        pack = get_pack(pack_id)
    except PackDefinitionError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    if pack is None:
        raise HTTPException(status_code=404, detail="business pack not found")
    return pack.model_dump()


@router.get("/packs/{pack_id}/requires-check")
async def business_pack_requires_check(
    pack_id: str,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    """Resolve the requires[] declared by a saved pack against this tenant."""
    try:
        pack = get_pack(pack_id)
    except PackDefinitionError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    if pack is None:
        raise HTTPException(status_code=404, detail="business pack not found")
    result = await check_pack_requirements(get_db(), _main_id(current_user), pack)
    return {"packId": pack.id, **result}


@router.post("/requires-check")
async def business_pack_requires_check_draft(
    payload: BusinessPackSpec,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    """Resolve the requires[] of an unsaved draft manifest against this tenant."""
    result = await check_requirements(get_db(), _main_id(current_user), payload.requires)
    return {"packId": payload.id, **result}


@router.post("/packs/{pack_id}/compile")
async def compile_business_pack(
    pack_id: str,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    try:
        pack = get_pack(pack_id)
    except PackDefinitionError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    if pack is None:
        raise HTTPException(status_code=404, detail="business pack not found")
    return await _compiled(pack, current_user)


@router.post("/compile")
async def compile_business_pack_draft(
    payload: CompileRequest,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    return await _compiled(payload.pack, current_user)


@router.post("/diff")
async def diff_business_pack_draft(
    payload: CompileRequest,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    """Compare a compiled manifest with the current Agent draft, preserving bindings."""
    compiled = await _compiled(payload.pack, current_user)
    agent_cfg = compiled["agent"]
    existing = _existing_agent(await business_agents.list_agents(current_user), agent_cfg["key"])
    changes: list[dict[str, Any]] = []
    conflict = _conflict_info(existing, compiled) if existing else None
    merged = _merge_with_existing(compiled, existing)
    target = merged["fields"]
    before_meta = ((existing.get("entry") or {}).get("businessPack")) if existing and isinstance(existing.get("entry"), dict) else None
    if existing is None:
        for field in DIFF_AGENT_FIELDS:
            changes.append({"field": field, "before": None, "after": agent_cfg.get(field)})
        changes.append({"field": "entry.businessPack", "before": None, "after": agent_cfg["entry"].get("businessPack")})
    else:
        for field in DIFF_AGENT_FIELDS:
            before = existing.get(field)
            after = target.get(field)
            if before != after:
                changes.append({"field": field, "before": before, "after": after})
        after_meta = target["entry"].get("businessPack")
        if before_meta != after_meta:
            changes.append({"field": "entry.businessPack", "before": before_meta, "after": after_meta})
    return {
        "exists": existing is not None,
        "identical": existing is not None and not changes,
        "agentId": existing.get("id") if existing else None,
        "agentKey": agent_cfg["key"],
        "agentName": existing.get("name") if existing else agent_cfg["name"],
        "draftRevision": int(existing.get("draftRevision") or 0) if existing else 0,
        "publishedVersion": int(existing.get("publishedVersion") or 0) if existing else 0,
        "changedFields": [change["field"] for change in changes],
        "changes": changes,
        "packId": compiled["packId"],
        "packVersion": compiled["packVersion"],
        "fingerprint": compiled["fingerprint"],
        "draftFingerprint": str(before_meta.get("fingerprint") or "") if isinstance(before_meta, dict) else "",
        "warnings": compiled["warnings"],
        "willOverwriteActive": bool(conflict),
        "conflict": conflict,
        "packManaged": str((before_meta or {}).get("packId") or "") == str(compiled["packId"]) if isinstance(before_meta, dict) else False,
        "preserved": merged["preserved"],
        "targetPreview": {
            "toolAllowlist": target.get("toolAllowlist") or [],
            "pages": [str(page.get("id") or "") for page in (target.get("pages") or []) if isinstance(page, dict)],
            "subAgents": [str(item.get("key") or "") for item in (target.get("subAgents") or []) if isinstance(item, dict)],
            "flows": len(target.get("flows") or []),
            "uiBindings": len(target.get("uiBindings") or []),
        },
    }


@router.post("/apply-draft")
async def apply_business_pack_draft(
    payload: ApplyDraftRequest,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    """Compile and apply an operator-edited manifest. Draft by default; publish explicitly."""
    compiled = await _compiled(payload.pack, current_user)
    return await _apply_compiled(compiled, current_user, publish=payload.publish, confirm_overwrite=payload.confirmOverwrite)


@router.post("/packs/{pack_id}/apply")
async def apply_business_pack(
    pack_id: str,
    publish: bool = Query(default=False, description="Publish after creating/updating the draft."),
    confirmOverwrite: bool = Query(default=False, description="Confirm overwriting an active or non-pack-managed Agent."),
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    """Create or update one business agent from a compiled pack.

    Defaults to a draft. Existing fields outside the compiled pack contract
    (plugins, model choice, knowledge scope, skills, sub-agents) are preserved.
    Publishing must be requested explicitly.
    """
    try:
        pack = get_pack(pack_id)
    except PackDefinitionError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    if pack is None:
        raise HTTPException(status_code=404, detail="business pack not found")
    compiled = await _compiled(pack, current_user)
    return await _apply_compiled(compiled, current_user, publish=publish, confirm_overwrite=confirmOverwrite)


@router.post("/packs/{pack_id}/clone")
async def clone_business_pack(
    pack_id: str,
    payload: PackCloneRequest,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    """Clone a built-in pack manifest under a new identity (not persisted).

    The returned manifest can be edited in the workbench and applied through
    POST /apply-draft, mirroring the "clone a template, then edit manifest"
    flow of marketplace agent packs. Nothing is written until the operator
    explicitly applies it.
    """
    try:
        pack = get_pack(pack_id)
    except PackDefinitionError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    if pack is None:
        raise HTTPException(status_code=404, detail="business pack not found")
    clone = pack.model_copy(update={
        "id": payload.id,
        "name": payload.name,
        "agentKey": payload.agentKey,
        "agentName": payload.agentName,
        "version": payload.version,
    })
    try:
        _ = BusinessPackSpec.model_validate(clone.model_dump())
    except Exception as exc:  # noqa: BLE001 - pydantic validation error
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"sourceId": pack_id, "pack": clone.model_dump()}


@router.get("/runtime/{agent_key}")
async def business_pack_runtime_state(
    agent_key: str,
    limit: int = Query(default=20, ge=1, le=50),
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    """Sanitized recent runs for one pack-derived business Agent draft."""
    rows = await business_agents.list_agents(current_user)
    agent = _existing_agent(rows, agent_key)
    if agent is None:
        raise HTTPException(status_code=404, detail="business pack agent not found")
    meta = ((agent.get("entry") or {}).get("businessPack")) if isinstance(agent.get("entry"), dict) else None
    meta = meta if isinstance(meta, dict) else {}
    stages = [stage for stage in (meta.get("stages") or []) if isinstance(stage, dict)]
    main_id = str(current_user.get("main_id") or "default")
    run_rows = await get_db()[PACK_RUNS].find(
        {"main_id": main_id, "agent_key": agent_key},
    ).sort("updatedAt", -1).to_list(length=limit)
    runs = []
    for row in run_rows:
        if not isinstance(row, dict):
            continue
        try:
            index = max(0, min(int(row.get("currentStageIndex") or 0), max(0, len(stages) - 1)))
        except (TypeError, ValueError):
            index = 0
        current = stages[index] if stages else {}
        completed = []
        for completed_index in row.get("completedStages") or []:
            try:
                position = int(completed_index)
            except (TypeError, ValueError):
                continue
            if 0 <= position < len(stages):
                completed.append({"index": position, "id": stages[position].get("id", ""), "title": stages[position].get("title", "")})
        runs.append({
            "runId": str(row.get("_id") or ""),
            "conversationId": str(row.get("conversation_id") or ""),
            "agentId": str(row.get("agent_id") or agent.get("id") or ""),
            "agentVersion": int(row.get("agent_version") or 0),
            "packId": str(row.get("packId") or ""),
            "packVersion": str(row.get("packVersion") or ""),
            "fingerprint": str(row.get("fingerprint") or ""),
            "staleFingerprint": bool(meta.get("fingerprint") and row.get("fingerprint") and row.get("fingerprint") != meta.get("fingerprint")),
            "mode": str(row.get("mode") or meta.get("mode") or "composed"),
            "status": str(row.get("status") or "unknown"),
            "currentStageIndex": index,
            "currentStage": {
                "id": str(current.get("id") or ""),
                "title": str(current.get("title") or ""),
                "role": str(current.get("role") or ""),
                "baseAgent": str(current.get("baseAgent") or ""),
            },
            "totalStages": len(stages),
            "completedStages": completed,
            "restartCount": int(row.get("restartCount") or 0),
            "stageStartedAt": str(row.get("stageStartedAt") or ""),
            "createdAt": str(row.get("createdAt") or ""),
            "updatedAt": str(row.get("updatedAt") or ""),
        })
    return {
        "agentKey": agent_key,
        "agentId": agent.get("id"),
        "agentName": agent.get("name", ""),
        "agentStatus": agent.get("status", "draft"),
        "publishedVersion": int(agent.get("publishedVersion") or 0),
        "draftRevision": int(agent.get("draftRevision") or 0),
        "mode": str(meta.get("mode") or "composed"),
        "packId": str(meta.get("packId") or ""),
        "packVersion": str(meta.get("packVersion") or ""),
        "fingerprint": str(meta.get("fingerprint") or ""),
        "targetFingerprintCurrent": bool(meta.get("fingerprint")),
        "stages": [
            {"index": position, "id": stage.get("id", ""), "title": stage.get("title", ""), "role": stage.get("role", "")}
            for position, stage in enumerate(stages)
        ],
        "runs": runs,
    }


# --------------------------------------------------------------------------- #
# Template market: built-in packs + tenant-saved custom templates
# --------------------------------------------------------------------------- #


def _template_http_error(exc: pack_templates.TemplateError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": str(exc)})


@router.get("/templates")
async def list_business_pack_templates(
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    """Built-in templates plus the current tenant's saved custom templates."""
    try:
        templates = await pack_templates.list_templates(get_db(), _main_id(current_user))
    except PackDefinitionError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {"templates": templates}


@router.post("/templates", status_code=201)
async def save_business_pack_template(
    payload: pack_templates.SaveTemplateRequest,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    """Snapshot a draft manifest (``pack``) or a saved pack (``packId``) as a template."""
    pack = payload.pack
    if pack is None:
        if not (payload.packId or "").strip():
            raise HTTPException(
                status_code=400,
                detail={"code": "template_pack_required", "message": "either pack or packId is required"},
            )
        try:
            pack = get_pack(payload.packId or "")
        except PackDefinitionError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        if pack is None:
            raise HTTPException(status_code=404, detail="business pack not found")
    # Saving only accepts manifests that compile for this tenant.
    await _compiled(pack, current_user)
    try:
        return await pack_templates.save_template(
            get_db(),
            _main_id(current_user),
            pack,
            name=payload.name,
            description=payload.description,
            tags=payload.tags,
            created_by=str(current_user.get("username") or ""),
        )
    except pack_templates.TemplateError as exc:
        raise _template_http_error(exc) from exc


@router.post("/templates/{template_id}/install")
async def install_business_pack_template(
    template_id: str,
    payload: pack_templates.InstallTemplateRequest,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    """Clone a built-in or custom template into a new business pack draft manifest."""
    db = get_db()
    try:
        record = await pack_templates.get_template_record(db, _main_id(current_user), template_id)
    except pack_templates.TemplateError as exc:
        raise _template_http_error(exc) from exc
    try:
        reserved = [item.id for item in list_packs()]
    except PackDefinitionError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    rows = await business_agents.list_agents(current_user)
    existing = _existing_agent(rows, payload.agentKey)
    try:
        installed = pack_templates.instantiate_template(
            record["pack"],
            template_id,
            payload,
            reserved_pack_ids=reserved,
            existing_agent_key=payload.agentKey if existing else "",
        )
    except pack_templates.TemplateError as exc:
        raise _template_http_error(exc) from exc
    return {"templateId": template_id, "source": record["source"], "pack": installed.model_dump()}


@router.delete("/templates/{template_id}")
async def delete_business_pack_template(
    template_id: str,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    """Delete a custom template. Built-in templates stay read-only."""
    try:
        return await pack_templates.delete_template(get_db(), _main_id(current_user), template_id)
    except pack_templates.TemplateError as exc:
        raise _template_http_error(exc) from exc
