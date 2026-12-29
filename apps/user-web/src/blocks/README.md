# MOVO 业务 Agent 标准块协议（v1）

> 目标：**业务只配主题、默认文案与动作绑定；壳与状态机由平台拥有；AI 在运行时只填数据与文案。**

> 本文件是标准块协议的现行权威文档（随代码提交）。`docs/business-agent-block-protocol.md` 已收口为指向本文件的指针；增量见 §6–§9。

代码：前端类型与注册表在 `apps/user-web/src/blocks/types.ts`、`apps/user-web/src/blocks/specs.ts`；后端规范在 `services/chat-api/app/movo_ui/blocks.py`。

## 1. 信封

```json
{
  "v": 1,
  "id": "blk_case_42",
  "type": "task",
  "family": "task",
  "meta": { "title": "市场洞察报告", "subtitle": "数据截至 2026-12-27", "icon": "chart", "tone": "info" },
  "state": "running",
  "payload": { "percent": 47, "stage": "撰写第 4 节", "sections": [ { "id": "s1", "title": "执行摘要", "status": "done" } ] },
  "actions": [ { "key": "open", "label": "打开文档", "style": "primary", "kind": "open_artifact", "artifactId": "art_x" } ],
  "seq": 4, "version": 3, "updatedAt": "2026-12-27T08:00:00Z"
}
```

- `id`：稳定资源 id，同一 `id` 的后续写入是**原地 upsert（整块替换 payload/state/actions/meta）**，`version` 递增；前端按 `seq`/`version` 丢弃陈旧响应。id 在租户+用户内**跨所有对话全局唯一**：不同对话必须使用不同的 id（例如 `poster_config_form_7k2m` 每次对话一个后缀），同一对话刷新同一块才复用 id；否则返回 409 `block_id_conflict`。
- `type`：必须出现在 `BLOCK_SPECS`（前端）与后端白名单中，共 6 族 50 个类型。
- `meta`：AI 填写的标题/副标题/图标/语气；缺省时由渲染器回退到类型默认标题，再回退到业务字典（平台兜底）。
- `state`：只能取共享状态词汇：`idle pending queued running done submitted partial failed cancelled expired error draft saved exporting exported open resolved active`。状态由服务端持有，AI 通过工具上报，不能只靠文本声称。
- `payload`：类型特定数据，UTF-8 JSON ≤ 200,000 字符。AI 填数据与文案，不填 HTML 外壳/样式（`live-preview.html` 由服务端渐进渲染器生成，沙箱 iframe 展示）。
- `actions`：最多 8 个；`kind` 仅限 `send_prompt`（`prompt`）、`open_artifact`（`artifactId`, `version?`, `format?`）、`open_url`（`http/https` `url`）、`open_panel`（`panel`）、`copy`（`text`）、`export_artifact`（`artifactId`, `format`）、`dismiss`。AI 只能选用这些动作，平台统一派发；不允许脚本。
- `panel`：`{ kind: 'form'|'confirm'|'choice'|'result'|'wizard', title?, subtitle?, payload }`，供 `open_panel` 与 `action-panel` 复用 B 族骨架。

### 状态与终止

`done submitted failed cancelled expired error partial saved exported resolved idle` 为终止态，前端停止轮询；`running queued pending draft exporting open active` 为进行中态，前端每 1.5s 拉取 `GET /api/movo-ui/blocks/{id}` 直到终止。

## 2. 六族与 payload 契约

公共字段：`meta{title,subtitle,icon,tone}`；文本长度上限 title 200 / subtitle 400 / 普通文案 2000 / url 2000。`tone ∈ neutral|info|positive|warning|critical`。

### A. 内容与数据（展示型，无状态机）

