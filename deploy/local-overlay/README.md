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
| `user-web.Dockerfile` | `FROM ...movo-user-web:latest` + `COPY dist/ /usr/share/nginx/html/`（构建上下文 = 暂存的 `dist/`） |
| `admin-web.Dockerfile` | `FROM ...movo-admin-web:latest` + `COPY dist/ /usr/share/nginx/html/`（同上；gateway 以 `/admin/` 暴露） |
| `build.ps1` | 一键重建：算 delta → 暂存 → `docker build` → 语法自检 →（可选）前端 dist/overlay → `docker compose up -d` → 等 healthy |
| `../../docker-compose.override.yml` | compose 自动合并：把 chat-api / admin-api / dsh-runtime-host / user-web / admin-web 指向 `:local` 镜像；并把 sandbox-manager / deployment-observer 的 `MOVO_SANDBOX_RUNTIME_IMAGE` 也指向本地 runtime-host 镜像 |
| `.gitignore` | 忽略 `.build/`（暂存目录与 MANIFEST） |

镜像命名：`registry.cn-beijing.aliyuncs.com/himovo-cn/movo-<svc>:local`
（`chat-api`、`admin-api`、`dsh-runtime-host`、`user-web`、`admin-web`）。可用 `-RegistryPrefix` / `-LocalTag` 调整。

**基础镜像固定**：脚本取本地 `...:latest` 的 `RepoDigests[0]` 作为 `--build-arg BASE_IMAGE=repo@sha256:...`，
所以之后即使再 `docker pull latest`，同一条命令仍基于当前这个 digest 重建（镜像 ID 不变）。

## 用法

```powershell
# 全量（后端 overlay + 前端 dist/overlay + compose up -d + 等 healthy）——t8 最终重建就是这一条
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
   时先 `pnpm install --no-frozen-lockfile`，`-SkipInstall` 可禁；`pnpm install` 可能因 ignored build scripts
   (esbuild/vue-demi) 退出 1，脚本只在确实没有 `node_modules` 时才失败）。脚本会把 node 所在目录前置到
   `PATH`（pnpm 的 package.json 脚本需要 `node`），并给 `run build` 加 `--config.verifyDepsBeforeRun=false`
   （否则 pnpm 会在构建前再跑一次 install 检查并以同样原因退出 1）。
   随后把 `apps/<app>/dist` 复制到 `deploy/local-overlay/.build/frontend/<app>/dist` 作为构建上下文
   （**不能直接用 `apps/<app>` 作上下文**：`apps/<app>/.dockerignore` 排除了 `dist/`，否则镜像里只会保留旧 bundle），
   再 `docker build -f deploy/local-overlay/<app>.Dockerfile --build-arg BASE_IMAGE=<repo@sha256:...> -t <prefix>-<app>:local <stage>`。
6. `docker compose -f docker-compose.yml -f docker-compose.override.yml up -d`（从仓库根目录执行，`.env` 自动加载，
   `COMPOSE_PROFILES=sandbox`），随后轮询 `docker compose ps -q <svc>` + `docker inspect` 直到三个后端服务 `healthy`。
   末尾打印每个服务的镜像 tag、文件数、base digest。

### 前端 overlay（已落地，t8）

- 构建产物：`apps/user-web/dist`、`apps/admin-web/dist`（`pnpm run build`）。
- Dockerfile：`deploy/local-overlay/user-web.Dockerfile`、`deploy/local-overlay/admin-web.Dockerfile`：
  `FROM registry.cn-beijing.aliyuncs.com/himovo-cn/movo-<app>:latest` + `COPY dist/ /usr/share/nginx/html/`。
  两个 web 镜像的 nginx root 均为 `/usr/share/nginx/html`（`nginx.conf` 实测）；base 镜像里的 `50x.html`、
  `ct4.js`、`favicon.png`、`movo-logo.png` 保留/被新 `dist/` 同名文件覆盖。
- 构建上下文：脚本暂存的 `deploy/local-overlay/.build/frontend/<app>`（内含 `dist/`），见上文第 5 步。
- `docker-compose.override.yml` 已把 `user-web`、`admin-web` 指向 `...-<app>:local`；gateway 不变（仍代理到这两个服务）。
- 以后重建：不带 `-SkipFrontend` 跑一遍 `build.ps1` 即可（会重新构建两个 dist + 两个镜像 + compose up + 等 healthy）。
- **重建后记得 `docker exec movo-gateway-1 nginx -s reload`**：chat-api 容器 IP 会变，gateway 的 nginx 会缓存旧 IP（502）。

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

## 2026-12-25 最终重建验证记录（t8，源码 HEAD dc2dd7b，工作区干净）

命令（不带 `-SkipFrontend`，全量）：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File deploy\local-overlay\build.ps1
# 之后：docker exec movo-gateway-1 nginx -s reload
```

