# 标书编制助手（bid-desk）· T-0103 工单 #13（scripts/bid-demo）

> 只用「模板 + 配置 + HTML + mock 服务」，**不改平台代码**（`services/` / `apps/` / `deploy/` 一行没动）、不写 DSH 插件（`pluginIds: []`）。
> 把一句投标想法变成一张可提交的「确认投标需求」内联表单 → 标书编制进度卡 → **投标审校看板**（`custom.bidReview`）→ 用户确认审校后由 `bid_assemble` 产出逐章「投标书（技术标）」artifact；「需要修改」则回到 `bid_propose` 出新版本。
> **所有数据均为 mock 演示数据，仅用于流程演示，不构成真实投标或法务意见。**
> 对照模板：[`../business-template/README.md`](../business-template/README.md) §5.5 / §5.6 / §6 / §7 与 [`CHECKLIST.md`](../business-template/CHECKLIST.md)；同模板实例：[`trip-demo`](../trip-demo/README.md)（最接近的范例：form → job → custom → artifact）、[`complaint-demo`](../complaint-demo/README.md)、[`poster-demo`](../poster-demo/README.md)。

## 1. 文件

| 文件 | 作用 |
|---|---|
| `agent-config.mjs` | Agent 配置的纯函数：key/name、4 个 external HTTP 工具定义（`toolDefinitions`）、`compiledToolName`、`buildPages`（bid-form + bid-review + actions）、`buildFlows`（4 步）、`buildUiBindings`、`buildBidAgentConfig`、`renderInstructions`、`evaluateBindings` / `renderUiTemplate` / `containsMovoUi`（离线复刻运行时语义） |
| `instructions.md` | 给模型的业务指令：主流程、`confirm` / `revise` 分支、对话改需求、问答不调工具、催促与失败边界、禁止输出 `__movo_ui` / JSON 指令 / 编造资质业绩；`{{OPEN_FORM_TOOL}}` 等占位符由 setup 替换 |
| `bid-form.html` | 「确认投标需求」内联表单（自包含、inline CSS/JS、无外链）：8 个 `data-bind` 字段（含 2 个 select）、`movo:form-ready` / `movo:form-init` 预填、`movo:form-submit {type, pageId:"bid-form", action:"submit", values, labels}`（中文 labels）、必填与预算校验、提交后禁用防重、再次 init 可恢复；无 `file` 字段、无 `actions` |
| `bid-review.html` | 自定义组件「投标审校看板」（自包含、responsive）：头部标题 + `第 N 版` / `已审校` / 反馈 chip + subtitle；摘要条（总评分项 100 分、覆盖率 + CSS 进度条、待补充缺口数、章节总字数）；**8 行评分项覆盖矩阵**（编号 / 标题 / 分值 / 对应章节 / 状态徽标 已覆盖=绿、部分覆盖=琥珀、待补充=红 / note）；**5 项资格条件清单**（ok=绿勾、warn=琥珀、missing=红）；**待补充 / 风险清单**（空则「无待补充项」）；**8 章章节蓝图**（章号 / 标题 / 字数 / 分值）；底部主按钮「确认审校，生成标书」与「需要修改」textarea + 「提交修改要求」按钮 |
| `mock-service.mjs` | 业务 mock（纯 `node:http`，零依赖，默认端口 **17895**）：`/health`、`/api/bid/open-form`、`/api/bid/propose`、`/api/bid/review`、`/api/bid/assemble`；内存 ticket 状态；8 阶段进度推送（真实 Job 机制）；审校数据与 feedback 改版；自包含投标书 HTML（8 章 + 索引表 + 资格清单 + 报价表 + 声明） |
| `setup.mjs` | 一键 live setup：gateway health probe（`/admin-api/health` 与 `/askai-api/health`，有限重试、不重启容器）→ mock health → 工具 upsert → 算编译名 → Agent 建/更新 + publish → 读回校验（含 **actions 元数据**）→ 公共 `interaction-pages` / `ui/manifest` 探测（含 **page.actions**）→ 业务冒烟（含 feedback 改版）→ 写 `dist/setup.json`；平台能力缺失直接失败、不降级 |
| `selftest.mjs` | 离线自检（不需要运行栈 / 模型 / tokens）：语法、配置、actions 契约、HTML 静态、node:vm DOM 无头测试（表单 / 组件）、mock 端到端（自起随机端口 + 假 MOVO Job 网关、8 阶段进度、404 重试、403 不重试、pending / waitSeconds、feedback 改版、错误码、无 `__movo_ui`、HTML 转义） |
| `e2e-smoke.mjs` | 对**运行中的 mock**（默认 `http://127.0.0.1:17895`）做真实 HTTP 业务冒烟：open_form → propose → review v1 → assemble v1 → feedback 深化 v2 → 预算 v3 → 泛化 v4 → 错误码；用 `x-mock-no-push:1` 避免往运行中的 gateway 推送内存 ticket |
| `.gitignore` | 忽略 `dist/*.log`、`dist/*.pid`、`node_modules/`（`dist/setup.json` 是最新一次 live setup 的结果，随业务资产入库，与 trip-demo 相同） |

> live setup 依赖本轮新栈的 **pages actions 支持（T-0101 F1）**：admin-api 校验/存储/读回 `actions` + chat-api 公共 `interaction-pages` 输出 `actions`。当前运行栈已是新栈；若 admin 读回丢 actions 或公共页不返回 actions，`setup.mjs` 会在 `componentActionsFrozen` / `publicPageActions` 失败并提示，**不得为兼容旧栈删除 actions**。

## 2. 快速开始（宿主机，PowerShell）

`node` 用 DSH 自带运行时（路径按本机）：

```powershell
$node = 'D:\develop\dsh\resources\runtime\primary-runtime\dependencies\node\bin\node.exe'
$demo = 'D:\movo-poc\movo\scripts\bid-demo'
$poc  = 'D:\movo-poc\poc\t103-selftest'

# 1) 启动 mock 业务服务（前台；默认 0.0.0.0:17895；可 PORT=... 覆盖）
& $node "$demo\mock-service.mjs"

# 2) 另开终端：离线自检（不依赖 mock 在跑、不联网、不需要 tokens）
& $node "$demo\selftest.mjs" *> "$poc\selftest.log"

# 3) 对运行中的 mock（17895）做业务冒烟
& $node "$demo\e2e-smoke.mjs" *> "$poc\e2e-smoke.log"

# 4) live setup（需要 mock 在跑 + tokens 文件 + gateway 可用；由 lead 执行）
& $node "$demo\setup.mjs"
```

