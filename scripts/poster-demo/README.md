# 海报业务（poster-agent）· T-0099 流程/组件编排示例

> 用**现有 external HTTP 工具 + 宿主机 mock 业务服务 + `uiBindings` + `flows` + 自定义 HTML 组件**搭出来的海报业务；**不写 DSH 插件、不改平台代码**。
> 旧的 `poster-demo-mock`（t95 回归）与 `travel-roadbook`（t97）保持原样；本业务用新的 Agent key **`poster-agent`**。
> 新增业务的通用方法（工具 → uiBindings → 指令 → 组件 → flows → setup → E2E）见 [`../business-template/README.md`](../business-template/README.md) 的「流程 / 组件 / 工具怎么编排」与「自定义组件契约」。

业务链路：

```
用户在对话输入框上传方案文档（真实上传；平台解析 → 附件解析卡片 + 回合提示里的解析摘要）
  → 模型调 poster_prepare（业务 JSON，无 __movo_ui）
      → uiBindings open_form → poster-form（kind=form, display=drawer）预填海报信息 + 模板
  → 用户在抽屉里核对并点「确认并生成海报」→ [交互页提交] 用户消息
  → 模型调 poster_generate → {ok, ticketId, callbackToken, jobTitle}
      → uiBindings job → 进度卡（mock 异步推 8 次进度 6→100，受理式阶段：排队/排版/渲染/质检/已完成）
  → 模型随即调 poster_edit({ticketId, waitSeconds:25}) 等生成完成并取结果
      → uiBindings custom.posterResult（componentId=poster-result）→ 自定义结果组件（图 + 下载 / 再来一张 / 我要修改）
  → 点「再来一张」→ [组件操作] {"componentId":"poster-result","action":"regenerate","data":{ticketId,templateId,variant,version}}
      → 模型再调 poster_generate（variant+1）→ 进度卡 → poster_edit → 新结果组件
  → 点「我要修改」→ [组件操作] {"…","action":"modify","data":{ticketId,instruction,templateId,version}}
      → 模型调 poster_edit({ticketId, instruction}) → 修改版（version+1）→ 新结果组件
  → 对话里直接说「把标题改成…／换成白纸编辑模板」→ 模型调 poster_edit（instruction / templateId）→ 新版本
  → 问答（如「发布会主题是什么」）→ 模型基于解析摘要直接回答，不调工具
```

`flows`（`id:"poster"`，标题 `AI 海报生成`）三步均带 `title`：`确认海报信息`（open_form → poster-form）→ `生成海报`（job）→ `生成结果`（custom → poster-result）。硬门禁：用户没提交表单前 `job` 指令被抑制；进度卡没到 `done` 前 `custom.posterResult` 被抑制（工具仍成功，模型只拿到业务 JSON）。指令命中流程时平台在公开 `payload.ui` 上附 `run: {runId, flowId, flowTitle, stepIndex, stepCount, stepTitle}`，前端据此在抽屉/进度卡/结果卡上显示 `第 i/3 步 · 标题`。

## 1. 文件

