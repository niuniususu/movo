# 用户消息结构化卡片（T-0101 / #5）

对话里由前端/后端拼出的三类「机器形状」用户消息，原本会把整段 JSON 直接塞进蓝色气泡。本目录只负责**展示层**：解析成功后换成同族的友好卡片，解析失败时原样退回原来的普通气泡。

> 不修改发送文本：`[组件操作] {...}` / `[路书批注] {...}` / `[A2UI action] ...` 仍是模型收到的文本协议，也仍然是入库存的 content。没有新增落库字段，没有改发送端/后端；历史消息挂载时同样靠解析展示。

## 文件

| 文件 | 作用 |
| --- | --- |
| `parse.ts` | 纯函数：三种协议的解析、分发、字段/值格式化、摘要、敏感键过滤 |
| `StructuredMessageCard.vue` | 公共壳：图标圆 + 标题 + 徽标 + 单行摘要 + 右侧「详情/收起」按钮 + `<dl>` 展开区 + 默认正文插槽 |
| `ComponentActionMessage.vue` | `[组件操作]` 卡；懒加载页面 title/actions 元数据 |
| `ArtifactCommentsMessage.vue` | `[路书批注]` 卡；批注正文常显，展开只看元数据与 HTML 字符数 |
| `A2uiActionMessage.vue` | `[A2UI action]` 卡 |
| `componentMeta.ts` | 组件页元数据的懒加载 + 模块级缓存（只 `[组件操作]` 调用） |

接线：`components/chat/UserMessageContent.vue` 分发并传入 `sessionId` / `authToken` / `agentKey`；`ChatWindow.vue` 只向它补传可选的 `authToken` / `agentKey`（保持向后兼容）。顺序固定为：

```
question_answer  >  [交互页提交]  >  [组件操作]  >  [路书批注]  >  [A2UI action]  >  普通文本
```

`question_answer`、`[交互页提交]`（`InteractionSubmission.vue`）的既有渲染不变。普通文本仍走 `CollapsibleUserText`。

## 三种协议

### 1. `[组件操作] {json}`

发送端：`components/component/componentBridge.ts::validateComponentAction`（`text = '[组件操作] ' + JSON.stringify({componentId, action, data})`，单行、≤8000 字符）。

```json
{
  "componentId": "poster-result",
  "action": "modify",
  "data": { "instruction": "换成白纸编辑模板…", "templateId": "paper", "version": 2 }
}
```

- `componentId`：非空字符串（页面 id）。
- `action`：`/^[A-Za-z][A-Za-z0-9_.:-]{0,63}$/`（与发送端一致）。
- `data`：对象或 `null`（缺省归一成 `null`）。

解析要求：前缀后的内容是 JSON 对象、`componentId` 非空、`action` 合法、`data` 是对象/`null`；否则 `null` → 原气泡。

### 2. `[路书批注] {json}`

发送端：chat-api `app/movo_ui/artifact_docs.py::submit_comments`（当前版本 HTML 一并带上）。

```json
{
  "artifactId": "art_…",
  "title": "云南路书",
  "version": 2,
  "comments": [
    {
      "id": "artc_…",
      "anchor": { "selector": "#day-2", "text": "第二天·大理古城", "rect": { "x": 0.1, "y": 0.2, "w": 0.8, "h": 0.05 } },
      "comment": "第二天想改成洱海骑行…"
    }
  ],
  "html": "<!doctype html>…整份当前版本 HTML…"
}
```

- 后端实际把引用线索放在 `comments[].anchor`（`{selector,text,rect}`）；解析器也兼容把它们直接放在 comment 上的历史形状。
- 校验：`artifactId` 非空、`comments` 是数组且每项为对象；`title` / `version` / `html` 缺失时分别回退为 `''` / 不显示版本 / `''`。
- `html` **只读 `.length`**，绝不渲染、不进入可见正文或详情（展开详情只显示「已附当前版本 HTML · N 字符」）。

### 3. `[A2UI action]` + 可读文字 + fenced `json` 代码块

发送端：`components/a2ui/A2uiNode.vue`。

````
[A2UI action] 选择了 经典套餐

