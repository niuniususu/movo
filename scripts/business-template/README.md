# 标准业务模板 · 参考实现 + 清单（T-0098）

> 给「新增一个业务」用的**可复制参考实现 + 文档清单**。不是生成器、不包含任何平台代码、**不依赖 DSH 插件**。
> 业务能力全部来自：现有 external HTTP 工具 + 业务 Agent 版本配置（`pages / flows / uiBindings / toolAllowlist`）+ 一份表单 HTML + 一个返回业务 JSON 的 HTTP 服务 + 一个 setup 脚本。
> 全程只调现有 admin-api / user-api；**不改 `services/`、`apps/`、`deploy/`**。平台缺什么，记成平台缺口，不算进业务搭建。

完整可运行的示例（open_form → job → artifact，含真实上传凭证、进度推送、可编辑回复与批注修订）在
[`../complaint-demo/`](../complaint-demo/README.md)；「表单 → job → 自定义比选组件 → artifact」四步、由组件动作驱动后续 artifact 的实例在
[`../trip-demo/`](../trip-demo/README.md)。这里的 [`reference/`](reference/README.md) 是去掉业务细节的最小骨架，复制后改写即可。

## 1. 目录

| 文件 | 作用 |
|---|---|
| [CHECKLIST.md](CHECKLIST.md) | 新增一个标准业务的逐项检查清单（建议照顺序勾） |
| [reference/mock-business.mjs](reference/mock-business.mjs) | 最小 mock 业务服务骨架：`/health`、表单意图、建单、回复草稿；只返回业务 JSON |
| [reference/form.html](reference/form.html) | 最小交互页表单骨架：普通字段 + 真实上传 `file` 字段（`MovoForm` helper 用法） |
| [reference/instructions.md](reference/instructions.md) | Agent instructions 骨架：固定顺序、门禁提示、`{{..._TOOL}}` 占位符 |
| [reference/setup.mjs](reference/setup.mjs) | setup 骨架：建/更新 external HTTP 工具 → 算编译名 → 建/发布 Agent → 读回校验 → 公共接口探测 → 业务冒烟 |
| [reference/e2e-skeleton.mjs](reference/e2e-skeleton.mjs) | E2E 骨架：可跑的 API 冒烟 + 浏览器级 E2E 步骤注释 |
| [selftest.mjs](selftest.mjs) | 模板自身离线自检（文件、语法、helper 契约、骨架可跑、编排文档与示例组件齐全） |
| [examples/result-card.component.html](examples/result-card.component.html) | 可直接复制的**自定义组件**示例（接收 `movo:component-init` 数据、`MovoComponent.emit` 发动作、自包含无外链） |
| [examples/ai-generate-component-prompt.md](examples/ai-generate-component-prompt.md) | 「让 AI 生成组件」的提示模板 + 审核清单 + 业务侧接线片段 |

四个完整走通的实例（都只用 external HTTP 工具 + 本模板的配置方式，不写 DSH 插件）：

- [`../complaint-demo/`](../complaint-demo/README.md)：`open_form`（内联表单 + 真实上传 `file`）→ `job`（进度推送）→ `artifact`（可编辑回复 + 批注修订）。
- [`../poster-demo/`](../poster-demo/README.md)：用户在对话输入框上传方案文档（平台解析卡）→ `open_form`（抽屉确认表单，无 file）→ `job`（进度卡）→ `custom.posterResult`（自定义结果组件：图 + 下载 / 再来一张 / 我要修改），并有对话改稿与问答分支。
- [`../trip-demo/`](../trip-demo/README.md)：`open_form`（内联出行需求表单，无 file）→ `job`（8 阶段进度）→ `custom.tripOptions`（三套方案比较卡：choose / revise）→ `artifact`（选定方案后的出团确认书）；组件页带 `actions` 元数据，流程见 §5.5 / §5.6。
- [`../bid-demo/`](../bid-demo/README.md)：标书编制助手 `bid-desk`（mock 端口 17895）：`open_form`（内联投标需求表单）→ `job`（8 阶段进度）→ **`custom.bidReview` 中途审校看板**（评分项覆盖矩阵 / 资格条件清单 / 待补充风险 / 章节蓝图；`confirm` → `bid_assemble` 出逐章投标书 artifact，「需要修改」→ 重新编制）→ `artifact`；同样带 `actions` 元数据，支持 feedback 改版（第 3 章深化、预算重算、泛化定制）。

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
  - `kind:"component"` 的自定义组件页还可以声明 `actions` 动作元数据（T-0101 F1，形状、约束与消息卡片渲染见 §5.5）；**只有 component 页能带**，表单页不要写；组件页不需要 `schema` / `ttlSeconds`。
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
| `[组件操作]` 卡标题只显示「组件操作」、字段是英文 key | 组件页没有 `actions` 元数据（旧栈读回丢失 / 没发布 / 没写）或 `action` 不在 `actions` 里；前端静默回退（标题、徽标用原 `action`、字段用原 key），不报错。按 §5.5 声明并断言 `page.actions` 读回与公共页输出 |
| 发布 400：`flow … custom step needs componentId` / `actions must be an array` / `actions are only allowed on kind=component pages` | T-0101 F1 校验：`custom` 步骤必须带指向 component 页的 `componentId`；`actions` 只放 component 页、≤20 项、`name/label/fields` 约束见 §5.5。当前部署若还是旧 admin-api，需要重建/部署新栈，不要删字段降级 |
| `[组件操作]` 用户消息又变回一长串 JSON 蓝气泡 | 消息前缀后的 JSON 不合法或 `componentId` 为空 / `action` 不匹配 `^[A-Za-z][A-Za-z0-9_.:-]{0,63}$`（组件 `emit` 的 action 必须满足该正则）；修组件与 actions 名字，历史消息也会按同一规则重新渲染 |

