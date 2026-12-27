<script setup lang="ts">
import { computed } from 'vue'
import type { BlockAction, BlockEnvelope, BlockSubmit } from '../../blocks/types'
import BlockShell from './BlockShell.vue'
import BlockStateBadge from './BlockStateBadge.vue'
import {
  asArray,
  asNumber,
  asRecord,
  asString,
  clampPercent,
  formatDateTime,
  formatDisplayValue,
  formatDuration,
  formatElapsed,
  isDoneStatus,
  isRecord,
  isRunningStatus,
  statusKind,
} from './blockForm'

const props = defineProps<{ block: BlockEnvelope }>()

const emit = defineEmits<{
  (e: 'action', action: BlockAction): void
  (e: 'submit', payload: BlockSubmit): void
}>()

const payload = computed<Record<string, any>>(() => asRecord(props.block.payload))
const blockType = computed(() => asString(props.block.type))

/* ------------------------------------------------------------------- task */
interface TaskSection {
  id: string
  title: string
  status: string
  note: string
}

const taskSections = computed<TaskSection[]>(() =>
  asArray(payload.value.sections)
    .filter(isRecord)
    .map((s, i) => ({
      id: asString(s.id) || 'sec_' + i,
      title: asString(s.title) || '未命名章节',
      status: asString(s.status) || 'pending',
      note: asString(s.note),
    })),
)
const taskRawPercent = computed(() => asNumber(payload.value.percent))
const taskDoneCount = computed(() => taskSections.value.filter((s) => isDoneStatus(s.status)).length)
const taskPercent = computed(() => {
  if (taskRawPercent.value !== null) return clampPercent(taskRawPercent.value)
  if (taskSections.value.length) return clampPercent(Math.round((taskDoneCount.value / taskSections.value.length) * 100))
  return 0
})
const taskStage = computed(() => asString(payload.value.stage))
const taskDetail = computed(() => asString(payload.value.detail))
const taskElapsed = computed(() => formatElapsed(payload.value.elapsedSeconds))
const taskRunning = computed(() => {
  const state = asString(props.block.state)
  if (state === 'running' || state === 'queued' || state === 'pending' || state === 'active') return true
  if (state === 'done' || state === 'failed' || state === 'cancelled' || state === 'partial') return false
  return taskSections.value.some((sec) => isRunningStatus(sec.status))
})

/* --------------------------------------------------------------- subtasks */
interface Subtask {
  id: string
  title: string
  status: string
  detail: string
  group: string
}

interface SubtaskGroup {
  id: string
  title: string
  items: Subtask[]
}

const subtasksFlat = computed<Subtask[]>(() =>
  asArray(payload.value.items)
    .filter(isRecord)
    .map((it, i) => ({
      id: asString(it.id) || 'sub_' + i,
      title: asString(it.title) || '未命名子任务',
      status: asString(it.status) || 'pending',
      detail: asString(it.detail),
      group: asString(it.group),
    })),
)
const subtaskGroups = computed<SubtaskGroup[]>(() => {
  const items = subtasksFlat.value
  if (!items.length) return []
  const groups = asArray(payload.value.groups)
    .filter(isRecord)
    .map((g, i) => ({ id: asString(g.id) || 'g_' + i, title: asString(g.title) || '分组 ' + (i + 1) }))
  const hasAnyGroup = items.some((it) => it.group !== '')
  if (!groups.length || !hasAnyGroup) return [{ id: '__all__', title: '', items }]
  const map = new Map<string, Subtask[]>()
  for (const g of groups) map.set(g.id, [])
  const others: Subtask[] = []
  for (const it of items) {
    if (it.group && map.has(it.group)) map.get(it.group)!.push(it)
    else others.push(it)
  }
  const out: SubtaskGroup[] = groups
    .map((g) => ({ id: g.id, title: g.title, items: map.get(g.id) || [] }))
    .filter((g) => g.items.length > 0)
  if (others.length) out.push({ id: '__other__', title: '其他', items: others })
  return out.length ? out : [{ id: '__all__', title: '', items }]
})

