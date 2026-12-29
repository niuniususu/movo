<script setup lang="ts">
/**
 * Readable receipt for a standard-block submission user message.
 *
 * ChatBlocks appends `[块提交] {blockId, actionKey, values}` to the follow-up
 * prompt so the Agent receives the confirmed values verbatim. That message
 * text is never changed here — this component only renders a structured card
 * in its place and looks up the block envelope to resolve template names and
 * field labels. When the lookup fails (404 / deleted / no permission) it
 * silently falls back to a generic summary built from the payload itself.
 */
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import type { BlockEnvelope } from '../../blocks/types'
import { fetchMovoBlock } from '../../api/movoUiBlocks'
import { blockChangeTick } from '../../blocks/refreshBus'
import {
  currentBlockValues,
  describeBlockSubmission,
  parseBlockSubmission,
  type BlockSubmissionPayload,
} from '../../blocks/blockSubmission'

const props = defineProps<{
  content: string
  authToken?: string | null
}>()

const EMPTY_PAYLOAD: BlockSubmissionPayload = { prefix: '', blockId: '', actionKey: '', values: {} }

const block = ref<BlockEnvelope | null>(null)
const loading = ref(false)
let requestSeq = 0
let disposed = false

const payload = computed<BlockSubmissionPayload>(() => parseBlockSubmission(props.content) ?? EMPTY_PAYLOAD)

/** Merge the block's draft values (chat edits waiting for confirmation) over its payload values. */
function mergeDraftValues(current: Record<string, any>, draft: unknown): Record<string, any> {
  const out: Record<string, any> = { ...current }
  if (!draft || typeof draft !== 'object' || Array.isArray(draft)) return out
  for (const [key, value] of Object.entries(draft as Record<string, any>)) {
    const base = out[key]
    if (value && typeof value === 'object' && !Array.isArray(value) && base && typeof base === 'object' && !Array.isArray(base)) {
      out[key] = { ...base, ...value }
    } else {
      out[key] = value
    }
  }
  return out
}

/**
 * The receipt follows the LIVE block envelope: a conversational edit resets
 * the block to pending (未提交) with new values, so the card shows the updated
 * configuration and its unsubmitted state; once the user confirms again it
 * shows the latest submission.
 */
const summary = computed(() => {
  const b = block.value
  if (b) {
    const state = String(b.state || '').trim().toLowerCase()
    if (!state || state === 'pending') {
      const values = mergeDraftValues(currentBlockValues(b), b.draftValues)
      return describeBlockSubmission({ ...payload.value, values }, b, {
        verb: '未提交',
        subtitle: b.type === 'itinerary-plan' ? '行程已在对话中修改，确认后才会生效' : '配置已在对话中修改，确认后才会生效',
      })
    }
    const responseValues = b.response && typeof b.response === 'object' && b.response.values && typeof b.response.values === 'object'
      ? b.response.values
      : null
    if (responseValues && Object.keys(responseValues).length) {
      const actionKey = typeof b.response?.actionKey === 'string' && b.response.actionKey.trim()
        ? b.response.actionKey.trim()
        : payload.value.actionKey
      return describeBlockSubmission({ ...payload.value, actionKey, values: responseValues }, b)
    }
  }
  return describeBlockSubmission(payload.value, b)
})
const hasDetails = computed(() => summary.value.rows.length > 0 || summary.value.chips.length > 0)
/** Submission of a soft-retired block: keep the readable text instead of a receipt card. */
const retired = computed(() => block.value?.hidden === true)

function readAuthToken(): string | undefined {
  const explicit = typeof props.authToken === 'string' ? props.authToken.trim() : ''
  if (explicit) return explicit
  try {
    if (typeof window !== 'undefined' && window.localStorage) {
      return window.localStorage.getItem('auth_token') || undefined
    }
  } catch {
    /* localStorage may be unavailable (privacy mode); the lookup simply stays unauthenticated. */
  }
  return undefined
}

