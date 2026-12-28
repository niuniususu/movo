"""Flow tests for generic image design: multi-source Brief, confirmation drawer, gates and generation."""
from __future__ import annotations

import copy
import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.enterprise_capabilities.image_design import engine as engine_module
from app.enterprise_capabilities.image_design import service


def _context(**overrides):
    base = dict(
        tenant_id="t1", user_id="u1", conversation_id="s1", message_id="m1",
        action_id="a1", profile_version="pv1", tool_name="image_design_prepare",
        turn_context={}, model_instance_id="",
    )
    base.update(overrides)
    return SimpleNamespace(**base)


class FakeUploads:
    def __init__(self, docs):
        self.docs = [dict(doc) for doc in docs]
        self.queries = []

    async def find_one(self, query):
        self.queries.append(dict(query))
        for doc in self.docs:
            if all(doc.get(key) == value for key, value in query.items()):
                return dict(doc)
        return None


class FakeLLM:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    async def ainvoke(self, messages):
        self.calls.append(messages)
        return json.dumps(self.payload, ensure_ascii=False)


class FakeVision:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    async def analyze_image(self, *, prompt, image, output_spec=None):
        self.calls.append({"prompt": prompt, "image": image, "output_spec": output_spec})
        return json.dumps(self.payload, ensure_ascii=False)


class Recorder:
    def __init__(self):
        self.saved = []

    async def save(self, raw):
        self.saved.append(copy.deepcopy(raw))
        return raw


class FakeHub:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    async def create_asset(self, **kwargs):
        self.calls.append(kwargs)
        if self.fail:
            raise RuntimeError("asset ledger unavailable")
        return {"_id": f"ast_{len(self.calls)}"}, {"version": 1}


class Writer:
    def __init__(self):
        self.blocks = []

    async def __call__(self, block, context):
        self.blocks.append(copy.deepcopy(block))
        return True, ""


class FakeImages:
    def __init__(self, fail_times=0):
        self.calls = []
        self.fail_times = fail_times

    async def __call__(self, *, prompt, context, size=None):
        self.calls.append({"prompt": prompt, "size": size, "context": context})
        if len(self.calls) <= self.fail_times:
            raise RuntimeError("image gateway timeout")
        index = len(self.calls)
        return {
            "ok": True,
            "image_url": f"https://signed.invalid/design-{index}?sig=secret",
            "object_path": f"uploads/design-{index}.png",
            "bytes": b"\x89PNG fake design " + str(index).encode(),
            "model_name": "fake-image-model",
        }


UPLOAD_KEY = "chat_uploads/menu-2027.pdf"
IMAGE_KEY = "chat_uploads/ref-poster.png"


def _doc_upload(**overrides):
    doc = {
        "_id": UPLOAD_KEY, "main_id": "t1", "user_id": "u1", "filename": "menu-2027.pdf",
        "parse_status": "done", "parse_markdown": "秋日菜单：桂花拿铁、栗子巴斯克；双人套餐 128 元。",
        "source_asset_id": "ast_source_doc", "content_type": "application/pdf",
    }
    doc.update(overrides)
    return doc


def _image_upload(**overrides):
    doc = {
        "_id": IMAGE_KEY, "main_id": "t1", "user_id": "u1", "filename": "ref-poster.png",
        "parse_status": "pending", "source_asset_id": "ast_source_img", "content_type": "image/png",
    }
    doc.update(overrides)
    return doc


def _submitted(drawer, *, template=None, options=None, fields_override=None, remove_fields=()):
    doc = copy.deepcopy(drawer)
    marker = doc["payload"]["imageDesign"]
    fields = dict(marker["fields"])
    fields["styleHint"] = marker.get("styleHint", "")
    if fields_override:
        fields.update(fields_override)
    for key in remove_fields:
        fields.pop(key, None)
    values = {
        "templateId": template or marker["templateId"],
        "options": dict(marker["options"]),
        "fields": fields,
    }
    if options:
        values["options"].update(options)
    doc["state"] = "submitted"
    doc["response"] = {"values": values}
    return doc


async def _prepare(args, *, context=None, uploads=None, llm=None, vision=None):
    recorder = Recorder()
    fake_db = SimpleNamespace(chat_uploads=FakeUploads(uploads)) if uploads is not None else None
    result = await service.image_design_prepare(
        args, context or _context(), db=fake_db, llm=llm, vision=vision,
        save_block=recorder.save, parse_wait_seconds=0.0,
    )
    return result, recorder.saved


