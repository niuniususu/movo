#!/usr/bin/env node
// T-0105d / GitHub #21 · L2 业务公共能力包（capability packs）CLI
//
// L2 不实现新工具：它把跨业务复用的模板、规则、instructions 片段与默认 L1 工具名
// 放进 manifest（packs/*.json），再由本 CLI 经 admin-api 应用到某个业务 Agent。
//
// 用法（node 24，无第三方依赖）：
//   node apply.mjs validate [pack...]                      校验 packs/ 下全部或指定 manifest
//   node apply.mjs show <pack>                             打印 manifest 全文
//   node apply.mjs apply --pack <id> --agent <key> [--dry-run]   应用并 publish（dry-run 只打印计划）
//   node apply.mjs state [--agent <key>]                   查看本地 dist/state.json 的应用记录
//
// 环境变量：
//   MOVO_BASE_URL     默认 http://localhost:3000
//   MOVO_TOKENS       默认 D:/movo-poc/poc/tokens.json（需含 adminToken）
//   MOVO_PACKS_STATE  默认 scripts/capability-packs/dist/state.json（selftest 可用临时路径）
//
// 幂等：
//   - toolAllowlist 取并集，不动原有项（原有 bid_* / external_search 等保留）。
//   - instructions 末尾追加 instructionsFragment；instructions 已含 marker 就不再追加。
//   - 无变化时不 PATCH、不 publish，只刷新 state 记录。
//   - apply 只 PATCH toolAllowlist 与 instructions 两个字段，不碰 pages / flows / uiBindings / pluginIds。
//
// 并发：admin-api 的 PATCH/publish 没有 If-Match。本 CLI 每次先 GET 最新配置再合并；
// 遇到 409/412 或读回校验失败会重读最新配置并重试一次；仍失败则报错，不降级。
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const PACKS_DIR = path.join(HERE, 'packs')
const DEFAULT_STATE_PATH = path.join(HERE, 'dist', 'state.json')
const BASE = (process.env.MOVO_BASE_URL || 'http://localhost:3000').replace(/\/+$/, '')
const TOKENS_PATH = process.env.MOVO_TOKENS || 'D:/movo-poc/poc/tokens.json'
const AGENTS_API = '/admin-api/api/business-agents'

const TOP_KEYS = new Set([
  'schemaVersion', 'id', 'name', 'version', 'description', 'layer', 'tools',
  'templates', 'rules', 'instructionsFragment', 'marker', 'examples',
])
const TOOL_KEYS = new Set(['name', 'why', 'optional'])
const TEMPLATE_KEYS = new Set(['id', 'title', 'description', 'sections'])
const SECTION_KEYS = new Set(['title', 'items'])
const EXAMPLE_KEYS = new Set(['title', 'prompt', 'templates'])
const PACK_ID_RE = /^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$/
const TOOL_NAME_RE = /^[a-z][a-z0-9_]*$/
const SEMVER_RE = /^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$/
const MARKER_RE = /^<!-- L2-PACK:([a-z0-9-]+)@([^\s]+) -->$/
const PACK_MARKER_SCAN_RE = /<!--\s*L2-PACK:([a-z0-9-]+)@([^\s]+)\s*-->/g

const isObj = (v) => v !== null && typeof v === 'object' && !Array.isArray(v)
const isText = (v) => typeof v === 'string' && v.trim().length > 0
const clone = (v) => JSON.parse(JSON.stringify(v))

export function countOccurrences(haystack, needle) {
  if (!needle) return 0
  return String(haystack || '').split(needle).length - 1
}

export function statePath() {
  return path.resolve(process.env.MOVO_PACKS_STATE || DEFAULT_STATE_PATH)
}

