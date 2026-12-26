# 团队出行方案比选（group-trip-desk）· T-0101 工单 #4 第四个真实业务

> 只用「模板 + 配置 + HTML + mock 服务」，**不改平台代码**（`services/` / `apps/` / `deploy/` 一行没动）、不写 DSH 插件（`pluginIds: []`）。
> 把一句出行想法变成一张可提交的「确认出行需求」内联表单 → 异步生成进度卡 → 三套方案比选组件（`custom.tripOptions`）→ 用户点「选择此方案」后由 `trip_confirm` 产出「出团确认书」artifact。
> 对照的模板文档：[`../business-template/README.md`](../business-template/README.md) §5 / §6 / §7 与 [`CHECKLIST.md`](../business-template/CHECKLIST.md)；同一模板的另外三个实例：[`complaint-demo`](../complaint-demo/README.md)（表单 + job + artifact）、[`poster-demo`](../poster-demo/README.md)（表单 + job + 自定义结果组件）。

## 1. 文件

| 文件 | 作用 |
|---|---|
| `agent-config.mjs` | Agent 配置的纯函数：key/name、4 个 external HTTP 工具定义（`toolDefinitions`）、`compiledToolName`、`buildPages`（trip-form + trip-options + actions）、`buildFlows`（4 步）、`buildUiBindings`、`buildTripAgentConfig`、`renderInstructions`、`evaluateBindings` / `renderUiTemplate` / `containsMovoUi`（离线复刻运行时语义） |
| `instructions.md` | 给模型的业务指令：主流程、`revise` / 对话改需求分支、问答不重生成、催促与失败边界、禁止输出 `__movo_ui` / JSON 指令 / 编造价格；`{{OPEN_FORM_TOOL}}` 等占位符由 setup 替换 |
| `trip-form.html` | 「确认出行需求」内联表单（自包含、inline CSS/JS、无外链）：`data-bind` 字段、`movo:form-ready` / `movo:form-init` 预填、`movo:form-submit {pageId, action, values, labels}`（中文 labels）、必填校验、提交后禁用防重、再次 init 可恢复。无 `file` 字段 |
| `trip-options.html` | 自定义组件「三套方案比选卡」（自包含、responsive 3 列 → ≤600px 1 列）：方案名 / 人均价 `¥N/人` / 天数 / 亮点 / 逐日行程 / 含项 / 不含项；每张卡一个主按钮 `emit('choose',{optionId})`；底部「再改一改」文本框 + 按钮 `emit('revise',{instruction})`；加载上报 `movo:component-ready`、监听 `movo:component-init`（`e.data.data`）；`MovoComponent.emit` Promise 成功/失败恢复、busy/locked 防重、提示区、全部动态文本 `textContent` |
| `mock-service.mjs` | 业务 mock（纯 `node:http`，零依赖，默认端口 **17894**）：`/health`、`/api/trip/open-form`、`/api/trip/propose`、`/api/trip/options`、`/api/trip/confirm`；内存 ticket 状态；8 阶段进度推送（真实 Job 机制）；3 套方案生成 + feedback 改版；自包含出团确认书 HTML |
| `setup.mjs` | 一键 live setup：health → 工具 upsert（`/admin-api/api/tools`，POST 后 PATCH active）→ 算编译名 → Agent 建/更新 + publish → 读回校验（含 **actions 元数据**）→ 公共 `interaction-pages` / `ui/manifest` 探测（含 **page.actions**）→ 业务冒烟 → 写 `dist/setup.json`；任何平台能力缺失直接失败、不降级 |
| `selftest.mjs` | 离线自检（不需要运行栈 / 模型 / tokens）：语法、配置、actions 契约、HTML 静态、node:vm DOM 无头测试（表单 / 组件）、mock 端到端（自起随机端口 + 假 MOVO Job 网关、8 阶段进度、404 重试、403 不重试、pending / waitSeconds、feedback 改版、错误码、无 `__movo_ui`、HTML 转义） |
| `e2e-smoke.mjs` | 对**运行中的 mock**（默认 `http://127.0.0.1:17894`）做真实 HTTP 业务冒烟：open_form → propose → options → confirm → feedback 改版 → 边界；用 `x-mock-no-push:1` 避免往运行中的 gateway 推送内存 ticket |
| `.gitignore` | 忽略 `dist/*.log`、`dist/*.pid`、`node_modules/`（`dist/setup.json` 是最新一次 live setup 的结果，随业务资产入库，和 complaint-demo 相同） |

