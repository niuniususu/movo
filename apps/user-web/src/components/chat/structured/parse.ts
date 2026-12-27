/**
 * Pure parsers + formatters for the three machine-shaped user messages that
 * used to render as raw JSON inside the blue bubble:
 *
 *   [组件操作] {componentId, action, data}
 *   [路书批注] {artifactId, title, version, comments, html}
 *   [A2UI action] <userMessage?>\n\n```json\n{version, action}\n```
 *
 * This module never changes the message text: the exact same text is still
 * sent to (and stored for) the agent. It only turns a valid payload into a
 * readable card model. Malformed [路书批注] payloads degrade to a readable
 * receipt (degraded: true) instead of falling back to the raw bubble; other
 * malformed payloads still return `null` (never throw).
 */
import type { ComponentActionMeta } from '../../../api/interactionPages'

export const COMPONENT_ACTION_PREFIX = '[组件操作]'
export const ARTIFACT_COMMENTS_PREFIX = '[路书批注]'
export const A2UI_ACTION_PREFIX = '[A2UI action]'

/** Kept in sync with `components/component/componentBridge.ts`. */
export const COMPONENT_ACTION_PATTERN = /^[A-Za-z][A-Za-z0-9_.:-]{0,63}$/

export interface ComponentActionPayload {
  componentId: string
  action: string
  /** Always an object or null (the protocol contract); absent is normalised to null. */
  data: Record<string, unknown> | null
}

export interface ArtifactComment {
  id: string
  comment: string
  /** Quote clue: the anchor selector from the artifact's comment anchor. */
  selector: string
  /** Quote clue: the selected text from the artifact's comment anchor. */
  text: string
}

export interface ArtifactCommentsPayload {
  artifactId: string
  title: string
  version?: number
  comments: ArtifactComment[]
  /** The current version HTML embedded by the backend. Never rendered, only its length is shown. */
  html: string
  /**
   * True when the payload JSON was truncated / malformed and the fields were
   * recovered on a best-effort basis (readable comment text only, `html` is
   * always empty). Callers can use this to show a degraded summary instead of
   * the full card.
   */
  degraded?: boolean
}

export interface A2uiActionBody {
  name: string
  surfaceId: string
  sourceComponentId: string
  timestamp?: string
  context: Record<string, unknown>
  userMessage?: string
}

export interface A2uiActionPayload {
  version?: string
  action: A2uiActionBody
  /** Readable text after the `[A2UI action]` prefix (falls back to action.userMessage). */
  userMessage: string
}

export type StructuredMessage =
  | { kind: 'component-action'; payload: ComponentActionPayload }
  | { kind: 'artifact-comments'; payload: ArtifactCommentsPayload }
  | { kind: 'a2ui-action'; payload: A2uiActionPayload }

/** One `<dt>/<dd>` row in an expanded structured card. */
export interface StructuredField {
  key: string
  label: string
  value: StructuredValue
}

export interface StructuredValue {
  text: string
  /** True when the value should be rendered inside a `<pre>` (objects / complex arrays). */
  block: boolean
}

