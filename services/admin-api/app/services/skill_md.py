"""Agent Skills ``SKILL.md`` frontmatter parsing and serialisation.

The Agent Skills specification (agentskills.io/specification) defines a Skill
as a directory whose ``SKILL.md`` starts with a YAML frontmatter block holding
``name`` and ``description`` plus optional ``license``, ``compatibility``,
``metadata`` and ``allowed-tools``, followed by the Markdown instructions.

This module intentionally implements only the YAML subset those fields need and
never imports PyYAML:

* ``key: value`` scalars (plain, single- or double-quoted, ``|``/``>`` blocks)
* ``key: [a, b]`` flow lists
* ``key:`` followed by ``- item`` block lists
* one level of indented ``key: value`` pairs for ``metadata``
"""

from __future__ import annotations

import json
import re
from typing import Any


NAME_MAX_LENGTH = 64
DESCRIPTION_MAX_LENGTH = 1024

_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_BLOCK_SCALAR_RE = re.compile(r"^([|>])([+-]?)\s*(?:#.*)?$")
_TRAILING_COMMENT_RE = re.compile(r"\s+#")
_NUMERIC_RE = re.compile(r"^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$")
_PLAIN_SAFE_RE = re.compile(r"^[^\s:#\[\]{},&*!|>'\"%@`-][^#\n\r]*$")
_RESERVED_WORDS = {"true", "false", "null", "~", "yes", "no", "on", "off"}

_OPTIONAL_FIELDS = ("license", "compatibility", "metadata", "allowed-tools")


class SkillMdError(ValueError):
    """Raised when a SKILL.md document does not satisfy the Agent Skills spec."""


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------


def _find_colon(line: str) -> int:
    quote = ""
    i = 0
    while i < len(line):
        ch = line[i]
        if quote:
            if quote == '"' and ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = ""
        elif ch in "\"'":
            quote = ch
        elif ch == ":":
            return i
        i += 1
    return -1


def _consume_quoted(text: str, lineno: int) -> tuple[str, str]:
    """Return ``(value, remainder)`` for a quoted scalar at the start of text."""
    quote = text[0]
    if quote == '"':
        i = 1
        while i < len(text):
            if text[i] == "\\":
                i += 2
                continue
            if text[i] == '"':
                break
            i += 1
        if i >= len(text):
            raise SkillMdError(f"第 {lineno} 行: 双引号未闭合")
        try:
            value = json.loads(text[: i + 1])
        except ValueError as exc:
            raise SkillMdError(f"第 {lineno} 行: 双引号字符串转义无效") from exc
        return str(value), text[i + 1 :]
    i = 1
    buf: list[str] = []
    while i < len(text):
        if text[i] == "'":
            if i + 1 < len(text) and text[i + 1] == "'":
                buf.append("'")
                i += 2
                continue
            return "".join(buf), text[i + 1 :]
        buf.append(text[i])
        i += 1
    raise SkillMdError(f"第 {lineno} 行: 单引号未闭合")


def _parse_scalar_token(token: str, lineno: int) -> str:
    token = token.strip()
    if not token:
        return ""
    if token[0] in "\"'":
        value, rest = _consume_quoted(token, lineno)
        if rest.strip():
            raise SkillMdError(f"第 {lineno} 行: 引号字符串后存在多余内容")
        return value
    return token


def _parse_scalar_text(text: str, lineno: int) -> str:
    if text[0] in "\"'":
        value, rest = _consume_quoted(text, lineno)
        rest = rest.strip()
        if rest and not rest.startswith("#"):
            raise SkillMdError(f"第 {lineno} 行: 标量后存在多余内容")
        return value
    match = _TRAILING_COMMENT_RE.search(text)
    if match:
        text = text[: match.start()]
    value = text.strip()
    if value in {"null", "Null", "NULL", "~"}:
        return ""
    return value


def _split_flow_items(inner: str, lineno: int) -> list[str]:
    items: list[str] = []
    buf: list[str] = []
    quote = ""
    i = 0
    while i < len(inner):
        ch = inner[i]
        if quote:
            buf.append(ch)
            if quote == '"' and ch == "\\" and i + 1 < len(inner):
                buf.append(inner[i + 1])
                i += 2
                continue
            if ch == quote:
                if quote == "'" and i + 1 < len(inner) and inner[i + 1] == "'":
                    buf.append("'")
                    i += 2
                    continue
                quote = ""
        elif ch in "\"'":
            quote = ch
            buf.append(ch)
        elif ch in "[{":
            raise SkillMdError(f"第 {lineno} 行: 仅支持扁平列表，不支持嵌套集合")
        elif ch == ",":
            items.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
        i += 1
    if quote:
        raise SkillMdError(f"第 {lineno} 行: 引号未闭合")
    tail = "".join(buf)
    if tail.strip() or items:
        items.append(tail)
    return [item.strip() for item in items if item.strip()]


