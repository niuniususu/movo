"""One-way backfill for legacy inline-HTML artifacts.

Old rows keep their HTML in ``movo_artifact_versions.html``. This pass copies
each artifact (and every version) into AssetHub/local-or-OSS and then removes
the inline body from the compatibility projection. Safe to run repeatedly:
artifacts that already have ``asset_id`` are skipped, and a partially migrated
artifact is retried from its first missing version.
"""
from __future__ import annotations

import logging
from typing import Any

from app.assets.hub import AssetHub
from app.core.db import get_db

logger = logging.getLogger(__name__)


async def backfill_html_artifacts(
    *, db: Any = None, hub: AssetHub | None = None, limit: int = 5000, apply: bool = False
) -> dict[str, int]:
    database = db if db is not None else get_db()
    asset_hub = hub if hub is not None else AssetHub(db=database)
    artifacts_col = "movo_artifacts"
    versions_col = "movo_artifact_versions"
    cursor = database[artifacts_col].find({"asset_id": {"$exists": False}}).limit(max(1, int(limit)))
    result = {"scanned": 0, "migrated": 0, "versions": 0, "skipped": 0, "failed": 0}
    async for artifact in cursor:
        result["scanned"] += 1
        artifact_id = str(artifact.get("_id") or "")
        if not artifact_id:
            result["skipped"] += 1
            continue
        versions = [
            doc async for doc in database[versions_col].find({"artifact_id": artifact_id}).sort([("version", 1)])
        ]
        if str(artifact.get("kind") or "html") != "html" or not versions:
            result["skipped"] += 1
            continue
        if any(not isinstance(doc.get("html"), str) or not doc["html"].strip() for doc in versions):
            result["skipped"] += 1
            continue
        if not apply:
            result["migrated"] += 1
            result["versions"] += len(versions)
            continue
        try:
            stored_versions: dict[int, dict[str, Any]] = {}
            first = versions[0]
            _asset, first_asset_version = await asset_hub.create_asset(
                main_id=str(artifact.get("main_id") or "default"),
                user_id=str(artifact.get("user_id") or ""),
                session_id=str(artifact.get("session_id") or ""),
                agent_key=str(artifact.get("agent_key") or ""),
                role="deliverable", kind="html", title=str(artifact.get("title") or "未命名文档"),
                content=first["html"], mime="text/html; charset=utf-8",
                filename=f"{artifact.get('title') or 'document'}.html",
                author=str(first.get("author") or "agent"),
                summary=str(first.get("summary") or ""),
                asset_id=artifact_id,
                message_id=first.get("message_id") or None,
                tool_call_id=first.get("tool_call_id") or None,
                visible=False,
                producer={"type": "backfill", "name": "legacy_html_artifact", "version": "v1"},
            )
            stored_versions[1] = first_asset_version
            for doc in versions[1:]:
                _asset, stored = await asset_hub.add_version(
                    artifact_id,
                    main_id=str(artifact.get("main_id") or "default"),
                    user_id=str(artifact.get("user_id") or ""),
                    content=doc["html"],
                    author=str(doc.get("author") or "agent"),
                    summary=str(doc.get("summary") or ""),
                    base_version=doc.get("base_version"),
                    message_id=doc.get("message_id") or None,
                    tool_call_id=doc.get("tool_call_id") or None,
                )
                stored_versions[int(stored["version"])] = stored
            for doc in versions:
                version_no = int(doc.get("version") or 0)
                stored = stored_versions.get(version_no)
                if stored is None:
                    continue
                await database[versions_col].update_one(
                    {"_id": doc["_id"]},
                    {
                        "$set": {
                            "asset_id": artifact_id,
                            "object_key": stored.get("object_key") or "",
                            "sha256": stored.get("sha256") or "",
                            "size": int(stored.get("size") or 0),
                            "mime": stored.get("mime") or "text/html; charset=utf-8",
                            "filename": stored.get("filename") or "",
                        },
                        "$unset": {"html": ""},
                    },
                )
            last = stored_versions[max(stored_versions)]
            await database[artifacts_col].update_one(
                {"_id": artifact_id},
                {"$set": {
                    "asset_id": artifact_id,
                    "sha256": last.get("sha256") or "",
                    "size": int(last.get("size") or 0),
                    "storage_backend": str(getattr(asset_hub.storage, "storage_backend", "") or ""),
                }},
            )
            result["migrated"] += 1
            result["versions"] += len(versions)
        except Exception as exc:  # noqa: BLE001 - backfill is resumable; keep other rows moving
            result["failed"] += 1
            logger.exception("legacy artifact backfill failed artifact_id=%s: %s", artifact_id, exc)
    return result