// ---------------------------------------------------------------------------
// manifest 校验
// ---------------------------------------------------------------------------
export function packErrors(pack, { fileName } = {}) {
  const errs = []
  const e = (msg) => errs.push(msg)
  if (!isObj(pack)) return ['manifest 必须是 JSON 对象']

  for (const key of Object.keys(pack)) {
    if (!TOP_KEYS.has(key)) e(`未知顶层字段: ${key}`)
  }
  if (pack.schemaVersion !== 1) e('schemaVersion 必须是 1')
  if (!isText(pack.id) || !PACK_ID_RE.test(pack.id)) e('id 必填，且必须匹配 ^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$')
  if (fileName && isText(pack.id) && fileName !== `${pack.id}.json`) e(`文件名必须是 ${pack.id}.json（当前 ${fileName}）`)
  if (!isText(pack.name)) e('name 必填')
  if (!isText(pack.version) || !SEMVER_RE.test(pack.version)) e('version 必须是 semver（如 0.1.0）')
  if (!isText(pack.description)) e('description 必填')
  if (pack.layer !== 'L2') e('layer 必须是 "L2"')

  const marker = pack.marker
  if (!isText(marker)) e('marker 必填')
  else if (isText(pack.id) && isText(pack.version) && marker !== `<!-- L2-PACK:${pack.id}@${pack.version} -->`) {
    e(`marker 必须是 <!-- L2-PACK:${pack.id}@${pack.version} -->`)
  } else if (!MARKER_RE.test(marker)) e('marker 格式非法')

  const fragment = pack.instructionsFragment
  if (!isText(fragment)) e('instructionsFragment 必填')
  else {
    if (fragment !== fragment.trim()) e('instructionsFragment 首尾不能有空白（admin-api 保存时会 strip）')
    if (isText(marker)) {
      if (!fragment.startsWith(marker)) e('instructionsFragment 必须以 marker 开头')
      const n = countOccurrences(fragment, marker)
      if (n !== 1) e(`instructionsFragment 里 marker 必须恰好出现 1 次（当前 ${n} 次）`)
    }
  }

  const toolNames = new Set()
  if (!Array.isArray(pack.tools) || pack.tools.length === 0) e('tools 必须是非空数组')
  else {
    pack.tools.forEach((tool, i) => {
      const where = `tools[${i}]`
      if (!isObj(tool)) return e(`${where} 必须是对象`)
      for (const key of Object.keys(tool)) if (!TOOL_KEYS.has(key)) e(`${where} 未知字段: ${key}`)
      if (!isText(tool.name) || !TOOL_NAME_RE.test(tool.name)) e(`${where}.name 必须匹配 ^[a-z][a-z0-9_]*$`)
      else if (toolNames.has(tool.name)) e(`tools 名称重复: ${tool.name}`)
      else toolNames.add(tool.name)
      if (!isText(tool.why)) e(`${where}.why 必填（为什么依赖这个 L1 工具）`)
      if (tool.optional !== undefined && typeof tool.optional !== 'boolean') e(`${where}.optional 必须是布尔值`)
    })
  }

  const templateIds = new Set()
  if (!Array.isArray(pack.templates) || pack.templates.length === 0) e('templates 必须是非空数组')
  else {
    pack.templates.forEach((tpl, i) => {
      const where = `templates[${i}]`
      if (!isObj(tpl)) return e(`${where} 必须是对象`)
      for (const key of Object.keys(tpl)) if (!TEMPLATE_KEYS.has(key)) e(`${where} 未知字段: ${key}`)
      if (!isText(tpl.id) || !PACK_ID_RE.test(tpl.id)) e(`${where}.id 必须匹配 ^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$`)
      else if (templateIds.has(tpl.id)) e(`templates id 重复: ${tpl.id}`)
      else templateIds.add(tpl.id)
      if (!isText(tpl.title)) e(`${where}.title 必填`)
      if (!isText(tpl.description)) e(`${where}.description 必填`)
      if (!Array.isArray(tpl.sections) || tpl.sections.length === 0) return e(`${where}.sections 必须是非空数组`)
      const sectionTitles = new Set()
      tpl.sections.forEach((section, j) => {
        const sw = `${where}.sections[${j}]`
        if (!isObj(section)) return e(`${sw} 必须是对象`)
        for (const key of Object.keys(section)) if (!SECTION_KEYS.has(key)) e(`${sw} 未知字段: ${key}`)
        if (!isText(section.title)) e(`${sw}.title 必填`)
        else if (sectionTitles.has(section.title)) e(`${sw}.title 重复: ${section.title}`)
        else sectionTitles.add(section.title)
        if (!Array.isArray(section.items) || section.items.length === 0) e(`${sw}.items 必须是非空字符串数组`)
        else section.items.forEach((item, k) => { if (!isText(item)) e(`${sw}.items[${k}] 必须是非空字符串`) })
      })
    })
  }

  if (!Array.isArray(pack.rules) || pack.rules.length === 0) e('rules 必须是非空字符串数组')
  else pack.rules.forEach((rule, i) => { if (!isText(rule)) e(`rules[${i}] 必须是非空字符串`) })

  if (!Array.isArray(pack.examples) || pack.examples.length === 0) e('examples 必须是非空数组')
  else {
    pack.examples.forEach((ex, i) => {
      const where = `examples[${i}]`
      if (!isObj(ex)) return e(`${where} 必须是对象`)
      for (const key of Object.keys(ex)) if (!EXAMPLE_KEYS.has(key)) e(`${where} 未知字段: ${key}`)
      if (!isText(ex.title)) e(`${where}.title 必填`)
      if (!isText(ex.prompt)) e(`${where}.prompt 必填`)
      if (ex.templates !== undefined) {
        if (!Array.isArray(ex.templates) || ex.templates.length === 0) e(`${where}.templates 必须是非空数组`)
        else ex.templates.forEach((tid) => { if (!templateIds.has(tid)) e(`${where}.templates 引用了未知模板: ${tid}`) })
      }
    })
  }

  return errs
}

