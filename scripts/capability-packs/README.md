# L2 业务公共能力包 · capability-packs（T-0105d / GitHub #21）

把「跨业务复用、但带领域语义」的文档能力做成**可配置的 L2 能力包**：`packs/<id>.json` manifest + `apply.mjs` CLI + 读回校验。不新增工具实现、不改平台代码；首个真实应用是 `doc-suite@0.1.0` → `bid-desk`。

## 1. 三层边界

| 层 | 职责 | 例子 | 归属 |
|---|---|---|---|
| **L1 基础层** | 与业务无关的工具与基础设施（补数据、读文件、导出、通知…） | `web_search` / `web_extract` / `ocr_image`（`movo-web-tools@0.1.0`）；`file_read` / `file_export` / `notify_send`（`movo-web-tools@0.2.0`，票 #19，源码已注册；运行栈启用状态见 §7） | 平台 / DSH 插件 / `scripts/web-infra` 等基础设施 |
| **L2 业务公共层** | **可配置**的跨业务能力：模板、规则、instructions 片段、默认 L1 工具集声明 | `doc-suite`（文档编制包）、`review-kit`（评审意见整理包） | 本目录：repo 内 manifest + CLI，经 admin-api 注入 |
| **L3 业务专属层** | 某业务独有的工具、页面、流程与说明 | `bid-desk` 的 `askai_http_bid_*`、`bid-form` / `bid-review` 页、`bid` flow、`uiBindings`、专属 instructions | `scripts/bid-demo` + admin-api 中的 Agent 配置 |

`doc-suite → bid-desk` = **L2 注入 L3**：追加公共编制片段、合并默认 L1 工具名；`bid_*` 工具、pages、flows、uiBindings、pluginIds 不动。与业务专属 instructions 冲突时，以业务专属为准。

## 2. 目录

```
scripts/capability-packs/
├─ README.md                 # 本文件
├─ apply.mjs                 # validate / show / apply / state CLI（Node 24，无第三方依赖）
├─ selftest.mjs              # 纯函数 + CLI + 真实 bid-desk 的 dry-run / apply / 幂等自检
├─ .gitignore                # 反选 dist/，让 dist/state.json 入库
├─ packs/
│  ├─ doc-suite.json         # 文档编制包 0.1.0（3 个模板，应用到 bid-desk）
│  └─ review-kit.json        # 评审意见整理包 0.1.0（可配置性示例；未应用）
└─ dist/
   └─ state.json             # apply 记录（pack/agent/version/publishedVersion/时间）；由 apply 写
```

根 `.gitignore` 全局忽略 `dist/`；本目录 `.gitignore` 用 `!dist/`、`!dist/state.json` 反选（与 `scripts/web-infra/.gitignore` 同一做法），`git check-ignore` 验证不再忽略 state。`*.log` / `*.tmp` 仍不入库。

## 3. manifest 字段（schemaVersion 1）

`packs/<id>.json` 是严格 JSON；校验会拒绝未知字段，缺字段、类型不对、重复 id 都会报错。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `schemaVersion` | number | 是 | 固定 `1` |
| `id` | string | 是 | kebab-case；必须等于文件名（`<id>.json`） |
| `name` | string | 是 | 展示名，如「文档编制包」 |
| `version` | string | 是 | semver，如 `0.1.0`；改动片段后必须升级（marker 随之变化） |
| `description` | string | 是 | 一句话说明能力与边界 |
| `layer` | string | 是 | 固定 `"L2"` |
| `tools` | array | 是 | 非空。`{name, why, optional?}`：`name` 是 L1 工具名（`^[a-z][a-z0-9_]*$`），`why` 说明为什么依赖它，`optional` 为布尔值；不重复。**L2 只声明依赖，不实现工具** |
| `templates` | array | 是 | 非空。`{id, title, description, sections:[{title, items:[string]}]}`；模板 id 唯一，sections / items 非空，同模板内 section 标题不重复 |
| `rules` | array | 是 | 非空字符串数组；结构化记录编制规则（人和工具读）；**运行时真正注入的是 `instructionsFragment`**，两者文案保持一致 |
| `instructionsFragment` | string | 是 | 必须**以 `marker` 开头**、`marker` 恰好出现 1 次、首尾无空白；apply 追加到 Agent instructions 末尾 |
| `marker` | string | 是 | 固定格式 `<!-- L2-PACK:<id>@<version> -->`（幂等标记） |
| `examples` | array | 是 | 非空。`{title, prompt, templates?:[templateId]}`；引用的模板必须存在 |