> live setup 的完整发布依赖本轮新栈的 **pages actions 支持（T-0101 F1）**：admin-api 校验/存储/读回 `actions` + chat-api 公共 `interaction-pages` 输出 `actions`。旧镜像（`9908489` 之前）没有这些；`setup.mjs` 会在 `componentActionsFrozen` 或 `publicPageActions` 失败并提示，**这是预期，不是本目录要修的业务问题**。详见 §7。

## 2. 快速开始（宿主机，PowerShell）

`node` 用 DSH 自带运行时（路径按本机）：

```powershell
$node = 'D:\develop\dsh\resources\runtime\primary-runtime\dependencies\node\bin\node.exe'
$demo = 'D:\movo-poc\movo\scripts\trip-demo'
$poc  = 'D:\movo-poc\poc\t101-trip-selftest'

# 1) 启动 mock 业务服务（前台；默认 0.0.0.0:17894；可 PORT=... 覆盖）
& $node "$demo\mock-service.mjs"

# 2) 另开终端：离线自检（不依赖 mock 在跑、不联网、不需要 tokens）
& $node "$demo\selftest.mjs" > "$poc\selftest.log" 2>&1

# 3) 对运行中的 mock（17894）做业务冒烟
& $node "$demo\e2e-smoke.mjs" > "$poc\e2e-smoke.log" 2>&1

# 4) live setup（需要 mock 在跑 + tokens 文件 + 已重建/部署的新栈）
& $node "$demo\setup.mjs"
```

`setup.mjs` 环境变量：`MOVO_BASE_URL`（默认 `http://localhost:3000`）、`MOVO_TOKENS`（默认 `D:/movo-poc/poc/tokens.json`，含 `adminToken` / `userToken`）、`MOVO_MOCK_PUBLIC_URL`（工具配置里 runtime host 视角，默认 `http://host.docker.internal:17894`）、`MOVO_MOCK_HOST_URL`（脚本直连，默认 `http://127.0.0.1:17894`）、`MOVO_TRIP_SETUP_OUT`（默认 `scripts/trip-demo/dist/setup.json`）。成功打印 `SETUP OK (no degradation)` 并写 `dist/setup.json`（只含工具 id/编译名/agent 摘要/check/冒烟结果，**不写 token**）。

`mock-service.mjs` 环境变量：`PORT`（默认 17894）、`HOST`（默认 0.0.0.0）、`MOVO_GATEWAY_URL`（默认 `http://localhost:3000`）、`MOVO_JOB_PUSH=0`（关闭真实推送；不传则真实推送）、`MOVO_PUSH_INITIAL_DELAY_MS`（默认 1800）、`MOVO_PUSH_STEP_MS`（默认 650）、`MOVO_PUSH_MAX_ATTEMPTS`（默认 15）、`MOVO_PUSH_RETRY_MS`（默认 500）。

> 停止 mock：前台 Ctrl+C；后台进程按 PID 结束。**不要**在自检中 kill 别人的 17890 / 17892 / 17893 服务。

## 3. Agent 配置（`agent-config.mjs` 导出，`setup.mjs` 发布）

- `key`：`group-trip-desk`；`name`：`团队出行方案比选`；`pluginIds: []`；`toolAllowlist` 只含 4 个**编译名** `askai_http_<safe(name)>_<sha256("http:{tool_id}:{name}")[:10]>`（由 setup 建工具后按返回的 `id` 计算，**不是**展示名）。
- 4 个 external HTTP 工具（`type:"http"`，`POST`，`authType:"none"`，mock 地址 `http://host.docker.internal:17894`）：

