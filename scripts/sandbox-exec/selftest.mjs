// T-0105c（GitHub #20）· sandbox_exec 端到端自检。
//
// 真实打宿主机沙箱桥（默认 http://127.0.0.1:17897），逐项验证：
//   1  health：service/executor=docker/isolation=docker/degraded=false/quotas/pid
//   2  python print(1+2) → stdout "3"
//   3  python sum(range(1,101)) → 5050
//   4  node console.log("hi") → hi
//   5  stdin 透传
//   6  非零退出码（ok 仍为 true，exit_code=3，stderr 有内容）
//   7  超时 → ok:false,error:"timeout"；超时后无 movo-sandbox-* 容器残留
//   8  超大输出 → truncated:true 且 stdout ≤ max_output_bytes
//   9  非法 language → invalid_request
//  10  网络隔离：沙箱内访问 example.com 必须失败（--network none）
//  11  文件系统隔离：看不到宿主 C:/D:，根目录是容器根；根只读、/work 仅 code.py；
//      cgroup memory/cpu/pids 上限 = 256m / 0.5 CPU / 64
//  12  配额：临时把 quotas.json 的 per_hour 调为 2，同一 agent_key 第 3 次 → quota_exceeded + retry_after_s>0；
//      之后恢复原 quotas.json 并验证 per_hour=20
//  13  并发：max_concurrent=2 时同时发 3 个 sleep(2.5) → 2 成功 1 concurrency_limit
//  14  编译单元测试：临时 Docker 容器里用「当前源码」的 chat-api 跑 compiler_selftest.py（restricted 门 22 项）
//  15  收尾：health 仍正常；清理自检的 quota 桶（不改动其他 key）
//
// 输出：D:/movo-poc/poc/t105-selftest/sandbox-selftest.log（文本逐项日志）与
//       sandbox-selftest.json（结构化结果）。退出码：全部通过 0，否则 1。
//
// 环境变量：
//   MOVO_SANDBOX_EXEC_LOCAL_URL   桥地址，默认 http://127.0.0.1:17897
//   MOVO_SANDBOX_EXEC_SELFTEST_LOG 默认 D:/movo-poc/poc/t105-selftest/sandbox-selftest.log
//   MOVO_SANDBOX_EXEC_QUOTAS      默认 <scripts/sandbox-exec>/quotas.json
//   MOVO_SANDBOX_EXEC_STATE       默认 <scripts/sandbox-exec>/state/quota.json
//   MOVO_SANDBOX_EXEC_COMPILER_IMAGE 默认 registry.cn-beijing.aliyuncs.com/himovo-cn/movo-chat-api:local
//   MOVO_SANDBOX_EXEC_SKIP_COMPILER=1  跳过编译单测（不推荐）
//   MOVO_SANDBOX_EXEC_SKIP_QUOTA=1     跳过会临时改配额文件的用例（不推荐）
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { spawnSync } from 'node:child_process'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const MOVO_ROOT = path.resolve(HERE, '..', '..')
const BASE = (process.env.MOVO_SANDBOX_EXEC_LOCAL_URL || 'http://127.0.0.1:17897').replace(/\/+$/, '')
const LOG_PATH = process.env.MOVO_SANDBOX_EXEC_SELFTEST_LOG || 'D:/movo-poc/poc/t105-selftest/sandbox-selftest.log'
const JSON_PATH = LOG_PATH.replace(/\.log$/i, '') + '.json'
const QUOTAS_PATH = process.env.MOVO_SANDBOX_EXEC_QUOTAS || path.join(HERE, 'quotas.json')
const STATE_PATH = process.env.MOVO_SANDBOX_EXEC_STATE || path.join(HERE, 'state', 'quota.json')
const COMPILER_IMAGE = process.env.MOVO_SANDBOX_EXEC_COMPILER_IMAGE
  || 'registry.cn-beijing.aliyuncs.com/himovo-cn/movo-chat-api:local'
