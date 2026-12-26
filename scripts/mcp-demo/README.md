# MCP 工具接入 Demo（T-0110c · GitHub #39）

这套脚本用来验证并演示 MOVO **工具中心 MCP 直连**通路：

```
业务 Agent allowlist(toolAllowlist)
        │  askai_mcp_<safe label>_<sha256 前 10 位>  （编译名）
        ▼
chat-api ModelProfileCompiler ──▶ runtime-host tool bridge ──▶ 网关
        │
        ▼
工具中心外部工具（type=mcp，status=active）
   config: endpoint=http://host.docker.internal:17899/mcp
           enabledToolNames=[add_numbers, now_time]
           headers / authType / authToken / apiKeyHeader / timeoutSeconds
        │  POST /mcp（MCP Streamable HTTP，JSON-RPC 2.0）
        ▼
本目录的 server.py（Python 3 标准库，默认 0.0.0.0:17899）
   tools: add_numbers{a,b} → structuredContent.result=42
          now_time{}       → structuredContent.time=ISO +08:00
```

**现状结论（2026-12-27 实测）**：工具中心 `type=mcp` 直连**已有支持且可用**——discover、启用、目录编译、Agent 绑定、Profile 编译、运行时 `tools/call`、真实模型 E2E 全部跑通，无需平台代码改动。**DSH 插件自带的 `mcpServers` 目前没有消费者，不会自动透传**，见文末「与插件 mcpServers 的关系」。

## 文件

| 文件 | 作用 |
| --- | --- |
| `server.py` | 最小 MCP Streamable HTTP 服务（无第三方依赖）：`POST /mcp`，JSON-RPC `initialize` / `notifications/initialized` / `tools/list` / `tools/call`；`GET /mcp` 返回 405；`DELETE /mcp` 204。工具 `add_numbers`、`now_time` 都带 `inputSchema`、`outputSchema` 和 `readOnlyHint`。 |
| `start.ps1` / `stop.ps1` | 后台启动/停止演示服务；pid、日志写在 `.runtime/`（已 gitignore）。 |
| `selftest.mjs` | 不依赖 MOVO 的原始 MCP 协议自检（Node 18+ 自带 fetch）：握手、列工具、调用、坏参数、未知工具、GET 405。 |
| `setup.mjs` | 走真实 Admin API：登录 → 创建/复用 `mcp_demo` 工具 → discover → 验证「未选工具不能激活」→ 启用并激活 → `test` 真调 → 校验 catalog 编译名 → 创建/更新业务 Agent `mcp-demo` 并 publish → 读回。幂等可重跑。 |

证据在 `D:\movo-poc\poc\t110-evidence\`（不入仓库）。

## 1. 启动演示服务

```powershell
# 在 D:\movo-poc\movo 下；Python 路径按本机实际
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/mcp-demo/start.ps1 `
  -Python C:\Users\28680\AppData\Local\Programs\Python\Python312\python.exe

Invoke-RestMethod http://127.0.0.1:17899/health
# → { status: ok, server: movo-mcp-demo, transport: streamable-http, tools: [add_numbers, now_time] }

powershell -NoProfile -ExecutionPolicy Bypass -File scripts/mcp-demo/stop.ps1
```

- 默认监听 `0.0.0.0:17899`。`chat-api` 容器通过 `http://host.docker.internal:17899/mcp` 访问（Docker Desktop，已验证容器内可达）。
- 可选鉴权：`start.ps1 -Key <secret>`（或环境变量 `MOVO_MCP_DEMO_KEY`）后，`/mcp` 要求 `X-Demo-Key: <secret>`；`setup.mjs --demo-key <secret>` 会用 `authType=api_key + apiKeyHeader=X-Demo-Key + authToken` 注册。默认不鉴权，**仅限本机演示**。
- 观测：`GET /__demo/stats` 返回按方法的请求计数、最近 `toolCalls`（工具、参数、`structuredContent`）、收到过的 `X-MOVO-Main-ID` / `X-MOVO-User-ID`；`POST /__demo/reset` 清空。只记录选定的非敏感请求头（`authorization` 仅记 `present`），不记录 token 值。

