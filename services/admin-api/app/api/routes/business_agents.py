"""Business sub-agents: configurable business-scoped agent profiles.

A business agent is a published, versioned configuration layered on top of the
shared enterprise chat runtime: its own instructions, skills, tool allowlist,
knowledge scope, model default, message-card/theme hints, the installed DSH
plugins it may load and the list of other business agents it may delegate to
(business chaining).

``pluginIds`` binds the agent to installed DSH plugins (installation ids from
the tenant's ``dsh_plugin_installations``). An empty list keeps the previous
behaviour: every enabled plugin is available to the agent's conversations.
"""
from __future__ import annotations

import datetime
import json
import re
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from bson import ObjectId

from app.api.deps import get_current_admin_user
from app.core.db import get_db

router = APIRouter()

AGENTS = "business_agents"
VERSIONS = "business_agent_versions"
PLUGINS = "dsh_plugin_installations"

KEY_RE = re.compile(r"^[a-z][a-z0-9_-]{1,47}$")
MAX_INSTRUCTIONS = 20000

# Interaction page extensions + declarative flows (t95-design §2.4 / §7, t96-design §5).
PAGE_TTL_MIN, PAGE_TTL_MAX = 5, 86400
FIELD_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]{0,63}$")
FIELD_TYPES = frozenset({"text", "select", "textarea", "number", "date", "checkbox", "file"})
# T-0098 §4.1: options for a ``type: file`` schema field.
FILE_FIELD_OPTION_KEYS = frozenset({"maxFiles", "maxSizeMb", "accept"})
MAX_FIELD_FILES = 10  # options.maxFiles default 1
MAX_FIELD_FILE_MB = 50  # options.maxSizeMb default 10 (upload endpoint hard cap is 20)
MAX_FIELD_ACCEPT_ITEMS = 50
_FIELD_ACCEPT_EXT_RE = re.compile(r"^\.[A-Za-z0-9]{1,16}$")
_FIELD_ACCEPT_MIME_RE = re.compile(r"^[a-z0-9][a-z0-9!#$&^_.+-]*/(\*|[a-z0-9][a-z0-9!#$&^_.+-]*)$")
FLOW_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{1,47}$")
FLOW_STEP_TYPES = frozenset({"open_form", "job", "artifact", "custom"})
# T-0099 §2.1: pages are either form pages (default, unchanged validation) or
# reusable custom HTML components rendered inline by ``custom.<name>`` directives.
PAGE_ID_PATTERN = r"^[a-z][a-z0-9_-]{1,47}$"
PAGE_KINDS = ("form", "component")
COMPONENT_HTML_MAX_CHARS = 250_000
MAX_PAGE_TITLE_CHARS = 200
MAX_STEP_TITLE_CHARS = 100
MAX_CONFIG_BYTES = 2_000_000  # pages + flows total (compact JSON, UTF-8 bytes)
MAX_SCHEMA_BYTES = 64_000
# T-0101: component-page action metadata (labels for host-rendered buttons).
PAGE_ACTION_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.:-]{0,63}$")
MAX_PAGE_ACTIONS = 20
MAX_PAGE_ACTION_LABEL_CHARS = 60
MAX_PAGE_ACTION_FIELDS = 30
MAX_PAGE_ACTION_FIELD_KEY_CHARS = 64
MAX_PAGE_ACTION_FIELD_VALUE_CHARS = 120
PAGE_ACTION_KEYS = frozenset({"name", "label", "fields"})

# Declarative uiBindings (T-0098 §2): tool result JSON -> movo.ui directive.
# The tool name is the compiled runtime tool name (payload.name), which follows
# the ToolProfileDefinition name pattern. Bindings are validated at publish time
# and frozen into the version snapshot; old agents default to [].
UI_BINDING_TOOL_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_]{0,127}$")
UI_DIRECTIVE_TYPE_RE = re.compile(
    r"^(open_form|job|artifact|custom\.[A-Za-z0-9_-][A-Za-z0-9_.-]{0,63})$"
)
MAX_UI_BINDINGS = 50
MAX_UI_BINDING_CHARS = 64_000
MAX_UI_PATH_CHARS = 512
FORBIDDEN_UI_PATH_SEGMENTS = frozenset({"__proto__", "constructor", "prototype"})


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


class SubAgentBinding(BaseModel):
    key: str = Field(min_length=1, max_length=48)
    description: str = Field(default="", max_length=500)


class BusinessAgentPayload(BaseModel):
    key: str = Field(min_length=2, max_length=48)
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    icon: str = Field(default="", max_length=200)
    themeId: str = Field(default="", max_length=64)
    instructions: str = Field(default="", max_length=MAX_INSTRUCTIONS)
    skillIds: list[str] = Field(default_factory=list, max_length=50)
    defaultSkillId: str = Field(default="", max_length=128)
    knowledgeBaseIds: list[str] = Field(default_factory=list, max_length=100)
    knowledgeQaEnabled: bool = False
    modelInstanceId: str = Field(default="", max_length=128)
    toolAllowlist: list[str] = Field(default_factory=list, max_length=200)
    toolApproval: list[str] = Field(default_factory=list, max_length=200)
    pluginIds: list[str] = Field(default_factory=list, max_length=50)
    subAgents: list[SubAgentBinding] = Field(default_factory=list, max_length=20)
    cards: list[dict[str, Any]] = Field(default_factory=list, max_length=50)
    entry: dict[str, Any] = Field(default_factory=dict)
    # Agent-bound interaction pages: self-contained HTML surfaced in the chat
    # right-hand drawer (placeholder form -> submit -> agent turn).
    pages: list[dict[str, Any]] = Field(default_factory=list, max_length=20)
    # Declarative capability list: [{id, title, steps:[{type:"open_form",pageId}|{type:"job"}]}].
    flows: list[dict[str, Any]] = Field(default_factory=list, max_length=50)
    # Declarative UI mapping: [{tool, when?, ui:{...}}] — business JSON -> movo.ui.
    uiBindings: list[dict[str, Any]] = Field(default_factory=list, max_length=MAX_UI_BINDINGS)
    # Business agents mainly do intent routing and tool orchestration, so new
    # agents default to the lowest reasoning level (thinking off). The value is
    # honored only when the chosen model exposes matching reasoning choices.
    reasoningLevel: str = Field(default="off", max_length=16, pattern=r"^[a-z]{0,16}$")


