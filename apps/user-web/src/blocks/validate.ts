/**
 * MOVO block envelope validation (protocol v1), pure TypeScript.
 *
 * Mirrors the server-side rules so the Gallery and tests can reject malformed
 * envelopes before they reach the renderer. It never throws: any input yields
 * `{ ok, errors }`. Unknown payload fields are allowed (payload is type
 * specific and forward compatible); unknown types / states / action kinds are
 * not.
 */
import { BLOCK_FAMILIES, BLOCK_SPECS } from './specs'
import type { BlockFamily } from './types'

export const BLOCK_MAX_ID_CHARS = 200
export const BLOCK_MAX_TITLE_CHARS = 200
export const BLOCK_MAX_SUBTITLE_CHARS = 400
export const BLOCK_MAX_PAYLOAD_CHARS = 200000
export const BLOCK_MAX_HTML_CHARS = 250000
export const BLOCK_MAX_ACTIONS = 8
export const BLOCK_MAX_URL_CHARS = 2000

/** Shared state vocabulary (protocol §1). */
export const BLOCK_STATES: readonly string[] = [
  'idle', 'pending', 'queued', 'running', 'done', 'submitted', 'partial', 'failed',
  'cancelled', 'expired', 'error', 'draft', 'saved', 'exporting', 'exported',
  'open', 'resolved', 'active',
]

export const BLOCK_ACTION_KINDS: readonly string[] = [
  'send_prompt', 'open_artifact', 'open_url', 'open_panel', 'copy', 'export_artifact', 'dismiss', 'component_event',
]

export const BLOCK_ACTION_STYLES: readonly string[] = ['primary', 'default', 'danger']
export const BLOCK_TONES: readonly string[] = ['neutral', 'info', 'positive', 'warning', 'critical']
export const BLOCK_PANEL_KINDS: readonly string[] = ['form', 'confirm', 'choice', 'result', 'wizard']

const KNOWN_TYPES = new Set(BLOCK_SPECS.map(spec => spec.type))
const KNOWN_FAMILIES = new Set<string>(BLOCK_FAMILIES)
const KNOWN_STATES = new Set<string>(BLOCK_STATES)
const KNOWN_ACTION_KINDS = new Set<string>(BLOCK_ACTION_KINDS)
const KNOWN_ACTION_STYLES = new Set<string>(BLOCK_ACTION_STYLES)
const KNOWN_TONES = new Set<string>(BLOCK_TONES)
const KNOWN_PANEL_KINDS = new Set<string>(BLOCK_PANEL_KINDS)

export interface BlockValidationResult {
  ok: boolean
  errors: string[]
}

function isRecord(value: unknown): value is Record<string, any> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isNonEmptyString(value: unknown): value is string {
  return typeof value === 'string' && value.trim() !== ''
}

function isNonNegativeInteger(value: unknown): value is number {
  return typeof value === 'number' && Number.isInteger(value) && value >= 0
}

function isPlainHttpUrl(value: unknown): boolean {
  if (typeof value !== 'string' || value.trim() === '') return false
  try {
    const url = new URL(value)
    return url.protocol === 'http:' || url.protocol === 'https:'
  } catch {
    return false
  }
}

function validateMeta(raw: unknown, errors: string[]): void {
  if (raw === undefined || raw === null) return
  if (!isRecord(raw)) { errors.push('meta 必须是对象'); return }
  if (raw.title !== undefined && raw.title !== null) {
    if (typeof raw.title !== 'string') errors.push('meta.title 必须是字符串')
    else if (raw.title.length > BLOCK_MAX_TITLE_CHARS) errors.push(`meta.title 超过 ${BLOCK_MAX_TITLE_CHARS} 字符`)
  }
  if (raw.subtitle !== undefined && raw.subtitle !== null) {
    if (typeof raw.subtitle !== 'string') errors.push('meta.subtitle 必须是字符串')
    else if (raw.subtitle.length > BLOCK_MAX_SUBTITLE_CHARS) errors.push(`meta.subtitle 超过 ${BLOCK_MAX_SUBTITLE_CHARS} 字符`)
  }
  if (raw.icon !== undefined && raw.icon !== null && typeof raw.icon !== 'string') errors.push('meta.icon 必须是字符串')
  if (raw.tone !== undefined && raw.tone !== null && !KNOWN_TONES.has(raw.tone)) errors.push(`meta.tone 非法：${String(raw.tone)}`)
}

