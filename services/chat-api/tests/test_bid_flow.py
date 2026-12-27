"""Unit tests for the MOVO bid (标书) capability module.

Pure stdlib unittest: no Mongo, no FastAPI, no app.main startup.  The job store
and the business-block hub are small in-memory fakes injected by monkeypatching;
every block the service writes is validated with the real
app.movo_ui.blocks.validate_block so payload/meta/state contracts are covered.
"""
from __future__ import annotations

import asyncio
import copy
import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

CHAT_API = Path(__file__).resolve().parents[1]
if str(CHAT_API) not in sys.path:
    sys.path.insert(0, str(CHAT_API))

from app.enterprise_capabilities.bid import service as bid_service  # noqa: E402
from app.enterprise_capabilities.bid import templates as bid_templates  # noqa: E402
from app.movo_ui import blocks as block_hub  # noqa: E402


def _ctx(user: str = "u1", tenant: str = "t1", conversation: str = "c1"):
    return SimpleNamespace(
        tenant_id=tenant, user_id=user, conversation_id=conversation,
        message_id="m1", action_id="a1",
    )


# ---------------------------------------------------------------------------
# Pure function tests: sanitizer
# ---------------------------------------------------------------------------


class SanitizeSectionHtmlTests(unittest.TestCase):
    def test_script_style_iframe_form_removed_with_content(self):
        raw = (
            "<p>第一段正文</p>"
            "<script>alert('xss')</script>"
            "<style>p{color:red}</style>"
            '<iframe src="https://evil.example">frame text</iframe>'
            '<object data="x">object text</object><embed src="y">'
            '<link rel="stylesheet" href="https://evil.example/a.css"><meta http-equiv="refresh" content="0">'
            "<form><input value='secret'><p>inside form text</p></form>"
            "<p>第二段正文</p>"
        )
        out = bid_service.sanitize_section_html(raw)
        self.assertIsNotNone(out)
        for bad in ("script", "alert", "color:red", "frame text", "object text", "inside form text", "secret", "<input", "<form", "<iframe", "<object", "<embed", "<link", "<meta", "evil.example"):
            self.assertNotIn(bad, out.lower(), bad)
        self.assertIn("<p>第一段正文</p>", out)
        self.assertIn("<p>第二段正文</p>", out)

    def test_event_handlers_and_style_attributes_removed(self):
        raw = (
            '<p onclick="alert(1)" onmouseover=evil() style="background:url(javascript:alert(1))" class="lead">正文内容</p>'
            '<div onfocus="x()" ONLOAD="y()">块内容</div>'
        )
        out = bid_service.sanitize_section_html(raw)
        self.assertIsNotNone(out)
        self.assertIn('<p class="lead">正文内容</p>', out)
        self.assertIn("<div>块内容</div>", out)
        for bad in ("onclick", "onmouseover", "onfocus", "onload", "style", "javascript", "alert", "url("):
            self.assertNotIn(bad, out.lower(), bad)

    def test_javascript_and_data_hrefs_removed_but_http_kept(self):
        raw = (
            '<p><a href="javascript:alert(1)">脚本链接</a>'
            '<a href="JaVaScRiPt:alert(2)">大写脚本</a>'
            '<a href="jav&#x61;script:alert(3)">实体脚本</a>'
            '<a href="data:text/html;base64,PHNjcmlwdD4=">数据链接</a>'
            '<a href="vbscript:msgbox(1)">vb</a>'
            '<a href="/relative/path">相对链接</a>'
            '<a href="https://example.com/a?x=1&amp;y=2" onclick="evil()" target="_self" rel="opener">官网链接</a></p>'
        )
        out = bid_service.sanitize_section_html(raw)
        self.assertIsNotNone(out)
        self.assertEqual(out.count("<a"), 7)
        self.assertEqual(out.count("href="), 1)
        self.assertIn("脚本链接</a>", out)
        for bad in ("javascript", "data:text", "vbscript", "/relative/path", "_self", 'rel="opener"', "onclick", "evil"):
            self.assertNotIn(bad, out.lower(), bad)
        self.assertIn('href="https://example.com/a?x=1&amp;y=2"', out)
        self.assertIn('target="_blank"', out)
        self.assertIn('rel="noopener noreferrer"', out)

    def test_tag_whitelist_and_unknown_tags_keep_text(self):
        raw = (
            '<img src="x" onerror="alert(1)"><h5>五级标题</h5><font color="red">字体文本</font>'
            '<article>文章文本</article><p class="lead" id="ok_1" data-x="1" title="t">段落</p>'
        )
        out = bid_service.sanitize_section_html(raw)
        self.assertIsNotNone(out)
        self.assertNotIn("<img", out)
        self.assertNotIn("<h5", out)
        self.assertNotIn("<font", out)
        self.assertNotIn("<article", out)
        self.assertNotIn("onerror", out)
        self.assertNotIn("data-x", out)
        self.assertNotIn("title=", out)
        self.assertIn("五级标题", out)
        self.assertIn("字体文本", out)
        self.assertIn("文章文本", out)
        self.assertIn('<p class="lead" id="ok_1">段落</p>', out)

    def test_table_attributes(self):
        raw = '<table><thead><tr><th colspan="2">表头</th></tr></thead><tbody><tr><td rowspan="3" colspan="2" style="x">单元格</td><td colspan="abc">坏值</td></tr></tbody></table>'
        out = bid_service.sanitize_section_html(raw)
        self.assertIsNotNone(out)
        self.assertIn('<th colspan="2">表头</th>', out)
        self.assertIn('<td rowspan="3" colspan="2">单元格</td>', out)
        self.assertIn("<td>坏值</td>", out)
        self.assertNotIn("style", out)

    def test_document_wrappers_stripped_content_kept(self):
        raw = "<!doctype html><html><head><title>标题文字</title></head><body><h3>小节</h3><p>正文</p></body></html>"
        out = bid_service.sanitize_section_html(raw)
        self.assertIsNotNone(out)
        for bad in ("<!doctype", "<html", "</html", "<head", "<body", "</body", "<title"):
            self.assertNotIn(bad, out.lower(), bad)
        self.assertIn("<h3>小节</h3>", out)
        self.assertIn("<p>正文</p>", out)

    def test_entities_escaped_and_tags_balanced(self):
        out = bid_service.sanitize_section_html("<p>1 &lt; 2 &amp; 3 &gt; 2 &nbsp; 结尾</p><p>未闭合")
        self.assertIsNotNone(out)
        self.assertIn("1 &lt; 2 &amp; 3 &gt; 2", out)
        self.assertTrue(out.endswith("</p>"))
        self.assertEqual(out.count("<p>"), out.count("</p>"))
        # raw text that looks like a tag is escaped, never emitted as markup
        out2 = bid_service.sanitize_section_html("<p>普通文字 &lt;script&gt;alert(1)&lt;/script&gt;</p>")
        self.assertIsNotNone(out2)
        self.assertNotIn("<script", out2.lower())
        self.assertIn("&lt;script&gt;", out2)

    def test_comments_dropped_and_unclosed_tags_closed(self):
        out = bid_service.sanitize_section_html("<p>正文<!-- 注释内容 -->继续</p><ul><li>条目一<li>条目二</ul>")
        self.assertIsNotNone(out)
        self.assertNotIn("注释内容", out)
        self.assertIn("<li>条目一</li>", out)
        self.assertIn("<li>条目二</li>", out)
        self.assertEqual(out.count("<ul>"), out.count("</ul>"))

    def test_empty_or_only_active_content_returns_none(self):
        for raw in (
            "", "   ", None, 123, [], {},
            "<script>alert(1)</script>",
            "<style>p{}</style><script>x</script>",
            "<p></p>", "<p>   </p>", "<hr>", "<br><br>",
            "<!-- just a comment -->",
            '<img src="x" onerror="alert(1)">',
            "<iframe src='https://example.com'>only frame</iframe>",
        ):
            with self.subTest(raw=raw):
                self.assertIsNone(bid_service.sanitize_section_html(raw))

    def test_unknown_wrapper_text_survives_but_plain_text_has_no_text_tag(self):
        out = bid_service.sanitize_section_html("<span>只有行内文字没有块级正文标签的三十个字符以上的内容</span>")
        self.assertIsNotNone(out)
        self.assertFalse(bid_service._has_text_tag(out))
        self.assertTrue(bid_service._has_text_tag("<p>段落</p>"))
        self.assertTrue(bid_service._has_text_tag('<h3 class="x">标题</h3>'))
        self.assertTrue(bid_service._has_text_tag("<ul><li>条目</li></ul>"))


# ---------------------------------------------------------------------------
# Pure function tests: outline normalisation
# ---------------------------------------------------------------------------


