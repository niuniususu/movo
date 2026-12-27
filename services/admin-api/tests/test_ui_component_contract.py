"""Pure-function and in-memory-route tests for the UI component contract.

Covers ttlSeconds (create / update / serialize / import-from-agent), the
ai-generate draft contract (no persistence, 503 on model failures) and
import/export round-trips. Uses stdlib unittest only: the admin-api container
ships no pytest, so run it with plain python (see the module docstring usage
in the delivery notes).
"""

import copy
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from pymongo.errors import DuplicateKeyError

from app.api.routes import ui_components as m


# --------------------------------------------------------------------------- #
# fakes
# --------------------------------------------------------------------------- #


class _Cursor:
    def __init__(self, rows):
        self._rows = rows

    async def to_list(self, length=None):
        rows = self._rows if length is None else self._rows[:length]
        return [copy.deepcopy(row) for row in rows]

    def sort(self, field, direction=1):
        self._rows = sorted(
            self._rows, key=lambda row: str(row.get(field) or ""), reverse=direction < 0
        )
        return self


class _Collection:
    """In-memory subset of the motor collection API used by ui_components."""

    def __init__(self, docs=None):
        self.docs = [copy.deepcopy(doc) for doc in (docs or [])]

    @staticmethod
    def _matches(doc, query):
        for key, value in query.items():
            if key == "$or":
                if not any(_Collection._matches(doc, sub) for sub in value):
                    return False
            elif doc.get(key) != value:
                return False
        return True

    async def find_one(self, query, projection=None):
        for doc in self.docs:
            if self._matches(doc, query):
                return copy.deepcopy(doc)
        return None

    def find(self, query, projection=None):
        return _Cursor([doc for doc in self.docs if self._matches(doc, query)])

    async def insert_one(self, doc):
        for existing in self.docs:
            if existing.get("main_id") == doc.get("main_id") and existing.get("key") == doc.get("key"):
                raise DuplicateKeyError("duplicate key")
        self.docs.append(copy.deepcopy(doc))
        return SimpleNamespace(inserted_id=doc.get("_id"))

    async def update_one(self, query, update):
        for index, doc in enumerate(self.docs):
            if self._matches(doc, query):
                merged = copy.deepcopy(doc)
                merged.update(copy.deepcopy(update.get("$set", {})))
                self.docs[index] = merged
                return SimpleNamespace(matched_count=1, modified_count=1)
        return SimpleNamespace(matched_count=0, modified_count=0)


def _draft_raw(**overrides):
    raw = {
        "key": "Todo List!",
        "name": "待办清单",
        "title": "今日待办",
        "description": "勾选并提交待办事项",
        "kind": "form",
        "display": "drawer",
        "tags": ["效率", "效率", " "],
        "schema": {"fields": [{"name": "title", "label": "事项", "type": "text", "required": True}]},
        "actions": [{"name": "submit", "label": "保存", "fields": {"title": "事项"}}],
        "html": "<!doctype html><html><body><form>todo</form></body></html>",
    }
    raw.update(overrides)
    return raw


MODEL_CONFIG = {
    "instance_id": "inst-1",
    "display_name": "默认助手",
    "model_name": "deepseek-v4",
    "base_url": "http://model.invalid/v1",
    "api_key": "not-a-real-key",
    "api_version": "",
    "provider_type": "openai_compatible",
}


# --------------------------------------------------------------------------- #
# ttlSeconds validation / serialization
# --------------------------------------------------------------------------- #


class TtlValidationTests(unittest.TestCase):
    def test_accepts_integer_within_range_and_none(self):
        self.assertIsNone(m._validate_ttl_seconds(None))
        for value, expected in ((5, 5), (1800, 1800), (86400, 86400)):
            self.assertEqual(m._validate_ttl_seconds(value), expected)

    def test_rejects_out_of_range_or_non_integer(self):
        for bad in (4, 86401, 0, -1, True, False, 1800.0, "1800", [], {}):
            with self.subTest(bad=bad):
                with self.assertRaises(HTTPException) as ctx:
                    m._validate_ttl_seconds(bad)
                self.assertEqual(ctx.exception.status_code, 400)
                self.assertIn("ttlSeconds", ctx.exception.detail)

    def test_serialize_and_compact_import_item_expose_ttl_seconds(self):
        doc = {"_id": "id1", "key": "k", "ttl_seconds": 1800}
        self.assertEqual(m._serialize(doc)["ttlSeconds"], 1800)
        self.assertEqual(m._import_item(doc, "imported")["ttlSeconds"], 1800)
        self.assertIsNone(m._serialize({"key": "legacy"})["ttlSeconds"])
        self.assertIsNone(m._serialize({"key": "bad", "ttl_seconds": "1800"})["ttlSeconds"])


