"""Deep module for durable conversation assets (files + metadata + versions).

Design rules enforced here instead of in every generator/exporter:

* file bytes live in object storage (local disk or OSS, selected by
  ``STORAGE_BACKEND``, default local); Mongo only stores metadata and an
  immutable ``object_key``/``sha256`` reference;
* every write creates an immutable version; edits append versions;
* signed URLs are never persisted: they are minted only in public views and
  :func:`AssetHub.resolve_content`;
* ``role`` separates source uploads, derived parse output, user-facing
  deliverables and cached exports. Only deliverables are conversation
  outputs; parsing never implies knowledge-base ingestion.
"""
from __future__ import annotations

import hashlib
import mimetypes
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from pymongo.errors import DuplicateKeyError

from app.core.db import get_db
from app.utils.oss_uploader import ObjectStorageClient

ASSETS = "movo_assets"
VERSIONS = "movo_asset_versions"
LINKS = "movo_asset_links"
ASSET_ID_PREFIX = "ast_"
ROLES = frozenset({"source", "derived", "deliverable", "export"})
MAX_TITLE_CHARS = 240
MAX_FILENAME_CHARS = 240
MAX_SUMMARY_CHARS = 2000
ASSET_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{2,79}$")

_MIME_BY_KIND = {
    "html": "text/html; charset=utf-8",
    "markdown": "text/markdown; charset=utf-8",
    "md": "text/markdown; charset=utf-8",
    "txt": "text/plain; charset=utf-8",
    "json": "application/json; charset=utf-8",
    "image": "application/octet-stream",
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}


class AssetError(Exception):
    """Validation / storage failure with an HTTP-friendly code."""

    def __init__(self, code: str, status_code: int = 400, message: str | None = None, **extra: Any) -> None:
        super().__init__(code)
        self.code = code
        self.status_code = status_code
        self.message = message or code
        self.extra = extra


def _now() -> datetime:
    return datetime.now(timezone.utc)


def iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return str(value)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _bytes(value: Any) -> bytes:
    if isinstance(value, bytes):
        return value
    if isinstance(value, bytearray):
        return bytes(value)
    if isinstance(value, str):
        return value.encode("utf-8")
    if value is None:
        return b""
    raise AssetError("invalid_content", 400, "content must be bytes, str or omitted")


def _clean_filename(filename: Any, kind: str, mime: str) -> str:
    raw = str(filename or "").strip().replace("\\", "/").rsplit("/", 1)[-1]
    raw = "".join(ch for ch in raw if ch >= " " and ch not in '<>:"|?*').strip()
    if not raw or raw in {".", ".."}:
        ext = mimetypes.guess_extension((mime or "").split(";", 1)[0].strip()) or ""
        raw = f"{kind or 'asset'}{ext or '.bin'}"
    return raw[:MAX_FILENAME_CHARS]


def _clean_title(title: Any, filename: str = "") -> str:
    raw = " ".join(str(title or "").split()).strip()
    if not raw:
        raw = filename or "未命名资产"
    return raw[:MAX_TITLE_CHARS]


def _infer_mime(kind: str, mime: str, filename: str) -> str:
    explicit = str(mime or "").strip()
    if explicit:
        return explicit
    known = _MIME_BY_KIND.get(str(kind or "").lower())
    if known:
        return known
    guessed = mimetypes.guess_type(filename or "")[0]
    return guessed or "application/octet-stream"


def _safe_segment(value: Any, fallback: str) -> str:
    text = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value or "").strip())[:80]
    return text if text and text not in {".", ".."} else fallback