class NormalizeOutlineTests(unittest.TestCase):
    def test_basic_normalisation_and_defaults(self):
        raw = [
            {"id": "ch1", "title": "项目理解", "summary": "摘要", "points": ["要点一", "要点二"], "score": 40, "words": 1000, "required": True},
            {"title": "无 id 章节"},
        ]
        out = bid_service.normalize_outline(raw)
        self.assertEqual([s["id"] for s in out], ["ch1", "ch2"])
        self.assertEqual(out[0]["title"], "项目理解")
        self.assertEqual(out[0]["score"], 40)
        self.assertEqual(out[0]["words"], 1000)
        self.assertTrue(out[0]["required"])
        self.assertEqual(out[0]["points"], ["要点一", "要点二"])
        self.assertEqual(out[1]["summary"], "")
        self.assertEqual(out[1]["points"], [])
        self.assertEqual(out[1]["score"], 0)
        self.assertEqual(out[1]["words"], 1200)
        self.assertFalse(out[1]["required"])
        self.assertEqual(set(out[0]), {"id", "title", "summary", "points", "score", "words", "required"})

    def test_missing_or_blank_title_skipped_and_ids_stay_unique(self):
        raw = [
            {"id": "ch1", "title": ""},
            {"id": "ch1", "title": "第一章"},
            "第二章字符串标题",
            {"id": "ch2", "title": "重复 id"},
            {"id": "bad id!", "title": "非法 id"},
            {"id": "ch1", "title": "再次重复"},
        ]
        out = bid_service.normalize_outline(raw)
        titles = [s["title"] for s in out]
        self.assertEqual(titles, ["第一章", "第二章字符串标题", "重复 id", "非法 id", "再次重复"])
        ids = [s["id"] for s in out]
        self.assertEqual(ids, ["ch1", "ch2", "ch3", "ch4", "ch5"])
        self.assertEqual(len(ids), len(set(ids)))
        for sid in ids:
            self.assertRegex(sid, r"^[a-zA-Z0-9_-]{1,32}$")
        # the explicit duplicate "ch2" on "重复 id" was regenerated to ch3
        self.assertEqual(out[2]["title"], "重复 id")
        self.assertEqual(out[2]["id"], "ch3")

    def test_clamps_lengths_and_counts(self):
        long_title = "标" * 300
        long_summary = "要" * 600
        raw = [{
            "id": "s_1-a", "title": long_title, "summary": long_summary,
            "points": [f"要点{i}" + "x" * 250 for i in range(12)],
            "score": 150, "words": 99999, "required": "是",
        }]
        out = bid_service.normalize_outline(raw)
        sec = out[0]
        self.assertEqual(sec["id"], "s_1-a")
        self.assertLessEqual(len(sec["title"]), 120)
        self.assertLessEqual(len(sec["summary"]), 400)
        self.assertEqual(len(sec["points"]), 8)
        self.assertTrue(all(len(p) <= 200 for p in sec["points"]))
        self.assertEqual(sec["score"], 100)
        self.assertEqual(sec["words"], 20000)
        self.assertTrue(sec["required"])

        low = bid_service.normalize_outline([{"title": "t", "score": -20, "words": 50}])[0]
        self.assertEqual(low["score"], 0)
        self.assertEqual(low["words"], 200)
        text_score = bid_service.normalize_outline([{"title": "t", "score": "12分", "words": "约 1500 字"}])[0]
        self.assertEqual(text_score["score"], 12)
        self.assertEqual(text_score["words"], 1500)
        bad_words = bid_service.normalize_outline([{"title": "t", "words": "很多"}])[0]
        self.assertEqual(bad_words["words"], 1200)

    def test_max_fourteen_sections(self):
        raw = [{"title": f"第{i}章"} for i in range(1, 21)]
        out = bid_service.normalize_outline(raw)
        self.assertEqual(len(out), 14)
        self.assertEqual(out[-1]["title"], "第14章")

    def test_non_list_input_returns_empty(self):
        for raw in (None, "", "not a list", 123, {}, {"sections": "nope"}):
            with self.subTest(raw=raw):
                self.assertEqual(bid_service.normalize_outline(raw), [])
        # a dict carrying sections is accepted
        out = bid_service.normalize_outline({"sections": [{"title": "来自 dict"}]})
        self.assertEqual(out[0]["title"], "来自 dict")


# ---------------------------------------------------------------------------
# Pure function tests: review computation
# ---------------------------------------------------------------------------


def _html_with_chars(count: int) -> str:
    return "<p>" + ("字" * count) + "</p>"


class ComputeReviewTests(unittest.TestCase):
    def test_covered_partial_gap_scores_and_coverage(self):
        outline = [
            {"id": "ch1", "title": "理解", "score": 20, "words": 1000},
            {"id": "ch2", "title": "方案", "score": 15, "words": 1000},
            {"id": "ch3", "title": "团队", "score": 25, "words": 1000},
            {"id": "ch4", "title": "报价", "score": 40, "words": 1000},
        ]
        html_map = {
            "ch1": _html_with_chars(700),   # 70% -> covered (20)
            "ch2": _html_with_chars(400),   # 40% -> partial (round(7.5) = 8)
            "ch3": _html_with_chars(100),   # 10% -> gap
            "ch4": "",                      # 0% -> gap
        }
        review = bid_service.compute_review(outline, html_map, {})
        states = [s["state"] for s in review["sections"]]
        self.assertEqual(states, ["covered", "partial", "gap", "gap"])
        self.assertEqual(review["totalScore"], 100)
        self.assertEqual(review["coveredScore"], 20 + round(0.5 * 15))
        self.assertEqual(review["coveredScore"], 28)
        self.assertEqual(review["coverage"], 28)
        self.assertEqual(review["totalWords"], 1200)
        self.assertEqual(review["targetWords"], 4000)
        self.assertEqual(review["sections"][0]["words"], 700)
        self.assertEqual(review["sections"][1]["target"], 1000)
        self.assertEqual([g["sectionId"] for g in review["gaps"]], ["ch2", "ch3", "ch4"])
        for gap in review["gaps"]:
            self.assertIn("目标约 1000 字，已写", gap["note"])
            self.assertIn("%", gap["note"])
            self.assertEqual(gap["target"], 1000)
        self.assertEqual(review["gaps"][0]["state"], "partial")
        self.assertEqual(review["gaps"][1]["state"], "gap")

    def test_word_count_ignores_tags_and_whitespace_and_unescapes(self):
        outline = [{"id": "ch1", "title": "t", "score": 10, "words": 200}]
        html_map = {"ch1": "<h3>标题</h3>\n<p>你好 世界 &amp; 测试</p>\n<p>&nbsp;</p>"}
        review = bid_service.compute_review(outline, html_map, None)
        # visible text: 标题(2) + 你好世界&测试(7) = 9; tags, whitespace and &nbsp; do not count
        self.assertEqual(review["sections"][0]["words"], 9)
        self.assertEqual(review["totalWords"], 9)
        self.assertEqual(review["sections"][0]["state"], "gap")

    def test_threshold_boundaries(self):
        outline = [{"id": "ch1", "title": "t", "score": 10, "words": 1000}]
        self.assertEqual(bid_service.compute_review(outline, {"ch1": _html_with_chars(600)}, {})["sections"][0]["state"], "covered")
        self.assertEqual(bid_service.compute_review(outline, {"ch1": _html_with_chars(599)}, {})["sections"][0]["state"], "partial")
        self.assertEqual(bid_service.compute_review(outline, {"ch1": _html_with_chars(300)}, {})["sections"][0]["state"], "partial")
        self.assertEqual(bid_service.compute_review(outline, {"ch1": _html_with_chars(299)}, {})["sections"][0]["state"], "gap")

    def test_target_uses_given_words_without_clamping(self):
        outline = [{"id": "ch1", "title": "t", "score": 10, "words": 100}]
        review = bid_service.compute_review(outline, {"ch1": _html_with_chars(60)}, {})
        self.assertEqual(review["sections"][0]["target"], 100)
        self.assertEqual(review["sections"][0]["state"], "covered")
        self.assertEqual(bid_service.compute_review(outline, {"ch1": _html_with_chars(59)}, {})["sections"][0]["state"], "partial")
        self.assertEqual(bid_service.compute_review(outline, {"ch1": _html_with_chars(30)}, {})["sections"][0]["state"], "partial")
        self.assertEqual(bid_service.compute_review(outline, {"ch1": _html_with_chars(29)}, {})["sections"][0]["state"], "gap")
        missing_words = bid_service.compute_review([{"id": "ch1", "title": "t", "score": 10}], {}, {})
        self.assertEqual(missing_words["sections"][0]["target"], 1200)

    def test_zero_total_score_gives_full_coverage(self):
        outline = [
            {"id": "ch1", "title": "无分值一", "words": 1000},
            {"id": "ch2", "title": "无分值二", "words": 1000},
        ]
        review = bid_service.compute_review(outline, {"ch1": "<p>短</p>"}, {})
        self.assertEqual(review["totalScore"], 0)
        self.assertEqual(review["coveredScore"], 0)
        self.assertEqual(review["coverage"], 100)
        self.assertEqual([s["state"] for s in review["sections"]], ["gap", "gap"])
        self.assertEqual(len(review["gaps"]), 2)

    def test_qualifications_static_checklist(self):
        review = bid_service.compute_review([{"id": "ch1", "title": "t", "score": 10, "words": 1000}], {}, {})
        quals = review["qualifications"]
        self.assertEqual(len(quals), 5)
        for item in quals:
            self.assertFalse(item["checked"])
            self.assertTrue(item["name"])
            self.assertTrue(item["note"])
        self.assertEqual(quals[0]["name"], "营业执照 / 法人证明")
        # a fresh copy is returned (mutating the review must not change the constant)
        quals[0]["name"] = "changed"
        self.assertEqual(bid_service.QUALIFICATIONS[0]["name"], "营业执照 / 法人证明")

    def test_empty_outline(self):
        review = bid_service.compute_review([], {}, {})
        self.assertEqual(review["coverage"], 100)
        self.assertEqual(review["sections"], [])
        self.assertEqual(review["gaps"], [])
        self.assertEqual(review["totalWords"], 0)
        self.assertEqual(review["targetWords"], 0)


# ---------------------------------------------------------------------------
# Pure function tests: templates
# ---------------------------------------------------------------------------


