"""MOVO business block protocol v1: whitelist, validation and Mongo storage.

A block is the structured unit a business Agent renders in the conversation
(metric card, task card, confirm card, action card, ...). The platform owns the
shell and state machine; the model only fills data and copy.

Mongo `movo_ui_blocks` is the authoritative store. Browsers never receive the
payload inside a directive: the directive only carries `{type:'block', blockId}`
and the full envelope is fetched via `GET /api/movo-ui/blocks/{id}`.

The type whitelist below mirrors `apps/user-web/src/blocks/specs.ts` exactly
(52 types / 6 families; specs.ts is canonical).
"""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import math
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit

from app.movo_ui.protocol import BLOCK_ID_RE, PROTOCOL_VERSION, compact_json

logger = logging.getLogger(__name__)

BLOCKS_COLLECTION = "movo_ui_blocks"
BLOCK_VERSION = 1

BLOCK_FAMILIES = ("content", "interaction", "task", "artifact", "action", "system")
BLOCK_TONES = ("neutral", "info", "positive", "warning", "critical")
# Shared state vocabulary, identical to BLOCK_STATES in apps/user-web/src/blocks/validate.ts.
BLOCK_STATES = (
    "idle", "pending", "queued", "running", "done", "submitted", "partial", "failed",
    "cancelled", "expired", "error", "draft", "saved", "exporting", "exported",
    "open", "resolved", "active",
)
# Terminal states (frontend stops polling once the block reaches one of these).
BLOCK_TERMINAL_STATES = frozenset({
    "done", "submitted", "failed", "cancelled", "expired", "error", "partial",
    "saved", "exported", "resolved", "idle",
})
BLOCK_ACTION_KINDS = (
    "send_prompt", "open_artifact", "open_url", "open_panel", "copy", "export_artifact", "dismiss",
    "component_event",
)
BLOCK_ACTION_STYLES = ("primary", "default", "danger")
BLOCK_PANEL_KINDS = ("form", "confirm", "choice", "result", "wizard")
INTERACTION_FAMILY = "interaction"
# Artifact/file representations now live in the DSH artifact backbone (state.artifacts +
# bottom ArtifactList). These legacy blocks only exist so old stored conversations can
# still be replayed; new writes are rejected by the server gate. The list is mirrored in
# apps/user-web/src/blocks/specs.ts and tests/blocks/retired-block-gate.test.ts.
BLOCK_RETIRED_TYPES = frozenset({
    "artifact", "artifact-editor", "comments", "versions",
    "revision-request", "export-menu", "file", "deliverables",
})
# Only a pending interaction block accepts a submission.
SUBMITTABLE_STATES = ("pending",)
# Config-like interaction blocks may be reopened after submission: the user
# edits the same block and submits again (new response replaces the old one).
# Every other interaction block keeps the single-shot contract.
RESUBMITTABLE_BLOCK_TYPES = frozenset({"config-drawer", "itinerary-plan", "a2ui", "component"})
# A2UI / custom HTML component cards submit protocol-level events instead of a
# standard interaction response. Their action names are declared inside the
# surface / component (not in block.actions), so the server validates the
# envelope shape and the event context instead of a fixed key list.
EVENT_BLOCK_TYPES = frozenset({"a2ui", "component"})
EVENT_ACTION_KEY_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")

# Built-in action keys accepted when a block declares no explicit `actions`.
DEFAULT_ACTION_KEYS = frozenset({
    "confirm", "cancel", "submit", "select", "authorize", "deny", "approve", "reject",
    "up", "down", "retry", "dismiss", "close", "skip", "continue", "save", "edit",
    "revise",
})

# ---- size limits ----------------------------------------------------------
MAX_BLOCK_ID_CHARS = 64
MAX_META_TITLE_CHARS = 200
MAX_META_SUBTITLE_CHARS = 400
MAX_META_ICON_CHARS = 64
MAX_PAYLOAD_CHARS = 200_000
MAX_PANEL_PAYLOAD_CHARS = 60_000
MAX_ACTIONS = 8
MAX_ACTION_KEY_CHARS = 64
MAX_ACTION_LABEL_CHARS = 60
MAX_ACTION_PROMPT_CHARS = 2_000
MAX_ACTION_FORMAT_CHARS = 32
MAX_ARTIFACT_ID_CHARS = 128
MAX_URL_CHARS = 2_000
MAX_COPY_TEXT_CHARS = 20_000
MAX_ACTION_VALUES_CHARS = 64_000
MAX_JSON_DEPTH = 24
MAX_ARRAY_ITEMS = 1_000
MAX_OBJECT_KEYS = 500
MAX_BLOCK_EVENTS = 50
# A process block (image generation / roadbook task) is written non-terminal and
# updated while the work advances. If the server process dies or the request is
# abandoned, the last write can stay non-terminal forever; list_blocks flips
# such stale rows to `failed` after this many seconds without an update.
STALE_PROCESS_AFTER_SECONDS = 600
PROCESS_STATES = ("queued", "running", "exporting")

_META_KEYS = frozenset({"title", "subtitle", "icon", "tone"})
_PANEL_KEYS = frozenset({"kind", "title", "subtitle", "payload"})

_BASICS = ("pending", "running", "done", "failed")
_INTERACTION_STATES = ("pending", "submitted", "expired", "cancelled", "failed")
_TASK_STATES = ("queued", "running", "done", "partial", "failed", "cancelled")
_ARTIFACT_STATES = ("draft", "saved", "running", "error")
_ACTION_STATES = ("pending", "running", "done", "submitted", "cancelled")
_DRAWER_STATES = ("pending", "running", "submitted", "done", "failed", "expired", "cancelled")


def _spec(block_type: str, family: str, name: str, summary: str, states: tuple[str, ...]) -> dict[str, Any]:
    return {"type": block_type, "family": family, "name": name, "summary": summary, "states": states}


