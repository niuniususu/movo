#!/usr/bin/env node
// T-0111b / GitHub #42 — 把多个已发布业务 Agent 合成为一个「多能力包」测试 Agent。
//
// 用法（默认 dry-run，只读 admin API，写本地 manifest/config 文件）：
//   node scripts/conversation-plugin/compose.mjs ^
//     --tokens D:/movo-poc/poc/tokens.json ^
//     --pack bid-desk --pack travel-roadbook ^
//     --agent-key t111-bid-travel --name "双包演示：标书编制 + 路书规划" ^
//     --out D:/movo-poc/poc/t111-evidence/composed-manifest.json ^
//     --config-out D:/movo-poc/poc/t111-evidence/composed-agent-config.json
//
// 真正写入（创建/更新草稿并发布）加 --apply；配置与线上完全一致且已 active 时跳过，幂等。
// 只调用既有 admin API（business-agents），不改平台代码、不写数据库。
import fs from 'node:fs'
import path from 'node:path'
import process from 'node:process'
import { composePackages, packageFromPublished, sameAgentConfig, ComposeError } from './lib.mjs'

function parseArgs(argv) {
  const args = { pack: [] }
  for (let i = 0; i < argv.length; i++) {
    const token = argv[i]
    if (!token.startsWith('--')) continue
    const key = token.slice(2)
    const next = argv[i + 1]
    if (next !== undefined && !next.startsWith('--')) {
      if (key === 'pack') args.pack.push(next)
      else args[key] = next
      i++
    } else {
      args[key] = true
    }
  }
  return args
}

const args = parseArgs(process.argv.slice(2))
const BASE = String(args.base || process.env.MOVO_BASE_URL || 'http://localhost:3000').replace(/\/$/, '')
const AGENT_KEY = String(args['agent-key'] || 't111-bid-travel')
const AGENT_NAME = String(args['name'] || '双包演示：标书编制 + 路书规划')
const AGENT_DESC = String(args.description || '验证「给对话装插件」：同一个对话同时装上标书编制（bid-desk）与路书规划（travel-roadbook）两个能力包。')
const AGENT_ICON = String(args.icon || '🧩')
const APPLY = Boolean(args.apply)
const OUT = args.out ? String(args.out) : ''
const CONFIG_OUT = args['config-out'] ? String(args['config-out']) : ''
const SUMMARY_OUT = args['summary-out'] ? String(args['summary-out']) : ''
const PACK_KEYS = args.pack.length ? args.pack : ['bid-desk', 'travel-roadbook']

function readJson(file) {
  return JSON.parse(fs.readFileSync(file, 'utf8').replace(/^\uFEFF/, ''))
}
function loadToken() {
  if (args['admin-token']) return String(args['admin-token'])
  if (args.tokens) {
    const t = readJson(String(args.tokens))
    const tok = t.adminToken || t.admin?.token || ''
    if (tok) return String(tok)
  }
  throw new Error('no admin token: pass --tokens <tokens.json> or --admin-token <jwt>')
}
const ADMIN_TOKEN = loadToken()

async function api(method, p, body) {
  const headers = { Accept: 'application/json', Authorization: 'Bearer ' + ADMIN_TOKEN }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  const r = await fetch(`${BASE}/admin-api/api${p}`, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) })
  const text = await r.text()
  let json = null
  try { json = JSON.parse(text) } catch { /* non-json error */ }
  return { status: r.status, json, text }
}

function writeJson(file, value) {
  fs.mkdirSync(path.dirname(path.resolve(file)), { recursive: true })
  fs.writeFileSync(file, JSON.stringify(value, null, 2), 'utf8')
}

async function fetchPublishedPackage(agentKey) {
  const list = await api('GET', '/business-agents')
  if (list.status !== 200 || !Array.isArray(list.json)) throw new Error(`GET /business-agents failed: HTTP ${list.status} ${list.text.slice(0, 200)}`)
  const row = list.json.find((a) => a && a.key === agentKey)
  if (!row) throw new Error(`agent ${agentKey} not found`)
  if (row.status !== 'active' || !(Number(row.publishedVersion) >= 1)) throw new Error(`agent ${agentKey} has no active published version (status=${row.status} pv=${row.publishedVersion})`)
  const versions = await api('GET', `/business-agents/${row.id}/versions`)
  if (versions.status !== 200 || !Array.isArray(versions.json)) throw new Error(`GET versions for ${agentKey} failed: HTTP ${versions.status} ${versions.text.slice(0, 200)}`)
  const v = versions.json.find((x) => Number(x.version) === Number(row.publishedVersion))
  if (!v) throw new Error(`published version v${row.publishedVersion} of ${agentKey} not found in versions list`)
  const pkg = packageFromPublished({ agentKey, version: v.version, snapshot: v.snapshot, sourceAgentId: row.id })
  return { row, version: v, pkg }
}

