"""Formal Chat API backed exclusively by the DSH runtime application."""

# allow: SIZE_OK — pre-existing oversized endpoint module (466 pure LOC before
# todo 7); the session-sharing plan pins it as the single-file seam by line
# number for todos 7/15/17, so a split is a later todo's decision, not T07's.

from __future__ import annotations

from app.dsh_runtime.desktop_rotation import DesktopSuccessor, rotate_desktop
from app.knowledge_references.models import KnowledgeReference

import os
from typing import Any, Literal

from bson import ObjectId
from fastapi import APIRouter, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from app.api.endpoints.auth import _resolve_session_user
from app.api.dsh_access_messages import (
    code_capability_denied,
    desktop_automation_capability_denied,
)
from app.assets import hub as asset_hub
from app.enterprise_capabilities.availability.errors import ProfileDependencyUnavailable
from app.core.config import get_settings
from app.core.db import get_db
from app.core.quota_policy import QuotaExceededError, assert_quota_available
from app.core.tenant import resolve_main_id
from app.dsh_runtime.application import dsh_runtime_application
from app.dsh_runtime.chat_service import ConversationBusyError, STREAM_HEARTBEAT_SECONDS
from app.dsh_runtime.conversation import ConversationRepository
from app.dsh_runtime.conversation.participants_repository import (
    SessionParticipantsRepository,
)
from app.dsh_runtime.conversation.repository import (
    MessageSequenceConflict,
    UserMessageIdConflict,
)
from app.dsh_runtime.errors import DshRuntimeError
from app.dsh_runtime.session_live import MESSAGE_ID_RE
from app.dsh_runtime.turn_cancellation import (
    CancelNotAllowedError,
    assert_run_initiator,
    member_conversation,
)
from app.utils.uploads import read_upload_with_limit
from app.services import attachment_parse
from app.dsh_runtime.desktop_binding import DesktopSessionIdentity
from app.dsh_runtime.turn_admission import admit_skill_selection
from app.governance.position_policy import MongoEmployeePolicyResolver
from app.governance.audit import record_position_policy_event
from app.governance.topic_admission import TopicAdmissionDenied


router = APIRouter(tags=["dsh-chat"])


async def _require_code_capability(tenant_id: str, user_id: str, accept_language: str | None = None) -> None:
    policy = await MongoEmployeePolicyResolver().resolve(tenant_id, user_id)
    if not policy.allows_capability("code_generation"):
        await record_position_policy_event(
            tenant_id=tenant_id, user_id=user_id, action="capability.denied", target="code_generation",
        )
        raise HTTPException(
            status_code=403,
            detail={"code": "position_role_denied", "message": code_capability_denied(accept_language)},
        )


async def _require_desktop_preset_capability(
    tenant_id: str,
    user_id: str,
    preset_id: str,
    accept_language: str | None = None,
) -> None:
    if preset_id != "askai-desktop-native":
        await _require_code_capability(tenant_id, user_id, accept_language)
        return
    policy = await MongoEmployeePolicyResolver().resolve(tenant_id, user_id)
    if policy.allows_capability("browser_automation") or policy.allows_capability("code_generation"):
        return
    await record_position_policy_event(
        tenant_id=tenant_id,
        user_id=user_id,
        action="capability.denied",
        target="browser_automation",
    )
    raise HTTPException(
        status_code=403,
        detail={
            "code": "position_role_denied",
            "message": desktop_automation_capability_denied(accept_language),
        },
    )


class Attachment(BaseModel):
    object_path: str | None = None
    url: str | None = None
    signed_url: str | None = None
    filename: str | None = None
    content_type: str | None = None
    size: int | None = None


class Message(BaseModel):
    role: str
    content: str
    images: list[Attachment] | None = None
    documents: list[Attachment] | None = None
    knowledge_references: list[KnowledgeReference] = Field(default_factory=list, max_length=20)


class ChatRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    messages: list[Message]
    reasoning_level: str | None = Field(default=None, alias="reasoningLevel", pattern=r"^[a-z]{1,16}$")
    model: str | None = None
    model_id: str | None = Field(default=None, alias="modelId")
    output_spec: dict[str, Any] | None = None
    upstream_context: dict[str, Any] | None = None
    knowledge_qa_enabled: bool = Field(
        default=False,
        alias="knowledgeQaEnabled",
        description="Strict internal-knowledge-only mode. False keeps DSH automatic retrieval enabled.",
    )
    knowledge_base_ids: list[str] | None = Field(default=None, alias="knowledgeBaseIds")
    timezone: str | None = Field(default=None, min_length=1, max_length=100)
    agent_key: str | None = Field(
        default=None,
        alias="agentKey",
        max_length=48,
        description="Business sub-agent key. Applies the published agent profile defaults "
        "(model, knowledge scope, default skill, tool allowlist, business instructions).",
    )
    tool_auth: dict[str, Any] | None = Field(
        default=None,
        alias="toolAuth",
        description="Caller-supplied per-turn tool credentials (pass-through auth). "
        "Map of tool authKey / external tool id / tool name to headers or bearer/api_key token. "
        "Never sent to the model; applied to that turn's outbound HTTP/MCP tool calls only.",
    )


