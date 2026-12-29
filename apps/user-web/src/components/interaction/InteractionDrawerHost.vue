<script setup lang="ts">
/**
 * Hosts the conversation-level tools of one chat pane (T-0095 v2):
 *
 *  - agent-bound interaction pages: driven by server-side interaction records.
 *    Mount restores pending interactions (`GET /interactions?status=pending`);
 *    a newly arrived live v2 `open_form` directive in `payload.ui` auto-opens
 *    its interaction (deduped by `interactionId`; historical directives never
 *    pop). The toolbar opens an existing pending interaction or creates a new
 *    one (`POST /interactions`). Submitting goes through
 *    `POST /interactions/{id}/submit`; the returned `continuation.text` is sent
 *    through the existing chat `send` path. Cancelling uses `POST /cancel`, and
 *    409 expired/cancelled/already states are shown from the server record.
 *    Legacy v1 `open_form` (no interactionId) keeps the local fallback path.
 *  - `文件与成果` drawer: user uploads + generated images + regular artifacts +
 *    server-side job artifacts (`GET /job-artifacts?sessionId=`, durable across
 *    reloads/restarts).
 *  - `对话历史` drawer: past sessions + this conversation's turn outline.
 */
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import {
  InteractionHttpError,
  cancelInteraction,
  createInteraction,
  getInteraction,
  getInteractionPage,
  listInteractionPages,
  listInteractions,
  listJobArtifacts,
  submitInteraction,
  type InteractionPage,
  type InteractionPageMeta,
  type InteractionPublic,
  type InteractionStatus,
  type JobArtifactPublic,
} from '../../api/interactionPages'
import { ensureMessageExecutionV3 } from '../../features/execution-v3/stores/messageExecution'
import { visibleAnswerArtifacts } from '../../features/execution-v3/domain/artifactVisibility'
import { withoutCodeChangeArtifacts } from '../chat/codeChangeArtifacts'
import type { ArtifactItem } from '../../features/execution-v3/domain/delivery'
import InteractionDrawer from './InteractionDrawer.vue'
import ConversationArtifactsDrawer, {
  type ConversationArtifactEntry,
  type ConversationImageEntry,
  type ConversationUploadEntry,
} from './ConversationArtifactsDrawer.vue'
import ConversationHistoryDrawer from './ConversationHistoryDrawer.vue'
import { noteUnknownUiDirective, normalizeUiRun, readUiDirective } from './movoUi'
import type { MovoUiRun } from './movoUi'
import { jobResultRevision } from './jobResults'
import { listArtifacts, type ArtifactSummary } from '../../api/artifactDocs'
import { collectArtifactDirectives } from '../artifact/artifactStore'
import { clearInteractionRecords, interactionRecords, mergeInteractionRecords } from './interactionStore'
import { listMovoBlocks } from '../../api/movoUiBlocks'
import type { BlockEnvelope } from '../../blocks/types'

const props = defineProps<{
  messages: any[]
  sessionId?: string
  agentKey?: string
  authToken?: string
  userId?: string
  mainId?: string
}>()

const emit = defineEmits<{
  (e: 'send-interaction', text: string): void
  (e: 'artifact-open', artifact: ArtifactItem, message: any, index: number): void
  (e: 'artifact-download', artifact: ArtifactItem): void
  (e: 'image-preview', src: string, alt: string): void
  (e: 'select-session', id: string): void
  (e: 'jump-turn', index: number): void
  (e: 'new-chat'): void
}>()

interface OpenFormDirective { key: string; pageId: string; interactionId?: string; data: Record<string, any>; run?: MovoUiRun | null }

const pages = ref<InteractionPageMeta[]>([])
const activePage = ref<InteractionPage | null>(null)
const activeData = ref<Record<string, any>>({})
const activeInteraction = ref<InteractionPublic | null>(null)
/** T-0099: run metadata for a legacy (no interactionId) drawer page opened from a directive. */
const legacyRun = ref<MovoUiRun | null>(null)
const show = ref(false)
const artifactsOpen = ref(false)
const historyOpen = ref(false)
const busy = ref(false)
const notice = ref('')
const now = ref(Date.now())
/** Shared with InteractionInlineCard (T-0097): one reactive map for both presentations. */
const interactionMap = interactionRecords
const jobArtifacts = ref<JobArtifactPublic[]>([])
const artifactsLoading = ref(false)
/** Editable HTML documents / 路书 of this conversation (T-0096, server-side list). */
const artifactDocs = ref<ArtifactSummary[]>([])
let docsSeq = 0
/** Standard `image` blocks of this conversation (e.g. generated poster images). */
const imageBlocks = ref<BlockEnvelope[]>([])
let imageBlockSeq = 0