| 文件 | 作用 |
|---|---|
| `mock-service.mjs` | 本地 mock 业务服务（`node:http`，零依赖，端口 **17893**）：`prepare`（从 brief/字段抽取海报结构化信息 + 模板列表）、`generate`（建任务 → ticketId + callbackToken，异步推 8 次进度到 100 并带海报图 data URL）、`status`（0–25 秒长轮询）、`edit`（不带 instruction = 取当前结果；带 instruction/templateId/字段覆盖 = 出修改版 version+1）。响应永远是业务 JSON，无 `__movo_ui` |
| `poster-form.html` | 交互表单（drawer，`kind=form`，**无 file 字段**）：活动名称/时间/地点/尺寸/基调/亮点 + 三选一模板卡片；接收 `movo:form-init` 预填（`{parsed, templates, source}`），必填校验（活动名称 + 模板），提交 `movo:form-submit {pageId:'poster-form', action:'confirm_poster', values, labels}` |
| `poster-result.html` | 自定义 HTML 组件（`kind=component`，inline）：接收 `movo:component-init {componentId, data}`，展示海报图、模板/版本徽标、摘要；按钮「下载 SVG」（纯前端 `<a download>`）、「再来一张」`MovoComponent.emit('regenerate', {ticketId, templateId, variant+1, version})`、「我要修改」→ 展开输入框 → `MovoComponent.emit('modify', {ticketId, instruction, templateId, version})` |
| `agent-config.mjs` | 纯函数：3 个 external HTTP 工具定义 `toolDefinitions()`、编译名 `compiledToolName()`、Agent 配置 `buildPosterAgentConfig()`（pages / flows / uiBindings / toolAllowlist / instructions 占位符替换）、离线求值 `evaluateBindings()`（仅自检用） |
| `instructions.md` | 「海报设计师」instructions：主流程（读解析摘要，不复述整份文档 → prepare → 等 `[交互页提交]` → generate → `poster_edit(waitSeconds)` 取结果）与次要分支（`[组件操作]` regenerate/modify、对话改稿/换模板、按指令重生成、基于解析内容问答、未上传文档/解析中/解析失败/生成失败边界） |
| `setup.mjs` | 一键配置：mock 健康检查 → 经 admin API 建/更新 3 个 external tools → 算编译名 → 创建/更新并发布 Agent `poster-agent` → 读回校验 → 公共接口探测 → 业务冒烟（prepare/generate/status/edit 取结果/edit 修改版/再来一张/绑定求值）→ 写 `dist/setup.json`；**不降级** |
| `selftest.mjs` | 离线自检（不联网、不需要 Docker/模型）：语法、Agent 配置、uiBindings 求值、poster-form 无头测试、poster-result 组件无头测试、mock 离线端到端（伪造 MOVO Job 网关）、模板文档/示例检查 |
| `e2e-smoke.mjs` | 对运行中的 mock 做业务 API 冒烟（不带 tokens；`x-mock-no-push` 跳过真实推送） |
| `fixtures/发布会方案.docx` | 测试用方案文档（python-docx 生成，约 37KB，虚构内容）：活动名称/主题/时间/地点/尺寸/基调/亮点/受众/流程/报名，供 E2E 真实上传 + 解析 + 问答（如「发布会主题是什么」→「让记录更聪明——AI 笔记 2.0 发布」） |
| `dist/setup.json` | 最近一次 `setup.mjs` 的结果（ok / checks / compiledNames / tools / agent / businessSmoke） |
| `README.md` | 本文件 |

## 2. 快速开始（宿主机）

运行栈需要已部署 **t9（附件解析）+ t11（组件编排后端）+ t12（组件编排前端）** 的版本；旧镜像会在 setup 发布时被 admin-api 以 400 拒绝（`flows[].steps[].type=custom` / `kind=component` / `uiBindings custom.*` 不认识）——这是预期，t14 统一重建部署后由 verifier 重跑 setup。

```powershell
$node = 'D:\develop\dsh\resources\runtime\primary-runtime\dependencies\node\bin\node.exe'
cd D:\movo-poc\movo

# 1) 启动 mock 业务服务（前台；默认 0.0.0.0:17893）
& $node scripts\poster-demo\mock-service.mjs

# 2) 离线自检（不需要 mock 在跑）
& $node scripts\poster-demo\selftest.mjs

# 3) 对运行中的 mock 做业务冒烟
& $node scripts\poster-demo\e2e-smoke.mjs

# 4) live setup（mock 在跑 + tokens 文件；默认 http://localhost:3000 与 D:/movo-poc/poc/tokens.json）
& $node scripts\poster-demo\setup.mjs
```

环境变量：

