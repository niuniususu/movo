<script setup lang="ts">
import { computed } from 'vue'
import type { BlockAction, BlockEnvelope, BlockSubmit } from '../../blocks/types'
import BlockShell from './BlockShell.vue'
import {
  asArray,
  asRecord,
  asText,
  displayCell,
  formatChartValue,
  formatPercent,
  isNumericLike,
  niceScale,
  normalizeAlign,
  normalizeTone,
  toFiniteNumber,
  truncateLabel,
} from './contentBlockHelpers'
import type { CellAlign, ToneKey } from './contentBlockHelpers'

const props = defineProps<{ block: BlockEnvelope }>()

defineEmits<{
  (e: 'action', action: BlockAction): void
  (e: 'submit', payload: BlockSubmit): void
}>()

const payload = computed(() => asRecord(props.block && props.block.payload))
const blockType = computed(() => asText(props.block && props.block.type))
const isTableType = computed(() => blockType.value === 'table' || blockType.value === 'compare-table')

// ---------------- metrics ----------------
interface MetricItem {
  label: string
  value: string
  unit: string
  detail: string
  tone: ToneKey
}

const metricItems = computed<MetricItem[]>(() =>
  asArray(payload.value.items).map((raw) => {
    const item = asRecord(raw)
    const rawValue = item.value
    const isEmpty = rawValue === null || rawValue === undefined || rawValue === '' || (typeof rawValue === 'number' && !Number.isFinite(rawValue))
    return {
      label: asText(item.label).trim() || '指标',
      value: isEmpty ? '—' : displayCell(rawValue),
      unit: asText(item.unit).trim(),
      detail: asText(item.detail).trim(),
      tone: normalizeTone(item.tone),
    }
  }),
)
const metricNote = computed(() => asText(payload.value.note).trim())

// ---------------- table / compare-table ----------------
interface TableColumn {
  key: string
  label: string
  align: CellAlign
  highlight: boolean
}

function rawCell(row: unknown, key: string, index: number): unknown {
  if (Array.isArray(row)) return row[index]
  if (row !== null && typeof row === 'object') return (row as Record<string, any>)[key]
  return undefined
}

/** 没写 align 时：整列都是数字就右对齐，否则左对齐。 */
function detectAlign(key: string, index: number): CellAlign {
  let sawValue = false
  for (const row of asArray(payload.value.rows)) {
    const value = rawCell(row, key, index)
    if (value === null || value === undefined || value === '') continue
    sawValue = true
    if (!isNumericLike(value)) return 'left'
  }
  return sawValue ? 'right' : 'left'
}

const tableColumns = computed<TableColumn[]>(() => {
  const rawColumns = asArray(payload.value.columns)
  const highlightRaw = payload.value.highlight
  const hasHighlight = blockType.value === 'compare-table' && highlightRaw !== null && highlightRaw !== undefined && highlightRaw !== ''
  const columns: TableColumn[] = []
  if (rawColumns.length) {
    rawColumns.forEach((raw, index) => {
      const col = asRecord(raw)
      const rawKey = col.key
      const key = asText(rawKey) !== '' ? asText(rawKey) : String(index)
      columns.push({
        key,
        label: asText(col.label).trim() || key || '列 ' + (index + 1),
        align: normalizeAlign(col.align) || detectAlign(key, index),
        highlight: hasHighlight && String(rawKey) === String(highlightRaw),
      })
    })
    return columns
  }
  // columns 缺失时，从首行对象键推导，保证仍可阅读
  const first = asArray(payload.value.rows)[0]
  if (first !== null && typeof first === 'object' && !Array.isArray(first)) {
    Object.keys(first as Record<string, any>).forEach((key, index) => {
      columns.push({ key, label: key, align: detectAlign(key, index), highlight: false })
    })
  }
  return columns
})

const tableRows = computed<string[][]>(() => {
  const columns = tableColumns.value
  return asArray(payload.value.rows).map((row) =>
    columns.map((col, index) => {
      if (Array.isArray(row)) return displayCell(row[index])
      if (row !== null && typeof row === 'object') return displayCell((row as Record<string, any>)[col.key])
      return index === 0 ? displayCell(row) : '—'
    }),
  )
})
const tableCaption = computed(() => asText(payload.value.caption).trim())
const tableSource = computed(() => asText(payload.value.source).trim())

