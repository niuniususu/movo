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

test('without a message id only running blocks born with this turn are hydrated', () => {
  const hostStartedAt = Date.parse('2026-12-29T14:14:52.000Z')
  const scope = { directiveIds: new Set<string>(), hostStartedAt }
  assert.equal(shouldHydrateMessageBlock(TASK, scope), false)
  assert.equal(
    shouldHydrateMessageBlock(
      { ...TASK, state: 'running', createdAt: '2026-12-29T14:14:53.000Z' },
      scope,
    ),
    true,
  )
})

test('without a message id a stuck running block of an earlier turn never leaks in', () => {
  const hostStartedAt = Date.parse('2026-12-29T14:14:52.000Z')
  const scope = { directiveIds: new Set<string>(), hostStartedAt }
  // A progress card left in `running` by an interrupted earlier turn (born 10
  // minutes before this turn started) must not appear under the new message.
  const stale = {
    ...TASK,
    id: 'image_design_image_4d635bcb',
    type: 'image',
    state: 'running',
    messageId: 'msg-5323c30d-3057-42e9-a572-e6d92fb1c953',
    createdAt: '2026-12-29T14:04:37.504Z',
    updatedAt: '2026-12-29T14:04:39.007Z',
  }
  assert.equal(shouldHydrateMessageBlock(stale, scope), false)
  // Once the new message has its own id, attribution is exact either way.
  assert.equal(shouldHydrateMessageBlock(stale, { ...scope, messageId: 'msg-new' }), false)
})

test('without a message id the fallback fails closed when timestamps are missing', () => {
  const scope = { directiveIds: new Set<string>(), hostStartedAt: Date.parse('2026-12-29T14:14:52.000Z') }
  assert.equal(shouldHydrateMessageBlock({ ...TASK, state: 'running' }, scope), false)
  assert.equal(
    shouldHydrateMessageBlock(
      { ...TASK, state: 'running', createdAt: '2026-12-29T14:14:53.000Z' },
      { directiveIds: new Set<string>() },
    ),
    false,
  )
})

test('ignores malformed rows', () => {
  const scope = { messageId: TASK.messageId, directiveIds: new Set<string>() }
  assert.equal(shouldHydrateMessageBlock(null, scope), false)
  assert.equal(shouldHydrateMessageBlock({ ...TASK, id: '' }, scope), false)
})