| type | payload |
| --- | --- |
| `markdown` | `{ text }` 纯文本/Markdown 风格文本（安全渲染，不执行 HTML） |
| `code` | `{ code, language?, filename? }` |
| `metrics` | `{ items: [{ label, value, unit?, detail?, tone? }], note? }` |
| `table` | `{ columns: [{ key, label, align? }], rows: [ {…} | [...] ], caption?, source? }` |
| `compare-table` | 同 `table`，另 `highlight?: columnKey` |
| `chart` | `{ chartType: 'bar'|'line'|'pie', series: [{ name, data: [{ label, value }] }], unit?, caption? }` |
| `risk-list` | `{ items: [{ level: 'high'|'medium'|'low', clause, issue, suggestion }], note? }` |
| `checklist` | `{ items: [{ label, detail?, checked? }], note? }` |
| `image` | `{ src, alt?, caption?, generation?: {percent, stage, elapsedSeconds}, error?, model?, templateId?, templateName? }`。`src` 可为 http/https 或同源 `/askai-api/api/files/…`。`state=running` + `generation` 时渲染为生图进度卡（进度条/百分比/阶段/已用时/骨架预览，`state=done` 显示可点开原图的图片，`failed` 显示 `error`）。 |
| `file` | `{ name, kind?, size?, summary?, artifactId?, version?, url? }` |
| `timeline` | `{ items: [{ time, title, detail?, tone? }] }` |
| `tabs` | `{ tabs: [{ label, content }], defaultTab? }` |
| `collapse` | `{ summary, content, open? }` |

### B. 对话内交互（终态 `submitted`，响应经服务端记录）

| type | payload | 提交 values |
| --- | --- | --- |
| `confirm` | `{ message, details?: [{label,value}], risk?: 'low'|'medium'|'high', confirmLabel?, cancelLabel?, allowReason?: boolean }` | `{ decision: 'confirm'|'cancel', reason? }` |
| `choice` | `{ question, options: [{ value, label, description? }], multiple?: boolean }` | `{ selected: string | string[] }` |
| `clarify` | `{ questions: [{ id, question, options?: [{ value, label }], multiple?: boolean }] }` | `{ answers: Record<questionId, string|string[]> }` |
| `form` | `{ fields: FormField[], submitLabel?, note? }` | `{ values: Record<name, any> }` |
| `slots` | `{ items: [{ key, label, value?, required?, placeholder?, options?: [{value,label}] }], submitLabel? }` | `{ values: Record<key, any> }` |
| `auth` | `{ provider, scopes: string[], why?, authorizeUrl?, policyNote? }` | `{ decision: 'authorize'|'deny' }` |
| `feedback` | `{ question?, reasons?: string[] }` | `{ rating: 'up'|'down', reason? }` |
| `config-drawer` | `{ entryLabel?, followUpPrompt?, steps: [{ id, kind: 'template-gallery'|'form', title, description?, items?: [{ id, name, description?, previewUrl, recommended?, badge? }], optionFields?: FormField[], fields?: FormField[], submitLabel? }] }` | `{ templateId, options: { ratio, resolution, count }, fields: {...} }` |
| `itinerary-plan` | `{ title?, subtitle?, templateName?, templateId?, revisionNote?, trip?: { destination?, dateRange?, days?, travelers?, budget?, pace?, transport?, interests?: string[] }, plan: { days: [{ day, date?, city, theme?, items: [{ time?, title, detail?, kind?: 'traffic'|'spot'|'food'|'stay'|'show'|'tip'|'other' }], tip? }], route?: [{ name, days?, note? }], navigation?: [{ from, to, mode?, duration?, distance?, tip? }], practical?: { weather?, packing?: string[], booking?: string[], tips?: string[], budgetNote?, budget?: [{ item, amount?, note? }] }, sources?: [{ title, url? }] } }, confirmLabel?, reviseLabel?, feedbackPlaceholder?, followUpPrompt?, revisePrompt? }` | `actionKey='confirm'`: `{ decision: 'confirm' }`；`actionKey='revise'`: `{ feedback }` |

`FormField = { name, label, type?: 'text'|'textarea'|'number'|'date'|'select'|'checkbox'|'file', required?: boolean, placeholder?, options?: [{value,label}], default?: any }`。
B 族可选 `followUpPrompt?: string`；提交成功后前端（若存在）把它作为下一条用户消息发给 Agent，并在文本末尾追加机器可读的提交上下文：`[块提交] {"blockId":"…","actionKey":"…","values":{…}}`。Agent 据此拿到用户在卡片上确认或修改后的值（例如 `form` 的 `values.values`、`choice` 的 `values.selected`）。