class BusinessAgentPatch(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    icon: str | None = Field(default=None, max_length=200)
    themeId: str | None = Field(default=None, max_length=64)
    instructions: str | None = Field(default=None, max_length=MAX_INSTRUCTIONS)
    skillIds: list[str] | None = Field(default=None, max_length=50)
    defaultSkillId: str | None = Field(default=None, max_length=128)
    knowledgeBaseIds: list[str] | None = Field(default=None, max_length=100)
    knowledgeQaEnabled: bool | None = None
    modelInstanceId: str | None = Field(default=None, max_length=128)
    toolAllowlist: list[str] | None = Field(default=None, max_length=200)
    toolApproval: list[str] | None = Field(default=None, max_length=200)
    pluginIds: list[str] | None = Field(default=None, max_length=50)
    subAgents: list[SubAgentBinding] | None = Field(default=None, max_length=20)
    cards: list[dict[str, Any]] | None = Field(default=None, max_length=50)
    entry: dict[str, Any] | None = None
    pages: list[dict[str, Any]] | None = Field(default=None, max_length=20)
    flows: list[dict[str, Any]] | None = Field(default=None, max_length=50)
    uiBindings: list[dict[str, Any]] | None = Field(default=None, max_length=MAX_UI_BINDINGS)
    reasoningLevel: str | None = Field(default=None, max_length=16, pattern=r"^[a-z]{0,16}$")


def _main_id(user: dict) -> str:
    return str(user.get("main_id") or "default")


def _serialize(doc: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(doc.get("_id")),
        "key": doc.get("key", ""),
        "name": doc.get("name", ""),
        "description": doc.get("description", ""),
        "icon": doc.get("icon", ""),
        "themeId": doc.get("theme_id", ""),
        "instructions": doc.get("instructions", ""),
        "skillIds": list(doc.get("skill_ids") or []),
        "defaultSkillId": doc.get("default_skill_id", ""),
        "knowledgeBaseIds": list(doc.get("knowledge_base_ids") or []),
        "knowledgeQaEnabled": bool(doc.get("knowledge_qa_enabled")),
        "modelInstanceId": doc.get("model_instance_id", ""),
        "toolAllowlist": list(doc.get("tool_allowlist") or []),
        "toolApproval": list(doc.get("tool_approval") or []),
        "pluginIds": list(doc.get("plugin_ids") or []),
        "subAgents": list(doc.get("sub_agents") or []),
        "cards": list(doc.get("cards") or []),
        "entry": dict(doc.get("entry") or {}),
        "pages": list(doc.get("pages") or []),
        "flows": list(doc.get("flows") or []),
        "uiBindings": list(doc.get("ui_bindings") or []),
        "reasoningLevel": doc.get("reasoning_level", ""),
        "status": doc.get("status", "draft"),
        "draftRevision": int(doc.get("draft_revision") or 1),
        "publishedVersion": int(doc.get("published_version") or 0),
        "publishedAt": doc.get("published_at").isoformat() if doc.get("published_at") else "",
        "createdAt": doc.get("created_at").isoformat() if doc.get("created_at") else "",
        "updatedAt": doc.get("updated_at").isoformat() if doc.get("updated_at") else "",
        "createdBy": doc.get("created_by", ""),
        "updatedBy": doc.get("updated_by", ""),
    }


def _doc_fields(payload: BusinessAgentPayload) -> dict[str, Any]:
    return {
        "key": payload.key.strip(),
        "name": payload.name.strip(),
        "description": payload.description.strip(),
        "icon": payload.icon.strip(),
        "theme_id": payload.themeId.strip(),
        "instructions": payload.instructions.strip(),
        "skill_ids": list(dict.fromkeys(payload.skillIds)),
        "default_skill_id": payload.defaultSkillId.strip(),
        "knowledge_base_ids": list(dict.fromkeys(payload.knowledgeBaseIds)),
        "knowledge_qa_enabled": bool(payload.knowledgeQaEnabled),
        "model_instance_id": payload.modelInstanceId.strip(),
        "tool_allowlist": list(dict.fromkeys(t.strip() for t in payload.toolAllowlist if t.strip())),
        "tool_approval": list(dict.fromkeys(t.strip() for t in payload.toolApproval if t.strip())),
        "sub_agents": [
            {"key": item.key.strip(), "description": item.description.strip()}
            for item in payload.subAgents
        ],
        "cards": list(payload.cards),
        "entry": dict(payload.entry),
        "pages": [dict(page) for page in payload.pages],
        "flows": [dict(flow) for flow in payload.flows],
        "ui_bindings": [dict(binding) for binding in payload.uiBindings],
        "reasoning_level": payload.reasoningLevel.strip(),
    }


async def _find_agent(main_id: str, agent_id: str) -> dict[str, Any] | None:
    return await get_db()[AGENTS].find_one({"_id": agent_id, "main_id": main_id})


async def _validate_plugin_ids(main_id: str, raw_ids: list[str]) -> list[str]:
    """Normalize and tenant-validate bound DSH plugin installation ids.

    Every id must exist in the tenant's ``dsh_plugin_installations`` (the same
    rows the admin plugin list shows). Unknown ids — including ids that belong
    to another tenant — are rejected with 400. Enabled / availability state is
    deliberately not checked here: a bound plugin that is later disabled or
    becomes unavailable is simply absent from the compiled runtime profile.
    """
    ids = list(dict.fromkeys(str(item).strip() for item in raw_ids if str(item).strip()))
    if not ids:
        return []
    object_ids = [ObjectId(item) for item in ids if ObjectId.is_valid(item)]
    found: set[str] = set()
    if object_ids:
        cursor = get_db()[PLUGINS].find(
            {"_id": {"$in": object_ids}, "main_id": main_id, "engine": "dsh"},
            {"_id": 1},
        )
        async for row in cursor:
            found.add(str(row["_id"]))
    unknown = [item for item in ids if item not in found]
    if unknown:
        raise HTTPException(status_code=400, detail=f"unknown plugin id: {', '.join(unknown)}")
    return ids


async def _require_agent(main_id: str, agent_id: str) -> dict[str, Any]:
    doc = await _find_agent(main_id, agent_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="business agent not found")
    return doc


async def _validate_graph(main_id: str, key: str, sub_keys: list[str]) -> None:
    """Reject self-binding, unknown targets, unpublished targets and cycles."""
    db = get_db()
    for target in sub_keys:
        if target == key:
            raise HTTPException(status_code=400, detail="a business agent cannot bind itself")
        other = await db[AGENTS].find_one({"main_id": main_id, "key": target})
        if other is None:
            raise HTTPException(status_code=400, detail=f"bound business agent not found: {target}")
        if int(other.get("published_version") or 0) < 1 or other.get("status") != "active":
            raise HTTPException(status_code=400, detail=f"bound business agent is not published: {target}")
    # cycle check over the tenant graph, using the proposed edges for `key`
    edges: dict[str, list[str]] = {}
    cursor = db[AGENTS].find({"main_id": main_id}, {"key": 1, "sub_agents": 1})
    async for row in cursor:
        edges[str(row.get("key"))] = [str(x.get("key")) for x in (row.get("sub_agents") or []) if x.get("key")]
    edges[key] = list(sub_keys)

    def visit(node: str, stack: set[str]) -> bool:
        if node in stack:
            return True
        stack.add(node)
        for nxt in edges.get(node, []):
            if visit(nxt, stack):
                return True
        stack.discard(node)
        return False

    if visit(key, set()):
        raise HTTPException(status_code=400, detail="sub-agent binding would create a cycle")


async def _resolve_skill_pins(db, main_id: str, doc: dict[str, Any]) -> list[dict[str, Any]]:
    """Pin the exact Skill release of every bound Skill at publish time.

    The agent version then carries its Skill versions: rolling the agent back to
    an older version also resolves those Skills to the releases it was published
    with (the runtime compiles the pinned release, not whatever is live now).
    """
    ids = [str(x).strip() for x in (doc.get("skill_ids") or []) if str(x).strip()]
    default = str(doc.get("default_skill_id") or "").strip()
    if default and default not in ids:
        ids.append(default)
    pins: list[dict[str, Any]] = []
    for sid in ids:
        row = await db.skills.find_one({"_id": sid, "main_id": main_id})
        if row is None:
            raise HTTPException(status_code=400, detail=f"bound skill not found: {sid}")
        version = str(row.get("published_version") or "")
        if not version:
            raise HTTPException(status_code=400, detail=f"bound skill is not published: {sid}")
        pins.append({"skillId": sid, "version": version, "digest": str(row.get("published_digest") or ""),
                     "name": str(row.get("name") or "")})
    return pins


def _validate_file_field_options(pid: str, name: str, options: Any) -> None:
    """Validate ``options`` for a ``type: file`` schema field (T-0098 §4.1)."""
    if options is None:
        return
    if not isinstance(options, dict):
        raise HTTPException(status_code=400, detail=f"page {pid} schema file field {name} options must be an object")
    unknown = sorted(str(key) for key in options.keys() if key not in FILE_FIELD_OPTION_KEYS)
    if unknown:
        raise HTTPException(
            status_code=400,
            detail=f"page {pid} schema file field {name} has unknown options: {', '.join(unknown)}",
        )
    if "maxFiles" in options:
        value = options.get("maxFiles")
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MAX_FIELD_FILES:
            raise HTTPException(
                status_code=400,
                detail=f"page {pid} schema file field {name} options.maxFiles must be an integer between 1 and {MAX_FIELD_FILES}",
            )
    if "maxSizeMb" in options:
        value = options.get("maxSizeMb")
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MAX_FIELD_FILE_MB:
            raise HTTPException(
                status_code=400,
                detail=f"page {pid} schema file field {name} options.maxSizeMb must be an integer between 1 and {MAX_FIELD_FILE_MB}",
            )
    if "accept" in options:
        accept = options.get("accept")
        if not isinstance(accept, list) or len(accept) > MAX_FIELD_ACCEPT_ITEMS:
            raise HTTPException(
                status_code=400,
                detail=f"page {pid} schema file field {name} options.accept must be an array (max {MAX_FIELD_ACCEPT_ITEMS})",
            )
        for item in accept:
            if (
                not isinstance(item, str)
                or not item
                or len(item) > 100
                or not (_FIELD_ACCEPT_EXT_RE.match(item) or _FIELD_ACCEPT_MIME_RE.match(item.lower()))
            ):
                raise HTTPException(
                    status_code=400,
                    detail=f"page {pid} schema file field {name} options.accept entries must be extensions like .pdf or mime types like image/*",
                )


def _validate_page_schema(pid: str, schema: Any) -> None:
    """Validate an optional page ``schema`` (field descriptors for submission checks)."""
    if not isinstance(schema, dict):
        raise HTTPException(status_code=400, detail=f"page {pid} schema must be an object")
    fields = schema.get("fields")
    if not isinstance(fields, list) or len(fields) > 200:
        raise HTTPException(status_code=400, detail=f"page {pid} schema.fields must be an array (max 200)")
    seen: set[str] = set()
    for field in fields:
        if not isinstance(field, dict):
            raise HTTPException(status_code=400, detail=f"page {pid} schema fields must be objects")
        name = field.get("name")
        if not isinstance(name, str) or not FIELD_NAME_RE.match(name):
            raise HTTPException(status_code=400, detail=f"page {pid} schema field name is invalid")
        if name in seen:
            raise HTTPException(status_code=400, detail=f"page {pid} has duplicate schema field: {name}")
        seen.add(name)
        label = field.get("label")
        if not isinstance(label, str) or not label.strip() or len(label) > 120:
            raise HTTPException(status_code=400, detail=f"page {pid} schema field {name} needs a label")
        if field.get("type") not in FIELD_TYPES:
            raise HTTPException(
                status_code=400,
                detail=f"page {pid} schema field {name} type must be one of text|select|textarea|number|date|checkbox|file",
            )
        if "required" in field and not isinstance(field.get("required"), bool):
            raise HTTPException(status_code=400, detail=f"page {pid} schema field {name} required must be boolean")
        if field.get("type") == "file":
            # File fields carry an options object instead of the choice array.
            _validate_file_field_options(pid, name, field.get("options"))
            continue
        options = field.get("options")
        if options is None:
            options = []
        if not isinstance(options, list) or len(options) > 200:
            raise HTTPException(status_code=400, detail=f"page {pid} schema field {name} options must be an array")
        for option in options:
            if not isinstance(option, dict):
                raise HTTPException(status_code=400, detail=f"page {pid} schema field {name} options must be objects")
            value, opt_label = option.get("value"), option.get("label")
            if not isinstance(value, str) or not value.strip() or len(value) > 200:
                raise HTTPException(status_code=400, detail=f"page {pid} schema field {name} option value is invalid")
            if not isinstance(opt_label, str) or not opt_label.strip() or len(opt_label) > 120:
                raise HTTPException(status_code=400, detail=f"page {pid} schema field {name} option label is invalid")
        # select and checkbox (multi-select) both render choices from options.
        if field.get("type") in {"select", "checkbox"} and not options:
            raise HTTPException(status_code=400, detail=f"page {pid} schema {field.get('type')} field {name} needs options")
    try:
        size = len(json.dumps(schema, ensure_ascii=False))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail=f"page {pid} schema must be JSON serializable")
    if size > MAX_SCHEMA_BYTES:
        raise HTTPException(status_code=400, detail=f"page {pid} schema is too large (max {MAX_SCHEMA_BYTES} chars)")


