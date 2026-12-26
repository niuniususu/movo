# sandbox-exec — 数据分析员专用沙箱执行器（T-0105c / GitHub #20）

给「数据分析 / 批处理 / 文档生成」类 Agent 用的受控代码执行器：Agent 通过一个 external HTTP 工具
**`sandbox_exec`** 把一段自包含的 Python / Node 代码交给宿主机上的小桥，由桥在一次性 Docker 容器里执行
（无网络、只挂本次临时目录、限内存/CPU/进程数/时长/输出），再以 JSON 返回 stdout/stderr/退出码。

> **当前状态（2026-12-26，未 rebuild chat-api 前）：STAGED。**
> `sandbox_exec` 已注册并设 `disabled`，`data-analyst` 已创建并发布；原因是运行中的 chat-api 镜像还没有
> T-0105c 的 `restricted` 可见性门——旧 compiler 不认识 `restricted`，此时若把工具置 `active`，所有
> **空 toolAllowlist** 的 Agent（以及非 Agent 聊天）都会看见它。`setup.mjs` 探测到门未加载时自动保持 disabled；
> rebuild chat-api 并重启后重跑 `setup.mjs` 会自动置 active 并用真实 compiler 复验。见「rebuild 后待办」。

## 文件

| 文件 | 作用 |
| --- | --- |
| `bridge.py` | 标准库 `http.server` 服务，默认 `0.0.0.0:17897`（`MOVO_SANDBOX_EXEC_PORT` 可覆盖）。`GET /health`、`POST /exec`。校验 → 并发闸 → 每小时配额 → `docker run` 一次性容器 → 截断输出 → JSON。也实现降级 local fallback（非隔离，见下）。 |
| `quotas.json` | `{per_hour:20, max_timeout_s:30, max_concurrent:2, max_output_bytes:65536}`，**每次请求热读**，改完即生效。 |
| `agent-config.mjs` | 纯配置/公式：外部 HTTP 工具定义（`config.restricted=true`）、编译名 `compiledToolName(id,'sandbox_exec')`、`data-analyst` 新 Agent payload、已有 Agent 的并集 PATCH。 |
| `instructions.md` | 数据分析员中文 instructions（含 `{{SANDBOX_EXEC_TOOL}}` 占位，setup 时换成真实编译名）。 |
| `setup.mjs` | 确认/自启桥 → 探测 chat-api 是否加载 restricted 门 → 创建/更新 external HTTP 工具 → 创建/更新/发布 `data-analyst` → 读回断言 → 跑真实 compiler 验证。幂等。 |
| `verify-profile.mjs` | 把 `verify-profile.py` 用 `docker cp`/`docker exec` 放进运行中的 chat-api，用**真实 compiler** 编译全部 active Agent 并做可见性断言。 |
| `verify-profile.py` | 上述容器内脚本（`AvailabilityStub` 只绕开与工具可见性无关的 vision 凭据检查）。 |
| `compiler_selftest.py` | 纯函数单测（不需要 DB）：真实 `ToolProfileDefinition` + `ModelProfileCompiler._apply_agent_tool_policy` + `ToolProfileCompiler._compile_http` 的 restricted 门断言。 |
| `selftest.mjs` | 真实打桥的端到端自检（45 项）。会临时把 `per_hour` 调成 2 再恢复、临时占用并发位、用一次性容器跑 `compiler_selftest.py`。 |
| `state/`、`dist/` | 运行态（配额桶、执行临时目录）与 setup 结果；`.gitignore` 忽略。 |
| `.gitignore` | `state/`、`dist/setup.json`、`__pycache__/`。 |

没有 `plugin/`：原因见「授权模型」。

## 架构

