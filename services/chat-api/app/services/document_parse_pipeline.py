"""Parse strategy for chat uploads: shared parser first, local parser fallback.

Document uploads use the document-parser parse-only contract, then fall back to
the lightweight local text/HTML/CSV path or the local ``DocumentParserService``
for binary office/PDF formats. Image uploads try the configured multimodal
vision model for OCR first; document-parser OCR is their fallback. Nothing here
writes to knowledge collections.
"""
from __future__ import annotations

import asyncio
import html as _html_lib
import logging
import re
from typing import Any

from app.services.document_processing_parse_client import document_processing_parse_client

logger = logging.getLogger(__name__)

TEXT_EXTS = {"txt", "md", "markdown"}
HTML_EXTS = {"html", "htm"}
DELIMITED_EXTS = {"csv", "tsv"}
IMAGE_EXTS = {"png", "jpg", "jpeg", "webp", "gif", "bmp", "tif", "tiff", "heic", "heif"}
LOCAL_PARSER_EXTS = {"pdf", "docx", "pptx", "xlsx", "xlsm", "xls", "csv", "tsv"}
UNSUPPORTED_ERROR_MARKERS = {"local_fallback_unsupported", "missing_DOC_PARSER_API_URL"}
FALLBACK_TIMEOUT_SECONDS = 60.0
VISION_OCR_TIMEOUT_SECONDS = 120.0

