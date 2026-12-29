# MOVO 对话 UI 三轨统一：清点 · 重复项 · 规则差异 · 目标协议

> 状态：**滚动设计与实施日志，非现状权威**。§0–§5 是清点与目标模型，§10 起是多轮实施记录（当前到 §20）。接手先读 [`docs/README.md`](README.md)、[`docs/architecture.md`](architecture.md)、[`docs/adr/0001-unified-conversation-ui-cards.md`](adr/0001-unified-conversation-ui-cards.md)；判断现状以代码为准，本文只用于追溯设计与某轮改动。
> 口径：只统计 `apps/user-web` 里真正会渲染到对话消息里的内容；后台 admin 设计器里的编辑器 UI 不在内。
> 代码基线：2026-12-29 01:20 的 `movo/` 工作区；块数量以 `src/blocks/specs.ts` 为准（当前 6 族 52 类型）。

## 0. 一句话结论

当前不是“一个协议”，而是**同一个渲染位置的 9 条独立出口**，其中 3 条是“新 UI 能力”（标准块 / A2UI / 自定义组件），6 条是历史直通指令与执行态产物。三套能力的**壳、状态、动作、持久化语义、主题 token 各自为政**：

- 标准块（MOVO 协议 v1）：服务端持有块信封，前端按 `blockId` 拉取 + 轮询；有 6 族 50 类、统一 `state` 词汇、统一 `BlockShell`、统一动作总线。**这是应当被统一的“应用自带解析协议”**。
- A2UI：`a2ui` 工具调用的参数被前端 `extractA2uiPayloads` 从执行态里扫出来直接渲染，不走块信封、不落服务端快照、不参与 `uiBlocks` 白名单；有自己的 `--a2-*` token 和独立表面样式。上游 38 个组件，MOVO 只实现了 18 个。
- 自定义业务 UI：两种东西。①`custom.*` 指令 → 沙箱 iframe 组件（`componentId` + `dataRef`，自己的 postMessage 桥）；②`open_form` 指令 → 交互页（`kind: form|component`，`display: inline|drawer`，schema 驱动表单）。两者都不进块信封与 `uiBlocks` 白名单，样式全部硬编码。

**重复是实质性的**：A2UI 的 Table / 三类图表 / Stat / Progress / Timeline 与标准块 `table` / `chart` / `metrics` / `task` / `timeline` 表达同一批语义；自定义组件里的“海报结果”“行程表单”“标书大纲”几乎都是已有标准块（`image` / `artifact`、`itinerary-plan`、`outline-plan`、`config-drawer`）的手写复刻。**规则也不一致**：同一种“用户点了卡片按钮”在三条轨上是三种用户消息、三种校验、三种回执；只有标准块有服务端状态与真实回放。

目标（详见 §5）：**一条消息 → 一个有序卡片流 → 一种信封（CardEnvelope）→ 一个平台壳（MovoCardShell）→ 一套状态词表 → 一个动作总线**。A2UI 与自定义 HTML 只保留“身体渲染器”的角色（protocol adapter），其余全部收编进 MOVO 自带协议。

---

## 1. 消息里到底有哪几条 UI 出口

`components/chat/AssistantMessageBody.vue` 的模板（L166–L275）按固定顺序渲染，彼此之间**没有统一排序**：

| # | 出口（组件） | 触发来源 | 数据从哪来 | 属于哪类 |
|---|---|---|---|---|
| A1 | `ChatBlocks`（L188） | 工具结果 `payload.ui.type === 'block'`（+ `payload.uiBlocks[]` 附加） | `GET /api/movo-ui/blocks/{blockId}`，非终态每 1.5s 轮询；运行中块由 `listMovoBlocks(conversationId, messageId)` 发现 | 标准块（内置协议） |
| A2 | `JobCards`（L186） | 旧指令 `type: 'job'` | 指令内 `jobId` + 任务轮询（`JobCards.vue`） | 内置直通指令 |
| A3 | `ArtifactCard`（L196） | 旧指令 `type: 'artifact'`（`payload.ui.type === 'artifact'`） | `artifactStore` 响应式登记表（`artifactId`） | 内置直通指令 |
| A4 | `InteractionInlineCard`（L211） | 旧指令 `type: 'open_form'` | `GET /api/interaction-pages/{pageId}`（可能同时有右侧抽屉 `InteractionDrawerHost`） | 内置直通指令 / 业务交互页 |
| B1 | `A2uiBlock`（L180） | 执行态里成功的 `a2ui` 工具调用（`extractA2uiPayloads(store.state)`） | 工具 `payload.args.messages`，前端折叠 `createSurface/updateComponents/updateDataModel/deleteSurface` | A2UI |
| B2 | （body 外）`ExecutionViewV3` 工具步骤 | 执行态 tools | 不渲染业务卡，只显示步骤 | 执行态 |
| C1 | `CustomComponentCard`（L224） | `payload.ui.type` 以 `custom.` 开头且带 `componentId` | `GET /api/interaction-pages/{componentId}` + `GET /api/ui/payloads/{dataRef}` | 自定义业务 UI |
| D1 | `ArtifactList`（L248） | 执行态 `state.artifacts`（`visibleAnswerArtifacts`） | 执行态产物列表 | 执行态产物 |
| D2 | `CodeTaskChangeCard`（L238） | `message._codeChanges` | 会话的代码变更集 | 执行态产物 |

另外：正文 Markdown 里的 `artifact-paths` / 文件引用（`AssistantMarkdown` → `CodeFilePreview` 等）是**正文内联**渲染，不算“卡片出口”。

> 关键事实：**“都是根据消息渲染的”只在最外层成立**。每条出口都各自写了一遍 “遍历执行态 `state.order` 的 tool item + 判断完成态 + 读 `payload.ui`” 的循环（`AssistantMessageBody.vue` 的 `artifactCards` / `inlineForms` / `customComponents`，`ChatBlocks.vue` 的 `directives`，`A2uiBlock` 的 `extractA2uiPayloads`）。这 4+ 份扫描器就是规则分叉的根。

---

## 2. 三种能力各自有哪些“对话 UI 解析”

### 2.1 标准块（应用自带协议）— 6 族 50 类

注册表：`src/blocks/specs.ts:39`（`BLOCK_SPECS`），类型 `src/blocks/types.ts`，信封契约 `docs/business-agent-block-protocol.md`。

| 族 | 数 | 类型（name） |
|---|---|---|
| content 内容与数据 | 13 | `markdown`(富文本)、`code`(代码块)、`metrics`(指标卡)、`table`(数据表格)、`compare-table`(对比表)、`chart`(图表)、`risk-list`(风险清单)、`checklist`(清单)、`image`(图片)、`file`(文件卡)、`timeline`(时间线)、`tabs`(标签页)、`collapse`(折叠块) |
| interaction 对话内交互 | 10 | `confirm`(确认卡)、`choice`(选项卡)、`clarify`(澄清问题卡)、`form`(表单卡)、`slots`(槽位补齐卡)、`auth`(授权请求卡)、`feedback`(反馈卡)、`config-drawer`(配置抽屉)、`itinerary-plan`(行程规划卡)、`outline-plan`(大纲规划卡) |
| task 任务与进度 | 7 | `task`(任务卡)、`subtasks`(子任务清单卡)、`stages`(阶段时间线)、`live-preview`(流式预览卡)、`partial-failure`(部分失败卡)、`deliverables`(交付物清单卡)、`receipt`(完成回执卡) |
| artifact 制品工作台 | 6 | `artifact`(文档入口卡)、`artifact-editor`(文档编辑卡)、`comments`(评论线程卡)、`versions`(版本时间线卡)、`revision-request`(AI 修订状态卡)、`export-menu`(导出菜单卡) |
| action 操作卡 | 6 | `action-entry`(操作入口卡)、`action-panel`(操作面板)、`suggestions`(下一步建议)、`result-receipt`(执行回执卡)、`wizard`(多步向导)、`link-card`(外链卡) |
| system 系统状态与引用 | 8 | `error`(错误重试块)、`quota`(额度提示卡)、`running`(运行中提示)、`tool-trace`(工具调用轨迹)、`resume`(中断恢复卡)、`empty`(空状态引导)、`citations`(引用来源)、`ai-label`(AI 生成标识) |

标准块的契约（应成为统一目标）：

- 信封 `BlockEnvelope = { id, type, family, meta{title,subtitle,icon,tone}, state, payload, actions[], seq, version, updatedAt }`；`id` 稳定、跨对话全局唯一，同 id 后续写入是原地 upsert，`version` 递增；`seq/version` 拒旧。
- 状态词表 19 个：`idle pending queued running done submitted partial failed cancelled expired error draft saved exporting exported open resolved active`，终态集合见 `BLOCK_TERMINAL_STATES`（`specs.ts`）。
- 动作白名单 `kind`：`send_prompt | open_artifact | open_url | open_panel | copy | export_artifact | dismiss`（`blocks/actions.ts` 总线，最多 8 个）。前端 `submit` → `POST /api/movo-ui/blocks/{id}/actions`，成功后把用户选择写成下一条用户消息，末尾带 `[块提交] {blockId,actionKey,values}`（`blocks/blockSubmission.ts`）。
- 平台壳 `BlockShell.vue`：标题回退链 `meta.title → spec.name → type`、副标题、icon、状态徽标（`BlockStateBadge`）、`footer` 插槽；壳只负责壳，body 由 `BlockRenderer.vue` 按 type 分派（`DataBlocks/ListBlocks/TaskBlocks/InteractionBlocks/ArtifactBlocks/ActionBlocks/SystemBlocks/MediaBlocks/TextBlocks` 等）。
- 白名单：业务包 stage 的 `uiBlocks` 决定该步骤能出哪些块类型；`compiler.py` 强制 `stage.uiBlocks ⊆ baseAgent.uiBlocks`。

### 2.2 内置直通指令（`__movo_ui`，v1/v2）— 4 种 + 1 通配

解析器 `components/interaction/movoUi.ts`：`KNOWN_UI_TYPES = {open_form, job, artifact, block}`，另加 `custom.*` 通配。来源是工具结果：v2 读投影后的 `payload.ui`；v1 回退读 `payload.__movo_ui` / `result_summary` / `result` / `output`。

| type | 渲染器 | 说明 |
|---|---|---|
| `block` | `ChatBlocks` → `BlockRenderer` | 指向标准块资源：`{blockId, blockType, seq?, state?}`；`payload.uiBlocks[]` 可一次附带多个。**这才是标准块进对话的入口**。 |
| `job` | `JobCards` | 异步 job 的进度/结果（带 `jobId`）；与 task 族语义重叠。 |
| `artifact` | `ArtifactCard` + `ArtifactList` | 可编辑 HTML 产物的入口卡（`artifactId/version/title/summary/author/kind`）。 |
| `open_form` | `InteractionInlineCard` / `InteractionDrawerHost` | 交互页：`kind: form` 为 schema 表单（`schema.fields`，见 `formBridge.ts`）；`kind: component` 为 HTML 组件；`display: inline|drawer` 由页面配置决定。 |
| `custom.<name>` + `componentId` | `CustomComponentCard` | 见 §2.3。 |

另有不属于指令的“产物/执行态”渲染：`ArtifactList`（`state.artifacts`）、`CodeTaskChangeCard`、Markdown 正文中的文件引用（`AssistantMarkdown` + atomic `CodeFilePreview`）、`ExecutionViewV3` 的工具步骤。它们不是“卡片协议”，但占着对话里的视觉位置，统一时需保留。

### 2.3 A2UI（新接入，dsh-a2ui@0.7.1 的 MOVO 版渲染器）

- 进入方式：模型调用 `a2ui` 工具，`A2uiBlock` 从执行态提取 `payload.args.messages` 并折叠成 surfaces（`components/a2ui/extract.ts`）。**不是** `payload.ui` 指令，不落块表，不参与 `uiBlocks` 白名单。
- 消息类型：`createSurface` / `updateComponents` / `updateDataModel` / `deleteSurface`；绑定用 JSON Pointer（`binding.ts`）；动作仅 `action.event` 按钮 → 拼接 `[A2UI action] {…context}` 作为普通用户消息发回（`A2uiNode.vue:278`）；本地交互（排序、图例、tooltip、标签页等）不发消息。
- 设计原则（上游 README）：一次调用一个自包含快照；同一次调用内的增量消息会累积；**跨调用不能原地改历史卡片**。
- 上游组件目录共 38 个（官方 basic 18 + 扩展 20）；MOVO 的 Vue 渲染器只实现了 **18 个**（`A2uiNode.vue` 的 `type === '…'` 分支）：
  - 已支持：`Text`、`Image`、`Row`、`Column`、`List`、`Card`、`Divider`、`Button`、`Table`、`BarChart`、`LineChart`、`PieChart`、`Stat`、`Progress`、`Section`、`Box`、`Grid`、`Conditional`。
  - 上游有、MOVO 未实现（20）：`Icon`、`Video`、`AudioPlayer`、`Tabs`、`Modal`、`TextField`、`CheckBox`、`ChoicePicker`、`Slider`、`DateTimeInput`、`ParetoChart`、`RadarChart`、`Diagram`、`SankeyChart`、`BoxPlot`、`Histogram`、`Plot`、`FramePlayer`、`Heatmap`、`Timeline`。
  - 后果：README 里“表单 + 提交/审批按钮”的 A2UI 路径在 MOVO 里**不可用**；A2UI 实际只能做展示型卡片 + `action.event` 按钮。
- 样式：`a2ui.css` 的 `--a2-*` 别名到 `--mv-*`，并有完整 `html.theme-dark` 覆盖（L49–L76）；表面是 `radius-lg=16px`、padding `16px 18px 18px`、带 `A2UI` 标签的独立头。

### 2.4 我们自己新增的业务 UI 组件

(a) **自定义 HTML 组件** `CustomComponentCard.vue`：
- 指令 `type: 'custom.<name>'` + `componentId`（≤200）；`dataRef` 或内联 `data`；`run` 步骤徽标。
- HTML 来自 `GET /askai-api/api/interaction-pages/{componentId}`（`api/uiComponents.ts`）；数据来自 `GET /askai-api/api/ui/payloads/{ref}`。
- 渲染：opaque-origin iframe（`sandbox="allow-scripts allow-forms"`、`referrerpolicy="no-referrer"`、`srcdoc` 注入 `componentBridge.ts`）；postMessage 协议：`movo:component-ready` / `movo:component-init{componentId,data}` / `movo:component-height` / `movo:component-action{requestId,componentId,action,data}` / `movo:component-action-result` / `movo:component-notice`。
- 动作：校验 `event.source`、`componentId` 一致、action 格式、整行 `[组件操作] {componentId,action,data}` ≤ 8000 字符 → 作为用户消息发回（`AssistantMessageBody` → `a2ui-action` → `ChatWindow` send）。可折叠保活；高度自适应（上限视口 68%）。
- 设计：`max-width: 640px`、`radius 14px`、头部 `#f8fafc` 背景、`13.5px/700` 标题、硬编码 slate 色值；没有 `BlockStateBadge`、没有标准 `state`。

