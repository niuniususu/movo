# ADR-0002：MOVO 构建在官方 DSH 内核之上，产品层自建

- 状态：已接受（既有事实，2026-12-29 补记）
- 相关：[architecture.md](../architecture.md)、[ADR-0001](0001-unified-conversation-ui-cards.md)

## 背景

MOVO 要在 DeepSeek Harness（DSH）的 Agent 能力之上提供可私有化部署的企业产品：工作台、知识、身份权限、治理、交付物与业务 Agent 配置。需要明确两层的边界：哪些能力沿用 DSH，哪些由 MOVO 自己实现，避免把产品层能力做进内核或反过来重造运行时。

## 决定

1. **内核用官方包，不 fork、不打补丁。** `services/chat-api/dsh/runtime-host/` 锁定官方 `@deepseek-ai/dsh 0.3.0-rc.2`（Cordis 4.2.0），启动时强校验版本；`services/chat-api/README.md` 规定不改 DSH 源码或 `services/chat-api/dsh/` 下的包装、presets、测试与已安装包。集成逻辑只放在 `services/chat-api/app/` 并通过受支持的 DSH API 接入。
2. **Agent 运行沿用 DSH。** Agent Loop、Tool Registry、System Prompt 组装、Compaction、Session 与声明式 Agent Preset 由 DSH 负责；MOVO 通过 Runtime Profile、preset 插件行、`systemPrompt.section`、`ctx.tools.register`、模型适配器、Skill/Plugin 提供者接入。
3. **业务 Agent 是 MOVO 的数据。** 业务包经 admin-api 编译发布为不可变版本快照，每轮由 chat-api 编译成 `RuntimeProfileSnapshot` → `modelProfile` 交给 Runtime Host；它不是 DSH 的 preset 文件。
4. **企业工具与模型走 MOVO 网关。** 企业工具经 `AskaiToolBridge` 注册、执行路由到 MOVO Tool Gateway；模型经 `askai-model-gateway` 适配器路由到 MOVO Model Gateway。面向业务模型的 preset 禁用 `tool-cordis`、`tool-plugin-manager` 等宿主探查工具。
5. **前端与对话 UI 由 MOVO 自建。** user-web 是自研 Vue 3，只沿用 DSH 会话事件语义，不使用 DSH 的 React 客户端与 slots；标准块协议（`ui_block` / `movo_ui_blocks`）、`MovoCardShell` 与自定义组件 iframe 桥均为 MOVO 产品层能力。

## 后果

- 正面：能跟随官方 DSH 升级获得内核能力；企业治理、工具与 UI 形态不受上游框架约束；故障边界清晰（DSH 运行时问题 vs MOVO 产品层问题）。
- 成本：需要维护一层兼容适配（`official-host/`、事件投影、preset 隔离、模型/工具网关）；升级 DSH 版本要跑兼容回归；两套前端技术栈（DSH 客户端插件 vs MOVO Vue）不能直接复用 UI 组件。
- 约束：如果需求看起来需要改 DSH 源码，先记录缺失的 API 或能力并评审边界，不直接 patch；业务 Agent 的挂载问题优先检查 Runtime Profile 编译与 Runtime Host 的 overlay/preset，而不是找 DSH preset 文件。
