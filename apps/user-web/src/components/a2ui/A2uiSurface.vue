<script setup lang="ts">
// One A2UI payload (one successful `a2ui` tool call): frame + title + surfaces.
import { computed } from 'vue'
import type { A2uiPayload } from './types'
import A2uiNode from './A2uiNode.vue'

const props = withDefaults(defineProps<{
  payload: A2uiPayload
  locale?: string
}>(), { locale: 'zh-CN' })

const emit = defineEmits<{ (e: 'action', prompt: string): void }>()

const title = computed(() => props.payload?.title || '')
const presentation = computed(() => (props.payload?.presentation === 'compact' ? 'compact' : 'card'))
const surfaces = computed(() => (Array.isArray(props.payload?.surfaces) ? props.payload.surfaces : []))
</script>

<template>
  <section
    class="a2ui-scope a2ui-surface"
    :class="`a2ui-surface--${presentation}`"
    :data-a2ui-surface="payload.key"
    :data-a2ui-title="title || undefined"
  >
    <header v-if="title" class="a2ui-surface__head">
      <span class="a2ui-surface__mark" aria-hidden="true">
        <svg viewBox="0 0 20 20" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
          <rect x="3" y="9" width="3.4" height="8" rx="1" />
          <rect x="8.3" y="4" width="3.4" height="13" rx="1" />
          <rect x="13.6" y="7" width="3.4" height="10" rx="1" />
        </svg>
      </span>
      <h3 class="a2ui-surface__title">{{ title }}</h3>
      <span class="a2ui-surface__tag">A2UI</span>
    </header>
    <div v-for="surface in surfaces" :key="surface.surfaceId" class="a2ui-surface__body" :data-a2ui-surface-id="surface.surfaceId">
      <A2uiNode
        v-if="surface.components && surface.components.root"
        :surface="surface"
        component-id="root"
        :locale="locale"
        @action="emit('action', $event)"
      />
      <p v-else class="a2ui-note">{{ locale.startsWith('en') ? 'This surface has no root component.' : '该 surface 缺少 root 组件' }}</p>
    </div>
    <p v-if="!surfaces.length" class="a2ui-note">{{ locale.startsWith('en') ? 'Nothing to render.' : '暂无可渲染内容' }}</p>
  </section>
</template>
