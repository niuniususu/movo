# 本地 overlay 镜像（替代 docker cp）

把 fork（`feat/business-agents`）相对 ACR `latest` 镜像的源码改动固化成**可复现的本地镜像**，
不再依赖对运行中容器做 `docker cp` + 重启。适用于本机 PoC 栈（`D:\movo-poc\movo`，compose 项目 `movo`）。

## 为什么是「delta overlay」而不是整树 COPY

ACR 的 `latest` 镜像比 fork 的基线提交 `305ec75` **更新**：镜像里有一批上游新文件/新改动并不在仓库里。

| 服务 | 镜像比仓库多出的上游文件 | 镜像里比仓库新的文件 |
|---|---|---|
| chat-api | 9 个（如 `execution_isolation/task_lifecycle.py`、`services/password_recovery.py`、`dsh_runtime/model_gateway/context_guard.py`） | 24 个（如 `main.py` 之外的 `core/quota_policy.py`、`dsh_runtime/model_gateway/service.py`…） |
| admin-api | 3 个（`services/token_audit.py`、`services/token_question_search.py`、`services/token_usage_category.py`） | 7 个（`api/routes/analytics.py`、`services/token_report.py`…） |
| dsh-runtime-host | 0 | 0（容器与仓库一致） |

如果 `COPY services/chat-api/app /app/app` 整树覆盖，会把上面这些上游新代码回退成旧版。
因此 overlay **只复制 fork 相对 `305ec75` 的 delta**（`git diff --name-only --diff-filter=ACMR 305ec75 -- <dir>`
+ 该目录下未跟踪文件），这正是之前 `docker cp` 的那批文件；其余镜像内容原样保留。
另外，实测旧容器 `movo-chat-api-1:/app/app`、`movo-admin-api-1:/app/app` 里 docker cp 过的文件与仓库源码完全一致
（`movo-dsh-runtime-host-1:/app/src` 也一致），没有「只在容器里、不在源码里」的改动。

> 限制：overlay 只能加/覆盖文件。**删除文件**，或改动 `requirements.txt`、`entrypoint.sh`、`package.json`
> 等 `app/`、`src/` 之外的文件，脚本会直接报错——这些需要走完整镜像构建（`docker-compose.build.yml`）。
> 将来如果 ACR `latest` 再次更新，需要重新评估 `-BaseRef` 与上面的差异表。

## 组成

| 文件 | 作用 |
|---|---|
| `chat-api.Dockerfile` | `FROM ...movo-chat-api:latest` + `COPY app/ /app/app/` |
| `admin-api.Dockerfile` | `FROM ...movo-admin-api:latest` + `COPY app/ /app/app/` |
| `runtime-host.Dockerfile` | `FROM ...movo-dsh-runtime-host:latest` + `COPY src/ ./src/`（fork 的 `businessInstructions` 系统提示段落） |
| `build.ps1` | 一键重建：算 delta → 暂存 → `docker build` → 语法自检 →（可选）前端 dist/overlay → `docker compose up -d` → 等 healthy |
| `../../docker-compose.override.yml` | compose 自动合并：把 chat-api / admin-api / dsh-runtime-host 指向 `:local` 镜像；并把 sandbox-manager / deployment-observer 的 `MOVO_SANDBOX_RUNTIME_IMAGE` 也指向本地 runtime-host 镜像 |
| `.gitignore` | 忽略 `.build/`（暂存目录与 MANIFEST） |

镜像命名：`registry.cn-beijing.aliyuncs.com/himovo-cn/movo-<svc>:local`
（`chat-api`、`admin-api`、`dsh-runtime-host`）。可用 `-RegistryPrefix` / `-LocalTag` 调整。

**基础镜像固定**：脚本取本地 `...:latest` 的 `RepoDigests[0]` 作为 `--build-arg BASE_IMAGE=repo@sha256:...`，
所以之后即使再 `docker pull latest`，同一条命令仍基于当前这个 digest 重建（镜像 ID 不变）。

## 用法

```powershell
# 全量（后端 overlay + 前端 dist/overlay + compose up -d + 等 healthy）
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\local-overlay\build.ps1

# 只重建后端（前端还没就绪时；t6 就是这样跑的）
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\local-overlay\build.ps1 -SkipFrontend

# 只构建镜像，不重启栈；或只重建某个服务
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\local-overlay\build.ps1 -SkipFrontend -SkipUp
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\local-overlay\build.ps1 -SkipFrontend -Services chat-api
```

参数：`-BaseRef`（默认 `305ec75`）、`-RegistryPrefix`、`-LocalTag`（默认 `local`）、`-Services`、
`-SkipFrontend`、`-SkipInstall`、`-SkipUp`、`-SkipChecks`、`-HealthTimeoutSec`（默认 300）、
`-NodePath` / `-PnpmPath`（默认取 `MOVO_NODE_PATH` / `MOVO_PNPM_PATH`，否则 `PATH`，否则
`%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\{node\bin\node.exe,pnpm\bin\pnpm.cjs}`）。

执行策略禁止运行脚本时用 `powershell.exe -ExecutionPolicy Bypass -File ...`（本机默认策略即如此）。

### 脚本做了什么

1. 对每个服务计算 delta：`git diff --name-only --diff-filter=ACMR 305ec75 -- <GuardDir>` + 未跟踪文件；
   有删除或 `app/`、`src/` 之外的改动 → 报错退出（不静默丢改动）。
   仓库里**未提交**的改动也会被包含（以工作区源码为准）。