# Mirrors BLOCK_SPECS in apps/user-web/src/blocks/specs.ts (same order/names/states).
BLOCK_SPECS: tuple[dict[str, Any], ...] = (
    # ---- A. content & data (13) -------------------------------------------
    _spec("markdown", "content", "富文本", "标题、段落、列表、引用等文本内容", _BASICS),
    _spec("code", "content", "代码块", "带语言与文件名的代码", _BASICS),
    _spec("metrics", "content", "指标卡", "KPI 数值、单位、趋势与口径", _BASICS),
    _spec("table", "content", "数据表格", "列定义与行数据，支持来源与说明", _BASICS),
    _spec("compare-table", "content", "对比表", "多方案/多来源横向对比", _BASICS),
    _spec("chart", "content", "图表", "柱状/折线/饼图，只给数据不给图代码", _BASICS),
    _spec("risk-list", "content", "风险清单", "条款、问题、建议与风险等级", _BASICS),
    _spec("checklist", "content", "清单", "可勾选事项与说明", _BASICS),
    _spec("image", "content", "图片", "图片（https）与说明", _BASICS),
    _spec("file", "content", "文件卡", "附件/产出文件的名称、类型、大小与入口", _BASICS),
    _spec("timeline", "content", "时间线", "按时间排列的事件与说明", _BASICS),
    _spec("tabs", "content", "标签页", "多页签内容切换", _BASICS),
    _spec("collapse", "content", "折叠块", "默认折叠的补充说明", _BASICS),
    _spec("a2ui", "content", "A2UI 界面", "dsh-a2ui 工具生成的组件树界面（服务端快照，可回放）", ("done", "pending", "submitted", "failed")),
    _spec("component", "content", "业务组件", "custom.* 沙箱 HTML 业务组件（服务端快照，可回放）", ("done", "pending", "submitted", "failed")),
    # ---- B. conversation interaction (7) ----------------------------------
    _spec("confirm", "interaction", "确认卡", "批准/拒绝、风险提示与原因", _INTERACTION_STATES),
    _spec("choice", "interaction", "选项卡", "单选/多选，选择后回传 Agent", _INTERACTION_STATES),
    _spec("clarify", "interaction", "澄清问题卡", "一个或多个待澄清问题", _INTERACTION_STATES),
    _spec("form", "interaction", "表单卡", "字段 schema 驱动的对话内表单", _INTERACTION_STATES),
    _spec("slots", "interaction", "槽位补齐卡", "补齐缺失参数（日期/人数/预算等）", _INTERACTION_STATES),
    _spec("auth", "interaction", "授权请求卡", "展示授权范围与可撤销说明", _INTERACTION_STATES),
    _spec("feedback", "interaction", "反馈卡", "赞踩与原因", ("pending", "submitted", "failed")),
    _spec("config-drawer", "interaction", "配置抽屉", "右上角可随时打开的抽屉：分步模板选择/预览图/参数与动态配置表单，确认后通知 Agent", _DRAWER_STATES),
    _spec("itinerary-plan", "interaction", "行程规划卡", "先确认行程再生成：逐日安排、路线与导航、预算与贴士，可确认或提意见修改", _DRAWER_STATES),
    _spec("outline-plan", "interaction", "大纲规划卡", "标书/长文档大纲确认：章节结构、要点、分值与字数，可确认或提修改意见", _DRAWER_STATES),
    # ---- C. task & progress (7) -------------------------------------------
    _spec("task", "task", "任务卡", "总进度、阶段与说明", _TASK_STATES),
    _spec("subtasks", "task", "子任务清单卡", "分组子任务与逐项状态", _TASK_STATES),
    _spec("stages", "task", "阶段时间线", "阶段名称、状态与耗时", _TASK_STATES),
    _spec("live-preview", "task", "流式预览卡", "结构化速览 + 待生成章节加载态", ("running", "done", "failed")),
    _spec("partial-failure", "task", "部分失败卡", "失败项、原因与重试入口", ("partial", "failed", "done")),
    _spec("deliverables", "task", "交付物清单卡", "一次任务多个产物与状态", ("running", "done", "partial", "failed")),
    _spec("receipt", "task", "完成回执卡", "任务完成摘要与结果字段", ("done", "partial", "failed", "cancelled")),
    # ---- D. artifact workbench (6) ----------------------------------------
    _spec("artifact", "artifact", "文档入口卡", "打开可编辑 HTML 产出物", _ARTIFACT_STATES),
    _spec("artifact-editor", "artifact", "文档编辑卡", "按查看/编辑/评论模式打开文档", _ARTIFACT_STATES),
    _spec("comments", "artifact", "评论线程卡", "圈选评论列表与解决状态", ("open", "resolved", "running")),
    _spec("versions", "artifact", "版本时间线卡", "版本历史、当前版本与文本差异", ("saved", "draft", "running")),
    _spec("revision-request", "artifact", "AI 修订状态卡", "提交给 Agent 重新生成的状态", ("pending", "running", "done", "failed")),
    _spec("export-menu", "artifact", "导出菜单卡", "HTML/Markdown/Word/PDF 导出与状态", ("saved", "exporting", "exported", "error")),
    # ---- E. action cards (6) ----------------------------------------------
    _spec("action-entry", "action", "操作入口卡", "对话流入口，点击弹出 AI 定义的操作面板", _ACTION_STATES),
    _spec("action-panel", "action", "操作面板", "行内面板骨架（form/confirm/choice/result/wizard）", _ACTION_STATES),
    _spec("suggestions", "action", "下一步建议", "可点击的下一步提示词", ("pending", "done")),
    _spec("result-receipt", "action", "执行回执卡", "操作提交后的成功/失败与结果", ("done", "failed", "partial")),
    _spec("wizard", "action", "多步向导", "分步填写并在最后一步提交", _ACTION_STATES),
    _spec("link-card", "action", "外链卡", "外部链接入口", ("pending", "done")),
    # ---- F. system & citations (8) ----------------------------------------
    _spec("error", "system", "错误重试块", "可重试 / 需你操作 / 不可恢复", ("failed", "error")),
    _spec("quota", "system", "额度提示卡", "限流、额度与重置时间", ("pending", "failed", "error")),
    _spec("running", "system", "运行中提示", "当前阶段、已用时与取消入口", ("running", "queued", "done", "failed")),
    _spec("tool-trace", "system", "工具调用轨迹", "默认折叠的工具名、耗时与摘要", ("running", "done", "failed")),
    _spec("resume", "system", "中断恢复卡", "断线可续、后台任务完成提示", ("pending", "running", "done", "failed", "cancelled")),
    _spec("empty", "system", "空状态引导", "示例问题与快捷入口", ("idle", "pending")),
    _spec("citations", "system", "引用来源", "来源列表、口径、时效与可信度", ("done", "running", "failed")),
    _spec("ai-label", "system", "AI 生成标识", "模型、生成时间与使用提醒", ("done", "pending")),
)

BLOCK_TYPES: dict[str, dict[str, Any]] = {spec["type"]: spec for spec in BLOCK_SPECS}

# Default state used when the envelope omits `state` (always one of that type's allowed states).
# Display-only / informational blocks default to a terminal state so the browser does not
# poll them forever; task and artifact blocks that naturally stream default to their
# in-progress state; interaction blocks default to pending (awaiting the user's submission).
DEFAULT_STATES: dict[str, str] = {
    # content
    "markdown": "done", "code": "done", "metrics": "done", "table": "done",
    "compare-table": "done", "chart": "done", "risk-list": "done", "checklist": "done",
    "image": "done", "file": "done", "timeline": "done", "tabs": "done", "collapse": "done",
    "a2ui": "done", "component": "done",
    # interaction
    "confirm": "pending", "choice": "pending", "clarify": "pending", "form": "pending",
    "slots": "pending", "auth": "pending", "feedback": "pending", "config-drawer": "pending", "itinerary-plan": "pending", "outline-plan": "pending",
    # task
    "task": "running", "subtasks": "running", "stages": "running", "live-preview": "running",
    "partial-failure": "partial", "deliverables": "running", "receipt": "done",
    # artifact
    "artifact": "saved", "artifact-editor": "saved", "comments": "open", "versions": "saved",
    "revision-request": "pending", "export-menu": "saved",
    # action
    "action-entry": "pending", "action-panel": "pending", "suggestions": "done",
    "result-receipt": "done", "wizard": "pending", "link-card": "done",
    # system
    "error": "error", "quota": "failed", "running": "running", "tool-trace": "done",
    "resume": "pending", "empty": "idle", "citations": "done", "ai-label": "done",
}

