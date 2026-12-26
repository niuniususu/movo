// T-0105c（GitHub #20）· 沙箱执行器 `sandbox_exec` + 数据分析员 `data-analyst` 一键配置。
//
// 做什么：
//   1) 确认宿主机沙箱桥（scripts/sandbox-exec/bridge.py，默认 127.0.0.1:17897）健康；不可达则后台自启（日志进证据目录）；
//   2) 探测运行中的 chat-api 是否已加载 T-0105c 的 restricted 可见性门：
//        docker exec movo-chat-api-1 python -c "…检查 ToolProfileDefinition.restricted 与 compiler 源码…"
//      **门未加载时把工具保持 disabled（安全 staging）**——旧 compiler 不认 restricted，一旦 active 会让所有
//      空 allowlist 的 Agent 都看到它。重建 chat-api 并重启后再跑一次本脚本会自动启用并验证；
//   3) 经 admin-api 创建/更新 external HTTP 工具 `sandbox_exec`（POST/PUT /api/tools，config.restricted=true，
//      url=http://host.docker.internal:17897/exec），按门状态 PATCH status；
//   4) 计算编译名 askai_http_sandbox_exec_<sha10>，创建/更新并发布 Agent `data-analyst`：
//      toolAllowlist 只含编译名（并保留它已有的其它 allowlist 条目；不覆盖 pluginIds）；
//   5) 读回断言：工具 config.restricted、编译名、Agent publishedVersion / allowlist / instructions / pluginIds 未变；
//      且其它 Agent 的 toolAllowlist 没有任何 sandbox 编译名（数据层「未授权不可见」）；
//   6) 调 verify-profile.mjs（docker exec 进 chat-api，用真实 compiler 编译）：active 模式断言 data-analyst 含
//      sandbox_exec、其它 Agent（含空 allowlist）与非 Agent 都不含；staged 模式断言当前谁都看不到；
//   7) 把结果写到 scripts/sandbox-exec/dist/setup.json 与 <证据目录>/setup.json（不含 token）。
//
// 运行：
//   node scripts/sandbox-exec/setup.mjs
// 环境变量：
//   MOVO_BASE_URL                    默认 http://localhost:3000
//   MOVO_TOKENS                      默认 D:/movo-poc/poc/tokens.json（adminToken）
//   MOVO_SANDBOX_EXEC_LOCAL_URL      桥的宿主机地址，默认 http://127.0.0.1:17897
//   MOVO_SANDBOX_EXEC_PUBLIC_URL     工具 config.url 的 host 视角，默认 http://host.docker.internal:17897
//   MOVO_SANDBOX_EXEC_EVIDENCE       证据目录，默认 D:/movo-poc/poc/t105-evidence
//   MOVO_SANDBOX_EXEC_BRIDGE_LOG     桥日志，默认 <证据目录>/sandbox-bridge.log
//   MOVO_SANDBOX_EXEC_PYTHON         启动桥用的 python（默认自动挑）
//   MOVO_SANDBOX_EXEC_CHAT_CONTAINER chat-api 容器名，默认 movo-chat-api-1
//   MOVO_SANDBOX_EXEC_ASSUME_GATE=1  仅当 docker 探测不可用且你已确认新镜像已生效时，才跳过门探测（有风险）
//   MOVO_SANDBOX_EXEC_FORCE_ACTIVE=1 仅当门已加载但想忽略桥降级时强制 active（不推荐；会记录 warning）
//   MOVO_SANDBOX_EXEC_SETUP_OUT      结果输出，默认 scripts/sandbox-exec/dist/setup.json
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { spawn, spawnSync } from 'node:child_process'
import {
  AGENT_KEY, AGENT_NAME, AGENT_DESC, TOOL_NAME, DEFAULT_BRIDGE_PUBLIC_URL,
  compiledToolName, toolDefinition, buildAgentConfig, buildAgentPatch, isSandboxToolName,
} from './agent-config.mjs'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const BASE = (process.env.MOVO_BASE_URL || 'http://localhost:3000').replace(/\/+$/, '')
const TOKENS_PATH = process.env.MOVO_TOKENS || 'D:/movo-poc/poc/tokens.json'
const EVIDENCE_DIR = process.env.MOVO_SANDBOX_EXEC_EVIDENCE || 'D:/movo-poc/poc/t105-evidence'
const BRIDGE_LOCAL = (process.env.MOVO_SANDBOX_EXEC_LOCAL_URL || 'http://127.0.0.1:17897').replace(/\/+$/, '')
const BRIDGE_PUBLIC = (process.env.MOVO_SANDBOX_EXEC_PUBLIC_URL || DEFAULT_BRIDGE_PUBLIC_URL).replace(/\/+$/, '')
const BRIDGE_LOG = process.env.MOVO_SANDBOX_EXEC_BRIDGE_LOG || path.join(EVIDENCE_DIR, 'sandbox-bridge.log')
const CHAT_CONTAINER = process.env.MOVO_SANDBOX_EXEC_CHAT_CONTAINER || 'movo-chat-api-1'
const OUT_PATH = process.env.MOVO_SANDBOX_EXEC_SETUP_OUT || path.join(HERE, 'dist', 'setup.json')
const ASSUME_GATE = process.env.MOVO_SANDBOX_EXEC_ASSUME_GATE === '1'
const FORCE_ACTIVE = process.env.MOVO_SANDBOX_EXEC_FORCE_ACTIVE === '1'
const HEALTH_ATTEMPTS = Math.max(1, Number(process.env.MOVO_SANDBOX_EXEC_HEALTH_ATTEMPTS || 16))

