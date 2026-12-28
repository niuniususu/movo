from __future__ import annotations

from pathlib import Path
from typing import Any

from app.assets.store import store_generated_bytes
from app.enterprise_capabilities.runtime.contracts import CapabilityExecutionContext
from app.utils.oss_uploader import AliyunOSSUploader

from .references import require_owned_artifact


def read_owned_artifact(
    artifact_value: dict[str, Any],
    *,
    context: CapabilityExecutionContext,
) -> tuple[dict[str, Any], bytes, str]:
    artifact = require_owned_artifact(dict(artifact_value or {}), user_id=context.user_id)
    object_path = str(artifact.get("object_path") or "").strip()
    if not object_path:
        raise ValueError("artifact.object_path is required")
    filename = str(artifact.get("filename") or Path(object_path).name).strip()
    return artifact, AliyunOSSUploader().read_bytes(object_path), filename


def upload_derived_artifact(
    content: bytes,
    *,
    context: CapabilityExecutionContext,
    filename: str,
    content_type: str,
) -> dict[str, Any]:
    uploader = AliyunOSSUploader()
    stored = store_generated_bytes(
        content, user_id=context.user_id, filename=filename,
        content_type=content_type, uploader=uploader,
    )
    return {
        "object_path": stored["object_path"],
        "filename": stored["filename"],
        "content_type": stored["content_type"],
        "size": stored["size"],
    }


__all__ = ["read_owned_artifact", "upload_derived_artifact"]
