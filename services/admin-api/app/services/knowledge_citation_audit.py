"""Read-only verification of knowledge citations on recent assistant answers."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any
from urllib.parse import unquote
import re

from bson import ObjectId

from app.core.db import get_db

logger = logging.getLogger(__name__)

MESSAGE_COLLECTION = "chat_messages"
SESSION_COLLECTION = "chat_sessions"
DOCUMENT_COLLECTION = "knowledge_documents"
CHUNK_COLLECTION = "knowledge_document_chunks"

MAX_ANSWERS = 50
ANSWER_EXCERPT_LIMIT = 280
SNIPPET_LIMIT = 400
CHUNK_FETCH_LIMIT = 5000

KNOWLEDGE_SOURCE_TYPES = {"document", "kb"}
ANCHOR_SEMANTIC_KEYS = ("pageNo", "tableContext", "bbox", "bboxes", "sourceChunkIds")
ALLOWED_CHUNK_STAGES = {"raw", "rag", "parent"}
STAGE_RANK = {"rag": 0, "parent": 1, "raw": 2}

LIMITATIONS = [
    "organization_documents_only",
    "personal_knowledge_not_verified",
    "external_sources_excluded",
    "stored_evidence_only",
    "acl_projection_not_evaluated",
]


class CitationAuditError(Exception):
    """A readable failure from the citation audit boundary."""

    def __init__(self, code: str, status_code: int = 400, message: str = "") -> None:
        self.code = code
        self.status_code = status_code
        self.message = message or code
        super().__init__(self.message)


def _text(value: Any, limit: int = 0) -> str:
    text = str(value or "").strip()
    if limit and len(text) > limit:
        return text[:limit].rstrip()
    return text


def _iso_time(value: Any) -> str | None:
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _excerpt(value: str, limit: int = ANSWER_EXCERPT_LIMIT) -> str:
    collapsed = re.sub(r"\s+", " ", str(value or "")).strip()
    if len(collapsed) <= limit:
        return collapsed
    return collapsed[:limit].rstrip() + "…"


def answer_references(content: str) -> list[str]:
    """Extract explicit knowledge citation targets from an answer body."""
    text = re.sub(r"```[\s\S]*?```|~~~[\s\S]*?~~~|`[^`\n]*`", "", str(content or ""))
    references: list[str] = []
    for target in re.findall(r"\[[^\]\n]+\]\(#knowledge-source=([^\s)]+)\)", text):
        reference = unquote(target).strip()
        if reference and reference not in references:
            references.append(reference)
    return references


def _has_source_content(source: dict[str, Any]) -> bool:
    return bool(
        _text(source.get("title"))
        or _text(source.get("snippet"))
        or _text(source.get("content"))
        or _text(source.get("source_url"))
        or (_text(source.get("document_id")) and _text(source.get("chunk_id")))
    )


def _is_model_only_passage(source: dict[str, Any]) -> bool:
    return (
        _text(source.get("source_name")) == "knowledge_search"
        and _text(source.get("source_type")).lower() == "kb"
        and not _text(source.get("document_id"))
        and not _text(source.get("chunk_id"))
    )


def _is_empty_kb_source(source: dict[str, Any]) -> bool:
    source_type = _text(source.get("source_type")).lower()
    if source_type not in {"kb", "internal"}:
        return False
    has_locator = bool(
        _text(source.get("source_url"))
        or (_text(source.get("document_id")) and _text(source.get("chunk_id")))
    )
    has_text = bool(_text(source.get("snippet")) or _text(source.get("content")))
    if has_locator or has_text:
        return False
    title = _text(source.get("title") or source.get("source_name")).lower()
    return title in {"kb_search", "knowledge_search"}


def _source_signature(source: dict[str, Any]) -> str:
    url = _text(source.get("source_url"))
    if url:
        return f"url:{url}"
    document_id = _text(source.get("document_id"))
    chunk_id = _text(source.get("chunk_id"))
    if document_id and chunk_id:
        return f"doc:{document_id}:{chunk_id}"
    return "text:" + "|".join([
        _text(source.get("source_type")),
        _text(source.get("title")),
        _text(source.get("snippet"))[:120],
    ])


def merge_bundle_sources(bundles: Any) -> list[dict[str, Any]]:
    """Merge source rows from every stored bundle, matching the user-web merge."""
    merged: list[dict[str, Any]] = []
    positions: dict[str, int] = {}
    for bundle in list(bundles or []):
        if not isinstance(bundle, dict):
            continue
        for source in list(bundle.get("sources") or []):
            if not isinstance(source, dict):
                continue
            if not _has_source_content(source) or _is_empty_kb_source(source):
                continue
            signature = _source_signature(source)
            if signature in positions:
                existing = merged[positions[signature]]
                channels: list[str] = []
                for value in [*list(existing.get("retrieval_channels") or []), *list(source.get("retrieval_channels") or [])]:
                    if isinstance(value, str) and value and value not in channels:
                        channels.append(value)
                if channels:
                    existing["retrieval_channels"] = channels
                if source.get("citation_status") == "cited" or not existing.get("citation_status"):
                    if source.get("citation_status") is not None:
                        existing["citation_status"] = source.get("citation_status")
                if not isinstance(existing.get("source_anchor"), dict) and isinstance(source.get("source_anchor"), dict):
                    existing["source_anchor"] = source["source_anchor"]
                if existing.get("page_no") is None and source.get("page_no") is not None:
                    existing["page_no"] = source["page_no"]
                continue
            positions[signature] = len(merged)
            merged.append(dict(source))
    return merged


def _is_knowledge_source(source: dict[str, Any]) -> bool:
    source_type = _text(source.get("source_type")).lower()
    return source_type in KNOWLEDGE_SOURCE_TYPES or bool(_text(source.get("document_id")))


def select_answer_citations(content: str, bundles: Any) -> dict[str, Any]:
    """Select the knowledge citations the answer actually references."""
    sources = merge_bundle_sources(bundles)
    references = answer_references(content)
    reference_set = set(references)
    available = [source for source in sources if not _is_model_only_passage(source)]
    attributed = bool(references) or any(source.get("citation_status") is not None for source in available)
    knowledge_sources = [source for source in available if _is_knowledge_source(source)]

    selected: list[dict[str, Any]] = []
    candidates: list[dict[str, Any]] = []
    matched_references: set[str] = set()
    for source in knowledge_sources:
        document_id = _text(source.get("document_id"))
        chunk_id = _text(source.get("chunk_id"))
        citation_id = _text(source.get("citation_id") or source.get("id"))
        match_ids: set[str] = set()
        if document_id and chunk_id:
            match_ids.add(f"{document_id}:{chunk_id}")
            if citation_id:
                match_ids.add(citation_id)
        inline = bool(match_ids & reference_set)
        if attributed:
            if not document_id and not chunk_id:
                cited = source.get("citation_status") != "candidate"
            elif references:
                cited = inline
            else:
                cited = source.get("citation_status") == "cited"
        else:
            cited = True
        if not cited:
            candidates.append(source)
            continue
        matched_references.update(match_ids & reference_set)
        attribution = (
            "inline" if inline else
            "status" if source.get("citation_status") == "cited" else
            "legacy" if not attributed else
            "status"
        )
        selected.append({
            **source,
            "_attribution": attribution,
            "_citation_id": citation_id or (f"{document_id}:{chunk_id}" if document_id and chunk_id else ""),
        })

    unmatched = [reference for reference in references if reference not in matched_references]
    return {
        "selected": selected,
        "candidates": candidates,
        "references": references,
        "unmatched_references": unmatched,
    }


def _compact_anchor(anchor: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(anchor, dict):
        return {}
    compact: dict[str, Any] = {}
    for key in ("documentId", "chunkId", "generationId", "chunkStage", *ANCHOR_SEMANTIC_KEYS):
        if key not in anchor or anchor[key] in (None, "", [], {}):
            continue
        value = anchor[key]
        if isinstance(value, list):
            compact[key] = value[:5]
        else:
            compact[key] = value
    return compact


def _cited_anchor(source: dict[str, Any]) -> dict[str, Any]:
    raw = source.get("source_anchor") if isinstance(source.get("source_anchor"), dict) else {}
    anchor = dict(raw)
    if anchor.get("pageNo") is None and source.get("page_no") is not None:
        anchor["pageNo"] = source.get("page_no")
    return {
        key: anchor[key]
        for key in ANCHOR_SEMANTIC_KEYS
        if key in anchor and anchor[key] not in (None, "", [], {})
    }


def _actual_anchor(chunk: dict[str, Any]) -> dict[str, Any]:
    metadata = chunk.get("metadata") if isinstance(chunk.get("metadata"), dict) else {}
    anchor: dict[str, Any] = {}
    for key in ("sourceAnchor", "source_anchor"):
        candidate = metadata.get(key)
        if isinstance(candidate, dict):
            anchor = dict(candidate)
            break
    if anchor.get("pageNo") is None:
        page_no = chunk.get("page_no") if chunk.get("page_no") is not None else chunk.get("pageNo")
        if page_no is not None:
            anchor["pageNo"] = page_no
    if not isinstance(anchor.get("tableContext"), dict):
        table_context = metadata.get("tableContext") or metadata.get("table_context")
        if isinstance(table_context, dict):
            anchor["tableContext"] = table_context
    if not anchor.get("sourceChunkIds"):
        source_chunk_ids = chunk.get("source_chunk_ids") or chunk.get("sourceChunkIds")
        if isinstance(source_chunk_ids, list) and source_chunk_ids:
            anchor["sourceChunkIds"] = source_chunk_ids
    return anchor


def _bbox_list(value: Any) -> list[dict[str, Any]]:
    items = value if isinstance(value, list) else [value] if isinstance(value, dict) else []
    output: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        normalized: dict[str, Any] = {}
        for key in ("l", "t", "r", "b"):
            raw = item.get(key)
            if isinstance(raw, (int, float)):
                normalized[key] = round(float(raw), 2)
        if len(normalized) == 4:
            output.append(normalized)
    return output


def _values_equal(left: Any, right: Any) -> bool:
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return round(float(left), 2) == round(float(right), 2)
    return str(left).strip() == str(right).strip()


def compare_anchor(cited: dict[str, Any], actual: dict[str, Any]) -> dict[str, Any]:
    """Compare the stored citation anchor with the resolved chunk anchor."""
    if not cited:
        return {"status": "not_provided", "mismatches": [], "unverifiable": []}
    mismatches: list[str] = []
    unverifiable: list[str] = []
    for key in ANCHOR_SEMANTIC_KEYS:
        if key not in cited:
            continue
        expected = cited[key]
        found = actual.get(key)
        if key == "pageNo":
            if found is None:
                unverifiable.append(key)
            elif not _values_equal(found, expected):
                mismatches.append(key)
        elif key == "tableContext":
            if not isinstance(found, dict):
                unverifiable.append(key)
                continue
            if not isinstance(expected, dict):
                continue
            for sub_key, sub_value in expected.items():
                if sub_value in (None, "", [], {}):
                    continue
                if sub_key not in found:
                    unverifiable.append(f"{key}.{sub_key}")
                elif not _values_equal(found.get(sub_key), sub_value):
                    mismatches.append(f"{key}.{sub_key}")
        elif key in {"bbox", "bboxes"}:
            expected_boxes = _bbox_list(expected)
            found_boxes = _bbox_list(actual.get("bboxes")) + _bbox_list(actual.get("bbox"))
            if not found_boxes:
                unverifiable.append(key)
            elif expected_boxes and any(box not in found_boxes for box in expected_boxes):
                mismatches.append(key)
        elif key == "sourceChunkIds":
            expected_ids = {str(item) for item in expected if str(item)}
            found_ids = {str(item) for item in (found or []) if str(item)} if isinstance(found, list) else set()
            if not found_ids:
                unverifiable.append(key)
            elif not expected_ids.issubset(found_ids):
                mismatches.append(key)
    if mismatches:
        status = "mismatch"
    elif unverifiable:
        status = "unavailable"
    else:
        status = "matched"
    return {"status": status, "mismatches": mismatches, "unverifiable": unverifiable}


def _chunk_matches_document(chunk: dict[str, Any], document: dict[str, Any]) -> bool:
    generation = _text(document.get("active_generation_id"))
    chunk_generation = _text(chunk.get("generation_id"))
    if generation:
        return chunk_generation == generation
    return chunk_generation == ""


def _document_scope(document: dict[str, Any]) -> str:
    return _text(document.get("scope")) or "organization"


class _CitationVerifier:
    def __init__(self, *, main_id: str, documents: dict[str, dict[str, Any]], chunks: dict[tuple[str, str], dict[str, Any]]) -> None:
        self.main_id = main_id
        self.documents = documents
        self.chunks = chunks

    def verify_source(self, source: dict[str, Any]) -> dict[str, Any]:
        document_id = _text(source.get("document_id"))
        chunk_id = _text(source.get("chunk_id"))
        citation_id = _text(source.get("_citation_id") or source.get("citation_id") or source.get("id"))
        if not citation_id and document_id and chunk_id:
            citation_id = f"{document_id}:{chunk_id}"
        channels = [str(value) for value in list(source.get("retrieval_channels") or []) if str(value)]
        cited_anchor = _cited_anchor(source)
        record: dict[str, Any] = {
            "citationId": citation_id,
            "documentId": document_id,
            "chunkId": chunk_id,
            "title": _text(source.get("title"), 220),
            "documentName": "",
            "snippet": _text(source.get("snippet") or source.get("content"), SNIPPET_LIMIT),
            "channels": channels,
            "attribution": _text(source.get("_attribution")) or "status",
            "storedCitationStatus": _text(source.get("citation_status")),
            "status": "unverified",
            "reason": "",
            "anchorStatus": "not_provided",
            "anchorMismatches": [],
            "citedAnchor": _compact_anchor(cited_anchor),
            "actualAnchor": None,
            "pageNo": cited_anchor.get("pageNo"),
            "documentStatus": "",
            "chunkStage": "",
        }
        if not document_id:
            record["reason"] = "missing_document_identity"
            return record
        document = self.documents.get(document_id)
        if document is None:
            record["status"] = "lost"
            record["reason"] = "document_not_found_or_not_visible"
            return record
        record["documentName"] = _text(document.get("name") or document.get("original_filename"), 220)
        record["documentStatus"] = _text(document.get("status"))
        if _document_scope(document) == "personal":
            record["reason"] = "personal_scope_requires_user_context"
            return record
        if not chunk_id:
            record["reason"] = "missing_chunk_identity"
            return record
        chunk = self.chunks.get((document_id, chunk_id))
        if chunk is None:
            record["status"] = "lost"
            record["reason"] = "chunk_not_found_or_stale_generation"
            return record
        record["chunkStage"] = _text(chunk.get("chunk_stage")) or "rag"
        actual_anchor = _actual_anchor(chunk)
        anchor_check = compare_anchor(cited_anchor, actual_anchor)
        record["anchorStatus"] = anchor_check["status"]
        record["anchorMismatches"] = list(anchor_check["mismatches"])
        record["actualAnchor"] = _compact_anchor(actual_anchor)
        if anchor_check["status"] == "mismatch":
            record["status"] = "lost"
            record["reason"] = "source_anchor_mismatch"
            return record
        if anchor_check["status"] == "unavailable":
            record["status"] = "unverified"
            record["reason"] = "source_anchor_unverifiable"
            record["anchorMismatches"] = list(anchor_check["unverifiable"])
            return record
        record["status"] = "passed"
        record["reason"] = ""
        return record


def _unmatched_reference(reference: str) -> dict[str, Any]:
    return {
        "citationId": reference,
        "documentId": "",
        "chunkId": "",
        "title": "",
        "documentName": "",
        "snippet": "",
        "channels": [],
        "attribution": "unmatched_reference",
        "storedCitationStatus": "",
        "status": "unverified",
        "reason": "reference_not_in_evidence_bundle",
        "anchorStatus": "not_provided",
        "anchorMismatches": [],
        "citedAnchor": {},
        "actualAnchor": None,
        "pageNo": None,
        "documentStatus": "",
        "chunkStage": "",
    }


def _answer_outcome(citations: list[dict[str, Any]]) -> str:
    if not citations:
        return "no_reference"
    if any(item.get("status") == "lost" for item in citations):
        return "lost"
    if any(item.get("status") == "unverified" for item in citations):
        return "unverified"
    return "passed"


def _session_ids(rows: list[dict[str, Any]]) -> list[Any]:
    ids: list[Any] = []
    seen: set[str] = set()
    for row in rows:
        raw = row.get("session_id")
        if raw is None:
            continue
        key = str(raw)
        if key in seen:
            continue
        seen.add(key)
        if isinstance(raw, ObjectId):
            ids.append(raw)
        elif ObjectId.is_valid(key):
            ids.append(ObjectId(key))
        else:
            ids.append(key)
    return ids


async def build_citation_audit(
    *,
    main_id: str,
    limit: int = 20,
    session_id: str = "",
    db: Any | None = None,
) -> dict[str, Any]:
    """Inspect recent assistant answers and verify their knowledge citations."""
    database = db if db is not None else get_db()
    limit = max(1, min(MAX_ANSWERS, int(20 if limit is None else limit)))
    session_filter = str(session_id or "").strip()
    query: dict[str, Any] = {
        "main_id": main_id,
        "role": "assistant",
        "message_type": {"$ne": "context_summary"},
    }
    if session_filter:
        if not ObjectId.is_valid(session_filter):
            raise CitationAuditError("invalid_session_id", 400, "Session id is not a valid ObjectId")
        query["session_id"] = ObjectId(session_filter)

    cursor = (
        database[MESSAGE_COLLECTION]
        .find(query, {
            "role": 1, "content": 1, "created_at": 1, "session_id": 1, "user_id": 1,
            "evidence_bundles": 1, "seq": 1, "message_id": 1,
        })
        .sort([("created_at", -1), ("_id", -1)])
        .limit(limit)
    )
    rows = await cursor.to_list(length=limit)
    rows = [row for row in rows if isinstance(row, dict) and _text(row.get("content"))]

    session_titles: dict[str, str] = {}
    if rows:
        session_query: dict[str, Any] = {"_id": {"$in": _session_ids(rows)}, "main_id": main_id}
        sessions = await database[SESSION_COLLECTION].find(session_query, {"title": 1}).to_list(length=len(rows) + 1)
        session_titles = {str(row.get("_id")): _text(row.get("title")) for row in sessions}

    prepared: list[dict[str, Any]] = []
    for row in rows:
        selection = select_answer_citations(str(row.get("content") or ""), row.get("evidence_bundles") or [])
        prepared.append({"row": row, "selection": selection})

    wanted_document_ids = sorted({
        _text(source.get("document_id"))
        for entry in prepared
        for source in entry["selection"]["selected"]
        if _text(source.get("document_id"))
    })
    documents: dict[str, dict[str, Any]] = {}
    if wanted_document_ids:
        found_documents = await database[DOCUMENT_COLLECTION].find(
            {"main_id": main_id, "_id": {"$in": wanted_document_ids}, "deleted_at": None},
            {
                "_id": 1, "name": 1, "original_filename": 1, "scope": 1, "status": 1,
                "active_generation_id": 1, "knowledge_base_id": 1,
            },
        ).to_list(length=len(wanted_document_ids) + 1)
        documents = {str(row.get("_id")): row for row in found_documents if isinstance(row, dict)}

    organization_document_ids = sorted({
        document_id
        for document_id, document in documents.items()
        if _document_scope(document) != "personal"
})
    wanted_chunk_ids = sorted({
        _text(source.get("chunk_id"))
        for entry in prepared
        for source in entry["selection"]["selected"]
        if _text(source.get("document_id")) in organization_document_ids and _text(source.get("chunk_id"))
})
    chunks: dict[tuple[str, str], dict[str, Any]] = {}
    if organization_document_ids and wanted_chunk_ids:
        found_chunks = await database[CHUNK_COLLECTION].find(
            {
                "main_id": main_id,
                "document_id": {"$in": organization_document_ids},
                "chunk_id": {"$in": wanted_chunk_ids},
                "deleted_at": None,
            },
            {
                "document_id": 1, "chunk_id": 1, "generation_id": 1, "chunk_stage": 1,
                "page_no": 1, "pageNo": 1, "metadata": 1, "source_chunk_ids": 1,
            },
        ).to_list(length=CHUNK_FETCH_LIMIT)
        for chunk in found_chunks:
            if not isinstance(chunk, dict):
                continue
            document = documents.get(str(chunk.get("document_id")))
            if document is None or not _chunk_matches_document(chunk, document):
                continue
            stage = _text(chunk.get("chunk_stage")) or "rag"
            if stage not in ALLOWED_CHUNK_STAGES:
                continue
            key = (str(chunk.get("document_id")), str(chunk.get("chunk_id")))
            current = chunks.get(key)
            if current is None or STAGE_RANK.get(stage, 9) < STAGE_RANK.get(_text(current.get("chunk_stage")) or "rag", 9):
                chunks[key] = chunk

    verifier = _CitationVerifier(main_id=main_id, documents=documents, chunks=chunks)
    answers: list[dict[str, Any]] = []
    totals = {"passed": 0, "lost": 0, "unverified": 0}
    for entry in prepared:
        row = entry["row"]
        selection = entry["selection"]
        citations = [verifier.verify_source(source) for source in selection["selected"]]
        citations.extend(_unmatched_reference(reference) for reference in selection["unmatched_references"])
        counts = {
            "passed": sum(1 for item in citations if item["status"] == "passed"),
            "lost": sum(1 for item in citations if item["status"] == "lost"),
            "unverified": sum(1 for item in citations if item["status"] == "unverified"),
        }
        for key in totals:
            totals[key] += counts[key]
        session_key = str(row.get("session_id") or "")
        content = str(row.get("content") or "")
        answers.append({
            "id": str(row.get("_id") or ""),
            "messageId": _text(row.get("message_id")),
            "sessionId": session_key,
            "sessionTitle": session_titles.get(session_key, ""),
            "userId": _text(row.get("user_id")),
            "createdAt": _iso_time(row.get("created_at")),
            "excerpt": _excerpt(content),
            "contentLength": len(content),
            "outcome": _answer_outcome(citations),
            "citationCount": len(citations),
            "counts": counts,
            "referenceCount": len(selection["references"]),
            "candidateSourceCount": len(selection["candidates"]),
            "citations": citations,
        })

    answers_with = sum(1 for answer in answers if answer["citationCount"] > 0)
    summary = {
        "answers": len(answers),
        "answersWithReferences": answers_with,
        "answersWithoutReferences": len(answers) - answers_with,
        "answersPassed": sum(1 for answer in answers if answer["outcome"] == "passed"),
        "answersLost": sum(1 for answer in answers if answer["outcome"] == "lost"),
        "answersUnverified": sum(1 for answer in answers if answer["outcome"] == "unverified"),
        "citations": totals["passed"] + totals["lost"] + totals["unverified"],
        "passed": totals["passed"],
        "lost": totals["lost"],
        "unverified": totals["unverified"],
        "candidateSources": sum(answer["candidateSourceCount"] for answer in answers),
    }
    return {
        "generatedAt": _iso_time(datetime.now(timezone.utc)),
        "window": {"limit": limit, "sessionId": session_filter, "examinedAnswers": len(answers)},
        "summary": summary,
        "answers": answers,
        "limitations": list(LIMITATIONS),
    }


async def ensure_indexes() -> None:
    """Create the tenant/recent-answer index used by the audit query."""
    try:
        await get_db()[MESSAGE_COLLECTION].create_index([("main_id", 1), ("role", 1), ("created_at", -1)])
    except Exception:  # noqa: BLE001 - an index hint must not block startup
        logger.warning("knowledge citation audit index unavailable", exc_info=True)


__all__ = [
    "CitationAuditError",
    "answer_references",
    "build_citation_audit",
    "compare_anchor",
    "ensure_indexes",
    "merge_bundle_sources",
    "select_answer_citations",
]
