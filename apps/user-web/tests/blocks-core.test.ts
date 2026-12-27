/**
 * Pure-logic tests for the MOVO block core (store / action bus / envelope
 * validation / API client). Bundled with esbuild and run under node.
 */
import assert from 'node:assert/strict'
import test from 'node:test'
import { BLOCK_SPECS, BLOCK_TERMINAL_STATES, isTerminalState, specOf } from '../src/blocks/specs'
import type { BlockEnvelope } from '../src/blocks/types'
import { createBlockStore, isNewerBlock } from '../src/blocks/store'
import {
  blockActionHandlerCount,
  clearBlockActionHandlers,
  dispatchBlockAction,
  registerBlockActionHandler,
} from '../src/blocks/actions'
import {
  BLOCK_MAX_ACTIONS,
  BLOCK_MAX_HTML_CHARS,
  BLOCK_MAX_PAYLOAD_CHARS,
  isValidBlockEnvelope,
  validateBlockEnvelope,
} from '../src/blocks/validate'
import {
  MovoBlockHttpError,
  blockErrorMessage,
  fetchMovoBlock,
  listMovoBlocks,
  submitMovoBlockAction,
} from '../src/api/movoUiBlocks'

function validBlock(overrides: Partial<BlockEnvelope> = {}): BlockEnvelope {
  return {
    v: 1,
    id: 'blk_case_42',
    type: 'task',
    family: 'task',
    meta: { title: '市场洞察报告', subtitle: '数据截至 2026-12-27', icon: 'chart', tone: 'info' },
    state: 'running',
    payload: { percent: 47, stage: '撰写第 4 节' },
    actions: [
      { key: 'open', label: '打开文档', style: 'primary', kind: 'open_artifact', artifactId: 'art_x', version: 2 },
      { key: 'ask', label: '追问', kind: 'send_prompt', prompt: '展开第三节' },
      { key: 'docs', label: '文档', kind: 'open_url', url: 'https://example.com/doc' },
      { key: 'copy', label: '复制', kind: 'copy', text: 'hello' },
      { key: 'dismiss', label: '忽略', kind: 'dismiss' },
    ],
    seq: 4,
    version: 3,
    updatedAt: '2026-12-27T08:00:00Z',
    ...overrides,
  }
}

test('specs: 50 types, 6 families, terminal state helper', () => {
  assert.equal(BLOCK_SPECS.length, 50)
  assert.equal(new Set(BLOCK_SPECS.map(s => s.type)).size, 50)
  assert.equal(specOf('itinerary-plan')?.family, 'interaction')
  assert.equal(specOf('itinerary-plan')?.name, '行程规划卡')
  assert.equal(specOf('outline-plan')?.family, 'interaction')
  assert.equal(specOf('outline-plan')?.name, '大纲规划卡')
  assert.equal(specOf('outline-plan')?.summary, '标书/长文档大纲确认：章节结构、要点、分值与字数，可确认或提修改意见')
  assert.deepEqual(specOf('outline-plan')?.states, ['pending', 'running', 'submitted', 'done', 'failed', 'expired', 'cancelled'])
  // outline-plan is the last interaction-family entry, right after itinerary-plan
  const specTypes = BLOCK_SPECS.map(s => s.type)
  assert.equal(specTypes.indexOf('outline-plan'), specTypes.indexOf('itinerary-plan') + 1)
  const families = new Set(BLOCK_SPECS.map(s => s.family))
  assert.deepEqual([...families].sort(), ['action', 'artifact', 'content', 'interaction', 'system', 'task'])
  assert.equal(specOf('task')?.name, '任务卡')
  assert.equal(specOf('nope'), undefined)
  assert.equal(isTerminalState('done'), true)
  assert.equal(isTerminalState('running'), false)
  assert.equal(isTerminalState(undefined), false)
  for (const type of ['done', 'submitted', 'failed', 'cancelled', 'expired', 'error', 'partial', 'saved', 'exported', 'resolved', 'idle']) {
    assert.equal(BLOCK_TERMINAL_STATES.has(type), true, type)
  }
})

test('validate: accepts a complete envelope and the minimal envelope', () => {
  assert.deepEqual(validateBlockEnvelope(validBlock()), { ok: true, errors: [] })
  assert.deepEqual(validateBlockEnvelope({ id: 'b1', type: 'markdown', payload: { text: 'hi' } }), { ok: true, errors: [] })
  // every protocol type validates
  for (const spec of BLOCK_SPECS) {
    assert.equal(validateBlockEnvelope({ id: 'b', type: spec.type, payload: {} }).ok, true, spec.type)
  }
  assert.equal(isValidBlockEnvelope(validBlock()), true)
})

