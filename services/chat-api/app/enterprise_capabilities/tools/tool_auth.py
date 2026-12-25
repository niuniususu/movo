"""Per-turn pass-through credentials supplied by the calling application.

An external application sends ``toolAuth`` with the chat request. The values
are kept in the turn context (server-only: never copied into the model
messages, the kernel turn context, tool results or logs) and are bound to the
outbound HTTP / MCP tool calls of that turn only. They are scrubbed when the
turn finishes.

Accepted shapes (keys are a tool's ``config.authKey``, its external tool id or
its compiled tool name)::

    "toolAuth": {
      "crm": {"headers": {"Authorization": "Bearer ...", "X-API-Key": "..."}},
      "erp": {"type": "bearer", "token": "..."},
      "oa":  {"type": "api_key", "header": "X-API-Key", "token": "..."},
      "crm2": "Bearer ..."          # shorthand for the Authorization header
    }
"""
from __future__ import annotations

from typing import Any

MAX_ENTRIES = 32
MAX_VALUE_LENGTH = 8192

_RESERVED_HEADER_PREFIXES = ("x-movo-", "x-askai-")
_FORBIDDEN_HEADERS = frozenset({"host", "content-length", "transfer-encoding", "connection"})


def _is_allowed_header(name: str) -> bool:
    lowered = name.lower()
    if not name or len(name) > 128:
        return False
    if lowered in _FORBIDDEN_HEADERS or lowered.startswith(_RESERVED_HEADER_PREFIXES):
        return False
    return True


def normalize_tool_auth(raw: Any) -> dict[str, dict[str, dict[str, str]]]:
    """Validate and normalize an untrusted ``toolAuth`` payload.

    Unknown / malformed entries are dropped. Platform identity headers
    (``X-MOVO-*`` / ``X-AskAI-*``) can never be supplied by a caller.
    """
    if not isinstance(raw, dict):
        return {}
    out: dict[str, dict[str, dict[str, str]]] = {}
    for key, value in list(raw.items())[:MAX_ENTRIES]:
        name = str(key or "").strip()
        if not name or len(name) > 200:
            continue
        headers: dict[str, str] = {}
        if isinstance(value, str) and value.strip():
            headers = {"Authorization": value.strip()}
        elif isinstance(value, dict):
            raw_headers = value.get("headers")
            if isinstance(raw_headers, dict):
                for hk, hv in list(raw_headers.items())[:32]:
                    headers[str(hk).strip()] = "" if hv is None else str(hv)
            elif value.get("token"):
                token = str(value.get("token") or "").strip()
                if token:
                    if str(value.get("type") or "bearer").strip().lower() == "api_key":
                        header_name = str(value.get("header") or "X-API-Key").strip() or "X-API-Key"
                        headers[header_name] = token
                    else:
                        headers["Authorization"] = "Bearer " + token
        clean = {
            hk: hv for hk, hv in headers.items()
            if _is_allowed_header(hk) and hv and len(hv) <= MAX_VALUE_LENGTH
        }
        if clean:
            out[name] = {"headers": clean}
    return out


def resolve_tool_auth_headers(
    turn_context: dict[str, Any] | None,
    *,
    tool_name: str = "",
    external_tool_id: str = "",
    capability_ref: str = "",
    auth_key: str = "",
) -> dict[str, str]:
    """Return the caller-supplied headers bound to this tool, if any."""
    raw = (turn_context or {}).get("tool_auth")
    if not isinstance(raw, dict) or not raw:
        return {}
    candidates = (auth_key, external_tool_id, tool_name, capability_ref)
    for candidate in candidates:
        key = str(candidate or "").strip()
        if not key or key not in raw:
            continue
        entry = raw.get(key)
        headers = entry.get("headers") if isinstance(entry, dict) else None
        if isinstance(headers, dict) and headers:
            return {
                str(hk): str(hv) for hk, hv in headers.items()
                if _is_allowed_header(str(hk)) and str(hv)
            }
    return {}
