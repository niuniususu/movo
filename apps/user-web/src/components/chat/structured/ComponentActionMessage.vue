<script setup lang="ts">
/**
 * Friendly card for a `[组件操作] {componentId, action, data}` user message
 * (emitted by a custom HTML component through `componentBridge.ts`).
 *
 * The message text itself is never modified — it stays the agent-facing
 * contract. Only the display changes: page title / action label / field labels
 * come from the optional `actions` metadata of
 * `GET /askai-api/api/interaction-pages/{componentId}` (lazy, cached, silent
 * fallback to "组件操作" + raw action + raw data keys). `data` values are
 * interpolated as text (objects as indented JSON inside `<pre>`); keys that
 * look sensitive (token / secret / password / authorization / apiKey ...) are
 * never rendered.
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import StructuredMessageCard from './StructuredMessageCard.vue'
import { loadComponentActionPageMeta, type ComponentActionPageMeta } from './componentMeta'
import { componentActionSummary, componentFieldEntries, type ComponentActionPayload } from './parse'

const props = withDefaults(defineProps<{
  payload: ComponentActionPayload
  sessionId?: string
  /** Optional explicit bearer token; the API client falls back to localStorage.auth_token. */
  authToken?: string | null
  agentKey?: string
}>(), {
  sessionId: '',
  authToken: null,
  agentKey: '',
})

const meta = ref<ComponentActionPageMeta | null>(null)
const metaState = ref<'loading' | 'ready' | 'fallback'>('loading')
let loadSeq = 0

async function loadMeta() {
  const seq = ++loadSeq
  metaState.value = 'loading'
  const result = await loadComponentActionPageMeta(props.payload.componentId, {
    sessionId: props.sessionId,
    agentKey: props.agentKey,
    authToken: props.authToken,
  }).catch(() => null)
  if (seq !== loadSeq) return
  meta.value = result
  metaState.value = result ? 'ready' : 'fallback'
}

onMounted(() => { void loadMeta() })
onBeforeUnmount(() => { loadSeq += 1 })
watch(
  () => [props.payload.componentId, props.sessionId, props.agentKey] as const,
  () => { void loadMeta() },
)

const actionMeta = computed(() => {
  const actions = meta.value?.actions || []
  return actions.find((item) => item.name === props.payload.action) || null
})
/** Falls back to "组件操作" until/unless the page title is known. */
const title = computed(() => meta.value?.title?.trim() || '组件操作')
/** Backend label for this action, otherwise the raw action name. */
const badge = computed(() => actionMeta.value?.label?.trim() || props.payload.action)
const fields = computed(() => componentFieldEntries(props.payload.data, actionMeta.value))
const summary = computed(() => componentActionSummary(props.payload.data, fields.value))
</script>

<template>
  <StructuredMessageCard
    data-component-action
    :data-component-meta="metaState"
    :title="title"
    :badge="badge"
    :summary="summary"
    variant="component"
  >
    <template #details>
      <template v-if="fields.length">
        <div v-for="field in fields" :key="field.key" class="movo-structured-field">
          <dt>{{ field.label }}</dt>
          <dd>
            <pre v-if="field.value.block">{{ field.value.text }}</pre>
            <template v-else>{{ field.value.text }}</template>
          </dd>
        </div>
      </template>
      <div v-else class="movo-structured-field movo-structured-field--wide">
        <dt>附加数据</dt>
        <dd>无附加数据</dd>
      </div>
    </template>
  </StructuredMessageCard>
</template>
