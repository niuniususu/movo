#!/usr/bin/env node
// T-0110c: register the local MCP demo through the REAL MOVO Admin API.
//
//   node scripts/mcp-demo/setup.mjs --credentials D:/movo-poc/poc/credentials.json \
//        --out D:/movo-poc/poc/t110-evidence/mcp-setup-result.json
//
// Steps (idempotent, safe to rerun):
//   1. login admin (and employee for the public read-back) using the credentials file
//   2. create/reuse external tool `mcp_demo` (type=mcp) with endpoint http://host.docker.internal:17899/mcp
//   3. POST /tools/{id}/discover -> 2 tools, write discovered_tools
//   4. show the activation guard rejects status=active without enabledToolNames
//   5. PATCH config.enabledToolNames=[add_numbers, now_time] + status=active
//   6. POST /tools/{id}/test for add_numbers(17,25) -> 42 and now_time
//   7. GET /tools/catalog -> business item for the MCP tool, compiled askai_mcp_* names
//   8. create/update the demo business agent `mcp-demo`, allowlist = compiled MCP names, publish
//   9. read back (admin + public) the agent's toolAllowlist / publishedVersion
//
// No secrets are printed; the admin/user tokens are never written to --out.
import crypto from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import process from 'node:process'

function parseArgs(argv) {
  const args = {}
  for (let i = 0; i < argv.length; i++) {
    const token = argv[i]
    if (!token.startsWith('--')) continue
    const key = token.slice(2)
    const next = argv[i + 1]
    if (next !== undefined && !next.startsWith('--')) { args[key] = next; i++ } else { args[key] = true }
  }
  return args
}
const args = parseArgs(process.argv.slice(2))
const BASE = String(args.base || process.env.MOVO_BASE_URL || 'http://localhost:3000').replace(/\/$/, '')
const ENDPOINT = String(args.endpoint || process.env.MOVO_MCP_DEMO_ENDPOINT || 'http://host.docker.internal:17899/mcp')
const TOOL_NAME = String(args['tool-name'] || 'mcp_demo')
const DISPLAY_NAME = String(args['display-name'] || 'MCP 数据计算 Demo')
const BUSINESS_GROUP = String(args['business-group'] || '数据与计算')
const AGENT_KEY = String(args['agent-key'] || 'mcp-demo')
const AGENT_NAME = String(args['agent-name'] || 'MCP 工具演示 Agent')
const OUT = String(args.out || '')
const TOKENS_OUT = String(args['tokens-out'] || '')
const DEMO_KEY = String(args['demo-key'] || process.env.MOVO_MCP_DEMO_KEY || '')
const SKIP_AGENT = Boolean(args['skip-agent'])
const REPO_ROOT = new URL('../../', import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1')

const result = {
  generatedAt: new Date().toISOString(),
  base: BASE,
  endpoint: ENDPOINT,
  checks: [],
  failures: [],
}
const failures = result.failures
function check(name, ok, detail = '') {
  const entry = { name, ok: Boolean(ok), detail: typeof detail === 'string' ? detail.slice(0, 1200) : JSON.stringify(detail).slice(0, 1200) }
  result.checks.push(entry)
  if (!ok) failures.push(name)
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail !== '' ? '  ' + (typeof detail === 'string' ? detail : JSON.stringify(detail)).slice(0, 220) : ''}`)
  return Boolean(ok)
}
function fail(message) { throw new Error(message) }
function writeOut() {
  result.finishedAt = new Date().toISOString()
  if (OUT) {
    fs.mkdirSync(path.dirname(path.resolve(OUT)), { recursive: true })
    fs.writeFileSync(OUT, JSON.stringify(result, null, 2), 'utf8')
  }
}

async function request(url, { method = 'GET', token = '', body } = {}) {
  const headers = { Accept: 'application/json' }
  if (token) headers.Authorization = `Bearer ${token}`
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  const res = await fetch(url, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) })
  const text = await res.text()
  let json = null
  try { json = JSON.parse(text) } catch { /* non-JSON error body */ }
  return { status: res.status, json, text }
}
const adminReq = (method, path, body) => request(`${BASE}/admin-api/api${path}`, { method, token: ctx.adminToken, body })
const userReq = (method, path) => request(`${BASE}/askai-api/api${path}`, { method, token: ctx.userToken })
const ctx = { adminToken: '', userToken: '', mainId: '' }

async function loginFromCredentials(credentialsPath, mainIdHint) {
  const raw = fs.readFileSync(credentialsPath, 'utf8').replace(/^\uFEFF/, '')
  const creds = JSON.parse(raw)
  const loginBase = String(creds.baseUrl || BASE).replace(/\/$/, '')
  const admin = await request(`${loginBase}/admin-api/api/auth/login`, {
    method: 'POST', body: { username: creds.adminUsername, password: creds.adminPassword, ...(mainIdHint ? { mainId: mainIdHint } : {}) },
  })
  if (admin.status !== 200 || !admin.json?.token) fail(`admin login failed: HTTP ${admin.status} ${admin.text.slice(0, 200)}`)
  ctx.adminToken = admin.json.token
  ctx.mainId = String(mainIdHint || admin.json.profile?.mainId || '')
  const user = await request(`${loginBase}/askai-api/api/auth/login`, {
    method: 'POST', body: { username: creds.employeeUsername, password: creds.employeePassword, ...(mainIdHint ? { mainId: mainIdHint } : {}) },
  })
  const ud = user.json?.data
  if (user.status !== 200 || user.json?.code !== 0 || !ud?.token) fail(`employee login failed: HTTP ${user.status} code=${user.json?.code} ${user.text.slice(0, 200)}`)
  ctx.userToken = ud.token
  ctx.mainId = ctx.mainId || String(ud.profile?.mainId || '')
  ctx.userId = String(ud.profile?.userId || '')
  ctx.username = String(admin.json.profile?.username || '')
  return loginBase
}

function compiledMcpName(toolId, nativeName) {
  const safe = String(nativeName).replace(/[^a-zA-Z0-9_]+/g, '_').replace(/^_+|_+$/g, '').toLowerCase() || 'tool'
  const digest = crypto.createHash('sha256').update(`mcp:${toolId}:${nativeName}`, 'utf8').digest('hex').slice(0, 10)
  return `askai_mcp_${safe.slice(0, 80)}_${digest}`
}

const INSTRUCTIONS = [
  '你是「MCP 工具演示」助手，用来验证 MOVO 工具中心的 MCP 直连通路。',
  '你可以使用的 MCP 工具来自 mcp_demo 服务：',
  '- add_numbers：计算两个数字的和。参数 a、b 必须是数字；当用户要求做加法、口算或“用 mcp 工具算”时，必须调用它，不要心算。',
  '- now_time：返回 Asia/Shanghai 当前时间。用户问现在几点/当前时间时调用它。',
  '回答规则：算出结果后直接给出工具返回的数字。加法回答格式如「17 + 25 = 42（由 MCP 工具 add_numbers 计算）」。',
  '不要编造工具没有返回的结果；工具调用失败时如实说明失败原因。',
].join('\n')

async function main() {
  let credentialsPath = args.credentials ? String(args.credentials) : ''
  if (args['admin-token']) ctx.adminToken = String(args['admin-token'])
  if (args['user-token']) ctx.userToken = String(args['user-token'])
  if (args['main-id']) ctx.mainId = String(args['main-id'])
  if (!credentialsPath && !(ctx.adminToken && ctx.userToken)) {
    const fallback = `${REPO_ROOT}scripts/mcp-demo/credentials.json`
    if (fs.existsSync(fallback)) credentialsPath = fallback
    else fail('no credentials: pass --credentials <json> or --admin-token/--user-token/--main-id')
  }
  if (!ctx.adminToken || !ctx.userToken) {
    const loginBase = await loginFromCredentials(credentialsPath, ctx.mainId || '')
    check('admin + employee login', Boolean(ctx.adminToken && ctx.userToken), `mainId=${ctx.mainId} user=${ctx.username}`)
    result.tenant = { mainId: ctx.mainId, userId: ctx.userId || '', loginBase }
  } else {
    result.tenant = { mainId: ctx.mainId }
  }
  if (!ctx.mainId) {
    // The tenant id is only needed for reporting; read it from a tool list if absent.
    const probe = await adminReq('GET', '/tools')
    ctx.mainId = String(probe.json?.[0]?.mainId || '')
    result.tenant.mainId = ctx.mainId
  }
  if (TOKENS_OUT) {
    fs.writeFileSync(TOKENS_OUT, JSON.stringify({ base: BASE, mainId: ctx.mainId, userId: ctx.userId || '', adminToken: ctx.adminToken, userToken: ctx.userToken, refreshedAt: new Date().toISOString() }, null, 2), 'utf8')
    console.log(`tokens written to ${TOKENS_OUT} (do not commit)`)
  }

  // ---- 1. tool: create or reuse -------------------------------------------
  console.log('\n== 1. external tool (type=mcp) ==')
  const toolList = await adminReq('GET', '/tools')
  if (toolList.status !== 200 || !Array.isArray(toolList.json)) fail(`GET /tools failed: HTTP ${toolList.status} ${toolList.text.slice(0, 200)}`)
  const before = { count: toolList.json.length, types: toolList.json.reduce((acc, t) => { acc[t.type] = (acc[t.type] || 0) + 1; return acc }, {}) }
  result.toolBefore = before
  let tool = toolList.json.find((t) => t.name === TOOL_NAME) || null
  result.createdNewTool = !tool
  let headers = {}
  if (DEMO_KEY) headers['X-Demo-Key'] = DEMO_KEY
  const baseConfig = {
    endpoint: ENDPOINT,
    headers,
    authType: DEMO_KEY ? 'api_key' : 'none',
    ...(DEMO_KEY ? { apiKeyHeader: 'X-Demo-Key', authToken: DEMO_KEY } : {}),
    timeoutSeconds: 20,
  }
  if (!tool) {
    const created = await adminReq('POST', '/tools', {
      name: TOOL_NAME,
      displayName: DISPLAY_NAME,
      businessGroup: BUSINESS_GROUP,
      type: 'mcp',
      description: 'MCP Streamable HTTP 直连演示服务：add_numbers（两数相加）与 now_time（当前时间）。',
      usageHint: '当用户要求做加法或查询当前时间时使用。',
      tags: ['mcp', 'demo', '计算', '时间'],
      status: 'disabled',
      config: { ...baseConfig, enabledToolNames: [] },
    })
    if (created.status !== 201) fail(`create tool failed: HTTP ${created.status} ${created.text.slice(0, 400)}`)
    tool = created.json
    check('POST /tools created type=mcp tool (status=disabled)', tool.type === 'mcp' && tool.status === 'disabled' && tool.discoveredTools?.length === 0, `id=${tool.id}`)
  } else {
    console.log(`reusing existing tool ${tool.name} (${tool.id})`)
    // Refresh display metadata + endpoint, but keep the current enabled selection until re-discovery.
    const patched = await adminReq('PATCH', `/tools/${tool.id}`, {
      displayName: DISPLAY_NAME, businessGroup: BUSINESS_GROUP, type: 'mcp',
      description: 'MCP Streamable HTTP 直连演示服务：add_numbers（两数相加）与 now_time（当前时间）。',
      usageHint: '当用户要求做加法或查询当前时间时使用。',
      tags: ['mcp', 'demo', '计算', '时间'],
      config: { ...tool.config, ...baseConfig },
    })
    if (patched.status !== 200) fail(`refresh existing tool failed: HTTP ${patched.status} ${patched.text.slice(0, 400)}`)
    tool = patched.json
  }
  result.tool = { id: tool.id, name: tool.name, displayName: tool.displayName, businessGroup: tool.businessGroup, type: tool.type, status: tool.status }
  result.toolConfig = { ...baseConfig, headers: DEMO_KEY ? { 'X-Demo-Key': '***' } : {}, ...(DEMO_KEY ? { authToken: '***' } : {}) }

  // ---- 2. discover ----------------------------------------------------------
  console.log('\n== 2. discover (tools/list) ==')
  const disc = await adminReq('POST', `/tools/${tool.id}/discover`)
  if (disc.status !== 200 || !disc.json?.success) fail(`discover failed: HTTP ${disc.status} ${disc.text.slice(0, 500)}`)
  check('POST /tools/{id}/discover returned 2 tools', (disc.json.tools || []).length === 2, disc.json.message || '')
  const afterDiscover = await adminReq('GET', `/tools/${tool.id}`)
  if (afterDiscover.status !== 200) fail(`get tool after discover failed: HTTP ${afterDiscover.status}`)
  tool = afterDiscover.json
  const discovered = tool.discoveredTools || []
  result.discoveredTools = discovered.map((d) => ({
    name: d.name, description: d.description, inputSchema: d.inputSchema, outputSchema: d.outputSchema, annotations: d.annotations,
  }))
  const nativeNames = discovered.map((d) => d.name).sort()
  check('discoveredTools persisted with 2 names (add_numbers, now_time)', nativeNames.join(',') === 'add_numbers,now_time', nativeNames.join(','))
  check('discovered add_numbers has inputSchema.required=[a,b] + outputSchema', JSON.stringify(discovered.find((d) => d.name === 'add_numbers')?.inputSchema?.required || []) === '["a","b"]' && Boolean(discovered.find((d) => d.name === 'add_numbers')?.outputSchema?.properties?.result), JSON.stringify(discovered.find((d) => d.name === 'add_numbers')?.inputSchema?.required || []))
  check('discover does not auto-enable (enabledToolNames still empty)', (tool.config?.enabledToolNames || []).length === 0, JSON.stringify(tool.config?.enabledToolNames || []))

  // ---- 3. activation guard --------------------------------------------------
  console.log('\n== 3. activation guard ==')
  if (tool.status !== 'active') {
    const guard = await adminReq('PATCH', `/tools/${tool.id}`, { status: 'active' })
    result.activationGuard = { status: guard.status, detail: guard.json?.detail || guard.text.slice(0, 300) }
    check('PATCH status=active without enabledToolNames is rejected (HTTP 400)', guard.status === 400 && String(guard.json?.detail || '').includes('MCP'), `HTTP ${guard.status} ${result.activationGuard.detail}`)
  }

  // ---- 4. enable discovered tools + activate --------------------------------
  console.log('\n== 4. enable + activate ==')
  const desiredConfig = { ...tool.config, ...baseConfig, enabledToolNames: nativeNames }
  const activated = await adminReq('PATCH', `/tools/${tool.id}`, { config: desiredConfig, status: 'active' })
  if (activated.status !== 200) fail(`activate tool failed: HTTP ${activated.status} ${activated.text.slice(0, 400)}`)
  tool = activated.json
  check('PATCH enabledToolNames=[add_numbers,now_time] + status=active', tool.status === 'active' && JSON.stringify([...tool.config.enabledToolNames].sort()) === '["add_numbers","now_time"]', JSON.stringify(tool.config.enabledToolNames))
  const readBack = await adminReq('GET', `/tools/${tool.id}`)
  check('GET /tools/{id} reads back active + enabledToolNames', readBack.json?.status === 'active' && (readBack.json?.config?.enabledToolNames || []).length === 2, readBack.json?.status)
  result.tool.status = tool.status
  result.toolConfig.enabledToolNames = tool.config.enabledToolNames

  // ---- 5. admin test (real MCP tools/call from chat-api) --------------------
  console.log('\n== 5. admin POST /tools/{id}/test (real tools/call) ==')
  const addTest = await adminReq('POST', `/tools/${tool.id}/test`, { input: { toolName: 'add_numbers', arguments: { a: 17, b: 25 } } })
  const addData = addTest.json || {}
  const addStructured = addData.raw?.structuredContent || {}
  result.adminTest = {
    add_numbers: {
      httpStatus: addTest.status,
      success: addData.success,
      status: addData.status,
      message: addData.message,
      responseSummary: addData.responseSummary,
      structuredContent: addStructured,
      rawContent: addData.raw?.content,
    },
  }
  check('admin test add_numbers{a:17,b:25}: HTTP 200 + success', addTest.status === 200 && addData.success === true, `status=${addTest.status} success=${addData.success}`)
  check('admin test add_numbers: structuredContent.result === 42', addStructured.result === 42, JSON.stringify(addStructured))
  check('admin test add_numbers: responseSummary mentions 42', String(addData.responseSummary || '').includes('42'), String(addData.responseSummary || '').slice(0, 120))
  const timeTest = await adminReq('POST', `/tools/${tool.id}/test`, { input: { toolName: 'now_time', arguments: {} } })
  const timeData = timeTest.json || {}
  const timeStructured = timeData.raw?.structuredContent || {}
  result.adminTest.now_time = {
    httpStatus: timeTest.status, success: timeData.success, status: timeData.status,
    responseSummary: timeData.responseSummary, structuredContent: timeStructured,
  }
  check('admin test now_time: success + Asia/Shanghai time', timeTest.status === 200 && timeData.success === true && timeStructured.timezone === 'Asia/Shanghai', JSON.stringify(timeStructured))

  // ---- 6. catalog ------------------------------------------------------------
  console.log('\n== 6. GET /tools/catalog ==')
  const cat = await adminReq('GET', '/tools/catalog')
  if (cat.status !== 200) fail(`GET /tools/catalog failed: HTTP ${cat.status} ${cat.text.slice(0, 300)}`)
  const item = (cat.json?.items || []).find((i) => i.key === `tool:${tool.id}`)
  if (!item) fail(`catalog does not contain business item tool:${tool.id}`)
  result.catalogItem = {
    key: item.key, name: item.name, label: item.label, businessGroup: item.businessGroup, category: item.category,
    layer: item.layer, enabled: item.enabled, toolType: item.toolType, compiledNames: item.compiledNames,
  }
  result.catalogSummary = cat.json?.summary || {}
  const computed = Object.fromEntries(nativeNames.map((n) => [n, compiledMcpName(tool.id, n)]))
  result.compiledNames = computed
  check('catalog business item exists for the MCP tool', item.layer === 'business' && item.enabled === true && item.toolType === 'mcp', `key=${item.key}`)
  check('catalog businessGroup/category is 数据与计算', item.businessGroup === BUSINESS_GROUP && item.category === BUSINESS_GROUP, `${item.businessGroup} / ${item.category}`)
  check('catalog compiledNames match computed askai_mcp_* names', JSON.stringify([...item.compiledNames].sort()) === JSON.stringify(Object.values(computed).sort()), (item.compiledNames || []).join(','))
  check('catalog compiled names use askai_mcp_ prefix', (item.compiledNames || []).every((n) => n.startsWith('askai_mcp_')), (item.compiledNames || []).join(','))
  result.after = { toolCount: (await adminReq('GET', '/tools')).json?.length }

  // ---- 7. agent + allowlist + publish ----------------------------------------
  if (!SKIP_AGENT) {
    console.log('\n== 7. business agent mcp-demo + toolAllowlist + publish ==')
    const agentList = await adminReq('GET', '/business-agents')
    if (agentList.status !== 200 || !Array.isArray(agentList.json)) fail(`GET /business-agents failed: HTTP ${agentList.status}`)
    let agent = agentList.json.find((a) => a.key === AGENT_KEY) || null
    const compiledAll = Object.values(computed)
    if (!agent) {
      const created = await adminReq('POST', '/business-agents', {
        key: AGENT_KEY, name: AGENT_NAME, description: '验证工具中心 MCP 直连（mcp_demo：add_numbers / now_time）。',
        icon: '🧮', instructions: INSTRUCTIONS, toolAllowlist: compiledAll, toolApproval: [],
      })
      if (created.status !== 201) fail(`create agent failed: HTTP ${created.status} ${created.text.slice(0, 400)}`)
      agent = created.json
      check('POST /business-agents created mcp-demo (draft)', agent.key === AGENT_KEY && agent.status === 'draft', `id=${agent.id}`)
    } else {
      console.log(`reusing existing agent ${agent.key} (${agent.id}); merging allowlist`)
    }
    const mergedAllowlist = [...new Set([...(agent.toolAllowlist || []), ...compiledAll])]
    const patchBody = {
      name: AGENT_NAME, description: '验证工具中心 MCP 直连（mcp_demo：add_numbers / now_time）。',
      icon: '🧮', instructions: INSTRUCTIONS, toolAllowlist: mergedAllowlist,
    }
    const patchedAgent = await adminReq('PATCH', `/business-agents/${agent.id}`, patchBody)
    if (patchedAgent.status !== 200) fail(`PATCH agent failed: HTTP ${patchedAgent.status} ${patchedAgent.text.slice(0, 400)}`)
    check('agent toolAllowlist contains both compiled MCP names', compiledAll.every((n) => patchedAgent.json.toolAllowlist.includes(n)), JSON.stringify(patchedAgent.json.toolAllowlist))
    const published = await adminReq('POST', `/business-agents/${agent.id}/publish`)
    if (published.status !== 200) fail(`publish agent failed: HTTP ${published.status} ${published.text.slice(0, 400)}`)
    const afterPublish = await adminReq('GET', `/business-agents/${agent.id}`)
    const a = afterPublish.json || {}
    result.agent = {
      id: a.id, key: a.key, name: a.name, status: a.status, publishedVersion: a.publishedVersion, publishedAt: a.publishedAt,
      toolAllowlist: a.toolAllowlist || [], toolApproval: a.toolApproval || [], pluginIds: a.pluginIds || [],
      modelInstanceId: a.modelInstanceId || '', instructionsHead: String(a.instructions || '').slice(0, 200),
    }
    check('agent published: status=active, publishedVersion >= 1', a.status === 'active' && Number(a.publishedVersion) >= 1, `pv=${a.publishedVersion}`)
    check('published agent allowlist still includes both MCP names', compiledAll.every((n) => (a.toolAllowlist || []).includes(n)), JSON.stringify(a.toolAllowlist))
    if (ctx.userToken) {
      const pub = await userReq('GET', `/business-agents/${encodeURIComponent(AGENT_KEY)}`)
      result.publicAgentRead = { httpStatus: pub.status, key: pub.json?.key, name: pub.json?.name, status: pub.json?.status }
      check('public GET /askai-api/api/business-agents/mcp-demo resolves published agent', pub.status === 200 && pub.json?.key === AGENT_KEY && pub.json?.status === 'active', JSON.stringify(result.publicAgentRead))
    }
  }

  // ---- 8. baseline intact ----------------------------------------------------
  console.log('\n== 8. existing state intact ==')
  const finalTools = await adminReq('GET', '/tools')
  const finalAgents = await adminReq('GET', '/business-agents')
  result.after = {
    toolCount: finalTools.json?.length, agentCount: finalAgents.json?.length,
    httpTools: (finalTools.json || []).filter((t) => t.type === 'http').length,
    mcpTools: (finalTools.json || []).filter((t) => t.type === 'mcp').map((t) => ({ id: t.id, name: t.name, status: t.status })),
  }
  check('existing HTTP tools untouched (count >= 18)', result.after.httpTools >= 18, `http=${result.after.httpTools} total=${result.after.toolCount}`)
}

main().catch((err) => {
  result.error = err?.message || String(err)
  failures.push(`fatal: ${result.error}`)
  console.error('FATAL:', result.error)
}).finally(() => {
  writeOut()
  console.log(`\n${failures.length ? `${failures.length} check(s) FAILED: ${failures.join(' | ')}` : `all ${result.checks.length} checks passed`}`)
  if (OUT) console.log(`result written to ${OUT}`)
  process.exitCode = failures.length ? 1 : 0
})
