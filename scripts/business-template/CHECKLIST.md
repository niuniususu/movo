# 新增标准业务 · 检查清单（CHECKLIST）

> 复制这份清单到新业务目录，按顺序勾选。每一步的细节、代码片段和常见坑见 [README.md](README.md)；
> 完整走通的实例见 [`../complaint-demo/`](../complaint-demo/README.md)。**改造对象只有：业务服务、配置脚本、表单 HTML、setup/E2E 脚本。**

## 0. 准备（不改平台代码）

- [ ] 选定业务 key（`^[a-z][a-z0-9_-]{1,47}$`）、页面 id（如 `complaint-form`）、流程 id（如 `complaint-handling`）
- [ ] 确认本次只新增/修改 `<业务目录>/**`；不碰 `services/`、`apps/`、`deploy/`、`docker-compose.yml`
- [ ] 不依赖 DSH 插件（不写 DSH 插件）：`pluginIds: []`，工具只用现有 **external HTTP** 工具
- [ ] 准备 tokens 文件（含 `adminToken`、`userToken`）与账号的 `mainId`
- [ ] 确认运行环境：需要具备 t1（`uiBindings`）、t2（`movo_runs` 门禁）、t3/t4（`file` 字段 + 上传桥 + opaque 沙箱）的已部署版本；缺任何一项 → 记为平台缺口并回报，不降级

## 1. 业务服务（宿主机真实 HTTP）

- [ ] 选定宿主机端口（示例 17892；模板 17899），监听 `0.0.0.0`；runtime host 经 `http://host.docker.internal:<port>` 访问
- [ ] `GET /health` → `{ok:true, service:"…"}`
- [ ] 打开表单意图接口（如 `POST /api/complaint-form-intent`）→ `{ok:true, formId, title, summary}`；`formId` 必须等于 `pages[].id`
- [ ] 建单接口（如 `POST /api/complaints`）→ `{ok:true, ticketId, callbackToken, status:"accepted", stage, percent, …}`；`ticketId` 匹配 `^[A-Za-z0-9_.:\-]{4,128}$`
- [ ] 进度查询接口（`GET /api/complaints/{ticketId}?waitSeconds=N`，可长轮询到完成）→ `{ok, status, stage, percent, ready, stages, message}`；**不回传 callbackToken**
- [ ] 回复草稿接口（`GET …/reply-draft`）→ 完成前 `{ok:false, code:"not_ready"}`；完成后 `{ok:true, ticketId, title, summary, draftHtml, replyVersion}`，`title≤200`、`draftHtml` 是自包含静态 HTML（无 `<script>`、无外链），用户输入一律 HTML 转义
- [ ] 批注修订接口（`POST …/reply-revision`，入参 `documentRef` + `revisionNote`）→ 回显 `documentRef` 并返回新一版 `title/summary/draftHtml`、`replyVersion` 递增
- [ ] 所有响应都是业务 JSON，**任何响应（含错误）都不含 `__movo_ui`**；业务校验失败返回 200 + `{ok:false, code, message, fields}`
- [ ] 凭证：接收 `[{fileId,name,size,mime,url}]`，能经签名 `url` GET 到文件字节并记录校验结果（读不到不阻塞建单，但要记录）
- [ ] README 写明启动命令、端口、环境变量、停止方式

## 2. 进度推进（有 `job` 步骤时）

- [ ] 建单后由业务服务异步推送：`POST {MOVO_GATEWAY_URL}/askai-api/api/jobs/{ticketId}/progress`，Header `x-movo-job-token: <callbackToken>`
- [ ] 阶段完整：受理 → 核实 → 处理 → 回复草稿；`percent` 严格递增 5…100，最后一步 `status:"done"`、`detail.replyReady:true`
- [ ] 首次推送前有延迟（等 job 在 MOVO 注册）；遇到 404 `job_not_found` / 网络错误退避重试；403 不重试
- [ ] 只有最终 100% 推送被接受后，状态接口才返回 `ready:true`（避免模型抢在 job 步骤 done 之前取草稿）

## 3. external HTTP 工具（现有 admin-api）

- [ ] 打开表单 / 建单 / 查进度 / 取草稿 / 修订回复 各一个工具（查询类不配 UI 绑定）
- [ ] `config.url/method/timeoutSeconds/authType/headers/inputSchema` 齐全；Path 参数用 `{name}` 占位；长轮询接口 `timeoutSeconds` 留够（45）
- [ ] `inputSchema` 节点 `location` 正确（Path / Query / Body）；数组参数 `type:"Array"` 不给 children，元素形状写进 description
- [ ] 工具 `description` / `usageHint` 写清何时调、先决条件、参数从哪来（例如 vouchers 原样取 `[交互页提交]` 的 `values.vouchers`）
- [ ] 用 `POST/PUT/PATCH` 建好并 `status:"active"`（POST 创建后后端强制 disabled，要再 PATCH）
- [ ] 按 `id + name` 计算编译名：`askai_http_<safe(name)>_<sha256("http:{id}:{name}")[:10]>`（见模板 `compiledToolName`）

## 4. Agent 配置（一次发布冻结）

