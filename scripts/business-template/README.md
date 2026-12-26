# 标准业务模板 · 参考实现 + 清单（T-0098）

> 给「新增一个业务」用的**可复制参考实现 + 文档清单**。不是生成器、不包含任何平台代码、**不依赖 DSH 插件**。
> 业务能力全部来自：现有 external HTTP 工具 + 业务 Agent 版本配置（`pages / flows / uiBindings / toolAllowlist`）+ 一份表单 HTML + 一个返回业务 JSON 的 HTTP 服务 + 一个 setup 脚本。
> 全程只调现有 admin-api / user-api；**不改 `services/`、`apps/`、`deploy/`**。平台缺什么，记成平台缺口，不算进业务搭建。

完整可运行的三步示例（open_form → job → artifact，含真实上传凭证、进度推送、可编辑回复与批注修订）在
[`../complaint-demo/`](../complaint-demo/README.md)。这里的 [`reference/`](reference/README.md) 是去掉业务细节的最小骨架，复制后改写即可。

## 1. 目录

| 文件 | 作用 |
|---|---|
| [CHECKLIST.md](CHECKLIST.md) | 新增一个标准业务的逐项检查清单（建议照顺序勾） |
| [reference/mock-business.mjs](reference/mock-business.mjs) | 最小 mock 业务服务骨架：`/health`、表单意图、建单、回复草稿；只返回业务 JSON |
| [reference/form.html](reference/form.html) | 最小交互页表单骨架：普通字段 + 真实上传 `file` 字段（`MovoForm` helper 用法） |
| [reference/instructions.md](reference/instructions.md) | Agent instructions 骨架：固定顺序、门禁提示、`{{..._TOOL}}` 占位符 |
| [reference/setup.mjs](reference/setup.mjs) | setup 骨架：建/更新 external HTTP 工具 → 算编译名 → 建/发布 Agent → 读回校验 → 公共接口探测 → 业务冒烟 |
| [reference/e2e-skeleton.mjs](reference/e2e-skeleton.mjs) | E2E 骨架：可跑的 API 冒烟 + 浏览器级 E2E 步骤注释 |
| [selftest.mjs](selftest.mjs) | 模板自身离线自检（文件、语法、helper 契约、骨架可跑） |

运行模板自检（离线，不需要 Docker / 模型；其中的 `node --check` 语法检查由 `selftest.mjs` 对每个参考脚本执行）：

```powershell
& 'D:\develop\dsh\resources\runtime\primary-runtime\dependencies\node\bin\node.exe' `
  D:\movo-poc\movo\scripts\business-template\selftest.mjs
```

## 2. 工作原理（先理解这四件事）

1. **业务接口只返回业务 JSON，不感知 UI。** 例如建单接口返回 `{ok:true, ticketId:"CPT-…", callbackToken:"cbt_…"}`，响应里**永远没有 `__movo_ui`**。external HTTP 工具把响应 JSON body 原样交给模型，这个 JSON 也是 `uiBindings` 的求值根。
2. **UI 指令由 Agent 版本的 `uiBindings[]` 声明式映射。** 每次工具成功且结果里没有显式 `__movo_ui` 时，运行时用 `payload.name`（= 工具**编译名**）找到绑定，求值 `when`、物化 `ui`，再走和以前完全相同的 `handle_tool_ui` 链路（open_form 建交互 / job 注册进度卡 / artifact 建可编辑文档）。映射失败只记 warning、不产出 UI，不影响工具结果。
3. **`flows[]` 是硬门禁。** 典型流程 `open_form → job → artifact`：用户没提交表单之前，建单工具即使被模型调用，`job` 指令也会被抑制（不注册 job、不出进度卡）；job 没到 `done`，`artifact` 指令不会产出。工具调用本身仍然成功，模型拿到业务 JSON。
4. **文件字段是真实上传。** 表单里 `<input type="file" data-bind="vouchers" multiple accept="image/*,.pdf">`，宿主注入的 `MovoForm` helper 负责鉴权上传并把文件引用合并进提交的 `values`；业务服务收到的是 `[{fileId,name,size,mime,url}]`（`url` 是带签名的下载地址，可直接 `fetch` 读取凭证字节）。

### 映射语言（`uiBindings[].ui`）

- `ui` 是一段普通 JSON，最终交给 movo.ui v2 指令校验。**字符串值**以 `$.` 开头 = 对工具结果 JSON 的**整值引用**（`$.a.b.0.c`，对象/数组/数字/布尔原样插入）；`$$.` 转义成字面量 `$.`；其它字符串是字面量。
- `when` 可选（如 `"$.ok"`）：取到布尔 true / 非空字符串 / 非零数字才产出，否则跳过 + warning。
- 限制：≤50 条；同一 `tool` 至多 1 条；`ui` ≤64KB；`ui.type` 必须是字面量 `open_form | job | artifact | custom.<name>`；路径段不能含 `__proto__` / `constructor` / `prototype`。
- 三种内置指令的形状（直接照抄改路径）：

```jsonc
// open_form：pageId 是 pages[].id（常来自业务 JSON，如 $.formId）
{ "type": "open_form", "pageId": "$.formId", "title": "$.title", "data": {} }