| 变量 | 默认 | 说明 |
|---|---|---|
| `PORT` | `17893` | mock 监听端口（改端口要同时改 `MOVO_MOCK_PUBLIC_URL` / `MOVO_MOCK_HOST_URL`） |
| `HOST` | `0.0.0.0` | 监听地址（runtime host 容器经 `host.docker.internal` 访问宿主机端口） |
| `MOVO_GATEWAY_URL` | `http://localhost:3000` | mock 推送进度走的网关（宿主机视角） |
| `MOVO_JOB_PUSH` | `1` | `0` = 只记账不推送（业务立即走完） |
| `MOVO_PUSH_INITIAL_DELAY_MS` | `1800` | 生成后首次推送前延迟（等 job 指令在 MOVO 注册） |
| `MOVO_PUSH_STEP_MS` | `650` | 相邻推送间隔；8 次推送总时长 ≈ 1.8 + 7×0.65 ≈ 6.4s |
| `MOVO_PUSH_MAX_ATTEMPTS` / `MOVO_PUSH_RETRY_MS` | `15` / `500` | 单次推送遇 404/网络错误的退避重试（403 立即停止） |
| `MOVO_BASE_URL` | `http://localhost:3000` | setup 访问的网关 |
| `MOVO_TOKENS` | `D:/movo-poc/poc/tokens.json` | 需含 `adminToken`、`userToken` |
| `MOVO_MOCK_PUBLIC_URL` | `http://host.docker.internal:17893` | 写进 external tools 的 mock 地址（runtime host 视角） |
| `MOVO_MOCK_HOST_URL` | `http://127.0.0.1:17893` | setup / e2e-smoke 直连 mock 的地址（宿主机视角） |
| `MOVO_POSTER_SETUP_OUT` | `scripts/poster-demo/dist/setup.json` | setup 结果输出路径 |

**停止 mock**：在运行它的终端按 `Ctrl+C`（收到 SIGINT/SIGTERM 会等待进行中的推送后退出）；或另开终端按命令行精确结束：
`Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*poster-demo*mock-service.mjs*' } | ForEach-Object { Stop-Process -Id $_.ProcessId }`（先确认 CommandLine 是你要停的那条）。

## 3. mock 业务服务契约（`mock-service.mjs`）

所有响应都是业务 JSON，**永远没有 `__movo_ui`**（selftest 对每个捕获的响应逐一断言）；业务失败返回 HTTP 200 + `{ok:false, code, message, fields?}`（模型能读到业务错误，`when:"$.ok"` 自动跳过 UI）。

| 方法与路径 | 用途 | 响应（要点） |
|---|---|---|
| `GET /health` | 健康检查 | `{ok:true, service:"poster-demo-mock", templates:[tpl-…], jobs, pushEnabled}` |
| `POST /api/poster/prepare` | 整理海报信息 + 模板列表（打开确认抽屉前的业务意图）。入参任意组合：`brief`（方案要点/摘要 ≤4000 字，推荐）、`fileName`、`eventName`、`date`、`venue`、`size`、`tone`、`highlights[]`、`templateId`、`notes` | `{ok:true, posterId:"pstn_…", title:"确认海报信息", subtitle, mode:"prepared", parsed:{eventName,date,venue,size,tone,highlights,templateId,notes}, templates:[{id,name,mood,description,recommended}×3], formData:{parsed,templates,notes,source:{fileName,briefChars,used}}, missing:[…], source, message}` |
| `POST /api/poster/generate` | 开始生成（异步任务）。入参：`eventName*`、`templateId*`、`date`、`venue`、`size`、`tone`、`highlights[]`、`notes`、`variant`（第几张，默认 1）、`posterId` | `{ok:true, ticketId:"pst-YYYYMMDD-XXXXXXXX", posterId, callbackToken:"cbt_…", jobTitle:"海报生成进度", title:"海报生成中", status:"queued", stage, percent:0, templateId, templateName, variant, estimatedSeconds, message, createdAt}`；校验失败 `{ok:false, code:"invalid_request", message, fields}` |
| `GET /api/poster/status/{ticketId}?waitSeconds=N` | 查任务状态（`waitSeconds` 0–25 长轮询到完成或超时） | `{ok:true, ticketId, posterId, status:"processing"\|"done", stage, percent, ready, imageReady, version, variant, templateId, templateName, message, createdAt, updatedAt}`；不含 callbackToken；未知 `{ok:false, code:"not_found"}` |
| `POST /api/poster/edit` | **取结果 / 出修改版**。入参：`ticketId*`、`waitSeconds`（默认 25；等待生成完成）、`instruction`（修改要求原文）、`templateId`、`eventName/date/venue/size/tone/highlights` 覆盖 | 未完成 `{ok:false, code:"not_ready", status, percent, message}`；不带修改参数 → `{ok:true, mode:"result", title:"海报生成结果", ticketId, posterId, summary, version, variant, templateId, templateName, imageUrl:"data:image/svg+xml;base64,…", width:1080, height:1440, downloadName, fileName, instruction:"", fields, message}`；带 `instruction`/覆盖 → `mode:"modified"`、`version+1`、`instruction` 回显；未知任务 `not_found` |

