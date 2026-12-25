from __future__ import annotations

import datetime
import json
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile, status
from pydantic import BaseModel, Field

from app.api.deps import get_current_admin_user
from app.api.error_locale import localize_detail
from app.api.time_utils import utc_iso
from app.api.workflow_proxy_messages import workflow_check_fallback, workflow_proxy_error
from app.core.config import settings
from app.core.legacy_error_messages import backend_unavailable
from app.core.db import get_db
from app.product.resource_lifecycle import notify_resource_created, notify_resource_deleted
from app.services.skill_package_proxy import install_organization_skill_zip, organization_skill_dependency_status, retry_organization_skill_dependency
from app.services.skill_directory import (
    MAX_ARCHIVE_BYTES as SKILL_DIRECTORY_MAX_ARCHIVE_BYTES,
    SkillDirectoryError,
    build_zip_bytes,
    create_package,
    current_package,
    delete_skill_resource,
    list_resource_files,
    normalize_skill_file_path,
    package_fields,
    parse_skill_zip,
    render_skill_md,
    resources_from_package,
    set_skill_resource,
)
from app.services.skill_readiness import attach_environment_status
from app.services.skill_lifecycle import FIELDS as SKILL_LIFECYCLE_FIELDS, OrganizationSkillLifecycle
from app.services.skill_md import NAME_MAX_LENGTH, SkillMdError, parse_skill_md, serialize_skill_md
from app.services.workflow_validation import validate_workflow_config

router = APIRouter()

SKILL_TYPES = {"writing_style", "workflow", "ordinary", "expert_package"}
SKILL_MD_MAX_BYTES = 1024 * 1024


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _time_text(value: Any) -> str:
    return utc_iso(value)


def _safe_dict(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


def _safe_list(value: Any) -> list[Any]:
    return list(value) if isinstance(value, list) else []


def _safe_bool(value: Any, default: bool = True) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in {"true", "1", "yes", "on"}:
        return True
    if text in {"false", "0", "no", "off"}:
        return False
    return default


def _serialize(doc: dict[str, Any]) -> dict[str, Any]:
    lifecycle = OrganizationSkillLifecycle()
    doc = lifecycle.display(doc)
    config = _safe_dict(doc.get("config"))
    return {
        "id": str(doc.get("_id") or ""),
        "mainId": str(doc.get("main_id") or "default"),
        "name": str(doc.get("name") or ""),
        "description": str(doc.get("description") or ""),
        "scenario": str(doc.get("scenario") or ""),
        "type": str(doc.get("type") or "writing_style"),
        "config": config,
        # The editable Markdown ("业务规范") for ordinary Skills. config keeps
        # the admin-edited source; top-level skill_markdown is what chat-api's
        # organization Skill adapter compiles into the runtime profile.
        "skillMarkdown": str(config.get("skillMarkdown") or doc.get("skill_markdown") or ""),
        "enabled": _safe_bool(doc.get("enabled"), True),
        "environmentStatus": doc.get("environment_status"),
        "createdAt": _time_text(doc.get("created_at")),
        "updatedAt": _time_text(doc.get("updated_at")),
        "lifecycle": lifecycle.view(doc),
        "package": {
            "slug": str(doc.get("package_slug") or ""),
            "version": str(doc.get("package_version") or ""),
            "digest": str(doc.get("package_digest") or ""),
            "files": _safe_list(doc.get("package_files")),
            "warnings": _safe_list(doc.get("package_warnings")),
            "kind": str(doc.get("package_kind") or doc.get("type") or "ordinary"),
            "children": _safe_list(doc.get("package_children")),
        } if doc.get("package_id") else None,
    }


def _backend_url(path: str, main_id: str) -> str:
    base_url = str(settings.backend_base_url or "http://127.0.0.1:8000").rstrip("/")
    separator = "&" if "?" in path else "?"
    return f"{base_url}/api{path}{separator}{urllib.parse.urlencode({'mainId': main_id})}"


def _request_backend(method: str, path: str, main_id: str, body: Any | None = None, *, accept_language: str | None = None) -> Any:
    data = None
    headers = {
        "Accept": "application/json",
        "X-MOVO-Service-Token": settings.backend_service_token,
    }
    if accept_language:
        headers["Accept-Language"] = accept_language
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(_backend_url(path, main_id), data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            raw = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(detail)
            message = parsed.get("detail") or parsed.get("message") or detail
        except json.JSONDecodeError:
            message = detail or str(exc)
        raise HTTPException(status_code=exc.code, detail=message) from exc
    except urllib.error.URLError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=backend_unavailable(exc.reason)) from exc
    return json.loads(raw) if raw else {"code": 0, "data": None}


def _backend_data(response: Any) -> Any:
    if isinstance(response, dict) and "data" in response:
        return response.get("data")
    return response


def _normalize_writing_style_config(*, main_id: str, name: str, description: str, scenario: str, config: dict[str, Any]) -> dict[str, Any]:
    normalized = _safe_dict(config)
    contract_json = _safe_dict(normalized.get("contractJson") or normalized.get("contract_json"))
    normalized.pop("compiledPrompt", None)
    normalized.pop("compiled_prompt", None)
    if contract_json:
        normalized["contractJson"] = contract_json
    return normalized


def _normalize_payload(
    payload: dict[str, Any],
    *,
    partial: bool = False,
    require_ordinary_markdown: bool = False,
) -> dict[str, Any]:
    patch: dict[str, Any] = {}
    if not partial or "name" in payload:
        name = str(payload.get("name") or "").strip()
        if not name:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="技能名称不能为空")
        patch["name"] = name[:120]
    if not partial or "description" in payload:
        patch["description"] = str(payload.get("description") or "").strip()
    if not partial or "scenario" in payload:
        patch["scenario"] = str(payload.get("scenario") or "").strip()
    if not partial or "type" in payload:
        skill_type = str(payload.get("type") or "writing_style").strip().lower()
        if skill_type not in SKILL_TYPES:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="技能类型无效")
        patch["type"] = skill_type
    if not partial or "config" in payload:
        patch["config"] = _safe_dict(payload.get("config"))
    if not partial or "enabled" in payload:
        patch["enabled"] = _safe_bool(payload.get("enabled"), False)
    if patch.get("type") == "ordinary":
        # ordinary 技能的业务规范正文：config.skillMarkdown 是后台可编辑来源，
        # 顶层 skill_markdown 供 chat-api 的组织技能适配器编译；config 其他键保留。
        # writing_style / workflow 忽略该字段。
        skill_markdown = str(payload.get("skillMarkdown") or "").strip()
        config = {**_safe_dict(patch.get("config"))}
        if skill_markdown:
            patch["skill_markdown"] = skill_markdown
            config["skillMarkdown"] = skill_markdown
        elif require_ordinary_markdown:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="业务规范内容不能为空")
        else:
            # 轻量创建：草稿允许没有正文；显式清空时也要清掉旧正文（包括 config 副本）。
            patch["skill_markdown"] = ""
            config.pop("skillMarkdown", None)
        patch["config"] = config
    if patch.get("type") == "workflow":
        try:
            validate_workflow_config(_safe_dict(patch.get("config")))
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return patch