async function main() {
  const summary = { script: 'conversation-plugin/compose.mjs', startedAt: new Date().toISOString(), base: BASE, apply: APPLY, agentKey: AGENT_KEY, packs: [], ok: null }
  const packages = []
  for (const key of PACK_KEYS) {
    const { row, version, pkg } = await fetchPublishedPackage(key)
    packages.push(pkg)
    summary.packs.push({
      key, id: row.id, publishedVersion: row.publishedVersion, publishedAt: row.publishedAt,
      snapshotVersion: version.version, snapshotPublishedAt: version.publishedAt,
      checksum: pkg.checksum, name: pkg.name,
      contributes: { tools: pkg.contents.toolAllowlist.length, pages: pkg.contents.pages.length, flows: pkg.contents.flows.length, uiBindings: pkg.contents.uiBindings.length, plugins: pkg.contents.pluginIds.length },
    })
  }

  const { config, manifest } = composePackages(packages, {
    key: AGENT_KEY, name: AGENT_NAME, description: AGENT_DESC, icon: AGENT_ICON, themeId: '',
  })
  if (OUT) writeJson(OUT, manifest)
  if (CONFIG_OUT) writeJson(CONFIG_OUT, config)
  summary.composed = {
    instructionsChars: config.instructions.length,
    toolAllowlist: config.toolAllowlist,
    pluginIds: config.pluginIds,
    pages: config.pages.map((p) => p.id),
    flows: config.flows.map((f) => f.id),
    uiBindings: config.uiBindings.map((b) => b.tool),
    skillIds: config.skillIds,
    defaultSkillId: config.defaultSkillId,
    knowledgeBaseIds: config.knowledgeBaseIds,
  }
  console.log(`composed ${packages.length} packages -> ${AGENT_KEY}: tools=${config.toolAllowlist.length} pages=${config.pages.map((p) => p.id).join(',')} flows=${config.flows.map((f) => f.id).join(',')} instructions=${config.instructions.length} chars`)

  if (APPLY) {
    const list = await api('GET', '/business-agents')
    const existing = (list.json || []).find((a) => a && a.key === AGENT_KEY) || null
    let agentId = existing?.id || ''
    let action = ''
    if (!existing) {
      const created = await api('POST', '/business-agents', config)
      if (created.status !== 201) throw new Error(`create agent failed: HTTP ${created.status} ${created.text.slice(0, 400)}`)
      agentId = created.json.id
      action = 'created'
    } else if (!sameAgentConfig(existing, config)) {
      const patched = await api('PATCH', `/business-agents/${agentId}`, config)
      if (patched.status !== 200) throw new Error(`patch agent failed: HTTP ${patched.status} ${patched.text.slice(0, 400)}`)
      action = 'updated'
    } else if (existing.status === 'active' && Number(existing.publishedVersion) >= 1) {
      action = 'unchanged'
    } else {
      action = 'publish-existing'
    }
    let published = null
    if (action !== 'unchanged') {
      const pub = await api('POST', `/business-agents/${agentId}/publish`)
      if (pub.status !== 200) throw new Error(`publish agent failed: HTTP ${pub.status} ${pub.text.slice(0, 400)}`)
      published = pub.json
    }
    const readBack = await api('GET', `/business-agents/${agentId}`)
    summary.apply = {
      action, agentId,
      publishedVersion: readBack.json?.publishedVersion ?? existing?.publishedVersion ?? null,
      status: readBack.json?.status ?? existing?.status ?? null,
      publishResponse: published,
      readBackMatchesComposedConfig: sameAgentConfig(readBack.json || {}, config),
    }
    console.log(`apply: ${action} agent=${agentId} pv=${summary.apply.publishedVersion} status=${summary.apply.status} matches=${summary.apply.readBackMatchesComposedConfig}`)
  }
  summary.ok = true
  summary.finishedAt = new Date().toISOString()
  if (SUMMARY_OUT) writeJson(SUMMARY_OUT, summary)
  console.log(JSON.stringify({ ok: true, apply: summary.apply || null, agentKey: AGENT_KEY }))
}

main().catch((err) => {
  const code = err instanceof ComposeError ? err.code : (err?.code || 'ERROR')
  console.error(`FATAL ${code}: ${err?.message || err}`)
  if (err instanceof ComposeError && err.detail) console.error(JSON.stringify(err.detail))
  const summary = { ok: false, error: { code, message: String(err?.message || err), detail: err?.detail ?? null }, finishedAt: new Date().toISOString() }
  if (SUMMARY_OUT) writeJson(SUMMARY_OUT, summary)
  process.exitCode = 1
})
