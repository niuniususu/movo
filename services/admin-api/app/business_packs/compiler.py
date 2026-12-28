"""Compile declarative business packs into standard-block business agent configs."""
from __future__ import annotations

import hashlib
import json
from typing import Any, Iterable

from .base_agents import list_base_agents
from .models import (
    MAX_INSTRUCTIONS,
    STANDARD_BLOCKS,
    BaseAgentSpec,
    BusinessPackSpec,
    PackStage,
    StageGate,
)

RUNTIME_TOOL_NAMES: tuple[str, ...] = ("business_pack_status", "business_pack_restart")

# Snapshot of built-in tool names available to business agents. Plugin/external
# tools are deployment-specific, so unknown names are warnings, not hard errors.
KNOWN_CATALOG_TOOLS: frozenset[str] = frozenset({
    "ui_block", "poster_generate", "image_design_prepare", "image_design_generate",
    "roadbook_generate", "roadbook_extract_plan", "roadbook_fulfillment",
    "bid_start", "bid_section", "bid_finish", "bid_save",
    "report_start", "report_section", "report_finish", "artifact_export",
    "presentation_create", "table_generate", "document_transform", "table_fill",
    "document_parse", "document_extract_resources", "document_review_source",
    "document_annotate", "pdf_retain_pages", "image_extract_facts", "web_collect",
    "intake_extract_brief", "review_check", "trade_compare_offers",
    "external_search", "progressive_research", "compute_metrics", "content_production",
    "generate_images", "run_script", "call_business_agent", "knowledge_search",
    "knowledge_read_document", "skillhub_install", *RUNTIME_TOOL_NAMES,
})


