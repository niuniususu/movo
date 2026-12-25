from __future__ import annotations

import datetime
import hashlib
import json
import re
import uuid
from typing import Any

from app.core.db import get_db


RELEASE_COLLECTION = "organization_skill_releases"
# ``skill_markdown`` is part of the versioned content so ordinary (markdown)
# Skills get the same draft -> publish -> rollback semantics as workflow and
# writing-style Skills.
# Package fields are versioned too: a business Agent pins a Skill release, and
# that release must keep resolving the exact bundle (directory files) it shipped.
PACKAGE_FIELDS = (
    "package_id", "package_slug", "package_version", "package_digest",
    "package_files", "package_kind", "package_warnings", "package_children",
)
FIELDS = ("name", "description", "scenario", "type", "config", "skill_markdown", *PACKAGE_FIELDS)


def now() -> datetime.datetime: return datetime.datetime.now(datetime.timezone.utc)
def snapshot(row: dict[str, Any]) -> dict[str, Any]: return {key: row[key] for key in FIELDS if key in row}
def digest(row: dict[str, Any]) -> str: return hashlib.sha256(json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


class OrganizationSkillLifecycle:
    async def initialize(self, *, main_id: str, skill_id: str, draft: dict[str, Any]) -> None:
        await get_db().skills.update_one({"_id": skill_id, "main_id": main_id}, {"$set": {
            "authoring_mode": "platform", "publication_status": "draft", "draft": snapshot(draft),
            "draft_revision": 1, "has_unpublished_changes": True, "draft_updated_at": now(),
        }})

    async def save(self, *, main_id: str, skill_id: str, draft: dict[str, Any]) -> dict[str, Any]:
        db = get_db(); query = {"_id": skill_id, "main_id": main_id}; row = await db.skills.find_one(query)
        if row is None: raise LookupError("技能不存在")
        baseline = await self._baseline(row)
        draft_data = snapshot(draft)
        await db.skills.update_one(query, {"$set": {**baseline, "authoring_mode": "platform", "draft": draft_data,
            "draft_revision": int(row.get("draft_revision") or 0) + 1, "draft_updated_at": now(),
            "has_unpublished_changes": digest(draft_data) != str(baseline.get("published_digest") or row.get("published_digest") or "")}})
        return await db.skills.find_one(query) or row

    async def publish(self, *, main_id: str, skill_id: str, version: str = "", notes: str = "", expected_draft_digest: str | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
        db = get_db(); query = {"_id": skill_id, "main_id": main_id}; row = await db.skills.find_one(query)
        if row is None: raise LookupError("技能不存在")
        draft = dict(row.get("draft") or snapshot(row)); current = str(row.get("published_version") or "")
        if str(draft.get("type") or "") == "ordinary":
            markdown = str(draft.get("skill_markdown") or (draft.get("config") or {}).get("skillMarkdown") or "").strip()
            if not markdown:
                raise ValueError("业务规范内容不能为空，请先填写业务规范正文再发布")
        if expected_draft_digest is not None and digest(draft) != expected_draft_digest:
            raise ValueError('skill_draft_snapshot_changed')
        next_version = self._version(version) if version else self._next(current)
        if await db[RELEASE_COLLECTION].find_one({"main_id": main_id, "skill_id": skill_id, "version": next_version}):
            raise FileExistsError("该版本号已存在")
        stamp = now(); release = {"_id": uuid.uuid4().hex, "main_id": main_id, "skill_id": skill_id,
            "version": next_version, "digest": digest(draft), "snapshot": draft, "release_notes": notes.strip()[:2000], "created_at": stamp}
        await db[RELEASE_COLLECTION].insert_one(release)
        await db.skills.update_one(query, {"$set": {**draft, "publication_status": "published", "published_version": next_version,
            "published_digest": release["digest"], "published_release_id": release["_id"], "published_at": stamp,
            "draft": draft, "has_unpublished_changes": False, "updated_at": stamp}})
        return await db.skills.find_one(query) or row, release

    async def rollback(self, *, main_id: str, skill_id: str, version: str) -> tuple[dict[str, Any], dict[str, Any]]:
        """Make an existing immutable release the current live Skill content again.

        Restores the release snapshot into the top-level fields the runtime reads
        (so the next turn compiles the rolled-back content), and resets the draft
        to the same snapshot. The release history is never mutated.
        """
        db = get_db(); query = {"_id": skill_id, "main_id": main_id}; row = await db.skills.find_one(query)
        if row is None: raise LookupError("技能不存在")
        release = await db[RELEASE_COLLECTION].find_one({"main_id": main_id, "skill_id": skill_id, "version": str(version)})
        if release is None: raise LookupError("版本不存在")
        data = dict(release.get("snapshot") or {})
        stamp = now()
        update: dict[str, Any] = {"$set": {
            **data,
            "publication_status": "published",
            "published_version": str(release["version"]),
            "published_digest": release["digest"],
            "published_release_id": release["_id"],
            "published_at": stamp,
            "draft": data,
            "has_unpublished_changes": False,
            "draft_revision": int(row.get("draft_revision") or 0) + 1,
            "draft_updated_at": stamp,
            "updated_at": stamp,
        }}
        missing = {key: "" for key in FIELDS if key not in data}
        if missing:
            # A release created before the Skill had a bundle must not keep the
            # newer live package fields around after rollback.
            update["$unset"] = missing
        await db.skills.update_one(query, update)
        return await db.skills.find_one(query) or row, release

    async def releases(self, *, main_id: str, skill_id: str) -> list[dict[str, Any]]:
        db = get_db(); query = {"_id": skill_id, "main_id": main_id}; skill = await db.skills.find_one(query)
        if skill is None: raise LookupError("技能不存在")
        baseline = await self._baseline(skill)
        if baseline: await db.skills.update_one(query, {"$set": baseline})
        rows = await db[RELEASE_COLLECTION].find({"main_id": main_id, "skill_id": skill_id}).sort("created_at", -1).limit(20).to_list(length=20)
        current = str(skill.get("published_version") or "")
        return [{"id": str(row["_id"]), "version": str(row["version"]), "digest": str(row.get("digest") or ""),
                 "releaseNotes": str(row.get("release_notes") or ""), "createdAt": row["created_at"].isoformat(),
                 "isCurrent": str(row["version"]) == current} for row in rows]

    async def _baseline(self, row: dict[str, Any]) -> dict[str, Any]:
        if row.get("publication_status") == "draft" and not row.get("published_version"): return {}
        if row.get("published_version") and row.get("published_digest"): return {}
        db = get_db(); data = snapshot(row); release = {"_id": uuid.uuid4().hex, "main_id": row["main_id"], "skill_id": row["_id"],
            "version": "1.0.0", "digest": digest(data), "snapshot": data, "release_notes": "", "created_at": row.get("created_at") or now(), "migrated": True}
        existing = await db[RELEASE_COLLECTION].find_one({"main_id": row["main_id"], "skill_id": row["_id"], "version": "1.0.0"})
        if existing: release = existing
        else: await db[RELEASE_COLLECTION].insert_one(release)
        return {"publication_status": "published", "published_version": "1.0.0", "published_digest": release["digest"], "published_release_id": release["_id"]}

    @staticmethod
    def view(row: dict[str, Any]) -> dict[str, Any]:
        # Platform-authored ordinary Skills may carry a package_id (directory
        # files) while still using draft -> publish -> rollback lifecycle.
        packaged = bool(row.get("package_id")) and str(row.get("authoring_mode") or "") != "platform"
        version = str(row.get("package_version") or "") if packaged else str(row.get("published_version") or ("1.0.0" if row.get("authoring_mode") != "platform" else ""))
        return {"authoringMode": "package" if packaged else "platform", "publicationStatus": "package" if packaged else str(row.get("publication_status") or ("published" if version else "draft")),
            # A platform draft may already carry a draft package_version; it is
            # not published until a release exists, so never report that as the
            # published version.
            "publishedVersion": version, "publishedReleaseId": str(row.get("published_release_id") or ""),
            "draftRevision": int(row.get("draft_revision") or 0), "hasUnpublishedChanges": bool(row.get("has_unpublished_changes"))}

    @staticmethod
    def display(row: dict[str, Any]) -> dict[str, Any]: return {**row, **dict(row.get("draft") or {})} if row.get("authoring_mode") == "platform" else row
    @staticmethod
    def _version(value: str) -> str:
        result = value.strip().lstrip("v")
        if not re.fullmatch(r"\d+\.\d+\.\d+", result): raise ValueError("版本号应为 1.2.0 格式")
        return result
    @classmethod
    def _next(cls, current: str) -> str:
        if not current: return "1.0.0"
        major, minor, patch = map(int, cls._version(current).split(".")); return f"{major}.{minor}.{patch + 1}"
