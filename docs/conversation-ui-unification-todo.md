# MOVO 对话 UI 统一：未完成清单与轮次记录（滚动日志，非现状权威）

> 已落地内容与证据见 `docs/conversation-ui-unification.md` §10 起各轮（第二轮至今），决策见 `docs/adr/0001-unified-conversation-ui-cards.md`。本文件混合了「还没做」与「已完成轮次记录」；接手时以代码、ADR 与本地 `.scratch/` 工单为准，本文只作待办线索与历史。文档地图见 `docs/README.md`。

## 已完成（从旧清单移除）

### 第三轮
- ✅ 动作统一：`component_event` kind；A2UI / component 事件走 `BlockSubmit` → `POST /api/movo-ui/blocks/{id}/actions` → `[块提交] {blockId, actionKey, values}`；旧 `[A2UI action]` / `[组件操作]` 文本仍由 chat-api `card_actions.py` 解析并找回所属块。
- ✅ A2UI / 自定义组件落服务端块表：新增标准块 `a2ui` / `component`（50→52）；turn_runner 折叠 a2ui 工具结果并 upsert；`custom.*` 指令附 `blockId` 并 upsert `component` 块；前端 collector 走块渲染；历史消息保留旧渲染。
- ✅ gate / guard：`a2ui` / `component` 可作 `gate.blockType`；guard 对 `a2ui` 工具检查阶段 `uiBlocks`；`component_event` 可提交（可重复提交覆盖 response，校验 componentId / surfaceId）。
- ✅ 配置页：业务包编辑器块下拉接 `uiComponents` → `component:<key>`、uiKit 摘要、a2ui/component gate 默认动作；`EXTRA_TOOL_NAMES` 补 `a2ui` 与 `call_business_agent`。
- ✅ WorkBuddy 运行时消费：prompt 含 `## UI Kit`（name/theme/blocks/components/copy）；`uiKit.theme` → 新 Agent 的 `themeId`（已有 Agent 保留运营主题）；`preset:<name>` 展开（5 个内置 preset）；后台「克隆模板」按钮 + 模态框（clone → 本地 manifest → 编译 → 应用草稿）。
- ✅ 视觉：`html.theme-dark` 的 `--m-*` 整组；`ArtifactCard`、`JobCards` 改用 `MovoCardShell`；删除死文件 `A2uiBlock.vue`。

### 第四轮
- ✅ Docker 重建 user-web / admin-web / chat-api / admin-api `:local` 镜像 + compose up + gateway reload；真实会话 E2E：A2UI 按钮点击与自定义组件 iframe emit → 块 `submitted` → 用户消息 `[块提交]` → Agent 续跑 → 刷新后仍在。见 §12.2 / §12.3。
- ✅ 修复 A2UI 落块不可达（`_tool_ui_directive` 对无 uiBindings 的工具提前 return）＋回归测试 `test_a2ui_directive_flow_unit.py`。
- ✅ 暗色三类卡真实截图（标准块 config-drawer / component / A2UI）；`BlockStateBadge` 状态色改用 `--m-*` token，暗色下可读。见 §12.4。

### 第五轮（回归修复：通用对话被误路由到视觉设计师）
- 现象：用户在默认通用对话里说「帮我做一个 表格 盘点今年 最热门的游戏榜单」，会话被 82a2c3c0 引入的通用→业务 Agent 自动路由切到 `image-designer`，此后只能看到视觉设计工具，图表/文件能力「消失」。
- 根因：`_candidate_score` 把短路由关键词（如「做一张图」）也放进 bigram 相似度文档，用 `min(len(text),len(doc))` 做分母，1 个共享 bigram「做一」就得到 0.5 ≥ 0.34，被判定为命中；绑定后普通追问一直留在该 Agent。
- 修复：`_intent_documents` 不再把 keywords 放进模糊匹配文档；模糊路由要求消息 ≥6 个 bigram、与文档共享 ≥4 个 bigram 且 overlap ≥0.6；显式关键词命中与 Agent 名称命中保持不变。新增 `tests/test_routing_unit.py`（6 passed）。
- 验证：chat-api 镜像重建后，默认对话发「请用 A2UI 做一张柱状图卡片…」→ 生成 `a2ui` 块；追问导出 CSV → 生成 `file` 块，未绑定任何业务 Agent。误路由的会话 `6b331e8eb24fded2186d5b17` 已解绑，误生成的 config-drawer 块置为 cancelled。