// ---------------- chart ----------------
const CH_W = 640
const CH_H = 260
const PAD_L = 52
const PAD_R = 14
const PAD_T = 26
const PAD_B = 38
const PLOT_W = CH_W - PAD_L - PAD_R
const PLOT_H = CH_H - PAD_T - PAD_B
const PLOT_BOTTOM = CH_H - PAD_B
const CHART_PALETTE = ['#2563eb', '#0891b2', '#059669', '#d97706', '#7c3aed', '#dc2626', '#0d9488', '#475569']
const PIE_CX = 320
const PIE_CY = 132
const PIE_R = 98

interface ChartPoint {
  label: string
  value: number
}

interface ChartSeries {
  name: string
  color: string
  points: ChartPoint[]
}

const chartType = computed<'bar' | 'line' | 'pie'>(() => {
  const raw = asText(payload.value.chartType).trim().toLowerCase()
  if (raw === 'line') return 'line'
  if (raw === 'pie') return 'pie'
  return 'bar'
})
const chartUnit = computed(() => asText(payload.value.unit).trim())
const chartCaption = computed(() => asText(payload.value.caption).trim())

const chartSeries = computed<ChartSeries[]>(() =>
  asArray(payload.value.series)
    .map((raw, seriesIndex) => {
      const rec = asRecord(raw)
      const points = asArray(rec.data).map((rawPoint, pointIndex) => {
        const point = asRecord(rawPoint)
        return {
          label: asText(point.label).trim() || String(pointIndex + 1),
          value: toFiniteNumber(point.value),
        }
      })
      return {
        name: asText(rec.name).trim() || '系列 ' + (seriesIndex + 1),
        color: CHART_PALETTE[seriesIndex % CHART_PALETTE.length],
        points,
      }
    })
    .filter((series) => series.points.length > 0),
)
const hasChartData = computed(() => chartSeries.value.length > 0)

const chartCategories = computed<string[]>(() => {
  const seen = new Set<string>()
  const labels: string[] = []
  for (const series of chartSeries.value) {
    for (const point of series.points) {
      if (!seen.has(point.label)) {
        seen.add(point.label)
        labels.push(point.label)
      }
    }
  }
  return labels
})

const chartLookups = computed(() => chartSeries.value.map((series) => {
  const map = new Map<string, number>()
  for (const point of series.points) map.set(point.label, point.value)
  return map
}))

const chartValues = computed<number[][]>(() =>
  chartSeries.value.map((_series, seriesIndex) =>
    chartCategories.value.map((label) => {
      const lookup = chartLookups.value[seriesIndex]
      const value = lookup ? lookup.get(label) : undefined
      return typeof value === 'number' ? value : 0
    }),
  ),
)

const chartScale = computed(() => {
  let min = 0
  let max = 0
  for (const series of chartSeries.value) {
    for (const point of series.points) {
      if (point.value < min) min = point.value
      if (point.value > max) max = point.value
    }
  }
  return niceScale(min, max)
})

function yPos(value: number): number {
  const scale = chartScale.value
  const span = scale.max - scale.min || 1
  return PLOT_BOTTOM - ((value - scale.min) / span) * PLOT_H
}

const chartZeroY = computed(() => yPos(0))

interface AxisTick {
  y: number
  label: string
}

const chartTicks = computed<AxisTick[]>(() =>
  chartScale.value.ticks.map((tick) => ({ y: yPos(tick), label: formatChartValue(tick) })),
)

const chartBand = computed(() => PLOT_W / Math.max(chartCategories.value.length, 1))

const chartXLabels = computed(() => {
  const band = chartBand.value
  const maxChars = Math.max(2, Math.floor((band - 4) / 11))
  return chartCategories.value.map((label, index) => ({
    x: PAD_L + band * index + band / 2,
    y: PLOT_BOTTOM + 18,
    text: truncateLabel(label, maxChars),
    full: label,
  }))
})

interface BarShape {
  x: number
  y: number
  w: number
  h: number
  color: string
  title: string
  label: string
  labelX: number
  labelY: number
  showLabel: boolean
}

