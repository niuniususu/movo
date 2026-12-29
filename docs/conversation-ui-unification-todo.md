# MOVO 对话 UI 统一：未完成清单（更新于 2026-12-29 上午，第三轮之后）

> 已落地内容与证据见 `docs/conversation-ui-unification.md` §10（第二轮）与 §11（第三轮），决策见 `docs/adr/0001-unified-conversation-ui-cards.md`。这份文件只列**还没做**的。

## 本轮已完成（从旧清单移除）

- ✅ 动作统一：`component_event` kind；A2UI / component 事件走 `BlockSubmit` → `POST /api/movo-ui/blocks/{id}/actions` → `[块提交] {blockId, actionKey, values}`；旧 `[A2UI action]` / `[组件操作]` 文本仍由 chat-api `card_actions.py` 解析并找回所属块。
- ✅ A2UI / 自定义组件落服务端块表：新增标准块 `a2ui` / `component`（50→52）；turn_runner 折叠 a2ui 工具结果并 upsert；`custom.*` 指令附 `blockId` 并 upsert `component` 块；前端 collector 走块渲染；历史消息保留旧渲染。
- ✅ gate / guard：`a2ui` / `component` 可作 `gate.blockType`；guard 对 `a2ui` 工具检查阶段 `uiBlocks`；`component_event` 可提交（可重复提交覆盖 response，校验 componentId / surfaceId）。
- ✅ 配置页：业务包编辑器块下拉接 `uiComponents` → `component:<key>`、uiKit 摘要、a2ui/component gate 默认动作；`EXTRA_TOOL_NAMES` 补 `a2ui` 与 `call_business_agent`。
- ✅ WorkBuddy 运行时消费：prompt 含 `## UI Kit`（name/theme/blocks/components/copy）；`uiKit.theme` → 新 Agent 的 `themeId`（已有 Agent 保留运营主题）；`preset:<name>` 展开（5 个内置 preset）；后台「克隆模板」按钮 + 模态框（clone → 本地 manifest → 编译 → 应用草稿）。
- ✅ 视觉：`html.theme-dark` 的 `--m-*` 整组；`ArtifactCard`、`JobCards` 改用 `MovoCardShell`；删除死文件 `A2uiBlock.vue`。

## 仍未做

### 协议 / 运行时

1. **A2UI 语义映射未执行**：`uiCapabilities.a2ui.semanticMap` 仍只是目录（Table→table、BarChart→chart、Stat→metrics…）；渲染仍走 A2UI 表面 body，没有复用标准 table/chart 的排序/导出。
2. **`component:<key>` 的 guard 拦截未做**：`a2ui` 工具已被 guard 检查，但自定义组件 directive 里的 `componentId` 与 pack 里 `component:<key>` 的映射没在运行时校验；只声明不拦截。
3. **A2UI 表单/交互组件（10 个未实现）**：`TextField/CheckBox/ChoicePicker/Slider/DateTimeInput/Tabs/Modal/Icon/Video/AudioPlayer` 等 20 个上游组件 MOVO 仍不支持；A2UI 表单路径仍断。
4. **旧直通指令未变成统一 CardEnvelope**：collector 只统一了顺序/去重；`open_form`/`job`/`artifact` 仍由各自组件渲染，没有 `source/renderer/type` 的统一数据契约。`job` 未映射为 `task`，`ArtifactList`/`CodeTaskChangeCard` 未收编。
5. **能力目录与白名单是手写双份**：`ui_capabilities.py` 的 18/20 组件清单、`STANDARD_BLOCKS` 与前端 `specs.ts` 仍靠测试人工镜像；A2UI 支持清单未从 `A2uiNode.vue` 自动抽取。

### 视觉

6. **暗色没有真实截图**：token 已补，但未重新部署 + 浏览器验证三类卡暗色。
7. **未换壳的旧出口**：`ArtifactList`、`CodeTaskChangeCard`（自带暗色）、Markdown 文件引用、`InteractionDrawer*`、`ExecutionViewV3` 工具步骤。
8. **文档漂移**：`docs/business-agent-block-protocol.md` 仍写 48（代码 52）；A2UI 支持清单应指向目录而不是散在 `A2uiNode.vue`。

### WorkBuddy 式装配

9. **声明式依赖预检未做**：`requires[]`（MCP/CLI 连接器、模型账号、知识库引用）与“缺什么标什么”的 check 端点/后台提示。
10. **没有模板市场**：只有内置包 + 克隆；没有用户保存的自定义模板列表/发布/安装。克隆只在内存里，刷新页面会丢未应用的克隆草稿。
11. **avatar / examplePrompts / displayDescription 未在对话启动页渲染**：业务包列表用了 displayName/profession；新会话启动页的快捷能力仍走 routing.capabilities。
12. **uiKit.copy 只是 prompt 默认文案**：前端组件没有读取 uiKit 文案覆盖（卡片标题仍由块 meta 提供）。

### 验证缺口（本轮未做）

13. **未重建 Docker 镜像、未部署、未做浏览器 E2E**：本机 Docker Desktop 当时未运行。新块路径（a2ui/component 落块 → 轮询 → 提交 → `[块提交]` → 续跑）只在单元测试（fake DB）与编译层面验证。
14. **既有失败**：`tests/block-submission.test.ts` 仍 1 failed（`config-drawer` 回执格式，属另一会话 `blockSubmission.ts` 改动）；admin-api `tests/test_business_packs.py` 本地 5 failed / 9 passed（版本断言、未提供 web-scout 子 Agent、fake DB 无 ui_components 集合，均为环境/既有）。

## 建议下一步顺序

1. 起 Docker / 重建 user-web + admin-web + chat-api + admin-api 镜像，做真实 E2E：a2ui 按钮 / 组件 emit → `[块提交]` 消息 → 续跑 → 刷新回放；暗色截图。
2. 配置页 E2E：克隆模板 → 改 manifest（加 preset / component:<key> / gate.blockType=a2ui）→ 应用草稿 → 发布 → 对话。
3. A2UI 语义映射执行（至少 Table→table、BarChart/LineChart/PieChart→chart、Stat→metrics）。
4. `requires[]` 依赖预检 + 模板市场 + avatar/examplePrompts 启动页。
