"""Unit tests for the unified conversation asset hub (no MongoDB/OSS needed)."""
from __future__ import annotations

import copy
import hashlib
import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from pymongo.errors import DuplicateKeyError
from fastapi import HTTPException

_SERVICE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SERVICE_ROOT not in sys.path:
    sys.path.insert(0, _SERVICE_ROOT)

from app.assets import hub as asset_hub  # noqa: E402
from app.api.endpoints import artifact_exports  # noqa: E402
from app.api.endpoints import assets as asset_endpoints  # noqa: E402
from app.assets import backfill as asset_backfill  # noqa: E402
from app.assets import urls as asset_urls  # noqa: E402
from app.enterprise_capabilities.poster import service as poster_service  # noqa: E402
from app.movo_ui import artifact_docs  # noqa: E402
from app.services import attachment_parse  # noqa: E402
from app.services import document_parse_pipeline  # noqa: E402


def _matches(doc: dict, query: dict) -> bool:
    for key, expected in query.items():
        if key == "$or":
            if not any(_matches(doc, part) for part in expected or []):
                return False
            continue
        value = doc.get(key)
        if isinstance(expected, dict):
            if "$in" in expected and value not in expected["$in"]:
                return False
            if "$exists" in expected and (key in doc) != bool(expected["$exists"]):
                return False
            if "$lt" in expected and not (value is not None and value < expected["$lt"]):
                return False
        elif value != expected:
            return False
    return True


class FakeCursor:
    def __init__(self, rows: list[dict]) -> None:
        self._rows = rows

    def sort(self, spec):
        for key, direction in reversed(list(spec)):
            self._rows.sort(key=lambda row: row.get(key) or "", reverse=int(direction) < 0)
        return self

    def limit(self, count: int):
        self._rows = self._rows[:count]
        return self

    def __aiter__(self):
        async def gen():
            for row in self._rows:
                yield copy.deepcopy(row)
        return gen()


class FakeCollection:
    def __init__(self, *, unique_pairs=None, unique_fields=None) -> None:
        self.docs: list[dict] = []
        self.unique_pairs = unique_pairs or []
        self.unique_fields = unique_fields or []

    async def create_index(self, *args, **kwargs):
        return kwargs.get("name") or "index"

    def _check_unique(self, doc: dict, *, ignore_id=None) -> None:
        for row in self.docs:
            if row.get("_id") == ignore_id:
                continue
            if row.get("_id") == doc.get("_id"):
                raise DuplicateKeyError("_id duplicate")
        for fields in self.unique_pairs:
            if any(doc.get(field) is None for field in fields):
                continue
            for row in self.docs:
                if row.get("_id") == ignore_id:
                    continue
                if all(row.get(field) == doc.get(field) for field in fields):
                    raise DuplicateKeyError(f"unique {fields}")
        for field in self.unique_fields:
            if doc.get(field) is None:
                continue
            for row in self.docs:
                if row.get("_id") == ignore_id:
                    continue
                if row.get(field) == doc.get(field):
                    raise DuplicateKeyError(f"unique {field}")

    async def insert_one(self, doc: dict):
        self._check_unique(doc)
        self.docs.append(copy.deepcopy(doc))
        return type("Result", (), {"inserted_id": doc.get("_id")})()

    async def find_one(self, query: dict, *args, **kwargs):
        for row in self.docs:
            if _matches(row, query):
                return copy.deepcopy(row)
        return None

    async def delete_one(self, query: dict):
        for index, row in enumerate(self.docs):
            if _matches(row, query):
                self.docs.pop(index)
                return type("Result", (), {"deleted_count": 1})()
        return type("Result", (), {"deleted_count": 0})()

    async def delete_many(self, query: dict):
        before = len(self.docs)
        self.docs = [row for row in self.docs if not _matches(row, query)]
        return type("Result", (), {"deleted_count": before - len(self.docs)})()

    async def find_one_and_update(self, query: dict, update: dict, return_document=None):
        for index, row in enumerate(self.docs):
            if not _matches(row, query):
                continue
            self._check_unique({**row, **update.get("$set", {})}, ignore_id=row.get("_id"))
            row.update(copy.deepcopy(update.get("$set", {})))
            return copy.deepcopy(row)
        return None

    async def update_one(self, query: dict, update: dict, upsert: bool = False):
        for row in self.docs:
            if _matches(row, query):
                row.update(copy.deepcopy(update.get("$set", {})))
                for key in (update.get("$unset") or {}):
                    row.pop(key, None)
                return type("Result", (), {"matched_count": 1, "modified_count": 1})()
        if upsert:
            new_doc = {**copy.deepcopy(query), **copy.deepcopy(update.get("$set", {}))}
            self.docs.append(new_doc)
            return type("Result", (), {"matched_count": 0, "modified_count": 1, "upserted_id": new_doc.get("_id")})()
        return type("Result", (), {"matched_count": 0, "modified_count": 0})()

    def find(self, query: dict):
        return FakeCursor([copy.deepcopy(row) for row in self.docs if _matches(row, query)])


class FakeDB:
    def __init__(self) -> None:
        self.collections = {
            asset_hub.ASSETS: FakeCollection(unique_fields=["export_key"]),
            asset_hub.VERSIONS: FakeCollection(unique_pairs=[("asset_id", "version")]),
            asset_hub.LINKS: FakeCollection(),
            artifact_docs.ARTIFACTS: FakeCollection(),
            artifact_docs.VERSIONS: FakeCollection(unique_pairs=[("artifact_id", "version")]),
            artifact_docs.COMMENTS: FakeCollection(),
            "chat_uploads": FakeCollection(),
        }

    def __getitem__(self, name: str):
        return self.collections[name]


class FakeStorage:
    def __init__(self, backend: str = "local") -> None:
        self.storage_backend = backend
        self.objects: dict[str, bytes] = {}
        self.sign_calls = 0

    def write_bytes(self, object_key: str, content: bytes, *, content_type=None) -> None:
        self.objects[object_key] = bytes(content)

    def read_bytes(self, object_key: str) -> bytes:
        return self.objects[object_key]

    def delete_bytes(self, object_key: str) -> None:
        self.objects.pop(object_key, None)

    def sign_url(self, object_key: str, expires=None) -> str:
        self.sign_calls += 1
        return f"https://signed.invalid/{object_key}?call={self.sign_calls}&ttl={expires or 'default'}"


class AssetHubTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.db = FakeDB()
        self.storage = FakeStorage()
        self.hub = asset_hub.AssetHub(db=self.db, storage=self.storage)

    async def test_create_writes_bytes_to_storage_and_never_persists_signed_urls(self):
        html = "<h1>路书</h1>"
        asset, version = await self.hub.create_asset(
            main_id="t1", user_id="u1", session_id="s1", role="deliverable",
            kind="html", title="云南路书", content=html, filename="云南路书.html",
            producer={"type": "tool", "name": "roadbook_generate", "version": "v1"},
        )
        key = version["object_key"]
        self.assertEqual(self.storage.objects[key], html.encode("utf-8"))
        self.assertEqual(version["sha256"], hashlib.sha256(html.encode("utf-8")).hexdigest())
        self.assertEqual(version["size"], len(html.encode("utf-8")))
        self.assertTrue(asset["role"] == "deliverable" and asset["current_version"] == 1)
        self.assertNotIn("url", asset)
        self.assertNotIn("signed", str(asset).lower())
        self.assertNotIn("signed", str(version).lower())
        self.assertEqual(self.storage.sign_calls, 0)

        resolved = await self.hub.resolve_content(asset["_id"], main_id="t1", user_id="u1")
        resolved_again = await self.hub.resolve_content(asset["_id"], main_id="t1", user_id="u1")
        self.assertIn(key, resolved["url"])
        self.assertNotEqual(resolved["url"], resolved_again["url"])
        self.assertEqual(self.storage.sign_calls, 2)
        # Fresh URLs are minted on read, never copied into the ledger.
        self.assertNotIn(resolved["url"], str(self.db[asset_hub.ASSETS].docs))
        self.assertNotIn(resolved["url"], str(self.db[asset_hub.VERSIONS].docs))

    async def test_add_version_is_immutable_and_rejects_stale_expected_version(self):
        asset, first = await self.hub.create_asset(
            main_id="t1", role="deliverable", kind="html", title="路书", content="v1",
            filename="roadbook.html", session_id="s1", user_id="u1",
        )
        updated, second = await self.hub.add_version(
            asset["_id"], main_id="t1", user_id="u1", content="v2", expected_version=1,
            author="user", summary="编辑标题",
        )
        self.assertEqual(updated["current_version"], 2)
        self.assertEqual(second["version"], 2)
        self.assertEqual(self.storage.read_bytes(first["object_key"]), b"v1")
        self.assertEqual(self.storage.read_bytes(second["object_key"]), b"v2")
        self.assertNotEqual(first["object_key"], second["object_key"])
        old_asset, old_version = await self.hub.get_version(asset["_id"], 1, main_id="t1", user_id="u1")
        self.assertEqual(old_version["version"], 1)
        self.assertEqual(await self.hub.read_content(asset["_id"], 1, main_id="t1", user_id="u1"), b"v1")
        self.assertEqual(await self.hub.read_content(asset["_id"], main_id="t1", user_id="u1"), b"v2")
        with self.assertRaises(asset_hub.AssetError) as raised:
            await self.hub.add_version(
                asset["_id"], main_id="t1", user_id="u1", content="stale", expected_version=1,
            )
        self.assertEqual(raised.exception.code, "version_conflict")
        self.assertEqual(raised.exception.status_code, 409)
        self.assertEqual(len(self.db[asset_hub.VERSIONS].docs), 2)

    async def test_scope_and_role_are_isolated_and_links_select_visible_outputs(self):
        source, _ = await self.hub.create_asset(
            main_id="t1", user_id="u1", session_id="s1", role="source", kind="docx",
            title="行程单.docx", content=b"docx", filename="行程单.docx",
        )
        derived, _ = await self.hub.create_asset(
            main_id="t1", user_id="u1", session_id="s1", role="derived", kind="markdown",
            title="行程单解析", content="# 解析", filename="行程单.md",
            source_asset_id=source["_id"], source_version=1, relation="parsed_from",
        )
        deliverable, _ = await self.hub.create_asset(
            main_id="t1", user_id="u1", session_id="s1", role="deliverable", kind="html",
            title="路书", content="<h1>路书</h1>", filename="路书.html",
        )
        with self.assertRaises(asset_hub.AssetError) as missing:
            await self.hub.get_asset(source["_id"], main_id="t2", user_id="u1")
        self.assertEqual(missing.exception.status_code, 404)
        with self.assertRaises(asset_hub.AssetError):
            await self.hub.get_asset(source["_id"], main_id="t1", user_id="u2")

        all_session = await self.hub.list_assets(main_id="t1", user_id="u1", session_id="s1")
        self.assertEqual({row["_id"] for row in all_session}, {source["_id"], derived["_id"], deliverable["_id"]})
        outputs = await self.hub.list_assets(
            main_id="t1", user_id="u1", session_id="s1", role="deliverable",
        )
        self.assertEqual([row["_id"] for row in outputs], [deliverable["_id"]])
        self.assertEqual(derived["relation"], "parsed_from")
        self.assertEqual(derived["source_asset_id"], source["_id"])

        await self.hub.link_to_conversation(deliverable["_id"], main_id="t1", session_id="s2", user_id="u1")
        second_session = await self.hub.list_assets(main_id="t1", user_id="u1", session_id="s2")
        self.assertEqual([row["_id"] for row in second_session], [deliverable["_id"]])

    async def test_exports_are_cached_per_source_version_without_changing_source(self):
        asset, _ = await self.hub.create_asset(
            main_id="t1", user_id="u1", session_id="s1", role="deliverable", kind="html",
            title="路书", content="<h1>v1</h1>", filename="路书.html",
        )
        renders = {"count": 0}

        async def render() -> bytes:
            renders["count"] += 1
            return f"%PDF-v{renders['count']}".encode()

        export1, export_version1, cached = await self.hub.get_or_create_export(
            main_id="t1", user_id="u1", session_id="s1", source_asset_id=asset["_id"],
            source_version=1, fmt="pdf", renderer_version="html-export-v1", render=render,
            title="路书.pdf", filename="路书.pdf", mime="application/pdf",
        )
        self.assertFalse(cached)
        self.assertEqual(renders["count"], 1)
        self.assertEqual(export1["role"], "export")
        self.assertEqual(export1["source_asset_id"], asset["_id"])
        self.assertEqual(export1["source_version"], 1)
        self.assertEqual(export1["relation"], "rendered_from")
        self.assertEqual(await self.hub.read_content(export1["_id"], main_id="t1", user_id="u1"), b"%PDF-v1")

        export_again, version_again, cached_again = await self.hub.get_or_create_export(
            main_id="t1", user_id="u1", session_id="s1", source_asset_id=asset["_id"],
            source_version=1, fmt="pdf", renderer_version="html-export-v1", render=render,
            title="路书.pdf", filename="路书.pdf", mime="application/pdf",
        )
        self.assertTrue(cached_again)
        self.assertEqual(renders["count"], 1)
        self.assertEqual(export_again["_id"], export1["_id"])
        self.assertEqual(version_again["_id"], export_version1["_id"])

        # The source stays at v1 when exporting; a new source version gets its own export.
        source_after, _ = await self.hub.add_version(asset["_id"], main_id="t1", user_id="u1", content="<h1>v2</h1>")
        self.assertEqual(source_after["current_version"], 2)
        export2, _, cached2 = await self.hub.get_or_create_export(
            main_id="t1", user_id="u1", session_id="s1", source_asset_id=asset["_id"],
            source_version=2, fmt="pdf", renderer_version="html-export-v1", render=render,
            title="路书.pdf", filename="路书.pdf", mime="application/pdf",
        )
        self.assertFalse(cached2)
        self.assertEqual(renders["count"], 2)
        self.assertNotEqual(export2["_id"], export1["_id"])
        self.assertEqual(export2["source_version"], 2)

        deliverables = await self.hub.list_assets(main_id="t1", user_id="u1", session_id="s1", role="deliverable")
        self.assertEqual([row["_id"] for row in deliverables], [asset["_id"]])


class HtmlArtifactAssetIntegrationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.db = FakeDB()
        self.storage = FakeStorage()
        self.hub = asset_hub.AssetHub(db=self.db, storage=self.storage)

    async def test_new_html_artifact_stores_body_in_object_storage_and_reads_it_back(self):
        ctx = SimpleNamespace(
            main_id="t1", user_id="u1", session_id="s1", message_id="m1",
            tool_call_id="tc1", agent_key="travel-roadbook", agent_version="v11",
            tool_name="roadbook_generate",
        )
        html_v1 = "<html><body><h1>云南路书 v1</h1></body></html>"
        with patch.object(artifact_docs, "get_db", lambda: self.db), \
                patch.object(asset_hub, "get_hub", lambda: self.hub):
            artifact, projection = await artifact_docs.create_or_update_artifact(
                ctx, title="云南路书", html=html_v1, summary="首版",
            )
            asset_id = artifact["_id"]
            self.assertEqual(asset_id, artifact["asset_id"])
            self.assertNotIn("html", projection)
            self.assertEqual(projection["asset_id"], asset_id)
            asset_doc, asset_version = await self.hub.get_version(
                asset_id, 1, main_id="t1", user_id="u1",
            )
            self.assertEqual(asset_doc["role"], "deliverable")
            self.assertEqual(asset_doc["kind"], "html")
            self.assertEqual(asset_doc["session_id"], "s1")
            self.assertEqual(self.storage.read_bytes(asset_version["object_key"]), html_v1.encode("utf-8"))
            # AssetHub metadata has no inline copy of the HTML.
            self.assertNotIn("html", asset_doc)

            _artifact, read_v1 = await artifact_docs.get_version(asset_id, 1, main_id="t1", user_id="u1")
            self.assertEqual(read_v1["html"], html_v1)
            links = self.db[asset_hub.LINKS].docs
            self.assertEqual(len(links), 1)
            self.assertEqual(links[0]["session_id"], "s1")
            self.assertEqual(links[0]["visible"], True)

            html_v2 = "<html><body><h1>云南路书 v2</h1></body></html>"
            artifact2, version2 = await artifact_docs.save_user_version(
                asset_id, main_id="t1", user_id="u1", base_version=1,
                html=html_v2, summary="手动编辑",
            )
            self.assertEqual(artifact2["current_version"], 2)
            self.assertEqual(version2["version"], 2)
            self.assertNotIn("html", version2)
            _a, read_v1_again = await artifact_docs.get_version(asset_id, 1, main_id="t1", user_id="u1")
            _a, read_v2 = await artifact_docs.get_version(asset_id, 2, main_id="t1", user_id="u1")
            self.assertEqual(read_v1_again["html"], html_v1)
            self.assertEqual(read_v2["html"], html_v2)
            asset_after, _ = await self.hub.get_version(asset_id, 2, main_id="t1", user_id="u1")
            self.assertEqual(asset_after["current_version"], 2)
            self.assertEqual(len(self.storage.objects), 2)

            with self.assertRaises(artifact_docs.ArtifactError) as conflict:
                await artifact_docs.save_user_version(
                    asset_id, main_id="t1", user_id="u1", base_version=1,
                    html="<p>stale</p>",
                )
            self.assertEqual(conflict.exception.code, "version_conflict")

    async def test_legacy_artifact_with_inline_html_still_reads_and_writes_without_asset(self):
        legacy_id = "art_1234567890abcdef"
        await self.db[artifact_docs.ARTIFACTS].insert_one({
            "_id": legacy_id, "main_id": "t1", "user_id": "u1", "session_id": "s1",
            "title": "旧路书", "kind": "html", "current_version": 1,
            "last_author": "agent", "latest_summary": "旧版",
            "created_at": asset_hub._now(), "updated_at": asset_hub._now(),
        })
        await self.db[artifact_docs.VERSIONS].insert_one({
            "_id": "artv_legacy1", "artifact_id": legacy_id, "version": 1,
            "html": "<p>legacy html</p>", "author": "agent", "summary": "旧版",
            "created_at": asset_hub._now(), "base_version": None,
        })
        with patch.object(artifact_docs, "get_db", lambda: self.db), \
                patch.object(asset_hub, "get_hub", lambda: self.hub):
            _artifact, version = await artifact_docs.get_version(legacy_id, 1, main_id="t1", user_id="u1")
            self.assertEqual(version["html"], "<p>legacy html</p>")
            artifact2, version2 = await artifact_docs.save_user_version(
                legacy_id, main_id="t1", user_id="u1", base_version=1, html="<p>legacy v2</p>",
            )
            self.assertEqual(artifact2["current_version"], 2)
            self.assertEqual(version2["html"], "<p>legacy v2</p>")
            self.assertEqual(self.db[asset_hub.ASSETS].docs, [])

    async def test_export_endpoint_persists_export_asset_and_reuses_cache(self):
        ctx = SimpleNamespace(
            main_id="t1", user_id="u1", session_id="s1", message_id="m1",
            tool_call_id="tc1", agent_key="travel-roadbook", agent_version="v11",
            tool_name="roadbook_generate",
        )
        principal = SimpleNamespace(main_id="t1", user_id="u1", kind="end_user")
        with patch.object(artifact_docs, "get_db", lambda: self.db), \
                patch.object(asset_hub, "get_hub", lambda: self.hub):
            artifact, _ = await artifact_docs.create_or_update_artifact(
                ctx, title="云南路书", html="<html><body><h1>云南</h1><p>v1</p></body></html>",
            )
            artifact_id = artifact["_id"]

            first = await artifact_exports.export_artifact(
                artifact_id, fmt="md", version=None, principal=principal,
            )
            self.assertEqual(first.status_code, 200)
            export_id = first.headers["X-Movo-Asset-Id"]
            self.assertTrue(export_id.startswith("ast_"))
            self.assertEqual(first.headers["X-Movo-Export-Cached"], "0")
            export_asset, export_version = await self.hub.get_version(export_id, 1, main_id="t1", user_id="u1")
            self.assertEqual(export_asset["role"], "export")
            self.assertEqual(export_asset["source_asset_id"], artifact_id)
            self.assertEqual(export_asset["source_version"], 1)
            self.assertEqual(export_asset["relation"], "rendered_from")
            stored = self.storage.read_bytes(export_version["object_key"])
            self.assertEqual(stored, bytes(first.body))
            self.assertIn(b"\xe4\xba\x91\xe5\x8d\x97", stored)
            self.assertIn(b"v1", stored)

            second = await artifact_exports.export_artifact(
                artifact_id, fmt="md", version=None, principal=principal,
            )
            self.assertEqual(second.headers["X-Movo-Export-Cached"], "1")
            self.assertEqual(second.headers["X-Movo-Asset-Id"], export_id)
            self.assertEqual(bytes(second.body), stored)
            exports = [row for row in self.db[asset_hub.ASSETS].docs if row["role"] == "export"]
            self.assertEqual(len(exports), 1)

            # Exporting never mutates the source artifact version.
            source, _ = await self.hub.get_version(artifact_id, None, main_id="t1", user_id="u1")
            self.assertEqual(source["current_version"], 1)
            third = await artifact_exports.export_artifact(
                artifact_id, fmt="md", version="1", principal=principal,
            )
            self.assertEqual(third.headers["X-Movo-Export-Cached"], "1")

            # A new source version is a distinct cache key.
            await artifact_docs.save_user_version(
                artifact_id, main_id="t1", user_id="u1", base_version=1,
                html="<html><body><h1>云南</h1><p>v2</p></body></html>",
            )
            fourth = await artifact_exports.export_artifact(
                artifact_id, fmt="md", version=None, principal=principal,
            )
            self.assertEqual(fourth.headers["X-Movo-Export-Cached"], "0")
            self.assertNotEqual(fourth.headers["X-Movo-Asset-Id"], export_id)
            exports = [row for row in self.db[asset_hub.ASSETS].docs if row["role"] == "export"]
            self.assertEqual(len(exports), 2)
            new_export = next(row for row in exports if row["_id"] == fourth.headers["X-Movo-Asset-Id"])
            self.assertEqual(new_export["source_version"], 2)


class AttachmentParseAssetIntegrationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.db = FakeDB()
        self.storage = FakeStorage()
        self.hub = asset_hub.AssetHub(db=self.db, storage=self.storage)

    async def _seed_upload(self, object_key: str, *, content: bytes = b"docx bytes", filename: str = "行程.docx") -> dict:
        self.storage.write_bytes(object_key, content)
        source, _ = await self.hub.create_asset(
            main_id="t1", user_id="u1", role="source", kind="docx", title=filename,
            content=content, object_key=object_key, filename=filename,
            mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        row = {
            "_id": object_key, "main_id": "t1", "user_id": "u1", "filename": filename,
            "content_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "size": len(content), "source_asset_id": source["_id"], "source_asset_version": 1,
            **attachment_parse.pending_fields(),
        }
        await self.db["chat_uploads"].insert_one(row)
        return source

    async def test_parse_upload_uses_parse_only_document_parser_and_creates_derived_asset(self):
        object_key = "uploads/source.docx"
        source = await self._seed_upload(object_key)
        calls: list[dict] = []
        markdown = "# 行程总览\n\n## 第 1 天 昆明\n\n抵达长水机场。\n\n## 第 2 天 大理\n\n洱海骑行。"

        async def fake_parse(document, *, timeout_seconds=None):
            calls.append({**document, "timeout_seconds": timeout_seconds})
            return {
                "ok": True, "markdown": markdown, "parser": "docling",
                "raw_chunks": [{"pageNo": 1}, {"pageNo": 2}],
                "parse_quality": {"source": "document_processing"},
            }

        with patch.object(asset_hub, "get_hub", lambda: self.hub), \
                patch.object(attachment_parse, "get_db", lambda: self.db), \
                patch.object(attachment_parse.document_processing_parse_client, "parse_markdown", fake_parse):
            await attachment_parse.parse_upload(object_key, main_id="t1", user_id="u1")

        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["object_path"], object_key)
        self.assertEqual(calls[0]["storage_type"], "")
        self.assertEqual(calls[0]["timeout_seconds"], attachment_parse.PARSE_TIMEOUT_SECONDS)
        row = await self.db["chat_uploads"].find_one({"_id": object_key})
        self.assertEqual(row["parse_status"], attachment_parse.STATUS_DONE)
        self.assertEqual(row["parse_engine"], "docling")
        self.assertEqual(row["parse_pages"], 2)
        self.assertEqual(row["parse_markdown"], markdown)
        self.assertEqual(row["source_asset_id"], source["_id"])
        parse_asset_id = row["parse_asset_id"]
        self.assertTrue(parse_asset_id.startswith("ast_"))
        self.assertEqual(row["parse_asset_version"], 1)

        derived = await self.hub.get_asset(parse_asset_id, main_id="t1", user_id="u1")
        self.assertEqual(derived["role"], "derived")
        self.assertEqual(derived["kind"], "markdown")
        self.assertEqual(derived["relation"], "parsed_from")
        self.assertEqual(derived["source_asset_id"], source["_id"])
        self.assertEqual(derived["source_version"], 1)
        self.assertEqual(derived["producer"]["type"], "parser")
        self.assertEqual(derived["producer"]["name"], "docling")
        self.assertEqual(await self.hub.read_content(parse_asset_id, main_id="t1", user_id="u1"), markdown.encode("utf-8"))
        # Only source + derived exist: no knowledge document or index collections were touched.
        roles = sorted(doc["role"] for doc in self.db[asset_hub.ASSETS].docs)
        self.assertEqual(roles, ["derived", "source"])
        self.assertNotIn("knowledge_documents", self.db.collections)
        self.assertNotIn("knowledge_document_chunks", self.db.collections)

        view = attachment_parse.parse_public_view(row, object_key)
        self.assertEqual(view["status"], "done")
        self.assertEqual(view["assetId"], parse_asset_id)
        self.assertEqual(view["assetVersion"], 1)
        deliverables = await self.hub.list_assets(main_id="t1", role="deliverable")
        self.assertEqual(deliverables, [])

    async def test_parse_failure_does_not_create_derived_asset(self):
        object_key = "uploads/broken.pdf"
        await self._seed_upload(object_key, content=b"not a pdf", filename="broken.pdf")

        async def failing_parse(document, *, timeout_seconds=None):
            return {"ok": False, "error": "document_processing_unavailable: connection refused", "parser": "document_processing"}

        with patch.object(asset_hub, "get_hub", lambda: self.hub), \
                patch.object(attachment_parse, "get_db", lambda: self.db), \
                patch.object(attachment_parse.document_processing_parse_client, "parse_markdown", failing_parse):
            await attachment_parse.parse_upload(object_key, main_id="t1", user_id="u1")

        row = await self.db["chat_uploads"].find_one({"_id": object_key})
        self.assertEqual(row["parse_status"], attachment_parse.STATUS_FAILED)
        self.assertIn("document_processing_unavailable", row["parse_error"])
        self.assertEqual(row.get("parse_asset_id") or "", "")
        derived = [doc for doc in self.db[asset_hub.ASSETS].docs if doc["role"] == "derived"]
        self.assertEqual(derived, [])

    async def test_image_upload_uses_multimodal_vision_model_before_document_parser(self):
        object_key = "uploads/invoice.png"
        source = await self._seed_upload(object_key, content=b"\x89PNG fake invoice", filename="发票.png")
        await self.db["chat_uploads"].update_one({"_id": object_key}, {"$set": {"content_type": "image/png"}})
        markdown = "# 发票\n\n发票号码：12345"
        seen: dict = {}

        async def fake_transcribe(*, image, output_spec=None):
            seen["image"] = image
            seen["output_spec"] = output_spec
            return markdown

        async def parser_must_not_run(document, *, timeout_seconds=None):
            raise AssertionError("document-parser should not run when vision OCR succeeds")

        with patch.object(asset_hub, "get_hub", lambda: self.hub), \
                patch.object(attachment_parse, "get_db", lambda: self.db), \
                patch.object(document_parse_pipeline, "resolve_vision_model", AsyncMock(
                    return_value={"id": "vm1", "model_name": "qwen3-vl-plus"})), \
                patch("app.services.vision.vision_service.transcribe_image", fake_transcribe), \
                patch.object(attachment_parse.document_processing_parse_client, "parse_markdown", parser_must_not_run):
            await attachment_parse.parse_upload(object_key, main_id="t1", user_id="u1")

        row = await self.db["chat_uploads"].find_one({"_id": object_key})
        self.assertEqual(row["parse_status"], attachment_parse.STATUS_DONE)
        self.assertEqual(row["parse_engine"], "vision_ocr")
        self.assertFalse(row["parse_fallback"])
        self.assertEqual(row["parse_markdown"], markdown)
        self.assertEqual(row["parse_asset_version"], 1)
        self.assertEqual(seen["image"]["object_path"], object_key)
        self.assertEqual(seen["image"]["content_type"], "image/png")
        self.assertEqual(seen["output_spec"]["main_id"], "t1")
        derived = await self.hub.get_asset(row["parse_asset_id"], main_id="t1", user_id="u1")
        self.assertEqual(derived["role"], "derived")
        self.assertEqual(derived["relation"], "parsed_from")
        self.assertEqual(derived["source_asset_id"], source["_id"])
        self.assertEqual(derived["producer"]["name"], "vision_ocr")
        self.assertEqual(derived["producer"]["version"], "qwen3-vl-plus")
        self.assertEqual(await self.hub.read_content(derived["_id"], main_id="t1", user_id="u1"), markdown.encode())
        view = attachment_parse.parse_public_view(row, object_key)
        self.assertEqual(view["status"], "done")
        self.assertEqual(view["assetId"], derived["_id"])

    async def test_primary_failure_falls_back_to_local_parser_and_creates_derived_asset(self):
        object_key = "uploads/fallback.docx"
        source = await self._seed_upload(object_key, filename="行程.docx")
        markdown = "# 备用解析\n\n本地解析正文。"

        async def failing_parse(document, *, timeout_seconds=None):
            return {"ok": False, "error": "document_processing_unavailable: connection refused"}

        async def local_fallback(document, *, timeout_seconds=None):
            self.assertEqual(document["_id"], object_key)
            return {"ok": True, "markdown": markdown, "parser": "docling_local", "pages": 3,
                    "parser_version": "local-1"}

        with patch.object(asset_hub, "get_hub", lambda: self.hub), \
                patch.object(attachment_parse, "get_db", lambda: self.db), \
                patch.object(attachment_parse.document_processing_parse_client, "parse_markdown", failing_parse), \
                patch.object(document_parse_pipeline, "parse_locally", local_fallback):
            await attachment_parse.parse_upload(object_key, main_id="t1", user_id="u1")

        row = await self.db["chat_uploads"].find_one({"_id": object_key})
        self.assertEqual(row["parse_status"], attachment_parse.STATUS_DONE)
        self.assertTrue(row["parse_fallback"])
        self.assertIn("document_processing_unavailable", row["parse_fallback_reason"])
        self.assertEqual(row["parse_engine"], "docling_local")
        self.assertEqual(row["parse_pages"], 3)
        derived = await self.hub.get_asset(row["parse_asset_id"], main_id="t1", user_id="u1")
        self.assertEqual(derived["role"], "derived")
        self.assertEqual(derived["source_asset_id"], source["_id"])
        self.assertTrue(derived["producer"]["fallback"])
        self.assertIn("connection refused", derived["producer"]["primary_error"])
        self.assertEqual(await self.hub.read_content(derived["_id"], main_id="t1", user_id="u1"), markdown.encode())
        view = attachment_parse.parse_public_view(row, object_key)
        self.assertTrue(view["fallback"])
        self.assertIn("document_processing_unavailable", view["fallbackReason"])

    async def test_primary_and_fallback_failures_are_combined_without_derived_asset(self):
        object_key = "uploads/double-failure.docx"
        await self._seed_upload(object_key, filename="damaged.docx")

        async def failing_parse(document, *, timeout_seconds=None):
            return {"ok": False, "error": "primary unavailable"}

        async def failing_local(document, *, timeout_seconds=None):
            return {"ok": False, "error": "local parser unavailable"}

        with patch.object(asset_hub, "get_hub", lambda: self.hub), \
                patch.object(attachment_parse, "get_db", lambda: self.db), \
                patch.object(attachment_parse.document_processing_parse_client, "parse_markdown", failing_parse), \
                patch.object(document_parse_pipeline, "parse_locally", failing_local):
            await attachment_parse.parse_upload(object_key, main_id="t1", user_id="u1")

        row = await self.db["chat_uploads"].find_one({"_id": object_key})
        self.assertEqual(row["parse_status"], attachment_parse.STATUS_FAILED)
        self.assertIn("primary: primary unavailable", row["parse_error"])
        self.assertIn("fallback: local parser unavailable", row["parse_error"])
        self.assertEqual(row.get("parse_asset_id") or "", "")
        derived = [doc for doc in self.db[asset_hub.ASSETS].docs if doc["role"] == "derived"]
        self.assertEqual(derived, [])


class PosterAssetIntegrationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.db = FakeDB()
        self.storage = FakeStorage()
        self.hub = asset_hub.AssetHub(db=self.db, storage=self.storage)

    async def test_poster_generate_registers_deliverable_image_and_links_session(self):
        image_bytes = b"\x89PNG fake poster"
        object_key = "uploads/poster-1.png"
        self.storage.write_bytes(object_key, image_bytes)
        context = SimpleNamespace(
            tenant_id="t1", user_id="u1", conversation_id="s1", message_id="m1",
            action_id="a1", profile_version="pv1", tool_name="poster_generate",
        )
        drawer = {
            "response": {
                "values": {
                    "templateId": "tpl-aurora",
                    "options": {"ratio": "3:4", "resolution": "1k", "count": "1"},
                    "fields": {
                        "title": "云南慢游", "destination": "云南", "date": "2026-01-01",
                        "days": 5, "highlights": "苍山\n洱海", "audience": "亲子",
                    },
                }
            }
        }

        async def fake_read(block_id, ctx):
            return drawer if block_id == "poster_config_drawer_ab12" else None

        async def fake_generate(*, prompt, context, size=None):
            return {
                "ok": True, "image_url": "https://signed.invalid/old", "object_path": object_key,
                "bytes": image_bytes, "model_name": "fake-image-model",
            }

        written_blocks: list[dict] = []

        async def fake_write(block, ctx):
            written_blocks.append(copy.deepcopy(block))
            return True, ""

        with patch.object(asset_hub, "get_hub", lambda: self.hub), \
                patch.object(poster_service, "_read_owned_block", fake_read), \
                patch.object(poster_service, "_latest_block_of_type", lambda *a, **k: None), \
                patch.object(poster_service, "generate_poster_image", fake_generate), \
                patch.object(poster_service, "_write_block", fake_write):
            result = await poster_service.poster_generate(
                {"drawerBlockId": "poster_config_drawer_ab12", "imageBlockId": "poster_image_card_ab12"},
                context,
            )

        self.assertTrue(result["success"], result)
        self.assertEqual(result["assetRegistrationFailures"], [])
        self.assertEqual(len(result["assets"]), 1)
        ref = result["assets"][0]
        self.assertTrue(ref["assetId"].startswith("ast_"))
        self.assertEqual(ref["version"], 1)
        asset_doc, version_doc = await self.hub.get_version(ref["assetId"], 1, main_id="t1", user_id="u1")
        self.assertEqual(asset_doc["role"], "deliverable")
        self.assertEqual(asset_doc["kind"], "image")
        self.assertEqual(asset_doc["session_id"], "s1")
        self.assertEqual(asset_doc["producer"]["name"], "poster_generate")
        self.assertEqual(version_doc["object_key"], object_key)
        self.assertEqual(version_doc["sha256"], hashlib.sha256(image_bytes).hexdigest())
        self.assertEqual(version_doc["size"], len(image_bytes))
        self.assertNotIn("signed.invalid", str(asset_doc))
        self.assertNotIn("signed.invalid", str(version_doc))
        links = self.db[asset_hub.LINKS].docs
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]["session_id"], "s1")
        self.assertEqual(links[0]["block_id"], "poster_image_card_ab12")
        self.assertEqual(links[0]["message_id"], "m1")
        self.assertTrue(links[0]["visible"])

        final_block = written_blocks[-1]
        self.assertEqual(final_block["state"], "done")
        self.assertEqual(final_block["payload"]["images"][0]["assetId"], ref["assetId"])
        self.assertEqual(final_block["payload"]["assets"], result["assets"])
        deliverables = await self.hub.list_assets(main_id="t1", user_id="u1", session_id="s1", role="deliverable")
        self.assertEqual([row["_id"] for row in deliverables], [ref["assetId"]])


class AssetApiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.db = FakeDB()
        self.storage = FakeStorage("oss")
        self.hub = asset_hub.AssetHub(db=self.db, storage=self.storage)
        self.principal = SimpleNamespace(main_id="t1", user_id="u1", kind="end_user")

    async def test_asset_api_lists_resolves_fresh_urls_and_downloads(self):
        with patch.object(asset_hub, "get_hub", lambda: self.hub):
            asset, _ = await self.hub.create_asset(
                main_id="t1", user_id="u1", session_id="s1", role="deliverable", kind="image",
                title="海报", content=b"img-bytes", filename="海报.png", mime="image/png",
            )
            listed = await asset_endpoints.list_assets(
                sessionId="s1", role="deliverable", limit=100, principal=self.principal,
            )
            self.assertEqual([row["id"] for row in listed["assets"]], [asset["_id"]])
            detail = await asset_endpoints.get_asset(asset["_id"], version=None, principal=self.principal)
            self.assertEqual(detail["asset"]["id"], asset["_id"])
            self.assertEqual(len(detail["versions"]), 1)
            self.assertEqual(detail["contentUrl"], f"/api/assets/{asset['_id']}/versions/1/content")
            self.assertEqual(self.storage.sign_calls, 0)

            first = await asset_endpoints.get_asset_content(
                asset["_id"], "1", download=False, principal=self.principal,
            )
            second = await asset_endpoints.get_asset_content(
                asset["_id"], "1", download=False, principal=self.principal,
            )
            self.assertEqual(first.status_code, 302)
            self.assertIn("signed.invalid", first.headers["location"])
            self.assertNotEqual(first.headers["location"], second.headers["location"])
            self.assertEqual(self.storage.sign_calls, 2)
            for row in self.db[asset_hub.ASSETS].docs + self.db[asset_hub.VERSIONS].docs:
                self.assertNotIn("signed.invalid", str(row))

            download = await asset_endpoints.get_asset_content(
                asset["_id"], "1", download=True, principal=self.principal,
            )
            self.assertEqual(bytes(download.body), b"img-bytes")
            self.assertEqual(download.media_type, "image/png")
            self.assertIn("attachment; filename*=UTF-8''", download.headers["content-disposition"])
            self.assertEqual(download.headers["x-movo-asset-id"], asset["_id"])
            self.assertEqual(download.headers["x-movo-asset-version"], "1")

            with self.assertRaises(Exception):
                await asset_endpoints.get_asset_content(
                    asset["_id"], "9", download=True, principal=self.principal,
                )

    async def test_asset_api_rejects_wrong_tenant_and_lists_exports(self):
        with patch.object(asset_hub, "get_hub", lambda: self.hub):
            source, _ = await self.hub.create_asset(
                main_id="t1", user_id="u1", session_id="s1", role="deliverable", kind="html",
                title="路书", content="<h1>路书</h1>", filename="路书.html",
            )
            async def render() -> bytes:
                return b"export bytes"
            export_asset, _, _ = await self.hub.get_or_create_export(
                main_id="t1", user_id="u1", session_id="s1", source_asset_id=source["_id"],
                source_version=1, fmt="pdf", renderer_version="r1", render=render,
                title="路书.pdf", filename="路书.pdf", mime="application/pdf",
            )
            exports = await asset_endpoints.list_asset_exports(source["_id"], principal=self.principal)
            self.assertEqual([row["id"] for row in exports["exports"]], [export_asset["_id"]])
            self.assertTrue(exports["exports"][0]["contentUrl"].startswith(f"/api/assets/{export_asset['_id']}/versions/1/content"))

            other = SimpleNamespace(main_id="t2", user_id="u1", kind="end_user")
            with self.assertRaises(HTTPException) as denied:
                await asset_endpoints.get_asset(source["_id"], version=None, principal=other)
            self.assertEqual(denied.exception.status_code, 404)


class LegacyArtifactBackfillTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.db = FakeDB()
        self.storage = FakeStorage()
        self.hub = asset_hub.AssetHub(db=self.db, storage=self.storage)
        self.legacy_id = "art_1234567890abcdef"

    async def _seed(self):
        now = asset_hub._now()
        await self.db[artifact_docs.ARTIFACTS].insert_one({
            "_id": self.legacy_id, "main_id": "t1", "user_id": "u1", "session_id": "s1",
            "title": "旧版路书", "kind": "html", "current_version": 2,
            "last_author": "agent", "latest_summary": "v2", "created_at": now, "updated_at": now,
        })
        await self.db[artifact_docs.VERSIONS].insert_one({
            "_id": "artv_legacy1", "artifact_id": self.legacy_id, "version": 1,
            "html": "<p>one</p>", "author": "agent", "summary": "v1",
            "created_at": now, "base_version": None, "message_id": "m1", "tool_call_id": "tc1",
        })
        await self.db[artifact_docs.VERSIONS].insert_one({
            "_id": "artv_legacy2", "artifact_id": self.legacy_id, "version": 2,
            "html": "<p>two</p>", "author": "user", "summary": "manual edit",
            "created_at": now, "base_version": 1,
        })

    async def test_backfill_is_dry_run_safe_resumable_and_moves_all_versions(self):
        await self._seed()
        preview = await asset_backfill.backfill_html_artifacts(db=self.db, hub=self.hub, apply=False)
        self.assertEqual(preview["scanned"], 1)
        self.assertEqual(preview["migrated"], 1)
        self.assertEqual(preview["versions"], 2)
        self.assertEqual(self.db[asset_hub.ASSETS].docs, [])
        self.assertEqual(self.storage.objects, {})
        self.assertIn("html", self.db[artifact_docs.VERSIONS].docs[0])

        applied = await asset_backfill.backfill_html_artifacts(db=self.db, hub=self.hub, apply=True)
        self.assertEqual(applied, {"scanned": 1, "migrated": 1, "versions": 2, "skipped": 0, "failed": 0})
        assets = self.db[asset_hub.ASSETS].docs
        self.assertEqual([row["_id"] for row in assets], [self.legacy_id])
        self.assertEqual(assets[0]["role"], "deliverable")
        self.assertEqual(assets[0]["kind"], "html")
        self.assertEqual(assets[0]["current_version"], 2)
        self.assertEqual(assets[0]["producer"]["type"], "backfill")
        self.assertEqual(await self.hub.read_content(self.legacy_id, 1, main_id="t1", user_id="u1"), b"<p>one</p>")
        self.assertEqual(await self.hub.read_content(self.legacy_id, 2, main_id="t1", user_id="u1"), b"<p>two</p>")
        self.assertEqual(len(self.storage.objects), 2)
        artifact_doc = await self.db[artifact_docs.ARTIFACTS].find_one({"_id": self.legacy_id})
        self.assertEqual(artifact_doc["asset_id"], self.legacy_id)
        self.assertEqual(artifact_doc["storage_backend"], "local")
        for version in self.db[artifact_docs.VERSIONS].docs:
            self.assertNotIn("html", version)
            self.assertEqual(version["asset_id"], self.legacy_id)
            self.assertIn("object_key", version)
            self.assertIn("sha256", version)
        # Existing consumers still see the exact HTML after the backfill.
        with patch.object(artifact_docs, "get_db", lambda: self.db), \
                patch.object(asset_hub, "get_hub", lambda: self.hub):
            _a1, read1 = await artifact_docs.get_version(self.legacy_id, 1, main_id="t1", user_id="u1")
            _a2, read2 = await artifact_docs.get_version(self.legacy_id, 2, main_id="t1", user_id="u1")
        self.assertEqual(read1["html"], "<p>one</p>")
        self.assertEqual(read2["html"], "<p>two</p>")

        again = await asset_backfill.backfill_html_artifacts(db=self.db, hub=self.hub, apply=True)
        self.assertEqual(again["scanned"], 0)
        self.assertEqual(again["migrated"], 0)
        self.assertEqual(len(self.storage.objects), 2)


