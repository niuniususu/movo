// T-0098 投诉处理单 · 一键配置（只用现有 admin/user API；不改平台代码、不装 DSH 插件）
//
// 做什么：
//   1) 检查宿主机 mock 业务服务健康（默认 http://127.0.0.1:17892/health）；
//   2) 经 admin-api /api/tools 创建/更新 5 个 external HTTP 工具，指向 mock 业务服务
//      （runtime host 容器经 http://host.docker.internal:17892 访问）；
//   3) 按工具 id 计算编译后的模型侧工具名 askai_http_<name>_<sha256 前 10 位>，写入 toolAllowlist 与 uiBindings[].tool；
//   4) 创建/更新并发布业务 Agent `complaint-desk`（pages + file schema + flows + uiBindings，无插件、无降级）；
//   5) 读回校验发布结果 + 公共 interaction-pages / ui manifest 探测；
//   6) 直接对 mock 业务服务做业务冒烟（打开表单意图→建单→进度→回复草稿→批注修订），断言响应里没有 __movo_ui；
//   7) 结果打印并写入 scripts/complaint-demo/dist/setup.json。
//
// 运行（先启动 mock：node scripts/complaint-demo/mock-service.mjs）：
//   & 'D:\develop\dsh\resources\runtime\primary-runtime\dependencies\node\bin\node.exe' `
//     D:\movo-poc\movo\scripts\complaint-demo\setup.mjs
//
// 环境变量：
//   MOVO_BASE_URL              默认 http://localhost:3000
//   MOVO_TOKENS                默认 D:/movo-poc/poc/tokens.json（需含 adminToken、userToken）
//   MOVO_MOCK_PUBLIC_URL       工具配置里 mock 的地址（runtime host 视角），默认 http://host.docker.internal:17892
//   MOVO_MOCK_HOST_URL         本脚本直连 mock 的地址（宿主机视角），默认 http://127.0.0.1:17892
//   MOVO_COMPLAINT_SETUP_OUT   结果输出路径，默认 scripts/complaint-demo/dist/setup.json
//
// 不降级：如果当前部署的 admin-api / chat-api 还不支持 uiBindings 或 schema file 字段，
// 发布会被拒绝，本脚本直接失败（ok:false）并写清原因，绝不回退成旧配置。
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import {
  AGENT_KEY, AGENT_NAME, PAGE_ID, FLOW_ID, JOB_TITLE, TOOL_NAMES,
  compiledToolName, toolDefinitions, buildComplaintAgentConfig, evaluateBindings, containsMovoUi,
} from './agent-config.mjs'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const BASE = (process.env.MOVO_BASE_URL || 'http://localhost:3000').replace(/\/+$/, '')
const TOKENS_PATH = process.env.MOVO_TOKENS || 'D:/movo-poc/poc/tokens.json'
const OUT_PATH = process.env.MOVO_COMPLAINT_SETUP_OUT || path.join(HERE, 'dist', 'setup.json')
const MOCK_PUBLIC_URL = (process.env.MOVO_MOCK_PUBLIC_URL || 'http://host.docker.internal:17892').replace(/\/+$/, '')
const MOCK_HOST_URL = (process.env.MOVO_MOCK_HOST_URL || 'http://127.0.0.1:17892').replace(/\/+$/, '')

const out = {
  startedAt: new Date().toISOString(),
  task: 'T-0098 complaint-desk',
  base: BASE,
  mock: { publicUrl: MOCK_PUBLIC_URL, hostUrl: MOCK_HOST_URL },
  degraded: false,
  tools: [],
  compiledNames: {},
  agent: null,
  checks: {},
  steps: [],
}
const log = (...args) => {
  const line = args.map((x) => (typeof x === 'string' ? x : JSON.stringify(x))).join(' ')
  console.log(line)
  out.steps.push(line)
}

async function api(method, p, body, token, extraHeaders) {
  const headers = { Accept: 'application/json', ...(extraHeaders || {}) }
  if (token) headers.Authorization = 'Bearer ' + token
  let payload
  if (body !== undefined) {
    headers['Content-Type'] = 'application/json'
    payload = JSON.stringify(body)
  }
  const res = await fetch(BASE + p, { method, headers, body: payload })
  const text = await res.text()
  let json
  try { json = JSON.parse(text) } catch { json = { _raw: text.slice(0, 2000) } }
  return { status: res.status, json, text }
}

