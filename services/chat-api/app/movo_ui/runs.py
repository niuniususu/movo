"""``movo_runs`` ledger + hard flow gates (T-0098 §3).

A run is one *session × flow* instance.  It is created the first time a UI
directive (``open_form`` / ``job`` / ``artifact``) matching a step of a flow
configured on the published business agent arrives in the session, and it is
reused afterwards.  Flow steps advance ``pending -> in_progress -> done``; the
run stays ``active`` until every required step is done, then ``completed``.

The ledger doubles as a hard gate: a directive bound to flow step *i* is only
materialised when every earlier step is ``done`` (or marked ``optional: true``).
Otherwise the handler is never called — no interaction / job / artifact and no
``payload.ui`` — while the tool call itself still succeeds and a warning is
logged.  Agents without ``flows`` never create a run and are never gated.

Hooks used by the rest of chat-api:

* ``gate_directive(ctx, directive)``    before dispatch (may create the run)
* ``finish_dispatch(decision, result)`` after dispatch (binds ids, advances)
* ``on_interaction_submitted(doc)``     submit endpoint, after CAS -> submitted
* ``on_job_done(doc)``                  job progress push reached ``done``
* ``public_run_metadata(decision)``     scalar run badge for ``payload.ui.run``

T-0099: a flow may also contain ``custom`` steps (``{type:"custom",
componentId?, title?}``) that match ``custom.<name>`` directives carrying the
same ``componentId``. They follow the exact same gate/advance rules as the
builtin step types: earlier steps done (or optional) before dispatch, the step
is marked ``in_progress`` at the gate and becomes ``done`` once the handler
returned a public directive. Steps may carry an optional ``title`` (≤100) that
is stored on the run step, exposed by the public run view and copied into the
``run`` metadata attached to the directive's public view.

All docs carry ``run_id`` (plus ``run_step``) so interactions / jobs / artifacts
can be traced back to their run; the run keeps ``interaction_ids`` /
``job_ids`` / ``artifact_ids`` as the reverse link.
"""
from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from pymongo import ReturnDocument

from app.business_agents import conversation_agent, load_published_agent
from app.core.db import get_db
from app.movo_ui import interactions

logger = logging.getLogger(__name__)

RUNS = "movo_runs"
RUN_ID_RE = re.compile(r"^run_[0-9a-f]{16}$")

STATUS_ACTIVE = "active"
STATUS_COMPLETED = "completed"
STATUS_CANCELLED = "cancelled"
RUN_STATUSES = (STATUS_ACTIVE, STATUS_COMPLETED, STATUS_CANCELLED)

STEP_PENDING = "pending"
STEP_IN_PROGRESS = "in_progress"
STEP_DONE = "done"

# Step types that can belong to a flow (and are therefore gated).
GATED_TYPES = ("open_form", "job", "artifact", "custom")
# Builtin directive types; ``custom.<name>`` directives are matched by custom steps.
BUILTIN_DIRECTIVE_TYPES = ("open_form", "job", "artifact")

_RESOURCE_COLLECTIONS = {
    "open_form": interactions.INTERACTIONS,
    "job": "movo_jobs",
    "artifact": "movo_artifacts",
}
_RESOURCE_LIST_KEYS = {
    "open_form": "interaction_ids",
    "job": "job_ids",
    "artifact": "artifact_ids",
}
_RESULT_REF_KEYS = {
    "open_form": "interactionId",
    "job": "jobId",
    "artifact": "artifactId",
}


@dataclass
class GateDecision:
    """Outcome of :func:`gate_directive` for one directive."""

    run_id: str
    flow_id: str
    step_index: int
    step_type: str
    allowed: bool
    run_status: str
    created: bool = False
    marked_in_progress: bool = False
    # T-0099: scalar badge metadata (public ``payload.ui.run`` + public run view).
    flow_title: str = ""
    step_title: str = ""
    step_count: int = 0


# ---------------------------------------------------------------------------
# Time / small helpers
# ---------------------------------------------------------------------------


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _utc(value: Any) -> datetime | None:
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _iso(value: Any) -> str | None:
    moment = _utc(value)
    return moment.isoformat() if moment is not None else None


# ---------------------------------------------------------------------------
# Indexes (startup)
# ---------------------------------------------------------------------------