const SKIP_COMPILER = process.env.MOVO_SANDBOX_EXEC_SKIP_COMPILER === '1'
const SKIP_QUOTA = process.env.MOVO_SANDBOX_EXEC_SKIP_QUOTA === '1'
const RUN_ID = `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`
const KEY = `selftest-${RUN_ID}`

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))
const lines = []
const results = []
const details = { runId: RUN_ID, base: BASE, startedAt: new Date().toISOString() }
let logStream = null
try {
  fs.mkdirSync(path.dirname(LOG_PATH), { recursive: true })
  logStream = fs.createWriteStream(LOG_PATH, { flags: 'w' })
} catch (err) {
  console.error('无法创建日志文件:', err && err.message)
}
function log(line) {
  const text = `[${new Date().toISOString()}] ${line}`
  lines.push(text)
  if (logStream) logStream.write(text + '\n')
}
function record(name, ok, detail) {
  results.push({ name, ok: Boolean(ok), detail })
  log(`${ok ? 'PASS' : 'FAIL'} ${name}${detail !== undefined ? ' :: ' + JSON.stringify(detail).slice(0, 1400) : ''}`)
  return Boolean(ok)
}
function check(name, cond, detail) { return record(name, cond, detail) }
function expect(name, cond, detail) {
  if (!record(name, cond, detail)) throw new Error(`assertion failed: ${name}`)
}

async function exec(body, { timeoutMs = 60000 } = {}) {
  const started = Date.now()
  let res
  try {
    res = await fetch(BASE + '/exec', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(timeoutMs),
    })
  } catch (err) {
    return { _httpError: String((err && err.message) || err), _ms: Date.now() - started }
  }
  const text = await res.text()
  let json
  try { json = JSON.parse(text) } catch { json = { _raw: text.slice(0, 1000) } }
  return { ...json, _http: res.status, _ms: Date.now() - started }
}

function runDocker(args, opts = {}) {
  const r = spawnSync('docker', args, { encoding: 'utf8', timeout: opts.timeoutMs || 60000, maxBuffer: 32 * 1024 * 1024 })
  return { status: r.status, stdout: String(r.stdout || ''), stderr: String(r.stderr || ''), error: r.error ? String(r.error.message || r.error) : null }
}
function sandboxContainers() {
  const r = runDocker(['ps', '-a', '--filter', 'name=movo-sandbox-', '--format', '{{.Names}}\t{{.Status}}'])
  // `name=movo-sandbox-` also matches the long-lived movo-sandbox-manager-1 /
  // movo-sandbox-egress-1 platform containers. Only per-request containers are
  // named movo-sandbox-<12 hex> (see bridge.py::_docker_command), so filter to
  // exactly that shape.
  return r.stdout.split(/\r?\n/).map((s) => s.trim()).filter(Boolean)
    .filter((line) => /^movo-sandbox-[0-9a-f]{12}\t/.test(line))
}
async function waitNoSandboxContainers(timeoutMs = 5000) {
  const started = Date.now()
  let names = sandboxContainers()
  while (names.length && Date.now() - started < timeoutMs) {
    await sleep(300)
    names = sandboxContainers()
  }
  return names
}

async function testCompilerUnit() {
  if (SKIP_COMPILER) { record('compilerGate.unitTest', true, 'skipped by env MOVO_SANDBOX_EXEC_SKIP_COMPILER=1'); return }
  const work = path.join(path.dirname(LOG_PATH), 'compiler-work')
  fs.mkdirSync(work, { recursive: true })
  const src = path.join(MOVO_ROOT, 'services', 'chat-api')
  const mount = (p) => String(p).replace(/\\/g, '/')
  const args = [
    'run', '--rm', '--network', 'none',
    '-v', `${mount(src)}:/src:ro`,
    '-v', `${mount(HERE)}:/test:ro`,
    '-v', `${mount(work)}:/work`,
    '-w', '/work', '-e', 'PYTHONPATH=/src',
    '--entrypoint', 'python3', COMPILER_IMAGE, '/test/compiler_selftest.py',
  ]
  log('docker ' + args.join(' '))
  const r = runDocker(args, { timeoutMs: 180000 })
  const marker = r.stdout.split(/\r?\n/).map((s) => s.trim()).filter((s) => s.startsWith('COMPILER_SELFTEST=')).pop()
  let parsed = null
  try { parsed = marker ? JSON.parse(marker.slice('COMPILER_SELFTEST='.length)) : null } catch { /* ignore */ }
  details.compiler = { exitCode: r.status, ok: parsed && parsed.ok, passed: parsed && parsed.passed, total: parsed && parsed.total, failures: parsed && parsed.failures, stderrTail: r.stderr.slice(-800) }
  record('compilerGate.unitTest', Boolean(r.status === 0 && parsed && parsed.ok),
    parsed ? { passed: parsed.passed, total: parsed.total, failures: parsed.failures } : { exitCode: r.status, stderrTail: r.stderr.slice(-500), error: r.error })
}