export interface ComponentFieldEntry {
  key: string
  label: string
  value: StructuredValue
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

function textOf(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

function parsedObject(text: string): Record<string, unknown> | null {
  try {
    const parsed: unknown = JSON.parse(text)
    return isRecord(parsed) ? parsed : null
  } catch {
    return null
  }
}

/**
 * True when `raw` is, or embeds, a raw HTML document: an explicit doctype /
 * `<html>` document, a roadbook-comment payload (which carries the whole
 * current-version HTML), or a long text full of block-level tags. Used as a
 * last line of defence so raw HTML never lands in a chat bubble or a summary.
 */
export function containsRawHtmlDocument(raw: string): boolean {
  const text = typeof raw === 'string' ? raw : String(raw ?? '')
  if (!text) return false
  if (text.includes(ARTIFACT_COMMENTS_PREFIX)) return true
  if (/<!doctype\s+html/i.test(text) || /<html[\s>]/i.test(text)) return true
  if (text.length > 800) {
    const blockTags = text.match(/<(?:div|section|p|h[1-6]|article|main|header|footer|body|table|ul|ol|li|style|script)[\s>]/gi)
    if (blockTags && blockTags.length >= 2) return true
  }
  return false
}

/** Index just past the balanced JSON object starting at `start`, or -1. String-aware. */
function findJsonObjectEnd(text: string, start: number): number {
  let depth = 0
  let inString = false
  let escaped = false
  for (let i = start; i < text.length; i++) {
    const ch = text[i]
    if (inString) {
      if (escaped) escaped = false
      else if (ch === '\\') escaped = true
      else if (ch === '"') inString = false
      continue
    }
    if (ch === '"') inString = true
    else if (ch === '{') depth++
    else if (ch === '}') {
      depth--
      if (depth === 0) return i + 1
    }
  }
  return -1
}

function unescapeJsonString(raw: string): string {
  try {
    const parsed: unknown = JSON.parse('"' + raw + '"')
    return typeof parsed === 'string' ? parsed : raw
  } catch {
    return raw
  }
}

/** Read a complete quoted string field from (possibly truncated) JSON text. */
function readStringField(fragment: string, key: string): string {
  const match = new RegExp('"' + key + '"\\s*:\\s*"((?:[^"\\\\]|\\\\.)*)"').exec(fragment)
  return match ? unescapeJsonString(match[1]) : ''
}

function readVersionField(fragment: string): number | undefined {
  const match = /"version"\s*:\s*"?(-?\d+(?:\.\d+)?)"?/.exec(fragment)
  if (!match) return undefined
  const value = Number(match[1])
  return Number.isFinite(value) ? value : undefined
}

function normalizeVersion(value: unknown): number | undefined {
  if (typeof value === 'number' && Number.isFinite(value)) return value
  if (typeof value === 'string' && value.trim() && Number.isFinite(Number(value))) return Number(value)
  return undefined
}

/**
 * Best-effort comment extraction from a truncated JSON fragment: complete
 * `{...}` comment objects are parsed properly (anchor / id included); any
 * remaining readable `"comment": "…"` string values are recovered by regex.
 */
function extractLooseComments(fragment: string): ArtifactComment[] {
  const comments: ArtifactComment[] = []
  const ranges: Array<[number, number]> = []
  for (let i = 0; i < fragment.length; i++) {
    if (fragment[i] !== '{') continue
    const end = findJsonObjectEnd(fragment, i)
    if (end < 0) continue
    const parsed = parsedObject(fragment.slice(i, end))
    if (!parsed || typeof parsed.comment !== 'string') continue
    const comment = artifactComment(parsed)
    if (comment) {
      comments.push(comment)
      ranges.push([i, end])
    }
    i = end - 1
  }
  const pattern = /"comment"\s*:\s*"((?:[^"\\]|\\.)*)"/g
  let match: RegExpExecArray | null
  while ((match = pattern.exec(fragment)) !== null) {
    const at = match.index
    if (ranges.some(([start, end]) => at >= start && at < end)) continue
    const before = fragment.slice(Math.max(0, at - 240), at)
    const idMatch = /"id"\s*:\s*"((?:[^"\\]|\\.)*)"[^{}]*$/.exec(before)
    const after = fragment.slice(at, at + 600)
    const selectorMatch = /"selector"\s*:\s*"((?:[^"\\]|\\.)*)"/.exec(after)
    const textMatch = /"text"\s*:\s*"((?:[^"\\]|\\.)*)"/.exec(after)
    comments.push({
      id: idMatch ? unescapeJsonString(idMatch[1]) : '',
      comment: unescapeJsonString(match[1]),
      selector: selectorMatch ? unescapeJsonString(selectorMatch[1]).trim() : '',
      text: textMatch ? unescapeJsonString(textMatch[1]).trim() : '',
    })
  }
  return comments
}

/** Parses `PREFIX {json}` and returns the object, or null for anything else. */
function prefixedObject(raw: unknown, prefix: string): Record<string, unknown> | null {
  const text = String(raw ?? '').trim()
  if (!text.startsWith(prefix)) return null
  const json = text.slice(prefix.length).trim()
  if (!json.startsWith('{')) return null
  return parsedObject(json)
}

/* ------------------------------------------------------------------ */
/* [组件操作]                                                          */
/* ------------------------------------------------------------------ */

export function parseComponentAction(raw: unknown): ComponentActionPayload | null {
  const parsed = prefixedObject(raw, COMPONENT_ACTION_PREFIX)
  if (!parsed) return null
  const componentId = textOf(parsed.componentId).trim()
  const action = textOf(parsed.action).trim()
  if (!componentId) return null
  if (!COMPONENT_ACTION_PATTERN.test(action)) return null
  const data = parsed.data === undefined ? null : parsed.data
  if (data !== null && !isRecord(data)) return null
  return { componentId, action, data: data as Record<string, unknown> | null }
}

/* ------------------------------------------------------------------ */
/* [路书批注]                                                          */
/* ------------------------------------------------------------------ */

