"""Progressive report tools (T-0115): structured preview first, fill sections live.

Three internal capabilities drive the ordinary Job Hub so a long market-insight
report is previewable while it is still being produced:

* `report_start`   — register a job + live HTML draft (overview + outline with
  explicit loading placeholders for every section). Returns a `job` UI
  directive (the chat renders a live card whose task status stays "running").
* `report_section` — write one rendered section into the draft; each call
  pushes progress (percent/stage) and a new preview snapshot over SSE.
* `report_finish`  — verify no section is left pending, persist the final HTML
  as an editable HTML artifact, mark the job done at 100% and return citation
  lints.

Nothing here calls a model: the agent writes the HTML fragments with the
ordinary conversation model, so preview and final document use the same layout.
"""
from __future__ import annotations

import datetime as _dt
import logging
import re
import secrets
import uuid
from typing import Any

from app.enterprise_capabilities.runtime.contracts import CapabilityExecutionContext
from .render import build_report_html, citation_ids, clean_fragment, preview_sections

logger = logging.getLogger(__name__)

DRAFTS = "movo_report_drafts"
SECTION_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
MAX_SECTIONS = 16
MAX_SECTION_HTML = 60_000
MAX_SUMMARY_HTML = 12_000
MAX_REFERENCES = 80
MAX_FINAL_HTML = 250_000


def _now() -> _dt.datetime:
    return _dt.datetime.now(_dt.timezone.utc)


def _drafts():
    from app.core.db import get_db

    return get_db()[DRAFTS]


async def _ensure_indexes() -> None:
    try:
        await _drafts().create_index([("main_id", 1), ("user_id", 1), ("session_id", 1), ("updated_at", -1)])
    except Exception:  # pragma: no cover - best effort
        pass


async def _load_draft(context: CapabilityExecutionContext, job_id: Any):
    draft = None
    scoped = {"main_id": context.tenant_id, "user_id": context.user_id}
    if isinstance(job_id, str) and job_id.strip():
        draft = await _drafts().find_one({"_id": job_id.strip(), **scoped})
        if draft is None:
            return None
    else:
        draft = await _drafts().find_one(
            {**scoped, "session_id": context.conversation_id}, sort=[("updated_at", -1)]
        )
    return draft


def _norm_outline(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list) or not raw:
        raise ValueError("outline 必须是非空数组，每项 {id?, title}")
    sections: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(raw[:MAX_SECTIONS], start=1):
        if isinstance(item, str):
            title, sid = item.strip(), f"s{index}"
        elif isinstance(item, dict):
            title = str(item.get("title") or item.get("name") or "").strip()
            sid = str(item.get("id") or "").strip()
        else:
            raise ValueError("outline 每一项必须是字符串或 {id,title} 对象")
        if not title:
            raise ValueError(f"outline 第 {index} 项缺少 title")
        sid = sid.lower()
        if not SECTION_ID_RE.match(sid) or sid in seen:
            sid = f"s{index}"
            while sid in seen:
                sid = f"s{index}_{len(seen)}"
        seen.add(sid)
        sections.append({"id": sid, "title": title[:120], "status": "pending", "html": ""})
    if not sections:
        raise ValueError("outline 至少需要 1 节")
    return sections


def _norm_references(raw: Any) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("references 必须是数组，每项 {id?, title, url?, publisher?, date?}")
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(raw[:MAX_REFERENCES], start=1):
        if isinstance(item, str):
            item = {"title": item}
        if not isinstance(item, dict):
            continue
        raw_id = str(item.get("id") or "").strip().upper()
        digits = raw_id.lstrip("S")
        sid = f"S{digits}" if digits.isdigit() and digits else f"S{index}"
        if sid in seen:
            continue
        seen.add(sid)
        title = str(item.get("title") or item.get("name") or "").strip()
        url = str(item.get("url") or "").strip()
        if not title and not url:
            continue
        entry: dict[str, Any] = {"id": sid, "title": title[:300] or url[:300]}
        if url:
            entry["url"] = url[:1000]
        for key, limit in (("publisher", 120), ("date", 40)):
            value = item.get(key)
            if isinstance(value, str) and value.strip():
                entry[key] = value.strip()[:limit]
        out.append(entry)
    return out