function readPackEntries() {
  const files = fs.existsSync(PACKS_DIR)
    ? fs.readdirSync(PACKS_DIR).filter((name) => name.endsWith('.json')).sort()
    : []
  return files.map((name) => {
    const full = path.join(PACKS_DIR, name)
    try {
      const pack = JSON.parse(fs.readFileSync(full, 'utf8'))
      return { name, pack, errors: packErrors(pack, { fileName: name }) }
    } catch (err) {
      return { name, pack: null, errors: [`JSON 解析失败：${err.message}`] }
    }
  })
}

function duplicateIdErrors(entries) {
  const seen = new Map()
  const out = []
  for (const entry of entries) {
    if (!entry.pack || !isText(entry.pack.id)) continue
    if (seen.has(entry.pack.id)) out.push(`pack id 重复：${entry.pack.id}（${seen.get(entry.pack.id)} 与 ${entry.name}）`)
    else seen.set(entry.pack.id, entry.name)
  }
  return out
}

export function loadPacks() {
  const entries = readPackEntries()
  if (entries.length === 0) throw new Error(`未找到 manifest：${PACKS_DIR}`)
  const problems = [
    ...entries.filter((e) => e.errors.length).map((e) => `${e.name} 校验失败：\n - ${e.errors.join('\n - ')}`),
    ...duplicateIdErrors(entries),
  ]
  if (problems.length) throw new Error(problems.join('\n'))
  return entries.map((e) => e.pack)
}

export function getPack(id) {
  const entries = readPackEntries()
  const entry = entries.find((e) => e.name === `${id}.json`) || entries.find((e) => e.pack && e.pack.id === id)
  if (!entry) {
    const avail = entries.map((e) => (e.pack && e.pack.id) || e.name).join(', ')
    throw new Error(`未知 pack：${id}（可用：${avail}）`)
  }
  if (entry.errors.length) throw new Error(`${entry.name} 校验失败：\n - ${entry.errors.join('\n - ')}`)
  return entry.pack
}

// ---------------------------------------------------------------------------
// 纯函数：合并 allowlist / 追加 instructions / 构建 apply 计划
// ---------------------------------------------------------------------------
export function mergeAllowlist(current, pack) {
  const before = [...new Set(
    (Array.isArray(current) ? current : []).map((name) => String(name).trim()).filter(Boolean),
  )]
  const wanted = pack.tools.map((tool) => tool.name)
  const added = wanted.filter((name) => !before.includes(name))
  const alreadyPresent = wanted.filter((name) => before.includes(name))
  return {
    before,
    after: [...before, ...added],
    added,
    alreadyPresent,
    changed: added.length > 0,
    // 空 allowlist 的含义是「不过滤平台工具」；写入名字后会变成非空白名单。
    openedFromEmpty: before.length === 0 && added.length > 0,
  }
}