function validateAction(raw: unknown, index: number, seenKeys: Set<string>, errors: string[]): void {
  const at = `actions[${index}]`
  if (!isRecord(raw)) { errors.push(`${at} 必须是对象`); return }
  if (!isNonEmptyString(raw.key)) errors.push(`${at}.key 必填`)
  else if (seenKeys.has(raw.key)) errors.push(`${at}.key 重复：${raw.key}`)
  else seenKeys.add(raw.key)
  if (!isNonEmptyString(raw.label)) errors.push(`${at}.label 必填`)
  if (raw.style !== undefined && raw.style !== null && !KNOWN_ACTION_STYLES.has(raw.style)) errors.push(`${at}.style 非法：${String(raw.style)}`)
  if (!isNonEmptyString(raw.kind) || !KNOWN_ACTION_KINDS.has(raw.kind)) {
    errors.push(`${at}.kind 非法：${String(raw.kind)}`)
    return
  }
  const kind = raw.kind as string
  if (raw.version !== undefined && raw.version !== null && !(typeof raw.version === 'number' && Number.isInteger(raw.version) && raw.version > 0)) {
    errors.push(`${at}.version 必须是正整数`)
  }
  if (raw.format !== undefined && raw.format !== null && typeof raw.format !== 'string') errors.push(`${at}.format 必须是字符串`)
  switch (kind) {
    case 'send_prompt':
      if (!isNonEmptyString(raw.prompt)) errors.push(`${at}.prompt 必填（send_prompt）`)
      break
    case 'open_artifact':
      if (!isNonEmptyString(raw.artifactId)) errors.push(`${at}.artifactId 必填（open_artifact）`)
      break
    case 'export_artifact':
      if (!isNonEmptyString(raw.artifactId)) errors.push(`${at}.artifactId 必填（export_artifact）`)
      if (!isNonEmptyString(raw.format)) errors.push(`${at}.format 必填（export_artifact）`)
      break
    case 'open_url':
      if (typeof raw.url !== 'string' || raw.url.length > BLOCK_MAX_URL_CHARS) errors.push(`${at}.url 必须是 ≤${BLOCK_MAX_URL_CHARS} 字符的字符串`)
      else if (!isPlainHttpUrl(raw.url)) errors.push(`${at}.url 仅允许 http/https：${raw.url.slice(0, 80)}`)
      break
    case 'copy':
      if (typeof raw.text !== 'string') errors.push(`${at}.text 必填（copy）`)
      break
    case 'open_panel': {
      const panel = raw.panel
      if (!isRecord(panel)) { errors.push(`${at}.panel 必须是对象（open_panel）`); break }
      if (!isNonEmptyString(panel.kind) || !KNOWN_PANEL_KINDS.has(panel.kind)) errors.push(`${at}.panel.kind 非法：${String(panel.kind)}`)
      if (!isRecord(panel.payload)) errors.push(`${at}.panel.payload 必须是对象`)
      if (panel.title !== undefined && panel.title !== null && typeof panel.title !== 'string') errors.push(`${at}.panel.title 必须是字符串`)
      if (panel.subtitle !== undefined && panel.subtitle !== null && typeof panel.subtitle !== 'string') errors.push(`${at}.panel.subtitle 必须是字符串`)
      break
    }
    case 'dismiss':
      break
  }
}

