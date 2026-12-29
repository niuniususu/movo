<script setup lang="ts">
/**
 * BlockRenderer: maps a block envelope's `type` to one of the family SFCs.
 * Children only render + emit; this component forwards `action(action)` and
 * `submit(payload)` together with the block envelope it rendered. Unknown
 * types render a safe fallback (never throws, never crashes the message).
 */
import { computed, type Component } from 'vue'
import type { BlockAction, BlockEnvelope, BlockSubmit } from '../../blocks/types'
import { specOf } from '../../blocks/specs'
import { assessConfigPresentation } from '../../blocks/configPresentation'
import TextBlocks from './TextBlocks.vue'
import DataBlocks from './DataBlocks.vue'
import ListBlocks from './ListBlocks.vue'
import MediaBlocks from './MediaBlocks.vue'
import ArtifactBlocks from './ArtifactBlocks.vue'
import TaskBlocks from './TaskBlocks.vue'
import LivePreviewBlock from './LivePreviewBlock.vue'
import DeliverablesBlock from './DeliverablesBlock.vue'
import InteractionBlocks from './InteractionBlocks.vue'
import ConfigDrawerBlock from './ConfigDrawerBlock.vue'
import ConfigInlineForm from './ConfigInlineForm.vue'
import ItineraryPlanBlock from './ItineraryPlanBlock.vue'
import ItineraryPlanBody from './ItineraryPlanBody.vue'
import OutlinePlanBlock from './OutlinePlanBlock.vue'
import ActionBlocks from './ActionBlocks.vue'
import SystemBlocks from './SystemBlocks.vue'
import BlockShell from './BlockShell.vue'
import A2uiBlockBody from '../a2ui/A2uiBlockBody.vue'
import ComponentBlockBody from '../component/ComponentBlockBody.vue'

const props = withDefaults(defineProps<{
  block: BlockEnvelope
  /** `chat` = what the conversation shows (itinerary-plan is only a reference card);
   *  `gallery` = block gallery preview (shows the full itinerary-plan content). */
  context?: 'chat' | 'gallery'
  /** Passed through to body renderers that load a custom component iframe. */
  sessionId?: string
  authToken?: string
}>(), { context: 'chat', sessionId: '', authToken: '' })

const emit = defineEmits<{
  (e: 'action', action: BlockAction, block: BlockEnvelope): void
  (e: 'submit', payload: BlockSubmit, block: BlockEnvelope): void
  (e: 'preview', payload: { src: string; alt: string }): void
}>()

/** All 50 protocol types → family component (source: BLOCK_SPECS). */
const BLOCK_COMPONENTS: Record<string, Component> = {
  // A. content & data
  markdown: TextBlocks, code: TextBlocks, collapse: TextBlocks,
  metrics: DataBlocks, table: DataBlocks, 'compare-table': DataBlocks, chart: DataBlocks,
  'risk-list': ListBlocks, checklist: ListBlocks, timeline: ListBlocks,
  image: MediaBlocks, file: MediaBlocks, tabs: MediaBlocks,
  a2ui: A2uiBlockBody, component: ComponentBlockBody,
  // D. artifact workbench
  artifact: ArtifactBlocks, 'artifact-editor': ArtifactBlocks, comments: ArtifactBlocks,
  versions: ArtifactBlocks, 'revision-request': ArtifactBlocks, 'export-menu': ArtifactBlocks,
  // C. task & progress
  task: TaskBlocks, subtasks: TaskBlocks, stages: TaskBlocks, 'partial-failure': TaskBlocks, receipt: TaskBlocks,
  'live-preview': LivePreviewBlock,
  deliverables: DeliverablesBlock,
  // B. conversation interaction
  confirm: InteractionBlocks, choice: InteractionBlocks, clarify: InteractionBlocks, form: InteractionBlocks,
  slots: InteractionBlocks, auth: InteractionBlocks, feedback: InteractionBlocks,
  'config-drawer': ConfigDrawerBlock,
  'itinerary-plan': ItineraryPlanBlock,
  'outline-plan': OutlinePlanBlock,
  // E. action cards
  'action-entry': ActionBlocks, 'action-panel': ActionBlocks, suggestions: ActionBlocks,
  'result-receipt': ActionBlocks, wizard: ActionBlocks, 'link-card': ActionBlocks,
  // F. system & citations
  error: SystemBlocks, quota: SystemBlocks, running: SystemBlocks, 'tool-trace': SystemBlocks,
  resume: SystemBlocks, empty: SystemBlocks, citations: SystemBlocks, 'ai-label': SystemBlocks,
}

