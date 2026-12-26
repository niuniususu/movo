# 交互页 iframe 沙箱与标准文件字段 helper（T-0098）

本目录是 user-web 的交互页宿主：`InteractionDrawer.vue`（右侧抽屉）与
`InteractionInlineCard.vue`（对话内联卡片）。本文件是交互页作者（业务场景 / 模板）与维护者共同遵守的契约。

## 1. 沙箱：opaque origin

两个 iframe 统一为：

```html
<iframe sandbox="allow-scripts allow-forms" referrerpolicy="no-referrer" srcdoc="...">
```

- **没有 `allow-same-origin`**：页面运行在 opaque origin（`window.origin === 'null'`），
  不能读宿主 DOM、不能带宿主 cookie 同源 fetch、不能访问宿主 `localStorage` /
  `sessionStorage` / IndexedDB / cookie。页面里也**不要**用这些 API，只经 `postMessage` 与宿主通信。
- 宿主发给 iframe 的消息一律 `postMessage(msg, '*')`（opaque origin 不能作为 targetOrigin）。
- 宿主只校验 `event.source === iframe.contentWindow`；**不要**用 `event.origin === 'null'` 做放行或拒绝判断
  （如果以后去掉 opaque 沙箱，origin 会变成宿主 origin，source 校验仍然成立）。已知消息类型按白名单处理。
- 宿主**不再读 iframe 的 `contentDocument`**：内联卡片高度由注入脚本上报 `movo:form-height` 后套用原来的
  视口上限公式（68% 视口，360–860px）；`collectLabels` 的 DOM 回退在 opaque 沙箱下自然失效，
  友好提交卡片会退化为字段 key —— 页面若需要中文标签，请在 `movo:form-submit` 里自带 `labels`
  （既有 travel 页已经这样做）。
- 无文件字段的既有页面（海报、路书）不需要改任何代码：`movo:form-ready` →
  `movo:form-init` → `movo:form-submit` 的 postMessage 流程不变，只是不能再依赖同源存储/同源 fetch。

## 2. 标准文件字段：页面只写一个 `<input type="file" data-bind>`

**宿主自动把 helper 脚本内联注入到 `srcdoc`**（`formBridge.ts::injectFormBridge`，插在 `</body>` 前，
`<script id="movo-form-bridge">`）。页面**不需要**自己引脚本、不需要自己 fetch、不需要知道 token。

### 2.1 页面写法

```html
<label for="vouchers">投诉凭证（最多 5 个，单个 ≤ 10MB）</label>
<input type="file" id="vouchers" data-bind="vouchers" multiple accept="image/*,.pdf" />
```

| 属性 | 必填 | 说明 |
|---|---|---|
| `data-bind="vouchers"` | 是 | 提交 `values` 里的字段名，必须与 `pages[].schema.fields[]` 中 `type:"file"` 的 `name` 一致；允许 `[A-Za-z_][A-Za-z0-9_.-]{0,63}` |
| `multiple` | 否 | 不加 = 单文件输入；加了 = 一次最多 10 个（最终以 schema `options.maxFiles` 为准） |
| `accept` | 否 | 只做浏览器选择过滤（如 `image/*,.pdf`）；服务端仍按 schema `options.accept` 校验 |
| `id` / `<label for>` | 否 | 语义与可访问性；helper 不依赖它 |

- **零 JS 可用**：页面只写普通表单 + 提交时 post `movo:form-submit`（values 里 `vouchers` 可以省略或写 `[]`），
  宿主会在提交前把已上传的文件引用填成 `values.vouchers`。
- **可选自定义状态位**：页面可放 `<span data-movo-file-status="vouchers"></span>`；helper 会复用它显示
  上传中 / 已上传 / 失败文案。不放时 helper 自动在 input 后面 `afterend` 插入一个同样标记的 `<span>`。
- 页面自行组装 values 也可以：`values.vouchers = window.MovoForm.getFiles('vouchers')`（含 url 的完整引用），
  或 `MovoForm.submitValues('vouchers')`。宿主会归一成标准形状；单对象也会被包成数组。

### 2.2 平台自动注入的 `window.MovoForm`