### 原始协议自检

```powershell
node scripts/mcp-demo/selftest.mjs --endpoint http://127.0.0.1:17899/mcp --out D:\movo-poc\poc\t110-evidence\mcp-raw-selftest.json
```

## 2. 注册、发现、启用、绑定（真实 Admin API）

需要一个 credentials JSON（`baseUrl`、`adminUsername/adminPassword`、`employeeUsername/employeePassword`）或现成 token。**credentials/token 不进仓库。**

```powershell
node scripts/mcp-demo/setup.mjs `
  --credentials D:\movo-poc\poc\credentials.json `
  --tokens-out D:\movo-poc\poc\t110-selftest\tokens.local.json `
  --out D:\movo-poc\poc\t110-evidence\mcp-setup-result.json
```

可选参数：`--base http://localhost:3000`、`--endpoint ...`、`--tool-name mcp_demo`、`--display-name ...`、`--business-group 数据与计算`、`--agent-key mcp-demo`、`--agent-name ...`、`--demo-key <secret>`、`--skip-agent`；或 `--admin-token/--user-token/--main-id` 免登录。`--out` 不写任何 token。

`setup.mjs` 依次做的事（也就是手工接一个 MCP 服务的步骤）：

1. **创建工具**：`POST {BASE}/admin-api/api/tools`
   ```json
   {
     "name": "mcp_demo", "displayName": "MCP 数据计算 Demo",
     "type": "mcp", "status": "disabled", "businessGroup": "数据与计算",
     "tags": ["mcp", "demo", "计算", "时间"],
     "config": { "endpoint": "http://host.docker.internal:17899/mcp", "headers": {}, "authType": "none", "timeoutSeconds": 20 }
   }
   ```
   创建时强制 `status=disabled`；创建的 MCP 工具初始没有 `discoveredTools`。
2. **发现**：`POST {BASE}/admin-api/api/tools/{id}/discover` → 服务端 `tools/list`，把 `[{name, description, inputSchema, outputSchema, annotations}]` 写入 `config` 同级的 `discoveredTools`。**发现不会自动启用任何工具**。
3. **激活守卫**：MCP 工具 `status=active` 时要求 `config.enabledToolNames` 非空，否则 `400 "Please select at least one MCP tool for the Agent."`。
4. **启用并激活**：`PATCH {BASE}/admin-api/api/tools/{id}`
   ```json
   { "status": "active", "config": { "...原 config": "", "enabledToolNames": ["add_numbers", "now_time"] } }
   ```
   `PATCH` 的 `config` 整体替换，记得带上 endpoint/headers 等原字段。只有 `enabledToolNames` 里的已发现工具会进入目录与 Agent Profile。
5. **测试**：`POST {BASE}/admin-api/api/tools/{id}/test`，body `{ "input": { "toolName": "add_numbers", "arguments": { "a": 17, "b": 25 } } }` → `{ success: true, status: "passed", responseSummary: "17 + 25 = 42", raw: <CallToolResult> }`，`raw.structuredContent.result === 42`。这是 chat-api 真发起的 `tools/call`（同一套 MCP 客户端）。
6. **目录**：`GET {BASE}/admin-api/api/tools/catalog`，业务项 `key = "tool:<id>"`，含 `businessGroup/category`、`compiledNames`、`allowlistName`（仅一个编译名时非 null）、`enabled`。测试 Agent 的分组是「数据与计算」。
7. **编译名**：`askai_mcp_` + `safe(label)`（非字母数字下划线→`_`、去首尾下划线、转小写、空→`tool`，截 80）+ `_` + `sha256("mcp:<toolId>:<nativeName>")[:10]`。本 Demo：`add_numbers → askai_mcp_add_numbers_b6986a6b74`，`now_time → askai_mcp_now_time_41e789e172`。以 catalog 返回值为准。
8. **绑定 Agent**：`PATCH {BASE}/admin-api/api/business-agents/{id}`（或 `POST` 新建）把编译名写进 `toolAllowlist`，然后 `POST .../publish`。非空 `toolAllowlist` 会**只**放出这些名字，所以测试 Agent 只带基础工具或只带这两个 MCP 工具。`toolApproval` 为空时这些 `readOnlyHint` 工具不会弹审批。
9. **读回**：Admin `GET /business-agents/{id}` 与员工侧公开 `GET /askai-api/api/business-agents/mcp-demo` 均应 `status=active`、`publishedVersion >= 1`。