def _validate_page_actions(page: dict[str, Any], page_kind: str) -> None:
    """Validate optional component-page ``actions`` metadata (T-0101)."""
    if "actions" not in page:
        return
    pid = str(page.get("id") or "")
    if page_kind != "component":
        raise HTTPException(
            status_code=400,
            detail=f"page {pid} actions are only allowed on kind=component pages (remove actions or use kind=component)",
        )
    actions = page.get("actions")
    if not isinstance(actions, list) or len(actions) > MAX_PAGE_ACTIONS:
        raise HTTPException(
            status_code=400,
            detail=f"page {pid} actions must be an array (max {MAX_PAGE_ACTIONS})",
        )
    seen: set[str] = set()
    for index, action in enumerate(actions):
        where = f"page {pid} actions[{index}]"
        if not isinstance(action, dict):
            raise HTTPException(status_code=400, detail=f"{where} must be an object")
        unknown = sorted(str(key) for key in action if key not in PAGE_ACTION_KEYS)
        if unknown:
            raise HTTPException(status_code=400, detail=f"{where} has unknown keys: {', '.join(unknown)}")
        name = action.get("name")
        if not isinstance(name, str) or not PAGE_ACTION_NAME_RE.match(name):
            raise HTTPException(
                status_code=400,
                detail=f"{where} name must match ^[A-Za-z][A-Za-z0-9_.:-]{{0,63}}$",
            )
        if name in seen:
            raise HTTPException(status_code=400, detail=f"page {pid} has duplicate action name: {name}")
        seen.add(name)
        label = action.get("label")
        if not isinstance(label, str) or not label.strip() or len(label) > MAX_PAGE_ACTION_LABEL_CHARS:
            raise HTTPException(
                status_code=400,
                detail=f"page {pid} action {name} label must be a non-empty string (max {MAX_PAGE_ACTION_LABEL_CHARS} chars)",
            )
        if "fields" not in action:
            continue
        fields = action.get("fields")
        if not isinstance(fields, dict) or len(fields) > MAX_PAGE_ACTION_FIELDS:
            raise HTTPException(
                status_code=400,
                detail=f"page {pid} action {name} fields must be an object (max {MAX_PAGE_ACTION_FIELDS} keys)",
            )
        for key, value in fields.items():
            if not isinstance(key, str) or not key.strip() or len(key) > MAX_PAGE_ACTION_FIELD_KEY_CHARS:
                raise HTTPException(
                    status_code=400,
                    detail=f"page {pid} action {name} fields keys must be non-empty strings (max {MAX_PAGE_ACTION_FIELD_KEY_CHARS} chars)",
                )
            if not isinstance(value, str) or not value.strip() or len(value) > MAX_PAGE_ACTION_FIELD_VALUE_CHARS:
                raise HTTPException(
                    status_code=400,
                    detail=f"page {pid} action {name} field {key} value must be a non-empty string (max {MAX_PAGE_ACTION_FIELD_VALUE_CHARS} chars)",
                )


