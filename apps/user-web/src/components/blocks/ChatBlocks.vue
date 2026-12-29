<script setup lang="ts">
/**
 * ChatBlocks — runtime host for MOVO business blocks inside an assistant message.
 *
 * Directives ride on completed tool items (`payload.ui.type === 'block'`).
 * For every distinct blockId we immediately fetch the full envelope, then poll
 * every 1500ms while its state is non-terminal; the reactive block store rejects
 * stale seq/version so the UI never rolls back. Actions are dispatched through
 * the shared action bus with the default handlers below; `submit` posts the
 * interaction response and, on success, may continue the conversation.
 */
import { computed, nextTick, onBeforeUnmount, onMounted, onUpdated, reactive, ref, watch } from 'vue'
import type { BlockAction, BlockActionContext, BlockEnvelope, BlockSubmit } from '../../blocks/types'
import { createBlockStore } from '../../blocks/store'
import { isTerminalState } from '../../blocks/specs'
import {
  dispatchBlockAction,
  registerBlockActionHandler,
  type BlockActionHandler,
} from '../../blocks/actions'
import { blockErrorMessage, fetchMovoBlock, listMovoBlocks, submitMovoBlockAction } from '../../api/movoUiBlocks'
import { collectBlockRefs } from '../../blocks/collect'
import { isRetiredBlockId } from '../../blocks/retiredBlocks'
import { shouldHydrateMessageBlock } from '../../blocks/messageBlockHydration'
import {
  isProcessBlockState,
  liveRenderedEntries,
  nextStickyProcessIds,
} from '../../blocks/liveProcessCards'
import {
  conversationBlocksTick,
  notifyBlockChanged,
  requestConversationBlocksRefresh,
} from '../../blocks/refreshBus'
import BlockRenderer from './BlockRenderer.vue'
import ConfigDrawer from './ConfigDrawer.vue'
import ItineraryPlanDrawer from './ItineraryPlanDrawer.vue'
import DrawerTriggerBar from './DrawerTriggerBar.vue'
import {
  activeDrawerIdForScope,
  claimDrawerSurface,
  clearOpenDrawerRequest,
  createDrawerSurfaceToken,
  drawerCandidatesForScope,
  drawerSurfaceOwner,
  openDrawerRequest,
  publishDrawerCandidate,
  requestOpenDrawer,
  requestedDrawerIdForScope,
  withdrawDrawerCandidate,
  type DrawerCandidate,
} from '../../blocks/drawerRegistry'
import {
  drawerTriggerView,
  isDrawerBlockType,
  type DrawerTriggerInfo,
} from '../../blocks/drawerPresentation'

const POLL_INTERVAL_MS = 1500
const MAX_FETCH_FAILURES = 3

const props = defineProps<{
  store: any
  authToken?: string
  sessionId?: string
  /** Assistant message that owns this block host; used to discover live (running) blocks. */
  messageId?: string
  /** Whether this message is still streaming (drives live-block discovery). */
  live?: boolean
  /**
   * Optional render order (blockId -> CSS order) supplied by the unified
   * message card stream so blocks interleave with A2UI / custom cards in
   * execution order. Without it the host keeps its legacy stacked layout.
   */
  itemOrder?: Record<string, number>
  /** Optional hook invoked when a block is dismissed by the user. */
  onDismiss?: (block: BlockEnvelope) => void
}>()

const emit = defineEmits<{
  (e: 'prompt', text: string): void
  (e: 'open-artifact', payload: { artifactId: string; version?: number; format?: string }): void
  (e: 'image-preview', payload: { src: string; alt: string }): void
}>()

interface BlockDirectiveRef {
  blockId: string
  blockType: string
  seq?: number
  state?: string
}

interface BlockRuntime {
  loading: boolean
  error: string
  notFound: boolean
  submitting: boolean
  submitError: string
  pendingSubmit: BlockSubmit | null
}

const blockStore = createBlockStore()
const runtimes = reactive<Record<string, BlockRuntime>>({})
const started = new Set<string>()
const inFlight = new Set<string>()
const timers = new Map<string, ReturnType<typeof setTimeout>>()
const fetchFailures = new Map<string, number>()
let disposed = false
/**
 * When this block host mounted. A streaming assistant message has no message id
 * until the server answers with `X-Message-Id`; during that short window the
 * host only accepts non-terminal blocks born at/after this moment, so a stuck
 * `running` block left by an earlier turn can never leak into a new message.
 */
const hostStartedAt = Date.now()

