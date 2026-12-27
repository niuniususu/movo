"""Original, self-contained HTML templates for MOVO editable bid documents (标书).

Three visual directions are provided: a stately navy-and-gold government /
conference proposal (bid-gov), a light teal-and-orange tourism / culture
proposal (bid-tourism) and a structured graphite-and-steel-blue engineering
consulting proposal (bid-eng).  Every render returns one complete HTML document
that only uses inline CSS and system fonts: no scripts, remote images, web
fonts, stylesheet links or @import.

Public API:
    BID_TEMPLATES: list[dict]
    render_bid(template_id: str, data: dict) -> str
    quote_amount(budget, ratio) -> int | float | None
"""
from __future__ import annotations

import html
import re
from typing import Any

DEFAULT_TEMPLATE_ID = "bid-gov"

BID_TEMPLATES: list[dict] = [
    {
        "id": "bid-gov",
        "name": "政务会务",
        "description": "深蓝金线的政务会务标书：封面稳重、章节严谨、评分索引清晰",
        "previewUrl": "/bid-templates/bid-gov.svg",
        "recommended": True,
        "palette": "navy #14365c · gold #b28a3e · ivory #f7f4ee · ink #1b2430",
    },
    {
        "id": "bid-tourism",
        "name": "文旅活动",
        "description": "青绿活力的文旅活动标书：版式轻盈、图文感强、突出创意与执行",
        "previewUrl": "/bid-templates/bid-tourism.svg",
        "recommended": False,
        "palette": "teal #0f766e · tangerine #e07a2f · mint #f0faf6 · ink #153a35",
    },
    {
        "id": "bid-eng",
        "name": "工程咨询",
        "description": "深灰钢蓝的工程咨询标书：结构硬朗、数据表格与流程图感强",
        "previewUrl": "/bid-templates/bid-eng.svg",
        "recommended": False,
        "palette": "graphite #1f2a37 · steel blue #2f6f8f · slate #f1f4f7 · ink #1c2430",
    },
]

_TEMPLATE_NAMES: dict[str, str] = {str(item["id"]): str(item["name"]) for item in BID_TEMPLATES}
_TEMPLATE_IDS: tuple[str, ...] = tuple(_TEMPLATE_NAMES)

DISCLAIMER = (
    "本投标文件由 AI 辅助编制为初稿，项目名称、预算、资格与业绩等信息以用户提供及正式材料为准；"
    "请对照招标文件逐项人工核对后签章提交。"
)
QUOTE_NOTE = "报价为根据预算与折扣系数的自动计算草稿，以最终商务决策为准"
COMMITMENT_NOTE = "以上为通用模板条款建议，具体以招标文件要求及双方签订的合同为准。"

_STATE_LABELS: dict[str, str] = {"covered": "已覆盖", "partial": "部分覆盖", "gap": "待补充"}

_DEFAULT_QUALIFICATIONS: list[dict[str, str]] = [
    {"name": "营业执照 / 法人证明", "note": "请上传真实证照扫描件并核对有效期"},
    {"name": "资质证书 / 行业许可", "note": "按招标文件资格要求逐项核对"},
    {"name": "类似业绩证明（合同/中标通知书）", "note": "按评分办法准备近三年同类项目材料"},
    {"name": "社保 / 纳税证明", "note": "按招标文件要求准备"},
    {"name": "信用记录（信用中国查询）", "note": "投标截止前查询并截图留档"},
]

_COVER_FIELD_KEYS = frozenset({
    "projectName", "purchaser", "bidder", "bidDeadline", "budget", "bidType", "templateId",
})
_BASIS_LABELS: dict[str, str] = {
    "serviceScope": "采购 / 服务范围",
    "notes": "其他关键要求",
    "contact": "联系方式",
    "projectName": "项目名称",
    "purchaser": "采购人 / 招标人",
    "bidder": "投标人",
    "bidDeadline": "投标截止日期",
    "bidType": "标书类型",
    "budget": "预算金额",
}
_OPTION_LABELS: dict[str, str] = {
    "depth": "编制深度",
    "focus": "重点方向",
    "quoteRatio": "报价系数",
    "templateId": "模板",
}

_COMMITMENTS: list[tuple[str, str]] = [
    ("响应时效", "接到采购人通知后按招标文件与合同约定的时限及时响应，重要事项即时报备、限时闭环。"),
    ("保密义务", "对招标文件、采购人提供的资料及项目实施中知悉的信息严格保密，未经许可不向第三方披露。"),
    ("人员稳定", "项目负责人及核心人员保持稳定；如确需更换，须事先报采购人同意并保证同等或更高资历。"),
    ("质量与应急保障", "按招标文件与合同约定的质量标准执行，关键节点自检、复核与整改闭环；建立应急预案与备份机制，出现人员、设备或现场突发情况时及时启动替代方案。"),
]


# ---------------------------------------------------------------------------
# Small value helpers (all data text goes through _esc before it reaches HTML)
# ---------------------------------------------------------------------------


def _text(value: Any) -> str:
    """Coerce a user supplied value to a trimmed string ('' for empty)."""
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, str):
        return " ".join(value.split())
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, (list, tuple)):
        return "、".join(part for part in (_text(v) for v in value) if part)
    return ""


