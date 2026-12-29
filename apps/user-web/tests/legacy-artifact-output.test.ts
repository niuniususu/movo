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

import { artifactReferences } from '../src/components/chat/artifactReferences'

test('artifactReferences recognises the artifactId, id, filename and relative path', () => {
  const item = { id: 'art_9', artifactId: 'art_9', ts: 1, kind: 'html', filename: '云南路书', title: '云南路书' }
  const refs = artifactReferences([item])
  assert.equal(refs['art_9'], 'art_9')
  assert.equal(refs['云南路书'], 'art_9')
  const withPath = { ...item, id: 'img_1', artifactId: 'art_10', object_path: 't/u/art_10/v1/a.html', relative_path: 'a.html', filename: 'a.html' }
  const refs2 = artifactReferences([withPath])
  assert.equal(refs2['art_10'], 't/u/art_10/v1/a.html')
  assert.equal(refs2['img_1'], 't/u/art_10/v1/a.html')
  assert.equal(refs2['a.html'], 't/u/art_10/v1/a.html')
})