<script setup lang="ts">
/**
 * ConfigDrawerBlock — inline config card for the `config-drawer` block.
 *
 * Rendered by BlockRenderer in chat (through ChatBlocks.visibleEntries) and in
 * the block gallery / any non-chat surface. It shows what the configuration is
 * (title / steps), which templates it offers (first 3 previews) and its current
 * state. The primary button emits the standard `open_panel` action; in chat
 * ChatBlocks turns that into a drawer open request, while surfaces without
 * ChatBlocks (gallery) simply receive the action and never crash.
 */
import { computed, reactive } from 'vue'
import type { BlockAction, BlockEnvelope } from '../../blocks/types'
import { asArray, asRecord, asString, isRecord } from './blockForm'
import BlockShell from './BlockShell.vue'

const props = defineProps<{ block: BlockEnvelope }>()

const emit = defineEmits<{
  (e: 'action', action: BlockAction): void
}>()

interface CardTemplate {
  id: string
  name: string
  previewUrl: string
}

/** Only http(s), single-slash same-origin paths (not //, no backslash) may become img src. */
function safePreviewUrl(raw: unknown): string {
  const value = asString(raw).trim()
  if (!value) return ''
  if (/^https?:\/\//i.test(value)) return value
  if (value.startsWith('/') && !value.startsWith('//') && !value.includes('\\')) return value
  return ''
}

const meta = computed(() => asRecord(props.block && props.block.meta))
const payload = computed(() => asRecord(props.block && props.block.payload))
const state = computed(() => asString(props.block && props.block.state).trim() || 'pending')
const entryLabel = computed(() =>
  asString(payload.value.entryLabel).trim() || asString(meta.value.title).trim() || '配置',
)

/** BlockShell falls back to the spec name; prefer entryLabel when meta.title is missing. */
const shellBlock = computed<BlockEnvelope>(() => {
  if (asString(meta.value.title).trim()) return props.block
  return { ...props.block, meta: { ...meta.value, title: entryLabel.value } }
})

const rawSteps = computed(() => asArray(payload.value.steps).filter(isRecord))
const steps = computed(() =>
  rawSteps.value.map((s, i) =>
    asString(s.title).trim() || (i === 0 ? '选择模板' : '确认配置信息'),
  ),
)

const templateStep = computed(() => {
  const list = rawSteps.value
  return list.find((s) => asString(s.kind).trim() === 'template-gallery')
    || list.find((s) => asString(s.id).trim() === 'template')
    || {}
})

const allTemplates = computed<CardTemplate[]>(() =>
  asArray(templateStep.value.items)
    .filter(isRecord)
    .map((it, i) => {
      const id = asString(it.id).trim() || `template-${i + 1}`
      const name = asString(it.name).trim() || asString(it.label).trim() || asString(it.title).trim() || id
      const raw = it.previewUrl !== undefined ? it.previewUrl : (it.preview !== undefined ? it.preview : it.image)
      return { id, name, previewUrl: safePreviewUrl(raw) }
    }),
)
/** Inline card previews only the first 3 templates. */
const templates = computed(() => allTemplates.value.slice(0, 3))

const previewFailed = reactive(new Set<string>())
function onPreviewError(id: string): void {
  previewFailed.add(id)
}

const STATE_TEXT: Record<string, string> = {
  pending: '待填写配置',
  submitted: '已提交，等待 Agent 处理',
  running: 'Agent 正在处理…',
  done: '已完成',
  failed: '处理失败',
  expired: '已过期',
  cancelled: '已取消',
}
const statusText = computed(() => STATE_TEXT[state.value] || '待填写配置')

const responseValues = computed(() => asRecord(asRecord(props.block && props.block.response).values))
const selectedTemplateName = computed(() => {
  const id = asString(responseValues.value.templateId).trim()
  if (!id) return ''
  const found = allTemplates.value.find((t) => t.id === id)
  return found ? found.name : id
})
const fieldCount = computed(() => Object.keys(asRecord(responseValues.value.fields)).length)
const extraInfo = computed(() => {
  const parts: string[] = []
  if (selectedTemplateName.value) parts.push(`模板：${selectedTemplateName.value}`)
  if (fieldCount.value > 0) parts.push(`已填 ${fieldCount.value} 项`)
  return parts.join(' · ')
})

const openLabel = computed(() => {
  switch (state.value) {
    case 'pending':
      return asString(payload.value.entryLabel).trim() || '打开配置'
    case 'submitted':
      return '查看已提交配置'
    case 'running':
      return '查看状态'
    default:
      return '查看配置'
  }
})

function onOpen(): void {
  emit('action', { key: 'open-drawer', label: openLabel.value, kind: 'open_panel' })
}
</script>

<template>
  <BlockShell :block="shellBlock">
    <div class="cfg-card" data-config-drawer-card data-config-drawer-inline>
      <ol v-if="steps.length" class="cfg-card__steps" aria-label="配置步骤" data-config-drawer-card-steps>
        <li v-for="(title, i) in steps" :key="i" class="cfg-card__step">
          <span class="cfg-card__step-num" aria-hidden="true">{{ i + 1 }}</span>
          <span class="cfg-card__step-title">{{ title }}</span>
          <svg
            v-if="i < steps.length - 1"
            class="cfg-card__step-arrow"
            viewBox="0 0 24 24"
            width="14"
            height="14"
            aria-hidden="true"
            focusable="false"
          >
            <path d="M9 6l6 6-6 6" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />
          </svg>
        </li>
      </ol>

      <div v-if="templates.length" class="cfg-card__tpls" data-config-drawer-card-templates>
        <div
          v-for="tpl in templates"
          :key="tpl.id"
          class="cfg-card__tpl"
          data-config-drawer-card-template
          :data-template-id="tpl.id"
        >
          <div class="cfg-card__tpl-thumb">
            <img
              v-if="tpl.previewUrl && !previewFailed.has(tpl.id)"
              class="cfg-card__tpl-img"
              :src="tpl.previewUrl"
              :alt="tpl.name + ' 预览图'"
              loading="lazy"
              decoding="async"
              @error="onPreviewError(tpl.id)"
            />
            <div v-else class="cfg-card__tpl-empty" aria-hidden="true">
              <svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true" focusable="false">
                <rect x="3" y="4" width="18" height="16" rx="2.5" fill="none" stroke="currentColor" stroke-width="1.6" />
                <circle cx="8.5" cy="9.5" r="1.5" fill="currentColor" />
                <path d="M4 17l5-4.5 3.2 2.8L16 11l4 4.6" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" />
              </svg>
            </div>
          </div>
          <span class="cfg-card__tpl-name" :title="tpl.name">{{ tpl.name }}</span>
        </div>
      </div>

      <div class="cfg-card__meta">
        <span class="cfg-card__status" data-config-drawer-card-status>{{ statusText }}</span>
        <span v-if="extraInfo" class="cfg-card__extra" data-config-drawer-card-extra>{{ extraInfo }}</span>
      </div>
    </div>

    <template #footer>
      <button
        type="button"
        class="movo-block-btn movo-block-btn--primary cfg-card__open"
        data-config-drawer-open
        @click="onOpen"
      >{{ openLabel }}</button>
    </template>
  </BlockShell>
</template>

<style scoped>
.cfg-card {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}
.cfg-card__steps {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 8px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.cfg-card__step {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  font-size: 13px;
  font-weight: 600;
  line-height: 1.5;
  color: var(--m-text, #111827);
}
.cfg-card__step-num {
  flex: none;
  width: 20px;
  height: 20px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 999px;
  background: var(--m-primary-soft, rgba(37, 99, 235, 0.1));
  color: var(--m-primary, #2563eb);
  font-size: 11.5px;
  font-weight: 700;
  line-height: 1;
}
.cfg-card__step-arrow {
  flex: none;
  margin: 0 2px;
  color: var(--m-muted, #6b7280);
  opacity: 0.7;
}
.cfg-card__tpls {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 120px));
  gap: 10px;
}
.cfg-card__tpl {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
}
.cfg-card__tpl-thumb {
  width: 100%;
  aspect-ratio: 4 / 3;
  overflow: hidden;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 8px;
  background: var(--m-bg-soft, #f3f4f6);
}
.cfg-card__tpl-img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.cfg-card__tpl-empty {
  width: 100%;
  height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--m-muted, #6b7280);
}
.cfg-card__tpl-name {
  font-size: 12px;
  line-height: 1.45;
  color: var(--m-text, #111827);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.cfg-card__meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 10px;
  font-size: 12.5px;
  line-height: 1.5;
  color: var(--m-muted, #6b7280);
}
.cfg-card__status { font-weight: 500; }
.cfg-card__extra { min-width: 0; overflow-wrap: anywhere; }
.cfg-card__open { min-width: 108px; }
</style>
