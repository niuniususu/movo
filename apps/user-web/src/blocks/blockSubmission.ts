/**
 * Helpers for the `[块提交] {...}` machine-shaped user messages emitted by
 * standard MOVO blocks (ChatBlocks appends the submission context to the
 * follow-up prompt sent to the Agent).
 *
 * The message text is the agent-facing contract and is never rewritten here;
 * these pure helpers only turn it into a readable "submission receipt" card.
 * No Vue imports — safe to unit-test directly with Node.
 */
import type { BlockEnvelope } from './types'

export const BLOCK_SUBMISSION_MARKER = '[块提交]'
export const MAX_SUMMARY_VALUE_LENGTH = 300
const MAX_SUBTITLE_LENGTH = 120
const MAX_OBJECT_LENGTH = 160
const MAX_ROWS = 60
const MAX_CHIPS = 24

export interface BlockSubmissionPayload {
  prefix: string
  blockId: string
  actionKey: string
  values: Record<string, any>
  /** True when the JSON after the marker was incomplete / unreadable. */
  truncated?: boolean
}

export interface BlockSubmissionRow {
  label: string
  value: string
}

export interface BlockSubmissionSummary {
  heading: string
  subtitle: string
  templateName?: string
  chips: string[]
  rows: BlockSubmissionRow[]
}

/* ------------------------------------------------------------------ basics */

function isRecord(value: unknown): value is Record<string, any> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function asRecord(value: unknown): Record<string, any> {
  return isRecord(value) ? value : {}
}

function asArray(value: unknown): any[] {
  return Array.isArray(value) ? value : []
}

function textOf(value: unknown): string {
  if (typeof value === 'string') return value
  if (typeof value === 'number' && Number.isFinite(value)) return String(value)
  return ''
}

function hasOwn(record: Record<string, any>, key: string): boolean {
  return Object.prototype.hasOwnProperty.call(record, key)
}

/** Code-point-safe truncation; the result never exceeds `max` characters. */
function clipText(text: string, max: number): string {
  const chars = Array.from(text)
  if (chars.length <= max) return text
  if (max <= 1) return chars.slice(0, Math.max(0, max)).join('')
  return chars.slice(0, max - 1).join('') + '…'
}

function normalizeKey(value: unknown): string {
  return typeof value === 'string' ? value.trim().toLowerCase() : ''
}

/* ------------------------------------------------------------------ parsing */

/**
 * Remove any machine-marker residue from ordinary text (defensive: callers may
 * pass a prefix that still contains a marker or a raw payload fragment).
 */
function cleanPrefixText(raw: unknown): string {
  let text = typeof raw === 'string' ? raw : ''
  const markerIndex = text.indexOf(BLOCK_SUBMISSION_MARKER)
  if (markerIndex >= 0) text = text.slice(0, markerIndex)
  text = text.replace(/\[\s*块提交\s*\]?[\s\S]*$/, '')
  text = text.replace(/\{\s*"blockId"\s*:[\s\S]*$/, '')
  return text.trim()
}

/** Find the end (exclusive) of the balanced JSON object starting at `start`, or -1. */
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

function parseSubmissionJson(text: string, braceIndex: number): Record<string, any> | null {
  const rest = text.slice(braceIndex).trim()
  try {
    const parsed = JSON.parse(rest)
    if (isRecord(parsed)) return parsed
  } catch { /* fall through: maybe trailing prose after a complete object */ }
  const end = findJsonObjectEnd(text, braceIndex)
  if (end > braceIndex) {
    const candidate = text.slice(braceIndex, end)
    if (candidate.length < rest.length) {
      try {
        const parsed = JSON.parse(candidate)
        if (isRecord(parsed)) return parsed
      } catch { /* ignore */ }
    }
  }
  return null
}

/**
 * Parse a user message that carries a `[块提交]` machine context.
 * Returns null when the marker is absent (ordinary text).
 *
 * When the JSON is truncated/invalid a best-effort object is returned with
 * `truncated: true` and `values: {}` so the UI can still show a readable
 * summary instead of dropping back to a raw blue bubble.
 */
export function parseBlockSubmission(content: string): BlockSubmissionPayload | null {
  const text = typeof content === 'string' ? content : String(content ?? '')
  const markerIndex = text.indexOf(BLOCK_SUBMISSION_MARKER)
  if (markerIndex < 0) return null
  const prefix = cleanPrefixText(text.slice(0, markerIndex))
  const afterMarkerIndex = markerIndex + BLOCK_SUBMISSION_MARKER.length
  const afterMarker = text.slice(afterMarkerIndex)
  const braceOffset = afterMarker.indexOf('{')
  const braceIndex = braceOffset >= 0 ? afterMarkerIndex + braceOffset : -1

  const parsed = braceIndex >= 0 ? parseSubmissionJson(text, braceIndex) : null
  if (parsed && typeof parsed.blockId === 'string' && typeof parsed.actionKey === 'string') {
    return {
      prefix,
      blockId: parsed.blockId.trim(),
      actionKey: parsed.actionKey.trim(),
      values: isRecord(parsed.values) ? parsed.values : {},
    }
  }

  // Tolerant path: the payload was cut off or is malformed. Pull the ids we
  // can still trust (a quoted, complete value) and never expose the raw JSON.
  const raw = braceIndex >= 0 ? text.slice(braceIndex) : afterMarker
  const blockMatch = /"blockId"\s*:\s*"([A-Za-z0-9_-]{3,64})"/.exec(raw)
  const actionMatch = /"actionKey"\s*:\s*"([^"\\\r\n]{1,80})"/.exec(raw)
  return {
    prefix,
    blockId: blockMatch ? blockMatch[1] : '',
    actionKey: actionMatch ? actionMatch[1] : '',
    values: {},
    truncated: true,
  }
}