const pageCache = new Map<string, InteractionPage>()
const handled = new Set<string>()
/** Interaction ids the user explicitly closed; a passive pending refresh must not pop them again. */
const dismissed = new Set<string>()
const expiryProbe = new Map<string, number>()
let seenInitial = false
let previousSessionId: string | undefined = props.sessionId
let clockTimer: number | undefined
let artifactsPoll: number | undefined

function delay(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

function toMillis(value: unknown): number | null {
  if (value === null || value === undefined || value === '') return null
  if (typeof value === 'number' && Number.isFinite(value)) return value < 1e12 ? value * 1000 : value
  if (typeof value === 'string') {
    const text = value.trim()
    if (!text) return null
    if (/^\d+(\.\d+)?$/.test(text)) {
      const numeric = Number(text)
      return numeric < 1e12 ? numeric * 1000 : numeric
    }
    const parsed = Date.parse(text)
    return Number.isFinite(parsed) ? parsed : null
  }
  return null
}

function createdMs(item: InteractionPublic): number {
  return toMillis(item.createdAt) ?? 0
}

/* ------------------------------------------------------------------ */
/* Interaction pages metadata                                          */
/* ------------------------------------------------------------------ */

async function refreshPages(): Promise<void> {
  const sid = props.sessionId
  const agentKey = props.agentKey
  if (!sid && !agentKey) { pages.value = []; return }
  try {
    const result = await listInteractionPages({ sessionId: sid, agentKey, authToken: props.authToken })
    if (props.sessionId !== sid || props.agentKey !== agentKey) return
    pages.value = result.pages
  } catch {
    pages.value = []
  }
}

async function loadPage(pageId: string, agentKey?: string): Promise<InteractionPage | null> {
  const cached = pageCache.get(pageId)
  if (cached) return cached
  const page = await getInteractionPage(pageId, {
    sessionId: props.sessionId,
    agentKey: agentKey || props.agentKey || undefined,
    authToken: props.authToken,
  })
  if (page) pageCache.set(pageId, page)
  return page
}

/* ------------------------------------------------------------------ */
/* Server-side interaction records                                     */
/* ------------------------------------------------------------------ */

function mergeInteractions(list: InteractionPublic[]): void {
  mergeInteractionRecords(list)
}

function clearInteractions(): void {
  clearInteractionRecords()
}

/**
 * Whether the page is configured for in-conversation rendering (`display: "inline"`).
 * Inline pages are rendered by `InteractionInlineCard` inside the message stream, so the
 * host must not auto-pop the drawer for them; the manual toolbar entry still opens it.
 */
async function isInlinePage(pageId: string | undefined): Promise<boolean> {
  const id = String(pageId || '')
  if (!id) return false
  const meta = pages.value.find((page) => page.id === id)
  if (meta) return meta.display === 'inline'
  try {
    const page = await loadPage(id)
    return page?.display === 'inline'
  } catch {
    return false
  }
}

function pendingForPage(pageId: string): InteractionPublic | null {
  const list = Object.values(interactionMap)
    .filter((item) => item && item.pageId === pageId && item.status === 'pending')
    .sort((a, b) => createdMs(b) - createdMs(a))
  return list[0] || null
}

function pickLatestPending(items: InteractionPublic[], pageId: string): InteractionPublic | null {
  const list = items
    .filter((item) => item && item.status === 'pending' && item.pageId === pageId)
    .sort((a, b) => createdMs(b) - createdMs(a))
  return list[0] || null
}

const remainingMs = computed<number | null>(() => {
  const current = activeInteraction.value
  if (!current || current.status !== 'pending') return null
  const end = toMillis(current.expiresAt)
  if (end === null) return null
  return end - now.value
})

function statusFromErrorCode(code: string): InteractionStatus | null {
  if (code === 'interaction_expired') return 'expired'
  if (code === 'interaction_cancelled') return 'cancelled'
  if (code === 'interaction_already_submitted') return 'submitted'
  return null
}

function submitErrorText(code: string): string {
  switch (code) {
    case 'interaction_expired': return '本次交互已过期，请重新打开后填写。'
    case 'interaction_cancelled': return '本次交互已取消，请重新打开后填写。'
    case 'interaction_already_submitted': return '本次交互已提交，无需重复提交。'
    case 'interaction_not_found': return '交互记录不存在或已失效。'
    default: return '提交失败，请稍后重试。'
  }
}

function cancelErrorText(code: string): string {
  switch (code) {
    case 'interaction_expired': return '本次交互已过期，请重新打开后填写。'
    case 'interaction_cancelled': return '本次交互已取消，请重新打开后填写。'
    case 'interaction_already_submitted': return '本次交互已提交，无法取消。'
    default: return '取消失败，请稍后重试。'
  }
}

function applyFresh(fresh: InteractionPublic): void {
  mergeInteractions([fresh])
  const current = activeInteraction.value
  if (current && current.id === fresh.id) {
    // `data` is immutable for one interaction (set at creation); never re-inject
    // it into a live iframe on status refreshes or the user's edits would reset.
    activeInteraction.value = { ...current, ...fresh }
  }
}

async function showInteraction(record: InteractionPublic): Promise<void> {
  handled.add(record.id)
  dismissed.delete(record.id)
  mergeInteractions([record])
  const page = await loadPage(record.pageId, record.agentKey || props.agentKey)
  activeInteraction.value = record
  activeData.value = record.data && typeof record.data === 'object' ? JSON.parse(JSON.stringify(record.data)) : {}
  activePage.value = page || (activePage.value?.id === record.pageId ? activePage.value : null)
  notice.value = ''
  show.value = true
}

/** Open a known record (refresh from the server first so status/data are authoritative). */
async function openInteraction(target: InteractionPublic, refresh = true): Promise<void> {
  handled.add(target.id)
  let fresh = target
  if (refresh) {
    try {
      fresh = await getInteraction(target.id, { authToken: props.authToken })
    } catch (error) {
      if (error instanceof InteractionHttpError && error.status === 404) {
        notice.value = '交互记录不存在或已失效。'
        return
      }
      // Network hiccup: fall back to the record we already have.
    }
  }
  await showInteraction(fresh)
}

async function openById(id: string): Promise<void> {
  handled.add(id)
  for (let attempt = 0; attempt < 3; attempt += 1) {
    try {
      const fresh = await getInteraction(id, { authToken: props.authToken })
      await showInteraction(fresh)
      return
    } catch (error) {
      if (error instanceof InteractionHttpError && error.status === 404 && attempt < 2) {
        await delay(350)
        continue
      }
      notice.value = error instanceof InteractionHttpError && error.status === 404
        ? '交互记录不存在或已失效。'
        : '无法加载交互记录，请稍后重试。'
      return
    }
  }
}

async function syncActive(): Promise<InteractionPublic | null> {
  const current = activeInteraction.value
  if (!current) return null
  try {
    const fresh = await getInteraction(current.id, { authToken: props.authToken })
    applyFresh(fresh)
    return fresh
  } catch {
    return null
  }
}

async function refreshPending(options: { autoOpen?: boolean } = {}): Promise<void> {
  const sid = props.sessionId
  if (!sid) return
  try {
    const items = await listInteractions({ sessionId: sid, status: 'pending', authToken: props.authToken })
    if (props.sessionId !== sid) return
    mergeInteractions(items)
    if (options.autoOpen) {
      const candidates = items
        .filter((item) => item && !dismissed.has(item.id)
          && !(show.value && activeInteraction.value?.id === item.id))
        .sort((a, b) => createdMs(b) - createdMs(a))
      for (const candidate of candidates) {
        // Pages configured `display: "inline"` render in the message stream; never
        // pop the drawer for them (the manual toolbar entry still opens it on demand).
        if (await isInlinePage(candidate.pageId)) continue
        await openInteraction(candidate)
        break
      }
    }
  } catch {
    // Keep the UI usable; manual open still asks the server for pending records.
  }
}

async function probeExpiry(id: string): Promise<void> {
  try {
    const fresh = await getInteraction(id, { authToken: props.authToken })
    mergeInteractions([fresh])
    const current = activeInteraction.value
    if (current && current.id === fresh.id) {
      applyFresh(fresh)
      if (fresh.status !== 'pending') {
        expiryProbe.delete(id)
        if (!notice.value) notice.value = ''
      }
    } else if (fresh.status !== 'pending') {
      expiryProbe.delete(id)
    }
  } catch { /* server remains the authority; try again later */ }
}

function tick(): void {
  now.value = Date.now()
  const current = activeInteraction.value
  if (!current || current.status !== 'pending') return
  const end = toMillis(current.expiresAt)
  if (end === null || Date.now() < end) return
  const last = expiryProbe.get(current.id) || 0
  if (Date.now() - last < 4000) return
  expiryProbe.set(current.id, Date.now())
  void probeExpiry(current.id)
}

/* ------------------------------------------------------------------ */
/* Manual toolbar button                                               */
/* ------------------------------------------------------------------ */

async function openLegacyPage(pageId: string, data: Record<string, any>, run?: MovoUiRun | null): Promise<void> {
  activeInteraction.value = null
  const page = await loadPage(pageId)
  if (!page) { notice.value = '交互页不可用。'; return }
  activePage.value = page
  activeData.value = data && typeof data === 'object' ? data : {}
  legacyRun.value = normalizeUiRun(run)
  notice.value = ''
  show.value = true
}

async function openManual(pageId: string): Promise<void> {
  if (busy.value) return
  busy.value = true
  notice.value = ''
  try {
    let target: InteractionPublic | null = null
    if (props.sessionId) {
      const sid = props.sessionId
      try {
        const items = await listInteractions({ sessionId: sid, status: 'pending', pageId, authToken: props.authToken })
        if (props.sessionId !== sid) return
        // Locally cached pending records on this page that the server no longer lists are stale.
        for (const known of Object.values(interactionMap)) {
          if (known.pageId === pageId && known.status === 'pending' && !items.some((item) => item.id === known.id)) {
            void getInteraction(known.id, { authToken: props.authToken }).then(applyFresh).catch(() => undefined)
          }
        }
        mergeInteractions(items)
        target = pickLatestPending(items, pageId)
      } catch {
        target = pendingForPage(pageId)
      }
    } else {
      target = pendingForPage(pageId)
    }

    if (target) {
      await openInteraction(target)
      return
    }
    if (!props.sessionId) {
      // Brand-new conversation with no session yet: keep the legacy local drawer usable.
      await openLegacyPage(pageId, activeData.value || {})
      return
    }
    const created = await createInteraction({
      sessionId: props.sessionId,
      pageId,
      agentKey: props.agentKey || undefined,
    }, { authToken: props.authToken })
    await openInteraction(created, false)
  } catch (error) {
    notice.value = error instanceof InteractionHttpError && error.code === 'interaction_not_found'
      ? '交互页不存在或已失效。'
      : '无法打开交互页，请稍后重试。'
  } finally {
    busy.value = false
  }
}

/* ------------------------------------------------------------------ */
/* Submit / cancel / reopen                                            */
/* ------------------------------------------------------------------ */

function emitLegacySubmit(payload: { pageId: string; action: string; values: Record<string, any>; labels?: Record<string, string>; optionKeys?: string[] }): void {
  // Legacy v1 messages without a server interaction: the old local text contract.
  // The JSON is the machine contract the agent reads; pageTitle/labels make it
  // human-friendly when the UI turns this message into a submission card.
  const text = `[交互页提交] ${JSON.stringify({
    pageId: payload.pageId,
    action: payload.action,
    pageTitle: activePage.value?.title || '',
    labels: payload.labels || {},
    optionKeys: payload.optionKeys || [],
    values: payload.values,
  })}`
  emit('send-interaction', text)
}

async function onSubmit(payload: { pageId: string; action: string; values: Record<string, any>; labels?: Record<string, string>; optionKeys?: string[] }): Promise<void> {
  const current = activeInteraction.value
  if (!current) {
    if (busy.value) return
    show.value = false
    emitLegacySubmit(payload)
    return
  }
  if (busy.value) return
  busy.value = true
  notice.value = ''
  try {
    const response = await submitInteraction(current.id, {
      action: payload.action,
      values: payload.values,
      labels: payload.labels,
      optionKeys: payload.optionKeys,
    }, { authToken: props.authToken })
    mergeInteractions([response.interaction])
    activeInteraction.value = response.interaction
    show.value = false
    const text = response.continuation && typeof response.continuation.text === 'string'
      ? response.continuation.text
      : ''
    if (text) emit('send-interaction', text)
  } catch (error) {
    if (error instanceof InteractionHttpError) {
      await syncActive()
      const fallback = statusFromErrorCode(error.code)
      if (fallback && activeInteraction.value && activeInteraction.value.id === current.id && activeInteraction.value.status === 'pending') {
        applyFresh({ ...activeInteraction.value, status: fallback })
      }
      notice.value = submitErrorText(error.code)
    } else {
      notice.value = '提交失败，请稍后重试。'
      await syncActive()
    }
  } finally {
    busy.value = false
  }
}

/** File uploads happen in the drawer's bridge; surface its failure in the drawer status bar too. */
function onUploadError(message: string): void {
  notice.value = message
}

async function onCancel(): Promise<void> {
  const current = activeInteraction.value
  if (!current || busy.value) return
  busy.value = true
  notice.value = ''
  try {
    const updated = await cancelInteraction(current.id, { authToken: props.authToken })
    mergeInteractions([updated])
    applyFresh(updated)
  } catch (error) {
    if (error instanceof InteractionHttpError) {
      await syncActive()
      const fallback = statusFromErrorCode(error.code)
      if (fallback && activeInteraction.value && activeInteraction.value.id === current.id && activeInteraction.value.status === 'pending') {
        applyFresh({ ...activeInteraction.value, status: fallback })
      }
      notice.value = cancelErrorText(error.code)
    } else {
      notice.value = '取消失败，请稍后重试。'
    }
  } finally {
    busy.value = false
  }
}

async function onReopen(): Promise<void> {
  const current = activeInteraction.value
  const pageId = current?.pageId || activePage.value?.id
  if (!pageId || busy.value) return
  busy.value = true
  notice.value = ''
  try {
    if (!props.sessionId) {
      await openLegacyPage(pageId, activeData.value || {})
      return
    }
    const created = await createInteraction({
      sessionId: props.sessionId,
      pageId,
      agentKey: props.agentKey || undefined,
    }, { authToken: props.authToken })
    await openInteraction(created, false)
  } catch (error) {
    notice.value = error instanceof InteractionHttpError && error.code === 'interaction_not_found'
      ? '交互页不存在或已失效。'
      : '无法重新打开交互页，请稍后重试。'
  } finally {
    busy.value = false
  }
}

/* ------------------------------------------------------------------ */
/* Live v2 open_form directives + history                              */
/* ------------------------------------------------------------------ */

const openFormDirectives = computed<OpenFormDirective[]>(() => {
  const out: OpenFormDirective[] = []
  for (const msg of props.messages || []) {
    if (!msg || msg.role !== 'assistant') continue
    let store: ReturnType<typeof ensureMessageExecutionV3>
    try {
      store = ensureMessageExecutionV3(msg)
    } catch { continue }
    const state = store.state
    for (const id of state.order) {
      const item = state.items[id]
      if (!item || item.kind !== 'tool' || item.status !== 'completed') continue
      const directive = readUiDirective(item.payload, item)
      if (!directive) continue
      if (directive.type !== 'open_form') { noteUnknownUiDirective(directive); continue }
      const interactionId = directive.interactionId ? String(directive.interactionId) : undefined
      if (!interactionId && !directive.pageId) continue
      out.push({
        key: `${msg._id || msg.message_id || ''}:${item.id}`,
        pageId: directive.pageId ? String(directive.pageId) : '',
        interactionId,
        data: directive.data && typeof directive.data === 'object' ? directive.data : {},
        run: normalizeUiRun(directive.run),
      })
    }
  }
  return out
})

/** T-0099: step metadata (`ui.run`) of the live open_form directives, keyed by interaction id. */
const runByInteraction = computed<Map<string, MovoUiRun>>(() => {
  const out = new Map<string, MovoUiRun>()
  for (const item of openFormDirectives.value) {
    if (item.interactionId && item.run) out.set(item.interactionId, item.run)
  }
  return out
})

/** Run metadata shown as a step badge in the drawer; null → no badge (legacy cards unchanged). */
const activeRun = computed<MovoUiRun | null>(() => {
  const current = activeInteraction.value
  if (current) return runByInteraction.value.get(current.id) || null
  return legacyRun.value
})

watch(openFormDirectives, (list) => {
  if (!seenInitial) {
    if ((props.messages || []).length === 0) return
    for (const item of list) handled.add(item.interactionId || item.key)
    seenInitial = true
    return
  }
  for (const item of list) {
    const marker = item.interactionId || item.key
    if (handled.has(marker)) continue
    handled.add(marker)
    if (item.interactionId) {
      // v2 open_form: inline-configured pages are rendered by InteractionInlineCard;
      // drawer-configured pages keep auto-opening the drawer.
      const id = item.interactionId
      const directivePageId = item.pageId
      void (async () => {
        try {
          if (directivePageId ? await isInlinePage(directivePageId) : false) return
          const fresh = await getInteraction(id, { authToken: props.authToken })
          mergeInteractions([fresh])
          if (await isInlinePage(fresh.pageId)) return
          await showInteraction(fresh)
        } catch { /* the inline card / manual open will surface the server state */ }
      })()
    } else if (item.pageId) {
      void openLegacyPage(item.pageId, item.data, item.run)
    }
  }
}, { immediate: true })

watch(() => [props.sessionId, props.agentKey, props.authToken] as const, ([sessionId]) => {
  const changed = previousSessionId !== sessionId
  if (changed && previousSessionId && sessionId) {
    // Switching between two existing conversations: the newly loaded messages may
    // already carry historic open_form directives. Treat them as history (the
    // "initial batch" branch above consumes them) instead of live requests to pop
    // the drawer. Only server-side pending interactions get restored.
    handled.clear()
    seenInitial = false
    dismissed.clear()
    pageCache.clear()
    clearInteractions()
    activeInteraction.value = null
    activePage.value = null
    activeData.value = {}
    legacyRun.value = null
    show.value = false
    notice.value = ''
    jobArtifacts.value = []
    artifactDocs.value = []
    imageBlocks.value = []
  }
  previousSessionId = sessionId
  void refreshPages()
  void refreshPending({ autoOpen: true })
  void refreshArtifacts()
  void refreshArtifactDocs()
  void refreshImageBlocks()
}, { immediate: true })

/* ------------------------------------------------------------------ */
/* Standard 文件与成果: uploads, generated images, artifacts, jobs, docs */
/* ------------------------------------------------------------------ */

const artifactEntries = computed<ConversationArtifactEntry[]>(() => {
  const out: ConversationArtifactEntry[] = []
  ;(props.messages || []).forEach((msg, index) => {
    if (!msg || msg.role !== 'assistant') return
    let store: ReturnType<typeof ensureMessageExecutionV3>
    try { store = ensureMessageExecutionV3(msg) } catch { return }
    const state = store.state
    let list: ArtifactItem[] = []
    try {
      list = withoutCodeChangeArtifacts(visibleAnswerArtifacts(state.artifacts || [], state.runStatus), msg._codeChanges)
    } catch { list = [] }
    for (const artifact of list) out.push({ artifact, message: msg, index })
  })
  return out
})

/** Files the user uploaded in this conversation (images + documents). */
const uploadEntries = computed<ConversationUploadEntry[]>(() => {
  const out: ConversationUploadEntry[] = []
  ;(props.messages || []).forEach((msg, index) => {
    if (!msg || msg.role !== 'user') return
    const ts = Date.parse(String(msg.created_at || '')) || 0
    const documents = Array.isArray(msg.documents) ? msg.documents : []
    documents.forEach((doc: any, i: number) => {
      if (!doc || typeof doc !== 'object') return
      const id = String(doc.id || doc.object_path || doc.url || doc.filename || `upload-doc-${index}-${i}`)
      const artifact: ArtifactItem = {
        id,
        ts,
        kind: String(doc.type || 'file'),
        url: doc.url,
        signed_url: doc.signed_url,
        object_path: doc.object_path,
        filename: doc.filename,
        title: doc.title || doc.filename,
        content_type: doc.content_type,
        size: doc.size,
        bundle: doc.bundle,
      }
      out.push({
        key: `doc:${index}:${id}`,
        artifact,
        message: msg,
        index,
        isImage: false,
        src: '',
        name: String(doc.title || doc.filename || doc.filename || '上传文档'),
      })
    })
    const images = Array.isArray(msg.images) ? msg.images : []
    images.forEach((img: any, i: number) => {
      if (!img || typeof img !== 'object') return
      const src = String(img.signed_url || img.url || '')
      const id = String(img.object_path || img.url || img.filename || `upload-image-${index}-${i}`)
      const artifact: ArtifactItem = {
        id,
        ts,
        kind: 'image',
        url: img.url,
        signed_url: img.signed_url,
        object_path: img.object_path,
        filename: img.filename,
        title: img.filename || img.title,
        content_type: img.content_type,
        size: img.size,
      }
      out.push({
        key: `img:${index}:${id}`,
        artifact,
        message: msg,
        index,
        isImage: true,
        src,
        name: String(img.filename || img.title || '上传图片'),
      })
    })
  })
  return out
})

/** Poster / image-design outputs: image blocks hold the generated pictures. */
const generatedImages = computed<ConversationImageEntry[]>(() => {
  const out: ConversationImageEntry[] = []
  for (const block of imageBlocks.value) {
    if (!block || block.type !== 'image') continue
    const state = String(block.state || '')
    if (state === 'failed' || state === 'error' || state === 'cancelled' || state === 'expired') continue
    const payload: Record<string, any> = block.payload || {}
    const rawList: any[] = Array.isArray(payload.images) && payload.images.length
      ? payload.images
      : payload.src ? [{ src: payload.src, alt: payload.alt, caption: payload.caption }] : []
    const baseTitle = String(payload.alt || (block.meta && block.meta.title) || '生成图片')
    rawList.forEach((item: any, i: number) => {
      const src = typeof item === 'string' ? item : String((item && (item.src || item.url)) || '')
      if (!src) return
      const alt = (item && typeof item === 'object' && item.alt) || baseTitle
      out.push({
        key: `${block.id}:${i}`,
        src,
        title: String(alt),
        subtitle: String((block.meta && block.meta.title) || ''),
        blockId: block.id,
      })
    })
  }
  return out
})

async function refreshImageBlocks(): Promise<void> {
  const sid = props.sessionId
  if (!sid) { imageBlocks.value = []; return }
  const seq = ++imageBlockSeq
  try {
    const blocks = await listMovoBlocks(sid, props.authToken)
    if (seq !== imageBlockSeq || props.sessionId !== sid) return
    imageBlocks.value = blocks.filter((item) => item && item.type === 'image')
  } catch {
    // Keep whatever was loaded before; the drawer retries while open.
  }
}

/** Refresh when an image block directive first appears in any message. */
const imageBlockSignature = computed(() => {
  const parts: string[] = []
  try {
    for (const msg of props.messages || []) {
      if (!msg || msg.role !== 'assistant') continue
      let store: ReturnType<typeof ensureMessageExecutionV3>
      try { store = ensureMessageExecutionV3(msg) } catch { continue }
      const state = store.state
      for (const id of state.order || []) {
        const item = state.items?.[id]
        if (!item || item.kind !== 'tool' || item.status !== 'completed') continue
        let directive: any = null
        try { directive = readUiDirective(item.payload, item) } catch { directive = null }
        const extras: any[] = item.payload && typeof item.payload === 'object' && Array.isArray((item.payload as any).uiBlocks)
          ? (item.payload as any).uiBlocks
          : []
        for (const candidate of [directive, ...extras]) {
          if (!candidate || typeof candidate !== 'object' || candidate.type !== 'block') continue
          if (String(candidate.blockType || '') !== 'image') continue
          parts.push(`${String(candidate.blockId || '')}:${String(candidate.state || '')}`)
        }
      }
    }
  } catch {
    // signature is only a refresh trigger; never break the host
  }
  return parts.join('|')
})

watch(imageBlockSignature, () => { void refreshImageBlocks() })

function onUploadOpen(entry: ConversationUploadEntry): void {
  if (!entry) return
  if (entry.isImage && entry.src) {
    emit('image-preview', entry.src, entry.name)
    return
  }
  emit('artifact-open', entry.artifact, entry.message, entry.index)
}

async function refreshArtifacts(): Promise<void> {
  const sid = props.sessionId
  if (!sid) { jobArtifacts.value = []; artifactsLoading.value = false; return }
  artifactsLoading.value = true
  try {
    const items = await listJobArtifacts(sid, { authToken: props.authToken })
    if (props.sessionId !== sid) return
    jobArtifacts.value = items.filter((item) => item && item.url)
  } catch {
    // Keep whatever was listed before; the drawer retries while open.
  } finally {
    if (props.sessionId === sid) artifactsLoading.value = false
  }
}

async function refreshArtifactDocs(): Promise<void> {
  const sid = props.sessionId
  if (!sid) { artifactDocs.value = []; return }
  const seq = ++docsSeq
  try {
    const items = await listArtifacts(sid, { authToken: props.authToken })
    if (seq !== docsSeq || props.sessionId !== sid) return
    artifactDocs.value = Array.isArray(items) ? items : []
  } catch {
    // Keep whatever was listed before; the drawer retries while open.
  }
}

// A new/updated artifact directive (new message or AI revision) changes the
// server-side document list; refresh it so the 产出物 badge and drawer stay in sync.
const artifactDocSignature = computed(() => {
  try {
    return collectArtifactDirectives(props.messages || []).map((item) => `${item.artifactId}:${item.version}`).join('|')
  } catch { return '' }
})
watch(artifactDocSignature, () => { void refreshArtifactDocs() })

function stopArtifactsPoll(): void {
  if (artifactsPoll !== undefined) {
    window.clearInterval(artifactsPoll)
    artifactsPoll = undefined
  }
}

watch(artifactsOpen, (open) => {
  stopArtifactsPoll()
  if (!open) return
  void refreshArtifacts()
  void refreshArtifactDocs()
  void refreshImageBlocks()
  artifactsPoll = window.setInterval(() => {
    if (artifactsOpen.value) {
      void refreshArtifacts()
      void refreshArtifactDocs()
      void refreshImageBlocks()
    }
  }, 2500)
})

watch(jobResultRevision, () => { void refreshArtifacts() })

watch(show, (value, previous) => {
  if (!value && previous) {
    const current = activeInteraction.value
    if (current) dismissed.add(current.id)
  }
})

const toolCount = computed(() =>
  artifactEntries.value.length + jobArtifacts.value.length + artifactDocs.value.length
  + uploadEntries.value.length + generatedImages.value.length,
)

onMounted(() => {
  clockTimer = window.setInterval(tick, 1000)
})

onUnmounted(() => {
  if (clockTimer !== undefined) window.clearInterval(clockTimer)
  clockTimer = undefined
  stopArtifactsPoll()
})
</script>

<template>
  <div class="movo-interaction-bar" data-movo-interaction-bar>
    <template v-if="pages.length">
      <span class="movo-interaction-bar__label">交互页</span>
      <button
        v-for="page in pages"
        :key="page.id"
        type="button"
        class="movo-interaction-bar__btn"
        :title="page.description || page.title"
        :data-interaction-open="page.id"
        :data-interaction-pending="pendingForPage(page.id) ? pendingForPage(page.id)!.id : undefined"
        @click="openManual(page.id)"
      >
        <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
          <path d="M14 2v6h6M8 13h8M8 17h5" />
        </svg>
        <span>{{ page.title }}</span>
        <span v-if="pendingForPage(page.id)" class="movo-interaction-bar__pending">待确认</span>
      </button>
      <span class="movo-interaction-bar__sep" aria-hidden="true"></span>
    </template>
    <button
      type="button"
      class="movo-interaction-bar__btn movo-interaction-bar__btn--tool"
      title="查看本对话的文件与成果（含你上传的文件和对话生成的图片、文档）"
      data-conversation-tool="artifacts"
      @click="artifactsOpen = true"
    >
      <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <path d="M21 8v13H3V8" /><path d="M1 3h22v5H1z" /><path d="M10 12h4" />
      </svg>
      <span>文件与成果</span>
      <span v-if="toolCount" class="movo-interaction-bar__count">{{ toolCount }}</span>
    </button>
    <button
      type="button"
      class="movo-interaction-bar__btn movo-interaction-bar__btn--tool"
      title="打开对话历史"
      data-conversation-tool="history"
      @click="historyOpen = true"
    >
      <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <path d="M3 12a9 9 0 1 0 3-6.7L3 8" /><path d="M3 3v5h5" /><path d="M12 7v5l3 2" />
      </svg>
      <span>对话历史</span>
    </button>
    <!-- Standard block drawer trigger anchor (Teleported by ChatBlocks/ConfigDrawer): stays at the top-right alongside the conversation tools. -->
    <div id="movo-block-drawer-anchor" class="movo-block-drawer-anchor" data-block-drawer-anchor></div>
  </div>
  <InteractionDrawer
    v-model:show="show"
    :page="activePage"
    :data="activeData"
    :interaction-id="activeInteraction?.id || null"
    :status="activeInteraction?.status || null"
    :expires-at="activeInteraction?.expiresAt || null"
    :remaining-ms="remainingMs"
    :submitting="busy"
    :error="notice"
    :auth-token="props.authToken || null"
    :run="activeRun"
    @submit="onSubmit"
    @cancel="onCancel"
    @reopen="onReopen"
    @upload-error="onUploadError"
  />
  <ConversationArtifactsDrawer
    v-model:show="artifactsOpen"
    :entries="artifactEntries"
    :jobs="jobArtifacts"
    :docs="artifactDocs"
    :uploads="uploadEntries"
    :images="generatedImages"
    :session-id="props.sessionId"
    :loading="artifactsLoading"
    @artifact-open="entry => emit('artifact-open', entry.artifact, entry.message, entry.index)"
    @artifact-download="artifact => emit('artifact-download', artifact)"
    @image-preview="(src, alt) => emit('image-preview', src, alt)"
    @upload-open="onUploadOpen"
  />
  <ConversationHistoryDrawer
    v-model:show="historyOpen"
    :messages="props.messages"
    :session-id="props.sessionId"
    :user-id="props.userId"
    :main-id="props.mainId"
    :auth-token="props.authToken"
    @select-session="id => emit('select-session', id)"
    @jump-turn="index => emit('jump-turn', index)"
    @new-chat="() => { historyOpen = false; emit('new-chat') }"
  />
</template>

<style scoped>
.movo-interaction-bar {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  flex-wrap: wrap;
  width: 100%;
  max-width: 56rem;
  margin: 0 auto;
  padding: 10px 16px 0;
}
.movo-interaction-bar__label { font-size: 11px; letter-spacing: .08em; color: var(--m-muted, #94a3b8); text-transform: uppercase; }
.movo-interaction-bar__sep { width: 1px; height: 16px; background: var(--m-border, #e2e8f0); margin: 0 2px; }
.movo-interaction-bar__btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: 1px solid var(--m-border-strong, rgba(148, 163, 184, .4));
  border-radius: 999px;
  background: var(--m-bg, #fff);
  color: var(--m-text, #334155);
  padding: 5px 12px;
  font-size: 12.5px;
  line-height: 1.4;
  cursor: pointer;
  transition: border-color .15s, background .15s, color .15s, box-shadow .15s;
}
.movo-interaction-bar__btn--tool { color: var(--m-text, #475569); }
.movo-interaction-bar__btn:hover {
  border-color: var(--m-primary-border, #93c5fd);
  background: var(--m-primary-soft, #f8fbff);
  color: var(--m-primary-hover, #1d4ed8);
  box-shadow: 0 1px 4px rgba(37, 99, 235, .12);
}
.movo-interaction-bar__count {
  display: inline-grid;
  place-items: center;
  min-width: 17px;
  height: 17px;
  padding: 0 4px;
  border-radius: 999px;
  background: var(--m-primary-soft, #eff6ff);
  color: var(--m-primary, #2563eb);
  font-size: 10.5px;
  font-weight: 700;
  line-height: 1;
}
.movo-interaction-bar__pending {
  display: inline-grid;
  place-items: center;
  padding: 0 6px;
  height: 17px;
  border-radius: 999px;
  background: var(--m-warning-soft, #fef3c7);
  color: var(--m-warning, #92400e);
  font-size: 10.5px;
  font-weight: 700;
  line-height: 1;
}
</style>