(b) **交互页** `InteractionInlineCard.vue` / `InteractionDrawerHost.vue` / `InteractionDrawer.vue`：`open_form` 指令（`interactionId`）；页面由管理端“UI 组件”配置，`kind: form`（`schema.fields` 驱动、`formBridge.ts` 提交）或 `kind: component`（HTML，`componentId`）；`display` inline/drawer。也支持 `run` 步骤徽标。

(c) **业务包（Business Pack）里的业务 Agent 装配**（已有，属于“快速配置业务 Agent”的现状）：`services/admin-api/app/business_packs/packs/*.json`（如 `travel-roadbook.json`、`image-design.json`）→ `stages[]` 每段 `baseAgent + tools + uiBlocks + gate + instructions` → `compiler.py` 编译为 chat-api 的 agent profile/run。`gate.type = block-submitted` 等让流程可以**等用户在某类块上点某个动作**再进入下一段。**但 `uiBlocks` 只认标准块类型**：A2UI、自定义组件、交互页都不在白名单/编排词汇里。

---

## 3. 重复项（同一语义被多种协议各做一遍）

| 语义 | 标准块（应保留） | A2UI 重复 | 自定义/交互页重复 | 判定 |
|---|---|---|---|---|
| 表格 | `table` / `compare-table` | `Table` | 手写表格组件 | A2UI Table 应映射为 `table` 载荷或由统一表体渲染；不保留第二套表头/排序/导出 |
| 柱/折/饼图 | `chart`（`chartType`） | `BarChart` / `LineChart` / `PieChart` | 手写 SVG 图表 | 同一 `chart` 数据契约；A2UI 图表作为额外渲染器适配到 `chart.payload` |
| KPI | `metrics` | `Stat` | 手写指标卡 | 重复 |
| 进度 | `task` / `running`（percent） | `Progress` | 手写进度条 | 重复 |
| 时间线 | `timeline` | `Timeline`（MOVO 未实现） | — | 上游有，MOVO 无；实现时归 `timeline` |
| 文本/说明 | `markdown` / `collapse` | `Text` / `Section` | 任意 `<p>` | 重复（A2UI Text 仅在 surface 内组合时有意义） |
| 图片 | `image` | `Image` | 海报结果组件里的 `<img>` | 重复；海报结果应走 `image`（带 generation 进度）或 `artifact` |
| 表单 | `form` / `slots` / `clarify` | `TextField/CheckBox/ChoicePicker/Slider/DateTimeInput`（**MOVO 未实现**） | 交互页 `kind: form`、`formBridge.ts` | 严重重复但协议不同；A2UI 表单路径目前断的，不要补第二套 |
| 确认/选择 | `confirm` / `choice` | A2UI `Button action.event` | 交互页确认/选择 | 重复；统一为 `confirm`/`choice` 块 |
| 任务进度/分步 | `task` / `subtasks` / `stages` / `wizard` | — | `job` 指令 + `JobCards` | `job` 是旧版任务卡，应适配成 task/stages |
| 配置/行程/大纲/标书 | `config-drawer` / `itinerary-plan` / `outline-plan` | — | 手写 HTML 组件/交互页（历史原因） | 迁移到标准块；自定义组件只保留真正的逃生口 |
| 文档/产物入口 | `artifact` / `file` / `deliverables` | — | `ArtifactCard`（指令）+ `ArtifactList`（执行态） | 三套入口卡指向同一 artifact，应合并为 `artifact` 块 + 执行态投影 |
| 反馈 | `feedback` | — | — | 无重复 |
| 错误/额度/空态 | `error` / `quota` / `empty` / `resume` | 无 | 手写错误块 | 统一用 system 族 |
| 引用 | `citations` + Markdown 角标 | — | — | 无重复 |

**重复的根源**：同一件事存在两个以上的“生产者 → 渲染器”链条；A2UI 是协议级重复（自带组件树），自定义组件是能力级重复（HTML 想画什么画什么）。

---

## 4. 规则是否一致？—— 12 处不一致（按影响排序）

| # | 维度 | 标准块 | A2UI | 自定义组件 / 交互页 | 影响 |
|---|---|---|---|---|---|
| R1 | **数据源与回放** | 服务端块表：message 只有 `{blockId}` 引用，刷新后 `GET` 同一信封，可跨会话恢复 | 前端从执行态 `args.messages` 现场折叠；服务端不存 surfaces | 页面 HTML 存交互页表，数据 `dataRef` 存 payload 表；执行态丢失就渲染不了 | 同一句“消息驱动”，只有标准块是**可回放的服务端快照**；A2UI 刷新/重放依赖执行态投影是否还在（`extract.ts` 还依赖 `args` 或 `presentationMeta` 投影） |
| R2 | **原地更新** | 同 `id` upsert，`version`/`seq` 拒旧，1.5s 轮询非终态 | 一次调用一个自包含快照，**不能原地改历史卡片** | iframe 内自己管，宿主只能整卡重载 | 长任务（生图、写作）只有块能做“先速览再补全”；A2UI/自定义组件做不到 |
| R3 | **状态机** | 19 个共享状态 + `BlockStateBadge` + 终态判定 | 无状态概念 | 只有组件本地 `loading/ready/error/mounted`，无徽标 | 用户无法在三类卡上读到同一套“进行中/已完成/失败” |
| R4 | **动作与回执** | `actions[]` 白名单 → `POST /actions` → `[块提交] {blockId,actionKey,values}`；服务端校验并回写块状态 | `action.event` → 本地求值 context → 用户消息 `[A2UI action] …`；**无服务端校验/无持久化** | `MovoComponent.emit` → 校验 source/componentId/长度 → `[组件操作] {componentId,action,data}`；交互页走 `formBridge` 自己的提交格式 | 同一句“用户确认”，三条通道、三种文本格式、三种校验（客户端/服务端）；Agent 指令要为每种格式分别写解析 |
| R5 | **同一消息内的顺序** | `ChatBlocks` 按执行态 `order` | `A2uiBlock` 永远在看板之前渲染（先 A2UI 后 JobCards 后块） | artifact/inline/custom 各有固定分组，同样是先于/后于执行态顺序 | 工具 A（块）→ 工具 B（A2UI）→ 工具 C（块）的视觉顺序被打乱为“所有 A2UI 卡全在顶部” |
| R6 | **白名单与编排** | 业务包 stage `uiBlocks` 白名单 + `gate.blockType` 可 gate | 不在 `uiBlocks` 里，不可被 gate | 不在 `uiBlocks` 里，不可被 gate | 平台能“装配”的只有标准块；A2UI/自定义组件游离在业务包编译器之外（`compiler.py` 只校验 uiBlocks 子集） |
| R7 | **主题 token** | 24 个 `--m-*` 变量被用，**却没有任何样式定义**（见本次修复：`styles/theme/card-tokens.css`）；同一个 `--m-bg-soft` 的兜底色出现 4 种（#f3f4f6/#f9fafb/#eef2f7/#f8fafc） | `--a2-*` → `--mv-*` 完整别名 + 暗色覆盖 | 硬编码 `#fff/#f8fafc/#1e293b/#dbe3ee…`，主题包与暗色完全失效 | 切主题包（acme 等）时 a2ui 变色、块与自定义组件不变；同类卡颜色不一 |
| R8 | **外形** | radius 12、padding `14px 16px`、border `--m-border`、全宽、标题 14/700、`BlockStateBadge`、无折叠 | radius 16、padding `16px 18px 18px`、独立标题头 + `A2UI` 标签、compact 模式 | radius 14、`max-width: 640px`、头部灰底、标题 13.5/700、可折叠、无 badge | 截图里三类卡摆在一起像三个产品 |
| R9 | **宽度** | 100% | 100% | 640px（自定义）/ 560px（ArtifactCard） | 同一列里宽窄跳变 |
| R10 | **i18n** | `spec.name` 只有中文 | 组件内 `locale` 分支（en/zh） | 组件自己决定 | 英文界面标准块标题仍是中文 |
| R11 | **能力目录** | `BLOCK_SPECS`（50）+ 后端白名单 | 渲染器 `type === …` 分支散在单个 `.vue` 里，**没有注册表**；支持的 18 个无法被后台/AI 查询；`docs/business-agent-block-protocol.md:26` 还写“48 个”与代码不一致 | 交互页在数据库 (`pages[]`)，`kind` 两个值；后台 UI 组件页与业务包不能引用同一份目录 | 无法生成“当前平台可选 UI 能力”目录；业务 Agent 配置页的工具下拉只有 6 个 `EXTRA_TOOL_NAMES`，`call_business_agent` 不在其中（历史遗留） |
| R12 | **失败降级** | 拉块失败→卡内重试；未知 type→`BlockRenderer` 兜底 | 未知组件→`a2ui-unsupported` 占位；失败或运行中的 `a2ui` 调用不渲染 | 组件不可用/加载失败→卡内重试 + notice；未知指令只 `console.info` | 降级行为三种 |

---

## 5. 统一目标：一条消息 UI 流 + 一个信封 + 一个壳 + 一个动作总线

> 原则：**协议（producer）可以不同；进入渲染前必须归一成同一种 CardEnvelope。** “不同卡片不同交互只是协议不同”成立的前提，是它们过了适配层之后都叫同一种东西。

### 5.1 归一化信封 `CardEnvelope`（= 现有 BlockEnvelope 的泛化）

```jsonc
{
  "id": "…",                  // 稳定资源 id：同 id 原地 upsert；A2UI/组件/旧指令也分配 id
  "source": "block|a2ui|component|legacy_form|job|artifact|exec_artifact",
  "renderer": "movo-blocks|a2ui-surface|html-iframe|schema-form", // 只决定 body 怎么画
  "type": "table|chart|task|form|itinerary-plan|…",  // 统一语义类型（A2UI Table → table）
  "family": "content|interaction|task|artifact|action|system",
  "meta": { "title", "subtitle", "icon", "tone" },
  "state": "pending|running|done|…",  // 同一个 19 词表 + 终态表
  "payload": { /* 按 type 的载荷；adapter 负责把原协议映射进来 */ },
  "actions": [ { "key", "label", "style", "kind", "…" } ], // 同一个白名单 + 同一个总线
  "run": { "flowTitle", "stepIndex", "stepCount", "stepTitle" }, // StepBadge 对三类都成立
  "seq": 0, "version": 0, "updatedAt": "…"
}
```

### 5.2 三个适配器（只做翻译，不拥有 UI）

1. **A2UI → CardEnvelope**：保留 A2UI 组件树作为 `renderer: 'a2ui-surface'` 的 body（通用自适应渲染），并**推荐**映射到标准块：`Table→table`、`BarChart/LineChart/PieChart→chart`、`Stat→metrics`、`Progress→task`、`Timeline→timeline`、`Text→markdown`、`Image→image`。映射不了的自定义 surface 归入 `type: 'a2ui'`（可新增一个标准块类型，白名单里记为 `a2ui`）。每次 `a2ui` 工具调用 = 一个服务端块快照（`id` 由 turn/toolCallId 派生），存 `payload.surfaces`；从此可回放、可落库。
2. **自定义组件 → CardEnvelope**：`custom.*` 归一为 `type: 'component'`（或 `component:<componentKey>`）的块，`payload: { componentId, dataRef }`，`renderer: 'html-iframe'`。外壳、标题、状态、`StepBadge`、错误/重试全部交给 `MovoCardShell`；iframe 只画身体。`[组件操作]` 事件翻译为 `{ actionKey, values:{componentId,action,data} }` 走同一动作总线，**不再发明第二种用户消息格式**（`[组件操作]` 文本由服务端/序列化器生成，保留一次性旧格式解析兼容）。
3. **交互页 → CardEnvelope**：`open_form` 归一为 `type: 'form'`（`kind: form`）或 `component`（`kind: component`）块；`itinerary-plan` / `config-drawer` / `outline-plan` 这些“带专属渲染器的交互页”就是带特权渲染器的标准块（现状已如此）。`formBridge` 作为表单体保留，提交格式统一成 `[块提交]`。

旧直通指令（`job`→`task`/`stages`，`artifact`→`artifact`，`ArtifactList`/`CodeTaskChangeCard` → `deliverables`/`artifact`、`change-set`）同样只做适配，不删除历史消息的渲染能力。

### 5.3 一个消息采集器（替代 4 份循环）
`collectMessageCards(store.state, message)`：按执行态 `order` 一次遍历，对每个完成的 tool item 产出 `CardEnvelope[]`（含 `payload.uiBlocks[]`、`a2ui` 工具调用、custom 指令、`open_form`、`job`、`artifact`）；由 message 上的 `uiOrder[]`（服务端投影）决定顺序；同一个逻辑资源（同一 artifactId / 同一 blockId / 同一 a2ui toolCallId）去重。`AssistantMessageBody` 只剩**一个** `<MessageCardStream :cards>`。

### 5.4 一个壳 `MovoCardShell`（由 BlockShell 升级）
- 平台拥有：边框/圆角/内边距/宽度/标题回退链/副标题/icon/`BlockStateBadge`/footer、`run` 步骤徽标、折叠开关（由 `type` 决定是否可折叠）。
- body 由 `renderer` 决定：`movo-blocks`（现有 50 类）、`a2ui-surface`（A2UI 树）、`html-iframe`（自定义组件）、`schema-form`（交互页表单）。
- 设计值以 `BlockShell` 为基准：`radius: var(--mv-radius)=12px`、`padding: 14px 16px`、`border: 1px solid var(--m-border)`、`background: var(--m-bg)`、`width: 100%`、标题 `14px/700`、副标题 `12.5px` muted、卡片间距 `8px 0`。`a2ui.css` 的 16px 圆角/18px 内边距与 `CustomComponentCard` 的 640px/14px 都要收拢到这一处。
- token：所有卡片只用 `--m-*`（已桥接到 `--mv-*`），禁止新字面量；暗色由主题层统一处理（后续补 `html.theme-dark` 的 `--mv-*` 值）。

