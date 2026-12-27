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
  credibilityLabel,
  formatDateTime,
  formatDuration,
  formatElapsed,
  isHttpUrl,
  isRecord,
} from './blockForm'

const props = defineProps<{ block: BlockEnvelope }>()

const emit = defineEmits<{
  (e: 'action', action: BlockAction): void
  (e: 'submit', payload: BlockSubmit): void
}>()

const payload = computed<Record<string, any>>(() => asRecord(props.block.payload))
const blockType = computed(() => asString(props.block.type))
const shellVariant = computed<'default' | 'flat'>(() => (blockType.value === 'ai-label' ? 'flat' : 'default'))

/* ------------------------------------------------------------------ error */
const errorMessage = computed(() => asString(payload.value.message) || '操作未能完成')
const errorCode = computed(() => asString(payload.value.code))
const errorDetail = computed(() => asString(payload.value.detail))
const errorSuggestions = computed(() =>
  asArray(payload.value.suggestions)
    .map((s) => asString(s))
    .filter((s) => s.trim() !== ''),
)
const errorRetryable = computed(() => payload.value.retryable === true)
const errorRetryPrompt = computed(() => asString(payload.value.retryPrompt).trim() || '请重试上一步操作')

function retryError() {
  emit('action', {
    key: 'retry',
    label: '重试',
    kind: 'send_prompt',
    prompt: errorRetryPrompt.value,
    style: 'primary',
  })
}

function sendSuggestion(i: number, text: string) {
  emit('action', { key: 'suggestion-' + i, label: text, kind: 'send_prompt', prompt: text })
}

/* ------------------------------------------------------------------ quota */
const quotaMessage = computed(() => asString(payload.value.message) || '当前额度不足')
const quotaRemaining = computed(() => asNumber(payload.value.remaining))
const quotaLimit = computed(() => asNumber(payload.value.limit))
const quotaResetAt = computed(() => formatDateTime(payload.value.resetAt))
const quotaPercent = computed(() => {
  if (quotaRemaining.value === null || quotaLimit.value === null || quotaLimit.value <= 0) return null
  return Math.max(0, Math.min(100, Math.round((quotaRemaining.value / quotaLimit.value) * 100)))
})
const quotaAction = computed<{ label: string; prompt: string } | null>(() => {
  const label = asString(payload.value.actionLabel).trim()
  const prompt = asString(payload.value.actionPrompt).trim()
  if (!label && !prompt) return null
  return { label: label || '继续', prompt: prompt || label }
})

function quotaActionClick() {
  const action = quotaAction.value
  if (!action) return
  emit('action', { key: 'quota_action', label: action.label, kind: 'send_prompt', prompt: action.prompt })
}

/* ---------------------------------------------------------------- running */
const runningStage = computed(() => asString(payload.value.stage) || '正在处理')
const runningDetail = computed(() => asString(payload.value.detail))
const runningElapsed = computed(() => formatElapsed(payload.value.elapsedSeconds))
const runningCancellable = computed(() => payload.value.cancellable === true)

function cancelRunning() {
  emit('action', { key: 'cancel', label: '停止', kind: 'send_prompt', prompt: '请停止当前任务' })
}

/* ------------------------------------------------------------- tool-trace */
interface TraceItem {
  name: string
  label: string
  title: string
  status: string
  durationText: string
  summary: string
}

const traceItems = computed<TraceItem[]>(() =>
  asArray(payload.value.items)
    .filter(isRecord)
    .map((it, i) => {
      const name = asString(it.name) || 'tool_' + (i + 1)
      const label = asString(it.label)
      return {
        name,
        label,
        title: label || name,
        status: asString(it.status) || 'done',
        durationText: formatDuration(it.durationMs),
        summary: asString(it.summary),
      }
    }),
)
const traceTotalText = computed(() => {
  let total = 0
  let any = false
  for (const it of asArray(payload.value.items)) {
    if (!isRecord(it)) continue
    const n = asNumber(it.durationMs)
    if (n !== null) {
      total += n
      any = true
    }
  }
  return any ? formatDuration(total) : ''
})
const traceSummaryText = computed(
  () => '工具调用轨迹（' + traceItems.value.length + ' 步 · 总耗时 ' + (traceTotalText.value || '—') + '）',
)