def _parse_flow_list(text: str, lineno: int) -> list[str]:
    quote = ""
    close = -1
    i = 1
    while i < len(text):
        ch = text[i]
        if quote:
            if quote == '"' and ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = ""
        elif ch in "\"'":
            quote = ch
        elif ch == "[":
            raise SkillMdError(f"第 {lineno} 行: 仅支持扁平列表，不支持嵌套列表")
        elif ch == "]":
            close = i
            break
        i += 1
    if close < 0:
        raise SkillMdError(f"第 {lineno} 行: 列表缺少结束的 ]")
    tail = text[close + 1 :].strip()
    if tail and not tail.startswith("#"):
        raise SkillMdError(f"第 {lineno} 行: 列表后存在多余内容")
    inner = text[1:close].strip()
    if not inner:
        return []
    return [_parse_scalar_token(item, lineno) for item in _split_flow_items(inner, lineno)]


def _next_content(lines: list[str], start: int) -> int:
    i = start
    while i < len(lines) and (not lines[i].strip() or lines[i].lstrip().startswith("#")):
        i += 1
    return i


def _read_block_scalar(
    lines: list[str], start: int, indicator: str, chomp: str, base_line: int,
) -> tuple[str, int]:
    collected: list[str] = []
    i = start
    while i < len(lines):
        raw = lines[i]
        if raw.strip() and not raw[:1].isspace():
            break
        collected.append(raw)
        i += 1
    while collected and not collected[-1].strip():
        collected.pop()
    indents = [len(line) - len(line.lstrip(" ")) for line in collected if line.strip()]
    indent = min(indents) if indents else 0
    content = [line[indent:] if line.strip() else "" for line in collected]
    if indicator == "|":
        text = "\n".join(content)
    else:
        parts: list[str] = []
        for index, line in enumerate(content):
            if index == 0:
                parts.append(line)
            elif not line:
                parts.append("\n")
            elif not content[index - 1]:
                parts.append(line)
            else:
                parts.append(" " + line)
        text = "".join(parts)
    if chomp == "-":
        return text.rstrip("\n"), i
    if chomp == "+":
        return text + "\n", i
    return (text.rstrip("\n") + "\n" if text.strip() else ""), i


def _parse_key(token: str, lineno: int) -> str:
    token = token.strip()
    if not token:
        raise SkillMdError(f"第 {lineno} 行: 字段名不能为空")
    if token[0] in "\"'":
        value, rest = _consume_quoted(token, lineno)
        if rest.strip():
            raise SkillMdError(f"第 {lineno} 行: 字段名后存在多余内容")
        return value
    if any(ch.isspace() for ch in token):
        raise SkillMdError(f"第 {lineno} 行: 字段名不能包含空白")
    return token


def _parse_block_list(lines: list[str], start: int, indent: int, base_line: int) -> tuple[list[str], int]:
    items: list[str] = []
    i = start
    while i < len(lines):
        raw = lines[i]
        lineno = base_line + i + 1
        if not raw.strip() or raw.lstrip().startswith("#"):
            i += 1
            continue
        if "\t" in raw:
            raise SkillMdError(f"第 {lineno} 行: 不支持 Tab 缩进")
        current = len(raw) - len(raw.lstrip(" "))
        if current < indent:
            break
        if current > indent:
            raise SkillMdError(f"第 {lineno} 行: 列表项缩进无效")
        stripped = raw.strip()
        if not (stripped.startswith("- ") or stripped == "-"):
            break
        token = stripped[1:].strip()
        if token[:1] in "[{":
            raise SkillMdError(f"第 {lineno} 行: 列表项仅支持标量")
        items.append(_parse_scalar_token(token, lineno))
        i += 1
    return items, i