/** Distinct block directives, extracted by the shared message card collector. */
const directives = computed<BlockDirectiveRef[]>(() => {
  const state = props.store && typeof props.store === 'object' ? props.store.state : null
  return collectBlockRefs(state).map((card) => ({
    blockId: card.blockId,
    blockType: card.blockType,
    ...(card.seq !== undefined ? { seq: card.seq } : {}),
    ...(card.state !== undefined ? { state: card.state } : {}),
  }))
})

/**
 * Live blocks: a long-running tool (for example image generation or the
 * roadbook progress card) writes its block with state=running BEFORE the tool
 * returns. Completed-tool directives only exist at the end of the tool, so the
 * running card would never be seen. While this message is live we poll the
 * conversation blocks of this message and render them immediately; the
 * completed tool's directive later takes over under the same block id (deduped
 * above). Settled messages hydrate once on mount for the same reason: blocks
 * written directly to the store (no directive, e.g. roadbook_task_*) must stay
 * visible after the turn ends, a reply is sent or the page is reloaded.
 */
const liveBlocks = ref<BlockDirectiveRef[]>([])
let liveBlocksSignature = ''
const allBlockRefs = computed<BlockDirectiveRef[]>(() => {
  const out = [...directives.value]
  const seen = new Set(out.map((d) => d.blockId))
  for (const live of liveBlocks.value) {
    if (seen.has(live.blockId)) continue
    seen.add(live.blockId)
    out.push(live)
  }
  return out
})

function ensureRuntime(id: string): BlockRuntime {
  if (!runtimes[id]) {
    runtimes[id] = {
      loading: false,
      error: '',
      notFound: false,
      submitting: false,
      submitError: '',
      pendingSubmit: null,
    }
  }
  return runtimes[id]
}

function clearTimer(id: string): void {
  const timer = timers.get(id)
  if (timer !== undefined) clearTimeout(timer)
  timers.delete(id)
}

function shouldPoll(block: BlockEnvelope | undefined): boolean {
  if (!block) return false
  const state = block.state
  if (typeof state !== 'string' || !state.trim()) return false
  return !isTerminalState(state)
}

function schedulePoll(id: string, delay: number = POLL_INTERVAL_MS): void {
  if (disposed) return
  clearTimer(id)
  const timer = setTimeout(() => {
    timers.delete(id)
    void loadBlock(id, true)
  }, delay)
  timers.set(id, timer)
}

async function loadBlock(id: string, isRetry = false): Promise<void> {
  if (disposed || inFlight.has(id)) return
  inFlight.add(id)
  const rt = ensureRuntime(id)
  if (!isRetry) rt.loading = true
  try {
    const block = await fetchMovoBlock(id, props.authToken)
    if (disposed) return
    fetchFailures.delete(id)
    rt.loading = false
    if (!block) {
      rt.notFound = true
      rt.error = '未找到该块（可能已被移除）'
      clearTimer(id)
      return
    }
    rt.error = ''
    rt.notFound = false
    if (blockStore.upsert(block)) notifyBlockChanged(id)
    const latest = blockStore.get(id) || block
    if (shouldPoll(latest)) schedulePoll(id)
    else clearTimer(id)
  } catch (error) {
    if (disposed) return
    rt.loading = false
    const failures = (fetchFailures.get(id) || 0) + 1
    fetchFailures.set(id, failures)
    rt.error = blockErrorMessage(error)
    if (failures < MAX_FETCH_FAILURES) schedulePoll(id)
    else clearTimer(id)
  } finally {
    inFlight.delete(id)
  }
}

function retryFetch(id: string): void {
  fetchFailures.delete(id)
  const rt = ensureRuntime(id)
  rt.error = ''
  rt.loading = true
  void loadBlock(id, true)
}

/**
 * Re-fetch every block this host knows about. Used when a conversational edit
 * changed a block of an EARLIER message: the edited block returns to pending
 * (未提交) with new values, and the linked config block updates too. Without
 * this refresh the old message would keep showing the stale submitted card.
 */
function refreshAllBlocks(): void {
  if (disposed) return
  const ids = new Set<string>()
  for (const d of directives.value) ids.add(d.blockId)
  for (const id of blockStore.state.order) ids.add(id)
  for (const b of liveBlocks.value) ids.add(b.blockId)
  for (const id of ids) {
    ensureRuntime(id)
    void loadBlock(id, true)
  }
}

// Start loading every newly seen blockId exactly once.
watch(
  () => directives.value.map(d => d.blockId).join('\u0000'),
  () => {
    for (const d of directives.value) {
      if (started.has(d.blockId)) continue
      started.add(d.blockId)
      ensureRuntime(d.blockId)
      void loadBlock(d.blockId)
    }
  },
  { immediate: true },
)

