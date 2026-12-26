# 基础联网工具 · web-infra（T-0104a / GitHub #16）

把「联网搜索 → 网页提取 → 图片理解 → OCR 识别」做成所有业务 Agent 都能用的**基础设施**，而不是每个业务 Agent 自己写一套。本轮交付其中三段：

| 环节 | 工具 | 引擎 | 免费/离线 |
|---|---|---|---|
| 联网搜索 | `web_search` | `@liustack/modsearch` CLI，engine `keenable` | 免费、免 key |
| 网页正文提取 | `web_extract` | `webxtract@0.0.7`（本地小模型，零运行时依赖） | 本地免费 |
| 图片文字识别 | `ocr_image` | RapidOCR（ONNX Runtime，本地） | 本地免费 |
| 图片理解 | `image_extract_facts`（**未启用**，复用平台已有目录能力） | vision 模型实例 | 需配置模型，见下文 |

最终生效的工具名就是 `web_search` / `web_extract` / `ocr_image`（DSH 插件验证返回的 `discovered_tools` / `session_tools`，没有触发前缀回退）。

## 架构（文字图）

```
业务 Agent（web-scout / travel-roadbook / poster-demo-mock / a2ui-demo / 其余 pluginIds=[] 的 Agent）
   │  DSH 工具调用（模型看到 JSON 文本块）
   ▼
DSH runtime host 容器
   movo-web-tools@0.1.0（org 级 DSH 插件，无状态薄代理；永不 throw）
   │  HTTP GET/POST  →  http://host.docker.internal:17896
   ▼
宿主机 bridge.py（Python 标准库 ThreadingHTTPServer，监听 0.0.0.0:17896）
   ├─ /search  → node @liustack/modsearch CLI → engine=keenable（免费搜索）
   ├─ /extract → SSRF 受控抓取 HTML → node extract.mjs → webxtract 0.0.7（本地 ML）
   └─ /ocr     → RapidOCR（onnxruntime，本地；运行在 scripts/web-infra/.venv）
```

为什么要有宿主机桥：DSH runtime host 容器**没有直接外网**，只能访问 `host.docker.internal:<宿主机端口>` 和 docker 网络内服务；宿主机可以直接联网、能跑 modsearch 与 RapidOCR。

## 文件表

| 文件 | 作用 |
|---|---|
| `bridge.py` | 宿主机桥（仅标准库）：`/health`、`/search`、`/extract`、`/ocr`、`/sample/ocr-test.png`；含 SSRF 受控抓取、HTML 解码、markdown 截断、OCR 懒加载 |
| `extract.mjs` | Node ESM：stdin `{html,url}` → webxtract `extract(..., {formats:['markdown']})` → stdout JSON；`markdown` 空/过短且 `bodyText` 可读时回退并标 `fallback:"bodyText"` |
| `vendor/webxtract/` | npm `webxtract@0.0.7` 的 MIT 包（7 个文件，270,407 字节；`dist/index.js` 242KB 自带模型/逻辑，零运行时依赖，不联网） |
| `plugin/package/{package.json,cordis.patch.yml,index.js}` | DSH 插件 `movo-web-tools@0.1.0`，注册 3 个工具（薄代理 + 参数校验 + 错误 JSON，永不 throw） |
| `setup.mjs` | 健康检查/自启桥 → 打包上传插件 → verify/enable → 创建并 publish `web-scout` → 给所有 `pluginIds` 非空的 active Agent 追加绑定并 publish |
| `selftest.mjs` | 静态插件契约检查 + 真实 `/health`、`/search`、`/extract`、`/ocr`、SSRF/非法参数与插件 `execute()` 检查（27 项） |
| `instructions.md` | `web-scout`（联网研究员）instructions（21 行）：先搜后读、带来源、不编造、图片用 `ocr_image`、不输出 `__movo_ui` |
| `sample/ocr-test.png` | OCR 样本截图（1440×1200，含「投标审校看板 / 覆盖率 / 73%」等中文） |
| `.venv/` | **不入库**（`.gitignore`）：Python 3.12 venv，`rapidocr-onnxruntime 1.4.4` + `Pillow 13.0.0` + `onnxruntime 1.32.0` + numpy/opencv 等，共约 285 MB |
| `dist/setup.json` | 本次 live setup 结果（不含 token）：插件 id/availability/工具、web-scout、各 Agent 变更前后 |
| `dist/movo-web-tools-0.1.0.tgz` | 打包产物（4,416 字节，**不入库**） |

