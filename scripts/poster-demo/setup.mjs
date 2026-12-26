// T-0099 海报业务（poster-agent）· 一键配置（只用现有 admin/user API；不改平台代码、不装 DSH 插件）
//
// 做什么：
//   1) 检查宿主机 mock 业务服务健康（默认 http://127.0.0.1:17893/health）；
//   2) 经 admin-api /api/tools 创建/更新 3 个 external HTTP 工具（poster_prepare / poster_generate / poster_edit），
//      指向 mock 业务服务（runtime host 容器经 http://host.docker.internal:17893 访问）；
//   3) 按工具 id 计算编译后的模型侧工具名 askai_http_<name>_<sha256 前 10 位>，写入 toolAllowlist 与 uiBindings[].tool；
//   4) 创建/更新并发布业务 Agent `poster-agent`：pages（poster-form kind=form drawer + poster-result kind=component inline）、
//      flows（open_form → job → custom，步骤带 title）、uiBindings（open_form / job / custom.posterResult）、instructions；
//   5) 读回校验发布结果 + 公共 interaction-pages / ui manifest 探测；
//   6) 直接对 mock 做业务冒烟（prepare→generate→status→edit 取结果→edit 修改版→generate 第 2 张），断言响应无 __movo_ui；
//   7) 结果打印并写入 scripts/poster-demo/dist/setup.json。
//
// 运行（先启动 mock：node scripts/poster-demo/mock-service.mjs）：
//   & 'D:\develop\dsh\resources\runtime\primary-runtime\dependencies\node\bin\node.exe' `
//     D:\movo-poc\movo\scripts\poster-demo\setup.mjs
//
// 环境变量：
//   MOVO_BASE_URL              默认 http://localhost:3000
//   MOVO_TOKENS                默认 D:/movo-poc/poc/tokens.json（需含 adminToken、userToken）
//   MOVO_MOCK_PUBLIC_URL       工具配置里 mock 的地址（runtime host 视角），默认 http://host.docker.internal:17893
//   MOVO_MOCK_HOST_URL         本脚本直连 mock 的地址（宿主机视角），默认 http://127.0.0.1:17893
//   MOVO_POSTER_SETUP_OUT      结果输出路径，默认 scripts/poster-demo/dist/setup.json
//
// 不降级：如果运行中的 admin-api / chat-api 还不支持 pages[].kind=component、flows[].steps[].type=custom 或
// uiBindings 的 custom.* 指令，发布会被拒绝，本脚本直接失败（ok:false）并写清原因，绝不回退成旧配置。
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import {
  AGENT_KEY, PAGE_FORM_ID, PAGE_RESULT_ID, FLOW_ID, FLOW_TITLE, STEP_TITLES, JOB_TITLE, RESULT_TITLE, TOOL_NAMES,
  compiledToolName, toolDefinitions, buildPosterAgentConfig, evaluateBindings, containsMovoUi,
} from './agent-config.mjs'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const BASE = (process.env.MOVO_BASE_URL || 'http://localhost:3000').replace(/\/+$/, '')
const TOKENS_PATH = process.env.MOVO_TOKENS || 'D:/movo-poc/poc/tokens.json'
const OUT_PATH = process.env.MOVO_POSTER_SETUP_OUT || path.join(HERE, 'dist', 'setup.json')
const MOCK_PUBLIC_URL = (process.env.MOVO_MOCK_PUBLIC_URL || 'http://host.docker.internal:17893').replace(/\/+$/, '')
const MOCK_HOST_URL = (process.env.MOVO_MOCK_HOST_URL || 'http://127.0.0.1:17893').replace(/\/+$/, '')

