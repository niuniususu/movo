# conversation-plugin — 对话能力包（Conversation Plugin）最薄验证

> 议题：GitHub #40 / T-0111（#41 manifest + ADR，见文档仓 `docs/adr/0048-conversation-plugin-packages.md`；#42 双包合成实测）。
> 定位：**只做「一个对话同时装多个能力包」的合成与验证**，不改平台代码、不写数据库、不新增接口。
> 现状是**静态合成**：把多个已发布业务 Agent 的发布快照合并成一份新的 Agent 配置，发布成一个测试 Agent。
> 真正的「会话级安装 / 卸载 / 热切换」尚未实现（见「限制与后续」）。

## 1. 它解决什么

MOVO 的业务 Agent（`business-agents`）里，一个 Agent = 指令 + Skill + 工具白名单 + 插件 + `pages[]` + `flows[]` + `uiBindings[]` + 业务配置 + 发布快照。
它其实已经是一个「能力包」：业务流程（`flows`）、业务 UI/交互表单抽屉（`pages`）、工具、Skill、发布版本都有。
缺的是 **一个对话同时用多个能力包** —— 本目录用最小改动证明这条路可行：

1. `lib.mjs` 定义 `conversation-plugin/0.1` manifest，把每个已发布 Agent 的 `snapshot` 拆成 `contents`（可叠加）与 `host`（宿主单例）；
2. `compose.mjs` 读两个（或多个）已发布 Agent 的快照，合成一个测试 Agent 并发布；
3. `overlay-verify/t111-combo-e2e.mjs`（在 `D:\movo-poc\overlay-verify\`）用真实 embed 页面 + 真实模型 + 真实 chat-api 验证：
   同一会话先做标书、再做旅行规划，两边工具 / 表单 / flow run 互不串。

## 2. 文件

| 文件 | 作用 |
| --- | --- |
| `lib.mjs` | 纯函数：`packageFromPublished`（已发布快照 → 能力包）、`composePackages`（多包 → Agent 配置 + manifest）、`sameAgentConfig`（读回比对）。无 I/O，便于离线自检。 |
| `selftest.mjs` | 离线自检：合并规则、冲突检测、幂等比对，26 项。 |
| `compose.mjs` | CLI：拉已发布快照 → 合成 → 默认 dry-run 写文件；`--apply` 时走既有 admin API 创建/更新并发布。 |
| `README.md` | 本文件。 |

## 3. Manifest（`conversation-plugin/0.1`）

```jsonc
{
  "schemaVersion": "conversation-plugin/0.1",
  "generatedAt": "2026-12-27T…",
  "host": { "key": "t111-bid-travel", "name": "…", "modelInstanceId": "…", "reasoningLevel": "…",
            "knowledgeBaseIds": [], "knowledgeQaEnabled": false, "subAgents": [], "cards": [], "entry": {} },
  "packages": [
    { "packageKey": "bid-desk", "packageVersion": 4, "name": "…", "description": "…", "icon": "…",
      "checksum": "sha256:…",
      "contributes": { "instructions": 1234, "skillIds": 0, "toolAllowlist": 4, "pluginIds": 1, "pages": 2, "flows": 1, "uiBindings": 4 },
      "contents": { "instructions": "…", "skillIds": [], "defaultSkillId": "", "toolAllowlist": ["…"], "toolApproval": [],
                    "pluginIds": ["…"], "pages": [ … ], "flows": [ … ], "uiBindings": [ … ] } }
  ],
  "merged": { "instructions": 10758, "toolAllowlist": 10, "pluginIds": 2, "pages": ["bid-form", "bid-review", "travel-form"],
              "flows": ["bid", "roadbook"], "uiBindings": 4, "skillIds": 0, "defaultSkillId": "" },
  "decisions": [ … ]   // 每条合并取舍（union / dedupe / 冲突拒绝）都记录在案
}
```

- `contents` = 可叠加的能力：`instructions / skillIds / defaultSkillId / toolAllowlist / toolApproval / pluginIds / pages / flows / uiBindings`。
- `host` = 宿主单例：`modelInstanceId / reasoningLevel / knowledgeBaseIds / knowledgeQaEnabled / subAgents / cards / entry`。
- `packageVersion` 取该 Agent 的 `publishedVersion`；`checksum` 是 `contents + host` 的 sha256，用于以后识别「包升级了」。

## 4. 合并规则

- **列表**（`toolAllowlist / toolApproval / pluginIds / skillIds / pages / flows`）按「首见顺序并集去重」。
- **`pages` / `flows`** 按 `id` 合并：同一 `id` 定义完全相同 → 去重；不同 → 报 `CONFLICT_PAGE_ID` / `CONFLICT_FLOW_ID`，拒绝合成。
- **`uiBindings`** 按 `tool` 合并：同一 tool 绑定不同 → `CONFLICT_UI_BINDING`。
- **`defaultSkillId`**：各包都为空或一致才通过；不一致 → `CONFLICT_DEFAULT_SKILL`；非空且不在合并后 `skillIds` → `DEFAULT_SKILL_NOT_BOUND`。
- **flow 引用校验**：`open_form` 步骤引用的 `pageId` 必须在合并后的 `pages` 里，`custom` 步骤的 `componentId` 必须存在（`FLOW_DANGLING_PAGE` / `FLOW_DANGLING_COMPONENT`）。
- **宿主单例字段**：各包不一致 → `CONFLICT_HOST_FIELD`（这是「一个对话只有一个宿主」的硬约束）。
- **宿主 key 不能等于任何包的 key**（`HOST_KEY_CONFLICT`）；同一个包不能列两次（`DUPLICATE_PACKAGE`）；至少一个包（`NO_PACKAGES`）；必须给 `--agent-key` / `--name`（`HOST_KEY_REQUIRED` / `HOST_NAME_REQUIRED`）。
- **instructions**：生成路由头（列出各包 name + key + description，要求模型按意图只使用一个包的工具/页面/流程，跨包先完成当前步骤再切换）+ 每个包一段
  `## 能力包：<name>（<packageKey>@v<ver>）`、`适用场景：<description>`、原文 instructions，段间 `\n\n---\n\n`。
  因 admin 写入时会 `strip()`，合成时已 `.trim()`，保证读回与合成配置逐字节一致。
