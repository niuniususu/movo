# 模板参考实现（reference）

最小可复制骨架，演示一个「标准业务」需要写的全部东西（不含任何平台代码、不依赖 DSH 插件）：

| 文件 | 说明 |
|---|---|
| `mock-business.mjs` | 最小业务服务（`node:http`，零依赖）：`/health`、`POST /api/form-intent`、`POST /api/requests`、`GET /api/requests/{requestId}/reply`；只返回业务 JSON，**没有 `__movo_ui`** |
| `form.html` | 最小交互页表单：`contactName`、`need` 两个普通字段 + 真实上传 `file` 字段 `attachments`（只用宿主注入的 `window.MovoForm` helper，不自己上传） |
| `instructions.md` | Agent instructions 骨架：固定顺序、门禁提示、`{{OPEN_FORM_TOOL}}/{{CREATE_TOOL}}/{{DRAFT_TOOL}}` 占位符（setup 会替换成编译后的工具名） |
| `setup.mjs` | setup 骨架：健康检查 → 建/更新 external HTTP 工具 → 算编译名 → 建/更新 Agent（pages/file/flows/uiBindings）→ publish → 读回校验 → 公共接口探测 → 业务冒烟 → `dist/setup.json` |
| `e2e-skeleton.mjs` | E2E 骨架：可跑的 API 冒烟（自拉 mock、断言无 `__movo_ui`、验证绑定能物化指令）+ 浏览器级步骤注释 |

## 怎么用它

1. 复制 `reference/` 到 `scripts/<your-business>/`（不需要复制 `e2e-skeleton.mjs` 的话可删）。
2. 改写 `mock-business.mjs` 的接口与校验；需要进度卡时，照 [`../../complaint-demo/mock-service.mjs`](../../complaint-demo/mock-service.mjs) 加 `callbackToken` + 进度推送（404 退避重试）。
3. 改 `setup.mjs` 顶部常量 / `toolDefs()` / `buildConfig()`：工具名、地址、页面字段、flows 步骤、uiBindings。`compiledToolName()` 不要改（它复刻平台规则）。
4. 改 `form.html` 的字段与校验、`instructions.md` 的业务话术。
5. 本地自检：
   ```powershell
   $node = 'D:\develop\dsh\resources\runtime\primary-runtime\dependencies\node\bin\node.exe'
   & $node --check scripts/<your-business>/setup.mjs
   & $node scripts/<your-business>/e2e-skeleton.mjs      # 自拉 mock 的 API 冒烟
   ```
6. 启动业务服务后跑 setup（需 tokens）：
   ```powershell
   & $node scripts/<your-business>/mock-business.mjs      # 另一个终端
   & $node scripts/<your-business>/setup.mjs
   ```
   setup 对真实环境有副作用（建工具、发布 Agent）。只想要一次性验证的话用 `request-desk-template` 之类专属 key，验证后在 admin 侧停用/删除。
7. 浏览器级 E2E 按 `e2e-skeleton.mjs` 文件头注释在 `overlay-verify/` 里实现，并保留 `dist/setup.json` 作证据。

> 需要看「open_form → job → artifact」完整三步（进度卡、可编辑回复、批注修订）时，直接读
> [`../../complaint-demo/README.md`](../../complaint-demo/README.md) 与它的 `agent-config.mjs` / `mock-service.mjs`。
