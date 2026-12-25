<script setup lang="ts">
// Collapsible "调用轨迹" block for one assistant turn. Renders nothing unless
// the turn actually contains tool calls. Reads the message's V3 execution store
// directly, so it updates live while streaming and after a session reload
// (the sessions API replays persisted V3 tool events into the same store).
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import type { ExecutionStoreV3 } from '../../../features/execution-v3/stores/executionStore'
import type { Locale } from '../../../locales/messages'
import {
  aggregateToolTraceView,
  formatToolTraceDuration,
  type ToolTraceStep,
} from './toolCallTrace'

const props = withDefaults(defineProps<{
  store: ExecutionStoreV3
  live?: boolean
  locale?: Locale
}>(), {
  live: false,
  locale: 'zh',
})

const expanded = ref(false)
const clock = ref(Date.now())
let timer: ReturnType<typeof setInterval> | null = null

const copy = computed(() => props.locale === 'en'
  ? {
      title: 'Tool trace',
      steps: 'steps',
      running: 'Running',
      done: 'Done',
      failed: 'Failed',
      interrupted: 'Interrupted',
      args: 'Args',
      result: 'Result',
      error: 'Error',
      noArgs: '(no arguments)',
      noResult: '(no result summary)',
      pending: 'Waiting for result…',
    }
  : {
      title: '调用轨迹',
      steps: '步',
      running: '运行中',
      done: '完成',
      failed: '失败',
      interrupted: '已中断',
      args: '参数',
      result: '结果',
      error: '错误',
      noArgs: '（无参数）',
      noResult: '（无结果摘要）',
      pending: '等待结果…',
    })

const trace = computed(() => aggregateToolTraceView(props.store.state, clock.value))
const durationText = computed(() => formatToolTraceDuration(trace.value.durationMs))
const ticking = computed(() => props.live && trace.value.running > 0)

watch(ticking, (running) => {
  if (timer !== null) {
    clearInterval(timer)
    timer = null
  }
  clock.value = Date.now()
  if (running) timer = setInterval(() => { clock.value = Date.now() }, 250)
}, { immediate: true })

onBeforeUnmount(() => {
  if (timer !== null) clearInterval(timer)
  timer = null
})

function statusLabel(step: ToolTraceStep): string {
  if (step.status === 'running') return copy.value.running
  if (step.status === 'done') return copy.value.done
  if (step.rawStatus === 'cancelled' || step.rawStatus === 'abandoned') return copy.value.interrupted
  return copy.value.failed
}

function stepResultText(step: ToolTraceStep): string {
  if (step.resultSummary) return step.resultSummary
  return step.status === 'running' ? copy.value.pending : copy.value.noResult
}
</script>