async function loadBlock(blockId: string): Promise<void> {
  const seq = ++requestSeq
  if (!blockId) {
    block.value = null
    loading.value = false
    return
  }
  // Keep the envelope on screen while a refresh (same block id) is in flight.
  const same = Boolean(block.value && block.value.id === blockId)
  if (!same) block.value = null
  loading.value = !same
  try {
    const fetched = await fetchMovoBlock(blockId, readAuthToken())
    if (disposed || seq !== requestSeq) return
    block.value = fetched && typeof fetched === 'object' ? fetched : null
  } catch {
    // 404 / network / permission errors all degrade to the generic summary.
    if (disposed || seq !== requestSeq) return
    block.value = null
  } finally {
    if (!disposed && seq === requestSeq) loading.value = false
  }
}

watch(
  [() => props.content, () => payload.value.blockId, () => props.authToken],
  () => { void loadBlock(payload.value.blockId) },
  { immediate: true },
)

// A ChatBlocks host stored a newer envelope for this block (for example after
// a conversational edit reset it to pending): re-fetch and re-render.
watch(
  () => blockChangeTick(payload.value.blockId),
  (tick, previous) => {
    if (tick && tick !== previous) void loadBlock(payload.value.blockId)
  },
)

onBeforeUnmount(() => {
  disposed = true
  requestSeq += 1
})
</script>

<template>
  <div
    v-if="retired"
    class="movo-receipt movo-receipt--retired"
    role="group"
    data-block-submission
    data-block-submission-retired="true"
  >
    <p class="movo-receipt__retired-text">{{ payload.prefix || '已提交选择' }}</p>
  </div>
  <div
    v-else
    class="movo-receipt"
    role="group"
    aria-label="配置提交回执"
    :aria-busy="loading ? 'true' : undefined"
    data-block-submission
    :data-block-id="payload.blockId || undefined"
    :data-block-submission-truncated="payload.truncated ? 'true' : undefined"
  >
    <div class="movo-receipt__head">
      <span class="movo-receipt__icon" aria-hidden="true">
        <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round">
          <path d="M20 6 9 17l-5-5" />
        </svg>
      </span>
      <div class="movo-receipt__titles">
        <div class="movo-receipt__heading" data-block-submission-heading>{{ summary.heading }}</div>
        <p v-if="summary.subtitle" class="movo-receipt__subtitle">{{ summary.subtitle }}</p>
      </div>
      <span v-if="loading" class="movo-receipt__spinner" aria-hidden="true"></span>
    </div>

    <div v-if="summary.chips.length" class="movo-receipt__chips">
      <span
        v-for="(chip, chipIdx) in summary.chips"
        :key="chipIdx"
        class="movo-receipt__chip"
        data-block-submission-chip
      >{{ chip }}</span>
    </div>

    <dl v-if="summary.rows.length" class="movo-receipt__rows">
      <div
        v-for="(row, rowIdx) in summary.rows"
        :key="rowIdx"
        class="movo-receipt__row"
        :class="{ 'is-wide': row.value.length > 36 }"
        data-block-submission-row
      >
        <dt class="movo-receipt__label">{{ row.label }}</dt>
        <dd class="movo-receipt__value">{{ row.value }}</dd>
      </div>
    </dl>

    <div v-if="loading && !hasDetails" class="movo-receipt__skeleton" aria-hidden="true">
      <span></span>
      <span></span>
    </div>

    <p v-if="!loading && !block && !hasDetails" class="movo-receipt__hint">
      配置已提交，Agent 正在处理
    </p>
    <p v-else-if="!loading && !block && hasDetails" class="movo-receipt__hint movo-receipt__hint--muted">
      详情暂时不可用，已显示提交摘要
    </p>
    <p v-if="payload.truncated" class="movo-receipt__hint movo-receipt__hint--muted">
      提交内容较长，已显示可读摘要
    </p>
  </div>
</template>

