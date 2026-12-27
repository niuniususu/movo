/**
 * Pure-logic tests for the config-drawer registry (no component mounting).
 * Run: node <pnpm.cjs> --dir apps/user-web exec esbuild tests/config-drawer.test.ts --bundle --platform=node --format=esm --outfile=.tmp-config-drawer.test.mjs && node .tmp-config-drawer.test.mjs
 */
import assert from 'node:assert/strict'
import test from 'node:test'
import {
  activeDrawerIdForScope,
  clearDrawerCandidates,
  publishDrawerCandidate,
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
