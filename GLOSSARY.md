# MOVO

MOVO 是构建在官方 DeepSeek Harness（DSH）内核之上的可私有化部署企业级智能体平台：DSH 负责智能体如何运行，MOVO 负责智能体如何进入企业生产环境（工作台、知识、身份权限、治理与交付）。

本表只收录 MOVO 特有的领域用语。DSH 自身的概念（Agent、Session、Tool、Skill、Preset、Compaction）沿用 DSH 文档的定义，不在此重复。

## Language

### Agent 与运行

**业务 Agent（Business Agent）**:
可由管理员配置、发布并供用户对话使用的智能体产品单元。它是 MOVO 的数据对象，运行时被编译成 DSH 可执行的 Runtime Profile。
_Avoid_: 智能体模板、机器人、业务子 Agent

**业务包（Business Pack）**:
业务 Agent 的声明式定义，描述阶段顺序、门禁、领域规则与可用 UI 能力。业务包是编写期产物，发布后才成为可运行的业务 Agent 版本。
_Avoid_: 工作流、业务模板

**基础 Agent（Base Agent）**:
可被多个业务包复用的能力契约单元（如需求官、研究员），只声明能力边界、输入输出与可用 UI 块，不绑定具体行业。业务包按固定阶段顺序选取并组合它们。
_Avoid_: 内置 Agent、子 Agent

**业务 Agent 版本（Business Agent Version）**:
业务包每次发布生成的不可变快照；会话绑定到某个已发布版本，后续编辑草稿不会改变已发布会话。
_Avoid_: 草稿、发布包

**Runtime Profile**:
MOVO 从业务 Agent 版本编译出的运行时配置快照（指令、工具、技能、插件与模型），交给 DSH Runtime 加载；每个会话在轮次边界可以拿到新编译的 Profile。
_Avoid_: Agent 配置、系统提示词（只是其中一部分）

**Runtime Host**:
承载官方 DSH 运行时、按运行时与会话为单位管理进程并对外提供会话接口的 MOVO 服务。
_Avoid_: DSH 服务端、Agent 引擎（内核是 DSH）

**askai-enterprise**:
业务 Agent 会话使用的 DSH 声明式 Agent Preset，只装配平台受控工具（联网检索、技能、向用户提问、展示交付物等），不包含本地编码与宿主探查工具。它是 DSH 原生机制，不是业务 Agent 本身。
_Avoid_: 企业版 Agent、业务 Agent

**自动路由（Auto-routing）**:
用户未显式指定业务 Agent 时，由模型分类器根据用户消息在可用业务 Agent 中选择本轮执行者的机制。
_Avoid_: 意图识别、默认 Agent

**委派（Delegation）/ 子 Agent（Subagent）**:
业务 Agent 的一个阶段把部分任务交给另一个 Agent 执行；子 Agent 的会话对用户隐藏，其进度投影到父会话时间线。子 Agent 不是业务 Agent 的一种。
_Avoid_: 子任务、分身、业务子 Agent

### 对话与 UI

**标准块（Block）**:
MOVO 业务 Agent 标准 UI 协议中的卡片单元，由服务端持有的块信封描述（类型、状态、数据、动作），前端按类型选择渲染器。目前分 6 族 52 个类型。
_Avoid_: 卡片（泛指时）、组件、弹窗

**块信封（Block Envelope）**:
标准块在服务端的持久化表示：稳定 id、类型、元信息、状态、数据、动作，以及用于去重与排序的版本信息；同一 id 的写入是原地更新。
_Avoid_: 消息体、卡片配置

**块提交（Block Submission）**:
用户对交互块完成确认、选择或填表后，结果写回块并以机器可读的 `[块提交]` 上下文注入下一轮用户消息的机制。
_Avoid_: 回调、表单提交（仅指 form 时）

**自定义组件（Custom Component）**:
业务 Agent 自带 HTML/JS 的交互页面，在隔离 iframe 中渲染并通过消息桥回传动作；用于标准块无法表达的业务交互。
_Avoid_: 插件、业务页面、标准块

**A2UI**:
外部 A2UI 协议提供的界面描述能力；在 MOVO 中已收编进标准块壳与块表，只作为渲染器存在，不再是一条独立通道。
_Avoid_: 独立协议、A2UI 块（可理解为标准块的一种类型）

**过程卡（Process Card）**:
回合进行中展示的状态卡（如生成中、排队中），用于反馈进度；正文结束后由终态交互卡与交付物列表接管，不再与产物重复展示。
_Avoid_: 进度条、loading 卡

**卡片流（Card Stream）/ 统一卡片壳（MovoCardShell）**:
对话消息的统一呈现模型：一条消息对应一个有序卡片流，所有卡片共用同一信封、外壳、状态词汇与动作总线。
_Avoid_: 组件列表、旧三轨

### 交付物

**产物（Artifact）**:
一次回合产出的文件实体（路书、清单、报告、海报等），登记在会话的执行产物注册表中；正文引用与底部「本轮产出」都指向它。
_Avoid_: 交付物（指卡片时）、附件（用户上传的输入）、文件块

**本轮产出（ArtifactList）**:
消息底部由执行产物注册表自动计算的交付物列表，不是模型手写的卡片；同一文件只出现一次。
_Avoid_: deliverables 卡、产物卡片

**交付物主干（Artifact Trunk）**:
对话 UI 的原则：文件只由产物注册表表示，最终回答用 Markdown 引用文件；业务块只表达交互、进度与门禁，不重复表示文件。
_Avoid_: UI 协议、卡片系统

### 工具与能力

**工具目录（Tool Catalog）**:
管理台聚合展示的可用工具清单，来源包括平台内建工具元数据、租户工具开关、组织安装的插件工具与外部 HTTP/MCP 工具。
_Avoid_: 工具列表、函数列表

**工具网关（Tool Gateway）**:
MOVO 侧统一执行企业工具调用的入口。模型看到的工具定义由 DSH 工具注册表汇总，实际执行经此网关路由到平台能力。
_Avoid_: MCP 网关、模型网关

**模型网关（Model Gateway）**:
MOVO 侧代理模型请求的入口；DSH 通过模型适配器调用它，而不是直连模型供应商。
_Avoid_: 工具网关、LLM 服务

**UI 能力（UI Capabilities）**:
业务包可声明使用的 UI 渲染能力集合：标准块类型、`a2ui` 以及 `component:<key>` 形式的绑定组件。
_Avoid_: 组件库、块白名单（口语）