def _validate_flows(flows: Any, page_ids: set[str], page_kinds: dict[str, str] | None = None) -> None:
    """Validate the optional declarative ``flows`` capability list."""
    if flows is None:
        return
    if not isinstance(flows, list) or len(flows) > 50:
        raise HTTPException(status_code=400, detail="flows must be an array (max 50)")
    seen: set[str] = set()
    for flow in flows:
        if not isinstance(flow, dict):
            raise HTTPException(status_code=400, detail="each flow must be an object")
        fid = flow.get("id")
        if not isinstance(fid, str) or not FLOW_ID_RE.match(fid):
            raise HTTPException(status_code=400, detail="flow id must match ^[a-z][a-z0-9_-]{1,47}$")
        if fid in seen:
            raise HTTPException(status_code=400, detail=f"duplicate flow id: {fid}")
        seen.add(fid)
        title = flow.get("title")
        if not isinstance(title, str) or not title.strip() or len(title) > 120:
            raise HTTPException(status_code=400, detail=f"flow {fid} needs a title")
        steps = flow.get("steps")
        if not isinstance(steps, list) or not steps or len(steps) > 50:
            raise HTTPException(status_code=400, detail=f"flow {fid} steps must be a non-empty array (max 50)")
        for step in steps:
            if not isinstance(step, dict):
                raise HTTPException(status_code=400, detail=f"flow {fid} steps must be objects")
            step_type = step.get("type")
            if step_type not in FLOW_STEP_TYPES:
                raise HTTPException(
                    status_code=400,
                    detail=f"flow {fid} step type must be open_form, job, artifact or custom",
                )
            # T-0099: optional human-readable step title (badge "第 i/n 步 · 标题").
            if "title" in step and step.get("title") is not None:
                step_title = step.get("title")
                if not isinstance(step_title, str) or len(step_title) > MAX_STEP_TITLE_CHARS:
                    raise HTTPException(
                        status_code=400,
                        detail=f"flow {fid} step title must be a string (max {MAX_STEP_TITLE_CHARS} chars)",
                    )
            if step_type == "open_form":
                page_id = step.get("pageId")
                if not isinstance(page_id, str) or not re.match(PAGE_ID_PATTERN, page_id):
                    raise HTTPException(status_code=400, detail=f"flow {fid} open_form step needs a valid pageId")
                if page_id not in page_ids:
                    raise HTTPException(status_code=400, detail=f"flow {fid} references unknown page: {page_id}")
            if step_type == "custom":
                # A custom component step names the component page it renders
                # (``componentId``; ``pageId`` accepted as an alias). T-0101:
                # the reference is mandatory and must be a kind=component page.
                component_id = step.get("componentId", step.get("pageId"))
                if not isinstance(component_id, str) or not re.match(PAGE_ID_PATTERN, component_id):
                    raise HTTPException(
                        status_code=400,
                        detail=f"flow {fid} custom step needs componentId (or pageId) pointing to a kind=component page",
                    )
                if page_kinds is None:
                    if component_id not in page_ids:
                        raise HTTPException(
                            status_code=400,
                            detail=f"flow {fid} custom step must reference a known component page via componentId: {component_id}",
                        )
                elif page_kinds.get(component_id) != "component":
                    raise HTTPException(
                        status_code=400,
                        detail=f"flow {fid} custom step must reference a kind=component page via componentId: {component_id}",
                    )