**prepare 抽取规则（mock 语义）**：显式字段优先；否则从 `brief` 做简单关键词/行首标记抽取——`活动名称|主题|名称：…` 或含「发布会/大会/峰会/论坛/音乐节/市集/沙龙/展览」的行或书名号标题 → `eventName`；`YYYY-MM-DD HH:MM` / `YYYY年M月D日` → `date`（规范化为 `YYYY-MM-DD HH:MM`）；`地点|地址|场地：…` 或「在…艺术中心/会展中心/酒店/厅」→ `venue`；`尺寸：…` → `size`（默认 `1080×1440 px（3:4 竖版）`）；`基调|风格|色调：…` → `tone`（默认 `科技蓝 × 暖橙点缀`）；`亮点` 段落下的 `- ` 列表或 `亮点：a、b、c` → `highlights`（最多 4）；`templateId` 缺省按关键词（极光/科技→tpl-aurora；白纸/极简→tpl-editorial；暖阳/市集→tpl-festival）或推荐模板（tpl-aurora）。仍缺的 `date`/`venue` 会出现在 `missing` 里，由用户在抽屉补充。

**模板**（`TEMPLATES`，沿用原海报表单的三套）：`tpl-aurora` 星云极光（科技 · 发布会，推荐）、`tpl-editorial` 白纸编辑（极简 · 品牌）、`tpl-festival` 暖阳市集（活泼 · 市集）。

**海报图**：自包含 SVG（1080×1440，内联样式，无 `<script>`、无外链），编码为 `data:image/svg+xml;base64,…`。用户输入（活动名、地点、亮点等）全部 XML 转义。版本差异可见：页脚 `v{version}`、`第 {variant} 张`、模板不同的配色/装饰。**这是 mock 示例预览，不是真实出图服务。**

**修改版规则（`instruction` → 新版本）**：模板关键词（极光/科技/蓝紫 → aurora；白纸/极简/米白 → editorial；暖阳/市集/橙黄 → festival）或 `templateId` 覆盖；`标题|活动名称|主题 改为 X`、`时间|日期 改为 X`、`地点|场地 改为 X`、`尺寸 改为 X`、`基调|风格 改为 X`、`亮点 改为 a、b` 会被解析成字段覆盖（只认常见说法）；无法解析的修改要求也会让 `version+1`、画面带新版本戳（`v2` 等），`instruction` 回显在结果 JSON 与 `summary` 里。新版本以 `fields` 覆盖 + `templateId` 计算，不改写旧版本。

### 进度推送（真实 HTTP，到 MOVO Job Hub）

`ticketId` 作 `jobId`，`callbackToken` 作 job 指令的 `pushToken`（只在 `uiBindings` 内进入 `handle_tool_ui`；公开 `payload.ui` 不含它）。`generate` 后异步推 8 次：

```
POST {MOVO_GATEWAY_URL}/askai-api/api/jobs/{ticketId}/progress
Header: x-movo-job-token: {callbackToken}
Body:   { status:"running"|"done", percent, stage, title:"海报生成进度", detail:{code,posterId,ticketId,templateId,templateName,variant,mock:true} }
```

| 次序 | percent | status | stage |
|---|---|---|---|
| 1 | 6 | running | 排队中，准备渲染资源 |
| 2 | 20 | running | 排版文字与装饰元素 |
| 3 | 36 | running | 排版文字与装饰元素 |
| 4 | 52 | running | 渲染主视觉 |
| 5 | 68 | running | 渲染高清海报 |
| 6 | 84 | running | 渲染高清海报 |
| 7 | 94 | running | 质检与导出 |
| 8 | 100 | **done** | 已完成（带 `imageUrl` 海报 data URL、`detail.version/downloadName/width/height`） |

