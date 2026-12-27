/**
 * A/D 族块组件共用的小工具（纯函数、无副作用）。
 * 仅被同目录的 TextBlocks / DataBlocks / ListBlocks / MediaBlocks / ArtifactBlocks 引用。
 */
import type { BlockAction, BlockEnvelope } from '../../blocks/types'

export type AnyRecord = Record<string, any>
export type ToneKey = 'neutral' | 'info' | 'positive' | 'warning' | 'critical'
export type CellAlign = 'left' | 'center' | 'right'
export type RiskKey = 'high' | 'medium' | 'low' | 'unknown'

export function asRecord(value: unknown): AnyRecord {
  return value !== null && typeof value === 'object' && !Array.isArray(value) ? (value as AnyRecord) : {}
}

export function asArray<T = any>(value: unknown): T[] {
  return Array.isArray(value) ? (value as T[]) : []
}

export function asText(value: unknown): string {
  if (typeof value === 'string') return value
  if (typeof value === 'number') return Number.isFinite(value) ? String(value) : ''
  if (typeof value === 'boolean') return String(value)
  return ''
}

function safeJson(value: unknown): string {
  try {
    const text = JSON.stringify(value)
    return typeof text === 'string' && text !== '' ? text : '—'
  } catch {
    return '—'
  }
}

/** 表格/指标单元格的展示文本：对象与数组转字符串，空值显示破折号。 */
export function displayCell(value: unknown): string {
  if (value === null || value === undefined) return '—'
  if (typeof value === 'string') return value === '' ? '—' : value
  if (typeof value === 'number') return Number.isFinite(value) ? String(value) : '—'
  if (typeof value === 'boolean') return String(value)
  if (typeof value === 'bigint') return String(value)
  if (Array.isArray(value)) {
    if (value.length === 0) return '—'
    const primitive = value.every((item) => item === null || item === undefined || typeof item !== 'object')
    if (primitive) {
      const joined = value.map((item) => (item === null || item === undefined ? '' : String(item))).join('、')
      return joined === '' ? '—' : joined
    }
    return safeJson(value)
  }
  if (typeof value === 'object') return safeJson(value)
  return String(value)
}

export function isHttpUrl(value: unknown): boolean {
  if (typeof value !== 'string') return false
  const text = value.trim()
  if (!text) return false
  try {
    const parsed = new URL(text)
    return parsed.protocol === 'http:' || parsed.protocol === 'https:'
  } catch {
    return false
  }
}

export function trimZeros(text: string): string {
  return text.indexOf('.') >= 0 ? text.replace(/\.?0+$/, '') : text
}

export function formatBytes(value: unknown): string {
  let bytes: number
  if (typeof value === 'number') bytes = value
  else if (typeof value === 'string' && value.trim() !== '' && Number.isFinite(Number(value))) bytes = Number(value)
  else return ''
  if (!Number.isFinite(bytes) || bytes < 0) return ''
  if (bytes < 1024) return Math.round(bytes) + ' B'
  const units = ['KB', 'MB', 'GB', 'TB']
  let size = bytes / 1024
  let index = 0
  while (size >= 1024 && index < units.length - 1) {
    size = size / 1024
    index += 1
  }
  const digits = size >= 100 ? 0 : size >= 10 ? 1 : 2
  return trimZeros(size.toFixed(digits)) + ' ' + units[index]
}

/** 图表数值：非数字（含 NaN / Infinity / 布尔 / 空）一律按 0。 */
export function toFiniteNumber(value: unknown): number {
  if (typeof value === 'number') return Number.isFinite(value) ? value : 0
  if (typeof value === 'string' && value.trim() !== '') {
    const parsed = Number(value)
    return Number.isFinite(parsed) ? parsed : 0
  }
  return 0
}

export function toVersionNumber(value: unknown): number | undefined {
  if (typeof value === 'number' && Number.isFinite(value)) return value
  if (typeof value === 'string' && value.trim() !== '' && Number.isFinite(Number(value))) return Number(value)
  return undefined
}

/** 版本展示：数字/字符串统一带 v 前缀（已有 v 前缀则保留）。 */
export function versionLabel(value: unknown): string {
  const text = asText(value).trim()
  if (!text || text === '—') return '—'
  return /^v\d/i.test(text) ? text : 'v' + text
}

