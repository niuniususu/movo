<script setup lang="ts">
/**
 * ItineraryPlanBlock — inline preview card for the `itinerary-plan` block.
 *
 * The full plan (daily schedule, route, practical info, confirm-or-revise
 * feedback and the manual editor) lives in the right-side drawer
 * (ItineraryPlanDrawer). The conversation card must still be informative on its
 * own: it shows the trip title, key facts and a compact day-by-day preview, and
 * clicking the preview or the button opens the complete plan for confirmation.
 */
import { computed } from 'vue'
import type { BlockAction, BlockEnvelope } from '../../blocks/types'
import { asArray, asRecord, asString, isRecord } from './blockForm'
import BlockShell from './BlockShell.vue'

const props = defineProps<{ block: BlockEnvelope }>()

const emit = defineEmits<{
  (e: 'action', action: BlockAction): void
}>()

const payload = computed(() => asRecord(props.block && props.block.payload))
const plan = computed(() => asRecord(payload.value.plan))
const meta = computed(() => asRecord(props.block && props.block.meta))
const response = computed(() => asRecord(props.block && props.block.response))
const state = computed(() => asString(props.block && props.block.state).trim().toLowerCase() || 'pending')
const actionKey = computed(() => asString(response.value.actionKey).trim())

const trip = computed(() => {
  const own = asRecord(payload.value.trip)
  if (Object.keys(own).length) return own
  const nested = asRecord(plan.value.trip)
  if (Object.keys(nested).length) return nested
  return asRecord(payload.value.tripInfo)
})

const days = computed(() => asArray(plan.value.days).filter(isRecord))
const itemCount = computed(() => days.value.reduce((total, day) => total + asArray(day.items).filter(isRecord).length, 0))

const heroTitle = computed(() => {
  const value = asString(payload.value.title).trim() || asString(plan.value.title).trim()
  return value && value !== asString(meta.value.title).trim() ? value : ''
})
const lead = computed(() => {
  const value = asString(payload.value.subtitle).trim() || asString(plan.value.subtitle).trim() || asString(plan.value.summary).trim()
  return value && value !== asString(meta.value.subtitle).trim() ? value : ''
})
const feedback = computed(() => {
  const direct = asString(response.value.feedback).trim()
  if (direct) return direct
  return asString(asRecord(response.value.values).feedback).trim()
})

const facts = computed<{ label: string; value: string }[]>(() => {
  const out: { label: string; value: string }[] = []
  const push = (label: string, raw: unknown): void => {
    const value = asString(raw).trim()
    if (value) out.push({ label, value })
  }
  const t = trip.value
  push('目的地', t.destination)
  const dateRange = asString(t.dateRange).trim() || [asString(t.startDate).trim(), asString(t.endDate).trim()].filter(Boolean).join(' – ')
  if (dateRange && dateRange !== '-') push('日期', dateRange)
  push('出发地', t.origin)
  if (days.value.length > 0) out.push({ label: '行程', value: `${days.value.length} 天 · ${itemCount.value} 项安排` })
  else push('天数', t.days)
  push('人数', t.travelers)
  push('预算', t.budget || plan.value.budget)
  push('节奏', t.pace || plan.value.pace)
  push('交通', t.transport)
  return out
})

const route = computed(() =>
  asArray(plan.value.route).filter(isRecord).map((r) => asString(r.name).trim()).filter(Boolean),
)
const MAX_PREVIEW_DAYS = 5
const MAX_PREVIEW_ITEMS = 3
const ITEM_KIND_LABEL: Record<string, string> = {
  traffic: '交通', spot: '景点', food: '美食', stay: '住宿', show: '演出', tip: '贴士', other: '安排',
}
function cleanDayTitle(day: Record<string, any>): string {
  const raw = asString(day.title).trim()
  const fromParts = [asString(day.city).trim(), asString(day.theme).trim()].filter(Boolean).join(' · ')
  const value = raw || fromParts
  if (!value) return '行程安排'
  return value.replace(/^day\s*\d+\s*[·:：\-—]?\s*/i, '').trim() || value
}
const visibleDays = computed(() => days.value.slice(0, MAX_PREVIEW_DAYS).map((day, index) => {
  const items = asArray(day.items).filter(isRecord)
  const dayNumber = asString(day.day).trim() || String(index + 1)
  const previewItems = items.map((item) => {
    const kind = asString(item.kind).trim().toLowerCase()
    return {
      label: ITEM_KIND_LABEL[kind] || '安排',
      title: asString(item.title).trim() || asString(item.name).trim()
        || asString(item.detail).trim() || asString(item.note).trim(),
      time: asString(item.time).trim(),
    }
  }).filter((item) => item.title)
  return {
    key: asString(day.date).trim() || String(index),
    label: `第 ${dayNumber} 天`,
    date: asString(day.date).trim(),
    title: cleanDayTitle(day),
    items: items.length,
    previewItems: previewItems.slice(0, MAX_PREVIEW_ITEMS),
    moreItems: Math.max(0, previewItems.length - MAX_PREVIEW_ITEMS),
  }
}))
const hiddenDays = computed(() => Math.max(0, days.value.length - MAX_PREVIEW_DAYS))

