<script setup lang="ts">
/**
 * ConfigDrawerBlock — inline reference card for the `config-drawer` block.
 *
 * The real configuration (templates, fields, options and the submitted summary)
 * lives in the right-side ConfigDrawer. The conversation card stays deliberately
 * small: it only shows the flow steps and one primary button that opens the
 * drawer. It works in every state: pending opens the form, submitted/done opens
 * the saved values in edit mode so the user can change and resubmit them.
 */
import { computed } from 'vue'
import type { BlockAction, BlockEnvelope } from '../../blocks/types'
import { asArray, asRecord, asString, isRecord } from './blockForm'
import { assessConfigPresentation } from '../../blocks/configPresentation'
import BlockShell from './BlockShell.vue'

const props = defineProps<{ block: BlockEnvelope }>()

const emit = defineEmits<{
  (e: 'action', action: BlockAction): void
}>()

const meta = computed(() => asRecord(props.block && props.block.meta))
const payload = computed(() => asRecord(props.block && props.block.payload))
const presentation = computed(() => assessConfigPresentation(payload.value))
const itemLabels = computed(() => {
  const labels = [
    ...presentation.value.optionFields.map((f) => f.label),
    ...presentation.value.formFields.map((f) => f.label),
  ].filter(Boolean)
  if (labels.length <= 6) return labels.join('、')
  return labels.slice(0, 6).join('、') + ' 等'
})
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

const openLabel = computed(() => {
  switch (state.value) {
    case 'pending':
      return '打开配置'
    case 'submitted':
    case 'done':
      return '修改配置'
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
      <p v-if="presentation.items" class="cfg-card__meta" data-config-drawer-meta>
        共 {{ presentation.items }} 个配置项<span v-if="itemLabels">：{{ itemLabels }}</span>
      </p>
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
  gap: 8px;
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
.cfg-card__meta {
  margin: 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--m-muted, #6b7280);
  overflow-wrap: anywhere;
}
.cfg-card__open { min-width: 108px; }
</style>