def _parse_block(
    lines: list[str], start: int, indent: int, base_line: int, *, depth: int = 0,
) -> tuple[dict[str, Any], int]:
    result: dict[str, Any] = {}
    i = start
    while i < len(lines):
        raw = lines[i]
        lineno = base_line + i + 1
        if not raw.strip() or raw.lstrip().startswith("#"):
            i += 1
            continue
        if "\t" in raw:
            raise SkillMdError(f"第 {lineno} 行: 不支持 Tab 缩进")
        current = len(raw) - len(raw.lstrip(" "))
        if current < indent:
            break
        if current > indent:
            raise SkillMdError(f"第 {lineno} 行: 缩进层级无效")
        stripped = raw.strip()
        if stripped.startswith("- ") or stripped == "-":
            raise SkillMdError(f"第 {lineno} 行: 此处不应出现列表项")
        colon = _find_colon(stripped)
        if colon <= 0:
            raise SkillMdError(f"第 {lineno} 行: 需要 key: value 形式")
        key = _parse_key(stripped[:colon], lineno)
        if key in result:
            raise SkillMdError(f"第 {lineno} 行: 字段 {key} 重复")
        value_text = stripped[colon + 1 :].strip()
        block = _BLOCK_SCALAR_RE.match(value_text)
        if block:
            value, i = _read_block_scalar(lines, i + 1, block.group(1), block.group(2), base_line)
            result[key] = value
            continue
        if not value_text or value_text.startswith("#"):
            j = _next_content(lines, i + 1)
            if j < len(lines):
                nxt = lines[j]
                nxt_indent = len(nxt) - len(nxt.lstrip(" "))
                nxt_stripped = nxt.strip()
                if nxt_indent > indent:
                    if nxt_stripped.startswith("- ") or nxt_stripped == "-":
                        items, i = _parse_block_list(lines, j, nxt_indent, base_line)
                        result[key] = items
                        continue
                    if depth >= 1:
                        raise SkillMdError(f"第 {base_line + j + 1} 行: metadata 仅支持一层键值")
                    nested, i = _parse_block(lines, j, nxt_indent, base_line, depth=depth + 1)
                    result[key] = nested
                    continue
            result[key] = ""
            i += 1
            continue
        if value_text.startswith("["):
            result[key] = _parse_flow_list(value_text, lineno)
        elif value_text.startswith("{"):
            raise SkillMdError(f"第 {lineno} 行: 不支持内联映射 {{...}}，请使用缩进")
        else:
            result[key] = _parse_scalar_text(value_text, lineno)
        i += 1
    return result, i


def _normalize_allowed_tools(value: Any, *, lineno: int | None = None) -> list[str]:
    where = f"第 {lineno} 行: " if lineno else ""
    if value in (None, ""):
        return []
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item).strip()]
    if not isinstance(value, str):
        raise SkillMdError(f"{where}allowed-tools 必须是列表或字符串")
    text = value.strip()
    if not text:
        return []
    if "," in text:
        return [item.strip() for item in text.split(",") if item.strip()]
    # The specification writes allowed-tools space-delimited.  Tool patterns
    # such as ``Bash(git diff:*)`` may contain spaces inside parentheses, so
    # only whitespace at parenthesis depth zero separates tools.
    tokens: list[str] = []
    buf: list[str] = []
    depth = 0
    for ch in text:
        if ch == "(":
            depth += 1
        elif ch == ")" and depth:
            depth -= 1
        if ch.isspace() and depth == 0:
            if buf:
                tokens.append("".join(buf))
                buf = []
            continue
        buf.append(ch)
    if buf:
        tokens.append("".join(buf))
    return [token for token in tokens if token]


def _validate_name(name: Any) -> str:
    if not isinstance(name, str) or not name.strip():
        raise SkillMdError("name 必填且不能为空")
    name = name.strip()
    if len(name) > NAME_MAX_LENGTH:
        raise SkillMdError(f"name 长度不能超过 {NAME_MAX_LENGTH} 个字符（当前 {len(name)}）")
    if not _NAME_RE.fullmatch(name):
        raise SkillMdError(
            "name 必须为小写 kebab-case：仅允许 [a-z0-9-]，不能以 - 开头或结尾，不能包含连续的 --"
        )
    return name


def _validate_description(description: Any) -> str:
    if not isinstance(description, str) or not description.strip():
        raise SkillMdError("description 必填且不能为空")
    description = description.strip()
    if len(description) > DESCRIPTION_MAX_LENGTH:
        raise SkillMdError(
            f"description 长度不能超过 {DESCRIPTION_MAX_LENGTH} 个字符（当前 {len(description)}）"
        )
    return description


def _optional_text(value: Any, field: str) -> str | None:
    if value is None:
        return None
    if isinstance(value, (dict, list)):
        raise SkillMdError(f"{field} 必须是字符串")
    text = str(value).strip()
    return text or None


