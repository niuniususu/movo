/**
 * A2UI data-binding resolution for the user-web renderer.
 *
 * Mirrors the plugin's `lib/shared/binding.js`: dynamic values are literals,
 * data bindings (`{ path }` / `{ "@path": ... }`, JSON Pointer) or function
 * calls (`{ call, args }` / `{ "@call": ... }`) against a closed function
 * table. Nothing is evaluated as code; unknown functions resolve to undefined.
 */
export interface ResolveContext {
  dataModel: unknown
  /** Current template item (inside a `{ componentId, path }` children template). */
  item?: unknown
  index?: number
  locale?: string
  now?: number
}

export interface FnEnv {
  locale: string
  index?: number
  now?: number
  evaluate?: (value: unknown) => unknown
}

type FnImpl = (args: Record<string, unknown>, env: FnEnv) => unknown

const MAX_DEPTH = 24

export function isPlainObject(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

export function isDataBinding(value: unknown): value is Record<string, unknown> {
  return isPlainObject(value) && (typeof value['@path'] === 'string' || typeof value.path === 'string')
}

export function isFunctionCall(value: unknown): value is Record<string, unknown> {
  return isPlainObject(value) && (typeof value['@call'] === 'string' || typeof value.call === 'string')
}

const ARRAY_INDEX = /^(0|[1-9][0-9]*)$/

function pointerSegments(pointer: string): string[] {
  return pointer.split('/').slice(1).map((segment) => segment.replace(/~1/g, '/').replace(/~0/g, '~'))
}

export function pointerGet(root: unknown, pointer: string): { found: boolean; value: unknown } {
  if (typeof pointer !== 'string' || !pointer.startsWith('/')) return { found: false, value: undefined }
  let cursor: unknown = root
  for (const segment of pointerSegments(pointer)) {
    if (Array.isArray(cursor)) {
      if (!ARRAY_INDEX.test(segment)) return { found: false, value: undefined }
      const index = Number(segment)
      if (index >= cursor.length) return { found: false, value: undefined }
      cursor = cursor[index]
      continue
    }
    if (!isPlainObject(cursor) || !Object.prototype.hasOwnProperty.call(cursor, segment)) {
      return { found: false, value: undefined }
    }
    cursor = cursor[segment]
  }
  return { found: true, value: cursor }
}

export function cloneJson<T>(value: T): T {
  if (Array.isArray(value)) return value.map((entry) => cloneJson(entry)) as unknown as T
  if (isPlainObject(value)) {
    const out: Record<string, unknown> = {}
    for (const [key, entry] of Object.entries(value)) out[key] = cloneJson(entry)
    return out as T
  }
  return value
}

/** Copy-on-write JSON Pointer write. `null` deletes the addressed key. */
export function pointerSet(root: unknown, pointer: string, value: unknown): unknown {
  if (typeof pointer !== 'string' || !pointer.startsWith('/')) return root
  const segments = pointerSegments(pointer)
  const clone = cloneJson(root)
  let cursor: any = clone
  for (let i = 0; i < segments.length - 1; i++) {
    const segment = segments[i]
    if (Array.isArray(cursor)) {
      if (!ARRAY_INDEX.test(segment) || Number(segment) >= cursor.length) return root
      if (cursor[Number(segment)] === null || typeof cursor[Number(segment)] !== 'object') cursor[Number(segment)] = {}
      cursor = cursor[Number(segment)]
    } else if (isPlainObject(cursor)) {
      if (cursor[segment] === null || typeof cursor[segment] !== 'object') cursor[segment] = {}
      cursor = cursor[segment]
    } else {
      return root
    }
  }
  const last = segments[segments.length - 1]
  if (Array.isArray(cursor)) {
    if (!ARRAY_INDEX.test(last) || Number(last) >= cursor.length) return root
    if (value === null) cursor.splice(Number(last), 1)
    else cursor[Number(last)] = cloneJson(value)
  } else if (isPlainObject(cursor)) {
    if (value === null) delete cursor[last]
    else cursor[last] = cloneJson(value)
  }
  return clone
}

/** Resolve a `{ path }` / `{ "@path": ... }` binding, honouring relative paths inside a template item. */
export function resolveBinding(pointer: string, context: ResolveContext): unknown {
  if (pointer === '' || pointer === '/') return context.dataModel
  if (pointer.startsWith('/')) {
    const result = pointerGet(context.dataModel, pointer)
    return result.found ? result.value : undefined
  }
  const relative = pointerGet(context.item, `/${pointer}`)
  if (relative.found) return relative.value
  const absolute = pointerGet(context.dataModel, `/${pointer}`)
  return absolute.found ? absolute.value : undefined
}

function resolveArgs(args: unknown, context: ResolveContext, depth: number): Record<string, unknown> {
  if (!isPlainObject(args)) return {}
  const out: Record<string, unknown> = {}
  for (const [key, value] of Object.entries(args)) out[key] = resolveValue(value, context, depth + 1)
  return out
}

/** Resolve any dynamic value: literal, data binding, or function call. */
export function resolveValue(value: unknown, context: ResolveContext, depth = 0): unknown {
  if (depth > MAX_DEPTH) return undefined
  if (value === null || value === undefined) return value
  if (Array.isArray(value)) return value.map((entry) => resolveValue(entry, context, depth + 1))
  if (typeof value !== 'object') return value
  if (isDataBinding(value)) {
    const pointer = value['@path'] ?? value.path
    return typeof pointer === 'string' ? resolveBinding(pointer, context) : undefined
  }
  if (isFunctionCall(value)) {
    const name = value['@call'] ?? value.call
    if (typeof name !== 'string') return undefined
    const implementation = FUNCTIONS[name]
    if (implementation === undefined) return undefined
    const args = resolveArgs(value.args, context, depth)
    const env: FnEnv = {
      locale: context.locale || 'zh-CN',
      index: context.index,
      now: context.now,
      evaluate: (entry: unknown) => resolveValue(entry, context, depth + 1),
    }
    try {
      return implementation(args, env)
    } catch {
      return undefined
    }
  }
  return value
}

/** Resolve to display text; never returns undefined. */
export function resolveString(value: unknown, context: ResolveContext): string {
  const resolved = resolveValue(value, context)
  if (resolved === undefined || resolved === null) return ''
  if (typeof resolved === 'string') return resolved
  if (typeof resolved === 'number') return Number.isFinite(resolved) ? String(resolved) : ''
  if (typeof resolved === 'boolean') return resolved ? 'true' : 'false'
  if (typeof resolved === 'object' && resolved !== null && '__a2uiOpenUrl' in resolved) return ''
  try {
    return JSON.stringify(resolved) ?? ''
  } catch {
    return ''
  }
}

/** Resolve to a finite number, or undefined. */
export function resolveNumber(value: unknown, context: ResolveContext): number | undefined {
  const resolved = resolveValue(value, context)
  if (typeof resolved === 'number' && Number.isFinite(resolved)) return resolved
  if (typeof resolved === 'string' && resolved.trim() !== '') {
    const parsed = Number(resolved)
    return Number.isFinite(parsed) ? parsed : undefined
  }
  return undefined
}

/** Resolve a boolean; a validation result object is coerced through its `valid` flag. */
export function resolveBoolean(value: unknown, context: ResolveContext): boolean {
  const resolved = resolveValue(value, context)
  if (typeof resolved === 'boolean') return resolved
  if (isPlainObject(resolved) && 'valid' in resolved) return resolved.valid === true
  return false
}

export function resolveStringList(value: unknown, context: ResolveContext): string[] {
  const resolved = resolveValue(value, context)
  if (Array.isArray(resolved)) return resolved.map((entry) => (typeof entry === 'string' ? entry : String(entry ?? '')))
  if (resolved === undefined || resolved === null || resolved === '') return []
  return [String(resolved)]
}

/** Resolve to a number list, dropping non-finite entries. */
export function resolveNumberList(value: unknown, context: ResolveContext): number[] {
  const resolved = resolveValue(value, context)
  const entries = Array.isArray(resolved) ? resolved : [resolved]
  const out: number[] = []
  for (const entry of entries) {
    if (typeof entry === 'number' && Number.isFinite(entry)) out.push(entry)
    else if (typeof entry === 'string' && entry.trim() !== '' && Number.isFinite(Number(entry))) out.push(Number(entry))
  }
  return out
}

/** Resolve a chart series to numbers, keeping `null` slots so gaps stay aligned with categories. */
export function resolveNullableNumberList(value: unknown, context: ResolveContext): (number | null)[] {
  const resolved = resolveValue(value, context)
  if (!Array.isArray(resolved)) {
    if (typeof resolved === 'number' && Number.isFinite(resolved)) return [resolved]
    return []
  }
  return resolved.map((entry) => {
    if (typeof entry === 'number' && Number.isFinite(entry)) return entry
    if (typeof entry === 'string' && entry.trim() !== '' && Number.isFinite(Number(entry))) return Number(entry)
    return null
  })
}

/* ------------------------------------------------------------------ */
/* Closed function table (subset of dsh-a2ui lib/shared/functions.js)   */
/* ------------------------------------------------------------------ */

function asString(value: unknown): string {
  if (typeof value === 'string') return value
  if (value === undefined || value === null) return ''
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  return ''
}

function asFiniteNumber(value: unknown): number | undefined {
  if (typeof value === 'number' && Number.isFinite(value)) return value
  if (typeof value === 'string' && value.trim() !== '' && Number.isFinite(Number(value))) return Number(value)
  return undefined
}

function asBoolean(value: unknown): boolean {
  if (typeof value === 'boolean') return value
  if (isPlainObject(value) && 'valid' in value) return value.valid === true
  return false
}

function decimalOptions(args: Record<string, unknown>): { decimals?: number; grouping: boolean } {
  const decimals = asFiniteNumber(args.decimals)
  const grouping = args.grouping === undefined ? true : asBoolean(args.grouping)
  return { decimals: decimals === undefined ? undefined : Math.max(0, Math.min(6, Math.trunc(decimals))), grouping }
}

function parseDateValue(value: unknown): { date: Date; calendarOnly: boolean } | undefined {
  if (typeof value !== 'number' && (typeof value !== 'string' || value === '')) return undefined
  const date = new Date(value as string | number)
  if (!Number.isFinite(date.getTime())) return undefined
  const calendarOnly = typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/u.test(value)
  if (calendarOnly && date.toISOString().slice(0, 10) !== value) return undefined
  return { date, calendarOnly }
}

const MAX_TEMPLATE_DEPTH = 4
const MAX_TEMPLATE_LENGTH = 8192

interface Reader {
  text: string
  position: number
  env: FnEnv
}

function readIdentifier(reader: Reader): string {
  const start = reader.position
  while (reader.position < reader.text.length && /[A-Za-z0-9_@$./~-]/u.test(reader.text[reader.position])) reader.position += 1
  return reader.text.slice(start, reader.position)
}

function readQuoted(reader: Reader): string | undefined {
  const quote = reader.text[reader.position]
  if (quote !== "'" && quote !== '"') return undefined
  reader.position += 1
  let out = ''
  while (reader.position < reader.text.length) {
    const character = reader.text[reader.position]
    if (character === '\\' && reader.position + 1 < reader.text.length) {
      out += reader.text[reader.position + 1]
      reader.position += 2
      continue
    }
    reader.position += 1
    if (character === quote) return out
    out += character
  }
  return undefined
}

function skipSpace(reader: Reader): void {
  while (reader.position < reader.text.length && /\s/u.test(reader.text[reader.position])) reader.position += 1
}

function readExpression(reader: Reader, depth: number): unknown {
  skipSpace(reader)
  const character = reader.text[reader.position]
  if (character === undefined) return ''
  if (character === "'" || character === '"') return readQuoted(reader) ?? ''
  if (character === '/' || character === '.') {
    const pointer = readIdentifier(reader)
    return reader.env.evaluate?.({ '@path': pointer })
  }
  if (/[0-9-]/u.test(character)) {
    const start = reader.position
    reader.position += 1
    while (reader.position < reader.text.length && /[0-9.eE+-]/u.test(reader.text[reader.position])) reader.position += 1
    const value = Number(reader.text.slice(start, reader.position))
    return Number.isFinite(value) ? value : 0
  }
  const name = readIdentifier(reader)
  skipSpace(reader)
  if (reader.text[reader.position] !== '(') {
    const resolved = reader.env.evaluate?.({ '@path': `/${name}` })
    return resolved === undefined ? '' : resolved
  }
  reader.position += 1
  const args: Record<string, unknown> = {}
  while (reader.position < reader.text.length) {
    skipSpace(reader)
    if (reader.text[reader.position] === ')') {
      reader.position += 1
      break
    }
    const argumentName = readIdentifier(reader)
    skipSpace(reader)
    if (reader.text[reader.position] === ':') {
      reader.position += 1
      args[argumentName] = depth >= MAX_TEMPLATE_DEPTH ? '' : readExpression(reader, depth + 1)
    }
    skipSpace(reader)
    if (reader.text[reader.position] === ',') {
      reader.position += 1
      continue
    }
    if (reader.text[reader.position] === ')') {
      reader.position += 1
      break
    }
    break
  }
  const implementation = FUNCTIONS[name]
  if (implementation === undefined) return ''
  try {
    return implementation(args, reader.env)
  } catch {
    return ''
  }
}

function formatTemplate(template: string, env: FnEnv): string {
  if (template.length > MAX_TEMPLATE_LENGTH) template = template.slice(0, MAX_TEMPLATE_LENGTH)
  let out = ''
  let index = 0
  while (index < template.length) {
    const start = template.indexOf('${', index)
    if (start < 0) {
      out += template.slice(index)
      break
    }
    out += template.slice(index, start)
    if (start > 0 && template[start - 1] === '\\') {
      out = `${out.slice(0, -1)}${template.slice(start, start + 2)}`
      index = start + 2
      continue
    }
    let depth = 0
    let cursor = start + 2
    let end = -1
    while (cursor < template.length) {
      const character = template[cursor]
      if (character === "'" || character === '"') {
        const close = template.indexOf(character, cursor + 1)
        if (close < 0) break
        cursor = close + 1
        continue
      }
      if (character === '{') depth += 1
      else if (character === '}') {
        if (depth === 0) {
          end = cursor
          break
        }
        depth -= 1
      }
      cursor += 1
    }
    if (end < 0) {
      out += template.slice(start)
      break
    }
    const inner = template.slice(start + 2, end)
    const reader: Reader = { text: inner, position: 0, env }
    const value = readExpression(reader, 0)
    out += typeof value === 'string' ? value : value === undefined || value === null ? '' : String(value)
    index = end + 1
  }
  return out
}

function formatNumber(args: Record<string, unknown>, env: FnEnv): string {
  const value = asFiniteNumber(args.value)
  if (value === undefined) return ''
  const { decimals, grouping } = decimalOptions(args)
  try {
    return new Intl.NumberFormat(env.locale, {
      minimumFractionDigits: decimals ?? 0,
      maximumFractionDigits: decimals ?? 3,
      useGrouping: grouping,
    }).format(value)
  } catch {
    return String(value)
  }
}

function formatCurrency(args: Record<string, unknown>, env: FnEnv): string {
  const value = asFiniteNumber(args.value)
  const currency = asString(args.currency).toUpperCase()
  if (value === undefined || !/^[A-Z]{3}$/u.test(currency)) return ''
  const { decimals } = decimalOptions(args)
  try {
    return new Intl.NumberFormat(env.locale, {
      style: 'currency',
      currency,
      ...(decimals === undefined ? {} : { minimumFractionDigits: decimals, maximumFractionDigits: decimals }),
    }).format(value)
  } catch {
    return ''
  }
}

/** `formatDate(value, format)` — the TR35 subset documented by the basic catalog. */
function formatDate(args: Record<string, unknown>, env: FnEnv): string {
  const parsed = parseDateValue(args.value)
  const pattern = asString(args.format)
  if (parsed === undefined || pattern === '') return ''
  const { date, calendarOnly } = parsed
  const year = calendarOnly ? date.getUTCFullYear() : date.getFullYear()
  const month = (calendarOnly ? date.getUTCMonth() : date.getMonth()) + 1
  const day = calendarOnly ? date.getUTCDate() : date.getDate()
  const hours = calendarOnly ? date.getUTCHours() : date.getHours()
  const minutes = calendarOnly ? date.getUTCMinutes() : date.getMinutes()
  const seconds = calendarOnly ? date.getUTCSeconds() : date.getSeconds()
  const zone = calendarOnly ? { timeZone: 'UTC' } : undefined
  const pad = (value: number) => String(value).padStart(2, '0')
  const safeFormat = (options: Intl.DateTimeFormatOptions): string => {
    try {
      return new Intl.DateTimeFormat(env.locale, options).format(date)
    } catch {
      return ''
    }
  }
  let out = ''
  let index = 0
  const take = (token: string, render: () => string): boolean => {
    if (!pattern.startsWith(token, index)) return false
    out += render()
    index += token.length
    return true
  }
  while (index < pattern.length) {
    if (take('yyyy', () => String(year))) continue
    if (take('yy', () => pad(year % 100))) continue
    if (take('MMMM', () => safeFormat({ month: 'long', ...zone }) || String(month))) continue
    if (take('MMM', () => safeFormat({ month: 'short', ...zone }) || String(month))) continue
    if (take('MM', () => pad(month))) continue
    if (take('M', () => String(month))) continue
    if (take('dd', () => pad(day))) continue
    if (take('d', () => String(day))) continue
    if (take('EEEE', () => safeFormat({ weekday: 'long', ...zone }))) continue
    if (take('E', () => safeFormat({ weekday: 'short', ...zone }))) continue
    if (take('HH', () => pad(hours))) continue
    if (take('H', () => String(hours))) continue
    if (take('hh', () => pad(hours % 12 || 12))) continue
    if (take('h', () => String(hours % 12 || 12))) continue
    if (take('mm', () => pad(minutes))) continue
    if (take('ss', () => pad(seconds))) continue
    if (take('a', () => (hours < 12 ? 'AM' : 'PM'))) continue
    out += pattern[index]
    index += 1
  }
  return out
}

function pluralize(args: Record<string, unknown>, env: FnEnv): string {
  const value = asFiniteNumber(args.value) ?? 0
  let category = 'other'
  try {
    category = new Intl.PluralRules(env.locale).select(value)
  } catch {
    category = Math.abs(value) === 1 ? 'one' : 'other'
  }
  for (const key of [category, 'other', 'many', 'few', 'two', 'one', 'zero']) {
    const text = args[key]
    if (typeof text === 'string' && text !== '') return text
  }
  return ''
}

const FUNCTIONS: Record<string, FnImpl> = {
  required: (args) => {
    const value = args.value
    const empty = value === undefined || value === null || value === '' || (Array.isArray(value) && value.length === 0)
      || (typeof value === 'string' && value.trim() === '')
    return { valid: !empty }
  },
  regex: (args) => {
    const text = asString(args.value)
    const pattern = asString(args.pattern)
    if (pattern.length === 0 || pattern.length > 200 || text.length > 10000) return { valid: false }
    try {
      return { valid: new RegExp(pattern, 'u').test(text) }
    } catch {
      return { valid: false }
    }
  },
  length: (args) => {
    const value = args.value
    const size = typeof value === 'string' ? [...value].length : Array.isArray(value) ? value.length : undefined
    if (size === undefined) return { valid: false }
    const min = asFiniteNumber(args.min)
    const max = asFiniteNumber(args.max)
    if (min !== undefined && size < min) return { valid: false }
    if (max !== undefined && size > max) return { valid: false }
    return { valid: true }
  },
  numeric: (args) => {
    const value = asFiniteNumber(args.value)
    if (value === undefined) return { valid: false }
    const min = asFiniteNumber(args.min)
    const max = asFiniteNumber(args.max)
    if (min !== undefined && value < min) return { valid: false }
    if (max !== undefined && value > max) return { valid: false }
    return { valid: true }
  },
  email: (args) => ({ valid: /^[^\s@]+@[^\s@.]+(\.[^\s@.]+)+$/u.test(asString(args.value)) }),
  formatString: (args, env) => formatTemplate(asString(args.value), env),
  formatNumber,
  formatCurrency,
  formatDate,
  pluralize,
  openUrl: (args) => {
    const url = asString(args.url)
    return url === '' ? '' : { __a2uiOpenUrl: url }
  },
  and: (args) => {
    const values = Array.isArray(args.values) ? args.values : []
    return values.length > 0 && values.every(asBoolean)
  },
  or: (args) => {
    const values = Array.isArray(args.values) ? args.values : []
    return values.some(asBoolean)
  },
  not: (args) => !asBoolean(args.value),
  '@index': (args, env) => (env.index ?? 0) + (asFiniteNumber(args.offset) ?? 0),
}

/* ------------------------------------------------------------------ */
/* Conditional (`when`) evaluation — subset of lib/shared/conditional.js */
/* ------------------------------------------------------------------ */

const COMPARISONS = new Set(['eq', 'ne', 'lt', 'lte', 'gt', 'gte', 'includes'])

function isScalar(value: unknown): boolean {
  return value === null || ['string', 'number', 'boolean'].includes(typeof value)
}

export function evaluateCondition(term: unknown, context: ResolveContext): boolean | undefined {
  const read = (input: unknown, depth: number): boolean | undefined => {
    if (depth > 12) return undefined
    if (typeof input === 'boolean') return input
    if (isDataBinding(input)) {
      const value = resolveValue(input, context)
      return typeof value === 'boolean' ? value : undefined
    }
    if (!isPlainObject(input)) return undefined
    const op = input.op
    if (op === 'not') {
      const value = read(input.value, depth + 1)
      return value === undefined ? undefined : !value
    }
    if (op === 'and' || op === 'or') {
      if (!Array.isArray(input.values) || input.values.length === 0 || input.values.length > 64) return undefined
      const decisive = op === 'or'
      let pending = false
      for (const item of input.values) {
        const value = read(item, depth + 1)
        if (value === decisive) return decisive
        pending ||= value === undefined
      }
      return pending ? undefined : !decisive
    }
    if (typeof op !== 'string' || !COMPARISONS.has(op)) return undefined
    const right = resolveValue(input.right, context)
    const left = resolveValue(input.left, context)
    if (op === 'includes') {
      if (!Array.isArray(left) || left.length > 64 || !left.every(isScalar) || !isScalar(right)) return undefined
      return left.includes(right)
    }
    if (!isScalar(left) || !isScalar(right)) return undefined
    if (op === 'eq') return left === right
    if (op === 'ne') return left !== right
    if (typeof left !== 'number' || typeof right !== 'number') return undefined
    if (op === 'lt') return left < right
    if (op === 'lte') return left <= right
    if (op === 'gt') return left > right
    return left >= right
  }
  return read(term, 0)
}