# --------------------------------------------------------------------------- #
# AI draft helpers
# --------------------------------------------------------------------------- #


class AiKeyTests(unittest.TestCase):
    def test_sanitize_component_key(self):
        self.assertEqual(m._sanitize_component_key(" Poster Form! "), "poster-form")
        self.assertEqual(m._sanitize_component_key("2fa_login"), "ui-2fa_login")
        self.assertEqual(m._sanitize_component_key("A"), "a-ui")
        self.assertEqual(m._sanitize_component_key("中文!!!"), "")
        self.assertEqual(m._sanitize_component_key(None), "")
        self.assertEqual(len(m._sanitize_component_key("a" * 80)), 48)
        self.assertRegex(m._sanitize_component_key(" ___Hello   World___ "), m.KEY_RE)

    def test_unique_component_key_suffixes(self):
        taken = {"poster-form", "poster-form-2"}
        self.assertEqual(m._unique_component_key("poster-form", taken), "poster-form-3")
        self.assertEqual(m._unique_component_key("fresh-key", taken), "fresh-key")
        self.assertEqual(m._unique_component_key("poster-form", set()), "poster-form")
        self.assertEqual(m._unique_component_key("中文", set()), m.AI_DRAFT_KEY_FALLBACK)

    def test_unique_component_key_respects_pattern_and_length(self):
        long_key = "a" * 48
        result = m._unique_component_key(long_key, {long_key})
        self.assertEqual(len(result), 48)
        self.assertTrue(result.endswith("-2"))
        self.assertRegex(result, m.KEY_RE)


class AiDraftTests(unittest.TestCase):
    def test_normalizes_fields_and_dedupes_tags(self):
        draft = m._normalize_ai_draft(_draft_raw(), taken_keys=set())
        self.assertEqual(draft["key"], "todo-list")
        self.assertEqual(draft["name"], "待办清单")
        self.assertEqual(draft["title"], "今日待办")
        self.assertEqual(draft["description"], "勾选并提交待办事项")
        self.assertEqual(draft["kind"], "form")
        self.assertEqual(draft["display"], "drawer")
        self.assertEqual(draft["tags"], ["效率"])
        self.assertEqual(draft["schema"]["fields"][0]["name"], "title")
        self.assertEqual(draft["actions"], [{"name": "submit", "label": "保存", "fields": {"title": "事项"}}])
        self.assertTrue(draft["html"].startswith("<!doctype html>"))
        self.assertEqual(
            set(draft),
            {"key", "name", "title", "description", "kind", "display", "schema", "actions", "html", "tags"},
        )

    def test_conflicting_key_gets_numeric_suffix(self):
        draft = m._normalize_ai_draft(_draft_raw(), taken_keys={"todo-list", "todo-list-2"})
        self.assertEqual(draft["key"], "todo-list-3")

    def test_requested_kind_and_display_win(self):
        draft = m._normalize_ai_draft(
            _draft_raw(kind="bogus", display="bogus"),
            taken_keys=set(),
            requested_kind="component",
            requested_display="inline",
        )
        self.assertEqual(draft["kind"], "component")
        self.assertEqual(draft["display"], "inline")

    def test_defaults_for_missing_title_kind_display_and_name(self):
        draft = m._normalize_ai_draft(
            _draft_raw(title="", kind=None, display=None),
            taken_keys=set(),
        )
        self.assertEqual(draft["name"], "待办清单")
        self.assertEqual(draft["title"], "待办清单")
        self.assertEqual(draft["kind"], "html")
        self.assertEqual(draft["display"], "inline")
        # name falls back to title, then to the sanitized key.
        from_title = m._normalize_ai_draft(_draft_raw(name="", title="今日待办"), taken_keys=set())
        self.assertEqual(from_title["name"], "今日待办")
        from_key = m._normalize_ai_draft(_draft_raw(name="", title=""), taken_keys=set())
        self.assertEqual(from_key["name"], "todo-list")
        self.assertEqual(from_key["title"], "todo-list")

    def test_rejects_bad_kind_display_or_empty_html(self):
        patches = [
            {"kind": "widget"},
            {"display": "modal"},
            {"html": ""},
            {"html": "   "},
            {"html": None},
            {"html": 123},
        ]
        for patch_ in patches:
            with self.subTest(patch=patch_):
                with self.assertRaises(m._AiDraftInvalid) as ctx:
                    m._normalize_ai_draft(_draft_raw(**patch_), taken_keys=set())
                self.assertTrue(str(ctx.exception))

    def test_rejects_oversized_html(self):
        huge = "<p>" + ("x" * m.MAX_HTML_CHARS) + "</p>"
        with self.assertRaises(m._AiDraftInvalid) as ctx:
            m._normalize_ai_draft(_draft_raw(html=huge), taken_keys=set())
        self.assertIn("html", str(ctx.exception))

    def test_rejects_invalid_actions_and_schema(self):
        for patch_ in (
            {"actions": [{"name": "submit", "label": "保存", "extra": "no"}]},
            {"actions": [{"name": "submit"}]},
            {"actions": [{"name": "submit", "label": "保存", "fields": {"x": 1}}]},
            {"schema": []},
            {"schema": {"fields": "nope"}},
            {"tags": ["x" * (m.MAX_TAG_CHARS + 1)]},
        ):
            with self.subTest(patch=patch_):
                with self.assertRaises(m._AiDraftInvalid):
                    m._normalize_ai_draft(_draft_raw(**patch_), taken_keys=set())

    def test_prompt_contains_component_contract_and_current_html(self):
        system, user = m._build_ai_component_prompt(
            prompt="做一个待办清单",
            kind="form",
            display="drawer",
            existing_keys=["poster-form", "todo-list"],
            current_key="todo-list",
            current_html="<div id='old'>old html</div>",
        )
        self.assertIn("movo:form-submit", system)
        self.assertIn("MovoComponent.emit", system)
        self.assertIn("8000", system)
        self.assertIn("allow-scripts allow-forms", system)
        self.assertIn("做一个待办清单", user)
        self.assertIn("kind 必须为：form", user)
        self.assertIn("display 必须为：drawer", user)
        self.assertIn("poster-form", user)
        self.assertIn("<div id='old'>old html</div>", user)
        self.assertIn("正在编辑的已有组件 key：todo-list", user)