def _esc(value: Any) -> str:
    return html.escape(_text(value), quote=True)


def _int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool):
        return default
    try:
        return int(float(str(value).strip()))
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------------------
# Quote helpers: budget * ratio -> amount (pure functions, shared with service)
# ---------------------------------------------------------------------------


def _parse_budget_amount(value: Any) -> float | None:
    """Return the budget in yuan as a number when it can be understood, else None."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        if number != number or number in (float("inf"), float("-inf")):
            return None
        return number
    text = str(value).strip().replace(",", "").replace("，", "").replace(" ", "").replace("\u00a5", "").replace("￥", "")
    if not text:
        return None
    match = re.match(r"^(\d+(?:\.\d+)?)(万元|万|元)?$", text)
    if not match:
        return None
    amount = float(match.group(1))
    if match.group(2) in ("万元", "万"):
        amount *= 10000.0
    return amount


def parse_ratio(value: Any) -> float | None:
    """Return the quote ratio as a fraction (0.97 for '97%'), or None if unreadable."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        frac = number / 100.0 if number > 1 else number
    else:
        text = str(value).strip().replace(" ", "")
        if not text:
            return None
        percent_match = re.match(r"^(\d+(?:\.\d+)?)%$", text)
        if percent_match:
            frac = float(percent_match.group(1)) / 100.0
        elif re.match(r"^\d+(?:\.\d+)?$", text):
            number = float(text)
            frac = number / 100.0 if number > 1 else number
        else:
            return None
    if frac <= 0 or frac > 1:
        return None
    return frac


def quote_amount(budget: Any, ratio: Any) -> int | float | None:
    """budget (yuan) * ratio; returns an int when whole, else a 2-decimal float."""
    amount = _parse_budget_amount(budget)
    frac = parse_ratio(ratio)
    if amount is None or frac is None:
        return None
    result = round(amount * frac, 2)
    if float(result).is_integer():
        return int(result)
    return result


def _fmt_money(value: int | float) -> str:
    if isinstance(value, float) and not value.is_integer():
        return f"¥{value:,.2f}"
    return f"¥{int(value):,}"


def _budget_display(budget: Any) -> str:
    amount = _parse_budget_amount(budget)
    if amount is None:
        return _text(budget) or "—"
    return _fmt_money(amount)


def _date_part(generated: str) -> str:
    text = _text(generated)
    match = re.match(r"^(\d{4}-\d{2}-\d{2})", text)
    return match.group(1) if match else text


# ---------------------------------------------------------------------------
# CSS: one shared layout + three palettes / decorations
# ---------------------------------------------------------------------------

