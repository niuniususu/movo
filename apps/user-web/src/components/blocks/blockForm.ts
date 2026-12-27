/**
 * Shared helpers for the MOVO business block components (interaction / task /
 * action / system families). Pure functions only — safe to import anywhere.
 */
import type { BlockAction, BlockEnvelope } from '../../blocks/types'
import { BLOCK_STATE_LABELS } from '../../blocks/specs'

export type AnyRecord = Record<string, any>

export function isRecord(v: unknown): v is AnyRecord {
  return typeof v === 'object' && v !== null && !Array.isArray(v)
}

export function asRecord(v: unknown): AnyRecord {
  return isRecord(v) ? v : {}
}

export function asArray<T = any>(v: unknown): T[] {
  return Array.isArray(v) ? (v as T[]) : []
}

export function asString(v: unknown, fallback = ''): string {
  if (typeof v === 'string') return v
  if (typeof v === 'number' && Number.isFinite(v)) return String(v)
  if (typeof v === 'boolean') return v ? '是' : '否'
  return fallback
}

export function asNumber(v: unknown): number | null {
  if (typeof v === 'number' && Number.isFinite(v)) return v
  if (typeof v === 'string' && v.trim() !== '') {
    const n = Number(v)
    if (Number.isFinite(n)) return n
  }
  return null
}

export function isBlank(v: unknown): boolean {
  if (v === null || v === undefined) return true
  if (typeof v === 'string') return v.trim() === ''
  if (Array.isArray(v)) return v.length === 0
  return false
}

export function clampPercent(v: unknown, fallback = 0): number {
  const n = asNumber(v)
  if (n === null) return fallback
  return Math.max(0, Math.min(100, n))
}

function trimNumber(n: number): string {
  return String(Math.round(n * 10) / 10)
}

/** 80 → '1分20秒'; 45 → '45秒'; 3720 → '1小时2分' */
export function formatElapsed(seconds: unknown): string {
  const total = asNumber(seconds)
  if (total === null || total < 0) return ''
  const s = Math.round(total)
  if (s < 60) return `${s}秒`
  const m = Math.floor(s / 60)
  const r = s % 60
  if (m < 60) return r ? `${m}分${r}秒` : `${m}分`
  const h = Math.floor(m / 60)
  const mm = m % 60
  return mm ? `${h}小时${mm}分` : `${h}小时`
}

/** 1200 → '1.2 秒'; 800 → '800 毫秒'; 80000 → '1分20秒' */
export function formatDuration(ms: unknown): string {
  const n = asNumber(ms)
  if (n === null || n < 0) return ''
  if (n < 1000) return `${Math.round(n)} 毫秒`
  const sec = n / 1000
  if (sec < 60) return `${trimNumber(sec)} 秒`
  return formatElapsed(Math.round(sec))
}

function pad2(n: number): string {
  return String(n).padStart(2, '0')
}

