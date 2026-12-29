"""Unified UI capability catalog for business Agent authoring.

One machine-readable list of every conversation-UI capability the platform can
render. It is the source the pack compiler, the admin pickers and the prompt
catalog consult so "what can a business Agent show?" has one answer.

The standard-block list lives in `STANDARD_BLOCKS` (mirrors
apps/user-web/src/blocks/specs.ts). A2UI lists the subset of the dsh-a2ui 0.7.1
catalog the MOVO Vue renderer actually implements, plus the semantic mapping to
standard blocks that renderers should reuse.
"""
from __future__ import annotations

from typing import Any

from .models import STANDARD_BLOCKS, is_ui_capability_token

# Components implemented by apps/user-web/src/components/a2ui/A2uiNode.vue.
A2UI_RENDERED_COMPONENTS: tuple[str, ...] = (
    "Text", "Image", "Row", "Column", "List", "Card", "Divider", "Button",
    "Table", "BarChart", "LineChart", "PieChart", "Stat", "Progress",
    "Section", "Box", "Grid", "Conditional",
)

# Upstream dsh-a2ui 0.7.1 catalog entries MOVO does not render yet.
A2UI_UNSUPPORTED_COMPONENTS: tuple[str, ...] = (
    "Icon", "Video", "AudioPlayer", "Tabs", "Modal", "TextField", "CheckBox",
    "ChoicePicker", "Slider", "DateTimeInput", "ParetoChart", "RadarChart",
    "Diagram", "SankeyChart", "BoxPlot", "Histogram", "Plot", "FramePlayer",
    "Heatmap", "Timeline",
)

# A2UI components that duplicate a standard block; adapters should feed the
# standard block payload instead of keeping a second table/chart renderer.
A2UI_SEMANTIC_MAP: dict[str, str] = {
    "Table": "table",
    "BarChart": "chart",
    "LineChart": "chart",
    "PieChart": "chart",
    "Stat": "metrics",
    "Progress": "task",
    "Text": "markdown",
    "Image": "image",
    "Timeline": "timeline",
    "Section": "markdown",
}

# Stage uiBlocks presets: `preset:<name>` expands to these standard-block /
# capability tokens at compile time. One-word UI recipes operators can reuse.
UI_PRESETS: dict[str, tuple[str, ...]] = {
    "travel-plan": ("config-drawer", "itinerary-plan", "task", "markdown"),
    "poster-design": ("config-drawer", "image", "task", "markdown"),
    "research-brief": ("markdown", "table", "chart", "checklist", "task"),
    "a2ui-insight": ("a2ui", "markdown"),
    "component-handoff": ("component", "markdown"),
}

UI_PROTOCOLS: tuple[dict[str, Any], ...] = (
    {
        "id": "block",
        "name": "MOVO standard blocks",
        "renderer": "movo-blocks",
        "source": "payload.ui / uiBlocks[] -> BlockEnvelope",
        "persistence": "server block table (upsert by id, seq/version guard)",
        "state": "shared 19-word BlockState vocabulary",
        "action": "[块提交] {blockId, actionKey, values}",
    },
    {
        "id": "a2ui",
        "name": "A2UI surfaces",
        "renderer": "a2ui-surface (body only; frame/state from MovoCardShell)",
        "source": "successful a2ui tool result (args.messages folded)",
        "persistence": "server block table (type a2ui, folded from args.messages at turn time, upsert by id, seq/version guard)",
        "state": "pending when the surface has action.event buttons, else done; submitted after an event",
        "action": "action.event button -> [块提交] {blockId, actionKey, values}",
        "capabilityToken": "a2ui",
    },
    {
        "id": "component",
        "name": "Custom HTML components",
        "renderer": "html-iframe (opaque-origin sandbox + component bridge)",
        "source": "custom.* directive with componentId / UI-library page",
        "persistence": "server block table (type component) + interaction page record + dataRef payload",
        "state": "pending -> submitted (iframe loading/error is body-local, not card state)",
        "action": "bridge-validated component event -> [块提交] {blockId, actionKey, values}",
        "capabilityToken": "component:<key>",
    },
    {
        "id": "interaction",
        "name": "Inline interaction pages",
        "renderer": "schema-form / html-iframe via InteractionInlineCard",
        "source": "open_form directive with interactionId",
        "persistence": "server interaction record (pending/expired/cancelled)",
        "state": "interaction status -> BlockState",
        "action": "form bridge submit / cancel",
        "capabilityToken": None,
    },
    {
        "id": "artifact",
        "name": "Legacy artifact directives",
        "renderer": "artifact card (ArtifactCard)",
        "source": "payload.ui.type === 'artifact'",
        "persistence": "artifact registry (highest version wins)",
        "state": "artifact store status",
        "action": "artifact open/edit/export",
        "capabilityToken": None,
    },
)


def ui_capabilities() -> dict[str, Any]:
    """Return the unified UI capability catalog for admin/authoring surfaces."""
    return {
        "protocols": [dict(item) for item in UI_PROTOCOLS],
        "standardBlocks": list(STANDARD_BLOCKS),
        "capabilityTokens": ["component:<key>"],
        "presets": {name: list(tokens) for name, tokens in UI_PRESETS.items()},
        "a2ui": {
            "catalog": "dsh-a2ui/catalog/v1",
            "rendered": list(A2UI_RENDERED_COMPONENTS),
            "unsupported": list(A2UI_UNSUPPORTED_COMPONENTS),
            "semanticMap": dict(A2UI_SEMANTIC_MAP),
        },
        "rules": {
            "uiBlocks": "standard block type (including a2ui / component) or 'component:<uiComponent key>'",
            "gate": "gate.blockType may be any standard block type, including a2ui and component",
            "componentCapability": "component:<key> requires the key in uiComponents (and uiKit.components)",
        },
    }


__all__ = [
    "A2UI_RENDERED_COMPONENTS",
    "A2UI_SEMANTIC_MAP",
    "A2UI_UNSUPPORTED_COMPONENTS",
    "UI_PROTOCOLS",
    "UI_PRESETS",
    "is_ui_capability_token",
    "ui_capabilities",
]