`setup.mjs` 环境变量：`MOVO_BASE_URL`（默认 `http://localhost:3000`）、`MOVO_TOKENS`（默认 `D:/movo-poc/poc/tokens.json`，含 `adminToken` / `userToken`）、`MOVO_MOCK_PUBLIC_URL`（工具配置里 runtime host 视角，默认 `http://host.docker.internal:17895`）、`MOVO_MOCK_HOST_URL`（脚本直连，默认 `http://127.0.0.1:17895`）、`MOVO_BID_SETUP_OUT`（默认 `scripts/bid-demo/dist/setup.json`）、`MOVO_HEALTH_ATTEMPTS`（gateway health probe 次数，默认 8）、`MOVO_HEALTH_RETRY_MS`（间隔，默认 1500）。成功打印 `SETUP OK (no degradation)` 并写 `dist/setup.json`（只含工具 id/编译名/agent 摘要/check/冒烟结果，**不写 token**）。

`mock-service.mjs` 环境变量：`PORT`（默认 17895）、`HOST`（默认 0.0.0.0）、`MOVO_GATEWAY_URL`（默认 `http://localhost:3000`）、`MOVO_JOB_PUSH=0`（关闭真实推送；不传则真实推送）、`MOVO_PUSH_INITIAL_DELAY_MS`（默认 1800）、`MOVO_PUSH_STEP_MS`（默认 650）、`MOVO_PUSH_MAX_ATTEMPTS`（默认 15）、`MOVO_PUSH_RETRY_MS`（默认 500）。

> 停止 mock：前台 Ctrl+C；后台进程按 PID 结束。**不要**在自检中 kill 别人的 17890 / 17892 / 17893 / 17894 服务；selftest 一律用 port 0。

## 3. Agent 配置（`agent-config.mjs` 导出，`setup.mjs` 发布）

- `key`：`bid-desk`；`name`：`标书编制助手`；`pluginIds: []`；`toolAllowlist` 只含 4 个**编译名** `askai_http_<safe(name)>_<sha256("http:{tool_id}:{name}")[:10]>`（由 setup 建工具后按返回的 `id` 计算，**不是**展示名）。
- 4 个 external HTTP 工具（`type:"http"`，`POST`，`authType:"none"`，mock 地址 `http://host.docker.internal:17895`）：

| 展示名 | 路径 | 关键入参（`location: Body`） | 返回（业务 JSON） |
|---|---|---|---|
| `bid_open_form` | `POST /api/bid/open-form` | `requirement?`（用户原话）+ 可选已知字段（projectName / purchaser / bidDeadline / bidType / budget / bidder / serviceScope / notes） | `{ok:true, title:"确认投标需求", pageId:"bid-form", formData:{…预填}, source:{used}, message}` |
| `bid_propose` | `POST /api/bid/propose` | `form?`（`[交互页提交]` 的 values，推荐原样）、或平铺同名字段 / `requirement?`；可选 `feedback?`（用户修改要求原文）、`previousTicketId?` | `{ok:true, ticketId, callbackToken, jobTitle:"标书编制进度", title:"标书编制中", version, previousTicketId, feedback, feedbackEcho, budget, form:{…规范化后的表单，含最新预算}, percent, stage, …}`；业务失败 HTTP 200 `{ok:false, code:"invalid_request", fields}` |
| `bid_review` | `POST /api/bid/review` | `ticketId`（必填）、可选 `waitSeconds?`（0–25，建议 25，长轮询）、`feedback?`（仅回显） | 未完成：`{ok:false, pending:true, code:"pending", message:"标书编制中，请稍候", percent, stage, …}`；完成：`{ok:true, ticketId, title:"投标审校看板", subtitle:"<项目名> · <标书类型>", version, summary, items[8], qualifications[5], gaps, chapters[8], feedbackEcho, message}` |
| `bid_assemble` | `POST /api/bid/assemble` | `ticketId`（必填）、可选 `action?`（组件确认时传 `"confirm"`）、`version?`（可选，忽略） | `{ok:true, ticketId, title:"投标书（技术标）· <项目名>", summary, html, version, budget, quote, coverage, generatedAt, generatedDate}`；未知 / 未完成 → **HTTP 400** `{ok:false, code, error, message}` |

`bid_review` 的 `waitSeconds` 是本业务为了让**不自动唤醒模型**的 Job 机制可用而加的可选长轮询（见 §5）；`previousTicketId` 用于版本递增与**继承上一版已生效的修改**；`feedback` 才是改版的真正输入。

### 3.1 pages

| id | kind | display | 内容 |
|---|---|---|---|
| `bid-form` | `form` | `inline` | `html` = `bid-form.html`；`ttlSeconds: 1800`；`schema.fields[]`（用 `name` 不是 `id`）：`projectName text*`、`purchaser text`、`bidDeadline date*`、`bidType select*`（技术标 / 商务标 / 技术+商务）、`budget number`、`bidder select*`（浙江远行文旅有限公司 / 上海远行会展有限公司）、`serviceScope textarea`、`notes textarea`；**无 `file` 字段、无 `actions`** |
| `bid-review` | `component` | `inline` | `html` = `bid-review.html`（无 schema / ttl）；**`actions` 元数据**见 §3.3 |

### 3.2 uiBindings（全部 `when:"$.ok"`；字段名是运行时的真实字段）

```jsonc
// bid_open_form → 内联表单（data 整值引用 $.formData）
{ "type": "open_form", "pageId": "bid-form", "title": "$.title", "data": "$.formData" }

// bid_propose → Job 进度卡（jobId / pushToken；公开视图会剥离 pushToken）
{ "type": "job", "jobId": "$.ticketId", "pushToken": "$.callbackToken", "title": "$.jobTitle" }

// bid_review → 自定义审校看板（custom.* 必须带 componentId；data 每个叶子是 $. 路径）
{ "type": "custom.bidReview", "componentId": "bid-review", "title": "$.title",
  "data": { "ticketId": "$.ticketId", "title": "$.title", "subtitle": "$.subtitle", "version": "$.version",
            "summary": "$.summary", "items": "$.items", "qualifications": "$.qualifications",
            "gaps": "$.gaps", "chapters": "$.chapters", "feedbackEcho": "$.feedbackEcho" } }

// bid_assemble → Artifact 投标书（html/summary 必须放在 data 里；顶层 html 是错的）
{ "type": "artifact", "title": "$.title", "data": { "html": "$.html", "summary": "$.summary" } }
```

