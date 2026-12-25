<script setup lang="ts">
// A2UI BarChart — pure SVG (grouped / stacked, vertical / horizontal), themed
// with the --a2-* variables that derive from MOVO's --mv-* tokens.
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
  horizontal?: boolean
  stacked?: boolean
  locale?: string
}>(), {
  caption: '',
  valueSuffix: '',
  height: 260,
  showValues: false,
  horizontal: false,
  stacked: false,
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
const pad = computed(() => (props.horizontal ? { l: 96, r: 30, t: 14, b: 36 } : { l: 56, r: 18, t: 24, b: 36 }))
const plotW = computed(() => W.value - pad.value.l - pad.value.r)
const plotH = computed(() => H.value - pad.value.t - pad.value.b)
const count = computed(() => Math.max(1, props.categories.length))
const legendVisible = computed(() => props.showLegend ?? props.series.length > 1)

function valueAt(seriesIndex: number, categoryIndex: number): number | null {
  const v = props.series[seriesIndex]?.values?.[categoryIndex]
  return typeof v === 'number' && Number.isFinite(v) ? v : null
}

const domain = computed(() => {
  const values: number[] = []
  if (props.stacked) {
    for (let i = 0; i < props.categories.length; i++) {
      let pos = 0
      let neg = 0
      for (let s = 0; s < props.series.length; s++) {
        const v = valueAt(s, i)
        if (v === null) continue
        if (v >= 0) pos += v
        else neg += v
      }
      values.push(pos, neg)
    }
  } else {
    for (let s = 0; s < props.series.length; s++) {
      for (let i = 0; i < props.categories.length; i++) {
        const v = valueAt(s, i)
        if (v !== null) values.push(v)
      }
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

function pos(value: number): number {
  const ratio = (value - domain.value.min) / span.value
  return props.horizontal ? pad.value.l + plotW.value * ratio : pad.value.t + plotH.value * (1 - ratio)
}

const zeroPos = computed(() => pos(clamp(0, domain.value.min, domain.value.max)))

interface BarRect {
  key: string
  x: number
  y: number
  w: number
  h: number
  color: string
  rx: number
  value: number
}

const bars = computed<BarRect[]>(() => {
  const out: BarRect[] = []
  const n = count.value
  const seriesCount = props.series.length
  if (seriesCount === 0 || props.categories.length === 0) return out
  const band = (props.horizontal ? plotH.value : plotW.value) / n
  const groupSize = Math.min(band * 0.72, 96)

  if (!props.horizontal) {
    for (let i = 0; i < n; i++) {
      if (props.stacked) {
        let posCum = 0
        let negCum = 0
        const x = pad.value.l + band * i + (band - groupSize) / 2
        for (let s = 0; s < seriesCount; s++) {
          const v = valueAt(s, i)
          if (v === null || v === 0) continue
          const base = v >= 0 ? posCum : negCum
          const top = base + v
          if (v >= 0) posCum = top
          else negCum = top
          const a = pos(base)
          const b = pos(top)
          out.push({ key: `b-${i}-${s}`, x, y: Math.min(a, b), w: groupSize, h: Math.max(1, Math.abs(b - a)), color: props.series[s].color, rx: 2, value: v })
        }
      } else {
        const barW = groupSize / seriesCount
        const gap = Math.min(4, barW * 0.15)
        for (let s = 0; s < seriesCount; s++) {
          const v = valueAt(s, i)
          if (v === null) continue
          const a = pos(v)
          const x = pad.value.l + band * i + (band - groupSize) / 2 + s * barW + gap / 2
          out.push({
            key: `b-${i}-${s}`,
            x,
            y: Math.min(a, zeroPos.value),
            w: Math.max(1, barW - gap),
            h: Math.max(1, Math.abs(a - zeroPos.value)),
            color: props.series[s].color,
            rx: 3,
            value: v,
          })
        }
      }
    }
  } else {
    for (let i = 0; i < n; i++) {
      if (props.stacked) {
        let posCum = 0
        let negCum = 0
        const y = pad.value.t + band * i + (band - groupSize) / 2
        for (let s = 0; s < seriesCount; s++) {
          const v = valueAt(s, i)
          if (v === null || v === 0) continue
          const base = v >= 0 ? posCum : negCum
          const top = base + v
          if (v >= 0) posCum = top
          else negCum = top
          const a = pos(base)
          const b = pos(top)
          out.push({ key: `b-${i}-${s}`, x: Math.min(a, b), y, w: Math.max(1, Math.abs(b - a)), h: groupSize, color: props.series[s].color, rx: 2, value: v })
        }
      } else {
        const barH = groupSize / seriesCount
        const gap = Math.min(4, barH * 0.15)
        for (let s = 0; s < seriesCount; s++) {
          const v = valueAt(s, i)
          if (v === null) continue
          const a = pos(v)
          const y = pad.value.t + band * i + (band - groupSize) / 2 + s * barH + gap / 2
          out.push({
            key: `b-${i}-${s}`,
            x: Math.min(a, zeroPos.value),
            y,
            w: Math.max(1, Math.abs(a - zeroPos.value)),
            h: Math.max(1, barH - gap),
            color: props.series[s].color,
            rx: 3,
            value: v,
          })
        }
      }
    }
  }
  return out
})

function short(text: string, max = 10): string {
  const chars = [...String(text ?? '')]
  return chars.length > max ? `${chars.slice(0, max - 1).join('')}…` : chars.join('')
}

const valueLabels = computed(() => {
  if (!props.showValues) return []
  return bars.value
    .filter((bar) => (props.horizontal ? bar.w >= 26 : bar.h >= 14))
    .map((bar) => {
      const text = `${formatChartNumber(bar.value, props.locale)}${props.valueSuffix || ''}`
      if (props.horizontal) {
        const negative = bar.value < 0
        return {
          key: bar.key,
          text,
          x: negative ? bar.x - 4 : bar.x + bar.w + 4,
          y: bar.y + bar.h / 2 + 3.5,
          anchor: negative ? 'end' : 'start',
        }
      }
      return { key: bar.key, text, x: bar.x + bar.w / 2, y: bar.y - 4, anchor: 'middle' }
    })
})

const tickItems = computed(() => domain.value.ticks.map((tick) => ({
  key: `t-${tick}`,
  value: tick,
  label: formatChartNumber(tick, props.locale),
  grid: props.horizontal
    ? { x1: pos(tick), y1: pad.value.t, x2: pos(tick), y2: pad.value.t + plotH.value }
    : { x1: pad.value.l, y1: pos(tick), x2: pad.value.l + plotW.value, y2: pos(tick) },
  text: props.horizontal
    ? { x: pos(tick), y: pad.value.t + plotH.value + 18, anchor: 'middle' as const }
    : { x: pad.value.l - 8, y: pos(tick) + 3.5, anchor: 'end' as const },
})))

const categoryLabels = computed(() => {
  const n = count.value
  const step = Math.ceil(n / 12)
  const band = (props.horizontal ? plotH.value : plotW.value) / n
  const items: { key: string; text: string; x: number; y: number; anchor: 'middle' | 'end' }[] = []
  for (let i = 0; i < props.categories.length; i++) {
    if (i % step !== 0) continue
    if (props.horizontal) {
      items.push({
        key: `c-${i}`,
        text: short(props.categories[i], 12),
        x: pad.value.l - 8,
        y: pad.value.t + band * i + band / 2 + 3.5,
        anchor: 'end',
      })
    } else {
      items.push({
        key: `c-${i}`,
        text: short(props.categories[i], 10),
        x: pad.value.l + band * i + band / 2,
        y: pad.value.t + plotH.value + 18,
        anchor: 'middle',
      })
    }
  }
  return items
})

const ariaLabel = computed(() => `柱状图${props.caption ? '：' + props.caption : ''}`)
</script>

<template>
  <figure ref="wrap" class="a2ui-chart">
    <div v-if="legendVisible" class="a2ui-legend">
      <span v-for="(s, i) in series" :key="i" class="a2ui-legend__item">
        <i class="a2ui-swatch" :style="{ background: s.color }" />{{ s.label }}
      </span>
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
          <line :x1="t.grid.x1" :y1="t.grid.y1" :x2="t.grid.x2" :y2="t.grid.y2" class="a2ui-chart-grid__line" />
          <text :x="t.text.x" :y="t.text.y" :text-anchor="t.text.anchor" class="a2ui-axis__tick">{{ t.label }}</text>
        </template>
      </g>
      <line
        v-if="domain.min < 0 && domain.max > 0"
        :x1="horizontal ? zeroPos : pad.l"
        :y1="horizontal ? pad.t : zeroPos"
        :x2="horizontal ? zeroPos : pad.l + plotW"
        :y2="horizontal ? pad.t + plotH : zeroPos"
        class="a2ui-chart-grid__zero"
      />
      <g class="a2ui-bars">
        <rect
          v-for="bar in bars"
          :key="bar.key"
          :x="bar.x"
          :y="bar.y"
          :width="bar.w"
          :height="bar.h"
          :rx="bar.rx"
          :fill="bar.color"
        />
      </g>
      <g v-if="showValues" class="a2ui-values">
        <text v-for="label in valueLabels" :key="label.key" :x="label.x" :y="label.y" :text-anchor="label.anchor" class="a2ui-axis__value">{{ label.text }}</text>
      </g>
      <g class="a2ui-axis">
        <text v-for="label in categoryLabels" :key="label.key" :x="label.x" :y="label.y" :text-anchor="label.anchor" class="a2ui-axis__label">{{ label.text }}</text>
      </g>
    </svg>
    <figcaption v-if="caption" class="a2ui-caption">{{ caption }}</figcaption>
  </figure>
</template>