### C. 任务与进度

| type | payload |
| --- | --- |
| `task` | `{ percent, stage?, detail?, elapsedSeconds?, sections?: [{id,title,status,note?}] }`（percent 0–100） |
| `subtasks` | `{ groups?: [{id,title}], items: [{id,title,status,detail?,group?}] }` |
| `stages` | `{ stages: [{id,title,status,durationMs?,note?}] }` |
| `live-preview` | `{ html, summary?, sections: [{id,title,status,note?}], open?: boolean }`（html ≤ 250000；沙箱 iframe **不带 allow-same-origin**） |
| `partial-failure` | `{ message?, items: [{id,title,status,error?}], retryable?: boolean, retryPrompt? }` |
| `deliverables` | `{ items: [{ artifactId?, title, kind?, version?, state?, summary?, formats?: string[] }] }` |
| `receipt` | `{ summary?, fields?: [{label,value}], at?, ok?: boolean }` |

### D. 制品工作台

| type | payload |
| --- | --- |
| `artifact` | `{ artifactId, title?, kind?, version?, summary?, author? }` |
| `artifact-editor` | `{ artifactId, version?, mode?: 'view'|'edit'|'comment' }` |
| `comments` | `{ artifactId, version?, items: [{id, anchor?, text, author?, createdAt?, status: 'open'|'resolved'}], unresolved? }` |
| `versions` | `{ artifactId, currentVersion: number, items: [{version, author?, summary?, createdAt?, current?}], diff?: { from, to, before, after } }` |
| `revision-request` | `{ artifactId, fromVersion?, note?, status?: 'pending'|'running'|'done'|'failed', resultVersion?, summary?, steps?: [{ key?, id?, title?, label?, status }], percent?: number, stage?: string, commentCount?: number, title? }`（`status` 缺省回退 `block.state`；`steps` 优先于默认 3 步；`done` + `artifactId` 显示「打开新版本」） |
| `export-menu` | `{ artifactId, version?, formats?: string[], note? }`（HTML/Markdown/Word/PDF） |

### E. 操作卡

| type | payload |
| --- | --- |
| `action-entry` | `{ icon?, ctaLabel?, badge?, panel: { kind: 'form'|'confirm'|'choice'|'result'|'wizard', title?, subtitle?, payload } }` |
| `action-panel` | `{ panelKind: 'form'|'confirm'|'choice'|'result'|'wizard', title?, subtitle?, payload }` |
| `suggestions` | `{ items: [{label, prompt, icon?}] }` |
| `result-receipt` | `{ ok: boolean, title?, message?, fields?: [{label,value}], at? }` |
| `wizard` | `{ steps: [{ id?, title, description?, fields?: FormField[] }], submitLabel?, followUpPrompt? }` |
| `link-card` | `{ title, subtitle?, url, domain? }` |

`action-entry` 点击后由平台弹出 `ActionPanel` 壳（标题/关闭/加载/失败重试/提交后锁定由平台负责），内部按 `panel.kind` 复用 B 族骨架。提交后走同一 `submit` 通道记录到原 block。

### F. 系统与引用

| type | payload |
| --- | --- |
| `error` | `{ message, code?, retryable?: boolean, detail?, suggestions?: string[], retryPrompt? }` |
| `quota` | `{ message, remaining?, limit?, resetAt?, actionLabel?, actionPrompt? }` |
| `running` | `{ stage, detail?, elapsedSeconds?, cancellable?: boolean }` |
| `tool-trace` | `{ items: [{name, label?, status, durationMs?, summary?}] }` |
| `resume` | `{ message, state: 'interrupted'|'resumable'|'resumed', detail?, actionLabel?, followUpPrompt? }` |
| `empty` | `{ title, description?, examples: [{label, prompt}] }` |
| `citations` | `{ items: [{id, title, url?, publisher?, date?, note?, credibility?: 'high'|'medium'|'low'}] }` |
| `ai-label` | `{ text?, model?, generatedAt?, notice? }` |

## 3. 前后端通道

