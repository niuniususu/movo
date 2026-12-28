"""Shared chat-LLM call and JSON extraction helpers for generic base agents."""
from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any

from app.infrastructure.request_context import reset_request_context, set_request_context
from app.llm.configured_models import (
    get_default_model_config,
    get_model_config,
    reset_configured_model_context,
    set_configured_model_context,
)

if TYPE_CHECKING:
    from app.enterprise_capabilities.runtime.contracts import CapabilityExecutionContext

_FENCE = chr(96) * 3


class ModelUnavailable(RuntimeError):
    pass


class ModelRequestFailed(RuntimeError):
    pass


class ModelInvalidJSON(ValueError):
    pass


async def _resolve_model_config(context: Any) -> dict[str, Any] | None:
    model_instance_id = str(getattr(context, "model_instance_id", "") or "")
    model_config = await get_model_config(model_instance_id, context.tenant_id) if model_instance_id else None
    if not isinstance(model_config, dict) or not model_config:
        model_config = await get_default_model_config(context.tenant_id)
    return model_config if isinstance(model_config, dict) and model_config else None


async def call_llm(messages: list[Any], context: Any, llm: Any | None = None) -> Any:
    if llm is not None:
        return await llm.ainvoke(messages)
    try:
        config = await _resolve_model_config(context)
    except Exception as exc:  # noqa: BLE001
        raise ModelUnavailable(str(exc)) from exc
    if not isinstance(config, dict) or not config:
        raise ModelUnavailable("no active chat model")
    previous_request = set_request_context({
        "main_id": context.tenant_id,
        "user_id": context.user_id,
        "configured_model": config,
        "model_instance_id": getattr(context, "model_instance_id", "") or "",
    })
    previous_model = set_configured_model_context(config)
    try:
        from app.llm.factory import get_llm_client

        client = get_llm_client(streaming=False, stage="base_agent_runtime", intent="chat")
        return await client.ainvoke(messages)
    except Exception as exc:  # noqa: BLE001
        raise ModelRequestFailed(type(exc).__name__ + ": " + str(exc)[:200]) from exc
    finally:
        reset_configured_model_context(previous_model)
        reset_request_context(previous_request)


def _content_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "\n".join(part for part in (_content_text(item) for item in value) if part)
    if isinstance(value, dict):
        for key in ("text", "content", "output"):
            if key in value:
                return _content_text(value.get(key))
        return json.dumps(value, ensure_ascii=False)
    return "" if value is None else str(value)


def response_text(response: Any) -> str:
    if isinstance(response, str):
        return response
    content = getattr(response, "content", None)
    if content is None and isinstance(response, dict):
        content = response.get("content")
        if content is None:
            message = response.get("message")
            content = message.get("content") if isinstance(message, dict) else None
    if content is None:
        message = getattr(response, "message", None)
        content = getattr(message, "content", None) if message is not None else None
    return _content_text(content)


def extract_json_object(text: str) -> dict[str, Any]:
    raw = str(text or "").strip()
    if not raw:
        raise ModelInvalidJSON("empty response")
    fence = re.search(r"(?s)" + _FENCE + r"(?:json)?\s*(.*?)\s*" + _FENCE, raw, flags=re.IGNORECASE)
    if fence:
        raw = fence.group(1).strip()
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        start, end = raw.find("{"), raw.rfind("}")
        if start < 0 or end <= start:
            raise ModelInvalidJSON("no JSON object found")
        try:
            parsed = json.loads(raw[start:end + 1])
        except (TypeError, ValueError) as exc:
            raise ModelInvalidJSON(str(exc)) from exc
    if not isinstance(parsed, dict):
        raise ModelInvalidJSON("JSON root is not an object")
    return parsed


def messages_for(system: str, user_payload: dict[str, Any]) -> list[Any]:
    from app.llm.types import Message, Role

    return [
        Message(role=Role.SYSTEM, content=system),
        Message(role=Role.USER, content=json.dumps(user_payload, ensure_ascii=False)),
    ]


__all__ = [
    "ModelUnavailable", "ModelRequestFailed", "ModelInvalidJSON",
    "call_llm", "response_text", "extract_json_object", "messages_for",
]
