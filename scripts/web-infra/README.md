# 基础工具 · web-infra（T-0104a / #16，T-0105b / #19 扩展）

把「网页提取 → 图片 OCR → 文件导出/回读 → 通知发送」做成所有业务 Agent 都能用的**基础设施**。宿主机一侧只有一个 Python 桥 `bridge.py`（`0.0.0.0:17896`）和 org 级 DSH 插件 `movo-web-tools@0.2.0`。

| 环节 | 工具 | 引擎 | 外网 |
|---|---|---|---|
| 网页正文提取 | `web_extract` | `webxtract@0.0.7`（本地小模型，零运行时依赖） | 抓取目标网页 |
| 图片文字识别 | `ocr_image` | RapidOCR（ONNX Runtime，本地） | 否 |
| 文件导出 | `file_export` | python-docx / openpyxl / headless Chrome / 纯文本 | 否 |
| 文件回读 | `file_read` | python-docx / openpyxl / pypdf / 文本解码 | 公开 URL 才会抓 |
| 通知发送 | `notify_send` | HTTP JSON（webhook / 飞书 / 企微 / 钉钉）或 SMTP | 是（仅真实配置的接收方） |
| 图片理解 | `image_extract_facts`（**未启用**，平台已有能力目录） | vision 模型实例 | 需配置模型，见下文 |

> **0.2.0 起 `web_search` 已从插件移除**（免费 Keenable 渠道不稳定）。桥仍保留 `GET /search` 与 `health.search` 作为 **legacy** 兼容端点，不注册为模型工具、不写入插件 `tool_names`。想要搜索的 Agent 用平台内置的 `external_search`（它在 runtime 中会替换为原生 `web_search`，与旧插件工具无关）。

## 架构（文字图）

```
业务 Agent（web-scout / travel-roadbook / poster-demo-mock / a2ui-demo / 其余 pluginIds=[] 的 Agent）
   │  DSH 工具调用（模型看到 JSON 文本块）
   ▼
DSH runtime host 容器
   movo-web-tools@0.2.0（org 级 DSH 插件，无状态薄代理；永不 throw）
   │  HTTP GET/POST  →  http://host.docker.internal:17896（env MOVO_WEB_INFRA_BRIDGE 可改）
   ▼
宿主机 bridge.py（Python 标准库 ThreadingHTTPServer，监听 0.0.0.0:17896）
   ├─ POST /extract    → SSRF 受控抓取 HTML → node extract.mjs → webxtract 0.0.7（本地 ML）
   ├─ POST /ocr        → RapidOCR（onnxruntime，本地；运行在 scripts/web-infra/.venv）
   ├─ POST /doc/export → docx（python-docx）/ xlsx（openpyxl）/ pdf（Chrome headless）/ md
   ├─ POST /doc/read   → 本桥 files/ 或公开 URL → 文本（docx/xlsx/pdf/md/html/csv/txt）
   ├─ POST /notify     → webhook / 飞书 / 企微 / 钉钉 JSON POST，或 SMTP 邮件
   ├─ GET  /files/<f>  → 导出文件下载（文件名白名单，防目录穿越）
   └─ GET  /search     → legacy：node @liustack/modsearch CLI（engine=keenable），仅兼容保留
```

为什么要有宿主机桥：DSH runtime host 容器**没有直接外网**，只能访问 `host.docker.internal:<宿主机端口>` 和 docker 网络内服务；宿主机可以直接联网、能跑 RapidOCR/python-docx/Chrome。

## 文件表