class AssetHub:
    """Owns asset metadata, immutable versions and their storage objects."""

    def __init__(self, *, db: Any = None, storage: Any = None) -> None:
        self._db = db
        self._storage = storage

    @property
    def db(self) -> Any:
        return self._db if self._db is not None else get_db()

    @property
    def storage(self) -> Any:
        if self._storage is None:
            self._storage = ObjectStorageClient()
        return self._storage

    # -- indexes ---------------------------------------------------------
    async def ensure_indexes(self, db: Any = None) -> None:
        database = db if db is not None else self.db
        await database[VERSIONS].create_index(
            [("asset_id", 1), ("version", 1)], unique=True, name="movo_asset_versions_asset_version"
        )
        await database[ASSETS].create_index(
            [("main_id", 1), ("session_id", 1), ("updated_at", -1)],
            name="movo_assets_session_updated",
        )
        await database[ASSETS].create_index(
            [("main_id", 1), ("role", 1), ("updated_at", -1)],
            name="movo_assets_scope_role_updated",
        )
        await database[ASSETS].create_index(
            [("export_key", 1)], unique=True, name="movo_assets_export_key",
            partialFilterExpression={"export_key": {"$exists": True}},
        )
        await database[ASSETS].create_index(
            [("main_id", 1), ("external_key", 1)], unique=True,
            name="movo_assets_scope_external_key",
            partialFilterExpression={"external_key": {"$exists": True}},
        )
        await database[LINKS].create_index(
            [("main_id", 1), ("session_id", 1), ("asset_id", 1)],
            name="movo_asset_links_session_asset",
        )

    # -- internal helpers ------------------------------------------------
    def _object_key(self, main_id: str, asset_id: str, version: int, filename: str, mime: str, sha256: str) -> str:
        ext = ""
        name = _clean_filename(filename, "asset", mime)
        if "." in name:
            ext = "." + name.rsplit(".", 1)[-1].lower()[:12]
        tenant = _safe_segment(main_id, "default")
        return f"assets/{tenant}/{asset_id}/v{version}-{sha256[:12]}{ext}"

    async def _discard_object(self, object_key: str) -> None:
        delete = getattr(self.storage, "delete_bytes", None)
        if callable(delete):
            try:
                delete(object_key)
            except Exception:  # best effort cleanup only
                pass

    @staticmethod
    def _scope_filter(main_id: str, user_id: str | None = None) -> dict[str, Any]:
        query: dict[str, Any] = {"main_id": str(main_id or "")}
        if user_id is not None:
            query["user_id"] = str(user_id)
        return query

    @staticmethod
    def _asset_id(asset_id: str | None) -> str:
        if asset_id:
            candidate = str(asset_id).strip()
            if not ASSET_ID_RE.match(candidate):
                raise AssetError("invalid_asset_id", 400)
            return candidate
        return f"{ASSET_ID_PREFIX}{uuid.uuid4().hex[:16]}"

    async def _add_link(
        self,
        *,
        asset_id: str,
        main_id: str,
        user_id: str,
        session_id: str,
        message_id: str | None,
        block_id: str | None,
        tool_call_id: str | None,
        visible: bool,
    ) -> dict[str, Any]:
        link_id = "astl_" + uuid.uuid4().hex[:20]
        link_doc = {
            "_id": link_id,
            "asset_id": asset_id,
            "main_id": main_id,
            "user_id": user_id,
            "session_id": session_id,
            "message_id": message_id or "",
            "block_id": block_id or "",
            "tool_call_id": tool_call_id or "",
            "visible": bool(visible),
            "created_at": _now(),
        }
        await self.db[LINKS].insert_one(dict(link_doc))
        return link_doc

    # -- writes ----------------------------------------------------------
    async def create_asset(
        self,
        *,
        main_id: str,
        role: str,
        kind: str,
        title: str,
        content: Any = None,
        object_key: str = "",
        mime: str = "",
        filename: str = "",
        user_id: str = "",
        session_id: str = "",
        agent_key: str = "",
        author: str = "agent",
        summary: str = "",
        producer: dict[str, Any] | None = None,
        source_asset_id: str = "",
        source_version: int | None = None,
        relation: str = "",
        asset_id: str | None = None,
        message_id: str | None = None,
        tool_call_id: str | None = None,
        block_id: str | None = None,
        visible: bool | None = None,
        external_key: str = "",
        export_key: str = "",
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Create one logical asset with version 1.

        ``content`` bytes are written under the new immutable object key. If
        ``object_key`` is supplied the object is expected to already exist
        (used when a service uploaded it just before registering metadata).
        """
        role = str(role or "").strip().lower()
        if role not in ROLES:
            raise AssetError("invalid_role", 400)
        kind = str(kind or "").strip().lower() or "document"
        main_id = str(main_id or "").strip()
        if not main_id:
            # Legacy callers that do not know their tenant still get a valid
            # bucket; the empty scope never widens access.
            main_id = "default"
        user_id = str(user_id or "")
        session_id = str(session_id or "")
        asset_id_value = self._asset_id(asset_id)
        data: bytes | None = None
        if content is not None:
            data = _bytes(content)
        if not object_key and data is None:
            raise AssetError("content_required", 400)
        sha = _sha256(data) if data is not None else ""
        size = len(data) if data is not None else 0
        if not object_key:
            filename_clean = _clean_filename(filename, kind, mime)
            mime_clean = _infer_mime(kind, mime, filename_clean)
            object_key_value = self._object_key(main_id, asset_id_value, 1, filename_clean, mime_clean, sha)
            self.storage.write_bytes(object_key_value, data or b"", content_type=mime_clean)
        else:
            object_key_value = str(object_key).strip()
            if not sha:
                raw = self.storage.read_bytes(object_key_value)
                data = _bytes(raw)
                sha, size = _sha256(data), len(data)
            filename_clean = _clean_filename(filename, kind, mime)
            mime_clean = _infer_mime(kind, mime, filename_clean)
        clean_title = _clean_title(title, filename_clean)
        clean_summary = str(summary or "").strip()[:MAX_SUMMARY_CHARS]
        moment = _now()
        producer_doc = dict(producer or {})
        asset_doc: dict[str, Any] = {
            "_id": asset_id_value,
            "main_id": main_id,
            "user_id": user_id,
            "session_id": session_id,
            "agent_key": str(agent_key or ""),
            "role": role,
            "kind": kind,
            "title": clean_title,
            "status": "ready",
            "current_version": 1,
            "last_author": str(author or "agent"),
            "latest_summary": clean_summary,
            "sha256": sha,
            "size": size,
            "mime": mime_clean,
            "filename": filename_clean,
            "storage_backend": str(getattr(self.storage, "storage_backend", "") or ""),
            "created_at": moment,
            "updated_at": moment,
        }
        for optional, value in (
            ("source_asset_id", source_asset_id), ("source_version", source_version),
            ("relation", relation), ("external_key", external_key), ("export_key", export_key),
        ):
            if value not in (None, ""):
                asset_doc[optional] = value
        if producer_doc:
            asset_doc["producer"] = producer_doc
        version_doc: dict[str, Any] = {
            "_id": f"astv_{uuid.uuid4().hex}",
            "asset_id": asset_id_value,
            "version": 1,
            "object_key": object_key_value,
            "sha256": sha,
            "size": size,
            "mime": mime_clean,
            "filename": filename_clean,
            "author": str(author or "agent"),
            "summary": clean_summary,
            "producer": producer_doc,
            "created_at": moment,
            "base_version": None,
        }
        for optional, value in (
            ("source_asset_id", source_asset_id), ("source_version", source_version),
            ("relation", relation), ("message_id", message_id),
            ("tool_call_id", tool_call_id), ("external_key", external_key),
        ):
            if value not in (None, ""):
                version_doc[optional] = value

        await self.db[ASSETS].insert_one(dict(asset_doc))
        try:
            await self.db[VERSIONS].insert_one(dict(version_doc))
            if session_id:
                show = role in {"deliverable"} if visible is None else bool(visible)
                await self._add_link(
                    asset_id=asset_id_value, main_id=main_id, user_id=user_id,
                    session_id=session_id, message_id=message_id, block_id=block_id,
                    tool_call_id=tool_call_id, visible=show,
                )
        except Exception:
            try:
                await self.db[VERSIONS].delete_one({"_id": version_doc["_id"]})
                await self.db[ASSETS].delete_one({"_id": asset_id_value})
                await self.db[LINKS].delete_many({"asset_id": asset_id_value})
            except Exception:
                pass
            if not object_key:
                await self._discard_object(object_key_value)
            raise
        return asset_doc, version_doc

    async def add_version(
        self,
        asset_id: str,
        *,
        main_id: str,
        content: Any,
        filename: str = "",
        mime: str = "",
        user_id: str | None = None,
        summary: str = "",
        author: str = "agent",
        producer: dict[str, Any] | None = None,
        source_asset_id: str = "",
        source_version: int | None = None,
        relation: str = "",
        message_id: str | None = None,
        tool_call_id: str | None = None,
        expected_version: int | None = None,
        title: str | None = None,
        base_version: int | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Append ``current_version + 1`` atomically and return both docs."""
        data = _bytes(content)
        sha, size = _sha256(data), len(data)
        clean_summary = str(summary or "").strip()[:MAX_SUMMARY_CHARS]
        producer_doc = dict(producer or {})
        moment = _now()
        database = self.db
        last_current = 0
        for _ in range(8):
            query = {"_id": str(asset_id), **self._scope_filter(main_id, user_id)}
            asset = await database[ASSETS].find_one(query)
            if asset is None:
                raise AssetError("asset_not_found", 404)
            current = int(asset.get("current_version") or 0)
            last_current = current
            if expected_version is not None and current != expected_version:
                raise AssetError("version_conflict", 409, currentVersion=current)
            new_version = current + 1
            filename_clean = _clean_filename(filename or asset.get("filename") or "", str(asset.get("kind") or ""), mime)
            mime_clean = _infer_mime(str(asset.get("kind") or ""), mime, filename_clean)
            object_key = self._object_key(main_id, str(asset["_id"]), new_version, filename_clean, mime_clean, sha)
            self.storage.write_bytes(object_key, data, content_type=mime_clean)
            version_doc: dict[str, Any] = {
                "_id": f"astv_{uuid.uuid4().hex}",
                "asset_id": str(asset["_id"]), "version": new_version,
                "object_key": object_key, "sha256": sha, "size": size,
                "mime": mime_clean, "filename": filename_clean,
                "author": str(author or "agent"), "summary": clean_summary,
                "producer": producer_doc, "created_at": moment,
                "base_version": base_version if base_version is not None else current,
            }
            for optional, value in (
                ("source_asset_id", source_asset_id or asset.get("source_asset_id") or ""),
                ("source_version", source_version if source_version is not None else asset.get("source_version")),
                ("relation", relation), ("message_id", message_id),
                ("tool_call_id", tool_call_id),
            ):
                if value not in (None, ""):
                    version_doc[optional] = value
            try:
                await database[VERSIONS].insert_one(dict(version_doc))
            except DuplicateKeyError:
                await self._discard_object(object_key)
                continue
            sets: dict[str, Any] = {
                "current_version": new_version, "last_author": str(author or "agent"),
                "latest_summary": clean_summary, "updated_at": moment,
                "sha256": sha, "size": size, "mime": mime_clean, "filename": filename_clean,
            }
            if title:
                sets["title"] = _clean_title(title, filename_clean)
            updated = await database[ASSETS].find_one_and_update(
                {"_id": str(asset["_id"]), "main_id": str(main_id), "current_version": current},
                {"$set": sets}, return_document=True,  # pymongo ReturnDocument.AFTER == True
            )
            if updated is not None:
                return updated, version_doc
            await database[VERSIONS].delete_one({"_id": version_doc["_id"]})
            await self._discard_object(object_key)
        raise AssetError("version_conflict", 409, currentVersion=last_current)

    # -- reads ------------------------------------------------------------
    async def get_asset(
        self, asset_id: str, *, main_id: str, user_id: str | None = None
    ) -> dict[str, Any]:
        doc = await self.db[ASSETS].find_one({"_id": str(asset_id or ""), **self._scope_filter(main_id, user_id)})
        if doc is None:
            raise AssetError("asset_not_found", 404)
        return doc

    async def get_version(
        self, asset_id: str, version: int | None = None, *, main_id: str, user_id: str | None = None
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        asset = await self.get_asset(asset_id, main_id=main_id, user_id=user_id)
        version_no = int(version if version is not None else (asset.get("current_version") or 0))
        if version_no < 1:
            raise AssetError("version_not_found", 404)
        doc = await self.db[VERSIONS].find_one({"asset_id": str(asset["_id"]), "version": version_no})
        if doc is None:
            raise AssetError("version_not_found", 404)
        return asset, doc

    async def read_content(self, asset_id: str, version: int | None = None, *, main_id: str, user_id: str | None = None) -> bytes:
        _asset, version_doc = await self.get_version(asset_id, version, main_id=main_id, user_id=user_id)
        key = str(version_doc.get("object_key") or "")
        if not key:
            raise AssetError("object_not_found", 404)
        return _bytes(self.storage.read_bytes(key))

    async def list_versions(
        self, asset_id: str, *, main_id: str, user_id: str | None = None
    ) -> list[dict[str, Any]]:
        asset = await self.get_asset(asset_id, main_id=main_id, user_id=user_id)
        cursor = self.db[VERSIONS].find({"asset_id": str(asset["_id"])}).sort([("version", -1)])
        return [doc async for doc in cursor]

    async def list_exports(
        self, *, main_id: str, source_asset_id: str, user_id: str | None = None
    ) -> list[dict[str, Any]]:
        query = self._scope_filter(main_id, user_id)
        query.update({"role": "export", "source_asset_id": str(source_asset_id)})
        cursor = self.db[ASSETS].find(query).sort([("updated_at", -1), ("_id", -1)])
        return [doc async for doc in cursor]

    def public_url(self, version_doc: dict[str, Any], *, expires: int | None = None) -> str:
        key = str(version_doc.get("object_key") or "").strip()
        if not key:
            return ""
        return str(self.storage.sign_url(key, expires=expires) or "")

    async def resolve_content(
        self, asset_id: str, version: int | None = None, *, main_id: str, user_id: str | None = None
    ) -> dict[str, Any]:
        asset, version_doc = await self.get_version(asset_id, version, main_id=main_id, user_id=user_id)
        return {
            "asset": asset_public(asset),
            "version": version_public(version_doc),
            "url": self.public_url(version_doc),
            "storageBackend": str(getattr(self.storage, "storage_backend", "") or ""),
        }

    async def list_assets(
        self, *, main_id: str, user_id: str | None = None, session_id: str | None = None,
        role: str | None = None, limit: int = 100,
    ) -> list[dict[str, Any]]:
        query = self._scope_filter(main_id, user_id)
        if role:
            query["role"] = str(role)
        if session_id:
            links = self.db[LINKS].find({"main_id": str(main_id), "session_id": str(session_id)})
            linked_ids: list[str] = []
            async for link in links:
                link_asset = str(link.get("asset_id") or "")
                if link_asset and link_asset not in linked_ids:
                    linked_ids.append(link_asset)
            if not linked_ids:
                return []
            query["_id"] = {"$in": linked_ids}
        bounded = max(1, min(int(limit or 100), 200))
        cursor = self.db[ASSETS].find(query).sort([("updated_at", -1), ("_id", -1)]).limit(bounded)
        return [doc async for doc in cursor]

    async def link_to_conversation(
        self, asset_id: str, *, main_id: str, session_id: str, user_id: str = "",
        message_id: str = "", block_id: str = "", tool_call_id: str = "", visible: bool = True,
    ) -> dict[str, Any]:
        asset = await self.get_asset(asset_id, main_id=main_id)
        doc = await self._add_link(
            asset_id=str(asset["_id"]), main_id=str(main_id), user_id=str(user_id or asset.get("user_id") or ""),
            session_id=str(session_id), message_id=message_id or None, block_id=block_id or None,
            tool_call_id=tool_call_id or None, visible=visible,
        )
        return doc

    # -- idempotent adoption ---------------------------------------------
    async def find_by_external_key(self, main_id: str, external_key: str) -> tuple[dict[str, Any], dict[str, Any]] | None:
        """Find a previously adopted asset by its stable idempotency key."""
        key = str(external_key or "").strip()
        if not key:
            return None
        asset = await self.db[ASSETS].find_one({"main_id": str(main_id or "default"), "external_key": key})
        if asset is None:
            return None
        version_doc = await self.db[VERSIONS].find_one(
            {"asset_id": str(asset["_id"]), "version": int(asset.get("current_version") or 1)}
        )
        if version_doc is None:
            return None
        return asset, version_doc

    async def ensure_asset(
        self, *, external_key: str, **create_kwargs: Any
    ) -> tuple[dict[str, Any], dict[str, Any], bool]:
        """Register an already-produced object once; repeat calls reuse it.

        Generators upload bytes before they know the conversation id. Adoption
        therefore passes ``object_key`` (never re-uploading the bytes) and a
        stable ``external_key``. Concurrent first-writers converge on the same
        row through the unique scope+external_key index.
        """
        key = str(external_key or "").strip()
        if not key:
            asset, version = await self.create_asset(**create_kwargs)
            return asset, version, True
        main_id = str(create_kwargs.get("main_id") or "default")
        existing = await self.find_by_external_key(main_id, key)
        if existing is not None:
            return existing[0], existing[1], False
        create_kwargs["main_id"] = main_id
        create_kwargs["external_key"] = key
        try:
            asset, version = await self.create_asset(**create_kwargs)
            return asset, version, True
        except DuplicateKeyError:
            existing = await self.find_by_external_key(main_id, key)
            if existing is not None:
                return existing[0], existing[1], False
            raise

    # -- exports ----------------------------------------------------------
    @staticmethod
    def export_cache_key(*, source_asset_id: str, source_version: int, fmt: str, renderer_version: str, options_digest: str = "") -> str:
        return f"export:{source_asset_id}:{source_version}:{fmt}:{renderer_version}:{options_digest}"

    async def find_export(self, *, main_id: str, export_key: str) -> tuple[dict[str, Any], dict[str, Any]] | None:
        asset = await self.db[ASSETS].find_one({"main_id": str(main_id), "export_key": export_key})
        if asset is None:
            return None
        version_doc = await self.db[VERSIONS].find_one({"asset_id": str(asset["_id"]), "version": int(asset.get("current_version") or 1)})
        if version_doc is None:
            return None
        return asset, version_doc

    async def get_or_create_export(
        self, *, main_id: str, source_asset_id: str, source_version: int, fmt: str,
        renderer_version: str, render: Callable[[], Awaitable[bytes]],
        title: str, filename: str, mime: str, user_id: str = "", session_id: str = "",
        options_digest: str = "",
    ) -> tuple[dict[str, Any], dict[str, Any], bool]:
        """Return ``(asset, version, cached)`` for one source-version export."""
        key = self.export_cache_key(
            source_asset_id=str(source_asset_id), source_version=int(source_version),
            fmt=str(fmt).lower(), renderer_version=str(renderer_version), options_digest=options_digest,
        )
        existing = await self.find_export(main_id=main_id, export_key=key)
        if existing is not None:
            return existing[0], existing[1], True
        data = await render()
        try:
            asset, version_doc = await self.create_asset(
                main_id=main_id, role="export", kind=str(fmt).lower(), title=title,
                content=data, mime=mime, filename=filename, user_id=user_id,
                session_id=session_id, author="user", summary=f"导出自 {source_asset_id} v{int(source_version)}",
                producer={"type": "renderer", "name": str(fmt).lower(), "version": str(renderer_version)},
                source_asset_id=str(source_asset_id), source_version=int(source_version),
                relation="rendered_from", export_key=key, visible=False,
            )
            return asset, version_doc, False
        except DuplicateKeyError:
            existing = await self.find_export(main_id=main_id, export_key=key)
            if existing is not None:
                return existing[0], existing[1], True
            raise


def asset_public(doc: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": str(doc.get("_id") or ""),
        "role": str(doc.get("role") or ""),
        "kind": str(doc.get("kind") or ""),
        "title": str(doc.get("title") or ""),
        "status": str(doc.get("status") or "ready"),
        "currentVersion": int(doc.get("current_version") or 0),
        "mime": str(doc.get("mime") or ""),
        "filename": str(doc.get("filename") or ""),
        "size": int(doc.get("size") or 0),
        "sha256": str(doc.get("sha256") or ""),
        "createdAt": iso(doc.get("created_at")),
        "updatedAt": iso(doc.get("updated_at")),
    }
    for optional in ("source_asset_id", "source_version", "relation", "session_id", "user_id", "producer"):
        if optional in doc and doc[optional] not in (None, "", {}):
            out[optional] = doc[optional]
    return out


def version_public(doc: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "assetId": str(doc.get("asset_id") or ""),
        "version": int(doc.get("version") or 0),
        "sha256": str(doc.get("sha256") or ""),
        "size": int(doc.get("size") or 0),
        "mime": str(doc.get("mime") or ""),
        "filename": str(doc.get("filename") or ""),
        "author": str(doc.get("author") or "agent"),
        "summary": str(doc.get("summary") or ""),
        "createdAt": iso(doc.get("created_at")),
    }
    for optional in ("source_asset_id", "source_version", "relation", "producer", "message_id", "tool_call_id"):
        if optional in doc and doc[optional] not in (None, "", {}):
            out[optional] = doc[optional]
    return out


_KIND_BY_EXT = {
    "html": "html", "htm": "html",
    "md": "markdown", "markdown": "markdown",
    "txt": "txt", "csv": "txt", "tsv": "txt", "json": "json", "xml": "txt",
    "pdf": "pdf", "docx": "docx", "xlsx": "xlsx", "pptx": "pptx",
    "png": "image", "jpg": "image", "jpeg": "image", "webp": "image",
    "gif": "image", "bmp": "image", "svg": "image",
    "doc": "document", "xls": "spreadsheet", "ppt": "presentation",
}


def infer_asset_kind(filename: Any = "", mime: Any = "", *, default: str = "document") -> str:
    """Small shared filename/MIME-to-kind policy for adoption and APIs."""
    name = str(filename or "").strip().lower()
    ext = name.rsplit(".", 1)[-1] if "." in name else ""
    if ext in _KIND_BY_EXT:
        return _KIND_BY_EXT[ext]
    base = str(mime or "").split(";", 1)[0].strip().lower()
    if base.startswith("image/"):
        return "image"
    if base in {"text/html", "application/xhtml+xml"}:
        return "html"
    if base in {"text/markdown", "text/x-markdown"}:
        return "markdown"
    if base.startswith("text/"):
        return "txt"
    if base == "application/pdf":
        return "pdf"
    if "wordprocessingml" in base:
        return "docx"
    if "spreadsheetml" in base:
        return "xlsx"
    if "presentationml" in base:
        return "pptx"
    return default


_default_hub: AssetHub | None = None


def get_hub() -> AssetHub:
    global _default_hub
    if _default_hub is None:
        _default_hub = AssetHub()
    return _default_hub


async def create_asset(**kwargs: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    return await get_hub().create_asset(**kwargs)


async def ensure_asset(**kwargs: Any) -> tuple[dict[str, Any], dict[str, Any], bool]:
    return await get_hub().ensure_asset(**kwargs)


async def add_version(asset_id: str, **kwargs: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    return await get_hub().add_version(asset_id, **kwargs)


async def get_asset(asset_id: str, **kwargs: Any) -> dict[str, Any]:
    return await get_hub().get_asset(asset_id, **kwargs)


async def list_assets(**kwargs: Any) -> list[dict[str, Any]]:
    return await get_hub().list_assets(**kwargs)


async def resolve_content(asset_id: str, version: int | None = None, **kwargs: Any) -> dict[str, Any]:
    return await get_hub().resolve_content(asset_id, version, **kwargs)


async def get_or_create_export(**kwargs: Any) -> tuple[dict[str, Any], dict[str, Any], bool]:
    return await get_hub().get_or_create_export(**kwargs)
