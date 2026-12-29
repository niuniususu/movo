"""Timeline projection for delegated sub-agent work (owned by ASKAI).

A delegation runs inside the parent tool call ``delegate_to_<key>``. The
parent conversation should show that a sub-agent is working and what it is
doing right now, so the adapter publishes one ``subagent`` item whose summary
updates as the sub-agent stream advances. The item id is stable and revision
increments, so the execution store upserts the same row in place.
"""

from __future__ import annotations

from time import time
from typing import Any


def _clip(value: Any, limit: int = 160) -> str:
    text = " ".join(str(value or "").split()).strip()
    return text if len(text) <= limit else text[: max(1, limit - 1)] + "\u2026"


class SubagentProgress:
    """One ``subagent`` execution item for a single delegation."""

    def __init__(
        self,
        *,
        action_id: str,
        message_id: str,
        agent_key: str,
        agent_name: str = "",
        goal: str = "",
    ) -> None:
        self._action_id = str(action_id or "")
        self._message_id = str(message_id or "no-message")
        self._agent_key = str(agent_key or "")
        self._agent_name = str(agent_name or agent_key or "")
        self._goal = _clip(goal, 200)
        self._item_id = f"{self._action_id}:subagent"
        self._counter = 0
        self._started = False

    def _row(self, event_type: str, summary: str, *, phase: str) -> dict[str, Any]:
        self._counter += 1
        event_id = f"askai-v3:subagent:{self._message_id}:{self._action_id}:{self._counter}"
        return {
            "v": 3,
            "event_id": event_id,
            "id": event_id,
            "ts": int(time() * 1000),
            "type": event_type,
            "item_kind": "subagent",
            "item_id": self._item_id,
            "parent_item_id": self._action_id,
            "revision": self._counter,
            "payload": {
                "agent_key": self._agent_key,
                "agent_name": self._agent_name,
                "goal": self._goal,
                "summary": _clip(summary, 200),
                "phase": phase,
            },
        }

    def started(self, summary: str = "") -> dict[str, Any]:
        self._started = True
        return self._row("item.started", summary or "\u5f00\u59cb\u6267\u884c", phase="running")

    def progress(self, summary: str) -> dict[str, Any] | None:
        if not self._started:
            return None
        text = _clip(summary, 160)
        if not text:
            return None
        return self._row("item.updated", text, phase="running")

    def completed(self, summary: str = "") -> dict[str, Any]:
        return self._row("item.completed", summary or "\u5df2\u5b8c\u6210", phase="completed")

    def failed(self, summary: str = "") -> dict[str, Any]:
        return self._row("item.failed", summary or "\u5b50 Agent \u6267\u884c\u5931\u8d25", phase="failed")


def summary_for_subagent_event(event: dict[str, Any]) -> str:
    """A one-line, user-facing status derived from a sub-agent stream row."""
    event_type = str(event.get("type") or "")
    kind = str(event.get("item_kind") or "")
    payload = event.get("payload") if isinstance(event.get("payload"), dict) else {}
    if kind == "tool":
        name = _clip(payload.get("display_name") or payload.get("name"), 60)
        if not name:
            return ""
        if event_type == "item.started":
            return f"\u6b63\u5728\u8c03\u7528 {name}"
        if event_type == "item.completed":
            return f"\u5df2\u8c03\u7528 {name}"
        if event_type == "item.failed":
            return f"{name} \u8c03\u7528\u5931\u8d25"
        return ""
    if kind == "commentary" and event_type == "item.completed":
        return _clip(payload.get("text"), 120)
    if kind == "activity":
        category = str(payload.get("category") or "")
        if category == "skill":
            name = _clip(payload.get("skill_name"), 60)
            return f"\u4f7f\u7528\u6280\u80fd {name}" if name else ""
        return _clip(payload.get("label"), 80)
    if kind == "final_answer" and event_type == "item.completed":
        return "\u5df2\u8fd4\u56de\u7ed3\u679c"
    return ""


__all__ = ["SubagentProgress", "summary_for_subagent_event"]