const barShapes = computed<BarShape[]>(() => {
  const series = chartSeries.value
  const categories = chartCategories.value
  const count = categories.length
  const seriesCount = series.length
  if (!count || !seriesCount) return []
  const band = chartBand.value
  const groupWidth = band * 0.72
  const slotWidth = groupWidth / seriesCount
  const barWidth = Math.max(1, slotWidth - 1)
  const zeroY = chartZeroY.value
  const showLabels = barWidth >= 20 && count * seriesCount <= 40
  const shapes: BarShape[] = []
  for (let ci = 0; ci < count; ci++) {
    const groupStart = PAD_L + band * ci + (band - groupWidth) / 2
    for (let si = 0; si < seriesCount; si++) {
      const value = chartValues.value[si][ci]
      const valueY = yPos(value)
      const x = groupStart + si * slotWidth + 0.5
      shapes.push({
        x,
        y: Math.min(zeroY, valueY),
        w: barWidth,
        h: Math.abs(zeroY - valueY),
        color: series[si].color,
        title: series[si].name + ' · ' + categories[ci] + '：' + formatChartValue(value) + chartUnit.value,
        label: formatChartValue(value) + chartUnit.value,
        labelX: x + barWidth / 2,
        labelY: value >= 0 ? valueY - 4 : valueY + 12,
        showLabel: showLabels,
      })
    }
  }
  return shapes
})

interface LineDot {
  cx: number
  cy: number
  color: string
  title: string
}

interface LineShape {
  color: string
  name: string
  points: string
  dots: LineDot[]
}

const lineShapes = computed<LineShape[]>(() => {
  const band = chartBand.value
  const categories = chartCategories.value
  return chartSeries.value.map((series, si) => {
    const dots: LineDot[] = categories.map((label, ci) => {
      const value = chartValues.value[si][ci]
      return {
        cx: PAD_L + band * ci + band / 2,
        cy: yPos(value),
        color: series.color,
        title: series.name + ' · ' + label + '：' + formatChartValue(value) + chartUnit.value,
      }
    })
    return {
      color: series.color,
      name: series.name,
      points: dots.map((dot) => dot.cx + ',' + dot.cy).join(' '),
      dots,
    }
  })
})

interface PieSlice {
  label: string
  value: number
  color: string
  pctText: string
  d: string
  labelX: number
  labelY: number
  showLabel: boolean
  title: string
  isFull: boolean
}

const pieSlices = computed<PieSlice[]>(() => {
  const first = chartSeries.value[0]
  if (!first) return []
  const positive = first.points.filter((point) => point.value > 0)
  if (!positive.length) return []
  let picked: ChartPoint[]
  if (positive.length > 8) {
    const head = positive.slice(0, 7)
    const rest = positive.slice(7)
    const restValue = rest.reduce((sum, point) => sum + point.value, 0)
    picked = head.concat([{ label: '其他', value: restValue }])
  } else {
    picked = positive.slice()
  }
  const total = picked.reduce((sum, point) => sum + point.value, 0)
  if (!(total > 0)) return []
  const slices: PieSlice[] = []
  let angle = -Math.PI / 2
  picked.forEach((point, index) => {
    const fraction = point.value / total
    const sweep = fraction * Math.PI * 2
    const start = angle
    const end = angle + sweep
    const pct = fraction * 100
    const color = CHART_PALETTE[index % CHART_PALETTE.length]
    let d = ''
    if (picked.length > 1) {
      const x1 = PIE_CX + PIE_R * Math.cos(start)
      const y1 = PIE_CY + PIE_R * Math.sin(start)
      const x2 = PIE_CX + PIE_R * Math.cos(end)
      const y2 = PIE_CY + PIE_R * Math.sin(end)
      const largeArc = sweep > Math.PI ? 1 : 0
      d =
        'M ' + PIE_CX + ' ' + PIE_CY +
        ' L ' + x1.toFixed(2) + ' ' + y1.toFixed(2) +
        ' A ' + PIE_R + ' ' + PIE_R + ' 0 ' + largeArc + ' 1 ' + x2.toFixed(2) + ' ' + y2.toFixed(2) + ' Z'
    }
    const mid = start + sweep / 2
    const labelRadius = PIE_R * 0.62
    slices.push({
      label: point.label,
      value: point.value,
      color,
      pctText: formatPercent(pct),
      d,
      labelX: PIE_CX + labelRadius * Math.cos(mid),
      labelY: PIE_CY + labelRadius * Math.sin(mid),
      showLabel: pct >= 6,
      title: point.label + '：' + formatChartValue(point.value) + chartUnit.value + '（' + formatPercent(pct) + '）',
      isFull: picked.length === 1,
    })
    angle = end
  })
  return slices
})