> `bid_review` **始终**返回 `feedbackEcho`（无 feedback 时为 `""`），否则 `$.feedbackEcho` 路径会在 v1 取不到、整条 custom 指令无法物化。

`ok:false`（pending / invalid_request / not_found）时 `when:"$.ok"` 为假 → 运行时跳过 UI，不产出新卡（`selftest.mjs` 用 `evaluateBindings` 验证）。

### 3.3 `bid-review` 的 `actions` 元数据（T-0101 F1）

```jsonc
"actions": [
  { "name": "confirm", "label": "确认审校，生成标书" },
  { "name": "revise", "label": "需要修改", "fields": { "instruction": "修改要求" } }
]
```

- 只有 `kind:"component"` 页可以声明 `actions`；`bid-form` **没有** `actions`。
- `confirm` 按票面**不写 `fields`**（它不向用户收集字段；组件 emit 的 payload 仍自动带 `{ticketId, version}`）。`revise` 的 `fields.instruction` = 「修改要求」。
- **注意（结构化消息展示）**：`confirm` 的 payload 有 `ticketId`、`version` 两个键但 `actions.confirm` 未声明 `fields`，因此宿主把 `[组件操作] confirm` 渲染成友好卡片时摘要会显示「2 个字段」并展开原 key（`ticketId` / `version`），而不是中文 label；`revise` 正常显示「修改要求: …」。这是按票面「confirm 无 fields 时省略」的预期取舍。
- `name` 必须与组件实际 `emit` 的 action（`confirm` / `revise`）和 instructions 里约定的 `[组件操作].action` 一致；`fields` 的 key 与组件 emit 的 `data` 字段一致。
- 新栈公共 `GET /askai-api/api/interaction-pages[/bid-review]` 的页元数据会带 `actions`；setup 读回与公共探测都断言。

### 3.4 flows（唯一一条，4 步）

```jsonc
[{
  "id": "bid",
  "title": "标书编制",
  "steps": [
    { "type": "open_form", "pageId": "bid-form", "title": "确认投标需求" },
    { "type": "job", "title": "编制与审校" },
    { "type": "custom", "componentId": "bid-review", "title": "投标审校" },
    { "type": "artifact", "title": "投标书" }
  ]
}]
```

- `custom` 步骤本轮必须有 `componentId`（F1 新校验；`pageId` 只是历史别名，不写）。
- 走查链路：`open_form` 提交后 done → `job` 收到最终 100% `done` 推送后 done → `custom.bidReview` 指令成功渲染后 done → `bid_assemble` 的 `artifact` 才过门禁。
- 「需要修改」会再次 `bid_propose`（新 ticket）+ `job` 指令；同一会话里已完成的 flow 按现有语义复用，继续放行新的 job / custom 指令。

## 4. mock 业务服务契约（`mock-service.mjs`）

- **纯内存状态**：`tickets: Map<ticketId, {form, feedback, version, smart, customized, review, percent, stage, status, done, progressLog, …}>`。服务重启后旧 ticket 消失 → `bid_review` 返回 `{ok:false, code:"not_found"}`、`bid_assemble` 返回 HTTP 400；按 instructions 重走「开始编制 → 取审校」即可。
- `GET /health` → `{ok:true, service:"bid-demo-mock", port, pushEnabled, gatewayBaseUrl, jobs, scoring:["S1:10",…"S8:11"], time}`。
- `POST /api/bid/open-form`：从 `requirement` 文本里用关键词/正则抽取（项目名、采购人、截止日期、预算、标书类型、投标主体、服务范围、补充说明）；也可直接传字段（显式字段优先）。抽不到的用安全默认值：
  - 项目名称「2027 年度会务服务采购项目」、采购人「杭州市西湖风景名胜区管理委员会」、截止日期 = **今天 + 21 天**（YYYY-MM-DD）、标书类型「技术标」、预算 1200000 元、投标主体「浙江远行文旅有限公司」、服务范围默认「会务活动整体策划、嘉宾接待、物料制作、现场执行与应急保障等全过程服务。」、补充说明空。
  - 抽取示例：「预算 120 万 / 120w / 1200000 元」→ 1200000；「2027 年 1 月 15 日」→ 2027-01-15；「技术+商务」→ 技术+商务；「上海远行」→ 上海远行会展有限公司；「XX 的标书」→ 采购人 XX（项目名用默认，除非另有 XX 项目）；「采购人：XX」→ 采购人。
- `POST /api/bid/propose`：
  - 表单值来源优先级：`form` / `values` / `formData` 对象，或平铺字段；都没有才用 `requirement` 抽取；全都没有 → `{ok:false, code:"invalid_request", fields:[{field:"form",…}]}`，HTTP 200。
  - 校验：`projectName` / `bidDeadline`（须能规范成 YYYY-MM-DD）/ `bidType` / `bidder` 必填；`budget` 选填——缺省用默认 1200000，给了非正数/非数字 → `fields[{field:"budget", message:"预算金额需为正数（元）"}]`；错误都 HTTP 200 + `ok:false`。
  - ID：`ticketId = bid-YYYYMMDD-<8 位大写 hex>`、`callbackToken = cbt_<32 hex>`。`version` = `previousTicketId` 对应上一版 version + 1（无 previous 或未知 previous 则 1）。
  - **累计继承**：新 ticket 的 `smart`（第 3 章已深化）与 `customized`（泛化定制）标记取 `previous` 的对应标记 OR 本次 feedback 解析结果；`budget` 优先级 = 本次 feedback 解析出的新预算 → 本次显式 `form.budget` → 上一版 budget（本次未给 budget 时）。因此先深化第 3 章、再只改预算，第 3 章保持深化；下一次改版请用最近一次 `bid_propose` 返回的 `form`（含最新预算）作底，避免旧预算覆盖新预算。
  - `x-mock-no-push: 1` 或 `pushEnabled=false` 时立即把 8 阶段走完并 finalize（响应里 `percent` 仍固定为 0，进度以推送/查询为准）。