## 5. 流程 / 组件 / 工具怎么编排

一个业务 = **工具**（external HTTP，业务能力）+ **uiBindings**（工具结果 JSON → 哪种 UI 指令）+ **pages**（指令用到的表单 / 组件 HTML）+ **flows**（步骤顺序、硬门禁、步骤徽标）+ **instructions**（模型何时调哪个工具、怎么处理组件动作）。

### 5.1 三种东西的分工

| 你定义的东西 | 位置 | 作用 |
|---|---|---|
| external HTTP 工具 | admin `/api/tools`（setup 脚本写） | 给模型调用的业务能力；返回业务 JSON（无 `__movo_ui`） |
| `uiBindings[]` | Agent 版本配置（发布冻结） | 成功工具结果 + `when` 为真 → 物化出一条 movo.ui 指令（`open_form` / `job` / `artifact` / `custom.<name>`） |
| `pages[]` | Agent 版本配置 | 指令指向的界面：`kind:"form"` 交互表单（inline/drawer）或 `kind:"component"` 自定义 HTML 组件（inline） |
| `flows[]` | Agent 版本配置 | 一串步骤与标题；既是硬门禁（前置步骤没 done 就抑制该指令），也是步骤徽标与 `movo_runs` 台账的来源 |

**编排一个业务的思路**：先写 `instructions` 里希望模型走的顺序（例如「先确认信息 → 再生成 → 最后出结果」）→ 每一步选一种内置组件或自定义组件 → 决定哪个工具的结果映射成哪种指令（`uiBindings`）→ 把这几步写成 `flows[].steps[]`（顺序 = 门禁顺序，带 `title`）→ 组件上的动作由 instructions 规定模型收到 `[组件操作]` 后调用哪个工具，从而形成闭环。

### 5.2 内置组件清单（优先复用）

| 界面 | 触发方式（指令） | 配置 / 数据 | 说明 |
|---|---|---|---|
| **附件解析卡** | 平台自动：用户在对话输入框上传文档（docx/pdf/txt/md/html/…）后由解析层给出 | 不需要业务配置 | 显示文件名、解析状态（解析中/已解析 N 页 N 字/失败/不支持）与可展开的 markdown 预览；同时把解析摘要注入回合提示词供模型读取，**不写入用户消息正文**。业务不要自己再做「上传解析」表单 |
| **交互表单**（inline / drawer） | `{"type":"open_form","pageId":"<pageId>","title":"…","data":{…}}`（`data` 可整值引用 `$.formData` 做预填） | `pages[]`：`kind:"form"`（缺省），`display:"inline"` 或 `"drawer"`，`schema.fields[]`，可选 `ttlSeconds` | 用户提交 → `[交互页提交] {interactionId,pageId,action,values,labels,…}` 作为用户消息回到同一会话；`schema` 做提交校验；`file` 字段走 `MovoForm` 上传 helper |
| **Job 进度卡** | `{"type":"job","jobId":"$.ticketId","pushToken":"$.callbackToken","title":"…"}` | 业务服务主动推 `POST /askai-api/api/jobs/{jobId}/progress`（`x-movo-job-token`） | 0→100 原地更新（SSE）；`done` 后该 flow 步骤才 `done`；`pushToken` 不会出现在公开 `payload.ui` |
| **Artifact 可编辑卡** | `{"type":"artifact","title":"$.title","data":{"html":"$.draftHtml","summary":"$.summary"}}`（修订加 `"artifactId":"$.documentRef"`） | 业务返回完整静态 HTML（自包含、无脚本） | 对话内卡片 + 右侧栏查看/编辑正文/批注提交给 AI 修订/版本历史；支持 `[路书批注]` 修订闭环 |
| **A2UI 展示卡** | 现有 A2UI 指令 / 展示能力（沿用平台既有协议） | 既有 A2UI 数据 | 结构化展示类内容，非本模板重点，按现有文档使用 |
| **自定义 HTML 组件** | `{"type":"custom.<name>","componentId":"<pageId>","title":"…","data":{…}}` | `pages[]`：`kind:"component"`，`html` 自包含（≤250,000 字符），`display` 缺省 `inline` | 内联卡片（opaque 沙箱 iframe）；展示图片/图表/结果，按钮经 `MovoComponent.emit(action, data)` 把 `[组件操作]` 发回会话；**契约见 §6** |

什么时候用自定义组件：内置四件套（表单 / Job / Artifact / 解析卡）表达不了的结果展示（如图片结果 + 多个动作按钮、仪表盘式摘要）。能用内置的就别写组件。

### 5.3 flows：门禁 + 步骤徽标

```jsonc
"flows": [{
  "id": "poster",
  "title": "AI 海报生成",
  "steps": [
    { "type": "open_form", "pageId": "poster-form", "title": "确认海报信息" },
    { "type": "job", "title": "生成海报" },
    { "type": "custom", "componentId": "poster-result", "title": "生成结果" }
  ]
}]
```

- 步骤类型：`open_form`（按 `pageId` 匹配指令）、`job`、`artifact`、`custom`（按 `componentId` 匹配 `custom.*` 指令的 `componentId`；admin 也接受 `pageId` 别名，推荐写 `componentId`）。
- `title`（可选，≤100 字符）用于前端步骤徽标与 `movo_runs` 的 `steps[].title`；不写时前端用步骤类型/id 兜底。
- **门禁**：某条 UI 指令命中 flow 的某一步时，只有它之前的所有步骤都 `done`（或 `"optional": true` 且未开始）才放行；否则**抑制该指令**（不建交互 / 不注册 job / 不建产出物 / 不出组件，`payload.ui` 不出现），工具调用本身仍成功，模型只拿到业务 JSON，服务端记 warning。`open_form` 步骤在交互 `submitted` 后 done；`job` 在 job `done` 后 done；`artifact` / `custom` 在该指令成功处理（handler 返回公开指令）后 done；全部满足 → run `completed`。
- 步数统计：`open_form / job / artifact / custom` 之外的类型不参与。没有 `flows` 的 Agent 不建 run、不门禁、行为不变。
- **复用语义**：同一会话里同一 flow 完成后再发新的 `open_form`/`job`/`custom` 指令会复用这个（已完成的）run 并继续放行（例如「再来一张」：`poster_generate` → `poster_edit`）；所以 instructions 要教模型在同一会话里继续用同一份字段/工单号。`movo_runs` 只落库 + API（`GET /api/runs?sessionId=…`、`GET /api/runs/{runId}`），不提供独立流程页或回退 UI。
- **步骤徽标**：指令命中 flow 时，公开 `payload.ui` 附带标量元数据

