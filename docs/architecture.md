# MOVO 架构速览

> 接手第一份深读材料。读完应能回答：项目由什么组成、一轮对话怎么走、业务 Agent 怎么挂载、UI 怎么渲染、可用工具怎么看、改完怎么验证。
> 基线：`feat/business-agents`，2026-12-29 核对。架构或链路变化时同步更新本文件；长分析、历史轮次记录不要写进来，放 `docs/` 下单独文档并在 [docs/README.md](README.md) 登记。

## 一句话

MOVO 是构建在官方 DeepSeek Harness（DSH）内核之上的可私有化部署企业级智能体平台：**DSH 负责智能体如何运行**（Agent Loop、工具注册表、系统提示、压缩、会话），**MOVO 负责智能体如何进入企业生产环境**（业务 Agent、知识、身份权限、治理、工作台与交付）。

- 不是 DSH 的 fork：`services/chat-api/dsh/runtime-host/package.json` 锁定官方 `@deepseek-ai/dsh 0.3.0-rc.2`、`@deepseek-ai/cordis 4.2.0`；`src/official-host/installation.mjs` 的 `assertLockedDshVersion` 强校验；官方包不打补丁。
- 业务 Agent 不是 DSH preset 文件：它是 MOVO 的数据（业务包 → 发布快照），运行时编译为 DSH Runtime Profile。
- 前端不是 DSH 的 React 客户端插件：user-web 是自研 Vue 3，沿用 DSH 会话事件语义；业务块协议与 iframe 组件桥是 MOVO 自研。

更细的 DSH 对照与 7 张流程图见 [movo-vs-dsh-architecture-flow.html](movo-vs-dsh-architecture-flow.html)（单文件，浏览器打开）。

## 仓库地图

| 路径 | 技术栈 | 职责 |
| --- | --- | --- |
| `apps/user-web/` | Vue 3 + Vite + TS | 用户工作台：对话、知识、文件、内容生成、业务卡片渲染 |
| `apps/admin-web/` | Vue 3 + Vite + TS | 初始化向导与管理后台：组织、用户、模型、知识、Skill、工具、业务 Agent/业务包 |
| `apps/desktop-electron/` | Electron | MOVO Desktop：本地浏览器 Agent、Code Agent、终端、Git；连到 MOVO 服务 |
| `services/chat-api/` | Python FastAPI | 对话编排、Runtime Profile 编译、工具网关、知识/记忆、业务能力（`app/enterprise_capabilities/`）、业务包运行时（`app/business_pack_runtime/`）、标准块后端（`app/movo_ui/`） |
| `services/chat-api/dsh/runtime-host/` | Node.js ESM | DSH Runtime Host：承载官方 DSH 运行时、管理 runtime/session、向 chat-api 暴露 HTTP/NDJSON 接口 |
| `services/admin-api/` | Python FastAPI | 管理面 API：业务包编译/发布（`app/business_packs/`）、工具目录、插件/Skill 管理、租户治理等 |
| `services/document-parser/` | Python | 文档解析、预览、检索 API 与 Worker |
| `services/sandbox-manager/`、`services/sandbox-*` | Python / 容器 | 沙箱执行与出网控制 |
| `deploy/` | Docker Compose / 网关 | 初始化、统一网关配置、本地 overlay |
| `scripts/` | Python / Node | 开放源码检查、业务模板、演示 Agent、运维脚本 |
| `docs/` | Markdown | 架构、设计、协议、ADR、Agent 规范；入口见 [docs/README.md](README.md) |

## 部署拓扑

```mermaid
flowchart LR
    U[用户工作台 user-web] --> GW[统一网关 gateway]
    A[管理后台 admin-web] --> GW
    GW --> C[chat-api]
    GW --> M[admin-api]
    C --> H[dsh-runtime-host]
    C --> DP[document-api]
    M --> DP
    DP --> DW[document-worker]
    C --> DB[(MongoDB)]
    M --> DB
    C --> R[(Redis)]
    C --> W[(Weaviate / Neo4j)]
    D[MOVO Desktop] -. 连接部署好的 MOVO 服务 .-> GW
```