def _job_hub():
    from app.movo_ui import jobs as job_hub

    return job_hub


def _ui_meta(draft: dict[str, Any], *, percent: int, done: int, total: int, live: bool) -> dict[str, Any]:
    return {
        "title": str(draft.get("title") or ""),
        "sections": preview_sections(draft.get("sections") or []),
        "summary": clean_fragment(draft.get("summary_html") or "")[:200],
    }


async def _push(draft: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    job_hub = _job_hub()
    try:
        result = await job_hub.apply_job_progress(str(draft["_id"]), str(draft["push_token"]), payload)
        return {"ok": True, **(result or {})}
    except Exception as exc:  # noqa: BLE001 - a push failure must not kill the draft
        logger.warning(
            "report progress push failed job=%s error=%s",
            draft.get("_id"),
            getattr(exc, "code", type(exc).__name__),
        )
        return {"ok": False, "error": str(getattr(exc, "message", "") or getattr(exc, "code", "") or type(exc).__name__)}


def _percent(done: int, total: int) -> int:
    if total <= 0:
        return 5
    return min(92, 5 + int(85 * done / total))


async def report_start(arguments: dict[str, Any], context: CapabilityExecutionContext) -> dict[str, Any]:
    title = str(arguments.get("title") or "").strip()[:120]
    if not title:
        raise ValueError("title 不能为空")
    outline = arguments.get("outline")
    if isinstance(outline, str):
        outline = [part.strip() for part in re.split(r"[\n,，]", outline) if part.strip()]
    sections = _norm_outline(outline)
    subtitle = str(arguments.get("subtitle") or "").strip()[:200]
    brief = str(arguments.get("brief") or "").strip()[:300]
    raw_summary = str(arguments.get("summary") or "").strip()
    if len(raw_summary) > MAX_SUMMARY_HTML:
        raise ValueError(f"summary 最多 {MAX_SUMMARY_HTML} 字符")
    summary_html = clean_fragment(raw_summary)

    job_id = f"rep_{uuid.uuid4().hex[:16]}"
    token = f"rt_{secrets.token_urlsafe(24)}"
    now = _now()
    draft: dict[str, Any] = {
        "_id": job_id,
        "main_id": context.tenant_id,
        "user_id": context.user_id,
        "session_id": context.conversation_id,
        "message_id": context.message_id or "",
        "tool_call_id": context.action_id or "",
        "title": title,
        "subtitle": subtitle,
        "brief": brief,
        "summary_html": summary_html,
        "sections": sections,
        "references": [],
        "push_token": token,
        "state": "running",
        "revision": 0,
        "created_at": now,
        "updated_at": now,
    }
    job_hub = _job_hub()
    try:
        await job_hub.register_job_legacy(
            context.tenant_id, context.user_id, job_id, {"pushToken": token, "sessionId": context.conversation_id, "title": title}
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("report_start register job failed: %s", getattr(exc, "code", type(exc).__name__))
        return {"success": False, "ok": False, "code": "job_register_failed", "message": "无法创建进度任务，请稍后重试"}
    await _ensure_indexes()
    await _drafts().insert_one(draft)

    total = len(sections)
    percent = 5
    page = build_report_html(
        title=title, subtitle=subtitle, brief=brief, summary_html=summary_html,
        sections=sections, references=[], percent=percent, done=0, total=total, state="running",
    )
    meta_sections = preview_sections(sections)
    await _push(draft, {
        "status": "running",
        "percent": percent,
        "stage": "已生成结构化速览，等待各章节生成",
        "detail": {"done": 0, "total": total, "sections": meta_sections, "preview": True},
        "preview": {"title": title, "html": page, "sections": meta_sections},
    })
    result = {
        "__movo_ui": {"v": 2, "type": "job", "jobId": job_id, "pushToken": token, "title": title},
        "success": True,
        "ok": True,
        "jobId": job_id,
        "title": title,
        "percent": percent,
        "totalSections": total,
        "sections": [{"id": s["id"], "title": s["title"], "status": "pending"} for s in sections],
        "next": "用户已能看到结构化速览和加载占位。请接着逐节写正文：每次调用 report_section(jobId, sectionId, html) 后再写下一节；全部写完后调用 report_finish(jobId, references=[...])。不要在对话里复述 jobId/pushToken。",
    }
    return result


async def report_section(arguments: dict[str, Any], context: CapabilityExecutionContext) -> dict[str, Any]:
    draft = await _load_draft(context, arguments.get("jobId"))
    if draft is None:
        return {"success": False, "ok": False, "code": "report_not_found", "message": "找不到进行中的报告任务；请先调用 report_start 或检查 jobId"}
    job_id = str(draft["_id"])
    section_id = str(arguments.get("sectionId") or arguments.get("id") or "").strip().lower()
    sections: list[dict[str, Any]] = draft.get("sections") or []
    target = next((item for item in sections if str(item.get("id")) == section_id), None)
    if target is None:
        return {
            "success": False,
            "ok": False,
            "code": "unknown_section",
            "message": "sectionId 不在大纲中",
            "sections": [{"id": s["id"], "title": s["title"], "status": s.get("status")} for s in sections],
        }
    html = clean_fragment(arguments.get("html"))
    if not html:
        raise ValueError("html 不能为空（本节正文的 HTML 片段）")
    if len(html) > MAX_SECTION_HTML:
        raise ValueError(f"html 过长（单节最多 {MAX_SECTION_HTML} 字符）")
    target["html"] = html
    target["status"] = "done"
    target["citations"] = citation_ids(html)
    note = arguments.get("note")
    if isinstance(note, str) and note.strip():
        target["note"] = note.strip()[:300]
    else:
        target.pop("note", None)

    total = len(sections)
    done = sum(1 for s in sections if s.get("status") == "done")
    percent = _percent(done, total)
    page = build_report_html(
        title=str(draft.get("title") or ""), subtitle=str(draft.get("subtitle") or ""),
        brief=str(draft.get("brief") or ""), summary_html=str(draft.get("summary_html") or ""),
        sections=sections, references=draft.get("references") or [],
        percent=percent, done=done, total=total, state="running",
    )
    if len(page) > MAX_FINAL_HTML:
        target["html"] = ""
        target["status"] = "pending"
        raise ValueError("整篇 HTML 超过 250000 字符上限，请精简本节或拆成更短的章节")
    now = _now()
    await _drafts().update_one(
        {"_id": job_id},
        {"$set": {"sections": sections, "updated_at": now}, "$inc": {"revision": 1}},
    )
    meta_sections = preview_sections(sections)
    push = await _push(draft, {
        "status": "running",
        "percent": percent,
        "stage": f"已完成 {done}/{total} 节 · {target.get('title') or section_id}",
        "detail": {"done": done, "total": total, "sectionId": section_id, "totalSections": total, "preview": True},
        "preview": {"title": str(draft.get("title") or ""), "html": page, "sections": meta_sections},
    })
    remaining = [str(s["id"]) for s in sections if s.get("status") != "done"]
    out: dict[str, Any] = {
        "success": True,
        "ok": True,
        "jobId": job_id,
        "sectionId": section_id,
        "percent": percent,
        "done": done,
        "total": total,
        "remainingSectionIds": remaining,
        "citations": citation_ids(html),
        "next": (
            "预览已更新。请继续写下一节并调用 report_section；全部章节完成后调用 report_finish。"
            if remaining else "全部章节已写完，请立即调用 report_finish(jobId, references=[...])。"
        ),
    }
    if not push.get("ok"):
        out["warning"] = "进度推送失败：" + str(push.get("error") or "")
    return out


async def report_finish(arguments: dict[str, Any], context: CapabilityExecutionContext) -> dict[str, Any]:
    draft = await _load_draft(context, arguments.get("jobId"))
    if draft is None:
        return {"success": False, "ok": False, "code": "report_not_found", "message": "找不到进行中的报告任务"}
    job_id = str(draft["_id"])
    sections: list[dict[str, Any]] = draft.get("sections") or []
    pending = [str(s["id"]) for s in sections if s.get("status") != "done"]
    if pending:
        return {
            "success": False,
            "ok": False,
            "code": "sections_pending",
            "pending": pending,
            "message": "还有章节没有正文，请先逐节调用 report_section 补完；如需放弃某节，用 report_section 写入说明性内容。",
        }
    title = str(arguments.get("title") or draft.get("title") or "").strip()[:120] or "市场洞察报告"
    subtitle = str(arguments.get("subtitle") or draft.get("subtitle") or "").strip()[:200]
    brief = str(arguments.get("brief") or draft.get("brief") or "").strip()[:300]
    summary_html = str(draft.get("summary_html") or "")
    if arguments.get("summary"):
        raw = str(arguments.get("summary"))
        if len(raw) > MAX_SUMMARY_HTML:
            raise ValueError(f"summary 最多 {MAX_SUMMARY_HTML} 字符")
        summary_html = clean_fragment(raw)
    references = _norm_references(arguments.get("references") if "references" in arguments else draft.get("references"))
    total = len(sections)
    final_html = build_report_html(
        title=title, subtitle=subtitle, brief=brief, summary_html=summary_html,
        sections=sections, references=references, percent=100, done=total, total=total, state="done",
    )
    if len(final_html) > MAX_FINAL_HTML:
        raise ValueError("最终 HTML 超过 250000 字符上限，请精简部分章节后重试")

    from app.movo_ui import artifact_docs
    from app.movo_ui.protocol import UiContext

    ui_ctx = UiContext(
        main_id=context.tenant_id,
        user_id=context.user_id,
        session_id=context.conversation_id,
        message_id=context.message_id or None,
        tool_call_id=context.action_id or None,
        tool_name=context.tool_name or "report_finish",
    )
    try:
        artifact, version = await artifact_docs.create_or_update_artifact(
            ui_ctx, title=title, kind="html", html=final_html, summary="市场洞察报告（HTML，可在线编辑与导出）",
        )
    except artifact_docs.ArtifactError as exc:
        logger.warning("report_finish artifact persist failed: %s", exc.code)
        return {"success": False, "ok": False, "code": exc.code, "message": "报告保存失败：" + str(exc.message or exc.code)}

    now = _now()
    draft.update({"title": title, "subtitle": subtitle, "brief": brief, "summary_html": summary_html, "references": references})
    await _drafts().update_one(
        {"_id": job_id},
        {"$set": {
            "title": title, "subtitle": subtitle, "brief": brief, "summary_html": summary_html,
            "references": references, "state": "done", "artifact_id": artifact["_id"], "updated_at": now,
        }, "$inc": {"revision": 1}},
    )
    meta_sections = preview_sections(sections)
    push = await _push(draft, {
        "status": "done",
        "percent": 100,
        "title": title,
        "stage": "报告已完成，可预览、在线编辑并导出多格式文件",
        "detail": {
            "artifactId": artifact["_id"],
            "artifactVersion": int(version.get("version") or 1),
            "title": title,
            "sections": meta_sections,
            "exports": ["html", "md", "docx", "pdf"],
            "totalSections": total,
        },
        "preview": {"title": title, "html": final_html, "sections": meta_sections},
    })

    cited: list[str] = []
    for section in sections:
        for sid in citation_ids(str(section.get("html") or "")):
            if sid not in cited:
                cited.append(sid)
    for sid in citation_ids(summary_html):
        if sid not in cited:
            cited.append(sid)
    ref_ids = [str(ref.get("id")) for ref in references]
    missing_refs = [sid for sid in cited if sid not in ref_ids]
    unused_refs = [sid for sid in ref_ids if sid not in cited]
    warnings: list[str] = []
    if missing_refs:
        warnings.append("正文引用了但参考文献中没有的编号：" + ", ".join(missing_refs[:20]))
    if unused_refs:
        warnings.append("参考文献中列了但正文未引用的编号：" + ", ".join(unused_refs[:20]))
    out: dict[str, Any] = {
        "success": True,
        "ok": True,
        "jobId": job_id,
        "artifactId": artifact["_id"],
        "artifactVersion": int(version.get("version") or 1),
        "title": title,
        "percent": 100,
        "sectionCount": total,
        "referenceCount": len(references),
        "citations": cited,
        "warnings": warnings,
        "next": "报告已完成并保存为可编辑 HTML 文档，任务卡预览已到 100%。用户可点“打开文档”在线编辑，并在文档抽屉里导出 HTML / Markdown / Word / PDF。请用简短几句话给出核心结论与数据时效提醒，不要复述全文；如有 warnings，请如实提示引用缺口。",
    }
    if not push.get("ok"):
        out["warning"] = "任务完成状态推送失败：" + str(push.get("error") or "")
    return out