```json
{
  "version": "1.0",
  "action": {
    "name": "select_plan",
    "surfaceId": "travel-plan",
    "sourceComponentId": "plan-card",
    "timestamp": "2026-12-26T10:30:00.000Z",
    "context": { "planId": "classic", "guests": 2 },
    "userMessage": "选择了 经典套餐"
  }
}
```
````

- 前缀后、`json` 围栏前的内容作为可读文字（`userMessage`）；没有时再取 `action.userMessage`，仍没有则标题为「A2UI 操作」。
- 校验：能解析 JSON、`action` 为对象、`action.name` 非空。`context` 非对象时按 `{}`，`surfaceId` / `sourceComponentId` 缺失显示 `—`。
- 时间戳只要是 `Date` 能解析的字符串/数字，就按本地时间显示 `YYYY-MM-DD HH:mm:ss`；不可解析则不显示该行。

## 解析 / 渲染规则

- 所有内容通过 `{{ }}` / 文本节点插值。**没有任何 `v-html`**；对象/数组的 JSON 都放进 `<pre>{{ text }}</pre>` 的文本里。
- `parseStructuredMessage(raw)` 按前缀分发并返回判别联合；调用方仅在 `parseInteractionSubmission` 与 `question_answer` 都为否时才调用它。
- 普通文本、`question_answer`、`[交互页提交]`、附件卡片、图片、`UserMessageActions` 的渲染路径均保持不变。

### `[组件操作]` 卡

- 标题：页面 `title`；元数据未返回/失败/无标题时先显示「组件操作」，加载完响应式更新。
- 徽标：`actions` 中 `name === action` 的 `label`，否则保留原 `action`。
- 摘要：`data` 中按顺序取第一个非空字符串 `instruction` / `message` / `summary` / `text` / `reason` / `comment`，压成一行并截到 100 字符以内；否则「N 个字段」（只数可见字段）；没有可见字段时「无附加数据」。CSS 单行省略。
- 详情字段顺序：先按 `actions.fields` 的声明顺序列出「已声明且 data 中存在」的键，再列 `data` 里其余键。标签取 `fields[key]`（中文映射），未声明用原 key。
- 值格式化：
  - 字符串原样（空串显示 `—`；长文本 `white-space: pre-wrap; overflow-wrap: anywhere` 保留换行）；
  - 数字原样，布尔 → `是` / `否`，`null` → `—`；
  - 原始类型数组用 `、` 连接；含对象/数组的数组与对象 → 2 空格缩进 JSON，放进 `<pre>`；
  - `data` 为 `null`、`{}` 或只有敏感键时，详情显示「无附加数据」。
- **敏感键不展示**：大小写不敏感、子串匹配，忽略 `_ - . /` 分隔符。当前片段：`token`、`secret`、`password`、`passwd`、`pwd`、`authorization`、`apikey`、`accesskey`、`privatekey`、`credential`、`cookie`、`密码`、`令牌`、`密钥`。顶层字段命中即跳过（即使 `actions.fields` 声明了它）；对象/数组**嵌套**的键也会在 `JSON.stringify` 前递归过滤。因此 `pushToken`、`api_key`、`X-Api-Key` 等都不会泄露。
- 展开按钮文案：`详情` ↔ `收起`（`type="button"`、`aria-expanded`、`aria-controls` 指向 `<dl>` 的 id）。

### `[路书批注]` 卡

- 标题：`title`（缺省「路书批注」）。
- 徽标：`v{version} · {N} 条批注`；无版本时 `{N} 条批注`。
- 正文**不展开也可见**：按序号列出每条 `comments[].comment`（长文本 `pre-wrap` 自动换行）；有 `anchor.text` 时以「引用线索」小号灰字显示 `「…」`，有 `anchor.selector` 时显示等宽灰字选择器。
- `comments` 为空显示「无批注」。
- 展开详情：产物 ID、版本、批注条数、附带 HTML（`已附当前版本 HTML · {html.length} 字符` / `未附带 HTML`）。**不显示 HTML 内容**。

### `[A2UI action]` 卡