_BASE_CSS = """
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0;background:var(--bg);color:var(--ink);font-family:var(--font-body);font-size:15px;line-height:1.8;-webkit-font-smoothing:antialiased}
a{color:var(--accent)}
.doc{max-width:960px;margin:0 auto;background:var(--paper);box-shadow:0 18px 50px rgba(15,23,42,.10);border-radius:var(--radius);overflow:hidden}
.cover{position:relative;padding:76px 68px 60px;background:var(--cover-bg);color:var(--cover-ink);overflow:hidden}
.cover .kicker{display:block;font-family:var(--font-num);font-size:12px;letter-spacing:.34em;opacity:.78;text-transform:uppercase}
.cover h1{font-family:var(--font-head);font-size:40px;line-height:1.32;margin:18px 0 8px;letter-spacing:.03em;font-weight:700;word-break:break-word}
.cover .doc-type{display:inline-block;margin:6px 0 30px;font-size:14px;letter-spacing:.22em;padding:4px 14px;border:1px solid var(--cover-line);border-radius:999px}
.cover-meta{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px 32px;margin:0;padding-top:22px;border-top:1px solid var(--cover-line)}
.cover-meta div{display:flex;flex-direction:column;gap:2px;min-width:0}
.cover-meta dt{font-size:12px;letter-spacing:.08em;opacity:.72;margin:0}
.cover-meta dd{margin:0;font-size:15px;font-weight:600;word-break:break-word}
.cover-foot{display:flex;flex-wrap:wrap;justify-content:space-between;gap:8px 24px;margin-top:34px;font-size:12px;opacity:.82}
.toc{padding:38px 68px;border-bottom:1px solid var(--line);background:var(--soft)}
.toc-title-h{font-family:var(--font-head);font-size:22px;margin:0 0 16px;letter-spacing:.12em}
.toc ol{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px 32px}
.toc li{min-width:0}
.toc a{display:flex;align-items:baseline;gap:10px;padding:8px 0;border-bottom:1px dashed var(--line);text-decoration:none;color:var(--ink)}
.toc a:hover{color:var(--primary)}
.toc-no{font-family:var(--font-num);font-weight:700;color:var(--accent);font-size:13px;flex:none}
.toc-name{flex:1;min-width:0;font-weight:600}
.toc-meta{flex:none;color:var(--muted);font-size:12px;white-space:nowrap}
.block{padding:38px 68px;border-bottom:1px solid var(--line)}
.sec-title{font-family:var(--font-head);font-size:23px;line-height:1.4;margin:0 0 16px;padding-left:14px;border-left:4px solid var(--accent);display:flex;align-items:baseline;gap:12px;flex-wrap:wrap}
.sec-no{font-family:var(--font-num);font-size:12px;letter-spacing:.14em;color:var(--accent);font-weight:700}
.sec-note{color:var(--muted);font-size:12.5px;line-height:1.8;margin:12px 0 0}
.sec-lede{margin:0 0 14px}
.table-wrap{overflow-x:auto;border-radius:var(--radius)}
table.grid{width:100%;border-collapse:collapse;font-size:13.5px;line-height:1.7}
table.grid th,table.grid td{border:1px solid var(--line);padding:9px 12px;text-align:left;vertical-align:top}
table.grid thead th{background:var(--soft);font-weight:600;white-space:nowrap}
table.grid .num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.pill{display:inline-block;padding:1px 10px;border-radius:999px;font-size:12px;white-space:nowrap;border:1px solid var(--line);background:var(--soft);color:var(--muted)}
.pill-warn,.pill-partial{color:#8a5a00;border-color:#e7c98b;background:#fdf5e3}
.pill-ok,.pill-covered{color:#166534;border-color:#b7dfc2;background:#eef9f1}
.pill-gap{color:#9a2c2c;border-color:#efb8b8;background:#fdf0f0}
.letter p{margin:0 0 12px;text-indent:2em;text-align:justify}
.letter .salute{text-indent:0;font-weight:600}
.sign{margin-top:26px;text-align:right;line-height:2.1}
.sign p{margin:0;text-indent:0}
.sign strong{font-weight:600}
.chapter{padding:46px 68px 40px;border-top:3px double var(--line)}
.chapter-head{display:flex;flex-wrap:wrap;align-items:baseline;gap:6px 16px;margin-bottom:16px}
.chapter-head .no{font-family:var(--font-num);font-size:13px;letter-spacing:.14em;color:var(--accent);font-weight:700;flex:none}
.chapter-head h2{font-family:var(--font-head);font-size:28px;line-height:1.35;margin:0;flex:1;min-width:200px;letter-spacing:.02em}
.chapter-head .score{font-size:12px;color:var(--muted);white-space:nowrap;border:1px solid var(--line);border-radius:999px;padding:2px 12px;background:var(--soft)}
.chapter-summary{margin:0 0 14px;padding:12px 16px;background:var(--soft);border-left:3px solid var(--accent);color:var(--muted);font-size:14px;line-height:1.8}
.chapter-points{margin:0 0 18px;padding:0 0 0 20px;color:var(--ink);font-size:14px}
.chapter-points li{margin:0 0 4px}
.chapter-body{font-size:15px;line-height:1.9;word-break:break-word}
.chapter-body h2,.chapter-body h3,.chapter-body h4{font-family:var(--font-head);line-height:1.45;color:var(--ink);margin:22px 0 10px}
.chapter-body h2{font-size:22px}
.chapter-body h3{font-size:19px;padding-left:10px;border-left:3px solid var(--accent)}
.chapter-body h4{font-size:16px}
.chapter-body p{margin:0 0 12px}
.chapter-body ul,.chapter-body ol{margin:0 0 14px;padding-left:1.5em}
.chapter-body li{margin:0 0 5px}
.chapter-body table{width:100%;border-collapse:collapse;margin:12px 0 18px;font-size:13.5px;line-height:1.7}
.chapter-body th,.chapter-body td{border:1px solid var(--line);padding:8px 11px;text-align:left;vertical-align:top}
.chapter-body thead th,.chapter-body th{background:var(--soft);font-weight:600}
.chapter-body blockquote{margin:14px 0;padding:10px 16px;border-left:3px solid var(--accent);background:var(--soft);color:var(--muted)}
.chapter-body a{color:var(--primary);text-decoration:underline}
.chapter-body code{font-family:var(--font-num);font-size:13px;background:var(--soft);padding:1px 5px;border-radius:3px}
.chapter-body pre{background:var(--soft);border:1px solid var(--line);padding:12px 14px;overflow-x:auto;font-size:13px;line-height:1.65}
.chapter-body pre code{background:transparent;padding:0}
.chapter-body hr{border:0;border-top:1px solid var(--line);margin:20px 0}
.chapter-body small{color:var(--muted);font-size:12px}
.chapter-body sup,.chapter-body sub{font-size:.75em}
.quote-box{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px;margin:4px 0 6px}
.quote-cell{border:1px solid var(--line);border-radius:var(--radius);padding:14px 16px;background:var(--soft);min-width:0}
.quote-label{display:block;font-size:12px;color:var(--muted);letter-spacing:.06em;margin-bottom:4px}
.quote-value{display:block;font-family:var(--font-num);font-size:20px;font-weight:700;word-break:break-word}
.quote-cell--amount{border-color:var(--accent);background:var(--paper)}
.quote-cell--amount .quote-value{color:var(--primary);font-size:24px}
.kv{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px 28px;margin:0}
.kv div{min-width:0}
.kv dt{font-size:12px;color:var(--muted);margin:0 0 2px;letter-spacing:.04em}
.kv dd{margin:0;word-break:break-word;white-space:pre-wrap}
.kv .wide{grid-column:1/-1}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin:10px 0 0;padding:0;list-style:none}
.chip{display:inline-flex;gap:6px;align-items:baseline;border:1px solid var(--line);border-radius:999px;padding:3px 12px;font-size:12.5px;background:var(--paper)}
.chip b{font-weight:600;color:var(--primary)}
.commit-list{list-style:none;margin:0;padding:0;display:grid;gap:10px}
.commit-list li{padding:12px 16px;border:1px solid var(--line);border-left:3px solid var(--primary);border-radius:var(--radius);background:var(--paper)}
.commit-list b{display:block;color:var(--primary);margin-bottom:2px}
.doc-foot{padding:32px 68px 44px;background:var(--soft);color:var(--muted);font-size:12.5px;line-height:1.9;border-top:1px solid var(--line)}
.doc-foot p{margin:0 0 6px}
.doc-foot .doc-foot-meta{opacity:.85}
@media (max-width:760px){
.cover{padding:48px 26px 40px}
.cover h1{font-size:28px}
.cover-meta,.toc ol,.kv{grid-template-columns:1fr}
.toc,.block,.chapter,.doc-foot{padding-left:26px;padding-right:26px}
.quote-box{grid-template-columns:1fr}
.chapter-head h2{font-size:23px}
}
@media print{
body{background:#fff}
.doc{box-shadow:none;max-width:none}
.toc a{color:#000}
table.grid,.chapter-body table{break-inside:avoid}
}
"""

