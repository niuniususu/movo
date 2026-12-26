<script setup lang="ts">
/**
 * In-conversation rendering of an agent-bound HTML interaction page.
 *
 * The page decides where it is shown: `display: "inline"` on the agent's
 * `pages[]` entry renders the form right in the message stream (this card);
 * anything else keeps the drawer behaviour of `InteractionDrawerHost`.
 *
 * The card is driven by the same server-side interaction record as the drawer:
 * it fetches the published page (to learn `display` + `html`) and the record
 * (`status`/`expiresAt`/`data`), shares status through `interactionStore`, and
 * submits with `POST /interactions/{id}/submit`; the returned
 * `continuation.text` is emitted upward so ChatWindow sends it as the next user
 * message. Submitting / cancelling / expiring flips the card in place.
 *
 * T-0098: the iframe runs in an opaque origin (`sandbox="allow-scripts
 * allow-forms"`). The card can no longer read the frame document to measure
 * its height or collect labels; the injected form bridge reports the height
 * over postMessage and adds the standard file upload helper. See `./README.md`.
 */
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
import {
  InteractionHttpError,
  cancelInteraction,
  getInteraction,
  getInteractionPage,
  submitInteraction,
  type InteractionPage,
} from '../../api/interactionPages'
import { interactionRecords, mergeInteractionRecord } from './interactionStore'
import { createFileUploadBridge, injectFormBridge, mergeFormLabels, normalizeFormMeta, resolveFileFieldOptions } from './formBridge'
import type { InteractionFormMeta } from './formBridge'
import type { MovoUiRun } from './movoUi'
import StepBadge from '../component/StepBadge.vue'

const props = defineProps<{
  interactionId: string
  pageId?: string
  authToken?: string
  sessionId?: string
  /** T-0099: flow step metadata from the `open_form` directive (no run → no badge). */
  run?: MovoUiRun | Record<string, any> | null
}>()

const emit = defineEmits<{
  (e: 'send-continuation', text: string): void
}>()

const page = ref<InteractionPage | null>(null)
const pageChecked = ref(false)
const loading = ref(false)
const missing = ref(false)
const submitting = ref(false)
const notice = ref('')
const now = ref(Date.now())
const frame = ref<HTMLIFrameElement | null>(null)
const frameHeight = ref(640)
let frameLoaded = false
let clockTimer: number | undefined
let lastProbe = 0
let windowBound = false
/** Deferred `movo:form-submit` payload while an upload of the same form is still in flight. */
let deferredSubmit: any = null
/** Last height reported by the injected bridge (opaque-origin iframe → postMessage only). */
let lastBridgeHeight = 0
/**
 * LABELS-01: human labels / optionKeys computed inside the opaque iframe by
 * the injected bridge (`movo:form-meta`); replaces DOM derivation.
 */
let pageMeta: InteractionFormMeta | null = null

const record = computed(() => interactionRecords[props.interactionId] || null)
const status = computed(() => String(record.value?.status || 'pending'))
const isInline = computed(() => page.value?.display === 'inline')
const pageTitle = computed(() => record.value?.pageTitle || page.value?.title || '交互页')
const srcdoc = computed(() => (page.value ? injectFormBridge(page.value.html) : ''))

function postToFrame(message: Record<string, any>): void {
  try { frame.value?.contentWindow?.postMessage(message, '*') } catch { /* iframe gone */ }
}

/**
 * Host half of the standard file-field helper: uploads with the host-held auth
 * token (`POST /api/uploads`) on behalf of the opaque-origin page.
 */
const uploader = createFileUploadBridge({
  getAuthToken: () => props.authToken || undefined,
  getFieldOptions: (bind) => resolveFileFieldOptions(page.value?.schema, bind),
  post: (message) => postToFrame(message),
  onError: ({ message }) => { notice.value = message },
})

const visible = computed(() => pageChecked.value && isInline.value && !missing.value
  && ['pending', 'expired', 'cancelled'].includes(status.value))