| 文件 | 作用 |
|---|---|
| `bridge.py` | 宿主机桥（仅标准库；OCR/导出/读文档按需 import 第三方包）：`/health`、`/search`（legacy）、`/extract`、`/ocr`、`/doc/export`、`/doc/read`（别名 `/file/read`）、`/notify`、`/files/<filename>`、`/sample/ocr-test.png` |
| `extract.mjs` | Node ESM：stdin `{html,url}` → webxtract `extract(..., {formats:['markdown']})` → stdout JSON；`markdown` 空/过短且 `bodyText` 可读时回退并标 `fallback:"bodyText"` |
| `vendor/webxtract/` | npm `webxtract@0.0.7` 的 MIT 包（7 个文件，270,407 字节；`dist/index.js` 242KB 自带模型/逻辑，零运行时依赖，不联网） |
| `plugin/package/{package.json,cordis.patch.yml,index.js}` | DSH 插件 `movo-web-tools@0.2.0`，注册 **5 个工具**（薄代理 + 参数校验 + 错误 JSON，永不 throw）：`web_extract` / `ocr_image` / `file_export` / `file_read` / `notify_send` |
| `setup.mjs` | 健康检查/自启桥 → 打包上传插件 → verify/enable → 创建并 publish `web-scout` → 给所有 `pluginIds` 非空的 active Agent 追加绑定并 publish（**会 PATCH web-scout 的 instructions 与绑定，升级插件时不要无脑重跑**，见下） |
| `selftest.mjs` | 静态插件契约检查 + 真实 `/health`、`/extract`、`/ocr`、`/doc/export`（md/docx/xlsx/pdf）、`/doc/read`、`/files/`、`/notify`（本地临时接收器）、SSRF/非法参数与插件 `execute()` 检查（**65 项**） |
| `instructions.md` | `web-scout`（联网研究员）instructions 源文件（10 行）：先搜后读、带来源、不编造、`ocr_image`、文件与通知工具的使用边界、不输出 `__movo_ui` |
| `sample/ocr-test.png` | OCR 样本截图（1440×1200，含「投标审校看板 / 覆盖率 / 73%」等中文） |
| `.venv/` | **不入库**（`.gitignore`）：Python 3.12 venv，`rapidocr-onnxruntime 1.4.4` + `Pillow` + `onnxruntime` + numpy/opencv + `python-docx 1.2.0` + `openpyxl 3.1.5` + `pypdf 7.4.2`，约 300 MB |
| `files/` | **不入库**（`.gitignore`）：导出文件落盘目录（`scripts/web-infra/files/`）；不自动清理 |
| `notify.env` | **不入库**（`.gitignore`）：SMTP 配置，样例见下；**不要提交密钥** |
| `dist/setup.json` | T-0104a 首次 live setup 结果（不含 token）：插件 id/availability/工具、web-scout、各 Agent 变更前后 |
| `dist/movo-web-tools-0.2.0.tgz` | 本次打包产物（**不入库**）；旧 0.1.0 的 tgz 同目录 |

E2E 脚本在仓库外：`D:\movo-poc\overlay-verify\t104-web-scout-e2e.mjs`（T-0104a）；T-0105b 自检与证据在 `D:\movo-poc\poc\t105-selftest\`、`D:\movo-poc\poc\t105-evidence\`。

## 工具契约（模型看到的）

所有工具返回 `[{type:'text', text: JSON.stringify(value)}]`，失败也一样是 JSON（`ok:false,error`），**从不 throw**。插件侧超时：`web_extract` 65s、`ocr_image` 60s、`file_export` 120s、`file_read` 90s、`notify_send` 30s。

### `web_extract`
- 参数：`url: string`（required，仅 http/https）。
- 返回（成功）：`{ok:true, url, finalUrl, title, author, site, published, publishedAt, description, language, isArticle, wordCount, markdown, truncated, contentChars, extractorType, ms, fallback?, sourceTruncated?}`。
  - `markdown` 最多约 20000 字符；`truncated` 表示 `contentChars > 20000`；`contentChars` 是截断前长度。
  - 非文章页（商品/列表等）`isArticle:false`，仍可能得到可读 `bodyText`（会被回退为 `markdown` 并标 `fallback:"bodyText"`）。
- 失败：`{ok:false, url, error, code?, contentType?, finalUrl?}`；非 HTML 时 `error:"not_html"` + `contentType`（PDF/图片/JSON 不解析；要读 PDF 用 `file_read`）。

### `ocr_image`
- 参数：`image_url?: string`、`image_base64?: string`（至少一个；`image_base64` 支持裸 base64 或 `data:image/...;base64,...`）。
- 返回：`{ok:true, text, lines:[{text, score}], engine:"rapidocr", ms}`；失败 `{ok:false, text:"", lines:[], engine:"rapidocr", error}`。
- `image_url` 允许公网图片；**唯一私有例外**是本桥自己的 `http://host.docker.internal:17896/sample/...`（或 `localhost`/`127.0.0.1` 同端口 `/sample/*`），用于样本与 E2E。图片 ≤ 10MB。
- 本地 RapidOCR，无外网；样本 63 行、检出「投标审校看板 / 覆盖率 / 73%」，首次约 6s（加载 ONNX 模型），之后约 2s。

