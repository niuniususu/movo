"""Structured Brief extraction from text/documents (chat LLM) and reference images (vision)."""
from __future__ import annotations

import json
import logging
import re
from typing import TYPE_CHECKING, Any

from app.infrastructure.request_context import reset_request_context, set_request_context
from app.llm.configured_models import (
    get_default_model_config,
    get_model_config,
    reset_configured_model_context,
    set_configured_model_context,
)

from .presets import category_prompt_text, style_prompt_text

if TYPE_CHECKING:
    from app.enterprise_capabilities.runtime.contracts import CapabilityExecutionContext

logger = logging.getLogger(__name__)
_FENCE = chr(96) * 3
MAX_REQUEST_CHARS = 4000
MAX_MARKDOWN_CHARS = 24_000


class ExtractionUnavailable(RuntimeError):
    """No configured chat/vision model, or the model returned nothing usable."""


class ExtractionRequestFailed(RuntimeError):
    pass


class ExtractionInvalidJSON(ValueError):
    pass


async def _resolve_model_config(context: "CapabilityExecutionContext") -> dict[str, Any] | None:
    model_config = None
    model_instance_id = str(getattr(context, "model_instance_id", "") or "")
    if model_instance_id:
        model_config = await get_model_config(model_instance_id, context.tenant_id)
    if not isinstance(model_config, dict) or not model_config:
        model_config = await get_default_model_config(context.tenant_id)
    return model_config if isinstance(model_config, dict) and model_config else None


def _build_llm_client() -> Any:
    from app.llm.factory import get_llm_client

    return get_llm_client(streaming=False, stage="image_design_prepare", intent="chat")


async def call_llm(messages: list[Any], context: "CapabilityExecutionContext", llm: Any | None = None) -> Any:
    if llm is not None:
        return await llm.ainvoke(messages)
    try:
        model_config = await _resolve_model_config(context)
    except Exception as exc:  # noqa: BLE001
        raise ExtractionUnavailable(str(exc)) from exc
    if not isinstance(model_config, dict) or not model_config:
        raise ExtractionUnavailable("no active chat model")
    previous_request = set_request_context({
        "main_id": context.tenant_id,
        "user_id": context.user_id,
        "configured_model": model_config,
        "model_instance_id": getattr(context, "model_instance_id", "") or "",
    })
    previous_model = set_configured_model_context(model_config)
    try:
        try:
            client = _build_llm_client()
        except Exception as exc:  # noqa: BLE001
            raise ExtractionUnavailable(str(exc)) from exc
        return await client.ainvoke(messages)
    except Exception as exc:  # noqa: BLE001
        if isinstance(exc, ExtractionUnavailable):
            raise
        raise ExtractionRequestFailed(type(exc).__name__ + ": " + str(exc)[:240]) from exc
    finally:
        reset_configured_model_context(previous_model)
        reset_request_context(previous_request)


def _content_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts = [_content_text(part) for part in value]
        return "\n".join(part for part in parts if part)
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
        message_obj = getattr(response, "message", None)
        content = getattr(message_obj, "content", None) if message_obj is not None else None
    return _content_text(content)


def extract_json_object(text: str) -> dict[str, Any]:
    raw = str(text or "").strip()
    if not raw:
        raise ExtractionInvalidJSON("empty response")
    fence = re.search(r"(?s)" + _FENCE + r"(?:json)?\s*(.*?)\s*" + _FENCE, raw, flags=re.IGNORECASE)
    if fence:
        raw = fence.group(1).strip()
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        start = raw.find("{")
        end = raw.rfind("}")
        if start < 0 or end <= start:
            raise ExtractionInvalidJSON("no JSON object found")
        try:
            parsed = json.loads(raw[start:end + 1])
        except (TypeError, ValueError) as exc:
            raise ExtractionInvalidJSON(str(exc)) from exc
    if not isinstance(parsed, dict):
        raise ExtractionInvalidJSON("JSON root is not an object")
    return parsed


