"""Persistent job artifacts (Mongo ``movo_job_artifacts``).

A job that reaches ``done`` with an ``imageUrl`` is normalised into a durable
conversation artifact:

* ``data:image/...`` (base64 or url-encoded, <= 20 MB decoded) is decoded and
  written through ``ObjectStorageClient`` (local disk in the PoC stack);
* ``http(s)://`` URLs are only registered (never downloaded / no SSRF);
* one artifact per ``job_id`` (idempotent, unique index as a race guard);
* stored bytes are also registered in AssetHub (the canonical asset ledger),
  while this collection stays as the compatibility projection for existing
  job UI readers. Remote URLs have no stored bytes and stay URL-only.

The stored ``url`` is a signed URL that can be placed directly into
``<img src>`` (no Authorization header needed) and stays valid across
chat-api restarts because the signing secret lives beside the local storage.
"""
from __future__ import annotations

import base64
import binascii
import logging
import mimetypes
import re
import uuid
from datetime import datetime, timezone
from typing import Any
from urllib.parse import unquote_to_bytes, urlparse

from pymongo.errors import DuplicateKeyError

from app.core.db import get_db

logger = logging.getLogger(__name__)

COLLECTION = "movo_job_artifacts"
ARTIFACT_ID_PREFIX = "jart_"
MAX_ARTIFACT_BYTES = 20 * 1024 * 1024
MAX_FILE_NAME = 200

DATA_URI_RE = re.compile(
    r"^data:(?P<mime>image/[A-Za-z0-9.+-]+)(?P<params>(?:;[^,;]+)*),(?P<payload>.*)$",
    re.DOTALL,
)

_EXT_BY_MIME = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/svg+xml": ".svg",
    "image/bmp": ".bmp",
}