```
data-analyst（chat-api 编译 profile，toolAllowlist=[external_search, askai_http_sandbox_exec_<hash>]）
   │ 模型返回一个 external HTTP 工具调用：{code, language, stdin?, timeout_seconds?}
   ▼
chat-api external_tools.execute_runtime（平台既有链路，未改动）
   │ POST http://host.docker.internal:17897/exec   （config.timeoutSeconds=45）
   ▼
bridge.py（宿主机 0.0.0.0:17897，Python 标准库）
   │ 校验请求（code 非空 ≤100KB；language∈{python,node}；stdin ≤200KB；0.1 ≤ timeout ≤ 30）
   │ 并发闸（max_concurrent，等 0.5s，超时返回 concurrency_limit）
   │ 每小时配额（预留，超限 HTTP 200 + error=quota_exceeded + retry_after_s）
   ▼
docker run -i --rm --name movo-sandbox-<12hex> --network none --memory 256m --cpus 0.5 \
  --pids-limit 64 --read-only --tmpfs /tmp:rw,noexec,nosuid,size=16m --cap-drop ALL \
  --security-opt no-new-privileges -v <state/runs/run-xxxx>:/work:rw -w /work \
  --entrypoint python3|node <image> /work/code.py|code.js
   │ 代码写到 /work/code.* 以文件方式执行；stdin 通过 docker 的 -i + 管道送入
   ▼
{ok, exit_code, stdout, stderr, duration_ms, truncated, language, executor, isolation, timeout_seconds, request_ms}
```

- 工具是**平台现有机制**的 external HTTP 工具，没有引入新依赖。平台另有内部能力 `data.run_script@v1`
  （`run_script`），但依赖 `MOVO_SANDBOX_MANAGER_URL`（当前 chat-api 为空）与 `movo-sandbox-script` 镜像
  （本机没有），所以没有走那条路。
- `ok:true` 只表示「容器里的进程跑完了」；用户代码 `exit_code` 可能非 0。`ok:false` 的 `error` 是
  `timeout` / `quota_exceeded` / `concurrency_limit` / `invalid_request` / `executor_unavailable` 等。
- stdout / stderr 分别截断到 `max_output_bytes`（65 536 字节），任一被截断 `truncated=true`（不区分是哪个流）。
- 超时：桥自己 `docker rm -f <name>` 并回收，返回 `error:"timeout"`、`exit_code:null`。请求超时不含排队前的校验。

## 授权模型：显式授权才可见

**机制：`config.restricted` → 编译期 `ToolProfileDefinition.restricted` → `_apply_agent_tool_policy` 门。**
只改了 chat-api profile 的两个文件（本票自己的改动，未碰并发票的搜索/provider 文件）：

- `services/chat-api/app/dsh_runtime/profile/tools.py`
  - `ToolProfileDefinition` 新增 `restricted: bool = Field(default=False, exclude=True)`；
    **`exclude=True` 让 `model_dump()` 不带这个字段**——runtime-host 的 profile 线协议不变，既有 profile hash 不变。
  - `_compile_http` / `_compile_mcp`：`config.restricted is True` → `restricted=True`，其他工具默认 False。
- `services/chat-api/app/dsh_runtime/profile/compiler.py` `_apply_agent_tool_policy`：
  - `restricted` 工具**只有**在 Agent 的 `toolAllowlist` **显式包含其编译名**时可见；
  - `toolAllowlist` 为空（通常语义 = 全部工具）**不**授予 restricted 工具；
  - 非 Agent 聊天永远看不到 restricted 工具；
  - 非 restricted 工具保持原有语义（空 allowlist = 全部；非空 = 只列出的）。

| 场景 | restricted 工具 | 普通工具 |
| --- | --- | --- |
| 非 Agent 聊天（agent=None） | 隐藏 | 可见（链式工具仍隐藏） |
| Agent，allowlist 为空 | **隐藏** | 可见 |
| Agent，allowlist 显式含编译名 | **可见** | 仅按 allowlist |
| Agent，allowlist 非空但不含它 | 隐藏 | 仅按 allowlist |

**为什么不用插件**：org 级已启用插件对 `pluginIds=[]` 的 Agent 自动可见（`session-composer.mjs::enterpriseToolNames`
`names.push(...pluginTools)` 也不经 toolAllowlist 过滤）。用插件注册 `sandbox_exec` 无法做到「默认隐藏、显式授权
才可见」，除非再给插件工具造一套同样的门。external HTTP 工具天生在 allowlist 管辖区，加一个 restricted 标记即可；
也不需要安装任何新插件。

**data-analyst 的值**（发布后读回，2026-12-26 14:45 UTC 实测）：

- id `bb1ff23af95948e39ee92b67e310b2ca`，key `data-analyst`，name `数据分析员`，status `active`，publishedVersion 5
- `toolAllowlist = ["external_search", "askai_http_sandbox_exec_0da2c32b2f"]`
  （`external_search` 是并发票加入的，setup 的并集合并保留了它；sandbox 编译名由 `askai_http_<name>_<sha256("http:{toolId}:{name}")[:10]>` 计算）
