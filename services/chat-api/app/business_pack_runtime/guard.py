"""Runtime stage state machine for business-pack agents.

The published business agent carries trusted pack metadata in entry.businessPack.
Before an internal capability runs, the guard advances stages only after a
matching submitted standard block, then permits only the current stage's tools
and (for ui_block) its declared standard block types. Agents without pack
metadata are unaffected.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from app.business_agents import conversation_agent, load_published_agent
from app.core.db import get_db
from app.movo_ui import blocks as block_hub

logger = logging.getLogger(__name__)
RUNS_COLLECTION = "movo_business_pack_runs"
PACK_SCHEMA_VERSION = 1
RUNTIME_CAPABILITY_STATUS = "business_pack.status@v1"
RUNTIME_CAPABILITY_RESTART = "business_pack.restart@v1"
RUNTIME_TOOL_NAMES = (
    "business_pack_status",
    "business_pack_restart",
    "business_pack_confirm",
    "business_pack_update_block",
)
STAGE_BLOCKED = "business_pack_stage_blocked"
UI_BLOCKED = "business_pack_ui_blocked"
RUNTIME_ERROR = "business_pack_runtime_error"
COMPONENT_TOKEN_PREFIX = "component:"


class PackRuntimeError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _parse_time(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, str) and value.strip():
        try:
            moment = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _tool_name(capability_ref: str, context: Any) -> str:
    name = str(getattr(context, "tool_name", "") or "").strip()
    if name:
        return name
    return str(capability_ref or "").split("@")[0].replace(".", "_")


def _canonical_tool(token: Any) -> str:
    """Canonical runtime spelling of a stage tool token.

    Registered tool names admit only ``[A-Za-z0-9_]``. Older published
    snapshots list a bound sub-agent under its raw key spelling
    (``delegate_to_web-scout``) while the runtime registers and calls
    ``delegate_to_web_scout``; normalise so the stage allowlist matches the
    actual call and status output advertises the callable name.
    """
    value = str(token or "")
    if value.startswith("delegate_to_"):
        return value.replace("-", "_")
    return value


def _run_id(context: Any, agent_key: str) -> str:
    return f"{str(context.tenant_id or '')}:{str(context.conversation_id or '')}:{agent_key}"


def _new_run_doc(context: Any, agent_key: str, agent: dict[str, Any], meta: dict[str, Any], now: datetime, *, restart_count: int = 0, created_at: str = "") -> dict[str, Any]:
    stamp = _iso(now)
    return {
        "_id": _run_id(context, agent_key),
        "main_id": str(context.tenant_id or ""),
        "user_id": str(context.user_id or ""),
        "conversation_id": str(context.conversation_id or ""),
        "agent_key": agent_key,
        "agent_id": str(agent.get("agent_id") or ""),
        "agent_version": int(agent.get("published_version") or 0),
        "packId": str(meta.get("packId") or ""),
        "packVersion": str(meta.get("packVersion") or ""),
        "fingerprint": str(meta.get("fingerprint") or ""),
        "mode": str(meta.get("mode") or "composed"),
        "currentStageIndex": 0,
        "completedStages": [],
        "stageStartedAt": stamp,
        "status": "active",
        "restartCount": max(0, int(restart_count)),
        "createdAt": created_at or stamp,
        "updatedAt": stamp,
    }


async def resolve_active_pack(context: Any) -> tuple[str, dict[str, Any] | None, dict[str, Any] | None]:
    """Return (agent_key, published_agent, pack_meta) for the current conversation.

    Missing binding/metadata means a normal agent and must stay a no-op. Database
    errors during this initial lookup are also a no-op for backward compatibility;
    once pack metadata exists, later state errors fail closed in enforce_capability.
    """
    agent_key = ""
    turn = context.turn_context if isinstance(getattr(context, "turn_context", None), dict) else {}
    explicit_turn = ("agent_key" in turn) or ("agentKey" in turn)
    agent_key = str(turn.get("agent_key") or turn.get("agentKey") or "").strip()
    if not explicit_turn:
        # Older turn records did not carry the active agent. They still fall
        # back to the conversation's last bound agent for compatibility. A
        # current turn always carries ``agent_key`` (possibly empty for the
        # generic assistant), so a generic turn inside a previously
        # agent-bound conversation is NOT treated as that agent's pack turn.
        try:
            binding = await conversation_agent(str(context.tenant_id or ""), str(context.conversation_id or ""))
        except Exception as exc:  # noqa: BLE001 - non-pack agents must keep working without the pack store
            logger.debug("business pack guard: conversation agent lookup unavailable: %s", str(exc)[:160])
            return "", None, None
        if isinstance(binding, dict):
            agent_key = str(binding.get("agent_key") or "").strip()
    if not agent_key:
        return "", None, None
    try:
        agent = await load_published_agent(str(context.tenant_id or ""), agent_key)
    except Exception as exc:  # noqa: BLE001
        logger.debug("business pack guard: published agent lookup unavailable: %s", str(exc)[:160])
        return agent_key, None, None
    if not isinstance(agent, dict):
        return agent_key, None, None
    entry = agent.get("entry") if isinstance(agent.get("entry"), dict) else {}
    meta = entry.get("businessPack") if isinstance(entry, dict) else None
    if not isinstance(meta, dict) or meta.get("schemaVersion") != PACK_SCHEMA_VERSION:
        return agent_key, agent, None
    stages = meta.get("stages")
    if not isinstance(stages, list) or not stages or not all(isinstance(stage, dict) for stage in stages):
        return agent_key, agent, None
    return agent_key, agent, meta


async def get_or_create_run(context: Any, agent_key: str, agent: dict[str, Any], meta: dict[str, Any], now: datetime) -> tuple[dict[str, Any], bool]:
    run_id = _run_id(context, agent_key)
    coll = get_db()[RUNS_COLLECTION]
    doc = await coll.find_one({"_id": run_id})
    fingerprint = str(meta.get("fingerprint") or "")
    if isinstance(doc, dict) and str(doc.get("fingerprint") or "") == fingerprint and doc.get("main_id") == str(context.tenant_id or ""):
        return doc, False
    previous_restarts = int((doc or {}).get("restartCount") or 0) if isinstance(doc, dict) else 0
    created_at = str((doc or {}).get("createdAt") or "") if isinstance(doc, dict) else ""
    fresh = _new_run_doc(
        context, agent_key, agent, meta, now,
        restart_count=previous_restarts + (1 if previous_restarts else 0),
        created_at=created_at,
    )
    await coll.update_one({"_id": run_id}, {"$set": fresh}, upsert=True)
    return fresh, True


async def _save_run(run: dict[str, Any]) -> None:
    await get_db()[RUNS_COLLECTION].update_one({"_id": run["_id"]}, {"$set": run})


async def _load_blocks(context: Any) -> list[dict[str, Any]]:
    try:
        return await block_hub.list_blocks(
            str(context.conversation_id or ""),
            main_id=str(context.tenant_id or ""),
            user_id=str(context.user_id or ""),
            limit=500,
        )
    except Exception as exc:  # noqa: BLE001
        raise PackRuntimeError("business_pack_block_lookup_failed", f"无法读取本会话的标准块/确认状态：{type(exc).__name__}") from exc


def _gate_match(block: dict[str, Any], gate: dict[str, Any], stage_started_at: datetime | None) -> bool:
    block_type = str(gate.get("blockType") or "")
    if not block_type or block.get("type") != block_type:
        return False
    response = block.get("response")
    if not isinstance(response, dict):
        return False
    action = str(response.get("actionKey") or "")
    if not action:
        return False
    allowed = [str(item) for item in gate.get("actionKeys") or []]
    if allowed and action not in allowed:
        return False
    submitted = _parse_time(response.get("submittedAt") or block.get("updatedAt"))
    if stage_started_at is not None:
        if submitted is None or submitted < stage_started_at:
            return False
    return True


def _matching_gate_block(run: dict[str, Any], stage: dict[str, Any], blocks: list[dict[str, Any]]) -> dict[str, Any] | None:
    gate = stage.get("gate")
    if not isinstance(gate, dict):
        return None
    started = _parse_time(run.get("stageStartedAt"))
    for block in blocks:
        if isinstance(block, dict) and _gate_match(block, gate, started):
            return block
    return None


def _matching_chat_confirm(run: dict[str, Any], stage: dict[str, Any], stage_started_at: datetime | None) -> dict[str, Any] | None:
    """A conversational confirmation recorded by business_pack_confirm for this stage."""
    gate = stage.get("gate")
    if not isinstance(gate, dict):
        return None
    allowed = [str(item) for item in gate.get("actionKeys") or []]
    confirms = run.get("chatConfirms") if isinstance(run.get("chatConfirms"), list) else []
    for item in reversed(confirms):
        if not isinstance(item, dict):
            continue
        if str(item.get("stageId") or "") != str(stage.get("id") or ""):
            continue
        action = str(item.get("actionKey") or "")
        if not action or (allowed and action not in allowed):
            continue
        at = _parse_time(item.get("at"))
        if stage_started_at is not None and (at is None or at < stage_started_at):
            continue
        return item
    return None


def _advance_run(run: dict[str, Any], meta: dict[str, Any], blocks: list[dict[str, Any]], now: datetime) -> bool:
    stages = [stage for stage in meta.get("stages") or [] if isinstance(stage, dict)]
    if not stages:
        return False
    try:
        index = int(run.get("currentStageIndex") or 0)
    except (TypeError, ValueError):
        index = 0
    index = max(0, min(index, len(stages) - 1))
    original = index
    completed = list(run.get("completedStages") or [])
    while index < len(stages) - 1:
        stage = stages[index]
        block = _matching_gate_block(run, stage, blocks)
        chat_confirm = None
        if block is None:
            chat_confirm = _matching_chat_confirm(run, stage, _parse_time(run.get("stageStartedAt")))
        if block is None and chat_confirm is None:
            break
        if block is not None:
            response = block.get("response") if isinstance(block.get("response"), dict) else {}
            completed.append({
                "stageId": str(stage.get("id") or ""),
                "blockId": str(block.get("id") or ""),
                "actionKey": str(response.get("actionKey") or ""),
                "submittedAt": str(response.get("submittedAt") or block.get("updatedAt") or ""),
                "source": "block",
            })
        else:
            completed.append({
                "stageId": str(stage.get("id") or ""),
                "blockId": str(chat_confirm.get("blockId") or ""),
                "actionKey": str(chat_confirm.get("actionKey") or ""),
                "submittedAt": str(chat_confirm.get("at") or ""),
                "source": "chat",
            })
        index += 1
        run["stageStartedAt"] = _iso(now)
        run["updatedAt"] = _iso(now)
    if index != original:
        run["currentStageIndex"] = index
        run["completedStages"] = completed
        return True
    return False


def _stage_view(stage: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(stage.get("id") or ""),
        "title": str(stage.get("title") or ""),
        "role": str(stage.get("role") or ""),
        "tools": [_canonical_tool(item) for item in stage.get("tools") or []],
        "uiBlocks": [str(item) for item in stage.get("uiBlocks") or []],
        "gate": stage.get("gate") if isinstance(stage.get("gate"), dict) else None,
    }


def _snapshot(meta: dict[str, Any], run: dict[str, Any]) -> dict[str, Any]:
    stages = [stage for stage in meta.get("stages") or [] if isinstance(stage, dict)]
    try:
        index = int(run.get("currentStageIndex") or 0)
    except (TypeError, ValueError):
        index = 0
    index = max(0, min(index, len(stages) - 1)) if stages else 0
    current = _stage_view(stages[index]) if stages else None
    return {
        "success": True,
        "ok": True,
        "stageIndex": index,
        "totalStages": len(stages),
        "currentStage": current,
        "completedStages": list(run.get("completedStages") or []),
        "restartCount": int(run.get("restartCount") or 0),
        "active": True,
    }


def _stage_blocked(code: str, message: str, stage: dict[str, Any], tool_name: str, **extra: Any) -> dict[str, Any]:
    allowed_tools = [_canonical_tool(item) for item in stage.get("tools") or []]
    allowed_blocks = [str(item) for item in stage.get("uiBlocks") or []]
    result = {
        "success": False,
        "ok": False,
        "code": code,
        "message": message,
        "tool": tool_name,
        "currentStage": {"id": str(stage.get("id") or ""), "title": str(stage.get("title") or "")},
        "allowedTools": allowed_tools,
        "allowedUiBlocks": allowed_blocks,
        "next": (
            "当前流程有阶段闸门：若用户已在对话中明确确认/同意或要求跳过确认，调用 business_pack_confirm "
            "推进当前闸门；否则请按当前阶段继续，不要自行确认。用户要继续上一个结果时留在当前阶段，"
            "用户要开始全新任务时先调用 business_pack_restart。"
        ),
    }
    result.update(extra)
    return result


def _component_keys(ui_blocks: list[str]) -> list[str]:
    """Keys declared by ``component:<key>`` UI capability tokens, in order."""
    keys: list[str] = []
    for token in ui_blocks:
        if not token.startswith(COMPONENT_TOKEN_PREFIX):
            continue
        key = token[len(COMPONENT_TOKEN_PREFIX):].strip()
        if key and key not in keys:
            keys.append(key)
    return keys


def _component_block_blocked(
    allowed_components: list[str], component_id: str, stage: dict[str, Any], tool_name: str,
) -> dict[str, Any]:
    actual = component_id or "(缺少 componentId)"
    return _stage_blocked(
        UI_BLOCKED,
        f"当前阶段只允许渲染组件 {', '.join(allowed_components)}；实际 componentId 为 {actual}。",
        stage,
        tool_name,
        allowedComponents=allowed_components,
        actualComponentId=component_id,
    )


def _runtime_failure(code: str, message: str) -> dict[str, Any]:
    return {
        "success": False,
        "ok": False,
        "code": code,
        "message": message,
        "next": "请如实告知用户该项操作暂时无法执行；不要绕过阶段闸门，也不要编造结果。",
    }


async def enforce_capability(capability_ref: str, arguments: dict[str, Any], context: Any) -> dict[str, Any] | None:
    """Return a structured refusal before a disallowed tool, or None to allow."""
    tool_name = _canonical_tool(_tool_name(capability_ref, context))
    if tool_name in RUNTIME_TOOL_NAMES:
        return None
    agent_key, agent, meta = await resolve_active_pack(context)
    if not meta or not agent_key or not isinstance(agent, dict):
        return None
    try:
        now = _utc_now()
        run, _ = await get_or_create_run(context, agent_key, agent, meta, now)
        blocks = await _load_blocks(context)
        if _advance_run(run, meta, blocks, now):
            await _save_run(run)
        stages = [stage for stage in meta.get("stages") or [] if isinstance(stage, dict)]
        if not stages:
            return None
        index = max(0, min(int(run.get("currentStageIndex") or 0), len(stages) - 1))
        stage = stages[index]
        allowed_tools = [_canonical_tool(item) for item in stage.get("tools") or []]
        if tool_name not in allowed_tools:
            return _stage_blocked(
                STAGE_BLOCKED,
                f"当前阶段是「{stage.get('title') or stage.get('id')}」，不允许调用 {tool_name}。",
                stage, tool_name,
            )
        if tool_name == "ui_block":
            args = arguments if isinstance(arguments, dict) else {}
            op = str(args.get("op") or "upsert").strip().lower()
            if op == "upsert":
                block = args.get("block")
                if not isinstance(block, dict):
                    # Accept the flat tool-argument envelope too (id/type/payload at top level).
                    if any(key in args for key in ("id", "type", "payload")):
                        block = {key: args[key] for key in ("id", "type", "payload") if key in args}
                    else:
                        block = {}
                block_type = str(block.get("type") or "") if isinstance(block, dict) else ""
                allowed_blocks = [str(item) for item in stage.get("uiBlocks") or []]
                allowed_components = _component_keys(allowed_blocks)
                bare_component_allowed = "component" in allowed_blocks
                if block_type == "component" and not bare_component_allowed and allowed_components:
                    # Key-scoped capability tokens: a component block may only
                    # render one of the componentIds declared for this stage.
                    payload = block.get("payload") if isinstance(block, dict) else None
                    raw_component_id = payload.get("componentId") if isinstance(payload, dict) else None
                    component_id = raw_component_id.strip() if isinstance(raw_component_id, str) else ""
                    if component_id not in allowed_components:
                        return _component_block_blocked(allowed_components, component_id, stage, tool_name)
                elif not block_type and allowed_components and not bare_component_allowed:
                    # Truncated / malformed arguments leave no recognizable block
                    # type or componentId: treat the key as missing (fail closed).
                    return _component_block_blocked(allowed_components, "", stage, tool_name)
                elif block_type not in allowed_blocks:
                    # Editing an existing form/config block the user already
                    # has in this conversation is allowed from any stage: the
                    # conversation is the source of truth, so a plan or config
                    # can be adjusted without starting the flow over.
                    existing_id = str(block.get("id") or args.get("blockId") or "").strip()
                    existing = next(
                        (
                            item for item in blocks
                            if isinstance(item, dict)
                            and existing_id
                            and str(item.get("id") or "") == existing_id
                            and str(item.get("type") or "") == block_type
                        ),
                        None,
                    )
                    if existing is None:
                        return _stage_blocked(
                            UI_BLOCKED,
                            f"当前阶段不允许渲染标准块 {block_type or '(缺少 type)'}。",
                            stage, tool_name,
                        )
        if tool_name == "a2ui" or tool_name.endswith((".a2ui", "/a2ui")):
            # A2UI surfaces are persisted as `a2ui` blocks; the stage must
            # declare that capability in uiBlocks just like any other block.
            allowed_blocks = [str(item) for item in stage.get("uiBlocks") or []]
            if "a2ui" not in allowed_blocks:
                return _stage_blocked(
                    UI_BLOCKED,
                    "当前阶段不允许渲染 A2UI 界面（uiBlocks 未声明 a2ui）。",
                    stage, tool_name,
                )
        return None
    except PackRuntimeError as exc:
        logger.warning("business pack runtime guard failed: %s", exc.code)
        return _runtime_failure(exc.code, exc.message)
    except Exception as exc:  # noqa: BLE001 - fail closed once the agent is known to be a pack agent
        logger.exception("business pack runtime guard crashed")
        return _runtime_failure(RUNTIME_ERROR, f"业务包阶段状态校验失败（{type(exc).__name__}），已阻止本次工具调用以避免越级执行。")


async def status_snapshot(context: Any) -> dict[str, Any]:
    agent_key, agent, meta = await resolve_active_pack(context)
    if not meta or not agent_key or not isinstance(agent, dict):
        return {"success": False, "ok": False, "code": "not_business_pack_agent", "message": "当前会话绑定的不是带业务包运行时的 Agent。"}
    try:
        now = _utc_now()
        run, _ = await get_or_create_run(context, agent_key, agent, meta, now)
        blocks = await _load_blocks(context)
        if _advance_run(run, meta, blocks, now):
            await _save_run(run)
        return _snapshot(meta, run)
    except PackRuntimeError as exc:
        return _runtime_failure(exc.code, exc.message)
    except Exception as exc:  # noqa: BLE001
        logger.exception("business pack status failed")
        return _runtime_failure(RUNTIME_ERROR, f"业务包阶段状态读取失败（{type(exc).__name__}）。")


async def restart_run(context: Any) -> dict[str, Any]:
    agent_key, agent, meta = await resolve_active_pack(context)
    if not meta or not agent_key or not isinstance(agent, dict):
        return {"success": False, "ok": False, "code": "not_business_pack_agent", "message": "当前会话绑定的不是带业务包运行时的 Agent。"}
    try:
        now = _utc_now()
        coll = get_db()[RUNS_COLLECTION]
        run_id = _run_id(context, agent_key)
        existing = await coll.find_one({"_id": run_id})
        previous = int((existing or {}).get("restartCount") or 0) if isinstance(existing, dict) else 0
        created_at = str((existing or {}).get("createdAt") or "") if isinstance(existing, dict) else ""
        fresh = _new_run_doc(
            context, agent_key, agent, meta, now,
            restart_count=previous + 1,
            created_at=created_at,
        )
        fresh["lastRestartAt"] = _iso(now)
        await coll.update_one({"_id": run_id}, {"$set": fresh}, upsert=True)
        result = _snapshot(meta, fresh)
        result["restarted"] = True
        result["next"] = "已开始新一轮业务包运行，请从第 1 阶段重新确认；不要复用上一轮的确认块。"
        return result
    except Exception as exc:  # noqa: BLE001
        logger.exception("business pack restart failed")
        return _runtime_failure(RUNTIME_ERROR, f"业务包新一轮运行启动失败（{type(exc).__name__}）。")


async def rewind_for_resubmitted_block(block: dict[str, Any], *, now: datetime | None = None) -> bool:
    """Rewind the owning agent's pack run when an edited block invalidates work.

    Editing an already-submitted config-drawer / itinerary-plan replaces its
    response. For downstream stages this usually means "do the next step again"
    (a poster is regenerated, a roadbook is regenerated from the edited plan).
    Some flows, however, use a non-gating config block early on (the roadbook
    config drawer) and the next step is to *plan again* from the new values.
    In that case the run must go back to the earliest stage that can render the
    edited block; otherwise the guard would block the required planning tool
    because the run had already advanced to the generation stage.
    """
    tenant_id = str(block.get("main_id") or "")
    conversation_id = str(block.get("conversationId") or block.get("session_id") or "")
    if not tenant_id or not conversation_id:
        return False
    agent_key = str(block.get("agent_key") or "").strip()
    if not agent_key:
        try:
            binding = await conversation_agent(tenant_id, conversation_id)
        except Exception:  # noqa: BLE001 - rewind is best effort
            return False
        agent_key = str((binding or {}).get("agent_key") or "").strip()
    if not agent_key:
        return False
    agent = await load_published_agent(tenant_id, agent_key)
    if not isinstance(agent, dict):
        return False
    entry = agent.get("entry") if isinstance(agent.get("entry"), dict) else {}
    meta = entry.get("businessPack") if isinstance(entry, dict) else None
    if not isinstance(meta, dict) or meta.get("schemaVersion") != PACK_SCHEMA_VERSION:
        return False
    stages = [stage for stage in (meta.get("stages") or []) if isinstance(stage, dict)]
    if not stages:
        return False
    block_type = str(block.get("type") or "")
    if not block_type:
        return False
    response = block.get("response") if isinstance(block.get("response"), dict) else {}
    action = str(response.get("actionKey") or "")

    coll = get_db()[RUNS_COLLECTION]
    run_id = f"{tenant_id}:{conversation_id}:{agent_key}"
    run = await coll.find_one({"_id": run_id})
    if not isinstance(run, dict):
        return False
    if run.get("main_id") != tenant_id or str(run.get("fingerprint") or "") != str(meta.get("fingerprint") or ""):
        return False
    try:
        index = max(0, min(int(run.get("currentStageIndex") or 0), len(stages) - 1))
    except (TypeError, ValueError):
        index = 0
    gate_index: int | None = None
    for position, stage in enumerate(stages):
        gate = stage.get("gate") if isinstance(stage.get("gate"), dict) else None
        if gate and str(gate.get("blockType") or "") == block_type:
            gate_index = position
            break
    target: int | None = None
    if gate_index is not None:
        gate = stages[gate_index].get("gate") or {}
        allowed = [str(item) for item in gate.get("actionKeys") or []]
        passes_gate = not allowed or action in allowed
        # Confirming/submitting again keeps the flow at its current stage so
        # the next step runs again with the edited values. A non-passing
        # action (for example "revise") goes back to the stage that owns it.
        if not passes_gate and index > gate_index:
            target = gate_index
    else:
        owner = next(
            (
                position
                for position, stage in enumerate(stages)
                if block_type in [str(item) for item in stage.get("uiBlocks") or []]
            ),
            None,
        )
        if owner is not None and index > owner:
            target = owner
    if target is None or target >= index:
        return False
    moment = now or _utc_now()
    completed = [item for item in (run.get("completedStages") or []) if isinstance(item, dict)][:target]
    await coll.update_one(
        {"_id": run_id},
        {"$set": {
            "currentStageIndex": target,
            "completedStages": completed,
            "stageStartedAt": _iso(moment),
            "updatedAt": _iso(moment),
        }},
    )
    logger.info(
        "business pack run rewound after resubmitted block run=%s block=%s type=%s from=%s to=%s",
        run_id, str(block.get("id") or block.get("_id") or ""), block_type, index, target,
    )
    return True


async def rewind_for_unsubmitted_block(block: dict[str, Any], *, now: datetime | None = None) -> bool:
    """Rewind the owning run when an edit turned a gate block back to pending.

    A conversational edit resets a submitted interaction block to ``pending``
    (unsubmitted). When that block is a stage gate (config-drawer /
    itinerary-plan ...), the gate must be passed again: the run returns to the
    stage that owns the gate, its completed entries from that stage on are
    dropped and earlier chat confirmations for those stages are removed, so a
    new confirmation (card submit or ``business_pack_confirm``) is required
    before downstream tools are allowed to run again.
    """
    tenant_id = str(block.get("main_id") or "")
    conversation_id = str(block.get("conversationId") or block.get("session_id") or "")
    if not tenant_id or not conversation_id:
        return False
    agent_key = str(block.get("agent_key") or "").strip()
    if not agent_key:
        try:
            binding = await conversation_agent(tenant_id, conversation_id)
        except Exception:  # noqa: BLE001 - rewind is best effort
            return False
        agent_key = str((binding or {}).get("agent_key") or "").strip()
    if not agent_key:
        return False
    agent = await load_published_agent(tenant_id, agent_key)
    if not isinstance(agent, dict):
        return False
    entry = agent.get("entry") if isinstance(agent.get("entry"), dict) else {}
    meta = entry.get("businessPack") if isinstance(entry, dict) else None
    if not isinstance(meta, dict) or meta.get("schemaVersion") != PACK_SCHEMA_VERSION:
        return False
    stages = [stage for stage in (meta.get("stages") or []) if isinstance(stage, dict)]
    if not stages:
        return False
    block_type = str(block.get("type") or "")
    if not block_type:
        return False
    gate_index: int | None = None
    for position, stage in enumerate(stages):
        gate = stage.get("gate") if isinstance(stage.get("gate"), dict) else None
        if gate and str(gate.get("blockType") or "") == block_type:
            gate_index = position
            break
    if gate_index is None:
        return False
    coll = get_db()[RUNS_COLLECTION]
    run_id = f"{tenant_id}:{conversation_id}:{agent_key}"
    run = await coll.find_one({"_id": run_id})
    if not isinstance(run, dict):
        return False
    if run.get("main_id") != tenant_id or str(run.get("fingerprint") or "") != str(meta.get("fingerprint") or ""):
        return False
    try:
        index = max(0, min(int(run.get("currentStageIndex") or 0), len(stages) - 1))
    except (TypeError, ValueError):
        index = 0
    if index < gate_index:
        return False
    gate_stage_ids = {str(stage.get("id") or "") for stage in stages[gate_index:]}
    completed = [item for item in (run.get("completedStages") or []) if isinstance(item, dict)][:gate_index]
    chat_confirms = [
        item for item in (run.get("chatConfirms") or [])
        if isinstance(item, dict) and str(item.get("stageId") or "") not in gate_stage_ids
    ]
    moment = now or _utc_now()
    await coll.update_one(
        {"_id": run_id},
        {"$set": {
            "currentStageIndex": gate_index,
            "completedStages": completed,
            "chatConfirms": chat_confirms,
            "stageStartedAt": _iso(moment),
            "updatedAt": _iso(moment),
        }},
    )
    logger.info(
        "business pack run rewound after block became unsubmitted run=%s block=%s type=%s from=%s to=%s",
        run_id, str(block.get("id") or block.get("_id") or ""), block_type, index, gate_index,
    )
    return True


async def record_chat_edit(
    context: Any,
    *,
    block_id: str,
    block_type: str,
    reset_to_pending: bool = False,
    now: datetime | None = None,
) -> bool:
    """Remember that the current assistant turn edited a configuration block.

    ``business_pack_confirm`` uses this marker to refuse an assistant-initiated
    confirmation in the very same turn: after an edit the user must see the
    change and confirm explicitly (unless the user's own message already asked
    to regenerate with the new values). Best effort: never raises.
    """
    try:
        agent_key, agent, meta = await resolve_active_pack(context)
        if not meta or not agent_key or not isinstance(agent, dict):
            return False
        moment = now or _utc_now()
        run, _ = await get_or_create_run(context, agent_key, agent, meta, moment)
        run["lastChatEdit"] = {
            "at": _iso(moment),
            "messageId": str(getattr(context, "message_id", "") or ""),
            "blockId": str(block_id or ""),
            "blockType": str(block_type or ""),
            "resetToPending": bool(reset_to_pending),
        }
        await _save_run(run)
        return True
    except Exception:  # noqa: BLE001 - recording must never break an edit
        logger.warning("business pack runtime: could not record the chat edit", exc_info=True)
        return False


__all__ = [
    "RUNS_COLLECTION", "RUNTIME_TOOL_NAMES", "PackRuntimeError",
    "resolve_active_pack", "enforce_capability", "status_snapshot", "restart_run",
    "rewind_for_resubmitted_block", "rewind_for_unsubmitted_block", "record_chat_edit",
]
