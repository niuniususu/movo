<script setup lang="ts">
/**
 * Shared state badge for MOVO blocks. Unknown states fall back to a neutral
 * pill showing the raw state text; `label` overrides the shared vocabulary.
 */
import { computed } from 'vue'
import { BLOCK_STATE_LABELS } from '../../blocks/specs'

const props = defineProps<{
  state?: string
  label?: string
}>()

type Tone = 'neutral' | 'info' | 'success' | 'warning' | 'danger'

const TONE_BY_STATE: Record<string, Tone> = {
  idle: 'neutral', pending: 'warning', queued: 'neutral',
  running: 'info', exporting: 'info', active: 'info', open: 'warning',
  done: 'success', submitted: 'success', saved: 'success', exported: 'success', resolved: 'success',
  partial: 'warning', draft: 'neutral',
  failed: 'danger', error: 'danger', expired: 'danger', cancelled: 'danger',
}

const stateKey = computed(() => (typeof props.state === 'string' ? props.state.trim() : ''))
const text = computed(() => {
  if (props.label && String(props.label).trim()) return String(props.label).trim()
  if (!stateKey.value) return ''
  return BLOCK_STATE_LABELS[stateKey.value] || stateKey.value
})
const tone = computed<Tone>(() => TONE_BY_STATE[stateKey.value] || 'neutral')
</script>

<template>
  <span
    v-if="text"
    class="movo-badge"
    :class="`movo-badge--${tone}`"
    :data-state="stateKey || 'unknown'"
    :data-tone="tone"
  >{{ text }}</span>
</template>

<style scoped>
.movo-badge {
  display: inline-flex;
  align-items: center;
  flex: none;
  padding: 2px 9px;
  border-radius: 999px;
  border: 1px solid transparent;
  font-size: 12px;
  line-height: 18px;
  font-weight: 600;
  white-space: nowrap;
}
.movo-badge--neutral { background: var(--m-bg-soft, #f3f4f6); color: var(--m-muted, #6b7280); border-color: var(--m-border, #e5e7eb); }
.movo-badge--info { background: rgba(37, 99, 235, .10); color: var(--m-primary, #2563eb); border-color: rgba(37, 99, 235, .25); }
.movo-badge--success { background: rgba(16, 185, 129, .12); color: #047857; border-color: rgba(16, 185, 129, .28); }
.movo-badge--warning { background: rgba(217, 119, 6, .12); color: #b45309; border-color: rgba(217, 119, 6, .28); }
.movo-badge--danger { background: rgba(220, 38, 38, .10); color: #b91c1c; border-color: rgba(220, 38, 38, .25); }
</style>