class SkillPayload(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = ""
    scenario: str = ""
    type: str = Field(default="writing_style", pattern=r"^(writing_style|workflow|ordinary)$")
    config: dict[str, Any] = Field(default_factory=dict)
    skillMarkdown: str = ""
    enabled: bool = False


class SkillEnabledPayload(BaseModel):
    enabled: bool


class SkillFilePayload(BaseModel):
    content: str


class WorkflowStepsGeneratePayload(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = ""
    scenario: str = ""
    existingSteps: list[str] = Field(default_factory=list)
    maxSteps: int = Field(default=8, ge=4, le=10)
    mode: str = "generate"
    supplement: str = ""


class WorkflowNodesGeneratePayload(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = ""
    scenario: str = ""
    existingNodes: list[dict[str, Any]] = Field(default_factory=list)
    maxNodes: int = Field(default=8, ge=4, le=12)
    mode: str = "generate"
    supplement: str = ""
    nodeCatalog: list[dict[str, Any]] = Field(default_factory=list)


class WorkflowLogicCheckPayload(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = ""
    scenario: str = ""
    steps: list[str] = Field(default_factory=list)
    nodes: list[dict[str, Any]] = Field(default_factory=list)


class WorkflowNodePolishPayload(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = ""
    scenario: str = ""
    node: dict[str, Any] = Field(default_factory=dict)
    existingNodes: list[dict[str, Any]] = Field(default_factory=list)
    nodeCatalog: list[dict[str, Any]] = Field(default_factory=list)


class ScriptPluginCheckPayload(BaseModel):
    code: str = Field(min_length=1, max_length=262144)
    nodeTitle: str = ""
    nodeDescription: str = ""


class ScriptPluginFixPayload(ScriptPluginCheckPayload):
    issues: list[dict[str, Any]] = Field(default_factory=list)


class ScriptPluginGeneratePayload(BaseModel):
    processingInstruction: str = Field(min_length=1, max_length=8000)
    nodeTitle: str = ""
    nodeDescription: str = ""
    skillName: str = ""
    skillDescription: str = ""
    scenario: str = ""
    selectedInputSource: str = "all"
    selectedInputTypes: list[str] = Field(default_factory=list)
    workflowNodes: list[dict[str, Any]] = Field(default_factory=list)


class WritingStyleEnrichPayload(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = ""
    scenario: str = ""
    draft: dict[str, Any] = Field(default_factory=dict)


@router.get("")
async def list_skills(current_user: dict = Depends(get_current_admin_user)) -> list[dict[str, Any]]:
    main_id = str(current_user.get("main_id") or "default")
    db = get_db()
    cursor = db.skills.find({"main_id": main_id}).sort("updated_at", -1)
    rows = [doc async for doc in cursor]
    await attach_environment_status(rows, main_id)
    return [_serialize(doc) for doc in rows]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_skill(payload: SkillPayload, current_user: dict = Depends(get_current_admin_user)) -> dict[str, Any]:
    main_id = str(current_user.get("main_id") or "default")
    # 轻量创建：ordinary 允许空正文草稿，发布时再校验（skill_lifecycle.publish）。
    normalized_payload = _normalize_payload(payload.model_dump(), require_ordinary_markdown=False)
    if str(normalized_payload.get("type") or "") == "writing_style":
        normalized_payload["config"] = _normalize_writing_style_config(
            main_id=main_id,
            name=str(normalized_payload.get("name") or ""),
            description=str(normalized_payload.get("description") or ""),
            scenario=str(normalized_payload.get("scenario") or ""),
            config=_safe_dict(normalized_payload.get("config")),
        )
    return await _insert_skill_document(db=get_db(), main_id=main_id, normalized_payload=normalized_payload)


async def _insert_skill_document(
    db: Any,
    *,
    main_id: str,
    normalized_payload: dict[str, Any],
    extra: dict[str, Any] | None = None,
    initialize_lifecycle: bool = False,
) -> dict[str, Any]:
    """Insert one Skill draft, initialize its lifecycle and notify listeners."""
    now = _now()
    doc = {
        "_id": uuid.uuid4().hex,
        "main_id": main_id,
        **normalized_payload,
        **(extra or {}),
        "created_at": now,
        "updated_at": now,
    }
    await db.skills.insert_one(doc)
    if initialize_lifecycle or not doc.get("package_id"):
        # Every organization-authored Skill (writing_style / workflow / ordinary)
        # starts as a draft with an immutable-release lifecycle. A ZIP-imported
        # ordinary Skill starts as a platform draft too, so its files can be
        # edited and published like any other draft.
        await OrganizationSkillLifecycle().initialize(main_id=main_id, skill_id=doc["_id"], draft=doc)
    try:
        await notify_resource_created("skill", main_id, str(doc["_id"]))
    except Exception:
        await db.skills.delete_one({"_id": doc["_id"], "main_id": main_id})
        raise
    return _serialize(await db.skills.find_one({"_id": doc["_id"], "main_id": main_id}) or doc)


@router.post("/generate-workflow-steps")
async def generate_workflow_steps(payload: WorkflowStepsGeneratePayload, request: Request, current_user: dict = Depends(get_current_admin_user)) -> Any:
    main_id = str(current_user.get("main_id") or "default")
    body = payload.model_dump()
    body["existing_steps"] = _safe_list(body.pop("existingSteps", []))
    max_steps = body.pop("maxSteps", None)
    if max_steps is not None:
        body["max_steps"] = max_steps
    try:
        return _backend_data(_request_backend("POST", "/skills/generate-workflow-steps", main_id, body, accept_language=request.headers.get("accept-language")))
    except HTTPException as exc:
        return {
            "steps": [],
            "source": "error",
            "message": workflow_proxy_error(exc.detail, "生成服务不可用", request.headers.get("accept-language")),
        }


@router.post("/generate-workflow-nodes")
async def generate_workflow_nodes(payload: WorkflowNodesGeneratePayload, request: Request, current_user: dict = Depends(get_current_admin_user)) -> Any:
    main_id = str(current_user.get("main_id") or "default")
    body = payload.model_dump()
    body["existing_nodes"] = _safe_list(body.pop("existingNodes", []))
    body["node_catalog"] = _safe_list(body.pop("nodeCatalog", []))
    max_nodes = body.pop("maxNodes", None)
    if max_nodes is not None:
        body["max_nodes"] = max_nodes
    try:
        return _backend_data(_request_backend("POST", "/skills/generate-workflow-nodes", main_id, body, accept_language=request.headers.get("accept-language")))
    except HTTPException as exc:
        return {
            "nodes": [],
            "source": "error",
            "message": workflow_proxy_error(exc.detail, "生成服务不可用", request.headers.get("accept-language")),
        }


@router.post("/polish-workflow-node")
async def polish_workflow_node(payload: WorkflowNodePolishPayload, request: Request, current_user: dict = Depends(get_current_admin_user)) -> Any:
    main_id = str(current_user.get("main_id") or "default")
    body = payload.model_dump()
    body["existing_nodes"] = _safe_list(body.pop("existingNodes", []))
    body["node_catalog"] = _safe_list(body.pop("nodeCatalog", []))
    try:
        return _backend_data(_request_backend("POST", "/skills/polish-workflow-node", main_id, body, accept_language=request.headers.get("accept-language")))
    except HTTPException as exc:
        return {
            "text": "",
            "source": "error",
            "message": workflow_proxy_error(exc.detail, "润色服务不可用", request.headers.get("accept-language")),
        }


@router.post("/check-workflow-logic")
async def check_workflow_logic(payload: WorkflowLogicCheckPayload, request: Request, current_user: dict = Depends(get_current_admin_user)) -> Any:
    main_id = str(current_user.get("main_id") or "default")
    body = payload.model_dump()
    try:
        return _backend_data(_request_backend("POST", "/skills/check-workflow-logic", main_id, body, accept_language=request.headers.get("accept-language")))
    except HTTPException as exc:
        return workflow_check_fallback(exc.detail, nodes=False, accept_language=request.headers.get("accept-language"))


@router.post("/check-workflow-nodes")
async def check_workflow_nodes(payload: WorkflowLogicCheckPayload, request: Request, current_user: dict = Depends(get_current_admin_user)) -> Any:
    main_id = str(current_user.get("main_id") or "default")
    body = payload.model_dump()
    try:
        return _backend_data(_request_backend("POST", "/skills/check-workflow-nodes", main_id, body, accept_language=request.headers.get("accept-language")))
    except HTTPException as exc:
        return workflow_check_fallback(exc.detail, nodes=True, accept_language=request.headers.get("accept-language"))


@router.post("/check-script-plugin")
async def check_script_plugin(payload: ScriptPluginCheckPayload, request: Request, current_user: dict = Depends(get_current_admin_user)) -> Any:
    main_id = str(current_user.get("main_id") or "default")
    return _backend_data(_request_backend("POST", "/skills/check-script-plugin", main_id, payload.model_dump(), accept_language=request.headers.get("accept-language")))


@router.post("/fix-script-plugin")
async def fix_script_plugin(payload: ScriptPluginFixPayload, request: Request, current_user: dict = Depends(get_current_admin_user)) -> Any:
    main_id = str(current_user.get("main_id") or "default")
    return _backend_data(_request_backend("POST", "/skills/fix-script-plugin", main_id, payload.model_dump(), accept_language=request.headers.get("accept-language")))


@router.post("/generate-script-plugin")
async def generate_script_plugin(payload: ScriptPluginGeneratePayload, request: Request, current_user: dict = Depends(get_current_admin_user)) -> Any:
    main_id = str(current_user.get("main_id") or "default")
    return _backend_data(_request_backend("POST", "/skills/generate-script-plugin", main_id, payload.model_dump(), accept_language=request.headers.get("accept-language")))


@router.post("/enrich-writing-style")
async def enrich_writing_style(payload: WritingStyleEnrichPayload, request: Request, current_user: dict = Depends(get_current_admin_user)) -> Any:
    main_id = str(current_user.get("main_id") or "default")
    draft = _safe_dict(payload.draft)
    body = {
        "user_id": "organization",
        "name": payload.name,
        "description": payload.description,
        "skill_type": "style",
        "input_profile": {
            "skill_type": "style",
            "name": payload.name,
            "summary": payload.description,
            "applicable_scenarios": payload.scenario,
            "publish_channel": _safe_list(draft.get("publishChannel")),
            "content_form": _safe_list(draft.get("contentForm")),
            "target_audience": _safe_list(draft.get("targetAudience")),
            "preferred_style": _safe_list(draft.get("preferredStyle")),
            "target_length": _safe_dict(draft.get("targetLength")),
            "section_structure": _safe_list(draft.get("sectionStructure")),
            "required_sections": _safe_list(draft.get("requiredSections")),
            "required_elements": _safe_list(draft.get("requiredElements")),
            "forbidden_elements": _safe_list(draft.get("forbiddenElements")),
            "notes": str(draft.get("notes") or "").strip(),
        },
    }
    try:
        data = _backend_data(_request_backend("POST", "/skills/enrich_draft", main_id, body, accept_language=request.headers.get("accept-language")))
    except HTTPException as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc.detail or "写作规范补全失败")) from exc
    if not isinstance(data, dict):
        return {"inputProfile": body["input_profile"], "contractJson": body["input_profile"], "skillMarkdown": ""}
    normalized_config = _normalize_writing_style_config(
        main_id=main_id,
        name=payload.name,
        description=payload.description,
        scenario=payload.scenario,
        config={"contractJson": _safe_dict(data.get("contract_json"))},
    )
    return {
        "inputProfile": _safe_dict(data.get("input_profile")),
        "contractJson": _safe_dict(normalized_config.get("contractJson") or data.get("contract_json")),
        "skillMarkdown": str(data.get("skill_markdown") or ""),
    }


@router.post("/install-zip", status_code=status.HTTP_201_CREATED)
async def install_skill_zip(
    request: Request,
    file: UploadFile = File(...),
    confirm_replace: bool = Form(default=False, alias="confirmReplace"),
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    filename = str(file.filename or "").strip()
    if not filename.lower().endswith(".zip"):
        raise HTTPException(status_code=400, detail={
            "code": "zip_required", "message": localize_detail("请选择 ZIP 格式的 Skill 安装包", 400, request.headers.get("accept-language")), "file": filename,
        })
    max_archive_bytes = 100 * 1024 * 1024
    content = await file.read(max_archive_bytes + 1)
    if len(content) > max_archive_bytes:
        raise HTTPException(status_code=413, detail={
            "code": "archive_too_large", "message": localize_detail("Skill ZIP 不能超过 100 MiB", 413, request.headers.get("accept-language")),
        })
    result = install_organization_skill_zip(
        main_id=str(current_user.get("main_id") or "default"),
        filename=filename,
        content=content,
        confirm_replace=confirm_replace,
    )
    skill_id = str(result.get("id") or "")
    if skill_id:
        await notify_resource_created(
            "skill", str(current_user.get("main_id") or "default"), skill_id,
        )
    return result


async def _skill_md_from_request(request: Request) -> str:
    """Read SKILL.md text from JSON ``{content}``, multipart ``file`` or raw text."""
    content_type = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if content_type in {"multipart/form-data", "application/x-www-form-urlencoded"}:
        try:
            form = await request.form()
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="无法解析表单内容") from exc
        upload = form.get("file")
        if upload is not None and not isinstance(upload, str):
            data = await upload.read(SKILL_MD_MAX_BYTES + 1)
            if len(data) > SKILL_MD_MAX_BYTES:
                raise HTTPException(status_code=413, detail="SKILL.md 不能超过 1 MiB")
            try:
                return data.decode("utf-8-sig")
            except UnicodeDecodeError as exc:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="SKILL.md 必须是 UTF-8 编码的文本") from exc
        raw = form.get("content")
        if isinstance(raw, str):
            return raw
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="请通过 file 上传 SKILL.md 或通过 content 字段提供内容")
    raw_body = await request.body()
    if len(raw_body) > SKILL_MD_MAX_BYTES * 2:
        raise HTTPException(status_code=413, detail="SKILL.md 请求体过大")
    if content_type in {"text/markdown", "text/x-markdown", "text/plain"}:
        try:
            return raw_body.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="SKILL.md 必须是 UTF-8 编码的文本") from exc
    try:
        payload = json.loads(raw_body.decode("utf-8-sig") or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail='请求体必须是 JSON 对象 {"content": "..."} 或 multipart 文件',
        ) from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("content"), str):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="缺少 content 字段（SKILL.md 全文）")
    return payload["content"]


