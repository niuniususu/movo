// T-0104a (GitHub #16) — install the org-level `movo-web-tools` plugin,
// make sure the host web-infra bridge (17896) is alive, create + publish the
// `web-scout` agent, and append the plugin to every active agent that already
// has a non-empty pluginIds list (empty pluginIds = automatically sees all
// enabled plugins, so those agents are left untouched).
//
// Run with the bundled node (Node >= 20):
//   & 'D:\develop\dsh\resources\runtime\primary-runtime\dependencies\node\bin\node.exe' `
//     D:\movo-poc\movo\scripts\web-infra\setup.mjs
//
// Env overrides: MOVO_BASE_URL, MOVO_TOKENS, MOVO_WEB_INFRA_PORT,
//   MOVO_WEB_INFRA_BRIDGE (host probe URL, default http://127.0.0.1:17896),
//   MOVO_WEB_INFRA_PYTHON, MOVO_WEB_INFRA_EVIDENCE
//   (default D:/movo-poc/poc/t105-evidence).
import fs from 'node:fs'
import path from 'node:path'
import { execFileSync, spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const BASE = (process.env.MOVO_BASE_URL || 'http://localhost:3000').replace(/\/+$/, '')
const TOKENS_PATH = process.env.MOVO_TOKENS || 'D:/movo-poc/poc/tokens.json'
const PORT = Number(process.env.MOVO_WEB_INFRA_PORT || '17896')
const BRIDGE_HOST = (process.env.MOVO_WEB_INFRA_BRIDGE || `http://127.0.0.1:${PORT}`).replace(/\/+$/, '')
const EVIDENCE = process.env.MOVO_WEB_INFRA_EVIDENCE || 'D:/movo-poc/poc/t105-evidence'
const OUT_PATH = path.join(HERE, 'dist', 'setup.json')
const EVIDENCE_OUT_PATH = path.join(EVIDENCE, 'setup.json')
const TGZ_PATH = path.join(HERE, 'dist', `movo-web-tools-0.2.0.tgz`)
const BRIDGE_LOG = path.join(EVIDENCE, 'bridge.log')
const SETUP_LOG = path.join(EVIDENCE, 'setup.log')
const DEFAULT_PYTHON = 'C:/Users/28680/AppData/Local/Programs/Python/Python312/python.exe'
const VENV_PYTHON = path.join(HERE, '.venv', 'Scripts', 'python.exe')

const PLUGIN_NAME = 'movo-web-tools'
const PLUGIN_VERSION = '0.2.0'
const AGENT_KEY = 'web-scout'
const AGENT_NAME = '联网研究员'
const AGENT_DESC = '联网研究：web_extract 提取正文 → ocr_image 识别图片文字 → file_export 导出文件 → file_read 回读 → notify_send 通知；找来源、读正文、带引用回答'

const out = {
  startedAt: new Date().toISOString(),
  base: BASE,
  bridge: null,
  plugin: null,
  agent: null,
  agentsUpdated: [],
  agentsSkipped: [],
  activeAgents: null,
  steps: [],
}

fs.mkdirSync(path.join(HERE, 'dist'), { recursive: true })
fs.mkdirSync(EVIDENCE, { recursive: true })
fs.writeFileSync(SETUP_LOG, '', 'utf8')

const log = (...args) => {
  const line = args.map((x) => (typeof x === 'string' ? x : JSON.stringify(x))).join(' ')
  console.log(line)
  out.steps.push(`+${((Date.now() - started) / 1000).toFixed(1)}s ${line}`)
  fs.appendFileSync(SETUP_LOG, line + '\n', 'utf8')
}
const started = Date.now()
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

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

function save() {
  fs.writeFileSync(OUT_PATH, JSON.stringify(out, null, 2))
  fs.writeFileSync(EVIDENCE_OUT_PATH, JSON.stringify(out, null, 2))
}

// ---------------------------------------------------------------------------
// 1. Bridge health + auto-start
// ---------------------------------------------------------------------------
async function probeHealth(timeoutMs = 2000) {
  try {
    const res = await fetch(`${BRIDGE_HOST}/health`, { signal: AbortSignal.timeout(timeoutMs) })
    if (!res.ok) return null
    const j = await res.json()
    return j && j.ok === true && j.service === 'movo-web-infra' ? j : null
  } catch {
    return null
  }
}

async function ensureBridge() {
  let health = await probeHealth()
  if (health) {
    log('bridge already running at', BRIDGE_HOST, 'port', health.port, 'ocr.available=', Boolean(health.ocr && health.ocr.available))
    out.bridge = { started: false, url: BRIDGE_HOST, ...health }
    return health
  }

  const python = process.env.MOVO_WEB_INFRA_PYTHON || (fs.existsSync(VENV_PYTHON) ? VENV_PYTHON : DEFAULT_PYTHON)
  const bridgePath = path.join(HERE, 'bridge.py')
  if (!fs.existsSync(python)) throw new Error('python not found: ' + python + ' (set MOVO_WEB_INFRA_PYTHON)')
  const logFd = fs.openSync(BRIDGE_LOG, 'a')
  fs.writeSync(logFd, `\n[setup] ${new Date().toISOString()} starting bridge: ${python} ${bridgePath} ${PORT}\n`)
  const child = spawn(python, [bridgePath, String(PORT)], {
    detached: true,
    stdio: ['ignore', logFd, logFd],
    windowsHide: true,
    env: { ...process.env, MOVO_WEB_INFRA_PORT: String(PORT), PYTHONIOENCODING: 'utf-8' },
  })
  fs.closeSync(logFd)
  child.unref()
  log('spawned bridge python pid', child.pid, 'exe', python, 'log', BRIDGE_LOG)
  out.bridge = { started: true, pid: child.pid, url: BRIDGE_HOST, python, log: BRIDGE_LOG }

  for (let i = 0; i < 40; i += 1) {
    await sleep(500)
    health = await probeHealth(1000)
    if (health) break
  }
  if (!health) {
    throw new Error('bridge did not become healthy within 20s; see ' + BRIDGE_LOG)
  }
  log('bridge healthy: port', health.port, 'ocr.available=', Boolean(health.ocr && health.ocr.available))
  out.bridge = { ...out.bridge, ...health }
  return health
}

// ---------------------------------------------------------------------------
// 2. Plugin: pack -> upload -> verify -> enable -> wait availability
// ---------------------------------------------------------------------------
async function installPlugin(at) {
  fs.rmSync(TGZ_PATH, { force: true })
  execFileSync('tar', ['-czf', TGZ_PATH, '-C', path.join(HERE, 'plugin'), 'package'], { stdio: 'pipe' })
  log('packed:', TGZ_PATH, fs.statSync(TGZ_PATH).size, 'bytes')
  out.tgz = TGZ_PATH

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
  out.upload = { status: up.status, body: upText.slice(0, 1000) }
  if (!up.ok) throw new Error('plugin upload failed: HTTP ' + up.status + ' ' + upText.slice(0, 400))

  let row = null
  for (let i = 0; i < 20 && !row; i += 1) {
    const pl = await api('GET', '/admin-api/api/dsh-plugins', undefined, at)
    const rows = listOf(pl.json).filter((x) => x && x.name === PLUGIN_NAME)
    row = rows.find((x) => String(x.version) === PLUGIN_VERSION) || rows[0] || null
    if (!row) await sleep(500)
  }
  if (!row) throw new Error('plugin row not found after upload: ' + PLUGIN_NAME)
  const pid = row.id
  log('plugin row:', { id: pid, name: row.name, version: row.version, enabled: row.enabled })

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
      await sleep(1500)
    }
    return current
  }

  let ver = await api('POST', `/admin-api/api/dsh-plugins/${pid}/verify`, {}, at)
  log('verify:', ver.status, JSON.stringify(ver.json).slice(0, 300))
  let current = await waitAvailability()
  let avail = current && current.availability
  let en = await api('PATCH', `/admin-api/api/dsh-plugins/${pid}/enabled`, { enabled: true }, at)
  if (en.status === 409) {
    ver = await api('POST', `/admin-api/api/dsh-plugins/${pid}/verify`, {}, at)
    log('verify retry:', ver.status, JSON.stringify(ver.json).slice(0, 300))
    current = await waitAvailability()
    avail = current && current.availability
    en = await api('PATCH', `/admin-api/api/dsh-plugins/${pid}/enabled`, { enabled: true }, at)
  }
  log('enable:', en.status, JSON.stringify(en.json).slice(0, 240))
  if (en.status >= 300) throw new Error('plugin enable failed: ' + detailOf(en) + ' availability=' + JSON.stringify(avail))
  current = await readRow()
  avail = (current && current.availability) || avail
  log('plugin availability:', avail && {
    status: avail.status,
    reason: avail.reason,
    discovered: avail.discovered_tools || avail.session_tools || avail.tools,
  })
  if (!avail || !GOOD.includes(avail.status)) {
    throw new Error('plugin not available after enable/verify: ' + JSON.stringify(avail))
  }
  out.plugin = {
    id: pid,
    name: PLUGIN_NAME,
    version: (current && current.version) || row.version,
    enabled: Boolean(current && current.enabled),
    availability: avail,
  }
  return out.plugin
}

