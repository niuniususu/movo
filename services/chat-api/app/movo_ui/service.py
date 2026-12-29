"""Turn-runner bridge: raw tool result -> normalized public ``payload.ui``.

``handle_tool_ui(ctx, raw_tool_result)`` extracts a ``__movo_ui`` directive from
the *untruncated* tool result, normalizes it and dispatches to the registered
type handler (t95-design §2.5).  Every failure is logged and swallowed: a broken
directive must never block the turn, the live stream or durable persistence.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from app.business_agents import conversation_agent, load_published_agent
from app.movo_ui import interactions, runs
from app.movo_ui.protocol import (
    DEFAULT_TTL_SECONDS,
    PAGE_ID_RE,
    PROTOCOL_VERSION,
    UiContext,
    clamp_ttl,
    extract_directive,
    get_ui_handler,
    normalize_directive,
    public_directive,
)

logger = logging.getLogger(__name__)

# T-0101: component-page action metadata exposed by interaction-pages/manifest.
MAX_PAGE_ACTIONS = 20
PAGE_ACTION_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.:-]{0,63}$")
MAX_PAGE_ACTION_LABEL_CHARS = 60
MAX_PAGE_ACTION_FIELDS = 30
MAX_PAGE_ACTION_FIELD_KEY_CHARS = 64
MAX_PAGE_ACTION_FIELD_VALUE_CHARS = 120
PAGE_ACTION_KEYS = frozenset({"name", "label", "fields"})


# ---------------------------------------------------------------------------
# Raw tool result extraction (untruncated)
# ---------------------------------------------------------------------------


def raw_tool_value(event_payload: Any) -> Any:
    """Decode the full tool result value from a ``tool.call.completed`` payload.

    Mirrors ``KernelEventProjector._tool_result`` but keeps the complete text
    (the projector truncates ``result_summary`` to 1000 chars — directives must
    not depend on that channel).  Returns a decoded JSON value when possible,
    otherwise the raw text parts (``extract_directive`` scans lists/strings).
    """
    if not isinstance(event_payload, dict):
        return None
    parts: list[str] = []
    if event_payload.get("codeDispatch"):
        if event_payload.get("isError"):
            return None
        for part in event_payload.get("content") or []:
            if isinstance(part, dict) and part.get("type") == "text":
                parts.append(str(part.get("text") or ""))
    else:
        message = event_payload.get("message")
        if not isinstance(message, dict):
            return None
        if message.get("error") or message.get("isError"):
            return None
        for block in message.get("content") or []:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text":
                parts.append(str(block.get("text") or ""))
            elif block.get("type") == "tool-result":
                if block.get("isError"):
                    return None
                for sub in block.get("content") or []:
                    if isinstance(sub, dict) and sub.get("type") == "text":
                        parts.append(str(sub.get("text") or ""))
    texts = [text for text in parts if text]
    if not texts:
        return None
    joined = "\n".join(texts).strip()
    try:
        return json.loads(joined)
    except (TypeError, ValueError):
        pass
    if len(texts) == 1:
        return texts[0]
    return texts


# ---------------------------------------------------------------------------
# Agent / page configuration helpers (shared with the REST layer)
# ---------------------------------------------------------------------------


def find_page(agent: dict[str, Any] | None, page_id: str) -> dict[str, Any] | None:
    if not isinstance(agent, dict):
        return None
    for page in agent.get("pages") or []:
        if isinstance(page, dict) and str(page.get("id") or "") == page_id:
            return page
    return None


def normalize_page_actions(actions: Any) -> list[dict[str, Any]]:
    """Return public component-page ``actions`` metadata, or ``[]`` when invalid.

    Admin-api validates this shape at publish time; the runtime repeats a
    defensive check so old / hand-written snapshots never leak malformed data.
    """
    if not isinstance(actions, list) or not actions or len(actions) > MAX_PAGE_ACTIONS:
        return []
    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    for action in actions:
        if not isinstance(action, dict) or any(key not in PAGE_ACTION_KEYS for key in action):
            return []
        name = action.get("name")
        if not isinstance(name, str) or not PAGE_ACTION_NAME_RE.match(name) or name in seen:
            return []
        seen.add(name)
        label = action.get("label")
        if not isinstance(label, str) or not label.strip() or len(label) > MAX_PAGE_ACTION_LABEL_CHARS:
            return []
        item: dict[str, Any] = {"name": name, "label": label}
        if "fields" in action:
            fields = action.get("fields")
            if not isinstance(fields, dict) or len(fields) > MAX_PAGE_ACTION_FIELDS:
                return []
            normalized_fields: dict[str, str] = {}
            for key, value in fields.items():
                if not isinstance(key, str) or not key.strip() or len(key) > MAX_PAGE_ACTION_FIELD_KEY_CHARS:
                    return []
                if not isinstance(value, str) or not value.strip() or len(value) > MAX_PAGE_ACTION_FIELD_VALUE_CHARS:
                    return []
                normalized_fields[key] = value
            item["fields"] = normalized_fields
        normalized.append(item)
    return normalized


def page_public_meta(page: dict[str, Any]) -> dict[str, Any]:
    """Page metadata exposed by interaction-pages/manifest (no HTML)."""
    # T-0099: ``kind`` is "component" for reusable custom HTML components and
    # "form" for interaction pages (legacy default). Components render inline
    # unless a display is configured explicitly; form pages keep drawer default.
    kind = "component" if page.get("kind") == "component" else "form"
    display = page.get("display")
    if display not in ("inline", "drawer"):
        display = "inline" if kind == "component" else "drawer"
    meta: dict[str, Any] = {
        "id": str(page.get("id") or ""),
        "title": str(page.get("title") or ""),
        "description": str(page.get("description") or ""),
        "kind": kind,
        "display": display,
    }
    if isinstance(page.get("schema"), dict):
        meta["schema"] = page["schema"]
    if page.get("ttlSeconds") is not None:
        meta["ttlSeconds"] = clamp_ttl(page.get("ttlSeconds"))
    if kind == "component":
        actions = normalize_page_actions(page.get("actions"))
        if actions:
            meta["actions"] = actions
    return meta


def agent_flows(agent: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Declarative flows configured on the published business agent."""
    if not isinstance(agent, dict):
        return []
    return [dict(item) for item in (agent.get("flows") or []) if isinstance(item, dict)]


