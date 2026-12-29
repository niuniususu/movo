/**
 * Pure-logic tests for the config-drawer registry (no component mounting).
 * Run: node <pnpm.cjs> --dir apps/user-web exec esbuild tests/config-drawer.test.ts --bundle --platform=node --format=esm --outfile=.tmp-config-drawer.test.mjs && node .tmp-config-drawer.test.mjs
 */
import assert from 'node:assert/strict'
import test from 'node:test'
import {
  activeDrawerIdForScope,
  claimDrawerSurface,
  clearDrawerCandidates,
  drawerSurfaceOwner,
  clearOpenDrawerRequest,
  openDrawerRequest,
  publishDrawerCandidate,
  requestOpenDrawer,
  requestedDrawerIdForScope,
  withdrawDrawerCandidate,
} from '../src/blocks/drawerRegistry'

test('picks the candidate with the newest updatedAt within one scope', () => {
  clearDrawerCandidates()
  publishDrawerCandidate({ blockId: 'b-old', sessionId: 's1', updatedAt: 1000, seq: 9, state: 'pending' })
  publishDrawerCandidate({ blockId: 'b-new', sessionId: 's1', updatedAt: 2000, seq: 1, state: 'pending' })
  assert.equal(activeDrawerIdForScope('s1'), 'b-new')
})

test('updatedAt wins over a larger seq; equal updatedAt falls back to seq', () => {
  clearDrawerCandidates()
  publishDrawerCandidate({ blockId: 'b-seq', sessionId: 's1', updatedAt: 1000, seq: 99 })
  publishDrawerCandidate({ blockId: 'b-time', sessionId: 's1', updatedAt: 1001, seq: 1 })
  assert.equal(activeDrawerIdForScope('s1'), 'b-time')
  publishDrawerCandidate({ blockId: 'b-seq-hi', sessionId: 's1', updatedAt: 1001, seq: 5 })
  assert.equal(activeDrawerIdForScope('s1'), 'b-seq-hi')
})

test('missing/invalid updatedAt counts as 0 and still compares seq', () => {
  clearDrawerCandidates()
  publishDrawerCandidate({ blockId: 'b-a', sessionId: 's1', seq: 2 })
  publishDrawerCandidate({ blockId: 'b-b', sessionId: 's1', updatedAt: Number.NaN, seq: 3 })
  assert.equal(activeDrawerIdForScope('s1'), 'b-b')
})

test('scopes are isolated; missing sessionId maps to the empty scope', () => {
  clearDrawerCandidates()
  publishDrawerCandidate({ blockId: 'b-a', sessionId: 's1', updatedAt: 5000, seq: 1 })
  publishDrawerCandidate({ blockId: 'b-b', sessionId: 's2', updatedAt: 100, seq: 1 })
  publishDrawerCandidate({ blockId: 'b-c', updatedAt: 200, seq: 1 })
  assert.equal(activeDrawerIdForScope('s1'), 'b-a')
  assert.equal(activeDrawerIdForScope('s2'), 'b-b')
  assert.equal(activeDrawerIdForScope(''), 'b-c')
  assert.equal(activeDrawerIdForScope('unknown'), '')
})

test('re-publishing the same block refreshes its state and can make it active', () => {
  clearDrawerCandidates()
  publishDrawerCandidate({ blockId: 'b-a', sessionId: 's1', updatedAt: 100, seq: 1, state: 'pending' })
  publishDrawerCandidate({ blockId: 'b-b', sessionId: 's1', updatedAt: 200, seq: 2, state: 'pending' })
  assert.equal(activeDrawerIdForScope('s1'), 'b-b')
  publishDrawerCandidate({ blockId: 'b-a', sessionId: 's1', updatedAt: 300, seq: 3, state: 'submitted' })
  assert.equal(activeDrawerIdForScope('s1'), 'b-a')
})

test('withdraw removes a candidate and cleans up the empty scope', () => {
  clearDrawerCandidates()
  publishDrawerCandidate({ blockId: 'b-a', sessionId: 's1', updatedAt: 100, seq: 1 })
  publishDrawerCandidate({ blockId: 'b-b', sessionId: 's1', updatedAt: 200, seq: 2 })
  withdrawDrawerCandidate('s1', 'b-b')
  assert.equal(activeDrawerIdForScope('s1'), 'b-a')
  withdrawDrawerCandidate('s1', 'b-a')
  assert.equal(activeDrawerIdForScope('s1'), '')
  withdrawDrawerCandidate('s1', 'not-there')
  assert.equal(activeDrawerIdForScope('s1'), '')
})

test('explicit candidates bypass the registry and are filtered by scope', () => {
  clearDrawerCandidates()
  publishDrawerCandidate({ blockId: 'registry-block', sessionId: 's1', updatedAt: 99999, seq: 99 })
  const list = [
    { blockId: 'pure-a', sessionId: 's1', updatedAt: 10, seq: 1 },
    { blockId: 'pure-b', sessionId: 's1', updatedAt: 10, seq: 4 },
    { blockId: 'other', sessionId: 's2', updatedAt: 999999, seq: 999 },
  ]
  assert.equal(activeDrawerIdForScope('s1', list), 'pure-b')
  assert.equal(activeDrawerIdForScope('s2', list), 'other')
  assert.equal(activeDrawerIdForScope('s3', list), '')
  assert.equal(activeDrawerIdForScope('s1', []), '')
})