1. Agent 调用工具 `ui_block`（upsert / remove）→ chat-api 校验落库（Mongo `movo_ui_blocks`）→ 工具结果带 `__movo_ui:{type:'block', id:blockId,...}`，经 `normalize_directive` 后 `payload.ui = {v:2,type:'block',blockId,blockType,seq,state,version}`。
2. 前端从已完成工具事件里收集 `payload.ui.type==='block'` 的 blockId，`GET /api/movo-ui/blocks/{id}` 拉取完整块；进行中态每 1.5s 轮询；`seq` 不回退。
3. 交互提交：`POST /api/movo-ui/blocks/{id}/actions`，body `{actionKey, values?, prompt?}` → 记录 `response`、`state='submitted'`、追加事件、`seq+1`，返回 `{block}`。前端随后按 `block.payload.followUpPrompt` 或提交时附带的 prompt 继续对话。
4. 动作派发：`send_prompt` → 作为下一条用户消息发送；`open_artifact`/`export_artifact` → 打开文档抽屉/导出；`open_url` → 新窗口；`copy` → 剪贴板；`open_panel` → 平台弹层；`dismiss` → 本地隐藏。

## 4. 约定

- API 路由：`GET /api/movo-ui/blocks/{id}` → `{ block }`（含 `response` 顶层字段）；`POST /api/movo-ui/blocks/{id}/actions` body `{actionKey, values?, prompt?}` → `{ block }`；`GET /api/movo-ui/blocks?conversationId=…` → `{ blocks }`；`GET /api/movo-ui/blocks/catalog` → `{ blocks: BLOCK_SPECS }`。
- 交互提交后服务端把 `{actionKey, values, submittedAt}` 写到块的顶层 `response` 字段，`state='submitted'`，`seq+1`；同时把提交值追加到 `payload.followUpPrompt` 对应的对话里由前端负责。
- 工具 `ui_block`（一次一个块，便于每次调用都产生一条 block 指令）：`{ op?: 'upsert'|'remove', block?: BlockEnvelope, blockId?: string }`。upsert 返回 `{ok, blockId, type, state, seq, version, next}`，工具结果携带 `__movo_ui:{type:'block', blockId}`。
- 前端组件位于 `apps/user-web/src/components/blocks/`：`BlockRenderer.vue`（壳与派发）、`ChatBlocks.vue`（轮询/提交/集成）、各族 `XxxBlock.vue`（只渲染与 emit）。
- 组件 props：`{ block: BlockEnvelope }`；emits：`(e:'action', action: BlockAction)`（直接派发动作）与 `(e:'submit', payload: BlockSubmit)`（交互响应）。
- 组件禁止使用 `v-html` 渲染 AI 文本；唯一例外是 `live-preview` 的 `html` 放入无 `allow-same-origin` 的 sandbox iframe（`allow-scripts`）。

## 6. 配置抽屉与提交消息（v1.1 增补）

- `config-drawer`（interaction 族，第 48 个类型）：在对话流中由 `ConfigDrawerBlock` 渲染标准配置卡片（步骤摘要、模板预览缩略图、状态说明与主按钮 `data-config-drawer-open`，点击 emit action `{kind:'open_panel'}` → `ChatBlocks` 调 `requestOpenDrawer(scope, blockId)` 打开对应块的抽屉）；`ChatBlocks` 同时将该块注册到 `drawerRegistry`，由 `ConfigDrawer` 在页面右上角（对话工具条 `#movo-block-drawer-anchor`）显示常驻入口，随时可重新打开；关闭时 emit close → 清除显式请求。抽屉两步：第 1 步模板画廊（`previewUrl` 预览图）与 `optionFields`（比例/分辨率/张数等 select）；第 2 步 `fields` 动态表单。底部「确认并生成」提交 `{actionKey:'submit', values:{templateId, options:{...}, fields:{...}}, prompt}`（服务端记录 `response`，state→submitted，seq/version+1），随后由 ChatBlocks 在回合空闲时把 follow-up + `[块提交] {blockId,actionKey,values}` 发给 Agent。提交后抽屉只读回显；`running/done` 状态可回显 Agent 处理中/已生成。
- `[块提交]` 用户消息由 `BlockSubmissionMessage.vue` 美化：`parseBlockSubmission()` 解析前缀与 JSON（截断容错），`describeBlockSubmission()` 结合被提交块（`fetchMovoBlock`）的 payload 把 templateId/option/字段 id 映射为业务 label（模板名、比例、分辨率、张数、字段标签），渲染“配置提交回执”卡；Agent 收到的原文不变，历史消息也不改。form/choice/confirm/feedback 等块提交同样适用。
- `image` 块多图：`payload.images: [{src, alt?, caption?}]` 时完成态渲染网格（≥2 张），单图仍用 `src`；running 进度/骨架与 failed 状态沿用 `payload.generation`。

