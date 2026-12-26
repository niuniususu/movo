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
[页面→宿主] movo:file-selection        {bind, selectionId, count}
[页面→宿主] movo:file-upload-request   {requestId, selectionId, bind, index, fileName, file(File)}   × count
[宿主]     校验 event.source；按 schema 的 maxFiles / maxSizeMb 预检；
           fetch POST /askai-api/api/uploads（multipart，字段 file；可选 maxSizeMb；
           Authorization: Bearer <宿主代持的 auth_token>）
[宿主→页面] movo:file-upload-result    {requestId, index, ref:{fileId,name,size,mime,url}}
            或 movo:file-upload-error  {requestId, index, code, message}
[页面] helper 收齐同一 selection 的结果 → 更新 refs/state/dataset/状态文本 → 触发 onChange / movo:files-changed
[页面→宿主] movo:form-submit           {type, pageId, action?, values, labels?}   （values 可省略文件字段）
[宿主]     values = uploader.mergeValues(values) → POST /api/interactions/{id}/submit
```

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
    `toSubmitFileRef(ref)`、`uploadErrorInfo(error)`
- `InteractionDrawer.vue`：沙箱属性、`srcdoc` 注入、宿主桥；新增 `authToken` prop 与 `upload-error` emit
- `InteractionInlineCard.vue`：沙箱属性、`srcdoc` 注入、宿主桥、`movo:form-height` 高度控制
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
- 最终 live E2E（投诉处理单 / t95 / t97 回归）由 verifier（t6）执行。
