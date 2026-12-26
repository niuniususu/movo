# plugin-skills-bridge（T-0110b · GitHub #38）

把 **DSH 插件包自带的 Agent Skills**（`SKILL.md` + `references/` 等纯文本资产）桥接成 **MOVO ordinary Skill**，再并集绑定到业务 Agent 的 `skillIds` 并发布。全程只走现有 admin API，不改平台代码、不装 DSH 插件本体、不改运行中容器 env。

- 三个文件：`lib.mjs`（frontmatter 解析 / 发现 skills / 调 admin API 的共享模块）、`import.mjs`（导入并发布 MOVO Skill）、`attach.mjs`（绑定 Agent 并发布新 Agent 版本）。
- Node 24，零第三方依赖；默认 `base=http://localhost:3000`、admin 前缀 `/admin-api/api`、token 读 `D:/movo-poc/poc/tokens.json` 的 `adminToken`（可用 `--tokens` / `MOVO_TOKENS` / `--token` / `MOVO_ADMIN_TOKEN` 改；401 时可用同目录 `credentials.json` 自动重新登录，默认只改内存，`--save-token` 才写回）。

## 为什么桥接，而不是直接等 on-demand deferred

业务 Agent 的 DSH 编译器（`services/chat-api/app/dsh_runtime/profile/compiler.py`）把 skill 编进 `skillProfile.skills`，runtime-host 用 `AskaiSkillProvider` 注册给 `skill` 工具。桌面插件里的 skills 是另一套目录，不经过这个 provider，所以业务 Agent 看不到。

A 路是让 runtime-host 按需加载 DSH 插件（deferred plugins / deferred-plugin-skills）。**现状评估（T-0110b，只评估未启用）**：

- `movo-sandbox-manager-1` 的 `/v1/settings` 已返回 `runtime_mode: "on_demand"`、`plugin_idle_seconds: 900`（探针 `t110-evidence/skills-bridge-runtime-settings.json`）。
- 但 `app/execution_isolation/runtime_policy.py::uses_on_demand_runtime()` 要求 **chat-api 进程 env** 同时有非空的 `MOVO_SANDBOX_MANAGER_URL` 与 `MOVO_SANDBOX_MANAGER_TOKEN`，并且能 `GET /v1/settings` 成功。当前 chat-api 进程里这两个值长度都是 0（`MOVO_SANDBOX_MANAGER_URL` 在 compose 里默认空串；token 只写进了 `/run/askai-secrets/runtime.env`，chat-api 进程并未加载 → 需要 compose 注入 env 后重启/重建 chat-api）。profile 探针也证实 `onDemandRuntime=false`。
- 因此现在编译结果：`plugins` 仍含 `movo-web-tools`，没有 `deferred_plugins`；插件工具是常驻的。若 lead 要启用 A 路：给 chat-api（及 runtime-host）设置 `MOVO_SANDBOX_MANAGER_URL=http://sandbox-manager:8300`（compose 服务名/端口以实际网络为准）并以 secrets 注入 `MOVO_SANDBOX_MANAGER_TOKEN`，重建容器后验证 `uses_on_demand_runtime()==true`。**风险**：一旦 `conversation && on_demand && selected_plugin 为空`，`compiler.py` 会把 `plugins` 置空、全部插件进 `deferred_plugins`（runtime-host 改为按需起 sandbox 容器调用工具，`deferred-plugin-skills.mjs` 才提供 deferred skill）。会改变现有业务 Agent 的插件工具可见性/时延，需要回归 E2E；**本次没有启用，也不建议在桥接可用的情况下贸然开。**
- B 路（本目录）不需要任何 env 改动：Skill 是 MOVO 的一等资产，经 admin API 发布/绑定后再编译，不依赖 deferred runtime。

## 支持哪些插件 skills 格式

- **发现规则**：扫描插件包目录（`--plugin <dir>`，或 `--from-desktop <包名>` → `<desktop>/node_modules/<包名>`，`--node-modules` 可改根目录）下所有 `SKILL.md`，其所在目录即一个 skill；跳过 `node_modules/.git` 等，跳过符号链接；若 skill 目录内出现嵌套 `SKILL.md`（如 `references/` 示例），只保留最外层。
- **Agent Skills 约定 / YAML frontmatter**：`name`（缺省用目录名）、`description`（缺省取正文首段），另保留 `license`、`compatibility`、`metadata`、`allowedTools`/`allowed-tools`；支持 `|` / `>` 块标量、引号与嵌套 map。正文（去掉 frontmatter）写进 MOVO Skill 的 `skillMarkdown`，原始 frontmatter 存在 `config.skillMd`。
- **资源文件**：只收 `references/`、`scripts/`、`assets/` 下的 **UTF-8 纯文本**（MOVO `skill_directory` 白名单）；`SKILL.md` 一定会进 package。单个 ≤8 MiB，总 ≤16 MiB，最多 1000 个；二进制/非 UTF-8/符号链接/其它目录会被记入 `skipped` 或 `ignoredRootFiles`，不会上传。`scripts/` 不会被平台自动执行（除非 Agent 有执行授权，默认 `execution_access` 允许，但演示 skill 没放脚本）。
- **不支持的**：二进制附件、`requirements.txt`/`package.json`/`apt-packages.txt`（会触发环境依赖）；`dsh.skillsDir` 仅作为元数据记录，实际仍全目录扫描（`dsh-expert` 的 `dsh` 只有 `bundle/client`，无 `skillsDir`，skills 在 `data/experts/**/skills/**` 下）。依赖桌面 DSH 专属工具（如 `office_status`/`office_render`）的 skill 即使正文导入也缺少工具，建议选纯文本/纯方法的能力（本次选 `dsh-expert@0.5.34` 的 `analytics-reporting` 与 `marketing-review`，后者自带 2 个 references 文件）。

