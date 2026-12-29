# 自定义 HTML 组件卡（T-0099 §2.3，t12）

业务 Agent 的 `pages[]` 里可以配置 `kind: "component"` 的页面（如 `poster-result`）；`uiBindings` 产出
`type: "custom.<name>"` 且带 `componentId` 的指令后，`AssistantMessageBody` 在消息流里内联渲染
`CustomComponentCard`。组件是**管理员配置的自包含 HTML**（与交互页同信任级），运行在 opaque 沙箱 iframe 中，
不拿宿主 token、不同源 fetch；数据由宿主注入、动作经 `postMessage` 回传。

```
payload.ui = { v:2, type:"custom.posterResult", title:"海报生成结果", componentId:"poster-result", dataRef:"uip_…",
               run:{ runId, flowId, flowTitle, stepIndex, stepCount, stepTitle } }   // 无流程的 Agent 没有 run
```

## 1. 宿主做什么

- 取组件 HTML：`GET /askai-api/api/interaction-pages/{componentId}?sessionId=…`（与交互页抽屉同一接口/鉴权；
  需要 `sessionId` 或 `agentKey`，Bearer auth）。取不到 → 卡片显示「组件不可用：未找到该组件或已下线。」+ 重试。
- 取数据：`GET /askai-api/api/ui/payloads/{dataRef}` → `{ref, data}`；`data` 即下发给组件的 init 数据
  （后端把指令的 `data` 放这里；指令没有 `data` 时存的是指令本身去掉敏感键）。失败 → 「组件数据加载失败，请重试。」+ 重试。
  无 `dataRef` 时用指令内联 `data`（兼容）。**组件页面不需要也不能自己发请求取数据。**
- 渲染：`iframe sandbox="allow-scripts allow-forms" referrerpolicy="no-referrer"`，`srcdoc = 组件 HTML + 注入的桥脚本`
  （桥脚本插在 `<head>` 开头，先于组件自己的脚本执行，所以脚本顶层可直接用 `window.MovoComponent`）。
  iframe 只认 `event.source === iframe.contentWindow`（`event.origin` 是 `'null'`）。
- 卡片：标题栏（`directive.title`，可点击折叠/展开，折叠时 iframe 不销毁、状态保留）+ 步骤徽标（`run`）。
  iframe 高度由注入脚本上报 `movo:component-height` 自适应：最小 120px、最大 `max(360, min(860, 视口高×0.68))`，更高在卡内滚动。
- 白名单：只有 `type` 以 `custom.` 开头**且**带非空 `componentId` 的指令会渲染；`custom.*` 无 `componentId` 视为未知，安全忽略（不再记 unsupported）。

## 2. 组件页面可用 API：`window.MovoComponent`

| 成员 | 说明 |
|---|---|
| `MovoComponent.componentId` | 当前组件的 `componentId`（如 `"poster-result"`） |
| `MovoComponent.onInit(fn)` | 注册初始化回调 `fn(data)`；若 `movo:component-init` 已到达会异步立即回调。返回取消订阅函数 |
| `MovoComponent.getData()` | 最近一次 init 数据的副本；未 init 返回 `null` |
| `MovoComponent.getTheme()` | 当前主题 `'dark' \| 'light'`；未收到 init 返回 `null` |
| `MovoComponent.ready()` | 是否已收到 init（boolean） |
| `MovoComponent.emit(action, payload)` | 发送组件动作。返回 **Promise，永不 reject**：`{ok:true}` 或 `{ok:false, error, message}` |
| `MovoComponent.version` | `1` |

两种接收 init 的方式任选其一：

```js
// A. 便捷 API（推荐）
MovoComponent.onInit(function (data) { render(data) })

// B. 自己听 message / CustomEvent
window.addEventListener('message', function (e) {
  if (e.source !== window.parent) return
  if (e.data && e.data.type === 'movo:component-init') render(e.data.data)
})
window.addEventListener('movo:component-init', function (e) { render(e.detail.data) })
```

`movo:component-init` 由宿主在「iframe 加载完成 + 组件 HTML 已注入 + dataRef 数据已取到」后发送，形状：
`{ type:'movo:component-init', componentId:'poster-result', data: <payload data>, theme: 'dark' | 'light' }`。
组件无需自己发 `movo:component-ready`（注入脚本自动发；发了也无害）。
高度：**组件不用管**（注入脚本自动测 `document.documentElement/body` 的高度并上报 `movo:component-height`，也会在
ResizeObserver / 字体加载后重测）。

