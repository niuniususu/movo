"""``movo.ui`` v2 protocol: unified envelope, validation and handler registry.

A tool result carries the directive inside ``__movo_ui`` (see t95-design §2).
``v`` defaults to 1 (legacy: ``open_form``/``job`` without version); normalized
directives are always version 2.  Unknown ``custom.*`` types never raise: they
are stored as generic payloads by the default handler.  Anything malformed is
rejected with a log line and ``None`` — callers must never break a turn.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

logger = logging.getLogger(__name__)

PROTOCOL_VERSION = 2
INLINE_DATA_LIMIT = 4096  # chars of compact JSON before a dataRef is required
MAX_DIRECTIVE_CHARS = 64_000  # envelope size limit (the directive minus `data`)
MAX_DATA_CHARS = 256 * 1024  # `data` size limit
DEFAULT_TTL_SECONDS = 1800
MIN_TTL_SECONDS, MAX_TTL_SECONDS = 5, 86400
PAYLOAD_TTL_SECONDS = 7 * 86400

# T-0096: editable HTML artifact directive limits.
MAX_ARTIFACT_HTML_CHARS = 250_000
MAX_ARTIFACT_TITLE_CHARS = 200
ARTIFACT_KIND_HTML = "html"

PAGE_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{1,47}$")
JOB_ID_RE = re.compile(r"^[A-Za-z0-9_.:\-]{4,128}$")
ARTIFACT_ID_RE = re.compile(r"^art_[0-9a-f]{16}$")
DIRECTIVE_ID_RE = re.compile(r"^[A-Za-z0-9_.:\-]{1,128}$")
# Business block id (movo_ui.blocks.BLOCK_ID_RE re-exports this pattern).
BLOCK_ID_RE = re.compile(r"^[A-Za-z0-9_-]{3,64}$")
# Standard types: open_form, job, artifact, block. Extension namespace: custom.<name>.
TYPE_RE = re.compile(r"^(open_form|job|artifact|block|custom\.[A-Za-z0-9_-][A-Za-z0-9_.-]{0,63})$")
CUSTOM_TYPE_PREFIX = "custom."
CUSTOM_TYPE_ANY = "custom.*"
BUILTIN_UI_TYPES = ("open_form", "job", "artifact", "block")


@dataclass
class UiContext:
    main_id: str
    user_id: str
    session_id: str
    message_id: str | None
    tool_call_id: str | None
    tool_name: str | None
    agent_key: str | None = None
    agent_version: int | None = None


UiHandler = Callable[[UiContext, dict[str, Any]], Awaitable["dict[str, Any] | None"]]


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def compact_json(value: Any) -> str:
    """Serialize like ``JSON.stringify`` (no whitespace, unicode preserved)."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def json_chars(value: Any) -> int | None:
    """Compact JSON length in characters, or ``None`` when not serializable."""
    try:
        return len(compact_json(value))
    except (TypeError, ValueError):
        return None


def clamp_ttl(value: Any, default: int = DEFAULT_TTL_SECONDS) -> int:
    """Coerce a TTL to an int inside [MIN_TTL_SECONDS, MAX_TTL_SECONDS]."""
    if isinstance(value, bool) or value is None:
        return default
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        return default
    return max(MIN_TTL_SECONDS, min(MAX_TTL_SECONDS, number))


def _reject(reason: str, *args: Any) -> None:
    logger.warning("movo.ui directive rejected: " + reason, *args)


# ---------------------------------------------------------------------------
# Parsing / normalization / public view
# ---------------------------------------------------------------------------


def extract_directive(tool_result: Any) -> dict[str, Any] | None:
    """Find ``__movo_ui`` in a decoded tool value (dict, JSON string or list)."""
    if tool_result is None:
        return None
    if isinstance(tool_result, dict):
        raw = tool_result.get("__movo_ui")
        if isinstance(raw, dict):
            return dict(raw)
        if isinstance(raw, str):
            try:
                parsed = json.loads(raw)
            except (TypeError, ValueError):
                return None
            return parsed if isinstance(parsed, dict) else None
        return None
    if isinstance(tool_result, (list, tuple)):
        for item in tool_result:
            found = extract_directive(item)
            if found is not None:
                return found
        return None
    if isinstance(tool_result, str):
        text = tool_result.strip()
        if not text:
            return None
        try:
            parsed: Any = json.loads(text)
        except (TypeError, ValueError):
            parsed = None
        if isinstance(parsed, str):
            return extract_directive(parsed)
        if isinstance(parsed, (dict, list)):
            return extract_directive(parsed)
        # Tolerate a JSON object embedded in surrounding log text.
        start, end = text.find("{"), text.rfind("}")
        if 0 <= start < end:
            try:
                embedded = json.loads(text[start:end + 1])
            except (TypeError, ValueError):
                return None
            if isinstance(embedded, dict):
                return extract_directive(embedded)
        return None
    return None


