<script setup lang="ts">
import { computed, provide } from 'vue'
import { imageEditingKey, imageEditingContext } from './imageEditingContext'
import ExecutionViewV3 from '../../features/execution-v3/components/ExecutionViewV3.vue'
import ArtifactList from '../execution/ArtifactList.vue'
import AssistantMarkdown from './AssistantMarkdown.vue'
import AssistantMessageActions from './AssistantMessageActions.vue'
import A2uiBlock from '../a2ui/A2uiBlock.vue'
import { extractA2uiPayloads } from '../a2ui/extract'
import JobCards from '../interaction/JobCards.vue'
import ChatBlocks from '../blocks/ChatBlocks.vue'
import InteractionInlineCard from '../interaction/InteractionInlineCard.vue'
import { normalizeUiRun, readUiDirective, isCustomComponentDirective } from '../interaction/movoUi'
import type { MovoUiRun } from '../interaction/movoUi'
import CustomComponentCard from '../component/CustomComponentCard.vue'
import ArtifactCard from '../artifact/ArtifactCard.vue'
import { readArtifactDirective } from '../artifact/artifactStore'
import CodeTaskChangeCard from '../code/CodeTaskChangeCard.vue'
import { streamingAnswer } from '../../features/execution-v3/domain/streamingAnswer'
import { ensureMessageExecutionV3 } from '../../features/execution-v3/stores/messageExecution'
import { visibleAnswerArtifacts } from '../../features/execution-v3/domain/artifactVisibility'
import { withoutCodeChangeArtifacts } from './codeChangeArtifacts'
import { artifactReferences } from './artifactReferences'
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
  (e: 'download-artifact-path', path: string): void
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
}>()

