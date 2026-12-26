<script setup lang="ts">
/**
 * Attachment parse card (T-0099 §1.2, t10).
 *
 * Rendered inside the user's message bubble for every uploaded document
 * (`UserMessageContent.vue` → documents area). Shows file name, size, parse
 * status badge and, once parsed, a collapsible plain-text preview of the
 * parsed markdown plus a link to the original file.
 *
 * Status flow (chat-api `GET /askai-api/api/chat/uploads/parse?object_path=…`):
 *   pending → parsing → done | failed | unsupported
 * While the status is `pending`/`parsing` the card polls every 1.2 s
 * (`PARSE_POLL_INTERVAL_MS`) with a chained `setTimeout` (never overlapping);
 * polling stops at any terminal status and all timers / the in-flight request
 * are cleared on unmount. Mounting (including history messages) queries once
 * immediately. Request failures degrade silently: the card keeps the file name
 * and shows `解析状态未知` (plus a small retry), never an error banner and no
 * unhandled rejection.
 *
 * No iframe, no third-party dependency: the preview is a `<pre>` text node
 * (parsed markdown is never injected as HTML). Styles reuse the MOVO palette
 * (`--mv-*` tokens with the same hex fallbacks as the other conversation cards).
 */
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import {
  fetchAttachmentParse,
  isTerminalParseStatus,
  type AttachmentParseView,
} from '../../api/attachmentParse'
import {
  PARSE_POLL_INTERVAL_MS,
  PARSE_PREVIEW_MAX_CHARS,
  formatAttachmentSize,
  parseBadgeText,
  parseBadgeTone,
  parseFailureTitle,
  previewSlice,
  safeAttachmentHref,
  teaserText,
  toDisplayStatus,
  totalParseChars,
  truncationNotice,
  type AttachmentParseDisplayStatus,
} from './parseView'
import { t } from '../../composables/i18n'
import type { DocumentInfo } from '../chat/types'

/** A message document, optionally already carrying parse info (new uploads). */
export type AttachmentParseDocument = DocumentInfo & {
  parse_status?: string
  parse_key?: string
}

const props = withDefaults(defineProps<{
  document: AttachmentParseDocument
  /** Explicit bearer token; falls back to the host `localStorage.auth_token`. */
  authToken?: string | null
  /** Poll interval for pending/parsing (ms). */
  pollIntervalMs?: number
  /** Optional file-type icon URL (from the artifact presentation registry). */
  icon?: string
}>(), {
  authToken: null,
  pollIntervalMs: PARSE_POLL_INTERVAL_MS,
  icon: '',
})

const emit = defineEmits<{
  (e: 'preview', document: AttachmentParseDocument): void
}>()

let cardSeq = 0
const previewId = `movo-parse-preview-${++cardSeq}`

/** The parse key is the upload's object_path (`parse_key` on fresh uploads). */
const parseKey = computed(() => String(props.document.object_path || props.document.parse_key || '').trim())
const displayName = computed(() => String(props.document.filename || props.document.title || '').trim() || t('chat.upload_document'))
const sizeText = computed(() => formatAttachmentSize(props.document.size))
const fileHref = computed(() => safeAttachmentHref(props.document.signed_url || props.document.url || ''))

const serverView = ref<AttachmentParseView | null>(null)
const status = ref<AttachmentParseDisplayStatus>('pending')
const requestFailed = ref(false)
const expanded = ref(false)

let timer: number | undefined
let controller: AbortController | null = null
let disposed = false
let seq = 0

function initialStatus(doc: AttachmentParseDocument, hasKey: boolean): AttachmentParseDisplayStatus {
  const declared = toDisplayStatus(doc.parse_status)
  if (declared !== 'unknown') return declared
  // Fresh uploads are parsed in the background; a document with a parse key is
  // "解析中…" until the first answer arrives.
  return hasKey ? 'pending' : 'unknown'
}

function resetFromDocument(): void {
  seq += 1
  clearTimer()
  abortInFlight()
  serverView.value = null
  requestFailed.value = false
  expanded.value = false
  status.value = initialStatus(props.document, Boolean(parseKey.value))
}

function clearTimer(): void {
  if (timer !== undefined) {
    window.clearTimeout(timer)
    timer = undefined
  }
}