/* ----------------------------------------------------------------- resume */
const resumeState = computed<'interrupted' | 'resumable' | 'resumed'>(() => {
  const s = asString(payload.value.state).toLowerCase()
  if (s === 'resumable' || s === 'resumed') return s
  return 'interrupted'
})
const resumeMeta = computed(() => {
  if (resumeState.value === 'resumable') return { label: '可继续', kind: 'info' }
  if (resumeState.value === 'resumed') return { label: '已恢复', kind: 'done' }
  return { label: '已中断', kind: 'warning' }
})
const resumeMessage = computed(
  () => asString(payload.value.message) || (resumeState.value === 'resumed' ? '任务已恢复' : '任务已中断'),
)
const resumeDetail = computed(() => asString(payload.value.detail))
const resumeActionLabel = computed(() => asString(payload.value.actionLabel).trim())
const resumePrompt = computed(() => asString(payload.value.followUpPrompt).trim() || '请继续之前的任务')

function resumeClick() {
  if (!resumeActionLabel.value) return
  emit('action', {
    key: 'resume',
    label: resumeActionLabel.value,
    kind: 'send_prompt',
    prompt: resumePrompt.value,
  })
}

/* ------------------------------------------------------------------ empty */
const emptyTitle = computed(() => asString(payload.value.title) || '暂无内容')
const emptyDescription = computed(() => asString(payload.value.description))
interface EmptyExample {
  label: string
  prompt: string
}

const emptyExamples = computed<EmptyExample[]>(() =>
  asArray(payload.value.examples)
    .map((ex, i) => {
      if (isRecord(ex)) {
        const label = asString(ex.label) || asString(ex.prompt) || '示例 ' + (i + 1)
        return { label, prompt: asString(ex.prompt) || label }
      }
      const text = asString(ex)
      return { label: text || '示例 ' + (i + 1), prompt: text }
    })
    .filter((ex) => ex.label.trim() !== '' || ex.prompt.trim() !== ''),
)

function exampleClick(i: number, ex: EmptyExample) {
  emit('action', { key: 'example-' + i, label: ex.label, kind: 'send_prompt', prompt: ex.prompt || ex.label })
}

/* -------------------------------------------------------------- citations */
interface CitationItem {
  key: string
  id: string
  title: string
  url: string
  publisher: string
  date: string
  note: string
  credibility: string
  credibilityText: string
}

const citationItems = computed<CitationItem[]>(() =>
  asArray(payload.value.items)
    .filter(isRecord)
    .map((it, i) => {
      const rawUrl = asString(it.url).trim()
      const cred = asString(it.credibility).toLowerCase()
      const credibility = cred === 'high' || cred === 'medium' || cred === 'low' ? cred : ''
      return {
        key: 'cite_' + i,
        id: asString(it.id),
        title: asString(it.title) || '未命名来源',
        url: isHttpUrl(rawUrl) ? rawUrl : '',
        publisher: asString(it.publisher),
        date: asString(it.date),
        note: asString(it.note),
        credibility,
        credibilityText: credibilityLabel(cred),
      }
    }),
)

/* --------------------------------------------------------------- ai-label */
const aiText = computed(() => asString(payload.value.text) || '本内容由 AI 生成')
const aiModel = computed(() => asString(payload.value.model))
const aiGeneratedAt = computed(() => formatDateTime(payload.value.generatedAt))
const aiNotice = computed(() => asString(payload.value.notice))
</script>