| 成员 | 返回 | 说明 |
|---|---|---|
| `MovoForm.getFiles(bind)` | `[{fileId,name,size,mime,url}]` | 当前已上传成功的引用（副本）；未上传/失败/上传中为 `[]` |
| `MovoForm.submitValues(bind)` | `[{fileId,name,size,mime,url}]` | 同上，语义化别名 |
| `MovoForm.state(bind)` | `'idle' \| 'uploading' \| 'done' \| 'error'` | 当前上传状态 |
| `MovoForm.error(bind)` | `string` | 失败原因（无则空串） |
| `MovoForm.onChange(bind, fn)` | `() => void` | 订阅变化：`fn(files, state, error)`；返回取消订阅函数 |
| `window.addEventListener('message', ev => ev.data.type === 'movo:form-height')` | — | 宿主用的高度上报，页面无需处理 |

DOM 侧同步可读：

- `input.dataset.movoUploadState` / `input.getAttribute('data-movo-upload-state')`：`idle|uploading|done|error`
- `input.dataset.movoFiles`：已上传引用的 JSON 字符串
- `document` 上的 `CustomEvent`：
  - `movo:files-changed`，`detail = {bind, files, state, error}`（上传成功或清空选择）
  - `movo:file-upload-error`，`detail = {bind, code, message}`（上传失败）

> 注意：这些变化在脚本加载之后才会被订阅；若页面在 DOMContentLoaded 时就读 `MovoForm.getFiles` 得到空数组是正常的，
> 真正需要响应式请用 `onChange` 或 `movo:files-changed`。

### 2.3 时序

```
[页面] 用户选文件 → input change
[页面] 注入桥先对每个 File 调 `await file.arrayBuffer()`（回退 FileReader）读成字节；
       磁盘-backed 的 File 不能跨 opaque 沙箱直接交给宿主 fetch（会 net::ERR_ALPN_NEGOTIATION_FAILED）
[页面→宿主] movo:file-selection        {bind, selectionId, count}
[页面→宿主] movo:file-upload-request   {requestId, selectionId, bind, index, fileName, fileMime, fileSize, bytes(ArrayBuffer，transferable)}
             × count；旧式页面/脚本仍可只发 {…, file(File)} 作为回退（仅内存 File 可靠）
[宿主]     校验 event.source；按 schema 的 maxFiles / maxSizeMb 预检；
           优先用 message.bytes：`new Blob([bytes], {type: fileMime})` + fileName 重新构造文件
           （回退 message.file：Blob/File 原样）；组 FormData 后
           fetch POST /askai-api/api/uploads（multipart，字段 file；可选 maxSizeMb；
           Authorization: Bearer <宿主代持的 auth_token>）
[宿主→页面] movo:file-upload-result    {requestId, index, ref:{fileId,name,size,mime,url}}
            或 movo:file-upload-error  {requestId, index, code, message}
[页面] helper 收齐同一 selection 的结果 → 更新 refs/state/dataset/状态文本 → 触发 onChange / movo:files-changed
[页面→宿主] movo:form-submit           {type, pageId, action?, values, labels?, optionKeys?}   （values 可省略文件字段）
[宿主]     values = uploader.mergeValues(values) → POST /api/interactions/{id}/submit
```

> **读字节期间提交**：宿主把「已收到 `movo:file-selection` 但还没收到对应 `movo:file-upload-request`」的
> 文件数计入 `isBusy()` / `waitIdle()`（`pendingReads`）；读失败时页面发 `movo:file-read-error {bind, selectionId, code, message}` 释放计数。
> 新的选择会作废旧的未读计数；`waitIdle()` 有 20s 兜底超时。所以 change 后立刻点提交也不会丢文件。
> 读失败：页面置 `file_read_failed`（状态文本「无法读取所选文件，请重新选择」），宿主 `onError` 收到同一提示，该字段不会出现在提交值里。

提交时文件字段的确切形状（**总是数组，单文件也是数组**）：

```json
"vouchers": [
  { "fileId": "…", "name": "receipt.png", "size": 12345, "mime": "image/png", "url": "https://…/signed/…" }
]
```

- `url` 是平台签发的短时签名下载地址（GET 无需 Authorization/cookie，约 1 小时过期），供业务工具读取凭证字节；
  业务归属只信 `fileId`（后端提交校验只校验 `fileId` 归属，其余字段原样保留）。`url` 缺失/为空时 helper 仍能工作：
  四项身份字段照常提交。
- 合并规则：`values[bind]` 为空/缺失/`[]` → 用 helper 当前已上传引用填充；页面自己传了文件引用 → 以页面为准，
  但归一成上述五字段数组（多余字段剥掉）。
- **上传中提交**：宿主发现还有同一表单的上传在飞，会等所有上传落定后再提交（不是丢弃）。
  所以页面可以像普通表单一样直接提交，不必自己做“等待上传完成”的逻辑；若上传失败，引用为空数组/缺失，
  由服务端必填校验给出缺字段错误。
