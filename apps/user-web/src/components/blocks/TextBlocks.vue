<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import type { BlockAction, BlockEnvelope, BlockSubmit } from '../../blocks/types'
import BlockShell from './BlockShell.vue'
import { asRecord, asText, parseMarkdown, splitParagraphs } from './contentBlockHelpers'

const props = defineProps<{ block: BlockEnvelope }>()

defineEmits<{
  (e: 'action', action: BlockAction): void
  (e: 'submit', payload: BlockSubmit): void
}>()

const payload = computed(() => asRecord(props.block && props.block.payload))
const blockType = computed(() => asText(props.block && props.block.type))

// ---------------- markdown ----------------
const mdBlocks = computed(() => parseMarkdown(payload.value.text))

// ---------------- code ----------------
const codeText = computed(() => asText(payload.value.code))
const codeFilename = computed(() => asText(payload.value.filename).trim())
const codeLanguage = computed(() => asText(payload.value.language).trim())
const copyState = ref<'idle' | 'copied' | 'failed'>('idle')
let copyTimer: ReturnType<typeof setTimeout> | undefined

async function copyCode(): Promise<void> {
  if (!codeText.value) return
  try {
    if (typeof navigator === 'undefined' || !navigator.clipboard || typeof navigator.clipboard.writeText !== 'function') {
      throw new Error('clipboard unavailable')
    }
    await navigator.clipboard.writeText(codeText.value)
    copyState.value = 'copied'
  } catch {
    copyState.value = 'failed'
  }
  if (copyTimer) clearTimeout(copyTimer)
  copyTimer = setTimeout(() => {
    copyState.value = 'idle'
  }, 2000)
}

const copyLabel = computed(() => {
  if (copyState.value === 'copied') return '已复制'
  if (copyState.value === 'failed') return '复制失败'
  return '复制'
})

onBeforeUnmount(() => {
  if (copyTimer) clearTimeout(copyTimer)
})

// ---------------- collapse ----------------
const collapseOpen = ref(payload.value.open === true)
watch(
  () => [props.block && props.block.id, payload.value.open],
  () => {
    collapseOpen.value = payload.value.open === true
  },
)
const collapseSummary = computed(() => asText(payload.value.summary).trim() || '展开详情')
const collapseParagraphs = computed(() => splitParagraphs(payload.value.content))

function onCollapseToggle(event: Event): void {
  const target = event && event.target ? (event.target as HTMLDetailsElement) : null
  if (target) collapseOpen.value = !!target.open
}
</script>

<template>
  <BlockShell :block="block">
    <!-- markdown：只构造文本/元素节点，绝不注入 HTML -->
    <div v-if="blockType === 'markdown'" class="blk-markdown">
      <template v-if="mdBlocks.length">
        <template v-for="(md, mi) in mdBlocks" :key="mi">
          <h3 v-if="md.kind === 'heading'" class="md-h" :class="'md-h--' + (md.level || 1)">
            <template v-for="(seg, si) in md.segments || []" :key="si">
              <strong v-if="seg.type === 'bold'" class="md-strong">{{ seg.text }}</strong>
              <code v-else-if="seg.type === 'code'" class="md-code">{{ seg.text }}</code>
              <template v-else>{{ seg.text }}</template>
            </template>
          </h3>
          <div v-else-if="md.kind === 'list'" class="md-list" role="list">
            <div v-for="(item, li) in md.items || []" :key="li" class="md-li" role="listitem">
              <span class="md-li__marker" aria-hidden="true">{{ item.marker }}</span>
              <span class="md-li__body">
                <template v-for="(seg, si) in item.segments" :key="si">
                  <strong v-if="seg.type === 'bold'" class="md-strong">{{ seg.text }}</strong>
                  <code v-else-if="seg.type === 'code'" class="md-code">{{ seg.text }}</code>
                  <template v-else>{{ seg.text }}</template>
                </template>
              </span>
            </div>
          </div>
          <p v-else class="md-p">
            <template v-for="(seg, si) in md.segments || []" :key="si">
              <strong v-if="seg.type === 'bold'" class="md-strong">{{ seg.text }}</strong>
              <code v-else-if="seg.type === 'code'" class="md-code">{{ seg.text }}</code>
              <template v-else>{{ seg.text }}</template>
            </template>
          </p>
        </template>
      </template>
      <p v-else class="blk-empty">暂无内容</p>
    </div>

    <!-- code -->
    <div v-else-if="blockType === 'code'" class="blk-code">
      <div class="blk-code__bar">
        <div class="blk-code__meta">
          <span v-if="codeFilename" class="blk-code__filename">{{ codeFilename }}</span>
          <span v-if="codeLanguage" class="blk-code__lang">{{ codeLanguage }}</span>
          <span v-if="!codeFilename && !codeLanguage" class="blk-code__lang">代码</span>
        </div>
        <button type="button" class="blk-code__copy" :disabled="!codeText" @click="copyCode">{{ copyLabel }}</button>
      </div>
      <pre v-if="codeText" class="blk-code__pre"><code>{{ codeText }}</code></pre>
      <p v-else class="blk-empty blk-code__empty">暂无代码</p>
      <span class="blk-sr-only" role="status" aria-live="polite">{{ copyState === 'idle' ? '' : copyLabel }}</span>
    </div>

    <!-- collapse -->
    <details v-else-if="blockType === 'collapse'" class="blk-collapse" :open="collapseOpen" @toggle="onCollapseToggle">
      <summary class="blk-collapse__summary">{{ collapseSummary }}</summary>
      <div class="blk-collapse__content">
        <template v-if="collapseParagraphs.length">
          <p v-for="(para, pi) in collapseParagraphs" :key="pi" class="blk-collapse__p">{{ para }}</p>
        </template>
        <p v-else class="blk-empty">暂无内容</p>
      </div>
    </details>

    <p v-else class="blk-empty">暂不支持的内容</p>
  </BlockShell>
