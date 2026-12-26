/**
 * Lazy, deduplicated lookup of component page metadata for `[组件操作]` cards.
 *
 * The page detail endpoint is the existing
 * `GET /askai-api/api/interaction-pages/{componentId}?sessionId=…&agentKey=…`
 * (Bearer), consumed through `fetchComponentPage`. The parallel backend
 * contract adds an optional `actions: [{name,label,fields?}]` array to that
 * detail; older pages simply do not have it.
 *
 * - Only cards for `[组件操作]` messages call this (never on plain messages).
 * - One request per `componentId + agentKey + sessionId` (module-level cache;
 *   also caches failures so a dead page is not retried for every message).
 * - Never throws: `fetchComponentPage` already resolves null for HTTP errors
 *   and network failures; a final `.catch` covers anything unexpected. No
 *   `console.error` / warning is emitted because a missing page is a normal
 *   fallback path, not an error.
 */
import { fetchComponentPage } from '../../../api/uiComponents'
import type { ComponentActionMeta } from '../../../api/interactionPages'

export interface ComponentActionPageMeta {
  title: string
  actions: ComponentActionMeta[]
}

const cache = new Map<string, Promise<ComponentActionPageMeta | null>>()

export interface ComponentActionMetaLookupOptions {
  sessionId?: string
  agentKey?: string
  authToken?: string | null
}

function lookupKey(componentId: string, agentKey: string, sessionId: string): string {
  // NUL separators keep ids from colliding across the three parts.
  return `${componentId}\u0000${agentKey}\u0000${sessionId}`
}

export function loadComponentActionPageMeta(
  componentId: string,
  options: ComponentActionMetaLookupOptions = {},
): Promise<ComponentActionPageMeta | null> {
  const id = String(componentId || '').trim()
  if (!id) return Promise.resolve(null)
  const sessionId = String(options.sessionId || '').trim()
  const agentKey = String(options.agentKey || '').trim()
  const key = lookupKey(id, agentKey, sessionId)
  const hit = cache.get(key)
  if (hit) return hit

  const request = fetchComponentPage(id, {
    sessionId: sessionId || undefined,
    agentKey: agentKey || undefined,
    authToken: options.authToken || undefined,
  })
    .then((page): ComponentActionPageMeta | null => {
      if (!page) return null
      return {
        title: typeof page.title === 'string' ? page.title : '',
        actions: Array.isArray(page.actions) ? page.actions : [],
      }
    })
    .catch(() => null)
  cache.set(key, request)
  return request
}
