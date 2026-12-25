import type { CardParseContext } from './registry'
import type {
  CardBlockBase,
  CardTone,
  ChecklistCardBlock,
  ChecklistItem,
  CompareAlign,
  CompareColumn,
  CompareTableCardBlock,
  MetricsCardBlock,
  MetricItem,
  RiskItem,
  RiskLevel,
  RiskListCardBlock,
} from './types'

export const MAX_CARD_TEXT = 500
export const MAX_METRICS = 12
export const MAX_CHECKLIST_ITEMS = 40
export const MAX_RISK_ITEMS = 24
export const MAX_COMPARE_COLUMNS = 8
export const MAX_COMPARE_ROWS = 30

const TONES = new Set<CardTone>(['neutral', 'positive', 'warning', 'critical'])
const ALIGNS = new Set<CompareAlign>(['left', 'center', 'right'])
const RESERVED_KEYS = new Set(['__proto__', 'constructor', 'prototype'])

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

function text(value: unknown, max = MAX_CARD_TEXT): string {
  if (typeof value === 'string') return value.trim().slice(0, max)
  if (typeof value === 'number' && Number.isFinite(value)) return String(value).slice(0, max)
  return ''
}

function optionalText(value: unknown, max = MAX_CARD_TEXT): string | undefined {
  return text(value, max) || undefined
}

function base(raw: Record<string, unknown>, context: CardParseContext): CardBlockBase {
  return {
    cardType: context.cardType,
    version: context.version,
    title: optionalText(raw.title, 160),
    subtitle: optionalText(raw.subtitle, 240),
    note: optionalText(raw.note, MAX_CARD_TEXT),
  }
}

export function parseMetricsCard(raw: Record<string, unknown>, context: CardParseContext): MetricsCardBlock | null {
  if (!Array.isArray(raw.items) || raw.items.length === 0 || raw.items.length > MAX_METRICS) return null
  const items: MetricItem[] = []
  for (const entry of raw.items) {
    if (!isRecord(entry)) return null
    const label = text(entry.label, 120)
    if (!label) return null
    const item: MetricItem = { label }
    const value = text(entry.value, 80)
    if (value) item.value = value
    const unit = text(entry.unit, 24)
    if (unit) item.unit = unit
    const detail = text(entry.detail)
    if (detail) item.detail = detail
    if (TONES.has(entry.tone as CardTone)) item.tone = entry.tone as CardTone
    items.push(item)
  }
  return { ...base(raw, context), cardType: 'metrics', items }
}

export function parseChecklistCard(raw: Record<string, unknown>, context: CardParseContext): ChecklistCardBlock | null {
  if (!Array.isArray(raw.items) || raw.items.length === 0 || raw.items.length > MAX_CHECKLIST_ITEMS) return null
  const items: ChecklistItem[] = []
  for (const entry of raw.items) {
    if (!isRecord(entry)) return null
    const label = text(entry.label, 240)
    if (!label) return null
    const item: ChecklistItem = { label, checked: entry.checked === true }
    const detail = text(entry.detail)
    if (detail) item.detail = detail
    items.push(item)
  }
  return { ...base(raw, context), cardType: 'checklist', items }
}

export function normalizeRiskLevel(value: unknown): RiskLevel | null {
  const level = text(value, 24).toLowerCase()
  if (['high', 'critical', 'severe', '高', '高风险', '严重', '严重风险'].includes(level)) return 'high'
  if (['medium', 'moderate', 'mid', '中', '中风险', '中等', '中等风险'].includes(level)) return 'medium'
  if (['low', 'minor', '低', '低风险', '轻微'].includes(level)) return 'low'
  return null
}

export function parseRiskListCard(raw: Record<string, unknown>, context: CardParseContext): RiskListCardBlock | null {
  if (!Array.isArray(raw.items) || raw.items.length === 0 || raw.items.length > MAX_RISK_ITEMS) return null
  const items: RiskItem[] = []
  for (const entry of raw.items) {
    if (!isRecord(entry)) return null
    const level = normalizeRiskLevel(entry.level)
    const clause = text(entry.clause, 120)
    const issue = text(entry.issue)
    const suggestion = text(entry.suggestion)
    if (!level || !clause || !issue || !suggestion) return null
    items.push({ level, clause, issue, suggestion })
  }
  return { ...base(raw, context), cardType: 'risk-list', items }
}

export function parseCompareTableCard(raw: Record<string, unknown>, context: CardParseContext): CompareTableCardBlock | null {
  if (!Array.isArray(raw.columns) || raw.columns.length === 0 || raw.columns.length > MAX_COMPARE_COLUMNS) return null
  const columns: CompareColumn[] = []
  const seen = new Set<string>()
  for (const entry of raw.columns) {
    let key = ''
    let label = ''
    let align: CompareAlign | undefined
    if (typeof entry === 'string') {
      key = text(entry, 40)
      label = key
    } else if (isRecord(entry)) {
      key = text(entry.key, 40)
      label = text(entry.label, 80) || key
      if (ALIGNS.has(entry.align as CompareAlign)) align = entry.align as CompareAlign
    } else {
      return null
    }
    if (!key || !label || seen.has(key) || RESERVED_KEYS.has(key)) return null
    seen.add(key)
    const column: CompareColumn = { key, label }
    if (align) column.align = align
    columns.push(column)
  }
  if (!Array.isArray(raw.rows) || raw.rows.length === 0 || raw.rows.length > MAX_COMPARE_ROWS) return null
  const rows: Array<Record<string, string>> = []
  for (const entry of raw.rows) {
    const row: Record<string, string> = {}
    let hasValue = false
    if (Array.isArray(entry)) {
      columns.forEach((column, index) => {
        const cell = text(entry[index], 300)
        row[column.key] = cell
        if (cell) hasValue = true
      })
    } else if (isRecord(entry)) {
      for (const column of columns) {
        const cell = text(entry[column.key], 300)
        row[column.key] = cell
        if (cell) hasValue = true
      }
    } else {
      return null
    }
    if (!hasValue) return null
    rows.push(row)
  }
  return { ...base(raw, context), cardType: 'compare-table', columns, rows }
}