class CancelRequest(BaseModel):
    session_id: str


class DesktopRuntimeProfileRequest(BaseModel):
    local_workspace: bool = Field(default=False, alias="localWorkspace")
    model_id: str | None = Field(default=None, alias="modelId")
    profile_version: str | None = Field(default=None, alias="profileVersion", max_length=128)


class DesktopSessionCommitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    runtime_id: str = Field(min_length=1, max_length=256)
    kernel_session_id: str = Field(min_length=1, max_length=256)
    dsh_workspace_id: str = Field(min_length=1, max_length=256)
    profile_version: str = Field(min_length=1, max_length=256)
    model_instance_id: str = Field(min_length=1, max_length=256)
    device_id: str = Field(min_length=1, max_length=256)
    source_workspace_id: str = Field(min_length=1, max_length=256)
    git_branch: str | None = Field(default=None, max_length=256)
    source_ref: str | None = Field(default=None, max_length=512)
    base_commit: str | None = Field(default=None, pattern=r"^[0-9a-fA-F]{40,64}$")
    detached_head: bool = False
    execution_mode: Literal["local", "worktree"] = "local"
    worktree: bool = False
    title: str = Field(default="Code task", max_length=500)


class DesktopNativeSessionCommitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    runtime_id: str = Field(min_length=1, max_length=256)
    kernel_session_id: str = Field(min_length=1, max_length=256)
    profile_version: str = Field(min_length=1, max_length=256)
    model_instance_id: str = Field(min_length=1, max_length=256)
    device_id: str = Field(min_length=1, max_length=256)
    title: str = Field(default="Desktop task", max_length=500)


class DesktopTurnStartRequest(BaseModel):
    reasoning_level: str | None = Field(default=None, pattern=r"^[a-z]{1,16}$")
    model_config = ConfigDict(extra="forbid")
    device_id: str = Field(min_length=1, max_length=256)
    message_id: str = Field(min_length=1, max_length=256)
    text: str = Field(min_length=1, max_length=2_000_000)


class DesktopGitStateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    device_id: str = Field(min_length=1, max_length=256)
    git_branch: str = Field(min_length=1, max_length=256)
    head_commit: str = Field(pattern=r"^[0-9a-fA-F]{40,64}$")


class DesktopTurnEventsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    device_id: str = Field(min_length=1, max_length=256)
    message_id: str = Field(min_length=1, max_length=256)
    events: list[dict[str, Any]] = Field(max_length=500)


class DesktopTurnCancelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    device_id: str = Field(min_length=1, max_length=256)
    reason: str = Field(default="user_cancelled", min_length=1, max_length=200)


class DesktopRuntimeRebindRequest(BaseModel):
    successor: DesktopSuccessor | None = None
    model_config = ConfigDict(extra="forbid")
    device_id: str = Field(min_length=1, max_length=256)
    runtime_id: str = Field(min_length=1, max_length=256)
    profile_version: str = Field(min_length=1, max_length=256)


class ApiResponse(BaseModel):
    code: int = 0
    message: str | None = None
    data: object | None = None


def _latest_user(request: ChatRequest) -> Message:
    for message in reversed(request.messages):
        if message.role.strip().lower() == "user":
            return message
    raise HTTPException(status_code=400, detail="A user message is required")


async def _identity(authorization: str | None) -> tuple[str, str, dict[str, Any]]:
    resolved = await _resolve_session_user(authorization if isinstance(authorization, str) else None)
    user = resolved["user"]
    return resolve_main_id(resolved["main_id"]), str(user.get("_id") or ""), user


def _accepted_user_message_id(candidate: str | None) -> str | None:
    """Parse the optional client turn identity at the request boundary.

    Session-sharing realtime plan todo 4: a missing, overlong, or unsafe
    ``X-User-Message-Id`` is ignored - never a 4xx by itself - so the turn
    falls back to the server-minted id and authoritative reconciliation.
    """
    if not isinstance(candidate, str) or not MESSAGE_ID_RE.fullmatch(candidate):
        return None
    return candidate


@router.post("/chat/completions")
async def chat_completions(
    request: ChatRequest,
    authorization: str | None = Header(default=None),
    x_user_message_id: str | None = Header(default=None),
):
    return await _start_chat_completions(
        request,
        authorization,
        user_message_id=_accepted_user_message_id(x_user_message_id),
    )


