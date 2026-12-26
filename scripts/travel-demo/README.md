# travel-demo · 行程规划 + 路书直出（T-0096 业务场景）

> 设计契约：`D:\movo-poc\poc\t96-design.md` §5。本目录只放业务场景资产（DSH 插件、搜索桥、表单页、业务 Agent setup、说明），**不改** `services/`、`apps/`、`deploy/`。

用户提出行程需求 → 对话内直接渲染「确认行程需求」表单卡片（`pages[].display: "inline"`，无需打开抽屉）→ 提交后 `travel-roadbook`（路书规划师）**真实联网搜索** → 生成自包含 HTML 路书 → `travel_save_roadbook` 返回 `movo.ui` v2 `artifact` 指令 → 对话里出现路书卡片，右侧栏可预览/下载/编辑文字/框选评论 → `[路书批注]` 消息回到模型 → 带 `artifactId` 再保存 → 新版本 v3，批注自动 resolved。

## 文件

| 文件 | 作用 |
|---|---|
| `plugin/package/package.json` | `movo-travel-tools@0.1.0` 包清单（`dsh.bundle.patch` → `cordis.patch.yml`） |
| `plugin/package/cordis.patch.yml` | 注册 host-only 行 `movo-travel-tools` |
| `plugin/package/index.js` | 三个工具：`travel_plan_form` / `travel_search` / `travel_save_roadbook`（`travel_search` 已降级为遗留工具，见「迁移到平台原生搜索（T-0108b）」） |
| `search-bridge.py` | 宿主机搜索桥（`0.0.0.0:17890`，`/health`、`/search?q=&n=`），调 `@liustack/modsearch` CLI（keenable，免 key） |
| `travel-form.html` | 行程需求表单页（自包含，`movo:form-init` / `movo:form-submit` 桥；对话内联渲染，`display: inline`） |
| `instructions.md` | 业务 Agent `travel-roadbook` 的 instructions（setup 读取后写入 Agent） |
| `setup.mjs` | 打包 tgz → 上传/启用/校验插件 → 创建或更新并发布 `travel-roadbook` → 探测 pages/manifest |
| `selftest.mjs` | 离线自测（mock fetch 验插件工具返回形状、schema 子集、表单静态检查） |
| `dist/`（gitignored） | setup 生成的 tgz 与 `setup.json` |

## 启动搜索桥（宿主机，先启动）

runtime host 容器无外网，但可访问 `http://host.docker.internal:17890`。**注意**：本机 PATH 上的 `python` 是 WindowsApps 占位符（执行报 9009），请用 `py -3` 或显式 Python 路径（实测用 `C:\Users\28680\AppData\Local\Programs\Python\Python312\python.exe`，3.12.10）：

```powershell
# 前台
py -3 D:\movo-poc\movo\scripts\travel-demo\search-bridge.py 17890
# 或后台（示例）
Start-Process -FilePath 'C:\Users\28680\AppData\Local\Programs\Python\Python312\python.exe' `
  -ArgumentList 'D:\movo-poc\movo\scripts\travel-demo\search-bridge.py','17890' -WindowStyle Hidden
# 验证
Invoke-RestMethod 'http://127.0.0.1:17890/health'
Invoke-RestMethod ('http://127.0.0.1:17890/search?q=' + [uri]::EscapeDataString('云南 12月 天气 穿衣') + '&n=3')
```

- `/health` → `{"ok":true,"service":"movo-search-bridge","engine":"keenable"}`
- `/search?q=&n=` → `{"ok":true,"query":"…","engine":"keenable","items":[{"title","url","snippet","source","publishedAt"}],"error":null}`；`n` 夹在 1..8（默认 5）。搜索失败返回 `{"ok":false,"error":"…"}`（HTTP 200，不崩）；缺 `q` → 400 `{"ok":false,"error":"missing q",...}`；未知路径 → 404。
- 实测（2026-12-26，本脚本在 17891 端口）：`/health` 200；`/search?q=丽江古城 门票 开放时间&n=3` 200，约 3.4s，返回 3 条真实结果（qunar / sina / trip.com，snippet 153–249 字，部分带 `publishedAt`）；空 `q` → 400，未知路径 → 404。
- **端口占用提醒**：本次交付时 `17890` 上已有 captain 的验证原型 `D:\movo-poc\poc\t96-search-bridge.py`（PID 10516，11:07 启动，协议/返回形状相同）。要让 E2E 实际走本目录脚本，请先确认并停掉原型进程再启动本脚本（`Get-CimInstance Win32_Process -Filter "ProcessId=10516"` 核对 CommandLine 后 `Stop-Process -Id 10516 -Force`）；不换也无妨——原型同样满足插件调用契约。插件默认请求 `http://host.docker.internal:17890`（env `MOVO_TRAVEL_SEARCH_BRIDGE` 可覆盖，需在 runtime host 进程环境里设置）。
- 可选环境变量：`MOVO_MODSEARCH_NODE`、`MOVO_MODSEARCH_JS`、`MOVO_SEARCH_TIMEOUT`（默认见脚本头注释；默认 node 为 DSH 自带 node，默认脚本为 `C:\Users\28680\.dsh\profiles\desktop\node_modules\@liustack\modsearch\dist\main.js`）。

