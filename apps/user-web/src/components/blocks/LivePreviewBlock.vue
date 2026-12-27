<script setup lang="ts">
import { computed, ref } from 'vue'
import type { BlockAction, BlockEnvelope, BlockSubmit } from '../../blocks/types'
import BlockShell from './BlockShell.vue'
import {
  asArray,
  asRecord,
  asString,
  isDoneStatus,
  isFailedStatus,
  isRecord,
  isRunningStatus,
  makeUid,
  statusKind,
} from './blockForm'

const props = defineProps<{ block: BlockEnvelope }>()

defineEmits<{
  (e: 'action', action: BlockAction): void
  (e: 'submit', payload: BlockSubmit): void
}>()

const payload = computed<Record<string, any>>(() => asRecord(props.block.payload))
const html = computed(() => asString(payload.value.html))
const hasHtml = computed(() => html.value.trim() !== '')

const summaryParts = computed<string[]>(() => {
  const raw = payload.value.summary
  if (Array.isArray(raw)) return raw.map((s) => asString(s)).filter((s) => s.trim() !== '')
  const text = asString(raw)
  return text.trim() ? [text] : []
})

interface OutlineSection {
  id: string
  title: string
  status: string
  note: string
}

const outline = computed<OutlineSection[]>(() =>
  asArray(payload.value.sections)
    .filter(isRecord)
    .map((s, i) => ({
      id: asString(s.id) || 'sec_' + i,
      title: asString(s.title) || '未命名章节',
      status: asString(s.status) || 'pending',
      note: asString(s.note),
    })),
)
const totalCount = computed(() => outline.value.length)
const doneCount = computed(() => outline.value.filter((s) => isDoneStatus(s.status)).length)
const percent = computed(() => (totalCount.value ? Math.round((doneCount.value / totalCount.value) * 100) : 0))

const stateStr = computed(() => asString(props.block.state))
const isRunning = computed(() => ['running', 'queued', 'pending', 'active'].includes(stateStr.value))
const isDone = computed(() => stateStr.value === 'done')

const statePill = computed<{ label: string; kind: 'running' | 'done' | 'failed' } | null>(() => {
  if (isRunning.value) return { label: stateStr.value === 'queued' ? '排队中' : '进行中', kind: 'running' }
  if (isDone.value) return { label: '已完成', kind: 'done' }
  if (isFailedStatus(stateStr.value)) return { label: '生成失败', kind: 'failed' }
  return null
})

const progressText = computed(() => {
  if (totalCount.value) return doneCount.value + '/' + totalCount.value + ' 节 · ' + percent.value + '%'
  if (isRunning.value) return '生成中'
  if (isDone.value) return '已完成'
  return ''
})

const barStyle = computed<Record<string, string>>(() => {
  if (totalCount.value) return { width: percent.value + '%' }
  if (isRunning.value) return { width: '35%' }
  return { width: '0%' }
})

const open = ref(payload.value.open !== false)
const previewId = makeUid('lp', props.block.id) + '-preview'

function toggleOpen() {
  open.value = !open.value
}

function sectionText(status: string): string {
  const kind = statusKind(status)
  if (kind === 'done') return '已完成'
  if (kind === 'running') return '生成中'
  if (kind === 'pending') return '等待生成'
  if (kind === 'failed') return '生成失败'
  if (kind === 'cancelled') return '已取消'
  return status || '—'
}
</script>

<template>
  <BlockShell :block="block">
    <div class="lp">
      <div class="lp-head">
        <span v-if="statePill" class="lp-pill" :class="'is-' + statePill.kind">
          <span v-if="statePill.kind === 'running'" class="lp-spinner lp-spinner--xs" aria-hidden="true"></span>
          <svg v-else-if="statePill.kind === 'done'" viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12.5l4.2 4.2L19 7" /></svg>
          <span>{{ statePill.label }}</span>
        </span>
        <div class="lp-progress" role="progressbar" :aria-valuenow="percent" aria-valuemin="0" aria-valuemax="100" aria-label="生成进度">
          <span class="lp-progress__fill" :class="{ 'is-done': totalCount > 0 && percent >= 100, 'is-indeterminate': totalCount === 0 && isRunning }" :style="barStyle"></span>
        </div>
        <span v-if="progressText" class="lp-progress__text">{{ progressText }}</span>
      </div>

      <div v-if="summaryParts.length" class="lp-summary">
        <p v-for="(part, i) in summaryParts" :key="i">{{ part }}</p>
      </div>

      <div v-if="outline.length" class="lp-outline-wrap">
        <p class="lp-outline__label">章节大纲</p>
        <ol class="lp-outline">
          <li v-for="(sec, i) in outline" :key="sec.id || i" class="lp-outline__item" :class="'is-' + statusKind(sec.status)">
            <span class="lp-outline__mark" aria-hidden="true">
              <svg v-if="isDoneStatus(sec.status)" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.5l4.2 4.2L19 7" /></svg>
              <span v-else-if="isRunningStatus(sec.status)" class="lp-spinner lp-spinner--sm"></span>
              <svg v-else-if="statusKind(sec.status) === 'failed'" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18" /></svg>
              <span v-else class="lp-outline__dot"></span>
            </span>
            <div class="lp-outline__main">
              <span class="lp-outline__title">{{ sec.title }}</span>
              <span v-if="sec.note" class="lp-outline__note">{{ sec.note }}</span>
            </div>
            <span class="lp-outline__status">{{ sectionText(sec.status) }}</span>
          </li>
        </ol>
      </div>

      <div class="lp-preview">
        <button type="button" class="lp-toggle" :class="{ 'is-open': open }" :aria-expanded="open" :aria-controls="previewId" @click="toggleOpen">
          <svg class="lp-toggle__chevron" :class="{ 'is-open': open }" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg>
          <span>{{ open ? '收起预览' : '展开预览' }}</span>
        </button>
        <div v-if="open" :id="previewId" class="lp-preview__body">
          <iframe v-if="hasHtml" class="lp-preview__frame" :srcdoc="html" sandbox="allow-scripts" referrerpolicy="no-referrer" title="实时预览"></iframe>
          <div v-else class="lp-preview__loading" role="status">
            <span class="lp-spinner"></span>
            <span>预览准备中</span>
          </div>
        </div>
      </div>
    </div>
  </BlockShell>
