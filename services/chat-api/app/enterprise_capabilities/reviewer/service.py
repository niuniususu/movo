"""Generic criteria-driven reviewer. It judges an artifact, never rewrites it.

Returns verdict=pass|fail|needs_review, passed, blocking, warnings and per-criterion items.
Without a configured chat model it degrades explicitly to needs_review; it never guesses pass.
"""
from __future__ import annotations

import json
import logging
import re
from typing import TYPE_CHECKING, Any

from app.enterprise_capabilities.base_agent_llm import (
    ModelInvalidJSON,
    ModelRequestFailed,
    ModelUnavailable,
    call_llm,
    extract_json_object,
    messages_for,
    response_text,
)

if TYPE_CHECKING:
    from app.enterprise_capabilities.runtime.contracts import CapabilityExecutionContext

logger = logging.getLogger(__name__)
SCHEMA_VERSION = "review.v1"
MAX_CRITERIA = 30
MAX_CONTENT_CHARS = 30000
_STATUSES = {"pass", "fail", "warn", "unknown"}
_SYSTEM_PROMPT = (
    "You are a strict reviewer. Judge the supplied content against every criterion independently. "
    "Do not rewrite the content and do not invent evidence. Return ONLY one JSON object: "
    "{\"summary\":\"short overall summary\",\"items\":[{\"id\":\"criterion id\","
    "\"status\":\"pass|fail|warn|unknown\",\"reason\":\"why\",\"evidence\":\"verbatim short quote from content\"}]}. "
    "Use pass only when the content clearly satisfies the criterion; warn for a minor gap; "
    "fail for a clear violation; unknown when the content cannot support a judgement. "
    "evidence MUST be an exact substring of the content, or empty string when there is none. "
    "Include every criterion id exactly once. No Markdown fences, no commentary."
)


def _text(value: Any, limit: int = 1000) -> str:
    return " ".join(str(value or "").split())[:limit]


def _criteria(raw: Any) -> tuple[list[dict[str, Any]], list[str]]:
    warnings: list[str] = []
    if not isinstance(raw, list):
        return [], ["criteria 必须是数组。"]
    seen: set[str] = set()
    criteria: list[dict[str, Any]] = []
    for index, item in enumerate(raw[:MAX_CRITERIA]):
        if isinstance(item, str):
            item = {"label": item}
        if not isinstance(item, dict):
            warnings.append(f"criteria[{index}] 不是字符串或对象，已忽略。")
            continue
        identifier = _text(item.get("id"), 64) or f"criterion_{index + 1}"
        if identifier in seen:
            warnings.append(f"评审项 {identifier} 重复，仅保留第一个。")
            continue
        seen.add(identifier)
        label = _text(item.get("label") or item.get("name") or item.get("description") or identifier, 160)
        description = _text(item.get("description") or "", 800)
        if not label:
            warnings.append(f"评审项 {identifier} 缺少描述，已忽略。")
            continue
        criteria.append({
            "id": identifier, "label": label, "description": description,
            "required": item.get("required") is not False,
        })
    if len(raw) > MAX_CRITERIA:
        warnings.append(f"评审项超过 {MAX_CRITERIA} 个，只保留前 {MAX_CRITERIA} 个。")
    return criteria, warnings


def _content_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, indent=2)


def _validated_items(raw: Any, criteria: list[dict[str, Any]], content: str) -> dict[str, dict[str, Any]]:
    by_id: dict[str, dict[str, Any]] = {}
    haystack = " ".join(content.split())
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        identifier = _text(item.get("id"), 64)
        if identifier in by_id:
            continue
        status = _text(item.get("status"), 20).lower()
        if status not in _STATUSES:
            status = "unknown"
        evidence = str(item.get("evidence") or "").strip()[:600]
        if evidence and " ".join(evidence.split()) not in haystack:
            evidence = ""
        by_id[identifier] = {
            "status": status,
            "reason": _text(item.get("reason"), 600) or "模型未说明理由。",
            "evidence": evidence,
        }
    return by_id


async def _review_with_llm(payload: dict[str, Any], context: Any, llm: Any | None) -> dict[str, Any]:
    response = await call_llm(messages_for(_SYSTEM_PROMPT, payload), context, llm)
    return extract_json_object(response_text(response))