@router.post("/import-skill-md", status_code=status.HTTP_201_CREATED)
async def import_skill_md(request: Request, current_user: dict = Depends(get_current_admin_user)) -> dict[str, Any]:
    """Import an Agent Skills ``SKILL.md`` as an ordinary Skill draft."""
    main_id = str(current_user.get("main_id") or "default")
    content = await _skill_md_from_request(request)
    if len(content.encode("utf-8")) > SKILL_MD_MAX_BYTES:
        raise HTTPException(status_code=413, detail="SKILL.md 不能超过 1 MiB")
    try:
        parsed = parse_skill_md(content)
    except SkillMdError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    description = parsed["description"]
    frontmatter: dict[str, Any] = {"name": parsed["name"]}
    for key in ("license", "compatibility", "metadata", "allowedTools"):
        if key in parsed:
            frontmatter[key] = parsed[key]
    normalized_payload = _normalize_payload(SkillPayload(
        name=parsed["name"],
        description=description,
        # The frontmatter description doubles as the scenario so the compiled
        # when_to_use carries the full Agent Skills description (ADR-0045).
        scenario=description,
        type="ordinary",
        config={"skillMarkdown": parsed["body"], "skillMd": frontmatter},
        skillMarkdown=parsed["body"],
        enabled=False,
    ).model_dump())
    return await _insert_skill_document(
        db=get_db(),
        main_id=main_id,
        normalized_payload=normalized_payload,
        extra={
            "package_slug": parsed["name"],
            "notes": description,
            # chat-api adapts organization ordinary Skills from top-level
            # skill_markdown; config.skillMarkdown stays the editable source.
            "skill_markdown": parsed["body"],
        },
    )


