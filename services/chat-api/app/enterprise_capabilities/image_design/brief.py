"""Design Brief normalization: editable fields, options, source merge, drawer steps."""
from __future__ import annotations

import json
import re
from typing import Any

from .presets import (
    DEFAULT_OPTIONS,
    RATIO_LABELS,
    RATIO_SIZES,
    RESOLUTION_LABELS,
    category_presets,
    field_names,
    get_category,
    list_templates,
    recommended_template_id,
    required_fields,
)

MAX_FIELD_CHARS = 480
MAX_STYLE_HINT_CHARS = 500
_BULLET_PREFIX = " -•·*\t"
_SPACE_RE = re.compile(r"\s+")


def text_value(value: Any, limit: int = 400) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False)
    return _SPACE_RE.sub(" ", str(value)).strip()[:limit]


def _list(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        return value.splitlines()
    return []


def _text(value: Any, limit: int = MAX_FIELD_CHARS) -> str:
    return _SPACE_RE.sub(" ", str(value or "")).strip()[:limit]


def _lines(value: Any, limit: int = MAX_FIELD_CHARS) -> str:
    items: list[str] = []
    for raw in _list(value):
        item = _text(str(raw).strip().lstrip(_BULLET_PREFIX), 240)
        if item and item not in items:
            items.append(item)
    return "\n".join(items)[:limit]


def _number(value: Any) -> Any:
    if isinstance(value, bool) or value is None:
        return ""
    if isinstance(value, (int, float)):
        return int(value) if float(value).is_integer() else value
    match = re.search(r"-?\d+(?:\.\d+)?", str(value))
    if not match:
        return ""
    number = float(match.group(0))
    return int(number) if number.is_integer() else number


def _normalize_value(field: dict[str, Any], value: Any) -> Any:
    kind = str(field.get("type") or "text")
    limit = max(1, int(field.get("maxChars") or MAX_FIELD_CHARS))
    if kind == "textarea":
        return _lines(value, limit)
    if kind == "number":
        return _number(value)
    if kind == "checkbox":
        return value if isinstance(value, bool) else str(value or "").strip().lower() in ("1", "true", "on", "yes", "是")
    if kind == "select":
        return _text(value, limit)
    if isinstance(value, list):
        value = ", ".join(_text(item, 120) for item in value if _text(item, 120))
    return _text(value, limit)


def normalize_fields(
    category: dict[str, Any],
    raw: Any,
    *,
    include_empty: bool = False,
) -> dict[str, Any]:
    """Keep known category fields only; textareas become de-duplicated line lists."""
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}
    for field in category.get("fields") or []:
        name = str(field.get("name") or "")
        if not name or name not in raw:
            continue
        value = _normalize_value(field, raw.get(name))
        if value == "" or value is None or value == []:
            if include_empty:
                out[name] = "" if value is None else value
            continue
        out[name] = value
    return out


def missing_fields(category: dict[str, Any], fields: dict[str, Any]) -> list[str]:
    missing: list[str] = []
    for name in required_fields(category):
        value = fields.get(name)
        if value is None or value == "" or value == []:
            missing.append(name)
    return missing


def merge_derived_fields(
    category: dict[str, Any],
    layers: list[Any],
    explicit: Any = None,
) -> dict[str, Any]:
    """Merge derived layers (later wins) then explicit user input (including clears)."""
    merged: dict[str, Any] = {}
    for layer in layers:
        merged.update(normalize_fields(category, layer))
    if isinstance(explicit, dict):
        for name, value in normalize_fields(category, explicit, include_empty=True).items():
            merged[name] = value
    return merged


def normalize_options(raw: Any) -> tuple[str, str, int, str]:
    options = raw if isinstance(raw, dict) else {}
    ratio = text_value(options.get("ratio"), 16).lower()
    if ratio not in RATIO_SIZES:
        ratio = DEFAULT_OPTIONS["ratio"]
    resolution = text_value(options.get("resolution"), 16).lower()
    if resolution not in RESOLUTION_LABELS:
        resolution = DEFAULT_OPTIONS["resolution"]
    count_raw = options.get("count", DEFAULT_OPTIONS["count"])
    try:
        count = int(float(str(count_raw).strip() or "1"))
    except (TypeError, ValueError):
        count = 1
    count = max(1, min(4, count))
    return ratio, resolution, count, RATIO_SIZES[ratio][resolution]


def normalize_options_dict(raw: Any) -> dict[str, Any]:
    ratio, resolution, count, size = normalize_options(raw)
    return {"ratio": ratio, "resolution": resolution, "count": count, "size": size}