<template>
  <section
    v-if="trace.total > 0"
    class="tool-trace"
    :class="{ 'tool-trace--open': expanded }"
    data-tool-trace
    :data-tool-trace-count="trace.total"
    :data-tool-trace-running="trace.running"
    :data-tool-trace-failed="trace.failed"
  >
    <button
      type="button"
      class="tool-trace__toggle"
      :aria-expanded="expanded"
      data-tool-trace-toggle
      @click="expanded = !expanded"
    >
      <svg class="tool-trace__chevron" viewBox="0 0 24 24" aria-hidden="true">
        <path d="m9 18 6-6-6-6" />
      </svg>
      <span class="tool-trace__title">{{ copy.title }}</span>
      <span class="tool-trace__count">{{ trace.total }} {{ copy.steps }}</span>
      <span
        v-if="trace.running > 0"
        class="tool-trace__badge tool-trace__badge--running"
        data-tool-trace-status="running"
      >{{ copy.running }}</span>
      <span
        v-else-if="trace.failed > 0"
        class="tool-trace__badge tool-trace__badge--failed"
        data-tool-trace-status="failed"
      >{{ trace.failed }} {{ copy.failed }}</span>
      <span v-if="durationText" class="tool-trace__duration">{{ durationText }}</span>
    </button>

    <ol v-if="expanded" class="tool-trace__steps" data-tool-trace-steps>
      <li
        v-for="(step, index) in trace.steps"
        :key="step.id"
        class="tool-trace__step"
        :data-tool-trace-step="step.name"
        :data-tool-trace-step-status="step.status"
      >
        <div class="tool-trace__step-head">
          <span class="tool-trace__index">{{ index + 1 }}</span>
          <span class="tool-trace__name">{{ step.name }}</span>
          <span class="tool-trace__status" :class="`tool-trace__status--${step.status}`">
            <span class="tool-trace__dot" aria-hidden="true"></span>{{ statusLabel(step) }}
          </span>
          <span v-if="step.durationMs !== null" class="tool-trace__step-duration">{{ formatToolTraceDuration(step.durationMs) }}</span>
        </div>
        <dl class="tool-trace__detail">
          <div class="tool-trace__row">
            <dt>{{ copy.args }}</dt>
            <dd data-tool-trace-args>{{ step.argsSummary || copy.noArgs }}</dd>
          </div>
          <div v-if="step.errorSummary" class="tool-trace__row tool-trace__row--error">
            <dt>{{ copy.error }}</dt>
            <dd data-tool-trace-error>{{ step.errorSummary }}</dd>
          </div>
          <div v-else class="tool-trace__row">
            <dt>{{ copy.result }}</dt>
            <dd data-tool-trace-result>{{ stepResultText(step) }}</dd>
          </div>
        </dl>
      </li>
    </ol>
  </section>
</template>