/* ----------------------------------------------------------------- stages */
interface StageItem {
  id: string
  title: string
  status: string
  durationText: string
  note: string
}

const stageItems = computed<StageItem[]>(() =>
  asArray(payload.value.stages)
    .filter(isRecord)
    .map((s, i) => ({
      id: asString(s.id) || 'stage_' + i,
      title: asString(s.title) || '阶段 ' + (i + 1),
      status: asString(s.status) || 'pending',
      durationText: formatDuration(s.durationMs),
      note: asString(s.note),
    })),
)

/* ---------------------------------------------------------- partial-failure */
interface PartialFailureItem {
  id: string
  title: string
  status: string
  error: string
  failed: boolean
}

const pfItems = computed<PartialFailureItem[]>(() =>
  asArray(payload.value.items)
    .filter(isRecord)
    .map((it, i) => {
      const status = asString(it.status) || 'failed'
      const error = asString(it.error)
      return {
        id: asString(it.id) || 'pf_' + i,
        title: asString(it.title) || '未命名项',
        status,
        error,
        failed: statusKind(status) === 'failed' || error !== '',
      }
    }),
)
const pfMessage = computed(() => asString(payload.value.message))
const pfRetryable = computed(() => payload.value.retryable === true)
const pfRetryPrompt = computed(() => asString(payload.value.retryPrompt).trim() || '请重试失败的部分')

function retryPartialFailure() {
  emit('action', {
    key: 'retry',
    label: '重试',
    kind: 'send_prompt',
    prompt: pfRetryPrompt.value,
    style: 'primary',
  })
}

/* ---------------------------------------------------------------- receipt */
const receiptOk = computed(() => {
  const raw = payload.value.ok
  if (typeof raw === 'boolean') return raw
  const state = asString(props.block.state)
  return state !== 'failed' && state !== 'error' && state !== 'cancelled'
})
const receiptSummary = computed(() => asString(payload.value.summary) || (receiptOk.value ? '任务已完成' : '任务未完成'))
const receiptFields = computed(() =>
  asArray(payload.value.fields)
    .filter(isRecord)
    .map((f) => ({ label: asString(f.label, '—'), value: formatDisplayValue(f.value) })),
)
const receiptAt = computed(() => formatDateTime(payload.value.at))
</script>