<template>
  <BlockShell :block="block" :variant="shellVariant">
    <div class="sb-wrap">
      <!-- error -->
      <div v-if="blockType === 'error'" class="sb sb-error">
        <div class="sb-error__head">
          <span class="sb-error__icon" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 8v5" /><path d="M12 16.5v.01" /><path d="M10.3 4.3L2.9 17a2 2 0 0 0 1.7 3h14.8a2 2 0 0 0 1.7-3L13.7 4.3a2 2 0 0 0-3.4 0Z" /></svg>
          </span>
          <div class="sb-error__main">
            <p class="sb-error__message">{{ errorMessage }}</p>
            <p v-if="errorCode" class="sb-error__code">错误码：{{ errorCode }}</p>
          </div>
        </div>
        <details v-if="errorDetail" class="sb-details">
          <summary>查看详情</summary>
          <pre class="sb-details__body">{{ errorDetail }}</pre>
        </details>
        <div v-if="errorSuggestions.length" class="sb-suggestions">
          <p class="sb-suggestions__label">你可以试试</p>
          <div class="sb-suggestions__list">
            <button v-for="(s, i) in errorSuggestions" :key="i" type="button" class="sb-suggestion" @click="sendSuggestion(i, s)">
              <span>{{ s }}</span>
              <svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14" /><path d="M13 6l6 6-6 6" /></svg>
            </button>
          </div>
        </div>
      </div>

      <!-- quota -->
      <div v-else-if="blockType === 'quota'" class="sb sb-quota">
        <div class="sb-quota__head">
          <span class="sb-quota__icon" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M4 16a8 8 0 1 1 16 0" /><path d="M12 16l4-5" /><path d="M4 20h16" /></svg>
          </span>
          <p class="sb-quota__message">{{ quotaMessage }}</p>
        </div>
        <div v-if="quotaRemaining !== null || quotaLimit !== null" class="sb-quota__usage">
          <div class="sb-quota__row">
            <span>{{ quotaRemaining !== null ? '剩余额度' : '额度上限' }}</span>
            <strong class="sb-quota__numbers">
              <template v-if="quotaRemaining !== null">{{ quotaRemaining }}</template>
              <template v-if="quotaRemaining !== null && quotaLimit !== null"> / </template>
              <template v-if="quotaLimit !== null">{{ quotaLimit }}</template>
            </strong>
          </div>
          <div v-if="quotaPercent !== null" class="sb-quota__bar" role="progressbar" :aria-valuenow="quotaPercent" aria-valuemin="0" aria-valuemax="100" aria-label="剩余额度比例">
            <span :class="{ 'is-low': quotaPercent <= 20 }" :style="{ width: quotaPercent + '%' }"></span>
          </div>
        </div>
        <p v-if="quotaResetAt" class="sb-quota__reset">额度重置时间：{{ quotaResetAt }}</p>
      </div>

      <!-- running -->
      <div v-else-if="blockType === 'running'" class="sb sb-running">
        <span class="sb-running__spinner" aria-hidden="true"></span>
        <div class="sb-running__main">
          <p class="sb-running__stage">{{ runningStage }}</p>
          <p v-if="runningDetail" class="sb-running__detail">{{ runningDetail }}</p>
          <p v-if="runningElapsed" class="sb-running__elapsed">已用时 {{ runningElapsed }}</p>
        </div>
      </div>

      <!-- tool-trace -->
      <details v-else-if="blockType === 'tool-trace'" class="sb-trace">
        <summary class="sb-trace__summary">{{ traceSummaryText }}</summary>
        <ul v-if="traceItems.length" class="sb-trace__list">
          <li v-for="(it, i) in traceItems" :key="i" class="sb-trace__item">
            <div class="sb-trace__head">
              <span class="sb-trace__name">{{ it.title }}</span>
              <span v-if="it.label && it.label !== it.name" class="sb-trace__raw">{{ it.name }}</span>
              <span class="sb-trace__spacer"></span>
              <span v-if="it.durationText" class="sb-trace__duration">{{ it.durationText }}</span>
              <BlockStateBadge :state="it.status" />
            </div>
            <p v-if="it.summary" class="sb-trace__text">{{ it.summary }}</p>
          </li>
        </ul>
        <p v-else class="sb-trace__empty">暂无工具调用记录。</p>
      </details>

      <!-- resume -->
      <div v-else-if="blockType === 'resume'" class="sb sb-resume" :class="'is-' + resumeState">
        <span class="sb-resume__icon" aria-hidden="true">
          <svg v-if="resumeState === 'resumed'" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9" /><path d="M8 12.5l2.8 2.8L16 9.5" /></svg>
          <svg v-else-if="resumeState === 'resumable'" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M20 11a8 8 0 0 0-14.3-4.3L4 8" /><path d="M4 4v4h4" /><path d="M4 13a8 8 0 0 0 14.3 4.3L20 16" /><path d="M20 20v-4h-4" /></svg>
          <svg v-else viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9" /><path d="M12 7.5v5" /><path d="M12 16v.01" /></svg>
        </span>
        <div class="sb-resume__main">
          <div class="sb-resume__head">
            <p class="sb-resume__message">{{ resumeMessage }}</p>
            <span class="sb-resume__badge">{{ resumeMeta.label }}</span>
          </div>
          <p v-if="resumeDetail" class="sb-resume__detail">{{ resumeDetail }}</p>
        </div>
      </div>

      <!-- empty -->
      <div v-else-if="blockType === 'empty'" class="sb sb-empty">
        <span class="sb-empty__icon" aria-hidden="true">
          <svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3l1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8L12 3Z" /><path d="M18.5 15l.9 2.1 2.1.9-2.1.9-.9 2.1-.9-2.1-2.1-.9 2.1-.9.9-2.1Z" /></svg>
        </span>
        <h4 class="sb-empty__title">{{ emptyTitle }}</h4>
        <p v-if="emptyDescription" class="sb-empty__desc">{{ emptyDescription }}</p>
        <div v-if="emptyExamples.length" class="sb-empty__examples">
          <button v-for="(ex, i) in emptyExamples" :key="i" type="button" class="sb-example" @click="exampleClick(i, ex)">
            <span>{{ ex.label }}</span>
            <svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14" /><path d="M13 6l6 6-6 6" /></svg>
          </button>
        </div>
      </div>

      <!-- citations -->
      <div v-else-if="blockType === 'citations'" class="sb sb-citations-wrap">
        <ol v-if="citationItems.length" class="sb-citations">
          <li v-for="(it, i) in citationItems" :key="it.key" class="sb-cite">
            <span class="sb-cite__num" aria-hidden="true">{{ i + 1 }}</span>
            <div class="sb-cite__main">
              <div class="sb-cite__title-row">
                <span v-if="it.id" class="sb-cite__id">[{{ it.id }}]</span>
                <a v-if="it.url" class="sb-cite__title sb-cite__link" :href="it.url" target="_blank" rel="noopener noreferrer">{{ it.title }}</a>
                <span v-else class="sb-cite__title">{{ it.title }}</span>
                <span v-if="it.credibility" class="sb-cred" :class="'is-' + it.credibility">{{ it.credibilityText }}</span>
              </div>
              <p v-if="it.publisher || it.date" class="sb-cite__meta">
                <span v-if="it.publisher">{{ it.publisher }}</span>
                <span v-if="it.publisher && it.date" class="sb-cite__sep">·</span>
                <span v-if="it.date">{{ it.date }}</span>
              </p>
              <p v-if="it.note" class="sb-cite__note">{{ it.note }}</p>
            </div>
          </li>
        </ol>
        <p v-else class="sb-muted">暂无引用来源。</p>
      </div>

      <!-- ai-label -->
      <div v-else-if="blockType === 'ai-label'" class="sb-ai">
        <span class="sb-ai__spark" aria-hidden="true">✦</span>
        <span class="sb-ai__text">{{ aiText }}</span>
        <span v-if="aiModel" class="sb-ai__meta">模型：{{ aiModel }}</span>
        <span v-if="aiGeneratedAt" class="sb-ai__meta">{{ aiGeneratedAt }}</span>
        <span v-if="aiNotice" class="sb-ai__notice">{{ aiNotice }}</span>
      </div>

      <p v-else class="sb-muted">暂不支持的系统块类型：{{ block.type }}</p>
    </div>

    <template v-if="blockType === 'error' && errorRetryable" #footer>
      <div class="sb-actions">
        <button type="button" class="sb-btn is-primary" @click="retryError">重试</button>
      </div>
    </template>
    <template v-if="blockType === 'quota' && quotaAction" #footer>
      <div class="sb-actions">
        <button type="button" class="sb-btn is-primary" @click="quotaActionClick">{{ quotaAction.label }}</button>
      </div>
    </template>
    <template v-if="blockType === 'running' && runningCancellable" #footer>
      <div class="sb-actions">
        <button type="button" class="sb-btn" @click="cancelRunning">停止</button>
      </div>
    </template>
    <template v-if="blockType === 'resume' && resumeActionLabel" #footer>
      <div class="sb-actions">
        <button type="button" class="sb-btn is-primary" @click="resumeClick">{{ resumeActionLabel }}</button>
      </div>
    </template>
  </BlockShell>