| 展示名 | 路径 | 关键入参（`location: Body`） | 返回（业务 JSON） |
|---|---|---|---|
| `trip_open_form` | `POST /api/trip/open-form` | `requirement?`（用户原话）+ 可选已知字段（departureCity…interests） | `{ok:true, title:"确认出行需求", pageId:"trip-form", formData:{…预填}, source:{used}, message}` |
| `trip_propose` | `POST /api/trip/propose` | `form?`（`[交互页提交]` 的 values，推荐原样）、或 `requirement?`；可选 `feedback?`（用户修改要求原文）、`previousTicketId?` | `{ok:true, ticketId, callbackToken, jobTitle:"方案生成进度", title:"出行方案生成中", version, previousTicketId, feedback, percent, stage, …}` |
| `trip_options` | `POST /api/trip/options` | `ticketId`（必填）、可选 `waitSeconds?`（0–25，建议 25，长轮询）、`feedback?`（仅回显） | 未完成：`{ok:false, pending:true, message:"方案生成中，请稍候", percent, stage, …}`；完成：`{ok:true, ticketId, title:"出行方案比选", subtitle, options:[A/B/C], version, feedback, days, people, message}` |
| `trip_confirm` | `POST /api/trip/confirm` | `ticketId`（必填）、`optionId`（必填，A/B/C；大小写不敏感） | `{ok:true, ticketId, optionId, optionName, title:"出团确认书 · <方案名>", summary, html, total, pricePerPerson, people, generatedDate, …}`；未知 ticket / option → **HTTP 400** `{ok:false, code, error, message}` |

`trip_options` 的 `waitSeconds` 是本业务为了让**不自动唤醒模型**的 Job 机制可用而加的可选长轮询（见 §5）；`previousTicketId` 只用于版本递增（`version = 上一版 + 1`），`feedback` 才是改版的真正输入。

### 3.1 pages

| id | kind | display | 内容 |
|---|---|---|---|
| `trip-form` | `form` | `inline` | `html` = `trip-form.html`；`ttlSeconds: 1800`；`schema.fields[]`（用 `name` 不是 `id`）：`departureCity text*`、`destination text`、`startDate date*`、`days number*`、`people number*`、`budget number`、`interests checkbox`（options: 自然风光 / 温泉康养 / 人文古迹 / 美食体验 / 亲子）、`notes textarea`；**无 `file` 字段** |
| `trip-options` | `component` | `inline` | `html` = `trip-options.html`（无 schema / ttl）；**`actions` 元数据**见 §3.3 |

### 3.2 uiBindings（全部 `when:"$.ok"`；字段名是运行时的真实字段）

```jsonc
// trip_open_form → 内联表单（data 整值引用 $.formData）
{ "type": "open_form", "pageId": "trip-form", "title": "$.title", "data": "$.formData" }

// trip_propose → Job 进度卡（jobId / pushToken；公开视图会剥离 pushToken）
{ "type": "job", "jobId": "$.ticketId", "pushToken": "$.callbackToken", "title": "$.jobTitle" }

// trip_options → 自定义比选组件（custom.* 必须带 componentId；data 每个叶子是 $. 路径）
{ "type": "custom.tripOptions", "componentId": "trip-options", "title": "$.title",
  "data": { "ticketId": "$.ticketId", "title": "$.title", "subtitle": "$.subtitle",
            "options": "$.options", "version": "$.version", "feedback": "$.feedback" } }

// trip_confirm → Artifact 出团确认书（html/summary 必须放在 data 里；顶层 html 是错的）
{ "type": "artifact", "title": "$.title", "data": { "html": "$.html", "summary": "$.summary" } }
```

`ok:false`（pending / invalid_request / not_found）时 `when:"$.ok"` 为假 → 运行时跳过 UI，不产出新卡（`selftest.mjs` 用 `evaluateBindings` 验证）。

### 3.3 `trip-options` 的 `actions` 元数据（T-0101 F1）

```jsonc
"actions": [
  { "name": "choose", "label": "选择此方案", "fields": { "optionId": "方案" } },
  { "name": "revise", "label": "再改一改", "fields": { "instruction": "修改要求" } }
]
```

- 只有 `kind:"component"` 页可以声明 `actions`；`trip-form` **没有** `actions`。
- 约束（admin-api `_validate_page_actions`）：数组 ≤20；`name` 匹配 `^[A-Za-z][A-Za-z0-9_.:-]{0,63}$` 且唯一；`label` 非空 ≤60；`fields` 为 object ≤30 键，key 非空字符串 ≤64、value 非空字符串 ≤120；只允许 `name` / `label` / `fields` 三个键。
- `name` 必须与组件实际 `emit` 的 action（`choose` / `revise`）和 instructions 里约定的 `[组件操作].action` 一致；`fields` 的 key 与组件 emit 的 `data` 字段一致（`optionId` / `instruction`），value 是给宿主渲染的友好字段名。
- 新栈的公共 `GET /askai-api/api/interaction-pages[/trip-options]` 的页元数据会带 `actions`；用户点组件按钮后，消息流里的 `[组件操作]` 会被渲染为友好的动作卡片（展示组件 title + 动作 label + 字段 label）。
- 组件 HTML **仍可**自带按钮样式与 emit 逻辑（当前实现就是这样，`MovoComponent.emit` 是真正的点击闭环）；`actions` 是给宿主/消息流的元数据。两者必须同名同字段，避免「元数据写了 A、按钮 emit 了 B」。