### 当前两个 pack

- **`doc-suite@0.1.0`（文档编制包）** — 3 个清单式中文模板：
  - `bid-proposal` 投标书（15 节）：封面 → 投标函 → 目录 → **第一章…第八章** → 评分项响应索引表 → 资格证明清单 → 报价表 → 落款声明；
  - `group-confirmation` 出团确认书（8 节）：行程、费用、集合、保险、退改、回执等；
  - `meeting-notice` 会议通知（7 节）：主题、时间地点、参会人员、议程、会前准备、回执等。
  - 8 条编制规则（不编造、评分项逐项可追溯、金额大小写一致、导出前自检、需人工复核等）；`tools` 声明 `file_export`、`file_read`、`notify_send`（`notify_send` 可选）。
- **`review-kit@0.1.0`（评审意见整理包）** — 可配置性示例：`review-summary` 评审意见汇总表 + `remediation-plan` 整改清单，6 条规则，同样声明三个 L1 工具。只验证/展示，未应用到任何 Agent。

## 4. CLI

环境变量：

| 变量 | 默认 | 说明 |
|---|---|---|
| `MOVO_BASE_URL` | `http://localhost:3000` | admin-api 所在 gateway |
| `MOVO_TOKENS` | `D:/movo-poc/poc/tokens.json` | 需含 `adminToken`（只用 admin 接口；不打印 token） |
| `MOVO_PACKS_STATE` | `scripts/capability-packs/dist/state.json` | 状态文件路径；selftest 可用临时路径 |

```powershell
$node = 'D:\develop\dsh\resources\runtime\primary-runtime\dependencies\node\bin\node.exe'
cd D:\movo-poc\movo

& $node scripts/capability-packs/apply.mjs validate                   # 校验全部 pack
& $node scripts/capability-packs/apply.mjs validate doc-suite          # 只校验指定 pack
& $node scripts/capability-packs/apply.mjs show doc-suite              # 打印 manifest 全文（JSON）
& $node scripts/capability-packs/apply.mjs apply --pack doc-suite --agent bid-desk --dry-run
& $node scripts/capability-packs/apply.mjs apply --pack doc-suite --agent bid-desk
& $node scripts/capability-packs/apply.mjs state --agent bid-desk      # 查看已应用 pack
```

- `--pack` 接受 pack id（按文件名/id 查找 `packs/*.json`）；`--agent` 接受 Agent 的 `key` 或 `id`。
- `--dry-run` 只 GET 最新配置并打印计划（allowlist 新增哪些、instructions 追加多少字符、将 PATCH 哪些字段），**不 PATCH、不 publish、不写 state**。
- 所有命令退出码 0 = 成功；校验/HTTP/读回失败非 0。
- 真实 dry-run 输出（本次交付前，bid-desk 初始状态为 publishedVersion=2、allowlist 5 项 = 4 个 bid_* + #18 的 external_search）：

```
pack: doc-suite@0.1.0 — 文档编制包（L2）
agent: bid-desk（f0bea50757194a48a2c139988b770250） publishedVersion=2 status=active
toolAllowlist: 5 → 8 项；新增 3：file_export, file_read, notify_send
instructions: 5615 → 6551 字符（+936），在末尾追加片段（marker: <!-- L2-PACK:doc-suite@0.1.0 -->）
  片段首行: <!-- L2-PACK:doc-suite@0.1.0 -->
将要变更的字段：toolAllowlist, instructions（随后 publish）
DRY-RUN：未执行 PATCH / publish，未写 state.json。
```

## 5. apply 行为：幂等、读回与并发

`apply` 顺序：

