"""Second-round AssetHub integration tests (capabilities, job artifacts, local fallback)."""
from __future__ import annotations

import base64
import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

_SERVICE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SERVICE_ROOT not in sys.path:
    sys.path.insert(0, _SERVICE_ROOT)
_TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
if _TESTS_DIR not in sys.path:
    sys.path.insert(0, _TESTS_DIR)

from test_asset_hub import FakeCollection, FakeDB, FakeStorage  # noqa: E402

# The runtime package imports the POSIX-only script executor eagerly; the
# capability-service test only needs the registry/contracts on this host.
if sys.platform == "win32":
    import types

    for _posix_only in ("resource", "fcntl"):
        sys.modules.setdefault(_posix_only, types.ModuleType(_posix_only))

from app.assets import hub as asset_hub  # noqa: E402
from app.assets import integrations as asset_integrations  # noqa: E402
from app.enterprise_capabilities.runtime.contracts import CapabilityExecutionContext  # noqa: E402
from app.enterprise_capabilities.runtime.registry import CapabilityHandlerRegistry  # noqa: E402
from app.enterprise_capabilities.runtime.service import InternalCapabilityService  # noqa: E402
from app.enterprise_capabilities.roadbook import media as roadbook_media  # noqa: E402
from app.llm.configured_models import get_configured_model_context  # noqa: E402
from app.movo_ui import artifacts as job_artifacts  # noqa: E402
from app.services import document_parse_pipeline as parse_pipeline  # noqa: E402
from app.services.vision import vision_service  # noqa: E402


def _context() -> SimpleNamespace:
    return SimpleNamespace(
        tenant_id="t1", user_id="u1", conversation_id="s1", message_id="m1",
        action_id="a1", profile_version="pv1", tool_name="",
    )


class CapabilityAssetAdoptionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.db = FakeDB()
        self.storage = FakeStorage()
        self.hub = asset_hub.AssetHub(db=self.db, storage=self.storage)
        self.context = _context()

    async def test_internal_capability_service_adopts_result_and_reuses_object(self):
        object_key = "outputs/report.docx"
        content = b"PK fake docx bytes"
        self.storage.write_bytes(object_key, content)
        artifact = {
            "object_path": object_key, "filename": "报告.docx", "title": "季度报告",
            "content_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "lifecycle": "final", "visibility": "user",
        }

        async def handler(arguments, context):
            return {"success": True, "artifact": dict(artifact)}

        registry = CapabilityHandlerRegistry()
        registry.register("artifact.export@v1", handler)
        execution_context = CapabilityExecutionContext(
            tenant_id="t1", user_id="u1", conversation_id="s1", kernel_session_id="ks1",
            profile_version="pv1", action_id="a1", message_id="m1",
        )
        with patch.object(asset_hub, "get_hub", lambda: self.hub):
            result = await InternalCapabilityService(registry).execute("artifact.export@v1", {}, execution_context)
        asset_id = result["artifact"]["assetId"]
        self.assertTrue(asset_id.startswith("ast_"))
        self.assertEqual(result["artifact"]["assetVersion"], 1)
        asset, version = await self.hub.get_version(asset_id, 1, main_id="t1", user_id="u1")
        self.assertEqual(asset["role"], "deliverable")
        self.assertEqual(asset["kind"], "docx")
        self.assertEqual(asset["session_id"], "s1")
        self.assertEqual(asset["agent_key"], "artifact.export")
        self.assertEqual(asset["producer"]["type"], "capability")
        self.assertEqual(asset["producer"]["name"], "artifact.export")
        self.assertEqual(asset["external_key"], f"object:{object_key}")
        self.assertEqual(version["object_key"], object_key)
        self.assertEqual(await self.hub.read_content(asset_id, main_id="t1", user_id="u1"), content)
        link = self.db[asset_hub.LINKS].docs[0]
        self.assertEqual((link["asset_id"], link["session_id"], link["message_id"], link["tool_call_id"]),
                         (asset_id, "s1", "m1", "a1"))
        self.assertTrue(link["visible"])

        # A retry registers the same bytes once and returns the original asset.
        again = await asset_integrations.adopt_capability_outputs(
            "artifact.export@v1", {"success": True, "artifact": dict(artifact)}, self.context, hub=self.hub,
        )
        self.assertEqual(again["artifact"]["assetId"], asset_id)
        self.assertEqual(len(self.db[asset_hub.ASSETS].docs), 1)
        self.assertEqual(len(self.db[asset_hub.VERSIONS].docs), 1)
        self.assertEqual(self.storage.read_bytes(object_key), content)

    async def test_presentation_children_and_internal_outputs_are_derived(self):
        self.storage.write_bytes("outputs/preview.html", b"<html>preview</html>")
        self.storage.write_bytes("outputs/deck.json", b'{"slides": []}')
        preview = {"object_path": "outputs/preview.html", "filename": "preview.html", "title": "预览"}
        deck = {"object_path": "outputs/deck.json", "filename": "deck.json"}
        preview["bundle"] = {"html_preview": dict(preview), "deck_ir_artifact": dict(deck)}
        result = {"success": True, "artifact": preview}
        await asset_integrations.adopt_capability_outputs(
            "presentation.create@v1", result, self.context, hub=self.hub,
        )
        main_asset = await self.hub.get_asset(result["artifact"]["assetId"], main_id="t1", user_id="u1")
        deck_ref = result["artifact"]["bundle"]["deck_ir_artifact"]
        deck_asset = await self.hub.get_asset(deck_ref["assetId"], main_id="t1", user_id="u1")
        self.assertEqual(main_asset["role"], "deliverable")
        self.assertEqual(main_asset["kind"], "html")
        self.assertEqual(deck_asset["role"], "derived")
        self.assertEqual(deck_asset["kind"], "json")
        self.assertEqual(deck_asset["relation"], "part_of")
        self.assertEqual(deck_asset["source_asset_id"], main_asset["_id"])
        self.assertEqual(result["artifact"]["bundle"]["html_preview"]["assetId"], main_asset["_id"])
        self.assertNotEqual(main_asset["_id"], deck_asset["_id"])

        self.storage.write_bytes("outputs/table.xlsx", b"fake xlsx")
        internal = {"success": True, "artifact": {
            "object_path": "outputs/table.xlsx", "filename": "明细.xlsx", "title": "明细",
            "lifecycle": "intermediate", "visibility": "internal",
        }}
        await asset_integrations.adopt_capability_outputs(
            "artifact.table_generate@v1", internal, self.context, hub=self.hub,
        )
        table_asset = await self.hub.get_asset(internal["artifact"]["assetId"], main_id="t1", user_id="u1")
        self.assertEqual(table_asset["role"], "derived")
        self.assertEqual(table_asset["kind"], "xlsx")
        table_link = [link for link in self.db[asset_hub.LINKS].docs if link["asset_id"] == table_asset["_id"]][0]
        self.assertFalse(table_link["visible"])

    async def test_script_exports_and_generated_images_share_asset_references(self):
        self.storage.write_bytes("outputs/report.xlsx", b"xlsx")
        self.storage.write_bytes("outputs/chart.png", b"png")
        doc = {"object_path": "outputs/report.xlsx", "filename": "report.xlsx", "title": "报告",
               "lifecycle": "final", "visibility": "user", "type": "xlsx"}
        image = {"object_path": "outputs/chart.png", "filename": "chart.png", "title": "图表",
                 "lifecycle": "final", "visibility": "user", "type": "chart"}
        result = {"success": True, "documents": [doc], "images": [image],
                  "exported_file": {"documents": [dict(doc)], "images": [dict(image)]}}
        await asset_integrations.adopt_capability_outputs("data.run_script@v1", result, self.context, hub=self.hub)
        exported = result["exported_file"]
        self.assertEqual(doc["assetId"], exported["documents"][0]["assetId"])
        self.assertEqual(image["assetId"], exported["images"][0]["assetId"])
        self.assertEqual(len(self.db[asset_hub.ASSETS].docs), 2)
        self.assertEqual({doc["assetId"], image["assetId"]} - {""}, {doc["assetId"], image["assetId"]})
        doc_asset = await self.hub.get_asset(doc["assetId"], main_id="t1", user_id="u1")
        image_asset = await self.hub.get_asset(image["assetId"], main_id="t1", user_id="u1")
        self.assertEqual((doc_asset["role"], doc_asset["kind"]), ("deliverable", "xlsx"))
        self.assertEqual((image_asset["role"], image_asset["kind"]), ("deliverable", "image"))

        self.storage.write_bytes("outputs/generated.png", b"generated")
        gen_path = "outputs/generated.png"
        generated = {"success": True, "assets": [{"object_path": gen_path, "filename": "generated.png",
                    "image_url": "https://example.invalid/x.png", "alt_text": "配图"}],
                    "documents": [{"object_path": gen_path, "filename": "generated.png", "title": "配图"}]}
        await asset_integrations.adopt_capability_outputs("image.generate@v1", generated, self.context, hub=self.hub)
        self.assertEqual(generated["assets"][0]["assetId"], generated["documents"][0]["assetId"])
        generated_asset = await self.hub.get_asset(generated["assets"][0]["assetId"], main_id="t1", user_id="u1")
        self.assertEqual((generated_asset["role"], generated_asset["kind"], generated_asset["title"]),
                         ("deliverable", "image", "配图"))

    async def test_content_visual_url_is_mapped_to_stored_object_as_derived_image(self):
        self.storage.write_bytes("outputs/visual.png", b"visual")
        self.storage.object_path_from_url = lambda url: (
            url.split("signed.invalid/", 1)[1].split("?", 1)[0] if "signed.invalid/" in url else ""
        )
        visual = {"image_url": self.storage.sign_url("outputs/visual.png"), "alt_text": "示意图"}
        result = {"success": True, "artifacts": [], "production": {"visual_assets": [visual]}}
        await asset_integrations.adopt_capability_outputs("content.produce@v1", result, self.context, hub=self.hub)
        self.assertTrue(visual.get("assetId", "").startswith("ast_"))
        visual_asset = await self.hub.get_asset(visual["assetId"], main_id="t1", user_id="u1")
        self.assertEqual((visual_asset["role"], visual_asset["kind"], visual_asset["title"]),
                         ("derived", "image", "示意图"))

    async def test_parsed_and_collected_resource_files_are_derived_assets(self):
        for key in ("resources/embedded.png", "resources/attachment.pdf", "resources/web.png"):
            self.storage.write_bytes(key, b"resource bytes")
        embedded = {"object_path": "resources/embedded.png", "filename": "embedded.png"}
        parsed = {"success": True, "parsed_documents": [{"embedded_images": [dict(embedded)]}],
                  "images": [dict(embedded)]}
        await asset_integrations.adopt_capability_outputs("document.parse@v1", parsed, self.context, hub=self.hub)
        embedded_id = parsed["images"][0]["assetId"]
        self.assertEqual(parsed["parsed_documents"][0]["embedded_images"][0]["assetId"], embedded_id)
        asset = await self.hub.get_asset(embedded_id, main_id="t1", user_id="u1")
        self.assertEqual((asset["role"], asset["kind"]), ("derived", "image"))

        attachment = {"object_path": "resources/attachment.pdf", "filename": "attachment.pdf"}
        extracted = {"success": True, "images": [], "attachments": [dict(attachment)],
                     "resource_bundle": {"images": [], "attachments": [dict(attachment)]}}
        await asset_integrations.adopt_capability_outputs("document.extract_resources@v1", extracted, self.context, hub=self.hub)
        self.assertEqual(extracted["attachments"][0]["assetId"], extracted["resource_bundle"]["attachments"][0]["assetId"])
        pdf_asset = await self.hub.get_asset(extracted["attachments"][0]["assetId"], main_id="t1", user_id="u1")
        self.assertEqual((pdf_asset["role"], pdf_asset["kind"]), ("derived", "pdf"))

        web_image = {"object_path": "resources/web.png", "filename": "web.png", "source_url": "https://example.com/web.png"}
        collected = {"success": True, "images": [dict(web_image)], "downloaded_files": [dict(web_image)]}
        await asset_integrations.adopt_capability_outputs("research.collect_url@v1", collected, self.context, hub=self.hub)
        self.assertEqual(collected["images"][0]["assetId"], collected["downloaded_files"][0]["assetId"])
        web_asset = await self.hub.get_asset(collected["images"][0]["assetId"], main_id="t1", user_id="u1")
        self.assertEqual((web_asset["role"], web_asset["kind"]), ("derived", "image"))