test('validate: rejects malformed envelopes without throwing', () => {
  const cases: Array<[unknown, RegExp]> = [
    [null, /对象/],
    [[], /对象/],
    ['x', /对象/],
    [{ type: 'task', payload: {} }, /id/],
    [{ id: '  ', type: 'task', payload: {} }, /id/],
    [{ id: 'b', type: 'unknown-type', payload: {} }, /未知块类型/],
  ]
  for (const [raw, pattern] of cases) {
    const result = validateBlockEnvelope(raw)
    assert.equal(result.ok, false)
    assert.match(result.errors.join(';'), pattern)
  }
  assert.equal(validateBlockEnvelope({ id: 'b', type: 'task', payload: {} }).ok, true)
  assert.equal(validateBlockEnvelope({ id: 'b', type: 'task' }).ok, false)
  assert.equal(validateBlockEnvelope({ id: 'b', type: 'task', payload: [] }).ok, false)
  assert.equal(validateBlockEnvelope(validBlock({ state: 'bogus' })).ok, false)
  assert.equal(validateBlockEnvelope(validBlock({ family: 'bogus' })).ok, false)
  assert.equal(validateBlockEnvelope(validBlock({ meta: { tone: 'loud' } })).ok, false)
  assert.equal(validateBlockEnvelope(validBlock({ meta: { title: 'x'.repeat(201) } })).ok, false)
  assert.equal(validateBlockEnvelope(validBlock({ meta: { subtitle: 'x'.repeat(401) } })).ok, false)
  assert.equal(validateBlockEnvelope(validBlock({ seq: -1 })).ok, false)
  assert.equal(validateBlockEnvelope(validBlock({ version: 1.5 })).ok, false)
  assert.equal(validateBlockEnvelope(validBlock({ v: 2 })).ok, false)
})

test('validate: payload size and live-preview html limits', () => {
  const big = validBlock({ type: 'markdown', payload: { text: 'x'.repeat(BLOCK_MAX_PAYLOAD_CHARS) } })
  const result = validateBlockEnvelope(big)
  assert.equal(result.ok, false)
  assert.match(result.errors.join(';'), /payload/)
  const htmlBig = validBlock({ type: 'live-preview', payload: { html: 'x'.repeat(BLOCK_MAX_HTML_CHARS + 1) } })
  assert.equal(validateBlockEnvelope(htmlBig).ok, false)
  const htmlOk = validBlock({ type: 'live-preview', payload: { html: '<p>ok</p>', sections: [] } })
  assert.equal(validateBlockEnvelope(htmlOk).ok, true)
})