export function isNumericLike(value: unknown): boolean {
  if (typeof value === 'number') return Number.isFinite(value)
  if (typeof value === 'string') {
    const text = value.trim().replace(/,/g, '')
    return text !== '' && Number.isFinite(Number(text))
  }
  return false
}

export function normalizeAlign(value: unknown): CellAlign | '' {
  const text = typeof value === 'string' ? value.trim().toLowerCase() : ''
  if (text === 'right' || text === 'end' || text === '右') return 'right'
  if (text === 'center' || text === 'middle' || text === 'centre' || text === '中') return 'center'
  if (text === 'left' || text === 'start' || text === '左') return 'left'
  return ''
}

export function normalizeTone(value: unknown): ToneKey {
  const text = typeof value === 'string' ? value.trim().toLowerCase() : ''
  if (['positive', 'success', 'done', 'good', 'ok', 'green', '完成', '成功'].indexOf(text) >= 0) return 'positive'
  if (['warning', 'warn', 'attention', 'caution', '注意', '警告'].indexOf(text) >= 0) return 'warning'
  if (['critical', 'danger', 'error', 'failed', 'failure', 'risk', 'negative', 'red', '风险', '危险'].indexOf(text) >= 0) return 'critical'
  if (['info', 'primary', 'blue', 'running', '信息'].indexOf(text) >= 0) return 'info'
  return 'neutral'
}

export function normalizeRiskLevel(value: unknown): RiskKey {
  const text = typeof value === 'string' ? value.trim().toLowerCase() : ''
  if (['high', 'h', 'critical', 'severe', 'major', 'blocker', '高', '高风险', '严重', '重大'].indexOf(text) >= 0) return 'high'
  if (['medium', 'med', 'm', 'moderate', 'warning', 'mid', '中', '中等', '中风险'].indexOf(text) >= 0) return 'medium'
  if (['low', 'l', 'minor', 'info', '低', '低风险', '轻微'].indexOf(text) >= 0) return 'low'
  return 'unknown'
}

export function riskLabel(level: RiskKey): string {
  if (level === 'high') return '高风险'
  if (level === 'medium') return '中风险'
  if (level === 'low') return '低风险'
  return '未分级'
}

export function roundFloat(value: number): number {
  if (!Number.isFinite(value)) return 0
  return Number(value.toPrecision(12))
}

export function formatNumber(value: number, maxFractionDigits = 2): string {
  if (!Number.isFinite(value)) return '0'
  const digits = maxFractionDigits < 0 ? 0 : maxFractionDigits
  const factor = Math.pow(10, digits)
  let rounded = Math.round(value * factor) / factor
  if (Object.is(rounded, -0)) rounded = 0
  const parts = String(rounded).split('.')
  const integerPart = parts[0]
  const negative = integerPart.charAt(0) === '-'
  const rawDigits = negative ? integerPart.slice(1) : integerPart
  const grouped = rawDigits.replace(/\B(?=(\d{3})+(?!\d))/g, ',')
  return (negative ? '-' : '') + grouped + (parts.length > 1 ? '.' + parts[1] : '')
}

export function formatChartValue(value: number): string {
  if (!Number.isFinite(value)) return '0'
  const abs = Math.abs(value)
  if (abs >= 100000000) return trimZeros((value / 100000000).toFixed(2)) + '亿'
  if (abs >= 1000000) return trimZeros((value / 10000).toFixed(1)) + '万'
  return formatNumber(value)
}

export function formatPercent(value: number): string {
  if (!Number.isFinite(value)) return '0%'
  return trimZeros(value.toFixed(1)) + '%'
}

export function truncateLabel(value: unknown, maxChars: number): string {
  const text = asText(value)
  const limit = Math.max(1, Math.floor(maxChars))
  if (text.length <= limit) return text
  return text.slice(0, Math.max(1, limit - 1)) + '…'
}

export interface ChartScale {
  min: number
  max: number
  ticks: number[]
}