class RoadbookIllustrationAssetTests(unittest.IsolatedAsyncioTestCase):
    async def test_fill_illustration_is_registered_as_derived_child_asset(self):
        db = FakeDB()
        storage = FakeStorage()
        hub = asset_hub.AssetHub(db=db, storage=storage)
        storage.write_bytes("uploads/roadbook.png", b"illustration")
        with patch.object(asset_hub, "get_hub", lambda: hub):
            fields = await roadbook_media._register_fill_asset(
                {"objectPath": "uploads/roadbook.png", "source": "web"},
                slot={"title": "洱海"}, main_id="t1", user_id="u1", session_id="s1",
                destination="大理", art_id="art_parent", base=2, title="大理路书",
            )
        self.assertTrue(fields["assetId"].startswith("ast_"))
        self.assertEqual(fields["assetVersion"], 1)
        asset = await hub.get_asset(fields["assetId"], main_id="t1", user_id="u1")
        self.assertEqual(asset["role"], "derived")
        self.assertEqual(asset["kind"], "image")
        self.assertEqual(asset["relation"], "illustration_for")
        self.assertEqual(asset["source_asset_id"], "art_parent")
        self.assertEqual(asset["source_version"], 2)
        link = db[asset_hub.LINKS].docs[0]
        self.assertFalse(link["visible"])