默认 Docker Compose 还包含 `bootstrap`、`deployment-observer`、`sandbox-manager` 等服务；完整清单以 `docker-compose.yml` 为准。浏览器 Agent 与 Code Agent 在 MOVO Desktop 中使用，Web 端不提供本地执行能力（见 `README.zh-CN.md`）。

## 关键链路

### 1. 一轮对话：从用户消息到流式 UI

```mermaid
sequenceDiagram
    participant U as user-web
    participant C as chat-api
    participant H as dsh-runtime-host
    participant D as DSH Runtime
    participant S as SSE /api/sessions/:id/live
    U->>C: POST /api/chat/completions
    C->>C: prepare_turn() 编译 Runtime Profile、取业务 Agent 快照
    C->>H: POST /v1/runtimes/:id/sessions/:sid/send
    H->>D: 投递用户消息，运行 Agent Loop
    D-->>H: session/event（文本、工具调用、artifact…）
    H-->>C: GET .../event-stream（NDJSON）
    C->>C: turn_runner / projection 投影为 ExecutionEventV3 并持久化
    C-->>S: 推送实时事件
    S-->>U: useSessionLiveStream
    U->>U: collectMessageCards → MovoCardShell → 渲染
```

- 入口：`services/chat-api/app/api/endpoints/dsh_chat.py` 的 `POST /api/chat/completions`。
- 编排：`dsh_runtime_application.require_chat().prepare_turn(...)`（`app/dsh_runtime/chat_service.py`）。
- 事件投影：`app/dsh_runtime/turn_runner.py`、`app/dsh_runtime/events/projection.py`；实时通道：`app/api/endpoints/session_live.py`。
- 前端：`src/composables/useSessionLiveStream.ts` → `src/blocks/collect.ts` 的 `collectMessageCards()` → `src/components/blocks/MovoCardShell.vue`。

### 2. 业务 Agent 挂载：业务包 → 发布快照 → Runtime Profile → DSH Preset

```mermaid
flowchart TD
    BP[业务包 business_packs<br/>阶段/门禁/领域规则/UI 能力] -->|admin-api 编译并发布| VER[不可变版本快照<br/>business_agent_versions]
    VER -->|每轮 prepare_turn<br/>按 agentKey 或自动路由| SNAP[RuntimeProfileSnapshot]
    SNAP -->|host_payload → modelProfile| RH[POST /v1/runtimes<br/>runtime-host]
    RH --> OV[dsh-base bundle + ASKAI overlay<br/>profile: askai-host]
    OV --> CRD[Cordis 启动官方 DSH Runtime]
    CRD --> SESS[POST /v1/runtimes/:id/sessions<br/>presetId: askai-enterprise]
    SESS --> LOOP[DSH Agent Loop]
    LOOP --> PROMPT[systemPrompt sections<br/>agent-identity / business-instructions]
    LOOP --> TOOLS[AskaiToolBridge / 原生工具 / 延迟插件工具 / PTC / 技能目录]
    LOOP --> MODEL[askai-model-gateway → MOVO Model Gateway]
```

