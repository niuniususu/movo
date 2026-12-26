"""Real file uploads for interaction pages (T-0098 §4.1).

The upload endpoint (``app.api.endpoints.uploads``) stores each blob in the
existing object-storage layer (``STORAGE_BACKEND=local`` writes under
``LOCAL_STORAGE_PATH``) and keeps an ownership record in Mongo
(``movo_uploads``).  A download always goes through a short-lived HMAC-signed
URL: no browser cookie or Authorization header is needed, so a business
service (external HTTP tool) can fetch the bytes directly — but the signature
is bound to the file id and expiry, and the serving rules never let an
uploaded document execute on the gateway origin.

Ownership is ``main_id`` + ``user_id`` (the same scope tuple used by
interactions).  Interaction submit calls :func:`validate_submission_files`
to reject missing/foreign/oversized/disallowed file references before the
state machine moves the interaction to ``submitted``.
"""
from __future__ import annotations

import logging
import re
import unicodedata
import uuid
from datetime import datetime
from typing import Any
from urllib.parse import quote

from fastapi import HTTPException

from app.core.config import get_settings
from app.core.db import get_db
from app.services.local_file_secret import resolve_local_file_signing_secret
from app.services.local_file_signing import sign_local_file_url, verify_local_file_signature
from app.utils.object_storage import ObjectStorageClient

logger = logging.getLogger(__name__)

COLLECTION = "movo_uploads"
DEFAULT_MAX_SIZE_MB = 10
HARD_MAX_SIZE_MB = 20
HARD_MAX_BYTES = HARD_MAX_SIZE_MB * 1024 * 1024
MAX_NAME_CHARS = 200
MAX_FILES_LIMIT = 10
FILE_ID_RE = re.compile(r"^up_[0-9a-f]{32}$")
_MIME_RE = re.compile(r"^[a-z0-9][a-z0-9!#$&^_.+-]*/[a-z0-9][a-z0-9!#$&^_.+-]*$")

# Declared mime types that are safe to hand back to a browser inline.  Anything
# else (text/html, image/svg+xml, javascript, xml, unknown …) is served as an
# opaque octet-stream attachment with ``nosniff`` — an uploaded file must never
# execute on the gateway origin.
INLINE_MIMES = frozenset(
    {
        "image/png",
        "image/jpeg",
        "image/gif",
        "image/webp",
        "application/pdf",
        "text/plain",
    }
)

_indexes_ready = False


def _fail(status_code: int, code: str, message: str, **extra: Any) -> HTTPException:
    detail: dict[str, Any] = {"code": code, "message": message}
    detail.update(extra)
    return HTTPException(status_code=status_code, detail=detail)


# ---------------------------------------------------------------------------
# Pure helpers (also used by the endpoint and submit validation)
# ---------------------------------------------------------------------------


def storage_backend_name() -> str:
    return str(get_settings().STORAGE_BACKEND or "local").strip().lower() or "local"


def sanitize_file_name(raw: Any) -> str:
    """Return a display/download name that can never be a path.

    The blob is stored under a generated id, so this name is never used as a
    filesystem path; it only becomes metadata, a Content-Disposition value and
    the model-visible ``name``.  Still strip both separators, control chars,
    leading dots and excessive length so it is safe in every sink.
    """
    value = unicodedata.normalize("NFKC", str(raw or ""))
    value = value.replace("\\", "/").rsplit("/", 1)[-1]
    value = "".join(ch for ch in value if ord(ch) >= 32 and ord(ch) != 127)
    value = value.strip().strip(".").strip()
    if not value:
        return "file.bin"
    if len(value) > MAX_NAME_CHARS:
        stem, dot, ext = value.rpartition(".")
        if dot and 0 < len(ext) <= 16 and stem:
            value = stem[: MAX_NAME_CHARS - len(ext) - 1] + "." + ext
        else:
            value = value[:MAX_NAME_CHARS]
    return value or "file.bin"


def normalize_declared_mime(raw: Any) -> str:
    """Keep the client-declared mime as metadata, reduced to a plain token."""
    value = str(raw or "").split(";", 1)[0].strip().lower()
    if len(value) <= 127 and _MIME_RE.match(value):
        return value
    return "application/octet-stream"


def _storage_segment(value: Any) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "_", str(value or "").strip())
    return cleaned or "shared"


def resolve_max_size_bytes(max_size_mb: Any = None) -> int:
    """Effective upload limit: default 10 MB, never above the 20 MB hard cap."""
    if max_size_mb is None or max_size_mb == "":
        return DEFAULT_MAX_SIZE_MB * 1024 * 1024
    if isinstance(max_size_mb, bool):
        raise _fail(400, "invalid_max_size", "maxSizeMb must be an integer")
    try:
        value = int(str(max_size_mb).strip())
    except (TypeError, ValueError):
        raise _fail(400, "invalid_max_size", "maxSizeMb must be an integer")
    if value < 1:
        raise _fail(400, "invalid_max_size", "maxSizeMb must be >= 1")
    return min(value, HARD_MAX_SIZE_MB) * 1024 * 1024


