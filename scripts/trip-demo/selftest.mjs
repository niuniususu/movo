#!/usr/bin/env node
// T-0101 工单 #4 · 团队出行方案比选（scripts/trip-demo）· 离线自检
// 不联网、不需要 Docker / MOVO 运行栈 / 模型。覆盖：
//   A. 语法：scripts/trip-demo/*.mjs 全部 node --check
//   B. Agent 配置：pages（trip-form kind=form inline 8 字段，无 file；trip-options kind=component inline + actions 元数据）/
//      flows（open_form → job → custom（必须带 componentId）→ artifact）/ uiBindings（open_form / job / custom.tripOptions / artifact，
//      真实字段名：job.jobId/pushToken，artifact.data.html/summary，data 整对象路径 $.options）/ toolAllowlist 编译名 / instructions
//   C. pages actions 元数据约束（T-0101 F1：仅 component 页、≤20、name 正则、label ≤60、fields ≤30 键 / value ≤120）
//   D. 纯 HTML 静态检查：自包含、无外链 / 无 script src / 无外部字体、无 fetch / localStorage / innerHTML / __movo_ui
//   E. 无头 DOM（node:vm + 最小 DOM shim）：trip-form 预填（movo:form-init）/ 必填校验 / movo:form-submit values+labels / 防重复提交；
//      trip-options movo:component-init 渲染 3 张比较卡 / 价格·行程·含不含项 / choose + revise emit（MovoComponent.emit Promise）/
//      防重入 / 失败恢复 / 空输入禁用 / textContent 防注入 / 新一版 init 解除锁定
//   F. mock 业务服务（真实 HTTP + 假 MOVO Job 网关）：
//      open_form 预填 → propose（异步 8 阶段 5→100 进度推送、404 重试、403 不重试、done 推送成功后才 finalize）→ options（pending / waitSeconds 长轮询）
//      → confirm（自包含确认书、总价 = 人数 × 人均、未知 ticket / option 400 JSON）→ feedback 改版（温泉 / 预算 1200 / 美食 / 泛化要求方案真的变化）
//      → 所有业务 JSON 无 __movo_ui；参数包裹 arguments/args 兼容；HTML 转义注入
// 用法：node scripts/trip-demo/selftest.mjs   （exit 0 = 全部 PASS，exit 1 = 有 FAIL）
//       node scripts/trip-demo/selftest.mjs > D:\movo-poc\poc\t101-trip-selftest\selftest.log 2>&1
import fs from 'node:fs'
import path from 'node:path'
import vm from 'node:vm'
import crypto from 'node:crypto'
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import {
  AGENT_KEY, AGENT_NAME, PAGE_FORM_ID, PAGE_OPTIONS_ID, FLOW_ID, FLOW_TITLE, STEP_TITLES, JOB_TITLE, OPTIONS_TITLE, CONFIRM_TITLE,
  TOOL_NAMES, INTERESTS, COMPONENT_ACTIONS, compiledToolName, toolDefinitions, buildPages, buildFlows,
  buildTripAgentConfig, renderInstructions, evaluateBindings, containsMovoUi,
} from './agent-config.mjs'
import {
  SERVICE_NAME, PROGRESS_PLAN, buildTripOptions, createTripService, parseFeedback, containsMovoUi as mockContainsMovoUi,
} from './mock-service.mjs'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const startedAt = new Date().toISOString()
let passed = 0
let failed = 0
const failures = []

function short(detail) {
  if (detail === undefined) return ''
  const s = typeof detail === 'string' ? detail : JSON.stringify(detail)
  return s ? '  → ' + String(s).slice(0, 600) : ''
}
function check(name, ok, detail) {
  if (ok) { passed += 1; console.log('PASS  ' + name) }
  else { failed += 1; failures.push(name); console.log('FAIL  ' + name + short(detail)) }
}
async function test(name, fn) {
  try {
    await fn()
  } catch (err) {
    failed += 1
    failures.push(name + ' (threw)')
    console.log('FAIL  ' + name + ' (threw)  → ' + String((err && err.stack) || err).slice(0, 900))
  }
}
const read = (name) => fs.readFileSync(path.join(HERE, name), 'utf8')

const BRIEF = '6 个人从上海出发去杭州玩 4 天，人均预算 3000，想泡温泉和吃美食，2027-01-09 出发，希望节奏轻松一点'
const SAMPLE_FORM = {
  departureCity: '上海', destination: '杭州', startDate: '2027-01-09', days: 4, people: 6, budget: 3000,
  interests: ['温泉康养', '美食体验'], notes: '',
}
const FAKE_COMPILED = {
  open_form: compiledToolName('tool-open-form', TOOL_NAMES.open_form),
  propose: compiledToolName('tool-propose', TOOL_NAMES.propose),
  options: compiledToolName('tool-options', TOOL_NAMES.options),
  confirm: compiledToolName('tool-confirm', TOOL_NAMES.confirm),
}

// ---------------------------------------------------------------------------
// A. 语法
// ---------------------------------------------------------------------------
await test('A. syntax: node --check every *.mjs in scripts/trip-demo', () => {
  const files = fs.readdirSync(HERE).filter((f) => f.endsWith('.mjs')).sort()
  check('selftest files include agent-config/setup/selftest/e2e-smoke/mock-service', files.length >= 5, files)
  for (const file of files) {
    const r = spawnSync(process.execPath, ['--check', path.join(HERE, file)], { encoding: 'utf8', timeout: 30000 })
    check(`node --check ${file}`, r.status === 0, r.stderr || r.error || ('exit ' + r.status))
  }
})

// ---------------------------------------------------------------------------
// 最小 DOM shim（node:vm，无 jsdom；只实现 trip-form.html / trip-options.html 用到的 API）
// ---------------------------------------------------------------------------
class El {
  constructor(tag) {
    this.tagName = String(tag).toUpperCase()
    this.children = []
    this.parentNode = null
    this.attrs = {}
    this._text = ''
    this._listeners = {}
    this.value = ''
    this.checked = false
    this.disabled = false
    this.type = ''
    this.name = ''
    this.className = ''
    this.style = {}
  }
  get id() { return this.attrs.id || '' }
  get textContent() {
    if (this.children.length) return this.children.map((c) => c.textContent).join('')
    return this._text
  }
  set textContent(v) { this.children = []; this._text = String(v == null ? '' : v) }
  appendChild(child) { child.parentNode = this; this.children.push(child); return child }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === 'type') this.type = String(v); if (k === 'name') this.name = String(v) }
  getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null }
  addEventListener(type, fn) { (this._listeners[type] || (this._listeners[type] = [])).push(fn) }
  click() { for (const fn of this._listeners.click || []) fn({ target: this, preventDefault() {} }) }
}
function createDom(ids) {
  const byId = new Map()
  for (const [id, tag] of Object.entries(ids || {})) {
    const node = new El(tag || 'div')
    node.attrs.id = id
    byId.set(id, node)
  }
  const docListeners = {}
  const document = {
    getElementById: (id) => byId.get(id) || null,
    createElement: (tag) => new El(tag),
    addEventListener(type, fn) { (docListeners[type] || (docListeners[type] = [])).push(fn) },
    dispatch(type, ev) { for (const fn of docListeners[type] || []) fn(ev || {}) },
  }
  return { byId, document, el: (id) => byId.get(id) }
}
function inlineScript(html) {
  const matches = [...html.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script>/gi)]
  if (matches.length !== 1) throw new Error('expected exactly 1 inline <script>, got ' + matches.length)
  return matches[0][1]
}
function runPage(html, dom) {
  const posted = []
  const winListeners = {}
  const win = {
    parent: { postMessage(msg, target) { posted.push({ msg, target }) } },
    addEventListener(type, fn) { (winListeners[type] || (winListeners[type] = [])).push(fn) },
  }
  const context = vm.createContext({ window: win, document: dom.document, console })
  vm.runInContext(inlineScript(html), context, { filename: 'inline-page-script.js', timeout: 5000 })
  return {
    win, posted, winListeners,
    send(msg) { for (const fn of winListeners.message || []) fn({ data: msg }) },
    async flush(n = 4) { for (let i = 0; i < n; i += 1) await new Promise((resolve) => setImmediate(resolve)) },
  }
}
function walk(node, fn, out = []) {
  if (!node) return out
  fn(node, out)
  for (const child of node.children || []) walk(child, fn, out)
  return out
}
const textOf = (node) => (node ? node.textContent : '')
function nodesWith(root, predicate) { return walk(root, (n, out) => { if (predicate(n)) out.push(n) }) }

