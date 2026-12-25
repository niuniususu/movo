<script setup lang="ts">
/**
 * Live progress cards for target-application jobs.
 *
 * A tool result carries `__movo_ui: { type: 'job', jobId, pushToken, title }`.
 * The card registers the job (job-scoped push token) with MOVO and subscribes
 * to the platform SSE channel; every pushed state mutates the SAME card in
 * place. When the target application pushes `status: 'done'` with an imageUrl,
 * the finished picture renders inside the card.
 */
import { computed, onUnmounted, reactive, watch } from 'vue'
import { registerJob, streamJobEvents, type JobDirective, type JobState } from '../../api/interactionPages'
import { readUiDirective } from './movoUi'
import { rememberJobResult } from './jobResults'

const props = defineProps<{
  store: { state: { order: string[]; items: Record<string, any> } }
  authToken?: string
  sessionId?: string
}>()

const jobs = computed<JobDirective[]>(() => {
  const out: JobDirective[] = []
  const seen = new Set<string>()
  for (const id of props.store.state.order || []) {
    const item = props.store.state.items?.[id]
    if (!item || item.kind !== 'tool' || item.status !== 'completed') continue
    const directive = readUiDirective(item.payload)
    if (!directive || directive.type !== 'job' || !directive.jobId) continue
    if (seen.has(directive.jobId)) continue
    seen.add(directive.jobId)
    out.push({ jobId: String(directive.jobId), pushToken: directive.pushToken ? String(directive.pushToken) : undefined, title: directive.title ? String(directive.title) : undefined })
  }
  return out
})

const states = reactive<Record<string, JobState>>({})
const controllers = new Map<string, AbortController>()
const started = new Set<string>()

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

async function start(job: JobDirective): Promise<void> {
  const ctrl = new AbortController()
  controllers.set(job.jobId, ctrl)
  for (let attempt = 0; attempt < 60 && !ctrl.signal.aborted; attempt += 1) {
    if (!job.pushToken) {
      states[job.jobId] = { ...states[job.jobId], status: 'waiting' }
      return
    }
    const registered = await registerJob({ jobId: job.jobId, pushToken: job.pushToken, sessionId: props.sessionId, authToken: props.authToken })
    if (!registered) {
      await sleep(400)
      continue
    }
    try {
      await streamJobEvents(job.jobId, {
        authToken: props.authToken,
        signal: ctrl.signal,
        onState: (state) => {
          const previous = states[job.jobId] || { jobId: job.jobId, status: 'queued', percent: 0 }
          states[job.jobId] = { ...previous, ...state, jobId: job.jobId }
          rememberJobResult(job.jobId, job.title || '生成结果', states[job.jobId])
        },
      })
      const status = states[job.jobId]?.status
      if (status === 'done' || status === 'failed' || status === 'cancelled') return
    } catch {
      if (ctrl.signal.aborted) return
    }
    await sleep(600)
  }
}

function ensure(list: JobDirective[]): void {
  for (const job of list) {
    if (!states[job.jobId]) {
      states[job.jobId] = { jobId: job.jobId, status: 'connecting', percent: 0, title: job.title || '生成任务' }
    }
    if (started.has(job.jobId)) continue
    started.add(job.jobId)
    void start(job)
  }
}

watch(jobs, (list) => ensure(list), { immediate: true, deep: true })

onUnmounted(() => {
  for (const controller of controllers.values()) controller.abort()
  controllers.clear()
})

function percentOf(jobId: string): number {
  const value = Number(states[jobId]?.percent ?? 0)
  return Math.max(0, Math.min(100, Math.round(Number.isFinite(value) ? value : 0)))
}
function statusLabel(status: string | undefined): string {
  switch (status) {
    case 'done': return '已完成'
    case 'failed': return '生成失败'
    case 'cancelled': return '已取消'
    case 'queued': return '排队中'
    case 'rendering':
    case 'running': return '生成中'
    case 'connecting': return '连接中'
    default: return '准备中'
  }
}
function jobTitle(job: JobDirective): string {
  return states[job.jobId]?.title || job.title || '生成任务'
}
</script>

