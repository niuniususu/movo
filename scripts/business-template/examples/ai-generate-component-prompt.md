# 让 AI 生成自定义组件 · 提示模板

> 「AI 现场生成组件」是**作者阶段**能力：你在搭业务时，把下面这段提示连同业务需求交给 AI，让它产出**一个**自包含 HTML 组件文件；你审核后写进业务 Agent 的 `pages[]`（`kind:"component"`）并发布。运行时不自动发布组件（Agent 版本冻结原则）。
> 可直接复制的成品见 [`result-card.component.html`](result-card.component.html)。

## 怎么用

1. 复制下面的「提示模板」，把 `{{…}}` 换成你的业务信息：
   - `{{组件名}}`：将写进 `pages[].id` 的英文 kebab-case 名（如 `quote-result`），它同时也是 `uiBindings[].ui.componentId`；
   - `{{数据形状}}`：你的业务 JSON 经过 `uiBindings.ui.data` 物化后，组件 `movo:component-init` 里会拿到的对象；
   - `{{动作清单}}`：用户能做哪些动作、每个动作的 action 名和 payload 字段；
   - `{{视觉要求}}`：宽度约 560–720px 的消息流内联卡片，轻量、清晰、可访问。
2. 把 AI 返回的 HTML 保存为 `scripts/<你的业务>/<组件名>.html`，按「审核清单」过一遍；
3. 在 `agent-config.mjs` / `setup.mjs` 里：
   - `pages[]` 增加 `{ id:"{{组件名}}", kind:"component", title:"…", description:"…", html:<文件内容> }`（`display` 缺省即 `inline`，可省略）；
   - `uiBindings[]` 增加 `{ tool:"<编译名>", when:"$.ok", ui:{ type:"custom.<指令名>", componentId:"{{组件名}}", title:"$.title", data:{…} } }`；
   - `flows[].steps[]` 里在合适位置加 `{ type:"custom", componentId:"{{组件名}}", title:"…" }`（放在 `job` 之后 = 生成完成才出结果）；
   - `instructions` 里写清收到 `[组件操作] {...}` 后各 `action` 该调用哪个工具、传什么参数。
4. 在 `selftest.mjs` 里像 `scripts/poster-demo/selftest.mjs` 一样用最小 DOM shim 或 headless 浏览器验证：ready/init 渲染、每个按钮 emit 的 action 与 payload、无图/空数据兜底。发布后由 verifier 在真实 E2E 里点按钮验证 `[组件操作]` 回到会话。

## 提示模板（复制整段）

```text
你是一名资深前端工程师。请为 MOVO 业务对话生成「{{业务名称}}」的结果组件：一个单文件、自包含的 HTML 文档（内联 CSS + 内联 JS，不含任何外部资源）。只输出 HTML 代码，不要解释。

【运行环境与硬性约束】
- 组件由平台渲染在对话消息流里的沙箱 iframe 中（sandbox="allow-scripts allow-forms"，opaque origin）。不能使用 localStorage / sessionStorage / cookie，不能做同源 fetch/XHR，不能校验 event.origin，不能引用外链脚本、样式、字体、图片（不允许 http(s):// 资源、@import、<script src>、<link>）。
- 宿主会注入桥脚本，提供全局 window.MovoComponent；同时你也可以用 postMessage 直接与宿主通信。所有用户数据必须通过 textContent / setAttribute 安全写入 DOM，禁止把数据拼进 innerHTML。
- 页面加载后向宿主上报就绪：window.parent.postMessage({ type:'movo:component-ready', componentId:'{{组件名}}' }, '*')。
- 监听宿主下发的数据：window.addEventListener('message', e => { if (e && e.data && e.data.type === 'movo:component-init') render(e.data.data || {}) })。e.data.data 就是业务指令 data 物化后的对象。
- 用户动作统一走：function emit(action, payload) { if (window.MovoComponent && typeof window.MovoComponent.emit === 'function') window.MovoComponent.emit(action, payload); else window.parent.postMessage({ type:'movo:component-action', componentId:'{{组件名}}', action:action, data:payload }, '*'); }
  动作会作为一条用户消息 [组件操作] {"componentId":"{{组件名}}","action":"…","data":{…}} 发回当前对话；action + data 序列化必须 ≤ 8000 字符，所以 payload 只放 id、选项、少量短文本，绝不放图片 data URL 或大段 HTML。
- 高度自适应由宿主处理：不要用 100vh / position:fixed 撑满，内容自然排版即可；窄屏（≤560px）下按钮换行、图片自适应。

【组件名 / 数据形状】
- componentId：{{组件名}}
- init data（可能字段缺失或为空，必须优雅兜底）：{{数据形状}}
  （示例：{ "id":"Q-20261226-001", "title":"报价结果", "summary":"一句话结论", "items":[{"label":"总价","value":"¥12,800"}], "note":"备注", "tone":"ok"|"warn" } ）

【界面与交互】
- 顶部：小标题 + 业务标题 + 可选状态徽标；主体：摘要、键值信息列表，可选图片/表格等：{{主体内容}}。
- 动作按钮：{{动作清单}}
  （示例：确认无误 → emit('accept', { id }); 我要修改 → 展开一个 textarea，点击发送后 emit('revise', { id, instruction })，instruction 为空时只提示不发送。）
- 发送动作后禁用按钮并显示「已发送，等待新的结果回到对话…」；收到新的 component-init 时重新渲染并恢复按钮。
- 没有数据/字段缺失时显示占位提示，禁用动作按钮；按钮要有 disabled 样式和 aria 属性；文案用简体中文，专业、简洁。
- 视觉：白底卡片、14–16px 圆角、1px 浅色描边、轻阴影；主色 1 个 + 中性色；卡片宽度自适应（约 560–720px）；正文 14px/1.6，标题 16px；不要依赖任何外部字体（用系统字体栈 -apple-system,"Segoe UI","Microsoft YaHei","PingFang SC",sans-serif）。
- 可选：用 CSS 变量集中颜色（--ink/--muted/--line/--brand/--soft），不要用 !important、不要动画干扰阅读。

【代码要求】
- 完整 <!doctype html> 文档，<meta charset="utf-8"> 与 viewport；一个 <script> 包在 IIFE 里；不用 ES module；不用第三方库；总大小 ≤ 60KB（平台上限 250,000 字符）。
- 暴露 window.__{{camelComponentName}} = { render, emit } 便于无头自测（可选）。
- 输出前自检：无外链、无 localStorage/sessionStorage/fetch、无 event.origin、无 innerHTML 注入用户数据、有 component-ready、有 component-init 处理、每个动作 emit 的 action/payload 与上面一致、空数据兜底、按钮发送后禁用。

【输出】只给一个 HTML 代码块。
```

