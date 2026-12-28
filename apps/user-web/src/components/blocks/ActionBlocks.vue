<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import type { BlockAction, BlockEnvelope, BlockMeta, BlockSubmit } from '../../blocks/types'
import BlockShell from './BlockShell.vue'
import BlockStateBadge from './BlockStateBadge.vue'
import BlockPanelBody from './BlockPanelBody.vue'
import {
  asArray,
  asRecord,
  asString,
  isRecord,
} from './blockForm'

const props = defineProps<{ block: BlockEnvelope }>()

const emit = defineEmits<{
  (e: 'action', action: BlockAction): void
  (e: 'submit', payload: BlockSubmit): void
}>()

const payload = computed<Record<string, any>>(() => asRecord(props.block.payload))
const blockType = computed(() => asString(props.block.type))
const blockState = computed(() => asString(props.block.state))
const blockMeta = computed<Record<string, any>>(() => asRecord(props.block.meta))

/* ------------------------------------------------------- shared panel state */
const localSubmitted = ref(false)
const modalOpen = ref(false)

watch(
  () => props.block.state,
  (state) => {
    const s = asString(state)
    if (s === 'failed' || s === 'error' || s === 'cancelled' || s === 'expired') localSubmitted.value = false
  },
)
watch(
  () => props.block.id,
  () => {
    localSubmitted.value = false
    modalOpen.value = false
  },
)

const effectiveState = computed(() => {
  if (localSubmitted.value) return 'submitted'
  const s = blockState.value
  if (s === 'submitted' || s === 'expired' || s === 'cancelled' || s === 'failed' || s === 'error') return s
  return 'pending'
})
const effectiveResponse = computed(() => (effectiveState.value === 'submitted' ? props.block.response : undefined))

function onPanelSubmit(submit: BlockSubmit) {
  const isEntryOrPanel = blockType.value === 'action-entry' || blockType.value === 'action-panel'
  if (isEntryOrPanel) {
    if (localSubmitted.value || blockState.value === 'submitted') return
    localSubmitted.value = true
  }
  emit('submit', submit)
}

function onPanelAction(action: BlockAction) {
  emit('action', action)
}

/* -------------------------------------------------------------- suggestions */
interface SuggestionItem {
  label: string
  prompt: string
  icon: string
}

const suggestionItems = computed<SuggestionItem[]>(() =>
  asArray(payload.value.items)
    .map((it, i) => {
      if (isRecord(it)) {
        const label = asString(it.label) || asString(it.prompt) || '建议 ' + (i + 1)
        return { label, prompt: asString(it.prompt) || label, icon: asString(it.icon) }
      }
      const text = asString(it)
      return { label: text || '建议 ' + (i + 1), prompt: text, icon: '' }
    })
    .filter((it) => it.label.trim() !== '' || it.prompt.trim() !== ''),
)

function pickSuggestion(i: number) {
  const it = suggestionItems.value[i]
  if (!it) return
  emit('action', { key: 'suggest-' + i, label: it.label, kind: 'send_prompt', prompt: it.prompt || it.label })
}

/* ----------------------------------------------------------------- link-card */
const linkTitle = computed(() => asString(payload.value.title).trim() || '打开链接')
const linkSubtitle = computed(() => asString(payload.value.subtitle))
const linkUrl = computed(() => {
  const u = asString(payload.value.url).trim()
  return /^https?:\/\//i.test(u) ? u : ''
})
const linkDomain = computed(() => {
  const d = asString(payload.value.domain).trim()
  if (d) return d
  if (!linkUrl.value) return ''
  try {
    return new URL(linkUrl.value).hostname
  } catch {
    return ''
  }
})

function openLink() {
  if (!linkUrl.value) return
  emit('action', { key: 'open', label: linkTitle.value, kind: 'open_url', url: linkUrl.value })
}

