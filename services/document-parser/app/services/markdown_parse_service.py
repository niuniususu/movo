from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

from app.domain.jobs import ParseMarkdownRequest
from app.integrations.storage import get_storage_adapter
from app.services.document_parsing_service import (
    _rag_chunk_options,
    build_rag_chunks,
    chunk_markdown,
    parse_document,
)


def _copy_source_to_path(request: ParseMarkdownRequest, source_path: Path) -> None:
    source_url = str(request.sourceUrl or "").strip()
    if source_url.startswith(("http://", "https://")):
        http_request = Request(source_url, headers={"User-Agent": "MOVO-DocumentParser/1.0"})
        with urlopen(http_request, timeout=60) as response, source_path.open("wb") as output:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                output.write(chunk)
        return

    source_storage = get_storage_adapter(request.source.storageType)
    with source_storage.open_file(request.source.storageKey) as source, source_path.open("wb") as output:
        while True:
            chunk = source.read(1024 * 1024)
            if not chunk:
                break
            output.write(chunk)


def parse_markdown_sync(request: ParseMarkdownRequest) -> dict[str, Any]:
    """Parse one stored document synchronously for runtime graph usage."""

    with tempfile.TemporaryDirectory(prefix="askai-sync-parse-") as temp_dir:
        temp_path = Path(temp_dir)
        suffix = Path(request.source.filename or request.source.storageKey).suffix or ".document"
        source_path = temp_path / f"source{suffix}"
        _copy_source_to_path(request, source_path)

        parsed = parse_document(
            source_path, request.source.filename or request.source.storageKey,
            main_id=request.mainId, parser_override=request.parser,
            chunk_size=request.chunkSize, chunk_overlap=request.chunkOverlap,
        )
    return _result_dict(parsed, request.minChunkSize, request.chunkSize, request.chunkOverlap)


def _result_dict(parsed: Any, min_chunk_size: int, chunk_size: int, chunk_overlap: int) -> dict[str, Any]:
    raw_chunks = parsed.raw_chunks if parsed.raw_chunks is not None else chunk_markdown(parsed.markdown, chunk_size, chunk_overlap)
    rag_chunks = parsed.rag_chunks if parsed.rag_chunks is not None else build_rag_chunks(
        raw_chunks, _rag_chunk_options(min_chunk_size, chunk_size, chunk_overlap),
    )
    raw = dict(parsed.raw or {})
    parser = str(raw.get("parser") or "docling").strip()
    return {
        "markdown": parsed.markdown,
        "raw": raw,
        "rawChunks": raw_chunks,
        "ragChunks": rag_chunks,
        "parser": parser,
        "markdownChars": len(parsed.markdown or ""),
    }


def parse_temp_upload(
    path: Path, filename: str, *, main_id: str = "default", parser_override: str = "",
    min_chunk_size: int = 800, chunk_size: int = 1500, chunk_overlap: int = 80,
) -> dict[str, Any]:
    """Parse an uploaded temporary file for the admin workbench without persisting artifacts."""
    parsed = parse_document(
        path, filename, main_id=main_id, parser_override=parser_override,
        chunk_size=chunk_size, chunk_overlap=chunk_overlap,
    )
    return _result_dict(parsed, min_chunk_size, chunk_size, chunk_overlap)