const chartEmpty = computed(() => {
  if (!hasChartData.value) return true
  if (chartType.value === 'pie') return pieSlices.value.length === 0
  return chartCategories.value.length === 0
})
const chartAllZeroNote = computed(() => {
  if (chartType.value === 'pie') return false
  if (!hasChartData.value) return false
  return chartSeries.value.every((series) => series.points.every((point) => point.value === 0))
})
const chartTitle = computed(() => asText(props.block && props.block.meta && props.block.meta.title).trim() || '数据图表')
const chartAria = computed(() => {
  const typeLabel = chartType.value === 'pie' ? '饼图' : chartType.value === 'line' ? '折线图' : '柱状图'
  const count = chartType.value === 'pie' ? pieSlices.value.length : chartCategories.value.length
  const seriesLabel = chartType.value === 'pie' ? '' : '，' + chartSeries.value.length + ' 个系列'
  return chartTitle.value + '：' + typeLabel + '，' + count + ' 项' + seriesLabel
})
</script>

<template>
  <BlockShell :block="block">
    <!-- metrics -->
    <div v-if="blockType === 'metrics'" class="data-metrics">
      <template v-if="metricItems.length">
        <div class="metric-grid">
          <div v-for="(item, i) in metricItems" :key="i" class="metric" :class="'metric--' + item.tone">
            <div class="metric__label">{{ item.label }}</div>
            <div class="metric__value-row">
              <span class="metric__value">{{ item.value }}</span>
              <span v-if="item.unit" class="metric__unit">{{ item.unit }}</span>
            </div>
            <div v-if="item.detail" class="metric__detail">{{ item.detail }}</div>
          </div>
        </div>
        <p v-if="metricNote" class="data-note">{{ metricNote }}</p>
      </template>
      <p v-else class="blk-empty">暂无数据</p>
    </div>

    <!-- table / compare-table -->
    <div v-else-if="isTableType" class="data-table-wrap">
      <p v-if="tableCaption" class="data-table__caption">{{ tableCaption }}</p>
      <div v-if="tableColumns.length" class="data-table__scroll">
        <table class="data-table" :class="{ 'data-table--compare': blockType === 'compare-table' }">
          <thead>
            <tr>
              <th
                v-for="(col, ci) in tableColumns"
                :key="ci"
                scope="col"
                :class="['data-table__th', 'align-' + col.align, { 'is-highlight': col.highlight }]"
              >{{ col.label }}</th>
            </tr>
          </thead>
          <tbody>
            <template v-if="tableRows.length">
              <tr v-for="(row, ri) in tableRows" :key="ri" class="data-table__row">
                <td
                  v-for="(cell, ci) in row"
                  :key="ci"
                  :class="['data-table__td', 'align-' + tableColumns[ci].align, { 'is-highlight': tableColumns[ci].highlight, 'is-numeric': tableColumns[ci].align === 'right' }]"
                >{{ cell }}</td>
              </tr>
            </template>
            <tr v-else>
              <td :colspan="tableColumns.length" class="data-table__empty">暂无数据</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else class="blk-empty">暂无数据</p>
      <p v-if="tableSource" class="data-table__source">来源：{{ tableSource }}</p>
    </div>

    <!-- chart -->
    <div v-else-if="blockType === 'chart'" class="chart">
      <template v-if="!chartEmpty">
        <ul v-if="chartType !== 'pie'" class="chart-legend" aria-label="图例">
          <li v-for="(series, si) in chartSeries" :key="si" class="chart-legend__item">
            <span class="chart-legend__dot" :style="{ backgroundColor: series.color }" aria-hidden="true"></span>
            <span class="chart-legend__name">{{ series.name }}</span>
          </li>
        </ul>

        <!-- bar / line -->
        <svg
          v-if="chartType !== 'pie'"
          class="chart-svg"
          viewBox="0 0 640 260"
          preserveAspectRatio="xMidYMid meet"
          role="img"
          :aria-label="chartAria"
        >
          <title>{{ chartAria }}</title>
          <text v-if="chartUnit" class="chart-axis-title" x="52" y="14">单位：{{ chartUnit }}</text>
          <g v-for="(tick, ti) in chartTicks" :key="'tick-' + ti">
            <line class="chart-grid" :x1="PAD_L" :x2="PAD_L + PLOT_W" :y1="tick.y" :y2="tick.y" />
            <text class="chart-tick" :x="PAD_L - 8" :y="tick.y + 4" text-anchor="end">{{ tick.label }}</text>
          </g>
          <line class="chart-axis" :x1="PAD_L" :y1="PAD_T" :x2="PAD_L" :y2="PLOT_BOTTOM" />
          <line class="chart-axis" :x1="PAD_L" :y1="chartZeroY" :x2="PAD_L + PLOT_W" :y2="chartZeroY" />
          <g v-for="(lab, li) in chartXLabels" :key="'x-' + li">
            <text class="chart-tick" :x="lab.x" :y="lab.y" text-anchor="middle">{{ lab.text }}</text>
            <title>{{ lab.full }}</title>
          </g>

          <template v-if="chartType === 'bar'">
            <g v-for="(bar, bi) in barShapes" :key="'bar-' + bi">
              <rect :x="bar.x" :y="bar.y" :width="bar.w" :height="bar.h" :fill="bar.color" rx="2" />
              <text
                v-if="bar.showLabel && bar.h > 0"
                class="chart-value"
                :x="bar.labelX"
                :y="bar.labelY"
                text-anchor="middle"
              >{{ bar.label }}</text>
              <title>{{ bar.title }}</title>
            </g>
          </template>
          <template v-else>
            <g v-for="(line, li) in lineShapes" :key="'line-' + li">
              <polyline
                :points="line.points"
                fill="none"
                :stroke="line.color"
                stroke-width="2"
                stroke-linejoin="round"
                stroke-linecap="round"
              />
              <g v-for="(dot, di) in line.dots" :key="'dot-' + di">
                <circle :cx="dot.cx" :cy="dot.cy" r="10" fill="rgba(0,0,0,0)" />
                <circle :cx="dot.cx" :cy="dot.cy" r="3.5" :fill="dot.color" stroke="#ffffff" stroke-width="1.5" />
                <title>{{ dot.title }}</title>
              </g>
            </g>
          </template>
        </svg>

        <!-- pie -->
        <svg
          v-else
          class="chart-svg"
          viewBox="0 0 640 260"
          preserveAspectRatio="xMidYMid meet"
          role="img"
          :aria-label="chartAria"
        >
          <title>{{ chartAria }}</title>
          <template v-for="(slice, si) in pieSlices" :key="'slice-' + si">
            <circle v-if="slice.isFull" :cx="PIE_CX" :cy="PIE_CY" :r="PIE_R" :fill="slice.color">
              <title>{{ slice.title }}</title>
            </circle>
            <path v-else :d="slice.d" :fill="slice.color" stroke="#ffffff" stroke-width="1.5">
              <title>{{ slice.title }}</title>
            </path>
          </template>
          <template v-for="(slice, si) in pieSlices" :key="'pct-' + si">
            <text
              v-if="slice.showLabel"
              class="chart-pie-label"
              :x="slice.labelX"
              :y="slice.labelY"
              text-anchor="middle"
              dominant-baseline="middle"
            >{{ slice.pctText }}</text>
          </template>
        </svg>

        <ul v-if="chartType === 'pie'" class="chart-legend chart-legend--pie" aria-label="图例">
          <li v-for="(slice, si) in pieSlices" :key="'pl-' + si" class="chart-legend__item">
            <span class="chart-legend__dot" :style="{ backgroundColor: slice.color }" aria-hidden="true"></span>
            <span class="chart-legend__name">{{ slice.label }}</span>
            <span class="chart-legend__pct">{{ slice.pctText }}</span>
            <span class="chart-legend__val">{{ formatChartValue(slice.value) }}{{ chartUnit }}</span>
          </li>
        </ul>
        <p v-if="chartAllZeroNote" class="chart-note">数值均为 0</p>
      </template>
      <p v-else class="blk-empty">暂无数据</p>
      <p v-if="chartCaption" class="data-note">{{ chartCaption }}</p>
    </div>

    <p v-else class="blk-empty">暂不支持的内容</p>
  </BlockShell>
