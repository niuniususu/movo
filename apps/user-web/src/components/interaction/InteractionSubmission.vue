<script setup lang="ts">
/**
 * Friendly rendering of a submitted interaction page.
 *
 * Instead of showing the raw `[交互页提交] {json}` user message, the
 * conversation shows a compact "form submitted" card. Details (field labels +
 * values) are one click away; the raw payload never clutters the thread.
 */
import { computed, ref } from 'vue'
import { submissionFields, type InteractionSubmissionPayload } from './interactionSubmission'

const props = defineProps<{ payload: InteractionSubmissionPayload }>()
const expanded = ref(false)
const fields = computed(() => submissionFields(props.payload))
const title = computed(() => props.payload.pageTitle || props.payload.pageId || '交互页')
const summary = computed(() => {
  const parts: string[] = []
  for (const field of fields.value) {
    const text = field.text.replace(/\s+/g, ' ').trim()
    if (!text || text === '—') continue
    parts.push(text)
    if (parts.length >= 2) break
  }
  return parts.join(' · ')
})
</script>

<template>
  <div class="movo-submission" data-interaction-submission :data-page-id="payload.pageId || ''">
    <button
      type="button"
      class="movo-submission__head"
      :aria-expanded="expanded"
      :title="expanded ? '收起详情' : '查看提交详情'"
      @click="expanded = !expanded"
    >
      <span class="movo-submission__icon" aria-hidden="true">
        <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">
          <path d="M20 6 9 17l-5-5" />
        </svg>
      </span>
      <span class="movo-submission__title">已提交「{{ title }}」</span>
      <span v-if="!expanded && summary" class="movo-submission__summary">{{ summary }}</span>
      <span class="movo-submission__more">
        {{ expanded ? '收起' : `查看详情（${fields.length} 项）` }}
        <svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" :class="{ 'is-open': expanded }">
          <path d="m6 9 6 6 6-6" />
        </svg>
      </span>
    </button>
    <dl v-if="expanded" class="movo-submission__fields">
      <div v-for="field in fields" :key="field.key" class="movo-submission__field">
        <dt>{{ field.label }}</dt>
        <dd>{{ field.text }}</dd>
      </div>
    </dl>
  </div>
</template>

<style scoped>
.movo-submission {
  border: 1px solid #e2e8f0;
  border-radius: 14px;
  background: #f8fafc;
  color: #0f172a;
  max-width: 100%;
  min-width: 0;
  overflow: hidden;
}
.movo-submission__head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  width: 100%;
  border: 0;
  background: transparent;
  padding: 10px 14px;
  font: inherit;
  font-size: 13px;
  text-align: left;
  cursor: pointer;
  color: inherit;
}
.movo-submission__head:hover { background: #f1f5f9; }
.movo-submission__icon {
  flex: none;
  display: inline-grid;
  place-items: center;
  width: 22px;
  height: 22px;
  border-radius: 999px;
  background: #dcfce7;
  color: #047857;
}
.movo-submission__title { font-weight: 700; color: #1e293b; white-space: nowrap; }
.movo-submission__summary {
  flex: 1 1 160px;
  min-width: 0;
  color: #64748b;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.movo-submission__more {
  flex: none;
  display: inline-flex;
  align-items: center;
  gap: 3px;
  margin-left: auto;
  color: #2563eb;
  font-size: 12px;
  white-space: nowrap;
}
.movo-submission__more svg { transition: transform .15s ease; }
.movo-submission__more svg.is-open { transform: rotate(180deg); }
.movo-submission__fields {
  margin: 0;
  padding: 4px 14px 12px 44px;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px 20px;
  border-top: 1px dashed #e2e8f0;
}
.movo-submission__field { min-width: 0; }
.movo-submission__field dt { color: #64748b; font-size: 11.5px; margin: 6px 0 1px; }
.movo-submission__field dd { margin: 0; color: #1e293b; font-size: 12.5px; line-height: 1.5; white-space: pre-wrap; overflow-wrap: anywhere; }
@media (max-width: 640px) {
  .movo-submission__fields { grid-template-columns: 1fr; padding-left: 14px; }
}
</style>
