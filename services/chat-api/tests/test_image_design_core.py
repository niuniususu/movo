"""Pure-logic tests for the generic image-design preset, brief and prompt registry."""
from __future__ import annotations

import copy

from app.enterprise_capabilities.image_design import brief, presets, prompts


def test_four_business_categories_have_specific_confirmation_fields() -> None:
    categories = presets.category_presets()
    assert [item["id"] for item in categories] == ["travel", "tech", "food", "social"]
    by_id = {item["id"]: item for item in categories}
    for category in categories:
        assert category["fields"], category["id"]
        assert presets.required_fields(category), category["id"]
        assert category["defaultStyleId"]
        assert category["artifactNoun"]
        styles = presets.list_templates(category["id"])
        assert styles, category["id"]
        assert styles[0]["id"] == category["defaultStyleId"]
        assert any(item.get("recommendedFor") and category["id"] in item["recommendedFor"] for item in presets.style_presets())
        for field in category["fields"]:
            assert field["label"] and field["promptLabel"] and field["maxChars"] > 0
    assert "highlights" in presets.field_names(by_id["travel"])
    assert "destination" in presets.field_names(by_id["travel"])
    assert "dishes" in presets.field_names(by_id["food"])
    assert "features" in presets.field_names(by_id["tech"])
    assert "sellingPoints" in presets.field_names(by_id["social"])
    assert "dishes" in presets.required_fields(by_id["food"])
    assert "features" in presets.required_fields(by_id["tech"])
    assert "sellingPoints" in presets.required_fields(by_id["social"])


def test_style_registry_keeps_three_legacy_posters_and_adds_three_directions() -> None:
    assert len(presets.style_presets()) == 6
    assert presets.get_template("霓虹矩阵")["id"] == "tpl-neon-grid"
    assert presets.get_template("烟火餐桌")["id"] == "tpl-feast"
    assert presets.get_template("社媒爆点")["id"] == "tpl-social-pop"
    legacy = presets.legacy_poster_templates()
    assert [item["id"] for item in legacy] == ["tpl-aurora", "tpl-editorial", "tpl-festival"]
    assert [item["recommended"] for item in legacy] == [True, False, False]
    for item in presets.style_presets():
        for key in ("name", "mood", "description", "palette", "composition", "typography", "previewUrl", "compatibleCategories"):
            assert item[key], (item["id"], key)
    # Every preview is a local same-origin asset path, never a hot-linked third party file.
    for item in presets.style_presets():
        assert item["previewUrl"].startswith("/poster-templates/tpl-")
        assert item["previewUrl"].endswith(".svg")


def test_category_style_compatibility_and_recommendation_are_independent() -> None:
    travel = presets.get_category("travel")
    food = presets.get_category("food")
    assert presets.get_category("美食")["id"] == "food"
    assert presets.get_category("AI 产品") is None
    assert presets.template_strict(travel, "tpl-aurora")["id"] == "tpl-aurora"
    assert presets.template_strict(travel, "tpl-neon-grid")["id"] == "tpl-neon-grid"
    assert presets.template_strict(food, "tpl-neon-grid") is None
    assert presets.template_strict(food, "tpl-feast")["id"] == "tpl-feast"
    assert presets.recommended_template_id(travel) == "tpl-aurora"
    assert presets.recommended_template_id(food) == "tpl-feast"
    food_items = presets.list_templates("food")
    assert food_items[0]["id"] == "tpl-feast"
    assert all("food" in item["compatibleCategories"] for item in food_items)


def test_normalize_fields_dedupes_lines_parses_numbers_and_drops_unknown_keys() -> None:
    category = presets.get_category("travel")
    fields = brief.normalize_fields(category, {
        "title": "  云南   慢游  ",
        "highlights": " - 苍山洱海\n洱海骑行\n• 苍山洱海\n  ",
        "days": "5天",
        "audience": ["情侣", "亲子"],
        "notAField": "should disappear",
    })
    assert fields == {
        "title": "云南 慢游",
        "highlights": "苍山洱海\n洱海骑行",
        "days": 5,
        "audience": "情侣, 亲子",
    }
    assert brief.missing_fields(category, fields) == []
    cleared = brief.normalize_fields(category, {"title": "", "highlights": ""}, include_empty=True)
    assert cleared == {"title": "", "highlights": ""}
    assert brief.missing_fields(category, cleared) == ["title", "highlights"]