// A chat edit (or any other turn) may change blocks that belong to this
// message. The conversation-level tick asks every host to re-fetch its blocks;
// a block that went back to pending then resumes normal polling by itself.
watch(
  () => conversationBlocksTick(props.sessionId),
  (tick, previous) => {
    if (tick && tick !== previous) refreshAllBlocks()
  },
)

/* ---------------- live block discovery (running tools) ---------------------- */

let liveBlocksTimer: ReturnType<typeof setInterval> | null = null
let liveBlocksInFlight = false
const storeRunStatus = computed(() => {
  const state = props.store && typeof props.store === 'object' ? props.store.state : null
  return String((state && state.runStatus) || '')
})

async function refreshLiveBlocks(): Promise<void> {
  const sid = String(props.sessionId || '').trim()
  const mid = String(props.messageId || '').trim()
  if (disposed || !sid || liveBlocksInFlight) return
  liveBlocksInFlight = true
  try {
    const rows = await listMovoBlocks(sid, props.authToken, mid || undefined)
    if (disposed) return
    const directiveIds = new Set(directives.value.map((d) => d.blockId))
    const kept: BlockDirectiveRef[] = []
    for (const block of rows) {
      // Prefer exact message attribution. When the host could not pass a
      // message id, fall back to the only safe signal: a non-terminal block of
      // this conversation while THIS message's execution store is running.
      // (A conversation runs one turn at a time, so it belongs to this turn.)
      // Retired card families and blocks already carried by a directive are
      // skipped (see blocks/messageBlockHydration.ts).
      if (!shouldHydrateMessageBlock(block, { messageId: mid, directiveIds, hostStartedAt })) continue
      ensureRuntime(block.id)
      if (blockStore.upsert(block)) notifyBlockChanged(block.id)
      kept.push({ blockId: block.id, blockType: block.type, seq: block.seq, state: block.state })
    }
    const signature = kept.map((b) => `${b.blockId}:${b.state}:${b.seq || 0}`).join('|')
    if (signature !== liveBlocksSignature) {
      liveBlocksSignature = signature
      liveBlocks.value = kept
    }
  } catch {
    // Live discovery is an enhancement only: keep the existing completed-tool
    // behaviour when this request fails.
  } finally {
    liveBlocksInFlight = false
  }
}

const hasLiveRunningBlocks = computed(() =>
  liveBlocks.value.some((b) => {
    const s = String(b.state || '')
    return Boolean(s) && !isTerminalState(s)
  }),
)

/** Last (session, message) pair whose store-only blocks were hydrated once. */
let hydratedKey = ''

function syncLiveBlocksPolling(): void {
  const sid = String(props.sessionId || '').trim()
  if (disposed || !sid) return
  const key = `${sid}\u0000${String(props.messageId || '').trim()}`
  const hydrate = hydratedKey !== key
  hydratedKey = key
  const need = Boolean(props.live) || storeRunStatus.value === 'running' || hasLiveRunningBlocks.value
  if (need) {
    if (!liveBlocksTimer) {
      liveBlocksTimer = setInterval(() => { void refreshLiveBlocks() }, 1200)
    }
  } else if (liveBlocksTimer) {
    clearInterval(liveBlocksTimer)
    liveBlocksTimer = null
  }
  // Hydrate once for settled messages too: without this, a block written
  // directly to the store (no tool directive) disappears when the turn ends.
  if (need || hydrate) void refreshLiveBlocks()
}

watch(
  [
    () => props.live,
    () => props.sessionId,
    () => props.messageId,
    () => storeRunStatus.value,
    () => liveBlocks.value.map((b) => `${b.blockId}:${b.state}`).join('|'),
  ],
  () => { syncLiveBlocksPolling() },
  { immediate: true },
)

// When THIS message's turn ends, conversational tools may have edited blocks
// of earlier messages (for example a submitted config-drawer that was reset to
// pending with new values). Ask every host in the conversation to re-fetch its
// blocks so the old card, the drawer and the submission receipt show the new
// configuration and its 未提交 state without a page reload.
let wasLiveMessage = false
let wasRunningTurn = false
watch(
  [() => Boolean(props.live), storeRunStatus],
  ([live, status]) => {
    const running = status === 'running'
    if ((wasLiveMessage && !live) || (wasRunningTurn && !running)) {
      requestConversationBlocksRefresh(props.sessionId)
    }
    wasLiveMessage = live
    wasRunningTurn = running
  },
  { immediate: true },
)

interface BlockEntry {
  id: string
  block: BlockEnvelope | null
  rt: BlockRuntime | undefined
}

const entries = computed<BlockEntry[]>(() =>
  allBlockRefs.value.map(d => ({
    id: d.blockId,
    block: blockStore.state.blocks.get(d.blockId) || null,
    rt: runtimes[d.blockId],
  })),
)