- **工具可见性**：沿用平台现状 —— 外部业务工具按 `toolAllowlist` 编译成 `askai_http_*`；插件工具（如 `travel_plan_form`）随 `pluginIds` 绑定，不受 allowlist 过滤；基础工具（如 `external_search`）在 allowlist 中显式列出。

## 5. 用法

前置：本地 MOVO 栈在跑（gateway `http://localhost:3000`），`D:/movo-poc/poc/tokens.json` 里有 `adminToken`。

```powershell
$node = 'D:\develop\dsh\resources\runtime\primary-runtime\dependencies\node\bin\node.exe'
cd D:\movo-poc\movo

# 离线自检（不需要网络）
& $node scripts\conversation-plugin\selftest.mjs

# dry-run：只读已发布快照，写 manifest / 合成配置，不建 Agent
& $node scripts\conversation-plugin\compose.mjs `
  --tokens D:/movo-poc/poc/tokens.json `
  --pack bid-desk --pack travel-roadbook `
  --agent-key t111-bid-travel --name "双包演示：标书编制 + 路书规划" `
  --out D:/movo-poc/poc/t111-evidence/composed-manifest.json `
  --config-out D:/movo-poc/poc/t111-evidence/composed-agent-config.json `
  --summary-out D:/movo-poc/poc/t111-evidence/compose-dryrun-summary.json

# 真正创建/更新并发布（幂等：配置一致且 active 时 action=unchanged，不重复 publish）
# 在上面命令末尾加 --apply
```

`--pack` 可重复；也支持 `--admin-token`、`--base`、`--description`、`--icon`。
`--apply` 时：先 `POST /business-agents` 创建草稿，再 `POST /business-agents/{id}/publish`；
Agent 已存在则 `PATCH` 配置后再 publish。最后 `GET` 读回与合成配置逐字段比对（`readBackMatchesComposedConfig`）。

## 6. 实测（2026-12-27）

