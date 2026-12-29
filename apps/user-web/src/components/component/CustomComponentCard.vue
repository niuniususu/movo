<script setup lang="ts">
/**
 * LEGACY inline custom HTML component card (directive without a server block).
 *
 * New turns persist a `component` block (see ComponentBlockBody.vue); this
 * wrapper stays for historic messages: it renders the same platform shell +
 * ComponentBody but emits the historic `[组件操作]` text message.
 */
import { computed, ref } from 'vue'
import MovoCardShell from '../blocks/MovoCardShell.vue'
import ComponentBody from './ComponentBody.vue'
import type { MovoUiRun } from '../interaction/movoUi'

const props = withDefaults(defineProps<{
  componentId: string
  title?: string
  dataRef?: string
  data?: any
  run?: MovoUiRun | Record<string, any> | null
  sessionId?: string
  agentKey?: string
  authToken?: string
}>(), { title: "", dataRef: "", data: undefined, run: null, sessionId: "", agentKey: "", authToken: "" })

const emit = defineEmits<{ (e: 'action', text: string): void }>()
const collapsed = ref(false)
const localState = ref<'loading' | 'error' | 'ready' | 'mounted'>('loading')
const effectiveTitle = computed(() => String(props.title || '').trim() || '组件')
const stateAttr = computed(() => (localState.value === 'loading' ? 'loading' : localState.value === 'error' ? 'error' : localState.value === 'ready' ? 'ready' : 'mounted'))
const cardState = computed(() => (localState.value === 'error' ? 'failed' : localState.value === 'mounted' ? 'done' : 'running'))

function onEvent(payload: { text: string }): void {
  emit('action', payload.text)
}
</script>

<template>
  <div
    class="movo-component-card"
    data-movo-component-card
    :data-component-id="componentId"
    :data-component-state="stateAttr"
    :data-component-collapsed="collapsed ? 'true' : 'false'"
  >
    <MovoCardShell
      :title="effectiveTitle"
      :state="cardState"
      :run="run"
      collapsible
      :collapsed="collapsed"
      @update:collapsed="value => (collapsed = value)"
    >
      <ComponentBody
        :component-id="componentId"
        :data-ref="dataRef"
        :data="data"
        :session-id="sessionId"
        :agent-key="agentKey"
        :auth-token="authToken"
        @event="onEvent"
        @state="s => (localState = s)"
      />
    </MovoCardShell>
  </div>
</template>
