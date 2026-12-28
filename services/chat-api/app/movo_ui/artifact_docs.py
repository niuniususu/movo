"""Mongo persistence + business rules for editable HTML artifacts (T-0096).

Collections (database ``gragentic``; see t96-design §2):

* ``movo_artifacts``         — one document per artifact (current-version pointer)
* ``movo_artifact_versions`` — compatibility projections (no inline HTML for new rows)
* ``movo_artifact_comments`` — anchored comments: open -> submitted -> resolved

New artifacts use AssetHub (``app.assets``) as the canonical HTML/version store:
the HTML body lives in local/OSS object storage via an AssetVersion, while the
rows above remain the projection read by the legacy artifact/comments APIs.
Rows created before the migration keep inline HTML and are read as before; the
backfill CLI moves them without changing their public IDs or versions.

All reads/writes are scoped by ``main_id``; end-user callers additionally pass
``user_id`` so one user can never touch another user's artifacts.  Domain
failures raise :class:`ArtifactError` (``code`` / ``status_code`` / ``extra``)
which the REST layer maps to ``HTTPException(status, detail={code, message})``.
"""

from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Any

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from app.assets import hub as asset_hub
from app.assets.urls import refresh_html_urls
from app.core.db import get_db
from app.movo_ui.protocol import PROTOCOL_VERSION, compact_json

logger = logging.getLogger(__name__)

ARTIFACTS = "movo_artifacts"
VERSIONS = "movo_artifact_versions"
COMMENTS = "movo_artifact_comments"

MAX_HTML_CHARS = 250_000
MAX_TITLE_CHARS = 200
MAX_SUMMARY_CHARS = 2000
MAX_COMMENT_CHARS = 2000
MAX_SELECTOR_CHARS = 500
MAX_ANCHOR_TEXT_CHARS = 500
MAX_UNRESOLVED_COMMENTS = 500
MAX_LIST_LIMIT = 200
MAX_COMMENT_BATCH = 500
DEFAULT_USER_SUMMARY = "手动编辑"
UNRESOLVED_STATUSES = ("open", "submitted")

ARTIFACT_ID_RE = re.compile(r"^art_[0-9a-f]{16}$")
COMMENT_ID_RE = re.compile(r"^artc_[0-9a-f]{16,64}$")

_MESSAGES = {
    "artifact_not_found": "artifact not found",
    "version_not_found": "artifact version not found",
    "version_conflict": "baseVersion does not match the current version",
    "invalid_html": "html must be a non-empty string of at most 250000 chars",
    "invalid_base_version": "baseVersion must be an integer",
    "invalid_version": "version must be an integer within 1..currentVersion",
    "invalid_kind": "only kind=html is supported",
    "invalid_comment": "comment must be a non-empty string",
    "comment_too_long": "comment must be at most 2000 chars",
    "invalid_anchor": "anchor must be {selector,text,rect:{x,y,w,h}} within limits",
    "comment_not_found": "comment not found",
    "comment_not_open": "comment is not open",
    "comment_not_open_or_missing": "all comments must be open",
    "invalid_comment_ids": "commentIds must be a non-empty array of comment ids",
    "too_many_comments": "too many unresolved comments for this artifact (max 500)",
}


class ArtifactError(Exception):
    """Domain error carried to the REST layer as ``detail={code,message,**extra}``."""

    def __init__(self, code: str, status_code: int = 400, message: str | None = None, **extra: Any) -> None:
        super().__init__(code)
        self.code = code
        self.status_code = status_code
        self.message = message or _MESSAGES.get(code, code)
        self.extra = extra


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _utc(value: Any) -> datetime | None:
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def iso(value: Any) -> str | None:
    moment = _utc(value)
    return moment.isoformat() if moment is not None else None


# ---------------------------------------------------------------------------
# Indexes
# ---------------------------------------------------------------------------


