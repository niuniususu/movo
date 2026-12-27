<script setup lang="ts">
import { computed } from 'vue'
import {
  asArray,
  asRecord,
  asString,
  formatDateTime,
  formatDisplayValue,
  isRecord,
} from './blockForm'

const props = defineProps<{
  payload: Record<string, any>
  state?: string
  title?: string
}>()

const p = computed<Record<string, any>>(() => asRecord(props.payload))
const ok = computed(() => {
  if (typeof p.value.ok === 'boolean') return p.value.ok
  const state = asString(props.state)
  return state !== 'failed' && state !== 'error' && state !== 'cancelled'
})
const titleText = computed(() => asString(props.title).trim() || asString(p.value.title).trim())
const message = computed(() => asString(p.value.message))
const fields = computed(() =>
  asArray(p.value.fields)
    .filter(isRecord)
    .map((f) => ({ label: asString(f.label, '—'), value: formatDisplayValue(f.value) })),
)
const atText = computed(() => formatDateTime(p.value.at))
</script>

<template>
  <div class="br" :class="ok ? 'is-ok' : 'is-fail'">
    <div class="br__hero">
      <span class="br__icon" aria-hidden="true">
        <svg v-if="ok" viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.5l4.2 4.2L19 7" /></svg>
        <svg v-else viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18" /></svg>
      </span>
      <div class="br__head">
        <p v-if="titleText" class="br__title">{{ titleText }}</p>
        <p v-if="message" class="br__message">{{ message }}</p>
        <p v-if="!titleText && !message" class="br__message">{{ ok ? '操作已完成' : '操作未完成' }}</p>
      </div>
    </div>
    <dl v-if="fields.length" class="br__kv">
      <template v-for="(f, i) in fields" :key="i">
        <dt>{{ f.label }}</dt>
        <dd>{{ f.value }}</dd>
      </template>
    </dl>
    <p v-if="atText" class="br__at">{{ atText }}</p>
  </div>
</template>

<style scoped>
.br {
  display: flex;
  flex-direction: column;
  gap: 12px;
  font-size: 14px;
  line-height: 1.55;
  color: var(--m-text, #111827);
}
.br__hero {
  display: flex;
  align-items: flex-start;
  gap: 12px;
}
.br__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 42px;
  height: 42px;
  flex: none;
  border-radius: 50%;
}
.br.is-ok .br__icon {
  color: var(--m-success, #16a34a);
  background: var(--m-success-soft, #dcfce7);
}
.br.is-fail .br__icon {
  color: var(--m-danger, #dc2626);
  background: var(--m-danger-soft, #fee2e2);
}
.br__head {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding-top: 2px;
}
.br__title {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  line-height: 1.5;
  word-break: break-word;
}
.br__message {
  margin: 0;
  font-size: 13px;
  line-height: 1.55;
  color: var(--m-text, #374151);
  white-space: pre-wrap;
  word-break: break-word;
}
.br__kv {
  display: grid;
  grid-template-columns: minmax(72px, max-content) 1fr;
  gap: 6px 14px;
  margin: 0;
  padding: 10px 12px;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 10px;
  background: var(--m-bg-subtle, #f9fafb);
  font-size: 13px;
}
.br__kv dt {
  color: var(--m-muted, #6b7280);
}
.br__kv dd {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-word;
}
.br__at {
  margin: 0;
  font-size: 12px;
  color: var(--m-muted, #6b7280);
  font-variant-numeric: tabular-nums;
}
</style>