### 手工最小 PowerShell 片段（新增 MCP 工具）

```powershell
$H = @{ Authorization = "Bearer $adminToken" }   # 来自 /admin-api/api/auth/login
$t = Invoke-RestMethod -Method Post "http://localhost:3000/admin-api/api/tools" -Headers $H -ContentType 'application/json' -Body (@{
  name='mcp_demo'; displayName='MCP 数据计算 Demo'; type='mcp'; status='disabled'; businessGroup='数据与计算'
  config=@{ endpoint='http://host.docker.internal:17899/mcp'; headers=@{}; authType='none'; timeoutSeconds=20 }
} | ConvertTo-Json -Depth 8)
$id = $t.id
Invoke-RestMethod -Method Post "http://localhost:3000/admin-api/api/tools/$id/discover" -Headers $H
$cfg = (Invoke-RestMethod "http://localhost:3000/admin-api/api/tools/$id" -Headers $H).config
$cfg.enabledToolNames = @('add_numbers','now_time')
Invoke-RestMethod -Method Patch "http://localhost:3000/admin-api/api/tools/$id" -Headers $H -ContentType 'application/json' -Body (@{ status='active'; config=$cfg } | ConvertTo-Json -Depth 8)
```

## 3. 接真实 MCP 服务时要准备什么

- **传输**：只支持 **Streamable HTTP**（MCP 2025-06-18）。`config.endpoint`（或旧字段 `config.url`）是 POST JSON-RPC 的 URL；响应既可以是 `application/json` 也可以 `text/event-stream`；服务端可在 `initialize` 响应头返回 `Mcp-Session-Id`。客户端会发 `MCP-Protocol-Version`，支持 `tools/list` 的 `nextCursor` 分页。**不支持 stdio、不支持旧版独立 SSE（`GET /sse` + 消息端点）**。
- **地址可达性**：`endpoint` 由 chat-api 容器发起请求，所以 URL 必须从容器里可达（宿主机服务用 `host.docker.internal`；Compose 网络内用服务名；公网地址需容器有出网/代理）。不要填 `localhost`。
- **认证**：`config.authType` 取 `none | bearer | api_key`。`bearer` + `authToken` → `Authorization: Bearer <token>`；`api_key` + `authToken` + `apiKeyHeader`（默认 `X-API-Key`）→ 该头。另外 `config.headers` 可放任意静态头（如厂商自定义 header）；`bearer` 会覆盖 `Authorization`。不支持 OAuth/动态换票/逐用户凭据。
- **超时**：`config.timeoutSeconds`（默认 20）；编译到 DSH 工具的 `timeout_ms = timeoutSeconds * 1000`。时长长的工具注意模型轮次总超时。
- **发现结果与严格输出校验**：`tools/list` 里的 `outputSchema` 会原样进入 Profile，`output_validation=strict`——运行时若返回 `structuredContent`，DSH 会**按 outputSchema 校验它**；没有 `structuredContent` 时校验整个 `CallToolResult`（`content` 数组等）。所以：要么别声明 `outputSchema`，要么保证 `structuredContent` 严格符合（`additionalProperties: false` 时不能多字段）。Demo 的 `outputSchema` 与返回值严格一致。
- **风险等级**：`annotations.readOnlyHint=true → read`；`destructiveHint=true → dangerous`；否则 `write`。这只决定等级，不自动等于审批。
- **审批**：按 Agent 的 `toolApproval` 策略决定是否需要审批（以及 DSH 的审批 UI）；`config.restricted=true` 时工具只对被 `toolAllowlist` 显式点名的 Agent 可见。对外部写操作建议：声明 `destructiveHint` / 设 `restricted` / 给 Agent 配 `toolApproval`。
- **只实现用到的部分**：MCP server 只需实现 `initialize`、`notifications/initialized`、`tools/list`、`tools/call`。Resources、Prompts、Sampling、Elicitation、OAuth 不在支持范围。
- **安全**：`config.authToken` 保存在工具配置里；Admin `GET /tools/{id}` 的 `_serialize` 会**原样返回整个 `config`**（含 token），所以不要把 admin 返回体直接贴进工单/截图/日志。演示服务无鉴权、绑定 `0.0.0.0:17899`，用完请 `stop.ps1`，不要暴露到公网。运行时 chat-api 会把可信身份头 `X-MOVO-Main-ID` / `X-MOVO-User-ID` 追加到最后（配置的 headers 不能伪造）；MCP 服务端可据此做审计，但不是认证凭据。发现/测试/调用都可能执行真实工具，`discover` 只允许只读 `tools/list`；别对生产 MCP 随便点 `test` 有副作用的工具。

