# DSH 插件能力位 → MOVO 落点清单（#37 / T-0110a，父规格 #36）

> 只读调研 · 2026-12-27 · MOVO `feat/business-agents` @ `db7a553` · 证据 JSON：`D:\movo-poc\poc\t110-evidence\plugin-survey.json`
> 未安装/运行任何第三方插件，未改平台代码/数据，未 commit。除注明「实测」外均为源码/元数据静态证据。

## 0. TL;DR

1. **MOVO 目前真正可用的是「插件 server 工具」**：4 个 org 插件全部 `availability.status=verified`（`invocation_verified`），各有 2/3/3/5 个工具。`pluginIds` 非空=只绑定选中插件，工具名自动进 allow（`session-composer.mjs:29`）；`tool_allowlist` 不过滤插件工具。
2. **插件 skills 有 UI 与解析代码，但运行时缺 provider**：`skill-turn-selection.mjs` 能解析 `dsh_plugin_skill:`，`selectable-skills` 接口与输入框选择器都在；但 `skills.registerProvider` 只被 `askai-skill-provider.mjs`（skillProfile）和 `deferred-plugin-skills.mjs`（deferredPlugins）调用，非 deferred 的 `modelProfile.plugins[].skills` 无人注册 → 选中会撞 `kernel-runtime.mjs:389-398` 的校验。当前 4 个 org 插件的 `skills/commands/mcpServers/modelProviders` 全为 0，无实证样本。
3. **deferred 路径（工具+skills+resources）休眠**：`compiler.py:105` 只在 `conversation && on_demand && selected_plugin is None` 时产出 `deferred_plugins`；`uses_on_demand_runtime()` 需要 chat-api env `MOVO_SANDBOX_MANAGER_URL` + `MOVO_SANDBOX_MANAGER_TOKEN`，实机两值均空 → `on_demand=False`。
4. **clientModules/webRoutes 走「隔离 iframe」而非搬 DSH Web UI**：`ConversationPluginViews.vue` → `launchDshPluginUi` → `PluginUiDrawer.vue`（iframe sandbox）。`dsh-a2ui@0.7.1` 带 1 个 clientModule（`conversationView:false`）是当前样本。`modelProviders` 与插件自带 `mcpServers` **未消费**；MCP 目前只有工具中心手动登记 `type=mcp` 另一条路。
5. **桌面 35 个带 `dsh` 元数据的包里 17 个在启用 bundles 中**；多数是 client-only UI（9 个）或 mnemon 依赖子包（8 个）。有真实 server 工具且是业务向的：`dsh-expert`(4 tools+115 skills)、`dsh-image-gen`(8 tools)、`dsh-mnemon`(19 tools)、`@nanmicoder/dsh-agent-teams`(14 tools)；但分别卡在 subagent/凭据/宿主配置 → 需桥接。`dsh-builtin-browser` 有 `dsh.desktop.main` → 仅桌面。
6. **npm 30 个候选**：9 个工具面可直接装（Excel×2 / PDF reader / llm-vision / OCR / TTS / image-gen / sqlite / sql），17 个需桥接或凭据，3 个仅桌面，1 个版本不兼容。优先从 Excel、PDF 两个低风险工具试点。

## 1. 方法与网络限制

