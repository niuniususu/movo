/**
 * One-line, human-readable summaries for user messages that may carry a
 * machine-shaped payload ([路书批注] / [块提交] / [交互页提交] / [组件操作] /
 * [A2UI action]) or an embedded raw HTML document.
 *
 * Pure TypeScript — no Vue imports. Used by the chat turn navigation, the
 * conversation-history drawer and anywhere else that needs a short label
 * without leaking raw JSON / HTML / artifact ids.
 *
 * Never throws. The message text itself is never modified.
 */
import { parseBlockSubmission } from '../../blocks/blockSubmission'
import { containsRawHtmlDocument } from './structured/parse'

const ARTIFACT_COMMENTS_MARKER = '[路书批注]'
const BLOCK_SUBMISSION_MARKER = '[块提交]'
const INTERACTION_SUBMIT_MARKER = '[交互页提交]'
const COMPONENT_ACTION_MARKER = '[组件操作]'
const A2UI_ACTION_MARKER = '[A2UI action]'
const OMITTED_DOCUMENT_SUMMARY = '已发送文档内容'

function collapse(value: string): string {
  return String(value ?? '').replace(/\s+/g, ' ').trim()
}

/** Code-point-safe truncation; the result never exceeds `maxLen` characters. */
function clip(text: string, maxLen: number): string {
  const max = Number.isFinite(maxLen) ? Math.max(0, Math.floor(maxLen)) : 90
  const chars = Array.from(text)
  if (chars.length <= max) return text
  if (max <= 0) return ''
  if (max === 1) return '…'
  return chars.slice(0, max - 1).join('').trimEnd() + '…'
}

/** Strip anything tag-shaped and fold whitespace so a title can never smuggle HTML. */
function sanitizeInline(value: string): string {
  return collapse(String(value ?? '').replace(/<[^>]*>/g, ' '))
}