export function appendInstructionsFragment(current, pack) {
  const before = typeof current === 'string' ? current : ''
  if (before.includes(pack.marker)) {
    return {
      before, after: before, appended: false, markerAlreadyPresent: true,
      beforeChars: before.length, afterChars: before.length, addedChars: 0, changed: false,
    }
  }
  const base = before.replace(/\s+$/, '')
  const after = (base ? `${base}\n\n` : '') + pack.instructionsFragment
  return {
    before, after, appended: true, markerAlreadyPresent: false,
    beforeChars: before.length, afterChars: after.length, addedChars: after.length - before.length, changed: true,
  }
}

export function listPackMarkers(instructions) {
  const found = []
  const text = String(instructions || '')
  for (const match of text.matchAll(PACK_MARKER_SCAN_RE)) found.push({ id: match[1], version: match[2], marker: match[0] })
  return found
}

export function buildApplyPlan(config, pack) {
  const allow = mergeAllowlist(config.toolAllowlist, pack)
  const instr = appendInstructionsFragment(config.instructions, pack)
  const warnings = []
  if (allow.openedFromEmpty) {
    warnings.push('当前 toolAllowlist 为空（表示不限制平台编译工具）。按 manifest 写入工具名后会变成非空白名单，可能收窄平台工具；请确认这是预期（bid-desk 原 allowlist 非空，不受影响）。')
  }
  const others = listPackMarkers(config.instructions).filter((item) => item.id === pack.id && item.marker !== pack.marker)
  for (const other of others) {
    warnings.push(`instructions 里已存在同 id 旧版本 marker ${other.marker}；本 CLI 不会自动移除旧片段（无自动升级），请先撤销旧片段再 apply。`)
  }
  const changedFields = []
  if (allow.changed) changedFields.push('toolAllowlist')
  if (instr.changed) changedFields.push('instructions')
  return {
    changed: changedFields.length > 0,
    changedFields,
    allowlist: allow,
    instructions: instr,
    warnings,
  }
}

// 读回校验：marker/片段/allowlist 保留/状态。preserved 单独返回，作为并发修改提示。
export function verifyAgentAfter(after, before, pack, { expectedPublishedVersion } = {}) {
  const problems = []
  const instructions = String(after.instructions || '')
  if (!instructions.includes(pack.marker)) problems.push('instructions 缺少 marker')
  const markerCount = countOccurrences(instructions, pack.marker)
  if (markerCount !== 1) problems.push(`instructions 中 marker 出现 ${markerCount} 次（应为 1）`)
  if (!instructions.includes(pack.instructionsFragment)) problems.push('instructions 缺少完整 pack 片段')
  const allow = Array.isArray(after.toolAllowlist) ? after.toolAllowlist : []
  const missing = pack.tools.map((t) => t.name).filter((name) => !allow.includes(name))
  if (missing.length) problems.push(`toolAllowlist 缺少 pack 工具：${missing.join(', ')}`)
  const beforeAllow = Array.isArray(before.toolAllowlist) ? before.toolAllowlist : []
  const dropped = beforeAllow.filter((name) => !allow.includes(name))
  if (dropped.length) problems.push(`toolAllowlist 丢失原有项：${dropped.join(', ')}`)
  if (after.status !== 'active') problems.push(`agent status 不是 active（当前 ${after.status}）`)
  if (expectedPublishedVersion !== undefined && Number(after.publishedVersion) < Number(expectedPublishedVersion)) {
    problems.push(`publishedVersion ${after.publishedVersion} 小于本次 publish 结果 ${expectedPublishedVersion}`)
  }
  const preserved = ['pages', 'flows', 'uiBindings', 'pluginIds']
    .every((key) => JSON.stringify(after[key] ?? null) === JSON.stringify(before[key] ?? null))
  return { ok: problems.length === 0, problems, preserved }
}

