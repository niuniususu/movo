# MOVO 对话 UI 统一：未完成清单（截至 2026-12-29 02:00）

> 这份清单只列**还没做**的，已落地内容与证据见 `docs/conversation-ui-unification.md` §10 和 `docs/adr/0001-unified-conversation-ui-cards.md`。
> 状态：P0-2 / P1-4 / P1-7 / P2-10（目录部分）/ P3（manifest + clone API）已落地；下面按“影响 × 优先级”排列。

## 0. 一句话

壳、顺序、能力目录、业务包 manifest 已经统一；**动作格式、服务端落块、阶段闸门、配置页入口**仍是三轨各自为政，WorkBuddy 式装配也只完成了“数据模型 + API”，没有后台 UI 和运行时消费。

## 1. 协议仍未统一（P1 / P2，优先级最高）

| # | 未做项 | 现状 | 影响 | 建议做法 | 验收 |
|---|---|---|---|---|---|
| 1 | **动作与回执统一** | 三条发送路径仍在：标准块 `[块提交] {blockId,actionKey,values}`（服务端校验）、A2UI `[A2UI action] …`、自定义组件 `[组件操作] {componentId,action,data}` | 同一句“用户确认”三种文本、三种校验；Agent 指令要为每种格式各写解析 | 新增 `component_event` 动作 kind；A2UI/组件按钮都走 `dispatchBlockAction` → `submitCardAction`，新产出一律 `[块提交]`；chat-api 解析层保留一版旧文本兼容 | 单测：三类事件序列化相同；E2E：点 A2UI 按钮/组件 emit 后消息末尾是 `[块提交]` |
| 2 | **A2UI / 自定义组件落服务端块表** | 无 `type:'a2ui'` / `type:'component'` 块；仍是执行态投影（`extractA2uiPayloads` / 指令），刷新回放依赖投影是否还在；无 version/seq/轮询 | 刷新/重放不可靠；不能原地 upsert；不能 gate | chat-api 在 turn 结束把折叠后的 surfaces 与环境写块；`BlockRenderer` 接两种 body（A2UI 表面树 / iframe 组件）；历史消息只读块表，实时预览继续用投影 | 刷新页面卡片仍在；同 id 更新 version 递增；GET /api/movo-ui/blocks/{id} 返回 200 |
| 3 | **A2UI 语义映射只登记不执行** | `uiCapabilities.a2ui.semanticMap` 有 Table→table / BarChart→chart / Stat→metrics / Progress→task 等；渲染仍是 A2UI 表面 body，没复用标准 table/chart 的排序/导出/交互 | 同一语义两套表头、交互、导出 | 落块时优先映射到标准块 payload；映射不了的 surface 用 `type:'a2ui'` 逃生口 | 映射后的块在 BlockRenderer 里走标准 table/chart |
| 4 | **gate / runtime guard 不认新词汇** | `stage.uiBlocks` 可写 `a2ui`、`component:<key>` 且能编译/prompt；但 `guard.py` 只校验 `ui_block` 的 blockType；gate 不能等 a2ui 或组件提交；component token 只声明不拦截 | 业务包能“声明”但流程闸门等不到这些卡，等于摆设 | 落块之后 guard 认 `a2ui` / `component` 的 `submitted`；组件 token 在 guard 里做实际放行判断 | 业务包 gate.blockType=`a2ui` 的 E2E 通过 |
| 5 | **旧直通指令没有变成统一信封** | collector 只统一“顺序与去重”，没有 `CardEnvelope{source,renderer,type}` 泛化；`open_form`/`job`/`artifact` 仍由各自组件渲染；`payload.uiBlocks[]` 已并入 collector | 说好的“一个 CardEnvelope”目前是“一个采集器 + 一个壳”，不是同一份数据契约 | 按 ADR §决定1 补 `source/renderer` 字段；`open_form→form`、`job→task`、`artifact→artifact` 块（或明确记录为 adapter） | `collectMessageCards` 返回项都带 source/renderer/type |
| 6 | **A2UI 的 10 个表单/交互组件未实现** | 上游 38 个组件，MOVO 渲染 18 个；缺 `TextField/CheckBox/ChoicePicker/Slider/DateTimeInput/Tabs/Modal/Icon/Video/AudioPlayer` 等 20 个 | README 的“表单+提交”路径在 MOVO 不可用 | 不要补第二套表单：A2UI 表单直接映射标准 `form` / `choice` 块；其余组件按需走 `type:'a2ui'` 逃生口 | 目录里 rendered/unsupported 随实现更新 |

## 2. 配置与目录（P2）

| # | 未做项 | 现状 | 影响 | 建议做法 |
|---|---|---|---|---|
| 7 | **配置页 UI 选择器未接 `uiCapabilities`** | `GET /api/business-packs/catalog` 已返回目录（5 protocols / 50 blocks / 18 a2ui）；admin-web 的 `BusinessPackCatalog` 类型加了字段但**没渲染**；基础 Agent / 业务包编辑器的 UI 下拉仍只列标准块，新 token 需手改 JSON | 运营无法在界面上给阶段加 A2UI / 组件能力 | 用目录数据渲染下拉：标准块 + `a2ui` + `component:<key>`（来自 uiComponents），并显示 uiKit 摘要 |
| 8 | **工具下拉缺 `call_business_agent`（旧账）** | `EXTRA_TOOL_NAMES` 只有 6 个 | 组合式业务 Agent 的串联工具无法在配置页勾选 | 补上或从工具目录动态读 |
| 9 | **能力目录是手写清单，不是注册表** | `ui_capabilities.py` 的 18/20 列表是手写的；`A2uiNode.vue` 的 `type === …` 分支才是真实实现；无自动化同步测试 | 前端加了组件，目录不会自动更新 | 把 A2UI 已支持组件抽成 `a2ui/registry.ts`，由测试比对目录 |
| 10 | **前后端块白名单双份、无同步测试** | `src/blocks/specs.ts` 50 个 vs admin-api `STANDARD_BLOCKS` | 已发生过 48 vs 50 漂移 | 加一条生成/比对测试 |
| 11 | **文档漂移** | `docs/business-agent-block-protocol.md:26` 仍写 48 个块，代码是 50 | 误导 | 改 50，并指向 `ui_capabilities` |

