<script setup lang="ts">
/**
 * Body renderer for a custom HTML component: loads the component page + data,
 * mounts the opaque-origin iframe with the injected bridge, reports height and
 * validates `movo:component-action` messages.
 *
 * Shell/header/state/collapse are owned by the caller (CustomComponentCard for
 * historic directives, ComponentBlockBody for persisted `component` blocks).
 */
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { fetchComponentPage, fetchComponentPayload } from '../../api/uiComponents'
import type { ComponentPage } from '../../api/uiComponents'
import { injectComponentBridge, validateComponentAction } from './componentBridge'

const props = withDefaults(defineProps<{
  componentId: string
  dataRef?: string
  data?: any
  sessionId?: string
  agentKey?: string
  authToken?: string
  context?: 'chat' | 'gallery'
}>(), { dataRef: "", data: undefined, sessionId: "", agentKey: "", authToken: "", context: 'chat' })

const emit = defineEmits<{
  /** Validated component event: actionKey + values ({componentId, action, data}) + legacy text. */
  (e: 'event', payload: { actionKey: string; values: { componentId: string; action: string; data: any }; text: string }): void
  (e: 'state', state: 'loading' | 'error' | 'ready' | 'mounted'): void
}>()

const page = ref<ComponentPage | null>(null)
const loaded = ref(false)
const loading = ref(false)
const error = ref("")
const notice = ref("")
const frame = ref<HTMLIFrameElement | null>(null)
const frameHeight = ref(360)
const frameKey = ref(0)
const frameLoaded = ref(false)
let lastBridgeHeight = 0
let disposed = false
let loadSeq = 0
let initData: any = null
const handledRequests = new Set<string>()
let windowBound = false
let themeObserver: MutationObserver | null = null
/** Last theme value the iframe knows about (init or movo:component-theme). */
let lastPostedTheme: 'dark' | 'light' | null = null

const srcdoc = computed(() => (page.value ? injectComponentBridge(page.value.html, props.componentId) : ""))
/** The anonymous gallery has no session/auth; do not fire requests that would 401. */
const previewOnly = computed(() => props.context === 'gallery' && !props.authToken)

function reportState(): void {
  if (loading.value) emit('state', 'loading')
  else if (error.value) emit('state', 'error')
  else if (!frameLoaded.value) emit('state', 'ready')
  else emit('state', 'mounted')
}

function toFrame(message: Record<string, any>): void {
  try { frame.value?.contentWindow?.postMessage(message, '*') } catch { /* iframe gone */ }
}

/** The host app switches themes by toggling `theme-dark` on <html>. */
function currentTheme(): 'dark' | 'light' {
  return typeof document !== 'undefined' && document.documentElement.classList.contains('theme-dark') ? 'dark' : 'light'
}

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
  const theme = currentTheme()
  lastPostedTheme = theme
  win.postMessage({ type: 'movo:component-init', componentId: props.componentId, data, theme }, '*')
}

/** Tell a mounted iframe about a theme change without re-sending init. */
function postTheme(theme: 'dark' | 'light'): void {
  if (theme === lastPostedTheme) return
  if (!frameLoaded.value || !page.value || loading.value || error.value) return
  lastPostedTheme = theme
  toFrame({ type: 'movo:component-theme', theme })
}

function onFrameLoad(): void {
  frameLoaded.value = true
  lastBridgeHeight = 0
  lastPostedTheme = null
  handledRequests.clear()
  postInit()
  reportState()
  void nextTick(() => requestAnimationFrame(() => {
    if (lastBridgeHeight <= 0) applyFrameHeight(360)
  }))
}

async function load(): Promise<void> {
  const seq = ++loadSeq
  const componentId = String(props.componentId || "").trim()
  loading.value = true
  error.value = ""
  notice.value = ""
  loaded.value = false
  page.value = null
  frameLoaded.value = false
  lastBridgeHeight = 0
  lastPostedTheme = null
  handledRequests.clear()
  reportState()
  if (previewOnly.value) { loading.value = false; loaded.value = false; reportState(); return }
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
    if (!disposed && seq === loadSeq) { loading.value = false; reportState() }
  }
}

function retry(): void { void load() }

function replyResult(requestId: string, ok: boolean, code = "", message = ""): void {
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
  emit('event', {
    actionKey: result.action,
    values: { componentId: result.componentId, action: result.action, data: result.data },
    text: result.text,
  })
  replyResult(requestId, true)
}

function onMessage(event: MessageEvent): void {
  if (event.source !== frame.value?.contentWindow) return
  const msg = event.data
  if (!msg || typeof msg !== "object" || !page.value) return
  switch (msg.type) {
    case 'movo:component-ready': postInit(); return
    case 'movo:component-height': applyFrameHeight(msg.height); return
    case 'movo:component-action': onComponentAction(msg); return
    default: return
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
  themeObserver = new MutationObserver(() => { postTheme(currentTheme()) })
  themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] })
  void load()
})

onUnmounted(() => {
  disposed = true
  unbindMessage()
  window.removeEventListener('resize', onWindowResize)
  themeObserver?.disconnect()
  themeObserver = null
})

watch(() => [props.componentId, props.dataRef] as const, () => {
  disposed = false
  void load()
})
</script>

<template>
  <div class="movo-component-body">
    <div v-if="previewOnly" class="movo-component-body__state" data-component-gallery-preview>登录后可预览真实组件。</div>
    <div v-else-if="loading" class="movo-component-body__state" data-component-loading>正在加载组件…</div>
    <div v-else-if="error" class="movo-component-body__state movo-component-body__state--error" data-component-error role="alert">
      <span>{{ error }}</span>
      <button type="button" class="movo-component-body__retry" data-component-retry @click="retry">重试</button>
    </div>
    <iframe
      v-else-if="loaded && page"
      :key="frameKey"
      ref="frame"
      class="movo-component-body__frame"
      :srcdoc="srcdoc"
      sandbox="allow-scripts allow-forms"
      referrerpolicy="no-referrer"
      :title="componentId"
      :style="{ height: frameHeight + 'px' }"
      data-component-frame
      @load="onFrameLoad"
    />
    <div v-if="notice" class="movo-component-body__notice" data-component-notice role="alert">{{ notice }}</div>
  </div>
</template>

<style scoped>
.movo-component-body { min-width: 0; }
.movo-component-body__state {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  padding: 14px 16px;
  color: var(--m-muted, #64748b);
  font-size: 12.5px;
}
.movo-component-body__state--error { color: var(--m-danger, #b91c1c); }
.movo-component-body__retry {
  flex: none;
  border: 1px solid var(--m-border, #cbd5e1);
  border-radius: 8px;
  background: var(--m-bg, #fff);
  color: var(--m-text, #334155);
  padding: 3px 10px;
  font-size: 12px;
  cursor: pointer;
}
.movo-component-body__retry:hover { background: var(--m-bg-soft, #f1f5f9); }
.movo-component-body__frame {
  display: block;
  width: 100%;
  border: 0;
  background: var(--m-bg, #fff);
}
.movo-component-body__notice {
  padding: 8px 14px;
  border-top: 1px solid var(--m-danger-border, #fecaca);
  background: var(--m-danger-soft, #fef2f2);
  color: var(--m-danger, #b91c1c);
  font-size: 12.5px;
  font-weight: 600;
  word-break: break-word;
}
</style>
