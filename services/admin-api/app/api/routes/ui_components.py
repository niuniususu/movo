"""Admin routes for the tenant ``ui_components`` library (T-0106a, GitHub #24).

A UI component is a reusable form/component/HTML definition that business
agents can import into their ``pages[]``. The library is tenant-scoped via
``main_id`` and protects components that are still referenced by an active
agent from deletion.
"""

from __future__ import annotations

import datetime as _dt
import json
import re
import uuid
from typing import Any

import httpx
from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from pymongo.errors import DuplicateKeyError

from app.api.deps import get_current_admin_user
from app.api.routes.business_agent_ai import (
    ModelCallError,
    SuggestionInvalid,
    _call_chat_completions,
    _extract_json_object,
    _resolve_chat_model,
)
from app.api.time_utils import utc_iso
from app.business_packs.models import STANDARD_BLOCKS
from app.core.db import get_db

router = APIRouter()

COLLECTION = "ui_components"
AGENTS = "business_agents"
VERSIONS = "business_agent_versions"

KEY_PATTERN = r"^[a-z][a-z0-9_-]{1,47}$"
KEY_RE = re.compile(KEY_PATTERN)
KINDS = ("form", "component", "html")
DISPLAYS = ("inline", "drawer")
LAYERS = ("L2", "L3")
MAX_HTML_CHARS = 250_000
MAX_SCHEMA_BYTES = 64_000
MAX_TAGS = 20
MAX_TAG_CHARS = 40
MAX_ACTIONS = 20
MAX_ACTION_FIELDS = 30
ACTION_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.:-]{0,63}$")
ACTION_KEYS = frozenset({"name", "label", "fields"})
MIN_TTL_SECONDS = 5
MAX_TTL_SECONDS = 86400
EXPORT_FORMAT = "movo-ui-component@1"
AI_DRAFT_KEY_FALLBACK = "ai-component"
AI_MAX_TOKENS = 24000
AI_TIMEOUT_SECONDS = 240.0


def _now() -> _dt.datetime:
    return _dt.datetime.now(_dt.timezone.utc)


def _main_id(user: dict[str, Any]) -> str:
    return str(user.get("main_id") or "default")


def _username(user: dict[str, Any]) -> str:
    return str(user.get("username") or "")


def _bad(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)


# --------------------------------------------------------------------------- #
# validation helpers
# --------------------------------------------------------------------------- #