**主题（light / dark）**：`theme` 取自宿主的 `html.theme-dark` 类。注入脚本收到 init 后会把主题写到
`document.documentElement.dataset.movoTheme = theme`（即 `<html data-movo-theme="dark">`），组件 CSS 可直接用
`:root[data-movo-theme="dark"] { … }` 适配；`movo:component-init` 的 `CustomEvent.detail` 也带 `theme`，也可以用
`MovoComponent.getTheme()` 读取。用户切换主题时宿主监听 `html` 的 `class` 变化，发
`{ type:'movo:component-theme', theme }`；注入脚本更新 `data-movo-theme` 并在 `window` 派发同名
`CustomEvent`（`detail: { theme }`）。只读 `data`、不关心主题的旧组件行为完全不变（多出的 `theme` 字段与
`data-movo-theme` 属性可忽略）；初始渲染拿不到主题时在 `onInit` 或 `movo:component-theme` 回调里读即可。

## 3. 动作回传 `MovoComponent.emit(action, payload)`

- `action`：字符串，trim 后 1–64 位，以字母开头，仅 `[A-Za-z0-9_.:-]`（如 `regenerate`、`modify`、`switch_template`）。
  建议用动词/下划线小写；`download` 也合法，但纯前端下载（`<a download>` / Blob）不必 emit。
- `payload`（即 `data`）：任意可 JSON 序列化的值（对象/数组/原始值；`undefined` → `null`）。不能有循环引用/BigInt
  （页面侧直接返回 `{ok:false,error:'invalid_payload'}`，不发）。
- 宿主成功时把它变成一条**用户消息**：
  `[组件操作] {"componentId":"poster-result","action":"regenerate","data":{...}}`（单行 JSON，prefix + 空格 + JSON），
  经既有聊天发送路径（ChatWindow 的 `@a2ui-action` → `emit('send', ...)`）发出，随后由 Agent 正常响应。
- **大小上限：整条消息（`[组件操作] ` + JSON）≤ 8000 字符**。超出宿主拒绝、不发送，卡片显示红色提示，
  `emit` 得到 `{ok:false,error:'too_large',message:'组件操作内容过长（N 字符，最多 8000 字符），已取消发送'}`。
  ⚠️ 不要把海报 dataURL/SVG 大字符串、整段文档塞进 payload——只传小标识（模板 id、版本号、修改指令等）。
- 宿主校验（`validateComponentAction`）：`componentId` 必须等于卡片的 `componentId`（→ `component_mismatch`）；
  action 格式（→ `invalid_action`）；可序列化（→ `invalid_payload`）；长度（→ `too_large`）。
  失败时卡片 `[data-component-notice]` 显示原因，`emit` 得到 `{ok:false,error,message}`。下一次成功动作会清除提示。
- 页面侧只做两件本地拒绝：循环引用/BigInt（无法 postMessage）→ `invalid_payload`；宿主 5s 不回 →
  `{ok:false,error:'timeout'}`。其余一律发给宿主裁决。
- 结果消息：宿主 → iframe `{type:'movo:component-action-result', requestId, ok, error?, message?}`；桥内部据此 settle `emit` 的 Promise。
- 同一个 `requestId` 在宿主只处理一次；不在本卡片 iframe 上（`event.source` 不匹配）的消息被忽略。

```js
document.getElementById('btn-again').addEventListener('click', async function () {
  var r = await MovoComponent.emit('regenerate', { templateId: data.templateId, version: data.version })
  if (!r.ok) showHint(r.message)
})
```

## 4. 自包含页面骨架（poster-result 参考）

```html
<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8" />
<style>
  body { margin: 0; font-family: system-ui, sans-serif; }
  .wrap { padding: 16px; }
  .poster { display: block; width: 100%; max-width: 360px; border-radius: 12px; }
  button { padding: 8px 14px; border-radius: 10px; cursor: pointer; }
</style></head>
<body>
  <div class="wrap">
    <h3 id="title">正在加载…</h3>
    <img id="poster" class="poster" alt="海报" />
    <div>
      <button id="btn-again" type="button">再来一张</button>
      <button id="btn-edit" type="button">我要修改</button>
      <button id="btn-download" type="button">下载</button>
    </div>
    <p id="hint"></p>
  </div>
  <script>
    var state = null
    function render(data) {
      state = data || {}
      document.getElementById('title').textContent = state.title || '海报已生成'
      document.getElementById('poster').src = state.imageUrl || ''
    }
    MovoComponent.onInit(render)
    document.getElementById('btn-again').addEventListener('click', function () {
      MovoComponent.emit('regenerate', { templateId: state && state.templateId })
    })
    document.getElementById('btn-edit').addEventListener('click', function () {
      MovoComponent.emit('modify', { instruction: '把主标题换成蓝色' })
    })
    document.getElementById('btn-download').addEventListener('click', function () {
      var a = document.createElement('a'); a.href = state.imageUrl; a.download = 'poster.svg'; a.click()
    })
  </script>
</body></html>
```