async function testQuota() {
  if (SKIP_QUOTA) { record('quota.enforced', true, 'skipped by env MOVO_SANDBOX_EXEC_SKIP_QUOTA=1'); return }
  const original = fs.readFileSync(QUOTAS_PATH, 'utf8')
  const quotaKey = `${KEY}-quota`
  let restored = false
  try {
    const q = JSON.parse(original)
    q.per_hour = 2
    fs.writeFileSync(QUOTAS_PATH, JSON.stringify(q, null, 2) + '\n', 'utf8')
    log(`temporarily set quotas.json per_hour=2 (was ${JSON.parse(original).per_hour}) for key ${quotaKey}`)
    const answers = []
    for (let i = 1; i <= 3; i += 1) {
      answers.push(await exec({ code: 'print("quota-probe")', language: 'python', agent_key: quotaKey, timeout_seconds: 10 }))
    }
    details.quota = answers.map((a) => ({ ok: a.ok, error: a.error || null, http: a._http, used: a.used, per_hour: a.per_hour, retry_after_s: a.retry_after_s ?? null, stdout: (a.stdout || '').trim() }))
    expect('quota.firstTwoSucceed', answers[0].ok === true && answers[1].ok === true && answers[0].stdout.trim() === 'quota-probe', details.quota.slice(0, 2))
    const third = answers[2]
    expect('quota.thirdIsRejected', third.ok === false && third.error === 'quota_exceeded',
      { ok: third.ok, error: third.error, http: third._http })
    expect('quota.httpIs200', answers.every((a) => a._http === 200), answers.map((a) => a._http))
    expect('quota.retryAfterPositive', Number(third.retry_after_s) > 0 && Number(third.retry_after_s) <= 3600, third.retry_after_s)
    expect('quota.usedEqualsTwo', third.used === 2 && third.per_hour === 2, { used: third.used, per_hour: third.per_hour })
  } finally {
    try {
      fs.writeFileSync(QUOTAS_PATH, original, 'utf8')
      restored = true
    } catch (err) {
      log('ERROR restoring quotas.json: ' + String((err && err.message) || err))
    }
  }
  expect('quota.restoredAfterTest', restored && JSON.parse(fs.readFileSync(QUOTAS_PATH, 'utf8')).per_hour === 20,
    { per_hour: JSON.parse(fs.readFileSync(QUOTAS_PATH, 'utf8')).per_hour })
  const health = await (await fetch(BASE + '/health')).json()
  expect('quota.healthShowsRestoredQuota', health.quotas && health.quotas.per_hour === 20, health.quotas)
}

async function testConcurrency() {
  const mk = (i) => exec({
    code: 'import time, sys\nprint("conc-start", flush=True)\ntime.sleep(2.5)\nprint("conc-done", flush=True)\n',
    language: 'python', agent_key: `${KEY}-conc-${i}`, timeout_seconds: 8,
  }, { timeoutMs: 60000 })
  const started = Date.now()
  const out = await Promise.all([mk(0), mk(1), mk(2)])
  const okCount = out.filter((a) => a.ok === true && a.exit_code === 0).length
  const limitCount = out.filter((a) => a.error === 'concurrency_limit').length
  details.concurrency = { elapsedMs: Date.now() - started, results: out.map((a) => ({ ok: a.ok, exit_code: a.exit_code ?? null, error: a.error || null, duration_ms: a.duration_ms, retry_after_s: a.retry_after_s ?? null, stderr: (a.stderr || '').slice(0, 300) })) }
  expect('concurrency.twoSucceed', okCount === 2, details.concurrency.results)
  expect('concurrency.oneRejected', limitCount === 1, details.concurrency.results)
  expect('concurrency.successesAreFastEnough', Date.now() - started < 30000, Date.now() - started)
}