### 5.5 一个状态机 / 一个动作总线
- `state` 只来自服务端块；A2UI 的 `done`、自定义组件的 `loading/ready/error/mounted` 一律折叠成 `BlockState`（本地加载态只作为壳内 loading，不算卡片状态）。
- 所有按钮/表单提交 = `CardAction { key, kind, … }` → `dispatchBlockAction` → `submitCardAction`。`kind` 白名单在现有 7 个基础上加 `component_event`（payload 为经过桥校验的 `{action,data}`）；`actionKey` 必须是该卡 `actions[]` 里声明过的。
- 发回用户消息的唯一序列化：`[块提交] {blockId, actionKey, values}`。保留对 `[A2UI action]` / `[组件操作]` / 交互页旧回执的**读取兼容**（parser 层），但新产出一律 `[块提交]`。
- 服务端 `blocks.py` 与前端 `actions.ts` 的白名单、`specs.ts` 与后端 `BLOCK_TYPES` 各保留一份但需有同步测试（当前 doc 48 vs code 50 已漂移）。

### 5.6 白名单 / 目录 / 业务包
- `uiBlocks` 从“类型名列表”升级为“块 + 渲染器能力”：`["task","config-drawer","itinerary-plan","a2ui","component:poster-result"]`；`gate.blockType` 不变。
- 新增一个统一目录 `uiCapabilities.ts`（或后端 `/api/ui/capabilities`）：列出 50 个标准块 + A2UI 18 个可用组件 + 已注册业务组件/交互页，带 `family/renderer/protocol/inputs`。后台业务 Agent 配置页的 UI 白名单、AI 生成 UI 的提示词、文档都从这一份目录读。
- 平台 → 业务 Agent 的装配词汇：`stage = { baseAgent, tools, uiBlocks, gate, instructions }`（已有） + `uiKit`（主题 token + 默认文案 + 推荐块组合 + 组件绑定）。

---

## 6. 落地顺序（每步都可独立验收）

### P0 — 零风险、立刻做（2026-12-29 第二轮后状态：✅ 已做 / 🟡 部分 / ❌ 未做）
1. ✅ `apps/user-web/src/styles/theme/card-tokens.css`：把 24 个 `--m-*` 变量一次性桥接到 `--mv-*`（`main.ts` 在 `tokens.css` 之后引入）。修复“全部 `--m-*` 未定义、同一 token 4 种兜底色”的问题，使主题包能到达标准块。
2. ✅ 对齐外形：已抽 `MovoCardShell`，`BlockShell`/`A2uiSurface`/`CustomComponentCard`/`InteractionInlineCard` 全部换壳；几何见 §10.1。
3. ✅ 截图对照：真实会话截图（A2UI / 自定义组件 / 标准块 / 交互页），见 §10.6；实测 radius 12、padding 14/16、宽 721。

### P1 — 协议归一（真正的“统一解析规则”）
4. ✅ 新增 `blocks/collect.ts`（`collectMessageCards`）与 `.movo-card-stream`；`AssistantMessageBody` 只剩一个 collector，A2UI/自定义组件/交互页/artifact 与标准块按 `state.order` 交错（§10.2）。没有单独抽 `MessageCardStream.vue` 文件，流在 `AssistantMessageBody.vue` 里。
5. ❌ `a2ui` 工具结果落块未做：仍是执行态投影，无 `type:'a2ui'` 块、无快照/轮询（见 todo 清单 #2）。
6. 🟡 只做了 `payload.uiBlocks[]` 并入同一个 collector；`custom.*`/`open_form`/`job` 未转成块（见 todo #5）。
7. ✅ 统一状态徽标：A2UI=`done`、组件 `running/failed/done`、交互页 `pending/expired/cancelled`；`StepBadge` 由壳统一渲染。

### P2 — 动作/白名单/目录统一
8. ❌ 动作未统一：`[A2UI action]` / `[组件操作]` 发送路径仍在，无 `component_event`（见 todo #1）。
9. 🟡 `uiBlocks` 已支持 `a2ui` 与 `component:<key>`、编译校验与 prompt 已覆盖；**`gate`/`guard` 还不能等它们的 `submitted`**（见 todo #4）。
10. 🟡 `uiCapabilities` 目录已有（catalog 200）；**配置页选择器未接**，`EXTRA_TOOL_NAMES` 仍只有 6 个（见 todo #7/#8）。
11. 🟡 A2UI 支持清单已写进 `ui_capabilities.py`；`business-agent-block-protocol.md:26` 的 48→50 仍未改。

### P3 — WorkBuddy 式的“快速装配”
12. 🟡 `uiKit` 已入 manifest 并编译；**运行时没消费**，`preset:` 组合预设未实现（见 todo #12）。
13. 🟡 `clone` API 已上线（curl 200）；后台没有克隆按钮/模板市场，模板→改→启用的 UI 路径未做（见 todo #13）。

---

## 7. WorkBuddy 参考：它做对了什么、MOVO 该借什么

> 来源：WorkBuddy 开放平台官方文档（https://open.workbuddy.cn/docs/expert 、https://open.workbuddy.cn/docs/skill ，2026-12-29 读取）。公开文档讲得最清楚的是“打包/注册/装配”模型；**我没有在公开文档里找到它对外公布的“业务卡片 UI 协议”**，所以下面只借它可验证的部分，不臆造它的渲染实现。

### 7.1 WorkBuddy 的可验证模型
- **一个专家 = 一个目录包**：`my-expert/.codebuddy-plugin/plugin.json` + `agents/<name>.md` + `skills/<name>/SKILL.md`（+ `references/ scripts/ templates/`）+ `avatars/`。`plugin.json` 声明 `name/version/description/author/agents[]/expertType(agent|team)/agentName/skills[]/displayName/profession/displayDescription/prompts[]`。
- **专家团 = 一个清单里的团队**：`expertType: "team"` + `teamInfo: { leadAgent, memberAgents[] }`。
- **能力依赖是声明式的**：`dependencies.mcpServers` / `dependencies.connectors`（或 `.mcp.json`）；连接器有独立目录规范（MCP 或 CLI 两种接入方案，`connector-meta.json`）。
- **技能是带资产的 Markdown 包**：`SKILL.md` 定义，`references/` 放 API 规范与示例，`scripts/` 放可执行脚本，`templates/` 放模板。
- **安装/市场**：专家、技能、连接器在客户端有市场，点击安装/召唤即用。