/** Minimal defence: tolerate a missing payload / meta / actions / type. */
const safeBlock = computed<BlockEnvelope>(() => {
  const raw: any = props.block && typeof props.block === 'object' ? props.block : {}
  const payload = raw.payload && typeof raw.payload === 'object' && !Array.isArray(raw.payload) ? raw.payload : {}
  const meta = raw.meta && typeof raw.meta === 'object' && !Array.isArray(raw.meta) ? raw.meta : {}
  const actions = Array.isArray(raw.actions) ? raw.actions : []
  return {
    ...raw,
    id: typeof raw.id === 'string' ? raw.id : '',
    type: typeof raw.type === 'string' ? raw.type : '',
    meta,
    payload,
    actions,
  } as BlockEnvelope
})

const component = computed<Component | null>(() => {
  const type = safeBlock.value.type
  // In chat, itinerary-plan renders only its compact reference (the full plan and
  // its editor live in ItineraryPlanDrawer). The gallery keeps showing the full body.
  if (type === 'itinerary-plan' && props.context === 'gallery') return ItineraryPlanBody
  // config-drawer presentation rule: few items → inline conversation form; many
  // items → compact card + right drawer. The top-right 配置 entry stays for both.
  if (type === 'config-drawer') {
    return assessConfigPresentation(safeBlock.value.payload).inline ? ConfigInlineForm : ConfigDrawerBlock
  }
  return BLOCK_COMPONENTS[type] || null
})
const originalTitle = computed(() => {
  const title = safeBlock.value.meta?.title
  return typeof title === 'string' && title.trim() ? title : ''
})
const specName = computed(() => specOf(safeBlock.value.type)?.name || '')

function onAction(action: BlockAction): void {
  emit('action', action, safeBlock.value)
}
function onSubmit(payload: BlockSubmit): void {
  emit('submit', payload, safeBlock.value)
}
function onPreview(payload: { src: string; alt: string }): void {
  emit('preview', payload)
}
/** Only the media family declares a `preview` emit; other families would treat
 *  the listener as a stray fallthrough attribute. */
const previewListeners = computed(() => (component.value === MediaBlocks ? { preview: onPreview } : {}))
</script>

<template>
  <component
    :is="component"
    v-if="component"
    :block="safeBlock"
    :session-id="sessionId"
    :auth-token="authToken"
    :context="component === ComponentBlockBody ? context : undefined"
    @action="onAction"
    @submit="onSubmit"
    v-on="previewListeners"
  />
  <BlockShell v-else :block="safeBlock">
    <div class="movo-block-unknown" data-movo-block-unknown>
      <p class="movo-block-unknown__title">
        不支持的块类型：<code>{{ safeBlock.type || '（未知）' }}</code>
        <span v-if="specName" class="movo-block-unknown__spec">（{{ specName }}）</span>
      </p>
      <p v-if="originalTitle" class="movo-block-unknown__meta">原始标题：{{ originalTitle }}</p>
      <p class="movo-block-unknown__hint">此内容来自更新版本的块协议，当前页面暂无法渲染，其余内容不受影响。</p>
    </div>
  </BlockShell>
</template>

<style scoped>
.movo-block-unknown { font-size: 13px; color: var(--m-muted, #6b7280); }
.movo-block-unknown__title { margin: 0; color: var(--m-text, #111827); font-weight: 600; }
.movo-block-unknown__title code {
  padding: 1px 6px;
  border-radius: 6px;
  background: var(--m-bg-soft, #f3f4f6);
  font-size: 12px;
}
.movo-block-unknown__spec { font-weight: 400; }
.movo-block-unknown__meta,
.movo-block-unknown__hint { margin: 6px 0 0; }
</style>
