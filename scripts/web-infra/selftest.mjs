// T-0105b (GitHub #19) web-infra selftest.
// Static plugin checks + real bridge calls (health/extract/ocr/export/read/notify)
// + plugin-level execute() checks against the live bridge.
//
//   & 'D:\develop\dsh\resources\runtime\primary-runtime\dependencies\node\bin\node.exe' `
//     D:\movo-poc\movo\scripts\web-infra\selftest.mjs
//
// Env: MOVO_WEB_INFRA_BRIDGE (default http://127.0.0.1:17896),
//      MOVO_WEB_INFRA_EVIDENCE (default D:/movo-poc/poc/t105-selftest).
// Exit 0 when every check passes. Log: <evidence>/selftest.log.
import fs from 'node:fs'
import path from 'node:path'
import http from 'node:http'
import { spawn, execFileSync } from 'node:child_process'
import { fileURLToPath, pathToFileURL } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const BRIDGE = (process.env.MOVO_WEB_INFRA_BRIDGE || 'http://127.0.0.1:17896').replace(/\/+$/, '')
const EVIDENCE = process.env.MOVO_WEB_INFRA_EVIDENCE || 'D:/movo-poc/poc/t105-selftest'
const LOG_FILE = path.join(EVIDENCE, 'selftest.log')
const OUT_FILE = path.join(EVIDENCE, 'selftest.json')
const BRIDGE_LOG = path.join(EVIDENCE, 'bridge.log')
const FILES_DIR = path.join(HERE, 'files')
const VENV_PYTHON = path.join(HERE, '.venv', 'Scripts', 'python.exe')
const DEFAULT_PYTHON = 'C:/Users/28680/AppData/Local/Programs/Python/Python312/python.exe'
const STAMP = new Date().toISOString().replace(/[-:.TZ]/g, '').slice(0, 14)

fs.mkdirSync(EVIDENCE, { recursive: true })
fs.writeFileSync(LOG_FILE, '', 'utf8')
process.env.MOVO_WEB_INFRA_BRIDGE = BRIDGE

const startedAt = new Date().toISOString()
const t0 = Date.now()
const result = { script: 'selftest.mjs', ticket: 'GitHub #19 / T-0105b', startedAt, bridge: BRIDGE, checks: [], passed: 0, failed: 0 }
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
let receiver = null

function check(name, pass, detail) {
  const ok = Boolean(pass)
  result.checks.push({ name, pass: ok, detail: detail === undefined ? null : detail })
  if (ok) result.passed += 1
  else result.failed += 1
  const text = detail === undefined ? '' : ' ' + JSON.stringify(detail).slice(0, 700)
  const line = `${ok ? 'PASS' : 'FAIL'} ${name}${text}`
  fs.appendFileSync(LOG_FILE, line + '\n', 'utf8')
  console.log(line)
  return ok
}

function finish() {
  result.finishedAt = new Date().toISOString()
  result.elapsedMs = Date.now() - t0
  fs.writeFileSync(OUT_FILE, JSON.stringify(result, null, 2))
  if (receiver) { try { receiver.server.close() } catch { /* ignore */ } }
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
  return { status: res.status, body, text, headers: res.headers }
}

const postJson = (p, payload, timeoutMs = 90_000) => jsonFetch(
  `${BRIDGE}${p}`,
  { method: 'POST', headers: { 'content-type': 'application/json', accept: 'application/json' }, body: JSON.stringify(payload) },
  timeoutMs,
)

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
  for (let i = 0; i < 60; i += 1) {
    await sleep(500)
    health = await probeHealth()
    if (health) return health
  }
  return null
}

// Local HTTP receiver used by the /notify tests. It never leaves 127.0.0.1.
function startReceiver() {
  const requests = []
  const server = http.createServer((req, res) => {
    let raw = ''
    req.setEncoding('utf8')
    req.on('data', (chunk) => { raw += chunk })
    req.on('end', () => {
      let json = null
      try { json = JSON.parse(raw) } catch { json = null }
      requests.push({ method: req.method, url: req.url, headers: req.headers, json, raw })
      let status = 200
      let body = { ok: true }
      if (req.url === '/fail') { status = 500; body = { ok: false, errcode: 500, errmsg: 'boom' } }
      else if (req.url === '/feishu') body = { code: 0, msg: 'success' }
      else if (req.url === '/wecom') body = { errcode: 0, errmsg: 'ok' }
      else if (req.url === '/dingtalk') body = { errcode: 0, errmsg: 'ok' }
      else if (req.url === '/reject') body = { errcode: 93000, errmsg: 'invalid webhook' }
      res.writeHead(status, { 'content-type': 'application/json' })
      res.end(JSON.stringify(body))
    })
  })
  return new Promise((resolve) => server.listen(0, '127.0.0.1', () => {
    resolve({ server, port: server.address().port, requests })
  }))
}