class VisionOcrPriorityTests(unittest.IsolatedAsyncioTestCase):
    @staticmethod
    def _image_doc() -> dict:
        return {"_id": "uploads/invoice.png", "filename": "invoice.png",
                "content_type": "image/png", "main_id": "t1", "user_id": "u1"}

    async def test_multimodal_vision_runs_before_document_parser_with_model_context(self):
        seen: dict = {}
        baseline = get_configured_model_context()

        async def fake_transcribe(*, image, output_spec=None):
            seen["image"] = image
            seen["output_spec"] = output_spec
            seen["model"] = get_configured_model_context()
            return "# 发票\n\n发票号码：12345"

        with patch.object(parse_pipeline, "resolve_vision_model", AsyncMock(
                    return_value={"id": "vm1", "model_name": "qwen3-vl-plus"})), \
                patch.object(parse_pipeline.document_processing_parse_client, "parse_markdown",
                             AsyncMock(side_effect=AssertionError("document-parser should be skipped"))), \
                patch.object(vision_service, "transcribe_image", fake_transcribe):
            result = await parse_pipeline.parse_with_fallback(self._image_doc())
        self.assertEqual(result["status"], "done")
        self.assertEqual(result["engine"], "vision_ocr")
        self.assertFalse(result["fallback"])
        self.assertEqual(result["markdown"], "# 发票\n\n发票号码：12345")
        self.assertEqual(result["parser_version"], "qwen3-vl-plus")
        self.assertEqual(seen["image"]["object_path"], "uploads/invoice.png")
        self.assertEqual(seen["output_spec"], {"main_id": "t1", "model_id": "vm1"})
        self.assertEqual(seen["model"]["id"], "vm1")
        self.assertEqual(get_configured_model_context(), baseline)

    async def test_vision_empty_text_falls_back_to_document_parser_ocr(self):
        with patch.object(parse_pipeline, "resolve_vision_model", AsyncMock(
                    return_value={"id": "vm1", "model_name": "qwen3-vl-plus"})), \
                patch.object(vision_service, "transcribe_image", AsyncMock(return_value="")), \
                patch.object(parse_pipeline.document_processing_parse_client, "parse_markdown", AsyncMock(
                    return_value={"ok": True, "markdown": "# OCR fallback", "parser": "rapidocr",
                                  "raw_chunks": [{"pageNo": 1}]})):
            result = await parse_pipeline.parse_with_fallback(self._image_doc())
        self.assertEqual(result["status"], "done")
        self.assertEqual(result["engine"], "rapidocr")
        self.assertTrue(result["fallback"])
        self.assertIn("vision_empty_text", result["primary_error"])
        self.assertEqual(result["markdown"], "# OCR fallback")

    async def test_both_image_ocr_paths_fail_with_combined_error(self):
        with patch.object(parse_pipeline, "resolve_vision_model", AsyncMock(return_value=None)), \
                patch.object(parse_pipeline.document_processing_parse_client, "parse_markdown", AsyncMock(
                    return_value={"ok": False, "error": "document_processing_unavailable: connection refused"})):
            result = await parse_pipeline.parse_with_fallback(self._image_doc())
        self.assertEqual(result["status"], "failed")
        self.assertIn("vision_model_unavailable", result["error"])
        self.assertIn("document_processing_unavailable", result["error"])
        self.assertNotIn("markdown", result)

    async def test_transcribe_image_sends_image_to_vision_client_and_strips_code_fence(self):
        captured: dict = {}

        class _Client:
            async def ainvoke(self, messages, **kwargs):
                captured["messages"] = messages
                captured["kwargs"] = kwargs
                return SimpleNamespace(message=SimpleNamespace(content="```markdown\n票据号码\n\n12345\n```"))

        with patch.object(vision_service, "_enabled", True), \
                patch.object(vision_service, "_resolve_image_url", return_value="data:image/png;base64,AAAA"), \
                patch.object(vision_service, "_client", lambda output_spec: _Client()):
            text = await vision_service.transcribe_image(
                image={"object_path": "uploads/invoice.png"}, output_spec={"main_id": "t1", "model_id": "vm1"},
            )
        self.assertEqual(text, "票据号码\n\n12345")
        parts = captured["messages"][0].content
        self.assertEqual(parts[0]["type"], "image_url")
        self.assertEqual(parts[0]["image_url"]["url"], "data:image/png;base64,AAAA")
        self.assertIn("OCR", parts[1]["text"])


class LocalFallbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_local_text_and_html_fallback_use_stored_bytes(self):
        storage = FakeStorage()
        storage.write_bytes("uploads/note.txt", "备用文本".encode("utf-8"))
        storage.write_bytes("uploads/page.html", b"<html><body><h1>Title</h1><p>Hello world</p></body></html>")

        class _Reader:
            def read_bytes(self, key: str) -> bytes:
                return storage.read_bytes(key)

        with patch("app.utils.oss_uploader.ObjectStorageClient", lambda: _Reader()):
            text = await parse_pipeline.parse_locally(
                {"_id": "uploads/note.txt", "filename": "note.txt", "content_type": "text/plain"},
            )
            html = await parse_pipeline.parse_locally(
                {"_id": "uploads/page.html", "filename": "page.html", "content_type": "text/html"},
            )
        self.assertTrue(text["ok"])
        self.assertEqual(text["markdown"], "备用文本")
        self.assertEqual(text["parser"], "local_text")
        self.assertTrue(html["ok"])
        self.assertEqual(html["parser"], "local_html")
        self.assertIn("Title", html["markdown"])
        self.assertNotIn("<h1>", html["markdown"])

    async def test_primary_success_never_calls_local_fallback(self):
        async def primary(document, *, timeout_seconds=None):
            return {"ok": True, "markdown": "# primary", "parser": "docling"}

        with patch.object(parse_pipeline.document_processing_parse_client, "parse_markdown", primary), \
                patch.object(parse_pipeline, "parse_locally", AsyncMock(side_effect=AssertionError("fallback called"))):
            result = await parse_pipeline.parse_with_fallback(
                {"_id": "uploads/ok.docx", "filename": "ok.docx", "content_type": ""},
            )
        self.assertEqual(result["status"], "done")
        self.assertFalse(result["fallback"])
        self.assertEqual(result["engine"], "docling")


