# MOVO 文档地图

> 接手先读这一页。它说明每份文档是什么、是否权威、什么时候读，避免把历史分析当成现状。
> 约定：短入口 + 指针；权威摘要集中在 [architecture.md](architecture.md)、[GLOSSARY.md](../GLOSSARY.md) 与 `docs/adr/`；长分析与轮次记录只作背景，不改写成现状。

## 接手顺序

1. [AGENTS.md](../AGENTS.md) — 项目规范与硬约束（每次会话自动注入）
2. [architecture.md](architecture.md) — 系统架构、四条关键链路、模块地图、验证命令
3. [GLOSSARY.md](../GLOSSARY.md) — 领域用语（业务 Agent、业务包、标准块、产物、工具目录…）
4. 按任务读下方对应的模块文档 / 协议 / ADR
5. 要动代码前：读 [CONTRIBUTING.md](../CONTRIBUTING.md) 与对应子项目的 README / AGENTS

## 文档清单与权威性

| 文档 | 内容 | 状态 / 权威性 | 什么时候读 |
| --- | --- | --- | --- |
| [AGENTS.md](../AGENTS.md) | 项目是什么、接手先读、关键约束、验证入口、`## Agent skills` 配置块 | 权威；改规矩改它 | 每次会话开始 |
| [GLOSSARY.md](../GLOSSARY.md) | MOVO 领域语言：业务 Agent、业务包、Runtime Profile、标准块、块提交、产物、工具目录等 | 权威；术语有分歧先改它 | 写 issue / 设计 / 测试命名前 |
| [architecture.md](architecture.md) | 架构速览、仓库地图、对话/挂载/UI/工具四条链路、验证命令、已知坑 | 权威摘要；随架构同步更新 | 接手、跨模块改动 |
| [agents/domain.md](agents/domain.md) | Matt Pocock skills 的领域文档消费规则（single-context） | 配置，少改 | 使用 `/domain-modeling` 等技能时 |
| [agents/issue-tracker.md](agents/issue-tracker.md) | GitHub Issues 约定（`niuniususu/movo`，`gh` 用法） | 配置，少改 | 建/查/关 issue、triage 前 |
| [agents/triage-labels.md](agents/triage-labels.md) | 五个 triage 角色与仓库标签的映射 | 配置，少改 | triage 时 |
| [adr/](adr/) | 架构决策记录（ADR-0001 对话 UI 卡片统一；ADR-0002 基于官方 DSH 内核） | 已接受决策；与它冲突要在输出里显式指出 | 改对话 UI、DSH 集成、前端架构前 |
| [../apps/user-web/src/blocks/README.md](../apps/user-web/src/blocks/README.md) | **标准块协议（v1）现行权威版**：信封、6 族 52 类型、通道、v1.1–v1.4 增补 | 权威规范（随代码） | 改块类型、渲染、提交、业务包 UI 能力前 |
| [business-agent-block-protocol.md](business-agent-block-protocol.md) | 指向标准块权威文档的指针（原 v1.0 基础版副本已收口） | 指针 | 不要按它实现 |
| [conversation-ui-foundation-alignment.md](conversation-ui-foundation-alignment.md) | 2026-12-29 分析/提案：文件归 artifact 主干、卡片只做交互；含验收标准 | 设计依据，非现状；多项已落地 | 理解 UI 目标模型与验收口径时 |
| [conversation-ui-unification.md](conversation-ui-unification.md) | 对话 UI 三轨清点 + 目标协议 + 多轮实施记录（§0–§20，约 100KB） | **滚动日志，非现状权威**；先读 §0、§5 与最新章节 | 追设计来龙去脉、查某轮改了什么 |
| [conversation-ui-unification-todo.md](conversation-ui-unification-todo.md) | 滚动未完成清单与各轮记录 | **滚动日志**；以代码与本地 `.scratch` 工单为准 | 找待办线索时 |
| [movo-vs-dsh-architecture-flow.html](movo-vs-dsh-architecture-flow.html) | MOVO 业务 Agent 挂载 / UI 渲染 / 工具查看 与 DSH 对照：7 张 Mermaid 流程图 + 对照表 + 源码索引 | 参考报告（自包含单文件，浏览器打开） | 想快速看图理解或对照 DSH 时 |
| [../README.zh-CN.md](../README.zh-CN.md) / [../README.md](../README.md) | 产品介绍、5 分钟部署、能力边界、仓库结构 | 面向用户与部署者 | 部署、了解产品 |
| [../CONTRIBUTING.md](../CONTRIBUTING.md) | 贡献规范、提交前检查 | 权威 | 提交 PR 前 |
| [../services/chat-api/README.md](../services/chat-api/README.md) | chat-api 开发规则：**DSH 边界**、代码语言、模块边界 | 权威（改 chat-api 必读） | 改 chat-api / Runtime Host 集成前 |
| [../services/admin-api/AGENTS.md](../services/admin-api/AGENTS.md) | admin-api 开发规则：英文标识符/注释、模块边界 | 权威 | 改 admin-api 前 |
| [../services/document-parser/AGENTS.md](../services/document-parser/AGENTS.md) | document-parser 开发规则 | 权威 | 改文档解析前 |
| [../apps/user-web/README.md](../apps/user-web/README.md) | user-web 开发规则：代码语言、模块边界 | 权威 | 改 user-web 前 |
| [../apps/user-web/docs/assistant-visual-blocks.md](../apps/user-web/docs/assistant-visual-blocks.md) | Markdown 内 `movo-visual` 围栏块（metrics/priorities/flow…） | 组件级规范 | 改正文可视化块时 |
| [../apps/desktop-electron/README.md](../apps/desktop-electron/README.md) 等 | 桌面端说明、构建、更新 | 组件文档 | 改桌面端前 |
| [../scripts/business-template/README.md](../scripts/business-template/README.md) | 新建业务 Agent / 业务包的步骤与模板 | 操作指南 | 新增业务 Agent 时 |