构建结果（`docker image inspect <tag> --format '{{.Id}} {{.Created}}'`；`:local` 均为本地 tag，无 RepoDigest）：

| 镜像 | image ID | 构建时间 (UTC) | 内容 |
|---|---|---|---|
| `.../movo-chat-api:local` | `sha256:9612ead7ba926c3dcf1b0a8ed3ff09636339e81a324568aea740aa3c3adc37cc` | 2026-12-25T08:06:08Z | 23 文件 delta（含 `events_v1.py`、`knowledge_sources.py` 门禁、`dsh_chat.py` reasoning 消费、`main.py`）；base `movo-chat-api@sha256:55d0c55a…` |
| `.../movo-admin-api:local` | `sha256:34acce3dc2daf6d1111dcffd041171fe824ffa8275509def82e46a0b0eb94935` | 2026-12-25T08:06:11Z | 5 文件 delta（含 `POST /{id}/enable` + `reasoningLevel` 的 `business_agents.py`）；base `movo-admin-api@sha256:e5cc3c50…` |
| `.../movo-dsh-runtime-host:local` | `sha256:067d690e488f5e74bf7a3dcbde2e93da45ce1d148d96c63b52df1b9701a5f8bb` | 2026-12-25T07:54:10Z | 2 文件（`kernel-runtime.mjs`、`model-profile.mjs`）；base `movo-dsh-runtime-host@sha256:f5624d78…` |
| `.../movo-user-web:local` | `sha256:d215e0b47b949c5730b7db4fce15466588825e6464afb03fd4a07483337a6e9c` | 2026-12-25T08:05:28Z | `apps/user-web/dist`（入口 `assets/index-BdY3RYyI.js` + `assets/index-CFlXX7g3.css`）；base `movo-user-web@sha256:d3992005…` |
| `.../movo-admin-web:local` | `sha256:7c3153eb9797a67194aaa61c2dd4a8f57e011219178884257a6ce7ec93c15cd2` | 2026-12-25T08:05:29Z | `apps/admin-web/dist`（入口 `assets/index-0b77c580.js` + `assets/index-d997be9e.css`）；base `movo-admin-web@sha256:7a168ee5…` |

（`docker build` 带 provenance attestation，`docker image inspect` 的 Id 是 manifest list digest；容器 `Config.Image` 均为对应 `:local` tag。）

容器：`docker compose up -d` 后重建了 chat-api、admin-api、user-web、admin-web（`Config.Image` = `:local`），
`dsh-runtime-host` 复用已运行的 `:local` 容器；`docker exec movo-gateway-1 nginx -s reload` 成功（exit 0）。
`docker ps --filter 'name=^/movo-'` → **15 个容器全部 healthy**。

容器内容与源码/dist 的 sha256 逐一比对（`docker exec <c> sha256sum <path>` vs `Get-FileHash`）全部 MATCH：
chat-api `events_v1.py=87d6f0ef9985…`、`knowledge_sources.py=1fb8320aabf4…`、`dsh_chat.py=a1b358adc7ff…`、`main.py=db82ed65e3bf…`；
admin-api `business_agents.py=5ce7bd27dd11…`；runtime-host `kernel-runtime.mjs=bc2b1a611a62…`、`model-profile.mjs=8b6783162301…`；
user-web `index.html=7dcc4a944bbe…`；admin-web `index.html=cac4b2dae146…`。

