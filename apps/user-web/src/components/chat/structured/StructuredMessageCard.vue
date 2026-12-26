<script lang="ts">
// Module-level counter so every card gets a unique aria-controls panel id.
let structuredCardSeq = 0
</script>

<script setup lang="ts">
/**
 * Shared shell for the friendly `[组件操作]` / `[路书批注]` / `[A2UI action]`
 * user-message cards.
 *
 * Visual language matches `components/interaction/InteractionSubmission.vue`:
 * 14px rounded border, #f8fafc surface, green icon circle, 700 title, muted
 * single-line summary, blue "详情/收起" toggle with a chevron, and a two-column
 * `<dl>` detail grid (one column below 640px). All text is interpolated — the
 * cards never use v-html.
 *
 * Slots:
 *   default — always-visible body (e.g. the comment list of a 路书批注)
 *   details — `<dt>/<dd>` rows (wrap each pair in `<div class="movo-structured-field">`)
 */
import { ref } from 'vue'

const props = withDefaults(defineProps<{
  title?: string
  badge?: string
  summary?: string
  variant?: 'component' | 'comments' | 'a2ui'
}>(), {
  title: '',
  badge: '',
  summary: '',
  variant: 'component',
})

const expanded = ref(false)
const panelId = `movo-structured-details-${++structuredCardSeq}`
</script>

<template>
  <div
    class="movo-structured"
    :data-structured-card="props.variant"
    :data-structured-expanded="expanded ? 'true' : 'false'"
  >
    <div class="movo-structured__head">
      <span class="movo-structured__icon" aria-hidden="true">
        <svg v-if="props.variant === 'comments'" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
          <path d="M21 15a2 2 0 0 1-2 2H8l-4 3V5a2 2 0 0 1 2-2h13a2 2 0 0 1 2 2z" />
          <path d="M8 8h8M8 12h5" />
        </svg>
        <svg v-else-if="props.variant === 'a2ui'" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
          <path d="m12 3 1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8L12 3Z" />
          <path d="M18.5 15.5v5M16 18h5" />
        </svg>
        <svg v-else viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
          <path d="M4 7h9M17 7h3M4 17h3M11 17h9M4 12h3M11 12h9" />
          <circle cx="15" cy="7" r="2" />
          <circle cx="9" cy="17" r="2" />
          <circle cx="9" cy="12" r="2" />
        </svg>
      </span>
      <div class="movo-structured__titles">
        <div class="movo-structured__title-row">
          <span class="movo-structured__title">{{ props.title }}</span>
          <span v-if="props.badge" class="movo-structured__badge">{{ props.badge }}</span>
        </div>
        <p v-if="props.summary" class="movo-structured__summary">{{ props.summary }}</p>
      </div>
      <button
        type="button"
        class="movo-structured__toggle"
        :aria-expanded="expanded"
        :aria-controls="panelId"
        :title="expanded ? '收起详情' : '查看详情'"
        @click="expanded = !expanded"
      >
        <span>{{ expanded ? '收起' : '详情' }}</span>
        <svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" :class="{ 'is-open': expanded }">
          <path d="m6 9 6 6 6-6" />
        </svg>
      </button>
    </div>
    <div v-if="$slots.default" class="movo-structured__body">
      <slot />
    </div>
    <dl v-if="expanded" :id="panelId" class="movo-structured__details">
      <slot name="details" />
    </dl>
  </div>
</template>

<style scoped>
.movo-structured {
  box-sizing: border-box;
  border: 1px solid var(--mv-border, #e2e8f0);
  border-radius: 14px;
  background: var(--mv-surface-2, #f8fafc);
  color: var(--mv-text-strong, #0f172a);
  max-width: 100%;
  min-width: 0;
  overflow: hidden;
  font-size: 13px;
  line-height: 1.45;
}
.movo-structured *,
.movo-structured *::before,
.movo-structured *::after { box-sizing: border-box; }
.movo-structured__head {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 14px;
  min-width: 0;
}
.movo-structured__icon {
  flex: none;
  display: inline-grid;
  place-items: center;
  width: 22px;
  height: 22px;
  border-radius: 999px;
  background: var(--mv-success-soft, #dcfce7);
  color: var(--mv-success, #047857);
}
.movo-structured__icon svg { display: block; }
.movo-structured__titles {
  flex: 1 1 auto;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 1px;
}
.movo-structured__title-row {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.movo-structured__title {
  flex: 0 1 auto;
  min-width: 0;
  font-weight: 700;
  color: var(--mv-text, #1e293b);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.movo-structured__badge {
  flex: 0 1 auto;
  min-width: 0;
  max-width: 60%;
  display: inline-block;
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--mv-brand-soft, #eff6ff);
  color: var(--mv-brand, #2563eb);
  font-size: 11px;
  font-weight: 600;
  line-height: 1.5;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.movo-structured__summary {
  margin: 1px 0 0;
  min-width: 0;
  color: var(--mv-text-muted, #64748b);
  font-size: 12px;
  line-height: 1.45;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.movo-structured__toggle {
  flex: none;
  display: inline-flex;
  align-items: center;
  gap: 3px;
  margin-left: auto;
  padding: 2px 0;
  border: 0;
  background: transparent;
  font: inherit;
  font-size: 12px;
  color: var(--mv-link, #2563eb);
  cursor: pointer;
  white-space: nowrap;
}
.movo-structured__toggle:hover { color: var(--mv-link-strong, #1d4ed8); }
.movo-structured__toggle:focus-visible {
  outline: 2px solid var(--mv-brand, #2563eb);
  outline-offset: 2px;
  border-radius: 4px;
}
.movo-structured__toggle svg { transition: transform .15s ease; }
.movo-structured__toggle svg.is-open { transform: rotate(180deg); }
.movo-structured__body {
  padding: 8px 14px 12px 44px;
  border-top: 1px dashed var(--mv-border, #e2e8f0);
  min-width: 0;
}
.movo-structured__details {
  margin: 0;
  padding: 4px 14px 12px 44px;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px 20px;
  border-top: 1px dashed var(--mv-border, #e2e8f0);
}
.movo-structured__details :deep(.movo-structured-field) { min-width: 0; }
.movo-structured__details :deep(.movo-structured-field--wide) { grid-column: 1 / -1; }
.movo-structured__details :deep(dt) {
  margin: 6px 0 1px;
  color: var(--mv-text-muted, #64748b);
  font-size: 11.5px;
  line-height: 1.4;
  word-break: break-word;
}
.movo-structured__details :deep(dd) {
  margin: 0;
  color: var(--mv-text, #1e293b);
  font-size: 12.5px;
  line-height: 1.5;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  word-break: break-word;
}
.movo-structured__details :deep(dd pre) {
  margin: 4px 0 0;
  padding: 6px 8px;
  border-radius: 8px;
  background: var(--mv-surface-3, #f1f5f9);
  color: var(--mv-text, #1e293b);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11.5px;
  line-height: 1.5;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
@media (max-width: 640px) {
  .movo-structured__body { padding-left: 14px; }
  .movo-structured__details { grid-template-columns: 1fr; padding-left: 14px; }
}
</style>
