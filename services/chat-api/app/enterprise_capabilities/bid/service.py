"""bid_* capabilities: standardised bid (标书) authoring on MOVO business blocks.

Agent-side flow:
  config-drawer (submitted) -> outline-plan (submitted, actionKey=confirm)
  -> bid_start -> bid_section x N -> bid_finish
     (editable HTML artifact + review blocks: metrics / table / risk-list / checklist)
  -> user edits / comments -> revision-request -> bid_save (new artifact version).

Every capability returns a plain dict with a top-level 'success: bool' and
never raises for expected failures.  Jobs live in the Mongo collection
'movo_bid_jobs' (one document per run, owned by tenant/user/conversation).

Public API:
    bid_start, bid_section, bid_finish, bid_save
    bid_start_input_schema, bid_section_input_schema, bid_finish_input_schema, bid_save_input_schema
    normalize_outline, sanitize_section_html, compute_review, build_review_blocks
"""
from __future__ import annotations

import html
import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from typing import TYPE_CHECKING, Any

from app.enterprise_capabilities.blocks import ui_block
from app.movo_ui import blocks as block_hub
from . import templates as bid_templates

if TYPE_CHECKING:  # runtime/__init__ imports catalog, which imports this module's schema
    from app.enterprise_capabilities.runtime.contracts import CapabilityExecutionContext

logger = logging.getLogger(__name__)

JOBS_COLLECTION = "movo_bid_jobs"
TZ_CN = timezone(timedelta(hours=8))

DEFAULT_TEMPLATE_ID = "bid-gov"
MAX_SECTIONS = 14
MIN_SECTION_HTML = 30
MAX_SECTION_HTML = 30_000
MAX_FINAL_HTML = 250_000
MAX_ARTIFACT_ID_CHARS = 128
DEFAULT_WORDS = 1200

NEXT_START = "逐章调用 bid_section（每次一节，按 outline 顺序），全部写完后调用 bid_finish。"
NEXT_FINISH = (
    "标书已生成并保存为可编辑 HTML 产出物（artifact 卡片）；审校结果（评分覆盖/评分索引/待完善风险/资格自查）已渲染为对话块。"
    "用 2–3 句告诉用户：模板、章节数、评分覆盖率、最大的缺口；提示点击正文下方的产出物卡片可在线编辑文字、圈选评论、查看版本、导出 HTML/Word/PDF。"
    "不要复述全文。"
)

QUALIFICATIONS: list[dict[str, Any]] = [
    {"name": "营业执照 / 法人证明", "checked": False, "note": "请上传真实证照扫描件并核对有效期"},
    {"name": "资质证书 / 行业许可", "checked": False, "note": "按招标文件资格要求逐项核对"},
    {"name": "类似业绩证明（合同/中标通知书）", "checked": False, "note": "按评分办法准备近三年同类项目材料"},
    {"name": "社保 / 纳税证明", "checked": False, "note": "按招标文件要求准备"},
    {"name": "信用记录（信用中国查询）", "checked": False, "note": "投标截止前查询并截图留档"},
]

_STATE_LABELS: dict[str, str] = {"covered": "已覆盖", "partial": "部分覆盖", "gap": "待补充"}
_FIELD_LIMITS: dict[str, int] = {
    "projectName": 200, "purchaser": 200, "bidDeadline": 60, "bidType": 60, "budget": 120,
    "bidder": 200, "serviceScope": 2000, "notes": 3000, "contact": 200,
}
SECTION_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,32}$")


# ---------------------------------------------------------------------------
# Small value helpers
# ---------------------------------------------------------------------------


def _text(value: Any, limit: int = 400) -> str:
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, (list, tuple)):
        value = "、".join(part for part in (_text(item, limit) for item in value) if part)
    elif isinstance(value, dict):
        value = "；".join(f"{k}：{_text(v, 80)}" for k, v in list(value.items())[:12])
    text = " ".join(str(value).split()).strip()
    return text[:limit] if limit and limit > 0 else text


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        match = re.search(r"-?\d+(?:\.\d+)?", str(value))
        if not match:
            return None
        try:
            number = float(match.group())
        except ValueError:
            return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def _flag(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "y", "是", "需要", "required")
    return False


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _fail(code: str, message: str, next_hint: str = "", **extra: Any) -> dict[str, Any]:
    out: dict[str, Any] = {
        "success": False,
        "ok": False,
        "code": code,
        "message": message,
        "next": next_hint or "请根据 message 修正参数后重试；若持续失败，请如实告知用户，不要编造结果。",
    }
    out.update(extra)
    return out


# ---------------------------------------------------------------------------
# Section HTML sanitizer (pure)
# ---------------------------------------------------------------------------

ALLOWED_TAGS = frozenset({
    "h2", "h3", "h4", "p", "ul", "ol", "li", "strong", "em", "b", "i", "br", "hr",
    "table", "thead", "tbody", "tr", "th", "td", "blockquote", "span", "div", "section",
    "small", "code", "pre", "sup", "sub", "a",
})
VOID_TAGS = frozenset({"br", "hr"})
# Tags dropped together with their content (script-like / embedding / form controls).
DROP_TAGS = frozenset({
    "script", "style", "iframe", "object", "form",
    "noscript", "template", "svg", "math", "applet", "frameset",
})
# Void drop tags have no end tag: drop the tag only, never enter skip mode.
DROP_VOID_TAGS = frozenset({"embed", "link", "meta", "input", "base", "frame"})
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_\-:.]{1,64}$")
_SAFE_HREF_RE = re.compile(r"^https?://[^\s]+$", re.IGNORECASE)
_TEXT_TAG_RE = re.compile(r"<(?:p|h[2-4]|li|table|blockquote|pre|div|section|td|th)(?:\s[^>]*)?>", re.IGNORECASE)
_TAG_STRIP_RE = re.compile(r"<[^>]*>")
_WS_RE = re.compile(r"\s+")


def _clean_attr(value: Any, limit: int = 200) -> str:
    return " ".join(str(value or "").split())[:limit]