class AssetUrlRefreshTests(unittest.TestCase):
    class SignedStorage(FakeStorage):
        def object_path_from_url(self, url):
            marker = "https://old-oss.invalid/"
            if str(url).startswith(marker):
                return str(url)[len(marker):].split("?", 1)[0]
            return ""

    def test_refresh_html_urls_resigns_only_our_storage_links(self):
        storage = self.SignedStorage()
        html = (
            '<html><body><img src="https://old-oss.invalid/assets/t1/ast_1/v1-img.png?Expires=1&Signature=old">'
            '<a href="https://example.com/page">x</a>'
            '<img src="data:image/png;base64,AAAA">'
            '<img src="/static/own.svg"></body></html>'
        )
        fresh = asset_urls.refresh_html_urls(html, storage=storage)
        self.assertIn("https://signed.invalid/assets/t1/ast_1/v1-img.png?call=1", fresh)
        self.assertNotIn("Signature=old", fresh)
        self.assertIn('href="https://example.com/page"', fresh)
        self.assertIn('src="data:image/png;base64,AAAA"', fresh)
        self.assertIn('src="/static/own.svg"', fresh)
        self.assertEqual(storage.sign_calls, 1)
        again = asset_urls.refresh_html_urls(html, storage=storage)
        self.assertIn("call=2", again)
        self.assertNotEqual(fresh, again)
        self.assertEqual(html.count("Signature=old"), 1)

    def test_refresh_html_urls_leaves_html_unchanged_when_storage_has_no_resolver(self):
        html = '<img src="https://old-oss.invalid/a.png">'
        self.assertEqual(asset_urls.refresh_html_urls(html, storage=FakeStorage()), html)

    def test_refresh_media_urls_resigns_image_block_sources_only(self):
        storage = self.SignedStorage()
        payload = {
            "src": "https://old-oss.invalid/assets/t1/ast_1/v1-poster.png?Signature=old",
            "alt": "https://old-oss.invalid/should-not-be-touched.png",
            "images": [
                {"src": "https://old-oss.invalid/assets/t1/ast_2/v1-x.png?Signature=old", "alt": "x"},
                "https://old-oss.invalid/assets/t1/ast_3/v1-y.png?Signature=old",
            ],
            "external": "https://example.com/image.png",
        }
        refreshed = asset_urls.refresh_media_urls(payload, storage=storage)
        self.assertTrue(refreshed["src"].startswith("https://signed.invalid/"))
        self.assertNotIn("Signature=old", refreshed["src"])
        self.assertTrue(refreshed["images"][0]["src"].startswith("https://signed.invalid/"))
        self.assertTrue(refreshed["images"][1].startswith("https://signed.invalid/"))
        self.assertEqual(refreshed["alt"], payload["alt"])
        self.assertEqual(refreshed["external"], payload["external"])
        self.assertEqual(storage.sign_calls, 3)
        self.assertNotEqual(refreshed["src"], payload["src"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
