"""HTML renderer for progressive market-insight reports (T-0115).

The draft document is a standalone, script-free HTML page with a fixed report
layout: a live progress banner, a structured overview callout, outline sections
(each either rendered, or an explicit loading skeleton while still streaming),
and a references list. The same renderer produces the final editable artifact
so the in-progress preview and the finished document never drift apart.
"""
from __future__ import annotations

import datetime as _dt
import html as _html
import re
from typing import Any

_SCRIPT_RE = re.compile(r"<script\b[^>]*>.*?</script\s*>", re.I | re.S)
_STYLE_TAG_RE = re.compile(r"<style\b[^>]*>.*?</style\s*>", re.I | re.S)
_ON_ATTR_RE = re.compile(r"\s+on[a-zA-Z]+\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)")
_CITATION_RE = re.compile(r"\[S(\d+)\]")

REPORT_CSS = """
:root{--ink:#14213d;--muted:#64748b;--line:#e2e8f0;--brand:#1d4ed8;--brand-soft:#eff6ff;--bg:#f6f7fb;--ok:#047857;}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font-family:"PingFang SC","Microsoft YaHei","Noto Sans CJK SC",system-ui,-apple-system,sans-serif;line-height:1.75;font-size:15px}
.report-doc{max-width:920px;margin:0 auto;padding:28px 30px 48px;background:#fff;min-height:100vh}
.live-banner{display:flex;align-items:center;gap:10px;flex-wrap:wrap;background:var(--brand-soft);border:1px solid #bfdbfe;color:#1e40af;border-radius:12px;padding:10px 14px;font-size:13px;margin-bottom:22px}
.live-banner .dot{width:8px;height:8px;border-radius:50%;background:#2563eb;animation:pulse 1.2s ease-in-out infinite}
.live-banner.is-done{background:#ecfdf5;border-color:#a7f3d0;color:#065f46}
.live-banner.is-done .dot{background:#059669;animation:none}
.live-banner .bar{flex:1 1 160px;height:6px;border-radius:999px;background:#dbeafe;overflow:hidden;min-width:120px}
.live-banner .bar > i{display:block;height:100%;border-radius:999px;background:linear-gradient(90deg,#60a5fa,#2563eb);transition:width .4s ease}
@keyframes pulse{0%,100%{opacity:1;transform:scale(1)}50%{opacity:.35;transform:scale(.8)}}
@keyframes shimmer{0%{background-position:-320px 0}100%{background-position:320px 0}}
.cover{border-bottom:2px solid var(--line);padding-bottom:20px;margin-bottom:22px}
.kicker{font-size:12px;font-weight:700;letter-spacing:.14em;color:var(--brand);text-transform:uppercase}
.cover h1{font-size:30px;line-height:1.3;margin:10px 0 6px;letter-spacing:-.01em}
.subtitle{margin:0 0 10px;color:#334155;font-size:16px}
.meta{margin:0;color:var(--muted);font-size:12.5px}
.overview{background:linear-gradient(180deg,#f8fbff,#f1f6ff);border:1px solid #dbeafe;border-radius:16px;padding:18px 20px;margin:20px 0 26px}
.overview > .ov-kicker{font-size:12px;font-weight:800;letter-spacing:.1em;color:#1e40af;margin-bottom:6px}
.overview h2{font-size:18px;margin:0 0 8px}
.overview p{margin:.4em 0}
.report-section{margin:0 0 26px;padding:0 0 20px;border-bottom:1px dashed var(--line)}
.report-section > h2{display:flex;align-items:baseline;gap:10px;font-size:20px;line-height:1.4;margin:0 0 10px}
.report-section > h2 .idx{font-size:12px;font-weight:800;color:var(--brand);background:var(--brand-soft);border-radius:6px;padding:2px 7px;letter-spacing:.04em}
.report-section h3{font-size:16px;margin:1em 0 .4em}
.report-section p{margin:.55em 0}
.report-section ul,.report-section ol{margin:.45em 0;padding-left:1.5em}
.report-section li{margin:.25em 0}
.report-section table{border-collapse:collapse;width:100%;margin:.8em 0;font-size:13px}
.report-section th,.report-section td{border:1px solid #cbd5e1;padding:6px 8px;text-align:left;vertical-align:top}
.report-section th{background:#f1f5f9;font-weight:700}
.report-section blockquote{margin:.7em 0;padding:6px 12px;border-left:3px solid #93c5fd;color:#475569;background:#f8fafc}
.report-section a{color:#1d4ed8;word-break:break-word}
.report-section.is-loading .loading-box{display:flex;align-items:center;gap:8px;color:#2563eb;font-size:13px;margin:4px 0 10px}
.spinner{width:14px;height:14px;border-radius:50%;border:2px solid #bfdbfe;border-top-color:#2563eb;animation:spin .8s linear infinite;flex:none}
@keyframes spin{to{transform:rotate(360deg)}}
.skeleton-line{height:11px;border-radius:6px;margin:9px 0;background:linear-gradient(90deg,#eef2f7 25%,#f8fafc 50%,#eef2f7 75%);background-size:640px 100%;animation:shimmer 1.4s linear infinite}
.skeleton-line.w90{width:90%}.skeleton-line.w75{width:75%}.skeleton-line.w60{width:60%}
.failed-box{border:1px dashed #fca5a5;background:#fef2f2;color:#b91c1c;border-radius:10px;padding:10px 12px;font-size:13px}
.report-references{border-top:2px solid var(--line);margin-top:28px;padding-top:14px}
.report-references h2{font-size:18px;margin:0 0 8px}
.report-references ol{margin:0;padding-left:1.4em;font-size:12.5px;color:#334155}
.report-references li{margin:.3em 0;word-break:break-word}
.report-foot{margin-top:20px;color:var(--muted);font-size:12px}
@media print{body{background:#fff}.report-doc{max-width:none;padding:0}.live-banner{display:none}}
"""


