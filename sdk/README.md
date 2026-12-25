# MOVO SDK（`@movo/sdk`）

零运行时依赖的 TypeScript / JavaScript 客户端，对接 MOVO 的两组对外契约：

1. **归一化事件 API v1**：`POST /askai-api/api/v1/chat/stream`（NDJSON，每行一个 JSON 事件）；
2. **公开业务 Agent 信息**：`GET /askai-api/api/business-agents/{key}`（用户态、只读、仅已发布 active）。

后端实现在 `services/chat-api/app/api/endpoints/events_v1.py`（路由注册在 `app/main.py`）。原始 v3 端点
（`POST /askai-api/api/chat/completions`、`POST /askai-api/api/chat`）保持不变。

```
sdk/
  src/                  TypeScript 源码（types.ts / errors.ts / client.ts / index.ts）
  dist/                 构建产物（ESM + .d.ts + sourcemap；仓库 .gitignore 忽略，构建生成）
  scripts/build.mjs     构建脚本（无需下载依赖：优先 sdk/node_modules，其次复用 apps/user-web 的 typescript）
  test/offline.test.mjs 离线单测（假 fetch，不访问网络）
  test/selftest.mjs     真实服务自测（pocuser token，agentKey=contract-review）
  package.json / tsconfig.json
```

## 构建与测试

要求 Node.js ≥ 18（`fetch` / `ReadableStream` / `TextDecoder`）。运行时零依赖；`typescript` 只是 devDependency。

```powershell
cd sdk
node scripts/build.mjs            # 生成 dist/；找不到本地 typescript 时复用 apps/user-web/node_modules/typescript
node test/offline.test.mjs        # 9 个离线用例
# 真实服务自测（不打印 token）：
$env:MOVO_TOKENS_FILE = 'D:\movo-poc\poc\tokens.json'          # 读取 userToken
$env:MOVO_CREDENTIALS_FILE = 'D:\movo-poc\poc\credentials.json' # 可选：token 过期(401)时自动用 pocuser 重登
node test/selftest.mjs
```

bash 下把 `$env:X = '...'` 换成 `export X='...'`。如果 `sdk/node_modules` 已安装（`pnpm install`），也可以用
`pnpm run build` / `pnpm test` / `pnpm run selftest`（每个脚本都会先构建）。构建产物不入库，拉取后先执行一次
`node scripts/build.mjs`。

自测环境变量：`MOVO_BASE_URL`（默认 `http://localhost:3000`）、`MOVO_AGENT_KEY`（默认 `contract-review`）、
`MOVO_TOKEN`（直接给 token，优先于 `MOVO_TOKENS_FILE`）、`MOVO_SELFTEST_PROMPT`。

`test/selftest.mjs` 断言：公开 Agent 信息 200 且字段恰为 `key,name,description,icon,themeId,entry,cards,status`；
未知 key 返回 404 `business_agent_not_found`；流内事件 `v===1`、`seq` 从 1 连续递增、`ts` 不回退、类型都在 v1 契约内；
`message.delta` 先于闭合它的 `message.done`；`run.completed` 恰好一个且位于末尾；`result.text` 等于最后一个
`message.done.text`，最后一条消息的增量拼接与之一致；`onEvent` 回调顺序与 `result.events` 一致；`tool.call`
成对出现（started → completed，同 callId）；响应头带 `X-Conversation-Id` / `X-Message-Id`。

后端归一化的离线契约自测（容器内，不调用模型，118 条断言，覆盖工具/产物/失败/审批/提问/去重/序号）：

```powershell
docker exec movo-chat-api-1 python -m app.api.endpoints.events_v1_selftest
```

## 快速开始

```ts
import { createMovoClient } from "@movo/sdk"; // 本仓库内可直接 import "../sdk/dist/index.js"

const movo = createMovoClient({
  baseUrl: "http://localhost:3000",        // 也可以传 http://localhost:3000/askai-api
  token: process.env.MOVO_TOKEN!,          // 用户态 token（不带 "Bearer " 前缀）
  agentKey: "contract-review",             // 默认业务 Agent
  toolAuth: { crm: { headers: { "X-Api-Key": "..." } } }, // 可选：默认 per-turn 工具凭证
});

const info = await movo.getBusinessAgent(); // 或 getBusinessAgent("procurement")
console.log(info.name, info.themeId, info.entry, info.cards);

const result = await movo.chat({
  messages: [{ role: "user", content: "帮我看看这份合同的违约责任条款" }],
  onEvent: (event) => {
    if (event.type === "message.delta") process.stdout.write(event.text);
    if (event.type === "tool.call") console.log("\n[tool]", event.status, event.displayName);
  },
});
console.log("\n", result.text, result.status, result.conversationId);

// 继续同一会话（conversationId 透传给服务端）：
await movo.chat({
  conversationId: result.conversationId,
  messages: [{ role: "user", content: "把风险点整理成三条" }],
});
```