// job：jobId 全局唯一（如工单号），pushToken 是业务回调 token（公开给浏览器的指令里会被剥离）
{ "type": "job", "jobId": "$.ticketId", "pushToken": "$.callbackToken", "title": "投诉处理进度" }

// artifact（首次，新建文档）：html 必须放在 data.html；summary 放 data.summary
{ "type": "artifact", "title": "$.title", "data": { "html": "$.draftHtml", "summary": "$.summary" } }

// artifact（修订已有文档）：artifactId 是上一版产出物 id（art_ + 16 hex），由业务 JSON 回显
{ "type": "artifact", "artifactId": "$.documentRef", "title": "$.title", "data": { "html": "$.draftHtml", "summary": "$.summary" } }
```

> 设计文档 §2.1 的示例把 `html/summary` 写在顶层；实际 `normalize_directive` 要求 **`data.html`**，请以上面为准。

## 3. 新增一个标准业务：步骤

### 第 0 步 · 业务服务（宿主机 HTTP）

- 写一个真实 HTTP 服务（模板里是 `node:http`，零依赖），监听宿主机端口（模板 `17899`，示例 `17892`）。runtime host 在容器里，经 `http://host.docker.internal:<port>` 访问宿主机（与 `scripts/travel-demo/search-bridge.py` 同一个模式）。
- 接口只返回业务 JSON：至少「打开表单的意图 / 建单 / 取回复草稿」。响应里不要出现 `__movo_ui`。
- 业务校验失败也返回 200 + `{ok:false, code, message, fields?}`：这样模型能读到业务错误 JSON、`when:"$.ok"` 自动跳过 UI；HTTP 4xx/5xx 会被工具网关当失败，模型只拿到错误文本。
- 需要进度卡时，业务服务自己推进度（见第 4 步）。

### 第 1 步 · 定义 external HTTP 工具（现有 admin-api）

工具是 `type:"http"` 的 external tool，`config` 关键字段：

| 字段 | 说明 |
|---|---|
| `url` | 业务地址；Path 参数写 `{name}` 占位（如 `…/api/complaints/{ticketId}`） |
| `method` | `GET` / `POST` …（GET=read，其余=write 风险级） |
| `timeoutSeconds` | 工具超时；长轮询接口要留够（如 45） |
| `authType` / `headers` | 示例为 `none`；业务鉴权沿用现有 external tools 安全模型 |
| `inputSchema` | 节点数组 `{name, type: String\|Integer\|Number\|Boolean\|Object\|Array, location: Body\|Query\|Path\|Header, required, description}`；编译时变成模型的入参 JSON Schema |

注意：

