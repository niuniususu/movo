"""Generic, schema-driven intake: request + optional document + explicit fields -> Brief.

The caller supplies a field schema (name/label/type/required/options/description). Explicit
values always win; a configured chat model fills only missing fields from the request and
parsed document. This tool never confirms a Brief and never sends a UI block.
"""
from __future__ import annotations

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
SCHEMA_VERSION = "intake.v1"
MAX_FIELDS = 40
FIELD_TYPES = {"text", "textarea", "number", "select", "checkbox", "date"}
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]{0,63}$")
_SYSTEM_PROMPT = (
    "You extract structured intake fields from user material. Return ONLY one JSON object: "
    "{\"fields\": {\"<name>\": value}}. Use only field names from the supplied schema. "
    "Never invent facts; omit a field when the material does not support it. Explicit values win. "
    "For checkbox return a boolean, number return a number, everything else a string. "
    "Do not add commentary, Markdown fences or extra keys."
)


def _text(value: Any, limit: int = 8000) -> str:
    return " ".join(str(value or "").split())[:limit]


def _normalize_type(value: Any) -> str:
    kind = _text(value, 20).lower()
    return kind if kind in FIELD_TYPES else "text"


def _normalize_schema(raw: Any) -> tuple[list[dict[str, Any]], list[str]]:
    warnings: list[str] = []
    if isinstance(raw, dict):
        raw = raw.get("fields")
    if not isinstance(raw, list):
        return [], ["schema.fields 缺失，无法按字段抽取。"]
    seen: set[str] = set()
    fields: list[dict[str, Any]] = []
    for index, item in enumerate(raw[:MAX_FIELDS]):
        if not isinstance(item, dict):
            warnings.append(f"schema.fields[{index}] 不是对象，已忽略。")
            continue
        name = _text(item.get("name"), 64)
        if not _NAME.match(name):
            warnings.append(f"schema.fields[{index}] 的 name 非法，已忽略。")
            continue
        if name in seen:
            warnings.append(f"字段 {name} 重复，仅保留第一个。")
            continue
        seen.add(name)
        field: dict[str, Any] = {
            "name": name,
            "label": _text(item.get("label") or name, 80),
            "type": _normalize_type(item.get("type")),
            "required": bool(item.get("required")),
        }
        if item.get("description"):
            field["description"] = _text(item.get("description"), 500)
        options = item.get("options")
        if isinstance(options, list):
            cleaned = []
            for option in options[:50]:
                if isinstance(option, dict):
                    value = _text(option.get("value") or option.get("label"), 80)
                    label = _text(option.get("label") or value, 80)
                    if value:
                        cleaned.append({"value": value, "label": label})
                elif _text(option, 80):
                    cleaned.append({"value": _text(option, 80), "label": _text(option, 80)})
            if cleaned:
                field["options"] = cleaned
        if item.get("placeholder"):
            field["placeholder"] = _text(item.get("placeholder"), 120)
        fields.append(field)
    if len(raw) > MAX_FIELDS:
        warnings.append(f"字段数超过 {MAX_FIELDS}，只保留前 {MAX_FIELDS} 个。")
    return fields, warnings


def _value_for(field: dict[str, Any], value: Any) -> Any:
    kind = field["type"]
    if kind == "checkbox":
        if isinstance(value, bool):
            return value
        text = _text(value, 20).lower()
        if text in {"true", "1", "yes", "y", "on", "是", "需要", "要"}:
            return True
        if text in {"false", "0", "no", "n", "off", "否", "不需要", "不要"}:
            return False
        return None
    if kind == "number":
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return value
        match = re.search(r"-?\d+(?:\.\d+)?", str(value or "").replace(",", ""))
        if not match:
            return None
        number = float(match.group(0))
        return int(number) if number.is_integer() else number
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        value = "，".join(_text(part, 500) for part in value if _text(part, 500))
    elif isinstance(value, dict):
        value = str(value)
    if kind == "textarea":
        return str(value).strip()[:8000]
    text = str(value).strip()[:2000] if kind != "text" else str(value).strip()[:500]
    return text if text else None


