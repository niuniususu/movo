"""HTML -> Markdown export helpers for editable HTML artifacts.

Pure functions, Python standard library only. Used by
GET /api/artifacts/{artifact_id}/export?format=md (see
app/api/endpoints/artifact_exports.py). No FastAPI/httpx/database imports live
here so the conversion logic can be unit-tested standalone.

Mapping: h1-h6 -> ATX headings; p/div/section -> paragraphs; br -> newline;
ul/ol/li -> nested Markdown lists; table -> GFM table (first row = header);
strong/b -> **bold**; em/i -> *italic*; del/s -> ~~strike~~; a[href] -> link;
blockquote -> "> ..." quote; pre/code -> fenced / inline code. script, style,
head, noscript, template, svg, iframe are dropped. Whitespace and blank lines
are collapsed.

``strip_scripts`` is a separate helper used before handing HTML to headless
Chrome (PDF): a blocking script (e.g. ``alert``) makes print-to-pdf hang.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from typing import Any

_TICK = chr(96)

__all__ = [
    "EXPORT_FORMATS",
    "EXPORT_MEDIA_TYPES",
    "export_filename",
    "html_to_markdown",
    "safe_export_stem",
    "strip_scripts",
]

EXPORT_FORMATS = ("md", "docx", "pdf")
EXPORT_MEDIA_TYPES = {
    "md": "text/markdown; charset=utf-8",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
}

_VOID_TAGS = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img", "input", "keygen",
    "link", "meta", "param", "source", "track", "wbr",
})
_SKIP_TAGS = frozenset({
    "script", "style", "head", "title", "noscript", "template", "svg", "canvas", "iframe",
})
_HEADINGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
_BLOCK_TAGS = frozenset({
    "html", "body", "div", "section", "article", "main", "header", "footer",
    "aside", "nav", "figure", "figcaption", "details", "summary", "address",
    "p", "hr", "ul", "ol", "menu", "li", "dl", "dt", "dd",
    "table", "caption", "thead", "tbody", "tfoot", "tr", "td", "th",
    "blockquote", "pre", "form", "fieldset", "legend", "center", "dialog",
    *_HEADINGS,
})

_WS_RE = re.compile(r"[ \t\r\n\f\v]+")


# ---------------------------------------------------------------------------
# Tiny HTML tree builder (stdlib html.parser)
# ---------------------------------------------------------------------------


class _Node:
    __slots__ = ("tag", "attrs", "children")

    def __init__(self, tag: str, attrs: dict[str, str] | None = None,
                 children: list[Any] | None = None) -> None:
        self.tag = tag
        self.attrs = attrs or {}
        self.children: list[Any] = children if children is not None else []


class _TreeBuilder(HTMLParser):
    """Build a tolerant element tree; unknown/mismatched end tags are ignored."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _Node("#document")
        self.stack: list[_Node] = [self.root]

    def _close_open(self, names: tuple[str, ...] | frozenset[str],
                    boundaries: tuple[str, ...] | frozenset[str] = ()) -> None:
        for i in range(len(self.stack) - 1, 0, -1):
            tag = self.stack[i].tag
            if tag in names:
                del self.stack[i:]
                return
            if tag in boundaries:
                return

    def _autoclose(self, tag: str) -> None:
        # <p> is implicitly closed by a following block-level start tag.
        if tag in _BLOCK_TAGS:
            self._close_open(("p",))
        if tag == "li":
            self._close_open(("li",), ("ul", "ol", "menu", "table"))
        elif tag in ("dt", "dd"):
            self._close_open(("dt", "dd"), ("dl", "table"))
        elif tag in ("td", "th"):
            self._close_open(("td", "th"), ("tr", "table", "thead", "tbody", "tfoot"))
        elif tag == "tr":
            self._close_open(("td", "th", "tr"), ("table", "thead", "tbody", "tfoot"))
        elif tag in ("thead", "tbody", "tfoot"):
            self._close_open(("td", "th", "tr", "thead", "tbody", "tfoot"), ("table",))
        elif tag == "option":
            self._close_open(("option",), ("select", "datalist", "optgroup"))

    @staticmethod
    def _attrs(attrs: list[tuple[str, str | None]]) -> dict[str, str]:
        return {str(k).lower(): ("" if v is None else str(v)) for k, v in attrs}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        self._autoclose(tag)
        node = _Node(tag, self._attrs(attrs))
        self.stack[-1].children.append(node)
        if tag not in _VOID_TAGS:
            self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        self._autoclose(tag)
        node = _Node(tag, self._attrs(attrs))
        self.stack[-1].children.append(node)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in _VOID_TAGS:
            return
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data: str) -> None:
        if data:
            self.stack[-1].children.append(data)