1. 读取并校验 pack；`GET /admin-api/api/business-agents` 找到 Agent（key 或 id），再 `GET .../{id}` 取**最新全量配置**（instructions、toolAllowlist、pages、flows、uiBindings、pluginIds…）。
2. **合并**到内存副本（纯函数，不改原对象）：
   - `toolAllowlist`：并集，保留全部原有项（如 4 个 `askai_http_bid_*` 与 #18 加的 `external_search`），只追加缺失的 pack 工具名；
   - `instructions`：若已含 `pack.marker` 则**不追加**；否则在末尾追加 `\n\n` + `instructionsFragment`。
3. dry-run：打印计划后退出。
4. 有变化时只 `PATCH` **变化的那几个字段**（有且仅有 `toolAllowlist`、`instructions`；不发送 pages / flows / uiBindings / pluginIds 等），再 `POST .../publish`。无变化 = no-op：**不 PATCH、不 publish**。
5. **读回校验**（GET Agent）：`instructions` 含 marker 且恰好 1 次、含完整 fragment；`toolAllowlist` 含所有 pack 工具且未丢任何原有项；`status === active`；`publishedVersion` 不低于本次 publish 结果；pages / flows / uiBindings / pluginIds 与初始读取一致（不一致只 WARN，不自动回退——并发修改不是本 CLI 改的）。校验失败会重读最新配置、重算计划并重试一次；仍失败报错退出，不降级。
6. 成功（含 no-op）后 upsert `dist/state.json` 的一条 `pack+agent` 记录。

并发与冲突：

- admin-api 的 PATCH / publish 目前**没有** `If-Match` / ETag 之类的乐观锁。本 CLI 每次先 GET 最新配置再合并，遇 409/412 或读回校验失败会重读重试一次；这能缩小并发窗口，**不能完全消除**两个管理员同时写 instructions 的竞态。
- 只写 `toolAllowlist` + `instructions`，并且 allowlist 取并集，可避免误删其它票加入的 `external_search` 等。
- 幂等验收：连续两次 `apply` 第二次输出 `APPLY OK（no-op）`，不 publish、不重复追加 marker（见 selftest）。

### `dist/state.json`

```json
{
  "schemaVersion": 1,
  "updatedAt": "2026-12-26T14:33:31.332Z",
  "applications": [
    {
      "pack": "doc-suite",
      "version": "0.1.0",
      "agent": "bid-desk",
      "agentId": "f0bea50757194a48a2c139988b770250",
      "publishedVersion": 3,
      "marker": "<!-- L2-PACK:doc-suite@0.1.0 -->",
      "tools": ["file_export", "file_read", "notify_send"],
      "instructionsFragmentChars": 934,
      "appliedAt": "2026-12-26T14:33:31.332Z"
    }
  ]
}
```

- 每个 `pack+agent` 只保留最新一条（upsert）；`state --agent <key>` 过滤输出。
- 这是**本机 apply 台账**，不是平台事实源；平台状态以 admin-api 读回为准。

## 6. 如何新增 / 修改 pack

1. 复制 `packs/doc-suite.json` 为 `packs/<new-id>.json`；改 `id`、`name`、`version`、`description`、`marker`（必须是 `<!-- L2-PACK:<new-id>@<version> -->`）与 `instructionsFragment`（以 marker 开头），再填 `tools` / `templates` / `rules` / `examples`。文件名必须与 id 相同。
2. `apply.mjs validate <new-id>`、`show <new-id>` 确认结构；`packErrors` 会拒绝未知字段、错误 marker、重复模板 id、空模板/空规则等。
3. 对目标 Agent 先 `--dry-run` 看 diff，再 `apply`，`state --agent` 核对记录。
4. 约定：版本 semver；模板 id / 规则尽量稳定；不在模板里写真实敏感数据，缺项用 `【待补充：…】`；`why` 说明依赖的 L1 工具；不要新增工具实现（L2 只编排 L1）。
5. **升级注意**：当前 apply 只按 marker 判断是否追加，**不会自动移除旧版本片段**。改 `instructionsFragment` 时须升 `version` + 改 marker；若要替换旧片段，先按 §8 撤销旧片段，再应用新版本；否则会新片段追加在旧片段后。`state.json` 只记最新记录，没有版本历史。
6. 多个 pack 可同时应用到同一 Agent：各用不同 marker，片段按 apply 顺序堆叠；selftest 只覆盖 doc-suite 的 live 应用。

