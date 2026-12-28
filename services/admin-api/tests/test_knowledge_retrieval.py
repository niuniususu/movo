"""Admin knowledge retrieval test: real adapter path with a mocked HTTP boundary."""
from __future__ import annotations

import asyncio
import json
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.api.routes import knowledge_retrieval as retrieval_route
from app.services import knowledge_retrieval_test as retrieval
from app.services.knowledge_retrieval_test import (
    RetrievalTestError,
    RetrievalTestPayload,
    build_upstream_payload,
    run_retrieval_test,
)
from _knowledge_fakes import AsyncDatabase


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def anyio_settings(monkeypatch):
    monkeypatch.setattr(retrieval.settings, "document_processing_base_url", "http://parser.test")
    monkeypatch.setattr(retrieval.settings, "document_processing_service_token", "svc-token")
    monkeypatch.setattr(retrieval.settings, "knowledge_retrieval_test_timeout_seconds", 5.0)


def _payload(**overrides):
    data = {"query": "annual leave", "knowledgeBaseId": "dir-1", "documentIds": ["doc-1"], "topN": 5}
    data.update(overrides)
    return RetrievalTestPayload(**data)


def _upstream_response(items=None, *, total=0, mode="hybrid"):
    return {
        "query": "annual leave",
        "retrievalMode": mode,
        "topN": 5,
        "items": list(items or []),
        "total": total,
    }


def _hit(document_id, chunk_id, **overrides):
    data = {
        "generationId": "gen-1",
        "matchedBy": ["original"],
        "documentId": document_id,
        "chunkId": chunk_id,
        "chunkStage": "rag",
        "text": "Employees receive five days of annual leave.",
        "contextualText": "Travel Policy\nEmployees receive five days of annual leave.",
        "titlePath": ["Travel", "Policy"],
        "pageNo": 3,
        "contentType": "text",
        "sourceChunkIds": ["raw_000001"],
        "ordinal": 1,
        "score": 0.62,
        "distance": 0.38,
        "rerankScore": None,
        "fusionScore": 0.71,
        "matchType": "hybrid",
        "metadata": {
            "document_title": "stale metadata title",
            "sourceAnchor": {"pageNo": 3, "tableContext": {"tableRef": "T1", "rowIndex": 2}},
        },
    }
    data.update(overrides)
    return data


@pytest.mark.anyio
async def test_retrieval_calls_parser_and_returns_parsed_tenant_hits(monkeypatch, anyio_settings):
    db = AsyncDatabase()
    await db.raw.knowledge_directories.insert_one({"_id": "dir-1", "main_id": "tenant-a", "deleted_at": None})
    await db.raw.knowledge_documents.insert_many([
        {
            "_id": "doc-1", "main_id": "tenant-a", "name": "Travel Policy",
            "original_filename": "travel.pdf", "knowledge_base_id": "dir-1",
            "status": "indexed", "scope": "organization", "deleted_at": None,
        },
        {
            "_id": "doc-foreign", "main_id": "tenant-b", "name": "Foreign",
            "knowledge_base_id": "dir-1", "status": "indexed", "deleted_at": None,
        },
    ])
    monkeypatch.setattr(retrieval, "get_db", lambda: db)
    captured = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["url"] = str(request.url)
        captured["authorization"] = request.headers.get("authorization")
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(200, json=_upstream_response([
            _hit("doc-1", "g_gen-1_chunk_1"),
            _hit("doc-foreign", "chunk-foreign"),
        ], total=2))

    result = await run_retrieval_test(
        main_id="tenant-a", payload=_payload(), transport=httpx.MockTransport(handler)
    )

    assert captured["method"] == "POST"
    assert captured["url"] == "http://parser.test/api/retrieval/search"
    assert captured["authorization"] == "Bearer svc-token"
    assert captured["body"] == {
        "query": "annual leave",
        "mainId": "tenant-a",
        "userId": "",
        "knowledgeBaseId": "dir-1",
        "topN": 5,
        "filters": {"documentIds": ["doc-1"]},
    }
    assert result["retrievalMode"] == "hybrid"
    assert result["total"] == 1
    assert result["upstreamTotal"] == 2
    assert result["scope"] == {
        "knowledgeBaseId": "dir-1",
        "documentIds": ["doc-1"],
        "documentsInScope": 1,
        "indexedDocumentsInScope": 1,
    }
    assert result["diagnostics"] == {"status": "hit", "reason": "", "droppedResults": 1}
    item = result["items"][0]
    assert item["documentId"] == "doc-1"
    assert item["documentName"] == "Travel Policy"
    assert item["chunkId"] == "g_gen-1_chunk_1"
    assert item["channels"] == ["original"]
    assert item["rankScore"] == pytest.approx(0.71)
    assert item["score"] == pytest.approx(0.62)
    assert item["fusionScore"] == pytest.approx(0.71)
    assert item["sourceAnchor"] == {"pageNo": 3, "tableContext": {"tableRef": "T1", "rowIndex": 2}}
    assert item["pageNo"] == 3
    assert item["snippet"].startswith("Employees receive five days")
    assert result["durationMs"] >= 0