- 参数会按 `location` 分流：`Path` 替换 `{name}`，`Query` 进查询串，`Body` 汇总成 JSON body。**同一参数不能既放 Path 又放 Body**，所以查进度接口把 `waitSeconds` 放 Query、`ticketId` 放 Path。
- 数组参数用 `type:"Array"` 且**不给 children**（编译为 `items:{}`，任意元素），在 `description` 里写清元素形状；否则 `items` 会带 `additionalProperties:false`，模型多传一个字段就会被工具参数校验拒绝。
- 工具描述（`description` / `usageHint`）就是模型看到的说明书，写清「何时调、先决条件、参数从哪来」。

### 第 2 步 · 算编译后的工具名（关键）

模型看到的工具名不是 `complaint_create`，而是编译名：

```
safe   = name 非 [a-zA-Z0-9_] 字符替成 "_"，去首尾 "_"，转小写，最多 80 字符
digest = sha256("http:{tool_id}:{name}").hex[:10]
编译名 = "askai_http_" + safe + "_" + digest
```

来源：`services/chat-api/app/dsh_runtime/profile/tools.py::_name`。**`toolAllowlist[]` 与 `uiBindings[].tool` 都必须写编译名**；`tool_id` 是创建工具后返回的 `id`，所以 setup 必须先建工具、再按 id 算名字、最后写 Agent 配置（模板 `setup.mjs` 的 `compiledToolName()` 可直接抄）。

### 第 3 步 · Agent 版本配置

用现有 `/admin-api/api/business-agents`（POST 创建 / PATCH 更新 / `POST /{id}/publish` 发布）。一次发布把 `pages / flows / uiBindings / toolAllowlist / instructions` 冻结进版本快照。

- **`key`**：`^[a-z][a-z0-9_-]{1,47}$`；**`pluginIds: []`**（标准业务不依赖 DSH 插件）。
- **`instructions`**：写清固定顺序与门禁提示（先开表单 → 只认 `[交互页提交]` → 建单 → 等 `ready:true` → 取草稿 → 按批注修订）。把 `{{OPEN_FORM_TOOL}}` 等占位符在 setup 里替换成编译名，模型就不必猜名字。
- **`pages[]`**：`{id, title, description, html, ttlSeconds(5–86400), display:"inline"|"drawer", schema}`。
  - `schema.fields[]` 类型：`text / select / textarea / number / date / checkbox / file`；`select`、`checkbox` 需要 `options:[{value,label}]`。
  - **`file` 字段**：`{name, label, type:"file", required, options:{maxFiles(默认1,≤10), maxSizeMb(默认10,≤50), accept:["image/*","application/pdf",".pdf"]}}`（平台上传硬上限 20MB）。提交时缺字段 / 空数组会被交互提交拒（400）。
  - `display:"inline"` 让表单卡片渲染在对话消息流里；`drawer` 是右侧抽屉。
- **`flows[]`**：`[{id, title, steps:[{type:"open_form", pageId}, {type:"job"}, {type:"artifact"}]}]`。步骤顺序就是硬门禁顺序；某步加 `"optional": true` 表示可跳过。没有 `flows` 的 Agent 完全不受影响。
- **`uiBindings[]`**：见 §2。通常每个「会产生界面」的工具一条；纯查询工具（如查进度）不配绑定，不会产出 UI。
- **`toolAllowlist`**：只放本业务要用的编译名（模板：5 个工具 → 5 个编译名）。空 allowlist 表示不加限制，标准业务不要留空。

### 第 4 步 · 进度推送（需要 job 卡时）

建单响应返回 `ticketId`（作 jobId，`^[A-Za-z0-9_.:\-]{4,128}$`）与 `callbackToken`（随机、≤256 字符）；`uiBindings` 把 `jobId/pushToken` 映射到 job 指令。业务服务随后主动推：

```
POST {MOVO_GATEWAY_URL}/askai-api/api/jobs/{jobId}/progress
Header: x-movo-job-token: <callbackToken>
Body:   { "status": "running"|"done", "percent": 5, "stage": "受理", "title": "投诉处理进度",
          "detail": { "text": "…", "replyReady": false } }
```

