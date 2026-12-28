<script setup lang="ts">
/**
 * MOVO unified conversation-card shell.
 *
 * One platform-owned frame for every card in the message stream: standard
 * blocks (BlockShell wraps this), A2UI surfaces, custom HTML components and
 * inline interaction pages. It owns geometry, title fallback, state badge,
 * flow step badge and the collapse affordance; renderers only own their body.
 */
import { computed, useSlots } from 'vue'
import BlockStateBadge from './BlockStateBadge.vue'
import StepBadge from '../component/StepBadge.vue'
import type { MovoUiRun } from '../interaction/movoUi'

const props = withDefaults(defineProps<{
  title?: string
  subtitle?: string
  icon?: string
  tone?: 'neutral' | 'info' | 'positive' | 'warning' | 'critical'
  state?: string
  stateLabel?: string
  run?: MovoUiRun | Record<string, any> | null
  variant?: 'default' | 'flat'
  collapsible?: boolean
  collapsed?: boolean
}>(), {
  title: '',
  subtitle: '',
  icon: '',
  tone: 'neutral',
  state: '',
  stateLabel: '',
  run: null,
  variant: 'default',
  collapsible: false,
  collapsed: false,
})

const emit = defineEmits<{
  (e: 'update:collapsed', value: boolean): void
  (e: 'toggle', value: boolean): void
}>()

const slots = useSlots()
const safeTone = computed(() => {
  const value = props.tone
  return value === 'info' || value === 'positive' || value === 'warning' || value === 'critical' ? value : 'neutral'
})
const showHeader = computed(() => Boolean(
  props.title || props.subtitle || props.icon || props.state || props.run || props.collapsible
  || slots['header-meta'],
))

function toggle(): void {
  const next = !props.collapsed
  emit('update:collapsed', next)
  emit('toggle', next)
}
</script>

<template>
  <section
    class="movo-card"
    :class="[`movo-card--${variant}`, `movo-card--tone-${safeTone}`, { 'movo-card--collapsible': collapsible }]"
    :data-card-state="state || undefined"
    :data-card-tone="safeTone"
  >
    <header v-if="showHeader" class="movo-card__head">
      <button
        v-if="collapsible"
        type="button"
        class="movo-card__toggle"
        data-movo-card-toggle
        :aria-expanded="collapsed ? 'false' : 'true'"
        @click="toggle"
      >
        <svg class="movo-card__chevron" :class="{ 'is-collapsed': collapsed }" viewBox="0 0 16 16" width="12" height="12" aria-hidden="true">
          <path d="M4 6l4 4 4-4" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" />
        </svg>
        <span v-if="icon" class="movo-card__icon" aria-hidden="true">{{ icon }}</span>
        <span class="movo-card__titles">
          <span class="movo-card__title">{{ title }}</span>
          <span v-if="subtitle" class="movo-card__subtitle">{{ subtitle }}</span>
        </span>
      </button>
      <template v-else>
        <span v-if="icon" class="movo-card__icon" aria-hidden="true">{{ icon }}</span>
        <div class="movo-card__titles">
          <div class="movo-card__title">{{ title }}</div>
          <div v-if="subtitle" class="movo-card__subtitle">{{ subtitle }}</div>
        </div>
      </template>
      <span v-if="state || run || $slots['header-meta'] || collapsible" class="movo-card__meta">
        <slot name="header-meta" />
        <StepBadge :run="run" />
        <BlockStateBadge v-if="state" :state="state" :label="stateLabel" />
      </span>
    </header>
    <div v-show="!collapsed" class="movo-card__body">
      <slot />
    </div>
    <footer v-if="$slots.footer" class="movo-card__footer">
      <slot name="footer" />
    </footer>
  </section>
</template>

<style scoped>
.movo-card {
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
.movo-card--flat {
  margin: 4px 0;
  padding: 10px 12px;
  border-color: transparent;
  border-radius: 8px;
  background: transparent;
  box-shadow: none;
}
.movo-card__head {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  margin-bottom: 10px;
}
.movo-card__toggle {
  flex: 1 1 auto;
  min-width: 0;
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin: 0;
  padding: 0;
  border: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
}
.movo-card__toggle:hover .movo-card__title { color: var(--m-primary, #2563eb); }
.movo-card__chevron {
  flex: none;
  margin-top: 3px;
  color: var(--m-muted, #6b7280);
  transition: transform .15s ease;
}
.movo-card__chevron.is-collapsed { transform: rotate(-90deg); }
.movo-card__icon {
  flex: none;
  font-size: 16px;
  line-height: 22px;
}
.movo-card__titles {
  flex: 1 1 auto;
  min-width: 0;
  display: block;
}
.movo-card__title {
  display: block;
  font-size: 14px;
  font-weight: 700;
  color: var(--m-text, #111827);
  line-height: 1.45;
}
.movo-card__subtitle {
  display: block;
  margin-top: 2px;
  font-size: 12.5px;
  color: var(--m-muted, #6b7280);
  line-height: 1.5;
}
.movo-card__meta {
  flex: none;
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 6px;
  margin-left: auto;
}
.movo-card__body {
  min-width: 0;
  color: var(--m-text, #111827);
}
.movo-card__footer {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px solid var(--m-border, #e5e7eb);
}
.movo-card :slotted(.movo-block-btn) {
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
.movo-card :slotted(.movo-block-btn:hover) {
  border-color: var(--m-primary, #2563eb);
  color: var(--m-primary, #2563eb);
}
.movo-card :slotted(.movo-block-btn:disabled) {
  opacity: .55;
  cursor: not-allowed;
}
.movo-card :slotted(.movo-block-btn--primary) {
  border-color: var(--m-primary, #2563eb);
  background: var(--m-primary, #2563eb);
  color: #fff;
}
.movo-card :slotted(.movo-block-btn--primary:hover) {
  background: #1d4ed8;
  color: #fff;
}
.movo-card :slotted(.movo-block-btn--danger) {
  border-color: #dc2626;
  background: #dc2626;
  color: #fff;
}
.movo-card :slotted(.movo-block-btn--danger:hover) {
  background: #b91c1c;
  color: #fff;
}
</style>