2. 把 delta 按容器内布局暂存到 `deploy/local-overlay/.build/<service>/`
   （`app/...` 或 `src/...`，另写 `MANIFEST.txt` 记录 base ref / base digest / HEAD / 文件列表）。
   Docker build context 就是该暂存目录，**不是仓库根**。
3. `docker build -f deploy/local-overlay/<service>.Dockerfile --build-arg BASE_IMAGE=<repo@sha256:...> -t <prefix>-<svc>:local <stage>`。
4. 构建后自检（`-SkipChecks` 可关）：chat-api / admin-api 用 `python compileall` 编译镜像内 `/app/app`；
   runtime-host 对每个改动的 `.mjs` 执行 `node --check`。
5. 前端（除非 `-SkipFrontend`）：`pnpm --dir apps/<app> run build` 产出 `apps/<app>/dist`（无 `node_modules`
   时先 `pnpm install --no-frozen-lockfile`，`-SkipInstall` 可禁）；若存在 `deploy/local-overlay/user-web.Dockerfile`
   / `admin-web.Dockerfile` 则再构建前端 overlay 镜像，否则只 warning。
6. `docker compose -f docker-compose.yml -f docker-compose.override.yml up -d`（从仓库根目录执行，`.env` 自动加载，
   `COMPOSE_PROFILES=sandbox`），随后轮询 `docker compose ps -q <svc>` + `docker inspect` 直到三个后端服务 `healthy`。
   末尾打印每个服务的镜像 tag、文件数、base digest。

### 前端 overlay 约定（交给 t-release-final / 前端成员）

- 构建产物：`apps/user-web/dist`、`apps/admin-web/dist`（`pnpm run build`）。
- Dockerfile：`deploy/local-overlay/user-web.Dockerfile`、`deploy/local-overlay/admin-web.Dockerfile`；
  构建上下文 = `apps/<app>`（这样 `dist/` 在上下文里）；内容形如
  `FROM registry.cn-beijing.aliyuncs.com/himovo-cn/movo-<app>:latest` + `COPY dist/ /usr/share/nginx/html/`。
- 同时把 `user-web`、`admin-web` 的 `image: ${MOVO_LOCAL_IMAGE_PREFIX:-...}-<app>:${MOVO_LOCAL_TAG:-local}`
  加进 `docker-compose.override.yml`（当前只加了后端三个 + 两个 sandbox runtime 环境变量）。
- 前端 Dockerfile 就绪后，不带 `-SkipFrontend` 跑一遍 `build.ps1` 即可。

## 回退到 ACR 镜像

```powershell
docker compose -f docker-compose.yml up -d   # 不合并 override
```

或临时把 `docker-compose.override.yml` 移走。本地 `:local` 镜像保留，随时可再切回。

## 2026-12-25 首次重建验证记录（t6）

- 命令：`powershell.exe -NoProfile -ExecutionPolicy Bypass -File deploy\local-overlay\build.ps1 -SkipFrontend` → 退出码 0。
- 构建结果（镜像 ID 取首次构建）：chat-api `0ef98265e783`（22 文件：19 个 fork delta + 队友新增的
  `api/endpoints/events_v1.py`、`api/endpoints/events_v1_selftest.py` 与 `main.py` 改动）、
  admin-api `f49a571f16cf`（5 文件）、runtime-host `c8749eafee43`（2 文件）。
- 容器：`movo-chat-api-1` / `movo-admin-api-1` / `movo-dsh-runtime-host-1` 均 `healthy`，`Config.Image` 为对应 `:local`；
  `movo-sandbox-manager-1`、`movo-deployment-observer-1` 因 `MOVO_SANDBOX_RUNTIME_IMAGE` 变化被重建，`healthy`；共 15 个 movo 容器全部 healthy。
- 容器内容对照（重建后容器 vs 重建前 docker cp 容器，忽略 CRLF）：
  - chat-api：仅 `main.py` 变化 + 新增 `events_v1.py`、`events_v1_selftest.py`（均为队友仓库源码）；其余 1174 个文件一致，
    9 个上游新文件仍在（如 `execution_isolation/task_lifecycle.py`），24 个上游新版本文件未被回退。
  - admin-api：与旧容器完全一致；7 个上游新版本文件保留。
  - runtime-host：与旧容器、与仓库均完全一致。
- 数据：`/admin-api/api/setup/status` → completed=true, ready=true；知识统计 total=2 indexed=2；知识文档仍为
  「光谷项目验收纪要.md」「星河系统运维手册.md」；mongo `knowledge_document_chunks=11`、`end_user_sessions=3` 重建前后不变
  （`chat_messages` 68→86、`chat_sessions` 34→42 为队友并发测试新增；`business_agents` 6→7 新增 `ui-test-agent`）。
- toolAuth：`python tool_auth_test.py pass` → HTTP 200，调用 `askai_http_poc_auth_echo_88d2dd3c21`，回显
  `authorization=Bearer ext-token-abc123`、`xApiKey=ext-key-xyz789`、`xCrmToken=crm-token-777`，`actor` 为空（伪造头被剥离）。
- 版本/技能/业务上下文：
  - `agentKey=ver-agent`（publishedVersion=1，`/versions` 返回 v1/v2 历史）→ 回复以 `[AGENT-V1] SKILL-MARKER-V1` 开头；
  - `agentKey=contract-review` → 回复包含「审查结论」「风险点」两节（`businessInstructions` 经 runtime-host overlay 注入生效）。