class _Context:
    __slots__ = ("depth",)

    def __init__(self, depth: int = 0) -> None:
        self.depth = depth


# ---------------------------------------------------------------------------
# Inline rendering
# ---------------------------------------------------------------------------


def _render_text(text: str) -> str:
    """Collapse HTML whitespace (outside <pre>) to single spaces."""
    if not text:
        return ""
    return _WS_RE.sub(" ", text.replace("\xa0", " "))


def _tidy_inline(text: str) -> str:
    if not text:
        return ""
    text = text.replace("\xa0", " ").replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    joined = "\n".join(lines)
    joined = re.sub(r"\n{3,}", "\n\n", joined)
    return joined.strip()


def _wrap_inline(inner: str, marker: str) -> str:
    if not inner:
        return ""
    match = re.match(r"^(\s*)(.*?)(\s*)$", inner, flags=re.S)
    if not match:
        return inner
    lead, core, trail = match.groups()
    if not core:
        return inner
    return f"{lead}{marker}{core}{marker}{trail}"


def _code_span(text: str) -> str:
    content = str(text or "").strip()
    if not content:
        return ""
    runs = [len(m.group(0)) for m in re.finditer(_TICK + "+", content)]
    fence = _TICK * ((max(runs) + 1) if runs else 1)
    pad = " " if content.startswith(_TICK) or content.endswith(_TICK) else ""
    return f"{fence}{pad}{content}{pad}{fence}"


def _link_target(href: str) -> str:
    dest = href.strip().replace("\r", "").replace("\n", "")
    if re.search(r"\s", dest) or "(" in dest or ")" in dest or "<" in dest or ">" in dest:
        dest = "<" + dest.replace("<", "%3C").replace(">", "%3E") + ">"
    return dest


def _render_link(node: _Node, ctx: _Context) -> str:
    inner = _render_inline_children(node, ctx)
    href = str(node.attrs.get("href") or "").strip()
    label = inner.strip()
    if not href or not label:
        return inner
    return f"[{label}]({_link_target(href)})"


def _render_image(node: _Node) -> str:
    src = str(node.attrs.get("src") or "").strip()
    if not src:
        return ""
    alt = str(node.attrs.get("alt") or "").strip().replace("\n", " ")
    return f"![{alt}]({_link_target(src)})"


def _render_inline_node(node: _Node, ctx: _Context) -> str:
    tag = node.tag
    if tag in _SKIP_TAGS:
        return ""
    if tag == "br":
        return "\n"
    if tag in ("strong", "b"):
        return _wrap_inline(_render_inline_children(node, ctx), "**")
    if tag in ("em", "i"):
        return _wrap_inline(_render_inline_children(node, ctx), "*")
    if tag in ("del", "s", "strike"):
        return _wrap_inline(_render_inline_children(node, ctx), "~~")
    if tag == "code":
        return _code_span(_render_inline_children(node, ctx))
    if tag == "a":
        return _render_link(node, ctx)
    if tag == "img":
        return _render_image(node)
    if tag in _BLOCK_TAGS:
        block = _render_block(node, ctx)
        return ("\n\n" + block + "\n\n") if block else ""
    return _render_inline_children(node, ctx)


def _render_inline_children(node: _Node, ctx: _Context) -> str:
    parts: list[str] = []
    for child in node.children:
        if isinstance(child, str):
            parts.append(_render_text(child))
        else:
            parts.append(_render_inline_node(child, ctx))
    return "".join(parts)


# ---------------------------------------------------------------------------
# Block rendering
# ---------------------------------------------------------------------------


def _render_children_blocks(children: list[Any], ctx: _Context) -> str:
    blocks: list[str] = []
    inline_buf: list[str] = []

    def flush() -> None:
        text = _tidy_inline("".join(inline_buf))
        inline_buf.clear()
        if text:
            blocks.append(text)

    for child in children:
        if isinstance(child, str):
            inline_buf.append(_render_text(child))
            continue
        if child.tag in _SKIP_TAGS:
            continue
        if child.tag in _BLOCK_TAGS:
            flush()
            rendered = _render_block(child, ctx)
            if rendered and rendered.strip():
                blocks.append(rendered)
        else:
            inline_buf.append(_render_inline_node(child, ctx))
    flush()
    return "\n\n".join(blocks)


def _collect_rows(node: _Node, rows: list[_Node]) -> None:
    for child in node.children:
        if isinstance(child, str):
            continue
        if child.tag == "tr":
            rows.append(child)
        elif child.tag in ("thead", "tbody", "tfoot"):
            _collect_rows(child, rows)