- 业务 Agent 数据：`business_agents`（草稿）→ `business_agent_versions`（发布快照）；会话绑定 `business_agent_sessions`。管理端代码在 `services/admin-api/app/api/routes/business_agents.py`、`app/business_packs/`。
- 编译：`services/chat-api/app/dsh_runtime/profile/`（`RuntimeProfileSnapshot` → `modelProfile`）、`app/enterprise_capabilities/runtime/business_agent_adapter.py`。
- Runtime 启动：`services/chat-api/dsh/runtime-host/src/official-host/`（`overlay.mjs` 的 `askai-dsh-host-v2`、`managed-profile.mjs`、`preset-isolation.mjs`、`preset-module-resolution.mjs`）与 `src/kernel-runtime.mjs`、`src/runtime-manager.mjs`。
- `askai-enterprise` 是 DSH 声明式 preset（`@deepseek-ai/dsh-agent-preset`），只含平台受控工具：compaction、persona、`tool-web`（fetch 关闭）、`tool-skill`、`tool-ask-user`、`tool-present` 等；不含本地编码工具。Code 会话走 DSH 自带 `code` preset（回退 `standard`）。
- `preset-module-resolution.mjs` 显式禁用 `tool-cordis` 与 `tool-plugin-manager`，业务模型看不到宿主探查工具。
- 企业工具：`AskaiToolBridge`（`src/askai-tool-bridge-plugin.mjs`）用 `ctx.tools.register` 注册描述符，执行时 `POST /internal/dsh/tools/execute` 走 chat-api Tool Gateway（`app/api/endpoints/dsh_tool_gateway.py`）。
- 模型：`askai-model-gateway-plugin.mjs` 注册 `llm.registerAdapter(['askai-model-gateway'])`，代理到 MOVO Model Gateway。

### 3. UI 渲染：主干 + 业务块 + 自定义组件

```mermaid
flowchart LR
    subgraph 主干
        EV[DSH execution 事件] --> ART[state.artifacts<br/>产物注册表]
        EV --> MD[Markdown 正文]
        ART --> LIST[底部 ArtifactList 本轮产出]
        MD -->|artifactReferences 链接| PREV[右侧预览/下载]
    end
    subgraph 业务块
        T[模型调用 ui_block] --> BLK[(Mongo movo_ui_blocks)]
        T -->|工具结果 __movo_ui → payload.ui| COL[collectMessageCards]
        BLK -->|GET 块信封 / 非终态每 1.5s 轮询| CB[ChatBlocks.vue]
        COL --> CB
        CB --> BR[BlockRenderer.vue → 家族 Vue 组件]
        BR -->|交互提交 POST /actions| SUB[response 写回块 state=submitted<br/>服务端注入下一轮用户消息 块提交 JSON]
    end
    subgraph 自定义组件
        P[业务 Agent pages/HTML] --> IF[ComponentBody.vue<br/>opaque-origin iframe]
        IF -->|postMessage movo:component-action| HOST[宿主校验后转 actionKey+values]
    end
    EV --> COL
    CB --> SHELL[MovoCardShell]
    LIST --> SHELL
    MD --> SHELL
```

- 标准块协议权威文档：[apps/user-web/src/blocks/README.md](../apps/user-web/src/blocks/README.md)（v1.0 基础 + v1.1–v1.4 增补）；后端规范 `services/chat-api/app/movo_ui/blocks.py`；前端类型/注册表 `apps/user-web/src/blocks/types.ts`、`specs.ts`。
- 采集：`apps/user-web/src/blocks/collect.ts` 的 `collectMessageCards()` 一次遍历产出 `MessageCard` 联合（`block` / `a2ui` / `component` / `interaction` / `artifact`），统一顺序、去重与「什么算已完成指令」。
- 壳：`MovoCardShell.vue`；块宿主：`ChatBlocks.vue`；类型派发：`BlockRenderer.vue`。
- 提交：`POST /api/movo-ui/blocks/{id}/actions` → 服务端记录 `response`、`state='submitted'`、`seq+1`，前端按 `followUpPrompt` 继续对话，并在下一条用户消息末尾附加 `[块提交] {...}` 机器可读上下文。
- 目标模型（文件归 artifact 主干，业务块只做交互/进度）：[conversation-ui-foundation-alignment.md](conversation-ui-foundation-alignment.md)、[conversation-ui-unification.md](conversation-ui-unification.md)；已接受决策见 [ADR-0001](adr/0001-unified-conversation-ui-cards.md)。

### 4. 可用工具：四个视角