- 标题：前缀后的可读文字（`userMessage`），无则「A2UI 操作」；有可读文字时摘要行标注「A2UI 操作」。
- 徽标：`action.name`，**保留原名**（不做 snake/camel → 空格/首字母大写的自动转换），与原协议一致。
- 展开详情：`动作名`（`action.name`）、`界面标识`（`surfaceId`）、`来源组件`（`sourceComponentId`）、`时间`（可解析才显示）、`context` 每个键值（`context` 的键同样**保留原名**；值按上面的字符串/数字/布尔/数组/对象规则格式化，并递归过滤敏感键）。

## `actions` 元数据（可选，后端并行契约）

`GET /askai-api/api/interaction-pages/{componentId}?sessionId=…&agentKey=…`（`Authorization: Bearer …`）的详情 `page` 可带：

```ts
interface ComponentActionMeta {
  name: string
  label: string
  fields?: Record<string, string>   // data key -> 展示标签（对象键顺序即展示顺序）
}
```

- 前端类型：`api/interactionPages.ts` 的 `ComponentActionMeta`，`InteractionPage.actions?: ComponentActionMeta[]`；`getInteractionPage()` 现在会保留可选 `kind` 与 `actions`（并做最小字段归一化：`name` 非空的项保留，`label` 缺省回退 `name`，`fields` 只留字符串值）。
- 消费：`ComponentActionMessage.vue` → `componentMeta.ts::loadComponentActionPageMeta()` → `api/uiComponents.ts::fetchComponentPage()` → `getInteractionPage()`。
- 懒加载：只有挂载了 `[组件操作]` 卡才会请求；普通文本/其它卡不发请求，不阻塞消息渲染。
- 缓存：模块级 `Map`，键为 `componentId + agentKey + sessionId`（NUL 分隔），同一键只发一次请求；失败（404/网络/无权限/坏响应）也缓存为 `null`，避免每条消息重复打网络。`authToken` 不进缓存键（避免 token 进入 Map key），探测请求失败时由 API 客户端统一静默处理。
- 静默回退：失败或旧页面没 `actions` 时，标题「组件操作」（若 title 取到但无 actions 则显示 title）、徽标为原 `action`、字段标签为原 key。卡片根上有 `data-component-meta="loading|ready|fallback"` 便于自测观察。
- `fetchComponentPage` / `getInteractionPage` 本身对 HTTP 非 2xx、网络异常、坏 JSON 都 `return null`；`componentMeta.ts` 再兜底 `.catch(() => null)`，没有 unhandled rejection、没有 `console.error` / `console.warn`。

## 视觉与可访问性

- 与 `interaction/InteractionSubmission.vue` 同一套 token/尺寸：边框 `--mv-border`（`#e2e8f0`）、圆角 14px、浅底 `--mv-surface-2`（`#f8fafc`）、成功绿图标圆 `--mv-success-soft`/`--mv-success`（`#dcfce7`/`#047857`）、标题 700 `--mv-text`（`#1e293b`）、摘要 `--mv-text-muted`（`#64748b`）、右侧「详情」`--mv-link`（`#2563eb`）带 chevron。
- 展开区是 `<dl>`：两列 grid，`dt` 11.5px `--mv-text-muted`，`dd` 12.5px `--mv-text` / `pre-wrap` / `overflow-wrap: anywhere`；`max-width: 640px` 以下单列。
- 徽标/摘要均单行省略；卡片不横向撑破容器（`min-width: 0` / `max-width: 100%`）。
- 仅按钮可聚焦，`aria-expanded` 同步；展开时按钮文字变「收起」。图标为装饰性 `aria-hidden`。
- 没有新依赖；仅用 Vue 3（已有）与本仓库 CSS 变量。

## 自测

- 真实 `UserMessageContent` + mock fetch 的 Vite harness 与 headless Chrome 在 `D:\movo-poc\poc\t101-frontend-selftest\`（不属于仓库）。
- 覆盖：元数据成功（标题/徽标/中文标签/摘要/缓存去重）、404 与网络失败回退、12KB 路书 HTML 不泄露且详情显示字符数、A2UI context 详情、伪 JSON/缺字段回退原气泡、普通文本/question_answer/`[交互页提交]` 不受影响、console.error / pageerror 计数为 0。
- 日志与截图同目录：`typecheck.log`、`build.log`、`t101-browser.log`、`t101-result.json`、`screenshots/*.png`。