async def _generate(drawer, *, context=None, images=None, hub=None, writer=None, **kwargs):
    async def fake_read(block_id, ctx):
        return drawer if block_id == drawer["id"] else None

    with patch.object(service, "_read_owned_block", fake_read),             patch.object(engine_module.asset_hub, "get_hub", lambda: hub or FakeHub()):
        return await service.image_design_generate(
            {"drawerBlockId": drawer["id"], "imageBlockId": "design_image_card_test"},
            context or _context(), write_block=writer or Writer(), image_fn=images or FakeImages(),
            sleep=lambda _seconds: _async_none(), **kwargs,
        )


async def _async_none():
    return None


@pytest.mark.anyio
async def test_prepare_from_uploaded_document_and_explicit_field_override():
    llm = FakeLLM({
        "categoryId": "food", "templateId": "tpl-feast", "styleHint": "暖色餐桌光",
        "fields": {"title": "秋日限定", "dishes": "桂花拿铁\n栗子巴斯克", "price": "¥88", "promotion": "第二杯半价"},
    })
    result, saved = await _prepare(
        {"uploadKey": UPLOAD_KEY, "fields": {"price": "¥99"}},
        uploads=[_doc_upload()], llm=llm,
    )
    assert result["success"], result
    assert result["blockType"] == "config-drawer" and result["state"] == "pending"
    assert result["categoryId"] == "food" and result["templateId"] == "tpl-feast"
    assert result["fields"]["title"] == "秋日限定"
    assert result["fields"]["dishes"] == "桂花拿铁\n栗子巴斯克"
    assert result["fields"]["price"] == "¥99"  # explicit beats extracted value
    assert result["missingRequired"] == []
    assert [item["kind"] for item in result["sources"]] == ["document", "fields"]
    assert result["__movo_ui"] == {"v": 2, "type": "block", "blockId": result["blockId"]}
    assert llm.calls and "秋日菜单" in llm.calls[0][1].content
    assert len(saved) == 1
    drawer = saved[0]
    assert drawer["type"] == "config-drawer" and drawer["state"] == "pending"
    assert drawer["payload"]["imageDesign"]["categoryId"] == "food"
    steps = drawer["payload"]["steps"]
    assert steps[0]["kind"] == "template-gallery" and steps[1]["kind"] == "form"
    assert steps[0]["items"][0]["id"] == "tpl-feast"
    values = {item["name"]: item["value"] for item in steps[1]["fields"]}
    assert values["dishes"] == "桂花拿铁\n栗子巴斯克"
    assert values["price"] == "¥99"
    assert values["styleHint"] == "暖色餐桌光"
    assert "response" not in drawer


@pytest.mark.anyio
async def test_prepare_from_text_only_uses_chat_model_and_respects_inferred_category():
    llm = FakeLLM({
        "categoryId": "food", "templateId": "tpl-feast", "styleHint": "暖红与食欲感",
        "fields": {"title": "秋日限定桂花拿铁", "dishes": "桂花拿铁", "price": "¥28"},
    })
    result, saved = await _prepare(
        {"request": "给新开的火锅店做一张海报，主打毛肚和桂花拿铁，先按餐饮的风格来"},
        llm=llm,
    )
    assert result["success"], result
    assert result["categoryId"] == "food"
    assert result["fields"]["dishes"] == "桂花拿铁"
    assert [item["kind"] for item in result["sources"]] == ["text"]
    assert saved[0]["payload"]["imageDesign"]["sources"][0]["summary"].startswith("给新开的火锅店")
    assert any(message.role.value == "system" for message in llm.calls[0])
    assert "火锅" not in json.dumps(result["fields"], ensure_ascii=False)


@pytest.mark.anyio
async def test_prepare_from_reference_image_uses_vision_and_never_copies_brand_copy():
    vision = FakeVision({
        "categoryId": "social", "templateId": "tpl-social-pop", "styleHint": "高饱和撞色、粗描边标题、贴纸标签",
        "fields": {"title": "周末去露营", "product": "折叠露营椅", "sellingPoints": "一键折叠\n轻量便携", "cta": "立即入手"},
        "notes": ["reference had a watermark which was ignored"],
    })
    result, saved = await _prepare(
        {"referenceImages": [IMAGE_KEY], "fields": {"title": "用户自己写的标题"}},
        uploads=[_image_upload()], vision=vision,
    )
    assert result["success"], result
    assert result["categoryId"] == "social" and result["templateId"] == "tpl-social-pop"
    assert result["fields"]["title"] == "用户自己写的标题"  # explicit wins over image-extracted title
    assert result["fields"]["product"] == "折叠露营椅"
    assert result["fields"]["sellingPoints"] == "一键折叠\n轻量便携"
    assert result["missingRequired"] == []
    assert result["sources"][0]["kind"] == "image"
    assert result["sources"][0]["summary"] == "高饱和撞色、粗描边标题、贴纸标签"
    assert vision.calls[0]["image"] == {"object_path": IMAGE_KEY}
    prompt = vision.calls[0]["prompt"]
    for expected in ("reference image", "NEW design", "Never transcribe brand logos", "Allowed business categories", "tpl-social-pop"):
        assert expected in prompt, expected
    assert saved[0]["payload"]["steps"][0]["items"][0]["id"] == "tpl-social-pop"