@router.post("/import-skill-zip", status_code=status.HTTP_201_CREATED)
async def import_skill_zip(
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    """Import an Agent Skills ZIP (SKILL.md + references/scripts/assets) as an ordinary draft."""
    main_id = str(current_user.get("main_id") or "default")
    filename = str(file.filename or "").strip()
    if not filename.lower().endswith(".zip"):
        raise HTTPException(status_code=400, detail="请选择 ZIP 格式的 Skill 包")
    content = await file.read(SKILL_DIRECTORY_MAX_ARCHIVE_BYTES + 1)
    if len(content) > SKILL_DIRECTORY_MAX_ARCHIVE_BYTES:
        raise HTTPException(status_code=413, detail="Skill ZIP 不能超过 8 MiB")
    try:
        parsed = parse_skill_zip(content)
    except SkillDirectoryError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    try:
        parsed_md = parse_skill_md(parsed["skill_md"])
    except SkillMdError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    description = parsed_md["description"]
    frontmatter: dict[str, Any] = {"name": parsed_md["name"]}
    for key in ("license", "compatibility", "metadata", "allowedTools"):
        if key in parsed_md:
            frontmatter[key] = parsed_md[key]
    normalized_payload = _normalize_payload(SkillPayload(
        name=parsed_md["name"],
        description=description,
        # The frontmatter description doubles as the scenario (ADR-0045).
        scenario=description,
        type="ordinary",
        config={"skillMarkdown": parsed_md["body"], "skillMd": frontmatter},
        skillMarkdown=parsed_md["body"],
        enabled=False,
    ).model_dump(), require_ordinary_markdown=False)
    db = get_db()
    try:
        package = await create_package(
            db,
            main_id=main_id,
            skill={
                "name": parsed_md["name"],
                "description": description,
                "config": normalized_payload.get("config") or {},
                "package_slug": parsed_md["name"],
                "package_version": "1.0.0",
            },
            resources=parsed["resources"],
            source={"kind": "import_zip", "fileName": filename[:200]},
        )
    except SkillDirectoryError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    try:
        return await _insert_skill_document(
            db=db,
            main_id=main_id,
            normalized_payload=normalized_payload,
            extra={
                "package_slug": parsed_md["name"],
                "notes": description,
                **package_fields(package),
            },
            initialize_lifecycle=True,
        )
    except Exception:
        await db.skill_packages.delete_one({"_id": package["_id"], "main_id": main_id})
        raise


def _merged_draft(current: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """Merge an edit into the current draft so package/lifecycle fields survive."""
    base = {key: current[key] for key in SKILL_LIFECYCLE_FIELDS if key in current}
    base.update(dict(current.get("draft") or {}))
    base.update(patch)
    return base


def _require_ordinary_skill(doc: dict[str, Any], *, editable: bool = False) -> None:
    if str(doc.get("type") or "") != "ordinary":
        raise HTTPException(status_code=400, detail="仅业务规范（ordinary）技能支持目录文件")
    if editable and doc.get("package_id") and str(doc.get("authoring_mode") or "") != "platform":
        raise HTTPException(status_code=400, detail="安装包技能不支持在线编辑目录文件")


@router.get("/{skill_id}/files")
async def list_skill_files(skill_id: str, current_user: dict = Depends(get_current_admin_user)) -> list[dict[str, Any]]:
    main_id = str(current_user.get("main_id") or "default")
    db = get_db()
    doc = await db.skills.find_one({"_id": str(skill_id), "main_id": main_id})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="技能不存在")
    _require_ordinary_skill(doc)
    display = OrganizationSkillLifecycle().display(doc)
    package = await current_package(db, main_id, display)
    return list_resource_files(package)


@router.put("/{skill_id}/files/{path:path}")
async def put_skill_file(
    skill_id: str,
    path: str,
    payload: SkillFilePayload,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    main_id = str(current_user.get("main_id") or "default")
    db = get_db()
    current = await db.skills.find_one({"_id": str(skill_id), "main_id": main_id})
    if current is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="技能不存在")
    _require_ordinary_skill(current, editable=True)
    try:
        clean_path = normalize_skill_file_path(path)
        package, resources = await set_skill_resource(
            db, main_id=main_id, current=current, path=clean_path, content=payload.content,
        )
    except SkillDirectoryError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return {
        "path": clean_path,
        "size": len(resources[clean_path]),
        "files": list_resource_files(package),
        "packageDigest": package["digest"],
    }


@router.delete("/{skill_id}/files/{path:path}")
async def delete_skill_file(
    skill_id: str,
    path: str,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    main_id = str(current_user.get("main_id") or "default")
    db = get_db()
    current = await db.skills.find_one({"_id": str(skill_id), "main_id": main_id})
    if current is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="技能不存在")
    _require_ordinary_skill(current, editable=True)
    try:
        clean_path = normalize_skill_file_path(path)
        package, _ = await delete_skill_resource(db, main_id=main_id, current=current, path=clean_path)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except SkillDirectoryError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return {"deleted": clean_path, "files": list_resource_files(package)}


@router.get("/{skill_id}/export-skill-zip")
async def export_skill_zip(skill_id: str, current_user: dict = Depends(get_current_admin_user)) -> Response:
    """Export the Skill as a ZIP containing SKILL.md plus its directory resources."""
    main_id = str(current_user.get("main_id") or "default")
    db = get_db()
    doc = await db.skills.find_one({"_id": str(skill_id), "main_id": main_id})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="技能不存在")
    display = OrganizationSkillLifecycle().display(doc)
    try:
        skill_md = render_skill_md(display)
    except SkillMdError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"无法导出为合规 SKILL.md：{exc}") from exc
    package = await current_package(db, main_id, display)
    try:
        resources = await resources_from_package(db, package) if package else {}
    except SkillDirectoryError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    entries = {"SKILL.md": skill_md.encode("utf-8"), **resources}
    data = build_zip_bytes(entries)
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", str(display.get("package_slug") or display.get("name") or "skill")).strip("-") or "skill"
    return Response(
        content=data,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{slug[:80]}.zip"'},
    )


