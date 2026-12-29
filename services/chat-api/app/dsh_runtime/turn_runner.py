"""One DSH turn: immediate live delivery with ordered durable projection."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from time import monotonic
from typing import Any, Mapping

from app.memory.turn import prepare_memory
from app.memory.jobs import finish_memory
from app.business_agents import conversation_agent, load_published_agent
from app.dsh_runtime.bindings import KernelBindingRepository
from app.dsh_runtime.credential_lease import ActiveTurnCredentialLease
from app.dsh_runtime.contracts import ContentBlock, SendMode, SendRequest, TemporalContext
from app.dsh_runtime.conversation import ConversationRepository
from app.dsh_runtime.event_mapper import DshEventMapper
from app.dsh_runtime.events import KernelEventRepository, KernelEventWrite
from app.dsh_runtime.events.durable_writer import DurableKernelEventWriter
from app.dsh_runtime.events.live_stream import LiveTurnStream
from app.dsh_runtime.events.turn_channel import TurnEventRegistry
from app.dsh_runtime.events.tool_presentation import tool_presentations
from app.dsh_runtime.events.authoritative_delivery import AuthoritativeDeliveryGuard, DeliveryStore
from app.dsh_runtime.evidence_projection import (
    build_execution_evidence_event,
    project_execution_evidence,
)
from app.dsh_runtime.context_usage import capture_usage
from app.dsh_runtime.profile.continuation import continuation_text
from app.dsh_runtime.gateway import DshAgentKernelGateway
from app.dsh_runtime.profile.service import RuntimeProfilePublisher
from app.dsh_runtime.plugin_management.invocation import PluginInvocationRecorder
from app.dsh_runtime.turn_finalization import (
    TurnAssistantProjection,
    TurnStateFinalizer,
)
from app.dsh_runtime.turn_reply_buffer import classified_turn_events
from app.dsh_runtime.turn_output_directory import turn_output_prompt
from app.enterprise_capabilities.evidence import ExecutionEvidenceRepository
from app.dsh_runtime.image_input import image_content_blocks
from app.dsh_runtime.personal_inputs import stage_personal_inputs
from app.knowledge_references.admission import reference_prompt
from app.enterprise_capabilities.knowledge.usage_tracking import record_answer_usage
from app.movo_ui.protocol import UiContext, extract_directive
from app.movo_ui.service import handle_tool_ui, raw_tool_value
from app.movo_ui.ui_bindings import derive_binding_directive


logger = logging.getLogger(__name__)

_KERNEL_TURN_CONTEXT_KEYS = frozenset({
    "knowledge_qa_enabled", "knowledge_base_ids", "images", "documents", "browser_resume",
    "selected_writing_skill_id", "selected_skill_id", "product_execution",
})

# T-0095 REV-01: tool results may embed the job push token in browser-visible
# fields (the raw JSON text kept in ``result_summary``, or a passthrough
# ``pushToken`` key). The token is only ever stored server-side as a hash, so it
# is stripped from every public tool payload field before live delivery and
# durable persistence. Historical rows already on disk are not rewritten.
_SECRET_PAYLOAD_KEYS = frozenset({"pushToken", "push_token", "pushTokenHash", "push_token_hash"})
_SECRET_KEY_PATTERN = r'"(?:pushToken|push_token|pushTokenHash|push_token_hash)"'
_SECRET_VALUE_PATTERN = r'"(?:[^"\\]|\\.)*"'
_SECRET_MEMBER_BODY = _SECRET_KEY_PATTERN + r"\s*:\s*" + _SECRET_VALUE_PATTERN
# A complete member preceded by a comma: `,"pushToken":"…"` -> ""
_SECRET_MEMBER_LEADING_COMMA_RE = re.compile(r",\s*" + _SECRET_MEMBER_BODY)
# A complete member followed by a comma (first member): `"pushToken":"…",` -> ""
_SECRET_MEMBER_TRAILING_COMMA_RE = re.compile(_SECRET_MEMBER_BODY + r"\s*,\s*")
# `result_summary` is cut at 1000 chars: the member may lack its closing quote.
_SECRET_TAIL_LEADING_COMMA_RE = re.compile(r',\s*' + _SECRET_KEY_PATTERN + r'\s*:\s*"(?:[^"\\]|\\.)*$')
_SECRET_TAIL_STANDALONE_RE = re.compile(_SECRET_KEY_PATTERN + r'\s*:\s*"(?:[^"\\]|\\.)*$')
# A complete standalone member (only member of the JSON object).
_SECRET_MEMBER_STANDALONE_RE = re.compile(_SECRET_MEMBER_BODY)
# `result_summary` cut at 1000 chars may end right after the key (no value yet):
# `…,"pushToken"` / `…,"pushToken":` -> drop the dangling key fragment too.
_SECRET_TAIL_BARE_KEY_RE = re.compile(r",?\s*" + _SECRET_KEY_PATTERN + r"\s*:?\s*$")
# Double-encoded JSON inside a string: `\"pushToken\":\"…\"` (escaped quotes).
_SECRET_ESCAPED_KEY = r'\\"(?:pushToken|push_token|pushTokenHash|push_token_hash)\\"'
_SECRET_ESCAPED_VALUE = r'\\"(?:[^"\\]|\\.)*?\\"'
_SECRET_ESCAPED_MEMBER = _SECRET_ESCAPED_KEY + r"\s*:\s*" + _SECRET_ESCAPED_VALUE
_SECRET_ESCAPED_LEADING_COMMA_RE = re.compile(r",\s*" + _SECRET_ESCAPED_MEMBER)
_SECRET_ESCAPED_TRAILING_COMMA_RE = re.compile(_SECRET_ESCAPED_MEMBER + r"\s*,\s*")
_SECRET_ESCAPED_TAIL_RE = re.compile(
    r",?\s*" + _SECRET_ESCAPED_KEY + r"\s*(?::\s*(?:\\\"(?:[^\"\\]|\\.)*)?)?$"
)
_SECRET_ESCAPED_STANDALONE_RE = re.compile(_SECRET_ESCAPED_MEMBER)


def _redact_secret_text(text: str) -> str:
    """Remove ``pushToken``-style JSON members (key and value) from a string."""
    if (
        "pushToken" not in text
        and "push_token" not in text
        and "pushTokenHash" not in text
        and "push_token_hash" not in text
    ):
        return text
    redacted = _SECRET_MEMBER_LEADING_COMMA_RE.sub("", text)
    redacted = _SECRET_MEMBER_TRAILING_COMMA_RE.sub("", redacted)
    redacted = _SECRET_TAIL_LEADING_COMMA_RE.sub("", redacted)
    redacted = _SECRET_TAIL_STANDALONE_RE.sub("", redacted)
    redacted = _SECRET_MEMBER_STANDALONE_RE.sub("", redacted)
    redacted = _SECRET_ESCAPED_LEADING_COMMA_RE.sub("", redacted)
    redacted = _SECRET_ESCAPED_TRAILING_COMMA_RE.sub("", redacted)
    redacted = _SECRET_ESCAPED_STANDALONE_RE.sub("", redacted)
    redacted = _SECRET_ESCAPED_TAIL_RE.sub("", redacted)
    return _SECRET_TAIL_BARE_KEY_RE.sub("", redacted)


def _redact_public_tool_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of a browser-visible tool payload with push tokens removed.

    Mapping keys in ``_SECRET_PAYLOAD_KEYS`` are dropped entirely; string values
    (e.g. ``result_summary``) are redacted in place. Returns the same object when
    nothing needed to change, so callers can cheaply detect a no-op.
    """

    def walk(value: Any) -> Any:
        if isinstance(value, Mapping):
            cleaned: dict[str, Any] = {}
            dirty = False
            for key, inner in value.items():
                if str(key) in _SECRET_PAYLOAD_KEYS:
                    dirty = True
                    continue
                walked = walk(inner)
                if walked is not inner:
                    dirty = True
                cleaned[str(key)] = walked
            return cleaned if dirty else value
        if isinstance(value, (list, tuple)):
            items = [walk(item) for item in value]
            if any(new is not old for new, old in zip(items, value)):
                return items
            return value
        if isinstance(value, str):
            redacted = _redact_secret_text(value)
            return redacted if redacted != value else value
        return value

    result = walk(payload)
    return result if isinstance(result, dict) else payload