时序同投诉单：job 文档在工具结果被处理时才注册，首次推送前延迟约 1.8s；`404 job_not_found` / 网络错误退避重试（500ms×最多 15 次）；403 停止。**只有最终 100% 推送被 MOVO 接受后** mock 才把任务标为 done——`poster_edit(ticketId, waitSeconds)` 随之返回结果（此时 `movo_runs` 的 job 步骤已 done，`custom.posterResult` 才过得了门禁）。完整进度失败时业务仍可闭环（`edit` 仍返回结果），但 prompt 仍要求模型等 `poster_edit` 成功。

仅测试用：请求头 `x-mock-no-push: 1` → 本次生成跳过真实推送并立即完成（`setup.mjs` 业务冒烟用；工具调用不会带这个头）。

## 4. external HTTP 工具（经现有 `/admin-api/api/tools` 创建）

setup 创建/更新 3 个 `type:"http"`、`status:"active"` 的工具，`url` 指向 `http://host.docker.internal:17893`：

| 展示名 `name` | 方法 / 路径 | 入参（Body） | uiBinding → 指令 |
|---|---|---|---|
| `poster_prepare` | POST `/api/poster/prepare` | `brief?`、`fileName?`、`eventName?`、`date?`、`venue?`、`size?`、`tone?`、`highlights?[]`、`templateId?`、`notes?` | `open_form` → pageId **poster-form**（drawer），`data:"$.formData"` 预填 |
| `poster_generate` | POST `/api/poster/generate` | `eventName*`、`templateId*`、`date?`、`venue?`、`size?`、`tone?`、`highlights?[]`、`notes?`、`variant?`、`posterId?` | `job`（`jobId:$.ticketId`、`pushToken:$.callbackToken`、`title:$.jobTitle`） |
| `poster_edit` | POST `/api/poster/edit` | `ticketId*`、`instruction?`、`templateId?`、`eventName?`…、`highlights?[]`、`waitSeconds?` | `custom.posterResult`（`componentId:poster-result`，`data:{imageUrl,ticketId,version,variant,templateId,templateName,fileName,summary,instruction,mode,eventName,highlights}` 全部 `$.` 引用） |

编译名（模型看到的工具名 / `toolAllowlist` / `uiBindings[].tool`）：

```
askai_http_poster_prepare_<sha256("http:{tool_id}:poster_prepare")[:10]>
askai_http_poster_generate_<…>
askai_http_poster_edit_<…>
```

具体值见 `dist/setup.json` 的 `compiledNames`。`instructions.md` 里的 `{{PREPARE_TOOL}}/{{GENERATE_TOOL}}/{{EDIT_TOOL}}` 由 setup 替换成编译名，模型无需猜。`highlights` 参数是 `type:"Array"` 且不带 children（元素为任意字符串），description 写清形状。

为什么是 3 个工具：一个工具只能有一条 `uiBinding`。`poster_generate` 负责「开工 + 进度卡（job）」，`poster_edit` 负责「等完成 + 取结果/修改版 + 结果组件（custom）」；模型生成后立即调用 `poster_edit(ticketId, waitSeconds:25)` 等它完成（mock 长轮询到最终 100% 推送被接受后才返回，天然晚于 job 步骤 done）。

## 5. 业务 Agent `poster-agent`

setup 经 `/admin-api/api/business-agents` 创建/更新并 `publish`（冻结进版本快照；`pluginIds: []`，不降级）：

