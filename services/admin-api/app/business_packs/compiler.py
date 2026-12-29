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
    is_ui_capability_token,
)
from .ui_capabilities import UI_PRESETS

RUNTIME_TOOL_NAMES: tuple[str, ...] = (
    "business_pack_status",
    "business_pack_restart",
    "business_pack_confirm",
    "business_pack_update_block",
)

# Snapshot of built-in tool names available to business agents. Plugin/external
# tools are deployment-specific, so unknown names are warnings, not hard errors.
KNOWN_CATALOG_TOOLS: frozenset[str] = frozenset({
    "ui_block", "poster_generate", "image_design_prepare", "image_design_generate",
    "roadbook_generate", "roadbook_extract_plan", "roadbook_fulfillment", "roadbook_booking",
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

DELEGATE_TOOL_PREFIX = "delegate_to_"


def delegate_tool_name(key: str) -> str:
    # Registered tool names admit only [A-Za-z0-9_]; the chat runtime
    # (enterprise_capabilities.runtime.contracts.delegate_tool_name) already
    # normalises '-' to '_'. Keep the compiled allowlist and prompt roster in
    # the same spelling so bound sub-agents are actually callable.
    return f"{DELEGATE_TOOL_PREFIX}{str(key).replace('-', '_')}"


def _component_page(component: dict[str, Any]) -> dict[str, Any]:
    """Snapshot a UI library component into the agent ``pages[]`` shape.

    Mirrors ``pageFromComponent`` in the admin-web pipeline: ``id`` is the
    component key and the snapshot is what the chat runtime serves to the
    interaction drawer.
    """
    key = str(component.get("key") or "")
    kind = str(component.get("kind") or "form")
    page: dict[str, Any] = {
        "id": key,
        "kind": "form" if kind == "form" else "component",
        "title": str(component.get("title") or component.get("name") or key)[:200],
        "display": "drawer" if component.get("display") == "drawer" else "inline",
        "html": str(component.get("html") or ""),
        "name": str(component.get("name") or component.get("title") or key),
    }
    if kind == "form" and isinstance(component.get("schema"), dict):
        page["schema"] = component["schema"]
    if kind == "component" and isinstance(component.get("actions"), list) and component["actions"]:
        page["actions"] = [
            {k: item[k] for k in ("name", "label", "fields") if k in item}
            for item in component["actions"] if isinstance(item, dict)
        ]
    ttl = component.get("ttlSeconds")
    if isinstance(ttl, int) and not isinstance(ttl, bool) and ttl > 0:
        page["ttlSeconds"] = ttl
    return page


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


def _expand_ui_tokens(tokens: Iterable[str], where: str) -> tuple[list[str], list[str]]:
    """Expand `preset:<name>` entries to their standard-block / capability tokens."""
    out: list[str] = []
    errors: list[str] = []
    for token in tokens or []:
        name = str(token or "").strip()
        if name.startswith("preset:"):
            preset = UI_PRESETS.get(name.split(":", 1)[1])
            if not preset:
                errors.append(f"{where}: unknown uiBlocks preset {name!r} (known: {', '.join(sorted(UI_PRESETS))})")
                continue
            out.extend(preset)
        else:
            out.append(name)
    return _dedupe(out), errors


def _gate_text(gate: StageGate) -> str:
    actions = ", ".join(gate.actionKeys) if gate.actionKeys else "默认提交动作"
    description = gate.description or "等待用户提交该确认块"
    return (
        f"阶段闸门需要用户确认：用户点击标准块 `{gate.blockType}` 提交（收到 `[块提交]`，块 id 属于本阶段），"
        f"或在对话中明确确认/同意/要求跳过确认后调用 `business_pack_confirm`，两种方式等效；"
        f"动作键：{actions}。{description}。只有用户确实确认后才能继续，不要把助手自己的提问或建议当成确认。"
    )


def _render_instructions(
    pack: BusinessPackSpec,
    resolved_stages: list[dict[str, Any]],
    base_agents: list[BaseAgentSpec],
    allowlist: list[str],
    ui_components: list[dict[str, Any]] | None = None,
    sub_agents: list[dict[str, Any]] | None = None,
) -> str:
    # The published prompt is the *runtime* prompt: it must read as one
    # business sub-agent doing its own consecutive stages. "Base agent" and
    # "business pack" are authoring/configuration concepts and are deliberately
    # absent here; their reusable responsibilities and rules are folded into
    # the stage that uses them.
    def runtime_text(value: Any) -> str:
        text = str(value or "")
        return text.replace("本业务包", "本流程").replace("业务包", "流程").replace("基础 Agent", "角色")

    lines: list[str] = [
        f"# {pack.agentName}",
        "",
        f"你是「{pack.agentName}」。{runtime_text(pack.agentDescription or pack.description)}",
        "",
        "按下面的阶段顺序独立完成整项任务；前面的闸门未通过时，不能进入后面的阶段。用户开始一个全新的独立任务时，从阶段 1 重新开始。",
        "",
        "## 统一交互规范（所有阶段必须遵守）",
        "- 只通过标准 MOVO 块与用户交互；每个阶段只允许使用该阶段列出的标准块。禁止在回复里手写 HTML、自定义组件、pages/flows/uiBindings 或另起一套表单。",
        "- 【对话最高优先级】用户自然语言说的话优先于卡片上的旧状态和旧值。用户在对话中明确确认、同意、说“继续/就这样/直接生成”，或明确要求跳过确认时，调用 `business_pack_confirm`（可带 actionKey、values、note）推进当前阶段闸门；这与用户点击确认卡等效，调用成功后直接继续下一阶段工具，不要再让用户点卡片或重复确认。只有用户确实确认或明确要求跳过时才可调用，绝不能把助手自己的提问/建议当成确认。",
        "- 【对话修改配置】用户在对话中修改任何表单/配置（例如字段值、选项、模板或结构化内容）时，以对话中的最新值为最高优先级：调用 `business_pack_update_block` 原地更新对应表单块（config-drawer 用 fields/templateId/options；itinerary-plan 用 plan/trip/fields/templateId）。更新后该块会重置为未提交（state=pending），同一会话里由本流程声明的关联块会联动更新。【改完就停】修改配置不等于确认：调用 `business_pack_update_block` 后本轮立即结束，只用一两句话向用户复述改动并说明“现在是未提交状态，确认后才会重新生成”；本轮不要调用 `business_pack_confirm`，也不要调用本流程的下游生成/执行工具（未获用户明确确认时运行时会拒绝 `business_pack_confirm`，返回 confirmation_required_after_edit）。只有用户本条消息已经明确说“改完直接生成/重新生成/确认”，才可以在更新后调用 `business_pack_confirm` 再继续。等用户在后续消息里说“确认/可以/重新生成”时，才调用 `business_pack_confirm`（可带 note 引用用户原话）继续；或请用户在卡片上重新提交。不要拿旧提交直接生成，也不要说配置已提交。不要要求用户再打开表单手改，也不要被卡片里的旧值覆盖。",
        "- 需求或配置确认统一使用 config-drawer；结构化方案确认使用本阶段列出的 itinerary-plan / outline-plan / confirm。确认卡是确认界面而不是必经步骤：用户已在对话中给出足够信息时，可以直接整理出结构化方案并展示，或直接进入后续工具；当用户说“不用再确认/直接生成”时，可用 `business_pack_confirm` 按当前方案确认。不得把确认卡一次塞进多个互斥流程。",
        "- 交互块用 state=pending 渲染后可停下等待用户提交；用户点击提交（收到 blockId 与本阶段交互块匹配、actionKey 符合闸门要求的 [块提交]）或对话确认（business_pack_confirm）都能通过闸门。",
        "- 所有卡片事件只有一种回传格式：[块提交] {blockId, actionKey, values}。A2UI 界面（a2ui）按钮的 values 为 {surfaceId, sourceComponentId, context, timestamp, userMessage?}；业务组件（component）的 values 为 {componentId, action, data}。收到后按 blockId 读取对应块继续，不要另写 [A2UI action] 或 [组件操作] 格式。",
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
    ui_kit = pack.uiKit
    if ui_kit.name or ui_kit.theme or ui_kit.blocks or ui_kit.components or ui_kit.copy:
        lines += ["", "## UI Kit（本流程的界面配方）"]
        if ui_kit.name:
            lines.append(f"- 配方名称：{ui_kit.name}")
        if ui_kit.theme:
            lines.append(f"- 主题：{ui_kit.theme}（由平台主题层应用，不要手写颜色或 CSS）")
        if ui_kit.blocks:
            lines.append(f"- 推荐块组合：{'、'.join(ui_kit.blocks)}")
        if ui_kit.components:
            lines.append(f"- 绑定组件：{'、'.join(ui_kit.components)}")
        if ui_kit.copy:
            lines.append("- 默认文案（可按任务事实填写具体值，不要改变结构）：")
            for key, value in ui_kit.copy.items():
                lines.append(f"  - {key}: {value}")
    if ui_components:
        lines += [
            "",
            "## 绑定的自定义 UI 组件",
            "下列 UI 组件库组件已绑定到当前 Agent，会话界面会展示它们（表单抽屉或行内组件）。需要收集信息或展示结果时可以提示用户打开对应组件；仍优先使用本阶段标准块完成确认与进度反馈。",
        ]
        for component in ui_components:
            title = str(component.get("title") or component.get("name") or component.get("key") or "")
            description = str(component.get("description") or "").strip()
            lines.append(
                f"- {title}（component key: `{component.get('key')}`，{component.get('kind') or 'form'}）"
                + (f"：{description}" if description else "")
            )
    if sub_agents:
        lines += [
            "",
            "## 可调用的业务子 Agent",
            "下列每个已绑定的业务 Agent 都有一个专用工具 delegate_to_<key>（名称见每行括号）。优先直接调用对应的专用工具，传入清晰的任务说明 task；子 Agent 会返回它的最终答复，你据此继续处理或汇总给用户。",
        ]
        for sub in sub_agents:
            key = str(sub.get("key") or "")
            lines.append(
                f"- {key}（工具 {delegate_tool_name(key)}）：{str(sub.get('description') or '').strip()}"
            )
    lines += ["", "## 工作流程"]
    for index, stage in enumerate(resolved_stages, start=1):
        stage_role = str(stage.get("role") or "").strip()
        header_owner = f"（{stage_role}）" if stage_role else ""
        lines += [
            "",
            f"### 阶段 {index} · {stage['title']}{header_owner}",
            f"- 目标：{runtime_text(stage['goal'])}",
        ]
        base = stage.get("_base")
        if base is not None:
            lines.append(f"- 本阶段职责：{runtime_text(base.responsibility)}")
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
        if base is not None and str(base.instructions or "").strip():
            lines += ["", "本阶段的执行要求：", runtime_text(str(base.instructions).strip())]
        if stage.get("instructions"):
            lines += ["", runtime_text(str(stage["instructions"]).strip())]
        if index < len(resolved_stages):
            lines += ["", f"下一阶段只能在阶段 {index} 的闸门通过后开始。"]
    lines += ["", "## 约束与验收"]
    if pack.constraints:
        for constraint in pack.constraints:
            lines.append(f"- {runtime_text(constraint)}")
    else:
        lines.append("- 遵循各阶段目标、工具边界与统一交互规范。")
    lines += [
        "- 全局验收：阶段顺序正确；闸门未经用户确认（卡片提交或对话确认）不越级；只使用本阶段声明的标准块；事实有来源且不编造；失败与缺项如实说明；最终产物来自真实工具。",
    ]
    if pack.examples:
        lines += ["", "## 示例开场"]
        lines += [f"- {runtime_text(example)}" for example in pack.examples]
    return "\n".join(lines).strip()


def _base_agent_digest(base: BaseAgentSpec) -> str:
    canonical = json.dumps(base.model_dump(), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def compile_pack(
    pack: BusinessPackSpec | dict[str, Any],
    *,
    base_agents: Iterable[BaseAgentSpec] | None = None,
    ui_components: dict[str, dict[str, Any]] | None = None,
    sub_agents: dict[str, dict[str, Any]] | None = None,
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
    component_map = {str(key): dict(value) for key, value in (ui_components or {}).items() if isinstance(value, dict)}
    sub_agent_map = {str(key): dict(value) for key, value in (sub_agents or {}).items() if isinstance(value, dict)}
    resolved_components: list[dict[str, Any]] = []
    for key in pack.uiComponents:
        component = component_map.get(key)
        if component is None:
            errors.append(f"uiComponents: unknown uiComponent {key!r} (not found in the UI component library)")
            continue
        resolved_components.append({
            "key": key,
            "name": str(component.get("name") or component.get("title") or key),
            "title": str(component.get("title") or component.get("name") or key),
            "kind": str(component.get("kind") or "form"),
            "display": str(component.get("display") or "inline"),
            "description": str(component.get("description") or ""),
        })
        kind = str(component.get("kind") or "form")
        if kind == "form":
            warnings.append(
                f"uiComponents: {key!r} is a custom form page. Standard blocks already cover form/confirm flows "
                "(config-drawer / form / confirm / choice); a custom page bound to a pack is only a manual entry "
                "and does not trigger any stage gate. Prefer a standard block unless the page truly needs UI the "
                "standard blocks cannot express."
            )
        else:
            warnings.append(
                f"uiComponents: {key!r} is bound as a page, but a business pack cannot declare flows/uiBindings; "
                "it is a manual-only entry and will not be opened automatically by the runtime."
            )
    resolved_sub_agents: list[dict[str, Any]] = []
    for key in pack.subAgents:
        if key == pack.agentKey:
            errors.append(f"subAgents: {key!r} must not reference the agent being compiled")
            continue
        agent_row = sub_agent_map.get(key)
        if agent_row is None:
            errors.append(f"subAgents: unknown business agent {key!r}")
            continue
        resolved_sub_agents.append({
            "key": key,
            "name": str(agent_row.get("name") or key),
            "description": str(agent_row.get("description") or "").strip()[:300],
        })
    delegate_tools = [delegate_tool_name(item["key"]) for item in resolved_sub_agents]
    for stage in pack.stages:
        base: BaseAgentSpec | None = None
        # `preset:<name>` tokens expand to standard-block / capability tokens first;
        # every later validation and the published prompt see the expanded list.
        expanded_blocks, preset_errors = _expand_ui_tokens(stage.uiBlocks, f"stage {stage.id!r}")
        errors.extend(preset_errors)
        if pack.mode == "composed":
            if not stage.baseAgent:
                errors.append(f"stage {stage.id!r}: baseAgent is required in composed mode")
                continue
            base = base_by_id.get(stage.baseAgent)
            if base is None:
                errors.append(f"stage {stage.id!r}: unknown baseAgent {stage.baseAgent!r}")
                continue
            for block in expanded_blocks:
                if is_ui_capability_token(block):
                    continue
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
            for block in expanded_blocks:
                if is_ui_capability_token(block):
                    continue
                if block not in standard_blocks:
                    errors.append(f"stage {stage.id!r}: unknown standard block {block!r}")
        for block in expanded_blocks:
            if block == "a2ui":
                stage_tools = _stage_tools(stage, base)
                if "a2ui" not in stage_tools:
                    warnings.append(
                        f"stage {stage.id!r}: uiBlocks declares 'a2ui' but the stage tools do not include 'a2ui'; "
                        "the agent cannot generate an A2UI surface without that tool"
                    )
                continue
            if not is_ui_capability_token(block):
                continue
            component_key = block.split(":", 1)[1]
            if component_key not in component_map:
                errors.append(f"stage {stage.id!r}: component capability {block!r} references an unknown uiComponent")
            elif component_key not in pack.uiComponents:
                errors.append(f"stage {stage.id!r}: component capability {block!r} must also be listed in uiComponents")
        resolved_blocks = _dedupe(expanded_blocks) if expanded_blocks else (_dedupe(list(base.uiBlocks)) if base is not None else [])
        if stage.gate:
            if stage.gate.blockType not in standard_blocks:
                errors.append(f"stage {stage.id!r}: gate blockType {stage.gate.blockType!r} is not a standard block")
            if stage.gate.blockType not in resolved_blocks:
                errors.append(f"stage {stage.id!r}: gate block {stage.gate.blockType!r} is not in the stage uiBlocks")
        tools = _stage_tools(stage, base)
        if delegate_tools:
            tools = _dedupe(tools + delegate_tools)
        for tool in tools:
            if tool not in KNOWN_CATALOG_TOOLS and tool not in delegate_tools:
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
    stage_block_union = _dedupe([
        block for stage in resolved_stages for block in stage["uiBlocks"] if not is_ui_capability_token(block)
    ])
    for block in pack.uiKit.blocks:
        if block not in standard_blocks:
            errors.append(f"uiKit: unknown standard block {block!r}")
        elif block not in stage_block_union:
            errors.append(f"uiKit: block {block!r} is not declared by any stage uiBlocks")
    for key in pack.uiKit.components:
        if key not in pack.uiComponents:
            errors.append(f"uiKit: component {key!r} is not listed in uiComponents")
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
    instructions = _render_instructions(
        pack, resolved_stages, bases_in_order, allowlist,
        ui_components=resolved_components, sub_agents=resolved_sub_agents,
    )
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
        # Declarative chat-edit linkage rules; the shared business-pack runtime
        # executes them without knowing any business field names.
        "linkages": [linkage.model_dump() for linkage in pack.linkages],
        "uiComponents": [item["key"] for item in resolved_components],
        "subAgents": [item["key"] for item in resolved_sub_agents],
        "uiKit": pack.uiKit.model_dump(),
        "presentation": pack.presentation.model_dump(),
        "compiledToolAllowlist": list(allowlist),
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
        "pages": [_component_page(component_map[item["key"]]) for item in resolved_components],
        "flows": [],
        "uiBindings": [],
        "subAgents": [
            {"key": item["key"], "description": item["description"]}
            for item in resolved_sub_agents
        ],
        # uiKit.theme is consumed as the business Agent's default theme id (the
        # user-web theme registry applies it). Operator overrides survive re-apply.
        **({"themeId": str(pack.uiKit.theme).strip()} if str(pack.uiKit.theme or "").strip() else {}),
        "entry": {
            "businessPack": runtime_pack,
            # Public, user-facing presentation + intent-routing metadata. The
            # chat runtime reads these to hand generic-chat messages to this
            # agent and to render the new-conversation capability entries.
            "examples": list(pack.examples),
            "routing": {
                "enabled": bool(pack.routing.enabled),
                "keywords": list(pack.routing.keywords),
            },
            "capabilities": [item.model_dump() for item in pack.routing.capabilities],
            # WorkBuddy-style manifest data: the pack's declarative UI recipe and
            # its marketplace presentation travel with the compiled Agent.
            "uiKit": pack.uiKit.model_dump(),
            "presentation": pack.presentation.model_dump(),
        },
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
            "standardBlocks": _dedupe([
                block for stage in public_stages
                for block in stage["uiBlocks"]
                if not is_ui_capability_token(block)
            ]),
            "capabilities": _dedupe([
                block for stage in public_stages
                for block in stage["uiBlocks"]
                if is_ui_capability_token(block)
            ]),
            "uiKit": {**pack.uiKit.model_dump(), "blocks": list(pack.uiKit.blocks), "components": list(pack.uiKit.components)},
            "presentation": pack.presentation.model_dump(),
            "stages": public_stages,
            "uiComponents": resolved_components,
            "subAgents": resolved_sub_agents,
            "gates": [
                {"stageId": stage["id"], **(stage.get("gate") or {})}
                for stage in public_stages if stage.get("gate")
            ],
        },
        "warnings": warnings,
    }
