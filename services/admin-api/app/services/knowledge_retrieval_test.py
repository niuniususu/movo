"""Admin knowledge retrieval smoke test backed by the real document-parser search."""
from __future__ import annotations

import logging
import time
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.core.config import settings
from app.core.db import get_db

logger = logging.getLogger(__name__)

DOCUMENT_COLLECTION = "knowledge_documents"
DIRECTORY_COLLECTION = "knowledge_directories"
ORG_SCOPE_FILTER: dict[str, Any] = {"$or": [{"scope": "organization"}, {"scope": {"$exists": False}}]}
SNIPPET_LIMIT = 1200


class RetrievalTestError(Exception):
    """A readable failure from the admin retrieval test boundary."""

    def __init__(self, code: str, status_code: int, message: str = "") -> None:
        self.code = code
        self.status_code = status_code
        self.message = message or code
        super().__init__(self.message)


class RetrievalTestPayload(BaseModel):
    query: str = Field(min_length=1, max_length=4000)
    knowledgeBaseId: str = Field(default="", max_length=128)
    documentIds: list[str] = Field(default_factory=list, max_length=100)
    topN: int = Field(default=8, ge=1, le=20)
    rerank: bool | None = None

    @field_validator("query")
    @classmethod
    def _clean_query(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("query must not be blank")
        return cleaned

    @field_validator("knowledgeBaseId")
    @classmethod
    def _clean_knowledge_base(cls, value: str) -> str:
        return value.strip()

    @field_validator("documentIds")
    @classmethod
    def _clean_document_ids(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for raw in value:
            item = str(raw).strip()
            if item and item not in cleaned:
                cleaned.append(item)
        return cleaned


class UpstreamRetrievalItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    generationId: str = ""
    matchedBy: list[str] = Field(default_factory=list)
    documentId: str = ""
    chunkId: str = ""
    chunkStage: str = "rag"
    text: str = ""
    contextualText: str = ""
    titlePath: list[str] = Field(default_factory=list)
    pageNo: int | str | None = None
    contentType: str = "text"
    sourceChunkIds: list[str] = Field(default_factory=list)
    ordinal: int = 0
    score: float = 0
    distance: float | None = None
    rerankScore: float | None = None
    fusionScore: float | None = None
    matchType: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)


class UpstreamRetrievalResult(BaseModel):
    model_config = ConfigDict(extra="ignore")

    query: str = ""
    retrievalMode: str = "vector"
    topN: int = 0
    items: list[UpstreamRetrievalItem] = Field(default_factory=list)
    total: int = 0


def _scope_query(main_id: str, knowledge_base_id: str, document_ids: list[str]) -> dict[str, Any]:
    query: dict[str, Any] = {"main_id": main_id, "deleted_at": None, **ORG_SCOPE_FILTER}
    if knowledge_base_id:
        query["knowledge_base_id"] = knowledge_base_id
    if document_ids:
        query["_id"] = {"$in": document_ids}
    return query


def build_upstream_payload(payload: RetrievalTestPayload, main_id: str) -> dict[str, Any]:
    """Build the same search body used by chat-api's knowledge retrieval client."""
    body: dict[str, Any] = {
        "query": payload.query,
        "mainId": main_id,
        "userId": "",
        "knowledgeBaseId": payload.knowledgeBaseId,
        "topN": payload.topN,
        "filters": {"documentIds": list(payload.documentIds)} if payload.documentIds else {},
    }
    if payload.rerank is not None:
        body["rerank"] = payload.rerank
    return body


def _rank_score(item: UpstreamRetrievalItem) -> float:
    if item.rerankScore is not None:
        return float(item.rerankScore)
    if item.fusionScore is not None:
        return float(item.fusionScore)
    return float(item.score or 0)


def _serialize_hit(item: UpstreamRetrievalItem, document: dict[str, Any]) -> dict[str, Any]:
    metadata = item.metadata if isinstance(item.metadata, dict) else {}
    raw_anchor = metadata.get("sourceAnchor")
    anchor = dict(raw_anchor) if isinstance(raw_anchor, dict) else {}
    if item.pageNo is not None and anchor.get("pageNo") is None:
        anchor["pageNo"] = item.pageNo
    text = str(item.text or item.contextualText or "")
    if len(text) > SNIPPET_LIMIT:
        text = text[:SNIPPET_LIMIT].rstrip() + "…"
    document_name = str(
        document.get("name")
        or document.get("original_filename")
        or metadata.get("document_title")
        or item.documentId
    )
    return {
        "documentId": item.documentId,
        "chunkId": item.chunkId,
        "chunkStage": item.chunkStage,
        "generationId": item.generationId,
        "documentName": document_name,
        "knowledgeBaseId": str(document.get("knowledge_base_id") or ""),
        "titlePath": [str(value) for value in item.titlePath if str(value)],
        "pageNo": item.pageNo,
        "contentType": item.contentType,
        "snippet": text,
        "sourceAnchor": anchor,
        "sourceChunkIds": [str(value) for value in item.sourceChunkIds if str(value)],
        "channels": list(dict.fromkeys(str(value) for value in item.matchedBy if str(value))),
        "score": item.score,
        "distance": item.distance,
        "rerankScore": item.rerankScore,
        "fusionScore": item.fusionScore,
        "rankScore": _rank_score(item),
        "matchType": item.matchType,
        "ordinal": item.ordinal,
    }


async def _post_search(
    body: dict[str, Any],
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    timeout: float | None = None,
) -> Any:
    base_url = str(settings.document_processing_base_url or "").rstrip("/")
    if not base_url:
        raise RetrievalTestError(
            "retrieval_service_not_configured", 503, "Document processing service URL is not configured"
        )
    token = str(settings.document_processing_service_token or "")
    configured_timeout = float(
        timeout if timeout is not None else getattr(settings, "knowledge_retrieval_test_timeout_seconds", 30.0) or 30.0
    )
    request_timeout = httpx.Timeout(configured_timeout, connect=5.0)
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    try:
        async with httpx.AsyncClient(timeout=request_timeout, transport=transport) as client:
            response = await client.post(
                f"{base_url}/api/retrieval/search", json=body, headers=headers
            )
    except httpx.TimeoutException as exc:
        raise RetrievalTestError("retrieval_service_timeout", 504, "Knowledge retrieval timed out") from exc
    except httpx.HTTPError as exc:
        raise RetrievalTestError(
            "retrieval_service_unavailable", 502,
            f"Knowledge retrieval service is unavailable: {type(exc).__name__}",
        ) from exc
    if response.status_code in (401, 403):
        raise RetrievalTestError(
            "retrieval_service_rejected", 502,
            "Knowledge retrieval service rejected the service credentials",
        )
    if response.status_code == 422:
        raise RetrievalTestError(
            "retrieval_request_rejected", 422, "Knowledge retrieval service rejected the request"
        )
    if response.status_code >= 500:
        raise RetrievalTestError(
            "retrieval_service_unavailable",
            503 if response.status_code == 503 else 502,
            f"Knowledge retrieval service failed with HTTP {response.status_code}",
        )
    if response.status_code >= 400:
        raise RetrievalTestError(
            "retrieval_request_rejected", 502,
            f"Knowledge retrieval service rejected the request with HTTP {response.status_code}",
        )
    try:
        return response.json()
    except ValueError as exc:
        raise RetrievalTestError(
            "retrieval_response_invalid", 502, "Knowledge retrieval service returned invalid JSON"
        ) from exc


async def run_retrieval_test(
    *,
    main_id: str,
    payload: RetrievalTestPayload,
    transport: httpx.AsyncBaseTransport | None = None,
    timeout: float | None = None,
) -> dict[str, Any]:
    """Validate scope, call the tenant retrieval chain, and annotate the hits."""
    db = get_db()
    started = time.perf_counter()
    knowledge_base_id = payload.knowledgeBaseId
    document_ids = list(payload.documentIds)

    if knowledge_base_id:
        directory = await db[DIRECTORY_COLLECTION].find_one(
            {"_id": knowledge_base_id, "main_id": main_id, "deleted_at": None},
            {"_id": 1},
        )
        if directory is None:
            raise RetrievalTestError(
                "knowledge_scope_not_found", 404,
                "Knowledge base directory does not exist in the current tenant",
            )

    scope_query = _scope_query(main_id, knowledge_base_id, document_ids)
    if document_ids:
        found = await db[DOCUMENT_COLLECTION].find(scope_query, {"_id": 1}).to_list(length=len(document_ids) + 1)
        found_ids = {str(row.get("_id")) for row in found}
        if found_ids != set(document_ids):
            raise RetrievalTestError(
                "knowledge_scope_not_found", 404,
                "One or more documents do not exist in the selected tenant knowledge scope",
            )

    documents_in_scope = int(await db[DOCUMENT_COLLECTION].count_documents(scope_query))
    indexed_query = {**scope_query, "status": "indexed"}
    indexed_documents = int(await db[DOCUMENT_COLLECTION].count_documents(indexed_query))
    scope = {
        "knowledgeBaseId": knowledge_base_id,
        "documentIds": document_ids,
        "documentsInScope": documents_in_scope,
        "indexedDocumentsInScope": indexed_documents,
    }

    body = build_upstream_payload(payload, main_id)
    raw_response = await _post_search(body, transport=transport, timeout=timeout)
    try:
        result = UpstreamRetrievalResult.model_validate(raw_response)
    except ValidationError as exc:
        logger.warning("knowledge retrieval response invalid: %s", exc.error_count())
        raise RetrievalTestError(
            "retrieval_response_invalid", 502, "Knowledge retrieval service returned an unexpected response"
        ) from exc

    upstream_document_ids = sorted({item.documentId for item in result.items if item.documentId})
    documents: dict[str, dict[str, Any]] = {}
    if upstream_document_ids:
        rows = await db[DOCUMENT_COLLECTION].find(
            {"_id": {"$in": upstream_document_ids}, "main_id": main_id, "deleted_at": None, **ORG_SCOPE_FILTER},
            {"_id": 1, "name": 1, "original_filename": 1, "knowledge_base_id": 1},
        ).to_list(length=len(upstream_document_ids) + 1)
        documents = {str(row.get("_id")): row for row in rows}

    items: list[dict[str, Any]] = []
    dropped_results = 0
    for item in result.items:
        document = documents.get(item.documentId)
        if document is None:
            dropped_results += 1
            continue
        items.append(_serialize_hit(item, document))

    duration_ms = round((time.perf_counter() - started) * 1000)
    diagnostics: dict[str, Any] = {
        "status": "hit" if items else "no_hits",
        "reason": "",
        "droppedResults": dropped_results,
    }
    if not items:
        if documents_in_scope == 0:
            diagnostics["reason"] = "scope_empty"
        elif indexed_documents == 0:
            diagnostics["reason"] = "no_indexed_documents"
        elif dropped_results > 0:
            diagnostics["reason"] = "results_outside_tenant_scope"
        else:
            diagnostics["reason"] = "no_match"

    return {
        "query": result.query or payload.query,
        "retrievalMode": result.retrievalMode or "vector",
        "topN": payload.topN,
        "durationMs": duration_ms,
        "total": len(items),
        "upstreamTotal": result.total,
        "scope": scope,
        "diagnostics": diagnostics,
        "items": items,
    }


__all__ = [
    "RetrievalTestError",
    "RetrievalTestPayload",
    "build_upstream_payload",
    "run_retrieval_test",
]
