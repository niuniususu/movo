// T-0112b · 把 bid-desk 的 instructions 细则迁进 ordinary Skill《标书编制 SOP》并绑定发布。
//
// 只走现有 admin API（不改平台代码、不重建容器）：
//   1) GET 最新 bid-desk 配置（保留它当前的 skillIds / toolAllowlist / pages / flows / uiBindings…）；
//   2) ensure Skill《标书编制 SOP》（scripts/bid-demo/skill/bid-sop/SKILL.md → 创建/更新 → publish → enabled，幂等）；
//   3) 用瘦身后的 instructions.md 渲染出新的 instructions，并保留末尾已有的 L2 能力包片段
//      （<!-- L2-PACK:… --> 到结尾；例如 doc-suite 的说明），不丢已有内容；
//   4) skillIds = 原列表 ∪ {SOP skillId}；只有 instructions 或 skillIds 变化时才 PATCH + publish（幂等 no-op）；
//   5) 读回校验：instructions 完全一致、skillIds 含 SOP、status=active、publishedVersion 递增；写摘要 JSON。
//
// 用法（默认 dry-run）：
//   node scripts/bid-demo/apply-sop.mjs --tokens D:/movo-poc/poc/tokens.json \
//     --out D:/movo-poc/poc/t112-evidence/sop-apply-summary.json [--apply]
// 环境变量：MOVO_BASE_URL（默认 http://localhost:3000）、MOVO_TOKENS、MOVO_AGENT_KEY（默认 bid-desk）
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { renderInstructions } from './agent-config.mjs'
import { ensureSopSkill, loadSopSource } from './sop-skill.mjs'

const BASE = (process.env.MOVO_BASE_URL || 'http://localhost:3000').replace(/\/+$/, '')
const TOKENS = process.env.MOVO_TOKENS || 'D:/movo-poc/poc/tokens.json'
const AGENT_KEY = process.env.MOVO_AGENT_KEY || 'bid-desk'
const HERE = path.dirname(fileURLToPath(import.meta.url))
const INSTRUCTIONS_FILE = path.join(HERE, 'instructions.md')

function parseArgs(argv) {
  const out = { apply: false }
  for (let i = 0; i < argv.length; i += 1) {
    const a = argv[i]
    if (a === '--apply') out.apply = true
    else if (a === '--tokens') out.tokens = argv[++i]
    else if (a === '--out') out.out = argv[++i]
    else if (a === '--base') out.base = argv[++i]
    else if (a === '--agent') out.agent = argv[++i]
    else if (a === '--help' || a === '-h') { console.log('usage: apply-sop.mjs [--tokens file] [--out file] [--base url] [--agent key] [--apply]'); process.exit(0) }
    else throw new Error('unknown argument: ' + a)
  }
  return out
}

const args = parseArgs(process.argv.slice(2))
const base = (args.base || BASE).replace(/\/+$/, '')
const tokens = JSON.parse(fs.readFileSync(args.tokens || TOKENS, 'utf8').replace(/^\uFEFF/, ''))
if (!tokens.adminToken) throw new Error('tokens file must contain adminToken')

async function call(method, p, body) {
  const headers = { Accept: 'application/json', Authorization: 'Bearer ' + tokens.adminToken }
  let payload
  if (body !== undefined) { headers['Content-Type'] = 'application/json'; payload = JSON.stringify(body) }
  const res = await fetch(base + p, { method, headers, body: payload })
  const text = await res.text()
  let json
  try { json = JSON.parse(text) } catch { json = { _raw: text.slice(0, 2000) } }
  return { status: res.status, json, text }
}

function listOf(j) {
  if (Array.isArray(j)) return j
  if (j && Array.isArray(j.data)) return j.data
  if (j && j.data && Array.isArray(j.data.items)) return j.data.items
  return []
}
function unwrap(j) { return (j && j.data && typeof j.data === 'object' && (j.data.id || j.data.key)) ? j.data : j }

function compiledNamesFrom(agent) {
  const bindings = Array.isArray(agent.uiBindings) ? agent.uiBindings : []
  const byType = new Map(bindings.map((b) => [String((b && b.ui && b.ui.type) || ''), String((b && b.tool) || '')]))
  const names = {
    open_form: byType.get('open_form') || '',
    propose: byType.get('job') || '',
    review: byType.get('custom.bidReview') || '',
    assemble: byType.get('artifact') || '',
  }
  for (const [k, v] of Object.entries(names)) {
    if (!/^askai_http_bid_[a-z_]+_[0-9a-f]{10}$/.test(v)) throw new Error(`cannot derive compiled tool name for ${k} from uiBindings (got "${v}")`)
  }
  return names
}

function l2Tail(instructions) {
  const i = String(instructions || '').indexOf('<!-- L2-PACK:')
  return i >= 0 ? String(instructions).slice(i).trimEnd() : ''
}