/* --------------------------------------------------------------- formatting */

function formatValueInner(raw: unknown, seen: WeakSet<object>, depth: number): string {
  if (raw === null || raw === undefined) return '—'
  if (typeof raw === 'string') {
    const lines = raw
      .replace(/\r\n?/g, '\n')
      .split('\n')
      .map((line) => line.trim())
      .filter((line) => line.length > 0)
    return lines.join(' / ').trim() || '—'
  }
  if (typeof raw === 'number') return Number.isFinite(raw) ? String(raw) : '—'
  if (typeof raw === 'boolean') return raw ? '是' : '否'
  if (typeof raw === 'bigint') return String(raw)
  if (typeof raw === 'function' || typeof raw === 'symbol') return '—'
  if (Array.isArray(raw)) {
    if (raw.length === 0) return '—'
    if (seen.has(raw)) return '…'
    seen.add(raw)
    const parts = raw.map((item) => formatValueInner(item, seen, depth + 1))
    seen.delete(raw)
    return parts.join('、') || '—'
  }
  if (typeof raw === 'object') {
    if (seen.has(raw as object) || depth > 6) return '…'
    seen.add(raw as object)
    let text = ''
    try {
      text = JSON.stringify(raw, (_key, value) => (typeof value === 'bigint' ? String(value) : value)) || ''
    } catch {
      text = ''
    }
    seen.delete(raw as object)
    if (!text) return '—'
    return clipText(text, MAX_OBJECT_LENGTH)
  }
  return '—'
}

/** Human-readable value text (≤ 300 chars, newlines folded to " / "). */
export function formatBlockSubmissionValue(raw: unknown): string {
  return clipText(formatValueInner(raw, new WeakSet<object>(), 0), MAX_SUMMARY_VALUE_LENGTH)
}

function formatValueForKey(raw: unknown, key?: string): string {
  if (typeof raw === 'string') {
    const lower = raw.trim().toLowerCase()
    if (key === 'decision') {
      if (lower === 'confirm' || lower === 'confirmed' || lower === 'approve' || lower === 'approved') return '确认'
      if (lower === 'cancel' || lower === 'cancelled') return '取消'
      if (lower === 'authorize') return '授权'
      if (lower === 'deny' || lower === 'denied' || lower === 'reject' || lower === 'rejected') return '拒绝'
    }
    if (key === 'rating') {
      if (lower === 'up' || lower === 'like' || lower === 'thumbs_up' || lower === 'positive') return '已点赞'
      if (lower === 'down' || lower === 'dislike' || lower === 'thumbs_down' || lower === 'negative') return '已点踩'
    }
  }
  return formatBlockSubmissionValue(raw)
}

function hasContent(raw: unknown): boolean {
  if (raw === null || raw === undefined) return false
  if (typeof raw === 'string') return raw.trim().length > 0
  if (Array.isArray(raw)) return raw.length > 0
  return true
}

interface NormalizedOption {
  value: any
  label: string
}

function normalizeOptions(raw: unknown): NormalizedOption[] {
  return asArray(raw)
    .map((opt) => {
      if (isRecord(opt)) {
        const value = opt.value !== undefined && opt.value !== null
          ? opt.value
          : (opt.label !== undefined ? opt.label : '')
        const label = textOf(opt.label).trim() || textOf(opt.value).trim() || textOf(opt.name).trim()
        return { value, label }
      }
      const label = textOf(opt).trim() || String(opt ?? '').trim()
      return { value: opt, label }
    })
    .filter((opt) => opt.label !== '')
}

function optionLabelFor(raw: unknown, options: NormalizedOption[]): string {
  if (raw === null || raw === undefined) return '—'
  const hit = options.find((opt) => String(opt.value) === String(raw))
  if (hit) return hit.label
  return formatBlockSubmissionValue(raw)
}

function formatChoiceSelection(raw: unknown, options: NormalizedOption[]): string {
  if (Array.isArray(raw)) {
    if (raw.length === 0) return '—'
    return clipText(raw.map((item) => optionLabelFor(item, options)).join('、'), MAX_SUMMARY_VALUE_LENGTH)
  }
  return clipText(optionLabelFor(raw, options), MAX_SUMMARY_VALUE_LENGTH)
}