const out = {
  ok: false,
  startedAt: new Date().toISOString(),
  base: BASE,
  toolName: TOOL_NAME,
  bridge: null,
  gate: null,
  tool: null,
  agentBefore: null,
  agent: null,
  checks: {},
  warnings: [],
  compileVerify: null,
  staged: false,
  steps: [],
  error: null,
}
const log = (...args) => {
  const line = args.map((x) => (typeof x === 'string' ? x : JSON.stringify(x))).join(' ')
  console.log(line)
  out.steps.push(line)
}
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))
function assert(condition, message) { if (!condition) throw new Error(message) }
function pushCheck(name, ok, detail) {
  out.checks[name] = { ok: Boolean(ok), detail: detail === undefined ? '' : detail }
  if (!ok) throw new Error(`check failed: ${name}${detail !== undefined ? ' — ' + JSON.stringify(detail).slice(0, 700) : ''}`)
}
function warn(message) { out.warnings.push(message); log('WARN:', message) }

function writeOut() {
  out.finishedAt = new Date().toISOString()
  const json = JSON.stringify(out, null, 2) + '\n'
  for (const target of [OUT_PATH, path.join(EVIDENCE_DIR, 'setup.json')]) {
    try {
      fs.mkdirSync(path.dirname(target), { recursive: true })
      fs.writeFileSync(target, json, 'utf8')
    } catch (err) {
      console.error(`write ${target} failed: ${String((err && err.message) || err)}`)
    }
  }
}

function readTokens() {
  const raw = fs.readFileSync(TOKENS_PATH, 'utf8').replace(/^\uFEFF/, '')
  const t = JSON.parse(raw)
  const adminToken = t.adminToken || t.admin_token
  const tenantId = t.mainId || (t.adminProfile && t.adminProfile.mainId) || ''
  const userId = (t.userProfile && t.userProfile.userId) || t.userId || ''
  assert(adminToken, 'tokens.json 里没有 adminToken')
  return { adminToken, tenantId, userId }
}