/** 给柱状/折线图生成“好看”的坐标刻度；全零时兜底为 0..1，负数也能落进坐标轴。 */
export function niceScale(rawMin: number, rawMax: number, tickTarget = 4): ChartScale {
  let min = Number.isFinite(rawMin) ? rawMin : 0
  let max = Number.isFinite(rawMax) ? rawMax : 0
  if (min > 0) min = 0
  if (max < 0) max = 0
  if (min === 0 && max === 0) max = 1
  const target = tickTarget > 0 ? tickTarget : 4
  const rough = (max - min) / target
  const magnitude = Math.pow(10, Math.floor(Math.log10(rough > 0 ? rough : 1)))
  const normalized = rough / magnitude
  let factor = 10
  if (normalized <= 1) factor = 1
  else if (normalized <= 2) factor = 2
  else if (normalized <= 5) factor = 5
  const step = factor * magnitude
  const niceMin = Math.floor(min / step + 1e-9) * step
  const niceMax = Math.ceil(max / step - 1e-9) * step
  const ticks: number[] = []
  const count = Math.round((niceMax - niceMin) / step)
  for (let i = 0; i <= count && ticks.length < 12; i++) ticks.push(roundFloat(niceMin + step * i))
  if (ticks.length === 1) ticks.push(roundFloat(ticks[0] + step))
  if (!ticks.length) ticks.push(0, 1)
  const safeMin = ticks[0]
  const last = ticks[ticks.length - 1]
  const safeMax = last === safeMin ? roundFloat(safeMin + step) : last
  return { min: safeMin, max: safeMax, ticks }
}

export function splitParagraphs(value: unknown): string[] {
  const text = asText(value).replace(/\r\n?/g, '\n').trim()
  if (!text) return []
  return text.split(/\n\s*\n/).map((part) => part.trim()).filter((part) => part !== '')
}

export interface MdSegment {
  type: 'text' | 'bold' | 'code'
  text: string
}

export interface MdListItem {
  marker: string
  segments: MdSegment[]
}

export interface MdBlock {
  kind: 'heading' | 'paragraph' | 'list'
  level?: number
  ordered?: boolean
  segments?: MdSegment[]
  items?: MdListItem[]
}

const INLINE_MD = /(\*\*[^*\n]+\*\*|\x60[^\x60\n]+\x60)/g

/** 行内小解析：**粗体** 与 反引号 code；其余一律作为文本节点输出。 */
export function parseInlineMarkdown(value: unknown): MdSegment[] {
  const source = asText(value)
  const segments: MdSegment[] = []
  let last = 0
  INLINE_MD.lastIndex = 0
  let match: RegExpExecArray | null = INLINE_MD.exec(source)
  while (match) {
    if (match.index > last) segments.push({ type: 'text', text: source.slice(last, match.index) })
    const token = match[0]
    if (token.slice(0, 2) === '**') segments.push({ type: 'bold', text: token.slice(2, -2) })
    else segments.push({ type: 'code', text: token.slice(1, -1) })
    last = match.index + token.length
    match = INLINE_MD.exec(source)
  }
  if (last < source.length) segments.push({ type: 'text', text: source.slice(last) })
  if (!segments.length) segments.push({ type: 'text', text: source })
  return segments
}

/** 极简 Markdown 分块：标题、列表、段落（空行分段）。绝不产出 HTML。 */
export function parseMarkdown(value: unknown): MdBlock[] {
  const text = asText(value).replace(/\r\n?/g, '\n')
  if (!text.trim()) return []
  const blocks: MdBlock[] = []
  let paragraph: string[] = []
  let list: MdBlock | null = null

  const flushParagraph = () => {
    if (paragraph.length) {
      blocks.push({ kind: 'paragraph', segments: parseInlineMarkdown(paragraph.join('\n')) })
      paragraph = []
    }
  }
  const flushList = () => {
    if (list && list.items && list.items.length) blocks.push(list)
    list = null
  }

  for (const rawLine of text.split('\n')) {
    const line = rawLine.replace(/\s+$/, '')
    if (!line.trim()) {
      flushParagraph()
      flushList()
      continue
    }
    const heading = /^(#{1,6})\s+(.*)$/.exec(line)
    if (heading) {
      flushParagraph()
      flushList()
      blocks.push({ kind: 'heading', level: heading[1].length, segments: parseInlineMarkdown(heading[2]) })
      continue
    }
    const unordered = /^\s*([-*+])\s+(.*)$/.exec(line)
    const ordered = /^\s*(\d+[.)])\s+(.*)$/.exec(line)
    if (unordered || ordered) {
      flushParagraph()
      const isOrdered = !!ordered
      if (!list || list.ordered !== isOrdered) {
        flushList()
        list = { kind: 'list', ordered: isOrdered, items: [] }
      }
      const matched = (ordered || unordered) as RegExpExecArray
      if (!list.items) list.items = []
      list.items.push({ marker: isOrdered ? matched[1] : '•', segments: parseInlineMarkdown(matched[2]) })
      continue
    }
    flushList()
    paragraph.push(line)
  }
  flushParagraph()
  flushList()
  return blocks
}