function artifactComment(raw: unknown): ArtifactComment | null {
  if (!isRecord(raw)) return null
  const anchor = isRecord(raw.anchor) ? raw.anchor : {}
  return {
    id: textOf(raw.id),
    comment: textOf(raw.comment),
    // The backend nests these under `anchor`; historic payload shapes may have
    // them directly on the comment, so both are accepted.
    selector: textOf(raw.selector).trim() || textOf(anchor.selector).trim(),
    text: textOf(raw.text).trim() || textOf(anchor.text).trim(),
  }
}

/**
 * Tolerant `[路书批注]` parser.
 *
 * The marker may appear anywhere in the message (prose before it is ignored),
 * the JSON object is cut out with string-aware brace matching so trailing prose
 * after a complete object is fine, and the object may span several lines.
 *
 * Returns null ONLY when the message carries no `[路书批注]` marker at all.
 * When the marker is present but the JSON is truncated / malformed a best-effort
 * payload is returned with `degraded: true` (artifactId / title may be '',
 * comments recovered from readable `"comment": "…"` fragments, html always '')
 * so the UI can still show a readable receipt instead of a raw blue bubble.
 */
export function parseArtifactComments(raw: unknown): ArtifactCommentsPayload | null {
  const text = typeof raw === 'string' ? raw : String(raw ?? '')
  const markerIndex = text.indexOf(ARTIFACT_COMMENTS_PREFIX)
  if (markerIndex < 0) return null
  const afterMarker = text.slice(markerIndex + ARTIFACT_COMMENTS_PREFIX.length)
  const braceOffset = afterMarker.indexOf('{')
  const fromBrace = braceOffset >= 0 ? afterMarker.slice(braceOffset) : ''
  const end = fromBrace ? findJsonObjectEnd(fromBrace, 0) : -1
  const candidate = end > 0 ? fromBrace.slice(0, end) : ''
  const parsed = candidate ? parsedObject(candidate) : null
  if (parsed) {
    const artifactId = textOf(parsed.artifactId).trim()
    if (artifactId && Array.isArray(parsed.comments)) {
      const comments: ArtifactComment[] = []
      let valid = true
      for (const item of parsed.comments) {
        const comment = artifactComment(item)
        if (!comment) {
          valid = false
          break
        }
        comments.push(comment)
      }
      if (valid) {
        const version = normalizeVersion(parsed.version)
        return {
          artifactId,
          title: textOf(parsed.title).trim(),
          ...(version === undefined ? {} : { version }),
          comments,
          html: textOf(parsed.html),
        }
      }
    }
  }

  // Tolerant path: the payload was cut off or is malformed. Recover only the
  // readable fields; never keep the embedded HTML and never expose raw JSON.
  const fragment = fromBrace || afterMarker
  const title = readStringField(fragment, 'title').trim()
  const version = readVersionField(fragment)
  const artifactMatch = /"artifactId"\s*:\s*"((?:[^"\\]|\\.)*)"/.exec(fragment)
  const artifactId = artifactMatch ? unescapeJsonString(artifactMatch[1]).trim() : ''
  return {
    artifactId,
    title,
    ...(version === undefined ? {} : { version }),
    comments: extractLooseComments(fragment),
    html: '',
    degraded: true,
  }
}

/* ------------------------------------------------------------------ */
/* [A2UI action]                                                       */
/* ------------------------------------------------------------------ */

interface A2uiHeadAndBody {
  head: string
  block: Record<string, unknown>
}

function a2uiHeadAndBody(raw: unknown): A2uiHeadAndBody | null {
  const text = String(raw ?? '').trim()
  if (!text.startsWith(A2UI_ACTION_PREFIX)) return null
  const rest = text.slice(A2UI_ACTION_PREFIX.length)
  // The sender writes `[A2UI action] <userMessage?>\n\n```json\n{...}\n````.
  const open = /(?:^|\r?\n)[ \t]*```json[^\S\r\n]*\r?\n/i.exec(rest)
  if (!open) return null
  const head = rest.slice(0, open.index).trim()
  const bodyStart = open.index + open[0].length
  const close = rest.lastIndexOf('```')
  if (close < bodyStart) return null
  const block = parsedObject(rest.slice(bodyStart, close).trim())
  if (!block) return null
  return { head, block }
}

