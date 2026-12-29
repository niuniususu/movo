"""Normalized event API v1 + public business-agent info.

``POST /api/v1/chat/stream`` reuses the existing v3 chat pipeline
(``dsh_chat._start_chat_completions`` -> ``DshChatService.stream``) and projects
its NDJSON v3 UI events into a small, stable set of domain events (NDJSON, one
JSON object per line).  The raw v3 endpoints stay untouched.

The projection rules are documented in ``sdk/README.md`` and locked by
``events_v1_selftest.py``.
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any, AsyncIterator

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import Field

from app.api.endpoints.auth import _resolve_session_user
from app.api.endpoints.dsh_chat import (
    ChatRequest,
    _accepted_user_message_id,
    _start_chat_completions,
)
from app.business_agents import load_published_agent, routing_candidates, routing_metadata
from app.core.tenant import resolve_main_id

logger = logging.getLogger(__name__)

router = APIRouter(tags=["events-v1"])

EVENT_PROTOCOL_VERSION = 1
NDJSON_MEDIA_TYPE = "application/x-ndjson"
TERMINAL_EVENT_TYPES = frozenset({"run.completed", "run.cancelled", "run.failed"})
# Forward-compatible aliases: the current v3 projector drops native approval
# events and questions are polled separately, but if either ever reaches the
# stream it is still surfaced as a stable v1 domain event.
APPROVAL_V3_TYPES = frozenset({"approval.required", "approval.requested", "tool.approval.requested"})
QUESTION_V3_TYPES = frozenset({"question.asked", "question.requested"})
RESERVED_EVENT_KEYS = frozenset({"v", "seq", "ts", "type"})
HTTP_ERROR_CODES = {
    400: "bad_request",
    401: "unauthorized",
    402: "quota_exceeded",
    403: "forbidden",
    404: "not_found",
    409: "conflict",
    422: "validation_failed",
    429: "rate_limited",
    500: "internal_error",
    502: "bad_gateway",
    503: "service_unavailable",
    504: "gateway_timeout",
}
BUSINESS_AGENT_NOT_FOUND = {
    "code": "business_agent_not_found",
    "message": "业务 Agent 不存在、已停用或尚未发布",
}


def _now_ms() -> int:
    return int(time.time() * 1000)


def _ts(value: Any) -> int:
    """Epoch milliseconds from a v3 event, falling back to the current time."""
    if isinstance(value, bool):
        return _now_ms()
    if isinstance(value, (int, float)) and value > 0:
        return int(value)
    return _now_ms()


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _artifact_marker(artifact: dict[str, Any]) -> str:
    for key in ("object_path", "url", "id", "filename", "title"):
        value = artifact.get(key)
        if isinstance(value, str) and value.strip():
            return f"{key}:{value.strip()}"
    return json.dumps(artifact, ensure_ascii=False, sort_keys=True, default=str)[:500]


class V1EventNormalizer:
    """Map v3 UI projection events to normalized v1 domain events.

    One instance belongs to exactly one response stream.  ``seq`` starts at 1
    and increases by one for every emitted v1 event.  The first terminal event
    closes the stream: any later v3 event is ignored, so a v1 stream carries at
    most one terminal event.
    """

    def __init__(self) -> None:
        self._seq = 0
        self._terminal_emitted = False
        self._message: list[str] = []
        self._tools: dict[str, dict[str, Any]] = {}
        self._artifacts: set[str] = set()

    @property
    def terminal_emitted(self) -> bool:
        return self._terminal_emitted

    def _emit(self, event_type: str, fields: dict[str, Any] | None = None, *, ts: Any = None) -> dict[str, Any]:
        self._seq += 1
        event: dict[str, Any] = {
            "v": EVENT_PROTOCOL_VERSION,
            "seq": self._seq,
            "ts": _ts(ts),
            "type": event_type,
        }
        if fields:
            event.update(fields)
        if event_type in TERMINAL_EVENT_TYPES:
            self._terminal_emitted = True
        return event

    def fail(self, error: dict[str, Any], *, reason: str | None = None, ts: Any = None) -> dict[str, Any]:
        """Emit the single terminal ``run.failed`` event for an error."""
        code = str(error.get("code") or "run_failed")
        return self._emit("run.failed", {"reason": reason or code, "error": error}, ts=ts)

    def _emit_artifact(self, artifact: dict[str, Any], *, ts: Any) -> dict[str, Any] | None:
        if not artifact:
            return None
        marker = _artifact_marker(artifact)
        if marker in self._artifacts:
            return None
        self._artifacts.add(marker)
        return self._emit("artifact.created", {"artifact": artifact}, ts=ts)

    def push(self, event: dict[str, Any]) -> list[dict[str, Any]]:
        """Normalize one v3 event into zero or more v1 events."""
        if self._terminal_emitted or not isinstance(event, dict):
            return []
        event_type = _text(event.get("type"))
        raw_payload = event.get("payload")
        payload: dict[str, Any] = dict(raw_payload) if isinstance(raw_payload, dict) else {}
        item_kind = _text(event.get("item_kind"))
        item_id = _text(event.get("item_id"))
        ts = event.get("ts")
        out: list[dict[str, Any]] = []

        if event_type == "item.delta":
            text = _text(payload.get("text"))
            if item_kind == "final_answer" and text:
                self._message.append(text)
                out.append(self._emit("message.delta", {"text": text}, ts=ts))
        elif event_type == "item.completed" and item_kind in {"final_answer", "commentary"}:
            # final_answer closes the answer; commentary closes a provisional
            # answer that was retracted because the turn continues with tools.
            full = _text(payload.get("text")) or "".join(self._message)
            self._message.clear()
            if full:
                out.append(self._emit("message.done", {"text": full}, ts=ts))
        elif event_type == "item.started" and item_kind == "tool":
            call_id = _text(payload.get("callId")) or item_id
            if call_id:
                name = _text(payload.get("name")) or "tool"
                display_name = _text(payload.get("display_name")) or name
                tool_input = payload.get("args") if isinstance(payload.get("args"), dict) else {}
                self._tools[call_id] = {"name": name, "displayName": display_name, "input": tool_input}
                out.append(self._emit(
                    "tool.call",
                    {
                        "callId": call_id,
                        "name": name,
                        "displayName": display_name,
                        "status": "started",
                        "input": tool_input,
                    },
                    ts=ts,
                ))
        elif event_type in {"item.completed", "item.failed"} and item_kind == "tool":
            call_id = _text(payload.get("callId")) or item_id
            started = self._tools.pop(call_id, {})
            name = _text(payload.get("name")) or str(started.get("name") or "tool")
            display_name = _text(payload.get("display_name")) or str(started.get("displayName") or name)
            tool_input = payload.get("args") if isinstance(payload.get("args"), dict) else started.get("input") or {}
            ok = bool(payload.get("ok")) if "ok" in payload else event_type == "item.completed"
            fields: dict[str, Any] = {
                "callId": call_id,
                "name": name,
                "displayName": display_name,
                "status": "completed",
                "input": tool_input,
                "ok": ok,
            }
            if ok:
                summary = payload.get("result_summary")
                fields["output"] = summary if summary is not None else None
            else:
                message = _text(payload.get("error")) or "Tool call failed"
                fields["output"] = message
                fields["error"] = {
                    "code": _text(payload.get("code")) or "tool_failed",
                    "message": message,
                }
            if call_id:
                out.append(self._emit("tool.call", fields, ts=ts))
            for artifact in list(payload.get("artifacts") or []):
                if isinstance(artifact, dict):
                    emitted = self._emit_artifact(dict(artifact), ts=ts)
                    if emitted is not None:
                        out.append(emitted)
        elif event_type == "item.completed" and item_kind == "artifact":
            emitted = self._emit_artifact(dict(payload), ts=ts)
            if emitted is not None:
                out.append(emitted)
        elif event_type in APPROVAL_V3_TYPES or (
            event_type in {"item.started", "item.updated"} and item_kind == "approval"
        ):
            fields = {key: value for key, value in payload.items() if key not in RESERVED_EVENT_KEYS}
            out.append(self._emit("approval.required", fields, ts=ts))
        elif event_type in QUESTION_V3_TYPES or (
            event_type in {"item.started", "item.updated"} and item_kind == "question"
        ):
            fields = {key: value for key, value in payload.items() if key not in RESERVED_EVENT_KEYS}
            out.append(self._emit("question.asked", fields, ts=ts))
        elif event_type == "run.completed":
            out.append(self._emit("run.completed", {"reason": _text(payload.get("reason")) or "completed"}, ts=ts))
        elif event_type == "run.cancelled":
            out.append(self._emit("run.cancelled", {"reason": _text(payload.get("reason")) or "cancelled"}, ts=ts))
        elif event_type == "run.failed":
            error: dict[str, Any] = {
                "code": _text(payload.get("code")) or "dsh_run_failed",
                "message": _text(payload.get("message")) or "DSH run failed",
            }
            if "retryable" in payload:
                error["retryable"] = bool(payload.get("retryable"))
            out.append(self._emit(
                "run.failed",
                {"reason": _text(payload.get("reason")) or "error", "error": error},
                ts=ts,
            ))
        elif event_type == "session.access.revoked":
            # v3 emits this terminal line without a payload wrapper.
            reason = _text(event.get("reason")) or _text(payload.get("reason")) or "participant_removed"
            out.append(self._emit(
                "run.failed",
                {
                    "reason": reason,
                    "error": {"code": "session_access_revoked", "message": "Session access was revoked"},
                },
                ts=ts,
            ))
        return out


class V1ChatRequest(ChatRequest):
    """v3 ChatRequest plus the v1 ``conversationId`` convenience field."""

    conversation_id: str | None = Field(default=None, alias="conversationId", max_length=128)


def error_from_http_exception(exc: HTTPException) -> dict[str, Any]:
    """Stable error object for a request-level failure raised by the chat pipeline."""
    status = int(exc.status_code)
    detail = exc.detail
    if isinstance(detail, dict):
        code = str(detail.get("code") or HTTP_ERROR_CODES.get(status, f"http_{status}"))
        message = str(detail.get("message") or detail.get("detail") or code)
        extra = {key: value for key, value in detail.items() if key not in {"code", "message", "detail"}}
    else:
        code = HTTP_ERROR_CODES.get(status, f"http_{status}")
        message = str(detail or code)
        extra = {}
    return {"code": code, "message": message, "status": status, **extra}


def _ndjson(event: dict[str, Any]) -> str:
    return json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n"


async def _single_event(event: dict[str, Any]) -> AsyncIterator[str]:
    yield _ndjson(event)


def _v1_headers(upstream: StreamingResponse | None = None) -> dict[str, str]:
    headers = {
        "Cache-Control": "no-cache, no-transform",
        "X-Accel-Buffering": "no",
        "X-Event-Protocol": str(EVENT_PROTOCOL_VERSION),
    }
    if upstream is not None:
        forwarded = (
            ("X-Session-Id", "X-Conversation-Id"),
            ("X-Session-Id", "X-Session-Id"),
            ("X-Message-Id", "X-Message-Id"),
            ("X-User-Message-Id", "X-User-Message-Id"),
            ("X-Chat-Heartbeat-Seconds", "X-Chat-Heartbeat-Seconds"),
        )
        for source, target in forwarded:
            value = upstream.headers.get(source)
            if value:
                headers[target] = value
    return headers


def _ndjson_response(events: AsyncIterator[str], *, upstream: StreamingResponse | None = None) -> StreamingResponse:
    return StreamingResponse(
        events,
        media_type=NDJSON_MEDIA_TYPE,
        headers=_v1_headers(upstream),
    )


async def _normalized_stream(upstream: StreamingResponse) -> AsyncIterator[str]:
    """Consume the v3 NDJSON body and yield v1 NDJSON lines."""
    normalizer = V1EventNormalizer()
    body_iterator = upstream.body_iterator
    buffer = ""

    def handle_line(line: str) -> list[dict[str, Any]]:
        line = line.strip()
        if not line:
            return []
        try:
            raw = json.loads(line)
        except ValueError:
            raise _UpstreamProtocolError() from None
        if not isinstance(raw, dict):
            raise _UpstreamProtocolError()
        return normalizer.push(raw)

    try:
        async for chunk in body_iterator:
            if isinstance(chunk, (bytes, bytearray)):
                buffer += bytes(chunk).decode("utf-8", "replace")
            else:
                buffer += str(chunk)
            while "\n" in buffer:
                line, buffer = buffer.split("\n", 1)
                if not line.strip():
                    # Forward the upstream heartbeat as a blank NDJSON line so
                    # proxies keep long tool-running turns alive. Clients skip it.
                    yield "\n"
                    continue
                try:
                    events = handle_line(line)
                except _UpstreamProtocolError:
                    logger.warning("events_v1: upstream emitted a malformed NDJSON line")
                    yield _ndjson(normalizer.fail(
                        {
                            "code": "upstream_protocol_error",
                            "message": "The upstream chat stream emitted a malformed event",
                            "retryable": False,
                        },
                        reason="upstream_protocol_error",
                    ))
                    return
                for event in events:
                    yield _ndjson(event)
        if buffer.strip():
            try:
                events = handle_line(buffer)
            except _UpstreamProtocolError:
                events = []
                logger.warning("events_v1: upstream ended with a malformed partial line")
                yield _ndjson(normalizer.fail(
                    {
                        "code": "upstream_protocol_error",
                        "message": "The upstream chat stream emitted a malformed event",
                        "retryable": False,
                    },
                    reason="upstream_protocol_error",
                ))
                return
            for event in events:
                yield _ndjson(event)
        if not normalizer.terminal_emitted:
            yield _ndjson(normalizer.fail(
                {
                    "code": "stream_interrupted",
                    "message": "The stream ended before a terminal run event",
                    "retryable": True,
                },
                reason="stream_interrupted",
            ))
    finally:
        # Closing our generator must close the v3 generator as well, so its
        # live-stream detach/cleanup runs immediately on client disconnect.
        aclose = getattr(body_iterator, "aclose", None)
        if aclose is not None:
            try:
                await aclose()
            except Exception:  # pragma: no cover - best-effort cleanup
                pass


class _UpstreamProtocolError(Exception):
    pass


@router.post("/v1/chat/stream")
async def chat_stream_v1(
    request: V1ChatRequest,
    authorization: str | None = Header(default=None),
    x_user_message_id: str | None = Header(default=None),
):
    """Run one chat turn and stream normalized v1 domain events (NDJSON).

    Authentication failures (HTTP 401) and request-shape validation errors
    (HTTP 422) stay plain HTTP errors.  Every failure raised once the request
    is authenticated is reported as a single ``run.failed`` NDJSON event on an
    HTTP 200 stream, so SDK consumers only need one terminal-event path.
    """
    conversation_id = (request.conversation_id or "").strip()
    if conversation_id:
        output_spec = dict(request.output_spec or {})
        output_spec["session_id"] = conversation_id
        output_spec.pop("task_id", None)
        request.output_spec = output_spec
    try:
        upstream = await _start_chat_completions(
            request,
            authorization,
            user_message_id=_accepted_user_message_id(x_user_message_id),
        )
    except HTTPException as exc:
        if exc.status_code == 401:
            raise
        event = V1EventNormalizer().fail(error_from_http_exception(exc))
        return _ndjson_response(_single_event(event))
    except Exception:
        logger.exception("events_v1: failed to start a chat turn")
        event = V1EventNormalizer().fail(
            {
                "code": "internal_error",
                "message": "Internal server error",
                "status": 500,
                "retryable": True,
            },
            reason="internal_error",
        )
        return _ndjson_response(_single_event(event))
    return _ndjson_response(_normalized_stream(upstream), upstream=upstream)


MAX_CATALOG_EXAMPLE_PROMPTS = 6


def _presentation_sources(agent: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Public presentation dicts on the snapshot: entry.presentation, then top-level."""
    entry = agent.get("entry") if isinstance(agent.get("entry"), dict) else {}
    entry_presentation = entry.get("presentation") if isinstance(entry.get("presentation"), dict) else {}
    top_presentation = agent.get("presentation") if isinstance(agent.get("presentation"), dict) else {}
    return entry_presentation, top_presentation


