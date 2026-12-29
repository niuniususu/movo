import assert from 'node:assert/strict'
import test from 'node:test'
import { useChatArtifactActions } from '../src/components/chat/useChatArtifactActions'
import type { ArtifactItem } from '../src/features/execution-v3/domain/delivery'
import type { ChatMessage } from '../src/components/chat/chatMessage'

function actions(calls: string[]) {
  return useChatArtifactActions({
    downloadDocument: () => calls.push('download'),
    openDocumentEditor: () => calls.push('document-editor'),
    openPresentationEditor: () => calls.push('presentation-editor'),
    confirmPresentationPreview: () => {},
    openHtmlPreview: () => {},
    openFilePreview: () => calls.push('file-preview'),
    openMovoArtifact: (id) => calls.push('movo:' + id),
  })
}

test('a legacy artifact directive listed in outputs opens the right-hand artifact preview', () => {
  const calls: string[] = []
  const a = actions(calls)
  const artifact: ArtifactItem = { id: 'art_1', artifactId: 'art_1', ts: 1, kind: 'html', title: '云南路书', filename: '云南路书' }
  a.onArtifactOpen(artifact, { role: 'assistant', content: '' } as ChatMessage, 0)
  a.onArtifactPreviewHtml(artifact)
  assert.deepEqual(calls, ['movo:art_1', 'movo:art_1'])
})

test('artifacts without a MOVO artifactId keep their existing routing', () => {
  const calls: string[] = []
  const a = actions(calls)
  const artifact: ArtifactItem = { id: 'pdf', ts: 1, kind: 'pdf', filename: 'report.pdf', object_path: 'user/report.pdf' }
  a.onArtifactOpen(artifact, { role: 'assistant', content: '' } as ChatMessage, 0)
  assert.deepEqual(calls, ['file-preview'])
})

test('openMessageArtifact resolves a filename reference and opens the preview', () => {
  const calls: string[] = []
  const a = actions(calls)
  const message: any = { documents: [{ id: 'art_road', artifactId: 'art_road', kind: 'html', title: '云南路书', filename: '云南路书.html', object_path: '' }] }
  a.openMessageArtifact(message, '云南路书.html')
  a.openMessageArtifact(message, 'art_road')
  assert.deepEqual(calls, ['movo:art_road', 'movo:art_road'])
})

test('openMessageArtifact opens the file preview for an AssetHub checklist (no artifactId)', () => {
  const calls: string[] = []
  const a = actions(calls)
  const message: any = { documents: [{ id: 'ast_check', kind: 'markdown', filename: 'fulfillment-checklist.md', object_path: 'assets/t/ast_check/v1-checklist.md' }] }
  a.openMessageArtifact(message, 'fulfillment-checklist.md')
  assert.deepEqual(calls, ['file-preview'])
})