## 审核清单（AI 产出后逐项过）

- [ ] 单文件 HTML；`grep` 不到 `http://` / `https://`（除注释或无需保留的命名空间）、`<script src`、`<link`、`@import`、`localStorage`、`sessionStorage`、`fetch(`、`.origin`
- [ ] 加载后发 `movo:component-ready {componentId}`；处理 `movo:component-init` 用 `e.data.data`
- [ ] 所有动作通过 `MovoComponent.emit(action, payload)`（无桥时退回 `movo:component-action` postMessage）
- [ ] payload 不含图片 data URL / 大段 HTML；序列化 < 8000 字符
- [ ] 用户数据只用 `textContent` / `setAttribute` 写入；空数据、字段缺失、非 `data:image/` 图片 URL 有兜底
- [ ] 发送后按钮禁用并提示；再次 init 恢复可点
- [ ] 无 `100vh` / 固定定位；窄屏换行正常
- [ ] 在 `selftest.mjs` 里用最小 DOM shim 或 headless 浏览器实际跑过：ready、init 渲染、每个按钮的 emit action/payload、空数据兜底
- [ ] 业务侧：`pages[]` 的 `id` = `componentId` = `uiBindings[].ui.componentId`；flow 的 `custom` 步骤放在需要的前置步骤之后；`instructions` 写清 `[组件操作]` 各 action 的处理方式

## 业务侧接线片段（与 `poster-demo` 相同）

```jsonc
// pages[]
{ "id": "quote-result", "kind": "component", "title": "报价结果", "html": "<上面的 HTML>", "display": "inline" }

// flows[].steps[]
{ "type": "open_form", "pageId": "quote-form", "title": "确认需求" }
{ "type": "job", "title": "报价计算" }
{ "type": "custom", "componentId": "quote-result", "title": "报价结果" }

// uiBindings[]（tool 用编译名；data 里每个值是 "$.路径"，整值引用业务 JSON）
{ "tool": "<编译名>", "when": "$.ok",
  "ui": { "type": "custom.quoteResult", "componentId": "quote-result", "title": "$.title",
          "data": { "id": "$.quoteId", "title": "$.title", "summary": "$.summary", "items": "$.items", "tone": "$.tone" } } }

// instructions 里补一段：
// 收到 [组件操作] {"componentId":"quote-result","action":"revise","data":{"id":"…","instruction":"…"}} 时，
// 调用 <修订工具>（{ quoteId: data.id, instruction: data.instruction }）；action:"accept" 时调用 <确认工具>（{ quoteId: data.id }）。
```

> 现成参考：[`../../poster-demo/poster-result.html`](../../poster-demo/poster-result.html)（图 + 下载 + 再来一张 + 我要修改）与 [`../../poster-demo/agent-config.mjs`](../../poster-demo/agent-config.mjs)（`custom.posterResult` 绑定 + flow custom 步骤）。
