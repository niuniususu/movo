<script setup lang="ts">
/**
 * Body renderer for the persisted `component` block (type: component).
 *
 * The platform shell owns title/state/geometry; ComponentBody owns the opaque
 * iframe. A component `MovoComponent.emit(action, data)` becomes a standard
 * BlockSubmit `{ actionKey, values: {componentId, action, data} }` submitted
 * through the unified `[块提交]` action bus.
 */
import { computed, ref, watch } from 'vue'
import type { BlockAction, BlockEnvelope, BlockSubmit } from '../../blocks/types'
import MovoCardShell from '../blocks/MovoCardShell.vue'
import ComponentBody from './ComponentBody.vue'
import type { MovoUiRun } from '../interaction/movoUi'

const props = withDefaults(defineProps<{ block: BlockEnvelope; sessionId?: string; authToken?: string; context?: 'chat' | 'gallery' }>(), { sessionId: "", authToken: "", context: 'chat' })
const emit = defineEmits<{ (e: 'action', action: BlockAction): void; (e: 'submit', payload: BlockSubmit): void }>()

const payload = computed(() => {
  const raw: any = props.block && props.block.payload && typeof props.block.payload === "object" ? props.block.payload : {}
  return {
    componentId: String(raw.componentId || ""),
    dataRef: typeof raw.dataRef === "string" ? raw.dataRef : "",
    title: String(raw.title || props.block?.meta?.title || ""),
    run: (raw.run || null) as MovoUiRun | Record<string, any> | null,
  }
})
const collapsed = ref(false)
const effectiveTitle = computed(() => payload.value.title.trim() || payload.value.componentId || '组件')
const localState = ref<'loading' | 'error' | 'ready' | 'mounted'>('loading')
watch(() => props.block.state, (state) => {
  if (state === 'submitted') collapsed.value = false
}, { immediate: false })

function onEvent(event: { actionKey: string; values: { componentId: string; action: string; data: any } }): void {
  emit('submit', {
    actionKey: event.actionKey,
    values: { ...event.values },
    prompt: "",
  })
}
</script>

<template>
  <div
    class="movo-component-card movo-component-card--block"
    data-movo-component-card
    :data-component-id="payload.componentId"
    :data-component-state="localState"
    :data-component-collapsed="collapsed ? 'true' : 'false'"
  >
    <MovoCardShell
      :title="effectiveTitle"
      :state="block.state"
      :run="payload.run"
      collapsible
      :collapsed="collapsed"
      @update:collapsed="value => (collapsed = value)"
    >
      <ComponentBody
        :component-id="payload.componentId"
        :data-ref="payload.dataRef"
        :session-id="sessionId"
        :auth-token="authToken"
        :context="context"
        @event="onEvent"
        @state="s => (localState = s)"
      />
    </MovoCardShell>
  </div>
</template>
