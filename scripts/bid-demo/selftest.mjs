#!/usr/bin/env node
// T-0103 工单 #13 · 标书编制助手（scripts/bid-demo）· 离线自检
// 不联网、不需要 Docker / MOVO 运行栈 / 模型。覆盖：
//   A. 语法：scripts/bid-demo/*.mjs 全部 node --check
//   B. Agent 配置：pages（bid-form kind=form inline 8 字段，无 file、无 actions；bid-review kind=component inline + actions 元数据）/
//      flows（open_form → job → custom（必须带 componentId）→ artifact）/ uiBindings（open_form / job / custom.bidReview / artifact，
//      真实字段名：job.jobId/pushToken，artifact.data.html/summary，data 每个叶子都是 $. 路径）/ toolAllowlist 编译名 / instructions
//   C. pages actions 元数据约束（仅 component 页、≤20、name 正则、label ≤60、fields ≤30 键 / value ≤120；confirm 无 fields）
//   D. 纯 HTML 静态检查：自包含、无外链 / 无 script src / 无外部字体、无 fetch / localStorage / innerHTML / __movo_ui
//   E. 无头 DOM（node:vm + 最小 DOM shim）：
//      bid-form 预填 / 必填与预算校验 / movo:form-submit values+labels / 防重复提交 / 再次 init 重置；
//      bid-review movo:component-init 渲染 8 评分项 / 5 资格 / gaps / 8 章蓝图 / 摘要与进度条 / confirm + revise emit（Promise）/
//      pending 两按钮禁用并显示「处理中…」/ 防重入 / 失败恢复 / 空输入禁用 / 成功后清空 / textContent 防注入 / 新一版 init 解锁
//   F. mock 业务服务（真实 HTTP + 假 MOVO Job 网关）：
//      open_form 预填 → propose（异步 8 阶段 5→100 进度推送、404 重试、done 推送成功后才 finalize）→ review（pending / waitSeconds 长轮询）
//      → assemble（自包含投标书、8 章、页面变化）→ feedback 改版（S3 深化 1800→3200、覆盖率 73→85、预算 150 万、报价 1,410,000、
//      泛化定制章节字数略增、累计继承、feedbackEcho）→ 参数包裹 arguments/args 兼容 → HTML 转义注入
//      → 所有业务 JSON 无 __movo_ui；未知 ticket / 非法表单错误码
// 用法：node scripts/bid-demo/selftest.mjs   （exit 0 = 全部 PASS，exit 1 = 有 FAIL）
//       node scripts/bid-demo/selftest.mjs > D:\movo-poc\poc\t103-selftest\selftest.log 2>&1
import fs from 'node:fs'
import path from 'node:path'
import vm from 'node:vm'
import crypto from 'node:crypto'
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import {
  AGENT_KEY, AGENT_NAME, AGENT_DESC, PAGE_FORM_ID, PAGE_REVIEW_ID, FLOW_ID, FLOW_TITLE, STEP_TITLES, JOB_TITLE,
  FORM_TITLE, REVIEW_TITLE, TOOL_NAMES, BID_TYPES, BIDDERS, COMPONENT_ACTIONS, compiledToolName, toolDefinitions,
  buildPages, buildFlows, buildUiBindings, buildBidAgentConfig, renderInstructions, evaluateBindings, containsMovoUi,
} from './agent-config.mjs'
import {
  SERVICE_NAME, PROGRESS_PLAN, DEFAULT_FORM, SCORE_DEFS, SMART_GAP, PERFORMANCE_GAP, CHAPTER_WORDS_V1,
  buildBidReview, buildBidDocument, bidQuote, chineseUpperAmount, parseFeedback, budgetFromFeedback,
  extractBidRequirement, resolveProposeForm, createBidService, containsMovoUi as mockContainsMovoUi,
} from './mock-service.mjs'
import { loadSopSource, renderSop } from './sop-skill.mjs'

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

const BRIEF = '请按杭州西湖景区 2027 年度会务服务项目帮我编制技术标，采购人：杭州市西湖风景名胜区管理委员会，投标截止时间 2027 年 1 月 15 日，预算 120 万元，投标主体是上海远行，服务范围：会议策划、嘉宾接待与现场执行，补充说明：需要驻场保障'
const PROJECT = '杭州西湖景区 2027 年度会务服务项目'
const PURCHASER = '杭州市西湖风景名胜区管理委员会'
const SAMPLE_FORM = {
  projectName: PROJECT, purchaser: PURCHASER, bidDeadline: '2027-01-15', bidType: '技术标', budget: 1200000,
  bidder: '浙江远行文旅有限公司', serviceScope: '会议策划、嘉宾接待与现场执行', notes: '需要驻场保障',
}
const SAMPLE_REVIEW = buildBidReview({ form: SAMPLE_FORM, version: 1 })
const FB_SMART = '把第 3 章智慧会务写深一点，并补充大屏数据看板'
const FB_BUDGET = '预算改成 150 万'
const FB_GENERIC = '整体表述再精炼一点，突出西湖景区特色'
const FAKE_COMPILED = {
  open_form: compiledToolName('tool-open-form', TOOL_NAMES.open_form),
  propose: compiledToolName('tool-propose', TOOL_NAMES.propose),
  review: compiledToolName('tool-review', TOOL_NAMES.review),
  assemble: compiledToolName('tool-assemble', TOOL_NAMES.assemble),
}

// ---------------------------------------------------------------------------
// A. 语法
// ---------------------------------------------------------------------------
await test('A. syntax: node --check every *.mjs in scripts/bid-demo', () => {
  const files = fs.readdirSync(HERE).filter((f) => f.endsWith('.mjs')).sort()
  check('selftest files include agent-config/setup/selftest/e2e-smoke/mock-service', files.length >= 5, files)
  for (const file of files) {
    const r = spawnSync(process.execPath, ['--check', path.join(HERE, file)], { encoding: 'utf8', timeout: 30000 })
    check(`node --check ${file}`, r.status === 0, r.stderr || r.error || ('exit ' + r.status))
  }
})

// ---------------------------------------------------------------------------
// 最小 DOM shim（node:vm，无 jsdom；只实现 bid-form.html / bid-review.html 用到的 API）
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
  return typeof html === 'string' && html.length > 5000
    && !/<script\b/i.test(html) && !/<link\b/i.test(html) && !/<iframe\b/i.test(html)
    && !/https?:\/\//i.test(html) && !/@import\b/i.test(html)
    && !/\b(?:src|href)\s*=/i.test(html)
}