function abortInFlight(): void {
  try { controller?.abort() } catch { /* ignore */ }
  controller = null
}

function schedule(): void {
  clearTimer()
  if (disposed) return
  const interval = Number(props.pollIntervalMs)
  const delay = Number.isFinite(interval) && interval > 0 ? interval : PARSE_POLL_INTERVAL_MS
  timer = window.setTimeout(() => {
    timer = undefined
    void refresh()
  }, delay)
}

/** One parse-status request. Never throws: failures degrade to `unknown`. */
async function refresh(): Promise<void> {
  clearTimer()
  const key = parseKey.value
  if (!key || disposed) return
  abortInFlight()
  const mySeq = ++seq
  const ctrl = typeof AbortController !== 'undefined' ? new AbortController() : null
  controller = ctrl
  try {
    const view = await fetchAttachmentParse(key, { authToken: props.authToken, signal: ctrl?.signal ?? undefined })
    if (disposed || mySeq !== seq) return
    serverView.value = view
    status.value = view.status
    requestFailed.value = false
    // Keep polling only while the server is still working on it.
    if (!isTerminalParseStatus(view.status)) schedule()
  } catch (error) {
    if (disposed || mySeq !== seq) return
    if (error && (error as Error).name === 'AbortError') return
    // Silent degrade: no banner, no thrown error. Keep a terminal state we already know.
    requestFailed.value = true
    if (!isTerminalParseStatus(status.value)) status.value = 'unknown'
  } finally {
    if (controller === ctrl) controller = null
  }
}

function retry(): void {
  if (disposed) return
  requestFailed.value = false
  if (!isTerminalParseStatus(status.value)) status.value = parseKey.value ? 'pending' : 'unknown'
  if (parseKey.value) void refresh()
}

onMounted(() => {
  disposed = false
  resetFromDocument()
  // History messages: query once right away (done is shown directly).
  if (parseKey.value) void refresh()
})

onUnmounted(() => {
  disposed = true
  seq += 1
  clearTimer()
  abortInFlight()
})

// Same instance reused for another document (v-for without key change): restart cleanly.
watch(() => [parseKey.value, props.document.filename, props.document.parse_status] as const, () => {
  if (disposed) return
  resetFromDocument()
  if (parseKey.value) void refresh()
})

const tone = computed(() => parseBadgeTone(status.value))
const badgeText = computed(() => parseBadgeText({
  status: status.value,
  pages: serverView.value?.pages ?? 0,
  chars: serverView.value?.chars ?? 0,
  error: serverView.value?.error ?? '',
}))
const failureTitle = computed(() => (status.value === 'failed' ? `解析失败：${parseFailureTitle(serverView.value)}` : badgeText.value))
const failedReason = computed(() => (status.value === 'failed' ? parseFailureTitle(serverView.value) : ''))
const busy = computed(() => status.value === 'pending' || status.value === 'parsing')
const canRetry = computed(() => status.value === 'unknown' && requestFailed.value && Boolean(parseKey.value))

const markdown = computed(() => {
  if (status.value !== 'done') return ''
  const value = serverView.value?.markdown
  return typeof value === 'string' ? value : ''
})
const hasPreview = computed(() => markdown.value.trim().length > 0)
const teaser = computed(() => teaserText(markdown.value))
const preview = computed(() => previewSlice(markdown.value))
const totalChars = computed(() => totalParseChars({ chars: serverView.value?.chars ?? 0, markdown: markdown.value }))
const truncatedNote = computed(() => truncationNotice({
  chars: serverView.value?.chars ?? 0,
  markdown: markdown.value,
  truncated: Boolean(serverView.value?.truncated),
}))
const previewCharsLabel = computed(() => `共 ${totalChars.value} 字，预览最多显示前 ${PARSE_PREVIEW_MAX_CHARS} 字符`)
</script>