class ArtifactError(Exception):
    """Validation / storage failure that maps to an HTTP error."""

    def __init__(self, code: str, status_code: int = 400, message: str | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.status_code = status_code
        self.message = message or code


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def to_iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return str(value)


def _positive_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _safe_stem(job_id: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(job_id or "").strip())
    return (stem or "job")[:96]


def _file_name(raw: Any, job_id: str) -> str:
    name = str(raw or "").strip().replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(ch for ch in name if ch >= " " and ch not in {'"', "<", ">", "|", ":", "*", "?"}).strip()
    if name in {"", ".", ".."}:
        name = f"{_safe_stem(job_id)}.png"
    return name[:MAX_FILE_NAME]


def _decode_data_uri(value: str) -> tuple[str, bytes]:
    match = DATA_URI_RE.match(value)
    if not match:
        raise ArtifactError("invalid_image_data", 400)
    mime = match.group("mime").lower()
    params = (match.group("params") or "").lower()
    payload = match.group("payload") or ""
    if ";base64" in params:
        cleaned = re.sub(r"\s+", "", payload)
        if len(cleaned) > (MAX_ARTIFACT_BYTES * 4) // 3 + 16:
            raise ArtifactError("image_too_large", 400)
        cleaned += "=" * (-len(cleaned) % 4)
        try:
            data = base64.b64decode(cleaned, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ArtifactError("invalid_image_data", 400) from exc
    else:
        if len(payload) > MAX_ARTIFACT_BYTES * 3:
            raise ArtifactError("image_too_large", 400)
        data = unquote_to_bytes(payload)
    if len(data) > MAX_ARTIFACT_BYTES:
        raise ArtifactError("image_too_large", 400)
    if not data:
        raise ArtifactError("invalid_image_data", 400)
    return mime, data


def artifact_public_url(doc: dict[str, Any]) -> str:
    """Return a URL usable directly in ``<img src>``.

    Local/OSS artifacts are re-signed on every read so the URL never goes stale
    for long-lived conversations; remote URLs are returned as registered.
    """
    storage_path = str(doc.get("storage_path") or "").strip()
    if storage_path:
        try:
            from app.assets import hub as asset_hub

            url = asset_hub.get_hub().public_url({"object_key": storage_path})
            if url:
                return url
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("movo job artifact sign failed: %s", exc)
    return str(doc.get("url") or "")


def artifact_public(doc: dict[str, Any]) -> dict[str, Any]:
    out = {
        "id": str(doc.get("_id") or ""),
        "jobId": str(doc.get("job_id") or ""),
        "title": str(doc.get("title") or ""),
        "fileName": str(doc.get("file_name") or ""),
        "mime": str(doc.get("mime") or ""),
        "width": doc.get("width"),
        "height": doc.get("height"),
        "size": int(doc.get("size") or 0),
        "url": artifact_public_url(doc),
        "createdAt": to_iso(doc.get("created_at")),
    }
    if doc.get("asset_id"):
        out["assetId"] = str(doc.get("asset_id") or "")
        out["assetVersion"] = int(doc.get("asset_version") or 1)
    return out


def artifact_brief(doc: dict[str, Any]) -> dict[str, Any]:
    """The subset embedded in ``JobState.artifact``."""
    out = {
        "id": str(doc.get("_id") or ""),
        "title": str(doc.get("title") or ""),
        "fileName": str(doc.get("file_name") or ""),
        "mime": str(doc.get("mime") or ""),
        "width": doc.get("width"),
        "height": doc.get("height"),
        "url": artifact_public_url(doc),
    }
    if doc.get("asset_id"):
        out["assetId"] = str(doc.get("asset_id") or "")
        out["assetVersion"] = int(doc.get("asset_version") or 1)
    return out


_indexes_ready = False


async def ensure_artifact_indexes() -> None:
    global _indexes_ready
    if _indexes_ready:
        return
    try:
        coll = get_db()[COLLECTION]
        await coll.create_index("job_id", unique=True, name="uniq_job_id")
        await coll.create_index(
            [("main_id", 1), ("session_id", 1), ("created_at", -1)],
            name="scope_created",
        )
        _indexes_ready = True
    except Exception as exc:  # pragma: no cover - best effort
        logger.warning("movo_job_artifacts index ensure failed: %s", exc)


async def persist_job_artifact(
    job: dict[str, Any],
    image_url: str,
    detail: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Persist the result image of a finished job as a conversation artifact.

    Idempotent by ``job_id``: an existing artifact is returned unchanged.
    Raises ``ArtifactError`` for invalid / oversized payloads or storage errors.
    """
    job_id = str(job.get("_id") or job.get("jobId") or "").strip()
    if not job_id:
        raise ArtifactError("invalid_job", 400)
    coll = get_db()[COLLECTION]
    await ensure_artifact_indexes()
    existing = await coll.find_one({"job_id": job_id})
    if existing is not None:
        return existing

    url = str(image_url or "").strip()
    if not isinstance(detail, dict) or not detail:
        detail = job.get("detail") if isinstance(job.get("detail"), dict) else {}
    title = str(job.get("title") or detail.get("title") or "生成结果")[:200]
    file_name = _file_name(detail.get("downloadName"), job_id)
    width = _positive_int(detail.get("width"))
    height = _positive_int(detail.get("height"))
    storage_path: str | None = None
    size = 0
    artifact_id = f"{ARTIFACT_ID_PREFIX}{uuid.uuid4().hex}"
    asset_id_value = ""
    asset_version_value = 0

    if url.startswith("data:"):
        mime, data = _decode_data_uri(url)
        size = len(data)
        try:
            from app.assets import hub as asset_hub

            asset, version_doc, _created = await asset_hub.ensure_asset(
                external_key=f"job:{job_id}", main_id=str(job.get("main_id") or ""),
                asset_id=artifact_id, role="deliverable", kind="image", title=title,
                content=data, mime=mime, filename=file_name,
                user_id=str(job.get("user_id") or ""), session_id=str(job.get("session_id") or ""),
                agent_key="job", author="agent", summary="任务生成图片",
                producer={"type": "job", "name": "image", "job_id": job_id},
            )
            artifact_id = str(asset.get("_id") or artifact_id)
            asset_id_value = artifact_id
            asset_version_value = int(version_doc.get("version") or 1)
            storage_path = str(version_doc.get("object_key") or "")
            url = str(asset_hub.get_hub().public_url(version_doc) or "")
        except ArtifactError:
            raise
        except Exception as exc:
            logger.exception("movo job artifact storage failed: jobId=%s", job_id)
            raise ArtifactError("artifact_storage_failed", 500, "failed to store job artifact") from exc
    elif url.startswith("http://") or url.startswith("https://"):
        # Remote images are registered by URL only: never fetched server-side.
        guessed = mimetypes.guess_type(urlparse(url).path)[0] or ""
        mime = guessed if guessed.startswith("image/") else "image/png"
    else:
        raise ArtifactError("invalid_imageUrl", 400)

    now = utcnow()
    doc: dict[str, Any] = {
        "_id": artifact_id,
        "job_id": job_id,
        "main_id": str(job.get("main_id") or ""),
        "user_id": str(job.get("user_id") or ""),
        "session_id": str(job.get("session_id") or ""),
        "title": title,
        "file_name": file_name,
        "mime": mime,
        "width": width,
        "height": height,
        "size": size,
        "storage_path": storage_path,
        "url": url,
        "source": "job",
        "created_at": now,
    }
    if asset_id_value:
        doc["asset_id"] = asset_id_value
        doc["asset_version"] = asset_version_value
    try:
        await coll.insert_one(doc)
    except DuplicateKeyError:
        concurrent = await coll.find_one({"job_id": job_id})
        if concurrent is not None:
            return concurrent
        raise
    return doc


async def list_artifacts(
    main_id: str,
    session_id: str,
    *,
    user_id: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """List artifacts of one conversation, newest first (scope filtered)."""
    if not main_id or not session_id:
        return []
    query: dict[str, Any] = {"main_id": main_id, "session_id": session_id}
    if user_id is not None:
        query["user_id"] = user_id
    capped = max(1, min(int(limit or 100), 200))
    cursor = get_db()[COLLECTION].find(query).sort("created_at", -1).limit(capped)
    return [artifact_public(doc) async for doc in cursor]


async def get_artifact_doc(
    artifact_id: str,
    main_id: str,
    *,
    user_id: str | None = None,
) -> dict[str, Any] | None:
    query: dict[str, Any] = {"_id": str(artifact_id or ""), "main_id": main_id}
    if user_id is not None:
        query["user_id"] = user_id
    return await get_db()[COLLECTION].find_one(query)
