<script setup lang="ts">
/**
 * ItineraryPlanBlock — inline reference card for the `itinerary-plan` block.
 *
 * The full plan (daily schedule, route, practical info, confirm-or-revise
 * feedback and the manual editor) lives in the right-side drawer
 * (ItineraryPlanDrawer). The conversation card only shows the flow steps and a
 * button that opens the drawer; it never repeats the plan details.
 */
import { computed } from 'vue'
import type { BlockAction, BlockEnvelope } from '../../blocks/types'
import { asRecord, asString } from './blockForm'
import BlockShell from './BlockShell.vue'

const props = defineProps<{ block: BlockEnvelope }>()

const emit = defineEmits<{
  (e: 'action', action: BlockAction): void
}>()

const payload = computed(() => asRecord(props.block && props.block.payload))
const response = computed(() => asRecord(props.block && props.block.response))
const state = computed(() => asString(props.block && props.block.state).trim().toLowerCase() || 'pending')
const actionKey = computed(() => asString(response.value.actionKey).trim())

/** The flow of the plan confirmation: plan first, then roadbook generation. */
const steps = computed(() => [
  asString(payload.value.planLabel).trim() || '行程规划',
  asString(payload.value.confirmLabelStep).trim() || '确认并生成路书',
])

const openLabel = computed(() => {
  if (state.value === 'pending') return '打开行程规划'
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
      class="plan-ref"
      data-itinerary-plan-ref
      :data-plan-ref-state="state"
      :data-plan-ref-action="actionKey"
      @click="onOpen"
    >
      <ol class="plan-ref__steps" aria-label="行程规划流程" data-plan-ref-steps>
        <li v-for="(title, i) in steps" :key="i" class="plan-ref__step">
          <span class="plan-ref__step-num" aria-hidden="true">{{ i + 1 }}</span>
          <span class="plan-ref__step-title">{{ title }}</span>
          <svg
            v-if="i < steps.length - 1"
            class="plan-ref__step-arrow"
            viewBox="0 0 24 24"
            width="14"
            height="14"
            aria-hidden="true"
            focusable="false"
          >
            <path d="M9 6l6 6-6 6" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />
          </svg>
        </li>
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
.plan-ref {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
  cursor: pointer;
}
.plan-ref__steps {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 8px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.plan-ref__step {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  font-size: 13px;
  font-weight: 600;
  line-height: 1.5;
  color: var(--m-text, #111827);
}
.plan-ref__step-num {
  flex: none;
  width: 20px;
  height: 20px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 999px;
  background: var(--m-primary-soft, rgba(37, 99, 235, 0.1));
  color: var(--m-primary, #2563eb);
  font-size: 11.5px;
  font-weight: 700;
  line-height: 1;
}
.plan-ref__step-arrow {
  flex: none;
  margin: 0 2px;
  color: var(--m-muted, #6b7280);
  opacity: 0.7;
}
.plan-ref__open { min-width: 108px; }
</style>