<template>
  <div v-if="jobs.length" class="movo-job-cards" data-movo-job-cards>
    <div
      v-for="job in jobs"
      :key="job.jobId"
      class="movo-job-card"
      :class="{ 'is-done': states[job.jobId]?.status === 'done', 'is-failed': states[job.jobId]?.status === 'failed' }"
      :data-job-card="job.jobId"
      :data-job-status="states[job.jobId]?.status || 'connecting'"
      :data-job-percent="percentOf(job.jobId)"
    >
      <div class="movo-job-card__head">
        <div class="movo-job-card__title">
          <span class="movo-job-card__glyph" aria-hidden="true">
            <svg v-if="states[job.jobId]?.status !== 'done'" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">
              <path d="M4 7h16M4 12h10M4 17h7" />
            </svg>
            <svg v-else viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">
              <path d="M20 6 9 17l-5-5" />
            </svg>
          </span>
          {{ jobTitle(job) }}
        </div>
        <span class="movo-job-card__badge">{{ statusLabel(states[job.jobId]?.status) }}</span>
      </div>

      <div class="movo-job-card__progress">
        <div class="movo-job-card__track">
          <div class="movo-job-card__fill" :style="{ width: percentOf(job.jobId) + '%' }"></div>
        </div>
        <span class="movo-job-card__percent">{{ percentOf(job.jobId) }}%</span>
      </div>
      <div class="movo-job-card__meta">
        <span class="movo-job-card__stage">{{ states[job.jobId]?.stage || '等待目标应用推送进度…' }}</span>
        <span class="movo-job-card__id">{{ job.jobId }}</span>
      </div>

      <div v-if="states[job.jobId]?.status === 'done' && states[job.jobId]?.imageUrl" class="movo-job-card__result">
        <img :src="states[job.jobId]!.imageUrl" :alt="jobTitle(job)" data-job-image />
        <div class="movo-job-card__caption">
          <span>{{ states[job.jobId]?.detail?.downloadName || '生成结果' }}</span>
          <span v-if="states[job.jobId]?.detail?.width">{{ states[job.jobId]!.detail!.width }} × {{ states[job.jobId]?.detail?.height }} px</span>
        </div>
      </div>
      <div v-else-if="states[job.jobId]?.status === 'failed'" class="movo-job-card__error">
        {{ states[job.jobId]?.stage || '生成失败，请重试' }}
      </div>
    </div>
  </div>
</template>

<style scoped>
.movo-job-cards { display: flex; flex-direction: column; gap: 12px; margin: 14px 0 4px; }
.movo-job-card {
  border: 1px solid rgba(148, 163, 184, .35);
  border-radius: 14px;
  background: #fff;
  padding: 14px 16px 12px;
  box-shadow: 0 1px 2px rgba(15, 23, 42, .04);
  color: #0f172a;
}
.movo-job-card.is-done { border-color: rgba(16, 185, 129, .4); }
.movo-job-card.is-failed { border-color: rgba(239, 68, 68, .4); }
.movo-job-card__head { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.movo-job-card__title { display: flex; align-items: center; gap: 8px; font-size: 14px; font-weight: 700; }
.movo-job-card__glyph { display: inline-grid; place-items: center; width: 26px; height: 26px; border-radius: 8px; background: #eff6ff; color: #2563eb; }
.movo-job-card.is-done .movo-job-card__glyph { background: #ecfdf5; color: #059669; }
.movo-job-card__badge { flex: none; font-size: 12px; padding: 2px 9px; border-radius: 999px; background: #f1f5f9; color: #475569; }
.movo-job-card.is-done .movo-job-card__badge { background: #ecfdf5; color: #047857; }
.movo-job-card__progress { display: flex; align-items: center; gap: 10px; margin-top: 12px; }
.movo-job-card__track { flex: 1; height: 8px; border-radius: 999px; background: #e2e8f0; overflow: hidden; }
.movo-job-card__fill { height: 100%; border-radius: 999px; background: linear-gradient(90deg, #60a5fa, #2563eb); transition: width .3s ease; }
.movo-job-card.is-done .movo-job-card__fill { background: linear-gradient(90deg, #34d399, #059669); }
.movo-job-card__percent { flex: none; width: 42px; text-align: right; font-size: 13px; font-variant-numeric: tabular-nums; font-weight: 700; color: #1e293b; }
.movo-job-card__meta { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-top: 8px; font-size: 12px; color: #64748b; }
.movo-job-card__id { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 11px; opacity: .75; }
.movo-job-card__result { margin-top: 14px; border-top: 1px dashed #e2e8f0; padding-top: 14px; }
.movo-job-card__result img { display: block; width: 100%; max-width: 460px; height: auto; border-radius: 10px; border: 1px solid #e2e8f0; background: #f8fafc; }
.movo-job-card__caption { display: flex; justify-content: space-between; gap: 10px; max-width: 460px; margin-top: 8px; font-size: 12px; color: #64748b; }
.movo-job-card__error { margin-top: 10px; font-size: 13px; color: #b91c1c; }
</style>
