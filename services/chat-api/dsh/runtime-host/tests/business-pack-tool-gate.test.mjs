import test from 'node:test'
import assert from 'node:assert/strict'
import { installBusinessPackToolGate, pluginToolNames } from '../src/business-pack-tool-gate.mjs'

function setup({ blocked = false, fail = false } = {}) {
  let middleware
  const calls = []
  const ctx = {
    on(name, handler) {
      assert.equal(name, 'tools/execute')
      middleware = handler
      return () => { middleware = undefined }
    },
  }
  const modelProfile = {
    plugins: [{ tool_names: ['plugin_alpha', 'plugin_beta'] }],
    deferredPlugins: [],
    toolProfile: { gatewayUrl: 'http://gateway.test/internal/dsh/tools/', accessToken: 'secret', tools: [{ name: 'ui_block' }] },
  }
  const request = async (url, init) => {
    calls.push({ url, init })
    if (fail) throw new Error('network down')
    return { ok: true, status: 200, json: async () => ({ blocked, result: blocked ? { code: 'business_pack_stage_blocked', message: 'wrong stage', allowedTools: ['alpha'], currentStage: { id: 'stage-1', title: '准备' } } : null }) }
  }
  const dispose = installBusinessPackToolGate(ctx, { modelProfile, request })
  return { ctx, modelProfile, request, calls, getMiddleware: () => middleware, dispose }
}

test('pluginToolNames includes direct plugin tools and excludes non-plugin tools', () => {
  const names = pluginToolNames({ plugins: [{ tool_names: ['plugin_alpha'] }], toolProfile: { tools: [{ name: 'ui_block' }] } })
  assert.deepEqual([...names], ['plugin_alpha'])
})

test('allows non-plugin tools without calling stage-check', async () => {
  const { getMiddleware, calls } = setup()
  let nextCalls = 0
  const result = await getMiddleware()({ name: 'ui_block', arguments: {} }, async () => { nextCalls += 1; return 'ok' })
  assert.equal(result, 'ok')
  assert.equal(nextCalls, 1)
  assert.equal(calls.length, 0)
})

test('forwards plugin tool to stage-check using token and session and allows when not blocked', async () => {
  const { getMiddleware, calls } = setup()
  let nextCalls = 0
  const result = await getMiddleware()(
    { name: 'plugin_alpha', agent: { id: 'kernel-session-1' }, callId: 'call-1', arguments: { q: 'x' } },
    async () => { nextCalls += 1; return 'ok' },
  )
  assert.equal(result, 'ok')
  assert.equal(nextCalls, 1)
  assert.equal(calls.length, 1)
  assert.equal(calls[0].url, 'http://gateway.test/internal/dsh/tools/stage-check')
  assert.equal(calls[0].init.headers.authorization, 'Bearer secret')
  const body = JSON.parse(calls[0].init.body)
  assert.deepEqual(body, { sessionId: 'kernel-session-1', toolName: 'plugin_alpha', actionId: 'call-1', arguments: { q: 'x' } })
})

test('normalizes non-object tool arguments to an object so stage-check stays reachable', async () => {
  const { getMiddleware, calls } = setup()
  let nextCalls = 0
  const result = await getMiddleware()(
    { name: 'plugin_alpha', agent: { id: 'kernel-session-1' }, callId: 'call-1', arguments: '{"messages":[]}' },
    async () => { nextCalls += 1; return 'ok' },
  )
  assert.equal(result, 'ok')
  assert.equal(nextCalls, 1)
  const body = JSON.parse(calls[0].init.body)
  assert.deepEqual(body.arguments, {})
})

test('reads the rotated tool credential from the live profile on every call', async () => {
  const calls = []
  let middleware
  const ctx = { on(_name, handler) { middleware = handler; return () => {} } }
  let modelProfile = {
    plugins: [{ tool_names: ['plugin_alpha'] }],
    deferredPlugins: [],
    toolProfile: { gatewayUrl: 'http://gateway.test/internal/dsh/tools', accessToken: 'lease-1', tools: [] },
  }
  const request = async (_url, init) => {
    calls.push(init.headers.authorization)
    return { ok: true, status: 200, json: async () => ({ blocked: false }) }
  }
  installBusinessPackToolGate(ctx, { getModelProfile: () => modelProfile, request })
  const exec = { name: 'plugin_alpha', agent: { id: 's1' }, callId: 'c1', arguments: {} }
  await middleware(exec, async () => 'first')
  modelProfile = { ...modelProfile, toolProfile: { ...modelProfile.toolProfile, accessToken: 'lease-2' } }
  await middleware(exec, async () => 'second')
  assert.deepEqual(calls, ['Bearer lease-1', 'Bearer lease-2'])
})

test('blocks plugin tool when stage gate refuses and never calls next', async () => {
  const { getMiddleware } = setup({ blocked: true })
  let nextCalls = 0
  await assert.rejects(
    () => getMiddleware()({ name: 'plugin_beta', agent: { id: 's1' }, callId: 'c1', arguments: {} }, async () => { nextCalls += 1 }),
    /business_pack_stage_blocked.*wrong stage.*stage=准备.*allowed=alpha/,
  )
  assert.equal(nextCalls, 0)
})

test('fails closed when stage-check is unavailable', async () => {
  const { getMiddleware } = setup({ fail: true })
  let nextCalls = 0
  await assert.rejects(
    () => getMiddleware()({ name: 'plugin_alpha', agent: { id: 's1' }, callId: 'c1', arguments: {} }, async () => { nextCalls += 1 }),
    /stage check unavailable/,
  )
  assert.equal(nextCalls, 0)
})

test('no-op when profile has no plugin tools', async () => {
  let registered = false
  const ctx = { on() { registered = true; return () => {} } }
  const dispose = installBusinessPackToolGate(ctx, { modelProfile: { plugins: [], toolProfile: { gatewayUrl: 'http://x', accessToken: 't' } } })
  assert.equal(registered, false)
  dispose()
})