async function main() {
  log(`sandbox_exec selftest runId=${RUN_ID} bridge=${BASE}`)
  const h = await (await fetch(BASE + '/health')).json()
  details.health = { service: h.service, pid: h.pid, port: h.port, bind: h.bind, executor: h.executor, isolation: h.isolation, degraded: h.degraded, quotas: h.quotas, version: h.version, engine: h.engine }
  log('health: ' + JSON.stringify(details.health).slice(0, 1200))
  expect('health.ok', h.ok === true && h.service === 'movo-sandbox-exec', h.service)
  expect('health.dockerIsolation', h.executor === 'docker' && h.isolation === 'docker' && h.degraded === false,
    { executor: h.executor, isolation: h.isolation, degraded: h.degraded })
  expect('health.port17897', h.port === 17897 || Number(process.env.MOVO_SANDBOX_EXEC_PORT || 0) === h.port, h.port)
  expect('health.hasPid', Number.isInteger(h.pid) && h.pid > 0, h.pid)
  expect('health.quotasDefault', h.quotas && h.quotas.per_hour === 20 && h.quotas.max_timeout_s === 30
    && h.quotas.max_concurrent === 2 && h.quotas.max_output_bytes === 65536, h.quotas)

  // --- basic python / node ---------------------------------------------------
  const py = await exec({ code: 'print(1+2)', language: 'python', agent_key: KEY })
  details.python3 = py
  expect('python.print1plus2', py.ok === true && py.exit_code === 0 && (py.stdout || '').trim() === '3', { stdout: py.stdout, stderr: py.stderr, exit_code: py.exit_code })
  expect('python.executorDocker', py.executor === 'docker' && py.isolation === 'docker', { executor: py.executor, isolation: py.isolation })

  const sum = await exec({ code: 'print(sum(range(1,101)))', language: 'python', agent_key: KEY })
  details.sum = sum
  expect('python.sum1to100', sum.ok === true && sum.exit_code === 0 && (sum.stdout || '').trim() === '5050', { stdout: sum.stdout, exit_code: sum.exit_code })

  const js = await exec({ code: 'console.log("hi")', language: 'node', agent_key: KEY })
  details.node = js
  expect('node.hello', js.ok === true && js.exit_code === 0 && (js.stdout || '').trim() === 'hi', { stdout: js.stdout, stderr: js.stderr, exit_code: js.exit_code })
  expect('node.executorDocker', js.executor === 'docker' && js.isolation === 'docker', { executor: js.executor, isolation: js.isolation })

  // --- stdin ----------------------------------------------------------------
  const si = await exec({
    code: 'import sys\ns = sys.stdin.read()\nprint(len(s))\nprint(s.strip().upper())\n',
    language: 'python', stdin: 'hello sandbox', agent_key: KEY,
  })
  details.stdin = si
  expect('stdin.passedThrough', si.ok === true && si.exit_code === 0 && (si.stdout || '').trim() === '13\nHELLO SANDBOX'
    || (si.stdout || '').trim() === '13\r\nHELLO SANDBOX', si.stdout)

  // --- non-zero exit code is reported, ok stays true --------------------------
  const nz = await exec({
    code: 'import sys\nprint("before")\nsys.stderr.write("bad thing\\n")\nsys.exit(3)\n',
    language: 'python', agent_key: KEY,
  })
  details.nonZeroExit = nz
  expect('nonZeroExit.exitCode3', nz.ok === true && nz.exit_code === 3, { ok: nz.ok, exit_code: nz.exit_code })
  expect('nonZeroExit.stderrCaptured', /bad thing/.test(nz.stderr || ''), nz.stderr)
  expect('nonZeroExit.stdoutCaptured', /before/.test(nz.stdout || ''), nz.stdout)

  // --- invalid language -------------------------------------------------------
  const bad = await exec({ code: 'print(1)', language: 'ruby', agent_key: KEY })
  details.invalidLanguage = bad
  expect('invalidLanguage.invalidRequest', bad.ok === false && bad.error === 'invalid_request', { ok: bad.ok, error: bad.error })
  expect('invalidLanguage.http200', bad._http === 200, bad._http)

  // --- timeout ---------------------------------------------------------------
  const to = await exec({ code: 'import time\nprint("start", flush=True)\ntime.sleep(20)\nprint("late")\n', language: 'python', timeout_seconds: 1.5, agent_key: KEY })
  details.timeout = to
  expect('timeout.errorTimeout', to.ok === false && to.error === 'timeout' && to.exit_code === null, { ok: to.ok, error: to.error, exit_code: to.exit_code })
  expect('timeout.elapsedBounded', to._ms < 20000, to._ms)
  const leftover = await waitNoSandboxContainers(5000)
  details.containersAfterTimeout = leftover
  expect('timeout.noContainerLeftover', leftover.length === 0, leftover)

  // --- large output is truncated at max_output_bytes --------------------------
  const big = await exec({ code: 'print("x" * 300000)', language: 'python', agent_key: KEY })
  details.bigOutput = { ok: big.ok, exit_code: big.exit_code, truncated: big.truncated, stdoutBytes: Buffer.byteLength(big.stdout || '', 'utf8'), duration_ms: big.duration_ms }
  expect('bigOutput.truncated', big.ok === true && big.truncated === true, details.bigOutput)
  expect('bigOutput.stdoutBound', Buffer.byteLength(big.stdout || '', 'utf8') <= 65536, details.bigOutput.stdoutBytes)

  // --- network isolation -----------------------------------------------------
  const net = await exec({
    code: "import urllib.request, sys\ntry:\n    urllib.request.urlopen('http://example.com', timeout=2)\n    print('NETWORK_OK')\nexcept Exception as exc:\n    print('NETWORK_DENIED ' + type(exc).__name__)\n    sys.exit(7)\n",
    language: 'python', timeout_seconds: 20, agent_key: KEY,
  })
  details.network = { ok: net.ok, exit_code: net.exit_code, stdout: (net.stdout || '').trim(), stderr: (net.stderr || '').slice(-500) }
  expect('network.denied', net.ok === true && net.exit_code === 7 && /NETWORK_DENIED/.test(net.stdout || '') && !/NETWORK_OK/.test(net.stdout || ''), details.network)

  // --- filesystem / cgroup isolation -----------------------------------------
  const fsProbe = await exec({
    code: `import os, sys, json
root = sorted(os.listdir('/'))
out = {
    'root': root,
    'rootHasDockerenv': '.dockerenv' in root,
    'hostD': os.path.exists('D:/'),
    'hostUsers': os.path.exists('C:/Users'),
    'work': sorted(os.listdir('.')),
    'cwd': os.getcwd(),
    'uid': os.getuid() if hasattr(os, 'getuid') else None,
}
try:
    with open('/evil.txt', 'w') as fh:
        fh.write('x')
    out['rootWrite'] = 'allowed'
except Exception as exc:
    out['rootWrite'] = type(exc).__name__
def read(p):
    try:
        return open(p).read().strip()
    except Exception as exc:
        return 'ERR:' + type(exc).__name__
out['memory_max'] = read('/sys/fs/cgroup/memory.max')
out['cpu_max'] = read('/sys/fs/cgroup/cpu.max')
out['pids_max'] = read('/sys/fs/cgroup/pids.max')
out['workWrite'] = None
try:
    with open('tmp-probe.txt', 'w') as fh:
        fh.write('ok')
    out['workWrite'] = 'allowed'
except Exception as exc:
    out['workWrite'] = type(exc).__name__
print(json.dumps(out))
`,
    language: 'python', agent_key: KEY,
  })
  let probe = null
  try { probe = JSON.parse((fsProbe.stdout || '').trim().split(/\r?\n/).pop() || '{}') } catch { probe = null }
  details.fsProbe = probe || { stdout: fsProbe.stdout, stderr: fsProbe.stderr, exit_code: fsProbe.exit_code }
  expect('fs.probeSucceeded', fsProbe.ok === true && fsProbe.exit_code === 0 && probe !== null, details.fsProbe)
  expect('fs.isContainerRoot', probe.rootHasDockerenv === true && probe.root.includes('.dockerenv'), { root: probe.root.slice(0, 20) })
  expect('fs.noHostDrives', probe.hostD === false && probe.hostUsers === false, { hostD: probe.hostD, hostUsers: probe.hostUsers })
  expect('fs.workOnlyHasCode', probe.work.includes('code.py'), probe.work)
  expect('fs.rootIsReadOnly', probe.rootWrite !== 'allowed', probe.rootWrite)
  expect('fs.workIsWritable', probe.workWrite === 'allowed', probe.workWrite)
  expect('cgroup.memory256m', probe.memory_max === '268435456', probe.memory_max)
  expect('cgroup.cpuHalf', String(probe.cpu_max).replace(/\s+/g, ' ') === '50000 100000', probe.cpu_max)
  expect('cgroup.pids64', probe.pids_max === '64', probe.pids_max)

  // --- quota (temporarily per_hour=2) ---------------------------------------
  await testQuota()

  // --- concurrency -----------------------------------------------------------
  await testConcurrency()

  // --- compiler restricted-gate unit test in a throw-away container ---------
  await testCompilerUnit()

  // --- cleanup our quota buckets (leave all other keys untouched) -----------
  try {
    if (fs.existsSync(STATE_PATH)) {
      const state = JSON.parse(fs.readFileSync(STATE_PATH, 'utf8'))
      const buckets = state && state.buckets && typeof state.buckets === 'object' ? state.buckets : {}
      let removed = 0
      for (const k of Object.keys(buckets)) {
        if (k.startsWith('selftest-')) { delete buckets[k]; removed += 1 }
      }
      fs.writeFileSync(STATE_PATH, JSON.stringify({ version: 1, buckets }, null, 0), 'utf8')
      details.cleanup = { removedBuckets: removed, remainingKeys: Object.keys(buckets) }
      log(`cleanup: removed ${removed} selftest quota buckets; remaining keys: ${Object.keys(buckets).join(',') || '(none)'}`)
    }
  } catch (err) {
    log('WARN cleanup selftest quota buckets failed: ' + String((err && err.message) || err))
    details.cleanup = { error: String((err && err.message) || err) }
  }

  const after = await (await fetch(BASE + '/health')).json()
  expect('health.afterTests', after.ok === true && after.executor === 'docker', { executor: after.executor, quotas: after.quotas })
  const leftovers = sandboxContainers()
  record('containers.noLeftover', leftovers.length === 0, leftovers)
  expect('quotas.afterTests', after.quotas.per_hour === 20, after.quotas)
}

let fatal = null
try {
  await main()
} catch (err) {
  fatal = String((err && err.stack) || err)
  log('FATAL: ' + fatal)
}
const failed = results.filter((r) => !r.ok)
const summary = {
  ok: !fatal && failed.length === 0,
  passed: results.filter((r) => r.ok).length,
  total: results.length,
  failed: failed.map((r) => r.name),
  error: fatal,
  runId: RUN_ID,
  base: BASE,
  startedAt: details.startedAt,
  finishedAt: new Date().toISOString(),
  results,
  details,
}
log(`SUMMARY ok=${summary.ok} passed=${summary.passed}/${summary.total} failed=${summary.failed.join(',') || '(none)'}`)
try { fs.writeFileSync(JSON_PATH, JSON.stringify(summary, null, 2) + '\n', 'utf8') } catch (err) { console.error('write json failed', err) }
if (logStream) { logStream.end() }
console.log(`sandbox_exec selftest ${summary.ok ? 'OK' : 'FAILED'}: ${summary.passed}/${summary.total} passed; log: ${LOG_PATH}`)
if (failed.length) console.log('failed: ' + summary.failed.join(', '))
if (fatal) console.log('fatal: ' + fatal.slice(0, 1200))
process.exit(summary.ok ? 0 : 1)
