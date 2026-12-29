<script setup lang="ts">
// One A2UI payload (one successful `a2ui` tool call): unified card shell + surfaces.
import { computed } from 'vue'
import type { A2uiPayload } from './types'
import A2uiNode from './A2uiNode.vue'
import MovoCardShell from '../blocks/MovoCardShell.vue'
import { legacyA2uiActionText, type A2uiActionEvent } from './action'

const props = withDefaults(defineProps<{
  payload: A2uiPayload
  locale?: string
}>(), { locale: 'zh-CN' })

const emit = defineEmits<{ (e: 'action', prompt: string): void }>()

const title = computed(() => props.payload?.title || '')
const presentation = computed(() => (props.payload?.presentation === 'compact' ? 'compact' : 'card'))
const surfaces = computed(() => (Array.isArray(props.payload?.surfaces) ? props.payload.surfaces : []))
const fallbackTitle = computed(() => (String(props.locale || '').startsWith('en') ? 'A2UI view' : 'A2UI 视图'))

/** Legacy card (no server block): keep sending the historic [A2UI action] text. */
function onNodeAction(event: A2uiActionEvent): void {
  emit('action', legacyA2uiActionText(event))
}
</script>

<template>
  <MovoCardShell
    class="a2ui-scope a2ui-surface"
    :class="`a2ui-surface--${presentation}`"
    :data-a2ui-surface="payload.key"
    :data-a2ui-title="title || undefined"
    :title="title || fallbackTitle"
    :state="'done'"
    :variant="presentation === 'compact' ? 'flat' : 'default'"
  >
    <div v-for="surface in surfaces" :key="surface.surfaceId" class="a2ui-surface__body" :data-a2ui-surface-id="surface.surfaceId">
      <A2uiNode
        v-if="surface.components && surface.components.root"
        :surface="surface"
        component-id="root"
        :locale="locale"
        @action="onNodeAction"
      />
      <p v-else class="a2ui-note">{{ locale.startsWith('en') ? 'This surface has no root component.' : '该 surface 缺少 root 组件' }}</p>
    </div>
    <p v-if="!surfaces.length" class="a2ui-note">{{ locale.startsWith('en') ? 'Nothing to render.' : '暂无可渲染内容' }}</p>
  </MovoCardShell>
</template>
