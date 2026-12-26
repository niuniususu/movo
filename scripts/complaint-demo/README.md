# 投诉处理单（complaint-desk）· T-0098 第三个验收业务

> 业务接口只返回业务 JSON（**不含 `__movo_ui`**）；交互页表单、进度卡、可编辑回复文档都由业务 Agent 版本里的 `uiBindings[]` 声明式映射出来。
> 业务侧**不写 DSH 插件、不改平台代码**：能力 = 现有 external HTTP 工具 + Agent 配置（pages / flows / uiBindings / toolAllowlist）+ 一个表单 HTML + 一个本地 mock 业务服务 + 一个 setup 脚本。
> 新业务搭建方法见 [`../business-template/README.md`](../business-template/README.md) 与 [`CHECKLIST.md`](../business-template/CHECKLIST.md)。

场景：用户提交投诉并**真实上传凭证** → 内联表单必填校验 → 提交 → 业务 Agent 建单（`uiBindings` → `job` 进度卡）→ mock 业务服务真实推送进度 `0→100%`（受理 → 核实 → 处理 → 回复草稿）→ 处理完成后 Agent 取回复草稿（`uiBindings` → 可编辑 `artifact`）→ 用户可直接编辑（v2）或加批注提交给 AI 修订（v3，resolved）。

## 1. 文件

| 文件 | 作用 |
|---|---|
| `mock-service.mjs` | 本地 mock 业务服务（`node:http`，零依赖，端口 17892）：表单意图、建单、查进度（可长轮询）、回复草稿、批注修订；按 callbackToken 向 MOVO Job Hub 推真实进度；经签名 `url` 读取凭证字节做校验 |
| `complaint-form.html` | 投诉表单页（内联）：投诉类型 / 订单号 / 联系人 / 联系电话 / 诉求 / 情况描述 / **投诉凭证 `file` 字段**（真实上传，helper = `MovoForm`）；必填校验、上传状态提示、预填 |
| `instructions.md` | 投诉处理专员 instructions（`{{…_TOOL}}` 占位符由 setup 换成编译后的工具名）：固定顺序、门禁提示、等待处理、取草稿、按批注修订 |
| `agent-config.mjs` | 纯函数：external HTTP 工具定义 `toolDefinitions()`、编译名 `compiledToolName()`、Agent 配置 `buildComplaintAgentConfig()`（pages / flows / uiBindings / toolAllowlist）、离线求值 `evaluateBindings()`（仅自检用） |
| `setup.mjs` | 一键配置：健康检查 → 经 admin API 建/更新 5 个 external tools → 算编译名 → 创建/更新并发布 Agent `complaint-desk` → 读回校验 → 公共接口探测 → 业务冒烟 → 写 `dist/setup.json`；**不降级** |
| `selftest.mjs` | 离线自检（不联网、不需要 Docker/模型）：语法、配置、uiBindings 求值、表单无头测试、mock 离线端到端（伪造 MOVO Job 网关）、模板清单 |
| `e2e-smoke.mjs` | 对运行中 mock 的业务 API 冒烟（不带 tokens；`x-mock-no-push` 跳过真实推送） |
| `dist/setup.json` | 最近一次 live setup 的结果（ok / checks / compiledNames / tools / agent / businessSmoke） |
| `README.md` | 本文件 |

## 2. 快速开始（宿主机）

先确认运行栈是**已部署 t1–t5 的版本**（`uiBindings` + `movo_runs` 门禁 + 真实上传后端 + 前端上传桥/opaque 沙箱）。旧镜像会在 setup 发布时报 400（schema file 字段或 uiBindings 不支持）——这是预期，等验收阶段统一构建部署，业务侧不降级、不改平台代码。

```powershell
$node = 'D:\develop\dsh\resources\runtime\primary-runtime\dependencies\node\bin\node.exe'
cd D:\movo-poc\movo

# 1) 启动 mock 业务服务（前台；默认 0.0.0.0:17892）
& $node scripts\complaint-demo\mock-service.mjs

# 2) 另开一个终端：离线自检（不需要 mock 在跑）
& $node scripts\complaint-demo\selftest.mjs

# 3) 对运行中的 mock 做业务冒烟
& $node scripts\complaint-demo\e2e-smoke.mjs

# 4) live setup（需要 mock 在跑 + tokens 文件；默认 http://localhost:3000 与 D:/movo-poc/poc/tokens.json）
& $node scripts\complaint-demo\setup.mjs
```