### 3.4 flows（唯一一条，4 步）

```jsonc
[{
  "id": "trip",
  "title": "团队出行方案比选",
  "steps": [
    { "type": "open_form", "pageId": "trip-form", "title": "确认出行需求" },
    { "type": "job", "title": "生成备选方案" },
    { "type": "custom", "componentId": "trip-options", "title": "比选方案" },
    { "type": "artifact", "title": "出团确认书" }
  ]
}]
```

- `custom` 步骤本轮必须有 `componentId`（F1 新校验；`pageId` 只是历史别名，不写）。
- 走查链路：`open_form` 提交后 done → `job` 收到最终 100% `done` 推送后 done → `custom.tripOptions` 指令成功渲染后 done → `trip_confirm` 的 `artifact` 才过门禁。
- 「再改一改」会再次 `trip_propose`（新 ticket）+ `job` 指令；同一会话里已完成的 flow 按现有语义复用，继续放行新的 job / custom 指令。

## 4. mock 业务服务契约（`mock-service.mjs`）

- **纯内存状态**：`tickets: Map<ticketId, {form, feedback, version, options, percent, stage, status, done, progressLog, …}>`。服务重启后旧 ticket 消失 → `trip_options` 返回 `{ok:false, code:"not_found"}`、`trip_confirm` 返回 HTTP 400；按 instructions 重走「生成 → 取方案」即可。
- `GET /health` → `{ok:true, service:"trip-demo-mock", port, pushEnabled, gatewayBaseUrl, jobs, interests}`。
- `POST /api/trip/open-form`：从 `requirement` 文本里用关键词/正则抽取（出发城市、目的地、出发日期、天数、人数、人均预算、兴趣）；也可直接传字段（显式字段优先）。抽不到的用安全默认：上海 → 杭州、3 天、4 人、预算 2000、出发日期 = 今天 + 7 天（YYYY-MM-DD）。返回 `formData` 的 shape 与 `trip-form` 的 schema 字段一致，`interests` 是字符串数组（值 = 标签）。
- `POST /api/trip/propose`：有 `form` 用 form（严格校验：缺出发城市 / 日期无效 / 天数或人数非 1–30 / 1–60 的整数 → `{ok:false, code:"invalid_request", fields:[{field,message}]}`，HTTP 200）；无 form 但有 `requirement` 才抽取。生成 ID：`ticketId = trip-YYYYMMDD-<8 位大写 hex>`、`callbackToken = cbt_<32 hex>`。`x-mock-no-push: 1` 或 `pushEnabled=false` 时立即把 8 阶段走完并 finalize（响应里 `percent` 仍固定为 0，进度以推送/查询为准）。
- **进度推送**（真实机制，和 poster/complaint mock 相同）：
  - `POST {gatewayBaseUrl}/askai-api/api/jobs/{ticketId}/progress`，Header `x-movo-job-token: <callbackToken>`，`content-type: application/json`；
  - body `{status:"running"|"done", percent, stage, title:"方案生成进度", detail:{code, ticketId, revision, days, people, optionsReady, mock:true}}`；
  - 8 阶段 / 进度：5 收集需求 → 18 筛选目的地 → 32 比较交通 → 46 匹配酒店 → 60 组合行程 → 74 核价 → 88 生成方案 → 100 完成（`status:"done"`、`detail.optionsReady:true`）；
  - 首次推送前延迟 `initialDelayMs`（默认 1800ms，等 job 在 MOVO 注册），每步间隔 `stepMs`（默认 650ms）；404 / 5xx / 网络错误重试最多 15 次 × 500ms；**403 不重试**；只有最终 `done` 推送成功才 `finalize`（把 ticket 置 done / percent 100），失败也最终 finalize 但记 `pushIncomplete: true` 并写日志（业务闭环可继续）。
  - 完成前 `trip_options` 不返回方案：`{ok:false, pending:true, message:"方案生成中，请稍候"}`；完成后才可读。