### `file_export`
- 参数：`format: "docx"|"pdf"|"xlsx"|"md"`（required）；`filename?`、`title?`、`content?`、`rows?: any[]`、`sheet_name?`（默认 `Sheet1`）。
  - `docx` / `pdf` / `md` 必填 `content`；`xlsx` 必填 `rows`（非空数组：二维数组首行当表头，或对象数组自动取键并集做表头）。
- 返回：`{ok:true, format, filename, bytes, url:"http://host.docker.internal:17896/files/<filename>", ms}`；失败 `{ok:false, error, code?}`。
  - 文件保存到 `scripts/web-infra/files/`；`filename` 只取 basename、清洗非法字符（最多 80 字符，重名自动 `-2`/`-3`），扩展名按 `format` 补齐/替换。
  - `docx`：python-docx。`content` 可为 Markdown（`#` 标题、`##` 小节、`-` 列表、普通段落、`|` 表格、代码围栏）或简单 HTML（h1–h3 / p / li / table，去标签可读）。`title` 作为文档标题段落；中文字体 Microsoft YaHei。
  - `pdf`：`content` 若像 HTML 文档则直接交给 headless Chrome 打印；否则 Markdown 包一层简单样式 HTML（中文字体 Microsoft YaHei / SimSun，含标题与表格）。**依赖 Chrome/Edge**（候选见下），没有浏览器时 `error` 以 `chrome_unavailable` 开头。
  - `xlsx`：openpyxl。表头加粗、列宽估算、冻结首行；`sheet_name` 会去掉 `\ / * ? : [ ]` 且最多 31 字符。
  - `md`：原样写入 `content`（UTF-8）。
- 导出后模型可直接用返回的 `url` 调 `file_read` 或交给用户；`url` 使用 `MOVO_WEB_INFRA_PUBLIC_BASE`（默认 `http://host.docker.internal:<port>`）。**没有任何上传/云存储**，文件只在宿主机本地。

### `file_read`
- 参数：`url: string`（required，http/https）。也接受桥侧的 `path`（只限 `files/` 内本桥导出文件），但插件只暴露 `url`。
- 读取规则：
  - 本桥 `http://host.docker.internal|localhost|127.0.0.1:<port>/files/<name>` → 读本地白名单文件（不能用相对路径/`..`）。
  - 其它 http(s) URL → 走与 `/extract` 相同的 SSRF 校验抓取（公网才放行；≤4MB，超时 20s，最多 3 次重定向）。
  - 按扩展名 / 魔数 / Content-Type 识别格式：`md`、`html`、`csv`、`txt`（UTF-8 / GB18030 解码）；`docx`（python-docx：段落 + 表格，行内以 ` | ` 连接）；`xlsx`（openpyxl：各 sheet 标题 `[name]` + 每行 ` | ` 连接）；`pdf`（pypdf 抽文字；需要 pypdf，`health.export.pdfRead`）。图片/压缩包/未知格式 → `{ok:false, code:"unsupported", error:"unsupported: ..."}`。