/**
 * Dismissed blocks are hidden locally (dismiss action); everything else renders,
 * except retired card families (pre-trip mock booking) that older conversations
 * may still carry as persisted directives.
 */
const visibleEntries = computed<BlockEntry[]>(() =>
  entries.value.filter(entry => {
    if (isRetiredBlockId(entry.id)) return false
    if (blockStore.isLocalHidden(entry.id)) return false
    // config-drawer blocks render inline as a config card (ConfigDrawerBlock);
    // the card's open action raises an explicit drawer request below, while
    // the top-right trigger keeps rendering the active block.
    return true
  }),
)

/**
 * Timing rule for chat cards: the answer text always comes first, and every
 * settled (terminal) card waits until this message has finished streaming so
 * the user never reads a finished card before the text that introduces it.
 * Only process cards (a running/queued/exporting operation) may appear while
 * the text is still streaming — that is how a long image or roadbook task
 * shows its intermediate state live.
 *
 * A process card that is ALREADY on screen stays visible when it settles: the
 * image block that showed the progress bar keeps the same id and renderer and
 * becomes the finished picture in place (no hide → reappear as a "new" card).
 */
const stickyProcessIds = ref<Set<string>>(new Set())
function cardStateOf(entry: BlockEntry): { id: string; state: unknown } {
  return { id: entry.id, state: entry.block && entry.block.state }
}
watch(
  [
    () => Boolean(props.live),
    () => visibleEntries.value.map(entry => `${entry.id}\u0000${String((entry.block && entry.block.state) || '')}`).join('|'),
  ],
  ([live]) => {
    const next = nextStickyProcessIds(stickyProcessIds.value, visibleEntries.value.map(cardStateOf), Boolean(live))
    if (next.size !== stickyProcessIds.value.size || [...next].some(id => !stickyProcessIds.value.has(id))) {
      stickyProcessIds.value = next
    }
  },
  { immediate: true },
)
const renderedEntries = computed<BlockEntry[]>(() => {
  if (!props.live) return visibleEntries.value
  const sticky = stickyProcessIds.value
  return liveRenderedEntries(
    visibleEntries.value.filter(entry => Boolean(entry.block)),
    sticky,
    cardStateOf,
  )
})

// ---------------- config-drawer registry -------------------------------------

/** The scope shared with ConfigDrawer and the registry (sessionId || ''). */
const drawerScope = (): string => props.sessionId || ''

/** Every drawer-type block (config-drawer / itinerary-plan) this ChatBlocks instance owns and has loaded. */
const drawerCandidates = computed<DrawerCandidate[]>(() => {
  const scope = drawerScope()
  const out: DrawerCandidate[] = []
  for (const entry of entries.value) {
    const block = entry.block
    if (!block || !isDrawerBlockType(block.type)) continue
    const view = drawerTriggerView(block)
    const parsed = typeof block.updatedAt === 'string' ? Date.parse(block.updatedAt) : NaN
    const seq = Number(block.seq)
    out.push({
      blockId: block.id,
      sessionId: scope,
      updatedAt: Number.isFinite(parsed) ? parsed : 0,
      seq: Number.isFinite(seq) ? seq : 0,
      state: typeof block.state === 'string' ? block.state : '',
      blockType: block.type,
      label: view ? view.label : '',
      hint: view ? view.hint : '',
      stateLabel: view ? view.stateLabel : '',
    })
  }
  return out
})

let publishedScope = drawerScope()
let ownedDrawerIds: string[] = []

// Publish on every blockStore change (state/response/updatedAt), withdraw blocks
// that disappear or when this instance unmounts.
watch(
  drawerCandidates,
  (next) => {
    const scope = drawerScope()
    if (scope !== publishedScope) {
      for (const id of ownedDrawerIds) withdrawDrawerCandidate(publishedScope, id)
      ownedDrawerIds = []
      publishedScope = scope
    }
    const nextIds = new Set(next.map((c) => c.blockId))
    for (const id of ownedDrawerIds) {
      if (!nextIds.has(id)) withdrawDrawerCandidate(scope, id)
    }
    for (const candidate of next) publishDrawerCandidate({ ...candidate, sessionId: scope })
    ownedDrawerIds = next.map((c) => c.blockId)
  },
  { immediate: true },
)

/**
 * The top-right anchor lives in InteractionDrawerHost, which is keyed by the
 * session id and therefore re-mounts when a brand-new chat receives its first
 * session id. Teleport's target node must follow the *current* anchor element
 * of THIS pane; observing it keeps the quick "配置" entry available in default
 * (no-agent) chats too.
 *
 * Several panes stay mounted (v-show) at the same time, each with its own
 * InteractionDrawerHost → several #movo-block-drawer-anchor nodes exist. The
 * anchor must be looked up inside this pane's .chat-file-main, never with a
 * document-wide getElementById (which always returns the first, possibly hidden
 * pane's anchor).
 */
