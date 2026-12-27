<script setup lang="ts">
import { computed, ref, useId, watch } from 'vue'
import type { BlockAction, BlockEnvelope, BlockSubmit } from '../../blocks/types'
import BlockShell from './BlockShell.vue'
import {
  asArray,
  asRecord,
  asText,
  formatBytes,
  isHttpUrl,
  splitParagraphs,
  toVersionNumber,
} from './contentBlockHelpers'

const props = defineProps<{ block: BlockEnvelope }>()

const emit = defineEmits<{
  (e: 'action', action: BlockAction): void
  (e: 'submit', payload: BlockSubmit): void
}>()

const payload = computed(() => asRecord(props.block && props.block.payload))
const meta = computed(() => asRecord(props.block && props.block.meta))
const blockType = computed(() => asText(props.block && props.block.type))

// ---------------- image ----------------
const rawSrc = computed(() => asText(payload.value.src).trim())
/** 仅允许 http/https 绝对地址；javascript: / data: / 相对路径一律不渲染 img。 */
const safeSrc = computed(() => (isHttpUrl(rawSrc.value) ? rawSrc.value : ''))
const imageFailed = ref(false)
watch(safeSrc, () => {
  imageFailed.value = false
})
const imageAlt = computed(
  () => asText(payload.value.alt).trim() || asText(meta.value.title).trim() || '图片',
)
const imageCaption = computed(() => asText(payload.value.caption).trim())

// ---------------- file ----------------
const fileName = computed(() => asText(payload.value.name).trim() || '未命名文件')
const fileKind = computed(() => asText(payload.value.kind).trim())
const fileExt = computed(() => {
  const name = fileName.value
  const dot = name.lastIndexOf('.')
  if (dot > 0 && dot < name.length - 1) return name.slice(dot + 1).toUpperCase().slice(0, 5)
  return ''
})
const fileTypeLabel = computed(() => (fileKind.value || fileExt.value || '文件').toUpperCase().slice(0, 10))
const fileTone = computed(() => {
  const probe = (fileKind.value + ' ' + fileExt.value).toLowerCase()
  if (probe.indexOf('pdf') >= 0) return 'danger'
  if (
    probe.indexOf('doc') >= 0 ||
    probe.indexOf('word') >= 0 ||
    probe.indexOf('rtf') >= 0 ||
    probe.indexOf('txt') >= 0 ||
    probe.indexOf('md') >= 0
  ) return 'primary'
  if (probe.indexOf('xls') >= 0 || probe.indexOf('csv') >= 0 || probe.indexOf('sheet') >= 0) return 'positive'
  if (probe.indexOf('ppt') >= 0 || probe.indexOf('slide') >= 0) return 'warning'
  return 'neutral'
})
const fileSize = computed(() => {
  const formatted = formatBytes(payload.value.size)
  return formatted || asText(payload.value.size).trim()
})
const fileSummary = computed(() => asText(payload.value.summary).trim())
const fileArtifactId = computed(() => asText(payload.value.artifactId).trim())
const fileUrl = computed(() => {
  const raw = asText(payload.value.url).trim()
  return isHttpUrl(raw) ? raw : ''
})
const fileVersion = computed(() => toVersionNumber(payload.value.version))

const fileOpenAction = computed<BlockAction | null>(() => {
  if (fileArtifactId.value) {
    const action: BlockAction = {
      key: 'open',
      label: '打开',
      kind: 'open_artifact',
      artifactId: fileArtifactId.value,
      style: 'primary',
    }
    if (fileVersion.value !== undefined) action.version = fileVersion.value
    return action
  }
  if (fileUrl.value) {
    return { key: 'open', label: '打开', kind: 'open_url', url: fileUrl.value, style: 'primary' }
  }
  return null
})

function openFile(): void {
  if (fileOpenAction.value) emit('action', fileOpenAction.value)
}

// ---------------- tabs ----------------
interface TabItem {
  label: string
  content: string
}

const tabs = computed<TabItem[]>(() =>
  asArray(payload.value.tabs).map((raw, index) => {
    const tab = asRecord(raw)
    return {
      label: asText(tab.label).trim() || '标签 ' + (index + 1),
      content: asText(tab.content),
    }
  }),
)
const activeTab = ref(0)
const uid = useId()
const tabRefs: Array<HTMLButtonElement | null> = []

function clampTab(): void {
  const raw = payload.value.defaultTab
  const numeric = typeof raw === 'number' ? raw : typeof raw === 'string' && raw.trim() !== '' ? Number(raw) : NaN
  const maxIndex = Math.max(tabs.value.length - 1, 0)
  activeTab.value = Number.isFinite(numeric) ? Math.min(Math.max(Math.trunc(numeric), 0), maxIndex) : 0
}
watch(tabs, clampTab, { immediate: true })

const activeTabData = computed<TabItem>(() => tabs.value[activeTab.value] || { label: '', content: '' })
const activeTabParagraphs = computed(() => splitParagraphs(activeTabData.value.content))