/* ---------------------------------------------------------------- action-panel */
const panelKind = computed(() => asString(payload.value.panelKind))
const panelPayload = computed<Record<string, any>>(() => asRecord(payload.value.payload))
const panelTitle = computed(() => asString(payload.value.title))
const panelSubtitle = computed(() => asString(payload.value.subtitle))
const isInlineInteraction = computed(() => ['form', 'confirm', 'choice'].includes(panelKind.value))
const panelLoading = computed(() => blockState.value === 'running' || blockState.value === 'queued')
const panelError = computed(() =>
  blockState.value === 'failed' || blockState.value === 'error' ? '操作面板处理失败，请稍后重试。' : '',
)
const panelResultTitle = computed(() => (panelKind.value === 'result' ? asString(panelPayload.value.title) : ''))

const panelMeta = computed<BlockMeta>(() => {
  const meta: BlockMeta = { ...(blockMeta.value as BlockMeta) }
  const title = panelTitle.value || asString(meta.title)
  const subtitle = panelSubtitle.value || asString(meta.subtitle)
  if (title) meta.title = title
  if (subtitle) meta.subtitle = subtitle
  return meta
})
const panelShellBlock = computed<BlockEnvelope>(() => ({
  ...props.block,
  meta: {
    ...(blockMeta.value as BlockMeta),
    title: panelTitle.value || asString(blockMeta.value.title) || '操作面板',
    subtitle: panelSubtitle.value || asString(blockMeta.value.subtitle),
  },
}))

/* ---------------------------------------------------------------- action-entry */
interface EntryPanel {
  kind: string
  title: string
  subtitle: string
  payload: Record<string, any>
}

const entryPanel = computed<EntryPanel>(() => {
  const p = asRecord(payload.value.panel)
  return {
    kind: asString(p.kind),
    title: asString(p.title),
    subtitle: asString(p.subtitle),
    payload: asRecord(p.payload),
  }
})
const entryCtaLabel = computed(() => asString(payload.value.ctaLabel).trim() || '打开操作面板')
const entryBadge = computed(() => asString(payload.value.badge).trim())
const entryIcon = computed(() => asString(payload.value.icon).trim())
const dialogTitle = computed(() => entryPanel.value.title || asString(blockMeta.value.title) || '操作面板')
const dialogSubtitle = computed(() => entryPanel.value.subtitle || asString(blockMeta.value.subtitle))
const modalLoading = computed(() => blockState.value === 'running' || blockState.value === 'queued')
const modalError = computed(() =>
  blockState.value === 'failed' || blockState.value === 'error' ? '操作面板处理失败，请关闭后重试。' : '',
)
const entryResultTitle = computed(() => (entryPanel.value.kind === 'result' ? asString(entryPanel.value.payload.title) : ''))

const dialogEl = ref<HTMLElement | null>(null)
const triggerEl = ref<HTMLButtonElement | null>(null)
let previousOverflow = ''

async function openModal() {
  if (modalOpen.value) return
  modalOpen.value = true
  await nextTick()
  if (dialogEl.value && typeof dialogEl.value.focus === 'function') dialogEl.value.focus()
}

function closeModal() {
  if (!modalOpen.value) return
  modalOpen.value = false
  const trigger = triggerEl.value
  if (trigger && typeof trigger.focus === 'function') {
    nextTick(() => trigger.focus())
  }
}

function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Escape' && modalOpen.value) {
    e.preventDefault()
    closeModal()
  }
}

watch(modalOpen, (open) => {
  if (typeof document === 'undefined') return
  if (open) {
    previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
  } else {
    document.body.style.overflow = previousOverflow
  }
})

onMounted(() => {
  if (typeof window !== 'undefined') window.addEventListener('keydown', onKeydown)
})

onBeforeUnmount(() => {
  if (typeof window !== 'undefined') window.removeEventListener('keydown', onKeydown)
  if (typeof document !== 'undefined' && modalOpen.value) document.body.style.overflow = previousOverflow
})
</script>