- `pluginIds = []`（我们不动它）。**注意**：平台语义下 `pluginIds=[]` 会继承当前 4 个 enabled org 插件
  （dsh-a2ui、movo-poster-mock-tools、movo-travel-tools、movo-web-tools）——这是既有行为，与本票 restricted 门无关；
  `sandbox_exec` 仍然只对 data-analyst 可见。真实编译快照见 `poc/t105-evidence/setup.json` 的 `compileVerify`。
- 工具 id `f3b5b35c41694acead9bd69f4e315411`，`name=sandbox_exec`，type `http`，`config.restricted=true`，
  `config.url=http://host.docker.internal:17897/exec`，`method=POST`，`timeoutSeconds=45`，`riskLevel=dangerous`，
  `inputSchema` 4 个 Body 参数（code、language 必填；stdin、timeout_seconds 可选）。当前 **status=disabled（staged）**。

因为 instructions 里原本写「你唯一的工具是…」与实际（还存在 external_search 与继承的 org 插件工具）不符，已改成
「执行代码的唯一工具是 sandbox_exec；平台可能还给其它基础/插件工具，但写代码、算数、批处理一律走它」。

## 隔离

Docker 优先；每次请求一个全新容器并在结束后删除（`--rm`）：

- `--network none`：只有 loopback；`urlopen('http://example.com')` 失败（实测 `exit_code=7`，输出 `NETWORK_DENIED URLError`）。
- `--memory 256m --cpus 0.5 --pids-limit 64`：容器内 cgroup 实测 `memory.max=268435456`、`cpu.max=50000 100000`、`pids.max=64`。
- `--read-only` + `--tmpfs /tmp:rw,noexec,nosuid,size=16m` + `--cap-drop ALL --security-opt no-new-privileges`：
  根目录实测只读（写 `/evil.txt` 得 `OSError`）；可写只有挂载的 `/work`（本次 `mkdtemp`）和 `/tmp`。
- 只挂载 `scripts/sandbox-exec/state/runs/run-xxxx` 到 `/work`；代码写到 `code.py` / `code.js` 以文件方式执行；
  不挂 docker socket、不挂宿主机目录。容器内 `os.listdir('/')` 是镜像根（`.dockerenv` 存在），无 `C:/`、`D:/`。
- stdin 通过 `docker run -i` + 管道送入（`-i` 必需，否则容器立即 EOF；已自检）。
- 镜像自动探测（`docker image inspect` / 运行容器镜像）：
  - Python：`movo-sandbox-manager:latest`（运行中 `movo-sandbox-manager-1` 的镜像，实测最快，python3.10）；备选
    `movo-document-parser:latest`、`movo-chat-api:local`；
  - Node：`movo-dsh-runtime-host:local`（node v24.22.2）；
  - 可用 `MOVO_SANDBOX_EXEC_PYTHON_IMAGE` / `MOVO_SANDBOX_EXEC_NODE_IMAGE` 覆盖。
- 输出在子进程管道层限流读取并截断到 `max_output_bytes`，不会把无限输出读进内存。
- 临时目录在请求结束时清理（`state/runs/run-*`）。

**降级**：`MOVO_SANDBOX_EXEC_EXECUTOR=local`（或 docker 不可用/镜像探测失败时 auto）会退到本机受限 subprocess
（临时 cwd、最小环境变量、超时、输出截断）。**这不是隔离**：能访问宿主文件系统/网络。此时 `/health` 与 `/exec`
返回 `executor:"local", isolation:"none", degraded:true`；`setup.mjs` 会把工具保持 disabled。README 与
`health.degraded` 都明确标注，不要把 local 模式当成安全沙箱。

## 配额与并发

- `quotas.json`：`per_hour`（默认 20）、`max_timeout_s`（30）、`max_concurrent`（2）、`max_output_bytes`（65536）。
  每次 `/exec` 热读，不用重启桥。`state/quota.json` 存滚动一小时的桶（`{version,buckets:{key:[ts,…]}}`），重启保留。
- 桶键：请求里 `agent_key` 优先，其次 `session_id`（前缀 `session:`），都没有则 `"default"`。
  **平台 external HTTP 工具链路目前不会传 agent_key/session_id**（`execute_runtime` 只转发 inputSchema 声明的字段），
  所以真实 Agent 调用共用 `default` 桶；`agent_key`/`session_id` 目前只供直调/测试用（桥已支持）。