const statusLabel = computed(() => {
  switch (status.value) {
    case 'pending': return '等待确认'
    case 'submitted': return '已提交'
    case 'expired': return '已过期'
    case 'cancelled': return '已取消'
    default: return status.value
  }
})

function toMillis(value: unknown): number | null {
  if (value === null || value === undefined || value === '') return null
  if (typeof value === 'number' && Number.isFinite(value)) return value < 1e12 ? value * 1000 : value
  if (typeof value === 'string') {
    const text = value.trim()
    if (!text) return null
    if (/^\d+(\.\d+)?$/.test(text)) {
      const n = Number(text)
      return n < 1e12 ? n * 1000 : n
    }
    const parsed = Date.parse(text)
    return Number.isFinite(parsed) ? parsed : null
  }
  return null
}

const remainingMs = computed<number | null>(() => {
  const current = record.value
  if (!current || current.status !== 'pending') return null
  const end = toMillis(current.expiresAt)
  if (end === null) return null
  return end - now.value
})

const remainingText = computed(() => {
  if (status.value !== 'pending') return ''
  const ms = remainingMs.value
  if (ms === null) return ''
  if (ms <= 0) return '剩余时间已到，正在刷新状态…'
  const total = Math.ceil(ms / 1000)
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const seconds = total % 60
  if (hours > 0) return `剩余 ${hours} 小时 ${minutes} 分`
  return `剩余 ${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`
})

function submitErrorText(code: string): string {
  switch (code) {
    case 'interaction_expired': return '本次交互已过期，请重新打开后填写。'
    case 'interaction_cancelled': return '本次交互已取消，请重新打开后填写。'
    case 'interaction_already_submitted': return '本次交互已提交，无需重复提交。'
    case 'interaction_not_found': return '交互记录不存在或已失效。'
    default: return '提交失败，请稍后重试。'
  }
}

function statusFromErrorCode(code: string): string | null {
  if (code === 'interaction_expired') return 'expired'
  if (code === 'interaction_cancelled') return 'cancelled'
  if (code === 'interaction_already_submitted') return 'submitted'
  return null
}

async function refreshRecord(): Promise<boolean> {
  try {
    const fresh = await getInteraction(props.interactionId, { authToken: props.authToken })
    mergeInteractionRecord(fresh)
    return true
  } catch (error) {
    if (error instanceof InteractionHttpError && error.status === 404) {
      missing.value = true
    }
    return false
  }
}

async function init(): Promise<void> {
  if (loading.value) return
  loading.value = true
  missing.value = false
  try {
    let pg = props.pageId
      ? await getInteractionPage(props.pageId, { sessionId: props.sessionId, authToken: props.authToken })
      : null
    if (!pg) {
      // No pageId on the directive (defensive): read the record first, then its page.
      if (await refreshRecord()) {
        const pageId = record.value?.pageId
        if (pageId) pg = await getInteractionPage(pageId, { sessionId: props.sessionId, authToken: props.authToken })
      }
    }
    page.value = pg
    pageChecked.value = true
    if (!pg || pg.display !== 'inline') return
    if (!record.value) await refreshRecord()
    // Refresh status from the server every time the card appears (it may have expired
    // while the conversation was closed); keep the cached record if the call fails.
    await refreshRecord()
  } finally {
    loading.value = false
  }
}

/* ------------------------------------------------------------------ */
/* iframe bridge (movo:form-init / movo:form-ready / movo:form-submit)  */
/* ------------------------------------------------------------------ */

function postInit(): void {
  const win = frame.value?.contentWindow
  if (!props.pageId && !page.value?.id) return
  if (!record.value || !win || !frameLoaded) return
  let data: Record<string, any> = {}
  try { data = record.value.data ? JSON.parse(JSON.stringify(record.value.data)) : {} } catch { data = {} }
  win.postMessage({ type: 'movo:form-init', pageId: page.value?.id || props.pageId, data }, '*')
}

/**
 * Apply a document height reported by the injected bridge (`movo:form-height`).
 * Tall forms scroll inside the card (the page's own sticky submit bar stays
 * pinned at the bottom of the iframe); cap the card so the whole header + form
 * header stays visible in the conversation instead of pushing its top off-screen.
 * The frame is opaque-origin, so this message is the only way to measure it.
 */