## 运行 setup

```powershell
& 'D:\develop\dsh\resources\runtime\primary-runtime\dependencies\node\bin\node.exe' `
  D:\movo-poc\movo\scripts\travel-demo\setup.mjs
```

- 默认读取 `D:/movo-poc/poc/tokens.json`（`adminToken`/`userToken`），BASE=`http://localhost:3000`；可用 `MOVO_TOKENS` / `MOVO_BASE_URL` / `MOVO_TRAVEL_TGZ` / `MOVO_TRAVEL_SETUP_OUT` 覆盖。
- 流程：`tar` 打包 `plugin/package` → `POST /admin-api/api/dsh-plugins/upload` → `POST …/{id}/verify` → `PATCH …/{id}/enabled` → 轮询可用性（接受 `verified` / `session_exposed` / `runtime_active`）→ 按 key `travel-roadbook` 创建或 PATCH → `POST …/publish` → GET 回读 → 用 userToken 探测 `GET /askai-api/api/interaction-pages?agentKey=travel-roadbook`、`…/interaction-pages/travel-form`、`…/ui/manifest`。
- 结果写入 `dist/setup.json`（含 `plugin.availability`、`agent`、`probes`、`degraded`），stdout 末行 `SETUP OK …`；失败退出码 1。
- **配置按设计字面量写入**：schema `interests` 为 `checkbox` + options，`flows` 含 `{type:"artifact"}` 步骤。只有当前 admin-api 仍拒绝这两个新枚举值（publish 返回 400）时，脚本才自动回退为 `interests: select` + 去掉 artifact 步骤，并记录 `degraded: true`、`degradedReason`、`degradedChanges`。页面 HTML 的多选 checkbox 不受影响。**t9 的 admin-api 改动部署后请重跑 setup，确认 `degraded:false`。**

### 本次实测状态（2026-12-26，t9 后端尚未部署时）

- 插件上传/启用成功：`availability.status=session_exposed`（`invocation_not_verified`，三个工具 `travel_plan_form` / `travel_save_roadbook` / `travel_search` 均已 `discovered_tools` + `session_tools`）。
- Agent 发布成功：`travel-roadbook` / 路书规划师 / `status=active` / `publishedVersion=1`；pages 与 manifest 探测均 200。
- 因部署中的 admin-api 仍是旧枚举（`interests type must be one of text|select|textarea|number|date`），本次走了回退：`degraded=true`（`schema.interests: checkbox -> select`、`flows.roadbook: dropped step type "artifact"`）。t9 部署后重跑即可用 A 路径（设计字面量）且无降级。
- 当时 `/askai-api/api/ui/manifest` 的 `protocol.types` 为 `["job","open_form","custom.*"]`（t9 的 `artifact` 尚未部署）。

## 迁移到平台原生搜索（T-0108b）

`travel-roadbook` 的联网搜索已从旧插件工具 `travel_search` 迁到**平台原生 `web_search` + 插件 `web_extract`**：

- `web_search`：平台内部能力 `external_search` 经 nativeReplacements 暴露（runtime 编译名是 `web_search`）；参数 `queries: string[]`（一次可传多条，≤8）；返回纯文本 `External web content follows…Sources:`（标题 / URL / 摘要），**不是**旧插件的 `{items:[...]}` JSON。
- `web_extract`：来自 `movo-web-tools`（`pluginIds` 含 `6b2fc688df4c5cecf8dce9cc`），参数 `{url}`；返回 markdown 正文（最多约 20000 字）。
- live `toolAllowlist` 为 `travel_plan_form, travel_save_roadbook, external_search`。**不要写 `web_search`**：allowlist 里是内部能力名 `external_search`，`web_search` 只是 runtime 编译后的工具名；插件工具（`travel_plan_form` / `travel_save_roadbook` / `web_extract`）经 `pluginIds` 暴露。
- `travel_search` 降级为**遗留工具**：`movo-travel-tools` 插件本体未改，仍注册该工具（`selftest.mjs` 仍覆盖它），但 live instructions 与 allowlist 已不再使用它。
- `instructions.md` 已同步为新文本（`web_search` 的 `queries` 数组 + `web_extract({url})`）。**注意**：`setup.mjs` 的工具常量与 `pluginIds` 尚未迁移，重跑 setup 仍会写新 instructions，但会把 allowlist 改回含 `travel_search` 的旧值、并丢掉 `movo-web-tools`（`web_extract` 不可用）。重跑 setup 前需另票更新 setup 常量；本次迁移直接 PATCH live 配置并 publish（pv 5 → 6）。