> 约定：`docs/` 默认被 `.gitignore` 忽略（`/docs/*`），只有白名单条目可跟踪；新增文档需在 `.gitignore` 加 `!` 例外并登记到本表。模块级文档放在代码旁（`apps/*/README.md`、`src/**/README.md`），不要复制到 `docs/`。

## 目录结构（Matt Pocock skills 约定）

```text
movo/
├── AGENTS.md                    # 短入口：规范 + 指针（每会话注入）
├── GLOSSARY.md                  # 领域词汇（single-context）
├── docs/
│   ├── README.md                # 本页：文档地图
│   ├── architecture.md          # 架构速览
│   ├── agents/                  # issue-tracker / triage-labels / domain 配置
│   ├── adr/                     # 架构决策记录（0001-...）
│   └── ...                      # 设计分析、协议指针、流程图报告
├── apps/  services/  deploy/    # 代码与组件级 README / AGENTS
└── .github/                     # PR 模板、CI 工作流
```

仓库所在的本地工作区根目录（`movo/` 的上一级）不是 Git 仓库：其中的 `.scratch/<feature>/spec.md` 与 `issues/*.md` 是本地 Markdown 工单（见工作区 `AGENTS.md` 与 `docs/agents/issue-tracker.md`），不随仓库分发；仓库的正式工单在 GitHub Issues（`niuniususu/movo`）。

## 更新规则

- **术语**：新增或改义先改 `GLOSSARY.md`；定义只写「是什么」，不写实现细节，并列出 `_Avoid_` 同义词。
- **难逆决策**：写成 `docs/adr/NNNN-slug.md`，按序编号，写清背景、决定、后果；改主意时用新 ADR 取代，不静默改旧文。
- **架构或链路变化**：更新 `docs/architecture.md` 对应小节；长分析另开文档并登记到本表，不要塞进 architecture。
- **实施轮次 / 待办**：留在 `docs/conversation-ui-unification*.md` 或本地 `.scratch` 工单，不提升为规范；收口后把结论回写到 ADR / architecture / 协议文档。
- **过时文档**：改成指针（如 `business-agent-block-protocol.md`）或在文首加状态说明，不保留两份互相矛盾的「现状」。
