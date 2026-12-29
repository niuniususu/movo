<script setup lang="ts">
/**
 * Standard "文件与成果" drawer: everything this conversation produced OR the
 * user uploaded — user uploads (images / documents), generated images (image
 * blocks, e.g. posters), regular artifacts produced by tools, server-side job
 * artifacts (`GET /api/job-artifacts?sessionId=`) and editable HTML documents
 * / 路书 (`GET /api/artifacts?sessionId=`, T-0096). Server data is durable and
 * survives reloads/restarts.
 *
 * `docs` is supplied by InteractionDrawerHost (so the toolbar badge and this
 * drawer always show the same total). When used standalone without the prop
 * the drawer fetches the list itself while open.
 */
import { computed, onUnmounted, ref, watch } from 'vue'
import { NDrawer, NDrawerContent } from 'naive-ui'
import type { ArtifactItem } from '../../features/execution-v3/domain/delivery'
import { isImageArtifact } from '../../features/execution-v3/domain/artifactKind'
import { resolveArtifactKind } from '../../features/execution-v3/domain/artifactKind'
import type { JobArtifactPublic } from '../../api/interactionPages'
import type { ArtifactSummary } from '../../api/artifactDocs'
import { listArtifacts } from '../../api/artifactDocs'
import { artifactRuntime, noteArtifactMeta, requestOpenArtifact } from '../artifact/artifactStore'

export interface ConversationArtifactEntry {
  artifact: ArtifactItem
  message: any
  index: number
}

/** A file the user uploaded in this conversation (image or document). */
export interface ConversationUploadEntry {
  key: string
  artifact: ArtifactItem
  message: any
  index: number
  isImage: boolean
  src: string
  name: string
}

/** One image produced by the conversation (e.g. a generated poster). */
export interface ConversationImageEntry {
  key: string
  src: string
  title: string
  subtitle: string
  blockId: string
}

const props = withDefaults(defineProps<{
  show: boolean
  entries: ConversationArtifactEntry[]
  jobs: JobArtifactPublic[]
  uploads?: ConversationUploadEntry[]
  images?: ConversationImageEntry[]
  loading?: boolean
  /** Server-side editable HTML documents of this conversation (from InteractionDrawerHost). */
  docs?: ArtifactSummary[]
  /** Conversation that owns this drawer (used to scope the artifact-open request). */
  sessionId?: string
}>(), {
  loading: false,
  uploads: () => [],
  images: () => [],
})

const emit = defineEmits<{
  (e: 'update:show', value: boolean): void
  (e: 'artifact-open', entry: ConversationArtifactEntry): void
  (e: 'artifact-download', artifact: ArtifactItem): void
  (e: 'image-preview', src: string, alt: string): void
  (e: 'upload-open', entry: ConversationUploadEntry): void
}>()

const localDocs = ref<ArtifactSummary[]>([])
const docsLoading = ref(false)
let docsTimer: number | undefined
let docsSeq = 0

const docItems = computed<ArtifactSummary[]>(() => (Array.isArray(props.docs) ? props.docs : localDocs.value))
const uploadItems = computed<ConversationUploadEntry[]>(() => props.uploads || [])
const imageItems = computed<ConversationImageEntry[]>(() => props.images || [])
const total = computed(() =>
  props.entries.length + props.jobs.length + docItems.value.length + uploadItems.value.length + imageItems.value.length,
)
const effectiveLoading = computed(() => Boolean(props.loading) || docsLoading.value)

async function refreshDocs(): Promise<void> {
  if (Array.isArray(props.docs)) return
  const sid = artifactRuntime.sessionId
  if (!sid) { localDocs.value = []; docsLoading.value = false; return }
  const seq = ++docsSeq
  docsLoading.value = true
  try {
    const items = await listArtifacts(sid, { authToken: artifactRuntime.authToken })
    if (seq !== docsSeq || artifactRuntime.sessionId !== sid) return
    localDocs.value = items
    for (const item of items) {
      noteArtifactMeta({
        artifactId: item.artifactId,
        version: item.currentVersion,
        title: item.title,
        author: item.lastAuthor,
        kind: item.kind,
        summary: item.latestSummary,
        updatedAt: item.updatedAt || null,
      })
    }
  } catch {
    // Keep whatever was listed before; the next poll retries while open.
  } finally {
    if (seq === docsSeq) docsLoading.value = false
  }
}