async def resolve_agent_for_scope(
    main_id: str, session_id: str = "", agent_key: str = ""
) -> dict[str, Any] | None:
    """Resolve the published agent bound to a session (or an explicit key)."""
    key = str(agent_key or "").strip()
    if session_id:
        try:
            binding = await conversation_agent(main_id, session_id)
        except Exception:  # pragma: no cover - defensive for non-mongo tests
            binding = None
        if binding and binding.get("agent_key"):
            key = str(binding["agent_key"])
    if not key:
        return None
    try:
        return await load_published_agent(main_id, key)
    except Exception:  # pragma: no cover - defensive
        return None


def agent_identity(agent: dict[str, Any] | None) -> tuple[str | None, int | None]:
    if not isinstance(agent, dict):
        return None, None
    key = str(agent.get("key") or "").strip() or None
    try:
        version = int(agent.get("published_version") or 0) or None
    except (TypeError, ValueError):
        version = None
    return key, version


def effective_page_ttl(page: dict[str, Any] | None, directive: dict[str, Any] | None = None) -> int:
    """TTL precedence: explicit (directive/request) -> page config -> 1800."""
    for candidate in (
        (directive or {}).get("ttlSeconds") if isinstance(directive, dict) else None,
        page.get("ttlSeconds") if isinstance(page, dict) else None,
    ):
        if candidate is not None:
            return clamp_ttl(candidate)
    return DEFAULT_TTL_SECONDS


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------


async def handle_open_form(ctx: UiContext, directive: dict[str, Any]) -> dict[str, Any] | None:
    """Create a payload (when large) + pending interaction; return public directive."""
    page_id = str(directive.get("pageId") or "")
    if not PAGE_ID_RE.match(page_id):
        return None
    agent: dict[str, Any] | None = None
    if ctx.agent_key:
        try:
            agent = await load_published_agent(ctx.main_id, ctx.agent_key)
        except Exception:  # pragma: no cover - defensive
            agent = None
    page = find_page(agent, page_id)
    directive_title = directive.get("title")
    page_title = (
        (str(page.get("title") or "").strip() if isinstance(page, dict) else "")
        or (str(directive_title).strip() if isinstance(directive_title, str) and directive_title.strip() else "")
        or page_id
    )
    schema = page.get("schema") if isinstance(page, dict) and isinstance(page.get("schema"), dict) else None
    ttl = effective_page_ttl(page, directive)

    directive_id = directive.get("id") if isinstance(directive.get("id"), str) else None
    if directive_id:
        existing = await interactions.find_by_directive(
            main_id=ctx.main_id, message_id=ctx.message_id, directive_id=directive_id
        )
        if existing is not None:
            return interactions.public_open_form_directive(existing, title=directive_title)

    data = directive.get("data")
    doc = await interactions.create_interaction(
        main_id=ctx.main_id,
        user_id=ctx.user_id,
        session_id=ctx.session_id,
        agent_key=ctx.agent_key,
        agent_version=ctx.agent_version,
        page_id=page_id,
        page_title=page_title,
        source="agent",
        data={} if data is None else data,
        schema=schema,
        message_id=ctx.message_id,
        tool_call_id=ctx.tool_call_id,
        directive_id=directive_id,
        ttl_seconds=ttl,
    )
    return interactions.public_open_form_directive(doc, title=directive_title)