async def _start_chat_completions(
    request: ChatRequest,
    authorization: str | None,
    *,
    trusted_turn_context: dict[str, Any] | None = None,
    user_message_id: str | None = None,
):
    """Internal start helper; trusted context is never part of ChatRequest."""
    tenant_id, user_id, user = await _identity(authorization)
    try:
        await assert_quota_available(tenant_id, user)
    except QuotaExceededError as exc:
        raise HTTPException(status_code=402, detail=str(exc)) from exc
    latest = _latest_user(request)
    text = latest.content.strip()
    if not text:
        raise HTTPException(status_code=400, detail="A non-empty text message is required")
    output_spec = dict(request.output_spec or {})
    conversation_id = str(output_spec.get("task_id") or output_spec.get("session_id") or "").strip() or None
    agent: dict[str, Any] | None = None
    if request.agent_key:
        from app.business_agents import load_published_agent
        agent = await load_published_agent(tenant_id, request.agent_key)
        if agent is None:
            raise HTTPException(
                status_code=404,
                detail={"code": "business_agent_not_found", "message": "业务 Agent 不存在、已停用或尚未发布"},
            )
    else:
        # Default chat (no agent specified): hand business requests over to the
        # matching published business agent so the standard-block flow
        # (config-drawer → itinerary-plan → artifact → booking choice …) runs
        # exactly as it does in an agent-bound chat. Standard-block
        # continuations keep the conversation's bound agent; generic chat
        # questions still stay with the default assistant.
        from app.business_agents import auto_route_agent
        requested_model_id = str(request.model_id or output_spec.get("model_id") or "").strip() or None
        agent = await auto_route_agent(
            tenant_id, conversation_id, text, model_instance_id=requested_model_id,
        )
    selected_skill_id = str(output_spec.get("selected_skill_id") or output_spec.get("selectedSkillId") or "").strip()
    if not selected_skill_id and agent:
        selected_skill_id = str(agent.get("default_skill_id") or "").strip()
    try:
        skill_selection = await admit_skill_selection(
            tenant_id=tenant_id,
            user_id=user_id,
            selected_skill_id=selected_skill_id,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (LookupError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if skill_selection.selected_command_id and (
        latest.images or latest.documents or latest.knowledge_references
    ):
        raise HTTPException(status_code=400, detail="plugin_command_attachments_not_supported")
    from app.product.operations import govern_chat_selection
    await govern_chat_selection(request, main_id=tenant_id, user_id=user_id,
                               selection=skill_selection, user_message_id=user_message_id)
    # F2 re-admission (no new client contract): the stable claim token is
    # derived from the already-validated, already-echoed X-User-Message-Id —
    # a retry of the same client message re-admits the same turn
    # (claim_turn_authorized's same-token fallback), a different message mints
    # a different token and still fast-409s. The claim: prefix keeps the token
    # domain separate from raw ids. Absent id ⇒ None (fresh mint, as today).
    claim_token = f"claim:{user_message_id}" if user_message_id else None
    agent_model = str((agent or {}).get("model_instance_id") or "").strip()
    effective_model_id = str(request.model_id or output_spec.get("model_id") or "").strip() or agent_model or None
    # An explicit per-request reasoning level always wins; otherwise the
    # published business-agent snapshot supplies its own default.
    effective_reasoning_level = request.reasoning_level or str((agent or {}).get("reasoning_level") or "").strip() or None
    effective_knowledge_qa = bool(request.knowledge_qa_enabled or (agent or {}).get("knowledge_qa_enabled"))
    effective_knowledge_bases = request.knowledge_base_ids or (agent or {}).get("knowledge_base_ids") or None
    try:
        turn = await dsh_runtime_application.require_chat().prepare_turn(
            tenant_id=tenant_id,
            user_id=user_id,
            conversation_id=conversation_id,
            text=text,
            model_instance_id=effective_model_id,
            timezone_name=request.timezone,
            **({"reasoning_level": effective_reasoning_level} if effective_reasoning_level else {}),
            images=[item.model_dump(mode="json") for item in list(latest.images or [])],
            documents=[item.model_dump(mode="json") for item in list(latest.documents or [])],
            knowledge_references=[item.model_dump() for item in latest.knowledge_references],
            knowledge_qa_enabled=effective_knowledge_qa,
            knowledge_base_ids=effective_knowledge_bases,
            trusted_turn_context=trusted_turn_context,
            claim_token=claim_token,
            language_name=str(output_spec.get("language") or output_spec.get("locale") or "") or None,
            selected_writing_skill_id=skill_selection.selected_writing_skill_id,
            selected_skill_id=skill_selection.selected_skill_id,
            selected_command_id=skill_selection.selected_command_id,
            user_message_id=user_message_id,
            agent_key=str(agent.get("key") or "") if agent else None,
            tool_auth=request.tool_auth,
        )
    except ConversationBusyError as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "session_already_running", "message": str(exc), "session_id": conversation_id},
        ) from exc
    except TopicAdmissionDenied as exc:
        raise HTTPException(status_code=403, detail={"code": "topic_admission_denied", "message": str(exc)}) from exc
    except PermissionError as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": "model_access_denied", "message": str(exc)},
        ) from exc
    except MessageSequenceConflict as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": exc.code, "message": str(exc), "session_id": exc.conversation_id},
        ) from exc
    except UserMessageIdConflict as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": exc.code, "message": str(exc), "session_id": exc.conversation_id},
        ) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except DshRuntimeError as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "dsh_runtime_unavailable", "message": str(exc), "retryable": True},
        ) from exc
    if agent is not None:
        from app.business_agents import bind_conversation_agent
        await bind_conversation_agent(tenant_id, turn.conversation_id, agent)
    return StreamingResponse(
        dsh_runtime_application.require_chat().stream(turn, tenant_id=tenant_id, user_id=user_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "X-Chat-Heartbeat-Seconds": str(STREAM_HEARTBEAT_SECONDS),
            "X-Session-Id": turn.conversation_id,
            "X-Message-Id": turn.message_id,
            "X-User-Message-Id": turn.user_message_id,
            "X-Execution-Protocol": "3",
            "X-Agent-Kernel": "dsh",
        },
    )