export function agentSummary(agent, pack) {
  const instructions = String(agent.instructions || '')
  const summary = {
    id: agent.id,
    key: agent.key,
    name: agent.name,
    status: agent.status,
    publishedVersion: agent.publishedVersion,
    pluginIds: agent.pluginIds || [],
    toolAllowlist: agent.toolAllowlist || [],
    instructionsChars: instructions.length,
    pages: (agent.pages || []).map((p) => p.id),
    flows: (agent.flows || []).map((f) => f.id),
    uiBindings: (agent.uiBindings || []).length,
  }
  if (pack) {
    summary.pack = `${pack.id}@${pack.version}`
    summary.markerPresent = instructions.includes(pack.marker)
    summary.markerCount = countOccurrences(instructions, pack.marker)
    summary.fragmentPresent = instructions.includes(pack.instructionsFragment)
    summary.packToolsInAllowlist = pack.tools.map((t) => t.name).filter((name) => (agent.toolAllowlist || []).includes(name))
  }
  return summary
}

// ---------------------------------------------------------------------------
// state.json（本地应用记录，默认 dist/state.json）
// ---------------------------------------------------------------------------
function stateSkeleton() {
  return { schemaVersion: 1, updatedAt: null, applications: [] }
}

export function readState() {
  const p = statePath()
  if (!fs.existsSync(p)) return stateSkeleton()
  let doc
  try { doc = JSON.parse(fs.readFileSync(p, 'utf8')) } catch (err) { throw new Error(`state 文件不是合法 JSON（${p}）：${err.message}`) }
  if (!isObj(doc) || doc.schemaVersion !== 1 || !Array.isArray(doc.applications)) {
    throw new Error(`state 文件格式不支持（${p}）：期望 { schemaVersion:1, applications:[] }`)
  }
  return doc
}

function writeState(doc) {
  const p = statePath()
  fs.mkdirSync(path.dirname(p), { recursive: true })
  fs.writeFileSync(p, JSON.stringify(doc, null, 2) + '\n', 'utf8')
}

export function upsertState(record) {
  const doc = readState()
  const rest = doc.applications.filter((a) => !(a && a.pack === record.pack && a.agent === record.agent))
  rest.push(record)
  rest.sort((a, b) => `${a.agent}\u0000${a.pack}`.localeCompare(`${b.agent}\u0000${b.pack}`))
  doc.applications = rest
  doc.updatedAt = record.appliedAt
  writeState(doc)
  return doc
}

// ---------------------------------------------------------------------------
// admin-api
// ---------------------------------------------------------------------------
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

function detailOf(res) {
  const j = res.json
  if (j && typeof j === 'object') {
    return typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail ?? j)
  }
  return String(res.text || '').slice(0, 1000)
}

async function request(method, apiPath, body, token) {
  const url = BASE + apiPath
  const headers = { Accept: 'application/json' }
  if (token) headers.Authorization = `Bearer ${token}`
  let payload
  if (body !== undefined) {
    headers['Content-Type'] = 'application/json'
    payload = JSON.stringify(body)
  }
  for (let attempt = 1; attempt <= 3; attempt += 1) {
    try {
      const res = await fetch(url, {
        method, headers, body: payload, signal: AbortSignal.timeout(30_000),
      })
      const text = await res.text()
      let json = null
      if (text) { try { json = JSON.parse(text) } catch { json = null } }
      if (method === 'GET' && [502, 503, 504].includes(res.status) && attempt < 3) {
        console.error(`GET ${apiPath} HTTP ${res.status}（gateway 5xx），${attempt}/2 次重试前等待 1s`)
        await sleep(1000)
        continue
      }
      return { status: res.status, json, text }
    } catch (err) {
      if (method === 'GET' && attempt < 3) {
        console.error(`GET ${apiPath} 网络错误（${err.message}），${attempt}/2 次重试前等待 1s`)
        await sleep(1000)
        continue
      }
      throw new Error(`${method} ${url} 失败：${err.message}`)
    }
  }
  throw new Error(`${method} ${url} 失败：重试耗尽`)
}

export function readAdminToken() {
  let tokens
  try {
    tokens = JSON.parse(fs.readFileSync(TOKENS_PATH, 'utf8'))
  } catch (err) {
    throw new Error(`无法读取 tokens 文件 ${TOKENS_PATH}：${err.message}`)
  }
  if (!tokens || !isText(tokens.adminToken)) throw new Error(`tokens 文件缺少 adminToken：${TOKENS_PATH}`)
  return tokens.adminToken
}

