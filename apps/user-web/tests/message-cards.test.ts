/**
 * Unified message-card collector tests (bundle with esbuild, run under node).
 * Covers ordering across the three UI capabilities, dedupe rules, artifact
 * highest-version merge and non-completed tool filtering.
 */
import assert from 'node:assert/strict'
import test from 'node:test'
import { collectBlockRefs, collectMessageCards } from '../src/blocks/collect'

type Entry = { id: string; payload: any; status?: string; kind?: string }

function stateOf(entries: Entry[]) {
  return {
    order: entries.map((entry) => entry.id),
    items: Object.fromEntries(entries.map((entry) => [entry.id, {
      id: entry.id,
      kind: entry.kind || 'tool',
      status: entry.status || 'completed',
      payload: entry.payload,
    }])),
  }
}

function block(blockId: string, extra: Record<string, any> = {}) {
  return { ui: { type: 'block', blockId, blockType: 'table', ...extra } }
}

function a2ui(text: string, callId = 'call_a2ui') {
  return {
    name: 'a2ui',
    ok: true,
    callId,
    args: {
      title: '收入',
      messages: [{ createSurface: { surfaceId: 's1', components: [{ id: 'root', component: 'Text', text }] } }],
    },
  }
}

test('collects every capability in execution order (no fixed grouping)', () => {
  const state = stateOf([
    { id: 't1', payload: block('b1') },
    { id: 't2', payload: a2ui('hello') },
    { id: 't3', payload: { ui: { type: 'custom.poster', componentId: 'poster-result', dataRef: 'r1' } } },
    { id: 't4', payload: { ui: { type: 'open_form', interactionId: 'i1', pageId: 'p1' } } },
    { id: 't5', payload: { ui: block('b2').ui, uiBlocks: [{ type: 'block', blockId: 'b3', blockType: 'chart' }] } },
    { id: 't6', payload: { ui: { type: 'artifact', artifactId: 'a1', title: '路书', version: 1 } } },
    { id: 't7', payload: { ui: { type: 'artifact', artifactId: 'a1', title: '路书', version: 2 } } },
  ])
  const cards = collectMessageCards(state)
  assert.deepEqual(cards.map((card) => card.source), ['block', 'a2ui', 'component', 'interaction', 'block', 'block', 'artifact'])
  assert.deepEqual(cards.map((card) => card.order), [0, 1, 2, 3, 4, 5, 6])
  assert.equal((cards[0] as any).blockId, 'b1')
  assert.equal((cards[1] as any).payload.surfaces[0].components.root.text, 'hello')
  assert.equal((cards[2] as any).componentId, 'poster-result')
  assert.equal((cards[3] as any).interactionId, 'i1')
  assert.equal((cards[4] as any).blockId, 'b2')
  assert.equal((cards[5] as any).blockId, 'b3')
  assert.equal((cards[6] as any).version, 2)
  assert.equal((cards[6] as any).key, 't6:a1', 'dedupe keeps first position and key')
})

test('dedupes by resource id across repeated tool results', () => {
  const state = stateOf([
    { id: 't1', payload: block('b1') },
    { id: 't2', payload: block('b1') },
    { id: 't3', payload: { ui: { type: 'custom.x', componentId: 'c1', dataRef: 'r1' } } },
    { id: 't4', payload: { ui: { type: 'custom.x', componentId: 'c1', dataRef: 'r1' } } },
    { id: 't5', payload: { ui: { type: 'open_form', interactionId: 'i1' } } },
    { id: 't6', payload: { ui: { type: 'open_form', interactionId: 'i1' } } },
    { id: 't7', payload: a2ui('one', 'call_same') },
    { id: 't8', payload: a2ui('two', 'call_same') },
  ])
  const cards = collectMessageCards(state)
  assert.deepEqual(cards.map((card) => card.source), ['block', 'component', 'interaction', 'a2ui'])
  assert.deepEqual(collectBlockRefs(state).map((card) => card.blockId), ['b1'])
})

test('ignores unfinished or malformed directives without dropping valid cards', () => {
  const state = stateOf([
    { id: 't0', payload: block('running'), status: 'running' },
    { id: 't1', payload: { ui: { type: 'custom.broken' } } },
    { id: 't2', payload: { ui: { type: 'open_form' } } },
    { id: 't3', payload: { ui: { type: 'custom.ok', componentId: 'c1' } } },
    { id: 't4', payload: a2ui('x') },
    { id: 't5', payload: block('b1'), kind: 'message' },
    { id: 't6', payload: block('b2') },
  ])
  const cards = collectMessageCards(state)
  assert.deepEqual(cards.map((card) => card.source), ['component', 'a2ui', 'block'])
  assert.equal((cards[0] as any).dataRef, undefined)
  assert.equal((cards[2] as any).blockId, 'b2')
})

test('artifact keeps the highest version and its latest run metadata', () => {
  const state = stateOf([
    { id: 't1', payload: { ui: { type: 'artifact', artifactId: 'a1', title: '初稿', version: 1, run: { stepIndex: 0, stepCount: 2, stepTitle: '编写' } } } },
    { id: 't2', payload: { ui: { type: 'artifact', artifactId: 'a2', version: 1 } } },
    { id: 't3', payload: { ui: { type: 'artifact', artifactId: 'a1', title: '终稿', version: 3 } } },
    { id: 't4', payload: { ui: { type: 'artifact', artifactId: 'a1', title: '回退', version: 2 } } },
  ])
  const cards = collectMessageCards(state) as any[]
  assert.equal(cards.length, 2)
  assert.equal(cards[0].artifactId, 'a1')
  assert.equal(cards[0].title, '终稿')
  assert.equal(cards[0].version, 3)
  assert.equal(cards[0].run.stepIndex, 0)
  assert.equal(cards[1].artifactId, 'a2')
  assert.equal(cards[1].title, '路书')
})

test('empty or malformed state yields no cards', () => {
  assert.deepEqual(collectMessageCards(null), [])
  assert.deepEqual(collectMessageCards({}), [])
  assert.deepEqual(collectMessageCards({ order: ['x'], items: {} }), [])
})