def clean_fragment(fragment: Any) -> str:
    """Allow rich HTML fragments but drop scripts, styles and inline handlers."""
    text = str(fragment or "")
    text = _SCRIPT_RE.sub("", text)
    text = _STYLE_TAG_RE.sub("", text)
    text = _ON_ATTR_RE.sub("", text)
    return text.strip()


def citation_ids(text: str) -> list[str]:
    seen: list[str] = []
    for match in _CITATION_RE.finditer(text or ""):
        sid = "S" + match.group(1)
        if sid not in seen:
            seen.append(sid)
    return seen


def _esc(value: Any) -> str:
    return _html.escape(str(value or ""), quote=True)


def _skeleton_lines() -> str:
    return (
        '<div class="skeleton-line w90"></div><div class="skeleton-line w75"></div>'
        '<div class="skeleton-line w90"></div><div class="skeleton-line w60"></div>'
    )


def _render_section(section: dict[str, Any], index: int) -> str:
    status = str(section.get("status") or "pending")
    sid = _esc(section.get("id") or "")
    title = _esc(section.get("title") or "")
    heading = f'<h2><span class="idx">{index:02d}</span><span>{title}</span></h2>'
    if status == "done":
        body = clean_fragment(section.get("html"))
        return (
            f'<section class="report-section" data-section-id="{sid}" data-section-status="done">'
            f"{heading}{body}</section>"
        )
    if status == "failed":
        note = _esc(section.get("note") or "该章节生成失败。")
        return (
            f'<section class="report-section is-failed" data-section-id="{sid}" data-section-status="failed">'
            f'{heading}<div class="failed-box">{note}</div></section>'
        )
    if status == "skipped":
        return ""
    label = "正在生成这一节…" if status == "running" else "等待生成…"
    return (
        f'<section class="report-section is-loading" data-section-id="{sid}" data-section-status="{_esc(status)}" aria-busy="true">'
        f'{heading}<div class="loading-box"><span class="spinner" aria-hidden="true"></span>{label}</div>'
        f"{_skeleton_lines()}</section>"
    )


