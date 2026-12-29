/**
 * Regression guards for live process cards (image / poster generation).
 *
 * A long-running image block is ONE block id: it starts `running` (progress
 * bar) and is updated in place to `done` (the picture) / `failed`. While the
 * assistant message is still streaming, a process card that is already on
 * screen must stay visible through that transition instead of disappearing and
 * reappearing later as a "new" image card.
 */
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import test from 'node:test'
import {
  isProcessBlockState,
  liveRenderedEntries,
  nextStickyProcessIds,
} from '../src/blocks/liveProcessCards'

const read = (path: string): string => readFileSync(resolve(process.cwd(), path), 'utf8')

test('running / queued / exporting are process states; settled states are not', () => {
  for (const state of ['running', 'queued', 'exporting', 'RUNNING']) assert.equal(isProcessBlockState(state), true, state)
  for (const state of ['done', 'failed', 'submitted', 'pending', '', undefined, null]) {
    assert.equal(isProcessBlockState(state), false, String(state))
  }
})

test('a running image card stays visible when it settles (running → done) in place', () => {
  const entries = [
    { id: 'img-1', state: 'running' },
    { id: 'artifact-1', state: 'done' }, // settled card that was never a process card
  ]
  const sticky = nextStickyProcessIds(new Set(), entries, true)
  assert.deepEqual([...sticky], ['img-1'])

  // The tool finished: the SAME block id is now done and carries the image.
  const settled = entries.map(e => e.id === 'img-1' ? { ...e, state: 'done' } : e)
  const visible = liveRenderedEntries(settled, sticky, e => e)
  assert.deepEqual(visible.map(e => e.id), ['img-1'])
  assert.equal(visible[0].state, 'done')
})

test('a failed process card also stays visible; a card never shown live waits for the message end', () => {
  const sticky = nextStickyProcessIds(new Set(), [{ id: 'img-1', state: 'running' }], true)
  const failed = [{ id: 'img-1', state: 'failed' }, { id: 'other-1', state: 'done' }]
  assert.deepEqual(liveRenderedEntries(failed, sticky, e => e).map(e => e.id), ['img-1'])
})

test('sticky ids reset when the message is no longer live', () => {
  const running = nextStickyProcessIds(new Set(), [{ id: 'img-1', state: 'running' }], true)
  assert.deepEqual([...running], ['img-1'])
  const ended = nextStickyProcessIds(running, [{ id: 'img-1', state: 'done' }], false)
  assert.equal(ended.size, 0)
})

test('ChatBlocks keeps already-shown process cards visible through their terminal transition', () => {
  const host = read('src/components/blocks/ChatBlocks.vue')
  assert.match(host, /import \{[\s\S]{0,120}isProcessBlockState,[\s\S]{0,120}liveRenderedEntries,[\s\S]{0,120}nextStickyProcessIds,[\s\S]{0,80}from '\.\.\/\.\.\/blocks\/liveProcessCards'/)
  assert.match(host, /const stickyProcessIds = ref<Set<string>>\(new Set\(\)\)/)
  assert.match(host, /const next = nextStickyProcessIds\(stickyProcessIds\.value, visibleEntries\.value\.map\(cardStateOf\), Boolean\(live\)\)/)
  assert.match(host, /return liveRenderedEntries\(\s*visibleEntries\.value\.filter\(entry => Boolean\(entry\.block\)\),\s*sticky,\s*cardStateOf,?\s*\)/)
  // The old rule dropped the card the moment it settled: `return PROCESS_STATES.has(...)`.
  assert.doesNotMatch(host, /return PROCESS_STATES\.has\(String\(block\.state \|\| ''\)\)/)
})

test('one image block renders progress and the finished picture with the same renderer', () => {
  const media = read('src/components/blocks/MediaBlocks.vue')
  assert.match(media, /const imageGenerating = computed\(\(\) => \['pending', 'queued', 'running'\]\.includes\(imageState\.value\)\)/)
  assert.match(media, /v-if="imageGenerating"/)
  assert.match(media, /v-else-if="imageGenFailed"/)
  assert.match(media, /v-else-if="hasImageList"/)
  assert.match(media, /v-else-if="safeSrc && !imageFailed"/)
})