@pytest.mark.anyio
@pytest.mark.parametrize("category_id,fields,template_id,needle", [
    ("travel", {"title": "云南慢游", "highlights": "苍山\n洱海"}, "tpl-aurora", "云南慢游"),
    ("tech", {"title": "AI 眼镜发布", "product": "Light AI 眼镜", "features": "实时翻译"}, "tpl-neon-grid", "Light AI 眼镜"),
    ("food", {"title": "秋日限定", "dishes": "桂花拿铁"}, "tpl-feast", "桂花拿铁"),
    ("social", {"title": "周末去露营", "product": "折叠露营椅", "sellingPoints": "一键折叠"}, "tpl-social-pop", "折叠露营椅"),
])
async def test_direct_fields_prepare_and_generate_for_all_four_categories(category_id, fields, template_id, needle):
    result, saved = await _prepare({"categoryId": category_id, "fields": fields})
    assert result["success"], result
    assert result["categoryId"] == category_id and result["templateId"] == template_id
    assert result["missingRequired"] == []
    assert result["sources"][0]["kind"] == "fields"
    drawer = saved[0]
    submitted = _submitted(drawer)
    hub = FakeHub()
    writer = Writer()
    images = FakeImages()
    generated = await _generate(submitted, images=images, hub=hub, writer=writer)
    assert generated["success"], generated
    assert generated["categoryId"] == category_id
    assert len(generated["assets"]) == 1
    assert len(images.calls) == 1 and needle in images.calls[0]["prompt"]
    assert writer.blocks[-1]["state"] == "done"
    assert writer.blocks[-1]["payload"]["categoryId"] == category_id
    assert writer.blocks[-1]["payload"]["templateId"] == template_id
    assert writer.blocks[-1]["payload"]["images"][0]["assetId"] == generated["assets"][0]["assetId"]
    assert hub.calls[0]["producer"]["name"] == "image_design_generate"
    assert hub.calls[0]["producer"]["categoryId"] == category_id
    assert hub.calls[0]["filename"].startswith("design-1")


@pytest.mark.anyio
async def test_generate_uses_submitted_drawer_edits_and_streams_two_images():
    prepared, saved = await _prepare({"categoryId": "food", "fields": {"title": "初稿标题", "dishes": "桂花拿铁"}})
    assert prepared["success"], prepared
    drawer = saved[0]
    submitted = _submitted(
        drawer, template="tpl-editorial", options={"ratio": "1:1", "resolution": "2k", "count": "2"},
        fields_override={"title": "用户确认后的标题", "dishes": "桂花拿铁\n栗子巴斯克", "styleHint": "纸感留白"},
    )
    writer = Writer()
    images = FakeImages()
    hub = FakeHub()
    generated = await _generate(submitted, images=images, writer=writer, hub=hub, tick_seconds=0.01)
    assert generated["success"], generated
    assert generated["generatedCount"] == 2 and generated["failedCount"] == 0
    assert generated["templateId"] == "tpl-editorial"
    assert generated["categoryId"] == "food"
    assert generated["styleHint"] == "纸感留白"
    assert len(images.calls) == 2
    prompt = images.calls[0]["prompt"]
    for expected in ("用户确认后的标题", "· 桂花拿铁", "· 栗子巴斯克", "模板「白纸编辑」", "纸感留白", "方图 1:1", "高清 2K", "2048x2048"):
        assert expected in prompt, expected
    assert "初稿标题" not in prompt
    assert len(generated["assets"]) == 2 and len(generated["images"]) == 2
    assert all(path.startswith("https://signed.invalid/design-") for path in generated["images"])
    assert all("signed.invalid" not in str(call) for call in hub.calls)
    states = [block["state"] for block in writer.blocks]
    assert states[0] == "running" and states[-1] == "done"
    assert any(block["payload"].get("images") for block in writer.blocks[:-1])
    final = writer.blocks[-1]
    assert final["type"] == "image" and final["payload"]["templateName"] == "白纸编辑"
    assert [item["assetId"] for item in final["payload"]["images"]] == ["ast_1", "ast_2"]


