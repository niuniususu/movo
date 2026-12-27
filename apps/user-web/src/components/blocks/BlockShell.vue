<script setup lang="ts">
/**
 * Platform-owned shell for every MOVO block: border / radius / spacing, header
 * (title fallback chain + subtitle + state badge), body slot and footer slot.
 * Children own their payload rendering and actions; the shell never renders
 * block.actions itself.
 */
import { computed } from 'vue'
import type { BlockEnvelope } from '../../blocks/types'
import { specOf } from '../../blocks/specs'
import BlockStateBadge from './BlockStateBadge.vue'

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
</script>

<template>
  <section
    class="movo-block"
    :class="[`movo-block--${variant || 'default'}`, `movo-block--tone-${tone}`]"
    :data-block-type="block.type"
    :data-block-state="block.state"
    :data-block-id="block.id"
    :data-tone="tone"
  >
    <header class="movo-block__head">
      <span v-if="icon" class="movo-block__icon" aria-hidden="true">{{ icon }}</span>
      <div class="movo-block__titles">
        <div class="movo-block__title">{{ title }}</div>
        <div v-if="subtitle" class="movo-block__subtitle">{{ subtitle }}</div>
      </div>
      <BlockStateBadge :state="block.state" />
    </header>
    <div class="movo-block__body">
      <slot />
    </div>
    <footer v-if="$slots.footer" class="movo-block__footer">
      <slot name="footer" />
    </footer>
  </section>
</template>

<style scoped>
.movo-block {
  box-sizing: border-box;
  width: 100%;
  margin: 8px 0;
  padding: 14px 16px;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 12px;
  background: var(--m-bg, #fff);
  color: var(--m-text, #111827);
  font-size: 14px;
  line-height: 1.6;
  text-align: left;
  overflow-wrap: anywhere;
}
.movo-block--flat {
  margin: 4px 0;
  padding: 10px 12px;
  border-color: transparent;
  border-radius: 8px;
  background: transparent;
  box-shadow: none;
}
.movo-block__head {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  margin-bottom: 10px;
}
.movo-block__icon {
  flex: none;
  font-size: 16px;
  line-height: 22px;
}
.movo-block__titles {
  flex: 1 1 auto;
  min-width: 0;
}
.movo-block__title {
  font-size: 14px;
  font-weight: 700;
  color: var(--m-text, #111827);
  line-height: 1.45;
}
.movo-block__subtitle {
  margin-top: 2px;
  font-size: 12.5px;
  color: var(--m-muted, #6b7280);
  line-height: 1.5;
}
.movo-block__body {
  min-width: 0;
  color: var(--m-text, #111827);
}
.movo-block__footer {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px solid var(--m-border, #e5e7eb);
}
.movo-block :slotted(.movo-block-btn) {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 6px 12px;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 8px;
  background: var(--m-bg, #fff);
  color: var(--m-text, #111827);
  font-size: 13px;
  font-weight: 600;
  line-height: 1.4;
  cursor: pointer;
  transition: background-color .15s ease, border-color .15s ease;
}
.movo-block :slotted(.movo-block-btn:hover) {
  border-color: var(--m-primary, #2563eb);
  color: var(--m-primary, #2563eb);
}
.movo-block :slotted(.movo-block-btn:disabled) {
  opacity: .55;
  cursor: not-allowed;
}
.movo-block :slotted(.movo-block-btn--primary) {
  border-color: var(--m-primary, #2563eb);
  background: var(--m-primary, #2563eb);
  color: #fff;
}
.movo-block :slotted(.movo-block-btn--primary:hover) {
  background: #1d4ed8;
  color: #fff;
}
.movo-block :slotted(.movo-block-btn--danger) {
  border-color: #dc2626;
  background: #dc2626;
  color: #fff;
}
.movo-block :slotted(.movo-block-btn--danger:hover) {
  background: #b91c1c;
  color: #fff;
}
</style>