def normalize_directive(raw: Any) -> dict[str, Any] | None:
    """Return a validated v2 directive, or ``None`` (with a log) when invalid.

    Never raises.  v1 directives (no ``v``) are upgraded to v2.  TTL values are
    clamped into range; the envelope (directive without ``data``) must fit in
    ``MAX_DIRECTIVE_CHARS`` and ``data`` in ``MAX_DATA_CHARS``.
    """
    try:
        return _normalize_directive(raw)
    except Exception as exc:  # pragma: no cover - defensive
        _reject("unexpected error: %s", exc)
        return None


def _normalize_directive(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        _reject("directive is not an object")
        return None
    version_raw = raw.get("v", 1)
    try:
        version = int(1 if version_raw is None else version_raw)
    except (TypeError, ValueError):
        _reject("invalid version")
        return None
    if version not in (1, PROTOCOL_VERSION):
        _reject("unsupported version %s", version)
        return None
    type_name = str(raw.get("type") or "").strip()
    if not TYPE_RE.match(type_name):
        _reject("unknown type %r", type_name[:80])
        return None

    out: dict[str, Any] = {"v": PROTOCOL_VERSION, "type": type_name}
    raw_id = raw.get("id")
    if isinstance(raw_id, str) and DIRECTIVE_ID_RE.match(raw_id.strip()):
        out["id"] = raw_id.strip()
    title = raw.get("title")
    if title is None:
        title = raw.get("pageTitle")
    if title is not None:
        out["title"] = str(title).strip()[:200]
    if raw.get("ttlSeconds") is not None:
        out["ttlSeconds"] = clamp_ttl(raw.get("ttlSeconds"))

    if type_name == "open_form":
        page_id = str(raw.get("pageId") or "").strip()
        if not PAGE_ID_RE.match(page_id):
            _reject("invalid pageId %r", page_id[:80])
            return None
        out["pageId"] = page_id
        data = raw.get("data")
        if data is None:
            data = {}
        data_chars = json_chars(data)
        if data_chars is None or data_chars > MAX_DATA_CHARS:
            _reject("open_form data missing or too large")
            return None
        out["data"] = data
    elif type_name == "job":
        job_id = str(raw.get("jobId") or "").strip()
        if not JOB_ID_RE.match(job_id):
            _reject("invalid jobId %r", job_id[:80])
            return None
        out["jobId"] = job_id
        token = raw.get("pushToken")
        if isinstance(token, str) and token.strip():
            out["pushToken"] = token.strip()
    elif type_name == "artifact":
        # T-0096 §1: editable HTML artifact. data.html is required and bounded;
        # html never leaves the server except through the artifact REST API.
        kind = str(raw.get("kind") or ARTIFACT_KIND_HTML).strip().lower()
        if kind != ARTIFACT_KIND_HTML:
            _reject("unsupported artifact kind %r", kind[:40])
            return None
        out["kind"] = kind
        artifact_id = raw.get("artifactId")
        if artifact_id is not None:
            if not isinstance(artifact_id, str) or not ARTIFACT_ID_RE.match(artifact_id.strip()):
                _reject("invalid artifactId %r", str(artifact_id)[:80])
                return None
            out["artifactId"] = artifact_id.strip()
        data = raw.get("data")
        if not isinstance(data, dict):
            _reject("artifact data must be an object with html")
            return None
        html = data.get("html")
        if not isinstance(html, str) or not html.strip() or len(html) > MAX_ARTIFACT_HTML_CHARS:
            _reject("artifact data.html missing or out of range (1..%s chars)", MAX_ARTIFACT_HTML_CHARS)
            return None
        data_chars = json_chars(data)
        if data_chars is None or data_chars > MAX_DATA_CHARS:
            _reject("artifact data too large")
            return None
        clean_data: dict[str, Any] = {"html": html}
        summary = data.get("summary")
        if summary is not None:
            clean_data["summary"] = str(summary).strip()[:2000]
        out["data"] = clean_data
        title_text = str(raw.get("title") or "").strip()[:MAX_ARTIFACT_TITLE_CHARS]
        out["title"] = title_text or "未命名文档"
    elif type_name == "block":
        # Business block protocol v1: the directive is only a pointer. The block
        # (payload/meta/actions/state) is stored in movo_ui_blocks and fetched by
        # the browser through GET /api/movo-ui/blocks/{blockId}; the handler adds
        # blockType/seq/state/version after loading and ownership checks.
        block_id = raw.get("blockId")
        if not isinstance(block_id, str) or not BLOCK_ID_RE.match(block_id.strip()):
            _reject("invalid blockId %r", str(block_id)[:80])
            return None
        out["blockId"] = block_id.strip()
    else:
        # custom.*: keep the payload bounded; scalar / small fields stay visible
        # to the generic public view (data itself is always stored in a payload).
        if "data" in raw:
            data = raw.get("data")
            data_chars = json_chars(data)
            if data_chars is None or data_chars > MAX_DATA_CHARS:
                _reject("custom.%s data is not JSON or too large", type_name)
                return None
            out["data"] = data
        for key, value in raw.items():
            name = str(key)
            if name in {"v", "type", "id", "title", "ttlSeconds", "data", "pushToken"} or name.startswith("_"):
                continue
            if isinstance(value, (str, int, float, bool)) or value is None:
                if isinstance(value, str) and (value.startswith("data:") or value.startswith("javascript:")):
                    continue
                out[name] = value[:1024] if isinstance(value, str) else value

    envelope = {key: value for key, value in out.items() if key != "data"}
    envelope_chars = json_chars(envelope)
    if envelope_chars is None or envelope_chars > MAX_DIRECTIVE_CHARS:
        _reject("envelope too large")
        return None
    return out


# Keys that must never reach the browser in a public directive.
_PUBLIC_DROP_KEYS = frozenset({
    "data", "payload", "pushToken", "push_token", "pushTokenHash", "push_token_hash", "schema",
})


def public_directive(raw: Any) -> dict[str, Any]:
    """Safe browser view: never carries ``data``/``dataRef`` or ``pushToken``.

    Only scalar fields and small containers survive; this is what gets written
    to the tool event's ``payload.ui`` (after the type handler adds server-side
    fields such as ``interactionId``/``status``/``expiresAt``).
    """
    if not isinstance(raw, dict):
        return {}
    type_name = str(raw.get("type") or "")
    out: dict[str, Any] = {"v": PROTOCOL_VERSION}
    if type_name:
        out["type"] = type_name
    for key, value in raw.items():
        name = str(key)
        if name in {"v", "type"} or name in _PUBLIC_DROP_KEYS or name.startswith("_"):
            continue
        if name == "dataRef" and type_name == "open_form":
            # open_form data is only reachable through GET /api/interactions/{id}.
            continue
        if isinstance(value, str):
            if value.startswith("data:") or value.startswith("javascript:"):
                continue
            out[name] = value
        elif isinstance(value, (int, float, bool)) or value is None:
            out[name] = value
        elif isinstance(value, (list, dict)):
            size = json_chars(value)
            if size is not None and size <= 1024:
                out[name] = value
    return out


# ---------------------------------------------------------------------------
# Type registry
# ---------------------------------------------------------------------------

_UI_HANDLERS: dict[str, UiHandler] = {}


def register_ui_type(type_name: str, handler: UiHandler) -> None:
    """Register the handler for a directive type (builtin or ``custom.*``)."""
    name = str(type_name or "").strip()
    if not TYPE_RE.match(name):
        raise ValueError(f"invalid movo.ui type: {type_name!r}")
    if not callable(handler):
        raise TypeError("ui handler must be callable")
    _UI_HANDLERS[name] = handler


def get_ui_handler(type_name: str) -> UiHandler | None:
    """Handler for a type; unknown ``custom.*`` falls back to the generic one."""
    name = str(type_name or "").strip()
    handler = _UI_HANDLERS.get(name)
    if handler is not None:
        return handler
    if name.startswith(CUSTOM_TYPE_PREFIX):
        return _default_handler
    return None


def list_ui_types() -> list[str]:
    """Concrete registered directive types (extension namespace is implicit)."""
    return sorted(name for name in _UI_HANDLERS if not name.startswith(CUSTOM_TYPE_PREFIX))


def protocol_info() -> dict[str, Any]:
    """Manifest ``protocol`` block."""
    return {
        "version": PROTOCOL_VERSION,
        "types": [*list_ui_types(), CUSTOM_TYPE_ANY],
        "limits": {
            "maxDirectiveChars": MAX_DIRECTIVE_CHARS,
            "maxDataChars": MAX_DATA_CHARS,
            "inlineDataLimit": INLINE_DATA_LIMIT,
            "defaultTtlSeconds": DEFAULT_TTL_SECONDS,
            "minTtlSeconds": MIN_TTL_SECONDS,
            "maxTtlSeconds": MAX_TTL_SECONDS,
        },
    }


# ---------------------------------------------------------------------------
# Builtin handlers (lazy imports keep protocol.py free of cycles)
# ---------------------------------------------------------------------------


async def _handle_open_form(ctx: UiContext, directive: dict[str, Any]) -> dict[str, Any] | None:
    from app.movo_ui.service import handle_open_form

    return await handle_open_form(ctx, directive)


async def _handle_job(ctx: UiContext, directive: dict[str, Any]) -> dict[str, Any] | None:
    from app.movo_ui.jobs import register_job

    return await register_job(ctx, directive)


async def _handle_artifact(ctx: UiContext, directive: dict[str, Any]) -> dict[str, Any] | None:
    from app.movo_ui.service import handle_artifact_directive

    return await handle_artifact_directive(ctx, directive)


async def _handle_block(ctx: UiContext, directive: dict[str, Any]) -> dict[str, Any] | None:
    from app.movo_ui.blocks import handle_block_directive

    return await handle_block_directive(ctx, directive)


async def _default_handler(ctx: UiContext, directive: dict[str, Any]) -> dict[str, Any] | None:
    from app.movo_ui.service import handle_custom_directive

    return await handle_custom_directive(ctx, directive)


register_ui_type("open_form", _handle_open_form)
register_ui_type("job", _handle_job)
register_ui_type("artifact", _handle_artifact)
register_ui_type("block", _handle_block)