/* ------------------------------------------------------------------ heading */

function resolveVerb(payload: BlockSubmissionPayload, block: BlockEnvelope | null): string {
  const action = normalizeKey(payload.actionKey)
  const type = normalizeKey(block?.type)
  const values = asRecord(payload.values)
  const decision = normalizeKey(values.decision)
  const rating = normalizeKey(values.rating)
  const eventAction = normalizeKey(values.action)

  if (action === 'cancel' || action === 'dismiss' || action === 'close' || decision === 'cancel' || decision === 'cancelled') {
    return '已取消'
  }
  if (action === 'deny' || action === 'reject' || decision === 'deny' || decision === 'denied' || decision === 'reject' || decision === 'rejected') {
    return '已拒绝'
  }
  if (type === 'feedback' || action === 'feedback' || action === 'rate' || action === 'rating') {
    if (rating === 'up' || rating === 'like' || rating === 'thumbs_up' || rating === 'positive') return '已点赞'
    if (rating === 'down' || rating === 'dislike' || rating === 'thumbs_down' || rating === 'negative') return '已点踩'
  }
  if (action === 'authorize' || decision === 'authorize') return '已授权'
  if (action === 'choose' || action === 'select' || action === 'pick' || eventAction === 'choose' || eventAction === 'select') {
    return '已选择'
  }
  if (action === 'revise' || action === 'modify' || action === 'edit' || eventAction === 'revise' || eventAction === 'modify') {
    return '已提交修改'
  }
  if (action === 'regenerate' || action === 'retry' || eventAction === 'regenerate' || eventAction === 'retry') {
    return '已重新生成'
  }
  if (action === 'publish' || eventAction === 'publish') return '已发布'
  if (
    action === 'confirm' || action === 'approve' || eventAction === 'confirm' || eventAction === 'approve' ||
    decision === 'confirm' || decision === 'confirmed' || decision === 'approve' || decision === 'approved'
  ) {
    return '已确认'
  }
  return '已提交'
}

function fallbackHeading(verb: string): string {
  if (verb === '已提交') return '已提交配置'
  if (verb === '已确认') return '已确认提交'
  if (verb === '已取消') return '已取消提交'
  if (verb === '已拒绝') return '已拒绝提交'
  if (verb === '未提交') return '未提交配置'
  return verb
}

/* -------------------------------------------------------------- block kinds */

interface FieldDef {
  name: string
  label: string
  type: string
  options: NormalizedOption[]
}

function normalizeFieldDefs(raw: unknown, prefix: string): FieldDef[] {
  return asArray(raw)
    .filter(isRecord)
    .map((field, index) => {
      const name = textOf(field.name).trim() || `${prefix}_${index + 1}`
      return {
        name,
        label: textOf(field.label).trim() || name,
        type: textOf(field.type).trim() || 'text',
        options: normalizeOptions(field.options),
      }
    })
}

function toChecked(raw: unknown): boolean {
  if (typeof raw === 'boolean') return raw
  if (typeof raw === 'number') return raw !== 0
  if (typeof raw === 'string') {
    const lower = raw.trim().toLowerCase()
    return lower !== '' && lower !== 'false' && lower !== '0' && lower !== 'off' && lower !== 'no'
  }
  if (Array.isArray(raw)) return raw.length > 0
  return Boolean(raw)
}

function formatFieldValue(raw: unknown, def: FieldDef | null): string {
  if (raw === null || raw === undefined) return '—'
  if (def && def.type === 'checkbox' && typeof raw === 'boolean') return raw ? '是' : '否'
  if (def && def.options.length > 0 && def.type !== 'file') {
    if (Array.isArray(raw)) {
      if (raw.length === 0) return '—'
      return clipText(raw.map((item) => optionLabelFor(item, def.options)).join('、'), MAX_SUMMARY_VALUE_LENGTH)
    }
    if (typeof raw !== 'object') return clipText(optionLabelFor(raw, def.options), MAX_SUMMARY_VALUE_LENGTH)
  }
  return formatBlockSubmissionValue(raw)
}

function mapFieldRows(submitted: Record<string, any>, defs: FieldDef[]): BlockSubmissionRow[] {
  const rows: BlockSubmissionRow[] = []
  const seen = new Set<string>()
  for (const def of defs) {
    if (!hasOwn(submitted, def.name)) continue
    seen.add(def.name)
    const text = formatFieldValue(submitted[def.name], def)
    // Empty optional fields are not configuration: show only values the user
    // actually submitted instead of a wall of "—" placeholders.
    if (!text || text === '—') continue
    rows.push({ label: def.label, value: text })
  }
  for (const [key, raw] of Object.entries(submitted)) {
    if (seen.has(key)) continue
    const text = formatBlockSubmissionValue(raw)
    if (!text || text === '—') continue
    rows.push({ label: key, value: text })
  }
  return rows
}

