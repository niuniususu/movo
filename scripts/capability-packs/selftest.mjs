// T-0105d / GitHub #21 · capability-packs selftest
//
// 覆盖：
//   A. validate 全部 pack（含 doc-suite / review-kit 的形状）
//   B. apply.mjs 纯函数：allowlist 并集、instructions 幂等追加、marker 去重、
//      计划构建不修改入参、读回校验（marker/片段/保留原 allowlist）
//   C. CLI：validate / show
//   D. 真实对 bid-desk：dry-run 不改配置/不改 state → apply（PATCH + publish + 读回）
//      → 再次 apply 必须 no-op（不再 publish、不重复追加 marker）
//
// 运行（Node 24）：
//   & 'D:\develop\dsh\resources\runtime\primary-runtime\dependencies\node\bin\node.exe' `
//     D:\movo-poc\movo\scripts\capability-packs\selftest.mjs
//
// 环境变量：
//   MOVO_BASE_URL / MOVO_TOKENS / MOVO_PACKS_STATE   与 apply.mjs 相同
//   MOVO_PACKS_SELFTEST_DIR   默认 D:/movo-poc/poc/t105-selftest（日志 packs-selftest.log / .json）
//   MOVO_PACKS_EVIDENCE       默认 D:/movo-poc/poc/t105-evidence/packs（apply.log、readback*.json）
//   MOVO_PACKS_SELFTEST_LIVE=0 或 `--no-live`：跳过真实 bid-desk 段（离线自检）
//
// 注意：默认会真实改动并 publish `bid-desk`（按票据要求）；重复运行必须幂等。
import fs from 'node:fs'
import path from 'node:path'
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import assert from 'node:assert/strict'
import {
  loadPacks, getPack, packErrors, mergeAllowlist, appendInstructionsFragment, buildApplyPlan,
  verifyAgentAfter, agentSummary, statePath, readState, countOccurrences,
  fetchAgentByKey, readAdminToken,
} from './apply.mjs'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const APPLY = path.join(HERE, 'apply.mjs')
const OUT_DIR = process.env.MOVO_PACKS_SELFTEST_DIR || 'D:/movo-poc/poc/t105-selftest'
const EVIDENCE_DIR = process.env.MOVO_PACKS_EVIDENCE || 'D:/movo-poc/poc/t105-evidence/packs'
const LOG_FILE = path.join(OUT_DIR, 'packs-selftest.log')
const RESULT_FILE = path.join(OUT_DIR, 'packs-selftest.json')
const LIVE = !process.argv.includes('--no-live') && process.env.MOVO_PACKS_SELFTEST_LIVE !== '0'
const PACK_ID = 'doc-suite'
const AGENT_KEY = 'bid-desk'

fs.mkdirSync(OUT_DIR, { recursive: true })
fs.mkdirSync(EVIDENCE_DIR, { recursive: true })

const t0 = Date.now()
const startedAt = new Date().toISOString()
const result = {
  script: 'selftest.mjs', ticket: 'T-0105d / GitHub #21', startedAt,
  base: process.env.MOVO_BASE_URL || 'http://localhost:3000',
  live: LIVE, checks: [], passed: 0, failed: 0,
}
const logLines = []
function emit(line) { console.log(line); logLines.push(String(line)) }
function record(name, ok, detail) {
  result.checks.push({ name, pass: Boolean(ok), detail: detail === undefined ? null : detail })
  if (ok) result.passed += 1
  else result.failed += 1
  const text = detail === undefined ? '' : ' ' + JSON.stringify(detail).slice(0, 700)
  emit(`${ok ? 'PASS' : 'FAIL'} ${name}${text}`)
  return Boolean(ok)
}
function check(name, ok, detail) { return record(name, Boolean(ok), detail) }
function test(name, fn) {
  try { fn(); record(name, true) } catch (err) { record(name, false, String((err && err.message) || err)) }
}
function clone(value) { return JSON.parse(JSON.stringify(value)) }
function deepFreeze(value) {
  if (value && typeof value === 'object' && !Object.isFrozen(value)) {
    Object.freeze(value)
    for (const key of Object.keys(value)) deepFreeze(value[key])
  }
  return value
}
function runCli(args) {
  const res = spawnSync(process.execPath, [APPLY, ...args], {
    encoding: 'utf8', timeout: 120_000, maxBuffer: 20 * 1024 * 1024, env: { ...process.env },
  })
  return {
    status: res.status,
    stdout: res.stdout || '',
    stderr: res.stderr || '',
    error: res.error ? String(res.error.message || res.error) : null,
  }
}
function readRaw(p) { return fs.existsSync(p) ? fs.readFileSync(p, 'utf8') : null }
function sameJson(a, b) { return JSON.stringify(a) === JSON.stringify(b) }