function applyFrameHeight(rawHeight: unknown): void {
  const height = Number(rawHeight)
  if (!Number.isFinite(height) || height <= 120 || height > 100000) return
  lastBridgeHeight = height
  const viewport = typeof window !== 'undefined' ? window.innerHeight : 1000
  const maxHeight = Math.max(360, Math.min(860, Math.round(viewport * 0.68)))
  frameHeight.value = Math.min(Math.max(height + 2, 320), maxHeight)
}

function onFrameLoad(): void {
  frameLoaded = true
  // A freshly loaded document starts with no uploaded refs of its own.
  uploader.reset()
  deferredSubmit = null
  lastBridgeHeight = 0
  pageMeta = null
  postInit()
  void nextTick(() => requestAnimationFrame(() => {
    if (lastBridgeHeight <= 0) applyFrameHeight(640)
  }))
}

function cleanLabel(value: unknown): string {
  return String(value ?? '').replace(/\s+/g, ' ').trim()
}

function selectorValue(value: string): string {
  return value.replace(/\\/g, '\\\\').replace(/"/g, '\\"')
}

/** Human labels for submitted values, read from the page DOM (`label[for]`, radios, selects). */
function collectLabels(values: Record<string, any>): { labels: Record<string, string>; optionKeys: string[] } {
  const out: Record<string, string> = {}
  const optionKeys: string[] = []
  let doc: Document | null = null
  try { doc = frame.value?.contentDocument || null } catch { doc = null }
  for (const key of Object.keys(values)) {
    let label = ''
    if (doc) {
      try {
        const bound = doc.querySelector(`[data-bind="${selectorValue(key)}"]`) as HTMLElement | null
        if (bound) {
          const id = bound.getAttribute('id') || ''
          if (id) label = cleanLabel(doc.querySelector(`label[for="${selectorValue(id)}"]`)?.textContent)
          if (!label) {
            const host = bound.closest('label')
            label = cleanLabel(host?.querySelector('.name, .label, strong, h3, h4')?.textContent || host?.textContent)
          }
          if (!label) label = cleanLabel(bound.getAttribute('aria-label') || bound.getAttribute('placeholder'))
        }
        if (!label) {
          const names = [key]
          if (key.endsWith('Id') && key.length > 2) names.push(key.slice(0, -2))
          let control: HTMLElement | null = null
          for (const name of names) {
            control = (doc.querySelector(`input[name="${selectorValue(name)}"]:checked`)
              || doc.querySelector(`select[name="${selectorValue(name)}"]`)) as HTMLElement | null
            if (control) break
          }
          if (control) {
            const host = control.closest('label')
            label = cleanLabel(host?.querySelector('.t-name, .name, .label, strong, h3, h4')?.textContent || host?.textContent)
            if (label) optionKeys.push(key)
          }
        }
      } catch { label = '' }
    }
    out[key] = (label || key).slice(0, 60)
  }
  return { labels: out, optionKeys }
}

function emitSubmitMessage(msg: any): void {
  // Re-read state at emit time: the page or submitting flag may have changed while waiting.
  if (!page.value || submitting.value) return
  if (String(msg.pageId || '') !== page.value.id) return
  if (submitting.value) return
  // Merge the helper's uploaded refs: values[bind] becomes [{fileId,name,size,mime}].
  const values = uploader.mergeValues(msg.values && typeof msg.values === 'object' ? msg.values : {})
  const pageLabels = msg.labels && typeof msg.labels === 'object' ? msg.labels : {}
  const derived = collectLabels(values)
  // Page explicit labels win; then the in-iframe metadata; then DOM fallback; then the key.
  const { labels, optionKeys } = mergeFormLabels(values, derived, pageMeta, pageLabels, msg.optionKeys)
  notice.value = ''
  void doSubmit({
    pageId: page.value.id,
    action: String(msg.action || 'submit'),
    values,
    labels,
    optionKeys,
  })
}

function onMessage(event: MessageEvent): void {
  if (event.source !== frame.value?.contentWindow) return
  const msg = event.data
  if (!msg || typeof msg !== 'object' || !page.value) return
  // File helper protocol (movo:file-selection / movo:file-upload-request): handled here,
  // never treated as form events.
  if (uploader.handleMessage(msg)) return
  if (msg.type === 'movo:form-meta') {
    // LABELS-01: labels/optionKeys computed inside the opaque iframe.
    pageMeta = normalizeFormMeta(msg)
    return
  }
  if (msg.type === 'movo:form-height') {
    if (status.value === 'pending') applyFrameHeight(msg.height)
    return
  }
  if (msg.type === 'movo:form-ready') {
    postInit()
    return
  }
  if (msg.type === 'movo:form-submit') {
    if (String(msg.pageId || '') !== page.value.id) return
    if (submitting.value) return
    if (uploader.isBusy()) {
      // Submitted while a file is still uploading: wait for uploads to settle,
      // then submit with the refs that actually succeeded.
      deferredSubmit = msg
      void uploader.waitIdle().then(() => {
        if (deferredSubmit !== msg) return
        deferredSubmit = null
        emitSubmitMessage(msg)
      })
      return
    }
    deferredSubmit = null
    emitSubmitMessage(msg)
  }
}

async function doSubmit(payload: { pageId: string; action: string; values: Record<string, any>; labels?: Record<string, string>; optionKeys?: string[] }): Promise<void> {
  const current = record.value
  if (!current || submitting.value) return
  submitting.value = true
  notice.value = ''
  try {
    const response = await submitInteraction(current.id, {
      action: payload.action,
      values: payload.values,
      labels: payload.labels,
      optionKeys: payload.optionKeys,
    }, { authToken: props.authToken })
    mergeInteractionRecord(response.interaction)
    const text = response.continuation && typeof response.continuation.text === 'string'
      ? response.continuation.text
      : ''
    if (text) emit('send-continuation', text)
  } catch (error) {
    if (error instanceof InteractionHttpError) {
      const fallback = statusFromErrorCode(error.code)
      if (fallback && record.value) {
        mergeInteractionRecord({ ...record.value, status: fallback })
      }
      await refreshRecord()
      if (!missing.value) notice.value = submitErrorText(error.code)
    } else {
      notice.value = '提交失败，请稍后重试。'
    }
  } finally {
    submitting.value = false
  }
}

async function onCancel(): Promise<void> {
  const current = record.value
  if (!current || submitting.value || current.status !== 'pending') return
  submitting.value = true
  notice.value = ''
  try {
    const updated = await cancelInteraction(current.id, { authToken: props.authToken })
    mergeInteractionRecord(updated)
  } catch (error) {
    if (error instanceof InteractionHttpError) {
      await refreshRecord()
      if (!missing.value) notice.value = error.code === 'interaction_expired' ? '本次交互已过期，请重新打开后填写。' : '取消失败，请稍后重试。'
    } else {
      notice.value = '取消失败，请稍后重试。'
    }
  } finally {
    submitting.value = false
  }
}

function tick(): void {
  now.value = Date.now()
  const current = record.value
  if (!current || current.status !== 'pending') return
  const end = toMillis(current.expiresAt)
  if (end === null || Date.now() < end) return
  if (Date.now() - lastProbe < 4000) return
  lastProbe = Date.now()
  void refreshRecord()
}

function onWindowResize(): void {
  if (lastBridgeHeight > 0) applyFrameHeight(lastBridgeHeight)
}

onMounted(() => {
  clockTimer = window.setInterval(tick, 1000)
  window.addEventListener('message', onMessage)
  windowBound = true
  window.addEventListener('resize', onWindowResize)
  void init()
})

onUnmounted(() => {
  if (clockTimer !== undefined) window.clearInterval(clockTimer)
  if (windowBound) window.removeEventListener('message', onMessage)
  window.removeEventListener('resize', onWindowResize)
})
</script>

<template>
  <div v-if="visible" class="movo-inline-interaction" data-movo-inline-interaction :data-inline-interaction="interactionId" :data-inline-status="status">
    <template v-if="!record">
      <div class="movo-inline-skeleton" data-inline-loading>正在加载表单…</div>
    </template>
    <div v-else-if="status === 'pending' && page" class="movo-inline-card" data-inline-card>
      <div class="movo-inline-head" role="status">
        <span class="movo-inline-dot" aria-hidden="true"></span>
        <span class="movo-inline-status">{{ statusLabel }}</span>
        <StepBadge :run="run" />
        <span v-if="remainingText" class="movo-inline-time" data-interaction-remaining>{{ remainingText }}</span>
        <span v-if="notice" class="movo-inline-error" data-interaction-error>{{ notice }}</span>
        <span class="movo-inline-spacer"></span>
        <button
          type="button"
          class="movo-inline-btn"
          data-inline-cancel
          :disabled="submitting"
          @click="onCancel"
        >{{ submitting ? '处理中…' : '取消本次交互' }}</button>
      </div>
      <iframe
        :key="page.id + ':' + (page.version || 0) + ':' + interactionId"
        ref="frame"
        class="movo-inline-frame"
        :srcdoc="srcdoc"
        sandbox="allow-scripts allow-forms"
        referrerpolicy="no-referrer"
        :title="pageTitle"
        :style="{ height: frameHeight + 'px' }"
        data-inline-frame
        @load="onFrameLoad"
      />
    </div>
    <div v-else class="movo-inline-terminal" :data-inline-terminal="status">
      <span class="movo-inline-dot" aria-hidden="true"></span>
      <span class="movo-inline-terminal__label">{{ statusLabel }}「{{ pageTitle }}」</span>
      <StepBadge :run="run" />
      <span class="movo-inline-terminal__hint">可在顶部「交互页」入口重新打开</span>
      <span v-if="notice" class="movo-inline-error" data-interaction-error>{{ notice }}</span>
    </div>
    <div v-if="missing" class="movo-inline-terminal" data-inline-missing>交互记录不存在或已失效。</div>
  </div>
</template>

<style scoped>
.movo-inline-interaction { margin: 14px 0 6px; }
.movo-inline-card {
  border: 1px solid #dbe3ee;
  border-radius: 14px;
  overflow: hidden;
  background: #fff;
  box-shadow: 0 1px 2px rgba(15, 23, 42, .04), 0 10px 28px -18px rgba(15, 23, 42, .25);
}
.movo-inline-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 9px 14px;
  border-bottom: 1px solid #e2e8f0;
  background: #f8fafc;
  color: #334155;
  font-size: 12.5px;
}
.movo-inline-dot { width: 8px; height: 8px; border-radius: 999px; background: #f59e0b; flex: none; }
.movo-inline-status { font-weight: 700; }
.movo-inline-time { color: #64748b; font-variant-numeric: tabular-nums; }
.movo-inline-error { color: #b91c1c; font-weight: 600; }
.movo-inline-spacer { flex: 1; }
.movo-inline-btn {
  flex: none;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  background: #fff;
  color: #475569;
  padding: 4px 10px;
  font-size: 12px;
  cursor: pointer;
}
.movo-inline-btn:hover:not(:disabled) { background: #f1f5f9; }
.movo-inline-btn:disabled { opacity: .6; cursor: default; }
.movo-inline-frame {
  display: block;
  width: 100%;
  border: 0;
  background: #fff;
}
.movo-inline-skeleton, .movo-inline-terminal {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  background: #f8fafc;
  color: #475569;
  padding: 10px 14px;
  font-size: 12.5px;
}
.movo-inline-terminal .movo-inline-dot { background: #94a3b8; }
.movo-inline-terminal__label { font-weight: 600; color: #334155; }
.movo-inline-terminal__hint { color: #64748b; }
.movo-inline-terminal[data-inline-terminal="expired"] { background: #fef2f2; border-color: #fecaca; color: #991b1b; }
.movo-inline-terminal[data-inline-terminal="expired"] .movo-inline-dot { background: #ef4444; }
</style>
