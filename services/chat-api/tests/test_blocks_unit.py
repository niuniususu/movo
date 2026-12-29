"""Unit tests for the MOVO business block protocol backend.

Pure stdlib unittest. No Mongo / FastAPI needed: validation and directive
projection are pure functions, and the persistence state machine runs against a
small in-memory fake collection (patched through `blocks._collection`).
"""
from __future__ import annotations

import asyncio
import copy
import re
import sys
import types
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

CHAT_API = Path(__file__).resolve().parents[1]
if str(CHAT_API) not in sys.path:
    sys.path.insert(0, str(CHAT_API))

from app.movo_ui import blocks, protocol  # noqa: E402
from app.movo_ui.protocol import UiContext  # noqa: E402
from app.enterprise_capabilities.blocks.service import ui_block  # noqa: E402

# pymongo is not needed for these tests; the storage functions import it lazily.
try:  # pragma: no cover - depends on the host environment
    import pymongo  # noqa: F401
except Exception:
    _fake_pymongo = types.ModuleType("pymongo")

    class _ReturnDocument:
        BEFORE = 0
        AFTER = 1

    _fake_pymongo.ReturnDocument = _ReturnDocument
    _fake_errors = types.ModuleType("pymongo.errors")

    class _DuplicateKeyError(Exception):
        pass

    _fake_errors.DuplicateKeyError = _DuplicateKeyError
    _fake_pymongo.errors = _fake_errors
    sys.modules["pymongo"] = _fake_pymongo
    sys.modules["pymongo.errors"] = _fake_errors

SPECS_TS = CHAT_API.parents[1] / "apps" / "user-web" / "src" / "blocks" / "specs.ts"
TS_SPEC_RE = re.compile(
    r"^\s*\{ type: '([^']+)', family: '([^']+)', name: '([^']+)', summary: '([^']+)', states: (BASICS|\[[^\]]*\])(?:, retired: true)? \},?\s*$",
    re.MULTILINE,
)


def _base(**overrides):
    raw = {"id": "blk_test_1", "type": "metrics", "payload": {"items": [{"label": "A", "value": 1}]}}
    raw.update(overrides)
    return raw


class BlockSpecTests(unittest.TestCase):
    def test_whitelist_counts(self):
        self.assertEqual(len(blocks.BLOCK_SPECS), 52)
        self.assertEqual(len(blocks.BLOCK_TYPES), 52)
        counts = {}
        for spec in blocks.BLOCK_SPECS:
            counts[spec["family"]] = counts.get(spec["family"], 0) + 1
        self.assertEqual(counts, {"content": 15, "interaction": 10, "task": 7, "artifact": 6, "action": 6, "system": 8})
        self.assertEqual(set(blocks.DEFAULT_STATES), set(blocks.BLOCK_TYPES))
        for spec in blocks.BLOCK_SPECS:
            self.assertIn(blocks.DEFAULT_STATES[spec["type"]], spec["states"])
            self.assertTrue(set(spec["states"]) <= set(blocks.BLOCK_STATES), spec["type"])

    def test_catalog_shape(self):
        catalog = blocks.block_catalog()
        self.assertEqual(len(catalog), 52)
        self.assertEqual(set(catalog[0]), {"type", "family", "name", "summary", "states"})
        self.assertIsInstance(catalog[0]["states"], list)

    def test_specs_match_frontend_specs_ts(self):
        if not SPECS_TS.exists():
            self.skipTest("frontend specs.ts not present in this checkout")
        text = SPECS_TS.read_text(encoding="utf-8")
        start = text.index("export const BLOCK_SPECS")
        end = text.index("const SPEC_MAP")
        parsed = []
        for match in TS_SPEC_RE.finditer(text[start:end]):
            block_type, family, name, summary, states_raw = match.groups()
            if states_raw == "BASICS":
                states = ["pending", "running", "done", "failed"]
            else:
                states = re.findall(r"'([^']+)'", states_raw)
            parsed.append({"type": block_type, "family": family, "name": name, "summary": summary, "states": states})
        self.assertEqual(len(parsed), 52, "could not parse all specs.ts entries")
        backend = blocks.block_catalog()
        self.assertEqual(parsed, backend)

    def test_shared_vocab_matches_frontend_validate_ts(self):
        validate_ts = SPECS_TS.with_name("validate.ts")
        if not validate_ts.exists():
            self.skipTest("frontend validate.ts not present")
        text = validate_ts.read_text(encoding="utf-8")
        block = text[text.index("export const BLOCK_STATES"):text.index("export const BLOCK_ACTION_KINDS")]
        states = re.findall(r"'([a-z]+)'", block)
        self.assertEqual(states, list(blocks.BLOCK_STATES))
        self.assertEqual(blocks.BLOCK_ACTION_KINDS, ("send_prompt", "open_artifact", "open_url", "open_panel", "copy", "export_artifact", "dismiss", "component_event"))
        self.assertEqual(blocks.BLOCK_TONES, ("neutral", "info", "positive", "warning", "critical"))


