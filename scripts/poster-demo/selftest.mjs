#!/usr/bin/env node
// T-0099 海报业务（scripts/poster-demo）· 离线自检（不联网、不需要 Docker / MOVO 运行栈 / 模型）。
//
// 覆盖：
//   A. 语法：setup.mjs / mock-service.mjs / agent-config.mjs / selftest.mjs / e2e-smoke.mjs
//   B. Agent 配置：pages(kind=form drawer 无 file；kind=component inline) / flows(带 title 的 open_form→job→custom) /
//      uiBindings(open_form/job/custom.posterResult, componentId) / toolAllowlist 编译名 / instructions 占位符与主次分支
//   C. uiBindings 离线求值（§2.2 同语义）：open_form(data=$.formData) / job / custom.posterResult / when=false / 无绑定
//   D. poster-form.html 无头自测（vm + 最小 DOM shim）：预填、模板选择、必填、提交消息
//   E. poster-result.html 无头自测（自定义组件）：component-ready / component-init → 渲染图+chips+下载链接 /
//      再来一张 emit('regenerate') / 我要修改 emit('modify',{instruction}) / 无 MovoComponent 时 postMessage 回退 / 无图占位
//   F. mock 业务服务离线端到端（真实 HTTP + 伪造 MOVO Job 网关）：prepare 抽取、generate 8 次进度推送(404 重试)、
//      status、edit 取结果、edit 修改版（换模板/改标题/改亮点）、再来一张、not_ready、invalid_request、not_found、
//      data URL 解码为 SVG、XSS 转义、所有响应无 __movo_ui
//   G. 模板文档与示例：scripts/business-template 的编排章节 / 组件契约 / AI 生成组件提示 / 示例组件
import fs from 'node:fs'
import path from 'node:path'
import vm from 'node:vm'
import http from 'node:http'
import crypto from 'node:crypto'
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import {
  AGENT_KEY, AGENT_NAME, PAGE_FORM_ID, PAGE_RESULT_ID, FLOW_ID, FLOW_TITLE, STEP_TITLES, JOB_TITLE, RESULT_TITLE, TOOL_NAMES,
  compiledToolName, toolDefinitions, buildPosterAgentConfig, evaluateBindings, renderUiTemplate, containsMovoUi,
} from './agent-config.mjs'
import { createPosterService, extractPosterBrief, parseRevisionInstruction, detectTemplateId, PROGRESS_PLAN, TEMPLATES, TEMPLATE_IDS, RESULT_TITLE as MOCK_RESULT_TITLE, containsMovoUi as mockContainsMovoUi } from './mock-service.mjs'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const REPO = path.resolve(HERE, '..', '..')
const NODE = process.execPath
const results = []
let failures = 0
function check(name, ok, detail) {
  results.push({ name, ok: Boolean(ok) })
  if (!ok) failures += 1
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${ok || detail === undefined ? '' : '  → ' + String(detail).slice(0, 500)}`)
}
function section(title) { console.log('\n== ' + title + ' ==') }
const deepEqual = (a, b) => JSON.stringify(a) === JSON.stringify(b)

// ---------------------------------------------------------------------------
// A. syntax
// ---------------------------------------------------------------------------
section('A. syntax (node --check)')
for (const rel of ['setup.mjs', 'mock-service.mjs', 'agent-config.mjs', 'selftest.mjs', 'e2e-smoke.mjs']) {
  const file = path.join(HERE, rel)
  if (!fs.existsSync(file)) { check(`syntax ${rel}`, false, 'missing file'); continue }
  const r = spawnSync(NODE, ['--check', file], { encoding: 'utf8' })
  check(`syntax ${rel}`, r.status === 0, (r.stderr || '').trim().split('\n').slice(0, 3).join(' | '))
}

// ---------------------------------------------------------------------------
// B. agent config
// ---------------------------------------------------------------------------
section('B. agent config (pages / flows / uiBindings / toolAllowlist / instructions)')
const formHtml = fs.readFileSync(path.join(HERE, 'poster-form.html'), 'utf8')
const resultHtml = fs.readFileSync(path.join(HERE, 'poster-result.html'), 'utf8')
const instructionsTemplate = fs.readFileSync(path.join(HERE, 'instructions.md'), 'utf8')
const fakeIds = { prepare: '11b2c3d4e5f60718293a4b5c6d7e8f90', generate: '22b2c3d4e5f60718293a4b5c6d7e8f90', edit: '33b2c3d4e5f60718293a4b5c6d7e8f90' }
const compiledNames = {}
for (const key of Object.keys(TOOL_NAMES)) compiledNames[key] = compiledToolName(fakeIds[key], TOOL_NAMES[key])
const cfg = buildPosterAgentConfig({ compiledNames, formHtml, resultHtml, instructionsTemplate })
const cfgJson = JSON.stringify(cfg)

check('compiled tool names look like askai_http_<name>_<10 hex>', Object.values(compiledNames).every((n) => /^askai_http_poster_[a-z_]+_[0-9a-f]{10}$/.test(n)), Object.values(compiledNames).join(', '))
check('compiledToolName digest matches independent sha256', compiledNames.generate.endsWith(crypto.createHash('sha256').update(`http:${fakeIds.generate}:${TOOL_NAMES.generate}`).digest('hex').slice(0, 10)))
check('agent key = poster-agent (does not touch poster-demo-mock / travel-roadbook)', cfg.key === 'poster-agent' && cfg.key !== 'poster-demo-mock' && cfg.key !== 'travel-roadbook', cfg.key)
check('no DSH plugin (pluginIds empty)', Array.isArray(cfg.pluginIds) && cfg.pluginIds.length === 0)
check('toolAllowlist = 3 compiled names', deepEqual(cfg.toolAllowlist, [compiledNames.prepare, compiledNames.generate, compiledNames.edit]))
check('instructions placeholders resolved', !/\{\{[A-Z_]+\}\}/.test(cfg.instructions) && Object.values(compiledNames).every((n) => cfg.instructions.includes(n)))
check('instructions: main flow hints', /解析摘要/.test(cfg.instructions) && /不要复述整份文档|不要整篇粘贴/.test(cfg.instructions) && /\[交互页提交\]/.test(cfg.instructions) && /waitSeconds/.test(cfg.instructions))
check('instructions: secondary branches (组件操作 regenerate/modify, Q&A, 重生成, 未上传/解析失败/生成失败)', ['[组件操作]', 'regenerate', 'modify', '问答', '重新生成', '没有上传文档', '解析失败', '生成失败'].every((s) => cfg.instructions.includes(s)))
check('config JSON never contains __movo_ui', !cfgJson.includes('__movo_ui'))

const formPage = cfg.pages.find((p) => p.id === PAGE_FORM_ID)
const resultPage = cfg.pages.find((p) => p.id === PAGE_RESULT_ID)
check('poster-form: kind=form, display=drawer, ttl 1800, html embedded', formPage.kind === 'form' && formPage.display === 'drawer' && formPage.ttlSeconds === 1800 && formPage.html === formHtml)
const formFields = formPage.schema.fields
check('poster-form schema: eventName text* + templateId select* + no file field', deepEqual(formFields.map((f) => `${f.name}:${f.type}${f.required ? '*' : ''}`), ['eventName:text*', 'date:text', 'venue:text', 'size:text', 'tone:text', 'templateId:select*']) && !formFields.some((f) => f.type === 'file'))
check('poster-form template options = 3 templates', deepEqual(formFields.find((f) => f.name === 'templateId').options.map((o) => o.value), TEMPLATE_IDS))
check('poster-result: kind=component, display=inline, html embedded, no schema/ttl', resultPage.kind === 'component' && resultPage.display === 'inline' && resultPage.html === resultHtml && resultPage.schema === undefined && resultPage.ttlSeconds === undefined && resultPage.title === RESULT_TITLE)
check('flow: id/title + 3 steps with titles (确认海报信息/生成海报/生成结果)', cfg.flows.length === 1 && cfg.flows[0].id === FLOW_ID && cfg.flows[0].title === FLOW_TITLE && deepEqual(cfg.flows[0].steps, [
  { type: 'open_form', pageId: PAGE_FORM_ID, title: '确认海报信息' },
  { type: 'job', title: '生成海报' },
  { type: 'custom', componentId: PAGE_RESULT_ID, title: '生成结果' },
]) && deepEqual(STEP_TITLES, { open_form: '确认海报信息', job: '生成海报', custom: '生成结果' }))

const bindings = cfg.uiBindings
check('uiBindings: 3 bindings, one per tool, all when=$.ok', bindings.length === 3 && deepEqual(bindings.map((b) => b.tool), Object.values(compiledNames)) && bindings.every((b) => b.when === '$.ok'))
check('binding prepare → open_form poster-form with data=$.formData', deepEqual(bindings[0].ui, { type: 'open_form', pageId: PAGE_FORM_ID, title: '$.title', data: '$.formData' }))
check('binding generate → job ticketId/callbackToken/jobTitle', deepEqual(bindings[1].ui, { type: 'job', jobId: '$.ticketId', pushToken: '$.callbackToken', title: '$.jobTitle' }))
check('binding edit → custom.posterResult componentId=poster-result, data paths', bindings[2].ui.type === 'custom.posterResult' && bindings[2].ui.componentId === PAGE_RESULT_ID && bindings[2].ui.title === '$.title' && bindings[2].ui.data.imageUrl === '$.imageUrl' && bindings[2].ui.data.version === '$.version' && bindings[2].ui.data.ticketId === '$.ticketId' && bindings[2].ui.data.instruction === '$.instruction')
check('uiBindings within limits & no forbidden path segments', bindings.every((b) => JSON.stringify(b.ui).length <= 64000) && !/__proto__|constructor|prototype/.test(JSON.stringify(bindings)))
check('componentId points at a kind=component page', cfg.pages.some((p) => p.id === bindings[2].ui.componentId && p.kind === 'component'))
check('all bindings tools are in toolAllowlist', bindings.every((b) => cfg.toolAllowlist.includes(b.tool)))
const toolDefs = toolDefinitions('http://host.docker.internal:17893')
check('3 tool definitions: http, active, URL to mock 17893', toolDefs.length === 3 && toolDefs.every((d) => d.type === 'http' && d.status === 'active' && d.config.url.startsWith('http://host.docker.internal:17893/api/poster/')) && toolDefs.map((d) => d.name).join(',') === 'poster_prepare,poster_generate,poster_edit')
check('tool schemas: poster_generate requires eventName+templateId; poster_edit requires ticketId', deepEqual(toolDefs[1].config.inputSchema.filter((n) => n.required).map((n) => n.name), ['eventName', 'templateId']) && deepEqual(toolDefs[2].config.inputSchema.filter((n) => n.required).map((n) => n.name), ['ticketId']))
check('tool schemas: highlights/arrays are Array without children (permissive items)', toolDefs.every((d) => d.config.inputSchema.filter((n) => n.type === 'Array').every((n) => !n.children && !('items' in n))))

// ---------------------------------------------------------------------------
// C. uiBindings evaluation
// ---------------------------------------------------------------------------
section('C. uiBindings evaluation (offline replica of §2.2)')
const sampleParsed = { eventName: '星河笔记·秋季新品发布会', date: '2026-10-18 14:00', venue: '上海·西岸艺术中心 B1 厅', size: '1080×1440 px（3:4 竖版）', tone: '科技蓝 × 暖橙点缀', highlights: ['AI 笔记 2.0 首发', '300 位创作者到场', '限时早鸟票'], templateId: 'tpl-aurora', notes: '' }
const sampleFormData = { parsed: sampleParsed, templates: TEMPLATES, notes: '', source: { fileName: '发布会方案.docx', briefChars: 220, used: ['eventName:brief'] } }
const sample = {
  prepare: { ok: true, posterId: 'pstn_abc', title: '确认海报信息', subtitle: '解析已完成', mode: 'prepared', parsed: sampleParsed, templates: TEMPLATES, formData: sampleFormData, missing: [], message: '已整理' },
  generate: { ok: true, ticketId: 'pst-20261226-ABCDEF01', posterId: 'pstn_abc', callbackToken: 'cbt_' + '0123456789abcdef0123456789abcdef', jobTitle: JOB_TITLE, title: '海报生成中', status: 'queued', percent: 0, templateId: 'tpl-aurora', templateName: '星云极光', variant: 1, message: '任务已创建' },
  result: { ok: true, mode: 'result', ticketId: 'pst-20261226-ABCDEF01', posterId: 'pstn_abc', title: RESULT_TITLE, summary: '星河笔记·秋季新品发布会 · 星云极光 · 第 1 版', version: 1, variant: 1, templateId: 'tpl-aurora', templateName: '星云极光', imageUrl: 'data:image/svg+xml;base64,PHN2Zy8+', width: 1080, height: 1440, downloadName: '星河笔记-海报-v1.svg', fileName: '星河笔记-海报-v1.svg', instruction: '', fields: sampleParsed, message: '已取到第 1 版海报' },
  modified: { ok: true, mode: 'modified', ticketId: 'pst-20261226-ABCDEF01', posterId: 'pstn_abc', title: RESULT_TITLE, summary: '星空之夜发布会 · 白纸编辑 · 第 2 版', version: 2, variant: 1, templateId: 'tpl-editorial', templateName: '白纸编辑', imageUrl: 'data:image/svg+xml;base64,UDI=', width: 1080, height: 1440, downloadName: '星空之夜发布会-海报-v2.svg', fileName: '星空之夜发布会-海报-v2.svg', instruction: '把标题改成「星空之夜发布会」，换成白纸编辑模板', fields: { ...sampleParsed, eventName: '星空之夜发布会' }, message: '已生成第 2 版海报' },
  failed: { ok: false, code: 'invalid_request', message: '生成参数不完整：缺少活动名称' },
  notReady: { ok: false, code: 'not_ready', ticketId: 'pst-20261226-ABCDEF01', message: '海报还在生成中' },
  status: { ok: true, ticketId: 'pst-20261226-ABCDEF01', status: 'processing', stage: '渲染中', percent: 52, ready: false },
}
const frozen = JSON.parse(JSON.stringify(sample))
const rForm = evaluateBindings(bindings, compiledNames.prepare, sample.prepare)
const rJob = evaluateBindings(bindings, compiledNames.generate, sample.generate)
const rRes = evaluateBindings(bindings, compiledNames.edit, sample.result)
const rMod = evaluateBindings(bindings, compiledNames.edit, sample.modified)
const rFail = evaluateBindings(bindings, compiledNames.generate, sample.failed)
const rNotReady = evaluateBindings(bindings, compiledNames.edit, sample.notReady)
check('open_form directive (drawer pageId=poster-form, data=formData object)', deepEqual(rForm.directive, { type: 'open_form', pageId: PAGE_FORM_ID, title: '确认海报信息', data: sampleFormData }))
check('open_form data carries parsed info + templates', rForm.directive.data.parsed.eventName === sampleParsed.eventName && rForm.directive.data.templates.length === 3 && rForm.directive.data.source.fileName === '发布会方案.docx')
check('job directive', deepEqual(rJob.directive, { type: 'job', jobId: sample.generate.ticketId, pushToken: sample.generate.callbackToken, title: JOB_TITLE }))
check('custom.posterResult directive (result)', rRes.directive.type === 'custom.posterResult' && rRes.directive.componentId === PAGE_RESULT_ID && rRes.directive.title === RESULT_TITLE && rRes.directive.data.imageUrl === sample.result.imageUrl && rRes.directive.data.version === 1 && rRes.directive.data.ticketId === sample.generate.ticketId && rRes.directive.data.variant === 1 && rRes.directive.data.templateName === '星云极光' && rRes.directive.data.fileName === sample.result.downloadName && rRes.directive.data.eventName === sampleParsed.eventName && rRes.directive.data.highlights.length === 3 && rRes.directive.data.instruction === '' && rRes.directive.data.mode === 'result')
check('custom.posterResult directive (modified v2: version/template/instruction path)', rMod.directive.data.version === 2 && rMod.directive.data.templateId === 'tpl-editorial' && rMod.directive.data.instruction === sample.modified.instruction && rMod.directive.data.imageUrl === sample.modified.imageUrl && rMod.directive.data.mode === 'modified')
check('when=false (generate ok:false) → no directive', rFail.directive === undefined && rFail.skipped === 'when_false')
check('when=false (edit not_ready) → no directive', rNotReady.directive === undefined && rNotReady.skipped === 'when_false')
check('status JSON has no usable binding → no directive (no throw)', evaluateBindings(bindings, compiledNames.edit, sample.status).skipped === 'render_failed' && evaluateBindings(bindings, 'other_tool', sample.status).skipped === 'no_binding')
check('path missing in custom data → skipped (render_failed), no throw', (() => { const r = evaluateBindings(bindings, compiledNames.edit, { ok: true, title: 'x' }); return r.directive === undefined && r.skipped === 'render_failed' })())
check('evaluating bindings does not mutate business JSON', deepEqual(sample, frozen))
check('$$. escaped literal', renderUiTemplate({ x: '$$.literal' }, {}).x === '$.literal')
check('sample business JSON has no __movo_ui', Object.values(sample).every((v) => !containsMovoUi(v)))
check('mock & config containMovoUi agree', mockContainsMovoUi({ a: [{ __movo_ui: 1 }] }) === true && mockContainsMovoUi({ a: [{ b: 1 }] }) === false)

// ---------------------------------------------------------------------------
// minimal DOM shim shared by form + component headless tests
// ---------------------------------------------------------------------------
function createDom(idsInit) {
  const registry = []
  function makeClassList(el) {
    function tokens() { return String(el.attrs.class || '').split(/\s+/).filter(Boolean) }
    function write(list) { el.attrs.class = list.join(' ') }
    return {
      add(c) { const t = tokens(); if (!t.includes(c)) t.push(c); write(t) },
      remove(c) { write(tokens().filter((x) => x !== c)) },
      contains(c) { return tokens().includes(c) },
      toggle(c, force) { const has = tokens().includes(c); const want = force === undefined ? !has : Boolean(force); if (want) this.add(c); else this.remove(c); return want },
    }
  }
  class El {
    constructor(tag) {
      this.tagName = String(tag).toUpperCase(); this.children = []; this.parentNode = null; this.attrs = {}; this._text = ''; this.value = ''; this.checked = false; this.disabled = false; this.type = ''; this.name = ''; this.style = {}; this._listeners = {}; this._innerHTML = ''
      this.classList = makeClassList(this)
    }
    get id() { return this.attrs.id || '' }
    get className() { return this.attrs.class || '' } set className(v) { this.attrs.class = String(v) }
    get textContent() { return this.children.length ? this.children.map((c) => c.textContent).join('') : this._text } set textContent(v) { this.children = []; this._text = String(v == null ? '' : v) }
    get innerHTML() { return this._innerHTML } set innerHTML(v) { this._innerHTML = String(v == null ? '' : v); if (this._innerHTML === '') this.children = [] }
    appendChild(c) { c.parentNode = this; this.children.push(c); return c }
    setAttribute(k, v) { this.attrs[k] = String(v); if (k === 'type') this.type = String(v); if (k === 'name') this.name = String(v) }
    getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null }
    addEventListener(t, fn) { (this._listeners[t] || (this._listeners[t] = [])).push(fn) }
    click() { (this._listeners.click || []).forEach((fn) => fn({ target: this, preventDefault() {} })) }
    focus() {}
    matches(sel) {
      sel = String(sel).trim()
      if (sel.startsWith('#')) return this.id === sel.slice(1)
      let rest = sel
      const checked = rest.endsWith(':checked'); if (checked) rest = rest.slice(0, -':checked'.length)
      const tagMatch = rest.match(/^([a-zA-Z][a-zA-Z0-9-]*)/); const tag = tagMatch ? tagMatch[1].toUpperCase() : ''
      const nameMatch = rest.match(/\[name="([^"]+)"\]/); const name = nameMatch ? nameMatch[1] : ''
      const classes = []; rest.replace(/\.([A-Za-z0-9_-]+)/g, (_, c) => { classes.push(c); return '' })
      if (tag && this.tagName !== tag) return false
      if (name && this.name !== name) return false
      if (classes.length && !classes.every((c) => this.classList.contains(c))) return false
      if (checked && !this.checked) return false
      return true
    }
    descendants() { const out = []; const walk = (n) => { for (const c of n.children) { out.push(c); walk(c) } }; walk(this); return out }
    querySelectorAll(sel) { return this.descendants().filter((n) => n.matches(sel)) }
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null }
  }
  const root = new El('body')
  const ids = {}
  for (const [id, spec] of Object.entries(idsInit)) {
    const el = new El(spec.tag || 'div'); el.attrs.id = id
    if (spec.class) el.attrs.class = spec.class
    if (spec.name) { el.name = spec.name; el.attrs.name = spec.name }
    if (spec.type) { el.type = spec.type; el.attrs.type = spec.type }
    if (spec.attrs) Object.assign(el.attrs, spec.attrs)
    if (spec.disabled) el.disabled = true
    ids[id] = el; root.appendChild(el)
  }
  const docListeners = {}
  const document = {
    getElementById: (id) => ids[id] || null,
    createElement: (tag) => { const el = new El(tag); registry.push(el); return el },
    querySelector: (sel) => root.querySelector(sel),
    querySelectorAll: (sel) => root.querySelectorAll(sel),
    addEventListener: (type, fn) => { (docListeners[type] || (docListeners[type] = [])).push(fn) },
    dispatch: (type, ev) => { (docListeners[type] || []).forEach((fn) => fn(ev || {})) },
  }
  return { document, ids, root, registry }
}

function runPage(scriptSource, dom, extra) {
  const parentMessages = []
  const winListeners = {}
  const sandbox = {
    document: dom.document, console,
    parent: { postMessage: (msg) => parentMessages.push(JSON.parse(JSON.stringify(msg))) },
    addEventListener: (type, fn) => { (winListeners[type] || (winListeners[type] = [])).push(fn) },
    ...(extra || {}),
  }
  sandbox.window = sandbox
  vm.createContext(sandbox)
  vm.runInContext(scriptSource, sandbox, { filename: extra && extra.__filename || 'page.inline.js' })
  const dispatchWindowMessage = (data) => { (winListeners.message || []).forEach((fn) => fn({ data })) }
  return { sandbox, parentMessages, winListeners, dispatchWindowMessage }
}
function inlineScript(htmlText) {
  const m = htmlText.match(/<script>([\s\S]*?)<\/script>/)
  if (!m) throw new Error('inline script not found')
  return m[1]
}
const stripHtmlComments = (text) => text.replace(/<!--[\s\S]*?-->/g, '')

// ---------------------------------------------------------------------------
// D. poster-form.html headless
// ---------------------------------------------------------------------------
section('D. poster-form.html headless (drawer form, no file field)')
const formCode = stripHtmlComments(formHtml)
check('form html: self-contained (no external script/link/img/url imports)', !/<script[^>]+src=/i.test(formCode) && !/<link\b/i.test(formCode) && !/https?:\/\//i.test(formCode) && !/@import/.test(formCode))
check('form html: no localStorage/sessionStorage/fetch/__movo_ui', !/localStorage|sessionStorage|fetch\s*\(/.test(formCode) && !formCode.includes('__movo_ui'))
check('form html: no file input (上传由对话输入框完成)', !/type="file"|type='file'/.test(formCode))
check('form html: posts movo:form-submit/ready and handles movo:form-init', formCode.includes("type: 'movo:form-submit'") && formCode.includes("type: 'movo:form-ready'") && formCode.includes("'movo:form-init'"))
check('form html: all data-bind fields present', ['eventName', 'date', 'venue', 'size', 'tone', 'highlights'].every((k) => formCode.includes(`data-bind="${k}"`)))

const formIds = {
  'f-eventName': { tag: 'input' }, 'f-date': { tag: 'input' }, 'f-venue': { tag: 'input' }, 'f-size': { tag: 'input' }, 'f-tone': { tag: 'input' }, 'f-highlights': { tag: 'textarea' },
  templates: { tag: 'div', attrs: { id: 'templates' } }, hint: { tag: 'span' }, subtitle: { tag: 'p' }, submit: { tag: 'button', disabled: true },
}
let fdom = createDom(formIds)
let fpage = runPage(inlineScript(formHtml), fdom)
const F = () => fpage.sandbox.__posterForm
check('form: posts movo:form-ready {pageId:poster-form}', fpage.parentMessages.some((m) => m.type === 'movo:form-ready' && m.pageId === 'poster-form'))
check('form: fallback templates rendered (3 cards, recommended preselected)', fdom.ids.templates.children.length === 3 && fdom.ids.templates.children.every((c) => c.classList.contains('tpl')) && F().collect().templateId === 'tpl-aurora')
check('form: initial state invalid → 请填写活动名称, submit disabled', F().problemOf(F().collect()) === '请填写活动名称' && fdom.ids.submit.disabled === true)
const PARSED = { eventName: '星河笔记·秋季新品发布会', date: '2026-10-18 14:00', venue: '上海·西岸艺术中心 B1 厅', size: '1080×1440 px（3:4 竖版）', tone: '科技蓝 × 暖橙点缀', highlights: ['AI 笔记 2.0 首发', '300 位创作者到场', '限时早鸟票'], templateId: 'tpl-editorial' }
fpage.dispatchWindowMessage({ type: 'movo:form-init', data: { parsed: PARSED, templates: TEMPLATES, source: { fileName: '发布会方案.docx' } } })
check('form: init prefills all fields + highlights as lines', fdom.ids['f-eventName'].value === PARSED.eventName && fdom.ids['f-date'].value === PARSED.date && fdom.ids['f-venue'].value === PARSED.venue && fdom.ids['f-tone'].value === PARSED.tone && fdom.ids['f-highlights'].value === PARSED.highlights.join('\n'))
check('form: init selects parsed templateId (tpl-editorial)', F().collect().templateId === 'tpl-editorial' && fdom.ids.submit.disabled === false && F().problemOf(F().collect()) === '')
check('form: subtitle mentions the source document name', String(fdom.ids.subtitle.textContent).includes('发布会方案.docx'))
fpage.dispatchWindowMessage({ type: 'movo:form-init', data: { parsed: { eventName: 'A', highlights: [] }, templates: [{ id: 'tpl-festival', name: '暖阳市集', mood: '活泼 · 市集', description: 'x', recommended: true }] } })
check('form: init with own templates re-renders list & picks recommended', fdom.ids.templates.children.length === 1 && F().collect().templateId === 'tpl-festival' && fdom.ids['f-highlights'].value === '')
fdom.ids['f-eventName'].value = ''
F().refresh()
check('form: empty eventName → invalid again + submit disabled', F().problemOf(F().collect()) === '请填写活动名称' && fdom.ids.submit.disabled === true)
fpage.dispatchWindowMessage({ type: 'movo:form-init', data: { parsed: PARSED, templates: TEMPLATES, notes: '补充' } })
F().submit()
const fsubs = fpage.parentMessages.filter((m) => m.type === 'movo:form-submit')
check('form: submit posts exactly one movo:form-submit', fsubs.length === 1, JSON.stringify(fsubs).slice(0, 200))
const fm = fsubs[0] || {}
check('form: submit payload shape (pageId/action/values/labels)', fm.pageId === 'poster-form' && fm.action === 'confirm_poster' && deepEqual(Object.keys(fm.values).sort(), ['date', 'eventName', 'highlights', 'size', 'templateId', 'tone', 'venue']) && Array.isArray(fm.values.highlights) && fm.values.highlights.length === 3 && fm.values.templateId === 'tpl-editorial' && fm.labels.eventName === '活动名称' && fm.labels.templateId === '模板')
check('form: after submit button disabled & second submit is a no-op', fdom.ids.submit.disabled === true && (F().submit(), fpage.parentMessages.filter((m) => m.type === 'movo:form-submit').length === 1))
fpage.dispatchWindowMessage({ type: 'movo:form-init', data: { parsed: PARSED, templates: TEMPLATES } })
check('form: re-init resets submitted state', F().submitted === false && fdom.ids.submit.disabled === false)
F().fill({ parsed: { eventName: '只有名称' } , templates: TEMPLATES })
check('form: fill without templateId falls back to recommended template', F().collect().templateId === 'tpl-aurora' && F().collect().eventName === '只有名称')

// ---------------------------------------------------------------------------
// E. poster-result.html headless (custom component)
// ---------------------------------------------------------------------------
section('E. poster-result.html headless (custom component: init / render / buttons / emit)')
const resultCode = stripHtmlComments(resultHtml)
check('component html: self-contained (no external script/link/img/url imports)', !/<script[^>]+src=/i.test(resultCode) && !/<link\b/i.test(resultCode) && !/https?:\/\//i.test(resultCode) && !/@import|url\s*\(\s*['"]?http/i.test(resultCode))
check('component html: no localStorage/sessionStorage/fetch/__movo_ui', !/localStorage|sessionStorage|fetch\s*\(/.test(resultCode) && !resultCode.includes('__movo_ui'))
check('component html: no event.origin check, no 100vh sizing', !/\.origin\b/.test(resultCode) && !/100vh/.test(resultCode))
check('component html: uses MovoComponent.emit + component-ready + component-init', resultCode.includes('MovoComponent') && resultCode.includes('.emit(') && resultCode.includes("'movo:component-ready'") && resultCode.includes("'movo:component-init'") && resultCode.includes("'movo:component-action'"))
check('component html: buttons 下载 / 再来一张 / 我要修改 + actions regenerate/modify', ['btn-download', 'btn-regenerate', 'btn-modify', 'btn-modify-send'].every((id) => resultCode.includes(`id="${id}"`)) && resultCode.includes("send('regenerate'") && resultCode.includes("send('modify'") && resultCode.includes('下载 SVG') && resultCode.includes('再来一张') && resultCode.includes('我要修改'))
const resultIds = { card: { tag: 'div' }, 'poster-title': { tag: 'h2' }, chips: { tag: 'div' }, 'poster-image': { tag: 'img' }, 'poster-placeholder': { tag: 'div' }, 'poster-summary': { tag: 'p' }, 'poster-hint': { tag: 'p' }, 'btn-download': { tag: 'a', class: 'btn ghost disabled', attrs: { 'aria-disabled': 'true' } }, 'btn-regenerate': { tag: 'button' }, 'btn-modify': { tag: 'button' }, 'modify-panel': { tag: 'div' }, 'modify-input': { tag: 'textarea' }, 'modify-tip': { tag: 'div' }, 'btn-modify-cancel': { tag: 'button' }, 'btn-modify-send': { tag: 'button' } }
function mountResult(withBridge, bridgeEmit) {
  const dom = createDom(resultIds)
  const emitted = []
  const extra = { __filename: 'poster-result.inline.js' }
  if (withBridge) extra.MovoComponent = { emit: bridgeEmit || ((action, data) => emitted.push({ action, data: JSON.parse(JSON.stringify(data)) })) }
  const page = runPage(inlineScript(resultHtml), dom, extra)
  return { dom, page, emitted, R: () => page.sandbox.__posterResult }
}
const IMG1 = 'data:image/svg+xml;base64,' + Buffer.from('<svg xmlns="http://www.w3.org/2000/svg"><text>星河笔记</text></svg>', 'utf8').toString('base64')
const INIT1 = { imageUrl: IMG1, ticketId: 'pst-20261226-ABCDEF01', version: 1, variant: 1, templateId: 'tpl-aurora', templateName: '星云极光', fileName: '星河笔记-海报-v1.svg', summary: '星河笔记·秋季新品发布会 · 星云极光 · 第 1 版', instruction: '', mode: 'result', eventName: '星河笔记·秋季新品发布会', highlights: ['AI 笔记 2.0 首发'] }
let r1 = mountResult(true)
check('component: posts movo:component-ready {componentId:poster-result}', r1.page.parentMessages.some((m) => m.type === 'movo:component-ready' && m.componentId === 'poster-result'))
check('component: before init shows placeholder, download disabled', r1.dom.ids['poster-image'].style.display !== 'block' && r1.dom.ids['poster-placeholder'].style.display !== 'none' && r1.dom.ids['btn-download'].classList.contains('disabled') && r1.dom.ids['btn-download'].getAttribute('aria-disabled') === 'true')
r1.page.dispatchWindowMessage({ type: 'movo:component-init', componentId: 'poster-result', data: INIT1 })
check('component: init renders image data URL + title + summary', r1.dom.ids['poster-image'].src === IMG1 && r1.dom.ids['poster-image'].style.display === 'block' && r1.dom.ids['poster-title'].textContent === '星河笔记·秋季新品发布会' && r1.dom.ids['poster-summary'].textContent === INIT1.summary)
check('component: chips show templateName + 第 1 版', String(r1.dom.ids.chips.textContent).includes('星云极光') && String(r1.dom.ids.chips.textContent).includes('第 1 版'))
check('component: download anchor href=data URL + download=fileName, enabled', r1.dom.ids['btn-download'].href === IMG1 && r1.dom.ids['btn-download'].getAttribute('download') === '星河笔记-海报-v1.svg' && !r1.dom.ids['btn-download'].classList.contains('disabled'))
check('component: action buttons enabled + hint text', r1.dom.ids['btn-regenerate'].disabled === false && r1.dom.ids['btn-modify'].disabled === false && r1.dom.ids['poster-hint'].textContent.includes('下载'))
r1.dom.ids['btn-regenerate'].click()
check('component: 再来一张 → MovoComponent.emit("regenerate", {ticketId, templateId, variant:2, version:1})', r1.emitted.length === 1 && r1.emitted[0].action === 'regenerate' && deepEqual(r1.emitted[0].data, { ticketId: INIT1.ticketId, templateId: 'tpl-aurora', variant: 2, version: 1 }), JSON.stringify(r1.emitted))
check('component: after action, buttons disabled + hint says sent', r1.dom.ids['btn-regenerate'].disabled === true && r1.dom.ids['btn-modify'].disabled === true && r1.dom.ids['poster-hint'].textContent.includes('已发送'))
r1.dom.ids['btn-regenerate'].click()
check('component: double click does not emit twice', r1.emitted.length === 1)

let r2m = mountResult(true)
r2m.page.dispatchWindowMessage({ type: 'movo:component-init', data: INIT1 })
r2m.dom.ids['btn-modify'].click()
check('component: 我要修改 opens the modify panel', r2m.dom.ids['modify-panel'].classList.contains('open'))
r2m.dom.ids['btn-modify-send'].click()
check('component: empty instruction is not emitted + tip asks for text', r2m.emitted.length === 0 && r2m.dom.ids['modify-tip'].textContent.includes('请先写一句修改要求'))
r2m.dom.ids['modify-input'].value = '把标题改成「星空之夜发布会」，换成白纸编辑模板'
r2m.dom.ids['btn-modify-send'].click()
check('component: modify → emit("modify", {ticketId, instruction, templateId, version}) without image data', r2m.emitted.length === 1 && r2m.emitted[0].action === 'modify' && r2m.emitted[0].data.ticketId === INIT1.ticketId && r2m.emitted[0].data.instruction === '把标题改成「星空之夜发布会」，换成白纸编辑模板' && r2m.emitted[0].data.templateId === 'tpl-aurora' && r2m.emitted[0].data.version === 1 && JSON.stringify(r2m.emitted[0]).length < 400 && !JSON.stringify(r2m.emitted[0]).includes('data:image'), JSON.stringify(r2m.emitted[0]))
r2m.page.dispatchWindowMessage({ type: 'movo:component-init', data: { ...INIT1, version: 2, templateId: 'tpl-editorial', templateName: '白纸编辑', imageUrl: IMG1.replace('PHN2Zy8+', 'UDI='), summary: 'v2', instruction: '换模板' } })
check('component: v2 re-init re-enables buttons, chips 第 2 版, hint ok', r2m.dom.ids['btn-regenerate'].disabled === false && String(r2m.dom.ids.chips.textContent).includes('第 2 版') && r2m.dom.ids['poster-hint'].className.includes('ok'))

let r3 = mountResult(false)
r3.page.dispatchWindowMessage({ type: 'movo:component-init', data: INIT1 })
r3.dom.ids['btn-regenerate'].click()
const rawActions = r3.page.parentMessages.filter((m) => m.type === 'movo:component-action')
check('component: without MovoComponent, falls back to postMessage movo:component-action {componentId, action, data}', rawActions.length === 1 && rawActions[0].componentId === 'poster-result' && rawActions[0].action === 'regenerate' && rawActions[0].data.variant === 2, JSON.stringify(rawActions))

let r4 = mountResult(true)
r4.page.dispatchWindowMessage({ type: 'movo:component-init', data: { ticketId: 'pst-20261226-ABCDEF01', version: 1, variant: 1, templateId: 'tpl-aurora', templateName: '星云极光', summary: '' } })
check('component: missing image → placeholder visible, download disabled', r4.dom.ids['poster-image'].style.display === 'none' && r4.dom.ids['poster-placeholder'].style.display === 'flex' && r4.dom.ids['btn-download'].classList.contains('disabled'))
r4.page.dispatchWindowMessage({ type: 'movo:component-init', data: { ...INIT1, imageUrl: 'javascript:alert(1)' } })
check('component: non-data image URL is rejected (no javascript: src)', r4.dom.ids['poster-image'].style.display === 'none' && r4.dom.ids['btn-download'].classList.contains('disabled') && r4.dom.ids['poster-image'].src === undefined)

// t12 bridge contract: MovoComponent.emit returns Promise<{ok,error?,message?}> — pending → disabled; host rejection → re-enable + message.
const pendingCalls = []
const r5 = mountResult(true, (action, data) => { pendingCalls.push({ action, data: JSON.parse(JSON.stringify(data)) }); return Promise.resolve({ ok: false, error: 'too_large', message: '组件操作内容过长（超过 8000 字符）' }) })
r5.page.dispatchWindowMessage({ type: 'movo:component-init', data: INIT1 })
r5.dom.ids['btn-regenerate'].click()
check('component: Promise bridge — click emits once and locks buttons while pending (正在发送)', pendingCalls.length === 1 && pendingCalls[0].action === 'regenerate' && r5.dom.ids['btn-regenerate'].disabled === true && r5.dom.ids['poster-hint'].textContent.includes('正在发送'))
await new Promise((resolve) => setTimeout(resolve, 0))
check('component: host rejection re-enables buttons and shows the host message', r5.dom.ids['btn-regenerate'].disabled === false && r5.dom.ids['btn-modify'].disabled === false && r5.dom.ids['poster-hint'].className.includes('bad') && r5.dom.ids['poster-hint'].textContent.includes('组件操作内容过长'))
r5.dom.ids['btn-regenerate'].click()
await new Promise((resolve) => setTimeout(resolve, 0))
check('component: after rejection the user can retry', pendingCalls.length === 2)
const okCalls = []
const r6 = mountResult(true, (action, data) => { okCalls.push(action); return Promise.resolve({ ok: true }) })
r6.page.dispatchWindowMessage({ type: 'movo:component-init', data: INIT1 })
r6.dom.ids['btn-regenerate'].click()
await new Promise((resolve) => setTimeout(resolve, 0))
check('component: Promise bridge success → buttons stay locked + sent hint', okCalls.length === 1 && r6.dom.ids['btn-regenerate'].disabled === true && r6.dom.ids['poster-hint'].textContent.includes('已发送'))

// ---------------------------------------------------------------------------
// F. mock business service offline E2E (real HTTP + fake MOVO job gateway)
// ---------------------------------------------------------------------------
section('F. mock poster service offline E2E (real HTTP + fake MOVO job gateway)')
const gatewayLog = []
let failFirstJobPushOnce = true
const gateway = http.createServer(async (req, res) => {
  const chunks = []
  for await (const c of req) chunks.push(c)
  let body = {}
  try { body = JSON.parse(Buffer.concat(chunks).toString('utf8')) } catch { /* ignore */ }
  const m = String(req.url || '').match(/^\/askai-api\/api\/jobs\/([^/]+)\/progress$/)
  if (req.method !== 'POST' || !m) { gatewayLog.push({ url: req.url, method: req.method, status: 404, token: req.headers['x-movo-job-token'], body }); res.writeHead(404, { 'content-type': 'application/json' }); res.end('{"detail":{"code":"not_found"}}'); return }
  const jobId = decodeURIComponent(m[1])
  if (failFirstJobPushOnce) {
    failFirstJobPushOnce = false
    gatewayLog.push({ url: req.url, method: req.method, status: 404, token: req.headers['x-movo-job-token'], body, jobId })
    res.writeHead(404, { 'content-type': 'application/json' }); res.end('{"detail":{"code":"job_not_found","message":"job not found"}}'); return
  }
  gatewayLog.push({ url: req.url, method: req.method, status: 200, token: req.headers['x-movo-job-token'], body, jobId })
  res.writeHead(200, { 'content-type': 'application/json' }); res.end(JSON.stringify({ ok: true, jobId, seq: gatewayLog.length }))
})
await new Promise((resolve) => gateway.listen(0, '127.0.0.1', resolve))
const gatewayUrl = `http://127.0.0.1:${gateway.address().port}`
const service = createPosterService({ port: 0, host: '127.0.0.1', gatewayBaseUrl: gatewayUrl, pushEnabled: true, initialDelayMs: 40, stepMs: 12, pushMaxAttempts: 5, pushRetryMs: 8, quiet: true })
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
const waitUntil = async (fn, timeoutMs = 8000) => { const start = Date.now(); while (Date.now() - start < timeoutMs) { if (await fn()) return true; await new Promise((r) => setTimeout(r, 25)) } return false }

const BRIEF = ['活动名称：星河笔记·秋季新品发布会', '活动时间：2026-10-18 14:00', '活动地点：上海·西岸艺术中心 B1 厅', '海报尺寸：1080×1440 px（3:4 竖版）', '风格基调：科技蓝 × 暖橙点缀', '活动亮点：', '- AI 笔记 2.0 首发', '- 300 位创作者到场', '- 限时早鸟票'].join('\n')
const ex = extractPosterBrief({ brief: BRIEF, fileName: '发布会方案.docx' })
check('extract: eventName/date/venue/size/tone/highlights from brief text', ex.parsed.eventName === '星河笔记·秋季新品发布会' && ex.parsed.date === '2026-10-18 14:00' && ex.parsed.venue === '上海·西岸艺术中心 B1 厅' && ex.parsed.size === '1080×1440 px（3:4 竖版）' && ex.parsed.tone === '科技蓝 × 暖橙点缀' && deepEqual(ex.parsed.highlights, ['AI 笔记 2.0 首发', '300 位创作者到场', '限时早鸟票']) && ex.parsed.templateId === 'tpl-aurora' && ex.missing.length === 0, JSON.stringify(ex.parsed))
const ex2 = extractPosterBrief({ eventName: '显式活动名', brief: '活动名称：别的名字\n活动时间：2027年1月1日 10:00\n地点：北京国家会议中心', highlights: ['显式亮点'], templateId: 'tpl-festival' })
check('extract: explicit fields win over brief; templateId explicit; missing date/venue reported when absent', ex2.parsed.eventName === '显式活动名' && ex2.parsed.templateId === 'tpl-festival' && deepEqual(ex2.parsed.highlights, ['显式亮点']) && ex2.parsed.date.includes('2027') && ex2.parsed.venue === '北京国家会议中心')
const ex3 = extractPosterBrief({ brief: '我们下个月要办一场音乐节，欢迎大家来玩。' })
check('extract: sparse brief still returns safe defaults + missing list', ex3.parsed.eventName.length > 0 && Array.isArray(ex3.parsed.highlights) && ex3.parsed.size === '1080×1440 px（3:4 竖版）' && ex3.missing.length >= 1, JSON.stringify(ex3.parsed))
check('extract/parseRevisionInstruction: title/date/venue/template keyword detection', detectTemplateId('换成白纸编辑模板') === 'tpl-editorial' && detectTemplateId('暖阳一点') === 'tpl-festival' && parseRevisionInstruction('把标题改成「星空之夜发布会」，时间改成 10 月 20 日 19:00').eventName === '星空之夜发布会' && parseRevisionInstruction('标题改为 新名字').date === undefined && detectTemplateId('换成白纸编辑模板') === 'tpl-editorial')

const health = await req('GET', '/health')
check('mock: GET /health', health.status === 200 && health.json.ok === true && health.json.service === 'poster-demo-mock' && deepEqual(health.json.templates, TEMPLATE_IDS) && !containsMovoUi(health.json))
const prep = await req('POST', '/api/poster/prepare', { brief: BRIEF, fileName: '发布会方案.docx' })
const pj = prep.json
check('mock: POST /api/poster/prepare → parsed + formData(parsed,templates) + no __movo_ui', prep.status === 200 && pj.ok === true && pj.title === '确认海报信息' && pj.formData.parsed.eventName === '星河笔记·秋季新品发布会' && pj.formData.templates.length === 3 && pj.formData.source.fileName === '发布会方案.docx' && !containsMovoUi(pj))
check('mock: prepare maps to open_form via uiBindings (drawer page, data=formData)', deepEqual(evaluateBindings(bindings, compiledNames.prepare, pj).directive, { type: 'open_form', pageId: PAGE_FORM_ID, title: '确认海报信息', data: pj.formData }))
const badGen = await req('POST', '/api/poster/generate', { eventName: '', templateId: 'nope' })
check('mock: invalid generate → 200 {ok:false, code:invalid_request, fields}', badGen.status === 200 && badGen.json.ok === false && badGen.json.code === 'invalid_request' && Array.isArray(badGen.json.fields) && badGen.json.fields.length === 2)
check('mock: invalid generate skips job directive (when=false)', evaluateBindings(bindings, compiledNames.generate, badGen.json).directive === undefined)

const genBody = { eventName: pj.formData.parsed.eventName, templateId: 'tpl-aurora', date: pj.formData.parsed.date, venue: pj.formData.parsed.venue, size: pj.formData.parsed.size, tone: pj.formData.parsed.tone, highlights: pj.formData.parsed.highlights, variant: 1 }
const gen = await req('POST', '/api/poster/generate', genBody)
const gj = gen.json
check('mock: generate → {ok, ticketId pst-…, callbackToken cbt_…, jobTitle, percent 0}', gen.status === 200 && gj.ok === true && /^pst-\d{8}-[A-F0-9]{8}$/.test(gj.ticketId || '') && /^cbt_[a-f0-9]{32}$/.test(gj.callbackToken || '') && gj.jobTitle === JOB_TITLE && gj.templateId === 'tpl-aurora' && gj.variant === 1 && gj.percent === 0 && !containsMovoUi(gj), JSON.stringify(gj).slice(0, 240))
check('mock: generate maps to job via uiBindings', deepEqual(evaluateBindings(bindings, compiledNames.generate, gj).directive, { type: 'job', jobId: gj.ticketId, pushToken: gj.callbackToken, title: JOB_TITLE }))
const ticketId = gj.ticketId

const pushed = await waitUntil(() => gatewayLog.filter((e) => e.jobId === ticketId && e.status === 200).length >= PROGRESS_PLAN.length)
check('mock: 8 progress pushes reached MOVO job endpoint (after a 404 retry)', pushed, JSON.stringify(gatewayLog.filter((e) => e.jobId === ticketId).map((e) => `${e.status}:${e.body.percent}`)))
const failedOnce = gatewayLog.find((e) => e.jobId === ticketId && e.status === 404)
check('mock: first push retried after 404 job_not_found', Boolean(failedOnce) && failedOnce.body.percent === PROGRESS_PLAN[0].percent)
const okPushes = gatewayLog.filter((e) => e.jobId === ticketId && e.status === 200)
check('mock: 6–10 pushes, percent strictly increasing ending at 100', okPushes.length >= 6 && okPushes.length <= 10 && deepEqual(okPushes.map((e) => e.body.percent), PROGRESS_PLAN.map((s) => s.percent)) && okPushes.at(-1).body.percent === 100)
check('mock: push status running…→done + stages (排队/排版/渲染/质检/已完成)', okPushes.slice(0, -1).every((e) => e.body.status === 'running') && okPushes.at(-1).body.status === 'done' && okPushes.map((e) => e.body.stage).join('|') === PROGRESS_PLAN.map((s) => s.stage).join('|') && okPushes.some((e) => e.body.stage.includes('排版')))
check('mock: final push carries poster image data URL + downloadName/version in detail', /^data:image\/svg\+xml;base64,[A-Za-z0-9+/=]+$/.test(okPushes.at(-1).body.imageUrl || '') && okPushes.at(-1).body.imageUrl.length > 2000 && okPushes.at(-1).body.detail.version === 1 && String(okPushes.at(-1).body.detail.downloadName || '').endsWith('.svg') && okPushes.at(-1).body.title === JOB_TITLE)
check('mock: pushes carry x-movo-job-token = callbackToken, URL = /askai-api/api/jobs/{ticketId}/progress', okPushes.every((e) => e.token === gj.callbackToken) && gatewayLog.every((e) => e.body && typeof e.body === 'object') && okPushes.every((e) => e.url === `/askai-api/api/jobs/${ticketId}/progress`))
const decodeSvg = (dataUrl) => Buffer.from(String(dataUrl).split(',')[1] || '', 'base64').toString('utf8')
const finalSvg = decodeSvg(okPushes.at(-1).body.imageUrl)
check('mock: final image decodes to a self-contained SVG with event name/venue/template', finalSvg.startsWith('<svg ') && finalSvg.includes('</svg>') && finalSvg.includes('星河笔记') && finalSvg.includes('品发布会') && finalSvg.includes('上海·西岸艺术中心 B1 厅') && finalSvg.includes('星云极光') && !/<script/i.test(finalSvg) && !/https?:\/\//i.test(finalSvg.replace('http://www.w3.org/2000/svg', '')))

const status = await req('GET', `/api/poster/status/${ticketId}?waitSeconds=5`)
check('mock: status → ok, ready, done, percent 100, no callbackToken, no __movo_ui', status.status === 200 && status.json.ok === true && status.json.ready === true && status.json.status === 'done' && status.json.percent === 100 && status.json.version === 1 && status.json.variant === 1 && !('callbackToken' in status.json) && !JSON.stringify(status.json).includes(gj.callbackToken) && !containsMovoUi(status.json))

const res1 = await req('POST', '/api/poster/edit', { ticketId, waitSeconds: 5 })
const rj1 = res1.json
check('mock: edit (no instruction) → current result {ok, mode:result, title, summary, imageUrl data URL, version 1, variant 1, templateName, fileName, fields}', res1.status === 200 && rj1.ok === true && rj1.mode === 'result' && rj1.title === RESULT_TITLE && rj1.ticketId === ticketId && rj1.version === 1 && rj1.variant === 1 && rj1.templateId === 'tpl-aurora' && rj1.templateName === '星云极光' && rj1.imageUrl === okPushes.at(-1).body.imageUrl && rj1.fileName === rj1.downloadName && rj1.fileName.endsWith('v1.svg') && typeof rj1.instruction === 'string' && rj1.instruction === '' && rj1.fields.eventName === genBody.eventName && !containsMovoUi(rj1))
const dir1 = evaluateBindings(bindings, compiledNames.edit, rj1).directive
check('mock: result maps to custom.posterResult component directive (componentId=poster-result, data object with image/version/ticketId)', dir1.type === 'custom.posterResult' && dir1.componentId === PAGE_RESULT_ID && dir1.title === RESULT_TITLE && dir1.data.imageUrl === rj1.imageUrl && dir1.data.version === 1 && dir1.data.variant === 1 && dir1.data.ticketId === ticketId && dir1.data.templateId === 'tpl-aurora' && dir1.data.templateName === '星云极光' && dir1.data.fileName === rj1.fileName && dir1.data.summary === rj1.summary && dir1.data.instruction === '' && dir1.data.mode === 'result' && dir1.data.eventName === genBody.eventName && deepEqual(dir1.data.highlights, genBody.highlights))
check('mock: component directive data is valid for the component & under size limit', JSON.stringify(dir1.data).length < 250000 && /^data:image\/svg\+xml;base64,/.test(dir1.data.imageUrl))

const mod = await req('POST', '/api/poster/edit', { ticketId, waitSeconds: 5, instruction: '把标题改成「星空之夜发布会」，换成白纸编辑模板，亮点改为 AI 笔记 2.0 首发、限时早鸟票' })
const rj2 = mod.json
check('mock: edit with instruction → modified v2: title/模板/亮点 updated, image differs', mod.status === 200 && rj2.ok === true && rj2.mode === 'modified' && rj2.version === 2 && rj2.ticketId === ticketId && rj2.templateId === 'tpl-editorial' && rj2.templateName === '白纸编辑' && rj2.fields.eventName === '星空之夜发布会' && deepEqual(rj2.fields.highlights, ['AI 笔记 2.0 首发', '限时早鸟票']) && rj2.imageUrl !== rj1.imageUrl && rj2.instruction.includes('白纸编辑') && rj2.summary.includes('第 2 版') && !containsMovoUi(rj2), JSON.stringify({ version: rj2.version, templateId: rj2.templateId, eventName: rj2.fields && rj2.fields.eventName }))
check('mock: modified v2 SVG contains new title + version stamp v2', decodeSvg(rj2.imageUrl).includes('星空之夜发布会') && decodeSvg(rj2.imageUrl).includes('v2') && decodeSvg(rj2.imageUrl).includes('白纸编辑'))
const dir2 = evaluateBindings(bindings, compiledNames.edit, rj2).directive
check('mock: modified v2 maps to custom.posterResult with version 2 + instruction + new image', dir2.data.version === 2 && dir2.data.templateId === 'tpl-editorial' && dir2.data.instruction === rj2.instruction && dir2.data.imageUrl === rj2.imageUrl && dir2.data.mode === 'modified')
const modByTemplate = await req('POST', '/api/poster/edit', { ticketId, waitSeconds: 5, templateId: 'tpl-festival' })
check('mock: edit with templateId only → v3 with new template without instruction', modByTemplate.json.ok === true && modByTemplate.json.version === 3 && modByTemplate.json.templateId === 'tpl-festival' && modByTemplate.json.imageUrl !== rj2.imageUrl && modByTemplate.json.fields.eventName === '星空之夜发布会')

const gen2 = await req('POST', '/api/poster/generate', { ...genBody, variant: 2 })
check('mock: regenerate (same fields, variant 2) → new ticketId + callbackToken', gen2.json.ok === true && gen2.json.ticketId !== ticketId && gen2.json.variant === 2 && gen2.json.callbackToken !== gj.callbackToken)
const res3 = await req('POST', '/api/poster/edit', { ticketId: gen2.json.ticketId, waitSeconds: 5 })
check('mock: regenerated result differs from v1 image (variant stamp 第 2 张)', res3.json.ok === true && res3.json.variant === 2 && res3.json.version === 1 && res3.json.imageUrl !== rj1.imageUrl && res3.json.imageUrl !== rj2.imageUrl && decodeSvg(res3.json.imageUrl).includes('第 2 张') && !containsMovoUi(res3.json))
const pushed2 = await waitUntil(() => gatewayLog.filter((e) => e.jobId === gen2.json.ticketId && e.status === 200).length >= PROGRESS_PLAN.length)
check('mock: regenerated job also reaches 100% with its own token', pushed2 && gatewayLog.filter((e) => e.jobId === gen2.json.ticketId && e.status === 200).every((e) => e.token === gen2.json.callbackToken))

const XSS_NAME = 'A<script'
const xss = await req('POST', '/api/poster/generate', { ...genBody, eventName: XSS_NAME, highlights: ['<img src=x onerror=alert(1)>', 'A&B"引"'], variant: 3 })
const xssRes = await req('POST', '/api/poster/edit', { ticketId: xss.json.ticketId, waitSeconds: 5 })
const xssSvg = decodeSvg(xssRes.json.imageUrl)
check('mock: SVG escapes user text (no raw <script>/<img> injection)', xss.json.ok === true && xssRes.json.ok === true && !/<script/i.test(xssSvg) && !/<img\b/i.test(xssSvg) && xssSvg.includes('A&lt;script') && xssSvg.includes('&lt;img src=x onerror=alert(1)&gt;') && xssSvg.includes('A&amp;B&quot;引&quot;'))

const nf = await req('POST', '/api/poster/edit', { ticketId: 'pst-20261226-00000000', waitSeconds: 0 })
check('mock: unknown ticket edit → ok:false not_found (no component directive)', nf.status === 200 && nf.json.ok === false && nf.json.code === 'not_found' && evaluateBindings(bindings, compiledNames.edit, nf.json).directive === undefined)
const nfStatus = await req('GET', '/api/poster/status/pst-20261226-00000000?waitSeconds=0')
check('mock: unknown ticket status → ok:false not_found', nfStatus.json.ok === false && nfStatus.json.code === 'not_found')
const badJson = await req('POST', '/api/poster/generate', '{bad')
check('mock: malformed JSON → 400 invalid_json', badJson.status === 400 && badJson.json.ok === false && badJson.json.code === 'invalid_json')

// slow instance: not_ready before done
const slow = createPosterService({ port: 0, host: '127.0.0.1', gatewayBaseUrl: gatewayUrl, pushEnabled: true, initialDelayMs: 700, stepMs: 20, quiet: true })
const slowUrl = (await slow.start()).url
const slowGen = await (await fetch(slowUrl + '/api/poster/generate', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ ...genBody, variant: 5 }) })).json()
const early = await (await fetch(slowUrl + '/api/poster/edit', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ ticketId: slowGen.ticketId, waitSeconds: 0 }) })).json()
check('mock: edit before done (waitSeconds 0) → ok:false not_ready, no component directive', early.ok === false && early.code === 'not_ready' && evaluateBindings(bindings, compiledNames.edit, early).directive === undefined)
const earlyStatus = await (await fetch(`${slowUrl}/api/poster/status/${slowGen.ticketId}?waitSeconds=0`)).json()
check('mock: status during processing → ready:false, percent < 100', earlyStatus.ok === true && earlyStatus.ready === false && earlyStatus.percent < 100 && earlyStatus.status !== 'done')
const slowDone = await (await fetch(slowUrl + '/api/poster/edit', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ ticketId: slowGen.ticketId, waitSeconds: 8 }) })).json()
check('mock: edit long-polls until generation completes', slowDone.ok === true && slowDone.version === 1 && /^data:image\/svg\+xml;base64,/.test(slowDone.imageUrl))
await slow.stop()