/* ------------------------------------------------- component / A2UI events */

/** Readable Chinese labels for the machine-shaped keys carried by block events. */
const SUBMISSION_KEY_LABELS: Record<string, string> = {
  componentId: '组件',
  action: '操作',
  data: '提交内容',
  surfaceId: '界面',
  sourceComponentId: '触发组件',
  timestamp: '提交时间',
  context: '上下文',
  userMessage: '补充说明',
  actionKey: '操作标识',
  blockId: '块标识',
  templateId: '模板',
  options: '输出规格',
  fields: '配置信息',
  ticketId: '单据编号',
  version: '版本',
  optionId: '方案',
  instruction: '修改要求',
  decision: '决定',
  reason: '原因',
  rating: '评价',
  selected: '已选择',
  userId: '用户',
  sessionId: '会话',
  runId: '运行编号',
  jobId: '任务编号',
  artifactId: '成果编号',
  fileId: '文件编号',
  url: '链接',
  feedback: '反馈',
}

const SUBMISSION_ACTION_LABELS: Record<string, string> = {
  confirm: '确认',
  approve: '通过',
  submit: '提交',
  choose: '选择方案',
  select: '选择',
  revise: '修改',
  modify: '调整',
  regenerate: '重新生成',
  retry: '重试',
  cancel: '取消',
  deny: '拒绝',
  reject: '拒绝',
  authorize: '授权',
  publish: '发布',
  feedback: '反馈',
  open_artifact: '打开成果',
  export_artifact: '导出成果',
  send_prompt: '发送指令',
  dismiss: '忽略',
}

export function submissionKeyLabel(key: unknown): string {
  const raw = textOf(key).trim()
  if (!raw) return ''
  return SUBMISSION_KEY_LABELS[raw] || raw
}

/** Known action keys get a readable verb; unknown component actions stay verbatim. */
export function submissionActionLabel(key: unknown): string {
  const raw = textOf(key).trim()
  if (!raw) return ''
  return SUBMISSION_ACTION_LABELS[raw.toLowerCase()] || raw
}

function formatEventTimestamp(raw: unknown): string {
  const value = typeof raw === 'number' ? raw : Date.parse(textOf(raw))
  if (!Number.isFinite(value) || value <= 0) return ''
  // Millisecond epoch from a2ui; seconds epoch is tolerated as well.
  const ms = typeof raw === 'number' && value < 1e12 ? value * 1000 : value
  const date = new Date(ms)
  if (Number.isNaN(date.getTime())) return ''
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
}

/**
 * `component` block event (`{componentId, action, data}`). Shows the component
 * title instead of its raw id and flattens `data` into labelled rows so the
 * receipt never prints an English JSON blob.
 */
function describeComponentEvent(values: Record<string, any>, block: BlockEnvelope | null): BlockSubmissionRow[] {
  const meta = asRecord(block?.meta)
  const blockPayload = asRecord(block?.payload)
  const rows: BlockSubmissionRow[] = []
  const componentId = textOf(values.componentId).trim() || textOf(blockPayload.componentId).trim()
  const componentTitle = textOf(meta.title).trim() || textOf(blockPayload.title).trim() || componentId
  if (componentTitle) rows.push({ label: '组件', value: componentTitle })
  const action = textOf(values.action).trim()
  if (action) rows.push({ label: '操作', value: submissionActionLabel(action) })
  const data = values.data
  if (isRecord(data)) {
    for (const [key, raw] of Object.entries(data)) {
      if (!hasContent(raw)) continue
      const text = formatValueForKey(raw, key)
      if (!text || text === '—') continue
      rows.push({ label: submissionKeyLabel(key), value: text })
    }
  } else if (hasContent(data)) {
    const text = formatBlockSubmissionValue(data)
    if (text && text !== '—') rows.push({ label: '提交内容', value: text })
  }
  for (const [key, raw] of Object.entries(values)) {
    if (key === 'componentId' || key === 'action' || key === 'data') continue
    if (!hasContent(raw)) continue
    const text = formatValueForKey(raw, key)
    if (!text || text === '—') continue
    rows.push({ label: submissionKeyLabel(key), value: text })
  }
  return rows
}

/**
 * `a2ui` button event (`{surfaceId, sourceComponentId, timestamp, context, userMessage?}`).
 * Timestamps are rendered as a local date time and context entries get readable labels.
 */
/** Resolve an A2UI surface from the persisted block payload (fails silently). */
function findA2uiSurface(block: BlockEnvelope | null, surfaceId: string): Record<string, any> {
  const surfaces = asArray(asRecord(block?.payload).surfaces).filter(isRecord)
  return surfaces.find((s) => textOf(s.surfaceId).trim() === surfaceId) || surfaces[0] || {}
}

