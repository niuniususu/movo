"""Declarative contracts for reusable business agents and business packs.

Business packs are authoring artifacts: base agent contracts define the
reusable capability, input/output and standard UI block boundaries; a pack
declares only the business-specific stage order, gates and domain rules.
"""
from __future__ import annotations

import re
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

KEY_PATTERN = r"^[a-z][a-z0-9_-]{1,47}$"
SLUG_PATTERN = r"^[a-z][a-z0-9-]{1,47}$"
STAGE_PATTERN = r"^[a-z][a-z0-9-]{1,31}$"
VERSION_PATTERN = r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z.-]+)?$"
TOOL_PATTERN = r"^[A-Za-z][A-Za-z0-9_]{0,127}$"
BLOCK_PATTERN = r"^[a-z][a-z0-9-]{1,47}$"
CAPABILITY_PATTERN = r"^component:[a-z][a-z0-9_-]{1,47}$"
REQUIREMENT_KEY_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.:/@-]{0,127}$"
PRESET_PATTERN = r"^preset:[a-z][a-z0-9_-]{1,47}$"
UI_TOKEN_PATTERN = r"^(?:[a-z][a-z0-9-]{1,47}|component:[a-z][a-z0-9_-]{1,47}|preset:[a-z][a-z0-9_-]{1,47})$"
MAX_INSTRUCTIONS = 20000

ToolName = Annotated[str, Field(pattern=TOOL_PATTERN)]
BlockName = Annotated[str, Field(pattern=BLOCK_PATTERN)]
# A uiBlocks entry is either a standard block type or a renderer capability:
# "a2ui" (an A2UI surface) / "component:<key>" (a bound UI-library component).
UiBlockToken = Annotated[str, Field(pattern=UI_TOKEN_PATTERN)]


def is_preset_token(token: str) -> bool:
    """True for `preset:<name>` stage uiBlocks entries (expanded by the compiler)."""
    return isinstance(token, str) and token.startswith("preset:") and bool(re.fullmatch(PRESET_PATTERN, token))


def is_ui_capability_token(token: str) -> bool:
    """True for non-block UI capabilities that may ride in stage uiBlocks.

    `a2ui` and `component` are standard block types now (persisted, pollable,
    gate-able); only `component:<key>` stays a capability token that binds a
    UI-library component into the stage.
    """
    return bool(re.fullmatch(CAPABILITY_PATTERN, token))

# Shared standard block vocabulary. It mirrors services/chat-api/app/movo_ui/blocks.py.
# Packs may only select from this list, which keeps every business Agent on the
# same UI components and prevents one-off custom HTML forms from entering a pack.
STANDARD_BLOCKS: tuple[str, ...] = (
    "markdown", "code", "metrics", "table", "compare-table", "chart", "risk-list",
    "checklist", "image", "file", "timeline", "tabs", "collapse", "a2ui", "component", "confirm", "choice",
    "clarify", "form", "slots", "auth", "feedback", "config-drawer", "itinerary-plan",
    "outline-plan", "task", "subtasks", "stages", "live-preview", "partial-failure",
    "deliverables", "receipt", "artifact", "artifact-editor", "comments", "versions",
    "revision-request", "export-menu", "action-entry", "action-panel", "suggestions",
    "result-receipt", "wizard", "link-card", "error", "quota", "running", "tool-trace",
    "resume", "empty", "citations", "ai-label",
)


class BaseAgentSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=SLUG_PATTERN)
    name: str = Field(min_length=1, max_length=80)
    version: str = Field(pattern=VERSION_PATTERN)
    description: str = Field(min_length=1, max_length=500)
    responsibility: str = Field(min_length=1, max_length=500)
    tools: list[ToolName] = Field(default_factory=list, max_length=40)
    capabilities: list[str] = Field(default_factory=list, max_length=40)
    uiBlocks: list[UiBlockToken] = Field(default_factory=list, max_length=40)
    inputContract: dict[str, Any]
    outputContract: dict[str, Any]
    instructions: str = Field(min_length=1, max_length=4000)

    @field_validator("tools", "capabilities", "uiBlocks")
    @classmethod
    def _unique(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("items must be unique")
        return value


class StageGate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["block-submitted"] = "block-submitted"
    blockType: str = Field(pattern=BLOCK_PATTERN)
    actionKeys: list[str] = Field(default_factory=list, max_length=8)
    description: str = Field(default="", max_length=500)

    @field_validator("actionKeys")
    @classmethod
    def _unique_actions(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("actionKeys must be unique")
        for item in value:
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", item):
                raise ValueError("actionKeys must be simple identifiers")
        return value


class PackCapability(BaseModel):
    """One prepared entry shown on the new-conversation page.

    It is only presentation metadata: clicking the entry starts a normal turn
    for the pack's business agent with ``prompt`` as the first user message.
    """

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=60)
    description: str = Field(default="", max_length=200)
    prompt: str = Field(min_length=1, max_length=2000)


class PackRouting(BaseModel):
    """Intent-routing contract for the default chat page.

    ``enabled`` opts the compiled business agent into automatic handoff from the
    generic assistant.  ``keywords`` are strong signals; the compiler also
    ships the agent description and the prepared capability prompts so a new
    agent needs no chat-api code change to become routable.
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    keywords: list[str] = Field(default_factory=list, max_length=60)
    capabilities: list[PackCapability] = Field(default_factory=list, max_length=12)

    @field_validator("keywords")
    @classmethod
    def _clean_keywords(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in value:
            text = str(item or "").strip()
            if text and text not in cleaned:
                cleaned.append(text)
        return cleaned


class PackStage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=STAGE_PATTERN)
    title: str = Field(min_length=1, max_length=80)
    baseAgent: str | None = Field(default=None, pattern=SLUG_PATTERN)
    role: str = Field(default="", max_length=80)
    goal: str = Field(min_length=1, max_length=1200)
    tools: list[ToolName] = Field(default_factory=list, max_length=30)
    uiBlocks: list[UiBlockToken] = Field(default_factory=list, max_length=20)
    gate: StageGate | None = None
    instructions: str = Field(default="", max_length=7000)
    inputs: list[str] = Field(default_factory=list, max_length=20)
    outputs: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("tools", "uiBlocks", "inputs", "outputs")
    @classmethod
    def _unique(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("items must be unique")
        return value


class PackPresentation(BaseModel):
    """Marketplace-style presentation of a business pack (WorkBuddy plugin.json style).

    Purely presentational: display name, role label, a short pitch, avatar and
    example prompts shown on the new-conversation page / pack catalog. They are
    compiled into the agent entry so the chat runtime can render them.
    """

    model_config = ConfigDict(extra="forbid")

    displayName: str = Field(default="", max_length=80)
    profession: str = Field(default="", max_length=80)
    displayDescription: str = Field(default="", max_length=500)
    avatar: str = Field(default="", max_length=500)
    examplePrompts: list[str] = Field(default_factory=list, max_length=10)


class PackUiKit(BaseModel):
    """Declarative UI recipe for a business pack.

    WorkBuddy-style "manifest is the product": the kit names the theme preset,
    the standard-block palette, bound library components and default copy in
    one place. The compiler validates it and emits it into the agent entry and
    the runtime pack so the operator config, prompts and runtime share one
    source instead of hand-writing UI capabilities into instructions.
    """

    model_config = ConfigDict(extra="forbid")

    name: str = Field(default="", max_length=60)
    theme: str = Field(default="", max_length=60)
    blocks: list[BlockName] = Field(default_factory=list, max_length=30)
    components: list[str] = Field(default_factory=list, max_length=20)
    copy: dict[str, str] = Field(default_factory=dict)

    @field_validator("blocks", "components")
    @classmethod
    def _unique(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("items must be unique")
        return value

    @field_validator("copy")
    @classmethod
    def _bounded_copy(cls, value: dict[str, str]) -> dict[str, str]:
        if len(value) > 40:
            raise ValueError("copy allows at most 40 entries")
        for key, text in value.items():
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,47}", key):
                raise ValueError("copy keys must be simple identifiers")
            if not isinstance(text, str) or len(text) > 200:
                raise ValueError("copy values must be strings of at most 200 characters")
        return value


RequirementKind = Literal["plugin", "model", "knowledge", "skill", "tool", "ui-component", "subagent"]


class Requirement(BaseModel):
    """One runtime dependency declared by a business pack manifest.

    The manifest only names what the pack needs; the admin precheck resolves
    each entry against the tenant's installed resources before apply/publish.
    ``required=False`` entries are advisory and only produce warnings.
    """

    model_config = ConfigDict(extra="forbid")

    kind: RequirementKind
    key: str = Field(pattern=REQUIREMENT_KEY_PATTERN)
    label: str = Field(default="", max_length=120)
    required: bool = True


class PackLinkage(BaseModel):
    """Declarative sibling-block linkage for conversational edits.

    When the user edits a block of type ``source`` in chat, the runtime copies
    the listed ``fields`` onto the newest block of type ``target`` in the same
    conversation (and back again when ``reverse`` is true). Field names, the
    template field and its allowed prefixes are business data: they live in the
    pack manifest so shared runtime code stays business-agnostic.
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default="", max_length=64)
    source: str = Field(pattern=BLOCK_PATTERN)
    target: str = Field(pattern=BLOCK_PATTERN)
    fields: list[str] = Field(default_factory=list, max_length=60)
    listFields: list[str] = Field(default_factory=list, max_length=20)
    templateField: str = Field(default="", max_length=64)
    templatePrefixes: list[str] = Field(default_factory=list, max_length=10)
    dateRange: bool = False
    reverse: bool = True

    @field_validator("fields", "listFields", "templatePrefixes")
    @classmethod
    def _unique(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("items must be unique")
        return value

    @field_validator("fields", "listFields")
    @classmethod
    def _field_names(cls, value: list[str]) -> list[str]:
        for item in value:
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,47}", item):
                raise ValueError(f"invalid field name: {item!r}")
        return value


class BusinessPackSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schemaVersion: Literal[1] = 1
    id: str = Field(pattern=SLUG_PATTERN)
    name: str = Field(min_length=1, max_length=120)
    version: str = Field(pattern=VERSION_PATTERN)
    description: str = Field(min_length=1, max_length=1000)
    agentKey: str = Field(pattern=KEY_PATTERN)
    agentName: str = Field(min_length=1, max_length=120)
    agentDescription: str = Field(default="", max_length=2000)
    mode: Literal["composed", "custom"] = "composed"
    stages: list[PackStage] = Field(min_length=1, max_length=20)
    # UI components and business sub-agents are bound at the pack level, the same
    # way an operator would bind them on the business Agent configuration page.
    # Keys reference the tenant's UI component library / business Agents.
    uiComponents: list[str] = Field(default_factory=list, max_length=20)
    subAgents: list[str] = Field(default_factory=list, max_length=20)
    constraints: list[str] = Field(default_factory=list, max_length=30)
    domain: dict[str, Any] = Field(default_factory=dict)
    examples: list[str] = Field(default_factory=list, max_length=10)
    routing: PackRouting = Field(default_factory=PackRouting)
    presentation: PackPresentation = Field(default_factory=PackPresentation)
    uiKit: PackUiKit = Field(default_factory=PackUiKit)
    # Declarative runtime dependencies (plugins, models, knowledge, skills, tools,
    # UI components, published sub-agents). Optional so older manifests stay valid.
    requires: list[Requirement] = Field(default_factory=list, max_length=50)
    # Declarative chat-edit linkage between two standard blocks of this pack.
    linkages: list[PackLinkage] = Field(default_factory=list, max_length=10)

    @field_validator("stages")
    @classmethod
    def _unique_stage_ids(cls, value: list[PackStage]) -> list[PackStage]:
        ids = [stage.id for stage in value]
        if len(ids) != len(set(ids)):
            raise ValueError("stage ids must be unique")
        return value

    @field_validator("uiComponents", "subAgents")
    @classmethod
    def _unique_bindings(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("items must be unique")
        return value

    @field_validator("requires")
    @classmethod
    def _unique_requirements(cls, value: list[Requirement]) -> list[Requirement]:
        seen = [(item.kind, item.key) for item in value]
        if len(seen) != len(set(seen)):
            raise ValueError("requirement kind+key pairs must be unique")
        return value

    @field_validator("linkages")
    @classmethod
    def _unique_linkages(cls, value: list[PackLinkage]) -> list[PackLinkage]:
        seen = [(item.source, item.target) for item in value]
        if len(seen) != len(set(seen)):
            raise ValueError("linkage source+target pairs must be unique")
        return value


class PackCloneRequest(BaseModel):
    """Identity of a cloned pack manifest (WorkBuddy: clone a template, then edit)."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=SLUG_PATTERN)
    name: str = Field(min_length=1, max_length=120)
    agentKey: str = Field(pattern=KEY_PATTERN)
    agentName: str = Field(min_length=1, max_length=120)
    version: str = Field(pattern=VERSION_PATTERN)


class CompileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pack: BusinessPackSpec
