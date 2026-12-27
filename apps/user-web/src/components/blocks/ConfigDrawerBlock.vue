<script setup lang="ts">
/**
 * ConfigDrawerBlock — compact inline card for the `config-drawer` block.
 * Rendered by BlockRenderer in the gallery / any non-chat surface. In chat the
 * block is filtered out of the inline list and only lives in the top-right
 * trigger + drawer (ConfigDrawer); this card never opens the drawer itself.
 */
import { computed } from 'vue'
import type { BlockEnvelope } from '../../blocks/types'
import { asArray, asRecord, asString, isRecord } from './blockForm'
import BlockShell from './BlockShell.vue'

const props = defineProps<{ block: BlockEnvelope }>()

const payload = computed(() => asRecord(props.block && props.block.payload))
const entryLabel = computed(() =>
  asString(payload.value.entryLabel).trim() || asString(props.block && props.block.meta && props.block.meta.title).trim() || '配置',
)
const steps = computed(() =>
  asArray(payload.value.steps)
    .filter(isRecord)
    .map((s, i) => asString(s.title).trim() || (i === 0 ? '选择模板' : '确认配置信息')),
)
const stepSummary = computed(() => steps.value.map((title, i) => `${i + 1} ${title}`).join(' → '))
</script>

<template>
  <BlockShell :block="block">
    <div class="cfg-inline" data-config-drawer-inline>
      <div class="cfg-inline__row">
        <span class="cfg-inline__entry">
          <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true" focusable="false">
            <path d="M4 7h10M18 7h2M4 17h2M10 17h10M4 12h6M14 12h6" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" />
            <circle cx="16" cy="7" r="2" fill="none" stroke="currentColor" stroke-width="1.8" />
            <circle cx="12" cy="12" r="2" fill="none" stroke="currentColor" stroke-width="1.8" />
            <circle cx="8" cy="17" r="2" fill="none" stroke="currentColor" stroke-width="1.8" />
          </svg>
          <span>{{ entryLabel }}</span>
        </span>
        <span class="cfg-inline__steps">{{ steps.length }} 步配置</span>
      </div>
      <div v-if="steps.length" class="cfg-inline__flow">{{ stepSummary }}</div>
      <p class="cfg-inline__hint">点击页面右上角入口可打开配置抽屉</p>
    </div>
  </BlockShell>
</template>

<style scoped>
.cfg-inline { display: flex; flex-direction: column; gap: 8px; }
.cfg-inline__row { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
.cfg-inline__entry { display: inline-flex; align-items: center; gap: 6px; padding: 4px 11px; border-radius: 999px; background: var(--m-primary-soft, rgba(37, 99, 235, 0.09)); color: var(--m-primary, #2563eb); font-size: 12.5px; font-weight: 600; line-height: 1.5; }
.cfg-inline__steps { padding: 3px 9px; border-radius: 999px; background: var(--m-bg-soft, #f3f4f6); color: var(--m-muted, #6b7280); font-size: 12px; line-height: 1.5; }
.cfg-inline__flow { font-size: 13px; font-weight: 500; line-height: 1.6; color: var(--m-text, #111827); }
.cfg-inline__hint { margin: 0; font-size: 12.5px; line-height: 1.6; color: var(--m-muted, #6b7280); }
</style>
