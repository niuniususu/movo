// T-0104a (GitHub #16) web-infra selftest.
// Static plugin checks + real bridge calls (health/search/extract/ocr) +
// plugin-level execute() checks against the live bridge.
//
//   & 'D:\develop\dsh\resources\runtime\primary-runtime\dependencies\node\bin\node.exe' `
//     D:\movo-poc\movo\scripts\web-infra\selftest.mjs
//
// Env: MOVO_WEB_INFRA_BRIDGE (default http://127.0.0.1:17896),
//      MOVO_WEB_INFRA_EVIDENCE (default D:/movo-poc/poc/t104-evidence).
// Exit 0 when every check passes. Log: <evidence>/selftest.log.
import fs from 'node:fs'
import path from 'node:path'
import { spawn } from 'node:child_process'
import { fileURLToPath, pathToFileURL } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const BRIDGE = (process.env.MOVO_WEB_INFRA_BRIDGE || 'http://127.0.0.1:17896').replace(/\/+$/, '')
const EVIDENCE = process.env.MOVO_WEB_INFRA_EVIDENCE || 'D:/movo-poc/poc/t104-evidence'
const LOG_FILE = path.join(EVIDENCE, 'selftest.log')
const OUT_FILE = path.join(EVIDENCE, 'selftest.json')
const BRIDGE_LOG = path.join(EVIDENCE, 'bridge.log')
const VENV_PYTHON = path.join(HERE, '.venv', 'Scripts', 'python.exe')
const DEFAULT_PYTHON = 'C:/Users/28680/AppData/Local/Programs/Python/Python312/python.exe'
const QUERY = '杭州西湖 会务服务 招标'

fs.mkdirSync(EVIDENCE, { recursive: true })
fs.writeFileSync(LOG_FILE, '', 'utf8')
process.env.MOVO_WEB_INFRA_BRIDGE = BRIDGE

const startedAt = new Date().toISOString()
const t0 = Date.now()
const result = { script: 'selftest.mjs', ticket: 'GitHub #16 / T-0104a', startedAt, bridge: BRIDGE, checks: [], passed: 0, failed: 0 }
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

function check(name, pass, detail) {
  const ok = Boolean(pass)
  result.checks.push({ name, pass: ok, detail: detail === undefined ? null : detail })
  if (ok) result.passed += 1
  else result.failed += 1
  const text = detail === undefined ? '' : ' ' + JSON.stringify(detail).slice(0, 600)
  const line = `${ok ? 'PASS' : 'FAIL'} ${name}${text}`
  fs.appendFileSync(LOG_FILE, line + '\n', 'utf8')
  console.log(line)
  return ok
}

function finish() {
  result.finishedAt = new Date().toISOString()
  result.elapsedMs = Date.now() - t0
  fs.writeFileSync(OUT_FILE, JSON.stringify(result, null, 2))
  const tail = result.failed === 0
    ? `SELFTEST OK — ${result.passed} passed, 0 failed`
    : `SELFTEST FAILED — ${result.passed} passed, ${result.failed} failed`
  fs.appendFileSync(LOG_FILE, tail + '\n', 'utf8')
  console.log(tail)
  process.exit(result.failed === 0 ? 0 : 1)
}

async function jsonFetch(url, options = {}, timeoutMs = 90_000) {
  const res = await fetch(url, { ...options, signal: AbortSignal.timeout(timeoutMs) })
  const text = await res.text()
  let body = null
  try { body = JSON.parse(text) } catch { body = null }
  return { status: res.status, body, text }
}

async function probeHealth() {
  try {
    const { status, body } = await jsonFetch(`${BRIDGE}/health`, {}, 3000)
    return status === 200 && body && body.ok === true && body.service === 'movo-web-infra' ? body : null
  } catch { return null }
}

async function ensureBridge() {
  let health = await probeHealth()
  if (health) return health
  const python = fs.existsSync(VENV_PYTHON) ? VENV_PYTHON : DEFAULT_PYTHON
  const logFd = fs.openSync(BRIDGE_LOG, 'a')
  const child = spawn(python, [path.join(HERE, 'bridge.py'), '17896'], {
    detached: true, stdio: ['ignore', logFd, logFd], windowsHide: true,
    env: { ...process.env, MOVO_WEB_INFRA_PORT: '17896', PYTHONIOENCODING: 'utf-8' },
  })
  fs.closeSync(logFd)
  child.unref()
  for (let i = 0; i < 40; i += 1) {
    await sleep(500)
    health = await probeHealth()
    if (health) return health
  }
  return null
}