def _validate_ui_path(path: Any, where: str) -> None:
    """Validate a JSONPath-lite reference (``$.a.b.0``) used by uiBindings."""
    if not isinstance(path, str) or not path.startswith("$.") or len(path) > MAX_UI_PATH_CHARS:
        raise HTTPException(status_code=400, detail=f"{where} must be a path string starting with '$.'")
    for segment in path[2:].split("."):
        if not segment:
            raise HTTPException(status_code=400, detail=f"{where} has an empty path segment")
        if segment in FORBIDDEN_UI_PATH_SEGMENTS:
            raise HTTPException(status_code=400, detail=f"{where} contains a forbidden path segment: {segment}")


def _validate_ui_template(value: Any, where: str) -> None:
    """Check every ``$.`` reference and reject forbidden object keys in a ui template."""
    if isinstance(value, dict):
        for key, inner in value.items():
            if str(key) in FORBIDDEN_UI_PATH_SEGMENTS:
                raise HTTPException(status_code=400, detail=f"{where} contains a forbidden key: {key}")
            _validate_ui_template(inner, where)
    elif isinstance(value, list):
        for item in value:
            _validate_ui_template(item, where)
    elif isinstance(value, str):
        if value.startswith("$$."):
            return  # escaped literal
        if value.startswith("$."):
            _validate_ui_path(value, where)


