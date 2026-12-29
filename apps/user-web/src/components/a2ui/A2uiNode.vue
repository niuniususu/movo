<script setup lang="ts">
// Recursive renderer for one A2UI component tree (renderer subset of
// dsh-a2ui@0.7.1's extension catalog). Unknown or malformed nodes degrade to
// a small placeholder instead of breaking the assistant message.
import { computed, reactive, ref, type CSSProperties } from 'vue'
import {
  evaluateCondition,
  isPlainObject,
  resolveBinding,
  resolveNullableNumberList,
  resolveNumber,
  resolveString,
  resolveStringList,
  resolveValue,
  type ResolveContext,
} from './binding'
import {
  clamp,
  formatCell,
  formatChartNumber,
  isNumericColumn,
  isPlainTableRow,
  numericCell,
  paletteColor,
  sanitizeColor,
  tokenizeInlineMarkdown,
  type A2uiTableColumn,
} from './format'
import type { A2uiChartSeries, A2uiComponentDef, A2uiPieSlice, A2uiSurfaceState } from './types'
import type { A2uiActionEvent } from './action'
import A2uiBarChart from './A2uiBarChart.vue'
import A2uiLineChart from './A2uiLineChart.vue'
import A2uiPieChart from './A2uiPieChart.vue'

defineOptions({ name: 'A2uiNode' })

const props = withDefaults(defineProps<{
  surface: A2uiSurfaceState
  componentId: string
  locale?: string
  item?: unknown
  index?: number
  depth?: number
  path?: string[]
}>(), {
  locale: 'zh-CN',
  depth: 0,
})

const emit = defineEmits<{ (e: 'action', event: A2uiActionEvent): void }>()

const MAX_CHILDREN = 200
const MAX_DEPTH = 40
const JUSTIFY: Record<string, string> = {
  start: 'flex-start',
  center: 'center',
  end: 'flex-end',
  stretch: 'stretch',
  spaceAround: 'space-around',
  spaceBetween: 'space-between',
  spaceEvenly: 'space-evenly',
}
const ALIGN: Record<string, string> = { start: 'flex-start', center: 'center', end: 'flex-end', stretch: 'stretch' }
const SPACE: Record<string, string> = { none: '0px', sm: '8px', md: '12px', lg: '16px' }

