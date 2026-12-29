# ADR-0001：对话 UI 三轨归一为「消息挂载的卡片」协议

- 状态：已接受；第二轮（壳/采集器/目录/manifest+clone）与第三轮（动作统一/落块/gate/配置入口/暗色 token/部分旧出口）已落地（2026-12-29）；剩余见 `docs/conversation-ui-unification-todo.md`
- 日期：2026-12-29
- 分析全文：`docs/conversation-ui-unification.md`（工作区文档）
- 相关：`docs/business-agent-block-protocol.md`（标准块 v1 契约）

## 背景

对话消息里同时存在三类 UI 能力，各自带一套解析入口、状态、动作、样式：

1. 应用自带的 MOVO 标准块（6 族 50 类，服务端 `BlockEnvelope` + `blockId` 拉取/轮询/upsert，`[块提交]` 动作，`BlockShell`，`--m-*` token）以及 4 种旧 `__movo_ui` 直通指令（open_form/job/artifact/block、custom.*）。
2. dsh-a2ui@0.7.1 的 MOVO 渲染器：`a2ui` 工具参数在执行态里被 `extractA2uiPayloads` 现场折叠后直接渲染，18 个组件子集，`[A2UI action]` 动作，`--a2-*` token，独立表面样式，不落服务端快照。
3. 业务自定义 UI：`custom.*` 沙箱 iframe 组件（`[组件操作]`）与 `open_form` 交互页（form/component，inline/drawer）。

结果：同一语义（表格/图表/KPI/进度/表单/确认）在 2–3 条轨上重复；状态/动作/回放/顺序/白名单/主题/外形规则不一致；业务包只能编排 `uiBlocks`（标准块），A2UI 与自定义组件不在装配词汇里。

## 决定

1. **只有一种进入对话的 UI 单元：`CardEnvelope`**（现有 `BlockEnvelope` 的泛化）。不论来源，进渲染前都归一为 `{ id, source, renderer, type, family, meta, state, payload, actions, run, seq, version }`。
2. **标准块协议（MOVO v1）是唯一的解析/状态/动作协议**。A2UI 与自定义组件、旧直通指令只作为 **adapter / body 渲染器**存在：
   - A2UI：优先把组件映射为标准块类型（Table→table、BarChart/LineChart/PieChart→chart、Stat→metrics、Progress→task、Timeline→timeline、Text→markdown、Image→image）；映射不了的 surface 作为 `type: 'a2ui'` 标准块承载，存服务端快照。
   - 自定义组件：`type: 'component'` 块（payload `componentId/dataRef`），iframe 只画 body，壳/标题/状态/步骤徽标/错误重试归平台。
   - `open_form` → `form`/`component` 块；`job` → `task`；`artifact` 指令 → `artifact` 块。
3. **一个消息采集器** `collectMessageCards(store.state, message)` 按执行态顺序产出卡片，取代 `AssistantMessageBody` + `ChatBlocks` + `extractA2uiPayloads` 等 4 份各自为政的 `state.order` 扫描循环。
4. **一个壳**：`BlockShell` 升级为 `MovoCardShell`，所有 renderer 共享几何（12px 圆角、14/16px 内边距、14px/700 标题、100% 宽、`--m-*` token、`BlockStateBadge`、`StepBadge`）。同类语义的卡片只有一种外形。
5. **一套状态词表与动作总线**：卡片状态只用 19 个共享状态；所有交互经 `CardAction` 白名单 → `dispatchBlockAction` → `[块提交] {blockId,actionKey,values}`。新增 `component_event` kind 承载 A2UI/组件事件；旧的 `[A2UI action]` / `[组件操作]` 文本只在解析层保留一版兼容，不再新产出。
6. **一份能力目录**：`BLOCK_SPECS`（50）+ A2UI 渲染组件（18，注册表化）+ 业务组件/交互页，统一列为 `uiCapabilities`；`uiBlocks` 白名单扩展为可写 `a2ui` 与 `component:<key>`；后台业务 Agent 配置、AI 提示词、文档从这份目录读。
7. **主题 token**：所有卡片只用 `--m-*`，由 `styles/theme/card-tokens.css` 桥接到 `--mv-*`（主题包生效）；禁止新字面量颜色。

## 第二轮落地（2026-12-29）

- 统一壳：`MovoCardShell.vue` 成为唯一胶片壳，`BlockShell` 变薄封装；`A2uiSurface` / `CustomComponentCard` / `InteractionInlineCard` 全部改用；状态徽标与 StepBadge 由壳渲染。
- 统一采集：`blocks/collect.ts` 纯函数 `collectMessageCards(state)` 一次遍历 `state.order`；`AssistantMessageBody` 只渲染 `.movo-card-stream`；`ChatBlocks` 用 `collectBlockRefs` + `itemOrder`（`display:contents` 的 flex order）与 A2UI/组件按消息位置交错。
- 目录：`business_packs/ui_capabilities.py` + `GET /api/business-packs/catalog.uiCapabilities`（18 rendered / 20 unsupported / semanticMap / 5 protocols）。
- manifest：`PackPresentation` + `PackUiKit`（WorkBuddy plugin.json 风格）；`uiBlocks` 可写 `a2ui` 与 `component:<key>`；编译进 `agent.entry` 与 runtime pack；三个内置包补齐；`POST /packs/{id}/clone` + 既有 `apply-draft`。
- 细节见 `docs/conversation-ui-unification.md` §10；未做项与建议顺序见 `docs/conversation-ui-unification-todo.md`。