// ---------------------------------------------------------------------------
// 3. web-scout agent: create/update + publish
// ---------------------------------------------------------------------------
async function ensureScout(at, pluginId) {
  const instructions = fs.readFileSync(path.join(HERE, 'instructions.md'), 'utf8').trim() + '\n'
  const list = await api('GET', '/admin-api/api/business-agents', undefined, at)
  const agents = listOf(list.json)
  const existing = agents.find((a) => a && a.key === AGENT_KEY)
  const before = existing ? {
    id: existing.id, status: existing.status, publishedVersion: existing.publishedVersion,
    pluginIds: existing.pluginIds || [],
  } : null

  const CREATE_DEFAULTS = {
    themeId: '', icon: '', skillIds: [], defaultSkillId: '', knowledgeBaseIds: [], knowledgeQaEnabled: false,
    modelInstanceId: '', subAgents: [], cards: [], entry: {}, reasoningLevel: '', toolAllowlist: [],
  }
  // No tools/pages/flows: web-scout uses only the org-level plugin tools.
  const payload = {
    name: AGENT_NAME,
    description: AGENT_DESC,
    instructions,
    pluginIds: [pluginId],
    toolAllowlist: [],
  }
  let saved
  if (existing) {
    saved = await api('PATCH', `/admin-api/api/business-agents/${existing.id}`, payload, at)
  } else {
    saved = await api('POST', '/admin-api/api/business-agents', { ...CREATE_DEFAULTS, key: AGENT_KEY, ...payload }, at)
  }
  log('save agent:', saved.status, JSON.stringify(saved.json).slice(0, 260))
  if (saved.status >= 300) throw new Error('agent save failed: HTTP ' + saved.status + ' ' + detailOf(saved).slice(0, 800))
  const doc = unwrapAgent(saved.json)
  const aid = doc.id || (existing && existing.id)
  if (!aid) throw new Error('agent id missing after save')

  const pub = await api('POST', `/admin-api/api/business-agents/${aid}/publish`, {}, at)
  log('publish web-scout:', pub.status, JSON.stringify(pub.json).slice(0, 300))
  if (pub.status >= 300) throw new Error('agent publish failed: HTTP ' + pub.status + ' ' + detailOf(pub).slice(0, 800))

  const got = await api('GET', `/admin-api/api/business-agents/${aid}`, undefined, at)
  const gd = unwrapAgent(got.json)
  log('web-scout:', JSON.stringify({ id: aid, key: gd.key, status: gd.status, publishedVersion: gd.publishedVersion, pluginIds: gd.pluginIds }).slice(0, 500))
  if (gd.status !== 'active') throw new Error('web-scout not active after publish: ' + gd.status)
  if (!Array.isArray(gd.pluginIds) || !gd.pluginIds.includes(pluginId)) {
    throw new Error('web-scout pluginIds does not include ' + pluginId + ': ' + JSON.stringify(gd.pluginIds))
  }
  out.agentBefore = before
  out.agentAction = existing ? 'updated' : 'created'
  out.agent = {
    id: aid, key: gd.key, name: gd.name, description: gd.description,
    status: gd.status, publishedVersion: gd.publishedVersion, pluginIds: gd.pluginIds,
    toolAllowlist: gd.toolAllowlist,
    pages: (gd.pages || []).length, flows: (gd.flows || []).length,
    instructionsChars: (gd.instructions || '').length,
  }
  return gd
}