@pytest.mark.anyio
async def test_generate_refuses_pending_drawer_and_does_not_call_image_model():
    prepared, saved = await _prepare({"categoryId": "food", "fields": {"title": "秋日限定", "dishes": "桂花拿铁"}})
    assert prepared["success"], prepared
    images = FakeImages()
    writer = Writer()
    result = await _generate(saved[0], images=images, writer=writer)
    assert result["success"] is False and result["code"] == "config_drawer_not_submitted"
    assert result["blockId"] == saved[0]["id"]
    assert images.calls == [] and writer.blocks == []


@pytest.mark.anyio
async def test_generate_refuses_missing_required_fields_template_and_invalid_options():
    prepared, saved = await _prepare({"categoryId": "food", "fields": {"title": "秋日限定", "dishes": "桂花拿铁"}})
    assert prepared["success"], prepared
    drawer = saved[0]

    missing_doc = _submitted(drawer, remove_fields=("dishes",))
    images = FakeImages()
    missing = await _generate(missing_doc, images=images)
    assert missing["success"] is False and missing["code"] == "required_fields_missing"
    assert [item["name"] for item in missing["missingRequired"]] == ["dishes"]
    assert images.calls == []

    bad_template_doc = _submitted(drawer, template="tpl-neon-grid")
    bad_template = await _generate(bad_template_doc, images=images)
    assert bad_template["code"] == "invalid_template" and images.calls == []

    bad_options_doc = _submitted(drawer, options={"ratio": "2:1"})
    bad_options = await _generate(bad_options_doc, images=images)
    assert bad_options["code"] == "invalid_options" and images.calls == []

    blank_template_doc = _submitted(drawer, template="")
    blank_template_doc["response"]["values"]["templateId"] = ""
    blank_template = await _generate(blank_template_doc, images=images)
    assert blank_template["code"] == "template_required" and images.calls == []


@pytest.mark.anyio
async def test_generate_refuses_unknown_or_foreign_drawer():
    context = _context()
    images = FakeImages()
    foreign = {"id": "foreign_drawer", "type": "config-drawer", "main_id": "other", "user_id": "u1", "payload": {}}

    async def fake_get(block_id):
        return foreign if block_id == "foreign_drawer" else None

    with patch.object(service.block_hub, "get_block", fake_get):
        unknown = await service.image_design_generate(
            {"drawerBlockId": "missing_drawer", "imageBlockId": "design_image_card_test"},
            context, write_block=Writer(), image_fn=images, sleep=lambda _s: _async_none(),
        )
        # Real owned-block lookup rejects another tenant's document.
        result = await service.image_design_generate(
            {"drawerBlockId": "foreign_drawer", "imageBlockId": "design_image_card_test"},
            context, write_block=Writer(), image_fn=images, sleep=lambda _s: _async_none(),
        )
    assert unknown["code"] == "config_drawer_not_found"
    assert result["code"] == "config_drawer_not_found" and images.calls == []


@pytest.mark.anyio
async def test_generate_retries_image_gateway_then_succeeds_after_two_failures():
    prepared, saved = await _prepare({"categoryId": "tech", "fields": {"title": "新品发布", "product": "Light AI", "features": "实时翻译"}})
    assert prepared["success"], prepared
    images = FakeImages(fail_times=2)
    writer = Writer()
    result = await _generate(_submitted(saved[0]), images=images, writer=writer, tick_seconds=10)
    assert result["success"] and len(images.calls) == 3 and result["generatedCount"] == 1
    assert result["assetRegistrationFailures"] == []
    assert writer.blocks[-1]["state"] == "done"


@pytest.mark.anyio
async def test_generate_reports_failed_image_honestly_after_three_attempts():
    prepared, saved = await _prepare({"categoryId": "tech", "fields": {"title": "新品发布", "product": "Light AI", "features": "实时翻译"}})
    assert prepared["success"], prepared
    images = FakeImages(fail_times=3)
    writer = Writer()
    result = await _generate(_submitted(saved[0]), images=images, writer=writer, tick_seconds=10)
    assert result["success"] is False and result["code"] == "image_generation_failed"
    assert "gateway timeout" in result["message"]
    assert len(images.calls) == 3
    assert writer.blocks[-1]["state"] == "failed"
    assert writer.blocks[-1]["payload"]["images"] == []
    assert result.get("images") is None