```jsonc
run: { runId: "run_…", flowId: "poster", flowTitle: "AI 海报生成", stepIndex: 1, stepCount: 3, stepTitle: "生成海报" }
```

  `stepIndex` 是 0 基序号；前端在交互卡、Job 卡、Artifact 卡、自定义组件卡上显示 `第 {stepIndex+1}/{stepCount} 步 · {stepTitle||flowTitle}`。无 run 的指令不带 `run`，不显示徽标。`GET /api/runs?sessionId=` 返回的 `steps[]` 也带 `title`。

### 5.4 uiBindings → 指令 → 组件对照

| 工具结果（业务 JSON） | `uiBindings[].ui` 写法 | 物化出的指令 | 前端组件 | 用户动作怎么回来 |
|---|---|---|---|---|
| `{ok:true, formId, title, formData:{parsed,templates}}` | `{"type":"open_form","pageId":"poster-form","title":"$.title","data":"$.formData"}` | `open_form`（`data` 走 `dataRef`，浏览器按 `interactionId` 取） | 交互表单（`pages` 里 `kind:"form"` 的那一页；`display` 决定 inline/drawer） | `[交互页提交] {...}` 用户消息 |
| `{ok:true, ticketId, callbackToken, jobTitle}` | `{"type":"job","jobId":"$.ticketId","pushToken":"$.callbackToken","title":"$.jobTitle"}` | `job`（公开视图剥离 pushToken） | Job 进度卡（内置） | 无需动作；业务服务推进度到 `done` |
| `{ok:true, title, draftHtml, summary}` | `{"type":"artifact","title":"$.title","data":{"html":"$.draftHtml","summary":"$.summary"}}` | `artifact`（HTML 只存服务端） | Artifact 可编辑卡（内置） | 编辑保存新版本 / 批注 → `[路书批注] {...}` |
| `{ok:true, title, imageUrl, version, …}` | `{"type":"custom.posterResult","componentId":"poster-result","title":"$.title","data":{"imageUrl":"$.imageUrl","version":"$.version","…":"$.…"}}` | `custom.posterResult`（`data` 存为 payload，公开视图给 `dataRef`） | 自定义组件（`pages` 里 `id:"poster-result", kind:"component"`） | 组件 `MovoComponent.emit(action, data)` → `[组件操作] {...}` 用户消息 |
| 纯查询（如查进度） | 不配绑定 | 无 UI | — | — |

- `type` 必须是字面量；`custom.*` 的 `ui` **必须带 `componentId`** 且发布时指向某个 `kind:"component"` 的 page。
- 一个工具只能有一条绑定：想让同一工具既出进度卡又出结果卡，就把它拆成两个工具（例：`poster_generate` → job；`poster_edit` → 结果组件 / 修改版）。
- `when` 为假 / 路径取不到 / 类型不符 → 不产出 UI + warning，工具结果照常回给模型（`ok:false` 的业务失败因此天然不会出组件）。
- `custom` 指令的 `data` 建议只放组件需要的字段；平台对 `data` 有 256K 字符上限、消息流里不要塞巨型 data URL（示例海报 SVG 约 10KB，安全）。

### 5.5 结构化消息与页面 actions 元数据（T-0101 F1）

用户消息里的「机器形状」文本**存储内容和发给模型的文本都不变**（仍是 `[组件操作] {…}` 等），前端只在展示层把它们换成友好卡片（实现与解析规则见 `apps/user-web/src/components/chat/structured/README.md`；失败会退回原气泡/原字段，不影响模型看到的协议文本）：

| 用户消息前缀 | 展示（`apps/user-web/src/components/chat/structured/`） |
|---|---|
| `[交互页提交] {…}` | 交互提交卡（既有，不变） |
| `[组件操作] {"componentId","action","data"}` | **组件动作卡**：标题 = 组件页 `title`（取不到时先显示「组件操作」）；徽标 = `actions` 里 `name === action` 的 `label`（否则原 `action`）；摘要 = `data.instruction / message / summary / text / reason / comment` 里第一个非空字符串（≤100 字），否则「N 个字段」；展开按 `actions.fields` 声明顺序列出「中文 label: 值」，其余键用原 key；顶层与嵌套的敏感键（token / secret / password / authorization / 中文「密码」「令牌」等）不展示；详情 / 收起 |
| `[路书批注] {…}` / `[A2UI action] …` | 各自卡片（批注正文常显，A2UI 保留原名） |

组件页用 `actions` 声明「这个组件会发哪些动作、怎么给用户看」——**只有 `kind:"component"` 的 page 允许**（admin-api `_validate_page_actions`，发布时校验并随版本冻结）：

```jsonc
// pages[] 里的一条 component 页（trip-options 实际配置）
{ "id": "trip-options", "kind": "component", "display": "inline", "title": "出行方案比选", "html": "<!doctype html>…",
  "actions": [
    { "name": "choose", "label": "选择此方案", "fields": { "optionId": "方案" } },
    { "name": "revise", "label": "再改一改", "fields": { "instruction": "修改要求" } }
  ] }
```