def _validate_ui_bindings(bindings: Any, page_kinds: dict[str, str] | None = None) -> None:
    """Validate the optional declarative ``uiBindings`` capability list."""
    if bindings is None:
        return
    if not isinstance(bindings, list) or len(bindings) > MAX_UI_BINDINGS:
        raise HTTPException(status_code=400, detail=f"uiBindings must be an array (max {MAX_UI_BINDINGS})")
    seen: set[str] = set()
    for index, binding in enumerate(bindings):
        where = f"uiBindings[{index}]"
        if not isinstance(binding, dict):
            raise HTTPException(status_code=400, detail=f"{where} must be an object")
        tool = binding.get("tool")
        if not isinstance(tool, str) or not UI_BINDING_TOOL_RE.match(tool):
            raise HTTPException(
                status_code=400,
                detail=f"{where} tool must be a valid tool name (^[a-zA-Z][a-zA-Z0-9_]{{0,127}}$)",
            )
        if tool in seen:
            raise HTTPException(status_code=400, detail=f"duplicate uiBinding for tool: {tool}")
        seen.add(tool)
        for key in binding:
            if str(key) in FORBIDDEN_UI_PATH_SEGMENTS:
                raise HTTPException(status_code=400, detail=f"{where} contains a forbidden key: {key}")
        when = binding.get("when")
        if when is not None:
            _validate_ui_path(when, f"{where} when")
        ui = binding.get("ui")
        if not isinstance(ui, dict):
            raise HTTPException(status_code=400, detail=f"{where} ui must be an object")
        ui_type = ui.get("type")
        if not isinstance(ui_type, str) or not UI_DIRECTIVE_TYPE_RE.match(ui_type.strip()):
            raise HTTPException(
                status_code=400,
                detail=f"{where} ui.type must be open_form, job, artifact or custom.<name>",
            )
        if ui_type.strip().startswith("custom."):
            # T-0099 §2.1: a custom directive must render a configured component
            # page; the reference is validated at publish time against pages[].
            component_id = ui.get("componentId")
            if not isinstance(component_id, str) or not re.match(PAGE_ID_PATTERN, component_id):
                raise HTTPException(
                    status_code=400,
                    detail=f"{where} custom ui.type requires componentId of a component page",
                )
            if page_kinds is not None and page_kinds.get(component_id) != "component":
                raise HTTPException(
                    status_code=400,
                    detail=f"{where} componentId must reference a kind=component page: {component_id}",
                )
        _validate_ui_template(ui, f"{where} ui")
        try:
            size = len(json.dumps(ui, ensure_ascii=False, separators=(",", ":")))
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail=f"{where} ui must be JSON serializable")
        if size > MAX_UI_BINDING_CHARS:
            raise HTTPException(
                status_code=400,
                detail=f"{where} ui is too large (max {MAX_UI_BINDING_CHARS} chars)",
            )


async def _validate_publish(main_id: str, doc: dict[str, Any]) -> None:
    if not KEY_RE.match(str(doc.get("key") or "")):
        raise HTTPException(status_code=400, detail="key must match ^[a-z][a-z0-9_-]{1,47}$")
    if not str(doc.get("name") or "").strip():
        raise HTTPException(status_code=400, detail="name is required")
    if len(str(doc.get("instructions") or "")) > MAX_INSTRUCTIONS:
        raise HTTPException(status_code=400, detail="instructions are too long")
    default_skill = str(doc.get("default_skill_id") or "").strip()
    skill_ids = [str(x) for x in (doc.get("skill_ids") or [])]
    if default_skill and default_skill not in skill_ids:
        raise HTTPException(status_code=400, detail="defaultSkillId must be part of skillIds")
    cards = doc.get("cards") or []
    for card in cards:
        if not isinstance(card, dict) or not str(card.get("type") or "").strip():
            raise HTTPException(status_code=400, detail="each card needs a non-empty type")
    seen_pages: set[str] = set()
    page_kinds: dict[str, str] = {}
    for page in doc.get("pages") or []:
        if not isinstance(page, dict):
            raise HTTPException(status_code=400, detail="each page must be an object")
        pid = str(page.get("id") or "").strip()
        if not re.match(r"^[a-z][a-z0-9_-]{1,47}$", pid):
            raise HTTPException(status_code=400, detail="page id must match ^[a-z][a-z0-9_-]{1,47}$")
        if pid in seen_pages:
            raise HTTPException(status_code=400, detail=f"duplicate page id: {pid}")
        seen_pages.add(pid)
        if not str(page.get("title") or "").strip():
            raise HTTPException(status_code=400, detail=f"page {pid} needs a title")
        kind = page.get("kind")
        if kind is None:
            kind = "form"
        if kind not in PAGE_KINDS:
            raise HTTPException(status_code=400, detail=f"page {pid} kind must be 'form' or 'component'")
        page_kinds[pid] = kind
        html = page.get("html")
        if not isinstance(html, str) or not html.strip():
            raise HTTPException(status_code=400, detail=f"page {pid} needs html")
        if kind == "component":
            # Custom HTML component (T-0099): no schema / ttlSeconds needed;
            # title is mandatory and bounded, html is bounded to 250k chars.
            if len(str(page.get("title") or "")) > MAX_PAGE_TITLE_CHARS:
                raise HTTPException(
                    status_code=400,
                    detail=f"page {pid} title is too long (max {MAX_PAGE_TITLE_CHARS} chars)",
                )
            if len(html) > COMPONENT_HTML_MAX_CHARS:
                raise HTTPException(
                    status_code=400,
                    detail=f"page {pid} component html is too long (max {COMPONENT_HTML_MAX_CHARS} chars)",
                )
        else:
            # form page: existing validation unchanged.
            if len(html) > 300_000:
                raise HTTPException(status_code=400, detail=f"page {pid} html is too long (max 300000 chars)")
            # Optional schema (submission validation + field labels) and default TTL.
            if "schema" in page and page.get("schema") is not None:
                _validate_page_schema(pid, page.get("schema"))
            if "ttlSeconds" in page and page.get("ttlSeconds") is not None:
                ttl = page.get("ttlSeconds")
                if isinstance(ttl, bool) or not isinstance(ttl, int) or not (PAGE_TTL_MIN <= ttl <= PAGE_TTL_MAX):
                    raise HTTPException(
                        status_code=400,
                        detail=f"page {pid} ttlSeconds must be an integer between {PAGE_TTL_MIN} and {PAGE_TTL_MAX}",
                    )
        # Optional presentation (T-0097): inline renders in the conversation stream,
        # drawer keeps the right-side drawer. Absent means drawer for form pages
        # (backward compatible) and inline for component pages (T-0099).
        if "display" in page and page.get("display") is not None:
            if page.get("display") not in ("inline", "drawer"):
                raise HTTPException(
                    status_code=400,
                    detail=f"page {pid} display must be 'inline' or 'drawer'",
                )
        # T-0101: optional actions metadata (component pages only).
        _validate_page_actions(page, kind)
    flows = doc.get("flows") or []
    _validate_flows(flows, seen_pages, page_kinds)
    _validate_ui_bindings(doc.get("ui_bindings"), page_kinds)
    try:
        total_bytes = len(
            json.dumps({"pages": doc.get("pages") or [], "flows": flows}, ensure_ascii=False).encode("utf-8")
        )
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="pages and flows must be JSON serializable")
    if total_bytes > MAX_CONFIG_BYTES:
        raise HTTPException(status_code=400, detail="pages and flows exceed 2 MB")
    await _validate_graph(main_id, str(doc["key"]), [str(x.get("key")) for x in (doc.get("sub_agents") or [])])