## 用法

先看插件里有什么（不写任何东西）：

```powershell
$node = 'D:\develop\dsh\resources\runtime\primary-runtime\dependencies\node\bin\node.exe'
& $node scripts/plugin-skills-bridge/import.mjs --from-desktop dsh-expert --list
```

导入（幂等；`--out` 写映射 JSON）：

```powershell
& $node scripts/plugin-skills-bridge/import.mjs --from-desktop dsh-expert `
  --skill analytics-reporting --skill marketing-review `
  --out D:\movo-poc\poc\t110-evidence\skills-bridge-map.json
```

- 也可 `--plugin <任意插件目录>`、`--all`（导入全部）、`--dry-run`（只打印计划）、`--scenario "<何时用>"`（映射到 MOVO `scenario`，默认新建为空、更新保留现值）、`--release-notes`、`--force`（强制重传资源）、`--force-name`（允许覆盖同名但非本桥接创建的 ordinary Skill）。
- 映射：`name → name`、`description → description`（≤1000 字）、正文 → `skillMarkdown`，并在 `config.pluginSkillsBridge` 写 marker（plugin / 包版本 / skill 源相对目录 / 源与资源摘要）。**幂等**按 marker 匹配（找不到再按同名 ordinary skill；同名无 marker 需 `--force-name`）；元数据/资源摘要无变化就不 PUT / 不上传 / 不 publish。
- 发布：新建是 ordinary 草稿（`enabled=false`）→ `PUT` 期望状态 → 逐文件 `PUT /skills/{id}/files/{path}` → `POST /skills/{id}/publish`（`1.0.0` 起，之后 patch+1，写不可变 release）→ `PATCH /skills/{id}/enabled {enabled:true}`。绑定只能用已发布 Skill 的版本。
- 只写本桥接拥有的字段：`config.pluginSkillsBridge` 之外的 `config` 键保留；会先 GET 最新文档再写。

绑定 Agent（并集、只 PATCH `skillIds`）：

```powershell
& $node scripts/plugin-skills-bridge/attach.mjs --agent t106-e2e-pipeline `
  --map D:\movo-poc\poc\t110-evidence\skills-bridge-map.json --dry-run
& $node scripts/plugin-skills-bridge/attach.mjs --agent t106-e2e-pipeline `
  --map D:\movo-poc\poc\t110-evidence\skills-bridge-map.json --out D:\movo-poc\poc\t110-evidence\skills-bridge-attach.json
```

- `--map` 读 import 输出的 `skills[].skillId`，或直接 `--id <skillId>`（可重复）；`--agent` 可传 key 或 id（默认值见 `--help`）。**先只绑测试 Agent**（`t106-e2e-pipeline`，id `160eaf7427e443c0a3367e0616c3d01a`），不要动生产 Agent。
- 行为：GET 最新 Agent 配置 → `skillIds` 取并集（保留原顺序，新 id 追加）→ 只 `PATCH /business-agents/{id}` 的 `skillIds`（局部合并，不动 `defaultSkillId`、`instructions`、`toolAllowlist`、`pluginIds` 等）→ 若 skillIds 有变化或 pin 过期，`POST /business-agents/{id}/publish` 写新版本（admin-api 会把每个绑定 Skill 的最新发布版写进 `skill_pins`）。已有全部 id 且 pin 都是最新 → 不 PATCH、不 publish（幂等，`result="unchanged"`）。`--dry-run` 只读。
- 其它选项：`--out`、`--base-url`、`--admin-prefix`、`--token`、`--tokens`、`--save-token`、`--help`（完整列表）。

## 验证证据（T-0110b 真跑）