def _presentation_text(agent: dict[str, Any], key: str) -> str:
    for source in _presentation_sources(agent):
        value = source.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _clean_prompt_list(values: Any) -> list[str]:
    if not isinstance(values, list):
        return []
    return [item.strip() for item in values if isinstance(item, str) and item.strip()]


def _catalog_example_prompts(agent: dict[str, Any], meta: dict[str, Any]) -> list[str]:
    prompts: list[str] = []
    for source in _presentation_sources(agent):
        prompts = _clean_prompt_list(source.get("examplePrompts"))
        if prompts:
            break
    if not prompts:
        prompts = _clean_prompt_list(meta.get("examples"))
    unique: list[str] = []
    for prompt in prompts:
        if prompt not in unique:
            unique.append(prompt)
    return unique[:MAX_CATALOG_EXAMPLE_PROMPTS]


def _public_agent(agent: dict[str, Any]) -> dict[str, Any]:
    entry = agent.get("entry")
    cards = agent.get("cards")
    return {
        "key": str(agent.get("key") or ""),
        "name": str(agent.get("name") or ""),
        "description": str(agent.get("description") or ""),
        "icon": str(agent.get("icon") or ""),
        "themeId": str(agent.get("theme_id") or ""),
        "entry": dict(entry) if isinstance(entry, dict) else {},
        "cards": [dict(card) for card in cards if isinstance(card, dict)] if isinstance(cards, list) else [],
        "status": "active",
    }