- `POST /api/trip/options`：`ticketId` 必填；`waitSeconds` 0–25 时服务端最多轮询等这么久（建议 25）；`feedback` 只回显不触发生成。完成后返回 3 套 `options`：
  - `{id:"A"|"B"|"C", name, pricePerPerson, days, tagline, highlights[4], itinerary:[{day,title,summary}], included[], excluded[]}`；
  - 另带 `title:"出行方案比选"`、`subtitle`、`version`、`feedback`、`days`、`people`、`requestedAt`、`generatedAt`、`message`。
  - 主题来自 `interests`（priority：温泉康养 > 亲子 > 美食体验 > 人文古迹 > 自然风光 > 经典）；每套有不同的名字/亮点/逐日安排/含不含项，价格 `days × [520,620,720] + 主题加价 + 调整加价`（取整到 10），有人均预算（`form.budget` 或 feedback 解析出的预算）时把最高价等比压到预算内。
- **feedback 真的改方案**（`buildTripOptions({form, feedback, version})`）：
  - 「温泉」→ 主题切到温泉康养（或保留原兴趣主题但亮点/行程体现温泉要求）；「第 N 天 … 温泉」/「最后一天」→ 那一日的 `itinerary[day-1]` 改成「温泉体验 · 泡汤放松」，亮点出现「第 N 天温泉体验」；
  - 「预算 / 便宜 / 省钱 / 性价比 / 实惠」+ 数字（如「降到 1200」「预算 1200」）→ 以该数为上限，三套价格都 ≤ 上限并整体下降，名字带「（轻预算版）」，亮点「人均预算控制在 ¥1,200 以内」，前 `min(2,days)` 天标「轻预算」；
  - 「美食 / 亲子 / 自然 / 人文」等主题词 → 主题切换，名字带「（<主题>版）」，亮点/行程带「已按要求调整为…」；
  - 认不出的泛化要求（「行程轻松一点，别太赶」）→ 名字带「（定制版）」，亮点「已按你的修改要求优化安排」，第 2 天行程说明里带上用户要求原文片段；
  - 每次修改都生成**新 ticketId**（`version` 由 `previousTicketId` 决定递增：1 → 2 → 3 …），`trip_options` 返回新的一版三套方案；旧 ticket 仍可被 `trip_confirm` 使用（按各自版本）。
- `POST /api/trip/confirm`：`ticketId` + `optionId`（大小写不敏感）；成功返回 `title: "出团确认书 · <方案名>"`、`summary`（`出发 → 目的地 · N 天 M 晚 · K 人 · 人均 ¥X · 合计 ¥Y`）、`html`、`total = people × pricePerPerson`、`optionName`、`generatedDate` 等。**确认书 HTML**：自包含（inline CSS，无 `<script>`、无 `<link>`、无 `<iframe>`、无外链、无 `http(s)://`、无 `src=` / `href=`）；含出团方案标题、需求事实（出发/目的地/日期/天数/人数/人均预算）、亮点、逐日行程（`D1…Dn` 标题 + 说明）、报价（人均 / 人数 / 预估总价）、费用包含 / 费用不含、出行提示（温泉 / 亲子会追加提示）、注意事项、「本确认书为意向确认，信息以签约时为准。」、生成日期。所有动态文本（包括来自表单的自由文本）一律 HTML 转义。
- 错误：未知 ticket / 未知 option / 未完成（pending）时 `trip_confirm` → **HTTP 400** `{ok:false, code:"not_found"|"pending", error:"…", message:"…"}`；`trip_options` 未知 ticket → HTTP 200 `{ok:false, code:"not_found", …}`；`trip_propose` 参数不全 → HTTP 200 `{ok:false, code:"invalid_request", fields}`；请求体非法 JSON / 过大 → 400。所有业务 JSON（含错误）**不含 `__movo_ui`**，确认书 HTML 也不含该字符串。
- 入参兼容：body 顶层字段直传；也兼容运行时可能的 `{arguments:"<json 字符串>"}` / `{args:{…}}` / `{input:{…}}` / `{params:{…}}` 包裹（`unwrapArgs`）。`form` 还接受 `values` / `formData` 别名。