class BlockValidationTests(unittest.TestCase):
    def test_every_type_valid_with_defaults(self):
        for index, spec in enumerate(blocks.BLOCK_SPECS):
            raw = {"id": f"blk_ok_{index}", "type": spec["type"], "payload": {}}
            out = blocks.validate_block(raw)
            self.assertEqual(set(out), {"v", "id", "type", "family", "meta", "state", "payload", "actions"})
            self.assertEqual(out["v"], 1)
            self.assertEqual(out["family"], spec["family"])
            self.assertEqual(out["state"], blocks.DEFAULT_STATES[spec["type"]])
            self.assertIn(out["state"], spec["states"])
            self.assertEqual(out["meta"], {})
            self.assertEqual(out["actions"], [])

    def test_full_valid_envelope_normalized(self):
        raw = {
            "v": 1,
            "id": "blk_case_42",
            "type": "task",
            "family": "task",
            "meta": {"title": " 市场洞察报告 ", "subtitle": "数据截至 2026-12-27", "icon": "chart", "tone": "info"},
            "state": "running",
            "payload": {"percent": 47, "stage": "撰写第 4 节", "sections": [{"id": "s1", "title": "执行摘要", "status": "done"}]},
            "actions": [
                {"key": "open", "label": "打开文档", "style": "primary", "kind": "open_artifact", "artifactId": "art_x", "version": 2},
                {"key": "say", "label": "继续", "kind": "send_prompt", "prompt": "继续写"},
            ],
            "seq": 99, "version": 7, "createdAt": "ignored",
        }
        out = blocks.validate_block(raw)
        self.assertEqual(out["meta"]["title"], "市场洞察报告")
        self.assertEqual(out["actions"][0]["style"], "primary")
        self.assertEqual(out["actions"][1]["style"], "default")
        self.assertEqual(set(out["actions"][0]), {"key", "label", "style", "kind", "artifactId", "version"})
        self.assertNotIn("seq", out)

    def test_valid_boundary_ids(self):
        self.assertEqual(blocks.validate_block(_base(id="abc"))["id"], "abc")
        self.assertEqual(blocks.validate_block(_base(id="A" * 64))["id"], "A" * 64)

    def test_invalid_ids(self):
        for bad in ("ab", "A" * 65, "bad id", "bad/id", "bad.id", "中文id", "", 123, None):
            with self.subTest(bad=bad):
                with self.assertRaises(blocks.BlockValidationError) as ctx:
                    blocks.validate_block(_base(id=bad))
                self.assertEqual(ctx.exception.code, "invalid_block_id")

    def test_invalid_type_and_version(self):
        for bad in ("unknown", "", None, 12, "Metrics"):
            with self.subTest(type=bad):
                with self.assertRaises(blocks.BlockValidationError):
                    blocks.validate_block(_base(type=bad))
        for bad in (2, 0, True, "1"):
            with self.assertRaises(blocks.BlockValidationError):
                blocks.validate_block(_base(v=bad))

    def test_family_must_match_type(self):
        self.assertEqual(blocks.validate_block(_base(family="content"))["family"], "content")
        for bad in ("task", "nope", 1):
            with self.subTest(family=bad):
                with self.assertRaises(blocks.BlockValidationError) as ctx:
                    blocks.validate_block(_base(family=bad))
                self.assertEqual(ctx.exception.code, "invalid_block_family")

    def test_state_rules(self):
        # shared state but not allowed for this type
        with self.assertRaises(blocks.BlockValidationError) as ctx:
            blocks.validate_block(_base(type="metrics", state="submitted"))
        self.assertEqual(ctx.exception.code, "invalid_state")
        with self.assertRaises(blocks.BlockValidationError):
            blocks.validate_block(_base(type="confirm", state="running"))
        # not in shared vocabulary
        with self.assertRaises(blocks.BlockValidationError):
            blocks.validate_block(_base(type="metrics", state="bogus"))
        with self.assertRaises(blocks.BlockValidationError):
            blocks.validate_block(_base(type="metrics", state=""))
        # allowed
        self.assertEqual(blocks.validate_block(_base(type="confirm", state="expired"))["state"], "expired")
        self.assertEqual(blocks.validate_block(_base(type="metrics", state="running"))["state"], "running")

    def test_meta_rules(self):
        self.assertEqual(blocks.validate_block(_base(meta=None))["meta"], {})
        self.assertEqual(blocks.validate_block(_base(meta={"title": "", "tone": "warning"}))["meta"], {"tone": "warning"})
        for bad in (
            {"title": "x" * 201},
            {"subtitle": "x" * 401},
            {"icon": "x" * 65},
            {"tone": "bad"},
            {"extra": "nope"},
            {"title": 5},
            "not-an-object",
        ):
            with self.subTest(meta=bad):
                with self.assertRaises(blocks.BlockValidationError) as ctx:
                    blocks.validate_block(_base(meta=bad))
                self.assertEqual(ctx.exception.code, "invalid_meta")

    def test_payload_rules(self):
        for bad in (None, [], "text", 3, True):
            with self.assertRaises(blocks.BlockValidationError) as ctx:
                blocks.validate_block({"id": "blk_p_1", "type": "markdown", "payload": bad})
            self.assertEqual(ctx.exception.code, "invalid_payload")
        # > 200000 compact JSON chars
        with self.assertRaises(blocks.BlockValidationError) as ctx:
            blocks.validate_block({"id": "blk_p_2", "type": "markdown", "payload": {"text": "x" * 200000}})
        self.assertEqual(ctx.exception.code, "payload_too_large")
        # non-JSON values
        for bad in ({"x": float("nan")}, {"x": {1: "a"}}, {"x": object()}, {"x": {1, 2, 3}}):
            with self.assertRaises(blocks.BlockValidationError):
                blocks.validate_block({"id": "blk_p_3", "type": "markdown", "payload": bad})
        # nesting depth / array length / object key limits
        deep = current = {}
        for _ in range(blocks.MAX_JSON_DEPTH + 2):
            current["x"] = {}
            current = current["x"]
        with self.assertRaises(blocks.BlockValidationError):
            blocks.validate_block({"id": "blk_p_4", "type": "markdown", "payload": deep})
        with self.assertRaises(blocks.BlockValidationError):
            blocks.validate_block({"id": "blk_p_5", "type": "table", "payload": {"rows": [[1]] * (blocks.MAX_ARRAY_ITEMS + 1)}})
        with self.assertRaises(blocks.BlockValidationError):
            blocks.validate_block({"id": "blk_p_6", "type": "markdown", "payload": {f"k{i}": i for i in range(blocks.MAX_OBJECT_KEYS + 1)}})
        # payload is deep-copied / normalized JSON
        raw_payload = {"items": [{"label": "A", "value": 1}]}
        out = blocks.validate_block(_base(payload=raw_payload))
        self.assertEqual(out["payload"], raw_payload)
        self.assertIsNot(out["payload"], raw_payload)

    def test_action_valid_kinds(self):
        actions = [
            {"key": "a1", "label": "发送", "kind": "send_prompt", "prompt": "继续"},
            {"key": "a2", "label": "打开", "kind": "open_artifact", "artifactId": "art_1", "format": "html", "version": 2},
            {"key": "a3", "label": "导出", "kind": "export_artifact", "artifactId": "art_1", "format": "PDF"},
            {"key": "a4", "label": "外链", "kind": "open_url", "url": "https://example.com/a?b=1"},
            {"key": "a5", "label": "复制", "kind": "copy", "text": "hello"},
            {"key": "a6", "label": "面板", "kind": "open_panel", "panel": {"kind": "form", "title": "补充", "payload": {"fields": []}}},
            {"key": "a7", "label": "关闭", "kind": "dismiss"},
        ]
        out = blocks.validate_block(_base(actions=actions))
        self.assertEqual(len(out["actions"]), 7)
        self.assertEqual(out["actions"][2]["format"], "pdf")
        self.assertEqual(out["actions"][5]["panel"], {"kind": "form", "title": "补充", "payload": {"fields": []}})

    def test_actions_limits_and_shape(self):
        with self.assertRaises(blocks.BlockValidationError) as ctx:
            blocks.validate_block(_base(actions="nope"))
        self.assertEqual(ctx.exception.code, "invalid_actions")
        many = [{"key": f"k{i}", "label": "x", "kind": "dismiss"} for i in range(9)]
        with self.assertRaises(blocks.BlockValidationError):
            blocks.validate_block(_base(actions=many))
        self.assertEqual(len(blocks.validate_block(_base(actions=many[:8]))["actions"]), 8)
        for bad in ("not-a-dict", {}, {"key": "k", "label": "x", "kind": "send_prompt"}):
            with self.assertRaises(blocks.BlockValidationError):
                blocks.validate_block(_base(actions=[bad]))
        # duplicate keys
        dup = [{"key": "k", "label": "a", "kind": "dismiss"}, {"key": "k", "label": "b", "kind": "dismiss"}]
        with self.assertRaises(blocks.BlockValidationError):
            blocks.validate_block(_base(actions=dup))

    def test_action_field_validation(self):
        cases = [
            {"key": "", "label": "x", "kind": "dismiss"},
            {"key": "k", "label": "", "kind": "dismiss"},
            {"key": "k", "label": "x" * 61, "kind": "dismiss"},
            {"key": "k", "label": "x", "kind": "dismiss", "style": "ghost"},
            {"key": "k", "label": "x", "kind": "run_js"},
            {"key": "k", "label": "x", "kind": "send_prompt"},
            {"key": "k", "label": "x", "kind": "send_prompt", "prompt": "   "},
            {"key": "k", "label": "x", "kind": "open_artifact"},
            {"key": "k", "label": "x", "kind": "export_artifact", "artifactId": "art_1"},
            {"key": "k", "label": "x", "kind": "copy"},
            {"key": "k", "label": "x", "kind": "copy", "text": ""},
            {"key": "k", "label": "x", "kind": "open_artifact", "artifactId": "art_1", "version": 0},
            {"key": "k", "label": "x", "kind": "open_artifact", "artifactId": "art_1", "version": True},
            {"key": "k", "label": "x", "kind": "open_panel"},
            {"key": "k", "label": "x", "kind": "open_panel", "panel": {"kind": "dialog", "payload": {}}},
            {"key": "k", "label": "x", "kind": "open_panel", "panel": {"kind": "form", "payload": []}},
            {"key": "k", "label": "x", "kind": "open_panel", "panel": {"kind": "form"}},
        ]
        for action in cases:
            with self.subTest(action=action):
                with self.assertRaises(blocks.BlockValidationError):
                    blocks.validate_block(_base(actions=[action]))

    def test_open_url_rejects_unsafe_schemes(self):
        for url in (
            "javascript:alert(1)",
            "JavaScript:alert(1)",
            "data:text/html,<script>alert(1)</script>",
            "data:image/png;base64,AAAA",
            "vbscript:msgbox(1)",
            "file:///etc/passwd",
            "ftp://example.com/file",
            "//example.com/path",
            "/relative/path",
            "http://",
            "http://exa mple.com",
            "https://example.com/" + "a" * 2000,
            "",
            None,
            123,
        ):
            with self.subTest(url=url):
                with self.assertRaises(blocks.BlockValidationError) as ctx:
                    blocks.validate_block(_base(actions=[{"key": "u", "label": "打开", "kind": "open_url", "url": url}]))
                self.assertIn(ctx.exception.code, ("invalid_action_url", "invalid_action"))

    def test_validate_does_not_mutate_input(self):
        raw = _base(meta={"title": " t "}, actions=[{"key": "k", "label": "l", "kind": "dismiss"}])
        snapshot = copy.deepcopy(raw)
        blocks.validate_block(raw)
        self.assertEqual(raw, snapshot)


