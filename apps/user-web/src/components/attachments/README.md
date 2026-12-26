# 附件解析卡片（T-0099 §1.2，t10）

用户消息里的上传文档（`message.documents[]`）在气泡内的附件区渲染为解析卡片：
文件名、大小、状态徽标、可折叠的解析文本预览、原文件链接。由 `UserMessageContent.vue` 渲染，
数据来自 chat-api 的后台解析（t9）与 `GET /askai-api/api/chat/uploads/parse?object_path=…`。

## 1. 文件

| 文件 | 作用 |
|---|---|
| `AttachmentParseCard.vue` | 单个文档的卡片：状态轮询、徽标、预览展开/收起、原文件链接、重试 |
| `parseView.ts` | 纯函数：状态 → 徽标文案/tone、大小格式化、6 行 teaser、4000 字符预览切片、截断提示、链接白名单 |
| `../../api/attachmentParse.ts` | `fetchAttachmentParse(objectPath, {authToken?, signal?})`、`normalizeParseView`、`AttachmentParseHttpError`、`isTerminalParseStatus`、`attachmentParseUrl` |

## 2. 页面用法

`UserMessageContent.vue`（已在用）：

```vue
<div v-if="message.documents?.length" data-user-documents data-attachment-parse-list>
  <AttachmentParseCard
    v-for="(doc, docIdx) in getDisplayDocuments(message.documents)"
    :key="doc.object_path || doc.id || doc.url || docIdx"
    :document="doc"
    :icon="getDocPresentation(doc).icon"
    :auth-token="authToken"
    @preview="emit('document-preview', $event)"
  />
</div>
```

- `document`：`DocumentInfo`（`filename/title/type/url/signed_url/object_path/size/…`），可额外带
  `parse_status`（新上传响应里的 `pending|parsing|done|failed|unsupported`，可选）与 `parse_key`（= `object_path`，回退用）。
  解析 key 取 `object_path || parse_key`。
- `authToken`（可选）：不传时沿用宿主既有约定读 `localStorage.auth_token`（`ChatWindow` 目前不向
  `UserMessageContent` 传 token，所以默认走 localStorage；测试/嵌入方可显式传）。
- `pollIntervalMs`（可选，默认 `1200`）。
- `icon`（可选）：文件类型图标 URL（来自 `registries` 的 `resolveArtifactPresentation`）；不传用内置文件图标。
- 事件 `preview(document)`：点击文件名时触发；`UserMessageContent` 继续 `emit('document-preview', doc)`，保持旧预览抽屉入口。
- `document-preview` 的按钮现在是卡片里的文件名按钮（旧的大按钮列表已被卡片替换）；原文件链接是 `<a target="_blank" rel="noopener noreferrer">原文件</a>`。
- 哪些文档显示沿用 `getDisplayDocuments`：有非 md 文档时隐藏 md（内部产物），只有 md 时显示 md。

## 3. 状态与轮询

| 服务端 `status` | 徽标文案 | 轮询 |
|---|---|---|
| `pending` / `parsing` | `解析中…`（带旋转小点） | 继续，每 1.2s 一次（链式 `setTimeout`，不重叠） |
| `done` | `已解析 · N 页 · N 字`（`pages`/`chars` 来自响应） | 停止 |
| `failed` | `解析失败：<原因>`（`error` 去空白；空则「未知原因」；徽标最多 120 字符，`title` 为完整原因） | 停止 |
| `unsupported` | `暂不支持`（下附「暂不支持解析该类型附件，原文件仍可查看。」） | 停止 |
| 请求失败（网络 / 404 / 5xx / 响应形状不对） | `解析状态未知` + 「重试」小按钮（仅当有解析 key） | 停止（静默降级，不弹错、不抛未处理异常） |

时序：

1. 挂载（含历史消息）：若文档有 `object_path`/`parse_key`，立即 `GET /askai-api/api/chat/uploads/parse?object_path=<encodeURIComponent>`。
   无 key 的旧文档不请求，直接显示 `解析状态未知`（仍显示文件名/大小/原文件链接）。
2. 请求带 `Accept: application/json` 与 `Authorization: Bearer <token>`（显式 `authToken` 优先，否则 `localStorage.auth_token`）。
3. 响应为裸对象 `{object_path, status, chars, pages, truncated, error, markdown?}`（`markdown` 仅 `done` 时返回；`engine` 可选，不展示）。
   经 `normalizeParseView` 归一：非法状态/非对象 → 视为失败。
4. `pending`/`parsing` → `pollIntervalMs`（默认 1200ms）后再查；`done`/`failed`/`unsupported` → 停止。
5. 失败：`requestFailed=true`，若当前不是终态则状态置 `unknown`，停止轮询。点「重试」→ 重新查询（若仍非终态显示回「解析中…」）。
6. 卸载：`disposed=true`、清 `setTimeout`、`AbortController.abort()` 在途请求；过期响应按序号丢弃。
   同一实例换成另一个文档（key/文件名/声明状态变化）会重置并重新开始。

## 4. 预览

