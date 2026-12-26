"""Declarative ``uiBindings``: map a tool's business JSON to a movo.ui directive.

Business endpoints return plain business JSON and never know about UI
directives.  A business agent version may declare ``uiBindings[]`` in its
config (frozen into the published snapshot).  For a successful tool item that
carries no explicit ``__movo_ui`` directive, the runtime matches ``payload.name``
against those bindings and materialises the ``ui`` template from the tool
result with a minimal JSON-path language (whole-value references only):

* a string value starting with ``$.`` references the tool result JSON
  (``$.a.b.0.c``); objects/arrays are inserted as-is, scalar types are kept;
* a string value starting with ``$$.`` is a literal starting with ``$.`` (one
  ``$`` is dropped);
* every other string is a literal.

``when`` is an optional path whose truthiness decides whether the binding
applies.  Nothing in this module raises to the caller of
``derive_binding_directive``: evaluation failures are logged as warnings and
yield ``None`` (no UI directive).  The materialised directive is handed back to
the turn runner, which feeds it through the existing ``handle_tool_ui`` chain
(normalisation, handlers, job/artifact/interaction persistence).
"""

from __future__ import annotations

import copy
import json
import logging
import re
from typing import Any

from app.movo_ui.protocol import TYPE_RE, get_ui_handler, normalize_directive

logger = logging.getLogger(__name__)

MAX_UI_BINDINGS = 50
MAX_UI_BINDING_BYTES = 64_000
MAX_PATH_LENGTH = 512
# Prototype-pollution sensitive path segments (validated at publish time too).
FORBIDDEN_PATH_SEGMENTS = frozenset({"__proto__", "constructor", "prototype"})
LIST_INDEX_RE = re.compile(r"^(?:0|[1-9][0-9]*)$")
_MAX_TEMPLATE_DEPTH = 100


class BindingError(ValueError):
    """A binding could not be evaluated (``reason`` is a stable short code)."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(detail or reason)
        self.reason = reason
        self.detail = detail or reason


# ---------------------------------------------------------------------------
# JSONPath-lite
# ---------------------------------------------------------------------------


def path_segments(ref: str) -> list[str]:
    """Split ``$.a.b.0`` into segments; reject malformed / forbidden paths."""
    if not isinstance(ref, str) or not ref.startswith("$.") or len(ref) > MAX_PATH_LENGTH:
        raise BindingError("invalid_path", "path must be a string starting with '$.'")
    body = ref[2:]
    if not body:
        raise BindingError("invalid_path", "path is empty")
    segments = body.split(".")
    for segment in segments:
        if not segment:
            raise BindingError("invalid_path", "path has an empty segment")
        if segment in FORBIDDEN_PATH_SEGMENTS:
            raise BindingError("forbidden_path_segment", f"forbidden path segment: {segment}")
    return segments


def _lookup(root: Any, segments: list[str]) -> Any:
    current = root
    for segment in segments:
        if isinstance(current, dict):
            if segment not in current:
                raise BindingError("path_missing", f"path segment not found: {segment}")
            current = current[segment]
        elif isinstance(current, list):
            if not LIST_INDEX_RE.match(segment):
                raise BindingError("path_missing", f"not a list index: {segment}")
            index = int(segment)
            if index >= len(current):
                raise BindingError("path_missing", f"list index out of range: {index}")
            current = current[index]
        else:
            raise BindingError("path_missing", f"path descends into a scalar at: {segment}")
    return current


def resolve_path(root: Any, ref: str) -> Any:
    """Resolve a ``$.`` path against the tool result; raises ``BindingError``."""
    return _lookup(root, path_segments(ref))


def _assert_safe_value(value: Any) -> None:
    """Reject forbidden object keys anywhere inside a materialised value."""
    stack: list[tuple[Any, int]] = [(value, 0)]
    while stack:
        current, depth = stack.pop()
        if depth > _MAX_TEMPLATE_DEPTH:
            raise BindingError("too_deep", "materialised ui is nested too deeply")
        if isinstance(current, dict):
            for key, inner in current.items():
                if str(key) in FORBIDDEN_PATH_SEGMENTS:
                    raise BindingError("forbidden_key", f"forbidden object key: {key}")
                stack.append((inner, depth + 1))
        elif isinstance(current, list):
            for inner in current:
                stack.append((inner, depth + 1))


def _render_template(value: Any, root: Any, depth: int = 0) -> Any:
    if depth > _MAX_TEMPLATE_DEPTH:
        raise BindingError("too_deep", "ui template is nested too deeply")
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, inner in value.items():
            if str(key) in FORBIDDEN_PATH_SEGMENTS:
                raise BindingError("forbidden_key", f"forbidden object key: {key}")
            out[key] = _render_template(inner, root, depth + 1)
        return out
    if isinstance(value, list):
        return [_render_template(item, root, depth + 1) for item in value]
    if isinstance(value, str):
        if value.startswith("$$."):
            return value[1:]
        if value.startswith("$."):
            return copy.deepcopy(resolve_path(root, value))
        return value
    return value


def render_ui(template: Any, root: Any) -> Any:
    """Materialise a ``ui`` template against the decoded tool result."""
    rendered = _render_template(template, root)
    _assert_safe_value(rendered)
    return rendered


# ---------------------------------------------------------------------------
# Tool result parsing / ``when``
# ---------------------------------------------------------------------------


def parse_tool_result(value: Any) -> Any:
    """Decoded tool result as JSON object/array, or ``None`` when not business JSON."""
    if isinstance(value, (dict, list)):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            parsed = json.loads(text)
        except (TypeError, ValueError):
            return None
        if isinstance(parsed, (dict, list)):
            return parsed
    return None


def _truthiness(value: Any) -> bool | None:
    """Truthiness used by ``when``: bool, non-empty string, non-zero number.

    Returns ``None`` for any other type (type mismatch → binding skipped).
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return len(value) > 0
    return None


