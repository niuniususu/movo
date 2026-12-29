<script setup lang="ts">
/**
 * Body renderer for the persisted `a2ui` block (type: a2ui).
 *
 * The platform shell (MovoCardShell) owns title/state/geometry; this component
 * only draws the A2UI surface tree. An `action.event` button emits a standard
 * BlockSubmit `{ actionKey, values, prompt }` so ChatBlocks can POST it to
 * `/api/movo-ui/blocks/{id}/actions` and send ONE `[块提交]` message.
 */
import { computed, ref } from 'vue'
import type { BlockAction, BlockEnvelope, BlockSubmit } from '../../blocks/types'
import MovoCardShell from '../blocks/MovoCardShell.vue'
import A2uiNode from './A2uiNode.vue'
import type { A2uiActionEvent } from './action'
import type { A2uiPayload, A2uiSurfaceState } from './types'
import './a2ui.css'

const props = withDefaults(defineProps<{ block: BlockEnvelope; locale?: string }>(), { locale: "zh-CN" })

const emit = defineEmits<{ (e: 'action', action: BlockAction): void; (e: 'submit', payload: BlockSubmit): void }>()

const payload = computed(() => {
  const raw: any = props.block && props.block.payload && typeof props.block.payload === "object" ? props.block.payload : {}
  const surfaces: A2uiSurfaceState[] = Array.isArray(raw.surfaces) ? raw.surfaces : []
  const built: A2uiPayload = {
    key: String(props.block?.id || "a2ui"),
    title: String(props.block?.meta?.title || raw.title || ""),
    presentation: raw.presentation === "compact" ? "compact" : "card",
    surfaces,
    warnings: Array.isArray(raw.warnings) ? raw.warnings : [],
    source: raw.source === "meta" ? "meta" : "args",
    toolName: String(raw.toolName || "a2ui"),
  }
  return built
})
const collapsed = ref(false)
const en = computed(() => String(props.locale || "").startsWith("en"))
const title = computed(() => payload.value.title || (en.value ? "A2UI view" : "A2UI 视图"))
const variant = computed(() => (payload.value.presentation === "compact" ? "flat" : "default"))

function onNodeAction(event: A2uiActionEvent): void {
  emit("submit", {
    actionKey: event.actionKey,
    values: { ...event.values },
    prompt: event.prompt || "",
  })
}
</script>

<template>
  <MovoCardShell
    class="a2ui-scope a2ui-surface a2ui-surface--block"
    :title="title"
    :state="block.state"
    :variant="variant"
    :collapsible="true"
    :collapsed="collapsed"
    @update:collapsed="value => (collapsed = value)"
    :data-a2ui-block-id="block.id"
  >
    <div v-for="surface in payload.surfaces" :key="surface.surfaceId" class="a2ui-surface__body" :data-a2ui-surface-id="surface.surfaceId">
      <A2uiNode
        v-if="surface.components && surface.components.root"
        :surface="surface"
        component-id="root"
        :locale="locale"
        @action="onNodeAction"
      />
      <p v-else class="a2ui-note">{{ en ? "This surface has no root component." : "该 surface 缺少 root 组件" }}</p>
    </div>
    <p v-if="!payload.surfaces.length" class="a2ui-note">{{ en ? "Nothing to render." : "暂无可渲染内容" }}</p>
  </MovoCardShell>
</template>
