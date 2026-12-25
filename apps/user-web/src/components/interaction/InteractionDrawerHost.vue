<script setup lang="ts">
/**
 * Hosts the conversation-level tools of one chat pane:
 *
 *  - agent-bound interaction pages: fetched from the conversation's business
 *    agent, auto-opened when an assistant tool returns `__movo_ui.open_form`,
 *    and always reachable again from the persistent toolbar;
 *  - the standard `产出物` drawer (all deliverables of this conversation) and
 *    `对话历史` drawer (past sessions of this user + this conversation's turn
 *    outline) — platform features, not tied to any business agent.
 */
import { computed, ref, watch } from 'vue'
import { getInteractionPage, listInteractionPages, type InteractionPage, type InteractionPageMeta } from '../../api/interactionPages'
import { ensureMessageExecutionV3 } from '../../features/execution-v3/stores/messageExecution'
import { visibleAnswerArtifacts } from '../../features/execution-v3/domain/artifactVisibility'
import { withoutCodeChangeArtifacts } from '../chat/codeChangeArtifacts'
import type { ArtifactItem } from '../../features/execution-v3/domain/delivery'
import InteractionDrawer from './InteractionDrawer.vue'
import ConversationArtifactsDrawer, { type ConversationArtifactEntry } from './ConversationArtifactsDrawer.vue'
import ConversationHistoryDrawer from './ConversationHistoryDrawer.vue'
import { readUiDirective } from './movoUi'
import { jobResults, type JobArtifact } from './jobResults'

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
}>()

interface OpenFormDirective { key: string; pageId: string; data: Record<string, any> }

const pages = ref<InteractionPageMeta[]>([])
const activePage = ref<InteractionPage | null>(null)
const activeData = ref<Record<string, any>>({})
const show = ref(false)
const artifactsOpen = ref(false)
const historyOpen = ref(false)
const pageCache = new Map<string, InteractionPage>()
const lastDataByPage: Record<string, any> = {}
const handled = new Set<string>()
let seenInitial = false

async function refreshPages(): Promise<void> {
  if (!props.sessionId && !props.agentKey) { pages.value = []; return }
  try {
    const result = await listInteractionPages({ sessionId: props.sessionId, agentKey: props.agentKey, authToken: props.authToken })
    pages.value = result.pages
  } catch {
    pages.value = []
  }
}

let previousSessionId: string | undefined = props.sessionId
watch(() => [props.sessionId, props.agentKey, props.authToken] as const, ([sessionId]) => {
  // Switching between two existing conversations: the newly loaded messages
  // may already carry historic open_form directives. Treat them as history
  // (the "initial batch" branch below consumes them) instead of live requests
  // to pop the drawer. undefined -> id is a brand-new conversation and keeps
  // the live auto-open flow intact. (ChatWindow also keys this host by
  // sessionId, which remounts it on a switch.)
  if (previousSessionId && sessionId && sessionId !== previousSessionId) {
    handled.clear()
    seenInitial = false
  }
  previousSessionId = sessionId
  pageCache.clear()
  void refreshPages()
}, { immediate: true })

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
      const directive = readUiDirective(item.payload)
      if (!directive || directive.type !== 'open_form' || !directive.pageId) continue
      out.push({
        key: `${msg._id || msg.message_id || ''}:${item.id}`,
        pageId: String(directive.pageId),
        data: directive.data && typeof directive.data === 'object' ? directive.data : {},
      })
    }
  }
  return out
})

async function loadPage(pageId: string): Promise<InteractionPage | null> {
  const cached = pageCache.get(pageId)
  if (cached) return cached
  const page = await getInteractionPage(pageId, { sessionId: props.sessionId, agentKey: props.agentKey || undefined, authToken: props.authToken })
  if (page) pageCache.set(pageId, page)
  return page
}

async function openPage(pageId: string, data: Record<string, any>): Promise<void> {
  const page = await loadPage(pageId)
  if (!page) return
  lastDataByPage[pageId] = data
  activePage.value = page
  activeData.value = data
  show.value = true
}

function openManual(pageId: string): void {
  void openPage(pageId, lastDataByPage[pageId] || {})
}