- 超配额：HTTP **200**，`{ok:false, error:"quota_exceeded", retry_after_s:<1..3600>, quota_key, per_hour, used}`。
  先做并发闸；只有拿到并发位才扣配额。
- 并发：`max_concurrent=2` 时第 3 个同时请求最多等 `MOVO_SANDBOX_EXEC_QUEUE_WAIT_S`（默认 0.5s），
  等不到返回 `{ok:false,error:"concurrency_limit",retry_after_s:1}`（不扣配额）。

## 启动 / 配置 / 自检

所有命令在 `D:\movo-poc\movo` 下；node 用
`D:\develop\dsh\resources\runtime\primary-runtime\dependencies\node\bin\node.exe`（下文记作 `$node`），
宿主机 python 用 `C:\Users\28680\AppData\Local\Programs\Python\Python312\python.exe`（标准库即可）。

```powershell
# 1) 手动起桥（setup 也会自动起；已在跑就不要重复起）
Start-Process -FilePath 'C:\Users\28680\AppData\Local\Programs\Python\Python312\python.exe' `
  -ArgumentList 'D:\movo-poc\movo\scripts\sandbox-exec\bridge.py' -WindowStyle Hidden

# 2) 健康检查
Invoke-RestMethod http://127.0.0.1:17897/health
# 期望：service=movo-sandbox-exec, executor=docker, isolation=docker, degraded=false,
#       quotas.per_hour=20, max_timeout_s=30, max_concurrent=2, max_output_bytes=65536, pid

# 3) 注册工具 + 创建/发布 data-analyst + 真实 compiler 验证（幂等；staged 会自动保持 disabled）
& $node scripts\sandbox-exec\setup.mjs

# 4) 端到端自检（真实打桥；45 项；会临时改 quotas.per_hour=2 后恢复）
& $node scripts\sandbox-exec\selftest.mjs
# 日志 D:\movo-poc\poc\t105-selftest\sandbox-selftest.log（+ .json）
# 本次通过后复制到 D:\movo-poc\poc\t105-evidence\sandbox-selftest.{log,json}

# 5) 单跑 compiler 门单测（临时容器，不改运行中的 chat-api）
docker run --rm --network none `
  -v D:/movo-poc/movo/services/chat-api:/src:ro `
  -v D:/movo-poc/movo/scripts/sandbox-exec:/test:ro `
  -v D:/movo-poc/poc/t105-selftest/compiler-work:/work -w /work -e PYTHONPATH=/src `
  --entrypoint python3 registry.cn-beijing.aliyuncs.com/himovo-cn/movo-chat-api:local `
  /test/compiler_selftest.py

# 6) 单跑真实 profile 验证（运行中的 chat-api）
& $node scripts\sandbox-exec\verify-profile.mjs --mode staged   # rebuild 前
& $node scripts\sandbox-exec\verify-profile.mjs --mode active   # rebuild 并重跑 setup 后
```

桥的日志：`D:\movo-poc\poc\t105-evidence\sandbox-bridge.log`（JSON 行，一次 exec 一行）。**当前桥 PID** 见下。
停桥：`Stop-Process -Id <health.pid> -Force`（先确认命令行是 `scripts/sandbox-exec/bridge.py`）。
setup 写出的结果：`scripts/sandbox-exec/dist/setup.json` 与 `D:\movo-poc\poc\t105-evidence\setup.json`（不含 token）。

环境变量（桥）：`MOVO_SANDBOX_EXEC_PORT`(17897) / `_HOST`(0.0.0.0) / `_QUOTAS` / `_STATE` / `_RUNS` /
`_EXECUTOR`(auto|docker|local) / `_PYTHON_IMAGE` / `_NODE_IMAGE` / `_NODE` / `_QUEUE_WAIT_S`(0.5)。
setup 额外：`MOVO_BASE_URL`、`MOVO_TOKENS`、`MOVO_SANDBOX_EXEC_PUBLIC_URL`、`_LOCAL_URL`、`_EVIDENCE`、
`_CHAT_CONTAINER`、`_ASSUME_GATE=1`（跳过门探测，谨慎）、`_FORCE_ACTIVE=1`（忽略降级/门，仅调试）、
`_SETUP_OUT`、`_HEALTH_ATTEMPTS`。