E2E 脚本在仓库外：`D:\movo-poc\overlay-verify\t104-web-scout-e2e.mjs`；证据在 `D:\movo-poc\poc\t104-evidence\`。

## 工具契约（模型看到的）

所有工具返回 `[{type:'text', text: JSON.stringify(value)}]`，失败也一样是 JSON（`ok:false,error`），**从不 throw**。

### `web_search`
- 参数：`query: string`（required）；`max_results?: integer 1..10`（默认 5）。
- 返回：`{ok, query, engine:"keenable", items:[{title,url,snippet,source,publishedAt}], count}`；失败 `{ok:false, query, engine, items:[], count:0, error}`。
- 说明：联网搜索免费渠道（Keenable），返回标题/URL/摘要/来源/发布时间；需要正文对 URL 调 `web_extract`。一次搜索通常 1–5 秒（实测 1.1s / 1.3s），bridge 子进程上限约 90s，插件超时 75s。

### `web_extract`
- 参数：`url: string`（required，仅 http/https）。
- 返回（成功）：`{ok:true, url, finalUrl, title, author, site, published, publishedAt, description, language, isArticle, wordCount, markdown, truncated, contentChars, extractorType, ms, fallback?, sourceTruncated?}`。
  - `markdown` 最多约 20000 字符；`truncated` 表示 `contentChars > 20000`；`contentChars` 是截断前长度。
  - 非文章页（商品/列表等）`isArticle:false`，仍可能得到可读 `bodyText`（会被回退为 `markdown` 并标 `fallback:"bodyText"`）。
- 失败：`{ok:false, url, error, code?, contentType?, finalUrl?}`；非 HTML 时 `error:"not_html"` + `contentType`（PDF/图片/JSON 不解析）。
- 实测：`https://example.com` → title `Example Domain`，156 字符 markdown；某招标公告页 `https://www.yobest.cn/bid/1394878.html` → 4437 字符正文。部分搜索结果的站点返回 410（`error:"http_410: upstream HTTP 410"`），这时改读下一条来源即可。

### `ocr_image`
- 参数：`image_url?: string`、`image_base64?: string`（至少一个；`image_base64` 支持裸 base64 或 `data:image/...;base64,...`）。
- 返回：`{ok:true, text, lines:[{text, score}], engine:"rapidocr", ms}`；失败 `{ok:false, text:"", lines:[], engine:"rapidocr", error}`。
- `image_url` 允许公网图片；**唯一私有例外**是本桥自己的 `http://host.docker.internal:17896/sample/...`（或 `localhost`/`127.0.0.1` 同端口 `/sample/*`），用于样本与 E2E。
- 本地 RapidOCR，无外网；样本 63 行、检出「投标审校看板 / 覆盖率 / 73%」，首次约 6s（加载 ONNX 模型），之后约 2s。图片 ≤ 10MB。

## 桥端点（宿主机 `0.0.0.0:17896`）

| 端点 | 输入 | 输出 |
|---|---|---|
| `GET /health` | — | `{ok:true, service:"movo-web-infra", port, search:{engine:"keenable"}, extract:{engine:"webxtract"}, ocr:{engine:"rapidocr", available:bool, error?}}` |
| `GET /search?q=&n=` | `n` 1..10 默认 5 | `{ok, query, engine:"keenable", items:[...], error}`（失败也 HTTP 200；缺 `q` 为 400） |
| `POST /extract` | JSON `{url}` | 见上；失败 `{ok:false, error, code?, url}`（HTTP 200） |
| `POST /ocr` | JSON `{image_url}` 或 `{image_base64}` | 见上；失败 `{ok:false, error}`（HTTP 200） |
| `GET /sample/ocr-test.png` | — | 同目录 `sample/ocr-test.png`（`image/png`） |