async function api(method, p, body, token) {
  const headers = { Accept: 'application/json' }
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
        log(`api GET ${p} HTTP ${res.status}; retry ${attempt}/2`)
        await sleep(1000)
        continue
      }
      return { status: res.status, json, text }
    } catch (err) {
      lastError = err
      if (retryable && attempt < 3) { await sleep(1000); continue }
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

// ---------------------------------------------------------------------------
// 1. bridge health (+ autostart)
// ---------------------------------------------------------------------------
async function readHealth() {
  try {
    const res = await fetch(BRIDGE_LOCAL + '/health', { signal: AbortSignal.timeout(3000), headers: { Accept: 'application/json' } })
    if (res.status !== 200) return null
    const body = await res.json()
    return body && body.ok === true ? body : null
  } catch { return null }
}
function pickPython() {
  const candidates = [
    process.env.MOVO_SANDBOX_EXEC_PYTHON,
    'C:/Users/28680/AppData/Local/Programs/Python/Python312/python.exe',
    path.join(HERE, '..', 'web-infra', '.venv', 'Scripts', 'python.exe'),
    'python',
    'python3',
  ].filter(Boolean)
  for (const candidate of candidates) {
    if (path.isAbsolute(candidate) && !fs.existsSync(candidate)) continue
    try {
      const probe = spawnSync(candidate, ['--version'], { encoding: 'utf8', timeout: 10000 })
      if (probe.status === 0) return { python: candidate, version: String(probe.stdout || probe.stderr || '').trim() }
    } catch { /* try next */ }
  }
  throw new Error('找不到可用于启动 bridge.py 的 python；设置 MOVO_SANDBOX_EXEC_PYTHON')
}
async function ensureBridge() {
  let health = await readHealth()
  let started = false
  if (!health) {
    fs.mkdirSync(EVIDENCE_DIR, { recursive: true })
    const { python, version } = pickPython()
    log(`bridge not running; starting with ${python} (${version}) → log ${BRIDGE_LOG}`)
    const fd = fs.openSync(BRIDGE_LOG, 'a')
    const child = spawn(python, [path.join(HERE, 'bridge.py')], {
      detached: true, windowsHide: true, stdio: ['ignore', fd, fd],
      cwd: HERE, env: { ...process.env, MOVO_SANDBOX_EXEC_PORT: String(new URL(BRIDGE_LOCAL).port || 17897) },
    })
    child.unref()
    started = true
    for (let attempt = 1; attempt <= HEALTH_ATTEMPTS; attempt += 1) {
      await sleep(500)
      health = await readHealth()
      if (health) break
      if (attempt === HEALTH_ATTEMPTS) {
        let tail = ''
        try { tail = fs.readFileSync(BRIDGE_LOG, 'utf8').slice(-1200) } catch { /* ignore */ }
        throw new Error(`bridge 自启后仍不可达（${BRIDGE_LOCAL}/health）；日志尾部：${tail}`)
      }
    }
  } else {
    log('bridge already healthy:', JSON.stringify({ pid: health.pid, executor: health.executor, quotas: health.quotas }).slice(0, 300))
  }
  assert(health && health.service === 'movo-sandbox-exec', 'health.service 不是 movo-sandbox-exec: ' + JSON.stringify(health).slice(0, 300))
  assert(health.ok === true, 'bridge health.ok != true')
  out.bridge = {
    url: BRIDGE_LOCAL, publicUrl: BRIDGE_PUBLIC, startedBySetup: started, logPath: BRIDGE_LOG,
    pid: health.pid ?? null, port: health.port, bind: health.bind, service: health.service,
    version: health.version, executor: health.executor, isolation: health.isolation, degraded: health.degraded,
    engine: health.engine, quotas: health.quotas, limits: health.limits, startedAt: health.started_at,
  }
  pushCheck('bridgeHealth', health.executor === 'docker' && health.isolation === 'docker' && health.degraded === false,
    { executor: health.executor, isolation: health.isolation, degraded: health.degraded })
}

// ---------------------------------------------------------------------------
// 2. detect whether the running chat-api already carries the restricted gate
// ---------------------------------------------------------------------------
function probeGate() {
  const probe = [
    'import inspect',
    'try:',
    '    from app.dsh_runtime.profile.tools import ToolProfileDefinition as D',
    '    from app.dsh_runtime.profile.compiler import ModelProfileCompiler as C',
    "    fields = getattr(D, 'model_fields', {})",
    '    src = inspect.getsource(C._apply_agent_tool_policy)',
    "    ok = ('restricted' in fields) and ('restricted' in src)",
    "    print('SANDBOX_GATE=' + ('loaded' if ok else 'missing'))",
    'except Exception as exc:',
    "    print('SANDBOX_GATE=error ' + type(exc).__name__ + ': ' + str(exc)[:300])",
  ].join('\n')
  const r = spawnSync('docker', ['exec', '-w', '/app', CHAT_CONTAINER, 'python', '-c', probe], { encoding: 'utf8', timeout: 30000 })
  const stdout = String(r.stdout || '').trim()
  const stderr = String(r.stderr || '').trim()
  const loaded = /SANDBOX_GATE=loaded/.test(stdout)
  return {
    container: CHAT_CONTAINER,
    loaded,
    assumeGate: ASSUME_GATE,
    stdout: stdout.slice(-500),
    stderr: stderr.slice(-500),
    dockerStatus: r.status,
    dockerError: r.error ? String(r.error.message || r.error) : null,
  }
}

// ---------------------------------------------------------------------------
// 3. external HTTP tool
// ---------------------------------------------------------------------------
async function upsertTool(token, desiredStatus) {
  const def = toolDefinition(BRIDGE_PUBLIC)
  const listed = await api('GET', '/admin-api/api/tools', undefined, token)
  assert(listed.status === 200, 'list tools failed: HTTP ' + listed.status + ' ' + detailOf(listed).slice(0, 300))
  const rows = listOf(listed.json)
  const sameName = rows.filter((t) => t && t.name === TOOL_NAME)
  assert(sameName.filter((t) => String(t.type || 'http') === 'http').length <= 1, '存在多个同名 HTTP 工具 sandbox_exec')
  const found = sameName.find((t) => String(t.type || 'http') === 'http')
  const putDef = { ...def, status: desiredStatus }
  let res
  let action
  if (found) { res = await api('PUT', `/admin-api/api/tools/${encodeURIComponent(found.id)}`, putDef, token); action = 'updated' }
  else { res = await api('POST', '/admin-api/api/tools', def, token); action = 'created' }
  if (res.status >= 300) throw new Error(`tool ${TOOL_NAME} ${action} failed: HTTP ${res.status} ${detailOf(res).slice(0, 600)}`)
  let doc = res.json && typeof res.json === 'object' ? res.json : {}
  assert(doc && doc.id, `tool ${TOOL_NAME} response has no id`)
  if (String(doc.status || '') !== desiredStatus) {
    const patched = await api('PATCH', `/admin-api/api/tools/${encodeURIComponent(doc.id)}`, { status: desiredStatus }, token)
    if (patched.status >= 300) throw new Error(`tool ${TOOL_NAME} status→${desiredStatus} failed: HTTP ${patched.status} ${detailOf(patched).slice(0, 600)}`)
    doc = patched.json
  }
  const compiled = compiledToolName(doc.id, def.name)
  const again = await api('GET', '/admin-api/api/tools', undefined, token)
  const row = listOf(again.json).find((t) => t && t.id === doc.id)
  assert(row, 'tool read-back missing ' + doc.id)
  pushCheck('toolRestrictedFlag', row.config && row.config.restricted === true, row.config && row.config.restricted)
  pushCheck('toolStatus', row.status === desiredStatus, { status: row.status, desiredStatus })
  pushCheck('toolUrl', row.config && row.config.url === `${BRIDGE_PUBLIC}/exec`, row.config && row.config.url)
  pushCheck('toolMethodPost', row.config && String(row.config.method || '').toUpperCase() === 'POST', row.config && row.config.method)
  const schema = Array.isArray(row.config && row.config.inputSchema) ? row.config.inputSchema : []
  const byName = Object.fromEntries(schema.map((s) => [s.name, s]))
  pushCheck('toolInputSchema',
    Boolean(byName.code && byName.language && byName.code.required === true && byName.language.required === true
      && byName.stdin && byName.timeout_seconds),
    schema.map((s) => `${s.name}:${s.type}:${s.required ? 'required' : 'optional'}`))
  out.tool = {
    id: row.id, name: row.name, type: row.type, status: row.status, action,
    compiledName: compiled, url: row.config.url, method: row.config.method,
    restricted: row.config.restricted === true, timeoutSeconds: row.config.timeoutSeconds,
    inputSchema: schema.map((s) => ({ name: s.name, type: s.type, required: Boolean(s.required) })),
    toolCountWithSameName: sameName.length, version: row.updatedAt || row.updated_at || null,
  }
  log(`tool ${action}: id=${row.id} status=${row.status} restricted=${row.config.restricted} compiled=${compiled}`)
}

// ---------------------------------------------------------------------------
// 4. agent
// ---------------------------------------------------------------------------
async function upsertAgent(token, compiledName) {
  const instructionsTemplate = fs.readFileSync(path.join(HERE, 'instructions.md'), 'utf8')
  const list = await api('GET', '/admin-api/api/business-agents', undefined, token)
  assert(list.status === 200, 'list agents failed: HTTP ' + list.status + ' ' + detailOf(list).slice(0, 300))
  const agents = listOf(list.json)
  const existing = agents.find((a) => a && a.key === AGENT_KEY)
  out.agentBefore = existing
    ? { id: existing.id, status: existing.status, publishedVersion: existing.publishedVersion,
        toolAllowlist: existing.toolAllowlist || [], pluginIds: existing.pluginIds || [] }
    : null
  let res
  if (existing) {
    const patch = buildAgentPatch({
      existingAllowlist: existing.toolAllowlist || [], compiledName, instructionsTemplate,
    })
    res = await api('PATCH', `/admin-api/api/business-agents/${encodeURIComponent(existing.id)}`, patch, token)
  } else {
    res = await api('POST', '/admin-api/api/business-agents', buildAgentConfig({ compiledName, instructionsTemplate }), token)
  }
  if (res.status >= 300) throw new Error(`agent ${AGENT_KEY} save failed: HTTP ${res.status} ${detailOf(res).slice(0, 1000)}`)
  const saved = unwrapAgent(res.json)
  const aid = saved.id || (existing && existing.id)
  assert(aid, 'agent id missing after save')
  out.agentAction = existing ? 'updated' : 'created'

  const pub = await api('POST', `/admin-api/api/business-agents/${encodeURIComponent(aid)}/publish`, {}, token)
  if (pub.status >= 300) throw new Error(`agent publish failed: HTTP ${pub.status} ${detailOf(pub).slice(0, 1200)}`)

  const got = await api('GET', `/admin-api/api/business-agents/${encodeURIComponent(aid)}`, undefined, token)
  assert(got.status === 200, 'agent read-back failed: HTTP ' + got.status)
  const gd = unwrapAgent(got.json)
  const allow = Array.isArray(gd.toolAllowlist) ? gd.toolAllowlist : []
  const beforeAllow = (existing && existing.toolAllowlist) || []

  out.agent = {
    id: aid, key: gd.key, name: gd.name, description: gd.description, status: gd.status,
    publishedVersion: gd.publishedVersion, toolAllowlist: allow, pluginIds: gd.pluginIds || [],
    instructionsChars: String(gd.instructions || '').length, compiledName,
    before: out.agentBefore,
  }
  pushCheck('agentPublished', gd.status === 'active' && Number(gd.publishedVersion) >= 1,
    { id: aid, status: gd.status, publishedVersion: gd.publishedVersion })
  pushCheck('agentIdentity', gd.key === AGENT_KEY && gd.name === AGENT_NAME && gd.description === AGENT_DESC,
    { key: gd.key, name: gd.name })
  pushCheck('agentAllowlistHasCompiled', allow.includes(compiledName), allow)
  pushCheck('agentAllowlistNoStaleSandbox', allow.filter(isSandboxToolName).join(',') === compiledName,
    allow.filter(isSandboxToolName))
  const missingKept = beforeAllow.filter((n) => typeof n === 'string' && n && !isSandboxToolName(n) && !allow.includes(n))
  pushCheck('agentAllowlistKeptExisting', missingKept.length === 0, missingKept)
  pushCheck('agentInstructionsCompiledName', String(gd.instructions || '').includes(compiledName)
    && !/\{\{[A-Z_]+\}\}/.test(String(gd.instructions || '')), { chars: String(gd.instructions || '').length })
  const pluginUnchanged = existing
    ? JSON.stringify([...(existing.pluginIds || [])].sort()) === JSON.stringify([...(gd.pluginIds || [])].sort())
    : Array.isArray(gd.pluginIds) && gd.pluginIds.length === 0
  pushCheck('agentPluginIdsUntouched', pluginUnchanged, { before: (existing && existing.pluginIds) || [], after: gd.pluginIds })
  log('agent published:', JSON.stringify({ id: aid, key: gd.key, status: gd.status, publishedVersion: gd.publishedVersion, allowlist: allow, pluginIds: gd.pluginIds || [] }).slice(0, 600))

  // Data-layer "unauthorized agents don't reference the sandbox tool".
  const afterList = await api('GET', '/admin-api/api/business-agents', undefined, token)
  const afterAgents = listOf(afterList.json)
  const leaked = afterAgents.filter((a) => a && a.key !== AGENT_KEY
    && (a.toolAllowlist || []).some((n) => n === TOOL_NAME || isSandboxToolName(n) || n === compiledName))
    .map((a) => ({ key: a.key, toolAllowlist: a.toolAllowlist }))
  pushCheck('unauthorizedAgentsHaveNoSandboxInAllowlist', leaked.length === 0, leaked)
  out.unauthorizedAgents = {
    count: afterAgents.filter((a) => a && a.key !== AGENT_KEY).length,
    withSandboxInAllowlist: leaked.map((x) => x.key),
    emptyAllowlistAgents: afterAgents.filter((a) => a && a.key !== AGENT_KEY && !(a.toolAllowlist || []).length).map((a) => a.key),
  }
  return { compiledName, aid }
}

// ---------------------------------------------------------------------------
// 5. real compiler verification (docker exec into chat-api, new profile code)
// ---------------------------------------------------------------------------
function runCompileVerify(mode, compiledName, tokens) {
  const scriptPath = path.join(HERE, 'verify-profile.mjs')
  const r = spawnSync(process.execPath, [scriptPath, '--mode', mode, '--container', CHAT_CONTAINER, '--expect', compiledName],
    { encoding: 'utf8', timeout: 180000, env: { ...process.env, MOVO_TOKENS: TOKENS_PATH, MOVO_BASE_URL: BASE } })
  let parsed = null
  try { parsed = JSON.parse(String(r.stdout || '').trim().split('\n').pop()) } catch { /* keep raw */ }
  return {
    mode, status: r.status, error: r.error ? String(r.error.message || r.error) : null,
    result: parsed, stdoutTail: String(r.stdout || '').slice(-2500), stderrTail: String(r.stderr || '').slice(-2500),
  }
}

async function main() {
  fs.mkdirSync(EVIDENCE_DIR, { recursive: true })
  fs.mkdirSync(path.dirname(OUT_PATH), { recursive: true })
  const tokens = readTokens()
  log(`setup ${AGENT_KEY} on ${BASE} (tenant=${tokens.tenantId}, user=${tokens.userId})`)

  await ensureBridge()

  out.gate = probeGate()
  if (ASSUME_GATE) warn('MOVO_SANDBOX_EXEC_ASSUME_GATE=1：跳过运行中 chat-api 的 restricted 门探测，由操作者承担风险')
  const gateLoaded = out.gate.loaded || ASSUME_GATE
  log('restricted gate:', JSON.stringify({ loaded: out.gate.loaded, assumed: ASSUME_GATE, container: out.gate.container, dockerStatus: out.gate.dockerStatus }))

  const dockerIsolation = out.bridge.executor === 'docker' && out.bridge.isolation === 'docker' && out.bridge.degraded === false
  let toolActive = gateLoaded && dockerIsolation
  if (FORCE_ACTIVE) { warn('MOVO_SANDBOX_EXEC_FORCE_ACTIVE=1：忽略门/隔离探测结果，强制 active'); toolActive = true }
  out.staged = !toolActive

  if (!gateLoaded) {
    warn('运行中的 chat-api 还没有 T-0105c 的 restricted 可见性门（ToolProfileDefinition.restricted / compiler._apply_agent_tool_policy）。'
      + '为避免旧 compiler 把 sandbox_exec 暴露给所有空 allowlist 的 Agent，本次工具保持 disabled；'
      + '请 lead 重建并重启 chat-api 后重跑本脚本（会自动激活并复验）。')
  }
  if (!dockerIsolation) {
    warn(`bridge 未处于 Docker 隔离（executor=${out.bridge.executor}, degraded=${out.bridge.degraded}）；工具保持 disabled。`)
  }
  const desiredStatus = toolActive ? 'active' : 'disabled'

  await upsertTool(tokens.adminToken, desiredStatus)
  const { compiledName, aid } = await upsertAgent(tokens.adminToken, out.tool.compiledName)

  // Real compiler verification via a short-lived script inside chat-api.
  const mode = toolActive ? 'active' : 'staged'
  out.compileVerify = runCompileVerify(mode, compiledName, tokens)
  log('compile verify:', JSON.stringify({ mode, status: out.compileVerify.status, ok: out.compileVerify.result && out.compileVerify.result.ok }).slice(0, 300))
  if (out.compileVerify.status === 0 && out.compileVerify.result && out.compileVerify.result.ok) {
    out.checks.compileVerify = { ok: true, detail: out.compileVerify.result.summary }
  } else {
    // 编译验证失败不默默通过：记下原始输出（可能是旧镜像/依赖问题），并在错误里显著标出。
    out.checks.compileVerify = { ok: false, detail: out.compileVerify.result || out.compileVerify.stderrTail.slice(-800) }
    throw new Error(`compile verify (${mode}) failed: ${out.compileVerify.stderrTail.slice(-600) || out.compileVerify.stdoutTail.slice(-600)}`)
  }

  out.ok = true
  log('SETUP OK', JSON.stringify({ staged: out.staged, toolStatus: out.tool.status, agent: aid, publishedVersion: out.agent.publishedVersion, allowlist: out.agent.toolAllowlist }).slice(0, 600))
  if (out.staged) {
    log('STAGED: sandbox_exec 已注册但 disabled（等 chat-api 重建加载 restricted 门后再跑 setup.mjs 激活）。')
  }
}

main().catch((err) => {
  out.ok = false
  out.error = String((err && err.stack) || err).slice(0, 4000)
  console.error('SETUP FAILED:', out.error)
  process.exitCode = 1
}).finally(() => {
  writeOut()
  console.log(`results: ${OUT_PATH} , ${path.join(EVIDENCE_DIR, 'setup.json')}`)
})