class _SectionSanitizer(HTMLParser):
    """Whitelist-only HTML fragment serializer; everything else is escaped or dropped."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.stack: list[str] = []
        self.skip_stack: list[str] = []
        self.text_chars = 0

    # -- attributes ---------------------------------------------------------
    def _attrs(self, tag: str, attrs: list[tuple[str, str | None]]) -> str:
        parts: list[str] = []
        seen: set[str] = set()
        for raw_name, raw_value in attrs:
            name = (raw_name or "").lower()
            if not name or name in seen:
                continue
            if name == "class":
                text = _clean_attr(raw_value)
                if text:
                    parts.append(f' class="{html.escape(text, quote=True)}"')
                    seen.add(name)
            elif name == "id":
                text = _clean_attr(raw_value, 64)
                if text and _SAFE_ID_RE.match(text):
                    parts.append(f' id="{html.escape(text, quote=True)}"')
                    seen.add(name)
            elif name in ("colspan", "rowspan") and tag in ("td", "th"):
                text = _clean_attr(raw_value, 8)
                if text.isdigit() and 1 <= int(text) <= 100:
                    parts.append(f' {name}="{text}"')
                    seen.add(name)
            elif name == "href" and tag == "a":
                compact = re.sub(r"[\s\x00-\x1f]+", "", str(raw_value or "").strip())
                if _SAFE_HREF_RE.match(compact):
                    parts.append(f' href="{html.escape(compact, quote=True)}" target="_blank" rel="noopener noreferrer"')
                    seen.add("href")
        return "".join(parts)

    # -- tags ---------------------------------------------------------------
    def _implicit_close(self, tag: str) -> None:
        """Close optional-end-tag siblings so the emitted fragment stays balanced."""
        if not self.stack:
            return
        top = self.stack[-1]
        if top == tag and tag in ("li", "tr", "td", "th"):
            self.stack.pop()
            self.out.append(f"</{top}>")
        elif top == "p" and tag in ("p", "h2", "h3", "h4", "div", "section", "ul", "ol", "table", "blockquote", "pre", "hr"):
            self.stack.pop()
            self.out.append("</p>")

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in DROP_VOID_TAGS:
            return
        if self.skip_stack:
            if tag in DROP_TAGS:
                self.skip_stack.append(tag)
            return
        if tag in DROP_TAGS:
            self.skip_stack.append(tag)
            return
        if tag not in ALLOWED_TAGS:
            return  # unknown wrapper: drop the tag, keep its text
        self._implicit_close(tag)
        if tag in VOID_TAGS:
            self.out.append(f"<{tag}>")
            return
        self.out.append(f"<{tag}{self._attrs(tag, attrs)}>")
        self.stack.append(tag)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if self.skip_stack or tag in DROP_TAGS or tag in DROP_VOID_TAGS or tag not in ALLOWED_TAGS:
            return
        self._implicit_close(tag)
        if tag in VOID_TAGS:
            self.out.append(f"<{tag}>")
        else:
            self.out.append(f"<{tag}{self._attrs(tag, attrs)}></{tag}>")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if self.skip_stack:
            if tag in self.skip_stack:
                while self.skip_stack:
                    if self.skip_stack.pop() == tag:
                        break
            return
        if tag not in ALLOWED_TAGS or tag in VOID_TAGS:
            return
        if tag in self.stack:
            while self.stack:
                top = self.stack.pop()
                self.out.append(f"</{top}>")
                if top == tag:
                    break

    # -- text / misc --------------------------------------------------------
    def handle_data(self, data: str) -> None:
        if self.skip_stack or not data:
            return
        self.out.append(html.escape(data, quote=False))
        if data.strip():
            self.text_chars += len(data.strip())

    def handle_comment(self, data: str) -> None:
        return

    def handle_decl(self, decl: str) -> None:
        return

    def handle_pi(self, data: str) -> None:
        return

    def unknown_decl(self, data: str) -> None:
        return


def sanitize_section_html(raw: Any) -> str | None:
    """Return a safe HTML fragment for a bid chapter, or None when nothing remains.

    Only whitelisted tags / attributes survive.  script/style/iframe/object/
    embed/link/meta/form/input (and a few other active-content containers) are
    removed together with their content.  Unknown tags are dropped while their
    text is kept and re-escaped.  Event handlers, style attributes, images and
    non-http(s) links can never reach the output.
    """
    if not isinstance(raw, str) or not raw.strip():
        return None
    parser = _SectionSanitizer()
    try:
        parser.feed(raw)
        parser.close()
    except Exception:  # noqa: BLE001 - malformed input is rejected, never raised
        return None
    while parser.stack:
        parser.out.append(f"</{parser.stack.pop()}>")
    result = "".join(parser.out).strip()
    if not result or parser.text_chars == 0:
        return None
    return result


def _visible_text(fragment: str) -> str:
    return _TAG_STRIP_RE.sub("", fragment or "").strip()


def _has_text_tag(fragment: str) -> bool:
    return bool(_TEXT_TAG_RE.search(fragment or ""))


def _plain_text(fragment: Any) -> str:
    """Text length basis: strip tags, unescape entities, drop all whitespace."""
    if not isinstance(fragment, str) or not fragment:
        return ""
    text = _TAG_STRIP_RE.sub("", fragment)
    text = html.unescape(text)
    return _WS_RE.sub("", text)


# ---------------------------------------------------------------------------
# Config drawer / outline normalisation (pure)
# ---------------------------------------------------------------------------


def _clean_fields(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}
    for key, value in raw.items():
        if not isinstance(key, str):
            continue
        name = key.strip()[:64]
        if not name or name.startswith("$") or name in out or value is None:
            continue
        if isinstance(value, bool):
            out[name] = value
        elif isinstance(value, (int, float)):
            if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
                continue
            out[name] = value
        elif isinstance(value, (list, tuple)):
            items = [_text(item, 200) for item in list(value)[:20]]
            items = [item for item in items if item]
            if items:
                out[name] = items
        elif isinstance(value, dict):
            text = _text(value, 1000)
            if text:
                out[name] = text
        else:
            text = _text(value, _FIELD_LIMITS.get(name, 1000))
            if text:
                out[name] = text
    return out


def _clean_options(raw: Any) -> dict[str, Any]:
    """JSON-safe shallow copy of the drawer options (quoteRatio / depth / focus / ...)."""
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}
    for key, value in raw.items():
        if not isinstance(key, str):
            continue
        name = key.strip()[:60]
        if not name or name.startswith("$") or value is None:
            continue
        if isinstance(value, bool):
            out[name] = value
        elif isinstance(value, (int, float)):
            if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
                continue
            out[name] = value
        elif isinstance(value, (list, tuple)):
            out[name] = [_text(item, 200) for item in list(value)[:20] if _text(item, 200)]
        else:
            out[name] = _text(value, 500)
    return out


def _fields_from_response(values: Any) -> dict[str, Any]:
    """Expand the drawer fields; legacy shape values.values is supported too."""
    if not isinstance(values, dict):
        return {}
    raw = values.get("fields") if isinstance(values.get("fields"), dict) else {}
    if not raw and isinstance(values.get("values"), dict):
        raw = values["values"]
    return _clean_fields(raw)


def _normalize_points(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        raw = [part.strip(" -•·*\t") for part in value.splitlines()]
    elif isinstance(value, (list, tuple)):
        raw = list(value)
    else:
        raw = [value]
    out: list[str] = []
    for item in raw:
        if isinstance(item, dict):
            item = item.get("text") or item.get("title") or item.get("content") or ""
        text = _text(item, 200)
        if text:
            out.append(text)
        if len(out) >= 8:
            break
    return out


def _normalize_words(value: Any) -> int:
    number = _number(value)
    if number is None or number <= 0:
        return DEFAULT_WORDS
    return max(200, min(20000, int(round(number))))


def _normalize_score(value: Any) -> int:
    number = _number(value)
    if number is None:
        return 0
    return max(0, min(100, int(round(number))))


def normalize_outline(raw: Any) -> list[dict[str, Any]]:
    """Normalise outline sections; returns [] when nothing usable (caller maps to outline_empty).

    Each section: {id, title, summary, points, score, words, required}.
    Missing / invalid / duplicate ids become ch1..chN; sections without a title are skipped;
    at most 14 sections survive.
    """
    if isinstance(raw, dict):
        raw = raw.get("sections")
    if not isinstance(raw, (list, tuple)):
        return []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in list(raw)[:200]:
        if len(out) >= MAX_SECTIONS:
            break
        if isinstance(item, str):
            item = {"title": item}
        if not isinstance(item, dict):
            continue
        title = _text(item.get("title") or item.get("name"), 120)
        if not title:
            continue
        sid = str(item.get("id") or "").strip()
        if not SECTION_ID_RE.match(sid) or sid in seen:
            base = f"ch{len(out) + 1}"
            sid = base
            suffix = 1
            while sid in seen:
                sid = f"{base}_{suffix}"[:32]
                suffix += 1
        seen.add(sid)
        out.append({
            "id": sid,
            "title": title,
            "summary": _text(item.get("summary") or item.get("description") or item.get("desc"), 400),
            "points": _normalize_points(item.get("points")),
            "score": _normalize_score(item.get("score")),
            "words": _normalize_words(item.get("words")),
            "required": _flag(item.get("required")),
        })
    return out


async def _newest_block_of_type(context: "CapabilityExecutionContext", types: tuple[str, ...]) -> dict[str, Any] | None:
    """Newest block of the given types in creation order, regardless of submission state.

    Used for the outline gate: after a revise the newest outline-plan is pending again, and
    an older confirmed outline must never silently satisfy the confirmation gate.
    """
    try:
        blocks = await block_hub.list_blocks(
            context.conversation_id,
            main_id=context.tenant_id,
            user_id=context.user_id,
            limit=200,
        )
    except Exception:  # noqa: BLE001 - discovery is best effort
        return None
    candidates = [item for item in blocks if isinstance(item, dict) and str(item.get("type") or "") in types]
    return candidates[-1] if candidates else None


def _outline_from_block(doc: dict[str, Any]) -> list[dict[str, Any]]:
    """Resolve the confirmed outline: response.values.outline -> payload.outline -> payload.sections."""
    response = doc.get("response") if isinstance(doc.get("response"), dict) else {}
    values = response.get("values") if isinstance(response.get("values"), dict) else {}
    payload = doc.get("payload") if isinstance(doc.get("payload"), dict) else {}
    candidates: list[Any] = []
    for holder in (values.get("outline"), payload.get("outline")):
        if isinstance(holder, dict) and isinstance(holder.get("sections"), list):
            candidates.append(holder.get("sections"))
        elif isinstance(holder, (list, tuple)):
            candidates.append(list(holder))
    if isinstance(payload.get("sections"), list):
        candidates.append(payload.get("sections"))
    for candidate in candidates:
        sections = normalize_outline(candidate)
        if sections:
            return sections
    return []


def _template_lookup() -> dict[str, dict[str, Any]]:
    table: dict[str, dict[str, Any]] = {}
    for item in bid_templates.BID_TEMPLATES:
        table[str(item.get("id") or "").lower()] = item
        table[str(item.get("name") or "").lower()] = item
    return table


def _resolve_template(raw: Any) -> dict[str, Any]:
    key = _text(raw, 60).lower()
    lookup = _template_lookup()
    hit = lookup.get(key) if key else None
    if hit is None and key:
        for item in bid_templates.BID_TEMPLATES:
            name = str(item.get("name") or "").lower()
            if name and (key in name or name in key):
                hit = item
                break
    if hit is None:
        hit = next((item for item in bid_templates.BID_TEMPLATES if item.get("recommended")), bid_templates.BID_TEMPLATES[0])
    return hit


def _quote_ratio(options: dict[str, Any], fields: dict[str, Any], values: dict[str, Any]) -> str:
    for candidate in (options.get("quoteRatio"), fields.get("quoteRatio"), values.get("quoteRatio")):
        text = _text(candidate, 20)
        if text:
            return text
    return "100%"


def _default_title(fields: dict[str, Any], explicit: Any) -> str:
    given = _text(explicit, 120)
    if given:
        return given
    project = _text(fields.get("projectName"), 80) or "投标项目"
    kind = _text(fields.get("bidType"), 30) or "投标文件"
    return _text(f"{project} {kind}", 120) or "投标项目 投标文件"


# ---------------------------------------------------------------------------
# Review computation (pure)
# ---------------------------------------------------------------------------


def compute_review(outline: Any, sections_html: Any, fields: Any = None) -> dict[str, Any]:
    """Self-assessment of a draft: per-section word coverage against target words.

    covered: actual >= 60% of target (full score); partial: >= 30% (half score, rounded);
    gap: below 30% (0 score).  coverage = round(100 * coveredScore / totalScore), or 100
    when the outline carries no scores at all.
    """
    del fields  # reserved for future checks; the current rubric only needs outline + html
    outline_list = [s for s in (outline or []) if isinstance(s, dict)] if isinstance(outline, (list, tuple)) else []
    html_map = sections_html if isinstance(sections_html, dict) else {}
    sections: list[dict[str, Any]] = []
    gaps: list[dict[str, Any]] = []
    total_score = 0
    covered_score = 0
    total_words = 0
    target_words = 0
    for index, sec in enumerate(outline_list, start=1):
        sid = str(sec.get("id") or f"ch{index}")
        title = str(sec.get("title") or "")
        try:
            target = int(sec.get("words") or DEFAULT_WORDS)
        except (TypeError, ValueError):
            target = DEFAULT_WORDS
        if target <= 0:
            target = DEFAULT_WORDS
        try:
            score = int(sec.get("score") or 0)
        except (TypeError, ValueError):
            score = 0
        raw_html = html_map.get(sid)
        actual = len(_plain_text(raw_html if isinstance(raw_html, str) else ""))
        ratio = actual / target if target > 0 else 0.0
        if ratio >= 0.6:
            state = "covered"
        elif ratio >= 0.3:
            state = "partial"
        else:
            state = "gap"
        total_score += score
        total_words += actual
        target_words += target
        if state == "covered":
            covered_score += score
        elif state == "partial":
            covered_score += round(0.5 * score)
        sections.append({"id": sid, "title": title, "score": score, "state": state, "words": actual, "target": target})
        if state != "covered":
            pct = int(round(100 * actual / target)) if target > 0 else 0
            gaps.append({
                "sectionId": sid,
                "title": title,
                "state": state,
                "words": actual,
                "target": target,
                "note": f"目标约 {target} 字，已写 {actual} 字（{pct}%）",
            })
    coverage = int(round(100 * covered_score / total_score)) if total_score > 0 else 100
    return {
        "totalScore": total_score,
        "coveredScore": covered_score,
        "coverage": coverage,
        "totalWords": total_words,
        "targetWords": target_words,
        "sections": sections,
        "gaps": gaps,
        "qualifications": [dict(item) for item in QUALIFICATIONS],
    }


# ---------------------------------------------------------------------------
# Review blocks (pure builders; validated with block_hub.validate_block)
# ---------------------------------------------------------------------------


def _review_ids(job: dict[str, Any]) -> dict[str, str]:
    job_id = str(job.get("_id") or "")
    short = job_id[4:] if job_id.startswith("bid_") else job_id
    short = re.sub(r"[^A-Za-z0-9_-]", "", short)[:24] or "job"
    return {name: f"bid_review_{name}_{short}" for name in ("metrics", "table", "risks", "check")}


def build_review_blocks(job: dict[str, Any], review: dict[str, Any]) -> list[dict[str, Any]]:
    """Build the four review blocks for a finished bid: metrics, table, risk-list, checklist."""
    ids = _review_ids(job)
    outline = [s for s in (job.get("outline") or []) if isinstance(s, dict)]
    sections = [s for s in (review.get("sections") or []) if isinstance(s, dict)]
    gaps = [g for g in (review.get("gaps") or []) if isinstance(g, dict)]
    qualifications = [q for q in (review.get("qualifications") or []) if isinstance(q, dict)]
    total = len(sections)

    metrics = {
        "id": ids["metrics"],
        "type": "metrics",
        "state": "done",
        "meta": {"title": "审校结果 · 评分覆盖", "subtitle": "AI 对当前草稿的自评，非评标结果", "tone": "info"},
        "payload": {
            "items": [
                {
                    "label": "评分覆盖",
                    "value": f"{review.get('coverage', 0)}%",
                    "detail": f"覆盖 {review.get('coveredScore', 0)}/{review.get('totalScore', 0)} 分",
                },
                {
                    "label": "正文字数",
                    "value": review.get("totalWords", 0),
                    "unit": "字",
                    "detail": f"目标约 {review.get('targetWords', 0)} 字",
                },
                {"label": "章节", "value": f"{total}/{total}", "detail": "全部章节已写完"},
            ],
            "note": "覆盖率为草稿自评口径：按章节字数是否达到目标的比例折算；不构成评标结果。",
        },
    }

    rows: list[dict[str, Any]] = []
    for index, sec in enumerate(sections, start=1):
        rows.append({
            "no": f"{index:02d}",
            "item": str(sec.get("title") or ""),
            "score": int(sec.get("score") or 0),
            "chapter": f"第 {index} 章",
            "words": int(sec.get("words") or 0),
            "state": _STATE_LABELS.get(str(sec.get("state") or ""), "—"),
        })
    table = {
        "id": ids["table"],
        "type": "table",
        "state": "done",
        "meta": {"title": "评分索引表", "subtitle": "评分项 → 章节 → 自评", "tone": "info"},
        "payload": {
            "columns": [
                {"key": "no", "label": "#", "align": "left"},
                {"key": "item", "label": "评分项", "align": "left"},
                {"key": "score", "label": "分值", "align": "right"},
                {"key": "chapter", "label": "对应章节", "align": "left"},
                {"key": "words", "label": "已写字数", "align": "right"},
                {"key": "state", "label": "自评", "align": "left"},
            ],
            "rows": rows,
            "note": "自评基于已写章节的字数覆盖率，供自查。",
        },
    }

    risk_items: list[dict[str, str]] = []
    for gap in gaps:
        sid = str(gap.get("sectionId") or "")
        no = next((i for i, s in enumerate(outline, start=1) if str(s.get("id")) == sid), 0)
        state = str(gap.get("state") or "")
        title = str(gap.get("title") or "")
        risk_items.append({
            "level": "high" if state == "gap" else "medium",
            "clause": f"第 {no} 章 · {title}" if no else (title or "章节"),
            "issue": str(gap.get("note") or ""),
            "suggestion": "补充该章内容至目标字数，并对照评分细则逐条响应",
        })
    if not risk_items:
        risk_items.append({
            "level": "low",
            "clause": "人工复核",
            "issue": "AI 生成草稿需人工核对资质、业绩、报价与签章信息",
            "suggestion": "对照招标文件逐项复核后定稿",
        })
    risks = {
        "id": ids["risks"],
        "type": "risk-list",
        "state": "done",
        "meta": {"title": "待完善与风险提示", "subtitle": f"{len(gaps)} 项待补充", "tone": "warning"},
        "payload": {"items": risk_items, "note": "以上为草稿自审，不构成评标结论或法律意见。"},
    }

    check_items = [
        {"label": str(q.get("name") or "自查项"), "detail": str(q.get("note") or ""), "checked": False}
        for q in qualifications
    ]
    checklist = {
        "id": ids["check"],
        "type": "checklist",
        "state": "done",
        "meta": {"title": "资格与响应自查清单", "subtitle": "提交前请逐项人工核对", "tone": "info"},
        "payload": {
            "items": check_items,
            "note": "以上为待核对项，请按招标文件逐项准备真实证明材料。",
        },
    }
    return [metrics, table, risks, checklist]


# ---------------------------------------------------------------------------
# Block helpers
# ---------------------------------------------------------------------------


async def _ui_block_safe(arguments: dict[str, Any], context: "CapabilityExecutionContext") -> dict[str, Any]:
    try:
        result = await ui_block(arguments, context)
    except Exception as exc:  # noqa: BLE001 - a block write failure must never crash the turn
        logger.warning("bid: ui_block raised %s: %s", type(exc).__name__, str(exc)[:200])
        return {"success": False, "ok": False, "code": "ui_block_exception", "message": str(exc)[:200]}
    if not isinstance(result, dict):
        return {"success": False, "ok": False, "code": "ui_block_bad_result", "message": "ui_block returned no result"}
    return result


def _block_directive(block_result: dict[str, Any], fallback_block_id: str) -> dict[str, Any]:
    """Public block directive taken from a successful ui_block call.

    ui_block returns ``__movo_ui`` as {v, type:'block', blockId}; the runtime's
    handle_tool_ui enriches it into the full public directive (blockType / seq /
    state / version), so we pass that value through untouched. The minimal
    reference is only a fallback for a ui_block implementation that omits it.
    """
    directive = block_result.get("__movo_ui") if isinstance(block_result, dict) else None
    if isinstance(directive, dict) and directive.get("type") == "block" and directive.get("blockId"):
        return dict(directive)
    return {"v": 2, "type": "block", "blockId": fallback_block_id}


def _task_sections(outline: list[dict[str, Any]], sections_html: dict[str, str]) -> tuple[list[dict[str, Any]], str]:
    sections: list[dict[str, Any]] = []
    next_section_id = ""
    for sec in outline:
        sid = str(sec.get("id") or "")
        title = str(sec.get("title") or "")
        if sid in sections_html:
            status = "done"
        elif not next_section_id:
            status = "running"
            next_section_id = sid
        else:
            status = "pending"
        sections.append({"id": sid, "title": title, "status": status})
    return sections, next_section_id


def _task_meta(subtitle: str, tone: str = "info") -> dict[str, str]:
    return {"title": "编写标书", "subtitle": subtitle, "tone": tone}


def _start_task_block(job: dict[str, Any]) -> dict[str, Any]:
    outline = job.get("outline") or []
    sections, _ = _task_sections(outline, {})
    first_title = str(outline[0].get("title") or "") if outline else ""
    return {
        "id": job["task_block_id"],
        "type": "task",
        "state": "running",
        "meta": _task_meta("正在生成章节正文"),
        "payload": {
            "percent": 6,
            "stage": f"准备编写：第 1 章 {first_title}".strip(),
            "sections": sections,
            "chapters": len(outline),
            "done": 0,
        },
    }


def _progress_task_block(job: dict[str, Any], sections_html: dict[str, str], *, percent: int, done: int, section_title: str) -> dict[str, Any]:
    outline = job.get("outline") or []
    sections, _ = _task_sections(outline, sections_html)
    return {
        "id": job["task_block_id"],
        "type": "task",
        "state": "running",
        "meta": _task_meta("正在生成章节正文"),
        "payload": {
            "percent": percent,
            "stage": f"已写完 {done}/{len(outline)} 章：{section_title}",
            "sections": sections,
            "chapters": len(outline),
            "done": done,
        },
    }


def _done_task_block(job: dict[str, Any]) -> dict[str, Any]:
    outline = job.get("outline") or []
    sections = [{"id": str(s.get("id") or ""), "title": str(s.get("title") or ""), "status": "done"} for s in outline]
    return {
        "id": job["task_block_id"],
        "type": "task",
        "state": "done",
        "meta": _task_meta("标书已生成，等待审校", "positive"),
        "payload": {
            "percent": 100,
            "stage": "标书已生成，等待审校",
            "sections": sections,
            "chapters": len(outline),
            "done": len(outline),
        },
    }


# ---------------------------------------------------------------------------
# Block lookups / job store helpers
# ---------------------------------------------------------------------------


async def _read_owned_block(block_id: str, context: "CapabilityExecutionContext") -> dict[str, Any] | None:
    doc = await block_hub.get_block(block_id)
    if not isinstance(doc, dict):
        return None
    if str(doc.get("main_id") or "") != str(context.tenant_id or ""):
        return None
    if str(doc.get("user_id") or "") != str(context.user_id or ""):
        return None
    conversation = str(context.conversation_id or "")
    if conversation and str(doc.get("conversationId") or "") != conversation:
        return None
    return doc


async def _latest_block_of_type(context: "CapabilityExecutionContext", types: tuple[str, ...]) -> dict[str, Any] | None:
    try:
        blocks = await block_hub.list_blocks(
            context.conversation_id,
            main_id=context.tenant_id,
            user_id=context.user_id,
            limit=200,
        )
    except Exception:  # noqa: BLE001 - discovery is best effort
        return None
    candidates = [item for item in blocks if isinstance(item, dict) and str(item.get("type") or "") in types]
    if not candidates:
        return None
    submitted = [item for item in candidates if isinstance(item.get("response"), dict)]
    pool = submitted or candidates
    return pool[-1]


def _jobs() -> Any:
    from app.core.db import get_db

    return get_db()[JOBS_COLLECTION]


def _owner_matches(doc: dict[str, Any], context: "CapabilityExecutionContext") -> bool:
    return (
        str(doc.get("main_id") or "") == str(context.tenant_id or "")
        and str(doc.get("user_id") or "") == str(context.user_id or "")
        and str(doc.get("conversation_id") or "") == str(context.conversation_id or "")
    )


# ---------------------------------------------------------------------------
# 1) bid_start
# ---------------------------------------------------------------------------


async def bid_start(arguments: dict[str, Any], context: "CapabilityExecutionContext") -> dict[str, Any]:
    """Validate the submitted config drawer + confirmed outline, create a job and a progress task block."""
    args = arguments if isinstance(arguments, dict) else {}

    # ---- 1. config drawer --------------------------------------------------
    drawer_explicit = _text(args.get("drawerBlockId"), 64)
    drawer_doc: dict[str, Any] | None = None
    try:
        if drawer_explicit:
            drawer_doc = await _read_owned_block(drawer_explicit, context)
            if drawer_doc is not None and str(drawer_doc.get("type") or "") != "config-drawer":
                drawer_doc = None
            if drawer_doc is None:
                return _fail(
                    "config_drawer_not_found",
                    f"未找到投标配置抽屉块 {drawer_explicit}，或该块不属于当前会话。",
                    "先调用 ui_block 渲染 config-drawer（投标配置：模板 + 项目字段），等用户在抽屉提交后再继续。",
                )
        else:
            drawer_doc = await _latest_block_of_type(context, ("config-drawer",))
    except Exception:  # noqa: BLE001
        logger.exception("bid_start: config drawer lookup failed")
        drawer_doc = None
    if drawer_doc is None:
        return _fail(
            "config_drawer_not_found",
            "本会话还没有投标配置抽屉，不能开始编写标书。",
            "先调用 ui_block 渲染 config-drawer（投标配置：模板 + 项目字段），等用户在抽屉提交后再继续。",
        )
    response = drawer_doc.get("response")
    if not isinstance(response, dict) or not isinstance(response.get("values"), dict):
        return _fail(
            "config_drawer_not_submitted",
            "用户尚未在投标配置抽屉中确认并提交，不能开始编写标书。",
            "请让用户点击对话里的「投标配置」卡片（或页面右上角入口），选择模板、报价系数与编制深度，核对项目信息后提交；"
            "收到 [块提交] 后再生成大纲并等待确认。",
            blockId=str(drawer_doc.get("id") or ""),
        )
    values: dict[str, Any] = response["values"]
    legacy = values.get("values") if isinstance(values.get("values"), dict) else {}
    fields = _fields_from_response(values)
    options = _clean_options(values.get("options"))

    # ---- 2. outline-plan confirmation gate ---------------------------------
    outline_explicit = _text(args.get("outlineBlockId"), 64)
    outline_doc: dict[str, Any] | None = None
    try:
        if outline_explicit:
            outline_doc = await _read_owned_block(outline_explicit, context)
            if outline_doc is not None and str(outline_doc.get("type") or "") != "outline-plan":
                outline_doc = None
            if outline_doc is None:
                return _fail(
                    "outline_block_not_found",
                    f"未找到大纲规划卡 {outline_explicit}，或该块不属于当前会话。",
                    "先用 ui_block 渲染 outline-plan（大纲规划卡，state=pending），等用户点「确认大纲，开始编写标书」后再调用 bid_start。",
                )
        else:
            outline_doc = await _newest_block_of_type(context, ("outline-plan",))
    except Exception:  # noqa: BLE001
        logger.exception("bid_start: outline lookup failed")
        outline_doc = None
    if outline_doc is None:
        return _fail(
            "outline_block_not_found",
            "本会话还没有标书大纲规划卡，不能开始编写标书。",
            "先用 ui_block 渲染 outline-plan（大纲规划卡，state=pending），等用户确认后再调用 bid_start。",
        )
    outline_response = outline_doc.get("response")
    outline_action = str(outline_response.get("actionKey") or "") if isinstance(outline_response, dict) else ""
    outline_values = (
        outline_response.get("values")
        if isinstance(outline_response, dict) and isinstance(outline_response.get("values"), dict)
        else {}
    )
    outline_decision = str(outline_values.get("decision") or "").strip()
    outline_confirmed = (
        str(outline_doc.get("state") or "") == "submitted"
        and outline_action == "confirm"
        and (not outline_decision or outline_decision == "confirm")
    )
    if not outline_confirmed:
        return _fail(
            "outline_not_confirmed",
            "标书大纲尚未经用户确认，不能开始编写标书。",
            "请等待用户在标书大纲卡上点「确认大纲，开始编写标书」；若用户提交了修改意见，请先按意见调整并重新渲染新的 outline-plan 块"
            "（新 id、state=pending）后再等待确认；不要先调用 bid_start。",
            blockId=str(outline_doc.get("id") or ""),
            actionKey=outline_action,
        )

    outline = _outline_from_block(outline_doc)
    if not outline:
        return _fail(
            "outline_empty",
            "已确认的大纲里没有可用的章节，无法开始编写标书。",
            "请重新渲染 outline-plan，payload.sections 至少包含一章（含 title），再让用户确认。",
        )

    # ---- 3. template / title / ratio --------------------------------------
    template_raw = (
        _text(args.get("templateId"), 60)
        or _text(values.get("templateId"), 60)
        or _text(fields.get("templateId"), 60)
        or _text(options.get("templateId"), 60)
        or _text(legacy.get("templateId"), 60)
    )
    template = _resolve_template(template_raw)
    template_id = str(template.get("id") or DEFAULT_TEMPLATE_ID)
    template_name = str(template.get("name") or "")
    title = _default_title(fields, args.get("title"))
    quote_ratio = _quote_ratio(options, fields, values)

    # ---- 4. create job + progress task block --------------------------------
    now = _now()
    job_id = "bid_" + uuid.uuid4().hex[:12]
    task_block_id = "bid_task_" + uuid.uuid4().hex[:8]
    job: dict[str, Any] = {
        "_id": job_id,
        "main_id": str(context.tenant_id or ""),
        "user_id": str(context.user_id or ""),
        "conversation_id": str(context.conversation_id or ""),
        "message_id": str(getattr(context, "message_id", "") or ""),
        "title": title,
        "template_id": template_id,
        "template_name": template_name,
        "fields": fields,
        "options": options,
        "outline": outline,
        "quote_ratio": quote_ratio,
        "sections_html": {},
        "status": "running",
        "percent": 6,
        "task_block_id": task_block_id,
        "created_at": now,
        "updated_at": now,
    }
    try:
        await _jobs().insert_one(job)
    except Exception:  # noqa: BLE001
        logger.exception("bid_start: job insert failed")
        return _fail(
            "job_create_failed",
            "标书任务创建失败，请稍后重试。",
            "稍后重试 bid_start；不要向用户声称已开始编写。",
        )
    block_result = await _ui_block_safe({"block": _start_task_block(job)}, context)
    if not block_result.get("success"):
        logger.warning(
            "bid_start: task block write failed job=%s code=%s",
            job_id, block_result.get("code"),
        )
        try:
            await _jobs().delete_one({"_id": job_id})
        except Exception:  # noqa: BLE001
            logger.warning("bid_start: failed to clean up job %s after block write failure", job_id)
        return _fail(
            "block_write_failed",
            "编写进度卡渲染失败，标书任务已取消。",
            "请稍后重试 bid_start；若持续失败，请如实告知用户。",
        )

    out: dict[str, Any] = {
        "success": True,
        "ok": True,
        "jobId": job_id,
        "taskBlockId": task_block_id,
        "title": title,
        "templateId": template_id,
        "templateName": template_name,
        "outline": [
            {"id": s["id"], "title": s["title"], "score": s["score"], "words": s["words"], "summary": s["summary"]}
            for s in outline
        ],
        "next": NEXT_START,
        # Public block directive for the progress task card. Use ui_block's own
        # __movo_ui (the runtime's handle_tool_ui enriches it to the full public
        # directive shape); never hand-build blockType/seq/state/version here.
        "__movo_ui": _block_directive(block_result, task_block_id),
    }
    return out


# ---------------------------------------------------------------------------
# 2) bid_section
# ---------------------------------------------------------------------------


async def bid_section(arguments: dict[str, Any], context: "CapabilityExecutionContext") -> dict[str, Any]:
    """Write one sanitized chapter into a running job and refresh the progress task block."""
    args = arguments if isinstance(arguments, dict) else {}
    job_id = _text(args.get("jobId"), 64)
    section_id = _text(args.get("sectionId"), 64)
    if not job_id or not section_id:
        return _fail(
            "invalid_arguments",
            "缺少 jobId 或 sectionId。",
            "传入 bid_start 返回的 jobId 与 outline 中的 sectionId。",
        )
    try:
        job = await _jobs().find_one({"_id": job_id})
    except Exception:  # noqa: BLE001
        logger.exception("bid_section: job lookup failed job=%s", job_id)
        return _fail("job_store_unavailable", "标书任务存储暂时不可用，请稍后重试。", "稍后重试 bid_section。")
    if not isinstance(job, dict) or not _owner_matches(job, context):
        return _fail(
            "job_not_found",
            f"找不到当前会话的标书任务 {job_id}，或任务不属于当前用户/会话。",
            "请使用 bid_start 返回的 jobId；不要跨会话复用。",
        )
    if str(job.get("status") or "") != "running":
        return _fail(
            "job_not_running",
            f"标书任务当前状态为 {str(job.get('status') or '')}，不能再写入章节。",
            "任务已完成或已结束：如需修改已生成的标书，请等待用户批注后调用 bid_save 保存修订版。",
        )
    outline = [s for s in (job.get("outline") or []) if isinstance(s, dict) and s.get("id")]
    target = next((s for s in outline if str(s.get("id")) == section_id), None)
    if target is None:
        return _fail(
            "unknown_section",
            f"sectionId {section_id} 不在当前大纲中。",
            "请使用 bid_start 返回的 outline[].id 之一。",
            sections=[str(s.get("id")) for s in outline],
        )
    sections_html: dict[str, str] = dict(job.get("sections_html") or {})
    if section_id in sections_html:
        return _fail(
            "section_already_written",
            f"章节 {section_id} 已写入，不能重复写入或覆盖。",
            "不要重写已完成的章节；请继续写下一个未写章节，全部写完后调用 bid_finish。",
            sectionId=section_id,
        )

    raw_html = args.get("html")
    if not isinstance(raw_html, str) or not raw_html.strip():
        return _fail(
            "invalid_html",
            "html 必须是非空的 HTML 片段字符串。",
            "传入本章正文 HTML 片段（如 <h3>…</h3><p>…</p>），不要包含 <html>/<body>/<script>。",
        )
    if len(raw_html) > MAX_SECTION_HTML:
        return _fail(
            "html_too_long",
            f"html 超过 {MAX_SECTION_HTML} 字符上限（{len(raw_html)}）。",
            "精简本章内容或拆成更短的段落后重试（单章最多 30000 字符）。",
        )
    if len(raw_html.strip()) < MIN_SECTION_HTML:
        return _fail(
            "html_too_short",
            f"html 太短（{len(raw_html.strip())} 字符），正文至少 {MIN_SECTION_HTML} 字符。",
            "补充本章正文内容（至少 30 字符的 HTML 片段）后重试。",
        )
    cleaned = sanitize_section_html(raw_html)
    if not cleaned or not _has_text_tag(cleaned) or not _visible_text(cleaned):
        return _fail(
            "invalid_html",
            "html 清洗后为空，或缺少可用的正文文本标签（如 <p>/<h3>/<li>/<table>）。",
            "仅使用 <h3>/<h4>/<p>/<ul>/<li>/<table> 等白名单标签编写正文；不要使用 <script>/<style>/<iframe>/<img> 或内联事件。",
        )

    sections_html[section_id] = cleaned
    total = len(outline)
    done = sum(1 for s in outline if str(s.get("id")) in sections_html)
    percent = min(95, 8 + round(84 * done / total))
    now = _now()
    try:
        await _jobs().update_one(
            {"_id": job_id},
            {"$set": {"sections_html": sections_html, "percent": percent, "updated_at": now}},
        )
    except Exception:  # noqa: BLE001
        logger.exception("bid_section: job update failed job=%s", job_id)
        return _fail(
            "job_store_unavailable",
            "章节保存失败：标书任务存储暂时不可用，请稍后重试。",
            "稍后重试同一 bid_section；不要跳过本章继续下一章。",
        )

    title = str(target.get("title") or section_id)
    push = await _ui_block_safe(
        {"block": _progress_task_block(job, sections_html, percent=percent, done=done, section_title=title)},
        context,
    )
    _, next_section_id = _task_sections(outline, sections_html)
    out: dict[str, Any] = {
        "success": True,
        "ok": True,
        "jobId": job_id,
        "sectionId": section_id,
        "done": done,
        "total": total,
        "percent": percent,
        "nextSectionId": next_section_id,
        "next": (
            "继续调用 bid_section 写下一节。"
            if done < total
            else "全部章节已写完，调用 bid_finish 生成标书 HTML。"
        ),
    }
    if push.get("success"):
        out["__movo_ui"] = _block_directive(push, str(job.get("task_block_id") or ""))
    else:
        out["warning"] = "进度卡更新失败（章节已保存）：" + str(push.get("code") or "unknown")
        logger.warning(
            "bid_section: task block update failed job=%s code=%s",
            job_id, push.get("code"),
        )
    return out


# ---------------------------------------------------------------------------
# 3) bid_finish
# ---------------------------------------------------------------------------


async def bid_finish(arguments: dict[str, Any], context: "CapabilityExecutionContext") -> dict[str, Any]:
    """Render the full bid HTML, return the artifact directive, finalize the job and emit review blocks."""
    args = arguments if isinstance(arguments, dict) else {}
    job_id = _text(args.get("jobId"), 64)
    if not job_id:
        return _fail("invalid_arguments", "缺少 jobId。", "传入 bid_start 返回的 jobId。")
    try:
        job = await _jobs().find_one({"_id": job_id})
    except Exception:  # noqa: BLE001
        logger.exception("bid_finish: job lookup failed job=%s", job_id)
        return _fail("job_store_unavailable", "标书任务存储暂时不可用，请稍后重试。", "稍后重试 bid_finish。")
    if not isinstance(job, dict) or not _owner_matches(job, context):
        return _fail(
            "job_not_found",
            f"找不到当前会话的标书任务 {job_id}，或任务不属于当前用户/会话。",
            "请使用 bid_start 返回的 jobId；不要跨会话复用。",
        )
    status = str(job.get("status") or "")
    if status not in ("running", "done"):
        return _fail(
            "job_not_running",
            f"标书任务当前状态为 {status}，不能生成标书。",
            "请重新调用 bid_start 创建新的编写任务。",
        )
    outline = [s for s in (job.get("outline") or []) if isinstance(s, dict) and s.get("id")]
    if not outline:
        return _fail("outline_empty", "标书任务缺少大纲章节，无法生成。", "请重新调用 bid_start 创建新的编写任务。")
    raw_sections = job.get("sections_html") if isinstance(job.get("sections_html"), dict) else {}
    sections_html: dict[str, str] = {
        str(key): value for key, value in raw_sections.items() if isinstance(value, str) and value.strip()
    }
    pending = [s for s in outline if str(s.get("id")) not in sections_html]
    if pending:
        ids = [str(s.get("id")) for s in pending]
        labels = [
            f"第 {index} 章 {str(s.get('title') or s.get('id'))}"
            for index, s in enumerate(outline, start=1)
            if str(s.get("id")) in ids
        ]
        label_text = "、".join(labels)
        if len(label_text) > 200:
            label_text = label_text[:199] + "…"
        return {
            "success": False,
            "ok": False,
            "code": "sections_pending",
            "pending": ids,
            "message": f"还有 {len(ids)} 章未写：{label_text}",
            "next": "继续调用 bid_section。",
        }

    fields = job.get("fields") if isinstance(job.get("fields"), dict) else {}
    options = job.get("options") if isinstance(job.get("options"), dict) else {}
    title = str(job.get("title") or "投标文件")
    template_id = str(job.get("template_id") or DEFAULT_TEMPLATE_ID)
    template_name = str(job.get("template_name") or "")
    if not template_name:
        template = _resolve_template(template_id)
        template_id = str(template.get("id") or DEFAULT_TEMPLATE_ID)
        template_name = str(template.get("name") or "")
    ratio = _text(job.get("quote_ratio"), 20) or _text(options.get("quoteRatio"), 20) or "100%"

    review = compute_review(outline, sections_html, fields)
    generated_at = datetime.now(TZ_CN).isoformat(timespec="seconds")
    amount = bid_templates.quote_amount(fields.get("budget"), ratio)

    outline_rows: list[dict[str, Any]] = []
    chapters: list[dict[str, Any]] = []
    for no, sec in enumerate(outline, start=1):
        row: dict[str, Any] = {
            "id": str(sec.get("id") or ""),
            "no": no,
            "title": str(sec.get("title") or ""),
            "summary": str(sec.get("summary") or ""),
            "points": [str(p) for p in (sec.get("points") or []) if isinstance(p, str)],
            "score": int(sec.get("score") or 0),
            "words": int(sec.get("words") or 0),
            "required": bool(sec.get("required")),
        }
        outline_rows.append(row)
        chapters.append({**row, "html": sections_html[row["id"]]})

    data: dict[str, Any] = {
        "title": title,
        "templateId": template_id,
        "templateName": template_name,
        "fields": fields,
        "options": options,
        "quoteRatio": ratio,
        "outline": outline_rows,
        "chapters": chapters,
        "quote": {"budget": fields.get("budget"), "ratio": ratio, "amount": amount},
        "review": review,
        "generatedAt": generated_at,
    }
    try:
        html_text = bid_templates.render_bid(template_id, data)
    except Exception as exc:  # noqa: BLE001 - renderer must never crash the turn
        logger.exception("bid_finish: render failed job=%s error=%s", job_id, str(exc)[:200])
        return _fail(
            "render_failed",
            "标书模板渲染失败，请稍后重试。",
            "稍后重试 bid_finish；任务仍保持未完成状态，已写章节不会丢失。",
        )
    if not isinstance(html_text, str) or not html_text.strip():
        return _fail("render_failed", "标书模板渲染为空。", "稍后重试 bid_finish。")
    if len(html_text) > MAX_FINAL_HTML:
        return _fail(
            "html_too_large",
            f"标书 HTML 超过 {MAX_FINAL_HTML} 字符上限（{len(html_text)}），无法保存。",
            "请精简章节内容后重新生成：已写章节不能覆盖，需要新建任务并写更精炼的正文。",
        )

    summary = _text(args.get("summary"), 160) or f"{len(outline)} 章 · 评分覆盖 {review['coverage']}% · {template_name}"
    summary = summary[:160]
    chars = len(html_text)
    result = {"chars": chars, "summary": summary, "coverage": review["coverage"]}
    now = _now()
    try:
        await _jobs().update_one(
            {"_id": job_id},
            {"$set": {"status": "done", "percent": 100, "result": result, "updated_at": now}},
        )
    except Exception:  # noqa: BLE001
        logger.exception("bid_finish: job finalize failed job=%s", job_id)
        return _fail(
            "job_store_unavailable",
            "标书已生成，但任务状态保存失败，请稍后重试。",
            "稍后重试 bid_finish（已写章节仍在任务中）。",
        )

    warnings: list[str] = []
    done_result = await _ui_block_safe({"block": _done_task_block(job)}, context)
    if not done_result.get("success"):
        warnings.append("task_block_update_failed")
        logger.warning("bid_finish: task block final update failed job=%s code=%s", job_id, done_result.get("code"))

    review_block_ids: list[str] = []
    review_directives: list[dict[str, Any]] = []
    for block in build_review_blocks(job, review):
        block_id = str(block.get("id") or "")
        try:
            validated = block_hub.validate_block(block)
        except Exception as exc:  # noqa: BLE001 - a review block must never fail the bid
            warnings.append(f"{block_id}:invalid")
            logger.warning("bid_finish: review block %s failed validation: %s", block_id, str(exc)[:200])
            continue
        block_result = await _ui_block_safe({"block": validated}, context)
        if not block_result.get("success"):
            warnings.append(f"{block_id}:{block_result.get('code') or 'failed'}")
            logger.warning(
                "bid_finish: review block %s write failed job=%s code=%s",
                block_id, job_id, block_result.get("code"),
            )
            continue
        # The public block directive (blockType/seq/state/version) is produced
        # by handle_tool_ui in the runtime from this raw reference; we only
        # pass the blockId, mirroring ui_block's own __movo_ui return.
        review_block_ids.append(block_id)
        review_directives.append({"v": 2, "type": "block", "blockId": block_id})

    out: dict[str, Any] = {
        "success": True,
        "ok": True,
        "jobId": job_id,
        "title": title,
        "chars": chars,
        "chapters": len(outline),
        "templateId": template_id,
        "templateName": template_name,
        "review": review,
        "artifactTitle": title,
        "summary": summary,
        "next": NEXT_FINISH,
        "taskBlockId": str(job.get("task_block_id") or ""),
        "reviewBlockIds": review_block_ids,
        # Additional UI directives for one tool result: the four review blocks
        # ride alongside the artifact in __movo_ui. turn_runner projects them
        # into payload.uiBlocks; the raw key never reaches the browser.
        "__movo_ui_extra": review_directives,
        "__movo_ui": {
            "v": 2,
            "type": "artifact",
            "title": title,
            "kind": "html",
            "data": {"html": html_text, "summary": summary},
        },
    }
    if warnings:
        out["warnings"] = warnings
    return out


# ---------------------------------------------------------------------------
# 4) bid_save
# ---------------------------------------------------------------------------


async def bid_save(arguments: dict[str, Any], context: "CapabilityExecutionContext") -> dict[str, Any]:
    """Return an artifact directive that appends a revised HTML version to an existing artifact."""
    del context  # ownership + version append are enforced by the runtime artifact pipeline
    args = arguments if isinstance(arguments, dict) else {}
    raw_artifact = args.get("artifactId")
    if not isinstance(raw_artifact, str) or not raw_artifact.strip():
        return _fail(
            "invalid_artifact_id",
            "artifactId 必填，且必须是原标书产出物 id（art_…）。",
            "传入 [路书批注] 中的 artifactId；首版标书由 bid_finish 自动保存，不需要 bid_save。",
        )
    artifact_id = raw_artifact.strip()
    if not artifact_id.startswith("art_") or len(artifact_id) > MAX_ARTIFACT_ID_CHARS:
        return _fail(
            "invalid_artifact_id",
            "artifactId 格式不正确：应以 art_ 开头且长度不超过 128。",
            "传入 [路书批注] 中的原产出物 artifactId。",
        )
    raw_title = args.get("title")
    if not isinstance(raw_title, str):
        return _fail("invalid_title", "title 必须是字符串，长度 1..200。", "传入修订后的标书标题（1..200 字符）。")
    title = " ".join(raw_title.split()).strip()
    if not title or len(title) > 200:
        return _fail("invalid_title", "title 不能为空且长度不超过 200。", "传入修订后的标书标题（1..200 字符）。")
    raw_html = args.get("html")
    if not isinstance(raw_html, str) or not raw_html.strip():
        return _fail(
            "invalid_html",
            "html 必须是非空的完整 HTML 文档字符串（1..250000 字符）。",
            "传入修订后的完整标书 HTML（自包含、无 script、无外链资源）。",
        )
    if len(raw_html) > MAX_FINAL_HTML:
        return _fail(
            "html_too_large",
            f"html 超过 {MAX_FINAL_HTML} 字符上限（{len(raw_html)}）。",
            "精简修订后的 HTML 后重试。",
        )
    raw_summary = args.get("summary")
    summary_text = " ".join(raw_summary.split()) if isinstance(raw_summary, str) else ""
    summary = (summary_text or "修订版")[:160]
    return {
        "success": True,
        "ok": True,
        "artifactId": artifact_id,
        "chars": len(raw_html),
        "title": title,
        "__movo_ui": {
            "v": 2,
            "type": "artifact",
            "artifactId": artifact_id,
            "title": title,
            "kind": "html",
            "data": {"html": raw_html, "summary": summary},
        },
    }


# ---------------------------------------------------------------------------
# Input schemas (strict: additionalProperties=false)
# ---------------------------------------------------------------------------


def bid_start_input_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "drawerBlockId": {
                "type": "string",
                "maxLength": 64,
                "description": "Block id of the submitted bid config-drawer (for example bid_config_drawer_k7m2). Omit to let the tool find the newest submitted config-drawer in this conversation.",
            },
            "outlineBlockId": {
                "type": "string",
                "maxLength": 64,
                "description": "Block id of the CONFIRMED outline-plan block (for example bid_outline_k7m2). Omit to let the tool find the newest outline-plan block; it must be state=submitted with actionKey=confirm, otherwise the tool refuses (outline_not_confirmed) and you must wait for the user to confirm the outline.",
            },
            "templateId": {
                "type": "string",
                "maxLength": 60,
                "description": "Optional template id override (bid-gov / bid-tourism / bid-eng). Normally omit: read from the submitted drawer; default bid-gov.",
            },
            "title": {
                "type": "string",
                "minLength": 1,
                "maxLength": 120,
                "description": "Optional bid document title; default is '<projectName> <bidType>' from the submitted drawer fields.",
            },
        },
        "additionalProperties": False,
    }


def bid_section_input_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "jobId": {"type": "string", "minLength": 1, "maxLength": 64, "description": "jobId returned by bid_start."},
            "sectionId": {"type": "string", "minLength": 1, "maxLength": 32, "description": "Section id from the outline returned by bid_start (for example ch1). Write each section once, in outline order."},
            "html": {
                "type": "string",
                "minLength": 30,
                "maxLength": 30000,
                "description": "The chapter body as an HTML fragment: <h3>, <h4>, <p>, <ul>/<ol>/<li>, <table>/<thead>/<tbody>/<tr>/<th>/<td>, <strong>, <em>, <blockquote>, <small>. No <html>/<body>/<script>/<style>/<iframe>/<img>, no inline styles. Write formal Chinese bid content matching this section's title/summary/points and target words.",
            },
        },
        "required": ["jobId", "sectionId", "html"],
        "additionalProperties": False,
    }


def bid_finish_input_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "jobId": {"type": "string", "minLength": 1, "maxLength": 64, "description": "jobId returned by bid_start."},
            "summary": {
                "type": "string",
                "maxLength": 160,
                "description": "Optional short version summary (max 160 chars). Default: '<N> 章 · 评分覆盖 <coverage>% · <templateName>'.",
            },
        },
        "required": ["jobId"],
        "additionalProperties": False,
    }


def bid_save_input_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "artifactId": {
                "type": "string",
                "minLength": 4,
                "maxLength": 128,
                "description": "The existing bid artifact id (art_…) from the user's [路书批注] message. bid_save appends a new version to this artifact.",
            },
            "title": {"type": "string", "minLength": 1, "maxLength": 200, "description": "Title of the revised bid document."},
            "html": {
                "type": "string",
                "minLength": 1,
                "maxLength": 250000,
                "description": "The complete revised HTML document (self-contained, inline CSS, no script, no external resources). 1..250000 chars.",
            },
            "summary": {"type": "string", "maxLength": 160, "description": "Optional short version summary; default '修订版'."},
        },
        "required": ["artifactId", "title", "html"],
        "additionalProperties": False,
    }


__all__ = [
    "bid_start",
    "bid_section",
    "bid_finish",
    "bid_save",
    "bid_start_input_schema",
    "bid_section_input_schema",
    "bid_finish_input_schema",
    "bid_save_input_schema",
    "normalize_outline",
    "sanitize_section_html",
    "compute_review",
    "build_review_blocks",
    "QUALIFICATIONS",
    "JOBS_COLLECTION",
]