@router.get("/{skill_id}/dependency-status")
def skill_dependency_status(skill_id: str, current_user: dict = Depends(get_current_admin_user)) -> dict[str, Any]:
    return organization_skill_dependency_status(
        main_id=str(current_user.get("main_id") or "default"), skill_id=skill_id,
    )


@router.post("/{skill_id}/dependency-retry")
def retry_skill_dependency(skill_id: str, current_user: dict = Depends(get_current_admin_user)) -> dict[str, Any]:
    return retry_organization_skill_dependency(
        main_id=str(current_user.get("main_id") or "default"), skill_id=skill_id,
    )


@router.get("/{skill_id}/export-skill-md")
async def export_skill_md(skill_id: str, current_user: dict = Depends(get_current_admin_user)) -> dict[str, Any]:
    """Render a Skill back to an Agent Skills ``SKILL.md`` that can be re-imported."""
    main_id = str(current_user.get("main_id") or "default")
    db = get_db()
    doc = await db.skills.find_one({"_id": str(skill_id), "main_id": main_id})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="技能不存在")
    display = OrganizationSkillLifecycle().display(doc)
    config = _safe_dict(display.get("config"))
    stored = _safe_dict(config.get("skillMd"))
    body = str(config.get("skillMarkdown") or display.get("skill_markdown") or "").strip()
    name = str(stored.get("name") or display.get("package_slug") or "").strip()
    if not name:
        name = re.sub(r"[^a-z0-9]+", "-", str(display.get("name") or "").lower()).strip("-")[:NAME_MAX_LENGTH].strip("-")
    metadata: dict[str, Any] = {
        "name": name or "skill",
        "description": str(display.get("description") or "").strip(),
    }
    for key in ("license", "compatibility", "metadata", "allowedTools"):
        if stored.get(key) not in (None, "", [], {}):
            metadata[key] = stored[key]
    try:
        content = serialize_skill_md(metadata, body)
    except SkillMdError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"无法导出为合规 SKILL.md：{exc}") from exc
    return {"content": content}