</template>

<style scoped>
.blk-empty {
  margin: 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--m-muted, #6b7280);
}

/* ---------- metrics ---------- */
.metric-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 10px;
}
.metric {
  position: relative;
  min-width: 0;
  padding: 10px 12px 10px 15px;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 10px;
  background: var(--m-bg, #fff);
  overflow: hidden;
}
.metric::before {
  content: '';
  position: absolute;
  left: 0;
  top: 0;
  bottom: 0;
  width: 3px;
  background: var(--m-border, #e5e7eb);
}
.metric--positive::before { background: var(--m-positive, #15803d); }
.metric--warning::before { background: var(--m-warning, #b45309); }
.metric--critical::before { background: var(--m-danger, #dc2626); }
.metric--info::before { background: var(--m-primary, #2563eb); }
.metric__label {
  font-size: 12px;
  line-height: 1.5;
  color: var(--m-muted, #6b7280);
  overflow-wrap: anywhere;
}
.metric__value-row {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 4px;
  margin-top: 2px;
}
.metric__value {
  font-size: 24px;
  line-height: 1.25;
  font-weight: 600;
  letter-spacing: -0.01em;
  color: var(--m-text, #111827);
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;
}
.metric--positive .metric__value { color: var(--m-positive, #15803d); }
.metric--warning .metric__value { color: var(--m-warning, #b45309); }
.metric--critical .metric__value { color: var(--m-danger, #dc2626); }
.metric--info .metric__value { color: var(--m-primary, #2563eb); }
.metric__unit {
  font-size: 12px;
  color: var(--m-muted, #6b7280);
}
.metric__detail {
  margin-top: 4px;
  font-size: 12px;
  line-height: 1.5;
  color: var(--m-muted, #6b7280);
  overflow-wrap: anywhere;
}
.data-note {
  margin: 8px 0 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--m-muted, #6b7280);
}

/* ---------- table ---------- */
.data-table-wrap {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}
.data-table__caption {
  margin: 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--m-muted, #6b7280);
}
.data-table__scroll {
  overflow-x: auto;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 10px;
  background: var(--m-bg, #fff);
  -webkit-overflow-scrolling: touch;
}
.data-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
  line-height: 1.55;
  color: var(--m-text, #111827);
}
.data-table__th {
  padding: 8px 12px;
  font-weight: 600;
  font-size: 12px;
  text-align: left;
  white-space: nowrap;
  color: var(--m-muted, #6b7280);
  background: var(--m-bg-soft, #f9fafb);
  border-bottom: 1px solid var(--m-border, #e5e7eb);
}
.data-table__td {
  padding: 8px 12px;
  border-bottom: 1px solid var(--m-border, #e5e7eb);
  vertical-align: top;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.data-table__row:last-child .data-table__td { border-bottom: none; }
.data-table__row:nth-child(even) { background: var(--m-bg-soft, #f9fafb); }
.data-table .align-left { text-align: left; }
.data-table .align-center { text-align: center; }
.data-table .align-right {
  text-align: right;
  font-variant-numeric: tabular-nums;
}
.data-table__th.is-highlight {
  background: var(--m-primary-soft, #dbeafe);
  color: var(--m-primary, #2563eb);
}
.data-table__td.is-highlight { background: var(--m-primary-soft, #eff6ff); }
.data-table__empty {
  padding: 18px 12px;
  text-align: center;
  font-size: 13px;
  color: var(--m-muted, #6b7280);
}
.data-table__source {
  margin: 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--m-muted, #6b7280);
  overflow-wrap: anywhere;
}

/* ---------- chart ---------- */
.chart {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
}
.chart-svg {
  display: block;
  width: 100%;
  max-width: 100%;
  height: auto;
  overflow: visible;
}
.chart-grid {
  stroke: var(--m-border, #e5e7eb);
  stroke-width: 1;
  stroke-dasharray: 3 3;
}
.chart-axis {
  stroke: var(--m-border, #cbd5e1);
  stroke-width: 1;
}
.chart-tick {
  font-size: 11px;
  fill: var(--m-muted, #6b7280);
}
.chart-axis-title {
  font-size: 11px;
  fill: var(--m-muted, #6b7280);
}
.chart-value {
  font-size: 10px;
  font-weight: 500;
  fill: var(--m-text, #111827);
}
.chart-pie-label {
  font-size: 11px;
  font-weight: 600;
  fill: #ffffff;
  pointer-events: none;
}
.chart-legend {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 14px;
  margin: 0;
  padding: 0;
  list-style: none;
  font-size: 12px;
  line-height: 1.5;
  color: var(--m-text, #111827);
}
.chart-legend__item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}
.chart-legend__dot {
  flex: 0 0 auto;
  width: 10px;
  height: 10px;
  border-radius: 3px;
}
.chart-legend__name {
  overflow-wrap: anywhere;
}
.chart-legend--pie {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
  gap: 6px 16px;
}
.chart-legend--pie .chart-legend__item {
  display: flex;
  gap: 6px;
}
.chart-legend--pie .chart-legend__name {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.chart-legend__pct {
  flex: 0 0 auto;
  color: var(--m-text, #111827);
  font-variant-numeric: tabular-nums;
}
.chart-legend__val {
  flex: 0 0 auto;
  color: var(--m-muted, #6b7280);
  font-variant-numeric: tabular-nums;
}
.chart-note {
  margin: 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--m-muted, #6b7280);
}
</style>
