"""Roadbook progress task block: one in-place `task` card updated while a roadbook renders.

The card is written before the heavy work starts and updated again when the route lookup,
template rendering and background illustrations finish. It is best-effort: a failed write
must never fail the roadbook itself.
"""
from __future__ import annotations

import hashlib
import logging
from typing import Any

logger = logging.getLogger(__name__)

TASK_BLOCK_PREFIX = "roadbook_task_"


def task_block_id(*, message_id: str, plan_block_id: str) -> str:
    """Stable block id for one roadbook request (same id updates the same card)."""
    raw = f"{message_id or ''}|{plan_block_id or ''}"
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]
    return f"{TASK_BLOCK_PREFIX}{digest}"


def _meta_title(state: str) -> str:
    if state == "running" or state == "queued":
        return "正在生成路书"
    if state == "failed":
        return "路书生成未完成"
    if state == "partial":
        return "路书已生成（部分配图）"
    return "路书已生成"


def build_task_block(
    block_id: str,
    *,
    title: str,
    state: str,
    percent: int,
    stage: str,
    detail: str,
    sections: list[dict[str, Any]],
    elapsed_seconds: float | int | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "percent": max(0, min(100, int(percent))),
        "stage": stage,
        "detail": detail,
        "sections": [dict(item) for item in sections if isinstance(item, dict)],
    }
    if elapsed_seconds is not None:
        payload["elapsedSeconds"] = max(0, int(elapsed_seconds))
    return {
        "id": block_id,
        "type": "task",
        "state": state,
        "meta": {"title": _meta_title(state), "subtitle": str(title or "")[:120]},
        "payload": payload,
    }


async def write_task_block(
    block: dict[str, Any],
    *,
    main_id: str,
    user_id: str,
    conversation_id: str,
    message_id: str,
    tool_call_id: str = "",
    agent_key: str = "",
    agent_version: int | None = None,
) -> bool:
    """Upsert the task block; never raises (progress is a best-effort decoration)."""
    if not message_id:
        return False
    try:
        from app.movo_ui import blocks as block_hub

        await block_hub.upsert_block(
            block,
            main_id=str(main_id or ""),
            user_id=str(user_id or ""),
            conversation_id=str(conversation_id or ""),
            message_id=str(message_id or ""),
            tool_call_id=str(tool_call_id or ""),
            action_id=str(tool_call_id or ""),
            agent_key=str(agent_key or ""),
            agent_version=agent_version if isinstance(agent_version, int) and not isinstance(agent_version, bool) else None,
        )
        return True
    except Exception as exc:  # noqa: BLE001 - progress must not break generation
        logger.warning("roadbook task block write failed: %s", str(exc)[:200])
        return False


__all__ = ["TASK_BLOCK_PREFIX", "task_block_id", "build_task_block", "write_task_block"]