function unwrapAgent(json) {
  if (json && isObj(json.data) && (json.data.id || json.data.key)) return json.data
  return json
}

export async function fetchAgentById(token, id) {
  const res = await request('GET', `${AGENTS_API}/${encodeURIComponent(id)}`, undefined, token)
  if (res.status !== 200) throw new Error(`GET agent ${id} 失败：HTTP ${res.status} ${detailOf(res)}`)
  const agent = unwrapAgent(res.json)
  if (!agent || !agent.id) throw new Error(`agent 读回格式异常（id=${id}）`)
  return agent
}

export async function fetchAgentByKey(token, key) {
  const res = await request('GET', AGENTS_API, undefined, token)
  if (res.status !== 200) throw new Error(`GET ${AGENTS_API} 失败：HTTP ${res.status} ${detailOf(res)}`)
  const rows = Array.isArray(res.json) ? res.json : (Array.isArray(res.json?.data) ? res.json.data : [])
  const found = rows.find((a) => a && (a.key === key || a.id === key))
  if (!found) throw new Error(`找不到业务 Agent：${key}`)
  return fetchAgentById(token, found.id)
}

// ---------------------------------------------------------------------------
// 输出
// ---------------------------------------------------------------------------
function packSummary(pack) {
  return `templates=${pack.templates.length} rules=${pack.rules.length} tools=${pack.tools.length}`
}

function printPlan(plan, pack, agent) {
  console.log(`pack: ${pack.id}@${pack.version} — ${pack.name}（L2）`)
  console.log(`agent: ${agent.key}（${agent.id}） publishedVersion=${agent.publishedVersion} status=${agent.status}`)
  if (plan.allowlist.changed) {
    console.log(`toolAllowlist: ${plan.allowlist.before.length} → ${plan.allowlist.after.length} 项；新增 ${plan.allowlist.added.length}：${plan.allowlist.added.join(', ')}`)
    if (plan.allowlist.alreadyPresent.length) console.log(`  已存在（不重复写入）：${plan.allowlist.alreadyPresent.join(', ')}`)
  } else {
    console.log(`toolAllowlist: 无变化（${plan.allowlist.before.length} 项，pack 工具均已存在）`)
  }
  if (plan.instructions.changed) {
    console.log(`instructions: ${plan.instructions.beforeChars} → ${plan.instructions.afterChars} 字符（+${plan.instructions.addedChars}），在末尾追加片段（marker: ${pack.marker}）`)
    console.log(`  片段首行: ${pack.instructionsFragment.split('\n')[0]}`)
  } else {
    console.log(`instructions: 无变化（${plan.instructions.beforeChars} 字符，已含 marker，不重复追加）`)
  }
  for (const warning of plan.warnings) console.log(`WARN: ${warning}`)
  console.log(plan.changed ? `将要变更的字段：${plan.changedFields.join(', ')}（随后 publish）` : '无需变更（幂等 no-op）')
}

function printHelp() {
  console.log([
    'L2 业务公共能力包 CLI（capability-packs）',
    '',
    '用法：',
    '  node apply.mjs validate [pack...]                              校验全部或指定 manifest',
    '  node apply.mjs show <pack>                                     打印 manifest 全文',
    '  node apply.mjs apply --pack <id> --agent <key|id> [--dry-run]  合并配置 → publish → 读回校验',
    '  node apply.mjs state [--agent <key|id>]                        查看 dist/state.json 应用记录',
    '',
    '环境变量：',
    '  MOVO_BASE_URL     默认 http://localhost:3000',
    '  MOVO_TOKENS       默认 D:/movo-poc/poc/tokens.json',
    '  MOVO_PACKS_STATE  默认 scripts/capability-packs/dist/state.json',
  ].join('\n'))
}