test('ignores malformed candidates instead of throwing', () => {
  clearDrawerCandidates()
  publishDrawerCandidate(null as any)
  publishDrawerCandidate({ blockId: '', sessionId: 's1', updatedAt: 10 } as any)
  assert.equal(activeDrawerIdForScope('s1'), '')
  publishDrawerCandidate({ blockId: 'ok', sessionId: 's1', updatedAt: 10, seq: 1 })
  assert.equal(activeDrawerIdForScope('s1'), 'ok')
})

test('explicit open request records the block and bumps a nonce on every click', () => {
  clearDrawerCandidates()
  assert.equal(requestedDrawerIdForScope('s1'), '')
  assert.equal(openDrawerRequest('s1', 'b-a'), 0)
  requestOpenDrawer('s1', 'b-a')
  const first = openDrawerRequest('s1', 'b-a')
  assert.ok(first > 0)
  assert.equal(requestedDrawerIdForScope('s1'), 'b-a')
  requestOpenDrawer('s1', 'b-a')
  const second = openDrawerRequest('s1', 'b-a')
  assert.ok(second > first)
  assert.equal(requestedDrawerIdForScope('s1'), 'b-a')
  assert.equal(openDrawerRequest('s1', 'b-other'), 0)
  // Other scopes are untouched by the request.
  assert.equal(requestedDrawerIdForScope('s2'), '')
  assert.equal(openDrawerRequest('s2', 'b-a'), 0)
})

test('open requests are isolated per scope and the latest requested block wins', () => {
  clearDrawerCandidates()
  requestOpenDrawer('s1', 'b-a')
  requestOpenDrawer('s2', 'b-b')
  assert.equal(requestedDrawerIdForScope('s1'), 'b-a')
  assert.equal(requestedDrawerIdForScope('s2'), 'b-b')
  requestOpenDrawer('s1', 'b-c')
  assert.equal(requestedDrawerIdForScope('s1'), 'b-c')
  assert.equal(openDrawerRequest('s1', 'b-a'), 0)
  assert.ok(openDrawerRequest('s1', 'b-c') > 0)
  // Missing / empty block ids are ignored.
  requestOpenDrawer('s1', '')
  assert.equal(requestedDrawerIdForScope('s1'), 'b-c')
})

test('clearOpenDrawerRequest clears only the matching scope/block', () => {
  clearDrawerCandidates()
  requestOpenDrawer('s1', 'b-a')
  clearOpenDrawerRequest('s1', 'b-other')
  assert.equal(requestedDrawerIdForScope('s1'), 'b-a')
  clearOpenDrawerRequest('s2', 'b-a')
  assert.equal(requestedDrawerIdForScope('s1'), 'b-a')
  clearOpenDrawerRequest('s1', 'b-a')
  assert.equal(requestedDrawerIdForScope('s1'), '')
  assert.equal(openDrawerRequest('s1', 'b-a'), 0)
  // Clearing again is a no-op; clearing without a blockId drops the scope request.
  clearOpenDrawerRequest('s1', 'b-a')
  requestOpenDrawer('s1', 'b-a')
  clearOpenDrawerRequest('s1')
  assert.equal(requestedDrawerIdForScope('s1'), '')
})

test('withdraw clears the open request only when it pointed at the withdrawn block', () => {
  clearDrawerCandidates()
  publishDrawerCandidate({ blockId: 'b-a', sessionId: 's1', updatedAt: 100, seq: 1 })
  publishDrawerCandidate({ blockId: 'b-b', sessionId: 's1', updatedAt: 200, seq: 2 })
  requestOpenDrawer('s1', 'b-a')
  assert.equal(requestedDrawerIdForScope('s1'), 'b-a')
  withdrawDrawerCandidate('s1', 'b-b')
  assert.equal(requestedDrawerIdForScope('s1'), 'b-a')
  assert.ok(openDrawerRequest('s1', 'b-a') > 0)
  withdrawDrawerCandidate('s1', 'b-a')
  assert.equal(requestedDrawerIdForScope('s1'), '')
  assert.equal(openDrawerRequest('s1', 'b-a'), 0)
  assert.equal(activeDrawerIdForScope('s1'), '')
})

test('clearDrawerCandidates drops pending open requests too', () => {
  clearDrawerCandidates()
  requestOpenDrawer('s1', 'b-a')
  assert.ok(openDrawerRequest('s1', 'b-a') > 0)
  clearDrawerCandidates()
  assert.equal(requestedDrawerIdForScope('s1'), '')
  assert.equal(openDrawerRequest('s1', 'b-a'), 0)
})

test('only the first ChatBlocks surface claim per scope renders the trigger/drawer', () => {
  clearDrawerCandidates()
  assert.equal(drawerSurfaceOwner('s1'), '')
  const releaseA = claimDrawerSurface('s1', 'a')
  const releaseB = claimDrawerSurface('s1', 'b')
  assert.equal(drawerSurfaceOwner('s1'), 'a')
  assert.equal(drawerSurfaceOwner('s2'), '')
  // Re-claiming the same owner is idempotent.
  const releaseA2 = claimDrawerSurface('s1', 'a')
  assert.equal(drawerSurfaceOwner('s1'), 'a')
  releaseA()
  releaseA2()
  // The next claimant takes over after the owner releases; releasing twice is safe.
  assert.equal(drawerSurfaceOwner('s1'), 'b')
  releaseB()
  releaseB()
  assert.equal(drawerSurfaceOwner('s1'), '')
})

