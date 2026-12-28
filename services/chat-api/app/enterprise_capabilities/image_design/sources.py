"""Resolve owned chat_uploads into readable design-source material."""
from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import TYPE_CHECKING, Any, Awaitable, Callable
from urllib.parse import urlsplit

from app.core.db import get_db
from app.services import attachment_parse

if TYPE_CHECKING:
    from app.enterprise_capabilities.runtime.contracts import CapabilityExecutionContext

logger = logging.getLogger(__name__)
PARSE_STATUSES = ("pending", "parsing", "done", "failed", "unsupported")
ACTIVE_PARSE_STATUSES = ("pending", "parsing")
DEFAULT_PARSE_WAIT_SECONDS = 5.0
MAX_PARSE_WAIT_SECONDS = 15.0
PARSE_POLL_INTERVAL_SECONDS = 0.25
MAX_MARKDOWN_CHARS = 48_000
MAX_SOURCE_SUMMARY_CHARS = 420
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tiff", ".tif", ".heic", ".heif"}
IMAGE_MIMES = {"image/png", "image/jpeg", "image/jpg", "image/webp", "image/gif", "image/bmp", "image/tiff", "image/heic", "image/heif"}


def parse_status(document: dict[str, Any]) -> str:
    raw = str(document.get("parse_status") or "").strip().lower()
    return raw if raw in PARSE_STATUSES else "pending"


def source_view(document: dict[str, Any], upload_key: str = "") -> dict[str, Any]:
    source: dict[str, Any] = {
        "uploadKey": str(document.get("_id") or upload_key or ""),
        "assetId": str(document.get("source_asset_id") or ""),
        "filename": str(document.get("filename") or ""),
        "parse_status": parse_status(document),
    }
    if document.get("parse_asset_id"):
        source["parseAssetId"] = str(document.get("parse_asset_id"))
    return source


async def load_owned_upload(
    database: Any,
    context: "CapabilityExecutionContext",
    *,
    upload_key: str = "",
    source_artifact_id: str = "",
) -> dict[str, Any] | None:
    tenant = str(getattr(context, "tenant_id", "") or "")
    user = str(getattr(context, "user_id", "") or "")
    if not tenant or not user:
        return None
    query: dict[str, Any] = {"main_id": tenant, "user_id": user}
    if upload_key:
        query["_id"] = upload_key
    elif source_artifact_id:
        query["source_asset_id"] = source_artifact_id
    else:
        return None
    document = await database.chat_uploads.find_one(query)
    return document if isinstance(document, dict) else None


async def poll_parse(
    database: Any,
    document: dict[str, Any],
    context: "CapabilityExecutionContext",
    *,
    parse_wait_seconds: float | None,
    sleep: Callable[[float], Awaitable[Any]],
    monotonic: Callable[[], float],
) -> dict[str, Any] | None:
    key = str(document.get("_id") or "")
    tenant = str(getattr(context, "tenant_id", "") or "")
    user = str(getattr(context, "user_id", "") or "")
    status = parse_status(document)
    try:
        active = bool(attachment_parse.is_parse_task_active(key))
    except Exception:  # noqa: BLE001
        active = False
    should_arm = False
    if status == "pending" and not active:
        should_arm = True
    elif status == "parsing" and not active:
        try:
            should_arm = bool(attachment_parse.is_stale_parsing(document))
        except Exception:  # noqa: BLE001
            should_arm = False
    if should_arm:
        try:
            attachment_parse.start_parse_task(key, main_id=tenant, user_id=user)
        except Exception as exc:  # noqa: BLE001
            logger.warning("image design prepare: failed to arm attachment parse: %s", str(exc)[:200])
    budget = DEFAULT_PARSE_WAIT_SECONDS if parse_wait_seconds is None else float(parse_wait_seconds)
    budget = max(0.0, min(MAX_PARSE_WAIT_SECONDS, budget))
    if budget <= 0.0:
        return document
    deadline = monotonic() + budget
    while True:
        remaining = deadline - monotonic()
        if remaining <= 0:
            return document
        await sleep(min(PARSE_POLL_INTERVAL_SECONDS, max(0.01, remaining)))
        refreshed = await load_owned_upload(database, context, upload_key=key)
        if refreshed is None:
            return None
        document = refreshed
        if parse_status(document) not in ACTIVE_PARSE_STATUSES:
            return document


