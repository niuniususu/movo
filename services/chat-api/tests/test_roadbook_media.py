"""Unit tests for the asynchronous roadbook illustration fill (media.py).

Run inside the chat-api container (httpx + app dependencies available):
    python tests/test_roadbook_media.py

All network, storage, model and artifact calls are faked here; the real
Bing/Baidu/360 + uploader + image model checks are done separately by the
verification script.
"""
import asyncio
import hashlib
import html
import json
import os
import sys
import unittest
from unittest.mock import AsyncMock, patch

_SERVICE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SERVICE_ROOT not in sys.path:
    sys.path.insert(0, _SERVICE_ROOT)

from app.enterprise_capabilities.roadbook import media


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------

class FakeResponse:
    def __init__(self, status_code=200, payload=None, text=None):
        self.status_code = status_code
        self._payload = payload
        self.text = text if text is not None else json.dumps(payload if payload is not None else {}, ensure_ascii=False)
        self.headers = {}

    def json(self):
        if self._payload is None:
            raise ValueError("no json payload")
        return json.loads(json.dumps(self._payload))


class FakeAsyncClient:
    def __init__(self, handler=None, stream_handler=None, **kwargs):
        self.handler = handler
        self.stream_handler = stream_handler
        self.kwargs = kwargs
        self.gets = []
        self.streams = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def get(self, url, params=None, headers=None):
        self.gets.append({"url": url, "params": dict(params or {}), "headers": dict(headers or {})})
        result = self.handler(url, dict(params or {})) if self.handler else FakeResponse(404)
        if isinstance(result, BaseException):
            raise result
        return result

    def stream(self, method, url):
        self.streams.append((method, url))
        result = self.stream_handler(url) if self.stream_handler else None
        if isinstance(result, BaseException):
            raise result
        return result


class FakeStreamResponse:
    def __init__(self, status_code=200, headers=None, chunks=None):
        self.status_code = status_code
        self.headers = headers or {}
        self._chunks = chunks or []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def aiter_bytes(self):
        for chunk in self._chunks:
            yield chunk


class FakeUploader:
    instances = []

    def __init__(self):
        self.uploads = []
        self.signs = []
        FakeUploader.instances.append(self)

    def upload_bytes_with_path(self, content, user_id, file_name, content_type=None):
        self.uploads.append({"content": content, "user_id": user_id, "file_name": file_name, "content_type": content_type})
        return "http://internal-default-1h/" + file_name, "u/2026/01/01/" + file_name

    def sign_url(self, object_path, expires=None):
        self.signs.append({"object_path": object_path, "expires": expires})
        return "http://signed.example/" + object_path + "?expires=" + str(expires)


ART_DOC = {"_id": "art_0123456789abcdef", "main_id": "m1", "user_id": "u1", "session_id": "s1", "title": "云南 3 天路书", "current_version": 1}


class FakeCollection:
    def __init__(self, docs=None):
        self.docs = list(docs or [])
        self.find_one_calls = []

    async def find_one(self, query, sort=None):
        self.find_one_calls.append({"query": dict(query), "sort": sort})
        for doc in self.docs:
            if all(doc.get(key) == value for key, value in query.items()):
                return doc
        return None


class FakeDB:
    def __init__(self, collection):
        self.collection = collection

    def __getitem__(self, name):
        assert name == "movo_artifacts", name
        return self.collection


JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01" + b"x" * 32
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
WEBP = b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"\x00" * 24
GIF = b"GIF89a" + b"\x00" * 32


def sample_data():
    return {
        "destination": "云南",
        "title": "云南 3 天路书",
        "tripDays": [
            {"day": 1, "city": "丽江", "items": [
                {"time": "下午", "title": "丽江古城", "detail": "四方街与木府", "kind": "spot"},
                {"title": "", "kind": "food"},
                {"title": "前往丽江", "detail": "高铁", "kind": "traffic"},
                {"title": "腊排骨火锅", "detail": "本地锅物", "kind": "food", "imageQuery": "丽江腊排骨火锅"},
                {"title": "古城客栈", "detail": "纳西院落", "kind": "stay"},
            ]},
            {"day": 2, "city": "大理", "items": [
                {"title": "洱海骑行", "kind": "spot"},
                {"title": "白族三道茶表演", "kind": "show"},
                {"title": "海景酒店", "kind": "stay", "imageQuery": "   "},
            ]},
        ],
    }