@router.get("/business-agents")
async def public_business_agent_catalog(
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    """Routing-enabled business agents + prepared capability entries.

    This is the data behind the new-conversation capability launcher: it only
    exposes public presentation fields (no instructions, models, tools or
    knowledge scope) and only agents explicitly opted into default-chat
    routing. Clicking an entry starts a normal agent-bound turn.
    """
    resolved = await _resolve_session_user(authorization if isinstance(authorization, str) else None)
    tenant_id = resolve_main_id(resolved["main_id"])
    agents: list[dict[str, Any]] = []
    for candidate in await routing_candidates(tenant_id):
        agent = candidate["agent"]
        meta = candidate["meta"]
        capabilities = [
            {
                "title": str(item.get("title") or "").strip() or str(item.get("prompt") or "")[:24],
                "description": str(item.get("description") or "").strip(),
                "prompt": str(item.get("prompt") or "").strip(),
            }
            for item in meta["capabilities"]
        ]
        if not capabilities:
            capabilities = [
                {"title": example[:24], "description": "", "prompt": example}
                for example in meta["examples"][:4]
            ]
        if not capabilities:
            continue
        entry = agent.get("entry") if isinstance(agent.get("entry"), dict) else {}
        agents.append({
            "key": str(agent.get("key") or ""),
            "name": str(agent.get("name") or ""),
            "description": str(agent.get("description") or ""),
            "icon": str(agent.get("icon") or ""),
            "welcome": str(entry.get("welcome") or ""),
            "avatar": _presentation_text(agent, "avatar"),
            "profession": _presentation_text(agent, "profession"),
            "displayName": _presentation_text(agent, "displayName") or str(agent.get("name") or ""),
            "displayDescription": _presentation_text(agent, "displayDescription") or str(agent.get("description") or ""),
            "examplePrompts": _catalog_example_prompts(agent, meta),
            "capabilities": capabilities[:6],
        })
    return {"agents": agents}


@router.get("/business-agents/{key}")
async def public_business_agent(
    key: str,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    """User-facing read of the currently published (active) business agent.

    Only public presentation fields are returned; instructions, model, tool
    allowlist and knowledge scope stay server-side.  Unknown, draft, disabled
    and unpublished keys are all reported as 404.
    """
    resolved = await _resolve_session_user(authorization if isinstance(authorization, str) else None)
    tenant_id = resolve_main_id(resolved["main_id"])
    agent = await load_published_agent(tenant_id, key)
    if agent is None:
        raise HTTPException(status_code=404, detail=BUSINESS_AGENT_NOT_FOUND)
    return _public_agent(agent)
