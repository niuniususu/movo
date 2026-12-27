<script setup lang="ts">
/**
 * ItineraryPlanBlock — inline reference card for the `itinerary-plan` block.
 *
 * The full plan (daily schedule, route, practical info, confirm-or-revise feedback
 * and the manual editor) is too large to live in the chat stream, so it opens in
 * the right-side drawer (ItineraryPlanDrawer). The conversation only keeps this
 * compact reference: plan title, a few trip chips, its current state and a button
 * that emits the standard `open_panel` action. ChatBlocks turns that into a
 * drawer request; the top-right trigger/dropdown is the other entry to the same
 * drawer. Surfaces without ChatBlocks (block gallery) simply receive the action.
 */
import { computed } from 'vue'
import type { BlockAction, BlockEnvelope } from '../../blocks/types'
import { asArray, asRecord, asString, isRecord } from './blockForm'
import BlockShell from './BlockShell.vue'

const props = defineProps<{ block: BlockEnvelope }>()

const emit = defineEmits<{
  (e: 'action', action: BlockAction): void
}>()

interface RefChip { key: string; label: string; value: string }

const payload = computed(() => asRecord(props.block && props.block.payload))
const plan = computed(() => asRecord(payload.value.plan))
const response = computed(() => asRecord(props.block && props.block.response))
const state = computed(() => asString(props.block && props.block.state).trim().toLowerCase() || 'pending')
const actionKey = computed(() => asString(response.value.actionKey).trim())
/** Values recorded when the user submitted (confirm / revise) — may carry a hand-edited plan + trip. */
const savedValues = computed(() => asRecord(response.value.values))
const savedPlan = computed(() => asRecord(savedValues.value.plan))
const savedTrip = computed(() => asRecord(savedValues.value.trip))

/** The confirmed (or adjusted) plan wins over the original payload once a response exists. */
const displayPlan = computed(() =>
  Object.keys(savedPlan.value).length ? savedPlan.value : plan.value,
)

const planTitle = computed(() =>
  asString(savedPlan.value.title).trim()
  || asString(payload.value.title).trim()
  || asString(plan.value.title).trim()
  || asString(props.block && props.block.meta && (props.block.meta as any).title).trim()
  || '行程规划',
)

const trip = computed(() => {
  if (Object.keys(savedTrip.value).length) return savedTrip.value
  const fromPayload = asRecord(payload.value.trip)
  return Object.keys(fromPayload).length ? fromPayload : asRecord(plan.value.trip)
})

/** Days of the confirmed plan when submitted (hand edits included), otherwise the payload plan. */
const displayDays = computed(() => asArray(displayPlan.value.days).filter(isRecord))
const daysCount = computed(() => displayDays.value.length)
const itemCount = computed(() =>
  displayDays.value.reduce((total, day) => total + asArray(day.items).filter(isRecord).length, 0),
)

const chips = computed<RefChip[]>(() => {
  const t = trip.value
  const out: RefChip[] = []
  const add = (key: string, label: string, value: string): void => {
    const text = value.trim()
    if (text) out.push({ key, label, value: text })
  }
  add('destination', '目的地', asString(t.destination))
  add('dateRange', '日期', asString(t.dateRange))
  const rawDays = t.days
  const numericDays = typeof rawDays === 'number' ? rawDays : Number(asString(rawDays).trim())
  if (Number.isFinite(numericDays) && numericDays > 0) add('days', '天数', `${numericDays} 天`)
  else if (daysCount.value > 0) add('days', '天数', `${daysCount.value} 天`)
  add('travelers', '同行', asString(t.travelers))
  add('budget', '预算', asString(t.budget))
  add('transport', '交通', asString(t.transport))
  return out.slice(0, 5)
})

const feedback = computed(() => asString(asRecord(response.value.values).feedback).trim())
const revisionNote = computed(() => asString(payload.value.revisionNote).trim())

const statusText = computed(() => {
  const s = state.value
  const key = actionKey.value
  if (s === 'pending') return '待确认 · 打开抽屉核对每日安排，可手动编辑行程或提交修改意见'
  if (s === 'running') return 'Agent 正在处理行程规划…'
  if (s === 'failed') return key === 'confirm' ? '已确认行程，但路书生成失败，请稍后重试' : '行程规划生成失败，请让 Agent 重新生成'
  if (s === 'expired') return '该行程规划已失效，请让 Agent 重新生成'
  if (s === 'cancelled') return '该行程规划已取消，请让 Agent 重新生成'
  if (s === 'submitted') {
    if (key === 'revise') return '已提交修改意见 · 调整后的行程规划见后续新卡片'
    if (key === 'confirm') return '已确认行程 · 路书生成结果见下方产出物卡片'
    return '已提交，等待 Agent 处理…'
  }
  if (s === 'done') return '已完成 · 可在抽屉中查看行程规划'
  return '当前为只读状态，可在抽屉中查看行程规划'
})