function stopDocsPoll(): void {
  if (docsTimer !== undefined) {
    window.clearInterval(docsTimer)
    docsTimer = undefined
  }
}

watch(() => [props.show, Array.isArray(props.docs) ? 'prop' : 'self'] as const, ([show]) => {
  stopDocsPoll()
  if (!show) return
  void refreshDocs()
  if (!Array.isArray(props.docs)) {
    docsTimer = window.setInterval(() => { if (props.show) void refreshDocs() }, 3000)
  }
}, { immediate: true })

onUnmounted(stopDocsPoll)

function nameOf(entry: ConversationArtifactEntry): string {
  const a = entry.artifact
  return a.title || a.filename || a.relative_path || a.kind || '未命名产出物'
}
function srcOf(entry: ConversationArtifactEntry): string {
  const a = entry.artifact
  return a.signed_url || a.url || ''
}
function isImage(entry: ConversationArtifactEntry): boolean {
  return isImageArtifact(entry.artifact)
}
function kindOf(entry: ConversationArtifactEntry): string {
  return String(resolveArtifactKind(entry.artifact) || entry.artifact.kind || '文件').toUpperCase()
}
function onThumbClick(entry: ConversationArtifactEntry): void {
  if (isImage(entry) && srcOf(entry)) emit('image-preview', srcOf(entry), nameOf(entry))
  else emit('artifact-open', entry)
}
function onOpen(entry: ConversationArtifactEntry): void {
  emit('artifact-open', entry)
}
function jobName(job: JobArtifactPublic): string {
  return job.title || job.fileName || '生成结果'
}
function docTitle(doc: ArtifactSummary): string {
  return doc.title || '未命名路书'
}
function docAuthor(doc: ArtifactSummary): string {
  return doc.lastAuthor === 'user' ? '我' : 'AI'
}
function formatUpdated(value?: string | null): string {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}
function openDoc(doc: ArtifactSummary): void {
  if (!doc || !doc.artifactId) return
  // Close this drawer first, then ask the chat pane to open the ArtifactDrawer.
  emit('update:show', false)
  requestOpenArtifact(doc.artifactId, props.sessionId || artifactRuntime.sessionId)
}
</script>