// ---------------------------------------------------------------------------
// 4. Append the plugin to every active agent with a non-empty pluginIds list
// ---------------------------------------------------------------------------
async function bindExistingAgents(at, pluginId, scoutId) {
  const list = await api('GET', '/admin-api/api/business-agents', undefined, at)
  const agents = listOf(list.json)
  const active = agents.filter((a) => a && a.status === 'active')
  log('active agents:', active.length,
    'empty pluginIds (auto-visible):', active.filter((a) => !(a.pluginIds || []).length).map((a) => a.key).join(',') || '(none)')
  log('non-empty pluginIds:', active.filter((a) => (a.pluginIds || []).length).map((a) => a.key).join(',') || '(none)')

  for (const a of active) {
    const ids = Array.isArray(a.pluginIds) ? a.pluginIds : []
    if (ids.length === 0) continue
    if (a.id === scoutId) continue
    if (ids.includes(pluginId)) {
      out.agentsSkipped.push({ id: a.id, key: a.key, reason: 'already bound', pluginIds: ids, publishedVersion: a.publishedVersion })
      log('skip (already bound):', a.key, 'pv=', a.publishedVersion)
      continue
    }
    const before = { pluginIds: [...ids], publishedVersion: a.publishedVersion, status: a.status }
    const patch = await api('PATCH', `/admin-api/api/business-agents/${a.id}`, { pluginIds: [...ids, pluginId] }, at)
    if (patch.status >= 300) throw new Error(`agent patch failed for ${a.key}: HTTP ${patch.status} ${detailOf(patch).slice(0, 500)}`)
    const pub = await api('POST', `/admin-api/api/business-agents/${a.id}/publish`, {}, at)
    log('publish', a.key, ':', pub.status, JSON.stringify(pub.json).slice(0, 160))
    if (pub.status >= 300) throw new Error(`agent publish failed for ${a.key}: HTTP ${pub.status} ${detailOf(pub).slice(0, 500)}`)
    const got = await api('GET', `/admin-api/api/business-agents/${a.id}`, undefined, at)
    const gd = unwrapAgent(got.json)
    const rec = {
      id: a.id, key: a.key, name: a.name,
      before,
      after: { pluginIds: gd.pluginIds, publishedVersion: gd.publishedVersion, status: gd.status },
    }
    out.agentsUpdated.push(rec)
    log('bound', a.key, JSON.stringify(rec.after), 'before pv=', before.publishedVersion)
    if (!Array.isArray(gd.pluginIds) || !gd.pluginIds.includes(pluginId) || !ids.every((x) => gd.pluginIds.includes(x))) {
      throw new Error('pluginIds verify failed for ' + a.key + ': ' + JSON.stringify(gd.pluginIds))
    }
  }

  // final snapshot of all active agents after the run
  const after = await api('GET', '/admin-api/api/business-agents', undefined, at)
  const rows = listOf(after.json).filter((a) => a && a.status === 'active')
  out.activeAgents = rows.map((a) => ({
    id: a.id, key: a.key, name: a.name, publishedVersion: a.publishedVersion,
    pluginIds: a.pluginIds || [],
    seesWebTools: (a.pluginIds || []).length === 0 || (a.pluginIds || []).includes(pluginId) || a.key === AGENT_KEY,
  }))
  return rows
}