## 7. 行程规划确认卡与修订进度卡（v1.2 增补）

- `itinerary-plan`（interaction 族，第 49 个类型）：`pending`（或空 state 且无 response）时可交互；正文按 `payload.plan` 渲染每日行程、路线、导航、实用信息与来源。确认按钮 emit `submit {actionKey:'confirm', values:{decision:'confirm'}, prompt}`（prompt 缺省「我已确认行程规划，请按此计划生成路书。」）；修改按钮在 feedback 去空格非空时 emit `submit {actionKey:'revise', values:{feedback}, prompt}`（缺省「我提交了行程规划的修改意见，请按意见调整后重新给出行程规划。」），空 feedback 显示行内错误。`submitted` 及之后只读，回执条 `data-plan-submitted` 回显 response（revise 回显 feedback）；`revisionNote` 渲染「已按你的意见调整」banner；`plan` 缺失/类型错显示空态。E2E 钩子：`data-itinerary-plan`、`data-plan-day`、`data-plan-item`、`data-plan-route`、`data-plan-nav`、`data-plan-budget`、`data-plan-feedback`、`data-plan-confirm`、`data-plan-revise`、`data-plan-submitted`、`data-plan-error`。
- `revision-request` 增补可选字段 `steps`（自定义阶段，状态 done / running|active / failed / 其余→todo，优先于默认 3 步）、`percent`（0–100 进度条，role=progressbar）、`stage`（当前阶段行，running 时带 spinner）、`commentCount`（「N 条批注」chip）、`artifactId`（done 时渲染「打开新版本」主按钮 `data-revision-open`，emit action `{key:'open', label:'打开新版本', kind:'open_artifact', artifactId, version?}`，version 从 resultVersion 解析）、`title`（可选覆盖）。`status` 缺省回退 `block.state`；旧 payload 行为不变。
## 8. 大纲规划卡与标书模板缩略图（v1.3 增补）

- `outline-plan`（interaction 族，第 50 个类型，`OutlinePlanBlock.vue`）：标书/长文档大纲确认卡。payload 为 `{ title?, subtitle?, templateName?, templateId?, revisionNote?, doc?: { projectName?, purchaser?, bidType?, bidDeadline?, budget?, bidder?, summary? }, sections: [{ id, title, summary, points: string[], score?, words?, required? }], confirmLabel?, reviseLabel?, feedbackPlaceholder?, followUpPrompt?, revisePrompt? }`。正文顶部按 `revisionNote` 渲染「已按你的意见调整：…」banner（`data-outline-revision-note`）；`doc` 有值的字段渲染为概览 chips（项目名称 / 采购人 / 标书类型 / 截止 / 预算 / 投标人），全空则省略；`sections` 按顺序编号（01、02…），每节显示标题、`required` 的「必备」小标、summary、`points` 列表，以及有值时显示的 `score`「N 分」（`data-outline-score`）与 `words`「约 N 字」（`data-outline-words`，千分位）；空 sections 显示「暂无大纲内容」。
  - 仅 `pending`（或空 state 且无 response）可交互：textarea `data-outline-feedback`（aria-label「大纲修改意见」，maxlength 500）+ 次按钮「按意见调整大纲」（`data-outline-revise`）+ 主按钮「确认大纲，开始编写标书」（`data-outline-confirm`），均 `type="button"`，不在 form 内；按钮文案可由 `reviseLabel` / `confirmLabel` 覆盖，placeholder 可由 `feedbackPlaceholder` 覆盖。
  - revise：feedback trim 为空 → 行内 `role="alert"` 错误 `data-outline-error`「请先写下要调整的地方」且不提交；否则 emit `submit { actionKey:'revise', values:{ feedback }, prompt: revisePrompt || '我提交了大纲的修改意见，请按意见调整后重新给出大纲。' }`。confirm：emit `submit { actionKey:'confirm', values:{ decision:'confirm' }, prompt: followUpPrompt || '我已确认标书大纲，请开始编写标书。' }`。组件不本地改状态；500ms 内重复提交被忽略；输入后清除错误。
  - `submitted`/`running`/`done`/`failed`/`expired`/`cancelled` 或存在 `response` 时只读，仍完整显示大纲，并渲染回执 `data-outline-submitted`：revise → 「已提交修改意见，Agent 正在调整大纲…」并回显 feedback；confirm → 「已确认大纲，正在编写标书…」；`done` → 「已完成」；`failed` → 失败提示；`expired` → 已过期提示；`cancelled` → 已取消提示。
  - E2E 钩子：`data-outline-plan`（根）、`data-outline-section`（带 `data-section-id`）、`data-outline-score`、`data-outline-words`、`data-outline-feedback`、`data-outline-confirm`、`data-outline-revise`、`data-outline-submitted`、`data-outline-error`、`data-outline-revision-note`。示例：`buildBlockExample('outline-plan', st)` 覆盖全部 7 个 spec 状态，并额外支持伪状态 `'revise'` / `'submitted-revise'`（`state='submitted'`、`response.actionKey='revise'`、回显 feedback 并带 `revisionNote`）。
