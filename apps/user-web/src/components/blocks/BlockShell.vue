<script setup lang="ts">
/**
 * Platform-owned shell for every MOVO block. Delegates geometry, header,
 * state badge and footer to MovoCardShell, the same shell used by A2UI,
 * custom HTML components and inline interaction pages.
 */
import { computed } from 'vue'
import type { BlockEnvelope } from '../../blocks/types'
import { specOf } from '../../blocks/specs'
import MovoCardShell from './MovoCardShell.vue'

const props = withDefaults(defineProps<{
  block: BlockEnvelope
  variant?: 'default' | 'flat'
}>(), { variant: 'default' })

const spec = computed(() => specOf(props.block?.type || ''))
const title = computed(() => {
  const metaTitle = props.block?.meta?.title
  if (typeof metaTitle === 'string' && metaTitle.trim()) return metaTitle
  return spec.value?.name || props.block?.type || '未知块'
})
const subtitle = computed(() => {
  const value = props.block?.meta?.subtitle
  return typeof value === 'string' && value.trim() ? value : ''
})
const icon = computed(() => {
  const value = props.block?.meta?.icon
  return typeof value === 'string' && value.trim() ? value : ''
})
const tone = computed(() => {
  const value = props.block?.meta?.tone
  return value === 'info' || value === 'positive' || value === 'warning' || value === 'critical' ? value : 'neutral'
})
/**
 * Interaction cards waiting for the user are "unsubmitted" (未提交): a chat
 * edit resets a submitted form/plan back to pending, and the badge must make
 * that state obvious instead of the generic "待处理".
 */
const stateLabel = computed(() => {
  const state = String(props.block?.state || '').trim().toLowerCase()
  if (state !== 'pending') return ''
  const family = props.block?.family || spec.value?.family
  return family === 'interaction' ? '未提交' : ''
})
</script>

<template>
  <MovoCardShell
    class="movo-block"
    :class="[`movo-block--${variant || 'default'}`, `movo-block--tone-${tone}`]"
    :data-block-type="block.type"
    :data-block-state="block.state"
    :data-block-id="block.id"
    :data-tone="tone"
    :title="title"
    :subtitle="subtitle"
    :icon="icon"
    :tone="tone"
    :state="block.state"
    :state-label="stateLabel"
    :variant="variant"
  >
    <slot />
    <template v-if="$slots.footer" #footer>
      <slot name="footer" />
    </template>
  </MovoCardShell>
</template>