## 插件工具契约（`movo-travel-tools@0.1.0`）

插件无状态（每次调用独立），重启/多副本安全。`__movo_ui` 随工具返回对象一起渲染为 JSON 文本，平台从工具结果里提取。

| 工具 | 参数 | 返回 |
|---|---|---|
| `travel_plan_form` | `data?`：预填对象（`destination`/`startDate`/`days`/`travelers`/`budget`/`interests[]`/`pace`/`transport`/`notes`） | `{ok:true, opened:true, __movo_ui:{v:2,type:"open_form",pageId:"travel-form",title:"确认行程需求",ttlSeconds:1800,data:{…预填}}}` |
| `travel_search`（遗留） | `query`（必填）、`maxResults?`（1–8，默认 5） | 成功 `{ok:true, query, fetchedAt, items:[{title,url,snippet,source,publishedAt}]}`；失败 `{ok:false, query, fetchedAt, items:[], error}`（**不抛异常**）。请求 `GET {MOVO_TRAVEL_SEARCH_BRIDGE:-http://host.docker.internal:17890}/search?q=<enc>&n=<n>`，`AbortSignal.timeout(70000)`。T-0108b 后 instructions/allowlist 不再使用，仅保留插件注册 |
| `travel_save_roadbook` | `title`（≤200）、`html`（非空，≤250000 字符，原样透传）、`summary?`、`artifactId?`（修订必带） | 成功 `{ok:true, title, chars, artifactId: artifactId||null, __movo_ui:{v:2,type:"artifact",title,kind:"html",artifactId?(仅修订),data:{html,summary}}}`；校验失败 `{ok:false, title, chars, artifactId, error}`（无 `__movo_ui`，不产生指令） |

> DSH 工具 schema 只接受受支持子集：`type` 必须是**单个字符串**（`type: ['string','null']` 会让整个插件行在 runtime host 激活失败——实测踩过），联合类型用 `oneOf`。`selftest.mjs` 会检查这一点。

## 表单页 `travel-form.html`

- 自包含（inline CSS/JS，无外链资源/URL）；`sandbox="allow-scripts allow-forms"` 下工作，不依赖同源。
- `data-bind` 字段（9 个）：`destination`(text, 必填)、`startDate`(date, 必填)、`days`(number, 必填, 默认 5, 1–30)、`travelers`(number, 必填, 默认 2, 1–20)、`budget`(select：经济/舒适/品质/不限)、`interests`(checkbox 多选：自然风光/美食/人文历史/亲子/摄影/慢生活)、`pace`(select：轻松/适中/紧凑)、`transport`(select：高铁/飞机/自驾/包车/公共交通)、`notes`(textarea)。
- 必填校验在页面内完成：缺 destination/startDate 或 days/travelers 非合法整数时 `#submit` 禁用，`#hint` 显示原因；输入变化实时刷新。
- `movo:form-init`（`msg.data`，也兼容 `data.prefill`）预填并恢复提交按钮；`days`/`travelers` 缺省回落 5/2。加载完成与 ready 时发送 `movo:form-ready`。
- 提交（`#submit`，`data-action="confirm_trip"`）：
  ```js
  window.parent.postMessage({
    type: 'movo:form-submit', pageId: 'travel-form', action: 'confirm_trip',
    values: { destination, startDate, days:Number, travelers:Number, budget, interests:[...], pace, transport, notes },
    labels: { destination:'目的地', startDate:'出发日期', days:'天数', travelers:'出行人数', budget:'预算档', interests:'兴趣偏好', pace:'行程节奏', transport:'交通方式', notes:'补充说明' }
  }, '*')
  ```
  `labels` 是桥接协议已支持的附加字段（`InteractionDrawer` 优先采用页面显式 labels），让 `[交互页提交]` 友好卡显示中文字段名；`optionKeys` 由宿主从 DOM 推导（值本身即中文，无需机器键）。

## 业务 Agent `travel-roadbook`（路书规划师）

