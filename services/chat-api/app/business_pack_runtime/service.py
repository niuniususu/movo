"""Internal capabilities for pack runtime status and restart."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .guard import restart_run, status_snapshot

if TYPE_CHECKING:
    from app.enterprise_capabilities.runtime.contracts import CapabilityExecutionContext


async def business_pack_status(arguments: dict[str, Any], context: "CapabilityExecutionContext") -> dict[str, Any]:
    return await status_snapshot(context)


async def business_pack_restart(arguments: dict[str, Any], context: "CapabilityExecutionContext") -> dict[str, Any]:
    return await restart_run(context)


def business_pack_status_input_schema() -> dict[str, Any]:
    return {"type": "object", "properties": {}, "additionalProperties": False}


def business_pack_restart_input_schema() -> dict[str, Any]:
    return {"type": "object", "properties": {}, "additionalProperties": False}