<template>
  <n-drawer
    :show="show"
    placement="right"
    :width="'min(92vw, 440px)'"
    class="movo-artifacts-drawer"
    @update:show="(value: boolean) => emit('update:show', value)"
  >
    <n-drawer-content title="文件与成果" closable body-content-style="padding: 0; overflow: hidden;">
      <div class="cad" data-conversation-artifacts>
        <div v-if="total === 0 && effectiveLoading" class="cad-empty" data-artifacts-loading>
          <p>正在加载文件与成果…</p>
        </div>
        <div v-else-if="total === 0" class="cad-empty" data-artifacts-empty>
          <div class="cad-empty__icon" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
              <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" /><path d="M14 2v6h6" />
            </svg>
          </div>
          <p>本次对话还没有文件或成果</p>
          <span>你上传的文件，以及对话生成的图片、文档和结果都会汇总到这里。</span>
        </div>

        <template v-else>
          <p class="cad-summary" data-artifacts-total :data-artifacts-total-count="total">共 {{ total }} 项文件与成果</p>
          <section v-if="uploadItems.length" class="cad-section" data-artifact-uploads :data-artifact-uploads-count="uploadItems.length">
            <h4>用户上传</h4>
            <div
              v-for="item in uploadItems"
              :key="item.key"
              class="cad-row"
              :data-artifact-upload="item.key"
              :data-artifact-upload-kind="item.isImage ? 'image' : 'document'"
            >
              <button type="button" class="cad-thumb" :title="item.name" @click="emit('upload-open', item)">
                <img v-if="item.isImage && item.src" :src="item.src" :alt="item.name" loading="lazy" />
                <svg v-else viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                  <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" /><path d="M14 2v6h6" /><path d="M8 13h8M8 17h5" />
                </svg>
              </button>
              <div class="cad-info">
                <div class="cad-name" :title="item.name">{{ item.name }}</div>
                <div class="cad-meta"><span>{{ item.isImage ? '上传图片' : '上传文档' }}</span></div>
              </div>
              <div class="cad-actions">
                <button type="button" class="cad-action" @click="emit('upload-open', item)">打开</button>
              </div>
            </div>
          </section>
          <section v-if="imageItems.length" class="cad-section" data-artifact-images :data-artifact-images-count="imageItems.length">
            <h4>生成图片</h4>
            <div
              v-for="img in imageItems"
              :key="img.key"
              class="cad-row cad-row--image"
              :data-artifact-image="img.blockId"
              :data-artifact-image-src="img.src"
            >
              <button type="button" class="cad-thumb" :title="img.title" @click="emit('image-preview', img.src, img.title)">
                <img :src="img.src" :alt="img.title" loading="lazy" />
              </button>
              <div class="cad-info">
                <div class="cad-name" :title="img.title">{{ img.title }}</div>
                <div class="cad-meta">
                  <span>对话生成</span>
                  <span v-if="img.subtitle">{{ img.subtitle }}</span>
                </div>
              </div>
              <div class="cad-actions">
                <button type="button" class="cad-action" @click="emit('image-preview', img.src, img.title)">查看大图</button>
              </div>
            </div>
          </section>
          <section v-if="docItems.length" class="cad-section" data-artifact-docs>
            <h4>可编辑文档</h4>
            <div
              v-for="doc in docItems"
              :key="doc.artifactId"
              class="cad-row cad-row--doc"
              :data-artifact-doc="doc.artifactId"
              :data-artifact-doc-version="doc.currentVersion"
              role="button"
              tabindex="0"
              :title="docTitle(doc)"
              @click="openDoc(doc)"
              @keydown.enter.prevent="openDoc(doc)"
              @keydown.space.prevent="openDoc(doc)"
            >
              <span class="cad-thumb cad-thumb--doc" aria-hidden="true">
                <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
                  <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" /><path d="M14 2v6h6" /><path d="M8 13h8M8 17h5" />
                </svg>
              </span>
              <div class="cad-info">
                <div class="cad-name" :title="docTitle(doc)" data-artifact-doc-title>{{ docTitle(doc) }}</div>
                <div class="cad-meta">
                  <span class="cad-doc-version" data-artifact-doc-badge>v{{ doc.currentVersion }}</span>
                  <span>{{ docAuthor(doc) }}</span>
                  <span v-if="doc.updatedAt">{{ formatUpdated(doc.updatedAt) }}</span>
                </div>
                <div v-if="doc.latestSummary" class="cad-doc-summary" data-artifact-doc-summary>{{ doc.latestSummary }}</div>
              </div>
              <div class="cad-actions">
                <button type="button" class="cad-action" data-artifact-doc-open @click.stop="openDoc(doc)">打开</button>
              </div>
            </div>
          </section>
          <section v-if="jobs.length" class="cad-section">
            <h4>生成结果</h4>
            <div v-for="job in jobs" :key="job.id || job.jobId" class="cad-row cad-row--image" :data-artifact-job="job.jobId" :data-artifact-id="job.id">
              <button type="button" class="cad-thumb" :title="jobName(job)" @click="emit('image-preview', job.url, jobName(job))">
                <img :src="job.url" :alt="jobName(job)" loading="lazy" />
              </button>
              <div class="cad-info">
                <div class="cad-name" :title="jobName(job)">{{ jobName(job) }}</div>
                <div class="cad-meta">
                  <span>生成结果</span>
                  <span v-if="job.width && job.height">{{ job.width }} × {{ job.height }} px</span>
                  <span v-if="job.fileName">{{ job.fileName }}</span>
                </div>
              </div>
              <div class="cad-actions">
                <button type="button" class="cad-action" @click="emit('image-preview', job.url, jobName(job))">查看大图</button>
              </div>
            </div>
          </section>
          <section v-if="entries.length" class="cad-section">
            <h4>文件与文档</h4>
            <div v-for="entry in entries" :key="entry.artifact.id" class="cad-row" :data-artifact-row="entry.artifact.id">
              <button type="button" class="cad-thumb" :title="nameOf(entry)" @click="onThumbClick(entry)">
                <img v-if="isImage(entry) && srcOf(entry)" :src="srcOf(entry)" :alt="nameOf(entry)" loading="lazy" />
                <svg v-else viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                  <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" /><path d="M14 2v6h6" />
                </svg>
              </button>
              <div class="cad-info">
                <div class="cad-name" :title="nameOf(entry)">{{ nameOf(entry) }}</div>
                <div class="cad-meta"><span>{{ kindOf(entry) }}</span></div>
              </div>
              <div class="cad-actions">
                <button type="button" class="cad-action" @click="onOpen(entry)">打开</button>
                <button type="button" class="cad-action cad-action--ghost" @click="emit('artifact-download', entry.artifact)">下载</button>
              </div>
            </div>
          </section>
        </template>
      </div>
    </n-drawer-content>
  </n-drawer>