- 自检：`selftest.mjs` → `ALL PASS — 26 checks passed, 0 failed`。
- 合成 `bid-desk` + `travel-roadbook` → Agent `t111-bid-travel`（id `e77ec8fe164640c0a546f696ecc31f1e`，**pv2 active**）：
  - instructions 10758 字（路由头 + 两包原文），toolAllowlist 10 个，pluginIds 2 个，pages 3 个（`bid-form`、`bid-review`、`travel-form`），flows 2 个（`bid`、`roadbook`），uiBindings 4 条（均为 `bid_*` 工具）。
  - 再次 `--apply` → `action=unchanged`，pv 仍为 2（幂等）。
  - 证据：`D:\movo-poc\poc\t111-evidence\composed-manifest.json`、`composed-agent-config.json`、`compose-apply-summary.json`、`compose-idempotent-summary.json`。
- 真实 embed 会话（`/?embed=1&agentKey=t111-bid-travel`，真实模型）：见 `combo-e2e-result.json` 与 `t111-combo-*.png`（结果摘要见 §7）。

## 7. E2E 结果

脚本：`D:\movo-poc\overlay-verify\t111-combo-e2e.mjs`（真实 embed `/?embed=1&agentKey=t111-bid-travel`、真实模型、headless Chrome CDP 9411）。

- **28/28 ALL PASS**，28s，会话 `6b3088c6a202ea860e0e1b17`（`D:\movo-poc\poc\t111-evidence\combo-e2e-result.json`）。
- 同一会话第 1 轮（标书意图）：模型只调 `askai_http_bid_open_form_712b66b469`（1 次、ok），UI 指令 `open_form` / `pageId=bid-form`；interaction `itx_ed195a073f3144bb`（pageTitle「确认投标需求」）；runs 只有 `bid` flow（run `run_49e91ca3ce5b4fa1`，第 1/4 步 `in_progress`）；DOM 1 张 inline 卡「确认投标需求」。
- 同一会话第 2 轮（旅行意图）：模型只调 `travel_plan_form`（1 次、ok），UI 指令 `open_form` / `pageId=travel-form`；interaction `itx_ad0ac7f2d194499d`（pageTitle「确认行程需求」）；runs 出现 `roadbook` flow（run `run_3bc9cc65ac564fac`，第 1/2 步 `in_progress`），`bid` run 的 runId/状态/步骤完全未变；DOM 两张 inline 卡同时在（「确认投标需求」第 1/4 步 + 「确认行程需求」第 1/2 步），各自绑自己的 interactionId。
- 截图：`t111-combo-01-initial.png`、`t111-combo-02-bid-answer.png`、`t111-combo-03-travel-answer.png`；回答：`combo-answer1.md`、`combo-answer2.md`；日志：`combo-e2e-run.log`。
- 诚实记录：第一次运行失败（16/28）——机器重启后宿主机 bid mock（17895）没在跑，模型两次连接失败后放弃调工具；重启 `scripts/bid-demo/mock-service.mjs` 后重跑即 28/28。宿主 mock 进程（PID 27136）与 MCP demo（17899）一样不在仓库内托管，重跑前需先启动。
- 本轮只验证到「两个包各自第一步 open_form 互不串」；未验证跨包后续步骤（提交 bid 表单 → job → 审校 → 标书；提交 travel 表单 → 路书 artifact）的全流程，也未验证用户同时提交两张表单后的交替推进。

## 8. 限制与后续

- **静态合成，不是会话级安装**：当前是「把多个包合成成一个新 Agent 再发布」。没有 `conversation.installed_packages[]`、没有安装/卸载/版本切换 API、没有按对话记录已装包。
- **不跟包升级**：合成时把包内容快照进新 Agent；源 Agent 之后再发布新版本，合成 Agent 不会自动更新（需重新跑 `compose.mjs --apply`，新版本会 pv+1）。
- **宿主单例冲突直接拒绝**：模型、推理档、知识库、子 Agent、cards、entry 不一致的包目前不能合成（后续可做「以宿主为准/包只能声明偏好」）。
- **id 命名空间未加前缀**：pages/flows 同 id 不同定义直接报冲突；暂未做自动加前缀重命名。
- **未改平台代码**：`gate_directive` 按 session×flow 维护 run，天然支持一个会话里多个 flow 并存；本轮未新增任何运行时逻辑。
- 后续（若继续）：会话级 `installed_packages` 绑定与安装/卸载接口 → 包升级跟随 → 冲突自动命名空间 → 安装前校验（校验合成规则已具备）。