def _validate_metadata(raw: dict[str, Any], body: str) -> dict[str, Any]:
    name = _validate_name(raw.get("name"))
    description = _validate_description(raw.get("description"))
    if not body.strip():
        raise SkillMdError("SKILL.md 正文不能为空：frontmatter 之后需要 Markdown 指令正文")
    result: dict[str, Any] = {"name": name, "description": description, "body": body.strip()}
    license_text = _optional_text(raw.get("license"), "license")
    if license_text:
        result["license"] = license_text
    compatibility = _optional_text(raw.get("compatibility"), "compatibility")
    if compatibility:
        result["compatibility"] = compatibility
    metadata = raw.get("metadata")
    if isinstance(metadata, dict):
        normalized: dict[str, str] = {}
        for key, value in metadata.items():
            if isinstance(value, list):
                normalized[str(key)] = ", ".join(str(item) for item in value)
            elif value is None:
                normalized[str(key)] = ""
            elif isinstance(value, dict):
                raise SkillMdError("metadata 仅支持一层键值")
            else:
                normalized[str(key)] = str(value)
        if normalized:
            result["metadata"] = normalized
    elif isinstance(metadata, str) and metadata.strip():
        result["metadata"] = metadata.strip()
    elif metadata not in (None, ""):
        raise SkillMdError("metadata 必须是键值映射或字符串")
    tools = _normalize_allowed_tools(raw.get("allowed-tools", raw.get("allowedTools")))
    if tools:
        result["allowedTools"] = tools
    return result


def parse_skill_md(content: str) -> dict[str, Any]:
    """Parse and validate a ``SKILL.md`` document.

    Returns ``{name, description, body, license?, compatibility?, metadata?,
    allowedTools?}``.  Raises :class:`SkillMdError` with a human readable
    (Chinese) reason when the document is invalid.
    """
    if not isinstance(content, str) or not content.strip():
        raise SkillMdError("SKILL.md 内容不能为空")
    text = content.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    start = 0
    while start < len(lines) and not lines[start].strip():
        start += 1
    if start >= len(lines) or lines[start].strip() != "---":
        raise SkillMdError("缺少 YAML frontmatter：SKILL.md 首行必须是 ---")
    end = None
    for index in range(start + 1, len(lines)):
        if lines[index].strip() in {"---", "..."}:
            end = index
            break
    if end is None:
        raise SkillMdError("YAML frontmatter 未闭合：缺少结束的 ---")
    raw, _ = _parse_block(lines[start + 1 : end], 0, 0, start + 1)
    body = "\n".join(lines[end + 1 :]).strip()
    return _validate_metadata(raw, body)


# ---------------------------------------------------------------------------
# Serialisation
# ---------------------------------------------------------------------------


def _yaml_scalar(value: Any) -> str:
    text = "" if value is None else str(value)
    if not text:
        return '""'
    if (
        text == text.strip()
        and _PLAIN_SAFE_RE.fullmatch(text)
        and ": " not in text
        and " #" not in text
        and not text.endswith(":")
        and "\t" not in text
        and text.lower() not in _RESERVED_WORDS
        and not _NUMERIC_RE.fullmatch(text)
    ):
        return text
    return json.dumps(text, ensure_ascii=False)


def _yaml_key(value: Any) -> str:
    text = str(value)
    if (
        text
        and text == text.strip()
        and _PLAIN_SAFE_RE.fullmatch(text)
        and ":" not in text
        and "\t" not in text
        and text.lower() not in _RESERVED_WORDS
        and not _NUMERIC_RE.fullmatch(text)
    ):
        return text
    return json.dumps(text, ensure_ascii=False)


def serialize_skill_md(metadata: dict[str, Any], body: str) -> str:
    """Render canonical ``SKILL.md`` text (frontmatter + body) that re-parses."""
    name = _validate_name(metadata.get("name"))
    description = _validate_description(metadata.get("description"))
    text_body = str(body or "").strip()
    if not text_body:
        raise SkillMdError("SKILL.md 正文不能为空：frontmatter 之后需要 Markdown 指令正文")
    lines = ["---", f"name: {_yaml_scalar(name)}", f"description: {_yaml_scalar(description)}"]
    license_text = _optional_text(metadata.get("license"), "license")
    if license_text:
        lines.append(f"license: {_yaml_scalar(license_text)}")
    compatibility = _optional_text(metadata.get("compatibility"), "compatibility")
    if compatibility:
        lines.append(f"compatibility: {_yaml_scalar(compatibility)}")
    meta = metadata.get("metadata")
    if isinstance(meta, dict) and meta:
        lines.append("metadata:")
        for key, value in meta.items():
            lines.append(f"  {_yaml_key(key)}: {_yaml_scalar(value)}")
    elif meta not in (None, "", {}) and not isinstance(meta, dict):
        lines.append(f"metadata: {_yaml_scalar(meta)}")
    tools = _normalize_allowed_tools(metadata.get("allowedTools"))
    if tools:
        lines.append("allowed-tools: [" + ", ".join(_yaml_scalar(tool) for tool in tools) + "]")
    lines.append("---")
    return "\n".join(lines) + "\n" + text_body + "\n"