- 返回（成功）：`{ok:true, text, chars, truncated, format, url, ms}`；`text` 最多 20000 字符（`MOVO_WEB_MAX_READ_CHARS`），`chars` 是截断前长度，`truncated=true` 表示还有更多。失败：`{ok:false, error, code?, format?, url?}`（错误也 HTTP 200；`/doc/read` 别名 `/file/read`）。
- 限制：PDF 抽文字依赖 PDF 本身有文本层（扫描件请用 `ocr_image`）；不解析站点的 JS 渲染，只读返回的字节；远程抓取不能读内网。

### `notify_send`
- 参数：`channel: "webhook"|"feishu"|"wecom"|"dingtalk"|"email"`（required）、`text: string`（required）、`webhook_url?`、`to?`、`subject?`、`title?`。
- 返回：成功 `{ok:true, channel, delivered:true, status, ms}`；失败 `{ok:false, channel, delivered:false, error, status?, code?, ms?}`（桥侧错误也是 HTTP 200）。
- 各渠道：
  - `webhook`：POST JSON `{title, text, source:"movo-web-tools", ts}`（`ts` 为毫秒时间戳）；2xx → delivered。
  - `feishu`：`{"msg_type":"text","content":{"text":"标题\n正文"}}`；`wecom` / `dingtalk`：`{"msgtype":"text","text":{"content":"标题\n正文"}}`（无 title 时就是正文）。
  - 飞书/企微/钉钉：要求 2xx，并且响应 JSON 中 `errcode`/`code`/`StatusCode` 为 0（或 `ok:true`）才算 delivered；否则 `{ok:false, delivered:false, error:"provider_error: …"/"provider_response_unrecognized"}`。**不重试、不验签**。
  - `email`：`to` 必填、`subject` 可选（默认 title 或「MOVO 通知」）；SMTP 配置从 `scripts/web-infra/notify.env`（`SMTP_HOST`、`SMTP_PORT`、`SMTP_USER`、`SMTP_PASS`、`SMTP_FROM`、`SMTP_STARTTLS`）或同名环境变量读取（环境变量优先）。`SMTP_HOST` 未配置 → `{ok:false, channel:"email", delivered:false, error:"smtp_not_configured"}`（HTTP 200）。端口 465 用 SMTP_SSL，其它端口按 `SMTP_STARTTLS=1|true|yes|on` 决定是否 STARTTLS；成功返回 `status:250`。本轮**没有真实发过任何邮件，也没有调用过真实飞书/钉钉/企微地址**。
- **webhook_url 允许的私网例外**（仅这几个主机）：`host.docker.internal`、`localhost`、`127.0.0.1`、`::1`，用于本地接收器/测试；**其它私网、回环、链路本地地址一律按 SSRF 拒绝**（`code:"blocked_private_address"`）。公网地址仍解析后必须全部为公网 IP；HTTP 连接固定到校验过的 IP。scheme 只允许 http/https。超时 15s（`MOVO_NOTIFY_TIMEOUT`）。
- 安全边界：webhook 载荷是模型给的 `text/title` 原样转发（不执行内容）；不要把密码/token 写进 `notify.env` 以外的任何文件。

`notify.env` 示例（**只写在宿主机，不入库**）：

```dotenv
SMTP_HOST=smtp.example.com
SMTP_PORT=465
SMTP_USER=notify@example.com
SMTP_PASS=__secret__
SMTP_FROM=notify@example.com
SMTP_STARTTLS=0
```

## 桥端点（宿主机 `0.0.0.0:17896`）