function finish() {
  result.finishedAt = new Date().toISOString()
  result.elapsedMs = Date.now() - t0
  const tail = result.failed === 0
    ? `SELFTEST OK — ${result.passed} passed, 0 failed`
    : `SELFTEST FAILED — ${result.passed} passed, ${result.failed} failed`
  logLines.push(tail)
  try { fs.writeFileSync(LOG_FILE, logLines.join('\n') + '\n', 'utf8') } catch (err) { console.error('写日志失败：' + err.message) }
  try { fs.writeFileSync(RESULT_FILE, JSON.stringify(result, null, 2) + '\n', 'utf8') } catch (err) { console.error('写结果失败：' + err.message) }
  try { fs.writeFileSync(path.join(EVIDENCE_DIR, 'selftest.log'), logLines.join('\n') + '\n', 'utf8') } catch (err) { console.error('写证据日志失败：' + err.message) }
  console.log(tail)
  process.exitCode = result.failed === 0 ? 0 : 1
}

function testPacks(packs) {
  const doc = packs.find((p) => p.id === 'doc-suite')
  const review = packs.find((p) => p.id === 'review-kit')
  check('packs.load', packs.length >= 2 && Boolean(doc) && Boolean(review), packs.map((p) => `${p.id}@${p.version}`))
  if (!doc) return null

  check('doc-suite.meta', doc.layer === 'L2' && doc.schemaVersion === 1 && doc.version === '0.1.0' && doc.tools.length === 3,
    { id: doc.id, name: doc.name, version: doc.version, layer: doc.layer, tools: doc.tools.map((t) => t.name) })
  const toolNames = doc.tools.map((t) => t.name).sort()
  check('doc-suite.tools', sameJson(toolNames, ['file_export', 'file_read', 'notify_send'].sort()), toolNames)
  check('doc-suite.marker', doc.instructionsFragment.startsWith(doc.marker)
    && countOccurrences(doc.instructionsFragment, doc.marker) === 1, doc.marker)

  const tplIds = doc.templates.map((t) => t.id)
  check('doc-suite.templates', sameJson(tplIds, ['bid-proposal', 'group-confirmation', 'meeting-notice']), tplIds)
  const bid = doc.templates.find((t) => t.id === 'bid-proposal')
  const titles = bid ? bid.sections.map((s) => s.title) : []
  const required = ['封面', '投标函', '目录', '评分项响应索引表', '资格证明清单', '报价表', '落款声明']
  check('doc-suite.bid-proposal.required-sections', required.every((t) => titles.includes(t)), titles)
  const chapters = titles.filter((t) => /^第[一二三四五六七八]章 /.test(t))
  check('doc-suite.bid-proposal.eight-chapters', chapters.length === 8, chapters)
  check('doc-suite.bid-proposal.section-count', titles.length === 15, titles.length)

  const confirm = doc.templates.find((t) => t.id === 'group-confirmation')
  const notice = doc.templates.find((t) => t.id === 'meeting-notice')
  check('doc-suite.group-confirmation.nonempty', Boolean(confirm) && confirm.sections.length >= 6, confirm && confirm.sections.length)
  check('doc-suite.meeting-notice.nonempty', Boolean(notice) && notice.sections.length >= 6, notice && notice.sections.length)
  check('doc-suite.rules', Array.isArray(doc.rules) && doc.rules.length >= 6, doc.rules.length)
  check('doc-suite.examples', Array.isArray(doc.examples) && doc.examples.length >= 3, doc.examples.length)

  check('review-kit.shape', Boolean(review) && review.layer === 'L2' && review.templates.length >= 2 && review.rules.length >= 4,
    review ? { templates: review.templates.map((t) => t.id), rules: review.rules.length, tools: review.tools.map((t) => t.name) } : null)

  const broken = clone(doc)
  broken.marker = '<!-- WRONG -->'
  const errs = packErrors(broken, { fileName: 'doc-suite.json' })
  check('validate.rejects-bad-marker', errs.some((m) => m.includes('marker')), errs.slice(0, 2))
  const broken2 = clone(doc)
  broken2.templates[1].id = broken2.templates[0].id
  check('validate.rejects-duplicate-template-id', packErrors(broken2).some((m) => m.includes('templates id 重复')))
  return doc
}