const openLabel = computed(() => {
  if (state.value === 'pending') return '打开行程规划'
  if (state.value === 'submitted' && actionKey.value !== 'revise') return '查看已确认行程'
  return '查看行程规划'
})

function onOpen(): void {
  emit('action', { key: 'open-drawer', label: openLabel.value, kind: 'open_panel' })
}
</script>

<template>
  <BlockShell :block="block">
    <div
      class="plan-ref"
      data-itinerary-plan-ref
      :data-plan-ref-state="state"
      :data-plan-ref-action="actionKey"
      @click="onOpen"
    >
      <p class="plan-ref__title" data-plan-ref-title>{{ planTitle }}</p>
      <ul v-if="chips.length" class="plan-ref__chips" aria-label="行程摘要">
        <li v-for="chip in chips" :key="chip.key" class="plan-ref__chip" :data-plan-ref-chip="chip.key">
          <span class="plan-ref__chip-label">{{ chip.label }}</span>
          <span class="plan-ref__chip-value">{{ chip.value }}</span>
        </li>
      </ul>
      <p class="plan-ref__status">
        <span class="plan-ref__state" :class="'is-' + state" data-plan-ref-status>{{ statusText }}</span>
        <span v-if="daysCount || itemCount" class="plan-ref__extra">共 {{ daysCount }} 天 · {{ itemCount }} 项安排</span>
      </p>
      <p v-if="actionKey === 'revise' && feedback" class="plan-ref__feedback" data-plan-ref-feedback>
        <span class="plan-ref__feedback-label">修改意见</span>
        <span class="plan-ref__feedback-text">{{ feedback }}</span>
      </p>
      <p v-if="revisionNote" class="plan-ref__note" data-plan-ref-revision-note>已按你的意见调整：{{ revisionNote }}</p>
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
.plan-ref {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
  cursor: pointer;
}
.plan-ref__title {
  margin: 0;
  font-size: 15px;
  font-weight: 700;
  line-height: 1.5;
  color: var(--m-text, #111827);
  overflow-wrap: anywhere;
}
.plan-ref__chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.plan-ref__chip {
  display: inline-flex;
  align-items: baseline;
  gap: 4px;
  max-width: 100%;
  padding: 3px 9px;
  border-radius: 8px;
  background: var(--m-bg-soft, #f3f4f6);
  font-size: 12px;
  line-height: 1.5;
}
.plan-ref__chip-label { flex: none; color: var(--m-muted, #6b7280); }
.plan-ref__chip-value { min-width: 0; font-weight: 500; color: var(--m-text, #111827); overflow-wrap: anywhere; }
.plan-ref__status {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 4px 10px;
  margin: 0;
  font-size: 12.5px;
  line-height: 1.55;
  color: var(--m-muted, #6b7280);
}
.plan-ref__state { font-weight: 500; }
.plan-ref__state.is-pending { color: #b45309; }
.plan-ref__state.is-submitted { color: var(--m-primary, #2563eb); }
.plan-ref__state.is-done { color: var(--m-success, #059669); }
.plan-ref__state.is-failed { color: var(--m-danger, #b91c1c); }
.plan-ref__extra { min-width: 0; }
.plan-ref__feedback { display: flex; flex-wrap: wrap; gap: 2px 6px; margin: 0; font-size: 12.5px; line-height: 1.55; }
.plan-ref__feedback-label { flex: none; color: var(--m-muted, #6b7280); }
.plan-ref__feedback-text { flex: 1 1 200px; min-width: 0; white-space: pre-wrap; overflow-wrap: anywhere; color: var(--m-text, #111827); }
.plan-ref__note { margin: 0; padding: 6px 9px; border-left: 3px solid var(--m-primary, #2563eb); border-radius: 6px; background: var(--m-primary-soft, rgba(37, 99, 235, 0.08)); font-size: 12.5px; line-height: 1.55; white-space: pre-wrap; overflow-wrap: anywhere; }
.plan-ref__open { min-width: 108px; }
</style>
