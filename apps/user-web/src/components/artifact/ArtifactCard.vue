<script setup lang="ts">
/**
 * In-conversation card for an editable HTML artifact (T-0096 §4.1).
 *
 * Rendered by AssistantMessageBody for every completed tool directive with
 * `payload.ui.type === 'artifact'`. The badge always reflects the latest
 * known version of this artifact (from the reactive registry in
 * artifactStore), so an older message's card updates when a newer version
 * arrives or is saved manually.
 */
import { computed, ref } from 'vue'
import { artifactMetaMap } from './artifactStore'
import { downloadArtifactFile, ArtifactHttpError } from '../../api/artifactDocs'
import StepBadge from '../component/StepBadge.vue'
import type { MovoUiRun } from '../interaction/movoUi'

const props = withDefaults(defineProps<{
  artifactId: string
  title?: string
  version?: number
  author?: string
  kind?: string
  summary?: string
  authToken?: string
  /** T-0099: flow step metadata from the directive that created this artifact (no run → no badge). */
  run?: MovoUiRun | Record<string, any> | null
}>(), {
  title: '',
  version: 0,
  author: 'agent',
  kind: 'html',
  summary: '',
  authToken: '',
  run: null,
})

const emit = defineEmits<{
  (e: 'open', artifactId: string): void
}>()

const downloading = ref(false)
const error = ref('')

const meta = computed(() => artifactMetaMap[props.artifactId] || null)
const directiveVersion = computed(() => {
  const value = Number(props.version || 0)
  return Number.isFinite(value) && value > 0 ? value : 0
})
const effectiveVersion = computed(() => Math.max(directiveVersion.value, Number(meta.value?.version || 0)))
const effectiveTitle = computed(() => meta.value?.title || props.title || '路书')
const effectiveKind = computed(() => meta.value?.kind || props.kind || 'html')
const effectiveAuthorRaw = computed(() => {
  const fromMeta = meta.value?.author
  // The registry only holds the latest known author; for the same version a
  // directive author is equally authoritative.
  return fromMeta || props.author || 'agent'
})
const authorLabel = computed(() => (effectiveAuthorRaw.value === 'user' ? '我' : 'AI'))
const effectiveSummary = computed(() => meta.value?.summary || props.summary || '')

function open(): void {
  emit('open', props.artifactId)
}

async function download(): Promise<void> {
  if (downloading.value) return
  downloading.value = true
  error.value = ''
  try {
    await downloadArtifactFile(props.artifactId, { authToken: props.authToken, fallbackName: effectiveTitle.value })
  } catch (e) {
    error.value = e instanceof ArtifactHttpError && e.code === 'artifact_not_found'
      ? '文档不存在或已失效。'
      : '下载失败，请稍后重试。'
  } finally {
    downloading.value = false
  }
}
</script>

<template>
  <div
    class="movo-artifact-card"
    data-artifact-card
    :data-artifact-card-id="artifactId"
    :data-artifact-card-version="effectiveVersion"
    :data-artifact-card-author="effectiveAuthorRaw"
    :data-artifact-kind="effectiveKind"
  >
    <div class="movo-artifact-card__glyph" aria-hidden="true">
      <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
        <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
        <path d="M14 2v6h6" />
        <path d="M8 13h8M8 17h5" />
      </svg>
    </div>
    <div class="movo-artifact-card__body">
      <div class="movo-artifact-card__head">
        <span class="movo-artifact-card__title" :title="effectiveTitle" data-artifact-card-title>{{ effectiveTitle }}</span>
        <StepBadge :run="run" />
        <span class="movo-artifact-card__badge" data-artifact-card-badge>v{{ effectiveVersion }}</span>
        <span class="movo-artifact-card__author" data-artifact-card-author-label>{{ authorLabel }}</span>
      </div>
      <div v-if="effectiveSummary" class="movo-artifact-card__summary" data-artifact-card-summary>{{ effectiveSummary }}</div>
      <div v-if="error" class="movo-artifact-card__error" data-artifact-card-error>{{ error }}</div>
      <div class="movo-artifact-card__actions">
        <button type="button" class="movo-artifact-card__btn movo-artifact-card__btn--primary" data-artifact-open @click="open">
          <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M15 3h6v6" /><path d="M10 14 21 3" /><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6" />
          </svg>
          <span>打开路书</span>
        </button>
        <button type="button" class="movo-artifact-card__btn" data-artifact-card-download :disabled="downloading" @click="download">
          <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" /><path d="M7 10l5 5 5-5" /><path d="M12 15V3" />
          </svg>
          <span>{{ downloading ? '下载中…' : '下载' }}</span>
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.movo-artifact-card {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  margin: 12px 0 4px;
  padding: 14px 16px;
  border: 1px solid rgba(37, 99, 235, .18);
  border-radius: 14px;
  background: linear-gradient(180deg, #f8fbff 0%, #ffffff 100%);
  box-shadow: 0 1px 2px rgba(15, 23, 42, .04);
  color: #0f172a;
  max-width: 560px;
}
.movo-artifact-card__glyph {
  flex: none;
  display: grid;
  place-items: center;
  width: 40px;
  height: 40px;
  border-radius: 10px;
  background: #eff6ff;
  color: #2563eb;
}
.movo-artifact-card__body { flex: 1; min-width: 0; }
.movo-artifact-card__head { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
.movo-artifact-card__title { font-size: 14px; font-weight: 700; color: #0f172a; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 100%; }
.movo-artifact-card__badge {
  flex: none;
  display: inline-grid;
  place-items: center;
  height: 19px;
  padding: 0 7px;
  border-radius: 999px;
  background: #dbeafe;
  color: #1d4ed8;
  font-size: 11px;
  font-weight: 700;
  line-height: 1;
}
.movo-artifact-card__author {
  flex: none;
  display: inline-grid;
  place-items: center;
  height: 19px;
  padding: 0 7px;
  border-radius: 999px;
  background: #f1f5f9;
  color: #475569;
  font-size: 11px;
  font-weight: 600;
  line-height: 1;
}
.movo-artifact-card__summary { margin-top: 6px; font-size: 12.5px; line-height: 1.55; color: #475569; word-break: break-word; }
.movo-artifact-card__error { margin-top: 6px; font-size: 12px; color: #b91c1c; }
.movo-artifact-card__actions { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 10px; }
.movo-artifact-card__btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 32px;
  padding: 5px 12px;
  border: 1px solid #cbd5e1;
  border-radius: 9px;
  background: #ffffff;
  color: #334155;
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
  transition: background .15s, border-color .15s, color .15s;
}
.movo-artifact-card__btn:hover:not(:disabled) { background: #f1f5f9; }
.movo-artifact-card__btn:disabled { opacity: .6; cursor: default; }
.movo-artifact-card__btn--primary { border-color: #2563eb; background: #2563eb; color: #ffffff; }
.movo-artifact-card__btn--primary:hover:not(:disabled) { background: #1d4ed8; border-color: #1d4ed8; color: #ffffff; }
</style>