## 3. WorkBuddy 式“快速装配”（P3）——只做了数据模型和 API

| # | 已完成 | **未完成** |
|---|---|---|
| 12 | `PackPresentation`（displayName/profession/displayDescription/avatar/examplePrompts）与 `PackUiKit`（name/theme/blocks/components/copy）进入 manifest，编译进 `agent.entry` 与 runtimePack，三个内置包补齐，业务包列表显示 displayName/profession | **运行时没有消费 uiKit**：theme/copy/components 仅落数据；AI prompt / 工具白名单 / 前端仍按 `uiBlocks` 字面量走；`stage.uiBlocks` 的 `preset:'travel-plan'` 组合预设未实现 |
| 13 | `POST /api/business-packs/packs/{id}/clone` 返回改好身份的新 manifest，再走既有 `apply-draft`（live 验证 200：travel-roadbook → travel-clone-test，带 uiKit/presentation） | **后台没有“克隆模板”按钮/向导/模板市场**；clone 流程只能 curl；没有“模板→改→一键启用”的 UI 路径 |
| 14 | presentation 已用于业务包列表卡片（标题/描述前缀） | avatar / examplePrompts / displayDescription 没在对话启动页的“快捷能力/推荐问题”渲染（目前启动页另有数据源） |
| 15 | — | **声明式依赖预检未做**：WorkBuddy 的 `dependencies.connectors/mcpServers` 对应物（`requires[]` + 缺什么标什么）没有；组件是否已发布/存在的运行时预检也没有 |
| 16 | uiBlocks 允许 `a2ui`、`component:<key>` | 只到编译/prompt；没到 guard 拦截（见 #4） |

## 4. 视觉 / 旧出口收尾（P0 剩余）

- **暗色**：`card-tokens.css` 把 `--m-*` 桥到 `--mv-*`，但 `--mv-*` 只有浅色值；`a2ui.css` 自己有 `html.theme-dark` 覆盖，标准块/自定义组件/交互页在暗色下仍是浅色卡。需要补 `html.theme-dark` 的整组 `--m-*`（与 a2ui 暗色对齐），并截暗色三类卡。
- **未换壳的旧出口**：`JobCards`（job）、`ArtifactList`（执行态产物）、`CodeTaskChangeCard`、Markdown 文件引用、**`ArtifactCard`（550px 宽、自有壳）** 仍是各自样式；`JobCards` 未用 `MovoCardShell`。
- **死文件**：`A2uiBlock.vue` 已不被 `AssistantMessageBody` 使用（保留中）；要么删，要么标明 legacy。
- **截图是本地证据**：`poc/ui-audit-20261228/unify-*-session.png` 在仓库外，未提交；文档里引用的图片路径依赖本机工作区。
- **只验了本地 overlay**：没部署生产环境；没有用`业务包配置页→选择 a2ui / component→保存→对话`的端到端走查（因为选择器还没接）。

## 5. 验证现状（本轮结束时）

| 项 | 结果 |
|---|---|
| `tests/message-cards.test.ts`（collector） | 5 passed |
| `tests/blocks-core.test.ts` | 15 passed |
| `tests/assistant-visual-blocks.test.ts` | 通过 |
| `tests/block-submission.test.ts` | 本轮跑时 **1 failed**（`describeBlockSubmission: config-drawer…`，当时 `blockSubmission.ts` 正被其他会话改；提交前需复跑确认是否已修） |
| `vue-tsc --noEmit` | 仅 4 条既有错误（`CapabilityLauncher.vue` locale 比较），改动文件 0 错 |
| `vite build`（user-web / admin-web） | 通过 |
| admin-api `py_compile` + 三个内置包 `compile_pack` 正反例 | 通过 |
| admin-api 端到端 | catalog 200（uiCapabilities rendered=18/protocols=5）；clone 200；仅 curl，无 admin UI 路径 |
| 暗色 / A2UI 表单 / gate 新词汇 / 动作统一 | **未验证（未实现）** |

## 6. 建议下一步顺序

1. **动作统一**（#1）——用户点按钮的路径是当前最大分叉，改动面清楚，有单测兜底。
2. **A2UI / 组件落块 + 语义映射**（#2/#3）——完成后才谈得上回放、轮询、gate。
3. **guard/gate 认 `a2ui` / `component`**（#4）——落块之后顺理成章。
4. **配置页接 `uiCapabilities`**（#7/#8）——让运营能在 UI 里声明新能力，替代手改 JSON。
5. **暗色 token**（§4）与**旧出口换壳**——独立、低风险，可与上面并行。
6. **WorkBuddy 运行时消费**（#12）：先做 `stage.uiBlocks: ["preset:travel-plan"]` 的预设展开，再做后台“克隆模板”按钮（#13）。