const rootRef = ref<HTMLElement | null>(null)
const drawerAnchorEl = ref<HTMLElement | null>(null)
const drawerAnchorNonce = ref(0)
let drawerAnchorObserver: MutationObserver | null = null
function findDrawerAnchor(): HTMLElement | null {
  const root = rootRef.value
  if (!root || typeof root.closest !== 'function') return null
  const host = root.closest('.chat-file-main')
  if (!host) return null
  return host.querySelector<HTMLElement>('#movo-block-drawer-anchor')
}
function syncDrawerAnchor(): void {
  if (typeof document === 'undefined') return
  const el = findDrawerAnchor()
  if (el !== drawerAnchorEl.value) {
    drawerAnchorEl.value = el
    drawerAnchorNonce.value += 1
  }
}
/** Explicit card request wins over the newest-candidate fallback. */
const activeDrawerId = computed(() => requestedDrawerIdForScope(drawerScope()) || activeDrawerIdForScope(drawerScope()))
/** Only the instance that owns the active block resolves it to an envelope. */
const activeDrawerBlock = computed<BlockEnvelope | null>(() => {
  const id = activeDrawerId.value
  if (!id) return null
  if (!drawerCandidates.value.some((c) => c.blockId === id)) return null
  return blockStore.state.blocks.get(id) || null
})
const activeDrawerRt = computed<BlockRuntime | undefined>(() => {
  const block = activeDrawerBlock.value
  return block ? runtimes[block.id] : undefined
})
/** Reactive nonce handed to ConfigDrawer; >0 asks it to open (again). */
const activeDrawerOpenRequest = computed(() => {
  const block = activeDrawerBlock.value
  return block ? openDrawerRequest(drawerScope(), block.id) : 0
})

/**
 * Exactly one ChatBlocks instance renders the top-right trigger and the drawer
 * panel per conversation scope. Without this claim every instance that happens
 * to own a candidate could teleport its own bar into the same anchor (the
 * "two 配置 2 pills" bug) and its own drawer could stay open behind the first.
 */
const drawerSurfaceToken = createDrawerSurfaceToken()
let releaseDrawerSurface: (() => void) | null = null
const drawerSurfaceEligible = computed(() => Boolean(drawerAnchorEl.value && activeDrawerBlock.value))
const rendersDrawerSurface = computed(() =>
  drawerSurfaceEligible.value && drawerSurfaceOwner(drawerScope()) === drawerSurfaceToken,
)
watch(
  [drawerSurfaceEligible, () => drawerScope()],
  ([eligible, scope]) => {
    if (releaseDrawerSurface) {
      releaseDrawerSurface()
      releaseDrawerSurface = null
    }
    if (eligible) releaseDrawerSurface = claimDrawerSurface(scope, drawerSurfaceToken)
  },
  { immediate: true },
)

/**
 * Every drawer entry of this conversation, taken from the registry so blocks owned
 * by OTHER ChatBlocks instances (earlier / later assistant messages) are included.
 * One entry → single trigger pill; several → the "配置" dropdown in DrawerTriggerBar.
 */
const drawerTriggerItems = computed<DrawerTriggerInfo[]>(() =>
  drawerCandidatesForScope(drawerScope()).map((c) => ({
    blockId: c.blockId,
    blockType: c.blockType || '',
    label: c.label || '配置',
    hint: c.hint || '',
    state: c.state || '',
    stateLabel: c.stateLabel || '',
  })),
)
/** Block whose drawer is currently open (aria-expanded on the trigger). */
const drawerOpenId = ref('')
/** Bumped after a successful itinerary-plan submit → ItineraryPlanDrawer closes itself. */
const drawerCloseTick = ref(0)

function onTriggerOpen(blockId: string): void {
  if (!blockId) return
  drawerOpenId.value = blockId
  requestOpenDrawer(drawerScope(), blockId)
}

function onDrawerClosed(): void {
  const block = activeDrawerBlock.value
  clearOpenDrawerRequest(drawerScope(), block ? block.id : undefined)
  drawerOpenId.value = ''
}

async function onDrawerSubmit(payload: BlockSubmit): Promise<void> {
  const block = activeDrawerBlock.value
  if (!block) return
  const ok = await submitBlock(block.id, payload)
  // Once the submission is recorded the drawer must get out of the way: the
  // conversation continues below it (poster generation, plan review, roadbook
  // generation …). This covers config-drawer AND itinerary-plan.
  if (ok && (block.type === 'config-drawer' || block.type === 'itinerary-plan')) drawerCloseTick.value += 1
}