for _name, _default in DEFAULT_STATES.items():
    if _name not in BLOCK_TYPES or _default not in BLOCK_TYPES[_name]["states"]:
        raise RuntimeError(f"invalid default state {_default!r} for block type {_name!r}")
if set(DEFAULT_STATES) != set(BLOCK_TYPES):
    raise RuntimeError("DEFAULT_STATES must cover every block type exactly once")


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class BlockError(Exception):
    """Block protocol error mapped to an HTTP error by the router."""

    def __init__(self, code: str, status_code: int = 400, message: str | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.status_code = status_code
        self.message = message or code


class BlockValidationError(BlockError):
    """A block envelope (or an action request) failed validation."""

    def __init__(self, message: str, code: str = "invalid_block") -> None:
        super().__init__(code, 400, message)


def _fail(code: str, message: str) -> None:
    raise BlockValidationError(message, code)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _json_chars(value: Any) -> int | None:
    try:
        return len(compact_json(value))
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Validation / normalization
# ---------------------------------------------------------------------------


def _check_json(value: Any, *, path: str = "payload", depth: int = 0) -> None:
    """Reject values that are not plain bounded JSON (non-finite, non-string keys, too deep/long)."""
    if depth > MAX_JSON_DEPTH:
        _fail("invalid_payload", f"{path} exceeds max nesting depth {MAX_JSON_DEPTH}")
    if value is None or isinstance(value, (str, bool)):
        return
    if isinstance(value, int):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            _fail("invalid_payload", f"{path} contains a non-finite number")
        return
    if isinstance(value, list):
        if len(value) > MAX_ARRAY_ITEMS:
            _fail("invalid_payload", f"{path} exceeds {MAX_ARRAY_ITEMS} array items")
        for index, item in enumerate(value):
            _check_json(item, path=f"{path}[{index}]", depth=depth + 1)
        return
    if isinstance(value, dict):
        if len(value) > MAX_OBJECT_KEYS:
            _fail("invalid_payload", f"{path} exceeds {MAX_OBJECT_KEYS} object keys")
        for key, item in value.items():
            if not isinstance(key, str):
                _fail("invalid_payload", f"{path} has a non-string object key")
            _check_json(item, path=f"{path}.{str(key)[:40]}", depth=depth + 1)
        return
    _fail("invalid_payload", f"{path} is not a JSON value ({type(value).__name__})")


def _validate_meta(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        _fail("invalid_meta", "meta must be an object")
    unknown = [str(key) for key in value if key not in _META_KEYS]
    if unknown:
        _fail("invalid_meta", "meta only allows title/subtitle/icon/tone; got: " + ", ".join(unknown)[:120])
    out: dict[str, Any] = {}
    for key, limit in (
        ("title", MAX_META_TITLE_CHARS),
        ("subtitle", MAX_META_SUBTITLE_CHARS),
        ("icon", MAX_META_ICON_CHARS),
    ):
        item = value.get(key)
        if item is None:
            continue
        if not isinstance(item, str):
            _fail("invalid_meta", f"meta.{key} must be a string")
        item = item.strip()
        if len(item) > limit:
            _fail("invalid_meta", f"meta.{key} exceeds {limit} chars")
        if item:
            out[key] = item
    tone = value.get("tone")
    if tone is not None:
        if not isinstance(tone, str) or tone not in BLOCK_TONES:
            _fail("invalid_meta", "meta.tone must be one of: " + ", ".join(BLOCK_TONES))
        out["tone"] = tone
    return out


def _validate_state(value: Any, block_type: str) -> str:
    allowed = BLOCK_TYPES[block_type]["states"]
    if value is None:
        return DEFAULT_STATES[block_type]
    if not isinstance(value, str) or value.strip() not in BLOCK_STATES:
        _fail("invalid_state", f"state {str(value)[:40]!r} is not in the shared state vocabulary")
    state = value.strip()
    if state not in allowed:
        _fail("invalid_state", f"state {state!r} is not allowed for block type {block_type!r}")
    return state


def _validate_payload(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        _fail("invalid_payload", "payload is required and must be a JSON object")
    _check_json(value)
    size = _json_chars(value)
    if size is None:
        _fail("invalid_payload", "payload is not JSON-serializable")
    if size > MAX_PAYLOAD_CHARS:
        _fail("payload_too_large", f"payload exceeds {MAX_PAYLOAD_CHARS} chars (got {size})")
    return json.loads(compact_json(value))


def _is_http_url(url: str) -> bool:
    if not url or any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F for ch in url):
        return False
    try:
        parsed = urlsplit(url)
    except ValueError:
        return False
    if parsed.scheme.lower() not in ("http", "https"):
        return False
    return bool(parsed.netloc)


def _validate_panel(panel: Any, at: str) -> dict[str, Any]:
    if not isinstance(panel, dict):
        _fail("invalid_action", f"{at}.panel is required for open_panel and must be an object")
    unknown = [str(key) for key in panel if key not in _PANEL_KEYS]
    if unknown:
        _fail("invalid_action", f"{at}.panel only allows kind/title/subtitle/payload; got: " + ", ".join(unknown)[:120])
    kind = panel.get("kind")
    if not isinstance(kind, str) or kind not in BLOCK_PANEL_KINDS:
        _fail("invalid_action", f"{at}.panel.kind must be one of: " + ", ".join(BLOCK_PANEL_KINDS))
    payload = panel.get("payload")
    if not isinstance(payload, dict):
        _fail("invalid_action", f"{at}.panel.payload must be an object")
    _check_json(payload, path=f"{at}.panel.payload")
    size = _json_chars(payload)
    if size is None or size > MAX_PANEL_PAYLOAD_CHARS:
        _fail("invalid_action", f"{at}.panel.payload exceeds {MAX_PANEL_PAYLOAD_CHARS} chars")
    out: dict[str, Any] = {"kind": kind, "payload": json.loads(compact_json(payload))}
    for key, limit in (("title", MAX_META_TITLE_CHARS), ("subtitle", MAX_META_SUBTITLE_CHARS)):
        item = panel.get(key)
        if item is None:
            continue
        if not isinstance(item, str):
            _fail("invalid_action", f"{at}.panel.{key} must be a string")
        item = item.strip()
        if len(item) > limit:
            _fail("invalid_action", f"{at}.panel.{key} exceeds {limit} chars")
        if item:
            out[key] = item
    return out


def _validate_action(raw: Any, index: int, seen: set[str]) -> dict[str, Any]:
    at = f"actions[{index}]"
    if not isinstance(raw, dict):
        _fail("invalid_action", f"{at} must be an object")
    key = raw.get("key")
    if not isinstance(key, str) or not key.strip():
        _fail("invalid_action", f"{at}.key is required and must be a non-empty string")
    key = key.strip()
    if len(key) > MAX_ACTION_KEY_CHARS or any(ord(ch) < 32 for ch in key):
        _fail("invalid_action", f"{at}.key is invalid (max {MAX_ACTION_KEY_CHARS} chars, no control characters)")
    if key in seen:
        _fail("invalid_action", f"{at}.key is duplicated: {key}")
    seen.add(key)
    label = raw.get("label")
    if not isinstance(label, str) or not label.strip():
        _fail("invalid_action", f"{at}.label is required and must be a non-empty string")
    label = label.strip()
    if len(label) > MAX_ACTION_LABEL_CHARS:
        _fail("invalid_action", f"{at}.label exceeds {MAX_ACTION_LABEL_CHARS} chars")
    style = raw.get("style")
    if style is None:
        style = "default"
    if not isinstance(style, str) or style not in BLOCK_ACTION_STYLES:
        _fail("invalid_action", f"{at}.style must be one of: " + ", ".join(BLOCK_ACTION_STYLES))
    kind = raw.get("kind")
    if not isinstance(kind, str) or kind not in BLOCK_ACTION_KINDS:
        _fail("invalid_action", f"{at}.kind must be one of: " + ", ".join(BLOCK_ACTION_KINDS))
    action: dict[str, Any] = {"key": key, "label": label, "style": style, "kind": kind}

    if kind == "send_prompt":
        prompt = raw.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            _fail("invalid_action", f"{at}.prompt is required for send_prompt")
        prompt = prompt.strip()
        if len(prompt) > MAX_ACTION_PROMPT_CHARS:
            _fail("invalid_action", f"{at}.prompt exceeds {MAX_ACTION_PROMPT_CHARS} chars")
        action["prompt"] = prompt
    elif kind in ("open_artifact", "export_artifact"):
        artifact_id = raw.get("artifactId")
        if not isinstance(artifact_id, str) or not artifact_id.strip():
            _fail("invalid_action", f"{at}.artifactId is required for {kind}")
        artifact_id = artifact_id.strip()
        if len(artifact_id) > MAX_ARTIFACT_ID_CHARS:
            _fail("invalid_action", f"{at}.artifactId exceeds {MAX_ARTIFACT_ID_CHARS} chars")
        action["artifactId"] = artifact_id
        version = raw.get("version")
        if version is not None:
            if not _is_int(version) or version < 1:
                _fail("invalid_action", f"{at}.version must be a positive integer")
            action["version"] = version
        fmt = raw.get("format")
        if fmt is not None:
            if not isinstance(fmt, str) or not fmt.strip() or len(fmt.strip()) > MAX_ACTION_FORMAT_CHARS:
                _fail("invalid_action", f"{at}.format must be a non-empty string of at most {MAX_ACTION_FORMAT_CHARS} chars")
            action["format"] = fmt.strip().lower()
        if kind == "export_artifact" and "format" not in action:
            _fail("invalid_action", f"{at}.format is required for export_artifact")
    elif kind == "open_url":
        url = raw.get("url")
        if not isinstance(url, str) or not url.strip():
            _fail("invalid_action", f"{at}.url is required for open_url")
        url = url.strip()
        if len(url) > MAX_URL_CHARS:
            _fail("invalid_action_url", f"{at}.url exceeds {MAX_URL_CHARS} chars")
        if not _is_http_url(url):
            _fail("invalid_action_url", f"{at}.url only allows plain http/https URLs")
        action["url"] = url
    elif kind == "copy":
        text = raw.get("text")
        if not isinstance(text, str) or not text.strip():
            _fail("invalid_action", f"{at}.text is required for copy")
        if len(text) > MAX_COPY_TEXT_CHARS:
            _fail("invalid_action", f"{at}.text exceeds {MAX_COPY_TEXT_CHARS} chars")
        action["text"] = text
    elif kind == "open_panel":
        action["panel"] = _validate_panel(raw.get("panel"), at)
    elif kind == "dismiss":
        pass
    return action


def _validate_actions(value: Any) -> list[dict[str, Any]]:
    if value is None:
        return []
    if not isinstance(value, list):
        _fail("invalid_actions", "actions must be an array")
    if len(value) > MAX_ACTIONS:
        _fail("invalid_actions", f"actions supports at most {MAX_ACTIONS} items")
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, raw_action in enumerate(value):
        out.append(_validate_action(raw_action, index, seen))
    return out


def validate_block(raw: Any) -> dict[str, Any]:
    """Strictly validate one block envelope and return its normalized form.

    Raises `BlockValidationError` (a `BlockError` with status 400) on any
    violation. The returned dict has exactly: v, id, type, family, meta,
    state, payload, actions.
    """
    if not isinstance(raw, dict):
        _fail("invalid_block", "block must be a JSON object")
    version = raw.get("v", BLOCK_VERSION)
    if version is None:
        version = BLOCK_VERSION
    if not _is_int(version) or version != BLOCK_VERSION:
        _fail("invalid_block", f"v must be {BLOCK_VERSION}")
    raw_id = raw.get("id")
    if not isinstance(raw_id, str):
        _fail("invalid_block_id", "id is required and must be a string")
    block_id = raw_id.strip()
    if not BLOCK_ID_RE.match(block_id):
        _fail("invalid_block_id", "id must match ^[A-Za-z0-9_-]{3,64}$")
    raw_type = raw.get("type")
    if not isinstance(raw_type, str) or raw_type.strip() not in BLOCK_TYPES:
        _fail("unknown_block_type", f"unknown block type: {str(raw_type)[:80]!r}")
    block_type = raw_type.strip()
    spec = BLOCK_TYPES[block_type]
    raw_family = raw.get("family")
    if raw_family is not None:
        if not isinstance(raw_family, str) or raw_family.strip() not in BLOCK_FAMILIES:
            _fail("invalid_block_family", f"unknown block family: {str(raw_family)[:40]!r}")
        if raw_family.strip() != spec["family"]:
            _fail("invalid_block_family", f"family {raw_family!r} does not match type {block_type!r} ({spec['family']})")
    meta = _validate_meta(raw.get("meta"))
    state = _validate_state(raw.get("state"), block_type)
    payload = _validate_payload(raw.get("payload"))
    actions = _validate_actions(raw.get("actions"))
    return {
        "v": BLOCK_VERSION,
        "id": block_id,
        "type": block_type,
        "family": spec["family"],
        "meta": meta,
        "state": state,
        "payload": payload,
        "actions": actions,
    }


def block_catalog() -> list[dict[str, Any]]:
    """Browser-facing whitelist: [{type, family, name, summary, states}]."""
    return [
        {
            "type": spec["type"],
            "family": spec["family"],
            "name": spec["name"],
            "summary": spec["summary"],
            "states": list(spec["states"]),
        }
        for spec in BLOCK_SPECS
    ]


# ---------------------------------------------------------------------------
# Persistence (Mongo `movo_ui_blocks`)
# ---------------------------------------------------------------------------


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _utc(value: Any) -> datetime | None:
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def iso(value: Any) -> str | None:
    moment = _utc(value)
    return moment.isoformat() if moment is not None else None


def _collection() -> Any:
    from app.core.db import get_db

    return get_db()[BLOCKS_COLLECTION]


async def ensure_indexes(db: Any = None) -> None:
    """Create the conversation lookup index (idempotent, best effort)."""
    database = db if db is not None else None
    try:
        if database is None:
            from app.core.db import get_db

            database = get_db()
        await database[BLOCKS_COLLECTION].create_index(
            [("main_id", 1), ("conversationId", 1), ("user_id", 1), ("created_at", 1)],
            name="movo_ui_blocks_conversation",
        )
    except Exception as exc:  # pragma: no cover - best effort
        logger.warning("movo_ui_blocks index ensure failed: %s", exc)


def public_block(doc: dict[str, Any]) -> dict[str, Any]:
    """Wire shape (`BlockEnvelope`) of a stored block; never exposes internal fields."""
    if not isinstance(doc, dict):
        return {}
    meta = doc.get("meta") if isinstance(doc.get("meta"), dict) else {}
    actions = doc.get("actions") if isinstance(doc.get("actions"), list) else []
    payload = doc.get("payload") if isinstance(doc.get("payload"), dict) else {}
    if payload:
        try:
            from app.assets.urls import refresh_media_urls

            payload = refresh_media_urls(payload)
        except Exception:  # media URL refresh must never break block reads
            pass
    out: dict[str, Any] = {
        "v": BLOCK_VERSION,
        "id": str(doc.get("_id") or doc.get("id") or ""),
        "type": str(doc.get("type") or ""),
        "family": str(doc.get("family") or ""),
        "meta": meta,
        "state": str(doc.get("state") or ""),
        "payload": payload,
        "actions": actions,
        "seq": int(doc.get("seq") or 0),
        "version": int(doc.get("version") or 0),
        "createdAt": iso(doc.get("created_at")),
        "updatedAt": iso(doc.get("updated_at")),
        "conversationId": str(doc.get("conversationId") or doc.get("session_id") or ""),
        "messageId": str(doc.get("message_id") or ""),
    }
    response = doc.get("response")
    if isinstance(response, dict):
        out["response"] = response
    draft = doc.get("chat_values")
    if isinstance(draft, dict) and draft:
        # Values edited from chat that are waiting for the user to confirm
        # again (the block was reset to pending). Public so the UI can show
        # the draft in the form while the block is unsubmitted.
        out["draftValues"] = draft
    if doc.get("hidden") is True:
        # Soft-retired block (a feature switched off): still resolvable by id
        # for the message that references it, but never listed or rendered.
        out["hidden"] = True
    return out


def block_visible(doc: dict[str, Any], principal: Any) -> bool:
    """Same visibility rule as jobs: tenant always; end-user rows also by user."""
    if doc.get("hidden") is True:
        return False
    if str(doc.get("main_id") or "") != str(getattr(principal, "main_id", "") or ""):
        return False
    if str(getattr(principal, "kind", "") or "") == "admin_service":
        return True
    # UiContext (no `kind`) is always an end-user turn context.
    return str(doc.get("user_id") or "") == str(getattr(principal, "user_id", "") or "")


def _owner_fields(principal: Any) -> tuple[str, str | None]:
    main_id = str(getattr(principal, "main_id", "") or "")
    kind = str(getattr(principal, "kind", "") or "")
    user_id = str(getattr(principal, "user_id", "") or "")
    if kind == "admin_service":
        return main_id, None
    return main_id, user_id


async def get_block(block_id: str) -> dict[str, Any] | None:
    """Load the raw stored document (ownership is checked by `block_visible`)."""
    if not isinstance(block_id, str) or not BLOCK_ID_RE.match(block_id.strip()):
        return None
    return await _collection().find_one({"_id": block_id.strip()})


async def reap_stale_process_blocks(
    *,
    main_id: str,
    conversation_id: str,
    user_id: str | None = None,
    now: datetime | None = None,
) -> int:
    """Mark long-stalled process blocks as failed so no UI shows a stuck progress bar.

    Only rows that have not advanced for ``STALE_PROCESS_AFTER_SECONDS`` are
    touched (image generation and the roadbook media fill are both bounded well
    below that). Best effort: a reap failure never breaks listing blocks.
    """
    from pymongo import ReturnDocument

    main = str(main_id or "")
    cid = str(conversation_id or "").strip()
    if not main or not cid:
        return 0
    moment = now or _now()
    cutoff = moment - timedelta(seconds=STALE_PROCESS_AFTER_SECONDS)
    query: dict[str, Any] = {
        "main_id": main,
        "conversationId": cid,
        "state": {"$in": list(PROCESS_STATES)},
        "updated_at": {"$lt": cutoff},
    }
    if user_id is not None:
        query["user_id"] = str(user_id)
    coll = _collection()
    rows = await coll.find(query).limit(20).to_list(length=20)
    reaped = 0
    for doc in rows or []:
        if not isinstance(doc, dict):
            continue
        meta = doc.get("meta") if isinstance(doc.get("meta"), dict) else {}
        sets: dict[str, Any] = {
            "state": "failed",
            "updated_at": moment,
            "meta": {
                **meta,
                "subtitle": "本次生成已中断（服务重启或连接断开），可重新生成",
                "tone": "neutral",
            },
        }
        if str(doc.get("type") or "") == "image":
            payload = doc.get("payload") if isinstance(doc.get("payload"), dict) else {}
            sets["payload"] = {**payload, "error": "生成已中断（服务重启或连接断开），请重新生成"}
        event = {"type": "failed", "at": iso(moment), "reason": "stale_process_block"}
        updated = await coll.find_one_and_update(
            {"_id": doc.get("_id"), "state": {"$in": list(PROCESS_STATES)}},
            {
                "$set": sets,
                "$inc": {"seq": 1, "version": 1},
                "$push": {"events": {"$each": [event], "$slice": -MAX_BLOCK_EVENTS}},
            },
            return_document=ReturnDocument.AFTER,
        )
        if updated is not None:
            reaped += 1
    if reaped:
        logger.info("movo_ui_blocks: reaped %s stale process block(s) conversation=%s", reaped, cid)
    return reaped


async def list_blocks(
    conversation_id: str,
    *,
    principal: Any = None,
    main_id: str = "",
    user_id: str | None = None,
    limit: int = 200,
    message_id: str = "",
) -> list[dict[str, Any]]:
    """All visible blocks of one conversation, in creation order."""
    if principal is not None:
        main_id, scoped_user = _owner_fields(principal)
        if scoped_user is not None:
            user_id = scoped_user
    main_id = str(main_id or "")
    cid = str(conversation_id or "").strip()
    if not main_id or not cid:
        return []
    try:
        await reap_stale_process_blocks(
            main_id=main_id, conversation_id=cid, user_id=user_id,
        )
    except Exception as exc:  # noqa: BLE001 - reaping is best effort, never break listing
        logger.warning("movo_ui_blocks stale process reap failed: %s", str(exc)[:160])
    query: dict[str, Any] = {"main_id": main_id, "conversationId": cid}
    if user_id is not None:
        query["user_id"] = user_id
    if message_id.strip():
        query["message_id"] = message_id.strip()
    try:
        cap = max(1, min(int(limit or 200), 500))
    except (TypeError, ValueError):
        cap = 200
    cursor = _collection().find(query).sort([("created_at", 1), ("_id", 1)]).limit(cap)
    docs = await cursor.to_list(length=cap)
    return [public_block(doc) for doc in docs if not (isinstance(doc, dict) and doc.get("hidden") is True)]


async def upsert_block(
    raw: Any,
    *,
    main_id: str,
    user_id: str = "",
    conversation_id: str = "",
    message_id: str = "",
    tool_call_id: str = "",
    action_id: str = "",
    agent_key: str = "",
    agent_version: int | None = None,
    run_id: str = "",
    now: datetime | None = None,
) -> dict[str, Any]:
    """Validate and upsert one block in place (same id), preserving createdAt.

    seq and version increment on every write. An id owned by another
    main/user/conversation is rejected with 409 `block_id_conflict`. A submitted
    interaction block cannot be reset to pending (409 `block_already_submitted`).
    """
    from pymongo import ReturnDocument
    from pymongo.errors import DuplicateKeyError

    block = validate_block(raw)
    main_id = str(main_id or "")
    user_id = str(user_id or "")
    conversation_id = str(conversation_id or "")
    if not main_id:
        raise BlockError("invalid_owner", 400, "main_id is required")
    block_id = block["id"]
    coll = _collection()
    existing = await coll.find_one({"_id": block_id})
    if block["type"] in BLOCK_RETIRED_TYPES and existing is None:
        raise BlockError(
            "block_type_retired",
            409,
            f"block type {block['type']!r} is retired: files belong to the artifact backbone (answer + 本轮产出 list); if this turn produced the file, it is already listed there",
        )
    if existing is not None:
        if (
            str(existing.get("main_id") or "") != main_id
            or str(existing.get("user_id") or "") != user_id
            or (conversation_id and str(existing.get("conversationId") or "") != conversation_id)
        ):
            raise BlockError("block_id_conflict", 409, "block id is already owned by another scope")
        if (
            str(existing.get("family") or "") == INTERACTION_FAMILY
            and str(existing.get("state") or "") == "submitted"
            and block["state"] == "pending"
        ):
            raise BlockError(
                "block_already_submitted",
                409,
                "this interaction block was already submitted; create a new block id instead of resetting it to pending",
            )
    moment = now or _now()
    event = {"type": "upsert", "at": iso(moment), "state": block["state"]}
    sets: dict[str, Any] = {
        "v": BLOCK_VERSION,
        "type": block["type"],
        "family": block["family"],
        "meta": block["meta"],
        "state": block["state"],
        "payload": block["payload"],
        "actions": block["actions"],
        "main_id": main_id,
        "user_id": user_id,
        "conversationId": conversation_id,
        "session_id": conversation_id,
        "message_id": message_id or "",
        "tool_call_id": tool_call_id or "",
        "action_id": action_id or "",
        "agent_key": agent_key or "",
        "agent_version": agent_version,
        "run": {
            "actionId": action_id or "",
            "messageId": message_id or "",
            "toolCallId": tool_call_id or "",
            "agentKey": agent_key or "",
            "agentVersion": agent_version,
            "runId": run_id or "",
        },
        "updated_at": moment,
    }
    update: dict[str, Any] = {
        "$set": sets,
        "$inc": {"seq": 1, "version": 1},
        "$setOnInsert": {"created_at": moment},
        "$push": {"events": {"$each": [event], "$slice": -MAX_BLOCK_EVENTS}},
    }
    try:
        doc = await coll.find_one_and_update(
            {"_id": block_id, "main_id": main_id, "user_id": user_id, "conversationId": conversation_id},
            update,
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
    except DuplicateKeyError as exc:
        raise BlockError("block_id_conflict", 409, "block id is already owned by another scope") from exc
    if doc is None:
        raise BlockError("block_upsert_failed", 500, "block could not be saved")
    return public_block(doc)


async def remove_block(
    block_id: str,
    *,
    principal: Any = None,
    main_id: str = "",
    user_id: str | None = None,
    conversation_id: str | None = None,
) -> dict[str, Any] | None:
    """Delete one block inside the caller's scope. Returns the removed public block or None."""
    if not isinstance(block_id, str) or not BLOCK_ID_RE.match(block_id.strip()):
        raise BlockError("invalid_block_id", 400, "invalid block id")
    if principal is not None:
        main_id, scoped_user = _owner_fields(principal)
        if scoped_user is not None:
            user_id = scoped_user
    main_id = str(main_id or "")
    if not main_id:
        raise BlockError("invalid_owner", 400, "main_id is required")
    query: dict[str, Any] = {"_id": block_id.strip(), "main_id": main_id}
    if user_id is not None:
        query["user_id"] = user_id
    if conversation_id is not None:
        query["conversationId"] = str(conversation_id or "")
    doc = await _collection().find_one_and_delete(query)
    return public_block(doc) if doc is not None else None


def scoped_block_id(block_id: str, *, conversation_id: str) -> str:
    """Derive a deterministic per-conversation id for a colliding model-chosen id.

    Block documents are keyed by their model-facing id, which is global across
    tenants and conversations. Models tend to reuse readable ids such as
    ``roadbook_config_7k2m`` in a new conversation, so a write must never leak
    across scopes or fail just because another conversation used the same id.
    The suffix keeps the original id readable while making the derived id
    stable for retries and updates inside the same conversation.
    """
    original = str(block_id or "").strip()
    conversation = str(conversation_id or "").strip()
    if not original or not conversation:
        return original
    suffix = "__c" + hashlib.sha1(conversation.encode("utf-8")).hexdigest()[:10]
    head = original[: max(3, MAX_BLOCK_ID_CHARS - len(suffix))]
    return f"{head}{suffix}"


async def submit_action(
    block_id: str,
    payload: Any,
    *,
    principal: Any = None,
    main_id: str = "",
    user_id: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Record one interaction submission exactly once (CAS on state=pending).

    Only an interaction-family block in state `pending` may be submitted. The
    update writes top-level `response={actionKey, values, submittedAt}`, sets
    `state='submitted'`, increments seq/version and appends an `events` entry.
    Repeated submissions and submissions against expired/non-pending blocks raise
    a 409 `BlockError`; unknown/foreign blocks raise 404 `block_not_found`.
    """
    from pymongo import ReturnDocument

    if not isinstance(block_id, str) or not BLOCK_ID_RE.match(block_id.strip()):
        raise BlockError("invalid_block_id", 400, "invalid block id")
    block_id = block_id.strip()
    if principal is not None:
        main_id, scoped_user = _owner_fields(principal)
        if scoped_user is not None:
            user_id = scoped_user
    main_id = str(main_id or "")
    if not isinstance(payload, dict):
        raise BlockError("invalid_action", 400, "request body must be a JSON object")
    raw_key = payload.get("actionKey")
    if not isinstance(raw_key, str) or not raw_key.strip():
        raise BlockError("invalid_action", 400, "actionKey is required")
    action_key = raw_key.strip()
    if len(action_key) > MAX_ACTION_KEY_CHARS or any(ord(ch) < 32 for ch in action_key):
        raise BlockError("invalid_action", 400, "actionKey is invalid")
    values = payload.get("values")
    if values is None:
        values = {}
    if not isinstance(values, dict):
        raise BlockError("invalid_action", 400, "values must be a JSON object")
    try:
        _check_json(values, path="values")
    except BlockValidationError as exc:
        raise BlockError("invalid_action", 400, exc.message) from exc
    size = _json_chars(values)
    if size is None or size > MAX_ACTION_VALUES_CHARS:
        raise BlockError("invalid_action", 400, f"values exceeds {MAX_ACTION_VALUES_CHARS} chars")
    values = json.loads(compact_json(values))
    prompt = payload.get("prompt")
    if prompt is not None:
        if not isinstance(prompt, str):
            raise BlockError("invalid_action", 400, "prompt must be a string")
        prompt = prompt.strip()
        if len(prompt) > MAX_ACTION_PROMPT_CHARS:
            raise BlockError("invalid_action", 400, f"prompt exceeds {MAX_ACTION_PROMPT_CHARS} chars")

    query: dict[str, Any] = {"_id": block_id, "main_id": main_id}
    if user_id is not None:
        query["user_id"] = user_id
    coll = _collection()
    doc = await coll.find_one(query)
    if doc is None:
        raise BlockError("block_not_found", 404, "block not found")
    state = str(doc.get("state") or "")
    block_type = str(doc.get("type") or "")
    is_event_block = block_type in EVENT_BLOCK_TYPES
    if str(doc.get("family") or "") != INTERACTION_FAMILY and not is_event_block:
        raise BlockError("block_not_interactive", 409, "only interaction blocks accept action submissions")
    # Config-like blocks can be edited after submission: resubmitting keeps
    # state=submitted and replaces response. Everything else remains one-shot.
    resubmit = state == "submitted" and block_type in RESUBMITTABLE_BLOCK_TYPES
    if is_event_block:
        # A2UI / component event blocks start pending (when they expose actions)
        # or done (display only). Both accept a first event; every later event is
        # a resubmission that replaces `response`.
        if state not in ("pending", "done", "submitted"):
            raise BlockError("block_not_pending", 409, f"block is not accepting events (state={state or 'unknown'})")
        if not EVENT_ACTION_KEY_RE.match(action_key):
            raise BlockError("invalid_action_key", 400, "actionKey must match [A-Za-z0-9_.:-]{1,64}")
        event_payload = doc.get("payload") if isinstance(doc.get("payload"), dict) else {}
        if block_type == "component":
            expected_component = str(event_payload.get("componentId") or "")
            got_component = str(values.get("componentId") or "")
            if expected_component and got_component != expected_component:
                raise BlockError("component_mismatch", 400, "values.componentId does not match this block's component")
        elif block_type == "a2ui":
            surface_id = str(values.get("surfaceId") or "")
            if surface_id:
                known = {
                    str(surface.get("surfaceId") or "")
                    for surface in (event_payload.get("surfaces") or [])
                    if isinstance(surface, dict)
                }
                if surface_id not in known:
                    raise BlockError("surface_mismatch", 400, "values.surfaceId is not one of this block's surfaces")
    elif state != "pending" and not resubmit:
        if state == "submitted":
            raise BlockError("block_already_submitted", 409, "block has already been submitted")
        if state == "expired":
            raise BlockError("block_expired", 409, "block has expired")
        raise BlockError("block_not_pending", 409, f"block is not pending (state={state or 'unknown'})")
    actions = doc.get("actions") if isinstance(doc.get("actions"), list) else []
    keys = [str(item.get("key") or "") for item in actions if isinstance(item, dict)]
    if keys:
        if action_key not in keys:
            raise BlockError("invalid_action_key", 400, "actionKey is not one of this block's actions: " + ", ".join(keys))
    elif not is_event_block and action_key not in DEFAULT_ACTION_KEYS:
        raise BlockError("invalid_action_key", 400, "actionKey is not an allowed default action")

    moment = now or _now()
    submitted_at = iso(moment)
    response = {"actionKey": action_key, "values": values, "submittedAt": submitted_at}
    event: dict[str, Any] = {
        "type": "resubmitted" if resubmit else "submitted",
        "at": submitted_at,
        "actionKey": action_key,
    }
    if prompt:
        event["prompt"] = prompt
    flt = {
        **query,
        "family": str(doc.get("family") or ""),
        "state": state,
        "version": int(doc.get("version") or 0),
    }
    updated = await coll.find_one_and_update(
        flt,
        {
            "$set": {"state": "submitted", "response": response, "updated_at": moment},
            "$unset": {"chat_values": ""},
            "$inc": {"seq": 1, "version": 1},
            "$push": {"events": {"$each": [event], "$slice": -MAX_BLOCK_EVENTS}},
        },
        return_document=ReturnDocument.AFTER,
    )
    if updated is None:
        latest = await coll.find_one(query)
        if latest is None:
            raise BlockError("block_not_found", 404, "block not found")
        latest_state = str(latest.get("state") or "")
        if latest_state == "submitted":
            if resubmit:
                raise BlockError("block_conflict", 409, "block changed while resubmitting; refresh and try again")
            raise BlockError("block_already_submitted", 409, "block has already been submitted")
        if latest_state == "expired":
            raise BlockError("block_expired", 409, "block has expired")
        raise BlockError("block_conflict", 409, "block changed while submitting; refresh and try again")
    if resubmit:
        # A confirmation already advanced the pack run. Let the runtime guard
        # rewind when this edit invalidates work after the owning stage (for
        # example a changed roadmap config must re-plan before regenerating).
        try:
            from app.business_pack_runtime.guard import rewind_for_resubmitted_block

            await rewind_for_resubmitted_block(updated, now=moment)
        except Exception:  # noqa: BLE001 - the block update itself already succeeded
            logger.exception("business pack rewind after resubmit failed block=%s", block_id)
    return public_block(updated)


def deep_merge(base: Any, patch: Any) -> Any:
    """Return ``patch`` merged over ``base``: dicts merge, everything else replaces."""
    if isinstance(patch, dict):
        out = dict(base) if isinstance(base, dict) else {}
        for key, value in patch.items():
            name = str(key)
            if isinstance(value, dict) and isinstance(out.get(name), dict):
                out[name] = deep_merge(out[name], value)
            else:
                out[name] = copy.deepcopy(value)
        return out
    return copy.deepcopy(patch)


def _load_owned_interaction(
    block_id: str, *, main_id: str, user_id: str, conversation_id: str,
) -> dict[str, Any]:
    if not isinstance(block_id, str) or not BLOCK_ID_RE.match(block_id.strip()):
        raise BlockError("invalid_block_id", 400, "invalid block id")
    query: dict[str, Any] = {"_id": block_id.strip(), "main_id": str(main_id or "")}
    if user_id:
        query["user_id"] = str(user_id)
    if conversation_id:
        query["conversationId"] = str(conversation_id)
    return query


async def record_chat_submission(
    block_id: str,
    values: dict[str, Any],
    *,
    action_key: str,
    main_id: str,
    user_id: str = "",
    conversation_id: str = "",
    note: str = "",
    now: datetime | None = None,
) -> dict[str, Any]:
    """Record a user decision made in natural language as the block's submission.

    Unlike ``submit_action`` (a one-shot browser click), this accepts any
    interaction block in the caller's conversation, including one already
    submitted with a different action (for example a ``revise`` followed by a
    chat "确认"). The response carries ``via='chat'`` so audit trails can tell
    conversational confirmations apart from card clicks.
    """
    from pymongo import ReturnDocument

    if not isinstance(values, dict):
        raise BlockError("invalid_action", 400, "values must be a JSON object")
    raw_key = str(action_key or "").strip()
    if not raw_key or len(raw_key) > MAX_ACTION_KEY_CHARS or any(ord(ch) < 32 for ch in raw_key):
        raise BlockError("invalid_action_key", 400, "actionKey is invalid")
    try:
        _check_json(values, path="values")
    except BlockValidationError as exc:
        raise BlockError("invalid_action", 400, exc.message) from exc
    size = _json_chars(values)
    if size is None or size > MAX_ACTION_VALUES_CHARS:
        raise BlockError("invalid_action", 400, f"values exceeds {MAX_ACTION_VALUES_CHARS} chars")
    clean_values = json.loads(compact_json(values))
    query = _load_owned_interaction(
        block_id, main_id=main_id, user_id=user_id, conversation_id=conversation_id,
    )
    coll = _collection()
    doc = await coll.find_one(query)
    if doc is None:
        raise BlockError("block_not_found", 404, "block not found")
    if str(doc.get("family") or "") != INTERACTION_FAMILY:
        raise BlockError("block_not_interactive", 409, "only interaction blocks accept action submissions")
    moment = now or _now()
    submitted_at = iso(moment)
    response: dict[str, Any] = {
        "actionKey": raw_key, "values": clean_values, "submittedAt": submitted_at, "via": "chat",
    }
    if note:
        response["note"] = str(note)[:300]
    event = {"type": "submitted", "at": submitted_at, "actionKey": raw_key, "via": "chat"}
    updated = await coll.find_one_and_update(
        query,
        {
            "$set": {"state": "submitted", "response": response, "updated_at": moment},
            "$unset": {"chat_values": ""},
            "$inc": {"seq": 1, "version": 1},
            "$push": {"events": {"$each": [event], "$slice": -MAX_BLOCK_EVENTS}},
        },
        return_document=ReturnDocument.AFTER,
    )
    if updated is None:
        raise BlockError("block_upsert_failed", 500, "block could not be saved")
    return public_block(updated)


async def patch_block_from_chat(
    block_id: str,
    *,
    payload_patch: dict[str, Any] | None = None,
    meta_patch: dict[str, Any] | None = None,
    values_patch: dict[str, Any] | None = None,
    main_id: str,
    user_id: str = "",
    conversation_id: str = "",
    note: str = "",
    now: datetime | None = None,
) -> dict[str, Any]:
    """Apply a conversational edit to an interaction block in the caller's scope.

    ``payload_patch`` / ``meta_patch`` are deep-merged into the stored envelope.
    ``values_patch`` is merged into the block's draft values (``chat_values``).
    A conversational edit always produces a new draft: a block that was already
    submitted (or carries a response) goes back to ``pending`` (未提交) and its
    old response is archived in ``previous_response``. The merged draft values
    stay in ``chat_values`` until the user confirms again (a card submit or a
    conversational ``business_pack_confirm``), so a chat edit never silently
    counts as a confirmation of the changed configuration.
    """
    from pymongo import ReturnDocument

    query = _load_owned_interaction(
        block_id, main_id=main_id, user_id=user_id, conversation_id=conversation_id,
    )
    coll = _collection()
    doc = await coll.find_one(query)
    if doc is None:
        raise BlockError("block_not_found", 404, "block not found")
    if str(doc.get("family") or "") != INTERACTION_FAMILY:
        raise BlockError("block_not_editable", 409, "only interaction blocks can be edited from chat")
    moment = now or _now()
    previous_state = str(doc.get("state") or "")
    response = doc.get("response") if isinstance(doc.get("response"), dict) else None
    sets: dict[str, Any] = {"updated_at": moment}
    unset: dict[str, str] = {}
    if isinstance(payload_patch, dict) and payload_patch:
        payload = deep_merge(doc.get("payload") if isinstance(doc.get("payload"), dict) else {}, payload_patch)
        try:
            _check_json(payload, path="payload")
        except BlockValidationError as exc:
            raise BlockError("invalid_block", 400, exc.message) from exc
        sets["payload"] = json.loads(compact_json(payload))
    if isinstance(meta_patch, dict) and meta_patch:
        meta = deep_merge(doc.get("meta") if isinstance(doc.get("meta"), dict) else {}, meta_patch)
        sets["meta"] = json.loads(compact_json(meta))
    draft: dict[str, Any] = {}
    if response is not None and isinstance(response.get("values"), dict):
        draft = copy.deepcopy(response["values"])
    if isinstance(doc.get("chat_values"), dict):
        draft = deep_merge(draft, doc["chat_values"])
    if isinstance(values_patch, dict) and values_patch:
        try:
            _check_json(values_patch, path="values")
        except BlockValidationError as exc:
            raise BlockError("invalid_action", 400, exc.message) from exc
        draft = deep_merge(draft, values_patch)
    if draft:
        size = _json_chars(draft)
        if size is None or size > MAX_ACTION_VALUES_CHARS:
            raise BlockError("invalid_action", 400, f"values exceeds {MAX_ACTION_VALUES_CHARS} chars")
        sets["chat_values"] = json.loads(compact_json(draft))
    was_submitted = response is not None or previous_state in ("submitted", "done")
    if was_submitted:
        # The edit invalidates the previous submission: the block is
        # unsubmitted again and must be confirmed before downstream tools run.
        sets["state"] = "pending"
        if response is not None:
            archived = dict(response)
            archived["editedAt"] = iso(moment)
            archived["editedBy"] = "chat"
            sets["previous_response"] = json.loads(compact_json(archived))
        unset["response"] = ""
    event: dict[str, Any] = {
        "type": "chat_edit",
        "at": iso(moment),
        "fields": sorted(k for k in sets if k != "updated_at"),
        "state": str(sets.get("state") or previous_state),
        "previousState": previous_state,
    }
    if note:
        event["note"] = str(note)[:300]
    update: dict[str, Any] = {
        "$set": sets,
        "$inc": {"seq": 1, "version": 1},
        "$push": {"events": {"$each": [event], "$slice": -MAX_BLOCK_EVENTS}},
    }
    if unset:
        update["$unset"] = unset
    updated = await coll.find_one_and_update(query, update, return_document=ReturnDocument.AFTER)
    if updated is None:
        raise BlockError("block_upsert_failed", 500, "block could not be saved")
    return public_block(updated)


# ---------------------------------------------------------------------------
# movo.ui directive handler (registered by protocol.py)
# ---------------------------------------------------------------------------


async def handle_block_directive(ctx: Any, directive: dict[str, Any]) -> dict[str, Any] | None:
    """Load the block, confirm ownership, and return the small public directive.

    Never includes payload/actions: the browser fetches the full block by id.
    Returns None when the block does not exist or belongs to another scope.
    """
    block_id = str(directive.get("blockId") or "").strip()
    if not BLOCK_ID_RE.match(block_id):
        return None
    try:
        doc = await get_block(block_id)
    except Exception:  # pragma: no cover - lookup failure must not break the turn
        logger.exception("movo.ui block directive load failed blockId=%s", block_id)
        return None
    if doc is None or not block_visible(doc, ctx):
        return None
    meta = doc.get("meta") if isinstance(doc.get("meta"), dict) else {}
    out: dict[str, Any] = {
        "v": PROTOCOL_VERSION,
        "type": "block",
        "blockId": block_id,
        "blockType": str(doc.get("type") or ""),
        "seq": int(doc.get("seq") or 0),
        "state": str(doc.get("state") or ""),
        "version": int(doc.get("version") or 0),
    }
    title = meta.get("title")
    if isinstance(title, str) and title.strip():
        out["title"] = title.strip()
    return out
