"""One-line, human-readable session-list previews.

Machine-shaped user messages ([路书批注], [块提交], [交互页提交], [组件操作], [A2UI action] ...)
carry long JSON / HTML payloads that must never leak into a session title or preview.
"""
from __future__ import annotations

import json
import re
from typing import Any


def _json_string_field(compact: str, field: str) -> str:
    match = re.search(r'"' + re.escape(field) + r'"\s*:\s*"((?:[^"\\]|\\.)*)"', compact)
    if not match:
        return ""
    raw = match.group(1)
    try:
        value = json.loads('"' + raw + '"')
    except Exception:
        value = raw
    return str(value or "").strip()


def humanize_session_preview(content: Any, limit: int = 120) -> str:
    """Return a short plain-text preview for the session list.

    Never returns raw JSON / HTML from machine-shaped messages. Ordinary user text is
    whitespace-collapsed and truncated to ``limit`` characters.
    """
    text = str(content or "").strip()
    if not text:
        return ""
    compact = " ".join(text.split())
    head = compact[:200]
    if "[路书批注]" in head:
        title = _json_string_field(compact, "title")
        count = len(re.findall(r'"comment"\s*:', compact))
        if title:
            preview = f"对《{title[:40]}》提交了 {count} 条修改意见" if count else "提交了文档修改意见"
        else:
            preview = f"提交了 {count} 条文档修改意见" if count else "提交了文档修改意见"
        return preview[:limit]
    if "[块提交]" in head[:120]:
        return "已提交配置"
    if "[交互页提交]" in head:
        return "已提交表单"
    if "[组件操作]" in head:
        return "操作了页面组件"
    if compact.startswith("[A2UI action]"):
        return "执行了界面操作"
    low = compact.lower()
    if "<!doctype html" in low or "<html" in low or ("<div" in low and len(compact) > 800):
        return "已发送文档内容"
    return compact[:limit]
