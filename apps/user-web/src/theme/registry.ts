/**
 * MOVO user-web 主题注册表。
 *
 * 主题包只改变样式：CSS 变量值住在 src/styles/theme/tokens.css，
 * 本文件是主题清单（id → { id, name, tokens }）+ 应用主题的入口。
 * `tokens` 是 tokens.css 对应变量块的镜像（用于内省 / 校验，运行时不写内联样式，
 * 否则会盖掉暗色模式与主题包 CSS）。两份值由 src/theme/check-themes.mjs 校验一致。
 *
 * 启动基础主题（resolveInitialTheme）：URL `?theme=<id>` > localStorage['movo.theme'] > 'default'。
 * 带业务 Agent 的页面（embed / `?agentKey=`）会在其上叠加 Agent 绑定的主题包，
 * 完整优先级见 src/embed/agentTheme.ts：
 *   movo:init theme > URL `?theme=` > agent.themeId > localStorage['movo.theme'] > 'default'。
 * 未知 / 非法的 theme 值一律回退到 default。
 */

export type ThemeTokenMap = Readonly<Record<string, string>>

export interface ThemeDefinition {
  id: string
  name: string
  description: string
  tokens: ThemeTokenMap
}

export const DEFAULT_THEME_ID = 'default'
export const THEME_STORAGE_KEY = 'movo.theme'
export const THEME_QUERY_PARAM = 'theme'