<template>
  <article
    class="attach-card"
    :class="`is-${tone}`"
    data-attachment-parse-card
    :data-parse-status="status"
    :data-parse-tone="tone"
    :data-object-path="parseKey || undefined"
    :aria-busy="busy ? 'true' : 'false'"
  >
    <div class="attach-card__head">
      <span class="attach-card__icon" aria-hidden="true">
        <img v-if="icon" :src="icon" alt="" class="attach-card__icon-img" loading="lazy" />
        <svg v-else viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
          <path d="M14 2v6h6" />
        </svg>
      </span>
      <div class="attach-card__ident">
        <button
          type="button"
          class="attach-card__name"
          data-attachment-name
          :title="displayName"
          @click="emit('preview', document)"
        >{{ displayName }}</button>
        <div class="attach-card__sub">
          <span v-if="sizeText" class="attach-card__size" data-attachment-size>{{ sizeText }}</span>
          <span v-if="sizeText && fileHref" class="attach-card__sep" aria-hidden="true">·</span>
          <a
            v-if="fileHref"
            class="attach-card__link"
            :href="fileHref"
            target="_blank"
            rel="noopener noreferrer"
            data-parse-original-link
            :title="`打开原文件：${displayName}`"
          >原文件
            <svg viewBox="0 0 24 24" width="11" height="11" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M15 3h6v6" /><path d="M10 14 21 3" /><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6" />
            </svg>
          </a>
        </div>
      </div>
      <span
        class="attach-card__badge"
        :class="`is-${tone}`"
        data-parse-badge
        :data-parse-error="status === 'failed' ? failedReason : undefined"
        :title="failureTitle"
        role="status"
        aria-live="polite"
      >
        <span v-if="tone === 'pending'" class="attach-card__spinner" aria-hidden="true"></span>
        {{ badgeText }}
      </span>
    </div>

    <div v-if="status === 'done' && hasPreview" class="attach-card__preview">
      <pre
        v-if="!expanded"
        class="attach-card__teaser"
        data-parse-teaser
        :title="previewCharsLabel"
      >{{ teaser }}</pre>
      <template v-else>
        <pre class="attach-card__text" :id="previewId" data-parse-preview>{{ preview.text }}</pre>
        <p v-if="truncatedNote" class="attach-card__truncated" data-parse-truncated>{{ truncatedNote }}</p>
      </template>
      <button
        type="button"
        class="attach-card__toggle"
        data-parse-toggle
        :aria-expanded="expanded ? 'true' : 'false'"
        :aria-controls="previewId"
        @click="expanded = !expanded"
      >
        <span>{{ expanded ? '收起预览' : '展开解析预览' }}</span>
        <svg class="attach-card__chevron" :class="{ 'is-open': expanded }" viewBox="0 0 16 16" width="11" height="11" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M4 6l4 4 4-4" />
        </svg>
      </button>
    </div>
    <div v-else-if="status === 'done'" class="attach-card__note" data-parse-empty>已解析，但没有可预览的文本。</div>
    <div v-else-if="status === 'failed'" class="attach-card__note attach-card__note--error" data-parse-failure-detail>
      解析失败：{{ failedReason }}。原文件仍可查看。
    </div>
    <div v-else-if="status === 'unsupported'" class="attach-card__note" data-parse-unsupported>暂不支持解析该类型附件，原文件仍可查看。</div>
    <div v-else-if="status === 'unknown' && parseKey" class="attach-card__note attach-card__note--muted" data-parse-unknown>
      <span>解析状态未知</span>
      <button v-if="canRetry" type="button" class="attach-card__retry" data-parse-retry @click="retry">重试</button>
    </div>
  </article>
</template>