<template>
  <!-- action-entry: small entry card + teleported modal -->
  <BlockShell v-if="blockType === 'action-entry'" :block="block">
    <div class="ab-entry">
      <div class="ab-entry__row">
        <span v-if="entryBadge" class="ab-entry__badge">{{ entryBadge }}</span>
        <span v-if="entryIcon" class="ab-entry__icon" aria-hidden="true">{{ entryIcon }}</span>
        <button
          ref="triggerEl"
          type="button"
          class="ab-entry__cta"
          aria-haspopup="dialog"
          :aria-expanded="modalOpen"
          @click="openModal"
        >
          <span>{{ entryCtaLabel }}</span>
          <svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14" /><path d="M13 6l6 6-6 6" /></svg>
        </button>
      </div>
    </div>

    <Teleport to="body">
      <div v-if="modalOpen" class="ab-overlay" @click.self="closeModal">
        <div
          ref="dialogEl"
          class="ab-modal"
          role="dialog"
          aria-modal="true"
          :aria-label="dialogTitle"
          tabindex="-1"
        >
          <header class="ab-modal__head">
            <div class="ab-modal__titles">
              <h3 class="ab-modal__title">{{ dialogTitle }}</h3>
              <p v-if="dialogSubtitle" class="ab-modal__subtitle">{{ dialogSubtitle }}</p>
            </div>
            <button type="button" class="ab-modal__close" aria-label="关闭操作面板" @click="closeModal">
              <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18" /></svg>
            </button>
          </header>
          <div class="ab-modal__body">
            <div v-if="modalLoading" class="ab-loading" role="status">
              <span class="ab-spinner" aria-hidden="true"></span>
              <span>操作面板加载中…</span>
            </div>
            <template v-else>
              <div v-if="modalError" class="ab-error" role="alert">
                <BlockStateBadge :state="block.state" />
                <span>{{ modalError }}</span>
              </div>
              <BlockPanelBody
                :kind="entryPanel.kind"
                :payload="entryPanel.payload"
                :state="effectiveState"
                :response="effectiveResponse"
                :block-id="block.id"
                :title="entryResultTitle"
                @action="onPanelAction"
                @submit="onPanelSubmit"
              />
            </template>
          </div>
        </div>
      </div>
    </Teleport>
  </BlockShell>

  <!-- action-panel: form / confirm / choice reuse InteractionBlocks directly -->
  <BlockPanelBody
    v-else-if="blockType === 'action-panel' && isInlineInteraction"
    :kind="panelKind"
    :payload="panelPayload"
    :state="effectiveState"
    :response="effectiveResponse"
    :block-id="block.id"
    :meta="panelMeta"
    @action="onPanelAction"
    @submit="onPanelSubmit"
  />

  <!-- action-panel: wizard / result -->
  <BlockShell v-else-if="blockType === 'action-panel'" :block="panelShellBlock">
    <div v-if="panelLoading" class="ab-loading" role="status">
      <span class="ab-spinner" aria-hidden="true"></span>
      <span>操作面板加载中…</span>
    </div>
    <template v-else>
      <div v-if="panelError" class="ab-error" role="alert">
        <BlockStateBadge :state="block.state" />
        <span>{{ panelError }}</span>
      </div>
      <BlockPanelBody
        :kind="panelKind"
        :payload="panelPayload"
        :state="effectiveState"
        :response="effectiveResponse"
        :block-id="block.id"
        :title="panelResultTitle"
        @action="onPanelAction"
        @submit="onPanelSubmit"
      />
    </template>
  </BlockShell>

  <!-- suggestions -->
  <BlockShell v-else-if="blockType === 'suggestions'" :block="block">
    <div v-if="suggestionItems.length" class="ab-suggestions">
      <button
        v-for="(it, i) in suggestionItems"
        :key="i"
        type="button"
        class="ab-suggestion"
        @click="pickSuggestion(i)"
      >
        <span v-if="it.icon" class="ab-suggestion__icon" aria-hidden="true">{{ it.icon }}</span>
        <span class="ab-suggestion__label">{{ it.label }}</span>
        <svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14" /><path d="M13 6l6 6-6 6" /></svg>
      </button>
    </div>
    <p v-else class="ab-muted">暂无下一步建议。</p>
  </BlockShell>

  <!-- link-card -->
  <BlockShell v-else-if="blockType === 'link-card'" :block="block">
    <div class="ab-link-wrap">
      <button type="button" class="ab-link" :disabled="!linkUrl" :aria-label="linkTitle" @click="openLink">
        <span class="ab-link__main">
          <span class="ab-link__title">{{ linkTitle }}</span>
          <span v-if="linkSubtitle" class="ab-link__subtitle">{{ linkSubtitle }}</span>
          <span v-if="linkDomain" class="ab-link__domain">{{ linkDomain }}</span>
        </span>
        <span class="ab-link__icon" aria-hidden="true">
          <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M14 5h5v5" /><path d="M10 14L19 5" /><path d="M19 14v4a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2h4" /></svg>
        </span>
      </button>
      <p v-if="!linkUrl" class="ab-hint">链接地址无效，无法打开。</p>
    </div>
  </BlockShell>

  <!-- result-receipt -->
  <BlockShell v-else-if="blockType === 'result-receipt'" :block="block">
    <BlockPanelBody kind="result" :payload="payload" :state="block.state" :title="asString(payload.title)" />
  </BlockShell>

  <!-- wizard -->
  <BlockShell v-else-if="blockType === 'wizard'" :block="block">
    <BlockPanelBody
      kind="wizard"
      :payload="payload"
      :state="block.state"
      :response="block.response"
      :block-id="block.id"
      @submit="onPanelSubmit"
    />
  </BlockShell>

  <BlockShell v-else :block="block">
    <p class="ab-muted">暂不支持的操作卡类型：{{ block.type }}</p>
  </BlockShell>