@router.get("/{skill_id}")
async def get_skill(skill_id: str, current_user: dict = Depends(get_current_admin_user)) -> dict[str, Any]:
    main_id = str(current_user.get("main_id") or "default")
    db = get_db()
    doc = await db.skills.find_one({"_id": str(skill_id), "main_id": main_id})
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="技能不存在")
    return _serialize(doc)


@router.put("/{skill_id}")
async def update_skill(skill_id: str, payload: SkillPayload, current_user: dict = Depends(get_current_admin_user)) -> dict[str, Any]:
    main_id = str(current_user.get("main_id") or "default")
    db = get_db()
    # 草稿允许空正文（PUT 可清空）；发布时再由 skill_lifecycle.publish 校验。
    normalized_payload = _normalize_payload(payload.model_dump(), require_ordinary_markdown=False)
    if str(normalized_payload.get("type") or "") == "writing_style":
        normalized_payload["config"] = _normalize_writing_style_config(
            main_id=main_id,
            name=str(normalized_payload.get("name") or ""),
            description=str(normalized_payload.get("description") or ""),
            scenario=str(normalized_payload.get("scenario") or ""),
            config=_safe_dict(normalized_payload.get("config")),
        )
    current = await db.skills.find_one({"_id": str(skill_id), "main_id": main_id})
    if current is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="技能不存在")
    if normalized_payload.get("enabled"):
        await attach_environment_status([current], main_id)
        if current.get("environment_status") not in {None, "ready"}:
            raise HTTPException(status_code=409, detail="Skill environment is not ready")
    if current.get("package_id") and str(current.get("authoring_mode") or "") != "platform":
        # Package-authored (install-zip) Skills are versioned by their immutable package.
        await db.skills.update_one({"_id": str(skill_id), "main_id": main_id}, {"$set": {**normalized_payload, "updated_at": _now()}})
        return _serialize(await db.skills.find_one({"_id": str(skill_id), "main_id": main_id}) or current)
    try:
        doc = await OrganizationSkillLifecycle().save(
            main_id=main_id, skill_id=str(skill_id), draft=_merged_draft(current, normalized_payload),
        )
    except LookupError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="技能不存在")
    return _serialize(doc)