- `percent` 0→100；`status` 取 `queued|running|rendering|done|failed|cancelled`；不传 `status` 时 percent≥100 自动 `done`。
- **时序**：job 文档是在工具结果被处理时才注册的，而业务服务在 HTTP 响应时就已返回。所以第一次推送可能 404 `job_not_found` —— 必须退避重试（示例：首次延迟 ~1.8s，404/网络错误重试至多 15 次×500ms；403 表示 token 不匹配，别重试）。完整实现见 [`../complaint-demo/mock-service.mjs`](../complaint-demo/mock-service.mjs) 的 `scheduleProgress / pushProgress`。
- job 到 `done` 后 `movo_runs` 的 job 步骤才会标 done；**之后** artifact 指令才过得了门禁。示例业务的做法：`complaint_status(ticketId, waitSeconds)` 长轮询到「最后一次 100% 推送已被 MOVO 接受」后才返回 `ready:true`，模型再调取草稿工具。

### 第 5 步 · 表单 HTML（内联 / 抽屉）

- 自包含单文件 HTML：无外链脚本/样式；页面运行在 `sandbox="allow-scripts allow-forms"` 的 **opaque origin** iframe 里 —— 不能用 `localStorage/sessionStorage`，不能带凭证 `fetch` 宿主接口，只走 `postMessage` / 普通 DOM。
- 普通字段用 `data-bind="字段名"`；文件字段：`<input type="file" data-bind="vouchers" multiple accept="image/*,.pdf">`（`data-bind` 必填，`multiple` 可选）。
- 宿主把 helper **内联注入** srcdoc，页面不需要 `<script src>`：

```js
window.MovoForm.getFiles('vouchers')   // → [{fileId,name,size,mime,url}] 已上传引用（url 为带签名下载地址）
window.MovoForm.state('vouchers')      // → 'idle' | 'uploading' | 'done' | 'error'
window.MovoForm.onChange('vouchers', fn) // 上传状态变化时回调；也可监听 document 上的 'movo:files-changed' / 'movo:file-upload-error'
```

- 页面**只收集普通字段**放进 `values`；文件字段留给宿主在 `movo:form-submit` 时写入 `values.vouchers = [{fileId,name,size,mime,url}]`（单文件也是数组）。做必填校验时用 `MovoForm.state/getFiles` 判断（未就绪提示「请在对话中打开本表单并上传」）。
- 提交：`window.parent.postMessage({type:'movo:form-submit', pageId, action, values, labels}, '*')`；上报就绪：`{type:'movo:form-ready', pageId}`；接收预填：`{type:'movo:form-init', data:{prefill:{…}}}`。
- 不要依赖 `event.origin`（页面看到的是 `'null'`）；不要写 `__movo_ui`。更多细节见 `apps/user-web/src/components/interaction/README.md`（平台文档）。

### 第 6 步 · setup 脚本

模板 [`reference/setup.mjs`](reference/setup.mjs) 的流程（示例 [`../complaint-demo/setup.mjs`](../complaint-demo/setup.mjs) 是完整版）：

1. 读 tokens（`adminToken` / `userToken`），健康检查 mock（宿主机地址 `127.0.0.1:<port>`）；
2. `GET /admin-api/api/tools` → 按 `name` 找已有工具 → `PUT /api/tools/{id}` 或 `POST /api/tools`（POST 后后端强制 `disabled`，要再 `PATCH {status:"active"}`）；
3. 用返回的 `id` + `name` 算编译名；
4. 读 HTML / instructions → 组装配置 → `GET /admin-api/api/business-agents` 找 `key` → `PATCH` 或 `POST` → `POST /{id}/publish`；
5. 读回校验：`status=active`、`publishedVersion≥1`、`pluginIds=[]`、`toolAllowlist`=编译名、`display=inline`、`file` 字段与 options、`flows`、`uiBindings` 已冻结；
6. 用 user token 探测 `/askai-api/api/interaction-pages?agentKey=…`、`/interaction-pages/{pageId}?agentKey=…`、`/ui/manifest?agentKey=…`；
7. 直接对 mock 做业务冒烟（建单→状态→草稿→修订），并断言所有响应 `!containsMovoUi`；
8. 结果打印并写入 `<业务目录>/dist/setup.json`（含 ok、checks、compiledNames、agent 摘要）。