// ---------------------------------------------------------------------------
// B/C. Agent 配置与 actions 元数据约束
// ---------------------------------------------------------------------------
let CFG = null
const formHtml = read('bid-form.html')
const reviewHtml = read('bid-review.html')
const instructionsTemplate = read('instructions.md')
// T-0112b：SOP 细则已迁进 ordinary Skill（skill/bid-sop/SKILL.md）；instructions 只留身份/路由/硬门禁。
const sopSource = loadSopSource()
const sopBody = renderSop(sopSource.template, FAKE_COMPILED)
await test('B. agent-config: pages / flows / uiBindings / tools / instructions', () => {
  CFG = buildBidAgentConfig({ compiledNames: FAKE_COMPILED, formHtml, reviewHtml, instructionsTemplate })

  check('agent key=bid-desk / name=标书编制助手 / description mentions mock 演示', CFG.key === 'bid-desk' && CFG.key === AGENT_KEY && CFG.name === AGENT_NAME
    && CFG.name === '标书编制助手' && /mock/.test(AGENT_DESC) && /投标|标书/.test(AGENT_DESC))
  check('pluginIds=[] and toolAllowlist has exactly 4 compiled names', Array.isArray(CFG.pluginIds) && CFG.pluginIds.length === 0
    && CFG.toolAllowlist.length === 4 && JSON.stringify(CFG.toolAllowlist) === JSON.stringify(Object.values(FAKE_COMPILED)), CFG.toolAllowlist)
  check('compiled name shape askai_http_<name>_<10 hex>', Object.values(FAKE_COMPILED).every((n) => /^askai_http_[a-z0-9_]+_[0-9a-f]{10}$/.test(n)), Object.values(FAKE_COMPILED))
  check('pages length 2 and order bid-form, bid-review', CFG.pages.length === 2 && CFG.pages[0].id === PAGE_FORM_ID && CFG.pages[1].id === PAGE_REVIEW_ID)

  const form = CFG.pages[0]
  const fields = (form.schema && form.schema.fields) || []
  const spec = [
    ['projectName', 'text', true], ['purchaser', 'text', false], ['bidDeadline', 'date', true], ['bidType', 'select', true],
    ['budget', 'number', false], ['bidder', 'select', true], ['serviceScope', 'textarea', false], ['notes', 'textarea', false],
  ]
  check('form page: kind=form display=inline ttlSeconds=1800 title=确认投标需求', form.kind === 'form' && form.display === 'inline'
    && form.ttlSeconds === 1800 && form.title === FORM_TITLE && form.title === '确认投标需求')
  check('form schema: 8 fields with exact names/order/types/required', fields.length === 8
    && JSON.stringify(fields.map((f) => f.name)) === JSON.stringify(spec.map((s) => s[0]))
    && spec.every(([name, type, required]) => fields.some((f) => f.name === name && f.type === type && Boolean(f.required) === required)),
    fields.map((f) => `${f.name}:${f.type}${f.required ? '*' : ''}`))
  check('form schema: bidType select options 技术标/商务标/技术+商务; bidder select options 浙江远行/上海远行',
    JSON.stringify((fields.find((f) => f.name === 'bidType').options || []).map((o) => o.value)) === JSON.stringify(BID_TYPES)
    && JSON.stringify((fields.find((f) => f.name === 'bidder').options || []).map((o) => o.value)) === JSON.stringify(BIDDERS), BID_TYPES)
  check('form schema: no file field; all fields have Chinese labels', !fields.some((f) => f.type === 'file')
    && fields.every((f) => typeof f.label === 'string' && /[\u4e00-\u9fa5]/.test(f.label)))
  check('form page: html = bid-form.html, no actions, no id field', form.html === formHtml && form.actions === undefined && !fields.some((f) => f.name === 'id'))
  check('platform field types allowed (text/select/textarea/number/date/checkbox/file)', fields.every((f) => ['text', 'select', 'textarea', 'number', 'date', 'checkbox', 'file'].includes(f.type)))

  const reviewPage = CFG.pages[1]
  check('review page: kind=component display=inline no schema no ttlSeconds title=投标审校看板', reviewPage.kind === 'component'
    && reviewPage.display === 'inline' && !reviewPage.schema && reviewPage.ttlSeconds === undefined && reviewPage.title === REVIEW_TITLE)
  check('review page html = bid-review.html (> 2000 chars)', reviewPage.html === reviewHtml && reviewHtml.length > 2000, reviewHtml.length)
  check('review page actions = confirm/revise with labels + fields', JSON.stringify(reviewPage.actions) === JSON.stringify(COMPONENT_ACTIONS), reviewPage.actions)

  const expectedFlows = [{
    id: 'bid', title: '标书编制',
    steps: [
      { type: 'open_form', pageId: 'bid-form', title: '确认投标需求' },
      { type: 'job', title: '编制与审校' },
      { type: 'custom', componentId: 'bid-review', title: '投标审校' },
      { type: 'artifact', title: '投标书' },
    ],
  }]
  check('flows: exactly one flow id=bid, 4 steps with titles and componentId', JSON.stringify(CFG.flows) === JSON.stringify(expectedFlows), CFG.flows)
  check('flows step types are platform-allowed (open_form/job/artifact/custom)', CFG.flows[0].steps.every((s) => ['open_form', 'job', 'artifact', 'custom'].includes(s.type)))
  check('flows ids/title constants and step titles = STEP_TITLES', FLOW_ID === 'bid' && FLOW_TITLE === '标书编制'
    && JSON.stringify(CFG.flows[0].steps.map((s) => s.title)) === JSON.stringify([STEP_TITLES.open_form, STEP_TITLES.job, STEP_TITLES.custom, STEP_TITLES.artifact]))

  const b = CFG.uiBindings
  check('uiBindings: 4 bindings in tool order, all when=$.ok', b.length === 4
    && JSON.stringify(b.map((x) => x.tool)) === JSON.stringify(Object.values(FAKE_COMPILED)) && b.every((x) => x.when === '$.ok'))
  check('uiBindings: types open_form,job,custom.bidReview,artifact', b.map((x) => x.ui.type).join(',') === 'open_form,job,custom.bidReview,artifact', b.map((x) => x.ui.type))
  check('binding open_form: pageId=bid-form, title=$.title, data=$.formData', b[0].ui.pageId === 'bid-form' && b[0].ui.title === '$.title' && b[0].ui.data === '$.formData', b[0].ui)
  check('binding job: jobId=$.ticketId, pushToken=$.callbackToken, title=$.jobTitle', b[1].ui.jobId === '$.ticketId' && b[1].ui.pushToken === '$.callbackToken'
    && b[1].ui.title === '$.jobTitle' && b[1].ui.ticketId === undefined && b[1].ui.callbackToken === undefined, b[1].ui)
  const cu = b[2].ui
  check('binding custom.bidReview: componentId=bid-review, title=$.title, data 10 leaf paths = $.x',
    cu.componentId === 'bid-review' && cu.title === '$.title'
    && JSON.stringify(cu.data) === JSON.stringify({
      ticketId: '$.ticketId', title: '$.title', subtitle: '$.subtitle', version: '$.version', summary: '$.summary',
      items: '$.items', qualifications: '$.qualifications', gaps: '$.gaps', chapters: '$.chapters', feedbackEcho: '$.feedbackEcho',
    }), cu)
  const ar = b[3].ui
  check('binding artifact: title=$.title, data.html=$.html, data.summary=$.summary (no top-level html)', ar.title === '$.title'
    && JSON.stringify(ar.data) === JSON.stringify({ html: '$.html', summary: '$.summary' }) && ar.html === undefined && ar.summary === undefined, ar)
  check('buildUiBindings(compiledNames) equals baked CFG.uiBindings', JSON.stringify(buildUiBindings(FAKE_COMPILED)) === JSON.stringify(b))
  check('buildFlows() equals baked CFG.flows', JSON.stringify(buildFlows()) === JSON.stringify(CFG.flows))

  const ins = CFG.instructions
  const all = ins + '\n' + sopBody
  check('instructions: no unresolved {{PLACEHOLDER}}', !/\{\{[A-Z_]+\}\}/.test(ins))
  check('SOP skill: rendered with compiled tool names, no unresolved {{PLACEHOLDER}}', !/\{\{[A-Z_]+\}\}/.test(sopBody) && Object.values(FAKE_COMPILED).every((n) => sopBody.includes(n)))
  check('SOP skill: name/description non-empty and description ≤1000 chars', sopSource.name === '标书编制 SOP' && sopSource.description.length > 20 && sopSource.description.length <= 1000, { name: sopSource.name, descLen: sopSource.description.length })
  check('instructions template has all 4 {{..._TOOL}} placeholders', ['{{OPEN_FORM_TOOL}}', '{{PROPOSE_TOOL}}', '{{REVIEW_TOOL}}', '{{ASSEMBLE_TOOL}}'].every((k) => instructionsTemplate.includes(k)))
  check('instructions: mentions all 4 compiled tool names', Object.values(FAKE_COMPILED).every((n) => ins.includes(n)))
  check('instructions: main flow [交互页提交] → propose → [组件操作] → assemble, bid-form/bid-review, confirm/revise/instruction',
    all.includes('[交互页提交]') && all.includes('[组件操作]') && all.includes('bid-form') && all.includes('bid-review')
    && all.includes('"action":"confirm"') && all.includes('"action":"revise"') && all.includes('instruction') && all.includes('投标审校看板'))
  check('instructions: waits via bid_review waitSeconds 25 after propose; pending retry ≤2 else 用户说继续',
    all.includes('waitSeconds') && /waitSeconds.{0,4}25|25.{0,4}waitSeconds/.test(all) && all.includes('标书编制中，请稍候') && all.includes('继续') && all.includes('最多再试 2 次'))
  check('instructions: feedback branch: previousTicketId/form/feedback, 智慧会务 keyword, budget feedback, cumulative inheritance, feedbackEcho',
    all.includes('previousTicketId') && all.includes('feedback') && all.includes('智慧会务') && all.includes('预算改成 150 万')
    && all.includes('继承上一版已生效的修改') && all.includes('feedbackEcho') && all.includes('94%'))
  check('instructions: Q&A without tools, no confirmation gate bypass, unknown ticket recovery, no form gate',
    all.includes('分支 B：问答（不要调工具重生成）') && ins.includes('用户没确认审校之前不要调用「生成标书」')
    && all.includes('过期 / 未知') && all.includes('先调用「开表单」') && all.includes('取审校'))
  check('instructions: forbids __movo_ui / JSON directive / fabricated qualifications & prices', ins.includes('__movo_ui')
    && /禁止.{0,40}JSON/.test(ins) && /绝不编造/.test(ins) && ins.includes('不构成真实投标') && ins.includes('法务复核'))
  check('instructions: asks to guide user to the review board in 1–2 sentences, not paste JSON/scoring table',
    ins.includes('1–2 句') && ins.includes('不要') && ins.includes('整段贴出来') && ins.includes('评分表'))
  check('instructions length reasonable (1500 < len < 30000)', ins.length > 1500 && ins.length < 30000, ins.length)
  check('T-0112b split: instructions slimmer than SOP, points to Skill《标书编制 SOP》', ins.includes('Skill《标书编制 SOP》') && ins.length < sopBody.length, { instructions: ins.length, sop: sopBody.length })
  check('T-0112b split: hard gates stay in instructions (no fabrication / no assemble before confirm / no __movo_ui)',
    ins.includes('用户没确认审校之前不要调用「生成标书」') && ins.includes('绝不编造') && ins.includes('__movo_ui') && ins.includes('[交互页提交]'))

  // pure helpers: compiledToolName matches sha256("http:{id}:{label}")[:10]
  const digest = crypto.createHash('sha256').update('http:tool-open-form:bid_open_form').digest('hex').slice(0, 10)
  check('compiledToolName digest = sha256("http:{id}:{name}")[:10]', FAKE_COMPILED.open_form === 'askai_http_bid_open_form_' + digest, FAKE_COMPILED.open_form)
  check('renderInstructions replaces every placeholder', !/\{\{[A-Z_]+\}\}/.test(renderInstructions(instructionsTemplate, FAKE_COMPILED)))

  // tool definitions
  const defs = toolDefinitions('http://host.docker.internal:17895')
  check('toolDefinitions: 4 http tools bid_open_form/bid_propose/bid_review/bid_assemble, all POST active',
    defs.length === 4 && JSON.stringify(defs.map((d) => d.name)) === JSON.stringify(Object.values(TOOL_NAMES))
    && defs.every((d) => d.type === 'http' && d.status === 'active' && d.config.method === 'POST' && d.config.authType === 'none'))
  check('toolDefinitions urls use host.docker.internal:17895 + right paths', defs.map((d) => d.config.url).join('|')
    === 'http://host.docker.internal:17895/api/bid/open-form|http://host.docker.internal:17895/api/bid/propose|http://host.docker.internal:17895/api/bid/review|http://host.docker.internal:17895/api/bid/assemble', defs.map((d) => d.config.url))
  check('bid_open_form inputs: requirement + 8 explicit fields, all optional', (() => {
    const s = defs[0].config.inputSchema
    return ['requirement', 'projectName', 'purchaser', 'bidDeadline', 'bidType', 'budget', 'bidder', 'serviceScope', 'notes'].every((n) => s.some((x) => x.name === n && x.required === false))
  })())
  check('bid_propose inputs: form + 8 flat fields + requirement + feedback + previousTicketId (all optional)', (() => {
    const s = defs[1].config.inputSchema
    return ['form', 'projectName', 'purchaser', 'bidDeadline', 'bidType', 'budget', 'bidder', 'serviceScope', 'notes', 'requirement', 'feedback', 'previousTicketId'].every((n) => s.some((x) => x.name === n && x.required === false))
  })())
  check('bid_review inputs: ticketId required + waitSeconds/feedback optional; timeoutSeconds 45', (() => {
    const s = defs[2].config.inputSchema
    return s.some((x) => x.name === 'ticketId' && x.required === true) && s.some((x) => x.name === 'waitSeconds' && x.required === false)
      && s.some((x) => x.name === 'feedback' && x.required === false) && defs[2].config.timeoutSeconds === 45
  })())
  check('bid_assemble inputs: ticketId required + optional action/version', (() => {
    const s = defs[3].config.inputSchema
    return s.some((x) => x.name === 'ticketId' && x.required === true) && s.some((x) => x.name === 'action' && x.required === false) && s.some((x) => x.name === 'version' && x.required === false)
  })())
  check('tool descriptions encode gates: no propose before form submit, no assemble before confirm, do not paste JSON', /提交[\s\S]{0,80}之后调用/.test(defs[1].description)
    && /确认审校后|用户确认审校后才调用|用户确认审校/.test(defs[3].description) && /不要自己编造/.test(defs[3].description))
})

await test('C. pages actions metadata constraints', () => {
  const actions = CFG.pages[1].actions
  check('only component pages declare actions (bid-form has none)', CFG.pages[0].actions === undefined && Array.isArray(actions))
  check('actions length 2 ≤ 20', actions.length === 2 && actions.length <= 20)
  for (const a of actions) {
    check(`action ${a.name}: name matches ^[A-Za-z][A-Za-z0-9_.:-]{0,63}$`, typeof a.name === 'string' && /^[A-Za-z][A-Za-z0-9_.:-]{0,63}$/.test(a.name), a.name)
    check(`action ${a.name}: label non-empty ≤ 60 chars`, typeof a.label === 'string' && a.label.trim().length > 0 && a.label.length <= 60, a.label)
    check(`action ${a.name}: only name/label/fields keys`, Object.keys(a).every((k) => ['name', 'label', 'fields'].includes(k)), Object.keys(a))
    if (a.fields) {
      check(`action ${a.name}: fields ≤ 30 keys; keys/value non-empty strings ≤ 120`, Object.keys(a.fields).length <= 30
        && Object.entries(a.fields).every(([k, v]) => typeof k === 'string' && k.trim() && k.length <= 120 && typeof v === 'string' && v.trim().length > 0 && v.length <= 120), a.fields)
    }
  }
  check('action names unique', new Set(actions.map((a) => a.name)).size === actions.length)
  check('confirm action: label 确认审校，生成标书, no fields key', actions.some((a) => a.name === 'confirm' && a.label === '确认审校，生成标书' && !('fields' in a)))
  check('revise action: label 需要修改, fields.instruction=修改要求', actions.some((a) => a.name === 'revise' && a.label === '需要修改' && a.fields && a.fields.instruction === '修改要求'))
  check('confirm is first, revise is second', actions[0].name === 'confirm' && actions[1].name === 'revise')
  const ins = CFG.instructions
  const insPlusSop = ins + '\n' + sopBody
  const rs = inlineScript(reviewHtml)
  check('actions match emitted names in bid-review.html and instructions', rs.includes("emit('confirm'") && rs.includes("emit('revise'")
    && insPlusSop.includes('"action":"confirm"') && insPlusSop.includes('"action":"revise"'))
  check('buildPages actions is a copy (mutating result does not change constant)', (() => {
    const p = buildPages('<html></html>', '<html></html>')
    p[1].actions[0].label = 'MUTATED'
    p[1].actions[1].fields.instruction = 'MUTATED'
    return COMPONENT_ACTIONS[0].label === '确认审校，生成标书' && COMPONENT_ACTIONS[1].fields.instruction === '修改要求'
  })())
})