</template>

<style scoped>
.lp {
  display: flex;
  flex-direction: column;
  gap: 12px;
  font-size: 14px;
  line-height: 1.55;
  color: var(--m-text, #111827);
}
.lp-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 10px;
}
.lp-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  flex: none;
  padding: 2px 9px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
  line-height: 1.6;
  white-space: nowrap;
}
.lp-pill.is-running {
  color: var(--m-primary, #1d4ed8);
  background: var(--m-primary-soft, #eff6ff);
}
.lp-pill.is-done {
  color: var(--m-success, #15803d);
  background: var(--m-success-soft, #dcfce7);
}
.lp-pill.is-failed {
  color: var(--m-danger, #b91c1c);
  background: var(--m-danger-soft, #fee2e2);
}
.lp-progress {
  position: relative;
  flex: 1 1 140px;
  min-width: 100px;
  height: 6px;
  border-radius: 999px;
  background: var(--m-bg-subtle, #eef2f7);
  overflow: hidden;
}
.lp-progress__fill {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: linear-gradient(90deg, var(--m-primary, #2563eb), var(--m-primary-light, #60a5fa));
  transition: width 0.4s ease;
}
.lp-progress__fill.is-done {
  background: var(--m-success, #16a34a);
}
.lp-progress__fill.is-indeterminate {
  animation: lp-indeterminate 1.5s ease-in-out infinite;
}
@keyframes lp-indeterminate {
  0% {
    transform: translateX(-120%);
  }
  100% {
    transform: translateX(320%);
  }
}
.lp-progress__text {
  flex: none;
  font-size: 12px;
  font-weight: 500;
  color: var(--m-muted, #6b7280);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.lp-summary {
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 13px;
  line-height: 1.6;
  color: var(--m-text, #374151);
}
.lp-summary p {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-word;
}
.lp-outline__label {
  margin: 0 0 6px;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.02em;
  color: var(--m-muted, #6b7280);
}
.lp-outline {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.lp-outline__item {
  display: flex;
  align-items: flex-start;
  flex-wrap: wrap;
  gap: 4px 8px;
  padding: 7px 10px;
  border-radius: 9px;
  background: var(--m-bg-subtle, #f9fafb);
}
.lp-outline__mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  flex: none;
  margin-top: 1px;
  color: var(--m-success, #16a34a);
}
.lp-outline__item.is-failed .lp-outline__mark {
  color: var(--m-danger, #dc2626);
}
.lp-outline__dot {
  display: inline-block;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--m-border-strong, #cbd5e1);
}
.lp-outline__main {
  flex: 1 1 140px;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 1px;
}
.lp-outline__title {
  font-size: 13px;
  font-weight: 500;
  word-break: break-word;
}
.lp-outline__note {
  font-size: 12px;
  color: var(--m-muted, #6b7280);
  word-break: break-word;
  white-space: pre-wrap;
}
.lp-outline__status {
  flex: none;
  margin-left: auto;
  font-size: 12px;
  color: var(--m-muted, #6b7280);
  white-space: nowrap;
}
.lp-outline__item.is-done .lp-outline__status {
  color: var(--m-success, #15803d);
}
.lp-outline__item.is-running .lp-outline__status {
  color: var(--m-primary, #1d4ed8);
}
.lp-outline__item.is-failed .lp-outline__status {
  color: var(--m-danger, #b91c1c);
}
.lp-preview {
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 12px;
  overflow: hidden;
  background: var(--m-bg, #fff);
}
.lp-toggle {
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  padding: 8px 12px;
  font-size: 12px;
  font-weight: 500;
  font-family: inherit;
  text-align: left;
  color: var(--m-muted, #6b7280);
  background: var(--m-bg-subtle, #f9fafb);
  border: 0;
  border-bottom: 1px solid var(--m-border, #e5e7eb);
  cursor: pointer;
}
.lp-toggle:not(.is-open) {
  border-bottom-color: transparent;
}
.lp-toggle:hover {
  color: var(--m-text, #111827);
}
.lp-toggle:focus-visible {
  outline: 2px solid var(--m-primary, #2563eb);
  outline-offset: -2px;
}
.lp-toggle__chevron {
  flex: none;
  transition: transform 0.15s ease;
}
.lp-toggle__chevron.is-open {
  transform: rotate(90deg);
}
.lp-preview__body {
  background: var(--m-bg, #fff);
}
.lp-preview__frame {
  display: block;
  width: 100%;
  height: 560px;
  min-height: 480px;
  border: 0;
  background: #fff;
}
.lp-preview__loading {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  height: 480px;
  font-size: 13px;
  color: var(--m-muted, #6b7280);
  background: var(--m-bg-subtle, #f9fafb);
}
.lp-spinner {
  display: inline-block;
  box-sizing: border-box;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  border: 2px solid var(--m-border, #e5e7eb);
  border-top-color: var(--m-primary, #2563eb);
  animation: lp-spin 0.8s linear infinite;
}
.lp-spinner--sm {
  width: 13px;
  height: 13px;
}
.lp-spinner--xs {
  width: 11px;
  height: 11px;
  border-width: 2px;
}
@keyframes lp-spin {
  to {
    transform: rotate(360deg);
  }
}
</style>
