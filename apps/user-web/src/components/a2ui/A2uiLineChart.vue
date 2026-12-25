<script setup lang="ts">
// A2UI LineChart — pure SVG line / area chart with null gaps and optional smooth curves.
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { clamp, formatChartNumber, niceScale } from './format'
import type { A2uiChartSeries } from './types'

const props = withDefaults(defineProps<{
  categories: string[]
  series: A2uiChartSeries[]
  caption?: string
  valueSuffix?: string
  yMin?: number
  yMax?: number
  height?: number
  showLegend?: boolean
  showValues?: boolean
  area?: boolean
  showPoints?: boolean
  curve?: 'linear' | 'smooth' | string
  yLabel?: string
  locale?: string
}>(), {
  caption: '',
  valueSuffix: '',
  height: 260,
  showValues: false,
  area: false,
  curve: 'linear',
  yLabel: '',
  locale: 'zh-CN',
})

// The SVG viewBox width follows the real container width so labels stay at
// their intended pixel size inside narrow grids (no downscaling).
const wrap = ref<HTMLElement | null>(null)
const measured = ref(0)
let resizeObserver: ResizeObserver | null = null
onMounted(() => {
  if (wrap.value) {
    measured.value = wrap.value.clientWidth
    if (typeof ResizeObserver !== 'undefined') {
      resizeObserver = new ResizeObserver((entries) => {
        for (const entry of entries) measured.value = entry.contentRect.width
      })
      resizeObserver.observe(wrap.value)
    }
  }
})
onBeforeUnmount(() => {
  resizeObserver?.disconnect()
  resizeObserver = null
})
const W = computed(() => clamp(Math.round(measured.value || 720), 320, 900))
const H = computed(() => clamp(Number.isFinite(props.height) ? props.height : 260, 120, 520))
const pad = computed(() => ({ l: 56, r: 18, t: props.yLabel ? 32 : 22, b: 36 }))
const plotW = computed(() => W.value - pad.value.l - pad.value.r)
const plotH = computed(() => H.value - pad.value.t - pad.value.b)
const count = computed(() => Math.max(1, props.categories.length))
const legendVisible = computed(() => props.showLegend ?? props.series.length > 1)
const pointsVisible = computed(() => props.showPoints ?? props.categories.length <= 16)

function valueAt(seriesIndex: number, categoryIndex: number): number | null {
  const v = props.series[seriesIndex]?.values?.[categoryIndex]
  return typeof v === 'number' && Number.isFinite(v) ? v : null
}

const domain = computed(() => {
  const values: number[] = []
  for (let s = 0; s < props.series.length; s++) {
    for (let i = 0; i < props.categories.length; i++) {
      const v = valueAt(s, i)
      if (v !== null) values.push(v)
    }
  }
  let lo = Math.min(0, ...values)
  let hi = Math.max(0, ...values)
  if (values.length === 0) {
    lo = 0
    hi = 1
  }
  if (typeof props.yMin === 'number' && Number.isFinite(props.yMin)) lo = props.yMin
  if (typeof props.yMax === 'number' && Number.isFinite(props.yMax)) hi = props.yMax
  if (hi <= lo) hi = lo + 1
  const scale = niceScale(lo, hi, 4)
  const min = typeof props.yMin === 'number' && Number.isFinite(props.yMin) ? props.yMin : scale.min
  const max = typeof props.yMax === 'number' && Number.isFinite(props.yMax) ? props.yMax : scale.max
  const ticks = scale.ticks.filter((t) => t >= min - 1e-9 && t <= max + 1e-9)
  if (!ticks.some((t) => Math.abs(t - min) < 1e-9)) ticks.unshift(min)
  if (!ticks.some((t) => Math.abs(t - max) < 1e-9)) ticks.push(max)
  return { min, max: max > min ? max : min + 1, ticks: ticks.sort((a, b) => a - b) }
})
const span = computed(() => domain.value.max - domain.value.min)

function xAt(index: number): number {
  if (count.value <= 1) return pad.value.l + plotW.value / 2
  return pad.value.l + (plotW.value * index) / (count.value - 1)
}

function yAt(value: number): number {
  return pad.value.t + plotH.value * (1 - (value - domain.value.min) / span.value)
}

function short(text: string, max = 10): string {
  const chars = [...String(text ?? '')]
  return chars.length > max ? `${chars.slice(0, max - 1).join('')}…` : chars.join('')
}

interface Segment {
  points: { x: number; y: number; value: number; index: number }[]
  path: string
  areaPath: string
}

function buildPath(points: { x: number; y: number }[], smooth: boolean): string {
  if (points.length === 0) return ''
  if (points.length === 1) return `M ${points[0].x} ${points[0].y}`
  if (!smooth) return points.map((p, i) => `${i === 0 ? 'M' : 'L'} ${p.x.toFixed(2)} ${p.y.toFixed(2)}`).join(' ')
  let d = `M ${points[0].x.toFixed(2)} ${points[0].y.toFixed(2)}`
  for (let i = 0; i < points.length - 1; i++) {
    const p0 = points[i - 1] ?? points[i]
    const p1 = points[i]
    const p2 = points[i + 1]
    const p3 = points[i + 2] ?? p2
    const c1x = p1.x + (p2.x - p0.x) / 6
    const c1y = p1.y + (p2.y - p0.y) / 6
    const c2x = p2.x - (p3.x - p1.x) / 6
    const c2y = p2.y - (p3.y - p1.y) / 6
    d += ` C ${c1x.toFixed(2)} ${c1y.toFixed(2)}, ${c2x.toFixed(2)} ${c2y.toFixed(2)}, ${p2.x.toFixed(2)} ${p2.y.toFixed(2)}`
  }
  return d
}