<template>
  <BlockShell :block="block">
    <div class="tb-root">
      <!-- task -->
      <div v-if="blockType === 'task'" class="tb-task">
        <div class="tb-progress-row">
          <div class="tb-progress" role="progressbar" :aria-valuenow="taskPercent" aria-valuemin="0" aria-valuemax="100" aria-label="任务进度">
            <div class="tb-progress__fill" :class="{ 'is-done': taskPercent >= 100 }" :style="{ width: taskPercent + '%' }"></div>
          </div>
          <span class="tb-progress__value">{{ taskPercent }}%</span>
        </div>
        <div v-if="taskRunning" class="tb-runbar-wrap">
          <div class="tb-runbar" role="status" aria-label="进行中">
            <span class="tb-runbar__fill"></span>
          </div>
          <span class="tb-runbar__label">进行中</span>
        </div>
        <div v-if="taskStage || taskDetail || taskElapsed" class="tb-task__meta">
          <p v-if="taskStage" class="tb-task__stage">{{ taskStage }}</p>
          <p v-if="taskDetail" class="tb-task__detail">{{ taskDetail }}</p>
          <p v-if="taskElapsed" class="tb-task__elapsed">已用时 {{ taskElapsed }}</p>
        </div>
        <ul v-if="taskSections.length" class="tb-sections">
          <li v-for="(sec, i) in taskSections" :key="sec.id || i" class="tb-section" :class="'is-' + statusKind(sec.status)">
            <span class="tb-status-icon" aria-hidden="true">
              <svg v-if="isDoneStatus(sec.status)" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.5l4.2 4.2L19 7" /></svg>
              <span v-else-if="isRunningStatus(sec.status)" class="tb-spinner"></span>
              <span v-else class="tb-dot"></span>
            </span>
            <div class="tb-section__main">
              <div class="tb-section__head">
                <span class="tb-section__title">{{ sec.title }}</span>
                <BlockStateBadge :state="sec.status" />
              </div>
              <p v-if="sec.note" class="tb-section__note">{{ sec.note }}</p>
              <span v-if="statusKind(sec.status) === 'pending'" class="tb-skeleton" aria-hidden="true"></span>
            </div>
          </li>
        </ul>
      </div>

      <!-- subtasks -->
      <div v-else-if="blockType === 'subtasks'" class="tb-subtasks">
        <p v-if="!subtasksFlat.length" class="tb-muted">暂无子任务。</p>
        <div v-for="g in subtaskGroups" :key="g.id" class="tb-group">
          <p v-if="g.title" class="tb-group__title">{{ g.title }}<span class="tb-group__count">{{ g.items.length }}</span></p>
          <ul class="tb-sub-list">
            <li v-for="(it, i) in g.items" :key="it.id + '-' + i" class="tb-sub" :class="'is-' + statusKind(it.status)">
              <span class="tb-status-icon" aria-hidden="true">
                <svg v-if="isDoneStatus(it.status)" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.5l4.2 4.2L19 7" /></svg>
                <span v-else-if="isRunningStatus(it.status)" class="tb-spinner"></span>
                <span v-else class="tb-dot"></span>
              </span>
              <div class="tb-sub__main">
                <div class="tb-sub__head">
                  <span class="tb-sub__title">{{ it.title }}</span>
                  <BlockStateBadge :state="it.status" />
                </div>
                <p v-if="it.detail" class="tb-sub__detail">{{ it.detail }}</p>
              </div>
            </li>
          </ul>
        </div>
      </div>

      <!-- stages -->
      <div v-else-if="blockType === 'stages'" class="tb-stages-wrap">
        <p v-if="!stageItems.length" class="tb-muted">暂无阶段信息。</p>
        <ol v-else class="tb-stages">
          <li v-for="(st, i) in stageItems" :key="st.id || i" class="tb-stage" :class="'is-' + statusKind(st.status)">
            <span class="tb-stage__marker" aria-hidden="true">
              <svg v-if="isDoneStatus(st.status)" viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.5l4.2 4.2L19 7" /></svg>
              <span v-else-if="isRunningStatus(st.status)" class="tb-spinner tb-spinner--sm"></span>
              <svg v-else-if="statusKind(st.status) === 'failed'" viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18" /></svg>
              <span v-else class="tb-dot"></span>
            </span>
            <div class="tb-stage__body">
              <div class="tb-stage__head">
                <span class="tb-stage__title">{{ st.title }}</span>
                <BlockStateBadge :state="st.status" />
                <span v-if="st.durationText" class="tb-stage__duration">{{ st.durationText }}</span>
              </div>
              <p v-if="st.note" class="tb-stage__note">{{ st.note }}</p>
            </div>
          </li>
        </ol>
      </div>

      <!-- partial-failure -->
      <div v-else-if="blockType === 'partial-failure'" class="tb-partial">
        <p v-if="pfMessage" class="tb-partial__message">{{ pfMessage }}</p>
        <ul v-if="pfItems.length" class="tb-pf-list">
          <li v-for="(it, i) in pfItems" :key="it.id || i" class="tb-pf-item" :class="{ 'is-error': it.failed }">
            <span class="tb-status-icon" :class="{ 'is-error': it.failed }" aria-hidden="true">
              <svg v-if="it.failed" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18" /></svg>
              <svg v-else-if="isDoneStatus(it.status)" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.5l4.2 4.2L19 7" /></svg>
              <span v-else-if="isRunningStatus(it.status)" class="tb-spinner"></span>
              <span v-else class="tb-dot"></span>
            </span>
            <div class="tb-pf-item__main">
              <div class="tb-pf-item__head">
                <span class="tb-pf-item__title">{{ it.title }}</span>
                <BlockStateBadge :state="it.status" />
              </div>
              <p v-if="it.error" class="tb-pf-item__error">{{ it.error }}</p>
            </div>
          </li>
        </ul>
        <p v-if="!pfItems.length" class="tb-muted">没有需要处理的失败项。</p>
      </div>

      <!-- receipt -->
      <div v-else-if="blockType === 'receipt'" class="tb-receipt" :class="receiptOk ? 'is-ok' : 'is-fail'">
        <div class="tb-receipt__hero">
          <span class="tb-receipt__icon" aria-hidden="true">
            <svg v-if="receiptOk" viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.5l4.2 4.2L19 7" /></svg>
            <svg v-else viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18" /></svg>
          </span>
          <p class="tb-receipt__summary">{{ receiptSummary }}</p>
        </div>
        <dl v-if="receiptFields.length" class="tb-kv">
          <template v-for="(f, i) in receiptFields" :key="i">
            <dt>{{ f.label }}</dt>
            <dd>{{ f.value }}</dd>
          </template>
        </dl>
        <p v-if="receiptAt" class="tb-receipt__at">{{ receiptAt }}</p>
      </div>

      <div v-else class="tb-fallback">
        <p class="tb-muted">暂不支持的任务块类型：{{ block.type }}</p>
      </div>
    </div>

    <template v-if="blockType === 'partial-failure' && pfRetryable" #footer>
      <div class="tb-actions">
        <button type="button" class="tb-btn is-primary" @click="retryPartialFailure">重试</button>
      </div>
    </template>
  </BlockShell>
