import type { Locale } from '../../composables/i18n'
import { labels } from '../../locales/memory'

export type MemorySource = {
  session_id: string | null
  title: string | null
  time: string | null
  kind: string | null
  status: string
  support: number
  confirmed: boolean
  outcome: string | null
  quote: string | null
  episode: string
}

export type MemoryItem = {
  id: string
  headline: string
  content: string
  kind: string | null
  origin: string
  status: string
  support: number
  confirmed: boolean
  core: boolean
  edited: boolean
  episode: string
  updated: string | null
  sources: MemorySource[]
}

export type MemoryState = { enabled: boolean; version: number; summary: string; items: MemoryItem[] }

const KIND_KEYS: Record<string, keyof typeof labels.zh> = {
  identity: 'kindIdentity',
  preference: 'kindPreference',
  self_assessment: 'kindSelfAssessment',
  constraint: 'kindConstraint',
  decision: 'kindDecision',
  experience: 'kindExperience',
  goal: 'kindGoal',
}

function text(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

function normalizeSource(raw: any): MemorySource {
  return {
    session_id: typeof raw?.session_id === 'string' ? raw.session_id : null,
    title: typeof raw?.title === 'string' ? raw.title : null,
    time: typeof raw?.time === 'string' ? raw.time : null,
    kind: typeof raw?.kind === 'string' ? raw.kind : null,
    status: text(raw?.status) || 'active',
    support: Number.isFinite(raw?.support) ? Number(raw.support) : 0,
    confirmed: raw?.confirmed === true,
    outcome: typeof raw?.outcome === 'string' ? raw.outcome : null,
    quote: typeof raw?.quote === 'string' ? raw.quote : null,
    episode: text(raw?.episode),
  }
}

/** Tolerate older or partial payloads: missing items never imply missing summary. */
export function normalizeMemoryState(raw: any): MemoryState {
  const items: MemoryItem[] = Array.isArray(raw?.items)
    ? raw.items
        .filter((item: any) => item && typeof item.id === 'string' && item.id)
        .map((item: any) => {
          const headline = text(item.headline) || text(item.content)
          const content = text(item.content) || headline
          return {
            id: item.id,
            headline,
            content,
            kind: typeof item.kind === 'string' ? item.kind : null,
            origin: text(item.origin) || 'unknown',
            status: text(item.status) || 'active',
            support: Number.isFinite(item.support) ? Number(item.support) : 0,
            confirmed: item.confirmed === true,
            core: item.core === true,
            edited: item.edited === true,
            episode: text(item.episode),
            updated: typeof item.updated === 'string' ? item.updated : null,
            sources: Array.isArray(item.sources) ? item.sources.map(normalizeSource) : [],
          }
        })
        .filter((item: MemoryItem) => item.headline)
    : []
  return {
    enabled: raw?.enabled === true,
    version: Number.isFinite(raw?.version) ? Number(raw.version) : 0,
    summary: text(raw?.summary),
    items,
  }
}

export function kindLabel(kind: string | null | undefined, locale: Locale): string {
  const table = labels[locale] as Record<string, string>
  const key = kind ? KIND_KEYS[kind] : undefined
  return (key && table[key]) || table.kindOther
}

export function originLabel(origin: string | null | undefined, locale: Locale): string {
  const l = labels[locale]
  if (origin === 'automatic') return l.originAutomatic
  if (origin === 'manual') return l.originManual
  if (origin === 'legacy') return l.originLegacy
  return l.originUnknown
}

export function statusLabel(entry: { status?: string | null; confirmed?: boolean } | null | undefined, locale: Locale): string {
  const l = labels[locale]
  if (entry?.status === 'unresolved') return l.statusUnresolved
  if (entry?.status === 'provisional') return l.statusProvisional
  return entry?.confirmed ? l.statusConfirmed : l.statusActive
}

export function statusTone(entry: { status?: string | null; confirmed?: boolean } | null | undefined): string {
  if (entry?.status === 'unresolved') return 'tone-danger'
  if (entry?.status === 'provisional') return 'tone-warn'
  return entry?.confirmed ? 'tone-ok' : 'tone-muted'
}

export function formatMemoryTime(value: string | null | undefined, locale: Locale): string {
  if (!value) return ''
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return ''
  return new Intl.DateTimeFormat(locale === 'zh' ? 'zh-CN' : 'en-US', {
    year: 'numeric', month: 'short', day: 'numeric',
  }).format(parsed)
}

export function sourceTitle(source: MemorySource, locale: Locale): string {
  const title = text(source.title).trim()
  if (title) return title
  return source.session_id ? labels[locale].untitledChat : ''
}

export function sourceSummary(source: MemorySource, locale: Locale): string {
  const l = labels[locale]
  const parts: string[] = []
  const title = sourceTitle(source, locale)
  if (title) parts.push(title)
  const time = formatMemoryTime(source.time, locale)
  if (time) parts.push(time)
  if (source.kind) parts.push(kindLabel(source.kind, locale))
  parts.push(statusLabel(source, locale))
  if (source.support > 1) parts.push(l.supportCount.replace('{n}', String(source.support)))
  return parts.join(' · ')
}