class FakeDuplicateKeyError(Exception):
    pass


def _matches(doc, query):
    for key, value in query.items():
        if doc.get(key) != value:
            return False
    return True


def _apply_update(doc, update):
    for key, value in (update.get("$setOnInsert") or {}).items():
        doc.setdefault(key, copy.deepcopy(value))
    for key, value in (update.get("$set") or {}).items():
        doc[key] = copy.deepcopy(value)
    for key in (update.get("$unset") or {}).keys():
        doc.pop(key, None)
    for key, value in (update.get("$inc") or {}).items():
        doc[key] = int(doc.get(key) or 0) + value
    for key, value in (update.get("$push") or {}).items():
        items = doc.setdefault(key, [])
        if isinstance(value, dict) and "$each" in value:
            items.extend(copy.deepcopy(value["$each"]))
            if "$slice" in value:
                n = int(value["$slice"])
                doc[key] = items[n:] if n < 0 else items[:n]
        else:
            items.append(copy.deepcopy(value))


class FakeCursor:
    def __init__(self, docs):
        self._docs = docs

    def sort(self, *args, **kwargs):
        return self

    def limit(self, count):
        self._docs = self._docs[:count]
        return self

    async def to_list(self, length=None):
        rows = self._docs if length is None else self._docs[:length]
        return [copy.deepcopy(doc) for doc in rows]