环境变量：

| 变量 | 默认 | 说明 |
|---|---|---|
| `PORT` | `17892` | mock 监听端口（改端口要同时改 `MOVO_MOCK_PUBLIC_URL` / `MOVO_MOCK_HOST_URL`） |
| `HOST` | `0.0.0.0` | 监听地址（容器经 `host.docker.internal` 访问宿主机端口） |
| `MOVO_GATEWAY_URL` | `http://localhost:3000` | mock 推送进度走的网关（宿主机视角） |
| `MOVO_JOB_PUSH` | `1` | `0` = 只记账不推送（离线调试；业务会立即走完脚本） |
| `MOVO_PUSH_INITIAL_DELAY_MS` | `1800` | 建单后首次推送前延迟（等 job 指令在 MOVO 注册） |
| `MOVO_PUSH_STEP_MS` | `750` | 相邻推送间隔；8 次推送总时长 ≈ 1.8 + 7×0.75 ≈ 7s |
| `MOVO_PUSH_MAX_ATTEMPTS` / `MOVO_PUSH_RETRY_MS` | `15` / `500` | 单次推送遇 404/网络错误的退避重试（403 不重试） |
| `MOVO_BASE_URL` | `http://localhost:3000` | setup 访问的网关 |
| `MOVO_TOKENS` | `D:/movo-poc/poc/tokens.json` | 需含 `adminToken`、`userToken` |
| `MOVO_MOCK_PUBLIC_URL` | `http://host.docker.internal:17892` | 写进 external HTTP 工具配置的 mock 地址（runtime host 容器视角） |
| `MOVO_MOCK_HOST_URL` | `http://127.0.0.1:17892` | setup / e2e-smoke 直连 mock 的地址（宿主机视角） |
| `MOVO_COMPLAINT_SETUP_OUT` | `scripts/complaint-demo/dist/setup.json` | setup 结果输出路径 |

**停止 mock**：在运行它的终端按 `Ctrl+C`（服务收到 SIGINT/SIGTERM 会等待进行中的推送后退出）；或另开终端
`Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*complaint-demo*mock-service.mjs*' } | ForEach-Object { Stop-Process -Id $_.ProcessId }`
（只会匹配本 mock 的 node 进程；停止前确认 CommandLine 是你要停的那条）。

## 3. mock 业务服务契约（`mock-service.mjs`）

所有响应都是业务 JSON，**永远没有 `__movo_ui`**（`selftest` 对每个捕获的响应逐一断言）。业务校验失败返回 HTTP 200 + `{ok:false, code, message, fields}`。

| 方法与路径 | 用途 | 响应（要点） |
|---|---|---|
| `GET /health` | 健康检查 | `{ok:true, service:"complaint-demo-mock", formId:"complaint-form", tickets, pushEnabled}` |
| `POST /api/complaint-form-intent` | 打开表单前取业务意图（`topic` 可选） | `{ok:true, formId:"complaint-form", title:"提交投诉信息", summary, requiredFields, complaintTypes, demands}` |
| `POST /api/complaints` | 建单（入参 = 表单 values：`complaintType, orderNo, contactName, contactPhone, demand, description, vouchers[]`） | `{ok:true, ticketId:"CPT-YYYYMMDD-XXXXXXXX", callbackToken:"cbt_…", status:"accepted", stage:"受理", percent:0, voucherCount, vouchersReadable, estimatedSeconds, message, createdAt}`；校验失败 `{ok:false, code:"invalid_request", message, fields:[{field,message}]}` |
| `GET /api/complaints/{ticketId}?waitSeconds=N` | 查进度；`waitSeconds`（0–25）>0 时长轮询到处理完成或超时 | `{ok:true, ticketId, status:"processing"\|"done", stage, percent, ready, replyReady, statusLabel, stages:[{name,percent,reached}], message, voucherChecks:[{fileId,name,readable,bytes,sha256,reason}], createdAt, updatedAt}`；**不含 callbackToken**；未知工单 `{ok:false, code:"not_found"}` |
| `GET /api/complaints/{ticketId}/reply-draft` | 取回复草稿 | 未完成 `{ok:false, code:"not_ready", status, stage, percent, message}`；完成 `{ok:true, ticketId, status:"done", title, summary, draftHtml, replyVersion, generatedAt, editorNote}` |
| `POST /api/complaints/{ticketId}/reply-revision` | 按批注生成下一版（入参 `{documentRef, revisionNote}`；`documentRef` = 上一版回复文档引用，格式 `art_` + 16 hex） | `{ok:true, ticketId, documentRef（回显）, title, summary, draftHtml, replyVersion（递增）, revision:{sequence,note,at}, message}`；错误码 `invalid_document_ref` / `missing_revision_note` / `not_ready` / `not_found` |