function parseOptions(args) {
  const opts = {}
  const positional = []
  for (let i = 0; i < args.length; i += 1) {
    const arg = args[i]
    if (arg === '--dry-run') opts.dryRun = true
    else if (arg === '--help' || arg === '-h') opts.help = true
    else if (arg === '--pack' || arg === '--agent') {
      const value = args[i + 1]
      if (!value || value.startsWith('--')) throw new Error(`${arg} 缺少值`)
      opts[arg.slice(2)] = value
      i += 1
    } else if (arg.startsWith('--pack=')) opts.pack = arg.slice('--pack='.length)
    else if (arg.startsWith('--agent=')) opts.agent = arg.slice('--agent='.length)
    else if (arg.startsWith('--')) throw new Error(`未知参数：${arg}`)
    else positional.push(arg)
  }
  return { opts, positional }
}

// ---------------------------------------------------------------------------
// 命令实现
// ---------------------------------------------------------------------------
async function cmdValidate(positional) {
  const entries = readPackEntries()
  if (entries.length === 0) throw new Error(`未找到 manifest：${PACKS_DIR}`)
  if (positional.length === 0) {
    const problems = entries.filter((e) => e.errors.length)
      .map((e) => `${e.name} 校验失败：\n - ${e.errors.join('\n - ')}`)
    problems.push(...duplicateIdErrors(entries))
    if (problems.length) {
      for (const line of problems) console.error(line)
      throw new Error(`validate 失败：${problems.length} 个问题`)
    }
    for (const entry of entries) console.log(`VALID ${entry.pack.id}@${entry.pack.version} ${entry.pack.name} · ${packSummary(entry.pack)}`)
    console.log(`validate OK：${entries.length} 个 pack`)
    return
  }
  let bad = 0
  for (const ref of positional) {
    const entry = entries.find((e) => e.pack?.id === ref || e.name === ref || e.name === `${ref}.json`)
    if (!entry) {
      const avail = entries.map((e) => e.pack?.id || e.name).join(', ')
      throw new Error(`未知 pack：${ref}（可用：${avail}）`)
    }
    if (entry.errors.length) {
      bad += 1
      console.error(`INVALID ${ref}：\n - ${entry.errors.join('\n - ')}`)
    } else {
      console.log(`VALID ${entry.pack.id}@${entry.pack.version} ${entry.pack.name} · ${packSummary(entry.pack)}`)
    }
  }
  if (bad) throw new Error(`validate 失败：${bad} 个 pack 有问题`)
  console.log(`validate OK：${positional.length} 个 pack`)
}

function cmdShow(positional) {
  if (positional.length !== 1) throw new Error('用法：show <pack>')
  const pack = getPack(positional[0])
  console.log(JSON.stringify(pack, null, 2))
}

function cmdState(opts) {
  const doc = readState()
  let apps = doc.applications
  if (opts.agent) apps = apps.filter((a) => a.agent === opts.agent || a.agentId === opts.agent)
  console.log(JSON.stringify({
    schemaVersion: 1,
    updatedAt: doc.updatedAt || null,
    agent: opts.agent || null,
    applications: apps,
  }, null, 2))
}