@pytest.mark.anyio
async def test_retrieval_rejects_scope_outside_current_tenant(monkeypatch, anyio_settings):
    db = AsyncDatabase()
    await db.raw.knowledge_directories.insert_many([
        {"_id": "dir-1", "main_id": "tenant-a", "deleted_at": None},
        {"_id": "dir-2", "main_id": "tenant-a", "deleted_at": None},
        {"_id": "dir-foreign", "main_id": "tenant-b", "deleted_at": None},
    ])
    await db.raw.knowledge_documents.insert_many([
        {"_id": "doc-1", "main_id": "tenant-a", "name": "Allowed", "knowledge_base_id": "dir-1", "status": "indexed", "scope": "organization", "deleted_at": None},
        {"_id": "doc-2", "main_id": "tenant-a", "name": "Other directory", "knowledge_base_id": "dir-2", "status": "indexed", "scope": "organization", "deleted_at": None},
        {"_id": "doc-personal", "main_id": "tenant-a", "name": "Mine", "knowledge_base_id": "dir-1", "status": "indexed", "scope": "personal", "deleted_at": None},
        {"_id": "doc-foreign", "main_id": "tenant-b", "name": "Foreign", "knowledge_base_id": "dir-1", "scope": "organization", "deleted_at": None},
        {"_id": "doc-deleted", "main_id": "tenant-a", "name": "Gone", "knowledge_base_id": "dir-1", "deleted_at": "2026-01-01"},
    ])
    monkeypatch.setattr(retrieval, "get_db", lambda: db)
    called = []

    def handler(request: httpx.Request) -> httpx.Response:
        called.append(request)
        return httpx.Response(500)

    cases = [
        {"knowledgeBaseId": "dir-foreign", "documentIds": []},
        {"knowledgeBaseId": "", "documentIds": ["doc-foreign"]},
        {"knowledgeBaseId": "", "documentIds": ["doc-personal"]},
        {"knowledgeBaseId": "", "documentIds": ["doc-deleted"]},
        {"knowledgeBaseId": "dir-1", "documentIds": ["doc-2"]},
        {"knowledgeBaseId": "missing-dir", "documentIds": []},
    ]
    for case in cases:
        with pytest.raises(RetrievalTestError) as error:
            await run_retrieval_test(
                main_id="tenant-a",
                payload=_payload(**case),
                transport=httpx.MockTransport(handler),
            )
        assert error.value.code == "knowledge_scope_not_found"
        assert error.value.status_code == 404
    assert called == []


@pytest.mark.anyio
async def test_no_hit_diagnostics_report_real_scope_counts(monkeypatch, anyio_settings):
    db = AsyncDatabase()
    monkeypatch.setattr(retrieval, "get_db", lambda: db)

    def empty_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_upstream_response([], total=0, mode="vector"))

    payload = _payload(knowledgeBaseId="", documentIds=[])

    empty = await run_retrieval_test(
        main_id="tenant-a", payload=payload, transport=httpx.MockTransport(empty_handler)
    )
    assert empty["diagnostics"]["reason"] == "scope_empty"
    assert empty["scope"]["documentsInScope"] == 0
    assert empty["items"] == []
    assert empty["retrievalMode"] == "vector"

    await db.raw.knowledge_documents.insert_one({
        "_id": "doc-parsed", "main_id": "tenant-a", "name": "Parsed only",
        "status": "parsed", "scope": "organization", "deleted_at": None,
    })
    unindexed = await run_retrieval_test(
        main_id="tenant-a", payload=payload, transport=httpx.MockTransport(empty_handler)
    )
    assert unindexed["scope"]["documentsInScope"] == 1
    assert unindexed["scope"]["indexedDocumentsInScope"] == 0
    assert unindexed["diagnostics"]["reason"] == "no_indexed_documents"

    await db.raw.knowledge_documents.insert_one({
        "_id": "doc-indexed", "main_id": "tenant-a", "name": "Indexed",
        "status": "indexed", "scope": "organization", "deleted_at": None,
    })
    no_match = await run_retrieval_test(
        main_id="tenant-a", payload=payload, transport=httpx.MockTransport(empty_handler)
    )
    assert no_match["scope"]["documentsInScope"] == 2
    assert no_match["scope"]["indexedDocumentsInScope"] == 1
    assert no_match["diagnostics"]["reason"] == "no_match"


