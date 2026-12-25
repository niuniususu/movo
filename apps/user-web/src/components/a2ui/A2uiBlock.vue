<script setup lang="ts">
// Renders the A2UI surfaces produced by successful `a2ui` tool calls of one
// assistant message. Used by AssistantMessageBody, so it shows up in both the
// regular chat pane and the embed chat (both render the same ChatWindow).
import { computed } from 'vue'
import type { A2uiPayload } from './types'
import A2uiSurface from './A2uiSurface.vue'
import './a2ui.css'

const props = withDefaults(defineProps<{
  payloads: A2uiPayload[]
  locale?: string
}>(), { locale: 'zh-CN' })

const emit = defineEmits<{ (e: 'action', prompt: string): void }>()

const list = computed(() => (Array.isArray(props.payloads) ? props.payloads.filter((entry) => entry && entry.surfaces?.length) : []))
</script>

<template>
  <div v-if="list.length" class="a2ui-block" data-a2ui-block>
    <A2uiSurface
      v-for="payload in list"
      :key="payload.key"
      :payload="payload"
      :locale="locale"
      @action="emit('action', $event)"
    />
  </div>
</template>
