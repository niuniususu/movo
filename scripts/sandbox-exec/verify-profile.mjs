// T-0105c · 真实 compiler 验证包装器。
//
// 把 verify-profile.py 用 `docker cp` 放进运行中的 chat-api 容器，在容器内
// `docker exec -w /app python /tmp/movo-sandbox-verify-profile.py` 跑：
//   active 模式：data-analyst 的编译后 profile 必须包含 sandbox_exec 编译名；
//                其它所有 active Agent（含空 allowlist 的）与非 Agent 聊天都不得包含。
//   staged 模式：工具还在 disabled 时，所有人都不得包含（当前旧镜像下的安全暂存态）。
//
// 用法：
//   node scripts/sandbox-exec/verify-profile.mjs --mode active
//   node scripts/sandbox-exec/verify-profile.mjs --mode staged --container movo-chat-api-1
// 不给 --expect 时从 admin-api 的 sandbox_exec 工具行 id 计算编译名。
// 输出最后一行是 JSON 结果；退出码 0 = 全部断言通过。
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { spawnSync } from 'node:child_process'
import { compiledToolName, TOOL_NAME } from './agent-config.mjs'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const BASE = (process.env.MOVO_BASE_URL || 'http://localhost:3000').replace(/\/+$/, '')
const TOKENS_PATH = process.env.MOVO_TOKENS || 'D:/movo-poc/poc/tokens.json'

function arg(name, fallback = '') {
  const i = process.argv.indexOf('--' + name)
  return i >= 0 && process.argv[i + 1] && !process.argv[i + 1].startsWith('--') ? process.argv[i + 1] : fallback
}
const MODE = arg('mode', process.env.MOVO_SANDBOX_EXEC_VERIFY_MODE || 'active')
const CONTAINER = arg('container', process.env.MOVO_SANDBOX_EXEC_CHAT_CONTAINER || 'movo-chat-api-1')
const AGENT = arg('agent', 'data-analyst')
let EXPECT = arg('expect', process.env.MOVO_SANDBOX_EXEC_COMPILED_NAME || '')

const tokens = JSON.parse(fs.readFileSync(TOKENS_PATH, 'utf8').replace(/^\uFEFF/, ''))
const adminToken = tokens.adminToken
const tenant = tokens.mainId || (tokens.adminProfile && tokens.adminProfile.mainId) || ''
const user = (tokens.userProfile && tokens.userProfile.userId) || tokens.userId || ''
if (!adminToken || !tenant) throw new Error('tokens.json 缺少 adminToken/mainId')

async function resolveExpect() {
  if (EXPECT) return EXPECT
  const res = await fetch(BASE + '/admin-api/api/tools', { headers: { Accept: 'application/json', Authorization: 'Bearer ' + adminToken } })
  if (!res.ok) throw new Error('list tools HTTP ' + res.status)
  const rows = await res.json()
  const row = (Array.isArray(rows) ? rows : []).find((t) => t && t.name === TOOL_NAME && String(t.type || 'http') === 'http')
  if (!row) throw new Error('admin-api 里没有 sandbox_exec 工具行；请先运行 setup.mjs')
  return compiledToolName(row.id, TOOL_NAME)
}

let result = { ok: false, error: null }
let exitCode = 1
let checks = []
try {
  EXPECT = await resolveExpect()
  const remote = '/tmp/movo-sandbox-verify-profile.py'
  const cp = spawnSync('docker', ['cp', path.join(HERE, 'verify-profile.py'), `${CONTAINER}:${remote}`], { encoding: 'utf8', timeout: 30000 })
  if (cp.status !== 0) throw new Error('docker cp failed: ' + String(cp.stderr || cp.error || '').slice(-500))
  let run
  try {
    run = spawnSync('docker', [
      'exec', '-w', '/app',
      '-e', `MOVO_VERIFY_TENANT=${tenant}`,
      '-e', `MOVO_VERIFY_USER=${user}`,
      '-e', `MOVO_VERIFY_MODE=${MODE}`,
      '-e', `MOVO_VERIFY_EXPECT=${EXPECT}`,
      '-e', `MOVO_VERIFY_AGENT=${AGENT}`,
      CONTAINER, 'python', remote,
    ], { encoding: 'utf8', timeout: 240000, maxBuffer: 16 * 1024 * 1024 })
  } finally {
    spawnSync('docker', ['exec', CONTAINER, 'rm', '-f', remote], { encoding: 'utf8', timeout: 15000 })
  }
  const lines = String(run.stdout || '').split(/\r?\n/).map((l) => l.trim()).filter(Boolean)
  const marker = lines.filter((l) => l.startsWith('VERIFY_RESULT=')).pop()
  if (!marker) {
    throw new Error('verify-profile.py 没有输出 VERIFY_RESULT；stderr 尾部：' + String(run.stderr || '').slice(-1500))
  }
  let parsed
  try { parsed = JSON.parse(marker.slice('VERIFY_RESULT='.length)) } catch (e) { throw new Error('VERIFY_RESULT 不是合法 JSON: ' + String(e).slice(0, 200)) }
  checks = parsed.checks || []
  const ok = parsed.ok === true && run.status === 0
  result = {
    ok,
    mode: MODE,
    container: CONTAINER,
    agent: AGENT,
    expect: EXPECT,
    rawSandboxNames: parsed.details && parsed.details.rawSandboxNames,
    restrictedToolNames: parsed.details && parsed.details.restrictedToolNames,
    dataAnalyst: parsed.details && parsed.details.dataAnalyst,
    snapshots: parsed.details && parsed.details.snapshots,
    checks,
    summary: checks.map((c) => `${c.ok ? 'PASS' : 'FAIL'} ${c.name}`).join(' | '),
    checksFailed: checks.filter((c) => !c.ok).length,
    stderrTail: String(run.stderr || '').slice(-800),
  }
  exitCode = ok ? 0 : 1
  if (!ok) result.error = checks.filter((c) => !c.ok).map((c) => `${c.name}: ${JSON.stringify(c.detail)}`).join('; ').slice(0, 2000)
} catch (err) {
  result = { ...result, ok: false, mode: MODE, container: CONTAINER, agent: AGENT, expect: EXPECT, error: String((err && err.message) || err).slice(0, 2000) }
  exitCode = 1
}
console.log(JSON.stringify(result))
process.exit(exitCode)