- **instructions**（`instructions.md`，占位符已替换）：
  - 主流程：用户上传方案文档并说做海报 → 读回合提示里的解析摘要（不复述整份文档、不整篇粘贴）→ `poster_prepare`（把读到的字段填进去，`brief` 传简短要点摘要，`fileName` 传文档名）→ 一句话请用户在右侧抽屉核对并选模板（**不要先调 poster_generate**）→ 只有收到 `[交互页提交]`（`pageId=poster-form`, `action=confirm_poster`）才用 `values` 调 `poster_generate(variant:1)` → 立刻 `poster_edit({ticketId, waitSeconds:25})`（不带 instruction）等完成 → 结果组件出现后用一两句话说明模板名/第几版，可下载、再来一张或修改；`not_ready` 最多再等 2 次；不复述 `callbackToken`。
  - 次要分支：`[组件操作]` `regenerate`（用最近一次确认字段再调 `poster_generate`，`variant=data.variant`，再 `poster_edit` 取新结果）、`modify`（`poster_edit({ticketId:data.ticketId, instruction:data.instruction, waitSeconds:25})`）；对话里直接改文案/换模板/改时间地点（有 `ticketId` → `poster_edit` 带 `instruction` 原文；还没生成 → 重新 `poster_prepare` 打开确认抽屉，不调 `poster_generate`）；「重新生成/再来一张/换模板重做」→ 再调 `poster_generate`（variant+1）+ `poster_edit`；基于解析内容的问答直接回答不调工具（摘要被截断/没有相关段落就如实说明）；未上传文档且没给信息 → 请用户先上传方案文档（明确说「没有文档，用这些信息做」且给了活动名称等 → 可直接 `poster_prepare`）；解析中 → 请稍等；解析失败/不支持 → 转述原因并建议重传/换格式；`invalid_request`/`not_found`/`generation_failed` → 转述并给重试路径，绝不编造海报链接。
- **pages**：
  - `poster-form`：`kind:"form"`、`display:"drawer"`、`ttlSeconds:1800`、`schema.fields = [eventName:text*, date:text, venue:text, size:text, tone:text, templateId:select*(tpl-aurora/tpl-editorial/tpl-festival)]`、**无 file 字段**（方案文档由用户在对话输入框上传、平台解析）。
  - `poster-result`：`kind:"component"`、`display:"inline"`、`title:"海报生成结果"`、无 `schema`/`ttlSeconds`。
- **flows**：`[{ id:"poster", title:"AI 海报生成", steps:[{type:"open_form", pageId:"poster-form", title:"确认海报信息"}, {type:"job", title:"生成海报"}, {type:"custom", componentId:"poster-result", title:"生成结果"}] }]`
- **uiBindings**（3 条，全部 `when:"$.ok"`、`tool` 为编译名）：

```jsonc
{ "tool": "<编译名 poster_prepare>",  "when": "$.ok", "ui": { "type": "open_form", "pageId": "poster-form", "title": "$.title", "data": "$.formData" } }
{ "tool": "<编译名 poster_generate>", "when": "$.ok", "ui": { "type": "job", "jobId": "$.ticketId", "pushToken": "$.callbackToken", "title": "$.jobTitle" } }
{ "tool": "<编译名 poster_edit>",     "when": "$.ok", "ui": { "type": "custom.posterResult", "componentId": "poster-result", "title": "$.title",
    "data": { "imageUrl": "$.imageUrl", "ticketId": "$.ticketId", "version": "$.version", "variant": "$.variant", "templateId": "$.templateId",
              "templateName": "$.templateName", "fileName": "$.downloadName", "summary": "$.summary", "instruction": "$.instruction",
              "mode": "$.mode", "eventName": "$.fields.eventName", "highlights": "$.fields.highlights" } } }
```

  公开 `payload.ui`（custom）= `{v:2, type:"custom.posterResult", title, componentId:"poster-result", dataRef:"pl_…", run:{runId, flowId, flowTitle:"AI 海报生成", stepIndex:2, stepCount:3, stepTitle:"生成结果"}}`；`data` 存服务端 payload（`GET /api/ui/payloads/{dataRef}` → `{ref, data}`），不内联在事件里。`open_form` 的 `data`（预填对象）由交互记录带出。`uiBindings` 里没有 `__movo_ui`；业务响应里也没有。
- **toolAllowlist**：3 个编译名。

## 6. `poster-result.html` 自定义组件