/** Turn an A2UI component id into the text the user actually clicked (button label). */
function a2uiComponentLabel(block: BlockEnvelope | null, surfaceId: string, componentId: string): string {
  const components = asRecord(findA2uiSurface(block, surfaceId).components)
  let current = textOf(componentId).trim()
  const seen = new Set<string>()
  while (current && !seen.has(current) && seen.size < 8) {
    seen.add(current)
    const node = asRecord(components[current])
    if (!Object.keys(node).length) break
    const text = textOf(node.text).trim()
    if (text) return text
    current = textOf(node.child).trim() || textOf(asArray(node.children)[0]).trim()
  }
  return ''
}

/** A readable surface title: its Text component, falling back to the raw surface id. */
function a2uiSurfaceLabel(block: BlockEnvelope | null, surfaceId: string): string {
  const components = asRecord(findA2uiSurface(block, surfaceId).components)
  const titleText = textOf(asRecord(components.title).text).trim()
  if (titleText) return titleText
  for (const key of Object.keys(components)) {
    const text = textOf(asRecord(components[key]).text).trim()
    if (text) return text
  }
  return ''
}

function describeA2uiEvent(values: Record<string, any>, block: BlockEnvelope | null): BlockSubmissionRow[] {
  const rows: BlockSubmissionRow[] = []
  const blockPayload = asRecord(block?.payload)
  const surfaceId = textOf(values.surfaceId).trim()
  const componentId = textOf(values.sourceComponentId).trim()
  // Prefer the button's own label (what the user clicked) over its raw component id.
  const component = a2uiComponentLabel(block, surfaceId, componentId) || componentId
  if (component) rows.push({ label: '触发组件', value: component })
  const surface = a2uiSurfaceLabel(block, surfaceId) || surfaceId || textOf(blockPayload.title).trim()
  if (surface) rows.push({ label: '界面', value: surface })
  const timestamp = formatEventTimestamp(values.timestamp)
  if (timestamp) rows.push({ label: '提交时间', value: timestamp })
  const context = values.context
  if (isRecord(context)) {
    for (const [key, raw] of Object.entries(context)) {
      if (!hasContent(raw)) continue
      const text = formatValueForKey(raw, key)
      if (!text || text === '—') continue
      rows.push({ label: submissionKeyLabel(key), value: text })
    }
  } else if (hasContent(context)) {
    const text = formatValueForKey(context, 'context')
    if (text && text !== '—') rows.push({ label: '上下文', value: text })
  }
  const userMessage = textOf(values.userMessage).trim()
  if (userMessage) rows.push({ label: '补充说明', value: userMessage })
  for (const [key, raw] of Object.entries(values)) {
    if (['surfaceId', 'sourceComponentId', 'timestamp', 'context', 'userMessage'].includes(key)) continue
    if (!hasContent(raw)) continue
    const text = formatValueForKey(raw, key)
    if (!text || text === '—') continue
    rows.push({ label: submissionKeyLabel(key), value: text })
  }
  return rows
}

function describeGeneric(values: Record<string, any>, block: BlockEnvelope | null): BlockSubmissionRow[] {
  const rows: BlockSubmissionRow[] = []
  const payload = asRecord(block?.payload)
  for (const [key, raw] of Object.entries(values)) {
    if ((key === 'options' || key === 'fields' || key === 'values' || key === 'answers') && isRecord(raw)) {
      for (const [innerKey, innerRaw] of Object.entries(raw)) {
        rows.push({ label: innerKey, value: formatValueForKey(innerRaw, innerKey) })
      }
      continue
    }
    if (key === 'selected') {
      const options = normalizeOptions(payload.options)
      if (options.length > 0) {
        rows.push({ label: key, value: formatChoiceSelection(raw, options) })
      } else {
        rows.push({ label: key, value: formatBlockSubmissionValue(raw) })
      }
      continue
    }
    rows.push({ label: key, value: formatValueForKey(raw, key) })
  }
  return rows
}

function describeForm(values: Record<string, any>, block: BlockEnvelope | null): BlockSubmissionRow[] {
  const submitted = isRecord(values.values) ? values.values : null
  if (!submitted) return describeGeneric(values, block)
  const payload = asRecord(block?.payload)
  const defs = normalizeFieldDefs(payload.fields, 'field')
  return mapFieldRows(submitted, defs)
}

function isItineraryPlanSubmission(values: Record<string, any>, block: BlockEnvelope | null, blockType: string): boolean {
  if (blockType === 'itinerary-plan') return true
  // Block fetch failed (block=null): recognise the shape of a hand-edited confirm.
  if (block) return false
  return asArray(asRecord(values.plan).days).length > 0 && (hasOwn(values, 'trip') || hasOwn(values, 'decision'))
}


/**
 * itinerary-plan submission receipt. A hand-edited confirm carries the whole edited
 * plan + trip in `values`; the generic row formatter would print that as huge JSON
 * blobs, so show a compact overview (chips + one row per day) instead.
 */