### 第六轮（业务 Agent 选择改为模型决策，2026-12-29 11:10）
- 按用户要求，默认对话的自动路由**不再做关键词/规则/bigram 匹配**：删除 `INTENT_ROUTES`、`detect_business_intent`、`pick_routing_candidate`、`_candidate_score` 等启发式；`auto_route_agent` 改为调用当前会话配置的 chat 模型，把用户本轮消息、最近 6 条对话、当前绑定 Agent 与 routing-enabled Agent 的公开目录（name/description/keywords/capabilities/examples）交给模型，输出 `{"agentKey": key|null, "reason"}`。
- 新模块 `app/business_agent_routing.py`：严格 JSON 解析、12s 超时、仅允许目录中的 key；模型失败/超时/返回非法 key 时保持当前绑定或通用助手，**不猜**。`[块提交]`/旧事件文本仍按块归属确定性回原 Agent，不经过模型。
- 管理员配置页 entryHint 文案改为「模型决策，keywords 只是给模型的提示，不做规则匹配」。
- 验证：默认对话发「帮我做一个表格 盘点今年最热门的游戏榜单，用图表展示」→ 未绑定任何业务 Agent（模型选 generic），产出 ECharts 图表 + `2026年最热门游戏榜单.xlsx` 文件卡（会话 `6b332235a3cd48118c7924f3`）；发「帮我做一张云南旅行海报，主标题云南慢游」→ 模型选中 `image-designer`，产出待确认 `config-drawer`（会话 `6b332429a3cd48118c792582`）。`tests/test_routing_unit.py` 11 passed。

## 仍未做

### 协议 / 运行时

1. **A2UI 语义映射未执行**：`uiCapabilities.a2ui.semanticMap` 仍只是目录（Table→table、BarChart→chart、Stat→metrics…）；渲染仍走 A2UI 表面 body，没有复用标准 table/chart 的排序/导出。
2. **`component:<key>` 的 guard 拦截未做**：`a2ui` 工具已被 guard 检查，但自定义组件 directive 里的 `componentId` 与 pack 里 `component:<key>` 的映射没在运行时校验；只声明不拦截。
3. **A2UI 表单/交互组件（20 个未实现）**：`TextField/CheckBox/ChoicePicker/Slider/DateTimeInput/Tabs/Modal/Icon/Video/AudioPlayer` 等 20 个上游组件 MOVO 仍不支持；A2UI 表单路径仍断。
4. **旧直通指令未变成统一 CardEnvelope**：collector 只统一了顺序/去重；`open_form`/`job`/`artifact` 仍由各自组件渲染，没有 `source/renderer/type` 的统一数据契约。`job` 未映射为 `task`，`ArtifactList`/`CodeTaskChangeCard` 未收编。
5. **能力目录与白名单是手写双份**：`ui_capabilities.py` 的 18/20 组件清单、`STANDARD_BLOCKS` 与前端 `specs.ts` 仍靠测试人工镜像；A2UI 支持清单未从 `A2uiNode.vue` 自动抽取。

### 视觉

6. **未换壳的旧出口**：`ArtifactList`、`CodeTaskChangeCard`（自带暗色）、Markdown 文件引用、`InteractionDrawer*`、`ExecutionViewV3` 工具步骤。
7. **用户回执卡未换 token**：`BlockSubmissionMessage` 等 `[块提交]` 结构化回执在暗色下仍是白卡（见 §12.4 暗色截图）。
8. **自定义 HTML 组件 iframe 内部不继承宿主暗色**：opaque iframe 读不到 `--m-*` token，组件自带浅色样式；需 init 协议加 theme 或组件自适配。
9. **文档漂移**：`docs/business-agent-block-protocol.md` 仍写 48（代码 52）；A2UI 支持清单应指向目录而不是散在 `A2uiNode.vue`。