/** ISO / timestamp string → 'YYYY-MM-DD HH:mm' (falls back to the raw text). */
export function formatDateTime(v: unknown): string {
  const raw = asString(v).trim()
  if (!raw) return ''
  const d = new Date(raw)
  if (Number.isNaN(d.getTime())) return raw
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} ${pad2(d.getHours())}:${pad2(d.getMinutes())}`
}

export function formatDisplayValue(v: unknown): string {
  if (v === null || v === undefined) return '—'
  if (typeof v === 'string') return v === '' ? '—' : v
  if (typeof v === 'number' || typeof v === 'boolean') return String(v)
  if (Array.isArray(v)) {
    if (v.length === 0) return '—'
    return v.map((item) => formatDisplayValue(item)).join('、')
  }
  if (isRecord(v)) {
    const entries = Object.entries(v)
    if (entries.length === 0) return '—'
    return entries.map(([k, val]) => `${k}：${formatDisplayValue(val)}`).join('；')
  }
  return String(v)
}

const RESPONSE_KEY_LABELS: Record<string, string> = {
  decision: '决定',
  reason: '原因',
  selected: '选择',
  answers: '回答',
  values: '填写内容',
  rating: '评价',
}

const RESPONSE_VALUE_LABELS: Record<string, string> = {
  confirm: '确认',
  cancel: '取消',
  authorize: '授权',
  deny: '拒绝',
  up: '赞',
  down: '踩',
}

export interface ResponseRow {
  key: string
  label: string
  text: string
}

/** Flatten a recorded `response.values` object into readable key/value rows. */
export function responseRows(values: unknown): ResponseRow[] {
  const rec = asRecord(values)
  const rows: ResponseRow[] = []
  for (const [key, raw] of Object.entries(rec)) {
    const label = RESPONSE_KEY_LABELS[key] ?? key
    if ((key === 'values' || key === 'answers') && isRecord(raw)) {
      const inner = Object.entries(raw)
      if (inner.length === 0) {
        rows.push({ key, label, text: '—' })
        continue
      }
      for (const [subKey, subVal] of inner) {
        rows.push({ key: `${key}.${subKey}`, label: subKey, text: formatDisplayValue(subVal) })
      }
      continue
    }
    let text: string
    if ((key === 'decision' || key === 'rating') && typeof raw === 'string' && RESPONSE_VALUE_LABELS[raw]) {
      text = RESPONSE_VALUE_LABELS[raw]
    } else {
      text = formatDisplayValue(raw)
    }
    rows.push({ key, label, text })
  }
  return rows
}

export type StatusKind = 'done' | 'running' | 'pending' | 'failed' | 'cancelled' | 'neutral'

export function statusKind(status: unknown): StatusKind {
  switch (asString(status)) {
    case 'done':
    case 'completed':
    case 'success':
    case 'resolved':
    case 'saved':
    case 'exported':
      return 'done'
    case 'running':
    case 'active':
    case 'exporting':
    case 'queued':
      return 'running'
    case 'pending':
    case 'idle':
    case 'draft':
    case 'open':
      return 'pending'
    case 'failed':
    case 'error':
    case 'partial':
      return 'failed'
    case 'cancelled':
    case 'expired':
      return 'cancelled'
    default:
      return 'neutral'
  }
}

export function isDoneStatus(status: unknown): boolean {
  return statusKind(status) === 'done'
}

export function isRunningStatus(status: unknown): boolean {
  return statusKind(status) === 'running'
}

export function isFailedStatus(status: unknown): boolean {
  return statusKind(status) === 'failed'
}

export function statusLabel(status: unknown): string {
  const s = asString(status)
  if (!s) return '—'
  return BLOCK_STATE_LABELS[s] ?? s
}

export const LOCKED_INTERACTION_STATES = ['expired', 'cancelled', 'failed', 'error']

/** Read-only once a response was recorded, or once the block left the pending state. */
export function isInteractionReadonly(block: BlockEnvelope): boolean {
  const state = asString(block.state)
  return state === 'submitted' || !!block.response
}

/** Non-readonly states that should still lock the controls (expired / cancelled / failed). */
export function interactionNotice(block: BlockEnvelope): string {
  if (isInteractionReadonly(block)) return ''
  switch (asString(block.state)) {
    case 'expired':
      return '此操作已过期，请重新发起。'
    case 'cancelled':
      return '此操作已取消。'
    case 'failed':
      return '提交失败，请稍后重试。'
    case 'error':
      return '操作出错，请稍后重试。'
    default:
      return ''
  }
}

export function isInteractionLocked(block: BlockEnvelope): boolean {
  return isInteractionReadonly(block) || interactionNotice(block) !== ''
}

/** Label of the action whose key matches, falling back to the supplied copy. */
export function actionLabelFor(block: BlockEnvelope, key: string, fallback: string): string {
  const hit = asArray<BlockAction>(block.actions).find(
    (a) => isRecord(a) && a.key === key && typeof a.label === 'string' && a.label.trim() !== '',
  )
  return hit ? String(hit.label) : fallback
}

export interface OptionItem {
  value: any
  label: string
}

export function normalizeOptions(v: unknown): OptionItem[] {
  return asArray(v).map((opt, i) => {
    if (isRecord(opt)) {
      const value = opt.value !== undefined && opt.value !== null ? opt.value : opt.label !== undefined ? opt.label : String(i)
      return { value, label: asString(opt.label, asString(opt.value, String(value))) }
    }
    return { value: opt, label: asString(opt, String(i + 1)) }
  })
}

export type FieldType = 'text' | 'textarea' | 'number' | 'date' | 'select' | 'checkbox' | 'file'

export interface NormalizedField {
  name: string
  label: string
  type: FieldType
  required: boolean
  placeholder: string
  options: OptionItem[]
  defaultValue: any
}

const FIELD_TYPES: FieldType[] = ['text', 'textarea', 'number', 'date', 'select', 'checkbox', 'file']

export function normalizeFields(input: unknown): NormalizedField[] {
  return asArray(input)
    .filter(isRecord)
    .map((f, i) => {
      const rawType = asString(f.type, 'text') as FieldType
      const type: FieldType = FIELD_TYPES.includes(rawType) ? rawType : 'text'
      const name = asString(f.name) || `field_${i + 1}`
      return {
        name,
        label: asString(f.label) || name,
        type,
        required: f.required === true,
        placeholder: asString(f.placeholder),
        options: normalizeOptions(f.options),
        defaultValue: f.default,
      }
    })
}

export function initialFieldValue(f: NormalizedField): any {
  const d = f.defaultValue
  if (f.type === 'checkbox') return d === true || d === 'true' || d === 1 || d === '1'
  if (d !== undefined && d !== null) return d
  return ''
}

/** Required validation: checkbox must be ticked, file fields are never enforced. */
export function fieldIsMissing(f: NormalizedField, value: unknown): boolean {
  if (!f.required || f.type === 'file') return false
  if (f.type === 'checkbox') return value !== true
  return isBlank(value)
}

export function finalizeFieldValue(f: NormalizedField, raw: unknown): any {
  if (f.type === 'number') {
    const n = asNumber(raw)
    return n !== null ? n : raw
  }
  if (f.type === 'checkbox') return raw === true
  if (f.type === 'file') return asString(raw)
  return raw
}

let uidCounter = 0

/** Unique, DOM-safe id prefix for a component instance. */
export function makeUid(prefix: string, blockId?: string): string {
  uidCounter += 1
  const safeBlock = asString(blockId).replace(/[^a-zA-Z0-9_-]/g, '') || 'blk'
  return `movo-${prefix}-${safeBlock}-${uidCounter}`
}

export function isHttpUrl(v: unknown): boolean {
  const s = asString(v).trim()
  return /^https?:\/\//i.test(s)
}

const DELIVERABLE_KIND_LABELS: Record<string, string> = {
  report: '报告',
  chart: '图表',
  data: '数据文件',
  dataset: '数据集',
  spreadsheet: '表格',
  table: '表格',
  document: '文档',
  doc: '文档',
  docx: 'Word',
  markdown: 'Markdown',
  md: 'Markdown',
  slide: '演示文稿',
  slides: '演示文稿',
  deck: '演示文稿',
  pdf: 'PDF',
  html: '网页',
  image: '图片',
  video: '视频',
  audio: '音频',
  code: '代码',
  file: '文件',
}

export function deliverableKindLabel(kind: unknown): string {
  const raw = asString(kind).trim()
  if (!raw) return ''
  return DELIVERABLE_KIND_LABELS[raw.toLowerCase()] ?? raw
}

const FORMAT_LABELS: Record<string, string> = {
  html: 'HTML',
  htm: 'HTML',
  md: 'Markdown',
  markdown: 'Markdown',
  docx: 'Word',
  doc: 'Word',
  pdf: 'PDF',
  txt: 'TXT',
  text: 'TXT',
  csv: 'CSV',
  xlsx: 'Excel',
  xls: 'Excel',
  json: 'JSON',
}

export function formatLabel(fmt: unknown): string {
  const raw = asString(fmt).trim()
  if (!raw) return ''
  return FORMAT_LABELS[raw.toLowerCase()] ?? raw.toUpperCase()
}

const CREDIBILITY_LABELS: Record<string, string> = { high: '高可信', medium: '中可信', low: '低可信' }

export function credibilityLabel(level: unknown): string {
  return CREDIBILITY_LABELS[asString(level).toLowerCase()] ?? asString(level)
}