def file_too_large_error(max_bytes: int) -> HTTPException:
    max_mb = max(1, int(max_bytes // (1024 * 1024)))
    return _fail(
        413,
        "file_too_large",
        f"file exceeds the allowed size of {max_mb} MB",
        maxSizeMb=max_mb,
        maxBytes=int(max_bytes),
    )


def public_upload(doc: dict[str, Any]) -> dict[str, Any]:
    return {
        "fileId": str(doc.get("file_id") or ""),
        "name": str(doc.get("name") or ""),
        "size": int(doc.get("size") or 0),
        "mime": str(doc.get("mime") or "application/octet-stream"),
    }


def _signing_secret(settings: Any = None) -> str:
    values = settings or get_settings()
    return resolve_local_file_signing_secret(
        configured_secret=str(values.END_USER_AUTH_SECRET or ""),
        storage_root=values.LOCAL_STORAGE_PATH,
    )


def signed_download_path(file_id: str) -> str:
    settings = get_settings()
    ttl = int(settings.OSS_SIGN_EXPIRE_SECONDS or 3600)
    return sign_local_file_url(
        f"/api/uploads/{file_id}",
        file_id,
        secret=_signing_secret(settings),
        ttl_seconds=ttl,
    )


def signed_download_url(file_id: str, base_url: str) -> str:
    """Absolute signed URL (the caller's Host, e.g. the gateway origin)."""
    path = signed_download_path(file_id)
    base = str(base_url or "").strip().rstrip("/")
    if base and path.startswith("/"):
        return f"{base}{path}"
    return path


def verify_download_signature(file_id: str, expires_at: int, signature: str) -> bool:
    try:
        return verify_local_file_signature(
            file_id,
            expires_at=int(expires_at),
            signature=str(signature or ""),
            secret=_signing_secret(),
        )
    except (TypeError, ValueError):
        return False


def serving_type_and_disposition(doc: dict[str, Any]) -> tuple[str, str]:
    """Pick an inline-safe content type or force a download. Never executes."""
    declared = normalize_declared_mime(doc.get("mime"))
    name = sanitize_file_name(doc.get("name"))
    encoded = quote(name, safe="")
    if declared in INLINE_MIMES:
        return declared, f"inline; filename*=UTF-8''{encoded}"
    return "application/octet-stream", f"attachment; filename=\"download\"; filename*=UTF-8''{encoded}"


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------


async def ensure_indexes(db: Any) -> None:
    await db[COLLECTION].create_index([("file_id", 1)], unique=True, name="movo_uploads_file_id")
    await db[COLLECTION].create_index(
        [("main_id", 1), ("user_id", 1), ("created_at", -1)], name="movo_uploads_owner"
    )


async def _ensure_indexes_once(db: Any) -> None:
    global _indexes_ready
    if _indexes_ready:
        return
    try:
        await ensure_indexes(db)
        _indexes_ready = True
    except Exception:  # pragma: no cover - index creation is an optimisation
        logger.warning("movo_uploads index creation failed", extra={"event": "uploads.index_failed"}, exc_info=True)


async def save_upload(
    *,
    main_id: str,
    user_id: str,
    name: Any,
    mime: Any,
    data: bytes,
    max_size_mb: Any = None,
    session_id: str = "",
) -> dict[str, Any]:
    """Write one uploaded blob to local storage and record its ownership."""
    if storage_backend_name() != "local":
        raise _fail(503, "storage_backend_unsupported", "uploads require STORAGE_BACKEND=local")
    max_bytes = resolve_max_size_bytes(max_size_mb)
    payload = bytes(data or b"")
    size = len(payload)
    if size <= 0:
        raise _fail(400, "empty_file", "uploaded file is empty")
    if size > max_bytes:
        raise file_too_large_error(max_bytes)

    clean_name = sanitize_file_name(name)
    clean_mime = normalize_declared_mime(mime)
    file_id = "up_" + uuid.uuid4().hex
    object_path = f"uploads/{_storage_segment(main_id)}/{_storage_segment(user_id)}/{file_id}"

    uploader = ObjectStorageClient()
    # Stored metadata is always opaque; the declared mime lives only in Mongo
    # and is re-checked against INLINE_MIMES when serving.
    uploader.write_bytes(object_path, payload, content_type="application/octet-stream")

    doc: dict[str, Any] = {
        "file_id": file_id,
        "main_id": str(main_id or ""),
        "user_id": str(user_id or ""),
        "session_id": str(session_id or "")[:128],
        "name": clean_name,
        "size": size,
        "mime": clean_mime,
        "object_path": object_path,
        "storage_backend": "local",
        "created_at": datetime.utcnow(),
    }
    db = get_db()
    await _ensure_indexes_once(db)
    try:
        await db[COLLECTION].insert_one(doc)
    except Exception:
        # Do not leave an orphan blob behind when the ownership record fails.
        try:
            uploader.local_file_path(object_path).unlink(missing_ok=True)
        except Exception:
            pass
        raise
    return doc


async def get_upload(file_id: str) -> dict[str, Any] | None:
    if not isinstance(file_id, str) or not FILE_ID_RE.match(file_id):
        return None
    return await get_db()[COLLECTION].find_one({"file_id": file_id})


# ---------------------------------------------------------------------------
# Submission validation (called from movo_ui.interactions.submit_interaction)
# ---------------------------------------------------------------------------


def _int_option(options: dict[str, Any], key: str, default: int, minimum: int, maximum: int) -> int:
    value = options.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    return max(minimum, min(value, maximum))


def _matches_accept(accept: list[Any], name: str, mime: str) -> bool:
    lower_name = str(name or "").lower()
    lower_mime = str(mime or "").lower()
    for raw in accept:
        rule = str(raw or "").strip().lower()
        if not rule:
            continue
        if rule.startswith("."):
            if lower_name.endswith(rule):
                return True
        elif rule.endswith("/*"):
            if lower_mime.startswith(rule[:-1]):
                return True
        elif "/" in rule:
            if lower_mime == rule:
                return True
        elif lower_name.endswith("." + rule):
            return True
    return False


async def validate_submission_files(
    schema: Any,
    values: Any,
    *,
    main_id: str,
    user_id: str,
) -> list[dict[str, Any]]:
    """Validate every ``type: file`` value against its upload records.

    Returns a list of ``{field, reason, fileId?, message}`` problems; an empty
    list means all references are well-formed and owned by ``main_id/user_id``.
    Missing/empty required fields are reported separately by
    ``interactions.missing_required_fields``.
    """
    if not isinstance(schema, dict) or not isinstance(values, dict):
        return []
    fields = schema.get("fields")
    if not isinstance(fields, list):
        return []
    owner_main = str(main_id or "")
    owner_user = str(user_id or "")
    errors: list[dict[str, Any]] = []
    db = get_db()
    for field in fields:
        if not isinstance(field, dict) or field.get("type") != "file":
            continue
        field_name = field.get("name")
        if not isinstance(field_name, str) or not field_name:
            continue
        raw = values.get(field_name)
        if raw is None:
            continue
        if not isinstance(raw, list):
            errors.append(
                {
                    "field": field_name,
                    "reason": "not_array",
                    "message": f"{field_name} must be an array of file references",
                }
            )
            continue
        if not raw:
            # Empty optional arrays are fine; a required empty array is caught
            # by missing_required_fields.
            continue
        options = field.get("options") if isinstance(field.get("options"), dict) else {}
        max_files = _int_option(options, "maxFiles", 1, 1, MAX_FILES_LIMIT)
        if len(raw) > max_files:
            errors.append(
                {
                    "field": field_name,
                    "reason": "too_many_files",
                    "message": f"{field_name} allows at most {max_files} file(s)",
                }
            )
        max_size_mb = _int_option(options, "maxSizeMb", DEFAULT_MAX_SIZE_MB, 1, 50)
        max_bytes = max_size_mb * 1024 * 1024
        accept = options.get("accept") if isinstance(options.get("accept"), list) else []

        references: list[tuple[str, dict[str, Any]]] = []
        for item in raw:
            if not isinstance(item, dict):
                errors.append(
                    {
                        "field": field_name,
                        "reason": "invalid_reference",
                        "message": f"{field_name} entries must be objects with a fileId",
                    }
                )
                continue
            file_id = item.get("fileId")
            if not isinstance(file_id, str) or not FILE_ID_RE.match(file_id):
                errors.append(
                    {
                        "field": field_name,
                        "reason": "invalid_reference",
                        "message": f"{field_name} has an invalid fileId",
                    }
                )
                continue
            references.append((file_id, item))

        docs: dict[str, dict[str, Any]] = {}
        if references:
            cursor = db[COLLECTION].find({"file_id": {"$in": list({fid for fid, _ in references})}})
            async for doc in cursor:
                docs[str(doc.get("file_id") or "")] = doc
        for file_id, _item in references:
            doc = docs.get(file_id)
            if (
                doc is None
                or str(doc.get("main_id") or "") != owner_main
                or str(doc.get("user_id") or "") != owner_user
            ):
                errors.append(
                    {
                        "field": field_name,
                        "fileId": file_id,
                        "reason": "not_found_or_foreign",
                        "message": f"{field_name} references a file that does not belong to this user",
                    }
                )
                continue
            if int(doc.get("size") or 0) > max_bytes:
                errors.append(
                    {
                        "field": field_name,
                        "fileId": file_id,
                        "reason": "too_large",
                        "message": f"{file_id} exceeds maxSizeMb={max_size_mb} for {field_name}",
                    }
                )
                continue
            if accept and not _matches_accept(accept, str(doc.get("name") or ""), str(doc.get("mime") or "")):
                errors.append(
                    {
                        "field": field_name,
                        "fileId": file_id,
                        "reason": "unsupported_type",
                        "message": f"{file_id} is not an accepted file type for {field_name}",
                    }
                )
    return errors