// ---------------------------------------------------------------------------
// D. HTML static checks
// ---------------------------------------------------------------------------
await test('D. pure HTML static: self-contained, bridges, responsive, safe text', () => {
  check('bid-form.html self-contained (no external script/style/font/image/link)', htmlIssues(formHtml).length === 0, htmlIssues(formHtml))
  check('bid-review.html self-contained (no external script/style/font/image/link)', htmlIssues(reviewHtml).length === 0, htmlIssues(reviewHtml))
  const fs1 = inlineScript(formHtml)
  const rs1 = inlineScript(reviewHtml)
  check('bid-form inline script: no fetch/XHR/localStorage/sessionStorage/innerHTML/document.write', !/fetch\s*\(|XMLHttpRequest|localStorage|sessionStorage|innerHTML|document\.write/.test(fs1))
  check('bid-review inline script: no fetch/XHR/localStorage/sessionStorage/innerHTML/document.write', !/fetch\s*\(|XMLHttpRequest|localStorage|sessionStorage|innerHTML|document\.write/.test(rs1))
  check('no static 100vh height in CSS', !/height\s*:\s*100vh/.test(formHtml) && !/height\s*:\s*100vh/.test(reviewHtml))
  check('form: all data-bind fields present', ['projectName', 'purchaser', 'bidDeadline', 'bidType', 'budget', 'bidder', 'serviceScope', 'notes'].every((n) => formHtml.includes('data-bind="' + n + '"')))
  check('form: bridge strings movo:form-ready/init/submit present', fs1.includes('movo:form-ready') && fs1.includes('movo:form-init') && fs1.includes('movo:form-submit') && fs1.includes('values') && fs1.includes('labels'))
  check('form: action = submit; PAGE_ID bid-form', fs1.includes("var PAGE_ID = 'bid-form'") && fs1.includes("var ACTION = 'submit'"))
  check('form: no file input type=file', !/type\s*=\s*["']file["']/i.test(formHtml) && !fs1.includes('file-upload'))
  check('form: Chinese labels present', ['项目名称', '采购人', '投标截止时间', '标书类型', '预算金额（元）', '投标主体', '服务范围与响应重点', '补充说明'].every((s) => formHtml.includes(s)))
  check('form: select options 技术标/商务标/技术+商务 and both bidders', BID_TYPES.every((v) => formHtml.includes('value="' + v + '"')) && BIDDERS.every((v) => formHtml.includes('value="' + v + '"')))
  check('form: mock demo disclaimer visible (mock 演示数据 + 不构成真实投标或法务意见)', formHtml.includes('mock 演示数据，仅用于流程演示，不构成真实投标或法务意见'))
  check('review: uses MovoComponent.emit with promise + fallback postMessage', rs1.includes('MovoComponent.emit') && rs1.includes("type: 'movo:component-action'") && rs1.includes('movo:component-init') && rs1.includes('movo:component-ready'))
  check('review: labels 确认审校，生成标书 / 需要修改 / 提交修改要求 / 处理中… / 无待补充项 present', ['确认审校，生成标书', '需要修改', '提交修改要求', '处理中…', '无待补充项'].every((s) => reviewHtml.includes(s)))
  check('review: status labels 已覆盖 / 部分覆盖 / 待补充 present', ['已覆盖', '部分覆盖', '待补充', '已审校', '第 '].every((s) => rs1.includes(s)))
  check('review: dynamic render uses textContent not innerHTML', rs1.includes('textContent') && !rs1.includes('innerHTML'))
  check('review: responsive media query (max-width 760 / 560 / 420 → single column)', /@media[^{]*max-width:\s*760px/.test(reviewHtml) && /@media[^{]*max-width:\s*560px/.test(reviewHtml)
    && /grid-template-columns:\s*1fr/.test(reviewHtml))
  check('review: layout avoids iframe 100vh / credential embedding', !/token/i.test(rs1) && !/height\s*:\s*100vh/.test(reviewHtml))
  check('review: hint that user may also revise in chat', reviewHtml.includes('对话'))
  check('review: summary ids + matrix/qual/gaps/chapters containers + confirm/revise ids exist', ['summary-total', 'summary-coverage', 'summary-covered', 'summary-gaps', 'summary-words',
    'score-matrix', 'qualification-list', 'gaps-list', 'gaps-empty', 'chapters-list', 'btn-confirm', 'btn-revise', 'revise-input', 'action-hint'].every((id) => reviewHtml.includes('id="' + id + '"')))
})

// ---------------------------------------------------------------------------
// E1. headless DOM: bid-form.html
// ---------------------------------------------------------------------------
await test('E1. DOM bid-form: prefill / validation / submit values+labels / no double submit / re-init', async () => {
  const dom = createDom({
    'f-projectName': 'input', 'f-purchaser': 'input', 'f-bidDeadline': 'input', 'f-bidType': 'select', 'f-budget': 'input',
    'f-bidder': 'select', 'f-serviceScope': 'textarea', 'f-notes': 'textarea', submit: 'button', hint: 'p',
  })
  const page = runPage(formHtml, dom)
  const el = (id) => dom.el(id)
  check('form: posts movo:form-ready {pageId:bid-form}', page.posted.length === 1 && page.posted[0].msg.type === 'movo:form-ready' && page.posted[0].msg.pageId === 'bid-form', page.posted)
  check('form: initially submit disabled and hint says missing project name', el('submit').disabled === true && textOf(el('hint')).includes('请填写项目名称'), textOf(el('hint')))

  page.send({ type: 'movo:form-init', data: { prefill: { ...SAMPLE_FORM } } })
  check('form-init(prefill): fills text/date/number/select fields as strings', el('f-projectName').value === PROJECT && el('f-purchaser').value === PURCHASER
    && el('f-bidDeadline').value === '2027-01-15' && el('f-budget').value === '1200000' && el('f-bidType').value === '技术标'
    && el('f-bidder').value === '浙江远行文旅有限公司' && el('f-serviceScope').value === '会议策划、嘉宾接待与现场执行' && el('f-notes').value === '需要驻场保障',
    { projectName: el('f-projectName').value, bidType: el('f-bidType').value, bidder: el('f-bidder').value, budget: el('f-budget').value })
  check('form-init: submit enabled after valid prefill, hint clear of error', el('submit').disabled === false && textOf(el('hint')).includes('信息齐全'), textOf(el('hint')))
  const collected = page.win.__bidForm.collect()
  check('collect(): budget is number; all 8 fields present; selects as values', collected.projectName === PROJECT && collected.purchaser === PURCHASER
    && collected.bidDeadline === '2027-01-15' && collected.bidType === '技术标' && collected.budget === 1200000
    && collected.bidder === '浙江远行文旅有限公司' && collected.serviceScope === '会议策划、嘉宾接待与现场执行' && collected.notes === '需要驻场保障',
    collected)

  // validation cases
  el('f-projectName').value = ''
  check('validation: empty projectName rejected', page.win.__bidForm.problemOf(page.win.__bidForm.collect()) === '请填写项目名称')
  el('f-projectName').value = PROJECT
  el('f-bidDeadline').value = ''
  check('validation: empty bidDeadline rejected', page.win.__bidForm.problemOf(page.win.__bidForm.collect()).includes('请选择投标截止时间'))
  el('f-bidDeadline').value = '2027/01/15'
  check('validation: rejects non-YYYY-MM-DD bidDeadline', page.win.__bidForm.problemOf(page.win.__bidForm.collect()).includes('YYYY-MM-DD'))
  el('f-bidDeadline').value = '2027-01-15'
  el('f-bidType').value = ''
  check('validation: rejects empty bidType', page.win.__bidForm.problemOf(page.win.__bidForm.collect()).includes('请选择标书类型'))
  el('f-bidType').value = '技术标'
  el('f-bidder').value = ''
  check('validation: rejects empty bidder', page.win.__bidForm.problemOf(page.win.__bidForm.collect()).includes('请选择投标主体'))
  el('f-bidder').value = '浙江远行文旅有限公司'
  el('f-budget').value = '0'
  check('validation: rejects budget=0', page.win.__bidForm.problemOf(page.win.__bidForm.collect()).includes('预算金额'))
  el('f-budget').value = '-5'
  check('validation: rejects negative budget', page.win.__bidForm.problemOf(page.win.__bidForm.collect()).includes('预算金额'))
  el('f-budget').value = 'abc'
  check('validation: rejects non-numeric budget', page.win.__bidForm.problemOf(page.win.__bidForm.collect()).includes('预算金额'))
  el('f-budget').value = ''
  check('validation: empty optional budget is allowed', page.win.__bidForm.problemOf(page.win.__bidForm.collect()) === '')
  el('f-budget').value = '1200000'
  page.win.__bidForm.refresh()
  check('validation: submit re-enabled after restoring valid values', el('submit').disabled === false)

  el('submit').click()
  const submitMsg = page.posted[page.posted.length - 1].msg
  check('submit: posts movo:form-submit with pageId/action/values/labels', submitMsg.type === 'movo:form-submit' && submitMsg.pageId === 'bid-form'
    && submitMsg.action === 'submit' && submitMsg.values && submitMsg.labels, submitMsg)
  check('submit values: projectName/purchaser/deadline/bidType/budget(number)/bidder/serviceScope/notes', submitMsg.values.projectName === PROJECT
    && submitMsg.values.purchaser === PURCHASER && submitMsg.values.bidDeadline === '2027-01-15' && submitMsg.values.bidType === '技术标'
    && submitMsg.values.budget === 1200000 && submitMsg.values.bidder === '浙江远行文旅有限公司'
    && submitMsg.values.serviceScope === '会议策划、嘉宾接待与现场执行' && submitMsg.values.notes === '需要驻场保障', submitMsg.values)
  check('submit labels: Chinese labels for all 8 fields', JSON.stringify(submitMsg.labels) === JSON.stringify({
    projectName: '项目名称', purchaser: '采购人', bidDeadline: '投标截止时间', bidType: '标书类型', budget: '预算金额（元）',
    bidder: '投标主体', serviceScope: '服务范围与响应重点', notes: '补充说明',
  }), submitMsg.labels)
  check('after submit: button disabled, hint says submitted, submitted=true', el('submit').disabled === true && textOf(el('hint')).includes('已提交') && page.win.__bidForm.submitted === true)
  const countBefore = page.posted.length
  el('submit').click()
  await page.flush(2)
  check('double click does not post twice', page.posted.length === countBefore, page.posted.length - countBefore)

  // re-init resets submitted and overwrites fields
  page.send({ type: 'movo:form-init', data: { projectName: '某市 2027 年度会议服务采购项目', purchaser: '某市机关事务管理局', bidDeadline: '2027-02-03', bidType: '商务标', budget: '', bidder: '上海远行会展有限公司', serviceScope: '', notes: '' } })
  check('second form-init resets submitted and overwrites values (selects 商务标 / 上海远行, budget empty)', page.win.__bidForm.submitted === false
    && el('f-projectName').value === '某市 2027 年度会议服务采购项目' && el('f-bidType').value === '商务标' && el('f-bidder').value === '上海远行会展有限公司'
    && el('f-budget').value === '' && el('f-notes').value === '')
  check('second form-init: budget empty allowed, submit enabled', el('submit').disabled === false && page.win.__bidForm.collect().budget === '')
  page.send({ type: 'movo:form-init', data: { projectName: '', purchaser: '', bidDeadline: '', bidType: '', budget: '', bidder: '', serviceScope: '', notes: '' } })
  check('third form-init with empty required fields disables submit and shows hint', el('submit').disabled === true && textOf(el('hint')).includes('请填写项目名称'))
})

// ---------------------------------------------------------------------------
// E2. headless DOM: bid-review.html
// ---------------------------------------------------------------------------
const REVIEW_DOM_IDS = {
  'bid-review-card': 'div', 'review-title': 'h2', 'review-subtitle': 'p', 'review-meta': 'div',
  'summary-grid': 'div', 'summary-total': 'span', 'summary-item-count': 'span', 'summary-coverage': 'span', 'summary-covered': 'span',
  'summary-gaps': 'span', 'summary-partial': 'span', 'summary-words': 'span', 'summary-chapter-count': 'span',
  'coverage-bar-wrap': 'div', 'coverage-bar': 'span',
  'score-note': 'span', 'score-matrix': 'div', 'score-empty': 'div',
  'qualification-note': 'span', 'qualification-list': 'ul', 'qualification-empty': 'div',
  'gap-note': 'span', 'gaps-list': 'ul', 'gaps-empty': 'div',
  'chapters-list': 'ol', 'chapters-empty': 'div',
  'btn-confirm': 'button', 'revise-panel': 'div', 'revise-input': 'textarea', 'btn-revise': 'button', 'action-hint': 'p',
}
function reviewData(ticketId, review) { return { ticketId, ...review } }
const DATA1 = reviewData('bid-20261226-AAAAAAAA', SAMPLE_REVIEW)
const REVIEW2 = buildBidReview({ form: SAMPLE_FORM, version: 2, smart: true, feedbackEcho: FB_SMART })
const DATA2 = reviewData('bid-20261226-BBBBBBBB', REVIEW2)

await test('E2. DOM bid-review: render v1 / summary / matrix / quals / gaps / chapters / confirm+revise / busy / recovery / XSS / fallback', async () => {
  const dom = createDom(REVIEW_DOM_IDS)
  const page = runPage(reviewHtml, dom)
  const el = (id) => dom.el(id)
  const emitted = []
  let emitImpl = async () => ({ ok: true })
  page.win.MovoComponent = { emit(action, payload) { emitted.push({ action, payload }); return emitImpl(action, payload) } }
  check('component: posts movo:component-ready {componentId:bid-review}', page.posted.length === 1 && page.posted[0].msg.type === 'movo:component-ready'
    && page.posted[0].msg.componentId === 'bid-review', page.posted)

  page.send({ type: 'movo:component-init', componentId: 'bid-review', data: DATA1 })
  await page.flush(2)
  check('init v1: title/subtitle from data', textOf(el('review-title')) === '投标审校看板' && textOf(el('review-subtitle')) === `${PROJECT} · 技术标`)
  check('init v1 meta: 第 1 版 + 已审校 (no feedback chip)', textOf(el('review-meta')).includes('第 1 版') && textOf(el('review-meta')).includes('已审校')
    && !textOf(el('review-meta')).includes('已按要求调整'), textOf(el('review-meta')))
  check('summary v1: total 100 分, coverage 73%, covered 73 分, gaps 2 项, words 17,600 字, counts 8/2',
    textOf(el('summary-total')) === '100 分' && textOf(el('summary-coverage')) === '73%' && textOf(el('summary-covered')) === '73 分'
    && textOf(el('summary-gaps')) === '2 项' && textOf(el('summary-words')) === '17,600 字' && textOf(el('summary-item-count')) === '8'
    && textOf(el('summary-partial')) === '2' && textOf(el('summary-chapter-count')) === '8',
    [textOf(el('summary-total')), textOf(el('summary-coverage')), textOf(el('summary-covered')), textOf(el('summary-gaps')), textOf(el('summary-words'))])
  check('summary bar: width 73%, aria-valuenow 73, aria-valuemax 100', el('coverage-bar').style.width === '73%' && el('coverage-bar-wrap').getAttribute('aria-valuenow') === '73'
    && el('coverage-bar-wrap').getAttribute('aria-valuemax') === '100')

  const rows = el('score-matrix').children
  check('matrix: 8 score rows with data-item-id S1..S8 and data-status', rows.length === 8 && rows.map((r) => r.getAttribute('data-item-id')).join(',') === 'S1,S2,S3,S4,S5,S6,S7,S8'
    && rows.map((r) => r.getAttribute('data-status')).join(',') === 'covered,covered,partial,covered,partial,covered,covered,covered')
  check('matrix row: id, title, maxScore 分, 对应章节 第 N 章, status badge, note all rendered; partial rows have amber class', rows.every((r, i) => {
    const it = SAMPLE_REVIEW.items[i]
    const t = textOf(r)
    const badge = nodesWith(r, (n) => n.className && n.className.includes('badge'))[0]
    return t.includes(it.id) && t.includes(it.title) && t.includes(it.maxScore + ' 分') && t.includes(it.chapter) && t.includes(it.chapterTitle) && t.includes(it.note)
      && r.className.includes('status-' + (it.status === 'covered' ? 'covered' : it.status)) && badge && badge.className.includes('status-' + it.status)
      && badge.textContent === (it.status === 'covered' ? '已覆盖' : '部分覆盖')
  }), rows.map((r) => textOf(r).slice(0, 90)))
  check('matrix: S3 note names 签到小程序/AI 议程助理/大屏数据看板; S7 note 报价 ¥1,128,000（预算的 94%）; score-note 6 项已覆盖 · 2 项部分覆盖',
    rows[2].textContent.includes('签到小程序/AI 议程助理/大屏数据看板') && rows[2].textContent.includes('仅覆盖 1 项')
    && rows[6].textContent.includes('报价 ¥1,128,000（预算的 94%）') && textOf(el('score-note')) === '6 项已覆盖 · 2 项部分覆盖')
  const quals = el('qualification-list').children
  check('qualifications: 5 rows, data-status 4 ok + warn, labels+details rendered, warn row has status-warn', quals.length === 5
    && quals.map((q) => q.getAttribute('data-status')).join(',') === 'ok,ok,ok,ok,warn'
    && quals.every((q, i) => textOf(q).includes(SAMPLE_REVIEW.qualifications[i].label) && textOf(q).includes(SAMPLE_REVIEW.qualifications[i].detail)
      && q.className.includes(SAMPLE_REVIEW.qualifications[i].status === 'ok' ? 'status-ok' : 'status-warn'))
    && textOf(quals[0]).includes('✓') && textOf(quals[4]).includes('!'), quals.map((q) => textOf(q).slice(0, 40)))
  const gaps = el('gaps-list').children
  check('gaps: 2 items incl SMART_GAP + PERFORMANCE_GAP; gaps-empty hidden', gaps.length === 2
    && textOf(gaps[0]).includes(SMART_GAP) && textOf(gaps[1]).includes(PERFORMANCE_GAP) && el('gaps-empty').style.display === 'none'
    && el('gaps-list').style.display !== 'none')
  check('chapters: 8 blueprint items with 第 N 章 + title + words + score', el('chapters-list').children.length === 8
    && el('chapters-list').children.every((c, i) => {
      const ch = SAMPLE_REVIEW.chapters[i]
      const t = textOf(c)
      return t.includes('第 ' + ch.no + ' 章') && t.includes(ch.title) && t.includes(ch.words.toLocaleString('en-US') + ' 字') && t.includes(ch.score + ' 分')
    }))
  check('after render: confirm enabled, revise disabled (empty input), hint says 审校完成', el('btn-confirm').disabled === false && el('btn-revise').disabled === true
    && textOf(el('action-hint')).includes('审校完成'), textOf(el('action-hint')))

  // confirm → emit('confirm',{ticketId,version}) → pending 处理中… → locked
  el('btn-confirm').click()
  check('confirm click: busy=true immediately, both buttons disabled and text 处理中…', page.win.__bidReview.state.busy === true
    && el('btn-confirm').disabled === true && el('btn-revise').disabled === true
    && el('btn-confirm').textContent === '处理中…' && el('btn-revise').textContent === '处理中…',
    [el('btn-confirm').textContent, el('btn-revise').textContent])
  el('btn-confirm').click()
  check('confirm second click while busy does not emit again', emitted.length === 1, emitted.length)
  await page.flush(4)
  check('confirm emits exactly confirm {ticketId, version:1}', emitted.length === 1 && emitted[0].action === 'confirm'
    && JSON.stringify(emitted[0].payload) === JSON.stringify({ ticketId: DATA1.ticketId, version: 1 }), emitted)
  check('confirm success: locked, both buttons disabled, label 已确认，正在生成标书…, hint 已确认审校', page.win.__bidReview.state.locked === true
    && page.win.__bidReview.state.confirmed === true && page.win.__bidReview.state.busy === false
    && el('btn-confirm').disabled === true && el('btn-revise').disabled === true
    && el('btn-confirm').textContent === '已确认，正在生成标书…' && textOf(el('action-hint')).includes('已确认审校'), [el('btn-confirm').textContent, textOf(el('action-hint'))])

  // new version init unlocks + shows feedback chip + changed summary
  page.send({ type: 'movo:component-init', componentId: 'bid-review', data: DATA2 })
  await page.flush(2)
  check('v2 init: resets lock and confirmed, buttons enabled state (confirm enabled, revise disabled empty)', page.win.__bidReview.state.locked === false
    && page.win.__bidReview.state.confirmed === false && el('btn-confirm').disabled === false && el('btn-revise').disabled === true
    && el('btn-confirm').textContent === '确认审校，生成标书')
  check('v2 meta: 第 2 版 + 已审校 + 已按要求调整：FB_SMART', textOf(el('review-meta')).includes('第 2 版')
    && textOf(el('review-meta')).includes('已按要求调整') && textOf(el('review-meta')).includes('智慧会务'), textOf(el('review-meta')))
  check('v2 summary: covered 85 分, coverage 85%, gaps 1 项, words 19,000 字, partial 1, bar width 85%', textOf(el('summary-covered')) === '85 分'
    && textOf(el('summary-coverage')) === '85%' && textOf(el('summary-gaps')) === '1 项' && textOf(el('summary-words')) === '19,000 字'
    && textOf(el('summary-partial')) === '1' && el('coverage-bar').style.width === '85%' && el('coverage-bar-wrap').getAttribute('aria-valuenow') === '85')
  check('v2 matrix: S3 covered badge 已覆盖, note 已深化：…; 8 rows; S5 still partial; gaps 1 (only 类似业绩)',
    el('score-matrix').children.length === 8 && el('score-matrix').children[2].getAttribute('data-status') === 'covered'
    && textOf(el('score-matrix').children[2]).includes('已深化：签到小程序、AI 议程助理、大屏数据看板')
    && el('score-matrix').children[4].getAttribute('data-status') === 'partial'
    && el('gaps-list').children.length === 1 && textOf(el('gaps-list')).includes('类似业绩：近三年同类会务服务业绩 2/3')
    && el('chapters-list').children[2].textContent.includes('3,200 字'))

  // revise: whitespace disabled → typed enabled → emit → success clears input
  emitted.length = 0
  el('revise-input').value = '   '
  page.win.__bidReview.syncButtons()
  check('revise: whitespace-only input keeps button disabled', el('btn-revise').disabled === true)
  el('revise-input').value = FB_SMART
  page.win.__bidReview.syncButtons()
  check('revise: non-empty input enables button', el('btn-revise').disabled === false)
  el('btn-revise').click()
  check('revise click: busy=true immediately, both buttons disabled and text 处理中…', page.win.__bidReview.state.busy === true
    && el('btn-confirm').textContent === '处理中…' && el('btn-revise').textContent === '处理中…'
    && el('btn-confirm').disabled === true && el('btn-revise').disabled === true)
  await page.flush(4)
  check('revise emits exactly revise {instruction}', emitted.length === 1 && emitted[0].action === 'revise'
    && JSON.stringify(emitted[0].payload) === JSON.stringify({ instruction: FB_SMART }), emitted)
  check('revise success: busy=false, not locked, input cleared, hint 已提交修改要求, labels restored', page.win.__bidReview.state.busy === false
    && page.win.__bidReview.state.locked === false && el('revise-input').value === '' && textOf(el('action-hint')).includes('已提交修改要求')
    && el('btn-confirm').textContent === '确认审校，生成标书' && el('btn-revise').textContent === '提交修改要求'
    && el('btn-confirm').disabled === false && el('btn-revise').disabled === true, textOf(el('action-hint')))

  // revise failure: recover buttons + show error
  emitImpl = async () => ({ ok: false, error: 'rate_limited', message: '操作太频繁，请稍后再试' })
  emitted.length = 0
  el('revise-input').value = '再深化第 3 章'
  page.win.__bidReview.syncButtons()
  el('btn-revise').click()
  await page.flush(4)
  check('revise failure: busy=false, not locked, buttons restored (confirm enabled, revise enabled with text), error message shown',
    emitted.length === 1 && page.win.__bidReview.state.busy === false && page.win.__bidReview.state.locked === false
    && el('btn-confirm').disabled === false && el('btn-revise').disabled === false
    && el('btn-revise').textContent === '提交修改要求' && textOf(el('action-hint')).includes('提交修改要求') && textOf(el('action-hint')).includes('发送失败')
    && textOf(el('action-hint')).includes('操作太频繁'), textOf(el('action-hint')))

  // confirm failure: recover buttons + show error
  emitted.length = 0
  el('btn-confirm').click()
  await page.flush(4)
  check('confirm failure: busy=false, not locked, not confirmed, confirm enabled, error message shown',
    emitted.length === 1 && page.win.__bidReview.state.busy === false && page.win.__bidReview.state.locked === false
    && page.win.__bidReview.state.confirmed === false && el('btn-confirm').disabled === false
    && el('btn-confirm').textContent === '确认审校，生成标书' && textOf(el('action-hint')).includes('确认审校，生成标书') && textOf(el('action-hint')).includes('发送失败')
    && textOf(el('action-hint')).includes('操作太频繁'), textOf(el('action-hint')))

  // rejected promise also recovers
  emitImpl = async () => { throw new Error('bridge down') }
  emitted.length = 0
  el('btn-confirm').click()
  await page.flush(4)
  check('confirm bridge rejection: recovers busy/locked and shows failure hint', page.win.__bidReview.state.busy === false
    && page.win.__bidReview.state.locked === false && el('btn-confirm').disabled === false && textOf(el('action-hint')).includes('发送失败'), textOf(el('action-hint')))

  // fallback bridge: no MovoComponent → postMessage movo:component-action + hint
  page.send({ type: 'movo:component-init', componentId: 'bid-review', data: DATA1 })
  await page.flush(2)
  page.win.MovoComponent = undefined
  const before = page.posted.length
  el('btn-confirm').click()
  await page.flush(4)
  const last = page.posted[page.posted.length - 1] && page.posted[page.posted.length - 1].msg
  check('fallback: without MovoComponent posts movo:component-action {componentId,action:confirm,data:{ticketId,version}}', page.posted.length === before + 1
    && last && last.type === 'movo:component-action' && last.componentId === 'bid-review' && last.action === 'confirm'
    && JSON.stringify(last.data) === JSON.stringify({ ticketId: DATA1.ticketId, version: 1 }), last)
  check('fallback hint: 提示走了兼容通道', textOf(el('action-hint')).includes('兼容通道'), textOf(el('action-hint')))

  // empty/missing data: empty states, disabled buttons, 无待补充项
  page.send({ type: 'movo:component-init', componentId: 'bid-review', data: { ticketId: '', title: '投标审校看板', version: 1, summary: {}, items: [], qualifications: [], gaps: [], chapters: [], feedbackEcho: '' } })
  await page.flush(2)
  check('empty data: matrix empty + score-empty shown, confirm disabled, gaps-empty says 无待补充项, chapters empty state shown',
    el('score-matrix').children.length === 0 && el('score-empty').style.display === 'block' && el('btn-confirm').disabled === true
    && textOf(el('gaps-empty')) === '无待补充项' && el('gaps-empty').style.display === 'block'
    && el('chapters-list').children.length === 0 && el('chapters-empty').style.display === 'block'
    && textOf(el('action-hint')).includes('尚未准备好'), textOf(el('action-hint')))

  // XSS: evil strings rendered literally via textContent, no elements injected
  const evil = '<img src=x onerror=alert(1)>'
  const evilData = {
    ticketId: 'bid-20261226-CCCCCCCC', title: evil, subtitle: evil, version: 2,
    summary: { totalScore: 100, coveredScore: 85, coverage: 85, coveredCount: 7, partialCount: 1, gapCount: 1, wordCount: 19000 },
    items: [{ id: 'S1', title: evil, maxScore: 10, chapter: '第 1 章', chapterTitle: evil, status: 'covered', note: evil }],
    qualifications: [{ label: evil, status: 'ok', detail: evil }],
    gaps: [evil],
    chapters: [{ no: 1, title: evil, words: 1234, score: 10 }],
    feedbackEcho: evil,
  }
  page.send({ type: 'movo:component-init', componentId: 'bid-review', data: evilData })
  await page.flush(2)
  check('XSS: evil text rendered literally via textContent (title/matrix/qual/gap/chapter/meta), no IMG/SCRIPT nodes created',
    textOf(el('review-title')) === evil && textOf(el('review-subtitle')) === evil && textOf(el('score-matrix')).includes(evil)
    && textOf(el('qualification-list')).includes(evil) && textOf(el('gaps-list')).includes(evil) && textOf(el('chapters-list')).includes(evil)
    && textOf(el('review-meta')).includes(evil)
    && nodesWith(el('bid-review-card'), (n) => n.tagName === 'IMG').length === 0
    && nodesWith(el('bid-review-card'), (n) => n.tagName === 'SCRIPT').length === 0)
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
  const svc = createBidService({ port: 0, host: '127.0.0.1', quiet: true, ...opts })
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

function docOk(doc, form) {
  const quote = Math.round(form.budget * 0.94)
  return doc && doc.quote === quote && selfContained(doc.html)
    && doc.title === `投标书（技术标）· ${form.projectName}`
    && doc.html.includes('本文件由 mock 演示数据自动生成，仅用于流程演示，不构成真实投标文件或法律意见')
    && doc.html.includes('¥' + String(quote).replace(/\B(?=(\d{3})+(?!\d))/g, ',')) && doc.html.includes(chineseUpperAmount(quote))
    && doc.html.includes('人民币') && doc.html.includes('含税') && doc.html.includes('投标函') && doc.html.includes('目录')
    && doc.html.includes('评分项响应索引表') && doc.html.includes('资格证明清单表') && doc.html.includes('报价表')
    && doc.html.includes('服务承诺与增值服务') && doc.html.includes('质量保障与应急预案')
    && [1, 2, 3, 4, 5, 6, 7, 8].every((n) => doc.html.includes(`第 ${n} 章`))
    && doc.html.includes('mock') && !containsMovoUi(doc)
}

// ---------------------------------------------------------------------------
// F1. real async job pushes → pending → done → review → assemble
// ---------------------------------------------------------------------------
await test('F1. mock: propose async 8-stage progress push (404 retry, done-then-finalize) → pending → review → assemble', async () => {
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
    check('health: {ok:true, service:bid-demo-mock, port, pushEnabled, scoring 8 items}', health.status === 200 && health.json.ok === true
      && health.json.service === SERVICE_NAME && health.json.service === 'bid-demo-mock' && Number.isInteger(health.json.port) && health.json.port > 0
      && health.json.pushEnabled === true && Array.isArray(health.json.scoring) && health.json.scoring.length === 8, health.json)

    const open = await http(base, 'POST', '/api/bid/open-form', { requirement: BRIEF })
    responses.push(open)
    const fd = open.json.formData || {}
    check('open_form: parses 项目名/采购人/2027-01-15/预算 1200000/技术标/上海远行/服务范围/补充说明', open.status === 200 && open.json.ok === true
      && open.json.title === '确认投标需求' && open.json.pageId === 'bid-form'
      && fd.projectName === PROJECT && fd.purchaser === PURCHASER && fd.bidDeadline === '2027-01-15' && fd.budget === 1200000
      && fd.bidType === '技术标' && fd.bidder === '上海远行会展有限公司' && fd.serviceScope === '会议策划、嘉宾接待与现场执行'
      && fd.notes === '需要驻场保障' && open.json.source && Array.isArray(open.json.source.used), fd)
    check('open_form: no __movo_ui', !containsMovoUi(open.json) && !open.text.includes('__movo_ui'))
    const openDefault = await http(base, 'POST', '/api/bid/open-form', {})
    responses.push(openDefault)
    check('open_form no args: safe defaults (项目名/采购人/技术标/1200000/浙江远行); bidDeadline is today+21 days',
      openDefault.json.ok === true && openDefault.json.formData.projectName === '2027 年度会务服务采购项目'
      && openDefault.json.formData.purchaser === PURCHASER && openDefault.json.formData.bidType === '技术标'
      && openDefault.json.formData.budget === 1200000 && openDefault.json.formData.bidder === '浙江远行文旅有限公司'
      && openDefault.json.formData.bidDeadline === extractBidRequirement({ requirement: '' }).formData.bidDeadline, openDefault.json.formData)

    // pure extraction variants
    const plus = extractBidRequirement({ requirement: '帮我投 2027 年度会务服务采购项目，技术+商务，预算 120w，上海远行' })
    check('extract: 技术+商务 / 120w→1200000 / 上海远行→上海远行会展有限公司', plus.formData.bidType === '技术+商务'
      && plus.formData.budget === 1200000 && plus.formData.bidder === '上海远行会展有限公司', plus.formData)
    const biz = extractBidRequirement({ requirement: '编制某市 2027 年度会议服务采购项目商务标，预算 1500000 元' })
    check('extract: 商务标 / 1500000 元 → 1500000; 项目名 with 项目', biz.formData.bidType === '商务标' && biz.formData.budget === 1500000
      && biz.formData.projectName.includes('项目'), biz.formData)
    const defaultDate = extractBidRequirement({ requirement: '' }).formData.bidDeadline
    const d = new Date(); d.setDate(d.getDate() + 21)
    const expectDate = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
    check('extract: default bidDeadline = today + 21 days (YYYY-MM-DD)', defaultDate === expectDate, { defaultDate, expectDate })

    const prop = await http(base, 'POST', '/api/bid/propose', { form: fd })
    responses.push(prop)
    tid = prop.json.ticketId
    check('propose: {ok,ticketId bid-YYYYMMDD-HEX8,callbackToken cbt_32hex,jobTitle 标书编制进度,title 标书编制中,version 1,percent 0,form echo}',
      prop.status === 200 && prop.json.ok === true && /^bid-\d{8}-[A-F0-9]{8}$/.test(tid || '')
      && /^cbt_[a-f0-9]{32}$/.test(prop.json.callbackToken || '') && prop.json.jobTitle === JOB_TITLE && prop.json.title === '标书编制中'
      && prop.json.version === 1 && prop.json.percent === 0 && prop.json.form && prop.json.form.budget === 1200000 && !containsMovoUi(prop.json),
      { ticketId: tid, jobTitle: prop.json.jobTitle, version: prop.json.version })

    const pending = await http(base, 'POST', '/api/bid/review', { ticketId: tid, waitSeconds: 0 })
    responses.push(pending)
    check('review while generating: {ok:false,pending:true,message:"标书编制中，请稍候"} + ticketId/percent/stage',
      pending.status === 200 && pending.json.ok === false && pending.json.pending === true && pending.json.message === '标书编制中，请稍候'
      && pending.json.ticketId === tid && typeof pending.json.percent === 'number' && typeof pending.json.stage === 'string' && !containsMovoUi(pending.json), pending.json)

    const early = await http(base, 'POST', '/api/bid/assemble', { ticketId: tid, action: 'confirm' })
    responses.push(early)
    check('assemble before done → HTTP 400 {ok:false,error} mentions 尚未完成', early.status === 400 && early.json.ok === false
      && typeof early.json.error === 'string' && early.json.error.includes('尚未完成') && !containsMovoUi(early.json), early.json)

    const rev = await http(base, 'POST', '/api/bid/review', { ticketId: tid, waitSeconds: 10 })
    responses.push(rev)
    const rj = rev.json
    const items = rj.items || []
    check('review(waitSeconds): resolves after job done; title 投标审校看板, subtitle 项目名 · 技术标, version 1, feedbackEcho ""',
      rev.status === 200 && rj.ok === true && rj.ticketId === tid && rj.title === REVIEW_TITLE && rj.subtitle === `${PROJECT} · 技术标`
      && rj.version === 1 && rj.feedbackEcho === '' && !containsMovoUi(rj), { title: rj.title, subtitle: rj.subtitle })
    check('review v1 summary: totalScore 100, coveredScore 73, coverage 73, coveredCount 6, partialCount 2, gapCount 2, wordCount 17600',
      rj.summary && rj.summary.totalScore === 100 && rj.summary.coveredScore === 73 && rj.summary.coverage === 73
      && rj.summary.coveredCount === 6 && rj.summary.partialCount === 2 && rj.summary.gapCount === 2 && rj.summary.wordCount === 17600, rj.summary)
    check('review v1 items: 8 items S1..S8 with chapter 第 N 章 + chapterTitle + note; maxScores 10,15,12,12,15,10,15,11',
      items.length === 8 && items.map((it) => it.id).join(',') === 'S1,S2,S3,S4,S5,S6,S7,S8'
      && items.map((it) => it.maxScore).join(',') === '10,15,12,12,15,10,15,11'
      && items.every((it, i) => it.chapter === `第 ${i + 1} 章` && it.chapterTitle && it.note)
      && items.map((it) => it.status).join(',') === 'covered,covered,partial,covered,partial,covered,covered,covered',
      items.map((it) => `${it.id}:${it.status}`))
    check('review v1 notes: S3 partial (三项仅覆盖 1 项), S5 partial (2/3), S7 covered note 报价 ¥1,128,000（预算的 94%）',
      items[2].note.includes('签到小程序/AI 议程助理/大屏数据看板三项中仅覆盖 1 项')
      && items[4].note.includes('2/3') && items[6].note === '报价 ¥1,128,000（预算的 94%）',
      { s3: items[2].note, s5: items[4].note, s7: items[6].note })
    check('review v1 gaps: SMART_GAP + PERFORMANCE_GAP exact', (rj.gaps || []).length === 2
      && rj.gaps.includes(SMART_GAP) && rj.gaps.includes(PERFORMANCE_GAP), rj.gaps)
    check('review v1 qualifications: 5, statuses ok×4 + warn (类似业绩); details non-empty', (rj.qualifications || []).length === 5
      && rj.qualifications.map((q) => q.status).join(',') === 'ok,ok,ok,ok,warn'
      && rj.qualifications.every((q) => q.label && q.detail)
      && rj.qualifications.find((q) => q.label === '类似业绩').detail.includes('2/3'), rj.qualifications)
    check('review v1 chapters: 8 {no,title,words,score}, words base array, score = maxScore',
      (rj.chapters || []).length === 8 && rj.chapters.map((c) => c.words).join(',') === CHAPTER_WORDS_V1.join(',')
      && rj.chapters.every((c, i) => c.no === i + 1 && c.title === items[i].title && c.score === items[i].maxScore), rj.chapters)

    // progress push assertions
    const calls = gw.calls
    const percents = calls.map((c) => c.body && c.body.percent)
    const distinct = percents.filter((p, i) => i === 0 || p !== percents[i - 1])
    check('8 progress pushes, percentages 5→18→32→46→60→74→88→100 in order', JSON.stringify(distinct) === JSON.stringify(PROGRESS_PLAN.map((p) => p.percent))
      && JSON.stringify(distinct) === JSON.stringify([5, 18, 32, 46, 60, 74, 88, 100]), distinct)
    const firstByPercent = new Map()
    for (const c of calls) if (!firstByPercent.has(c.body.percent)) firstByPercent.set(c.body.percent, c.body)
    check('8 stage names in order: 解析招标文件/提取资格条件/拆解评分项/匹配公司资质/规划章节蓝图/匹配业绩案例/生成章节初稿/完成编制',
      PROGRESS_PLAN.every((p) => {
        const b = firstByPercent.get(p.percent)
        return b && b.stage === p.stage && b.status === p.status && b.detail && b.detail.code === p.code
      }) && JSON.stringify([...firstByPercent.values()].map((b) => b.stage)) === JSON.stringify(['解析招标文件', '提取资格条件', '拆解评分项', '匹配公司资质', '规划章节蓝图', '匹配业绩案例', '生成章节初稿', '完成编制']),
      [...firstByPercent.values()].map((b) => b.stage))
    check('progress status: running ×7 then done ×1; detail.reviewReady only on done', calls.filter((c) => c.body.status === 'running').length >= 7
      && firstByPercent.get(100).status === 'done' && firstByPercent.get(100).detail.reviewReady === true && firstByPercent.get(88).detail.reviewReady === false)
    check('progress URL = {gateway}/askai-api/api/jobs/{ticketId}/progress, POST', calls.every((c) => c.url === 'http://gateway.test/root/askai-api/api/jobs/' + tid + '/progress' && c.method === 'POST'), calls[0] && calls[0].url)
    check('progress header x-movo-job-token = callbackToken, content-type json', calls.every((c) => c.headers['x-movo-job-token'] === prop.json.callbackToken
      && String(c.headers['content-type']).includes('application/json')))
    check('progress payload title=标书编制进度, detail ticketId/revision/projectName/bidType/budget/mock', calls.every((c) => c.body.title === JOB_TITLE
      && c.body.detail.ticketId === tid && c.body.detail.revision === 1 && c.body.detail.projectName === PROJECT
      && c.body.detail.bidType === '技术标' && c.body.detail.budget === 1200000 && c.body.detail.mock === true))
    check('404 retried: first stage attempted 3 times (2 failed + 1 ok), then 7 more', gw.calls.filter((c) => c.body.percent === 5).length === 3 && calls.length === 10, { total: calls.length })
    const ticket = svc.tickets.get(tid)
    check('ticket: progressLog 8 entries, no pushIncomplete, done, percent 100, stage 完成编制', ticket && ticket.progressLog.length === 8
      && ticket.pushIncomplete === false && ticket.done === true && ticket.percent === 100 && ticket.stage === '完成编制'
      && ticket.progressLog[0].attempts === 3 && ticket.progressLog[0].ok === true, ticket && { log: ticket.progressLog.length, stage: ticket.stage })
    check('finalize happens only after done push success (ticket.done was false inside done push)', doneObservedAtDonePush === false, doneObservedAtDonePush)

    const asm = await http(base, 'POST', '/api/bid/assemble', { ticketId: tid, action: 'confirm', version: 1 })
    responses.push(asm)
    const aj = asm.json
    const html1 = aj.html || ''
    check('assemble: title 投标书（技术标）· 项目名, summary 共 8 章 / 覆盖 73% / 报价 ¥1,128,000 / 待补充 2 项, version 1',
      asm.status === 200 && aj.ok === true && aj.title === `投标书（技术标）· ${PROJECT}`
      && aj.summary === '共 8 章 / 评分项覆盖 73% / 报价 ¥1,128,000 / 待补充 2 项' && aj.version === 1, { title: aj.title, summary: aj.summary })
    check('assemble html: self-contained with required sections, chapters, disclaimers, quote, uppercase, 含税, no __movo_ui',
      docOk({ title: aj.title, summary: aj.summary, html: html1, quote: aj.quote, version: aj.version }, SAMPLE_FORM) && aj.quote === 1128000
      && aj.coverage === 73 && aj.html.includes('投标主体') && aj.html.includes('投标截止时间') && aj.html.includes('2027-01-15')
      && aj.html.includes('标书类型') && aj.html.includes('v1') && !html1.includes('2026 年西湖景区年度会议服务项目'),
      { title: aj.title, chars: html1.length })
    check('assemble v1 html does not yet contain the 3 deepened module names (they belong to v2)', !html1.includes('签到小程序')
      && !html1.includes('AI 议程助理') && !html1.includes('大屏数据看板'))

    // errors
    const badTicket = await http(base, 'POST', '/api/bid/assemble', { ticketId: 'bid-20260101-DEADBEEF' })
    responses.push(badTicket)
    check('assemble unknown ticket → HTTP 400 JSON {ok:false,error}', badTicket.status === 400 && badTicket.json.ok === false
      && typeof badTicket.json.error === 'string' && badTicket.json.error.length > 3 && !containsMovoUi(badTicket.json), badTicket.json)
    const badReview = await http(base, 'POST', '/api/bid/review', { ticketId: 'bid-20260101-DEADBEEF', waitSeconds: 0 })
    responses.push(badReview)
    check('review unknown ticket → HTTP 200 {ok:false,code:not_found}', badReview.status === 200 && badReview.json.ok === false
      && badReview.json.code === 'not_found' && !containsMovoUi(badReview.json), badReview.json)
    const badPropose = await http(base, 'POST', '/api/bid/propose', {})
    const badForm = await http(base, 'POST', '/api/bid/propose', { form: { projectName: '', bidDeadline: '', bidType: '', bidder: '', budget: -1 } })
    responses.push(badPropose, badForm)
    check('propose missing form/requirement → invalid_request with fields', badPropose.json.ok === false && badPropose.json.code === 'invalid_request'
      && Array.isArray(badPropose.json.fields) && badPropose.json.fields.length >= 1, badPropose.json)
    check('propose invalid form → invalid_request lists projectName/bidDeadline/bidType/bidder/budget', badForm.json.ok === false
      && badForm.json.code === 'invalid_request' && ['projectName', 'bidDeadline', 'bidType', 'bidder', 'budget'].every((f) => (badForm.json.fields || []).some((x) => x.field === f)), badForm.json.fields)
    check('no __movo_ui in any HTTP response of F1', responses.every((r) => !containsMovoUi(r.json) && !String(r.text).includes('__movo_ui')))
  } finally {
    await svc.stop()
  }
})

// ---------------------------------------------------------------------------
// F2. feedback 改版（S3 / 预算 150 万 / 泛化定制 / 累计继承）+ 包裹参数 + 转义
// ---------------------------------------------------------------------------
await test('F2. mock: feedback revise changes review/doc (smart 1800→3200, 73→85, budget 150 万, generic custom, cumulative), args wrapper, escaping', async () => {
  const gw = gatewaySpy()
  const { svc, base } = await startService({ gatewayBaseUrl: 'http://gateway.test', pushEnabled: false, fetchImpl: gw.fetchImpl })
  const responses = []
  try {
    const health = await http(base, 'GET', '/health')
    check('health pushEnabled=false (selftest isolated)', health.json.pushEnabled === false)

    // args wrapper forms the runtime might send
    const wrappedOpen = await http(base, 'POST', '/api/bid/open-form', { arguments: JSON.stringify({ requirement: BRIEF }) })
    check('args wrapper: {arguments:"{json}"} accepted by open_form', wrappedOpen.json.ok === true && wrappedOpen.json.formData.projectName === PROJECT
      && wrappedOpen.json.formData.bidDeadline === '2027-01-15' && wrappedOpen.json.formData.budget === 1200000, wrappedOpen.json.formData)
    const wrappedPropose = await http(base, 'POST', '/api/bid/propose', { args: { form: SAMPLE_FORM } })
    check('args wrapper: {args:{form}} accepted by propose; pushEnabled=false finalizes immediately', wrappedPropose.json.ok === true
      && /^bid-/.test(wrappedPropose.json.ticketId || '') && wrappedPropose.json.version === 1, wrappedPropose.json)
    const tid0 = wrappedPropose.json.ticketId
    const wrappedReview = await http(base, 'POST', '/api/bid/review', { arguments: JSON.stringify({ ticketId: tid0, waitSeconds: 0 }) })
    check('args wrapper: {arguments:"{json}"} accepted by review (already done) → ok v1 73%', wrappedReview.json.ok === true
      && wrappedReview.json.summary.coverage === 73 && wrappedReview.json.items.length === 8)
    check('pushEnabled=false: no gateway fetch calls', gw.calls.length === 0, gw.calls.length)

    // pure feedback parsing
    check('parseFeedback: 智慧会务/数字化/第 3 章/签到/AI 议程 all set smart=true, custom=false',
      ['智慧会务再深化', '数字化部分加强', '第 3 章写深一点', '第3章细化', '加入签到模块', 'AI 议程介绍'].every((fb) => {
        const p = parseFeedback(fb); return p.smart === true && p.custom === false
      }))
    check('budgetFromFeedback: 预算改成 150 万 → 1500000; 1500000 → 1500000; 预算从 120 万改成 150 万 → 1500000; 150w → 1500000; 第 3 章字数改成 3200 → null',
      budgetFromFeedback('预算改成 150 万') === 1500000 && budgetFromFeedback('1500000') === 1500000
      && budgetFromFeedback('预算从 120 万改成 150 万') === 1500000 && budgetFromFeedback('改成 150w') === 1500000
      && budgetFromFeedback('把第 3 章字数改成 3200') === null)
    const both = parseFeedback('把第 3 章智慧会务写深一点，预算改成 150 万')
    check('parseFeedback combined: smart=true + budgetFromText=1500000 + custom=false', both.smart === true && both.budgetFromText === 1500000 && both.custom === false, both)
    const generic = parseFeedback(FB_GENERIC)
    check('parseFeedback generic: smart=false, budget=null, custom=true', generic.smart === false && generic.budgetFromText === null && generic.custom === true, generic)

    // F2.1 feedback 深化第 3 章
    const p1 = await http(base, 'POST', '/api/bid/propose', { form: SAMPLE_FORM, feedback: FB_SMART, previousTicketId: tid0 })
    responses.push(p1)
    const r1 = await http(base, 'POST', '/api/bid/review', { ticketId: p1.json.ticketId, waitSeconds: 5 })
    responses.push(r1)
    const rj1 = r1.json
    check('revise v2: propose version=2; review ok version=2, feedbackEcho=FB_SMART, subtitle same, 8 items', p1.json.ok === true && p1.json.version === 2
      && rj1.ok === true && rj1.version === 2 && rj1.feedbackEcho === FB_SMART && rj1.subtitle === `${PROJECT} · 技术标` && rj1.items.length === 8,
      { version: rj1.version, echo: rj1.feedbackEcho })
    check('revise v2 S3: covered, note 已深化：签到小程序、AI 议程助理、大屏数据看板; S5 still partial; statuses 7 covered + 1 partial',
      rj1.items[2].status === 'covered' && rj1.items[2].note === '已深化：签到小程序、AI 议程助理、大屏数据看板'
      && rj1.items[4].status === 'partial' && rj1.items.filter((it) => it.status === 'covered').length === 7)
    check('revise v2 summary: coveredScore 85, coverage 85, coveredCount 7, partialCount 1, gapCount 1, wordCount 19000',
      rj1.summary.coveredScore === 85 && rj1.summary.coverage === 85 && rj1.summary.coveredCount === 7
      && rj1.summary.partialCount === 1 && rj1.summary.gapCount === 1 && rj1.summary.wordCount === 19000, rj1.summary)
    check('revise v2 chapters: ch3 words 3200, other chapters unchanged from v1; gaps only PERFORMANCE_GAP',
      rj1.chapters[2].words === 3200 && rj1.chapters.every((c, i) => i === 2 || c.words === CHAPTER_WORDS_V1[i])
      && rj1.gaps.length === 1 && rj1.gaps[0] === PERFORMANCE_GAP, { words: rj1.chapters.map((c) => c.words), gaps: rj1.gaps })
    const c1 = await http(base, 'POST', '/api/bid/assemble', { ticketId: p1.json.ticketId, action: 'confirm' })
    responses.push(c1)
    const html2 = c1.json.html || ''
    check('revise v2 assemble: 85% summary, html differs from v1, includes 签到小程序 / AI 议程助理 / 大屏数据看板 + 3rd case + 3 cases, self-contained',
      c1.json.ok === true && c1.json.version === 2 && selfContained(html2)
      && c1.json.summary === '共 8 章 / 评分项覆盖 85% / 报价 ¥1,128,000 / 待补充 1 项'
      && html2.includes('签到小程序') && html2.includes('AI 议程助理') && html2.includes('大屏数据看板')
      && html2.includes('2026 年西湖景区年度会议服务项目') && (html2.match(/class="case"/g) || []).length === 3
      && (html2.match(/class="case pending"/g) || []).length === 0 && !containsMovoUi(c1.json),
      { summary: c1.json.summary, cases: (html2.match(/class="case"/g) || []).length, chars: html2.length })

    // F2.2 v3 budget-only feedback after v2: inherits smart, updates budget
    const p2 = await http(base, 'POST', '/api/bid/propose', { form: SAMPLE_FORM, feedback: FB_BUDGET, previousTicketId: p1.json.ticketId })
    responses.push(p2)
    check('revise v3 (budget feedback): version 3, form.budget updated to 1500000 via feedback (form submitted 1200000)', p2.json.ok === true
      && p2.json.version === 3 && p2.json.budget === 1500000 && p2.json.form.budget === 1500000, { version: p2.json.version, budget: p2.json.budget })
    const r2 = await http(base, 'POST', '/api/bid/review', { ticketId: p2.json.ticketId, waitSeconds: 5 })
    responses.push(r2)
    const rj2 = r2.json
    check('revise v3 review: S7 note 报价 ¥1,410,000（预算的 94%）; S3 still covered (inherited), coverage 85, gaps 1, wordCount 19000, version 3',
      rj2.ok === true && rj2.version === 3 && rj2.items[6].note === '报价 ¥1,410,000（预算的 94%）' && rj2.items[2].status === 'covered'
      && rj2.summary.coverage === 85 && rj2.summary.gapCount === 1 && rj2.summary.wordCount === 19000
      && rj2.feedbackEcho === FB_BUDGET, { s7: rj2.items && rj2.items[6], summary: rj2.summary })
    const c2 = await http(base, 'POST', '/api/bid/assemble', { ticketId: p2.json.ticketId, action: 'confirm', version: 3 })
    responses.push(c2)
    const html3 = c2.json.html || ''
    check('revise v3 assemble: summary 85% / ¥1,410,000, quote 1410000, uppercase 壹佰肆拾壹万元整, html differs from v1/v2, self-contained',
      c2.json.ok === true && c2.json.version === 3 && c2.json.quote === 1410000 && selfContained(html3)
      && c2.json.summary === '共 8 章 / 评分项覆盖 85% / 报价 ¥1,410,000 / 待补充 1 项'
      && html3.includes('¥1,410,000') && html3.includes('人民币壹佰肆拾壹万元整') && html3.includes('含税')
      && html3 !== html2 && html3.includes('签到小程序'), { summary: c2.json.summary, chars: html3.length })

    // F2.3 generic feedback after v3: customized, words increase, gaps preserved (smart inherited)
    const p3 = await http(base, 'POST', '/api/bid/propose', { form: { ...SAMPLE_FORM, budget: 1500000 }, feedback: FB_GENERIC, previousTicketId: p2.json.ticketId })
    responses.push(p3)
    const r3 = await http(base, 'POST', '/api/bid/review', { ticketId: p3.json.ticketId, waitSeconds: 5 })
    responses.push(r3)
    const rj3 = r3.json
    check('revise v4 (generic): version 4, feedbackEcho=FB_GENERIC, S1 note + 定制化, wordCount 20400 > 19000, gaps retained (1), coverage 85',
      p3.json.ok === true && p3.json.version === 4 && rj3.ok === true && rj3.version === 4 && rj3.feedbackEcho === FB_GENERIC
      && rj3.items[0].note.includes('已结合补充要求作定制化补充') && rj3.summary.wordCount === 20400
      && rj3.summary.gapCount === 1 && rj3.summary.coverage === 85
      && rj3.chapters[0].words === 2800 && rj3.chapters[2].words === 3200 && rj3.chapters[1].words === 3600,
      { summary: rj3.summary, s1: rj3.items && rj3.items[0].note, words: rj3.chapters && rj3.chapters.map((c) => c.words) })
    const c3 = await http(base, 'POST', '/api/bid/assemble', { ticketId: p3.json.ticketId, action: 'confirm' })
    responses.push(c3)
    const html4 = c3.json.html || ''
    check('revise v4 assemble: html differs from v3, includes custom feedback excerpt 整体表述再精炼一点, self-contained',
      c3.json.ok === true && c3.json.version === 4 && selfContained(html4) && html4 !== html3
      && html4.includes('整体表述再精炼一点') && html4.includes('针对补充要求') && !containsMovoUi(c3.json), { chars: html4.length })

    // F2.4 fresh budget-only feedback from v1 (no previous): stays 73% but recalculates quote; bare "1500000" also parsed
    const p4 = await http(base, 'POST', '/api/bid/propose', { form: SAMPLE_FORM, feedback: '1500000' })
    responses.push(p4)
    const r4 = await http(base, 'POST', '/api/bid/review', { ticketId: p4.json.ticketId, waitSeconds: 5 })
    responses.push(r4)
    check('fresh budget-only feedback "1500000": version 1, budget 1500000, S7 note 1,410,000, S3 still partial (73%), gaps 2, wordCount 17600',
      p4.json.ok === true && p4.json.version === 1 && p4.json.budget === 1500000 && r4.json.ok === true
      && r4.json.version === 1 && r4.json.items[6].note === '报价 ¥1,410,000（预算的 94%）' && r4.json.items[2].status === 'partial'
      && r4.json.summary.coverage === 73 && r4.json.summary.gapCount === 2 && r4.json.summary.wordCount === 17600,
      { version: r4.json.version, s7: r4.json.items && r4.json.items[6], summary: r4.json.summary })

    // F2.5 flat fields, requirement-only, missing budget default, invalid field errors
    const flat = await http(base, 'POST', '/api/bid/propose', { projectName: '某市 2027 年度会议服务采购项目', bidDeadline: '2027-02-03', bidType: '商务标', bidder: '上海远行会展有限公司' })
    responses.push(flat)
    check('propose with flat fields (no form object): ok; missing budget defaults to 1200000', flat.json.ok === true && flat.json.form
      && flat.json.form.budget === 1200000 && flat.json.form.projectName === '某市 2027 年度会议服务采购项目' && flat.json.version === 1, flat.json)
    const reqOnly = await http(base, 'POST', '/api/bid/propose', { requirement: BRIEF })
    responses.push(reqOnly)
    check('propose with requirement only: extracts form, ok, budget 1200000, 上海远行会展有限公司', reqOnly.json.ok === true && reqOnly.json.form
      && reqOnly.json.form.projectName === PROJECT && reqOnly.json.form.bidder === '上海远行会展有限公司' && reqOnly.json.form.budget === 1200000)
    const missing = await http(base, 'POST', '/api/bid/propose', { form: { projectName: '', bidDeadline: 'not-a-date', bidType: '', bidder: '', budget: 0 } })
    responses.push(missing)
    check('propose invalid form: invalid_request lists projectName/bidDeadline/bidType/bidder/budget', missing.json.ok === false
      && missing.json.code === 'invalid_request' && ['projectName', 'bidDeadline', 'bidType', 'bidder', 'budget'].every((f) => missing.json.fields.some((x) => x.field === f)), missing.json.fields)
    check('resolveProposeForm flat/invalid internal helper: budget missing ok, budget 0 invalid',
      resolveProposeForm({ form: { ...SAMPLE_FORM, budget: undefined } }).errors.length === 0
      && resolveProposeForm({ form: { ...SAMPLE_FORM, budget: 0 } }).errors.some((e) => e.field === 'budget')
      && resolveProposeForm({}).errors.some((e) => e.field === 'form'))

    // F2.6 HTML escaping of untrusted form/feedback text
    const evil = '<img src=x onerror=alert(1)>'
    const evilForm = { ...SAMPLE_FORM, projectName: evil, purchaser: evil, serviceScope: '<script>alert(1)</script>', notes: '<iframe src=x></iframe>' }
    const ep = await http(base, 'POST', '/api/bid/propose', { form: evilForm, feedback: '请按 <b>' + evil + '</b> 调整' })
    responses.push(ep)
    check('evil form text accepted for demo and stored in ticket review subtitle', ep.json.ok === true && /^bid-/.test(ep.json.ticketId || ''), ep.json)
    const er = await http(base, 'POST', '/api/bid/review', { ticketId: ep.json.ticketId, waitSeconds: 5 })
    responses.push(er)
    check('evil review: subtitle includes raw project name (JSON, not HTML)', er.json.ok === true && er.json.subtitle.startsWith(evil), er.json.subtitle)
    const ec = await http(base, 'POST', '/api/bid/assemble', { ticketId: ep.json.ticketId, action: 'confirm' })
    responses.push(ec)
    const ehtml = ec.json.html || ''
    check('assemble escapes untrusted form/feedback: no live <img>/<script>/<iframe>/<b>, escaped text present, no http(s)/@import',
      ec.json.ok === true && !/<img\b/i.test(ehtml) && !/<script\b/i.test(ehtml)
      && !/<\/?(?:iframe|link|object)\b/i.test(ehtml) && !/https?:\/\//i.test(ehtml)
      && !/@import\b/i.test(ehtml)
      && ehtml.includes('&lt;img src=x onerror=alert(1)&gt;') && ehtml.includes('&lt;script&gt;alert(1)&lt;/script&gt;')
      && !ehtml.includes('<script>alert(1)</script>'), { hasImgTag: /<img\b/i.test(ehtml), chars: ehtml.length })

    check('mock containsMovoUi helper detects nested __movo_ui', mockContainsMovoUi({ a: { b: { __movo_ui: { type: 'x' } } } }) === true
      && mockContainsMovoUi({ ok: true, items: [] }) === false)

    // F2.7 pure builder sanity
    const pure1 = buildBidReview({ form: SAMPLE_FORM, version: 1 })
    const pure2 = buildBidReview({ form: SAMPLE_FORM, version: 1, smart: true })
    check('buildBidReview pure: deterministic, no __movo_ui; smart swaps S3 & removes SMART_GAP; quote 94%',
      JSON.stringify(pure1) === JSON.stringify(SAMPLE_REVIEW) && !containsMovoUi(pure1) && pure2.items[2].status === 'covered'
      && pure2.gaps.length === 1 && bidQuote(SAMPLE_FORM) === 1128000)
    const fixedNow = new Date('2026-12-26T12:00:00Z')
    const dd1 = buildBidDocument({ form: SAMPLE_FORM, review: pure1, version: 1, now: fixedNow })
    const dd1b = buildBidDocument({ form: SAMPLE_FORM, review: pure1, version: 1, now: fixedNow })
    const dd2 = buildBidDocument({ form: SAMPLE_FORM, review: pure2, version: 2, smart: true, now: fixedNow })
    check('buildBidDocument pure: deterministic for fixed now; v1/v2 HTML differ; v2 has 3 subsections & 3rd case; v1 has none of the 3 module names',
      dd1.html === dd1b.html && dd1.html !== dd2.html && docOk(dd1, SAMPLE_FORM) && dd1.title === `投标书（技术标）· ${SAMPLE_FORM.projectName}`
      && dd2.html.includes('签到小程序') && dd2.html.includes('AI 议程助理') && dd2.html.includes('大屏数据看板')
      && dd2.html.includes('2026 年西湖景区年度会议服务项目')
      && !dd1.html.includes('签到小程序') && !dd1.html.includes('AI 议程助理') && !dd1.html.includes('大屏数据看板'), dd1.summary)
    check('chineseUpperAmount: 1128000 → 壹佰壹拾贰万捌仟元整; 1410000 → 壹佰肆拾壹万元整; 1000100 → 壹佰万零壹佰元整',
      chineseUpperAmount(1128000) === '人民币壹佰壹拾贰万捌仟元整' && chineseUpperAmount(1410000) === '人民币壹佰肆拾壹万元整'
      && chineseUpperAmount(1000100) === '人民币壹佰万零壹佰元整')
    check('no __movo_ui in any F2 HTTP response', responses.every((r) => !containsMovoUi(r.json) && !String(r.text).includes('__movo_ui')))
  } finally {
    await svc.stop()
  }
})

// ---------------------------------------------------------------------------
// F3. pending / waitSeconds long-poll (slow service) + 403 no retry
// ---------------------------------------------------------------------------
await test('F3. mock: slow job → review pending, assemble 400 pending, waitSeconds resolves; gateway 403 no retry', async () => {
  const gw = gatewaySpy()
  const { svc, base } = await startService({ gatewayBaseUrl: 'http://gateway.test', pushEnabled: true, initialDelayMs: 450, stepMs: 30, pushRetryMs: 5, fetchImpl: gw.fetchImpl })
  try {
    const prop = await http(base, 'POST', '/api/bid/propose', { requirement: BRIEF })
    check('propose(requirement only): ok, extracts form, returns ticket, version 1', prop.json.ok === true && /^bid-/.test(prop.json.ticketId || '')
      && prop.json.version === 1 && prop.json.form.projectName === PROJECT, prop.json)
    const tid = prop.json.ticketId
    const earlyRev = await http(base, 'POST', '/api/bid/review', { ticketId: tid, waitSeconds: 0 })
    check('immediately after propose: review pending=true, message 标书编制中，请稍候, progress fields', earlyRev.json.ok === false
      && earlyRev.json.pending === true && earlyRev.json.message === '标书编制中，请稍候'
      && typeof earlyRev.json.percent === 'number' && typeof earlyRev.json.stage === 'string', earlyRev.json)
    const earlyAsm = await http(base, 'POST', '/api/bid/assemble', { ticketId: tid, action: 'confirm' })
    check('assemble before job done → HTTP 400 {ok:false,error} mentions 尚未完成', earlyAsm.status === 400 && earlyAsm.json.ok === false
      && typeof earlyAsm.json.error === 'string' && earlyAsm.json.error.includes('尚未完成') && !containsMovoUi(earlyAsm.json), earlyAsm.json)
    const waited = await http(base, 'POST', '/api/bid/review', { ticketId: tid, waitSeconds: 10 })
    check('review(waitSeconds=10) long-polls until done → ok with 8 items, 73%', waited.json.ok === true && waited.json.items.length === 8
      && waited.json.summary.coverage === 73 && waited.json.version === 1, waited.json.ok)
    check('after done: 8 progress pushes were sent, last is done 100', gw.calls.length === 8 && gw.calls[7].body.status === 'done' && gw.calls[7].body.percent === 100, gw.calls.length)
    const later = await http(base, 'POST', '/api/bid/review', { ticketId: tid })
    check('review without waitSeconds on done job → immediate ok', later.json.ok === true && later.json.items.length === 8)
    const echo = await http(base, 'POST', '/api/bid/review', { ticketId: tid, feedback: '仅回显的说明' })
    check('review feedback input is echo-only: feedbackEcho=仅回显的说明 (ticket feedback empty), no regeneration', echo.json.ok === true
      && echo.json.feedbackEcho === '仅回显的说明' && svc.tickets.get(tid).feedback === '')
  } finally {
    await svc.stop()
  }

  // 403 → no retry, finalize anyway but flag pushIncomplete
  const gw403 = gatewaySpy({ status: 403 })
  const { svc: svc2, base: base2 } = await startService({ gatewayBaseUrl: 'http://gateway.test', pushEnabled: true, initialDelayMs: 20, stepMs: 10, pushRetryMs: 5, pushMaxAttempts: 5, fetchImpl: gw403.fetchImpl })
  try {
    const prop = await http(base2, 'POST', '/api/bid/propose', { form: SAMPLE_FORM })
    const tid = prop.json.ticketId
    check('403 push: proposal returns ok and no push yet', prop.json.ok === true && gw403.calls.length === 0)
    const waited = await http(base2, 'POST', '/api/bid/review', { ticketId: tid, waitSeconds: 5 })
    const ticket = svc2.tickets.get(tid)
    check('403 push: not retried, ticket finalized from local review data, pushIncomplete flagged', waited.json.ok === true && waited.json.items.length === 8
      && gw403.calls.length === 1 && ticket.progressLog.length === 1 && ticket.progressLog[0].httpStatus === 403 && ticket.progressLog[0].attempts === 1
      && ticket.pushIncomplete === true && ticket.done === true, { calls: gw403.calls.length, log: ticket && ticket.progressLog, pushIncomplete: ticket && ticket.pushIncomplete })
    const asm = await http(base2, 'POST', '/api/bid/assemble', { ticketId: tid, action: 'confirm' })
    check('403 path: assemble still works (self-contained html)', asm.json.ok === true && selfContained(asm.json.html) && !containsMovoUi(asm.json))
  } finally {
    await svc2.stop()
  }
})

// ---------------------------------------------------------------------------
console.log('')
console.log(`SELFTEST ${failed === 0 ? 'OK' : 'FAILED'} — ${passed} passed, ${failed} failed (${startedAt})`)
if (failed) console.log('Failed checks:\n  - ' + failures.join('\n  - '))
process.exitCode = failed === 0 ? 0 : 1