- **进度推送**（真实机制，和 trip/poster/complaint mock 相同）：
  - `POST {gatewayBaseUrl}/askai-api/api/jobs/{ticketId}/progress`，Header `x-movo-job-token: <callbackToken>`，`content-type: application/json`；
  - body `{status:"running"|"done", percent, stage, title:"标书编制进度", detail:{code, ticketId, revision, projectName, bidType, budget, reviewReady, mock:true}}`；
  - 8 阶段 / 进度：5 解析招标文件 → 18 提取资格条件 → 32 拆解评分项 → 46 匹配公司资质 → 60 规划章节蓝图 → 74 匹配业绩案例 → 88 生成章节初稿 → 100 完成编制（`status:"done"`、`detail.reviewReady:true`）；
  - 首次推送前延迟 `initialDelayMs`（默认 1800ms，等 job 在 MOVO 注册），每步间隔 `stepMs`（默认 650ms）；404 / 5xx / 网络错误重试最多 15 次 × 500ms；**403 不重试**；只有最终 `done` 推送成功才 `finalize`（把 ticket 置 done / percent 100），失败也最终 finalize 但记 `pushIncomplete: true` 并写日志（业务闭环可继续）。
  - 完成前 `bid_review` 不返回审校：`{ok:false, pending:true, code:"pending", message:"标书编制中，请稍候", ticketId, status, stage, percent}`；完成后才可读。
- `POST /api/bid/review`：`ticketId` 必填；`waitSeconds` 0–25 时服务端最多轮询等这么久（建议 25）；`feedback` 只回显——**ticket 自己有 feedback 时返回 ticket 的 feedback；ticket 没有时返回本次入参 feedback**，不触发重新编制。完成返回见 §3 表；`summary` 字段：`{ totalScore:100, coveredScore, coverage, coveredCount, partialCount, gapCount, wordCount }`。
- **审校数据（v1 默认，`buildBidReview` 纯函数）**：
  - 8 个评分项（S1..S8，合计 100）：项目理解与总体方案 10；会务服务流程与实施方案 15；智慧会务与数字化管理 12；服务团队与人员配置 12；类似业绩与履约能力 15；质量保障与应急预案 10；报价响应 15；服务承诺与增值服务 11。`items[i].chapter = "第 i 章"`、`chapterTitle = title`；`chapters[i].score = items[i].maxScore`。
  - **v1**：S1、S2、S4、S6、S7、S8 covered；**S3 partial**、**S5 partial**（`coveredScore = 73`、`coverage = 73`、`coveredCount = 6`、`partialCount = 2`、`gapCount = 2`、`wordCount = 17600`，章节字数 `[2600,3400,1800,2200,2400,2100,1600,1500]`）。
  - S3 note：「已列智慧会务模块，但签到小程序/AI 议程助理/大屏数据看板三项中仅覆盖 1 项」；S5 note：「近三年同类会务服务业绩 2/3，缺 1 项合同或中标通知书扫描件」；S7 note：「报价 ¥1,128,000（预算的 94%）」。
  - `gaps`（v1，2 条）：`智慧会务：签到小程序 / AI 议程助理 / 大屏数据看板 尚缺 2 项说明`；`类似业绩：近三年同类会务服务业绩 2/3，缺 1 项合同或中标通知书扫描件`。
  - `qualifications`（5 项）：营业执照 ok；会务服务相关经验 ok；社保缴纳证明 ok；信用中国无失信记录 ok；类似业绩 warn（2/3）。详情见 `QUALIFICATION_DEFS`。
- **feedback 改版规则**（`parseFeedback`）：
  - **深化**：feedback 含「智慧会务」「数字化」「第 3 章 / 第三章」「签到」「AI 议程」（大小写不敏感）→ `smart=true`：S3 → covered，note「已深化：签到小程序、AI 议程助理、大屏数据看板」，第 3 章 words 1800→3200（`SMART_CHAPTER_WORDS`），`gaps` 去掉智慧会务那条，coveredScore 73→85（+12），coverage 73→85，coveredCount 6→7，partialCount 2→1，gapCount 2→1，wordCount 17600→19000；`subtitle` 保持「项目名 · 标书类型」，`version` 递增（看板头部显示「第 N 版」）。
  - **预算**：feedback 含预算金额（如「预算改成 150 万」「1500000」「预算从 120 万改成 150 万」「改成 150w」；纯数字整句也识别）→ 新 ticket 的 `form.budget` 更新为该值，`quote = round(budget × 0.94)`，S7 note 同步为「报价 ¥N（预算的 94%）」；「把第 3 章字数改成 3200」不会被误认成预算。预算改 150 万时报价 = 1,410,000。
  - **泛化定制**：feedback 非空、既不含深化关键词也没有预算金额 → `customized=true`：`version+1`，所有章节 words +200（`CUSTOM_WORD_BUMP`；若同时 smart，第 3 章仍按 3200 计），S1 note 追加「已结合补充要求作定制化补充。」，`gaps` 按上一版保留；审校结果仍回显 `feedbackEcho`；投标书第 1 章插入补充要求摘录。
  - **叠加与累计**：同一句 feedback 可同时含深化+预算（一起生效）；`previousTicketId` 存在时，上一版已生效的 `smart` / `customized` 会继承（见上「累计继承」）。v1 直出时「预算 only」仍保持 73%、2 条 gaps；v2 深化后 v3 只改预算，保持 85%、1 条 gap（S3 仍 covered）、wordCount 19000；再 v4 泛化 → wordCount 20400。
  - 无 previous 的新 feedback-only ticket（v1）同样按上述规则生成对应状态；`feedbackEcho` 是本次 `feedback` 原文（≤1000 字），无则 `""`。
