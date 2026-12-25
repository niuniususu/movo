import { onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import {
  EMBED_MESSAGE,
  errorMessage,
  isMovoInitMessage,
  parseEmbedParams,
  sanitizeToolAuth,
  type EmbedToolAuth,
} from './embedProtocol'
import {
  configureAgentTheme,
  refreshAgentTheme,
  setAgentKey,
  setExplicitTheme,
} from './agentTheme'

/**
 * Embed-mode bridge for `?embed=1`.
 *
 * - Reads the initial agentKey/theme/conversationId from the URL.
 * - Accepts `movo:init` messages from the parent window only.
 * - Applies the effective theme as `data-mv-theme` on <html> (dataset.mvTheme).
 *   Precedence: `movo:init` theme > URL `?theme=` > published agent themeId
 *   > localStorage['movo.theme'] > 'default' (see ./agentTheme.ts).
 * - Keeps `toolAuth` in memory only (shallowRef, never persisted or logged).
 * - Emits movo:ready / movo:session / movo:resize / movo:error to the host.
 *
 * Outside embed mode the host protocol is inert; only a `?agentKey=` (or
 * `?theme=`) on the regular page still resolves its theme pack.
 */
export function useEmbedBridge() {
  const params = parseEmbedParams(typeof window === 'undefined' ? '' : window.location.search)
  const isEmbed = params.embed
  const agentKey = ref(params.agentKey)
  const theme = ref('')
  const conversationId = ref(params.conversationId)
  const toolAuth = shallowRef<EmbedToolAuth | null>(null)
  /** Bumped on every host init so the chat view can react to host-driven changes. */
  const initRevision = ref(0)

  // Applies an explicit override (sticky for the session).
  function applyTheme(next: string): void {
    const value = next.trim()
    if (!value) return
    theme.value = setExplicitTheme(value)
  }

  // Initial resolution: URL ?theme= > agent themeId > localStorage > default.
  theme.value = configureAgentTheme({
    agentKey: agentKey.value,
    urlTheme: params.theme,
    onApplied: (id) => { theme.value = id },
  })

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
    const nextAgentKey = typeof data.agentKey === 'string' && data.agentKey.trim() ? data.agentKey.trim() : agentKey.value
    const themeChanged = typeof data.theme === 'string' && data.theme.trim().length > 0
    agentKey.value = nextAgentKey
    if (themeChanged) {
      // Explicit host theme wins over URL ?theme= and stays sticky.
      applyTheme(data.theme as string)
    }
    // Keep the resolver's agentKey in sync. Without an explicit override this
    // re-resolves the (possibly new) agent's themeId; with one it is a no-op.
    void setAgentKey(nextAgentKey)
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
    refreshAgentTheme,
    notifyReady,
    notifySession,
    notifyResize,
    notifyError,
  }
}
