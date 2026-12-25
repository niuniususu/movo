<script setup lang="ts">
// A2UI PieChart — pure SVG pie / donut with an HTML legend.
import { computed } from 'vue'
import { clamp, formatChartNumber, formatPercent } from './format'
import type { A2uiPieSlice } from './types'

const props = withDefaults(defineProps<{
  slices: A2uiPieSlice[]
  caption?: string
  donut?: boolean
  valueSuffix?: string
  height?: number
  showLegend?: boolean
  locale?: string
}>(), {
  caption: '',
  donut: false,
  valueSuffix: '',
  height: 220,
  locale: 'zh-CN',
})

const size = computed(() => clamp(Number.isFinite(props.height) ? props.height : 220, 140, 520))
const radius = computed(() => size.value / 2 - 4)
const innerRadius = computed(() => (props.donut ? radius.value * 0.62 : 0))
const positive = computed(() => props.slices.filter((s) => Number.isFinite(s.value) && s.value > 0))
const total = computed(() => positive.value.reduce((sum, s) => sum + s.value, 0))
const legendVisible = computed(() => props.showLegend ?? true)

interface Arc {
  key: string
  d: string
  color: string
  label: string
  value: number
  percent: string
  full: boolean
}

const polar = (angle: number, r: number) => ({
  x: size.value / 2 + r * Math.cos(angle),
  y: size.value / 2 + r * Math.sin(angle),
})

const arcs = computed<Arc[]>(() => {
  const list = positive.value
  if (total.value <= 0) return []
  const out: Arc[] = []
  let angle = -Math.PI / 2
  for (let i = 0; i < list.length; i++) {
    const slice = list[i]
    const sweep = (slice.value / total.value) * Math.PI * 2
    const start = angle
    const end = angle + sweep
    angle = end
    const outerR = radius.value
    const innerR = innerRadius.value
    let d = ''
    const full = list.length === 1 || sweep >= Math.PI * 2 - 1e-6
    if (full) {
      const mid = start + Math.PI
      const p0 = polar(start, outerR)
      const p1 = polar(mid, outerR)
      if (innerR > 0) {
        const q0 = polar(start, innerR)
        const q1 = polar(mid, innerR)
        d = `M ${p0.x} ${p0.y} A ${outerR} ${outerR} 0 1 1 ${p1.x} ${p1.y} A ${outerR} ${outerR} 0 1 1 ${p0.x} ${p0.y} Z `
          + `M ${q0.x} ${q0.y} A ${innerR} ${innerR} 0 1 0 ${q1.x} ${q1.y} A ${innerR} ${innerR} 0 1 0 ${q0.x} ${q0.y} Z`
      } else {
        d = `M ${p0.x} ${p0.y} A ${outerR} ${outerR} 0 1 1 ${p1.x} ${p1.y} A ${outerR} ${outerR} 0 1 1 ${p0.x} ${p0.y} Z`
      }
    } else {
      const p0 = polar(start, outerR)
      const p1 = polar(end, outerR)
      const large = sweep > Math.PI ? 1 : 0
      if (innerR > 0) {
        const q1 = polar(end, innerR)
        const q0 = polar(start, innerR)
        d = `M ${p0.x} ${p0.y} A ${outerR} ${outerR} 0 ${large} 1 ${p1.x} ${p1.y} L ${q1.x} ${q1.y} A ${innerR} ${innerR} 0 ${large} 0 ${q0.x} ${q0.y} Z`
      } else {
        d = `M ${size.value / 2} ${size.value / 2} L ${p0.x} ${p0.y} A ${outerR} ${outerR} 0 ${large} 1 ${p1.x} ${p1.y} Z`
      }
    }
    out.push({
      key: `slice-${i}`,
      d,
      color: slice.color,
      label: slice.label,
      value: slice.value,
      percent: formatPercent(slice.value / total.value, props.locale, 1),
      full,
    })
  }
  return out
})

const totalText = computed(() => `${formatChartNumber(total.value, props.locale)}${props.valueSuffix || ''}`)
const ariaLabel = computed(() => `${props.donut ? '环形图' : '饼图'}${props.caption ? '：' + props.caption : ''}`)
</script>

<template>
  <figure class="a2ui-chart a2ui-pie">
    <div class="a2ui-pie__row">
      <div class="a2ui-pie__plot" :style="{ width: size + 'px' }">
        <svg
          v-if="arcs.length"
          class="a2ui-chart__svg"
          :viewBox="`0 0 ${size} ${size}`"
          role="img"
          :aria-label="ariaLabel"
        >
          <path
            v-for="arc in arcs"
            :key="arc.key"
            :d="arc.d"
            :fill="arc.color"
            fill-rule="evenodd"
            class="a2ui-pie__slice"
          />
          <template v-if="donut">
            <text :x="size / 2" :y="size / 2 + 2" text-anchor="middle" class="a2ui-pie__total">{{ totalText }}</text>
            <text :x="size / 2" :y="size / 2 + 20" text-anchor="middle" class="a2ui-pie__total-label">{{ locale.startsWith('en') ? 'Total' : '合计' }}</text>
          </template>
        </svg>
        <p v-else class="a2ui-empty">{{ locale.startsWith('en') ? 'No data' : '暂无数据' }}</p>
      </div>
      <ul v-if="legendVisible && arcs.length" class="a2ui-pie__legend">
        <li v-for="arc in arcs" :key="arc.key" class="a2ui-pie__legend-item">
          <i class="a2ui-swatch" :style="{ background: arc.color }" />
          <span class="a2ui-pie__legend-label">{{ arc.label }}</span>
          <span class="a2ui-pie__legend-value">{{ formatChartNumber(arc.value, locale) }}{{ valueSuffix }}</span>
          <span class="a2ui-pie__legend-pct">{{ arc.percent }}</span>
        </li>
      </ul>
    </div>
    <figcaption v-if="caption" class="a2ui-caption">{{ caption }}</figcaption>
  </figure>
</template>
