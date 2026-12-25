/**
 * Conversation-level registry of finished job images.
 *
 * JobCards keeps the live state of each target-application job it is
 * subscribed to; when a job reaches `done` with an image it records a light
 * entry here so the standard "对话产出物" drawer can list finished results
 * alongside regular artifacts. Entries are per browser session (the job hub
 * itself lives in chat-api memory); nothing here is persisted.
 */
import { reactive } from 'vue'
import type { JobState } from '../../api/interactionPages'

export interface JobArtifact {
  jobId: string
  title: string
  imageUrl: string
  fileName?: string
  width?: number
  height?: number
}

export const jobResults = reactive<Record<string, JobArtifact>>({})

export function rememberJobResult(jobId: string, fallbackTitle: string, state: JobState | undefined): void {
  if (!jobId || !state || state.status !== 'done' || !state.imageUrl) return
  const detail = state.detail && typeof state.detail === 'object' ? state.detail : {}
  jobResults[jobId] = {
    jobId,
    title: state.title || fallbackTitle || '生成结果',
    imageUrl: state.imageUrl,
    fileName: typeof detail.downloadName === 'string' ? detail.downloadName : undefined,
    width: typeof detail.width === 'number' ? detail.width : undefined,
    height: typeof detail.height === 'number' ? detail.height : undefined,
  }
}
