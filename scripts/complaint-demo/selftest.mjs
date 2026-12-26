#!/usr/bin/env node
// T-0098 投诉处理单 · 离线自检（不联网、不需要 Docker / MOVO 运行栈 / 模型）。
//
// 覆盖：
//   A. 语法检查：setup.mjs / mock-service.mjs / agent-config.mjs / selftest.mjs 以及模板参考脚本
//   B. Agent 配置静态校验：pages(inline + file 字段) / flows / uiBindings / toolAllowlist / instructions 占位符
//   C. uiBindings 离线求值（复刻 §2.2 语义）：open_form / job / artifact / 修订 artifact / when=false / 无绑定工具
//   D. 表单 HTML 无头自测（vm + 最小 DOM shim）：必填校验、上传状态、提交消息、预填、无 helper 时的降级提示
//   E. mock 业务服务离线端到端：真实 HTTP + 伪造 MOVO Job 网关，验证 建单→进度推送(0→100、阶段、token、404 重试)→
//      状态长轮询→回复草稿→批注修订，凭证字节读取，XSS 转义，所有业务响应都不含 __movo_ui
//   F. 模板清单存在性（scripts/business-template/**）
//
// 运行：
//   & 'D:\develop\dsh\resources\runtime\primary-runtime\dependencies\node\bin\node.exe' `
//     D:\movo-poc\movo\scripts\complaint-demo\selftest.mjs
import fs from 'node:fs'
import path from 'node:path'
import vm from 'node:vm'
import http from 'node:http'
import crypto from 'node:crypto'
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import {
  AGENT_KEY, AGENT_NAME, PAGE_ID, FLOW_ID, JOB_TITLE, TOOL_NAMES,
  compiledToolName, toolDefinitions, buildComplaintAgentConfig, evaluateBindings, containsMovoUi, renderUiTemplate,
} from './agent-config.mjs'
import { createComplaintService, PROGRESS_PLAN, COMPLAINT_TYPES, DEMANDS, FORM_ID, FORM_TITLE } from './mock-service.mjs'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const REPO = path.resolve(HERE, '..', '..')
const NODE = process.execPath
const results = []
let failures = 0

