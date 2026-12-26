// T-0101 工单 #4 · 团队出行方案比选（group-trip-desk）· 一键配置
// 只用现有 admin/user API：不改平台代码、不装 DSH 插件、不降级配置。
//
// 做什么：
//   1) 检查宿主机 mock 业务服务健康（默认 http://127.0.0.1:17894/health）；
//   2) 经 admin-api /api/tools 创建/更新 4 个 external HTTP 工具
//      （trip_open_form / trip_propose / trip_options / trip_confirm），指向 mock 业务服务
//      （runtime host 容器经 http://host.docker.internal:17894 访问）；
//   3) 按工具 id 计算编译后的模型侧工具名 askai_http_<name>_<sha256 前 10 位>，
//      写入 toolAllowlist 与 uiBindings[].tool；
//   4) 创建/更新并发布业务 Agent `group-trip-desk`：pages（trip-form kind=form inline、
//      trip-options kind=component inline + actions 元数据）、flows（open_form → job → custom → artifact）、
//      uiBindings（open_form / job / custom.tripOptions / artifact）、instructions；
//   5) 读回校验发布结果（含 actions 元数据）+ 公共 interaction-pages（page.actions）/ ui manifest 探测；
//   6) 直接对 mock 做业务冒烟（open_form → propose → options → confirm → feedback 改版 → 边界），
//      断言响应无 __movo_ui，并用冻结的 uiBindings 离线求值四种指令；
//   7) 结果打印并写入 scripts/trip-demo/dist/setup.json。
//
// 运行（先启动 mock：node scripts/trip-demo/mock-service.mjs）：
//   & 'D:\develop\dsh\resources\runtime\primary-runtime\dependencies\node\bin\node.exe' `
//     D:\movo-poc\movo\scripts\trip-demo\setup.mjs
//
// 环境变量：
//   MOVO_BASE_URL              默认 http://localhost:3000
//   MOVO_TOKENS                默认 D:/movo-poc/poc/tokens.json（需含 adminToken、userToken）
//   MOVO_MOCK_PUBLIC_URL       工具配置里 mock 的地址（runtime host 视角），默认 http://host.docker.internal:17894
//   MOVO_MOCK_HOST_URL         本脚本直连 mock 的地址（宿主机视角），默认 http://127.0.0.1:17894
//   MOVO_TRIP_SETUP_OUT        结果输出路径，默认 scripts/trip-demo/dist/setup.json
//
// 不降级：如果运行中的 admin-api / chat-api 还不支持 pages[].actions 元数据（T-0101 F1）、
// pages[].kind=component、flows[].steps[].type=custom（必须带 componentId）或 uiBindings 的 custom.* 指令，
// 发布会被拒绝（或读回丢失 actions），本脚本直接失败（ok:false）并写清原因，绝不回退成旧配置。
// 注意：跑本脚本前请确认 17894 mock 已启动；旧栈需要 lead 重建 admin-api / chat-api 并重启容器后重跑。
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import {
  AGENT_KEY, AGENT_NAME, PAGE_FORM_ID, PAGE_OPTIONS_ID, FLOW_ID, FLOW_TITLE, STEP_TITLES, JOB_TITLE, OPTIONS_TITLE,
  TOOL_NAMES, INTERESTS, COMPONENT_ACTIONS, compiledToolName, toolDefinitions, buildTripAgentConfig,
  evaluateBindings, containsMovoUi,
} from './agent-config.mjs'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const BASE = (process.env.MOVO_BASE_URL || 'http://localhost:3000').replace(/\/+$/, '')
const TOKENS_PATH = process.env.MOVO_TOKENS || 'D:/movo-poc/poc/tokens.json'
const OUT_PATH = process.env.MOVO_TRIP_SETUP_OUT || path.join(HERE, 'dist', 'setup.json')
const MOCK_PUBLIC_URL = (process.env.MOVO_MOCK_PUBLIC_URL || 'http://host.docker.internal:17894').replace(/\/+$/, '')
const MOCK_HOST_URL = (process.env.MOVO_MOCK_HOST_URL || 'http://127.0.0.1:17894').replace(/\/+$/, '')
const NEW_STACK_HINT = '需要本轮新栈对 pages[].actions 的支持（admin-api 校验/存储/读回 + chat-api 公共 interaction-pages 输出 actions）；请 lead 重建并重启 admin-api / chat-api 后重跑本脚本。不得为兼容旧栈删除 actions 降级。'