- `pages[].kind = "component"`，内联渲染在消息流里（opaque 沙箱 iframe，`sandbox="allow-scripts allow-forms"`）。
- 桥用法：脚本加载后 `postMessage({type:'movo:component-ready', componentId:'poster-result'}, '*')`；监听 `movo:component-init` → `msg.data` 即业务 `ui.data` 物化后的对象（`{imageUrl, ticketId, version, variant, templateId, templateName, fileName, summary, instruction, mode, eventName, highlights}`）→ 渲染。
- 动作（宿主注入的 `MovoComponent.emit(action, data)`；若桥未注入则退回 `postMessage({type:'movo:component-action', componentId, action, data})`，同一协议）：
  - **再来一张** → `emit('regenerate', { ticketId, templateId, variant: 当前 variant+1, version })`（payload 不含图片）
  - **我要修改** → 展开 textarea → 点「发送修改要求」→ `emit('modify', { ticketId, instruction, templateId, version })`（空 instruction 只提示不发送；payload 不含图片）
  - **下载 SVG** → 纯前端 `<a id="btn-download" download="…" href="data:image/svg+xml;base64,…">`，不发消息。若沙箱策略拦截下载，可右键/长按链接保存或在浏览器新标签打开 data URL（README 如实说明）。
- 健壮性：未收到 init 前显示占位；`imageUrl` 不是 `data:image/…` 时禁用下载并显示占位（拒绝 `javascript:` 等）；动作发出后按钮禁用并提示「已发送…」，收到新的 init（新版本）后恢复；所有业务文本用 `textContent` 写入；无 `localStorage`/`fetch`/`event.origin`/`100vh`；无外链资源。
- 已发动作后用户再次点击不会重复 emit（`state.sent`）。

## 7. 验收场景（由 `overlay-verify/t99-compose-e2e.mjs` 驱动真实平台 + 真实模型）

1. 打开 `?embed=1&agentKey=poster-agent`，在输入框上传真实 `fixtures/发布会方案.docx`（走真实 `/chat/upload-document`）→ 附件解析卡：解析中 → 已解析（页数/字数），展开可见文档文字（如「让记录更聪明」「西岸艺术中心」）。
2. 发送「做成海报」→ 模型调 `poster_prepare`（uiBindings → `open_form`）→ 右侧抽屉自动打开/可手动打开「确认海报信息」（预填活动名称、时间、地点、模板推荐）；步骤徽标 `第 1/3 步 · 确认海报信息`。
3. 核对/选择一个模板 → 点「确认并生成海报」→ `[交互页提交]` 用户消息 → 模型调 `poster_generate` → 进度卡出现（`第 2/3 步 · 生成海报`），mock 推 8 次进度，SSE 原地 6→100 → done。
4. 模型随即调 `poster_edit(ticketId, waitSeconds:25)` → 业务 JSON（`mode:"result"`, `version:1`, data URL）→ `uiBindings` 产出 `custom.posterResult` → 消息流内出现**海报结果组件**（图 + 模板/版本徽标 + 下载 / 再来一张 / 我要修改；`第 3/3 步 · 生成结果`）；`payload.ui.run.stepIndex=2`。
5. 点「再来一张」→ 用户消息 `[组件操作] {"componentId":"poster-result","action":"regenerate","data":{…}}` → 模型用同一套字段再调 `poster_generate(variant:2)` → 进度卡重走 → `poster_edit(newTicketId)` → 新结果组件（`第 2 张`，图不同）。
6. 点「我要修改」→ 写「把标题改成…／换成白纸编辑模板」→ 发送 → `[组件操作] … "action":"modify","data":{ticketId,instruction,…}` → 模型调 `poster_edit({ticketId, instruction})` → 新版本组件（`第 2 版`，图/模板/文案变化）；或直接在对话里说修改要求 → 同样调 `poster_edit` 出新版本。
7. 发送问答（如「发布会主题是什么」）→ 模型基于解析摘要回答（「让记录更聪明——AI 笔记 2.0 发布」），不调工具。
8. 刷新会话后解析卡/进度卡/结果组件/版本仍在；`GET /api/runs?sessionId=` 显示 `poster` 流程 steps 带 title、状态 completed；console/page error 为 0。
9. 门禁：未提交表单前让模型直接生成/或 E2E 用 API 直接触发 → 工具成功但无 job 进度卡；job 未 done 前 `custom.posterResult` 被抑制（`movo_runs` warning）。

离线自检（`selftest.mjs`）覆盖可离线部分：配置/绑定求值、poster-form 与 poster-result 的 DOM shim 无头测试、mock 的进度推送与 404 重试、prepare 抽取、修改版规则、data URL→SVG 解码与转义、所有响应无 `__movo_ui`、模板文档/示例。`setup.mjs` 的 `businessSmoke` 在真实运行栈上再验一遍业务闭环与冻结绑定求值。