- **形状**：`actions` 是数组（≤20 项）；每项只允许 `name` / `label` / `fields` 三个键；`name` 匹配 `^[A-Za-z][A-Za-z0-9_.:-]{0,63}$` 且在同一页内唯一（与 `componentBridge` 发来的 `[组件操作].action` 同一正则）；`label` 非空 ≤60（动作按钮/徽标的中文名）；`fields` 可省略，object ≤30 键，key 是非空字符串 ≤64、value 是非空字符串（字段标签）≤120，value 是用户看到的字段标签（如 `optionId` → 「方案」）；对象键顺序即卡片详情里字段的展示顺序。
- **必须与组件实际动作同名同字段**：`name` = 组件 HTML 里 `MovoComponent.emit(name, payload)` 的 name，= instructions 里约定要处理的 `[组件操作].action`；`fields` 的 key 是 emit 的 `data` 字段。业务自检要断言三者一致（参考 `trip-demo/selftest.mjs` 的 C 组）。`actions` 只是展示元数据，**不会**替你发送动作：发送仍由组件 HTML 自己调 `MovoComponent.emit`（§6.2）。
- **读取路径**：公共 `GET /askai-api/api/interaction-pages/{componentId}?agentKey=…`（或列表）的 `page.actions`；前端只在挂载 `[组件操作]` 卡时懒加载，并按 `componentId + agentKey + sessionId` 缓存。拿不到 / 老页面 / `action` 没声明 → 静默回退：标题「组件操作」或组件页 title、徽标原 `action`、字段原 key。**回退不是报错，但说明元数据没生效**。
- **不降级**：旧栈（未含 T-0101 F1）admin 读回会丢 `actions`、公共页也不返回 `actions`；`setup.mjs` 要显式断言读回与公共页的 `actions`，失败提示「需要本轮新栈 pages actions 支持」，不要删 `actions` 适配旧栈。表单页不要带 `actions`（会被 400 拒绝）。

### 5.6 编排示例：中途自定义组件选择 → 后续 artifact

[`../trip-demo/`](../trip-demo/README.md)（`group-trip-desk`）是「表单 → 异步进度 → **自定义比选组件** → 用户选方案后出 artifact」的完整实例。和 poster-demo（`custom` 是最后一步）不同，这里的 `custom` 是**中间步**：它的动作决定下一步是哪份 artifact。flow 四步：

```jsonc
"flows": [{ "id": "trip", "title": "团队出行方案比选", "steps": [
  { "type": "open_form", "pageId": "trip-form", "title": "确认出行需求" },
  { "type": "job", "title": "生成备选方案" },
  { "type": "custom", "componentId": "trip-options", "title": "比选方案" },   // T-0101：custom 必须带 componentId
  { "type": "artifact", "title": "出团确认书" }
] }]
```

四个工具各配一条 `uiBindings`（全部 `when:"$.ok"`；`tool` 为编译名）：

| 工具 | 绑定（关键字段） | 之后 |
|---|---|---|
| `trip_open_form`（预填） | `{type:"open_form", pageId:"trip-form", title:"$.title", data:"$.formData"}` | 只认 `[交互页提交]` 的 `values` 才进下一步 |
| `trip_propose`（建单，异步） | `{type:"job", jobId:"$.ticketId", pushToken:"$.callbackToken", title:"$.jobTitle"}` | 8 阶段进度 5→100（`x-movo-job-token`） |
| `trip_options`（取 3 套方案） | `{type:"custom.tripOptions", componentId:"trip-options", title:"$.title", data:{ticketId:"$.ticketId", title:"$.title", subtitle:"$.subtitle", options:"$.options", version:"$.version", feedback:"$.feedback"}}` | `options` 整对象路径 `$.options`；组件 init 的 `data` 收到渲染好的三套方案 |
| `trip_confirm`（按已选方案出确认书） | `{type:"artifact", title:"$.title", data:{html:"$.html", summary:"$.summary"}}`（**html/summary 在 data 里**） | 确认书 HTML 由服务端生成，自包含、无 script / 外链，动态文本转义 |

动作闭环（instructions 必须写清楚；trip-demo 的写法可直接参考）：

1. 组件卡每套方案一个「选择此方案」按钮 → `emit('choose', {optionId:'A'|'B'|'C'})` → 宿主发回 `[组件操作] {"componentId":"trip-options","action":"choose","data":{"optionId":"B"}}`（展示为友好卡，见 §5.5；模型收到的仍是文本，按 `action` + `data` 解析）。instructions：用**当前卡最近一次 `trip_propose` 的 `ticketId`** + `data.optionId` 调 `trip_confirm` → 出团确认书 artifact；**没选方案不能出确认书**，也不要按旧版 ticket 确认。
2. 「再改一改」（`emit('revise',{instruction})`）或用户在对话里提修改 → 再次 `trip_propose`：`form` = 最近一次提交的 `values`，`feedback` = 用户原话 / `data.instruction`，`previousTicketId` = 当前卡 `ticketId` → 新 ticket → 进度 → `trip_options` → **新一张** `custom.tripOptions`（`version` 递增、`feedback` 回显），instructions 明确「最新卡才是当前有效版本」。
3. 问答（某方案含什么 / 为什么推荐 / 总价多少）直接基于已有 `options` 数据回答，不调生成工具、不编造价格；没填表 → 先开表单；ticketId 失效 → 重走 `propose → options`。

三条经验（容易踩）：

