<script setup lang="ts">
import KnowledgeReferenceChips from './knowledge/KnowledgeReferenceChips.vue'
import type { KnowledgeReference } from '../../api/knowledgeReferences'
import AnsweredQuestionMessage from './AnsweredQuestionMessage.vue'
import UserMessageActions from './UserMessageActions.vue'
import UserMessageAuthor from './UserMessageAuthor.vue'
import { computed } from 'vue'
import CollapsibleUserText from './CollapsibleUserText.vue'
import InteractionSubmission from '../interaction/InteractionSubmission.vue'
import { parseInteractionSubmission } from '../interaction/interactionSubmission'
import BlockSubmissionMessage from '../blocks/BlockSubmissionMessage.vue'
import { parseBlockSubmission } from '../../blocks/blockSubmission'
import { isRetiredBlockId } from '../../blocks/retiredBlocks'
import ComponentActionMessage from './structured/ComponentActionMessage.vue'
import ArtifactCommentsMessage from './structured/ArtifactCommentsMessage.vue'
import A2uiActionMessage from './structured/A2uiActionMessage.vue'
import { parseStructuredMessage } from './structured/parse'
import { containsRawHtmlDocument } from './structured/parse'
import OmittedDocumentMessage from './OmittedDocumentMessage.vue'
import type { QuestionAnswerEntry } from './questionAnswerHistory'
import type { DocumentInfo } from './types'
import { getDisplayDocuments } from './documentArtifacts'
import { legacyDocumentMarkers } from '../../locales/legacyDocumentMarkers'
import AttachmentParseCard from '../attachments/AttachmentParseCard.vue'
import { formatAppTime } from '../../composables/appTimezone'
import { t, type Locale } from '../../composables/i18n'
import { resolveArtifactPresentation } from '../../registries'

type UserMessage = {
  knowledge_references?: KnowledgeReference[]
  content: string
  question_answer?: QuestionAnswerEntry
  trigger_source?: string
  images?: Array<{ signed_url?: string; url?: string; filename?: string }>
  documents?: DocumentInfo[]
  created_at?: string
}
const props = defineProps<{
  message: UserMessage
  shared: boolean
  own: boolean
  displayName: string | null
  avatarUrl: string | null
  authorLabel: string
  locale: Locale
  sessionId?: string
  /** Optional bearer token for the attachment parse-status lookups; defaults to the host `localStorage.auth_token`. */
  authToken?: string | null
  /** Optional business-agent key for the `[组件操作]` page-metadata lookup. */
  agentKey?: string
}>()
const emit = defineEmits<{
  (e: 'image-preview', src: string, alt: string): void
  (e: 'document-preview', document: DocumentInfo): void
  (e: 'schedule', payload: { prompt: string; sessionId?: string }): void
}>()
// A drawer form submission is a machine-shaped contract (`[交互页提交] {json}`)
// that the agent must receive verbatim; render it as a readable card instead
// of a blue chat bubble full of raw JSON.
const submission = computed(() => (props.message.question_answer ? null : parseInteractionSubmission(props.message.content)))
// Standard-block submissions (`[块提交] {json}` appended to the follow-up prompt)
// are also a machine contract the agent must receive verbatim. Render them as a
// readable receipt card; the original text stays in `message.content`.
// Submissions of a retired card family (pre-trip mock booking) keep their
// readable prefix as a plain bubble instead of a receipt card.
const parsedBlockSubmission = computed(() => {
  if (props.message.question_answer || submission.value) return null
  return parseBlockSubmission(props.message.content)
})
const blockSubmission = computed(() => {
  const parsed = parsedBlockSubmission.value
  return parsed && !isRetiredBlockId(parsed.blockId) ? parsed : null
})
const retiredSubmission = computed(() => {
  const parsed = parsedBlockSubmission.value
  return parsed && isRetiredBlockId(parsed.blockId) ? parsed : null
})
// Display-only cards for the other machine-shaped user messages. The text
// itself is untouched, so the agent still receives / history still stores the
// original `[组件操作] {json}` / `[路书批注] {json}` / `[A2UI action] …` contract.
// Precedence: question_answer > [交互页提交] > [块提交] > [组件操作] > [路书批注] > [A2UI action] > omitted HTML document > plain text.
// Malformed [路书批注] payloads degrade to a readable receipt (degraded: true);
// other malformed payloads return null here and keep the original blue bubble.
const structured = computed(() => {
  if (props.message.question_answer || submission.value || blockSubmission.value || retiredSubmission.value) return null
  return parseStructuredMessage(props.message.content)
})
const componentAction = computed(() => (structured.value?.kind === 'component-action' ? structured.value.payload : null))
const artifactComments = computed(() => (structured.value?.kind === 'artifact-comments' ? structured.value.payload : null))
const a2uiAction = computed(() => (structured.value?.kind === 'a2ui-action' ? structured.value.payload : null))
// Last line of defence: a message that is a raw HTML document (and matched no
// structured protocol above) must never be rendered as HTML source text in
// the blue bubble. The original content still goes to the agent verbatim.
const omittedDocumentLength = computed(() => {
  if (props.message.question_answer || submission.value || blockSubmission.value || retiredSubmission.value || structured.value) return 0
  const raw = String(props.message.content || '')
  return containsRawHtmlDocument(raw) ? raw.length : 0
})
function getDocPresentation(doc: DocumentInfo) {
  return resolveArtifactPresentation({ ...doc, kind: doc.type })
}
function normalizeUserContent(content: string): string {
  const text = String(content || '')
  let cutIndex = -1
  for (const marker of legacyDocumentMarkers) {
    const index = text.indexOf(marker)
    if (index >= 0 && (cutIndex < 0 || index < cutIndex)) cutIndex = index
  }
  return cutIndex < 0 ? text : text.slice(0, cutIndex).trimEnd()
}
</script>