def _text(value: Any, field: str, max_len: int, *, required: bool = False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise _bad(f"{field} 必须是字符串")
    text = value.strip()
    if required and not text:
        raise _bad(f"{field} 不能为空")
    if len(text) > max_len:
        raise _bad(f"{field} 过长（最多 {max_len} 字符）")
    return text


def _validate_key(key: Any) -> str:
    text = _text(key, "key", 48, required=True)
    if not KEY_RE.fullmatch(text):
        raise _bad(f"key 必须匹配 {KEY_PATTERN}")
    if text in STANDARD_BLOCKS:
        raise _bad(
            f"key「{text}」与内置标准块重名。标准块由平台统一提供，不需要也不允许用自定义 UI 组件重复实现；请换一个区别于标准块的 key。"
        )
    return text


def _validate_kind(value: Any) -> str:
    if not isinstance(value, str) or value not in KINDS:
        raise _bad("kind 只支持 form、component 或 html")
    return value


def _validate_display(value: Any) -> str:
    if value is None:
        return "inline"
    if not isinstance(value, str) or value not in DISPLAYS:
        raise _bad("display 只支持 inline 或 drawer")
    return value


def _validate_layer(value: Any) -> str:
    if value in (None, ""):
        return "L3"
    if not isinstance(value, str) or value not in LAYERS:
        raise _bad("layer 只支持 L2 或 L3")
    return value


def _validate_schema(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise _bad("schema 必须是对象")
    fields = value.get("fields")
    if fields is not None:
        if not isinstance(fields, list) or len(fields) > 200:
            raise _bad("schema.fields 必须是数组（最多 200 项）")
        for field in fields:
            if not isinstance(field, dict):
                raise _bad("schema.fields 的每一项必须是对象")
    try:
        size = len(json.dumps(value, ensure_ascii=False).encode("utf-8"))
    except (TypeError, ValueError) as exc:
        raise _bad("schema 必须可 JSON 序列化") from exc
    if size > MAX_SCHEMA_BYTES:
        raise _bad(f"schema 过大（最多 {MAX_SCHEMA_BYTES} 字节）")
    return value


def _validate_actions(value: Any) -> list[dict[str, Any]]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > MAX_ACTIONS:
        raise _bad(f"actions 必须是数组（最多 {MAX_ACTIONS} 项）")
    seen: set[str] = set()
    for index, action in enumerate(value):
        where = f"actions[{index}]"
        if not isinstance(action, dict):
            raise _bad(f"{where} 必须是对象")
        unknown = sorted(str(key) for key in action if key not in ACTION_KEYS)
        if unknown:
            raise _bad(f"{where} 含未知字段：{', '.join(unknown)}")
        name = action.get("name")
        if not isinstance(name, str) or not ACTION_NAME_RE.fullmatch(name):
            raise _bad(f"{where}.name 必须匹配 ^[A-Za-z][A-Za-z0-9_.:-]{{0,63}}$")
        if name in seen:
            raise _bad(f"actions 中存在重复的 name：{name}")
        seen.add(name)
        label = action.get("label")
        if not isinstance(label, str) or not label.strip() or len(label) > 60:
            raise _bad(f"{where}.label 必须是非空字符串（最多 60 字符）")
        fields = action.get("fields")
        if fields is None:
            continue
        if not isinstance(fields, dict) or len(fields) > MAX_ACTION_FIELDS:
            raise _bad(f"{where}.fields 必须是对象（最多 {MAX_ACTION_FIELDS} 个键）")
        for field_key, field_value in fields.items():
            if not isinstance(field_key, str) or not field_key.strip() or len(field_key) > 64:
                raise _bad(f"{where}.fields 的键必须是非空字符串（最多 64 字符）")
            if (
                not isinstance(field_value, str)
                or not field_value.strip()
                or len(field_value) > 120
            ):
                raise _bad(f"{where}.fields[{field_key}] 的值必须是非空字符串（最多 120 字符）")
    return value


def _validate_html(value: Any) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise _bad("html 必须是字符串")
    if len(value) > MAX_HTML_CHARS:
        raise _bad(f"html 过长（最多 {MAX_HTML_CHARS} 字符）")
    return value


def _validate_tags(value: Any) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise _bad("tags 必须是字符串数组")
    tags: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise _bad("tags 必须是字符串数组")
        tag = item.strip()
        if not tag:
            continue
        if len(tag) > MAX_TAG_CHARS:
            raise _bad(f"单个 tag 最长 {MAX_TAG_CHARS} 字符")
        if tag not in tags:
            tags.append(tag)
    if len(tags) > MAX_TAGS:
        raise _bad(f"tags 最多 {MAX_TAGS} 个")
    return tags


def _validate_ttl_seconds(value: Any) -> int | None:
    """Optional page lifetime in seconds: integer in [5, 86400], or None = unset."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise _bad("ttlSeconds 必须是整数")
    if value < MIN_TTL_SECONDS or value > MAX_TTL_SECONDS:
        raise _bad(f"ttlSeconds 必须在 {MIN_TTL_SECONDS} 到 {MAX_TTL_SECONDS} 之间")
    return value


# --------------------------------------------------------------------------- #
# serialization / usage
# --------------------------------------------------------------------------- #


def _doc_ttl_seconds(doc: dict[str, Any]) -> int | None:
    value = doc.get("ttl_seconds")
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _serialize(
    doc: dict[str, Any],
    *,
    used_by: list[str] | None = None,
) -> dict[str, Any]:
    agents = list(used_by or [])
    return {
        "id": str(doc.get("_id") or ""),
        "key": str(doc.get("key") or ""),
        "name": str(doc.get("name") or ""),
        "title": str(doc.get("title") or ""),
        "description": str(doc.get("description") or ""),
        "kind": str(doc.get("kind") or "form"),
        "display": str(doc.get("display") or "inline"),
        "schema": doc.get("schema") if isinstance(doc.get("schema"), dict) else {},
        "actions": list(doc.get("actions") or []),
        "html": str(doc.get("html") or ""),
        "tags": [str(item) for item in (doc.get("tags") or [])],
        "ttlSeconds": _doc_ttl_seconds(doc),
        "layer": str(doc.get("layer") or "L3"),
        "sourceAgent": str(doc.get("source_agent") or ""),
        "version": int(doc.get("version") or 1),
        "createdAt": utc_iso(doc.get("created_at")),
        "updatedAt": utc_iso(doc.get("updated_at")),
        "createdBy": str(doc.get("created_by") or ""),
        "updatedBy": str(doc.get("updated_by") or ""),
        "usageCount": len(agents),
        "usedBy": agents,
    }


async def _page_ids_by_agent(main_id: str) -> dict[str, list[str]]:
    """Map page id -> active agent keys that reference it.

    Both the active agent document's draft ``pages`` and its current published
    snapshot are scanned: an agent can be running on the snapshot even after its
    draft stopped referencing the page.
    """
    db = get_db()
    usage: dict[str, list[str]] = {}
    rows = await db[AGENTS].find(
        {"main_id": main_id, "status": "active"},
        {"_id": 1, "key": 1, "pages": 1, "published_version": 1},
    ).to_list(length=2000)
    for row in rows:
        agent_key = str(row.get("key") or row.get("_id") or "")
        page_ids: set[str] = set()
        for page in row.get("pages") or []:
            if isinstance(page, dict) and str(page.get("id") or "").strip():
                page_ids.add(str(page["id"]))
        version = int(row.get("published_version") or 0)
        if version >= 1:
            version_row = await db[VERSIONS].find_one(
                {"main_id": main_id, "agent_id": str(row.get("_id")), "version": version},
                {"snapshot.pages": 1},
            )
            for page in ((version_row or {}).get("snapshot") or {}).get("pages") or []:
                if isinstance(page, dict) and str(page.get("id") or "").strip():
                    page_ids.add(str(page["id"]))
        for page_id in page_ids:
            bucket = usage.setdefault(page_id, [])
            if agent_key and agent_key not in bucket:
                bucket.append(agent_key)
    for bucket in usage.values():
        bucket.sort()
    return usage


# --------------------------------------------------------------------------- #
# request bodies
# --------------------------------------------------------------------------- #


class UiComponentCreate(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    key: Any
    name: Any
    kind: Any
    title: Any = None
    description: Any = None
    display: Any = None
    schema_: Any = Field(default=None, alias="schema")
    actions: Any = None
    html: Any = None
    tags: Any = None
    ttlSeconds: Any = None
    layer: Any = None
    sourceAgent: Any = None


class UiComponentUpdate(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: Any = None
    key: Any = None
    name: Any = None
    title: Any = None
    description: Any = None
    kind: Any = None
    display: Any = None
    schema_: Any = Field(default=None, alias="schema")
    actions: Any = None
    html: Any = None
    tags: Any = None
    ttlSeconds: Any = None
    layer: Any = None
    sourceAgent: Any = None


class ImportFromAgentPayload(BaseModel):
    agentId: Any


class AiGeneratePayload(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    prompt: str = Field(min_length=1, max_length=4000)
    kind: Any = None
    display: Any = None
    agentId: Any = None
    currentHtml: Any = None
    # Optional "current component" references so an edit keeps its own key;
    # only used to exclude that component from the key-conflict check.
    id: Any = None
    componentId: Any = None
    currentId: Any = None
    currentComponentId: Any = None
    key: Any = None
    currentKey: Any = None


# --------------------------------------------------------------------------- #
# index / lookup helpers
# --------------------------------------------------------------------------- #


async def _ensure_indexes() -> None:
    db = get_db()
    try:
        await db[COLLECTION].create_index(
            [("main_id", 1), ("key", 1)], unique=True, name="ui_components_main_key"
        )
        await db[COLLECTION].create_index(
            [("main_id", 1), ("updated_at", -1)], name="ui_components_main_updated"
        )
    except Exception:  # pragma: no cover - index creation is an optimization
        pass


async def _require_component(main_id: str, component_id: str) -> dict[str, Any]:
    doc = await get_db()[COLLECTION].find_one({"_id": str(component_id), "main_id": main_id})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="组件不存在")
    return doc


def _import_item(doc: dict[str, Any], action: str, reason: str = "") -> dict[str, Any]:
    """Compact component row returned by the agent import endpoint.

    The full document is intentionally not echoed (html can be up to 250 KB);
    the row keeps the fields the component list/card needs plus ``action``.
    """
    item: dict[str, Any] = {
        "id": str(doc.get("_id") or ""),
        "key": str(doc.get("key") or ""),
        "name": str(doc.get("name") or ""),
        "title": str(doc.get("title") or ""),
        "description": str(doc.get("description") or ""),
        "kind": str(doc.get("kind") or "form"),
        "display": str(doc.get("display") or "inline"),
        "ttlSeconds": _doc_ttl_seconds(doc),
        "version": int(doc.get("version") or 1),
        "sourceAgent": str(doc.get("source_agent") or ""),
        "action": action,
    }
    if reason:
        item["reason"] = reason
    return item


# --------------------------------------------------------------------------- #
# AI draft generation (no persistence)
# --------------------------------------------------------------------------- #


class _AiDraftInvalid(RuntimeError):
    """The model returned JSON that did not satisfy the UI component contract."""


_AI_COMPONENT_SYSTEM_PROMPT = """你是 MOVO 后台「UI 组件库」的资深前端工程师。请根据管理员的需求，产出一个可复用的 MOVO UI 组件草稿。
必须只输出一个 JSON object（不要 Markdown 代码围栏、不要任何额外说明），字段固定为：
{"key":"英文短名","name":"中文名称","title":"展示标题","description":"用途说明","kind":"form|component|html","display":"inline|drawer","tags":["标签"],"schema":{"fields":[...]},"actions":[{"name":"动作名","label":"按钮文案","fields":{"payload字段":"中文说明"}}],"html":"<!doctype html>..."}

字段约束：
- key：小写字母开头，只含小写字母、数字、下划线、连字符，2-48 个字符，语义化英文短名（例如 event-checklist）；不要与已有组件 key 重复。
- name：中文名称，1-120 字符；title：展示标题，≤200 字符（留空则同 name）；description：用途说明，≤2000 字符；tags：≤20 个字符串，每个 ≤40 字符。
- kind 只能是 form、component、html；display 只能是 inline 或 drawer。
- schema：必须是 JSON object，可含 fields 数组（≤200 项，每项必须是 object）。表单字段结构如 {"name":"contact","label":"联系人","type":"text","required":true,"placeholder":"…","options":[{"value":"v","label":"显示名"}]}；type 可用 text、textarea、number、date、select、checkbox、file。form 的字段 name 必须与 HTML 提交 values 的键、data-bind 属性一致；select/checkbox 的 options 用 {value,label}。
- actions：动作元数据数组（≤20 项），每项只能包含 name、label、fields 三个键，不得添加其他键。name 以字母开头，只含字母、数字、下划线、点、冒号、连字符，≤64 字符且不能重复；label 是非空中文按钮文案（≤60 字符）；fields 可省略，省略时不要写 null；若提供，必须是不超过 30 个键的对象，每个值都是非空的中文字段说明（≤120 字符），用来把 payload 字段翻译成可读文案。
- html：非空、完整、自包含的单文件 HTML 文档，≤250000 字符；以 <!doctype html> 开头，包含 <html lang="zh-CN">、<head>、<meta charset="utf-8">、<meta name="viewport" content="width=device-width, initial-scale=1">、<style>…</style>、<body> 和 <script>…</script>。CSS 与 JS 全部内联，不引用任何外部资源（不要 CDN、远程字体、远程图片、外链 iframe 或外部脚本）；不发起网络请求；不使用 localStorage、sessionStorage、cookie、IndexedDB；不读取宿主 DOM。总长度不得超过 250000 字符。

HTML 运行环境与契约：
- 运行在 sandbox="allow-scripts allow-forms" 的 opaque-origin iframe 中，与宿主不同源；所有动态文本必须用 textContent / createElement / setAttribute 安全写入 DOM，禁止把数据拼进 innerHTML；不要写死 100vh、不要用 position:fixed 铺满整屏；内容自然排版、宽度自适应，窄屏（≤560px）下按钮换行、图片自适应。
- 视觉：白底卡片、14-16px 圆角、1px 浅色描边、轻阴影；一个主色 + 中性色；正文 14px/1.6，标题 16px；系统字体栈；不依赖外部字体。
- kind=form（表单页）：宿主会向 iframe 发送 {type:"movo:form-init", pageId, data}。HTML 就绪时向 window.parent.postMessage({type:"movo:form-ready"}, "*")，并监听 window 的 message 事件，收到 movo:form-init 后保存 msg.pageId 作为提交用的 PAGE_ID、用 msg.data 预填表单（data 可能为空或缺字段，必须优雅兜底），同时在输入时同步必要状态。用户提交时先做必填校验，再调用 window.parent.postMessage({type:"movo:form-submit", pageId: PAGE_ID, action:"提交动作名", values:{…}, labels:{字段名:"中文标签"}}, "*")；PAGE_ID 必须用最近一次 movo:form-init 消息里的 pageId（只有还没收到 init 时才回退为组件 key），不要只写死 key。values 的键与 schema.fields[].name 对齐；action 用小写英文或下划线短名（如 submit；若管理员需求里指定了动作名则用它）；labels 用中文标签。有文件字段时写 <input type="file" data-bind="字段名">，其 values 可以是空数组，宿主在提交前会把已上传的文件引用填进去。提交后禁用按钮防止重复提交；宿主处理失败时保留输入并给出可重试提示。
- kind=component（自定义组件）：宿主会注入全局 window.MovoComponent（组件脚本顶层即可用，脚本放在 </body> 前），提供 onInit(fn)、getData()、ready()、emit(action, payload)、componentId。用 window.MovoComponent.onInit(function(data){…}) 渲染宿主下发数据（data 可能为空，必须优雅兜底）；不要自己 fetch；用户动作按钮调用 window.MovoComponent.emit("动作名", payload)，动作名必须出现在 actions 中；emit 返回 Promise，形如 {ok:true} 或 {ok:false,error,message}，失败时在组件内显示 res.message 或可读提示。payload 必须可 JSON 序列化（无循环引用、无 BigInt）且尽量小：整条动作消息 ≤8000 字符，只传模板 id、版本号、短文本、选项等小标识，绝不传图片 dataURL、SVG、大段 HTML 或文件内容。不要自己拼接 componentId，由宿主桥处理。高度由宿主自适应，不要自己写死高度。
- kind=html（静态 HTML 模板）：自包含纯展示或轻量本地交互，不依赖宿主桥，不调用 MovoComponent.emit；数据缺省时展示合理空状态。
- 若管理员提供了「当前已有 HTML」，请以它为基线按需求修改，并输出修改后的完整 HTML（不要只输出差异）。
- 只输出一个 JSON object。html 字段里的换行、双引号与反斜杠必须按 JSON 字符串规则正确转义，不要输出 Markdown 代码围栏或解释文字。"""


def _sanitize_component_key(value: Any) -> str:
    """Best-effort cleaning of a model-provided component key to KEY_PATTERN."""
    raw = value.strip().lower() if isinstance(value, str) else ""
    cleaned = re.sub(r"[^a-z0-9_-]+", "-", raw)
    cleaned = re.sub(r"-{2,}", "-", cleaned)
    cleaned = cleaned.strip("-_")
    if not cleaned:
        return ""
    if not cleaned[0].isalpha():
        cleaned = f"ui-{cleaned}"
    cleaned = cleaned[:48].rstrip("-_")
    if len(cleaned) < 2:
        cleaned = f"{cleaned}-ui" if cleaned else ""
    return cleaned if KEY_RE.fullmatch(cleaned) else ""


def _unique_component_key(candidate: Any, taken: set[str]) -> str:
    """Sanitize the model key, then append -2, -3, ... while it conflicts."""
    key = _sanitize_component_key(candidate) or AI_DRAFT_KEY_FALLBACK
    if key not in taken:
        return key
    index = 2
    while True:
        suffix = f"-{index}"
        stem = key[: 48 - len(suffix)].rstrip("-_") or AI_DRAFT_KEY_FALLBACK[: 48 - len(suffix)]
        unique = f"{stem}{suffix}"
        if unique not in taken:
            return unique
        index += 1


def _normalize_ai_draft(
    raw: Any,
    *,
    taken_keys: set[str],
    requested_kind: str | None = None,
    requested_display: str | None = None,
) -> dict[str, Any]:
    """Turn a model JSON object into a validated, normalized draft.

    Raises _AiDraftInvalid (not HTTPException) so the route can report a
    model-side contract failure as 503 instead of blaming the admin's request.
    """
    if not isinstance(raw, dict):
        raise _AiDraftInvalid("模型输出不是 JSON 对象")
    key = _unique_component_key(raw.get("key"), taken_keys)
    try:
        name = _text(raw.get("name"), "name", 120)
        title = _text(raw.get("title"), "title", 200)
        description = _text(raw.get("description"), "description", 2000)
        tags = _validate_tags(raw.get("tags"))
        schema = _validate_schema(raw.get("schema"))
        actions = _validate_actions(raw.get("actions"))
        if requested_kind is not None:
            kind = _validate_kind(requested_kind)
        else:
            raw_kind = raw.get("kind")
            kind = _validate_kind(raw_kind) if raw_kind not in (None, "") else "html"
        if requested_display is not None:
            display = _validate_display(requested_display)
        else:
            raw_display = raw.get("display")
            display = _validate_display(raw_display) if raw_display not in (None, "") else "inline"
        html = raw.get("html")
        if not isinstance(html, str) or not html.strip():
            raise _AiDraftInvalid("html 不能为空")
        html = _validate_html(html)
    except HTTPException as exc:
        raise _AiDraftInvalid(str(exc.detail)) from exc
    name = name or title or key
    title = title or name
    return {
        "key": key,
        "name": name,
        "title": title,
        "description": description,
        "kind": kind,
        "display": display,
        "schema": schema,
        "actions": actions,
        "html": html,
        "tags": tags,
    }


def _build_ai_component_prompt(
    *,
    prompt: str,
    kind: str | None,
    display: str | None,
    existing_keys: list[str],
    current_key: str | None = None,
    current_html: str | None = None,
) -> tuple[str, str]:
    parts: list[str] = [f"管理员需求：\n{prompt}"]
    rules: list[str] = []
    if kind:
        rules.append(f"- kind 必须为：{kind}。")
    if display:
        rules.append(f"- display 必须为：{display}。")
    if current_key:
        rules.append(f"- 正在编辑的已有组件 key：{current_key}；请尽量沿用该 key（其他组件 key 见下方清单）。")
    keys_text = ", ".join(existing_keys[:80]) if existing_keys else "（无）"
    rules.append(
        f"- 当前租户已有的其他组件 key（请避免重复；若仍重复，入库时会自动追加 -2、-3 等后缀）：{keys_text}"
    )
    parts.append("本次生成约束：\n" + "\n".join(rules))
    if current_html and current_html.strip():
        parts.append(
            "当前已有 HTML（请以它为基线按需求修改，输出修改后的完整 HTML；最终仍只输出 JSON）：\n"
            + current_html
        )
    parts.append("请只输出符合上述契约的 JSON object。")
    return _AI_COMPONENT_SYSTEM_PROMPT, "\n\n".join(parts)


def _ai_unavailable(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=detail)



# --------------------------------------------------------------------------- #
# routes
# --------------------------------------------------------------------------- #


@router.get("")
async def list_ui_components(
    q: str | None = Query(default=None),
    kind: str | None = Query(default=None),
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    main_id = _main_id(current_user)
    if kind not in (None, "", "all") and kind not in KINDS:
        raise _bad("kind 只支持 form、component 或 html")
    rows = await get_db()[COLLECTION].find({"main_id": main_id}).sort("updated_at", -1).to_list(length=2000)
    usage = await _page_ids_by_agent(main_id)
    needle = str(q or "").strip().lower()
    items: list[dict[str, Any]] = []
    for doc in rows:
        if kind not in (None, "", "all") and doc.get("kind") != kind:
            continue
        if needle:
            haystack = " ".join(
                [
                    str(doc.get("key") or ""),
                    str(doc.get("name") or ""),
                    str(doc.get("title") or ""),
                    str(doc.get("description") or ""),
                    " ".join(str(tag) for tag in (doc.get("tags") or [])),
                ]
            ).lower()
            if needle not in haystack:
                continue
        items.append(_serialize(doc, used_by=usage.get(str(doc.get("key") or ""), [])))
    return {"items": items, "total": len(items)}


@router.post("/import-from-agent")
async def import_ui_components_from_agent(
    payload: ImportFromAgentPayload,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    main_id = _main_id(current_user)
    username = _username(current_user)
    db = get_db()
    raw_agent_id = payload.agentId
    if not isinstance(raw_agent_id, str) or not raw_agent_id.strip():
        raise _bad("agentId 不能为空")
    agent_id_or_key = raw_agent_id.strip()
    agent = await db[AGENTS].find_one(
        {"main_id": main_id, "$or": [{"_id": agent_id_or_key}, {"key": agent_id_or_key}]}
    )
    if agent is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="业务 Agent 不存在")
    await _ensure_indexes()

    # Prefer the current published snapshot (what conversations actually run),
    # falling back to the draft pages for a never-published agent.
    pages: Any = agent.get("pages") or []
    source = "draft"
    version = int(agent.get("published_version") or 0)
    if version >= 1:
        version_row = await db[VERSIONS].find_one(
            {"main_id": main_id, "agent_id": str(agent.get("_id")), "version": version},
            {"snapshot.pages": 1},
        )
        snapshot_pages = ((version_row or {}).get("snapshot") or {}).get("pages")
        if isinstance(snapshot_pages, list):
            pages = snapshot_pages
            source = "published"
    if not isinstance(pages, list):
        pages = []

    existing_docs = {
        str(row.get("key") or ""): row
        for row in await db[COLLECTION].find(
            {"main_id": main_id},
            {"_id": 1, "key": 1, "name": 1, "title": 1, "description": 1, "kind": 1,
             "display": 1, "ttl_seconds": 1, "version": 1, "source_agent": 1},
        ).to_list(length=5000)
    }
    agent_key = str(agent.get("key") or "")
    imported = 0
    skipped = 0
    items: list[dict[str, Any]] = []
    for page in pages:
        if not isinstance(page, dict):
            skipped += 1
            items.append({"key": "", "action": "skipped", "reason": "page 不是对象"})
            continue
        raw_key = str(page.get("id") or "").strip()
        if not raw_key or not KEY_RE.fullmatch(raw_key):
            skipped += 1
            items.append({"key": raw_key, "action": "skipped", "reason": f"page id 必须匹配 {KEY_PATTERN}"})
            continue
        if raw_key in existing_docs:
            skipped += 1
            items.append(_import_item(existing_docs[raw_key], "skipped", "exists"))
            continue
        title = _text(page.get("title"), "title", 200) or raw_key
        raw_kind = str(page.get("kind") or "form")
        if raw_kind == "form":
            kind = "form"
        elif raw_kind == "component":
            kind = "component"
        else:
            kind = "html"
        try:
            display = _validate_display(page.get("display") if page.get("display") is not None else "inline")
            schema = _validate_schema(page.get("schema"))
            actions = _validate_actions(page.get("actions"))
            html = _validate_html(page.get("html"))
            tags = _validate_tags(page.get("tags"))
            description = _text(page.get("description"), "description", 2000)
            ttl_seconds = _validate_ttl_seconds(page.get("ttlSeconds"))
        except HTTPException as exc:
            skipped += 1
            items.append({"key": raw_key, "action": "skipped", "reason": str(exc.detail)})
            continue
        now = _now()
        doc = {
            "_id": uuid.uuid4().hex,
            "main_id": main_id,
            "key": raw_key,
            "name": title,
            "title": title,
            "description": description,
            "kind": kind,
            "display": display,
            "schema": schema,
            "actions": actions,
            "html": html,
            "tags": tags,
            "ttl_seconds": ttl_seconds,
            "layer": "L3",
            "source_agent": agent_key,
            "version": 1,
            "created_at": now,
            "updated_at": now,
            "created_by": username,
            "updated_by": username,
        }
        try:
            await db[COLLECTION].insert_one(doc)
        except DuplicateKeyError:
            skipped += 1
            duplicate = await db[COLLECTION].find_one({"main_id": main_id, "key": raw_key})
            items.append(
                _import_item(duplicate, "skipped", "exists")
                if duplicate is not None
                else {"key": raw_key, "action": "skipped", "reason": "exists"}
            )
            continue
        existing_docs[raw_key] = doc
        imported += 1
        items.append(_import_item(doc, "imported"))
    return {
        "agentId": str(agent.get("_id") or ""),
        "agentKey": agent_key,
        "source": source,
        "publishedVersion": version,
        "imported": imported,
        "updated": 0,
        "skipped": skipped,
        "items": items,
    }


@router.post("/ai-generate")
async def ai_generate_ui_component(
    payload: AiGeneratePayload,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    """Generate a UI component draft from a natural-language prompt.

    The draft is validated and normalized but never persisted; the admin still
    has to save it via POST /ui-components. When no chat model is available or
    the model call/parse/contract check fails, answer 503 with a readable
    Chinese reason (never a made-up fallback template).
    """
    main_id = _main_id(current_user)
    prompt_text = payload.prompt.strip()
    if not prompt_text:
        raise _bad("prompt 不能为空")
    requested_kind = _validate_kind(payload.kind) if payload.kind not in (None, "") else None
    requested_display = (
        _validate_display(payload.display) if payload.display not in (None, "") else None
    )
    current_html = payload.currentHtml
    if current_html is not None:
        if not isinstance(current_html, str):
            raise _bad("currentHtml 必须是字符串")
        if len(current_html) > MAX_HTML_CHARS:
            raise _bad(f"currentHtml 过长（最多 {MAX_HTML_CHARS} 字符）")

    # Optional references to the component being edited: its own key may be
    # reused without getting a -2 suffix.
    current_ids = {
        str(value).strip()
        for value in (payload.id, payload.componentId, payload.currentId, payload.currentComponentId)
        if value is not None and str(value).strip()
    }
    current_keys = {
        str(value).strip()
        for value in (payload.key, payload.currentKey)
        if value is not None and str(value).strip()
    }
    rows = await get_db()[COLLECTION].find(
        {"main_id": main_id}, {"_id": 1, "key": 1}
    ).to_list(length=50000)
    taken_keys: set[str] = set()
    current_key = ""
    for row in rows:
        if not isinstance(row, dict):
            continue
        row_key = str(row.get("key") or "")
        if not row_key:
            continue
        is_current = row_key in current_keys or str(row.get("_id") or "") in current_ids
        if is_current:
            current_key = current_key or row_key
            continue
        taken_keys.add(row_key)

    config, unavailable_reason = await _resolve_chat_model(main_id)
    if config is None:
        raise _ai_unavailable(
            f"AI 生成暂不可用：{unavailable_reason or '未找到当前租户可用的对话模型'}。"
            "请先在模型管理中配置并启用默认对话模型。"
        )
    model_info = {
        "name": config["model_name"],
        "displayName": config["display_name"],
        "instanceId": config["instance_id"],
    }
    system, user = _build_ai_component_prompt(
        prompt=prompt_text,
        kind=requested_kind,
        display=requested_display,
        existing_keys=sorted(taken_keys),
        current_key=current_key or None,
        current_html=current_html,
    )
    try:
        text = await _call_chat_completions(
            config, system, user, max_tokens=AI_MAX_TOKENS, timeout_s=AI_TIMEOUT_SECONDS
        )
        raw = _extract_json_object(text)
    except (
        ModelCallError,
        SuggestionInvalid,
        httpx.HTTPError,
        TimeoutError,
        OSError,
        ValueError,
    ) as exc:
        reason = str(exc).strip()[:200] or "未知错误"
        raise _ai_unavailable(
            f"AI 生成失败：模型调用或解析失败（{reason}），请稍后重试或检查默认对话模型配置。"
        ) from exc
    try:
        draft = _normalize_ai_draft(
            raw,
            taken_keys=taken_keys,
            requested_kind=requested_kind,
            requested_display=requested_display,
        )
    except _AiDraftInvalid as exc:
        reason = str(exc).strip()[:300] or "未知错误"
        raise _ai_unavailable(f"AI 生成失败：模型返回的组件不符合契约（{reason}），请重试。") from exc
    return {"ok": True, "draft": draft, "model": model_info}


@router.post("/import")
async def import_ui_component(
    payload: dict[str, Any] = Body(...),
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    """Import one component from an exported bundle or a bare HTML definition.

    Body A: {format: "movo-ui-component@1", component: {...}, overwrite?: bool}
    Body B: {html, key, name, title?, description?, kind? = "html",
             display? = "inline", schema?, actions?, tags?, ttlSeconds?,
             overwrite?: bool}
    Existing keys are updated (version + 1) only when overwrite is true,
    otherwise 409 "组件 key 已存在".
    """
    main_id = _main_id(current_user)
    username = _username(current_user)
    raw_overwrite = payload.get("overwrite")
    if raw_overwrite is None:
        overwrite = False
    elif isinstance(raw_overwrite, bool):
        overwrite = raw_overwrite
    else:
        raise _bad("overwrite 必须是布尔值")

    if "format" in payload or "component" in payload:
        if payload.get("format") != EXPORT_FORMAT:
            raise _bad(f"format 只支持 {EXPORT_FORMAT}")
        source = payload.get("component")
        if not isinstance(source, dict):
            raise _bad("component 必须是对象")
        default_kind: str | None = None
    else:
        source = payload
        default_kind = "html"

    key = _validate_key(source.get("key"))
    name = _text(source.get("name"), "name", 120, required=True)
    title = _text(source.get("title"), "title", 200) or name
    description = _text(source.get("description"), "description", 2000)
    kind_value = source.get("kind")
    if kind_value in (None, "") and default_kind is not None:
        kind_value = default_kind
    kind = _validate_kind(kind_value)
    display = _validate_display(source.get("display"))
    schema = _validate_schema(source.get("schema"))
    actions = _validate_actions(source.get("actions"))
    html = _validate_html(source.get("html"))
    tags = _validate_tags(source.get("tags"))
    ttl_seconds = _validate_ttl_seconds(source.get("ttlSeconds"))

    db = get_db()
    await _ensure_indexes()
    existing = await db[COLLECTION].find_one({"main_id": main_id, "key": key})
    if existing is not None and not overwrite:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="组件 key 已存在")

    now = _now()
    fields: dict[str, Any] = {
        "name": name,
        "title": title,
        "description": description,
        "kind": kind,
        "display": display,
        "schema": schema,
        "actions": actions,
        "html": html,
        "tags": tags,
        "ttl_seconds": ttl_seconds,
    }
    imported = 0
    updated = 0

    async def _overwrite(existing_doc: dict[str, Any]) -> dict[str, Any]:
        update = {
            **fields,
            "version": int(existing_doc.get("version") or 1) + 1,
            "updated_at": now,
            "updated_by": username,
        }
        result = await db[COLLECTION].update_one(
            {"_id": existing_doc.get("_id"), "main_id": main_id}, {"$set": update}
        )
        fresh = await db[COLLECTION].find_one(
            {"_id": existing_doc.get("_id"), "main_id": main_id}
        )
        if not result.matched_count or fresh is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="组件不存在")
        return fresh

    if existing is not None:
        doc = await _overwrite(existing)
        updated = 1
    else:
        doc = {
            "_id": uuid.uuid4().hex,
            "main_id": main_id,
            "key": key,
            **fields,
            "layer": "L3",
            "source_agent": "",
            "version": 1,
            "created_at": now,
            "updated_at": now,
            "created_by": username,
            "updated_by": username,
        }
        try:
            await db[COLLECTION].insert_one(doc)
            imported = 1
        except DuplicateKeyError:
            # A concurrent import created the same key between find_one and insert.
            existing = await db[COLLECTION].find_one({"main_id": main_id, "key": key})
            if existing is None or not overwrite:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="组件 key 已存在")
            doc = await _overwrite(existing)
            updated = 1

    usage = await _page_ids_by_agent(main_id)
    return {
        "imported": imported,
        "updated": updated,
        "skipped": 0,
        "items": [_serialize(doc, used_by=usage.get(key, []))],
    }


@router.get("/{component_id}/export")
async def export_ui_component(
    component_id: str,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    """Export one component as a portable bundle (no id / usage / layer)."""
    main_id = _main_id(current_user)
    doc = await _require_component(main_id, component_id)
    return {
        "format": EXPORT_FORMAT,
        "exportedAt": utc_iso(_now()),
        "component": {
            "key": str(doc.get("key") or ""),
            "name": str(doc.get("name") or ""),
            "title": str(doc.get("title") or ""),
            "description": str(doc.get("description") or ""),
            "kind": str(doc.get("kind") or "form"),
            "display": str(doc.get("display") or "inline"),
            "schema": doc.get("schema") if isinstance(doc.get("schema"), dict) else {},
            "actions": list(doc.get("actions") or []),
            "html": str(doc.get("html") or ""),
            "tags": [str(item) for item in (doc.get("tags") or [])],
            "ttlSeconds": _doc_ttl_seconds(doc),
        },
    }


@router.get("/{component_id}")
async def get_ui_component(
    component_id: str,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    main_id = _main_id(current_user)
    doc = await _require_component(main_id, component_id)
    usage = await _page_ids_by_agent(main_id)
    return _serialize(doc, used_by=usage.get(str(doc.get("key") or ""), []))


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_ui_component(
    payload: UiComponentCreate,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    main_id = _main_id(current_user)
    username = _username(current_user)
    db = get_db()
    data = payload.model_dump(exclude_unset=True)
    key = _validate_key(data.get("key"))
    name = _text(data.get("name"), "name", 120, required=True)
    kind = _validate_kind(data.get("kind"))
    title = _text(data.get("title"), "title", 200) or name
    doc = {
        "_id": uuid.uuid4().hex,
        "main_id": main_id,
        "key": key,
        "name": name,
        "title": title,
        "description": _text(data.get("description"), "description", 2000),
        "kind": kind,
        "display": _validate_display(data.get("display") if "display" in data else "inline"),
        "schema": _validate_schema(data.get("schema_") if "schema_" in data else {}),
        "actions": _validate_actions(data.get("actions") if "actions" in data else []),
        "html": _validate_html(data.get("html") if "html" in data else ""),
        "tags": _validate_tags(data.get("tags") if "tags" in data else []),
        "ttl_seconds": _validate_ttl_seconds(data.get("ttlSeconds") if "ttlSeconds" in data else None),
        "layer": _validate_layer(data.get("layer")),
        "source_agent": _text(data.get("sourceAgent"), "sourceAgent", 64),
        "version": 1,
        "created_at": _now(),
        "updated_at": _now(),
        "created_by": username,
        "updated_by": username,
    }
    await _ensure_indexes()
    if await db[COLLECTION].find_one({"main_id": main_id, "key": key}, {"_id": 1}):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="组件 key 已存在")
    try:
        await db[COLLECTION].insert_one(doc)
    except DuplicateKeyError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="组件 key 已存在") from exc
    usage = await _page_ids_by_agent(main_id)
    return _serialize(doc, used_by=usage.get(key, []))


@router.put("/{component_id}")
async def update_ui_component(
    component_id: str,
    payload: UiComponentUpdate,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    main_id = _main_id(current_user)
    username = _username(current_user)
    db = get_db()
    existing = await _require_component(main_id, component_id)
    data = payload.model_dump(exclude_unset=True)
    if "id" in data and data.get("id") not in (None, ""):
        if str(data.get("id")) != str(existing.get("_id")):
            raise _bad("不可修改组件 id")
    if "key" in data and data.get("key") not in (None, ""):
        if _text(data.get("key"), "key", 48) != str(existing.get("key") or ""):
            raise _bad("不可修改组件 key")
    update: dict[str, Any] = {}
    if "kind" in data and data.get("kind") is not None:
        update["kind"] = _validate_kind(data.get("kind"))
    if "name" in data:
        update["name"] = _text(data.get("name"), "name", 120, required=True)
    if "title" in data:
        title = _text(data.get("title"), "title", 200)
        update["title"] = title or update.get("name") or str(existing.get("name") or "")
    if "description" in data:
        update["description"] = _text(data.get("description"), "description", 2000)
    if "display" in data and data.get("display") is not None:
        update["display"] = _validate_display(data.get("display"))
    if "schema_" in data:
        update["schema"] = _validate_schema(data.get("schema_"))
    if "actions" in data:
        update["actions"] = _validate_actions(data.get("actions"))
    if "html" in data:
        update["html"] = _validate_html(data.get("html"))
    if "tags" in data:
        update["tags"] = _validate_tags(data.get("tags"))
    if "ttlSeconds" in data:
        update["ttl_seconds"] = _validate_ttl_seconds(data.get("ttlSeconds"))
    if "layer" in data and data.get("layer") not in (None, ""):
        update["layer"] = _validate_layer(data.get("layer"))
    if "sourceAgent" in data:
        update["source_agent"] = _text(data.get("sourceAgent"), "sourceAgent", 64)

    update["version"] = int(existing.get("version") or 1) + 1
    update["updated_at"] = _now()
    update["updated_by"] = username
    result = await db[COLLECTION].update_one(
        {"_id": str(component_id), "main_id": main_id}, {"$set": update}
    )
    if not result.matched_count:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="组件不存在")
    fresh = await db[COLLECTION].find_one({"_id": str(component_id), "main_id": main_id})
    usage = await _page_ids_by_agent(main_id)
    return _serialize(fresh or existing, used_by=usage.get(str((fresh or existing).get("key") or ""), []))


@router.delete("/{component_id}")
async def delete_ui_component(
    component_id: str,
    current_user: dict = Depends(get_current_admin_user),
) -> Any:
    main_id = _main_id(current_user)
    doc = await _require_component(main_id, component_id)
    key = str(doc.get("key") or "")
    usage = await _page_ids_by_agent(main_id)
    agents = usage.get(key, [])
    if agents:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={"detail": "组件被 Agent 引用", "agents": agents},
        )
    result = await get_db()[COLLECTION].delete_one({"_id": str(component_id), "main_id": main_id})
    if not result.deleted_count:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="组件不存在")
    return {"deleted": True, "id": str(component_id), "key": key}