@pytest.mark.anyio
async def test_generate_reports_asset_registration_failure_without_losing_image():
    prepared, saved = await _prepare({"categoryId": "food", "fields": {"title": "秋日限定", "dishes": "桂花拿铁"}})
    assert prepared["success"], prepared
    writer = Writer()
    result = await _generate(_submitted(saved[0]), images=FakeImages(), hub=FakeHub(fail=True), writer=writer, tick_seconds=10)
    assert result["success"] is True and result["generatedCount"] == 1
    assert result["assets"] == [] and len(result["assetRegistrationFailures"]) == 1
    assert "asset ledger unavailable" in result["assetRegistrationFailures"][0]
    final = writer.blocks[-1]
    assert final["state"] == "done" and final["payload"]["images"][0].get("assetId") is None


@pytest.mark.anyio
async def test_prepare_reports_unreadable_sources_instead_of_inventing_content():
    failed, saved = await _prepare({"uploadKey": UPLOAD_KEY}, uploads=[_doc_upload(parse_status="failed", parse_error="corrupt pdf")], llm=FakeLLM({}))
    assert failed["success"] is False and failed["code"] == "parse_failed"
    assert "corrupt pdf" in failed["message"] and saved == []

    not_found, saved = await _prepare({"uploadKey": "chat_uploads/nope.pdf"}, uploads=[], llm=FakeLLM({}))
    assert not_found["code"] == "upload_not_found" and saved == []

    missing_image, saved = await _prepare({"referenceImages": ["chat_uploads/nope.png"]}, uploads=[], vision=FakeVision({}))
    assert missing_image["code"] == "reference_image_not_found" and saved == []

    wrong_type, saved = await _prepare({"referenceImages": [UPLOAD_KEY]}, uploads=[_doc_upload()], vision=FakeVision({}))
    assert wrong_type["code"] == "invalid_reference_image" and saved == []


@pytest.mark.anyio
async def test_prepare_surfaces_model_warnings_and_missing_required_fields_without_fabricating():
    failing_llm = object()  # no ainvoke method -> extraction fails
    result, saved = await _prepare(
        {"request": "给新开的餐饮店做一张海报", "fields": {"title": "只给了标题"}},
        llm=failing_llm,
    )
    assert result["success"], result
    assert result["categoryId"] == "food"
    assert any("llm_failed" in warning for warning in result["warnings"])
    assert [item["name"] for item in result["missingRequired"]] == ["dishes"]
    assert "dishes" not in result["fields"]
    assert saved and saved[0]["payload"]["steps"][1]["fields"][2]["required"] is True


@pytest.mark.anyio
async def test_prepare_requires_category_when_it_cannot_be_inferred():
    llm = FakeLLM({"categoryId": "not-a-category", "fields": {}})
    result, saved = await _prepare({"request": "帮我做一张好看的海报"}, llm=llm)
    assert result["success"] is False and result["code"] == "category_required"
    assert {item["id"] for item in result["categories"]} == {"travel", "tech", "food", "social"}
    assert saved == []

    invalid, saved = await _prepare({"categoryId": "unknown"})
    assert invalid["code"] == "invalid_category" and saved == []


@pytest.mark.anyio
async def test_prepare_unknown_or_incompatible_style_falls_back_with_warning():
    result, saved = await _prepare(
        {"categoryId": "food", "templateId": "tpl-neon-grid", "fields": {"title": "秋日限定", "dishes": "桂花拿铁"}},
    )
    assert result["success"], result
    assert result["templateId"] == "tpl-feast"
    assert any("不适用于餐饮美食" in warning for warning in result["warnings"])
    assert saved[0]["payload"]["steps"][0]["items"][0]["id"] == "tpl-feast"


@pytest.mark.anyio
async def test_prepare_brief_keeps_sources_small_and_json_safe():
    long_markdown = "餐饮菜单" + (" 桂花拿铁" * 12000)
    llm = FakeLLM({"categoryId": "food", "fields": {"title": "秋日限定", "dishes": "桂花拿铁"}})
    result, saved = await _prepare({"uploadKey": UPLOAD_KEY}, uploads=[_doc_upload(parse_markdown=long_markdown)], llm=llm)
    assert result["success"], result
    assert any("document_truncated" in warning for warning in result["warnings"])
    drawer = saved[0]
    encoded = json.dumps(drawer, ensure_ascii=False)
    assert len(encoded) < 50_000  # never copy the whole parsed document into the drawer
    assert drawer["payload"]["imageDesign"]["sources"][0]["summary"]
    assert len(drawer["payload"]["imageDesign"]["sources"][0]["summary"]) <= 420
    assert drawer["payload"]["imageDesign"]["sources"][0]["kind"] == "document"
