<script setup lang="ts">
/**
 * Live progress cards for target-application jobs (T-0095: pure SSE).
 *
 * A tool result carries `__movo_ui: { type: 'job', jobId, title }` (v2, in
 * `payload.ui`; `pushToken` is stripped by the server) or the legacy v1 shape
 * with `pushToken`. The card subscribes directly to the platform SSE channel
 * `GET /api/jobs/{jobId}/events`; every state mutates the SAME card in place.
 * The hub is durable on the server, so a reloaded/historical message simply
 * re-subscribes and receives the current snapshot. Only historic directives
 * that still carry a `pushToken` go through the legacy register path first.
 */
import { computed, onUnmounted, reactive, watch } from 'vue'
import { getJob, getJobPreview, registerJob, streamJobEvents, type JobArtifactRef, type JobDirective, type JobPreviewMeta, type JobState } from '../../api/interactionPages'
import { notifyJobResultChange } from './jobResults'
import { requestOpenArtifact } from '../artifact/artifactStore'
import { noteUnknownUiDirective, normalizeUiRun, readUiDirective } from './movoUi'
import StepBadge from '../component/StepBadge.vue'

const props = defineProps<{
  store: { state: { order: string[]; items: Record<string, any> } }
  authToken?: string
  sessionId?: string
}>()

type CardState = JobState & {
  artifact?: JobArtifactRef | null
  /** Preview metadata from JobState.preview; html is fetched separately. */
  previewMeta?: JobPreviewMeta | null
  previewHtml?: string
  previewHtmlVersion?: number
  previewLoading?: boolean
  previewError?: string
  previewCollapsed?: boolean
}

const previewLoadingKeys = new Set<string>()

const jobs = computed<JobDirective[]>(() => {
  const out: JobDirective[] = []
  const seen = new Set<string>()
  for (const id of props.store.state.order || []) {
    const item = props.store.state.items?.[id]
    if (!item || item.kind !== 'tool' || item.status !== 'completed') continue
    const directive = readUiDirective(item.payload, item)
    if (!directive) continue
    if (directive.type !== 'job') { noteUnknownUiDirective(directive); continue }
    if (!directive.jobId || seen.has(String(directive.jobId))) continue
    const jobId = String(directive.jobId)
    seen.add(jobId)
    out.push({
      jobId,
      pushToken: directive.pushToken ? String(directive.pushToken) : undefined,
      title: directive.title || directive.pageTitle ? String(directive.title || directive.pageTitle) : undefined,
      // T-0099: flow step metadata (`ui.run`); null for agents without flows → no badge.
      run: normalizeUiRun(directive.run),
    })
  }
  return out
})

const states = reactive<Record<string, CardState>>({})
const controllers = new Map<string, AbortController>()
const started = new Set<string>()

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))
const isTerminal = (status: string | undefined) => status === 'done' || status === 'failed' || status === 'cancelled'

function applyState(jobId: string, state: JobState, fallbackTitle?: string): void {
  const previous = states[jobId] || { jobId, status: 'connecting', percent: 0, title: fallbackTitle || '生成任务' }
  if (typeof state.seq === 'number' && typeof previous.seq === 'number' && state.seq < previous.seq) return
  const artifact = state.artifact && typeof state.artifact === 'object' && state.artifact.url
    ? state.artifact
    : previous.artifact || null
  const imageUrl = (artifact && artifact.url) || state.imageUrl || previous.imageUrl || null
  const previewMeta = state.preview && typeof state.preview === 'object' ? state.preview : previous.previewMeta || null
  const merged: CardState = {
    ...previous,
    ...state,
    jobId,
    imageUrl,
    artifact,
    title: state.title || previous.title || fallbackTitle,
    previewMeta,
  }
  states[jobId] = merged
  if (state.status === 'done' || artifact) notifyJobResultChange(jobId)
  // Progressive report: as soon as the structured preview exists (even while the
  // job is still running) load the draft html; each new version refreshes it.
  if (previewMeta && Number(previewMeta.version || 0) > Number(merged.previewHtmlVersion || 0)) {
    void loadPreview(jobId, Number(previewMeta.version || 0))
  }
}