## 5. 编排要点：中途自定义组件选择 → 后续 artifact

这段是第 4 个业务相对前三个新增的经验，已同步写进 [`../business-template/README.md`](../business-template/README.md) §5.5 / §5.6 与 CHECKLIST 6b：

1. **四步 flow**：`open_form(trip-form)` → `job` → `custom(componentId=trip-options)` → `artifact`。`custom` 步骤本轮必须写 `componentId`；`artifact` 在 `trip_confirm` 的工具结果里靠 `uiBindings` 的 `data.html` / `data.summary` 物化。
2. **组件选择驱动后续工具**：比选卡每个按钮 emit `choose`（`{optionId}`）→ 宿主把 `[组件操作] {"componentId":"trip-options","action":"choose","data":{"optionId":"B"}}` 作为用户消息发回 → instructions 规定模型**只能**用当前卡最近一次 `trip_propose` 的 `ticketId` + `data.optionId` 调 `trip_confirm`；没有选方案不能出确认书。`revise` 则回到 `trip_propose`（`feedback=data.instruction`、`previousTicketId=当前 ticketId`、`form=最近一次提交的 values`）→ 新 ticket → 进度 → 新比选卡；旧卡不再有效。
3. **actions 元数据**（§3.3）与组件 emit 保持一致，宿主才能把 `[组件操作]` 渲染成友好动作卡片；`actions` 只允许出现在 `kind:"component"` 的 page。
4. **Job done 不自动唤醒模型**：现有平台在 job 到 done 时只标 flow step，不会自动再发一轮模型回合。所以 `trip_options` 带 `waitSeconds`（0–25）长轮询：模型在 `trip_propose` 后**立刻** `trip_options(ticketId, waitSeconds:25)`，大多数情况下单个调用即等到结果；返回 `pending:true` 时再带 `waitSeconds:25` 重试（instructions 约定最多再试 2 次），仍 pending 就请用户说「继续」再取。这样既不用 webhook 唤醒模型，也不让模型空转/抢跑。
5. **feedback 分支的体验**：`trip_propose` 返回新 `ticketId` → 新 `job` 卡进度 → `trip_options` 新数据 → 新一张 `custom.tripOptions` 卡（`version` 递增、卡片元信息显示「第 N 版」+ 调整要求片段）；instructions 明确要求「修改后的比选卡才是当前有效版本」，避免旧卡选错。
6. **问答不重生成**：用户问某方案含什么 / 为什么推荐 / 预算多少 → 直接用已有的 `trip_options` 结果（或已展示的确认书）回答，不调用 `trip_propose` / `trip_options`；数据缺失才可只读重取一次。

## 6. 验收要点（E2E）

**主流程（重建后的新栈，真实浏览器）**
1. 对话说需求（如「6 个人从上海出发去杭州玩 4 天，人均预算 3000，想泡温泉和吃美食，2027-01-09 出发」）→ 模型调 `trip_open_form(requirement)` → 内联 `trip-form` 出现并预填 `formData`（上海/杭州/2027-01-09/4/6/3000/温泉康养+美食体验）；模型给一句中文引导，不逐项追问。
2. 用户核改表单并点提交 → `[交互页提交]`（`pageId=trip-form`，values 含 interests 数组）→ 模型调 `trip_propose(form=values)` → `payload.ui` 出现 `job` 指令、进度卡 8 阶段 5→100（`收集需求…完成`，真实 SSE 抽帧/轮询验证）、工具业务 JSON 无 `__movo_ui`。
3. 模型立刻调 `trip_options(ticketId, waitSeconds:25)`：未完成返回 pending → 重试；完成后 `payload.ui` 出现 `custom.tripOptions` 指令（`componentId=trip-options`，data 为 `options/version/feedback…`）→ 内联比选卡 3 列（窄视口 1 列），三张卡各自方案名、`¥N / 人`、天数、亮点、逐日行程、含/不含项完整。
4. 点某张卡「选择此方案」→ `[组件操作] {componentId:"trip-options", action:"choose", data:{optionId:"B"}}` → 模型调 `trip_confirm(ticketId, "B")` → `payload.ui` 出现 `artifact` 指令 → 「出团确认书 · <方案名>」卡片/右侧可打开；标题、逐日行程、报价（人均 + 总价 = 人数 × 人均）、含/不含、出行提示、注意事项、意向确认声明、生成日期齐全；随后 1–2 句中文总结。**`trip_confirm` 之前不能出 artifact**。
5. 再点「再改一改」/在对话里说「第三天改成温泉，人均预算降到 1200」→ `revise`（或模型直接处理对话要求）→ `trip_propose(form, feedback, previousTicketId)` → 新 ticket → 进度卡 → `trip_options` → **新的**比选卡（名字带「（轻预算版）」、三套价格 ≤1200 且低于初版、亮点出现「第 3 天温泉体验」「人均预算控制在 ¥1,200 以内」、第 3 天行程改为温泉体验）；选新卡一套 → 确认书也是新版（`html` 与初版不同）。