export const THEMES: Readonly<Record<string, ThemeDefinition>> = {
  default: {
    id: 'default',
    name: 'MOVO Default',
    description: '接近现有观感的蓝白浅色主题',
    tokens: {
      '--mv-bg': '#ffffff',
      '--mv-surface': '#ffffff',
      '--mv-surface-2': '#f8fafc',
      '--mv-surface-3': '#f1f5f9',
      '--mv-text': '#1e293b',
      '--mv-text-strong': '#0f172a',
      '--mv-text-muted': '#64748b',
      '--mv-text-subtle': '#94a3b8',
      '--mv-border': '#e2e8f0',
      '--mv-border-strong': '#cbd5e1',
      '--mv-brand': '#2563eb',
      '--mv-brand-hover': '#1d4ed8',
      '--mv-brand-fg': '#ffffff',
      '--mv-brand-soft': '#eff6ff',
      '--mv-brand-soft-strong': '#dbeafe',
      '--mv-brand-shadow': 'rgba(37, 99, 235, 0.25)',
      '--mv-link': '#2563eb',
      '--mv-link-strong': '#1d4ed8',
      '--mv-accent': '#2563eb',
      '--mv-success': '#059669',
      '--mv-warning': '#b45309',
      '--mv-danger': '#dc2626',
      '--mv-focus-ring': 'rgba(15, 23, 42, 0.05)',
      '--mv-radius-sm': '8px',
      '--mv-radius': '12px',
      '--mv-radius-lg': '16px',
      '--mv-radius-pill': '999px',
      '--mv-shadow': '0 1px 2px rgba(15, 23, 42, 0.05)',
      '--mv-shadow-lg': '0 12px 32px rgba(15, 23, 42, 0.10)',
      '--mv-sidebar-bg': '#f8fafc',
      '--mv-sidebar-border': 'rgba(203, 213, 225, 0.85)',
      '--mv-sidebar-text': '#1e293b',
      '--mv-sidebar-text-strong': '#0f172a',
      '--mv-sidebar-muted': '#64748b',
      '--mv-sidebar-item-text': '#475569',
      '--mv-sidebar-hover-bg': 'rgba(226, 232, 240, 0.56)',
      '--mv-sidebar-active-bg': '#ffffff',
      '--mv-sidebar-active-border': 'rgba(203, 213, 225, 0.85)',
      '--mv-sidebar-active-text': '#1d4ed8',
      '--mv-sidebar-accent': '#2563eb',
      '--mv-sidebar-btn-bg': '#ffffff',
      '--mv-sidebar-btn-border': 'rgba(203, 213, 225, 0.85)',
      '--mv-sidebar-btn-text': '#1e293b',
      '--mv-sidebar-btn-hover-bg': '#f8fbff',
      '--mv-sidebar-btn-hover-text': '#1d4ed8',
      '--mv-sidebar-tag-bg': '#eff6ff',
      '--mv-sidebar-tag-text': '#2563eb',
      '--mv-sidebar-danger': '#dc2626',
      '--mv-chat-bg': '#ffffff',
      '--mv-header-bg': '#ffffff',
      '--mv-user-bubble-bg': '#eff6ff',
      '--mv-user-bubble-text': '#1e293b',
      '--mv-user-bubble-border': 'transparent',
      '--mv-bubble-radius': '16px',
      '--mv-bubble-tail-radius': '2px',
      '--mv-assistant-bg': 'transparent',
      '--mv-assistant-border': 'transparent',
      '--mv-assistant-border-width': '0px',
      '--mv-assistant-padding': '0px',
      '--mv-assistant-shadow': 'none',
      '--mv-input-bg': '#ffffff',
      '--mv-input-border': '#e5e7eb',
      '--mv-input-focus': '#cbd5e1',
      '--mv-tool-bg': 'transparent',
      '--mv-tool-border': 'transparent',
      '--mv-tool-border-width': '0px',
      '--mv-tool-padding': '0px',
      '--mv-tool-radius': '12px',
      '--mv-tool-text': '#64748b',
      '--mv-artifact-bg': '#ffffff',
      '--mv-artifact-border': '#e2e8f0',
      '--mv-artifact-shadow': '0 1px 2px rgba(15, 23, 42, 0.05)',
    },
  },
  acme: {
    id: 'acme',
    name: 'Acme Forest',
    description: '暖砂纸底、墨绿主色与深绿侧栏，圆角更大、阴影更暖',
    tokens: {
      '--mv-bg': '#f4eee2',
      '--mv-surface': '#fffaf0',
      '--mv-surface-2': '#ebe2d0',
      '--mv-surface-3': '#e2d6bf',
      '--mv-text': '#23302a',
      '--mv-text-strong': '#14211b',
      '--mv-text-muted': '#5f6f64',
      '--mv-text-subtle': '#8a968d',
      '--mv-border': '#d8ccb4',
      '--mv-border-strong': '#c0ae8d',
      '--mv-brand': '#0f6b4f',
      '--mv-brand-hover': '#0b5540',
      '--mv-brand-fg': '#fffaf0',
      '--mv-brand-soft': '#e2f0e7',
      '--mv-brand-soft-strong': '#c8e4d4',
      '--mv-brand-shadow': 'rgba(15, 107, 79, 0.30)',
      '--mv-link': '#0f6b4f',
      '--mv-link-strong': '#0b5540',
      '--mv-accent': '#c2770a',
      '--mv-success': '#15803d',
      '--mv-warning': '#b45309',
      '--mv-danger': '#b91c1c',
      '--mv-focus-ring': 'rgba(15, 107, 79, 0.24)',
      '--mv-radius-sm': '10px',
      '--mv-radius': '16px',
      '--mv-radius-lg': '22px',
      '--mv-radius-pill': '999px',
      '--mv-shadow': '0 1px 2px rgba(74, 52, 18, 0.10)',
      '--mv-shadow-lg': '0 18px 40px rgba(74, 52, 18, 0.18)',
      '--mv-sidebar-bg': '#1d3a30',
      '--mv-sidebar-border': '#2f5546',
      '--mv-sidebar-text': '#eef6f0',
      '--mv-sidebar-text-strong': '#ffffff',
      '--mv-sidebar-muted': '#a9c4b5',
      '--mv-sidebar-item-text': '#cfe2d6',
      '--mv-sidebar-hover-bg': 'rgba(255, 255, 255, 0.09)',
      '--mv-sidebar-active-bg': 'rgba(255, 255, 255, 0.15)',
      '--mv-sidebar-active-border': 'rgba(255, 255, 255, 0.24)',
      '--mv-sidebar-active-text': '#ffffff',
      '--mv-sidebar-accent': '#f2b53c',
      '--mv-sidebar-btn-bg': 'rgba(255, 255, 255, 0.10)',
      '--mv-sidebar-btn-border': 'rgba(255, 255, 255, 0.22)',
      '--mv-sidebar-btn-text': '#ffffff',
      '--mv-sidebar-btn-hover-bg': 'rgba(255, 255, 255, 0.20)',
      '--mv-sidebar-btn-hover-text': '#ffffff',
      '--mv-sidebar-tag-bg': '#2b5042',
      '--mv-sidebar-tag-text': '#d7e9dd',
      '--mv-sidebar-danger': '#fca5a5',
      '--mv-chat-bg': '#f4eee2',
      '--mv-header-bg': '#fffaf0',
      '--mv-user-bubble-bg': '#fbe7c3',
      '--mv-user-bubble-text': '#2b2416',
      '--mv-user-bubble-border': '#eed5a6',
      '--mv-bubble-radius': '20px',
      '--mv-bubble-tail-radius': '6px',
      '--mv-assistant-bg': '#fffaf0',
      '--mv-assistant-border': '#e3d7c0',
      '--mv-assistant-border-width': '1px',
      '--mv-assistant-padding': '16px 18px',
      '--mv-assistant-shadow': '0 2px 8px rgba(74, 52, 18, 0.08)',
      '--mv-input-bg': '#fffaf0',
      '--mv-input-border': '#d8ccb4',
      '--mv-input-focus': '#0f6b4f',
      '--mv-tool-bg': '#efe7d6',
      '--mv-tool-border': '#d8ccb4',
      '--mv-tool-border-width': '1px',
      '--mv-tool-padding': '8px 12px',
      '--mv-tool-radius': '14px',
      '--mv-tool-text': '#45564c',
      '--mv-artifact-bg': '#fffaf0',
      '--mv-artifact-border': '#d8ccb4',
      '--mv-artifact-shadow': '0 2px 8px rgba(74, 52, 18, 0.10)',
    },
  },
}