## rebuild 后待办（lead）

运行中的 chat-api 还是旧镜像（`ToolProfileDefinition.restricted` 不存在）。本票**不自行 rebuild/重启**。请在
合并/统一重建时执行：

```powershell
cd D:\movo-poc\movo
powershell.exe -NoProfile -ExecutionPolicy Bypass -File deploy\local-overlay\build.ps1 -Services chat-api -SkipFrontend
# 如该脚本不重启容器，再按你们常规方式重启 chat-api（由 lead 做；本票未动运行中的 chat-api 容器）
& $node scripts\sandbox-exec\setup.mjs
```

期望：`setup.mjs` 输出 `restricted gate: {"loaded":true...}`，`SETUP OK … "staged":false,"toolStatus":"active"`；
它会 PUT 工具并 PATCH 为 active、重新发布 data-analyst（保留 external_search 及以后其他票加的 allowlist 条目、
不动 pluginIds）、再跑 `verify-profile --mode active`。active 模式断言：

- raw 工具里有 `askai_http_sandbox_exec_0da2c32b2f` 且 `restricted=true`，序列化输出不含 `restricted` 键；
- `data-analyst` 的编译 profile **包含**该编译名；
- 其余全部 active Agent（含 9 个空 allowlist 的：a2ui-demo、web-scout、t87-a2ui-*、t77-tool-approval-agent、
  workflow-demo、sales-consultant、procurement、contract-review）与**非 Agent**（agent_key=None）的编译 profile
  **都不包含**任何 `sandbox_exec` 编译名；
- 编译不崩、其他工具数不变（staged 快照里 poster-agent=4、bid-desk=5、web-scout=39 等）。

若想手动再验：

```powershell
& $node scripts\sandbox-exec\verify-profile.mjs --mode active --expect askai_http_sandbox_exec_0da2c32b2f
# 也可用 admin-api：GET /admin-api/api/tools → sandbox_exec.status 应为 active；
# GET /admin-api/api/business-agents → data-analyst.toolAllowlist 含编译名，其余 Agent 不含。
```

回滚：`PATCH /admin-api/api/tools/<toolId> {"status":"disabled"}`（工具立刻对所有 Agent 不可见）；或把
data-analyst 的 allowlist 去掉编译名。不要把工具在**旧 chat-api** 上置 active（会暴露给空 allowlist 的 Agent）。

## 本次实测证据（2026-12-26）

- **桥**：PID 27548（重启后由 setup 自启），`0.0.0.0:17897`，executor=docker，isolation=docker，degraded=false，
  quotas {20,30,2,65536}，version 0.1.0。日志 `poc/t105-evidence/sandbox-bridge.log`；setup 四次日志 `setup-run1..4.log`。
- **selftest 45/45**（`poc/t105-selftest/sandbox-selftest.log` + `.json`，已复制到 t105-evidence）：
  - python `print(1+2)` → stdout `3\n`；`print(sum(range(1,101)))` → `5050\n`；node `console.log("hi")` → `hi\n`；
  - stdin `hello sandbox` → `13\nHELLO SANDBOX\n`；`sys.exit(3)` → `ok:true, exit_code:3, stderr:"bad thing\n"`；
  - timeout：sleep 20 + timeout_seconds 1.5 → `ok:false,error:"timeout",exit_code:null`（request 1.7s）；test 后无
    `movo-sandbox-<12hex>` 残留容器（`movo-sandbox-manager-1` / `movo-sandbox-egress-1` 是平台常驻，过滤器已排除）；
  - 大输出 `print("x"*300000)` → `truncated:true`，stdout 65536 字节；
  - 非法 language `ruby` → HTTP 200，`invalid_request`；
  - 网络：`NETWORK_DENIED URLError`，exit_code 7（断言非 0 且无 `NETWORK_OK`）；文件系统：`hostD=false, hostUsers=false, rootWrite=OSError, workWrite=allowed, rootHasDockerenv=true`；
    cgroup：`memory.max=268435456`, `cpu.max="50000 100000"`, `pids.max=64`；
  - 配额：临时 `per_hour=2` 同一 `agent_key` 前两次 ok，第 3 次 `quota_exceeded`、HTTP 200、`used:2, per_hour:2, retry_after_s:3599`；测后恢复 `per_hour=20` 并经 /health 确认；
  - 并发：同时 3 个 sleep 2.5s → 2 个 ok（exit 0）、1 个 `concurrency_limit`（约 3.3s 内）；
  - 编译单测：容器内 `compiler_selftest.py` 22/22；
  - 清理：删除自检的 `selftest-*` 配额桶（27 个），保留既有 `manual-probe` 键。