- **`custom` 步骤必须带 `componentId`**（T-0101 F1 新校验；`pageId` 只是 admin 兼容别名）；比选/确认类组件的 `actions`（§5.5）里 action 名必须与组件 emit 同名。
- **Job `done` 不会自动唤醒模型**：平台只把 flow 的 job 步骤标 done。所以 result 工具要带可选 `waitSeconds` 长轮询（0–25；工具 `timeoutSeconds` 留到 45）：`trip_propose` 返回后模型**立刻** `trip_options(ticketId, waitSeconds:25)`；返回 `{ok:false,pending:true,message:"方案生成中，请稍候"}` 再带 `waitSeconds` 重试（最多再 2 次），仍 pending 就请用户说「继续」再取。没有这一步模型会抢在 job done 前取结果（失败）或无限追问。
- **组件动作驱动的是后续步骤，不是只刷新自己**：`[组件操作] choose` 要触发确认书工具（artifact），`revise` 要触发重新生成（job → custom）；`instructions` 里写清「收到哪个 action → 调哪个工具 → 传哪些字段从哪来」。中间 `custom` 之后还有 `artifact` 时，`artifact` 步骤只有等前面的 `custom` 指令成功处理后才会放行；确认书工具必须放在「用户已选定」之后由 instructions 管住，不能由模型自动连调。

旧栈限制同 §5.5：`pages[].actions` 的校验/读回/公共输出属于 T-0101 F1 新栈；旧栈上 `setup.mjs` 会在 actions 检查失败（预期），离线自检（selftest）与业务冒烟（e2e-smoke）不依赖新栈。

### 5.7 基础工具（web_extract / ocr_image / file_export / file_read / notify_send）

平台已安装并启用 org 级 DSH 插件 `movo-web-tools@0.2.0`（安装 id `6b2fc688df4c5cecf8dce9cc`，与 0.1.0 相同），所有业务 Agent 都可以用，不必各写一套。**0.2.0 移除了插件的 `web_search`**；搜索用平台内置的 `external_search`（见下）。可见性规则：

- `pluginIds: []` → **继承全部已启用的 org 插件**（连同 travel / poster / A2UI 等无关工具一起拿到）。**不推荐这样配**：权限面远大于表面。T-0108 起所有 active Agent 都改为**显式最小集合**。
- 最小集合约定：普通业务 Agent = `["6b2fc688df4c5cecf8dce9cc"]`（只绑 `movo-web-tools`）；`travel-roadbook` = `movo-travel-tools + movo-web-tools`；`poster-demo-mock` = `movo-poster-mock-tools + movo-web-tools`；`a2ui-demo` = `dsh-a2ui + movo-web-tools`；`web-scout` = `movo-web-tools`。要用某插件的工具就把该插件 id 加进 `pluginIds` 再 publish。插件 id 可在 后台「工具中心」的 L2 分组或 `GET /admin-api/api/dsh-plugins` 查到（movo-web-tools = `6b2fc688df4c5cecf8dce9cc`、movo-travel-tools = `6b2f420cdf4c5cecf8d895db`、movo-poster-mock-tools = `6b2e9997e3068194a8f36a1e`、dsh-a2ui = `6b2e8739e3068194a8f2d9ca`）。
- 三层关系（后台配置时别混淆）：**工具** = 模型调用的动作（平台基础工具 23 个不可增删改但可启停/绑定；业务 HTTP 工具在「工具中心 → 新建/编辑」里配连接与中文显示名；插件工具随插件而来）；**插件** = 运行时能力包（一个 DSH/Cordis 插件，可带若干工具，也可带 skills/命令/客户端模块/路由等；在「工具中心 → 插件工具 → 插件管理」= `/dsh-plugins` 安装/启停，业务 Agent 通过 `pluginIds` 绑定）；**UI 组件** = 对话里给人看的界面（表单/看板/结果卡），**不是工具**、也不属于 A2UI 插件——在「UI 组件库」`/ui-components` 创建/编辑/预览，到 业务 Agent 流水线第 ③ 步「绑定 UI」写进该 Agent 的 `pages[]`；工具返回后展示哪个界面由「高级编辑」的 `flows`/`uiBindings` 配（如 `open_form`→bid-form、`custom.bidReview`→bid-review、`artifact`→投标书）。
- `toolAllowlist` 只过滤平台编译的工具，**不过滤 DSH 插件工具**；空数组 = 不限制。插件工具由 DSH runtime host 容器通过与宿主机桥 `http://host.docker.internal:17896` 调用，宿主机桥未启动时先执行 `scripts/web-infra/README.md` 的启动命令（`venv\Scripts\python.exe scripts/web-infra/bridge.py 17896`）。
- `toolAllowlist` 非空时是白名单：平台内置的 `external_search`（在 runtime 中替换为原生 `web_search`）以及 `web_collect`、`image_extract_facts` 等基础工具，也必须按需写进该列表才会对该 Agent 可见；例如要用免费联网搜索就追加 `external_search`（不是 `web_search`），改完要 publish 新版本。

| 工具 | 参数 | 返回（JSON 文本块，失败也是 `ok:false,error`） |
|---|---|---|
| `web_extract` | `url`（必填，http/https） | `{ok, title, author, published, language, markdown, truncated, contentChars, extractorType, ...}`；html → webxtract 本地提取正文，非 HTML 返回 `not_html`；最多约 20000 字符 |
| `ocr_image` | `image_url` 或 `image_base64`（至少一个） | `{ok, text, lines:[{text,score}], engine:"rapidocr", ms}`；本地 RapidOCR 识别图片文字 |
| `file_export` | `format`（必填：docx/pdf/xlsx/md）、`filename?`、`title?`、`content?`、`rows?`、`sheet_name?` | `{ok, format, filename, bytes, url}`；docx/pdf/md 用 `content`（Markdown 或简单 HTML），xlsx 用 `rows`（二维/对象数组）；文件存宿主机 `scripts/web-infra/files/`，url 形如 `http://host.docker.internal:17896/files/<filename>` |
| `file_read` | `url`（必填；本桥 `/files/` 文件或公开 http(s) URL） | `{ok, text, chars, truncated, format}`；docx/xlsx/pdf 文本化与 md/html/csv/txt 直读，最多 20000 字符；`truncated=true` 表示还有更多 |
| `notify_send` | `channel`（必填：webhook/feishu/wecom/dingtalk/email）、`text`（必填）、`webhook_url?`、`to?`、`subject?`、`title?` | `{ok, channel, delivered, status?}`；失败 `ok:false, delivered:false, error`（不算已发送）；email 需桥宿主机配好 SMTP，未配置返回 `smtp_not_configured`；webhook 私网例外只允许 host.docker.internal/localhost/127.0.0.1 |