const out = {
  startedAt: new Date().toISOString(),
  task: 'T-0101 #4 group-trip-desk (trip-demo)',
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
  if (body !== undefined) { headers['Content-Type'] = 'application/json'; payload = JSON.stringify(body) }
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

function assert(condition, message) { if (!condition) throw new Error(message) }
function pushCheck(name, ok, detail, hint) {
  out.checks[name] = { ok: Boolean(ok), detail: detail === undefined ? '' : detail }
  if (!ok) throw new Error(`check failed: ${name}${detail ? ' — ' + JSON.stringify(detail).slice(0, 700) : ''}${hint ? ' — ' + hint : ''}`)
}

// ---------------------------------------------------------------------------
// 1. mock health
// ---------------------------------------------------------------------------
async function checkMockHealth() {
  let res
  try {
    res = await fetch(`${MOCK_HOST_URL}/health`, { headers: { Accept: 'application/json' } })
  } catch (err) {
    throw new Error(`mock 业务服务不可达（${MOCK_HOST_URL}/health）：${String((err && err.message) || err)}。请先启动：node scripts/trip-demo/mock-service.mjs`)
  }
  const body = await res.json().catch(() => ({}))
  pushCheck('mockHealth', res.status === 200 && body.ok === true && body.service === 'trip-demo-mock', body)
  log('mock health:', JSON.stringify(body).slice(0, 240))
  out.mock.health = body
}

// ---------------------------------------------------------------------------
// 2. external HTTP tools
// ---------------------------------------------------------------------------
function compiledKeyOf(toolName) {
  for (const [key, value] of Object.entries(TOOL_NAMES)) if (value === toolName) return key
  return toolName
}

async function upsertTools(at) {
  const defs = toolDefinitions(MOCK_PUBLIC_URL)
  const listed = await api('GET', '/admin-api/api/tools', undefined, at)
  if (listed.status !== 200) throw new Error('list tools failed: HTTP ' + listed.status + ' ' + detailOf(listed).slice(0, 400))
  const existing = listOf(listed.json)
  for (const def of defs) {
    const found = existing.find((t) => t && t.name === def.name && String(t.type || 'http') === 'http')
    let res
    let action
    if (found) { res = await api('PUT', `/admin-api/api/tools/${encodeURIComponent(found.id)}`, def, at); action = 'updated' }
    else { res = await api('POST', '/admin-api/api/tools', def, at); action = 'created' }
    if (res.status >= 300) throw new Error(`tool ${def.name} ${action} failed: HTTP ${res.status} ${detailOf(res).slice(0, 600)}`)
    let doc = res.json && typeof res.json === 'object' ? res.json : {}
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
  const again = await api('GET', '/admin-api/api/tools', undefined, at)
  const rows = listOf(again.json)
  for (const t of out.tools) {
    const row = rows.find((r) => r && r.id === t.id)
    assert(row && row.status === 'active', `tool ${t.name} missing/not active on read-back`)
    assert(String((row.config && row.config.url) || '') === t.url, `tool ${t.name} url mismatch on read-back`)
  }
  pushCheck('externalTools', true, out.tools.map((t) => `${t.name}:${t.action}:active`).join(', '))
}

// ---------------------------------------------------------------------------
// 3. agent config + publish
// ---------------------------------------------------------------------------
async function upsertAgent(at, ut) {
  const formHtml = fs.readFileSync(path.join(HERE, 'trip-form.html'), 'utf8')
  const optionsHtml = fs.readFileSync(path.join(HERE, 'trip-options.html'), 'utf8')
  const instructionsTemplate = fs.readFileSync(path.join(HERE, 'instructions.md'), 'utf8')
  const compiledNames = out.compiledNames
  for (const key of ['open_form', 'propose', 'options', 'confirm']) assert(compiledNames[key], 'missing compiled name for ' + key)
  const cfg = buildTripAgentConfig({ compiledNames, formHtml, optionsHtml, instructionsTemplate })
  assert(!/\{\{[A-Z_]+\}\}/.test(cfg.instructions), 'instructions still contains an unresolved {{PLACEHOLDER}}')
  for (const name of Object.values(compiledNames)) assert(cfg.instructions.includes(name), 'instructions does not mention tool ' + name)

  const list = await api('GET', '/admin-api/api/business-agents', undefined, at)
  if (list.status !== 200) throw new Error('list agents failed: HTTP ' + list.status + ' ' + detailOf(list).slice(0, 400))
  const existing = listOf(list.json).find((a) => a && a.key === AGENT_KEY)
  out.agentBefore = existing ? { id: existing.id, status: existing.status, publishedVersion: existing.publishedVersion } : null

  let save
  if (existing) {
    const payload = { ...cfg }
    delete payload.key
    save = await api('PATCH', `/admin-api/api/business-agents/${existing.id}`, payload, at)
  } else {
    save = await api('POST', '/admin-api/api/business-agents', cfg, at)
  }
  log('save agent:', save.status, JSON.stringify(save.json).slice(0, 260))
  if (save.status >= 300) {
    const hint = save.status === 400 || save.status === 422
      ? `（当前部署的 admin-api 可能还不支持 pages[].actions / pages[].kind=component / flows custom 步骤 / uiBindings custom.*；${NEW_STACK_HINT}）`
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
    throw new Error(`agent publish failed: HTTP ${pub.status} ${detailOf(pub).slice(0, 1200)}（未降级；若提示 actions/kind=component/custom/flows 不支持，${NEW_STACK_HINT}）`)
  }

  const got = await api('GET', `/admin-api/api/business-agents/${encodeURIComponent(aid)}`, undefined, at)
  assert(got.status === 200, 'agent read-back failed: HTTP ' + got.status)
  const gd = unwrapAgent(got.json)
  const pages = gd.pages || []
  const form = pages.find((p) => p.id === PAGE_FORM_ID)
  const optionsPage = pages.find((p) => p.id === PAGE_OPTIONS_ID)
  const fields = (form && form.schema && form.schema.fields) || []
  out.agent = {
    id: aid,
    key: gd.key,
    name: gd.name,
    status: gd.status,
    publishedVersion: gd.publishedVersion,
    pluginIds: gd.pluginIds || [],
    toolAllowlist: gd.toolAllowlist || [],
    pages: pages.map((p) => ({
      id: p.id, kind: p.kind || '', title: p.title, display: p.display, ttlSeconds: p.ttlSeconds === undefined ? null : p.ttlSeconds,
      htmlChars: (p.html || '').length, hasSchema: Boolean(p.schema), schemaFields: ((p.schema && p.schema.fields) || []).map((f) => `${f.name}:${f.type}${f.required ? '*' : ''}`),
      actions: p.actions || [],
    })),
    flows: gd.flows || [],
    uiBindings: gd.uiBindings || [],
  }
  log('agent:', JSON.stringify({ ...out.agent, uiBindings: out.agent.uiBindings.map((b) => ({ tool: b.tool, when: b.when, uiType: b.ui && b.ui.type, componentId: b.ui && b.ui.componentId })) }).slice(0, 1200))

  pushCheck('agentActive', gd.status === 'active' && Number(gd.publishedVersion) >= 1, { status: gd.status, publishedVersion: gd.publishedVersion })
  pushCheck('agentNoPlugin', Array.isArray(gd.pluginIds) && gd.pluginIds.length === 0, gd.pluginIds)
  const expectedAllow = ['open_form', 'propose', 'options', 'confirm'].map((k) => compiledNames[k])
  pushCheck('toolAllowlistCompiled', JSON.stringify(gd.toolAllowlist || []) === JSON.stringify(expectedAllow), gd.toolAllowlist)

  const fieldSpec = [
    ['departureCity', 'text', true], ['destination', 'text', false], ['startDate', 'date', true],
    ['days', 'number', true], ['people', 'number', true], ['budget', 'number', false],
    ['interests', 'checkbox', false], ['notes', 'textarea', false],
  ]
  const formOk = Boolean(form) && form.kind === 'form' && form.display === 'inline' && !filesIn(fields)
    && fields.length === fieldSpec.length
    && fieldSpec.every(([name, type, required]) => fields.some((f) => f.name === name && f.type === type && Boolean(f.required) === required))
  const interestField = fields.find((f) => f.name === 'interests')
  const interestOptions = ((interestField && interestField.options) || []).map((o) => (o && typeof o === 'object' ? o.value : o))
  pushCheck('formPage', formOk && JSON.stringify(interestOptions) === JSON.stringify(INTERESTS),
    { kind: form && form.kind, display: form && form.display, fields: fields.map((f) => `${f.name}:${f.type}${f.required ? '*' : ''}`), interestOptions })

  const expectedActions = COMPONENT_ACTIONS.map((item) => ({ ...item, fields: { ...item.fields } }))
  pushCheck('optionsComponentPage', Boolean(optionsPage) && optionsPage.kind === 'component' && optionsPage.display === 'inline' && !optionsPage.schema
    && (optionsPage.html || '').length > 2000, { kind: optionsPage && optionsPage.kind, display: optionsPage && optionsPage.display, htmlChars: optionsPage && (optionsPage.html || '').length })
  // T-0101 F1：component 页 actions 元数据必须原样冻结在发布版本里（旧栈会读回丢失 → 这里失败是预期的）。
  pushCheck('componentActionsFrozen', Boolean(optionsPage) && JSON.stringify(optionsPage.actions || []) === JSON.stringify(expectedActions),
    optionsPage && optionsPage.actions, NEW_STACK_HINT)
  pushCheck('formHasNoActions', Boolean(form) && form.actions === undefined, form && form.actions)

  const steps = (gd.flows || [])[0] && gd.flows[0].steps
  pushCheck('flowSteps', (gd.flows || []).length === 1 && gd.flows[0].id === FLOW_ID && gd.flows[0].title === FLOW_TITLE
    && Array.isArray(steps) && steps.length === 4
    && steps[0].type === 'open_form' && steps[0].pageId === PAGE_FORM_ID && steps[0].title === STEP_TITLES.open_form
    && steps[1].type === 'job' && steps[1].title === STEP_TITLES.job
    && steps[2].type === 'custom' && steps[2].componentId === PAGE_OPTIONS_ID && steps[2].title === STEP_TITLES.custom
    && steps[3].type === 'artifact' && steps[3].title === STEP_TITLES.artifact, gd.flows)
  const bindings = gd.uiBindings || []
  const uiTypes = bindings.map((b) => b.ui && b.ui.type)
  const formBinding = bindings[0] && bindings[0].ui
  const jobBinding = bindings[1] && bindings[1].ui
  const optionsBinding = bindings[2] && bindings[2].ui
  const artifactBinding = bindings[3] && bindings[3].ui
  pushCheck('uiBindingsFrozen', bindings.length === 4 && JSON.stringify(bindings.map((b) => b.tool)) === JSON.stringify(expectedAllow)
    && uiTypes.join(',') === 'open_form,job,custom.tripOptions,artifact'
    && bindings.every((b) => b.when === '$.ok')
    && formBinding.pageId === PAGE_FORM_ID && formBinding.title === '$.title' && formBinding.data === '$.formData'
    && jobBinding.jobId === '$.ticketId' && jobBinding.pushToken === '$.callbackToken' && jobBinding.title === '$.jobTitle'
    && optionsBinding.componentId === PAGE_OPTIONS_ID && optionsBinding.title === '$.title'
    && optionsBinding.data && optionsBinding.data.ticketId === '$.ticketId' && optionsBinding.data.options === '$.options' && optionsBinding.data.version === '$.version'
    && artifactBinding.title === '$.title' && artifactBinding.data && artifactBinding.data.html === '$.html' && artifactBinding.data.summary === '$.summary'
    && artifactBinding.html === undefined && artifactBinding.summary === undefined,
    bindings.map((b) => ({ tool: b.tool, when: b.when, ui: b.ui && b.ui.type, componentId: b.ui && b.ui.componentId })))

  // public probes (user token)
  const probes = {}
  const pagesList = await api('GET', `/askai-api/api/interaction-pages?agentKey=${AGENT_KEY}`, undefined, ut)
  const listJson = pagesList.json || {}
  const listedPages = listJson.pages || (listJson.data && listJson.data.pages) || []
  probes.pagesList = { status: pagesList.status, pages: listedPages.map((p) => ({ ...p, html: p.html ? `<${p.html.length} chars>` : p.html })), flows: listJson.flows || (listJson.data && listJson.data.flows) || undefined }
  const pageOne = await api('GET', `/askai-api/api/interaction-pages/${PAGE_FORM_ID}?agentKey=${AGENT_KEY}`, undefined, ut)
  const optionsOne = await api('GET', `/askai-api/api/interaction-pages/${PAGE_OPTIONS_ID}?agentKey=${AGENT_KEY}`, undefined, ut)
  const redact = (v) => JSON.parse(JSON.stringify(v, (k, x) => (k === 'html' && typeof x === 'string' ? `<${x.length} chars>` : x)))
  probes.formPage = { status: pageOne.status, body: redact(pageOne.json) }
  probes.optionsPage = { status: optionsOne.status, body: redact(optionsOne.json) }
  const man = await api('GET', `/askai-api/api/ui/manifest?agentKey=${AGENT_KEY}`, undefined, ut)
  probes.manifest = { status: man.status, body: man.json }
  out.probes = probes
  log('probe pages:', probes.pagesList.status, 'form:', probes.formPage.status, 'options:', probes.optionsPage.status, 'manifest:', probes.manifest.status,
    'types:', JSON.stringify((man.json && man.json.protocol && man.json.protocol.types) || null))
  pushCheck('publicInteractionPages', pagesList.status === 200 && pageOne.status === 200 && optionsOne.status === 200, { list: pagesList.status, form: pageOne.status, options: optionsOne.status })
  pushCheck('publicManifest', man.status === 200, man.status)
  const pubPage = (optionsOne.json && optionsOne.json.page) || {}
  const listedOptions = listedPages.find((p) => p && p.id === PAGE_OPTIONS_ID) || {}
  pushCheck('publicPageActions', JSON.stringify(pubPage.actions || []) === JSON.stringify(expectedActions)
    && JSON.stringify(listedOptions.actions || []) === JSON.stringify(expectedActions),
    { single: pubPage.actions || null, listed: listedOptions.actions || null }, NEW_STACK_HINT)
  return { compiledNames, bindings }
}

function filesIn(fields) { return fields.some((f) => f.type === 'file') }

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

function selfContained(html) {
  return typeof html === 'string' && html.length > 1000
    && !/<script\b/i.test(html)
    && !/(?:src|href)\s*=\s*["']?(?:https?:)?\/\//i.test(html)
    && !/https?:\/\//i.test(html)
    && !/@import\b/i.test(html)
    && !/<link\b/i.test(html)
}

async function businessSmoke(bindings) {
  const smoke = {}
  const BRIEF = '6 个人从上海出发去杭州玩 4 天，人均预算 3000，想泡温泉和吃美食，2027-01-09 出发，希望节奏轻松一点'

  // 4.1 open_form（预填）
  const prep = await mockJson('POST', '/api/trip/open-form', { requirement: BRIEF })
  const pj = prep.json
  const fd = pj.formData || {}
  pushCheck('mockOpenForm', prep.status === 200 && pj.ok === true && pj.title === '确认出行需求' && pj.pageId === PAGE_FORM_ID
    && fd.departureCity === '上海' && fd.destination === '杭州' && fd.startDate === '2027-01-09' && fd.days === 4 && fd.people === 6 && fd.budget === 3000
    && Array.isArray(fd.interests) && fd.interests.includes('温泉康养') && fd.interests.includes('美食体验') && !containsMovoUi(pj),
    { title: pj.title, formData: fd, used: pj.source && pj.source.used })
  smoke.openForm = { title: pj.title, formData: fd, used: pj.source && pj.source.used }

  // 4.2 propose（mock-only header: skip real job pushes → 立即 finalize）
  const prop = await mockJson('POST', '/api/trip/propose', { form: fd }, { 'x-mock-no-push': '1' })
  const gj = prop.json
  pushCheck('mockPropose', prop.status === 200 && gj.ok === true && /^trip-\d{8}-[A-F0-9]{8}$/.test(gj.ticketId || '') && /^cbt_[a-f0-9]{32}$/.test(gj.callbackToken || '')
    && gj.jobTitle === JOB_TITLE && gj.version === 1 && gj.percent === 0 && !containsMovoUi(gj),
    { ticketId: gj.ticketId, jobTitle: gj.jobTitle, version: gj.version })
  smoke.propose = { ticketId: gj.ticketId, jobTitle: gj.jobTitle, version: gj.version, estimatedSeconds: gj.estimatedSeconds }
  const ticketId = gj.ticketId

  // 4.3 options（初版；no-push 已 finalize，直接取到）
  const opt = await mockJson('POST', '/api/trip/options', { ticketId, waitSeconds: 5 })
  const oj = opt.json
  const opts1 = oj.options || []
  pushCheck('mockOptions', opt.status === 200 && oj.ok === true && oj.ticketId === ticketId && oj.title === OPTIONS_TITLE && oj.version === 1 && oj.feedback === ''
    && opts1.length === 3 && opts1.map((o) => o.id).join(',') === 'A,B,C' && opts1.every((o) => o.name && o.pricePerPerson > 0 && o.days === 4
      && Array.isArray(o.highlights) && o.highlights.length >= 3 && Array.isArray(o.itinerary) && o.itinerary.length === 4
      && Array.isArray(o.included) && Array.isArray(o.excluded)) && !containsMovoUi(oj),
    { title: oj.title, version: oj.version, options: opts1.map((o) => ({ id: o.id, name: o.name, price: o.pricePerPerson })) })
  smoke.options = { title: oj.title, version: 1, options: opts1.map((o) => ({ id: o.id, name: o.name, pricePerPerson: o.pricePerPerson })) }

  // 4.4 confirm（选 B）
  const chosen = opts1[1]
  const conf = await mockJson('POST', '/api/trip/confirm', { ticketId, optionId: 'B' })
  const cj = conf.json
  pushCheck('mockConfirm', conf.status === 200 && cj.ok === true && cj.title === `出团确认书 · ${chosen.name}` && typeof cj.summary === 'string' && cj.summary.includes('6 人')
    && cj.summary.includes(`人均 ¥${Number(chosen.pricePerPerson).toLocaleString('en-US')}`) && cj.total === chosen.pricePerPerson * 6 && cj.people === 6 && cj.optionId === 'B'
    && selfContained(cj.html) && cj.html.includes(chosen.name) && cj.html.includes('出团确认书') && cj.html.includes('本确认书为意向确认，信息以签约时为准')
    && cj.html.includes('费用包含') && cj.html.includes('费用不含') && cj.html.includes('出行提示') && cj.html.includes('注意事项') && cj.html.includes('预估总价')
    && cj.html.includes('D4') && !containsMovoUi(cj),
    { title: cj.title, total: cj.total, summary: cj.summary, htmlChars: (cj.html || '').length })
  smoke.confirm = { title: cj.title, total: cj.total, pricePerPerson: cj.pricePerPerson, people: cj.people, htmlChars: cj.html.length }
  const html1 = cj.html

  // 4.5 feedback 改版（温泉 + 预算 1200）：新 ticket → options 真的变
  const FB = '第三天改成温泉，人均预算降到 1200'
  const prop2 = await mockJson('POST', '/api/trip/propose', { form: fd, feedback: FB, previousTicketId: ticketId }, { 'x-mock-no-push': '1' })
  pushCheck('mockRepropose', prop2.json.ok === true && prop2.json.ticketId !== ticketId && prop2.json.version === 2 && prop2.json.jobTitle === JOB_TITLE && !containsMovoUi(prop2.json),
    { ticketId: prop2.json.ticketId, version: prop2.json.version })
  const ticketId2 = prop2.json.ticketId
  const opt2 = await mockJson('POST', '/api/trip/options', { ticketId: ticketId2, waitSeconds: 5 })
  const oj2 = opt2.json
  const opts2 = oj2.options || []
  pushCheck('mockReviseOptions', opt2.status === 200 && oj2.ok === true && oj2.version === 2 && oj2.feedback === FB && opts2.length === 3
    && opts2.every((o) => o.name !== (opts1.find((x) => x.id === o.id) || {}).name && o.pricePerPerson <= 1200
      && o.highlights.includes('第 3 天温泉体验') && o.highlights.includes('人均预算控制在 ¥1,200 以内')
      && (o.itinerary[2].title || '').includes('温泉'))
    && opts2.map((o) => o.name).join('|').includes('轻预算版') && !containsMovoUi(oj2),
    { version: oj2.version, options: opts2.map((o) => ({ id: o.id, name: o.name, price: o.pricePerPerson, day3: o.itinerary && o.itinerary[2] && o.itinerary[2].title })) })
  smoke.revise = { version: oj2.version, feedback: FB, options: opts2.map((o) => ({ id: o.id, name: o.name, pricePerPerson: o.pricePerPerson })) }

  const conf2 = await mockJson('POST', '/api/trip/confirm', { ticketId: ticketId2, optionId: 'A' })
  pushCheck('mockConfirmRevised', conf2.status === 200 && conf2.json.ok === true && conf2.json.html !== html1 && conf2.json.html.includes(opts2[0].name)
    && conf2.json.html.includes(FB === '' ? '' : '本确认书为意向确认，信息以签约时为准') && !containsMovoUi(conf2.json),
    { title: conf2.json.title, htmlChars: (conf2.json.html || '').length })

  // 4.6 边界：未知 ticket / 非法 option / 缺必填
  const nfTicket = await mockJson('POST', '/api/trip/confirm', { ticketId: 'trip-20260101-DEADBEEF', optionId: 'A' })
  pushCheck('mockConfirmUnknownTicket', nfTicket.status === 400 && nfTicket.json.ok === false && typeof nfTicket.json.error === 'string' && !containsMovoUi(nfTicket.json), nfTicket.json)
  const nfOption = await mockJson('POST', '/api/trip/confirm', { ticketId, optionId: 'Z' })
  pushCheck('mockConfirmUnknownOption', nfOption.status === 400 && nfOption.json.ok === false && typeof nfOption.json.error === 'string' && !containsMovoUi(nfOption.json), nfOption.json)
  const nfOptions = await mockJson('POST', '/api/trip/options', { ticketId: 'trip-20260101-DEADBEEF', waitSeconds: 0 })
  pushCheck('mockOptionsUnknownTicket', nfOptions.status === 200 && nfOptions.json.ok === false && nfOptions.json.code === 'not_found' && !containsMovoUi(nfOptions.json), nfOptions.json)
  const badPropose = await mockJson('POST', '/api/trip/propose', {})
  pushCheck('mockInvalidPropose', badPropose.json.ok === false && badPropose.json.code === 'invalid_request' && Array.isArray(badPropose.json.fields), badPropose.json)

  // 4.7 冻结的 uiBindings 离线求值（与运行时同语义）
  const c = out.compiledNames
  const oForm = evaluateBindings(bindings, c.open_form, pj)
  const oJob = evaluateBindings(bindings, c.propose, gj)
  const oOptions = evaluateBindings(bindings, c.options, oj)
  const oConfirm = evaluateBindings(bindings, c.confirm, cj)
  const oFail = evaluateBindings(bindings, c.options, { ok: false, pending: true, message: '方案生成中，请稍候' })
  pushCheck('bindingOpenForm', oForm.directive && oForm.directive.type === 'open_form' && oForm.directive.pageId === PAGE_FORM_ID
    && oForm.directive.title === '确认出行需求' && oForm.directive.data === pj.formData,
    { type: oForm.directive && oForm.directive.type, title: oForm.directive && oForm.directive.title })
  pushCheck('bindingJob', oJob.directive && oJob.directive.type === 'job' && oJob.directive.jobId === gj.ticketId
    && oJob.directive.pushToken === gj.callbackToken && oJob.directive.title === JOB_TITLE, { ...oJob.directive, pushToken: '<redacted>' })
  pushCheck('bindingCustomOptions', oOptions.directive && oOptions.directive.type === 'custom.tripOptions' && oOptions.directive.componentId === PAGE_OPTIONS_ID
    && oOptions.directive.title === OPTIONS_TITLE && oOptions.directive.data.ticketId === ticketId && oOptions.directive.data.options.length === 3
    && oOptions.directive.data.version === 1 && oOptions.directive.data.subtitle === oj.subtitle
    && JSON.stringify(oOptions.directive.data.options) === JSON.stringify(opts1),
    { type: oOptions.directive && oOptions.directive.type, dataKeys: Object.keys((oOptions.directive && oOptions.directive.data) || {}) })
  pushCheck('bindingArtifact', oConfirm.directive && oConfirm.directive.type === 'artifact' && oConfirm.directive.title === cj.title
    && oConfirm.directive.data && oConfirm.directive.data.html === cj.html && oConfirm.directive.data.summary === cj.summary
    && oConfirm.directive.html === undefined, { type: oConfirm.directive && oConfirm.directive.type, title: oConfirm.directive && oConfirm.directive.title })
  pushCheck('bindingWhenFalse', Boolean(oFail.skipped) && !oFail.directive, oFail)
  smoke.bindings = {
    open_form: { type: 'open_form', pageId: PAGE_FORM_ID, title: oForm.directive.title },
    job: { ...oJob.directive, pushToken: '<redacted>' },
    custom: { type: 'custom.tripOptions', componentId: PAGE_OPTIONS_ID, title: oOptions.directive.title, dataKeys: Object.keys(oOptions.directive.data) },
    artifact: { type: 'artifact', title: oConfirm.directive.title, dataKeys: Object.keys(oConfirm.directive.data) },
    whenFalse: oFail.skipped,
  }
  out.businessSmoke = smoke
  pushCheck('businessSmoke', true, `ticket=${ticketId}; options v1 ${opts1.length} 套; confirm ${cj.title}; revise v2 → ${opts2.map((o) => o.pricePerPerson).join('/')}`)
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
  log(`SETUP OK (no degradation) agent=${AGENT_KEY} (${AGENT_NAME}) tools=${out.tools.length} checks=${Object.keys(out.checks).length}`)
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