- [ ] `instructions`：固定顺序（先开表单；只认 `[交互页提交]` 才建单；`ready:true` 才取草稿；按 `[路书批注]` 修订）、门禁提示（没提交表单不要调用建单）、不复述 `callbackToken`；`{{…_TOOL}}` 占位符已替换为编译名
- [ ] `pages[]`：`id/title/description/html/ttlSeconds/display:"inline"/schema`
- [ ] `schema.fields`：投诉类型/订单号/联系人/联系电话/诉求/情况描述等普通字段类型正确；`select` 带 `options`
- [ ] `file` 字段：`{type:"file", required:true, options:{maxFiles:3, maxSizeMb:10, accept:["image/*","application/pdf",".pdf"]}}`
- [ ] `flows[]`：`[{id, title, steps:[{type:"open_form", pageId}, {type:"job"}, {type:"artifact"}]}]`（顺序即门禁；可选步骤才加 `optional:true`）
- [ ] `uiBindings[]`：open_form → `{type:"open_form", pageId:"$.formId", title:"$.title", data:{}}`；建单 → `{type:"job", jobId:"$.ticketId", pushToken:"$.callbackToken", title:"投诉处理进度"}`；草稿 → `{type:"artifact", title:"$.title", data:{html:"$.draftHtml", summary:"$.summary"}}`；修订 → 同上并带 `artifactId:"$.documentRef"`
- [ ] 每条绑定 `tool` 用**编译名**、`when:"$.ok"`；`ui.type` 是字面量；`ui` ≤64KB；无 `__proto__` 等路径段
- [ ] `toolAllowlist` 只含这些编译名；`pluginIds: []`
- [ ] 保存后 `publish`；读回 `status:"active"`、`publishedVersion≥1`、`uiBindings` 已随快照冻结
- [ ] 公共探测通过：`/askai-api/api/interaction-pages?agentKey=…`、`…/interaction-pages/{pageId}?agentKey=…`、`/askai-api/api/ui/manifest?agentKey=…`

## 5. 表单 HTML（内联 / 抽屉）

- [ ] 单文件自包含；无外链脚本、无 `<script src>`、无 `localStorage/sessionStorage`、无 `fetch(`、不依赖 `event.origin`
- [ ] 普通字段用 `data-bind`；文件字段 `<input type="file" data-bind="vouchers" multiple accept="image/*,.pdf">`
- [ ] 只用宿主注入的 `window.MovoForm`（`getFiles / state / onChange`）做文件校验与状态展示；**页面不自己拼 `values.vouchers`**（由宿主合并）
- [ ] 必填校验：所有必填项 + 至少 1 份已上传凭证（`state==='done'` 且 `getFiles().length≥1`）；上传中/失败/超份数各有提示；未就绪提示「请在对话中打开本表单并上传」
- [ ] 提交 `postMessage({type:'movo:form-submit', pageId, action, values, labels}, '*')`；处理 `movo:form-init` 预填；`movo:form-ready` 上报
- [ ] 无头自测（DOM shim / headless）覆盖：空表单、缺凭证、上传中、上传失败、上传成功、手机号不合法、描述过短、超过份数、提交一次、预填、无 helper 降级
- [ ] 不写 `__movo_ui`

## 6. setup 脚本（一键、可重复、不降级）

- [ ] `node --check scripts/<业务>/setup.mjs` 通过
- [ ] 健康检查 mock → 建/更新 external tools → 算编译名 → 建/更新 Agent → publish → 读回校验 → 公共接口探测 → 业务冒烟（建单→状态→草稿→修订，断言无 `__movo_ui`）
- [ ] 失败直接非零退出并在 `dist/setup.json` 记 `ok:false` + 原因；绝不回退旧配置（`degraded:false`）
- [ ] 成功后 `dist/setup.json` 含 `ok:true`、`compiledNames`、`tools`、`agent`（`status/publishedVersion/display/uiBindings`）、`checks`、`businessSmoke`
- [ ] 重复运行结果一致（幂等：工具 PUT、Agent PATCH + 新 publish）

## 7. E2E 与验收证据

- [ ] `node --check` 所有脚本；`node selftest.mjs` 离线全绿（配置、绑定求值、表单无头、mock 端到端、模板清单）
- [ ] API 级 E2E 骨架可跑（模板 `reference/e2e-skeleton.mjs`；示例的业务冒烟在 setup）
- [ ] 真实浏览器 E2E（由验收脚本在真实平台 + 真实模型上跑）：上传真实文件 → 内联表单 → 提交 → 建单（工具结果无 `__movo_ui`，`payload.ui` 出现 job 指令）→ 进度卡 SSE 0→100% → 草稿工具产出 artifact → 打开产出物卡片/右侧栏 → 手动编辑保存 v2 → 加评论提交给 AI → 修订 v3（resolved）→ 刷新后仍在 → console/page error 0
- [ ] 门禁验证：未提交表单前直接调用建单工具 → 不注册 job、无进度卡（`movo_runs` 记 blocked warning）
- [ ] 证据留存：`dist/setup.json`、E2E 结果/截图、`movo_runs` API 输出
- [ ] 提交只含 `<业务目录>/**`（显式 `git add`），commit 首行「不动什么：…」；`degraded=false` 或未降级