## 8. `dist/setup.json` 与 live 状态

`dist/setup.json` 记录最近一次 `setup.mjs`：`ok`、`degraded:false`、`checks`（mockHealth / externalTools / agentActive / agentNoPlugin / toolAllowlistCompiled / formPage / resultComponentPage / flowSteps / uiBindingsFrozen / publicInteractionPages / publicManifest / mockPrepare / mockGenerate / mockStatus / mockResult / mockModify / mockRegenerate / mockRegeneratedResultDiffers / mockNotFound / binding* / businessSmoke）、`tools[]`、`compiledNames`、`agent`、`businessSmoke`（含绑定物化预览，pushToken 已打码）。

> 运行栈需先部署 t9/t11/t12 的构建（t14 统一做）。部署前运行 setup 会失败并在 `error` 里写明原因（旧 admin-api 拒绝 `kind=component` / `flows custom` / `custom.*` 绑定），脚本不降级、不改平台代码。live 结果以 `dist/setup.json` 为准。

## 9. 常见问题

| 现象 | 排查 |
|---|---|
| setup 报 `mock 业务服务不可达` | 先启动 `mock-service.mjs`；或 `MOVO_MOCK_HOST_URL` 端口不对 |
| 工具调用 HTTP 502 / Connection refused | runtime host 容器访问不到 mock：确认 mock 监听 `0.0.0.0`、防火墙放行、`MOVO_MOCK_PUBLIC_URL=http://host.docker.internal:17893`；可在 chat-api 容器里 curl `/health` |
| 发布 400：`kind` / `custom` / `componentId` / `flows` 不支持 | 运行中的 admin-api 还是旧版本；需部署 t11 后端（t14 统一构建），业务侧不降级 |
| 抽屉没预填 / 模板没出来 | `open_form` 的 `data` 要是整值引用 `$.formData`（对象）；确认 `poster_prepare` 响应里 `formData.parsed/templates` 有值；看 `movo_ui.ui_binding_failed` warning 是否路径取不到 |
| 进度卡一直 0% / 不结束 | mock 终端 `[poster-mock]` 日志：404 = job 未注册在重试；403 = token 不匹配；`MOVO_GATEWAY_URL` 要宿主机可达 |
| 进度 100% 了但结果组件没出现 | 模型没调 `poster_edit`，或 `custom` 指令被门禁拦（job 步骤还没 done）；看 `movo_runs` 的 steps 与 `movo.runs.gate_blocked` warning；instructions 已要求 generate 后立刻 `poster_edit(waitSeconds:25)` |
| 结果组件空白 / 图不显示 | init 的 data 里 `imageUrl` 必须是 `data:image/svg+xml;base64,…`；`dataRef` payload 是否取到（`GET /api/ui/payloads/{ref}`）；组件脚本是否报错（opaque 沙箱下的 console 由 CustomComponentCard 捕获） |
| 点按钮没反应 / 没发消息 | 看 `MovoComponent.emit` 是否被注入（没有则组件退回 `movo:component-action` postMessage）；payload 是否超过 8000 字符（组件只发短字段）；模型是否按 instructions 处理 `[组件操作]` |
| 下载按钮没反应 | 沙箱 iframe 未开 `allow-downloads` 时浏览器可能拦截；链接带真实 `data:` href + `download`，可右键/新标签保存。不影响其他按钮 |
| `poster_edit` 返回 `not_ready` | 生成未完成：再调 `poster_edit(ticketId, waitSeconds:25)`；模型最多重试 2 次 |
| `poster_edit` 返回 `not_found` | `ticketId` 错或用了旧会话的任务：重新走确认→生成；instructions 要求用最近一次 `ticketId` |
| 修改要求没生效 | mock 只解析常见说法（`标题/时间/地点/尺寸/基调/亮点 改为…`、模板关键词）；无法解析时仍出 `version+1` 的新图并在 `instruction` 里回显原文；可同时传 `templateId`/字段覆盖做精确修改 |
