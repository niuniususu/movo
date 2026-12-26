/**
 * Helpers for the MOVO UI directive protocol (`__movo_ui`) carried in tool results.
 *
 * v2 (protocol version 2): the backend projects a normalized, browser-safe
 * directive into `payload.ui` (e.g. `open_form` carries `interactionId`/`status`
 * and never carries the page `data`; `job` never carries `pushToken`).
 * v1 fallback: older/persisted events only contain `__movo_ui` inside
 * `payload.result_summary` (possibly truncated) / `payload.result` / `payload.output`.
 */

export interface MovoUiDirective {
  /** Protocol version; missing means v1 (legacy). */
  v?: number
  type: string
  /** v2 `open_form`: server-side interaction id. */
  interactionId?: string
  pageId?: string
  pageTitle?: string
  status?: string
  expiresAt?: number | string
  jobId?: string
  pushToken?: string
  title?: string
  data?: Record<string, any>
  [key: string]: any
}

// `artifact` (T-0096) is rendered by the artifact card / drawer components.
const KNOWN_UI_TYPES = new Set(['open_form', 'job', 'artifact'])
const warnedTypes = new Set<string>()

/** Whether the frontend knows how to render this directive type. Unknown `custom.*` types are ignored. */
export function isKnownUiType(type: unknown): boolean {
  return typeof type === 'string' && KNOWN_UI_TYPES.has(type)
}

/** Log an unknown directive type once (never throws, never blocks the message flow). */
export function noteUnknownUiDirective(directive: MovoUiDirective | null | undefined): void {
  if (!directive || typeof directive.type !== 'string') return
  if (KNOWN_UI_TYPES.has(directive.type)) return
  if (warnedTypes.has(directive.type)) return
  warnedTypes.add(directive.type)
  try { console.info(`[movo.ui] unsupported directive type ignored: ${directive.type}`) } catch { /* noop */ }
}

function asDirective(value: any): MovoUiDirective | null {
  if (value && typeof value === 'object' && typeof value.type === 'string' && value.type) {
    return value as MovoUiDirective
  }
  return null
}

function directiveFromValue(raw: unknown): MovoUiDirective | null {
  if (!raw) return null
  let value: any = raw
  if (typeof raw === 'string') {
    const text = raw.trim()
    if (!text.startsWith('{')) return null
    try { value = JSON.parse(text) } catch { return null }
  }
  if (!value || typeof value !== 'object') return null
  return asDirective((value as Record<string, any>).__movo_ui)
}

/**
 * Read the `__movo_ui` directive from a V3 tool item payload.
 *
 * v2 `payload.ui` wins; otherwise fall back to the legacy envelopes
 * (`payload.__movo_ui`, `result_summary`, `result`, `output`). The optional
 * `item` argument lets callers pass the execution item whose `payload` should
 * be consulted when the first payload has no directive.
 */
export function readUiDirective(payload: unknown, item?: unknown): MovoUiDirective | null {
  if (!payload || typeof payload !== 'object') {
    if (payload === undefined || payload === null) {
      const fallback = item && typeof item === 'object' ? (item as Record<string, any>).payload : null
      return fallback ? readUiDirective(fallback) : null
    }
    return null
  }
  const record = payload as Record<string, any>
  const direct = asDirective(record.ui)
  if (direct) return direct
  const embedded = asDirective(record.__movo_ui)
  if (embedded) return embedded
  for (const raw of [record.result_summary, record.result, record.output]) {
    const directive = directiveFromValue(raw)
    if (directive) return directive
  }
  if (item && typeof item === 'object') {
    const inner = (item as Record<string, any>).payload
    if (inner && inner !== payload) return readUiDirective(inner)
  }
  return null
}