| 端点 | 输入 | 输出 |
|---|---|---|
| `GET /health` | — | `{ok:true, service:"movo-web-infra", version:"0.2.0", port, search:{engine}, extract:{engine}, ocr:{engine, available, error?}, export:{engine, formats:[docx,pdf,xlsx,md], chrome:bool, chromePath?, files_dir, pdfRead:bool, max_read_chars}, notify:{engine, channels:[...], smtp_configured:bool, local_webhook_hosts:[...]}}` |
| `POST /extract` | JSON `{url}` | 见上；失败 `{ok:false, error, code?, url}`（HTTP 200） |
| `POST /ocr` | JSON `{image_url}` 或 `{image_base64}` | 见上；失败 `{ok:false, error}`（HTTP 200） |
| `POST /doc/export` | JSON `{format, filename?, title?, content?, rows?, sheet_name?}` | 见上；失败 `{ok:false, error}`（HTTP 200） |
| `POST /doc/read`（别名 `/file/read`） | JSON `{url}` 或 `{path?}` | 见上；失败 `{ok:false, error, code?, format?}`（HTTP 200） |
| `POST /notify` | JSON `{channel, webhook_url?, to?, subject?, title?, text}` | 见上；失败 `{ok:false, channel, delivered:false, error, status?, code?}`（HTTP 200） |
| `GET /files/<filename>` | 文件名白名单：`^[A-Za-z0-9_\u4e00-\u9fff][A-Za-z0-9_.\-\u4e00-\u9fff]*$`，≤160 字符、不含 `..`、不能以 `.` 结尾 | 200 文件字节（`Content-Type` 按扩展名：docx/xlsx/pdf/md/html/csv/txt；`Content-Disposition: attachment; filename*=UTF-8''…`、`X-Content-Type-Options: nosniff`）；非法名 `400 {ok:false,error:"invalid_filename: …"}`；不存在/不可读 `404 {ok:false,error:"not_found"}` |
| `GET /sample/ocr-test.png` | — | 同目录 `sample/ocr-test.png`（`image/png`） |
| `GET /search?q=&n=` | **legacy**，`n` 1..10 默认 5 | `{ok, query, engine:"keenable", items:[...], error}`（失败也 HTTP 200；缺 `q` 为 400） |

通用：POST 仅 JSON 对象、≤24MB（超 413）；未知路径 404 JSON；所有响应 `Cache-Control: no-store`。

环境变量：`MOVO_WEB_INFRA_PORT`（默认 17896）、`MOVO_WEB_INFRA_PUBLIC_BASE`（导出返回的 url 前缀，默认 `http://host.docker.internal:<port>`）、`MOVO_CHROME_PATH`、`MOVO_PDF_TIMEOUT`（默认 80s）、`MOVO_WEB_MAX_READ_CHARS`（默认 20000）、`MOVO_NOTIFY_TIMEOUT`（默认 15s）、`MOVO_WEB_MAX_HTML_BYTES`、`MOVO_WEB_MAX_MARKDOWN_CHARS`、`MOVO_OCR_MAX_IMAGE_BYTES`、`MOVO_EXTRACT_TIMEOUT`、`MOVO_WEB_FETCH_TIMEOUT`、`MOVO_SEARCH_TIMEOUT`、`MOVO_MODSEARCH_NODE`、`MOVO_MODSEARCH_JS`、SMTP 变量（见上）。插件侧：`MOVO_WEB_INFRA_BRIDGE`（默认 `http://host.docker.internal:17896`）。

## 启动 / 复现

```powershell
$py = 'D:\movo-poc\movo\scripts\web-infra\.venv\Scripts\python.exe'
$node = 'D:\develop\dsh\resources\runtime\primary-runtime\dependencies\node\bin\node.exe'

# 0. venv（已在本机建好；重建时）
& 'C:\Users\28680\AppData\Local\Programs\Python\Python312\python.exe' -m venv D:\movo-poc\movo\scripts\web-infra\.venv
& $py -m pip install -i https://pypi.org/simple rapidocr-onnxruntime Pillow python-docx openpyxl pypdf

# 1. 手动启动桥（后台/隐藏窗口；日志写文件）
$env:PYTHONUNBUFFERED = '1'
Start-Process -FilePath $py -ArgumentList '-u','D:\movo-poc\movo\scripts\web-infra\bridge.py','17896' `
  -WorkingDirectory 'D:\movo-poc\movo\scripts\web-infra' -WindowStyle Hidden `
  -RedirectStandardOutput 'D:\movo-poc\poc\t105-evidence\bridge.log' `
  -RedirectStandardError 'D:\movo-poc\poc\t105-evidence\bridge.err.log'