@router.post("/chat")
async def chat_entry(
    request: ChatRequest,
    authorization: str | None = Header(default=None),
):
    return await chat_completions(request, authorization)


@router.post("/desktop/dsh/runtime-profile", response_model=ApiResponse)
async def desktop_runtime_profile(
    payload: DesktopRuntimeProfileRequest,
    authorization: str | None = Header(default=None),
    accept_language: str | None = Header(default=None),
) -> ApiResponse:
    """Issue an authenticated, short-lived Runtime Profile for Electron main only."""
    tenant_id, user_id, user = await _identity(authorization)
    preset_id = "code" if payload.local_workspace else "askai-desktop-native"
    await _require_desktop_preset_capability(tenant_id, user_id, preset_id, accept_language)
    await record_position_policy_event(
        tenant_id=tenant_id,
        user_id=user_id,
        action="capability.used",
        target="code_generation" if payload.local_workspace else "browser_automation",
    )
    try:
        await assert_quota_available(tenant_id, user)
        prepared = await dsh_runtime_application.require_desktop_bootstrap().prepare(
            tenant_id=tenant_id,
            user_id=user_id,
            model_instance_id=str(payload.model_id or "").strip() or None,
            requested_profile_version=str(payload.profile_version or "").strip() or None,
            # Both Electron presets run locally. Capability checks above use the requested preset.
            local_workspace=True,
        )
    except ProfileDependencyUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "runtime_profile_dependency_unavailable", "message": str(exc)},
            headers={"Retry-After": "5"},
        ) from exc
    except QuotaExceededError as exc:
        raise HTTPException(
            status_code=402,
            detail={"code": "quota_exhausted", "message": str(exc)},
        ) from exc
    except PermissionError as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": "model_access_denied", "message": str(exc)},
        ) from exc
    except (LookupError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ApiResponse(code=0, message="ok", data={
        "tenant_id": tenant_id,
        "profile_version": prepared.profile_version,
        "model_instance_id": prepared.model_instance_id,
        "model_profile": prepared.model_profile,
    })


@router.post("/desktop/dsh/capability-check", response_model=ApiResponse)
async def desktop_code_capability_check(
    authorization: str | None = Header(default=None),
    accept_language: str | None = Header(default=None),
) -> ApiResponse:
    tenant_id, user_id, _ = await _identity(authorization)
    await _require_code_capability(tenant_id, user_id, accept_language)
    return ApiResponse(code=0, message="ok", data={"allowed": True})


@router.post("/desktop/dsh/sessions/commit", response_model=ApiResponse)
async def desktop_session_commit(
    payload: DesktopSessionCommitRequest,
    authorization: str | None = Header(default=None),
    accept_language: str | None = Header(default=None),
) -> ApiResponse:
    tenant_id, user_id, _ = await _identity(authorization)
    await _require_code_capability(tenant_id, user_id, accept_language)
    try:
        binding = await dsh_runtime_application.require_desktop_bindings().commit(
            tenant_id=tenant_id,
            user_id=user_id,
            identity=DesktopSessionIdentity(
                runtime_id=payload.runtime_id,
                kernel_session_id=payload.kernel_session_id,
                dsh_workspace_id=payload.dsh_workspace_id,
                profile_version=payload.profile_version,
                model_instance_id=payload.model_instance_id,
                device_id=payload.device_id,
                source_workspace_id=payload.source_workspace_id,
                git_branch=payload.git_branch,
                source_ref=payload.source_ref,
                base_commit=payload.base_commit,
                detached_head=payload.detached_head,
                execution_mode=payload.execution_mode,
                worktree=payload.worktree,
            ),
            title=payload.title,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return ApiResponse(code=0, message="ok", data={
        "conversation_id": str(binding["conversation_id"]),
        "binding_id": str(binding["binding_id"]),
        "execution_location": "desktop",
        "preset_id": "code",
    })


@router.post("/desktop/dsh/native-sessions/commit", response_model=ApiResponse)
async def desktop_native_session_commit(
    payload: DesktopNativeSessionCommitRequest,
    authorization: str | None = Header(default=None),
    accept_language: str | None = Header(default=None),
) -> ApiResponse:
    tenant_id, user_id, _ = await _identity(authorization)
    await _require_desktop_preset_capability(
        tenant_id, user_id, "askai-desktop-native", accept_language
    )
    try:
        binding = await dsh_runtime_application.require_desktop_bindings().commit(
            tenant_id=tenant_id,
            user_id=user_id,
            identity=DesktopSessionIdentity(
                runtime_id=payload.runtime_id,
                kernel_session_id=payload.kernel_session_id,
                dsh_workspace_id="",
                profile_version=payload.profile_version,
                model_instance_id=payload.model_instance_id,
                device_id=payload.device_id,
                source_workspace_id="",
                preset_id="askai-desktop-native",
                execution_mode="local",
                worktree=False,
            ),
            title=payload.title,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return ApiResponse(code=0, message="ok", data={
        "conversation_id": str(binding["conversation_id"]),
        "binding_id": str(binding["binding_id"]),
        "execution_location": "desktop",
        "preset_id": "askai-desktop-native",
    })


@router.post("/desktop/dsh/sessions/{kernel_session_id}/git-state", response_model=ApiResponse)
async def desktop_git_state(
    kernel_session_id: str,
    payload: DesktopGitStateRequest,
    authorization: str | None = Header(default=None),
) -> ApiResponse:
    tenant_id, user_id, _ = await _identity(authorization)
    try:
        await dsh_runtime_application.require_desktop_bindings().update_git_state(
            tenant_id=tenant_id,
            user_id=user_id,
            device_id=payload.device_id,
            kernel_session_id=kernel_session_id,
            git_branch=payload.git_branch,
            head_commit=payload.head_commit,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return ApiResponse(code=0, message="ok", data={"updated": True})


@router.post("/desktop/dsh/sessions/{kernel_session_id}/turns/start", response_model=ApiResponse)
async def desktop_turn_start(
    kernel_session_id: str,
    payload: DesktopTurnStartRequest,
    authorization: str | None = Header(default=None),
    accept_language: str | None = Header(default=None),
) -> ApiResponse:
    tenant_id, user_id, _ = await _identity(authorization)
    desktop_bindings = dsh_runtime_application.require_desktop_bindings()
    preset_id = "code"
    if hasattr(desktop_bindings, "binding_preset"):
        try:
            preset_id = await desktop_bindings.binding_preset(
                tenant_id=tenant_id,
                user_id=user_id,
                device_id=payload.device_id,
                kernel_session_id=kernel_session_id,
            )
        except (LookupError, ValueError):
            preset_id = "code"
    await _require_desktop_preset_capability(tenant_id, user_id, preset_id, accept_language)
    try:
        await dsh_runtime_application.require_topic_admission().require(
            main_id=tenant_id, user_id=user_id, text=payload.text,
        )
    except TopicAdmissionDenied as exc:
        raise HTTPException(status_code=403, detail={"code": "topic_admission_denied", "message": str(exc)}) from exc
    try:
        data = await dsh_runtime_application.require_desktop_bindings().start_turn(
            tenant_id=tenant_id, user_id=user_id, device_id=payload.device_id,
            kernel_session_id=kernel_session_id, text=payload.text,
            **({"reasoning_level": payload.reasoning_level} if payload.reasoning_level else {}),
            message_id=payload.message_id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return ApiResponse(code=0, message="ok", data=data)


@router.get("/desktop/dsh/conversations/{conversation_id}/binding", response_model=ApiResponse)
async def desktop_conversation_binding(
    conversation_id: str,
    device_id: str,
    authorization: str | None = Header(default=None),
) -> ApiResponse:
    tenant_id, user_id, _ = await _identity(authorization)
    try:
        binding = await dsh_runtime_application.require_desktop_bindings().resolve(
            tenant_id=tenant_id, user_id=user_id, device_id=device_id,
            conversation_id=conversation_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if binding is None:
        return ApiResponse(code=0, message="ok", data=None)
    return ApiResponse(code=0, message="ok", data={
        "runtime_id": str(binding["runtime_id"]),
        "kernel_session_id": str(binding["kernel_session_id"]),
        "dsh_workspace_id": str(binding.get("dsh_workspace_id") or ""),
        "preset_id": str(binding.get("preset_id") or "code"),
        "profile_version": str(binding["profile_version"]),
        "model_instance_id": str(binding["model_instance_id"]),
        "conversation_id": str(binding["conversation_id"]),
        "binding_id": str(binding["binding_id"]),
        "source_workspace_id": str(binding.get("source_workspace_id") or ""),
        "git_branch": binding.get("git_branch"),
        "base_commit": binding.get("base_commit"),
        "worktree": bool(binding.get("worktree")),
    })


@router.post("/desktop/dsh/conversations/{conversation_id}/runtime", response_model=ApiResponse)
async def desktop_conversation_runtime_rebind(
    conversation_id: str,
    payload: DesktopRuntimeRebindRequest,
    authorization: str | None = Header(default=None),
) -> ApiResponse:
    tenant_id, user_id, _ = await _identity(authorization)
    if await SessionParticipantsRepository(get_db()).list(conversation_id, tenant_id=tenant_id):
        # Session-sharing plan todo 17: rebinding to a desktop Runtime while
        # the conversation has an active participant would strand them - their
        # turns fail the non-server rejection (ValueError -> 400) and revoke
        # does not remove existing participants. Refuse (409) instead of the
        # rejected auto-revoke alternative.
        raise HTTPException(
            status_code=409,
            detail={
                "code": "session_shared_rebind_blocked",
                "message": "This conversation has active participants and cannot be rebound to a desktop Runtime",
            },
        )
    try:
        if payload.successor:
            result = await rotate_desktop(
                dsh_runtime_application.require_desktop_bindings(), dsh_runtime_application.require_desktop_bootstrap(),
                tenant_id=tenant_id, user_id=user_id, conversation_id=conversation_id, request=payload,
                authorize=_require_desktop_preset_capability,
            )
            return ApiResponse(code=0, message="ok", data=result)
        await dsh_runtime_application.require_desktop_bindings().rebind_runtime(
            tenant_id=tenant_id, user_id=user_id, device_id=payload.device_id,
            conversation_id=conversation_id, profile_version=payload.profile_version,
            runtime_id=payload.runtime_id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return ApiResponse(code=0, message="ok", data={"runtime_id": payload.runtime_id})


@router.post("/desktop/dsh/sessions/{kernel_session_id}/turns/events", response_model=ApiResponse)
async def desktop_turn_events(
    kernel_session_id: str,
    payload: DesktopTurnEventsRequest,
    authorization: str | None = Header(default=None),
    accept_language: str | None = Header(default=None),
) -> ApiResponse:
    tenant_id, user_id, _ = await _identity(authorization)
    desktop_bindings = dsh_runtime_application.require_desktop_bindings()
    preset_id = "code"
    if hasattr(desktop_bindings, "binding_preset"):
        try:
            preset_id = await desktop_bindings.binding_preset(
                tenant_id=tenant_id,
                user_id=user_id,
                device_id=payload.device_id,
                kernel_session_id=kernel_session_id,
            )
        except (LookupError, ValueError):
            preset_id = "code"
    await _require_desktop_preset_capability(tenant_id, user_id, preset_id, accept_language)
    try:
        data = await desktop_bindings.project_events(
            tenant_id=tenant_id, user_id=user_id, device_id=payload.device_id,
            kernel_session_id=kernel_session_id, message_id=payload.message_id,
            events=payload.events,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return ApiResponse(code=0, message="ok", data=data)


@router.post("/desktop/dsh/sessions/{kernel_session_id}/turns/cancel", response_model=ApiResponse)
async def desktop_turn_cancel(
    kernel_session_id: str,
    payload: DesktopTurnCancelRequest,
    authorization: str | None = Header(default=None),
) -> ApiResponse:
    tenant_id, user_id, _ = await _identity(authorization)
    try:
        data = await dsh_runtime_application.require_desktop_bindings().cancel_turn(
            tenant_id=tenant_id, user_id=user_id, device_id=payload.device_id,
            kernel_session_id=kernel_session_id, reason=payload.reason,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return ApiResponse(code=0, message="ok", data=data)


async def _member_message(*, tenant_id: str, user_id: str, message_id: str) -> dict[str, Any] | None:
    """Resolve the polled message when the viewer is a conversation member.

    Membership = the conversation owner OR an active participant row
    (session-sharing plan todo 7; the owner never gets a participant row).
    Any other viewer - non-member, removed member, cross-tenant - cannot see
    the message at all, so every denial is a 404 at the caller (existence
    disclosure avoidance, pinned by todo 4's status matrix).
    """
    db = get_db()
    message = await ConversationRepository(db).message(
        message_id, tenant_id=tenant_id, user_id=user_id
    )
    if message is None:
        return None
    conversation_id = str(message.get("session_id") or "")
    if not ObjectId.is_valid(conversation_id):
        return None
    session = await db.chat_sessions.find_one(
        {"_id": ObjectId(conversation_id), "main_id": tenant_id}
    )
    if session is None:
        return None
    if str(session.get("user_id") or "") == user_id:
        return message
    if await SessionParticipantsRepository(db).is_member(
        conversation_id, tenant_id=tenant_id, user_id=user_id
    ):
        return message
    return None


@router.get("/chat/messages/{message_id}/events", response_model=ApiResponse)
async def chat_message_events(
    message_id: str,
    after: int = 0,
    after_cursor: int | None = None,
    authorization: str | None = Header(default=None),
) -> ApiResponse:
    tenant_id, user_id, _ = await _identity(authorization)
    cursor = max(0, int(after if after_cursor is None else after_cursor))
    if await _member_message(tenant_id=tenant_id, user_id=user_id, message_id=message_id) is None:
        raise HTTPException(status_code=404, detail="message_not_found")
    try:
        data = await dsh_runtime_application.require_chat().snapshot(
            message_id,
            tenant_id=tenant_id,
            user_id=user_id,
            after_cursor=cursor,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="message_not_found") from exc
    return ApiResponse(code=0, message="ok", data=data)


async def _require_cancel_initiator(*, tenant_id: str, user_id: str, conversation_id: str) -> None:
    """Session-sharing plan todo 15: cancel is initiator-only, enforced
    server-side BEFORE the approval-clearing call - require_tools()
    .cancel_conversation's ActiveCapabilityExecutions bridge cancels every
    in-flight execution for the conversation regardless of user, so a
    non-initiator member (the session owner included) must never reach it.
    Denials: 404 = cannot see (non-member, unknown/malformed id,
    cross-tenant - the todo-4 status matrix); 403 = can see but is not the
    run's initiator (a removed member included; a run with no recorded
    initiator fails closed).
    """
    db = get_db()
    try:
        conversation = await member_conversation(
            db,
            SessionParticipantsRepository(db),
            conversation_id,
            tenant_id=tenant_id,
            user_id=user_id,
        )
        assert_run_initiator(conversation, conversation_id=conversation_id, user_id=user_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="session_not_found") from exc
    except CancelNotAllowedError as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": exc.code, "message": str(exc), "session_id": exc.conversation_id},
        ) from exc


@router.post("/chat/cancel", response_model=ApiResponse)
async def chat_cancel(
    payload: CancelRequest,
    authorization: str | None = Header(default=None),
) -> ApiResponse:
    tenant_id, user_id, _ = await _identity(authorization)
    # Session-sharing plan todo 15 (guard-before-try, T17's convention): the
    # initiator-only gate fires before the approval-clearing call, so a
    # non-initiator never reaches it.
    await _require_cancel_initiator(
        tenant_id=tenant_id, user_id=user_id, conversation_id=payload.session_id
    )
    try:
        await dsh_runtime_application.require_tools().cancel_conversation(
            tenant_id=tenant_id,
            user_id=user_id,
            conversation_id=payload.session_id,
        )
        cancelled = await dsh_runtime_application.require_chat().cancel(
            payload.session_id,
            tenant_id=tenant_id,
            user_id=user_id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="session_not_found") from exc
    except CancelNotAllowedError as exc:
        # Defense in depth: the coordinator enforces the same initiator-only
        # gate; a state change between the two checks surfaces here.
        raise HTTPException(
            status_code=403,
            detail={"code": exc.code, "message": str(exc), "session_id": exc.conversation_id},
        ) from exc
    except DshRuntimeError as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "dsh_cancel_pending", "message": str(exc), "retryable": True},
        ) from exc
    return ApiResponse(code=0 if cancelled else 404, message="ok" if cancelled else "session_not_found")


@router.post("/chat/upload-image", response_model=ApiResponse)
async def upload_chat_image(
    user_id: str = Form(default=""),
    file: UploadFile = File(...),
    authorization: str | None = Header(default=None),
) -> ApiResponse:
    tenant_id, authenticated_user_id, _ = await _identity(authorization)
    if not (file.content_type or "").startswith("image/"):
        raise HTTPException(status_code=400, detail="Only image uploads are supported")
    settings = get_settings()
    content = await read_upload_with_limit(file, max_bytes=settings.MAX_UPLOAD_IMAGE_BYTES, label="Image upload")
    filename = file.filename or "chat_image.bin"
    try:
        hub = asset_hub.get_hub()
        source_asset, source_version = await hub.create_asset(
            main_id=tenant_id, user_id=authenticated_user_id, role="source", kind="image",
            title=filename, content=content,
            mime=file.content_type or "application/octet-stream", filename=filename,
            author="user", summary="用户上传图片", visible=False,
            producer={"type": "upload", "name": "chat_upload_image", "version": "v1"},
        )
        object_path = str(source_version.get("object_key") or "")
        url = str(hub.public_url(source_version) or "")
    except Exception as exc:
        raise HTTPException(status_code=503, detail="asset_registry_unavailable") from exc
    # Images ride the same chat_uploads record and background parse pipeline:
    # OCR tries the configured multimodal vision model first, then document-parser.
    await get_db().chat_uploads.update_one(
        {"_id": object_path},
        {
            "$set": {
                "user_id": authenticated_user_id,
                "main_id": tenant_id,
                "filename": filename,
                "content_type": file.content_type,
                "size": len(content),
                "source_asset_id": source_asset["_id"],
                "source_asset_version": 1,
                **attachment_parse.pending_fields(),
            }
        },
        upsert=True,
    )
    attachment_parse.start_parse_task(object_path, main_id=tenant_id, user_id=authenticated_user_id)
    return ApiResponse(code=0, message="success", data={
        "object_path": object_path,
        "url": url,
        "signed_url": url,
        "filename": filename,
        "content_type": file.content_type,
        "size": len(content),
        "parse_status": attachment_parse.STATUS_PENDING,
        "parse_key": object_path,
        "assetId": source_asset["_id"],
        "assetRole": "source",
    })


@router.post("/chat/upload-document", response_model=ApiResponse)
async def upload_chat_document(
    user_id: str = Form(default=""),
    file: UploadFile = File(...),
    authorization: str | None = Header(default=None),
) -> ApiResponse:
    tenant_id, authenticated_user_id, _ = await _identity(authorization)
    filename = str(file.filename or "chat_document.bin").strip() or "chat_document.bin"
    ext = os.path.splitext(filename)[1].lower()
    allowed_exts = {".pdf", ".doc", ".docx", ".ppt", ".pptx", ".txt", ".md", ".html", ".htm", ".xlsx", ".xlsm", ".csv", ".tsv", ".xls"}
    if ext not in allowed_exts:
        raise HTTPException(status_code=400, detail="Unsupported document type")
    settings = get_settings()
    content = await read_upload_with_limit(file, max_bytes=settings.MAX_UPLOAD_DOCUMENT_BYTES, label="Document upload")
    try:
        hub = asset_hub.get_hub()
        source_asset, source_version = await hub.create_asset(
            main_id=tenant_id, user_id=authenticated_user_id, role="source",
            kind=ext.lstrip(".") or "document", title=filename, content=content,
            mime=file.content_type or "application/octet-stream",
            filename=filename, author="user", summary="用户上传文档", visible=False,
            producer={"type": "upload", "name": "chat_upload_document", "version": "v1"},
        )
        object_path = str(source_version.get("object_key") or "")
        url = str(hub.public_url(source_version) or "")
    except Exception as exc:
        raise HTTPException(status_code=503, detail="asset_registry_unavailable") from exc
    await get_db().chat_uploads.update_one(
        {"_id": object_path},
        {
            "$set": {
                "user_id": authenticated_user_id,
                "main_id": tenant_id,
                "filename": filename,
                "content_type": file.content_type,
                "size": len(content),
                "source_asset_id": source_asset["_id"],
                "source_asset_version": 1,
                **attachment_parse.pending_fields(),
            }
        },
        upsert=True,
    )
    # T-0099 §1.1: parse in the background; the upload response returns at once.
    attachment_parse.start_parse_task(object_path, main_id=tenant_id, user_id=authenticated_user_id)
    return ApiResponse(code=0, message="success", data={
        "object_path": object_path,
        "url": url,
        "signed_url": url,
        "filename": filename,
        "content_type": file.content_type,
        "size": len(content),
        "parse_status": attachment_parse.STATUS_PENDING,
        "parse_key": object_path,
        "assetId": source_asset["_id"],
        "assetRole": "source",
    })


@router.get("/chat/uploads/parse")
async def get_chat_upload_parse(
    object_path: str = Query(default=""),
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    """T-0099 §1.1: owner-scoped parse status/preview for one chat upload.

    The owner is always the bearer token's user + tenant; another user's upload
    (or an unknown object_path) is a 404.  ``markdown`` is only present once
    parse_status is ``done``.
    """
    tenant_id, authenticated_user_id, _ = await _identity(authorization)
    key = str(object_path or "").strip()
    if not key:
        raise HTTPException(status_code=404, detail="Chat upload not found")
    db = get_db()
    lookup = {"_id": key, "main_id": tenant_id, "user_id": authenticated_user_id}
    document = await db.chat_uploads.find_one(lookup)
    if not isinstance(document, dict):
        raise HTTPException(status_code=404, detail="Chat upload not found")
    status = str(document.get("parse_status") or "")
    if status not in attachment_parse.PARSE_STATUSES:
        # Legacy upload (pre T-0099): initialise lazily and parse on demand.
        await db.chat_uploads.update_one(
            {**lookup, "parse_status": {"$exists": False}},
            {"$set": attachment_parse.pending_fields()},
        )
        document = {**document, **attachment_parse.pending_fields()}
        status = attachment_parse.STATUS_PENDING
    if status == attachment_parse.STATUS_PENDING and not attachment_parse.is_parse_task_active(key):
        # Covers a worker restart that left a pending row behind; the worker
        # itself claims atomically, so repeated polls cannot double-parse.
        attachment_parse.start_parse_task(key, main_id=tenant_id, user_id=authenticated_user_id)
    elif (
        status == attachment_parse.STATUS_PARSING
        and not attachment_parse.is_parse_task_active(key)
        and attachment_parse.is_stale_parsing(document)
    ):
        # Recovery from a crashed worker: only after the 240 s stale window
        # (comfortably past the 180 s parse timeout) does a poll re-arm it.
        attachment_parse.start_parse_task(key, main_id=tenant_id, user_id=authenticated_user_id)
    return attachment_parse.parse_public_view(document, key)

@router.get("/dsh/conversations/{conversation_id}/sides")
async def side_list(conversation_id: str, authorization: str | None = Header(default=None)):
    tenant, user, _ = await _identity(authorization)
    return ApiResponse(data=await dsh_runtime_application.require_chat().sides.children(conversation_id, tenant, user))


@router.post("/dsh/conversations/{conversation_id}/sides")
async def side_fork(conversation_id: str, authorization: str | None = Header(default=None)):
    tenant, user, _ = await _identity(authorization)
    try:
        return ApiResponse(data=await dsh_runtime_application.require_chat().sides.fork(conversation_id, tenant, user))
    except LookupError as exc:
        raise HTTPException(404, "private_conversation_required") from exc
    except ValueError as exc:
        raise HTTPException(409, "unsupported_side_source") from exc
    except DshRuntimeError as exc:
        raise HTTPException(503, "side_runtime_unavailable") from exc