def option_fields(selected: dict[str, Any]) -> list[dict[str, Any]]:
    ratio = str(selected.get("ratio") or DEFAULT_OPTIONS["ratio"])
    resolution = str(selected.get("resolution") or DEFAULT_OPTIONS["resolution"])
    count = str(selected.get("count") or 1)
    return [
        {
            "name": "ratio", "label": "比例", "type": "select", "value": ratio,
            "options": [{"value": key, "label": label} for key, label in RATIO_LABELS.items()],
        },
        {
            "name": "resolution", "label": "清晰度", "type": "select", "value": resolution,
            "options": [{"value": key, "label": label} for key, label in RESOLUTION_LABELS.items()],
        },
        {
            "name": "count", "label": "张数", "type": "select", "value": count,
            "options": [{"value": "1", "label": "1 张"}, {"value": "2", "label": "2 张"}, {"value": "4", "label": "4 张"}],
        },
    ]


def drawer_fields(category: dict[str, Any], fields: dict[str, Any], style_hint: str = "") -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for field in category.get("fields") or []:
        out.append({
            "name": field["name"],
            "label": field["label"],
            "type": field.get("type", "text"),
            "required": bool(field.get("required")),
            "placeholder": field.get("placeholder", ""),
            "value": fields.get(field["name"], ""),
        })
    out.append({
        "name": "styleHint",
        "label": "补充风格要求（选填）",
        "type": "text",
        "required": False,
        "placeholder": "例如：更克制一点、适合手机信息流、避免复杂背景",
        "value": style_hint or "",
    })
    return out


def drawer_steps(
    category: dict[str, Any],
    template_id: str,
    fields: dict[str, Any],
    options: dict[str, Any],
    style_hint: str = "",
    extra_templates: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    recommended = template_id or recommended_template_id(category)
    items: list[dict[str, Any]] = []
    gallery = [*(extra_templates or []), *list_templates(str(category["id"]))]
    for template in gallery:
        is_recommended = template["id"] == recommended
        description = " · ".join(part for part in [str(template.get("mood") or ""), str(template.get("description") or "")] if part)
        items.append({
            "id": template["id"],
            "name": template["name"],
            "description": description,
            "previewUrl": template.get("previewUrl", ""),
            "recommended": is_recommended,
            "badge": ("参考图提炼" if template.get("isReferenceDerived") else "推荐") if is_recommended else "",
        })
    noun = str(category.get("artifactNoun") or "海报")
    category_name = str(category.get("name") or category["id"])
    return [
        {
            "id": "template",
            "kind": "template-gallery",
            "title": "选择视觉方向",
            "description": f"业务分类：{category_name}。从兼容风格中挑一个，比例、清晰度与张数也在这里设置。",
            "items": items,
            "optionFields": option_fields(options),
        },
        {
            "id": "config",
            "kind": "form",
            "title": "确认设计需求",
            "description": "以下信息可对照你的输入和素材直接修改；带 * 的为必填，主标题等文案会逐字进入生成提示。",
            "fields": drawer_fields(category, fields, style_hint),
            "submitLabel": f"确认并生成{noun}",
        },
    ]


def _alias_match(text: str, alias: str) -> bool:
    alias = alias.strip().lower()
    if not alias:
        return False
    if re.fullmatch(r"[a-z0-9 _-]+", alias):
        return re.search(r"(?<![a-z0-9])" + re.escape(alias) + r"(?![a-z0-9])", text) is not None
    return alias in text


def infer_category_from_text(*texts: Any) -> str:
    haystack = "\n".join(text_value(item, 20_000) for item in texts if item)
    lower = haystack.lower()
    if not lower:
        return ""
    for category in category_presets():
        names = [category["name"], *category.get("aliases", [])]
        if any(_alias_match(lower, name) for name in names):
            return str(category["id"])
    return ""


def infer_category_from_fields(raw_fields: Any) -> str:
    if not isinstance(raw_fields, dict):
        return ""
    keys = {str(key) for key in raw_fields if raw_fields.get(key) not in (None, "", [])}
    if "dishes" in keys:
        return "food"
    if "destination" in keys or "highlights" in keys:
        return "travel"
    if "sellingPoints" in keys:
        return "social"
    if "features" in keys or "product" in keys:
        return "tech"
    return ""


def template_strict(category: dict[str, Any], value: Any) -> dict[str, Any] | None:
    from .presets import get_template, template_compatible

    template = get_template(value)
    if not template or not template_compatible(template, str(category["id"])):
        return None
    return template


def brief_snapshot(category: dict[str, Any], template: dict[str, Any], fields: dict[str, Any], options: dict[str, Any], style_hint: str, *, sources: list[dict[str, Any]] | None = None, missing: list[str] | None = None, warnings: list[str] | None = None) -> dict[str, Any]:
    missing_names = list(missing) if missing is not None else missing_fields(category, fields)
    labels = {str(item["name"]): str(item.get("label") or item["name"]) for item in category.get("fields") or []}
    return {
        "schema": "image_design.v1",
        "categoryId": category["id"],
        "categoryName": category["name"],
        "templateId": template["id"],
        "templateName": template["name"],
        "fields": fields,
        "options": {"ratio": options.get("ratio"), "resolution": options.get("resolution"), "count": options.get("count")},
        "styleHint": style_hint,
        "sources": list(sources or []),
        "missingRequired": [{"name": name, "label": labels.get(name, name)} for name in missing_names],
        "warnings": list(warnings or []),
    }