def bing_html(entries):
    parts = []
    for entry in entries:
        raw = html.escape(json.dumps(entry, ensure_ascii=False), quote=True)
        parts.append('<a class="iusc" m="' + raw + '"></a>')
    return "<html><body>" + "".join(parts) + "</body></html>"


# ---------------------------------------------------------------------------
# 1. select_image_slots
# ---------------------------------------------------------------------------

class SelectSlotsTests(unittest.TestCase):
    def test_round_robin_and_slot_ids(self):
        data = sample_data()
        picked = media.select_image_slots(data, 4)
        self.assertEqual([item["slot"] for item in picked], ["d1-i0", "d1-i3", "d1-i4", "d2-i1"])
        self.assertEqual([item["kind"] for item in picked], ["spot", "food", "stay", "show"])
        self.assertEqual(set(picked[0]), {"slot", "title", "kind", "city", "day", "detail", "query"})
        self.assertEqual(picked[0]["query"], "丽江古城 丽江")
        self.assertEqual(picked[0]["city"], "丽江")
        self.assertEqual(picked[0]["day"], 1)
        self.assertEqual(picked[0]["detail"], "四方街与木府")
        self.assertEqual(picked[1]["query"], "丽江腊排骨火锅")
        self.assertEqual(picked[3]["query"], "白族三道茶表演 大理")

        all_six = media.select_image_slots(data, 10)
        self.assertEqual([item["slot"] for item in all_six],
                         ["d1-i0", "d1-i3", "d1-i4", "d2-i0", "d2-i1", "d2-i2"])
        self.assertEqual(all_six[5]["query"], "海景酒店 大理")
        self.assertEqual(len({item["slot"] for item in all_six}), 6)
        self.assertNotIn("images", data)

    def test_limit_zero_negative_and_empty(self):
        self.assertEqual(media.select_image_slots(sample_data(), 0), [])
        self.assertEqual(media.select_image_slots(sample_data(), -3), [])
        self.assertEqual(media.select_image_slots({}, 6), [])
        self.assertEqual(media.select_image_slots({"tripDays": "x"}, 6), [])
        self.assertEqual(media.select_image_slots({"tripDays": [{"day": 1, "city": "x", "items": [
            {"title": "only traffic", "kind": "traffic"}, {"title": "   ", "kind": "spot"}]}]}, 6), [])

    def test_day_value_from_tripdays(self):
        data = {"tripDays": [{"day": 5, "city": "京都", "items": [
            {"title": "清水寺", "kind": "spot", "imageQuery": "京都 清水寺 红叶"},
        ]}]}
        picked = media.select_image_slots(data, 1)
        self.assertEqual(picked[0]["slot"], "d5-i0")
        self.assertEqual(picked[0]["day"], 5)
        self.assertEqual(picked[0]["query"], "京都 清水寺 红叶")


# ---------------------------------------------------------------------------
# 2. search_image_candidates
# ---------------------------------------------------------------------------