export const THEME_IDS: readonly string[] = Object.keys(THEMES)

/** 是否已注册的主题 id（排除原型链上的键）。 */
export function isThemeId(value: unknown): value is string {
  return typeof value === 'string' && Object.prototype.hasOwnProperty.call(THEMES, value)
}

/** 未知 / 空值一律回退到 default。 */
export function normalizeThemeId(themeId: unknown): string {
  return isThemeId(themeId) ? themeId : DEFAULT_THEME_ID
}

export function getTheme(themeId: unknown): ThemeDefinition {
  return THEMES[normalizeThemeId(themeId)]
}

/** 把主题写到 <html data-mv-theme="...">，CSS 变量随之切换；返回实际生效的 id。 */
export function applyTheme(themeId: unknown): string {
  const id = normalizeThemeId(themeId)
  if (typeof document !== 'undefined' && document.documentElement) {
    document.documentElement.dataset.mvTheme = id
  }
  return id
}

export interface ThemeStorage {
  getItem(key: string): string | null
  setItem(key: string, value: string): void
}

function defaultStorage(): ThemeStorage | null {
  try {
    return typeof localStorage === 'undefined' ? null : localStorage
  } catch {
    return null
  }
}

/** 从查询串（如 "?theme=acme"）解析主题；非法值返回 null。 */
export function readThemeFromSearch(search: string): string | null {
  try {
    const value = new URLSearchParams(search).get(THEME_QUERY_PARAM)
    return isThemeId(value) ? value : null
  } catch {
    return null
  }
}

export function readStoredTheme(storage: ThemeStorage | null = defaultStorage()): string | null {
  try {
    const value = storage?.getItem(THEME_STORAGE_KEY)
    return isThemeId(value) ? value : null
  } catch {
    return null
  }
}

export function persistTheme(themeId: unknown, storage: ThemeStorage | null = defaultStorage()): void {
  if (!isThemeId(themeId)) return
  try {
    storage?.setItem(THEME_STORAGE_KEY, themeId)
  } catch {
    /* 隐私模式 / 配额满：主题仍可在本次会话生效。 */
  }
}

/**
 * 启动时解析主题：URL ?theme= > localStorage['movo.theme'] > default。
 * 通过 URL 指定的合法主题会写回 localStorage，便于后续访问保持选择。
 */
export function resolveInitialTheme(
  search: string = typeof window === 'undefined' ? '' : window.location.search,
  storage: ThemeStorage | null = defaultStorage(),
): string {
  const fromUrl = readThemeFromSearch(search)
  if (fromUrl) {
    persistTheme(fromUrl, storage)
    return fromUrl
  }
  return readStoredTheme(storage) ?? DEFAULT_THEME_ID
}