function check(name, ok, detail) {
  results.push({ name, ok: Boolean(ok), detail: detail === undefined ? '' : String(detail).slice(0, 400) })
  if (!ok) failures += 1
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${ok || detail === undefined ? '' : '  → ' + String(detail).slice(0, 400)}`)
}

function section(title) { console.log('\n== ' + title + ' ==') }
const deepEqual = (a, b) => JSON.stringify(a) === JSON.stringify(b)

// ---------------------------------------------------------------------------
// A. syntax
// ---------------------------------------------------------------------------
section('A. syntax (node --check)')
const syntaxFiles = [
  'setup.mjs', 'mock-service.mjs', 'agent-config.mjs', 'selftest.mjs', 'e2e-smoke.mjs',
  path.join('..', 'business-template', 'reference', 'mock-business.mjs'),
  path.join('..', 'business-template', 'reference', 'setup.mjs'),
  path.join('..', 'business-template', 'reference', 'e2e-skeleton.mjs'),
  path.join('..', 'business-template', 'selftest.mjs'),
]
for (const rel of syntaxFiles) {
  const file = path.join(HERE, rel)
  if (!fs.existsSync(file)) { check(`syntax ${rel}`, false, 'missing file'); continue }
  const r = spawnSync(NODE, ['--check', file], { encoding: 'utf8' })
  check(`syntax ${rel}`, r.status === 0, (r.stderr || '').trim().split('\n').slice(0, 3).join(' | '))
}

// ---------------------------------------------------------------------------
// B. agent config
// ---------------------------------------------------------------------------
section('B. agent config (pages / flows / uiBindings / toolAllowlist)')
const html = fs.readFileSync(path.join(HERE, 'complaint-form.html'), 'utf8')
const instructionsTemplate = fs.readFileSync(path.join(HERE, 'instructions.md'), 'utf8')
const fakeIds = { open_form: 'a1b2c3d4e5f60718293a4b5c6d7e8f90', create: 'b1b2c3d4e5f60718293a4b5c6d7e8f90', status: 'c1b2c3d4e5f60718293a4b5c6d7e8f90', draft: 'd1b2c3d4e5f60718293a4b5c6d7e8f90', revise: 'e1b2c3d4e5f60718293a4b5c6d7e8f90' }
const compiledNames = {}
for (const key of Object.keys(TOOL_NAMES)) compiledNames[key] = compiledToolName(fakeIds[key], TOOL_NAMES[key])
const cfg = buildComplaintAgentConfig({ compiledNames, html, instructionsTemplate })
const cfgJson = JSON.stringify(cfg)

check('compiled tool name format askai_http_<name>_<10 hex>', Object.values(compiledNames).every((n) => /^askai_http_complaint_[a-z_]+_[0-9a-f]{10}$/.test(n)), Object.values(compiledNames).join(', '))
check('compiledToolName digest matches independent sha256', compiledNames.create.endsWith(crypto.createHash('sha256').update(`http:${fakeIds.create}:${TOOL_NAMES.create}`).digest('hex').slice(0, 10)))
check('agent key/name', cfg.key === 'complaint-desk' && cfg.name === AGENT_NAME, `${cfg.key} / ${cfg.name}`)
check('no DSH plugin (pluginIds empty)', Array.isArray(cfg.pluginIds) && cfg.pluginIds.length === 0)
check('toolAllowlist = 5 compiled names', deepEqual(cfg.toolAllowlist, [compiledNames.open_form, compiledNames.create, compiledNames.status, compiledNames.draft, compiledNames.revise]))
check('instructions has no unresolved placeholders', !/\{\{[A-Z_]+\}\}/.test(cfg.instructions))
check('instructions mentions every compiled tool name', Object.values(compiledNames).every((n) => cfg.instructions.includes(n)))
check('instructions states fixed order & gate hints', /先开表单/.test(cfg.instructions) && /\[交互页提交\]/.test(cfg.instructions) && /不要调用「建单」/.test(cfg.instructions) && /ready:true/.test(cfg.instructions) && /修订回复/.test(cfg.instructions))
check('config JSON never contains __movo_ui', !cfgJson.includes('__movo_ui'))

const page = cfg.pages[0]
const fields = page.schema.fields
const voucher = fields.find((f) => f.name === 'vouchers')
check('page id/title/display inline/ttl', page.id === PAGE_ID && page.title === '提交投诉信息' && page.display === 'inline' && page.ttlSeconds === 1800)
check('schema required fields', deepEqual(fields.filter((f) => f.required).map((f) => f.name), ['complaintType', 'orderNo', 'contactName', 'contactPhone', 'demand', 'description', 'vouchers']))
check('schema types', fields.find((f) => f.name === 'complaintType').type === 'select' && fields.find((f) => f.name === 'demand').type === 'select' && fields.find((f) => f.name === 'description').type === 'textarea')
check('voucher field type=file required options', voucher.type === 'file' && voucher.required === true && deepEqual(voucher.options, { maxFiles: 3, maxSizeMb: 10, accept: ['image/*', 'application/pdf', '.pdf'] }))
check('page html embedded unchanged', page.html === html && html.length > 5000)
check('flow = open_form → job → artifact', cfg.flows.length === 1 && cfg.flows[0].id === FLOW_ID && deepEqual(cfg.flows[0].steps, [{ type: 'open_form', pageId: PAGE_ID }, { type: 'job' }, { type: 'artifact' }]))

const bindings = cfg.uiBindings
check('uiBindings length 4, one per UI tool, status tool unbound', bindings.length === 4 && deepEqual(bindings.map((b) => b.tool), [compiledNames.open_form, compiledNames.create, compiledNames.draft, compiledNames.revise]) && !bindings.some((b) => b.tool === compiledNames.status))
check('uiBindings all guarded by when=$.ok', bindings.every((b) => b.when === '$.ok'))
check('uiBindings types literal', bindings.map((b) => b.ui.type).join(',') === 'open_form,job,artifact,artifact')
check('uiBindings within limits & no forbidden path segments', bindings.every((b) => JSON.stringify(b.ui).length <= 64000) && !/__proto__|constructor|prototype/.test(JSON.stringify(bindings)))
check('job binding maps ticketId/callbackToken', bindings[1].ui.jobId === '$.ticketId' && bindings[1].ui.pushToken === '$.callbackToken' && bindings[1].ui.title === JOB_TITLE)
check('draft binding maps title + data.html/summary', deepEqual(bindings[2].ui, { type: 'artifact', title: '$.title', data: { html: '$.draftHtml', summary: '$.summary' } }))
check('revise binding maps documentRef → artifactId', bindings[3].ui.artifactId === '$.documentRef' && bindings[3].ui.data.html === '$.draftHtml')
check('all bindings tools are in toolAllowlist', bindings.every((b) => cfg.toolAllowlist.includes(b.tool)))

// ---------------------------------------------------------------------------
// C. uiBindings offline evaluation
// ---------------------------------------------------------------------------
section('C. uiBindings evaluation (offline replica of §2.2)')
const hex32 = '0123456789abcdef0123456789abcdef'
const sample = {
  intent: { ok: true, formId: FORM_ID, title: FORM_TITLE, summary: '请填写投诉信息并上传相关凭证。', requiredFields: ['complaintType'] },
  create: { ok: true, ticketId: 'CPT-20261226-ABCDEF01', callbackToken: 'cbt_' + hex32, status: 'accepted', stage: '受理', percent: 0, message: '投诉已受理' },
  draft: { ok: true, ticketId: 'CPT-20261226-ABCDEF01', title: '关于订单 MO202612260001 的投诉处理回复', summary: '经核实…', draftHtml: '<!doctype html><html><body><article>回复</article></body></html>', replyVersion: 1 },
  revise: { ok: true, ticketId: 'CPT-20261226-ABCDEF01', documentRef: 'art_0123456789abcdef', title: '关于订单 MO202612260001 的投诉处理回复', summary: '第 2 版', draftHtml: '<!doctype html><html><body><article>修订</article></body></html>', replyVersion: 2 },
  status: { ok: true, ticketId: 'CPT-20261226-ABCDEF01', status: 'processing', stage: '核实', percent: 48, ready: false },
  failed: { ok: false, code: 'invalid_request', message: '投诉信息不完整' },
  notReady: { ok: false, code: 'not_ready', ticketId: 'CPT-20261226-ABCDEF01' },
}
const frozen = JSON.parse(JSON.stringify(sample))
const rForm = evaluateBindings(bindings, compiledNames.open_form, sample.intent)
const rJob = evaluateBindings(bindings, compiledNames.create, sample.create)
const rDraft = evaluateBindings(bindings, compiledNames.draft, sample.draft)
const rRev = evaluateBindings(bindings, compiledNames.revise, sample.revise)
const rStatus = evaluateBindings(bindings, compiledNames.status, sample.status)
const rFail = evaluateBindings(bindings, compiledNames.create, sample.failed)
const rNotReady = evaluateBindings(bindings, compiledNames.draft, sample.notReady)
check('open_form directive', deepEqual(rForm.directive, { type: 'open_form', title: FORM_TITLE, pageId: FORM_ID, data: {} }), JSON.stringify(rForm))
check('job directive', deepEqual(rJob.directive, { type: 'job', title: JOB_TITLE, jobId: sample.create.ticketId, pushToken: sample.create.callbackToken }))
check('artifact directive (first version: no artifactId)', deepEqual(rDraft.directive, { type: 'artifact', title: sample.draft.title, data: { html: sample.draft.draftHtml, summary: sample.draft.summary } }))
check('artifact directive (revision: artifactId=documentRef)', deepEqual(rRev.directive, { type: 'artifact', artifactId: sample.revise.documentRef, title: sample.revise.title, data: { html: sample.revise.draftHtml, summary: sample.revise.summary } }))
check('when=false → no directive', rFail.directive === undefined && rFail.skipped === 'when_false')
check('not_ready draft → no directive', rNotReady.directive === undefined && rNotReady.skipped === 'when_false')
check('tool without binding → no directive', rStatus.directive === undefined && rStatus.skipped === 'no_binding')
check('evaluating bindings does not mutate business JSON', deepEqual(sample, frozen))
check('when path missing → skipped (no throw)', (() => { try { return evaluateBindings(bindings, compiledNames.create, { ticketId: 'x' }).skipped === 'when_missing' } catch { return false } })())
check('escaped literal $$. supported', renderUiTemplate({ x: '$$.literal' }, {}).x === '$.literal')
check('sample business JSON has no __movo_ui', Object.values(sample).every((v) => !containsMovoUi(v)))

// ---------------------------------------------------------------------------
// D. form HTML headless self-test
// ---------------------------------------------------------------------------
section('D. complaint-form.html headless (vm + DOM shim)')
const formHtml = html
check('html: file input uses helper contract', /<input[^>]*id="f-vouchers"[^>]*data-bind="vouchers"[^>]*type="file"[^>]*multiple[^>]*accept="image\/\*,\s*\.pdf"/.test(formHtml))
check('html: all required fields present with data-bind', ['complaintType', 'orderNo', 'contactName', 'contactPhone', 'demand', 'description'].every((k) => formHtml.includes(`data-bind="${k}"`)))
check('html: no same-origin storage / fetch / external script', !/localStorage|sessionStorage|fetch\s*\(/.test(formHtml.replace(/<!--[\s\S]*?-->/g, '')) && !/<script[^>]+src=/.test(formHtml) && !/allow-same-origin/.test(formHtml))
check('html: no __movo_ui anywhere', !formHtml.includes('__movo_ui'))
check('html: posts movo:form-submit & movo:form-ready', formHtml.includes("type: 'movo:form-submit'") && formHtml.includes("type: 'movo:form-ready'"))
check('html: uses window.MovoForm helper only (no own upload protocol)', formHtml.includes('window.MovoForm') && /movo:file-upload-request/.test(formHtml) === false)

function loadForm(movo) {
  const m = formHtml.match(/<script>([\s\S]*?)<\/script>/)
  if (!m) throw new Error('inline script not found')
  const mkEl = (id, tag, extra = {}) => ({
    id, tagName: String(tag).toUpperCase(), value: '', textContent: '', className: '',
    disabled: false, options: [], attrs: {}, listeners: {},
    getAttribute(name) { return this.attrs[name] === undefined ? null : this.attrs[name] },
    setAttribute(name, value) { this.attrs[name] = String(value) },
    addEventListener(type, fn) { (this.listeners[type] || (this.listeners[type] = [])).push(fn) },
    click() { (this.listeners.click || []).forEach((fn) => fn({ target: this })) },
    ...extra,
  })
  const ids = {
    'f-complaintType': mkEl('f-complaintType', 'select'),
    'f-orderNo': mkEl('f-orderNo', 'input'),
    'f-contactName': mkEl('f-contactName', 'input'),
    'f-contactPhone': mkEl('f-contactPhone', 'input'),
    'f-demand': mkEl('f-demand', 'select'),
    'f-description': mkEl('f-description', 'textarea'),
    'f-vouchers': mkEl('f-vouchers', 'input', { attrs: { 'data-bind': 'vouchers', type: 'file' } }),
    'file-state': mkEl('file-state', 'div'),
    'hint': mkEl('hint', 'span'),
    'submit': mkEl('submit', 'button', { disabled: true }),
  }
  const bindNodes = { vouchers: ids['f-vouchers'] }
  const docListeners = {}
  const document = {
    getElementById: (id) => ids[id] || null,
    querySelector: (sel) => {
      if (sel.startsWith('#')) return ids[sel.slice(1)] || null
      const mm = sel.match(/^\[data-bind="([^"]+)"\]$/)
      return mm ? (bindNodes[mm[1]] || null) : null
    },
    querySelectorAll: (sel) => { const one = document.querySelector(sel); return one ? [one] : [] },
    addEventListener: (type, fn) => { (docListeners[type] || (docListeners[type] = [])).push(fn) },
  }
  const parentMessages = []
  const winListeners = {}
  const timers = []
  const sandbox = {
    document, console,
    setInterval: (fn, ms) => { const t = setInterval(fn, ms); if (t && t.unref) t.unref(); timers.push(t); return t },
    clearInterval: (t) => clearInterval(t),
    parent: { postMessage: (msg) => parentMessages.push(msg) },
    addEventListener: (type, fn) => { (winListeners[type] || (winListeners[type] = [])).push(fn) },
    MovoForm: movo,
  }
  sandbox.window = sandbox
  vm.createContext(sandbox)
  vm.runInContext(m[1], sandbox, { filename: 'complaint-form.inline.js' })
  return { sandbox, api: sandbox.__complaintForm, ids, parentMessages, winListeners, docListeners, timers, movo }
}

const VALID = {
  complaintType: '商品质量问题', orderNo: 'MO202612260001', contactName: '张三', contactPhone: '13800000000',
  demand: '退款', description: '收到的商品有明显划痕，申请退货退款。',
}
const fileRef = { fileId: 'upl_abc123', name: '破损商品照片.jpg', size: 2048, mime: 'image/jpeg', url: 'http://127.0.0.1/askai-api/api/uploads/upl_abc123?sig=x' }
const movoStub = {
  _state: 'idle', _files: [], _subs: [],
  state(bind) { return bind === 'vouchers' ? this._state : 'idle' },
  getFiles(bind) { return bind === 'vouchers' ? this._files.slice() : [] },
  onChange(bind, fn) { if (bind === 'vouchers') this._subs.push(fn) },
}
let form = loadForm(movoStub)
check('form: ready message posted', form.parentMessages.some((m) => m.type === 'movo:form-ready' && m.pageId === 'complaint-form'))
check('form: registered MovoForm.onChange', movoStub._subs.length === 1)
check('form: initial state invalid (complaintType)', form.api.problemOf(form.api.collect()) === '请选择投诉类型' && form.ids.submit.disabled === true)
form.api.fill(VALID)
movoStub._state = 'idle'; movoStub._files = []; form.api.refresh()
check('form: missing voucher blocks submit', form.api.problemOf(form.api.collect()) === '请上传至少 1 份投诉凭证' && form.ids.submit.disabled === true && form.ids.hint.textContent.includes('凭证'))
movoStub._state = 'uploading'; form.api.refresh()
check('form: uploading voucher blocks submit with hint', form.api.problemOf(form.api.collect()) === '凭证上传中，请稍候…' && form.ids['file-state'].textContent.includes('上传中'))
movoStub._state = 'error'; form.api.refresh()
check('form: upload error blocks submit', form.api.problemOf(form.api.collect()) === '凭证上传失败，请重新选择文件' && form.ids['file-state'].className.includes('bad'))
movoStub._state = 'done'; movoStub._files = [fileRef]; form.api.refresh()
check('form: valid when all fields + uploaded voucher present', form.api.problemOf(form.api.collect()) === '' && form.ids.submit.disabled === false, form.ids.hint.textContent)
check('form: helper status text shows uploaded file name', form.ids['file-state'].textContent.includes('已上传 1 份凭证') && form.ids['file-state'].textContent.includes('破损商品照片.jpg'))
movoStub._files = [fileRef, { ...fileRef, fileId: 'f2' }, { ...fileRef, fileId: 'f3' }, { ...fileRef, fileId: 'f4' }]; form.api.refresh()
check('form: more than 3 vouchers rejected', form.api.problemOf(form.api.collect()) === '最多上传 3 份凭证')
movoStub._files = [fileRef]; form.api.refresh()
form.api.fill({ ...VALID, contactPhone: '12345' }); form.api.refresh()
check('form: invalid phone rejected', form.api.problemOf(form.api.collect()) === '请填写正确的 11 位手机号' && form.ids.submit.disabled === true)
form.api.fill({ ...VALID, description: '太短' }); form.api.refresh()
check('form: short description rejected', form.api.problemOf(form.api.collect()).includes('至少 5 个字'))
form.api.fill(VALID); form.api.refresh()
form.api.submit()
const submitMsgs = form.parentMessages.filter((m) => m.type === 'movo:form-submit')
check('form: submit posts exactly one movo:form-submit', submitMsgs.length === 1, JSON.stringify(submitMsgs).slice(0, 200))
const sm = submitMsgs[0] || {}
check('form: submit payload shape (pageId/action/values/labels)', sm.pageId === 'complaint-form' && sm.action === 'submit_complaint' && deepEqual(Object.keys(sm.values).sort(), ['complaintType', 'contactName', 'contactPhone', 'demand', 'description', 'orderNo']) && sm.labels.vouchers === '投诉凭证')
check('form: page leaves vouchers to host helper (not self-assembled)', sm.values && sm.values.vouchers === undefined)
check('form: after submit button disabled & second click is a no-op', form.ids.submit.disabled === true && (form.api.submit(), form.parentMessages.filter((m) => m.type === 'movo:form-submit').length === 1))
form = loadForm(movoStub)
form.api.fill({ ...VALID, orderNo: 'MO202612269999' }); movoStub._state = 'done'; movoStub._files = [fileRef]; form.api.fill({ prefill: { complaintType: '其他问题', orderNo: 'MO-PREFILL' } })
check('form: prefill fills only empty fields', form.api.collect().complaintType === '其他问题' && form.api.collect().orderNo === 'MO-PREFILL')
form.winListeners.message.forEach((fn) => fn({ data: { type: 'movo:form-init', data: { prefill: { contactName: '李四' } } } }))
check('form: movo:form-init resets submitted state and applies prefill', form.api.collect().contactName === '李四' && form.api.submitted === false)
let formNoHelper = loadForm(undefined)
formNoHelper.api.fill(VALID)
check('form: without MovoForm helper shows in-dialog hint & cannot submit', formNoHelper.api.problemOf(formNoHelper.api.collect()) === '请在对话中打开本表单并上传投诉凭证' && formNoHelper.ids.submit.disabled === true)
formNoHelper.api.submit()
check('form: without helper no submit message is posted', !formNoHelper.parentMessages.some((m) => m.type === 'movo:form-submit'))
formNoHelper.timers.forEach((t) => clearInterval(t))
form.timers.forEach((t) => clearInterval(t))

// ---------------------------------------------------------------------------
// E. mock business service offline E2E (real HTTP + fake MOVO job gateway)
// ---------------------------------------------------------------------------
section('E. mock business service offline E2E (real HTTP)')
const gatewayLog = []
let failFirstJobPushOnce = true
const gateway = http.createServer(async (req, res) => {
  const chunks = []
  for await (const c of req) chunks.push(c)
  let body = {}
  try { body = JSON.parse(Buffer.concat(chunks).toString('utf8')) } catch { /* ignore */ }
  const m = String(req.url || '').match(/^\/askai-api\/api\/jobs\/([^/]+)\/progress$/)
  if (req.method !== 'POST' || !m) {
    gatewayLog.push({ url: req.url, method: req.method, status: 404, token: req.headers['x-movo-job-token'], body })
    res.writeHead(404, { 'content-type': 'application/json' }); res.end('{"detail":{"code":"not_found"}}'); return
  }
  if (failFirstJobPushOnce) {
    failFirstJobPushOnce = false
    gatewayLog.push({ url: req.url, method: req.method, status: 404, token: req.headers['x-movo-job-token'], body, jobId: decodeURIComponent(m[1]) })
    res.writeHead(404, { 'content-type': 'application/json' }); res.end('{"detail":{"code":"job_not_found","message":"job not found"}}'); return
  }
  const jobId = decodeURIComponent(m[1])
  gatewayLog.push({ url: req.url, method: req.method, status: 200, token: req.headers['x-movo-job-token'], body, jobId })
  res.writeHead(200, { 'content-type': 'application/json' }); res.end(JSON.stringify({ ok: true, jobId, seq: gatewayLog.length }))
})
await new Promise((resolve) => gateway.listen(0, '127.0.0.1', resolve))
const gatewayUrl = `http://127.0.0.1:${gateway.address().port}`

const voucherBytes = Buffer.from('fake-voucher-bytes-for-complaint-demo', 'utf8')
const voucherServer = http.createServer((req, res) => {
  if (req.url === '/voucher.jpg') { res.writeHead(200, { 'content-type': 'image/jpeg' }); res.end(voucherBytes); return }
  res.writeHead(404); res.end('no')
})
await new Promise((resolve) => voucherServer.listen(0, '127.0.0.1', resolve))
const voucherUrl = `http://127.0.0.1:${voucherServer.address().port}/voucher.jpg`

const service = createComplaintService({ port: 0, host: '127.0.0.1', gatewayBaseUrl: gatewayUrl, pushEnabled: true, initialDelayMs: 40, stepMs: 12, pushMaxAttempts: 5, pushRetryMs: 8, quiet: true })
const svcUrl = (await service.start()).url
const seenJson = []
async function req(method, p, body, headers) {
  const h = { Accept: 'application/json', ...(headers || {}) }
  let payload
  if (body !== undefined) { h['Content-Type'] = 'application/json'; payload = typeof body === 'string' ? body : JSON.stringify(body) }
  const res = await fetch(svcUrl + p, { method, headers: h, body: payload })
  const text = await res.text()
  let json
  try { json = JSON.parse(text); seenJson.push(json) } catch { json = { _raw: text } }
  return { status: res.status, json, text }
}
const waitUntil = async (fn, timeoutMs = 8000) => {
  const start = Date.now()
  while (Date.now() - start < timeoutMs) { if (await fn()) return true; await new Promise((r) => setTimeout(r, 25)) }
  return false
}

const health = await req('GET', '/health')
check('mock: GET /health', health.status === 200 && health.json.ok === true && health.json.service === 'complaint-demo-mock' && health.json.formId === 'complaint-form' && !containsMovoUi(health.json))
const intent = await req('POST', '/api/complaint-form-intent', { topic: '商品质量问题' })
check('mock: POST /api/complaint-form-intent business JSON', intent.status === 200 && intent.json.ok === true && intent.json.formId === 'complaint-form' && intent.json.title === '提交投诉信息' && !containsMovoUi(intent.json))
check('mock: intent maps to open_form via uiBindings', deepEqual(evaluateBindings(bindings, compiledNames.open_form, intent.json).directive, { type: 'open_form', title: '提交投诉信息', pageId: 'complaint-form', data: {} }))
const bad = await req('POST', '/api/complaints', { complaintType: '不存在', contactPhone: '123' })
check('mock: invalid create → 200 {ok:false, code:invalid_request, fields}', bad.status === 200 && bad.json.ok === false && bad.json.code === 'invalid_request' && Array.isArray(bad.json.fields) && bad.json.fields.length >= 3)
const badJson = await req('POST', '/api/complaints', '{not json')
check('mock: malformed JSON → 400 invalid_json', badJson.status === 400 && badJson.json.ok === false && badJson.json.code === 'invalid_json')

const COMPLAINT = {
  complaintType: '商品质量问题', orderNo: 'MO202612260001', contactName: '张三', contactPhone: '13800000000', demand: '退款',
  description: '收到的商品外包装破损，商品表面有明显划痕，申请退货退款。',
  vouchers: [
    { fileId: 'upl_abc123', name: '破损商品照片.jpg', size: voucherBytes.length, mime: 'image/jpeg', url: voucherUrl },
    { fileId: 'upl_def456', name: '订单截图.png', size: 100, mime: 'image/png' },
  ],
}
const created = await req('POST', '/api/complaints', COMPLAINT)
const cj = created.json
check('mock: create complaint → {ok, ticketId, callbackToken, ...}', created.status === 200 && cj.ok === true && /^CPT-\d{8}-[A-F0-9]{8}$/.test(cj.ticketId) && /^cbt_[a-f0-9]{32}$/.test(cj.callbackToken) && cj.status === 'accepted' && cj.stage === '受理' && cj.percent === 0, JSON.stringify(cj).slice(0, 240))
check('mock: create response has no __movo_ui; real voucher bytes read via signed url', !containsMovoUi(cj) && cj.voucherCount === 2 && cj.vouchersReadable === 1)
check('mock: job directive mapped from create JSON', deepEqual(evaluateBindings(bindings, compiledNames.create, cj).directive, { type: 'job', title: JOB_TITLE, jobId: cj.ticketId, pushToken: cj.callbackToken }))
const ticketId = cj.ticketId

// push sequence
const pushed = await waitUntil(() => gatewayLog.filter((e) => e.jobId === ticketId && e.status === 200).length >= PROGRESS_PLAN.length)
check('mock: 8 progress pushes reached MOVO job endpoint (after a 404 retry)', pushed, JSON.stringify(gatewayLog.filter((e) => e.jobId === ticketId).map((e) => `${e.status}:${e.body.percent}`)))
const failedOnce = gatewayLog.find((e) => e.jobId === ticketId && e.status === 404)
check('mock: first push retried after 404 job_not_found', Boolean(failedOnce) && failedOnce.body.percent === PROGRESS_PLAN[0].percent)
const okPushes = gatewayLog.filter((e) => e.jobId === ticketId && e.status === 200)
check('mock: progress 0→100 strictly increasing', deepEqual(okPushes.map((e) => e.body.percent), PROGRESS_PLAN.map((s) => s.percent)) && deepEqual(okPushes.map((e) => e.body.percent), [5, 15, 32, 48, 64, 80, 92, 100]))
check('mock: stage order 受理→核实→处理→回复草稿', deepEqual(okPushes.map((e) => e.body.stage), ['受理', '受理', '核实', '核实', '处理', '处理', '回复草稿', '回复草稿']))
check('mock: final push status=done + detail.replyReady', okPushes.at(-1).body.status === 'done' && okPushes.at(-1).body.detail.replyReady === true && okPushes.at(-1).body.detail.ticketId === ticketId)
check('mock: running pushes feel running; title=投诉处理进度', okPushes.slice(0, -1).every((e) => e.body.status === 'running' && e.body.title === '投诉处理进度'))
check('mock: pushes carry x-movo-job-token = callbackToken', okPushes.every((e) => e.token === cj.callbackToken) && gatewayLog.every((e) => e.body && typeof e.body === 'object'))
check('mock: push URL = /askai-api/api/jobs/{ticketId}/progress', okPushes.every((e) => e.url === `/askai-api/api/jobs/${ticketId}/progress`))

const status = await req('GET', `/api/complaints/${ticketId}?waitSeconds=5`)
check('mock: status long-poll returns ready=true, percent=100, no token leak', status.status === 200 && status.json.ok === true && status.json.ready === true && status.json.replyReady === true && status.json.status === 'done' && status.json.percent === 100 && status.json.stage === '回复草稿' && !('callbackToken' in status.json) && !JSON.stringify(status.json).includes(cj.callbackToken) && !containsMovoUi(status.json))
const vc = (status.json.voucherChecks || [])
check('mock: voucher read-back verified (bytes + sha256 + readable=false without url)', vc.length === 2 && vc[0].readable === true && vc[0].bytes === voucherBytes.length && vc[0].sha256 === crypto.createHash('sha256').update(voucherBytes).digest('hex').slice(0, 16) && vc[1].readable === false && vc[1].reason === 'no_url', JSON.stringify(vc))
check('mock: status tool has no uiBinding → no directive', evaluateBindings(bindings, compiledNames.status, status.json).directive === undefined)

const draft = await req('GET', `/api/complaints/${ticketId}/reply-draft`)
const dj = draft.json
check('mock: reply draft {ok,title,summary,draftHtml}', draft.status === 200 && dj.ok === true && dj.ticketId === ticketId && dj.title.includes('MO202612260001') && dj.title.length <= 200 && dj.summary.length > 10 && dj.replyVersion === 1)
check('mock: draftHtml is self-contained static HTML (no script/external refs)', typeof dj.draftHtml === 'string' && dj.draftHtml.startsWith('<!doctype html>') && dj.draftHtml.includes('</html>') && !/<script/i.test(dj.draftHtml) && !/<link\b/i.test(dj.draftHtml) && !/https?:\/\//i.test(dj.draftHtml))
check('mock: draftHtml contains ticket/order/contact/stages', [ticketId, 'MO202612260001', '张三', '受理', '核实', '处理', '回复草稿', '退款'].every((s) => dj.draftHtml.includes(s)))
check('mock: draft response has no __movo_ui', !containsMovoUi(dj))
check('mock: draft maps to artifact directive (no artifactId on first version)', (() => { const d = evaluateBindings(bindings, compiledNames.draft, dj).directive; return d && d.type === 'artifact' && d.title === dj.title && d.data.html === dj.draftHtml && d.data.summary === dj.summary && d.artifactId === undefined })())

const XSS_DESC = '测试 <script>alert(1)</script> & "引号" 的投诉描述'
const xss = await req('POST', '/api/complaints', { ...COMPLAINT, orderNo: 'MO-XSS-0001', description: XSS_DESC, vouchers: [{ fileId: 'upl_xss', name: '<img src=x onerror=alert(1)>', size: 1, mime: 'image/png' }] })
check('mock: second complaint created', xss.json.ok === true)
const xssStatus = await req('GET', `/api/complaints/${xss.json.ticketId}?waitSeconds=5`)
const xssDraft = await req('GET', `/api/complaints/${xss.json.ticketId}/reply-draft`)
check('mock: HTML-escapes user text in draft (no raw script/img injection)', xssStatus.json.ready === true && xssDraft.json.ok === true && !xssDraft.json.draftHtml.includes('<script>alert(1)</script>') && xssDraft.json.draftHtml.includes('&lt;script&gt;alert(1)&lt;/script&gt;') && xssDraft.json.draftHtml.includes('&lt;img src=x onerror=alert(1)&gt;') && !/<img\b/i.test(xssDraft.json.draftHtml))

const badRef = await req('POST', `/api/complaints/${ticketId}/reply-revision`, { documentRef: 'not-an-artifact', revisionNote: '改一下' })
check('mock: revision rejects invalid documentRef', badRef.json.ok === false && badRef.json.code === 'invalid_document_ref')
const noNote = await req('POST', `/api/complaints/${ticketId}/reply-revision`, { documentRef: 'art_0123456789abcdef', revisionNote: '' })
check('mock: revision requires revisionNote', noNote.json.ok === false && noNote.json.code === 'missing_revision_note')
const rev = await req('POST', `/api/complaints/${ticketId}/reply-revision`, { documentRef: 'art_0123456789abcdef', revisionNote: '补充 24 小时内电话回访的承诺' })
const rj = rev.json
check('mock: revision → {ok, documentRef echoed, title, summary, draftHtml, replyVersion:2}', rev.status === 200 && rj.ok === true && rj.documentRef === 'art_0123456789abcdef' && rj.title === dj.title && rj.replyVersion === 2 && rj.summary.includes('第 2 版'))
check('mock: revised draftHtml adds 修订说明 with escaped note', rj.draftHtml.includes('修订说明') && rj.draftHtml.includes('补充 24 小时内电话回访的承诺') && rj.draftHtml.includes('第 2 版') && !containsMovoUi(rj))
check('mock: revision maps to artifact directive with artifactId=documentRef', (() => { const d = evaluateBindings(bindings, compiledNames.revise, rj).directive; return d && d.type === 'artifact' && d.artifactId === 'art_0123456789abcdef' && d.title === rj.title && d.data.html === rj.draftHtml && d.data.summary === rj.summary })())
const rev2 = await req('POST', `/api/complaints/${ticketId}/reply-revision`, { documentRef: 'art_0123456789abcdef', revisionNote: '再补充一句致歉' })
check('mock: second revision bumps replyVersion to 3', rev2.json.ok === true && rev2.json.replyVersion === 3 && rev2.json.draftHtml.includes('第 3 版'))
const unknown = await req('GET', '/api/complaints/CPT-20261226-00000000?waitSeconds=0')
check('mock: unknown ticket → ok:false not_found', unknown.json.ok === false && unknown.json.code === 'not_found')
const unknownDraft = await req('GET', '/api/complaints/CPT-20261226-00000000/reply-draft')
check('mock: unknown ticket draft → ok:false not_found', unknownDraft.json.ok === false && unknownDraft.json.code === 'not_found')
const unknownRev = await req('POST', '/api/complaints/CPT-20261226-00000000/reply-revision', { documentRef: 'art_0123456789abcdef', revisionNote: 'x' })
check('mock: unknown ticket revision → ok:false not_found', unknownRev.json.ok === false && unknownRev.json.code === 'not_found')

// not-ready path on a slower service instance
const slow = createComplaintService({ port: 0, host: '127.0.0.1', gatewayBaseUrl: gatewayUrl, pushEnabled: true, initialDelayMs: 500, stepMs: 20, quiet: true })
const slowUrl = (await slow.start()).url
const slowCreate = await (await fetch(slowUrl + '/api/complaints', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(COMPLAINT) })).json()
const early = await (await fetch(`${slowUrl}/api/complaints/${slowCreate.ticketId}/reply-draft`)).json()
check('mock: draft before done → ok:false not_ready (no artifact directive)', early.ok === false && early.code === 'not_ready' && evaluateBindings(bindings, compiledNames.draft, early).directive === undefined)
const earlyStatus = await (await fetch(`${slowUrl}/api/complaints/${slowCreate.ticketId}?waitSeconds=0`)).json()
check('mock: status during processing → ready:false', earlyStatus.ok === true && earlyStatus.ready === false && ['accepted', 'processing'].includes(earlyStatus.status))
const slowDone = await (await fetch(`${slowUrl}/api/complaints/${slowCreate.ticketId}?waitSeconds=8`)).json()
check('mock: status long-poll waits until done', slowDone.ready === true && slowDone.percent === 100)
await slow.stop()

// no-push header path (used by setup.mjs smoke)
const noPush = await req('POST', '/api/complaints', COMPLAINT, { 'x-mock-no-push': '1' })
check('mock: x-mock-no-push skips pushes & completes immediately', noPush.json.ok === true && service.tickets.get(noPush.json.ticketId).done === true && gatewayLog.every((e) => e.jobId !== noPush.json.ticketId))

check('mock: every captured JSON response is free of __movo_ui', seenJson.length >= 15 && seenJson.every((j) => !containsMovoUi(j)), `${seenJson.length} responses`)
check('mock: compose route rejects unknown paths', (await req('GET', '/nope')).status === 404)

await service.stop()
gateway.close(); voucherServer.close()

// ---------------------------------------------------------------------------
// F. template checklist presence
// ---------------------------------------------------------------------------
section('F. scripts/business-template/** checklist presence')
const tpl = path.join(REPO, 'scripts', 'business-template')
for (const rel of ['README.md', 'CHECKLIST.md', 'selftest.mjs', path.join('reference', 'README.md'), path.join('reference', 'mock-business.mjs'), path.join('reference', 'form.html'), path.join('reference', 'instructions.md'), path.join('reference', 'setup.mjs'), path.join('reference', 'e2e-skeleton.mjs')]) {
  check(`template: ${rel.replace(/\\/g, '/')}`, fs.existsSync(path.join(tpl, rel)) && fs.statSync(path.join(tpl, rel)).size > 0)
}
const checklist = fs.existsSync(path.join(tpl, 'CHECKLIST.md')) ? fs.readFileSync(path.join(tpl, 'CHECKLIST.md'), 'utf8') : ''
for (const needle of ['external HTTP', 'uiBindings', 'file', 'MovoForm', 'setup.mjs', 'node --check', 'E2E']) {
  check(`template checklist mentions ${needle}`, checklist.includes(needle))
}

// ---------------------------------------------------------------------------
console.log(`\n${failures === 0 ? 'SELFTEST OK' : 'SELFTEST FAILED'} — ${results.length - failures}/${results.length} checks passed`)
process.exit(failures === 0 ? 0 : 1)
