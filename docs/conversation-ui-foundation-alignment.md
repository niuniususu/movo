# 对话 UI 主干对齐：让 DSH 的「消息 + 交付物」成为唯一基础

> 状态：2026-12-29 分析/提案（基线 `feat/business-agents` @ `f6d94efc`），写时未改代码；后续多轮已部分落地，**不是现状权威**。现行规则见 [`docs/adr/0001-unified-conversation-ui-cards.md`](adr/0001-unified-conversation-ui-cards.md) 与 [`docs/conversation-ui-unification.md`](conversation-ui-unification.md) 最新章节，以代码为准。

## 一句话结论

MOVO 不缺基础：DSH 风格的 execution 事件、`state.artifacts`、底部 `ArtifactList`、Markdown 文件链接、图片预览、右侧预览都已经在代码里。
问题是有 **三套并行的「产出物」表示**（DSH artifact、legacy `artifact` directive、业务 `artifact` block），业务块又没有走完下列两张基础表。
所以优化方向不是再设计一套 UI 协议，而是**把 DSH 的交付物与 Markdown 定为唯一主干，把 50 个业务块降为「交互 + 进度」增强层**。

## 现状：主干已经存在，但业务产出没有进去

| 主干能力 | 现有实现 | 业务产出是否走通 |
| --- | --- | --- |
| 交付物注册表 | `executionStore.ts` 的 `item_kind=artifact` / `payload.artifacts` → `state.artifacts` | 图片走通；路书只走 legacy `artifact` directive，**没有进 `state.artifacts`** |
| 本轮产出列表 | `visibleAnswerArtifacts(state.artifacts, runStatus)` → `AssistantMessageBody.vue` 的 `<ArtifactList>` | 路书/行前清单不出现 |
| 正文内文件名可点 | `artifactReferences()` + `AssistantMarkdownTree` 的 `data-artifact-path` | 只认 http(s) 与 artifact 路径；点击走的是 **download**，不是右侧预览 |
| 正文内图片 | `AssistantMarkdownTree` 的 image 分支 + `image-preview` | 只允许 http(s) URL；生成图片目前主要靠 image artifact item |
| 右侧预览 | `artifact-doc-open` / `open-code-file` | 存在，但只有 legacy ArtifactCard 能打开，文件名链接打不开 |

### 关键证据

- `services/chat-api/app/dsh_runtime/events/projection.py` 的 `_result_artifacts()` 只从工具结果的 `artifact`、`documents[]` 取交付物。`roadbook_generate` 返回的是 `__movo_ui: {type:'artifact', data:{html}}`，所以不走这条路径。
- `services/chat-api/app/movo_ui/service.py` 的 `handle_artifact_directive()` 把 legacy directive 存成 artifact doc 并返回 public directive；它没有产生/关联 `item_kind=artifact` 事件。
- 图片有专门通道：`enterprise_capabilities/images/delivery.py` 生成 `item.completed / item_kind=artifact` 事件，所以图片能进 `state.artifacts`。
- `apps/user-web/src/blocks/collect.ts` 只遍历 `item.kind === 'tool'` 的 completed item，把 legacy `directive.type === 'artifact'` 折成 `ArtifactCardRef`（卡片流里的 `ArtifactCard`），与 DSH 的 `state.artifacts` 是两套。
- `AssistantMarkdown.vue:30-34`：点击 `[data-artifact-path]` 发出的是 `download-artifact`；`[data-workspace-file]` 才发 `open-file`。`fileReferences` 只在 code session 打开。
- `AssistantMessageBody.vue` 的 `artifactPaths` 来自 `state.artifacts`。路书不在其中，所以正文里的文件名不会变成可点链接。
- 业务块里还有一整套与主干重复的类型（见下表），模型会再写一遍 `artifact_85d551`、`deliverables_...`，造成同一条路书出现多张卡。

## 目标模型：三条「唯一」+ 一条边界

1. **唯一交付物注册表**：artifact 是文件的唯一实体。每个产生文件的工具都要产出标准 ArtifactItem：
   `id / filename / relative_path / object_path / kind / url / content_type / size / visibility / lifecycle / version`。
   `visibility=internal`、`lifecycle=intermediate` 隐藏；同名文件只保留最新版。`visibleAnswerArtifacts` 是唯一筛选规则。
2. **唯一提及方式**：最终回答的 Markdown。模型用 `文件名` 或 `路径` 提及产出，由 `artifactReferences()` 映射到 artifact；点击打开右侧预览/编辑器（下载放在预览面板内）。
   图片用 Markdown `![alt](…)` 内联，解析器把 artifact 引用换成可显示的 URL，点击柔光箱预览。
3. **唯一的「本轮产出」**：底部 `ArtifactList` 由 `state.artifacts` 计算，**不由模型手写**。不再有 `deliverables` 块、`checklist` 结果块、`file` 块。
4. **业务块边界**：只保留 Markdown + artifact 不能表达的东西 —— 问、确认、选择、填表、进度、门禁（交互/状态）。业务块**可以引用 artifact，不能表示 artifact**。

### 判断标准

> 如果删掉这个块，用 Markdown 或右侧 artifact 面板能无损表达，它就不该是块。

## 改造清单（按优先级）

### P0 — 把路书/清单/海报的产出接进 artifact 主干