# --------------------------------------------------------------------------- #
# ai-generate route (in-memory db + mocked model helpers)
# --------------------------------------------------------------------------- #


class AiGenerateRouteTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.docs = [
            {"_id": "c1", "main_id": "t1", "key": "todo-list"},
            {"_id": "c2", "main_id": "t1", "key": "todo-list-2"},
            {"_id": "c9", "main_id": "other", "key": "todo-list-3"},
        ]
        self.collection = _Collection(self.docs)
        self.db_patch = patch.object(m, "get_db", new=lambda: {m.COLLECTION: self.collection})
        self.resolve_patch = patch.object(
            m, "_resolve_chat_model", new=AsyncMock(return_value=(dict(MODEL_CONFIG), ""))
        )
        self.call_patch = patch.object(
            m, "_call_chat_completions", new=AsyncMock(return_value=json.dumps(_draft_raw()))
        )
        self.db_patch.start()
        self.resolve_mock = self.resolve_patch.start()
        self.call_mock = self.call_patch.start()
        self.user = {"main_id": "t1", "username": "admin"}

    async def asyncTearDown(self):
        self.call_patch.stop()
        self.resolve_patch.stop()
        self.db_patch.stop()

    async def test_success_suffixes_key_returns_model_and_does_not_persist(self):
        before = copy.deepcopy(self.collection.docs)
        result = await m.ai_generate_ui_component(
            m.AiGeneratePayload(prompt="做一个待办清单表单", kind="form", display="drawer"), self.user
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["draft"]["key"], "todo-list-3")
        self.assertEqual(result["draft"]["kind"], "form")
        self.assertEqual(result["draft"]["display"], "drawer")
        self.assertEqual(
            result["model"], {"name": "deepseek-v4", "displayName": "默认助手", "instanceId": "inst-1"}
        )
        self.assertEqual(self.collection.docs, before)
        args, kwargs = self.call_mock.call_args
        self.assertEqual(kwargs.get("max_tokens"), m.AI_MAX_TOKENS)
        system, user = args[1], args[2]
        self.assertIn("做一个待办清单表单", user)
        self.assertIn("todo-list-2", user)
        self.assertIn("movo:form-submit", system)
        self.resolve_mock.assert_awaited_once_with("t1")

    async def test_edit_flow_keeps_current_key_excluded_from_conflicts(self):
        self.call_mock.return_value = json.dumps(_draft_raw(key="todo-list"))
        for extra in ({"currentKey": "todo-list"}, {"id": "c1"}):
            with self.subTest(extra=extra):
                result = await m.ai_generate_ui_component(
                    m.AiGeneratePayload(prompt="调整待办表单", **extra), self.user
                )
                self.assertEqual(result["draft"]["key"], "todo-list")
                args, _ = self.call_mock.call_args
                self.assertIn("正在编辑的已有组件 key：todo-list", args[2])
                self.assertIn("todo-list-2", args[2])

    async def test_current_html_is_passed_to_model(self):
        await m.ai_generate_ui_component(
            m.AiGeneratePayload(prompt="把标题改成蓝色", currentHtml="<div id='old'>old html</div>"),
            self.user,
        )
        args, _ = self.call_mock.call_args
        self.assertIn("<div id='old'>old html</div>", args[2])

    async def test_missing_model_returns_503_chinese_detail(self):
        self.resolve_mock.return_value = (None, "模型 API Key 未配置")
        with self.assertRaises(HTTPException) as ctx:
            await m.ai_generate_ui_component(m.AiGeneratePayload(prompt="做一个表单"), self.user)
        self.assertEqual(ctx.exception.status_code, 503)
        self.assertIn("AI 生成暂不可用", ctx.exception.detail)
        self.assertIn("模型 API Key 未配置", ctx.exception.detail)
        self.call_mock.assert_not_awaited()

    async def test_model_call_failure_returns_503_not_a_fake_draft(self):
        self.call_mock.side_effect = m.ModelCallError("模型接口返回 HTTP 502")
        with self.assertRaises(HTTPException) as ctx:
            await m.ai_generate_ui_component(m.AiGeneratePayload(prompt="做一个表单"), self.user)
        self.assertEqual(ctx.exception.status_code, 503)
        self.assertIn("AI 生成失败", ctx.exception.detail)
        self.assertIn("HTTP 502", ctx.exception.detail)
        self.assertIn("解析失败", ctx.exception.detail)

    async def test_unparseable_model_output_returns_503(self):
        self.call_mock.return_value = "抱歉，我无法生成 HTML。"
        with self.assertRaises(HTTPException) as ctx:
            await m.ai_generate_ui_component(m.AiGeneratePayload(prompt="做一个表单"), self.user)
        self.assertEqual(ctx.exception.status_code, 503)
        self.assertIn("AI 生成失败", ctx.exception.detail)

    async def test_invalid_model_draft_returns_503_with_reason(self):
        self.call_mock.return_value = json.dumps(_draft_raw(html=""))
        with self.assertRaises(HTTPException) as ctx:
            await m.ai_generate_ui_component(m.AiGeneratePayload(prompt="做一个表单"), self.user)
        self.assertEqual(ctx.exception.status_code, 503)
        self.assertIn("不符合契约", ctx.exception.detail)
        self.assertIn("html 不能为空", ctx.exception.detail)

    async def test_request_validation_happens_before_model_call(self):
        cases = [
            (m.AiGeneratePayload(prompt="   "), "prompt 不能为空"),
            (m.AiGeneratePayload(prompt="x", kind="widget"), "kind"),
            (m.AiGeneratePayload(prompt="x", display="modal"), "display"),
            (m.AiGeneratePayload(prompt="x", currentHtml="a" * (m.MAX_HTML_CHARS + 1)), "currentHtml"),
            (m.AiGeneratePayload(prompt="x", currentHtml=123), "currentHtml"),
        ]
        for payload, needle in cases:
            with self.subTest(needle=needle):
                with self.assertRaises(HTTPException) as ctx:
                    await m.ai_generate_ui_component(payload, self.user)
                self.assertEqual(ctx.exception.status_code, 400)
                self.assertIn(needle, ctx.exception.detail)
        self.resolve_mock.assert_not_awaited()
        self.call_mock.assert_not_awaited()

    async def test_prompt_length_is_bounded_by_payload_model(self):
        self.assertEqual(m.AiGeneratePayload(prompt="x" * 4000).prompt, "x" * 4000)
        with self.assertRaises(Exception):
            m.AiGeneratePayload(prompt="")
        with self.assertRaises(Exception):
            m.AiGeneratePayload(prompt="x" * 4001)


