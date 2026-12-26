<script setup lang="ts">
/**
 * Drawer hosting one agent-bound HTML interaction page.
 *
 * T-0095: the drawer is driven by a server-side interaction record
 * (`InteractionPublic`): `status`, `expiresAt` and the page data all come from
 * the server. Submitting still happens inside the iframe (`movo:form-submit`);
 * the host calls `POST /api/interactions/{id}/submit` and emits the server's
 * `continuation.text` through the existing chat send path. A status bar shows
 * 等待确认 / 已提交 / 已过期 / 已取消 with the remaining time and a cancel action.
 * For legacy v1 messages without a server interaction (`interactionId` absent)
 * the drawer stays editable and the host falls back to the local submit text.
 *
 * T-0098: the iframe runs in an opaque origin (`sandbox="allow-scripts
 * allow-forms"`, no `allow-same-origin`). Form messaging stays on
 * postMessage (source-checked only — `event.origin` is `'null'` for an opaque
 * sandbox); the injected form bridge adds the standard file-field upload
 * helper (`<input type="file" data-bind="...">`) and the host uploads with its
 * own auth token. See `./README.md`.
 */
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { NDrawer, NDrawerContent } from 'naive-ui'
import type { InteractionPage } from '../../api/interactionPages'
import { createFileUploadBridge, injectFormBridge, mergeFormLabels, normalizeFormMeta, resolveFileFieldOptions } from './formBridge'
import type { InteractionFormMeta } from './formBridge'
import type { MovoUiRun } from './movoUi'
import StepBadge from '../component/StepBadge.vue'

const props = withDefaults(defineProps<{
  show: boolean
  page: InteractionPage | null
  data?: Record<string, any> | null
  interactionId?: string | null
  status?: string | null
  expiresAt?: string | number | null
  remainingMs?: number | null
  submitting?: boolean
  error?: string | null
  authToken?: string | null
  /** T-0099: flow step metadata from the `open_form` directive (no run → no badge). */
  run?: MovoUiRun | Record<string, any> | null
}>(), {
  data: null,
  interactionId: null,
  status: null,
  expiresAt: null,
  remainingMs: null,
  submitting: false,
  error: null,
  authToken: null,
  run: null,
})

const emit = defineEmits<{
  (e: 'update:show', value: boolean): void
  (e: 'submit', payload: { pageId: string; action: string; values: Record<string, any>; labels: Record<string, string>; optionKeys: string[] }): void
  (e: 'cancel'): void
  (e: 'reopen'): void
  (e: 'upload-error', message: string): void
}>()

const frame = ref<HTMLIFrameElement | null>(null)
let frameLoaded = false
/** Deferred `movo:form-submit` payload while an upload of the same form is still in flight. */
let deferredSubmit: any = null
/**
 * LABELS-01: human labels / optionKeys computed inside the opaque iframe by
 * the injected bridge (`movo:form-meta`). The host can no longer read the
 * page DOM, so this replaces DOM derivation; legacy pages need no changes.
 */
let pageMeta: InteractionFormMeta | null = null

const srcdoc = computed(() => (props.page ? injectFormBridge(props.page.html) : ''))

function postToFrame(message: Record<string, any>): void {
  try { frame.value?.contentWindow?.postMessage(message, '*') } catch { /* iframe gone */ }
}

/**
 * Host half of the standard file-field helper. The iframe has an opaque origin;
 * the page never sees the auth token — it posts the chosen File here and the
 * host uploads it to `POST /api/uploads` with its own Authorization header.
 */
const uploader = createFileUploadBridge({
  getAuthToken: () => props.authToken || undefined,
  getFieldOptions: (bind) => resolveFileFieldOptions(props.page?.schema, bind),
  post: (message) => postToFrame(message),
  onError: ({ message }) => emit('upload-error', message),
})

const normalizedStatus = computed(() => String(props.status || ''))

const statusLabel = computed(() => {
  switch (normalizedStatus.value) {
    case 'pending': return '等待确认'
    case 'submitted': return '已提交'
    case 'expired': return '已过期'
    case 'cancelled': return '已取消'
    default: return normalizedStatus.value || ''
  }
})

const canReopen = computed(() => ['submitted', 'expired', 'cancelled'].includes(normalizedStatus.value))

const remainingText = computed(() => {
  if (normalizedStatus.value !== 'pending') return ''
  const ms = props.remainingMs
  if (ms === null || ms === undefined) return ''
  if (ms <= 0) return '剩余时间已到，正在刷新状态…'
  const total = Math.ceil(ms / 1000)
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const seconds = total % 60
  if (hours > 0) return `剩余 ${hours} 小时 ${minutes} 分`
  return `剩余 ${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`
})