纯 JavaScript（Node ESM）用法相同：`import { createMovoClient } from "./sdk/dist/index.js"`。

## 后端 HTTP 契约

### `POST /askai-api/api/v1/chat/stream`

请求头：`Authorization: Bearer <token>`、`Content-Type: application/json`、`Accept: application/x-ndjson`。

请求体（JSON）：

| 字段 | 说明 |
| --- | --- |
| `messages` | 必填，与 v3 相同：`{role, content, images?, documents?, knowledge_references?}`；最后一条 `user` 消息为本次输入 |
| `agentKey?` | 业务 Agent key；缺省走普通助手（与 v3 一致）；不存在/未发布 → 流内 `run.failed`（`business_agent_not_found`） |
| `conversationId?` | 继续已有会话；映射到 v3 的 `outputSpec.session_id`（同时存在时以 `conversationId` 为准，并移除 `outputSpec.task_id`） |
| `toolAuth?` | per-turn 透传工具凭证（同 v3） |
| `knowledgeQaEnabled?` / `knowledgeBaseIds?` / `modelId?` / `model?` / `reasoningLevel?` / `outputSpec?` / `timezone?` | 同 v3 `ChatRequest`，原样复用 |

响应：`200 OK`，`Content-Type: application/x-ndjson`，每行一个 v1 事件 JSON（UTF-8，`ensure_ascii=False`）。
**空行是心跳**（上游每 10 秒一次的空行原样转发，保持长工具调用不断链），客户端应跳过。响应头带
`X-Event-Protocol: 1`、`X-Conversation-Id`、`X-Session-Id`、`X-Message-Id`、`X-User-Message-Id`、
`X-Chat-Heartbeat-Seconds`。

错误语义：

- `401`（缺失/无效 token）与 `422`（请求体结构校验失败）是普通 HTTP JSON 错误，不是事件流；
- 通过鉴权之后的任何失败（`400` 参数、`402` 配额、`403` 权限、`404` Agent/会话不存在、`409` 会话正忙、
  `503` 运行时不可用，以及未预期的内部错误）都返回 **HTTP 200 + 单行 `run.failed` 事件**，随后结束流：

```json
{"v":1,"seq":1,"ts":1798185311073,"type":"run.failed","reason":"business_agent_not_found","error":{"code":"business_agent_not_found","message":"业务 Agent 不存在、已停用或尚未发布","status":404}}
```

`reason` 取错误码；`error` 为 `{code, message, status, ...}`（如 `retryable`、`session_id` 会保留）。

### `GET /askai-api/api/business-agents/{key}`

用户态（Bearer token）、只读；仅返回**当前已发布且 active**的版本快照：

```json
{
  "key": "contract-review",
  "name": "合同审查助手",
  "description": "只做合同条款审查与风险提示",
  "icon": "",
  "themeId": "",
  "entry": {"welcome": "把合同条款发给我，我来审查风险。", "suggestions": ["帮我看看这份合同的违约责任条款"]},
  "cards": [{"type": "risk-list", "title": "风险清单"}],
  "status": "active"
}
```