<style scoped>
.tool-trace {
  --tt-bg: var(--mv-surface-2, #f8fafc);
  --tt-surface: var(--mv-surface, #ffffff);
  --tt-border: var(--mv-border, #e2e8f0);
  --tt-text: var(--mv-text, #1e293b);
  --tt-text-strong: var(--mv-text-strong, #0f172a);
  --tt-muted: var(--mv-text-muted, #64748b);
  --tt-subtle: var(--mv-text-subtle, #94a3b8);
  --tt-brand: var(--mv-brand, #2563eb);
  --tt-brand-soft: var(--mv-brand-soft, #eff6ff);
  --tt-success: var(--mv-success, #059669);
  --tt-warning: var(--mv-warning, #b45309);
  --tt-danger: var(--mv-danger, #dc2626);
  --tt-radius: var(--mv-radius, 12px);
  --tt-radius-sm: var(--mv-radius-sm, 8px);
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin: 4px 0 10px;
  color: var(--tt-text);
  font-size: 13px;
  line-height: 20px;
}

.tool-trace__toggle {
  display: inline-flex;
  width: fit-content;
  max-width: 100%;
  min-height: 32px;
  align-items: center;
  gap: 6px;
  padding: 3px 10px 3px 6px;
  border: 1px solid var(--tt-border);
  border-radius: var(--mv-radius-pill, 999px);
  background: var(--tt-bg);
  color: var(--tt-muted);
  cursor: pointer;
  font: inherit;
  font-weight: 600;
  transition: border-color 0.15s ease, color 0.15s ease, background-color 0.15s ease;
}
.tool-trace__toggle:hover {
  border-color: var(--mv-border-strong, #cbd5e1);
  color: var(--tt-text-strong);
}
.tool-trace__toggle:focus-visible {
  outline: 2px solid var(--tt-brand);
  outline-offset: 2px;
}
.tool-trace__chevron {
  width: 15px;
  height: 15px;
  flex: none;
  fill: none;
  stroke: currentColor;
  stroke-width: 2;
  stroke-linecap: round;
  stroke-linejoin: round;
  transform: rotate(0deg);
  transition: transform 0.18s ease;
}
.tool-trace--open .tool-trace__chevron { transform: rotate(90deg); }
.tool-trace__title { color: var(--tt-text-strong); }
.tool-trace__count {
  padding: 0 6px;
  border-radius: var(--mv-radius-pill, 999px);
  background: var(--tt-brand-soft);
  color: var(--tt-brand);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}
.tool-trace__badge {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  font-weight: 600;
}
.tool-trace__badge--running { color: var(--tt-brand); }
.tool-trace__badge--failed { color: var(--tt-danger); }
.tool-trace__badge--running::before {
  content: '';
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
  animation: tool-trace-pulse 1.1s ease-in-out infinite;
}
.tool-trace__duration {
  color: var(--tt-subtle);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  font-weight: 500;
}

.tool-trace__steps {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.tool-trace__step {
  padding: 8px 10px;
  border: 1px solid var(--tt-border);
  border-radius: var(--tt-radius-sm);
  background: var(--tt-surface);
  box-shadow: var(--mv-shadow, 0 1px 2px rgba(15, 23, 42, 0.05));
}
.tool-trace__step-head {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.tool-trace__index {
  display: inline-flex;
  width: 18px;
  height: 18px;
  flex: none;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  background: var(--tt-bg);
  color: var(--tt-muted);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
  font-weight: 600;
}
.tool-trace__name {
  min-width: 0;
  flex: 1 1 auto;
  overflow: hidden;
  color: var(--tt-text-strong);
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.tool-trace__status {
  display: inline-flex;
  flex: none;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  font-weight: 600;
}
.tool-trace__dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
}
.tool-trace__status--running { color: var(--tt-brand); }
.tool-trace__status--running .tool-trace__dot { animation: tool-trace-pulse 1.1s ease-in-out infinite; }
.tool-trace__status--done { color: var(--tt-success); }
.tool-trace__status--failed { color: var(--tt-danger); }
.tool-trace__step-duration {
  flex: none;
  min-width: 3.2em;
  color: var(--tt-subtle);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  text-align: right;
}

.tool-trace__detail {
  display: flex;
  flex-direction: column;
  gap: 3px;
  margin: 6px 0 0;
  padding: 6px 0 0 26px;
  border-top: 1px dashed var(--tt-border);
}
.tool-trace__row {
  display: flex;
  gap: 8px;
  min-width: 0;
  font-size: 12px;
  line-height: 18px;
}
.tool-trace__row dt {
  flex: none;
  width: 3em;
  color: var(--tt-subtle);
  font-weight: 600;
}
.tool-trace__row dd {
  min-width: 0;
  flex: 1 1 auto;
  margin: 0;
  color: var(--tt-muted);
  overflow-wrap: anywhere;
  word-break: break-word;
}
.tool-trace__row--error dd { color: var(--tt-danger); }

@keyframes tool-trace-pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.3; }
}

/* Dark mode keeps the legacy dark chat surface: do not let the light theme
   tokens paint a white card on the dark canvas. */
:global(html.theme-dark) .tool-trace {
  --tt-bg: #1e293b;
  --tt-surface: #0f172a;
  --tt-border: #334155;
  --tt-text: #e2e8f0;
  --tt-text-strong: #f8fafc;
  --tt-muted: #94a3b8;
  --tt-subtle: #64748b;
  --tt-brand: #60a5fa;
  --tt-brand-soft: #1e3a5f;
  --tt-success: #34d399;
  --tt-warning: #fbbf24;
  --tt-danger: #f87171;
  --mv-shadow: none;
}

@media (prefers-reduced-motion: reduce) {
  .tool-trace__chevron { transition: none; }
  .tool-trace__badge--running::before,
  .tool-trace__status--running .tool-trace__dot { animation: none; }
}
@media (max-width: 640px) {
  .tool-trace__detail { padding-left: 4px; }
  .tool-trace__row { flex-direction: column; gap: 0; }
  .tool-trace__row dt { width: auto; }
}
</style>