说明：

- 投诉类型：商品质量问题 / 物流配送问题 / 服务态度问题 / 价格与发票问题 / 其他问题；诉求：退款 / 换货/补发 / 赔偿 / 道歉与整改 / 其他诉求；手机号须为 11 位大陆手机号；描述 ≥5 字；`vouchers` 至少 1 项且每项有 `fileId`。
- **凭证读取**：交互页提交的 `values.vouchers` 每项为 `{fileId,name,size,mime,url}`（`url` 是平台上传返回的带签名下载地址，约 1h 有效，GET 即可、无需 cookie/Authorization）。建单时 mock 用短超时 GET 每个 `url`，记录 `voucherChecks[].readable/bytes/sha256`（读取失败只记录 `reason`，不阻塞建单）。只传 `fileId` 不带 `url` 时记为 `readable:false, reason:"no_url"`。
- **回复草稿 HTML**：`draftHtml` 是自包含静态文档（内联 CSS、无 `<script>`、无外链）；用户输入（描述、姓名、订单号、凭证名、批注）全部 HTML 转义。正文是叶子文本元素，产出物桥会自动把它们变成可编辑区域。
- **修订**：mock 不知道产出物的存在，只按 `documentRef` 回显并生成下一版 HTML（追加「修订说明」段落、`replyVersion` 递增、标题不变）。首次取草稿没有 `documentRef` 入参，所以首次绑定**不带** `artifactId`；修订走单独的 `complaint_revise_reply` 工具与带 `artifactId:"$.documentRef"` 的绑定。
- 仅测试用：请求头 `x-mock-no-push: 1` 跳过真实进度推送并立即走完进度脚本（`setup.mjs` 业务冒烟用它；工具调用不会带这个头）。

### 进度推送（真实 HTTP，到 MOVO Job Hub）

建单响应里的 `ticketId` 用作 `jobId`，`callbackToken` 用作 job 指令的 `pushToken`（只在 `uiBindings` 内部进入 `handle_tool_ui`，公开给浏览器的 `payload.ui` 不含它）。mock 建单后异步推 8 次：

```
POST {MOVO_GATEWAY_URL}/askai-api/api/jobs/{ticketId}/progress
Header: x-movo-job-token: {callbackToken}
Body:   { status:"running"|"done", percent, stage, title:"投诉处理进度", detail:{code,text,ticketId,stageIndex,replyReady} }
```

| 次序 | percent | status | stage |
|---|---|---|---|
| 1 | 5 | running | 受理 |
| 2 | 15 | running | 受理 |
| 3 | 32 | running | 核实 |
| 4 | 48 | running | 核实 |
| 5 | 64 | running | 处理 |
| 6 | 80 | running | 处理 |
| 7 | 92 | running | 回复草稿 |
| 8 | 100 | **done** | 回复草稿（`detail.replyReady:true`） |

时序：job 文档是在工具结果被处理时才注册的，所以首次推送前延迟 ~1.8s；遇到 `404 job_not_found` 或网络错误按 500ms 退避重试（最多 15 次）；403（token 不匹配）立即停止。**只有最终 100% 推送被接受后 mock 才把工单标为 done**，`complaint_status` 长轮询随之返回 `ready:true`——此时 `movo_runs` 的 job 步骤已 done，模型再调取草稿工具才过得了 `artifact` 门禁。

## 4. external HTTP 工具（经现有 `/admin-api/api/tools` 创建）

setup 会创建/更新 5 个 `type:"http"`、`status:"active"` 的工具，`url` 指向 `http://host.docker.internal:17892`：