</template>

<style scoped>
.tb-root {
  display: flex;
  flex-direction: column;
  gap: 12px;
  font-size: 14px;
  line-height: 1.55;
  color: var(--m-text, #111827);
}
.tb-muted {
  margin: 0;
  font-size: 13px;
  color: var(--m-muted, #6b7280);
}
.tb-task,
.tb-subtasks,
.tb-stages-wrap,
.tb-partial {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.tb-progress-row {
  display: flex;
  align-items: center;
  gap: 10px;
}
.tb-progress {
  flex: 1;
  height: 8px;
  border-radius: 999px;
  background: var(--m-bg-subtle, #eef2f7);
  overflow: hidden;
}
.tb-progress__fill {
  height: 100%;
  border-radius: inherit;
  background: linear-gradient(90deg, var(--m-primary, #2563eb), var(--m-primary-light, #60a5fa));
  transition: width 0.4s ease;
}
.tb-progress__fill.is-done {
  background: var(--m-success, #16a34a);
}
.tb-progress__value {
  flex: none;
  min-width: 40px;
  text-align: right;
  font-size: 13px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--m-text, #111827);
}
.tb-runbar-wrap {
  display: flex;
  align-items: center;
  gap: 8px;
}
.tb-runbar {
  position: relative;
  flex: 1;
  height: 4px;
  border-radius: 999px;
  background: var(--m-primary-soft, #dbeafe);
  overflow: hidden;
}
.tb-runbar__fill {
  position: absolute;
  top: 0;
  bottom: 0;
  left: 0;
  width: 38%;
  border-radius: inherit;
  background: linear-gradient(90deg, transparent, var(--m-primary, #2563eb), transparent);
  animation: tb-indeterminate 1.4s ease-in-out infinite;
}
.tb-runbar__label {
  flex: none;
  font-size: 12px;
  font-weight: 500;
  color: var(--m-primary, #2563eb);
}
@keyframes tb-indeterminate {
  0% {
    transform: translateX(-110%);
  }
  100% {
    transform: translateX(300%);
  }
}
.tb-task__meta {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.tb-task__stage {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  word-break: break-word;
}
.tb-task__detail {
  margin: 0;
  font-size: 13px;
  color: var(--m-muted, #6b7280);
  white-space: pre-wrap;
  word-break: break-word;
}
.tb-task__elapsed {
  margin: 0;
  font-size: 12px;
  color: var(--m-muted, #6b7280);
  font-variant-numeric: tabular-nums;
}
.tb-sections {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.tb-section {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 8px 10px;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 10px;
  background: var(--m-bg, #fff);
}
.tb-section__main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.tb-section__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 6px 8px;
}
.tb-section__title {
  font-size: 13px;
  font-weight: 500;
  word-break: break-word;
}
.tb-section__note {
  margin: 0;
  font-size: 12px;
  color: var(--m-muted, #6b7280);
  white-space: pre-wrap;
  word-break: break-word;
}
.tb-status-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  flex: none;
  margin-top: 1px;
  color: var(--m-success, #16a34a);
}
.tb-status-icon.is-error {
  color: var(--m-danger, #dc2626);
}
.tb-dot {
  display: inline-block;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--m-border-strong, #cbd5e1);
}
.is-failed .tb-status-icon .tb-dot {
  background: var(--m-danger, #dc2626);
}
.tb-spinner {
  display: inline-block;
  box-sizing: border-box;
  width: 14px;
  height: 14px;
  border-radius: 50%;
  border: 2px solid var(--m-border, #e5e7eb);
  border-top-color: var(--m-primary, #2563eb);
  animation: tb-spin 0.8s linear infinite;
}
.tb-spinner--sm {
  width: 12px;
  height: 12px;
}
@keyframes tb-spin {
  to {
    transform: rotate(360deg);
  }
}
.tb-skeleton {
  display: block;
  width: 62%;
  height: 8px;
  border-radius: 999px;
  background: linear-gradient(90deg, #eef2f7 25%, #f8fafc 37%, #eef2f7 63%);
  background-size: 400% 100%;
  animation: tb-shimmer 1.6s ease infinite;
}
@keyframes tb-shimmer {
  0% {
    background-position: 100% 50%;
  }
  100% {
    background-position: 0 50%;
  }
}
.tb-group {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.tb-group__title {
  margin: 0;
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.02em;
  color: var(--m-muted, #6b7280);
}
.tb-group__count {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 18px;
  height: 18px;
  padding: 0 5px;
  box-sizing: border-box;
  border-radius: 999px;
  background: var(--m-bg-subtle, #f3f4f6);
  font-size: 11px;
  font-weight: 500;
  color: var(--m-muted, #6b7280);
}
.tb-sub-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.tb-sub {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 7px 10px;
  border-radius: 9px;
  background: var(--m-bg-subtle, #f9fafb);
}
.tb-sub__main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.tb-sub__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 6px 8px;
}
.tb-sub__title {
  font-size: 13px;
  font-weight: 500;
  word-break: break-word;
}
.tb-sub__detail {
  margin: 0;
  font-size: 12px;
  color: var(--m-muted, #6b7280);
  white-space: pre-wrap;
  word-break: break-word;
}
.tb-stages {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
}
.tb-stage {
  position: relative;
  display: flex;
  gap: 10px;
  padding-bottom: 16px;
}
.tb-stage:last-child {
  padding-bottom: 0;
}
.tb-stage:not(:last-child)::before {
  content: '';
  position: absolute;
  left: 10px;
  top: 24px;
  bottom: 0;
  width: 2px;
  background: var(--m-border, #e5e7eb);
}
.tb-stage.is-done:not(:last-child)::before {
  background: var(--m-success-border, #86efac);
}
.tb-stage__marker {
  position: relative;
  z-index: 1;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  box-sizing: border-box;
  width: 22px;
  height: 22px;
  flex: none;
  border-radius: 50%;
  border: 2px solid var(--m-border-strong, #cbd5e1);
  background: var(--m-bg, #fff);
  color: var(--m-success, #16a34a);
}
.tb-stage.is-done .tb-stage__marker {
  border-color: var(--m-success, #16a34a);
  background: var(--m-success, #16a34a);
  color: #fff;
}
.tb-stage.is-running .tb-stage__marker {
  border-color: var(--m-primary, #2563eb);
  background: var(--m-primary-soft, #eff6ff);
}
.tb-stage.is-failed .tb-stage__marker {
  border-color: var(--m-danger, #dc2626);
  background: var(--m-danger-soft, #fef2f2);
  color: var(--m-danger, #dc2626);
}
.tb-stage.is-cancelled .tb-stage__marker {
  background: var(--m-bg-subtle, #f3f4f6);
}
.tb-stage__body {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding-top: 1px;
}
.tb-stage__head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px 8px;
}
.tb-stage__title {
  font-size: 13px;
  font-weight: 600;
  word-break: break-word;
}
.tb-stage__duration {
  margin-left: auto;
  font-size: 12px;
  color: var(--m-muted, #6b7280);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.tb-stage__note {
  margin: 0;
  font-size: 12px;
  color: var(--m-muted, #6b7280);
  white-space: pre-wrap;
  word-break: break-word;
}
.tb-partial__message {
  margin: 0;
  font-size: 14px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
}
.tb-pf-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.tb-pf-item {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 9px 11px;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 10px;
  background: var(--m-bg, #fff);
}
.tb-pf-item.is-error {
  border-color: var(--m-danger-border, #fecaca);
  background: var(--m-danger-soft, #fef2f2);
}
.tb-pf-item__main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.tb-pf-item__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 6px 8px;
}
.tb-pf-item__title {
  font-size: 13px;
  font-weight: 500;
  word-break: break-word;
}
.tb-pf-item__error {
  margin: 0;
  font-size: 12px;
  color: var(--m-danger, #b91c1c);
  white-space: pre-wrap;
  word-break: break-word;
}
.tb-receipt {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.tb-receipt__hero {
  display: flex;
  align-items: center;
  gap: 12px;
}
.tb-receipt__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 48px;
  height: 48px;
  flex: none;
  border-radius: 50%;
}
.tb-receipt.is-ok .tb-receipt__icon {
  background: var(--m-success-soft, #dcfce7);
  color: var(--m-success, #16a34a);
}
.tb-receipt.is-fail .tb-receipt__icon {
  background: var(--m-danger-soft, #fee2e2);
  color: var(--m-danger, #dc2626);
}
.tb-receipt__summary {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  line-height: 1.5;
  white-space: pre-wrap;
  word-break: break-word;
}
.tb-kv {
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
.tb-kv dt {
  color: var(--m-muted, #6b7280);
}
.tb-kv dd {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-word;
}
.tb-receipt__at {
  margin: 0;
  font-size: 12px;
  color: var(--m-muted, #6b7280);
  font-variant-numeric: tabular-nums;
}
.tb-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  width: 100%;
}
.tb-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-height: 34px;
  padding: 6px 16px;
  font-size: 13px;
  font-weight: 500;
  font-family: inherit;
  line-height: 1.4;
  border-radius: 9px;
  border: 1px solid var(--m-border-strong, #d1d5db);
  background: var(--m-bg, #fff);
  color: var(--m-text, #111827);
  cursor: pointer;
}
.tb-btn.is-primary {
  background: var(--m-primary, #2563eb);
  border-color: var(--m-primary, #2563eb);
  color: #fff;
}
.tb-btn.is-primary:hover {
  background: var(--m-primary-hover, #1d4ed8);
  border-color: var(--m-primary-hover, #1d4ed8);
}
.tb-btn:focus-visible {
  outline: 2px solid var(--m-primary, #2563eb);
  outline-offset: 2px;
}
</style>
