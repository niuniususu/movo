<script setup lang="ts">
/**
 * Friendly card for an `[A2UI action] <userMessage?>` message followed by a
 * fenced JSON block `{version, action:{name, surfaceId, sourceComponentId,
 * timestamp, context, userMessage?}}` (built by `components/a2ui/A2uiNode.vue`).
 *
 * Title = the readable text right after the prefix (or "A2UI 操作"); the
 * action name stays verbatim in the badge (and in details) — no automatic
 * humanising, so it still matches what the agent receives. `context` keys are
 * also shown verbatim. Details show the fixed protocol fields, a parsed local
 * timestamp when valid, and each context value formatted as text / indented
 * JSON (`<pre>`).
 */
import { computed } from 'vue'
import StructuredMessageCard from './StructuredMessageCard.vue'
import { a2uiActionTitle, a2uiDetailEntries, type A2uiActionPayload } from './parse'

const props = defineProps<{ payload: A2uiActionPayload }>()

const title = computed(() => a2uiActionTitle(props.payload))
const badge = computed(() => props.payload.action.name)
/** A small type hint on the second line; omitted when the title already is the fallback. */
const summary = computed(() => (title.value === 'A2UI 操作' ? '' : 'A2UI 操作'))
const entries = computed(() => a2uiDetailEntries(props.payload))
</script>

<template>
  <StructuredMessageCard
    data-a2ui-action
    :title="title"
    :badge="badge"
    :summary="summary"
    variant="a2ui"
  >
    <template #details>
      <div v-for="entry in entries" :key="entry.key" class="movo-structured-field">
        <dt>{{ entry.label }}</dt>
        <dd>
          <pre v-if="entry.value.block">{{ entry.value.text }}</pre>
          <template v-else>{{ entry.value.text }}</template>
        </dd>
      </div>
    </template>
  </StructuredMessageCard>
</template>