def review_check_input_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "content": {"type": "string", "description": "待评审的文本/文档/方案内容，最长 30000 字符。"},
            "title": {"type": "string", "description": "待评审对象的标题（可选）。"},
            "criteria": {
                "type": "array", "minItems": 1, "maxItems": 30,
                "description": "评审标准；每项可为字符串或 {id,label,description,required}。",
                "items": {"oneOf": [{"type": "string"}, {"type": "object"}]},
            },
            "context": {"type": "string", "description": "补充上下文、受众或约束（可选）。"},
            "constraints": {"type": "array", "items": {"type": "string"}, "description": "必须满足的额外约束（可选）。"},
        },
        "required": ["content", "criteria"],
        "additionalProperties": False,
    }


async def review_check(
    arguments: dict[str, Any],
    context: "CapabilityExecutionContext",
    *,
    llm: Any | None = None,
) -> dict[str, Any]:
    criteria, warnings = _criteria(arguments.get("criteria"))
    if not criteria:
        return {
            "success": False, "ok": False, "code": "invalid_criteria",
            "message": "需要至少一个评审项（criteria）。", "warnings": warnings,
        }
    content = _content_text(arguments.get("content")).strip()
    if not content:
        return {"success": False, "ok": False, "code": "empty_content", "message": "待评审内容不能为空。"}
    if len(content) > MAX_CONTENT_CHARS:
        return {
            "success": False, "ok": False, "code": "content_too_long",
            "message": f"待评审内容超过 {MAX_CONTENT_CHARS} 字符，请分段评审。",
        }

    model_available = True
    degradation = ""
    extracted: dict[str, Any] = {}
    payload = {
        "title": _text(arguments.get("title"), 200),
        "context": _text(arguments.get("context"), 2000),
        "constraints": [str(value)[:500] for value in (arguments.get("constraints") or []) if str(value).strip()][:20],
        "criteria": [{"id": item["id"], "label": item["label"], "description": item["description"]} for item in criteria],
        "content": content,
    }
    try:
        extracted = await _review_with_llm(payload, context, llm)
    except ModelUnavailable:
        model_available, degradation = False, "chat_model_unavailable"
    except (ModelRequestFailed, ModelInvalidJSON) as exc:
        logger.warning("generic reviewer failed: %s", str(exc)[:200])
        model_available, degradation = False, "review_model_failed"
    except Exception as exc:  # noqa: BLE001
        logger.warning("generic reviewer unexpected failure: %s", str(exc)[:200])
        model_available, degradation = False, "review_model_failed"

    reviewed = _validated_items(extracted.get("items") if model_available else None, criteria, content)
    items: list[dict[str, Any]] = []
    blocking: list[dict[str, Any]] = []
    out_warnings: list[dict[str, Any]] = []
    for criterion in criteria:
        got = reviewed.get(criterion["id"]) or {
            "status": "unknown", "reason": "模型未返回该评审项。", "evidence": "",
        }
        item = {
            "id": criterion["id"], "label": criterion["label"], "required": criterion["required"],
            "status": got["status"], "reason": got["reason"], "evidence": got["evidence"],
        }
        items.append(item)
        if got["status"] == "pass":
            continue
        brief = {"id": item["id"], "label": item["label"], "status": got["status"], "reason": got["reason"]}
        if criterion["required"] and got["status"] == "fail":
            blocking.append(brief)
        else:
            out_warnings.append(brief)

    if not model_available:
        verdict = "needs_review"
    elif blocking:
        verdict = "fail"
    elif any(item["status"] in {"warn", "unknown"} and item["required"] for item in items):
        verdict = "needs_review"
    else:
        verdict = "pass"
    if degradation:
        warnings.append("未完成自动模型评审，请人工按评审项检查；本结果不代表通过。")
    failed_required = {entry["id"] for entry in blocking}
    if failed_required:
        warnings.extend(f"必选评审项 {cid} 未通过。" for cid in sorted(failed_required))
    summary = _text(extracted.get("summary"), 1000) if model_available else ""
    if not summary:
        summary = {
            "pass": "全部必选评审项通过。",
            "fail": "存在未通过的必选评审项。",
            "needs_review": "存在需要人工确认的评审项。",
        }[verdict]
    return {
        "success": True,
        "ok": True,
        "schemaVersion": SCHEMA_VERSION,
        "verdict": verdict,
        "passed": verdict == "pass",
        "blocking": blocking,
        "warnings": out_warnings,
        "notes": warnings,
        "items": items,
        "summary": summary,
        "modelAvailable": model_available,
        "degraded": not model_available,
        "degradation": degradation,
    }