class SearchTests(unittest.IsolatedAsyncioTestCase):
    def _client(self, handler):
        return FakeAsyncClient(handler=handler)

    async def test_bing_first_and_parses_entities(self):
        entries = [
            {"murl": "https://img.example.com/a.jpg", "turl": "https://thumb.example.com/a.jpg",
             "purl": "https://page.example.com/a", "t": "丽江古城夜景 &amp; 灯火"},
            {"murl": "javascript:alert(1)", "turl": "data:image/png;base64,xx", "purl": "https://x", "t": "bad"},
            {"murl": "https://img.example.com/b.jpg", "purl": "ftp://bad", "t": "<em>丽江古城</em> 夜景"},
        ]
        def handler(url, params):
            self.assertIn("bing.com/images/search", url)
            self.assertEqual(params.get("q"), "丽江古城 夜景")
            return FakeResponse(200, text=bing_html(entries))
        with patch.object(media.httpx, "AsyncClient", side_effect=lambda **kw: FakeAsyncClient(handler=handler, **kw)):
            results = await media.search_image_candidates("丽江古城 夜景", limit=5)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]["imageUrl"], "https://img.example.com/a.jpg")
        self.assertEqual(results[0]["pageUrl"], "https://page.example.com/a")
        self.assertEqual(results[0]["source"], "bing")
        self.assertIn("丽江古城夜景", results[0]["title"])
        self.assertEqual(results[1]["imageUrl"], "https://img.example.com/b.jpg")
        self.assertEqual(results[1]["pageUrl"], "")
        self.assertEqual(results[1]["title"], "丽江古城 夜景")
        for item in results:
            self.assertEqual(set(item), {"imageUrl", "pageUrl", "title", "source"})

    async def test_falls_back_to_baidu_then_so(self):
        baidu_payload = {"data": [
            {"hoverURL": "https://img1.baidu.com/it/u=1", "fromPageTitleEnc": "丽江古城夜景 灯火",
             "fromURLHost": "example.com", "replaceUrl": "[{'ObjURL': 'https://src.example.com/page'}]"},
            {},
            {"thumbURL": "not-a-url", "fromPageTitleEnc": "bad"},
        ]}
        so_payload = {"list": [
            {"img": "None", "imgurl": "None", "thumb": "https://p0.qhimgs1.com/t1.jpg",
             "title": "丽江古城夜景 航拍", "link": "https://image.so.com/view?id=1"},
            {"img": "https://p2.qhimg.com/x.jpg", "title": "丽江古城夜景", "link": "https://image.so.com/view?id=2"},
        ]}
        def handler(url, params):
            if "bing.com" in url:
                return RuntimeError("bing blocked")
            if "baidu.com" in url:
                return FakeResponse(200, payload=baidu_payload)
            return FakeResponse(200, payload=so_payload)
        with patch.object(media.httpx, "AsyncClient", side_effect=lambda **kw: FakeAsyncClient(handler=handler, **kw)):
            results = await media.search_image_candidates("丽江古城 夜景", limit=3)
        self.assertEqual(len(results), 3)
        self.assertEqual(results[0]["source"], "baidu")
        self.assertEqual(results[0]["imageUrl"], "https://img1.baidu.com/it/u=1")
        self.assertEqual(results[0]["pageUrl"], "https://src.example.com/page")
        self.assertEqual(results[1]["source"], "so")
        self.assertEqual(results[1]["imageUrl"], "https://p0.qhimgs1.com/t1.jpg")
        self.assertEqual(results[1]["pageUrl"], "https://image.so.com/view?id=1")
        self.assertEqual(results[2]["imageUrl"], "https://p2.qhimg.com/x.jpg")

    async def test_never_raises_and_respects_limit(self):
        def handler(url, params):
            return RuntimeError("network down")
        with patch.object(media.httpx, "AsyncClient", side_effect=lambda **kw: FakeAsyncClient(handler=handler, **kw)):
            self.assertEqual(await media.search_image_candidates("x", limit=6), [])
        self.assertEqual(await media.search_image_candidates("   ", limit=6), [])
        self.assertEqual(await media.search_image_candidates("x", limit=0), [])
        entries = [{"murl": f"https://img.example.com/{i}.jpg", "purl": "https://p/", "t": f"丽江古城夜景 {i}"} for i in range(8)]
        def ok_handler(url, params):
            return FakeResponse(200, text=bing_html(entries))
        with patch.object(media.httpx, "AsyncClient", side_effect=lambda **kw: FakeAsyncClient(handler=ok_handler, **kw)):
            results = await media.search_image_candidates("丽江古城 夜景", limit=4)
        self.assertEqual(len(results), 4)


# ---------------------------------------------------------------------------
# 3. download_image
# ---------------------------------------------------------------------------