@router.get("")
async def list_agents(current_user: dict = Depends(get_current_admin_user)) -> list[dict[str, Any]]:
    main_id = _main_id(current_user)
    rows = await get_db()[AGENTS].find({"main_id": main_id}).sort("updated_at", -1).to_list(length=500)
    return [_serialize(row) for row in rows]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_agent(payload: BusinessAgentPayload, current_user: dict = Depends(get_current_admin_user)) -> dict[str, Any]:
    main_id = _main_id(current_user)
    db = get_db()
    key = payload.key.strip()
    if not KEY_RE.match(key):
        raise HTTPException(status_code=400, detail="key must match ^[a-z][a-z0-9_-]{1,47}$")
    if await db[AGENTS].find_one({"main_id": main_id, "key": key}):
        raise HTTPException(status_code=409, detail="business agent key already exists")
    now = _now()
    doc = {
        "_id": uuid.uuid4().hex,
        "main_id": main_id,
        **_doc_fields(payload),
        "plugin_ids": await _validate_plugin_ids(main_id, payload.pluginIds),
        "status": "draft",
        "draft_revision": 1,
        "published_version": 0,
        "published_at": None,
        "created_at": now,
        "updated_at": now,
        "created_by": str(current_user.get("username") or ""),
        "updated_by": str(current_user.get("username") or ""),
    }
    await db[AGENTS].insert_one(doc)
    return _serialize(doc)


@router.get("/{agent_id}")
async def get_agent(agent_id: str, current_user: dict = Depends(get_current_admin_user)) -> dict[str, Any]:
    return _serialize(await _require_agent(_main_id(current_user), agent_id))


@router.patch("/{agent_id}")
async def update_agent(agent_id: str, payload: BusinessAgentPatch, current_user: dict = Depends(get_current_admin_user)) -> dict[str, Any]:
    main_id = _main_id(current_user)
    doc = await _require_agent(main_id, agent_id)
    patch = payload.model_dump(exclude_unset=True)
    mapping = {
        "name": "name", "description": "description", "icon": "icon", "themeId": "theme_id",
        "instructions": "instructions", "skillIds": "skill_ids", "defaultSkillId": "default_skill_id",
        "knowledgeBaseIds": "knowledge_base_ids", "knowledgeQaEnabled": "knowledge_qa_enabled",
        "modelInstanceId": "model_instance_id", "toolAllowlist": "tool_allowlist",
        "toolApproval": "tool_approval",
        "pluginIds": "plugin_ids",
        "subAgents": "sub_agents", "cards": "cards", "entry": "entry", "pages": "pages",
        "flows": "flows",
        "uiBindings": "ui_bindings",
        "reasoningLevel": "reasoning_level",
    }
    plugin_ids = await _validate_plugin_ids(main_id, patch["pluginIds"] or []) if "pluginIds" in patch else None
    update: dict[str, Any] = {}
    for field, column in mapping.items():
        if field not in patch:
            continue
        value = patch[field]
        if field == "subAgents":
            value = [{"key": str(x.get("key") or "").strip(), "description": str(x.get("description") or "").strip()} for x in (value or [])]
        elif field in {"skillIds", "knowledgeBaseIds"}:
            value = list(dict.fromkeys(value or []))
        elif field == "toolAllowlist":
            value = list(dict.fromkeys(str(x).strip() for x in (value or []) if str(x).strip()))
        elif field == "toolApproval":
            value = list(dict.fromkeys(str(x).strip() for x in (value or []) if str(x).strip()))
        elif field == "pluginIds":
            value = plugin_ids
        elif field in {"name", "description", "icon", "themeId", "instructions", "defaultSkillId", "modelInstanceId", "reasoningLevel"}:
            value = str(value or "").strip()
        update[column] = value
    if not update:
        return _serialize(doc)
    update["updated_at"] = _now()
    update["updated_by"] = str(current_user.get("username") or "")
    update["draft_revision"] = int(doc.get("draft_revision") or 1) + 1
    await get_db()[AGENTS].update_one({"_id": agent_id, "main_id": main_id}, {"$set": update})
    return _serialize(await _require_agent(main_id, agent_id))