async function cmdApply(opts) {
  if (!opts.pack) throw new Error('apply 需要 --pack <id>')
  if (!opts.agent) throw new Error('apply 需要 --agent <key|id>')
  const pack = getPack(opts.pack)
  const token = readAdminToken()
  const original = await fetchAgentByKey(token, opts.agent)
  let current = original
  let plan = buildApplyPlan(current, pack)
  printPlan(plan, pack, current)

  if (opts.dryRun) {
    console.log('DRY-RUN：未执行 PATCH / publish，未写 state.json。')
    return
  }

  let applied = false
  let published = null
  let pendingPublish = false
  let verification = null

  for (let attempt = 1; attempt <= 2; attempt += 1) {
    if (attempt > 1) {
      current = await fetchAgentById(token, original.id)
      plan = buildApplyPlan(current, pack)
      if (plan.changed) console.log(`重试第 ${attempt} 次：重读最新配置后仍有变更（${plan.changedFields.join(', ')}）`)
      else console.log(`重试第 ${attempt} 次：重读最新配置后草稿字段已就位`)
    }

    if (plan.changed) {
      const body = {}
      if (plan.allowlist.changed) body.toolAllowlist = plan.allowlist.after
      if (plan.instructions.changed) body.instructions = plan.instructions.after
      const res = await request('PATCH', `${AGENTS_API}/${encodeURIComponent(original.id)}`, body, token)
      if (res.status === 409 || res.status === 412) {
        if (attempt === 1) {
          console.log(`PATCH 冲突 HTTP ${res.status}，重读最新配置后重试一次`)
          continue
        }
        throw new Error(`PATCH 冲突 HTTP ${res.status}：${detailOf(res)}`)
      }
      if (res.status >= 300) throw new Error(`PATCH 失败 HTTP ${res.status}：${detailOf(res)}`)
      applied = true
      pendingPublish = true
      console.log(`PATCH OK：字段 ${Object.keys(body).join(', ')}（draftRevision=${res.json?.draftRevision ?? '?'}）`)
    }

    if (pendingPublish) {
      const res = await request('POST', `${AGENTS_API}/${encodeURIComponent(original.id)}/publish`, {}, token)
      if (res.status === 409 || res.status === 412) {
        if (attempt === 1) {
          console.log(`publish 冲突 HTTP ${res.status}，重读最新配置后重试一次`)
          continue
        }
        throw new Error(`publish 冲突 HTTP ${res.status}：${detailOf(res)}`)
      }
      if (res.status >= 300) throw new Error(`publish 失败 HTTP ${res.status}：${detailOf(res)}`)
      published = res.json
      pendingPublish = false
      console.log(`publish OK：publishedVersion=${res.json?.publishedVersion}`)
    }

    const after = await fetchAgentById(token, original.id)
    verification = verifyAgentAfter(after, original, pack, { expectedPublishedVersion: published?.publishedVersion })
    if (!verification.preserved) {
      console.log('WARN: 读回发现 pages/flows/uiBindings/pluginIds 与初始读取不同（非本 CLI 所改，未回退）。')
    }
    if (verification.ok) {
      const record = {
        pack: pack.id,
        version: pack.version,
        agent: after.key || original.key,
        agentId: after.id || original.id,
        publishedVersion: after.publishedVersion,
        marker: pack.marker,
        tools: pack.tools.map((t) => t.name),
        instructionsFragmentChars: pack.instructionsFragment.length,
        appliedAt: new Date().toISOString(),
      }
      upsertState(record)
      console.log(`APPLY OK${applied ? '' : '（no-op）'}：agent=${record.agent} pack=${pack.id}@${pack.version} publishedVersion=${after.publishedVersion} toolAllowlist=${(after.toolAllowlist || []).length} 项 instructions=${(after.instructions || '').length} 字符`)
      console.log(`state → ${statePath()}`)
      return
    }
    const tail = attempt === 1 ? '，重读最新配置后重试一次' : ''
    console.error(`读回校验未通过${tail}：${verification.problems.join('；')}`)
  }
  throw new Error(`apply 读回校验失败：${verification ? verification.problems.join('；') : '未知原因'}`)
}

async function main(argv) {
  const command = argv[0]
  if (!command || command === 'help' || command === '--help' || command === '-h') {
    printHelp()
    return 0
  }
  const { opts, positional } = parseOptions(argv.slice(1))
  if (opts.help) { printHelp(); return 0 }
  if (command === 'validate') await cmdValidate(positional)
  else if (command === 'show') cmdShow(positional)
  else if (command === 'apply') await cmdApply(opts)
  else if (command === 'state') cmdState(opts)
  else throw new Error(`未知命令：${command}（可用：validate / show / apply / state）`)
  return 0
}

function isEntrypoint() {
  if (!process.argv[1]) return false
  try {
    const a = fs.realpathSync.native(process.argv[1])
    const b = fs.realpathSync.native(fileURLToPath(import.meta.url))
    return a.toLowerCase() === b.toLowerCase()
  } catch {
    return path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)
  }
}

if (isEntrypoint()) {
  main(process.argv.slice(2))
    .then((code) => { process.exitCode = code || 0 })
    .catch((err) => {
      console.error(`ERROR：${err && err.message ? err.message : err}`)
      process.exitCode = 1
    })
}