- 一次选择是“全有或全无”：多文件里只要有一个失败，该次选择的所有引用都不保留、input 被清空、状态为 error。
  重新选择会作废该 bind 之前仍在飞的批次。

### 2.4 错误处理与限制

- 失败时：`state='error'`、`refs=[]`、`input.value=''`、`input.dataset.movoUploadState='error'`、
  状态文本自动显示 `上传失败：<原因>`、`document` 触发 `movo:file-upload-error`；宿主同时把同一消息显示在
  内联卡片头部 / 抽屉状态栏（`data-interaction-error`）。
- 宿主按响应映射了常见 `detail.code`（backend-uploads 契约）：
  `empty_file → 文件为空`、`file_too_large`/HTTP 413 → 文件超过大小上限、
  `too_many_files` → 最多选择 N 个文件、`invalid_token|session_not_found|session_expired`/401 → 登录已失效、
  `user_scope_mismatch|tenant_scope_mismatch`/403 → 没有上传权限、`storage_backend_unsupported` → 存储服务暂不可用、
  网络异常 → 网络异常，文件上传失败，请重试。`{detail:{code,message}}` 的 `message` 与纯字符串 `detail` 都支持。
- 客户端预检（服务端仍会独立校验）：`schema.fields[name].options.maxFiles`（缺省 10）、`options.maxSizeMb`
  （缺省不发，服务端默认 10MB，平台硬上限 20MB；客户端上限 50MB 只做兜底）、空文件、非 Blob。
- 令牌：只在宿主侧使用（`props.authToken`，否则读宿主 `localStorage.auth_token`）。
  文件上传由宿主代持鉴权；页面永远拿不到 token，`url` 本身不带 bearer/cookie 头。
- 上传端点：网关 `POST /askai-api/api/uploads` → chat-api `POST /api/uploads`；成功响应是裸对象
  `{fileId,name,size,mime,url}`，无信封。

## 2.5 表单标签与所选项（LABELS-01，旧页面零改动）

opaque 沙箱后宿主读不到 iframe DOM，旧海报页（`poc/t93-poster-form.html`）的 `label[for]` 与模板卡片
无法再从宿主侧推导。注入桥现在**在页面内部**计算标签并上报，页面本身不用改一行代码：

- `[data-bind]` 控件：`label[for=id]` → 最近的 `<label>`（取 `.name/.label/strong/h3/h4` 或整段文本）→ `aria-label` → `placeholder`。
- **没有 `data-bind` 的 radio/checkbox/select 组**（如 `<input type="radio" name="template">` 在 `.tpl`/label 卡片里）：
  取**选中项**所在卡片的 `.t-name/.name/.label/strong/h3/h4`（或整张卡片文本）作为选项标题；select 取选中 `<option>` 文本。
  key 同时提供 `name` 与 `name+'Id'`（如 `template` → `templateId`），宿主只保留真正出现在提交 `values` 里的 key。
  这些 key 会进入 `optionKeys`，提交详情里显示为 `所选项：白纸编辑`。
- 时机：脚本初始化/`DOMContentLoaded`/`load`/`movo:form-init` 到达后（立即 + 0ms + 80ms）、`input`/`change`，
  以及捕获阶段的 `click`/`submit`（早于页面自己的提交处理器发出 `movo:form-submit`，消息顺序有保证）。
  内容去重，只在变化时发。
- 协议（页面→宿主，宿主同样只认 `event.source === iframe.contentWindow`）：

```
movo:form-meta { type:'movo:form-meta', version:1, labels:{ [key]: '中文标签' }, optionKeys:['templateId'] }
```

- 宿主合并（`mergeFormLabels(values, derived, pageMeta, pageLabels, pageOptionKeys)`）：
  `labels[key]` 优先级 = 页面在 `movo:form-submit` 里显式给的 `labels` ＞ `movo:form-meta` ＞ 旧 DOM 回退 ＞ key 本身；
  `optionKeys` = 三者并集，且只保留在 `values` 里出现的 key。页面显式 `labels`/`optionKeys` 仍然有效（旅游页 `travel-form.html` 的 LABELS 不变）。
