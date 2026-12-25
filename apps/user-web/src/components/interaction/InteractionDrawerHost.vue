<script setup lang="ts">
/**
 * Hosts the agent-bound interaction pages of one conversation.
 *
 *  - Fetches the page catalog of the conversation's business agent.
 *  - Watches assistant turns for `__movo_ui.type === 'open_form'` tool
 *    results and opens the right-hand drawer automatically with the injected
 *    data.
 *  - Keeps a persistent "交互页" toolbar above the thread so the user can
 *    reopen the page at any time (even after closing/submitting the drawer).
 *  - Turns a drawer submission into one ordinary user message
 *    (`[交互页提交] {...}`), so the agent continues in the same turn thread.
 */
import { computed, ref, watch } from 'vue'
import { getInteractionPage, listInteractionPages, type InteractionPage, type InteractionPageMeta } from '../../api/interactionPages'
import { ensureMessageExecutionV3 } from '../../features/execution-v3/stores/messageExecution'
import InteractionDrawer from './InteractionDrawer.vue'
import { readUiDirective } from './movoUi'

const props = defineProps<{
  messages: any[]
  sessionId?: string
  agentKey?: string
  authToken?: string
}>()

const emit = defineEmits<{
  (e: 'send-interaction', text: string): void
}>()

interface OpenFormDirective { key: string; pageId: string; data: Record<string, any> }

const pages = ref<InteractionPageMeta[]>([])
const activePage = ref<InteractionPage | null>(null)
const activeData = ref<Record<string, any>>({})
const show = ref(false)
const pageCache = new Map<string, InteractionPage>()
const lastDataByPage: Record<string, any> = {}
const handled = new Set<string>()
let seenInitial = false

async function refreshPages(): Promise<void> {
  if (!props.sessionId && !props.agentKey) { pages.value = []; return }
  const result = await listInteractionPages({ sessionId: props.sessionId, agentKey: props.agentKey, authToken: props.authToken })
  pages.value = result.pages
}

watch(() => [props.sessionId, props.agentKey, props.authToken] as const, () => {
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

function onSubmit(payload: { pageId: string; action: string; values: Record<string, any> }): void {
  show.value = false
  const text = `[交互页提交] ${JSON.stringify({ pageId: payload.pageId, action: payload.action, values: payload.values })}`
  emit('send-interaction', text)
}
</script>

<template>
  <div v-if="pages.length" class="movo-interaction-bar" data-movo-interaction-bar>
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
  </div>
  <InteractionDrawer
    v-model:show="show"
    :page="activePage"
    :data="activeData"
    @submit="onSubmit"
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
.movo-interaction-bar__btn:hover {
  border-color: #93c5fd;
  background: #f8fbff;
  color: #1d4ed8;
  box-shadow: 0 1px 4px rgba(37, 99, 235, .12);
}
</style>
