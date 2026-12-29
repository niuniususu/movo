import assert from 'node:assert/strict'
import test from 'node:test'
import {
  artifactImageSources, inlineImageUrls, imageIsInline, resolveArtifactImageSrc,
} from '../src/features/execution-v3/domain/inlineImageArtifacts'
import { safeMarkdownUrl } from '../src/components/chat/markdownLinkPolicy'
import type { ArtifactItem } from '../src/features/execution-v3/domain/delivery'

const poster: ArtifactItem = {
  id: 'm1:a1:image:1', artifactId: 'img_poster_1', ts: 1, kind: 'image',
  filename: 'yunnan-poster.png', url: 'https://cdn.example/poster.png?sig=abc',
}
const second: ArtifactItem = { id: 'm1:a1:image:2', ts: 2, kind: 'image', filename: 'other.png', url: 'https://cdn.example/other.png' }

test('artifact images resolve by id, artifactId, unique filename and encoded artifact url', () => {
  const images = artifactImageSources([poster, second])
  assert.equal(resolveArtifactImageSrc('artifact://m1:a1:image:1', images), poster.url)
  assert.equal(resolveArtifactImageSrc('artifact://img_poster_1', images), poster.url)
  assert.equal(resolveArtifactImageSrc('yunnan-poster.png', images), poster.url)
  assert.equal(resolveArtifactImageSrc('artifact://yunnan-poster.png', images), poster.url)
  assert.equal(resolveArtifactImageSrc('https://elsewhere.example/a.png', images), null)
  assert.equal(resolveArtifactImageSrc('artifact://missing', images), null)
  assert.equal(resolveArtifactImageSrc('https://cdn.example/poster.png?sig=abc', images), null)
})

test('duplicate filenames are not used as a bare-name key', () => {
  const dup: ArtifactItem = { ...second, filename: 'yunnan-poster.png' }
  const images = artifactImageSources([poster, dup])
  assert.equal(images['yunnan-poster.png'], undefined)
  assert.equal(images[poster.id], poster.url)
})

test('artifact:// inline image counts the same image as inline in the output list', () => {
  const images = artifactImageSources([poster, second])
  // Colons must be percent-encoded: markdown-it normalizes `artifact://host:port`.
  const content = '看看这张图\n\n![云南海报](artifact://' + encodeURIComponent(poster.id) + ')'
  const urls = inlineImageUrls(content, images)
  assert.equal(imageIsInline(poster, urls), true)
  assert.equal(imageIsInline(second, urls), false)
  // Without the resolution the custom scheme would never match the delivered URL.
  assert.equal(imageIsInline(poster, inlineImageUrls(content)), false)
})

import MarkdownIt from 'markdown-it'
import { markdownLinkAllowed } from '../src/components/chat/markdownLinkPolicy'

test('the renderer policy keeps artifact:// images and they dereference to the artifact URL', () => {
  const images = artifactImageSources([poster])
  const raw = 'artifact://' + encodeURIComponent(poster.id)
  const withPolicy = new MarkdownIt({ html: false })
  withPolicy.validateLink = markdownLinkAllowed
  const token = withPolicy.parse('![云南海报](' + raw + ')', {}).flatMap(b => b.children || []).find(t => t.type === 'image')
  assert.ok(token, 'image token survives the link validator')
  // markdown-it keeps the encoded scheme; the resolver maps it to the real delivered URL.
  assert.equal(token.attrGet('src'), raw)
  assert.equal(safeMarkdownUrl(resolveArtifactImageSrc(token.attrGet('src') || '', images) || ''), poster.url)
  // The old renderer policy rejected any non-http(s) scheme, so the image became alt text.
  const oldPolicy = new MarkdownIt({ html: false })
  oldPolicy.validateLink = value => Boolean(safeMarkdownUrl(value)) || value.startsWith('sandbox:/') || !/^[a-z][a-z0-9+.-]*:/i.test(value)
  const withoutPolicy = oldPolicy.parse('![x](' + raw + ')', {}).flatMap(b => b.children || []).find(t => t.type === 'image')
  assert.equal(withoutPolicy, undefined, 'the old policy drops the image token entirely')
  // An unencoded colon is normalized by markdown-it; artifact ids must be encodeURIComponent'ed.
  const defaultParser = new MarkdownIt({ html: false })
  const withColons = defaultParser.parse('![x](artifact://m1:a1:image:1)', {}).flatMap(b => b.children || []).find(t => t.type === 'image')
  assert.notEqual(withColons.attrGet('src'), 'artifact://m1:a1:image:1')
  assert.equal(markdownLinkAllowed('javascript:alert(1)'), false)
  assert.equal(markdownLinkAllowed('https://example.test/a.png'), true)
})
