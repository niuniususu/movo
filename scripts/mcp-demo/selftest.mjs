#!/usr/bin/env node
// T-0110c: raw MCP Streamable HTTP selftest (no MOVO dependency, no npm deps).
//
//   node scripts/mcp-demo/selftest.mjs
//   node scripts/mcp-demo/selftest.mjs --endpoint http://127.0.0.1:17899/mcp --out result.json
//
// Exits 0 only when every protocol check passes.
import fs from 'node:fs'
import process from 'node:process'

const argv = process.argv.slice(2)
function arg(name, fallback = '') {
  const i = argv.indexOf(`--${name}`)
  return i >= 0 && argv[i + 1] ? argv[i + 1] : fallback
}
const ENDPOINT = arg('endpoint', process.env.MOVO_MCP_DEMO_ENDPOINT || 'http://127.0.0.1:17899/mcp')
const KEY = arg('key', process.env.MOVO_MCP_DEMO_KEY || '')
const OUT = arg('out', '')
const checks = []
const failures = []
function check(name, ok, detail = '') {
  checks.push({ name, ok: Boolean(ok), detail: String(detail).slice(0, 500) })
  if (!ok) failures.push(name)
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? '  ' + String(detail).slice(0, 200) : ''}`)
}

let sessionId = ''
let nextId = 1
const rpcHeaders = () => {
  const h = { 'Content-Type': 'application/json', Accept: 'application/json, text/event-stream', 'MCP-Protocol-Version': '2025-06-18' }
  if (sessionId) h['Mcp-Session-Id'] = sessionId
  if (KEY) h['X-Demo-Key'] = KEY
  return h
}
async function parseBody(res) {
  const text = await res.text()
  try { return JSON.parse(text) } catch { return { __raw: text } }
}
async function rpc(method, params = {}, { notification = false } = {}) {
  const body = notification ? { jsonrpc: '2.0', method, params } : { jsonrpc: '2.0', id: String(nextId++), method, params }
  const res = await fetch(ENDPOINT, { method: 'POST', headers: rpcHeaders(), body: JSON.stringify(body) })
  const sid = res.headers.get('mcp-session-id')
  if (sid) sessionId = sid
  const json = await parseBody(res)
  return { status: res.status, json, headers: res.headers, body }
}

async function main() {
  console.log(`MCP endpoint: ${ENDPOINT}`)
  const init = await rpc('initialize', {
    protocolVersion: '2025-06-18',
    capabilities: {},
    clientInfo: { name: 'mcp-demo-selftest', version: '1.0.0' },
  })
  check('initialize: HTTP 200', init.status === 200, `status=${init.status}`)
  check('initialize: protocolVersion 2025-06-18', init.json?.result?.protocolVersion === '2025-06-18', JSON.stringify(init.json?.result?.protocolVersion))
  check('initialize: tools capability advertised', Boolean(init.json?.result?.capabilities?.tools), JSON.stringify(init.json?.result?.capabilities || {}))
  check('initialize: Mcp-Session-Id assigned', Boolean(sessionId), sessionId ? `session=${sessionId.slice(0, 8)}…` : 'missing header')

  const notified = await rpc('notifications/initialized', {}, { notification: true })
  check('notifications/initialized: HTTP 202 with empty body', notified.status === 202 && !notified.body.__raw, `status=${notified.status}`)

  const list = await rpc('tools/list', {})
  const tools = list.json?.result?.tools || []
  const names = tools.map((t) => t.name).sort()
  check('tools/list: HTTP 200 + 2 tools', list.status === 200 && tools.length === 2, `names=${names.join(',')}`)
  check('tools/list: add_numbers + now_time', names.join(',') === 'add_numbers,now_time', names.join(','))
  const addTool = tools.find((t) => t.name === 'add_numbers')
  check('tools/list: add_numbers requires a,b (number)', addTool?.inputSchema?.required?.includes('a') && addTool?.inputSchema?.required?.includes('b') && addTool?.inputSchema?.properties?.a?.type === 'number', JSON.stringify(addTool?.inputSchema?.required || []))
  check('tools/list: readOnlyHint annotations present', addTool?.annotations?.readOnlyHint === true, JSON.stringify(addTool?.annotations || {}))
  check('tools/list: outputSchema advertised', Boolean(addTool?.outputSchema?.properties?.result), JSON.stringify(addTool?.outputSchema?.required || []))

  const call = await rpc('tools/call', { name: 'add_numbers', arguments: { a: 17, b: 25 } })
  const sc = call.json?.result?.structuredContent
  check('tools/call add_numbers{a:17,b:25}: structuredContent.result === 42', call.status === 200 && sc?.result === 42, JSON.stringify(sc))
  check('tools/call add_numbers: content[0].text mentions 42', String(call.json?.result?.content?.[0]?.text || '').includes('42'), String(call.json?.result?.content?.[0]?.text || ''))
  check('tools/call add_numbers: isError is false', call.json?.result?.isError === false, String(call.json?.result?.isError))

  const time = await rpc('tools/call', { name: 'now_time', arguments: {} })
  const ts = time.json?.result?.structuredContent
  check('tools/call now_time: ISO time + Asia/Shanghai + integer epochMs', Boolean(ts?.time && ts?.timezone === 'Asia/Shanghai' && Number.isInteger(ts?.epochMs)), JSON.stringify(ts))
  check('tools/call now_time: time has +08:00 offset', String(ts?.time || '').endsWith('+08:00'), ts?.time)

  const bad = await rpc('tools/call', { name: 'add_numbers', arguments: { a: 'x', b: 2 } })
  check('tools/call add_numbers with non-number: JSON-RPC -32602 error', bad.json?.error?.code === -32602, JSON.stringify(bad.json?.error || bad.json).slice(0, 200))
  const unknown = await rpc('tools/call', { name: 'no_such_tool', arguments: {} })
  check('tools/call unknown tool: JSON-RPC -32602 error', unknown.json?.error?.code === -32602, JSON.stringify(unknown.json?.error || unknown.json).slice(0, 200))

  const getRes = await fetch(ENDPOINT, { method: 'GET' })
  check('GET /mcp: 405 (no standalone SSE stream)', getRes.status === 405, `status=${getRes.status}`)

  const summary = {
    at: new Date().toISOString(),
    endpoint: ENDPOINT,
    sessionId: sessionId ? `${sessionId.slice(0, 8)}…` : '',
    checks,
    failures,
    ok: failures.length === 0,
  }
  if (OUT) fs.writeFileSync(OUT, JSON.stringify(summary, null, 2), 'utf8')
  console.log(failures.length ? `\n${failures.length} check(s) FAILED` : '\nall MCP protocol checks passed')
  process.exitCode = failures.length ? 1 : 0
}

main().catch((err) => {
  console.error('selftest crashed:', err?.stack || err)
  process.exitCode = 1
})