- `key=travel-roadbook`，`name=路书规划师`，`pluginIds=[movo-travel-tools 行 id, movo-web-tools 行 id]`，`toolAllowlist=[travel_plan_form, travel_save_roadbook, external_search]`（`external_search` → 原生 `web_search`；`web_extract` 来自 `movo-web-tools`）。
- `pages=[{id:"travel-form", title:"确认行程需求", html:<travel-form.html>, ttlSeconds:1800, schema:{fields:[…见下]}}]`。
- `schema.fields`：`destination(text,required)`、`startDate(date,required)`、`days(number,required)`、`travelers(number,required)`、`budget(select, options)`、`interests(checkbox, options)`、`pace(select, options)`、`transport(select, options)`、`notes(textarea)`。
- `flows=[{id:"roadbook", title:"行程规划与路书", steps:[{type:"open_form",pageId:"travel-form"},{type:"artifact"}]}]`（旧 admin-api 回退时仅去掉 artifact 步骤）。
- `instructions`（`instructions.md`，setup 读取）要点：提出行程 → **只调** `travel_plan_form`（可预填已知字段，不用文字追问、不先搜索）；收到 `[交互页提交]` → 从 `values` 取字段 → `web_search` 3–5 条查询（`queries` 字符串数组，可一次多条；天气穿衣/门票开放时间/交通/近期活动）→ 需要细读正文时对最有价值的 1–3 个 URL 调 `web_extract({url})`（`ok:false` / `not_html` 不编造）→ 生成自包含 HTML 路书（inline CSS、无外链/字体/脚本、无 `<script>`；封面、行程总览、`<section id="day-1">…` 每日上午/下午/晚上、交通与门票贴士、预算估算表、天气与行李、**信息来源**列实际用到的 `web_search` / `web_extract` URL + 「信息截至 <搜索日期>，票价/开放时间/车次以官方最新公告为准」）→ `travel_save_roadbook`（首版不带 `artifactId`）→ 简短摘要并提示打开卡片；收到 `[路书批注] {...}` → 按 `anchor.selector`/`text` 逐条定位只改需要改的部分 → 带原 `artifactId` 再调 `travel_save_roadbook({title, html, summary:"按 N 条批注修订", artifactId})` → 回复改动点；不编造票价/时刻，不确定标「以官方为准」。

## 自测（离线，无需 Docker/网络）

```powershell
$node = 'D:\develop\dsh\resources\runtime\primary-runtime\dependencies\node\bin\node.exe'
& $node --check D:\movo-poc\movo\scripts\travel-demo\plugin\package\index.js   # exit 0
& $node --check D:\movo-poc\movo\scripts\travel-demo\setup.mjs                  # exit 0
& $node D:\movo-poc\movo\scripts\travel-demo\selftest.mjs                       # 12 checks passed, exit 0
& 'C:\Users\28680\AppData\Local\Programs\Python\Python312\python.exe' -m py_compile `
  D:\movo-poc\movo\scripts\travel-demo\search-bridge.py                         # exit 0
```

`selftest.mjs` 覆盖：包清单/cordis patch、三工具注册与 schema 子集（禁止 type 数组）、`travel_plan_form` 指令形状、`travel_search` mock 成功（URL 编码/n/`AbortSignal`、`published_at`→`publishedAt`）与失败路径（网络错误/桥 `ok:false`/HTTP 500/空 query 不请求）、`travel_save_roadbook` 指令形状（首版无 artifactId、修订带 artifactId、html 原样）、空/超 250000 字符/标题超限拒绝、表单 9 字段与全部选项、桥协议字符串、无外链。

表单页另用 headless Edge（`--dump-dom` + 本地 harness）实测过：初始 `#submit` 禁用、hint=「请填写目的地」；`movo:form-init` 预填后（destination/startDate/days=5/travelers=2/budget=舒适/interests=[自然风光,美食]/pace=适中/transport=高铁）可提交、chip 选中 2 个；清空 days → 再次禁用；改 days=6、notes 后点击提交 → 收到 `movo:form-submit`（`pageId:"travel-form"`, `action:"confirm_trip"`, `values.days` 为数字 6、`interests` 数组、`labels` 中文映射齐全），按钮变为禁用并提示已提交。

## 边界与注意

- 真实模型 + 真实搜索的端到端验收由 t12 verifier 跑（`overlay-verify/t96-travel-e2e.mjs`）；本目录不含 E2E 脚本。
- 搜索桥依赖宿主机 `modsearch` CLI 与外网；容器内不可直连外网，必须经 `host.docker.internal:17890`。生产可替换为托管搜索服务。
- 路书 HTML 禁止 `<script>`、外链资源与事件属性（instructions 约束）；`travel_save_roadbook` 仅校验标题/HTML 非空与长度上限（按 §5.2），不剥离用户手动编辑的内容。
- `dist/` 为生成物，不提交；`__pycache__/` 同样忽略。