| 展示名 `name` | 方法 / 路径 | 入参 | 配 UI 绑定？ |
|---|---|---|---|
| `complaint_open_form` | POST `/api/complaint-form-intent` | `topic`(可选, Body) | ✅ `open_form` |
| `complaint_create` | POST `/api/complaints` | `complaintType, orderNo, contactName, contactPhone, demand, description, vouchers`(Body, 必填) | ✅ `job` |
| `complaint_status` | GET `/api/complaints/{ticketId}` | `ticketId`(Path), `waitSeconds`(Query) | ❌ 纯查询 |
| `complaint_reply_draft` | GET `/api/complaints/{ticketId}/reply-draft` | `ticketId`(Path) | ✅ `artifact`（新建） |
| `complaint_revise_reply` | POST `/api/complaints/{ticketId}/reply-revision` | `ticketId`(Path), `documentRef`, `revisionNote`(Body) | ✅ `artifact`（带 artifactId，追加版本） |

编译名（模型看到的工具名 / `toolAllowlist` / `uiBindings[].tool`）：

```
askai_http_complaint_open_form_<sha256("http:{tool_id}:complaint_open_form")[:10]>
askai_http_complaint_create_<…>
askai_http_complaint_status_<…>
askai_http_complaint_reply_draft_<…>
askai_http_complaint_revise_reply_<…>
```

具体值见 `dist/setup.json` 的 `compiledNames`。工具在 admin 里显示的是 `name`（`complaint_*`），模型侧是编译名；`instructions.md` 里的占位符由 setup 替换成编译名，模型无需猜。

`complaint_status` 的 `timeoutSeconds` 为 45、`waitSeconds` 最长 25；`complaint_create` 的 `vouchers` 入参是 `type:"Array"` 且不带 children（元素形状写在 description），避免模型多传字段被入参校验拒绝。

## 5. 业务 Agent `complaint-desk`

由 setup 经 `/admin-api/api/business-agents` 创建/更新并 `publish`（一次发布把以下配置冻结进版本快照；`pluginIds: []`，无降级）：

- **instructions**：先开表单 → 只认 `[交互页提交]` 才建单（没提交表单就要求建单时不要调工具、不编造工单号）→ 建单成功后调 `complaint_status(ticketId, waitSeconds:20)`，`ready:false` 再等最多 3 次 → `ready:true` 调 `complaint_reply_draft(ticketId)` → 收到 `[路书批注]`（带 `artifactId/comments/html`）时调 `complaint_revise_reply(ticketId, documentRef=artifactId, revisionNote)`；不复述 `callbackToken`，不编造结论。
- **pages**：`[{ id:"complaint-form", title:"提交投诉信息", display:"inline", ttlSeconds:1800, html: complaint-form.html, schema:{fields:[…]} }]`
  - 字段：`complaintType`(select*, 5 项) / `orderNo`(text*) / `contactName`(text*) / `contactPhone`(text*) / `demand`(select*, 5 项) / `description`(textarea*) / `vouchers`(**file***, `options:{maxFiles:3, maxSizeMb:10, accept:["image/*","application/pdf",".pdf"]}`)
- **flows**：`[{ id:"complaint-handling", title:"投诉处理（受理→核实→处理→回复草稿）", steps:[{type:"open_form",pageId:"complaint-form"}, {type:"job"}, {type:"artifact"}] }]` —— 顺序即硬门禁：表单提交前建单的 job 指令被抑制；job 未 done 前 artifact 指令被抑制（工具本身仍成功，模型只拿到业务 JSON）。
- **uiBindings**（4 条，全部 `when:"$.ok"`、`tool` 为编译名）：

