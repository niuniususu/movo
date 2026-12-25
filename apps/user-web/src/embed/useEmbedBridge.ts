import { onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import {
  EMBED_MESSAGE,
  errorMessage,
  isMovoInitMessage,
  parseEmbedParams,
  sanitizeToolAuth,
  type EmbedToolAuth,
} from './embedProtocol'

/**
 * Embed-mode bridge for `?embed=1`.
 *
 * - Reads the initial agentKey/theme/conversationId from the URL.
 * - Accepts `movo:init` messages from the parent window only.
 * - Applies `theme` as `data-mv-theme` on <html> (dataset.mvTheme).
 * - Keeps `toolAuth` in memory only (shallowRef, never persisted or logged).
 * - Emits movo:ready / movo:session / movo:resize / movo:error to the host.
 *
 * Outside embed mode every method is inert so the regular app is unaffected.
 */
export function useEmbedBridge() {
  const params = parseEmbedParams(typeof window === 'undefined' ? '' : window.location.search)
  const isEmbed = params.embed
  const agentKey = ref(params.agentKey)
  const theme = ref(params.theme)
  const conversationId = ref(params.conversationId)
  const toolAuth = shallowRef<EmbedToolAuth | null>(null)
  /** Bumped on every host init so the chat view can react to host-driven changes. */
  const initRevision = ref(0)

  function applyTheme(next: string): void {
    const value = next.trim()
    if (!value) return
    theme.value = value
    if (typeof document !== 'undefined') document.documentElement.dataset.mvTheme = value
  }

  if (isEmbed && params.theme) applyTheme(params.theme)

  function post(message: Record<string, unknown>): void {
    if (!isEmbed || typeof window === 'undefined') return
    if (window.parent === window) return
    try {
      window.parent.postMessage(message, '*')
    } catch {
      // A cross-origin parent that is gone must not break the chat page.
    }
  }

  function notifyReady(): void {
    post({ type: EMBED_MESSAGE.ready, agentKey: agentKey.value })
  }

  function notifySession(id: string | null | undefined): void {
    if (typeof id !== 'string' || !id.trim()) return
    post({ type: EMBED_MESSAGE.session, conversationId: id })
  }

  function notifyResize(height?: number): void {
    const measured = typeof height === 'number' && Number.isFinite(height)
      ? height
      : Math.max(window.innerHeight || 0, document.documentElement?.scrollHeight || 0)
    post({ type: EMBED_MESSAGE.resize, height: Math.max(0, Math.ceil(measured)) })
  }

  function notifyError(error: unknown): void {
    post({ type: EMBED_MESSAGE.error, message: errorMessage(error, 'Embed error') })
  }

  function onMessage(event: MessageEvent): void {
    // Only the embedding host (our direct parent) may drive the iframe.
    if (window.parent === window || event.source !== window.parent) return
    if (!isMovoInitMessage(event.data)) return
    const data = event.data
    if (typeof data.agentKey === 'string' && data.agentKey.trim()) agentKey.value = data.agentKey.trim()
    if (typeof data.theme === 'string' && data.theme.trim()) applyTheme(data.theme)
    if (Object.prototype.hasOwnProperty.call(data, 'toolAuth')) toolAuth.value = sanitizeToolAuth(data.toolAuth)
    if (typeof data.conversationId === 'string' && data.conversationId.trim()) conversationId.value = data.conversationId.trim()
    initRevision.value += 1
    // Let the host re-read the effective agentKey after applying its init.
    notifyReady()
  }

  function onWindowError(event: ErrorEvent): void {
    if (event?.message) notifyError(event.message)
  }

  function onUnhandledRejection(event: PromiseRejectionEvent): void {
    notifyError(errorMessage(event?.reason, 'Unhandled rejection'))
  }

  let resizeObserver: ResizeObserver | null = null
  let resizeFrame = 0
  function scheduleResize(): void {
    if (resizeFrame) return
    resizeFrame = window.requestAnimationFrame(() => {
      resizeFrame = 0
      notifyResize()
    })
  }

  onMounted(() => {
    if (!isEmbed) return
    window.addEventListener('message', onMessage)
    window.addEventListener('error', onWindowError)
    window.addEventListener('unhandledrejection', onUnhandledRejection)
    if (typeof ResizeObserver !== 'undefined') {
      resizeObserver = new ResizeObserver(scheduleResize)
      resizeObserver.observe(document.documentElement)
      if (document.body) resizeObserver.observe(document.body)
    }
    window.addEventListener('resize', scheduleResize)
    scheduleResize()
    notifyReady()
  })

  onBeforeUnmount(() => {
    if (!isEmbed) return
    window.removeEventListener('message', onMessage)
    window.removeEventListener('error', onWindowError)
    window.removeEventListener('unhandledrejection', onUnhandledRejection)
    window.removeEventListener('resize', scheduleResize)
    resizeObserver?.disconnect()
    resizeObserver = null
    if (resizeFrame) window.cancelAnimationFrame(resizeFrame)
    resizeFrame = 0
  })

  return {
    isEmbed,
    agentKey,
    theme,
    conversationId,
    toolAuth,
    initRevision,
    applyTheme,
    notifyReady,
    notifySession,
    notifyResize,
    notifyError,
  }
}