def check_when(binding: dict[str, Any], root: Any) -> tuple[bool, str]:
    """Evaluate ``when``; returns ``(proceed, reason)``.

    ``reason`` is ``""`` when the binding proceeds (no ``when`` or truthy) or a
    short code describing why it was skipped.
    """
    when = binding.get("when") if isinstance(binding, dict) else None
    if when is None:
        return True, ""
    if not isinstance(when, str) or not when.startswith("$."):
        return False, "when_invalid"
    try:
        value = resolve_path(root, when)
    except BindingError as exc:
        reason = "when_missing" if exc.reason == "path_missing" else exc.reason
        return False, reason
    truthy = _truthiness(value)
    if truthy is None:
        return False, "when_type"
    if not truthy:
        return False, "when_false"
    return True, ""


# ---------------------------------------------------------------------------
# Agent config lookup
# ---------------------------------------------------------------------------


def agent_ui_bindings(agent: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The agent version's ``uiBindings`` (stored snake_case in the snapshot)."""
    if not isinstance(agent, dict):
        return []
    raw = agent.get("ui_bindings")
    if raw is None:
        raw = agent.get("uiBindings")
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, dict)]


def find_binding(agent: dict[str, Any] | None, tool_name: str) -> dict[str, Any] | None:
    name = str(tool_name or "").strip()
    if not name:
        return None
    for binding in agent_ui_bindings(agent):
        if str(binding.get("tool") or "").strip() == name:
            return binding
    return None


# ---------------------------------------------------------------------------
# Materialisation + validation
# ---------------------------------------------------------------------------


def materialize_directive(binding: dict[str, Any], root: Any) -> dict[str, Any]:
    """Render ``binding.ui`` into a directive object; raises ``BindingError``."""
    ui = binding.get("ui") if isinstance(binding, dict) else None
    if not isinstance(ui, dict):
        raise BindingError("ui_not_object", "binding.ui must be an object")
    rendered = render_ui(ui, root)
    if not isinstance(rendered, dict):
        raise BindingError("ui_not_object", "materialised ui must be an object")
    type_raw = rendered.get("type")
    if not isinstance(type_raw, str):
        raise BindingError("unknown_ui_type", "ui.type must be a string")
    type_name = type_raw.strip()
    if not TYPE_RE.match(type_name) or get_ui_handler(type_name) is None:
        raise BindingError("unknown_ui_type", f"ui.type has no registered handler: {type_name[:80]}")
    if normalize_directive(rendered) is None:
        raise BindingError("ui_invalid", "ui directive failed protocol validation")
    return rendered


def _warn(context: dict[str, Any], reason: str, message: str, detail: str = "") -> None:
    extra = {
        "event": "movo.ui.ui_binding_failed",
        "reason": reason,
        **{key: value for key, value in context.items() if value is not None},
    }
    if detail:
        extra["detail"] = detail[:500]
    logger.warning("movo.ui uiBindings: %s (%s)", message, reason, extra=extra)


def derive_binding_directive(
    agent: dict[str, Any] | None,
    tool_name: str,
    raw_value: Any,
    *,
    main_id: str = "",
    session_id: str = "",
    message_id: str = "",
    agent_key: str = "",
) -> dict[str, Any] | None:
    """Match a tool result against the agent's ``uiBindings``.

    Returns the materialised (un-normalised) directive object, or ``None``.
    Never raises.  No binding / non-JSON result stay silent; a matched binding
    that cannot be evaluated logs a warning (tool result handling is unchanged).
    """
    context = {
        "main_id": str(main_id or ""),
        "session_id": str(session_id or ""),
        "message_id": str(message_id or ""),
        "tool_name": str(tool_name or ""),
        "agent_key": str(agent_key or ""),
    }
    try:
        if not isinstance(raw_value, (dict, list)):
            # raw_tool_value already decoded JSON text; anything else is plain
            # text and cannot be addressed by a binding path.
            return None
        binding = find_binding(agent, tool_name)
        if binding is None:
            return None
        root = parse_tool_result(raw_value)
        if root is None:
            return None
        proceed, when_reason = check_when(binding, root)
        if not proceed:
            _warn(context, when_reason, "when check skipped the binding")
            return None
        try:
            return materialize_directive(binding, root)
        except BindingError as exc:
            _warn(context, exc.reason, "binding produced no directive", exc.detail)
            return None
    except Exception:  # pragma: no cover - defensive: never break the tool item
        logger.exception(
            "movo.ui uiBindings evaluation failed unexpectedly",
            extra={"event": "movo.ui.ui_binding_failed", "tool_name": str(tool_name or "")},
        )
        return None