const lineSeries = computed(() => props.series.map((series, s) => {
  const smooth = props.curve === 'smooth'
  const runs: { x: number; y: number; value: number; index: number }[][] = []
  let current: { x: number; y: number; value: number; index: number }[] = []
  for (let i = 0; i < props.categories.length; i++) {
    const v = valueAt(s, i)
    if (v === null) {
      if (current.length) runs.push(current)
      current = []
      continue
    }
    current.push({ x: xAt(i), y: yAt(v), value: v, index: i })
  }
  if (current.length) runs.push(current)
  const baseline = yAt(clamp(0, domain.value.min, domain.value.max))
  const segments: Segment[] = runs.map((points) => {
    const path = buildPath(points, smooth)
    const areaPath = points.length > 1
      ? `${path} L ${points[points.length - 1].x.toFixed(2)} ${baseline.toFixed(2)} L ${points[0].x.toFixed(2)} ${baseline.toFixed(2)} Z`
      : ''
    return { points, path, areaPath }
  })
  return { key: `s-${s}`, color: series.color, label: series.label, segments }
}))

const tickItems = computed(() => domain.value.ticks.map((tick) => ({
  key: `t-${tick}`,
  label: formatChartNumber(tick, props.locale),
  y: yAt(tick),
})))

const categoryLabels = computed(() => {
  const n = count.value
  const step = Math.ceil(n / 10)
  const items: { key: string; text: string; x: number; y: number }[] = []
  for (let i = 0; i < props.categories.length; i++) {
    if (i % step !== 0 && i !== props.categories.length - 1) continue
    items.push({ key: `c-${i}`, text: short(props.categories[i], 10), x: xAt(i), y: pad.value.t + plotH.value + 18 })
  }
  return items
})

const pointLabels = computed(() => {
  if (!props.showValues) return []
  const out: { key: string; text: string; x: number; y: number }[] = []
  for (let s = 0; s < props.series.length; s++) {
    for (let i = 0; i < props.categories.length; i++) {
      const v = valueAt(s, i)
      if (v === null) continue
      out.push({ key: `p-${s}-${i}`, text: `${formatChartNumber(v, props.locale)}${props.valueSuffix || ''}`, x: xAt(i), y: yAt(v) - 7 })
    }
  }
  return out
})

const ariaLabel = computed(() => `折线图${props.caption ? '：' + props.caption : ''}`)
</script>

<template>
  <figure ref="wrap" class="a2ui-chart">
    <div v-if="legendVisible || yLabel" class="a2ui-chart__meta">
      <span v-if="yLabel" class="a2ui-chart__ylabel">{{ yLabel }}</span>
      <div v-if="legendVisible" class="a2ui-legend">
        <span v-for="(s, i) in series" :key="i" class="a2ui-legend__item">
          <i class="a2ui-swatch a2ui-swatch--line" :style="{ background: s.color }" />{{ s.label }}
        </span>
      </div>
    </div>
    <svg
      class="a2ui-chart__svg"
      :viewBox="`0 0 ${W} ${H}`"
      preserveAspectRatio="xMidYMid meet"
      role="img"
      :aria-label="ariaLabel"
    >
      <g class="a2ui-chart-grid">
        <template v-for="t in tickItems" :key="t.key">
          <line :x1="pad.l" :y1="t.y" :x2="pad.l + plotW" :y2="t.y" class="a2ui-chart-grid__line" />
          <text :x="pad.l - 8" :y="t.y + 3.5" text-anchor="end" class="a2ui-axis__tick">{{ t.label }}</text>
        </template>
      </g>
      <g v-for="line in lineSeries" :key="line.key">
        <template v-for="(segment, si) in line.segments" :key="si">
          <path v-if="area && segment.areaPath" :d="segment.areaPath" :fill="line.color" class="a2ui-area" />
          <path :d="segment.path" fill="none" :stroke="line.color" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" />
        </template>
        <template v-if="pointsVisible">
          <template v-for="(segment, si) in line.segments" :key="`p-${si}`">
            <circle v-for="point in segment.points" :key="point.index" :cx="point.x" :cy="point.y" r="3.5" :fill="line.color" class="a2ui-point" />
          </template>
        </template>
      </g>
      <g v-if="showValues" class="a2ui-values">
        <text v-for="label in pointLabels" :key="label.key" :x="label.x" :y="label.y" text-anchor="middle" class="a2ui-axis__value">{{ label.text }}</text>
      </g>
      <g class="a2ui-axis">
        <text v-for="label in categoryLabels" :key="label.key" :x="label.x" :y="label.y" text-anchor="middle" class="a2ui-axis__label">{{ label.text }}</text>
      </g>
    </svg>
    <figcaption v-if="caption" class="a2ui-caption">{{ caption }}</figcaption>
  </figure>
</template>