- `POST /api/bid/assemble`：`ticketId`（+ 可选 `action`、`version`，忽略）→ 未知 ticket / 未完成 → HTTP 400 `{ok:false, code, error, message}`；完成 → 见 §3 表。
  - `summary` 固定格式：`共 8 章 / 评分项覆盖 <coverage>% / 报价 ¥<千分位> / 待补充 <gapCount> 项`（v1：`共 8 章 / 评分项覆盖 73% / 报价 ¥1,128,000 / 待补充 2 项`）。
  - **投标书 HTML**：自包含（inline CSS，无 `<script>`、无 `<link>`、无 `<iframe>`、无外链、无 `http(s)://`、无 `src=` / `href=`、无 `@import`），A4 打印样式（`@page`）。结构：封面（项目名 / 采购人 / 投标主体 / 投标截止时间 / 标书类型 / 版本 vN / mock 演示标注）→ 投标函（致采购人，承诺响应）→ 目录（8 章）→ 第 1..8 章正文 → 评分项响应索引表（评分项 / 分值 / 对应章节 / 自评状态）→ 资格证明清单表 → 报价表（总价 = budget×0.94 千分位 + 人民币大写 + 含税 + mock）→ 资格待补充与风险提示 → 服务承诺与增值服务 → 质量保障与应急预案 → 末尾「本文件由 mock 演示数据自动生成，仅用于流程演示，不构成真实投标文件或法律意见」。所有动态文本一律 `esc`。
  - 第 3 章：**未深化**版本只写在线报名 / 议程展示等概览，不出现「签到小程序 / AI 议程助理 / 大屏数据看板」三项名称；**smart** 版本增加 `3.1 签到小程序`、`3.2 AI 议程助理`、`3.3 大屏数据看板`、`3.4 数据安全与运行保障` 小节。
  - 第 5 章：v1 列 2 个案例 + 待补充的第 3 个占位；**`version ≥ 2` 补齐第 3 个案例**（`2026 年西湖景区年度会议服务项目`）。业绩案例全部为 mock 自造。注意：第 5 章补了第 3 个案例后，审校 `S5` 仍是 **partial**、`gaps` 仍保留「类似业绩…缺 1 项合同或中标通知书扫描件」——缺的是资格证明扫描件，不是章节里的案例文字；这是按票面规则的刻意设计。
  - v2 的 HTML 与 v1 不同（wordCount / 摘要 / 第 3 章内容 / 第 5 章案例 / 字数等变化）；预算改版价格 / 大写 / 报价表变化；泛化定制插入反馈摘录并改变 S1 note / 字数 / 目录字数。
- 错误：`bid_assemble` 未知 ticket / 未完成 → **HTTP 400** `{ok:false, code, error, message}`；`bid_review` 未知 ticket → HTTP 200 `{ok:false, code:"not_found", …}`；`bid_propose` 参数不全 → HTTP 200 `{ok:false, code:"invalid_request", fields}`；请求体非法 JSON / 过大 → 400。所有业务 JSON（含错误）**不含 `__movo_ui`**，投标书 HTML 也不含该字符串。
- 入参兼容：body 顶层字段直传；也兼容运行时可能的 `{arguments:"<json 字符串>"}` / `{args:{…}}` / `{input:{…}}` / `{params:{…}}` 包裹（`unwrapArgs`）。`form` 还接受 `values` / `formData` 别名。

## 5. 编排要点（4 步 + 分支）

1. **四步 flow**：`open_form(bid-form)` → `job` → `custom(componentId=bid-review)` → `artifact`。「审校看板」是**中途组件**：`confirm` 驱动下一步 artifact（`bid_assemble`），`revise` 回到 `bid_propose` 出新版本 job/custom。instructions 严格规定「用户没确认审校之前不要调 `bid_assemble`」。
2. **组件动作闭环**：
   - `confirm` → `emit('confirm', { ticketId: data.ticketId, version: data.version })` → 宿主发 `[组件操作] {"componentId":"bid-review","action":"confirm","data":{"ticketId":"…","version":N}}` → 模型调 `bid_assemble(ticketId, action:"confirm")` → artifact。
   - `revise` → 输入非空才可点「提交修改要求」→ `emit('revise', { instruction })` → `[组件操作] {"componentId":"bid-review","action":"revise","data":{"instruction":"…"}}` → 模型调 `bid_propose(form=最近表单值或最近 form, feedback=instruction, previousTicketId=当前 ticketId)` → 新 job → `bid_review(waitSeconds:25)` → 新看板。
   - 组件里 `pending` 时两个按钮都 disabled、按钮文字变「处理中…」；失败（`{ok:false}` 或 Promise 拒绝）恢复按钮并显示错误文本；`confirm` 成功后锁定两按钮并提示「已确认审校，正在为你生成投标书…」（下次 init 解锁）；`revise` 成功后清空输入并提示「已提交修改要求…」。
   - 无 `MovoComponent` 时退回 `postMessage({type:'movo:component-action', componentId:'bid-review', action, data})`，并在提示里说明走了兼容通道（`fallback:true`）。
3. **Job done 不自动唤醒模型**：现有平台在 job 到 done 时只标 flow step，不会自动再发一轮模型回合。所以 `bid_review` 带 `waitSeconds`（0–25）长轮询：模型在 `bid_propose` 后**立刻** `bid_review(ticketId, waitSeconds:25)`，大多数情况下单个调用即等到结果；返回 `pending:true` 时再带 `waitSeconds:25` 重试（instructions 约定最多再试 2 次），仍 pending 就请用户说「继续」再取。
4. **feedback 分支的体验**：每次修改生成**新 ticketId**（version 递增），新进度卡 → 新 `bid_review` → 新看板。「修改后的看板/标书才是当前有效版本」；预算变更用 feedback 原文或 form.budget 传递，改版时用最近一次 `bid_propose` 返回的 `form`（含更新后的预算）以免旧预算回退；mock 同时在 `previousTicketId` 上继承已生效的 `smart` / `customized` 标记。
5. **问答不调工具**：用户问覆盖率、哪章分值最高、还缺什么、报价多少 → 直接用已有审校结果回答（instructions 给了口径示例并强调以最近一次真实数据为准）。数据缺失才可 `bid_review` 只读重取一次。
6. **表单门禁**：没有 `[交互页提交]`（pageId=bid-form）时不得 `bid_propose`；看板没点确认 / 没说确认审校时不得 `bid_assemble`。`invalid_request` / `not_found` / pending 等边界都写进了 instructions。

## 6. 验收要点（浏览器 E2E）