test('validate: action rules', () => {
  const withAction = (action: any) => validateBlockEnvelope(validBlock({ actions: [action] }))
  assert.equal(withAction({ key: 'a', label: 'A', kind: 'open_panel', panel: { kind: 'form', payload: { fields: [] } } }).ok, true)
  assert.equal(withAction({ key: 'a', label: 'A', kind: 'open_panel', panel: { kind: 'nope', payload: {} } }).ok, false)
  assert.equal(withAction({ key: 'a', label: 'A', kind: 'send_prompt' }).ok, false)
  assert.equal(withAction({ key: 'a', label: 'A', kind: 'send_prompt', prompt: '  ' }).ok, false)
  assert.equal(withAction({ key: 'a', label: 'A', kind: 'open_artifact' }).ok, false)
  assert.equal(withAction({ key: 'a', label: 'A', kind: 'open_artifact', artifactId: 'x', version: 0 }).ok, false)
  assert.equal(withAction({ key: 'a', label: 'A', kind: 'export_artifact', artifactId: 'x' }).ok, false)
  assert.equal(withAction({ key: 'a', label: 'A', kind: 'export_artifact', artifactId: 'x', format: 'pdf' }).ok, true)
  assert.equal(withAction({ key: 'a', label: 'A', kind: 'open_url', url: 'javascript:alert(1)' }).ok, false)
  assert.equal(withAction({ key: 'a', label: 'A', kind: 'open_url', url: 'ftp://example.com' }).ok, false)
  assert.equal(withAction({ key: 'a', label: 'A', kind: 'open_url', url: 'https://example.com' }).ok, true)
  assert.equal(withAction({ key: 'a', label: 'A', kind: 'copy' }).ok, false)
  assert.equal(withAction({ key: 'a', label: 'A', kind: 'copy', text: 'x' }).ok, true)
  assert.equal(withAction({ key: 'a', label: 'A', kind: 'dismiss' }).ok, true)
  assert.equal(withAction({ key: 'a', label: 'A', kind: 'run_script' }).ok, false)
  assert.equal(withAction({ key: 'a', label: '', kind: 'dismiss' }).ok, false)
  assert.equal(withAction({ key: 'a', label: 'A', kind: 'dismiss', style: 'neon' }).ok, false)
  const dup = validateBlockEnvelope(validBlock({ actions: [
    { key: 'k', label: 'A', kind: 'dismiss' }, { key: 'k', label: 'B', kind: 'dismiss' },
  ] }))
  assert.equal(dup.ok, false)
  assert.match(dup.errors.join(';'), /重复/)
  const many = Array.from({ length: BLOCK_MAX_ACTIONS + 1 }, (_, i) => ({ key: 'k' + i, label: 'L', kind: 'dismiss' }))
  assert.equal(validateBlockEnvelope(validBlock({ actions: many })).ok, false)
  assert.equal(validateBlockEnvelope(validBlock({ actions: many.slice(0, BLOCK_MAX_ACTIONS) })).ok, true)
  assert.equal(validateBlockEnvelope(validBlock({ actions: 'nope' as any })).ok, false)
})

test('validate: response shape', () => {
  assert.equal(validateBlockEnvelope(validBlock({ response: { actionKey: 'open', values: { a: 1 }, submittedAt: '2026-12-27T08:00:00Z' } })).ok, true)
  assert.equal(validateBlockEnvelope(validBlock({ response: {} as any })).ok, false)
  assert.equal(validateBlockEnvelope(validBlock({ response: { actionKey: 'a', values: [] as any } })).ok, false)
})

test('store: upsert in first-seen order, stale seq/version rejected', () => {
  const store = createBlockStore()
  assert.equal(store.upsert(validBlock({ id: 'a', seq: 1, version: 1 })), true)
  assert.equal(store.upsert(validBlock({ id: 'b', seq: 1, version: 1 })), true)
  assert.equal(store.upsert(validBlock({ id: 'a', seq: 2, version: 1, state: 'done' })), true)
  assert.deepEqual(store.state.order, ['a', 'b'])
  assert.equal(store.get('a')?.state, 'done')
  // stale seq is rejected even if the version is higher
  assert.equal(store.upsert(validBlock({ id: 'a', seq: 1, version: 9, state: 'failed' })), false)
  assert.equal(store.get('a')?.state, 'done')
  // equal seq, older version rejected
  assert.equal(store.upsert(validBlock({ id: 'a', seq: 2, version: 0, state: 'failed' })), false)
  // equal seq, newer version accepted in place, order unchanged
  assert.equal(store.upsert(validBlock({ id: 'a', seq: 2, version: 2, state: 'failed' })), true)
  assert.deepEqual(store.state.order, ['a', 'b'])
  assert.equal(store.get('a')?.state, 'failed')
  // identical revision with identical content is ignored (no churn)
  assert.equal(store.upsert(validBlock({ id: 'a', seq: 2, version: 2, state: 'failed' })), false)
  // equal revision with different content is accepted
  assert.equal(store.upsert(validBlock({ id: 'a', seq: 2, version: 2, state: 'failed', meta: { title: 'new' } })), true)
  // invalid blocks ignored
  assert.equal(store.upsert({} as any), false)
  assert.equal(store.upsert(null as any), false)
  assert.equal(store.upsert(validBlock({ id: '', seq: 1 })), false)
  assert.deepEqual(store.state.order, ['a', 'b'])
})