<template>
  <UserMessageAuthor
    v-if="shared"
    class="mb-1 px-1"
    :class="own ? 'justify-end' : ''"
    :display-name="displayName"
    :avatar-url="avatarUrl"
  />
  <div v-else-if="authorLabel" class="mb-1 px-1 text-xs font-medium text-slate-500">{{ authorLabel }}</div>
  <InteractionSubmission v-if="submission" :payload="submission" />
  <BlockSubmissionMessage
    v-else-if="blockSubmission"
    :content="message.content"
    :auth-token="authToken"
  />
  <div v-else-if="retiredSubmission" class="rounded-2xl rounded-br-sm bg-blue-50 p-4 shadow-sm">
    <CollapsibleUserText :text="retiredSubmission.prefix || '已提交选择'" :locale="locale" />
  </div>
  <ComponentActionMessage
    v-else-if="componentAction"
    :payload="componentAction"
    :session-id="sessionId"
    :auth-token="authToken"
    :agent-key="agentKey"
  />
  <ArtifactCommentsMessage v-else-if="artifactComments" :payload="artifactComments" />
  <A2uiActionMessage v-else-if="a2uiAction" :payload="a2uiAction" />
  <OmittedDocumentMessage v-else-if="omittedDocumentLength" :length="omittedDocumentLength" />
  <div v-else class="rounded-2xl rounded-br-sm bg-blue-50 p-4 shadow-sm">
    <div v-if="message.trigger_source === 'scheduled'" class="mb-2 inline-flex items-center gap-1.5 rounded-full bg-blue-100 px-2 py-1 text-xs font-medium text-blue-700">
      <svg viewBox="0 0 24 24" class="h-3.5 w-3.5" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>
      {{ t('scheduled.autoSent') }}
    </div>
    <AnsweredQuestionMessage v-if="message.question_answer" :entry="message.question_answer" />
    <CollapsibleUserText v-else :text="normalizeUserContent(message.content)" :locale="locale" />
    <KnowledgeReferenceChips :items="message.knowledge_references || []" />
    <div v-if="message.images?.length" class="mt-3 flex flex-wrap gap-2">
    <img
      v-for="(img, imgIdx) in message.images"
      :key="imgIdx"
      :src="img.signed_url || img.url"
      :alt="img.filename || 'uploaded-image'"
      class="h-24 w-auto max-w-[220px] cursor-zoom-in rounded-lg border border-gray-200 object-cover"
      loading="lazy"
      @click="emit('image-preview', img.signed_url || img.url, img.filename || 'uploaded-image')"
    />
    </div>
    <!-- T-0099 t10: attachment parse cards. One card per displayed document: name, size, parse
         status badge (解析中… / 已解析 · N 页 · N 字 / 解析失败：原因 / 暂不支持), collapsible
         plain-text preview of the parsed markdown and a link to the original file. Clicking the
         name still emits `document-preview` (opens the existing preview drawer). -->
    <div v-if="message.documents?.length" class="mt-3 space-y-2" data-user-documents data-attachment-parse-list>
      <AttachmentParseCard
        v-for="(doc, docIdx) in getDisplayDocuments(message.documents)"
        :key="doc.object_path || doc.id || doc.url || docIdx"
        :document="doc"
        :icon="getDocPresentation(doc).icon"
        :auth-token="authToken"
        :data-attachment-index="docIdx"
        @preview="emit('document-preview', $event)"
      />
    </div>
  </div>
  <UserMessageActions
    v-if="String(message.content || '').trim()"
    class="pointer-events-none absolute right-2 top-full z-10 max-w-full -translate-y-1 opacity-0 transition-opacity duration-150 group-hover/user-message:pointer-events-auto group-hover/user-message:opacity-100 group-focus-within/user-message:pointer-events-auto group-focus-within/user-message:opacity-100"
    :text="message.content"
    :time="formatAppTime(message.created_at, '')"
    @schedule="emit('schedule', { prompt: message.content, sessionId })"
  />
</template>