async def handle_artifact_directive(ctx: UiContext, directive: dict[str, Any]) -> dict[str, Any] | None:
    """T-0096: create/append an editable HTML artifact; return the public directive.

    ``data.html`` is stored server-side in ``movo_artifact_versions`` only: the
    public directive written to ``payload.ui`` carries id/version metadata and
    never the html (the browser fetches it through ``/api/artifacts``).
    A missing/foreign ``artifactId`` (or any storage error) is logged and yields
    ``None`` so the turn keeps running.
    """
    from app.movo_ui import artifact_docs

    data = directive.get("data") if isinstance(directive.get("data"), dict) else {}
    html = data.get("html")
    if not isinstance(html, str) or not html.strip() or len(html) > artifact_docs.MAX_HTML_CHARS:
        logger.warning(
            "movo.ui artifact directive rejected: invalid html",
            extra={
                "event": "movo.ui.artifact_invalid_html",
                "message_id": getattr(ctx, "message_id", ""),
                "tool_name": getattr(ctx, "tool_name", ""),
            },
        )
        return None
    artifact_id = directive.get("artifactId")
    try:
        artifact, version = await artifact_docs.create_or_update_artifact(
            ctx,
            title=str(directive.get("title") or "未命名文档"),
            kind=str(directive.get("kind") or "html"),
            html=html,
            summary=str(data.get("summary") or ""),
            artifact_id=artifact_id if isinstance(artifact_id, str) else None,
        )
    except artifact_docs.ArtifactError as exc:
        logger.warning(
            "movo.ui artifact directive ignored: %s",
            exc.code,
            extra={
                "event": "movo.ui.artifact_rejected",
                "code": exc.code,
                "message_id": getattr(ctx, "message_id", ""),
                "artifact_id": str(artifact_id or ""),
                "tool_name": getattr(ctx, "tool_name", ""),
            },
        )
        return None
    return artifact_docs.public_artifact_directive(artifact, version)


async def handle_custom_directive(ctx: UiContext, directive: dict[str, Any]) -> dict[str, Any] | None:
    """Default handler for unknown ``custom.*`` types: store payload, never crash.

    T-0099: the public view keeps scalar fields such as ``componentId`` and
    ``title`` (``public_directive`` copies scalars, never ``data``); the data
    (the directive's ``data`` object, or the directive itself when it has no
    ``data``) is stored behind ``dataRef`` and fetched via ``GET /api/ui/payloads``.
    Directives without ``componentId`` behave exactly as before.
    """
    if "data" in directive:
        payload_data = directive.get("data")
    else:
        payload_data = {
            key: value for key, value in directive.items() if key not in {"pushToken", "push_token"}
        }
    ref, _ = await interactions.put_payload(
        main_id=ctx.main_id,
        user_id=ctx.user_id,
        session_id=ctx.session_id,
        kind="directive",
        data=payload_data,
    )
    public = public_directive(directive)
    public.setdefault("v", PROTOCOL_VERSION)
    public["dataRef"] = ref
    # Custom HTML components with a componentId also get a standard `component`
    # block snapshot. The browser renders the block (platform shell + iframe
    # body) and submits its events through the unified [块提交] action bus.
    if str(directive.get("componentId") or "").strip():
        try:
            from app.movo_ui.a2ui_blocks import persist_component_block

            block_ref = await persist_component_block(ctx, directive, public)
            if isinstance(block_ref, dict):
                public.update(block_ref)
        except Exception:  # noqa: BLE001 - block persistence must never break the directive
            logger.exception("failed to persist component block")
    return public


async def handle_tool_ui(ctx: UiContext, raw_tool_result: Any) -> dict[str, Any] | None:
    """Extract -> normalize -> dispatch a UI directive from a tool result.

    Never raises.  Returns the normalized public directive (safe to persist as
    ``payload.ui``) or ``None`` when the tool result carries no usable directive.
    """
    try:
        raw = extract_directive(raw_tool_result)
        if raw is None:
            return None
        directive = normalize_directive(raw)
        if directive is None:
            return None
        handler = get_ui_handler(str(directive.get("type") or ""))
        if handler is None:
            logger.warning("movo.ui: no handler for type %r", directive.get("type"))
            return None
        # T-0098 §3: movo_runs ledger + hard flow gate.  ``decision`` is None
        # when no flow governs this directive (agents without flows keep their
        # exact previous behaviour); a blocked directive is suppressed here and
        # never reaches the handler (no interaction/job/artifact, no payload.ui).
        decision = await runs.gate_directive(ctx, directive)
        if decision is not None and not decision.allowed:
            return None
        try:
            result = await handler(ctx, directive)
        except Exception:
            # The handler blew up: undo the in_progress mark this call added,
            # then let the outer handler log and swallow the failure.
            if decision is not None:
                await runs.finish_dispatch(decision, None)
            raise
        if decision is not None:
            await runs.finish_dispatch(decision, result)
        if not isinstance(result, dict):
            return None
        if decision is not None:
            # T-0099 §2.2: the directive hit a flow run -> attach scalar step
            # badge metadata to the public view (only when a run governs it).
            run_meta = runs.public_run_metadata(decision)
            if run_meta is not None:
                result = {**result, "run": run_meta}
        return result
    except Exception:
        logger.exception(
            "movo.ui directive handling failed",
            extra={
                "event": "movo.ui.handle_failed",
                "main_id": getattr(ctx, "main_id", ""),
                "session_id": getattr(ctx, "session_id", ""),
                "message_id": getattr(ctx, "message_id", ""),
                "tool_name": getattr(ctx, "tool_name", ""),
            },
        )
        return None