环境变量：`MOVO_WEB_INFRA_PORT`（端口，默认 17896）、`MOVO_MODSEARCH_NODE`、`MOVO_MODSEARCH_JS`、`MOVO_SEARCH_TIMEOUT`（默认 60000ms）、`MOVO_EXTRACT_TIMEOUT`、`MOVO_WEB_FETCH_TIMEOUT`（默认 20s）、`MOVO_WEB_MAX_HTML_BYTES`、`MOVO_WEB_MAX_MARKDOWN_CHARS`、`MOVO_OCR_MAX_IMAGE_BYTES`。插件侧：`MOVO_WEB_INFRA_BRIDGE`（默认 `http://host.docker.internal:17896`）。

## 启动 / 复现

```powershell
# 0. venv（已在本机建好；重建时）
& 'C:\Users\28680\AppData\Local\Programs\Python\Python312\python.exe' -m venv D:\movo-poc\movo\scripts\web-infra\.venv
D:\movo-poc\movo\scripts\web-infra\.venv\Scripts\python.exe -m pip install rapidocr-onnxruntime Pillow

# 1. 手动启动桥（setup 会自动做这件事）
D:\movo-poc\movo\scripts\web-infra\.venv\Scripts\python.exe D:\movo-poc\movo\scripts\web-infra\bridge.py 17896

# 2. 一键安装插件 + 建 web-scout + 给非空 pluginIds 的 active Agent 追加绑定（桥未运行则自动后台启动）
& 'D:\develop\dsh\resources\runtime\primary-runtime\dependencies\node\bin\node.exe' D:\movo-poc\movo\scripts\web-infra\setup.mjs

# 3. 自检
& 'D:\develop\dsh\resources\runtime\primary-runtime\dependencies\node\bin\node.exe' D:\movo-poc\movo\scripts\web-infra\selftest.mjs

# 4. 真实模型 E2E（headless Chrome / CDP 9407；约 1–5 分钟）
& 'D:\develop\dsh\resources\runtime\primary-runtime\dependencies\node\bin\node.exe' D:\movo-poc\overlay-verify\t104-web-scout-e2e.mjs
```

输入：`D:\movo-poc\poc\tokens.json`（adminToken/userToken，不写入 setup.json）。`setup.mjs` 会在桥不健康时用 venv python 以 `detached` 方式启动 `bridge.py`，日志写 `D:\movo-poc\poc\t104-evidence\bridge.log`，并轮询 `/health` ≤20s。

## 已安装与绑定结果（2026-12-26，live）

- 插件：`movo-web-tools@0.1.0`，id `6b2fc688df4c5cecf8dce9cc`，enabled=true。setup 当场 availability=`session_exposed`（package/runtime/session=true，invocation=false，`reason:"invocation_not_verified"`，`discovered_tools:["ocr_image","web_extract","web_search"]`）；**真实模型 E2E 实际调用成功后，管理 API 读到的状态已升为 `verified`（`reason:"invocation_verified"`，checks.invocation=true）**。DSH 版本 0.3.0-rc.2。`dist/setup.json` 是 setup 时刻的快照（session_exposed），当前状态以本节为准。
- `web-scout`：id `01ccf5716a2745f59f6e1b19d6b92a00`，「联网研究员」，active，publishedVersion 1，`pluginIds:["6b2fc688df4c5cecf8dce9cc"]`，`toolAllowlist:[]`，无 tools/pages/flows；instructions 来自 `instructions.md`。
- 追加绑定并 publish（保留原有 plugin id）：
  - `travel-roadbook`：pv 3→4，pluginIds `["6b2f420cdf4c5cecf8d895db","6b2fc688df4c5cecf8dce9cc"]`
  - `poster-demo-mock`：pv 5→6，pluginIds `["6b2e9997e3068194a8f36a1e","6b2fc688df4c5cecf8dce9cc"]`
  - `a2ui-demo`：pv 1→2，pluginIds `["6b2e8739e3068194a8f2d9ca","6b2fc688df4c5cecf8dce9cc"]`
- `pluginIds=[]` 的 active Agent 不动，自动看到全部已启用 org 插件（本轮 8 个：bid-desk / poster-agent / group-trip-desk / complaint-desk / workflow-demo / sales-consultant / procurement / contract-review）。`toolAllowlist` 只过滤平台编译进来的工具（见 `compiler.py` 的 `_apply_agent_tool_policy`），不过滤 DSH 插件工具。
- 桥：PID 26164（spawn 的 venv 启动器）/ 26196（实际监听 17896 的 python）；`/health` 正常、`ocr.available=true`。完整列表见 `dist/setup.json`。