# 健康检查：Invoke-RestMethod http://127.0.0.1:17896/health（version 0.2.0，export.chrome=true，ocr.available=true）

# 2. 自检（需要桥已运行；会真实导出 docx/pdf/xlsx/md、回读、调用本地临时 webhook 接收器）
& $node D:\movo-poc\movo\scripts\web-infra\selftest.mjs

# 3. 首次安装/重建（谨慎：会创建/更新 web-scout 的 instructions 并给非空 pluginIds 的 active Agent 追加绑定）
& $node D:\movo-poc\movo\scripts\web-infra\setup.mjs

# 4. 真实模型 E2E（T-0104a，headless Chrome / CDP 9407；约 1–5 分钟）
& $node D:\movo-poc\overlay-verify\t104-web-scout-e2e.mjs
```

**升级插件不要直接重跑 `setup.mjs`**：它会 PATCH `web-scout` 的 instructions/pluginIds、给所有非空 `pluginIds` 的 active Agent 追加绑定，可能与别人正在改的 Agent 冲突。T-0105b 的实际升级脚本在证据目录 `D:\movo-poc\poc\t105-evidence\upgrade-plugin.mjs`：只打包上传、verify、enable、等 `tool_names` 更新；**仅当插件 id 变化时**才会读最新 Agent、只 PATCH `{pluginIds}` 把旧 id 替换为新 id 再 publish，从不碰 `toolAllowlist`/`instructions`。本次上传后 `id` **未变**，所以没有动任何 Agent。

## 已安装与绑定结果（2026-12-26，live）

- 插件：`movo-web-tools@0.2.0`，id **`6b2fc688df4c5cecf8dce9cc`（与 0.1.0 相同，未变）**，enabled=true，scope=organization，source=upload，archive_id 见 `live-after.json`。
- 管理 API 的 `tool_names`：`["file_export","file_read","notify_send","ocr_image","web_extract"]`（**5 个，已无 `web_search`**）。
- availability：`session_exposed`，`reason:"invocation_not_verified"`，`plugin_version:"0.2.0"`，`discovered_tools`/`session_tools` 均为上述 5 个（checks package/runtime/session=true，invocation=false——**新版本尚未经真实模型调用验证**；0.1.0 的 `verified` 来自 T-0104a E2E，不能沿用给 0.2.0）。要升到 `verified` 需真实会话调用一次新工具（本轮未做，留给 lead/后续 E2E）。
- Agent 绑定未动（id 未变，全部仍然有效）：
  - `web-scout` `01ccf5716a2745f59f6e1b19d6b92a00` pv1，`pluginIds:["6b2fc688df4c5cecf8dce9cc"]`，`toolAllowlist:[]`。
  - `travel-roadbook` `fff484f612c04dc583f14afcc87eeed5` pv5（由其他票推进），`["6b2f420cdf4c5cecf8d895db","6b2fc688df4c5cecf8dce9cc"]`。
  - `poster-demo-mock` `01ae426935c74f28bb83ec6a7e2ae3e8` pv7，`["6b2e9997e3068194a8f36a1e","6b2fc688df4c5cecf8dce9cc"]`。
  - `a2ui-demo` `993bce561a5c44aeb68f21dc59e94375` pv2，`["6b2e8739e3068194a8f2d9ca","6b2fc688df4c5cecf8dce9cc"]`。
  - `pluginIds=[]` 的 active Agent 不动，自动看到全部已启用 org 插件（当前 12 个 active Agent 中的其余 8 个）。其中 `bid-desk` 的 `toolAllowlist` 已由其他票加入 `file_export`/`file_read`/`notify_send`（本票没改它）。
- 桥：listener PID **11040**（实际监听 17896；venv 启动器 PID 29532），`/health` 正常、`version=0.2.0`、`ocr.available=true`、`export.chrome=true`、`export.pdfRead=true`、`notify.smtp_configured=false`。日志 `D:\movo-poc\poc\t105-evidence\bridge.log`。

## 限制 / 残余风险

- **PDF**：依赖宿主机 Chrome/Edge headless（`--headless=new --disable-gpu --no-sandbox --no-pdf-header-footer --print-to-pdf` + 独立临时 profile）。本机 `C:\Program Files\Google\Chrome\Application\chrome.exe` 可用，样例 71KB / 0.7s，`pypdf` 能抽出中文。若机器没有 Chrome/Edge 且未设 `MOVO_CHROME_PATH`，`/health.export.chrome=false`，PDF 导出返回 `chrome_unavailable`。Markdown 包的 HTML 是简版样式（不追求排版还原）；HTML 文档原样渲染但需自带/缺省 UTF-8。Chrome 打印超时 80s，失败返回 `pdf_failed`/`pdf_timeout`。
- **HTML→docx 是简化转换**：只取 h1–h3/p/li/table/文本，不还原 CSS、图片、链接样式；Markdown 只支持常见块（标题、段落、列表、表格、围栏代码），不支持复杂嵌套/脚注。
- **xlsx** 单 sheet（`sheet_name` 清洗后 ≤31 字符）；复杂类型转字符串/JSON；不计算公式（读回时 `data_only=True`，公式无缓存值显示空）。
- **file_read** 只回文本，最多 20000 字符；PDF 需有文本层（扫描件用 `ocr_image`）；远程抓取受 4MB/20s/3 重定向限制，不渲染 JS。
- **文件目录不设配额、不自动清理、无下载鉴权**：`files/` 只有文件名白名单与路径穿越防护；桥监听 `0.0.0.0:17896`，同网段可达，不要导出敏感内容。导出文件名可被 `filename`/`title` 影响（已清洗，不允许目录与 `..`）。
- **通知**：不重试、不验签、无送达回执；webhook 仅白名单内本机主机可作私网例外，其它私网拒绝（公网 SSRF 同 `/extract`）；飞书/企微/钉钉成功判定看 2xx + `errcode`/`code`/`StatusCode`==0（或 `ok:true`）；`email` 未配置 SMTP 时返回 `smtp_not_configured`（HTTP 200），未做真实发信验证。真实群机器人/邮件均**未调用**。
- **web_search 已移除**：桥的 `/search`（Keenable，第三方免费渠道）仍可用但为 legacy、不入插件工具；旧的 `dist/setup.json` 仍记录 0.1.0 与 `web_search`，那是历史快照。`setup.mjs` 里的 `web-scout` instructions 仍引用旧说明——**本轮按「不改 live Agent instructions」约束没有重新 publish `web-scout`**，它的 instructions 仍是 0.1.0 时期的文本（含 `web_search`），等 owner 在合适时点重跑 setup 或由能力包票统一更新。`instructions.md` 源文件已更新为 0.2.0 版本。
- **文件与命名**：`MOVO_WEB_INFRA_PUBLIC_BASE` 默认 `http://host.docker.internal:<port>`（容器可达）；宿主机浏览器访问返回的 url 时请把 host 换成 `127.0.0.1`（`/files/` 本身不校验 Host）。
- 宿主机桥无鉴权（仅依赖内网/开发机环境）；不落审计日志（stdout 一行一请求，重定向到 `bridge.log`）；ThreadingHTTPServer 并发受 CPU 限制；插件无重试。
- OCR 只识别文字，不理解图片语义；对复杂版面、手写、模糊图效果有限；`venv` 不入库，新机器要重建并装 `python-docx openpyxl pypdf`。
- 未提交 git（由 lead 统一提交）；未改平台代码 `services/`、容器、旧 demo；未改任何 live Agent 的 `toolAllowlist`/`instructions`/其它字段。