function testPure(doc) {
  const baseAllow = ['askai_http_bid_open_form_712b66b469', 'external_search']
  const baseAllowSnap = clone(baseAllow)
  const allow1 = mergeAllowlist(baseAllow, doc)
  check('allowlist.union', sameJson(allow1.after, [...baseAllow, 'file_export', 'file_read', 'notify_send'])
    && sameJson(allow1.added, ['file_export', 'file_read', 'notify_send']) && allow1.changed === true, allow1)
  check('allowlist.preserves-input', sameJson(baseAllow, baseAllowSnap))
  const allow2 = mergeAllowlist(allow1.after, doc)
  check('allowlist.idempotent', allow2.changed === false && allow2.added.length === 0 && sameJson(allow2.after, allow1.after), allow2.added)
  const emptyAllow = mergeAllowlist([], doc)
  check('allowlist.empty-warns-opened-from-empty', emptyAllow.openedFromEmpty === true && emptyAllow.after.length === 3)

  const baseInstr = '原业务 instructions。\n'
  const ins1 = appendInstructionsFragment(baseInstr, doc)
  check('instructions.append', ins1.appended === true && ins1.after.endsWith(doc.instructionsFragment)
    && ins1.afterChars - ins1.beforeChars === ins1.addedChars
    && ins1.addedChars === (ins1.after.length - ins1.before.length)
    && countOccurrences(ins1.after, doc.marker) === 1, { before: ins1.beforeChars, after: ins1.afterChars, added: ins1.addedChars })
  const ins2 = appendInstructionsFragment(ins1.after, doc)
  check('instructions.idempotent', ins2.appended === false && ins2.after === ins1.after
    && ins2.addedChars === 0 && countOccurrences(ins2.after, doc.marker) === 1)
  const withMarker = `人工写的说明\n\n${doc.instructionsFragment}\n\n人工追加在后面的段落`
  const ins3 = appendInstructionsFragment(withMarker, doc)
  check('instructions.marker-dedupe', ins3.appended === false && ins3.after === withMarker
    && countOccurrences(ins3.after, doc.marker) === 1,
    { markers: countOccurrences(ins3.after, doc.marker), chars: ins3.after.length })

  const sample = {
    id: 'fake-agent', key: 'fake-agent', status: 'active', publishedVersion: 1,
    toolAllowlist: [...baseAllow], instructions: baseInstr,
    pages: [{ id: 'p' }], flows: [{ id: 'f' }], uiBindings: [{ tool: 't' }], pluginIds: [],
  }
  const sampleSnap = clone(sample)
  const frozenSample = deepFreeze(clone(sample))
  const frozenPack = deepFreeze(clone(doc))
  let plan = null
  test('plan.pure-no-mutation', () => {
    plan = buildApplyPlan(frozenSample, frozenPack)
    assert.deepEqual(frozenSample, sampleSnap)
    assert.deepEqual(frozenPack, doc)
  })
  check('plan.changed-fields', Boolean(plan) && plan.changed === true
    && sameJson(plan.changedFields, ['toolAllowlist', 'instructions'])
    && sameJson(plan.allowlist.added, ['file_export', 'file_read', 'notify_send'])
    && plan.instructions.addedChars === ins1.addedChars,
    plan ? { fields: plan.changedFields, addedChars: plan.instructions.addedChars } : null)
  const noop = buildApplyPlan({ toolAllowlist: allow1.after, instructions: ins1.after }, doc)
  check('plan.noop', noop.changed === false && noop.changedFields.length === 0, noop.changedFields)
  check('plan.warnings-empty-when-nonempty-allowlist', plan && plan.warnings.length === 0, plan && plan.warnings)

  const before = { ...sample }
  const after = { ...sample, publishedVersion: 2, toolAllowlist: allow1.after, instructions: ins1.after }
  const okVerify = verifyAgentAfter(after, before, doc, { expectedPublishedVersion: 2 })
  check('verify.ok', okVerify.ok === true && okVerify.preserved === true, okVerify.problems)
  const badVerify = verifyAgentAfter({ ...after, instructions: baseInstr }, before, doc, { expectedPublishedVersion: 2 })
  check('verify.detects-missing-marker', badVerify.ok === false && badVerify.problems.some((p) => p.includes('marker')), badVerify.problems)
  const dropVerify = verifyAgentAfter({ ...after, toolAllowlist: ['external_search', 'file_export', 'file_read', 'notify_send'] }, before, doc, { expectedPublishedVersion: 2 })
  check('verify.detects-dropped-allowlist', dropVerify.ok === false && dropVerify.problems.some((p) => p.includes('丢失')), dropVerify.problems)
  const patchVerify = verifyAgentAfter({ ...after, pages: [{ id: 'changed' }] }, before, doc, { expectedPublishedVersion: 2 })
  check('verify.preserved-flag', patchVerify.ok === true && patchVerify.preserved === false)
  return plan
}

