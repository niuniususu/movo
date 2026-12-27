"""Standalone unit tests for ``app.movo_ui.html_export`` (pure stdlib).

Run either way:

    python services/chat-api/tests/test_html_export.py
    pytest services/chat-api/tests/test_html_export.py -q
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

CHAT_API_ROOT = Path(__file__).resolve().parents[1]
if str(CHAT_API_ROOT) not in sys.path:
    sys.path.insert(0, str(CHAT_API_ROOT))

from app.movo_ui.html_export import export_filename, html_to_markdown, safe_export_stem, strip_scripts  # noqa: E402


def body(html: str) -> str:
    """Convert and drop the single trailing newline the public API guarantees."""
    md = html_to_markdown(html)
    assert md.endswith("\n"), repr(md)
    return md[:-1]


class HtmlToMarkdownTests(unittest.TestCase):
    def test_output_ends_with_single_newline(self) -> None:
        md = html_to_markdown("<h1>标题</h1><p>正文</p>")
        self.assertEqual(md, "# 标题\n\n正文\n")
        self.assertFalse(md.endswith("\n\n"))

    def test_headings_h1_to_h6_and_chinese(self) -> None:
        html = (
            "<h1>云南行程</h1><h2>第一天</h2><h3>上午</h3>"
            "<h4>洱海</h4><h5>骑行</h5><h6>日落</h6>"
        )
        self.assertEqual(
            body(html),
            "# 云南行程\n\n## 第一天\n\n### 上午\n\n#### 洱海\n\n##### 骑行\n\n###### 日落",
        )

    def test_paragraph_br_strong_em_and_link(self) -> None:
        html = (
            '<p>早上 <strong>8:00</strong> 出发<br>去 <em>洱海</em> 看日出。</p>'
            '<p>参考 <a href="https://example.com/plan">行程链接</a>。</p>'
        )
        self.assertEqual(
            body(html),
            "早上 **8:00** 出发\n去 *洱海* 看日出。\n\n参考 [行程链接](https://example.com/plan)。",
        )

    def test_link_without_href_keeps_text(self) -> None:
        self.assertEqual(body('<p><a name="x">锚点</a></p>'), "锚点")

    def test_unordered_and_ordered_lists_with_nesting(self) -> None:
        html = (
            "<ul><li>带伞</li><li>带相机<ul><li>电池</li><li>存储卡</li></ul></li><li>证件</li></ul>"
            '<ol start="2"><li>第二</li><li>第三</li></ol>'
        )
        self.assertEqual(
            body(html),
            "- 带伞\n- 带相机\n    - 电池\n    - 存储卡\n- 证件\n\n2. 第二\n3. 第三",
        )

    def test_table_becomes_gfm_table_with_escaping(self) -> None:
        html = (
            "<table><thead><tr><th>日期</th><th>安排</th></tr></thead>"
            "<tbody><tr><td>D1</td><td>洱海 | 骑行<br>日落</td></tr>"
            "<tr><td>D2</td><td>古城</td></tr></tbody></table>"
        )
        self.assertEqual(
            body(html),
            "| 日期 | 安排 |\n| --- | --- |\n| D1 | 洱海 \\| 骑行<br>日落 |\n| D2 | 古城 |",
        )

    def test_table_without_thead_uses_first_row_as_header(self) -> None:
        self.assertEqual(
            body("<table><tr><td>A</td><td>B</td></tr><tr><td>1</td></tr></table>"),
            "| A | B |\n| --- | --- |\n| 1 |  |",
        )

    def test_blockquote_prefixes_every_line(self) -> None:
        self.assertEqual(
            body("<blockquote><p>引用一句</p><p>第二段</p></blockquote>"),
            "> 引用一句\n>\n> 第二段",
        )

    def test_pre_code_fenced_and_inline_code(self) -> None:
        html = (
            '<pre><code class="language-python">def hello():\n    print("你好")\n</code></pre>'
            '<p>行内 <code>a | b</code> 与 <code>`tick`</code>。</p>'
        )
        self.assertEqual(
            body(html),
            '```python\ndef hello():\n    print("你好")\n```\n\n行内 `a | b` 与 `` `tick` ``。',
        )

    def test_pre_without_code_is_fenced_without_language(self) -> None:
        self.assertEqual(body("<pre>原始  文本\n第二行</pre>"), "```\n原始  文本\n第二行\n```")

    def test_script_style_head_title_noscript_are_dropped(self) -> None:
        html = (
            "<html><head><title>不应出现</title><style>p{color:red}</style>"
            '<script>var x = "<h1>坏标题</h1>";</script></head><body>'
            "<p>正文保留</p><script>alert(1)</script><style>.x{}</style>"
            "<noscript>没有脚本时也不应出现</noscript><p>结尾</p></body></html>"
        )
        self.assertEqual(body(html), "正文保留\n\n结尾")
        for forbidden in ("不应出现", "color:red", "坏标题", "alert", ".x{}", "没有脚本"):
            self.assertNotIn(forbidden, html_to_markdown(html))

    def test_html_entities_are_decoded(self) -> None:
        self.assertEqual(
            body("<p>A&nbsp;&amp;&nbsp;B &lt;标签&gt; &quot;引用&quot;</p>"),
            'A & B <标签> "引用"',
        )

    def test_excess_blank_lines_and_whitespace_are_compressed(self) -> None:
        html = "<div>\n\n  <p>第一段</p>\n\n\n\n  <p>第二段</p>\n\n</div>"
        md = html_to_markdown(html)
        self.assertEqual(md, "第一段\n\n第二段\n")
        self.assertNotIn("\n\n\n", md)

    def test_empty_and_whitespace_only_input_return_empty_string(self) -> None:
        self.assertEqual(html_to_markdown(""), "")
        self.assertEqual(html_to_markdown("   \n  "), "")

    def test_inline_formatting_inside_heading_and_list(self) -> None:
        self.assertEqual(
            body("<h2>第一天：<em>洱海</em></h2><ul><li><strong>必带</strong> 防晒</li></ul>"),
            "## 第一天：*洱海*\n\n- **必带** 防晒",
        )

    def test_div_and_section_blocks(self) -> None:
        html = "<section><div>第一块</div><div><p>第二块</p><p>第三块</p></div></section>"
        self.assertEqual(body(html), "第一块\n\n第二块\n\n第三块")


class StripScriptsTests(unittest.TestCase):
    def test_removes_inline_and_external_scripts_keeps_markup(self) -> None:
        html = (
            '<h1>行程</h1><script>alert("停")</script><p>正文</p>'
            '<script src="x.js"></script><p>结尾</p>'
        )
        self.assertEqual(strip_scripts(html), "<h1>行程</h1><p>正文</p><p>结尾</p>")

    def test_removes_self_closing_script_and_unterminated_tail(self) -> None:
        self.assertEqual(strip_scripts('<p>a</p><script src="x.js" /><p>b</p>'), "<p>a</p><p>b</p>")
        self.assertEqual(strip_scripts("<p>a</p><script>let x = 1"), "<p>a</p>")

    def test_case_insensitive_and_empty_input(self) -> None:
        html = '<p>x</p><SCRIPT type="text/javascript">alert(1)</SCRIPT>'
        self.assertEqual(strip_scripts(html), "<p>x</p>")
        self.assertEqual(strip_scripts(""), "")


class ExportFilenameTests(unittest.TestCase):
    def test_strips_existing_html_suffix_and_appends_format(self) -> None:
        self.assertEqual(export_filename("云南行程.html", "md"), "云南行程.md")
        self.assertEqual(export_filename("云南行程.HTM", "docx"), "云南行程.docx")
        self.assertEqual(export_filename("云南行程", "pdf"), "云南行程.pdf")

    def test_unsafe_characters_are_replaced_and_path_is_removed(self) -> None:
        self.assertEqual(export_filename('../a/b:\\c*d?e"f<g>h|i\r\nj', "md"), "c-d-e-f-g-h-i-j.md")
        self.assertEqual(safe_export_stem("  ..  "), "artifact")

    def test_empty_title_falls_back(self) -> None:
        self.assertEqual(export_filename("", "pdf"), "artifact.pdf")
        self.assertEqual(export_filename(None, "md"), "artifact.md")

    def test_windows_reserved_name_is_prefixed(self) -> None:
        self.assertEqual(export_filename("CON", "docx"), "movo-CON.docx")

    def test_unsupported_format_rejected(self) -> None:
        with self.assertRaises(ValueError):
            export_filename("云南行程", "exe")


if __name__ == "__main__":
    unittest.main(verbosity=2)