// Aggregates the V3 execution store's `tool` items into an ordered, user-facing
// call trace. Pure functions only: the Vue component feeds them reactive store
// state so the trace updates live while a turn streams and also works for
// replayed history (GET /sessions/{id} returns the persisted V3 tool events).

import type { ExecutionItemV3 } from '../../../features/execution-v3/domain/model'

export type ToolTraceStatus = 'running' | 'done' | 'failed'

export interface ToolTraceStep {
  id: string
  /** User-facing tool name (payload.display_name, falling back to the adapter name). */
  name: string
  status: ToolTraceStatus
  /** Original V3 item status (completed/failed/running/cancelled/abandoned/...). */
  rawStatus: ExecutionItemV3['status']
  durationMs: number | null
  argsSummary: string
  resultSummary: string
  errorSummary: string
  startedAt: number
  updatedAt: number
}

export interface ToolTraceView {
  steps: ToolTraceStep[]
  total: number
  running: number
  failed: number
  durationMs: number | null
}

export interface ToolTraceSource {
  items: Record<string, ExecutionItemV3>
  order: string[]
}

const MAX_ARG_VALUE = 72
const MAX_ARGS_SUMMARY = 160
const MAX_RESULT_SUMMARY = 200
const MAX_ERROR_SUMMARY = 200

// Keys whose values are never shown in the trace (credentials, tokens, ...).
const SENSITIVE_KEY = /(?:token|secret|password|passwd|authorization|cookie|api[_-]?key|credential)/i

function compact(text: string): string {
  return text.replace(/\s+/g, ' ').trim()
}

function truncate(text: string, limit: number): string {
  const chars = Array.from(text)
  return chars.length > limit ? `${chars.slice(0, limit).join('')}…` : text
}

/** Mask common credential shapes embedded in free-form argument/result text. */
export function redactTraceText(text: string): string {
  return text
    // CLI flags: --token abc123, --api-key=xyz
    .replace(
      /(--?(?:token|password|passwd|secret|api-key|apikey|authorization)(?:=|\s+))(?:"[^"]*"|'[^']*'|[^\s;&|]+)/gi,
      '$1[已隐藏]',
    )
    // Authorization: Bearer x / Authorization: Basic x
    .replace(
      /((?:authorization)\s*[:=]\s*)(?:Bearer\s+|Basic\s+)?(?:"[^"]*"|'[^']*'|[^\s,;&"']+)/gi,
      '$1[已隐藏]',
    )
    // key=value / key: value
    .replace(
      /((?:token|api[_-]?key|password|passwd|secret)\s*[:=]\s*)(?:"[^"]*"|'[^']*'|[^\s,;&"']+)/gi,
      '$1[已隐藏]',
    )
    .replace(/\bBearer\s+[A-Za-z0-9._~+/=-]+/gi, 'Bearer [已隐藏]')
    .replace(/\bsk-[A-Za-z0-9_-]{8,}\b/g, '[已隐藏]')
    .replace(/(https?:\/\/)[^\s/@]+:[^\s/@]+@/gi, '$1[已隐藏]@')
}

function normalizeArgs(value: unknown): Record<string, unknown> | null {
  if (value && typeof value === 'object' && !Array.isArray(value)) {
    return value as Record<string, unknown>
  }
  if (Array.isArray(value)) {
    return value.length ? { items: value } : null
  }
  if (typeof value === 'string' && value.trim()) {
    try {
      const parsed: unknown = JSON.parse(value)
      if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
        return parsed as Record<string, unknown>
      }
      return { input: parsed }
    } catch {
      return { input: value }
    }
  }
  return null
}

function sanitizeValue(value: unknown, depth = 0): unknown {
  if (typeof value === 'string') return truncate(redactTraceText(compact(value)), MAX_ARG_VALUE)
  if (typeof value === 'number' || typeof value === 'boolean' || value === null) return value
  if (depth >= 3) return '…'
  if (Array.isArray(value)) {
    return value.slice(0, 12).map((entry) => sanitizeValue(entry, depth + 1))
  }
  if (typeof value === 'object') {
    const out: Record<string, unknown> = {}
    for (const [key, nested] of Object.entries(value as Record<string, unknown>)) {
      if (SENSITIVE_KEY.test(key)) continue
      out[key] = sanitizeValue(nested, depth + 1)
    }
    return out
  }
  return undefined
}