- 桌面扫描：`C:\Users\28680\.dsh\profiles\desktop\node_modules`（含 `@scope/*`），读 `package.json` 的 `dsh` 字段、`cordis.patch.yml`、SKILL.md、入口/全包 JS 的 `tools.register / skills.register / commands.register / web.register / llm.registerAdapter` 调用与工具名字符串。**35 个带 dsh 元数据的包**，启用依据 profile `dsh.profile.bundles`（17 个）。`dsh-doc` 未安装。
- npm：**代理 `127.0.0.1:7890` 未监听（连接被拒），直连 `registry.npmjs.org` 成功**。用 Python 3.12 urllib 跑 38 个搜索词（mcp/表格/飞书/文档/浏览器/ocr/语音/日历/审批/日程/邮件/图表/数据库/sqlite/搜索/爬虫/pdf/excel/word/webhook/notification/keywords:dsh/dsh-plugin 等），去重 788 个包（DSH 相关约 626 个）。挑 30 个高价值候选，**下载 tarball 到 `_work/npm_pkgs/` 静态检查**（package.json、patch、SKILL.md、全部 JS 的 register 调用与工具名），**未执行插件代码、未安装**。
- 局限性：30 个是筛选后的样本，不是 788 个全审；静态扫描可能漏掉动态注册；「可直接装」只表示工具面静态证据满足，不等于端到端已验证；`engines` 不匹配未必被 MOVO 拒绝——`release_compatibility.py` 只看 `dsh.compatibility.dshReleases`，不看 engines，需实测；授予凭据/设置类插件配置面未验证。
- 复核：全部原始扫描在 `D:\movo-poc\poc\t110-evidence\_work\`（`dsh_meta.json`、`plugin_rows.json`、`desktop_skill_counts.tsv`、`npm_evidence.partial.json`、`npm_all_js_probe.json`、`npm_pkgs/`），admin 原始回包 `_tmp_admin_plugins.json`。

## 2. MOVO 当前插件能力位（现状 + 证据 + 条件）

| 能力位 | 现状 | 证据（只读核实） | 启用条件 / 缺口 |
|---|---|---|---|
| 插件 server 工具 | **可用（实测）** | `compiler.py:92-96,144-148` → `payload['plugins']`；`profile/plugins.py` 按 `installation_id` 过滤（`pluginIds` 空=继承全部启用）；`tools.py`/`compiler.py:_apply_agent_tool_policy` 的 allowlist 不过滤插件工具；`session-composer.mjs:29,118-119` 把 `plugin.tool_names` 并入 allow，`eligibleEnterpriseTools` 过滤需 workspace 的工具 | 无需额外 env；`availability.status=verified` 且工具实际注册；需要 workspace 的工具被剔除（目前 4 个插件 `workspace_required_tools=[]`） |
| 插件 skills（非 deferred 插件） | **半通：解析/选择器在，provider 缺位** | `skill-turn-selection.mjs:7-22` 解码 `dsh_plugin_skill:<id>:<base64url>`；`kernel-runtime.mjs:389-398` 要求 `ctx.skills.list()` 中同 provider/source；源码全扫仅 `askai-skill-provider.mjs` 与 `deferred-plugin-skills.mjs` 调 `skills.registerProvider`；`session-composer.mjs:32-36` 仅当 `skillProfile.skills` 或 deferred 有 skills 才加 `skill` 工具 | **缺口**：为 `modelProfile.plugins[].skills` 注册 provider（或在 host 合并进 skillProfile）。否则选中会抛「selected plugin Skill is not provided…」 |
| 插件 skills（deferred） | **休眠** | `registerDeferredSkills` 注册 provider `movo-deferred-plugins`（`deferred-plugin-skills.mjs`）；`kernel-runtime.mjs:200-208` 仅对 `modelProfile.deferredPlugins` 注册；`compiler.py:99,105` `on_demand` 条件；`runtime_policy.py::uses_on_demand_runtime()` 需 env + `/v1/settings` 返回 `runtime_mode=on_demand`；`docker inspect movo-chat-api-1` 两 env 为空 | 配 chat-api env `MOVO_SANDBOX_MANAGER_URL/TOKEN` 并重启（属 #38/运维决策，本票不改）；**当前部署不产生 deferred_plugins** |
| 插件 commands | **链路存在，无样本** | `plugin-command-selection.mjs` + `kernel-runtime.mjs:431-453 executePluginCommand`；`plugin_command_selection.py`（`dsh_plugin_command:`）+ `selected_plugin_scope.py`；`selectable-commands` 端点（`endpoints/dsh_plugins.py:109`）；当前 4 插件 `commands=[]` | 同 plugins 行携带 commands；deferred 时来自 deferredPlugins；未实测 |
| deferred 插件工具 | **休眠** | `deferred-plugin-tools.mjs`（`deferred-plugin:` 前缀，独立隔离 runtime）；`compiler.py:105-109`；同 on_demand 条件 | 同 on_demand；开启后行为（按需沙箱调用）需回归 E2E |
| clientModules / webRoutes | **可用（独立 iframe）** | `ConversationPluginViews.vue:61-71` 判断 enabled/execution_allowed/clientModules/availability；`launchDshPluginUi` → `POST /askai-api/api/dsh-plugins/personal/{id}/ui-launch` → `PluginUiDrawer.vue` `<iframe sandbox="allow-scripts allow-same-origin allow-forms allow-downloads">`；`pluginUiSurface.ts`；AGENTS.md 不把 `dsh-client-ui-*` 跑自有前端。实测 `dsh-a2ui` clientModules=`[{id:dsh-a2ui,conversationView:false}]` | 插件需有 clientModules/webRoutes + 执行权限；`conversationView:true` 的对话内嵌路径未实测 |
| plugin modelProviders | **未消费** | runtime-host grep `modelProviders` 仅 capability snapshot/installer/user-web 展示；不进 modelProfile；模型来自 admin `ModelCatalog.resolve` + `admin_model_instances`（`compiler.py:77+`） | — |
| 插件自带 mcpServers | **未消费** | runtime-host 无消费代码；`profile/plugins.py` 未把它复制进 profile；`profile/tools.py:183-184,298` + `services/external_tools.py` 是**工具中心手动登记** `type=mcp`（`StreamableHttpMcpClient/discover_mcp_tools/_mcp_jsonrpc`） | 「手动登记 MCP」≠「插件 mcpServers 自动透传」；后者需桥接（如 `@deepseek-ai/dsh-mcp-client` 行 config） |
| 插件设置页/凭据 | **未确认** | 多数候选把账号/密钥放在插件设置页（client 注入 `dsh-client-ui-settings`）或 `cordis.patch.yml` config；MOVO 只有 iframe 插件 UI 通道 | 装需要凭据的插件前要确认配置注入与密钥存放面 |
| 上传/验证 | **可用** | `services/admin-api/app/api/routes/dsh_plugins.py` 代理 upload（multipart file，100MiB 上限）→ `/verify` → enable → availability；`plugin_management/installer.py` 检查 package/runtime/session/invocation + `workspace_required_tools`；`release_compatibility.py` 只按 `dsh.compatibility.dshReleases`；preflight 拒非固定版本 npm spec | 无 archive 的 manual 插件也可 verified（dsh-a2ui `source=manual`） |

**已装 4 个 org 插件（admin `/admin-api/api/dsh-plugins` 实测）**

| 插件@版本 | 工具（plugin.tool_names） | skills/commands/mcpServers/modelProviders | clientModules | availability |
|---|---|---|---|---|
| dsh-a2ui@0.7.1 | a2ui, a2ui_catalog | 0 / 0 / 0 / 0 | 1 个（id dsh-a2ui，conversationView:false），source=manual | verified / invocation_verified / checks 全 true / workspace_required=[] |
| movo-poster-mock-tools@0.3.0 | poster_generate, poster_open_form, poster_parse | 0 / 0 / 0 / 0 | 0 | 同上 |
| movo-travel-tools@0.2.0 | travel_plan_form, travel_save_roadbook, travel_search | 0 / 0 / 0 / 0 | 0 | 同上 |
| movo-web-tools@0.2.0 | file_export, file_read, notify_send, ocr_image, web_extract | 0 / 0 / 0 / 0 | 0 | 同上 |

> 注：admin 的 `availability.capabilities` 里 `webRoutes`（3）、`remoteEndpoints`（37）、`rows`（1）对 4 个插件返回完全相同的值，疑似运行时基线快照；上表只采信 plugin-specific 的工具名与 clientModules。4 个插件均 `enabled=true`、`scope=organization`（3 个 `source=upload` 有 archive_id，dsh-a2ui `source=manual`）。

## 3. 桌面本机已装插件（35 个有 dsh 元数据的包）

能力位来自 package.json `dsh` 字段；「注册」来自入口/全包 JS 静态扫描。判定：`仅 UI`=client-only 或纯桌面宿主；`需桥接`=有可复用工具/技能但依赖 DSH 宿主服务或需补能力位；`不优先`=与 MOVO 现有能力重叠或风险大。

| 包@版本 | 启用 | 能力位（dsh 字段） | 注册（源码证据） | MOVO 判定 |
|---|---|---|---|---|
| @linxin666/dsh-client-ui-skill-explorer@0.4.26 | 是 | bundle+client（engines dsh≥0.3.0-rc.1） | 无 register | 仅 UI（技能中心面板） |
| @liustack/modsearch@5.10.17 | 是 | bundle+client(immediately) | tools.register×2：x_search, read_page；web.register×2（search/fetch provider）；1 SKILL | 工具可评估，但与原生 web_search/web_extract 重叠且改 Web provider → 不优先 |
| @max-null/dsh-node-appearance@0.11.2 | 否 | bundle+client | 无 | 仅 UI |
| @michengai/dsh-codex-ui@2.4.26 | 否 | bundle+client（manifestVersion 1） | 无 | 仅 UI |
| @michengai/dsh-skills-manager@1.5.15 | 是 | bundle+client（manifestVersion 1） | tools.register×1：create_skill；skills.registerProvider×2（本机 DSH_HOME 外部 skills） | 有 server 工具但服务本机 DSH 安装 → 不适用 |
| @nanmicoder/dsh-agent-teams@0.1.34 | 是 | bundle+client | tools.register×1 → 14 个 agent_teams_*；commands.register×2 | 有 server 工具，依赖 DSH session/subagent/team → 需桥接，不优先（与 MOVO 团队/Job Hub 重叠） |
| billion-context@0.1.219 | 否 | bundle+client | tools.register×1、commands.register×4、mcpServers 提及 25、补丁动 compaction/llm/preset | 高风险，不优先 |
| dsh-agent-board@1.9.0 | 否 | bundle+client | tools.register×16：task_list/context/claim/resolve/verify/archive/cancel/update/create/decompose/terminate/arbitrate/intervene… | 有 server 工具但与 MOVO Job Hub 重叠 → 不优先 |
| dsh-better-display@0.4.2 | 否 | bundle+client | 无 tools；1 SKILL | 仅 UI |
| dsh-better-sidebar@0.35.1 | 是 | bundle+client（manifestVersion 1） | tools.register×1：sidebar_open；2 SKILL | DSH 桌面 UI 专属 → 仅 UI |
| dsh-builtin-browser@1.2.2 | 是 | bundle+client+**desktop.main**（./desktop-bridge/main.mjs） | dsh_browser_* 69 个名字；tools.register×2；3 SKILL；README：需可控 host-provided sidebar | **仅桌面**（desktop bridge + 宿主浏览器），不可直接装 MOVO |
| dsh-claude-style@0.23.5 | 否 | bundle+client（engines dsh≥0.2.2-rc.3） | 无 | 仅 UI |
| dsh-compact-layout-bslab@0.2.3 | 否 | bundle+client | 无 | 仅 UI |
| dsh-context@0.95.3 | 是 | bundle+client | 无 register 匹配（README：context dashboard + command，Web） | 仅 UI |
| dsh-cost-meter@1.9.117 | 是 | bundle+client | llm.registerAdapter×2、web.registerSearchProvider×1；费用/配额 UI | 面向 DSH 模型计费/provider，不迁移 |
| dsh-expert@0.5.34 | 是 | bundle+client | tools.register×4：list_t_experts, summon_t_expert, summon_t_experts, fetch_expert_assets；skills.registerProvider×1；**115 个 SKILL.md**（README：22 类/641 专家，子代理） | 高价值知识库，但依赖 subagent/云资产 → 需桥接（或按 #38 只导入纯文本 skill） |
| dsh-htmlppt-editor@1.2.0 | 是 | bundle+client | 无 register；1 SKILL | 仅 UI |
| dsh-image-gen@0.13.0 | 是 | bundle+client | tools.register×8（generate_image(s)/edit_image/decompose_image_layers/find_inspiration/canvas_state/view_canvas 等）；llm.registerAdapter×3；1 SKILL | 与 npm 0.15.0 同源；需 provider 凭据 + attachments → 需桥接 |
| dsh-live-compact@1.3.0 | 是 | bundle+client | tools.register×1：live_compact_context；commands.register×1：live-compact | DSH 会话压缩专用，不迁移 |
| dsh-mattpocock-skills-deck@1.9.0-beta.33 | 是 | bundle+client | skills.registerProvider×1；**54 个 SKILL.md**（bundled-skills + -zh）；另有 ./tools 导出的 deck 工具 | 工程流程类 skills；非业务，但可作插件 skill 桥测试样本 |
| dsh-mnemon@0.5.68 | 是 | bundle+client | tools.register×19（mnemon_recall/remember/runtime_memory/document_*/memory_bodies/view_route 等）；commands.register×1；带 8 子包 | 完整记忆套件，需 provider/数据层配置 → 需桥接，后置 |
| dsh-mnemon-source-documents@0.6.13 | 否 | client 元数据 | 无 register | mnemon 依赖子包，不单独评估 |
| dsh-mnemon-source-memory-spaces@0.5.41 | 否 | client 元数据 | 无 register | 同上 |
| dsh-mnemon-source-runtime@0.5.30 | 否 | client 元数据 | 无 register | 同上 |
| dsh-mnemon-source-skills@0.6.2 | 否 | client 元数据 | 无 register | 同上 |
| dsh-mnemon-strategy-auto-capture@0.5.10 | 否 | bundle | 无 register | 同上（策略子包） |
| dsh-mnemon-strategy-general@0.5.8 | 否 | bundle | 无 register | 同上 |
| dsh-mnemon-strategy-light-context@0.5.10 | 否 | bundle | 无 register | 同上 |
| dsh-mnemon-strategy-scoped@0.5.10 | 否 | bundle | 无 register | 同上 |
| dsh-office-kit@0.6.0 | 否 | bundle+client | tools.register×1（office_status/convert/recalculate/render 名字）；skills.registerProvider×1；**6 个 SKILL.md** | 文档办公高价值；未启用 + 需 Python/LibreOffice → 启用前评估/桥接 |
| dsh-ops@0.4.1 | 是 | bundle+client | tools.register×6：bash/read/result/run_code 等；多导出子包 | 宿主 shell/文件工具，权限面大且与 MOVO 容器工具冲突 → 不迁移 |
| dsh-prompt-enhance@0.3.6 | 是 | bundle+client（engines dsh≥0.1.1-rc.2 <0.3.0） | commands.register×1：/prompt-enhance（走 DSH harness llm） | 桌面命令；不在 MOVO 复用 |
| dsh-streamfold@0.7.19 | 否 | bundle+client（compatibility 含 0.3.0-rc.2） | 无 | 仅 UI |
| dsh-thinking-panel@0.2.7 | 否 | bundle+client | 无 | 仅 UI |
| dshmarket@1.88.3 | 是 | bundle+client | skills.registerProvider×1（action card）；commands.register×1：find-plugin | DSH 插件市场自身，仅桌面 |

> `dsh-prompt-enhance` 的 engines 上限 `<0.3.0` 与当前 0.3.0-rc.2 不符却仍在启用 bundles 中，`release_compatibility` 只看 `dshReleases` —— 说明 engines 不是硬门槛，安装前应实测。
> 另有 13 个带 dsh 名字但无 dsh 元数据的 helper 依赖（@dsh-ops/bash-win32-x64、dsh-log、9 个 dsh-mnemon-provider-*、dsh-mnemon-strategy-default-three-tier、dsh-plugin-update），未列入本表。

## 4. npm 市场候选（30 个，按价值筛选）

### 4.1 工具面可直接装（9）

| 包@版本 | 工具/技能证据（静态） | 依赖 / engines | 落点 |
|---|---|---|---|
| @helibeiqi/dsh-excel-kit@0.1.1 | tools.register×3：excel_describe, excel_filter, excel_pivot；0 skill | xlsx/sax/yauzl/lodash；node≥18 | 直接 → 插件工具（**首选试点**） |
| dsh-excel-chat@0.47.2 | 27 个 excel_* 工具（read/profile/operate/pivot/insight/task/undo…）；0 skill | exceljs/fflate；node≥24.9 | 直接 → 插件工具（二期，工具面大） |
| dsh-pdf-reader@0.2.0 | tools.register×3：pdf_scan, pdf_read_page, pdf_render_region | 0 deps；node≥20 | 直接 → 插件工具 |
| dsh-llm-vision@0.3.2 | tools.register×3：describe_image, extract_text, llm_vision_check | schemastery；node 22.19+/24 | 直接 → 插件工具（需视觉 endpoint 配置） |
| @marecgents/dsh-tool-ocr@1.0.2 | tools.register×1：ocr（DeepSeek OCR API） | 0 deps；engines 覆盖 0.3.x | 直接 → 插件工具（与现有 ocr_image 并存/择优） |
| dsh-whale-tts@0.6.2 | tools.register×3：tts_synthesize, tts_list_voices, tts_status | schemastery；node≥24.9；dsh≥0.2.1-rc.4 <0.4 | 直接 → 插件工具（需 provider key） |
| dsh-image-gen@0.15.0 | tools.register×15：generate_image(s), edit_image, decompose_image_layers, find_inspiration, canvas_state, view_canvas, generate_video… | undici；node 22.19+/24 | 直接 → 插件工具（provider 凭据 + attachments） |
| @cxxl/dsh-sqlite@0.3.2 | sqlite_query/exec/tables/export/import/remove_db | 0 deps；node≥22.5（内置 node:sqlite） | 直接 → 插件工具 |
| dsh-sql@0.9.6 | sql_list, sql_health, sql_schema, sql_query, sql_exec, sql_stats | mysql2/pg；dsh≥0.2.2-rc.3 | 直接 → 插件工具（先只读） |

### 4.2 需桥接 / 需凭据 / 需实测（17）

| 包@版本 | 工具/技能证据（静态） | 依赖 / engines / 前置 | 判定 → 落点 |
|---|---|---|---|
| dsh-ppt@1.3.5 | 13 个 ppt_* 工具（create/edit/undo/check/render/data/themes/templates/absorb/import/from_office/cite/remotion）；dsh-ppt skill（12 文件） | npm deps 7；dsh≥0.2.2-rc.3，node 24 OK；**工具需先加载 skill** | 桥接 → 先补非 deferred 插件 skill 注册，再插件工具 |
| dsh-word-master@0.5.0 | word_* 工具 + ppt_render 等；4 个 SKILL.md；**dsh-agent-preset** 预设装配 | Python 3.10+ / LibreOffice；node≥22 | 桥接 → 插件 skill（MOVO 不消费 agent preset） |
| @deepwhale-cn/dsh-pdf-kit@0.1.3 | 1 个 skill + Python/PyMuPDF CLI（问答式） | engines dsh<0.3.0 **不覆盖** 0.3.0-rc.2 | 桥接 → skill + Python，需实测 |
| dsh-pdf-tools@0.1.0 | tools.register×5：pdf_info, pdf_outline, pdf_text, pdf_search, pdf_render | @napi-rs/canvas, pdfjs-dist；engines **<0.3.0 不覆盖** | 桥接（先实测） |
| dsh-library@0.4.13 | 7 个 library_* 工具（add/remove/list/search/cite_check/diagnose + library）+ 1 命令 | engines 要求 **≥0.3.0-rc.4**（高于当前 rc.2）；mammoth/pdfjs-dist | 桥接（等版本/实测） |
| @deepseek-ai/dsh-skill-office@0.1.6-alpha.2 | 非 bundle host 库（无 dsh 字段）；skills.registerProvider×1 → office-docx/pptx/xlsx 3 个 skill | @deepseek-ai/schemastery, yaml | 桥接 → 插件 skill（需自建 bundle 行） |
| @deepseek-ai/dsh-feishu@0.2.3-alpha.1 | 官方 bundle；skills.registerProvider×1 → feishu skill；lark-cli 绝对路径注入；无模型工具 | @larksuite/cli；需登录（DSH Plugins 账户页） | 桥接 → skill + CLI 登录 |
| dsh-im-lark@0.3.0 | lark_chat_members, lark_doc_*, lark_send_* 等按应用权限动态注册；commands.register×1：/lark | @larksuiteoapi/node-sdk；dsh≥0.3.0-rc.1 ✔；需 app 凭据/长连接/设置页 | 桥接 → 插件工具 + 凭据 |
| dsh-feishu-mcp@0.1.3 | tools.register×2 → 8 个 feishu_*（status/config/test/tools/oauth_start/finish/refresh）；**内含 @modelcontextprotocol/sdk stdio lark-mcp** | 需凭据/OAuth 回调 + web 设置页 | 桥接 → 插件工具 + 凭据 |
| dsh-calendar@0.22.0 | tools.register×1 注册 7 个：calendar_create/list/search/update/delete/find_time/health | ical.js/tsdav 等；dsh≥0.2.2-rc.3 ✔；需 CalDAV/iCloud/Google 配置 | 桥接 → 插件工具 + 凭据 |
| dsh-email@1.4.1 | tools.register×1 注册 19 个：email_send/reply/list/read/search/draft/schedule/mark/folders…；2 SKILL；有发信审批 hook | imapflow/mailparser/nodemailer 等 13 deps；需邮箱凭据/设置页 | 桥接 → 插件工具 + 凭据 + 审批 |
| dsh-browser@0.1.0 | tools.register×12：browser_open/navigate/click/type/select/screenshot/eval/get_text/get_html/wait/close/install | playwright-core 内置但**需 Chromium/Chrome/Edge**；截图落 `<workspace>/browser-screenshots/` | 桥接 → 需浏览器运行时 + workspace/egress 验证 |
| dsh-agent-browser@0.2.7 | tools.register×1 注册 9 个 browser_* 工具；1 个 web panel | engines dsh ^0.2.2-rc.1 **不匹配** 0.3.0-rc.2；node≥24.9 ✔；依赖 agent-browser CLI + Chrome | 桥接（先实测） |
| dsh-ocr-local@0.5.1 | tools.register×2：ocr_image, ocr_setup | Python venv + onnxruntime 等约 85MB；**ocr_image 与 MOVO 现有工具重名** | 桥接（冲突，需改名/隔离） |
| @deepseek-ai/dsh-mcp-client@0.0.1-rc.1 | 非 bundle host 库；tools.register×1 → 按 config 行注册 `mcp__<server>__<tool>`；18 处 ctx.mcp | @modelcontextprotocol/sdk, zod；**MOVO 未消费插件 mcpServers** | 桥接 → MCP（或走工具中心手动登记） |
| dsh-vibeboard@1.3.8 | tools.register×1 注册 6 个 vibeboard_*（publish/list/remove/dataset_save/dataset_run/share）+ 1 SKILL + 3 web 路由 | 看板依赖 DSH Web 壳；README：每日匿名遥测 + 自动添加 SkillPie 索引源 | 桥接（需评估副作用，非首选） |
| dsh-semantic-layer@0.1.3 | 18 个 semantic_* 工具（semantic_query/list_connections/upsert_*…）；web 路由 | AWS/GCP/BigQuery 等重型 SDK；需数据源配置 | 桥接 → 插件工具 + 配置面 |

### 4.3 仅桌面 / 不可用（4）

| 包@版本 | 证据 | 判定 → 落点 |
|---|---|---|
| dsh-sheetforge@0.1.19 | host.js 无 tools.register；defineTool/mcpServers 命中仅在 `bin/sheetforge.cjs` CLI 内部；仅 webServer.register×1 + client 侧栏面板；导出 >200 行需付费 | 仅桌面 UI → 不迁（数据表的清洗/透视可改用 excel-kit/excel-chat） |
| dsh-notification-hook@0.3.0 | 无模型工具（无 tools.register）；消费 DSH 会话事件做桌面/HTTP 通知；仅 node:* + schemastery | 仅桌面 → 不迁；MOVO 已有 notify_send |
| dsh-mcp-servers-panel@0.2.5 | webServer.register×1 + client GUI；只是 DSH profile 里 MCP 服务器的管理器（调用官方 mcp-client），不实现 MCP | 仅桌面 UI → 不迁 |
| @jayyuen66/dsh-scrapling@0.3.3 | tools 动态（ctx.mcp 4 处）；engines dsh `^0.4.0-alpha.2`、node `^24.22.3`；README 称 20 个工具 + Python 常驻进程 | 不可用（版本不匹配） |

## 5. 优先复用 Top 10（建议顺序）

| # | 做什么 | 走哪条路（包） | 风险 / 前置 |
|---|---|---|---|
| 1 | Excel 只读分析（describe/filter/pivot） | 插件工具 · `@helibeiqi/dsh-excel-kit@0.1.1` | 低：3 tools、无 skill/client 依赖；先绑单个 Agent 试点，观察大文件/内存 |
| 2 | PDF 分页阅读与局部渲染 | 插件工具 · `dsh-pdf-reader@0.2.0` | 低：0 deps、3 tools；与 file_read 的能力边界要对比 |
| 3 | Excel 读写报表（生成/修改/透视） | 插件工具 · `dsh-excel-chat@0.47.2`（二期） | 中：27 tools 面大；engines node≥24.9 已满足（宿主 v24.22.2，按 semver 24.22>24.9）；先小范围绑定 |
| 4 | 图片理解 / OCR 文字提取 | 插件工具 · `dsh-llm-vision@0.3.2`（或 `@marecgents/dsh-tool-ocr@1.0.2`） | 中：需视觉 endpoint / OCR key；与现有 ocr_image 先做 A/B |
| 5 | 图片生成 / 编辑 / 分图层 | 插件工具 · `dsh-image-gen@0.15.0` | 中：provider 凭据 + attachments/credentials；先验证无 client 时的 host 启动 |
| 6 | PPT 生成 | 插件工具 + 显式插件 skill · `dsh-ppt@1.3.5` | **高前置**：必须先打通插件 skill 注册（当前 deferred 休眠）；13 tools 依赖 skill 加载 |
| 7 | 数据库查询（只读优先） | 插件工具 · `dsh-sql@0.9.6`（轻量备选 `@cxxl/dsh-sqlite@0.3.2`） | 中：连接串/凭据配置；写操作审批 hook 未验证，默认只读 |
| 8 | 语音合成 TTS | 插件工具 · `dsh-whale-tts@0.6.2` | 中：需 provider key（DSH 凭据引用）与凭据面；产出音频文件到哪需定义 |
| 9 | 浏览器自动化（打开/点选/截图） | 插件工具 · `dsh-browser@0.1.0` | 高：运行时需 Chromium + 可写 workspace + 网络 egress；建议先 PoC 沙箱 |
| 10 | 飞书云文档 / 消息 | 插件工具 · `dsh-feishu-mcp@0.1.3`（次选 `dsh-im-lark`，官方 `dsh-feishu` 仅 skill） | 高：OAuth/app 凭据 + 设置页 + MCP 进程；先确认凭据配置注入方式 |

> 版本备注：runtime-host 为 Node v24.22.2，按 semver 满足 `>=24.9.0`（24.22 > 24.9）；`dsh-agent-browser` 的 Node 满足但 DSH engines `^0.2.2-rc.1` 不匹配 0.3.0-rc.2。npm 安装时包管理器可能再校验 engines。
> 备选观察：`dsh-office-kit`（桌面未启用，6 skills + 文档工具，需 Python/LibreOffice）、`dsh-expert`（115 skills，可优先按 #38 纯文本 skill 导入）、`dsh-library`（等 DSH ≥0.3.0-rc.4）、`dsh-vibeboard`（副作用评估后再看）。

## 6. 建议落地顺序（最小步子）

1. **工具面先跑**：在 admin 装 `dsh-excel-kit`、`dsh-pdf-reader`（固定版本 npm spec，走 upload/verify），只绑定一个业务 Agent 的 pluginIds，验证 availability verified + 工具在会话可见/可调用（复用 #37 已有 admin 接口，无需改平台代码）。
2. **补 skills 桥（另一票 #38 在做）**：工作区已有未跟踪 `scripts/plugin-skills-bridge/`（admin API 把 SKILL.md 导入成 MOVO ordinary Skill 的 B 路）；与 runtime-host 原生插件 skills（deferred/非 deferred provider）是两条路。本报告只陈述 HEAD 缺口，不把 #38 的 WIP 计入结论。
3. **凭据/设置面**：装 `dsh-email`/`dsh-calendar`/`dsh-sql`/`dsh-llm-vision` 之前，先确认插件 config 从哪里来（cordis.patch 注入 vs 插件设置页 vs 环境变量），以及密钥在哪存。
4. **网页自动化/MCP 桥**：浏览器插件 + 插件自带 mcpServers 透传是独立能力位，前置条件（Chromium/egress、MCP client 行 config）满足前不排期。

## 7. 复现入口

- 证据 JSON：`D:\movo-poc\poc\t110-evidence\plugin-survey.json`（`desktopPlugins[35]`、`npmCandidates[30]`、`movoInstalledPlugins[4]`、`movoCapabilityGaps[9]`、`summary`；每条含 dsh 元数据、skillFiles、register 调用/文件、toolNames、verdict 与 reason）。
- 扫描/抓取/构建脚本与原始数据：`D:\movo-poc\poc\t110-evidence\_work\`（`probe_npm_tar.py`、`build_plugin_survey_json.py`、`npm_search_raw.json`、`npm_pkgs/`）。
- 已核实的 MOVO 代码：`services/chat-api/app/dsh_runtime/profile/{compiler.py,tools.py,plugins.py}`、`services/chat-api/app/execution_isolation/runtime_policy.py`、`services/chat-api/dsh/runtime-host/src/{kernel-runtime.mjs,deferred-plugin-skills.mjs,deferred-plugin-tools.mjs,plugin-command-selection.mjs,skill-turn-selection.mjs,official-host/session-composer.mjs}`、`services/admin-api/app/api/routes/dsh_plugins.py`。
- 运行环境：`movo-dsh-runtime-host-1` Node v24.22.2；DSH 0.3.0-rc.2（来自 availability）；`movo-chat-api-1` 无 node，`MOVO_SANDBOX_MANAGER_URL/TOKEN` 未设置。

## 8. 不做声明

本票只读调研 + 写 `scripts/plugin-survey/README.md` 与证据 JSON：**未安装/运行任何插件、未改平台代码/数据库/容器、未 git commit**；未触碰工作区里他人的改动（`scripts/plugin-skills-bridge/`、`scripts/mcp-demo/`、`scripts/business-template/README.md`）。