async function loadPreview(jobId: string, version: number): Promise<void> {
  const key = `${jobId}:${version}`
  if (previewLoadingKeys.has(key)) return
  previewLoadingKeys.add(key)
  const current = states[jobId]
  if (!current) return
  states[jobId] = { ...current, previewLoading: true, previewError: '' }
  try {
    const preview = await getJobPreview(jobId, { authToken: props.authToken })
    const latest = states[jobId] || current
    const latestMeta = latest.previewMeta
    if (Number(preview.version || 0) < Number(latestMeta?.version || 0)) return
    states[jobId] = {
      ...latest,
      previewHtml: preview.html,
      previewHtmlVersion: Number(preview.version || 0),
      previewMeta: {
        ...(latestMeta || { version: 0 }),
        version: Number(preview.version || 0),
        title: preview.title || latestMeta?.title,
        sections: preview.sections || latestMeta?.sections,
      },
      previewLoading: false,
      previewError: '',
    }
  } catch {
    const latest = states[jobId] || current
    states[jobId] = { ...latest, previewLoading: false, previewError: '预览暂时无法加载，任务继续生成中…' }
    // The SSE stream only carries metadata; retry the html fetch shortly.
    window.setTimeout(() => {
      const again = states[jobId]
      if (again && Number(again.previewHtmlVersion || 0) < version) void loadPreview(jobId, version)
    }, 1500)
  } finally {
    previewLoadingKeys.delete(key)
  }
}

function previewSectionsOf(jobId: string) {
  const sections = states[jobId]?.previewMeta?.sections
  return Array.isArray(sections) ? sections : []
}
function previewStatusLabel(status: string | undefined): string {
  switch (status) {
    case 'done': return '已完成'
    case 'running': return '正在生成'
    case 'failed': return '生成失败'
    case 'skipped': return '已跳过'
    default: return '等待生成'
  }
}
function togglePreview(jobId: string): void {
  const current = states[jobId]
  if (!current) return
  states[jobId] = { ...current, previewCollapsed: !current.previewCollapsed }
}
function openArtifactOf(jobId: string): void {
  const artifactId = states[jobId]?.detail?.artifactId
  if (artifactId) requestOpenArtifact(String(artifactId), props.sessionId)
}

async function start(job: JobDirective): Promise<void> {
  const jobId = job.jobId
  const ctrl = new AbortController()
  controllers.set(jobId, ctrl)
  let attempt = 0
  while (!ctrl.signal.aborted) {
    try {
      if (job.pushToken) {
        // Legacy v1 directive: register the job-scoped push token once before subscribing.
        let registered = false
        for (let i = 0; i < 40 && !ctrl.signal.aborted && !registered; i += 1) {
          registered = await registerJob({ jobId, pushToken: job.pushToken, sessionId: props.sessionId, authToken: props.authToken })
          if (!registered) await sleep(400)
        }
        if (!registered) throw new Error('legacy job registration unavailable')
      }
      await streamJobEvents(jobId, {
        authToken: props.authToken,
        signal: ctrl.signal,
        onState: (state) => applyState(jobId, state, job.title),
      })
      if (ctrl.signal.aborted) return
      if (isTerminal(states[jobId]?.status)) return
    } catch {
      if (ctrl.signal.aborted) return
      // Snapshot fallback: the stream may have dropped between reconnects.
      try {
        const snapshot = await getJob(jobId, { authToken: props.authToken })
        applyState(jobId, snapshot, job.title)
        if (isTerminal(states[jobId]?.status)) return
      } catch { /* keep retrying with backoff */ }
    }
    attempt += 1
    await sleep(Math.min(5000, 500 * 2 ** Math.min(attempt - 1, 4)))
  }
}