class DownloadTests(unittest.IsolatedAsyncioTestCase):
    def _run(self, status=200, headers=None, chunks=None):
        def stream_handler(url):
            return FakeStreamResponse(status_code=status, headers=headers or {}, chunks=chunks or [])
        return patch.object(media.httpx, "AsyncClient",
                            side_effect=lambda **kw: FakeAsyncClient(stream_handler=stream_handler, **kw))

    async def test_accepts_jpeg_png_webp_gif(self):
        for content_type, body, expected in [
            ("image/jpeg", JPEG, "image/jpeg"),
            ("image/png; charset=binary", PNG, "image/png"),
            ("image/webp", WEBP, "image/webp"),
            ("image/gif", GIF, "image/gif"),
        ]:
            with self._run(headers={"content-type": content_type}, chunks=[body[:4], body[4:]]):
                result = await media.download_image("https://img.example.com/a")
            self.assertIsNotNone(result, content_type)
            self.assertEqual(result[0], body)
            self.assertEqual(result[1], expected)

    async def test_rejects_non_image_content_type_and_bad_magic(self):
        with self._run(headers={"content-type": "image/svg+xml"}, chunks=[b"<svg></svg>"]):
            self.assertIsNone(await media.download_image("https://img.example.com/a.svg"))
        with self._run(headers={"content-type": "text/html"}, chunks=[b"<html></html>"]):
            self.assertIsNone(await media.download_image("https://img.example.com/a"))
        with self._run(headers={"content-type": "image/jpeg"}, chunks=[b"<html>not an image</html>"]):
            self.assertIsNone(await media.download_image("https://img.example.com/a"))
        with self._run(headers={"content-type": "image/png"}, chunks=[JPEG]):
            # both checks must pass; a mislabelled but real JPEG is stored as its detected type
            mislabelled = await media.download_image("https://img.example.com/a")
        self.assertIsNotNone(mislabelled)
        self.assertEqual(mislabelled[1], "image/jpeg")
        with self._run(status=404, headers={"content-type": "image/jpeg"}, chunks=[JPEG]):
            self.assertIsNone(await media.download_image("https://img.example.com/a"))

    async def test_rejects_oversize_and_bad_urls(self):
        with self._run(headers={"content-type": "image/jpeg", "content-length": str(media.MAX_IMAGE_BYTES + 1)}, chunks=[JPEG]):
            self.assertIsNone(await media.download_image("https://img.example.com/big.jpg"))
        big = JPEG + b"x" * (media.MAX_IMAGE_BYTES + 1)
        with self._run(headers={"content-type": "image/jpeg"}, chunks=[big]):
            self.assertIsNone(await media.download_image("https://img.example.com/big.jpg"))
        self.assertIsNone(await media.download_image(""))
        self.assertIsNone(await media.download_image("data:image/png;base64,xx"))
        self.assertIsNone(await media.download_image("file:///etc/passwd"))

    async def test_network_error_returns_none(self):
        def handler(url):
            return RuntimeError("boom")
        with patch.object(media.httpx, "AsyncClient",
                          side_effect=lambda **kw: FakeAsyncClient(stream_handler=handler, **kw)):
            self.assertIsNone(await media.download_image("https://img.example.com/a.jpg"))


# ---------------------------------------------------------------------------
# 4. store_web_image + generate_ai_image
# ---------------------------------------------------------------------------