// ---------------------------------------------------------------------------
async function main() {
  const tokens = JSON.parse(fs.readFileSync(TOKENS_PATH, 'utf8').replace(/^\uFEFF/, ''))
  const at = tokens.adminToken
  const ut = tokens.userToken
  if (!at || !ut) throw new Error('tokens.json must contain adminToken and userToken')

  const health = await ensureBridge()
  if (!health.ocr || health.ocr.available !== true) {
    log('WARN: OCR engine not available in the bridge; ocr_image will return ok:false until the venv is installed')
  }
  save()

  const plugin = await installPlugin(at)
  save()

  const gd = await ensureScout(at, plugin.id)
  save()

  await bindExistingAgents(at, plugin.id, gd.id)
  save()

  out.ok = true
  out.finishedAt = new Date().toISOString()
  log('SETUP OK plugin=' + plugin.id + ' (' + plugin.name + '@' + plugin.version + ', availability=' +
    (plugin.availability && plugin.availability.status) + ') agent=' + AGENT_KEY +
    ' pv=' + out.agent.publishedVersion + ' bound=' + out.agentsUpdated.map((x) => x.key).join(',') +
    ' bridge=' + (out.bridge && out.bridge.port))
}

let exitCode = 0
try {
  await main()
} catch (err) {
  exitCode = 1
  out.ok = false
  out.error = String((err && err.stack) || err)
  console.error('SETUP ERROR', out.error)
  console.error('see', SETUP_LOG)
  out.finishedAt = new Date().toISOString()
} finally {
  try {
    save()
    fs.appendFileSync(SETUP_LOG, (out.ok ? '' : 'SETUP FAILED ' + (out.error || '') + '\n'), 'utf8')
  } catch (err) {
    console.error('failed to write setup result:', err)
  }
  process.exit(exitCode)
}
