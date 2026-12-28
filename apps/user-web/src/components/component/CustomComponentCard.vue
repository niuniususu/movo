<script setup lang="ts">
/**
 * Inline custom HTML component card (T-0099 §2.3, t12).
 *
 * Rendered by AssistantMessageBody for completed tool directives whose
 * `payload.ui.type` starts with `custom.` and carries a `componentId`
 * (e.g. `custom.posterResult` + `componentId: "poster-result"`). The component
 * HTML comes from `GET /api/interaction-pages/{componentId}` (agent pages[],
 * fetched with the conversation's sessionId / auth token like the interaction
 * drawer does) and its data from `GET /api/ui/payloads/{dataRef}`.
 *
 * Isolation: the component runs in an opaque-origin iframe
 * (`sandbox="allow-scripts allow-forms"`, `referrerpolicy="no-referrer"`),
 * srcdoc = component HTML + injected `componentBridge` script. The host never
 * gives the page the auth token; messages are accepted only when
 * `event.source === iframe.contentWindow` (`event.origin` is `'null'`).
 *
 * Bridge: iframe → `movo:component-ready`; host → `movo:component-init
 * {componentId, data}`. The page calls `MovoComponent.emit(action, payload)`
 * → host `movo:component-action {requestId, componentId, action, data}` →
 * validated here (componentId must match; action must be well-formed; the
 * single-line `[组件操作] {json}` message must be ≤ 8000 chars) → emitted as
 * `action(text)` to AssistantMessageBody, which forwards it through the
 * existing chat send path. Rejections never send; the reason is shown in the
 * card (`data-component-notice`) and resolved back to the page's `emit()`.
 */
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { fetchComponentPage, fetchComponentPayload } from '../../api/uiComponents'
import type { ComponentPage } from '../../api/uiComponents'
import { injectComponentBridge, validateComponentAction } from './componentBridge'
import MovoCardShell from '../blocks/MovoCardShell.vue'
import type { MovoUiRun } from '../interaction/movoUi'

const props = withDefaults(defineProps<{
  componentId: string
  title?: string
  dataRef?: string
  /** Inline data fallback when a directive has no `dataRef`. */
  data?: any
  run?: MovoUiRun | Record<string, any> | null
  sessionId?: string
  agentKey?: string
  authToken?: string
}>(), {
  title: '',
  dataRef: '',
  data: undefined,
  run: null,
  sessionId: '',
  agentKey: '',
  authToken: '',
})

const emit = defineEmits<{
  /** Final single-line user message text: `[组件操作] {"componentId","action","data"}`. */
  (e: 'action', text: string): void
}>()

const page = ref<ComponentPage | null>(null)
const loaded = ref(false)
const loading = ref(false)
const error = ref('')
const notice = ref('')
const collapsed = ref(false)
const frame = ref<HTMLIFrameElement | null>(null)
const frameHeight = ref(360)
const frameKey = ref(0)

const frameLoaded = ref(false)
let lastBridgeHeight = 0
let disposed = false
let loadSeq = 0
/** Data passed to `movo:component-init` (from dataRef payload, or directive.data). */
let initData: any = null
const handledRequests = new Set<string>()
let windowBound = false

const effectiveTitle = computed(() => String(props.title || '').trim() || '组件')
const srcdoc = computed(() => (page.value ? injectComponentBridge(page.value.html, props.componentId) : ''))
const shellState = computed(() => (loading.value ? 'running' : error.value ? 'failed' : 'done'))
const stateAttr = computed(() => {
  if (loading.value) return 'loading'
  if (error.value) return 'error'
  if (!frameLoaded.value) return 'ready'
  return 'mounted'
})

function toFrame(message: Record<string, any>): void {
  try { frame.value?.contentWindow?.postMessage(message, '*') } catch { /* iframe gone */ }
}

/**
 * Apply the height reported by the injected bridge (`movo:component-height`).
 * Same sizing approach as InteractionInlineCard: the card caps its height so
 * the message stream stays usable; taller components scroll inside the frame.
 */
function applyFrameHeight(rawHeight: unknown): void {
  const height = Number(rawHeight)
  if (!Number.isFinite(height) || height <= 40 || height > 100000) return
  lastBridgeHeight = height
  const viewport = typeof window !== 'undefined' ? window.innerHeight : 1000
  const maxHeight = Math.max(360, Math.min(860, Math.round(viewport * 0.68)))
  frameHeight.value = Math.min(Math.max(height + 2, 120), maxHeight)
}

function postInit(): void {
  const win = frame.value?.contentWindow
  if (!win || !frameLoaded.value || !page.value || loading.value || error.value) return
  let data: any = null
  try { data = initData === undefined ? null : JSON.parse(JSON.stringify(initData)) } catch { data = null }
  win.postMessage({ type: 'movo:component-init', componentId: props.componentId, data }, '*')
}

function onFrameLoad(): void {
  frameLoaded.value = true
  lastBridgeHeight = 0
  handledRequests.clear()
  postInit()
  void nextTick(() => requestAnimationFrame(() => {
    if (lastBridgeHeight <= 0) applyFrameHeight(360)
  }))
}