function detailOf(res) {
  const j = res.json
  if (j && typeof j === 'object') return String(j.detail ? JSON.stringify(j.detail) : (j._raw || JSON.stringify(j)))
  return String(res.text || '')
}

function listOf(j) {
  if (Array.isArray(j)) return j
  if (j && Array.isArray(j.data)) return j.data
  if (j && j.data && Array.isArray(j.data.items)) return j.data.items
  return []
}

function unwrapAgent(j) {
  if (j && j.data && typeof j.data === 'object' && (j.data.id || j.data.key)) return j.data
  return j
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

function assert(condition, message) {
  if (!condition) throw new Error(message)
}

function pushCheck(name, ok, detail) {
  out.checks[name] = { ok: Boolean(ok), detail: detail === undefined ? '' : detail }
  if (!ok) throw new Error(`check failed: ${name}${detail ? ' — ' + JSON.stringify(detail).slice(0, 600) : ''}`)
}

// ---------------------------------------------------------------------------
// 1. mock business service health
// ---------------------------------------------------------------------------
async function checkMockHealth() {
  let res
  try {
    res = await fetch(`${MOCK_HOST_URL}/health`, { headers: { Accept: 'application/json' } })
  } catch (err) {
    throw new Error(`mock 业务服务不可达（${MOCK_HOST_URL}/health）：${String(err && err.message || err)}。请先启动：node scripts/complaint-demo/mock-service.mjs`)
  }
  const body = await res.json().catch(() => ({}))
  pushCheck('mockHealth', res.status === 200 && body.ok === true && body.service === 'complaint-demo-mock', body)
  log('mock health:', JSON.stringify(body).slice(0, 240))
  out.mock.health = body
}

// ---------------------------------------------------------------------------
// 2. external HTTP tools (admin-api /api/tools)
// ---------------------------------------------------------------------------
async function upsertTools(at) {
  const defs = toolDefinitions(MOCK_PUBLIC_URL)
  const listed = await api('GET', '/admin-api/api/tools', undefined, at)
  if (listed.status !== 200) throw new Error('list tools failed: HTTP ' + listed.status + ' ' + detailOf(listed).slice(0, 400))
  const existing = listOf(listed.json)
  for (const def of defs) {
    const found = existing.find((t) => t && t.name === def.name && String(t.type || 'http') === 'http')
    let res
    let action
    if (found) {
      res = await api('PUT', `/admin-api/api/tools/${encodeURIComponent(found.id)}`, def, at)
      action = 'updated'
    } else {
      res = await api('POST', '/admin-api/api/tools', def, at)
      action = 'created'
    }
    if (res.status >= 300) throw new Error(`tool ${def.name} ${action} failed: HTTP ${res.status} ${detailOf(res).slice(0, 600)}`)
    let doc = res.json && typeof res.json === 'object' ? res.json : {}
    // POST 创建时后端会把 status 强制为 disabled：再 PATCH 成 active。
    if (String(doc.status || '') !== 'active') {
      const patched = await api('PATCH', `/admin-api/api/tools/${encodeURIComponent(doc.id)}`, { status: 'active' }, at)
      if (patched.status >= 300) throw new Error(`tool ${def.name} activate failed: HTTP ${patched.status} ${detailOf(patched).slice(0, 600)}`)
      doc = patched.json
    }
    assert(doc && doc.id, `tool ${def.name} response has no id`)
    assert(doc.status === 'active', `tool ${def.name} not active after upsert`)
    const compiled = compiledToolName(doc.id, def.name)
    out.tools.push({ name: def.name, id: doc.id, action, type: doc.type, status: doc.status, compiledName: compiled, url: def.config.url, method: def.config.method })
    out.compiledNames[compiledKeyOf(def.name)] = compiled
    log(`tool ${action}: ${def.name} id=${doc.id} active → compiled=${compiled}`)
  }
  // read back and verify
  const again = await api('GET', '/admin-api/api/tools', undefined, at)
  const rows = listOf(again.json)
  for (const t of out.tools) {
    const row = rows.find((r) => r && r.id === t.id)
    assert(row && row.status === 'active', `tool ${t.name} missing/not active on read-back`)
    assert(String(row.config && row.config.url || '') === t.url, `tool ${t.name} url mismatch on read-back`)
  }
  pushCheck('externalTools', true, out.tools.map((t) => `${t.name}:${t.action}:active`).join(', '))

  // 用 admin-api 已有的「测试工具」接口做一次容器内连通性验证：
  // admin-api 容器经 host.docker.internal 调 mock 的 /api/complaint-form-intent，证明容器→宿主机端口可达、
  // 且响应是纯业务 JSON（raw.ok=true、无 __movo_ui）。
  const openTool = out.tools.find((t) => t.name === TOOL_NAMES.open_form)
  const probe = await api('POST', `/admin-api/api/tools/${encodeURIComponent(openTool.id)}/test`, { input: { body: { topic: 'setup 连通性检查' }, query: {}, headers: {}, path: {} } }, at)
  const pj = probe.json || {}
  const reachable = probe.status === 200 && pj.success === true && pj.raw && pj.raw.ok === true && pj.raw.formId === 'complaint-form' && !containsMovoUi(pj.raw)
  out.mock.remoteTest = { httpStatus: probe.status, success: pj.success, message: pj.message, raw: pj.raw || null }
  pushCheck('toolReachabilityFromContainer', reachable, { httpStatus: probe.status, message: pj.message, raw: pj.raw || pj._raw || (pj.detail ? JSON.stringify(pj.detail).slice(0, 300) : '') })
  log('tool reachability (admin container → host mock):', probe.status, pj.success === true ? 'success' : 'failed', pj.message || '')
}

function compiledKeyOf(toolName) {
  for (const [key, value] of Object.entries(TOOL_NAMES)) if (value === toolName) return key
  return toolName
}

// ---------------------------------------------------------------------------
// 3. agent config + publish
// ---------------------------------------------------------------------------
async function upsertAgent(at, ut) {
  const html = fs.readFileSync(path.join(HERE, 'complaint-form.html'), 'utf8')
  const instructionsTemplate = fs.readFileSync(path.join(HERE, 'instructions.md'), 'utf8')
  const compiledNames = out.compiledNames
  for (const key of ['open_form', 'create', 'status', 'draft', 'revise']) assert(compiledNames[key], 'missing compiled name for ' + key)
  const cfg = buildComplaintAgentConfig({ compiledNames, html, instructionsTemplate })
  // 仅本地校验用：确认模板占位符全部被替换成编译名
  assert(!/\{\{[A-Z_]+\}\}/.test(cfg.instructions), 'instructions still contains an unresolved {{PLACEHOLDER}}')
  for (const name of Object.values(compiledNames)) assert(cfg.instructions.includes(name), 'instructions does not mention tool ' + name)

  const list = await api('GET', '/admin-api/api/business-agents', undefined, at)
  if (list.status !== 200) throw new Error('list agents failed: HTTP ' + list.status + ' ' + detailOf(list).slice(0, 400))
  const existing = listOf(list.json).find((a) => a && a.key === AGENT_KEY)
  out.agentBefore = existing ? { id: existing.id, status: existing.status, publishedVersion: existing.publishedVersion } : null

  let save
  if (existing) {
    const payload = { ...cfg }
    delete payload.key // PATCH 不接受 key（不变）
    save = await api('PATCH', `/admin-api/api/business-agents/${existing.id}`, payload, at)
  } else {
    save = await api('POST', '/admin-api/api/business-agents', cfg, at)
  }
  log('save agent:', save.status, JSON.stringify(save.json).slice(0, 260))
  if (save.status >= 300) {
    const hint = save.status === 400 || save.status === 422
      ? '（当前部署的 admin-api 可能还不支持 uiBindings 或 schema file 字段；需先部署 t1/t5 后端，不得降级配置）'
      : ''
    throw new Error(`agent save failed: HTTP ${save.status} ${detailOf(save).slice(0, 1000)} ${hint}`)
  }
  const doc = unwrapAgent(save.json)
  const aid = doc.id || (existing && existing.id)
  assert(aid, 'agent id missing after save')
  out.agentAction = existing ? 'updated' : 'created'

  const pub = await api('POST', `/admin-api/api/business-agents/${encodeURIComponent(aid)}/publish`, {}, at)
  log('publish:', pub.status, JSON.stringify(pub.json).slice(0, 300))
  if (pub.status >= 300) {
    throw new Error(`agent publish failed: HTTP ${pub.status} ${detailOf(pub).slice(0, 1200)}（未降级；若提示 uiBindings/file 不支持，请等 t1/t5 后端部署后再运行）`)
  }

  // read back and verify frozen published config
  const got = await api('GET', `/admin-api/api/business-agents/${encodeURIComponent(aid)}`, undefined, at)
  assert(got.status === 200, 'agent read-back failed: HTTP ' + got.status)
  const gd = unwrapAgent(got.json)
  const page = (gd.pages || []).find((p) => p.id === PAGE_ID)
  const fields = (page && page.schema && page.schema.fields) || []
  const voucher = fields.find((f) => f.name === 'vouchers')
  out.agent = {
    id: aid,
    key: gd.key,
    name: gd.name,
    status: gd.status,
    publishedVersion: gd.publishedVersion,
    pluginIds: gd.pluginIds || [],
    toolAllowlist: gd.toolAllowlist || [],
    pages: (gd.pages || []).map((p) => ({
      id: p.id,
      title: p.title,
      display: p.display,
      ttlSeconds: p.ttlSeconds,
      htmlChars: (p.html || '').length,
      schemaFields: ((p.schema && p.schema.fields) || []).map((f) => `${f.name}:${f.type}${f.required ? '*' : ''}`),
    })),
    flows: gd.flows || [],
    uiBindings: gd.uiBindings || [],
  }
  log('agent:', JSON.stringify({ ...out.agent, uiBindings: out.agent.uiBindings.map((b) => ({ tool: b.tool, when: b.when, uiType: b.ui && b.ui.type })) }).slice(0, 1100))

  pushCheck('agentActive', gd.status === 'active' && Number(gd.publishedVersion) >= 1, { status: gd.status, publishedVersion: gd.publishedVersion })
  pushCheck('agentNoPlugin', Array.isArray(gd.pluginIds) && gd.pluginIds.length === 0, gd.pluginIds)
  const expectedAllow = ['open_form', 'create', 'status', 'draft', 'revise'].map((k) => compiledNames[k])
  pushCheck('toolAllowlistCompiled', JSON.stringify(gd.toolAllowlist || []) === JSON.stringify(expectedAllow), gd.toolAllowlist)
  pushCheck('pageInline', Boolean(page) && page.display === 'inline', page && page.display)
  pushCheck('voucherFileField', Boolean(voucher) && voucher.type === 'file' && voucher.required === true
    && voucher.options && voucher.options.maxFiles === 3 && voucher.options.maxSizeMb === 10, voucher)
  pushCheck('flowSteps', JSON.stringify((gd.flows || [])[0] && gd.flows[0].steps) === JSON.stringify([{ type: 'open_form', pageId: PAGE_ID }, { type: 'job' }, { type: 'artifact' }]), gd.flows)
  const bindings = gd.uiBindings || []
  pushCheck('uiBindingsFrozen', bindings.length === 4
    && bindings.every((b) => expectedAllow.includes(b.tool))
    && bindings.map((b) => b.ui && b.ui.type).join(',') === 'open_form,job,artifact,artifact', bindings.map((b) => ({ tool: b.tool, ui: b.ui && b.ui.type })))

  // public probes (user token)
  const probes = {}
  const pagesList = await api('GET', `/askai-api/api/interaction-pages?agentKey=${AGENT_KEY}`, undefined, ut)
  probes.pagesList = {
    status: pagesList.status,
    pages: ((pagesList.json && pagesList.json.pages) || pagesList.json && pagesList.json.data && pagesList.json.data.pages || []).map((p) => ({ ...p, html: p.html ? `<${p.html.length} chars>` : p.html })),
    flows: (pagesList.json && (pagesList.json.flows || (pagesList.json.data && pagesList.json.data.flows))) || undefined,
  }
  const pageOne = await api('GET', `/askai-api/api/interaction-pages/${PAGE_ID}?agentKey=${AGENT_KEY}`, undefined, ut)
  probes.page = { status: pageOne.status, body: JSON.parse(JSON.stringify(pageOne.json, (k, v) => (k === 'html' && typeof v === 'string' ? `<${v.length} chars>` : v))) }
  const man = await api('GET', `/askai-api/api/ui/manifest?agentKey=${AGENT_KEY}`, undefined, ut)
  probes.manifest = { status: man.status, body: man.json }
  out.probes = probes
  log('probe pages:', probes.pagesList.status, 'page:', probes.page.status, 'manifest:', probes.manifest.status,
    'types:', JSON.stringify((man.json && man.json.protocol && man.json.protocol.types) || null))
  pushCheck('publicInteractionPages', pagesList.status === 200 && pageOne.status === 200, { list: pagesList.status, page: pageOne.status })
  pushCheck('publicManifest', man.status === 200, man.status)
  return { compiledNames, bindings }
}

// ---------------------------------------------------------------------------
// 4. business-side smoke against the mock (direct HTTP, no MOVO runtime)
// ---------------------------------------------------------------------------
async function mockJson(method, p, body, headers) {
  const h = { Accept: 'application/json', ...(headers || {}) }
  if (body !== undefined) h['Content-Type'] = 'application/json'
  const res = await fetch(MOCK_HOST_URL + p, { method, headers: h, body: body === undefined ? undefined : JSON.stringify(body) })
  const text = await res.text()
  let json
  try { json = JSON.parse(text) } catch { json = { _raw: text.slice(0, 500) } }
  return { status: res.status, json }
}

async function businessSmoke(bindings) {
  const smoke = {}
  // 4.1 open-form intent
  const intent = await mockJson('POST', '/api/complaint-form-intent', { topic: '商品质量问题' })
  pushCheck('mockIntent', intent.status === 200 && intent.json.ok === true && intent.json.formId === PAGE_ID && !containsMovoUi(intent.json), intent.json)
  smoke.formIntent = intent.json
  // 4.2 create (mock-only header: skip real job pushes)
  const complaint = {
    complaintType: '商品质量问题',
    orderNo: 'MO202612260001',
    contactName: '验收测试用户',
    contactPhone: '13800000001',
    demand: '退款',
    description: '收到的商品外包装破损，商品表面有明显划痕，申请退货退款。',
    vouchers: [{ fileId: 'selftest-voucher-001', name: '破损商品照片.jpg', size: 2048, mime: 'image/jpeg' }],
  }
  const created = await mockJson('POST', '/api/complaints', complaint, { 'x-mock-no-push': '1' })
  const cj = created.json
  pushCheck('mockCreate', created.status === 200 && cj.ok === true && /^CPT-\d{8}-[A-F0-9]{8}$/.test(cj.ticketId || '') && /^cbt_[a-f0-9]{32}$/.test(cj.callbackToken || '') && !containsMovoUi(cj), cj)
  smoke.create = cj
  const ticketId = cj.ticketId
  // 4.3 status
  const status = await mockJson('GET', `/api/complaints/${encodeURIComponent(ticketId)}?waitSeconds=5`)
  pushCheck('mockStatus', status.status === 200 && status.json.ok === true && status.json.ready === true && status.json.percent === 100 && !('callbackToken' in status.json) && !containsMovoUi(status.json), status.json)
  smoke.status = status.json
  // 4.4 reply draft
  const draft = await mockJson('GET', `/api/complaints/${encodeURIComponent(ticketId)}/reply-draft`)
  const dj = draft.json
  pushCheck('mockDraft', draft.status === 200 && dj.ok === true && typeof dj.title === 'string' && dj.title.length <= 200
    && typeof dj.summary === 'string' && dj.summary.length > 0
    && typeof dj.draftHtml === 'string' && dj.draftHtml.startsWith('<!doctype html>') && dj.draftHtml.includes(ticketId)
    && !/<script/i.test(dj.draftHtml) && !containsMovoUi(dj), { title: dj.title, summaryChars: (dj.summary || '').length, htmlChars: (dj.draftHtml || '').length })
  smoke.draft = { title: dj.title, summary: dj.summary, draftHtmlChars: (dj.draftHtml || '').length, replyVersion: dj.replyVersion }
  // 4.5 revision echo
  const documentRef = 'art_0123456789abcdef'
  const revised = await mockJson('POST', `/api/complaints/${encodeURIComponent(ticketId)}/reply-revision`, { documentRef, revisionNote: '补充 24 小时内电话回访的承诺' })
  const rj = revised.json
  pushCheck('mockRevision', revised.status === 200 && rj.ok === true && rj.documentRef === documentRef && rj.replyVersion === 2 && typeof rj.draftHtml === 'string' && rj.draftHtml.includes('修订说明') && !containsMovoUi(rj), { documentRef: rj.documentRef, replyVersion: rj.replyVersion, htmlChars: (rj.draftHtml || '').length })
  smoke.revision = { documentRef: rj.documentRef, replyVersion: rj.replyVersion, title: rj.title }

  // 4.6 evaluate the frozen uiBindings against the real business JSON (offline replica of runtime semantics)
  const c = out.compiledNames
  const oForm = evaluateBindings(bindings, c.open_form, intent.json)
  const oJob = evaluateBindings(bindings, c.create, cj)
  const oDraft = evaluateBindings(bindings, c.draft, dj)
  const oRev = evaluateBindings(bindings, c.revise, rj)
  const oNotOk = evaluateBindings(bindings, c.create, { ok: false, code: 'invalid_request' })
  const oStatusNone = evaluateBindings(bindings, c.status, status.json)
  pushCheck('bindingOpenForm', oForm.directive && oForm.directive.type === 'open_form' && oForm.directive.pageId === PAGE_ID, oForm.directive)
  pushCheck('bindingJob', oJob.directive && oJob.directive.type === 'job' && oJob.directive.jobId === cj.ticketId && oJob.directive.pushToken === cj.callbackToken && oJob.directive.title === JOB_TITLE, { ...oJob.directive, pushToken: '<redacted>' })
  pushCheck('bindingArtifactDraft', oDraft.directive && oDraft.directive.type === 'artifact' && oDraft.directive.title === dj.title
    && oDraft.directive.data && oDraft.directive.data.html === dj.draftHtml && oDraft.directive.data.summary === dj.summary
    && oDraft.directive.artifactId === undefined, { type: oDraft.directive && oDraft.directive.type, title: oDraft.directive && oDraft.directive.title, hasData: Boolean(oDraft.directive && oDraft.directive.data) })
  pushCheck('bindingArtifactRevise', oRev.directive && oRev.directive.type === 'artifact' && oRev.directive.artifactId === documentRef
    && oRev.directive.data && oRev.directive.data.html === rj.draftHtml, { type: oRev.directive && oRev.directive.type, artifactId: oRev.directive && oRev.directive.artifactId })
  pushCheck('bindingWhenFalse', Boolean(oNotOk.skipped) && !oNotOk.directive, oNotOk)
  pushCheck('bindingNoUIDirectiveTool', Boolean(oStatusNone.skipped) && !oStatusNone.directive, oStatusNone)
  smoke.bindings = {
    open_form: oForm.directive,
    job: { ...oJob.directive, pushToken: '<redacted>' },
    artifact: { type: 'artifact', title: oDraft.directive.title, data: { htmlChars: oDraft.directive.data.html.length, summary: oDraft.directive.data.summary } },
    artifactRevision: { type: 'artifact', artifactId: documentRef, title: oRev.directive.title },
    whenFalse: oNotOk.skipped,
    noBinding: oStatusNone.skipped,
  }
  out.businessSmoke = smoke
  pushCheck('businessSmoke', true, `ticket=${ticketId}; draft=${smoke.draft.draftHtmlChars} chars; revision=${rj.replyVersion}`)
}

// ---------------------------------------------------------------------------
// main
// ---------------------------------------------------------------------------
async function main() {
  const tokens = JSON.parse(fs.readFileSync(TOKENS_PATH, 'utf8').replace(/^\uFEFF/, ''))
  const at = tokens.adminToken
  const ut = tokens.userToken
  if (!at || !ut) throw new Error('tokens.json must contain adminToken and userToken')
  out.mainId = tokens.mainId || ''
  fs.mkdirSync(path.dirname(OUT_PATH), { recursive: true })

  await checkMockHealth()
  await upsertTools(at)
  const { bindings } = await upsertAgent(at, ut)
  await businessSmoke(bindings)

  out.ok = true
  out.degraded = false
  out.finishedAt = new Date().toISOString()
  log(`SETUP OK (no degradation) agent=${AGENT_KEY} tools=${out.tools.length} checks=${Object.keys(out.checks).length}`)
}

let exitCode = 0
try {
  await main()
} catch (err) {
  exitCode = 1
  out.ok = false
  out.error = String((err && err.stack) || err)
  console.error('SETUP ERROR', out.error)
  out.finishedAt = new Date().toISOString()
} finally {
  try {
    fs.mkdirSync(path.dirname(OUT_PATH), { recursive: true })
    fs.writeFileSync(OUT_PATH, JSON.stringify(out, null, 2))
    console.log('setup result written to', OUT_PATH)
  } catch (err) {
    console.error('failed to write setup result:', err)
  }
  process.exit(exitCode)
}
