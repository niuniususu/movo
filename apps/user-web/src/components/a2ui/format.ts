/**
 * Pure display helpers for the A2UI renderer: table cell formatting (mirrors
 * the plugin's `formatCell`), colour sanitising, inline-markdown tokens and
 * chart number formatting. No DOM access.
 */
import { isPlainObject } from './binding'

export interface A2uiTableColumn {
  key: string
  label: string
  align: 'start' | 'center' | 'end'
  width?: number
  format: 'text' | 'number' | 'currency' | 'percent' | 'date'
  decimals?: number
  currency?: string
}

export function cellText(value: unknown): string {
  if (value === undefined || value === null) return ''
  if (typeof value === 'object') {
    try {
      return JSON.stringify(value) ?? ''
    } catch {
      return ''
    }
  }
  return String(value)
}

export function numericCell(value: unknown): number | undefined {
  if (typeof value === 'number' && Number.isFinite(value)) return value
  if (typeof value === 'string' && value.trim() !== '' && Number.isFinite(Number(value))) return Number(value)
  return undefined
}

export function formatCell(value: unknown, column: A2uiTableColumn, locale: string): string {
  if (value === undefined || value === null) return ''
  const format = column.format || 'text'
  const numeric = numericCell(value)
  const decimals = typeof column.decimals === 'number' ? Math.max(0, Math.min(6, Math.trunc(column.decimals))) : undefined
  if (format === 'number' && numeric !== undefined) {
    try {
      return new Intl.NumberFormat(locale, { minimumFractionDigits: decimals ?? 0, maximumFractionDigits: decimals ?? 2 }).format(numeric)
    } catch {
      return String(numeric)
    }
  }
  if (format === 'percent' && numeric !== undefined) {
    try {
      return new Intl.NumberFormat(locale, { style: 'percent', minimumFractionDigits: decimals ?? 1, maximumFractionDigits: decimals ?? 1 }).format(numeric)
    } catch {
      return `${String(numeric)}%`
    }
  }
  if (format === 'currency' && numeric !== undefined) {
    const currency = (column.currency || '').toUpperCase()
    if (/^[A-Z]{3}$/u.test(currency)) {
      try {
        return new Intl.NumberFormat(locale, { style: 'currency', currency }).format(numeric)
      } catch {
        return String(numeric)
      }
    }
  }
  if (format === 'date') {
    const date = new Date(value as string | number)
    if (Number.isFinite(date.getTime())) {
      const calendarOnly = typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/u.test(value)
      try {
        return new Intl.DateTimeFormat(locale, { dateStyle: 'medium', ...(calendarOnly ? { timeZone: 'UTC' } : {}) }).format(date)
      } catch {
        return String(value)
      }
    }
  }
  return cellText(value)
}

export function isNumericColumn(column: A2uiTableColumn): boolean {
  return column.format === 'number' || column.format === 'currency' || column.format === 'percent'
}

export function isPlainTableRow(row: unknown): row is Record<string, unknown> | unknown[] {
  return Array.isArray(row) || isPlainObject(row)
}