const store = computed(() => ensureMessageExecutionV3(props.message))
const answer = computed(() => streamingAnswer(store.value.state, props.message.content, props.live))
// Surfaces produced by successful `a2ui` tool calls of this assistant turn.
const a2uiPayloads = computed(() => extractA2uiPayloads(store.value.state))
// Editable HTML artifact cards (T-0096): `payload.ui.type === 'artifact'` directives
// on completed tool items of this message. The card itself reads the latest
// version/author/summary from the reactive artifact registry.
const artifactCards = computed(() => {
  const state = store.value.state
  const out: Array<{ key: string; artifactId: string; title: string; version: number; author: string; kind: string; summary: string; run: MovoUiRun | null }> = []
  const seen = new Map<string, number>()
  for (const id of state.order || []) {
    const item = state.items?.[id]
    if (!item || item.kind !== 'tool' || item.status !== 'completed') continue
    const directive = readArtifactDirective(item.payload, item)
    if (!directive) continue
    // T-0099: run metadata rides on the directive that created the artifact.
    const run = normalizeUiRun(readUiDirective(item.payload, item)?.run)
    const index = seen.get(directive.artifactId)
    if (index !== undefined) {
      // Same artifact reported more than once in one turn: keep the highest version.
      if (directive.version >= out[index].version) out[index] = { ...directive, key: out[index].key, run: run || out[index].run }
      continue
    }
    seen.set(directive.artifactId, out.length)
    out.push({ key: `${item.id}:${directive.artifactId}`, ...directive, run })
  }
  return out
})
const intlLocale = computed(() => (props.locale === 'en' ? 'en-US' : 'zh-CN'))
// In-conversation interaction pages (T-0097): v2 `open_form` directives carrying a
// server interaction id. `InteractionInlineCard` itself decides whether the page is
// configured `display: "inline"`; drawer pages render nothing here and keep their
// existing drawer behaviour.
const inlineForms = computed(() => {
  const state = store.value.state
  const out: Array<{ key: string; interactionId: string; pageId?: string; run: MovoUiRun | null }> = []
  const seen = new Set<string>()
  for (const id of state.order || []) {
    const item = state.items?.[id]
    if (!item || item.kind !== 'tool' || item.status !== 'completed') continue
    const directive = readUiDirective(item.payload, item)
    if (!directive || directive.type !== 'open_form') continue
    const interactionId = directive.interactionId ? String(directive.interactionId) : ''
    if (!interactionId || seen.has(interactionId)) continue
    seen.add(interactionId)
    out.push({
      key: `${item.id}:${interactionId}`,
      interactionId,
      pageId: directive.pageId ? String(directive.pageId) : undefined,
      run: normalizeUiRun(directive.run),
    })
  }
  return out
})
// Custom HTML components (T-0099 §2.3, t12): completed tool directives whose
// `payload.ui.type` starts with `custom.` and carries a `componentId`.
// `custom.*` without componentId stays unknown and is ignored.
const customComponents = computed(() => {
  const state = store.value.state
  const out: Array<{ key: string; componentId: string; title: string; dataRef?: string; data?: any; run: MovoUiRun | null }> = []
  const seen = new Set<string>()
  for (const id of state.order || []) {
    const item = state.items?.[id]
    if (!item || item.kind !== 'tool' || item.status !== 'completed') continue
    const directive = readUiDirective(item.payload, item)
    if (!directive || !isCustomComponentDirective(directive)) continue
    const componentId = String(directive.componentId).trim()
    const dataRef = typeof directive.dataRef === 'string' && directive.dataRef ? directive.dataRef : undefined
    const dedupeKey = `${componentId}:${dataRef || item.id}`
    if (seen.has(dedupeKey)) continue
    seen.add(dedupeKey)
    out.push({
      key: `${item.id}:${componentId}`,
      componentId,
      title: directive.title ? String(directive.title) : '',
      dataRef,
      data: !dataRef && directive.data !== undefined ? directive.data : undefined,
      run: normalizeUiRun(directive.run),
    })
  }
  return out
})
provide(imageEditingKey, computed(() => imageEditingContext(props.sessionId, props.message)))
const artifactPaths = computed(() => {
  const state = store.value.state
  const artifacts = withoutCodeChangeArtifacts(visibleAnswerArtifacts(state.artifacts, state.runStatus), props.message._codeChanges)
  return artifactReferences(artifacts)
})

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
  <A2uiBlock
    v-if="a2uiPayloads.length"
    :payloads="a2uiPayloads"
    :locale="intlLocale"
    @action="prompt => emit('a2ui-action', prompt)"
  />
  <JobCards :store="store" :auth-token="authToken" :session-id="sessionId" />
  <!-- MOVO business blocks (protocol v1): fetched by blockId, polled while non-terminal. -->
  <ChatBlocks
    :store="store"
    :auth-token="authToken"
    :session-id="sessionId"
    @prompt="text => emit('interaction-continuation', text)"
    @open-artifact="p => emit('artifact-doc-open', p.artifactId)"
  />
  <AssistantMarkdown
    v-if="answer.text"
    class="assistant-content"
    :content="answer.text"
    :streaming="live"
    :artifact-paths="artifactPaths"
    :file-references="Boolean(codeSession)"
    @download-artifact="emit('download-artifact-path', $event)"
    @open-file="emit('open-file', $event)"
    @image-preview="emit('image-preview', $event)"
    @open-citation="emit('open-citation', $event)"
  />
  <div v-if="artifactCards.length" class="movo-artifact-cards" data-movo-artifact-cards>
    <ArtifactCard
      v-for="card in artifactCards"
      :key="card.key"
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
  </div>
  <div v-if="inlineForms.length" class="movo-inline-forms" data-movo-inline-forms>
    <InteractionInlineCard
      v-for="form in inlineForms"
      :key="form.key"
      :interaction-id="form.interactionId"
      :page-id="form.pageId"
      :auth-token="authToken"
      :session-id="sessionId"
      :run="form.run"
      @send-continuation="text => emit('interaction-continuation', text)"
    />
  </div>
  <!-- T-0099 custom HTML components: opaque iframe + component bridge; actions are sent as [组件操作] user messages through the existing chat send path (ChatWindow's @a2ui-action handler). -->
  <div v-if="customComponents.length" class="movo-custom-components" data-movo-custom-components>
    <CustomComponentCard
      v-for="card in customComponents"
      :key="card.key"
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
    v-if="message._codeChanges"
    class="mt-3"
    :session-id="message._codeChanges.session_id"
    :changes="message._codeChanges"
    :locale="locale === 'en' ? 'en' : 'zh'"
    @review="(changes, path) => emit('review-code-changes', changes, path)"
    @undone="emit('changes-undone', $event)"
  />
  <div class="mt-3">
    <ArtifactList
      :store="store"
      :content="message.content"
      :code-changes="message._codeChanges"
      @open="emit('artifact-open', $event)"
      @edit="emit('artifact-edit', $event)"
      @export="emit('artifact-export', $event)"
      @preview="emit('artifact-preview', $event)"
      @download="emit('artifact-download', $event)"
    />
    <button
      v-if="evidenceVisible"
      type="button"
      class="mt-2 inline-flex min-h-11 items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 text-sm font-medium text-slate-700 shadow-sm transition hover:border-blue-200 hover:bg-blue-50 hover:text-blue-700 focus:outline-none focus:ring-2 focus:ring-blue-500"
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