_PAGE_HEADING_RE = re.compile(r"(?m)^#{1,3}\s*Page\s+\d+\b")
_SCRIPT_STYLE_RE = re.compile(r"<(script|style)\b[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
_BLOCK_END_RE = re.compile(r"</(?:p|div|h[1-6]|li|tr|section|article|table|ul|ol|blockquote|pre)\s*>", re.IGNORECASE)
_BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_TAG_RE = re.compile(r"<[^>]+>")


def parse_ext(filename: Any, object_path: Any = "") -> str:
    token = str(filename or "").strip().lower()
    if "." in token:
        return token.rsplit(".", 1)[-1]
    name = str(object_path or "").strip().lower().rsplit("/", 1)[-1]
    return name.rsplit(".", 1)[-1] if "." in name else ""


def _decode_bytes(content: bytes) -> str:
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return content.decode(encoding)
        except (UnicodeDecodeError, UnicodeError):
            continue
    return content.decode("utf-8", errors="replace")


def _html_to_markdown(text: str) -> str:
    cleaned = _SCRIPT_STYLE_RE.sub("", str(text or ""))
    cleaned = _BR_RE.sub("\n", cleaned)
    cleaned = _BLOCK_END_RE.sub("\n", cleaned)
    cleaned = _TAG_RE.sub("", cleaned)
    cleaned = _html_lib.unescape(cleaned)
    lines = [line.strip() for line in cleaned.splitlines()]
    return "\n".join(line for line in lines if line).strip()


def _pages_from_mapping(mapping: Any) -> int:
    if not isinstance(mapping, dict):
        return 0
    pages = mapping.get("pages")
    if isinstance(pages, list) and pages:
        return len(pages)
    nested = mapping.get("structured_content")
    if isinstance(nested, dict):
        inner = nested.get("pages")
        if isinstance(inner, list) and inner:
            return len(inner)
    original = mapping.get("original_parsed_content")
    if isinstance(original, dict):
        chunks = original.get("pageChunkData")
        if isinstance(chunks, list) and chunks:
            return len(chunks)
    return 0


def _pages_from_raw_chunks(mapping: Any) -> int:
    """Page count from parser chunks; the sync parser reports rawChunks with pageNo."""
    if not isinstance(mapping, dict):
        return 0
    chunk_lists: list[Any] = [mapping.get("raw_chunks"), mapping.get("rawChunks")]
    nested = mapping.get("structured_content")
    if isinstance(nested, dict):
        chunk_lists.extend([nested.get("raw_chunks"), nested.get("rawChunks")])
    pages: set[int] = set()
    for chunks in chunk_lists:
        if not isinstance(chunks, list):
            continue
        for chunk in chunks:
            if not isinstance(chunk, dict):
                continue
            raw_page = chunk.get("pageNo")
            if raw_page is None:
                metadata = chunk.get("metadata")
                anchor = metadata.get("sourceAnchor") if isinstance(metadata, dict) else None
                raw_page = anchor.get("pageNo") if isinstance(anchor, dict) else None
            try:
                page_no = int(raw_page)
            except (TypeError, ValueError):
                continue
            if page_no > 0:
                pages.add(page_no)
    return len(pages)


def count_parse_pages(result: dict[str, Any], markdown: str) -> int:
    for candidate in (result, result.get("structured_content"), result.get("raw_response")):
        count = _pages_from_mapping(candidate)
        if count:
            return count
    for candidate in (result, result.get("structured_content"), result.get("raw_response")):
        count = _pages_from_raw_chunks(candidate)
        if count:
            return count
    headings = len(_PAGE_HEADING_RE.findall(str(markdown or "")))
    if headings:
        return headings
    return 1 if str(markdown or "").strip() else 0


def _source_document(document: dict[str, Any]) -> dict[str, Any]:
    object_path = str(document.get("_id") or document.get("object_path") or "")
    return {
        "object_path": object_path,
        "filename": str(document.get("filename") or "document"),
        "content_type": str(document.get("content_type") or ""),
        "storage_type": str(document.get("storage_type") or ""),
    }


async def _parse_primary(document: dict[str, Any], *, timeout_seconds: float) -> dict[str, Any]:
    source = _source_document(document)
    try:
        result = await document_processing_parse_client.parse_markdown(
            source, timeout_seconds=timeout_seconds,
        )
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - transport errors must fall back
        return {"ok": False, "error": f"primary_exception: {type(exc).__name__}: {str(exc)[:200]}"}
    if not isinstance(result, dict) or not result:
        return {"ok": False, "error": "document_processing_unavailable"}
    markdown = str(result.get("markdown") or "").strip()
    if result.get("ok") and markdown:
        return {
            "ok": True, "markdown": markdown, "parser": str(result.get("parser") or "document_parser"),
            "pages": count_parse_pages(result, markdown),
            "parser_version": str(result.get("parser_version") or ""),
        }
    return {"ok": False, "error": str(result.get("error") or "missing_markdown").strip() or "missing_markdown"}


async def parse_locally(document: dict[str, Any], *, timeout_seconds: float | None = None) -> dict[str, Any]:
    """Fallback parser using stored bytes; never invokes the knowledge path."""
    source = _source_document(document)
    object_path, filename = source["object_path"], source["filename"]
    content_type = source["content_type"]
    ext = parse_ext(filename, object_path)
    if content_type.lower().startswith("image/") or ext in IMAGE_EXTS:
        return {"ok": False, "unsupported": True, "error": "image_ocr_unavailable"}
    from app.utils.oss_uploader import ObjectStorageClient

    if ext in TEXT_EXTS or ext in HTML_EXTS or ext in DELIMITED_EXTS or content_type.lower().startswith("text/"):
        try:
            content = ObjectStorageClient().read_bytes(object_path)
            if not isinstance(content, (bytes, bytearray)):
                return {"ok": False, "error": "local_fallback_unreadable_object"}
            text = _decode_bytes(bytes(content))
        except Exception as exc:  # noqa: BLE001 - report, the outer path records the error
            return {"ok": False, "error": f"local_fallback_read_failed: {type(exc).__name__}: {str(exc)[:160]}"}
        if ext in HTML_EXTS:
            markdown, engine = _html_to_markdown(text), "local_html"
        elif ext in DELIMITED_EXTS:
            stripped = text.strip()
            markdown = f"```text\n{stripped}\n```" if stripped else ""
            engine = "local_delimited"
        else:
            markdown, engine = text.strip(), "local_text"
        if not markdown:
            return {"ok": False, "error": "local_fallback_empty"}
        return {
            "ok": True, "markdown": markdown, "parser": engine,
            "pages": count_parse_pages({}, markdown), "parser_version": "local",
        }
    try:
        from app.services.document_parser import DocumentParserService

        local = DocumentParserService()
        result = await local.parse_document(
            document=source, enable_ocr=False,
            timeout_seconds=min(float(timeout_seconds or FALLBACK_TIMEOUT_SECONDS), 90.0),
        )
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - dependency missing is a fallback result
        return {"ok": False, "error": f"local_parser_unavailable: {type(exc).__name__}: {str(exc)[:160]}"}
    if not isinstance(result, dict):
        return {"ok": False, "error": "local_parser_returned_no_result"}
    markdown = str(result.get("markdown") or "").strip()
    if result.get("ok") and markdown:
        return {
            "ok": True, "markdown": markdown,
            "parser": str(result.get("parser") or "local_document_parser"),
            "pages": count_parse_pages(result, markdown),
            "parser_version": str(result.get("parser_version") or ""),
        }
    error = str(result.get("error") or "local_fallback_empty").strip() or "local_fallback_empty"
    return {"ok": False, "error": error, "unsupported": error in UNSUPPORTED_ERROR_MARKERS}


def _is_image_document(document: dict[str, Any]) -> bool:
    source = _source_document(document)
    content_type = source["content_type"].lower()
    return content_type.startswith("image/") or parse_ext(source["filename"], source["object_path"]) in IMAGE_EXTS


async def resolve_vision_model(main_id: str, user_id: str) -> Any:
    """Resolve the tenant/user vision capability; isolated for tests and reuse."""
    from app.enterprise_capabilities.availability.checks import vision_model

    return await vision_model(main_id, user_id)


async def _parse_image_with_vision(document: dict[str, Any], *, timeout_seconds: float) -> dict[str, Any]:
    try:
        from app.core.config import get_settings

        if not bool(getattr(get_settings(), "USE_MULTIMODAL", False)):
            return {"ok": False, "error": "vision_disabled"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"vision_config_unavailable: {type(exc).__name__}"}
    main_id = str(document.get("main_id") or "")
    user_id = str(document.get("user_id") or "")
    try:
        model = await resolve_vision_model(main_id, user_id)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - fall through to document-parser OCR
        return {"ok": False, "error": f"vision_model_resolution_failed: {type(exc).__name__}: {str(exc)[:160]}"}
    if not isinstance(model, dict) or not model:
        return {"ok": False, "error": "vision_model_unavailable"}

    from app.llm.configured_models import reset_configured_model_context, set_configured_model_context
    from app.services.vision import vision_service

    source = _source_document(document)
    image = {
        "object_path": source["object_path"], "filename": source["filename"],
        "content_type": source["content_type"],
    }
    previous = set_configured_model_context(model)
    try:
        text = await asyncio.wait_for(
            vision_service.transcribe_image(
                image=image,
                output_spec={"main_id": main_id, "model_id": str(model.get("id") or "")},
            ),
            timeout=min(float(timeout_seconds or 0.0) or VISION_OCR_TIMEOUT_SECONDS, VISION_OCR_TIMEOUT_SECONDS),
        )
    except asyncio.TimeoutError:
        return {"ok": False, "error": "vision_ocr_timeout"}
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"vision_ocr_failed: {type(exc).__name__}: {str(exc)[:160]}"}
    finally:
        reset_configured_model_context(previous)
    markdown = str(text or "").strip()
    if not markdown:
        return {"ok": False, "error": "vision_empty_text"}
    return {
        "ok": True, "markdown": markdown, "parser": "vision_ocr", "pages": 1,
        "parser_version": str(model.get("model_name") or model.get("display_name") or ""),
    }