function testCli() {
  const v = runCli(['validate'])
  check('cli.validate', v.status === 0 && v.stdout.includes('VALID doc-suite@0.1.0')
    && v.stdout.includes('VALID review-kit@0.1.0') && v.stdout.includes('validate OK：2 个 pack'),
    { status: v.status, stdout: v.stdout.trim().split('\n').slice(0, 4), stderr: v.stderr.slice(0, 200) })
  const vOne = runCli(['validate', 'doc-suite'])
  check('cli.validate-one', vOne.status === 0 && vOne.stdout.includes('validate OK：1 个 pack')
    && !vOne.stdout.includes('VALID review-kit'), vOne.stdout.trim())
  const s = runCli(['show', 'doc-suite'])
  let shown = null
  try { shown = JSON.parse(s.stdout) } catch { shown = null }
  check('cli.show', s.status === 0 && shown && shown.id === 'doc-suite' && shown.templates.length === 3,
    shown ? { id: shown.id, version: shown.version, templates: shown.templates.length } : { status: s.status })
  const bad = runCli(['show', 'no-such-pack'])
  check('cli.unknown-pack-rejected', bad.status !== 0, { status: bad.status, stderr: bad.stderr.slice(0, 160) })
  const st = runCli(['state', '--agent', AGENT_KEY])
  let stJson = null
  try { stJson = JSON.parse(st.stdout) } catch { stJson = null }
  check('cli.state-readable', st.status === 0 && stJson && Array.isArray(stJson.applications), { status: st.status })
}