链路：先由平台搜索能力（`external_search`，若有）或用户给出来源 → `web_extract`（webxtract）读正文 → 需要认字时 `ocr_image`（RapidOCR 本地）→ 要交付文件用 `file_export`（docx/pdf/xlsx/md）→ `file_read` 回读 → `notify_send` 通知（webhook / 飞书 / 企微 / 钉钉 / 邮件）。PDF 导出依赖宿主机 headless Chrome/Edge。图片**理解**（描述/推理画面）暂未启用：能力目录里已有 `image_extract_facts`（`vision.extract_facts@v1`），但当前没有配置 vision 模型实例；等配置好视觉模型后再接入，不要在本轮假装可用。

写 instructions 时的最小约定（可直接参考 `scripts/web-infra/instructions.md`）：

- 先搜索（平台 `external_search`）再读正文；回答附上**标题 + 真实链接 + 日期（有则写）**，正文读不到就说明，不要拿摘要/标题编造。
- 用户给图片 URL 或要求识别图片文字时调 `ocr_image(image_url=用户给的链接)`；本机样本 `http://host.docker.internal:17896/sample/ocr-test.png`。
- 文件/通知：只有 `file_export` 返回真实 `filename`/`url` 才说已导出；只有 `notify_send` 返回 `delivered:true` 才说已发送。导出文件在宿主机本地，不声称已上传或已发邮件。
- 明确要求模型「不要输出 `__movo_ui`，不要输出 JSON 或工具指令」。

### 5.8 L2 业务公共能力包（capability packs）

L1 是与业务无关的基础工具（web / 文件 / 导出 / 通知…），L3 是某个业务专属的 `bid_*` 工具、pages、flows、uiBindings 与 instructions。**L2 在中间**：把跨业务复用的模板、编制规则、instructions 片段和默认 L1 工具声明做成可配置的 manifest（JSON），由 CLI 按 Agent 注入；不改平台代码，也不新增工具实现，只编排 L1。当前没有平台侧 registry / 管理 UI，L2 就在 [scripts/capability-packs](../capability-packs/README.md)。

- manifest `packs/<id>.json`（schemaVersion 1）主要字段：`id / name / version / description / layer:"L2" / tools[{name, why, optional?}] / templates[{id,title,description,sections[{title,items[]}]}] / rules[] / instructionsFragment / marker / examples[]`。
- CLI（Node 24，无第三方依赖；默认读 `D:/movo-poc/poc/tokens.json` 的 adminToken，base 默认 `http://localhost:3000`）：

```powershell
$node = 'D:\develop\dsh\resources\runtime\primary-runtime\dependencies\node\bin\node.exe'
& $node scripts/capability-packs/apply.mjs validate
& $node scripts/capability-packs/apply.mjs show doc-suite
& $node scripts/capability-packs/apply.mjs apply --pack doc-suite --agent bid-desk --dry-run
& $node scripts/capability-packs/apply.mjs apply --pack doc-suite --agent bid-desk
& $node scripts/capability-packs/apply.mjs state --agent bid-desk
```

- 示例 `doc-suite@0.1.0`（文档编制包）：3 个模板（投标书：封面 / 投标函 / 目录 / 八章 / 评分项响应索引表 / 资格证明清单 / 报价表 / 落款声明；出团确认书；会议通知）+ 8 条规则 + instructions 片段；`tools` 声明 `file_export` / `file_read` / `notify_send`。
- 幂等：instructions 追加 `instructionsFragment` 并带 marker（`<!-- L2-PACK:<id>@<version> -->`），已有 marker 则不追加；`toolAllowlist` 取并集保留原项；无变化不 PATCH / 不 publish；只 PATCH `toolAllowlist` 与 `instructions`，不动 pages / flows / uiBindings / pluginIds；应用记录在 `scripts/capability-packs/dist/state.json`。
- allowlist 约定：`toolAllowlist` 非空时只过滤**平台编译工具**（`askai_http_*`、`external_search` 等），**不过滤 DSH 插件工具**；`pluginIds: []` 的 Agent 自动看到全部已启用 org 插件（`movo-web-tools` 的 `file_export` / `file_read` / `notify_send`）。pack 仍把这三个插件工具写进 allowlist 作为依赖约定（无害）；要用 `external_search` 这类平台工具必须显式在 allowlist 里。依据 `compiler.py::_apply_agent_tool_policy` 与 `session-composer.mjs::enterpriseToolNames`，详见 [capability-packs/README.md §7](../capability-packs/README.md)。
- 撤销：删 instructions 里 marker 起的片段，并从 allowlist 移除不再使用的 pack 工具名，PATCH + publish（无 uninstall 命令）。

### 5.9 复用 DSH 插件自带的 skills（plugin-skills-bridge）

DSH 桌面插件包（`%USERPROFILE%\.dsh\profiles\desktop\node_modules\<包名>`）里常带纯文本 Agent Skills（`SKILL.md` + `references/` 等）。业务 Agent 看不到桌面 profile；[`../plugin-skills-bridge/README.md`](../plugin-skills-bridge/README.md) 的脚本把选中的 skill 导入为 MOVO ordinary Skill（写文档 / 传资源 / `publish` / `enabled`），再把 skill id 并集进测试 Agent 的 `skillIds` 并 publish。不需要装 DSH 插件本体，也不改任何容器 env。