class FakeCollection:
    def __init__(self):
        self.docs = {}

    async def find_one(self, query, *args, **kwargs):
        for doc in self.docs.values():
            if _matches(doc, query):
                return copy.deepcopy(doc)
        return None

    async def find_one_and_update(self, query, update, upsert=False, return_document=None):
        for doc in self.docs.values():
            if _matches(doc, query):
                _apply_update(doc, update)
                return copy.deepcopy(doc)
        if not upsert:
            return None
        new_doc = {}
        for key, value in query.items():
            if not isinstance(value, dict):
                new_doc[key] = copy.deepcopy(value)
        if new_doc.get("_id") in self.docs:
            raise FakeDuplicateKeyError("duplicate _id")
        _apply_update(new_doc, update)
        self.docs[new_doc["_id"]] = new_doc
        return copy.deepcopy(new_doc)

    async def find_one_and_delete(self, query):
        for key, doc in list(self.docs.items()):
            if _matches(doc, query):
                return copy.deepcopy(self.docs.pop(key))
        return None

    def find(self, query):
        return FakeCursor([copy.deepcopy(doc) for doc in self.docs.values() if _matches(doc, query)])


class BlockStorageTests(unittest.TestCase):
    def setUp(self):
        self.coll = FakeCollection()
        self._orig_collection = blocks._collection
        blocks._collection = lambda: self.coll

    def tearDown(self):
        blocks._collection = self._orig_collection

    def run_async(self, coro):
        return asyncio.run(coro)

    def _upsert(self, raw, **kwargs):
        params = dict(main_id="m1", user_id="u1", conversation_id="c1", message_id="msg1", action_id="act1", agent_key="agent-1")
        params.update(kwargs)
        return blocks.upsert_block(raw, **params)

    def _confirm(self, **overrides):
        raw = {
            "id": "blk_confirm_1",
            "type": "confirm",
            "meta": {"title": "确认提交"},
            "payload": {"message": "是否提交申请？"},
            "actions": [
                {"key": "confirm", "label": "确认", "style": "primary", "kind": "send_prompt", "prompt": "确认提交"},
                {"key": "cancel", "label": "取消", "kind": "dismiss"},
            ],
        }
        raw.update(overrides)
        return raw

    def test_upsert_increments_and_preserves_created_at(self):
        async def scenario():
            first = await self._upsert(self._confirm(state="pending"))
            self.assertEqual(first["id"], "blk_confirm_1")
            self.assertEqual(first["seq"], 1)
            self.assertEqual(first["version"], 1)
            self.assertEqual(first["state"], "pending")
            self.assertEqual(first["conversationId"], "c1")
            self.assertEqual(first["createdAt"], first["updatedAt"])
            self.assertNotIn("main_id", first)
            self.assertNotIn("response", first)
            doc = self.coll.docs["blk_confirm_1"]
            self.assertEqual(doc["main_id"], "m1")
            self.assertEqual(doc["user_id"], "u1")
            self.assertEqual(doc["conversationId"], "c1")
            self.assertEqual(doc["session_id"], "c1")
            self.assertEqual(doc["agent_key"], "agent-1")
            self.assertEqual(doc["run"]["actionId"], "act1")
            self.assertEqual(doc["run"]["messageId"], "msg1")
            self.assertEqual(doc["run"]["agentKey"], "agent-1")
            self.assertEqual(doc["seq"], 1)
            self.assertEqual(doc["version"], 1)
            self.assertEqual([e["type"] for e in doc["events"]], ["upsert"])
            created = doc["created_at"]

            second = await self._upsert(
                self._confirm(state="failed", payload={"message": "已确认"}, meta={"title": "已确认"}, actions=[])
            )
            self.assertEqual(second["seq"], 2)
            self.assertEqual(second["version"], 2)
            self.assertEqual(second["state"], "failed")
            self.assertEqual(second["payload"], {"message": "已确认"})
            self.assertEqual(second["meta"], {"title": "已确认"})
            self.assertEqual(second["actions"], [])
            self.assertEqual(second["createdAt"], first["createdAt"])
            self.assertEqual(self.coll.docs["blk_confirm_1"]["created_at"], created)
            self.assertEqual([e["type"] for e in self.coll.docs["blk_confirm_1"]["events"]], ["upsert", "upsert"])

        self.run_async(scenario())

    def test_new_writes_to_retired_artifact_blocks_are_rejected(self):
        async def scenario():
            for block_type in ("artifact", "file", "deliverables", "artifact-editor", "comments", "versions", "revision-request", "export-menu"):
                with self.subTest(block_type=block_type):
                    with self.assertRaises(blocks.BlockError) as raised:
                        await self._upsert({"id": f"blk_retired_{block_type}", "type": block_type, "payload": {}})
                    self.assertEqual(raised.exception.code, "block_type_retired")
                    self.assertIn("artifact backbone", raised.exception.message)
            # A conversation that already has the legacy block can still be
            # replayed/updated; only creating a new one is refused.
            self.coll.docs["blk_legacy_artifact"] = {
                "_id": "blk_legacy_artifact", "type": "artifact", "family": "artifact",
                "main_id": "m1", "user_id": "u1", "conversationId": "c1",
                "state": "saved", "payload": {}, "meta": {}, "actions": [],
                "seq": 1, "version": 1, "events": [], "created_at": datetime.now(timezone.utc),
            }
            saved = await self._upsert({"id": "blk_legacy_artifact", "type": "artifact", "payload": {}})
            self.assertEqual(saved["version"], 2)

        self.run_async(scenario())

    def test_upsert_validation_and_owner_conflict(self):
        async def scenario():
            with self.assertRaises(blocks.BlockValidationError):
                await self._upsert({"id": "blk_bad_1", "type": "nope", "payload": {}})
            await self._upsert(self._confirm())
            for kwargs in ({"user_id": "u2"}, {"main_id": "m2"}, {"conversation_id": "c2"}):
                with self.assertRaises(blocks.BlockError) as ctx:
                    await self._upsert(self._confirm(), **kwargs)
                self.assertEqual(ctx.exception.status_code, 409)
                self.assertEqual(ctx.exception.code, "block_id_conflict")
            self.assertEqual(len(self.coll.docs), 1)

        self.run_async(scenario())

    def test_submit_once_records_response(self):
        async def scenario():
            await self._upsert(self._confirm())
            submitted = await blocks.submit_action(
                "blk_confirm_1",
                {"actionKey": "confirm", "values": {"decision": "confirm", "reason": "同意"}, "prompt": "请提交"},
                main_id="m1",
                user_id="u1",
                now=datetime(2026, 12, 27, 8, 0, 0, tzinfo=timezone.utc),
            )
            self.assertEqual(submitted["state"], "submitted")
            self.assertEqual(submitted["seq"], 2)
            self.assertEqual(submitted["version"], 2)
            self.assertEqual(submitted["response"]["actionKey"], "confirm")
            self.assertEqual(submitted["response"]["values"], {"decision": "confirm", "reason": "同意"})
            self.assertEqual(submitted["response"]["submittedAt"], "2026-12-27T08:00:00+00:00")
            self.assertEqual(set(submitted["response"]), {"actionKey", "values", "submittedAt"})
            doc = self.coll.docs["blk_confirm_1"]
            self.assertEqual(doc["state"], "submitted")
            self.assertEqual(doc["events"][-1]["type"], "submitted")
            self.assertEqual(doc["events"][-1]["actionKey"], "confirm")
            self.assertEqual(doc["events"][-1]["prompt"], "请提交")

            with self.assertRaises(blocks.BlockError) as ctx:
                await blocks.submit_action("blk_confirm_1", {"actionKey": "confirm"}, main_id="m1", user_id="u1")
            self.assertEqual(ctx.exception.status_code, 409)
            self.assertEqual(ctx.exception.code, "block_already_submitted")
            self.assertEqual(self.coll.docs["blk_confirm_1"]["seq"], 2)

            # a submitted interaction block cannot be reset to pending by a later upsert
            with self.assertRaises(blocks.BlockError) as ctx:
                await self._upsert(self._confirm(state="pending"))
            self.assertEqual(ctx.exception.status_code, 409)
            self.assertEqual(ctx.exception.code, "block_already_submitted")

        self.run_async(scenario())

    def test_submit_rejects_wrong_key_and_non_pending(self):
        async def scenario():
            await self._upsert(self._confirm())
            with self.assertRaises(blocks.BlockError) as ctx:
                await blocks.submit_action("blk_confirm_1", {"actionKey": "other"}, main_id="m1", user_id="u1")
            self.assertEqual(ctx.exception.status_code, 400)
            self.assertEqual(ctx.exception.code, "invalid_action_key")
            with self.assertRaises(blocks.BlockError) as ctx:
                await blocks.submit_action("blk_confirm_1", {"actionKey": "confirm", "values": []}, main_id="m1", user_id="u1")
            self.assertEqual(ctx.exception.code, "invalid_action")
            with self.assertRaises(blocks.BlockError) as ctx:
                await blocks.submit_action("blk_confirm_1", {"actionKey": "confirm"}, main_id="m1", user_id="u2")
            self.assertEqual(ctx.exception.status_code, 404)

            await self._upsert(self._confirm(id="blk_confirm_2", state="expired"))
            with self.assertRaises(blocks.BlockError) as ctx:
                await blocks.submit_action("blk_confirm_2", {"actionKey": "confirm"}, main_id="m1", user_id="u1")
            self.assertEqual(ctx.exception.status_code, 409)
            self.assertEqual(ctx.exception.code, "block_expired")

            await self._upsert({"id": "blk_metrics_1", "type": "metrics", "state": "pending", "payload": {"items": []}})
            with self.assertRaises(blocks.BlockError) as ctx:
                await blocks.submit_action("blk_metrics_1", {"actionKey": "confirm"}, main_id="m1", user_id="u1")
            self.assertEqual(ctx.exception.status_code, 409)
            self.assertEqual(ctx.exception.code, "block_not_interactive")

        self.run_async(scenario())

    def test_default_action_keys_when_actions_empty(self):
        async def scenario():
            await self._upsert({"id": "blk_choice_1", "type": "choice", "payload": {"question": "选哪个？", "options": []}})
            with self.assertRaises(blocks.BlockError) as ctx:
                await blocks.submit_action("blk_choice_1", {"actionKey": "not_a_default"}, main_id="m1", user_id="u1")
            self.assertEqual(ctx.exception.code, "invalid_action_key")
            submitted = await blocks.submit_action(
                "blk_choice_1", {"actionKey": "select", "values": {"selected": "a"}}, main_id="m1", user_id="u1"
            )
            self.assertEqual(submitted["state"], "submitted")
            self.assertEqual(submitted["response"]["actionKey"], "select")
            self.assertEqual(submitted["response"]["values"], {"selected": "a"})

        self.run_async(scenario())

    def test_list_visibility_and_remove(self):
        async def scenario():
            await self._upsert(self._confirm())
            await self._upsert({"id": "blk_other_1", "type": "markdown", "payload": {"text": "other"}}, user_id="u2")
            await self._upsert({"id": "blk_conv2_1", "type": "markdown", "payload": {"text": "c2"}}, conversation_id="c2")
            end_user = SimpleNamespace(kind="end_user", main_id="m1", user_id="u1")
            other_user = SimpleNamespace(kind="end_user", main_id="m1", user_id="u2")
            admin = SimpleNamespace(kind="admin_service", main_id="m1", user_id="")
            other_tenant = SimpleNamespace(kind="admin_service", main_id="m2", user_id="")

            rows = await blocks.list_blocks("c1", principal=end_user)
            self.assertEqual([row["id"] for row in rows], ["blk_confirm_1"])
            rows = await blocks.list_blocks("c1", principal=admin)
            self.assertEqual(sorted(row["id"] for row in rows), ["blk_confirm_1", "blk_other_1"])
            self.assertEqual(await blocks.list_blocks("c1", principal=other_tenant), [])
            self.assertEqual([row["id"] for row in await blocks.list_blocks("c1", principal=other_user)], ["blk_other_1"])
            self.assertEqual([row["id"] for row in await blocks.list_blocks("c2", principal=end_user)], ["blk_conv2_1"])

            doc = await blocks.get_block("blk_confirm_1")
            self.assertTrue(blocks.block_visible(doc, end_user))
            self.assertFalse(blocks.block_visible(doc, other_user))
            self.assertTrue(blocks.block_visible(doc, admin))
            self.assertFalse(blocks.block_visible(doc, other_tenant))
            self.assertIsNone(await blocks.get_block("bad id"))

            removed = await blocks.remove_block("blk_confirm_1", principal=other_user)
            self.assertIsNone(removed)
            self.assertIn("blk_confirm_1", self.coll.docs)
            removed = await blocks.remove_block("blk_confirm_1", principal=end_user)
            self.assertEqual(removed["id"], "blk_confirm_1")
            self.assertNotIn("blk_confirm_1", self.coll.docs)
            self.assertIsNone(await blocks.remove_block("blk_confirm_1", principal=end_user))

        self.run_async(scenario())

    def test_hidden_blocks_are_never_listed_or_visible(self):
        async def scenario():
            await self._upsert(self._confirm())
            self.coll.docs["blk_confirm_1"]["hidden"] = True
            end_user = SimpleNamespace(kind="end_user", main_id="m1", user_id="u1")
            admin = SimpleNamespace(kind="admin_service", main_id="m1", user_id="")
            self.assertEqual(await blocks.list_blocks("c1", principal=end_user), [])
            self.assertEqual(await blocks.list_blocks("c1", principal=admin), [])
            doc = await blocks.get_block("blk_confirm_1")
            self.assertFalse(blocks.block_visible(doc, end_user))
            self.assertFalse(blocks.block_visible(doc, admin))
            # The row itself is untouched: soft-retired, not deleted.
            self.assertIn("blk_confirm_1", self.coll.docs)

        self.run_async(scenario())


