// Offline self-test for the T-0096 travel scenario assets (no network, no Docker).
//   & 'D:\develop\dsh\resources\runtime\primary-runtime\dependencies\node\bin\node.exe' `
//     D:\movo-poc\movo\scripts\travel-demo\selftest.mjs
//
// Covers: plugin tool registration + directive shapes (§5.2), travel_search success and
// failure paths with a mocked fetch, travel_save_roadbook validation limits, and static
// checks on travel-form.html (data-bind fields / bridge protocol) and package metadata.
import fs from 'node:fs'
import path from 'node:path'
import assert from 'node:assert/strict'
import { fileURLToPath, pathToFileURL } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const PKG_DIR = path.join(HERE, 'plugin', 'package')
let passed = 0
function check(name, fn) {
  try {
    fn()
    passed += 1
    console.log('PASS', name)
  } catch (err) {
    console.error('FAIL', name, '\n ', err && err.stack || err)
    process.exitCode = 1
  }
}
async function checkAsync(name, fn) {
  try {
    await fn()
    passed += 1
    console.log('PASS', name)
  } catch (err) {
    console.error('FAIL', name, '\n ', err && err.stack || err)
    process.exitCode = 1
  }
}

// --- package metadata -------------------------------------------------------
check('package.json: name/version/dsh.bundle.patch', () => {
  const pkg = JSON.parse(fs.readFileSync(path.join(PKG_DIR, 'package.json'), 'utf8'))
  assert.equal(pkg.name, 'movo-travel-tools')
  assert.equal(pkg.version, '0.2.0')
  assert.equal(pkg.type, 'module')
  assert.equal(pkg.dsh && pkg.dsh.bundle && pkg.dsh.bundle.patch, './cordis.patch.yml')
  assert.ok(fs.existsSync(path.join(PKG_DIR, 'cordis.patch.yml')))
  const yml = fs.readFileSync(path.join(PKG_DIR, 'cordis.patch.yml'), 'utf8')
  assert.match(yml, /name:\s*movo-travel-tools/)
})

// --- plugin tools with mocked fetch ----------------------------------------
const mod = await import(pathToFileURL(path.join(PKG_DIR, 'index.js')).href)
const tools = new Map()
const disposers = []
mod.apply({
  effect(fn) { const d = fn(); if (typeof d === 'function') disposers.push(d) },
  tools: { register(tool) { tools.set(tool.name, tool); return () => {} } },
})

check('plugin registers exactly the three travel tools', () => {
  assert.deepEqual([...tools.keys()].sort(), ['travel_plan_form', 'travel_save_roadbook', 'travel_search'])
  for (const t of tools.values()) {
    assert.equal(typeof t.execute, 'function')
    assert.equal(typeof t.parameters, 'object')
    assert.equal(typeof t.output.render, 'function')
  }
})

await checkAsync('tool schemas stay inside the DSH JSON-Schema subset (no type arrays; oneOf for unions)', async () => {
  // DSH's tool registry rejects `type: ['string','null']` (type arrays are not supported)
  // and a rejected schema makes the whole plugin row fail activation in the runtime host.
  const ALLOWED = new Set(['type', 'oneOf', 'properties', 'required', 'additionalProperties', 'items', 'enum', 'const', 'description', 'title'])
  const TYPES = new Set(['string', 'number', 'integer', 'boolean', 'null', 'array', 'object'])
  const problems = []
  function walk(node, where) {
    if (!node || typeof node !== 'object') { problems.push(`${where}: not an object`); return }
    for (const key of Object.keys(node)) if (!ALLOWED.has(key)) problems.push(`${where}: unsupported keyword ${key}`)
    if (Array.isArray(node.type)) problems.push(`${where}: type arrays are not supported`)
    if (node.type !== undefined && node.oneOf !== undefined) problems.push(`${where}: cannot declare both type and oneOf`)
    if (node.oneOf !== undefined) {
      if (!Array.isArray(node.oneOf) || node.oneOf.length < 2) problems.push(`${where}: oneOf needs >= 2 branches`)
      else node.oneOf.forEach((branch, i) => walk(branch, `${where}.oneOf[${i}]`))
    }
    if (node.type !== undefined && !TYPES.has(node.type)) problems.push(`${where}: bad type ${JSON.stringify(node.type)}`)
    if (node.properties) for (const [k, v] of Object.entries(node.properties)) walk(v, `${where}.properties.${k}`)
    if (node.items) walk(node.items, `${where}.items`)
  }
  for (const [name, tool] of tools) {
    walk(tool.parameters, `${name}.parameters`)
    walk(tool.output.schema, `${name}.output.schema`)
  }
  assert.deepEqual(problems, [])
})