def test_explicit_fields_override_derived_values_including_clears() -> None:
    category = presets.get_category("food")
    merged = brief.merge_derived_fields(
        category,
        [
            {"title": "模型猜测的标题", "dishes": "酸菜鱼\n桂花拿铁", "price": "¥99"},
            {"title": "文档标题", "dishes": "宫保鸡丁"},
        ],
        {"title": "用户改的标题", "dishes": "", "extraUnknown": "x"},
    )
    assert merged["title"] == "用户改的标题"
    assert merged["dishes"] == ""
    assert merged["price"] == "¥99"
    assert "extraUnknown" not in merged
    assert brief.missing_fields(category, merged) == ["dishes"]


def test_prompt_composer_uses_category_fields_and_style_not_travel_only() -> None:
    food = presets.get_category("food")
    feast = presets.get_template("tpl-feast")
    fields = brief.normalize_fields(food, {
        "title": "秋日限定桂花拿铁",
        "dishes": "桂花拿铁 · 鲜奶现萃\n栗子巴斯克",
        "price": "双人套餐 ¥128",
        "promotion": "第二杯半价",
    })
    prompt = prompts.compose_design_prompt(
        food, feast, fields, "暖色但不要土气",
        ratio="1:1", resolution="2k", size="2048x2048", count=2, index=2,
    )
    for expected in (
        "资深餐饮品牌视觉设计师", "餐饮美食海报", "方图 1:1", "2048x2048", "高清 2K",
        "主标题：秋日限定桂花拿铁", "招牌菜品", "· 桂花拿铁 · 鲜奶现萃", "· 栗子巴斯克",
        "价格 / 套餐：双人套餐 ¥128", "活动优惠：第二杯半价", "模板「烟火餐桌」",
        "warm terracotta red", "暖色但不要土气", "第 2/2 张", "不要编造菜品", "不要水印",
    ):
        assert expected in prompt, expected


def test_generic_prompts_include_tech_and_social_facts() -> None:
    tech = presets.get_category("tech")
    grid = presets.get_template("tpl-neon-grid")
    fields = brief.normalize_fields(tech, {"title": "新一代 AI 眼镜", "product": "Light AI 眼镜", "features": "实时翻译\n全天续航", "cta": "立即预约"})
    prompt = prompts.compose_design_prompt(tech, grid, fields)
    for expected in ("科技产品发布海报", "主标题：新一代 AI 眼镜", "产品名称：Light AI 眼镜", "· 实时翻译", "立即预约", "霓虹矩阵", "不要编造参数"):
        assert expected in prompt, expected
    social = presets.get_category("social")
    pop = presets.get_template("tpl-social-pop")
    social_fields = brief.normalize_fields(social, {"title": "周末去露营", "product": "折叠露营椅", "sellingPoints": "一键折叠\n轻量便携", "cta": "立即入手"})
    prompt = prompts.compose_design_prompt(social, pop, social_fields)
    for expected in ("社媒营销海报", "推广产品 / 主题：折叠露营椅", "· 一键折叠", "行动号召：立即入手", "社媒爆点", "移动端信息流"):
        assert expected in prompt, expected


def test_travel_prompt_preserves_legacy_poster_language_and_optional_fields() -> None:
    travel = presets.get_category("travel")
    aurora = presets.get_template("tpl-aurora")
    fields = {
        "title": "云南慢游", "subtitle": "去有风的地方", "destination": "云南 · 大理",
        "date": "2027-03-18", "days": "5", "price": "¥3,680 起 / 人",
        "highlights": "苍山洱海\n丽江古城", "audience": "情侣与亲子",
    }
    prompt = prompts.compose_design_prompt(travel, aurora, fields, ratio="3:4", resolution="1k", size="1152x1536")
    for expected in (
        "请担任资深旅行社视觉设计师，生成一张可以直接用于宣传的旅行海报",
        "竖版 3:4", "1152x1536", "主标题：云南慢游", "副标题：去有风的地方",
        "目的地：云南 · 大理", "出行日期：2027-03-18", "行程天数：5 天",
        "参考价格：¥3,680 起 / 人", "适合人群：情侣与亲子", "· 苍山洱海", "· 丽江古城",
        "模板「星云极光」", "用与目的地气质相符的真实摄影感风景或精致插画作为主视觉",
    ):
        assert expected in prompt, expected
    assert len(prompt) <= prompts.MAX_PROMPT_CHARS