class StoreWebTests(unittest.IsolatedAsyncioTestCase):
    async def test_store_given_candidate_signs_long_ttl(self):
        FakeUploader.instances.clear()
        with patch.object(media, "AliyunOSSUploader", FakeUploader), \
             patch.object(media, "download_image", AsyncMock(return_value=(JPEG, "image/jpeg"))) as dl:
            result = await media.store_web_image(
                {"imageUrl": "https://img.example.com/a.jpg?x=1", "pageUrl": "https://page.example.com/p", "title": "丽江古城夜景"},
                user_id="user1", query="丽江古城 夜景",
            )
        self.assertIsNotNone(result)
        digest = hashlib.sha1(JPEG).hexdigest()[:10]
        self.assertEqual(dl.await_args.args[0], "https://img.example.com/a.jpg?x=1")
        self.assertEqual(dl.await_args.kwargs.get("referer"), "https://page.example.com/p")
        up = FakeUploader.instances[-1]
        self.assertEqual(up.uploads[0]["file_name"], "roadbook_" + digest + ".jpg")
        self.assertEqual(up.uploads[0]["user_id"], "user1")
        self.assertEqual(up.uploads[0]["content_type"], "image/jpeg")
        self.assertEqual(up.signs[-1]["expires"], media.LONG_TTL)
        self.assertEqual(media.LONG_TTL, 90 * 24 * 3600)
        self.assertEqual(result["source"], "web")
        self.assertEqual(result["credit"], "网络检索配图 · 仅供参考")
        self.assertEqual(result["pageUrl"], "https://page.example.com/p")
        self.assertEqual(result["title"], "丽江古城夜景")
        self.assertEqual(result["query"], "丽江古城 夜景")
        self.assertEqual(result["objectPath"], "u/2026/01/01/roadbook_" + digest + ".jpg")
        self.assertIn("expires=" + str(media.LONG_TTL), result["url"])
        self.assertEqual(set(result), {"url", "objectPath", "source", "credit", "pageUrl", "title", "query"})

    async def test_search_tries_at_most_two_candidates(self):
        FakeUploader.instances.clear()
        cands = [
            {"imageUrl": "https://img.example.com/1.jpg", "pageUrl": "https://p/1", "title": "丽江古城夜景 1"},
            {"imageUrl": "https://img.example.com/2.jpg", "pageUrl": "https://p/2", "title": "丽江古城夜景 2"},
            {"imageUrl": "https://img.example.com/3.jpg", "pageUrl": "https://p/3", "title": "丽江古城夜景 3"},
        ]
        async def fake_download(url, *, referer="", timeout=12.0):
            if url.endswith("/2.jpg"):
                return PNG, "image/png"
            return None
        with patch.object(media, "AliyunOSSUploader", FakeUploader), \
             patch.object(media, "search_image_candidates", AsyncMock(return_value=cands)) as search, \
             patch.object(media, "download_image", side_effect=fake_download) as dl:
            result = await media.store_web_image(None, user_id="u", query="丽江古城 夜景")
        self.assertIsNotNone(result)
        self.assertEqual(result["objectPath"].rsplit("/", 1)[-1], "roadbook_" + hashlib.sha1(PNG).hexdigest()[:10] + ".png")
        self.assertEqual(dl.await_count, 2)
        search.assert_awaited_once()
        self.assertEqual(FakeUploader.instances[-1].uploads[0]["content_type"], "image/png")

    async def test_all_candidates_fail_returns_none(self):
        FakeUploader.instances.clear()
        cands = [{"imageUrl": f"https://img.example.com/{i}.jpg", "pageUrl": "", "title": "x"} for i in range(4)]
        with patch.object(media, "AliyunOSSUploader", FakeUploader), \
             patch.object(media, "search_image_candidates", AsyncMock(return_value=cands)), \
             patch.object(media, "download_image", AsyncMock(return_value=None)) as dl:
            result = await media.store_web_image(None, user_id="u", query="x")
        self.assertIsNone(result)
        self.assertEqual(dl.await_count, 2)
        self.assertEqual(FakeUploader.instances, [])