async function main() {
  // ---------------- health
  const health = await ensureBridge()
  check('bridgeHealth', Boolean(health) && health.ok === true && health.service === 'movo-web-infra', health)
  check('bridgeHealthEngines',
    Boolean(health) && health.port === 17896 && health.search?.engine === 'keenable' &&
    health.extract?.engine === 'webxtract' && health.ocr?.engine === 'rapidocr' && health.ocr?.available === true,
    health && { port: health.port, search: health.search, extract: health.extract, ocr: health.ocr })
  if (!health) return finish()

  // ---------------- static plugin checks
  const pkg = JSON.parse(fs.readFileSync(path.join(HERE, 'plugin', 'package', 'package.json'), 'utf8'))
  check('pluginPackage', pkg.name === 'movo-web-tools' && pkg.version === '0.1.0' && pkg.type === 'module' && pkg.dsh?.bundle?.patch === './cordis.patch.yml', { name: pkg.name, version: pkg.version })
  const patch = fs.readFileSync(path.join(HERE, 'plugin', 'package', 'cordis.patch.yml'), 'utf8')
  check('bundlePatch', patch.includes('id: movo-web-tools') && patch.includes('name: movo-web-tools'), { chars: patch.length })

  const plugin = await import(pathToFileURL(path.join(HERE, 'plugin', 'package', 'index.js')).href)
  const tools = new Map()
  plugin.apply({
    tools: { register(tool) { tools.set(tool.name, tool); return () => {} } },
    effect(fn) { fn() },
  })
  const names = [...tools.keys()].sort()
  check('pluginRegistersThreeTools', plugin.name === 'movo-web-tools' && Array.isArray(plugin.inject) && plugin.inject.includes('tools') &&
    JSON.stringify(names) === JSON.stringify(['ocr_image', 'web_extract', 'web_search']), { names, exports: plugin.name })
  const search = tools.get('web_search')
  const extract = tools.get('web_extract')
  const ocr = tools.get('ocr_image')
  check('webSearchSchema',
    Boolean(search) && search.parameters.required?.includes('query') &&
    search.parameters.properties.max_results?.type === 'integer' && search.parameters.properties.max_results?.minimum === 1 &&
    search.parameters.properties.max_results?.maximum === 10 && search.parameters.additionalProperties === false &&
    search.output.schema?.required?.includes('items') && /Keenable/.test(search.description || ''),
    search && { required: search.parameters.required, max: search.parameters.properties.max_results })
  check('webExtractSchema',
    Boolean(extract) && extract.parameters.required?.includes('url') && extract.parameters.additionalProperties === false &&
    extract.output.schema?.properties?.markdown?.type === 'string' && extract.output.schema?.properties?.truncated?.type === 'boolean',
    extract && { required: extract.parameters?.required })
  check('ocrImageSchema',
    Boolean(ocr) && Boolean(ocr.parameters.properties.image_url) && Boolean(ocr.parameters.properties.image_base64) &&
    ocr.parameters.additionalProperties === false && ocr.output.schema?.required?.includes('lines'),
    ocr && { props: Object.keys(ocr.parameters.properties) })
  if (search && extract && ocr) {
    const block = extract.output.render({}, { ok: false, error: 'x' })
    check('renderTextBlock', Array.isArray(block) && block[0]?.type === 'text' && JSON.parse(block[0].text).error === 'x', { first: block[0]?.type })
  } else {
    check('renderTextBlock', false, 'tools missing')
  }

  const instructions = fs.readFileSync(path.join(HERE, 'instructions.md'), 'utf8')
  const lineCount = instructions.trimEnd().split(/\r?\n/).length
  check('instructionsUnder30Lines',
    lineCount <= 30 && ['web_search', 'web_extract', 'ocr_image'].every((n) => instructions.includes(n)) &&
    instructions.includes('不要输出') && instructions.includes('__movo_ui'),
    { lineCount })

  // ---------------- real bridge: search
  let searchItems = []
  try {
    const r = await jsonFetch(`${BRIDGE}/search?q=${encodeURIComponent(QUERY)}&n=2`)
    searchItems = Array.isArray(r.body?.items) ? r.body.items : []
    check('bridgeSearchReal',
      r.status === 200 && r.body?.ok === true && r.body?.engine === 'keenable' &&
      searchItems.length >= 1 && searchItems.length <= 2 &&
      searchItems.every((it) => /^https?:\/\//i.test(it.url || '') && it.title),
      { status: r.status, count: searchItems.length, engine: r.body?.engine, first: searchItems[0] && { title: searchItems[0].title, url: searchItems[0].url, source: searchItems[0].source } })
  } catch (err) {
    check('bridgeSearchReal', false, String(err))
  }
  try {
    const r = await jsonFetch(`${BRIDGE}/search?q=&n=1`)
    check('bridgeSearchMissingQ', r.status === 400 && r.body?.ok === false, { status: r.status, body: r.body })
  } catch (err) {
    check('bridgeSearchMissingQ', false, String(err))
  }

  // ---------------- real bridge: extract
  const candidates = [...searchItems.map((it) => it.url).filter(Boolean), 'https://example.com']
  let extractOk = null
  const extractAttempts = []
  for (const url of candidates.slice(0, 3)) {
    try {
      const r = await jsonFetch(`${BRIDGE}/extract`, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ url }) }, 70_000)
      const b = r.body
      const good = r.status === 200 && b?.ok === true && Boolean(b.title) && typeof b.markdown === 'string' && b.markdown.trim().length > 0
      extractAttempts.push({ url, ok: b?.ok, error: b?.error, title: b?.title, contentChars: b?.contentChars, truncated: b?.truncated, extractorType: b?.extractorType })
      if (good) { extractOk = b; break }
    } catch (err) {
      extractAttempts.push({ url, error: String(err) })
    }
  }
  check('bridgeExtractReal', Boolean(extractOk),
    extractOk
      ? { url: extractOk.url, finalUrl: extractOk.finalUrl, title: extractOk.title, contentChars: extractOk.contentChars, truncated: extractOk.truncated, isArticle: extractOk.isArticle, extractorType: extractOk.extractorType, markdownHead: extractOk.markdown.slice(0, 160), attempts: extractAttempts }
      : { attempts: extractAttempts })
  if (extractOk) {
    const md = extractOk.markdown
    check('bridgeExtractMarkdownBounded', typeof md === 'string' && md.length <= 20000 && extractOk.truncated === (extractOk.contentChars > 20000), { markdownChars: md.length, contentChars: extractOk.contentChars, truncated: extractOk.truncated })
  } else {
    check('bridgeExtractMarkdownBounded', false, 'no successful extract')
  }

  // ---------------- extract error paths (SSRF / invalid scheme)
  try {
    const r = await jsonFetch(`${BRIDGE}/extract`, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ url: 'ftp://example.com/file' }) }, 10_000)
    check('extractRejectsNonHttp', r.body?.ok === false && r.body?.code === 'invalid_url', { status: r.status, body: r.body })
  } catch (err) { check('extractRejectsNonHttp', false, String(err)) }

  try {
    const r = await jsonFetch(`${BRIDGE}/extract`, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ url: 'http://127.0.0.1:17896/health' }) }, 10_000)
    check('extractBlocksLoopback', r.body?.ok === false && r.body?.code === 'blocked_private_address', { body: r.body })
  } catch (err) { check('extractBlocksLoopback', false, String(err)) }

  try {
    const r = await jsonFetch(`${BRIDGE}/extract`, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ url: 'http://169.254.169.254/latest/meta-data/' }) }, 10_000)
    check('extractBlocksLinkLocal', r.body?.ok === false && r.body?.code === 'blocked_private_address', { body: r.body })
  } catch (err) { check('extractBlocksLinkLocal', false, String(err)) }

  // ---------------- real bridge: OCR (sample image via this bridge's own /sample/)
  const sampleUrl = `${BRIDGE}/sample/ocr-test.png`
  let ocrBody = null
  try {
    const r = await jsonFetch(`${BRIDGE}/ocr`, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ image_url: sampleUrl }) }, 90_000)
    ocrBody = r.body
    const text = ocrBody?.text || ''
    const hit = ['投标', '覆盖率', '审校'].filter((w) => text.includes(w))
    check('bridgeOcrSample', r.status === 200 && ocrBody?.ok === true && ocrBody?.engine === 'rapidocr' && hit.length > 0 && Array.isArray(ocrBody.lines) && ocrBody.lines.length > 3,
      { ok: ocrBody?.ok, engine: ocrBody?.engine, lines: ocrBody?.lines?.length, hits: hit, head: text.slice(0, 120), ms: ocrBody?.ms })
  } catch (err) { check('bridgeOcrSample', false, String(err)) }

  try {
    const r = await jsonFetch(`${BRIDGE}/ocr`, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({}) }, 10_000)
    check('ocrMissingParam', r.body?.ok === false && r.body?.code === 'missing_image', { body: r.body })
  } catch (err) { check('ocrMissingParam', false, String(err)) }

  try {
    const r = await jsonFetch(`${BRIDGE}/ocr`, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ image_base64: 'data:image/png;base64,!!!not-base64!!!' }) }, 10_000)
    check('ocrInvalidBase64', r.body?.ok === false, { body: r.body })
  } catch (err) { check('ocrInvalidBase64', false, String(err)) }

  // ---------------- plugin-level execute() against the same live bridge
  try {
    const t = Date.now()
    const r = await search.execute({ query: QUERY, max_results: 1 })
    check('pluginWebSearch', r.ok === true && r.count >= 1 && r.count <= 1 && /^https?:\/\//i.test(r.items?.[0]?.url || '') && r.engine === 'keenable',
      { ok: r.ok, count: r.count, query: r.query, first: r.items?.[0] && { title: r.items[0].title, url: r.items[0].url }, ms: Date.now() - t })
  } catch (err) { check('pluginWebSearch', false, String(err)) }

  try {
    const r = await extract.execute({ url: 'https://example.com' })
    check('pluginWebExtract', r.ok === true && Boolean(r.title) && typeof r.markdown === 'string' && r.markdown.trim().length > 0 && typeof r.truncated === 'boolean',
      { ok: r.ok, title: r.title, contentChars: r.contentChars, markdownHead: (r.markdown || '').slice(0, 100), truncated: r.truncated })
  } catch (err) { check('pluginWebExtract', false, String(err)) }

  try {
    const r = await extract.execute({ url: 'ftp://example.com/a' })
    check('pluginRejectsNonHttp', r.ok === false && /invalid_url/.test(r.error || ''), r)
  } catch (err) { check('pluginRejectsNonHttp', false, String(err)) }

  try {
    const r = await extract.execute({ url: 'http://127.0.0.1:17896/health' })
    check('pluginRejectsLoopback', r.ok === false && /blocked_private_address/.test(r.error || ''), r)
  } catch (err) { check('pluginRejectsLoopback', false, String(err)) }

  try {
    const r = await ocr.execute({ image_url: sampleUrl })
    check('pluginOcrImage', r.ok === true && r.engine === 'rapidocr' && ['投标', '覆盖率', '审校'].some((w) => (r.text || '').includes(w)),
      { ok: r.ok, lines: r.lines?.length, head: (r.text || '').slice(0, 100) })
  } catch (err) { check('pluginOcrImage', false, String(err)) }

  try {
    const r = await ocr.execute({})
    check('pluginOcrMissingParam', r.ok === false && /image_url or image_base64 is required/.test(r.error || ''), r)
  } catch (err) { check('pluginOcrMissingParam', false, String(err)) }

  try {
    const r = await search.execute({})
    check('pluginSearchMissingQuery', r.ok === false && /query is required/.test(r.error || ''), r)
  } catch (err) { check('pluginSearchMissingQuery', false, String(err)) }

  finish()
}

try {
  await main()
} catch (err) {
  check('selftestCrash', false, String((err && err.stack) || err))
  finish()
}