_GOV_CSS = """
:root{--primary:#14365c;--accent:#b28a3e;--paper:#ffffff;--bg:#eef1f6;--ink:#1b2430;--muted:#5c6a7a;--line:#d8cfbd;--soft:#f7f4ee;--radius:3px;--font-head:"Source Han Serif SC","Noto Serif SC","Songti SC",SimSun,"Times New Roman",serif;--font-body:"PingFang SC","Microsoft YaHei","Noto Sans SC",system-ui,sans-serif;--font-num:Georgia,"Times New Roman",serif;--cover-bg:linear-gradient(140deg,#0d2a4a 0%,#14365c 55%,#1d4a78 100%);--cover-ink:#f6f1e6;--cover-line:rgba(214,184,120,.55)}
.doc{border-top:6px solid var(--primary)}
.cover{padding-top:86px;text-align:center}
.cover .doc-type{margin-bottom:34px;color:#f0dcb0;border-color:rgba(214,184,120,.7);letter-spacing:.3em}
.cover h1{font-size:42px;letter-spacing:.06em;color:#fff}
.cover-meta{text-align:left;border-top-color:rgba(214,184,120,.45)}
.cover-foot{justify-content:center;gap:8px 30px;letter-spacing:.06em}
.cover::after{content:"";position:absolute;inset:18px;border:1px solid rgba(214,184,120,.5);pointer-events:none}
.cover::before{content:"";position:absolute;left:50%;top:30px;width:64px;height:3px;margin-left:-32px;background:#d6b878;opacity:.9}
.toc-title-h{letter-spacing:.3em}
.chapter-head h2{letter-spacing:.04em}
"""

_TOURISM_CSS = """
:root{--primary:#0f766e;--accent:#e07a2f;--paper:#ffffff;--bg:#eaf6f1;--ink:#153a35;--muted:#4f7069;--line:#c9e2d8;--soft:#f0faf6;--radius:14px;--font-head:"PingFang SC","Microsoft YaHei","Noto Sans SC",system-ui,sans-serif;--font-body:"PingFang SC","Microsoft YaHei","Noto Sans SC",system-ui,sans-serif;--font-num:"SFMono-Regular",Consolas,"Liberation Mono",monospace;--cover-bg:linear-gradient(135deg,#0d5f59 0%,#0f766e 48%,#3fa58f 100%);--cover-ink:#f4fffb;--cover-line:rgba(255,255,255,.4)}
.doc{border-radius:22px}
.cover{border-radius:22px 22px 0 0;padding-top:70px}
.cover::after{content:"";position:absolute;right:-70px;top:-70px;width:280px;height:280px;border-radius:50%;background:rgba(255,210,160,.22);pointer-events:none}
.cover::before{content:"";position:absolute;right:36px;bottom:26px;width:120px;height:120px;border-radius:50%;background:rgba(255,255,255,.12);pointer-events:none}
.cover h1{font-weight:800;letter-spacing:.01em}
.cover .doc-type{background:rgba(255,255,255,.14);border-color:rgba(255,255,255,.5)}
.toc{background:linear-gradient(180deg,#f0faf6,#ffffff)}
.toc a{border-bottom:1px dashed #bfe0d4;border-radius:8px;padding:8px 10px}
.toc a:hover{background:#e6f6ef}
.sec-title{border-left:0;padding-left:0;gap:10px}
.sec-no{background:var(--primary);color:#fff;border-radius:999px;padding:2px 10px;letter-spacing:.04em}
.chapter-head .no{background:#e3f5ee;color:var(--primary);border-radius:999px;padding:2px 12px;letter-spacing:.04em}
.chapter-head h2{font-weight:800}
.chapter-summary{background:#eefaf5;border-left:0;border-radius:12px;border:1px solid #c9e8dc}
.chapter-body h3{border-left-color:var(--accent)}
.chapter-body h3,.chapter-body h4{font-weight:700}
.commit-list li{border-left-color:var(--accent)}
.quote-cell--amount{border-color:var(--accent)}
"""