watch(openFormDirectives, (list) => {
  if (!seenInitial) {
    if ((props.messages || []).length === 0) return
    for (const item of list) handled.add(item.key)
    seenInitial = true
    return
  }
  for (const item of list) {
    if (handled.has(item.key)) continue
    handled.add(item.key)
    void openPage(item.pageId, item.data)
  }
}, { immediate: true })

function onSubmit(payload: { pageId: string; action: string; values: Record<string, any>; labels?: Record<string, string>; optionKeys?: string[] }): void {
  show.value = false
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

/* ---------- standard 对话产出物: artifacts + finished job images ---------- */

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

const jobIds = computed<string[]>(() => {
  const ids: string[] = []
  const seen = new Set<string>()
  for (const msg of props.messages || []) {
    if (!msg || msg.role !== 'assistant') continue
    let store: ReturnType<typeof ensureMessageExecutionV3>
    try { store = ensureMessageExecutionV3(msg) } catch { continue }
    const state = store.state
    for (const id of state.order) {
      const item = state.items[id]
      if (!item || item.kind !== 'tool' || item.status !== 'completed') continue
      const directive = readUiDirective(item.payload)
      if (!directive || directive.type !== 'job' || !directive.jobId) continue
      const jobId = String(directive.jobId)
      if (seen.has(jobId)) continue
      seen.add(jobId)
      ids.push(jobId)
    }
  }
  return ids
})

const doneJobs = computed<JobArtifact[]>(() => {
  const out: JobArtifact[] = []
  for (const id of jobIds.value) {
    const result = jobResults[id]
    if (result) out.push(result)
  }
  return out
})
const toolCount = computed(() => artifactEntries.value.length + doneJobs.value.length)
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
        @click="openManual(page.id)"
      >
        <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
          <path d="M14 2v6h6M8 13h8M8 17h5" />
        </svg>
        <span>{{ page.title }}</span>
      </button>
      <span class="movo-interaction-bar__sep" aria-hidden="true"></span>
    </template>
    <button
      type="button"
      class="movo-interaction-bar__btn movo-interaction-bar__btn--tool"
      title="查看本对话的产出物"
      data-conversation-tool="artifacts"
      @click="artifactsOpen = true"
    >
      <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <path d="M21 8v13H3V8" /><path d="M1 3h22v5H1z" /><path d="M10 12h4" />
      </svg>
      <span>产出物</span>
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
  </div>
  <InteractionDrawer
    v-model:show="show"
    :page="activePage"
    :data="activeData"
    @submit="onSubmit"
  />
  <ConversationArtifactsDrawer
    v-model:show="artifactsOpen"
    :entries="artifactEntries"
    :jobs="doneJobs"
    @artifact-open="entry => emit('artifact-open', entry.artifact, entry.message, entry.index)"
    @artifact-download="artifact => emit('artifact-download', artifact)"
    @image-preview="(src, alt) => emit('image-preview', src, alt)"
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
.movo-interaction-bar__label { font-size: 11px; letter-spacing: .08em; color: #94a3b8; text-transform: uppercase; }
.movo-interaction-bar__sep { width: 1px; height: 16px; background: #e2e8f0; margin: 0 2px; }
.movo-interaction-bar__btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: 1px solid rgba(148, 163, 184, .4);
  border-radius: 999px;
  background: #fff;
  color: #334155;
  padding: 5px 12px;
  font-size: 12.5px;
  line-height: 1.4;
  cursor: pointer;
  transition: border-color .15s, background .15s, color .15s, box-shadow .15s;
}
.movo-interaction-bar__btn--tool { color: #475569; }
.movo-interaction-bar__btn:hover {
  border-color: #93c5fd;
  background: #f8fbff;
  color: #1d4ed8;
  box-shadow: 0 1px 4px rgba(37, 99, 235, .12);
}
.movo-interaction-bar__count {
  display: inline-grid;
  place-items: center;
  min-width: 17px;
  height: 17px;
  padding: 0 4px;
  border-radius: 999px;
  background: #eff6ff;
  color: #2563eb;
  font-size: 10.5px;
  font-weight: 700;
  line-height: 1;
}
</style>