</template>

<style scoped>
.blk-markdown {
  color: var(--m-text, #111827);
  font-size: 14px;
  line-height: 1.7;
  word-break: break-word;
}
.md-h {
  margin: 14px 0 6px;
  font-weight: 600;
  line-height: 1.4;
  color: var(--m-text, #111827);
}
.md-h:first-child {
  margin-top: 0;
}
.md-h--1 { font-size: 18px; }
.md-h--2 { font-size: 16px; }
.md-h--3 { font-size: 15px; }
.md-h--4,
.md-h--5,
.md-h--6 { font-size: 14px; }
.md-p {
  margin: 0 0 8px;
  white-space: pre-wrap;
}
.md-p:last-child { margin-bottom: 0; }
.md-strong { font-weight: 600; }
.md-code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, 'Liberation Mono', monospace;
  font-size: 0.9em;
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--m-bg-soft, #f3f4f6);
  color: var(--m-text, #111827);
}
.md-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin: 0 0 8px;
}
.md-li {
  display: flex;
  align-items: flex-start;
  gap: 8px;
}
.md-li__marker {
  flex: 0 0 auto;
  min-width: 18px;
  color: var(--m-muted, #6b7280);
  font-variant-numeric: tabular-nums;
}
.md-li__body {
  flex: 1 1 auto;
  min-width: 0;
  white-space: pre-wrap;
}

.blk-code {
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 10px;
  overflow: hidden;
  background: var(--m-bg, #fff);
}
.blk-code__bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 10px;
  background: var(--m-bg-soft, #f9fafb);
  border-bottom: 1px solid var(--m-border, #e5e7eb);
}
.blk-code__meta {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.blk-code__filename {
  font-size: 12px;
  font-weight: 600;
  color: var(--m-text, #111827);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.blk-code__lang {
  flex: 0 0 auto;
  font-size: 11px;
  line-height: 1.5;
  padding: 1px 6px;
  border-radius: 999px;
  color: var(--m-muted, #6b7280);
  background: var(--m-bg, #fff);
  border: 1px solid var(--m-border, #e5e7eb);
  letter-spacing: 0.02em;
}
.blk-code__copy {
  flex: 0 0 auto;
  appearance: none;
  border: 1px solid var(--m-border, #e5e7eb);
  background: var(--m-bg, #fff);
  color: var(--m-text, #111827);
  font-size: 12px;
  line-height: 1.4;
  padding: 3px 10px;
  border-radius: 6px;
  cursor: pointer;
  transition: border-color 0.15s ease, color 0.15s ease;
}
.blk-code__copy:hover:not(:disabled) {
  border-color: var(--m-primary, #2563eb);
  color: var(--m-primary, #2563eb);
}
.blk-code__copy:focus-visible {
  outline: 2px solid var(--m-primary, #2563eb);
  outline-offset: 2px;
}
.blk-code__copy:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.blk-code__pre {
  margin: 0;
  padding: 12px 14px;
  overflow: auto;
  max-height: 480px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, 'Liberation Mono', monospace;
  font-size: 12.5px;
  line-height: 1.6;
  color: var(--m-text, #111827);
  background: var(--m-bg-soft, #f9fafb);
  tab-size: 2;
  white-space: pre;
}
.blk-code__pre code {
  font-family: inherit;
  font-size: inherit;
  white-space: pre;
}
.blk-code__empty {
  padding: 12px 14px;
}
.blk-sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
  border: 0;
}

.blk-collapse {
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 10px;
  background: var(--m-bg, #fff);
  overflow: hidden;
}
.blk-collapse__summary {
  cursor: pointer;
  padding: 10px 12px;
  font-size: 14px;
  font-weight: 500;
  color: var(--m-text, #111827);
  line-height: 1.5;
  list-style-position: inside;
  user-select: none;
}
.blk-collapse__summary:hover { color: var(--m-primary, #2563eb); }
.blk-collapse__summary:focus-visible {
  outline: 2px solid var(--m-primary, #2563eb);
  outline-offset: -2px;
}
.blk-collapse[open] .blk-collapse__summary {
  border-bottom: 1px solid var(--m-border, #e5e7eb);
}
.blk-collapse__content { padding: 10px 12px 12px; }
.blk-collapse__p {
  margin: 0 0 8px;
  white-space: pre-wrap;
  font-size: 14px;
  line-height: 1.7;
  color: var(--m-text, #111827);
  word-break: break-word;
}
.blk-collapse__p:last-child { margin-bottom: 0; }
.blk-empty {
  margin: 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--m-muted, #6b7280);
}
</style>