## 验证与证据（T-0105b）

- 自检：`D:\movo-poc\poc\t105-selftest\selftest.mjs` 实跑 **`SELFTEST OK — 65 passed, 0 failed`**（exit 0，13790ms）；日志 `D:\movo-poc\poc\t105-selftest\selftest.log`（逐项）+ `selftest.run.log`（含启动前段）+ `selftest.json`（结构化 65 checks）。覆盖：
  - `/health`（v0.2.0、export/notify 字段）；插件静态 5 工具、schema 枚举、`render` 文本块、instructions 源（10 行、含 5 工具名、不含 `web_search`）；
  - 真实 `web_extract`（example.com，156 字符）与 `ocr_image`（样本 63 行，含「投标审校看板/覆盖率」）；SSRF 拒绝、非法 URL、缺参；
  - 真实导出 md / docx（Markdown 与 HTML 内容）/ xlsx（二维数组与对象数组）/ pdf：文件存在、字节数、魔数 `504b0304` / `%PDF-`；python-docx/openpyxl/pypdf 打开并抽出中文（pdf 41987 bytes、1 页）；
  - `/doc/read` 回读 md/docx/xlsx/pdf、公开 HTML（example.com）、缺文件、SSRF、`/files/` 下载 200、路径穿越 `..%2F` 与 `..%5C` → 400、缺失 → 404；
  - 非法 format、缺 content、xlsx 缺 rows；
  - `/notify`：本地临时 `http.server`（`127.0.0.1:<随机端口>`）真实收到 webhook JSON（`title/text/source:"movo-web-tools"/ts`）、飞书/企微/钉钉 payload 形状断言、非 2xx→`upstream_http_500`、provider errcode≠0→`provider_error`、私网 10.255.255.1 拒绝、非法 channel、缺 text、email 未配置→`smtp_not_configured`；
  - 插件 `execute()` 实测：`web_extract`、`ocr_image`、`file_export`→`file_read` 闭环、`notify_send` 到本地接收器、非法/缺参不 throw。