onMounted(() => {
  if (typeof document === 'undefined') return
  if (typeof MutationObserver !== 'undefined') {
    drawerAnchorObserver = new MutationObserver(() => syncDrawerAnchor())
    drawerAnchorObserver.observe(document.body, { childList: true, subtree: true })
  }
})

// The root element itself only exists once this message has block entries
// (v-if on the template root), so the first scoped anchor lookup happens after
// a render that produced the root.
onUpdated(() => syncDrawerAnchor())

// ---------------- action bus: default handlers -------------------------------

/**
 * The host composer treats "send while the current turn is still running" as a
 * stop request (see useChatRuntimeStore.sendMessage), so a follow-up prompt
 * emitted from a block while the assistant is still streaming would cancel the
 * turn and be dropped. Wait for the execution store's run to become terminal
 * before emitting the prompt, with a bounded fallback.
 */
async function emitPromptWhenIdle(text: string): Promise<void> {
  const value = String(text || '').trim()
  if (!value) return
  const deadline = Date.now() + 30000
  while (!disposed && Date.now() < deadline) {
    const status = props.store && props.store.state ? props.store.state.runStatus : undefined
    if (status !== 'running') break
    await new Promise((resolve) => setTimeout(resolve, 200))
  }
  if (disposed) return
  // Give the composer/pane a tick to flip out of its busy state after run.completed.
  await new Promise((resolve) => setTimeout(resolve, 300))
  if (disposed) return
  emit('prompt', value)
}

const unregisterHandlers: Array<() => void> = []

function registerDefaults(): void {
  const register = (kind: string, handler: BlockActionHandler): void => {
    // Handlers live in a module-level bus shared by every ChatBlocks instance
    // (one per assistant message). Only the instance that owns the block may
    // handle its action; others return false so the bus keeps looking.
    unregisterHandlers.push(registerBlockActionHandler(kind, (ctx: BlockActionContext) => {
      const blockId = ctx && ctx.block && typeof ctx.block.id === 'string' ? ctx.block.id : ''
      if (!blockId || !blockStore.has(blockId)) return false
      return handler(ctx)
    }))
  }

  register('send_prompt', (ctx: BlockActionContext): boolean => {
    const prompt = ctx.action && typeof ctx.action.prompt === 'string' ? ctx.action.prompt : ''
    if (!prompt.trim()) return false
    void emitPromptWhenIdle(prompt)
    return true
  })

  const openArtifact = (ctx: BlockActionContext): boolean => {
    const action = ctx.action
    if (!action || !action.artifactId) return false
    const payload: { artifactId: string; version?: number; format?: string } = { artifactId: String(action.artifactId) }
    if (typeof action.version === 'number' && Number.isFinite(action.version)) payload.version = action.version
    if (typeof action.format === 'string' && action.format) payload.format = action.format
    emit('open-artifact', payload)
    return true
  }
  register('open_artifact', openArtifact)
  register('export_artifact', openArtifact)

  register('open_url', (ctx: BlockActionContext): boolean => {
    const url = ctx.action && typeof ctx.action.url === 'string' ? ctx.action.url.trim() : ''
    if (!url) return false
    let parsed: URL | null = null
    try { parsed = new URL(url) } catch { parsed = null }
    if (!parsed || (parsed.protocol !== 'http:' && parsed.protocol !== 'https:')) return false
    if (typeof window !== 'undefined' && typeof window.open === 'function') {
      window.open(url, '_blank', 'noopener')
    }
    return true
  })

  register('copy', async (ctx: BlockActionContext): Promise<boolean> => {
    const text = ctx.action && typeof ctx.action.text === 'string' ? ctx.action.text : ''
    if (!text) return false
    try {
      if (typeof navigator === 'undefined' || !navigator.clipboard || typeof navigator.clipboard.writeText !== 'function') {
        return false
      }
      await navigator.clipboard.writeText(text)
      return true
    } catch {
      return false
    }
  })

  register('dismiss', (ctx: BlockActionContext): boolean => {
    const id = ctx.block && ctx.block.id ? String(ctx.block.id) : ''
    if (!id) return false
    clearTimer(id)
    blockStore.setLocalHidden(id, true)
    if (typeof props.onDismiss === 'function') {
      try { props.onDismiss(ctx.block) } catch { /* user hook must not break dismiss */ }
    }
    return true
  })

  // Inline config card → open its own drawer. Only config-drawer blocks are
  // handled here; every other block's open_panel keeps its previous behaviour.
  register('open_panel', (ctx: BlockActionContext): boolean => {
    if (!ctx.block || !isDrawerBlockType(ctx.block.type)) return false
    const blockId = typeof ctx.block.id === 'string' ? ctx.block.id.trim() : ''
    if (!blockId) return false
    requestOpenDrawer(drawerScope(), blockId)
    return true
  })
}