</template>

<style scoped>
.cad { height: calc(100vh - 64px); overflow-y: auto; padding: 14px 16px 28px; background: var(--m-bg, #fff); color: var(--m-text, #0f172a); font-size: 13px; }
.cad-empty { display: flex; flex-direction: column; align-items: center; gap: 6px; padding: 72px 24px; text-align: center; color: var(--m-muted, #64748b); }
.cad-empty__icon { display: grid; place-items: center; width: 56px; height: 56px; border-radius: 16px; background: var(--m-bg-subtle, #f1f5f9); color: var(--m-muted, #94a3b8); margin-bottom: 4px; }
.cad-empty p { margin: 0; font-size: 14px; font-weight: 600; color: var(--m-text, #334155); }
.cad-empty span { font-size: 12px; }
.cad-summary { margin: 0 0 6px; color: var(--m-muted, #64748b); font-size: 12px; }
.cad-section { margin-top: 8px; }
.cad-section h4 { margin: 12px 0 6px; font-size: 12px; font-weight: 600; color: var(--m-muted, #94a3b8); letter-spacing: .04em; }
.cad-row { display: flex; align-items: center; gap: 10px; padding: 10px 8px; border-radius: 10px; border-bottom: 1px solid var(--m-border, #f1f5f9); }
.cad-row:hover { background: var(--m-bg-soft, #f8fafc); }
.cad-row--doc { cursor: pointer; }
.cad-row--doc:hover { background: var(--m-primary-soft, #f0f7ff); }
.cad-thumb { flex: none; display: grid; place-items: center; width: 52px; height: 52px; padding: 0; border: 1px solid var(--m-border, #e2e8f0); border-radius: 9px; background: var(--m-bg-soft, #f8fafc); color: var(--m-muted, #64748b); overflow: hidden; cursor: pointer; }
.cad-thumb--doc { background: var(--m-primary-soft, #eff6ff); border-color: var(--m-primary-border, #bfdbfe); color: var(--m-primary, #2563eb); }
.cad-thumb img { width: 100%; height: 100%; object-fit: cover; display: block; }
.cad-info { flex: 1; min-width: 0; }
.cad-name { font-weight: 600; font-size: 13px; color: var(--m-text-strong, #1e293b); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.cad-meta { display: flex; gap: 8px; align-items: center; margin-top: 3px; color: var(--m-muted, #94a3b8); font-size: 11.5px; }
.cad-doc-version { display: inline-grid; place-items: center; height: 17px; padding: 0 6px; border-radius: 999px; background: var(--m-primary-light, #dbeafe); color: var(--m-primary-hover, #1d4ed8); font-size: 10.5px; font-weight: 700; line-height: 1; }
.cad-doc-summary { margin-top: 4px; color: var(--m-muted, #64748b); font-size: 12px; line-height: 1.5; overflow: hidden; text-overflow: ellipsis; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; }
.cad-actions { flex: none; display: flex; gap: 4px; }
.cad-action { flex: none; border: 1px solid var(--m-primary-border, #dbeafe); background: var(--m-primary-soft, #eff6ff); color: var(--m-primary, #2563eb); border-radius: 8px; padding: 4px 9px; font-size: 12px; cursor: pointer; white-space: nowrap; }
.cad-action:hover { background: var(--m-primary-light, #dbeafe); }
.cad-action--ghost { background: var(--m-bg, #fff); border-color: var(--m-border, #e2e8f0); color: var(--m-text, #475569); }
.cad-action--ghost:hover { background: var(--m-bg-soft, #f1f5f9); }
</style>
