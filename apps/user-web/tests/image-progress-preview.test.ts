/**
 * Regression guards for two poster/image-generation UX defects:
 *
 * 1. The live progress card never appeared for a turn whose only tool call was
 *    image generation: AssistantMessageBody mounted the card stream (and thus
 *    ChatBlocks' live-block poll) only when a completed-tool directive already
 *    existed (`cards.length`), so the running `image` block written directly to
 *    the store had no host to render it until the tool finished.
 * 2. Clicking a produced image opened a new browser tab (`target="_blank"`)
 *    instead of the in-page image preview lightbox.
 */
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import test from 'node:test'
import { shouldHydrateMessageBlock } from '../src/blocks/messageBlockHydration'

const read = (path: string): string => readFileSync(resolve(process.cwd(), path), 'utf8')

test('a live message mounts the block host before any completed-tool card exists', () => {
  const body = read('src/components/chat/AssistantMessageBody.vue')
  assert.match(body, /v-if="cards\.length \|\| live"/)
  // The live-block poll must still be fed by the message id and auth token.
  assert.match(body, /:message-id="message\.message_id"/)
  assert.match(body, /:live="live"/)
})

test('a running image block is discovered live while the turn streams', () => {
  const running = {
    id: 'image_design_image_4f0250ad',
    type: 'image',
    state: 'running',
    messageId: 'msg-655258e2-f40e-4b86-8af4-3313a630c4a3',
    createdAt: '2026-12-29T14:14:53.000Z',
  }
  // No directive yet (tool still running): exact message attribution keeps it.
  assert.equal(shouldHydrateMessageBlock(running, { messageId: running.messageId, directiveIds: new Set() }), true)
  // Before X-Message-Id arrives, a running block born with this turn is still safe to show.
  assert.equal(shouldHydrateMessageBlock(running, {
    messageId: '', directiveIds: new Set(), hostStartedAt: Date.parse('2026-12-29T14:14:52.000Z'),
  }), true)
  // A stale running block from an earlier turn is never attached to this one.
  assert.equal(shouldHydrateMessageBlock({ ...running, createdAt: '2026-12-29T14:04:37.504Z' }, {
    messageId: '', directiveIds: new Set(), hostStartedAt: Date.parse('2026-12-29T14:14:52.000Z'),
  }), false)
  // Once the completed tool directive references the same id it is deduped.
  assert.equal(shouldHydrateMessageBlock(running, { messageId: running.messageId, directiveIds: new Set([running.id]) }), false)
  // A settled block of another message never leaks into this host.
  assert.equal(shouldHydrateMessageBlock({ ...running, state: 'done' }, { messageId: 'msg-other', directiveIds: new Set() }), false)
})

test('image blocks render the in-chat progress UI while running', () => {
  const media = read('src/components/blocks/MediaBlocks.vue')
  assert.match(media, /data-image-generating/)
  assert.match(media, /role="progressbar"/)
  assert.match(media, /data-image-gen-percent/)
  assert.match(media, /data-image-gen-stage/)
})

test('produced images preview in-page instead of opening a new tab', () => {
  const media = read('src/components/blocks/MediaBlocks.vue')
  // No image anchor may navigate away from the conversation.
  assert.doesNotMatch(media, /<a[\s\S]{0,400}?blk-image__link/)
  assert.doesNotMatch(media, /<a[\s\S]{0,400}?blk-image__gallery-link/)
  assert.doesNotMatch(media, /target="_blank"[\s\S]{0,200}?<img/)
  // Both the single image and every gallery item emit the preview payload.
  assert.match(media, /@click="emit\('preview', \{ src: safeSrc, alt: imageAlt \}\)"/)
  assert.match(media, /@click="emit\('preview', \{ src: item\.src, alt: item\.alt \}\)"/)
  assert.match(media, /\(e: 'preview', payload: \{ src: string; alt: string \}\): void/)
})

test('the image block renders its tool-provided actions (换一张)', () => {
  const media = read('src/components/blocks/MediaBlocks.vue')
  assert.match(media, /const imageActions = computed<BlockAction\[\]>\(/)
  assert.match(media, /v-for="action in imageActions"/)
  assert.match(media, /@click="emit\('action', action\)"/)
  // The shell only shows a footer slot when the image actually has actions.
  assert.match(media, /blockType === 'image' && imageActions\.length/)
})

test('the preview event reaches ChatWindow lightbox through the block chain', () => {
  const renderer = read('src/components/blocks/BlockRenderer.vue')
  const host = read('src/components/blocks/ChatBlocks.vue')
  const body = read('src/components/chat/AssistantMessageBody.vue')
  const window = read('src/components/ChatWindow.vue')
  assert.match(renderer, /component\.value === MediaBlocks \? \{ preview: onPreview \}/)
  assert.match(renderer, /v-on="previewListeners"/)
  assert.match(host, /@preview="payload => emit\('image-preview', payload\)"/)
  assert.match(body, /@image-preview="payload => emit\('image-preview', payload\)"/)
  assert.match(window, /@image-preview="\(\{ src, alt \}\) => openImagePreview\(src, alt, msg\)"/)
  assert.match(window, /<AssistantImagePreview/)
})