@pytest.mark.anyio
async def test_upstream_failures_map_to_readable_error_codes(monkeypatch, anyio_settings):
    db = AsyncDatabase()
    monkeypatch.setattr(retrieval, "get_db", lambda: db)
    payload = _payload(knowledgeBaseId="", documentIds=[])

    async def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("slow parser", request=request)

    async def connect_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("parser down", request=request)

    cases = [
        (timeout_handler, "retrieval_service_timeout", 504),
        (connect_handler, "retrieval_service_unavailable", 502),
        (lambda request: httpx.Response(503, json={"detail": "vector store down"}), "retrieval_service_unavailable", 503),
        (lambda request: httpx.Response(401, json={"detail": "bad token"}), "retrieval_service_rejected", 502),
        (lambda request: httpx.Response(422, json={"detail": "bad body"}), "retrieval_request_rejected", 422),
        (lambda request: httpx.Response(200, text="not json"), "retrieval_response_invalid", 502),
        (lambda request: httpx.Response(200, json={"items": "not-a-list"}), "retrieval_response_invalid", 502),
        (lambda request: httpx.Response(200, json=[]), "retrieval_response_invalid", 502),
    ]
    for handler, code, status_code in cases:
        with pytest.raises(RetrievalTestError) as error:
            await run_retrieval_test(
                main_id="tenant-a", payload=payload, transport=httpx.MockTransport(handler)
            )
        assert error.value.code == code
        assert error.value.status_code == status_code

    monkeypatch.setattr(retrieval.settings, "document_processing_base_url", "")
    with pytest.raises(RetrievalTestError) as error:
        await run_retrieval_test(main_id="tenant-a", payload=payload)
    assert error.value.code == "retrieval_service_not_configured"
    assert error.value.status_code == 503


def test_payload_and_upstream_body_contract():
    payload = RetrievalTestPayload(
        query="  annual leave  ", knowledgeBaseId=" dir-1 ",
        documentIds=[" doc-1 ", "doc-1", "", "doc-2"], topN=5, rerank=False,
    )
    assert payload.query == "annual leave"
    assert payload.knowledgeBaseId == "dir-1"
    assert payload.documentIds == ["doc-1", "doc-2"]
    assert build_upstream_payload(payload, "tenant-a") == {
        "query": "annual leave",
        "mainId": "tenant-a",
        "userId": "",
        "knowledgeBaseId": "dir-1",
        "topN": 5,
        "filters": {"documentIds": ["doc-1", "doc-2"]},
        "rerank": False,
    }
    all_scope = build_upstream_payload(_payload(knowledgeBaseId="", documentIds=[]), "tenant-a")
    assert all_scope["knowledgeBaseId"] == ""
    assert all_scope["filters"] == {}
    for bad in ({"query": "   "}, {"query": "x", "topN": 0}, {"query": "x", "topN": 21}):
        with pytest.raises(ValidationError):
            RetrievalTestPayload(**bad)


def test_route_passes_tenant_and_maps_structured_errors():
    payload = RetrievalTestPayload(query="leave")
    ok = asyncio.run(_call_route(payload, {"main_id": "tenant-a"}, AsyncMock(return_value={"items": []})))
    assert ok == {"items": []}
    failure = RetrievalTestError("knowledge_scope_not_found", 404, "Knowledge base directory does not exist")
    with pytest.raises(HTTPException) as error:
        asyncio.run(_call_route(payload, {"main_id": "tenant-a"}, AsyncMock(side_effect=failure)))
    assert error.value.status_code == 404
    assert error.value.detail["code"] == "knowledge_scope_not_found"
    assert "tenant" not in json.dumps(error.value.detail).lower()


async def _call_route(payload, current_user, mocked):
    with patch.object(retrieval_route, "run_retrieval_test", mocked):
        result = await retrieval_route.test_knowledge_retrieval(payload, current_user)
    mocked.assert_awaited_once_with(main_id="tenant-a", payload=payload)
    return result