"""One prompt contract for every image-design business category."""
from __future__ import annotations

from typing import Any

from .brief import text_value
from .presets import RATIO_LABELS, RESOLUTION_LABELS

MAX_PROMPT_CHARS = 7000
_MISSING = object()


def _field_lines(field: dict[str, Any], value: Any) -> list[str]:
    label = str(field.get("promptLabel") or field.get("label") or field.get("name") or "")
    kind = str(field.get("type") or "text")
    if kind == "textarea":
        if isinstance(value, list):
            items = [text_value(item, 240) for item in value]
        else:
            raw = str(value or "").splitlines()
            items = [text_value(item.strip().lstrip(" -•·*\t"), 240) for item in raw]
        items = [item for item in items if item]
        if not items:
            return []
        return [label + ":", *["· " + item for item in items]]
    value_text = text_value(value, 400)
    if not value_text:
        return []
    if field.get("name") == "days" and not value_text.endswith("天"):
        value_text += " 天"
    return [label + "：" + value_text]


def compose_design_prompt(
    category: dict[str, Any],
    template: dict[str, Any],
    fields: dict[str, Any],
    style_hint: str = "",
    *,
    ratio: str = "3:4",
    resolution: str = "1k",
    size: str = "1152x1536",
    count: int = 1,
    index: int = 1,
) -> str:
    """Compose a bounded generation prompt from business fields + visual style."""
    safe_fields = fields if isinstance(fields, dict) else {}
    role = str(category.get("role") or "资深视觉设计师")
    noun = str(category.get("artifactNoun") or "海报")
    title = text_value(safe_fields.get("title"), 80) or str(category.get("defaultTitle") or "精选内容")
    width, _, height = str(size).partition("x")
    resolution_label = RESOLUTION_LABELS.get(resolution, resolution)
    lines: list[str] = [
        f"请担任{role}，生成一张可以直接用于宣传的{noun}（{RATIO_LABELS.get(ratio, ratio)}，{width}x{height} 像素，{resolution_label}）。",
        "",
        "【核心文案——必须逐字准确出现在画面中，使用规范简体中文】",
        "主标题：" + title,
    ]
    for field in category.get("fields") or []:
        if field.get("name") == "title":
            continue
        value = safe_fields.get(str(field.get("name") or ""), _MISSING)
        if value is _MISSING:
            continue
        lines.extend(_field_lines(field, value))
    lines += [
        "",
        "【视觉风格】模板「" + str(template.get("name") or "") + "」（" + str(template.get("mood") or "") + "）：" + str(template.get("description") or ""),
        "视觉方向：" + str(template.get("palette") or "") + "。",
    ]
    composition = text_value(template.get("composition"), 400)
    typography = text_value(template.get("typography"), 300)
    if composition:
        lines.append("构图方向：" + composition)
    if typography:
        lines.append("字体气质：" + typography)
    hint = text_value(style_hint, 500)
    if hint:
        lines.append("补充风格要求：" + hint)
    if int(count or 1) > 1:
        lines.append(f"本张是同一组设计中的第 {max(1, min(int(count), int(index or 1)))}/{int(count)} 张：核心文案、模板与主色保持一致；在构图、主视觉配图或装饰细节上略有变化。")
    lines += [
        "",
        "【构图与质量要求】",
        "- 主标题最大、最醒目；次要信息层级清晰，所有文字与背景有足够对比度，绝不压字、重叠、截断或乱码。",
        "- " + str(category.get("promptGuidance") or "画面主次清晰，留出干净的文案区。"),
        "- 不要出现任何未提供的价格、日期、电话、联系人、二维码或虚假 logo；不要水印；不要英文乱码。",
        f"- 仅输出一张完整{noun}画面，不要边框样机、不要多张拼图。",
    ]
    return "\n".join(lines)[:MAX_PROMPT_CHARS]


__all__ = ["MAX_PROMPT_CHARS", "compose_design_prompt"]