_ENG_CSS = """
:root{--primary:#1f2a37;--accent:#2f6f8f;--paper:#ffffff;--bg:#e9edf1;--ink:#1c2430;--muted:#5b6776;--line:#cfd6de;--soft:#f1f4f7;--radius:0px;--font-head:"PingFang SC","Microsoft YaHei","Noto Sans SC",system-ui,sans-serif;--font-body:"PingFang SC","Microsoft YaHei","Noto Sans SC",system-ui,sans-serif;--font-num:"SFMono-Regular",Consolas,"Liberation Mono",monospace;--cover-bg:linear-gradient(120deg,#161e28 0%,#1f2a37 58%,#2b4054 100%);--cover-ink:#eef3f7;--cover-line:rgba(154,196,218,.45)}
.doc{border-top:8px solid var(--accent)}
.cover{padding-top:72px}
.cover::before{content:"";position:absolute;left:0;top:0;bottom:0;width:10px;background:var(--accent);pointer-events:none}
.cover::after{content:"";position:absolute;right:68px;top:72px;width:92px;height:92px;border:2px solid rgba(154,196,218,.5);pointer-events:none}
.cover h1{font-weight:700;letter-spacing:.01em}
.cover .doc-type{border-radius:0;border-color:rgba(154,196,218,.6);color:#a9d3e8}
.toc{background:#f1f4f7}
.toc-title-h{letter-spacing:.24em}
.toc a{border-bottom:1px solid var(--line)}
.sec-title{padding-left:12px;border-left:6px solid var(--accent);letter-spacing:.04em}
table.grid thead th{background:var(--primary);color:#fff;border-color:var(--primary)}
.chapter-head{padding-bottom:10px;border-bottom:2px solid var(--primary)}
.chapter-head .score{border-radius:0;font-family:var(--font-num)}
.chapter-summary{border-left:0;border:1px solid var(--line);border-top:3px solid var(--accent);border-radius:0}
.chapter-body h3{padding-left:10px;border-left:4px solid var(--accent)}
.chapter-body thead th,.chapter-body th{background:#e6edf3}
.commit-list li{border-left:4px solid var(--accent);border-radius:0}
.quote-cell{border-radius:0}
"""

_THEME_CSS: dict[str, str] = {
    "bid-gov": _GOV_CSS,
    "bid-tourism": _TOURISM_CSS,
    "bid-eng": _ENG_CSS,
}
_THEME_BODY_CLASS: dict[str, str] = {
    "bid-gov": "bid-theme-gov",
    "bid-tourism": "bid-theme-tourism",
    "bid-eng": "bid-theme-eng",
}


# ---------------------------------------------------------------------------
# Data preparation (defensive: missing keys degrade gracefully)
# ---------------------------------------------------------------------------