async def ensure_indexes(db: Any = None) -> None:
    """Create the ``movo_runs`` indexes (idempotent; called at app startup)."""
    database = db if db is not None else get_db()
    coll = database[RUNS]
    await coll.create_index([("run_id", 1)], unique=True, name="movo_runs_run_id_unique")
    await coll.create_index([("session_id", 1)], name="movo_runs_session_id")
    await coll.create_index([("session_id", 1), ("flow_id", 1)], name="movo_runs_session_flow")
    await coll.create_index(
        [("main_id", 1), ("session_id", 1), ("created_at", 1)],
        name="movo_runs_scope_created",
    )


# ---------------------------------------------------------------------------
# Flow / step helpers
# ---------------------------------------------------------------------------


def _build_steps(flow: dict[str, Any]) -> list[dict[str, Any]]:
    """Initial ``steps`` snapshot for one flow definition (all ``pending``)."""
    steps: list[dict[str, Any]] = []
    raw_steps = flow.get("steps") if isinstance(flow, dict) else None
    if not isinstance(raw_steps, list):
        return steps
    for raw in raw_steps:
        if not isinstance(raw, dict):
            continue
        step_type = str(raw.get("type") or "")
        if step_type not in GATED_TYPES:
            continue
        step: dict[str, Any] = {"index": len(steps), "type": step_type, "status": STEP_PENDING}
        if step_type == "open_form":
            step["pageId"] = str(raw.get("pageId") or "")
        if step_type == "custom":
            component_id = raw.get("componentId", raw.get("pageId"))
            if isinstance(component_id, str) and component_id.strip():
                step["componentId"] = component_id.strip()
        title = raw.get("title")
        if isinstance(title, str) and title.strip():
            step["title"] = title.strip()[:100]
        if raw.get("optional") is True:
            step["optional"] = True
        steps.append(step)
    return steps


def _configured_flows(agent: Any) -> list[dict[str, Any]]:
    """Flows declared on the published agent snapshot that have valid steps."""
    if not isinstance(agent, dict):
        return []
    flows: list[dict[str, Any]] = []
    for raw in agent.get("flows") or []:
        if not isinstance(raw, dict):
            continue
        flow_id = str(raw.get("id") or "").strip()
        if not flow_id:
            continue
        if _build_steps(raw):
            flows.append(raw)
    return flows


def _step_matches(step: Any, directive: dict[str, Any]) -> bool:
    if not isinstance(step, dict):
        return False
    step_type = str(step.get("type") or "")
    directive_type = str(directive.get("type") or "")
    if step_type not in GATED_TYPES:
        return False
    if step_type == "custom":
        # A custom step matches a ``custom.*`` directive rendering its component.
        if not directive_type.startswith("custom."):
            return False
        wanted = str(step.get("componentId") or "")
        if not wanted:
            return False
        return wanted == str(directive.get("componentId") or "")
    if step_type != directive_type:
        return False
    if step_type == "open_form":
        return str(step.get("pageId") or "") == str(directive.get("pageId") or "")
    return True


def _match_step_index(steps: list[dict[str, Any]], directive: dict[str, Any]) -> int | None:
    """Position of the step a directive belongs to (earliest unfinished match)."""
    matches = [pos for pos, step in enumerate(steps) if _step_matches(step, directive)]
    if not matches:
        return None
    for pos in matches:
        if steps[pos].get("status") != STEP_DONE:
            return pos
    return matches[-1]


def _position_of(steps: list[dict[str, Any]], index: Any) -> int | None:
    try:
        wanted = int(index)
    except (TypeError, ValueError):
        return None
    for pos, step in enumerate(steps):
        try:
            if int(step.get("index", pos)) == wanted:
                return pos
        except (TypeError, ValueError):
            continue
    return None


def _satisfied(step: dict[str, Any]) -> bool:
    """Done, or an optional step that was never started."""
    if step.get("status") == STEP_DONE:
        return True
    return step.get("optional") is True and step.get("status") == STEP_PENDING


def _all_satisfied(steps: list[dict[str, Any]]) -> bool:
    return bool(steps) and all(_satisfied(step) for step in steps)


def _current_step(steps: list[dict[str, Any]]) -> int | None:
    for step in steps:
        if not _satisfied(step):
            try:
                return int(step.get("index", 0))
            except (TypeError, ValueError):
                return None
    return None


