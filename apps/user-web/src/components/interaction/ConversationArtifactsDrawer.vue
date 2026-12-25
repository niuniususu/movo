<script setup lang="ts">
/**
 * Standard "对话产出物" drawer: every deliverable of this conversation in one
 * place — regular artifacts produced by tools, plus the server-side job
 * artifacts (`GET /api/job-artifacts?sessionId=`) of this conversation.
 * Job results are durable on the server and survive reloads/restarts.
 */
import { computed } from 'vue'
import { NDrawer, NDrawerContent } from 'naive-ui'
import type { ArtifactItem } from '../../features/execution-v3/domain/delivery'
import { isImageArtifact } from '../../features/execution-v3/domain/artifactKind'
import { resolveArtifactKind } from '../../features/execution-v3/domain/artifactKind'
import type { JobArtifactPublic } from '../../api/interactionPages'

export interface ConversationArtifactEntry {
  artifact: ArtifactItem
  message: any
  index: number
}

const props = defineProps<{
  show: boolean
  entries: ConversationArtifactEntry[]
  jobs: JobArtifactPublic[]
  loading?: boolean
}>()

const emit = defineEmits<{
  (e: 'update:show', value: boolean): void
  (e: 'artifact-open', entry: ConversationArtifactEntry): void
  (e: 'artifact-download', artifact: ArtifactItem): void
  (e: 'image-preview', src: string, alt: string): void
}>()

const total = computed(() => props.entries.length + props.jobs.length)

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
</script>

<template>
  <n-drawer
    :show="show"
    placement="right"
    :width="'min(92vw, 440px)'"
    class="movo-artifacts-drawer"
    @update:show="(value: boolean) => emit('update:show', value)"
  >
    <n-drawer-content title="对话产出物" closable body-content-style="padding: 0; overflow: hidden;">
      <div class="cad" data-conversation-artifacts>
        <div v-if="total === 0 && loading" class="cad-empty" data-artifacts-loading>
          <p>正在加载产出物…</p>
        </div>
        <div v-else-if="total === 0" class="cad-empty" data-artifacts-empty>
          <div class="cad-empty__icon" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
              <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" /><path d="M14 2v6h6" />
            </svg>
          </div>
          <p>本次对话还没有产出物</p>
          <span>智能体生成的文件、图片和任务结果会汇总到这里。</span>
        </div>

        <template v-else>
          <p class="cad-summary">共 {{ total }} 项产出物</p>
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
.cad { height: calc(100vh - 64px); overflow-y: auto; padding: 14px 16px 28px; background: #fff; color: #0f172a; font-size: 13px; }
.cad-empty { display: flex; flex-direction: column; align-items: center; gap: 6px; padding: 72px 24px; text-align: center; color: #64748b; }
.cad-empty__icon { display: grid; place-items: center; width: 56px; height: 56px; border-radius: 16px; background: #f1f5f9; color: #94a3b8; margin-bottom: 4px; }
.cad-empty p { margin: 0; font-size: 14px; font-weight: 600; color: #334155; }
.cad-empty span { font-size: 12px; }
.cad-summary { margin: 0 0 6px; color: #64748b; font-size: 12px; }
.cad-section { margin-top: 8px; }
.cad-section h4 { margin: 12px 0 6px; font-size: 12px; font-weight: 600; color: #94a3b8; letter-spacing: .04em; }
.cad-row { display: flex; align-items: center; gap: 10px; padding: 10px 8px; border-radius: 10px; border-bottom: 1px solid #f1f5f9; }
.cad-row:hover { background: #f8fafc; }
.cad-thumb { flex: none; display: grid; place-items: center; width: 52px; height: 52px; padding: 0; border: 1px solid #e2e8f0; border-radius: 9px; background: #f8fafc; color: #64748b; overflow: hidden; cursor: pointer; }
.cad-thumb img { width: 100%; height: 100%; object-fit: cover; display: block; }
.cad-info { flex: 1; min-width: 0; }
.cad-name { font-weight: 600; font-size: 13px; color: #1e293b; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.cad-meta { display: flex; gap: 8px; margin-top: 3px; color: #94a3b8; font-size: 11.5px; }
.cad-actions { flex: none; display: flex; gap: 4px; }
.cad-action { flex: none; border: 1px solid #dbeafe; background: #eff6ff; color: #2563eb; border-radius: 8px; padding: 4px 9px; font-size: 12px; cursor: pointer; white-space: nowrap; }
.cad-action:hover { background: #dbeafe; }
.cad-action--ghost { background: #fff; border-color: #e2e8f0; color: #475569; }
.cad-action--ghost:hover { background: #f1f5f9; }
</style>
