"""A2UI tool result -> MOVO standard block (`type: a2ui`).

The dsh-a2ui plugin emits `a2ui` tool calls whose arguments carry A2UI 1.0
messages (createSurface / updateComponents / updateDataModel / deleteSurface).
Until now the browser folded those messages from the execution projection;
this module folds them server-side and stores one standard block per tool call
so the card is replayable, pollable, gate-able and its action.event buttons
can be submitted through the same `[块提交]` action bus as every other block.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

A2UI_DEFAULT_CATALOG = "dsh-a2ui/catalog/v1"
_ID_SAFE = re.compile(r"[^A-Za-z0-9_-]")


def _str(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _obj(value: Any) -> dict[str, Any] | None:
    return value if isinstance(value, dict) else None


def parse_maybe_json(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    text = value.strip()
    if not text or text[0] not in "{[" and text[0] != '"':
        return value
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return value


def _normalize_components(raw: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if isinstance(raw, list):
        for entry in raw:
            if isinstance(entry, dict) and _str(entry.get("id")):
                out.append({**entry, "id": _str(entry.get("id")), "component": _str(entry.get("component"))})
    elif isinstance(raw, dict):
        for key, entry in raw.items():
            if isinstance(entry, dict):
                out.append({**entry, "id": _str(entry.get("id")) or str(key), "component": _str(entry.get("component"))})
    return out


def _clone(value: Any) -> Any:
    try:
        return json.loads(json.dumps(value, ensure_ascii=False))
    except (TypeError, ValueError):
        return None


def _pointer_set(root: Any, pointer: str, value: Any) -> Any:
    """Set a JSON Pointer path on a copy of root (dict/list), creating containers."""
    if not pointer or pointer == "/":
        return _clone(value)
    parts = [p.replace("~1", "/").replace("~0", "~") for p in pointer.lstrip("/").split("/")]
    base = _clone(root)
    if not isinstance(base, (dict, list)):
        base = {}
    cursor = base
    for index, part in enumerate(parts[:-1]):
        nxt = parts[index + 1]
        want_list = nxt.isdigit()
        if isinstance(cursor, list):
            try:
                pos = int(part)
            except ValueError:
                return base
            while len(cursor) <= pos:
                cursor.append(None)
            if not isinstance(cursor[pos], (dict, list)):
                cursor[pos] = [] if want_list else {}
            cursor = cursor[pos]
        else:
            if not isinstance(cursor.get(part), (dict, list)):
                cursor[part] = [] if want_list else {}
            cursor = cursor[part]
    last = parts[-1]
    if isinstance(cursor, list):
        try:
            pos = int(last)
        except ValueError:
            return base
        while len(cursor) <= pos:
            cursor.append(None)
        cursor[pos] = _clone(value)
    elif isinstance(cursor, dict):
        cursor[last] = _clone(value)
    return base


def fold_a2ui_messages(messages: Any) -> list[dict[str, Any]]:
    """Fold A2UI messages into surface states (mirrors the browser extract.ts fold)."""
    surfaces: dict[str, dict[str, Any]] = {}
    if not isinstance(messages, list):
        return []
    for raw in messages:
        message = parse_maybe_json(raw)
        if not isinstance(message, dict):
            continue
        create = message.get("createSurface") if isinstance(message.get("createSurface"), dict) else None
        if create is not None:
            surface_id = _str(create.get("surfaceId"))
            if not surface_id:
                continue
            components: dict[str, Any] = {}
            order: list[str] = []
            for definition in _normalize_components(create.get("components")):
                if definition["id"] not in components:
                    order.append(definition["id"])
                components[definition["id"]] = definition
            surfaces[surface_id] = {
                "surfaceId": surface_id,
                "catalogId": _str(create.get("catalogId")) or A2UI_DEFAULT_CATALOG,
                "components": components,
                "order": order,
                "dataModel": _clone(create.get("dataModel")) if "dataModel" in create else {},
                "sendDataModel": create.get("sendDataModel") is True,
            }
            continue
        update = message.get("updateComponents") if isinstance(message.get("updateComponents"), dict) else None
        if update is not None:
            surface = surfaces.get(_str(update.get("surfaceId")))
            if surface is None:
                continue
            for definition in _normalize_components(update.get("components")):
                if definition["id"] not in surface["components"]:
                    surface["order"].append(definition["id"])
                surface["components"][definition["id"]] = definition
            continue
        data = message.get("updateDataModel") if isinstance(message.get("updateDataModel"), dict) else None
        if data is not None:
            surface = surfaces.get(_str(data.get("surfaceId")))
            if surface is None:
                continue
            pointer = data.get("path") if isinstance(data.get("path"), str) else "/"
            value = data.get("value") if "value" in data else None
            if pointer in ("", "/"):
                surface["dataModel"] = _clone(value) if "value" in data else {}
            else:
                surface["dataModel"] = _pointer_set(surface["dataModel"], pointer, value)
            continue
        remove = message.get("deleteSurface") if isinstance(message.get("deleteSurface"), dict) else None
        if remove is not None:
            surface_id = _str(remove.get("surfaceId"))
            if surface_id:
                surfaces.pop(surface_id, None)
    return list(surfaces.values())


def _meta_candidates(payload: dict[str, Any]) -> list[Any]:
    result = parse_maybe_json(payload.get("result"))
    data = parse_maybe_json(payload.get("data"))
    candidates: list[Any] = [payload.get("meta"), payload.get("presentationMeta")]
    if isinstance(payload.get("meta"), dict):
        candidates.append(payload["meta"].get("presentationMeta"))
    if isinstance(result, dict):
        rdata = parse_maybe_json(result.get("data"))
        candidates.extend([result.get("meta"), result.get("presentationMeta"), result.get("data"), result.get("dataExport")])
        if isinstance(rdata, dict):
            candidates.extend([rdata.get("meta"), rdata.get("presentationMeta"), rdata.get("data"), rdata])
            if isinstance(rdata.get("meta"), dict):
                candidates.append(rdata["meta"].get("presentationMeta"))
        if isinstance(result.get("meta"), dict):
            candidates.append(result["meta"].get("presentationMeta"))
    if isinstance(data, dict):
        candidates.extend([data.get("meta"), data.get("presentationMeta"), data])
        if isinstance(data.get("meta"), dict):
            candidates.append(data["meta"].get("presentationMeta"))
    return [parse_maybe_json(entry) for entry in candidates]


def _looks_like_presentation_meta(value: Any) -> bool:
    if not isinstance(value, dict):
        return False
    kind = _str(value.get("kind"))
    if kind and kind != "a2ui":
        return False
    return isinstance(value.get("messages"), list) or isinstance(value.get("surfaces"), list) or kind == "a2ui"


def _has_full_components(value: Any) -> bool:
    if not isinstance(value, dict):
        return False
    components = value.get("components")
    if isinstance(components, list):
        return len(components) > 0
    return isinstance(components, dict) and len(components) > 0


def is_a2ui_tool_name(name: Any) -> bool:
    text = _str(name)
    return text == "a2ui" or text.endswith(".a2ui") or text.endswith("/a2ui")


def extract_a2ui_payload(tool_payload: dict[str, Any]) -> dict[str, Any] | None:
    """Build the renderable payload from a successful `a2ui` tool payload."""
    if not isinstance(tool_payload, dict):
        return None
    name = _str(tool_payload.get("name")) or _str(tool_payload.get("toolName"))
    if not is_a2ui_tool_name(name):
        return None
    if tool_payload.get("ok") is False:
        return None
    args = parse_maybe_json(tool_payload.get("args"))
    args = args if isinstance(args, dict) else {}
    meta = next((c for c in _meta_candidates(tool_payload) if _looks_like_presentation_meta(c)), None)
    args_messages = args.get("messages") if isinstance(args.get("messages"), list) else []
    meta_messages = meta.get("messages") if isinstance(meta, dict) and isinstance(meta.get("messages"), list) else []
    messages: list[Any] = []
    source = "args"
    if args_messages:
        messages = args_messages
    elif meta_messages:
        messages = meta_messages
        source = "meta"
    surfaces = fold_a2ui_messages(messages) if messages else []
    if not surfaces:
        args_surfaces = args.get("surfaces") if isinstance(args.get("surfaces"), list) else []
        meta_surfaces = meta.get("surfaces") if isinstance(meta, dict) and isinstance(meta.get("surfaces"), list) else []
        direct = args_surfaces if any(_has_full_components(s) for s in args_surfaces) else [s for s in meta_surfaces if _has_full_components(s)]
        if direct:
            surfaces = fold_a2ui_messages([{"createSurface": s} for s in direct])
            source = "args" if any(_has_full_components(s) for s in args_surfaces) else "meta"
    if not surfaces:
        return None
    title = _str(args.get("title")) or _str(meta.get("title") if isinstance(meta, dict) else "")
    presentation = _str(args.get("presentation")) or _str(meta.get("presentation") if isinstance(meta, dict) else "")
    warnings = [w for w in (meta.get("warnings") if isinstance(meta, dict) and isinstance(meta.get("warnings"), list) else []) if isinstance(w, str)]
    return {
        "title": title,
        "presentation": "compact" if presentation == "compact" else "card",
        "surfaces": surfaces,
        "warnings": warnings,
        "source": source,
        "toolName": name,
    }


def has_event_action(surfaces: list[dict[str, Any]]) -> bool:
    """True when any Button inside the surfaces declares an `action.event`."""
    for surface in surfaces or []:
        components = surface.get("components") if isinstance(surface, dict) else None
        if not isinstance(components, dict):
            continue
        for definition in components.values():
            if not isinstance(definition, dict):
                continue
            if _str(definition.get("component")) != "Button":
                continue
            action = definition.get("action")
            if isinstance(action, dict) and isinstance(action.get("event"), dict):
                return True
    return False


def a2ui_block_id(ctx: Any) -> str:
    call_id = _ID_SAFE.sub("", str(getattr(ctx, "tool_call_id", "") or ""))[:52]
    if call_id:
        return ("a2ui_" + call_id)[:64]
    seed = f"{getattr(ctx, 'message_id', '')}:{getattr(ctx, 'tool_name', '')}:{getattr(ctx, 'tool_call_id', '')}"
    digest = hashlib.sha1(seed.encode("utf-8")).hexdigest()[:16]
    return f"a2ui_{digest}"


def component_block_id(ctx: Any, component_id: str) -> str:
    safe = _ID_SAFE.sub("", str(component_id or ""))[:32] or "component"
    seed = f"{getattr(ctx, 'message_id', '')}:{getattr(ctx, 'tool_call_id', '')}:{safe}"
    digest = hashlib.sha1(seed.encode("utf-8")).hexdigest()[:12]
    return f"comp_{safe}_{digest}"[:64]


async def persist_a2ui_block(ctx: Any, tool_payload: dict[str, Any]) -> dict[str, Any] | None:
    """Store one `a2ui` tool call as a standard block and return its block directive."""
    try:
        from app.movo_ui import blocks as block_hub

        payload = extract_a2ui_payload(tool_payload)
        if payload is None:
            return None
        block_id = a2ui_block_id(ctx)
        actionable = has_event_action(payload["surfaces"])
        block = {
            "v": 1,
            "id": block_id,
            "type": "a2ui",
            "family": "content",
            "meta": {"title": payload["title"] or "A2UI"} if payload["title"] else {},
            "state": "pending" if actionable else "done",
            "payload": {
                "presentation": payload["presentation"],
                "surfaces": payload["surfaces"],
                "warnings": payload["warnings"],
                "source": payload["source"],
                "toolName": payload["toolName"],
                "toolCallId": str(getattr(ctx, "tool_call_id", "") or ""),
            },
            "actions": [],
        }
        saved = await block_hub.upsert_block(
            block,
            main_id=str(getattr(ctx, "main_id", "") or ""),
            user_id=str(getattr(ctx, "user_id", "") or ""),
            conversation_id=str(getattr(ctx, "session_id", "") or ""),
            message_id=str(getattr(ctx, "message_id", "") or ""),
            tool_call_id=str(getattr(ctx, "tool_call_id", "") or ""),
            agent_key=str(getattr(ctx, "agent_key", "") or ""),
            agent_version=getattr(ctx, "agent_version", None),
        )
        return {
            "v": 2,
            "type": "block",
            "blockId": saved.get("id") or block_id,
            "blockType": "a2ui",
            "seq": saved.get("seq", 1),
            "state": saved.get("state", block["state"]),
            "version": saved.get("version", 1),
        }
    except Exception:  # noqa: BLE001 - block persistence must never break a turn
        logger.exception("failed to persist a2ui block")
        return None


async def persist_component_block(ctx: Any, directive: dict[str, Any], public: dict[str, Any]) -> dict[str, Any] | None:
    """Store a `custom.*` directive with a componentId as a `component` block."""
    try:
        from app.movo_ui import blocks as block_hub

        component_id = _str(directive.get("componentId")).strip()
        if not component_id:
            return None
        block_id = component_block_id(ctx, component_id)
        run = public.get("run") if isinstance(public.get("run"), dict) else None
        block = {
            "v": 1,
            "id": block_id,
            "type": "component",
            "family": "content",
            "meta": {"title": _str(directive.get("title")) or component_id},
            "state": "pending",
            "payload": {
                "componentId": component_id,
                "dataRef": _str(public.get("dataRef")) or _str(directive.get("dataRef")),
                "title": _str(directive.get("title")),
                "run": run,
            },
            "actions": [],
        }
        saved = await block_hub.upsert_block(
            block,
            main_id=str(getattr(ctx, "main_id", "") or ""),
            user_id=str(getattr(ctx, "user_id", "") or ""),
            conversation_id=str(getattr(ctx, "session_id", "") or ""),
            message_id=str(getattr(ctx, "message_id", "") or ""),
            tool_call_id=str(getattr(ctx, "tool_call_id", "") or ""),
            agent_key=str(getattr(ctx, "agent_key", "") or ""),
            agent_version=getattr(ctx, "agent_version", None),
        )
        return {
            "blockId": saved.get("id") or block_id,
            "blockType": "component",
            "seq": saved.get("seq", 1),
            "version": saved.get("version", 1),
            "state": saved.get("state", "pending"),
        }
    except Exception:  # noqa: BLE001
        logger.exception("failed to persist component block")
        return None