def _source_failure(code: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"success": False, "ok": False, "code": code, "message": message, **extra}


def _summary(markdown: str) -> str:
    compact = " ".join(str(markdown or "").split())
    return compact[:MAX_SOURCE_SUMMARY_CHARS]


async def resolve_document_source(
    arguments: dict[str, Any],
    context: "CapabilityExecutionContext",
    *,
    db: Any | None = None,
    parse_wait_seconds: float | None = None,
    sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
    monotonic: Callable[[], float] = time.monotonic,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Return (document_material, error_payload). No upload requested -> (None, None)."""
    upload_key = str(arguments.get("uploadKey") or "").strip()[:512]
    source_artifact_id = str(arguments.get("sourceArtifactId") or "").strip()[:128]
    if not upload_key and not source_artifact_id:
        return None, None
    database = db if db is not None else get_db()
    try:
        document = await load_owned_upload(
            database, context, upload_key=upload_key, source_artifact_id=source_artifact_id,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("image design prepare: upload lookup failed: %s", str(exc)[:200])
        return None, _source_failure("upload_lookup_failed", "读取聊天附件记录失败，请稍后重试。")
    if not isinstance(document, dict):
        return None, _source_failure(
            "upload_not_found",
            "未找到当前账号可访问的聊天附件，请确认上传已完成且附件属于当前租户与用户。",
            next="请让用户重新上传文档；不要读取其它租户/用户的附件，也不要凭空编造文档内容。",
        )
    resolved_key = str(document.get("_id") or upload_key or "")
    status = parse_status(document)
    source = source_view(document, resolved_key)
    if status in ACTIVE_PARSE_STATUSES:
        try:
            document = await poll_parse(
                database, document, context,
                parse_wait_seconds=parse_wait_seconds, sleep=sleep, monotonic=monotonic,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("image design prepare: parse polling failed: %s", str(exc)[:200])
            return None, _source_failure("parse_poll_failed", "读取聊天附件解析状态失败，请稍后重试。", source=source)
        if not isinstance(document, dict):
            return None, _source_failure("upload_not_found", "聊天附件在解析过程中被移除，请让用户重新上传。", source=source)
        source = source_view(document, resolved_key)
        status = parse_status(document)
        if status in ACTIVE_PARSE_STATUSES:
            return None, _source_failure(
                "parse_pending",
                "附件仍在后台解析中，暂时不能提取设计需求。请稍候再试。",
                retryable=True, parseStatus=status, source=source,
                next="已尝试触发/等待平台解析但尚未完成。请告诉用户文档仍在解析，稍后重试；不要猜测文档内容。",
            )
    if status == "failed":
        error = str(document.get("parse_error") or "")[:500] or "unknown_parse_error"
        return None, _source_failure(
            "parse_failed", f"附件解析失败：{error}。请让用户重新上传文档或稍后重试。",
            parseStatus=status, error=error, source=source,
            next="请如实告知附件解析失败，并请用户重新上传清晰的文件；不要编造设计需求。",
        )
    if status == "unsupported":
        error = str(document.get("parse_error") or "")[:500] or "unsupported_upload"
        return None, _source_failure(
            "parse_unsupported", f"平台暂不支持解析该附件（{error}）。请让用户换一种格式重新上传。",
            parseStatus=status, error=error, source=source,
        )
    if status != "done":
        return None, _source_failure("parse_failed", f"附件解析状态异常：{status}。", parseStatus=status, source=source)
    raw = str(document.get("parse_markdown") or "").strip()
    if not raw:
        return None, _source_failure(
            "parse_empty", "附件已解析完成，但没有可用文本内容（可能是空白文档或无法识别的图片）。请让用户重新上传。",
            parseStatus=status, source=source,
        )
    truncated = len(raw) > MAX_MARKDOWN_CHARS
    material = {
        "uploadKey": resolved_key,
        "assetId": str(document.get("source_asset_id") or ""),
        "filename": str(document.get("filename") or "")[:200],
        "status": status,
        "markdown": raw[:MAX_MARKDOWN_CHARS],
        "truncated": truncated,
        "source": {
            "kind": "document",
            **source,
            "summary": _summary(raw),
            "truncated": truncated,
        },
    }
    return material, None


def _is_image_document(document: dict[str, Any]) -> bool:
    mime = str(document.get("content_type") or "").split(";")[0].strip().lower()
    if mime in IMAGE_MIMES:
        return True
    if mime:
        return False
    ext = os.path.splitext(str(document.get("filename") or "").lower())[1]
    return ext in IMAGE_EXTS


def _reference_entry(value: Any) -> tuple[str, str]:
    if isinstance(value, str):
        key = value.strip()
        if key.lower().startswith(("http://", "https://")):
            return "", key[:2000]
        return key[:512], ""
    if isinstance(value, dict):
        url = str(value.get("url") or "").strip()
        if url.lower().startswith(("http://", "https://")):
            return "", url[:2000]
        return str(value.get("uploadKey") or value.get("key") or "").strip()[:512], ""
    return "", ""


async def resolve_reference_image(
    value: Any,
    context: "CapabilityExecutionContext",
    *,
    db: Any | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Resolve one reference image URL or owned upload into (vision_image, error)."""
    upload_key, url = _reference_entry(value)
    if url:
        parsed = urlsplit(url)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            return None, _source_failure("invalid_reference_image", "参考图片链接必须是 http(s) URL，或使用当前会话上传的图片。")
        meta = {"kind": "image", "url": url, "label": "参考图链接"}
        return {"vision": {"url": url}, "source": meta}, None
    if not upload_key:
        return None, _source_failure("reference_image_required", "referenceImages 中的每一项都需要是图片 uploadKey 或 http(s) 链接。")
    database = db if db is not None else get_db()
    try:
        document = await load_owned_upload(database, context, upload_key=upload_key)
    except Exception as exc:  # noqa: BLE001
        logger.warning("image design prepare: image lookup failed: %s", str(exc)[:200])
        return None, _source_failure("upload_lookup_failed", "读取参考图片记录失败，请稍后重试。")
    if not isinstance(document, dict):
        return None, _source_failure(
            "reference_image_not_found",
            "未找到当前账号可访问的参考图片，请确认图片上传已完成且属于当前租户与用户。",
            next="请让用户重新上传参考图片；不要读取其它租户/用户的附件。",
        )
    if not _is_image_document(document):
        return None, _source_failure("invalid_reference_image", "参考素材不是图片，请上传 PNG/JPG/WebP 等图片作为风格参考。")
    meta = {
        "kind": "image",
        "uploadKey": str(document.get("_id") or upload_key),
        "assetId": str(document.get("source_asset_id") or ""),
        "filename": str(document.get("filename") or "")[:200],
        "label": str(document.get("filename") or "参考图片")[:200],
    }
    return {"vision": {"object_path": str(document.get("_id") or upload_key)}, "source": meta}, None


async def resolve_reference_images(
    arguments: dict[str, Any],
    context: "CapabilityExecutionContext",
    *,
    db: Any | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (resolved_images, errors). Empty list for no references."""
    raw_items: list[Any] = []
    for key in ("referenceImages", "referenceImageKeys"):
        value = arguments.get(key)
        if isinstance(value, list):
            raw_items.extend(value)
    if not raw_items:
        for key in ("referenceImageKey", "referenceImageUrl"):
            value = arguments.get(key)
            if isinstance(value, str) and value.strip():
                raw_items.append(value.strip())
    resolved: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for item in raw_items[:4]:
        image, error = await resolve_reference_image(item, context, db=db)
        if error:
            errors.append(error)
        elif image:
            resolved.append(image)
    return resolved, errors