await checkAsync('travel_plan_form -> open_form v2 directive', async () => {  const r = await tools.get('travel_plan_form').execute({ data: { destination: '云南', days: 5, travelers: 2, budget: '舒适' } })
  assert.equal(r.ok, true)
  assert.equal(r.opened, true)
  const ui = r.__movo_ui
  assert.equal(ui.v, 2)
  assert.equal(ui.type, 'open_form')
  assert.equal(ui.pageId, 'travel-form')
  assert.equal(ui.title, '确认行程需求')
  assert.equal(ui.ttlSeconds, 1800)
  assert.deepEqual(ui.data, { destination: '云南', days: 5, travelers: 2, budget: '舒适' })
  // the rendered text is what the platform scans for __movo_ui
  const rendered = JSON.parse(tools.get('travel_plan_form').output.render({}, r)[0].text)
  assert.deepEqual(rendered.__movo_ui, ui)
  const empty = await tools.get('travel_plan_form').execute({})
  assert.deepEqual(empty.__movo_ui.data, {})
})

await checkAsync('travel_search -> mocked bridge success, maps publishedAt', async () => {
  const realFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (url, opts) => {
    calls.push({ url: String(url), opts })
    return new Response(JSON.stringify({
      ok: true, query: '云南 12月 天气', engine: 'keenable',
      items: [
        { title: '云南冬季天气', url: 'https://example.com/a', snippet: 's1', source: 'src', published_at: '2026-12-01' },
        { title: '穿衣建议', url: 'https://example.com/b', snippet: 's2', source: 'src2', publishedAt: '2026-12-02' },
      ],
      error: null,
    }), { status: 200, headers: { 'content-type': 'application/json' } })
  }
  try {
    const r = await tools.get('travel_search').execute({ query: '云南 12月 天气', maxResults: 3 })
    assert.equal(r.ok, true)
    assert.equal(r.query, '云南 12月 天气')
    assert.ok(!Number.isNaN(Date.parse(r.fetchedAt)))
    assert.equal(r.items.length, 2)
    assert.deepEqual(r.items[0], { title: '云南冬季天气', url: 'https://example.com/a', snippet: 's1', source: 'src', publishedAt: '2026-12-01' })
    assert.equal(r.items[1].publishedAt, '2026-12-02')
    assert.equal(r.error, undefined)
    assert.equal(calls.length, 1)
    assert.equal(calls[0].url, 'http://host.docker.internal:17890/search?q=' + encodeURIComponent('云南 12月 天气') + '&n=3')
    assert.equal(calls[0].opts.signal instanceof AbortSignal, true)
  } finally { globalThis.fetch = realFetch }
})

await checkAsync('travel_search -> network failure returns ok:false, never throws', async () => {
  const realFetch = globalThis.fetch
  globalThis.fetch = async () => { throw new TypeError('fetch failed') }
  try {
    const r = await tools.get('travel_search').execute({ query: '云南 天气' })
    assert.equal(r.ok, false)
    assert.deepEqual(r.items, [])
    assert.match(r.error, /fetch failed/)
  } finally { globalThis.fetch = realFetch }
})

await checkAsync('travel_search -> bridge ok:false / HTTP 500 -> ok:false; empty query rejected locally', async () => {
  const realFetch = globalThis.fetch
  try {
    globalThis.fetch = async () => new Response(JSON.stringify({ ok: false, error: 'modsearch timeout' }), { status: 200 })
    let r = await tools.get('travel_search').execute({ query: 'x' })
    assert.equal(r.ok, false)
    assert.match(r.error, /modsearch timeout/)
    globalThis.fetch = async () => new Response('boom', { status: 500 })
    r = await tools.get('travel_search').execute({ query: 'x' })
    assert.equal(r.ok, false)
    assert.match(r.error, /HTTP 500/)
    let called = false
    globalThis.fetch = async () => { called = true; return new Response('{}') }
    r = await tools.get('travel_search').execute({ query: '   ' })
    assert.equal(r.ok, false)
    assert.equal(called, false)
  } finally { globalThis.fetch = realFetch }
})