- 标书模板预览缩略图（`apps/user-web/public/bid-templates/`，纯手写 SVG 600×800，无脚本/外链）：`bid-gov.svg`（政务会务，深蓝金）、`bid-tourism.svg`（文旅活动，青绿橙）、`bid-eng.svg`（工程咨询，深灰蓝钢青）。后端 `templates.py` 的 `previewUrl` 分别引用 `/bid-templates/bid-gov.svg`、`/bid-templates/bid-tourism.svg`、`/bid-templates/bid-eng.svg`。

## 9. 行程规划改为抽屉 + 右上角配置下拉（v1.4 增补）

- **`itinerary-plan` 不再把整张规划卡铺在对话里**：对话流中由 `ItineraryPlanBlock.vue` 只渲染紧凑的「行程规划」引用卡（`BlockShell` + 计划标题 `data-plan-ref-title`、摘要 chips `data-plan-ref-chip`、状态行 `data-plan-ref-status`、修改意见回显 `data-plan-ref-feedback`、`revisionNote` `data-plan-ref-revision-note`，根 `data-itinerary-plan-ref`），底部主按钮 `data-plan-open`（待确认→「打开行程规划」，已确认→「查看已确认行程」）emit `action {kind:'open_panel'}`；`ChatBlocks` 的 `open_panel` 处理器现在同时接受 `config-drawer` 与 `itinerary-plan`，调用 `requestOpenDrawer(scope, blockId)` 打开对应抽屉。
- 完整的逐日行程、路线/导航/预算/贴士/来源、修改意见输入与「编辑行程」编辑器都在 `ItineraryPlanDrawer.vue`（右侧滑入抽屉，宽 `min(760px, 100vw)`，根 `data-itinerary-drawer` + `data-drawer-state`，关闭按钮 `data-plan-drawer-close`，遮罩 `data-plan-drawer-overlay`，提交错误 `data-plan-drawer-error` + 重试 `data-plan-retry`）；其正文是抽出来的 `ItineraryPlanBody.vue`——原先的内联模板/脚本/样式与全部 E2E 钩子原样保留：`data-itinerary-plan`（正文根，现在只在抽屉里出现）、`data-plan-day`、`data-plan-item`、`data-plan-route`、`data-plan-nav`、`data-plan-budget`、`data-plan-feedback`、`data-plan-confirm`、`data-plan-revise`、`data-plan-submitted`、`data-plan-error`、`data-plan-edit`、`data-plan-editor`、`data-plan-edit-*`、`data-plan-edit-save`、`data-plan-edit-cancel` 等。`openRequest` 非零打开；`ItineraryPlanDrawer` 的 `closeRequest` 非零关闭。`ChatBlocks.onDrawerSubmit` 在 itinerary-plan 的 confirm/revise 提交成功后（`submitBlock` 返回 true）递增 `drawerCloseTick`，抽屉自动关闭，让后续生成进度/新引用卡/产出物露出；提交失败则留在抽屉内显示错误与重试。Esc、遮罩点击、卸载都会解锁页面滚动。
- `drawerRegistry` 的 `DrawerCandidate` 增加 `blockType / label / hint / stateLabel`（纯展示字段，`normalize` 容忍缺失），新增 `drawerCandidatesForScope(scope)`：按 `updatedAt` 降序、`seq` 降序、`blockId` 升序返回该 scope 的全部候选（供下拉使用）。`ChatBlocks.drawerCandidates` 现在发布 `config-drawer` 与 `itinerary-plan` 两种块（用 `drawerTriggerView(block)` 生成 label/hint/stateLabel）；`drawerPresentation.ts` 是纯展示函数：config-drawer → `payload.entryLabel || meta.title || '配置'`，状态文案 待配置/已提交/生成中/已完成/失败/已过期/已取消/出错；itinerary-plan → label 固定「行程规划」，hint 取 `meta.title || meta.subtitle || payload.title`，状态 pending 待确认、submitted 按 `response.actionKey` 区分「已确认 / 已提意见」、running 处理中、done 已完成、failed 失败、expired 已过期、cancelled 已取消。
- 新增 `DrawerTriggerBar.vue`，由拥有当前活动块的 `ChatBlocks` 实例通过 Teleport 挂到 `#movo-block-drawer-anchor`（每屏只有一个）：**1 个候选**时仍是原来的胶囊（`data-config-drawer-trigger`、`data-drawer-state`、`data-drawer-block-type`、`data-drawer-block-id`，label + 状态文案，点击 `open(blockId)`）；**多个候选**（同一会话出现多个配置抽屉，如「路书配置」已提交 + 「行程规划」待确认）时变成「配置 N」下拉按钮（`data-drawer-menu-trigger`，仍带 `data-config-drawer-trigger` / `data-drawer-state`=活动块状态 / `data-drawer-count`），点击展开 `data-drawer-menu`（role=menu），每项 `data-drawer-menu-item="<blockId>"` + `data-drawer-block-type` + `data-drawer-state`，显示 label、状态 pill 与 hint，当前活动项带 `aria-checked` 与勾选；点选 → `emit('open', blockId)` → `requestOpenDrawer(scope, blockId)`；菜单 Teleport 到 body（`position: fixed`，按按钮 rect 右对齐），支持 Esc、点击遮罩、滚动/候选数变化时关闭，焦点回到按钮。
- `ConfigDrawer.vue` 不再自己渲染右上角 trigger（删除 trigger Teleport、anchorReady/triggerRef 与 `.cfg-trigger*` 样式），只保留右侧抽屉 panel；`ChatBlocks` 模板改由 `DrawerTriggerBar` 统一渲染入口，并按 `activeDrawerBlock.type` 渲染 `ConfigDrawer` 或 `ItineraryPlanDrawer`（key 分别 `cfg:<id>` / `plan:<id>`，共用 `openRequest`、`submitting`、`submitError`、`onDrawerSubmit`、`onDrawerClosed`）。
- `BlockRenderer` 新增 `context?: 'chat' | 'gallery'`（默认 `chat`）：`chat` 下 `itinerary-plan` 渲染引用卡；`BlockGallery.vue` 的两处预览传 `context="gallery"`，仍渲染完整的 `ItineraryPlanBody`（含编辑器/提交事件日志），保证陈列墙能看到专业完整形态。
- 纯逻辑测试 `apps/user-web/tests/drawer-trigger.test.ts`（8 条）：drawer 类型判定、config-drawer / itinerary-plan 的 label / hint / stateLabel 映射（含 confirm / revise）、缺失值回退、非 drawer 块与无 id 返回 null、`drawerCandidatesForScope` 的排序（updatedAt→seq→blockId）、scope 隔离、重发布 / withdraw。