class BlockDirectiveTests(unittest.TestCase):
    def test_normalize_block_directive_projection(self):
        raw = {
            "v": 2,
            "type": "block",
            "blockId": "blk_case_42",
            "blockType": "task",
            "seq": 4,
            "state": "running",
            "version": 3,
            "payload": {"secret": "must not leak"},
            "actions": [{"key": "k", "label": "l", "kind": "dismiss"}],
        }
        out = protocol.normalize_directive(raw)
        self.assertEqual(out, {"v": 2, "type": "block", "blockId": "blk_case_42"})
        self.assertNotIn("payload", out)
        self.assertNotIn("actions", out)
        # the generic envelope title (when present) stays bounded; the handler
        # always replaces it with the stored block's meta.title
        titled = protocol.normalize_directive({"v": 2, "type": "block", "blockId": "abc", "title": "T" * 300})
        self.assertEqual(titled["blockId"], "abc")
        self.assertEqual(len(titled["title"]), 200)

    def test_normalize_rejects_bad_block_id(self):
        for bad in ("ab", "A" * 65, "bad id", "bad/id", "bad.id", "", None, 42):
            with self.subTest(blockId=bad):
                self.assertIsNone(protocol.normalize_directive({"v": 2, "type": "block", "blockId": bad}))
        self.assertEqual(
            protocol.normalize_directive({"v": 1, "type": "block", "blockId": "abc"}),
            {"v": 2, "type": "block", "blockId": "abc"},
        )

    def test_block_type_registered(self):
        self.assertIn("block", protocol.BUILTIN_UI_TYPES)
        self.assertTrue(protocol.TYPE_RE.match("block"))
        self.assertIsNotNone(protocol.get_ui_handler("block"))
        self.assertIn("block", protocol.list_ui_types())
        self.assertIn("block", protocol.protocol_info()["types"])

    def test_public_directive_drops_payload(self):
        public = protocol.public_directive({
            "v": 2, "type": "block", "blockId": "blk_case_42", "blockType": "task",
            "seq": 4, "state": "running", "version": 3, "title": "T",
            "payload": {"html": "<script>x</script>"},
        })
        self.assertNotIn("payload", public)
        self.assertEqual(public["blockId"], "blk_case_42")
        self.assertEqual(public["seq"], 4)
        self.assertIn("payload", protocol._PUBLIC_DROP_KEYS)

    def test_handler_projects_from_store_without_payload(self):
        doc = {
            "_id": "blk_case_42", "main_id": "m1", "user_id": "u1", "conversationId": "c1",
            "type": "task", "family": "task", "state": "running", "seq": 4, "version": 3,
            "meta": {"title": "市场洞察报告", "subtitle": "s", "icon": "chart", "tone": "info"},
            "payload": {"percent": 47, "html": "<b>secret</b>"},
            "actions": [{"key": "k", "label": "l", "kind": "dismiss"}],
            "response": {"actionKey": "x"},
        }
        ctx = UiContext(main_id="m1", user_id="u1", session_id="c1", message_id="msg1", tool_call_id="call1", tool_name="ui_block")

        async def fake_get_block(block_id):
            return copy.deepcopy(doc) if block_id == "blk_case_42" else None

        async def scenario():
            with mock.patch.object(blocks, "get_block", side_effect=fake_get_block):
                handler = protocol.get_ui_handler("block")
                directive = protocol.normalize_directive({"v": 2, "type": "block", "blockId": "blk_case_42"})
                out = await handler(ctx, directive)
                self.assertEqual(out, {
                    "v": 2, "type": "block", "blockId": "blk_case_42", "blockType": "task",
                    "seq": 4, "state": "running", "version": 3, "title": "市场洞察报告",
                })
                self.assertNotIn("payload", out)
                self.assertNotIn("actions", out)
                self.assertNotIn("response", out)
                self.assertNotIn("html", str(out))

                # another end user cannot project this block
                other = UiContext(main_id="m1", user_id="u2", session_id="c1", message_id="m", tool_call_id="t", tool_name="ui_block")
                self.assertIsNone(await handler(other, directive))
                # another tenant cannot either
                other_tenant = UiContext(main_id="m2", user_id="u1", session_id="c1", message_id="m", tool_call_id="t", tool_name="ui_block")
                self.assertIsNone(await handler(other_tenant, directive))
                # missing block -> None
                missing = protocol.normalize_directive({"v": 2, "type": "block", "blockId": "blk_missing_1"})
                self.assertIsNone(await handler(ctx, missing))

        asyncio.run(scenario())


