"""Stale process blocks must not stay `running` forever (no pytest needed).

A progress block (image generation, roadbook task) is written non-terminal and
updated while work advances. If the server process dies or a request is
abandoned, the last write stays non-terminal; ``list_blocks`` reaps such rows
to `failed` once they have not advanced for STALE_PROCESS_AFTER_SECONDS.

Run inside the chat-api container:
    python tests/test_stale_process_reap.py
"""
import asyncio
import copy
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

_SERVICE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SERVICE_ROOT not in sys.path:
    sys.path.insert(0, _SERVICE_ROOT)

from app.movo_ui import blocks


def _matches(doc, query):
    for key, value in query.items():
        current = doc.get(key)
        if isinstance(value, dict):
            if "$in" in value and current not in value["$in"]:
                return False
            if "$lt" in value and not (current is not None and current < value["$lt"]):
                return False
        elif current != value:
            return False
    return True


class _Cursor:
    def __init__(self, docs):
        self._docs = docs

    def limit(self, count):
        self._docs = self._docs[:count]
        return self

    def sort(self, *args, **kwargs):
        return self

    async def to_list(self, length=None):
        rows = self._docs if length is None else self._docs[:length]
        return [copy.deepcopy(doc) for doc in rows]


class _Collection:
    def __init__(self, docs):
        self.docs = {doc["_id"]: copy.deepcopy(doc) for doc in docs}

    def find(self, query):
        return _Cursor([copy.deepcopy(doc) for doc in self.docs.values() if _matches(doc, query)])

    async def find_one_and_update(self, query, update, upsert=False, return_document=None):
        for doc in self.docs.values():
            if _matches(doc, query):
                for key, value in (update.get("$set") or {}).items():
                    doc[key] = copy.deepcopy(value)
                for key, value in (update.get("$inc") or {}).items():
                    doc[key] = int(doc.get(key) or 0) + value
                for key, value in (update.get("$push") or {}).items():
                    items = doc.setdefault(key, [])
                    if isinstance(value, dict) and "$each" in value:
                        items.extend(copy.deepcopy(value["$each"]))
                return copy.deepcopy(doc)
        return None


def _image_block(block_id, *, state="running", age_minutes=20, **extra):
    moment = datetime.now(timezone.utc) - timedelta(minutes=age_minutes)
    return {
        "_id": block_id,
        "type": "image",
        "family": "content",
        "state": state,
        "main_id": "m1",
        "user_id": "u1",
        "conversationId": "c1",
        "message_id": "msg-1",
        "meta": {"title": "社媒营销海报生成 · 小红书笔记封面", "subtitle": "正在调用图像模型绘制，进度将实时刷新"},
        "payload": {"generation": {"percent": 12, "stage": "图像模型生成中"}, "images": []},
        "actions": [],
        "seq": 2,
        "version": 2,
        "created_at": moment,
        "updated_at": moment,
        "events": [],
        **extra,
    }


class ReapStaleProcessBlocksTests(unittest.IsolatedAsyncioTestCase):
    def _patch(self, docs):
        self._orig = blocks._collection
        self.coll = _Collection(docs)
        blocks._collection = lambda: self.coll

    def tearDown(self):
        if hasattr(self, "_orig"):
            blocks._collection = self._orig

    async def test_stale_running_image_block_is_flipped_to_failed_when_listed(self):
        self._patch([_image_block("img_stale")])
        rows = await blocks.list_blocks("c1", main_id="m1", user_id="u1")
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["state"], "failed")
        self.assertIn("中断", row["payload"]["error"])
        self.assertIn("中断", row["meta"]["subtitle"])
        self.assertEqual(row["version"], 3)
        self.assertEqual(row["seq"], 3)

    async def test_fresh_running_block_is_left_running(self):
        self._patch([_image_block("img_fresh", age_minutes=0)])
        rows = await blocks.list_blocks("c1", main_id="m1", user_id="u1")
        self.assertEqual(rows[0]["state"], "running")
        self.assertEqual(rows[0]["version"], 2)
        self.assertNotIn("error", rows[0]["payload"])

    async def test_terminal_blocks_and_other_conversations_are_untouched(self):
        self._patch([
            _image_block("img_done", state="done", age_minutes=60),
            _image_block("img_other_conv", conversationId="c2"),
        ])
        rows = await blocks.list_blocks("c1", main_id="m1", user_id="u1")
        self.assertEqual([row["id"] for row in rows], ["img_done"])
        self.assertEqual(rows[0]["state"], "done")
        self.assertEqual(rows[0]["version"], 2)

    async def test_task_block_progress_is_reaped_too(self):
        moment = datetime.now(timezone.utc) - timedelta(minutes=30)
        self._patch([{
            "_id": "roadbook_task_abc", "type": "task", "family": "task", "state": "running",
            "main_id": "m1", "user_id": "u1", "conversationId": "c1", "message_id": "msg-1",
            "meta": {"title": "正在生成路书", "subtitle": "云南 5 天"}, "payload": {"percent": 65},
            "actions": [], "seq": 7, "version": 7, "created_at": moment, "updated_at": moment, "events": [],
        }])
        rows = await blocks.list_blocks("c1", main_id="m1", user_id="u1")
        self.assertEqual(rows[0]["state"], "failed")
        self.assertIn("中断", rows[0]["meta"]["subtitle"])


if __name__ == "__main__":
    unittest.main()