def kernel_turn_context(turn_context: dict[str, Any] | None) -> dict[str, Any]:
    return {
        key: value for key, value in dict(turn_context or {}).items()
        if key in _KERNEL_TURN_CONTEXT_KEYS
    }


class DshTurnRunner:
    def __init__(
        self,
        *,
        gateway: DshAgentKernelGateway,
        conversations: ConversationRepository,
        bindings: KernelBindingRepository,
        events: KernelEventRepository,
        profiles: RuntimeProfilePublisher,
        kernel_version: str,
        turn_events: TurnEventRegistry | None = None,
        execution_evidence: ExecutionEvidenceRepository | None = None,
        authoritative_deliveries: DeliveryStore | None = None,
        plugin_invocations: PluginInvocationRecorder | None = None,
        credential_refresh_interval_seconds: float = 240.0,
    ) -> str:
        self._gateway = gateway
        self._conversations = conversations
        self._bindings = bindings
        self._events = events
        self._profiles = profiles
        self._turn_events = turn_events
        self._execution_evidence = execution_evidence
        self._authoritative_deliveries = authoritative_deliveries
        self._plugin_invocations = plugin_invocations
        self._finalizer = TurnStateFinalizer(bindings, conversations)
        self._credential_refresh_interval_seconds = credential_refresh_interval_seconds
        self._mapper = DshEventMapper(kernel_version=kernel_version)

    async def run(
        self,
        *,
        binding: dict[str, Any],
        message_id: str,
        request_id: str,
        text: str,
        temporal_context: TemporalContext,
        live_stream: LiveTurnStream,
        turn_context: dict[str, Any] | None = None,
        image_owner_user_id: str | None = None,
    ) -> None:
        status = "interrupted"
        assistant_text = ""
        history_events: list[dict[str, Any]] = []
        started_at = monotonic()
        first_delta_at: float | None = None
        terminal_received_at: float | None = None
        native_event_count = 0
        delta_count = 0
        last_native_cursor = int(binding.get("event_cursor") or 0)
        terminal_projection: dict[str, Any] | None = None
        browser_intervention: dict[str, Any] | None = None
        writer_aborted = False
        successful_plugin_tools: set[str] = set()
        session_plugins: tuple[dict[str, Any], ...] = ()
        writer = DurableKernelEventWriter(
            events=self._events,
            bindings=self._bindings,
            binding_id=str(binding["binding_id"]),
            tenant_id=str(binding["tenant_id"]),
            user_id=str(binding["user_id"]),
            conversation_id=str(binding["conversation_id"]),
            message_id=message_id,
        )
        credential_lease = ActiveTurnCredentialLease(
            self._gateway,
            session_id=str(binding["kernel_session_id"]),
            interval_seconds=self._credential_refresh_interval_seconds,
        )
        try:
            profile = await self._profiles.get(str(binding["profile_version"]))
            session_plugins = tuple(dict(item) for item in (*profile.plugins, *profile.deferred_plugins))
            tool_ui = tool_presentations(profile)
            # movo.ui v2: the business agent bound to this conversation decides
            # page schema / default TTL for interactions created by tool results.
            agent_key: str | None = None
            agent_version: int | None = None
            # T-0098: turn-level memo for the uiBindings late-binding probe. An
            # unbound conversation pays the bounded RACE-01 retry at most once
            # per turn before the binding is looked up for declarative bindings.
            ui_binding_probe: dict[str, Any] = {}
            try:
                agent_binding = await conversation_agent(
                    str(binding["tenant_id"]), str(binding["conversation_id"])
                )
            except Exception:
                logger.warning(
                    "failed to resolve business agent for turn UI context",
                    extra={"event": "movo.ui.agent_binding_failed", "message_id": message_id},
                )
                agent_binding = None
            # The turn context names the business sub-agent that actually owns
            # THIS turn ("" for the generic assistant). Prefer it over the last
            # conversation binding so blocks produced by a generic turn are not
            # stamped with an older business agent.
            explicit_turn_agent = "agent_key" in (turn_context or {})
            if explicit_turn_agent:
                agent_key = str((turn_context or {}).get("agent_key") or "").strip() or None
            binding_key = str((agent_binding or {}).get("agent_key") or "").strip() if isinstance(agent_binding, dict) else ""
            if agent_key is None and not explicit_turn_agent and binding_key:
                agent_key = binding_key
            if isinstance(agent_binding, dict) and (not explicit_turn_agent or binding_key == (agent_key or "")):
                try:
                    agent_version = int(agent_binding.get("agent_version") or 0) or None
                except (TypeError, ValueError):
                    agent_version = None
            delivery_guard = AuthoritativeDeliveryGuard(
                store=self._authoritative_deliveries,
                tool_presentations=tool_ui,
                tenant_id=str(binding["tenant_id"]),
                user_id=str(binding["user_id"]),
                message_id=message_id,
            )
            # Re-baseline BEFORE send: after a resume the host journal is
            # rebuilt with cursors renumbered from 1, so the durable cursor
            # may point inside reimported history. Only post-head events flow.
            attach_after = await self._attach_cursor(binding, message_id)
            last_native_cursor = max(last_native_cursor, attach_after)
            skipped_stale = 0
            # Refresh before the first model call so a long-lived Runtime uses
            # the current speaker-scoped credential for usage attribution.
            await prepare_memory(binding, image_owner_user_id, text, message_id)
            await credential_lease.refresh_now()
            if turn_context:
                documents = list(turn_context.get("documents") or [])
                images = list(turn_context.get("images") or [])
                if documents or images:
                    staged = await stage_personal_inputs(binding, message_id, documents + images)
                    turn_context = {
                        **turn_context,
                        "documents": staged[:len(documents)],
                        "images": staged[len(documents):],
                    }
            image_blocks = await image_content_blocks(
                list((turn_context or {}).get("images") or []),
                user_id=image_owner_user_id or str(binding["user_id"]),
            )
            prompt = await continuation_text(self._conversations, binding, message_id, text)
            delivery_prompt = turn_output_prompt(binding, message_id)
            references = reference_prompt((turn_context or {}).get("knowledge_references") or [])
            # T-0099 §1.1: platform-parsed attachment summaries/excerpts for the
            # model. The user message stays exactly as persisted; only this
            # outgoing prompt gains a section. Any failure just omits it.
            attachment_context = ""
            try:
                from app.dsh_runtime.attachment_prompt import attachment_parse_prompt, compose_outgoing_text

                attachment_context = await attachment_parse_prompt(
                    list((turn_context or {}).get("documents") or []),
                    main_id=str(binding["tenant_id"]),
                    user_id=image_owner_user_id or str(binding["user_id"]),
                )
            except Exception:  # noqa: BLE001 - attachment summaries never block a turn
                logger.warning(
                    "attachment parse prompt enrichment failed",
                    extra={"event": "attachment.parse_prompt_failed", "message_id": message_id},
                    exc_info=True,
                )
            outgoing_text = compose_outgoing_text(
                text, prompt, references, delivery_prompt, attachment_context
            )
            await self._gateway.send(
                SendRequest(
                    session_id=str(binding["kernel_session_id"]),
                    request_id=request_id,
                    mode=SendMode.FOLLOWUP,
                    content=[ContentBlock(type="text", data={"text": outgoing_text}), *image_blocks],
                    temporal_context=temporal_context,
                    turn_context=kernel_turn_context(turn_context),
                )
            )
            credential_lease.start()
            async for event, assistant_kind in classified_turn_events(
                self._gateway.subscribe(str(binding["kernel_session_id"]), attach_after),
                attach_after,
            ):
                if event.cursor <= attach_after:
                    # Pre-attach history: never project/persist/deliver it
                    # and never let its terminal close this turn's stream.
                    last_native_cursor = max(last_native_cursor, event.cursor)
                    skipped_stale += 1
                    continue
                native_event_count += 1
                if event.type == "tool.approval.requested":
                    await credential_lease.refresh_now()
                projected = self._events.project(
                    event,
                    message_id=message_id,
                    tool_presentations=tool_ui,
                    assistant_kind=assistant_kind,
                )
                projected = await delivery_guard.apply(event, projected)
                # movo.ui v2: extract the public UI directive from the RAW tool
                # result (never from the 1000-char result_summary) and attach it
                # before live delivery and durable persistence. Any failure only
                # logs and never blocks the turn.
                if (
                    projected is not None
                    and projected.get("type") == "item.completed"
                    and projected.get("item_kind") == "tool"
                    and isinstance(projected.get("payload"), dict)
                    and projected["payload"].get("ok") is True
                ):
                    # RACE-01: the turn-start binding read is a fast path only.
                    # _tool_ui_directive lazily re-resolves the business agent
                    # binding (bounded retries) when a tool result actually
                    # carries a movo.ui directive and the turn had no agent yet.
                    (
                        ui_directive,
                        ui_extra_directives,
                        resolved_key,
                        resolved_version,
                    ) = await self._tool_ui_directive(
                        event.payload,
                        projected["payload"],
                        binding=binding,
                        message_id=message_id,
                        user_id=str(image_owner_user_id or binding.get("user_id") or ""),
                        agent_key=agent_key,
                        agent_version=agent_version,
                        ui_binding_probe=ui_binding_probe,
                    )
                    if resolved_key is not None and agent_key is None:
                        # Remember the late-resolved binding for the rest of the turn.
                        agent_key = resolved_key
                        agent_version = resolved_version
                    if ui_directive is not None or ui_extra_directives:
                        ui_payload_patch: dict[str, Any] = {}
                        if ui_directive is not None:
                            ui_payload_patch["ui"] = ui_directive
                            # A legacy ``artifact`` directive (roadbook, report, ...) is
                            # also a file the user must find in the unified 'this turn's
                            # outputs' list. Feed the same artifact item the DSH
                            # execution store consumes for tool artifacts, using the
                            # persisted artifact id as its identity.
                            artifact_item = self._artifact_item_from_directive(ui_directive)
                            if artifact_item is not None:
                                existing_artifacts = [item for item in (projected["payload"].get("artifacts") or []) if isinstance(item, dict)]
                                if not any(str(item.get("id") or "") == artifact_item["id"] for item in existing_artifacts):
                                    existing_artifacts.append(artifact_item)
                                ui_payload_patch["artifacts"] = existing_artifacts
                        if ui_extra_directives:
                            # Additional block directives (e.g. the four review
                            # blocks of bid_finish) ride next to the primary
                            # directive; the raw __movo_ui_extra list is never
                            # copied into the projected payload.
                            ui_payload_patch["uiBlocks"] = ui_extra_directives
                        projected = {
                            **projected,
                            "payload": {**projected["payload"], **ui_payload_patch},
                        }
                # T-0095 REV-01: every browser-visible tool payload field (at
                # least result_summary) must be free of pushToken material
                # before it is published live or persisted. The 1000-char
                # result_summary truncation in the projector is left untouched.
                if (
                    projected is not None
                    and projected.get("item_kind") == "tool"
                    and isinstance(projected.get("payload"), dict)
                ):
                    sanitized_payload = _redact_public_tool_payload(projected["payload"])
                    if sanitized_payload is not projected["payload"]:
                        projected = {**projected, "payload": sanitized_payload}
                if (
                    projected is not None
                    and projected.get("item_kind") == "tool"
                    and projected.get("type") == "item.completed"
                    and (projected.get("payload") or {}).get("ok") is True
                ):
                    successful_plugin_tools.add(str(projected["payload"].get("name") or ""))
                is_terminal = event.type in {"turn.completed", "runtime.failed"}
                if projected is not None:
                    projected = await self._publish_kernel(
                        message_id,
                        projected,
                        live_stream=live_stream,
                        publish_live=not is_terminal,
                    )
                writer.enqueue(KernelEventWrite(event=event, projected=projected))
                side_band_action_id = self._side_band_action_id(projected)
                if side_band_action_id and self._turn_events is not None:
                    # The parent tool row must be durable before any child
                    # Browser Agent rows become replayable after reconnect.
                    await writer.flush()
                    await self._turn_events.mark_action_durable(
                        message_id, side_band_action_id
                    )
                if projected is not None and projected.get("type") != "item.delta":
                    history_events.append(projected)
                    candidate = (projected.get("payload") or {}).get("browser_intervention")
                    if isinstance(candidate, dict) and candidate.get("suspension_id"):
                        browser_intervention = dict(candidate)
                last_native_cursor = max(last_native_cursor, event.cursor)
                if projected and projected.get("item_kind") == "final_answer":
                    value = str((projected.get("payload") or {}).get("text") or "")
                    if projected.get("type") == "item.completed":
                        assistant_text = value
                    if projected.get("type") == "item.delta":
                        delta_count += 1
                        if first_delta_at is None:
                            first_delta_at = monotonic()
                if is_terminal:
                    terminal_received_at = monotonic()
                    terminal_projection = projected
                    status = (
                        str((projected or {}).get("type") or "run.completed").removeprefix("run.")
                        if event.type == "turn.completed"
                        else "failed"
                    )
                    await writer.flush()
                    if self._turn_events is not None:
                        await self._turn_events.flush(message_id)
                    break
        except asyncio.CancelledError:
            # Cancellation records intent; the durable writer is NOT aborted
            # before the coordinator runs, so the finalizer's flush step keeps
            # every already-queued row and the terminal state stays durable.
            await credential_lease.stop()
            await self._finish_side_events(message_id)
            try:
                await self._finalizer.finalize(
                    binding=binding,
                    message_id=message_id,
                    status="cancelled",
                    flush=writer.close,
                    assistant=TurnAssistantProjection(
                        content=assistant_text,
                        execution_events=list(history_events),
                    ),
                )
            except Exception:
                logger.exception(
                    "failed to finalize cancelled DSH turn",
                    extra={"message_id": message_id},
                )
            live_stream.finish()
            return "cancelled"
        except Exception as exc:
            logger.exception(
                "Failed to persist or deliver DSH turn events",
                extra={"message_id": message_id, "last_native_cursor": last_native_cursor},
            )
            await writer.abort()
            writer_aborted = True
            status = "failed"
            terminal_projection = await self._best_effort_failure(
                binding=binding,
                message_id=message_id,
                cursor=9_000_000_000_000_000 + last_native_cursor,
                error=exc,
            )
            if terminal_projection is not None:
                history_events.append(terminal_projection)
        if status == "interrupted":
            await writer.abort()
            writer_aborted = True
            status = "failed"
            terminal_projection = await self._best_effort_failure(
                binding=binding,
                message_id=message_id,
                cursor=9_050_000_000_000_000 + last_native_cursor,
                error=RuntimeError("DSH event stream ended before a terminal event"),
            )
            if terminal_projection is not None:
                history_events.append(terminal_projection)
        try:
            if skipped_stale and not writer_aborted:
                await self._advance_consumed_cursor(binding, message_id, last_native_cursor)
            evidence_bundle = {}
            evidence_bundles: list[dict[str, Any]] = []
            if self._execution_evidence is not None:
                evidence_bundle = await self._execution_evidence.load(
                    tenant_id=str(binding["tenant_id"]),
                    user_id=str(binding["user_id"]),
                    kernel_session_id=str(binding["kernel_session_id"]),
                    message_id=message_id,
                )
                public_evidence_bundle = project_execution_evidence(
                    evidence_bundle,
                    evidence_id=f"evidence-{message_id}",
                    answer=assistant_text,
                )
                if public_evidence_bundle:
                    evidence_bundles.append(public_evidence_bundle)
                    evidence_event = build_execution_evidence_event(
                        message_id=message_id,
                        payload=public_evidence_bundle,
                    )
                    if self._turn_events is not None:
                        await self._turn_events.publish_standalone(message_id, evidence_event)
                    else:
                        live_stream.publish(evidence_event)
                        history_events.append(evidence_event)
            side_history = await self._finish_side_events(message_id)
            history_events.extend(side_history)
            history_events.sort(key=lambda row: int(row.get("stream_seq") or 0))
            await capture_usage(self._gateway, self._bindings, binding, message_id)
            suspension = browser_intervention if status == "completed" else None
            await self._finalizer.finalize(
                binding=binding,
                message_id=message_id,
                status=status,
                clear_conversation=suspension is None,
                intervention=suspension,
                flush=None if writer_aborted else writer.close,
                assistant=TurnAssistantProjection(
                    content=assistant_text,
                    execution_events=list(history_events),
                    evidence_bundles=list(evidence_bundles),
                ),
            )
            if not suspension and status in ("completed", "failed") and binding.get("active_turn"):
                await finish_memory(binding, status)
            if status == "completed" and evidence_bundle:
                await record_answer_usage(str(binding["tenant_id"]), message_id, evidence_bundle, assistant_text)
        except Exception as exc:
            status = "failed"
            terminal_projection = await self._failure_projection(
                binding=binding,
                message_id=message_id,
                cursor=9_100_000_000_000_000 + last_native_cursor,
                error=exc,
            )
            try:
                await self._finalizer.finalize(
                    binding=binding, message_id=message_id, status=status
                )
            except Exception:
                pass
        finally:
            await credential_lease.stop()
            if self._plugin_invocations and successful_plugin_tools:
                await self._plugin_invocations.record(
                    tenant_id=str(binding["tenant_id"]),
                    user_id=str(binding["user_id"]),
                    plugins=session_plugins,
                    tool_names=successful_plugin_tools,
                )
            if terminal_projection is not None:
                live_stream.publish(terminal_projection)
            live_stream.finish()
            self._log_performance(
                message_id=message_id,
                status=status,
                started_at=started_at,
                first_delta_at=first_delta_at,
                terminal_received_at=terminal_received_at,
                native_event_count=native_event_count,
                delta_count=delta_count,
            )
        return status

    # RACE-01: dsh_chat.py prepares (and the worker starts) the turn BEFORE it
    # awaits bind_conversation_agent, so the first turn of a new agent
    # conversation can read no binding at turn start. A turn-start read stays
    # the fast path (no delay when already bound); when it came back empty and
    # a tool result really carries a movo.ui directive, the binding is re-read
    # lazily with a bounded short retry.
    _LATE_BINDING_ATTEMPTS = 5
    _LATE_BINDING_DELAY_SECONDS = 0.1

    @staticmethod
    def _agent_identity(agent_binding: Any) -> tuple[str | None, int | None]:
        if not isinstance(agent_binding, dict):
            return None, None
        key = str(agent_binding.get("agent_key") or "").strip() or None
        try:
            version = int(agent_binding.get("agent_version") or 0) or None
        except (TypeError, ValueError):
            version = None
        return key, version

    @classmethod
    async def _late_agent_binding(
        cls, binding: dict[str, Any], *, message_id: str | None = None
    ) -> tuple[str | None, int | None]:
        """Re-read ``conversation_agent`` with a bounded retry (only after an empty turn-start read)."""
        main_id = str(binding.get("tenant_id") or "")
        conversation_id = str(binding.get("conversation_id") or "")
        attempts = max(1, int(cls._LATE_BINDING_ATTEMPTS))
        delay = float(cls._LATE_BINDING_DELAY_SECONDS)
        for attempt in range(attempts):
            try:
                row = await conversation_agent(main_id, conversation_id)
            except Exception:
                logger.warning(
                    "failed to re-read business agent binding for turn UI context",
                    extra={"event": "movo.ui.agent_binding_reread_failed", "message_id": message_id, "attempt": attempt + 1},
                )
                row = None
            key, version = cls._agent_identity(row)
            if key is not None:
                if attempt > 0:
                    logger.info(
                        "movo.ui business agent binding appeared after turn start",
                        extra={"event": "movo.ui.agent_binding_late", "message_id": message_id, "attempt": attempt + 1, "agent_key": key},
                    )
                return key, version
            if attempt + 1 < attempts:
                await asyncio.sleep(delay)
        return None, None

    @staticmethod
    def _artifact_item_from_directive(directive: Any) -> dict[str, Any] | None:
        """Map a public legacy ``artifact`` directive to an execution ArtifactItem.

        The browser's unified output list reads tool artifacts from
        ``payload.artifacts``. A legacy directive has already been persisted as
        a versioned artifact document by the UI handler; this adds the same
        identity to that list so the file is visible and openable there too.
        """
        if not isinstance(directive, dict) or directive.get("type") != "artifact":
            return None
        artifact_id = str(directive.get("artifactId") or "").strip()
        if not artifact_id:
            return None
        title = str(directive.get("title") or "").strip()
        item: dict[str, Any] = {
            "id": artifact_id,
            "artifactId": artifact_id,
            "kind": str(directive.get("kind") or "html"),
            "title": title,
            "filename": title,
            "version": int(directive.get("version") or 0),
            "author": str(directive.get("author") or "agent"),
            "lifecycle": "final",
            "visibility": "visible",
        }
        return item

    @staticmethod
    def _raw_ui_extras(raw_value: Any) -> list[dict[str, Any]]:
        """Return the raw ``__movo_ui_extra`` directives of a decoded tool value.

        A tool may carry more than one UI directive: ``__movo_ui`` stays the
        primary one (artifact / job / interaction) and ``__movo_ui_extra`` is a
        list of additional directives handled one by one through the same
        ``handle_tool_ui`` chain. Accepts a dict, a JSON string or a list of
        either, mirroring ``extract_directive``.
        """
        if raw_value is None:
            return []
        if isinstance(raw_value, dict):
            raw = raw_value.get("__movo_ui_extra")
            if isinstance(raw, str):
                try:
                    raw = json.loads(raw)
                except (TypeError, ValueError):
                    return []
            if not isinstance(raw, (list, tuple)):
                return []
            return [dict(item) for item in raw if isinstance(item, dict)]
        if isinstance(raw_value, (list, tuple)):
            for item in raw_value:
                found = DshTurnRunner._raw_ui_extras(item)
                if found:
                    return found
            return []
        if isinstance(raw_value, str):
            text = raw_value.strip()
            if not text:
                return []
            try:
                parsed: Any = json.loads(text)
            except (TypeError, ValueError):
                parsed = None
            if isinstance(parsed, (dict, list, str)):
                return DshTurnRunner._raw_ui_extras(parsed)
            start, end = text.find("{"), text.rfind("}")
            if 0 <= start < end:
                try:
                    return DshTurnRunner._raw_ui_extras(json.loads(text[start:end + 1]))
                except (TypeError, ValueError):
                    return []
        return []

    @staticmethod
    async def _tool_ui_directive(
        event_payload: dict[str, Any],
        tool_payload: dict[str, Any],
        *,
        binding: dict[str, Any],
        message_id: str,
        user_id: str,
        agent_key: str | None,
        agent_version: int | None,
        ui_binding_probe: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, list[dict[str, Any]], str | None, int | None]:
        """movo.ui v2: normalized public directives for a successful tool item.

        Returns ``(directive, extra_directives, agent_key, agent_version)``.
        ``directive`` is the primary ``__movo_ui`` directive; ``extra_directives``
        are the public views of ``__movo_ui_extra`` (a list of raw directives),
        each handled independently so one failing directive never suppresses
        the others. When the directive needed a business agent but the turn
        started without one (RACE-01), the binding is re-resolved here before
        the handler runs.

        T-0098: an explicit ``__movo_ui`` in the raw tool result always wins.
        Without one, the business agent version's ``uiBindings[]`` may map the
        tool's business JSON to a directive (whole-value JSONPath-lite). The
        agent binding is resolved first — including the RACE-01 late binding —
        so a binding-only tool of a freshly bound agent still maps. The
        materialised directive is wrapped as ``__movo_ui`` and goes through the
        same ``handle_tool_ui`` path as a plugin-provided directive.
        """
        try:
            # Large tool results are compacted (heavy html dropped) or cut by
            # the runtime transport on their way to the kernel, which would
            # make an artifact directive lose data.html.  The raw directive is
            # stashed server-side by the tool service under the tool call id;
            # prefer it over the possibly truncated text in the event.
            raw_value = None
            call_id = str(tool_payload.get("callId") or "")
            if call_id:
                try:
                    from app.movo_ui.deferred import load_tool_directives

                    raw_value = await load_tool_directives(call_id)
                except Exception:  # noqa: BLE001 - fall back to the event text
                    logger.warning("failed to load stashed movo.ui directives", exc_info=True)
                    raw_value = None
            if raw_value is None:
                raw_value = raw_tool_value(event_payload)
            if raw_value is None:
                return None, [], agent_key, agent_version
            raw_extras = DshTurnRunner._raw_ui_extras(raw_value)
            explicit_present = (
                extract_directive(raw_value) is not None
                or bool(raw_extras)
                or (isinstance(raw_value, dict) and "__movo_ui" in raw_value)
            )
            binding_ui: dict[str, Any] | None = None
            tool_name = str(tool_payload.get("name") or "")
            is_a2ui_tool = tool_name == "a2ui" or tool_name.endswith((".a2ui", "/a2ui"))
            # A2UI tool results never carry a movo.ui directive or a uiBinding;
            # they are persisted as a standard `a2ui` block after the directive
            # chain. Do not short-circuit them here (they have no binding).
            if not explicit_present and not is_a2ui_tool:
                # Declarative uiBindings only apply to a decoded business JSON
                # object/array; plain-text tool results keep today's behaviour.
                if not isinstance(raw_value, (dict, list)):
                    return None, [], agent_key, agent_version
                if agent_key is None:
                    probe = ui_binding_probe if ui_binding_probe is not None else {}
                    if probe.get("attempted"):
                        return None, [], agent_key, agent_version
                    probe["attempted"] = True
                    agent_key, agent_version = await DshTurnRunner._late_agent_binding(
                        binding, message_id=message_id
                    )
                    if agent_key is None:
                        return None, [], agent_key, agent_version
                main_id = str(binding.get("tenant_id") or "")
                try:
                    agent = await load_published_agent(main_id, agent_key)
                except Exception:
                    logger.warning(
                        "failed to load business agent for uiBindings",
                        extra={
                            "event": "movo.ui.ui_binding_agent_load_failed",
                            "message_id": message_id,
                            "agent_key": agent_key,
                        },
                    )
                    agent = None
                binding_ui = derive_binding_directive(
                    agent,
                    str(tool_payload.get("name") or ""),
                    raw_value,
                    main_id=main_id,
                    session_id=str(binding.get("conversation_id") or ""),
                    message_id=message_id,
                    agent_key=agent_key or "",
                )
                if binding_ui is None:
                    return None, [], agent_key, agent_version
            elif agent_key is None:
                agent_key, agent_version = await DshTurnRunner._late_agent_binding(
                    binding, message_id=message_id
                )
            ctx = UiContext(
                main_id=str(binding.get("tenant_id") or ""),
                user_id=user_id,
                session_id=str(binding.get("conversation_id") or ""),
                message_id=message_id,
                tool_call_id=str(tool_payload.get("callId") or ""),
                tool_name=str(tool_payload.get("name") or ""),
                agent_key=agent_key,
                agent_version=agent_version,
            )
            if binding_ui is not None:
                # Same chain as an explicit directive: extract -> normalize ->
                # handler (interaction/job/artifact persistence, page schema,
                # title/TTL, public token-free view).
                directive = await handle_tool_ui(ctx, {"__movo_ui": binding_ui})
                return directive, [], agent_key, agent_version
            directive = await handle_tool_ui(ctx, raw_value)
            tool_name = str(tool_payload.get("name") or "")
            is_a2ui_tool = tool_name == "a2ui" or tool_name.endswith((".a2ui", "/a2ui"))
            if directive is None and is_a2ui_tool:
                # A2UI: fold the plugin's messages into a standard block snapshot
                # (type a2ui) so it is replayable, pollable and gate-able.
                try:
                    from app.movo_ui.a2ui_blocks import persist_a2ui_block

                    directive = await persist_a2ui_block(ctx, tool_payload)
                except Exception:  # noqa: BLE001
                    logger.exception("failed to persist a2ui block")
                    directive = None
            extras: list[dict[str, Any]] = []
            for raw_extra in raw_extras:
                try:
                    handled = await handle_tool_ui(ctx, {"__movo_ui": raw_extra})
                except Exception:
                    logger.exception(
                        "failed to handle an extra movo.ui directive",
                        extra={
                            "event": "movo.ui.turn_extra_directive_failed",
                            "message_id": message_id,
                        },
                    )
                    handled = None
                if isinstance(handled, dict):
                    extras.append(handled)
            return directive, extras, agent_key, agent_version
        except Exception:
            logger.exception(
                "failed to derive movo.ui directive from tool result",
                extra={"event": "movo.ui.turn_directive_failed", "message_id": message_id},
            )
            return None, [], agent_key, agent_version

    async def _attach_cursor(self, binding: dict[str, Any], message_id: str) -> int:
        durable = int(binding.get("event_cursor") or 0)
        probe = getattr(self._gateway, "head_cursor", None)
        if probe is None:
            return durable
        try:
            return max(int(await probe(str(binding["kernel_session_id"]))), 0)
        except Exception:
            logger.warning(
                "DSH head probe failed; attaching at the durable cursor",
                extra={"event": "dsh.turn.head_probe_fallback", "message_id": message_id},
            )
            return durable

    async def _advance_consumed_cursor(
        self, binding: dict[str, Any], message_id: str, cursor: int
    ) -> None:
        if cursor <= 0:
            return
        try:
            await self._bindings.advance_cursor(str(binding["binding_id"]), int(cursor))
        except Exception:
            logger.warning(
                "failed to advance DSH binding cursor",
                extra={
                    "event": "dsh.turn.cursor_advance_failed",
                    "message_id": message_id,
                    "cursor": int(cursor),
                },
            )

    async def _publish_kernel(
        self,
        message_id: str,
        projected: dict[str, Any],
        *,
        live_stream: LiveTurnStream,
        publish_live: bool,
    ) -> dict[str, Any]:
        if self._turn_events is None:
            if publish_live:
                live_stream.publish(projected)
            return projected
        return await self._turn_events.publish_kernel(
            message_id, projected, publish_live=publish_live
        )

    async def _finish_side_events(self, message_id: str) -> list[dict[str, Any]]:
        if self._turn_events is None:
            return []
        return await self._turn_events.finish(message_id)

    @staticmethod
    def _side_band_action_id(projected: dict[str, Any] | None) -> str:
        if not projected or projected.get("type") != "item.started":
            return ""
        payload = projected.get("payload")
        if not isinstance(payload, dict) or payload.get("name") != "browser_task":
            return ""
        return str(payload.get("callId") or "")

    async def _best_effort_failure(
        self,
        *,
        binding: dict[str, Any],
        message_id: str,
        cursor: int,
        error: Exception,
    ) -> dict[str, Any] | None:
        failure = self._mapper.runtime_failure(
            runtime_id=str(binding["runtime_id"]),
            session_id=str(binding["kernel_session_id"]),
            profile_version=str(binding["profile_version"]),
            cursor=cursor,
            message=str(error),
        )
        projected = self._events.project(failure, message_id=message_id)
        if projected is not None and self._turn_events is not None:
            projected = await self._turn_events.publish_kernel(
                message_id, projected, publish_live=False
            )
        try:
            await self._events.persist_batch(
                [KernelEventWrite(event=failure, projected=projected)],
                tenant_id=str(binding["tenant_id"]),
                user_id=str(binding["user_id"]),
                conversation_id=str(binding["conversation_id"]),
                message_id=message_id,
            )
        except Exception:
            pass
        return projected

    async def _failure_projection(
        self,
        *,
        binding: dict[str, Any],
        message_id: str,
        cursor: int,
        error: Exception,
    ) -> dict[str, Any] | None:
        failure = self._mapper.runtime_failure(
            runtime_id=str(binding["runtime_id"]),
            session_id=str(binding["kernel_session_id"]),
            profile_version=str(binding["profile_version"]),
            cursor=cursor,
            message=str(error),
        )
        projected = self._events.project(failure, message_id=message_id)
        if projected is not None and self._turn_events is not None:
            projected = await self._turn_events.publish_kernel(
                message_id, projected, publish_live=False
            )
        return projected

    @staticmethod
    def _log_performance(
        *,
        message_id: str,
        status: str,
        started_at: float,
        first_delta_at: float | None,
        terminal_received_at: float | None,
        native_event_count: int,
        delta_count: int,
    ) -> None:
        finished_at = monotonic()
        logger.info(
            "DSH turn live delivery and durable projection finished",
            extra={
                "event": "dsh.turn.performance",
                "message_id": message_id,
                "status": status,
                "native_event_count": native_event_count,
                "delta_count": delta_count,
                "first_delta_ms": (
                    round((first_delta_at - started_at) * 1000)
                    if first_delta_at is not None
                    else None
                ),
                "native_terminal_ms": (
                    round((terminal_received_at - started_at) * 1000)
                    if terminal_received_at is not None
                    else None
                ),
                "terminal_commit_ms": (
                    round((finished_at - terminal_received_at) * 1000)
                    if terminal_received_at is not None
                    else None
                ),
                "total_ms": round((finished_at - started_at) * 1000),
            },
        )