def _sample_bid_data(ratio: str = "97%", budget="1200000", template_id: str = "bid-gov"):
    template = next(t for t in bid_templates.BID_TEMPLATES if t["id"] == template_id)
    fields = {
        "projectName": "2027 年度会务服务采购项目",
        "purchaser": "杭州市西湖风景名胜区管理委员会",
        "bidDeadline": "2027-01-15",
        "bidType": "技术标",
        "budget": budget,
        "bidder": "浙江远行文旅有限公司",
        "serviceScope": "开闭幕式与会务全流程执行",
        "notes": "近三年同类业绩\n项目负责人须全程到场",
    }
    options = {"quoteRatio": ratio, "depth": "详尽", "focus": "智慧会务与应急预案"}
    outline = [
        {"id": "ch1", "title": "项目理解与总体方案", "summary": "读懂采购需求，给出总体服务理念", "points": ["采购背景与需求理解", "总体思路与架构"], "score": 40, "words": 1000, "required": True},
        {"id": "ch2", "title": "会务服务流程与实施方案", "summary": "从会前筹备到会中执行、会后收尾的全流程方案", "points": ["会前筹备", "会中执行", "会后收尾"], "score": 60, "words": 1000},
    ]
    chapters_html = {
        "ch1": "<h3>一、需求理解</h3><p>本章正文标记-CH1-UNIQUE 我们逐条响应招标需求。</p><p>" + "本" * 700 + "</p>",
        "ch2": "<h3>二、实施流程</h3><p>本章正文标记-CH2-UNIQUE 会前、会中、会后三段式推进。</p><p>" + "方" * 700 + "</p>",
    }
    review = bid_service.compute_review(outline, chapters_html, fields)
    chapters = []
    for index, sec in enumerate(outline, start=1):
        chapters.append({**sec, "no": index, "html": chapters_html[sec["id"]]})
    outline_rows = [{**sec, "no": index} for index, sec in enumerate(outline, start=1)]
    amount = bid_templates.quote_amount(fields.get("budget"), ratio)
    return {
        "title": "2027 年度会务服务采购项目 技术标",
        "templateId": template_id,
        "templateName": template["name"],
        "fields": fields,
        "options": options,
        "quoteRatio": ratio,
        "outline": outline_rows,
        "chapters": chapters,
        "quote": {"budget": fields.get("budget"), "ratio": ratio, "amount": amount},
        "review": review,
        "generatedAt": "2026-12-27T23:30:00+08:00",
    }


class BidTemplateTests(unittest.TestCase):
    def test_catalog_has_three_templates(self):
        self.assertEqual([t["id"] for t in bid_templates.BID_TEMPLATES], ["bid-gov", "bid-tourism", "bid-eng"])
        self.assertEqual([t["name"] for t in bid_templates.BID_TEMPLATES], ["政务会务", "文旅活动", "工程咨询"])
        for item in bid_templates.BID_TEMPLATES:
            self.assertTrue(item["description"])
            self.assertTrue(item["previewUrl"].startswith("/bid-templates/") and item["previewUrl"].endswith(".svg"))
            self.assertTrue(item["palette"])
        self.assertTrue(bid_templates.BID_TEMPLATES[0]["recommended"])
        self.assertFalse(bid_templates.BID_TEMPLATES[1]["recommended"])
        self.assertFalse(bid_templates.BID_TEMPLATES[2]["recommended"])
        self.assertEqual(
            [t["previewUrl"] for t in bid_templates.BID_TEMPLATES],
            ["/bid-templates/bid-gov.svg", "/bid-templates/bid-tourism.svg", "/bid-templates/bid-eng.svg"],
        )

    def test_each_template_renders_self_contained_document(self):
        palette_markers = {"bid-gov": "#14365c", "bid-tourism": "#0f766e", "bid-eng": "#1f2a37"}
        for template_id in ("bid-gov", "bid-tourism", "bid-eng"):
            with self.subTest(template=template_id):
                data = _sample_bid_data(template_id=template_id)
                html_text = bid_templates.render_bid(template_id, data)
                lower = html_text.lower()
                self.assertTrue(lower.startswith("<!doctype html>"))
                self.assertIn('<html lang="zh-CN">', html_text)
                self.assertIn("<title>", html_text)
                self.assertIn("<style>", html_text)
                self.assertIn("</style>", html_text)
                self.assertIn("</html>", lower)
                self.assertLess(len(html_text), 250000)
                self.assertGreater(len(html_text), 5000)
                # self-contained: no scripts, no external resources, no imports
                for bad in ("<script", "<link", "<img", "<iframe", "@import", "url(http", "http://", "https://"):
                    self.assertNotIn(bad, lower, bad)
                # structure
                for must in ("投标文件", "目录", "投标函", "资格与符合性自查表", "评分索引表", "报价响应", "服务承诺与质量保障", "编制依据与项目信息"):
                    self.assertIn(must, html_text, must)
                self.assertIn(palette_markers[template_id], lower)
                # chapters, toc anchors, chapter body inserted verbatim
                self.assertIn("项目理解与总体方案", html_text)
                self.assertIn("会务服务流程与实施方案", html_text)
                self.assertIn('<a href="#chapter-1">', html_text)
                self.assertIn('<a href="#chapter-2">', html_text)
                self.assertIn('id="chapter-1"', html_text)
                self.assertIn('id="chapter-2"', html_text)
                self.assertIn("本章正文标记-CH1-UNIQUE", html_text)
                self.assertIn("<h3>一、需求理解</h3>", html_text)
                self.assertIn("本章正文标记-CH2-UNIQUE", html_text)
                # review tables + qualifications
                self.assertIn("营业执照 / 法人证明", html_text)
                self.assertIn("待核对", html_text)
                self.assertIn("已覆盖", html_text)
                self.assertIn("40", html_text)
                self.assertIn("60", html_text)
                # quote: budget * ratio
                self.assertIn("¥1,200,000", html_text)
                self.assertIn("97%", html_text)
                self.assertIn("¥1,164,000", html_text)
                self.assertIn("报价为根据预算与折扣系数的自动计算草稿，以最终商务决策为准", html_text)
                # disclaimer + generated time + option/field display
                self.assertIn("本投标文件由 AI 辅助编制为初稿", html_text)
                self.assertIn("请对照招标文件逐项人工核对后签章提交", html_text)
                self.assertIn("2026-12-27", html_text)
                self.assertIn("编制深度", html_text)
                self.assertIn("详尽", html_text)
                self.assertIn("智慧会务与应急预案", html_text)
                self.assertIn("开闭幕式与会务全流程执行", html_text)
                self.assertIn("2027-01-15", html_text)
                self.assertIn("浙江远行文旅有限公司", html_text)
                self.assertIn("以上为通用模板条款建议", html_text)

    def test_templates_are_visually_distinct(self):
        outputs = {tid: bid_templates.render_bid(tid, _sample_bid_data(template_id=tid)) for tid in ("bid-gov", "bid-tourism", "bid-eng")}
        self.assertIn("bid-theme-gov", outputs["bid-gov"])
        self.assertIn("bid-theme-tourism", outputs["bid-tourism"])
        self.assertIn("bid-theme-eng", outputs["bid-eng"])
        for tid, text in outputs.items():
            self.assertIn("bid-theme-" + tid.split("-")[1], text)
        self.assertEqual(len(set(outputs.values())), 3)

    def test_unknown_template_falls_back_to_gov(self):
        data = _sample_bid_data()
        gov = bid_templates.render_bid("bid-gov", data)
        self.assertEqual(bid_templates.render_bid("no-such-template", data), gov)
        self.assertEqual(bid_templates.render_bid("", data), gov)
        self.assertEqual(bid_templates.render_bid("BID-GOV", data), gov)
        self.assertIn("bid-theme-gov", bid_templates.render_bid("???", data))

    def test_xss_probe_is_escaped_in_all_templates(self):
        for template_id in ("bid-gov", "bid-tourism", "bid-eng"):
            with self.subTest(template=template_id):
                data = _sample_bid_data(template_id=template_id)
                data["title"] = '<script>alert("title")</script> 标书'
                data["fields"] = {
                    **data["fields"],
                    "projectName": '<img src=x onerror=alert(1)> 项目',
                    "purchaser": '</p><script>alert("purchaser")</script>',
                    "bidder": '"><svg onload=alert(1)>',
                    "serviceScope": '</dd></dl><img src=x onerror=alert(1)><iframe src="https://evil.example"></iframe>',
                    "notes": "普通备注",
                }
                data["chapters"][0]["summary"] = '<b onclick="x()">摘要</b><script>bad()</script>'
                data["chapters"][0]["points"] = ['<img src=x onerror=alert(2)> 要点']
                data["options"] = {**data["options"], "focus": '<script>focus()</script>'}
                html_text = bid_templates.render_bid(template_id, data)
                lower = html_text.lower()
                for bad in ("<script", "<img", "<svg", "<iframe", "<b onclick", "<iframe src"):
                    self.assertNotIn(bad, lower, bad)
                # any onerror / onload / onclick text can only survive as escaped plain text, never inside a tag
                self.assertIsNone(re.search(r"<[^>]*\son[a-z]+\s*=", lower))
                self.assertIsNone(re.search(r"<[^>]*\sstyle\s*=", lower))
                self.assertNotIn("<p onclick", lower)
                self.assertNotIn("<b onclick", lower)
                self.assertIn("&lt;script&gt;alert(&quot;title&quot;)&lt;/script&gt;", html_text)
                self.assertIn("&lt;img src=x onerror=alert(1)&gt;", html_text)
                self.assertIn("&lt;svg onload=alert(1)&gt;", html_text)
                self.assertIn("&lt;iframe", html_text)
                # the only script-ish text is escaped; still exactly one real <style> block
                self.assertEqual(lower.count("<style"), 1)
                self.assertEqual(lower.count("</style>"), 1)

    def test_quote_amount_by_ratio(self):
        self.assertEqual(bid_templates.quote_amount(1200000, "97%"), 1164000)
        self.assertEqual(bid_templates.quote_amount("1200000", "94%"), 1128000)
        self.assertEqual(bid_templates.quote_amount("1,200,000", "100%"), 1200000)
        self.assertEqual(bid_templates.quote_amount("120 万元", "90%"), 1080000)
        self.assertEqual(bid_templates.quote_amount(1200000, 0.97), 1164000)
        self.assertEqual(bid_templates.quote_amount(1000, "90.5%"), 905)
        self.assertEqual(bid_templates.quote_amount(1001, "97%"), 970.97)
        self.assertIsNone(bid_templates.quote_amount("待定", "97%"))
        self.assertIsNone(bid_templates.quote_amount(1200000, "不是百分比"))
        self.assertIsNone(bid_templates.quote_amount(1200000, "0%"))
        self.assertIsNone(bid_templates.quote_amount(None, "97%"))
        self.assertIsNone(bid_templates.quote_amount(True, "97%"))

    def test_ratio_changes_rendered_amount_and_non_numeric_budget(self):
        html_94 = bid_templates.render_bid("bid-tourism", _sample_bid_data(ratio="94%"))
        self.assertIn("94%", html_94)
        self.assertIn("¥1,128,000", html_94)
        self.assertNotIn("¥1,164,000", html_94)

        data = _sample_bid_data(ratio="97%", budget="预算以招标文件为准")
        html_text = bid_templates.render_bid("bid-eng", data)
        self.assertIn("预算以招标文件为准", html_text)
        self.assertIn("97%", html_text)
        self.assertIn("待确认", html_text)
        self.assertIn("报价为根据预算与折扣系数的自动计算草稿", html_text)

    def test_missing_data_degrades_gracefully(self):
        html_text = bid_templates.render_bid("bid-gov", {})
        self.assertTrue(html_text.startswith("<!doctype html>"))
        self.assertIn("投标文件", html_text)
        self.assertIn("100%", html_text)  # default quote ratio
        self.assertIn("待确认", html_text)  # unknown budget -> no computed amount
        html_none = bid_templates.render_bid("bid-gov", None)  # type: ignore[arg-type]
        self.assertTrue(html_none.startswith("<!doctype html>"))

    def test_empty_gaps_renders_manual_review_placeholder_and_checklist_items(self):
        data = _sample_bid_data()
        review = data["review"]
        self.assertEqual(review["gaps"], [])
        blocks = bid_service.build_review_blocks({"_id": "bid_abcdef012345", "outline": data["outline"]}, review)
        for block in blocks:
            validated = block_hub.validate_block(block)
            self.assertEqual(validated["state"], "done")
        by_type = {b["type"]: b for b in blocks}
        self.assertEqual(len(by_type["risk-list"]["payload"]["items"]), 1)
        self.assertEqual(by_type["risk-list"]["payload"]["items"][0]["level"], "low")
        self.assertEqual(by_type["risk-list"]["payload"]["items"][0]["clause"], "人工复核")
        self.assertEqual(len(by_type["checklist"]["payload"]["items"]), 5)
        self.assertTrue(all(item["checked"] is False for item in by_type["checklist"]["payload"]["items"]))
        self.assertEqual(by_type["metrics"]["payload"]["items"][0]["value"], f'{review["coverage"]}%')
        self.assertEqual(len(by_type["table"]["payload"]["rows"]), 2)


