/**
 * Embed protocol shared by the iframe page and its host application.
 *
 * host -> iframe: { type: 'movo:init', agentKey?, theme?, toolAuth?, conversationId? }
 * iframe -> host: movo:ready / movo:session / movo:resize / movo:error
 *
 * `toolAuth` is caller-supplied per-turn tool credentials. It is kept in
 * memory only: never written to localStorage/sessionStorage, never logged.
 */

export type EmbedToolAuth = Record<string, unknown>

export type EmbedParams = {
  embed: boolean
  agentKey: string
  theme: string
  conversationId: string
}

export type EmbedInitMessage = {
  type: 'movo:init'
  agentKey?: string
  theme?: string
  toolAuth?: EmbedToolAuth | null
  conversationId?: string | null
}

export const EMBED_MESSAGE = {
  init: 'movo:init',
  ready: 'movo:ready',
  session: 'movo:session',
  resize: 'movo:resize',
  error: 'movo:error',
} as const

function readString(value: string | null | undefined): string {
  return typeof value === 'string' ? value.trim() : ''
}

/** Parse the embed entry query: ?embed=1&agentKey=&theme=&conversationId= */
export function parseEmbedParams(search: string): EmbedParams {
  let query: URLSearchParams
  try {
    query = new URLSearchParams(search || '')
  } catch {
    query = new URLSearchParams()
  }
  const flag = readString(query.get('embed')).toLowerCase()
  return {
    embed: flag === '1' || flag === 'true',
    agentKey: readString(query.get('agentKey')),
    theme: readString(query.get('theme')),
    conversationId: readString(query.get('conversationId')),
  }
}

/** Only a plain object is a valid toolAuth map; anything else clears it. */
export function sanitizeToolAuth(value: unknown): EmbedToolAuth | null {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null
  return value as EmbedToolAuth
}

export function isMovoInitMessage(data: unknown): data is EmbedInitMessage {
  return Boolean(data) && typeof data === 'object' && !Array.isArray(data)
    && (data as { type?: unknown }).type === EMBED_MESSAGE.init
}

export function errorMessage(error: unknown, fallback = 'Unknown error'): string {
  if (error instanceof Error && error.message) return error.message
  if (typeof error === 'string' && error.trim()) return error
  const message = (error as { message?: unknown } | null)?.message
  return typeof message === 'string' && message.trim() ? message : fallback
}