### WorkBuddy 式装配

10. **声明式依赖预检未做**：`requires[]`（MCP/CLI 连接器、模型账号、知识库引用）与“缺什么标什么”的 check 端点/后台提示。
11. **没有模板市场**：只有内置包 + 克隆；没有用户保存的自定义模板列表/发布/安装。克隆只在内存里，刷新页面会丢未应用的克隆草稿。
12. **avatar / examplePrompts / displayDescription 未在对话启动页渲染**：业务包列表用了 displayName/profession；新会话启动页的快捷能力仍走 routing.capabilities。
13. **uiKit.copy 只是 prompt 默认文案**：前端组件没有读取 uiKit 文案覆盖（卡片标题仍由块 meta 提供）。

### 验证缺口

14. **配置页 E2E 未做**：克隆模板 → 改 manifest（加 preset / component:<key> / gate.blockType=a2ui）→ 应用草稿 → 发布 → 对话，只在 API/编译层验证过。
15. **gate 运行期实测未做**：a2ui/component 可作 gate.blockType 只在编译器正反例验证，未跑过完整带闸门流程。
16. **既有失败**：`tests/block-submission.test.ts` 仍 1 failed（`config-drawer` 回执格式，属另一会话 `blockSubmission.ts` 改动）；admin-api `tests/test_business_packs.py` 本地 5 failed / 9 passed（版本断言、未提供 web-scout 子 Agent、fake DB 无 ui_components 集合，均为环境/既有）。
17. **E2E 证据未入库**：截图与脚本在 `poc/ui-audit-20261228/e2e-round4/` 与 `poc/ui-audit-20261228/e2e-*.mjs`，仓库里只有文字记录（§12）。

## 建议下一步顺序

1. A2UI 语义映射执行（至少 Table→table、BarChart/LineChart/PieChart→chart、Stat→metrics）。
2. 配置页 E2E + gate 运行期实测（a2ui / component 阶段闸门）。
3. `requires[]` 依赖预检 + 模板市场 + avatar/examplePrompts 启动页。
4. 视觉收尾：BlockSubmissionMessage 暗色、iframe theme init、旧出口换壳。

## 第七轮：多 agent 全量 UI 块审计（2026-12-29 12:00）

- 3 个审计 agent（content-auditor / flow-auditor / protocol-auditor）用 headless Chrome 对 `block-gallery.html` 的 **52 个标准块**逐类实测：content 13 + action 6 = 19 PASS；interaction 10 + task 7 + artifact 6 + system 8 = 31 PASS；合计 **52/52 PASS**。证据在 `poc/ui-block-audit-20261229/{content-action,flow,protocols}/report.md` + 截图 + raw JSON。
- 首轮 6 个 content/action FAIL 是审计脚本选择器写错（metrics/risk-list 用 div/article 不是 li；file/wizard 的 any 选择器写成了字符串；result-receipt 断言 `*`；image 默认 pending 是生成骨架、done 状态可加载），复测全部 PASS。
- A2UI、component iframe、job 卡、artifact 卡、旧 custom.tripOptions、movo-visual 均 PASS；旧 open_form / legacy custom.posterResult / custom.bidReview 首次实测 404。
- **ECharts 报错根因**：不是 JSON/option 解析，而是 user-web/admin-web 重建后 gateway 未 reload，缓存的旧 IP 把 `/assets/echartsAdapter-*.js` 返回成 admin-web 的 484B index.html（HTTP 200 + HTML）；动态 import 被浏览器按 MIME 拒绝 → `diagram.failed`。gateway reload 后 6b3325bd 4/4、6b332235 1/1 个 echarts 围栏全部 canvas 正常。
- 已修：`deploy/local-overlay/build.ps1` 在任何服务重建/healthy 后自动 `nginx -t` + `nginx -s reload`（本轮 chat-api 重建已实测打印 gateway reloaded）；`chat-api app/api/endpoints/interaction_pages.py` 的 `_resolve_agent_candidates` 先查当前 published agent，再按会话绑定的 `agent_id + agent_version` 取 `business_agent_versions` 快照 pages；旧 5 个 page（travel-form/bid-form/bid-review/poster-form/poster-result）已由 404 → 200，list 也返回 travel-form。
- 仍未做/非阻塞观察：`AssistantDiagram` 的 `diagram.failed` 文案仍不区分「chunk 加载失败」与「配置无效」（建议后续加 loading/network 文案与自动重试）；gallery `?view=all` 未登录时 component 示例会请求 `interaction-pages/trip-options` + `ui/payloads/pay_demo_trip_options` 得 401（需 auth，属陈列墙示例限制）；`action-panel`/`wizard` 表单容器 scrollWidth 各多 8px（未裁切文本）；itinerary-plan 根节点 `<div class=plan>` 无 `data-block-type`；`data-block-type` 等埋点需注意。