## 4. 与插件 `mcpServers` 的关系（现状：未接通）

- DSH 插件上传/verify 后的可用性信息里，`availability.capabilities.mcpServers` 会被 `services/admin-api/app/api/routes/dsh_plugins.py` 投影出来，`services/chat-api/app/dsh_runtime/plugin_management/capability_projection.py` 会把它计入插件能力/`runtime_active` 判断；安装器只看能力是否存在。
- **没有任何消费者把它变成工具**：在 `services/chat-api/dsh/runtime-host/src` 里 grep `mcpServers` 无结果；插件装载、Profile 编译、工具网关都不会读取插件 manifest 的 `mcpServers`。因此带 `mcpServers` 的市场插件不会自动给 Agent 提供 MCP 工具。
- 当前可用路径是本文的「工具中心 MCP 直连」：不管 MCP 服务来自哪里，都要在工具中心建一条 `type=mcp` 的外部工具、discover、启用、把编译名绑进 Agent。
- **自动透传是后续平台改动**，不是本次范围。粗评工作量约 1–2 人日：插件安装/启用时解析 `mcpServers`（命令型/URL 型/认证字段）→ 为租户自动创建带插件来源标记的 `type=mcp` 工具（URL 型可直接映射；stdio 型还缺运行时）→ 自动 discover 并在插件停用时联动下架 → 解决多插件/手建工具的重名、密钥保存与变更更新、目录 UI 与 Agent allowlist 的自动同步。若只做「URL 型自动注册」也要改插件安装/升级/卸载钩子并加幂等键。`stdio` 插件型 MCP 还需另外设计进程托管，工作量更大。
- 市场插件候选（只读 npm registry 搜索，经本机代理 `HTTPS_PROXY=http://127.0.0.1:7890`）：搜到的是 **DSH 本体侧**的 MCP 插件——`@deepseek-ai/dsh-mcp-client`（MCP client bridge）、`@deepseek-ai/dsh-mcp-manager`、`@deepseek-ai/dsh-mcp-account`（OAuth 连接器账户）、`@deepseek-ai/dsh-mcp-resources`、`@deepseek-ai/dsh-client-ui-connectors`，以及社区 `dsh-mcp-connector`、`dsh-windows-mcp` 等；它们跑在 DSH 自己的 profile/plugin 体系里，不等同于 MOVO 插件 manifest 的 `mcpServers`。本次未逐一拆包确认哪些市场插件 manifest 真带 `mcpServers`，也没安装/改动任何插件；即便带上，MOVO 侧目前也无消费者。