async function main() {
  const startedAt = new Date().toISOString()
  const summary = { script: 'apply-sop.mjs', ticket: 'T-0112b', startedAt, base, agentKey: args.agent || AGENT_KEY, apply: args.apply, checks: {}, actions: [] }
  const fail = (msg) => { throw new Error(msg) }

  const list = await call('GET', '/admin-api/api/business-agents')
  if (list.status !== 200) fail(`list agents failed: HTTP ${list.status}`)
  const found = listOf(list.json).find((a) => a && a.key === (args.agent || AGENT_KEY))
  if (!found) fail(`agent not found: ${args.agent || AGENT_KEY}`)
  const before = unwrap((await call('GET', `/admin-api/api/business-agents/${found.id}`)).json)
  summary.agent = { id: before.id, key: before.key, publishedVersionBefore: before.publishedVersion, statusBefore: before.status }
  summary.instructionsBefore = (before.instructions || '').length
  summary.skillIdsBefore = before.skillIds || []

  const compiledNames = compiledNamesFrom(before)
  summary.compiledNames = compiledNames

  // 1) ensure SOP Skill：--apply 时创建/更新/发布/启用；dry-run 只读、不写
  const sop = await ensureSopSkill((m, p, b) => call(m, p, b), compiledNames, {
    dryRun: !args.apply,
    log: (...a) => { console.log(...a); summary.actions.push(a.join(' ')) },
  })
  summary.sopSkill = sop

  // 2) 新的 instructions：瘦身模板渲染 + 保留既有 L2 能力包片段
  const source = loadSopSource()
  const template = fs.readFileSync(INSTRUCTIONS_FILE, 'utf8')
  const rendered = renderInstructions(template, compiledNames).trim()
  const tail = l2Tail(before.instructions)
  const newInstructions = tail ? rendered + '\n\n' + tail : rendered
  const newSkillIds = sop.skillId ? Array.from(new Set([...(before.skillIds || []), sop.skillId])) : [...(before.skillIds || [])]

  summary.instructionsAfter = newInstructions.length
  summary.skillIdsAfter = newSkillIds
  summary.keptL2Tail = tail ? tail.slice(0, 120) + (tail.length > 120 ? '…' : '') : ''
  summary.checks.instructionsShrunk = newInstructions.length < (before.instructions || '').length
  summary.checks.sopInSkillIds = Boolean(sop.skillId) && newSkillIds.includes(sop.skillId)
  summary.checks.sopDescriptionChars = source.description.length
  summary.checks.sopBodyChars = sop.bodyChars

  const changed = newInstructions !== (before.instructions || '') || JSON.stringify(newSkillIds) !== JSON.stringify(before.skillIds || [])
  if (!args.apply) {
    summary.action = changed ? 'would-update' : 'unchanged'
    summary.wouldPatch = changed ? { instructions: true, skillIds: newSkillIds } : null
    if (!sop.skillId) summary.wouldCreateSkill = true
    summary.ok = true
    summary.finishedAt = new Date().toISOString()
    console.log(`DRY-RUN ${summary.action}: instructions ${summary.instructionsBefore} → ${summary.instructionsAfter} chars; skillIds ${JSON.stringify(summary.skillIdsBefore)} → ${JSON.stringify(newSkillIds)}; keptL2Tail=${Boolean(tail)}`)
    return summary
  }

  if (!changed) {
    summary.action = 'unchanged'
    summary.ok = true
    summary.finishedAt = new Date().toISOString()
    console.log('APPLY OK (no-op): instructions and skillIds already up to date; no publish')
    return summary
  }

  const patch = await call('PATCH', `/admin-api/api/business-agents/${before.id}`, { instructions: newInstructions, skillIds: newSkillIds })
  if (patch.status >= 300) fail(`PATCH agent failed: HTTP ${patch.status} ${JSON.stringify(patch.json).slice(0, 800)}`)
  const pub = await call('POST', `/admin-api/api/business-agents/${before.id}/publish`, {})
  if (pub.status >= 300) fail(`publish agent failed: HTTP ${pub.status} ${JSON.stringify(pub.json).slice(0, 800)}`)
  const after = unwrap((await call('GET', `/admin-api/api/business-agents/${before.id}`)).json)

  summary.agent.publishedVersionAfter = after.publishedVersion
  summary.agent.statusAfter = after.status
  summary.checks.instructionsMatch = after.instructions === newInstructions
  summary.checks.skillIdsMatch = JSON.stringify(after.skillIds || []) === JSON.stringify(newSkillIds)
  summary.checks.active = after.status === 'active'
  summary.checks.versionBumped = Number(after.publishedVersion) > Number(before.publishedVersion || 0)
  summary.checks.toolAllowlistPreserved = JSON.stringify(after.toolAllowlist || []) === JSON.stringify(before.toolAllowlist || [])
  summary.checks.flowsPreserved = JSON.stringify(after.flows || []) === JSON.stringify(before.flows || [])
  summary.checks.pagesPreserved = JSON.stringify(after.pages || []) === JSON.stringify(before.pages || [])
  summary.checks.uiBindingsPreserved = JSON.stringify(after.uiBindings || []) === JSON.stringify(before.uiBindings || [])
  summary.checks.pluginIdsPreserved = JSON.stringify(after.pluginIds || []) === JSON.stringify(before.pluginIds || [])
  const failed = Object.entries(summary.checks).filter(([, v]) => v === false).map(([k]) => k)
  if (failed.length) fail('read-back checks failed: ' + failed.join(', '))
  summary.action = 'updated'
  summary.ok = true
  summary.finishedAt = new Date().toISOString()
  console.log(`APPLY OK: bid-desk pv${before.publishedVersion} → pv${after.publishedVersion}; instructions ${summary.instructionsBefore} → ${summary.instructionsAfter} chars; skillIds=${JSON.stringify(newSkillIds)}`)
  return summary
}

let exitCode = 0
let summary = null
try {
  summary = await main()
} catch (err) {
  exitCode = 1
  summary = { script: 'apply-sop.mjs', ticket: 'T-0112b', ok: false, error: String((err && err.stack) || err) }
  console.error('APPLY-SOP ERROR', summary.error)
} finally {
  if (args.out) {
    try {
      fs.mkdirSync(path.dirname(args.out), { recursive: true })
      fs.writeFileSync(args.out, JSON.stringify(summary, null, 2), 'utf8')
      console.log('summary written to', args.out)
    } catch (err) { console.error('failed to write summary:', err); exitCode = exitCode || 1 }
  }
  process.exit(exitCode)
}
