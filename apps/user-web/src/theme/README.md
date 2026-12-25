# user-web 主题 token 层

主题包只改样式，不动消息解析与任何业务逻辑。

## 文件

| 文件 | 作用 |
|---|---|
| `src/styles/theme/tokens.css` | `:root` 定义 default 主题的 `--mv-*` 变量；`[data-mv-theme='acme']` 覆盖为 acme 主题包 |
| `src/styles/theme/apply.css` | 用变量覆盖关键界面区域（应用底色、侧栏、聊天区、气泡、输入框、主按钮、工具卡、产物卡等） |
| `src/theme/registry.ts` | `THEMES` 注册表（`themeId → { id, name, tokens }`）+ `applyTheme()` + 初始主题解析 |
| `src/theme/check-themes.mjs` | 无依赖静态校验脚本 |
| `src/main.ts` | 引入两份 CSS，启动时 `applyTheme(resolveInitialTheme())` |
| `src/embed/agentTheme.ts` | 业务子 Agent 绑定主题的解析（embed / `?agentKey=` 入口） |

## 如何切换主题

- URL：`/?theme=acme`（优先于本地存储；合法值会写回 `localStorage['movo.theme']`）
- 本地存储：`localStorage.setItem('movo.theme', 'acme')` 后刷新
- 缺省 / 非法值：回退 `default`
- 业务子 Agent 绑定：在 admin 的业务 Agent 上设置 `themeId`（如 `acme`），
  embed 页面带 `agentKey` 打开（`/?embed=1&agentKey=<key>`）即自动生效；
  普通页面带 `?agentKey=<key>` 同样解析。

### 生效优先级（高 → 低）

1. `movo:init` 消息里的 `theme`（宿主显式覆盖，整个会话内 sticky）
2. URL `?theme=<id>`
3. 已发布业务 Agent 的 `themeId`（`GET /askai-api/api/business-agents/{key}`）
4. `localStorage['movo.theme']`
5. `default`

- `movo:init` 只切换 `agentKey` 而不带 `theme` 时，会重新解析新 Agent 的主题；
  已有显式覆盖（`movo:init theme` 或 URL `?theme=`）时不会被 Agent 主题覆盖。
- Agent 的 `themeId` 为空 → 回退到 `localStorage['movo.theme']` / `default`；
  非空但未注册（非法）→ 回退 `default`；Agent 信息获取失败（未登录 / 404 / 网络）→ 回退基础主题。
- Agent 主题只作用于当前页面，不写入 `localStorage['movo.theme']`。
- embed 内登录完成后（`authToken` 就绪）会重新解析一次 Agent 主题。

主题包目录（id / name / description）由 chat-api 公开接口
`GET /askai-api/api/themes` 提供，清单在 `services/chat-api/app/api/endpoints/themes.py`，
与 `THEMES` 保持一致（校验脚本会比对）。

`applyTheme(id)` 只做一件事：把 `id` 写到 `document.documentElement.dataset.mvTheme`（即 `html[data-mv-theme]`），
CSS 变量随之切换。它不写内联样式，避免盖掉暗色模式与主题包 CSS。

## 如何新增一套主题

1. 在 `src/styles/theme/tokens.css` 末尾复制一份 acme 的 `[data-mv-theme='acme'] { ... }` 变量块，
   改名为新主题 id（小写字母 / 数字 / 连字符，例如 `[data-mv-theme='ocean']`），按需改值。
   至少保留 `:root` 中已有的全部 `--mv-*` 变量（校验脚本会逐项比对）。
2. 在 `src/theme/registry.ts` 的 `THEMES` 里新增同名条目：
   ```ts
   ocean: {
     id: 'ocean',
     name: 'Ocean',
     description: '一句话描述',
     tokens: { '--mv-bg': '#f0f7fb', /* … 与 tokens.css 的变量块逐项一致 */ },
   },
   ```
3. 运行校验与构建：
   ```bash
   node src/theme/check-themes.mjs
   pnpm run build
   ```
4. 在 `services/chat-api/app/api/endpoints/themes.py` 的 `THEMES` 里追加同 id / name / description 的条目，
   否则 `check-themes.mjs` 的主题清单一致性校验会失败。
5. 打开 `/?theme=ocean` 目视检查浅色与暗色模式（暗色模式 `html.theme-dark` 下主题层不生效，保持现有暗色观感）。

## 约定

- `apply.css` 的每条规则都以 `html[data-mv-theme]:not(.theme-dark)` 开头：
  提升优先级以覆盖 Tailwind 工具类 / Vue scoped 样式，**不使用 `!important`**；
  `:not(.theme-dark)` 是暗色模式门禁，保证 `html.theme-dark` 下主题层完全不生效。
- `tokens.css` 是变量值的唯一事实源；`registry.ts` 的 `tokens` 是镜像清单（供内省与校验）。
- default 主题的 token 值对齐原界面，因此 default 观感接近现状；acme 为暖砂底 + 墨绿主色 + 深绿侧栏。
- 主题只允许改颜色、圆角、阴影、内边距等外观，不新增业务类名依赖；选择器复用现有 DOM 类
  （`.app-shell`、`.app-sidebar`、`.sidebar-session-row`、`.composer-card`、`.composer-action__button`、
  `.assistant-content`、`.execution-v3`、产物卡的 `rounded-2xl border-slate-200 bg-white` 等）。