## 免费渠道与限制

- **搜索**：`@liustack/modsearch` v5.10.17 的 `keenable` 引擎，免 key。稳定性/限流/结果质量未知（第三方免费渠道，可能限流或改接口）；单次约 1–5s，超时预算 ~60s。摘要可能很长、可能夹带正文片段；结果 URL 可能已失效或站点拒绝抓取（如 410）。
- **webxtract**：本地 ML，不调 LLM、不启浏览器；对非文章页可能只回 `bodyText` 或内容很少；`markdown`/`html` 富格式按上游说明是实验性的。本桥只用 `markdown`，空/过短回退 `bodyText`；最多 20,000 字符。
- **免费不等于无风险**：免费搜索返回的内容是外部不可信数据；工具只做文本提取，不执行页面指令；回答必须带链接，不编造。

## SSRF 防护范围（/extract，/ocr 的 image_url 同规则 + 自有样本例外）

- 只允许 `http://`、`https://`；每一跳（最多 3 次重定向）都重新校验。
- 先解析 DNS，所有解析出的 IP 必须 `ipaddress.is_global`；回环/私有/链路本地/多播/未指定/保留/CGNAT 全部拒绝（错误 `code:"blocked_private_address"`）。
- 实际连接**固定到校验过的 IP**（HTTP 用 Host 头、HTTPS 用 SNI+证书名校验仍为原域名），避免二次 DNS 解析被重绑定到内网。
- `image_url` 的唯一私有例外：主机为 `host.docker.internal` / `localhost` / `127.0.0.1`，端口等于本桥端口，且路径以 `/sample/` 开头（只用于样本/E2E）。`/extract` 无任何例外，抓不到自己的 `/health`。
- 抓取上限：超时 20s、HTML 4MB（超过截断并标 `sourceTruncated`）、图片 10MB、重定向 3 次、User-Agent 为常见桌面浏览器。
- 不覆盖：不解析 PDF/图片中的网页正文（非 HTML 直接 `not_html`）；不做内容安全清洗（只作为文本交给模型）；不限制上游响应头；不设域名白名单；不做代理/重试。

## OCR 与 venv

- 引擎：`rapidocr-onnxruntime 1.4.4`（PP-OCR ONNX 模型随 wheel 自带）+ `Pillow 13.0.0` + `onnxruntime 1.32.0` + numpy/opencv 等，装在 `scripts/web-infra/.venv`（约 285 MB，3800+ 文件，**不入库**）。
- 首次请求懒加载模型（约 3–6s），之后约 2s；CPU 识别。中文截图效果良好（63 行）；对复杂版面、手写、倾斜/低清图有限。
- 若用系统 python 直接运行 `bridge.py`，`/health` 的 `ocr.available` 为 false 并给出缺失包信息；`/ocr` 返回 `ok:false,error:"ocr_unavailable: ..."`，不会崩溃。
- `ocr_image(image_url=...)` 的图片地址来自用户/模型；公网下载同样有大小与类型限制（必须是 `image/*`），失败如实返回。

## 图片理解现状（本轮未启用）

- 平台能力目录已有 `vision.extract_facts@v1`（工具名 `image_extract_facts`），但由 vision 模型实例门控。当前 mongo `admin_model_instances` 只有 chat 模型 `deepseek-v4.1-flash-261214` 与 embedding `poc-hash-embed`，没有 vision 模型 → 该工具不可用。本轮**不实现**图片理解工具，也不改模型配置。
- 要启用：注册/配置一个带视觉能力的模型实例（`vision` 能力），在经营/模型配置里允许该 Agent 使用，并确认 `USE_MULTIMODAL` 与 catalog gate 通过；之后 `image_extract_facts` 即可作为第四个基础工具接入（后续也可评估免费 vision 路由 `dsh-vision-router`，但它是 DSH Web 侧插件，需先评估对 MOVO runtime host 的适配）。
- 现状：用户要求「描述图片画面/理解图片」时，`web-scout` instructions 会说明目前只能识别文字（`ocr_image`），不假装能理解图像内容。

## DSH 插件生态 OCR 调研结论