- 新页面建议照常写 `<label for>`/`aria-label`（或直接带 `labels`），无需手写 `movo:form-meta`。
- 自测（`D:\movo-poc\poc\t99-t12-selftest\labels\run.mjs`，headless Chrome）：真实 t93 海报页 opaque 沙箱选「白纸编辑」→
  labels `活动名称/活动时间/活动地点/海报尺寸/风格基调/亮点（每行一条）` + `templateId: 白纸编辑`，`optionKeys:['templateId']`，
  详情文本含 `所选项：白纸编辑`、不含 `templateId/eventName/tpl-editorial`；动态模板卡改选「暖阳市集」后 meta 更新为 `暖阳市集`；
  真实 travel-form / 无显式 labels 的新式表单 / select 组 / 合并优先级均通过。

## 3. 投诉处理单表单示例（scenario 可直接复制）

```html
<form id="complaint" novalidate>
  <label for="vouchers">投诉凭证（可选图片/PDF，最多 5 个）</label>
  <input type="file" id="vouchers" data-bind="vouchers" multiple accept="image/*,.pdf" />
  <!-- 可选：自定义状态位；不放 helper 会自动插入 -->
  <span data-movo-file-status="vouchers"></span>

  <label for="contact">联系人</label>
  <input id="contact" data-bind="contact" />
  <button id="submit" type="button">提交投诉</button>
</form>
<script>
document.getElementById('submit').addEventListener('click', function () {
  var values = {
    contact: document.getElementById('contact').value,
    vouchers: []   // 宿主在提交前自动填成 [{fileId,name,size,mime,url}, …]
  };
  window.parent.postMessage({
    type: 'movo:form-submit',
    pageId: 'complaint-form',
    action: 'submit',
    values: values,
    labels: { contact: '联系人', vouchers: '投诉凭证' }
  }, '*');
});
</script>
```

对应 `pages[].schema` 的字段声明（schema 由 backend-uploads 校验）：

```json
{ "name": "vouchers", "label": "投诉凭证", "type": "file", "required": false,
  "options": { "maxFiles": 5, "maxSizeMb": 10, "accept": ["image/*", ".pdf"] } }
```

如需页面自己预览/校验后再提交，用 `MovoForm.onChange('vouchers', function (files, state, error) { … })`，
`files[i]` 含 `fileId,name,size,mime,url`。

## 4. 实现位置

- `formBridge.ts`
  - 页面侧脚本：`formBridgeScript()` / `injectFormBridge(html)`（幂等；页面已含 `id="movo-form-bridge"` 则不重复注入）
  - 宿主上传：`uploadInteractionFile(file, {authToken, filename, maxSizeMb})` → `POST /askai-api/api/uploads`
  - 宿主桥状态机：`createFileUploadBridge({getAuthToken, post, getFieldOptions, onError})`
    （`handleMessage` / `isBusy` / `waitIdle` / `mergeValues` / `reset`）
  - 纯函数：`resolveFileFieldOptions(schema, bind)`、`normalizeSubmittedFileValue(value)`、
    `toSubmitFileRef(ref)`、`uploadErrorInfo(error)`、`normalizeFormMeta(raw)`、`mergeFormLabels(values, derived, pageMeta, pageLabels, pageOptionKeys)`
  - 注入桥另上报 `movo:form-meta`（页面内计算的 labels/optionKeys，见 §2.5）；页面侧提供 `readFileBytes` / `computeFormMeta` / `reportFormMeta`
- `InteractionDrawer.vue`：沙箱属性、`srcdoc` 注入、宿主桥；`authToken` prop 与 `upload-error` emit；持有最近一次 `movo:form-meta` 的 `pageMeta`，提交时用 `mergeFormLabels` 合并
- `InteractionInlineCard.vue`：沙箱属性、`srcdoc` 注入、宿主桥、`movo:form-height` 高度控制；同样消费 `movo:form-meta` 并用 `mergeFormLabels` 合并
- `InteractionDrawerHost.vue`：把 `authToken` 传给抽屉、把上传错误写入状态栏 `notice`

## 5. 自检记录（2026-12-26）

- `pnpm run typecheck`（apps/user-web）exit 0；`pnpm run build` exit 0。
- 宿主桥 selftest（17 项，mock fetch）：上传路径/鉴权/multipart 字段名 `file`/`maxSizeMb`、引用形状（含 url）、
  `mergeValues` 单文件数组/页面自带值、`maxFiles`、413/401 错误码与文案、超限预检、非法/过期选择忽略、
  空文件/非 Blob 拒绝、`localStorage.auth_token` 回退。
