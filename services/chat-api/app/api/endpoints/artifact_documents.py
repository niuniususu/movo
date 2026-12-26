"""REST API for editable HTML artifacts (T-0096 §3).

Routes (chat-api ``/api`` prefix, gateway ``/askai-api/api``):

* ``GET    /artifacts?sessionId=``                       list (updated_at desc)
* ``GET    /artifacts/{id}``                             meta + versions + comments (no html)
* ``GET    /artifacts/{id}/versions/{n}``                one version incl. html
* ``GET    /artifacts/{id}/download?version=n``          text/html attachment (default: current)
* ``POST   /artifacts/{id}/versions``                    manual save -> author="user"
* ``POST   /artifacts/{id}/comments``                    add an anchored comment
* ``DELETE /artifacts/{id}/comments/{cid}``              delete an open comment
* ``POST   /artifacts/{id}/comments/submit``             submit open comments -> [路书批注] continuation

Auth is ``require_api_principal`` with the same scope as interactions:
``main_id`` always, plus ``user_id`` for end-user principals.  Errors are
``HTTPException(status, detail={code, message, ...})``.
"""

from __future__ import annotations

import logging
import re
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from app.api.principal import ApiPrincipal, require_api_principal
from app.movo_ui import artifact_docs as docs

logger = logging.getLogger(__name__)

router = APIRouter(tags=["artifacts"])


def _http_error(exc: docs.ArtifactError) -> HTTPException:
    detail: dict[str, Any] = {"code": exc.code, "message": exc.message}
    detail.update(exc.extra)
    return HTTPException(status_code=exc.status_code, detail=detail)


def _fail(status_code: int, code: str, message: str, **extra: Any) -> HTTPException:
    detail: dict[str, Any] = {"code": code, "message": message}
    detail.update(extra)
    return HTTPException(status_code=status_code, detail=detail)


def _user_scope(principal: ApiPrincipal) -> str | None:
    return principal.user_id if principal.kind == "end_user" else None


def _parse_version(value: Any) -> int:
    if isinstance(value, bool):
        raise ValueError("version must be an integer")
    if isinstance(value, float) and not value.is_integer():
        raise ValueError("version must be an integer")
    return int(value)


# ---------------------------------------------------------------------------
# Reads
# ---------------------------------------------------------------------------


@router.get("/artifacts")
async def list_artifacts(
    sessionId: str = Query(default=""),
    limit: int = Query(default=100),
    principal: ApiPrincipal = Depends(require_api_principal),
) -> dict[str, Any]:
    rows = await docs.list_artifacts(
        main_id=principal.main_id,
        user_id=_user_scope(principal),
        session_id=sessionId.strip() or None,
        limit=max(1, min(int(limit or 100), docs.MAX_LIST_LIMIT)),
    )
    return {"artifacts": [docs.artifact_public(row) for row in rows]}


@router.get("/artifacts/{artifact_id}")
async def get_artifact(
    artifact_id: str,
    principal: ApiPrincipal = Depends(require_api_principal),
) -> dict[str, Any]:
    try:
        return await docs.get_artifact_detail(
            artifact_id, main_id=principal.main_id, user_id=_user_scope(principal)
        )
    except docs.ArtifactError as exc:
        raise _http_error(exc)


@router.get("/artifacts/{artifact_id}/versions/{version}")
async def get_artifact_version(
    artifact_id: str,
    version: str,
    principal: ApiPrincipal = Depends(require_api_principal),
) -> dict[str, Any]:
    try:
        version_no = _parse_version(version)
        if version_no < 1:
            raise ValueError("version must be >= 1")
        artifact, version_doc = await docs.get_version(
            artifact_id,
            version_no,
            main_id=principal.main_id,
            user_id=_user_scope(principal),
        )
    except ValueError:
        raise _fail(400, "invalid_version", "version must be a positive integer")
    except docs.ArtifactError as exc:
        raise _http_error(exc)
    return {
        "artifact": {
            "artifactId": artifact["_id"],
            "title": artifact.get("title") or "",
            "currentVersion": int(artifact.get("current_version") or 0),
        },
        "version": docs.version_public(version_doc, with_html=True),
    }