```powershell
$node = 'D:\develop\dsh\resources\runtime\primary-runtime\dependencies\node\bin\node.exe'
& $node scripts/plugin-skills-bridge/import.mjs --from-desktop dsh-expert --list
& $node scripts/plugin-skills-bridge/import.mjs --from-desktop dsh-expert --skill analytics-reporting --skill marketing-review --out D:\movo-poc\poc\t110-evidence\skills-bridge-map.json
& $node scripts/plugin-skills-bridge/attach.mjs --agent t106-e2e-pipeline --map D:\movo-poc\poc\t110-evidence\skills-bridge-map.json --dry-run
& $node scripts/plugin-skills-bridge/attach.mjs --agent t106-e2e-pipeline --map D:\movo-poc\poc\t110-evidence\skills-bridge-map.json
```

- 只导入 `SKILL.md` + `references/|scripts/|assets/` 下的 UTF-8 文本（单文件 ≤8MiB、总计 ≤16MiB）；frontmatter `name`/`description` → MOVO Skill 字段，正文 → `skillMarkdown`，marker 在 `config.pluginSkillsBridge`。幂等（无变化不 PUT / 不 publish）；`attach` 只 PATCH `skillIds`（并集），不动 `defaultSkillId` 等其它字段，skill 或 pin 有变化才 publish 新 Agent 版本。
- 已实测（T-0110b）：`dsh-expert` 的 `analytics-reporting`（skill `4484756b893f416ea5178768340348f3`）与 `marketing-review`（`88c0f3bdf6934e11bf0d0ec04894fbed`）绑到 `t106-e2e-pipeline`（Agent pv2→3）；chat-api 编译的 `skillProfile.skills` 含两项，真实模型会话自动加载了两个 skill，只加载 marketing-review 时还读到了 `references/marketing-copy-playbook.md`。详见 `D:\movo-poc\poc\t110-evidence\skills-bridge-*.json`。
- 限制：多 skill 同会话时 `skill_resource_read` 只读最近调用的 active skill 的资源（既有平台行为，读较早 skill 的 references 会报 `Skill has no package resources`）；依赖 DSH 专属工具的 skill（如 office-kit）缺工具不要直接导入。撤销：`PATCH /business-agents/{id}` 去掉 skill id → `publish`，再 `DELETE /admin-api/api/skills/{id}`。
- **on-demand deferred 尚未启用**：`sandbox-manager` 的 `runtime_mode=on_demand`，但 chat-api 进程没有 `MOVO_SANDBOX_MANAGER_URL` / `MOVO_SANDBOX_MANAGER_TOKEN`（`uses_on_demand_runtime()==false`），当前插件仍随 profile 常驻、无 `deferredPlugins`。启用需 lead 注入 env 并重建 chat-api；那会把 `plugins` 清空、改走按需容器（影响现有业务，本次只评估未启用，也不是桥接的前提）。

## 6. 自定义组件契约

`pages[]` 里加一条 `kind:"component"` 的页面，再由 `uiBindings` 产出 `custom.<name>` 指令触发它。组件 HTML 由平台管理员（你的 setup 脚本）配置，与交互页同一信任级；运行在 `sandbox="allow-scripts allow-forms"`、`referrerpolicy="no-referrer"` 的 opaque origin iframe 里。

### 6.1 配置形状

```jsonc
// pages[]（组件页：title 必填 ≤200，html 必填 ≤250_000 字符，id 唯一；无需 schema / ttlSeconds）
{ "id": "poster-result", "kind": "component", "title": "海报生成结果", "description": "…", "html": "<!doctype html>…" }

// uiBindings[]（tool 用编译名；custom.* 必须带 componentId 且指向上面的组件页）
{ "tool": "<编译名>", "when": "$.ok",
  "ui": { "type": "custom.posterResult", "componentId": "poster-result", "title": "$.title",
          "data": { "imageUrl": "$.imageUrl", "version": "$.version", "ticketId": "$.ticketId" } } }

// flows[].steps[]（放在需要的前置步骤之后）
{ "type": "custom", "componentId": "poster-result", "title": "生成结果" }
```

### 6.2 运行时桥协议（组件 HTML 可见的全局 `MovoComponent` 与消息）

| 方向 | 消息 / API | 说明 |
|---|---|---|
| 宿主 → 组件 | `movo:component-init` `{componentId, data}` | `data` 就是 `uiBindings.ui.data` 物化后的原始对象（宿主从 `payload.ui.dataRef` 取回）。组件每次收到 init 都应重新渲染 |
| 组件 → 宿主 | `movo:component-ready` `{componentId}` | 页面脚本加载后上报一次；宿主随后（或已提前）下发 init |
| 组件 → 宿主 | `MovoComponent.emit(action, payload)`（桥注入） | 宿主校验消息来源后，把 `[组件操作] {"componentId":"…","action":"…","data":{…}}`（单行 JSON）作为**用户消息**发回当前会话；`action` + `data` 序列化 ≤ 8000 字符，超出宿主拒绝并提示 |
| 组件 → 宿主（可选） | `movo:component-height` | 高度上报可选手法；不写则由宿主桥自动处理，不要用 `100vh` 撑满 |

**硬性约束**

