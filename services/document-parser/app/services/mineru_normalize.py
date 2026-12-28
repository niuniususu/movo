"""Normalize MinerU result ZIPs to MOVO's ParsedDocument data contract.

Both the official cloud API and self-hosted MinerU return a ZIP with Markdown
plus structured JSON. The exact archive member names differ slightly between
deployments; selectors here intentionally accept the documented variants.
"""
from __future__ import annotations

import io
import json
import zipfile
from typing import Any


class MinerUResultError(RuntimeError):
    pass


def _decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeError:
            continue
    return data.decode("utf-8", errors="replace")


def extract_zip_result(data: bytes) -> dict[str, Any]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError) as exc:
        raise MinerUResultError("MinerU returned an invalid ZIP archive") from exc
    names = [name for name in archive.namelist() if not name.endswith("/")]
    markdown_name = next((name for name in names if name.lower() in {"full.md", "markdown.md"}), "")
    if not markdown_name:
        markdown_name = next((name for name in names if name.lower().endswith(".md")), "")
    if not markdown_name:
        raise MinerUResultError("MinerU result ZIP contains no Markdown file")
    markdown = _decode_text(archive.read(markdown_name)).strip()
    if not markdown:
        raise MinerUResultError("MinerU returned empty Markdown")
    structured: Any = None
    structured_name = ""
    for name in sorted(names, key=lambda item: (
        0 if item.lower().endswith("content_list.json") else 1 if "structured_content" in item.lower() else 2,
    )):
        lower = name.lower()
        if not (lower.endswith("content_list.json") or lower.endswith("structured_content.json") or lower.endswith("middle_json.json")):
            continue
        try:
            structured = json.loads(_decode_text(archive.read(name)))
            structured_name = name
            break
        except (ValueError, UnicodeError):
            continue
    return {
        "markdown": markdown,
        "structured": structured,
        "structuredName": structured_name,
        "markdownName": markdown_name,
        "memberNames": names[:200],
    }


def _texts(value: Any) -> list[str]:
    if isinstance(value, str):
        value = value.strip()
        return [value] if value else []
    if isinstance(value, list):
        result: list[str] = []
        for item in value:
            if isinstance(item, str) and item.strip():
                result.append(item.strip())
            elif isinstance(item, dict) and str(item.get("text") or "").strip():
                result.append(str(item["text"]).strip())
        return result
    return []


def _block_text(item: dict[str, Any]) -> str:
    parts: list[str] = []
    for key in ("text", "table_body", "code_body", "equation", "latex"):
        raw = item.get(key)
        if isinstance(raw, str) and raw.strip():
            parts.append(raw.strip())
    for key in ("image_caption", "table_caption", "table_footnote"):
        parts.extend(_texts(item.get(key)))
    return "\n\n".join(dict.fromkeys(parts)).strip()


def _page_items(structured: Any) -> list[tuple[int, str, dict[str, Any]]]:
    pairs: list[tuple[int, str, dict[str, Any]]] = []
    if isinstance(structured, list):
        nested = bool(structured) and all(isinstance(group, list) for group in structured)
        for outer, group in enumerate(structured):
            items = group if nested and isinstance(group, list) else [group]
            for item in items:
                if not isinstance(item, dict):
                    continue
                raw_page = item.get("page_idx", item.get("page_no", outer if nested else 0))
                try:
                    page_idx = max(0, int(raw_page))
                except (TypeError, ValueError):
                    page_idx = outer if nested else 0
                pairs.append((page_idx, "content_list", item))
    elif isinstance(structured, dict):
        pages = structured.get("pages")
        if isinstance(pages, list):
            for page_index, page in enumerate(pages):
                blocks = page.get("blocks") or page.get("items") or page.get("content") or [] if isinstance(page, dict) else []
                for block in blocks if isinstance(blocks, list) else []:
                    if isinstance(block, dict):
                        pairs.append((page_index, "structured_content", block))
    return pairs


def _structured_chunks(structured: Any, provider: str, chunk_size: int, chunk_overlap: int) -> tuple[list[dict[str, Any]], int, bool]:
    from app.services.document_parsing_service import chunk_markdown

    grouped: dict[int, list[str]] = {}
    for page_idx, _source, item in _page_items(structured):
        text = _block_text(item)
        if text:
            grouped.setdefault(page_idx, []).append(text)
    if not grouped:
        return [], 0, False
    all_chunks: list[dict[str, Any]] = []
    for page_idx in sorted(grouped):
        page_text = "\n\n".join(grouped[page_idx])
        page_chunks = chunk_markdown(page_text, chunk_size, chunk_overlap)
        for chunk in page_chunks:
            chunk["metadata"] = {
                **(chunk.get("metadata") or {}),
                "parser": provider,
                "chunker": "mineru_structured",
                "sourceAnchor": {"pageNo": page_idx + 1},
            }
            chunk["parser"] = provider
            all_chunks.append(chunk)
    for index, chunk in enumerate(all_chunks):
        chunk["chunkId"] = f"raw_{index + 1:06d}"
        chunk["ordinal"] = index
    return all_chunks, max(grouped) + 1, True


def _markdown_chunks(markdown: str, provider: str, chunk_size: int, chunk_overlap: int) -> list[dict[str, Any]]:
    from app.services.document_parsing_service import chunk_markdown

    chunks = chunk_markdown(markdown, chunk_size, chunk_overlap)
    for chunk in chunks:
        chunk["metadata"] = {**(chunk.get("metadata") or {}), "parser": provider, "chunker": "markdown"}
        chunk["parser"] = provider
    return chunks


def normalize_mineru_zip(
    zip_bytes: bytes,
    *,
    provider: str,
    parser_version: str = "",
    model_version: str = "",
    chunk_size: int = 1500,
    chunk_overlap: int = 80,
) -> dict[str, Any]:
    extracted = extract_zip_result(zip_bytes)
    markdown = extracted["markdown"]
    structured = extracted["structured"]
    raw_chunks, structured_pages, anchored = _structured_chunks(structured, provider, chunk_size, chunk_overlap)
    if not raw_chunks:
        raw_chunks = _markdown_chunks(markdown, provider, chunk_size, chunk_overlap)
    page_count = structured_pages
    if not page_count and isinstance(structured, dict):
        pages = structured.get("pages")
        if isinstance(pages, list):
            page_count = len(pages)
    raw: dict[str, Any] = {
        "parser": provider,
        "parserVersion": parser_version,
        "modelVersion": model_version,
        "pages": page_count,
        "mineru": {
            "markdownFile": extracted["markdownName"],
            "structuredFile": extracted["structuredName"],
            "structuredContent": structured,
            "anchoredChunks": anchored,
        },
        "movoParseQuality": {
            "engine": provider,
            "pages": page_count,
            "markdownChars": len(markdown),
            "rawChunkCount": len(raw_chunks),
            "anchoredChunks": anchored,
        },
    }
    return {"markdown": markdown, "raw": raw, "raw_chunks": raw_chunks, "pages": page_count}