### 7.2 MOVO 已有 ↔ WorkBuddy 缺的
| WorkBuddy | MOVO 现状 | 差距 |
|---|---|---|
| plugin.json (manifest) | business_pack JSON（stages/subAgents/tools/uiBlocks/gate） | 有装配，但缺“一个一眼可读的产品包”：没有 displayName/avatar/示例问题/prompts、没有 UI Kit、没有“安装/克隆 → 可用”的一键路径 |
| agents/*.md + skills/* | base agents + instructions + skills（已有） | 已有，需统一到同一个 manifest 引用 |
| expertType: team + teamInfo | subAgents + `call_business_agent` + stages | 有编排但不在 UI 记录里展示团队；`call_business_agent` 甚至不在工具下拉里 |
| dependencies.connectors/mcpServers | toolAllowlist + MCP 连接器 | 连接器没有“业务包依赖声明 → 配置检查 → 缺什么” |
| 市场/安装 | 业务包版本、发布、回滚 | 有版本无“模板市场/克隆” |
| 组件化 / 快速组装 | 标准块 50 类 + 阶段 uiBlocks 白名单 + gate | 装配单位只到“块类型名”，未到“带主题的 UI 组合”；A2UI/组件/交互页不在白名单 |

### 7.3 该借的三件事（按价值排序）
1. **Manifest 即产品**：给每个业务 Agent/业务包加 `displayName/profession/displayDescription/examplePrompts/avatar`，与 `stages/skills/tools/uiBlocks` 放同一个包；后台“克隆模板 → 改 manifest → 启用”就能得到一个业务 Agent。
2. **UI Kit 是 manifest 的一等字段**：`uiKit: { tokens: 'acme'|{…}, blocks: { default: ['task','form'], stages: … }, components: ['poster-result'], copy: … }`。编排器把 `uiBlocks` + `uiKit` 编译进 profile；AI 只能从这份白名单里选卡。这样“组件化能力快速组装”才是产品化的，而不是在指令里手写。
3. **声明式依赖 + 预检**：把 MCP/CLI 连接器、模型账号、知识库引用写成 `requires[]`；业务包启用前做 `check`，缺什么直接在后台标出来。

**不该照搬的**：WorkBuddy 的运行时/协议（Google A2UI 插件是 DSH 的，不是 WorkBuddy 的）；MOVO 已经有更强的块协议（服务端状态、版本、gate），不必退回“纯前端生成 HTML”。只借打包与装配的心智，不借它的运行时。

---

## 8. 本次改了什么 / 没改什么

- 已改：`apps/user-web/src/styles/theme/card-tokens.css`（新增）+ `apps/user-web/src/main.ts` 一行 import。把 24 个此前未定义的 `--m-*` 变量桥接到 `--mv-*`；不改任何布局/结构/逻辑。
- 未改（待评审后做）：A2UI / 自定义组件的壳与外形；消息采集器；块信封扩展；动作格式；`uiBlocks` 白名单。这些属于 P1/P2，需先定 §5 契约。
- 为什么先只做 token 桥：工作区有其他会话在并行改 `AssistantMessageBody.vue` / `ChatBlocks.vue` / `types.ts` / `movoUiBlocks.ts`（01:05 仍在写）；跨 5 个文件的协议重构此时落地会与在途改动冲突。token 文件是纯新增，无冲突面。

## 9. 证据索引（代码位置）

| 主题 | 文件:行 |
|---|---|
| 多出口模板顺序 | `apps/user-web/src/components/chat/AssistantMessageBody.vue:166-275`（A2uiBlock 180、JobCards 186、ChatBlocks 188、ArtifactCard 196、inline 211、custom 224、CodeTask 238、ArtifactList 248） |
| 50 个块规格 | `apps/user-web/src/blocks/specs.ts:39`（`BLOCK_SPECS`） |
| 块协议客户端 | `apps/user-web/src/api/movoUiBlocks.ts`（fetch 93、submit 112、list 141） |
| 块→消息指令 | `apps/user-web/src/components/blocks/ChatBlocks.vue:87-127`（directives 扫描）、`:139-148`（liveBlocks） |
| 块壳 | `apps/user-web/src/components/blocks/BlockShell.vue:64-127` |
| 旧指令解析 | `apps/user-web/src/components/interaction/movoUi.ts:54`（KNOWN_UI_TYPES）、`:144`（readUiDirective） |
| A2UI 提取 | `apps/user-web/src/components/a2ui/extract.ts:1-13`（来源）、`extractA2uiPayloads` |
| A2UI token / 暗色 | `apps/user-web/src/components/a2ui/a2ui.css:12-76` |
| A2UI 表面几何 | `apps/user-web/src/components/a2ui/a2ui.css:93-107`、`A2uiSurface.vue` |
| A2UI 动作消息 | `apps/user-web/src/components/a2ui/A2uiNode.vue:278` |
| A2UI 已支持组件分支 | `apps/user-web/src/components/a2ui/A2uiNode.vue`（`type === '…'` 分支共 18 个） |
| 自定义组件渲染/样式/桥 | `apps/user-web/src/components/component/CustomComponentCard.vue:246-387`、`componentBridge.ts`、`README.md` |
| 交互页内联卡 | `apps/user-web/src/components/interaction/InteractionInlineCard.vue:481-530` |
| 交互页 kind | `services/admin-api/app/api/routes/business_agent_ai.py:851-853`（form/component）、`business_packs/compiler.py:51-62` |
| 业务包 stage uiBlocks 白名单 | `services/admin-api/app/business_packs/compiler.py`（composed 子集校验）、`.../packs/travel-roadbook.json` `stages[].uiBlocks` |
| 主题 token | `apps/user-web/src/styles/theme/tokens.css:21-55`、`docs` 注释 L12-14 说明暗色不应用这些变量 |
| 文档漂移 | `docs/business-agent-block-protocol.md:26`（写 48，代码 50） |

---

## 10. 第二轮实施记录（2026-12-29 02:0x）

评审后按 §6 顺序做了 P0-2、P1、P2（部分）与 P3（WorkBuddy 式 manifest）。以下是**已落地**的改动与**仍未做**的缺口。

### 10.1 统一壳 MovoCardShell（P0-2 / P1-7）

新增 `apps/user-web/src/components/blocks/MovoCardShell.vue`：平台唯一卡片壳。

- 几何：`radius 12`、`padding 14px 16px`、`100%` 宽、`border 1px solid var(--m-border)`、`background var(--m-bg)`、标题 14/700、副标题 12.5 muted、`margin 8px 0`；flat 变体 8px 圆角。
- 拥有：标题回退（调用方给最终标题）、icon、副标题、`BlockStateBadge`、`StepBadge`（`:run`）、`:collapsible` + `data-movo-card-toggle` 折叠、header-meta 插槽、footer 插槽。
- 改用它的渲染器：
  - `BlockShell.vue` 变成 30 行的薄封装（`.movo-block` 类与 `data-block-*` 属性保留；`ActionBlocks.vue` 弹窗隐藏头部的 deep 选择器已同时覆盖 `.movo-card__head`）。
  - `A2uiSurface.vue`：删掉自带头部 / A2UI 徽章 / 16px 圆角；标题 `payload.title || 'A2UI 视图'`，state=`done`，compact → flat。
  - `CustomComponentCard.vue`：去掉 640px 宽 / 14px 圆角 / 灰头 / 自带折叠；state 映射 `loading→running`、`error→failed`、否则 `done`；body 只剩 loading/error/iframe/notice；仍保留 `data-component-*` 属性。
  - `InteractionInlineCard.vue`：pending 用壳 + state=`pending`；加载中用 `running`；终态用 `expired/cancelled`；剩余时间/取消按钮/notice 移到 body 工具栏。
  - `a2ui.css`：删掉表面自带的 padding/border/background/圆角，仅保留 `--a2-*` token 别名与 surface 内部布局（`.a2ui-scope` 仍在根上，token 仍生效）。
- 状态徽标由此覆盖三类卡：标准块（原样）、A2UI（done）、自定义组件（动态）、交互页（pending/expired/cancelled）；`StepBadge` 由壳统一渲染。
- **容器宽度**：`ChatWindow.vue` 的 assistant 气泡加了 `w-full`（仍是 `max-w-[85%]`）。之前气泡是 shrink-to-fit：只有一段短文字的 A2UI 回复会把整列压到 ~503px，而带块的回复是 721px；现在所有 assistant 消息的卡片列恒为 721px（1500px 视口实测）。

### 10.2 一个消息采集器 + 一个有顺序的卡片流（P1-4）

新增 `apps/user-web/src/blocks/collect.ts`（**纯函数**，无 Vue import，可 node 单测）：

```ts
collectMessageCards(state) -> MessageCard[]
// source: 'block' | 'a2ui' | 'component' | 'interaction' | 'artifact'
```

- 一次遍历 `state.order`，只认 `kind==='tool' && status==='completed'`——四个旧扫描器里 A2UI 不检查 kind/status 的差异被收回。
- block：`payload.ui.type==='block'` + `payload.uiBlocks[]` extras（按出现顺序，blockId 去重）。
- a2ui：对同一 tool item 调 `extractA2uiFromToolPayload`，key 去重，和别的卡同一位置。
- component：`custom.*` + componentId，按 `componentId:dataRef|itemId` 去重（不变）。
- interaction：`open_form` + interactionId，按 interactionId 去重（不变）。
- artifact：保持“同 artifactId 取最高 version，位置/key 留在首次出现处，run 取最新非空”（不变）。
- 提供 `collectBlockRefs(state)` 给 `ChatBlocks` 取代它自己的 directives 扫描。

`AssistantMessageBody.vue` 现在只剩一个 `cards` computed 与一个 `.movo-card-stream` 容器：

- `JobCards` 后接 `<div class="movo-card-stream" data-movo-card-stream>`；`ChatBlocks` 拿 `:item-order="blockOrder"`；`A2uiSurface / ArtifactCard / InteractionInlineCard / CustomComponentCard` 逐卡 `:style="{ order: card.order }"`。
- `ChatBlocks.vue`：新增 `itemOrder?: Record<string, number>` 与 `live?: boolean` props；有 itemOrder 时根加 `.movo-blocks--ordered { display: contents; }`，每个 `.movo-blocks__item` 内联 `order`。这样标准块与 A2UI/自定义组件按 `state.order` 的位置交错，而不是“A2UI 永远在前、块永远在后”。没有 itemOrder 的旧用法保持原样。
- `A2uiBlock.vue` 不再被 AssistantMessageBody 使用（保留文件，注意别误用）；`A2uiSurface.vue` 直接渲染。

### 10.3 统一能力目录（P2-10 的目录部分）

- 新增 `services/admin-api/app/business_packs/ui_capabilities.py`：`ui_capabilities()` 返回
  - `protocols`：block / a2ui / component / interaction / artifact 五条来源的 renderer、持久化、状态、动作文本、capabilityToken；
  - `standardBlocks`（50，来自 `STANDARD_BLOCKS`）；
  - `a2ui.rendered`（18）、`a2ui.unsupported`（20）、`a2ui.semanticMap`（Table→table、BarChart→chart、Stat→metrics、Progress→task…）；
  - `capabilityTokens` 与 `rules`。
- `GET /api/business-packs/catalog` 新增 `uiCapabilities` 字段（原有字段不变）。
- admin-web `BusinessPackCatalog` 类型加上 `uiCapabilities?: Record<string, unknown>`（暂未在配置页渲染选择器）。

### 10.4 uiBlocks 词汇扩展 + WorkBuddy 式 manifest（P2-9 / P3）

- `business_packs.models`：
  - 新 token：`UiBlockToken` 允许 `a2ui` 与 `component:<key>`（`is_ui_capability_token()`）；`BaseAgentSpec.uiBlocks` 与 `PackStage.uiBlocks` 均可写；`gate.blockType` 仍必须是标准块。
  - 新 `PackPresentation`：`displayName / profession / displayDescription / avatar / examplePrompts`（对应 WorkBuddy plugin.json 的展示字段）。
  - 新 `PackUiKit`：`name / theme / blocks / components / copy`（**UI Kit 是 manifest 一等字段**）。
- `compiler.py`：
  - `uiKit.blocks` 必须是标准块且出现在某阶段 uiBlocks 并集里，否则报错；`uiKit.components` 必须已在 `uiComponents` 里。
  - `stage.uiBlocks` 的 `a2ui` 若该阶段 tools 没 `a2ui` → warning；`component:<key>` 必须在组件库且同时在 `uiComponents` 里，否则 error。
  - 编译产物：`agent.entry.uiKit`、`agent.entry.presentation`、`runtimePack.uiKit/presentation`、`ui.uiKit/presentation/capabilities`；`ui.standardBlocks` 只统计标准块。
  - `pack_summary` 带 `displayName/profession/displayDescription/avatar/examplePrompts/uiKit`。
  - 三个内置 pack 都补了 `presentation` 与 `uiKit`（poster-kit / research-brief-kit / roadbook-kit）。
- 新端点 `POST /api/business-packs/packs/{pack_id}/clone`（`PackCloneRequest{id,name,agentKey,agentName,version}`）：返回改好身份的新 manifest（不落库），随后走既有 `POST /apply-draft` 生成草稿——WorkBuddy “克隆模板 → 改 manifest → 启用”。
- admin-web：`BusinessPackSpec/BusinessPackSummary` 类型补齐 `presentation/uiKit`；业务包列表卡片标题用 `displayName`、描述前加 `profession ·`。

### 10.5 仍未做（不要当成已实现）

- **动作格式没有统一**：A2UI `[A2UI action]`、自定义组件 `[组件操作]`、标准块 `[块提交]` 三条发送路径仍在；`component_event` kind、`[块提交]` 服务端校验、旧文本解析兼容都未做。
- **A2UI / 自定义组件仍未落服务端块表**：没有 `type:'a2ui'|'component'` 标准块、没有快照持久化/轮询/version；刷新回放仍依赖执行态投影。A2UI 的语义映射（Table→table 等）只登记在目录，渲染上仍用 A2UI 表面 body。
- **gate / runtime guard 不认新词汇**：`uiBlocks` 可以声明 `a2ui`/`component:<key>` 并通过编译/进 prompt，但 `guard.py` 只校验 `ui_block` 的 blockType；`a2ui` 或组件事件不能作为 gate 的提交条件。component token 只是声明，未接 guard 拦截。
- **配置页选择器未接** `uiCapabilities`：base-agent / pack 编辑器的 UI 下拉仍只列标准块（新 token 需手改 JSON）。
- **旧出口未收编**：`JobCards`（job）、`ArtifactList`（执行态产物）、`CodeTaskChangeCard`、Markdown 文件引用仍是各自扫描/样式；`JobCards` 未用 MovoCardShell。
- **暗色**：`--m-*` 桥接后仍只有浅色值（§5.4 的后续项未做）。
- `docs/business-agent-block-protocol.md` 的 48→50 文案漂移未改。
- ~~截图对照尚未补~~ → 已补，见 §10.6。

> 完整未完成清单（含影响、验收方式、建议顺序）见 `docs/conversation-ui-unification-todo.md`。

### 10.6 真实会话截图（2026-12-29，部署到本地 overlay 后）

脚本在 `D:/movo-poc/poc/ui-audit-20261228/`（unify-cdp.mjs / unify-shots.mjs / unify-shots2.mjs / unify-reshot-a2ui.mjs / unify-measure-a2ui.mjs），无头 Chrome 设 auth_token 后搜索并打开真实历史会话：

| 能力 | 会话（搜索词） | 实测 | 截图 |
|---|---|---|---|
| A2UI | 「星河笔记」柱状图会话 | radius 12px；padding 14px 16px；宽 721px；state=done，徽标「已完成」；title「2026 上半年月收入」 | `poc/ui-audit-20261228/unify-a2ui-session.png` |
| 自定义组件 | 「泡温泉和吃美食」→ `trip-options` 出行方案比选 | radius 12px；padding 14px 16px；宽 721px；state mounted；徽标「已完成」；第 3/4 步·比选方案；折叠按钮；iframe 高 362px | `.../unify-component-session.png` |
| 标准块 | 「帮我生成一个路书」→ config-drawer 路书配置 | radius 12px；padding 14px 16px；宽 721px；徽标「已提交」 | `.../unify-block-session.png` |

截图是真实部署（user-web/admin-web/admin-api 新 overlay 镜像 + compose recreate）后由无头 Chrome 打开真实会话页面捕获；metrics JSON 在 `unify-*-metrics.json`。

### 10.7 本次验证

| 项 | 命令 | 结果 |
|---|---|---|
| collector 单测 | `esbuild tests/message-cards.test.ts ... && node ...` | 5 passed（三轨顺序/去重/未完成过滤/artifact 最高版本/空态） |
| blocks-core | `tests/blocks-core.test.ts` | 15 passed |
| assistant-visual-blocks | `tests/assistant-visual-blocks.test.ts` | 通过 |
| block-submission | `tests/block-submission.test.ts` | **1 failed：describeBlockSubmission: config-drawer…**（本轮未改 `blockSubmission.ts`；该文件有其他会话在途改动，属既有失败，待其修复后复跑） |
| vue-tsc | `vue-tsc --noEmit` | 仅 4 条既有错误（CapabilityLauncher.vue locale 比较）；修改文件 0 错误 |
| user-web build | `vite build --mode production` | ✓ built（20.67s） |
| admin-web build | `vite build` | ✓ built（12.62s） |
| admin-api 语法 | `python -m py_compile`（5 文件） | 0 |
| 编译器功能检查 | 容器内 `compile_pack` 三个内置包 + 注入 uiKit/a2ui/component token 的正反例 | 全部通过；非法 uiKit block 被拒绝 |

---

## 11. 第三轮实施记录（2026-12-29 上午）：动作统一 + A2UI/组件落块 + gate + 配置入口

> 这一轮做完了 §10.5 的前四项与部分 WorkBuddy 运行时消费。验证都是本地单测/编译/构建，**没有**重新构建 Docker 镜像，也没有浏览器 E2E（本机 Docker Desktop 当时未运行）。

### 11.1 动作统一（P2-8）

- `BlockActionKind`（`apps/user-web/src/blocks/types.ts`）与 chat-api `BLOCK_ACTION_KINDS` 新增 `component_event`；`blocks/validate.ts` 白名单同步。
- A2UI：`A2uiNode.vue` 的 `action.event` 按钮不再拼 `[A2UI action] ...` 文本，而是 emit 结构化 `A2uiActionEvent { actionKey, values: {surfaceId, sourceComponentId, timestamp, context, userMessage?}, prompt }`（`components/a2ui/action.ts`）。
  - 新路径（已落块的 a2ui）：`A2uiBlockBody.vue` 收到事件 → `BlockSubmit { actionKey, values, prompt }` → `ChatBlocks.submitBlock` → `POST /api/movo-ui/blocks/{id}/actions` → 成功后发送 `[块提交] {blockId, actionKey, values}`。
  - 历史卡片（执行态里没有块）：`A2uiSurface.vue` 把同一个结构化事件用 `legacyA2uiActionText()` 转回旧 `[A2UI action]` 文本发送，仅作兼容。
- 自定义组件：`ComponentBody.vue`（从 `CustomComponentCard` 抽出的 iframe + bridge 逻辑）校验 `movo:component-action` 后 emit `{ actionKey, values: {componentId, action, data}, text }`；`ComponentBlockBody.vue` 走 `BlockSubmit` → 同一 POST → `[块提交]`。历史 `custom.*` 指令（无 blockId）由 `CustomComponentCard.vue` 包装层继续发 `[组件操作]` 旧文本。
- `ChatBlocks.submitBlock`：只要 `payload.values !== undefined`，即使没有自然语言 prompt 也发送 `[块提交] ...`（以前 `next` 为空就什么都不发，事件类卡片无法回传）。
- chat-api 解析层：新增 `app/movo_ui/card_actions.py`：
  - `parse_block_submission()` / `parse_legacy_component_action()` / `parse_legacy_a2ui_action()` / `parse_card_action()` 把三种文本归一成 `{blockId, actionKey, values, source, legacy}`；
  - `resolve_block_id()`：`[块提交]` 直接用 blockId；旧 `[组件操作]` 按 `type:component + payload.componentId` 找块；旧 `[A2UI action]` 按 `type:a2ui + values.surfaceId` 找块；
  - `business_agents._continuation_agent()` 改用该解析器，`CONTINUATION_MARKERS` 加入 `[组件操作]`/`[A2UI action]`；`_block_id_from_text()` 委托 `block_id_from_text()`。

### 11.2 A2UI / 自定义组件落服务端块表（P1-5 / P1-6）

- 标准块从 50 → **52**：`content` 族新增 `a2ui`（A2UI 界面）与 `component`（业务组件），前后端 `BLOCK_SPECS` 镜像同步；`examples.ts` 与 admin `BLOCK_GUIDES` 补齐；`base_agents._BASELINE_BLOCKS` 加入两者（所有基础 Agent 可声明）。
- chat-api `app/movo_ui/a2ui_blocks.py`：
  - Python 版 `fold_a2ui_messages()`（createSurface / updateComponents / updateDataModel / deleteSurface，含 JSON Pointer 写入）；
  - `extract_a2ui_payload()` 从 a2ui 工具结果的 `args.messages`（或 `result...presentationMeta.messages`）折叠 surfaces；
  - `persist_a2ui_block(ctx, tool_payload)`：`id = a2ui_<toolCallId>`，`type: a2ui`，`family: content`，`state: pending`（有 `action.event` 按钮）或 `done`，`payload: {surfaces, presentation, warnings, source, toolName, toolCallId}`，`meta.title`；
  - `persist_component_block(ctx, directive, public)`：`id = comp_<componentId>_<hash>`，`type: component`，`payload: {componentId, dataRef, title, run}`，`state: pending`。
- 接线：`turn_runner._tool_ui_directive()` 对成功的 `a2ui` 工具调用持久化块并返回 `{type:'block', blockId, blockType:'a2ui'}`；`movo_ui.service.handle_custom_directive()` 对有 `componentId` 的 `custom.*` 指令持久化 `component` 块并把 `blockId/blockType/state/seq/version` 附到 public directive。
- 前端 collector：`custom.*` 指令带 `blockId` 时走 block 卡（不再渲染旧 component 卡）；`payload.ui.type==='block' && blockType==='a2ui'` 时跳过执行态 A2UI 折叠，块是唯一来源；历史消息无块仍走旧路径。
- 渲染：`BlockRenderer` 新增 `a2ui → A2uiBlockBody`、`component → ComponentBlockBody`，两者都用 `MovoCardShell`（标题/状态徽标/步骤徽标/折叠）+ body；`BlockRenderer` 透传 `sessionId/authToken`。
- `submit_action()` 扩展：`EVENT_BLOCK_TYPES = {a2ui, component}` 可以提交（不受 interaction family 限制）；`pending/done/submitted` 均可接收；a2ui/component 加入 `RESUBMITTABLE_BLOCK_TYPES`（重复事件覆盖 response）；component 校验 `values.componentId` 必须等于块 `payload.componentId`（`component_mismatch`）；a2ui 若给 `surfaceId` 必须属于该块 surfaces（`surface_mismatch`）；CAS 过滤使用块自身 family（原来是写死 interaction）。
- 删除不再使用的 `A2uiBlock.vue`（`A2uiSurface.vue` 仍服务历史消息）。
- 尚未做：A2UI 语义映射（Table→table 等）仍未执行，渲染仍是 A2UI 表面 body。

### 11.3 gate / runtime guard（P2-9）

- `admin-api`：`is_ui_capability_token()` 现在只认 `component:<key>`；`a2ui`/`component` 是标准块 token，`gate.blockType` 可写 `a2ui` / `component`（编译通过并进入 `ui.gates`）；`stage.uiBlocks` 允许 `preset:<name>`。
- `chat-api/business_pack_runtime/guard.py`：`enforce_capability()` 对 `a2ui` 工具调用检查当前阶段 `uiBlocks` 是否包含 `a2ui`，否则返回 `business_pack_ui_blocked`。
- gate 匹配复用既有 `_gate_match()`：`block.type == gate.blockType` 且 `response.actionKey` 命中 → 对持久化后的 `a2ui`/`component` 块自然生效。`component:<key>` 仍只做声明/编译校验，未在 guard 里按 key 拦截（directive 里的 componentId 与 pack 的 component key 的映射还没落运行时）。

### 11.4 配置入口（P2-10 / #8）

- `BusinessPackEditor.vue` 的块下拉 = 标准块（现含 a2ui/component，来自 `catalog.standardBlocks`）+ `component:<key>`（来自 `uiComponents`，未绑定到 `pack.uiComponents` 的置灰并提示）；`disallowedBlocks` 不把 capability token 当成基础 Agent 未开放。
- gate 的 blockType 下拉排除 `component:<key>`；`a2ui`/`component` 的默认 actionKeys 为空（任意事件可推进，可手填收窄）。
- 编辑器显示 `uiKit` 摘要（name / theme / 块数 / 组件数 / 文案数）。
- `EXTRA_TOOL_NAMES` 补 `a2ui` 与 `call_business_agent`。

### 11.5 WorkBuddy 式装配的运行时消费（P3-12 / #13 / #14）

- `compile_pack` 的 prompt 新增 `## UI Kit（本流程的界面配方）`：name / theme（只由主题层应用）/ 推荐块组合 / 绑定组件 / `copy` 默认文案；统一交互规范新增 A2UI 与 component 事件的 `[块提交]` values 说明。
- `uiKit.theme` 编译为 `agent.themeId`（新建 Agent 时生效；`_merge_with_existing` 对已存在 Agent 会 pop 掉 themeId，保留运营手工选的主题）。
- `preset:<name>` 展开：`ui_capabilities.UI_PRESETS` 定义 `travel-plan / poster-design / research-brief / a2ui-insight / component-handoff`；`compiler._expand_ui_tokens()` 在阶段校验前展开，未知 preset 报错；catalog 的 `uiCapabilities.presets` 暴露。
- 后台克隆入口：`api/business-packs.ts` 新增 `cloneBusinessPack()`；工作台头部新增「克隆模板」按钮 + 模态框（新 id / 名称 / agentKey / agentName / 版本）→ 调 clone 端点 → 作为本地未保存 manifest 载入编辑器并立即编译 → 用户编辑后走既有「应用草稿 / 应用并发布」。克隆在 apply 前不落库。
- 仍未做：连接器/依赖预检（`requires[]`）、模板市场、`avatar/examplePrompts` 在对话启动页的渲染。

### 11.6 视觉收尾

- `card-tokens.css` 新增 `html.theme-dark` 整组 `--m-*`（对齐 a2ui 暗色：bg #1e293b、text #e2e8f0、brand #60a5fa…）。
- `ArtifactCard.vue`、`JobCards.vue` 改用 `MovoCardShell`（标题/状态徽标/步骤徽标由壳渲染，旧 `data-artifact-*` / `data-job-*` 属性保留）。
- 未收编：`ArtifactList`、`CodeTaskChangeCard`（自带暗色）、Markdown 文件引用、`InteractionDrawer*`。
- 暗色只做了 token 层，没有真实截图（需要重新部署 + 浏览器）。

### 11.7 本轮验证

| 项 | 结果 |
|---|---|
| user-web `vue-tsc --noEmit` | 0 错误（上一轮的 4 条 CapabilityLauncher 错误本轮已不在） |
| admin-web `vue-tsc --noEmit` | 0 错误 |
| user-web `vite build` | ✓ built in 20.07s |
| admin-web `vite build` | ✓ built in 12.20s |
| `tests/message-cards.test.ts` | 5 passed |
| `tests/blocks-core.test.ts` | 15 passed（断言更新为 52 类） |
| `tests/block-examples.test.ts` | PASS，1623 assertions / 52 types / 214 type×state |
| `tests/block-submission.test.ts` | 仍 1 failed（`config-drawer` 回执格式，既有，本轮未改 `blockSubmission.ts`） |
| chat-api `tests/test_blocks_unit.py` + `test_card_actions_unit.py` + `test_card_events_unit.py` | 41 passed, 64 subtests（本地 Python 3.12 + 临时安装 pymongo/motor/fastapi/httpx/pytest） |
| admin `compile_pack` 三个内置包 | OK（themeId=default、prompt 含 UI Kit 与统一 [块提交] 说明） |
| admin 编译器正反例 | `gate.blockType='a2ui'` 通过；未知 gate block / 未知 preset 被拒；`preset:a2ui-insight` 展开为 `a2ui, markdown` |
| admin-api `tests/test_business_packs.py`（本地） | 5 failed / 9 passed：失败均为环境/既有（1.1.0 vs 1.0.0、测试未提供 web-scout 子 Agent、fake DB 无 ui_components 集合），非本轮改动引入 |
| Docker 镜像 / 浏览器 E2E | 未做（Docker Desktop 未运行）；第四轮已补，见 §12 |

## 12. 第四轮：Docker 重建 + 真实会话 E2E（2026-12-29 10:05–10:45）

> 证据目录（本机，不入库）：`D:/movo-poc/poc/ui-audit-20261228/e2e-round4/`（截图、`*-results.json`、`*-turn*.json`）。脚本在 `poc/ui-audit-20261228/e2e-*.mjs`。

### 12.1 部署（本地 overlay）

- 启动 Docker Desktop（栈自动起来，15 容器 healthy）。
- `deploy/local-overlay/build.ps1 -Services chat-api,admin-api -NodePath <DSH node> -PnpmPath <DSH pnpm.cjs>`（`-File` 传数组会拆成逗号串而报 ValidateSet，需用 `-ExecutionPolicy Bypass -Command "& build.ps1 -Services chat-api,admin-api …"`）。产出镜像：chat-api `24c1e477e84a`、admin-api `99e1ce6883d1`、user-web `b87b50ea0fe1`、admin-web `1d4fbdebd14b`（均为 `:local`）。
- `docker compose up -d` 之后必须 `docker exec movo-gateway-1 nginx -s reload`（否则 gateway 缓存旧 chat-api IP → 502 HTML）。
- 宿主机业务依赖不在 compose 里：`scripts/business-deps/deps.ps1 start`（poster 17893 / trip 17894 / bid 17895 / web-infra 17896）。未启动时 trip 工具报 `All connection attempts failed`。
- **发现并修复 bug**：`a2ui` 工具成功但从不落块。原因：`DshTurnRunner._tool_ui_directive` 在 `not explicit_present` 分支里对 `binding_ui is None` 直接 `return None`（A2UI agent 没有 uiBindings），走不到后面的 `persist_a2ui_block`。修复：`if not explicit_present and not is_a2ui_tool:`，A2UI 直接进 ctx → `handle_tool_ui`（返回 None）→ `persist_a2ui_block`。新增回归测试 `tests/test_a2ui_directive_flow_unit.py`（2 passed，本地 Python 3.12 可直接跑）。

### 12.2 A2UI 按钮（真实会话 `6b3315f02c3e255d0b73b4c6`，agent `a2ui-demo`）

- 模型第一次调用被 A2UI 校验拒（Row 不支持 gap；updateDataModel 要 value）；第二次缺 `version:"1.0"`；在用户消息里明确「每条 message 顶层带 version」后第三次成功，落 `a2ui` 块 `a2ui_call_00_khirr3q9chnq1trg3cnm0s0y`（pending，title「1 月首周销售速览」，surface `sales-weekly-jan`，Table×1、Stat×2、Button×1）。
- 无头 Chrome（1500×1100，真实鼠标事件 `Input.dispatchMouseEvent`）点 `.a2ui-button`「确认发布这份周报」：
  - block `pending → submitted`；`response = { actionKey: "publish_weekly_report", values: { surfaceId, sourceComponentId: "confirm_btn", timestamp, context: {decision:"publish"}, userMessage: "确认发布这份周报" }, submittedAt }`。
  - 用户消息 = `确认发布这份周报\n\n[块提交] {"blockId":"a2ui_call_…","actionKey":"publish_weekly_report","values":{…}}`（无 `[A2UI action]`）。
  - Agent 续跑：新增 assistant 消息（回应 publish，提出数据是示例值/没有真实发布渠道）。
  - DOM 徽标「待处理 → 已提交」；刷新（重新进入会话）后 `data-card-state=submitted`、`[块提交]` 消息仍在。
- 截图：`a2ui-1-before-click.png`、`a2ui-2-after-click.png`、`a2ui-3-after-continue.png`、`a2ui-4-after-refresh.png`。
- 注：模型给这张卡传了 `presentation: "compact"`，所以走统一壳的 flat 变体（radius 8、padding 10/12、透明底、无边框）；`card` 变体仍是 12/14·16。

### 12.3 自定义组件 emit（真实会话 `6b3318b47495a412fa215643`，agent `group-trip-desk`）

- turn 1（`open_form`）→ interaction `itx_31e2f128c118448a`（pending，trip-form，data 已预填）；用 `POST /askai-api/api/interactions/{id}/submit` 提交（表单在 iframe 里，本轮只要求点组件 emit）；continuation.text = `[交互页提交] {…}`。
- turn 2 → `trip_propose` + `trip_options` → `component` 块 `comp_trip-options_e0810b268a2b`（pending，「出行方案比选」，payload.componentId `trip-options`，dataRef `uip_214b…`）。
- 无头 Chrome：组件 iframe 是 OOPIF（sandbox srcdoc 独立 target，`Page.getFrameTree` 看不到）→ `Target.getTargets` 找 `type:"iframe"` → `Target.attachToTarget({flatten:true})` 拿 sessionId → 在 iframe 内 `Runtime.evaluate` 取 `.choose-btn` 的 rect → 坐标 = iframe 在主页面 rect + iframe 内 rect；**注意 iframe 内 `scrollIntoView` 也会滚动外层页面，点击前要重新取 iframe rect**（第一次点偏 34px 落在按钮下方，未触发）。
- 结果：`submitted`；`response = { actionKey: "choose", values: { componentId: "trip-options", action: "choose", data: { optionId: "A" } } }`；用户消息 = `[块提交] {"blockId":"comp_trip-options_…","actionKey":"choose","values":{"componentId":"trip-options","action":"choose","data":{"optionId":"A"}}}`（无自然语言 prompt 也可提交）。
- Agent 续跑：`trip_confirm` → 出团确认书（artifact 指令卡）+ 回复；刷新后 `data-card-state=submitted`、「已提交」、`[块提交]` 结构化回执仍在。
- 截图：`component-1-before-click.png` … `component-4-after-refresh.png`。

### 12.4 暗色三类卡

- `localStorage["askai.theme-mode"]="dark"` → `html.theme-dark`。截图 `dark-1-a2ui.png`、`dark-2-component.png`、`dark-3-block.png`。
- computed（1500 宽，卡片宽 721）：
  - 标准块 `config-drawer`：bg `rgb(30,41,59)`、border `rgb(51,65,85)`、radius 12、padding `14px 16px`、color `rgb(226,232,240)`。
  - component 的 `.movo-card`：bg/border/radius/padding/color 与标准块完全一致（外层 `.movo-component-card` 无边框、透明）。
  - A2UI：flat 变体（见 12.2），bg transparent、color `rgb(226,232,240)`、radius 8、padding `10px 12px`。
- **本轮修复**：`BlockStateBadge.vue` 的 info/success/warning/danger 改为 `--m-primary-soft/-border`、`--m-success-soft/-border`、`--m-warning-*`、`--m-danger-*`；暗色下徽标从 `#047857`（几乎看不清）变为 `rgb(52,211,153)`。重建 user-web 后复截。
- **已知边界**：① 自定义 HTML 组件 iframe 内部仍是组件自带浅色主题（opaque iframe 读不到宿主 token；需要 init 协议加 theme 或组件自己适配）；② 用户侧 `[块提交]` 回执卡（`BlockSubmissionMessage` 等）未换 token，暗色下仍是白卡；③ 截图在本地 `poc/`，未入库。

### 12.5 本轮验证

| 项 | 结果 |
|---|---|
| `tests/test_a2ui_directive_flow_unit.py`（新增） | 2 passed |
| chat-api `test_card_actions_unit.py` + `test_card_events_unit.py` + `test_blocks_unit.py` | 41 passed, 64 subtests |
| user-web `vite build`（含 badge 修改） | ✓ |
| Docker 4 镜像重建 + compose up + gateway reload | 4 容器 healthy，`/` 与 `/admin/` 200 |
| A2UI 真实点击 → 提交 → `[块提交]` → Agent 续跑 → 刷新 | 全部 PASS（`a2ui-click-results.json`） |
| 组件真实点击（iframe）→ 提交 → `[块提交]` → Agent 续跑 → 刷新 | 全部 PASS（`component-click-results.json`） |
| 暗色三类卡截图 | 3 张（`dark-1/2/3`） |

### 12.6 仍未做（第四轮后）

- A2UI 语义映射（Table→table 等）仍未执行；A2UI 表单 20 个组件仍缺。
- `component:<key>` guard 拦截、旧直通指令统一 CardEnvelope、A2UI/组件 UI 的 gate 运行期实测未做。
- `BlockSubmissionMessage` 等用户回执卡未换 token（暗色仍白）；自定义 HTML 组件 iframe 内部主题无法继承。
- `requires[]` 依赖预检、模板市场、avatar/examplePrompts 启动页、`uiKit.copy` 前端消费未做。
- 既有失败：`block-submission.test.ts` 1 failed（config-drawer 回执格式，属另一会话改动）。

## 13. 多 agent 全量 UI 块审计（2026-12-29 12:00）

> 由 3 个 AgentTeams 审计员（content-auditor / flow-auditor / protocol-auditor）用 headless Chrome 对 `block-gallery.html` 逐类实测；captain 汇总并修复。原始报告：`poc/ui-block-audit-20261229/{content-action,flow,protocols}/report.md`。

### 13.1 结论

- 标准块 **52/52 PASS**：content 13 + action 6 = 19 PASS；interaction 10 + task 7 + artifact 6 + system 8 = 31 PASS。每类单开页面、独立导航，检查可见根节点/高度/文本、console.error / Vue warn / pageerror / HTTP>=400 / 横向溢出；有交互的块做了真实点击抽查（checklist、tabs、collapse、action-entry、suggestions、wizard、link-card、confirm、choice、clarify、form、slots、auth、feedback、config-drawer open_panel、itinerary-plan/outline-plan submit、artifact open_artifact 等）。
- content 首轮 6 个 FAIL 全部是审计脚本选择器/断言写错（metrics/risk-list 实际 DOM 是 div/article；file/wizard 的 any 选择器写成字符串；result-receipt 断言 `*`；image 默认 pending 显示生成骨架，done 才加载 img），不是产品渲染失败。
- 协议路径 PASS：A2UI 真实会话（a2ui-demo 6b331d10…）与 gallery type=a2ui；component block iframe（6b331dad… / 6b3318b4…）；旧 open_form poster-demo-mock 6b2eb6b8…（点交互条→抽屉 iframe）；job 卡；artifact 卡；旧 custom.tripOptions（无 blockId）；custom.poster_hint 无 componentId 按设计安全忽略；Markdown 内嵌 movo-visual（.visual-block）正常。
- 协议路径 FAIL：旧 open_form travel-form / bid-form / poster-form、旧 custom.posterResult / custom.bidReview 的 `GET /interaction-pages/{id}?sessionId=…` 404。根因：`_resolve_agent` 只按当前 published agent.pages 解析；这些会话绑定的 agent 版本（travel-roadbook v2 / bid-desk v1 / poster-agent v3）快照里有页面，但当前 published（v18/v8/v12）pages 已为空。

### 13.2 ECharts「图表暂时无法显示」根因

- 用户截图组件是 `AssistantDiagram`（Markdown 的 ```echarts / ```chart / ```mermaid 围栏，AssistantMarkdownTree.ts:117-120）；```movo-visual 走 AssistantVisualBlock，不是报错组件。
- 不是 JSON/option/数据尺寸：两个会话的 echarts 围栏 541–1170 字符、节点 54–259，均 < 200k/30k/30 限制；JSON.parse 全部 OK；reload 后同一份数据 4/4 + 1/1 渲染出 canvas。
- 真实根因：user-web/admin-web 03:11:48Z 被重建换了 IP，gateway nginx 02:03:32Z 启动后未 reload，`location /` 仍解析旧 IP（重建后归 admin-web）；`/assets/echartsAdapter-*.js`、`chartValidation-*.js` 返回 **HTTP 200 + 484B admin-web index.html**（不是 404）。`await import('./echartsAdapter')` 在 useDiagramRenderer 的 try 内按 MIME 拒绝 → catch 设 failed=true → `diagram.failed`「图表暂时无法显示，请检查下方配置或重试。」并显示源码区。CDP 拦截 `*echartsAdapter*` 可精确复现同一失败态。
- gateway reload 后：6b3325bd 4/4 个 echarts 围栏 → canvas（bar / 7×line / radar / heatmap）；6b332235 1/1 → canvas；61 个 JS/CSS 全 200，exceptions 0。

### 13.3 已修

1. `deploy/local-overlay/build.ps1`：新增 `Invoke-GatewayReload`，在 compose recreate + Wait-Healthy 之后执行 `docker exec <gateway> nginx -t` + `nginx -s reload`；本轮 chat-api 重建实测打印 `gateway reloaded`。此后重建 web/chat-api 不再出现旧 IP 错路由。
2. `services/chat-api/app/api/endpoints/interaction_pages.py`：新增 `_resolve_agent_candidates`（当前 published agent 优先，再按 `business_agent_sessions.agent_id + agent_version` 读 `business_agent_versions` 快照 pages）；`list_interaction_pages` 合并两代 pages（当前优先、去重），`get_interaction_page` 依次查找。旧 5 个 page 已由 404 → 200（travel-form/bid-form/bid-review/poster-form/poster-result），list travel 返回 `['travel-form']`。

### 13.4 未做/非阻塞观察

- `AssistantDiagram` 的失败文案仍不区分「chunk 加载失败」与「配置无效」，建议后续加 loading/network 文案与一次自动重试（本轮未改前端）。
- gallery `?view=all` 未登录时 component 示例请求 `interaction-pages/trip-options` / `ui/payloads/pay_demo_trip_options` 得 401（真实聊天带 token 正常）；陈列墙要完全免登录需示例内联 data。
- `action-panel` / `wizard` 表单容器 scrollWidth 各多 8px（未见文本裁切）；`itinerary-plan` 根节点 `<div class=plan>` 没有 `data-block-type`（其余 51 类为 `section.movo-card[data-block-type]`）。
- 验证缺口：`tests/block-submission.test.ts` 仍 1 failed（config-drawer 回执格式，属另一会话改动）；admin-api `test_business_packs.py` 本地 5 failed / 9 passed（环境/既有）。

### 13.5 非阻塞建议处理（2026-12-29 12:25）

- **图表加载失败与配置失败分开**：`useDiagramRenderer.ts` 拆成两步——先动态加载 adapter（模块级缓存只在成功后写入），加载失败 → `failureKind='load'` + 一次 600ms 自动重试；renderer 已加载但 option 解析/渲染抛错 → `failureKind='config'`。`AssistantDiagram.vue` 对 load 失败显示「图表组件加载失败，请检查网络后重试。」（新增 `diagram.loadFailed` i18n），隐藏源码区；配置错误仍显示原「请检查下方配置」。实测：CDP 拦截 `*echartsAdapter*` → 4 张图全部显示加载失败文案、0 canvas；解除拦截后点「重试」→ 4/4 恢复、6 个 canvas（heatmap 3 个）。
- **陈列墙匿名预览不再打 401**：`BlockGallery.vue` 读取 `localStorage.auth_token` 传给 `BlockRenderer`；`ComponentBlockBody` / `ComponentBody` 新增 `context`，当 `context='gallery'` 且无 authToken 时不请求 `interaction-pages` / `ui/payloads`，显示「登录后可预览真实组件。」（`data-component-gallery-preview`）。实测无 token 打开 `?view=all`：52 张卡、0 console error/warning、0 HTTP≥400、1 个占位、0 unknown。
- **表单字段 8px 横向溢出**：`InteractionBlocks.vue` 的 `.ib-field` 与 `BlockWizard.vue` 的 `.bw-field` 由 `margin: -6px -8px` 改为 `margin: -6px 0`；实测 action-panel / wizard 预览内无 `scrollWidth > clientWidth` 元素，根节点 958/958。
- **itinerary-plan 根节点**：`ItineraryPlanBody.vue` 根 `<div class="plan">` 增加 `data-block-type="itinerary-plan"`；gallery 单类视图现在可查到 `[data-block-type="itinerary-plan"]`。
- 说明：`action-panel` 在 gallery 中走 `BlockPanelBody` → `InteractionBlocks`，其合成块 type 是 `form`/`confirm`/`choice`，因此根节点带的是合成后的 `data-block-type` 而非 `action-panel`，属既有复用设计，未改。
- 已重建 user-web 并重新部署（build.ps1 自动 reload gateway）；user-web `vue-tsc --noEmit` 通过。


## 14. 第九轮：配置页 E2E + gate 运行期实测（2026-12-29 12:45–12:50）

### 14.1 配置页 E2E（真实浏览器：admin workbench）

- 新增能力：业务包工作台「JSON 清单」按钮 + 弹窗（`BusinessPackWorkbenchPage.vue`）——可编辑完整 manifest（`preset:<name>`、`component:<key>`、`gate.blockType=a2ui|component`、`uiKit`、`uiComponents` 等表单未完全暴露的字段）；应用前校验 JSON 对象且 id 必须与当前业务包一致；应用后走原有校验 / 应用草稿 / 发布流程。
- E2E 步骤（`poc/ui-block-audit-20261229/e2e-config-gate/run-config-e2e.mjs`，CDP 9371，admin token 注入 `askai-admin-auth`）：
  1. 打开 `/admin/business-packs`，选中内置模板 `research-brief`；
  2. 点「克隆模板」，填写新 id / agentKey / agentName（`gate-e2e-3tfa`）→ 克隆 → 新包激活、自动校验通过；
  3. 点「JSON 清单」→ 弹窗回填当前 manifest（valid JSON、3 stages）→ 替换为门禁实测 manifest 并「应用并校验」→ 校验通过；
  4. 编辑器显示 3 个阶段、闸门 pill（a2ui / component）、UI Kit 摘要（gate-e2e-kit · 3 块 · 1 组件）；
  5. 点「应用草稿」+ popconfirm → 创建业务 Agent；点「应用并发布」+ popconfirm → publishedVersion=1，status=active；
  6. 管理 API 核对 `toolAllowlist=[a2ui,ui_block,business_pack_status,business_pack_restart]`。
- 全部步骤 PASS、0 console error；结果在 `e2e-config-gate/config-e2e-result.json`，截图 `01-workbench.png` … `06-after-publish.png`。

### 14.2 gate 运行期实测（真实会话 + 真实点击）

- 测试包：custom 模式 3 阶段：
  1. `a2ui-confirm`：tools `[a2ui]`，uiBlocks `[a2ui]`，gate `{blockType:'a2ui', actionKeys:['confirm_review']}`；
  2. `component-review`：tools `[ui_block]`，uiBlocks `[preset:component-handoff, component:bid-review]`（编译展开为 `component, markdown, component:bid-review`），gate `{blockType:'component', actionKeys:['confirm']}`；
  3. `final-summary`：tools `[ui_block]`，uiBlocks `[preset:research-brief]`（`markdown, table, chart, checklist, task`），无 gate。
  - `uiComponents=['bid-review']`，`uiKit={name:'gate-e2e-kit',theme:'default',blocks:['a2ui','component','markdown'],components:['bid-review']}`。
- **A2UI 阶段**：会话 `6b333b185d9695aa437c4c76` → turn1 生成 `a2ui` 块 `a2ui_call_00_kgiwqhcn89jvqpy3trg7jya3`（pending，surface `gate-review`，按钮「确认评审，进入下一阶段」）；run.currentStageIndex=0。
- **负向（守卫）**：在阶段一用真实 guard `enforce_capability` 调 `ui_block`（component / markdown）→ `business_pack_stage_blocked`「当前阶段是『阶段一 · A2UI 确认』，不允许调用 ui_block」；`a2ui` 允许。`status_snapshot` 返回 stageIndex=0、当前 gate `a2ui/confirm_review`。
- **负向（动作键）**：另一新会话 `6b333b995d9695aa437c4c8b`：对 pending a2ui 块提交 `actionKey='wrong_action'` → 块 submitted，但 run 仍 idx=0 / completed=[]（gate 不推进）；随后用正确 `confirm_review` 可重提交并替换 response（a2ui 属可重提交事件块）。
- **A2UI 点击 → 阶段二**：CDP 可信鼠标事件点击按钮 → 块 state=submitted、actionKey=confirm_review、values `{surfaceId:'gate-review',sourceComponentId:'confirmButton',timestamp,context:{decision:'confirm'}}` → 用户消息 `[块提交] {blockId, actionKey, values}` → run 推进 idx=1（completed 记录 `stageId=a2ui-confirm, blockId=a2ui_call_…, actionKey=confirm_review`）→ Agent 续跑创建 `component` 块 `gatecomp_e2e`（pending, componentId=bid-review, dataRef=uip_f881…）。
- **组件点击 → 阶段三**：OOPIF attach（Target.attachToTarget flatten）找到 iframe 内 `#btn-confirm`「确认审校，生成标书」按钮（enabled）→ CDP 可信鼠标点击 → 块 submitted、response `{actionKey:'confirm', values:{componentId:'bid-review', action:'confirm', data:{ticketId:'bid-20261226-18BD7FFC', version:2}}}` → 用户消息 `[块提交]` → run 推进 idx=2（completed 记录 `stageId=component-review, blockId=gatecomp_e2e, actionKey=confirm`）→ Agent 续跑创建 `markdown` 块 `gatesum_e2e`（done，「门禁实测通过」）。
- **刷新持久化**：重开 embed 会话，a2ui 块仍 submitted、component 块仍 submitted、最终 markdown 仍渲染；run idx=2、completedStages 2 条。
- 全部步骤 PASS；结果 `e2e-config-gate/gate-browser-result.json`，截图 `gate-1-a2ui-pending.png` / `gate-2-component-pending.png` / `gate-3-final-summary.png` / `gate-4-after-refresh.png`；负向结果 `gate-negative-result.json`。测试会话链接：`http://localhost:3000/?embed=1&agentKey=gate-e2e-3tfa&conversationId=6b333b185d9695aa437c4c76`。

### 14.3 实测中发现并修的问题

1. **工具闸门在首个损坏参数的工具调用上 422**：`runtime-host/src/business-pack-tool-gate.mjs` 把 `exec.arguments` 原样当 JSON body 发送；若模型首轮给的 arguments 不是对象（截断 / 流式原始串），`ToolStageCheckRequest.arguments: dict` 校验失败 → chat-api 422 → 宿主报「business pack stage check unavailable」。修复：仅把 plain object 作为 arguments 发送，否则 `{}`，让插件自身校验给出可读错误；`tests/business-pack-tool-gate.test.mjs` 新增用例，8/8 passed。
2. **A2UI 提示词模板需用插件 0.7.1 接受的 extension catalog 形状**：`catalogId:'movo.a2ui.v1'` 在 0.7.1 被拒（未知 catalog）；`createSurface.data` 不支持，应使用 `dataModel`；Text variant 只能是 caption/body；`movo.a2ui.v1` 只存在于历史失败尝试，不是可用协议。测试包改为：省略 catalogId（默认 extension catalog），`createSurface.components` + 可选 `dataModel`，Button `action.event.name='confirm_review'`。之前会话里成功样例实际是 omit catalogId 的版本。
3. 配置页新增 JSON 清单编辑器是本轮唯一前端改动（`BusinessPackWorkbenchPage.vue`，typecheck 通过、已重建部署）。

### 14.4 仍未做（不在本轮）

- A2UI 语义映射（Table→table / BarChart→chart / Stat→metrics）；
- `requires[]` 依赖预检、模板市场、avatar/examplePrompts 启动页渲染、`uiKit.copy` 前端消费；
- `component:<key>` 的运行期按 key 拦截（当前只按 gate blockType/actionKeys + stage tools 拦截）；
- BlockSubmissionMessage 暗色、iframe theme init、旧直通指令 / 执行态出口换壳、A2UI 20 个未实现组件。


## 15. 第十轮：剩余项并行实现（2026-12-29 13:00–13:35，3 个 agent 分工）

> 用户要求：A2UI 语义映射不做；其余拆成子任务做完。本轮 3 个 agent（admin-ops / chat-guard / web-ux）、5 个任务；队长统一测试、重建部署（admin-api + chat-api + user-web + admin-web，gateway 已自动 reload）、浏览器验收。

### 15.1 requires[] 声明式依赖预检（admin-api + admin-web）

- `BusinessPackSpec.requires: list[Requirement]`（默认空，兼容旧 manifest）：`{kind:`plugin|model|knowledge|skill|tool|ui-component|subagent`, key, label?, required?: true}`，上限 50 条、kind+key 唯一、key 正则校验。
- 新模块 `services/admin-api/app/business_packs/requires.py`：按租户索引插件（需 enabled 且 availability 为 runtime-ready）/模型实例/知识库目录/技能/UI 组件/已发布 subagent/内置与 external 工具，逐项返回 `ok|missing|unverifiable`；`required=false` 缺失只进 warnings；集合不可读降级为 `unverifiable` 不抛错。
- 路由：`GET /api/business-packs/packs/{packId}/requires-check`（已保存 pack）与 `POST /api/business-packs/requires-check`（草稿 manifest body）。实测：image-design → ok=true 0 items；draft requires=[{model: definitely-not-exist-xyz},{ui-component: bid-review},{subagent: travel-roadbook}] → missing 命中 model、其余 ok。
- 后台 UI：`BusinessPackRequiresCheck.vue` 挂在业务包工作台主区底部，按钮「依赖检查」，显示「通过/缺失/无法验证/可选提醒」计数 + 逐项 detail + stale 提示；浏览器实测 research-brief 点击后 0 缺失通过，无 console error。
- 单测 `tests/test_business_pack_requires.py` 6 passed。注意：预检是只读诊断，不阻断 compile/apply；knowledge 以 knowledge_directories 为准。

### 15.2 模板市场（admin-api + admin-web）

- 新模块 `services/admin-api/app/business_packs/templates.py` + 集合 `business_pack_templates`；内置模板来自 loader（只读），自定义模板按租户存 pack 快照。
- 路由：`GET /api/business-packs/templates`、`POST /api/business-packs/templates`（`packId` 或整份 pack，保存前先编译校验）、`POST /api/business-packs/templates/{id}/install`（返回新身份草稿 manifest，不落库；内置 id/agentKey 冲突 409）、`DELETE /api/business-packs/templates/{id}`（仅 custom，内置 403 `template_builtin_readonly`）。
- 后台 UI：`BusinessPackTemplateMarket.vue` 弹窗（工作台「模板市场」入口）：当前包「存为模板」（名称/标签/描述）、内置/自定义分组卡片（阶段数、标签、uiKit、安装按钮）、安装表单（id/name/agentKey/agentName/version）、删除自定义模板。
- 实测：API save(201)→list(含 custom)→install(200，返回 pack.id/3 阶段)→内置模板 install(200)→delete custom(200)→delete builtin(403)；浏览器弹窗列出 3 个内置模板 + custom 分组。单测 `tests/test_business_pack_templates.py` 4 passed（共 10 passed）。

### 15.3 component:<key> 运行期拦截 + 公开目录 avatar/examplePrompts（chat-api）

- `guard.py` `enforce_capability` 的 `ui_block/upsert` 分支新增：当阶段 `uiBlocks` 含 `component:<key>` 且没有裸 `component` 时，`type='component'` 块的 `payload.componentId` 必须在声明的 key 集合中；否则返回 `business_pack_ui_blocked`（消息列出允许组件与实际 componentId），缺 componentId/非对象 arguments 按 fail-closed 拒绝。裸 `component` 或未声明 component token 时保持旧行为；`op='remove'` 不检查；非 component 的块（markdown 等）不受影响。两处调用（in-process + runtime-host stage-check）共用同一 guard。
- 单测 `tests/test_component_key_guard.py` 12 passed（允许/拒绝/裸 token 兼容/畸形参数/remove/a2ui 闸门不变）。
- 公开目录 `GET /askai-api/api/business-agents` 每项新增 `avatar`、`examplePrompts`（≤6，回退 meta.examples 去重）、`profession/displayName/displayDescription`，缺失回退 ''/[]。单测 `tests/test_public_catalog_presentation.py` 6 passed。
- 现状说明：当前两个已发布内置 Agent 的快照（travel-roadbook v18 / image-designer v3）早于 presentation 字段，目录返回 avatar=''，启动页回退显示名称首字；重新从带 presentation.avatar 的 pack manifest 发布后即显示 🧭 / 🎨（模板市场安装并发布的新 Agent 即带 presentation）。

### 15.4 启动页 avatar / examplePrompts + 视觉收尾（user-web）

- `CapabilityLauncher.vue`：能力卡 icon 槽渲染 avatar（http(s)/data:image → img，否则文本/emoji，回退 icon→名称首字）；新增按 agent 分组的 examplePrompts chips（≤3 条，点击 emit 'use' 与能力卡同行为，data-capability-example* 属性）；纯函数模块 `components/chat/capabilityLauncher.ts` + `tests/capability-launcher.test.ts` 7 passed。实测：localhost 启动页 6 张能力卡、2 个 agent 分组共 6 条示例 chips；暗色卡片 bg rgb(30,41,59)/文字 rgb(241,245,249)；用 CDP 改写目录响应带上 🧭/🎨 后卡片 icon 确实渲染为 emoji。
- iframe theme init：`ComponentBody.vue` init 消息带 `theme: 'dark'|'light'` 并以 MutationObserver 监听 html class 变化发 `movo:component-theme`；`componentBridge.ts` 写 `document.documentElement.dataset.movoTheme`、转发同名 CustomEvent、新增 `MovoComponent.getTheme()`；README 已更新。真实浏览器（trip-options iframe，CDP attach）实测：暗色下 init 后 `dataset.movoTheme='dark'`、getTheme()='dark'；切换 html 到 light 后变 'light'；再切回 dark 变 'dark'。
- `BlockSubmissionMessage.vue` 颜色 `--mv-*` → 暗色感知 `--m-*`（仅样式）；暗色实测 `[data-block-submission]` bg rgb(30,41,59)、文字 rgb(226,232,240)、边框 rgb(51,65,85)、标题 rgb(248,250,252)。
- 旧出口：`CodeTaskChangeCard`、`ArtifactRow` 换 `MovoCardShell`（模板不变）；`ChatBlocks` 错误提示、`ImageArtifactCard` fallback 行、`ConversationArtifactsDrawer`、`InteractionDrawerHost` 工具条只换 `--m-*` token；`CustomComponentCard`/`InteractionInlineCard` 原本已在壳内；markdown 文件引用已有暗色覆盖未改。
- 验证：admin-web/user-web typecheck 0、build 0；user-web 既有测试（message-cards 5/5、blocks-core 15/15、block-examples、config-drawer、task-change-history 等）通过；既有无关失败（block-submission、artifact-action-routing、scoped-dark-selectors）不在本轮范围。

### 15.5 部署与提交

- 重建：`build.ps1 -Services @('chat-api','admin-api')`（同时重建 user-web/admin-web 前端），4 容器 healthy，日志确认 gateway reloaded。
- 测试合计：admin-api 新增 10 passed；chat-api 新增 18 passed + 相关 42 passed（本地缺 openai 模块的 a2ui_directive/test_bid 等容器内已验过）；前端 typecheck/build 通过。
- 仍剩余：A2UI 语义映射（用户明确不做）、component:<key> 仅拦截 ui_block upsert（非直接指令 upsert 路径）、已发布内置 Agent 未重新发布故 avatar 仍回退首字、A2UI 20 个未实现组件、旧 A2UI/组件历史消息兼容路径。


## 16. 第十一轮：消息回执中文化 · 行程/配置卡片恢复可读内容 · 配置呈现规则（2026-12-29 14:00）

### 16.1 消息卡片英文优化（[块提交] 回执）
- `apps/user-web/src/blocks/blockSubmission.ts` 新增 `submissionKeyLabel` / `submissionActionLabel` 与两类专用 describe：
  - **component 事件**（`{componentId, action, data}`）：标题沿用块标题 + 已确认/已选择/已提交修改/已重新生成；行改为 **组件 / 操作 / 提交内容**，`data` 拍平成中文字段行（`ticketId`→单据编号、`version`→版本、`optionId`→方案、`instruction`→修改要求…），不再输出整段 JSON。
  - **A2UI 事件**（`{surfaceId, sourceComponentId, timestamp, context, userMessage?}`）：**触发组件** 优先解析为按钮文本（`confirmButton` → 「确认评审，进入下一阶段」，按 payload.surfaces[].components 的 child 链取 Text.text）、**界面** 取 surface 的 title Text（如「阶段一 · 确认评审」）；**提交时间** 格式化为本地 `YYYY-MM-DD HH:mm:ss`；**context** 展开为可读行（`decision: confirm` → 决定：确认）；**补充说明**。
  - 查块失败但 values 形状符合 component/a2ui 事件时仍走中文化分支；未知 action 保留原值。
- 覆盖测试：`apps/user-web/tests/ui-card-readability.test.ts`（6 passed）。

### 16.2 行程规划卡不再只有空壳（ItineraryPlanBlock）
- 会话内 `itinerary-plan` 卡从「2 步流程 + 按钮」改为**先展示再点开**：
  - 行程标题 / 简介；概览事实网格（目的地、日期、行程天数·安排数、人数、预算、节奏、交通）；
  - 路线（`路线 大理 → 沙溪 → 丽江`）；前 5 天逐日预览（第 N 天 + 城市·主题 + 日期·N 项安排），超出显示「还有 N 天未展开」；
  - 提交修改意见时显示修改意见；
  - 整个预览可点击，底部主按钮「查看行程规划 / 修改行程」打开右侧 `ItineraryPlanDrawer`（保留 `data-itinerary-plan-ref` / `data-plan-ref-*` / `data-plan-open` 属性）。
  - 保留空 plan 时的流程步骤兜底；gallery 仍用 `ItineraryPlanBody` 展示完整示例。

### 16.3 配置呈现规则（`configPresentation.ts`）
- 纯函数 `assessConfigPresentation(payload)`：`items = formFields.length + optionFields.length + (templates.length > 1 ? 1 : 0)`；`inline = 1 <= items <= CONFIG_INLINE_MAX_ITEMS`（阈值 **4**）。
- [BlockRenderer.vue] 对 `config-drawer`：`inline` → 新增 **ConfigInlineForm.vue**；否则仍为 **ConfigDrawerBlock.vue**（右侧抽屉）。
- 真实 payload：image-design 3 模板(+1)+3 规格+7 字段 = 11 → 抽屉；roadbook = 10 → 抽屉；2 项小配置 → 内联表单。
- **ConfigDrawerBlock**（抽屉模式）新增摘要行：`共 N 个配置项：比例、分辨率、张数、主标题…等`，卡片不再只有步骤条。
- **ConfigInlineForm**（内联模式）：单步表单（模板单选 chips、输出规格、动态字段 text/textarea/number/date/select/checkbox，必填校验与提示），提交 emit 与 ConfigDrawer 完全同一契约 `{ actionKey:'submit', values:{templateId, options, fields}, prompt }` → ChatBlocks 现有 submitBlock/轮询/续跑链路不变；提交后展示只读摘要 + 「修改配置」按钮（动作仍为 open-drawer，打开 ConfigDrawer）。
- 右上角「配置」入口不变：所有 config-drawer / itinerary-plan 块仍经 drawerRegistry 由 DrawerTriggerBar 提供，实时打开对应抽屉（inline 模式同样如此）。阈值与判定在文档/单测中固化。

### 16.4 验证
- 单测：`ui-card-readability.test.ts` 6 passed；`blocks-core` 15、`block-examples` 1、`message-cards` 5、`config-drawer` 13、`capability-launcher` 7 全部通过；user-web `vue-tsc --noEmit` exit 0。
- 重建部署：`build.ps1 -Services chat-api`（重建 chat-api / user-web / admin-web，gateway reloaded）。
- 浏览器实测（`poc/ui-followups-20261229/verify-card-ux.mjs` → `card-ux-results.json`、`shots/card-*.png`）：
  1. gallery config-drawer 默认示例 11 项 → `[data-config-drawer-card]`，摘要「共 11 个配置项：比例、分辨率、张数、主标题、目的地、出行日期 等」+「打开配置」；
  2. gallery payload 编辑为 2 项 → `[data-config-inline]` 内联表单（模板 chips + 主标题预填「云南慢游」+ 比例默认 3:4）；清空必填 → 提示「请填写主标题」；填写后提交事件日志出现 submit（templateId/options/fields）；
  3. 真实会话 `6b31223fd17b58b169c2d99b` → 行程卡展示标题 + 概览 + 5 天预览；点击打开 `[data-itinerary-drawer]`；右上角配置入口存在（"配置 2"）；
  4. 真实会话 `6b333b185d9695aa437c4c76` → 回执显示：触发组件「确认评审，进入下一阶段」/ 界面「阶段一 · 确认评审」/ 提交时间 / 决定「确认」；组件回执显示 组件「投标审校看板」/ 操作「确认」/ 单据编号 / 版本；
  5. 旧 config-drawer 会话 `6b30f5828c1ae98a0b7807a7` → 右上角「海报配置 已提交」触发器点开 `[data-config-drawer]` 显示已提交摘要。

### 16.5 说明
- 通用 `form / clarify / choice / slots / confirm` 块仍按原样内联（它们本身就是「直接对话表单」），本轮规则只作用于 config-drawer 的抽屉/内联二选一；如后续要求它们也可切抽屉，需要单独设计通用表单抽屉。


## 17. 第十二轮：行程预览补全 + 联网搜索（子 Agent 委派）修复（2026-12-29 14:05–14:20）

### 17.1 行程规划卡预览信息补全
- 问题：上一轮的 `ItineraryPlanBlock` 预览只读 `day.city` / `day.theme`，而新版 Agent 产出的 payload 每日是 `day.title`（如「Day1 杭州出发 → 抵达晋城」）+ `items[].title`，导致卡片预览只剩「第 N 天 · 行程安排 · N 项安排」，看不到任何实际内容。
- 修复（`ItineraryPlanBlock.vue`）：
  - 每日标题优先取 `day.title`（去掉 “DayN ” 前缀），缺省回退 `city · theme`；
  - 概览区新增 出发地 / 日期区间（`startDate – endDate`）/ `plan.budget`、`plan.pace` 回退；
  - 每日列出前 3 条安排：类别标签（交通 / 景点 / 美食 / 住宿 / 演出 / 贴士）+ 标题，超出显示「还有 N 项安排」；左侧显示日期并与标题分栏。
  - 真正点击预览或按钮仍打开 `ItineraryPlanDrawer` 完整行程。
- 同步修复 `ItineraryPlanBody.normalizePlanDay`：`theme` 缺失时用 `raw.title`（去 DayN 前缀），抽屉每日头部也能显示主题。
- 实测真实会话 `6b334ce7338b45a14916e0df`（晋城）：4 天、8 条安排全部显示；day 标题「杭州出发 → 抵达晋城 / 太行山自然风光（陵川）/ 峡谷山水与古堡（阳城·沁水）/ 返程」；截图 `poc/ui-followups-20261229/shots/itinerary-preview-fixed.png`。
- user-web `vue-tsc --noEmit` exit 0；重建部署后实测。

### 17.2 联网搜索「不可用」根因与修复（子 Agent 委派工具名不一致）
- 用户会话 `6b334ce7338b45a14916e0df` 第 2 轮里，travel-roadbook 调 `delegate_to_web-scout` 两次，DSH 报 `unknown tool "delegate_to_web-scout"`，模型因此回答“联网工具不可用”，只能凭已有知识写景点并标待确认。
- 实测 web-infra（17896）健康 200、chat-api `search_available=True`、tool_controls `external_search` enabled —— 搜索后端本身没坏。
- 根因：**发布快照里的委派工具名带连字符，运行时注册的工具名是下划线**。
  - `services/admin-api/app/business_packs/compiler.py` 的 `delegate_tool_name(key)` 直接拼 `delegate_to_{key}` → `delegate_to_web-scout`（工具名只允许 `[A-Za-z0-9_]`），同时写进 tool_allowlist、每阶段 tools 与 prompt；
  - chat-api 运行期 `delegate_tool_name` 会把 `-` 替换成 `_` → 注册的是 `delegate_to_web_scout`，profile 的 allowlist 过滤因名字对不上直接把委派工具剔掉 → 模型只从 prompt 看到连字符名，调用即 unknown tool。
- 修复（三处，互相兼容旧快照）：
  1. admin-api `delegate_tool_name`：`key.replace('-', '_')`，以后编译出的 allowlist / prompt / 阶段 tools 都是可注册的名字。
  2. chat-api `profile/compiler.py`：`_apply_agent_tool_policy` 接受旧快照 allowlist 里的 `delegate_to_<raw-key>` 作为别名，照样生成正規 `delegate_to_web_scout`；`_agent_instructions` 把提示词里已绑定子 Agent 的连字符委派名统一替换为下划线规范名。
  3. chat-api `business_pack_runtime/guard.py`：`_canonical_tool()` 对 `delegate_to_*` 统一把 `-` → `_`，用于阶段 tools 匹配、`_stage_blocked.allowedTools` 与 `_stage_view`（business_pack_status 输出）。否则工具可见后仍会被阶段闸门以「不允许调用 delegate_to_web_scout」拦截（实测第一轮修复后正是此错误）。
- 未改已发布快照（不可变）；运行时兼容层对旧快照生效。
- 验证：
  - 单测（容器内 unittest）：`test_delegate_tool_alias_unit.py` 4 passed（旧别名允许、规范名、无别名隐藏、prompt 归一）；`test_delegate_guard_alias_unit.py` 3 passed；admin-api `test_delegate_tool_naming.py` 2 passed。
  - 真实会话 `6b334ce7338b45a14916e0df` 重新提问「请再次联网核实王莽岭/皇城相府门票与开放时间」→ 事件 `item.started delegate_to_web_scout` / `item.completed delegate_to_web_scout`（1 次，129 秒，无 failed），最终答复带多个来源链接（本地宝、去哪儿、晋城市政府等）。结果 `poc/ui-followups-20261229/delegate-live-check.json`。


## 18. 第十三轮：行程规划首轮就有真实景点（travel-roadbook v19）· 联网检索在阶段一可用（2026-12-29 14:18–14:27）

### 18.1 现象与根因
- 用户会话 `6b334ce7338b45a14916e0df`：首次「行程规划」响应把所有景点写成「待确认」（只调了 ui_block，未做任何检索）；用户追问后才凭记忆补景点并说「联网核对工具暂时用不了」。
- 根因有两层：
  1. 运行时委派工具名连字符/下划线不一致（上一轮 §17.2 已修：`delegate_to_web_scout` 可见且可被阶段闸门放行）；
  2. **travel-roadbook 的 stage-1 提示词只要求「基于已确认字段制作 itinerary-plan，不能编造」，没有指示先联网检索具体景点，也没有给出 itinerary-plan 的 payload 结构**；模型于是保守地把全部景点写「待确认」。首轮没有任何 delegate 调用记录可证：msg 4 的执行事件只有 2 次 ui_block。

### 18.2 修复：升级 travel-roadbook 包并发布 v19
- 修改 `services/admin-api/app/business_packs/packs/travel-roadbook.json`（version 1.2.0 → 1.2.1）：
  - stage 1 plan-itinerary 指令追加「【行程规划必须具体可执行】」：
    1. 用户只给目的地/天数/出发地/兴趣时，**生成 itinerary-plan 前必须先调用 delegate_to_web_scout 检索具体景点**（名称、区县/位置、亮点、亲子适合理由、来源），不要等用户先指定景点；
    2. 给出 itinerary-plan 的标准 payload 结构（`trip` + `plan.days[].date/city/theme/items[{time,kind,title,detail}]/tip` + `plan.route`），并说明 kind 取值 traffic/spot/food/stay/show/tip，每天至少一个 `spot`；
    3. 禁止用「行程安排」「待确认」当景点标题；住宿未定时给「入住…（可自行选择）」这类具体建议；
    4. 门票/开放时间优先用检索结果并标来源，拿不准写「以景区官方公布为准」；联网失败也要给具体候选并说明，不能输出全空的规划。
  - stage 2 指令追加：需要补门票/开放时间时可用 delegate_to_web_scout 核实并在来源注明，失败如实说明。
- admin-api 重建部署后，通过 admin API（`POST /admin-api/api/business-packs/packs/travel-roadbook/compile` → `apply?publish=true&confirmOverwrite=true`）发布：**published_version 18 → 19**，tool_allowlist/stage tools 均为 `delegate_to_web_scout`（下划线），编译 prompt 已包含新指令。
- 原会话的旧块保持不变（快照不可变），旧会话下一轮会读取最新 published version 19。

### 18.3 真实验收（全新会话 `6b33515d9b9cdc5f9d47062d`）
- 步骤：新会话（agentKey=travel-roadbook）发原样的晋城亲子自驾请求 → 生成 config-drawer `roadbook_config_7f3a`；提交配置（晋城 / 2027-03-18 / 4 天 / 2大1小 / 自然风光,亲子体验 / 轻松 / 自驾 / 待定）→ 第二轮。
- 第二轮耗时 291.8s，事件：`item.started delegate_to_web_scout: 1`、`item.completed delegate_to_web_scout: 1`、`item.started ui_block: 1`、`item.completed ui_block: 1`，无 failed；最终回复不再出现“联网工具用不了”。
- 生成 `itinerary-plan` 块 `roadbook_plan_9c4d`（pending）：「晋城 4 天 3 晚 · 亲子自驾自然行」，4 天、6 个 `spot` 安排，所有 day 都有 date/theme 且无「待确认/行程安排」占位标题：
  - Day1 晋城市城区：白马寺山森林公园、司徒小镇·打铁花演出（含票价与场次）、入住城区酒店；
  - Day2 陵川县：王莽岭、锡崖沟挂壁公路、太行一号公路；
  - Day3 阳城县北留镇：皇城相府、九女仙湖；
  - Day4 阳城县蟒河镇：蟒河生态旅游区 → 返程。
- 浏览器实测（embed 会话页）：`.plan-preview__day` 4 天、`.plan-preview__item` 11 条（每天预览前 3 条，Day2 显示「还有 1 项安排」），标题、概览（目的地/日期/出发地/行程 4 天·12 项/人数/预算/节奏/交通）、路线、底部「查看行程规划」按钮齐全；截图 `poc/ui-followups-20261229/shots/itinerary-fresh-v19.png`，数据 `travel-fresh-result.json`、`itinerary-fresh-v19.json`。
- 访问链接：`http://localhost:3000/?embed=1&agentKey=travel-roadbook&conversationId=6b33515d9b9cdc5f9d47062d`（此时 itinerary-plan 仍为 pending，可直接点往抽屉核对）。


## 19. 第十四轮：配置入口去重 + 抽屉点击对话区/执行动作后关闭（2026-12-29 14:30–14:42）

- **Bug：顶部出现两个「配置 2」按钮并叠加**。原因：每个 ChatBlocks 各自在满足 `drawerAnchorEl && activeDrawerBlock` 时 Teleport 一个 DrawerTriggerBar；当同一会话存在多个有候选块的 ChatBlocks（config-drawer + itinerary-plan 分别属于不同 assistant 消息，或实时块/多 pane 切换瞬间）会出现重复触发器，且各自可能打开一份抽屉（点一次遮罩只关顶层，看起来“点了对话区也没关”）。
- **修复：单实例渲染所有权（drawerRegistry surface claim）**：
  - `drawerRegistry.ts` 新增 `createDrawerSurfaceToken / claimDrawerSurface / drawerSurfaceOwner`：按 scope 维护有序 claim 列表，只有第一个 token 可渲染。
  - `ChatBlocks.vue` 在 `drawerAnchorEl && activeDrawerBlock` 成立时 claim，失活/换 scope/卸载时 release；模板用 `rendersDrawerSurface` 同时 gate `DrawerTriggerBar`、`ConfigDrawer`、`ItineraryPlanDrawer` 三处渲染。即使多个 ChatBlocks 同时认为自己拥有活动块，也只会有一个触发器和一个抽屉。
- **所有配置抽屉点击对话区即关闭**：`ConfigDrawer.vue` 与 `ItineraryPlanDrawer.vue` 除保留原遮罩点击/Esc/“关闭”按钮外，新增 document 级 click 捕获监听：点击不同于抽屉面板、触发器/下拉菜单之外的区域（对话区）即 `closeDrawer()`；从触发器打开/在面板内输入不会误关。
- **点击生成/执行动作后关闭**：提交成功（`submitBlock` 返回 ok）后，`ChatBlocks.onDrawerSubmit` 递增 `drawerCloseTick` → `ConfigDrawer`（「确认并生成路书」）与 `ItineraryPlanDrawer`（「确认行程，生成路书」/「按意见修改行程」）收到 `closeRequest` 或由遮罩/动作结束自行关闭。实测 0.8s 内关闭。
- **验证**：`tests/config-drawer.test.ts` 新增 surface claim 单测 → 14 passed；user-web typecheck 0；重建部署（自动 gateway reload）。浏览器实测：
  - 会话 `6b3353a29b9cdc5f9d4706ac`（config submitted + itinerary-plan pending）：`[data-drawer-trigger-root]` 仅 1 个、文本「配置 2」；打开行程抽屉后点对话区 (150,400) → plan drawer 关闭、overlay=0；再打开点「确认行程，生成路书」→ 0.8s 内抽屉关闭；全程触发器保持 1 个。
  - 会话 `6b33515d9b9cdc5f9d47062d`（v19）：之前同样 1 个触发器；截图为 `shots/unique-trigger-after-build.png`。


## 20. 第十五轮：行程抽屉全量展示兼容旧版 payload（2026-12-29 14:40–14:48）

- 现象：用户打开已确认的旧会话 `6b334fb89b9cdc5f9d470548` 行程抽屉，每日只剩「第 N 天 / 日期 / 主题」，看不到任何景点与说明；卡片预览也只剩标题。
- 根因：该会话由旧提示词生成，payload 形状是 `days[].title + days[].theme + items[{kind,name,note,time?}] + days[].navigation[{from,to,note}]`、`plan.summary`、`trip.notes`、`trip.interests` 为逗号字符串；而抽屉/预览只认新形状 `items[{title,detail}]`、`plan.navigation`、数组 interests、`trip.dateRange`、`payload.title`。旧字段被静默丢弃 → 空抽屉。
- 修复（只读兼容两种 shape）：
  - `ItineraryPlanBody.vue`：items 标题读 `title || name`、说明读 `detail || note || description`；每日同时渲染 `title`（主标题，去掉 DayN 前缀）与 `theme`（副标题）；`planSummary` 渲染为摘要条 `[data-plan-summary]`；`trip.notes` 渲染为「出行说明」条 `[data-plan-notes]`；`plan.navigation` 为空时聚合 `days[].navigation`（字段 `tip || note`）；`tripChips` 日期支持 `startDate – endDate`；`interests` 支持字符串；草稿编辑同样兼容 `name/note`；`payloadTitle/Subtitle` 回退 `plan.title/subtitle`。
  - `ItineraryPlanDrawer.vue`：标题回退顺序 `payload.title → plan.title → meta.title → 行程规划`，抽屉里向 Body 传 `hide-title` 避免重复显示同一标题。
  - `ItineraryPlanBlock.vue`：预览 items 读 `title || name || detail || note`；lead 回退 `plan.summary`（旧会话卡片预览从 0 条→18 条可见 item，含每日前 3 条 + 还有 N 项）。
- 真实验证：`6b334fb89b9cdc5f9d470548`（旧 shape、已提交）：抽屉标题「山西晋城 3 天行程规划：太行山水与古堡人文」，摘要「以王莽岭、皇城相府为两大核心…」，出行说明、8 个概览 chip（含日期 2027-01-01、兴趣）、每日主题 + day.title、12 条 items（皇城相府/王莽岭/锡崖沟等标题+门票与开放时间说明）、3 条 navigation（晋城市区 → 皇城相府/王莽岭/晋城站）。截图 `shots/itinerary-drawer-legacy-fixed.png`、结果 `itinerary-drawer-legacy.json`。
- 说明：该会话里有两个几乎相同的 itinerary-plan 块（`roadbook_plan_jc7k` / `roadbook_plan_jc7m`，旧模型重复创建历史数据），只读不改历史块；现在单触发器「配置 3」列出 2 个行程 + 1 个配置。触发器仍为 1 个（上一轮 5c6d5c18 已修）。
- user-web typecheck 0；重建部署 + gateway reload。