class GenerateAITests(unittest.IsolatedAsyncioTestCase):
    async def test_prompt_and_long_ttl(self):
        FakeUploader.instances.clear()
        captured = {}
        async def fake_generate(**kwargs):
            captured.update(kwargs)
            return {"object_path": "u/roadbook_image_x.png", "image_url": "http://1h-default/x"}
        slot = {"slot": "d1-i0", "title": "丽江古城夜景", "kind": "spot", "city": "丽江", "day": 1,
                "detail": "四方街灯火与流水，慢步古城夜色。", "query": "丽江古城 夜景"}
        with patch.object(media, "AliyunOSSUploader", FakeUploader), \
             patch.object(media, "generate_image_asset", side_effect=fake_generate):
            result = await media.generate_ai_image(slot, "丽江", main_id="main1", user_id="user1")
        self.assertEqual(result, {
            "url": "http://signed.example/u/roadbook_image_x.png?expires=" + str(media.LONG_TTL),
            "objectPath": "u/roadbook_image_x.png",
            "source": "ai",
            "credit": "AI 生成示意 · 非实景照片",
        })
        self.assertEqual(captured["user_id"], "user1")
        self.assertEqual(captured["output_spec"], {"main_id": "main1"})
        self.assertEqual(captured["file_prefix"], "roadbook_image")
        self.assertEqual(captured["size"], "1024x1024")
        prompt = captured["prompt"]
        for token in ("景点", "丽江古城夜景", "丽江", "四方街灯火与流水", "无文字", "无水印", "无拼贴"):
            self.assertIn(token, prompt)
        self.assertEqual(FakeUploader.instances[-1].signs[-1]["expires"], media.LONG_TTL)

    async def test_kind_specific_prompts(self):
        for kind, label, scene in [("food", "美食", "当地特色美食"), ("stay", "住宿", "酒店/民宿空间"), ("show", "演出/表演", "演出/表演")]:
            prompt = media._build_ai_prompt({"title": "体验", "kind": kind, "city": "大理", "detail": "细节"}, "云南")
            self.assertIn(label, prompt)
            self.assertIn(scene, prompt)

    async def test_errors_return_none(self):
        async def boom(**kwargs):
            raise RuntimeError("model down")
        with patch.object(media, "generate_image_asset", side_effect=boom):
            self.assertIsNone(await media.generate_ai_image({"title": "x", "kind": "spot"}, "丽江", main_id="m", user_id="u"))
        with patch.object(media, "generate_image_asset", AsyncMock(return_value={"image_url": ""})):
            self.assertIsNone(await media.generate_ai_image({"title": "x", "kind": "spot"}, "丽江", main_id="m", user_id="u"))


# ---------------------------------------------------------------------------
# 5. start_fill + fill_roadbook_images
# ---------------------------------------------------------------------------

class StartFillTests(unittest.IsolatedAsyncioTestCase):
    async def test_start_fill_keeps_reference_and_discards(self):
        ran = asyncio.Event()
        async def fake_fill(**kwargs):
            ran.set()
        data = sample_data()
        with patch.object(media, "fill_roadbook_images", side_effect=fake_fill):
            task = media.start_fill(data=data, limit=2, main_id="m", user_id="u", session_id="s",
                                   title="t", template_id="tpl", base_version=1)
            self.assertIsInstance(task, asyncio.Task)
            self.assertIn(task, media._FILL_TASKS)
            await task
            await ran.wait()
            await asyncio.sleep(0)
            self.assertNotIn(task, media._FILL_TASKS)
        self.assertIsNone(media.start_fill(data=data, limit=0, main_id="m"))
        self.assertIsNone(media.start_fill(data={"tripDays": []}, limit=6, main_id="m"))
        self.assertIsNone(media.start_fill(limit=6))

    def test_start_fill_without_running_loop_returns_none(self):
        self.assertIsNone(media.start_fill(data=sample_data(), limit=1))


class FillTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.data = sample_data()
        self.rendered = {}
        self.artifact_calls = []
        self.web_calls = []
        self.ai_calls = []

    def _patches(self, collection, *, render=None, create=None, web=None, ai=None):
        def default_render(template_id, data):
            self.rendered["template_id"] = template_id
            self.rendered["data"] = data
            return "<html><body>rendered</body></html>"
        async def default_create(ctx, **kwargs):
            self.artifact_calls.append({"ctx": ctx, **kwargs})
            return {"_id": kwargs.get("artifact_id")}, {"version": 2}
        async def default_web(cand, *, user_id, query):
            self.web_calls.append({"cand": cand, "user_id": user_id, "query": query})
            return {"url": "/askai-api/api/files/u/a.jpg?expires=1", "objectPath": "u/a.jpg", "source": "web",
                    "credit": "网络检索配图 · 仅供参考", "pageUrl": "https://page.example.com/a",
                    "title": "丽江古城", "query": query}
        async def default_ai(slot, destination, *, main_id, user_id):
            self.ai_calls.append({"slot": slot, "destination": destination, "main_id": main_id, "user_id": user_id})
            return {"url": "/askai-api/api/files/u/ai.png?expires=1", "objectPath": "u/ai.png", "source": "ai",
                    "credit": "AI 生成示意 · 非实景照片"}
        stack = [
            patch.object(media, "get_db", lambda: FakeDB(collection)),
            patch.object(media, "store_web_image", side_effect=web or default_web),
            patch.object(media, "generate_ai_image", side_effect=ai or default_ai),
            patch.object(media.roadbook_templates, "render_roadbook", side_effect=render or default_render),
            patch.object(media.artifact_docs, "create_or_update_artifact", side_effect=create or default_create),
        ]
        return stack

    async def _run(self, stack, **kwargs):
        for p in stack:
            p.start()
        try:
            await media.fill_roadbook_images(**kwargs)
        finally:
            for p in reversed(stack):
                p.stop()

    def _kwargs(self, **over):
        base = dict(main_id="m1", user_id="u1", session_id="s1", title="云南 3 天路书", template_id="handbook",
                    data=self.data, base_version=1, artifact_id="art_0123456789abcdef", limit=2)
        base.update(over)
        return base

    async def test_finds_artifact_renders_and_appends_version(self):
        collection = FakeCollection([ART_DOC])
        with patch.object(media, "_ARTIFACT_LOOKUP_INTERVAL", 0.01):
            await self._run(self._patches(collection), **self._kwargs(artifact_id=None, limit=2))
        first = collection.find_one_calls[0]
        self.assertEqual(first["query"], {"main_id": "m1", "user_id": "u1", "session_id": "s1",
                                          "title": "云南 3 天路书", "current_version": 1})
        self.assertEqual(first["sort"], [("created_at", -1)])
        self.assertEqual(len(self.web_calls), 2)
        self.assertEqual(self.ai_calls, [])
        self.assertEqual(self.web_calls[0]["query"], "丽江古城 丽江")
        self.assertEqual(self.web_calls[1]["query"], "丽江腊排骨火锅")
        # rendered data is a copy: original untouched, mediaDone + images map present
        self.assertNotIn("images", self.data)
        rd = self.rendered["data"]
        self.assertEqual(self.rendered["template_id"], "handbook")
        self.assertTrue(rd["mediaDone"])
        self.assertEqual(set(rd["images"]), {"d1-i0", "d1-i3"})
        self.assertEqual(rd["images"]["d1-i0"], {
            "url": "/askai-api/api/files/u/a.jpg?expires=1", "alt": "丽江古城",
            "credit": "网络检索配图 · 仅供参考", "source": "web", "pageUrl": "https://page.example.com/a",
        })
        self.assertEqual(len(self.artifact_calls), 1)
        call = self.artifact_calls[0]
        self.assertEqual(call["title"], "云南 3 天路书")
        self.assertEqual(call["kind"], "html")
        self.assertEqual(call["html"], "<html><body>rendered</body></html>")
        self.assertEqual(call["summary"], "补充配图（2/2 张）")
        self.assertEqual(call["artifact_id"], "art_0123456789abcdef")
        self.assertEqual(call["ctx"].tool_name, "roadbook_generate")
        self.assertEqual((call["ctx"].main_id, call["ctx"].user_id, call["ctx"].session_id), ("m1", "u1", "s1"))
        self.assertIsNone(call["ctx"].message_id)
        self.assertIsNone(call["ctx"].tool_call_id)

    async def test_web_failure_falls_back_to_ai(self):
        collection = FakeCollection([ART_DOC])
        async def web(cand, *, user_id, query):
            return None
        with patch.object(media, "_ARTIFACT_LOOKUP_INTERVAL", 0.01):
            await self._run(self._patches(collection, web=web),
                            **self._kwargs(artifact_id=None, limit=2, message_id="msg1", tool_call_id="tc1"))
        self.assertEqual(len(self.ai_calls), 2)
        self.assertEqual(self.ai_calls[0]["slot"]["title"], "丽江古城")
        self.assertEqual(self.ai_calls[0]["destination"], "云南")
        self.assertEqual(self.ai_calls[0]["main_id"], "m1")
        rd = self.rendered["data"]
        self.assertEqual(rd["images"]["d1-i0"]["source"], "ai")
        self.assertNotIn("pageUrl", rd["images"]["d1-i0"])
        self.assertEqual(rd["images"]["d1-i0"]["credit"], "AI 生成示意 · 非实景照片")
        self.assertEqual(rd["images"]["d1-i3"]["alt"], "腊排骨火锅")
        call = self.artifact_calls[0]
        self.assertEqual(call["ctx"].message_id, "msg1")
        self.assertEqual(call["ctx"].tool_call_id, "tc1")

    async def test_skips_append_when_user_edited(self):
        collection = FakeCollection([{"_id": "art_0123456789abcdef", "current_version": 2}])
        await self._run(self._patches(collection), **self._kwargs())
        self.assertEqual(len(collection.find_one_calls), 1)
        self.assertEqual(collection.find_one_calls[0]["query"], {"_id": "art_0123456789abcdef"})
        self.assertEqual(self.artifact_calls, [])
        self.assertIn("images", self.rendered["data"])

    async def test_timeout_keeps_completed_images(self):
        collection = FakeCollection([ART_DOC])
        async def web(cand, *, user_id, query):
            if "古城" in query:
                await asyncio.sleep(30)
            return {"url": "/askai-api/api/files/u/a.jpg?expires=1", "objectPath": "u/a.jpg", "source": "web",
                    "credit": "网络检索配图 · 仅供参考", "pageUrl": "https://page.example.com/a"}
        await self._run(self._patches(collection, web=web), **self._kwargs(limit=2, overall_timeout=0.4))
        rd = self.rendered["data"]
        self.assertEqual(set(rd["images"]), {"d1-i3"})
        self.assertTrue(rd["mediaDone"])
        self.assertEqual(self.artifact_calls[0]["summary"], "补充配图（1/2 张）")

    async def test_render_failure_and_oversize_skip_append(self):
        collection = FakeCollection([ART_DOC])
        def bad_render(template_id, data):
            raise ValueError("render boom")
        await self._run(self._patches(collection, render=bad_render), **self._kwargs(limit=1))
        self.assertEqual(self.artifact_calls, [])
        def huge_render(template_id, data):
            return "x" * (media.MAX_HTML_CHARS + 1)
        await self._run(self._patches(collection, render=huge_render), **self._kwargs(limit=1))
        self.assertEqual(self.artifact_calls, [])

    async def test_artifact_not_found_returns_without_append(self):
        collection = FakeCollection([])
        with patch.object(media, "_ARTIFACT_LOOKUP_WAIT", 0.12), \
             patch.object(media, "_ARTIFACT_LOOKUP_INTERVAL", 0.02):
            await self._run(self._patches(collection), **self._kwargs(artifact_id=None, limit=1))
        self.assertGreaterEqual(len(collection.find_one_calls), 2)
        self.assertEqual(self.rendered, {})
        self.assertEqual(self.artifact_calls, [])

    async def test_no_slots_returns_early(self):
        collection = FakeCollection([ART_DOC])
        await self._run(self._patches(collection), **self._kwargs(data={"tripDays": []}))
        self.assertEqual(collection.find_one_calls, [])
        self.assertEqual(self.rendered, {})
        self.assertEqual(self.artifact_calls, [])

    async def test_append_error_is_swallowed(self):
        collection = FakeCollection([ART_DOC])
        async def bad_create(ctx, **kwargs):
            raise media.artifact_docs.ArtifactError("version_conflict", 409)
        await self._run(self._patches(collection, create=bad_create), **self._kwargs(limit=1))
        self.assertEqual(len(self.ai_calls) + len(self.web_calls), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