/** Accept only `#hex`, `var(--token)` or a plain colour keyword; anything else falls back. */
export function sanitizeColor(value: unknown, fallback: string): string {
  if (typeof value !== 'string') return fallback
  const trimmed = value.trim()
  if (/^#[0-9a-fA-F]{3,8}$/u.test(trimmed)) return trimmed
  if (/^var\(--[a-zA-Z0-9-]+\)$/u.test(trimmed)) return trimmed
  if (/^[a-zA-Z]+$/u.test(trimmed)) return trimmed
  return fallback
}

export const CHART_PALETTE = [
  'var(--a2-c1)',
  'var(--a2-c2)',
  'var(--a2-c3)',
  'var(--a2-c4)',
  'var(--a2-c5)',
  'var(--a2-c6)',
  'var(--a2-c7)',
  'var(--a2-c8)',
]

export function paletteColor(index: number): string {
  return CHART_PALETTE[((index % CHART_PALETTE.length) + CHART_PALETTE.length) % CHART_PALETTE.length]
}

export function formatChartNumber(value: number, locale: string): string {
  if (!Number.isFinite(value)) return ''
  try {
    return new Intl.NumberFormat(locale, { maximumFractionDigits: 2 }).format(value)
  } catch {
    return String(value)
  }
}

export function formatPercent(value: number, locale: string, digits = 1): string {
  if (!Number.isFinite(value)) return ''
  try {
    return new Intl.NumberFormat(locale, { style: 'percent', minimumFractionDigits: digits, maximumFractionDigits: digits }).format(value)
  } catch {
    return `${(value * 100).toFixed(digits)}%`
  }
}

export interface InlineToken {
  type: 'text' | 'bold' | 'italic' | 'code'
  text: string
}

/**
 * Tokenise the inline Markdown subset the catalog documents for `Text`
 * (`**bold**`, `*italic*`, `` `code` ``). Output is plain text per token so the
 * template never needs v-html.
 */
export function tokenizeInlineMarkdown(input: string): InlineToken[] {
  const tokens: InlineToken[] = []
  let buffer = ''
  const flush = () => {
    if (buffer) {
      tokens.push({ type: 'text', text: buffer })
      buffer = ''
    }
  }
  let i = 0
  const text = typeof input === 'string' ? input : ''
  while (i < text.length) {
    const ch = text[i]
    if (ch === '`') {
      const end = text.indexOf('`', i + 1)
      if (end > i + 1) {
        flush()
        tokens.push({ type: 'code', text: text.slice(i + 1, end) })
        i = end + 1
        continue
      }
    }
    if (ch === '*') {
      const isBold = text[i + 1] === '*'
      const marker = isBold ? '**' : '*'
      const end = text.indexOf(marker, i + marker.length)
      if (end > i + marker.length) {
        const inner = text.slice(i + marker.length, end)
        if (inner.trim() !== '' && !inner.startsWith(' ') && !inner.endsWith(' ')) {
          flush()
          tokens.push({ type: isBold ? 'bold' : 'italic', text: inner })
          i = end + marker.length
          continue
        }
      }
    }
    buffer += ch
    i += 1
  }
  flush()
  return tokens
}

/* ------------------------------------------------------------------ */
/* Chart scale helpers                                                  */
/* ------------------------------------------------------------------ */

export interface NiceScale {
  min: number
  max: number
  step: number
  ticks: number[]
}

function niceNumber(range: number, round: boolean): number {
  if (!(range > 0) || !Number.isFinite(range)) return 1
  const exponent = Math.floor(Math.log10(range))
  const fraction = range / 10 ** exponent
  let niceFraction: number
  if (round) {
    if (fraction < 1.5) niceFraction = 1
    else if (fraction < 3) niceFraction = 2
    else if (fraction < 7) niceFraction = 5
    else niceFraction = 10
  } else {
    if (fraction <= 1) niceFraction = 1
    else if (fraction <= 2) niceFraction = 2
    else if (fraction <= 5) niceFraction = 5
    else niceFraction = 10
  }
  return niceFraction * 10 ** exponent
}

/** A "nice" axis covering [min, max] with about `count` intervals. */
export function niceScale(min: number, max: number, count = 4): NiceScale {
  let lo = Number.isFinite(min) ? min : 0
  let hi = Number.isFinite(max) ? max : 1
  if (lo > hi) [lo, hi] = [hi, lo]
  if (lo === hi) {
    if (lo === 0) hi = 1
    else {
      lo = Math.min(0, lo)
      hi = Math.max(0, hi) === lo ? lo + Math.abs(lo) : Math.max(0, hi)
    }
  }
  const range = niceNumber(hi - lo, false)
  const step = niceNumber(range / Math.max(1, count), true)
  const niceMin = Math.floor(lo / step) * step
  const niceMax = Math.ceil(hi / step) * step
  const ticks: number[] = []
  const precision = Math.max(0, -Math.floor(Math.log10(step)) + 1)
  for (let v = niceMin, guard = 0; v <= niceMax + step * 1e-6 && guard < 64; v += step, guard++) {
    ticks.push(Number(v.toFixed(Math.min(12, precision + 2))))
  }
  return { min: niceMin, max: niceMax, step, ticks }
}

export function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value))
}