## 第八轮：按审计建议处理非阻塞项（2026-12-29 12:25）

- ✅ `AssistantDiagram`：`useDiagramRenderer.ts` 拆开「adapter 动态加载」与「option 解析/渲染」两段，分别记 `failureKind='load' | 'config'`；load 失败显示新文案 `diagram.loadFailed`「图表组件加载失败，请检查网络后重试。」并隐藏源码区、600ms 自动重试一次；config 错误仍显示原 `diagram.failed`。实测拦截 `*echartsAdapter*` → 4 张图均显示加载失败、0 canvas；解除拦截后点重试 → 4/4 恢复（6 个 canvas）。
- ✅ 陈列墙匿名预览 401：`BlockGallery.vue` 读取 localStorage `auth_token` 传入；`ComponentBody.vue` 新增 `context`，`context='gallery'` 且无 token 时不请求 API，显示「登录后可预览真实组件。」（`data-component-gallery-preview`）。实测 `?view=all` 匿名：52 卡、0 事件/0 非 2xx、1 占位、0 unknown。
- ✅ `action-panel`/`wizard` 8px 溢出：`.ib-field` / `.bw-field` 横向 margin 由 `-8px` 改 `0`；实测预览内无 scrollWidth > clientWidth 的元素。
- ✅ `itinerary-plan` 根节点补 `data-block-type="itinerary-plan"`；gallery 可查到。
- 说明：`action-panel` 在 gallery 走 `BlockPanelBody` → `InteractionBlocks` 的合成块，根节点 data-block-type 是合成后的 form/confirm/choice，不是 action-panel，属既有设计未改。
- 仍待做：A2UI 语义映射、配置页 E2E + gate 运行期实测、requires[] 预检 + 模板市场、BlockSubmissionMessage 暗色、iframe theme init、旧出口换壳。


## 第九轮：配置页 E2E + gate 运行期实测（2026-12-29 12:45–12:50，已完成）