function pyJson(script, args = []) {
  try {
    const out = execFileSync(VENV_PYTHON, ['-X', 'utf8', '-c', script, ...args], {
      encoding: 'utf8', timeout: 60_000, stdio: ['ignore', 'pipe', 'pipe'],
    })
    return JSON.parse(out.trim().split(/\r?\n/).pop())
  } catch (err) {
    return { error: String((err && (err.stderr || err.message)) || err).slice(0, 600) }
  }
}

const DOCX_PY = [
  'import json, sys',
  'from docx import Document',
  'd = Document(sys.argv[1])',
  'parts = [p.text for p in d.paragraphs if p.text.strip()]',
  'for table in d.tables:',
  '    for row in table.rows:',
  '        parts.append(" | ".join(c.text for c in row.cells))',
  'print(json.dumps({"paragraphs": len(d.paragraphs), "tables": len(d.tables), "text": "\\n".join(parts)}, ensure_ascii=True))',
].join('\n')

const XLSX_PY = [
  'import json, sys',
  'from openpyxl import load_workbook',
  'wb = load_workbook(sys.argv[1])',
  'rows = [[("" if c is None else str(c)) for c in row] for row in wb[wb.sheetnames[0]].iter_rows(values_only=True)]',
  'print(json.dumps({"sheets": wb.sheetnames, "rows": rows}, ensure_ascii=True))',
].join('\n')

const PDF_PY = [
  'import json, sys',
  'from pypdf import PdfReader',
  'r = PdfReader(sys.argv[1])',
  'text = "\\n".join((p.extract_text() or "") for p in r.pages)',
  'print(json.dumps({"pages": len(r.pages), "text": text}, ensure_ascii=True))',
].join('\n')

const MD_CONTENT = [
  '# T-0105b 自检报告',
  '',
  '这是一段中文正文，用来验证 Markdown 导出与回读。',
  '',
  '## 清单',
  '',
  '- 第一项：导出 docx',
  '- 第二项：导出 xlsx',
  '',
  '| 项目 | 金额 |',
  '| --- | --- |',
  '| 会务服务 | 12.5 万元 |',
  '',
  '结束语：中文与 English 混排。',
].join('\n')

const HTML_CONTENT = [
  '<!doctype html><html><head><meta charset="utf-8"><title>投标方案</title><style>body{font-family:"Microsoft YaHei";}</style></head><body>',
  '<h1>投标技术方案</h1><p>本项目由中文团队实施，包含会务服务。</p>',
  '<ul><li>需求调研</li><li>系统集成</li></ul>',
  '<table><tr><th>分项</th><th>报价</th></tr><tr><td>会务服务</td><td>12.5 万元</td></tr></table>',
  '</body></html>',
].join('')

const localFileUrl = (filename) => `${BRIDGE}/files/${encodeURIComponent(filename)}`
const filePathOf = (filename) => path.join(FILES_DIR, filename)