- 不存在 / 草稿 / 已停用 / 从未发布 → `404 {"detail":{"code":"business_agent_not_found","message":"业务 Agent 不存在、已停用或尚未发布"}}`；
- 无 token → `401`；
- 只暴露上述 8 个公开字段；`instructions`、模型、工具白名单、知识范围等留在服务端。
- 这里的 `cards` 是后台为业务 Agent 配置的卡片清单（`type`/`title` 等），与对话里 ```` ```movo-card ```` 围栏的
  消息卡片 envelope（`cardType`）不是同一层概念。

## 归一化事件 v1

每个事件都带四个公共字段：`v`（恒为 `1`）、`seq`（单条流内从 1 开始、每输出一个事件 +1）、`ts`（epoch 毫秒，
取自源 v3 事件，缺失时取当前时间）、`type`。

| `type` | 附加字段 | 说明 |
| --- | --- | --- |
| `message.delta` | `text` | 当前助手消息的增量文本 |
| `message.done` | `text` | 刚闭合的助手消息的**权威完整文本** |
| `tool.call` | `callId`, `name`, `displayName`, `status`, `input`, `output?`, `ok?`, `error?` | `status` 为 `started` 或 `completed`；`input` 为工具参数；成功时 `output` 为结果摘要、`ok:true`；失败时 `status` 仍为 `completed`、`ok:false`、`output` 为错误消息、`error:{code,message}` |
| `artifact.created` | `artifact` | 工具产物（文件/图片/文档等元数据，原样透传 v3 的 artifact 对象） |
| `approval.required` | 源 payload 字段平铺 | 前向兼容；当前 v3 投影不会发出（见下） |
| `question.asked` | 源 payload 字段平铺 | 前向兼容；当前 v3 投影不会发出（见下） |
| `run.completed` | `reason` | 正常结束 |
| `run.cancelled` | `reason` | 被取消 |
| `run.failed` | `reason`, `error:{code,message,retryable?,status?}` | 运行失败或请求级错误 |

示例（真实服务输出）：

```json
{"v":1,"seq":1,"ts":1798185310195,"type":"message.delta","text":"审查"}
{"v":1,"seq":46,"ts":1798185311003,"type":"message.done","text":"审查结论：……"}
{"v":1,"seq":47,"ts":1798185311005,"type":"run.completed","reason":"completed"}
```

### v3 → v1 精确映射

源事件是 `app/dsh_runtime/events/projection.py` 的 `KernelEventProjector` 投影结果
（`{v:3,type,item_kind?,item_id?,payload,ts,...}`）。实现见 `V1EventNormalizer`：

| v3 事件（`item_kind`） | v1 输出 |
| --- | --- |
| `run.started` | 不输出 |
| `item.delta`（`final_answer`，`payload.text` 非空） | `message.delta {text}`；同时累加到当前消息缓冲 |
| `item.completed`（`final_answer`） | `message.done {text: payload.text 或已累加文本}`；清空缓冲 |
| `item.completed`（`commentary`，`retract_provisional`） | `message.done {text}`：关闭被撤回的临时回答。**一条 v1 流可能包含多条助手消息**（工具调用前的说明 + 最终回答），每条以 `message.done` 闭合；`run.completed` 之前最后一个 `message.done.text` 即最终回答。SDK 的 `result.text` 按此规则计算：最后一个 `message.done.text`，若其后还有未闭合的增量则取增量拼接 |
| `item.started`（`tool`） | `tool.call {callId, name, displayName: payload.display_name, status:"started", input: payload.args}` |
| `item.completed`（`tool`） | `tool.call {..., status:"completed", input, output: payload.result_summary ?? null, ok: payload.ok}`；随后对 `payload.artifacts[]` 逐个输出 `artifact.created` |
| `item.failed`（`tool`） | `tool.call {..., status:"completed", ok:false, output: payload.error, error:{code: payload.code ?? "tool_failed", message}}`。`status:"completed"` 表示调用生命周期结束，成败看 `ok` |
| `item.completed`（`artifact`） | `artifact.created {artifact: payload}`；与工具结果里的 `payload.artifacts[]` 按 `object_path / url / id / filename / title` 去重（先到先发） |
| `approval.required` / `approval.requested` / `tool.approval.requested`，或 `item.started`/`item.updated`（`item_kind:"approval"`） | `approval.required`，payload 字段平铺（`v/seq/ts/type` 保留给信封，不被 payload 覆盖） |
| `question.asked` / `question.requested`，或 `item.started`/`item.updated`（`item_kind:"question"`） | `question.asked`，payload 字段平铺 |
| `run.completed` | `run.completed {reason: payload.reason 或 "completed"}` |
| `run.cancelled` | `run.cancelled {reason: payload.reason 或 "cancelled"}` |
| `run.failed` | `run.failed {reason: payload.reason 或 "error", error:{code: payload.code ?? "dsh_run_failed", message: payload.message ?? "DSH run failed", retryable?: payload.retryable}}` |
| `session.access.revoked`（无 `payload`，字段在顶层） | `run.failed {reason: event.reason ?? "participant_removed", error:{code:"session_access_revoked", message:"Session access was revoked"}}` |
| `item.failed`（`item_kind:"error"`，即非终态的 `model.request.failed`） | 不输出；若该次运行最终失败，由随后的 `run.failed` 表达 |
| `item.*`（`item_kind:"activity"`，如 compaction、skill.selected）及其它未知 v3 类型 | 不输出 |

流收尾规则：

- 第一个终态事件（`run.completed` / `run.cancelled` / `run.failed`）之后，后续 v3 事件全部忽略，**一条流最多一个终态事件**；
- 上游 v3 流没有给出终态就结束时，服务端补发
  `{"type":"run.failed","reason":"stream_interrupted","error":{"code":"stream_interrupted","message":"...","retryable":true}}`；
- 上游 NDJSON 行无法解析时输出 `run.failed`（`code:"upstream_protocol_error"`）并结束流。

关于 `approval.required` / `question.asked`：当前 v3 投影会丢弃 `tool.approval.requested/decided`
（审批由企业工具服务在服务端治理），提问则通过 `GET /api/dsh/conversations/{id}/questions` 轮询，二者都不在
v3 POST 流里出现。v1 的映射是前向兼容预留：一旦上游开始把这类事件放进流，就会按上表归一化。

## SDK API

### `createMovoClient(options)`

| 选项 | 类型 | 说明 |
| --- | --- | --- |
| `baseUrl` | `string` | MOVO 入口，如 `http://localhost:3000`；也接受已带 `/askai-api` 后缀的地址 |
| `token` | `string` | 用户态 Bearer token（不带 `Bearer `） |
| `agentKey?` | `string` | 默认业务 Agent；`chat()` / `getBusinessAgent()` 都可按次覆盖 |
| `toolAuth?` | `object` | 默认 per-turn 工具凭证 |
| `conversationId?` | `string` | 默认会话 id |
| `headers?` | `Record<string,string>` | 附加到每个请求的请求头 |
| `fetch?` | `typeof fetch` | 自定义 fetch（测试注入；默认全局 fetch） |