const noPush = await req('POST', '/api/poster/generate', genBody, { 'x-mock-no-push': '1' })
const noPushEdit = await req('POST', '/api/poster/edit', { ticketId: noPush.json.ticketId, waitSeconds: 0 })
check('mock: x-mock-no-push completes immediately without pushing', noPush.json.ok === true && noPushEdit.json.ok === true && service.posters.get(noPush.json.ticketId).done === true && gatewayLog.every((e) => e.jobId !== noPush.json.ticketId))
check('mock: every captured JSON response (>= 15) is free of __movo_ui', seenJson.length >= 15 && seenJson.every((j) => !containsMovoUi(j)), `${seenJson.length} responses`)
check('mock: unknown path → 404 not_found', (await req('GET', '/nope')).status === 404 && (await req('GET', '/api/poster/nope')).json.code === 'not_found')

await service.stop()
gateway.close()

// ---------------------------------------------------------------------------
// G. template docs + examples
// ---------------------------------------------------------------------------
section('G. scripts/business-template docs & component examples')
const tpl = path.join(REPO, 'scripts', 'business-template')
const readTpl = (rel) => { const p = path.join(tpl, rel); return fs.existsSync(p) ? fs.readFileSync(p, 'utf8') : '' }
const tplReadme = readTpl('README.md')
for (const needle of ['流程 / 组件 / 工具怎么编排', '内置组件', '附件解析卡', '自定义组件契约', 'MovoComponent.emit', 'movo:component-init', '让 AI 生成组件', 'custom.posterResult', 'componentId', '步骤徽标', 'run: {']) {
  check(`template README covers: ${needle}`, tplReadme.includes(needle))
}
check('template README links the copyable example component + AI prompt template', tplReadme.includes('examples/result-card.component.html') && tplReadme.includes('examples/ai-generate-component-prompt.md'))
const exampleHtml = stripHtmlComments(readTpl(path.join('examples', 'result-card.component.html')))
check('template example component exists & follows contract (MovoComponent.emit, init, ready, self-contained)', exampleHtml.length > 1500 && exampleHtml.includes('MovoComponent') && exampleHtml.includes('.emit(') && exampleHtml.includes("'movo:component-init'") && exampleHtml.includes("'movo:component-ready'") && !/<script[^>]+src=/i.test(exampleHtml) && !/<link\b/i.test(exampleHtml) && !/https?:\/\//i.test(exampleHtml) && !/localStorage|sessionStorage|fetch\s*\(/.test(exampleHtml) && !exampleHtml.includes('__movo_ui') && !/\.origin\b/.test(exampleHtml) && !/\.innerHTML\s*=/.test(exampleHtml))
const promptTpl = readTpl(path.join('examples', 'ai-generate-component-prompt.md'))
check('template AI-generate-component prompt exists & lists contract', promptTpl.length > 800 && promptTpl.includes('MovoComponent.emit') && promptTpl.includes('movo:component-init') && promptTpl.includes('自包含') && promptTpl.includes('data'))
check('template checklist mentions component/componentId/custom', readTpl('CHECKLIST.md').includes('kind') && readTpl('CHECKLIST.md').includes('componentId') && readTpl('CHECKLIST.md').includes('movo:component-init'))
const fixture = path.join(HERE, 'fixtures', '发布会方案.docx')
check('fixture docx exists (zip magic PK, > 10KB)', fs.existsSync(fixture) && fs.statSync(fixture).size > 10000 && fs.readFileSync(fixture).subarray(0, 2).toString() === 'PK', fs.existsSync(fixture) ? fs.statSync(fixture).size : 'missing')
check('poster-demo README exists & documents start/stop/routes/agent', (() => { const p = path.join(HERE, 'README.md'); if (!fs.existsSync(p)) return false; const t = fs.readFileSync(p, 'utf8'); return ['17893', 'mock-service.mjs', 'Ctrl+C', 'poster-agent', 'poster_prepare', 'poster_generate', 'poster_edit', 'poster-result', 'MovoComponent.emit', 'setup.mjs', 'selftest'].every((s) => t.includes(s)) })())
check('uiBindings do not change mock POSTER_RESULT_TITLE mismatch', RESULT_TITLE === MOCK_RESULT_TITLE)

// ---------------------------------------------------------------------------
console.log(`\n${failures === 0 ? 'POSTER SELFTEST OK' : 'POSTER SELFTEST FAILED'} — ${results.length - failures}/${results.length} checks passed`)
process.exit(failures === 0 ? 0 : 1)
