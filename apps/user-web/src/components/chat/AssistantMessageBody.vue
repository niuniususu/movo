<script setup lang="ts">
import { computed, provide, watch } from 'vue'
import { imageEditingKey, imageEditingContext } from './imageEditingContext'
import ExecutionViewV3 from '../../features/execution-v3/components/ExecutionViewV3.vue'
import ArtifactList from '../execution/ArtifactList.vue'
import AssistantMarkdown from './AssistantMarkdown.vue'
import AssistantMessageActions from './AssistantMessageActions.vue'
import A2uiSurface from '../a2ui/A2uiSurface.vue'
import JobCards from '../interaction/JobCards.vue'
import ChatBlocks from '../blocks/ChatBlocks.vue'
import InteractionInlineCard from '../interaction/InteractionInlineCard.vue'
import CustomComponentCard from '../component/CustomComponentCard.vue'
import ArtifactCard from '../artifact/ArtifactCard.vue'
import CodeTaskChangeCard from '../code/CodeTaskChangeCard.vue'
import { streamingAnswer } from '../../features/execution-v3/domain/streamingAnswer'
import { ensureMessageExecutionV3 } from '../../features/execution-v3/stores/messageExecution'
import { visibleAnswerArtifacts } from '../../features/execution-v3/domain/artifactVisibility'
import { withoutCodeChangeArtifacts } from './codeChangeArtifacts'
import { collectMessageCards } from '../../blocks/collect'
import type { A2uiCardRef, ArtifactCardRef, ComponentCardRef, InteractionCardRef } from '../../blocks/collect'
import { artifactReferences } from './artifactReferences'
import { artifactImageSources } from '../../features/execution-v3/domain/inlineImageArtifacts'
import { requestConversationBlocksRefresh } from '../../blocks/refreshBus'
import type { ArtifactItem } from '../../features/execution-v3/domain/delivery'
import type { DshCodeSession, DshTaskChangeSet } from '../../platform/types'
import type { Locale } from '../../locales/messages'
import type { ChatMessage } from './chatMessage'
import type { QuotaNotice } from '../../composables/useQuotaNotice'

const props = defineProps<{
  message: ChatMessage
  sessionId?: string
  authToken?: string
  live: boolean
  connectionLostAt?: number
  codeSession?: DshCodeSession | null
  locale: Locale
  quotaNotice?: QuotaNotice
  evidenceVisible: boolean
  evidenceLabel: string
}>()
const emit = defineEmits<{
  (e: 'resolve-permission', requestId: string, decision: 'allow' | 'deny' | 'always_allow'): void
  (e: 'open-artifact-path', path: string): void
  (e: 'open-file', path: string): void
  (e: 'image-preview', payload: { src: string; alt: string }): void
  (e: 'review-code-changes', changes: DshTaskChangeSet, path?: string): void
  (e: 'changes-undone', changes: DshTaskChangeSet): void
  (e: 'artifact-open', artifact: ArtifactItem): void
  (e: 'artifact-edit', artifact: ArtifactItem): void
  (e: 'artifact-export', artifact: ArtifactItem): void
  (e: 'artifact-preview', artifact: ArtifactItem): void
  (e: 'artifact-download', artifact: ArtifactItem): void
  (e: 'open-evidence'): void
  (e: 'open-citation', reference: string): void
  (e: 'a2ui-action', prompt: string): void
  (e: 'artifact-doc-open', artifactId: string): void
  (e: 'interaction-continuation', text: string): void
  (e: 'image-preview', payload: { src: string; alt: string }): void
}>()