const openLabel = computed(() => {
  if (state.value === 'pending') return '查看行程规划'
  if ((state.value === 'submitted' || state.value === 'done') && actionKey.value !== 'revise') return '修改行程'
  return '查看行程规划'
})

function onOpen(): void {
  emit('action', { key: 'open-drawer', label: openLabel.value, kind: 'open_panel' })
}
</script>

<template>
  <BlockShell :block="block">
    <div
      class="plan-preview"
      data-itinerary-plan-ref
      :data-plan-ref-state="state"
      :data-plan-ref-action="actionKey"
      @click="onOpen"
    >
      <template v-if="days.length || facts.length || heroTitle || lead">
        <div v-if="heroTitle || lead" class="plan-preview__head">
          <p v-if="heroTitle" class="plan-preview__title">{{ heroTitle }}</p>
          <p v-if="lead" class="plan-preview__lead">{{ lead }}</p>
        </div>

        <dl v-if="facts.length" class="plan-preview__facts" aria-label="行程概览">
          <div v-for="fact in facts" :key="fact.label" class="plan-preview__fact">
            <dt>{{ fact.label }}</dt>
            <dd>{{ fact.value }}</dd>
          </div>
        </dl>

        <p v-if="route.length" class="plan-preview__route" data-plan-ref-route>
          <span class="plan-preview__route-label">路线</span>
          <span>{{ route.join(' → ') }}</span>
        </p>

        <ol v-if="visibleDays.length" class="plan-preview__days" data-plan-ref-days>
          <li v-for="day in visibleDays" :key="day.key" class="plan-preview__day">
            <span class="plan-preview__day-aside">
              <span class="plan-preview__day-label">{{ day.label }}</span>
              <span v-if="day.date" class="plan-preview__day-date">{{ day.date }}</span>
            </span>
            <span class="plan-preview__day-body">
              <span class="plan-preview__day-title">{{ day.title }}</span>
              <ul v-if="day.previewItems.length" class="plan-preview__items">
                <li v-for="(it, i) in day.previewItems" :key="i" class="plan-preview__item">
                  <span class="plan-preview__item-kind">{{ it.label }}</span>
                  <span class="plan-preview__item-title">{{ it.time ? it.time + ' ' : '' }}{{ it.title }}</span>
                </li>
              </ul>
              <span v-if="day.moreItems" class="plan-preview__day-meta">还有 {{ day.moreItems }} 项安排</span>
            </span>
          </li>
        </ol>

        <p v-if="feedback" class="plan-preview__feedback" data-plan-ref-feedback>修改意见：{{ feedback }}</p>

        <p class="plan-preview__more" data-plan-ref-more>
          {{ hiddenDays ? `还有 ${hiddenDays} 天未展开，` : '' }}点击查看完整行程（逐日安排、交通、预算与注意事项）
        </p>
      </template>
      <ol v-else class="plan-ref__steps" aria-label="行程规划流程" data-plan-ref-steps>
        <li class="plan-ref__step"><span class="plan-ref__step-num" aria-hidden="true">1</span><span class="plan-ref__step-title">{{ asString(payload.planLabel).trim() || '行程规划' }}</span></li>
        <li class="plan-ref__step"><span class="plan-ref__step-num" aria-hidden="true">2</span><span class="plan-ref__step-title">{{ asString(payload.confirmLabelStep).trim() || '确认并生成路书' }}</span></li>
      </ol>
    </div>

    <template #footer>
      <button
        type="button"
        class="movo-block-btn movo-block-btn--primary plan-ref__open"
        data-plan-open
        @click="onOpen"
      >{{ openLabel }}</button>
    </template>
  </BlockShell>