端到端验收（脚本在仓库外 `D:\movo-poc\overlay-verify\`，日志 `final-*.log`）：

- HTTP：`GET /` 200、`GET /admin/` 200、`GET /?embed=1&agentKey=contract-review&theme=acme` 200；
  user-web 线上 index 引用 `assets/index-BdY3RYyI.js`（200, 458480B）+ `assets/index-CFlXX7g3.css`（200, 219295B）；
  admin 线上 index 引用 `/admin/assets/index-0b77c580.js`（200）+ `/admin/assets/index-d997be9e.css`（200）+ `BusinessAgentsPage-c132563f.js`（200）。
  线上 bundle 内容标记：user CSS `data-mv-theme`×53、`--mv-`×225、`data-mv-theme=acme]{--mv-bg: #f4eee2;…`；
  user 主 JS `--mv-`×144、`movo:ready/resize/session`、`toolAuth`×11、`agentKey`×15；
  线上懒加载 chunk `assets/ChatWindow.vue_vue_type_script_setup_true_lang-BlMBmOyg.js`（200, 803002B）含 `movo-card`×7、`risk-list`×2、`compare-table`×2、`checklist`×12、`data-card-version`×2；
  `ChatWindow-C7rQ2ekC.css`（200, 105770B）含 `movo-card`×10；admin `BusinessAgentsPage-c132563f.js` 含 `reasoningLevel`×9、`/enable`、`/versions`、`回滚`。
- 无头 Chrome（`final_browser.mjs`，CDP，exit 0 → `RESULT: FINAL BROWSER ACCEPTANCE PASSED`，consoleErrors=[]）：
  - `/admin/` SPA 启动；注入管理员登录态后 `/admin/business-agents` 渲染 `h1=业务子 Agent`，列表含 `contract-review`、`ver-agent`、`新建` 按钮、`搜索 key、名称或描述`。
  - 已登录 `/?embed=1&agentKey=contract-review&theme=acme`：`data-mv-theme=acme`、`--mv-bg=#f4eee2`、body 背景 `rgb(244,238,226)`、`[data-embed-shell]` 存在、无 `.app-shell`/`.app-sidebar`、composer 可输入。
  - 同 URL `theme=default`：`data-mv-theme=default`、`--mv-bg=#ffffff`、body 背景 `rgb(255,255,255)`；两套主题计算样式不同。
- 归一化事件 API v1：`node sdk/test/selftest.mjs`（`MOVO_TOKENS_FILE` + `MOVO_CREDENTIALS_FILE`）exit 0 →
  `GET public agent OK: 合同审查助手 / cards=1`、未知 agent → 404 `business_agent_not_found`、
  `stream OK: 48 events (46 message.delta, 1 message.done, 1 run.completed)`、`final message deltas match message.done.text: true`、`PASS agentKey=contract-review events=48 status=completed`。
- agentKey 业务上下文（`chat_after.py`）：`ver-agent` HTTP 200 → 以 `[AGENT-V1]` 开头（v1 快照指令生效；本次模型未选中 pinned skill，故无 `SKILL-MARKER-V1`）；
  `contract-review` HTTP 200 → 含「审查结论」「风险点」两节。
- toolAuth（`python tool_auth_test.py pass`，exit 0）：HTTP 200，调用 `askai_http_poc_auth_echo_88d2dd3c21`，回显 `authorization=Bearer ext-token-abc123`、`xApiKey=ext-key-xyz789`、`xCrmToken=crm-token-777`、`actor={mainId:null,userId:null}`。
- 版本回滚（`final_rollback.py`，exit 0 → `RESULT: ROLLBACK PASSED`）：对 `ui-test-agent`（v1/v2）先 `POST /{id}/enable`，
  `POST /{id}/activate/2` → GET `publishedVersion=2` 且 chat-api 容器内 `load_published_agent` 返回 `published_version=2`、instructions == v2 快照；
  `POST /{id}/activate/1` → `publishedVersion=1`、runtime 加载 v1 快照；最后 `POST /{id}/disable` 恢复 disabled，runtime 返回 None。
- 知识门禁（`t7_knowledge_gate_check.py`，exit 0 → `PASS: 14 assertions`）：pocuser document/chunk/preview 200；poclimited 三项均 403 `position_role_denied`；匿名 401。
- t9 回归（`business_agent_enable_reasoning_test.py`，exit 0 → `25/25 checks passed`）：enable 对未发布草稿 400；`reasoningLevel` PATCH/校验/清空/发布快照；disable→enable 保留 reasoningLevel 与 publishedVersion；chat-api `prepare_turn` 收到 agent 默认 reasoning_level，显式请求值优先。
- t7 负例（`t7_call_business_agent_negatives.py`，exit 0 → `PASS: 17 assertions`）：自绑定/环 400；unbound/链环/超深度/未绑定会话/缺参 全部被拒绝。
- 数据：`setup {completed:true, ready:true}`；知识统计 `total=2 indexed=2 failed=0`，文档「光谷项目验收纪要.md」「星河系统运维手册.md」仍在；
  mongo `knowledge_document_chunks=11`（重建前后一致）、`knowledge_documents=3` 均 indexed；重建前已有的 3 条 `end_user_sessions`（created 05:18/05:28/05:36 UTC）仍在，
  重建后为 9 条是 t7/t9 测试登录新增（08:03/08:04/08:10 UTC）；`chat_sessions`、`chat_messages`、`business_agent_versions` 只增不减（测试新增）。
  测试残留（均为 disabled）：`t7-cyca/t7-cycb/t7-child/t7-parent-8186254`、`t9-reasoning-agent`（v3）；`ui-test-agent` 保持 disabled/v1。