def _prepare(data: Any, tid: str) -> dict[str, Any]:
    src = data if isinstance(data, dict) else {}
    fields = src.get("fields") if isinstance(src.get("fields"), dict) else {}
    options = src.get("options") if isinstance(src.get("options"), dict) else {}
    review = src.get("review") if isinstance(src.get("review"), dict) else {}

    title = _text(src.get("title")) or "投标文件"
    template_name = _text(src.get("templateName")) or _TEMPLATE_NAMES.get(tid, _TEMPLATE_NAMES[DEFAULT_TEMPLATE_ID])
    bid_type = _text(fields.get("bidType"))
    generated = _text(src.get("generatedAt"))
    date_text = _date_part(generated)

    # chapters (chapters[] carries html; outline[] is the fallback shape)
    raw_chapters = src.get("chapters") if isinstance(src.get("chapters"), list) else []
    raw_outline = src.get("outline") if isinstance(src.get("outline"), list) else []
    source = raw_chapters if raw_chapters else raw_outline
    chapters: list[dict[str, Any]] = []
    for item in source:
        if not isinstance(item, dict):
            continue
        no = len(chapters) + 1
        raw_points = item.get("points") if isinstance(item.get("points"), list) else []
        chapters.append({
            "no": no,
            "id": _text(item.get("id")) or f"ch{no}",
            "title": _text(item.get("title")) or f"第 {no} 章",
            "summary": _text(item.get("summary")),
            "points": [_text(point) for point in raw_points if _text(point)],
            "score": _int(item.get("score"), 0),
            "words": _int(item.get("words"), 0),
            "html": str(item.get("html") or ""),
        })

    # score index rows come from review.sections when available
    review_sections = review.get("sections") if isinstance(review.get("sections"), list) else []
    score_rows: list[dict[str, Any]] = []
    for index, item in enumerate(review_sections, start=1):
        if not isinstance(item, dict):
            continue
        state = _text(item.get("state"))
        score_rows.append({
            "no": f"{index:02d}",
            "title": _text(item.get("title")) or f"第 {index} 章",
            "score": _int(item.get("score"), 0),
            "chapter": f"第 {index} 章",
            "words": _int(item.get("words"), 0),
            "state": _STATE_LABELS.get(state, "—"),
        })
    if not score_rows:
        for ch in chapters:
            score_rows.append({
                "no": f"{ch['no']:02d}",
                "title": ch["title"],
                "score": ch["score"],
                "chapter": f"第 {ch['no']} 章",
                "words": "—",
                "state": "—",
            })

    qualifications: list[dict[str, Any]] = []
    raw_quals = review.get("qualifications") if isinstance(review.get("qualifications"), list) else []
    for item in raw_quals:
        if isinstance(item, dict):
            qualifications.append({
                "name": _text(item.get("name")) or "自查项",
                "checked": item.get("checked") is True,
                "note": _text(item.get("note")),
            })
    if not qualifications:
        qualifications = [{"name": q["name"], "checked": False, "note": q["note"]} for q in _DEFAULT_QUALIFICATIONS]

    # quote (budget * ratio)
    quote_raw = src.get("quote") if isinstance(src.get("quote"), dict) else {}
    budget = quote_raw.get("budget", fields.get("budget"))
    ratio = _text(
        src.get("quoteRatio") or quote_raw.get("ratio") or options.get("quoteRatio") or fields.get("quoteRatio")
    ) or "100%"
    raw_amount = quote_raw.get("amount")
    if isinstance(raw_amount, (int, float)) and not isinstance(raw_amount, bool):
        amount: int | float | None = raw_amount
    else:
        amount = quote_amount(budget, ratio)

    cover_meta: list[tuple[str, str]] = [("项目名称", title)]
    purchaser = _text(fields.get("purchaser"))
    bidder = _text(fields.get("bidder"))
    deadline = _text(fields.get("bidDeadline"))
    budget_text = _budget_display(budget) if _text(budget) else ""
    cover_meta.append(("采购人 / 招标人", purchaser or "—"))
    cover_meta.append(("投标人", bidder or "—"))
    cover_meta.append(("投标截止日期", deadline or date_text or "—"))
    if budget_text:
        cover_meta.append(("预算金额", budget_text))
    cover_meta.append(("编制日期", date_text or "—"))

    return {
        "title": title,
        "templateName": template_name,
        "bidType": bid_type,
        "fields": fields,
        "options": options,
        "chapters": chapters,
        "scoreRows": score_rows,
        "qualifications": qualifications,
        "coverage": _int(review.get("coverage"), 0) if review else 0,
        "coveredScore": _int(review.get("coveredScore"), 0),
        "totalScore": _int(review.get("totalScore"), 0),
        "totalWords": _int(review.get("totalWords"), 0),
        "targetWords": _int(review.get("targetWords"), 0),
        "hasReview": bool(review),
        "budgetText": budget_text,
        "ratio": ratio,
        "amount": amount,
        "amountText": _fmt_money(amount) if amount is not None else "待确认",
        "generatedAt": generated,
        "dateText": date_text,
        "coverMeta": cover_meta,
    }


def _basis_items(d: dict[str, Any]) -> tuple[list[tuple[str, str, bool]], list[tuple[str, str]]]:
    """Return ([(label, value, wide)], [(optionLabel, optionValue)])."""
    fields = d["fields"]
    options = d["options"]
    items: list[tuple[str, str, bool]] = []
    for key in ("serviceScope", "notes", "contact"):
        value = _text(fields.get(key))
        if value:
            items.append((_BASIS_LABELS.get(key, key), value, key in ("serviceScope", "notes")))
    for key, raw in fields.items():
        if not isinstance(key, str) or key in _COVER_FIELD_KEYS or key in ("serviceScope", "notes", "contact"):
            continue
        value = _text(raw)
        if value:
            items.append((_BASIS_LABELS.get(key, key), value, len(value) > 60))
    option_chips: list[tuple[str, str]] = []
    for key, raw in options.items():
        if not isinstance(key, str) or key in ("templateId", "quoteRatio"):
            continue
        value = _text(raw)
        if value:
            option_chips.append((_OPTION_LABELS.get(key, key), value))
    return items, option_chips


# ---------------------------------------------------------------------------
# Section renderers
# ---------------------------------------------------------------------------


def _render_cover(d: dict[str, Any]) -> list[str]:
    out: list[str] = []
    add = out.append
    add('<header class="cover">')
    add('<span class="kicker">BID PROPOSAL · 投标文件</span>')
    add(f'<h1>{_esc(d["title"])}</h1>')
    add(f'<span class="doc-type">{_esc(d["bidType"] or "投标文件")}</span>')
    add('<dl class="cover-meta">')
    for label, value in d["coverMeta"]:
        add(f'<div><dt>{_esc(label)}</dt><dd>{_esc(value)}</dd></div>')
    add('</dl>')
    add('<div class="cover-foot">')
    add(f'<span>模板：{_esc(d["templateName"])}</span>')
    add(f'<span>生成日期：{_esc(d["dateText"] or "—")}</span>')
    add('</div>')
    add('</header>')
    return out


def _render_toc(d: dict[str, Any]) -> list[str]:
    out: list[str] = ['<nav class="toc" id="toc" aria-label="目录">', '<h2 class="toc-title-h">目录</h2>', '<ol>']
    for ch in d["chapters"]:
        bits: list[str] = []
        if ch["score"]:
            bits.append(f'{ch["score"]} 分')
        if ch["words"]:
            bits.append(f'约 {ch["words"]} 字')
        meta = " · ".join(bits)
        out.append(
            f'<li><a href="#chapter-{ch["no"]}"><span class="toc-no">{ch["no"]:02d}</span>'
            f'<span class="toc-name">{_esc(ch["title"])}</span>'
            f'<span class="toc-meta">{_esc(meta)}</span></a></li>'
        )
    out.extend(['</ol>', '</nav>'])
    return out