function formatArgValue(value: unknown): string {
  if (typeof value === 'string') return truncate(redactTraceText(compact(value)), MAX_ARG_VALUE)
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  const sanitized = sanitizeValue(value)
  if (sanitized === undefined) return ''
  try {
    return truncate(compact(JSON.stringify(sanitized)), MAX_ARG_VALUE)
  } catch {
    return ''
  }
}

/** One-line, redacted preview of the call arguments. */
export function summarizeToolArgs(args: unknown): string {
  const record = normalizeArgs(args)
  if (!record) return ''
  const parts: string[] = []
  for (const [key, value] of Object.entries(record)) {
    if (SENSITIVE_KEY.test(key)) continue
    const rendered = formatArgValue(value)
    if (!rendered) continue
    parts.push(`${key}: ${rendered}`)
  }
  return truncate(parts.join(' · '), MAX_ARGS_SUMMARY)
}

/** Pick the most human-readable text out of an arbitrary tool result payload. */
function readableResult(value: unknown, depth = 0): string {
  if (typeof value === 'string') return compact(value)
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  if (!value || typeof value !== 'object' || depth >= 3) return ''
  if (Array.isArray(value)) {
    return value.slice(0, 3).map((entry) => readableResult(entry, depth + 1)).filter(Boolean).join(', ')
  }
  const record = value as Record<string, unknown>
  for (const key of ['summary', 'message', 'text', 'answer', 'content', 'output', 'result']) {
    const rendered = readableResult(record[key], depth + 1)
    if (rendered) return rendered
  }
  for (const key of ['filename', 'title', 'name']) {
    const candidate = record[key]
    if (typeof candidate === 'string' && candidate.trim()) return compact(candidate)
  }
  const artifact = record.artifact
  if (artifact) {
    const rendered = readableResult(artifact, depth + 1)
    if (rendered) return rendered
  }
  const files = Array.isArray(record.artifacts)
    ? record.artifacts
    : Array.isArray(record.documents) ? record.documents : null
  if (files) {
    const rendered = files.slice(0, 3).map((entry) => readableResult(entry, depth + 1)).filter(Boolean).join(', ')
    if (rendered) return rendered
  }
  return ''
}

function artifactNames(payload: Record<string, any>): string {
  const rows: unknown[] = []
  for (const candidate of [payload.artifacts, payload.documents]) {
    if (Array.isArray(candidate)) rows.push(...candidate)
  }
  const names = rows
    .map((entry) => {
      if (typeof entry === 'string') return entry.trim()
      if (!entry || typeof entry !== 'object') return ''
      const record = entry as Record<string, unknown>
      return String(record.filename || record.title || record.name || '').trim()
    })
    .filter(Boolean)
  return Array.from(new Set(names)).slice(0, 3).join(', ')
}

/** Short, readable summary of a tool result (payload.result_summary or artifacts). */
export function summarizeToolResult(resultSummary: unknown, payload: Record<string, any> = {}): string {
  let text = ''
  if (typeof resultSummary === 'string') {
    const raw = resultSummary.trim()
    if (raw) {
      if (raw.startsWith('{') || raw.startsWith('[')) {
        try {
          const parsed: unknown = JSON.parse(raw)
          text = readableResult(parsed)
          if (!text) {
            const sanitized = sanitizeValue(parsed)
            if (sanitized !== undefined) text = compact(JSON.stringify(sanitized))
          }
        } catch {
          text = raw
        }
      } else {
        text = raw
      }
    }
  } else if (resultSummary && typeof resultSummary === 'object') {
    text = readableResult(resultSummary)
    if (!text) {
      const sanitized = sanitizeValue(resultSummary)
      if (sanitized !== undefined) text = compact(JSON.stringify(sanitized))
    }
  } else if (typeof resultSummary === 'number' || typeof resultSummary === 'boolean') {
    text = String(resultSummary)
  }
  if (!text) text = artifactNames(payload)
  return truncate(redactTraceText(compact(text)), MAX_RESULT_SUMMARY)
}