# ---------------------------------------------------------------------------
# In-memory fakes for the async flow
# ---------------------------------------------------------------------------


def _matches(doc: dict, query: dict) -> bool:
    return all(doc.get(key) == value for key, value in query.items())


class FakeCollection:
    def __init__(self):
        self.docs: dict[str, dict] = {}

    async def insert_one(self, doc):
        if doc["_id"] in self.docs:
            raise RuntimeError("duplicate key")
        self.docs[doc["_id"]] = copy.deepcopy(doc)

    async def find_one(self, query, *args, **kwargs):
        for doc in self.docs.values():
            if _matches(doc, query):
                return copy.deepcopy(doc)
        return None

    async def update_one(self, query, update, *args, **kwargs):
        for doc in self.docs.values():
            if _matches(doc, query):
                for key, value in (update.get("$set") or {}).items():
                    doc[key] = copy.deepcopy(value)
                return SimpleNamespace(matched_count=1, modified_count=1)
        return SimpleNamespace(matched_count=0, modified_count=0)

    async def delete_one(self, query, *args, **kwargs):
        for key, doc in list(self.docs.items()):
            if _matches(doc, query):
                del self.docs[key]
                return SimpleNamespace(deleted_count=1)
        return SimpleNamespace(deleted_count=0)


class BidFlowTests(unittest.TestCase):
    def setUp(self):
        self.jobs = FakeCollection()
        self.blocks: dict[str, dict] = {}
        self.ui_calls: list[dict] = []
        self.fail_ui = None
        self._orig_ui_block = bid_service.ui_block
        self._orig_get_block = block_hub.get_block
        self._orig_list_blocks = block_hub.list_blocks
        self._orig_jobs = bid_service._jobs
        bid_service.ui_block = self._fake_ui_block
        block_hub.get_block = self._fake_get_block
        block_hub.list_blocks = self._fake_list_blocks
        bid_service._jobs = lambda: self.jobs
        self.ctx = _ctx()

    def tearDown(self):
        bid_service.ui_block = self._orig_ui_block
        block_hub.get_block = self._orig_get_block
        block_hub.list_blocks = self._orig_list_blocks
        bid_service._jobs = self._orig_jobs

    # ---- fakes ------------------------------------------------------------
    async def _fake_ui_block(self, arguments, context):
        block = arguments.get("block")
        validated = block_hub.validate_block(block)  # raises on any invalid envelope
        self.ui_calls.append({
            "id": validated["id"], "type": validated["type"], "state": validated["state"],
            "meta": copy.deepcopy(validated["meta"]), "payload": copy.deepcopy(validated["payload"]),
        })
        if self.fail_ui is not None and self.fail_ui(validated):
            return {"success": False, "ok": False, "code": "invalid_block", "message": "fake ui_block failure"}
        stored = copy.deepcopy(validated)
        stored.update({
            "main_id": context.tenant_id, "user_id": context.user_id,
            "conversationId": context.conversation_id,
        })
        self.blocks[validated["id"]] = stored
        return {"success": True, "ok": True, "blockId": validated["id"], "type": validated["type"],
                "state": validated["state"], "seq": 1, "version": 1,
                "__movo_ui": {"v": 2, "type": "block", "blockId": validated["id"]}}

    async def _fake_get_block(self, block_id):
        doc = self.blocks.get(block_id)
        return copy.deepcopy(doc) if doc is not None else None

    async def _fake_list_blocks(self, conversation_id, *, principal=None, main_id="", user_id=None, limit=200):
        return [
            copy.deepcopy(doc) for doc in self.blocks.values()
            if doc.get("conversationId") == conversation_id and doc.get("main_id") == main_id
            and (user_id is None or doc.get("user_id") == user_id)
        ][:limit]

    # ---- helpers ----------------------------------------------------------
    def run_async(self, coro):
        return asyncio.run(coro)

    def put_drawer(self, *, block_id="bid_config_drawer_test", state="submitted", response=None,
                   values=None, user="u1", tenant="t1", conversation="c1"):
        if values is None:
            values = {
                "templateId": "bid-tourism",
                "options": {"quoteRatio": "94%", "depth": "详尽", "focus": "文旅创意与执行"},
                "fields": {
                    "projectName": "西湖文旅节会务项目", "purchaser": "西湖管委会",
                    "bidDeadline": "2027-01-15", "bidType": "技术标", "budget": 1200000,
                    "bidder": "远行文旅有限公司", "serviceScope": "开闭幕式与会务执行",
                    "notes": "近三年同类业绩",
                },
            }
        doc = {
            "id": block_id, "type": "config-drawer", "state": state,
            "main_id": tenant, "user_id": user, "conversationId": conversation,
            "payload": {"steps": []}, "meta": {"title": "标书配置"},
        }
        if response is None and state == "submitted":
            response = {"actionKey": "submit", "values": values}
        if response is not None:
            doc["response"] = response
        self.blocks[block_id] = doc
        return doc

    def put_outline(self, *, block_id="bid_outline_test", state="submitted", action="confirm",
                    decision="confirm", sections=None, payload=None, user="u1", tenant="t1", conversation="c1"):
        if sections is None:
            sections = [
                {"id": "ch1", "title": "项目理解", "summary": "理解采购需求", "points": ["背景", "目标"], "score": 40, "words": 1000},
                {"id": "ch2", "title": "实施方案", "summary": "全流程实施方案", "points": ["会前", "会中", "会后"], "score": 60, "words": 1000},
            ]
        if payload is None:
            payload = {"title": "标书大纲", "templateId": "bid-tourism", "templateName": "文旅活动", "sections": sections}
        doc = {
            "id": block_id, "type": "outline-plan", "state": state,
            "main_id": tenant, "user_id": user, "conversationId": conversation,
            "payload": payload, "meta": {"title": "标书大纲"},
        }
        if state == "submitted":
            values = {}
            if decision is not None:
                values["decision"] = decision
            doc["response"] = {"actionKey": action, "values": values}
        self.blocks[block_id] = doc
        return doc

    def start_job(self, **kwargs):
        self.put_drawer()
        self.put_outline()
        result = self.run_async(bid_service.bid_start(kwargs, self.ctx))
        self.assertTrue(result.get("success"), result)
        return result

    @staticmethod
    def chapter_html(marker: str, filler: int = 700) -> str:
        return f"<h3>{marker}小节标题</h3><p>{'本' * filler}</p><ul><li>要点一</li><li>要点二</li></ul>"

    # ---- bid_start gates --------------------------------------------------
    def test_start_refuses_when_drawer_missing(self):
        self.put_outline()
        result = self.run_async(bid_service.bid_start({}, self.ctx))
        self.assertFalse(result["success"])
        self.assertEqual(result["code"], "config_drawer_not_found")
        self.assertTrue(result["message"])
        self.assertTrue(result["next"])
        self.assertEqual(self.jobs.docs, {})
        self.assertEqual(self.ui_calls, [])

    def test_start_refuses_unsubmitted_drawer(self):
        self.put_drawer(state="pending", response=None)
        self.put_outline()
        result = self.run_async(bid_service.bid_start({}, self.ctx))
        self.assertFalse(result["success"])
        self.assertEqual(result["code"], "config_drawer_not_submitted")
        self.assertEqual(self.jobs.docs, {})
        self.assertEqual(self.ui_calls, [])

    def test_start_refuses_foreign_drawer(self):
        self.put_drawer(user="someone-else")
        self.put_outline()
        result = self.run_async(bid_service.bid_start({"drawerBlockId": "bid_config_drawer_test"}, self.ctx))
        self.assertFalse(result["success"])
        self.assertEqual(result["code"], "config_drawer_not_found")
        self.assertEqual(self.jobs.docs, {})

    def test_start_refuses_without_outline_block(self):
        self.put_drawer()
        result = self.run_async(bid_service.bid_start({}, self.ctx))
        self.assertFalse(result["success"])
        self.assertEqual(result["code"], "outline_block_not_found")
        self.assertEqual(self.jobs.docs, {})
        self.assertEqual(self.ui_calls, [])

    def test_start_refuses_pending_outline(self):
        self.put_drawer()
        self.put_outline(state="pending")
        result = self.run_async(bid_service.bid_start({}, self.ctx))
        self.assertFalse(result["success"])
        self.assertEqual(result["code"], "outline_not_confirmed")
        self.assertEqual(self.jobs.docs, {})
        self.assertEqual(self.ui_calls, [])

    def test_start_refuses_revise_submission(self):
        self.put_drawer()
        self.put_outline(state="submitted", action="revise", decision=None)
        result = self.run_async(bid_service.bid_start({}, self.ctx))
        self.assertFalse(result["success"])
        self.assertEqual(result["code"], "outline_not_confirmed")
        self.assertEqual(self.jobs.docs, {})
        self.assertEqual(self.ui_calls, [])

    def test_start_refuses_confirm_action_with_revise_decision(self):
        self.put_drawer()
        self.put_outline(state="submitted", action="confirm", decision="revise")
        result = self.run_async(bid_service.bid_start({}, self.ctx))
        self.assertFalse(result["success"])
        self.assertEqual(result["code"], "outline_not_confirmed")
        self.assertEqual(self.jobs.docs, {})

    def test_start_requires_state_submitted_even_with_confirm_response(self):
        self.put_drawer()
        doc = self.put_outline(state="submitted")
        doc["state"] = "pending"
        result = self.run_async(bid_service.bid_start({}, self.ctx))
        self.assertFalse(result["success"])
        self.assertEqual(result["code"], "outline_not_confirmed")
        self.assertEqual(self.jobs.docs, {})

    def test_start_refuses_empty_outline(self):
        self.put_drawer()
        self.put_outline(payload={"sections": []})
        result = self.run_async(bid_service.bid_start({}, self.ctx))
        self.assertFalse(result["success"])
        self.assertEqual(result["code"], "outline_empty")
        self.assertEqual(self.jobs.docs, {})

    def test_start_refuses_explicit_foreign_outline(self):
        self.put_drawer()
        self.put_outline(user="someone-else")
        result = self.run_async(bid_service.bid_start({"outlineBlockId": "bid_outline_test"}, self.ctx))
        self.assertFalse(result["success"])
        self.assertEqual(result["code"], "outline_block_not_found")
        self.assertEqual(self.jobs.docs, {})

    # ---- bid_start happy paths ---------------------------------------------
    def test_start_creates_job_and_task_block(self):
        result = self.start_job()
        job_id = result["jobId"]
        task_id = result["taskBlockId"]
        self.assertTrue(job_id.startswith("bid_"))
        self.assertEqual(len(job_id), 16)
        self.assertTrue(task_id.startswith("bid_task_"))
        self.assertEqual(result["title"], "西湖文旅节会务项目 技术标")
        self.assertEqual(result["templateId"], "bid-tourism")
        self.assertEqual(result["templateName"], "文旅活动")
        self.assertEqual([s["id"] for s in result["outline"]], ["ch1", "ch2"])
        self.assertEqual(result["outline"][0], {"id": "ch1", "title": "项目理解", "score": 40, "words": 1000, "summary": "理解采购需求"})
        self.assertIn("bid_section", result["next"])
        self.assertIn("bid_finish", result["next"])
        # the progress task card is rendered as a block directive on bid_start
        self.assertEqual(result["__movo_ui"], {"v": 2, "type": "block", "blockId": task_id})
        self.assertNotIn("__movo_ui_extra", result)

        self.assertEqual(list(self.jobs.docs), [job_id])
        job = self.jobs.docs[job_id]
        self.assertEqual(job["main_id"], "t1")
        self.assertEqual(job["user_id"], "u1")
        self.assertEqual(job["conversation_id"], "c1")
        self.assertEqual(job["message_id"], "m1")
        self.assertEqual(job["template_id"], "bid-tourism")
        self.assertEqual(job["template_name"], "文旅活动")
        self.assertEqual(job["quote_ratio"], "94%")
        self.assertEqual(job["status"], "running")
        self.assertEqual(job["percent"], 6)
        self.assertEqual(job["task_block_id"], task_id)
        self.assertEqual(job["sections_html"], {})
        self.assertEqual(job["outline"][0]["points"], ["背景", "目标"])
        self.assertEqual(job["fields"]["projectName"], "西湖文旅节会务项目")
        self.assertEqual(job["fields"]["budget"], 1200000)
        self.assertEqual(job["options"], {"quoteRatio": "94%", "depth": "详尽", "focus": "文旅创意与执行"})
        self.assertIn("created_at", job)
        self.assertIn("updated_at", job)

        self.assertEqual(len(self.ui_calls), 1)
        call = self.ui_calls[0]
        self.assertEqual(call["id"], task_id)
        self.assertEqual(call["type"], "task")
        self.assertEqual(call["state"], "running")
        self.assertEqual(call["meta"]["title"], "编写标书")
        self.assertEqual(call["payload"]["percent"], 6)
        self.assertIn("准备编写：第 1 章 项目理解", call["payload"]["stage"])
        self.assertEqual(
            [(s["id"], s["status"]) for s in call["payload"]["sections"]],
            [("ch1", "running"), ("ch2", "pending")],
        )
        self.assertEqual(call["payload"]["chapters"], 2)
        # the block is also persisted in the fake block hub under the returned id
        self.assertIn(task_id, self.blocks)

    def test_start_accepts_confirm_without_decision_value(self):
        self.put_drawer()
        self.put_outline(decision=None)
        result = self.run_async(bid_service.bid_start({}, self.ctx))
        self.assertTrue(result["success"], result)
        self.assertEqual(len(self.jobs.docs), 1)

    def test_start_prefers_values_outline_over_payload(self):
        self.put_drawer()
        doc = self.put_outline()
        doc["response"]["values"]["outline"] = {
            "sections": [{"id": "edited", "title": "用户编辑后的章节", "score": 100, "words": 800}]
        }
        result = self.run_async(bid_service.bid_start({}, self.ctx))
        self.assertTrue(result["success"], result)
        self.assertEqual([s["id"] for s in result["outline"]], ["edited"])
        self.assertEqual(result["outline"][0]["title"], "用户编辑后的章节")

    def test_start_prefers_payload_outline_over_payload_sections(self):
        self.put_drawer()
        self.put_outline(payload={
            "sections": [{"id": "top", "title": "顶层章节"}],
            "outline": {"sections": [{"id": "nested", "title": "嵌套大纲章节"}]},
        })
        result = self.run_async(bid_service.bid_start({}, self.ctx))
        self.assertTrue(result["success"], result)
        self.assertEqual([s["id"] for s in result["outline"]], ["nested"])

    def test_start_supports_legacy_values_values_shape_and_template_fallbacks(self):
        self.put_drawer(state="submitted", response={
            "actionKey": "submit",
            "values": {
                "templateId": "bid-eng",
                "options": {"quoteRatio": "97%"},
                "values": {"projectName": "旧形状项目", "bidType": "商务标", "budget": "120 万元"},
            },
        })
        self.put_outline()
        result = self.run_async(bid_service.bid_start({}, self.ctx))
        self.assertTrue(result["success"], result)
        self.assertEqual(result["title"], "旧形状项目 商务标")
        self.assertEqual(result["templateId"], "bid-eng")
        job = self.jobs.docs[result["jobId"]]
        self.assertEqual(job["fields"]["projectName"], "旧形状项目")
        self.assertEqual(job["quote_ratio"], "97%")

        # templateId from fields; empty drawer fields -> default title + default template
        self.blocks.clear()
        self.put_drawer(block_id="bid_config_drawer_2", values={
            "fields": {"templateId": "bid-gov", "projectName": "来自字段模板"},
            "options": {},
        })
        self.put_outline(block_id="bid_outline_2")
        result2 = self.run_async(bid_service.bid_start({}, self.ctx))
        self.assertTrue(result2["success"], result2)
        self.assertEqual(result2["templateId"], "bid-gov")
        self.assertEqual(result2["title"], "来自字段模板 投标文件")
        self.assertEqual(self.jobs.docs[result2["jobId"]]["quote_ratio"], "100%")

        # explicit args.title + args.templateId override the drawer
        self.blocks.clear()
        self.put_drawer(block_id="bid_config_drawer_3", values={"templateId": "bid-gov", "fields": {}, "options": {}})
        self.put_outline(block_id="bid_outline_3")
        result3 = self.run_async(bid_service.bid_start({"title": "自定义标题", "templateId": "bid-eng"}, self.ctx))
        self.assertTrue(result3["success"], result3)
        self.assertEqual(result3["title"], "自定义标题")
        self.assertEqual(result3["templateId"], "bid-eng")
        self.assertEqual(self.jobs.docs[result3["jobId"]]["fields"], {})

    def test_start_default_title_when_fields_missing(self):
        self.put_drawer(state="submitted", response={"actionKey": "submit", "values": {"templateId": "bid-gov", "options": {}, "fields": {}}})
        self.put_outline()
        result = self.run_async(bid_service.bid_start({}, self.ctx))
        self.assertTrue(result["success"], result)
        self.assertEqual(result["title"], "投标项目 投标文件")
        self.assertEqual(result["templateId"], "bid-gov")
        self.assertEqual(result["templateName"], "政务会务")

    def test_start_uses_latest_submitted_outline(self):
        self.put_drawer()
        self.put_outline(block_id="bid_outline_old", sections=[{"id": "old1", "title": "旧大纲章节"}])
        self.put_outline(block_id="bid_outline_new", sections=[{"id": "new1", "title": "新大纲章节"}])
        result = self.run_async(bid_service.bid_start({}, self.ctx))
        self.assertTrue(result["success"], result)
        self.assertEqual([s["id"] for s in result["outline"]], ["new1"])

    def test_start_refuses_when_newest_outline_is_pending_after_revise(self):
        self.put_drawer()
        self.put_outline(block_id="bid_outline_v1", sections=[{"id": "v1", "title": "旧已确认章节"}])
        self.put_outline(block_id="bid_outline_v2", state="pending", sections=[{"id": "v2", "title": "修订后待确认章节"}])
        # the newest outline is pending: an older confirmed outline must NOT satisfy the gate
        result = self.run_async(bid_service.bid_start({}, self.ctx))
        self.assertFalse(result["success"])
        self.assertEqual(result["code"], "outline_not_confirmed")
        self.assertEqual(self.jobs.docs, {})
        self.assertEqual(self.ui_calls, [])
        # once the newest outline is confirmed it is the one used
        doc = self.blocks["bid_outline_v2"]
        doc["state"] = "submitted"
        doc["response"] = {"actionKey": "confirm", "values": {"decision": "confirm"}}
        result2 = self.run_async(bid_service.bid_start({}, self.ctx))
        self.assertTrue(result2["success"], result2)
        self.assertEqual([s["id"] for s in result2["outline"]], ["v2"])

    def test_start_block_write_failure_cleans_up_job(self):
        self.put_drawer()
        self.put_outline()
        self.fail_ui = lambda block: block["type"] == "task"
        result = self.run_async(bid_service.bid_start({}, self.ctx))
        self.assertFalse(result["success"])
        self.assertEqual(result["code"], "block_write_failed")
        self.assertEqual(self.jobs.docs, {})
        self.assertEqual(len(self.ui_calls), 1)

    # ---- bid_section ------------------------------------------------------
    def test_section_requires_existing_running_job(self):
        result = self.run_async(bid_service.bid_section({"jobId": "bid_missing", "sectionId": "ch1", "html": self.chapter_html("x")}, self.ctx))
        self.assertFalse(result["success"])
        self.assertEqual(result["code"], "job_not_found")

        started = self.start_job()
        foreign = _ctx(user="u2")
        result = self.run_async(bid_service.bid_section({"jobId": started["jobId"], "sectionId": "ch1", "html": self.chapter_html("x")}, foreign))
        self.assertFalse(result["success"])
        self.assertEqual(result["code"], "job_not_found")

    def test_section_html_validation(self):
        started = self.start_job()
        job_id = started["jobId"]

        short = self.run_async(bid_service.bid_section({"jobId": job_id, "sectionId": "ch1", "html": "<p>太短</p>"}, self.ctx))
        self.assertFalse(short["success"])
        self.assertEqual(short["code"], "html_too_short")

        too_long = self.run_async(bid_service.bid_section({"jobId": job_id, "sectionId": "ch1", "html": "<p>" + "字" * 30000 + "</p>"}, self.ctx))
        self.assertFalse(too_long["success"])
        self.assertEqual(too_long["code"], "html_too_long")

        script_only = self.run_async(bid_service.bid_section({"jobId": job_id, "sectionId": "ch1", "html": "<script>alert('a long script payload here')</script><style>body{display:none}</style>"}, self.ctx))
        self.assertFalse(script_only["success"])
        self.assertEqual(script_only["code"], "invalid_html")

        inline_only = self.run_async(bid_service.bid_section({"jobId": job_id, "sectionId": "ch1", "html": "<strong>" + "只有行内标签没有段落标题列表表格的正文" * 3 + "</strong>"}, self.ctx))
        self.assertFalse(inline_only["success"])
        self.assertEqual(inline_only["code"], "invalid_html")

        unknown = self.run_async(bid_service.bid_section({"jobId": job_id, "sectionId": "nope", "html": self.chapter_html("x")}, self.ctx))
        self.assertFalse(unknown["success"])
        self.assertEqual(unknown["code"], "unknown_section")

        # nothing was stored by the rejected calls
        job = self.jobs.docs[job_id]
        self.assertEqual(job["sections_html"], {})
        self.assertEqual(job["percent"], 6)
        self.assertEqual(len(self.ui_calls), 1)  # only the start task block

    def test_section_writes_in_order_updates_progress_and_blocks_rewrite(self):
        started = self.start_job()
        job_id = started["jobId"]
        task_id = started["taskBlockId"]

        raw = (
            "<h3>一、项目理解</h3><p>我们逐条响应采购需求，提出总体服务理念。</p>"
            "<script>alert('should vanish')</script>"
            '<p onclick="evil()">点击<a href="javascript:alert(1)">这里</a>查看</p>'
            + "<p>" + "正" * 650 + "</p>"
        )
        first = self.run_async(bid_service.bid_section({"jobId": job_id, "sectionId": "ch1", "html": raw}, self.ctx))
        self.assertTrue(first["success"], first)
        self.assertEqual(first["jobId"], job_id)
        self.assertEqual(first["sectionId"], "ch1")
        self.assertEqual(first["done"], 1)
        self.assertEqual(first["total"], 2)
        self.assertEqual(first["percent"], 50)  # 8 + round(84 * 1/2)
        self.assertEqual(first["nextSectionId"], "ch2")
        self.assertEqual(first["next"], "继续调用 bid_section 写下一节。")
        # the updated progress task card is re-emitted as a block directive
        self.assertEqual(first["__movo_ui"], {"v": 2, "type": "block", "blockId": task_id})

        job = self.jobs.docs[job_id]
        stored = job["sections_html"]["ch1"]
        self.assertIn("<h3>一、项目理解</h3>", stored)
        for bad in ("<script", "alert", "onclick", "evil()", "javascript"):
            self.assertNotIn(bad, stored.lower(), bad)
        self.assertEqual(job["percent"], 50)

        self.assertEqual(len(self.ui_calls), 2)
        progress = self.ui_calls[-1]
        self.assertEqual(progress["id"], task_id)
        self.assertEqual(progress["type"], "task")
        self.assertEqual(progress["state"], "running")
        self.assertEqual(progress["payload"]["percent"], 50)
        self.assertEqual(progress["payload"]["stage"], "已写完 1/2 章：项目理解")
        self.assertEqual(
            [(s["id"], s["status"]) for s in progress["payload"]["sections"]],
            [("ch1", "done"), ("ch2", "running")],
        )

        # same section again -> refused, nothing changes
        again = self.run_async(bid_service.bid_section({"jobId": job_id, "sectionId": "ch1", "html": self.chapter_html("重写")}, self.ctx))
        self.assertFalse(again["success"])
        self.assertEqual(again["code"], "section_already_written")
        self.assertTrue(again["next"])
        self.assertEqual(self.jobs.docs[job_id]["sections_html"]["ch1"], stored)
        self.assertEqual(len(self.ui_calls), 2)

        # out-of-order write of the remaining section is accepted; nextSectionId reflects first unwritten
        second = self.run_async(bid_service.bid_section({"jobId": job_id, "sectionId": "ch2", "html": self.chapter_html("二、实施方案")}, self.ctx))
        self.assertTrue(second["success"], second)
        self.assertEqual(second["done"], 2)
        self.assertEqual(second["total"], 2)
        self.assertEqual(second["percent"], 92)  # 8 + round(84 * 2/2)
        self.assertEqual(second["nextSectionId"], "")
        self.assertEqual(second["next"], "全部章节已写完，调用 bid_finish 生成标书 HTML。")
        self.assertEqual(second["__movo_ui"], {"v": 2, "type": "block", "blockId": task_id})
        last = self.ui_calls[-1]
        self.assertEqual(last["id"], task_id)
        self.assertEqual(last["payload"]["stage"], "已写完 2/2 章：实施方案")
        self.assertEqual(
            [(s["id"], s["status"]) for s in last["payload"]["sections"]],
            [("ch1", "done"), ("ch2", "done")],
        )

    def test_section_out_of_order_reports_first_unwritten_as_next(self):
        started = self.start_job()
        job_id = started["jobId"]
        result = self.run_async(bid_service.bid_section({"jobId": job_id, "sectionId": "ch2", "html": self.chapter_html("先写第二章")}, self.ctx))
        self.assertTrue(result["success"], result)
        self.assertEqual(result["done"], 1)
        self.assertEqual(result["nextSectionId"], "ch1")
        progress = self.ui_calls[-1]
        self.assertEqual(
            [(s["id"], s["status"]) for s in progress["payload"]["sections"]],
            [("ch1", "running"), ("ch2", "done")],
        )

    def test_section_progress_block_failure_keeps_section_saved(self):
        started = self.start_job()
        job_id = started["jobId"]
        self.fail_ui = lambda block: block["type"] == "task"
        result = self.run_async(bid_service.bid_section({"jobId": job_id, "sectionId": "ch1", "html": self.chapter_html("容错")}, self.ctx))
        self.assertTrue(result["success"], result)
        self.assertEqual(result["done"], 1)
        self.assertIn("warning", result)
        self.assertNotIn("__movo_ui", result)
        self.assertIn("ch1", self.jobs.docs[job_id]["sections_html"])

    # ---- bid_finish -------------------------------------------------------
    def test_finish_refuses_while_sections_pending(self):
        started = self.start_job()
        job_id = started["jobId"]
        result = self.run_async(bid_service.bid_finish({"jobId": job_id}, self.ctx))
        self.assertFalse(result["success"])
        self.assertEqual(result["code"], "sections_pending")
        self.assertEqual(result["pending"], ["ch1", "ch2"])
        self.assertIn("还有 2 章未写", result["message"])
        self.assertIn("项目理解", result["message"])
        self.assertEqual(result["next"], "继续调用 bid_section。")
        self.assertNotIn("__movo_ui", result)
        self.assertEqual(self.jobs.docs[job_id]["status"], "running")
        self.assertEqual(len(self.ui_calls), 1)

        # one chapter written -> still pending the second
        self.run_async(bid_service.bid_section({"jobId": job_id, "sectionId": "ch1", "html": self.chapter_html("第一章")}, self.ctx))
        partial = self.run_async(bid_service.bid_finish({"jobId": job_id}, self.ctx))
        self.assertFalse(partial["success"])
        self.assertEqual(partial["code"], "sections_pending")
        self.assertEqual(partial["pending"], ["ch2"])
        self.assertIn("还有 1 章未写", partial["message"])

    def test_finish_happy_path_artifact_review_blocks_and_job(self):
        started = self.start_job()
        job_id = started["jobId"]
        task_id = started["taskBlockId"]
        self.run_async(bid_service.bid_section({"jobId": job_id, "sectionId": "ch1", "html": self.chapter_html("一、项目理解")}, self.ctx))
        self.run_async(bid_service.bid_section({"jobId": job_id, "sectionId": "ch2", "html": self.chapter_html("二、实施方案")}, self.ctx))

        result = self.run_async(bid_service.bid_finish({"jobId": job_id}, self.ctx))
        self.assertTrue(result["success"], result)
        self.assertTrue(result["ok"])
        self.assertEqual(result["jobId"], job_id)
        self.assertEqual(result["title"], "西湖文旅节会务项目 技术标")
        self.assertEqual(result["chapters"], 2)
        self.assertEqual(result["templateId"], "bid-tourism")
        self.assertEqual(result["templateName"], "文旅活动")
        self.assertEqual(result["artifactTitle"], result["title"])
        self.assertEqual(result["chars"], len(result["__movo_ui"]["data"]["html"]))
        self.assertEqual(result["summary"], "2 章 · 评分覆盖 100% · 文旅活动")
        self.assertIn("artifact 卡片", result["next"])
        self.assertIn("不要复述全文", result["next"])

        review = result["review"]
        self.assertEqual(review["coverage"], 100)
        self.assertEqual(review["totalScore"], 100)
        self.assertEqual(review["coveredScore"], 100)
        self.assertEqual(review["gaps"], [])
        self.assertEqual(review["totalWords"], review["targetWords"] + (review["totalWords"] - review["targetWords"]))  # sanity
        self.assertGreaterEqual(review["totalWords"], 2 * 700)
        self.assertEqual(len(review["qualifications"]), 5)
        self.assertEqual([s["state"] for s in review["sections"]], ["covered", "covered"])

        directive = result["__movo_ui"]
        self.assertEqual(directive["v"], 2)
        self.assertEqual(directive["type"], "artifact")
        self.assertEqual(directive["kind"], "html")
        self.assertEqual(directive["title"], result["title"])
        self.assertNotIn("artifactId", directive)  # first version -> runtime creates the artifact
        html_text = directive["data"]["html"]
        self.assertTrue(html_text.lower().startswith("<!doctype html>"))
        self.assertEqual(directive["data"]["summary"], result["summary"])
        self.assertIn("西湖文旅节会务项目", html_text)
        self.assertIn("一、项目理解小节标题", html_text)
        self.assertIn("二、实施方案小节标题", html_text)
        self.assertIn("¥1,128,000", html_text)  # 1,200,000 * 94%
        self.assertNotIn("<script", html_text.lower())
        self.assertNotIn("@import", html_text.lower())
        self.assertNotIn("http://", html_text.lower())
        self.assertNotIn("https://", html_text.lower())

        job = self.jobs.docs[job_id]
        self.assertEqual(job["status"], "done")
        self.assertEqual(job["percent"], 100)
        self.assertEqual(job["result"], {"chars": result["chars"], "summary": result["summary"], "coverage": 100})

        # ui_block calls: start + 2 progress + 1 done task + 4 review blocks
        self.assertEqual(len(self.ui_calls), 8)
        done_call = next(c for c in self.ui_calls if c["id"] == task_id and c["state"] == "done")
        self.assertEqual(done_call["payload"]["percent"], 100)
        self.assertEqual(done_call["payload"]["stage"], "标书已生成，等待审校")
        self.assertTrue(all(s["status"] == "done" for s in done_call["payload"]["sections"]))

        short = job_id[4:]
        review_calls = {c["id"]: c for c in self.ui_calls if c["id"].startswith("bid_review_")}
        self.assertEqual(set(review_calls), {
            f"bid_review_metrics_{short}", f"bid_review_table_{short}",
            f"bid_review_risks_{short}", f"bid_review_check_{short}",
        })
        for block_id, call in review_calls.items():
            self.assertEqual(call["state"], "done")
            self.assertIn(block_id, self.blocks)  # validated + persisted by the fake hub
        metrics = review_calls[f"bid_review_metrics_{short}"]
        self.assertEqual(metrics["type"], "metrics")
        self.assertEqual(metrics["meta"]["title"], "审校结果 · 评分覆盖")
        self.assertEqual(metrics["meta"]["tone"], "info")
        self.assertEqual(metrics["meta"]["subtitle"], "AI 对当前草稿的自评，非评标结果")
        self.assertEqual([i["label"] for i in metrics["payload"]["items"]], ["评分覆盖", "正文字数", "章节"])
        self.assertEqual(metrics["payload"]["items"][0]["value"], "100%")
        self.assertEqual(metrics["payload"]["items"][0]["detail"], "覆盖 100/100 分")
        self.assertEqual(metrics["payload"]["items"][1]["unit"], "字")
        self.assertEqual(metrics["payload"]["items"][1]["value"], review["totalWords"])
        self.assertEqual(metrics["payload"]["items"][2]["value"], "2/2")
        self.assertIn("不构成评标结果", metrics["payload"]["note"])

        table = review_calls[f"bid_review_table_{short}"]
        self.assertEqual(table["type"], "table")
        self.assertEqual(table["meta"]["title"], "评分索引表")
        self.assertEqual([c["key"] for c in table["payload"]["columns"]], ["no", "item", "score", "chapter", "words", "state"])
        self.assertEqual(table["payload"]["rows"][0]["no"], "01")
        self.assertEqual(table["payload"]["rows"][0]["item"], "项目理解")
        self.assertEqual(table["payload"]["rows"][0]["score"], 40)
        self.assertEqual(table["payload"]["rows"][0]["chapter"], "第 1 章")
        self.assertEqual(table["payload"]["rows"][0]["state"], "已覆盖")
        self.assertEqual(table["payload"]["rows"][1]["chapter"], "第 2 章")
        self.assertEqual(table["payload"]["rows"][1]["score"], 60)
        self.assertEqual(len(table["payload"]["rows"]), 2)

        risks = review_calls[f"bid_review_risks_{short}"]
        self.assertEqual(risks["type"], "risk-list")
        self.assertEqual(risks["meta"]["tone"], "warning")
        self.assertEqual(risks["meta"]["title"], "待完善与风险提示")
        self.assertEqual(len(risks["payload"]["items"]), 1)
        placeholder = risks["payload"]["items"][0]
        self.assertEqual(placeholder["level"], "low")
        self.assertEqual(placeholder["clause"], "人工复核")
        self.assertIn("签章", placeholder["issue"])
        self.assertIn("不构成评标结论", risks["payload"]["note"])

        checklist = review_calls[f"bid_review_check_{short}"]
        self.assertEqual(checklist["type"], "checklist")
        self.assertEqual(checklist["meta"]["title"], "资格与响应自查清单")
        self.assertEqual(len(checklist["payload"]["items"]), 5)
        self.assertTrue(all(i["checked"] is False for i in checklist["payload"]["items"]))
        self.assertEqual(checklist["payload"]["items"][0]["label"], "营业执照 / 法人证明")
        self.assertTrue(checklist["payload"]["items"][0]["detail"])

        # One tool result, five directives: the artifact stays __movo_ui and the
        # four review blocks ride as raw block refs in __movo_ui_extra (the
        # runtime resolves blockType/seq/state/version via handle_tool_ui).
        expected_review_ids = [
            f"bid_review_metrics_{short}", f"bid_review_table_{short}",
            f"bid_review_risks_{short}", f"bid_review_check_{short}",
        ]
        self.assertEqual(result["taskBlockId"], task_id)
        self.assertEqual(result["reviewBlockIds"], expected_review_ids)
        self.assertEqual(
            result["__movo_ui_extra"],
            [{"v": 2, "type": "block", "blockId": bid} for bid in expected_review_ids],
        )
        self.assertEqual(result["__movo_ui"]["type"], "artifact")
        self.assertNotIn("__movo_ui_extra", result["__movo_ui"])
        self.assertNotIn("uiBlocks", result)

        # after finish the job can no longer accept sections
        after = self.run_async(bid_service.bid_section({"jobId": job_id, "sectionId": "ch2", "html": self.chapter_html("太晚")}, self.ctx))
        self.assertFalse(after["success"])
        self.assertEqual(after["code"], "job_not_running")

    def test_finish_with_partial_and_gap_renders_risk_items(self):
        started = self.start_job()
        job_id = started["jobId"]
        # ch1 target 1000: ~400 chars -> partial; ch2 target 1000: ~40 chars -> gap
        ch1 = "<p>" + "部" * 400 + "</p>"
        ch2 = "<p>" + "缺" * 40 + "</p>"
        self.assertTrue(self.run_async(bid_service.bid_section({"jobId": job_id, "sectionId": "ch1", "html": ch1}, self.ctx))["success"])
        self.assertTrue(self.run_async(bid_service.bid_section({"jobId": job_id, "sectionId": "ch2", "html": ch2}, self.ctx))["success"])
        result = self.run_async(bid_service.bid_finish({"jobId": job_id, "summary": "按大纲编写 · 2 章"}, self.ctx))
        self.assertTrue(result["success"], result)
        self.assertEqual(result["summary"], "按大纲编写 · 2 章")
        review = result["review"]
        self.assertEqual([s["state"] for s in review["sections"]], ["partial", "gap"])
        self.assertEqual(review["coveredScore"], round(0.5 * 40))
        self.assertEqual(review["coverage"], 20)
        self.assertEqual([g["sectionId"] for g in review["gaps"]], ["ch1", "ch2"])
        self.assertEqual(review["totalWords"], 440)

        short = job_id[4:]
        risks = self.blocks[f"bid_review_risks_{short}"]
        items = risks["payload"]["items"]
        self.assertEqual([i["level"] for i in items], ["medium", "high"])
        self.assertIn("第 1 章", items[0]["clause"])
        self.assertIn("项目理解", items[0]["clause"])
        self.assertIn("目标约 1000 字，已写 400 字（40%）", items[0]["issue"])
        self.assertIn("第 2 章", items[1]["clause"])
        self.assertIn("已写 40 字（4%）", items[1]["issue"])
        for item in items:
            self.assertTrue(item["suggestion"])
        self.assertEqual(risks["meta"]["subtitle"], "2 项待补充")

        table = self.blocks[f"bid_review_table_{short}"]
        self.assertEqual([r["state"] for r in table["payload"]["rows"]], ["部分覆盖", "待补充"])
        self.assertEqual([r["words"] for r in table["payload"]["rows"]], [400, 40])
        metrics = self.blocks[f"bid_review_metrics_{short}"]
        self.assertEqual(metrics["payload"]["items"][0]["value"], "20%")
        self.assertEqual(metrics["payload"]["items"][0]["detail"], "覆盖 20/100 分")
        html_text = result["__movo_ui"]["data"]["html"]
        self.assertIn("部分覆盖", html_text)
        self.assertIn("待补充", html_text)
        self.assertIn("评分覆盖自评：<strong>20%</strong>", html_text)

    def test_finish_review_block_failure_is_only_a_warning(self):
        started = self.start_job()
        job_id = started["jobId"]
        self.run_async(bid_service.bid_section({"jobId": job_id, "sectionId": "ch1", "html": self.chapter_html("一")}, self.ctx))
        self.run_async(bid_service.bid_section({"jobId": job_id, "sectionId": "ch2", "html": self.chapter_html("二")}, self.ctx))
        self.fail_ui = lambda block: block["id"].startswith("bid_review_")
        result = self.run_async(bid_service.bid_finish({"jobId": job_id}, self.ctx))
        self.assertTrue(result["success"], result)
        self.assertIn("__movo_ui", result)
        self.assertIn("warnings", result)
        self.assertEqual(len(result["warnings"]), 4)
        self.assertEqual(result["__movo_ui_extra"], [])
        self.assertEqual(result["reviewBlockIds"], [])
        self.assertEqual(result["taskBlockId"], started["taskBlockId"])
        self.assertEqual(self.jobs.docs[job_id]["status"], "done")
        # task block was still finalized before the review blocks failed
        task_done = [c for c in self.ui_calls if c["id"] == started["taskBlockId"] and c["state"] == "done"]
        self.assertEqual(len(task_done), 1)

    def test_finish_task_block_failure_is_only_a_warning(self):
        started = self.start_job()
        job_id = started["jobId"]
        self.run_async(bid_service.bid_section({"jobId": job_id, "sectionId": "ch1", "html": self.chapter_html("一")}, self.ctx))
        self.run_async(bid_service.bid_section({"jobId": job_id, "sectionId": "ch2", "html": self.chapter_html("二")}, self.ctx))
        self.fail_ui = lambda block: block["type"] == "task"
        result = self.run_async(bid_service.bid_finish({"jobId": job_id}, self.ctx))
        self.assertTrue(result["success"], result)
        self.assertIn("task_block_update_failed", result["warnings"])
        # the four review blocks were still written
        short = job_id[4:]
        for name in ("metrics", "table", "risks", "check"):
            self.assertIn(f"bid_review_{name}_{short}", self.blocks)
        self.assertEqual(len(result["__movo_ui_extra"]), 4)
        self.assertEqual(len(result["reviewBlockIds"]), 4)

    def test_finish_foreign_or_missing_job(self):
        result = self.run_async(bid_service.bid_finish({"jobId": "bid_missing"}, self.ctx))
        self.assertFalse(result["success"])
        self.assertEqual(result["code"], "job_not_found")
        started = self.start_job()
        self.run_async(bid_service.bid_section({"jobId": started["jobId"], "sectionId": "ch1", "html": self.chapter_html("一")}, self.ctx))
        self.run_async(bid_service.bid_section({"jobId": started["jobId"], "sectionId": "ch2", "html": self.chapter_html("二")}, self.ctx))
        foreign = self.run_async(bid_service.bid_finish({"jobId": started["jobId"]}, _ctx(user="u2")))
        self.assertFalse(foreign["success"])
        self.assertEqual(foreign["code"], "job_not_found")
        self.assertEqual(self.jobs.docs[started["jobId"]]["status"], "running")

    # ---- bid_save ---------------------------------------------------------
    def test_bid_save_returns_artifact_directive_without_touching_store(self):
        html_text = "<!doctype html><html lang=\"zh-CN\"><body><h1>修订后的标书</h1></body></html>"
        result = self.run_async(bid_service.bid_save({
            "artifactId": "art_0123456789abcdef", "title": "修订标题", "html": html_text,
        }, self.ctx))
        self.assertTrue(result["success"], result)
        self.assertTrue(result["ok"])
        self.assertEqual(result["artifactId"], "art_0123456789abcdef")
        self.assertEqual(result["chars"], len(html_text))
        self.assertEqual(result["title"], "修订标题")
        directive = result["__movo_ui"]
        self.assertEqual(directive["v"], 2)
        self.assertEqual(directive["type"], "artifact")
        self.assertEqual(directive["artifactId"], "art_0123456789abcdef")
        self.assertEqual(directive["title"], "修订标题")
        self.assertEqual(directive["kind"], "html")
        self.assertEqual(directive["data"], {"html": html_text, "summary": "修订版"})
        self.assertEqual(self.jobs.docs, {})
        self.assertEqual(self.ui_calls, [])

        custom = self.run_async(bid_service.bid_save({
            "artifactId": "art_0123456789abcdef", "title": "修订标题", "html": html_text,
            "summary": "按 3 条批注修订",
        }, self.ctx))
        self.assertEqual(custom["__movo_ui"]["data"]["summary"], "按 3 条批注修订")

        long_summary = self.run_async(bid_service.bid_save({
            "artifactId": "art_0123456789abcdef", "title": "修订标题", "html": html_text,
            "summary": "批" * 300,
        }, self.ctx))
        self.assertEqual(len(long_summary["__movo_ui"]["data"]["summary"]), 160)

    def test_bid_save_validation_errors(self):
        html_text = "<!doctype html><html><body><p>ok</p></body></html>"
        base = {"artifactId": "art_0123456789abcdef", "title": "标题", "html": html_text}

        for bad_artifact in ("", "   ", "abc123", "art", "ART_0123456789abcdef", "art_" + "a" * 130, None, 123):
            with self.subTest(artifactId=bad_artifact):
                result = self.run_async(bid_service.bid_save({**base, "artifactId": bad_artifact}, self.ctx))
                self.assertFalse(result["success"])
                self.assertEqual(result["code"], "invalid_artifact_id")

        for bad_title in ("", "   ", "标" * 201, None, 123):
            with self.subTest(title=bad_title):
                result = self.run_async(bid_service.bid_save({**base, "title": bad_title}, self.ctx))
                self.assertFalse(result["success"])
                self.assertEqual(result["code"], "invalid_title")

        for bad_html in ("", "   ", None, 123):
            with self.subTest(html=bad_html):
                result = self.run_async(bid_service.bid_save({**base, "html": bad_html}, self.ctx))
                self.assertFalse(result["success"])
                self.assertEqual(result["code"], "invalid_html")

        too_large = self.run_async(bid_service.bid_save({**base, "html": "<p>" + "x" * 250000 + "</p>"}, self.ctx))
        self.assertFalse(too_large["success"])
        self.assertEqual(too_large["code"], "html_too_large")

        for result in (too_large,):
            self.assertNotIn("__movo_ui", result)

    # ---- input schemas ----------------------------------------------------
    def test_input_schemas_are_strict(self):
        start = bid_service.bid_start_input_schema()
        self.assertEqual(set(start["properties"]), {"drawerBlockId", "outlineBlockId", "templateId", "title"})
        self.assertIs(start["additionalProperties"], False)
        self.assertNotIn("required", start)

        section = bid_service.bid_section_input_schema()
        self.assertEqual(set(section["properties"]), {"jobId", "sectionId", "html"})
        self.assertEqual(section["required"], ["jobId", "sectionId", "html"])
        self.assertIs(section["additionalProperties"], False)
        self.assertEqual(section["properties"]["html"]["minLength"], 30)
        self.assertEqual(section["properties"]["html"]["maxLength"], 30000)
        self.assertEqual(section["properties"]["html"]["type"], "string")

        finish = bid_service.bid_finish_input_schema()
        self.assertEqual(set(finish["properties"]), {"jobId", "summary"})
        self.assertEqual(finish["required"], ["jobId"])
        self.assertIs(finish["additionalProperties"], False)
        self.assertEqual(finish["properties"]["summary"]["maxLength"], 160)

        save = bid_service.bid_save_input_schema()
        self.assertEqual(set(save["properties"]), {"artifactId", "title", "html", "summary"})
        self.assertEqual(save["required"], ["artifactId", "title", "html"])
        self.assertIs(save["additionalProperties"], False)
        self.assertEqual(save["properties"]["artifactId"]["maxLength"], 128)
        self.assertEqual(save["properties"]["title"]["minLength"], 1)
        self.assertEqual(save["properties"]["title"]["maxLength"], 200)
        self.assertEqual(save["properties"]["html"]["maxLength"], 250000)
        self.assertEqual(save["properties"]["html"]["minLength"], 1)

        for schema in (start, section, finish, save):
            self.assertEqual(schema["type"], "object")
            for name, prop in schema["properties"].items():
                self.assertEqual(prop["type"], "string", name)


if __name__ == "__main__":
    unittest.main()
