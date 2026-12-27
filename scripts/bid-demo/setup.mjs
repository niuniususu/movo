// T-0103 工单 #13 · 标书编制助手（bid-desk）· 一键配置
// 只用现有 admin/user API：不改平台代码、不装 DSH 插件、不降级配置。
//
// 做什么：
//   1) gateway/admin-api health probe（/admin-api/health 与 /askai-api/health；失败时有限重试等待，不重启任何容器）；
//   2) 检查宿主机 mock 业务服务健康（默认 http://127.0.0.1:17895/health）；
//   3) 经 admin-api /api/tools 创建/更新 4 个 external HTTP 工具
//      （bid_open_form / bid_propose / bid_review / bid_assemble），指向 mock 业务服务
//      （runtime host 容器经 http://host.docker.internal:17895 访问）；
//   4) 按工具 id 计算编译后的模型侧工具名 askai_http_<name>_<sha256 前 10 位>，
//      写入 toolAllowlist 与 uiBindings[].tool；
//   5) 创建/更新并发布业务 Agent `bid-desk`：pages（bid-form kind=form inline、
//      bid-review kind=component inline + actions 元数据）、flows（open_form → job → custom → artifact）、
//      uiBindings（open_form / job / custom.bidReview / artifact）、instructions；
//   6) 读回校验发布结果（含 actions 元数据）+ 公共 interaction-pages（page.actions）/ ui manifest 探测；
//   7) 直接对 mock 做业务冒烟（open_form → propose → review → assemble → feedback 改版 → 边界），
//      断言响应无 __movo_ui，并用冻结的 uiBindings 离线求值四种指令；
//   8) 结果打印并写入 scripts/bid-demo/dist/setup.json（不含 token）。
//
// 运行（先启动 mock：node scripts/bid-demo/mock-service.mjs）：
//   & 'D:\develop\dsh\resources\runtime\primary-runtime\dependencies\node\bin\node.exe' `
//     D:\movo-poc\movo\scripts\bid-demo\setup.mjs
//
// 环境变量：
//   MOVO_BASE_URL              默认 http://localhost:3000
//   MOVO_TOKENS                默认 D:/movo-poc/poc/tokens.json（需含 adminToken、userToken）
//   MOVO_MOCK_PUBLIC_URL       工具配置里 mock 的地址（runtime host 视角），默认 http://host.docker.internal:17895
//   MOVO_MOCK_HOST_URL         本脚本直连 mock 的地址（宿主机视角），默认 http://127.0.0.1:17895
//   MOVO_BID_SETUP_OUT         结果输出路径，默认 scripts/bid-demo/dist/setup.json
//   MOVO_HEALTH_ATTEMPTS       gateway health probe 最多次数，默认 8
//   MOVO_HEALTH_RETRY_MS       两次 probe 之间等待，默认 1500
//
// 不降级：如果运行中的 admin-api / chat-api 还不支持 pages[].actions 元数据（T-0101 F1）、
// pages[].kind=component、flows[].steps[].type=custom（必须带 componentId）或 uiBindings 的 custom.* 指令，
// 发布会被拒绝（或读回丢失 actions），本脚本直接失败（ok:false）并写清原因，绝不回退成旧配置。
// gateway 5xx/502：probe 会有限重试；仍失败则抛出明确错误（不重启容器），请 lead 确认运行栈后重跑。
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import {
  AGENT_KEY, AGENT_NAME, PAGE_FORM_ID, PAGE_REVIEW_ID, FLOW_ID, FLOW_TITLE, STEP_TITLES, JOB_TITLE, REVIEW_TITLE, FORM_TITLE,
  TOOL_NAMES, BID_TYPES, BIDDERS, COMPONENT_ACTIONS, compiledToolName, toolDefinitions, buildBidAgentConfig,
  evaluateBindings, containsMovoUi,
} from './agent-config.mjs'
import { ensureSopSkill } from './sop-skill.mjs'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const BASE = (process.env.MOVO_BASE_URL || 'http://localhost:3000').replace(/\/+$/, '')
const TOKENS_PATH = process.env.MOVO_TOKENS || 'D:/movo-poc/poc/tokens.json'
const OUT_PATH = process.env.MOVO_BID_SETUP_OUT || path.join(HERE, 'dist', 'setup.json')
const MOCK_PUBLIC_URL = (process.env.MOVO_MOCK_PUBLIC_URL || 'http://host.docker.internal:17895').replace(/\/+$/, '')
const MOCK_HOST_URL = (process.env.MOVO_MOCK_HOST_URL || 'http://127.0.0.1:17895').replace(/\/+$/, '')
const HEALTH_ATTEMPTS = Math.max(1, Number(process.env.MOVO_HEALTH_ATTEMPTS || 8))
const HEALTH_RETRY_MS = Math.max(0, Number(process.env.MOVO_HEALTH_RETRY_MS || 1500))
const NEW_STACK_HINT = '需要本轮新栈对 pages[].actions 的支持（admin-api 校验/存储/读回 + chat-api 公共 interaction-pages 输出 actions）；若运行栈仍是旧镜像，请 lead 重建并重启 admin-api / chat-api 后重跑本脚本。不得为兼容旧栈删除 actions 降级。'

