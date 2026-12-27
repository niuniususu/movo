<script setup lang="ts">
/**
 * Renders the inner body of an action panel / action entry:
 *  - form / confirm / choice → synthetic pending block through InteractionBlocks
 *  - wizard → multi-step BlockWizard
 *  - result → BlockResult
 * Used only by ActionBlocks.vue.
 */
import { computed } from 'vue'
import type { BlockAction, BlockEnvelope, BlockMeta, BlockResponse, BlockSubmit } from '../../blocks/types'
import InteractionBlocks from './InteractionBlocks.vue'
import BlockWizard from './BlockWizard.vue'
import BlockResult from './BlockResult.vue'
import { asRecord, asString } from './blockForm'

const props = defineProps<{
  kind: string
  payload: Record<string, any>
  state?: string
  response?: BlockResponse
  blockId?: string
  meta?: BlockMeta
  title?: string
}>()

const emit = defineEmits<{
  (e: 'action', action: BlockAction): void
  (e: 'submit', payload: BlockSubmit): void
}>()

const isInteraction = computed(() => ['form', 'confirm', 'choice'].includes(asString(props.kind)))
const syntheticBlock = computed<BlockEnvelope>(() => ({
  v: 1,
  id: (asString(props.blockId) || 'panel') + ':panel',
  type: asString(props.kind),
  family: 'interaction',
  meta: props.meta || {},
  state: props.state || 'pending',
  payload: asRecord(props.payload),
  response: props.response,
}))

function onAction(action: BlockAction) {
  emit('action', action)
}

function onSubmit(payload: BlockSubmit) {
  emit('submit', payload)
}
</script>

<template>
  <InteractionBlocks v-if="isInteraction" :block="syntheticBlock" @action="onAction" @submit="onSubmit" />
  <BlockWizard
    v-else-if="kind === 'wizard'"
    :payload="payload || {}"
    :state="state"
    :response="response"
    :block-id="blockId"
    @submit="onSubmit"
  />
  <BlockResult v-else-if="kind === 'result'" :payload="payload || {}" :state="state" :title="title" />
  <p v-else class="bp-fallback">不支持的面板类型：{{ kind || '未知' }}</p>
</template>

<style scoped>
.bp-fallback {
  margin: 0;
  font-size: 13px;
  color: var(--m-muted, #6b7280);
}
</style>