def _new_run_doc(agent: Any, flow: dict[str, Any], ctx: Any) -> dict[str, Any]:
    now = _now()
    run_id = f"run_{uuid.uuid4().hex[:16]}"
    flow_id = str(flow.get("id") or "")
    steps = _build_steps(flow)
    agent_key = str(agent.get("key") or getattr(ctx, "agent_key", "") or "")
    try:
        agent_version = getattr(ctx, "agent_version", None)
        if agent_version is None:
            agent_version = int(agent.get("published_version") or 0) or None
    except (TypeError, ValueError):
        agent_version = None
    return {
        "_id": run_id,
        "run_id": run_id,
        "main_id": str(getattr(ctx, "main_id", "") or ""),
        "user_id": str(getattr(ctx, "user_id", "") or ""),
        "session_id": str(getattr(ctx, "session_id", "") or ""),
        "agent_key": agent_key,
        "agent_version": agent_version,
        "flow_id": flow_id,
        "title": str(flow.get("title") or flow_id)[:200],
        "status": STATUS_ACTIVE,
        "steps": steps,
        "current_step": _current_step(steps),
        "interaction_ids": [],
        "job_ids": [],
        "artifact_ids": [],
        "created_at": now,
        "updated_at": now,
        "completed_at": None,
    }


async def _resolve_agent(ctx: Any) -> dict[str, Any] | None:
    """Published agent snapshot for ``ctx`` (explicit key, else session binding)."""
    main_id = str(getattr(ctx, "main_id", "") or "")
    key = str(getattr(ctx, "agent_key", "") or "").strip()
    if not key:
        session_id = str(getattr(ctx, "session_id", "") or "")
        if session_id:
            binding = await conversation_agent(main_id, session_id)
            if binding and binding.get("agent_key"):
                key = str(binding["agent_key"])
    if not key:
        return None
    return await load_published_agent(main_id, key)


# ---------------------------------------------------------------------------
# Gate (before dispatch)
# ---------------------------------------------------------------------------


def _log_blocked(ctx: Any, directive: dict[str, Any], run: dict[str, Any], step: dict[str, Any], reason: str) -> None:
    run_id = str(run.get("run_id") or run.get("_id") or "")
    flow_id = str(run.get("flow_id") or "")
    step_index = step.get("index")
    tool_name = str(getattr(ctx, "tool_name", "") or "")
    logger.warning(
        "movo.runs gate suppressed UI directive: run=%s flow=%s step=%s tool=%s reason=%s",
        run_id,
        flow_id,
        step_index,
        tool_name or "-",
        reason,
        extra={
            "event": "movo.runs.gate_blocked",
            "run_id": run_id,
            "flow_id": flow_id,
            "flow": flow_id,
            "step": step_index,
            "step_index": step_index,
            "step_type": str(step.get("type") or ""),
            "tool": tool_name,
            "tool_name": tool_name,
            "directive_type": str(directive.get("type") or ""),
            "main_id": str(getattr(ctx, "main_id", "") or ""),
            "session_id": str(getattr(ctx, "session_id", "") or ""),
            "message_id": str(getattr(ctx, "message_id", "") or ""),
            "reason": reason,
        },
    )