@router.get("/artifacts/{artifact_id}/download")
async def download_artifact(
    artifact_id: str,
    version: str | None = Query(default=None),
    principal: ApiPrincipal = Depends(require_api_principal),
) -> Response:
    try:
        artifact = await docs.get_artifact(
            artifact_id, main_id=principal.main_id, user_id=_user_scope(principal)
        )
        if version is None or str(version).strip() == "":
            version_no = int(artifact.get("current_version") or 0)
        else:
            version_no = _parse_version(version)
            if version_no < 1:
                raise ValueError("version must be >= 1")
        _, version_doc = await docs.get_version(
            artifact_id,
            version_no,
            main_id=principal.main_id,
            user_id=_user_scope(principal),
        )
    except ValueError:
        raise _fail(400, "invalid_version", "version must be a positive integer")
    except docs.ArtifactError as exc:
        raise _http_error(exc)

    title = str(artifact.get("title") or "artifact")
    title = re.sub(r"[\r\n\t\x00-\x1f\x7f]+", " ", title).strip() or "artifact"
    if not title.lower().endswith(".html"):
        title += ".html"
    encoded = quote(title, safe="")
    return Response(
        content=str(version_doc.get("html") or ""),
        media_type="text/html; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{encoded}",
            "Cache-Control": "no-store",
            # User-editable HTML is only ever served as a download, never sniffed/rendered inline.
            "X-Content-Type-Options": "nosniff",
        },
    )


# ---------------------------------------------------------------------------
# Version writes
# ---------------------------------------------------------------------------


@router.post("/artifacts/{artifact_id}/versions")
async def save_artifact_version(
    artifact_id: str,
    payload: dict[str, Any],
    principal: ApiPrincipal = Depends(require_api_principal),
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise _fail(400, "invalid_body", "request body must be an object")
    try:
        artifact, version_doc = await docs.save_user_version(
            artifact_id,
            main_id=principal.main_id,
            user_id=_user_scope(principal),
            base_version=payload.get("baseVersion"),
            html=payload.get("html"),
            summary=payload.get("summary"),
        )
    except docs.ArtifactError as exc:
        raise _http_error(exc)
    return {
        "ok": True,
        "artifact": {
            "artifactId": artifact["_id"],
            "currentVersion": int(artifact.get("current_version") or 0),
            "updatedAt": docs.iso(artifact.get("updated_at")),
        },
        "version": {
            "version": int(version_doc.get("version") or 0),
            "author": version_doc.get("author") or "user",
            "summary": version_doc.get("summary") or "",
            "createdAt": docs.iso(version_doc.get("created_at")),
        },
    }


# ---------------------------------------------------------------------------
# Comments
# ---------------------------------------------------------------------------


@router.post("/artifacts/{artifact_id}/comments")
async def create_artifact_comment(
    artifact_id: str,
    payload: dict[str, Any],
    principal: ApiPrincipal = Depends(require_api_principal),
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise _fail(400, "invalid_body", "request body must be an object")
    try:
        doc = await docs.add_comment(
            artifact_id,
            main_id=principal.main_id,
            user_id=_user_scope(principal),
            version=payload.get("version"),
            anchor=payload.get("anchor"),
            comment=payload.get("comment"),
        )
    except docs.ArtifactError as exc:
        raise _http_error(exc)
    return {"ok": True, "comment": docs.comment_public(doc, brief=True)}


@router.delete("/artifacts/{artifact_id}/comments/{comment_id}")
async def delete_artifact_comment(
    artifact_id: str,
    comment_id: str,
    principal: ApiPrincipal = Depends(require_api_principal),
) -> dict[str, Any]:
    try:
        await docs.delete_comment(
            artifact_id,
            comment_id,
            main_id=principal.main_id,
            user_id=_user_scope(principal),
        )
    except docs.ArtifactError as exc:
        raise _http_error(exc)
    return {"ok": True}


@router.post("/artifacts/{artifact_id}/comments/submit")
async def submit_artifact_comments(
    artifact_id: str,
    payload: dict[str, Any],
    principal: ApiPrincipal = Depends(require_api_principal),
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise _fail(400, "invalid_body", "request body must be an object")
    try:
        result = await docs.submit_comments(
            artifact_id,
            main_id=principal.main_id,
            user_id=_user_scope(principal),
            comment_ids=payload.get("commentIds"),
            version=payload.get("version"),
        )
    except docs.ArtifactError as exc:
        raise _http_error(exc)
    return {
        "ok": True,
        "batchId": result["batchId"],
        "count": result["count"],
        "continuation": {"text": result["text"]},
    }