function setTabRef(el: any, index: number): void {
  tabRefs[index] = (el as HTMLButtonElement | null) || null
}

function selectTab(index: number): void {
  activeTab.value = Math.min(Math.max(index, 0), Math.max(tabs.value.length - 1, 0))
}

function onTabKeydown(event: KeyboardEvent, index: number): void {
  const total = tabs.value.length
  if (!total) return
  let next = -1
  if (event.key === 'ArrowRight') next = (index + 1) % total
  else if (event.key === 'ArrowLeft') next = (index - 1 + total) % total
  else if (event.key === 'Home') next = 0
  else if (event.key === 'End') next = total - 1
  if (next < 0) return
  event.preventDefault()
  activeTab.value = next
  const el = tabRefs[next]
  if (el && typeof el.focus === 'function') el.focus()
}
</script>

<template>
  <BlockShell :block="block">
    <!-- image -->
    <div v-if="blockType === 'image'" class="blk-image">
      <img
        v-if="safeSrc && !imageFailed"
        class="blk-image__img"
        :src="safeSrc"
        :alt="imageAlt"
        loading="lazy"
        decoding="async"
        @error="imageFailed = true"
      />
      <div
        v-else
        class="blk-image__placeholder"
        role="img"
        :aria-label="imageFailed ? '图片加载失败' : '图片不可用'"
      >
        <svg class="blk-image__icon" viewBox="0 0 24 24" width="28" height="28" aria-hidden="true" focusable="false">
          <rect x="3" y="4" width="18" height="16" rx="2.5" fill="none" stroke="currentColor" stroke-width="1.6" />
          <circle cx="8.5" cy="9.5" r="1.5" fill="currentColor" />
          <path d="M4 17l5-4.5 3.2 2.8L16 11l4 4.6" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" />
        </svg>
        <span>{{ imageFailed ? '图片加载失败' : '图片不可用' }}</span>
      </div>
      <p v-if="imageCaption" class="blk-image__caption">{{ imageCaption }}</p>
    </div>

    <!-- file -->
    <div v-else-if="blockType === 'file'" class="blk-file">
      <div class="blk-file__row">
        <span class="blk-file__icon" :class="'blk-file__icon--' + fileTone" aria-hidden="true">
          <svg viewBox="0 0 24 24" width="22" height="22" focusable="false">
            <path d="M6 2.5h7.5L19 8v13.5H6z" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" />
            <path d="M13.5 2.5V8H19" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" />
          </svg>
        </span>
        <div class="blk-file__info">
          <div class="blk-file__name">{{ fileName }}</div>
          <div class="blk-file__meta">
            <span class="blk-file__type">{{ fileTypeLabel }}</span>
            <span v-if="fileSize" class="blk-file__size">{{ fileSize }}</span>
            <span v-if="fileVersion !== undefined" class="blk-file__version">v{{ fileVersion }}</span>
          </div>
          <p v-if="fileSummary" class="blk-file__summary">{{ fileSummary }}</p>
        </div>
      </div>
    </div>

    <!-- tabs -->
    <div v-else-if="blockType === 'tabs'" class="blk-tabs">
      <template v-if="tabs.length">
        <div class="blk-tabs__list" role="tablist" aria-label="标签页">
          <button
            v-for="(tab, i) in tabs"
            :key="i"
            :ref="(el) => setTabRef(el, i)"
            type="button"
            role="tab"
            class="blk-tabs__tab"
            :class="{ 'is-active': activeTab === i }"
            :id="'blk-tab-' + uid + '-' + i"
            :aria-selected="activeTab === i ? 'true' : 'false'"
            :aria-controls="'blk-tabpanel-' + uid + '-' + i"
            :tabindex="activeTab === i ? 0 : -1"
            @click="selectTab(i)"
            @keydown="onTabKeydown($event, i)"
          >{{ tab.label }}</button>
        </div>
        <div
          class="blk-tabs__panel"
          role="tabpanel"
          :id="'blk-tabpanel-' + uid + '-' + activeTab"
          :aria-labelledby="'blk-tab-' + uid + '-' + activeTab"
          tabindex="0"
        >
          <template v-if="activeTabParagraphs.length">
            <p v-for="(para, pi) in activeTabParagraphs" :key="pi" class="blk-tabs__p">{{ para }}</p>
          </template>
          <p v-else class="blk-empty">暂无内容</p>
        </div>
      </template>
      <p v-else class="blk-empty">暂无内容</p>
    </div>

    <p v-else class="blk-empty">暂不支持的内容</p>

    <template v-if="blockType === 'file' && fileOpenAction" #footer>
      <div class="blk-actions">
        <button type="button" class="blk-btn blk-btn--primary" @click="openFile">打开</button>
      </div>
    </template>
  </BlockShell>
</template>

<style scoped>
.blk-empty {
  margin: 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--m-muted, #6b7280);
}