- `handle_artifact_directive()` / `turn_runner` 在 artifact 落库后，同时产出标准 artifact 事件（`item_kind=artifact`）或在工具完成 payload 的 `artifacts[]` 里带上同一 `artifactId`，字段补齐 `filename/relative_path/content_type/size/version/url`；事件 id 稳定，与 artifact doc 版本去重。
- `roadbook_generate` 返回 `documents: [...]`（或与 handle 层约定统一桥接）；`roadbook_fulfillment` 的 `fulfillment-checklist.md` 同样进 registry（现在只存了 asset + 写了 checklist 块）。
- 删掉/退役与主干重复的块类型：`artifact`、`artifact-editor`、`comments`、`versions`、`revision-request`、`export-menu`、`file`、`deliverables`。它们的功能属于右侧预览面板和底部列表，不属于对话卡片。
- 加一层服务端闸门：同一条消息里已有对应 artifact 时，拒绝 `ui_block` 再写 `artifact`/`deliverables`/`file` 复述（不能只靠 prompt）。

### P1 — 正文内引用与图片

- `AssistantMarkdown.vue`：`[data-artifact-path]` 的点击改成 `open`（右侧预览），下载移到预览面板；`artifactReferences` 同时映射 artifact id、basename、相对路径与 URL 解码后的路径。
- `AssistantMarkdownTree.ts`：`safeUrl` 之外支持 artifact 引用（如 `artifact://<id>` 或内部标记），解析为当前签名 URL；`<img>` 已经接好 `image-preview`。
- 工具返回即产物契约：工具结果里提供 `artifacts[]` 与建议的 Markdown 片段/文件名清单；system prompt 写明「最终回答用文件名提及每个产出；不要用 ui_block 复述文件；不要手写 deliverables/checklist」。
- 模型没有提及时，可在服务端把「本回合产出」自动追加为正文末尾的文件行（与底部列表同源，避免两套列表）。

### P2 — 时序与实时态

- 现在的「等正文结束才显示」只在 `ChatBlocks.vue` 的 `renderedEntries` 做了；legacy `artifactCards`、A2UI、自定义组件还没统一。应该把 `settled = !live` 提升到 message 级，统一控制所有终态卡。
- 规则：正文流式期间只显示 `running/queued/exporting` 的**过程卡**（图片生成中、路书生成中）；正文结束后一次性显示交付物 + 所有终态交互卡 + 底部产出列表。
- 过程卡要挂在产生它的 tool item 上（`parent_item_id`/`action_id`），完成任务后由真正的 artifact 卡/列表接管；不要让过程卡与产物卡同时存在。
- 中期把 `movo_ui_blocks` 的 1.2s 轮询换成同一个 execution 事件流里的事件（`item.delta` upsert），彻底消灭第二套顺序源。

### P3 — 缩减 50 个块

| 分类 | 处置 | 例子 |
| --- | --- | --- |
| 产物/文件类 | **退役**，交给 artifact 主干 | artifact、artifact-editor、file、deliverables、export-menu、versions、comments |
| 与 Markdown 重复的内容类 | 能退则退；留下的必须只是渲染升级，不是第二通道 | markdown、code、table、compare-table、chart、metrics、timeline、tabs、collapse、citations、ai-label |
| 执行状态类 | 并入 execution 轨迹 / progress 汇总 | tool-trace、running、error、quota、resume、empty |
| **真正的增量：交互** | 保留 | confirm、choice、clarify、form、slots、auth、feedback、config-drawer、itinerary-plan、outline-plan |
| **真正的增量：进度/结构** | 保留但只引用 artifact | task、subtasks、stages、live-preview、partial-failure、receipt、checklist（改为 artifact 的展示视图） |

目标：52 类 → 约 15–20 类，其余删除或并入主干。新增块必须通过上面的判断标准。

## 验收（按用户提出的三点写死）

1. **路书一轮**：工具完成后正文有且只有一个路书文件名链接；点击打开右侧预览/编辑器；正文下方「本轮产出」恰好列出路书（含版本、大小、类型）；没有 artifact 卡、没有 deliverables 卡、没有文档入口卡。
2. **海报/图片**：成图在正文内联显示（点击柔光箱）且在底部产出列表出现一次；生成过程中只有一张进度卡；没有重复图片卡。
3. **任意消息**：`state.artifacts` 里的每个文件在底部列表最多出现一次（按名称取最新版）；Markdown 里引用的每个文件名都能点击打开；没有任何 `ui_block` 可以绕过此规则写入 artifact 类卡。
4. **时序**：`live` 期间 DOM 中只有过程卡；正文结束后才出现终态卡与产出列表。

测试建议：为路书、海报各录一条固定 message fixture，断言卡片序列/是否在 state.artifacts/是否可点；加 E2E（打开路书文件名 → 右侧面板出现 → 底部列表含标题）。

## 下一步（按 ask-matt 的路径）

这是一次架构取舍，先 `/grill-with-docs` 定决策，再 `/to-spec` → `/to-tickets` → `/implement`（每个票走 `/tdd` + `/code-review`）。需要先确认的问题：

1. 是否同意「业务块只留交互 + 进度」，`artifact/file/deliverables` 等一律退役？
2. 文件名链接是让模型写，还是服务端在最终回答后自动追加（或双保险）？
3. artifact 与 asset 的 ID 选一个作为对齐主键（推荐 artifactId，assetId 作为存储层内部字段）？
4. 行前清单是作为超文本 artifact（.md 文件）列入产出列表，还是允许一个从 artifact 派生的只读 checklist 视图？