- **自包含**：单个 HTML 文件，内联 CSS/JS/图片（图片用 `data:` URL）；不得引用外链脚本、样式、字体、图片（无 `http(s)://` 资源、`<script src>`、`<link>`、`@import`、`url(http…)`）。
- **opaque origin**：无 `localStorage`/`sessionStorage`/cookie、无同源 `fetch`/XHR、不校验 `event.origin`（页面看到的是 `'null'`）；只走 `postMessage` 与 DOM。不要访问 `window.top`/父页面 DOM（跨源会被拒）。
- **安全写入**：业务流程数据只用 `textContent` / `setAttribute` / `createElement` 写入 DOM，不要把数据拼进 `innerHTML`；图片 `src` 只接受 `data:image/…` 等可信值。HTML 由平台管理员配置，与交互页同信任级。
- **动作闭环**：每个动作的 `action` 名与 `payload` 字段要和 `instructions` 里约定的处理方式一一对应（例：`regenerate` → 再调生成工具；`modify` → 把 `data.instruction` 传给修订工具）。纯展示动作（如下载 `<a download>`）不必 emit；若沙箱限制下载，保留真实 `href` 让用户可右键保存，并在 README 说明。
- **健壮**：字段缺失、空数据、非 `data:` 图片 URL 都要有占位与禁用态；动作发出后禁用按钮防重复点击，下次 init 时恢复。
- **样式**：宽度按消息流内联卡片设计（约 560–720px），≤560px 时自适应换行；系统字体栈；可选 CSS 变量集中配色；总大小建议 ≤ 60KB（硬上限 250,000 字符）。
- 组件只负责显示与收集动作，不要在组件里做业务判断或直连业务接口。

### 6.3 可复制示例

- 只读示例：[`examples/result-card.component.html`](examples/result-card.component.html)（通用结果卡：标题/摘要/键值列表 + 「确认无误」`emit('accept')` + 「我要修改」`emit('revise',{instruction})`）。
- 带图片与多动作的实例：[`../poster-demo/poster-result.html`](../poster-demo/poster-result.html)（海报图 + 下载 + 「再来一张」`emit('regenerate',{ticketId,templateId,variant})` + 「我要修改」`emit('modify',{ticketId,instruction})`）。
- 比较 + 选择 + 修改的中途组件实例：[`../trip-demo/trip-options.html`](../trip-demo/trip-options.html)（三套方案对比卡，每卡「选择此方案」`emit('choose',{optionId})`，底部「再改一改」`emit('revise',{instruction})`；配套 `pages[].actions` 与 `../trip-demo/README.md` §3.3 / §5）。
- 自检参考：`../poster-demo/selftest.mjs` 用最小 DOM shim 验证 ready / init 渲染 / 各按钮 emit 的 action 与 payload / 无图兜底；发布后由 verifier 在真实 E2E 中点按钮验证 `[组件操作]` 回到会话并由模型调用工具出新结果。

## 7. 让 AI 生成组件

「AI 现场生成组件」是**作者阶段**能力：把 [`examples/ai-generate-component-prompt.md`](examples/ai-generate-component-prompt.md) 里的提示模板连同你的数据形状、动作清单交给 AI，产出一个自包含 HTML；你审核、改写进 `pages[]`、配好 `uiBindings` 与 `instructions`，再 `publish`（版本冻结）。运行时不自动发布组件。提示模板已包含：运行环境与硬性约束（自包含 / opaque / 安全写入 / emit 8000 字符上限 / 高度）、init 数据形状、界面与交互、代码要求、输出格式，以及一份「审核清单」和业务侧接线片段。生成后至少过一遍审核清单并用无头测试或真实验收点一遍按钮。

组件交付后还要在 `pages[].actions` 里声明它的动作元数据（§5.5）：`actions[].name` 与组件 `MovoComponent.emit` 的 action 一一对应，`fields` 的 key 对应 emit 的 `data` 字段；否则 `[组件操作]` 友好卡片只能显示原 `action` 与英文 key（功能不受影响，但体验回退）。

## 8. 边界

- 模板只提供**可复制的参考实现 + 清单**，不做 CLI 生成器、不做 Admin 可视化编辑。
- 不引入 DSH 插件、不改平台源码 / 部署 / compose；业务侧需要的任何平台能力缺口，回报给项目负责人并记为平台缺口。
- 真实模型编排仍由 Agent 的 instructions + 工具驱动；`movo_runs` 台账只落库 + API，不提供用户可见的流程 UI。
- 「AI 生成组件」只发生在作者阶段；运行时不自动生成/发布组件，组件随 Agent 版本冻结。

## 9. MCP 工具接入（平台已有能力）

业务 Agent 可以直接调用工具中心里的 MCP 工具，不需要改模板或平台代码（T-0110c 已实测，见 [`../mcp-demo/README.md`](../mcp-demo/README.md)）：

- **前提**：MCP 服务必须是 **Streamable HTTP** 端点，且能从 `chat-api` 容器访问到（宿主机用 `host.docker.internal`）。
- **接入**：Admin API `POST /admin-api/api/tools` 新建 `type=mcp` 外部工具（`config.endpoint`，可选 `headers` / `authType=bearer|api_key` / `authToken` / `apiKeyHeader` / `timeoutSeconds`）→ `POST .../tools/{id}/discover` 拉回 `discoveredTools` → 把工具名写入 `config.enabledToolNames` 并 `PATCH status=active`（MCP 工具至少启用 1 个工具才能激活）→ 把编译名 `askai_mcp_<标签>_<hash>` 写进 Agent 的 `toolAllowlist` → `publish` 出新版本。
- **审批与风险**：`readOnlyHint` / `destructiveHint` 只决定风险等级（read / dangerous）；是否要审批由 Agent 的 `toolApproval` 决定。写操作建议声明 `destructiveHint`、设 `config.restricted=true` 或配审批。
- **限制**：仅 Streamable HTTP（不支持 stdio / 旧 SSE）；认证仅静态 header、Bearer、API Key，不支持 OAuth。`outputSchema` 会被严格校验，`structuredContent` 必须与之一致。
- **插件自带 `mcpServers`**：目前没有消费者、不会自动透传，属于后续平台改动。
