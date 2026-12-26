<script setup lang="ts">
/**
 * Lightweight flow step badge (T-0099 §2.3, t12).
 *
 * Shown on interaction / job / artifact / custom-component cards when the
 * directive carries `ui.run` from chat-api (flows configured on the business
 * agent): `第 {stepIndex+1}/{stepCount} 步 · {stepTitle||flowTitle}`.
 * Renders nothing when `run` is absent or invalid, so legacy cards keep their
 * exact previous appearance.
 */
import { computed } from 'vue'
import { stepBadgeText, type MovoUiRun } from '../interaction/movoUi'

const props = defineProps<{
  run?: MovoUiRun | Record<string, any> | null
}>()

const label = computed(() => stepBadgeText(props.run))
const stepIndex = computed(() => {
  const value = Number((props.run as any)?.stepIndex)
  return Number.isInteger(value) && value >= 0 ? value : null
})
const stepCount = computed(() => {
  const value = Number((props.run as any)?.stepCount)
  return Number.isInteger(value) && value >= 1 ? value : null
})
</script>

<template>
  <span
    v-if="label"
    class="movo-step-badge"
    data-movo-step-badge
    :data-step-index="stepIndex === null ? undefined : stepIndex"
    :data-step-count="stepCount === null ? undefined : stepCount"
    :title="label"
  >{{ label }}</span>
</template>

<style scoped>
.movo-step-badge {
  flex: none;
  display: inline-flex;
  align-items: center;
  max-width: 100%;
  height: 20px;
  padding: 0 8px;
  border: 1px solid rgba(99, 102, 241, .22);
  border-radius: 999px;
  background: #eef2ff;
  color: #4338ca;
  font-size: 11px;
  font-weight: 600;
  line-height: 1;
  letter-spacing: .01em;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  vertical-align: middle;
}
</style>
