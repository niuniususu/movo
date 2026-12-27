<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import ChatWindow from '../components/ChatWindow.vue'
import type { PendingRuntimeDocument, useChatRuntimeStore } from '../composables/useChatRuntimeStore'
import type { ChatMessageAuthor } from '../api/sessions'
import type { KnowledgeReference } from '../api/knowledgeReferences'
import { errorMessage, type EmbedToolAuth } from './embedProtocol'
import { refreshAgentTheme } from './agentTheme'

/**
 * Embed-mode chat surface. It renders the existing ChatWindow (message
 * parsing, streaming, cancel, artifact preview, composer) against the app's
 * shared chat runtime and adds only the embed-specific request extras:
 * agentKey and the in-memory host toolAuth.
 */
const props = defineProps<{
  runtime: ReturnType<typeof useChatRuntimeStore>
  authToken: string
  userId: string
  mainId: string
  viewerAuthor: ChatMessageAuthor | null
  locale: 'zh' | 'en'
  timezone: string
  agentKey: string
  toolAuth: EmbedToolAuth | null
  conversationId: string
  initRevision: number
}>()

const emit = defineEmits<{
  (e: 'session', conversationId: string): void
  (e: 'error', message: string): void
}>()

type ChatSendPayload = {
  text: string
  images: File[]
  documents: PendingRuntimeDocument[]
  knowledgeQaEnabled: boolean
  knowledgeReferences?: KnowledgeReference[]
  selectedSkillId?: string
  modelId?: string
  onReasoningSession?: (id: string) => void
  reasoningLevel?: string
  onRejected?: () => void
}

const pane = computed(() => props.runtime.activeChatPane.value)
const messages = computed(() => pane.value?.messages || [])
const sessionId = computed(() => pane.value?.sessionId || undefined)
// ChatWindow is keyed by the runtime pane key (same as AppChatPanes): a brand-new
// local pane gets a new key, so the whole window (messages, composer, drawers)
// remounts cleanly and no stale per-session state survives.
const paneKey = computed(() => pane.value?.key || 'local')

// A local bump forces a remount even if a runtime implementation reuses a key.
const remountNonce = ref(0)
const chatWindowKey = computed(() => `${paneKey.value}#${remountNonce.value}`)

// A running turn (owned or foreign) must not be abandoned by switching panes.
const newSessionBlocked = computed(() => {
  const current = pane.value
  return Boolean(current && (current.running || current.stopping || current.foreignRun))
})

function handleNewSession(): void {
  if (newSessionBlocked.value) return
  remountNonce.value += 1
  props.runtime.startLocalSession()
}

async function openConversation(): Promise<void> {
  const requested = props.conversationId.trim()
  try {
    if (requested) {
      if (props.runtime.currentSessionId.value !== requested) {
        await props.runtime.selectSession(requested, props.userId, props.mainId, props.authToken, true)
      }
    } else if (!props.runtime.activeChatKey.value) {
      props.runtime.startLocalSession()
    }
  } catch (error) {
    emit('error', errorMessage(error, 'Failed to open conversation'))
  }
}

watch(
  () => [props.conversationId, props.initRevision] as const,
  () => { void openConversation() },
  { immediate: true },
)

watch(sessionId, (id) => {
  if (id) emit('session', id)
}, { immediate: true })

// The agent theme lookup needs the end-user session token. EmbedChat only
// mounts once logged in, so this also covers "login happened after the embed
// page loaded": re-resolve the bound agent's themeId now that auth is ready.
watch(() => props.authToken, (token) => {
  if (token) void refreshAgentTheme()
}, { immediate: true })

function handleSend(payload: ChatSendPayload): void {
  const key = props.runtime.activeChatKey.value
  if (!key) return
  const agentKey = props.agentKey.trim()
  void props.runtime.sendMessage(key, {
    ...payload,
    authToken: props.authToken,
    userId: props.userId,
    mainId: props.mainId,
    viewerAuthor: props.viewerAuthor,
    locale: props.locale,
    timezone: props.timezone,
    ...(agentKey ? { agentKey } : {}),
    ...(props.toolAuth ? { toolAuth: props.toolAuth } : {}),
  }).catch((error: unknown) => {
    emit('error', errorMessage(error, 'Failed to send message'))
  })
}

function handleStop(): void {
  const key = props.runtime.activeChatKey.value
  if (key) void props.runtime.stopGeneration(key)
}

function handleRefresh(): void {
  const id = pane.value?.sessionId
  if (!id) return
  void props.runtime.refreshSession(id, props.userId, props.mainId, props.authToken)
    .catch((error: unknown) => emit('error', errorMessage(error, 'Failed to refresh conversation')))
}

function handleSelectSession(id: string): void {
  if (!id || id === sessionId.value) return
  void props.runtime.selectSession(id, props.userId, props.mainId, props.authToken, true)
    .catch((error: unknown) => emit('error', errorMessage(error, 'Failed to open conversation')))
}
</script>

<template>
  <div class="embed-chat flex h-full min-h-0 w-full flex-col overflow-hidden bg-white">
    <!-- Embed has no sidebar, so the new-conversation entry lives in its own
         compact bar above ChatWindow. It must stay outside the window's
         InteractionDrawerHost / #movo-block-drawer-anchor row. -->
    <div class="embed-chat__bar flex h-11 shrink-0 items-center justify-between gap-3 border-b border-gray-200 bg-white px-4">
      <span class="embed-chat__bar-title min-w-0 truncate text-sm font-medium text-gray-500">{{ locale === 'en' ? 'Chat' : '对话' }}</span>
      <span class="embed-chat__new-wrap inline-flex shrink-0" :title="newSessionBlocked ? '当前回复生成中，请稍候' : undefined">
        <button
          type="button"
          data-embed-new-session
          aria-label="新建会话"
          :disabled="newSessionBlocked"
          :title="newSessionBlocked ? '当前回复生成中，请稍候' : undefined"
          class="embed-chat__new inline-flex h-8 shrink-0 items-center gap-1 rounded-full border border-gray-200 bg-white px-3 text-sm font-medium text-gray-700 transition-colors hover:border-blue-300 hover:bg-blue-50 hover:text-blue-700 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-blue-500 disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:border-gray-200 disabled:hover:bg-white disabled:hover:text-gray-700"
          @click="handleNewSession"
        >＋ 新建会话</button>
      </span>
    </div>
    <div class="embed-chat__body relative min-h-0 flex-1">
      <ChatWindow
        :key="chatWindowKey"
        :initial-messages="messages"
        :session-id="sessionId"
        :user-id="userId"
        :main-id="mainId"
        :auth-token="authToken"
        :agent-key="agentKey"
        :active="true"
        :running="Boolean(pane?.running)"
        :stopping="Boolean(pane?.stopping)"
        :busy-notice="pane?.busyNotice ?? null"
        :quota-notice="pane?.quotaNotice ?? null"
        :refreshing-session="Boolean(pane?.refreshingSession)"
        :inline-preview="true"
        @send="handleSend"
        @stop="handleStop"
        @refresh-session="handleRefresh"
        @select-session="handleSelectSession"
      />
    </div>
  </div>
</template>
