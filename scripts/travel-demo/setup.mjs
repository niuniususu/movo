// T-0096 travel scenario setup: pack + upload + enable the movo-travel-tools plugin,
// create/update + publish the `travel-roadbook` business agent (路书规划师) with the
// travel-form page (html + schema + ttlSeconds 1800 + display inline) and the declarative roadbook flow,
// then probe the public interaction-pages / ui manifest endpoints.
//
// Run with the bundled node (or any Node >= 20):
//   & 'D:\develop\dsh\resources\runtime\primary-runtime\dependencies\node\bin\node.exe' `
//     D:\movo-poc\movo\scripts\travel-demo\setup.mjs
//
// Env overrides: MOVO_BASE_URL (default http://localhost:3000),
//                MOVO_TOKENS   (default D:/movo-poc/poc/tokens.json),
//                MOVO_TRAVEL_TGZ / MOVO_TRAVEL_SETUP_OUT (default scripts/travel-demo/dist/*).
//
// The config is written exactly as t96-design §5.3/§5.4: schema field `interests` is
// type `checkbox` and the flow has an `{type:"artifact"}` step. Older admin-api builds
// (FIELD_TYPES without checkbox / FLOW_STEP_TYPES without artifact) reject that at
// publish time; in that case — and ONLY then — this script retries with a compatible
// config (interests -> select, drop the artifact step) and records `degraded: true`
// in dist/setup.json + stdout so the verifier can re-run after the backend lands.
import fs from 'node:fs'
import path from 'node:path'
import { execFileSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const BASE = (process.env.MOVO_BASE_URL || 'http://localhost:3000').replace(/\/+$/, '')
const TOKENS_PATH = process.env.MOVO_TOKENS || 'D:/movo-poc/poc/tokens.json'
const OUT_PATH = process.env.MOVO_TRAVEL_SETUP_OUT || path.join(HERE, 'dist', 'setup.json')
const TGZ_PATH = process.env.MOVO_TRAVEL_TGZ || path.join(HERE, 'dist', 'movo-travel-tools-0.2.0.tgz')

const PLUGIN_NAME = 'movo-travel-tools'
const PLUGIN_VERSION = '0.2.0'
const AGENT_KEY = 'travel-roadbook'
const AGENT_NAME = '路书规划师'
const AGENT_DESC = '行程规划 + 路书直出：对话内表单补齐需求 → 真实联网搜索 → 生成可编辑 HTML 路书产出物 → 框选批注后修订新版本。'
const PAGE_ID = 'travel-form'

const out = { startedAt: new Date().toISOString(), base: BASE, plugin: null, agent: null, degraded: false, steps: [] }
const log = (...args) => {
  const line = args.map((x) => (typeof x === 'string' ? x : JSON.stringify(x))).join(' ')
  console.log(line)
  out.steps.push(line)
}

async function api(method, p, body, token) {
  const headers = { Accept: 'application/json' }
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

function unwrapAgent(j) {
  if (j && j.data && typeof j.data === 'object' && (j.data.id || j.data.key)) return j.data
  return j
}

function listOf(j) {
  if (Array.isArray(j)) return j
  if (j && Array.isArray(j.data)) return j.data
  if (j && j.data && Array.isArray(j.data.items)) return j.data.items
  return []
}

// ---------------------------------------------------------------------------
// 1. Plugin config (t96-design §5.3 / §5.4, design-literal)
// ---------------------------------------------------------------------------

const OPTIONS = {
  budget: ['经济', '舒适', '品质', '不限'],
  interests: ['自然风光', '美食', '人文历史', '亲子', '摄影', '慢生活'],
  pace: ['轻松', '适中', '紧凑'],
  transport: ['高铁', '飞机', '自驾', '包车', '公共交通'],
}
const opts = (values) => values.map((v) => ({ value: v, label: v }))

function buildConfig() {
  const html = fs.readFileSync(path.join(HERE, 'travel-form.html'), 'utf8')
  const instructions = fs.readFileSync(path.join(HERE, 'instructions.md'), 'utf8').trim()
  return {
    name: AGENT_NAME,
    description: AGENT_DESC,
    instructions,
    pluginIds: [out.plugin.id],
    toolAllowlist: ['travel_plan_form', 'travel_search', 'travel_save_roadbook'],
    pages: [{
      id: PAGE_ID,
      title: '确认行程需求',
      description: '填写目的地、出发日期、天数、人数、预算档、兴趣偏好、节奏与交通方式；提交后真实联网搜索并生成可编辑路书。',
      html,
      ttlSeconds: 1800,
      // T-0097: render the form inline in the conversation (not in the right-side drawer).
      display: 'inline',
      schema: {
        fields: [
          { name: 'destination', label: '目的地', type: 'text', required: true },
          { name: 'startDate', label: '出发日期', type: 'date', required: true },
          { name: 'days', label: '行程天数', type: 'number', required: true },
          { name: 'travelers', label: '出行人数', type: 'number', required: true },
          { name: 'budget', label: '预算档', type: 'select', required: false, options: opts(OPTIONS.budget) },
          { name: 'interests', label: '兴趣偏好', type: 'checkbox', required: false, options: opts(OPTIONS.interests) },
          { name: 'pace', label: '行程节奏', type: 'select', required: false, options: opts(OPTIONS.pace) },
          { name: 'transport', label: '交通方式', type: 'select', required: false, options: opts(OPTIONS.transport) },
          { name: 'notes', label: '补充说明', type: 'textarea', required: false },
        ],
      },
    }],
    flows: [{
      id: 'roadbook',
      title: '行程规划与路书',
      steps: [{ type: 'open_form', pageId: PAGE_ID }, { type: 'artifact' }],
    }],
  }
}

// Defensive fallback for admin-api builds that predate t9's FIELD_TYPES/FLOW_STEP_TYPES
// extension. Never used when the design-literal config publishes cleanly.
function compatibleConfig(cfg) {
  const next = JSON.parse(JSON.stringify(cfg))
  const changes = []
  for (const page of next.pages || []) {
    for (const field of (page.schema && page.schema.fields) || []) {
      if (field.type === 'checkbox') {
        field.type = 'select'
        changes.push(`schema.${field.name}: checkbox -> select`)
      }
    }
  }
  next.flows = (next.flows || []).map((flow) => {
    const steps = (flow.steps || []).filter((s) => s.type !== 'artifact')
    if (steps.length !== (flow.steps || []).length) changes.push(`flows.${flow.id}: dropped step type "artifact"`)
    return { ...flow, steps }
  }).filter((flow) => (flow.steps || []).length > 0)
  return { config: next, changes }
}

// ---------------------------------------------------------------------------
// 2. Main
// ---------------------------------------------------------------------------

async function main() {
  const tokens = JSON.parse(fs.readFileSync(TOKENS_PATH, 'utf8').replace(/^\uFEFF/, ''))
  const at = tokens.adminToken
  const ut = tokens.userToken
  if (!at || !ut) throw new Error('tokens.json must contain adminToken and userToken')

  // --- pack the plugin as a npm-style tarball (package/... at the root) ---
  fs.mkdirSync(path.dirname(TGZ_PATH), { recursive: true })
  fs.mkdirSync(path.dirname(OUT_PATH), { recursive: true })
  try {
    fs.rmSync(TGZ_PATH, { force: true })
    execFileSync('tar', ['-czf', TGZ_PATH, '-C', path.join(HERE, 'plugin'), 'package'], { stdio: 'pipe' })
  } catch (err) {
    throw new Error('failed to pack plugin tarball with tar: ' + String(err && err.message || err))
  }
  log('packed:', TGZ_PATH, fs.statSync(TGZ_PATH).size, 'bytes')
  out.tgz = TGZ_PATH

  // --- upload ---
  const tgz = fs.readFileSync(TGZ_PATH)
  const form = new FormData()
  form.append('file', new Blob([tgz], { type: 'application/gzip' }), `${PLUGIN_NAME}-${PLUGIN_VERSION}.tgz`)
  const up = await fetch(BASE + '/admin-api/api/dsh-plugins/upload', {
    method: 'POST',
    headers: { Accept: 'application/json', Authorization: 'Bearer ' + at },
    body: form,
  })
  const upText = await up.text()
  log('upload:', up.status, upText.slice(0, 400))
  out.upload = { status: up.status, body: upText.slice(0, 2000) }
  if (!up.ok) throw new Error('plugin upload failed: HTTP ' + up.status)

  // --- locate the installed row, enable, verify, wait for availability ---
  const pl = await api('GET', '/admin-api/api/dsh-plugins', undefined, at)
  const rows = listOf(pl.json).filter((x) => x && x.name === PLUGIN_NAME)
  log('plugin rows:', rows.map((x) => ({ id: x.id, name: x.name, version: x.version, enabled: x.enabled })))
  const row = rows.find((x) => String(x.version) === PLUGIN_VERSION)
    || rows.sort((a, b) => String(b.createdAt || b.updatedAt || '').localeCompare(String(a.createdAt || a.updatedAt || '')))[0]
  if (!row) throw new Error('plugin row not found after upload: ' + PLUGIN_NAME)
  const pid = row.id
  // Availability states the MOVO runtime accepts (t93/t95 evidence: `verified` with
  // invocation_verified; older wording available/active/ready kept as aliases).
  const GOOD = ['verified', 'session_exposed', 'runtime_active', 'available', 'active', 'ready']
  const readRow = async () => {
    const again = await api('GET', '/admin-api/api/dsh-plugins', undefined, at)
    return listOf(again.json).find((x) => x && x.id === pid) || null
  }
  const waitAvailability = async () => {
    let current = null
    for (let i = 0; i < 40; i += 1) {
      current = await readRow()
      const a = current && current.availability
      if (a && GOOD.includes(a.status)) break
      if (a && a.status && !['pending', 'verifying', 'installing', 'unverified'].includes(a.status)) break
      await new Promise((r) => setTimeout(r, 1500))
    }
    return current
  }

  // Assess first (POST verify is idempotent; PATCH enabled auto-assesses on the new API).
  let ver = await api('POST', `/admin-api/api/dsh-plugins/${pid}/verify`, {}, at)
  log('verify:', ver.status, JSON.stringify(ver.json).slice(0, 300))
  let current = await waitAvailability()
  let avail = current && current.availability
  let en = await api('PATCH', `/admin-api/api/dsh-plugins/${pid}/enabled`, { enabled: true }, at)
  if (en.status === 409) {
    // A previous failed assessment may be cached; re-verify once and retry enable.
    ver = await api('POST', `/admin-api/api/dsh-plugins/${pid}/verify`, {}, at)
    log('verify retry:', ver.status, JSON.stringify(ver.json).slice(0, 300))
    current = await waitAvailability()
    avail = current && current.availability
    en = await api('PATCH', `/admin-api/api/dsh-plugins/${pid}/enabled`, { enabled: true }, at)
  }
  log('enable:', en.status, JSON.stringify(en.json).slice(0, 240))
  if (en.status >= 300) throw new Error('plugin enable failed: ' + detailOf(en) + ' availability=' + JSON.stringify(avail))
  out.plugin = { id: pid, name: PLUGIN_NAME, version: row.version, enabled: true, availability: avail }
  log('plugin availability:', avail && { status: avail.status, reason: avail.reason, tools: avail.discovered_tools || avail.session_tools })
  if (!avail || !GOOD.includes(avail.status)) {
    throw new Error('plugin not available after enable/verify: ' + JSON.stringify(avail))
  }

  // --- agent: create or update ---
  const list = await api('GET', '/admin-api/api/business-agents', undefined, at)
  const agents = listOf(list.json)
  const existing = agents.find((a) => a && a.key === AGENT_KEY)
  let cfg = buildConfig()
  out.agentBefore = existing ? { id: existing.id, status: existing.status, publishedVersion: existing.publishedVersion } : null

  const CREATE_DEFAULTS = {
    themeId: '', icon: '', skillIds: [], defaultSkillId: '', knowledgeBaseIds: [], knowledgeQaEnabled: false,
    modelInstanceId: '', subAgents: [], cards: [], entry: {}, reasoningLevel: '',
  }
  const saveAgent = async (payload) => {
    if (existing) return api('PATCH', `/admin-api/api/business-agents/${existing.id}`, payload, at)
    return api('POST', '/admin-api/api/business-agents', { ...CREATE_DEFAULTS, key: AGENT_KEY, ...payload }, at)
  }

  let save = await saveAgent(cfg)
  log('save agent:', save.status, JSON.stringify(save.json).slice(0, 240))
  if (save.status >= 300) {
    throw new Error('agent save failed: HTTP ' + save.status + ' ' + detailOf(save).slice(0, 800))
  }
  let agentDoc = unwrapAgent(save.json)
  const aid = agentDoc.id || (existing && existing.id)
  if (!aid) throw new Error('agent id missing after save')
  out.agentAction = existing ? 'updated' : 'created'

  // --- publish (design-literal first; fallback only when admin-api rejects the new enum values) ---
  let pub = await api('POST', `/admin-api/api/business-agents/${aid}/publish`, {}, at)
  log('publish:', pub.status, JSON.stringify(pub.json).slice(0, 300))
  if (pub.status >= 300) {
    const detail = detailOf(pub)
    const fb = compatibleConfig(cfg)
    if (fb.changes.length && /checkbox|artifact|flows|step|schema|field|type/i.test(detail)) {
      out.degraded = true
      out.degradedReason = detail.slice(0, 800)
      out.degradedChanges = fb.changes
      log('publish rejected by current admin-api; retrying with compatible config:', fb.changes)
      cfg = fb.config
      save = await api('PATCH', `/admin-api/api/business-agents/${aid}`, cfg, at)
      log('fallback patch:', save.status, JSON.stringify(save.json).slice(0, 240))
      if (save.status >= 300) throw new Error('fallback agent patch failed: ' + detailOf(save).slice(0, 800))
      pub = await api('POST', `/admin-api/api/business-agents/${aid}/publish`, {}, at)
      log('fallback publish:', pub.status, JSON.stringify(pub.json).slice(0, 300))
    }
  }
  if (pub.status >= 300) throw new Error('agent publish failed: HTTP ' + pub.status + ' ' + detailOf(pub).slice(0, 1200))

  // --- verify published agent ---
  const got = await api('GET', `/admin-api/api/business-agents/${aid}`, undefined, at)
  const gd = unwrapAgent(got.json)
  out.agent = {
    id: aid,
    key: gd.key,
    name: gd.name,
    status: gd.status,
    publishedVersion: gd.publishedVersion,
    pluginIds: gd.pluginIds,
    toolAllowlist: gd.toolAllowlist,
    pages: (gd.pages || []).map((p) => ({
      id: p.id,
      title: p.title,
      display: p.display,
      ttlSeconds: p.ttlSeconds,
      htmlChars: (p.html || '').length,
      schemaFields: ((p.schema && p.schema.fields) || []).map((f) => `${f.name}:${f.type}${f.required ? '*' : ''}`),
    })),
    flows: gd.flows,
  }
  log('agent:', JSON.stringify(out.agent).slice(0, 900))
  if (gd.status !== 'active') throw new Error('agent not active after publish: ' + gd.status)

  // --- probe public endpoints (user token) ---
  const probes = {}
  const pagesList = await api('GET', `/askai-api/api/interaction-pages?agentKey=${AGENT_KEY}`, undefined, ut)
  probes.pagesList = {
    status: pagesList.status,
    pages: ((pagesList.json && pagesList.json.pages) || []).map((p) => ({ ...p, html: p.html ? `<${p.html.length} chars>` : p.html })),
    flows: (pagesList.json && pagesList.json.flows) || undefined,
  }
  const pageOne = await api('GET', `/askai-api/api/interaction-pages/${PAGE_ID}?agentKey=${AGENT_KEY}`, undefined, ut)
  probes.page = { status: pageOne.status, body: JSON.parse(JSON.stringify(pageOne.json, (k, v) => (k === 'html' && typeof v === 'string' ? `<${v.length} chars>` : v))) }
  const man = await api('GET', `/askai-api/api/ui/manifest?agentKey=${AGENT_KEY}`, undefined, ut)
  probes.manifest = { status: man.status, body: man.json }
  out.probes = probes
  log('probe pages:', probes.pagesList.status, 'page:', probes.page.status, 'manifest:', probes.manifest.status,
    'types:', JSON.stringify((man.json && man.json.protocol && man.json.protocol.types) || null))
  if (pagesList.status !== 200 || pageOne.status !== 200) {
    throw new Error('public interaction-pages probe failed: ' + pagesList.status + '/' + pageOne.status)
  }

  out.ok = true
  out.finishedAt = new Date().toISOString()
  log('SETUP OK' + (out.degraded ? ' (DEGRADED fallback config — rerun after t9 admin-api lands)' : ' (design-literal config, no degradation)'))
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