const store = computed(() => ensureMessageExecutionV3(props.message))
const answer = computed(() => streamingAnswer(store.value.state, props.message.content, props.live))
// ONE ordered card stream: standard blocks, A2UI surfaces, custom HTML
// components, inline interaction pages and legacy artifact cards all come from
// the same collector (single scan of state.order, same completion/dedupe rules).
const cards = computed(() => collectMessageCards(store.value.state))
const a2uiCards = computed(() => cards.value.filter((card): card is A2uiCardRef => card.source === 'a2ui'))
const artifactCards = computed(() => cards.value.filter((card): card is ArtifactCardRef => card.source === 'artifact'))
const inlineForms = computed(() => cards.value.filter((card): card is InteractionCardRef => card.source === 'interaction'))
const customComponents = computed(() => cards.value.filter((card): card is ComponentCardRef => card.source === 'component'))
const visibleArtifacts = computed(() => {
  const state = store.value.state
  return withoutCodeChangeArtifacts(visibleAnswerArtifacts(state.artifacts, state.runStatus), props.message._codeChanges)
})
/** Files already represented by the unified output list must not also render a legacy ArtifactCard. */
const listedArtifactIds = computed(() => new Set(visibleArtifacts.value.flatMap(item => [item.artifactId, item.id].filter(Boolean) as string[])))
// While the answer text is still streaming, settled cards (A2UI surfaces, HTML
// components, artifacts, inline forms, job cards) wait for the text to finish.
// ChatBlocks keeps rendering only running process cards during that time.
const heldA2uiCards = computed(() => (props.live ? [] : a2uiCards.value))
const heldArtifactCards = computed(() => (props.live ? [] : artifactCards.value.filter(card => !listedArtifactIds.value.has(card.artifactId))))
const heldInlineForms = computed(() => (props.live ? [] : inlineForms.value))
const heldCustomComponents = computed(() => (props.live ? [] : customComponents.value))
/** blockId -> card position, so ChatBlocks can interleave with the other renderers. */
const blockOrder = computed(() => {
  const out: Record<string, number> = {}
  for (const card of cards.value) if (card.source === 'block') out[card.blockId] = card.order
  return out
})
const intlLocale = computed(() => (props.locale === 'en' ? 'en-US' : 'zh-CN'))
provide(imageEditingKey, computed(() => imageEditingContext(props.sessionId, props.message)))
const artifactPaths = computed(() => artifactReferences(visibleArtifacts.value))
/** artifact://<id> / unique filename -> concrete image URL for inline Markdown images. */
const artifactImages = computed(() => artifactImageSources(visibleArtifacts.value))

// A finished turn may have edited configuration blocks of EARLIER messages
// (a chat edit resets them to pending with new values, linked blocks update
// too). Ask every block host of the conversation to re-fetch once so the old
// cards, drawers and submission receipts follow without a page reload. This
// lives on the always-mounted message body, not only on ChatBlocks, so the
// refresh still fires when the finishing message produced no card at all.
let wasLive = false
watch(
  () => props.live,
  (live) => {
    if (wasLive && !live) requestConversationBlocksRefresh(props.sessionId)
    wasLive = Boolean(live)
  },
  { immediate: true },
)

</script>