**分支 / 问答**
- 问「B 含什么 / 为什么推荐 A / 总价多少」→ 直接基于已有方案回答，不调用生成工具、不编造价格；总价 = 人均 × 人数。
- `revise` 指令成功 → 按钮恢复可点、提示「已发出修改要求…」，随后出现新卡；失败 → 提示错误、按钮恢复；空输入时「再改一改」禁用。
- 用户没填表就要确认书 → 模型先让填/提交表单；没选方案就要确认书 → 模型先请用户选一套；对话里说「选 B / 第二套」也可按当前卡 A/B/C 对应 `optionId` 调确认书。
- 生成中用户催 → 模型按 pending 重试/请用户说「继续」，不编造；`ticketId` 过期 / 未知 → 重走 propose → options；生成失败 → 如实说明并可重试。

**边界（selftest / e2e-smoke 已覆盖）**
- `trip_confirm` 未知 ticket、未知 option、未完成 → HTTP 400 JSON `{ok:false,error}`（模型会收到工具错误，不回 artifact）；`trip_options` 未知 ticket → `{ok:false, code:"not_found"}`；`trip_propose` 缺必填 → `invalid_request` + `fields`。
- 所有 mock 响应（含错误、确认书 HTML）无 `__movo_ui`；确认书自包含无脚本/外链；表单自由文本里的 `<img ...>` / `<script>` 在确认书里被转义为文本。
- 8 阶段进度值/顺序、404 重试、403 不重试、仅 `done` 推送成功才 finalize、`pushIncomplete` 兜底；`waitSeconds` 长轮询。
- 组件无头 DOM：init 渲染 3 卡、`choose`/`revise` emit 的 action 与 payload、busy 防重入、成功后锁定与下次 init 恢复、失败提示与按钮恢复、空输入禁用、textContent 防注入、无 `MovoComponent` 时回退 `movo:component-action`。
- 表单无头 DOM：预填 `prefill`/直接 data、checkbox 多选、必填与范围校验、提交 `values` 类型（days/people/budget 为数字，interests 为数组）与中文 `labels`、防重复提交、再次 init 重置。

> 离线自检与业务冒烟**不能**替代真实浏览器 + 真实模型的 E2E：对话触发/工具调用、页面 iframe 沙箱、真实 SSE、`[组件操作]` 回传、`actions` 动作卡片渲染都要在新栈 E2E 里由 verifier 验证。上述链路已在 T-0101 验收中由真实新栈 E2E 覆盖（`D:\movo-poc\poc\t101-evidence\SUMMARY.md`、`result.json` 89/89）；离线自检仍不能替代它们。

## 7. 已知限制 / 与旧栈关系