均在 `D:\movo-poc\poc\t110-evidence\`（脚本可复跑；`skills-bridge-*.json/log`）：

| 步骤 | 结果 |
|---|---|
| 导入 `analytics-reporting` | skillId `4484756b893f416ea5178768340348f3`，`1.0.0`，enabled，无资源 |
| 导入 `marketing-review` | skillId `88c0f3bdf6934e11bf0d0ec04894fbed`，`1.0.0`，enabled；package = `SKILL.md` + `references/marketing-copy-playbook.md`（26,500B）+ `references/marketing-report-template.html`（5,551B），digest `358981246b0c9fe7…` |
| 重跑 import | 0 改动（幂等） |
| attach `t106-e2e-pipeline` | pv 2 → 3；`skillIds` `[]` → 两 id；两 pin 均 `1.0.0`；`defaultSkillId` 仍为空，其它字段不变（校验 `skills-bridge-readback.json` 18/18） |
| 重跑 attach / dry-run | `unchanged`，pv 不变（幂等） |
| chat-api 编译 profile | `skills-bridge-profile.json` 10/10：`skillProfile.skills` 两项（`analytics-reporting-c8127ca8ce` 9,153 字符、`marketing-review-93d3f4fa87` 537 字符 + bundle archive base64），`onDemandRuntime=false`，再带插件时 `plugins=[movo-web-tools]`、无 `deferredPlugins` |
| **真实模型会话（单个 marketing-review）** | `skills-bridge-chat-marketing.json`：25.0s，`run.completed`；`skill.selected` = marketing-review（org，automatic）；`skill_resource_read` 读到 332 行 playbook 且无 failed item；最终回答引用 playbook 规则编号 |
| **真实模型会话（两个 skill）** | `skills-bridge-chat.json`：32.7s，`run.completed`；两个 skill 均被自动 `skill.selected`；模型在最终回答中列出两者并按方法作答。**同时暴露一个平台限制**：`skill_resource_read` 只读“最近一次调用的 skill”的资源（`skill-resource-tool.mjs` 的 `invocations.current(sessionId)`）；该会话最后调用 `analytics-reporting`（无资源），之后模型读 `marketing-review` 的 playbook 被拒（`Skill has no package resources: analytics-reporting-…`，共 3 次）。这是多 skill 同会话的既有缺陷，不是桥接数据错误；单独加载 marketing-review 时资源读取成功。 |

证据脚本：`skills-bridge-api-verify.mjs`（独立读回校验）、`skills-bridge-profile-probe.py`（容器内编译 profile，不产生真实会话）、`skills-bridge-chat-probe.mjs`（真实 NDJSON 流 + `GET /chat/messages/{id}/events` 读回）、`skills-bridge-runtime-settings-probe.py`、`skills-bridge-summarize.mjs`。复跑真实会话：`node D:\movo-poc\poc\t110-evidence\skills-bridge-chat-probe.mjs --out-prefix skills-bridge-chat-marketing --expect marketing-review --prompt-file ...`（需先刷新 `userToken`：`skills-bridge-refresh-user.mjs`）。

## 撤销

1. **只解绑**：GET 最新 Agent → `PATCH /admin-api/api/business-agents/{id}` 传 `{ "skillIds": [去掉目标 id 后的列表] }` → `POST /business-agents/{id}/publish`。不要用旧 version 回滚来“撤销”（会连其它改动一起回退）。`attach.mjs` 只做并集，不提供移除。
2. **删除导入的 Skill**：确认已无 Agent 绑定后 `DELETE /admin-api/api/skills/{id}`（同时清 `skill_packages`）。旧 Agent 版本快照里仍会留 pin 记录，不影响新版本；如需彻底请先发一版移除绑定的 Agent 版本。
3. marker 在 `skill.config.pluginSkillsBridge`；不在 `skillIds` 里但想复用的旧同名 skill 不会被自动删除。

## 限制与后续

- 平台限制 1：多 skill 同会话时 `skill_resource_read` 只读当前 active skill 的资源；若要可靠读较早 skill 的 references，目前拆成单 skill 会话，或由 lead 改 `skill-resource-tool.mjs`（让 `path` 支持 `<compiledSkillName>/references/...` 或增加 `skill` 参数——模型其实已经尝试过带前缀的 path）。本次未改平台代码。
- 平台限制 2：`analytics-reporting` 本身没有 package（只有 `SKILL.md`），`AskaiSkillProvider.hasResourceBundles()` 为 true 时工具仍全局注册；模型对它调 `skill_resource_read` 必然报 “no package resources”，属正常但提示不友好。桥接可加 `--scenario` 写清“无资源，直接按正文方法”，或在 instruction 里避免让它读不存在的 references。
- 本次只导入 2 个 `dsh-expert` 的纯文本/资源方法类 skill 做演示；`dsh-office-kit` 的 `office-documents` 依赖 `office_status`/`office_render`（MOVO 未装），不宜直接导入。其余桌面插件（image-gen、builtin-browser 等）未导入。
- `import.mjs` 不去重同一 skill 的跨插件同名冲突（预校验报错，需 `--force-name` 明确认领）；不处理插件版本升级的迁移（marker 变了会新建另一条 skill，旧 skill 需人工解绑/删除）。
- 这条桥接只解决“DSH 插件自带 skills 的文本资产能被业务 Agent 用上”；DSH 插件工具本身仍由 `pluginIds` 绑定，不因导入 skill 而安装。