registerDefaults()

async function onBlockAction(action: BlockAction, block: BlockEnvelope): Promise<void> {
  if (!action || typeof action !== 'object') return
  try {
    await dispatchBlockAction({ block, action })
  } catch {
    /* dispatchBlockAction already isolates handler failures */
  }
}

// ---------------- submit -----------------------------------------------------

async function submitBlock(id: string, payload: BlockSubmit): Promise<boolean> {
  const rt = ensureRuntime(id)
  if (rt.submitting) return false
  const actionKey = payload && typeof payload.actionKey === 'string' ? payload.actionKey.trim() : ''
  if (!actionKey) {
    rt.pendingSubmit = payload
    rt.submitError = '提交缺少 actionKey'
    return false
  }
  rt.submitting = true
  rt.submitError = ''
  try {
    const updated = await submitMovoBlockAction(
      id,
      {
        actionKey,
        ...(payload.values !== undefined ? { values: payload.values } : {}),
        ...(typeof payload.prompt === 'string' && payload.prompt.trim() ? { prompt: payload.prompt } : {}),
      },
      props.authToken,
    )
    if (disposed) return false
    rt.submitting = false
    rt.pendingSubmit = null
    rt.submitError = ''
    blockStore.upsert(updated)
    const latest = blockStore.get(id) || updated
    // Continue the conversation: an explicit submit prompt wins, otherwise the
    // server-provided followUpPrompt on the updated block.
    const explicit = typeof payload.prompt === 'string' ? payload.prompt.trim() : ''
    const followUp = latest?.payload && typeof latest.payload.followUpPrompt === 'string'
      ? latest.payload.followUpPrompt.trim()
      : ''
    const next = explicit || followUp
    const hasValues = payload.values !== undefined
    if (next || hasValues) {
      // ONE machine-readable submission contract for every card protocol: the
      // Agent receives `[块提交] {blockId, actionKey, values}` (optionally preceded
      // by a natural-language prompt). Event blocks (a2ui / component) often have
      // no prose prompt, so the marker itself is the message.
      let text = next
      if (hasValues) {
        try {
          const context = JSON.stringify({ blockId: id, actionKey: payload.actionKey, values: payload.values })
          const marker = '[块提交] ' + (context.length > 6000 ? context.slice(0, 6000) : context)
          text = next ? next + '\n\n' + marker : marker
        } catch { /* unserializable values: send the plain follow-up */ }
      }
      if (text) void emitPromptWhenIdle(text)
    }
    if (shouldPoll(latest)) schedulePoll(id)
    else clearTimer(id)
    return true
  } catch (error) {
    if (disposed) return false
    rt.submitting = false
    rt.pendingSubmit = payload
    rt.submitError = blockErrorMessage(error)
    return false
  }
}

function onBlockSubmit(payload: BlockSubmit, block: BlockEnvelope): void {
  const id = block && typeof block.id === 'string' && block.id
    ? block.id
    : ''
  if (!id) return
  void submitBlock(id, payload)
}

function retrySubmit(id: string): void {
  const rt = runtimes[id]
  if (!rt || !rt.pendingSubmit || rt.submitting) return
  void submitBlock(id, rt.pendingSubmit)
}

onBeforeUnmount(() => {
  disposed = true
  if (releaseDrawerSurface) {
    releaseDrawerSurface()
    releaseDrawerSurface = null
  }
  drawerAnchorObserver?.disconnect()
  drawerAnchorObserver = null
  if (liveBlocksTimer) {
    clearInterval(liveBlocksTimer)
    liveBlocksTimer = null
  }
  for (const timer of timers.values()) clearTimeout(timer)
  timers.clear()
  // Leave the registry so another instance (or a later mount) can take over.
  for (const id of ownedDrawerIds) withdrawDrawerCandidate(publishedScope, id)
  ownedDrawerIds = []
  for (const unregister of unregisterHandlers) {
    try { unregister() } catch { /* ignore */ }
  }
  unregisterHandlers.length = 0
})
</script>

