import assert from 'node:assert/strict'
import test from 'node:test'
import { shouldHydrateMessageBlock } from '../src/blocks/messageBlockHydration'

const TASK = {
  id: 'roadbook_task_300664e6e080',
  type: 'task',
  state: 'done',
  messageId: 'msg-24c95140-43b5-40ab-8544-898e2776883d',
}

test('keeps a settled roadbook progress card after reload', () => {
  // The task block is not a tool directive (the old message only carries the
  // booking choice directive), so hydration must keep it even though state=done.
  const scope = { messageId: TASK.messageId, directiveIds: new Set(['roadbook_booking_d938a97e']) }
  assert.equal(shouldHydrateMessageBlock(TASK, scope), true)
})

test('does not hydrate blocks that already have a directive', () => {
  const scope = { messageId: TASK.messageId, directiveIds: new Set([TASK.id]) }
  assert.equal(shouldHydrateMessageBlock(TASK, scope), false)
})

test('does not hydrate blocks of another message', () => {
  const scope = { messageId: 'msg-other', directiveIds: new Set<string>() }
  assert.equal(shouldHydrateMessageBlock(TASK, scope), false)
})

test('never hydrates retired booking choice or receipt cards', () => {
  const scope = { messageId: TASK.messageId, directiveIds: new Set<string>() }
  assert.equal(shouldHydrateMessageBlock({ ...TASK, id: 'roadbook_booking_d938a97e' }, scope), false)
  assert.equal(shouldHydrateMessageBlock({ ...TASK, id: 'roadbook_booking_done_a1ef8d03' }, scope), false)
})

test('without a message id only running blocks are hydrated', () => {
  const scope = { directiveIds: new Set<string>() }
  assert.equal(shouldHydrateMessageBlock(TASK, scope), false)
  assert.equal(shouldHydrateMessageBlock({ ...TASK, state: 'running' }, scope), true)
})

test('ignores malformed rows', () => {
  const scope = { messageId: TASK.messageId, directiveIds: new Set<string>() }
  assert.equal(shouldHydrateMessageBlock(null, scope), false)
  assert.equal(shouldHydrateMessageBlock({ ...TASK, id: '' }, scope), false)
})
