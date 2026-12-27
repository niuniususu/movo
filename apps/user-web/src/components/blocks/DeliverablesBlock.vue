<script setup lang="ts">
import { computed } from 'vue'
import type { BlockAction, BlockEnvelope, BlockSubmit } from '../../blocks/types'
import BlockShell from './BlockShell.vue'
import BlockStateBadge from './BlockStateBadge.vue'
import {
  asArray,
  asRecord,
  asString,
  deliverableKindLabel,
  formatLabel,
  isRecord,
} from './blockForm'

const props = defineProps<{ block: BlockEnvelope }>()

const emit = defineEmits<{
  (e: 'action', action: BlockAction): void
  (e: 'submit', payload: BlockSubmit): void
}>()

const payload = computed<Record<string, any>>(() => asRecord(props.block.payload))

interface DeliverableFormat {
  raw: string
  label: string
  key: string
}

interface DeliverableItem {
  index: number
  artifactId: string
  title: string
  kindText: string
  versionText: string
  versionNumber: number | null
  state: string
  summary: string
  formats: DeliverableFormat[]
}

const items = computed<DeliverableItem[]>(() =>
  asArray(payload.value.items)
    .filter(isRecord)
    .map((it, i) => {
      const rawFormats = asArray(it.formats)
        .map((f) => asString(f).trim())
        .filter((f) => f !== '')
      const version = it.version
      let versionText = ''
      let versionNumber: number | null = null
      if (typeof version === 'number' && Number.isFinite(version)) {
        versionNumber = version
        versionText = 'v' + version
      } else if (typeof version === 'string' && version.trim() !== '') {
        versionText = version.trim().startsWith('v') ? version.trim() : 'v' + version.trim()
      }
      return {
        index: i,
        artifactId: asString(it.artifactId).trim(),
        title: asString(it.title) || '未命名交付物',
        kindText: deliverableKindLabel(it.kind),
        versionText,
        versionNumber,
        state: asString(it.state) || asString(props.block.state),
        summary: asString(it.summary),
        formats: rawFormats.map((f, fi) => ({ raw: f, label: formatLabel(f), key: 'fmt_' + fi })),
      }
    }),
)

function openItem(item: DeliverableItem) {
  if (!item.artifactId) return
  const action: BlockAction = {
    key: 'open_artifact',
    label: '打开文档',
    kind: 'open_artifact',
    artifactId: item.artifactId,
  }
  if (item.versionNumber !== null) action.version = item.versionNumber
  emit('action', action)
}

function exportItem(item: DeliverableItem, fmt: DeliverableFormat) {
  if (!item.artifactId) return
  const action: BlockAction = {
    key: 'export_' + item.index + '_' + fmt.raw,
    label: '导出 ' + fmt.label,
    kind: 'export_artifact',
    artifactId: item.artifactId,
    format: fmt.raw,
  }
  if (item.versionNumber !== null) action.version = item.versionNumber
  emit('action', action)
}
</script>

<template>
  <BlockShell :block="block">
    <div class="db">
      <p v-if="!items.length" class="db-empty">暂无交付物。</p>
      <ul v-else class="db-list">
        <li v-for="item in items" :key="item.index" class="db-item">
          <div class="db-item__main">
            <div class="db-item__head">
              <h4 class="db-item__title">{{ item.title }}</h4>
              <BlockStateBadge v-if="item.state" :state="item.state" />
            </div>
            <div v-if="item.kindText || item.versionText" class="db-item__meta">
              <span v-if="item.kindText" class="db-tag db-tag--kind">{{ item.kindText }}</span>
              <span v-if="item.versionText" class="db-version">{{ item.versionText }}</span>
            </div>
            <p v-if="item.summary" class="db-item__summary">{{ item.summary }}</p>
            <div v-if="item.formats.length" class="db-item__formats">
              <span class="db-formats__label">导出格式</span>
              <template v-if="item.artifactId">
                <button
                  v-for="fmt in item.formats"
                  :key="fmt.key"
                  type="button"
                  class="db-format-btn"
                  :title="'导出为 ' + fmt.label"
                  @click="exportItem(item, fmt)"
                >{{ fmt.label }}</button>
              </template>
              <template v-else>
                <span v-for="fmt in item.formats" :key="fmt.key" class="db-format-tag">{{ fmt.label }}</span>
              </template>
            </div>
          </div>
          <div v-if="item.artifactId" class="db-item__side">
            <button type="button" class="db-open" @click="openItem(item)">打开文档</button>
          </div>
        </li>
      </ul>
    </div>
  </BlockShell>
</template>

<style scoped>
.db {
  font-size: 14px;
  line-height: 1.55;
  color: var(--m-text, #111827);
}
.db-empty {
  margin: 0;
  font-size: 13px;
  color: var(--m-muted, #6b7280);
}
.db-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.db-item {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding: 12px;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 12px;
  background: var(--m-bg, #fff);
}
.db-item__main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.db-item__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 6px 8px;
}
.db-item__title {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  line-height: 1.45;
  word-break: break-word;
}
.db-item__meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}
.db-tag {
  display: inline-flex;
  align-items: center;
  padding: 1px 8px;
  border-radius: 999px;
  font-size: 12px;
  line-height: 1.6;
}
.db-tag--kind {
  color: var(--m-primary, #1d4ed8);
  background: var(--m-primary-soft, #eff6ff);
}
.db-version {
  font-size: 12px;
  color: var(--m-muted, #6b7280);
  font-variant-numeric: tabular-nums;
}
.db-item__summary {
  margin: 0;
  font-size: 13px;
  line-height: 1.55;
  color: var(--m-muted, #6b7280);
  white-space: pre-wrap;
  word-break: break-word;
}
.db-item__formats {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}
.db-formats__label {
  margin-right: 2px;
  font-size: 12px;
  color: var(--m-muted, #6b7280);
}
.db-format-btn,
.db-format-tag {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border-radius: 6px;
  font-size: 12px;
  line-height: 1.6;
  font-family: inherit;
  border: 1px solid var(--m-border, #e5e7eb);
  background: var(--m-bg-subtle, #f9fafb);
  color: var(--m-text, #374151);
}
.db-format-btn {
  cursor: pointer;
  transition: border-color 0.15s, color 0.15s, background 0.15s;
}
.db-format-btn:hover {
  border-color: var(--m-primary, #2563eb);
  color: var(--m-primary, #1d4ed8);
  background: var(--m-primary-soft, #eff6ff);
}
.db-format-btn:focus-visible,
.db-open:focus-visible {
  outline: 2px solid var(--m-primary, #2563eb);
  outline-offset: 2px;
}
.db-item__side {
  flex: none;
  display: flex;
  align-items: center;
}
.db-open {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-height: 34px;
  padding: 6px 14px;
  font-size: 13px;
  font-weight: 500;
  font-family: inherit;
  line-height: 1.4;
  white-space: nowrap;
  border-radius: 9px;
  border: 1px solid var(--m-primary, #2563eb);
  background: var(--m-primary, #2563eb);
  color: #fff;
  cursor: pointer;
}
.db-open:hover {
  background: var(--m-primary-hover, #1d4ed8);
  border-color: var(--m-primary-hover, #1d4ed8);
}
@media (max-width: 520px) {
  .db-item {
    flex-direction: column;
  }
  .db-item__side {
    width: 100%;
  }
  .db-open {
    width: 100%;
  }
}
</style>