const out = {
  startedAt: new Date().toISOString(),
  task: 'T-0103 #13 bid-desk (bid-demo)',
  base: BASE,
  mock: { publicUrl: MOCK_PUBLIC_URL, hostUrl: MOCK_HOST_URL },
  gateway: null,
  degraded: false,
  tools: [],
  compiledNames: {},
  agent: null,
  checks: {},
  steps: [],
  businessSmoke: null,
}
const log = (...args) => {
  const line = args.map((x) => (typeof x === 'string' ? x : JSON.stringify(x))).join(' ')
  console.log(line)
  out.steps.push(line)
}
function sleep(ms) { return new Promise((resolve) => setTimeout(resolve, ms)) }

async function api(method, p, body, token, extraHeaders) {
  const headers = { Accept: 'application/json', ...(extraHeaders || {}) }
  if (token) headers.Authorization = 'Bearer ' + token
  let payload
  if (body !== undefined) { headers['Content-Type'] = 'application/json'; payload = JSON.stringify(body) }
  const retryable = String(method).toUpperCase() === 'GET'
  let lastError = null
  for (let attempt = 1; attempt <= (retryable ? 3 : 1); attempt += 1) {
    try {
      const res = await fetch(BASE + p, { method, headers, body: payload })
      const text = await res.text()
      let json
      try { json = JSON.parse(text) } catch { json = { _raw: text.slice(0, 2000) } }
      if (retryable && [502, 503, 504].includes(res.status) && attempt < 3) {
        log(`api GET ${p} HTTP ${res.status} (gateway 5xx); retry ${attempt}/2 after ${1000}ms`)
        await sleep(1000)
        continue
      }
      return { status: res.status, json, text }
    } catch (err) {
      lastError = err
      if (retryable && attempt < 3) {
        log(`api GET ${p} network error (${String((err && err.message) || err)}); retry ${attempt}/2`)
        await sleep(1000)
        continue
      }
      throw err
    }
  }
  throw lastError || new Error('api request failed: ' + method + ' ' + p)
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
// 0. gateway / admin-api health probe（有限等待，不重启任何容器）
// ---------------------------------------------------------------------------
async function probeGateway() {
  const targets = [
    { name: 'admin', url: `${BASE}/admin-api/health` },
    { name: 'chat', url: `${BASE}/askai-api/health` },
  ]
  let lastError = ''
  let latest = {}
  for (let attempt = 1; attempt <= HEALTH_ATTEMPTS; attempt += 1) {
    let allOk = true
    latest = {}
    for (const target of targets) {
      try {
        const res = await fetch(target.url, { headers: { Accept: 'application/json' } })
        const text = await res.text()
        let body
        try { body = JSON.parse(text) } catch { body = { _raw: text.slice(0, 200) } }
        if (res.status === 200 && body && body.status === 'ok') {
          latest[target.name] = { ok: true, status: res.status, service: body.service || '', version: body.version || '' }
        } else {
          allOk = false
          latest[target.name] = { ok: false, status: res.status, body }
          lastError = `${target.name}: HTTP ${res.status} ${text.slice(0, 180)}`
        }
      } catch (err) {
        allOk = false
        lastError = `${target.name}: ${String((err && err.message) || err)}`
        latest[target.name] = { ok: false, error: lastError }
      }
    }
    if (allOk) {
      out.gateway = { ok: true, attempts: attempt, ...latest }
      log('gateway health:', JSON.stringify(out.gateway))
      return
    }
    log(`gateway health probe attempt ${attempt}/${HEALTH_ATTEMPTS} not ready: ${lastError}`)
    if (attempt < HEALTH_ATTEMPTS) await sleep(HEALTH_RETRY_MS)
  }
  out.gateway = { ok: false, attempts: HEALTH_ATTEMPTS, lastError, ...latest }
  throw new Error(`gateway / admin-api / chat-api 健康检查未通过（${targets.map((t) => t.url).join('、')}）：${lastError}。未自行重启任何容器；可能是 gateway 502 或运行栈未就绪，请 lead 处理后重跑。`)
}

// ---------------------------------------------------------------------------
// 1. mock health
// ---------------------------------------------------------------------------
async function checkMockHealth() {
  let res
  try {
    res = await fetch(`${MOCK_HOST_URL}/health`, { headers: { Accept: 'application/json' } })
  } catch (err) {
    throw new Error(`mock 业务服务不可达（${MOCK_HOST_URL}/health）：${String((err && err.message) || err)}。请先启动：node scripts/bid-demo/mock-service.mjs`)
  }
  const body = await res.json().catch(() => ({}))
  pushCheck('mockHealth', res.status === 200 && body.ok === true && body.service === 'bid-demo-mock'
    && Array.isArray(body.scoring) && body.scoring.length === 8, body)
  log('mock health:', JSON.stringify(body).slice(0, 260))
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
const EXPECTED_BINDING_DATA_KEYS = ['ticketId', 'title', 'subtitle', 'version', 'summary', 'items', 'qualifications', 'gaps', 'chapters', 'feedbackEcho']

async function upsertAgent(at, ut) {
  const formHtml = fs.readFileSync(path.join(HERE, 'bid-form.html'), 'utf8')
  const reviewHtml = fs.readFileSync(path.join(HERE, 'bid-review.html'), 'utf8')
  const instructionsTemplate = fs.readFileSync(path.join(HERE, 'instructions.md'), 'utf8')
  const compiledNames = out.compiledNames
  for (const key of ['open_form', 'propose', 'review', 'assemble']) assert(compiledNames[key], 'missing compiled name for ' + key)
  // T-0112b：标书编制 SOP 是 ordinary Skill（源文件 scripts/bid-demo/skill/bid-sop/SKILL.md），
  // instructions 只留身份/路由/硬门禁；这里幂等 ensure Skill 并写进 Agent 的 skillIds。
  const sop = await ensureSopSkill((method, p, body) => api(method, p, body, at), compiledNames, { log })
  out.sopSkill = { skillId: sop.skillId, action: sop.action, name: sop.name, bodyChars: sop.bodyChars, publishedVersion: sop.publishedVersion, enabled: sop.enabled }
  const cfg = buildBidAgentConfig({ compiledNames, formHtml, reviewHtml, instructionsTemplate, skillIds: [sop.skillId] })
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
  const reviewPage = pages.find((p) => p.id === PAGE_REVIEW_ID)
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
  log('agent:', JSON.stringify({ ...out.agent, uiBindings: out.agent.uiBindings.map((b) => ({ tool: b.tool, when: b.when, uiType: b.ui && b.ui.type, componentId: b.ui && b.ui.componentId })) }).slice(0, 1400))

  pushCheck('agentActive', gd.status === 'active' && Number(gd.publishedVersion) >= 1, { status: gd.status, publishedVersion: gd.publishedVersion })
  pushCheck('agentNoPlugin', Array.isArray(gd.pluginIds) && gd.pluginIds.length === 0, gd.pluginIds)
  pushCheck('sopSkillBound', Array.isArray(gd.skillIds) && gd.skillIds.includes(sop.skillId), gd.skillIds)
  const expectedAllow = ['open_form', 'propose', 'review', 'assemble'].map((k) => compiledNames[k])
  pushCheck('toolAllowlistCompiled', JSON.stringify(gd.toolAllowlist || []) === JSON.stringify(expectedAllow), gd.toolAllowlist)

  const fieldSpec = [
    ['projectName', 'text', true], ['purchaser', 'text', false], ['bidDeadline', 'date', true], ['bidType', 'select', true],
    ['budget', 'number', false], ['bidder', 'select', true], ['serviceScope', 'textarea', false], ['notes', 'textarea', false],
  ]
  const formOk = Boolean(form) && form.kind === 'form' && form.display === 'inline' && !filesIn(fields)
    && fields.length === fieldSpec.length
    && JSON.stringify(fields.map((f) => f.name)) === JSON.stringify(fieldSpec.map((s) => s[0]))
    && fieldSpec.every(([name, type, required]) => fields.some((f) => f.name === name && f.type === type && Boolean(f.required) === required))
  const optionValues = (fieldName) => ((fields.find((f) => f.name === fieldName) || {}).options || []).map((o) => (o && typeof o === 'object' ? o.value : o))
  const selectOptionsOk = JSON.stringify(optionValues('bidType')) === JSON.stringify(BID_TYPES)
    && JSON.stringify(optionValues('bidder')) === JSON.stringify(BIDDERS)
  pushCheck('formPage', formOk && selectOptionsOk,
    { kind: form && form.kind, display: form && form.display, fields: fields.map((f) => `${f.name}:${f.type}${f.required ? '*' : ''}`), bidTypeOptions: optionValues('bidType'), bidderOptions: optionValues('bidder') })

  const expectedActions = JSON.parse(JSON.stringify(COMPONENT_ACTIONS))
  pushCheck('reviewComponentPage', Boolean(reviewPage) && reviewPage.kind === 'component' && reviewPage.display === 'inline' && !reviewPage.schema
    && (reviewPage.html || '').length > 2000 && reviewPage.title === REVIEW_TITLE,
    { kind: reviewPage && reviewPage.kind, display: reviewPage && reviewPage.display, htmlChars: reviewPage && (reviewPage.html || '').length })
  // T-0101 F1：component 页 actions 元数据必须原样冻结在发布版本里（旧栈会读回丢失 → 这里失败是预期的）。
  pushCheck('componentActionsFrozen', Boolean(reviewPage) && JSON.stringify(reviewPage.actions || []) === JSON.stringify(expectedActions),
    reviewPage && reviewPage.actions, NEW_STACK_HINT)
  pushCheck('formHasNoActions', Boolean(form) && form.actions === undefined, form && form.actions)

  const steps = (gd.flows || [])[0] && gd.flows[0].steps
  pushCheck('flowSteps', (gd.flows || []).length === 1 && gd.flows[0].id === FLOW_ID && gd.flows[0].title === FLOW_TITLE
    && Array.isArray(steps) && steps.length === 4
    && steps[0].type === 'open_form' && steps[0].pageId === PAGE_FORM_ID && steps[0].title === STEP_TITLES.open_form
    && steps[1].type === 'job' && steps[1].title === STEP_TITLES.job
    && steps[2].type === 'custom' && steps[2].componentId === PAGE_REVIEW_ID && steps[2].title === STEP_TITLES.custom
    && steps[3].type === 'artifact' && steps[3].title === STEP_TITLES.artifact, gd.flows)
  const bindings = gd.uiBindings || []
  const uiTypes = bindings.map((b) => b.ui && b.ui.type)
  const formBinding = bindings[0] && bindings[0].ui
  const jobBinding = bindings[1] && bindings[1].ui
  const reviewBinding = bindings[2] && bindings[2].ui
  const artifactBinding = bindings[3] && bindings[3].ui
  const reviewData = reviewBinding && reviewBinding.data ? reviewBinding.data : {}
  pushCheck('uiBindingsFrozen', bindings.length === 4 && JSON.stringify(bindings.map((b) => b.tool)) === JSON.stringify(expectedAllow)
    && uiTypes.join(',') === 'open_form,job,custom.bidReview,artifact'
    && bindings.every((b) => b.when === '$.ok')
    && formBinding.pageId === PAGE_FORM_ID && formBinding.title === '$.title' && formBinding.data === '$.formData'
    && jobBinding.jobId === '$.ticketId' && jobBinding.pushToken === '$.callbackToken' && jobBinding.title === '$.jobTitle'
    && reviewBinding.componentId === PAGE_REVIEW_ID && reviewBinding.title === '$.title'
    && JSON.stringify(Object.keys(reviewData)) === JSON.stringify(EXPECTED_BINDING_DATA_KEYS)
    && EXPECTED_BINDING_DATA_KEYS.every((k) => reviewData[k] === '$.' + k)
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
  const reviewOne = await api('GET', `/askai-api/api/interaction-pages/${PAGE_REVIEW_ID}?agentKey=${AGENT_KEY}`, undefined, ut)
  const redact = (v) => JSON.parse(JSON.stringify(v, (k, x) => (k === 'html' && typeof x === 'string' ? `<${x.length} chars>` : x)))
  probes.formPage = { status: pageOne.status, body: redact(pageOne.json) }
  probes.reviewPage = { status: reviewOne.status, body: redact(reviewOne.json) }
  const man = await api('GET', `/askai-api/api/ui/manifest?agentKey=${AGENT_KEY}`, undefined, ut)
  probes.manifest = { status: man.status, body: man.json }
  out.probes = probes
  log('probe pages:', probes.pagesList.status, 'form:', probes.formPage.status, 'review:', probes.reviewPage.status, 'manifest:', probes.manifest.status,
    'types:', JSON.stringify((man.json && man.json.protocol && man.json.protocol.types) || null))
  pushCheck('publicInteractionPages', pagesList.status === 200 && pageOne.status === 200 && reviewOne.status === 200, { list: pagesList.status, form: pageOne.status, review: reviewOne.status })
  pushCheck('publicManifest', man.status === 200, man.status)
  const pubPage = (reviewOne.json && reviewOne.json.page) || {}
  const listedReview = listedPages.find((p) => p && p.id === PAGE_REVIEW_ID) || {}
  pushCheck('publicPageActions', JSON.stringify(pubPage.actions || []) === JSON.stringify(expectedActions)
    && JSON.stringify(listedReview.actions || []) === JSON.stringify(expectedActions),
    { single: pubPage.actions || null, listed: listedReview.actions || null }, NEW_STACK_HINT)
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
  return { status: res.status, json, text }
}

function selfContained(html) {
  return typeof html === 'string' && html.length > 5000
    && !/<script\b/i.test(html)
    && !/(?:src|href)\s*=\s*["']?(?:https?:)?\/\//i.test(html)
    && !/https?:\/\//i.test(html)
    && !/@import\b/i.test(html)
    && !/<link\b/i.test(html)
    && !/<iframe\b/i.test(html)
    && !/\b(?:src|href)\s*=/i.test(html)
}

async function businessSmoke(bindings) {
  const smoke = {}
  const BRIEF = '请按杭州西湖景区 2027 年度会务服务项目帮我编制技术标，采购人：杭州市西湖风景名胜区管理委员会，投标截止时间 2027 年 1 月 15 日，预算 120 万元，投标主体是上海远行，服务范围：会议策划、嘉宾接待与现场执行，补充说明：需要驻场保障'
  const PROJECT = '杭州西湖景区 2027 年度会务服务项目'

  // 4.1 open_form（预填）
  const prep = await mockJson('POST', '/api/bid/open-form', { requirement: BRIEF })
  const pj = prep.json
  const fd = pj.formData || {}
  pushCheck('mockOpenForm', prep.status === 200 && pj.ok === true && pj.title === FORM_TITLE && pj.pageId === PAGE_FORM_ID
    && fd.projectName === PROJECT && fd.purchaser === '杭州市西湖风景名胜区管理委员会' && fd.bidDeadline === '2027-01-15'
    && fd.budget === 1200000 && fd.bidType === '技术标' && fd.bidder === '上海远行会展有限公司'
    && fd.serviceScope === '会议策划、嘉宾接待与现场执行' && fd.notes === '需要驻场保障' && !containsMovoUi(pj),
    { title: pj.title, formData: fd, used: pj.source && pj.source.used })
  smoke.openForm = { title: pj.title, formData: fd, used: pj.source && pj.source.used }

  // 4.2 propose（mock-only header: skip real job pushes → 立即 finalize）
  const prop = await mockJson('POST', '/api/bid/propose', { form: fd }, { 'x-mock-no-push': '1' })
  const gj = prop.json
  pushCheck('mockPropose', prop.status === 200 && gj.ok === true && /^bid-\d{8}-[A-F0-9]{8}$/.test(gj.ticketId || '') && /^cbt_[a-f0-9]{32}$/.test(gj.callbackToken || '')
    && gj.jobTitle === JOB_TITLE && gj.version === 1 && gj.percent === 0 && gj.form && gj.form.budget === 1200000 && !containsMovoUi(gj),
    { ticketId: gj.ticketId, jobTitle: gj.jobTitle, version: gj.version })
  smoke.propose = { ticketId: gj.ticketId, jobTitle: gj.jobTitle, version: gj.version, estimatedSeconds: gj.estimatedSeconds }
  const ticketId = gj.ticketId

  // 4.3 review（初版；no-push 已 finalize，直接取到）
  const rev = await mockJson('POST', '/api/bid/review', { ticketId, waitSeconds: 5 })
  const rj = rev.json
  const items1 = rj.items || []
  pushCheck('mockReview', rev.status === 200 && rj.ok === true && rj.ticketId === ticketId && rj.title === REVIEW_TITLE
    && rj.subtitle === `${PROJECT} · 技术标` && rj.version === 1 && rj.feedbackEcho === ''
    && rj.summary && rj.summary.totalScore === 100 && rj.summary.coveredScore === 73 && rj.summary.coverage === 73
    && rj.summary.coveredCount === 6 && rj.summary.partialCount === 2 && rj.summary.gapCount === 2 && rj.summary.wordCount === 17600
    && items1.length === 8 && items1.map((it) => it.id).join(',') === 'S1,S2,S3,S4,S5,S6,S7,S8'
    && items1.map((it) => it.status).join(',') === 'covered,covered,partial,covered,partial,covered,covered,covered'
    && items1[2].note.includes('仅覆盖 1 项') && items1[6].note === '报价 ¥1,128,000（预算的 94%）'
    && (rj.qualifications || []).length === 5 && (rj.gaps || []).length === 2 && (rj.chapters || []).length === 8
    && !containsMovoUi(rj),
    { title: rj.title, summary: rj.summary, statuses: items1.map((it) => it.status) })
  smoke.review = { title: rj.title, summary: rj.summary, gaps: rj.gaps, statuses: items1.map((it) => it.status) }

  // 4.4 assemble（初版）
  const asm = await mockJson('POST', '/api/bid/assemble', { ticketId, action: 'confirm', version: 1 })
  const aj = asm.json
  const html1 = aj.html || ''
  pushCheck('mockAssemble', asm.status === 200 && aj.ok === true && aj.title === `投标书（技术标）· ${PROJECT}` && aj.version === 1
    && aj.summary === '共 8 章 / 评分项覆盖 73% / 报价 ¥1,128,000 / 待补充 2 项'
    && selfContained(html1) && html1.includes(PROJECT) && html1.includes('投标函') && html1.includes('目录')
    && html1.includes('评分项响应索引表') && html1.includes('资格证明清单表') && html1.includes('报价表')
    && html1.includes('服务承诺与增值服务') && html1.includes('质量保障与应急预案')
    && [1, 2, 3, 4, 5, 6, 7, 8].every((n) => html1.includes(`第 ${n} 章`))
    && html1.includes('本文件由 mock 演示数据自动生成，仅用于流程演示，不构成真实投标文件或法律意见')
    && html1.includes('¥1,128,000') && html1.includes('人民币壹佰壹拾贰万捌仟元整') && html1.includes('含税') && !containsMovoUi(aj),
    { title: aj.title, summary: aj.summary, htmlChars: html1.length })
  smoke.assemble = { title: aj.title, summary: aj.summary, htmlChars: html1.length }

  // 4.5 feedback 改版（深化第 3 章）
  const FB_SMART = '把第 3 章智慧会务写深一点，并补充大屏数据看板'
  const prop2 = await mockJson('POST', '/api/bid/propose', { form: fd, feedback: FB_SMART, previousTicketId: ticketId }, { 'x-mock-no-push': '1' })
  const gj2 = prop2.json
  pushCheck('mockReproposeSmart', prop2.status === 200 && gj2.ok === true && gj2.ticketId !== ticketId && gj2.version === 2
    && gj2.jobTitle === JOB_TITLE && !containsMovoUi(gj2), { ticketId: gj2.ticketId, version: gj2.version })
  const ticketId2 = gj2.ticketId
  const rev2 = await mockJson('POST', '/api/bid/review', { ticketId: ticketId2, waitSeconds: 5 })
  const rj2 = rev2.json
  pushCheck('mockReviseSmart', rev2.status === 200 && rj2.ok === true && rj2.version === 2 && rj2.feedbackEcho === FB_SMART
    && rj2.items[2].status === 'covered' && rj2.items[2].note === '已深化：签到小程序、AI 议程助理、大屏数据看板'
    && rj2.summary.coveredScore === 85 && rj2.summary.coverage === 85 && rj2.summary.coveredCount === 7
    && rj2.summary.partialCount === 1 && rj2.summary.gapCount === 1 && rj2.summary.wordCount === 19000
    && rj2.chapters[2].words === 3200 && rj2.gaps.length === 1 && !containsMovoUi(rj2),
    { version: rj2.version, summary: rj2.summary, s3: rj2.items && rj2.items[2], gaps: rj2.gaps })
  const asm2 = await mockJson('POST', '/api/bid/assemble', { ticketId: ticketId2, action: 'confirm' })
  const aj2 = asm2.json
  pushCheck('mockAssembleSmart', asm2.status === 200 && aj2.ok === true && aj2.version === 2 && selfContained(aj2.html)
    && aj2.html !== html1 && aj2.html.includes('签到小程序') && aj2.html.includes('AI 议程助理') && aj2.html.includes('大屏数据看板')
    && aj2.html.includes('2026 年西湖景区年度会议服务项目') && aj2.summary === '共 8 章 / 评分项覆盖 85% / 报价 ¥1,128,000 / 待补充 1 项',
    { title: aj2.title, summary: aj2.summary })
  smoke.reviseSmart = { version: 2, feedback: FB_SMART, summary: rj2.summary, s3: rj2.items[2].note, gaps: rj2.gaps }

  // 4.6 feedback 改版（预算 150 万；继承上一版第 3 章深化）
  const FB_BUDGET = '预算改成 150 万'
  const prop3 = await mockJson('POST', '/api/bid/propose', { form: fd, feedback: FB_BUDGET, previousTicketId: ticketId2 }, { 'x-mock-no-push': '1' })
  const gj3 = prop3.json
  pushCheck('mockReproposeBudget', prop3.status === 200 && gj3.ok === true && gj3.version === 3 && gj3.budget === 1500000
    && gj3.form && gj3.form.budget === 1500000 && !containsMovoUi(gj3), { version: gj3.version, budget: gj3.budget })
  const ticketId3 = gj3.ticketId
  const rev3 = await mockJson('POST', '/api/bid/review', { ticketId: ticketId3, waitSeconds: 5 })
  const rj3 = rev3.json
  pushCheck('mockReviseBudget', rev3.status === 200 && rj3.ok === true && rj3.version === 3
    && rj3.items[6].note === '报价 ¥1,410,000（预算的 94%）' && rj3.items[2].status === 'covered'
    && rj3.summary.coverage === 85 && rj3.summary.gapCount === 1 && rj3.feedbackEcho === FB_BUDGET && !containsMovoUi(rj3),
    { version: rj3.version, s7: rj3.items && rj3.items[6], summary: rj3.summary })
  const asm3 = await mockJson('POST', '/api/bid/assemble', { ticketId: ticketId3, action: 'confirm', version: 3 })
  pushCheck('mockAssembleBudget', asm3.status === 200 && asm3.json.ok === true && asm3.json.version === 3
    && asm3.json.summary === '共 8 章 / 评分项覆盖 85% / 报价 ¥1,410,000 / 待补充 1 项'
    && selfContained(asm3.json.html) && asm3.json.html !== html1
    && asm3.json.html.includes('¥1,410,000') && asm3.json.html.includes('人民币壹佰肆拾壹万元整') && !containsMovoUi(asm3.json),
    { title: asm3.json.title, summary: asm3.json.summary })
  smoke.reviseBudget = { version: 3, feedback: FB_BUDGET, budget: 1500000, quote: 1410000, s7: rj3.items[6].note }

  // 4.7 边界：未知 ticket / 非法表单 / 未知 review
  const nfTicket = await mockJson('POST', '/api/bid/assemble', { ticketId: 'bid-20260101-DEADBEEF' })
  pushCheck('mockAssembleUnknownTicket', nfTicket.status === 400 && nfTicket.json.ok === false && typeof nfTicket.json.error === 'string' && !containsMovoUi(nfTicket.json), nfTicket.json)
  const nfReview = await mockJson('POST', '/api/bid/review', { ticketId: 'bid-20260101-DEADBEEF', waitSeconds: 0 })
  pushCheck('mockReviewUnknownTicket', nfReview.status === 200 && nfReview.json.ok === false && nfReview.json.code === 'not_found' && !containsMovoUi(nfReview.json), nfReview.json)
  const badPropose = await mockJson('POST', '/api/bid/propose', {})
  pushCheck('mockInvalidPropose', badPropose.status === 200 && badPropose.json.ok === false && badPropose.json.code === 'invalid_request' && Array.isArray(badPropose.json.fields), badPropose.json)
  const badForm = await mockJson('POST', '/api/bid/propose', { form: { projectName: '', bidDeadline: '', bidType: '', bidder: '', budget: 0 } })
  pushCheck('mockInvalidForm', badForm.json.ok === false && badForm.json.code === 'invalid_request'
    && ['projectName', 'bidDeadline', 'bidType', 'bidder', 'budget'].every((f) => (badForm.json.fields || []).some((x) => x.field === f)), badForm.json.fields)

  // 4.8 冻结的 uiBindings 离线求值（与运行时同语义）
  const c = out.compiledNames
  const oForm = evaluateBindings(bindings, c.open_form, pj)
  const oJob = evaluateBindings(bindings, c.propose, gj)
  const oReview = evaluateBindings(bindings, c.review, rj)
  const oAssemble = evaluateBindings(bindings, c.assemble, aj)
  const oFail = evaluateBindings(bindings, c.review, { ok: false, pending: true, message: '标书编制中，请稍候' })
  pushCheck('bindingOpenForm', oForm.directive && oForm.directive.type === 'open_form' && oForm.directive.pageId === PAGE_FORM_ID
    && oForm.directive.title === FORM_TITLE && oForm.directive.data === pj.formData,
    { type: oForm.directive && oForm.directive.type, title: oForm.directive && oForm.directive.title })
  pushCheck('bindingJob', oJob.directive && oJob.directive.type === 'job' && oJob.directive.jobId === gj.ticketId
    && oJob.directive.pushToken === gj.callbackToken && oJob.directive.title === JOB_TITLE, { ...oJob.directive, pushToken: '<redacted>' })
  pushCheck('bindingCustomReview', oReview.directive && oReview.directive.type === 'custom.bidReview' && oReview.directive.componentId === PAGE_REVIEW_ID
    && oReview.directive.title === REVIEW_TITLE && oReview.directive.data.ticketId === ticketId
    && oReview.directive.data.version === 1 && JSON.stringify(Object.keys(oReview.directive.data)) === JSON.stringify(EXPECTED_BINDING_DATA_KEYS)
    && oReview.directive.data.items.length === 8 && oReview.directive.data.summary.coverage === 73
    && oReview.directive.data.feedbackEcho === '',
    { type: oReview.directive && oReview.directive.type, dataKeys: Object.keys((oReview.directive && oReview.directive.data) || {}) })
  pushCheck('bindingArtifact', oAssemble.directive && oAssemble.directive.type === 'artifact' && oAssemble.directive.title === aj.title
    && oAssemble.directive.data && oAssemble.directive.data.html === aj.html && oAssemble.directive.data.summary === aj.summary
    && oAssemble.directive.html === undefined, { type: oAssemble.directive && oAssemble.directive.type, title: oAssemble.directive && oAssemble.directive.title })
  pushCheck('bindingWhenFalse', Boolean(oFail.skipped) && !oFail.directive, oFail)
  smoke.bindings = {
    open_form: { type: 'open_form', pageId: PAGE_FORM_ID, title: oForm.directive.title },
    job: { ...oJob.directive, pushToken: '<redacted>' },
    custom: { type: 'custom.bidReview', componentId: PAGE_REVIEW_ID, title: oReview.directive.title, dataKeys: Object.keys(oReview.directive.data) },
    artifact: { type: 'artifact', title: oAssemble.directive.title, dataKeys: Object.keys(oAssemble.directive.data) },
    whenFalse: oFail.skipped,
  }
  out.businessSmoke = smoke
  pushCheck('businessSmoke', true, `ticket=${ticketId}; review v1 73%; assemble v1; revise v2 85% → v3 150 万/¥1,410,000`)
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

  await probeGateway()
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
  if (/\b502\b/.test(out.error)) console.error('HINT: gateway/admin-api 返回 502；本脚本未重启任何容器，请 lead 确认运行栈后重跑。')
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