## 7. 与 L1 插件工具 / `toolAllowlist` 的真实关系（已核实）

结论（按本票实际读到的工作区代码核实：HEAD `98a7460` + #18/#19/#20 尚未提交的改动；核实时间 2026-12-26T14:33Z）：

- **`toolAllowlist` 非空时只过滤平台编译出的工具**（external HTTP 如 `askai_http_bid_*`、internal 工具、delegate 等）。证据：`services/chat-api/app/dsh_runtime/profile/compiler.py` → `ModelProfileCompiler._apply_agent_tool_policy()` 只对传入的 compiled `tools` 按 `agent.tool_allowlist` 过滤。空 allowlist 对普通 compiled 工具 = 不限制；#20 当时正在改的 compiler.py 工作区版本新增了 `restricted` 语义：`config.restricted = true` 的 compiled 工具即使 allowlist 为空也不可见、必须显式点名。因此像 `external_search` 这样的平台工具，**必须在 allowlist 显式列出**（无论它最终是普通工具还是 restricted 工具）。
- **DSH 插件工具不受 `toolAllowlist` 过滤**：
  1. `services/chat-api/app/dsh_runtime/profile/plugins.py` → `filter_plugins_for_agent(plugins, agent)`：`pluginIds` 为空 → 返回全部 enabled 插件（向后兼容）；非空 → 只返回绑定的 installation；
  2. `services/chat-api/dsh/runtime-host/src/official-host/session-composer.mjs` → `enterpriseToolNames(modelProfile)`：先取按 allowlist 过滤后的 compiled profile 工具名，然后**无条件** `push(...skillTools, ...pluginTools, 'ask_user_question')`；插件 `tool_names` 来自 `modelProfile.plugins`；
  3. `#restrictEnterpriseSession` 用上述合并后的集合 `restrict({ allow })`。
- 因此：`bid-desk` 当前 `pluginIds: []` → 插件升级到 `movo-web-tools@0.2.0` 并启用后，`file_export` / `file_read` / `notify_send` 会**自动可见**，不写进 allowlist 也可见；`doc-suite` 仍把三者写进 `toolAllowlist` 是**可读性/依赖约定**（对插件工具无害，对以后若迁成平台工具也有声明），并可在 Agent 配置里直接看出这个 pack 需要哪些 L1 工具。
- `toolAllowlist: []` 的含义是「不限制平台工具」（restricted 工具除外）。对一个空 allowlist 的 Agent，本 CLI 按契约写入 `pack.tools` 后会把它变成**非空**白名单，只会放行这些名字 → 可能收窄平台工具；`plan` 会打印 WARN（bid-desk 原 allowlist 非空，不受影响）。给空 allowlist 的 Agent 应用前请确认或先补齐它原有的平台工具。
- 依赖现状（截至 2026-12-26T14:33Z 读 admin-api `GET /admin-api/api/dsh-plugins`）：集群里启用的仍是 `movo-web-tools@0.1.0`（3 个联网工具）。#19 的工作区改动已把插件包升到 `0.2.0`（`scripts/web-infra/plugin/package/package.json`）并在 `index.js` 注册了 `file_export` / `file_read` / `notify_send`；待 #19 完成上传 / verify / enable 后自动可见。这期间 allowlist / instructions 已按约定就位，instructions 的兜底是「工具不可用则如实说明，不假装已导出或已发送」。
- 0.2.0 源码里的真实契约（pack 的 `tools[].why` 按此写）：`file_export` 输出 `docx/pdf/xlsx/md` 并返回本桥 URL；`file_read(url)` 只读本桥 `/files/` 导出文件或公开 http(s) URL（**不读本地附件**，内网/回环地址被 SSRF 防护拒绝）；`notify_send` 需要 `channel`（webhook/feishu/wecom/dingtalk/email）与目标（`webhook_url` / `to`），未送达时 `ok:false`。pack 的规则要求「工具不可用或未送达时如实说明」。
- 若其它票继续改动 `compiler.py` / `session-composer.mjs`（如 #20），以最终代码为准重新核实本节，不要盲信旧结论。