## 5. 验证记录（本机，2026-12-27）

| 层级 | 证据 | 结果 |
| --- | --- | --- |
| 原始 MCP 协议（selftest） | `D:\movo-poc\poc\t110-evidence\mcp-raw-selftest.json` | 18 项全 PASS：initialize → notifications/initialized → tools/list（2 个）→ tools/call 17+25=42 → 坏参数/未知工具报错 → GET /mcp 405 |
| Admin API 注册/发现/激活/绑定（setup） | `D:\movo-poc\poc\t110-evidence\mcp-setup-result.json` | 23 项全 PASS；工具 id `329e684ec74542e9999bca033c668fb8`（active，2 个工具），Agent `mcp-demo`（pv1，allowlist = 2 个 askai_mcp_*） |
| Profile 编译 + 运行时调用（容器内 `t110-mcp-probe.py`） | `D:\movo-poc\poc\t110-evidence\mcp-profile-probe.json` | Profile 只含 2 个 `askai_mcp_*`；`output_validation=strict`、`risk_level=read`、`timeout_ms=20000`；`execute_runtime` 经会话池真调 `add_numbers` → 42；未启用工具被拒；`poolSessions=1` |
| 真实模型 E2E（embed + headless Chrome） | `D:\movo-poc\poc\t110-evidence\mcp-e2e-result.json`、`t110-mcp-02-add-answer.png`、`t110-mcp-03-time-answer.png`、`mcp-e2e-run.log` | 20/20 PASS。模型只看到 2 个 `askai_mcp_*` 工具；「请用 mcp 工具算 17+25」→ 调 `askai_mcp_add_numbers_b6986a6b74` `{a:17,b:25}`，工具事件 `ok=true`、结果 `{"result":42,...}`，回答「17 + 25 = 42」；再问「现在几点了？」→ 调 `askai_mcp_now_time_41e789e172` 并答出 2026-12-27 02:17 +08:00。MCP 服务端 stats 同步记录到 2 次 `tools/call`（参数、structuredContent 一致）且带 `X-MOVO-Main-ID`/`X-MOVO-User-ID` |

> 关于 MCP 握手：chat-api 有 `mcp_session_pool`。**冷会话**（E2E 首轮）服务端 stats 为 `initialize=1, notifications/initialized=1, tools/call=2`；**会话池复用**后（后续重跑）只看到 `tools/call`（请求带 `Mcp-Session-Id`，协议头 2025-06-18），脚本据此用 `mcpServerHandshakeOrSessionReuse` 判定。`tools/list` 只在 discover 时调用，运行期不再调用（发现结果已持久化进 Profile）。

复跑：

```powershell
node scripts/mcp-demo/selftest.mjs --out D:\movo-poc\poc\t110-evidence\mcp-raw-selftest.json
node scripts/mcp-demo/setup.mjs --credentials D:\movo-poc\poc\credentials.json --out D:\movo-poc\poc\t110-evidence\mcp-setup-result.json
# E2E（overlay-verify 下）：真实 Chrome + 真实模型 + 真实网关
node D:\movo-poc\overlay-verify\t110-mcp-e2e.mjs
```

> E2E 是 MCP 级验证脚本，不在仓库内；依赖本机 Chrome、`localhost:3000` 的 MOVO 栈、演示 MCP 服务和 `tokens.local.json`。

## 6. 改动范围与重建

本目录只有演示服务与脚本，**没有改任何平台代码**；运行中的 `movo-chat-api-1` 镜像里 `app/dsh_runtime/profile/tools.py`、`app/services/mcp_streamable_http.py` 与仓库 HEAD 的 SHA256 一致（已核对），所以**不需要 rebuild**。MCP 直连是已有能力，本次只是验证 + 补 Demo/文档。