```mermaid
flowchart TD
    SRC[工具来源<br/>原生 preset 工具行 / AskaiToolBridge 企业工具 / 延迟插件工具 / PTC bindings / 技能目录] --> REG[DSH ctx.tools 注册表]
    REG --> ASM[systemPrompt.assemble]
    ASM --> LLM[发给模型的 tools 定义]
    REG --> DESC[GET /v1/runtimes/:id/sessions/:sid<br/>modelTools / capabilityTools]
    SESS2[GET .../plugin-capabilities] --> CAP[技能 / 命令 / 模型提供者 / 客户端模块等]
    CTRL[(tool_controls 开关)] --> COMPILE[下一次 Runtime Profile 编译生效]
    PLUG[(dsh_plugin_installations)] --> CAT[管理台 GET /api/tools/catalog]
    EXT[(external_tools HTTP/MCP)] --> CAT
    BASE[平台内建工具元数据<br/>enterprise_capabilities/runtime/catalog.py] --> CAT
    CAT --> ADMIN[admin-web 工具目录]
    CHAT[tool-trace 折叠块] --> UI[用户看到工具名/耗时/摘要]
```

- **模型实际看到的**：DSH `systemPrompt.assemble` 汇总 tool providers 的 schemas 进 LLM 请求 `tools[]`；来源见上图。`modelTools` = 本轮模型可见工具；`capabilityTools` 更宽（含 PTC 可调用能力），在 `kernel-runtime.mjs` 的 `describeLiveSession` 暴露。
- **运行态查询**：`GET /v1/runtimes/:id/sessions/:sid`（`modelTools` / `capabilityTools`）、`GET .../plugin-capabilities`（技能、命令、模型提供者、客户端模块等）；`GET .../plugin-tool-contracts` 只在插件安装校验 runtime（`isolationKey` 前缀 `plugin-install-validation:`）返回契约清单。
- **管理台**：`GET /api/tools/catalog`（`services/admin-api/app/services/tool_catalog.py`）聚合四来源：平台内建元数据、`tool_controls` 开关、`dsh_plugin_installations` 插件工具（只读）、`external_tools` 业务 HTTP/MCP 工具。`PATCH /api/tools/catalog/:key {enabled}` 开关在下一次 chat-api profile 编译生效；已编译的轮次保持启动时工具集。
- **聊天里**：`tool-trace` 折叠块显示工具名、耗时、摘要。
- 注意：业务模型看不到 `cordis_inspect`（`tool-cordis` 被禁用）。

## 关键目录（按改动频率）

- 改对话/运行时：`services/chat-api/app/dsh_runtime/`、`services/chat-api/app/enterprise_capabilities/runtime/`、`services/chat-api/app/business_pack_runtime/`、`services/chat-api/app/movo_ui/`。
- 改业务 Agent 定义/发布：`services/admin-api/app/business_packs/`（`packs/*.json`、`compiler.py`、`base_agents.py`、`ui_capabilities.py`、`requires.py`）。
- 改 Runtime Host（只读参考，先读 DSH 边界）：`services/chat-api/dsh/runtime-host/src/`。
- 改前端对话 UI：`apps/user-web/src/components/chat/`、`apps/user-web/src/components/blocks/`、`apps/user-web/src/blocks/`、`apps/user-web/src/features/execution-v3/`。
- 改管理台：`apps/admin-web/src/`；管理 API：`services/admin-api/app/api/routes/`、`services/admin-api/app/services/`。

## 验证与本地开发

> 依赖安装方式、环境变量与完整命令以 `CONTRIBUTING.md`、`docker-compose.yml`、`dev.sh`、`dev_dsh.sh` 和各子项目 `package.json` 为准；下面是常用入口。