</template>

<style scoped>
.ab-entry {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.ab-entry__row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.ab-entry__badge {
  display: inline-flex;
  align-items: center;
  padding: 2px 9px;
  border-radius: 999px;
  background: var(--m-primary-soft, #eff6ff);
  color: var(--m-primary, #1d4ed8);
  font-size: 12px;
  font-weight: 600;
  line-height: 1.6;
  white-space: nowrap;
}
.ab-entry__icon {
  font-size: 16px;
  line-height: 1;
}
.ab-entry__cta {
  margin-left: auto;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-height: 34px;
  padding: 6px 16px;
  font-size: 13px;
  font-weight: 500;
  font-family: inherit;
  line-height: 1.4;
  border-radius: 9px;
  border: 1px solid var(--m-primary, #2563eb);
  background: var(--m-primary, #2563eb);
  color: #fff;
  cursor: pointer;
  transition: background 0.15s, border-color 0.15s;
}
.ab-entry__cta:hover {
  background: var(--m-primary-hover, #1d4ed8);
  border-color: var(--m-primary-hover, #1d4ed8);
}
.ab-entry__cta:focus-visible,
.ab-suggestion:focus-visible,
.ab-link:focus-visible {
  outline: 2px solid var(--m-primary, #2563eb);
  outline-offset: 2px;
}
.ab-muted {
  margin: 0;
  font-size: 13px;
  color: var(--m-muted, #6b7280);
}
.ab-hint {
  margin: 0;
  font-size: 12px;
  color: var(--m-muted, #6b7280);
}

/* modal */
.ab-overlay {
  position: fixed;
  inset: 0;
  z-index: 1200;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px;
  background: rgba(17, 24, 39, 0.46);
  backdrop-filter: blur(2px);
  overflow-y: auto;
}
.ab-modal {
  width: 100%;
  max-width: 560px;
  max-height: min(86vh, 820px);
  display: flex;
  flex-direction: column;
  box-sizing: border-box;
  background: var(--m-bg, #fff);
  color: var(--m-text, #111827);
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 16px;
  box-shadow: 0 24px 60px rgba(15, 23, 42, 0.24);
  outline: none;
}
.ab-modal__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex: none;
  padding: 16px 18px 12px;
  border-bottom: 1px solid var(--m-border, #e5e7eb);
}
.ab-modal__titles {
  min-width: 0;
}
.ab-modal__title {
  margin: 0;
  font-size: 16px;
  font-weight: 700;
  line-height: 1.45;
  word-break: break-word;
}
.ab-modal__subtitle {
  margin: 3px 0 0;
  font-size: 12.5px;
  line-height: 1.5;
  color: var(--m-muted, #6b7280);
  white-space: pre-wrap;
  word-break: break-word;
}
.ab-modal__close {
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  padding: 0;
  margin: -4px -6px 0 0;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: var(--m-muted, #6b7280);
  cursor: pointer;
}
.ab-modal__close:hover {
  background: var(--m-bg-subtle, #f3f4f6);
  color: var(--m-text, #111827);
}
.ab-modal__close:focus-visible {
  outline: 2px solid var(--m-primary, #2563eb);
  outline-offset: 2px;
}
.ab-modal__body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 14px 18px 18px;
  font-size: 14px;
  line-height: 1.55;
  color: var(--m-text, #111827);
}
/* blend the synthetic interaction card into the dialog chrome */
.ab-modal__body :deep(.movo-block) {
  margin: 0;
  padding: 0;
  border: 0;
  border-radius: 0;
  background: transparent;
}
.ab-modal__body :deep(.movo-block > .movo-block__head),
.ab-modal__body :deep(.movo-block > .movo-card__head) {
  display: none;
}
.ab-error {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 10px;
  padding: 8px 10px;
  border: 1px solid var(--m-danger-border, #fecaca);
  border-radius: 8px;
  background: var(--m-danger-soft, #fef2f2);
  color: var(--m-danger, #b91c1c);
  font-size: 13px;
}
.ab-loading {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 28px 12px;
  font-size: 13px;
  color: var(--m-muted, #6b7280);
}
.ab-spinner {
  display: inline-block;
  box-sizing: border-box;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  border: 2px solid var(--m-border, #e5e7eb);
  border-top-color: var(--m-primary, #2563eb);
  animation: ab-spin 0.8s linear infinite;
}
@keyframes ab-spin {
  to {
    transform: rotate(360deg);
  }
}

/* suggestions */
.ab-suggestions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.ab-suggestion {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 7px 13px;
  font-size: 13px;
  font-family: inherit;
  line-height: 1.45;
  text-align: left;
  color: var(--m-text, #111827);
  background: var(--m-bg, #fff);
  border: 1px solid var(--m-border-strong, #d1d5db);
  border-radius: 999px;
  cursor: pointer;
  transition: border-color 0.15s, color 0.15s, background 0.15s;
}
.ab-suggestion:hover {
  border-color: var(--m-primary, #2563eb);
  color: var(--m-primary, #1d4ed8);
  background: var(--m-primary-soft, #eff6ff);
}
.ab-suggestion__icon {
  font-size: 14px;
  line-height: 1;
}
.ab-suggestion__label {
  word-break: break-word;
}

/* link-card */
.ab-link-wrap {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.ab-link {
  display: flex;
  align-items: center;
  gap: 12px;
  width: 100%;
  box-sizing: border-box;
  padding: 12px 14px;
  text-align: left;
  font-family: inherit;
  background: var(--m-bg-subtle, #f9fafb);
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 12px;
  cursor: pointer;
  transition: border-color 0.15s, background 0.15s;
}
.ab-link:hover:not(:disabled) {
  border-color: var(--m-primary, #2563eb);
  background: var(--m-primary-soft, #eff6ff);
}
.ab-link:disabled {
  cursor: not-allowed;
  opacity: 0.7;
}
.ab-link__main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.ab-link__title {
  font-size: 14px;
  font-weight: 600;
  line-height: 1.45;
  color: var(--m-text, #111827);
  word-break: break-word;
}
.ab-link__subtitle {
  font-size: 13px;
  line-height: 1.5;
  color: var(--m-muted, #6b7280);
  white-space: pre-wrap;
  word-break: break-word;
}
.ab-link__domain {
  font-size: 12px;
  color: var(--m-primary, #1d4ed8);
  word-break: break-all;
}
.ab-link__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  flex: none;
  border-radius: 9px;
  border: 1px solid var(--m-border, #e5e7eb);
  background: var(--m-bg, #fff);
  color: var(--m-primary, #2563eb);
}
</style>