function describeItineraryPlan(
  values: Record<string, any>,
  block: BlockEnvelope | null,
): { chips: string[]; rows: BlockSubmissionRow[] } {
  const payload = asRecord(block?.payload)
  const savedPlan = asRecord(values.plan)
  const savedTrip = asRecord(values.trip)
  const payloadPlan = asRecord(payload.plan)
  const payloadTrip = asRecord(payload.trip)
  const plan = Object.keys(savedPlan).length ? savedPlan : payloadPlan
  const trip = Object.keys(savedTrip).length
    ? savedTrip
    : (Object.keys(payloadTrip).length ? payloadTrip : asRecord(payloadPlan.trip))
  const days = asArray(plan.days).filter(isRecord)
  const itemCount = days.reduce((total, day) => total + asArray(day.items).filter(isRecord).length, 0)

  const chips: string[] = []
  if (Object.keys(savedPlan).length > 0 || Object.keys(savedTrip).length > 0) chips.push('已手动编辑行程')
  const pushChip = (label: string, raw: unknown): void => {
    const value = textOf(raw).trim()
    if (value) chips.push(`${label}：${value}`)
  }
  pushChip('目的地', trip.destination)
  if (days.length > 0) chips.push(itemCount > 0 ? `${days.length} 天 · ${itemCount} 项安排` : `${days.length} 天`)
  pushChip('预算', trip.budget)
  pushChip('节奏', trip.pace)
  pushChip('交通', trip.transport)
  const interests = asArray(trip.interests).map((item) => textOf(item).trim()).filter(Boolean)
  if (interests.length > 0) chips.push(`兴趣：${interests.slice(0, 6).join('、')}`)

  const rows: BlockSubmissionRow[] = []
  const title = textOf(plan.title).trim()
  if (title) rows.push({ label: '行程标题', value: title })
  const dateRange = textOf(trip.dateRange).trim()
  if (dateRange) rows.push({ label: '日期', value: dateRange })
  const feedback = textOf(values.feedback).trim()
  if (feedback) rows.push({ label: '修改意见', value: feedback })
  days.forEach((day, index) => {
    const parts = [textOf(day.date), textOf(day.city), textOf(day.theme)]
      .map((part) => part.trim())
      .filter(Boolean)
    const count = asArray(day.items).filter(isRecord).length
    if (parts.length === 0 && count === 0) return
    rows.push({
      label: `第 ${index + 1} 天`,
      value: parts.join(' · ') + (count > 0 ? `${parts.length ? ' · ' : ''}${count} 项安排` : ''),
    })
  })
  return { chips: chips.slice(0, MAX_CHIPS), rows: rows.slice(0, MAX_ROWS) }
}

function describeChoice(values: Record<string, any>, block: BlockEnvelope | null): BlockSubmissionRow[] {
  if (!hasOwn(values, 'selected')) return describeGeneric(values, block)
  const payload = asRecord(block?.payload)
  const options = normalizeOptions(payload.options)
  const rows: BlockSubmissionRow[] = [
    { label: '已选择', value: formatChoiceSelection(values.selected, options) },
  ]
  for (const [key, raw] of Object.entries(values)) {
    if (key === 'selected') continue
    rows.push({ label: key, value: formatValueForKey(raw, key) })
  }
  return rows
}

function describeConfirm(values: Record<string, any>, block: BlockEnvelope | null): BlockSubmissionRow[] {
  if (!hasOwn(values, 'decision') && !hasOwn(values, 'reason')) return describeGeneric(values, block)
  const rows: BlockSubmissionRow[] = []
  for (const [key, raw] of Object.entries(values)) {
    if (key === 'decision') continue
    if (key === 'reason') {
      if (hasContent(raw)) rows.push({ label: '原因', value: formatBlockSubmissionValue(raw) })
      continue
    }
    rows.push({ label: key, value: formatValueForKey(raw, key) })
  }
  return rows
}

function describeFeedback(values: Record<string, any>, block: BlockEnvelope | null): BlockSubmissionRow[] {
  if (!hasOwn(values, 'rating')) return describeGeneric(values, block)
  const rows: BlockSubmissionRow[] = []
  for (const [key, raw] of Object.entries(values)) {
    if (key === 'rating') continue
    if (key === 'reason') {
      if (hasContent(raw)) rows.push({ label: '原因', value: formatBlockSubmissionValue(raw) })
      continue
    }
    rows.push({ label: key, value: formatValueForKey(raw, key) })
  }
  return rows
}

function looksLikeDrawerValues(values: Record<string, any>): boolean {
  if (hasOwn(values, 'templateId') && (typeof values.templateId === 'string' || typeof values.templateId === 'number')) return true
  if (hasOwn(values, 'options') && isRecord(values.options)) return true
  if (hasOwn(values, 'fields') && isRecord(values.fields)) return true
  return false
}