export function parseA2uiAction(raw: unknown): A2uiActionPayload | null {
  const read = a2uiHeadAndBody(raw)
  if (!read) return null
  const rawAction = read.block.action
  if (!isRecord(rawAction)) return null
  const name = textOf(rawAction.name).trim()
  if (!name) return null
  const actionUserMessage = textOf(rawAction.userMessage).trim()
  const userMessage = read.head || actionUserMessage
  const version = textOf(read.block.version).trim()
  const timestamp = textOf(rawAction.timestamp).trim()
  const action: A2uiActionBody = {
    name,
    surfaceId: textOf(rawAction.surfaceId).trim(),
    sourceComponentId: textOf(rawAction.sourceComponentId).trim(),
    ...(timestamp ? { timestamp } : {}),
    context: isRecord(rawAction.context) ? rawAction.context : {},
    ...(userMessage ? { userMessage } : {}),
  }
  return {
    ...(version ? { version } : {}),
    action,
    userMessage,
  }
}

/* ------------------------------------------------------------------ */
/* Dispatch (after question_answer + [交互页提交] in the caller)       */
/* ------------------------------------------------------------------ */

export function parseStructuredMessage(raw: unknown): StructuredMessage | null {
  const text = String(raw ?? '').trim()
  if (!text) return null
  if (text.startsWith(COMPONENT_ACTION_PREFIX)) {
    const payload = parseComponentAction(text)
    return payload ? { kind: 'component-action', payload } : null
  }
  // [路书批注] is matched anywhere in the text: the backend normally prefixes
  // it, but historic / forwarded messages may carry leading prose.
  if (text.includes(ARTIFACT_COMMENTS_PREFIX)) {
    const payload = parseArtifactComments(text)
    return payload ? { kind: 'artifact-comments', payload } : null
  }
  if (text.startsWith(A2UI_ACTION_PREFIX)) {
    const payload = parseA2uiAction(text)
    return payload ? { kind: 'a2ui-action', payload } : null
  }
  return null
}

/* ------------------------------------------------------------------ */
/* Sensitive data + value formatting                                   */
/* ------------------------------------------------------------------ */

/**
 * Key fragments that must never be shown. Case-insensitive, substring match;
 * delimiters are ignored so `api_key`, `apiKey` and `X-Api-Key` all match.
 * Applied to every field of the component action `data` and to nested keys
 * inside objects / arrays before they are stringified.
 */
const SENSITIVE_KEY_PARTS = [
  'token',
  'secret',
  'password',
  'passwd',
  'pwd',
  'authorization',
  'apikey',
  'accesskey',
  'privatekey',
  'credential',
  'cookie',
  '密码',
  '令牌',
  '密钥',
]

function normalizedKey(key: string): string {
  return key.toLowerCase().replace(/[\s_.\-/]+/g, '')
}

export function isSensitiveKey(key: string): boolean {
  const normalized = normalizedKey(key)
  return SENSITIVE_KEY_PARTS.some((part) => normalized.includes(normalizedKey(part)))
}

function sanitizedForDisplay(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(sanitizedForDisplay)
  if (isRecord(value)) {
    return Object.fromEntries(
      Object.entries(value)
        .filter(([key]) => !isSensitiveKey(key))
        .map(([key, inner]) => [key, sanitizedForDisplay(inner)]),
    )
  }
  return value
}

function prettyJson(value: unknown): string {
  try {
    const text = JSON.stringify(sanitizedForDisplay(value), null, 2)
    return typeof text === 'string' ? text : String(value)
  } catch {
    return String(value)
  }
}

/**
 * Human-readable value for the expanded `<dl>`.
 * - strings verbatim (empty → —), numbers verbatim, booleans 是/否
 * - arrays of primitives joined with 、; arrays containing objects/arrays → indented JSON
 * - objects → indented JSON (rendered in a `<pre>` by the card; always text, never HTML)
 */
export function formatStructuredValue(value: unknown): StructuredValue {
  if (value === null || value === undefined) return { text: '—', block: false }
  if (typeof value === 'string') return { text: value || '—', block: false }
  if (typeof value === 'number') return { text: Number.isFinite(value) ? String(value) : '—', block: false }
  if (typeof value === 'boolean') return { text: value ? '是' : '否', block: false }
  if (Array.isArray(value)) {
    if (!value.length) return { text: '—', block: false }
    const simple = value.every((item) => item === null || ['string', 'number', 'boolean'].includes(typeof item))
    if (simple) {
      return {
        text: value
          .map((item) => {
            if (item === null || item === undefined) return '—'
            if (typeof item === 'boolean') return item ? '是' : '否'
            if (typeof item === 'number' && !Number.isFinite(item)) return '—'
            return String(item)
          })
          .join('、'),
        block: false,
      }
    }
    return { text: prettyJson(value), block: true }
  }
  if (isRecord(value)) return { text: prettyJson(value), block: true }
  return { text: String(value), block: false }
}