const out = {
  startedAt: new Date().toISOString(),
  task: 'T-0099 poster-agent (t13)',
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
function pushCheck(name, ok, detail) {
  out.checks[name] = { ok: Boolean(ok), detail: detail === undefined ? '' : detail }
  if (!ok) throw new Error(`check failed: ${name}${detail ? ' — ' + JSON.stringify(detail).slice(0, 700) : ''}`)
}

// ---------------------------------------------------------------------------
// 1. mock health
// ---------------------------------------------------------------------------
async function checkMockHealth() {
  let res
  try {
    res = await fetch(`${MOCK_HOST_URL}/health`, { headers: { Accept: 'application/json' } })
  } catch (err) {
    throw new Error(`mock 业务服务不可达（${MOCK_HOST_URL}/health）：${String((err && err.message) || err)}。请先启动：node scripts/poster-demo/mock-service.mjs`)
  }
  const body = await res.json().catch(() => ({}))
  pushCheck('mockHealth', res.status === 200 && body.ok === true && body.service === 'poster-demo-mock', body)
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
  const formHtml = fs.readFileSync(path.join(HERE, 'poster-form.html'), 'utf8')
  const resultHtml = fs.readFileSync(path.join(HERE, 'poster-result.html'), 'utf8')
  const instructionsTemplate = fs.readFileSync(path.join(HERE, 'instructions.md'), 'utf8')
  const compiledNames = out.compiledNames
  for (const key of ['prepare', 'generate', 'edit']) assert(compiledNames[key], 'missing compiled name for ' + key)
  const cfg = buildPosterAgentConfig({ compiledNames, formHtml, resultHtml, instructionsTemplate })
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
      ? '（当前部署的 admin-api 可能还不支持 pages[].kind=component / flows custom 步骤 / uiBindings custom.*；需先部署 t11 后端，不得降级配置）'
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
    throw new Error(`agent publish failed: HTTP ${pub.status} ${detailOf(pub).slice(0, 1200)}（未降级；若提示 kind/component/custom/flows 不支持，请等 t11 后端部署后再运行）`)
  }

  const got = await api('GET', `/admin-api/api/business-agents/${encodeURIComponent(aid)}`, undefined, at)
  assert(got.status === 200, 'agent read-back failed: HTTP ' + got.status)
  const gd = unwrapAgent(got.json)
  const pages = gd.pages || []
  const form = pages.find((p) => p.id === PAGE_FORM_ID)
  const result = pages.find((p) => p.id === PAGE_RESULT_ID)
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
    })),
    flows: gd.flows || [],
    uiBindings: gd.uiBindings || [],
  }
  log('agent:', JSON.stringify({ ...out.agent, uiBindings: out.agent.uiBindings.map((b) => ({ tool: b.tool, when: b.when, uiType: b.ui && b.ui.type, componentId: b.ui && b.ui.componentId })) }).slice(0, 1200))

  pushCheck('agentActive', gd.status === 'active' && Number(gd.publishedVersion) >= 1, { status: gd.status, publishedVersion: gd.publishedVersion })
  pushCheck('agentNoPlugin', Array.isArray(gd.pluginIds) && gd.pluginIds.length === 0, gd.pluginIds)
  const expectedAllow = ['prepare', 'generate', 'edit'].map((k) => compiledNames[k])
  pushCheck('toolAllowlistCompiled', JSON.stringify(gd.toolAllowlist || []) === JSON.stringify(expectedAllow), gd.toolAllowlist)
  pushCheck('formPage', Boolean(form) && form.kind === 'form' && form.display === 'drawer' && !fields.some((f) => f.type === 'file')
    && fields.some((f) => f.name === 'eventName' && f.type === 'text' && f.required) && fields.some((f) => f.name === 'templateId' && f.type === 'select' && f.required), { kind: form && form.kind, display: form && form.display, fields: fields.map((f) => `${f.name}:${f.type}`) })
  pushCheck('resultComponentPage', Boolean(result) && result.kind === 'component' && result.display === 'inline' && !result.schema && (result.html || '').length > 2000, { kind: result && result.kind, display: result && result.display, htmlChars: result && (result.html || '').length })
  const steps = (gd.flows || [])[0] && gd.flows[0].steps
  pushCheck('flowSteps', (gd.flows || []).length === 1 && gd.flows[0].id === FLOW_ID && gd.flows[0].title === FLOW_TITLE
    && Array.isArray(steps) && steps.length === 3
    && steps[0].type === 'open_form' && steps[0].pageId === PAGE_FORM_ID && steps[0].title === STEP_TITLES.open_form
    && steps[1].type === 'job' && steps[1].title === STEP_TITLES.job
    && steps[2].type === 'custom' && steps[2].componentId === PAGE_RESULT_ID && steps[2].title === STEP_TITLES.custom, gd.flows)
  const bindings = gd.uiBindings || []
  pushCheck('uiBindingsFrozen', bindings.length === 3 && JSON.stringify(bindings.map((b) => b.tool)) === JSON.stringify(expectedAllow)
    && bindings.map((b) => b.ui && b.ui.type).join(',') === 'open_form,job,custom.posterResult'
    && bindings[2].ui.componentId === PAGE_RESULT_ID && bindings.every((b) => b.when === '$.ok'), bindings.map((b) => ({ tool: b.tool, ui: b.ui && b.ui.type, componentId: b.ui && b.ui.componentId })))

  // public probes (user token)
  const probes = {}
  const pagesList = await api('GET', `/askai-api/api/interaction-pages?agentKey=${AGENT_KEY}`, undefined, ut)
  const listJson = pagesList.json || {}
  const listedPages = listJson.pages || (listJson.data && listJson.data.pages) || []
  probes.pagesList = { status: pagesList.status, pages: listedPages.map((p) => ({ ...p, html: p.html ? `<${p.html.length} chars>` : p.html })), flows: listJson.flows || (listJson.data && listJson.data.flows) || undefined }
  const pageOne = await api('GET', `/askai-api/api/interaction-pages/${PAGE_FORM_ID}?agentKey=${AGENT_KEY}`, undefined, ut)
  const resultOne = await api('GET', `/askai-api/api/interaction-pages/${PAGE_RESULT_ID}?agentKey=${AGENT_KEY}`, undefined, ut)
  const redact = (v) => JSON.parse(JSON.stringify(v, (k, x) => (k === 'html' && typeof x === 'string' ? `<${x.length} chars>` : x)))
  probes.formPage = { status: pageOne.status, body: redact(pageOne.json) }
  probes.resultPage = { status: resultOne.status, body: redact(resultOne.json) }
  const man = await api('GET', `/askai-api/api/ui/manifest?agentKey=${AGENT_KEY}`, undefined, ut)
  probes.manifest = { status: man.status, body: man.json }
  out.probes = probes
  log('probe pages:', probes.pagesList.status, 'form:', probes.formPage.status, 'result:', probes.resultPage.status, 'manifest:', probes.manifest.status,
    'types:', JSON.stringify((man.json && man.json.protocol && man.json.protocol.types) || null))
  pushCheck('publicInteractionPages', pagesList.status === 200 && pageOne.status === 200 && resultOne.status === 200, { list: pagesList.status, form: pageOne.status, result: resultOne.status })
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
  const BRIEF = [
    '活动名称：星河笔记·秋季新品发布会',
    '活动时间：2026-10-18 14:00',
    '活动地点：上海·西岸艺术中心 B1 厅',
    '海报尺寸：1080×1440 px（3:4 竖版）',
    '风格基调：科技蓝 × 暖橙点缀',
    '活动亮点：',
    '- AI 笔记 2.0 首发',
    '- 300 位创作者到场',
    '- 限时早鸟票',
  ].join('\n')
  // 4.1 prepare
  const prep = await mockJson('POST', '/api/poster/prepare', { brief: BRIEF, fileName: '发布会方案.docx' })
  const pj = prep.json
  pushCheck('mockPrepare', prep.status === 200 && pj.ok === true && pj.title === '确认海报信息' && pj.formData && pj.formData.parsed
    && pj.formData.parsed.eventName === '星河笔记·秋季新品发布会' && pj.formData.parsed.date === '2026-10-18 14:00'
    && pj.formData.parsed.venue === '上海·西岸艺术中心 B1 厅' && Array.isArray(pj.formData.parsed.highlights) && pj.formData.parsed.highlights.length === 3
    && Array.isArray(pj.formData.templates) && pj.formData.templates.length === 3 && pj.formData.templates.some((t) => t.recommended)
    && !containsMovoUi(pj), { parsed: pj.parsed, used: pj.source && pj.source.used })
  smoke.prepare = { parsed: pj.formData.parsed, templates: pj.formData.templates.map((t) => t.id), used: pj.source && pj.source.used, missing: pj.missing }

  // 4.2 generate (mock-only header: skip real job pushes)
  const genBody = { eventName: pj.formData.parsed.eventName, templateId: pj.formData.parsed.templateId || 'tpl-aurora', date: pj.formData.parsed.date, venue: pj.formData.parsed.venue, size: pj.formData.parsed.size, tone: pj.formData.parsed.tone, highlights: pj.formData.parsed.highlights, variant: 1 }
  const gen = await mockJson('POST', '/api/poster/generate', genBody, { 'x-mock-no-push': '1' })
  const gj = gen.json
  pushCheck('mockGenerate', gen.status === 200 && gj.ok === true && /^pst-\d{8}-[A-F0-9]{8}$/.test(gj.ticketId || '') && /^cbt_[a-f0-9]{32}$/.test(gj.callbackToken || '')
    && gj.jobTitle === JOB_TITLE && gj.percent === 0 && gj.templateId === genBody.templateId && !containsMovoUi(gj), { ticketId: gj.ticketId, templateId: gj.templateId, jobTitle: gj.jobTitle })
  smoke.generate = { ticketId: gj.ticketId, jobTitle: gj.jobTitle, templateId: gj.templateId, variant: gj.variant, estimatedSeconds: gj.estimatedSeconds }
  const ticketId = gj.ticketId

  // 4.3 status
  const status = await mockJson('GET', `/api/poster/status/${encodeURIComponent(ticketId)}?waitSeconds=5`)
  pushCheck('mockStatus', status.status === 200 && status.json.ok === true && status.json.ready === true && status.json.percent === 100 && status.json.status === 'done'
    && !('callbackToken' in status.json) && !containsMovoUi(status.json), status.json)
  smoke.status = status.json

  // 4.4 edit: fetch result (no instruction)
  const res1 = await mockJson('POST', '/api/poster/edit', { ticketId, waitSeconds: 5 })
  const r1 = res1.json
  const dataUrlRe = /^data:image\/svg\+xml;base64,[A-Za-z0-9+/=]+$/
  pushCheck('mockResult', res1.status === 200 && r1.ok === true && r1.mode === 'result' && r1.title === RESULT_TITLE && r1.version === 1 && r1.variant === 1
    && dataUrlRe.test(r1.imageUrl || '') && r1.imageUrl.length > 2000 && r1.fileName && r1.templateName && typeof r1.summary === 'string'
    && r1.fields && r1.fields.eventName === genBody.eventName && typeof r1.instruction === 'string' && !containsMovoUi(r1)
    && Buffer.from(r1.imageUrl.split(',')[1], 'base64').toString('utf8').includes('星河笔记'), { version: r1.version, templateName: r1.templateName, imageChars: (r1.imageUrl || '').length, fileName: r1.fileName })
  smoke.result = { version: r1.version, variant: r1.variant, templateId: r1.templateId, templateName: r1.templateName, fileName: r1.downloadName, imageChars: r1.imageUrl.length, summary: r1.summary }
  const image1 = r1.imageUrl
  // 平台 custom 指令 data 上限 256K 字符：绑定后的 data（含 imageUrl）必须放得下
  const previewData = evaluateBindings(bindings, out.compiledNames.edit, r1).directive.data
  pushCheck('componentDataFits', JSON.stringify(previewData).length < 250000, JSON.stringify(previewData).length)

  // 4.5 edit: modify (instruction: rename title + switch template)
  const mod = await mockJson('POST', '/api/poster/edit', { ticketId, instruction: '把标题改成「星空之夜发布会」，换成白纸编辑模板，亮点改为 AI 笔记 2.0 首发、限时早鸟票', waitSeconds: 5 })
  const r2 = mod.json
  pushCheck('mockModify', mod.status === 200 && r2.ok === true && r2.mode === 'modified' && r2.version === 2 && r2.ticketId === ticketId
    && r2.templateId === 'tpl-editorial' && r2.fields.eventName === '星空之夜发布会' && Array.isArray(r2.fields.highlights) && r2.fields.highlights.length === 2
    && r2.imageUrl !== image1 && dataUrlRe.test(r2.imageUrl || '') && r2.instruction.includes('星空之夜发布会') && !containsMovoUi(r2),
    { version: r2.version, templateId: r2.templateId, eventName: r2.fields && r2.fields.eventName, highlights: r2.fields && r2.fields.highlights })
  smoke.modify = { version: r2.version, templateId: r2.templateId, eventName: r2.fields.eventName, highlights: r2.fields.highlights, summary: r2.summary }
  const image2 = r2.imageUrl

  // 4.6 "再来一张": generate again with variant 2 → new ticket → result differs
  const gen2 = await mockJson('POST', '/api/poster/generate', { ...genBody, variant: 2 }, { 'x-mock-no-push': '1' })
  pushCheck('mockRegenerate', gen2.json.ok === true && gen2.json.ticketId !== ticketId && gen2.json.variant === 2, { ticketId: gen2.json.ticketId, variant: gen2.json.variant })
  const res3 = await mockJson('POST', '/api/poster/edit', { ticketId: gen2.json.ticketId, waitSeconds: 5 })
  pushCheck('mockRegeneratedResultDiffers', res3.json.ok === true && res3.json.variant === 2 && res3.json.version === 1 && res3.json.imageUrl !== image1 && res3.json.imageUrl !== image2, { variant: res3.json.variant })
  smoke.regenerate = { ticketId: gen2.json.ticketId, variant: res3.json.variant, imageChars: res3.json.imageUrl.length }

  // 4.7 not found on unknown ticket
  const nf = await mockJson('POST', '/api/poster/edit', { ticketId: 'pst-20261226-00000000', waitSeconds: 0 })
  pushCheck('mockNotFound', nf.json.ok === false && nf.json.code === 'not_found' && !containsMovoUi(nf.json), nf.json)

  // 4.8 evaluate frozen uiBindings against real business JSON
  const c = out.compiledNames
  const oForm = evaluateBindings(bindings, c.prepare, pj)
  const oJob = evaluateBindings(bindings, c.generate, gj)
  const oRes = evaluateBindings(bindings, c.edit, r1)
  const oMod = evaluateBindings(bindings, c.edit, r2)
  const oFail = evaluateBindings(bindings, c.generate, { ok: false, code: 'invalid_request', message: '缺少活动名称' })
  pushCheck('bindingOpenForm', oForm.directive && oForm.directive.type === 'open_form' && oForm.directive.pageId === PAGE_FORM_ID && oForm.directive.title === '确认海报信息'
    && oForm.directive.data === pj.formData, { type: oForm.directive && oForm.directive.type, dataKeys: oForm.directive && oForm.directive.data && Object.keys(oForm.directive.data) })
  pushCheck('bindingJob', oJob.directive && oJob.directive.type === 'job' && oJob.directive.jobId === gj.ticketId && oJob.directive.pushToken === gj.callbackToken && oJob.directive.title === JOB_TITLE, { ...oJob.directive, pushToken: '<redacted>' })
  pushCheck('bindingComponent', oRes.directive && oRes.directive.type === 'custom.posterResult' && oRes.directive.componentId === PAGE_RESULT_ID
    && oRes.directive.title === RESULT_TITLE && oRes.directive.data.imageUrl === image1 && oRes.directive.data.version === 1 && oRes.directive.data.ticketId === ticketId
    && oRes.directive.data.fileName === r1.downloadName && oRes.directive.data.eventName === genBody.eventName,
    { type: oRes.directive && oRes.directive.type, componentId: oRes.directive && oRes.directive.componentId, dataKeys: Object.keys((oRes.directive && oRes.directive.data) || {}) })
  pushCheck('bindingComponentModified', oMod.directive && oMod.directive.data.version === 2 && oMod.directive.data.templateId === 'tpl-editorial' && oMod.directive.data.imageUrl === image2 && oMod.directive.data.instruction.includes('白纸编辑'), { version: oMod.directive && oMod.directive.data.version })
  pushCheck('bindingWhenFalse', Boolean(oFail.skipped) && !oFail.directive, oFail)
  smoke.bindings = {
    open_form: { type: 'open_form', pageId: PAGE_FORM_ID, title: oForm.directive.title, dataKeys: Object.keys(oForm.directive.data) },
    job: { ...oJob.directive, pushToken: '<redacted>' },
    component: { type: 'custom.posterResult', componentId: PAGE_RESULT_ID, title: RESULT_TITLE, dataKeys: Object.keys(oRes.directive.data), imageChars: oRes.directive.data.imageUrl.length },
    componentModified: { version: oMod.directive.data.version, templateId: oMod.directive.data.templateId },
    whenFalse: oFail.skipped,
  }
  out.businessSmoke = smoke
  pushCheck('businessSmoke', true, `ticket=${ticketId}; result v${r1.version} ${r1.imageUrl.length} chars; modify v${r2.version} ${r2.templateId}; regenerate variant ${res3.json.variant}`)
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
