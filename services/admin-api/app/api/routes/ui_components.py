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

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from pymongo.errors import DuplicateKeyError

from app.api.deps import get_current_admin_user
from app.api.time_utils import utc_iso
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


# --------------------------------------------------------------------------- #
# serialization / usage
# --------------------------------------------------------------------------- #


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
    layer: Any = None
    sourceAgent: Any = None


class ImportFromAgentPayload(BaseModel):
    agentId: Any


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
        "version": int(doc.get("version") or 1),
        "sourceAgent": str(doc.get("source_agent") or ""),
        "action": action,
    }
    if reason:
        item["reason"] = reason
    return item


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
             "display": 1, "version": 1, "source_agent": 1},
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