/* ---------- image ---------- */
.blk-image {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.blk-image__img {
  display: block;
  max-width: 100%;
  max-height: 520px;
  height: auto;
  border-radius: 8px;
  border: 1px solid var(--m-border, #e5e7eb);
  background: var(--m-bg-soft, #f9fafb);
  object-fit: contain;
}
.blk-image__placeholder {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-height: 120px;
  padding: 20px 12px;
  border: 1px dashed var(--m-border, #e5e7eb);
  border-radius: 8px;
  background: var(--m-bg-soft, #f9fafb);
  color: var(--m-muted, #6b7280);
  font-size: 13px;
}
.blk-image__icon {
  color: var(--m-muted, #6b7280);
  opacity: 0.7;
}
.blk-image__caption {
  margin: 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--m-muted, #6b7280);
  overflow-wrap: anywhere;
}

/* ---------- file ---------- */
.blk-file__row {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding: 10px 12px;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 10px;
  background: var(--m-bg, #fff);
}
.blk-file__icon {
  flex: 0 0 auto;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 38px;
  height: 38px;
  border-radius: 8px;
  background: var(--m-bg-soft, #f3f4f6);
  color: var(--m-muted, #6b7280);
}
.blk-file__icon--danger {
  color: var(--m-danger, #dc2626);
  background: var(--m-danger-soft, #fef2f2);
}
.blk-file__icon--primary {
  color: var(--m-primary, #2563eb);
  background: var(--m-primary-soft, #eff6ff);
}
.blk-file__icon--positive {
  color: var(--m-positive, #15803d);
  background: var(--m-positive-soft, #f0fdf4);
}
.blk-file__icon--warning {
  color: var(--m-warning, #b45309);
  background: var(--m-warning-soft, #fffbeb);
}
.blk-file__info {
  flex: 1 1 auto;
  min-width: 0;
}
.blk-file__name {
  font-size: 14px;
  font-weight: 600;
  line-height: 1.5;
  color: var(--m-text, #111827);
  overflow-wrap: anywhere;
}
.blk-file__meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-top: 3px;
  font-size: 12px;
  color: var(--m-muted, #6b7280);
}
.blk-file__type {
  display: inline-block;
  padding: 0 6px;
  border-radius: 4px;
  background: var(--m-bg-soft, #f3f4f6);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.02em;
  line-height: 1.6;
}
.blk-file__size,
.blk-file__version {
  font-variant-numeric: tabular-nums;
}
.blk-file__summary {
  margin: 5px 0 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--m-muted, #6b7280);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

/* ---------- tabs ---------- */
.blk-tabs__list {
  display: flex;
  gap: 2px;
  overflow-x: auto;
  margin-bottom: 10px;
  border-bottom: 1px solid var(--m-border, #e5e7eb);
}
.blk-tabs__tab {
  flex: 0 0 auto;
  appearance: none;
  border: none;
  border-bottom: 2px solid transparent;
  border-radius: 6px 6px 0 0;
  background: transparent;
  padding: 7px 12px;
  margin-bottom: -1px;
  font-size: 13px;
  line-height: 1.5;
  color: var(--m-muted, #6b7280);
  cursor: pointer;
  white-space: nowrap;
}
.blk-tabs__tab:hover {
  color: var(--m-text, #111827);
  background: var(--m-bg-soft, #f9fafb);
}
.blk-tabs__tab.is-active {
  color: var(--m-primary, #2563eb);
  border-bottom-color: var(--m-primary, #2563eb);
  font-weight: 600;
}
.blk-tabs__tab:focus-visible {
  outline: 2px solid var(--m-primary, #2563eb);
  outline-offset: -2px;
}
.blk-tabs__panel {
  min-height: 20px;
}
.blk-tabs__panel:focus-visible {
  outline: 2px solid var(--m-primary, #2563eb);
  outline-offset: 2px;
  border-radius: 4px;
}
.blk-tabs__p {
  margin: 0 0 8px;
  font-size: 14px;
  line-height: 1.7;
  color: var(--m-text, #111827);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.blk-tabs__p:last-child {
  margin-bottom: 0;
}

/* ---------- footer buttons ---------- */
.blk-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 8px;
}
.blk-btn {
  appearance: none;
  border: 1px solid var(--m-border, #e5e7eb);
  background: var(--m-bg, #fff);
  color: var(--m-text, #111827);
  font-size: 13px;
  line-height: 1.4;
  font-weight: 500;
  padding: 6px 12px;
  border-radius: 8px;
  cursor: pointer;
  transition: border-color 0.15s ease, color 0.15s ease, background-color 0.15s ease;
}
.blk-btn:hover {
  border-color: var(--m-primary, #2563eb);
  color: var(--m-primary, #2563eb);
}
.blk-btn--primary {
  background: var(--m-primary, #2563eb);
  border-color: var(--m-primary, #2563eb);
  color: #fff;
}
.blk-btn--primary:hover {
  color: #fff;
  filter: brightness(1.05);
}
.blk-btn--danger {
  color: var(--m-danger, #dc2626);
  border-color: var(--m-danger, #dc2626);
}
.blk-btn:focus-visible {
  outline: 2px solid var(--m-primary, #2563eb);
  outline-offset: 2px;
}
.blk-btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}
</style>