async def ensure_indexes(db: Any = None) -> None:
    """Create the three collections' indexes (idempotent; called at startup)."""
    database = db if db is not None else get_db()
    await database[ARTIFACTS].create_index(
        [("main_id", 1), ("session_id", 1), ("updated_at", -1)],
        name="movo_artifacts_session_updated",
    )
    await database[VERSIONS].create_index(
        [("artifact_id", 1), ("version", 1)],
        unique=True,
        name="movo_artifact_versions_artifact_version",
    )
    await database[COMMENTS].create_index(
        [("artifact_id", 1), ("status", 1)],
        name="movo_artifact_comments_artifact_status",
    )
    await database[COMMENTS].create_index(
        [("main_id", 1), ("session_id", 1)],
        name="movo_artifact_comments_session",
    )
    # HTML artifacts are deliverables in the unified asset ledger; their bytes
    # live in local/OSS object storage rather than as a duplicate Mongo field.
    await asset_hub.get_hub().ensure_indexes(database)


# ---------------------------------------------------------------------------
# Public views
# ---------------------------------------------------------------------------


def artifact_public(doc: dict[str, Any], *, detail: bool = False) -> dict[str, Any]:
    """List item (default) or detail ``artifact`` block (camelCase wire shape)."""
    out: dict[str, Any] = {
        "artifactId": doc.get("_id") or "",
        "title": doc.get("title") or "",
        "kind": doc.get("kind") or "html",
        "currentVersion": int(doc.get("current_version") or 0),
        "lastAuthor": doc.get("last_author") or "agent",
        "latestSummary": doc.get("latest_summary") or "",
    }
    if detail:
        out["createdAt"] = iso(doc.get("created_at"))
        out["updatedAt"] = iso(doc.get("updated_at"))
    else:
        out["updatedAt"] = iso(doc.get("updated_at"))
    return out