- ✅ **配置页 JSON 清单编辑器**：`BusinessPackWorkbenchPage.vue` 新增「JSON 清单」按钮 + 弹窗（回填当前 manifest、校验 JSON 对象 + id 一致、应用后自动校验）；可写 `preset:<name>` / `component:<key>` / `gate.blockType=a2ui|component` / `uiKit`。
- ✅ **配置页 E2E（真实浏览器）**：选 `research-brief` → 克隆模板为 `gate-e2e-3tfa` → JSON 清单写入 3 阶段门禁包（a2ui gate → component gate → markdown）→ 应用并校验 → 应用草稿 → 应用并发布 → publishedVersion=1、toolAllowlist=[a2ui,ui_block,business_pack_status,business_pack_restart]；全部 PASS、0 console error。脚本 `poc/ui-block-audit-20261229/e2e-config-gate/run-config-e2e.mjs`。
- ✅ **gate 运行期实测（真实会话 + 真实点击）**：会话 `6b333b185d9695aa437c4c76`：a2ui 块 pending → 点按钮 → 块 submitted（confirm_review）→ `[块提交]` 用户消息 → run idx 0→1 → Agent 续跑创建 `component` 块 `gatecomp_e2e`（bid-review）→ 点 iframe 内「确认审校，生成标书」→ 块 submitted（confirm, data{ticketId,version}）→ `[块提交]` → run idx 1→2 → Agent 续跑创建 markdown `gatesum_e2e`（done）→ 刷新后三类结果仍在。脚本 `run-gate-browser.mjs`，结果 `gate-browser-result.json`，截图 `gate-1…4*.png`。
- ✅ **负向验证**：阶段一直接调 guard：`ui_block`（component / markdown）→ `business_pack_stage_blocked`（「阶段一 … 不允许调用 ui_block」），`a2ui` 允许；另一会话对 a2ui 块提交 `actionKey='wrong_action'` → 块 submitted 但 run 仍 idx=0（gate 不推进）；随后 `confirm_review` 可重提交替换 response。结果 `gate-negative-result.json`、`guard_negative_check.py`。
- ✅ **修复 runtime-host 工具闸门对非对象 arguments 的 422**：`business-pack-tool-gate.mjs` 只把 plain object 作为 arguments 发送，否则 `{}`；插件自身校验会给出可读错误，闸门不再报 unavailable。`tests/business-pack-tool-gate.test.mjs` 新增用例，8/8 passed。
- 📌 备注：A2UI 插件 0.7.1 只接受 basic / extension catalog，不接受 `catalogId:'movo.a2ui.v1'`，且 `createSurface.data` 不支持（用 `dataModel`）、Text variant 只支持 caption/body。测试包 stage 1 用了正确形状（省略 catalogId）。
- 剩余：A2UI 语义映射、requires[] 预检、模板市场、avatar/examplePrompts 启动页、component:<key> 运行期拦截、视觉收尾。


## 第十轮：剩余项并行完成（2026-12-29 13:00–13:35，见主文档 §15）

已完成并真实部署/验证（A2UI 语义映射按用户要求不做）：

- ✅ **requires[] 依赖预检**：`BusinessPackSpec.requires`（plugin/model/knowledge/skill/tool/ui-component/subagent）+ `requires.py` + `GET /packs/{id}/requires-check` / `POST /requires-check` + 工作台 `BusinessPackRequiresCheck.vue`。只读诊断，不阻断 compile/apply。单测 6 passed；API/浏览器实测通过。
- ✅ **模板市场**：`business_pack_templates` 集合 + `templates.py` + `GET/POST /templates`、`POST /templates/{id}/install`、`DELETE /templates/{id}`（内置只读 403）+ 工作台 `BusinessPackTemplateMarket.vue`（存为模板/内置+自定义分组/安装表单/删除）。API 实测 save→list→install(含内置)→delete；单测共 10 passed。
- ✅ **component:<key> 运行期拦截**：guard 在 `ui_block` upsert 且阶段只声明 `component:<key>` 时校验 `payload.componentId`，拒绝返回 `business_pack_ui_blocked`，畸形参数 fail-closed；裸 `component` 保持旧行为。单测 12 passed。注意：只拦 ui_block upsert，不拦其它内部直写路径。
- ✅ **公开目录 avatar/examplePrompts**：`GET /askai-api/api/business-agents` 增加 avatar/examplePrompts(≤6)/profession/displayName/displayDescription；单测 6 passed。注意：已发布内置 Agent 快照早于 presentation 字段，当前 avatar='' → 启动页回退名称首字；重发布带 presentation.avatar 的 pack 后显示 🧭/🎨。
- ✅ **启动页 avatar/examplePrompts**：`CapabilityLauncher.vue` 渲染 avatar（img/emoji/文本/首字回退）与按 agent 分组的示例 chips；`capabilityLauncher.ts` + 单测 7 passed；浏览器实测 6 张卡、6 条 chips、暗色可读；用改写目录响应验证 emoji 渲染。
- ✅ **视觉收尾**：BlockSubmissionMessage `--mv-*`→`--m-*`（暗色实测 bg rgb(30,41,59)）；iframe theme init + 实时中继（`movo:component-theme`、html.dataset.movoTheme、MovoComponent.getTheme()），真实 iframe 实测 dark→light→dark；CodeTaskChangeCard、ArtifactRow 换 MovoCardShell；ChatBlocks 错误提示、ImageArtifactCard fallback、ConversationArtifactsDrawer、InteractionDrawerHost 工具条改 token。