@router.post("/{agent_id}/publish")
async def publish_agent(agent_id: str, current_user: dict = Depends(get_current_admin_user)) -> dict[str, Any]:
    main_id = _main_id(current_user)
    db = get_db()
    doc = await _require_agent(main_id, agent_id)
    await _validate_publish(main_id, doc)
    version = int(doc.get("published_version") or 0) + 1
    now = _now()
    pins = await _resolve_skill_pins(db, main_id, doc)
    snapshot = {k: v for k, v in doc.items() if k not in {"_id", "main_id", "status", "published_version", "published_at", "created_at", "created_by", "updated_at", "updated_by", "draft_revision"}}
    snapshot["skill_pins"] = pins
    snapshot.setdefault("ui_bindings", [])
    await db[VERSIONS].insert_one({
        "_id": uuid.uuid4().hex,
        "main_id": main_id,
        "agent_id": agent_id,
        "key": doc["key"],
        "version": version,
        "snapshot": snapshot,
        "published_at": now,
        "published_by": str(current_user.get("username") or ""),
    })
    await db[AGENTS].update_one(
        {"_id": agent_id, "main_id": main_id},
        {"$set": {"published_version": version, "published_at": now, "status": "active",
                  "updated_at": now, "updated_by": str(current_user.get("username") or "")}},
    )
    return {"id": agent_id, "key": doc["key"], "publishedVersion": version}


@router.get("/{agent_id}/versions")
async def list_versions(agent_id: str, current_user: dict = Depends(get_current_admin_user)) -> list[dict[str, Any]]:
    main_id = _main_id(current_user)
    await _require_agent(main_id, agent_id)
    rows = await get_db()[VERSIONS].find({"main_id": main_id, "agent_id": agent_id}).sort("version", -1).to_list(length=100)
    return [{"version": int(r.get("version") or 0), "key": r.get("key", ""),
             "publishedAt": r["published_at"].isoformat() if r.get("published_at") else "",
             "publishedBy": r.get("published_by", ""),
             "snapshot": r.get("snapshot") or {}} for r in rows]


@router.post("/{agent_id}/activate/{version}")
async def activate_version(agent_id: str, version: int, current_user: dict = Depends(get_current_admin_user)) -> dict[str, Any]:
    """Roll back / roll forward by pointing the agent at an existing published snapshot."""
    main_id = _main_id(current_user)
    db = get_db()
    doc = await _require_agent(main_id, agent_id)
    row = await db[VERSIONS].find_one({"main_id": main_id, "agent_id": agent_id, "version": version})
    if row is None:
        raise HTTPException(status_code=404, detail="version not found")
    await _validate_graph(main_id, str(doc["key"]), [str(x.get("key")) for x in ((row.get("snapshot") or {}).get("sub_agents") or [])])
    await db[AGENTS].update_one(
        {"_id": agent_id, "main_id": main_id},
        {"$set": {"published_version": version, "published_at": _now(), "status": "active",
                  "updated_at": _now(), "updated_by": str(current_user.get("username") or "")}},
    )
    return {"id": agent_id, "key": doc["key"], "publishedVersion": version}


@router.post("/{agent_id}/disable")
async def disable_agent(agent_id: str, current_user: dict = Depends(get_current_admin_user)) -> dict[str, Any]:
    main_id = _main_id(current_user)
    await _require_agent(main_id, agent_id)
    await get_db()[AGENTS].update_one(
        {"_id": agent_id, "main_id": main_id},
        {"$set": {"status": "disabled", "updated_at": _now(), "updated_by": str(current_user.get("username") or "")}},
    )
    return _serialize(await _require_agent(main_id, agent_id))


@router.post("/{agent_id}/enable")
async def enable_agent(agent_id: str, current_user: dict = Depends(get_current_admin_user)) -> dict[str, Any]:
    """Re-enable a disabled agent by pointing it back at its published version.

    Only agents that have at least one published version can be enabled; a draft
    that was never published has nothing for the chat runtime to load.
    """
    main_id = _main_id(current_user)
    doc = await _require_agent(main_id, agent_id)
    if int(doc.get("published_version") or 0) < 1:
        raise HTTPException(status_code=400, detail="business agent has no published version; publish it before enabling")
    await get_db()[AGENTS].update_one(
        {"_id": agent_id, "main_id": main_id},
        {"$set": {"status": "active", "updated_at": _now(), "updated_by": str(current_user.get("username") or "")}},
    )
    return _serialize(await _require_agent(main_id, agent_id))


@router.delete("/{agent_id}")
async def delete_agent(agent_id: str, current_user: dict = Depends(get_current_admin_user)) -> dict[str, Any]:
    main_id = _main_id(current_user)
    db = get_db()
    doc = await _require_agent(main_id, agent_id)
    if int(doc.get("published_version") or 0) > 0:
        # Published agents are never hard-deleted: disable instead.
        await db[AGENTS].update_one({"_id": agent_id, "main_id": main_id},
                                    {"$set": {"status": "disabled", "updated_at": _now()}})
        return {"deleted": False, "disabled": True}
    await db[AGENTS].delete_one({"_id": agent_id, "main_id": main_id})
    return {"deleted": True, "disabled": False}