# --------------------------------------------------------------------------- #
# import / export routes
# --------------------------------------------------------------------------- #


class ImportExportRouteTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.collection = _Collection()
        self.db = {m.COLLECTION: self.collection}
        self.db_patch = patch.object(m, "get_db", new=lambda: self.db)
        self.ensure_patch = patch.object(m, "_ensure_indexes", new=AsyncMock())
        self.usage_patch = patch.object(m, "_page_ids_by_agent", new=AsyncMock(return_value={}))
        self.db_patch.start()
        self.ensure_patch.start()
        self.usage_mock = self.usage_patch.start()
        self.user = {"main_id": "t1", "username": "admin"}

    async def asyncTearDown(self):
        self.usage_patch.stop()
        self.ensure_patch.stop()
        self.db_patch.stop()

    async def test_bare_html_import_uses_defaults(self):
        result = await m.import_ui_component(
            {
                "key": "note-card",
                "name": "便签卡",
                "html": "<!doctype html><html><body>note</body></html>",
                "tags": ["效率"],
                "ttlSeconds": 1800,
                "overwrite": False,
            },
            self.user,
        )
        self.assertEqual({k: result[k] for k in ("imported", "updated", "skipped")}, {"imported": 1, "updated": 0, "skipped": 0})
        self.assertEqual(len(result["items"]), 1)
        item = result["items"][0]
        self.assertEqual(item["key"], "note-card")
        self.assertEqual(item["name"], "便签卡")
        self.assertEqual(item["title"], "便签卡")
        self.assertEqual(item["description"], "")
        self.assertEqual(item["kind"], "html")
        self.assertEqual(item["display"], "inline")
        self.assertEqual(item["schema"], {})
        self.assertEqual(item["actions"], [])
        self.assertEqual(item["tags"], ["效率"])
        self.assertEqual(item["ttlSeconds"], 1800)
        self.assertEqual(item["version"], 1)
        self.assertEqual(item["layer"], "L3")
        self.assertEqual(item["createdBy"], "admin")
        self.assertEqual(item["usageCount"], 0)
        doc = await self.collection.find_one({"main_id": "t1", "key": "note-card"})
        self.assertEqual(doc["ttl_seconds"], 1800)
        self.assertEqual(doc["html"], item["html"])
        self.assertEqual(len(self.collection.docs), 1)

    async def test_existing_key_needs_overwrite_and_version_increments(self):
        await m.import_ui_component(
            {"key": "note-card", "name": "便签卡", "html": "<p>v1</p>", "ttlSeconds": 1800}, self.user
        )
        first = await self.collection.find_one({"main_id": "t1", "key": "note-card"})
        with self.assertRaises(HTTPException) as ctx:
            await m.import_ui_component(
                {"key": "note-card", "name": "覆盖尝试", "html": "<p>nope</p>"}, self.user
            )
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(ctx.exception.detail, "组件 key 已存在")
        unchanged = await self.collection.find_one({"main_id": "t1", "key": "note-card"})
        self.assertEqual(unchanged["version"], 1)
        self.assertEqual(unchanged["html"], "<p>v1</p>")
        self.assertEqual(unchanged["ttl_seconds"], 1800)
        self.assertEqual(len(self.collection.docs), 1)

        result = await m.import_ui_component(
            {
                "key": "note-card",
                "name": "新版便签",
                "title": "新版标题",
                "description": "更新后",
                "kind": "component",
                "display": "drawer",
                "schema": {"fields": [{"name": "text", "label": "文本", "type": "textarea"}]},
                "actions": [{"name": "refresh", "label": "刷新"}],
                "html": "<p>v2</p>",
                "tags": ["新版"],
                "ttlSeconds": 3600,
                "overwrite": True,
            },
            self.user,
        )
        self.assertEqual({k: result[k] for k in ("imported", "updated", "skipped")}, {"imported": 0, "updated": 1, "skipped": 0})
        item = result["items"][0]
        self.assertEqual(item["id"], first["_id"])
        self.assertEqual(item["version"], 2)
        self.assertEqual(item["ttlSeconds"], 3600)
        self.assertEqual(item["kind"], "component")
        self.assertEqual(item["display"], "drawer")
        self.assertEqual(item["name"], "新版便签")
        self.assertEqual(item["title"], "新版标题")
        self.assertEqual(item["description"], "更新后")
        self.assertEqual(item["actions"], [{"name": "refresh", "label": "刷新"}])
        self.assertEqual(item["createdBy"], "admin")
        stored = await self.collection.find_one({"main_id": "t1", "key": "note-card"})
        self.assertEqual(stored["_id"], first["_id"])
        self.assertEqual(stored["created_at"], first["created_at"])
        self.assertEqual(stored["version"], 2)
        self.assertEqual(stored["ttl_seconds"], 3600)
        self.assertEqual(stored["html"], "<p>v2</p>")
        self.assertEqual(len(self.collection.docs), 1)

    async def test_overwrite_false_can_clear_ttl(self):
        await m.import_ui_component(
            {"key": "note-card", "name": "便签卡", "html": "<p>v1</p>", "ttlSeconds": 1800}, self.user
        )
        result = await m.import_ui_component(
            {"key": "note-card", "name": "便签卡", "html": "<p>v2</p>", "ttlSeconds": None, "overwrite": True},
            self.user,
        )
        self.assertEqual(result["updated"], 1)
        self.assertIsNone(result["items"][0]["ttlSeconds"])
        stored = await self.collection.find_one({"main_id": "t1", "key": "note-card"})
        self.assertIn("ttl_seconds", stored)
        self.assertIsNone(stored["ttl_seconds"])

    async def test_bundle_import_and_export_roundtrip(self):
        inserted = {
            "_id": "id-bundle",
            "main_id": "t1",
            "key": "trip-summary",
            "name": "行程摘要",
            "title": "本次行程",
            "description": "展示行程摘要",
            "kind": "component",
            "display": "inline",
            "schema": {"fields": [{"name": "days", "label": "天数", "type": "number"}]},
            "actions": [{"name": "regenerate", "label": "重新生成", "fields": {"ticketId": "工单号"}}],
            "html": "<!doctype html><html><body>trip</body></html>",
            "tags": ["旅行"],
            "ttl_seconds": 1800,
            "layer": "L3",
            "source_agent": "trip-agent",
            "version": 3,
            "created_at": m._now(),
            "updated_at": m._now(),
            "created_by": "admin",
            "updated_by": "admin",
        }
        self.collection.docs = [copy.deepcopy(inserted)]
        exported = await m.export_ui_component("id-bundle", self.user)
        self.assertEqual(exported["format"], m.EXPORT_FORMAT)
        self.assertEqual(exported["format"], "movo-ui-component@1")
        self.assertTrue(exported["exportedAt"].endswith("Z"))
        self.assertEqual(set(exported), {"format", "exportedAt", "component"})
        component = exported["component"]
        self.assertEqual(
            set(component),
            {"key", "name", "title", "description", "kind", "display", "schema", "actions", "html", "tags", "ttlSeconds"},
        )
        for forbidden in ("id", "usageCount", "usedBy", "layer", "sourceAgent", "version"):
            self.assertNotIn(forbidden, component)
        self.assertEqual(component["key"], "trip-summary")
        self.assertEqual(component["ttlSeconds"], 1800)
        self.assertEqual(component["version"] if "version" in component else None, None)

        # Importing the exported bundle into a fresh tenant inserts version 1.
        fresh = _Collection()
        with patch.object(m, "get_db", new=lambda: {m.COLLECTION: fresh}):
            imported = await m.import_ui_component(exported, self.user)
        self.assertEqual(imported["imported"], 1)
        self.assertEqual(imported["items"][0]["version"], 1)
        self.assertEqual(imported["items"][0]["ttlSeconds"], 1800)
        self.assertEqual(imported["items"][0]["html"], component["html"])
        self.assertEqual(imported["items"][0]["actions"], component["actions"])
        self.assertEqual(fresh.docs[0]["source_agent"], "")

        # Re-importing with overwrite bumps the existing document.
        bundle = copy.deepcopy(exported)
        bundle["component"]["description"] = "导出后更新"
        bundle["overwrite"] = True
        updated = await m.import_ui_component(bundle, self.user)
        self.assertEqual(updated["updated"], 1)
        self.assertEqual(updated["imported"], 0)
        self.assertEqual(updated["items"][0]["version"], 4)
        self.assertEqual(updated["items"][0]["description"], "导出后更新")
        self.assertEqual(updated["items"][0]["id"], "id-bundle")

    async def test_invalid_import_payloads_return_400_and_write_nothing(self):
        cases = [
            ({"key": "x-card", "name": "X", "html": "<p>hi</p>", "ttlSeconds": 4}, "ttlSeconds"),
            ({"key": "x-card", "name": "X", "html": "<p>hi</p>", "ttlSeconds": "1800"}, "ttlSeconds"),
            ({"key": "x-card", "name": "X", "html": "<p>hi</p>", "kind": "widget"}, "kind"),
            ({"key": "x-card", "name": "X", "html": "<p>hi</p>", "display": "modal"}, "display"),
            ({"key": "X Card", "name": "X", "html": "<p>hi</p>"}, "key"),
            ({"key": "x-card", "name": "", "html": "<p>hi</p>"}, "name"),
            ({"key": "x-card", "name": "X", "html": "<p>hi</p>", "actions": [{"name": "a", "label": "A", "extra": 1}]}, "actions"),
            ({"key": "x-card", "name": "X", "html": "<p>hi</p>", "overwrite": "yes"}, "overwrite"),
            ({"format": "other@1", "component": {"key": "x-card", "name": "X", "kind": "html", "html": "<p>hi</p>"}}, "format"),
            ({"format": "movo-ui-component@1", "component": "not-an-object"}, "component"),
            ({"format": "movo-ui-component@1", "component": {"key": "x-card", "name": "X", "kind": "html", "html": "<p>hi</p>", "ttlSeconds": 86401}}, "ttlSeconds"),
        ]
        for payload, needle in cases:
            with self.subTest(needle=needle, payload=payload):
                with self.assertRaises(HTTPException) as ctx:
                    await m.import_ui_component(payload, self.user)
                self.assertEqual(ctx.exception.status_code, 400)
                self.assertIn(needle, ctx.exception.detail)
        self.assertEqual(self.collection.docs, [])

    async def test_export_missing_component_returns_404(self):
        with self.assertRaises(HTTPException) as ctx:
            await m.export_ui_component("missing", self.user)
        self.assertEqual(ctx.exception.status_code, 404)
        self.assertEqual(ctx.exception.detail, "组件不存在")