class JobArtifactAssetTests(unittest.IsolatedAsyncioTestCase):
    async def test_data_uri_job_artifact_is_registered_and_idempotent(self):
        db = FakeDB()
        storage = FakeStorage()
        hub = asset_hub.AssetHub(db=db, storage=storage)
        db.collections["movo_job_artifacts"] = FakeCollection(unique_fields=["job_id"])
        payload = b"\x89PNG fake job image"
        image_url = "data:image/png;base64," + base64.b64encode(payload).decode("ascii")

        class _ObjectStorage:
            def upload_bytes_with_path(self, data, user_id, filename, *, content_type=None):
                key = f"uploads/{filename}"
                storage.write_bytes(key, data)
                return storage.sign_url(key), key

            def sign_url(self, key, expires=None):
                return storage.sign_url(key, expires=expires)

        job = {"_id": "job-1", "main_id": "t1", "user_id": "u1", "session_id": "s1", "title": "生成海报"}
        with patch.object(asset_hub, "get_hub", lambda: hub), \
                patch.object(job_artifacts, "get_db", lambda: db), \
                patch.object(job_artifacts, "ensure_artifact_indexes", AsyncMock()), \
                patch("app.utils.object_storage.ObjectStorageClient", lambda: _ObjectStorage()):
            doc = await job_artifacts.persist_job_artifact(job, image_url, {"downloadName": "poster.png"})
            repeated = await job_artifacts.persist_job_artifact(job, image_url, {"downloadName": "poster.png"})
            public = job_artifacts.artifact_public(doc)
            asset, version = await hub.get_version(doc["asset_id"], 1, main_id="t1", user_id="u1")
            stored = await hub.read_content(doc["asset_id"], main_id="t1", user_id="u1")
        self.assertEqual(repeated["asset_id"], doc["asset_id"])
        self.assertEqual(doc["asset_id"], doc["_id"])
        self.assertEqual(public["assetId"], doc["_id"])
        self.assertEqual(asset["role"], "deliverable")
        self.assertEqual(asset["kind"], "image")
        self.assertEqual(asset["session_id"], "s1")
        self.assertEqual(version["object_key"], doc["storage_path"])
        self.assertEqual(stored, payload)
        self.assertEqual(len([a for a in db[asset_hub.ASSETS].docs if a.get("external_key") == "job:job-1"]), 1)


class UploadAssetWriteTests(unittest.IsolatedAsyncioTestCase):
    async def test_chat_image_upload_creates_source_asset_through_asset_hub(self):
        from app.api.endpoints import dsh_chat

        db = FakeDB()
        db.chat_uploads = db.collections["chat_uploads"]
        storage = FakeStorage()
        hub = asset_hub.AssetHub(db=db, storage=storage)

        class _Upload:
            filename = "receipt.png"
            content_type = "image/png"

            async def read(self, size: int = -1) -> bytes:
                data, self._done = (b"", True) if getattr(self, "_done", False) else (b"\x89PNG upload bytes", True)
                return data

        with patch.object(asset_hub, "get_hub", lambda: hub), \
                patch.object(dsh_chat, "get_db", lambda: db), \
                patch.object(dsh_chat, "_identity", AsyncMock(return_value=("t1", "u1", {}))), \
                patch.object(dsh_chat.attachment_parse, "start_parse_task") as start:
            await dsh_chat.upload_chat_image(file=_Upload())

        rows = db["chat_uploads"].docs
        self.assertEqual(len(rows), 1)
        object_path = rows[0]["_id"]
        self.assertTrue(object_path.startswith("assets/"))
        self.assertEqual(rows[0]["parse_status"], "pending")
        asset = await hub.get_asset(rows[0]["source_asset_id"], main_id="t1", user_id="u1")
        self.assertEqual(asset["role"], "source")
        version = db[asset_hub.VERSIONS].docs[0]
        self.assertEqual(version["object_key"], object_path)
        self.assertEqual(storage.read_bytes(object_path), b"\x89PNG upload bytes")
        start.assert_called_once_with(object_path, main_id="t1", user_id="u1")


if __name__ == "__main__":
    unittest.main()