| 范围 | 命令 | 说明 |
| --- | --- | --- |
| 用户工作台类型检查 | `cd apps/user-web && npm run typecheck` | `vue-tsc --noEmit` |
| 用户工作台单测 | `cd apps/user-web && npm run test:<name>` | 没有统一 `npm test`；脚本用 esbuild 打包 `tests/*.test.ts` 后 node 运行，名称见 `package.json` scripts（如 `test:execution-v3`、`test:tool-trace`） |
| 用户工作台构建 | `cd apps/user-web && npm run build` | Vite 构建 |
| 管理后台构建/类型检查 | `cd apps/admin-web && npm run build` / `npm run typecheck` | `vue-tsc --noEmit && vite build` |
| Runtime Host 测试 | `cd services/chat-api/dsh/runtime-host && npm test` | `node --test tests/*.test.mjs`（Node ≥24.22 左右；见 `dev_dsh.sh`） |
| chat-api 测试 | `cd services/chat-api && pytest tests/test_xxx.py` | 共约 430 个 `test_*.py`；先按目标文件跑，再跑相关套件 |
| admin-api 测试 | `cd services/admin-api && pytest tests/test_xxx.py` | 约 84 个 `test_*.py` |
| 开放源码卫生检查 | `python scripts/check_open_source_hygiene.py` | 见下方「已知坑」 |
| 本地联调 | `./dev.sh`、`./dev_dsh.sh` | bash 脚本（macOS/Linux）；端口与依赖见脚本顶部 |

**已知坑**

- **DSH 边界**：`services/chat-api/README.md` 明确禁止修改 DSH 源码与 `services/chat-api/dsh/`（含 Runtime Host 包装、presets、测试、已安装包）；MOVO 行为改在 `services/chat-api/app/`，用受支持 DSH API。确需 DSH 能力缺口时先记录并评审。
- **docs 被 `.gitignore` 默认忽略**：`/docs/*` 全忽略，只有白名单文件（`docs/agents/`、`docs/adr/` 与 `.gitignore` 中显式 `!` 的条目）能被 Git 跟踪。新增文档要么放白名单并登记到 [docs/README.md](README.md)，要么放代码旁 README。
- **开源卫生检查与 docs 冲突**：`scripts/check_open_source_hygiene.py` 的 `BLOCKED_PREFIXES` 含 `docs/`，本业务分支跟踪了 `docs/agents/`、`docs/adr/`、本文件等，所以该检查会报 `blocked non-community source: docs/...`（既有状态）。公开合入/发布前需要把设计文档迁出发布集或调整策略。
- **DSH 版本双轨**：仓库锁定 `0.3.0-rc.2`；开发者本机可能装了更新的 DSH Desktop。对照行为时先确认版本。
- **业务块协议有旧副本**：`docs/business-agent-block-protocol.md` 是指针；现行协议以 `apps/user-web/src/blocks/README.md` 为准。
- **历史分析文档 ≠ 现状**：`docs/conversation-ui-unification.md` 是滚动设计与实施日志（含多轮已落地/未落地项），判断现状请读 [ADR-0001](adr/0001-unified-conversation-ui-cards.md) 与最新代码；未完成项见 [conversation-ui-unification-todo.md](conversation-ui-unification-todo.md) 与本地 `.scratch/` 工单。

## 当前活跃工作（2026-12-29）

- 业务分支：`feat/business-agents`。
- 本工作区本地规格：`.scratch/conversation-artifact-foundation/spec.md`（本地 Markdown 工单，不随仓库分发）。该规格的「收口核对」标记为 **OPEN**：功能主体与单测已落地，仍缺真实路书会话 E2E、live 行为自动化、业务包旧块引用清理等，详见 spec 末尾。接手前先读该文件与 `issues/` 下的 4 张实施票，再对照最新 `git log` 确认哪些已补。
- 产品层迭代记录：`docs/conversation-ui-unification.md` 最新章节与 `docs/conversation-ui-unification-todo.md` 末尾轮次。

## 相关文档

- [docs/README.md](README.md)：文档地图与权威性标注
- [GLOSSARY.md](../GLOSSARY.md)：领域用语
- [docs/agents/domain.md](agents/domain.md)：领域文档消费规则（Matt Pocock skills 约定）
- [docs/agents/issue-tracker.md](agents/issue-tracker.md)：GitHub Issues 约定
- [CONTRIBUTING.md](../CONTRIBUTING.md)、[services/chat-api/README.md](../services/chat-api/README.md)、[services/admin-api/AGENTS.md](../services/admin-api/AGENTS.md)、[apps/user-web/README.md](../apps/user-web/README.md)、[apps/user-web/src/blocks/README.md](../apps/user-web/src/blocks/README.md)