function str(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

const def = computed<A2uiComponentDef | undefined>(() => {
  const components = props.surface?.components
  if (!components || !props.componentId) return undefined
  return Object.prototype.hasOwnProperty.call(components, props.componentId) ? components[props.componentId] : undefined
})
const type = computed(() => str(def.value?.component))
const en = computed(() => props.locale.startsWith('en'))
const cycle = computed(() => Array.isArray(props.path) && props.path.includes(props.componentId))
const tooDeep = computed(() => props.depth > MAX_DEPTH)
const nextPath = computed(() => [...(props.path || []), props.componentId])

const ctx = computed<ResolveContext>(() => ({
  dataModel: props.surface?.dataModel ?? {},
  item: props.item,
  index: props.index,
  locale: props.locale,
  now: Date.now(),
}))

/* ---------------------------- children ---------------------------- */

interface ChildRef {
  key: string
  id: string
  item?: unknown
  index?: number
}

function expandChildren(raw: unknown, context: ResolveContext): ChildRef[] {
  const out: ChildRef[] = []
  const resolved = resolveValue(raw, context)
  if (Array.isArray(resolved)) {
    for (const entry of resolved) {
      if (typeof entry === 'string' && entry) out.push({ key: `${entry}-${out.length}`, id: entry })
      else if (isPlainObject(entry) && typeof entry.id === 'string' && entry.id) out.push({ key: `${entry.id}-${out.length}`, id: entry.id })
      if (out.length >= MAX_CHILDREN) break
    }
    return out
  }
  if (isPlainObject(resolved) && typeof resolved.componentId === 'string' && resolved.componentId) {
    const pointer = typeof resolved.path === 'string' ? resolved.path : ''
    const data = pointer ? resolveBinding(pointer, context) : undefined
    if (Array.isArray(data)) {
      data.slice(0, MAX_CHILDREN).forEach((item, index) => out.push({
        key: `${resolved.componentId}-${index}`,
        id: resolved.componentId as string,
        item,
        index,
      }))
    }
  }
  return out
}

const children = computed<ChildRef[]>(() => expandChildren(def.value?.children, ctx.value))

function slotStyle(id: string): Record<string, string> {
  const child = props.surface?.components?.[id]
  const weight = child ? resolveNumber(child.weight, ctx.value) : undefined
  return weight !== undefined && weight > 0 ? { flexGrow: String(weight), flexBasis: '0', minWidth: '0' } : {}
}

function alignValue(value: unknown, fallback: string): CSSProperties['alignItems'] {
  return (ALIGN[str(value)] ?? fallback) as CSSProperties['alignItems']
}

const layoutStyle = computed<CSSProperties>(() => ({
  justifyContent: (JUSTIFY[str(def.value?.justify)] ?? 'flex-start') as CSSProperties['justifyContent'],
  alignItems: alignValue(def.value?.align, 'stretch'),
}))

const listDirection = computed(() => (str(def.value?.direction) === 'horizontal' ? 'horizontal' : 'vertical'))

const gridStyle = computed<CSSProperties>(() => {
  const columns = clamp(Math.round(resolveNumber(def.value?.columns, ctx.value) ?? 2), 1, 4)
  return {
    gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))`,
    gap: SPACE[str(def.value?.gap)] ?? '10px',
    alignItems: alignValue(def.value?.align, 'stretch'),
  }
})

const boxStyle = computed<CSSProperties>(() => ({
  flexDirection: str(def.value?.direction) === 'row' ? 'row' : 'column',
  gap: SPACE[str(def.value?.gap)] ?? '10px',
  padding: SPACE[str(def.value?.padding)] ?? '12px',
  alignItems: alignValue(def.value?.align, 'stretch'),
  justifyContent: (JUSTIFY[str(def.value?.justify)] ?? 'flex-start') as CSSProperties['justifyContent'],
}))

const boxClasses = computed(() => {
  const background = ['subtle', 'accent', 'success', 'warning', 'danger'].includes(str(def.value?.background))
    ? str(def.value?.background)
    : 'transparent'
  const radius = ['none', 'sm', 'md'].includes(str(def.value?.radius)) ? str(def.value?.radius) : 'sm'
  return [`a2ui-box--bg-${background}`, `a2ui-box--radius-${radius}`, { 'a2ui-box--border': def.value?.border === true }]
})

const conditionVisible = computed(() => evaluateCondition(def.value?.when, ctx.value) === true)

/* ------------------------------ Text ------------------------------ */

const textValue = computed(() => resolveString(def.value?.text, ctx.value))
const textTokens = computed(() => tokenizeInlineMarkdown(textValue.value))
const textVariant = computed(() => (str(def.value?.variant) === 'caption' ? 'caption' : 'body'))

/* ------------------------------ Card ------------------------------ */

const cardChild = computed(() => str(def.value?.child))

/* ----------------------------- Image ------------------------------ */

const imageUrl = computed(() => {
  const url = resolveString(def.value?.url, ctx.value).trim()
  return /^(https:\/\/|data:image\/)/i.test(url) ? url : ''
})
const imageAlt = computed(() => resolveString(def.value?.description, ctx.value))
const imageVariant = computed(() => {
  const variant = str(def.value?.variant)
  return ['icon', 'avatar', 'smallFeature', 'mediumFeature', 'largeFeature', 'header'].includes(variant) ? variant : 'mediumFeature'
})
const imageFit = computed<CSSProperties['objectFit']>(() => {
  const map: Record<string, string> = { contain: 'contain', cover: 'cover', fill: 'fill', none: 'none', scaleDown: 'scale-down' }
  return (map[str(def.value?.fit)] ?? 'contain') as CSSProperties['objectFit']
})

/* ------------------------------ Stat ------------------------------ */

const statLabel = computed(() => resolveString(def.value?.label, ctx.value))
const statValue = computed(() => resolveString(def.value?.value, ctx.value))
const statUnit = computed(() => resolveString(def.value?.unit, ctx.value))
const statDelta = computed(() => resolveString(def.value?.delta, ctx.value))
const statHint = computed(() => resolveString(def.value?.hint, ctx.value))
const statAppearance = computed(() => (str(def.value?.appearance) === 'plain' ? 'plain' : 'tile'))
const statTrend = computed(() => {
  const trend = str(def.value?.trend)
  return ['up', 'down', 'flat'].includes(trend) ? trend : ''
})

/* ---------------------------- Progress ---------------------------- */

const progressMax = computed(() => {
  const max = resolveNumber(def.value?.max, ctx.value)
  return max !== undefined && max > 0 ? max : 100
})
const progressValue = computed(() => resolveNumber(def.value?.value, ctx.value) ?? 0)
const progressRatio = computed(() => clamp(progressValue.value / progressMax.value, 0, 1))
const progressLabel = computed(() => resolveString(def.value?.label, ctx.value))
const progressTone = computed(() => {
  const tone = str(def.value?.tone)
  return ['success', 'warning', 'danger'].includes(tone) ? tone : 'neutral'
})
const progressShowValue = computed(() => def.value?.showValue !== false)
const progressText = computed(() => `${formatChartNumber(progressValue.value, props.locale)} / ${formatChartNumber(progressMax.value, props.locale)}`)

/* ------------------------------ Button ---------------------------- */

const buttonChild = computed(() => str(def.value?.child))
const buttonVariant = computed(() => {
  const variant = str(def.value?.variant)
  return ['primary', 'borderless'].includes(variant) ? variant : 'default'
})
const buttonAction = computed<Record<string, unknown> | undefined>(() => (isPlainObject(def.value?.action) ? def.value.action : undefined))
const buttonEvent = computed<Record<string, unknown> | undefined>(() => {
  const event = buttonAction.value?.event
  return isPlainObject(event) ? event : undefined
})
const buttonEventName = computed(() => str(buttonEvent.value?.name))
const buttonFunctionCall = computed<{ name: string; args: unknown } | undefined>(() => {
  const call = buttonAction.value?.functionCall
  if (!isPlainObject(call)) return undefined
  const name = str(call.call) || str(call['@call'])
  return name ? { name, args: call.args } : undefined
})
const buttonFunctionUrl = computed(() => {
  const call = buttonFunctionCall.value
  if (!call) return ''
  try {
    const resolved = resolveValue({ call: call.name, args: call.args }, ctx.value)
    if (isPlainObject(resolved) && typeof resolved.__a2uiOpenUrl === 'string' && /^https?:\/\//i.test(resolved.__a2uiOpenUrl)) {
      return resolved.__a2uiOpenUrl
    }
  } catch {
    /* ignore */
  }
  return ''
})
const buttonEnabled = computed(() => Boolean(buttonEventName.value || buttonFunctionUrl.value))
const buttonTitle = computed(() => (buttonEnabled.value ? '' : en.value ? 'This button has no supported action' : '此按钮未绑定可执行的动作'))

function onButtonClick(): void {
  const event = buttonEvent.value
  if (event && buttonEventName.value) {
    const context: Record<string, unknown> = {}
    if (isPlainObject(event.context)) {
      for (const [key, value] of Object.entries(event.context)) {
        const resolved = resolveValue(value, ctx.value)
        if (resolved !== undefined) context[key] = resolved
      }
    }
    const userMessage = resolveString(event.userMessage, ctx.value).trim() || undefined
    const action = {
      name: buttonEventName.value,
      surfaceId: props.surface.surfaceId,
      sourceComponentId: props.componentId,
      timestamp: new Date().toISOString(),
      context,
      ...(userMessage === undefined ? {} : { userMessage }),
    }
    // Structured event: the host submits it through the unified block action
    // bus (`[块提交]`). Only legacy cards without a server block still render it
    // as the historic `[A2UI action]` text.
    const a2uiEvent: A2uiActionEvent = {
      actionKey: action.name,
      values: {
        surfaceId: action.surfaceId,
        sourceComponentId: action.sourceComponentId,
        timestamp: action.timestamp,
        context,
        ...(userMessage === undefined ? {} : { userMessage }),
      },
      prompt: userMessage || '',
    }
    if (JSON.stringify(a2uiEvent.values).length > 30000) return
    emit('action', a2uiEvent)
    return
  }
  const url = buttonFunctionUrl.value
  if (url) window.open(url, '_blank', 'noopener,noreferrer')
}

/* ------------------------------ Table ----------------------------- */

const tableColumns = computed<A2uiTableColumn[]>(() => {
  const raw = def.value?.columns
  if (!Array.isArray(raw)) return []
  const out: A2uiTableColumn[] = []
  for (const entry of raw) {
    if (!isPlainObject(entry)) continue
    const format = str(entry.format)
    out.push({
      key: str(entry.key),
      label: resolveString(entry.label, ctx.value),
      align: entry.align === 'center' || entry.align === 'end' ? entry.align : 'start',
      width: typeof entry.width === 'number' && Number.isFinite(entry.width) ? entry.width : undefined,
      format: ['number', 'currency', 'percent', 'date'].includes(format) ? (format as A2uiTableColumn['format']) : 'text',
      decimals: typeof entry.decimals === 'number' && Number.isFinite(entry.decimals) ? entry.decimals : undefined,
      currency: str(entry.currency) || undefined,
    })
  }
  return out
})
const tableRows = computed<unknown[]>(() => {
  const resolved = resolveValue(def.value?.rows, ctx.value)
  return Array.isArray(resolved) ? resolved.filter(isPlainTableRow) : []
})
const rowIsArray = computed(() => str(def.value?.rowFormat) === 'array')
const tableCaption = computed(() => resolveString(def.value?.caption, ctx.value))
const tableEmptyText = computed(() => resolveString(def.value?.emptyText, ctx.value) || (en.value ? 'No data' : '暂无数据'))
const tableStriped = computed(() => def.value?.striped !== false)
const tableHeight = computed(() => {
  const height = resolveNumber(def.value?.height, ctx.value)
  return height !== undefined && height > 0 ? clamp(height, 80, 640) : undefined
})
const tableSearchEnabled = computed(() => def.value?.search === true)
const tableFilterDefs = computed<{ column: string; kind: 'category' | 'range' }[]>(() => {
  const raw = def.value?.filters
  if (!Array.isArray(raw)) return []
  const keys = new Set(tableColumns.value.map((column) => column.key))
  const out: { column: string; kind: 'category' | 'range' }[] = []
  for (const entry of raw) {
    if (!isPlainObject(entry)) continue
    const column = str(entry.column)
    if (!keys.has(column)) continue
    out.push({ column, kind: str(entry.kind) === 'range' ? 'range' : 'category' })
  }
  return out
})

// `v-model` on `<input type="number">` yields a number (or '' when empty), so
// the range bounds are typed as `string | number`.
type FilterState = { category: string; min: string | number; max: string | number }
const searchQuery = ref('')
const filterState = reactive<Record<string, FilterState>>({})

function stateFor(column: string): FilterState {
  if (!filterState[column]) filterState[column] = { category: '', min: '', max: '' }
  return filterState[column]
}

function boundValue(raw: string | number): number | undefined {
  if (typeof raw === 'number') return Number.isFinite(raw) ? raw : undefined
  if (typeof raw === 'string' && raw.trim() !== '') {
    const parsed = Number(raw)
    return Number.isFinite(parsed) ? parsed : undefined
  }
  return undefined
}

function rawCell(row: unknown, column: A2uiTableColumn, columnIndex: number): unknown {
  if (Array.isArray(row)) return row[columnIndex]
  if (isPlainObject(row)) return row[column.key]
  return undefined
}

function cellAt(row: unknown, columnIndex: number): string {
  const column = tableColumns.value[columnIndex]
  if (!column) return ''
  return formatCell(rawCell(row, column, columnIndex), column, props.locale)
}

const categoryOptions = computed<Record<string, string[]>>(() => {
  const map: Record<string, string[]> = {}
  for (const filter of tableFilterDefs.value) {
    if (filter.kind !== 'category') continue
    const columnIndex = tableColumns.value.findIndex((column) => column.key === filter.column)
    if (columnIndex < 0) continue
    const values = new Set<string>()
    for (const row of tableRows.value) {
      const text = cellAt(row, columnIndex)
      if (text !== '') values.add(text)
      if (values.size >= 100) break
    }
    map[filter.column] = [...values]
  }
  return map
})

const visibleRows = computed<unknown[]>(() => {
  let rows = tableRows.value
  const query = searchQuery.value.trim().toLowerCase()
  if (query) {
    rows = rows.filter((row) => tableColumns.value.some((_, index) => cellAt(row, index).toLowerCase().includes(query)))
  }
  for (const filter of tableFilterDefs.value) {
    const state = filterState[filter.column]
    if (!state) continue
    const columnIndex = tableColumns.value.findIndex((column) => column.key === filter.column)
    const column = tableColumns.value[columnIndex]
    if (!column) continue
    if (filter.kind === 'category') {
      if (!state.category) continue
      rows = rows.filter((row) => cellAt(row, columnIndex) === state.category)
    } else {
      const min = boundValue(state.min)
      const max = boundValue(state.max)
      rows = rows.filter((row) => {
        const numeric = numericCell(rawCell(row, column, columnIndex))
        if (numeric === undefined) return false
        if (min !== undefined && numeric < min) return false
        if (max !== undefined && numeric > max) return false
        return true
      })
    }
  }
  return rows
})

function columnLabel(columnKey: string): string {
  return tableColumns.value.find((column) => column.key === columnKey)?.label || columnKey
}

function columnAlign(column: A2uiTableColumn): 'left' | 'center' | 'right' {
  if (column.align === 'center') return 'center'
  if (column.align === 'end') return 'right'
  if (column.align === 'start') return 'left'
  return isNumericColumn(column) ? 'right' : 'left'
}

/* ------------------------------ Charts ---------------------------- */

const chartCategories = computed(() => resolveStringList(def.value?.categories, ctx.value))
const chartSeries = computed<A2uiChartSeries[]>(() => {
  const raw = resolveValue(def.value?.series, ctx.value)
  if (!Array.isArray(raw)) return []
  const out: A2uiChartSeries[] = []
  raw.forEach((entry, index) => {
    if (!isPlainObject(entry)) return
    const label = resolveString(entry.label, ctx.value) || (en.value ? `Series ${index + 1}` : `系列 ${index + 1}`)
    const values = resolveNullableNumberList(entry.values, ctx.value)
    const color = sanitizeColor(resolveString(entry.color, ctx.value), paletteColor(index))
    out.push({ label, values, color })
  })
  return out
})
const chartCaption = computed(() => resolveString(def.value?.caption, ctx.value))
const chartSuffix = computed(() => resolveString(def.value?.valueSuffix, ctx.value))
const chartHeight = computed(() => resolveNumber(def.value?.height, ctx.value))
const chartShowLegend = computed<boolean | undefined>(() => (typeof def.value?.showLegend === 'boolean' ? def.value.showLegend : undefined))
const chartShowValues = computed(() => def.value?.showValues === true)
const chartYMin = computed(() => resolveNumber(def.value?.yMin, ctx.value))
const chartYMax = computed(() => resolveNumber(def.value?.yMax, ctx.value))
const lineCurve = computed(() => (str(def.value?.curve) === 'smooth' ? 'smooth' : 'linear'))
const lineYLabel = computed(() => resolveString(def.value?.yLabel, ctx.value))
const lineShowPoints = computed<boolean | undefined>(() => (typeof def.value?.showPoints === 'boolean' ? def.value.showPoints : undefined))

const pieSlices = computed<A2uiPieSlice[]>(() => {
  const raw = resolveValue(def.value?.slices, ctx.value)
  if (!Array.isArray(raw)) return []
  const out: A2uiPieSlice[] = []
  raw.forEach((entry, index) => {
    if (!isPlainObject(entry)) return
    const value = resolveNumber(entry.value, ctx.value)
    if (value === undefined) return
    out.push({
      label: resolveString(entry.label, ctx.value) || String(index + 1),
      value,
      color: sanitizeColor(resolveString(entry.color, ctx.value), paletteColor(index)),
    })
  })
  return out
})

const dividerAxis = computed(() => (str(def.value?.axis) === 'vertical' ? 'vertical' : 'horizontal'))
</script>

<template>
  <div v-if="!def" class="a2ui-missing" :title="componentId">{{ en ? 'Missing component' : '缺少组件' }}: {{ componentId }}</div>
  <div v-else-if="cycle || tooDeep" class="a2ui-missing">{{ en ? 'Nesting too deep or circular reference' : '嵌套层级过深或存在循环引用' }}</div>

  <!-- Text -->
  <p v-else-if="type === 'Text'" class="a2ui-text" :class="`a2ui-text--${textVariant}`">
    <template v-for="(token, index) in textTokens" :key="index">
      <strong v-if="token.type === 'bold'">{{ token.text }}</strong>
      <em v-else-if="token.type === 'italic'">{{ token.text }}</em>
      <code v-else-if="token.type === 'code'" class="a2ui-inline-code">{{ token.text }}</code>
      <template v-else>{{ token.text }}</template>
    </template>
  </p>

  <!-- Column / Row / List -->
  <div v-else-if="type === 'Column'" class="a2ui-stack a2ui-col" :style="layoutStyle">
    <div v-for="child in children" :key="child.key" class="a2ui-slot" :style="slotStyle(child.id)">
      <A2uiNode :surface="surface" :component-id="child.id" :item="child.item" :index="child.index" :locale="locale" :depth="depth + 1" :path="nextPath" @action="emit('action', $event)" />
    </div>
  </div>
  <div v-else-if="type === 'Row'" class="a2ui-stack a2ui-row" :style="layoutStyle">
    <div v-for="child in children" :key="child.key" class="a2ui-slot" :style="slotStyle(child.id)">
      <A2uiNode :surface="surface" :component-id="child.id" :item="child.item" :index="child.index" :locale="locale" :depth="depth + 1" :path="nextPath" @action="emit('action', $event)" />
    </div>
  </div>
  <div
    v-else-if="type === 'List'"
    class="a2ui-stack a2ui-list"
    :class="listDirection === 'horizontal' ? 'a2ui-row' : 'a2ui-col'"
    :style="{ alignItems: alignValue(def.align, 'stretch'), justifyContent: 'flex-start' }"
  >
    <div v-for="child in children" :key="child.key" class="a2ui-slot" :style="slotStyle(child.id)">
      <A2uiNode :surface="surface" :component-id="child.id" :item="child.item" :index="child.index" :locale="locale" :depth="depth + 1" :path="nextPath" @action="emit('action', $event)" />
    </div>
  </div>

  <!-- Grid -->
  <div v-else-if="type === 'Grid'" class="a2ui-grid" :style="gridStyle">
    <A2uiNode v-for="child in children" :key="child.key" :surface="surface" :component-id="child.id" :item="child.item" :index="child.index" :locale="locale" :depth="depth + 1" :path="nextPath" @action="emit('action', $event)" />
  </div>

  <!-- Card -->
  <div v-else-if="type === 'Card'" class="a2ui-card">
    <A2uiNode v-if="cardChild" :surface="surface" :component-id="cardChild" :locale="locale" :depth="depth + 1" :path="nextPath" @action="emit('action', $event)" />
  </div>

  <!-- Box -->
  <div v-else-if="type === 'Box'" class="a2ui-box" :class="boxClasses" :style="boxStyle">
    <A2uiNode v-for="child in children" :key="child.key" :surface="surface" :component-id="child.id" :item="child.item" :index="child.index" :locale="locale" :depth="depth + 1" :path="nextPath" @action="emit('action', $event)" />
  </div>

  <!-- Section -->
  <section v-else-if="type === 'Section'" class="a2ui-section">
    <h4 v-if="resolveString(def.title, ctx)" class="a2ui-section__title">{{ resolveString(def.title, ctx) }}</h4>
    <p v-if="resolveString(def.description, ctx)" class="a2ui-section__desc">{{ resolveString(def.description, ctx) }}</p>
    <div class="a2ui-stack a2ui-col">
      <div v-for="child in children" :key="child.key" class="a2ui-slot">
        <A2uiNode :surface="surface" :component-id="child.id" :item="child.item" :index="child.index" :locale="locale" :depth="depth + 1" :path="nextPath" @action="emit('action', $event)" />
      </div>
    </div>
  </section>

  <!-- Conditional -->
  <template v-else-if="type === 'Conditional'">
    <template v-if="conditionVisible">
      <A2uiNode v-for="child in children" :key="child.key" :surface="surface" :component-id="child.id" :item="child.item" :index="child.index" :locale="locale" :depth="depth + 1" :path="nextPath" @action="emit('action', $event)" />
    </template>
  </template>

  <!-- Divider -->
  <hr v-else-if="type === 'Divider' && dividerAxis !== 'vertical'" class="a2ui-divider" />
  <span v-else-if="type === 'Divider'" class="a2ui-divider-v" role="separator" aria-orientation="vertical" />

  <!-- Button -->
  <button
    v-else-if="type === 'Button'"
    type="button"
    class="a2ui-button"
    :class="`a2ui-button--${buttonVariant}`"
    :disabled="!buttonEnabled"
    :title="buttonTitle || undefined"
    @click="onButtonClick"
  >
    <A2uiNode v-if="buttonChild" :surface="surface" :component-id="buttonChild" :locale="locale" :depth="depth + 1" :path="nextPath" />
    <span v-else>{{ en ? 'Button' : '按钮' }}</span>
  </button>

  <!-- Image -->
  <figure v-else-if="type === 'Image'" class="a2ui-image" :class="`a2ui-image--${imageVariant}`">
    <img v-if="imageUrl" :src="imageUrl" :alt="imageAlt" :style="{ objectFit: imageFit }" loading="lazy" referrerpolicy="no-referrer">
    <span v-else class="a2ui-note">{{ en ? 'Unsupported image URL (https or data:image only)' : '图片地址不受支持（仅支持 https 或 data:image）' }}</span>
    <figcaption v-if="imageAlt && imageUrl" class="a2ui-caption">{{ imageAlt }}</figcaption>
  </figure>

  <!-- Stat -->
  <div v-else-if="type === 'Stat'" class="a2ui-stat" :class="`a2ui-stat--${statAppearance}`">
    <div class="a2ui-stat__label">{{ statLabel }}</div>
    <div class="a2ui-stat__value-row">
      <span class="a2ui-stat__value">{{ statValue }}</span>
      <span v-if="statUnit" class="a2ui-stat__unit">{{ statUnit }}</span>
      <span v-if="statTrend" class="a2ui-stat__trend" :class="`a2ui-stat__trend--${statTrend}`" aria-hidden="true">{{ statTrend === 'up' ? '▲' : statTrend === 'down' ? '▼' : '■' }}</span>
    </div>
    <div v-if="statDelta || statHint" class="a2ui-stat__meta">
      <span v-if="statDelta" class="a2ui-stat__delta">{{ statDelta }}</span>
      <span v-if="statHint" class="a2ui-stat__hint">{{ statHint }}</span>
    </div>
  </div>

  <!-- Progress -->
  <div v-else-if="type === 'Progress'" class="a2ui-progress" :class="`a2ui-progress--${progressTone}`">
    <div v-if="progressLabel || progressShowValue" class="a2ui-progress__head">
      <span class="a2ui-progress__label">{{ progressLabel }}</span>
      <span v-if="progressShowValue" class="a2ui-progress__value">{{ progressText }} · {{ Math.round(progressRatio * 100) }}%</span>
    </div>
    <div
      class="a2ui-progress__track"
      role="progressbar"
      :aria-valuenow="progressValue"
      :aria-valuemin="0"
      :aria-valuemax="progressMax"
      :aria-label="progressLabel || undefined"
    >
      <div class="a2ui-progress__fill" :style="{ width: (progressRatio * 100).toFixed(1) + '%' }" />
    </div>
  </div>

  <!-- Table -->
  <figure v-else-if="type === 'Table'" class="a2ui-table">
    <div v-if="tableSearchEnabled || tableFilterDefs.length" class="a2ui-table__controls">
      <input
        v-if="tableSearchEnabled"
        v-model="searchQuery"
        type="search"
        class="a2ui-input a2ui-table__search"
        :placeholder="en ? 'Search table…' : '搜索表格…'"
        :aria-label="en ? 'Search table' : '搜索表格'"
      >
      <template v-for="filter in tableFilterDefs" :key="filter.column">
        <select
          v-if="filter.kind === 'category'"
          v-model="stateFor(filter.column).category"
          class="a2ui-input"
          :aria-label="columnLabel(filter.column)"
        >
          <option value="">{{ columnLabel(filter.column) }}: {{ en ? 'All' : '全部' }}</option>
          <option v-for="option in categoryOptions[filter.column] || []" :key="option" :value="option">{{ option }}</option>
        </select>
        <span v-else class="a2ui-table__range">
          <span class="a2ui-table__range-label">{{ columnLabel(filter.column) }}</span>
          <input v-model="stateFor(filter.column).min" type="number" class="a2ui-input a2ui-table__range-input" :placeholder="en ? 'Min' : '最小'" :aria-label="`${columnLabel(filter.column)} ${en ? 'min' : '最小值'}`">
          <span class="a2ui-table__range-sep">–</span>
          <input v-model="stateFor(filter.column).max" type="number" class="a2ui-input a2ui-table__range-input" :placeholder="en ? 'Max' : '最大'" :aria-label="`${columnLabel(filter.column)} ${en ? 'max' : '最大值'}`">
        </span>
      </template>
    </div>
    <div class="a2ui-table__scroll" :style="tableHeight ? { maxHeight: tableHeight + 'px' } : undefined">
      <table class="a2ui-table__el" :class="{ 'a2ui-table__el--striped': tableStriped }">
        <thead>
          <tr>
            <th
              v-for="(column, columnIndex) in tableColumns"
              :key="`${column.key}-${columnIndex}`"
              scope="col"
              :style="{ textAlign: columnAlign(column), width: column.width ? column.width + 'px' : undefined }"
            >{{ column.label }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(row, rowIndex) in visibleRows" :key="rowIndex">
            <td
              v-for="(column, columnIndex) in tableColumns"
              :key="`${column.key}-${columnIndex}`"
              :style="{ textAlign: columnAlign(column) }"
              :class="{ 'a2ui-table__num': isNumericColumn(column) }"
            >{{ cellAt(row, columnIndex) }}</td>
          </tr>
          <tr v-if="visibleRows.length === 0">
            <td class="a2ui-empty" :colspan="Math.max(1, tableColumns.length)">{{ tableEmptyText }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <figcaption v-if="tableCaption" class="a2ui-caption">{{ tableCaption }}</figcaption>
  </figure>

  <!-- Charts -->
  <A2uiBarChart
    v-else-if="type === 'BarChart'"
    :categories="chartCategories"
    :series="chartSeries"
    :caption="chartCaption"
    :value-suffix="chartSuffix"
    :y-min="chartYMin"
    :y-max="chartYMax"
    :height="chartHeight"
    :show-legend="chartShowLegend"
    :show-values="chartShowValues"
    :horizontal="def.horizontal === true"
    :stacked="def.stacked === true"
    :locale="locale"
  />
  <A2uiLineChart
    v-else-if="type === 'LineChart'"
    :categories="chartCategories"
    :series="chartSeries"
    :caption="chartCaption"
    :value-suffix="chartSuffix"
    :y-min="chartYMin"
    :y-max="chartYMax"
    :height="chartHeight"
    :show-legend="chartShowLegend"
    :show-values="chartShowValues"
    :area="def.area === true"
    :show-points="lineShowPoints"
    :curve="lineCurve"
    :y-label="lineYLabel"
    :locale="locale"
  />
  <A2uiPieChart
    v-else-if="type === 'PieChart'"
    :slices="pieSlices"
    :caption="chartCaption"
    :donut="def.donut === true"
    :value-suffix="chartSuffix"
    :height="chartHeight"
    :show-legend="chartShowLegend"
    :locale="locale"
  />

  <!-- Unknown / unsupported -->
  <div v-else class="a2ui-unsupported">
    <span class="a2ui-unsupported__badge">{{ type || '?' }}</span>
    <span>{{ en ? 'This A2UI component is not supported by the MOVO renderer yet.' : 'MOVO 渲染器暂不支持该 A2UI 组件' }}</span>
  </div>
</template>