- **setup（staged）**：所有 checks 通过；`out.ok=true, staged=true`；真实 compiler staged 验证：data-analyst 0 工具
  （工具 disabled），其余 Agent 快照 4/5/6/39/42/1 等与改动前一致，均无 sandbox 编译名；15 个其他 Agent 的
  allowlist 无 sandbox 名；其中 9 个为空 allowlist。`data-analyst` id `bb1ff23af95948e39ee92b67e310b2ca`，
  v5，`toolAllowlist=["external_search","askai_http_sandbox_exec_0da2c32b2f"]`，`pluginIds=[]`。
  工具 id `f3b5b35c41694acead9bd69f4e315411`，status `disabled`，`restricted=true`。
- **compiler 门单测 22/22**（`poc/t105-selftest/compiler-selftest.out.txt`，已复制 t105-evidence）：
  空 allowlist 下 restricted 被剔除；显式含 restricted 的 allowlist 只看得到它；非 restricted 行为不变；
  agent None 时 restricted 与链式工具都隐藏；`_compile_http` 读 `config.restricted`，`model_dump` 不含 restricted；
  inputSchema required={code,language}、timeout_ms=45000、risk=dangerous；sub-agent delegate 行为不变。

## 已知限制 / 偏差 / 未覆盖

1. **未激活（staged）**：rebuild 前工具 disabled；`data-analyst` 在旧 compiler 下目前只编译出 `external_search`
   （allowlist 里的 sandbox 名指向 disabled 工具）。rebuild + 重跑 setup 后才会出现 `sandbox_exec`。
   未做「真实 LLM 对话调用 sandbox_exec」的端到端（需要 rebuild + 模型走一轮）；做了桥、工具注册、真实 compiler
   可见性与单测三层验证。
2. **真实调用只按 `default` 计配额**：external HTTP 工具链路不传 agent_key/session_id（不改并发票的
   external_tools/搜索文件）。若以后要按 Agent 配额，需要 chat-api external_tools 转发 agent_key/session——本票没改。
3. **`pluginIds=[]` 继承 enabled org 插件**（平台既有语义）：data-analyst 还会看到 4 个 enabled 插件及
   `external_search`（并发票加入 allowlist）。`sandbox_exec` 本身仍严格 restricted。没有为了排除插件去填充假 id。
4. **降级 local 模式不是隔离**（见上）；`setup` 不会在 local 模式启用工具。当前桥是 docker。
5. **桥没有鉴权**，绑定 `0.0.0.0`（让容器内的 `host.docker.internal` 可达）。仅适合本机开发栈；外网暴露需另加
   反代/防火墙/令牌。`/exec` 只接受 JSON 代码执行，不能指定命令或挂载。
6. 只保证 Python/Node 标准库；容器镜像里没有常用第三方数据包（pandas/numpy…）的保证，instructions 要求不假设可用。
7. 不做 `/work/out/*` 文件收集（读多写少，回传只看 stdout/stderr 与截断标记）。
8. 输出上限是 stdout/stderr 各 `max_output_bytes`（合计最多 2×）；`truncated` 不指明哪个流。
9. **Windows Docker CLI 并发偶发**：一次 selftest 中两个同时 `docker run` 之一在 ~200ms 退出 `0xC000013A`
   （STATUS_CONTROL_C_EXIT）且无输出；已为该「无输出 + 该退出码」签名加一次重试（`docker_cli_retry` 日志），其后
   自检复跑 45/45，额外 9 轮并发探针均正常。若再遇到，第一看日志里的 `docker_cli_retry`。
10. `selftest.mjs` 会短暂写 `quotas.json`（per_hour=2）并在 finally 恢复；测后已核对为 20。会清理 `selftest-*` 配额桶。
11. 未改任何其他票文件（web-infra、capability-packs、搜索 provider、bid-desk allowlist 等）——只改/新增：
    `services/chat-api/app/dsh_runtime/profile/{compiler.py,tools.py}` 与 `scripts/sandbox-exec/**`。
12. 未 git commit（按指示）。