class UiBlockToolScopeTests(unittest.TestCase):
    """The model-facing ui_block tool must not leak or fail across conversations."""

    def setUp(self):
        self.coll = FakeCollection()
        self._orig_collection = blocks._collection
        blocks._collection = lambda: self.coll

    def tearDown(self):
        blocks._collection = self._orig_collection

    def _ctx(self, conversation_id: str, user_id: str = "u1"):
        return SimpleNamespace(
            tenant_id="m1",
            user_id=user_id,
            conversation_id=conversation_id,
            message_id=f"msg-{conversation_id}",
            action_id=f"act-{conversation_id}",
            turn_context={"agent_key": "travel-roadbook"},
        )

    def _raw(self, block_id: str, label: str = "A"):
        return {
            "id": block_id,
            "type": "metrics",
            "payload": {"items": [{"label": label, "value": 1}]},
        }

    def test_same_model_block_id_in_another_conversation_is_scoped(self):
        async def scenario():
            first = await ui_block({"block": self._raw("roadbook_config_7k2m", "old")}, self._ctx("c1", "u1"))
            self.assertTrue(first["success"])
            self.assertEqual(first["blockId"], "roadbook_config_7k2m")

            second = await ui_block({"block": self._raw("roadbook_config_7k2m", "new")}, self._ctx("c2", "u2"))
            self.assertTrue(second["success"])
            self.assertNotEqual(second["blockId"], first["blockId"])
            self.assertTrue(second["blockId"].startswith("roadbook_config_7k2m"))
            self.assertIn(second["blockId"], second["next"])
            self.assertEqual(self.coll.docs[second["blockId"]]["conversationId"], "c2")
            self.assertEqual(self.coll.docs[second["blockId"]]["user_id"], "u2")
            # The original conversation's block is untouched.
            self.assertEqual(self.coll.docs[first["blockId"]]["payload"]["items"][0]["label"], "old")
            self.assertEqual(self.coll.docs[first["blockId"]]["seq"], 1)

            # A retry using the original model-chosen id updates the scoped
            # block instead of creating another duplicate.
            third = await ui_block({"block": self._raw("roadbook_config_7k2m", "newer")}, self._ctx("c2", "u2"))
            self.assertTrue(third["success"])
            self.assertEqual(third["blockId"], second["blockId"])
            self.assertEqual(third["seq"], 2)
            self.assertEqual(self.coll.docs[second["blockId"]]["payload"]["items"][0]["label"], "newer")
            self.assertEqual(len(self.coll.docs), 2)

        asyncio.run(scenario())

    def test_flat_envelope_is_accepted(self):
        async def scenario():
            saved = await ui_block(
                {
                    "id": "roadbook_plan_flat",
                    "type": "metrics",
                    "meta": {"title": "平坦信封"},
                    "payload": {"items": [{"label": "A", "value": 1}]},
                },
                self._ctx("c1"),
            )
            self.assertTrue(saved["success"])
            self.assertEqual(saved["blockId"], "roadbook_plan_flat")
            self.assertEqual(self.coll.docs["roadbook_plan_flat"]["meta"]["title"], "平坦信封")

        asyncio.run(scenario())

    def test_remove_is_scoped_to_the_current_conversation(self):
        async def scenario():
            first = await ui_block({"block": self._raw("blk_shared_remove", "old")}, self._ctx("c1", "u1"))
            second = await ui_block({"block": self._raw("blk_shared_remove", "new")}, self._ctx("c2", "u1"))
            self.assertTrue(first["success"] and second["success"])
            self.assertNotEqual(first["blockId"], second["blockId"])

            # Removing by the original id in c2 must not delete c1's block.
            removed = await ui_block({"op": "remove", "blockId": "blk_shared_remove"}, self._ctx("c2", "u1"))
            self.assertTrue(removed["removed"])
            self.assertEqual(removed["blockId"], second["blockId"])
            self.assertIn(first["blockId"], self.coll.docs)
            self.assertNotIn(second["blockId"], self.coll.docs)

        asyncio.run(scenario())


