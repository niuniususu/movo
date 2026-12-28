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
MAX_INSTRUCTIONS = 20000

ToolName = Annotated[str, Field(pattern=TOOL_PATTERN)]
BlockName = Annotated[str, Field(pattern=BLOCK_PATTERN)]

# Shared standard block vocabulary. It mirrors services/chat-api/app/movo_ui/blocks.py.
# Packs may only select from this list, which keeps every business Agent on the
# same UI components and prevents one-off custom HTML forms from entering a pack.
STANDARD_BLOCKS: tuple[str, ...] = (
    "markdown", "code", "metrics", "table", "compare-table", "chart", "risk-list",
    "checklist", "image", "file", "timeline", "tabs", "collapse", "confirm", "choice",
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
    uiBlocks: list[BlockName] = Field(default_factory=list, max_length=30)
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


class PackStage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=STAGE_PATTERN)
    title: str = Field(min_length=1, max_length=80)
    baseAgent: str | None = Field(default=None, pattern=SLUG_PATTERN)
    role: str = Field(default="", max_length=80)
    goal: str = Field(min_length=1, max_length=1200)
    tools: list[ToolName] = Field(default_factory=list, max_length=30)
    uiBlocks: list[BlockName] = Field(default_factory=list, max_length=15)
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
    constraints: list[str] = Field(default_factory=list, max_length=30)
    domain: dict[str, Any] = Field(default_factory=dict)
    examples: list[str] = Field(default_factory=list, max_length=10)

    @field_validator("stages")
    @classmethod
    def _unique_stage_ids(cls, value: list[PackStage]) -> list[PackStage]:
        ids = [stage.id for stage in value]
        if len(ids) != len(set(ids)):
            raise ValueError("stage ids must be unique")
        return value


class CompileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pack: BusinessPackSpec