## 第三轮落地（2026-12-29 上午）

- 动作统一：`component_event` kind；A2UI / component 事件经 `BlockSubmit` → `POST /api/movo-ui/blocks/{id}/actions` → `[块提交] {blockId, actionKey, values}`；旧文本只在解析层兼容（`movo_ui/card_actions.py`）。
- 落块：标准块 50→52（`a2ui` / `component`）；`a2ui_blocks.py` 在 turn_runner 折叠 a2ui 工具结果并 upsert；`handle_custom_directive` 为带 componentId 的 custom.* 指令 upsert `component` 块并附 `blockId`；前端 collector/BlockRenderer 走块，历史消息保留旧路径。
- gate/guard：`a2ui`/`component` 可作 `gate.blockType`；guard 检查 a2ui 工具的阶段 uiBlocks；事件块可重复提交并校验 componentId/surfaceId。
- 配置：业务包编辑器接 `component:<key>` 选项、uiKit 摘要、a2ui/component gate；`EXTRA_TOOL_NAMES` 补 `a2ui`、`call_business_agent`。
- WorkBuddy 运行时：prompt 消费 `uiKit`（name/theme/blocks/components/copy）；`uiKit.theme`→新 Agent `themeId`；`preset:<name>` 展开；后台克隆模板按钮/模态框。
- 视觉：`html.theme-dark` 的 `--m-*`；`ArtifactCard`/`JobCards` 用 `MovoCardShell`；删 `A2uiBlock.vue`。
- 仍未做：A2UI 语义映射、component:<key> guard、A2UI 表单组件、旧直通指令 CardEnvelope、requires[] 预检、模板市场、Docker E2E/暗色截图。细节见 `docs/conversation-ui-unification.md` §11。

## 第四轮落地（2026-12-29 10:45）

- Docker：重建 `:local` 的 chat-api / admin-api / user-web / admin-web，compose up + gateway reload，15 容器 healthy。
- 修复 A2UI 落块不可达：`turn_runner._tool_ui_directive` 对 `binding_ui is None` 提前 return，导致 `a2ui` 工具从不写块；改为 A2UI 不短路、直接进 `persist_a2ui_block`；新增 `tests/test_a2ui_directive_flow_unit.py`。
- 真实会话 E2E（无头 Chrome + `Input.dispatchMouseEvent`）：A2UI 按钮 → block submitted → 用户消息 `[块提交]` → Agent 续跑 → 刷新后仍在；组件 iframe `.choose-btn` → 同样链路。证据见 §12.2 / §12.3。
- 暗色：三类卡截图；`BlockStateBadge` 状态色改用 `--m-*` token（暗色可读）；已知 iframe 内部主题与 `BlockSubmissionMessage` 仍是浅色。
- 未做：见 todo 清单（A2UI 语义映射、配置页 E2E、requires[]、模板市场等）。

## 第一轮已完成的切片（P0-1）

- 新增 `apps/user-web/src/styles/theme/card-tokens.css`，并在 `main.ts` 引入：24 个 `--m-*` 变量此前全部未定义，各消费点退回各自硬编码兜底色（仅 `--m-bg-soft` 就有 4 种）；现在统一映射到 `--mv-*`。
- 不改布局、结构、逻辑。

## 后果

- 正面：主题包/暗色只改一处；同一语义只维护一种卡片；A2UI 与自定义组件自动获得状态、回放、轮询、白名单、gate、步骤徽标；业务包可以编排全部 UI 能力。
- 成本：`a2ui` 落块需要 chat-api 写入（新增块类型 + 投影）；旧消息仍需兼容 `[A2UI action]`/`[组件操作]` 文本；`extractA2uiPayloads` 要保留“实时预览”路径直到落块完成。
- 不兼容：新产出不再发 `[A2UI action]`/`[组件操作]` 文本；旧 Agent 指令若直接匹配这些字符串，需要一版兼容窗口。

## 未决 / 待评审

- 是否把 A2UI 的 `type: 'a2ui'` 纳入标准块 50 → 51，还是把每个 surface 强制映射到现有类型（映射不了则拒绝渲染）？建议前者（`renderer: 'a2ui-surface'` 的逃生口仍在标准壳内）。
- `custom.*` 组件是否全部保留“逃生口”，还是只允许注册过 `uiKit.components` 的组件被业务包使用？建议先保留、后台标 `experimental`。
- 暗色模式：已解决 —— `card-tokens.css` 的 `html.theme-dark` 整组 `--m-*` 覆盖 + `BlockStateBadge` 用 token；第四轮已真实截图（§12.4）。残留：opaque iframe 内部主题、`BlockSubmissionMessage` 等旧回执卡。