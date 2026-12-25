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
  (e: 'submit', payload: { pageId: string; action: string; values: Record<string, any>; labels: Record<string, string>; optionKeys: string[] }): void
}>()

const frame = ref<HTMLIFrameElement | null>(null)
let frameLoaded = false

function cleanLabel(value: unknown): string {
  return String(value ?? '').replace(/\s+/g, ' ').trim()
}

function selectorValue(value: string): string {
  return value.replace(/\\/g, '\\\\').replace(/"/g, '\\"')
}

/**
 * Best-effort human labels for the submitted values, read from the page's own
 * DOM: the `<label for>` of the element bound with `data-bind`, or the label
 * card around the checked radio/select control. Pages may also send an
 * explicit `labels` map with `movo:form-submit`; it wins over this fallback.
 */
function collectLabels(values: Record<string, any>): { labels: Record<string, string>; optionKeys: string[] } {
  const out: Record<string, string> = {}
  const optionKeys: string[] = []
  let doc: Document | null = null
  try { doc = frame.value?.contentDocument || null } catch { doc = null }
  for (const key of Object.keys(values)) {
    let label = ''
    if (doc) {
      try {
        const bound = doc.querySelector(`[data-bind="${selectorValue(key)}"]`) as HTMLElement | null
        if (bound) {
          const id = bound.getAttribute('id') || ''
          if (id) label = cleanLabel(doc.querySelector(`label[for="${selectorValue(id)}"]`)?.textContent)
          if (!label) {
            const host = bound.closest('label')
            label = cleanLabel(host?.querySelector('.name, .label, strong, h3, h4')?.textContent || host?.textContent)
          }
          if (!label) label = cleanLabel(bound.getAttribute('aria-label') || bound.getAttribute('placeholder'))
        }
        if (!label) {
          const names = [key]
          if (key.endsWith('Id') && key.length > 2) names.push(key.slice(0, -2))
          let control: HTMLElement | null = null
          for (const name of names) {
            control = (doc.querySelector(`input[name="${selectorValue(name)}"]:checked`)
              || doc.querySelector(`select[name="${selectorValue(name)}"]`)) as HTMLElement | null
            if (control) break
          }
          if (control) {
            const host = control.closest('label')
            label = cleanLabel(host?.querySelector('.t-name, .name, .label, strong, h3, h4')?.textContent || host?.textContent)
            if (label) optionKeys.push(key)
          }
        }
      } catch { label = '' }
    }
    out[key] = (label || key).slice(0, 60)
  }
  return { labels: out, optionKeys }
}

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
    const pageLabels = msg.labels && typeof msg.labels === 'object' ? msg.labels : {}
    const derived = collectLabels(values)
    const labels = { ...derived.labels, ...pageLabels }
    emit('submit', { pageId: props.page.id, action: String(msg.action || 'submit'), values, labels, optionKeys: derived.optionKeys })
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