def proposal_system_prompt(*, forced_category_id: str = "", hint_category_id: str = "") -> str:
    forced = forced_category_id or "none"
    hint = hint_category_id or "none"
    return (
        "You are a visual design brief extractor for MOVO. Turn the user request and any uploaded document "
        "into one structured design brief. Return ONLY one JSON object (no markdown fence, no commentary):\n"
        '{"categoryId":"travel|tech|food|social","templateId":"tpl-...","styleHint":"...","fields":{...},"notes":[]}\n\n'
        "Allowed business categories and their exact field names (use only these keys inside fields):\n"
        + category_prompt_text()
        + "\n\nAllowed visual styles:\n"
        + style_prompt_text()
        + "\n\nRules:\n"
        f"- forcedCategoryId is {forced}. If forcedCategoryId is a valid category id, categoryId MUST equal it and fields MUST use its schema.\n"
        f"- hintCategoryId is {hint}. It is only a hint from keywords; choose the more accurate category from the actual request/document.\n"
        "- Use only facts explicitly stated or unambiguously present in the request/document. Never invent dishes, prices, dates, features, brand names, addresses, seats, limits or contacts.\n"
        "- Omit every unknown field. Do not output null, empty strings, placeholders or guesses. It is fine to leave required fields missing; the user fills them in the confirmation drawer.\n"
        "- Keep copy in the source language. Titles should be short enough for a poster headline.\n"
        "- templateId must be one allowed style id that best fits the requested mood; styleHint is a short visual direction grounded in the request, else empty.\n"
        "- notes: short Chinese notes about ambiguity or assumptions; never invent facts there either."
    )


def _user_material(request: str, filename: str, markdown: str) -> str:
    payload = {
        "request": (request or "")[:MAX_REQUEST_CHARS],
        "document": {
            "filename": filename or "",
            "truncated": len(markdown or "") > MAX_MARKDOWN_CHARS,
            "markdown": (markdown or "")[:MAX_MARKDOWN_CHARS],
        },
    }
    return json.dumps(payload, ensure_ascii=False)


def proposal_messages(
    *,
    request: str = "",
    filename: str = "",
    markdown: str = "",
    forced_category_id: str = "",
    hint_category_id: str = "",
) -> list[Any]:
    from app.llm.types import Message, Role

    system = proposal_system_prompt(forced_category_id=forced_category_id, hint_category_id=hint_category_id)
    return [
        Message(role=Role.SYSTEM, content=system),
        Message(role=Role.USER, content=_user_material(request, filename, markdown)),
    ]


async def extract_proposal(
    *,
    request: str = "",
    filename: str = "",
    markdown: str = "",
    forced_category_id: str = "",
    hint_category_id: str = "",
    context: "CapabilityExecutionContext",
    llm: Any | None = None,
) -> dict[str, Any]:
    messages = proposal_messages(
        request=request, filename=filename, markdown=markdown,
        forced_category_id=forced_category_id, hint_category_id=hint_category_id,
    )
    response = await call_llm(messages, context, llm=llm)
    return extract_json_object(response_text(response))


def reference_image_prompt(*, hint_category_id: str = "") -> str:
    hint = hint_category_id or "none"
    return (
        "You are a visual design researcher. Analyze the one reference image as a reference for making a NEW design. "
        "Return ONLY one JSON object (no markdown fence, no commentary):\n"
        '{"categoryId":"travel|tech|food|social","templateId":"tpl-...","styleHint":"...","template":{"name":"...","palette":"...","composition":"...","typography":"..."},"fields":{...},"notes":[]}\n\n'
        "Allowed business categories and exact field keys:\n"
        + category_prompt_text()
        + "\nAllowed visual styles:\n"
        + style_prompt_text()
        + "\n\nRules:\n"
        f"- hintCategoryId is {hint} (only a hint). Pick the closest categoryId from what is visibly depicted.\n"
        "- fields: reuse ONLY clearly legible, factual copy that fits the chosen category (for example a headline, subtitle, destination, dishes or product). "
        "Never transcribe brand logos, watermarks, contact details or QR content. Omit unknown fields; do not guess.\n"
        "- templateId: nearest allowed style id for the image's palette, composition and typography. styleHint: describe palette, composition and type mood in Chinese, without brand names.\n"
        "- template: describe the reusable visual template distilled from this reference (NOT its brand or exact artwork): name a short Chinese template name, palette (colours and contrast), composition (layout grid, hero placement, decoration) and typography (display style, hierarchy). Write palette/composition/typography in English as reusable art direction.\n"
        "- Do not copy copyrighted characters or the exact artwork; extract direction and reusable facts only.\n"
        "- notes: Chinese notes on what was legible or uncertain."
    )


async def analyze_reference_proposal(
    *,
    vision: Any,
    image: dict[str, Any],
    context: "CapabilityExecutionContext",
    hint_category_id: str = "",
) -> dict[str, Any]:
    if vision is None:
        raise ExtractionUnavailable("vision unavailable")
    analyze = getattr(vision, "analyze_image", None)
    if not callable(analyze):
        raise ExtractionUnavailable("vision analyze_image unavailable")
    raw = await analyze(
        prompt=reference_image_prompt(hint_category_id=hint_category_id),
        image=image,
        output_spec={"main_id": str(getattr(context, "tenant_id", "") or "")},
    )
    if isinstance(raw, dict):
        return raw
    if not str(raw or "").strip():
        raise ExtractionUnavailable("vision returned no analysis")
    return extract_json_object(str(raw))