**主流程（运行栈新栈，真实浏览器）**
1. 对话说需求（如「我要投杭州西湖景区 2027 年度会务服务项目，采购人：杭州市西湖风景名胜区管理委员会，预算 120 万，截止 2027-01-15」）→ 模型调 `bid_open_form(requirement)` → 内联 `bid-form` 出现并预填；模型一句中文引导，不逐项追问。
2. 用户核改表单并点提交 → `[交互页提交]`（pageId=bid-form，values 含 8 字段）→ 模型调 `bid_propose(form=values)` → `payload.ui` 出现 `job` 卡、进度 8 阶段 5→100（解析招标文件…完成编制）；业务 JSON 无 `__movo_ui`。
3. 模型立刻调 `bid_review(ticketId, waitSeconds:25)`：未完成返回 pending → 重试；完成后 `payload.ui` 出现 `custom.bidReview` 指令（componentId=bid-review，data 为 ticketId/title/subtitle/version/summary/items/qualifications/gaps/chapters/feedbackEcho）→ 内联「投标审校看板」：v1 73%、8 行矩阵（S3/S5 琥珀 partial）、5 项资格、2 条 gaps、8 章蓝图，按钮「确认审校，生成标书」启用、「提交修改要求」空输入禁用。
4. 点「确认审校，生成标书」→ `[组件操作] confirm`（ticketId/version）→ 模型调 `bid_assemble(ticketId, action:"confirm")` → artifact「投标书（技术标）· 项目名」；HTML 自包含、封面/投标函/目录/8 章/评分项索引/资格清单/报价表/服务承诺/质量保障/演示声明齐全；随后 1–2 句中文总结（覆盖率、缺口、报价、提醒人工法务复核）。**`bid_assemble` 之前不能出 artifact**。
5. 点「需要修改」或对话说「把第 3 章智慧会务写深一点，并补充大屏数据看板」→ revise → 新 ticket（version 2）→ 新进度卡 → `bid_review` → 新看板（85%、S3 绿色「已深化：…」、gap 1、第 3 章 3200 字、头部「第 2 版」+ 反馈 chip）；确认 → 新投标书 artifact（第 3 章三小节 + 第 5 章 3 个案例，HTML 与 v1 不同）。
6. 再说「预算改成 150 万」→ 新 ticket（version 3）→ 看板仍 85%（继承深化）、S7 note「报价 ¥1,410,000（预算的 94%）」→ 确认后投标书报价表 ¥1,410,000 / 大写壹佰肆拾壹万元整。
7. 再说泛化要求如「整体表述再精炼一点」→ version 4、S1 note 带定制化、字数略增、`feedbackEcho` 回显；确认后的投标书第 1 章含补充要求摘录。

**分支 / 问答**
- 问「覆盖多少 / 哪章分值最高 / 还缺什么 / 报价多少」→ 直接基于已有审校结果回答，不调用工具、不编造。
- 组件失败提示恢复；空输入禁用；没有确认审校就要标书 → 模型先引导点确认；未填表就 `propose` → 先开表单；页面/`ticketId` 未知 → 重走 propose → review。
- 看板头部确认：`第 N 版`、`已审校`、feedback chip；v1 无反馈 chip。

**边界（selftest / e2e-smoke 已覆盖）**
- `bid_assemble` 未知 ticket / 未完成 → HTTP 400 `{ok:false,error}`；`bid_review` 未知 ticket → `{ok:false, code:"not_found"}`；`bid_propose` 缺必填 → `invalid_request` + `fields`。
- 所有 mock 响应（含错误、投标书 HTML）无 `__movo_ui`；投标书自包含无脚本/外链；表单自由文本里的 `<img ...>` / `<script>` 被转义为文本。
- 8 阶段进度值/顺序、404 重试、403 不重试、仅 `done` 推送成功才 finalize、`pushIncomplete` 兜底；`waitSeconds` 长轮询。
- 组件无头 DOM：init 渲染 8 评分项 / 5 资格 / gaps / 8 章、confirm/revise emit 的 action 与 payload、busy 防重入、失败恢复、确认后锁定、空输入禁用、成功清空、textContent 防注入、无 `MovoComponent` 回退、空数据占位、无待补充项。
- 表单无头 DOM：8 字段预填（含 select）、必填与预算校验、提交 `values` 类型（budget 数字）与中文 `labels`、防重复提交、再次 init 重置。

> 离线自检与业务冒烟**不能**替代真实浏览器 + 真实模型的 E2E：对话触发/工具调用、页面 iframe 沙箱、真实 SSE、`[组件操作]` 回传、`actions` 动作卡片渲染都要在新栈 E2E 里由 verifier 验证。**本次交付没有 live 跑 setup、也没有跑真实浏览器 E2E**（由 lead 统一执行）。

## 7. mock 数据说明（全部自造、纯演示）

评分项（合计 100 分；v1 / 深化第 3 章后）：

| 编号 | 评分项 = 章节 | 分值 | v1 | 深化后 |
|---|---|---|---|---|
| S1 | 项目理解与总体方案 | 10 | covered | covered |
| S2 | 会务服务流程与实施方案 | 15 | covered | covered |
| S3 | 智慧会务与数字化管理 | 12 | **partial** | **covered** |
| S4 | 服务团队与人员配置 | 12 | covered | covered |
| S5 | 类似业绩与履约能力 | 15 | **partial** | **partial**（证据缺扫描件） |
| S6 | 质量保障与应急预案 | 10 | covered | covered |
| S7 | 报价响应 | 15 | covered | covered |
| S8 | 服务承诺与增值服务 | 11 | covered | covered |

- v1：73%（6 covered + 2 partial），2 条 gaps，5 项资格（4 ok + 1 warn），8 章共 17,600 字。深化后：85%（7 + 1），1 条 gap，19,000 字；泛化定制再 +200 字/章（有 smart 时第 3 章 3200 不变），v3→v4 后 20,400 字。
- 公司名（浙江远行文旅有限公司 / 上海远行会展有限公司）、采购人、3 个业绩案例、报价、人员配置、资格材料全部是 mock 自造示例，**不是真实企业/业绩/报价**。投标书、看板与表单都显著标注演示性质。
- 所有金额：采购预算 1,200,000 元，报价 = 1,200,000 × 94% = 1,128,000 元；预算反馈改 1,500,000 元后报价 = 1,410,000 元。人民币大写由 `chineseUpperAmount` 生成（壹佰壹拾贰万捌仟元整 / 壹佰肆拾壹万元整）。
- 自然语言抽取只是关键词/正则（不是 NLP，不接真实招标文件解析）；`requirement` 里没识别出的字段用默认值，预填后必须让用户在表单里改。`feedback` 只识别 §4 列出的三类语义，认不出的走泛化定制。

## 8. 与模板对应 / 偏差与增补

