<script setup lang="ts">
import { nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { NDrawer, NDrawerContent } from 'naive-ui'
import type { InteractionPage } from '../../api/interactionPages'

const props = withDefaults(defineProps<{
  show: boolean
  page: InteractionPage | null
  data?: Record<string, any> | null
}>(), { data: null })

const emit = defineEmits<{
  (e: 'update:show', value: boolean): void
  (e: 'submit', payload: { pageId: string; action: string; values: Record<string, any> }): void
}>()

const frame = ref<HTMLIFrameElement | null>(null)
let frameLoaded = false

function postInit(): void {
  const win = frame.value?.contentWindow
  if (!props.page || !win || !frameLoaded) return
  // props.data may be a Vue reactive Proxy; postMessage needs a structured-cloneable plain value.
  let data: Record<string, any> = {}
  try { data = props.data ? JSON.parse(JSON.stringify(props.data)) : {} } catch { data = {} }
  win.postMessage({ type: 'movo:form-init', pageId: props.page.id, data }, '*')
}

function onFrameLoad(): void {
  frameLoaded = true
  postInit()
}

function onMessage(event: MessageEvent): void {
  if (event.source !== frame.value?.contentWindow) return
  const msg = event.data
  if (!msg || typeof msg !== 'object' || !props.page) return
  if (msg.type === 'movo:form-ready') {
    postInit()
    return
  }
  if (msg.type === 'movo:form-submit') {
    if (String(msg.pageId || '') !== props.page.id) return
    const values = msg.values && typeof msg.values === 'object' ? msg.values : {}
    emit('submit', { pageId: props.page.id, action: String(msg.action || 'submit'), values })
  }
}

onMounted(() => window.addEventListener('message', onMessage))
onUnmounted(() => window.removeEventListener('message', onMessage))

watch(() => [props.show, props.page?.id, props.page?.version] as const, ([show]) => {
  if (!show) return
  frameLoaded = false
  void nextTick(() => postInit())
})

watch(() => props.data, () => {
  if (props.show) postInit()
}, { deep: true })
</script>

<template>
  <n-drawer
    :show="show"
    placement="right"
    :width="'min(96vw, 1360px)'"
    class="movo-interaction-drawer"
    @update:show="(value: boolean) => emit('update:show', value)"
  >
    <n-drawer-content
      :title="page?.title || '交互页'"
      closable
      body-content-style="padding: 0; overflow: hidden;"
    >
      <iframe
        v-if="page && show"
        :key="page.id + ':' + (page.version || 0)"
        ref="frame"
        class="movo-interaction-frame"
        :srcdoc="page.html"
        sandbox="allow-scripts allow-same-origin allow-forms"
        referrerpolicy="no-referrer"
        :title="page.title || '交互页'"
        @load="onFrameLoad"
      />
      <div v-else class="movo-interaction-empty">交互页不可用</div>
    </n-drawer-content>
  </n-drawer>
</template>

<style scoped>
.movo-interaction-frame {
  display: block;
  width: 100%;
  height: calc(100vh - 72px);
  border: 0;
  background: #fff;
}
.movo-interaction-empty {
  padding: 32px;
  color: #64748b;
  font-size: 13px;
}
</style>