```jsonc
{ "tool": "<编译名 complaint_open_form>", "when": "$.ok",
  "ui": { "type": "open_form", "title": "$.title", "pageId": "$.formId", "data": {} } }

{ "tool": "<编译名 complaint_create>", "when": "$.ok",
  "ui": { "type": "job", "title": "投诉处理进度", "jobId": "$.ticketId", "pushToken": "$.callbackToken" } }

{ "tool": "<编译名 complaint_reply_draft>", "when": "$.ok",
  "ui": { "type": "artifact", "title": "$.title", "data": { "html": "$.draftHtml", "summary": "$.summary" } } }

{ "tool": "<编译名 complaint_revise_reply>", "when": "$.ok",
  "ui": { "type": "artifact", "artifactId": "$.documentRef", "title": "$.title",
          "data": { "html": "$.draftHtml", "summary": "$.summary" } } }
```

  `complaint_status` 没有绑定，不会产出 UI。`when` 为假（如 `ok:false` 的 `not_ready`/`invalid_request`）或路径取不到 → 不产出 UI + 服务端 warning，工具结果照常给模型。
- **toolAllowlist**：上表 5 个编译名。

## 6. 表单 `complaint-form.html`（内联，opaque origin 沙箱）

- 不引用任何外部资源；无 `localStorage/sessionStorage`、无 `fetch(`；只通过 `postMessage` 与宿主通信（`movo:form-ready` / 接收 `movo:form-init` 预填 / `movo:form-submit` 提交）。
- 文件字段按平台 helper 契约写：`<input id="f-vouchers" data-bind="vouchers" name="vouchers" type="file" multiple accept="image/*,.pdf" aria-required="true">`。宿主把 `MovoForm` helper 内联注入 srcdoc；页面用 `MovoForm.state('vouchers')` 与 `MovoForm.getFiles('vouchers')` 做必填校验与状态提示，并 `MovoForm.onChange('vouchers', refresh)` 订阅变化；也监听 `movo:files-changed` / `movo:file-upload-error`。**页面不自己组装 `values.vouchers`**：宿主在收到 `movo:form-submit` 时自动把已上传引用（`[{fileId,name,size,mime,url}]`，单文件也是数组）合并进 `values.vouchers`。
- 必填校验（按钮禁用 + 底部提示 + 字段级提示）：投诉类型、订单号、联系人、11 位手机号、诉求、描述 ≥5 字、至少 1 份已上传凭证；上传中 / 上传失败 / 超过 3 份分别提示；不在宿主里（无 `MovoForm`）时提示「请在对话中打开本表单并上传投诉凭证」且不能提交。
- 提交：`postMessage({type:'movo:form-submit', pageId:'complaint-form', action:'submit_complaint', values:{complaintType,orderNo,contactName,contactPhone,demand,description}, labels:{…,vouchers:'投诉凭证'}}, '*')`（`values` 不带 vouchers，由宿主补齐）。
- 页内只读测试钩子 `window.__complaintForm = {collect, problemOf, fill, refresh, submit, …}` 供 `selftest.mjs` 的无头 DOM shim 使用（不参与业务逻辑）。

## 7. 验收场景（真实 E2E 由 `overlay-verify/t98-complaint-e2e.mjs` 执行）

1. 用户说想投诉 → 模型调 `complaint_open_form` → 业务 JSON（无 `__movo_ui`）→ `uiBindings` 产出 `open_form` → 对话内出现内联表单（`movo_runs` 新建，open_form=in_progress）。
2. 在表单里**选择真实文件**上传 → `input.dataset.movoUploadState === 'done'`、状态行显示「已上传 N 份凭证：文件名」；提交后 `[交互页提交]` 消息里的 `values.vouchers` 含 `fileId/name/size/mime/url`。
3. 模型调 `complaint_create` → 业务响应无 `__movo_ui` → `uiBindings` 产出 `job` → 进度卡注册（`movo_runs` open_form=done，job=in_progress）；mock 经 `x-movo-job-token` 推 8 次进度，进度卡 SSE 原地 0→100%，最终 done（job 步骤 done）。
4. 模型调 `complaint_status(waitSeconds)` 等到 `ready:true` → 调 `complaint_reply_draft` → 业务响应无 `__movo_ui` → `uiBindings` 产出 `artifact` → 对话内产出物卡片；打开右侧栏查看，正文可直接点击编辑并保存为 v2。
5. 在产出物里加一条评论并提交给 AI → 对话收到 `[路书批注] {artifactId,title,version,comments,html}` → 模型调 `complaint_revise_reply(ticketId, documentRef=artifactId, revisionNote)` → 业务 JSON 回显 `documentRef` → `uiBindings` 产出带 `artifactId` 的 `artifact` → 追加 v3，评论 resolved。
6. 刷新后对话历史 / 产出物抽屉仍在；`movo_runs` 完成（open_form/job/artifact 均 done）；console/page error 为 0。
7. 门禁：未提交表单前直接让模型建单 → 工具调用成功但 job 指令被抑制（无进度卡，`movo_runs` 有 blocked warning）。