function validateResponse(raw: unknown, errors: string[]): void {
  if (raw === undefined || raw === null) return
  if (!isRecord(raw)) { errors.push('response 必须是对象'); return }
  if (!isNonEmptyString(raw.actionKey)) errors.push('response.actionKey 必填')
  if (raw.values !== undefined && raw.values !== null && !isRecord(raw.values)) errors.push('response.values 必须是对象')
  if (raw.submittedAt !== undefined && raw.submittedAt !== null && typeof raw.submittedAt !== 'string') errors.push('response.submittedAt 必须是字符串')
}

/**
 * Validate a raw block envelope. Returns every violation found; `ok` is true
 * only when there are none.
 */
export function validateBlockEnvelope(raw: unknown): BlockValidationResult {
  const errors: string[] = []
  try {
    if (!isRecord(raw)) return { ok: false, errors: ['块信封必须是对象'] }

    if (raw.v !== undefined && raw.v !== null && raw.v !== 1) errors.push(`v 仅支持 1，收到 ${String(raw.v)}`)

    if (!isNonEmptyString(raw.id)) errors.push('id 必填且必须是非空字符串')
    else if (raw.id.length > BLOCK_MAX_ID_CHARS) errors.push(`id 超过 ${BLOCK_MAX_ID_CHARS} 字符`)

    if (!isNonEmptyString(raw.type)) errors.push('type 必填且必须是非空字符串')
    else if (!KNOWN_TYPES.has(raw.type)) errors.push(`未知块类型：${raw.type}（不在 BLOCK_SPECS 中）`)

    validateMeta(raw.meta, errors)

    if (raw.family !== undefined && raw.family !== null && !KNOWN_FAMILIES.has(raw.family as BlockFamily)) {
      errors.push(`family 非法：${String(raw.family)}`)
    }

    if (raw.state !== undefined && raw.state !== null && !KNOWN_STATES.has(raw.state)) {
      errors.push(`state 非法：${String(raw.state)}`)
    }

    if (!isRecord(raw.payload)) {
      errors.push('payload 必填且必须是对象')
    } else {
      let serialized = ''
      try {
        serialized = JSON.stringify(raw.payload) ?? ''
      } catch {
        errors.push('payload 无法序列化为 JSON')
      }
      if (serialized.length > BLOCK_MAX_PAYLOAD_CHARS) {
        errors.push(`payload 超过 ${BLOCK_MAX_PAYLOAD_CHARS} 字符（当前 ${serialized.length}）`)
      }
      if (raw.type === 'live-preview' && typeof raw.payload.html === 'string' && raw.payload.html.length > BLOCK_MAX_HTML_CHARS) {
        errors.push(`payload.html 超过 ${BLOCK_MAX_HTML_CHARS} 字符（当前 ${raw.payload.html.length}）`)
      }
    }

    if (raw.actions !== undefined && raw.actions !== null) {
      if (!Array.isArray(raw.actions)) {
        errors.push('actions 必须是数组')
      } else {
        if (raw.actions.length > BLOCK_MAX_ACTIONS) errors.push(`actions 最多 ${BLOCK_MAX_ACTIONS} 个（当前 ${raw.actions.length}）`)
        const seenKeys = new Set<string>()
        raw.actions.forEach((action: unknown, index: number) => validateAction(action, index, seenKeys, errors))
      }
    }

    validateResponse(raw.response, errors)

    if (raw.seq !== undefined && raw.seq !== null && !isNonNegativeInteger(raw.seq)) errors.push('seq 必须是非负整数')
    if (raw.version !== undefined && raw.version !== null && !isNonNegativeInteger(raw.version)) errors.push('version 必须是非负整数')
    for (const key of ['updatedAt', 'createdAt', 'conversationId'] as const) {
      if (raw[key] !== undefined && raw[key] !== null && typeof raw[key] !== 'string') errors.push(`${key} 必须是字符串`)
    }
  } catch (error) {
    errors.push(`校验异常：${error instanceof Error ? error.message : String(error)}`)
  }
  return { ok: errors.length === 0, errors }
}

export function isValidBlockEnvelope(raw: unknown): boolean {
  return validateBlockEnvelope(raw).ok
}