def _render_table(node: _Node, ctx: _Context) -> str:
    rows: list[_Node] = []
    _collect_rows(node, rows)
    if not rows:
        return ""
    rendered_rows: list[list[str]] = []
    for row in rows:
        cells: list[str] = []
        for cell in row.children:
            if isinstance(cell, str) or cell.tag not in ("td", "th"):
                continue
            text = _tidy_inline(_render_inline_children(cell, ctx))
            text = text.replace("\n", "<br>")
            text = re.sub(r"(<br>\s*){2,}", "<br>", text)
            text = text.replace("|", "\\|")
            cells.append(text)
        if cells:
            rendered_rows.append(cells)
    if not rendered_rows:
        return ""
    width = max(len(row) for row in rendered_rows)
    normalized = [row + [""] * (width - len(row)) for row in rendered_rows]

    def line(cells: list[str]) -> str:
        return "| " + " | ".join(cells) + " |"

    out = [line(normalized[0]), line(["---"] * width)]
    out.extend(line(row) for row in normalized[1:])
    table_md = "\n".join(out)
    caption = ""
    for child in node.children:
        if not isinstance(child, str) and child.tag == "caption":
            caption = _tidy_inline(_render_inline_children(child, ctx)).replace("\n", " ")
            if caption:
                break
    return f"{caption}\n\n{table_md}" if caption else table_md


def _collect_raw_text(node: _Node, parts: list[str]) -> None:
    for child in node.children:
        if isinstance(child, str):
            parts.append(child)
        elif child.tag in _SKIP_TAGS:
            continue
        elif child.tag == "br":
            parts.append("\n")
        else:
            _collect_raw_text(child, parts)


def _render_pre(node: _Node) -> str:
    lang = ""
    code_el: _Node | None = None
    for child in node.children:
        if not isinstance(child, str) and child.tag == "code":
            code_el = child
            break
    for el in (code_el, node):
        if el is None:
            continue
        classes = str(el.attrs.get("class") or "")
        match = re.search(r"(?:^|\s)(?:language|lang)-([A-Za-z0-9_+#.-]+)", classes)
        if match:
            lang = match.group(1)
            break
    parts: list[str] = []
    _collect_raw_text(node, parts)
    text = "".join(parts).replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    if not text.strip():
        return ""
    runs = [len(m.group(0)) for m in re.finditer(_TICK + "+", text)]
    fence = _TICK * max(3, (max(runs) + 1) if runs else 0)
    return f"{fence}{lang}\n{text}\n{fence}"


def _render_blockquote(node: _Node, ctx: _Context) -> str:
    inner = _render_children_blocks(node.children, ctx).strip("\n")
    if not inner:
        return ""
    return "\n".join(("> " + line) if line.strip() else ">" for line in inner.split("\n"))


def _render_list_item(li: _Node, ctx: _Context, depth: int, marker: str) -> str:
    child_ctx = _Context(depth + 1)
    blocks: list[str] = []
    nested: list[str] = []
    inline_buf: list[str] = []

    def flush_inline() -> None:
        text = _tidy_inline("".join(inline_buf))
        inline_buf.clear()
        if text:
            blocks.append(text)

    for child in li.children:
        if isinstance(child, str):
            inline_buf.append(_render_text(child))
            continue
        tag = child.tag
        if tag in _SKIP_TAGS:
            continue
        if tag in ("ul", "ol", "menu"):
            flush_inline()
            sub = _render_list(child, child_ctx, depth + 1)
            if sub:
                nested.append(sub)
        elif tag in _BLOCK_TAGS:
            flush_inline()
            sub_block = _render_block(child, child_ctx)
            if sub_block.strip():
                blocks.append(sub_block)
        else:
            inline_buf.append(_render_inline_node(child, ctx))
    flush_inline()

    base = "    " * depth
    prefix = base + marker
    hang = base + " " * len(marker)
    out: list[str] = []
    if blocks:
        first_lines = blocks[0].split("\n")
        out.append(prefix + first_lines[0])
        for line in first_lines[1:]:
            out.append((hang + line) if line.strip() else "")
        for block in blocks[1:]:
            out.append("")
            for line in block.split("\n"):
                out.append((hang + line) if line.strip() else "")
    else:
        out.append(prefix.rstrip())
    for sub in nested:
        out.extend(sub.split("\n"))
    return "\n".join(out)


def _render_list(node: _Node, ctx: _Context, depth: int) -> str:
    ordered = node.tag == "ol"
    try:
        number = int(str(node.attrs.get("start") or "1").strip())
    except ValueError:
        number = 1
    lines: list[str] = []
    for child in node.children:
        if isinstance(child, str) or child.tag in _SKIP_TAGS:
            continue
        if child.tag in ("ul", "ol", "menu"):
            sub = _render_list(child, ctx, depth + 1)
            if sub:
                lines.extend(sub.split("\n"))
            continue
        if child.tag != "li":
            continue
        marker = f"{number}. " if ordered else "- "
        number += 1
        lines.extend(_render_list_item(child, ctx, depth, marker).split("\n"))
    return "\n".join(lines)