def version_public(doc: dict[str, Any], *, with_html: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {
        "version": int(doc.get("version") or 0),
        "author": doc.get("author") or "agent",
        "summary": doc.get("summary") or "",
        "createdAt": iso(doc.get("created_at")),
    }
    if with_html:
        out["html"] = doc.get("html") or ""
    return out


def comment_public(doc: dict[str, Any], *, brief: bool = False) -> dict[str, Any]:
    """Comment wire shape; ``brief`` is the POST /comments response subset."""
    out: dict[str, Any] = {
        "id": doc.get("_id") or "",
        "version": int(doc.get("version") or 0),
        "anchor": doc.get("anchor") if isinstance(doc.get("anchor"), dict) else {},
        "comment": doc.get("comment") or "",
        "status": doc.get("status") or "open",
        "createdAt": iso(doc.get("created_at")),
    }
    if not brief:
        out["batchId"] = doc.get("batch_id")
        out["resolvedVersion"] = doc.get("resolved_version")
    return out


def public_artifact_directive(artifact: dict[str, Any], version: dict[str, Any]) -> dict[str, Any]:
    """Public ``payload.ui`` directive for an artifact version (never contains html)."""
    return {
        "v": PROTOCOL_VERSION,
        "type": "artifact",
        "artifactId": artifact.get("_id") or "",
        "title": artifact.get("title") or "",
        "version": int(version.get("version") or 0),
        "kind": artifact.get("kind") or "html",
        "author": version.get("author") or "agent",
        "status": "ready",
    }


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------


def _validate_html(html: Any) -> str:
    if not isinstance(html, str) or not html.strip():
        raise ArtifactError("invalid_html", 400)
    if len(html) > MAX_HTML_CHARS:
        raise ArtifactError("invalid_html", 400)
    return html


def _clean_title(title: Any, default: str = "未命名文档") -> str:
    text = str(title or "").strip()
    return (text or default)[:MAX_TITLE_CHARS]


def _clean_summary(summary: Any, default: str = "") -> str:
    if summary is None:
        return default
    text = str(summary).strip()
    return text[:MAX_SUMMARY_CHARS] if text else default


def _validate_anchor(anchor: Any) -> dict[str, Any]:
    if not isinstance(anchor, dict):
        raise ArtifactError("invalid_anchor", 400)
    selector = anchor.get("selector", "")
    text = anchor.get("text", "")
    if not isinstance(selector, str) or len(selector) > MAX_SELECTOR_CHARS:
        raise ArtifactError("invalid_anchor", 400)
    if not isinstance(text, str) or len(text) > MAX_ANCHOR_TEXT_CHARS:
        raise ArtifactError("invalid_anchor", 400)
    rect = anchor.get("rect")
    if not isinstance(rect, dict):
        raise ArtifactError("invalid_anchor", 400)
    clean_rect: dict[str, float] = {}
    for key in ("x", "y", "w", "h"):
        value = rect.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ArtifactError("invalid_anchor", 400)
        clean_rect[key] = max(0.0, min(1.0, float(value)))
    return {"selector": selector, "text": text, "rect": clean_rect}


def _scope_query(*, main_id: str, user_id: str | None = None) -> dict[str, Any]:
    query: dict[str, Any] = {"main_id": main_id}
    if user_id is not None:
        query["user_id"] = user_id
    return query


async def _require_artifact(
    artifact_id: Any, *, main_id: str, user_id: str | None = None
) -> dict[str, Any]:
    if not isinstance(artifact_id, str) or not ARTIFACT_ID_RE.match(artifact_id):
        raise ArtifactError("artifact_not_found", 404)
    doc = await get_db()[ARTIFACTS].find_one({"_id": artifact_id, **_scope_query(main_id=main_id, user_id=user_id)})
    if doc is None:
        raise ArtifactError("artifact_not_found", 404)
    return doc


# ---------------------------------------------------------------------------
# Reads
# ---------------------------------------------------------------------------


async def list_artifacts(
    *,
    main_id: str,
    user_id: str | None = None,
    session_id: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    query = _scope_query(main_id=main_id, user_id=user_id)
    if session_id:
        query["session_id"] = session_id
    bounded = max(1, min(int(limit or 100), MAX_LIST_LIMIT))
    cursor = (
        get_db()[ARTIFACTS]
        .find(query)
        .sort([("updated_at", -1), ("_id", -1)])
        .limit(bounded)
    )
    return [doc async for doc in cursor]


async def get_artifact(
    artifact_id: str, *, main_id: str, user_id: str | None = None
) -> dict[str, Any]:
    return await _require_artifact(artifact_id, main_id=main_id, user_id=user_id)


async def get_version(
    artifact_id: str, version: int, *, main_id: str, user_id: str | None = None
) -> tuple[dict[str, Any], dict[str, Any]]:
    artifact = await _require_artifact(artifact_id, main_id=main_id, user_id=user_id)
    try:
        version_no = int(version)
    except (TypeError, ValueError):
        raise ArtifactError("version_not_found", 404)
    if isinstance(version, bool) or version_no < 1:
        raise ArtifactError("version_not_found", 404)
    doc = await get_db()[VERSIONS].find_one({"artifact_id": artifact["_id"], "version": version_no})
    if doc is None:
        raise ArtifactError("version_not_found", 404)
    if not doc.get("html"):
        # New artifacts keep only metadata/projection rows in Mongo. Hydrate the
        # canonical HTML from AssetHub's object storage for every existing
        # consumer (version API, download, exports, comments).
        asset_id = str(artifact.get("asset_id") or "")
        if asset_id:
            try:
                raw = await asset_hub.get_hub().read_content(
                    asset_id, version_no, main_id=main_id, user_id=user_id,
                )
                doc = {**doc, "html": refresh_html_urls(raw.decode("utf-8", errors="replace"))}
            except asset_hub.AssetError as exc:
                raise ArtifactError("version_not_found", 404) from exc
    elif doc.get("html"):
        # Legacy inline HTML can also embed signed image URLs; refresh on read.
        doc = {**doc, "html": refresh_html_urls(str(doc.get("html") or ""))}
    return artifact, doc


async def list_versions(artifact_id: str) -> list[dict[str, Any]]:
    cursor = get_db()[VERSIONS].find({"artifact_id": artifact_id}).sort([("version", -1)])
    return [doc async for doc in cursor]


async def list_comments(artifact_id: str) -> list[dict[str, Any]]:
    cursor = (
        get_db()[COMMENTS]
        .find({"artifact_id": artifact_id})
        .sort([("created_at", 1), ("_id", 1)])
    )
    return [doc async for doc in cursor]


async def get_artifact_detail(
    artifact_id: str, *, main_id: str, user_id: str | None = None
) -> dict[str, Any]:
    """``GET /artifacts/{id}`` payload (artifact meta + versions + comments, no html)."""
    artifact = await _require_artifact(artifact_id, main_id=main_id, user_id=user_id)
    versions = await list_versions(artifact["_id"])
    comments = await list_comments(artifact["_id"])
    return {
        "artifact": artifact_public(artifact, detail=True),
        "versions": [version_public(doc) for doc in versions],
        "comments": [comment_public(doc) for doc in comments],
    }


# ---------------------------------------------------------------------------
# Version writes
# ---------------------------------------------------------------------------


async def _append_version(
    artifact_id: str,
    *,
    main_id: str,
    user_id: str | None,
    html: str,
    author: str,
    summary: str,
    base_version: int | None,
    title: str | None = None,
    message_id: str | None = None,
    tool_call_id: str | None = None,
    expected_current: int | None = None,
    now: datetime | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Append ``current_version + 1`` atomically.

    The version row is inserted first (the unique ``(artifact_id, version)``
    index resolves concurrent writers); the artifact head is then moved with a
    CAS on ``current_version``.  A writer that loses the CAS withdraws its own
    version row and retries against the new head.  With ``expected_current``
    (manual saves) a moved head is reported as ``version_conflict``.
    """
    moment = now or _now()
    database = get_db()
    asset_id = str((await database[ARTIFACTS].find_one({
        "_id": artifact_id, "main_id": main_id,
    }) or {}).get("asset_id") or "")
    if asset_id:
        # AssetHub is the version authority for new-style artifacts. Mongo's
        # artifact/version rows are compatibility projections for the existing
        # comments/history APIs.
        updated_asset, asset_version = await asset_hub.get_hub().add_version(
            asset_id,
            main_id=main_id,
            user_id=user_id,
            content=html,
            author=author,
            summary=summary,
            title=title,
            expected_version=expected_current,
            base_version=base_version,
            message_id=message_id,
            tool_call_id=tool_call_id,
            producer={"type": "artifact-editor", "name": author},
        )
        new_version = int(asset_version["version"])
        projection: dict[str, Any] = {
            "_id": f"artv_{uuid.uuid4().hex}",
            "artifact_id": artifact_id,
            "version": new_version,
            "asset_id": asset_id,
            "object_key": asset_version.get("object_key") or "",
            "sha256": asset_version.get("sha256") or "",
            "size": int(asset_version.get("size") or 0),
            "mime": asset_version.get("mime") or "text/html; charset=utf-8",
            "filename": asset_version.get("filename") or "",
            "author": author,
            "summary": summary,
            "created_at": moment,
            "base_version": base_version,
            "message_id": message_id,
            "tool_call_id": tool_call_id,
        }
        try:
            await database[VERSIONS].insert_one(projection)
        except DuplicateKeyError:
            # A concurrent projection already wrote this version; the asset is
            # still the authority and the read path stays correct.
            pass
        sets: dict[str, Any] = {
            "current_version": new_version,
            "last_author": author,
            "latest_summary": summary,
            "updated_at": moment,
            "sha256": asset_version.get("sha256") or "",
            "size": int(asset_version.get("size") or 0),
        }
        if title:
            sets["title"] = updated_asset.get("title") or title
        updated = await database[ARTIFACTS].find_one_and_update(
            {"_id": artifact_id, "main_id": main_id},
            {"$set": sets},
            return_document=ReturnDocument.AFTER,
        )
        if updated is None:
            raise ArtifactError("artifact_not_found", 404)
        return updated, projection
    for _ in range(8):
        scope: dict[str, Any] = {"_id": artifact_id, "main_id": main_id}
        if user_id is not None:
            scope["user_id"] = user_id
        artifact = await database[ARTIFACTS].find_one(scope)
        if artifact is None:
            raise ArtifactError("artifact_not_found", 404)
        current = int(artifact.get("current_version") or 0)
        if expected_current is not None and current != expected_current:
            raise ArtifactError("version_conflict", 409, currentVersion=current)
        new_version = current + 1
        version_doc: dict[str, Any] = {
            "_id": f"artv_{uuid.uuid4().hex}",
            "artifact_id": artifact_id,
            "version": new_version,
            "html": html,
            "author": author,
            "summary": summary,
            "created_at": moment,
            "base_version": base_version,
            "message_id": message_id,
            "tool_call_id": tool_call_id,
        }
        try:
            await database[VERSIONS].insert_one(version_doc)
        except DuplicateKeyError:
            # Another writer took this version number; re-read the head.
            continue
        sets: dict[str, Any] = {
            "current_version": new_version,
            "last_author": author,
            "latest_summary": summary,
            "updated_at": moment,
        }
        if title:
            sets["title"] = title
        updated = await database[ARTIFACTS].find_one_and_update(
            {"_id": artifact_id, "main_id": main_id, "current_version": current},
            {"$set": sets},
            return_document=ReturnDocument.AFTER,
        )
        if updated is not None:
            return updated, version_doc
        # Lost the head CAS: withdraw our version row and retry.
        await database[VERSIONS].delete_one({"_id": version_doc["_id"]})
    raise ArtifactError("version_conflict", 409, currentVersion=current)


async def create_or_update_artifact(
    ctx: Any,
    *,
    title: str,
    kind: str = "html",
    html: str,
    summary: str = "",
    artifact_id: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Agent-side ``artifact`` directive: create (version 1) or append a version.

    With ``artifact_id`` the artifact must belong to the same
    ``main_id`` + ``user_id`` + ``session_id``; otherwise ``artifact_not_found``
    is raised (the service logs it and returns ``None`` — the turn is not
    blocked).  After an agent version is saved, submitted comments anchored to
    ``version <= new version`` are marked resolved.
    """
    if kind != "html":
        raise ArtifactError("invalid_kind", 400)
    clean_html = _validate_html(html)
    clean_title = _clean_title(title)
    clean_summary = _clean_summary(summary, "")
    moment = _now()
    database = get_db()
    main_id = str(getattr(ctx, "main_id", "") or "")
    user_id = str(getattr(ctx, "user_id", "") or "")
    session_id = str(getattr(ctx, "session_id", "") or "")
    message_id = getattr(ctx, "message_id", None)
    tool_call_id = getattr(ctx, "tool_call_id", None)

    if artifact_id:
        existing = await database[ARTIFACTS].find_one(
            {"_id": artifact_id, "main_id": main_id, "user_id": user_id, "session_id": session_id}
        )
        if existing is None:
            raise ArtifactError("artifact_not_found", 404)
        updated, version_doc = await _append_version(
            artifact_id,
            main_id=main_id,
            user_id=user_id,
            html=clean_html,
            author="agent",
            summary=clean_summary,
            base_version=int(existing.get("current_version") or 0),
            title=clean_title,
            message_id=message_id,
            tool_call_id=tool_call_id,
            now=moment,
        )
        await resolve_comments(artifact_id, up_to_version=version_doc["version"], now=moment)
        return updated, version_doc

    new_id = f"art_{uuid.uuid4().hex[:16]}"
    try:
        stored_asset, stored_version = await asset_hub.get_hub().create_asset(
            main_id=main_id or "default",
            user_id=user_id,
            session_id=session_id,
            agent_key=str(getattr(ctx, "agent_key", None) or ""),
            role="deliverable",
            kind="html",
            title=clean_title,
            content=clean_html,
            mime="text/html; charset=utf-8",
            filename=f"{clean_title}.html",
            author="agent",
            summary=clean_summary,
            producer={
                "type": "artifact",
                "name": str(getattr(ctx, "tool_name", None) or "html_artifact"),
                "version": str(getattr(ctx, "agent_version", None) or ""),
            },
            asset_id=new_id,
            message_id=message_id,
            tool_call_id=tool_call_id,
        )
    except asset_hub.AssetError as exc:
        raise ArtifactError(exc.code, exc.status_code, exc.message) from exc
    artifact_doc: dict[str, Any] = {
        "_id": new_id,
        "asset_id": new_id,
        "main_id": main_id,
        "user_id": user_id,
        "session_id": session_id,
        "agent_key": getattr(ctx, "agent_key", None),
        "agent_version": getattr(ctx, "agent_version", None),
        "title": clean_title,
        "kind": "html",
        "current_version": 1,
        "last_author": "agent",
        "latest_summary": clean_summary,
        "created_at": moment,
        "updated_at": moment,
        "message_id": message_id,
        "tool_call_id": tool_call_id,
        "sha256": stored_version.get("sha256") or "",
        "size": int(stored_version.get("size") or 0),
    }
    version_doc = {
        "_id": f"artv_{uuid.uuid4().hex}",
        "artifact_id": new_id,
        "version": 1,
        "asset_id": new_id,
        "object_key": stored_version.get("object_key") or "",
        "sha256": stored_version.get("sha256") or "",
        "size": int(stored_version.get("size") or 0),
        "mime": stored_version.get("mime") or "text/html; charset=utf-8",
        "filename": stored_version.get("filename") or "",
        "author": "agent",
        "summary": clean_summary,
        "created_at": moment,
        "base_version": None,
        "message_id": message_id,
        "tool_call_id": tool_call_id,
    }
    await database[ARTIFACTS].insert_one(artifact_doc)
    try:
        await database[VERSIONS].insert_one(version_doc)
    except Exception:
        await database[ARTIFACTS].delete_one({"_id": new_id})
        raise
    return artifact_doc, version_doc


async def save_user_version(
    artifact_id: str,
    *,
    main_id: str,
    user_id: str | None = None,
    base_version: Any,
    html: Any,
    summary: Any = None,
    now: datetime | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Manual edit: append ``author="user"`` only when ``base_version`` is current.

    Comment statuses are deliberately left untouched by manual saves.
    """
    clean_html = _validate_html(html)
    if isinstance(base_version, bool) or not isinstance(base_version, int):
        raise ArtifactError("invalid_base_version", 400)
    clean_summary = _clean_summary(summary, DEFAULT_USER_SUMMARY)
    artifact = await _require_artifact(artifact_id, main_id=main_id, user_id=user_id)
    current = int(artifact.get("current_version") or 0)
    if base_version != current:
        raise ArtifactError("version_conflict", 409, currentVersion=current)
    updated, version_doc = await _append_version(
        artifact_id,
        main_id=main_id,
        user_id=user_id,
        html=clean_html,
        author="user",
        summary=clean_summary,
        base_version=base_version,
        title=None,
        expected_current=base_version,
        now=now,
    )
    return updated, version_doc


# ---------------------------------------------------------------------------
# Comments
# ---------------------------------------------------------------------------


async def add_comment(
    artifact_id: str,
    *,
    main_id: str,
    user_id: str | None = None,
    version: Any,
    anchor: Any,
    comment: Any,
    now: datetime | None = None,
) -> dict[str, Any]:
    artifact = await _require_artifact(artifact_id, main_id=main_id, user_id=user_id)
    moment = now or _now()
    if not isinstance(comment, str) or not comment.strip():
        raise ArtifactError("invalid_comment", 400)
    text = comment.strip()
    if len(text) > MAX_COMMENT_CHARS:
        raise ArtifactError("comment_too_long", 400)
    clean_anchor = _validate_anchor(anchor)
    current = int(artifact.get("current_version") or 0)
    if isinstance(version, bool) or not isinstance(version, int) or version < 1 or version > current:
        raise ArtifactError("invalid_version", 400)
    database = get_db()
    unresolved = await database[COMMENTS].count_documents(
        {"artifact_id": artifact_id, "status": {"$in": list(UNRESOLVED_STATUSES)}}
    )
    if unresolved >= MAX_UNRESOLVED_COMMENTS:
        raise ArtifactError("too_many_comments", 400)
    doc: dict[str, Any] = {
        "_id": f"artc_{uuid.uuid4().hex}",
        "artifact_id": artifact_id,
        "main_id": artifact.get("main_id") or main_id,
        "user_id": artifact.get("user_id") or "",
        "session_id": artifact.get("session_id") or "",
        "version": version,
        "anchor": clean_anchor,
        "comment": text,
        "created_at": moment,
        "status": "open",
        "batch_id": None,
        "submitted_at": None,
        "resolved_version": None,
        "resolved_at": None,
    }
    await database[COMMENTS].insert_one(doc)
    return doc


async def delete_comment(
    artifact_id: str,
    comment_id: str,
    *,
    main_id: str,
    user_id: str | None = None,
) -> bool:
    """Delete an ``open`` comment; submitted/resolved comments are immutable (409)."""
    await _require_artifact(artifact_id, main_id=main_id, user_id=user_id)
    if not isinstance(comment_id, str) or not COMMENT_ID_RE.match(comment_id):
        raise ArtifactError("comment_not_found", 404)
    database = get_db()
    existing = await database[COMMENTS].find_one({"_id": comment_id, "artifact_id": artifact_id})
    if existing is None:
        raise ArtifactError("comment_not_found", 404)
    if existing.get("status") != "open":
        raise ArtifactError("comment_not_open", 409)
    deleted = await database[COMMENTS].find_one_and_delete(
        {"_id": comment_id, "artifact_id": artifact_id, "status": "open"}
    )
    if deleted is None:
        raise ArtifactError("comment_not_open", 409)
    return True


async def resolve_comments(
    artifact_id: str, *, up_to_version: int, now: datetime | None = None
) -> int:
    """Mark submitted comments anchored to ``version <= up_to_version`` resolved."""
    moment = now or _now()
    result = await get_db()[COMMENTS].update_many(
        {
            "artifact_id": artifact_id,
            "status": "submitted",
            "version": {"$lte": int(up_to_version)},
        },
        {
            "$set": {
                "status": "resolved",
                "resolved_version": int(up_to_version),
                "resolved_at": moment,
            }
        },
    )
    return int(getattr(result, "modified_count", 0) or 0)


async def submit_comments(
    artifact_id: str,
    *,
    main_id: str,
    user_id: str | None = None,
    comment_ids: Any,
    version: Any = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Submit open comments as one batch -> ``[路书批注] {json}`` continuation.

    Every id must exist on this artifact and be ``open`` at submit time;
    otherwise nothing changes and ``comment_not_open`` / ``comment_not_found``
    is raised.  The continuation embeds the artifact's CURRENT version and its
    complete html (including manual edits).
    """
    artifact = await _require_artifact(artifact_id, main_id=main_id, user_id=user_id)
    moment = now or _now()
    if not isinstance(comment_ids, list) or not comment_ids:
        raise ArtifactError("invalid_comment_ids", 400)
    ids: list[str] = []
    for item in comment_ids:
        if not isinstance(item, str) or not COMMENT_ID_RE.match(item):
            raise ArtifactError("invalid_comment_ids", 400)
        if item not in ids:
            ids.append(item)
    if len(ids) > MAX_COMMENT_BATCH:
        raise ArtifactError("too_many_comments", 400)
    current = int(artifact.get("current_version") or 0)
    if version is not None:
        if isinstance(version, bool) or not isinstance(version, int) or version < 1 or version > current:
            raise ArtifactError("invalid_version", 400)
    database = get_db()
    head = await database[VERSIONS].find_one({"artifact_id": artifact_id, "version": current})
    if head is None:
        raise ArtifactError("version_not_found", 404)

    found: dict[str, dict[str, Any]] = {}
    cursor = database[COMMENTS].find({"_id": {"$in": ids}, "artifact_id": artifact_id})
    async for row in cursor:
        found[row["_id"]] = row
    if any(cid not in found for cid in ids):
        raise ArtifactError("comment_not_found", 404)
    if any(found[cid].get("status") != "open" for cid in ids):
        raise ArtifactError("comment_not_open", 409)

    batch_id = f"arb_{uuid.uuid4().hex[:16]}"
    claimed: list[str] = []
    for cid in ids:
        result = await database[COMMENTS].update_one(
            {"_id": cid, "artifact_id": artifact_id, "status": "open"},
            {"$set": {"status": "submitted", "batch_id": batch_id, "submitted_at": moment}},
        )
        if int(getattr(result, "modified_count", 0) or 0) != 1:
            if claimed:
                await database[COMMENTS].update_many(
                    {
                        "_id": {"$in": claimed},
                        "artifact_id": artifact_id,
                        "status": "submitted",
                        "batch_id": batch_id,
                    },
                    {"$set": {"status": "open", "batch_id": None, "submitted_at": None}},
                )
            raise ArtifactError("comment_not_open", 409)
        claimed.append(cid)

    comments_payload = [
        {
            "id": cid,
            "anchor": found[cid].get("anchor") if isinstance(found[cid].get("anchor"), dict) else {},
            "comment": found[cid].get("comment") or "",
        }
        for cid in ids
    ]
    continuation = {
        "artifactId": artifact_id,
        "title": artifact.get("title") or "",
        "version": current,
        "comments": comments_payload,
        "html": head.get("html") or "",
    }
    return {
        "batchId": batch_id,
        "count": len(ids),
        "commentIds": ids,
        "text": "[路书批注] " + compact_json(continuation),
    }