test('store: payload/meta defaulted, local hide, reset', () => {
  const store = createBlockStore()
  const bare = { id: 'x', type: 'markdown' } as any
  assert.equal(store.upsert(bare), true)
  assert.deepEqual(store.get('x')?.payload, {})
  assert.deepEqual(store.get('x')?.meta, {})
  store.setLocalHidden('x')
  assert.equal(store.isLocalHidden('x'), true)
  assert.equal(store.has('x'), true)
  store.setLocalHidden('x', false)
  assert.equal(store.isLocalHidden('x'), false)
  store.upsert(validBlock({ id: 'y', seq: 1 }))
  store.reset()
  assert.deepEqual(store.state.order, [])
  assert.equal(store.state.blocks.size, 0)
  assert.equal(store.get('y'), undefined)
  // usable again after reset
  assert.equal(store.upsert(validBlock({ id: 'y', seq: 1 })), true)
  assert.deepEqual(store.state.order, ['y'])
})

test('store: isNewerBlock tolerates missing seq/version', () => {
  const a = { id: 'a', type: 'markdown', payload: {} } as BlockEnvelope
  assert.equal(isNewerBlock({ ...a, meta: { title: 't' } }, a), true)
  assert.equal(isNewerBlock(a, a), false)
  assert.equal(isNewerBlock({ ...a, version: 2 }, { ...a, version: 1 }), true)
  assert.equal(isNewerBlock({ ...a, version: 1 }, { ...a, version: 2 }), false)
  assert.equal(isNewerBlock({ ...a, seq: 5 }, { ...a, seq: 4 }), true)
  assert.equal(isNewerBlock({ ...a, seq: 3 }, { ...a, seq: 4 }), false)
})

test('actions: ordered handlers, first true wins, unsubscribe works', async () => {
  clearBlockActionHandlers()
  const calls: string[] = []
  const block = validBlock()
  const action = { key: 'a', label: 'A', kind: 'send_prompt' as const, prompt: 'hello' }
  const off1 = registerBlockActionHandler('send_prompt', () => { calls.push('h1'); return undefined })
  const off2 = registerBlockActionHandler('send_prompt', async () => { calls.push('h2'); return true })
  const off3 = registerBlockActionHandler('send_prompt', () => { calls.push('h3'); return true })
  assert.equal(blockActionHandlerCount('send_prompt'), 3)
  const handled = await dispatchBlockAction({ block, action }, () => { calls.push('fallback') })
  assert.equal(handled, true)
  assert.deepEqual(calls, ['h1', 'h2'])
  off2()
  assert.equal(blockActionHandlerCount('send_prompt'), 2)
  calls.length = 0
  await dispatchBlockAction({ block, action }, () => { calls.push('fallback') })
  assert.deepEqual(calls, ['h1', 'h3'])
  off3()
  off1()
  assert.equal(blockActionHandlerCount('send_prompt'), 0)
})

test('actions: fallback when nobody handles, isolation of throwing handlers', async () => {
  clearBlockActionHandlers()
  const block = validBlock()
  const action = { key: 'a', label: 'A', kind: 'copy' as const, text: 'hi' }
  let fallbackCalls = 0
  assert.equal(await dispatchBlockAction({ block, action }, () => { fallbackCalls += 1 }), true)
  assert.equal(fallbackCalls, 1)
  assert.equal(await dispatchBlockAction({ block, action }), false)

  const seen: string[] = []
  registerBlockActionHandler('copy', () => { seen.push('boom'); throw new Error('bad handler') })
  registerBlockActionHandler('copy', () => { seen.push('second'); return false })
  // silence the expected warn
  const originalWarn = console.warn
  console.warn = () => {}
  try {
    const result = await dispatchBlockAction({ block, action }, () => { seen.push('fallback') })
    assert.equal(result, true)
  } finally {
    console.warn = originalWarn
  }
  assert.deepEqual(seen, ['boom', 'second', 'fallback'])
  clearBlockActionHandlers()
  assert.equal(blockActionHandlerCount('copy'), 0)
})

test('actions: dispatch with no action only runs fallback; unregister is idempotent', async () => {
  clearBlockActionHandlers()
  const block = validBlock()
  let fallbackCalls = 0
  assert.equal(await dispatchBlockAction({ block }, () => { fallbackCalls += 1 }), true)
  assert.equal(fallbackCalls, 1)
  assert.equal(await dispatchBlockAction({ block }), false)
  let count = 0
  const off = registerBlockActionHandler('dismiss', () => { count += 1; return true })
  off()
  off()
  await dispatchBlockAction({ block, action: { key: 'd', label: 'D', kind: 'dismiss' } })
  assert.equal(count, 0)
  const noop = registerBlockActionHandler('', () => true)
  noop()
  assert.equal(blockActionHandlerCount(''), 0)
})