## 8. 如何撤销

当前没有 `uninstall` 命令，需手工经 admin-api 修改后 publish（或日后在此加 CLI）：

1. `GET /admin-api/api/business-agents/{id}` 取最新配置。
2. `instructions`：删除**从该 pack 的起始 marker 到片段末尾**的内容（当前 apply 总把片段追加在文末）；如果后面还堆了其它 pack 的片段，则删到下一个 `<!-- L2-PACK:` 之前。删除后检查不残留 marker / 片段正文。
3. `toolAllowlist`：移除 `pack.tools` 中**不再被其它 pack 或原业务使用**的名字（`file_export` / `file_read` / `notify_send`）；**保留**原有 `askai_http_bid_*` 与其它票加入的 `external_search` 等。
4. 只 `PATCH` 这两个字段 → `POST .../publish` → 读回确认。建议提示：这些插件工具是否可见由插件启用状态与 pluginIds 决定，**不是**由 allowlist 决定；从 allowlist 删除只是配置记录清理，不会让插件工具消失（如确需隐藏插件，走插件停用/绑定管理）。
5. 从 `dist/state.json` 的 `applications` 删除 `pack+agent` 对应记录（否则 `state --agent` 仍显示已应用）。

## 9. 已知限制

- **没有平台侧 pack registry / 管理 UI**：当前是 repo 内 manifest + CLI，配置与状态随仓库/本机维护，换机器需同步；不提供版本兼容性解析、依赖解析、多 Agent 批量 apply。
- **L2 不提供新工具实现**，只编排 L1 工具与模板/规则/instructions；`rules` 是提示词层面的约束，运行时并不强制校验（不要把它当硬门禁）。
- `instructions` 是管理员字段（`MAX_INSTRUCTIONS = 20000`）；本 CLI 在 apply 前不检查合并后长度是否会超限，超出时由 admin-api 返回 4xx 并报错。
- 无乐观锁（见 §5），并发写同一字段仍有竞态；读回校验失败只重试一次。
- apply 幂等仅对「同 pack 同版本」有效；**升级/换版本不会自动替换旧片段**，也无 `uninstall` 命令。`state.json` 无历史、不是平台事实源。
- `--dry-run` 需要可用的 admin token + GET；它只做计划，不展示发布快照。
- L1 工具可用性不由本 CLI 检查：三个新文件名来自 #19（`movo-web-tools@0.2.0`）；插件未升级/未启用时 allowlist 里只是名字，instructions 会提示不要假装可用。
- 模板是通用大纲/清单，不构成法律、税务或投标合规意见；需人工复核。

## 10. 自检与证据

```powershell
# 语法
& $node --check scripts/capability-packs/apply.mjs
& $node --check scripts/capability-packs/selftest.mjs
# 校验全部 pack
& $node scripts/capability-packs/apply.mjs validate
# 离线纯函数 + CLI 自检（不碰 bid-desk）
& $node scripts/capability-packs/selftest.mjs --no-live
# 完整自检：真实 dry-run → apply（PATCH+publish+读回）→ 再 apply 必须 no-op
& $node scripts/capability-packs/selftest.mjs
```

默认日志：`D:\movo-poc\poc\t105-selftest\packs-selftest.log`（JSON 结果同目录 `packs-selftest.json`）；真实 apply 的读回摘要与日志：`D:\movo-poc\poc\t105-evidence\packs\`（`dry-run.log`、`apply.log`、`readback-before.json`、`readback-after.json`、`readback.json`、`readback-final.json`、`selftest.log`）。

> 本次交付实跑（2026-12-26T14:33Z）：`bid-desk` 由 publishedVersion **2**（allowlist 5 项：4 个 `askai_http_bid_*` + `external_search`）→ **3**（allowlist 8 项，新增 `file_export` / `file_read` / `notify_send`）；instructions **5615 → 6551 字符**（+936，marker 恰好 1 次）；pages / flows / uiBindings / pluginIds 未变；第二次 apply 为 no-op；selftest **52 passed / 0 failed**。具体以证据文件与 `packs-selftest.log` 为准。