async function main() {
  // ---------------- health
  const health = await ensureBridge()
  check('bridgeHealth', Boolean(health) && health.ok === true && health.service === 'movo-web-infra' && health.version === '0.2.0',
    health && { ok: health.ok, service: health.service, version: health.version, port: health.port })
  check('bridgeHealthEngines',
    Boolean(health) && health.port === 17896 && health.extract?.engine === 'webxtract' &&
    health.ocr?.engine === 'rapidocr' && health.ocr?.available === true &&
    Array.isArray(health.export?.formats) && ['docx', 'pdf', 'xlsx', 'md'].every((f) => health.export.formats.includes(f)) &&
    health.export?.chrome === true && typeof health.export?.pdfRead === 'boolean' &&
    Array.isArray(health.notify?.channels) && ['webhook', 'feishu', 'wecom', 'dingtalk', 'email'].every((c) => health.notify.channels.includes(c)) &&
    typeof health.notify?.smtp_configured === 'boolean',
    health && { port: health.port, extract: health.extract?.engine, ocr: health.ocr?.engine, ocrAvailable: health.ocr?.available,
      export: health.export, notify: health.notify })
  if (!health) return finish()

  // ---------------- static plugin checks
  const pkg = JSON.parse(fs.readFileSync(path.join(HERE, 'plugin', 'package', 'package.json'), 'utf8'))
  check('pluginPackage', pkg.name === 'movo-web-tools' && pkg.version === '0.2.0' && pkg.type === 'module' && pkg.dsh?.bundle?.patch === './cordis.patch.yml', { name: pkg.name, version: pkg.version })
  const patch = fs.readFileSync(path.join(HERE, 'plugin', 'package', 'cordis.patch.yml'), 'utf8')
  check('bundlePatch', patch.includes('id: movo-web-tools') && patch.includes('name: movo-web-tools'), { chars: patch.length })

  const plugin = await import(pathToFileURL(path.join(HERE, 'plugin', 'package', 'index.js')).href)
  const tools = new Map()
  plugin.apply({
    tools: { register(tool) { tools.set(tool.name, tool); return () => {} } },
    effect(fn) { fn() },
  })
  const names = [...tools.keys()].sort()
  check('pluginRegistersFiveTools', plugin.name === 'movo-web-tools' && Array.isArray(plugin.inject) && plugin.inject.includes('tools') &&
    JSON.stringify(names) === JSON.stringify(['file_export', 'file_read', 'notify_send', 'ocr_image', 'web_extract']) &&
    !tools.has('web_search'), { names, exports: plugin.name })
  const extract = tools.get('web_extract')
  const ocr = tools.get('ocr_image')
  const fileExport = tools.get('file_export')
  const fileRead = tools.get('file_read')
  const notifySend = tools.get('notify_send')
  check('webExtractSchema',
    Boolean(extract) && extract.parameters.required?.includes('url') && extract.parameters.additionalProperties === false &&
    extract.output.schema?.properties?.markdown?.type === 'string' && extract.output.schema?.properties?.truncated?.type === 'boolean',
    extract && { required: extract.parameters?.required })
  check('ocrImageSchema',
    Boolean(ocr) && Boolean(ocr.parameters.properties.image_url) && Boolean(ocr.parameters.properties.image_base64) &&
    ocr.parameters.additionalProperties === false && ocr.output.schema?.required?.includes('lines'),
    ocr && { props: Object.keys(ocr.parameters.properties) })
  check('fileExportSchema',
    Boolean(fileExport) && fileExport.parameters.required?.includes('format') &&
    JSON.stringify(fileExport.parameters.properties.format.enum) === JSON.stringify(['docx', 'pdf', 'xlsx', 'md']) &&
    fileExport.parameters.properties.rows?.type === 'array' && fileExport.parameters.properties.content?.type === 'string' &&
    fileExport.parameters.properties.sheet_name?.type === 'string' && fileExport.parameters.additionalProperties === false &&
    fileExport.output.schema?.properties?.url?.type === 'string' && fileExport.output.schema?.properties?.bytes?.type === 'number',
    fileExport && { required: fileExport.parameters.required, props: Object.keys(fileExport.parameters.properties), formatEnum: fileExport.parameters.properties.format.enum })
  check('fileReadSchema',
    Boolean(fileRead) && fileRead.parameters.required?.includes('url') && fileRead.parameters.properties.url?.type === 'string' &&
    fileRead.parameters.additionalProperties === false && fileRead.output.schema?.required?.includes('text') &&
    fileRead.output.schema?.properties?.truncated?.type === 'boolean' && fileRead.output.schema?.properties?.format?.type === 'string',
    fileRead && { required: fileRead.parameters.required, schemaRequired: fileRead.output.schema.required })
  check('notifySendSchema',
    Boolean(notifySend) && notifySend.parameters.required?.includes('channel') && notifySend.parameters.required?.includes('text') &&
    JSON.stringify(notifySend.parameters.properties.channel.enum) === JSON.stringify(['webhook', 'feishu', 'wecom', 'dingtalk', 'email']) &&
    ['webhook_url', 'to', 'subject', 'title'].every((k) => notifySend.parameters.properties[k]?.type === 'string') &&
    notifySend.parameters.additionalProperties === false && notifySend.output.schema?.required?.includes('delivered'),
    notifySend && { required: notifySend.parameters.required, props: Object.keys(notifySend.parameters.properties), channelEnum: notifySend.parameters.properties.channel.enum })
  if (extract && ocr && fileExport && fileRead && notifySend) {
    const block = extract.output.render({}, { ok: false, error: 'x' })
    check('renderTextBlock', Array.isArray(block) && block[0]?.type === 'text' && JSON.parse(block[0].text).error === 'x', { first: block[0]?.type })
  } else {
    check('renderTextBlock', false, 'tools missing')
  }

  const instructions = fs.readFileSync(path.join(HERE, 'instructions.md'), 'utf8')
  const lineCount = instructions.trimEnd().split(/\r?\n/).length
  check('instructionsUnder30Lines',
    lineCount <= 30 && ['web_extract', 'ocr_image', 'file_export', 'file_read', 'notify_send'].every((n) => instructions.includes(n)) &&
    !instructions.includes('web_search') && instructions.includes('不要输出') && instructions.includes('__movo_ui'),
    { lineCount })

  // ---------------- real bridge: extract
  const candidates = ['https://example.com', 'https://www.yobest.cn/bid/1394878.html']
  let extractOk = null
  const extractAttempts = []
  for (const url of candidates.slice(0, 2)) {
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

  // ---------------- export: md
  const mdExport = await postJson('/doc/export', { format: 'md', filename: `selftest-${STAMP}.md`, title: 'T-0105b 自检', content: MD_CONTENT }, 30_000)
  const md = mdExport.body
  check('exportMd',
    mdExport.status === 200 && md?.ok === true && md.format === 'md' && md.filename === `selftest-${STAMP}.md` &&
    md.bytes === Buffer.byteLength(MD_CONTENT, 'utf8') && typeof md.url === 'string' && md.url.includes('/files/'),
    md)
  const mdPath = md?.filename ? filePathOf(md.filename) : ''
  check('exportMdFileOnDisk', Boolean(mdPath) && fs.existsSync(mdPath) && fs.statSync(mdPath).size === md.bytes && fs.readFileSync(mdPath, 'utf8') === MD_CONTENT,
    md && { path: mdPath, bytes: md.bytes })
  let mdDownload = { status: 0, text: '' }
  if (md?.filename) {
    try { mdDownload = await jsonFetch(localFileUrl(md.filename), {}, 10_000) } catch (err) { mdDownload = { status: 0, error: String(err) } }
  }
  check('filesDownload', mdDownload.status === 200 && /text\/markdown/.test(mdDownload.headers?.get('content-type') || '') && mdDownload.text === MD_CONTENT,
    { status: mdDownload.status, contentType: mdDownload.headers?.get('content-type'), chars: mdDownload.text?.length })

  // ---------------- export: docx from Markdown
  const docxExport = await postJson('/doc/export', { format: 'docx', filename: `selftest-${STAMP}.docx`, title: 'T-0105b 自检文档', content: MD_CONTENT }, 60_000)
  const docx = docxExport.body
  check('exportDocx', docxExport.status === 200 && docx?.ok === true && docx.format === 'docx' && docx.filename === `selftest-${STAMP}.docx` && docx.bytes > 3000 && docx.filename.endsWith('.docx'), docx)
  let docxMagic = ''
  let docxPy = { error: 'not exported' }
  if (docx?.ok) {
    const buf = fs.readFileSync(filePathOf(docx.filename))
    docxMagic = buf.subarray(0, 4).toString('hex')
    docxPy = pyJson(DOCX_PY, [filePathOf(docx.filename)])
  }
  check('docxMagicAndPythonDocx',
    docxMagic === '504b0304' && !docxPy.error && docxPy.tables >= 1 && docxPy.text.includes('T-0105b 自检文档') &&
    docxPy.text.includes('这是一段中文正文') && docxPy.text.includes('会务服务'),
    { magic: docxMagic, paragraphs: docxPy.paragraphs, tables: docxPy.tables, hasChinese: Boolean(docxPy.text && docxPy.text.includes('会务服务')), error: docxPy.error })

  // ---------------- export: docx from simple HTML (bid artifact style)
  const htmlDocxExport = await postJson('/doc/export', { format: 'docx', filename: `selftest-html-${STAMP}.docx`, content: HTML_CONTENT }, 60_000)
  const htmlDocx = htmlDocxExport.body
  let htmlDocxPy = { error: 'not exported' }
  if (htmlDocx?.ok) htmlDocxPy = pyJson(DOCX_PY, [filePathOf(htmlDocx.filename)])
  check('exportDocxFromHtml',
    htmlDocx?.ok === true && htmlDocx.bytes > 3000 && !htmlDocxPy.error && htmlDocxPy.tables >= 1 &&
    htmlDocxPy.text.includes('投标技术方案') && htmlDocxPy.text.includes('会务服务') && htmlDocxPy.text.includes('12.5 万元') &&
    !htmlDocxPy.text.includes('<h1>') && !htmlDocxPy.text.includes('body{'),
    { ok: htmlDocx?.ok, tables: htmlDocxPy.tables, preview: String(htmlDocxPy.text || '').slice(0, 160), error: htmlDocxPy.error })

  // ---------------- export: xlsx (2-D rows + object rows)
  const xlsxRows = [['项目', '金额（万元）', '备注'], ['会务服务', 12.5, '含税'], ['摄影摄像', 8, ''], ['合计', 20.5, '']]
  const xlsxExport = await postJson('/doc/export', { format: 'xlsx', filename: `selftest-${STAMP}.xlsx`, rows: xlsxRows, sheet_name: '报价明细' }, 60_000)
  const xlsx = xlsxExport.body
  let xlsxMagic = ''
  let xlsxPy = { error: 'not exported' }
  if (xlsx?.ok) {
    xlsxMagic = fs.readFileSync(filePathOf(xlsx.filename)).subarray(0, 4).toString('hex')
    xlsxPy = pyJson(XLSX_PY, [filePathOf(xlsx.filename)])
  }
  check('exportXlsx',
    xlsxExport.status === 200 && xlsx?.ok === true && xlsx.format === 'xlsx' && xlsx.bytes > 3000 && xlsxMagic === '504b0304' &&
    xlsxPy.sheets?.includes('报价明细') && xlsxPy.rows?.[0]?.includes('项目') &&
    xlsxPy.rows?.some((row) => row.includes('会务服务')) && xlsxPy.rows?.some((row) => row.includes('12.5')),
    { ok: xlsx?.ok, bytes: xlsx?.bytes, magic: xlsxMagic, sheets: xlsxPy.sheets, rows: xlsxPy.rows?.length, firstRows: xlsxPy.rows?.slice(0, 3), error: xlsxPy.error })

  const objXlsxExport = await postJson('/doc/export', { format: 'xlsx', filename: `selftest-objects-${STAMP}.xlsx`, rows: [{ 项目: '展板', 数量: 3 }, { 项目: '手册', 数量: 200 }] }, 60_000)
  const objXlsx = objXlsxExport.body
  let objXlsxPy = { error: 'not exported' }
  if (objXlsx?.ok) objXlsxPy = pyJson(XLSX_PY, [filePathOf(objXlsx.filename)])
  check('exportXlsxObjectRows',
    objXlsx?.ok === true && objXlsxPy.rows?.[0]?.join(',') === '项目,数量' &&
    objXlsxPy.rows?.some((row) => row.join(',') === '展板,3') && objXlsxPy.rows?.some((row) => row.join(',') === '手册,200'),
    { ok: objXlsx?.ok, rows: objXlsxPy.rows, error: objXlsxPy.error })

  // ---------------- export: pdf (headless Chrome print-to-pdf, Chinese content)
  const pdfExport = await postJson('/doc/export', { format: 'pdf', filename: `selftest-${STAMP}.pdf`, title: 'T-0105b 自检报告', content: MD_CONTENT }, 150_000)
  const pdf = pdfExport.body
  let pdfMagic = ''
  let pdfSize = 0
  let pdfPy = { error: 'not exported' }
  if (pdf?.ok) {
    const buf = fs.readFileSync(filePathOf(pdf.filename))
    pdfMagic = buf.subarray(0, 5).toString('latin1')
    pdfSize = buf.length
    if (health.export?.pdfRead) pdfPy = pyJson(PDF_PY, [filePathOf(pdf.filename)])
  }
  check('exportPdf',
    pdfExport.status === 200 && pdf?.ok === true && pdf.format === 'pdf' && pdf.bytes === pdfSize && pdfSize > 4096 &&
    pdfMagic === '%PDF-', { ok: pdf?.ok, bytes: pdf?.bytes, magic: pdfMagic, error: pdf?.error })
  if (health.export?.pdfRead) {
    check('pdfHasChineseText', !pdfPy.error && pdfPy.pages >= 1 && /自检报告/.test(pdfPy.text || '') && (pdfPy.text || '').includes('会务服务'),
      { pages: pdfPy.pages, preview: String(pdfPy.text || '').slice(0, 160), error: pdfPy.error })
  } else {
    check('pdfReadOptionalAbsent', true, { skipped: 'pypdf not installed; /doc/read pdf would return unsupported' })
  }

  // ---------------- /doc/read: md / docx / xlsx / pdf / public html / blocked / missing
  const read = (url, timeoutMs = 90_000) => postJson('/doc/read', { url }, timeoutMs)
  if (md?.filename) {
    const r = await read(localFileUrl(md.filename), 15_000)
    check('bridgeReadMd', r.status === 200 && r.body?.ok === true && r.body.format === 'md' && r.body.text === MD_CONTENT && r.body.chars === MD_CONTENT.length && r.body.truncated === false,
      r.body && { ok: r.body.ok, format: r.body.format, chars: r.body.chars, truncated: r.body.truncated, charsMatch: r.body.text === MD_CONTENT })
  } else { check('bridgeReadMd', false, 'md export missing') }
  if (docx?.filename) {
    const r = await read(localFileUrl(docx.filename), 30_000)
    check('bridgeReadDocx', r.body?.ok === true && r.body.format === 'docx' && r.body.text.includes('T-0105b 自检文档') && r.body.text.includes('会务服务'),
      r.body && { ok: r.body.ok, format: r.body.format, chars: r.body.chars, head: r.body.text?.slice(0, 120) })
  } else { check('bridgeReadDocx', false, 'docx export missing') }
  if (xlsx?.filename) {
    const r = await read(localFileUrl(xlsx.filename), 30_000)
    check('bridgeReadXlsx', r.body?.ok === true && r.body.format === 'xlsx' && r.body.text.includes('报价明细') && r.body.text.includes('会务服务') && r.body.text.includes('12.5'),
      r.body && { ok: r.body.ok, format: r.body.format, chars: r.body.chars, head: r.body.text?.slice(0, 160) })
  } else { check('bridgeReadXlsx', false, 'xlsx export missing') }
  if (pdf?.filename && health.export?.pdfRead) {
    const r = await read(localFileUrl(pdf.filename), 30_000)
    check('bridgeReadPdf', r.body?.ok === true && r.body.format === 'pdf' && /自检报告/.test(r.body.text || '') && (r.body.text || '').includes('会务服务'),
      r.body && { ok: r.body.ok, format: r.body.format, chars: r.body.chars, head: r.body.text?.slice(0, 160) })
  }
  try {
    const r = await read('https://example.com', 40_000)
    check('bridgeReadPublicHtml', r.body?.ok === true && r.body.format === 'html' && /Example Domain/.test(r.body.text || '') && r.body.chars > 100,
      r.body && { ok: r.body.ok, format: r.body.format, chars: r.body.chars, head: r.body.text?.slice(0, 100) })
  } catch (err) { check('bridgeReadPublicHtml', false, String(err)) }
  try {
    const r = await read(`${BRIDGE}/health`, 10_000)
    check('bridgeReadBlocksLoopback', r.body?.ok === false && r.body.code === 'blocked_private_address', r.body)
  } catch (err) { check('bridgeReadBlocksLoopback', false, String(err)) }
  try {
    const r = await read(`${BRIDGE}/files/selftest-missing-${STAMP}.md`, 10_000)
    check('bridgeReadMissingFile', r.body?.ok === false && r.body.code === 'not_found', r.body)
  } catch (err) { check('bridgeReadMissingFile', false, String(err)) }

  // ---------------- /files/: download, traversal rejection, missing -> 404
  try {
    const bad1 = await jsonFetch(`${BRIDGE}/files/%2e%2e%2fbridge.py`, {}, 10_000)
    const bad2 = await jsonFetch(`${BRIDGE}/files/..%5cbridge.py`, {}, 10_000)
    check('filesRejectsTraversal',
      (bad1.status === 400 || bad1.status === 404) && (bad2.status === 400 || bad2.status === 404) &&
      bad1.body?.ok === false && bad2.body?.ok === false &&
      !bad1.text.includes('T-0105b') && !bad2.text.includes('T-0105b'),
      { status1: bad1.status, status2: bad2.status, body1: bad1.body, body2: bad2.body })
  } catch (err) { check('filesRejectsTraversal', false, String(err)) }
  try {
    const miss = await jsonFetch(`${BRIDGE}/files/selftest-missing-${STAMP}.md`, {}, 10_000)
    check('filesMissing404', miss.status === 404 && miss.body?.ok === false, { status: miss.status, body: miss.body })
  } catch (err) { check('filesMissing404', false, String(err)) }

  // ---------------- export validation errors
  try {
    const r = await postJson('/doc/export', { format: 'pptx', content: 'x' }, 15_000)
    check('exportInvalidFormat', r.status === 200 && r.body?.ok === false && /invalid format/.test(r.body?.error || ''), r.body)
  } catch (err) { check('exportInvalidFormat', false, String(err)) }
  try {
    const r = await postJson('/doc/export', { format: 'docx', title: '只有标题' }, 15_000)
    check('exportMissingContent', r.body?.ok === false && /content is required/.test(r.body?.error || ''), r.body)
  } catch (err) { check('exportMissingContent', false, String(err)) }
  try {
    const r = await postJson('/doc/export', { format: 'xlsx', content: 'not rows' }, 15_000)
    check('exportXlsxMissingRows', r.body?.ok === false && /rows is required/.test(r.body?.error || ''), r.body)
  } catch (err) { check('exportXlsxMissingRows', false, String(err)) }

  // ---------------- /notify against a local temporary receiver (127.0.0.1 only)
  receiver = await startReceiver()
  const base = `http://127.0.0.1:${receiver.port}`
  const lastRequest = (urlPath) => [...receiver.requests].reverse().find((x) => x.url === urlPath)
  const notify = (payload) => postJson('/notify', payload, 30_000)

  try {
    const r = await notify({ channel: 'webhook', webhook_url: `${base}/webhook`, title: 'T-0105b 通知', text: '这是 webhook 自检正文' })
    const got = lastRequest('/webhook')
    check('notifyWebhookReal',
      r.status === 200 && r.body?.ok === true && r.body.channel === 'webhook' && r.body.delivered === true && r.body.status === 200 &&
      got?.method === 'POST' && got.json?.title === 'T-0105b 通知' && got.json?.text === '这是 webhook 自检正文' &&
      got.json?.source === 'movo-web-tools' && typeof got.json?.ts === 'number' && Math.abs(Date.now() - got.json.ts) < 120_000,
      { response: r.body, received: got?.json })
  } catch (err) { check('notifyWebhookReal', false, String(err)) }

  try {
    const r = await notify({ channel: 'feishu', webhook_url: `${base}/feishu`, title: '飞书标题', text: '飞书正文' })
    const got = lastRequest('/feishu')
    check('notifyFeishuPayload',
      r.body?.ok === true && r.body.channel === 'feishu' && r.body.delivered === true &&
      got?.json?.msg_type === 'text' && got?.json?.content?.text === '飞书标题\n飞书正文',
      { response: r.body, received: got?.json })
  } catch (err) { check('notifyFeishuPayload', false, String(err)) }

  try {
    const r = await notify({ channel: 'wecom', webhook_url: `${base}/wecom`, text: '企微正文' })
    const got = lastRequest('/wecom')
    check('notifyWecomPayload',
      r.body?.ok === true && r.body.channel === 'wecom' && r.body.delivered === true &&
      got?.json?.msgtype === 'text' && got?.json?.text?.content === '企微正文',
      { response: r.body, received: got?.json })
  } catch (err) { check('notifyWecomPayload', false, String(err)) }

  try {
    const r = await notify({ channel: 'dingtalk', webhook_url: `${base}/dingtalk`, title: '钉钉标题', text: '钉钉正文' })
    const got = lastRequest('/dingtalk')
    check('notifyDingtalkPayload',
      r.body?.ok === true && r.body.channel === 'dingtalk' && r.body.delivered === true &&
      got?.json?.msgtype === 'text' && got?.json?.text?.content === '钉钉标题\n钉钉正文',
      { response: r.body, received: got?.json })
  } catch (err) { check('notifyDingtalkPayload', false, String(err)) }

  try {
    const r = await notify({ channel: 'webhook', webhook_url: `${base}/fail`, text: '应当失败' })
    check('notifyWebhookNon2xx', r.status === 200 && r.body?.ok === false && r.body.delivered === false && r.body.status === 500 && /upstream_http_500/.test(r.body.error || ''), r.body)
  } catch (err) { check('notifyWebhookNon2xx', false, String(err)) }

  try {
    const r = await notify({ channel: 'feishu', webhook_url: `${base}/reject`, text: '应当被群机器人拒绝' })
    check('notifyProviderErrcode', r.body?.ok === false && r.body.delivered === false && r.body.status === 200 && /provider_error/.test(r.body.error || ''), r.body)
  } catch (err) { check('notifyProviderErrcode', false, String(err)) }

  try {
    const r = await notify({ channel: 'webhook', webhook_url: 'http://10.255.255.1:9/hook', text: '内网应当被拒绝' })
    check('notifyBlocksPrivate', r.body?.ok === false && r.body.delivered === false && r.body.code === 'blocked_private_address', r.body)
  } catch (err) { check('notifyBlocksPrivate', false, String(err)) }

  try {
    const r = await notify({ channel: 'sms', text: 'x' })
    check('notifyInvalidChannel', r.body?.ok === false && /invalid_channel/.test(r.body.error || ''), r.body)
  } catch (err) { check('notifyInvalidChannel', false, String(err)) }

  try {
    const r = await notify({ channel: 'webhook', webhook_url: `${base}/webhook`, text: '   ' })
    check('notifyMissingText', r.body?.ok === false && /text is required/.test(r.body.error || ''), r.body)
  } catch (err) { check('notifyMissingText', false, String(err)) }

  if (health.notify?.smtp_configured === false) {
    try {
      const r = await notify({ channel: 'email', to: 'selftest@example.invalid', subject: '自检', text: '不应真正发送' })
      check('notifyEmailNotConfigured', r.status === 200 && r.body?.ok === false && r.body.channel === 'email' && r.body.delivered === false && r.body.error === 'smtp_not_configured', r.body)
    } catch (err) { check('notifyEmailNotConfigured', false, String(err)) }
  } else {
    check('notifyEmailNotConfigured', true, { skipped: 'SMTP is configured on this host; no real email sent by selftest' })
  }

  // ---------------- plugin-level execute() against the same live bridge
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

  let pluginMdFilename = ''
  try {
    const r = await fileExport.execute({ format: 'md', filename: `plugin-${STAMP}.md`, content: '# 插件自检\n\n中文正文，file_export → file_read。' })
    pluginMdFilename = r.filename || ''
    check('pluginFileExport', r.ok === true && r.format === 'md' && r.filename === `plugin-${STAMP}.md` && r.bytes > 0 && /\/files\//.test(r.url || ''),
      { ok: r.ok, format: r.format, filename: r.filename, bytes: r.bytes, url: r.url })
  } catch (err) { check('pluginFileExport', false, String(err)) }
  if (pluginMdFilename) {
    try {
      const r = await fileRead.execute({ url: localFileUrl(pluginMdFilename) })
      check('pluginFileRead', r.ok === true && r.format === 'md' && r.text.includes('插件自检') && r.truncated === false,
        { ok: r.ok, format: r.format, chars: r.chars, head: (r.text || '').slice(0, 60) })
    } catch (err) { check('pluginFileRead', false, String(err)) }
  } else { check('pluginFileRead', false, 'no exported file from pluginFileExport') }
  try {
    const r = await fileExport.execute({ format: 'pptx', content: 'x' })
    check('pluginFileExportInvalidFormat', r.ok === false && /format must be one of/.test(r.error || ''), r)
  } catch (err) { check('pluginFileExportInvalidFormat', false, String(err)) }
  try {
    const r = await fileExport.execute({ format: 'docx' })
    check('pluginFileExportMissingContent', r.ok === false && /content is required/.test(r.error || ''), r)
  } catch (err) { check('pluginFileExportMissingContent', false, String(err)) }
  try {
    const r = await fileRead.execute({ url: 'ftp://example.com/a' })
    check('pluginFileReadRejectsNonHttp', r.ok === false && /invalid_url/.test(r.error || ''), r)
  } catch (err) { check('pluginFileReadRejectsNonHttp', false, String(err)) }

  try {
    const r = await notifySend.execute({ channel: 'webhook', webhook_url: `${base}/webhook`, title: '插件通知', text: '插件 webhook 正文' })
    const got = lastRequest('/webhook')
    check('pluginNotifySend', r.ok === true && r.channel === 'webhook' && r.delivered === true && r.status === 200 &&
      got?.json?.text === '插件 webhook 正文' && got?.json?.title === '插件通知',
      { response: r, received: got?.json })
  } catch (err) { check('pluginNotifySend', false, String(err)) }
  try {
    const r = await notifySend.execute({ channel: 'sms', text: 'x' })
    check('pluginNotifyInvalidChannel', r.ok === false && /channel must be one of/.test(r.error || ''), r)
  } catch (err) { check('pluginNotifyInvalidChannel', false, String(err)) }
  try {
    const r = await notifySend.execute({ channel: 'webhook', text: 'x' })
    check('pluginNotifyMissingWebhook', r.ok === false && /webhook_url is required/.test(r.error || ''), r)
  } catch (err) { check('pluginNotifyMissingWebhook', false, String(err)) }

  finish()
}

try {
  await main()
} catch (err) {
  check('selftestCrash', false, String((err && err.stack) || err))
  finish()
}