- `dsh-ocr-local@0.5.1`：PP-OCRv5 + ONNX Runtime，本地离线；但它是 **DSH Web 客户端插件**，注册 `ocr_image` 依赖 DSH Web 的图片缓存机制，无法直接装进 MOVO runtime host（容器内没有 DSH Web 图片缓存/宿主 UI）。
- `dsh-ocr-assist@1.0.1`：jimp + `@gutenye/ocr-node`，面向输入框粘贴预处理，不是宿主侧通用工具。
- `dsh-ocr-free@0.1.3`：macOS Apple Vision / tesseract，Windows/Linux 容器不适用。
- `dsh-vision-router@3.8.1`：视觉路由，不是本地 OCR 引擎。
- 结论：OCR 由本桥用 Python RapidOCR 实现（`ocr_image` 工具名保持不变），不依赖外部付费 API。复杂网页/PDF 如需更强解析，可将 **MinerU-HTML** 作为后续替代/补充（本轮未引入）。

## 残余风险 / 未做

- 搜索无 provider 管理/多引擎切换/付费 provider 配置；engine 硬编码 `keenable`；免费渠道限流、稳定性、结果质量未知。
- 不落审计、不缓存（同一 URL 每次重新抓取）；无线程/调用配额（桥是 ThreadingHTTPServer，可能被并发调用打满 CPU）。插件侧无重试。
- 宿主机桥 `0.0.0.0:17896` 对局域网可达（容器需要访问）；无鉴权（仅依赖内网/开发机环境）。本机无防火墙改动。
- `web_extract` 对需要 JS 渲染/登录/反爬的站点会返回内容少、`http_403/410` 或超时；这类失败如实给模型，不伪造。
- OCR 只识别文字，不理解图片语义；对复杂版面、手写、模糊图效果有限；`venv` 285MB 不入库，需要在新机器重建。
- 真实 E2E 中模型是否严格按 instructions 调用工具，受模型行为影响；结果见 `SUMMARY.md` 与 `result.json`。
- 未提交 git（由 lead 统一提交）；未改平台代码、容器、旧 demo。

## 验证与证据

- `selftest.mjs`：**27 passed, 0 failed**（`SELFTEST OK — 27 passed, 0 failed`），日志 `D:\movo-poc\poc\t104-evidence\selftest.log`、`selftest.json`。
- 真实模型 E2E（headless Chrome，9407）：`RESULT ALL PASS checks=15 passed=15 failures=0 elapsed=87s`，会话 `6b2fc810b049550d86b6f043`。两轮对话共触发插件工具：`web_search`×9、`web_extract`×5、`ocr_image`×1，事件里 `plugin_name` 均为 `movo-web-tools`。第一问模型检索多组关键词后**如实回答「未检索到名称恰好为『杭州西湖景区 2027 年度会务服务』的独立招标项目」**，给出 2 条正文含会务服务的相近项目（机关大院综合服务 243.77 万、城市管理保障中心物业 86.88 万）的真实链接与要点，并指出浙江政府采购网原始页是 JS 动态渲染、抓取为空，要点取自转载页；第二问 OCR 回答含「投标审校看板」「覆盖率 73%」「100 分」等，且主动指出 OCR 的形近字误识并纠正（如「要盖率」→「覆盖率」）。
- 证据：`D:\movo-poc\poc\t104-evidence\result.json`、`run.log`、`SUMMARY.md`、`answer1.md`、`answer2.md`、截图 `t104-01-web-scout-initial.png` / `t104-02-web-scout-search-extract.png` / `t104-03-web-scout-ocr.png`。run1 留存为 `result-run1.json` / `*-run1.*`：模型同样如实回答「未找到精确项目」，但 `toolEvents` 的 `result_summary` 对大结果被截断、我的检查用 `JSON.parse` 误报失败；已改为检查 summary 头（含 `contentChars`/`markdown`/`text`）后重跑，工具行为未变。
- setup 日志/结果：`D:\movo-poc\poc\t104-evidence\setup.log`、`setup.json`；桥日志 `bridge.log`。
- 备注：selftest 里搜索首条结果 `https://getbidwin.cn/...` 返回 HTTP 410，自动改读第二条 `https://yobest.cn/bid/1394878.html` 并成功提取 4437 字符——免费渠道结果 URL 失效是真实存在的，工具会如实报错并可换来源。E2E 第一轮里搜索到的 2027 年度西湖项目均非会务服务，模型的「未找到」结论是诚实回答，不是工具失败。
