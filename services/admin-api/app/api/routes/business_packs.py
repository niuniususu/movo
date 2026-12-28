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
from app.business_packs.models import STANDARD_BLOCKS, CompileRequest
from app.business_packs.models import BaseAgentSpec
from app.business_packs import registry as base_agent_registry
from app.core.db import get_db

router = APIRouter()
PACK_RUNS = "movo_business_pack_runs"
DIFF_AGENT_FIELDS = ("name", "description", "instructions", "toolAllowlist", "pages", "flows", "uiBindings")


class ApplyDraftRequest(CompileRequest):
    publish: bool = Field(default=False, description="Publish after creating or updating the draft.")


class BaseAgentDuplicateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    newId: str = Field(pattern=r"^[a-z][a-z0-9-]{1,47}$")
    name: str = Field(default="", max_length=80)


def _main_id(current_user: dict) -> str:
    return str(current_user.get("main_id") or "default")


async def _registry(current_user: dict) -> list[BaseAgentSpec]:
    return await base_agent_registry.get_registry(get_db(), _main_id(current_user))


def _compiled(pack: Any, base_agents: list[BaseAgentSpec] | None = None) -> dict[str, Any]:
    try:
        return compile_pack(pack, base_agents=base_agents)
    except PackCompileError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "business_pack_invalid", "errors": exc.errors},
        ) from exc


def _existing_agent(rows: list[dict[str, Any]], key: str) -> dict[str, Any] | None:
    return next((item for item in rows if item.get("key") == key), None)


async def _apply_compiled(compiled: dict[str, Any], current_user: dict, *, publish: bool) -> dict[str, Any]:
    agent_cfg = compiled["agent"]
    existing = _existing_agent(await business_agents.list_agents(current_user), agent_cfg["key"])
    fields = {
        "name": agent_cfg["name"],
        "description": agent_cfg["description"],
        "instructions": agent_cfg["instructions"],
        "toolAllowlist": agent_cfg["toolAllowlist"],
        "pages": [],
        "flows": [],
        "uiBindings": [],
        "entry": {
            **(existing.get("entry") if existing and isinstance(existing.get("entry"), dict) else {}),
            **agent_cfg["entry"],
        },
    }
    if existing:
        saved = await business_agents.update_agent(
            existing["id"], business_agents.BusinessAgentPatch(**fields), current_user,
        )
        created = False
    else:
        saved = await business_agents.create_agent(
            business_agents.BusinessAgentPayload(**agent_cfg), current_user,
        )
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
    return _compiled(pack, await _registry(current_user))


@router.post("/compile")
async def compile_business_pack_draft(
    payload: CompileRequest,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    return _compiled(payload.pack, await _registry(current_user))


@router.post("/diff")
async def diff_business_pack_draft(
    payload: CompileRequest,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    """Compare a compiled manifest with the current Agent draft, preserving bindings."""
    compiled = _compiled(payload.pack, await _registry(current_user))
    agent_cfg = compiled["agent"]
    existing = _existing_agent(await business_agents.list_agents(current_user), agent_cfg["key"])
    changes: list[dict[str, Any]] = []
    before_meta = ((existing.get("entry") or {}).get("businessPack")) if existing and isinstance(existing.get("entry"), dict) else None
    if existing is None:
        for field in DIFF_AGENT_FIELDS:
            changes.append({"field": field, "before": None, "after": agent_cfg.get(field)})
        changes.append({"field": "entry.businessPack", "before": None, "after": agent_cfg["entry"].get("businessPack")})
    else:
        for field in DIFF_AGENT_FIELDS:
            before = existing.get(field)
            after = agent_cfg.get(field)
            if before != after:
                changes.append({"field": field, "before": before, "after": after})
        after_meta = agent_cfg["entry"].get("businessPack")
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
    }


@router.post("/apply-draft")
async def apply_business_pack_draft(
    payload: ApplyDraftRequest,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    """Compile and apply an operator-edited manifest. Draft by default; publish explicitly."""
    compiled = _compiled(payload.pack, await _registry(current_user))
    return await _apply_compiled(compiled, current_user, publish=payload.publish)


@router.post("/packs/{pack_id}/apply")
async def apply_business_pack(
    pack_id: str,
    publish: bool = Query(default=False, description="Publish after creating/updating the draft."),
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
    compiled = _compiled(pack, await _registry(current_user))
    return await _apply_compiled(compiled, current_user, publish=publish)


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
