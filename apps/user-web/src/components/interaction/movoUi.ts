/**
 * Helpers for the MOVO UI directive protocol (`__movo_ui`) carried in tool results.
 *
 * v2 (protocol version 2): the backend projects a normalized, browser-safe
 * directive into `payload.ui` (e.g. `open_form` carries `interactionId`/`status`
 * and never carries the page `data`; `job` never carries `pushToken`).
 * v1 fallback: older/persisted events only contain `__movo_ui` inside
 * `payload.result_summary` (possibly truncated) / `payload.result` / `payload.output`.
 *
 * T-0099 (t12): `payload.ui.type` starting with `custom.` AND carrying a
 * non-empty `componentId` is a custom HTML component directive, rendered by
 * `CustomComponentCard`. A `custom.*` directive without `componentId` stays
 * unknown and is safely ignored (same as before).
 *
 * Directives governed by a server-side flow also carry scalar `run` metadata
 * (`flowTitle` / `stepIndex` / `stepCount` / `stepTitle`), rendered by
 * `StepBadge` on interaction / job / artifact / custom-component cards.
 */

export interface MovoUiRun {
  runId?: string
  flowId?: string
  flowTitle?: string
  /** 0-based step index as projected by chat-api. */
  stepIndex: number
  stepCount: number
  stepTitle?: string
}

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
  /** Custom component directive (`type: "custom.<name>"` + `componentId`). */
  componentId?: string
  /** Custom component payload stored server-side (`GET /api/ui/payloads/{ref}`). */
  dataRef?: string
  /** Flow/run step metadata (T-0099); absent for agents without flows. */
  run?: MovoUiRun
  [key: string]: any
}

// `artifact` (T-0096) is rendered by the artifact card / drawer components.
const KNOWN_UI_TYPES = new Set(['open_form', 'job', 'artifact', 'block'])
const warnedTypes = new Set<string>()

/** `custom.<name>` (name non-empty). Whether it is renderable also needs a `componentId`. */
export function isCustomUiType(type: unknown): type is string {
  return typeof type === 'string' && type.startsWith('custom.') && type.length > 'custom.'.length
}

/** True when the directive is a renderable custom HTML component directive. */
export function isCustomComponentDirective(directive: MovoUiDirective | null | undefined): directive is MovoUiDirective & { componentId: string } {
  if (!directive || typeof directive !== 'object' || !isCustomUiType(directive.type)) return false
  const componentId = directive.componentId
  return typeof componentId === 'string' && componentId.trim().length > 0 && componentId.length <= 200
}

/** Whether the frontend knows how to render this directive type. Unknown custom.* without componentId are ignored. */
export function isKnownUiType(type: unknown): boolean {
  return typeof type === 'string' && (KNOWN_UI_TYPES.has(type) || isCustomUiType(type))
}

/** Log an unknown directive type once (never throws, never blocks the message flow). */
export function noteUnknownUiDirective(directive: MovoUiDirective | null | undefined): void {
  if (!directive || typeof directive.type !== 'string') return
  if (KNOWN_UI_TYPES.has(directive.type)) return
  // Custom component directives are rendered by AssistantMessageBody/CustomComponentCard;
  // other cards (JobCards, InteractionDrawerHost) must not report them as unsupported.
  if (isCustomComponentDirective(directive)) return
  if (warnedTypes.has(directive.type)) return
  warnedTypes.add(directive.type)
  try { console.info(`[movo.ui] unsupported directive type ignored: ${directive.type}`) } catch { /* noop */ }
}

/* ------------------------------------------------------------------ */
/* Run / step metadata                                                 */
/* ------------------------------------------------------------------ */

/** Parse `payload.ui.run` (scalar metadata projected by chat-api). Returns null when absent/invalid. */
export function normalizeUiRun(raw: any): MovoUiRun | null {
  if (!raw || typeof raw !== 'object') return null
  const stepIndex = Number(raw.stepIndex)
  const stepCount = Number(raw.stepCount)
  if (!Number.isInteger(stepIndex) || stepIndex < 0) return null
  if (!Number.isInteger(stepCount) || stepCount < 1 || stepCount > 999) return null
  const out: MovoUiRun = { stepIndex, stepCount }
  if (typeof raw.runId === 'string' && raw.runId) out.runId = raw.runId
  if (typeof raw.flowId === 'string' && raw.flowId) out.flowId = raw.flowId
  if (typeof raw.flowTitle === 'string' && raw.flowTitle) out.flowTitle = raw.flowTitle
  if (typeof raw.stepTitle === 'string' && raw.stepTitle) out.stepTitle = raw.stepTitle
  return out
}

/**
 * Label for a step badge: `第 {stepIndex+1}/{stepCount} 步 · {stepTitle||flowTitle}`.
 * The trailing ` · title` is omitted when both titles are empty; '' when no run.
 */
export function stepBadgeText(run: any): string {
  const info = normalizeUiRun(run)
  if (!info) return ''
  const title = String(info.stepTitle || '').trim() || String(info.flowTitle || '').trim()
  const base = `第 ${info.stepIndex + 1}/${info.stepCount} 步`
  return title ? `${base} · ${title}` : base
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