class ChatEditResetTests(unittest.TestCase):
    """A conversational edit is a new draft: it resets a submitted block to pending."""

    def setUp(self):
        self.coll = FakeCollection()
        self._orig_collection = blocks._collection
        blocks._collection = lambda: self.coll

    def tearDown(self):
        blocks._collection = self._orig_collection

    def _drawer(self, block_id: str = "cfg_chat_1", state: str = "pending"):
        return {
            "id": block_id,
            "type": "config-drawer",
            "state": state,
            "meta": {"title": "设计需求确认"},
            "payload": {
                "entryLabel": "设计配置",
                "steps": [
                    {"id": "template", "kind": "template-gallery", "items": [
                        {"id": "tpl-a", "name": "A", "recommended": True},
                        {"id": "tpl-b", "name": "B", "recommended": False},
                    ]},
                    {"id": "config", "kind": "form", "fields": [
                        {"name": "title", "label": "主标题", "value": "旧标题"},
                        {"name": "subtitle", "label": "副标题", "value": "旧副标题"},
                    ]},
                ],
            },
        }

    def test_chat_edit_resets_submitted_block_to_pending_and_archives_response(self):
        async def scenario():
            await blocks.upsert_block(
                self._drawer(), main_id="m1", user_id="u1", conversation_id="c1",
                message_id="msg1", tool_call_id="t1", action_id="a1",
            )
            submitted = await blocks.submit_action(
                "cfg_chat_1",
                {"actionKey": "submit", "values": {"templateId": "tpl-a", "options": {}, "fields": {"title": "旧标题", "subtitle": "旧副标题"}}},
                main_id="m1", user_id="u1",
            )
            self.assertEqual(submitted["state"], "submitted")

            patched = await blocks.patch_block_from_chat(
                "cfg_chat_1",
                payload_patch={"steps": [
                    {"id": "template", "kind": "template-gallery", "items": [
                        {"id": "tpl-a", "name": "A", "recommended": False},
                        {"id": "tpl-b", "name": "B", "recommended": True},
                    ]},
                    {"id": "config", "kind": "form", "fields": [
                        {"name": "title", "label": "主标题", "value": "新标题"},
                        {"name": "subtitle", "label": "副标题", "value": "旧副标题"},
                    ]},
                ]},
                values_patch={"templateId": "tpl-b", "fields": {"title": "新标题"}},
                main_id="m1", user_id="u1", conversation_id="c1", note="用户改标题",
            )
            self.assertEqual(patched["state"], "pending")
            self.assertNotIn("response", patched)
            self.assertEqual(patched["draftValues"]["templateId"], "tpl-b")
            self.assertEqual(patched["draftValues"]["fields"]["title"], "新标题")
            self.assertEqual(patched["draftValues"]["fields"]["subtitle"], "旧副标题")
            stored = self.coll.docs["cfg_chat_1"]
            self.assertNotIn("response", stored)
            self.assertEqual(stored["previous_response"]["values"]["fields"]["title"], "旧标题")
            self.assertEqual(stored["events"][-1]["type"], "chat_edit")
            self.assertEqual(stored["events"][-1]["state"], "pending")
            self.assertEqual(patched["payload"]["steps"][1]["fields"][0]["value"], "新标题")
            self.assertEqual(patched["payload"]["steps"][0]["items"][1]["recommended"], True)
            self.assertGreater(patched["version"], submitted["version"])

            # Confirming again records the merged draft values as the new submission.
            reconfirmed = await blocks.record_chat_submission(
                "cfg_chat_1", patched["draftValues"], action_key="submit",
                main_id="m1", user_id="u1", conversation_id="c1", note="用户确认",
            )
            self.assertEqual(reconfirmed["state"], "submitted")
            self.assertEqual(reconfirmed["response"]["values"]["templateId"], "tpl-b")
            self.assertEqual(reconfirmed["response"]["values"]["fields"]["title"], "新标题")
            self.assertEqual(reconfirmed["response"]["via"], "chat")
            self.assertNotIn("draftValues", reconfirmed)
            self.assertNotIn("chat_values", self.coll.docs["cfg_chat_1"])

        asyncio.run(scenario())

    def test_card_resubmit_clears_pending_chat_draft(self):
        async def scenario():
            await blocks.upsert_block(
                self._drawer("cfg_chat_2"), main_id="m1", user_id="u1", conversation_id="c1",
                message_id="msg1", tool_call_id="t1", action_id="a1",
            )
            await blocks.patch_block_from_chat(
                "cfg_chat_2", values_patch={"fields": {"title": "草稿标题"}},
                main_id="m1", user_id="u1", conversation_id="c1",
            )
            self.assertIn("chat_values", self.coll.docs["cfg_chat_2"])
            submitted = await blocks.submit_action(
                "cfg_chat_2",
                {"actionKey": "submit", "values": {"templateId": "tpl-a", "options": {}, "fields": {"title": "卡片标题", "subtitle": "旧副标题"}}},
                main_id="m1", user_id="u1",
            )
            self.assertEqual(submitted["state"], "submitted")
            self.assertNotIn("chat_values", self.coll.docs["cfg_chat_2"])
            self.assertEqual(submitted["response"]["values"]["fields"]["title"], "卡片标题")

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