- 结构与 [`trip-demo`](../trip-demo/README.md) 一一对应：`agent-config.mjs` / `instructions.md` / `form.html` / `component.html` / `mock-service.mjs` / `setup.mjs` / `selftest.mjs` / `e2e-smoke.mjs` / `README.md` / `.gitignore`；UI 绑定、actions 元数据、长轮询、假网关自检都沿用模板做法。**未改** `services/` / `apps/` / `deploy/`；只新增 `scripts/bid-demo/**` 并在 `scripts/business-template/README.md` 的实例列表加了一条 bid-demo（最小改动）。未 `git add` / `git commit`（由 lead 统一提交）。
- **累计继承**（设计决定，已写进 instructions 与 selftest）：上一版已生效的 `smart`/`customized` 标记随 `previousTicketId` 继承；预算以 feedback 解析值为先，其次本次显式 form.budget，再次上一版（本次没给 budget 时）。这是为了让「先深化第 3 章 → 再改预算 → 再泛化」的连续修改不回退。**不是票面明说的**；票面只规定单次 feedback 的效果（同一句可叠加）。若 lead 希望「每次只按本次 feedback 重算、不继承」，可改 `buildBidReview` 调用处的 `smart/customized` 计算——但 E2E 若连续多轮修改，建议保留继承。
- `bid_propose` 返回值比票面多：`title/status/stage/percent/previousTicketId/feedback/feedbackEcho/budget/form/estimatedSeconds/message/createdAt`。`form` 是规范化后的表单，**含最新预算**，便于下一次改版作底；`bid_review` 多 `requestedAt/generatedAt/message`；`bid_assemble` 多 `ticketId/budget/quote/coverage/generatedAt/generatedDate`。
- `bid_review` 始终返回 `feedbackEcho`（无 feedback 时 `""`），因为 uiBindings 的 data 里有 `$.feedbackEcho` 路径；票面写「若有 feedback」——空串是无 feedback 时的安全占位。`bid_review` 入参 `feedback` 仅在 ticket 自身无 feedback 时作为 `feedbackEcho` 返回（票面「仅回显」），不触发重新编制；ticket 自身有 feedback 时优先回显 ticket 的。
- `bid_assemble` 的 `action`、`version` 均可选且被忽略；是否确认审校由 instructions 与 flow 门禁约束。`bid_assemble` 的 `title` 按票面固定为「投标书（技术标）· 项目名」，即使表单 `bidType` 选了商务标 / 技术+商务，封面「标书类型」仍如实显示表单值；如需按类型改标题属于票面之外的调整。
- `bid_propose` 也接受仅 `requirement` 或平铺字段（票面允许「或平铺字段」）；预算缺省用默认 1200000，只有显式非正数才报 `invalid_request.budget`（表单页把预算标为选填）。
- `bid_review` 的 S3/S5 partial 与 `coverage` 是「自评覆盖」不是真实评审；`qualifications` 5 项固定（v1 起类似业绩 warn）；`chapters[i].score` = 对应评分项 `maxScore`。
- 第 5 章在 `version ≥ 2`（含只改预算的版本）都会补齐第 3 个案例；S5 仍 partial、gap 保留（缺的是业绩证明扫描件）。v2 的 `html` 与 v1 一定不同。
- 文档里「资格待补充与风险提示」为内部参考，不属票面必需章节；v1 该处对智慧会务缺口使用中性表述「三项智慧会务深化模块」（三项模块全名只在深化后的第 3 章出现），让「第 3 章深化」的差异清晰。
- `confirm` 动作没有 `fields`（按票面）；后果见 §3.3 的结构化动作卡说明（显示「2 个字段」+ 原始 key）。
- `bid-review.html` 头部 chip：`第 N 版`（v1 蓝 / v2+ 暖色）、`已审校`、有 feedback 时「已按要求调整：…」；不显示 ticketId（instructions 也禁止向用户复述）。
- 没有改 `business-template/CHECKLIST.md`（票面只要求 README 实例列表加一条）。

## 9. 已知限制

- **只有 HTML artifact**，没有 docx / PDF 导出、盖章或真实投标提交；`bid_assemble` 只产出静态 HTML 字符串（平台 Artifact 卡内可看/编辑）。
- **全部是 mock 演示数据**：评分项、资格清单、业绩案例、人员、报价均为自造示例；**不构成真实投标文件、报价承诺或法律意见**，正式使用前必须人工与法务复核。资格/业绩不能作为真实企业能力证明。
- 不接真实招标文件解析、不接文件上传；`bid_open_form` 只做关键词/正则抽取，识别有限，需用户在表单核对。
- ticket 状态在内存里，mock 重启即失；无持久化、并发控制、鉴权；旧版本看板在 mock 重启后不可用（重走 propose → review）。
- 反馈识别只覆盖：第 3 章深化关键词、预算金额、其它泛化要求；复杂改动会走泛化定制（字数增加、S1 备注、反馈摘录），不改变章节结构。
- 每个 ticket 的审校数据在 propose 时一次生成（`buildBidReview`），之后只读；`bid_review` 入参 `feedback` 仅回显、不重算。
- `waitSeconds` 最长 25 秒（工具 `timeoutSeconds: 45` 留余量）；若 mock 推送失败（`pushIncomplete`）仍会在本地完成后返回 ok，真实 E2E 以进度卡最终状态为准。
- gateway 可能偶发 502：`setup.mjs` 先做 health probe（含有限重试），GET 类 admin 请求遇 5xx 也会短重试；写请求遇 502 直接失败并提示 lead（**不自行重启容器**）。若仍 502，请 lead 确认运行栈后重跑。
- 本轮**未**执行 live setup、**未**执行真实浏览器 + 模型 E2E（由 lead 统一进行）；离线自检与业务冒烟不能替代它们。

## 10. 自检与证据（本目录交付时）

- `node --check scripts/bid-demo/*.mjs`：5 个 .mjs 全部 exit 0（`selftest.mjs` 也把这一步作为 A 组检查）。
- `selftest.mjs`：**215 passed, 0 failed**（exit 0；日志 `D:\movo-poc\poc\t103-selftest\selftest.log`；输出 `SELFTEST OK — 215 passed, 0 failed`）。
- 宿主机 mock：`http://127.0.0.1:17895` 运行中（交付时 PID **29636**，`GET /health` → 200 `{"ok":true,"service":"bid-demo-mock","port":17895,...}`；启动日志 `D:\movo-poc\poc\t103-selftest\mock-17895.log`，err 日志为空；后台进程保留给 lead 做 setup/E2E）。宿主机 17890 / 17892 / 17893 / 17894 的既有 mock 未动。
- `e2e-smoke.mjs` 对 17895 运行中 mock：**27/27 PASS**（`E2E SMOKE OK — 27/27 checks`，exit 0；日志 `D:\movo-poc\poc\t103-selftest\e2e-smoke.log`）。
- 浏览器 + 模型真实 E2E、live setup（需 tokens + gateway + mock 17895）**尚未**由本实现者执行（按派单由 lead 统一进行）；执行命令与预期检查见 §2 / §6。setup 成功时应打印 `SETUP OK (no degradation) agent=bid-desk (标书编制助手) tools=4 checks=<n>` 并生成 `scripts/bid-demo/dist/setup.json`。