def _render_references(references: list[dict[str, Any]] | None) -> str:
    if not references:
        return ""
    items: list[str] = []
    for idx, ref in enumerate(references, start=1):
        if not isinstance(ref, dict):
            continue
        ref_id = str(ref.get("id") or f"S{idx}")
        title = _esc(ref.get("title") or ref.get("name") or "来源")
        url = str(ref.get("url") or "").strip()
        publisher = _esc(ref.get("publisher") or "")
        date = _esc(ref.get("date") or "")
        title_html = f'<a href="{_esc(url)}" target="_blank" rel="noopener noreferrer">{title}</a>' if url else title
        meta_parts = [part for part in (publisher, date) if part]
        meta = (" · " + " · ".join(meta_parts)) if meta_parts else ""
        items.append(f"<li value=\"{_esc(ref_id.lstrip('S') or idx)}\"><strong>[{_esc(ref_id)}]</strong> {title_html}{meta}</li>")
    if not items:
        return ""
    return (
        '<section class="report-references" data-report-references><h2>参考文献</h2><ol>'
        + "".join(items)
        + "</ol></section>"
    )


def build_report_html(
    *,
    title: str,
    subtitle: str = "",
    brief: str = "",
    summary_html: str = "",
    sections: list[dict[str, Any]] | None = None,
    references: list[dict[str, Any]] | None = None,
    percent: int = 0,
    done: int = 0,
    total: int | None = None,
    state: str = "running",
    generated_at: str | None = None,
) -> str:
    sections = [item for item in (sections or []) if isinstance(item, dict)]
    total = len(sections) if total is None else int(total)
    percent_int = max(0, min(100, int(round(float(percent or 0)))))
    finished = state == "done"
    banner_class = "live-banner is-done" if finished else "live-banner"
    if finished:
        banner_text = f"报告已完成 · 共 {total} 节 · 可在线编辑并导出 Markdown / Word / PDF"
    else:
        banner_text = f"报告生成中 {percent_int}% · 已完成 {done}/{total} 节 · 可先预览，内容会持续补全"
    stamp = generated_at or _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M")
    parts: list[str] = [
        "<!doctype html>",
        '<html lang="zh-CN"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{_esc(title or '市场洞察报告')}</title>",
        f"<style>{REPORT_CSS}</style></head><body>",
        f'<article class="report-doc" data-report-state="{_esc(state)}" data-report-percent="{percent_int}">',
        f'<div class="{banner_class}" data-report-banner><span class="dot"></span><span>{_esc(banner_text)}</span>'
        f'<span class="bar"><i style="width:{percent_int}%"></i></span></div>',
        '<header class="cover"><div class="kicker">MOVO · 市场洞察</div>',
        f"<h1>{_esc(title or '市场洞察报告')}</h1>",
    ]
    if subtitle:
        parts.append(f'<p class="subtitle">{_esc(subtitle)}</p>')
    meta = f"生成时间 {stamp}"
    if brief:
        meta = f"{_esc(brief)} · {meta}"
    parts.append(f'<p class="meta">{meta}</p></header>')
    overview = clean_fragment(summary_html)
    if overview or not finished:
        parts.append('<section class="overview" data-report-summary>')
        parts.append('<div class="ov-kicker">结构化速览</div>')
        if overview:
            parts.append(overview)
        else:
            parts.append(
                '<h2><span class="spinner" aria-hidden="true" style="display:inline-block;vertical-align:-2px;margin-right:8px"></span>结构化速览生成中…</h2>'
                '<div class="loading-box">正在提炼关键发现，稍后自动出现</div>'
                + _skeleton_lines()
            )
        parts.append("</section>")
    parts.append('<div class="report-body">')
    for idx, section in enumerate(sections, start=1):
        parts.append(_render_section(section, idx))
    parts.append("</div>")
    parts.append(_render_references(references))
    parts.append(f'<p class="report-foot">由 MOVO 市场洞察助手生成 · 数据与结论请以文末来源为准 · 更新于 {stamp}</p>')
    parts.append("</article></body></html>")
    return "".join(parts)


def preview_sections(sections: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Section metadata for SSE snapshots (no html, no heavy payload)."""
    out: list[dict[str, Any]] = []
    for item in sections or []:
        if not isinstance(item, dict):
            continue
        entry: dict[str, Any] = {
            "id": str(item.get("id") or ""),
            "title": str(item.get("title") or ""),
            "status": str(item.get("status") or "pending"),
        }
        if item.get("note"):
            entry["note"] = str(item.get("note"))[:300]
        if item.get("citations"):
            entry["citations"] = list(item["citations"])[:60]
        out.append(entry)
    return out
