"""Internal capabilities for pack runtime status, restart and chat control."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .chat import confirm_stage, update_block_from_chat
from .guard import restart_run, status_snapshot

if TYPE_CHECKING:
    from app.enterprise_capabilities.runtime.contracts import CapabilityExecutionContext


async def business_pack_status(arguments: dict[str, Any], context: "CapabilityExecutionContext") -> dict[str, Any]:
    return await status_snapshot(context)


async def business_pack_restart(arguments: dict[str, Any], context: "CapabilityExecutionContext") -> dict[str, Any]:
    return await restart_run(context)


async def business_pack_confirm(arguments: dict[str, Any], context: "CapabilityExecutionContext") -> dict[str, Any]:
    return await confirm_stage(context, arguments)


async def business_pack_update_block(arguments: dict[str, Any], context: "CapabilityExecutionContext") -> dict[str, Any]:
    return await update_block_from_chat(context, arguments)


def business_pack_status_input_schema() -> dict[str, Any]:
    return {"type": "object", "properties": {}, "additionalProperties": False}


def business_pack_restart_input_schema() -> dict[str, Any]:
    return {"type": "object", "properties": {}, "additionalProperties": False}


def business_pack_confirm_input_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "blockId": {
                "type": "string",
                "description": "Optional gate block id to confirm. Omit to use the newest block of the current stage's gate type; if none exists the confirmation is recorded on the stage itself.",
            },
            "actionKey": {
                "type": "string",
                "description": "Optional action key from the current gate (defaults to the gate's first allowed action, usually confirm or submit).",
            },
            "values": {
                "type": "object",
                "description": "Optional form values or edits the user confirmed in chat (merged over the block's existing values/payload).",
            },
            "note": {
                "type": "string",
                "description": "Optional short summary/quote of what the user said in chat that counts as confirmation.",
            },
        },
        "additionalProperties": False,
    }


def business_pack_update_block_input_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "blockId": {"type": "string", "description": "Id of the interaction block/form to edit in place."},
            "fields": {
                "type": "object",
                "description": "config-drawer: field name -> new value (updates the shown form fields and draft values). itinerary-plan: trip metadata patch (destination/startDate/days/travelers/budget/pace/transport/interests/notes).",
                "additionalProperties": True,
            },
            "templateId": {"type": "string", "description": "config-drawer or itinerary-plan: template/style id selected in chat (for the roadbook: rb-journal / rb-route / rb-film / rb-ink / rb-pop)."},
            "options": {
                "type": "object",
                "description": "config-drawer only: option name -> new value.",
                "additionalProperties": True,
            },
            "plan": {
                "type": "object",
                "description": "itinerary-plan only: full replacement structured plan (days/route/practical...).",
                "additionalProperties": True,
            },
            "trip": {
                "type": "object",
                "description": "itinerary-plan only: trip metadata patch (destination/days/travelers/budget/pace/transport/interests...).",
                "additionalProperties": True,
            },
            "payload": {
                "type": "object",
                "description": "Generic deep-merge patch applied to the block payload.",
                "additionalProperties": True,
            },
            "values": {
                "type": "object",
                "description": "Generic deep-merge patch applied to the block's draft values (kept until the user confirms again).",
                "additionalProperties": True,
            },
            "meta": {
                "type": "object",
                "description": "Optional deep-merge patch for the block meta (title/subtitle/tone).",
                "additionalProperties": True,
            },
            "note": {"type": "string", "description": "Optional short summary of the user's requested change."},
        },
        "required": ["blockId"],
        "additionalProperties": False,
    }
