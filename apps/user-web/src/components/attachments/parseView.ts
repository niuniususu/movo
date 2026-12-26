/**
 * Pure presentation helpers for the attachment parse card (T-0099 §1.2, t10).
 * No DOM / no network: easy to unit-test and shared by `AttachmentParseCard.vue`.
 */
import { isTerminalParseStatus, type AttachmentParseStatus, type AttachmentParseView } from '../../api/attachmentParse'

/** Poll interval while the server is still parsing (pending/parsing). */
export const PARSE_POLL_INTERVAL_MS = 1200
/** Expanded preview shows at most this many characters of the parsed text. */
export const PARSE_PREVIEW_MAX_CHARS = 4000
/** Collapsed teaser is clamped to this many lines. */
export const PARSE_PREVIEW_TEASER_LINES = 6
/** Longest single teaser line kept in the DOM (the visual clamp hides the rest). */
const TEASER_LINE_MAX_CHARS = 160
/** Failed reason shown in the badge is clipped to this length (full text in title attr). */
const BADGE_REASON_MAX_CHARS = 120

/** Status shown by the card: server status, or `unknown` before the first answer / after a silent failure. */
export type AttachmentParseDisplayStatus = AttachmentParseStatus | 'unknown'

export function isTerminalStatus(status: unknown): boolean {
  return isTerminalParseStatus(status)
}

/** Normalise any status-ish value to a display status (`unknown` for anything unrecognised). */
export function toDisplayStatus(value: unknown): AttachmentParseDisplayStatus {
  switch (value) {
    case 'pending':
    case 'parsing':
    case 'done':
    case 'failed':
    case 'unsupported':
      return value
    default:
      return 'unknown'
  }
}

export type ParseBadgeTone = 'pending' | 'done' | 'failed' | 'unsupported' | 'unknown'

export function parseBadgeTone(status: AttachmentParseDisplayStatus): ParseBadgeTone {
  switch (status) {
    case 'pending':
    case 'parsing':
      return 'pending'
    case 'done':
      return 'done'
    case 'failed':
      return 'failed'
    case 'unsupported':
      return 'unsupported'
    default:
      return 'unknown'
  }
}

export interface ParseBadgeSource {
  status: AttachmentParseDisplayStatus
  pages?: number
  chars?: number
  error?: string
}

function cleanReason(value: unknown): string {
  return String(value ?? '').replace(/\s+/g, ' ').trim()
}

/**
 * Badge text by state:
 *  - pending / parsing → `解析中…`
 *  - done → `已解析 · N 页 · N 字`
 *  - failed → `解析失败：原因` (reason clipped for the badge; '' → 未知原因)
 *  - unsupported → `暂不支持`
 *  - unknown → `解析状态未知`
 */
export function parseBadgeText(source: ParseBadgeSource): string {
  const status = toDisplayStatus(source && source.status)
  switch (status) {
    case 'pending':
    case 'parsing':
      return '解析中…'
    case 'done': {
      const pages = Math.max(0, Math.floor(Number(source.pages) || 0))
      const chars = Math.max(0, Math.floor(Number(source.chars) || 0))
      return `已解析 · ${pages} 页 · ${chars} 字`
    }
    case 'failed': {
      const reason = cleanReason(source.error)
      if (!reason) return '解析失败：未知原因'
      const clipped = reason.length > BADGE_REASON_MAX_CHARS ? `${reason.slice(0, BADGE_REASON_MAX_CHARS - 1)}…` : reason
      return `解析失败：${clipped}`
    }
    case 'unsupported':
      return '暂不支持'
    default:
      return '解析状态未知'
  }
}

/** Full failure reason for the badge's title attribute (unclipped). */
export function parseFailureTitle(view: Pick<AttachmentParseView, 'error'> | null | undefined): string {
  return cleanReason(view && view.error) || '未知原因'
}

/** Human file size: `512 B`, `12.3 KB`, `1.5 MB`, `2 GB`. '' when unknown/invalid. */
export function formatAttachmentSize(bytes: unknown): string {
  if (bytes === null || bytes === undefined || bytes === '' || typeof bytes === 'boolean') return ''
  const n = Number(bytes)
  if (!Number.isFinite(n) || n < 0) return ''
  if (n < 1024) return `${Math.round(n)} B`
  const units = ['KB', 'MB', 'GB', 'TB']
  let value = n / 1024
  let unit = 0
  while (value >= 1024 && unit < units.length - 1) { value /= 1024; unit += 1 }
  const digits = value >= 100 ? 0 : (value >= 10 ? 1 : 2)
  return `${value.toFixed(digits).replace(/\.0+$/, '').replace(/(\.\d*?)0+$/, '$1')} ${units[unit]}`
}

/** Collapsed teaser: the first 6 lines, each clipped to 160 chars (CSS also line-clamps to 6). */
export function teaserText(markdown: unknown): string {
  const text = String(markdown ?? '')
  if (!text) return ''
  return text
    .split(/\r?\n/)
    .slice(0, PARSE_PREVIEW_TEASER_LINES)
    .map((line) => (line.length > TEASER_LINE_MAX_CHARS ? `${line.slice(0, TEASER_LINE_MAX_CHARS - 1)}…` : line))
    .join('\n')
}

export interface ParsePreviewSlice {
  /** At most PARSE_PREVIEW_MAX_CHARS characters of the parsed text (plain text, never HTML). */
  text: string
  /** True when the parsed text is longer than the preview cap. */
  clipped: boolean
  /** Full length of the parsed text returned by the server. */
  length: number
}

export function previewSlice(markdown: unknown, maxChars: number = PARSE_PREVIEW_MAX_CHARS): ParsePreviewSlice {
  const text = String(markdown ?? '')
  const cap = Number.isFinite(maxChars) && maxChars > 0 ? Math.floor(maxChars) : PARSE_PREVIEW_MAX_CHARS
  return { text: text.slice(0, cap), clipped: text.length > cap, length: text.length }
}

/** Total character count to show in truncation notices: server count vs. delivered preview text. */
export function totalParseChars(view: Pick<AttachmentParseView, 'chars' | 'markdown'> | null | undefined): number {
  const chars = Number(view && view.chars)
  const delivered = String((view && view.markdown) ?? '').length
  return Math.max(Number.isFinite(chars) ? Math.floor(chars) : 0, delivered)
}

/**
 * Truncation notice(s) for the expanded preview, or '' when nothing is cut.
 *  - preview clipped at 4000 chars → `已截断：仅显示前 4000 字符（共 N 字）`
 *  - server truncated the stored parse result → `原文过长，解析结果已截断（共 N 字）`
 */
export function truncationNotice(view: Pick<AttachmentParseView, 'chars' | 'markdown' | 'truncated'> | null | undefined): string {
  if (!view) return ''
  const notes: string[] = []
  const slice = previewSlice(view.markdown)
  const total = totalParseChars(view)
  if (slice.clipped) notes.push(`已截断：仅显示前 ${PARSE_PREVIEW_MAX_CHARS} 字符（共 ${total} 字）`)
  if (view.truncated) notes.push(`原文过长，解析结果已截断（共 ${total} 字）`)
  return notes.join('；')
}

/** Only allow links the browser can safely open from a message attachment. */
export function safeAttachmentHref(href: unknown): string {
  const value = String(href ?? '').trim()
  if (!value) return ''
  if (/^(https?:|blob:|data:)/i.test(value) || value.startsWith('/') || value.startsWith('./') || value.startsWith('../')) return value
  return ''
}