await checkAsync('travel_save_roadbook -> artifact v2 directive, html passed through untouched', async () => {
  const html = '<!doctype html>\n<html lang="zh-CN"><head><meta charset="utf-8"><title>云南</title><style>h1{color:#0f766e}</style></head><body><h1>云南 5 天 4 晚路书</h1><section id="day-1"><h2>Day 1</h2><p>抵达昆明</p></section></body></html>'
  const r = await tools.get('travel_save_roadbook').execute({ title: '云南 5 天 4 晚路书', html, summary: '首版：昆大丽 5 天 4 晚' })
  assert.equal(r.ok, true)
  assert.equal(r.title, '云南 5 天 4 晚路书')
  assert.equal(r.chars, html.length)
  assert.equal(r.artifactId, null)
  const ui = r.__movo_ui
  assert.equal(ui.v, 2)
  assert.equal(ui.type, 'artifact')
  assert.equal(ui.kind, 'html')
  assert.equal(ui.title, '云南 5 天 4 晚路书')
  assert.equal(ui.data.html, html)
  assert.equal(ui.data.summary, '首版：昆大丽 5 天 4 晚')
  assert.equal('artifactId' in ui, false)

  const rev = await tools.get('travel_save_roadbook').execute({ title: '云南 5 天 4 晚路书', html, summary: '按 2 条批注修订', artifactId: 'art_0123456789abcdef' })
  assert.equal(rev.ok, true)
  assert.equal(rev.artifactId, 'art_0123456789abcdef')
  assert.equal(rev.__movo_ui.artifactId, 'art_0123456789abcdef')
  assert.equal(rev.__movo_ui.data.html, html)
  const rendered = JSON.parse(tools.get('travel_save_roadbook').output.render({}, rev)[0].text)
  assert.equal(rendered.__movo_ui.artifactId, 'art_0123456789abcdef')
})

await checkAsync('travel_save_roadbook -> rejects empty/oversized html and bad title', async () => {
  const t = tools.get('travel_save_roadbook')
  const html = '<!doctype html><html><body><h1>x</h1></body></html>'
  for (const bad of [
    { title: 'T', html: '' },
    { title: 'T', html: '   \n ' },
    { title: 'T', html: 'x'.repeat(250001) },
    { title: '', html },
    { title: '标'.repeat(201), html },
  ]) {
    const r = await t.execute(bad)
    assert.equal(r.ok, false)
    assert.equal(r.__movo_ui, undefined)
    assert.equal(typeof r.error, 'string')
  }
  const max = await t.execute({ title: 'T', html: 'x'.repeat(250000) })
  assert.equal(max.ok, true)
  assert.equal(max.chars, 250000)
})

// --- travel-form.html static checks ----------------------------------------
const formHtml = fs.readFileSync(path.join(HERE, 'travel-form.html'), 'utf8')

check('travel-form.html: all nine data-bind fields present with expected controls/options', () => {
  for (const key of ['destination', 'startDate', 'days', 'travelers', 'budget', 'interests', 'pace', 'transport', 'notes']) {
    assert.ok(formHtml.includes(`data-bind="${key}"`), `missing data-bind ${key}`)
  }
  assert.equal((formHtml.match(/data-bind="interests"/g) || []).length, 6)
  for (const label of ['经济', '舒适', '品质', '不限', '自然风光', '美食', '人文历史', '亲子', '摄影', '慢生活', '轻松', '适中', '紧凑', '高铁', '飞机', '自驾', '包车', '公共交通']) {
    assert.ok(formHtml.includes(`value="${label}"`), `missing option ${label}`)
  }
  assert.match(formHtml, /id="f-days"[^>]*value="5"/)
  assert.match(formHtml, /id="f-travelers"[^>]*value="2"/)
  assert.match(formHtml, /id="f-startDate"[^>]*type="date"/)
  assert.match(formHtml, /id="f-notes"[^>]*data-bind="notes"/)
})

check('travel-form.html: bridge protocol (init / submit / ready) + validation + no external resources', () => {
  assert.ok(formHtml.includes("type: 'movo:form-submit'"))
  assert.ok(formHtml.includes("pageId: PAGE_ID"))
  assert.ok(formHtml.includes("action: 'confirm_trip'"))
  assert.ok(formHtml.includes("msg.type === 'movo:form-init'"))
  assert.ok(formHtml.includes("type: 'movo:form-ready'"))
  assert.ok(formHtml.includes("var PAGE_ID = 'travel-form'"))
  assert.ok(formHtml.includes('problemOf(values)'))
  assert.ok(formHtml.includes('submit.disabled = Boolean(problem)'))
  assert.ok(formHtml.includes('labels: LABELS'))
  assert.ok(!/<script[^>]+src=/i.test(formHtml), 'no external scripts')
  assert.ok(!/<link[^>]+href=/i.test(formHtml), 'no external stylesheets')
  assert.ok(!/https?:\/\//i.test(formHtml), 'no external URLs')
})

// --- search bridge static check --------------------------------------------
check('search-bridge.py: has /health + /search, modsearch CLI (keenable), no crash on failure', () => {
  const py = fs.readFileSync(path.join(HERE, 'search-bridge.py'), 'utf8')
  assert.ok(py.includes('"/health"'))
  assert.ok(py.includes('"/search"'))
  assert.ok(py.includes('"keenable"'))
  assert.ok(py.includes('MODSEARCH'))
  assert.ok(py.includes('ThreadingHTTPServer(("0.0.0.0", port)'))
  assert.ok(py.includes('"publishedAt"'))
})

for (const d of disposers) d()
console.log(`\n${passed} checks passed` + (process.exitCode ? ' (with failures)' : ''))
