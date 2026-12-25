// Normalized payloads rendered by the MOVO card registry.
// The same envelope is used by the ```movo-card``` fence and by the
// `card` field of normalized chat events, so the backend can reuse it.

export type CardTone = 'neutral' | 'positive' | 'warning' | 'critical'

export interface CardBlockBase {
  cardType: string
  /** Renderer/schema version supplied by the registry (not by the model). */
  version?: string
  title?: string
  subtitle?: string
  note?: string
}

export interface MetricItem {
  label: string
  value?: string
  unit?: string
  detail?: string
  tone?: CardTone
}

export interface MetricsCardBlock extends CardBlockBase {
  cardType: 'metrics'
  items: MetricItem[]
}

export interface ChecklistItem {
  label: string
  detail?: string
  checked: boolean
}

export interface ChecklistCardBlock extends CardBlockBase {
  cardType: 'checklist'
  items: ChecklistItem[]
}

export type RiskLevel = 'high' | 'medium' | 'low'

export interface RiskItem {
  level: RiskLevel
  clause: string
  issue: string
  suggestion: string
}

export interface RiskListCardBlock extends CardBlockBase {
  cardType: 'risk-list'
  items: RiskItem[]
}

export type CompareAlign = 'left' | 'center' | 'right'

export interface CompareColumn {
  key: string
  label: string
  align?: CompareAlign
}

export interface CompareTableCardBlock extends CardBlockBase {
  cardType: 'compare-table'
  columns: CompareColumn[]
  rows: Array<Record<string, string>>
}

/**
 * Escape hatch for card types registered at runtime with `registerCard`.
 * Built-in cards narrow to their own payload via the `cardType` literal.
 */
export interface CustomCardBlock extends CardBlockBase {
  [key: string]: unknown
}

export type CardBlock =
  | MetricsCardBlock
  | ChecklistCardBlock
  | RiskListCardBlock
  | CompareTableCardBlock
  | CustomCardBlock

export type BuiltinCardType = 'metrics' | 'checklist' | 'risk-list' | 'compare-table'