def _render_block(node: _Node, ctx: _Context) -> str:
    tag = node.tag
    if tag in _HEADINGS:
        text = _tidy_inline(_render_inline_children(node, ctx))
        text = re.sub(r"\s*\n+\s*", " ", text).strip()
        if not text:
            return ""
        return "#" * int(tag[1]) + " " + text
    if tag == "hr":
        return "---"
    if tag in ("ul", "ol", "menu"):
        return _render_list(node, ctx, ctx.depth)
    if tag == "table":
        return _render_table(node, ctx)
    if tag == "blockquote":
        return _render_blockquote(node, ctx)
    if tag == "pre":
        return _render_pre(node)
    # p, div, section, article, ... and any other block container
    return _render_children_blocks(node.children, ctx)


# ---------------------------------------------------------------------------
# Public HTML -> Markdown entry point
# ---------------------------------------------------------------------------


def html_to_markdown(html: str) -> str:
    """Convert an HTML document (or fragment) to Markdown text.

    Tolerant of malformed markup: unclosed tags are implicitly closed at EOF,
    stray end tags are ignored. Returns "" for blank input and otherwise a
    Markdown string ending in a single newline.
    """
    raw = "" if html is None else str(html)
    if not raw.strip():
        return ""
    builder = _TreeBuilder()
    try:
        builder.feed(raw)
        builder.close()
    except Exception:  # noqa: BLE001 - export whatever was parsed before the error
        pass
    out = _render_children_blocks(builder.root.children, _Context())
    out = out.replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ")
    out = "\n".join(re.sub(r"[ \t]+$", "", line) for line in out.split("\n"))
    out = re.sub(r"\n{3,}", "\n\n", out).strip()
    return (out + "\n") if out else ""


# ---------------------------------------------------------------------------
# Print source (PDF via headless Chrome)
# ---------------------------------------------------------------------------

_SCRIPT_SELF_CLOSING_RE = re.compile(r"<script\b[^>]*/\s*>", re.I)
_SCRIPT_ELEMENT_RE = re.compile(r"<script\b[^>]*>.*?(?:</script\s*>|\Z)", re.I | re.S)


def strip_scripts(html: str) -> str:
    """Remove every ``<script>`` element from HTML before printing it to PDF.

    The web-infra bridge prints HTML as-is; a blocking script (e.g. ``alert``)
    or a long-running one makes Chrome's print-to-pdf hang until the bridge
    timeout. Script output has no place in a printed PDF, so drop the elements.
    """
    text = str(html or "")
    if not text:
        return ""
    text = _SCRIPT_SELF_CLOSING_RE.sub("", text)
    return _SCRIPT_ELEMENT_RE.sub("", text)


# ---------------------------------------------------------------------------
# Export filenames (pure helpers, shared with the endpoint)
# ---------------------------------------------------------------------------

_WINDOWS_RESERVED = frozenset({
    "con", "prn", "aux", "nul",
    "com1", "com2", "com3", "com4", "com5", "com6", "com7", "com8", "com9",
    "lpt1", "lpt2", "lpt3", "lpt4", "lpt5", "lpt6", "lpt7", "lpt8", "lpt9",
})


def safe_export_stem(title: str, limit: int = 80) -> str:
    """Turn an artifact title into a safe download basename stem.

    Never contains directories, control chars or Windows-reserved names, and
    has any known document extension stripped (the export format is appended
    separately). Falls back to "artifact" when nothing usable remains.
    """
    text = str(title or "").strip().replace("\\", "/").split("/")[-1]
    text = re.sub(r"[\r\n\t\x00-\x1f\x7f]+", " ", text)
    text = re.sub(r"\.(?:html?|xhtml|docx?|pdf|md|markdown|txt|xlsx?)$", "", text, flags=re.I)
    text = re.sub(r"[^\w.\-\u4e00-\u9fff]+", "-", text, flags=re.UNICODE)
    text = re.sub(r"-{2,}", "-", text).replace("..", ".")
    text = text.strip(" ._-")[:limit].strip(" ._-")
    if not text:
        text = "artifact"
    if text.lower() in _WINDOWS_RESERVED:
        text = "movo-" + text
    return text


def export_filename(title: str, fmt: str) -> str:
    """Return the safe attachment filename, e.g. (\"行程\", \"docx\") -> \"行程.docx\"."""
    suffix = str(fmt or "").strip().lower()
    if suffix not in EXPORT_FORMATS:
        raise ValueError("unsupported export format: " + suffix)
    return safe_export_stem(title) + "." + suffix