function parseJsonRecord(text: string): Record<string, any> | null {
  try {
    const parsed: unknown = JSON.parse(text)
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? (parsed as Record<string, any>) : null
  } catch {
    return null
  }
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

/** Text between the marker and the first balanced JSON object (tolerant of trailing prose). */
function fragmentAfterMarker(text: string, marker: string): string {
  const index = text.indexOf(marker)
  if (index < 0) return ''
  const after = text.slice(index + marker.length)
  const brace = after.indexOf('{')
  if (brace < 0) return after
  const end = findJsonObjectEnd(after, brace)
  return end > brace ? after.slice(brace, end) : after.slice(brace)
}

function summarizeArtifactComments(text: string, maxLen: number): string {
  const fragment = fragmentAfterMarker(text, ARTIFACT_COMMENTS_MARKER)
  const parsed = fragment.startsWith('{') ? parseJsonRecord(fragment) : null
  let title = ''
  let version: number | undefined
  let count: number | undefined
  if (parsed) {
    title = typeof parsed.title === 'string' ? parsed.title : ''
    if (typeof parsed.version === 'number' && Number.isFinite(parsed.version)) version = parsed.version
    else if (typeof parsed.version === 'string' && parsed.version.trim() && Number.isFinite(Number(parsed.version))) version = Number(parsed.version)
    if (Array.isArray(parsed.comments)) count = parsed.comments.length
  }
  if (!title) title = readStringField(fragment, 'title')
  if (version === undefined) version = readVersionField(fragment)
  if (count === undefined) {
    const occurrences = fragment.match(/"comment"\s*:/g)
    if (occurrences && occurrences.length > 0) count = occurrences.length
  }
  const cleanTitle = sanitizeInline(title)
  let summary: string
  if (cleanTitle) {
    summary = count !== undefined
      ? `对「${cleanTitle}」提交了 ${count} 条修改意见`
      : `对「${cleanTitle}」提交了文档修改意见`
  } else {
    summary = count !== undefined ? `提交了 ${count} 条文档修改意见` : '提交了文档修改意见'
  }
  if (version !== undefined) summary += `（v${version}）`
  return clip(summary, maxLen)
}

function summarizeBlockSubmission(text: string, maxLen: number): string {
  const payload = parseBlockSubmission(text)
  const action = String(payload?.actionKey || '').trim().toLowerCase()
  let summary = '已提交配置'
  if (action === 'confirm') summary = '已确认提交'
  else if (action === 'revise') summary = '已提交修改意见'
  return clip(summary, maxLen)
}

function summarizeInteractionSubmission(text: string, maxLen: number): string {
  const fragment = fragmentAfterMarker(text, INTERACTION_SUBMIT_MARKER)
  const parsed = fragment.startsWith('{') ? parseJsonRecord(fragment) : null
  let pageTitle = parsed && typeof parsed.pageTitle === 'string' ? parsed.pageTitle : ''
  if (!pageTitle) pageTitle = readStringField(fragment, 'pageTitle')
  const cleanTitle = sanitizeInline(pageTitle)
  return clip(cleanTitle ? `已提交「${cleanTitle}」` : '已提交表单', maxLen)
}

function summarizeComponentAction(maxLen: number): string {
  // `[组件操作] {componentId, action, data}` is always a page-component
  // interaction; the readable label never needs any part of the JSON payload.
  return clip('操作了页面组件', maxLen)
}

function summarizeA2uiAction(text: string, maxLen: number): string {
  const index = text.indexOf(A2UI_ACTION_MARKER)
  const rest = index < 0 ? text : text.slice(index + A2UI_ACTION_MARKER.length)
  const fence = rest.indexOf('```')
  const head = collapse(fence >= 0 ? rest.slice(0, fence) : rest)
  if (!head || head.startsWith('{') || head.startsWith('[')) return clip('执行了界面操作', maxLen)
  if (containsRawHtmlDocument(head)) return clip(OMITTED_DOCUMENT_SUMMARY, maxLen)
  return clip(head, maxLen)
}

/**
 * Describe a user message in one readable line (≤ `maxLen` characters).
 *
 * Priority: [路书批注] → [块提交] → [交互页提交] → [组件操作] → [A2UI action]
 * → raw HTML document fallback → plain text. Raw JSON / HTML / artifact ids
 * are never returned.
 */
export function describeUserMessage(content: string, maxLen = 90): string {
  const raw = typeof content === 'string' ? content : String(content ?? '')
  const limit = Number.isFinite(maxLen) ? Math.max(1, Math.floor(maxLen)) : 90
  const text = raw.trim()
  if (!text) return ''
  const hasArtifact = text.includes(ARTIFACT_COMMENTS_MARKER)
  const hasBlock = text.includes(BLOCK_SUBMISSION_MARKER)
  const hasInteraction = text.includes(INTERACTION_SUBMIT_MARKER)
  const hasComponent = text.includes(COMPONENT_ACTION_MARKER)
  const hasA2ui = text.includes(A2UI_ACTION_MARKER)
  if (!hasArtifact && !hasBlock && !hasInteraction && !hasComponent && !hasA2ui) {
    if (containsRawHtmlDocument(text)) return clip(OMITTED_DOCUMENT_SUMMARY, limit)
    return clip(collapse(text), limit)
  }
  let summary: string
  if (hasArtifact) summary = summarizeArtifactComments(text, limit)
  else if (hasBlock) summary = summarizeBlockSubmission(text, limit)
  else if (hasInteraction) summary = summarizeInteractionSubmission(text, limit)
  else if (hasComponent) summary = summarizeComponentAction(limit)
  else summary = summarizeA2uiAction(text, limit)
  // Belt and braces: no branch may ever hand back an HTML document.
  if (!summary || containsRawHtmlDocument(summary)) summary = clip(OMITTED_DOCUMENT_SUMMARY, limit)
  return clip(summary, limit)
}