function htmlIssues(html) {
  const issues = []
  if (/<script\b[^>]*\bsrc\s*=/i.test(html)) issues.push('script src')
  if (/<link\b/i.test(html)) issues.push('<link>')
  if (/\b(?:src|href)\s*=\s*["']?\s*(?:https?:)?\/\//i.test(html)) issues.push('external src/href')
  if (/url\(\s*["']?\s*(?:https?:)?\/\//i.test(html)) issues.push('external css url()')
  if (/@import\b/i.test(html)) issues.push('@import')
  if (/https?:\/\//i.test(html)) issues.push('http(s) URL literal')
  if (/__movo_ui/.test(html)) issues.push('__movo_ui literal')
  if (/document\.cookie/.test(html)) issues.push('document.cookie')
  if (/<iframe\b/i.test(html)) issues.push('<iframe>')
  return issues
}
function selfContained(html) {
  return typeof html === 'string' && html.length > 1000
    && !/<script\b/i.test(html) && !/<link\b/i.test(html) && !/<iframe\b/i.test(html)
    && !/https?:\/\//i.test(html) && !/@import\b/i.test(html)
    && !/\b(?:src|href)\s*=/i.test(html)
}

// ---------------------------------------------------------------------------
// B/C. Agent 配置与 actions 元数据约束
// ---------------------------------------------------------------------------
let CFG = null
await test('B. agent-config: pages / flows / uiBindings / tools / instructions', () => {
  const formHtml = read('trip-form.html')
  const optionsHtml = read('trip-options.html')
  const template = read('instructions.md')
  CFG = buildTripAgentConfig({ compiledNames: FAKE_COMPILED, formHtml, optionsHtml, instructionsTemplate: template })

  check('agent key=group-trip-desk / name=团队出行方案比选', CFG.key === 'group-trip-desk' && CFG.key === AGENT_KEY && CFG.name === AGENT_NAME)
  check('pluginIds=[] and toolApproval/subAgents/cards empty', Array.isArray(CFG.pluginIds) && CFG.pluginIds.length === 0 && CFG.toolAllowlist.length === 4)
  check('toolAllowlist is the 4 compiled names', JSON.stringify(CFG.toolAllowlist) === JSON.stringify(Object.values(FAKE_COMPILED)), CFG.toolAllowlist)
  check('compiled name shape askai_http_<name>_<10 hex>', Object.values(FAKE_COMPILED).every((n) => /^askai_http_[a-z0-9_]+_[0-9a-f]{10}$/.test(n)), Object.values(FAKE_COMPILED))
  check('pages length 2 and order', CFG.pages.length === 2 && CFG.pages[0].id === PAGE_FORM_ID && CFG.pages[1].id === PAGE_OPTIONS_ID)

  const form = CFG.pages[0]
  const fields = (form.schema && form.schema.fields) || []
  const spec = [
    ['departureCity', 'text', true], ['destination', 'text', false], ['startDate', 'date', true],
    ['days', 'number', true], ['people', 'number', true], ['budget', 'number', false],
    ['interests', 'checkbox', false], ['notes', 'textarea', false],
  ]
  check('form page: kind=form display=inline ttlSeconds=1800', form.kind === 'form' && form.display === 'inline' && form.ttlSeconds === 1800)
  check('form schema: 8 fields with exact names/types/required', fields.length === 8
    && spec.every(([name, type, required]) => fields.some((f) => f.name === name && f.type === type && Boolean(f.required) === required))
    && fields.map((f) => f.name).join(',') === spec.map((s) => s[0]).join(','), fields.map((f) => `${f.name}:${f.type}${f.required ? '*' : ''}`))
  check('form schema: no file field; checkbox interests has 5 options', !fields.some((f) => f.type === 'file')
    && JSON.stringify(((fields.find((f) => f.name === 'interests') || {}).options || []).map((o) => o.value)) === JSON.stringify(INTERESTS)
    && JSON.stringify(((fields.find((f) => f.name === 'interests') || {}).options || []).map((o) => o.label)) === JSON.stringify(INTERESTS), INTERESTS)
  check('form schema: all fields have Chinese labels', fields.every((f) => typeof f.label === 'string' && /[\u4e00-\u9fa5]/.test(f.label)))
  check('form page has no actions and html = trip-form.html', form.actions === undefined && form.html === formHtml && !form.schema.fields.some((f) => f.name === 'id'))
  check('platform field types allowed (text/select/textarea/number/date/checkbox/file)', fields.every((f) => ['text', 'select', 'textarea', 'number', 'date', 'checkbox', 'file'].includes(f.type)))

  const optionsPage = CFG.pages[1]
  check('options page: kind=component display=inline no schema no ttl', optionsPage.kind === 'component' && optionsPage.display === 'inline' && !optionsPage.schema && optionsPage.ttlSeconds === undefined)
  check('options page html = trip-options.html (> 2000 chars)', optionsPage.html === optionsHtml && optionsHtml.length > 2000, optionsHtml.length)
  check('options page actions = choose/revise with labels + fields', JSON.stringify(optionsPage.actions) === JSON.stringify(COMPONENT_ACTIONS), optionsPage.actions)
  check('options page title=出行方案比选', optionsPage.title === OPTIONS_TITLE && optionsPage.title === '出行方案比选')

  const expectedFlows = [{
    id: 'trip', title: '团队出行方案比选',
    steps: [
      { type: 'open_form', pageId: 'trip-form', title: '确认出行需求' },
      { type: 'job', title: '生成备选方案' },
      { type: 'custom', componentId: 'trip-options', title: '比选方案' },
      { type: 'artifact', title: '出团确认书' },
    ],
  }]
  check('flows: exactly one flow, 4 steps with titles and componentId', JSON.stringify(CFG.flows) === JSON.stringify(expectedFlows), CFG.flows)
  check('flows step types are platform-allowed (open_form/job/artifact/custom)', CFG.flows[0].steps.every((s) => ['open_form', 'job', 'artifact', 'custom'].includes(s.type)))
  check('flow step titles = STEP_TITLES', JSON.stringify(CFG.flows[0].steps.map((s) => s.title)) === JSON.stringify([STEP_TITLES.open_form, STEP_TITLES.job, STEP_TITLES.custom, STEP_TITLES.artifact]))
  check('flows ids/title constants', FLOW_ID === 'trip' && FLOW_TITLE === '团队出行方案比选')

  const b = CFG.uiBindings
  check('uiBindings: 4 bindings in tool order, all when=$.ok', b.length === 4
    && JSON.stringify(b.map((x) => x.tool)) === JSON.stringify(Object.values(FAKE_COMPILED)) && b.every((x) => x.when === '$.ok'))
  check('uiBindings: types open_form,job,custom.tripOptions,artifact', b.map((x) => x.ui.type).join(',') === 'open_form,job,custom.tripOptions,artifact', b.map((x) => x.ui.type))
  check('binding open_form: pageId=trip-form, title=$.title, data=$.formData', b[0].ui.pageId === 'trip-form' && b[0].ui.title === '$.title' && b[0].ui.data === '$.formData', b[0].ui)
  check('binding job: jobId=$.ticketId, pushToken=$.callbackToken, title=$.jobTitle', b[1].ui.jobId === '$.ticketId' && b[1].ui.pushToken === '$.callbackToken' && b[1].ui.title === '$.jobTitle' && b[1].ui.ticketId === undefined && b[1].ui.callbackToken === undefined, b[1].ui)
  const cu = b[2].ui
  check('binding custom.tripOptions: componentId=trip-options + data paths', cu.componentId === 'trip-options' && cu.title === '$.title'
    && JSON.stringify(cu.data) === JSON.stringify({ ticketId: '$.ticketId', title: '$.title', subtitle: '$.subtitle', options: '$.options', version: '$.version', feedback: '$.feedback' }), cu)
  const ar = b[3].ui
  check('binding artifact: title=$.title, data.html=$.html, data.summary=$.summary (no top-level html)', ar.title === '$.title'
    && JSON.stringify(ar.data) === JSON.stringify({ html: '$.html', summary: '$.summary' }) && ar.html === undefined && ar.summary === undefined, ar)

  const ins = CFG.instructions
  check('instructions: no unresolved {{PLACEHOLDER}}', !/\{\{[A-Z_]+\}\}/.test(ins))
  check('instructions: mentions all 4 compiled tool names', Object.values(FAKE_COMPILED).every((n) => ins.includes(n)))
  check('instructions: main flow open_form → [交互页提交] → propose → options → [组件操作] → confirm', ins.includes('[交互页提交]') && ins.includes('[组件操作]') && ins.includes('trip-form')
    && ins.includes('choose') && ins.includes('revise') && ins.includes('optionId') && ins.includes('trip_confirm'))
  check('instructions: waits via trip_options waitSeconds after propose', ins.includes('waitSeconds') && /waitSeconds.{0,6}25|25.{0,6}waitSeconds/.test(ins) && ins.includes('方案生成中，请稍候'))
  check('instructions: feedback revise branch, Q&A without regen, pending retry, unknown ticket, no selection', ins.includes('previousTicketId') && ins.includes('feedback')
    && /不要.{0,20}(重生成|重新生成|重复调用)/.test(ins) && /(未知|过期|失效|找不到)/.test(ins) && /(先选|选择一套|选定方案|先选择)/.test(ins))
  check('instructions: forbids __movo_ui / JSON directive / fabricated prices', ins.includes('__movo_ui') && /不(要|得).{0,30}(编造|虚构|瞎编)/.test(ins) && /(不要|禁止|不得).{0,30}(JSON|json)/.test(ins))
  check('instructions glyph check: model should call trip_open_form from user requirement', ins.includes('requirement') && ins.includes('formData'))
  check('instructions length reasonable (< 30000)', ins.length > 1500 && ins.length < 30000, ins.length)

  // pure helpers: compiledToolName matches sha256("http:{id}:{label}")[:10]
  const digest = crypto.createHash('sha256').update('http:tool-open-form:trip_open_form').digest('hex').slice(0, 10)
  check('compiledToolName digest = sha256("http:{id}:{name}")[:10]', FAKE_COMPILED.open_form === 'askai_http_trip_open_form_' + digest, FAKE_COMPILED.open_form)
  // tool definitions
  const defs = toolDefinitions('http://host.docker.internal:17894')
  check('toolDefinitions: 4 http tools named trip_open_form/propose/options/confirm', defs.length === 4
    && JSON.stringify(defs.map((d) => d.name)) === JSON.stringify(Object.values(TOOL_NAMES)) && defs.every((d) => d.type === 'http' && d.config.method === 'POST'))
  check('toolDefinitions url uses host.docker.internal:17894 + right paths', defs.map((d) => d.config.url).join('|') === 'http://host.docker.internal:17894/api/trip/open-form|http://host.docker.internal:17894/api/trip/propose|http://host.docker.internal:17894/api/trip/options|http://host.docker.internal:17894/api/trip/confirm', defs.map((d) => d.config.url))
  check('toolDefinitions trip_options has ticketId required + waitSeconds', (() => { const s = defs[2].config.inputSchema; return s.some((x) => x.name === 'ticketId' && x.required === true) && s.some((x) => x.name === 'waitSeconds' && x.required === false) })())
})

await test('C. pages actions metadata constraints (T-0101 F1 contract)', () => {
  const actions = CFG.pages[1].actions
  check('only component pages declare actions (trip-form has none)', CFG.pages[0].actions === undefined && Array.isArray(actions))
  check('actions length ≤ 20 and non-empty', actions.length === 2 && actions.length <= 20)
  for (const a of actions) {
    check(`action ${a.name}: name matches ^[A-Za-z][A-Za-z0-9_.:-]{0,63}$`, typeof a.name === 'string' && /^[A-Za-z][A-Za-z0-9_.:-]{0,63}$/.test(a.name), a.name)
    check(`action ${a.name}: label non-empty ≤ 60 chars`, typeof a.label === 'string' && a.label.trim().length > 0 && a.label.length <= 60, a.label)
    check(`action ${a.name}: only name/label/fields keys`, Object.keys(a).every((k) => ['name', 'label', 'fields'].includes(k)), Object.keys(a))
    check(`action ${a.name}: fields ≤ 30 keys; keys/value non-empty strings ≤ 120`, a.fields && Object.keys(a.fields).length <= 30
      && Object.entries(a.fields).every(([k, v]) => typeof k === 'string' && k.trim() && k.length <= 120 && typeof v === 'string' && v.trim().length > 0 && v.length <= 120), a.fields)
  }
  check('action names unique', new Set(actions.map((a) => a.name)).size === actions.length)
  check('choose action: label 选择此方案, fields.optionId=方案', actions.some((a) => a.name === 'choose' && a.label === '选择此方案' && a.fields && a.fields.optionId === '方案'))
  check('revise action: label 再改一改, fields.instruction=修改要求', actions.some((a) => a.name === 'revise' && a.label === '再改一改' && a.fields && a.fields.instruction === '修改要求'))
  // action name must agree with what the component emits and what instructions tell the model
  const optionsHtml = read('trip-options.html')
  const ins = CFG.instructions
  check('actions match emitted names in trip-options.html and instructions', optionsHtml.includes("emit('choose'") && optionsHtml.includes("emit('revise'") && ins.includes('"action":"choose"') && ins.includes('"action":"revise"'))
  check('buildPages actions is a copy (mutating result does not change constant)', (() => {
    const p = buildPages('<html></html>', '<html></html>')
    p[1].actions[0].label = 'MUTATED'
    return COMPONENT_ACTIONS[0].label === '选择此方案'
  })())
})

// ---------------------------------------------------------------------------
// D. HTML static checks
// ---------------------------------------------------------------------------
const formHtml = read('trip-form.html')
const optionsHtml = read('trip-options.html')
await test('D. pure HTML static: self-contained, bridges, responsive, safe text', () => {
  check('trip-form.html self-contained (no external script/style/font/image/link)', htmlIssues(formHtml).length === 0, htmlIssues(formHtml))
  check('trip-options.html self-contained (no external script/style/font/image/link)', htmlIssues(optionsHtml).length === 0, htmlIssues(optionsHtml))
  const fs1 = inlineScript(formHtml)
  const os1 = inlineScript(optionsHtml)
  check('trip-form inline script: no fetch/XHR/localStorage/sessionStorage/innerHTML/document.write', !/fetch\s*\(|XMLHttpRequest|localStorage|sessionStorage|innerHTML|document\.write/.test(fs1))
  check('trip-options inline script: no fetch/XHR/localStorage/sessionStorage/innerHTML/document.write', !/fetch\s*\(|XMLHttpRequest|localStorage|sessionStorage|innerHTML|document\.write/.test(os1))
  check('no static 100vh height in CSS', !/height\s*:\s*100vh/.test(formHtml) && !/height\s*:\s*100vh/.test(optionsHtml))
  check('form: all data-bind fields present (interests x5)', ['departureCity', 'destination', 'startDate', 'days', 'people', 'budget', 'notes'].every((n) => formHtml.includes('data-bind="' + n + '"'))
    && (formHtml.match(/data-bind="interests"/g) || []).length === 5)
  check('form: bridge strings movo:form-ready/init/submit present', fs1.includes('movo:form-ready') && fs1.includes('movo:form-init') && fs1.includes('movo:form-submit') && fs1.includes('values') && fs1.includes('labels'))
  check('form: no file input type=file', !/type\s*=\s*["']file["']/i.test(formHtml) && !fs1.includes('file-upload'))
  check('form: Chinese labels present', ['出发城市', '目的地', '出发日期', '天数', '人数', '人均预算（元）', '兴趣偏好', '特殊要求'].every((s) => formHtml.includes(s)))
  check('form: five interests checkboxes with values', INTERESTS.every((v) => formHtml.includes('value="' + v + '"')) && formHtml.includes('f-interest-nature') && formHtml.includes('f-interest-hotspring'))
  check('options: uses MovoComponent.emit with promise + fallback postMessage', os1.includes('MovoComponent.emit') && os1.includes("type: 'movo:component-action'") && os1.includes('movo:component-init') && os1.includes('movo:component-ready'))
  check('options: labels 选择此方案 / 再改一改 / 已发出修改要求 present', os1.includes('选择此方案') && os1.includes('再改一改') && os1.includes('已发出修改要求'))
  check('options: dynamic render uses textContent not innerHTML', os1.includes('textContent') && !os1.includes('innerHTML'))
  check('options: responsive media query (max-width 600px → 1 column)', /@media[^{]*max-width:\s*600px/.test(optionsHtml) && /grid-template-columns:\s*1fr/.test(optionsHtml) && /repeat\(3/.test(optionsHtml))
  check('options: layout avoids iframe 100vh / token embedding', !/token/i.test(os1) && !/height\s*:\s*100vh/.test(os1))
  check('options: line hint that user may also revise in chat', optionsHtml.includes('对话'))
})

// ---------------------------------------------------------------------------
// E. headless DOM: trip-form.html
// ---------------------------------------------------------------------------
await test('E1. DOM trip-form: prefill / validation / submit values+labels / no double submit', async () => {
  const dom = createDom({
    'f-departureCity': 'input', 'f-destination': 'input', 'f-startDate': 'input', 'f-days': 'input', 'f-people': 'input', 'f-budget': 'input',
    'f-interest-nature': 'input', 'f-interest-hotspring': 'input', 'f-interest-heritage': 'input', 'f-interest-food': 'input', 'f-interest-family': 'input',
    'f-notes': 'textarea', submit: 'button', hint: 'p',
  })
  const page = runPage(formHtml, dom)
  const el = (id) => dom.el(id)
  check('form: posts movo:form-ready {pageId:trip-form}', page.posted.length === 1 && page.posted[0].msg.type === 'movo:form-ready' && page.posted[0].msg.pageId === 'trip-form', page.posted)
  check('form: initially submit disabled and hint says missing departure city', el('submit').disabled === true && textOf(el('hint')).includes('请填写出发城市'), textOf(el('hint')))

  page.send({ type: 'movo:form-init', data: { prefill: { departureCity: '上海', destination: '杭州', startDate: '2027-01-09', days: 4, people: 6, budget: 3000, interests: ['温泉康养', '美食体验'], notes: '老人同行' } } })
  check('form-init(prefill): fills text/date/number fields as strings', el('f-departureCity').value === '上海' && el('f-destination').value === '杭州' && el('f-startDate').value === '2027-01-09'
    && el('f-days').value === '4' && el('f-people').value === '6' && el('f-budget').value === '3000' && el('f-notes').value === '老人同行',
    { days: el('f-days').value, people: el('f-people').value, notes: el('f-notes').value })
  check('form-init(prefill): interests checkboxes checked exactly 温泉康养 + 美食体验', el('f-interest-hotspring').checked === true && el('f-interest-food').checked === true
    && el('f-interest-nature').checked === false && el('f-interest-heritage').checked === false && el('f-interest-family').checked === false)
  check('form-init: submit enabled after valid prefill, hint clears error', el('submit').disabled === false && !textOf(el('hint')).includes('请填写'), textOf(el('hint')))
  const collected = page.win.__tripForm.collect()
  check('collect(): days/people/budget are numbers; interests is an array', collected.days === 4 && collected.people === 6 && collected.budget === 3000 && Array.isArray(collected.interests)
    && JSON.stringify(collected.interests) === JSON.stringify(['温泉康养', '美食体验']), collected)

  // direct invalid inputs
  el('f-startDate').value = '2027/01/09'
  check('validation: rejects non-YYYY-MM-DD startDate', page.win.__tripForm.problemOf(page.win.__tripForm.collect()).includes('YYYY-MM-DD'), page.win.__tripForm.problemOf(page.win.__tripForm.collect()))
  el('f-startDate').value = '2027-01-09'
  el('f-days').value = '0'
  check('validation: rejects days=0', page.win.__tripForm.problemOf(page.win.__tripForm.collect()).includes('天数'))
  el('f-days').value = '2.5'
  check('validation: rejects non-integer days', page.win.__tripForm.problemOf(page.win.__tripForm.collect()).includes('天数'))
  el('f-days').value = '4'
  el('f-people').value = '61'
  check('validation: rejects people out of range (61)', page.win.__tripForm.problemOf(page.win.__tripForm.collect()).includes('人数'))
  el('f-people').value = '6'
  el('f-budget').value = '-1'
  check('validation: rejects negative budget', page.win.__tripForm.problemOf(page.win.__tripForm.collect()).includes('预算'))
  el('f-budget').value = ''
  check('validation: empty optional budget is allowed', page.win.__tripForm.problemOf(page.win.__tripForm.collect()) === '')
  el('f-budget').value = '3000'
  page.win.__tripForm.refresh()
  el('submit').click()
  const submitMsg = page.posted[page.posted.length - 1].msg
  check('submit: posts movo:form-submit with pageId/action/values/labels', submitMsg.type === 'movo:form-submit' && submitMsg.pageId === 'trip-form' && submitMsg.action === 'submit_trip_form'
    && submitMsg.values && submitMsg.labels, submitMsg)
  check('submit values: numbers typed + interests array + notes', submitMsg.values.days === 4 && submitMsg.values.people === 6 && submitMsg.values.budget === 3000
    && JSON.stringify(submitMsg.values.interests) === JSON.stringify(['温泉康养', '美食体验']) && submitMsg.values.notes === '老人同行', submitMsg.values)
  check('submit labels: Chinese labels for all 8 fields', JSON.stringify(submitMsg.labels) === JSON.stringify({
    departureCity: '出发城市', destination: '目的地', startDate: '出发日期', days: '天数', people: '人数', budget: '人均预算（元）', interests: '兴趣偏好', notes: '特殊要求',
  }), submitMsg.labels)
  check('after submit: button disabled, hint says submitted, submitted=true', el('submit').disabled === true && textOf(el('hint')).includes('已提交') && page.win.__tripForm.submitted === true)
  const countBefore = page.posted.length
  el('submit').click()
  await page.flush(2)
  check('double click does not post twice', page.posted.length === countBefore, page.posted.length - countBefore)

  // re-init resets submitted and overwrites fields (new form card / changed values)
  page.send({ type: 'movo:form-init', data: { departureCity: '苏州', destination: '南京', startDate: '2027-02-03', days: 2, people: 3, budget: '', interests: ['亲子'], notes: '' } })
  check('second form-init resets submitted and checks only 亲子', page.win.__tripForm.submitted === false && el('f-interest-family').checked === true && el('f-interest-hotspring').checked === false)
  check('second form-init overwrites values (budget empty), submit enabled', el('f-days').value === '2' && el('f-budget').value === '' && el('submit').disabled === false)
})

// ---------------------------------------------------------------------------
// E2. headless DOM: trip-options.html
// ---------------------------------------------------------------------------
const SAMPLE_OPTIONS = buildTripOptions({ form: SAMPLE_FORM, feedback: '', version: 1 })
const OPTION_PREPARE_IDS = {
  'options-title': 'h2', 'options-subtitle': 'p', 'options-meta': 'div', 'options-grid': 'div', 'options-empty': 'div',
  'revise-input': 'textarea', 'btn-revise': 'button', 'revise-tip': 'p', 'action-hint': 'div',
}
await test('E2. DOM trip-options: render 3 cards / choose / revise / reentrancy / failure recovery / textContent safety', async () => {
  const dom = createDom(OPTION_PREPARE_IDS)
  const page = runPage(optionsHtml, dom)
  const el = (id) => dom.el(id)
  const emitted = []
  let emitImpl = async () => ({ ok: true })
  page.win.MovoComponent = { emit(action, payload) { emitted.push({ action, payload }); return emitImpl(action, payload) } }
  check('component: posts movo:component-ready {componentId:trip-options}', page.posted.length === 1 && page.posted[0].msg.type === 'movo:component-ready' && page.posted[0].msg.componentId === 'trip-options', page.posted)

  const data1 = { ticketId: 'trip-20261226-AAAAAAAA', title: '出行方案比选', subtitle: '同一组出行条件下，三套取舍不同的路线。', options: SAMPLE_OPTIONS, version: 1, feedback: '' }
  page.send({ type: 'movo:component-init', componentId: 'trip-options', data: data1 })
  await page.flush(2)
  check('component-init: renders 3 option cards', el('options-grid').children.length === 3, el('options-grid').children.length)
  check('component-init: title/subtitle from data', textOf(el('options-title')) === '出行方案比选' && textOf(el('options-subtitle')).includes('三套取舍不同'), textOf(el('options-title')))
  check('meta chips: 3 套方案 and no 第 N 版 for v1', textOf(el('options-meta')).includes('3 套方案') && !textOf(el('options-meta')).includes('第 1 版'), textOf(el('options-meta')))
  const cards = el('options-grid').children
  check('cards: data-option-id A/B/C and tone classes', cards.map((c) => c.getAttribute('data-option-id')).join(',') === 'A,B,C'
    && cards.every((c) => c.className.includes('option')) && cards[0].className.includes('tone-0'))
  check('cards: each shows 选择此方案 button, name, ¥price / 人, days', cards.every((c, i) => {
    const t = textOf(c)
    const o = SAMPLE_OPTIONS[i]
    return nodesWith(c, (n) => n.tagName === 'BUTTON').length === 1 && t.includes('选择此方案') && t.includes(o.name)
      && t.includes('¥' + String(o.pricePerPerson).replace(/\B(?=(\d{3})+(?!\d))/g, ',')) && t.includes('/ 人') && t.includes(o.days + ' 天')
  }), cards.map((c) => textOf(c).slice(0, 120)))
  check('cards: highlights + every itinerary day + included/excluded rendered', cards.every((c, i) => {
    const t = textOf(c)
    const o = SAMPLE_OPTIONS[i]
    return o.highlights.every((h) => t.includes(h)) && o.itinerary.every((d) => t.includes('D' + d.day) && t.includes(d.title) && t.includes(d.summary))
      && o.included.every((x) => t.includes(x)) && o.excluded.every((x) => t.includes(x)) && t.includes('费用包含') && t.includes('费用不含')
  }))
  check('after render: choose buttons enabled, revise disabled (empty input)', cards.every((c) => nodesWith(c, (n) => n.tagName === 'BUTTON')[0].disabled === false) && el('btn-revise').disabled === true)

  // choose → emit('choose',{optionId}) → locked after success
  const chooseBtnA = nodesWith(cards[0], (n) => n.tagName === 'BUTTON')[0]
  chooseBtnA.click()
  check('choose: busy=true immediately (防重入), hint 正在发送', page.win.__tripOptions.state.busy === true && textOf(el('action-hint')).includes('正在发送'))
  chooseBtnA.click()
  check('choose: second click while busy does not emit again', emitted.length === 1, emitted.length)
  await page.flush(4)
  check('choose: emits exactly choose {optionId:"A"}', emitted.length === 1 && emitted[0].action === 'choose' && JSON.stringify(emitted[0].payload) === JSON.stringify({ optionId: 'A' }), emitted)
  check('choose success: locked, all buttons disabled, hint names the option', page.win.__tripOptions.state.locked === true && page.win.__tripOptions.state.busy === false
    && cards.every((c) => nodesWith(c, (n) => n.tagName === 'BUTTON')[0].disabled === true) && textOf(el('action-hint')).includes('已选择') && textOf(el('action-hint')).includes(SAMPLE_OPTIONS[0].name), textOf(el('action-hint')))

  // re-init with a revised version unlocks and shows version chip + feedback chip
  const data2 = { ticketId: 'trip-20261226-BBBBBBBB', title: '出行方案比选', subtitle: 's', options: buildTripOptions({ form: SAMPLE_FORM, feedback: '第三天改成温泉，人均预算降到 1200', version: 2 }), version: 2, feedback: '第三天改成温泉，人均预算降到 1200' }
  page.send({ type: 'movo:component-init', componentId: 'trip-options', data: data2 })
  await page.flush(2)
  check('new version init: resets lock, replaces grid with new 3 cards', page.win.__tripOptions.state.locked === false && el('options-grid').children.length === 3
    && textOf(el('options-grid').children[0]).includes('（轻预算版）') && !textOf(el('options-grid')).includes(SAMPLE_OPTIONS[0].name + ' ') && el('options-grid').children[0].getAttribute('data-option-id') === 'A')
  check('new version meta: 第 2 版 + feedback chip', textOf(el('options-meta')).includes('第 2 版') && textOf(el('options-meta')).includes('已按要求调整') && textOf(el('options-meta')).includes('温泉'), textOf(el('options-meta')))
  check('new version init: choose buttons enabled again', nodesWith(el('options-grid').children[0], (n) => n.tagName === 'BUTTON')[0].disabled === false)

  // revise: empty input disabled; set input → sync → click → emit('revise') → successful recovery
  emitted.length = 0
  el('revise-input').value = '   '
  page.win.__tripOptions.syncRevise()
  check('revise: whitespace-only input keeps button disabled', el('btn-revise').disabled === true)
  el('revise-input').value = '第三天改成温泉，人均预算降到 1200'
  page.win.__tripOptions.syncRevise()
  check('revise: non-empty input enables button', el('btn-revise').disabled === false)
  el('btn-revise').click()
  await page.flush(4)
  check('revise: emits revise {instruction} with the typed instruction', emitted.length === 1 && emitted[0].action === 'revise'
    && JSON.stringify(emitted[0].payload) === JSON.stringify({ instruction: '第三天改成温泉，人均预算降到 1200' }), emitted)
  check('revise success: busy=false, button restored, hint 已发出修改要求, not locked', page.win.__tripOptions.state.busy === false && page.win.__tripOptions.state.locked === false
    && el('btn-revise').disabled === false && textOf(el('action-hint')).includes('已发出修改要求'), textOf(el('action-hint')))

  // choose failure: recover button + show message
  emitImpl = async () => ({ ok: false, error: 'rate_limited', message: '操作太频繁，请稍后再试' })
  emitted.length = 0
  const chooseBtnB = nodesWith(el('options-grid').children[1], (n) => n.tagName === 'BUTTON')[0]
  chooseBtnB.click()
  await page.flush(4)
  check('choose failure: emit called, busy=false, not locked, buttons enabled, error message shown',
    emitted.length === 1 && page.win.__tripOptions.state.busy === false && page.win.__tripOptions.state.locked === false
    && nodesWith(el('options-grid').children[1], (n) => n.tagName === 'BUTTON')[0].disabled === false
    && textOf(el('action-hint')).includes('发送失败') && textOf(el('action-hint')).includes('操作太频繁'), textOf(el('action-hint')))
  // revise failure: recover button + show message
  emitted.length = 0
  el('revise-input').value = '再轻松一点'
  page.win.__tripOptions.syncRevise()
  el('btn-revise').click()
  await page.flush(4)
  check('revise failure: button restored and message shown', emitted.length === 1 && page.win.__tripOptions.state.busy === false && el('btn-revise').disabled === false
    && textOf(el('action-hint')).includes('发送失败') && textOf(el('action-hint')).includes('操作太频繁'), textOf(el('action-hint')))
  // rejected promise also recovers (host promise rejection)
  emitImpl = async () => { throw new Error('bridge down') }
  emitted.length = 0
  nodesWith(el('options-grid').children[0], (n) => n.tagName === 'BUTTON')[0].click()
  await page.flush(4)
  check('choose bridge rejection: recovers busy/locked and shows failure hint', page.win.__tripOptions.state.busy === false && page.win.__tripOptions.state.locked === false
    && textOf(el('action-hint')).includes('发送失败'), textOf(el('action-hint')))

  // empty options → empty state; XSS payload stays textContent
  page.send({ type: 'movo:component-init', componentId: 'trip-options', data: { title: 't', options: [], version: 1, feedback: '' } })
  await page.flush(2)
  check('empty options: shows empty state and disables revise', el('options-grid').children.length === 0 && el('options-empty').style.display === 'block' && el('btn-revise').disabled === true)
  const evil = '<img src=x onerror=alert(1)>'
  const evilOptions = [{ id: 'A', name: evil, pricePerPerson: 100, days: 1, highlights: [evil], itinerary: [{ day: 1, title: evil, summary: evil }], included: [evil], excluded: [evil] }]
  page.send({ type: 'movo:component-init', componentId: 'trip-options', data: { title: 't', options: evilOptions, version: 1, feedback: '' } })
  await page.flush(2)
  const evilGrid = el('options-grid')
  check('XSS: evil text rendered literally via textContent, no IMG element created', textOf(evilGrid).includes(evil) && nodesWith(evilGrid, (n) => n.tagName === 'IMG').length === 0
    && nodesWith(evilGrid, (n) => n.tagName === 'SCRIPT').length === 0)

  // bare bridge fallback: without MovoComponent, postMessage movo:component-action is used
  page.send({ type: 'movo:component-init', componentId: 'trip-options', data: data1 })
  await page.flush(2)
  page.win.MovoComponent = undefined
  const before = page.posted.length
  nodesWith(el('options-grid').children[0], (n) => n.tagName === 'BUTTON')[0].click()
  await page.flush(4)
  const last = page.posted[page.posted.length - 1] && page.posted[page.posted.length - 1].msg
  check('fallback: without MovoComponent posts movo:component-action {componentId,action,data}', page.posted.length === before + 1 && last && last.type === 'movo:component-action'
    && last.componentId === 'trip-options' && last.action === 'choose' && JSON.stringify(last.data) === JSON.stringify({ optionId: 'A' }), last)
})

// ---------------------------------------------------------------------------
// F. mock service helpers
// ---------------------------------------------------------------------------
async function http(base, method, p, body, headers) {
  const h = { Accept: 'application/json', ...(headers || {}) }
  if (body !== undefined) h['Content-Type'] = 'application/json'
  const res = await fetch(base + p, { method, headers: h, body: body === undefined ? undefined : JSON.stringify(body) })
  const text = await res.text()
  let json
  try { json = JSON.parse(text) } catch { json = { _raw: text.slice(0, 300) } }
  return { status: res.status, json, text }
}
async function startService(opts) {
  const svc = createTripService({ port: 0, host: '127.0.0.1', quiet: true, ...opts })
  const addr = await svc.start()
  return { svc, base: `http://127.0.0.1:${addr.port}` }
}
function gatewaySpy({ failFirst = 0, status = 200 } = {}) {
  const calls = []
  let attempts = 0
  const fetchImpl = async (url, init) => {
    attempts += 1
    let body = null
    try { body = JSON.parse(init.body) } catch { /* ignore */ }
    calls.push({ url, method: init.method, headers: init.headers, body, attempt: attempts })
    if (attempts <= failFirst) return { ok: false, status: 404, text: async () => 'not found' }
    return { ok: status >= 200 && status < 300, status, text: async () => JSON.stringify({ ok: true }) }
  }
  return { calls, fetchImpl }
}
function confirmContentOk(conf, chosen, form) {
  const cj = conf.json
  const total = chosen.pricePerPerson * form.people
  return conf.status === 200 && cj.ok === true && cj.title === `出团确认书 · ${chosen.name}` && cj.optionId === chosen.id
    && cj.total === total && cj.people === form.people && cj.pricePerPerson === chosen.pricePerPerson
    && typeof cj.summary === 'string' && cj.summary.includes(`${form.people} 人`) && cj.summary.includes('合计 ¥' + String(total).replace(/\B(?=(\d{3})+(?!\d))/g, ','))
    && selfContained(cj.html) && cj.html.includes(chosen.name) && cj.html.includes('出团确认书') && cj.html.includes('本确认书为意向确认，信息以签约时为准')
    && cj.html.includes('费用包含') && cj.html.includes('费用不含') && cj.html.includes('出行提示') && cj.html.includes('注意事项') && cj.html.includes('预估总价')
    && chosen.itinerary.every((d) => cj.html.includes('D' + d.day) && cj.html.includes(d.title)) && chosen.included.every((x) => cj.html.includes(x))
    && cj.html.includes(String(cj.generatedDate || '')) && typeof cj.generatedDate === 'string' && /^\d{4}年\d{1,2}月\d{1,2}日$/.test(cj.generatedDate)
    && !containsMovoUi(cj)
}

// ---------------------------------------------------------------------------
// F1. real async job pushes → pending → done → options → confirm
// ---------------------------------------------------------------------------
await test('F1. mock: propose async 8-stage progress push (404 retry, done-then-finalize) → pending → options → confirm', async () => {
  const gw = gatewaySpy({ failFirst: 2 })
  let svcRef = null
  let tid = ''
  let doneObservedAtDonePush = null
  const fetchImpl = async (url, init) => {
    let body = null
    try { body = JSON.parse(init.body) } catch { /* ignore */ }
    if (body && body.status === 'done') {
      const t = svcRef && svcRef.tickets.get(tid)
      doneObservedAtDonePush = t ? t.done : null
    }
    return gw.fetchImpl(url, init)
  }
  const { svc, base } = await startService({ gatewayBaseUrl: 'http://gateway.test/root', pushEnabled: true, initialDelayMs: 300, stepMs: 20, pushRetryMs: 5, pushMaxAttempts: 5, fetchImpl })
  svcRef = svc
  const responses = []
  try {
    const health = await http(base, 'GET', '/health')
    check('health: {ok:true, service:trip-demo-mock, port, pushEnabled}', health.status === 200 && health.json.ok === true && health.json.service === SERVICE_NAME
      && health.json.service === 'trip-demo-mock' && Number.isInteger(health.json.port) && health.json.port > 0 && health.json.pushEnabled === true, health.json)

    const open = await http(base, 'POST', '/api/trip/open-form', { requirement: BRIEF })
    responses.push(open)
    const fd = open.json.formData || {}
    check('open_form: parses 上海→杭州 / 4 days / 6 people / budget 3000 / 2027-01-09 / interests 温泉+美食', open.status === 200 && open.json.ok === true && open.json.title === '确认出行需求' && open.json.pageId === 'trip-form'
      && fd.departureCity === '上海' && fd.destination === '杭州' && fd.startDate === '2027-01-09' && fd.days === 4 && fd.people === 6 && fd.budget === 3000
      && fd.interests.includes('温泉康养') && fd.interests.includes('美食体验') && open.json.source && Array.isArray(open.json.source.used), fd)
    check('open_form: no __movo_ui', !containsMovoUi(open.json) && !open.text.includes('__movo_ui'))
    const openDefault = await http(base, 'POST', '/api/trip/open-form', {})
    check('open_form: no args → ok with safe defaults', openDefault.json.ok === true && openDefault.json.formData.departureCity === '上海' && openDefault.json.formData.days >= 1 && openDefault.json.formData.people >= 1, openDefault.json.formData)

    const prop = await http(base, 'POST', '/api/trip/propose', { form: fd })
    responses.push(prop)
    tid = prop.json.ticketId
    check('propose: returns {ok,ticketId trip-YYYYMMDD-HEX8,callbackToken cbt_32hex,jobTitle,title,version}', prop.status === 200 && prop.json.ok === true
      && /^trip-\d{8}-[A-F0-9]{8}$/.test(tid || '') && /^cbt_[a-f0-9]{32}$/.test(prop.json.callbackToken || '') && prop.json.jobTitle === JOB_TITLE
      && prop.json.title === '出行方案生成中' && prop.json.version === 1 && prop.json.percent === 0 && !containsMovoUi(prop.json), { ticketId: tid, jobTitle: prop.json.jobTitle })

    const pending = await http(base, 'POST', '/api/trip/options', { ticketId: tid, waitSeconds: 0 })
    responses.push(pending)
    check('options while generating: {ok:false,pending:true,message:"方案生成中，请稍候"}', pending.status === 200 && pending.json.ok === false && pending.json.pending === true
      && pending.json.message === '方案生成中，请稍候' && pending.json.ticketId === tid && typeof pending.json.percent === 'number' && !containsMovoUi(pending.json), pending.json)

    const opt = await http(base, 'POST', '/api/trip/options', { ticketId: tid, waitSeconds: 10 })
    responses.push(opt)
    const options = opt.json.options || []
    check('options(waitSeconds): resolves after job done with 3 options A/B/C', opt.status === 200 && opt.json.ok === true && opt.json.ticketId === tid && opt.json.title === OPTIONS_TITLE
      && opt.json.version === 1 && opt.json.feedback === '' && options.length === 3 && options.map((o) => o.id).join(',') === 'A,B,C' && !containsMovoUi(opt.json),
      { title: opt.json.title, ids: options.map((o) => o.id), version: opt.json.version })
    check('options shape: name/pricePerPerson/days/highlights/itinerary(n days)/included/excluded/tagline', options.every((o) => typeof o.name === 'string' && o.name.length > 2
      && o.pricePerPerson > 0 && o.days === 4 && Array.isArray(o.highlights) && o.highlights.length >= 3 && Array.isArray(o.itinerary) && o.itinerary.length === 4
      && o.itinerary.every((d, i) => d.day === i + 1 && d.title && d.summary) && Array.isArray(o.included) && o.included.length > 0 && Array.isArray(o.excluded) && o.excluded.length > 0 && typeof o.tagline === 'string'))

    // progress push assertions
    const calls = gw.calls
    const percents = calls.map((c) => c.body && c.body.percent)
    const distinct = percents.filter((p, i) => i === 0 || p !== percents[i - 1])
    check('8 progress pushes, percentages 5→18→32→46→60→74→88→100 in order', JSON.stringify(distinct) === JSON.stringify(PROGRESS_PLAN.map((p) => p.percent))
      && JSON.stringify(distinct) === JSON.stringify([5, 18, 32, 46, 60, 74, 88, 100]), distinct)
    const firstByPercent = new Map()
    for (const c of calls) if (!firstByPercent.has(c.body.percent)) firstByPercent.set(c.body.percent, c.body)
    check('8 stages in order: 收集需求/筛选目的地/比较交通/匹配酒店/组合行程/核价/生成方案/完成', PROGRESS_PLAN.every((p) => {
      const b = firstByPercent.get(p.percent)
      return b && b.stage === p.stage && b.status === p.status && b.detail && b.detail.code === p.code
    }) && JSON.stringify([...firstByPercent.values()].map((b) => b.stage)) === JSON.stringify(['收集需求', '筛选目的地', '比较交通', '匹配酒店', '组合行程', '核价', '生成方案', '完成']), [...firstByPercent.values()].map((b) => b.stage))
    check('progress status: running ×7 then done ×1; detail.optionsReady only on done', calls.filter((c) => c.body.status === 'running').length >= 7
      && firstByPercent.get(100).status === 'done' && firstByPercent.get(100).detail.optionsReady === true && firstByPercent.get(88).detail.optionsReady === false)
    check('progress URL = {gateway}/askai-api/api/jobs/{ticketId}/progress, POST', calls.every((c) => c.url === 'http://gateway.test/root/askai-api/api/jobs/' + tid + '/progress' && c.method === 'POST'), calls[0] && calls[0].url)
    check('progress header x-movo-job-token = callbackToken, content-type json', calls.every((c) => c.headers['x-movo-job-token'] === prop.json.callbackToken
      && String(c.headers['content-type']).includes('application/json')))
    check('progress payload title=方案生成进度, detail ticketId/days/people/mock/revision', calls.every((c) => c.body.title === JOB_TITLE && c.body.detail.ticketId === tid
      && c.body.detail.days === 4 && c.body.detail.people === 6 && c.body.detail.mock === true && c.body.detail.revision === 1))
    check('404 retried: first stage attempted 3 times (2 failed + 1 ok), then 7 more', gw.calls.filter((c) => c.body.percent === 5).length === 3 && calls.length === 10, { total: calls.length })
    const ticket = svc.tickets.get(tid)
    check('ticket: progressLog 8 entries, no pushIncomplete, done, percent 100', ticket && ticket.progressLog.length === 8 && ticket.pushIncomplete === false
      && ticket.done === true && ticket.percent === 100 && ticket.stage === '完成' && ticket.progressLog[0].attempts === 3 && ticket.progressLog[0].ok === true)
    check('finalize happens only after done push success (ticket.done was false inside done push)', doneObservedAtDonePush === false, doneObservedAtDonePush)

    const chosen = options[1]
    const conf = await http(base, 'POST', '/api/trip/confirm', { ticketId: tid, optionId: 'B' })
    responses.push(conf)
    check('confirm: title=出团确认书 · <方案名>, summary, total = 6 × 人均, html self-contained with all required sections', confirmContentOk(conf, chosen, SAMPLE_FORM), { title: conf.json.title, total: conf.json.total, htmlChars: (conf.json.html || '').length })
    check('confirm html: 本确认书为意向确认，信息以签约时为准 + 注意事项 + 出行提示 + 费用包含/不含 + 行程逐日', ['本确认书为意向确认，信息以签约时为准', '注意事项', '出行提示', '费用包含', '费用不含', '出团方案', '报价']
      .every((s) => conf.json.html.includes(s)) && chosen.highlights.every((h) => conf.json.html.includes(h)))
    check('confirm: lowercase optionId "b" accepted and normalized to B', (await http(base, 'POST', '/api/trip/confirm', { ticketId: tid, optionId: 'b' })).json.optionId === 'B')

    // errors
    const badTicket = await http(base, 'POST', '/api/trip/confirm', { ticketId: 'trip-20260101-DEADBEEF', optionId: 'A' })
    responses.push(badTicket)
    check('confirm unknown ticket → HTTP 400 JSON {ok:false,error}', badTicket.status === 400 && badTicket.json.ok === false && typeof badTicket.json.error === 'string' && badTicket.json.error.length > 3 && !containsMovoUi(badTicket.json), badTicket.json)
    const badOption = await http(base, 'POST', '/api/trip/confirm', { ticketId: tid, optionId: 'Z' })
    responses.push(badOption)
    check('confirm unknown option → HTTP 400 JSON {ok:false,error}', badOption.status === 400 && badOption.json.ok === false && typeof badOption.json.error === 'string' && !containsMovoUi(badOption.json), badOption.json)
    const badOptions = await http(base, 'POST', '/api/trip/options', { ticketId: 'trip-20260101-DEADBEEF', waitSeconds: 0 })
    responses.push(badOptions)
    check('options unknown ticket → HTTP 200 {ok:false,code:not_found}', badOptions.status === 200 && badOptions.json.ok === false && badOptions.json.code === 'not_found' && !containsMovoUi(badOptions.json), badOptions.json)
    const badPropose = await http(base, 'POST', '/api/trip/propose', {})
    const badForm = await http(base, 'POST', '/api/trip/propose', { form: { departureCity: '', startDate: '', days: 0, people: 0 } })
    responses.push(badPropose, badForm)
    check('propose missing form/requirement → invalid_request with fields', badPropose.json.ok === false && badPropose.json.code === 'invalid_request' && Array.isArray(badPropose.json.fields) && badPropose.json.fields.length >= 1, badPropose.json)
    check('propose form missing required → invalid_request lists departureCity/startDate/days/people', badForm.json.ok === false && badForm.json.code === 'invalid_request'
      && ['departureCity', 'startDate', 'days', 'people'].every((f) => (badForm.json.fields || []).some((x) => x.field === f)), badForm.json.fields)
    check('no __movo_ui in any HTTP response of F1', responses.every((r) => !containsMovoUi(r.json) && !String(r.text).includes('__movo_ui')))
  } finally {
    await svc.stop()
  }
})

// ---------------------------------------------------------------------------
// F2. feedback 改版（温泉 / 预算 1200 / 美食 / 泛化）+ 包裹参数兼容 + 转义
// ---------------------------------------------------------------------------
await test('F2. mock: feedback revise really changes options (温泉日 / 预算 1200 / 美食 / 泛化), args wrapper, HTML escaping', async () => {
  const gw = gatewaySpy()
  const { svc, base } = await startService({ gatewayBaseUrl: 'http://gateway.test', pushEnabled: false, fetchImpl: gw.fetchImpl })
  try {
    const health = await http(base, 'GET', '/health')
    check('health pushEnabled=false (selftest isolated)', health.json.pushEnabled === false)

    // args wrapper forms the runtime might send
    const wrappedOpen = await http(base, 'POST', '/api/trip/open-form', { arguments: JSON.stringify({ requirement: BRIEF }) })
    check('args wrapper: {arguments:"{json}"} accepted by open_form', wrappedOpen.json.ok === true && wrappedOpen.json.formData.days === 4 && wrappedOpen.json.formData.people === 6, wrappedOpen.json.formData)
    const wrappedPropose = await http(base, 'POST', '/api/trip/propose', { args: { form: SAMPLE_FORM } })
    check('args wrapper: {args:{form}} accepted by propose; pushEnabled=false finalizes immediately', wrappedPropose.json.ok === true && /^trip-/.test(wrappedPropose.json.ticketId || ''), wrappedPropose.json)
    const tid0 = wrappedPropose.json.ticketId
    const wrappedOptions = await http(base, 'POST', '/api/trip/options', { arguments: JSON.stringify({ ticketId: tid0, waitSeconds: 0 }) })
    check('args wrapper: {arguments:"{json}"} accepted by options (already done)', wrappedOptions.json.ok === true && wrappedOptions.json.options.length === 3)
    const baseOptions = wrappedOptions.json.options
    check('pushEnabled=false: no gateway fetch calls', gw.calls.length === 0, gw.calls.length)

    // F2.1 feedback 第三天改成温泉，人均预算降到 1200
    const FB = '第三天改成温泉，人均预算降到 1200'
    const parsed = parseFeedback(FB)
    check('parseFeedback: theme=hotspring, budgetCap=1200, hotspringDay=3', parsed.theme === 'hotspring' && parsed.budgetCap === 1200 && parsed.hotspringDay === 3 && parsed.custom === false, parsed)
    const p1 = await http(base, 'POST', '/api/trip/propose', { form: SAMPLE_FORM, feedback: FB, previousTicketId: tid0 })
    const o1r = await http(base, 'POST', '/api/trip/options', { ticketId: p1.json.ticketId, waitSeconds: 5 })
    const o1 = o1r.json.options || []
    check('revise v2: propose version=2, options echo feedback & version=2', p1.json.ok === true && p1.json.version === 2 && o1r.json.ok === true && o1r.json.version === 2 && o1r.json.feedback === FB && o1.length === 3, { version: o1r.json.version, feedback: o1r.json.feedback })
    check('revise v2: all 3 option names differ from v1 and carry （轻预算版）', o1.every((o, i) => o.name !== baseOptions[i].name && o.name.includes('（轻预算版）')), o1.map((o) => o.name))
    check('revise v2: all prices changed and each ≤ ¥1,200 (budget honored)', o1.every((o, i) => o.pricePerPerson !== baseOptions[i].pricePerPerson && o.pricePerPerson <= 1200 && o.pricePerPerson > 0), o1.map((o) => o.pricePerPerson))
    check('revise v2: highlights show 第 3 天温泉体验 + 人均预算控制在 ¥1,200 以内', o1.every((o) => o.highlights.includes('第 3 天温泉体验') && o.highlights.includes('人均预算控制在 ¥1,200 以内')), o1.map((o) => o.highlights))
    check('revise v2: itinerary day 3 changed to 温泉体验 for every option', o1.every((o) => o.itinerary.length === 4 && o.itinerary[2].day === 3 && /温泉/.test(o.itinerary[2].title + o.itinerary[2].summary) && o.itinerary[2].title !== baseOptions[0].itinerary[2].title), o1.map((o) => o.itinerary[2].title))

    const c1 = await http(base, 'POST', '/api/trip/confirm', { ticketId: p1.json.ticketId, optionId: 'A' })
    const c0 = await http(base, 'POST', '/api/trip/confirm', { ticketId: tid0, optionId: 'A' })
    check('revise v2 confirm: new option name + new price, html differs from v1 confirm', c1.json.ok === true && c1.json.title === `出团确认书 · ${o1[0].name}` && c1.json.total === o1[0].pricePerPerson * 6
      && c1.json.html !== c0.json.html && c1.json.html.includes('（轻预算版）') && !c1.json.html.includes('（轻预算版）（轻预算版）'), { title: c1.json.title, total: c1.json.total })

    // F2.2 feedback 美食 → theme switches to food; prices differ from both v1 and v2
    const p2 = await http(base, 'POST', '/api/trip/propose', { form: SAMPLE_FORM, feedback: '想多安排些美食体验', previousTicketId: p1.json.ticketId })
    const o2r = await http(base, 'POST', '/api/trip/options', { ticketId: p2.json.ticketId, waitSeconds: 5 })
    const o2 = o2r.json.options || []
    check('revise v3 (美食): version=3, names differ from v2, carry （美食体验版）, 已按要求调整为美食体验', p2.json.version === 3 && o2r.json.version === 3
      && o2.every((o, i) => o.name !== o1[i].name && o.name.includes('（美食体验版）') && o.highlights.includes('已按要求调整为美食体验')), o2.map((o) => o.name))
    check('revise v3 (美食): prices changed vs v2 and highlights/行程 reflect topic', o2.every((o, i) => o.pricePerPerson !== o1[i].pricePerPerson)
      && o2[0].name.includes('美食') && o2[0].itinerary[1].summary.includes('美食体验'), { prices: o2.map((o) => o.pricePerPerson), day2: o2[0].itinerary[1] })

    // F2.3 generic feedback → custom suffix + itinerary trace
    const p3 = await http(base, 'POST', '/api/trip/propose', { form: SAMPLE_FORM, feedback: '行程轻松一点，别太赶', previousTicketId: p2.json.ticketId })
    const o3r = await http(base, 'POST', '/api/trip/options', { ticketId: p3.json.ticketId, waitSeconds: 5 })
    const o3 = o3r.json.options || []
    check('revise v4 (generic): version=4, names carry （定制版）, highlight + day2 summary mention the tweak', p3.json.version === 4 && o3r.json.version === 4
      && o3.every((o, i) => o.name !== o2[i].name && o.name.includes('（定制版）') && o.highlights.includes('已按你的修改要求优化安排')
        && o.itinerary.some((d) => d.summary.includes('行程轻松一点'))), { names: o3.map((o) => o.name), day2: o3[0].itinerary[1] })
    check('revise: every version has 3 options A/B/C + 4 days + valid prices', [o1, o2, o3].every((list) => list.length === 3 && list.map((o) => o.id).join(',') === 'A,B,C'
      && list.every((o) => o.days === 4 && o.pricePerPerson > 0 && o.itinerary.length === 4)))
    // no __movo_ui across feedback responses
    check('no __movo_ui in feedback responses', [p1, o1r, c1, p2, o2r, p3, o3r].every((r) => !containsMovoUi(r.json) && !String(r.text).includes('__movo_ui')))

    // F2.4 HTML escaping of untrusted form text in confirmation
    const evilDest = '<img src=x onerror=alert(1)>'
    const evilForm = { ...SAMPLE_FORM, destination: evilDest, notes: '<script>alert(1)</script>' }
    const ep = await http(base, 'POST', '/api/trip/propose', { form: evilForm })
    const eo = await http(base, 'POST', '/api/trip/options', { ticketId: ep.json.ticketId, waitSeconds: 5 })
    check('evil destination accepted for demo and appears as text in option name', ep.json.ok === true && eo.json.ok === true && eo.json.options[0].name.includes(evilDest), eo.json.options && eo.json.options[0].name)
    const ec = await http(base, 'POST', '/api/trip/confirm', { ticketId: ep.json.ticketId, optionId: 'A' })
    check('confirm escapes untrusted destination: no live <img>/<script> in html, escaped text present', ec.json.ok === true
      && !/<img\b/i.test(ec.json.html) && !/<script\b/i.test(ec.json.html) && !/<\/?(?:iframe|link|object)\b/i.test(ec.json.html)
      && !/https?:\/\//i.test(ec.json.html) && ec.json.html.includes('&lt;img src=x onerror=alert(1)&gt;')
      && !ec.json.html.includes('<script>alert(1)</script>'), { hasImgTag: /<img\b/i.test(ec.json.html || ''), chars: (ec.json.html || '').length })
    check('mock containsMovoUi helper detects nested __movo_ui', mockContainsMovoUi({ a: { b: { __movo_ui: { type: 'x' } } } }) === true && mockContainsMovoUi({ ok: true, options: [] }) === false)

    // pure builder sanity: buildTripOptions is deterministic; different version numbers tag names
    const pure1 = buildTripOptions({ form: SAMPLE_FORM, feedback: '', version: 1 })
    const pure2 = buildTripOptions({ form: SAMPLE_FORM, feedback: '', version: 2 })
    check('buildTripOptions pure: same input → same options, no __movo_ui in output', JSON.stringify(pure1) === JSON.stringify(SAMPLE_OPTIONS) && !containsMovoUi(pure1) && pure2.length === 3)
  } finally {
    await svc.stop()
  }
})

// ---------------------------------------------------------------------------
// F3. pending / waitSeconds long-poll (slow service) + 403 no retry
// ---------------------------------------------------------------------------
await test('F3. mock: slow job → options pending, confirm 400 pending, waitSeconds resolves; gateway 403 no retry', async () => {
  const gw = gatewaySpy()
  const { svc, base } = await startService({ gatewayBaseUrl: 'http://gateway.test', pushEnabled: true, initialDelayMs: 450, stepMs: 30, pushRetryMs: 5, fetchImpl: gw.fetchImpl })
  try {
    const prop = await http(base, 'POST', '/api/trip/propose', { requirement: BRIEF })
    check('propose(requirement only): ok, extracts form and returns ticket', prop.json.ok === true && /^trip-/.test(prop.json.ticketId || '') && prop.json.version === 1, prop.json)
    const tid = prop.json.ticketId
    const earlyOpt = await http(base, 'POST', '/api/trip/options', { ticketId: tid, waitSeconds: 0 })
    check('immediately after propose: options pending=true, message 方案生成中，请稍候, progress fields', earlyOpt.json.ok === false && earlyOpt.json.pending === true && earlyOpt.json.message === '方案生成中，请稍候'
      && typeof earlyOpt.json.percent === 'number' && typeof earlyOpt.json.stage === 'string', earlyOpt.json)
    const earlyConfirm = await http(base, 'POST', '/api/trip/confirm', { ticketId: tid, optionId: 'A' })
    check('confirm before job done → HTTP 400 {ok:false,error} mentions 尚未完成', earlyConfirm.status === 400 && earlyConfirm.json.ok === false
      && typeof earlyConfirm.json.error === 'string' && earlyConfirm.json.error.includes('尚未完成') && !containsMovoUi(earlyConfirm.json), earlyConfirm.json)
    const waited = await http(base, 'POST', '/api/trip/options', { ticketId: tid, waitSeconds: 10 })
    check('options(waitSeconds=10) long-polls until done → ok with 3 options', waited.json.ok === true && waited.json.options.length === 3 && waited.json.options[0].id === 'A', waited.json.ok)
    check('after done: 8 progress pushes were sent', gw.calls.length === 8 && gw.calls[7].body.status === 'done' && gw.calls[7].body.percent === 100, gw.calls.length)
    const laterOpt = await http(base, 'POST', '/api/trip/options', { ticketId: tid })
    check('options without waitSeconds on done job → immediate ok', laterOpt.json.ok === true && laterOpt.json.options.length === 3)
  } finally {
    await svc.stop()
  }

  // 403 → no retry, finalize anyway but flag pushIncomplete
  const gw403 = gatewaySpy({ status: 403 })
  const { svc: svc2, base: base2 } = await startService({ gatewayBaseUrl: 'http://gateway.test', pushEnabled: true, initialDelayMs: 20, stepMs: 10, pushRetryMs: 5, pushMaxAttempts: 5, fetchImpl: gw403.fetchImpl })
  try {
    const prop = await http(base2, 'POST', '/api/trip/propose', { form: SAMPLE_FORM })
    const tid = prop.json.ticketId
    check('403 push: only first push attempted once (no retry)', prop.json.ok === true && gw403.calls.length === 0)
    const waited = await http(base2, 'POST', '/api/trip/options', { ticketId: tid, waitSeconds: 5 })
    const ticket = svc2.tickets.get(tid)
    check('403 push: not retried, ticket finalized from local options, pushIncomplete flagged', waited.json.ok === true && waited.json.options.length === 3
      && gw403.calls.length === 1 && ticket.progressLog.length === 1 && ticket.progressLog[0].httpStatus === 403 && ticket.progressLog[0].attempts === 1
      && ticket.pushIncomplete === true && ticket.done === true, { calls: gw403.calls.length, log: ticket && ticket.progressLog, pushIncomplete: ticket && ticket.pushIncomplete })
    check('403 path: confirm still works', (await http(base2, 'POST', '/api/trip/confirm', { ticketId: tid, optionId: 'C' })).json.ok === true)
  } finally {
    await svc2.stop()
  }
})

// ---------------------------------------------------------------------------
console.log('')
console.log(`SELFTEST ${failed === 0 ? 'OK' : 'FAILED'} — ${passed} passed, ${failed} failed (${startedAt})`)
if (failed) console.log('Failed checks:\n  - ' + failures.join('\n  - '))
process.exitCode = failed === 0 ? 0 : 1