- 仅 `done` 且 `markdown.trim()` 非空时显示预览区；否则 `done` 显示「已解析，但没有可预览的文本。」且无展开按钮。
- 默认折叠：显示前 6 行 teaser（每行最多 160 字符；`display:-webkit-box; -webkit-line-clamp:6; max-height:6×行高` 双重限制为 6 行）。
- 点「展开解析预览」（`aria-expanded` 切到 `true`）：显示 `markdown.slice(0, 4000)`，纯文本 `<pre>`（`white-space: pre-wrap`，`textContent` 赋值，
  **不解析 HTML/Markdown**，原始 `<script>`/`<img>` 只作为文字显示）。最多先显示 4000 字符，超出提示：
  `已截断：仅显示前 4000 字符（共 N 字）`（N = `max(server chars, 实际返回的 markdown 长度)`）。
- 服务端 `truncated: true`（解析结果本身超过 200_000 字符上限）→ 额外提示 `原文过长，解析结果已截断（共 N 字）`；两条可同时出现，以「；」连接。
- 点「收起预览」回到 teaser。展开的 `<pre>` 有 `max-height:300px` 内部滚动。

## 5. 样式 / 可访问性 / DOM 钩子

- 不引入第三方依赖、不用 iframe；scoped CSS 使用 `--mv-*` 设计 token（`--mv-surface/--mv-border/--mv-brand/--mv-link/--mv-radius/--mv-warning/--mv-text-*`），带与其它会话卡片一致的十六进制回退。
- 徽标 `role="status" aria-live="polite"`；根节点 `aria-busy` 在解析中为 `true`。
- 可点击元素（文件名按钮、原文件链接、展开/收起、重试）都有 `:focus-visible` 轮廓。

DOM 钩子（E2E/自测用）：

| 选择器 | 含义 |
|---|---|
| `[data-attachment-parse-list]` / `[data-user-documents]` | 气泡内附件区容器 |
| `[data-attachment-parse-card]` | 卡片根；`data-parse-status="pending\|parsing\|done\|failed\|unsupported\|unknown"`、`data-parse-tone`、`data-object-path`（有 key 时）、`aria-busy` |
| `[data-attachment-name]` | 文件名按钮（点击触发 `document-preview`） |
| `[data-attachment-size]` | 大小文本（未知时不渲染） |
| `[data-parse-badge]` | 状态徽标；失败时带 `data-parse-error="<原因>"`，`title` 为完整文案 |
| `[data-parse-original-link]` | 原文件链接（`href = signed_url \|\| url`，仅允许 http(s)/blob/data/相对路径） |
| `[data-parse-teaser]` | 折叠时的 6 行预览（`<pre>`） |
| `[data-parse-toggle]` | 展开/收起按钮；`aria-expanded`、`aria-controls` 指向预览 `id` |
| `[data-parse-preview]` | 展开的纯文本预览（`<pre>`，≤4000 字符） |
| `[data-parse-truncated]` | 截断提示（无截断时不渲染） |
| `[data-parse-empty]` | done 但无文本 |
| `[data-parse-failure-detail]` | 失败说明「解析失败：<原因>。原文件仍可查看。」 |
| `[data-parse-unsupported]` | 不支持说明 |
| `[data-parse-unknown]` / `[data-parse-retry]` | 未知状态说明 / 重试按钮（仅请求失败且有 key 时） |

## 6. 自测（仓库外 `D:\movo-poc\poc\t99-t10-selftest\`）

- `node-view.test.ts` → `node-view.test.mjs`（`node-selftest.log`，`T10_NODE_SELFTEST_PASS 15 checks`）：
  `normalizeParseView` 五态/脏数据、终态判断、徽标文案/tone/原因截断、大小格式化、teaser 6 行、4000 切片边界、
  截断提示、链接白名单、URL 编码；`fetchAttachmentParse` 的 GET/Accept/Bearer（显式与 localStorage）、404/403/坏响应/网络错误类型、
  AbortError 透传、空 key 不发请求、signal 透传（mock fetch）。
- `t10-browser.mjs`（`t10-browser.log` / `t10-result.json`，`T10_BROWSER_PASS`）：Vite 构建**真实** `UserMessageContent` +
  `AttachmentParseCard`（`app/`，仅 stub 了与本卡片无关的 `@movo-product-extension` 产品壳），headless Chrome + mock HTTP
  `/askai-api/api/chat/uploads/parse`。覆盖：`pending→parsing→done`（请求 3 次、间隔 1227/1206ms、之后停止）、真实组件 `document-preview` 事件、
  6 行 teaser（`-webkit-line-clamp:6` + 高度 ≤ 6 行）、展开后恰为 `markdown.slice(0,4000)` 的纯文本（原始 `<script>/<img>/<b>` 不生成元素）、
  4000 截断提示、收起再展开、`failed`（解析失败：原因 + 原文件仍可点）、`unsupported`、404 静默 `unknown` + 重试后成功、网络断开静默 `unknown` + 重试、
  服务端 `truncated` 提示、空解析、畸形 200、旧文档无 `object_path`（不请求、显示未知、无重试）、md 在混合文档中被隐藏、仅 md 消息显示、
  显式 `authToken` 覆盖 localStorage、`pollIntervalMs=250` 生效、卸载后不再请求且无未处理错误、无 console error/Vue warning。