async function testLive(doc) {
  const ray = { before: null, after: null }
  let token
  let before
  try {
    token = readAdminToken()
    before = await fetchAgentByKey(token, AGENT_KEY)
  } catch (err) {
    record('live.agent.fetch', false, String(err.message || err))
    throw err
  }
  ray.before = before
  check('live.agent.fetch', before.key === AGENT_KEY && before.status === 'active', agentSummary(before, doc))
  check('live.before.baseline', before.toolAllowlist.length >= 4 && before.publishedVersion >= 1,
    { publishedVersion: before.publishedVersion, allowlist: before.toolAllowlist, instructionsChars: (before.instructions || '').length })

  const sp = statePath()
  const stateBeforeDry = readRaw(sp)
  const dry = runCli(['apply', '--pack', PACK_ID, '--agent', AGENT_KEY, '--dry-run'])
  fs.writeFileSync(path.join(EVIDENCE_DIR, 'dry-run.log'), dry.stdout + (dry.stderr ? '\n[stderr]\n' + dry.stderr : ''), 'utf8')
  const afterDry = await fetchAgentByKey(token, AGENT_KEY)
  check('live.dryrun.exit', dry.status === 0 && dry.stdout.includes('DRY-RUN') && dry.stdout.includes(`pack: ${doc.id}@${doc.version}`),
    { status: dry.status, stdout: dry.stdout.trim().split('\n').slice(0, 8), stderr: dry.stderr.slice(0, 300) })
  check('live.dryrun.no-mutation',
    afterDry.publishedVersion === before.publishedVersion
    && afterDry.instructions === before.instructions
    && sameJson(afterDry.toolAllowlist, before.toolAllowlist)
    && readRaw(sp) === stateBeforeDry,
    { versionBefore: before.publishedVersion, versionAfter: afterDry.publishedVersion, stateUnchanged: readRaw(sp) === stateBeforeDry })
  const planned = buildApplyPlan(before, doc)
  const expectedAdded = planned.allowlist.added.length
  check('live.dryrun.planned-diff', expectedAdded === 0
    ? dry.stdout.includes('无变化')
    : dry.stdout.includes(`新增 ${expectedAdded}`) && dry.stdout.includes(`+${planned.instructions.addedChars}`),
    { expectedAdded, addedChars: planned.instructions.addedChars })

  const apply1 = runCli(['apply', '--pack', PACK_ID, '--agent', AGENT_KEY])
  fs.writeFileSync(path.join(EVIDENCE_DIR, 'apply.log'),
    `=== apply #1 ${new Date().toISOString()} ===\n${apply1.stdout}${apply1.stderr ? '\n[stderr]\n' + apply1.stderr : ''}`, 'utf8')
  const after1 = await fetchAgentByKey(token, AGENT_KEY)
  ray.after = after1
  check('live.apply.exit', apply1.status === 0 && apply1.stdout.includes('APPLY OK'),
    { status: apply1.status, stdout: apply1.stdout.trim().split('\n').slice(-8), stderr: apply1.stderr.slice(0, 300) })
  const markerCount = countOccurrences(after1.instructions || '', doc.marker)
  check('live.apply.readback-marker', (after1.instructions || '').includes(doc.marker)
    && (after1.instructions || '').includes(doc.instructionsFragment) && markerCount === 1,
    { markerCount, instructionsChars: (after1.instructions || '').length, fragmentChars: doc.instructionsFragment.length })
  check('live.apply.readback-allowlist',
    doc.tools.every((t) => after1.toolAllowlist.includes(t.name))
    && before.toolAllowlist.every((name) => after1.toolAllowlist.includes(name)),
    { before: before.toolAllowlist, after: after1.toolAllowlist })
  const bidNames = before.toolAllowlist.filter((name) => name.startsWith('askai_http_bid_'))
  check('live.apply.bid-tools-and-baseline-retained', bidNames.length >= 4 && bidNames.every((name) => after1.toolAllowlist.includes(name)),
    bidNames)
  check('live.apply.external-search-policy',
    !before.toolAllowlist.includes('external_search') || after1.toolAllowlist.includes('external_search'),
    { presentBefore: before.toolAllowlist.includes('external_search'), presentAfter: after1.toolAllowlist.includes('external_search') })
  check('live.apply.preserved-fields',
    sameJson(after1.pages, before.pages) && sameJson(after1.flows, before.flows)
    && sameJson(after1.uiBindings, before.uiBindings) && sameJson(after1.pluginIds, before.pluginIds)
    && after1.name === before.name && after1.description === before.description,
    { pages: (after1.pages || []).length, flows: (after1.flows || []).length, uiBindings: (after1.uiBindings || []).length, pluginIds: after1.pluginIds })
  const changed = after1.instructions !== before.instructions || !sameJson(after1.toolAllowlist, before.toolAllowlist)
  if (changed) {
    check('live.apply.version-bumped', after1.publishedVersion > before.publishedVersion && after1.status === 'active',
      { before: before.publishedVersion, after: after1.publishedVersion })
  } else {
    check('live.apply.noop-version-stable', after1.publishedVersion === before.publishedVersion,
      { before: before.publishedVersion, after: after1.publishedVersion })
    emit('INFO 本次 selftest 首次 apply 已是幂等 no-op（此前已应用）；版本变化以更早的 apply 记录为准。')
  }

  const stateAfter = readState()
  const rec = stateAfter.applications.find((a) => a.pack === PACK_ID && a.agent === AGENT_KEY)
  check('live.state.record', Boolean(rec) && rec.version === doc.version
    && rec.publishedVersion === after1.publishedVersion && rec.marker === doc.marker
    && Array.isArray(rec.tools) && rec.tools.length === 3
    && !Number.isNaN(Date.parse(rec.appliedAt)),
    rec ? { pack: rec.pack, agent: rec.agent, version: rec.version, publishedVersion: rec.publishedVersion, appliedAt: rec.appliedAt } : null)

  const snapshotBefore = { savedAt: new Date().toISOString(), ...agentSummary(before, doc) }
  const snapshotAfter = { savedAt: new Date().toISOString(), ...agentSummary(after1, doc) }
  fs.writeFileSync(path.join(EVIDENCE_DIR, 'readback-before.json'), JSON.stringify(snapshotBefore, null, 2) + '\n', 'utf8')
  fs.writeFileSync(path.join(EVIDENCE_DIR, 'readback-after.json'), JSON.stringify(snapshotAfter, null, 2) + '\n', 'utf8')
  fs.writeFileSync(path.join(EVIDENCE_DIR, 'readback.json'), JSON.stringify({
    ticket: 'T-0105d / GitHub #21', pack: `${doc.id}@${doc.version}`, agent: AGENT_KEY,
    capturedAt: new Date().toISOString(),
    before: { publishedVersion: before.publishedVersion, toolAllowlist: before.toolAllowlist, instructionsChars: (before.instructions || '').length },
    after: {
      publishedVersion: after1.publishedVersion, toolAllowlist: after1.toolAllowlist,
      instructionsChars: (after1.instructions || '').length, markerCount,
      markerPresent: (after1.instructions || '').includes(doc.marker),
      fragmentPresent: (after1.instructions || '').includes(doc.instructionsFragment),
      pluginIds: after1.pluginIds, pages: (after1.pages || []).map((p) => p.id),
      flows: (after1.flows || []).map((f) => f.id), uiBindings: (after1.uiBindings || []).length,
    },
    state: rec,
  }, null, 2) + '\n', 'utf8')

  const apply2 = runCli(['apply', '--pack', PACK_ID, '--agent', AGENT_KEY])
  fs.appendFileSync(path.join(EVIDENCE_DIR, 'apply.log'),
    `\n=== apply #2 (idempotency) ${new Date().toISOString()} ===\n${apply2.stdout}${apply2.stderr ? '\n[stderr]\n' + apply2.stderr : ''}`, 'utf8')
  const after2 = await fetchAgentByKey(token, AGENT_KEY)
  check('live.apply.second.exit-noop', apply2.status === 0 && apply2.stdout.includes('APPLY OK（no-op）')
    && apply2.stdout.includes('无需变更') && !apply2.stdout.includes('publish OK'),
    { status: apply2.status, stdout: apply2.stdout.trim().split('\n').slice(-6), stderr: apply2.stderr.slice(0, 300) })
  check('live.apply.second.fields-stable', after2.instructions === after1.instructions
    && countOccurrences(after2.instructions || '', doc.marker) === 1
    && after1.toolAllowlist.every((name) => after2.toolAllowlist.includes(name))
    && doc.tools.every((t) => after2.toolAllowlist.includes(t.name)),
    { instructionsChars: (after2.instructions || '').length, markerCount: countOccurrences(after2.instructions || '', doc.marker) })
  check('live.apply.second.no-publish-by-cli', after2.publishedVersion >= after1.publishedVersion,
    { after1: after1.publishedVersion, after2: after2.publishedVersion })
  const recs = readState().applications.filter((a) => a.pack === PACK_ID && a.agent === AGENT_KEY)
  check('live.state.single-record', recs.length === 1 && recs[0].publishedVersion === after2.publishedVersion,
    { count: recs.length, publishedVersion: recs[0] && recs[0].publishedVersion })

  result.liveSummary = {
    before: { publishedVersion: before.publishedVersion, allowlist: before.toolAllowlist, instructionsChars: (before.instructions || '').length },
    after: { publishedVersion: after1.publishedVersion, allowlist: after1.toolAllowlist, instructionsChars: (after1.instructions || '').length, markerCount },
    secondApply: { publishedVersion: after2.publishedVersion, noop: apply2.stdout.includes('APPLY OK（no-op）') },
  }
  emit('INFO live summary ' + JSON.stringify(result.liveSummary))
}

async function run() {
  emit(`capability-packs selftest · ${result.ticket} · ${startedAt}`)
  emit(`base=${result.base} live=${LIVE} state=${statePath()}`)
  let packs
  try { packs = loadPacks() } catch (err) {
    record('packs.load', false, String(err.message || err))
    return
  }
  const doc = testPacks(packs)
  if (!doc) return
  testPure(doc)
  testCli()
  if (!LIVE) {
    emit('SKIP live：MOVO_PACKS_SELFTEST_LIVE=0 / --no-live')
    return
  }
  await testLive(doc)
}

try {
  await run()
} catch (err) {
  record('unexpected.error', false, String((err && err.stack) || err).slice(0, 1500))
} finally {
  finish()
}