<template>
  <div class="mb-4">
    <ExecutionViewV3
      :store="store"
      :live="live"
      :answer-visible="Boolean(answer.text)"
      :provisional-id="answer.provisionalId"
      :connection-lost-at="connectionLostAt"
      :quota-notice="quotaNotice"
      @resolve-permission="(requestId, decision) => emit('resolve-permission', requestId, decision)"
    />
  </div>
  <!-- The assistant's answer text always comes first; every card (blocks,
       job cards, artifacts, inline forms …) follows it so "下方卡片" matches
       what the user actually sees. -->
  <AssistantMarkdown
    v-if="answer.text"
    class="assistant-content"
    :content="answer.text"
    :streaming="live"
    :artifact-paths="artifactPaths"
    :artifact-images="artifactImages"
    :file-references="Boolean(codeSession)"
    @open-artifact="emit('open-artifact-path', $event)"
    @open-file="emit('open-file', $event)"
    @image-preview="emit('image-preview', $event)"
    @open-citation="emit('open-citation', $event)"
  />
  <JobCards v-if="!live" :store="store" :auth-token="authToken" :session-id="sessionId" />
  <!-- Mount the block host while the message is live even when no completed-tool
       card exists yet: long-running tools (image generation, roadbook) write a
       running block directly to the store before their directive exists, and the
       host's live-block poll is the only way that progress card can appear. -->
  <div v-if="cards.length || live" class="movo-card-stream" data-movo-card-stream>
    <!-- Standard blocks (MOVO protocol v1): fetched by blockId, polled while non-terminal.
         With item-order the host lays its children out as flex items with the message position. -->
    <ChatBlocks
      :store="store"
      :auth-token="authToken"
      :session-id="sessionId"
      :message-id="message.message_id"
      :live="live"
      :item-order="blockOrder"
      @prompt="text => emit('interaction-continuation', text)"
      @open-artifact="p => emit('artifact-doc-open', p.artifactId)"
      @image-preview="payload => emit('image-preview', payload)"
    />
    <A2uiSurface
      v-for="card in heldA2uiCards"
      :key="card.key"
      :style="{ order: card.order }"
      :payload="card.payload"
      :locale="intlLocale"
      @action="prompt => emit('a2ui-action', prompt)"
    />
    <ArtifactCard
      v-for="card in heldArtifactCards"
      :key="card.key"
      :style="{ order: card.order }"
      :artifact-id="card.artifactId"
      :title="card.title"
      :version="card.version"
      :author="card.author"
      :kind="card.kind"
      :summary="card.summary"
      :run="card.run"
      :auth-token="authToken"
      @open="id => emit('artifact-doc-open', id)"
    />
    <InteractionInlineCard
      v-for="card in heldInlineForms"
      :key="card.key"
      :style="{ order: card.order }"
      :interaction-id="card.interactionId"
      :page-id="card.pageId"
      :auth-token="authToken"
      :session-id="sessionId"
      :run="card.run"
      @send-continuation="text => emit('interaction-continuation', text)"
    />
    <!-- Custom HTML components: opaque iframe + component bridge; the platform
         shell owns frame/header/state, the iframe only renders the body. -->
    <CustomComponentCard
      v-for="card in heldCustomComponents"
      :key="card.key"
      :style="{ order: card.order }"
      :component-id="card.componentId"
      :title="card.title"
      :data-ref="card.dataRef"
      :data="card.data"
      :run="card.run"
      :session-id="sessionId"
      :auth-token="authToken"
      @action="text => emit('a2ui-action', text)"
    />
  </div>
  <CodeTaskChangeCard
    v-if="!live && message._codeChanges"
    class="mt-3"
    :session-id="message._codeChanges.session_id"
    :changes="message._codeChanges"
    :locale="locale === 'en' ? 'en' : 'zh'"
    @review="(changes, path) => emit('review-code-changes', changes, path)"
    @undone="emit('changes-undone', $event)"
  />
  <div v-if="!live" class="mt-3">
    <ArtifactList
      :store="store"
      :content="message.content"
      :code-changes="message._codeChanges"
      :artifact-images="artifactImages"
      @open="emit('artifact-open', $event)"
      @edit="emit('artifact-edit', $event)"
      @export="emit('artifact-export', $event)"
      @preview="emit('artifact-preview', $event)"
    @download="emit('artifact-download', $event)"
    />
    <button
      v-if="evidenceVisible"
      type="button"
      class="movo-evidence-btn"
      @click="emit('open-evidence')"
    >
      <svg viewBox="0 0 24 24" class="h-4 w-4" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
        <path d="M8 6h13" />
        <path d="M8 12h13" />
        <path d="M8 18h13" />
        <path d="M3 6h.01" />
        <path d="M3 12h.01" />
        <path d="M3 18h.01" />
      </svg>
      <span>{{ evidenceLabel }}</span>
    </button>
  </div>
  <AssistantMessageActions :message="message" :locale="locale" :live="live" />
</template>
<style scoped>
/* The unified card stream. ChatBlocks switches its own list to display:contents
 * (movo-blocks--ordered) so every card — block, A2UI, component, form, artifact —
 * is a flex item ordered by its position in the assistant message. */
.movo-card-stream {
  display: flex;
  flex-direction: column;
  align-items: stretch;
  min-width: 0;
}
/* Legacy "查看依据" entry: tokenised so it follows the light / dark card tokens. */
.movo-evidence-btn {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-height: 44px;
  margin-top: 8px;
  padding: 0 12px;
  border: 1px solid var(--m-border, #e2e8f0);
  border-radius: 8px;
  background: var(--m-bg, #fff);
  color: var(--m-text, #334155);
  font-size: 14px;
  font-weight: 500;
  box-shadow: 0 1px 2px rgba(15, 23, 42, .05);
  cursor: pointer;
  transition: border-color .15s, background-color .15s, color .15s;
}
.movo-evidence-btn:hover {
  border-color: var(--m-primary-border, #bfdbfe);
  background: var(--m-primary-soft, #eff6ff);
  color: var(--m-primary-hover, #1d4ed8);
}
.movo-evidence-btn:focus-visible { outline: 2px solid var(--m-primary, #2563eb); outline-offset: 2px; }
</style>