export interface DiffLine {
  type: 'same' | 'removed' | 'added'
  text: string
}

/** 逐行 LCS 比对；输入应已截断到合理行数（如各 400 行）。 */
export function diffLines(beforeLines: string[], afterLines: string[]): DiffLine[] {
  const n = beforeLines.length
  const m = afterLines.length
  const table: Uint16Array[] = []
  for (let i = 0; i <= n; i++) table.push(new Uint16Array(m + 1))
  for (let i = n - 1; i >= 0; i--) {
    for (let j = m - 1; j >= 0; j--) {
      if (beforeLines[i] === afterLines[j]) table[i][j] = table[i + 1][j + 1] + 1
      else table[i][j] = Math.max(table[i + 1][j], table[i][j + 1])
    }
  }
  const out: DiffLine[] = []
  let i = 0
  let j = 0
  while (i < n && j < m) {
    if (beforeLines[i] === afterLines[j]) {
      out.push({ type: 'same', text: beforeLines[i] })
      i += 1
      j += 1
    } else if (table[i + 1][j] >= table[i][j + 1]) {
      out.push({ type: 'removed', text: beforeLines[i] })
      i += 1
    } else {
      out.push({ type: 'added', text: afterLines[j] })
      j += 1
    }
  }
  while (i < n) {
    out.push({ type: 'removed', text: beforeLines[i] })
    i += 1
  }
  while (j < m) {
    out.push({ type: 'added', text: afterLines[j] })
    j += 1
  }
  return out
}

const ACTION_FALLBACK_LABELS: Record<string, string> = {
  send_prompt: '发送',
  open_artifact: '打开文档',
  open_url: '打开链接',
  open_panel: '打开',
  copy: '复制',
  export_artifact: '导出',
  dismiss: '忽略',
}

export function isBlockAction(value: unknown): value is BlockAction {
  const rec = asRecord(value)
  return typeof rec.key === 'string' && rec.key !== '' && typeof rec.kind === 'string' && rec.kind !== ''
}

/** 过滤掉形状不合法的动作，并补上缺省 label，保证模板不会渲染空按钮。 */
export function normalizeActions(block: BlockEnvelope | null | undefined): BlockAction[] {
  return asArray(block && block.actions)
    .filter(isBlockAction)
    .map((raw) => {
      const action = raw as BlockAction
      return {
        ...action,
        key: asText(action.key) || 'action',
        label: asText(action.label) || ACTION_FALLBACK_LABELS[asText(action.kind)] || '操作',
      } as BlockAction
    })
}

export function actionButtonClass(action: BlockAction): string {
  if (action.style === 'primary') return 'blk-btn blk-btn--primary'
  if (action.style === 'danger') return 'blk-btn blk-btn--danger'
  return 'blk-btn'
}

export function actionByKind(actions: BlockAction[], kind: string): BlockAction | undefined {
  for (const action of actions) {
    if (action.kind === kind) return action
  }
  return undefined
}

/** 去掉和默认动作同 key 同 kind 的 AI 动作，避免 footer 重复渲染。 */
export function excludeActions(actions: BlockAction[], defaults: BlockAction[]): BlockAction[] {
  return actions.filter((action) => !defaults.some((item) => item.key === action.key && item.kind === action.kind))
}