**不降级**：如果当前部署的后端还不支持 `uiBindings` / `schema file` 字段，保存或发布会被拒；脚本直接失败并写清原因，绝不回退成旧配置。

### 第 7 步 · E2E 验收（业务侧）

- API 级骨架可直接跑：[`reference/e2e-skeleton.mjs`](reference/e2e-skeleton.mjs)（自己拉起 mock，断言业务响应无 `__movo_ui`、绑定能物化出指令）。
- 浏览器级真实 E2E 由验收脚本（`overlay-verify/t98-complaint-e2e.mjs`）驱动真实平台 + 真实模型 + 真实上传文件，断言：内联表单与 iframe sandbox、真实上传状态与文件引用、提交消息、建单工具结果无 `__movo_ui` 而 `payload.ui` 出现、进度卡 0→100 的 SSE、产出物卡片/抽屉、手工编辑 v2、批注提交给 AI 修订 v3（resolved）、刷新后仍在、console/page error 为 0。步骤清单见模板 E2E 文件头注释与 [CHECKLIST.md](CHECKLIST.md)。

## 4. 常见坑（都踩过）

| 现象 | 原因 / 处理 |
|---|---|
| 模型调用工具报 `unknown tool` / allowlist 不生效 | `toolAllowlist` 写了展示名。要写编译名 `askai_http_<name>_<digest>` |
| `uiBindings` 不产出 UI，只有 warning `ui_binding_failed` | `tool` 没写编译名；路径取不到；`when` 为假；`normalize_directive` 拒绝（artifact 忘了 `data.html`） |
| 发布 400，提示 ui.type / tool 不合法 | `ui.type` 必须是字面量；`uiBindings[].tool` 要匹配 `^[a-zA-Z][a-zA-Z0-9_]{0,127}$`（编译名满足）；同一工具只能一条绑定 |
| 进度卡不出现 | 门禁：`open_form` 步骤还没 `done`（用户尚未提交交互）；或流程里没有 `job` 步骤 |
| 进度卡出现但一直 0% | 业务服务推送 404 `job_not_found`（job 还没注册）没重试；或 token 不匹配（403） |
| 进度 100% 了但草稿工具没产出文档 | 模型调取得太早，job 步骤还未标 done；用状态接口长轮询到「最终推送已被接受」后再取草稿 |
| 模型调用建单工具被拒 `invalid tool arguments` | `inputSchema` 的数组给了 children，`items.additionalProperties=false` 拒绝了模型多传的字段；改成 `type:"Array"` 不带 children，或让 description 精确列出字段 |
| 表单里上传按钮没反应 / 提交后没有文件 | 页面自己写了 `fetch` 上传或 `localStorage`（opaque origin 下不可用）；只需 `type="file" data-bind`，上传交给 `MovoForm` helper |
| 业务接口「被要求」返回 UI | 不需要也不应该。业务接口只返回业务 JSON，`uiBindings` 负责 UI |
| 改完 Agent 草稿没生效 | 只 `PATCH` 了草稿、没 `publish`；或发布后再改草稿（旧快照保持冻结）。重新 `publish` 出新版本 |

## 5. 边界

- 模板只提供**可复制的参考实现 + 清单**，不做 CLI 生成器、不做 Admin 可视化编辑。
- 不引入 DSH 插件、不改平台源码 / 部署 / compose；业务侧需要的任何平台能力缺口，回报给项目负责人并记为平台缺口。
- 真实模型编排仍由 Agent 的 instructions + 工具驱动；`movo_runs` 台账只落库 + API，不提供用户可见的流程 UI。