<template>
  <div v-if="renderedEntries.length" ref="rootRef" class="movo-blocks" :class="{ 'movo-blocks--ordered': Boolean(itemOrder) }" data-movo-blocks>
    <div
      v-for="entry in renderedEntries"
      :key="entry.id"
      class="movo-blocks__item"
      :data-block-ref="entry.id"
      :style="itemOrder && itemOrder[entry.id] !== undefined ? { order: itemOrder[entry.id] } : undefined"
    >
      <template v-if="entry.block">
        <BlockRenderer :block="entry.block" :session-id="sessionId" :auth-token="authToken" @action="onBlockAction" @submit="onBlockSubmit" @preview="payload => emit('image-preview', payload)" />
        <div
          v-if="entry.rt && entry.rt.submitError"
          class="movo-blocks__notice movo-blocks__notice--error"
          role="alert"
          data-movo-block-submit-error
        >
          <span class="movo-blocks__notice-text">提交失败：{{ entry.rt.submitError }}</span>
          <button
            type="button"
            class="movo-blocks__retry"
            :disabled="Boolean(entry.rt.submitting)"
            @click="retrySubmit(entry.id)"
          >{{ entry.rt.submitting ? '提交中…' : '重试' }}</button>
        </div>
      </template>
      <template v-else>
        <div
          v-if="entry.rt && entry.rt.error"
          class="movo-blocks__notice movo-blocks__notice--error"
          role="alert"
          data-movo-block-fetch-error
        >
          <span class="movo-blocks__notice-text">块加载失败：{{ entry.rt.error }}</span>
          <button
            type="button"
            class="movo-blocks__retry"
            :disabled="Boolean(entry.rt.loading)"
            @click="retryFetch(entry.id)"
          >{{ entry.rt.loading ? '加载中…' : '重试' }}</button>
        </div>
        <div
          v-else-if="entry.rt && entry.rt.loading"
          class="movo-blocks__notice movo-blocks__notice--loading"
          data-movo-block-loading
        >正在加载内容块…</div>
      </template>
    </div>
  </div>

  <!-- Top-right entry for drawer-type blocks (config-drawer + itinerary-plan).
       Only the instance that owns the active block renders it, so exactly one
       trigger / dropdown exists per conversation. One entry → pill; several →
       a "配置" dropdown listing every drawer block of this conversation. -->
  <Teleport v-if="rendersDrawerSurface" :key="'drawer-anchor:' + drawerAnchorNonce" :to="drawerAnchorEl">
    <DrawerTriggerBar
      :candidates="drawerTriggerItems"
      :active-id="activeDrawerId"
      :open="drawerOpenId !== '' && drawerOpenId === activeDrawerId"
      @open="onTriggerOpen"
    />
  </Teleport>

  <!-- Drawer panels (each teleports its own overlay + <aside> into <body>). -->
  <ConfigDrawer
    v-if="rendersDrawerSurface && activeDrawerBlock && activeDrawerBlock.type === 'config-drawer'"
    :key="'cfg:' + activeDrawerBlock.id"
    :block="activeDrawerBlock"
    :submitting="Boolean(activeDrawerRt && activeDrawerRt.submitting)"
    :submit-error="(activeDrawerRt && activeDrawerRt.submitError) || ''"
    :open-request="activeDrawerOpenRequest"
    :close-request="drawerCloseTick"
    @submit="onDrawerSubmit"
    @close="onDrawerClosed"
  />
  <ItineraryPlanDrawer
    v-else-if="rendersDrawerSurface && activeDrawerBlock && activeDrawerBlock.type === 'itinerary-plan'"
    :key="'plan:' + activeDrawerBlock.id"
    :block="activeDrawerBlock"
    :submitting="Boolean(activeDrawerRt && activeDrawerRt.submitting)"
    :submit-error="(activeDrawerRt && activeDrawerRt.submitError) || ''"
    :open-request="activeDrawerOpenRequest"
    :close-request="drawerCloseTick"
    @submit="onDrawerSubmit"
    @close="onDrawerClosed"
  />
</template>

<style scoped>
.movo-blocks {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin: 12px 0;
  width: 100%;
}
.movo-blocks--ordered { display: contents; }
.movo-blocks__item { min-width: 0; }
.movo-blocks__notice {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-top: 6px;
  padding: 7px 11px;
  border-radius: 8px;
  font-size: 12.5px;
  line-height: 1.5;
}
.movo-blocks__notice--error {
  border: 1px solid var(--m-danger-border, rgba(220, 38, 38, .25));
  background: var(--m-danger-soft, rgba(220, 38, 38, .06));
  color: var(--m-danger, #b91c1c);
}
.movo-blocks__notice--loading {
  border: 1px solid var(--m-border, #e5e7eb);
  background: var(--m-bg, #fff);
  color: var(--m-muted, #6b7280);
}
.movo-blocks__notice-text { min-width: 0; overflow-wrap: anywhere; }
.movo-blocks__retry {
  flex: none;
  padding: 3px 10px;
  border: 1px solid currentColor;
  border-radius: 6px;
  background: transparent;
  color: inherit;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}
.movo-blocks__retry:disabled { opacity: .55; cursor: not-allowed; }
</style>