async def _parse_image_with_fallback(document: dict[str, Any], *, timeout_seconds: float) -> dict[str, Any]:
    vision = await _parse_image_with_vision(document, timeout_seconds=timeout_seconds)
    if vision.get("ok"):
        return {
            "status": "done", "markdown": vision["markdown"], "pages": int(vision.get("pages") or 1),
            "engine": "vision_ocr", "parser_version": str(vision.get("parser_version") or ""),
            "fallback": False, "primary_error": "",
        }
    vision_error = str(vision.get("error") or "vision_ocr_failed")
    parser = await _parse_primary(document, timeout_seconds=timeout_seconds)
    if parser.get("ok"):
        return {
            "status": "done", "markdown": parser["markdown"], "pages": int(parser.get("pages") or 0),
            "engine": str(parser.get("parser") or "document_parser")[:100],
            "parser_version": str(parser.get("parser_version") or ""),
            "fallback": True, "primary_error": vision_error[:300],
        }
    parser_error = str(parser.get("error") or "document_processing_unavailable")
    return {
        "status": "failed", "error": f"vision: {vision_error}; document_parser: {parser_error}",
        "primary_error": vision_error[:300], "fallback_error": parser_error[:300],
    }


async def parse_with_fallback(document: dict[str, Any], *, timeout_seconds: float = 180.0) -> dict[str, Any]:
    """Return ``{status, markdown?, pages?, engine?, fallback?, primary_error?}``."""
    if _is_image_document(document):
        return await _parse_image_with_fallback(document, timeout_seconds=timeout_seconds)
    primary = await _parse_primary(document, timeout_seconds=timeout_seconds)
    if primary.get("ok"):
        return {
            "status": "done", "markdown": primary["markdown"], "pages": int(primary.get("pages") or 0),
            "engine": str(primary.get("parser") or "document_parser")[:100],
            "parser_version": str(primary.get("parser_version") or ""),
            "fallback": False, "primary_error": "",
        }
    primary_error = str(primary.get("error") or "document_processing_unavailable")
    try:
        fallback = await asyncio.wait_for(
            parse_locally(document, timeout_seconds=FALLBACK_TIMEOUT_SECONDS),
            timeout=FALLBACK_TIMEOUT_SECONDS + 10.0,
        )
    except asyncio.TimeoutError:
        fallback = {"ok": False, "error": "local_fallback_timeout"}
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - fallback must never leak out
        fallback = {"ok": False, "error": f"local_fallback_exception: {type(exc).__name__}: {str(exc)[:160]}"}
    if fallback.get("ok"):
        return {
            "status": "done", "markdown": str(fallback.get("markdown") or ""),
            "pages": int(fallback.get("pages") or 0),
            "engine": str(fallback.get("parser") or "local_fallback")[:100],
            "parser_version": str(fallback.get("parser_version") or "local"),
            "fallback": True, "primary_error": primary_error[:300],
        }
    fallback_error = str(fallback.get("error") or "local_fallback_failed")
    if fallback.get("unsupported"):
        return {"status": "unsupported", "error": fallback_error, "primary_error": primary_error[:300]}
    return {
        "status": "failed", "error": f"primary: {primary_error}; fallback: {fallback_error}",
        "primary_error": primary_error[:300], "fallback_error": fallback_error[:300],
    }


__all__ = ["FALLBACK_TIMEOUT_SECONDS", "count_parse_pages", "parse_locally", "parse_with_fallback"]