</template>

<style scoped>
.sb-wrap {
  display: flex;
  flex-direction: column;
  gap: 10px;
  font-size: 14px;
  line-height: 1.55;
  color: var(--m-text, #111827);
}
.sb {
  display: flex;
  flex-direction: column;
  gap: 10px;
  font-size: 14px;
  line-height: 1.55;
  color: var(--m-text, #111827);
}
.sb-muted {
  margin: 0;
  font-size: 13px;
  color: var(--m-muted, #6b7280);
}
.sb-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  width: 100%;
}
.sb-btn {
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
.sb-btn.is-primary {
  background: var(--m-primary, #2563eb);
  border-color: var(--m-primary, #2563eb);
  color: #fff;
}
.sb-btn.is-primary:hover {
  background: var(--m-primary-hover, #1d4ed8);
  border-color: var(--m-primary-hover, #1d4ed8);
}
.sb-btn:focus-visible,
.sb-suggestion:focus-visible,
.sb-example:focus-visible,
.sb-cite__link:focus-visible {
  outline: 2px solid var(--m-primary, #2563eb);
  outline-offset: 2px;
}

/* error */
.sb-error__head {
  display: flex;
  align-items: flex-start;
  gap: 10px;
}
.sb-error__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  flex: none;
  border-radius: 10px;
  color: var(--m-danger, #dc2626);
  background: var(--m-danger-soft, #fef2f2);
}
.sb-error__main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.sb-error__message {
  margin: 0;
  font-size: 14px;
  font-weight: 500;
  line-height: 1.55;
  white-space: pre-wrap;
  word-break: break-word;
}
.sb-error__code {
  margin: 0;
  font-size: 12px;
  color: var(--m-muted, #6b7280);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  word-break: break-all;
}
.sb-details {
  font-size: 12px;
  color: var(--m-muted, #6b7280);
}
.sb-details summary {
  cursor: pointer;
  user-select: none;
  color: var(--m-muted, #6b7280);
}
.sb-details summary:hover {
  color: var(--m-text, #111827);
}
.sb-details__body {
  margin: 8px 0 0;
  padding: 8px 10px;
  max-height: 200px;
  overflow: auto;
  white-space: pre-wrap;
  word-break: break-word;
  border-radius: 8px;
  border: 1px solid var(--m-border, #e5e7eb);
  background: var(--m-bg-subtle, #f9fafb);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  line-height: 1.55;
}
.sb-suggestions {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.sb-suggestions__label {
  margin: 0;
  font-size: 12px;
  color: var(--m-muted, #6b7280);
}
.sb-suggestions__list {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.sb-suggestion {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  font-size: 13px;
  font-family: inherit;
  line-height: 1.45;
  text-align: left;
  color: var(--m-primary, #1d4ed8);
  background: var(--m-primary-soft, #eff6ff);
  border: 1px solid var(--m-primary-border, #bfdbfe);
  border-radius: 999px;
  cursor: pointer;
  transition: background 0.15s, border-color 0.15s, color 0.15s;
}
.sb-suggestion:hover {
  background: var(--m-primary, #2563eb);
  border-color: var(--m-primary, #2563eb);
  color: #fff;
}

/* quota */
.sb-quota__head {
  display: flex;
  align-items: flex-start;
  gap: 10px;
}
.sb-quota__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  flex: none;
  border-radius: 10px;
  color: var(--m-warning, #b45309);
  background: var(--m-warning-soft, #fffbeb);
}
.sb-quota__message {
  margin: 0;
  font-size: 14px;
  line-height: 1.55;
  white-space: pre-wrap;
  word-break: break-word;
}
.sb-quota__usage {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 10px 12px;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 10px;
  background: var(--m-bg-subtle, #f9fafb);
}
.sb-quota__row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  font-size: 13px;
  color: var(--m-muted, #6b7280);
}
.sb-quota__numbers {
  font-size: 14px;
  font-weight: 600;
  color: var(--m-text, #111827);
  font-variant-numeric: tabular-nums;
}
.sb-quota__bar {
  height: 6px;
  border-radius: 999px;
  background: var(--m-border, #e5e7eb);
  overflow: hidden;
}
.sb-quota__bar span {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: linear-gradient(90deg, var(--m-warning, #d97706), var(--m-primary, #2563eb));
  transition: width 0.4s ease;
}
.sb-quota__bar span.is-low {
  background: var(--m-danger, #dc2626);
}
.sb-quota__reset {
  margin: 0;
  font-size: 12px;
  color: var(--m-muted, #6b7280);
}

/* running */
.sb-running {
  flex-direction: row;
  align-items: flex-start;
  gap: 10px;
}
.sb-running__spinner {
  display: inline-block;
  box-sizing: border-box;
  width: 18px;
  height: 18px;
  flex: none;
  margin-top: 2px;
  border-radius: 50%;
  border: 2px solid var(--m-border, #e5e7eb);
  border-top-color: var(--m-primary, #2563eb);
  animation: sb-spin 0.8s linear infinite;
}
@keyframes sb-spin {
  to {
    transform: rotate(360deg);
  }
}
.sb-running__main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.sb-running__stage {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  word-break: break-word;
}
.sb-running__detail {
  margin: 0;
  font-size: 13px;
  color: var(--m-muted, #6b7280);
  white-space: pre-wrap;
  word-break: break-word;
}
.sb-running__elapsed {
  margin: 0;
  font-size: 12px;
  color: var(--m-muted, #6b7280);
  font-variant-numeric: tabular-nums;
}

/* tool-trace */
.sb-trace {
  padding: 0 12px;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 10px;
  background: var(--m-bg-subtle, #f9fafb);
}
.sb-trace__summary {
  padding: 9px 0;
  font-size: 13px;
  font-weight: 500;
  color: var(--m-text, #374151);
  cursor: pointer;
  user-select: none;
}
.sb-trace__summary:hover {
  color: var(--m-text, #111827);
}
.sb-trace__list {
  list-style: none;
  margin: 0;
  padding: 0 0 10px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.sb-trace__item {
  padding: 8px 10px;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 8px;
  background: var(--m-bg, #fff);
}
.sb-trace__head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px 8px;
}
.sb-trace__name {
  font-size: 13px;
  font-weight: 600;
  word-break: break-word;
}
.sb-trace__raw {
  font-size: 11px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  color: var(--m-muted, #6b7280);
}
.sb-trace__spacer {
  flex: 1;
}
.sb-trace__duration {
  font-size: 12px;
  color: var(--m-muted, #6b7280);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.sb-trace__text {
  margin: 4px 0 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--m-muted, #6b7280);
  white-space: pre-wrap;
  word-break: break-word;
}
.sb-trace__empty {
  margin: 0 0 10px;
  font-size: 12px;
  color: var(--m-muted, #6b7280);
}

/* resume */
.sb-resume {
  flex-direction: row;
  align-items: flex-start;
  gap: 10px;
  padding: 10px 12px;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 10px;
  background: var(--m-bg-subtle, #f9fafb);
}
.sb-resume.is-interrupted {
  border-color: var(--m-warning-border, #fde68a);
  background: var(--m-warning-soft, #fffbeb);
}
.sb-resume.is-resumable {
  border-color: var(--m-primary-border, #bfdbfe);
  background: var(--m-primary-soft, #eff6ff);
}
.sb-resume.is-resumed {
  border-color: var(--m-success-border, #bbf7d0);
  background: var(--m-success-soft, #f0fdf4);
}
.sb-resume__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  flex: none;
  border-radius: 9px;
  background: rgba(255, 255, 255, 0.72);
}
.sb-resume.is-interrupted .sb-resume__icon {
  color: var(--m-warning, #b45309);
}
.sb-resume.is-resumable .sb-resume__icon {
  color: var(--m-primary, #2563eb);
}
.sb-resume.is-resumed .sb-resume__icon {
  color: var(--m-success, #16a34a);
}
.sb-resume__main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.sb-resume__head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px 8px;
}
.sb-resume__message {
  margin: 0;
  font-size: 14px;
  font-weight: 500;
  line-height: 1.5;
  word-break: break-word;
}
.sb-resume__badge {
  flex: none;
  padding: 1px 8px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
  line-height: 1.6;
  background: rgba(255, 255, 255, 0.78);
}
.sb-resume.is-interrupted .sb-resume__badge {
  color: var(--m-warning, #b45309);
}
.sb-resume.is-resumable .sb-resume__badge {
  color: var(--m-primary, #1d4ed8);
}
.sb-resume.is-resumed .sb-resume__badge {
  color: var(--m-success, #15803d);
}
.sb-resume__detail {
  margin: 0;
  font-size: 12px;
  line-height: 1.55;
  color: var(--m-muted, #6b7280);
  white-space: pre-wrap;
  word-break: break-word;
}

/* empty */
.sb-empty {
  align-items: center;
  gap: 8px;
  padding: 16px 8px 6px;
  text-align: center;
}
.sb-empty__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 46px;
  height: 46px;
  border-radius: 14px;
  color: var(--m-primary, #2563eb);
  background: var(--m-primary-soft, #eff6ff);
}
.sb-empty__title {
  margin: 4px 0 0;
  font-size: 15px;
  font-weight: 600;
  line-height: 1.5;
}
.sb-empty__desc {
  margin: 0;
  max-width: 440px;
  font-size: 13px;
  line-height: 1.6;
  color: var(--m-muted, #6b7280);
  white-space: pre-wrap;
  word-break: break-word;
}
.sb-empty__examples {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  margin-top: 6px;
}
.sb-example {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 7px 14px;
  font-size: 13px;
  font-family: inherit;
  line-height: 1.45;
  text-align: left;
  color: var(--m-text, #111827);
  background: var(--m-bg, #fff);
  border: 1px solid var(--m-border-strong, #d1d5db);
  border-radius: 999px;
  cursor: pointer;
  transition: border-color 0.15s, color 0.15s, background 0.15s;
}
.sb-example:hover {
  border-color: var(--m-primary, #2563eb);
  color: var(--m-primary, #1d4ed8);
  background: var(--m-primary-soft, #eff6ff);
}

/* citations */
.sb-citations {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.sb-cite {
  display: flex;
  align-items: flex-start;
  gap: 10px;
}
.sb-cite__num {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  flex: none;
  margin-top: 1px;
  border-radius: 6px;
  background: var(--m-bg-subtle, #f3f4f6);
  font-size: 11px;
  font-weight: 600;
  color: var(--m-muted, #6b7280);
  font-variant-numeric: tabular-nums;
}
.sb-cite__main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.sb-cite__title-row {
  display: flex;
  align-items: flex-start;
  flex-wrap: wrap;
  gap: 4px 8px;
}
.sb-cite__id {
  margin-top: 1px;
  font-size: 12px;
  color: var(--m-muted, #6b7280);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}
.sb-cite__title {
  font-size: 13px;
  font-weight: 500;
  line-height: 1.5;
  color: var(--m-text, #111827);
  word-break: break-word;
}
.sb-cite__link {
  color: var(--m-primary, #1d4ed8);
  text-decoration: none;
}
.sb-cite__link:hover {
  text-decoration: underline;
}
.sb-cite__meta {
  margin: 0;
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  font-size: 12px;
  color: var(--m-muted, #6b7280);
}
.sb-cite__sep {
  opacity: 0.6;
}
.sb-cite__note {
  margin: 0;
  font-size: 12px;
  line-height: 1.55;
  color: var(--m-muted, #6b7280);
  white-space: pre-wrap;
  word-break: break-word;
}
.sb-cred {
  flex: none;
  padding: 0 7px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
  line-height: 1.7;
  white-space: nowrap;
}
.sb-cred.is-high {
  color: var(--m-success, #15803d);
  background: var(--m-success-soft, #dcfce7);
}
.sb-cred.is-medium {
  color: var(--m-warning, #b45309);
  background: var(--m-warning-soft, #fef3c7);
}
.sb-cred.is-low {
  color: var(--m-danger, #b91c1c);
  background: var(--m-danger-soft, #fee2e2);
}

/* ai-label */
.sb-ai {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px 8px;
  font-size: 12px;
  line-height: 1.6;
  color: var(--m-muted, #6b7280);
}
.sb-ai__spark {
  color: var(--m-primary, #2563eb);
  font-size: 12px;
  line-height: 1;
}
.sb-ai__meta {
  padding-left: 8px;
  border-left: 1px solid var(--m-border, #e5e7eb);
  color: var(--m-muted, #6b7280);
  white-space: nowrap;
}
.sb-ai__notice {
  flex-basis: 100%;
  color: var(--m-muted, #6b7280);
  opacity: 0.92;
  white-space: pre-wrap;
  word-break: break-word;
}
</style>
