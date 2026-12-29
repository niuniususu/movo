# MOVO 开发规范

> 本文件每次会话自动注入。保持短：只放导航、硬约束与验证入口；细节放指针指向的文档。

## 项目是什么

MOVO 是构建在官方 DeepSeek Harness（DSH）内核之上的可私有化部署企业级智能体平台：DSH 负责智能体如何运行，MOVO 负责它如何进入企业生产环境（工作台、知识、身份权限、治理与交付）。仓库含 Vue 3 用户工作台与管理后台、Electron 桌面端、FastAPI chat-api / admin-api / document-parser、Node.js DSH Runtime Host 与 Docker 部署。

## 接手先读

1. `docs/README.md` — 文档地图与权威性标注
2. `docs/architecture.md` — 架构、四条关键链路、模块地图、验证命令
3. `GLOSSARY.md` — 领域用语（业务 Agent、业务包、标准块、产物、工具目录…）
4. 按任务读模块文档：`services/chat-api/README.md`、`services/admin-api/AGENTS.md`、`services/document-parser/AGENTS.md`、`apps/user-web/README.md`、`apps/user-web/src/blocks/README.md`、`apps/desktop-electron/README.md`

## 硬约束

- **DSH 边界**：不修改 DSH 源码或 `services/chat-api/dsh/`（含 Runtime Host 包装、presets、测试、已安装包）。MOVO 行为改在 `services/chat-api/app/`，只用受支持的 DSH API；确需 DSH 能力缺口时先记录并评审。详见 `services/chat-api/README.md`。
- **业务 Agent 是数据**：业务包由 admin-api 编译发布为版本快照，运行时由 chat-api 编译为 DSH Runtime Profile；不是 DSH preset 文件，也不是运行中的进程。
- **UI 主干**：DSH execution 事件 + `state.artifacts` + Markdown + 底部 `ArtifactList` 是交付物主干；业务块只做交互/进度/门禁，不重复表示文件。见 `docs/adr/0001-unified-conversation-ui-cards.md`。
- **代码语言**：标识符、注释、日志、测试名用英文；用户可见文案放本地化目录并保留中文翻译与测试夹具。
- **模块边界**：不要扩张巨型文件；改大文件时把受影响职责抽到聚焦模块。见各子项目 README / AGENTS。
- **测试**：只测对外行为；改完跑相关验证（命令见 `docs/architecture.md`）。

## 验证入口

- 用户工作台：`cd apps/user-web && npm run typecheck`；单测按名跑 `npm run test:<name>`（无统一 `npm test`）
- 管理后台：`cd apps/admin-web && npm run build`
- Runtime Host：`cd services/chat-api/dsh/runtime-host && npm test`
- 后端：`cd services/chat-api && pytest tests/test_xxx.py`；`cd services/admin-api && pytest tests/test_xxx.py`
- 已知：`scripts/check_open_source_hygiene.py` 会把本业务分支跟踪的 `docs/` 报为 blocked（既有状态），细节见 `docs/architecture.md` 的「已知坑」。

## 当前工作

- 分支：`feat/business-agents`
- 本工作区本地规格：`.scratch/conversation-artifact-foundation/spec.md`（OPEN，未收口项见其末尾）；仓库正式工单在 GitHub Issues `niuniususu/movo`。

## Agent skills

### Issue tracker

GitHub Issues in `niuniususu/movo`; use the `gh` CLI for all operations. See `docs/agents/issue-tracker.md`.

### Triage labels

Default five-role vocabulary: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

single-context: one shared root `GLOSSARY.md` and architecture decisions in `docs/adr/`. See `docs/agents/domain.md`.
