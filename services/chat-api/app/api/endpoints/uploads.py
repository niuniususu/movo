"""Real file uploads for interaction pages (T-0098 §4.1).

``POST /api/uploads`` accepts one multipart file (field name ``file``) with a
normal end-user bearer token.  The owning ``main_id``/``user_id`` always come
from the token — never from the request body.  The response is the bare
record ``{fileId, name, size, mime, url}`` where ``url`` is an absolute,
short-lived HMAC-signed download URL that needs no cookie or Authorization
header, so a business service (external HTTP tool) can read the bytes too.

``GET /api/uploads/{fileId}?expires=…&signature=…`` is that signed download:
it serves inline-safe types (raster images, PDF, plain text) and forces every
other type to an ``application/octet-stream`` attachment with ``nosniff``, so
an uploaded HTML/SVG document can never execute on the gateway origin.

Errors use ``HTTPException(detail={"code","message"})`` like the other movo.ui
routers (authentication failures from ``require_api_principal`` keep their
plain-string detail: ``invalid_token`` / ``session_not_found`` …).
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse

from app.api.principal import ApiPrincipal, require_api_principal
from app.services import uploads as upload_service
from app.utils.object_storage import ObjectStorageClient

logger = logging.getLogger(__name__)

router = APIRouter(tags=["uploads"])

# Multipart framing (boundaries, part headers, the optional maxSizeMb field)
# fits comfortably in this slack above the hard per-file cap.
_MULTIPART_SLACK_BYTES = 64 * 1024
_READ_CHUNK_BYTES = 1024 * 1024


def _fail(status_code: int, code: str, message: str, **extra: Any) -> HTTPException:
    detail: dict[str, Any] = {"code": code, "message": message}
    detail.update(extra)
    return HTTPException(status_code=status_code, detail=detail)


async def _precheck_content_length(request: Request) -> None:
    """Reject an obviously oversized body before FastAPI parses the multipart."""
    raw = request.headers.get("content-length")
    if not raw:
        return
    try:
        declared = int(raw)
    except (TypeError, ValueError):
        return
    if declared > upload_service.HARD_MAX_BYTES + _MULTIPART_SLACK_BYTES:
        raise _fail(
            413,
            "file_too_large",
            f"file exceeds the platform limit of {upload_service.HARD_MAX_SIZE_MB} MB",
            maxSizeMb=upload_service.HARD_MAX_SIZE_MB,
            maxBytes=upload_service.HARD_MAX_BYTES,
        )


@router.post("/uploads", dependencies=[Depends(_precheck_content_length)])
async def create_upload(
    request: Request,
    principal: ApiPrincipal = Depends(require_api_principal),
) -> dict[str, Any]:
    content_type = str(request.headers.get("content-type") or "").lower()
    if not content_type.startswith("multipart/form-data"):
        raise _fail(400, "missing_file", "send multipart/form-data with one 'file' field")
    try:
        form = await request.form()
    except Exception:
        raise _fail(400, "invalid_multipart", "multipart body could not be parsed")

    raw_parts = form.getlist("file")
    uploads = [part for part in raw_parts if hasattr(part, "read") and hasattr(part, "filename")]
    if not uploads:
        raise _fail(400, "missing_file", "multipart field 'file' is required")
    if len(raw_parts) > 1 or len(uploads) > 1:
        raise _fail(400, "too_many_files", "exactly one file per request is supported")

    upload = uploads[0]
    raw_max = form.get("maxSizeMb")
    max_bytes = upload_service.resolve_max_size_bytes(raw_max if isinstance(raw_max, str) else None)
    raw_session = form.get("sessionId")
    session_id = raw_session.strip()[:128] if isinstance(raw_session, str) else ""

    original_name = upload_service.sanitize_file_name(getattr(upload, "filename", "") or "")
    mime = upload_service.normalize_declared_mime(getattr(upload, "content_type", "") or "")

    chunks: list[bytes] = []
    total = 0
    try:
        while True:
            chunk = await upload.read(_READ_CHUNK_BYTES)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise upload_service.file_too_large_error(max_bytes)
            chunks.append(chunk)
    finally:
        try:
            await upload.close()
        except Exception:  # pragma: no cover - best-effort temp file cleanup
            pass
    data = b"".join(chunks)
    if not data:
        raise _fail(400, "empty_file", "uploaded file is empty")

    doc = await upload_service.save_upload(
        main_id=principal.main_id,
        user_id=principal.user_id,
        session_id=session_id,
        name=original_name,
        mime=mime,
        data=data,
        max_size_mb=raw_max if isinstance(raw_max, str) else None,
    )
    return {
        **upload_service.public_upload(doc),
        "url": upload_service.signed_download_url(str(doc["file_id"]), str(request.base_url)),
    }


@router.api_route("/uploads/{file_id}", methods=["GET", "HEAD"])
async def download_upload(
    file_id: str,
    expires: int = Query(...),
    signature: str = Query(..., min_length=32, max_length=128),
) -> FileResponse:
    """Signed download; the signature (not a cookie) is the credential."""
    if not upload_service.FILE_ID_RE.match(file_id):
        raise _fail(404, "upload_not_found", "upload not found")
    if not upload_service.verify_download_signature(file_id, expires, signature):
        raise _fail(403, "upload_url_invalid", "download URL is invalid or has expired")
    if upload_service.storage_backend_name() != "local":
        raise _fail(404, "upload_not_found", "upload not found")
    doc = await upload_service.get_upload(file_id)
    if doc is None:
        raise _fail(404, "upload_not_found", "upload not found")
    uploader = ObjectStorageClient()
    try:
        file_path = uploader.local_file_path(str(doc.get("object_path") or ""))
    except (RuntimeError, ValueError):
        raise _fail(404, "upload_not_found", "upload not found")
    if not file_path.exists() or not file_path.is_file():
        raise _fail(404, "upload_not_found", "upload not found")
    media_type, disposition = upload_service.serving_type_and_disposition(doc)
    return FileResponse(
        file_path,
        media_type=media_type,
        headers={
            "Content-Disposition": disposition,
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store, max-age=0",
        },
    )