export function summarizeToolError(error: unknown): string {
  if (error === null || error === undefined) return ''
  const text = typeof error === 'string' ? error : (() => {
    try {
      return JSON.stringify(error)
    } catch {
      return String(error)
    }
  })()
  return truncate(redactTraceText(compact(text)), MAX_ERROR_SUMMARY)
}

function mapStatus(status: ExecutionItemV3['status']): ToolTraceStatus {
  if (status === 'completed') return 'done'
  if (status === 'running') return 'running'
  // failed / cancelled / blocked / abandoned: the call did not complete.
  return 'failed'
}

function toStep(item: ExecutionItemV3, now: number): ToolTraceStep {
  const payload = item.payload || {}
  const status = mapStatus(item.status)
  const startedAt = Number(item.startedAt) || 0
  const updatedAt = Number(item.updatedAt) || startedAt
  let durationMs: number | null = null
  if (status === 'running') {
    if (startedAt > 0 && now > startedAt) durationMs = now - startedAt
  } else if (startedAt > 0 && updatedAt > startedAt) {
    durationMs = updatedAt - startedAt
  }
  const name = String(payload.display_name || payload.name || '').trim() || 'tool'
  return {
    id: item.id,
    name,
    status,
    rawStatus: item.status,
    durationMs,
    argsSummary: summarizeToolArgs(payload.args),
    resultSummary: summarizeToolResult(payload.result_summary, payload),
    errorSummary: summarizeToolError(payload.error),
    startedAt,
    updatedAt,
  }
}

/**
 * Ordered trace of the turn's tool calls.
 * Structural code-dispatch parents (already represented by their visible
 * child calls, matching the execution timeline) are omitted.
 */
export function aggregateToolTrace(state: ToolTraceSource, now: number = Date.now()): ToolTraceStep[] {
  const items: ExecutionItemV3[] = []
  const seen = new Set<string>()
  for (const id of state.order || []) {
    const item = state.items?.[id]
    if (!item || seen.has(item.id) || item.kind !== 'tool') continue
    seen.add(item.id)
    items.push(item)
  }
  // Defensive: tool items missing from `order` still belong to the turn.
  for (const item of Object.values(state.items || {})) {
    if (!item || seen.has(item.id) || item.kind !== 'tool') continue
    seen.add(item.id)
    items.push(item)
  }
  const structuralParents = new Set<string>()
  for (const item of items) {
    if (!item.payload?.code_dispatch) continue
    for (const key of ['parent_call_id', 'root_call_id']) {
      const parentId = String(item.payload?.[key] || '').trim()
      if (parentId && parentId !== item.id) structuralParents.add(parentId)
    }
  }
  return items.filter((item) => !structuralParents.has(item.id)).map((item) => toStep(item, now))
}

export function aggregateToolTraceView(state: ToolTraceSource, now: number = Date.now()): ToolTraceView {
  const steps = aggregateToolTrace(state, now)
  let durationMs: number | null = null
  for (const step of steps) {
    if (step.durationMs === null) continue
    durationMs = (durationMs || 0) + step.durationMs
  }
  return {
    steps,
    total: steps.length,
    running: steps.filter((step) => step.status === 'running').length,
    failed: steps.filter((step) => step.status === 'failed').length,
    durationMs,
  }
}

export function formatToolTraceDuration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined || !Number.isFinite(ms) || ms < 0) return ''
  if (ms < 1000) return `${Math.round(ms)}ms`
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)}s`
  const minutes = Math.floor(ms / 60_000)
  const seconds = Math.round((ms % 60_000) / 1000)
  return `${minutes}m ${seconds}s`
}