async function load(): Promise<void> {
  const seq = ++loadSeq
  const componentId = String(props.componentId || '').trim()
  loading.value = true
  error.value = ''
  notice.value = ''
  loaded.value = false
  page.value = null
  frameLoaded.value = false
  lastBridgeHeight = 0
  handledRequests.clear()
  try {
    if (!componentId) { error.value = '组件不可用：缺少组件标识。'; return }
    const [pg, data] = await Promise.all([
      fetchComponentPage(componentId, { sessionId: props.sessionId, agentKey: props.agentKey, authToken: props.authToken }),
      props.dataRef
        ? fetchComponentPayload(props.dataRef, { authToken: props.authToken })
        : Promise.resolve(props.data === undefined ? null : props.data),
    ])
    if (disposed || seq !== loadSeq) return
    if (!pg) {
      error.value = '组件不可用：未找到该组件或已下线。'
      return
    }
    page.value = pg
    initData = data === undefined ? null : data
    loaded.value = true
    frameKey.value += 1
  } catch {
    if (disposed || seq !== loadSeq) return
    error.value = '组件数据加载失败，请重试。'
  } finally {
    if (!disposed && seq === loadSeq) loading.value = false
  }
}

function retry(): void {
  void load()
}

function replyResult(requestId: string, ok: boolean, code = '', message = ''): void {
  if (!requestId) return
  toFrame({ type: 'movo:component-action-result', requestId, ok, error: code, message })
}

function onComponentAction(msg: any): void {
  const requestId = typeof msg.requestId === 'string' ? msg.requestId : ''
  if (requestId) {
    if (handledRequests.has(requestId)) return
    handledRequests.add(requestId)
  }
  const result = validateComponentAction(msg, props.componentId)
  if (!result.ok) {
    notice.value = result.message
    try { console.info(`[movo.ui] component action rejected (${result.code}): ${result.message}`) } catch { /* noop */ }
    replyResult(requestId, false, result.code, result.message)
    return
  }
  notice.value = ''
  emit('action', result.text)
  replyResult(requestId, true)
}

function onMessage(event: MessageEvent): void {
  if (event.source !== frame.value?.contentWindow) return
  const msg = event.data
  if (!msg || typeof msg !== 'object' || !page.value) return
  switch (msg.type) {
    case 'movo:component-ready':
      postInit()
      return
    case 'movo:component-height':
      applyFrameHeight(msg.height)
      return
    case 'movo:component-action':
      onComponentAction(msg)
      return
    default:
      return
  }
}

function bindMessage(): void {
  if (windowBound) return
  window.addEventListener('message', onMessage)
  windowBound = true
}
function unbindMessage(): void {
  if (!windowBound) return
  window.removeEventListener('message', onMessage)
  windowBound = false
}

function onWindowResize(): void {
  if (lastBridgeHeight > 0) applyFrameHeight(lastBridgeHeight)
}

onMounted(() => {
  bindMessage()
  window.addEventListener('resize', onWindowResize)
  void load()
})

onUnmounted(() => {
  disposed = true
  unbindMessage()
  window.removeEventListener('resize', onWindowResize)
})

watch(() => [props.componentId, props.dataRef] as const, () => {
  disposed = false
  void load()
})
</script>


<template>
  <MovoCardShell
    class="movo-component-card"
    :title="effectiveTitle"
    :state="shellState"
    :run="run"
    :collapsible="true"
    :collapsed="collapsed"
    data-movo-component-card
    :data-component-id="componentId"
    :data-component-state="stateAttr"
    :data-component-collapsed="collapsed ? 'true' : 'false'"
    @update:collapsed="value => (collapsed = value)"
  >
    <div class="movo-component-card__body">
      <div v-if="loading" class="movo-component-card__state" data-component-loading>正在加载组件…</div>
      <div v-else-if="error" class="movo-component-card__state movo-component-card__state--error" data-component-error role="alert">
        <span>{{ error }}</span>
        <button type="button" class="movo-component-card__retry" data-component-retry @click="retry">重试</button>
      </div>
      <iframe
        v-else-if="loaded && page"
        :key="frameKey"
        ref="frame"
        class="movo-component-card__frame"
        :srcdoc="srcdoc"
        sandbox="allow-scripts allow-forms"
        referrerpolicy="no-referrer"
        :title="effectiveTitle"
        :style="{ height: frameHeight + 'px' }"
        data-component-frame
        @load="onFrameLoad"
      />
      <div v-if="notice" class="movo-component-card__notice" data-component-notice role="alert">{{ notice }}</div>
    </div>
  </MovoCardShell>
</template>

<style scoped>
/* Frame, header, collapse affordance and state badge come from MovoCardShell.
 * Only body-specific styles live here; every colour is a theme token. */
.movo-component-card__body { min-width: 0; }
.movo-component-card__state {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  color: var(--m-muted, #6b7280);
  font-size: 12.5px;
  line-height: 1.5;
}
.movo-component-card__state--error { color: var(--m-danger, #b91c1c); }
.movo-component-card__retry {
  flex: none;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 8px;
  background: var(--m-bg, #fff);
  color: var(--m-text, #111827);
  padding: 3px 10px;
  font-size: 12px;
  cursor: pointer;
}
.movo-component-card__retry:hover { border-color: var(--m-primary, #2563eb); color: var(--m-primary, #2563eb); }
.movo-component-card__frame {
  display: block;
  width: 100%;
  border: 0;
  background: transparent;
}
.movo-component-card__notice {
  margin-top: 8px;
  padding: 8px 10px;
  border: 1px solid var(--m-danger-border, #fecaca);
  border-radius: 8px;
  background: var(--m-danger-soft, #fef2f2);
  color: var(--m-danger, #b91c1c);
  font-size: 12.5px;
  font-weight: 600;
  word-break: break-word;
}
</style>