@router.patch("/{skill_id}/enabled")
async def set_skill_enabled(
    skill_id: str,
    payload: SkillEnabledPayload,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    main_id = str(current_user.get("main_id") or "default")
    db = get_db()
    current = await db.skills.find_one({"_id": str(skill_id), "main_id": main_id})
    if payload.enabled and current:
        await attach_environment_status([current], main_id)
        if current.get("environment_status") not in {None, "ready"}:
            raise HTTPException(status_code=409, detail="Skill environment is not ready")
    if payload.enabled and current and current.get("publication_status") == "draft" and not current.get("published_version"):
        raise HTTPException(status_code=409, detail="请先发布 Skill，再启用")
    result = await db.skills.update_one(
        {"_id": str(skill_id), "main_id": main_id},
        {"$set": {"enabled": bool(payload.enabled), "updated_at": _now()}},
    )
    if not result.matched_count:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="技能不存在")
    doc = await db.skills.find_one({"_id": str(skill_id), "main_id": main_id})
    if doc:
        await attach_environment_status([doc], main_id)
    return _serialize(doc or {})


@router.delete("/{skill_id}")
async def delete_skill(skill_id: str, current_user: dict = Depends(get_current_admin_user)) -> dict[str, str]:
    main_id = str(current_user.get("main_id") or "default")
    db = get_db()
    existing = await db.skills.find_one(
        {"_id": str(skill_id), "main_id": main_id},
        {"package_id": 1, "previous_package_ids": 1, "draft.package_id": 1},
    )
    result = await db.skills.delete_one({"_id": str(skill_id), "main_id": main_id})
    if not result.deleted_count:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="技能不存在")
    if existing:
        package_ids = [
            str(existing.get("package_id") or ""),
            str((existing.get("draft") or {}).get("package_id") or ""),
            *[str(item) for item in existing.get("previous_package_ids") or []],
        ]
        await db.skill_packages.delete_many({"_id": {"$in": [item for item in package_ids if item]}})
    await notify_resource_deleted("skill", main_id, str(skill_id))
    return {"id": skill_id}


async def ensure_indexes() -> None:
    db = get_db()
    await db.skills.create_index([("main_id", 1), ("updated_at", -1)], name="skills_main_updated")
    await db.skills.create_index([("main_id", 1), ("name", 1)], name="skills_main_name")
    await db.skills.create_index([("main_id", 1), ("enabled", 1), ("updated_at", -1)], name="skills_main_enabled_updated")
    await db.skills.create_index(
        [("main_id", 1), ("package_slug", 1)], unique=True,
        partialFilterExpression={"source_kind": "zip"}, name="organization_zip_skill_slug",
    )