class PackCompileError(ValueError):
    """Business pack cannot be compiled into a safe business agent config."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


def _dedupe(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


def _stage_tools(stage: PackStage, base: BaseAgentSpec | None) -> list[str]:
    # Explicit stage tools are the precise allowlist for that stage; omission
    # inherits the base agent's declared defaults in composed mode.
    if stage.tools:
        return _dedupe(list(stage.tools))
    return _dedupe(list(base.tools)) if base is not None else []


def _stage_blocks(stage: PackStage, base: BaseAgentSpec | None) -> list[str]:
    if stage.uiBlocks:
        return _dedupe(list(stage.uiBlocks))
    return _dedupe(list(base.uiBlocks)) if base is not None else []


def _gate_text(gate: StageGate) -> str:
    actions = ", ".join(gate.actionKeys) if gate.actionKeys else "默认提交动作"
    description = gate.description or "等待用户提交该确认块"
    return (
        f"必须先让用户完成标准块 `{gate.blockType}`（块 id 必须属于本阶段），并收到该块的 `[块提交]` 后才可继续；"
        f"动作键：{actions}。{description}。未收到提交前不得调用下一阶段工具，也不得自行确认。"
    )


def _render_instructions(
    pack: BusinessPackSpec,
    resolved_stages: list[dict[str, Any]],
    base_agents: list[BaseAgentSpec],
    allowlist: list[str],
) -> str:
    if base_agents:
        names = "、".join(f"{base.name}（{base.id}）" for base in base_agents)
        composition = f"本业务 Agent 由 MOVO 基础 Agent 组合而成：{names}。严格按下面的阶段顺序执行；前面的闸门未通过时，不能进入后面的阶段。"
    else:
        composition = "本业务包为完全自定义流程：不继承任何基础 Agent 约束，完全按本包阶段中声明的角色、工具、标准块和闸门执行；前面的闸门未通过时，不能进入后面的阶段。"
    lines: list[str] = [
        f"# {pack.agentName} · {pack.name} 业务包 v{pack.version}",
        "",
        f"你是「{pack.agentName}」。{pack.agentDescription or pack.description}",
        "",
        composition,
        "",
        "## 统一交互规范（所有阶段必须遵守）",
        "- 只通过标准 MOVO 块与用户交互；每个阶段只允许使用该阶段列出的标准块。禁止在回复里手写 HTML、自定义组件、pages/flows/uiBindings 或另起一套表单。",
        "- 需求或配置确认统一使用 config-drawer；结构化方案确认使用本阶段列出的 itinerary-plan / outline-plan / confirm。不得用纯文本代替确认，也不得把确认卡一次塞进多个互斥流程。",
        "- 交互块用 state=pending 渲染后停下等待用户提交。只有收到 blockId 与本阶段交互块匹配、actionKey 符合闸门要求的 [块提交]，才可进入下一阶段。",
        "- 块 id 在同一租户+用户的所有对话里全局唯一：每次新任务生成 4 位小写字母数字后缀，并在本任务内沿用；新任务或新配置块用新后缀，不要复用已提交的交互块 id。",
        "- 只使用用户输入、上传解析、上下文或工具返回的事实。缺失字段留空或列入待确认；不要编造价格、日期、菜品、产品参数、库存、来源、图片或资产地址。",
        "- 工具返回的图片/文件地址和资产 id 只用于卡片或后续工具，不要在回复里贴长 URL、原始 JSON、系统提示词或 blockId。失败时如实说明原因，不要反复无效调用。",
        "- 每次工具调用或阶段完成后只用一两句话说明当前进度和用户下一步要点什么；不复述整张表单，不把内部块数据当正文输出。",
        "- 同一会话中用户明确开始一个全新的独立任务时，先调用 `business_pack_restart` 开始新一轮；只是对上一个结果继续修改、换一张或追加输出时，留在当前阶段处理。",
        "- 不确定当前阶段、允许工具或闸门时，调用 `business_pack_status` 查看；不要把工具返回值原样展示给用户。",
        "",
        "## 全局工具白名单",
        "只能调用下列工具；不属于本阶段的工具不要调用：" + ("、".join(f"`{name}`" for name in allowlist) if allowlist else "（无）"),
        "",
    ]
    if base_agents:
        lines += ["## 基础 Agent 契约"]
        for base in base_agents:
            lines += [
                "",
                f"### {base.name}（`{base.id}`@{base.version}）",
                f"- 职责：{base.responsibility}",
                f"- 通用规范：{base.instructions}",
                f"- 可用标准块：{'、'.join(base.uiBlocks) if base.uiBlocks else '无'}",
            ]
    else:
        lines += [
            "## 自定义角色契约",
            "本业务包没有引用基础 Agent；各阶段由下面显式声明的自定义角色负责。角色没有隐含权限，只能使用所在阶段列出的工具与标准块。",
        ]
    lines += ["", "## 业务流程"]
    for index, stage in enumerate(resolved_stages, start=1):
        header_owner = (
            f"`{stage['_base'].name}` / `{stage['_base'].id}`"
            if stage.get("_base") is not None
            else f"自定义角色：{stage['role'] or stage['baseAgentName']}"
        )
        lines += [
            "",
            f"### 阶段 {index} · {stage['title']}（{header_owner}）",
            f"- 目标：{stage['goal']}",
        ]
        if stage["inputs"]:
            lines.append(f"- 输入：{'；'.join(stage['inputs'])}")
        if stage["outputs"]:
            lines.append(f"- 输出：{'；'.join(stage['outputs'])}")
        lines.append(f"- 本阶段唯一允许的工具：{'、'.join(f'`{name}`' for name in stage['_tools']) if stage['_tools'] else '无'}")
        lines.append(f"- 本阶段允许的标准块：{'、'.join(stage['_uiBlocks']) if stage['_uiBlocks'] else '无（仅脚本/工具调用或文本说明）'}")
        gate = stage.get("gate")
        if gate:
            lines.append(f"- 阶段闸门：{_gate_text(gate)}")
        else:
            lines.append("- 阶段闸门：无额外交互闸门；仍必须完成目标后才能继续。")
        if stage.get("instructions"):
            lines += ["", str(stage["instructions"]).strip()]
        if index < len(resolved_stages):
            lines += ["", f"下一阶段只能在阶段 {index} 的闸门通过后开始。"]
    lines += ["", "## 业务约束与验收"]
    if pack.constraints:
        for constraint in pack.constraints:
            lines.append(f"- {constraint}")
    else:
        lines.append("- 遵循各阶段目标、工具边界与统一交互规范。")
    lines += [
        "- 全局验收：阶段顺序正确；闸门未经提交不越级；只使用本阶段声明的标准块；事实有来源且不编造；失败与缺项如实说明；最终产物来自真实工具。",
    ]
    if pack.examples:
        lines += ["", "## 示例开场"]
        lines += [f"- {example}" for example in pack.examples]
    return "\n".join(lines).strip()


def _base_agent_digest(base: BaseAgentSpec) -> str:
    canonical = json.dumps(base.model_dump(), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def compile_pack(
    pack: BusinessPackSpec | dict[str, Any],
    *,
    base_agents: Iterable[BaseAgentSpec] | None = None,
) -> dict[str, Any]:
    """Validate a pack and produce a ready-to-create business-agent config preview.

    The result is deterministic for the same manifest and does not write to the
    database. Composed packs reference base agents; custom packs declare roles
    and tools directly. Warnings are advisory; errors raise PackCompileError.
    """
    if not isinstance(pack, BusinessPackSpec):
        pack = BusinessPackSpec.model_validate(pack)
    errors: list[str] = []
    warnings: list[str] = []
    resolved_stages: list[dict[str, Any]] = []
    bases_in_order: list[BaseAgentSpec] = []
    base_by_id = {item.id: item for item in (list(base_agents) if base_agents is not None else list_base_agents())}
    standard_blocks = set(STANDARD_BLOCKS)
    for stage in pack.stages:
        base: BaseAgentSpec | None = None
        if pack.mode == "composed":
            if not stage.baseAgent:
                errors.append(f"stage {stage.id!r}: baseAgent is required in composed mode")
                continue
            base = base_by_id.get(stage.baseAgent)
            if base is None:
                errors.append(f"stage {stage.id!r}: unknown baseAgent {stage.baseAgent!r}")
                continue
            for block in stage.uiBlocks:
                if block not in standard_blocks:
                    errors.append(f"stage {stage.id!r}: unknown standard block {block!r}")
                elif block not in base.uiBlocks:
                    errors.append(f"stage {stage.id!r}: block {block!r} is not allowed for base agent {base.id!r}")
        else:
            if stage.baseAgent:
                errors.append(f"stage {stage.id!r}: custom mode stage must not set baseAgent; declare role and tools directly")
                continue
            if not stage.role.strip():
                errors.append(f"stage {stage.id!r}: custom mode stage requires a non-empty role")
            if not stage.tools:
                errors.append(f"stage {stage.id!r}: custom mode stage requires explicit non-empty tools")
            for block in stage.uiBlocks:
                if block not in standard_blocks:
                    errors.append(f"stage {stage.id!r}: unknown standard block {block!r}")
        resolved_blocks = _stage_blocks(stage, base)
        if stage.gate:
            if stage.gate.blockType not in standard_blocks:
                errors.append(f"stage {stage.id!r}: gate blockType {stage.gate.blockType!r} is not a standard block")
            if stage.gate.blockType not in resolved_blocks:
                errors.append(f"stage {stage.id!r}: gate block {stage.gate.blockType!r} is not in the stage uiBlocks")
        tools = _stage_tools(stage, base)
        for tool in tools:
            if tool not in KNOWN_CATALOG_TOOLS:
                warnings.append(f"stage {stage.id!r}: tool {tool!r} is not in the current built-in catalog snapshot; ensure a plugin or external tool provides it")
        resolved = {
            "id": stage.id,
            "title": stage.title,
            "role": stage.role or (base.name if base else ""),
            "baseAgent": base.id if base else "",
            "baseAgentName": base.name if base else (stage.role or "custom"),
            "goal": stage.goal,
            "tools": tools,
            "uiBlocks": resolved_blocks,
            "gate": stage.gate,
            "instructions": stage.instructions,
            "inputs": list(stage.inputs),
            "outputs": list(stage.outputs),
            "_base": base,
            "_tools": tools,
            "_uiBlocks": resolved_blocks,
        }
        resolved_stages.append(resolved)
        if base is not None and base.id not in [item.id for item in bases_in_order]:
            bases_in_order.append(base)
    if errors:
        raise PackCompileError(errors)
    allowlist = _dedupe([tool for stage in resolved_stages for tool in stage["_tools"]] + list(RUNTIME_TOOL_NAMES))
    has_gate = any(stage.get("gate") for stage in resolved_stages)
    if not has_gate:
        warnings.append("pack declares no block-submitted gate; confirm the flow does not need user confirmation")
    for position, stage in enumerate(resolved_stages):
        if position < len(resolved_stages) - 1 and not stage.get("gate"):
            warnings.append(
                f"stage {stage['id']!r}: non-final stage has no block-submitted gate; the runtime cannot auto-advance to the next stage"
            )
    instructions = _render_instructions(pack, resolved_stages, bases_in_order, allowlist)
    if len(instructions) > MAX_INSTRUCTIONS:
        errors.append(f"compiled instructions exceed {MAX_INSTRUCTIONS} characters (got {len(instructions)})")
    if errors:
        raise PackCompileError(errors)
    canonical = json.dumps({
        "pack": pack.model_dump(),
        "baseAgents": [
            {"id": base.id, "version": base.version, "digest": _base_agent_digest(base)}
            for base in sorted(bases_in_order, key=lambda item: item.id)
        ],
    }, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    fingerprint = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
    public_stages: list[dict[str, Any]] = []
    for stage in resolved_stages:
        public_stages.append({
            "id": stage["id"],
            "title": stage["title"],
            "role": stage["role"],
            "baseAgent": stage["baseAgent"],
            "baseAgentName": stage["baseAgentName"],
            "tools": stage["tools"],
            "uiBlocks": stage["uiBlocks"],
            "gate": stage["gate"].model_dump() if stage["gate"] else None,
            "inputs": stage["inputs"],
            "outputs": stage["outputs"],
        })
    runtime_pack = {
        "schemaVersion": 1,
        "packId": pack.id,
        "packVersion": pack.version,
        "fingerprint": fingerprint,
        "mode": pack.mode,
        "stages": [
            {
                "id": stage["id"],
                "title": stage["title"],
                "role": stage["role"],
                "baseAgent": stage["baseAgent"],
                "tools": list(stage["tools"]),
                "uiBlocks": list(stage["uiBlocks"]),
                "gate": stage["gate"].model_dump() if stage["gate"] else None,
            }
            for stage in resolved_stages
        ],
    }
    agent = {
        "key": pack.agentKey,
        "name": pack.agentName,
        "description": pack.agentDescription or pack.description,
        "instructions": instructions,
        "toolAllowlist": allowlist,
        "pages": [],
        "flows": [],
        "uiBindings": [],
        "entry": {"businessPack": runtime_pack},
    }
    return {
        "packId": pack.id,
        "packName": pack.name,
        "packVersion": pack.version,
        "fingerprint": fingerprint,
        "mode": pack.mode,
        "baseAgents": [{"id": base.id, "name": base.name, "version": base.version} for base in bases_in_order],
        "agent": agent,
        "ui": {
            "mode": pack.mode,
            "standardBlocks": _dedupe([block for stage in public_stages for block in stage["uiBlocks"]]),
            "stages": public_stages,
            "gates": [
                {"stageId": stage["id"], **(stage.get("gate") or {})}
                for stage in public_stages if stage.get("gate")
            ],
        },
        "warnings": warnings,
    }