## 11. T-0112b 试点：SOP 迁进 ordinary Skill《标书编制 SOP》

背景：职责划分（T-0112）——instructions 只留身份、路由、每轮硬门禁；一类任务的完整做法（字段细则、修改分支、问答口径、失败处理）放 Skill 按需读；顺序与权限仍由 flows / tools 强制。文档见 DSH 文档仓 `docs/business-agent-guide.md` §1.1。

新增文件：

| 文件 | 作用 |
|---|---|
| `skill/bid-sop/SKILL.md` | SOP 唯一事实源：frontmatter `name`（标书编制 SOP）/ `description`（路由键：何时使用）；正文含工具对照、主流程字段细则、分支 A（预算/深化关键词/继承）、分支 B 问答口径、边界与失败；工具名用 `{{OPEN_FORM_TOOL}}` 等占位符，由编译名渲染 |
| `sop-skill.mjs` | 解析 frontmatter / 渲染占位符；`ensureSopSkill` 幂等 ensure（按 name+type=ordinary 查找 → POST/PUT → 有变更才 publish → 未启用才 enabled），供 `apply-sop.mjs` 与 `setup.mjs` 复用 |
| `apply-sop.mjs` | 对**运行中的 bid-desk** 做增量合并：只 PATCH `instructions` + `skillIds`，保留现有 `toolAllowlist`（含 external_search 与 doc-suite 的 file_export/file_read/notify_send）、`<!-- L2-PACK:… -->` 片段、flows / pages / uiBindings / pluginIds；默认 dry-run，`--apply` 才写；无变化 no-op 不发布 |

用法（默认 dry-run）：

```powershell
$node = 'D:\develop\dsh\resources\runtime\primary-runtime\dependencies\node\bin\node.exe'
& $node D:\movo-poc\movo\scripts\bid-demo\apply-sop.mjs --tokens D:/movo-poc/poc/tokens.json `
  --out D:/movo-poc/poc/t112-evidence/sop-apply-summary.json --apply
```

结果（2026-12-27，live）：

- Skill《标书编制 SOP》：ordinary，`enabled: true`，`publishedVersion: 1.0.0`，id `d7239b49865845e89f86b4cfa070c1a6`；description 86 字、正文 5017 字。
- `bid-desk` **pv4 → pv5**（active）：`instructions` 6551 → **3406 字**（保留 doc-suite 片段与 marker），`skillIds` `[]` → `[d7239b49865845e89f86b4cfa070c1a6]`，`defaultSkillId` 仍空；`toolAllowlist` 8 个、flows/pages/uiBindings/pluginIds 与改前逐字段相等；再次 `--apply` → `APPLY OK (no-op)` 不发布。
- 自检：`selftest.mjs` **221 passed, 0 failed**（新增 SOP 渲染/描述/拆分检查；原细则断言改为在 instructions + SOP 合并文本上检查）。证据：`D:\movo-poc\poc\t112-evidence\`（`selftest.log`、`sop-apply-summary.json`、`sop-apply-dryrun.json`、`sop-apply-idempotent.json`、`live-bid-desk-pv5.json`、`live-sop-skill.json`、真实 E2E 的 `result.json` / 截图）。
- **真实 E2E 回归**（`D:\movo-poc\overlay-verify\t112-bid-sop-e2e.mjs`，`t103-bid-compose-e2e.mjs` 副本、OUT_DIR 改 `t112-evidence`、断言适配 pv5；真实 embed `/?embed=1&agentKey=bid-desk` + 真实模型 + headless Chrome）：**81/81 ALL PASS**，89s，会话 `6b308c65a202ea860e0e1b26`。主链路：开表单（预填 8 字段）→ 提交 → 进度卡 → 审校看板 → 确认审校 → 标书 artifact → 人工编辑 → 刷新保持 → 「需要修改」分支（第 3 章智慧会务深化：覆盖率 73%→85%，报价仍 ¥1,128,000）→ 问答（85% / 仍缺 1 项类似业绩，**0 工具调用**）；flow `bid` 一条 run 四步全 done。证据 `result.json`、`e2e-summary.json`、`run.log`、截图 `t112-*.png`。
- **SOP Skill 被自动选中**（`sop-selection-probe.json`，读会话 execution_events）：`item.completed` / `item_kind: activity` / `payload.category: "skill"`，`skill_name: "标书编制 SOP"`，`source_id: "org_skill:d7239b49865845e89f86b4cfa070c1a6"`，`selection_mode: "automatic"`，`source_scope: "organization"`。会话里没有 `skill` 工具调用（自动注入，不是模型显式调用工具）；7 次工具调用全是 4 个 `askai_http_bid_*`。

注意 / 限制：

- `setup.mjs` 已改为 fresh-install 时也 ensure SOP Skill 并写进 `skillIds`；但重跑 `setup.mjs` 会把 Agent 重置为 bid-demo 的基础配置（仅 4 个 `bid_*` 工具），**不会**保留后来由 `capability-packs`（doc-suite）与其它票追加的 `external_search` / `file_export` / `file_read` / `notify_send` 与 instructions 片段——所以对现有 live pv4 用 `apply-sop.mjs` 增量合并。`dist/setup.json` 仍是 T-0103 的历史快照（pv1），不代表 pv5。
- 一个 Agent 挂多个依赖 `references/` 的 Skill 时 `skill_resource_read` 只认最近调用的 Skill（T-0110b 已知缺陷）；SOP 没有 `references/` 目录，本轮只有一个 Skill。
- 旧测试 Agent `t111-bid-travel`（pv2）的发布快照仍是旧的长 instructions，不随 `bid-desk` 更新；需要时重新用 `scripts/conversation-plugin/compose.mjs` 合成。
- 这是「SOP 迁 Skill」的最薄试点：Skill 是否被模型自动选中、工具调用/流程命中是否回归，以 `D:\movo-poc\poc\t112-evidence\result.json` 为准（`t112-bid-sop-e2e.mjs` 是 `t103-bid-compose-e2e.mjs` 的副本，仅输出目录与断言适配 pv5）。