<style scoped>
.attach-card {
  border: 1px solid var(--mv-border, #e2e8f0);
  border-radius: var(--mv-radius, 12px);
  background: var(--mv-surface, #ffffff);
  box-shadow: var(--mv-shadow, 0 1px 2px rgba(15, 23, 42, 0.05));
  color: var(--mv-text-strong, #0f172a);
  overflow: hidden;
  width: 100%;
  text-align: left;
}
.attach-card__head {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  min-width: 0;
}
.attach-card__icon {
  flex: none;
  display: inline-grid;
  place-items: center;
  width: 34px;
  height: 34px;
  border-radius: 10px;
  background: var(--mv-brand-soft, #eff6ff);
  color: var(--mv-brand, #2563eb);
}
.attach-card__icon-img { width: 24px; height: 24px; object-fit: contain; }
.attach-card__ident { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.attach-card__name {
  display: block;
  max-width: 100%;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--mv-text-strong, #0f172a);
  font: inherit;
  font-size: 13.5px;
  font-weight: 700;
  line-height: 1.4;
  text-align: left;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  cursor: pointer;
}
.attach-card__name:hover { color: var(--mv-link-strong, #1d4ed8); text-decoration: underline; }
.attach-card__name:focus-visible,
.attach-card__link:focus-visible,
.attach-card__toggle:focus-visible,
.attach-card__retry:focus-visible {
  outline: 2px solid var(--mv-brand, #2563eb);
  outline-offset: 1px;
  border-radius: 4px;
}
.attach-card__sub {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
  font-size: 12px;
  color: var(--mv-text-muted, #64748b);
  line-height: 1.4;
}
.attach-card__size { font-variant-numeric: tabular-nums; }
.attach-card__sep { color: var(--mv-text-subtle, #94a3b8); }
.attach-card__link {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  color: var(--mv-link, #2563eb);
  font-weight: 600;
  text-decoration: none;
}
.attach-card__link:hover { color: var(--mv-link-strong, #1d4ed8); text-decoration: underline; }
.attach-card__badge {
  flex: none;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  max-width: 46%;
  padding: 3px 9px;
  border-radius: var(--mv-radius-pill, 999px);
  font-size: 11.5px;
  font-weight: 600;
  line-height: 1.45;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  background: var(--mv-surface-3, #f1f5f9);
  color: var(--mv-text-muted, #64748b);
}
.attach-card__badge.is-pending { background: #fef3c7; color: var(--mv-warning, #b45309); }
.attach-card__badge.is-done { background: #ecfdf5; color: #047857; }
.attach-card__badge.is-failed { background: #fef2f2; color: #b91c1c; white-space: normal; overflow-wrap: anywhere; text-align: left; }
.attach-card__badge.is-unsupported { background: #f1f5f9; color: #475569; }
.attach-card__badge.is-unknown { background: #f1f5f9; color: #64748b; }
.attach-card__spinner {
  flex: none;
  width: 9px;
  height: 9px;
  border-radius: 999px;
  border: 1.5px solid currentColor;
  border-top-color: transparent;
  animation: attach-card-spin 0.9s linear infinite;
}
@keyframes attach-card-spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .attach-card__spinner { animation: none; } }
.attach-card__preview {
  padding: 0 12px 10px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  border-top: 1px dashed var(--mv-border, #e2e8f0);
  margin-top: 0;
  padding-top: 8px;
}
.attach-card__teaser,
.attach-card__text {
  margin: 0;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, "Liberation Mono", "Microsoft YaHei", monospace;
  font-size: 12px;
  line-height: 1.6;
  color: #334155;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  word-break: break-word;
}
.attach-card__teaser {
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 6;
  line-clamp: 6;
  overflow: hidden;
  max-height: calc(1.6em * 6);
  background: var(--mv-surface-2, #f8fafc);
  border-radius: 8px;
  padding: 6px 8px;
}
.attach-card__text {
  max-height: 300px;
  overflow: auto;
  background: var(--mv-surface-2, #f8fafc);
  border: 1px solid var(--mv-border, #e2e8f0);
  border-radius: 8px;
  padding: 8px 10px;
}
.attach-card__truncated {
  margin: 0;
  font-size: 11.5px;
  line-height: 1.5;
  color: var(--mv-warning, #b45309);
}
.attach-card__toggle {
  align-self: flex-start;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 4px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--mv-link, #2563eb);
  font: inherit;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}
.attach-card__toggle:hover { color: var(--mv-link-strong, #1d4ed8); text-decoration: underline; }
.attach-card__chevron { transition: transform 0.15s ease; }
.attach-card__chevron.is-open { transform: rotate(180deg); }
.attach-card__note {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 0 12px 10px;
  font-size: 12px;
  line-height: 1.5;
  color: var(--mv-text-muted, #64748b);
}
.attach-card__note--error { color: #b91c1c; }
.attach-card__note--muted { color: var(--mv-text-muted, #64748b); }
.attach-card__retry {
  padding: 1px 8px;
  border: 1px solid var(--mv-border-strong, #cbd5e1);
  border-radius: 6px;
  background: #ffffff;
  color: #334155;
  font: inherit;
  font-size: 11.5px;
  cursor: pointer;
}
.attach-card__retry:hover { background: var(--mv-surface-3, #f1f5f9); }
</style>