function describeDrawer(
  values: Record<string, any>,
  block: BlockEnvelope | null,
): { templateName?: string; chips: string[]; rows: BlockSubmissionRow[] } {
  const payload = asRecord(block?.payload)
  const steps = asArray(payload.steps).filter(isRecord)
  const templateStep = steps.find((step) => textOf(step.kind).trim() === 'template-gallery') || {}
  const formStep = steps.find((step) => textOf(step.kind).trim() === 'form') || {}

  const templateItems = asArray(templateStep.items).length > 0 ? asArray(templateStep.items) : asArray(payload.items)
  const optionFieldsRaw = asArray(templateStep.optionFields).length > 0
    ? asArray(templateStep.optionFields)
    : asArray(payload.optionFields)
  const fieldDefsRaw = asArray(formStep.fields).length > 0 ? asArray(formStep.fields) : asArray(payload.fields)

  const optionDefs = normalizeFieldDefs(optionFieldsRaw, 'option')
  const fieldDefs = normalizeFieldDefs(fieldDefsRaw, 'field')

  const templateId = textOf(values.templateId).trim()
  let templateName: string | undefined
  if (templateId) {
    const hit = templateItems.filter(isRecord).find((item) => textOf(item.id).trim() === templateId)
    if (hit) {
      const name = textOf(hit.name).trim() || textOf(hit.title).trim()
      if (name) templateName = name
    }
  }

  const chips: string[] = []
  if (templateId) chips.push(`模板：${templateName || templateId}`)

  const options = asRecord(values.options)
  const seenOptions = new Set<string>()
  for (const def of optionDefs) {
    if (!hasOwn(options, def.name)) continue
    seenOptions.add(def.name)
    const raw = options[def.name]
    if (typeof raw === 'boolean') {
      chips.push(`${def.label}：${raw ? '是' : '否'}`)
      continue
    }
    if (Array.isArray(raw)) {
      if (raw.length === 0) continue
      chips.push(clipText(raw.map((item) => optionLabelFor(item, def.options)).join('、'), MAX_SUMMARY_VALUE_LENGTH))
      continue
    }
    const text = formatFieldValue(raw, def)
    if (!text || text === '—') continue
    // With field metadata, the option's own label is already self-describing
    // ("竖版 3:4", "高清 2K", "2 张"); without it, keep the raw key: value.
    chips.push(def.options.length > 0 ? text : `${def.label}：${text}`)
  }
  for (const [key, raw] of Object.entries(options)) {
    if (seenOptions.has(key)) continue
    const text = formatBlockSubmissionValue(raw)
    if (!text || text === '—') continue
    chips.push(`${key}：${text}`)
  }

  const fields = asRecord(values.fields)
  const rows = mapFieldRows(fields, fieldDefs)

  return {
    ...(templateName !== undefined ? { templateName } : {}),
    chips: chips.slice(0, MAX_CHIPS),
    rows,
  }
}

/* ---------------------------------------------------------------- main entry */

export interface BlockSubmissionSummaryOptions {
  /** Override the heading verb (for example '未提交' after a chat edit reset the block to pending). */
  verb?: string
  /** Override the subtitle line. */
  subtitle?: string
}

/**
 * Build the display summary for a `[块提交]` payload.
 * All labels / template names come from the block envelope when available;
 * with no envelope (404 / deleted / no permission) readable key → value rows
 * are still produced from the payload itself. Never throws, never emits raw
 * payload JSON as a single blob.
 */