def _render_letter(d: dict[str, Any]) -> list[str]:
    fields = d["fields"]
    purchaser = _text(fields.get("purchaser"))
    bidder = _text(fields.get("bidder"))
    date_text = d["dateText"]
    out: list[str] = [
        '<section class="block letter" id="bid-letter">',
        '<h2 class="sec-title"><span class="sec-no">函</span>投标函</h2>',
        f'<p class="salute">致：{_esc(purchaser or "招标人")}：</p>',
        '<p>我方已认真阅读并充分理解本项目招标文件（含澄清、修改及补充文件）的全部内容，愿意按照招标文件的要求参加本项目投标，并郑重承诺：所提交的投标文件真实、准确、完整，所响应的技术方案、服务承诺与商务条款均以招标文件及正式合同为准。</p>',
        '<p>我方将严格按照招标文件约定的服务范围、质量标准与履约期限组织实施，在项目实施过程中服从采购人的管理与监督，确保服务质量、进度与安全满足要求。</p>',
        '<p>本投标文件所列项目名称、预算、资格、业绩及人员等信息，以我方提供的正式证明材料为准；如中标，我方将在规定期限内与采购人签订合同并全面履行合同义务。</p>',
        '<div class="sign">',
        f'<p>投标人：<strong>{_esc(bidder or "（投标人盖章）")}</strong></p>',
        f'<p>日期：<strong>{_esc(date_text or "　　年　　月　　日")}</strong></p>',
        '</div>',
        '</section>',
    ]
    return out


def _render_qualifications(d: dict[str, Any]) -> list[str]:
    out: list[str] = [
        '<section class="block" id="bid-qualifications">',
        '<h2 class="sec-title"><span class="sec-no">01</span>资格与符合性自查表</h2>',
        '<p class="sec-lede">下表为投标前需要逐项核对的资格与符合性事项，请按招标文件要求准备真实证明材料；本表为待核对清单，不构成资格审查结论。</p>',
        '<div class="table-wrap"><table class="grid"><thead><tr><th>序号</th><th>自查项</th><th>状态</th><th>说明</th></tr></thead><tbody>',
    ]
    for index, q in enumerate(d["qualifications"], start=1):
        checked = bool(q.get("checked"))
        pill = "pill-ok" if checked else "pill-warn"
        label = "已核对" if checked else "待核对"
        out.append(
            f'<tr><td class="num">{index:02d}</td><td>{_esc(q.get("name"))}</td>'
            f'<td><span class="pill {pill}">{label}</span></td><td>{_esc(q.get("note"))}</td></tr>'
        )
    out.extend([
        '</tbody></table></div>',
        '<p class="sec-note">以上为待核对项，请按招标文件逐项准备真实证明材料。</p>',
        '</section>',
    ])
    return out


def _render_score_index(d: dict[str, Any]) -> list[str]:
    out: list[str] = [
        '<section class="block" id="bid-score-index">',
        '<h2 class="sec-title"><span class="sec-no">02</span>评分索引表</h2>',
    ]
    if d["hasReview"]:
        out.append(
            f'<p class="sec-lede">评分覆盖自评：<strong>{d["coverage"]}%</strong>'
            f'（覆盖 {d["coveredScore"]} / {d["totalScore"]} 分） · 正文字数 {d["totalWords"]} 字'
            f'（目标约 {d["targetWords"]} 字）。自评基于章节字数是否达到目标字数折算，不构成评标结果。</p>'
        )
    out.append(
        '<div class="table-wrap"><table class="grid"><thead><tr>'
        '<th>#</th><th>评分项</th><th class="num">分值</th><th>对应章节</th><th class="num">已写字数</th><th>自评</th>'
        '</tr></thead><tbody>'
    )
    for row in d["scoreRows"]:
        out.append(
            f'<tr><td class="num">{_esc(row["no"])}</td><td>{_esc(row["title"])}</td>'
            f'<td class="num">{row["score"]}</td><td>{_esc(row["chapter"])}</td>'
            f'<td class="num">{_esc(row["words"])}</td><td>{_esc(row["state"])}</td></tr>'
        )
    out.extend([
        '</tbody></table></div>',
        '<p class="sec-note">自评基于已写章节的字数覆盖率，供自查参考。</p>',
        '</section>',
    ])
    return out


def _render_chapters(d: dict[str, Any]) -> list[str]:
    out: list[str] = []
    for ch in d["chapters"]:
        no = ch["no"]
        out.append(f'<section class="chapter" id="chapter-{no}">')
        out.append('<div class="chapter-head">')
        out.append(f'<span class="no">第 {no} 章</span>')
        out.append(f'<h2>{_esc(ch["title"])}</h2>')
        meta_bits: list[str] = []
        if ch["score"]:
            meta_bits.append(f'{ch["score"]} 分')
        if ch["words"]:
            meta_bits.append(f'约 {ch["words"]} 字')
        out.append(f'<span class="score">{_esc(" · ".join(meta_bits) or "正文章节")}</span>')
        out.append('</div>')
        if ch["summary"]:
            out.append(f'<p class="chapter-summary">{_esc(ch["summary"])}</p>')
        if ch["points"]:
            out.append('<ul class="chapter-points">')
            for point in ch["points"]:
                out.append(f'<li>{_esc(point)}</li>')
            out.append('</ul>')
        # chapters[i].html is inserted verbatim: it was sanitized by the service layer.
        out.append(f'<div class="chapter-body">{ch["html"]}</div>')
        out.append('</section>')
    return out