function cleanLabel(value: unknown): string {
  return String(value ?? '').replace(/\s+/g, ' ').trim()
}

function selectorValue(value: string): string {
  return value.replace(/\\/g, '\\\\').replace(/"/g, '\\"')
}

/**
 * Best-effort human labels for the submitted values, read from the page's own
 * DOM: the `<label for>` of the element bound with `data-bind`, or the label
 * card around the checked radio/select control. Pages may also send an
 * explicit `labels` map with `movo:form-submit`; it wins over this fallback.
 * `optionKeys` marks machine-id values (radio/select) that are better shown by
 * the option's human title in the friendly submission card.
 */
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

function postInit(): void {
  const win = frame.value?.contentWindow
  if (!props.page || !win || !frameLoaded) return
  // props.data may be a Vue reactive Proxy; postMessage needs a structured-cloneable plain value.
  let data: Record<string, any> = {}
  try { data = props.data ? JSON.parse(JSON.stringify(props.data)) : {} } catch { data = {} }
  win.postMessage({ type: 'movo:form-init', pageId: props.page.id, data }, '*')
}

function onFrameLoad(): void {
  frameLoaded = true
  // A freshly loaded document starts with no uploaded refs of its own.
  uploader.reset()
  deferredSubmit = null
  pageMeta = null
  postInit()
}

function emitSubmitMessage(msg: any): void {
  // Re-read props at emit time: the page or submitting flag may have changed while waiting.
  if (!props.page || props.submitting) return
  if (String(msg.pageId || '') !== props.page.id) return
  // Merge the helper's uploaded refs: values[bind] becomes [{fileId,name,size,mime}].
  const values = uploader.mergeValues(msg.values && typeof msg.values === 'object' ? msg.values : {})
  const pageLabels = msg.labels && typeof msg.labels === 'object' ? msg.labels : {}
  const derived = collectLabels(values)
  // Page explicit labels win; then the in-iframe metadata; then DOM fallback; then the key.
  const { labels, optionKeys } = mergeFormLabels(values, derived, pageMeta, pageLabels, msg.optionKeys)
  emit('submit', { pageId: props.page.id, action: String(msg.action || 'submit'), values, labels, optionKeys })
}

function onMessage(event: MessageEvent): void {
  if (event.source !== frame.value?.contentWindow) return
  const msg = event.data
  if (!msg || typeof msg !== 'object' || !props.page) return
  // File helper protocol (movo:file-selection / movo:file-upload-request): handled here,
  // never treated as form events. Height reports are for the inline card only.
  if (uploader.handleMessage(msg) || msg.type === 'movo:form-height') return
  if (msg.type === 'movo:form-meta') {
    // LABELS-01: labels/optionKeys computed inside the opaque iframe.
    pageMeta = normalizeFormMeta(msg)
    return
  }
  if (msg.type === 'movo:form-ready') {
    postInit()
    return
  }
  if (msg.type === 'movo:form-submit') {
    if (String(msg.pageId || '') !== props.page.id) return
    // Always let the server decide: a terminal record answers 409 and the host
    // then refreshes the status from the server record. Only guard double-clicks
    // while a submit request is already in flight.
    if (props.submitting) return
    if (uploader.isBusy()) {
      // The page pressed submit while its file is still uploading: wait for the
      // uploads to settle, then submit with the refs that actually succeeded.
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

let messageBound = false
function bindMessage(): void {
  if (messageBound) return
  window.addEventListener('message', onMessage)
  messageBound = true
}
function unbindMessage(): void {
  if (!messageBound) return
  window.removeEventListener('message', onMessage)
  messageBound = false
}
onMounted(bindMessage)
onUnmounted(unbindMessage)

watch(() => [props.show, props.page?.id, props.page?.version, props.interactionId] as const, ([show]) => {
  if (!show) {
    // Re-bind on next open in case the component itself was kept alive.
    bindMessage()
    return
  }
  frameLoaded = false
  uploader.reset()
  deferredSubmit = null
  pageMeta = null
  void nextTick(() => postInit())
})

watch(() => props.data, () => {
  if (props.show) postInit()
}, { deep: true })
</script>

<template>
  <n-drawer
    :show="show"
    placement="right"
    :width="'min(96vw, 1360px)'"
    class="movo-interaction-drawer"
    @update:show="(value: boolean) => emit('update:show', value)"
  >
    <n-drawer-content
      :title="page?.title || '交互页'"
      closable
      body-content-style="padding: 0; overflow: hidden;"
    >
      <div class="movo-interaction-body">
        <div
          v-if="interactionId"
          class="movo-interaction-status"
          :class="`is-${normalizedStatus || 'pending'}`"
          :data-interaction-status="normalizedStatus || 'pending'"
          :data-interaction-id="interactionId"
          role="status"
        >
          <span class="movo-interaction-status__dot" aria-hidden="true"></span>
          <span class="movo-interaction-status__label">{{ statusLabel }}</span>
          <StepBadge :run="run" />
          <span v-if="remainingText" class="movo-interaction-status__time" data-interaction-remaining>{{ remainingText }}</span>
          <span v-if="error" class="movo-interaction-status__error" data-interaction-error>{{ error }}</span>
          <span class="movo-interaction-status__spacer"></span>
          <button
            v-if="normalizedStatus === 'pending'"
            type="button"
            class="movo-interaction-status__btn"
            data-interaction-cancel
            :disabled="submitting"
            @click="emit('cancel')"
          >{{ submitting ? '处理中…' : '取消本次交互' }}</button>
          <button
            v-if="canReopen"
            type="button"
            class="movo-interaction-status__btn movo-interaction-status__btn--primary"
            data-interaction-reopen
            :disabled="submitting"
            @click="emit('reopen')"
          >{{ normalizedStatus === 'submitted' ? '重新填写' : '重新打开' }}</button>
        </div>
        <div v-else-if="run" class="movo-interaction-runbar" data-interaction-runbar>
          <StepBadge :run="run" />
        </div>

        <iframe
          v-if="page && show"
          :key="page.id + ':' + (page.version || 0) + ':' + (interactionId || 'legacy')"
          ref="frame"
          class="movo-interaction-frame"
          :srcdoc="srcdoc"
          sandbox="allow-scripts allow-forms"
          referrerpolicy="no-referrer"
          :title="page.title || '交互页'"
          @load="onFrameLoad"
        />
        <div v-else class="movo-interaction-empty">交互页不可用</div>
      </div>
    </n-drawer-content>
  </n-drawer>
</template>

<style scoped>
.movo-interaction-body {
  display: flex;
  flex-direction: column;
  height: calc(100vh - 64px);
  min-height: 0;
  background: #fff;
}
.movo-interaction-status {
  flex: none;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 9px 16px;
  border-bottom: 1px solid #e2e8f0;
  background: #f8fafc;
  color: #334155;
  font-size: 12.5px;
}
.movo-interaction-status__dot {
  width: 8px;
  height: 8px;
  border-radius: 999px;
  background: #f59e0b;
  flex: none;
}
.movo-interaction-status.is-pending .movo-interaction-status__dot { background: #f59e0b; }
.movo-interaction-status.is-submitted .movo-interaction-status__dot { background: #10b981; }
.movo-interaction-status.is-submitted { background: #ecfdf5; color: #065f46; border-bottom-color: #a7f3d0; }
.movo-interaction-status.is-expired .movo-interaction-status__dot { background: #ef4444; }
.movo-interaction-status.is-expired { background: #fef2f2; color: #991b1b; border-bottom-color: #fecaca; }
.movo-interaction-status.is-cancelled .movo-interaction-status__dot { background: #94a3b8; }
.movo-interaction-status.is-cancelled { background: #f1f5f9; color: #475569; border-bottom-color: #cbd5e1; }
.movo-interaction-status__label { font-weight: 700; }
.movo-interaction-status__time { color: #64748b; font-variant-numeric: tabular-nums; }
.movo-interaction-status__error { color: #b91c1c; font-weight: 600; }
.movo-interaction-status__spacer { flex: 1; }
.movo-interaction-status__btn {
  flex: none;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  background: #fff;
  color: #475569;
  padding: 4px 10px;
  font-size: 12px;
  cursor: pointer;
}
.movo-interaction-status__btn:hover:not(:disabled) { background: #f1f5f9; }
.movo-interaction-status__btn:disabled { opacity: .6; cursor: default; }
.movo-interaction-status__btn--primary { border-color: #bfdbfe; background: #eff6ff; color: #1d4ed8; }
.movo-interaction-status__btn--primary:hover:not(:disabled) { background: #dbeafe; }
.movo-interaction-runbar {
  flex: none;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 16px;
  border-bottom: 1px solid #e2e8f0;
  background: #f8fafc;
}
.movo-interaction-frame {
  display: block;
  flex: 1;
  min-height: 0;
  width: 100%;
  height: auto;
  border: 0;
  background: #fff;
}
.movo-interaction-empty {
  padding: 32px;
  color: #64748b;
  font-size: 13px;
}
</style>