export function describeBlockSubmission(
  payload: BlockSubmissionPayload | null | undefined,
  block: BlockEnvelope | null | undefined,
  options?: BlockSubmissionSummaryOptions,
): BlockSubmissionSummary {
  const safePayload: BlockSubmissionPayload = isRecord(payload)
    ? {
        prefix: typeof payload.prefix === 'string' ? payload.prefix : '',
        blockId: typeof payload.blockId === 'string' ? payload.blockId : '',
        actionKey: typeof payload.actionKey === 'string' ? payload.actionKey : '',
        values: asRecord(payload.values),
        ...(payload.truncated ? { truncated: true } : {}),
      }
    : { prefix: '', blockId: '', actionKey: '', values: {} }
  const safeBlock: BlockEnvelope | null = isRecord(block) ? block : null
  const values = safePayload.values
  const blockType = normalizeKey(safeBlock?.type)

  const verb = (options && textOf(options.verb).trim()) || resolveVerb(safePayload, safeBlock)
  const title = textOf(safeBlock?.meta?.title).trim() || textOf(asRecord(safeBlock?.payload).title).trim()
  const heading = title ? `${title} · ${verb}` : fallbackHeading(verb)

  const prefix = clipText(cleanPrefixText(safePayload.prefix).replace(/\s+/g, ' ').trim(), MAX_SUBTITLE_LENGTH)
  const metaSubtitle = clipText(cleanPrefixText(textOf(safeBlock?.meta?.subtitle)).replace(/\s+/g, ' ').trim(), MAX_SUBTITLE_LENGTH)
  const subtitle = (options && textOf(options.subtitle).trim()) || prefix || metaSubtitle

  let templateName: string | undefined
  let chips: string[] = []
  let rows: BlockSubmissionRow[] = []

  const drawerValues = looksLikeDrawerValues(values)
  if (safeBlock && drawerValues) {
    const drawer = describeDrawer(values, safeBlock)
    templateName = drawer.templateName
    chips = drawer.chips
    rows = drawer.rows
  } else if (blockType === 'component' || (!safeBlock && textOf(values.componentId).trim() !== '' && typeof values.action === 'string')) {
    rows = describeComponentEvent(values, safeBlock)
  } else if (blockType === 'a2ui' || (!safeBlock && textOf(values.surfaceId).trim() !== '' && textOf(values.sourceComponentId).trim() !== '')) {
    rows = describeA2uiEvent(values, safeBlock)
  } else if (blockType === 'form') {
    rows = describeForm(values, safeBlock)
  } else if (blockType === 'choice') {
    rows = describeChoice(values, safeBlock)
  } else if (blockType === 'confirm') {
    rows = describeConfirm(values, safeBlock)
  } else if (blockType === 'feedback') {
    rows = describeFeedback(values, safeBlock)
  } else if (isItineraryPlanSubmission(values, safeBlock, blockType)) {
    const itinerary = describeItineraryPlan(values, safeBlock)
    chips = itinerary.chips
    rows = itinerary.rows
  } else {
    rows = describeGeneric(values, safeBlock)
  }

  rows = rows.slice(0, MAX_ROWS).map((row) => ({
    label: clipText(String(row.label || '—'), 80),
    value: clipText(String(row.value || '—'), MAX_SUMMARY_VALUE_LENGTH),
  }))

  return {
    heading,
    subtitle,
    ...(templateName !== undefined ? { templateName } : {}),
    chips,
    rows,
  }
}

/**
 * Rebuild the effective submission-like values from a block's CURRENT payload.
 * Used when a conversational edit reset a block to pending (未提交): the
 * receipt card should show the updated configuration and its unsubmitted state
 * instead of the stale values of the original [块提交] message.
 */
export function currentBlockValues(block: BlockEnvelope | null | undefined): Record<string, any> {
  const safeBlock = isRecord(block) ? block : null
  if (!safeBlock) return {}
  const payload = asRecord(safeBlock.payload)
  const type = normalizeKey(safeBlock.type)
  if (type === 'config-drawer') {
    const steps = asArray(payload.steps).filter(isRecord)
    const templateStep = steps.find((step) => textOf(step.kind).trim() === 'template-gallery') || {}
    const formStep = steps.find((step) => textOf(step.kind).trim() === 'form') || {}
    const items = asArray(templateStep.items).length > 0 ? asArray(templateStep.items) : asArray(payload.items)
    const chosen = items.filter(isRecord).find((item) => item.recommended === true) || items.filter(isRecord)[0]
    const values: Record<string, any> = {
      templateId: chosen ? textOf(chosen.id).trim() : '',
      options: {},
      fields: {},
    }
    const optionFieldsRaw = asArray(templateStep.optionFields).length > 0
      ? asArray(templateStep.optionFields)
      : asArray(payload.optionFields)
    for (const raw of optionFieldsRaw) {
      if (!isRecord(raw)) continue
      const name = textOf(raw.name).trim()
      if (!name) continue
      values.options[name] = raw.value !== undefined && raw.value !== null
        ? raw.value
        : (raw.initial !== undefined && raw.initial !== null ? raw.initial : '')
    }
    const fieldDefsRaw = asArray(formStep.fields).length > 0 ? asArray(formStep.fields) : asArray(payload.fields)
    for (const raw of fieldDefsRaw) {
      if (!isRecord(raw)) continue
      const name = textOf(raw.name).trim()
      if (!name) continue
      values.fields[name] = raw.value !== undefined && raw.value !== null
        ? raw.value
        : (raw.default !== undefined && raw.default !== null ? raw.default : '')
    }
    if (!Object.keys(values.fields).length && isRecord(payload.fields)) values.fields = { ...payload.fields }
    return values
  }
  if (type === 'itinerary-plan') {
    const values: Record<string, any> = {}
    if (isRecord(payload.plan)) values.plan = payload.plan
    if (isRecord(payload.trip)) values.trip = payload.trip
    return values
  }
  // Generic forms: the payload's field list or dict carries the current values.
  const fields = payload.fields
  if (Array.isArray(fields)) {
    const out: Record<string, any> = {}
    for (const raw of fields) {
      if (!isRecord(raw)) continue
      const name = textOf(raw.name).trim()
      if (!name) continue
      out[name] = raw.value !== undefined && raw.value !== null
        ? raw.value
        : (raw.default !== undefined && raw.default !== null ? raw.default : '')
    }
    if (Object.keys(out).length) return out
  } else if (isRecord(fields)) {
    return { ...fields }
  }
  return {}
}
