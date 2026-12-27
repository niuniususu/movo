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
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import type { BlockAction, BlockActionContext, BlockEnvelope, BlockSubmit } from '../../blocks/types'
import { createBlockStore } from '../../blocks/store'
import { isTerminalState } from '../../blocks/specs'
import {
  dispatchBlockAction,
  registerBlockActionHandler,
  type BlockActionHandler,
} from '../../blocks/actions'
import { blockErrorMessage, fetchMovoBlock, submitMovoBlockAction } from '../../api/movoUiBlocks'
import { readUiDirective } from '../interaction/movoUi'
import BlockRenderer from './BlockRenderer.vue'
import ConfigDrawer from './ConfigDrawer.vue'
import ItineraryPlanDrawer from './ItineraryPlanDrawer.vue'
import DrawerTriggerBar from './DrawerTriggerBar.vue'
import {
  activeDrawerIdForScope,
  clearOpenDrawerRequest,
  drawerCandidatesForScope,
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
  /** Optional hook invoked when a block is dismissed by the user. */
  onDismiss?: (block: BlockEnvelope) => void
}>()

const emit = defineEmits<{
  (e: 'prompt', text: string): void
  (e: 'open-artifact', payload: { artifactId: string; version?: number; format?: string }): void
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

/** Distinct block directives from completed tool items, in message order. */
const directives = computed<BlockDirectiveRef[]>(() => {
  const out: BlockDirectiveRef[] = []
  const seen = new Set<string>()
  const state = props.store && typeof props.store === 'object' ? props.store.state : null
  if (!state) return out
  const order: string[] = Array.isArray(state.order) ? state.order : []
  const items: Record<string, any> = state.items || {}
  for (const itemId of order) {
    const item = items[itemId]
    if (!item || item.kind !== 'tool' || item.status !== 'completed') continue
    let directive: any = null
    try {
      directive = readUiDirective(item.payload, item)
    } catch {
      directive = null
    }
    // v2 tool results may carry additional block directives in payload.uiBlocks
    // (e.g. bid_finish renders four review blocks alongside its artifact card).
    const extras: any[] = []
    const rawExtras = item.payload && typeof item.payload === 'object' ? (item.payload as any).uiBlocks : null
    if (Array.isArray(rawExtras)) {
      for (const extra of rawExtras) {
        if (extra && typeof extra === 'object') extras.push(extra)
      }
    }
    const candidates = [directive, ...extras]
    for (const candidate of candidates) {
      if (!candidate || candidate.type !== 'block') continue
      const blockId = typeof candidate.blockId === 'string' ? candidate.blockId.trim() : ''
      if (!blockId || seen.has(blockId)) continue
      seen.add(blockId)
      out.push({
        blockId,
        blockType: typeof candidate.blockType === 'string' ? candidate.blockType : '',
        seq: typeof candidate.seq === 'number' ? candidate.seq : undefined,
        state: typeof candidate.state === 'string' ? candidate.state : undefined,
      })
    }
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
    blockStore.upsert(block)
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

interface BlockEntry {
  id: string
  block: BlockEnvelope | null
  rt: BlockRuntime | undefined
}

const entries = computed<BlockEntry[]>(() =>
  directives.value.map(d => ({
    id: d.blockId,
    block: blockStore.state.blocks.get(d.blockId) || null,
    rt: runtimes[d.blockId],
  })),
)

/** Dismissed blocks are hidden locally (dismiss action); everything else renders. */
const visibleEntries = computed<BlockEntry[]>(() =>
  entries.value.filter(entry => {
    if (blockStore.isLocalHidden(entry.id)) return false
    // config-drawer blocks render inline as a config card (ConfigDrawerBlock);
    // the card's open action raises an explicit drawer request below, while
    // the top-right trigger keeps rendering the active block.
    return true
  }),
)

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

const drawerAnchorReady = ref(false)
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
  // itinerary-plan: once confirm / revise was recorded, get the drawer out of the way
  // so the follow-up turn (roadbook generation, revised plan reference) is visible.
  if (ok && block.type === 'itinerary-plan') drawerCloseTick.value += 1
}

onMounted(() => {
  if (typeof document === 'undefined') return
  if (document.getElementById('movo-block-drawer-anchor')) {
    drawerAnchorReady.value = true
    return
  }
  void nextTick(() => {
    drawerAnchorReady.value = !!document.getElementById('movo-block-drawer-anchor')
  })
})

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
    if (next) {
      // Standard machine-readable submission context: the Agent receives the
      // confirmed values (for example a form's edited fields) with the follow-up
      // prompt, so it never has to guess what the user changed on the card.
      let text = next
      if (payload.values !== undefined) {
        try {
          const context = JSON.stringify({ blockId: id, actionKey: payload.actionKey, values: payload.values })
          text = next + '\n\n[块提交] ' + (context.length > 6000 ? context.slice(0, 6000) : context)
        } catch { /* unserializable values: send the plain follow-up */ }
      }
      void emitPromptWhenIdle(text)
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
  <div v-if="visibleEntries.length" class="movo-blocks" data-movo-blocks>
    <div
      v-for="entry in visibleEntries"
      :key="entry.id"
      class="movo-blocks__item"
      :data-block-ref="entry.id"
    >
      <template v-if="entry.block">
        <BlockRenderer :block="entry.block" @action="onBlockAction" @submit="onBlockSubmit" />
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
  <Teleport v-if="drawerAnchorReady && activeDrawerBlock" to="#movo-block-drawer-anchor">
    <DrawerTriggerBar
      :candidates="drawerTriggerItems"
      :active-id="activeDrawerId"
      :open="drawerOpenId !== '' && drawerOpenId === activeDrawerId"
      @open="onTriggerOpen"
    />
  </Teleport>

  <!-- Drawer panels (each teleports its own overlay + <aside> into <body>). -->
  <ConfigDrawer
    v-if="drawerAnchorReady && activeDrawerBlock && activeDrawerBlock.type === 'config-drawer'"
    :key="'cfg:' + activeDrawerBlock.id"
    :block="activeDrawerBlock"
    :submitting="Boolean(activeDrawerRt && activeDrawerRt.submitting)"
    :submit-error="(activeDrawerRt && activeDrawerRt.submitError) || ''"
    :open-request="activeDrawerOpenRequest"
    @submit="onDrawerSubmit"
    @close="onDrawerClosed"
  />
  <ItineraryPlanDrawer
    v-else-if="drawerAnchorReady && activeDrawerBlock && activeDrawerBlock.type === 'itinerary-plan'"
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
  border: 1px solid rgba(220, 38, 38, .25);
  background: rgba(220, 38, 38, .06);
  color: #b91c1c;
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
