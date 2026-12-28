<script setup lang="ts">
/**
 * Hosts the ArtifactDrawer for one chat pane (T-0096).
 *
 * Watches every assistant message's completed tool items for
 * `payload.ui.type === 'artifact'` directives:
 *  - keeps the reactive metadata registry (latest version / author / summary)
 *    up to date so in-conversation cards always show the newest version;
 *  - passes the highest directive version of the open artifact down as
 *    `incoming-version` so the drawer can reload when the AI publishes a new
 *    version (or warn instead of overwriting while the user is editing);
 *  - opens the drawer on `requestOpenArtifact()` (card click or 产出物 drawer).
 */
import { computed, ref, watch } from 'vue'
import ArtifactDrawer from './ArtifactDrawer.vue'
import { listArtifacts } from '../../api/artifactDocs'
import {
  artifactOpenRequest,
  collectArtifactDirectives,
  latestDirectiveVersions,
  noteArtifactMeta,
  setArtifactRuntime,
} from './artifactStore'

const props = defineProps<{
  messages: any[]
  sessionId?: string
  authToken?: string
  /** Whether this pane is currently visible; used as a fallback for legacy unscoped requests. */
  active?: boolean
}>()

const emit = defineEmits<{
  (e: 'send-continuation', text: string): void
}>()

const show = ref(false)
const activeId = ref<string | null>(null)

watch(() => [props.sessionId, props.authToken] as const, ([sessionId, authToken]) => {
  setArtifactRuntime({ sessionId: sessionId || undefined, authToken: authToken || undefined })
  show.value = false
  activeId.value = null
}, { immediate: true })

watch(artifactOpenRequest, (request) => {
  if (!request || !request.artifactId) return
  // Several panes stay mounted at once. A request only belongs to the pane
  // whose conversation asked for it; opening it in every host stacked one
  // ArtifactDrawer per pane and closing them required one click per layer.
  if (request.sessionId) {
    if (String(props.sessionId || '') !== request.sessionId) return
  }
  if (props.active === false) return
  activeId.value = request.artifactId
  show.value = true
})

// A pane that is switched away must not leave its teleported drawer above the
// newly active conversation.
watch(() => props.active, (active) => {
  if (active === false && show.value) {
    show.value = false
    activeId.value = null
  }
})

const directives = computed(() => collectArtifactDirectives(props.messages || []))

/** Highest directive version per artifactId, derived from conversation messages only. */
const directiveVersions = computed(() => latestDirectiveVersions(directives.value))

const incomingVersion = computed(() => (activeId.value ? (directiveVersions.value[activeId.value] || 0) : 0))

/** Signature changes only when a directive appears or its version changes. */
const directiveSignature = computed(() => directives.value.map((item) => `${item.artifactId}:${item.version}`).join('|'))

let listSeq = 0
async function refreshRegistry(): Promise<void> {
  const sid = props.sessionId
  if (!sid) return
  const seq = ++listSeq
  try {
    const items = await listArtifacts(sid, { authToken: props.authToken })
    if (seq !== listSeq || props.sessionId !== sid) return
    for (const item of items) {
      noteArtifactMeta({
        artifactId: item.artifactId,
        version: item.currentVersion,
        title: item.title,
        author: item.lastAuthor,
        kind: item.kind,
        summary: item.latestSummary,
        updatedAt: item.updatedAt || null,
      })
    }
  } catch {
    // Cards fall back to directive fields (title / version / author) when the list is unavailable.
  }
}

watch(directives, (list) => {
  for (const item of list) {
    noteArtifactMeta({
      artifactId: item.artifactId,
      version: item.version,
      title: item.title,
      author: item.author,
      kind: item.kind,
      summary: item.summary || undefined,
    })
  }
}, { immediate: true })

watch(() => [props.sessionId, props.authToken, directiveSignature.value] as const, () => {
  void refreshRegistry()
}, { immediate: true })

function onSendContinuation(text: string): void {
  if (text) emit('send-continuation', text)
}
</script>

<template>
  <ArtifactDrawer
    v-model:show="show"
    :artifact-id="activeId"
    :session-id="sessionId"
    :auth-token="authToken"
    :incoming-version="incomingVersion"
    @send-continuation="onSendContinuation"
  />
</template>