返回 `MovoClient`：`apiBase`（实际使用的 API 根地址）、`chat(input)`、`getBusinessAgent(key?, options?)`。

### `client.chat(input)`

入参：`messages`（必填非空）、`agentKey?`、`conversationId?`、`toolAuth?`、`knowledgeQaEnabled?`、
`knowledgeBaseIds?`、`modelId?`、`model?`、`reasoningLevel?`、`outputSpec?`、`timezone?`、`headers?`、
`signal?`（AbortSignal）、`onEvent?(event)`（可 async，逐个 await，严格按流顺序回调）。

返回 `ChatResult`：

| 字段 | 说明 |
| --- | --- |
| `events` | 收到的全部 v1 事件（与 `onEvent` 顺序一致） |
| `text` | 最终回答文本（最后一个 `message.done.text`；若流在消息中途结束则为该消息已累加的增量） |
| `status` | `"completed" \| "cancelled" \| "failed" \| "incomplete"`（`incomplete` = 流结束但没有任何终态事件） |
| `terminal?` | 终态事件本身（`run.completed` / `run.cancelled` / `run.failed`） |
| `conversationId?` / `messageId?` / `userMessageId?` | 来自响应头 `X-Conversation-Id` / `X-Message-Id` / `X-User-Message-Id` |

错误处理：

- 非 2xx（如 401 `invalid_token`、404 `business_agent_not_found`、422）→ 抛出 `MovoApiError`，带 `status`、`code`、`detail`；
- 流内 `run.failed` **不抛异常**：作为事件回调并按顺序进入 `result.events`，`result.status === "failed"`，`result.terminal.error` 给出错误；
- 流里出现非 JSON、非 v1 信封的行 → 抛出 `MovoProtocolError`；
- 参数/配置错误（空 token、空 `messages` 等）→ 在发请求前抛出 `MovoConfigError`；
- `onEvent` 抛错会取消读取并向上传播。

### `client.getBusinessAgent(key?, options?)`

`key` 缺省用客户端 `agentKey`；`options`: `{signal?, headers?}`。返回 `PublicBusinessAgent`
（`key,name,description,icon,themeId,entry,cards,status`）；非 2xx 抛 `MovoApiError`（404 时
`code === "business_agent_not_found"`）。

## 约定与遗留

- SDK 为纯 ESM（`"type":"module"`，Node ≥ 18），未提供 CJS 构建。
- `tool.call.output` 取 v3 的 `result_summary`（投影层已截断到 1000 字符）；完整结构化结果不在 v1 流里，产物以
  `artifact.created` 单独给出。
- v1 事件没有独立的 `card` 字段：`artifact.created.artifact` 原样透传，若其中携带 `card`，按 user-web 的
  `movo-card` 顶层 envelope（`{cardType, title?, subtitle?, note?, ...payload}`）解释；模型文本里的卡片仍由
  user-web 从 ```` ```movo-card ```` 围栏解析。
- 非终态的 v3 `item.failed`（`item_kind:"error"`）不会单独出现在 v1 流里（见映射表）。
- 审批/提问事件为前向兼容映射，当前真实流不会出现（见上）。
- 401/422 保持普通 HTTP 错误，不包成 `run.failed` 事件流。