/* ------------------------------------------------------------------ */
/* [组件操作] detail model                                             */
/* ------------------------------------------------------------------ */

/**
 * Detail rows for `[组件操作]`:
 *   1. keys declared in `actions.fields` (declaration order) that exist in data;
 *   2. all remaining data keys (original order).
 * Sensitive keys are skipped even when declared. Undeclared keys keep the raw key
 * as their label; declared keys use the backend-provided Chinese label.
 */
export function componentFieldEntries(
  data: Record<string, unknown> | null,
  actionMeta?: Pick<ComponentActionMeta, 'fields'> | null,
): ComponentFieldEntry[] {
  if (!data) return []
  const declared = actionMeta && isRecord(actionMeta.fields) ? actionMeta.fields : {}
  const entries: ComponentFieldEntry[] = []
  const used = new Set<string>()
  for (const key of Object.keys(declared)) {
    if (used.has(key) || isSensitiveKey(key)) continue
    if (!Object.prototype.hasOwnProperty.call(data, key)) continue
    const label = textOf(declared[key]).trim() || key
    entries.push({ key, label, value: formatStructuredValue(data[key]) })
    used.add(key)
  }
  for (const key of Object.keys(data)) {
    if (used.has(key) || isSensitiveKey(key)) continue
    entries.push({ key, label: key, value: formatStructuredValue(data[key]) })
    used.add(key)
  }
  return entries
}

export const COMPONENT_SUMMARY_MAX_CHARS = 100
const COMPONENT_SUMMARY_KEYS = ['instruction', 'message', 'summary', 'text', 'reason', 'comment'] as const

export function collapseWhitespace(value: unknown): string {
  return String(value ?? '').replace(/\s+/g, ' ').trim()
}

export function truncateOneLine(value: unknown, maxChars = COMPONENT_SUMMARY_MAX_CHARS): string {
  const text = collapseWhitespace(value)
  if (text.length <= maxChars) return text
  return `${text.slice(0, Math.max(1, maxChars - 1)).trimEnd()}…`
}

/**
 * Single-line summary for `[组件操作]`: first non-empty string among
 * instruction / message / summary / text / reason / comment (100 chars max),
 * otherwise "N 个字段" (visible fields only) or "无附加数据".
 */
export function componentActionSummary(
  data: Record<string, unknown> | null,
  fields: ComponentFieldEntry[],
): string {
  if (data) {
    for (const key of COMPONENT_SUMMARY_KEYS) {
      const value = data[key]
      if (typeof value === 'string' && value.trim()) return truncateOneLine(value)
    }
  }
  if (!fields.length) return '无附加数据'
  return `${fields.length} 个字段`
}

/* ------------------------------------------------------------------ */
/* [A2UI action] detail model                                          */
/* ------------------------------------------------------------------ */

/** Title for the A2UI card: the readable text, or "A2UI 操作" when absent. */
export function a2uiActionTitle(payload: A2uiActionPayload): string {
  return collapseWhitespace(payload.userMessage || payload.action.userMessage || '') || 'A2UI 操作'
}

function pad2(value: number): string {
  return String(value).padStart(2, '0')
}

/** Local `YYYY-MM-DD HH:mm:ss` for a parseable timestamp, otherwise ''. */
export function formatA2uiTimestamp(value: unknown): string {
  if (typeof value !== 'string' && typeof value !== 'number') return ''
  if (typeof value === 'string' && !value.trim()) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())} `
    + `${pad2(date.getHours())}:${pad2(date.getMinutes())}:${pad2(date.getSeconds())}`
}

/**
 * Detail rows for `[A2UI action]`. Fixed protocol fields use Chinese labels;
 * `context` keys keep their original names (see README: the action name and
 * context keys are deliberately NOT auto-humanised).
 */
export function a2uiDetailEntries(payload: A2uiActionPayload): StructuredField[] {
  const action = payload.action
  const entries: StructuredField[] = [
    { key: 'name', label: '动作名', value: { text: action.name, block: false } },
    { key: 'surfaceId', label: '界面标识', value: { text: action.surfaceId || '—', block: false } },
    { key: 'sourceComponentId', label: '来源组件', value: { text: action.sourceComponentId || '—', block: false } },
  ]
  const when = formatA2uiTimestamp(action.timestamp)
  if (when) entries.push({ key: 'timestamp', label: '时间', value: { text: when, block: false } })
  for (const [key, value] of Object.entries(action.context)) {
    if (isSensitiveKey(key)) continue
    entries.push({ key: `context.${key}`, label: key, value: formatStructuredValue(value) })
  }
  return entries
}