function ensure(list: JobDirective[]): void {
  for (const job of list) {
    if (!states[job.jobId]) {
      states[job.jobId] = { jobId: job.jobId, status: 'connecting', percent: 0, title: job.title || '生成任务', artifact: null }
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
    case 'waiting': return '等待目标应用…'
    default: return '等待目标应用…'
  }
}
function jobTitle(job: JobDirective): string {
  return states[job.jobId]?.title || job.title || '生成任务'
}
function imageUrlOf(jobId: string): string {
  return states[jobId]?.artifact?.url || states[jobId]?.imageUrl || ''
}
function resultName(jobId: string): string {
  return states[jobId]?.artifact?.fileName || states[jobId]?.detail?.downloadName || '生成结果'
}
function resultWidth(jobId: string): number | null {
  const value = states[jobId]?.artifact?.width ?? states[jobId]?.detail?.width
  return typeof value === 'number' && value > 0 ? value : null
}
function resultHeight(jobId: string): number | null {
  const value = states[jobId]?.artifact?.height ?? states[jobId]?.detail?.height
  return typeof value === 'number' && value > 0 ? value : null
}
function stageText(jobId: string): string {
  return states[jobId]?.stage || (states[jobId]?.status === 'connecting' ? '正在连接任务通道…' : '等待目标应用推送进度…')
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
        <StepBadge :run="job.run" />
        <span class="movo-job-card__badge">{{ statusLabel(states[job.jobId]?.status) }}</span>
      </div>

      <div class="movo-job-card__progress">
        <div class="movo-job-card__track">
          <div class="movo-job-card__fill" :style="{ width: percentOf(job.jobId) + '%' }"></div>
        </div>
        <span class="movo-job-card__percent">{{ percentOf(job.jobId) }}%</span>
      </div>
      <div class="movo-job-card__meta">
        <span class="movo-job-card__stage">{{ stageText(job.jobId) }}</span>
        <span class="movo-job-card__id">{{ job.jobId }}</span>
      </div>

      <!-- Progressive report preview: visible as soon as the structured outline exists,
           while the job is still "running"; regions not yet rendered show loading placeholders. -->
      <div
        v-if="states[job.jobId]?.previewMeta || states[job.jobId]?.previewHtml"
        class="movo-job-card__preview"
        :class="{ 'is-running': !isTerminal(states[job.jobId]?.status) }"
        :data-job-preview="job.jobId"
        :data-job-preview-version="states[job.jobId]?.previewHtmlVersion || 0"
        :data-job-preview-state="isTerminal(states[job.jobId]?.status) ? 'done' : 'running'"
      >
        <div class="movo-job-card__preview-head">
          <span class="movo-job-card__preview-name">实时预览 · {{ jobTitle(job) }}</span>
          <span v-if="!isTerminal(states[job.jobId]?.status)" class="movo-job-card__live" data-job-preview-live>
            <span class="movo-job-card__live-dot" aria-hidden="true"></span>任务进行中 · {{ percentOf(job.jobId) }}%
          </span>
          <span v-else class="movo-job-card__live is-done" data-job-preview-done>已完成 · 可在线编辑与导出</span>
          <span class="movo-job-card__spacer"></span>
          <button type="button" class="movo-job-card__link" data-job-preview-toggle @click="togglePreview(job.jobId)">
            {{ states[job.jobId]?.previewCollapsed ? '展开预览' : '收起预览' }}
          </button>
        </div>

        <ol v-if="previewSectionsOf(job.jobId).length" class="movo-job-card__outline" data-job-preview-outline>
          <li
            v-for="section in previewSectionsOf(job.jobId)"
            :key="section.id"
            class="movo-job-card__outline-item"
            :class="'is-' + section.status"
            :data-job-section="section.id"
            :data-job-section-status="section.status"
          >
            <span class="movo-job-card__outline-dot" aria-hidden="true"></span>
            <span class="movo-job-card__outline-title">{{ section.title }}</span>
            <span class="movo-job-card__outline-status">{{ previewStatusLabel(section.status) }}</span>
          </li>
        </ol>

        <div v-if="states[job.jobId]?.previewCollapsed" class="movo-job-card__preview-folded">
          预览已收起，任务仍在后台继续。
        </div>
        <template v-else>
          <div
            v-if="states[job.jobId]?.previewError"
            class="movo-job-card__preview-message"
            data-job-preview-error
          >{{ states[job.jobId]?.previewError }}</div>
          <div
            v-if="states[job.jobId]?.previewLoading && !states[job.jobId]?.previewHtml"
            class="movo-job-card__preview-message is-loading"
            data-job-preview-loading
          >
            <span class="movo-job-card__live-dot" aria-hidden="true"></span>正在加载结构化速览…
          </div>
          <iframe
            v-if="states[job.jobId]?.previewHtml"
            class="movo-job-card__frame"
            :srcdoc="states[job.jobId]?.previewHtml"
            sandbox=""
            loading="lazy"
            title="报告实时预览"
            data-job-preview-frame
          ></iframe>
          <div v-if="!isTerminal(states[job.jobId]?.status)" class="movo-job-card__preview-note">
            速览已可查看；尚未生成的章节显示「等待生成 / 正在生成」占位，随进度自动补全，完成前任务保持“进行中”。
          </div>
          <div v-if="states[job.jobId]?.detail?.artifactId" class="movo-job-card__preview-actions">
            <button type="button" class="movo-job-card__open" data-job-open-artifact @click="openArtifactOf(job.jobId)">
              打开文档 · 在线编辑 / 导出
            </button>
          </div>
        </template>
      </div>

      <div v-if="states[job.jobId]?.status === 'done' && imageUrlOf(job.jobId)" class="movo-job-card__result">
        <img :src="imageUrlOf(job.jobId)" :alt="jobTitle(job)" data-job-image />
        <div class="movo-job-card__caption">
          <span>{{ resultName(job.jobId) }}</span>
          <span v-if="resultWidth(job.jobId) && resultHeight(job.jobId)">{{ resultWidth(job.jobId) }} × {{ resultHeight(job.jobId) }} px</span>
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
.movo-job-card__preview { margin-top: 12px; border: 1px solid #dbeafe; border-radius: 12px; background: #f8fbff; padding: 10px 12px 12px; }
.movo-job-card__preview.is-running { border-color: #93c5fd; box-shadow: 0 0 0 3px rgba(59, 130, 246, .06); }
.movo-job-card__preview-head { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; font-size: 12.5px; }
.movo-job-card__preview-name { font-weight: 700; color: #1e293b; }
.movo-job-card__spacer { flex: 1; }
.movo-job-card__live { display: inline-flex; align-items: center; gap: 6px; padding: 2px 9px; border-radius: 999px; background: #dbeafe; color: #1e40af; font-weight: 700; font-size: 12px; }
.movo-job-card__live.is-done { background: #d1fae5; color: #065f46; }
.movo-job-card__live-dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; background: #2563eb; animation: movo-job-pulse 1.2s ease-in-out infinite; }
@keyframes movo-job-pulse { 0%, 100% { opacity: 1; } 50% { opacity: .3; } }
.movo-job-card__link { border: 0; background: transparent; color: #2563eb; font-size: 12px; cursor: pointer; padding: 2px 4px; }
.movo-job-card__outline { list-style: none; margin: 10px 0 8px; padding: 0; display: flex; flex-direction: column; gap: 4px; }
.movo-job-card__outline-item { display: flex; align-items: center; gap: 8px; font-size: 12.5px; color: #334155; }
.movo-job-card__outline-dot { width: 8px; height: 8px; border-radius: 50%; background: #cbd5e1; flex: none; }
.movo-job-card__outline-item.is-running .movo-job-card__outline-dot { background: #2563eb; animation: movo-job-pulse 1s ease-in-out infinite; }
.movo-job-card__outline-item.is-done .movo-job-card__outline-dot { background: #059669; }
.movo-job-card__outline-item.is-failed .movo-job-card__outline-dot { background: #dc2626; }
.movo-job-card__outline-title { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.movo-job-card__outline-status { margin-left: auto; flex: none; font-size: 11.5px; color: #64748b; }
.movo-job-card__outline-item.is-running .movo-job-card__outline-status { color: #1d4ed8; font-weight: 700; }
.movo-job-card__outline-item.is-done .movo-job-card__outline-status { color: #047857; }
.movo-job-card__outline-item.is-failed .movo-job-card__outline-status { color: #b91c1c; }
.movo-job-card__frame { display: block; width: 100%; height: 460px; border: 1px solid #e2e8f0; border-radius: 10px; background: #fff; margin-top: 8px; }
.movo-job-card__preview-message { margin-top: 8px; font-size: 12.5px; color: #64748b; }
.movo-job-card__preview-message.is-loading { display: flex; align-items: center; gap: 8px; color: #1d4ed8; }
.movo-job-card__preview-note { margin-top: 8px; font-size: 12px; color: #64748b; line-height: 1.6; }
.movo-job-card__preview-folded { margin-top: 8px; font-size: 12px; color: #64748b; }
.movo-job-card__preview-actions { margin-top: 10px; display: flex; gap: 8px; }
.movo-job-card__open { border: 1px solid #2563eb; background: #2563eb; color: #fff; border-radius: 8px; padding: 5px 12px; font-size: 12.5px; font-weight: 600; cursor: pointer; }
.movo-job-card__open:hover { background: #1d4ed8; }
</style>