async def gate_directive(ctx: Any, directive: dict[str, Any]) -> GateDecision | None:
    """Create/reuse the session-flow run and decide whether to materialise UI.

    Returns ``None`` when the directive is not governed by any flow (agent has
    no flows, or no flow step matches) — the caller then dispatches exactly as
    before.  An allowed decision has already moved the matched step
    ``pending -> in_progress``.  A denied decision changes nothing beyond the
    run creation on first sight.
    """
    directive_type = str(directive.get("type") or "")
    if directive_type not in BUILTIN_DIRECTIVE_TYPES and not directive_type.startswith("custom."):
        return None
    agent = await _resolve_agent(ctx)
    flows = _configured_flows(agent)
    if not flows:
        return None

    main_id = str(getattr(ctx, "main_id", "") or "")
    session_id = str(getattr(ctx, "session_id", "") or "")
    coll = get_db()[RUNS]
    flows_by_id = {str(flow.get("id")): flow for flow in flows}

    run: dict[str, Any] | None = None
    matched: int | None = None
    created = False

    # 1) Reuse an active run of this session whose flow covers the directive.
    active = await coll.find(
        {"main_id": main_id, "session_id": session_id, "status": STATUS_ACTIVE}
    ).sort([("created_at", 1), ("run_id", 1)]).to_list(length=50)
    for candidate in active:
        if str(candidate.get("flow_id") or "") not in flows_by_id:
            continue
        steps = candidate.get("steps") if isinstance(candidate.get("steps"), list) else []
        pos = _match_step_index(steps, directive)
        if pos is not None:
            run, matched = candidate, pos
            break

    # 2) Otherwise pick the first configured flow with a matching step: reuse
    #    its (terminal) run when one exists, else create it now.
    if run is None:
        for flow in flows:
            flow_id = str(flow.get("id") or "")
            if _match_step_index(_build_steps(flow), directive) is None:
                continue
            existing = await coll.find_one(
                {"main_id": main_id, "session_id": session_id, "flow_id": flow_id},
                sort=[("created_at", -1), ("run_id", -1)],
            )
            if existing is not None:
                pos = _match_step_index(existing.get("steps") or [], directive)
                if pos is None:
                    continue
                run, matched = existing, pos
            else:
                doc = _new_run_doc(agent, flow, ctx)
                run = await coll.find_one_and_update(
                    {"main_id": main_id, "session_id": session_id, "flow_id": flow_id},
                    {"$setOnInsert": doc},
                    upsert=True,
                    return_document=ReturnDocument.AFTER,
                )
                if run is None:
                    run = doc
                created = str(run.get("run_id") or "") == doc["run_id"]
                matched = _match_step_index(run.get("steps") or [], directive)
            break

    if run is None or matched is None:
        return None

    run_id = str(run.get("run_id") or run.get("_id") or "")
    flow_id = str(run.get("flow_id") or "")
    run_status = str(run.get("status") or STATUS_ACTIVE)
    steps = [dict(s) for s in (run.get("steps") or [])]
    step = steps[matched]
    step_type = str(step.get("type") or directive_type)
    step_index = int(step.get("index", matched))
    flow_title = str(run.get("title") or flow_id)
    step_title = str(step.get("title") or "")
    step_count = len(steps)

    if run_status == STATUS_CANCELLED:
        _log_blocked(ctx, directive, run, step, "run_cancelled")
        return GateDecision(
            run_id, flow_id, step_index, step_type, False, run_status, created,
            flow_title=flow_title, step_title=step_title, step_count=step_count,
        )

    prior_ok = all(
        s.get("status") == STEP_DONE or s.get("optional") is True
        for s in steps
        if int(s.get("index", 0)) < step_index
    )
    if not prior_ok:
        _log_blocked(ctx, directive, run, step, "previous_step_incomplete")
        return GateDecision(
            run_id, flow_id, step_index, step_type, False, run_status, created,
            flow_title=flow_title, step_title=step_title, step_count=step_count,
        )

    marked = False
    if run_status == STATUS_ACTIVE and step.get("status") == STEP_PENDING:
        steps[matched]["status"] = STEP_IN_PROGRESS
        updated = await coll.find_one_and_update(
            {"run_id": run_id, "status": STATUS_ACTIVE},
            {
                "$set": {
                    "steps": steps,
                    "current_step": _current_step(steps),
                    "updated_at": _now(),
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        marked = updated is not None

    return GateDecision(
        run_id, flow_id, step_index, step_type, True, run_status, created, marked,
        flow_title=flow_title, step_title=step_title, step_count=step_count,
    )


# ---------------------------------------------------------------------------
# Finish dispatch (after handler ran)
# ---------------------------------------------------------------------------


def _result_ref_id(step_type: str, result: Any) -> str:
    if not isinstance(result, dict):
        return ""
    key = _RESULT_REF_KEYS.get(step_type)
    value = result.get(key) if key else None
    return str(value) if value else ""


async def finish_dispatch(decision: GateDecision | None, result: Any) -> None:
    """Bind the produced resource to the run and advance the matched step.

    ``result`` is the handler's public directive dict, or ``None`` when the
    handler rejected/failed the directive (the in_progress mark added by this
    same call is then rolled back).
    """
    if decision is None or not decision.allowed:
        return
    coll = get_db()[RUNS]
    run = await coll.find_one({"run_id": decision.run_id})
    if run is None:
        return
    steps = [dict(s) for s in (run.get("steps") or [])]
    pos = _position_of(steps, decision.step_index)
    if pos is None:
        return
    step = steps[pos]
    now = _now()

    if not isinstance(result, dict):
        if decision.marked_in_progress and step.get("status") == STEP_IN_PROGRESS:
            step["status"] = STEP_PENDING
            await coll.update_one(
                {"run_id": decision.run_id, "status": STATUS_ACTIVE},
                {
                    "$set": {
                        "steps": steps,
                        "current_step": _current_step(steps),
                        "updated_at": now,
                    }
                },
            )
        return

    step_type = str(step.get("type") or decision.step_type)
    ref_id = _result_ref_id(step_type, result)
    run_status = str(run.get("status") or STATUS_ACTIVE)
    sets: dict[str, Any] = {"updated_at": now}

    if run_status == STATUS_ACTIVE:
        if step.get("status") != STEP_DONE:
            if ref_id:
                step["ref_id"] = ref_id
            if step_type in ("artifact", "custom"):
                step["status"] = STEP_DONE
            elif step.get("status") == STEP_PENDING:
                step["status"] = STEP_IN_PROGRESS
        sets["steps"] = steps
        sets["current_step"] = _current_step(steps)
        if _all_satisfied(steps):
            sets["status"] = STATUS_COMPLETED
            sets["completed_at"] = now

    list_key = _RESOURCE_LIST_KEYS.get(step_type)
    if ref_id and list_key:
        ids = list(run.get(list_key) or [])
        if ref_id not in ids:
            ids.append(ref_id)
            sets[list_key] = ids

    await coll.update_one({"run_id": decision.run_id}, {"$set": sets})

    collection = _RESOURCE_COLLECTIONS.get(step_type)
    if ref_id and collection:
        try:
            await get_db()[collection].update_one(
                {"_id": ref_id, "main_id": str(run.get("main_id") or "")},
                {"$set": {"run_id": decision.run_id, "run_step": decision.step_index}},
            )
        except Exception as exc:  # pragma: no cover - bind failure never blocks the turn
            logger.warning(
                "movo.runs failed to bind %s %s to run %s: %s",
                step_type,
                ref_id,
                decision.run_id,
                exc,
                extra={
                    "event": "movo.runs.bind_failed",
                    "run_id": decision.run_id,
                },
            )


# ---------------------------------------------------------------------------
# Advancement hooks (interaction submitted / job done)
# ---------------------------------------------------------------------------


async def _mark_step_done(
    *,
    run_id: str,
    main_id: str,
    ref_id: str,
    step_index: Any = None,
) -> bool:
    """Move the step bound to ``ref_id`` to ``done`` and advance the run."""
    if not run_id:
        return False
    coll = get_db()[RUNS]
    run = await coll.find_one({"run_id": run_id, "main_id": main_id})
    if run is None or str(run.get("status") or "") != STATUS_ACTIVE:
        return False
    steps = [dict(s) for s in (run.get("steps") or [])]
    pos: int | None = None
    if step_index is not None:
        candidate = _position_of(steps, step_index)
        if candidate is not None and (not steps[candidate].get("ref_id") or steps[candidate].get("ref_id") == ref_id):
            pos = candidate
    if pos is None and ref_id:
        for i, s in enumerate(steps):
            if s.get("ref_id") == ref_id:
                pos = i
                break
    if pos is None or steps[pos].get("status") == STEP_DONE:
        return False
    steps[pos]["status"] = STEP_DONE
    now = _now()
    sets: dict[str, Any] = {
        "steps": steps,
        "current_step": _current_step(steps),
        "updated_at": now,
    }
    if _all_satisfied(steps):
        sets["status"] = STATUS_COMPLETED
        sets["completed_at"] = now
    result = await coll.update_one({"run_id": run_id, "status": STATUS_ACTIVE}, {"$set": sets})
    return bool(getattr(result, "modified_count", 0))


async def on_interaction_submitted(doc: Any) -> bool:
    """``open_form`` step -> done after the interaction CAS reached ``submitted``.

    ``expired`` / ``cancelled`` never call this hook: their steps stay as-is, so
    the same page can be opened again by a new directive.
    """
    if not isinstance(doc, dict):
        return False
    run_id = str(doc.get("run_id") or "")
    if not run_id:
        return False
    return await _mark_step_done(
        run_id=run_id,
        main_id=str(doc.get("main_id") or ""),
        ref_id=str(doc.get("_id") or ""),
        step_index=doc.get("run_step"),
    )


async def on_job_done(doc: Any) -> bool:
    """``job`` step -> done once the job document reached ``status=done``."""
    if not isinstance(doc, dict):
        return False
    job_id = str(doc.get("_id") or "")
    main_id = str(doc.get("main_id") or "")
    session_id = str(doc.get("session_id") or "")
    run_id = str(doc.get("run_id") or "")
    step_index: Any = doc.get("run_step")
    if not run_id and job_id:
        fallback = await get_db()[RUNS].find_one(
            {
                "main_id": main_id,
                "session_id": session_id,
                "status": STATUS_ACTIVE,
                "steps.ref_id": job_id,
            }
        )
        if fallback is None:
            return False
        run_id = str(fallback.get("run_id") or "")
        step_index = None
    return await _mark_step_done(
        run_id=run_id, main_id=main_id, ref_id=job_id, step_index=step_index
    )


async def cancel_run(run_id: str, *, main_id: str) -> bool:
    """Mark an active run ``cancelled`` (terminal; no further step advances)."""
    result = await get_db()[RUNS].update_one(
        {"run_id": str(run_id or ""), "main_id": main_id, "status": STATUS_ACTIVE},
        {"$set": {"status": STATUS_CANCELLED, "updated_at": _now()}},
    )
    return bool(getattr(result, "modified_count", 0))


# ---------------------------------------------------------------------------
# Read side (REST)
# ---------------------------------------------------------------------------


def public_run_metadata(decision: GateDecision | None) -> dict[str, Any] | None:
    """Scalar run badge for the public ``payload.ui.run`` (T-0099 §2.2).

    Only run/flow/step identification and titles — no tenant, user, session or
    token material.  ``None`` when the directive was not governed by a flow.
    """
    if decision is None or not decision.allowed:
        return None
    return {
        "runId": str(decision.run_id),
        "flowId": str(decision.flow_id),
        "flowTitle": str(decision.flow_title),
        "stepIndex": int(decision.step_index),
        "stepCount": int(decision.step_count),
        "stepTitle": str(decision.step_title),
    }


def public_run(doc: dict[str, Any]) -> dict[str, Any]:
    """Camel-case wire shape for ``GET /api/runs`` (never exposes tenant ids)."""
    steps: list[dict[str, Any]] = []
    for raw in doc.get("steps") or []:
        if not isinstance(raw, dict):
            continue
        item: dict[str, Any] = {
            "index": int(raw.get("index") or 0),
            "type": str(raw.get("type") or ""),
            "status": str(raw.get("status") or STEP_PENDING),
            "title": str(raw.get("title") or ""),
        }
        if raw.get("pageId"):
            item["pageId"] = str(raw.get("pageId"))
        if raw.get("componentId"):
            item["componentId"] = str(raw.get("componentId"))
        if raw.get("optional") is True:
            item["optional"] = True
        if raw.get("ref_id"):
            item["refId"] = str(raw.get("ref_id"))
        steps.append(item)
    return {
        "runId": str(doc.get("run_id") or doc.get("_id") or ""),
        "sessionId": str(doc.get("session_id") or ""),
        "agentKey": str(doc.get("agent_key") or ""),
        "agentVersion": doc.get("agent_version"),
        "flowId": str(doc.get("flow_id") or ""),
        "title": str(doc.get("title") or ""),
        "status": str(doc.get("status") or STATUS_ACTIVE),
        "steps": steps,
        "currentStep": doc.get("current_step"),
        "interactionIds": list(doc.get("interaction_ids") or []),
        "jobIds": list(doc.get("job_ids") or []),
        "artifactIds": list(doc.get("artifact_ids") or []),
        "createdAt": _iso(doc.get("created_at")),
        "updatedAt": _iso(doc.get("updated_at")),
        "completedAt": _iso(doc.get("completed_at")),
    }


async def get_run(
    run_id: str, *, main_id: str, user_id: str | None = None
) -> dict[str, Any] | None:
    """One run by id inside scope (``user_id`` only for end-user principals)."""
    if not isinstance(run_id, str) or not RUN_ID_RE.match(run_id):
        return None
    query: dict[str, Any] = {"run_id": run_id, "main_id": main_id}
    if user_id is not None:
        query["user_id"] = user_id
    return await get_db()[RUNS].find_one(query)


async def list_runs(
    *,
    main_id: str,
    session_id: str | None = None,
    user_id: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Runs newest-first inside scope; empty list for a foreign user/session."""
    if not main_id:
        return []
    query: dict[str, Any] = {"main_id": main_id}
    if user_id is not None:
        query["user_id"] = user_id
    if session_id:
        query["session_id"] = session_id
    bounded = max(1, min(int(limit or 50), 100))
    cursor = (
        get_db()[RUNS]
        .find(query)
        .sort([("created_at", -1), ("run_id", -1)])
        .limit(bounded)
    )
    return [doc async for doc in cursor]