注意：

- 不要依赖 `localStorage`/`cookie`/同源 `fetch`（opaque origin 下不可用）；所有数据用 init，动作只用 `MovoComponent.emit`。
- 不要写死 `100vh`；内容多高由内容决定（宿主按上报高度自适应，超出在卡内滚动）。
- 脚本放 `</body>` 前即可；桥脚本在 `<head>` 开头，先于它执行。页面自己已经带 `id="movo-component-bridge"` 时不会重复注入。
- 同一条助手消息里同一个 `(componentId, dataRef)` 只渲染一张卡；不同 dataRef 各自一张卡。

## 5. 步骤徽标（`ui.run`，t12）

带 `run` 的指令会在以下卡片显示轻量徽标 `第 {stepIndex+1}/{stepCount} 步 · {stepTitle||flowTitle}`
（`stepIndex` 为 0 基；`stepTitle`/`flowTitle` 都空时只显示 `第 i/n 步`；`run` 缺失或非法时不渲染，旧卡片外观不变）：

- `CustomComponentCard`（标题栏）、`InteractionInlineCard`（头部状态行 / 终态行）、`InteractionDrawer`（状态行；legacy 无交互记录时独立小条）、
  `JobCards`（卡片头）、`ArtifactCard`（卡片头；run 来自创建该 artifact 的指令）。
- DOM：`[data-movo-step-badge]`，属性 `data-step-index`（0 基）/`data-step-count`；样式 `.movo-step-badge`。
- 组件本身不需要关心徽标，宿主从指令 `run` 读取。

## 6. 实现位置与自测

- `componentBridge.ts`：`componentBridgeScript(componentId)` / `injectComponentBridge(html, componentId)` /
  `validateComponentAction(raw, expectedComponentId)`；常量 `COMPONENT_ACTION_PREFIX='[组件操作]'`、`COMPONENT_ACTION_MAX_CHARS=8000`、
  `COMPONENT_ACTION_PATTERN`、`COMPONENT_ACTION_TIMEOUT_MS=5000`、`COMPONENT_BRIDGE_ID='movo-component-bridge'`。
  主题：`ComponentBody.vue` 的 `postInit()` 在 `movo:component-init` 里带 `theme`，并用 `MutationObserver`
  监听 `html[class]`，主题变化时发 `movo:component-theme`；注入脚本写入 `document.documentElement.dataset.movoTheme` 并转发同名 `CustomEvent`。
- `CustomComponentCard.vue`：取数（`api/uiComponents.ts` → `fetchComponentPage` / `fetchComponentPayload`）、iframe srcdoc、桥消息处理、高度、折叠、错误/重试/提示。
- `StepBadge.vue`：`run` → 徽标文本（`movoUi.ts` 的 `normalizeUiRun` / `stepBadgeText`）。
- `api/uiComponents.ts`：复用 `api/interactionPages.ts` 的 `getInteractionPage` / `getPayload`。
- `interaction/movoUi.ts`：`isCustomUiType` / `isCustomComponentDirective` / `normalizeUiRun` / `stepBadgeText`；`noteUnknownUiDirective` 对合法 custom 指令静默。
- `AssistantMessageBody.vue`：`customComponents` computed → `<CustomComponentCard @action="text => emit('a2ui-action', text)">`（ChatWindow 既有 `@a2ui-action` → `emit('send', {text})` 路径）；`open_form`/`artifact` 的 `run` 也在这里透传。
- 自测（仓库外 `D:\movo-poc\poc\t99-t12-selftest\`）：`node-bridge.test.mjs`（纯函数/脚本/注入 12 组）与
  `t12-browser.mjs`（headless Chrome 挂载真实 Vue 组件 + mock API：init、emit、超限、非法 action、伪造 componentId、异源消息、
  折叠保活、重试、高度、四类卡片徽标、AssistantMessageBody 集成与 `[组件操作]` 文本）。