<style scoped>
.movo-receipt {
  align-self: flex-end;
  box-sizing: border-box;
  width: min(100%, 560px);
  min-width: 0;
  max-width: 100%;
  margin-left: auto;
  padding: 14px 16px 13px;
  border: 1px solid var(--m-border, #e2e8f0);
  border-radius: var(--mv-radius-lg, 16px);
  background-color: var(--m-bg, #ffffff);
  background-image: radial-gradient(120% 150% at 100% 0%, var(--m-primary-soft, #eff6ff) 0%, transparent 58%);
  box-shadow: var(--mv-shadow, 0 1px 2px rgba(15, 23, 42, 0.05));
  color: var(--m-text, #1e293b);
  font-size: 13px;
  line-height: 1.5;
  text-align: left;
  overflow: hidden;
}
.movo-receipt__head {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  min-width: 0;
}
.movo-receipt--retired {
  background-image: none;
  background-color: var(--m-bg-subtle, #eff6ff);
  border-color: transparent;
  box-shadow: none;
}
.movo-receipt__retired-text {
  margin: 0;
  color: var(--m-text, #1e293b);
  font-size: 14px;
  line-height: 1.6;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.movo-receipt__icon {
  flex: none;
  display: inline-grid;
  place-items: center;
  width: 26px;
  height: 26px;
  margin-top: 1px;
  border-radius: 9px;
  background: var(--m-primary-soft, #dbeafe);
  color: var(--m-primary, #2563eb);
}
.movo-receipt__titles {
  flex: 1 1 auto;
  min-width: 0;
}
.movo-receipt__heading {
  color: var(--m-text-strong, #0f172a);
  font-size: 14px;
  font-weight: 650;
  line-height: 1.45;
  overflow-wrap: anywhere;
}
.movo-receipt__subtitle {
  margin: 2px 0 0;
  color: var(--m-muted, #64748b);
  font-size: 12px;
  line-height: 1.55;
  overflow-wrap: anywhere;
}
.movo-receipt__spinner {
  flex: none;
  width: 13px;
  height: 13px;
  margin-top: 7px;
  border: 2px solid var(--m-primary-light, #dbeafe);
  border-top-color: var(--m-primary, #2563eb);
  border-radius: 50%;
  animation: movo-receipt-spin 0.8s linear infinite;
}
.movo-receipt__chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 10px;
}
.movo-receipt__chip {
  display: inline-flex;
  align-items: center;
  max-width: 100%;
  padding: 3px 10px;
  border: 1px solid var(--m-primary-border, #dbeafe);
  border-radius: 999px;
  background: var(--m-primary-soft, #eff6ff);
  color: var(--m-primary-hover, #1d4ed8);
  font-size: 12px;
  font-weight: 500;
  line-height: 1.5;
  overflow-wrap: anywhere;
}
.movo-receipt__chip:first-child {
  background: var(--m-primary-light, #dbeafe);
  font-weight: 600;
}
.movo-receipt__rows {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 9px 18px;
  margin: 11px 0 0;
  padding: 10px 0 0;
  border-top: 1px dashed var(--m-border, #e2e8f0);
}
.movo-receipt__row {
  min-width: 0;
}
.movo-receipt__row.is-wide {
  grid-column: 1 / -1;
}
.movo-receipt__label {
  margin: 0 0 1px;
  color: var(--m-muted, #64748b);
  font-size: 11.5px;
  font-weight: 500;
  line-height: 1.45;
  overflow-wrap: anywhere;
}
.movo-receipt__value {
  margin: 0;
  color: var(--m-text, #1e293b);
  font-size: 13px;
  font-weight: 500;
  line-height: 1.55;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}
.movo-receipt__skeleton {
  display: flex;
  flex-direction: column;
  gap: 7px;
  margin-top: 12px;
}
.movo-receipt__skeleton span {
  display: block;
  height: 10px;
  border-radius: 999px;
  background: linear-gradient(90deg, var(--m-bg-subtle, #f1f5f9) 0%, var(--m-primary-soft, #eff6ff) 50%, var(--m-bg-subtle, #f1f5f9) 100%);
  background-size: 200% 100%;
  animation: movo-receipt-shimmer 1.3s ease-in-out infinite;
}
.movo-receipt__skeleton span:nth-child(2) {
  width: 62%;
}
.movo-receipt__hint {
  margin: 10px 0 0;
  color: var(--m-muted, #64748b);
  font-size: 12px;
  line-height: 1.55;
}
.movo-receipt__hint--muted {
  color: var(--m-muted, #94a3b8);
}
@keyframes movo-receipt-spin {
  to { transform: rotate(360deg); }
}
@keyframes movo-receipt-shimmer {
  0% { background-position: 200% 0; }
  100% { background-position: -200% 0; }
}
@media (max-width: 640px) {
  .movo-receipt__rows {
    grid-template-columns: 1fr;
  }
}
@media (prefers-reduced-motion: reduce) {
  .movo-receipt__spinner,
  .movo-receipt__skeleton span {
    animation: none;
  }
}
</style>