</template>

<style scoped>
.plan-preview {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
  cursor: pointer;
}
.plan-preview__head { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
.plan-preview__title { margin: 0; font-size: 15px; font-weight: 600; line-height: 1.5; color: var(--m-text, #111827); }
.plan-preview__lead { margin: 0; font-size: 13px; line-height: 1.55; color: var(--m-muted, #6b7280); }
.plan-preview__facts {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
  gap: 6px 18px;
  margin: 0;
  padding: 10px 12px;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: var(--m-radius-sm, 8px);
  background: var(--m-bg-subtle, #f9fafb);
}
.plan-preview__fact { display: flex; gap: 6px; min-width: 0; font-size: 13px; line-height: 1.55; }
.plan-preview__fact dt { flex: none; color: var(--m-muted, #6b7280); }
.plan-preview__fact dd { margin: 0; min-width: 0; color: var(--m-text, #111827); overflow-wrap: anywhere; }
.plan-preview__route { display: flex; gap: 8px; margin: 0; font-size: 13px; line-height: 1.55; color: var(--m-text, #111827); }
.plan-preview__route-label { flex: none; color: var(--m-muted, #6b7280); }
.plan-preview__days { display: flex; flex-direction: column; gap: 6px; margin: 0; padding: 0; list-style: none; }
.plan-preview__day { display: flex; align-items: flex-start; gap: 10px; min-width: 0; padding: 9px 12px; border: 1px solid var(--m-border, #e5e7eb); border-radius: var(--m-radius-sm, 8px); background: var(--m-bg, #fff); }
.plan-preview__day-label { flex: none; padding: 1px 7px; border-radius: 999px; background: var(--m-primary-soft, rgba(37, 99, 235, 0.1)); color: var(--m-primary, #2563eb); font-size: 12px; font-weight: 600; line-height: 1.6; }
.plan-preview__day-aside { display: flex; flex-direction: column; align-items: flex-start; gap: 3px; flex: none; min-width: 62px; }
.plan-preview__day-date { font-size: 11px; line-height: 1.3; color: var(--m-muted, #6b7280); white-space: nowrap; }
.plan-preview__day-body { display: flex; flex-direction: column; gap: 4px; min-width: 0; flex: 1; }
.plan-preview__day-title { font-size: 13.5px; font-weight: 600; line-height: 1.5; color: var(--m-text, #111827); overflow-wrap: anywhere; }
.plan-preview__items { display: flex; flex-direction: column; gap: 3px; margin: 0; padding: 0; list-style: none; }
.plan-preview__item { display: flex; align-items: flex-start; gap: 6px; min-width: 0; font-size: 12.5px; line-height: 1.55; color: var(--m-text, #374151); }
.plan-preview__item-kind { flex: none; padding: 0 5px; border-radius: 4px; background: var(--m-bg-subtle, #f3f4f6); color: var(--m-muted, #6b7280); font-size: 11px; line-height: 1.65; }
.plan-preview__item-title { min-width: 0; overflow-wrap: anywhere; }
.plan-preview__day-meta { font-size: 12px; line-height: 1.45; color: var(--m-muted, #6b7280); }
.plan-preview__feedback { margin: 0; padding: 7px 10px; border-radius: var(--m-radius-sm, 8px); background: var(--m-warning-soft, #fffbeb); border: 1px solid var(--m-warning-border, #fde68a); font-size: 13px; line-height: 1.55; color: var(--m-text, #111827); white-space: pre-wrap; word-break: break-word; }
.plan-preview__more { margin: 0; font-size: 12px; line-height: 1.5; color: var(--m-primary, #2563eb); }
.plan-ref__steps { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 8px; margin: 0; padding: 0; list-style: none; }
.plan-ref__step { display: inline-flex; align-items: center; gap: 6px; min-width: 0; font-size: 13px; font-weight: 600; line-height: 1.5; color: var(--m-text, #111827); }
.plan-ref__step-num { flex: none; width: 20px; height: 20px; display: inline-flex; align-items: center; justify-content: center; border-radius: 999px; background: var(--m-primary-soft, rgba(37, 99, 235, 0.1)); color: var(--m-primary, #2563eb); font-size: 11.5px; font-weight: 700; line-height: 1; }
.plan-ref__open { min-width: 108px; }
</style>