def test_infer_category_from_text_and_fields() -> None:
    assert brief.infer_category_from_text("帮旅行社做一张云南 5 天 4 晚线路海报") == "travel"
    assert brief.infer_category_from_text("给新开的火锅店做张海报，主打毛肚") == "food"
    assert brief.infer_category_from_text("我们的 AI 眼镜下周发布，要做发布会海报") == "tech"
    assert brief.infer_category_from_text("做一张小红书种草封面，带到抖音") == "social"
    assert brief.infer_category_from_text("hello world") == ""
    assert brief.infer_category_from_fields({"dishes": "酸菜鱼"}) == "food"
    assert brief.infer_category_from_fields({"destination": "云南"}) == "travel"
    assert brief.infer_category_from_fields({"product": "X", "features": "Y"}) == "tech"
    assert brief.infer_category_from_fields({"product": "X", "sellingPoints": "Y"}) == "social"


def test_poster_adapter_keeps_legacy_contract_but_uses_shared_prompt_registry() -> None:
    from app.enterprise_capabilities.poster import service as poster_service

    assert [item["id"] for item in poster_service.POSTER_TEMPLATES] == ["tpl-aurora", "tpl-editorial", "tpl-festival"]
    assert poster_service.POSTER_TEMPLATES[0]["recommended"] is True
    prompt = poster_service.build_poster_prompt(
        {"title": "云南慢游", "destination": "云南 · 大理", "days": 5, "highlights": "苍山\n洱海"},
        poster_service.POSTER_TEMPLATES[0], "清爽一点", ratio="1:1", size="1024x1024",
    )
    for expected in ("资深旅行社视觉设计师", "主标题：云南慢游", "目的地：云南 · 大理", "行程天数：5 天", "· 苍山", "星云极光", "补充风格要求：清爽一点", "方图 1:1"):
        assert expected in prompt, expected


def test_options_are_normalized_bounded_and_backfill_defaults() -> None:
    assert brief.normalize_options({"ratio": "1:1", "resolution": "2k", "count": "9"}) == ("1:1", "2k", 4, "2048x2048")
    assert brief.normalize_options({"ratio": "bogus", "resolution": "bogus", "count": "x"}) == ("3:4", "1k", 1, "1152x1536")
    options = brief.normalize_options_dict({"ratio": "4:3", "resolution": "2k", "count": 2})
    assert options == {"ratio": "4:3", "resolution": "2k", "count": 2, "size": "2048x1536"}


def test_drawer_steps_only_offer_compatible_styles_and_category_fields() -> None:
    food = presets.get_category("food")
    options = brief.normalize_options_dict({"ratio": "1:1", "resolution": "2k", "count": 2})
    fields = brief.normalize_fields(food, {"title": "秋日限定", "dishes": "桂花拿铁", "price": "¥28"})
    steps = brief.drawer_steps(food, "tpl-feast", fields, options, "暖色调")
    assert [step["kind"] for step in steps] == ["template-gallery", "form"]
    gallery, config = steps
    assert gallery["items"][0]["id"] == "tpl-feast" and gallery["items"][0]["recommended"] is True
    assert all(item["id"] != "tpl-neon-grid" for item in gallery["items"])
    assert {item["name"] for item in gallery["optionFields"]} == {"ratio", "resolution", "count"}
    assert gallery["optionFields"][0]["value"] == "1:1"
    names = [item["name"] for item in config["fields"]]
    assert names[0] == "title" and "dishes" in names and names[-1] == "styleHint"
    title_field = config["fields"][0]
    assert title_field["required"] is True and title_field["value"] == "秋日限定"
    assert config["fields"][-1]["value"] == "暖色调"
    assert "生成" in config["submitLabel"]
    # Payload stays JSON-safe and mutations of returned copies do not corrupt the registry.
    import json

    json.dumps({"steps": steps}, ensure_ascii=False)
    changed = copy.deepcopy(config["fields"])
    changed[0]["value"] = "mutated"
    assert brief.drawer_fields(food, fields, "暖色调")[0]["value"] == "秋日限定"


def test_brief_snapshot_lists_missing_required_labels_and_provenance() -> None:
    tech = presets.get_category("tech")
    template = presets.get_template("tpl-neon-grid")
    options = brief.normalize_options_dict({})
    fields = brief.normalize_fields(tech, {"title": "新品发布"})
    snapshot = brief.brief_snapshot(
        tech, template, fields, options, "", sources=[{"kind": "text", "label": "需求文本", "summary": "新品"}],
        warnings=["demo"],
    )
    assert snapshot["schema"] == "image_design.v1"
    assert snapshot["categoryId"] == "tech" and snapshot["templateId"] == "tpl-neon-grid"
    assert snapshot["options"] == {"ratio": "3:4", "resolution": "1k", "count": 1}
    assert [item["name"] for item in snapshot["missingRequired"]] == ["product", "features"]
    assert snapshot["sources"][0]["kind"] == "text"
    assert snapshot["warnings"] == ["demo"]