仍剩余：A2UI 语义映射（不做）、A2UI 20 个未实现组件、A2UI/组件历史消息兼容路径、component:<key> 对直接指令 upsert 的拦截、内置 Agent 未重发布故 avatar 仍显示首字。


## 第十一轮：回执中文化 + 卡片可读性 + 配置呈现规则（2026-12-29 14:00，已完成）
- ✅ 回执中文化：component 事件显示 组件/操作/提交内容（data 拍平：单据编号、版本、方案…）；A2UI 事件解析按钮文本/界面标题/本地时间/上下文/补充说明；不再出现 componentId/action/data/surfaceId/context 等机器字段名。
- ✅ 行程规划卡：会话内展示标题、简介、概览事实、路线、前 5 天逐日预览、修改意见；点击预览或按钮打开 ItineraryPlanDrawer。
- ✅ 配置呈现规则（configPresentation.ts，阈值 CONFIG_INLINE_MAX_ITEMS=4）：config-drawer 项数 1..4 → ConfigInlineForm 直接对话表单；>4 → ConfigDrawerBlock 卡片 + 抽屉；两项都保留右上角「配置」实时入口。抽屉模式卡增加「共 N 个配置项：…」摘要。
- 验证：ui-card-readability 6 passed；既有 blocks-core/block-examples/message-cards/config-drawer/capability-launcher 全通过；user-web typecheck exit 0；重建部署 + 无头 Chrome 实测（gallery 大/小配置、行程会话、回执会话、旧配置抽屉入口）。
- 未做：通用 form/clarify/choice 切抽屉（目前仍内联）；A2UI 语义映射仍按用户要求不做。


## 第十二轮：行程预览 + 联网搜索修复（2026-12-29，已完成）
- ✅ 行程规划卡预览补全：每日标题取 `day.title`（去 DayN 前缀）回退 city·theme；概览加 出发地/日期区间/plan.budget/plan.pace 回退；每日列出前 3 条安排（类别标签 + 标题）与「还有 N 项」；抽屉 normalizePlanDay 同步回退 raw.title。
- ✅ 联网搜索「不可用」修复：admin compiler `delegate_tool_name` 将 hyphen 归一为 underscore；chat-api profile compiler 接受旧 allowlist 连字符别名并归一 prompt 中的委派工具名；guard `_canonical_tool` 归一阶段 tools 匹配 / allowedTools / stage view。旧快照不改。真实会话 delegate_to_web_scout 成功并返回来源。
- 注：搜索后端 web-infra、外部搜索配置与 tool_controls 本身正常，非停用。


## 第十三轮：行程首轮有真实景点 + 阶段一联网检索（2026-12-29，已完成）
- ✅ 根因：stage-1 提示词未要求联网检索、未给 itinerary-plan payload 结构，模型保守写「待确认」；加上此前的 delegate_to_web-scout 连字符问题。
- ✅ travel-roadbook pack 1.2.1：stage1 指令新增「行程规划必须具体可执行」四条（先 delegate_to_web_scout 查景点、标准 payload 结构含 daily items/route、禁止占位标题、价格来源规则）；stage2 加联网核实说明；发布 v19。
- ✅ 新会话 6b33515d9b9cdc5f9d47062d 实测：delegate_to_web_scout 成功 1 次 → itinerary-plan 4 天 6 个 spot（白马寺山森林公园、司徒小镇打铁花、王莽岭、锡崖沟、皇城相府、九女仙湖、蟒河），无待确认占位；浏览器预览 4 天 11 条可见。链接：/?embed=1&agentKey=travel-roadbook&conversationId=6b33515d9b9cdc5f9d47062d
- 备注：plan.sources 未填（模型把来源写在 day.tip 里）；如需卡片显示来源列表，可后续在 prompt 里把 sources 写进 schema。