- Headless Chrome 158 真实 opaque 沙箱冒烟（`sandbox="allow-scripts allow-forms"`）：
  宿主 `iframe.contentDocument` 不可读、消息 `event.origin==='null'`、桥上报高度、选文件 → 宿主带 Bearer 上传 →
  回填 → `movo:form-submit` 合并出 `vouchers:[{fileId,name,size,mime,url}]`；无文件字段的旧式页面
  `form-ready → form-init → form-submit` 正常；**真实 `scripts/travel-demo/travel-form.html`** 注入桥后在同一
  opaque 沙箱里 `form-ready → form-init(prefill) → 自动填值 → form-submit(confirm_trip)` 正常，9 个 labels 保留，
  未注入任何文件字段。
- **t8 磁盘文件修复**（commit `bacb1b3`，日志 `D:\movo-poc\poc\t98-formbridge-fix\`）：真实 headless Chrome 158 +
  真实 HTTP `POST /askai-api/api/uploads` + CDP `DOM.setFileInputFiles` 选磁盘 PNG 76397B → 200、服务端 sha256 与源文件一致、
  `networkFailures=0`（无 `ERR_ALPN_NEGOTIATION_FAILED`）；同一 selftest 对旧 `f98cd7e` 包复现 ALPN 失败（`repro-old.log`）。
  8 场景：disk / multi（DataTransfer 2 文件）/ many（maxFiles 拒、无网络）/ big（maxSizeMb 拒、无网络）/
  accept（服务端 400 invalid_file_references）/ slow（change 后同步提交，`busyAtSubmit=true`，`waitIdle` 后合并）/
  legacy / 真实 travel-form 全 PASS；node 单测 19 checks PASS。
- **LABELS-01**（日志 `D:\movo-poc\poc\t99-t12-selftest\labels\labels-selftest.log`）：真实 t93 海报页 opaque 沙箱选模板提交，
  详情为中文标签 + `所选项：白纸编辑`；动态模板卡改选后更新为 `暖阳市集`；travel / 新式表单 / select 组 / 优先级单测 PASS。
- 最终 live E2E（投诉处理单 / t95 / t97 回归）由 verifier 执行。

## 6. 步骤徽标与自定义组件（T-0099 §2.3，t12）

- **步骤徽标** `StepBadge`（`../component/StepBadge.vue`）：指令带 `ui.run`（`{runId,flowId,flowTitle,stepIndex,stepCount,stepTitle}`，
  `stepIndex` 0 基）时显示 `第 {stepIndex+1}/{stepCount} 步 · {stepTitle||flowTitle}`（两标题都空则只显示 `第 i/n 步`）；无 run 不渲染，旧卡片外观不变。
  - `InteractionInlineCard.vue`：新增可选 `run` prop，徽标在 `.movo-inline-head`（状态行）与终态行；`AssistantMessageBody` 从 `open_form` 指令透传。
  - `InteractionDrawer.vue`：新增可选 `run` prop，徽标在 `.movo-interaction-status` 状态行；无 `interactionId` 的 legacy 抽屉用 `[data-interaction-runbar]` 小条。
    `InteractionDrawerHost.vue` 从实时 `open_form` 指令按 `interactionId` 建 `runByInteraction` 映射 → `activeRun`，透传给抽屉（手工打开且无指令时无徽标）。
  - `JobCards.vue`：`run: normalizeUiRun(directive.run)`，徽标在 `.movo-job-card__head`（标题与状态徽标之间）。
  - `ArtifactCard.vue`：新增可选 `run` prop，徽标在 `.movo-artifact-card__head`；`AssistantMessageBody` 从创建该 artifact 的指令透传。
  - DOM：`[data-movo-step-badge]` + `data-step-index` / `data-step-count`。
- **自定义 HTML 组件**（`CustomComponentCard` / `componentBridge.ts` / `api/uiComponents.ts` / `component/README.md`）：
  `payload.ui.type` 以 `custom.` 开头且带 `componentId` → `movoUi.ts` 的 `isCustomComponentDirective` 识别，`AssistantMessageBody` 内联渲染（不再记 unsupported）；
  无 `componentId` 的 `custom.*` 仍未知、安全忽略。组件桥与交互页互不影响：独立的 `movo:component-ready / init / action / action-result / height` 协议。
  页面契约（`window.MovoComponent.emit / onInit / getData`、init 形状、8000 字符上限、`[组件操作]` 消息、示例）见 `../component/README.md`。
- 自测（`D:\movo-poc\poc\t99-t12-selftest\`）：`t12-browser.mjs`（真实 Vue 组件 + headless Chrome + mock API）与 `node-bridge.test.mjs`；
  `labels\run.mjs` 为 LABELS-01；`t12-browser.log` / `t12-result.json` / `node-selftest.log` 为输出。