test('api: fetchMovoBlock sends auth header and unwraps { block }', async () => {
  const originalFetch = globalThis.fetch
  const calls: Array<{ url: string; init: any }> = []
  try {
    globalThis.fetch = (async (url: any, init?: any) => {
      calls.push({ url: String(url), init })
      return new Response(JSON.stringify({ block: validBlock() }), { status: 200, headers: { 'Content-Type': 'application/json' } })
    }) as any
    const block = await fetchMovoBlock('blk_case_42', 'tok-123')
    assert.equal(block?.id, 'blk_case_42')
    assert.equal(calls.length, 1)
    assert.equal(calls[0].url, '/askai-api/api/movo-ui/blocks/blk_case_42')
    assert.equal(calls[0].init.method, 'GET')
    assert.equal(calls[0].init.headers.Authorization, 'Bearer tok-123')

    // 404 → null (block unknown/removed), not an exception
    globalThis.fetch = (async () => new Response('not found', { status: 404 })) as any
    assert.equal(await fetchMovoBlock('missing'), null)
    // empty id never hits the network
    const before = calls.length
    assert.equal(await fetchMovoBlock('   '), null)
    assert.equal(calls.length, before)
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('api: submitMovoBlockAction posts body and surfaces readable errors', async () => {
  const originalFetch = globalThis.fetch
  const calls: Array<{ url: string; init: any }> = []
  try {
    globalThis.fetch = (async (url: any, init?: any) => {
      calls.push({ url: String(url), init })
      return new Response(JSON.stringify({ block: validBlock({ state: 'submitted', seq: 5, response: { actionKey: 'open' } }) }), {
        status: 200, headers: { 'Content-Type': 'application/json' },
      })
    }) as any
    const updated = await submitMovoBlockAction('blk_case_42', { actionKey: 'open', values: { a: 1 }, prompt: '继续' }, 'tok-9')
    assert.equal(updated.state, 'submitted')
    assert.equal(updated.seq, 5)
    assert.equal(calls[0].url, '/askai-api/api/movo-ui/blocks/blk_case_42/actions')
    assert.equal(calls[0].init.method, 'POST')
    assert.equal(calls[0].init.headers['Content-Type'], 'application/json')
    assert.equal(calls[0].init.headers.Authorization, 'Bearer tok-9')
    assert.deepEqual(JSON.parse(calls[0].init.body), { actionKey: 'open', values: { a: 1 }, prompt: '继续' })

    // missing actionKey is rejected locally
    await assert.rejects(() => submitMovoBlockAction('blk', { actionKey: ' ' }), /actionKey/)

    // structured server error → readable Error
    globalThis.fetch = (async () => new Response(JSON.stringify({ detail: { code: 'block_expired', message: '该交互已过期' } }), {
      status: 409, headers: { 'Content-Type': 'application/json' },
    })) as any
    await assert.rejects(
      () => submitMovoBlockAction('blk', { actionKey: 'open' }),
      (error: any) => {
        assert.equal(error instanceof MovoBlockHttpError, true)
        assert.equal(error.status, 409)
        assert.equal(error.code, 'block_expired')
        assert.equal(error.message, '该交互已过期')
        return true
      },
    )
    assert.equal(blockErrorMessage(new Error('boom')), 'boom')
    assert.equal(blockErrorMessage('plain'), 'plain')
    assert.equal(blockErrorMessage(null), '请求失败，请稍后重试')
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('api: listMovoBlocks passes conversationId and filters malformed rows', async () => {
  const originalFetch = globalThis.fetch
  const calls: Array<{ url: string; init: any }> = []
  try {
    globalThis.fetch = (async (url: any, init?: any) => {
      calls.push({ url: String(url), init })
      return new Response(JSON.stringify({ blocks: [validBlock(), { type: 'task' }, null] }), {
        status: 200, headers: { 'Content-Type': 'application/json' },
      })
    }) as any
    const blocks = await listMovoBlocks('conv/1 2', 'tok')
    assert.equal(blocks.length, 1)
    assert.equal(blocks[0].id, 'blk_case_42')
    assert.equal(calls[0].url, '/askai-api/api/movo-ui/blocks?conversationId=conv%2F1%202')
    assert.equal(calls[0].init.headers.Authorization, 'Bearer tok')
    assert.deepEqual(await listMovoBlocks(''), [])
  } finally {
    globalThis.fetch = originalFetch
  }
})