def _explicit_values(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    return {str(key): value for key, value in raw.items() if value is not None}


def _prompt_payload(fields: list[dict[str, Any]], request: str, markdown: str, explicit: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema": {"fields": fields},
        "request": request[:12000],
        "document": markdown[:24000],
        "explicitFields": explicit,
    }


async def _llm_fill(payload: dict[str, Any], context: Any, llm: Any | None) -> dict[str, Any]:
    response = await call_llm(messages_for(_SYSTEM_PROMPT, payload), context, llm)
    parsed = extract_json_object(response_text(response))
    values = parsed.get("fields")
    return values if isinstance(values, dict) else {}


def intake_extract_brief_input_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "schema": {
                "type": "object",
                "description": "字段契约：{fields:[{name,label,type,required,description,options,placeholder}]}。type 支持 text/textarea/number/select/checkbox/date。",
                "properties": {"fields": {"type": "array", "items": {"type": "object"}}},
                "required": ["fields"],
            },
            "request": {"type": "string", "description": "用户原始需求文本，用于抽取。"},
            "fields": {"type": "object", "description": "调用方已确认的显式字段值；优先于抽取结果。"},
            "markdown": {"type": "string", "description": "调用方已准备好的附件文本（可选）；与 uploadKey/sourceArtifactId 二选一。"},
            "uploadKey": {"type": "string", "description": "当前会话已上传文档的 uploadKey（可选）。"},
            "sourceArtifactId": {"type": "string", "description": "已有的文档产物/附件 id（可选）。"},
            "sourceLabel": {"type": "string", "description": "纯文本来源的展示名（可选）。"},
        },
        "required": ["schema"],
        "additionalProperties": False,
    }


async def intake_extract_brief(
    arguments: dict[str, Any],
    context: "CapabilityExecutionContext",
    *,
    llm: Any | None = None,
    db: Any | None = None,
) -> dict[str, Any]:
    fields, warnings = _normalize_schema(arguments.get("schema"))
    if not fields:
        return {
            "success": False, "ok": False, "code": "invalid_schema",
            "message": "需要 schema.fields（字段定义数组），且至少包含一个合法字段。",
            "warnings": warnings,
        }
    request = _text(arguments.get("request"), 12000)
    markdown = str(arguments.get("markdown") or "").strip()[:24000] if arguments.get("markdown") else ""
    label = _text(arguments.get("sourceLabel"), 200) or "提供的文本材料"
    sources: list[dict[str, Any]] = []
    if request:
        sources.append({"kind": "request", "label": "用户需求", "summary": _text(request, 180)})
    if markdown:
        sources.append({"kind": "text", "label": label, "summary": _text(markdown, 180)})

    if not markdown and (arguments.get("uploadKey") or arguments.get("sourceArtifactId")):
        from app.enterprise_capabilities.image_design.sources import resolve_document_source

        material, error = await resolve_document_source(arguments, context, db=db)
        if error:
            return {"success": False, "ok": False, **error, "warnings": warnings}
        if material:
            markdown = str(material.get("markdown") or "")[:24000]
            source = material.get("source") if isinstance(material.get("source"), dict) else {}
            label = str(source.get("filename") or source.get("label") or material.get("filename") or "上传文档")[:200]
            sources.append({"kind": "document", "label": label, **source})

    explicit_raw = _explicit_values(arguments.get("fields"))
    known = {field["name"] for field in fields}
    explicit: dict[str, Any] = {}
    for key, value in explicit_raw.items():
        if key not in known:
            warnings.append(f"显式字段 {key} 不在 schema 中，已忽略。")
            continue
        normalized = _value_for(next(field for field in fields if field["name"] == key), value)
        if normalized is not None:
            explicit[key] = normalized
    if explicit_raw:
        sources.append({"kind": "fields", "label": "调用方提供的字段", "summary": f"{len(explicit)} 个字段"})

    extracted: dict[str, Any] = {}
    mode = "explicit"
    can_extract = bool(request or markdown)
    if can_extract:
        try:
            raw_values = await _llm_fill(_prompt_payload(fields, request, markdown, explicit), context, llm)
            for field in fields:
                name = field["name"]
                if name in explicit or name not in raw_values:
                    continue
                normalized = _value_for(field, raw_values.get(name))
                if normalized is not None:
                    extracted[name] = normalized
            mode = "llm"
        except ModelUnavailable:
            warnings.append("未配置可用的对话模型，本次只使用显式字段与本地抽取。")
            mode = "explicit"
        except (ModelRequestFailed, ModelInvalidJSON) as exc:
            logger.warning("generic intake extraction failed: %s", str(exc)[:200])
            warnings.append("模型抽取失败，本次只使用显式字段与本地抽取。")
            mode = "explicit"

    values: dict[str, Any] = {}
    missing: list[dict[str, str]] = []
    for field in fields:
        name = field["name"]
        if name in explicit:
            values[name] = explicit[name]
        elif name in extracted:
            values[name] = extracted[name]
        elif field["required"]:
            values[name] = ""
            missing.append({"name": name, "label": field["label"]})

    return {
        "success": True,
        "ok": True,
        "schemaVersion": SCHEMA_VERSION,
        "fields": values,
        "missingRequired": missing,
        "complete": not missing,
        "sources": sources,
        "warnings": warnings,
        "extraction": {"mode": mode, "usedModel": mode == "llm"},
        "next": "把 fields 与 schema 交给标准配置抽屉让用户确认；missingRequired 非空时请用户补全。",
    }