# --------------------------------------------------------------------------- #
# ttlSeconds through create / update / import-from-agent
# --------------------------------------------------------------------------- #


class TtlRouteTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.components = _Collection()
        self.agents = _Collection(
            [
                {
                    "_id": "a1",
                    "main_id": "t1",
                    "key": "poster-agent",
                    "status": "active",
                    "published_version": 0,
                    "pages": [
                        {
                            "id": "poster-form",
                            "kind": "form",
                            "title": "确认海报信息",
                            "display": "drawer",
                            "html": "<form></form>",
                            "schema": {"fields": [{"name": "eventName", "label": "活动名称", "type": "text"}]},
                            "ttlSeconds": 1800,
                        },
                        {
                            "id": "bad-ttl",
                            "kind": "html",
                            "title": "坏 TTL",
                            "html": "<p>x</p>",
                            "ttlSeconds": 4,
                        },
                    ],
                }
            ]
        )
        self.db = {m.COLLECTION: self.components, m.AGENTS: self.agents}
        self.db_patch = patch.object(m, "get_db", new=lambda: self.db)
        self.ensure_patch = patch.object(m, "_ensure_indexes", new=AsyncMock())
        self.db_patch.start()
        self.ensure_patch.start()
        self.user = {"main_id": "t1", "username": "admin"}

    async def asyncTearDown(self):
        self.ensure_patch.stop()
        self.db_patch.stop()

    async def test_create_persists_valid_ttl_and_defaults_unset(self):
        created = await m.create_ui_component(
            m.UiComponentCreate(key="ttl-card", name="TTL 卡", kind="html", html="<p>x</p>", ttlSeconds=1800),
            self.user,
        )
        self.assertEqual(created["ttlSeconds"], 1800)
        stored = await self.components.find_one({"main_id": "t1", "key": "ttl-card"})
        self.assertEqual(stored["ttl_seconds"], 1800)

        unset = await m.create_ui_component(
            m.UiComponentCreate(key="unset-card", name="无 TTL", kind="html", html="<p>y</p>"), self.user
        )
        self.assertIsNone(unset["ttlSeconds"])
        stored_unset = await self.components.find_one({"main_id": "t1", "key": "unset-card"})
        self.assertIn("ttl_seconds", stored_unset)
        self.assertIsNone(stored_unset["ttl_seconds"])

    async def test_create_rejects_invalid_ttl_without_writing(self):
        for bad in (4, 86401, True, "1800"):
            with self.subTest(bad=bad):
                with self.assertRaises(HTTPException) as ctx:
                    await m.create_ui_component(
                        m.UiComponentCreate(key="bad-card", name="坏", kind="html", ttlSeconds=bad), self.user
                    )
                self.assertEqual(ctx.exception.status_code, 400)
                self.assertIn("ttlSeconds", ctx.exception.detail)
        self.assertEqual(self.components.docs, [])

    async def test_update_sets_and_clears_ttl_and_rejects_invalid(self):
        created = await m.create_ui_component(
            m.UiComponentCreate(key="ttl-card", name="TTL 卡", kind="html", html="<p>x</p>"), self.user
        )
        cid = created["id"]
        updated = await m.update_ui_component(cid, m.UiComponentUpdate(ttlSeconds=60), self.user)
        self.assertEqual(updated["ttlSeconds"], 60)
        self.assertEqual(updated["version"], 2)
        stored = await self.components.find_one({"_id": cid, "main_id": "t1"})
        self.assertEqual(stored["ttl_seconds"], 60)

        with self.assertRaises(HTTPException) as ctx:
            await m.update_ui_component(cid, m.UiComponentUpdate(ttlSeconds=86401), self.user)
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("ttlSeconds", ctx.exception.detail)

        cleared = await m.update_ui_component(cid, m.UiComponentUpdate(ttlSeconds=None), self.user)
        self.assertIsNone(cleared["ttlSeconds"])
        self.assertEqual(cleared["version"], 3)
        stored = await self.components.find_one({"_id": cid, "main_id": "t1"})
        self.assertIsNone(stored["ttl_seconds"])

        # Updating another field does not touch the stored ttlSeconds.
        await m.update_ui_component(cid, m.UiComponentUpdate(ttlSeconds=3600), self.user)
        renamed = await m.update_ui_component(cid, m.UiComponentUpdate(name="新名称"), self.user)
        self.assertEqual(renamed["ttlSeconds"], 3600)
        self.assertEqual(renamed["version"], 5)

    async def test_import_from_agent_copies_and_validates_page_ttl(self):
        result = await m.import_ui_components_from_agent(m.ImportFromAgentPayload(agentId="a1"), self.user)
        self.assertEqual(result["imported"], 1)
        self.assertEqual(result["skipped"], 1)
        valid = [item for item in result["items"] if item.get("action") == "imported"]
        skipped = [item for item in result["items"] if item.get("action") == "skipped"]
        self.assertEqual(len(valid), 1)
        self.assertEqual(valid[0]["key"], "poster-form")
        self.assertEqual(valid[0]["ttlSeconds"], 1800)
        self.assertEqual(len(skipped), 1)
        self.assertEqual(skipped[0]["key"], "bad-ttl")
        self.assertIn("ttlSeconds", skipped[0].get("reason", ""))
        stored = await self.components.find_one({"main_id": "t1", "key": "poster-form"})
        self.assertEqual(stored["ttl_seconds"], 1800)
        self.assertIsNone(await self.components.find_one({"main_id": "t1", "key": "bad-ttl"}))

        listed = await m.list_ui_components(q=None, kind=None, current_user=self.user)
        self.assertEqual(listed["total"], 1)
        self.assertEqual(listed["items"][0]["ttlSeconds"], 1800)
        fetched = await m.get_ui_component(stored["_id"], self.user)
        self.assertEqual(fetched["ttlSeconds"], 1800)


# --------------------------------------------------------------------------- #
# routing order
# --------------------------------------------------------------------------- #


class RouteOrderTests(unittest.TestCase):
    def test_static_and_export_routes_are_not_shadowed_by_dynamic_get(self):
        routes = [(tuple(sorted(route.methods or [])), route.path) for route in m.router.routes]
        dynamic_index = routes.index((("GET",), "/{component_id}"))
        self.assertLess(routes.index((("POST",), "/ai-generate")), dynamic_index)
        self.assertLess(routes.index((("POST",), "/import")), dynamic_index)
        self.assertLess(routes.index((("GET",), "/{component_id}/export")), dynamic_index)
        self.assertLess(routes.index((("POST",), "/import-from-agent")), routes.index((("POST",), "/import")))
        self.assertIn((("POST",), "/import"), routes)
        self.assertIn((("GET",), "/{component_id}/export"), routes)


if __name__ == "__main__":
    unittest.main(verbosity=2)
