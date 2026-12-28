"""Citation audit: attribution mirrors user-web and verification reads real Mongo rows."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from bson import ObjectId
from fastapi import HTTPException

from _knowledge_fakes import AsyncDatabase
from app.api.routes import knowledge_citations as audit_route
from app.services import knowledge_citation_audit as audit
from app.services.knowledge_citation_audit import (
    CitationAuditError,
    answer_references,
    build_citation_audit,
    compare_anchor,
    merge_bundle_sources,
    select_answer_citations,
)

MAIN = "tenant-a"
BASE_TIME = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
SESSION_A = ObjectId()
SESSION_B = ObjectId()


@pytest.fixture
def anyio_backend():
    return "asyncio"


def _doc(doc_id, **overrides):
    data = {
        "_id": doc_id, "main_id": MAIN, "name": f"Doc {doc_id}",
        "original_filename": f"{doc_id}.pdf", "scope": "organization",
        "status": "indexed", "deleted_at": None, "active_generation_id": "gen-1",
        "knowledge_base_id": "dir-1",
    }
    data.update(overrides)
    return data


def _chunk(doc_id, chunk_id, *, generation="gen-1", **overrides):
    data = {
        "_id": f"chunk-row-{doc_id}-{chunk_id}-{generation or 'legacy'}",
        "main_id": MAIN, "document_id": doc_id, "chunk_id": chunk_id,
        "generation_id": generation, "chunk_stage": "rag", "page_no": 2,
        "deleted_at": None,
        "metadata": {"sourceAnchor": {"pageNo": 2, "tableContext": {"tableRef": "T1", "rowIndex": 1, "numRows": 3}}},
    }
    data.update(overrides)
    return data


def _source(doc_id="", chunk_id="", citation_id="", **overrides):
    data = {
        "title": "Guide", "source_name": "Internal knowledge", "source_type": "document",
        "snippet": "Snippet text", "content": "Full content",
        "document_id": doc_id, "chunk_id": chunk_id,
    }
    if citation_id:
        data["citation_id"] = citation_id
    elif doc_id and chunk_id:
        data["citation_id"] = f"{doc_id}:{chunk_id}"
    data.update(overrides)
    return data


def _answer(content, sources, *, minutes, session_id=None, main_id=MAIN, message_type="normal", role="assistant", **extra):
    return {
        "_id": ObjectId(), "message_id": str(ObjectId()), "main_id": main_id, "role": role,
        "content": content, "session_id": session_id or SESSION_A,
        "created_at": BASE_TIME + timedelta(minutes=minutes),
        "evidence_bundles": [{"id": f"evidence-{minutes}", "sources": sources}] if sources is not None else [],
        "message_type": message_type, "user_id": "user-1", **extra,
    }


async def _seed_audit_db(db):
    await db["chat_sessions"].insert_many([
        {"_id": SESSION_A, "main_id": MAIN, "title": "Leave Q&A"},
        {"_id": SESSION_B, "main_id": MAIN, "title": "Other chat"},
    ])
    await db["knowledge_documents"].insert_many([
        _doc("doc-ok", name="Leave Policy"),
        _doc("doc-personal", name="Personal Note", scope="personal", active_generation_id="gen-p"),
        _doc("doc-anchor", name="Anchor Doc", active_generation_id=""),
        _doc("doc-stale", name="Stale Doc", active_generation_id="gen-new"),
        _doc("doc-noanchor", name="No Anchor", active_generation_id="gen-2"),
        _doc("doc-foreign", main_id="tenant-b", name="Foreign"),
    ])
    await db["knowledge_document_chunks"].insert_many([
        _chunk("doc-ok", "chunk-ok"),
        _chunk("doc-ok", "chunk-candidate"),
        _chunk("doc-personal", "p-1", generation="gen-p"),
        _chunk("doc-anchor", "chunk-anchor", generation="", chunk_stage="raw", page_no=4, metadata={"sourceAnchor": {"pageNo": 4}}),
        _chunk("doc-stale", "old-chunk", generation="gen-old"),
        _chunk("doc-noanchor", "noanchor-chunk", generation="gen-2", page_no=None, metadata={}),
        _chunk("doc-foreign", "foreign-chunk"),
    ])
    await db["chat_messages"].insert_many([
        _answer(
            "Employees receive five days [1](#knowledge-source=e%3Aabc).",
            [
                _source(
                    "doc-ok", "chunk-ok", "e:abc", retrieval_channels=["original"],
                    citation_status="cited",
                    source_anchor={"pageNo": 2, "tableContext": {"tableRef": "T1", "rowIndex": 1, "numRows": 3}},
                    snippet="Five days",
                ),
                _source("doc-ok", "chunk-candidate", "e:cand", retrieval_channels=["wiki"], citation_status="candidate"),
                {"id": "web-1", "title": "Web", "source_type": "web", "source_url": "https://example.com", "snippet": "Web"},
            ],
            minutes=10,
        ),
        _answer(
            "See [1](#knowledge-source=doc-ok%3Amissing-chunk), [2](#knowledge-source=missing-doc%3Ax), "
            "[3](#knowledge-source=doc-personal%3Ap-1), [4](#knowledge-source=e%3Aghost), "
            "and [5](#knowledge-source=doc-stale%3Aold-chunk).",
            [
                _source("doc-ok", "missing-chunk", "doc-ok:missing-chunk"),
                _source("missing-doc", "x", "missing-doc:x"),
                _source("doc-personal", "p-1", "doc-personal:p-1"),
                _source("doc-stale", "old-chunk", "doc-stale:old-chunk"),
            ],
            minutes=9,
        ),
        _answer(
            "Plain answer with no knowledge links.",
            [_source("doc-ok", "chunk-ok", "e:cand2", retrieval_channels=["original"], citation_status="candidate")],
            minutes=8, session_id=SESSION_B,
        ),
        _answer(
            "Page seven [1](#knowledge-source=doc-anchor%3Achunk-anchor).",
            [_source("doc-anchor", "chunk-anchor", source_anchor={"pageNo": 7}, retrieval_channels=["original"], citation_status="cited")],
            minutes=7,
        ),
        _answer(
            "Legacy answer with sources but no inline links.",
            [_source("doc-anchor", "chunk-anchor", source_anchor={"pageNo": 4})],
            minutes=6, session_id=SESSION_B,
        ),
        _answer(
            "Unverifiable anchor [1](#knowledge-source=doc-noanchor%3Anoanchor-chunk).",
            [_source("doc-noanchor", "noanchor-chunk", source_anchor={"pageNo": 9}, retrieval_channels=["original"], citation_status="cited")],
            minutes=5,
        ),
        _answer(
            "Foreign tenant answer [1](#knowledge-source=doc-foreign%3Aforeign-chunk).",
            [_source("doc-foreign", "foreign-chunk", retrieval_channels=["original"], citation_status="cited")],
            minutes=11, main_id="tenant-b",
        ),
        _answer("Summary row that must be ignored.", [], minutes=12, message_type="context_summary"),
        _answer("User row that must be ignored.", [], minutes=13, role="user"),
    ])


@pytest.mark.anyio
async def test_audit_verifies_real_evidence_and_reports_outcomes():
    db = AsyncDatabase()
    await _seed_audit_db(db)

    result = await build_citation_audit(main_id=MAIN, limit=10, db=db)

    assert result["summary"] == {
        "answers": 6,
        "answersWithReferences": 5,
        "answersWithoutReferences": 1,
        "answersPassed": 2,
        "answersLost": 2,
        "answersUnverified": 1,
        "citations": 9,
        "passed": 2,
        "lost": 4,
        "unverified": 3,
        "candidateSources": 2,
    }
    assert result["window"] == {"limit": 10, "sessionId": "", "examinedAnswers": 6}
    assert "stored_evidence_only" in result["limitations"]
    answers = result["answers"]
    assert [item["excerpt"].split(" ")[0] for item in answers] == ["Employees", "See", "Plain", "Page", "Legacy", "Unverifiable"]
    assert answers[0]["sessionTitle"] == "Leave Q&A"
    assert all(item["sessionId"] != str(ObjectId()) for item in answers)
    assert {item["sessionTitle"] for item in answers} == {"Leave Q&A", "Other chat"}

    first = answers[0]
    assert first["outcome"] == "passed"
    assert first["citationCount"] == 1
    assert first["referenceCount"] == 1
    assert first["candidateSourceCount"] == 1
    passed = first["citations"][0]
    assert passed["citationId"] == "e:abc"
    assert passed["documentName"] == "Leave Policy"
    assert passed["status"] == "passed"
    assert passed["reason"] == ""
    assert passed["chunkId"] == "chunk-ok"
    assert passed["channels"] == ["original"]
    assert passed["attribution"] == "inline"
    assert passed["anchorStatus"] == "matched"
    assert passed["actualAnchor"]["tableContext"]["rowIndex"] == 1
    assert passed["snippet"] == "Five days"

    second = answers[1]
    assert second["outcome"] == "lost"
    assert second["citationCount"] == 5
    assert second["counts"] == {"passed": 0, "lost": 3, "unverified": 2}
    by_id = {item["citationId"]: item for item in second["citations"]}
    assert by_id["doc-ok:missing-chunk"]["status"] == "lost"
    assert by_id["doc-ok:missing-chunk"]["reason"] == "chunk_not_found_or_stale_generation"
    assert by_id["missing-doc:x"]["status"] == "lost"
    assert by_id["missing-doc:x"]["reason"] == "document_not_found_or_not_visible"
    assert by_id["doc-stale:old-chunk"]["status"] == "lost"
    assert by_id["doc-stale:old-chunk"]["reason"] == "chunk_not_found_or_stale_generation"
    assert by_id["doc-personal:p-1"]["status"] == "unverified"
    assert by_id["doc-personal:p-1"]["reason"] == "personal_scope_requires_user_context"
    assert by_id["doc-personal:p-1"]["documentName"] == "Personal Note"
    assert by_id["e:ghost"]["status"] == "unverified"
    assert by_id["e:ghost"]["reason"] == "reference_not_in_evidence_bundle"
    assert by_id["e:ghost"]["attribution"] == "unmatched_reference"

    plain = answers[2]
    assert plain["outcome"] == "no_reference"
    assert plain["citations"] == []
    assert plain["citationCount"] == 0
    assert plain["candidateSourceCount"] == 1

    mismatch = answers[3]["citations"][0]
    assert mismatch["status"] == "lost"
    assert mismatch["reason"] == "source_anchor_mismatch"
    assert mismatch["anchorStatus"] == "mismatch"
    assert mismatch["anchorMismatches"] == ["pageNo"]
    assert mismatch["citedAnchor"]["pageNo"] == 7
    assert mismatch["actualAnchor"]["pageNo"] == 4

    legacy = answers[4]["citations"][0]
    assert legacy["status"] == "passed"
    assert legacy["attribution"] == "legacy"
    assert legacy["anchorStatus"] == "matched"
    assert answers[4]["outcome"] == "passed"

    unavailable = answers[5]["citations"][0]
    assert unavailable["status"] == "unverified"
    assert unavailable["reason"] == "source_anchor_unverifiable"
    assert unavailable["anchorStatus"] == "unavailable"
    assert answers[5]["outcome"] == "unverified"


def test_compare_anchor_checks_page_table_bbox_and_source_chunks():
    actual = {
        "pageNo": 4,
        "tableContext": {"tableRef": "T1", "rowIndex": 2, "numCols": 3},
        "bboxes": [{"l": 1, "t": 2, "r": 3, "b": 4}],
        "sourceChunkIds": ["raw_1", "raw_2"],
    }
    assert compare_anchor({}, actual) == {"status": "not_provided", "mismatches": [], "unverifiable": []}
    assert compare_anchor({"pageNo": "4"}, actual)["status"] == "matched"
    assert compare_anchor({"pageNo": 5}, actual)["mismatches"] == ["pageNo"]
    table = compare_anchor({"tableContext": {"rowIndex": 1}}, actual)
    assert table["status"] == "mismatch"
    assert table["mismatches"] == ["tableContext.rowIndex"]
    assert compare_anchor({"tableContext": {"tableRef": "T1"}}, actual)["status"] == "matched"
    assert compare_anchor({"bbox": {"l": 1, "t": 2, "r": 3, "b": 4}}, actual)["status"] == "matched"
    assert compare_anchor({"bbox": {"l": 1, "t": 2, "r": 3, "b": 9}}, actual)["status"] == "mismatch"
    assert compare_anchor({"sourceChunkIds": ["raw_1"]}, actual)["status"] == "matched"
    assert compare_anchor({"sourceChunkIds": ["raw_9"]}, actual)["status"] == "mismatch"
    assert compare_anchor({"pageNo": 4}, {"tableContext": {}}) == {
        "status": "unavailable", "mismatches": [], "unverifiable": ["pageNo"]
    }


def test_answer_references_ignore_code_spans_and_dedupe():
    content = (
        "A [1](#knowledge-source=e%3Aabc) B [2](#knowledge-source=doc%3Achunk).\n"
        "```\n[3](#knowledge-source=ignored)\n```\n"
        "Inline `[4](#knowledge-source=also-ignored)` and [1](#knowledge-source=e%3Aabc)"
    )
    assert answer_references(content) == ["e:abc", "doc:chunk"]
    assert answer_references("") == []


def test_selection_matches_user_web_attribution_and_merges_bundles():
    bundles = [
        {"sources": [
            _source("doc-1", "c1", "e:one", retrieval_channels=["original"], citation_status="candidate"),
            _source("doc-1", "c2", "e:two", retrieval_channels=["wiki"], citation_status="cited"),
        ]},
        {"sources": [
            _source("doc-1", "c1", "e:one", retrieval_channels=["graph"], citation_status="cited"),
        ]},
    ]
    merged = merge_bundle_sources(bundles)
    assert len(merged) == 2
    assert merged[0]["citation_id"] == "e:one"
    assert merged[0]["retrieval_channels"] == ["original", "graph"]
    assert merged[0]["citation_status"] == "cited"

    selection = select_answer_citations("Only one [1](#knowledge-source=e%3Aone).", bundles)
    assert [source["_citation_id"] for source in selection["selected"]] == ["e:one"]
    assert [source["citation_id"] for source in selection["candidates"]] == ["e:two"]
    assert selection["unmatched_references"] == []

    legacy = select_answer_citations("No inline links.", [{"sources": [_source("doc-1", "c2", "e:two")]}])
    assert [source["_citation_id"] for source in legacy["selected"]] == ["e:two"]
    assert legacy["selected"][0]["_attribution"] == "legacy"

    status_only = select_answer_citations("No inline links.", [{"sources": [
        _source("doc-1", "c2", "e:two", citation_status="cited"),
        _source("doc-1", "c3", "e:three", citation_status="candidate"),
    ]}])
    assert [source["_citation_id"] for source in status_only["selected"]] == ["e:two"]

    model_only = select_answer_citations("Plain.", [{"sources": [
        {"source_name": "knowledge_search", "source_type": "kb", "title": "model passage", "snippet": "model-only"},
    ]}])
    assert model_only["selected"] == []
    assert model_only["candidates"] == []


@pytest.mark.anyio
async def test_audit_filters_sessions_limits_and_route_contract():
    db = AsyncDatabase()
    await db["chat_messages"].insert_many([
        _answer("A one", None, minutes=1, session_id=SESSION_A),
        _answer("A two", None, minutes=2, session_id=SESSION_A),
        _answer("A three", None, minutes=3, session_id=SESSION_A),
        _answer("B one", None, minutes=4, session_id=SESSION_B),
        _answer("Foreign", None, minutes=9, main_id="tenant-b"),
    ])

    by_session = await build_citation_audit(main_id=MAIN, limit=10, session_id=str(SESSION_A), db=db)
    assert by_session["summary"]["answers"] == 3
    assert [answer["excerpt"] for answer in by_session["answers"]] == ["A three", "A two", "A one"]
    assert all(answer["sessionId"] == str(SESSION_A) for answer in by_session["answers"])
    assert by_session["summary"]["answersWithoutReferences"] == 3

    limited = await build_citation_audit(main_id=MAIN, limit=2, db=db)
    assert limited["summary"]["answers"] == 2
    assert [answer["excerpt"] for answer in limited["answers"]] == ["B one", "A three"]
    assert limited["window"]["limit"] == 2

    clamped = await build_citation_audit(main_id=MAIN, limit=0, db=db)
    assert clamped["summary"]["answers"] == 1
    assert clamped["window"]["limit"] == 1

    with pytest.raises(CitationAuditError) as error:
        await build_citation_audit(main_id=MAIN, session_id="not-an-object-id", db=db)
    assert error.value.code == "invalid_session_id"
    assert error.value.status_code == 400


def test_audit_route_passes_tenant_and_maps_errors():
    mocked = AsyncMock(return_value={"answers": []})
    with patch.object(audit_route, "build_citation_audit", mocked):
        result = asyncio.run(_route_call({"main_id": "tenant-a"}))
    assert result == {"answers": []}
    mocked.assert_awaited_once_with(main_id="tenant-a", limit=20, session_id="")

    failure = CitationAuditError("invalid_session_id", 400, "Session id is not a valid ObjectId")
    with patch.object(audit_route, "build_citation_audit", AsyncMock(side_effect=failure)):
        with pytest.raises(HTTPException) as error:
            asyncio.run(_route_call({"main_id": "tenant-a"}))
    assert error.value.status_code == 400
    assert error.value.detail["code"] == "invalid_session_id"


async def _route_call(current_user):
    return await audit_route.get_knowledge_citation_audit(limit=20, sessionId="", current_user=current_user)