离线自检（`selftest.mjs`）覆盖其中可离线验证的部分：配置/绑定求值、表单无头逻辑、mock 的进度推送与 404 重试、凭证字节读取与 sha256、XSS 转义、所有响应无 `__movo_ui`、模板清单。`setup.mjs` 的 `businessSmoke` 在真实运行栈上再验一遍「建单 → 状态 → 草稿 → 修订」业务闭环与冻结后的绑定求值。

## 8. `dist/setup.json` 与 live 状态

`dist/setup.json` 记录最近一次 `setup.mjs` 运行：`ok`、`degraded:false`、`checks`（mockHealth / externalTools / toolReachabilityFromContainer / agentActive / agentNoPlugin / toolAllowlistCompiled / pageInline / voucherFileField / flowSteps / uiBindingsFrozen / publicInteractionPages / publicManifest / mockIntent / mockCreate / mockStatus / mockDraft / mockRevision / binding* / businessSmoke）、`tools[]`（id、action、compiledName、url）、`compiledNames`、`agent`（status、publishedVersion、pages、flows、uiBindings）、`businessSmoke`（含绑定物化预览，pushToken 已打码）。

- `toolReachabilityFromContainer`：用 admin-api 已有的「测试工具」接口（`POST /admin-api/api/tools/{id}/test`）让 admin-api 容器经 `http://host.docker.internal:17892` 调 mock 的 `/api/complaint-form-intent`，证明容器→宿主机端口真实可达且响应是纯业务 JSON。
- **部署前状态**：在 t6 重建并部署 t1–t5 的镜像之前，运行中的 admin-api 仍是旧版，`publish` 会以 400 拒绝 `schema field vouchers type=file`（如实写进 `dist/setup.json` 的 `ok:false` + `error`，脚本不降级）。此时已经成功完成的是：mock 健康检查、5 个 external tools 的创建/更新与激活、编译名计算、Agent 草稿保存（未发布）、容器内工具连通性测试。**t6 重建部署后重跑 `setup.mjs`** 即可完成发布与全部校验，`dist/setup.json` 变为 `ok:true`；live 结果以该文件为准。

## 9. 常见问题

| 现象 | 排查 |
|---|---|
| setup 报 `mock 业务服务不可达` | 先启动 `mock-service.mjs`；或 `MOVO_MOCK_HOST_URL` 端口不对 |
| 工具调用报 `HTTP 502` / `Connection refused` | runtime host 容器访问不到 mock：确认 mock 监听 `0.0.0.0`、端口未被防火墙拦、`MOVO_MOCK_PUBLIC_URL` 是 `http://host.docker.internal:17892`（容器视角）；可先在容器里 `curl http://host.docker.internal:17892/health` |
| 发布 400：schema field type `file` 不支持 / uiBindings 不识别 | 运行中的 admin-api 还是旧版本；需部署 t1/t5 后端（t6 统一构建），业务侧不降级 |
| 发布了但界面没变 | 只 PATCH 了草稿没 publish；或发布后改了草稿（旧快照冻结）。重跑 setup（会 PATCH + publish 新版本） |
| 进度卡一直 0% / 不结束 | mock 的推送日志（终端 `[complaint-mock]` 行）：404 = job 还没注册在重试；403 = token 不匹配；`MOVO_GATEWAY_URL` 要从宿主机可达（默认 `http://localhost:3000`） |
| 表单提交按钮一直灰 | 看底部提示：哪一项没填；凭证需要 `MovoForm.state('vouchers')==='done'` 且 `getFiles().length≥1`（上传中/失败有单独提示）；不在对话里打开时无 helper |
| 草稿工具返回 `not_ready` | 还没处理完：再次 `complaint_status(ticketId, waitSeconds:20)`，`ready:true` 后再取草稿 |
| 修订工具返回 `invalid_document_ref` | `documentRef` 必须是批注消息里的 `artifactId`（`art_` + 16 hex），原样传入 |
