"""Directory resources (``references/`` ``scripts/`` ``assets/``) for ordinary Skills.

A platform-authored ordinary Skill keeps its editable Markdown in
``skill_markdown`` and may additionally carry Agent Skills resources. Every
resource mutation rebuilds a ZIP bundle in memory and stores it in
``skill_packages`` using the same shape as ``install-zip`` (``files`` manifest,
``archive_base64``, ``root_prefix``). The Skill draft receives the new
``package_id`` / ``package_digest`` / ``package_files`` so publish snapshots,
rollbacks and business-agent Skill pins keep resolving the exact bundle they
shipped with (old packages are retained).

Only text files under the three Agent Skills resource directories are managed;
``scripts/`` files are stored/exported but never executed here.
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import io
import posixpath
import re
import stat
import uuid
import zipfile
from typing import Any

from motor.motor_asyncio import AsyncIOMotorGridFSBucket

from app.services.skill_lifecycle import FIELDS, OrganizationSkillLifecycle
from app.services.skill_md import (
    DESCRIPTION_MAX_LENGTH,
    NAME_MAX_LENGTH,
    SkillMdError,
    serialize_skill_md,
)

RESOURCE_PREFIXES = ("references/", "scripts/", "assets/")
# The archive is stored inline (archive_base64) in skill_packages, so keep the
# bundle well below MongoDB's 16 MiB document limit.
MAX_ARCHIVE_BYTES = 8 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 16 * 1024 * 1024
MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_FILES = 1000
MAX_PATH_LENGTH = 512
ARCHIVE_BUCKET = "skill_archives"


class SkillDirectoryError(ValueError):
    def __init__(self, message: str, *, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def is_resource_path(path: str) -> bool:
    """True for a normalized relative path under references/ scripts/ assets/."""
    value = str(path or "")
    if not value or len(value) > MAX_PATH_LENGTH or "\x00" in value or "\\" in value:
        return False
    if any(ord(ch) < 32 for ch in value):
        return False
    if not value.startswith(RESOURCE_PREFIXES):
        return False
    if posixpath.normpath(value) != value:
        return False
    parts = value.split("/")
    return len(parts) >= 2 and all(part not in {"", ".", ".."} for part in parts)


def normalize_skill_file_path(raw: str) -> str:
    value = str(raw or "")
    if value != value.strip() or not is_resource_path(value):
        raise SkillDirectoryError(
            "文件路径仅允许 references/、scripts/、assets/ 目录下的相对路径，且不能包含 ..",
            status_code=400,
        )
    return value


def _default_slug(skill: dict[str, Any]) -> str:
    config = skill.get("config") if isinstance(skill.get("config"), dict) else {}
    stored = config.get("skillMd") if isinstance(config.get("skillMd"), dict) else {}
    name = str(stored.get("name") or "").strip()
    if name:
        return name[:NAME_MAX_LENGTH]
    slug = re.sub(r"[^a-z0-9]+", "-", str(skill.get("name") or "").lower()).strip("-")
    slug = slug[:NAME_MAX_LENGTH].strip("-")
    return slug or ("skill-" + str(skill.get("_id") or uuid.uuid4().hex)[:8])


def render_skill_md(skill: dict[str, Any], *, allow_fallback: bool = False) -> str:
    """Render the Skill as Agent Skills ``SKILL.md`` (frontmatter + body)."""
    config = skill.get("config") if isinstance(skill.get("config"), dict) else {}
    stored = config.get("skillMd") if isinstance(config.get("skillMd"), dict) else {}
    body = str(config.get("skillMarkdown") or skill.get("skill_markdown") or "").strip()
    name = str(stored.get("name") or skill.get("package_slug") or "").strip()
    if not name:
        name = re.sub(r"[^a-z0-9]+", "-", str(skill.get("name") or "").lower()).strip("-")[:NAME_MAX_LENGTH].strip("-")
    description = str(skill.get("description") or "").strip()
    if allow_fallback:
        name = name or "skill"
        if not description:
            description = str(skill.get("name") or "Skill").strip() or "Skill"
        description = description[:DESCRIPTION_MAX_LENGTH]
    metadata: dict[str, Any] = {"name": name or "skill", "description": description}
    for key in ("license", "compatibility", "metadata", "allowedTools"):
        if stored.get(key) not in (None, "", [], {}):
            metadata[key] = stored[key]
    return serialize_skill_md(metadata, body)


def _ordered_paths(entries: dict[str, bytes]) -> list[str]:
    return sorted(entries, key=lambda path: (path != "SKILL.md", path))


def build_zip_bytes(entries: dict[str, bytes]) -> bytes:
    """Deterministic ZIP (fixed timestamps) so the same content yields one digest."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path in _ordered_paths(entries):
            info = zipfile.ZipInfo(path, date_time=(2020, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, entries[path])
    return buffer.getvalue()


def build_manifest(entries: dict[str, bytes]) -> list[dict[str, Any]]:
    return [
        {"path": path, "size": len(entries[path]), "sha256": hashlib.sha256(entries[path]).hexdigest()}
        for path in _ordered_paths(entries)
    ]


def build_entries(skill: dict[str, Any], resources: dict[str, bytes]) -> dict[str, bytes]:
    entries = {path: data for path, data in resources.items() if is_resource_path(path)}
    config = skill.get("config") if isinstance(skill.get("config"), dict) else {}
    body = str(config.get("skillMarkdown") or skill.get("skill_markdown") or "").strip()
    if body:
        try:
            entries["SKILL.md"] = render_skill_md(skill, allow_fallback=True).encode("utf-8")
        except SkillMdError:
            entries.pop("SKILL.md", None)
    return entries


def resources_from_archive(archive: bytes) -> dict[str, bytes]:
    if not archive:
        return {}
    resources: dict[str, bytes] = {}
    try:
        with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
            for info in bundle.infolist():
                path = str(info.filename or "")
                if info.is_dir() or not is_resource_path(path):
                    continue
                resources[path] = bundle.read(info)
    except (zipfile.BadZipFile, OSError):
        raise SkillDirectoryError("技能包归档已损坏", status_code=500) from None
    return resources


async def read_package_archive(db: Any, package: dict[str, Any]) -> bytes:
    encoded = str(package.get("archive_base64") or "")
    if encoded:
        try:
            return base64.b64decode(encoded, validate=True)
        except Exception:
            raise SkillDirectoryError("技能包归档已损坏", status_code=500) from None
    file_id = str(package.get("archive_gridfs_id") or "")
    if file_id:
        try:
            stream = await AsyncIOMotorGridFSBucket(db, bucket_name=ARCHIVE_BUCKET).open_download_stream(file_id)
            chunks: list[bytes] = []
            while chunk := await stream.read(1024 * 1024):
                chunks.append(chunk)
            return b"".join(chunks)
        except Exception:
            raise SkillDirectoryError("无法读取技能包归档", status_code=500) from None
    return b""


async def resources_from_package(db: Any, package: dict[str, Any]) -> dict[str, bytes]:
    return resources_from_archive(await read_package_archive(db, package))


async def current_package(db: Any, main_id: str, skill: dict[str, Any]) -> dict[str, Any] | None:
    package_id = str(skill.get("package_id") or "")
    if not package_id:
        return None
    return await db.skill_packages.find_one({"_id": package_id, "main_id": main_id})


def list_resource_files(package: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not package:
        return []
    out: list[dict[str, Any]] = []
    for item in package.get("files") or []:
        if not isinstance(item, dict):
            continue
        path = str(item.get("path") or "")
        if not is_resource_path(path):
            continue
        out.append({"path": path, "size": int(item.get("size") or 0)})
    return sorted(out, key=lambda item: item["path"])


async def create_package(
    db: Any, *, main_id: str, skill: dict[str, Any], resources: dict[str, bytes], source: dict[str, Any] | None = None,
) -> dict[str, Any]:
    entries = build_entries(skill, resources)
    archive = build_zip_bytes(entries)
    if len(archive) > MAX_ARCHIVE_BYTES:
        raise SkillDirectoryError("技能目录文件总大小超过 8 MiB 限制", status_code=413)
    digest = hashlib.sha256(archive).hexdigest()
    package_id = uuid.uuid4().hex
    package = {
        "_id": package_id,
        "main_id": main_id,
        "owner_scope": "organization",
        "owner_id": main_id,
        "slug": str(skill.get("package_slug") or "").strip() or _default_slug(skill),
        "version": str(skill.get("package_version") or "1.0.0").strip() or "1.0.0",
        "digest": digest,
        "root_prefix": "",
        "archive_base64": base64.b64encode(archive).decode("ascii"),
        "files": build_manifest(entries),
        "kind": "ordinary",
        "children": [],
        "source": dict(source or {"kind": "platform_directory"}),
        "created_at": _now(),
    }
    await db.skill_packages.insert_one(package)
    return package


async def apply_package_to_skill(db: Any, *, main_id: str, current: dict[str, Any], package: dict[str, Any]) -> None:
    """Record the new package on the Skill draft; live release stays untouched."""
    lifecycle = OrganizationSkillLifecycle()
    base = {key: current[key] for key in FIELDS if key in current}
    base.update(dict(current.get("draft") or {}))
    patch = package_fields(package)
    try:
        await lifecycle.save(main_id=main_id, skill_id=str(current["_id"]), draft={**base, **patch})
    except Exception:
        await db.skill_packages.delete_one({"_id": package["_id"]})
        raise
    previous = [str(item) for item in current.get("previous_package_ids") or [] if str(item)]
    for candidate in (str(current.get("package_id") or ""), str((current.get("draft") or {}).get("package_id") or "")):
        if candidate and candidate != package["_id"] and candidate not in previous:
            previous.append(candidate)
    await db.skills.update_one(
        {"_id": current["_id"], "main_id": main_id},
        {"$set": {"previous_package_ids": previous, "updated_at": _now()}},
    )


def package_fields(package: dict[str, Any]) -> dict[str, Any]:
    """Skill document fields mirroring an installed ``skill_packages`` row."""
    return {
        "package_id": package["_id"],
        "package_slug": package["slug"],
        "package_version": package["version"],
        "package_digest": package["digest"],
        "package_files": package["files"],
        "package_kind": "ordinary",
        "package_children": [],
        "package_warnings": [],
    }


async def set_skill_resource(
    db: Any, *, main_id: str, current: dict[str, Any], path: str, content: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Add or overwrite one text resource; returns (package, resources)."""
    clean_path = normalize_skill_file_path(path)
    if not isinstance(content, str):
        raise SkillDirectoryError("content 必须是文本字符串", status_code=400)
    data = content.encode("utf-8")
    if len(data) > MAX_FILE_BYTES:
        raise SkillDirectoryError("单个文件不能超过 8 MiB", status_code=413)
    display = OrganizationSkillLifecycle().display(current)
    package = await current_package(db, main_id, display)
    resources = await resources_from_package(db, package) if package else {}
    resources[clean_path] = data
    if len(resources) > MAX_FILES:
        raise SkillDirectoryError(f"技能目录文件数不能超过 {MAX_FILES}", status_code=413)
    if sum(len(value) for value in resources.values()) > MAX_UNCOMPRESSED_BYTES:
        raise SkillDirectoryError("技能目录文件总大小超过 16 MiB 限制", status_code=413)
    new_package = await create_package(db, main_id=main_id, skill=display, resources=resources)
    await apply_package_to_skill(db, main_id=main_id, current=current, package=new_package)
    return new_package, resources


async def delete_skill_resource(
    db: Any, *, main_id: str, current: dict[str, Any], path: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    clean_path = normalize_skill_file_path(path)
    display = OrganizationSkillLifecycle().display(current)
    package = await current_package(db, main_id, display)
    resources = await resources_from_package(db, package) if package else {}
    if clean_path not in resources:
        raise LookupError("文件不存在")
    resources.pop(clean_path)
    new_package = await create_package(db, main_id=main_id, skill=display, resources=resources)
    await apply_package_to_skill(db, main_id=main_id, current=current, package=new_package)
    return new_package, resources


def _safe_zip_entry_path(raw: str) -> str:
    value = str(raw or "")
    if not value or "\x00" in value or "\\" in value or value.startswith("/"):
        raise SkillDirectoryError(f"ZIP 包含不安全的路径：{value}", status_code=400)
    normalized = posixpath.normpath(value)
    if normalized in {"", ".", ".."} or normalized.startswith("../") or normalized.startswith("/"):
        raise SkillDirectoryError(f"ZIP 包含不安全的路径：{value}", status_code=400)
    return normalized.rstrip("/")


def parse_skill_zip(content: bytes) -> dict[str, Any]:
    """Parse an imported Skill ZIP (root or single-directory SKILL.md).

    Returns ``{skill_md, parsed, resources}``; resource paths are relative to the
    Skill root. Only ``references/`` ``scripts/`` ``assets/`` files are accepted.
    """
    if not content:
        raise SkillDirectoryError("ZIP 文件为空", status_code=400)
    if len(content) > MAX_ARCHIVE_BYTES:
        raise SkillDirectoryError("Skill ZIP 不能超过 8 MiB", status_code=413)
    try:
        archive = zipfile.ZipFile(io.BytesIO(content))
    except (zipfile.BadZipFile, OSError):
        raise SkillDirectoryError("上传的文件不是有效的 ZIP 归档", status_code=400) from None
    entries: list[tuple[zipfile.ZipInfo, str]] = []
    seen: set[str] = set()
    total = 0
    with archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            path = _safe_zip_entry_path(info.filename)
            if path.startswith("__MACOSX/") or "/__MACOSX/" in path:
                continue
            if info.flag_bits & 0x1:
                raise SkillDirectoryError("不支持加密的 ZIP 归档", status_code=400)
            mode = (info.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode):
                raise SkillDirectoryError("ZIP 不能包含符号链接", status_code=400)
            if path in seen:
                raise SkillDirectoryError(f"ZIP 包含重复路径：{path}", status_code=400)
            seen.add(path)
            if info.file_size > MAX_FILE_BYTES:
                raise SkillDirectoryError(f"ZIP 内单个文件不能超过 8 MiB：{path}", status_code=413)
            if info.compress_size and info.file_size / info.compress_size > 200:
                raise SkillDirectoryError(f"ZIP 条目压缩比异常：{path}", status_code=400)
            total += info.file_size
            if total > MAX_UNCOMPRESSED_BYTES:
                raise SkillDirectoryError("ZIP 解压后总大小超过 16 MiB 限制", status_code=413)
            if len(entries) >= MAX_FILES:
                raise SkillDirectoryError(f"ZIP 内文件数不能超过 {MAX_FILES}", status_code=413)
            entries.append((info, path))

        roots = [path for _, path in entries if path == "SKILL.md" or path.endswith("/SKILL.md")]
        if not roots:
            raise SkillDirectoryError("ZIP 中缺少 SKILL.md", status_code=400)
        if len(roots) != 1:
            raise SkillDirectoryError("ZIP 只能包含一个 Skill（发现多个 SKILL.md）", status_code=400)
        skill_path = roots[0]
        prefix = skill_path[: -len("SKILL.md")]
        if prefix and len(prefix.rstrip("/").split("/")) != 1:
            raise SkillDirectoryError("仅支持 ZIP 根目录或单层目录中的 SKILL.md", status_code=400)
        for _, path in entries:
            if prefix and not path.startswith(prefix):
                raise SkillDirectoryError(f"文件不在 Skill 根目录内：{path}", status_code=400)
        try:
            skill_md = archive.read(next(info for info, path in entries if path == skill_path)).decode("utf-8-sig")
        except UnicodeDecodeError:
            raise SkillDirectoryError("SKILL.md 必须是 UTF-8 编码的文本", status_code=400) from None
        resources: dict[str, bytes] = {}
        for info, path in entries:
            relative = path[len(prefix):] if prefix else path
            if relative == "SKILL.md" or relative == "_meta.json":
                continue
            if not is_resource_path(relative):
                raise SkillDirectoryError(
                    f"仅支持 references/、scripts/、assets/ 目录下的文件：{relative}", status_code=400,
                )
            resources[relative] = archive.read(info)
    return {"skill_md": skill_md, "resources": resources}