def _render_quote(d: dict[str, Any]) -> list[str]:
    out: list[str] = [
        '<section class="block" id="bid-quote">',
        '<h2 class="sec-title"><span class="sec-no">报</span>报价响应</h2>',
        '<div class="quote-box">',
        f'<div class="quote-cell"><span class="quote-label">预算金额</span><span class="quote-value">{_esc(d["budgetText"] or "—")}</span></div>',
        f'<div class="quote-cell"><span class="quote-label">报价系数</span><span class="quote-value">{_esc(d["ratio"])}</span></div>',
        f'<div class="quote-cell quote-cell--amount"><span class="quote-label">测算报价金额</span><span class="quote-value">{_esc(d["amountText"])}</span></div>',
        '</div>',
        f'<p class="sec-note">{_esc(QUOTE_NOTE)}。预算金额或报价系数无法识别为数字时，测算报价金额显示为「待确认」。</p>',
        '</section>',
    ]
    return out


def _render_basis(d: dict[str, Any]) -> list[str]:
    items, option_chips = _basis_items(d)
    out: list[str] = [
        '<section class="block" id="bid-basis">',
        '<h2 class="sec-title"><span class="sec-no">据</span>编制依据与项目信息</h2>',
    ]
    if items:
        out.append('<dl class="kv">')
        for label, value, wide in items:
            cls = ' class="wide"' if wide else ""
            out.append(f'<div{cls}><dt>{_esc(label)}</dt><dd>{_esc(value)}</dd></div>')
        out.append('</dl>')
    else:
        out.append('<p class="sec-lede">未填写额外的项目说明；编制依据以招标文件及投标配置为准。</p>')
    if option_chips:
        out.append('<ul class="chips">')
        for label, value in option_chips:
            out.append(f'<li class="chip"><b>{_esc(label)}</b>{_esc(value)}</li>')
        out.append('</ul>')
    out.append(
        f'<p class="sec-note">编制模板：{_esc(d["templateName"])} · 生成时间：{_esc(d["generatedAt"] or d["dateText"] or "—")}</p>'
    )
    out.append('</section>')
    return out


def _render_commitments(d: dict[str, Any]) -> list[str]:
    out: list[str] = [
        '<section class="block" id="bid-commitments">',
        '<h2 class="sec-title"><span class="sec-no">诺</span>服务承诺与质量保障</h2>',
        '<ul class="commit-list">',
    ]
    for name, body in _COMMITMENTS:
        out.append(f'<li><b>{_esc(name)}</b>{_esc(body)}</li>')
    out.extend([
        '</ul>',
        f'<p class="sec-note">{_esc(COMMITMENT_NOTE)}</p>',
        '</section>',
    ])
    return out


def _render_footer(d: dict[str, Any]) -> list[str]:
    return [
        '<footer class="doc-foot">',
        f'<p>{_esc(DISCLAIMER)}</p>',
        f'<p class="doc-foot-meta">生成时间：{_esc(d["generatedAt"] or d["dateText"] or "—")} · 模板：{_esc(d["templateName"])} · 可编辑 HTML 初稿</p>',
        '</footer>',
    ]


def _render(tid: str, d: dict[str, Any]) -> str:
    css = _BASE_CSS + _THEME_CSS[tid]
    out: list[str] = [
        "<!doctype html>",
        '<html lang="zh-CN">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{_esc(d['title'])} · {_esc(d['templateName'])}</title>",
        "<style>" + css + "</style>",
        "</head>",
        f'<body class="{_THEME_BODY_CLASS[tid]}">',
        '<main class="doc">',
    ]
    out.extend(_render_cover(d))
    out.extend(_render_toc(d))
    out.extend(_render_letter(d))
    out.extend(_render_qualifications(d))
    out.extend(_render_score_index(d))
    out.extend(_render_chapters(d))
    out.extend(_render_quote(d))
    out.extend(_render_basis(d))
    out.extend(_render_commitments(d))
    out.extend(_render_footer(d))
    out.extend(["</main>", "</body>", "</html>"])
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def render_bid(template_id: str, data: dict) -> str:
    """Render one complete, self-contained, editable bid HTML document.

    Unknown / empty template ids fall back to bid-gov.  All user supplied text
    is HTML-escaped; chapters[i].html is trusted to be already sanitized and is
    inserted verbatim inside its chapter body.  Missing data degrades gracefully.
    """
    tid = _text(template_id).lower()
    if tid not in _TEMPLATE_IDS:
        tid = DEFAULT_TEMPLATE_ID
    prepared = _prepare(data, tid)
    return _render(tid, prepared)


__all__ = ["BID_TEMPLATES", "render_bid", "quote_amount", "parse_ratio", "DEFAULT_TEMPLATE_ID", "DISCLAIMER"]