- **旧运行栈（9908489 镜像）没有 pages actions 校验/输出**：admin 读回不会保留 `actions`，公共 `interaction-pages` 也不带 `actions`。因此 `setup.mjs` 的完整发布（含 actions）**必须在本轮新栈（已重建部署）上跑**；脚本在 `componentActionsFrozen` / `publicPageActions` 失败时会明确提示「需要本轮新栈 pages actions 支持…不得降级」。本目录的自检（`selftest.mjs`）与业务冒烟（`e2e-smoke.mjs`）不依赖新栈、已真实通过；live setup 与浏览器 E2E 在旧栈上未验证、也不为兼容旧栈删 `actions`。
- **mock 为演示数据**：目的地只有通用模板（城市名 + 主题模板），价格是规则算式（`days × 档位 + 主题/调整加价`，预算上限时按比例下压），不是真实供应商报价；**金额仅供参考**。确认书里已写明「本确认书为意向确认，信息以签约时为准」。
- 自然语言抽取只是关键词/正则（不是 NLP）；`requirement` 里没识别出的字段用默认值，预填后可让用户在表单里改。`feedback` 只识别文中列出的主题 / 预算 / 温泉日 / 泛化要求，复杂修改（改酒店、改航班等）会走「定制版」行为（改写名字/亮点/行程说明，不改变结构）。
- ticket 状态在内存里，mock 重启即失；并发/持久化/鉴权均不在演示范围。`trip_open_form`/`trip_options` 不回传 `callbackToken`（只有 `trip_propose` 返回，供 `uiBindings` 的 job.pushToken 使用）。
- `trip_options` 的 `waitSeconds` 是最长 25 秒（工具 `timeoutSeconds: 45` 留余量）；若 mock 推送失败（`pushIncomplete`）仍会在本地生成完成后返回 ok，真实 E2E 以进度卡最终状态为准。
- 当前工作区里本轮只新增 `scripts/trip-demo/**` 并增补 `scripts/business-template/README.md` / `CHECKLIST.md`；**未**修改 `services/` / `apps/` / `deploy/`，未 `git add` / `git commit`（由 lead 统一提交）。

## 8. 与票面的偏差 / 增补

- 工单说 `trip_options` 入参 `ticketId`（+可选 feedback）。实现额外加了可选 `waitSeconds`（0–25 长轮询）与 `feedback` 只回显：原因见本节第 4 条（当前平台 job done 不会自动唤醒模型；poster 已有 `waitSeconds` 先例）。
- `trip_propose` 额外接受 `previousTicketId`（版本递增）、`requirement`（无表单时按需求要点抽取）；`trip_open_form` 除 `requirement` 外也接受已知字段直接预填。这些是向后兼容的可选入参，不影响工单约定的调用方式。
- `trip_options` 返回体除了工单列的 `{ok,ticketId,title,options}` 外还有 `subtitle/version/feedback/days/people/message/requestedAt/generatedAt`，用来驱动卡片标题、版本条与反馈 chip；`trip_confirm` 额外返回 `optionName/total/pricePerPerson/people/generatedAt/generatedDate` 便于断言与总结。
- `trip_confirm` 对「未完成」也返回 HTTP 400（与未知 ticket/option 一致），而非 200 业务错误；instructions 已教模型：选方案后若遇错先重新 `trip_options`。
- `uiBindings` 的字段名按平台实际校验器写成 `job.jobId/pushToken` 与 `artifact.data.html/summary`（工单正文里的口述形状以 `movo_ui.protocol.normalize_directive` / admin `_validate_ui_bindings` 为准）；`trip-options.html` 仍由组件自己 emit，`actions` 是新增的宿主元数据，不替代 emit。

## 9. 自检与证据（本目录交付时）

- `node --check scripts/trip-demo/*.mjs`：全部 0（`selftest.mjs` 也把这一步作为第一组检查）。
- `selftest.mjs`：**174 passed, 0 failed**（日志 `D:\movo-poc\poc\t101-trip-selftest\selftest.log`）。
- `e2e-smoke.mjs` 对 17894 运行中 mock：**13/13 PASS**（日志 `D:\movo-poc\poc\t101-trip-selftest\e2e-smoke.log`）；外部日志 `mock-17894.log` / `mock-17894.err.log` 均为空（后台启动时 stdout 重定向未落盘），是否在跑以 `GET http://127.0.0.1:17894/health` 返回 `{"ok":true,"service":"trip-demo-mock",…}` 为准（端口 17894 监听 0.0.0.0，PID 以实际进程为准）。
- 纯 HTML 静态 / 无头渲染冒烟已在 `selftest.mjs` 的 D/E 组覆盖（无 jsdom 可用 → 用 `node:vm` + 最小 DOM shim，不安装依赖）。
- 旧栈（9908489 镜像）不支持 pages actions，无法完整发布含 actions 的配置；已在重建的新栈上跑通：`setup.mjs` → `SETUP OK (no degradation)`（group-trip-desk publishedVersion 2，31 checks，`dist/setup.json` 入库；证据 `D:\movo-poc\poc\t101-evidence\trip-setup.{log,json}`），真实浏览器 + 真实模型 E2E 由 `overlay-verify/t101-compose-e2e.mjs` 覆盖（89/89；`D:\movo-poc\poc\t101-evidence`）。