- 真实样例（直接打桥 `/doc/export`，从 `/files/` 下载到证据目录）：`D:\movo-poc\poc\t105-evidence\t105-sample.docx`（37441 bytes，PK）、`t105-sample.pdf`（71033 bytes，%PDF，1 页，含中文，0.7s）、`t105-sample.xlsx`（5197 bytes，PK，sheet「交付清单」）、`t105-sample.md`（633 bytes）。`export-evidence.json` 记录请求/响应/下载/魔数；`verify-samples.json` / `verify-samples.log` 记录 python-docx/openpyxl/pypdf 打开结果（中文正常、表格可读）。
- 插件升级证据：`D:\movo-poc\poc\t105-evidence\upgrade.log`、`upgrade.json`、`upgrade.run.log`；升级前后 live 快照 `live-before.json`、`live-after.json`（`probe-live.mjs` 产出）。上传 200 → 版本 0.2.0（id 未变）→ verify 200 → enable 200 → `tool_names` 5 个。回滚备份：`D:\movo-poc\poc\t105-evidence\rollback\movo-web-tools-0.1.0\{index.js,package.json,cordis.patch.yml,*.tgz}`（打包成功后把 `plugin/package/` 三文件换回并重新上传/verify/enable 即可；注意 0.1.0 的 tgz 在 `rollback/` 里有副本）。
- 历史（T-0104a）：0.1.0 的 E2E 证据在 `D:\movo-poc\poc\t104-evidence\`（真实模型 E2E 15/15，触发旧 `web_search`×9、`web_extract`×5、`ocr_image`×1；`verified` 即来自该轮）。0.1.0 的 `dist/setup.json` 是当时快照，不代表当前状态。

### 备注（历史遗留）

- 搜索 legacy 端点：`@liustack/modsearch` v5.10.17 的 `keenable` 引擎（免 key，可能限流）；0.2.0 不再暴露给模型。
- webxtract 是本地 ML，不调 LLM、不启浏览器；对非文章页可能只回 `bodyText`；最多 20,000 字符。
- 图片理解（`image_extract_facts`）仍未启用：平台能力目录有 `vision.extract_facts@v1`，但当前没有 vision 模型实例；`ocr_image` 只做文字识别。OCR 由本桥用 RapidOCR 实现，调研结论（dsh-ocr-local 等均为 DSH Web 客户端插件，装不进 runtime host）见 T-0104a 交付记录。
