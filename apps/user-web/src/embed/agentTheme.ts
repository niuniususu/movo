/**
 * 业务子 Agent 绑定的主题包解析（embed / ?agentKey= 入口）。
 *
 * 生效优先级（高 → 低）：
 *   1. `movo:init` 显式 theme（宿主覆盖，整个会话内保持 sticky）
 *   2. URL `?theme=`
 *   3. 已发布业务 Agent 的 `themeId`（GET /askai-api/api/business-agents/{key}）
 *   4. localStorage['movo.theme']
 *   5. 'default'
 *
 * 约定：
 * - 显式覆盖（movo:init theme / URL ?theme=）一旦出现就保持 sticky：之后
 *   `movo:init` 只切换 agentKey 时不会再用 Agent 主题覆盖它。
 * - Agent 返回的 themeId 为空 → 回退到用户本地主题（localStorage > default）；
 *   非空但未注册（非法）→ 回退到 default。
 * - Agent 信息获取失败（未登录 401 / 网络错误 / 404）→ 回退到基础主题。
 * - Agent 主题只作用于当前页面，不写入 localStorage['movo.theme']。
 *
 * 本模块是单例：useEmbedBridge 负责配置 agentKey 与 URL 主题，EmbedChat 在
 * 登录态（authToken）就绪后调用 refreshAgentTheme() 重新解析。
 */
import {
  applyTheme,
  DEFAULT_THEME_ID,
  normalizeThemeId,
  readStoredTheme,
} from '../theme/registry'

export const AGENT_THEME_API_BASE = '/askai-api/api/business-agents'
const AUTH_TOKEN_KEY = 'auth_token'

interface AgentThemeState {
  agentKey: string
  /** 已规范化的显式主题 id；空串表示没有显式覆盖。 */
  explicitTheme: string
  effectiveTheme: string
  onApplied: ((themeId: string) => void) | null
}

const state: AgentThemeState = {
  agentKey: '',
  explicitTheme: '',
  effectiveTheme: DEFAULT_THEME_ID,
  onApplied: null,
}

/** 每次解析自增；只有最后一次解析的结果可以落到 DOM 上。 */
let sequence = 0

type AgentThemeLookup =
  | { ok: true; themeId: string }
  | { ok: false }

let inflight: { cacheKey: string; promise: Promise<AgentThemeLookup> } | null = null

function readAuthToken(): string {
  try {
    return typeof localStorage === 'undefined' ? '' : (localStorage.getItem(AUTH_TOKEN_KEY) || '')
  } catch {
    return ''
  }
}

/** 没有显式覆盖、也没有可用 Agent 主题时的基础主题：localStorage > default。 */
function baseTheme(): string {
  return readStoredTheme() ?? DEFAULT_THEME_ID
}

function commitTheme(raw: unknown): string {
  const id = applyTheme(normalizeThemeId(raw))
  state.effectiveTheme = id
  state.onApplied?.(id)
  return id
}

async function lookupAgentTheme(key: string): Promise<AgentThemeLookup> {
  const token = readAuthToken()
  const cacheKey = `${key}\u0000${token}`
  if (inflight && inflight.cacheKey === cacheKey) return inflight.promise
  const promise = (async (): Promise<AgentThemeLookup> => {
    try {
      const headers: Record<string, string> = { Accept: 'application/json' }
      if (token) headers.Authorization = `Bearer ${token}`
      const response = await fetch(`${AGENT_THEME_API_BASE}/${encodeURIComponent(key)}`, {
        headers,
        credentials: 'same-origin',
      })
      if (!response.ok) return { ok: false }
      const payload = (await response.json()) as { themeId?: unknown } | null
      const raw = payload && typeof payload === 'object' ? payload.themeId : undefined
      return { ok: true, themeId: typeof raw === 'string' ? raw.trim() : '' }
    } catch {
      return { ok: false }
    }
  })()
  inflight = { cacheKey, promise }
  void promise.then(() => {
    if (inflight?.promise === promise) inflight = null
  })
  return promise
}

export function hasExplicitTheme(): boolean {
  return Boolean(state.explicitTheme)
}

export function currentAgentTheme(): string {
  return state.effectiveTheme
}

/**
 * 按当前状态解析并应用主题；返回最终生效的主题 id。
 * 并发调用时只有最后一次解析会写入 DOM。
 */
export async function resolveAgentTheme(): Promise<string> {
  const seq = ++sequence
  if (state.explicitTheme) return commitTheme(state.explicitTheme)
  const key = state.agentKey
  if (!key) return commitTheme(baseTheme())
  const lookup = await lookupAgentTheme(key)
  if (seq !== sequence) return state.effectiveTheme
  if (!lookup.ok) return commitTheme(baseTheme())
  return commitTheme(lookup.themeId || baseTheme())
}

/** 应用一次显式覆盖（movo:init theme）；此后保持 sticky。 */
export function setExplicitTheme(raw: string): string {
  sequence += 1
  state.explicitTheme = normalizeThemeId(raw)
  return commitTheme(state.explicitTheme)
}

/** 切换 agentKey 并按优先级重新解析（显式覆盖存在时不请求 Agent）。 */
export function setAgentKey(key: string): Promise<string> {
  state.agentKey = key.trim()
  return resolveAgentTheme()
}

/** 登录态 / token 变化后重新解析（例如 embed 内登录完成后拿到 Agent 主题）。 */
export function refreshAgentTheme(): Promise<string> {
  return resolveAgentTheme()
}

export interface ConfigureAgentThemeOptions {
  agentKey: string
  /** URL `?theme=` 的原始值；空串表示没有 URL 覆盖。 */
  urlTheme: string
  onApplied?: (themeId: string) => void
}

/**
 * 初始化：记录 agentKey / URL 主题并立即应用一次主题（同步返回当前生效值，
 * Agent 主题异步生效后通过 onApplied 通知）。
 */
export function configureAgentTheme(options: ConfigureAgentThemeOptions): string {
  state.agentKey = options.agentKey.trim()
  state.onApplied = options.onApplied ?? null
  const urlTheme = options.urlTheme.trim()
  if (urlTheme) {
    sequence += 1
    state.explicitTheme = normalizeThemeId(urlTheme)
    return commitTheme(state.explicitTheme)
  }
  state.explicitTheme = ''
  const base = baseTheme()
  commitTheme(base)
  if (state.agentKey) void resolveAgentTheme()
  return base
}
