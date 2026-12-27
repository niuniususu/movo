/**
 * 标准块示例自测：全部 type × 全部 spec.states 都必须通过 validateBlockEnvelope，
 * 并检查示例丰富度与状态适配的关键断言。
 * 运行：node <pnpm.cjs> --dir apps/user-web exec esbuild tests/block-examples.test.ts --bundle --platform=node --format=esm --outfile=.tmp-block-examples.test.mjs && node .tmp-block-examples.test.mjs
 */
import { BLOCK_SPECS, specOf } from '../src/blocks/specs'
import { BLOCK_EXAMPLES, buildBlockExample } from '../src/blocks/examples'
import { validateBlockEnvelope } from '../src/blocks/validate'

let failures = 0
let checks = 0
function check(cond: unknown, message: string): void {
  checks += 1
  if (!cond) {
    failures += 1
    console.error('FAIL: ' + message)
  }
}

const types = BLOCK_SPECS.map((s) => s.type)
check(types.length === 47, 'BLOCK_SPECS should have 47 types, got ' + types.length)
check(new Set(types).size === types.length, 'types are unique')
check(Object.keys(BLOCK_EXAMPLES).length === types.length, 'BLOCK_EXAMPLES covers every spec')
for (const t of types) check(BLOCK_EXAMPLES[t] && BLOCK_EXAMPLES[t].type === t, 'BLOCK_EXAMPLES has ' + t)

let stateCases = 0
for (const spec of BLOCK_SPECS) {
  const defaultBlock = buildBlockExample(spec.type)
  check(defaultBlock.state === spec.states[0], `${spec.type} default state = ${spec.states[0]}`)
  check(defaultBlock.family === spec.family, `${spec.type} family matches spec`)
  check(defaultBlock.meta && !!defaultBlock.meta.title && !!defaultBlock.meta.subtitle, `${spec.type} meta has title + subtitle`)
  check(!!defaultBlock.meta.tone, `${spec.type} meta has tone`)
  for (const state of spec.states) {
    stateCases += 1
    const block = buildBlockExample(spec.type, state)
    const res = validateBlockEnvelope(block)
    check(res.ok, `${spec.type}/${state} invalid: ${res.errors.join('; ')}`)
    check(block.state === state, `${spec.type}/${state} state applied`)
    const serialized = JSON.stringify(block)
    check(serialized.length < 200000, `${spec.type}/${state} payload fits 200k`)
    // JSON round-trip (editor path)
    const round = JSON.parse(JSON.stringify(block))
    const res2 = validateBlockEnvelope(round)
    check(res2.ok, `${spec.type}/${state} JSON round-trip invalid`)
    // fresh clone each time
    block.payload.__mutated = true
    const again = buildBlockExample(spec.type, state)
    check(!('__mutated' in again.payload), `${spec.type}/${state} returns a fresh clone`)
  }
}

// fallback for unknown/unsupported state → first state
check(buildBlockExample('confirm', 'done').state === 'pending', 'unsupported state falls back to spec.states[0]')
let threw = false
try { buildBlockExample('no-such-block') } catch { threw = true }
check(threw, 'unknown type throws')

// ---- richness assertions ----
const metrics = BLOCK_EXAMPLES.metrics
check(metrics.payload.items.length === 3, 'metrics has 3 items')
const table = BLOCK_EXAMPLES.table
check(table.payload.rows.length === 5, 'table has 5 rows')
const chart = BLOCK_EXAMPLES.chart
check(chart.payload.series.length >= 2, 'chart has multiple series')
check(chart.payload.series.every((s: any) => s.data.length >= 2), 'chart series have data')
const risks = BLOCK_EXAMPLES['risk-list']
check(risks.payload.items.length === 3, 'risk-list has 3 items')
const comments = BLOCK_EXAMPLES.comments
check(comments.payload.items.some((i: any) => i.status === 'open'), 'comments include open')
check(comments.payload.items.some((i: any) => i.status === 'resolved'), 'comments include resolved')
const commentsResolved = buildBlockExample('comments', 'resolved')
check(commentsResolved.payload.unresolved === 0, 'comments/resolved unresolved=0')
check(commentsResolved.payload.items.every((i: any) => i.status === 'resolved'), 'comments/resolved all resolved')
const versions = BLOCK_EXAMPLES.versions
check(!!versions.payload.diff && !!versions.payload.diff.before && !!versions.payload.diff.after, 'versions has diff')
check(versions.payload.currentVersion === 2, 'versions currentVersion 2')

const lpRunning = buildBlockExample('live-preview', 'running')
const lpDone = buildBlockExample('live-preview', 'done')
check(/<style[\s>]/.test(lpRunning.payload.html), 'live-preview html has style')
check(/<h1[\s>]/.test(lpRunning.payload.html), 'live-preview html has h1')
check(/<p[\s>]/.test(lpRunning.payload.html), 'live-preview html has paragraph')
check(lpRunning.payload.sections.some((s: any) => s.status === 'pending'), 'live-preview running has pending section')
check(lpRunning.payload.sections.some((s: any) => s.status === 'done'), 'live-preview running has done section')
check(lpRunning.payload.sections.some((s: any) => s.status === 'running'), 'live-preview running has running section')
check(lpDone.payload.sections.every((s: any) => s.status === 'done'), 'live-preview done all done')
check(lpDone.payload.html !== lpRunning.payload.html, 'live-preview html differs by state')

const taskFailed = buildBlockExample('task', 'failed')
check(taskFailed.payload.sections.some((s: any) => s.status === 'failed'), 'task failed has failed section')
check(/失败/.test(taskFailed.payload.stage), 'task failed stage mentions failure')
const taskRunning = buildBlockExample('task', 'running')
check(taskRunning.payload.sections.some((s: any) => s.status === 'running') && taskRunning.payload.sections.some((s: any) => s.status === 'pending') && taskRunning.payload.sections.some((s: any) => s.status === 'done'), 'task running sections mixed')
const taskDone = buildBlockExample('task', 'done')
check(taskDone.payload.percent === 100 && taskDone.payload.sections.every((s: any) => s.status === 'done'), 'task done is 100% and all done')

const pfPartial = buildBlockExample('partial-failure', 'partial')
const pfFailed = buildBlockExample('partial-failure', 'failed')
const pfDone = buildBlockExample('partial-failure', 'done')
check(pfPartial.payload.items.some((i: any) => i.status === 'failed') && pfPartial.payload.items.some((i: any) => i.status === 'done'), 'partial-failure partial mixes done/failed')
check(pfFailed.payload.items.every((i: any) => i.status === 'failed'), 'partial-failure failed all failed')
check(pfDone.payload.items.every((i: any) => i.status === 'done' && !i.error), 'partial-failure done all done without error')

const errorFailed = buildBlockExample('error', 'failed')
const errorError = buildBlockExample('error', 'error')
check(errorFailed.payload.retryable === true && errorError.payload.retryable === false, 'error failed retryable vs error not retryable')
const quotaFailed = buildBlockExample('quota', 'failed')
const quotaError = buildBlockExample('quota', 'error')
check(quotaFailed.payload.remaining === 0 && quotaFailed.meta.tone === 'critical', 'quota failed exhausted')
check(typeof quotaError.payload.remaining === 'undefined', 'quota error has no remaining number')

// ---- interaction / action responses ----
for (const type of ['confirm', 'choice', 'clarify', 'form', 'slots', 'auth', 'feedback', 'action-entry', 'action-panel', 'wizard']) {
  const block = buildBlockExample(type, 'submitted')
  check(block.state === 'submitted', `${type} submitted state`)
  check(!!block.response && typeof block.response.actionKey === 'string' && !!block.response.values, `${type} submitted has response`)
  check(validateBlockEnvelope(block).ok, `${type} submitted still valid`)
}
const confirmSub = buildBlockExample('confirm', 'submitted')
check(confirmSub.response!.actionKey === 'confirm' && confirmSub.response!.values!.decision === 'confirm', 'confirm response matches {actionKey:confirm, values:{decision:confirm}}')
const formSub = buildBlockExample('form', 'submitted')
check(formSub.response!.actionKey === 'submit' && !!formSub.response!.values!.values, 'form response shape {actionKey:submit, values:{values}}')
const formBase = BLOCK_EXAMPLES.form
const fieldTypes = new Set(formBase.payload.fields.map((f: any) => f.type))
for (const t of ['text', 'number', 'date', 'select', 'textarea', 'checkbox']) check(fieldTypes.has(t), 'form includes field type ' + t)
const clarifyBase = BLOCK_EXAMPLES.clarify
check(clarifyBase.payload.questions.length >= 2 && clarifyBase.payload.questions.some((q: any) => q.options && q.options.length && q.multiple === true), 'clarify has multiple-choice + questions')
const choiceBase = BLOCK_EXAMPLES.choice
check(choiceBase.payload.options.length >= 3, 'choice has options')
const slotsBase = BLOCK_EXAMPLES.slots
check(slotsBase.payload.items.some((i: any) => i.options && i.options.length) && slotsBase.payload.items.some((i: any) => i.required), 'slots has options and required items')
const authBase = BLOCK_EXAMPLES.auth
check(authBase.payload.scopes.length >= 1 && authBase.payload.provider, 'auth has provider + scopes')
const feedbackBase = BLOCK_EXAMPLES.feedback
check(feedbackBase.payload.reasons.length >= 2, 'feedback has reasons')

const entry = BLOCK_EXAMPLES['action-entry']
check(entry.payload.panel.kind === 'form' && entry.payload.panel.payload.fields.length >= 2, 'action-entry panel is form with fields')
const entryRunning = buildBlockExample('action-entry', 'running')
check(entryRunning.payload.panel.kind === 'form', 'action-entry running keeps panel')
const panelBase = BLOCK_EXAMPLES['action-panel']
check(panelBase.payload.panelKind === 'form' && panelBase.payload.payload.fields.length >= 2, 'action-panel has fields')
const wizardBase = BLOCK_EXAMPLES.wizard
check(wizardBase.payload.steps.length >= 2 && wizardBase.payload.steps.every((s: any) => Array.isArray(s.fields)), 'wizard has steps with fields')
const wizardDone = buildBlockExample('wizard', 'done')
check(!!wizardDone.response, 'wizard done is readable with response')

for (const type of ['artifact', 'artifact-editor']) {
  const block = BLOCK_EXAMPLES[type]
  const action = (block.actions || []).find((a) => a.kind === 'open_artifact')
  check(!!action && action.artifactId === 'art_demo_001', `${type} has open_artifact action for art_demo_001`)
  check(block.payload.artifactId === 'art_demo_001', `${type} payload artifactId art_demo_001`)
  check(block.payload.version === 2, `${type} payload version 2`)
}
check(Array.isArray(BLOCK_EXAMPLES['export-menu'].actions) === false, 'export-menu uses built-in buttons (no actions)')
check(BLOCK_EXAMPLES['export-menu'].payload.formats.includes('pdf') && BLOCK_EXAMPLES['export-menu'].payload.formats.includes('docx'), 'export-menu formats html/md/docx/pdf')
check(BLOCK_EXAMPLES['artifact-editor'].payload.mode === 'edit', 'artifact-editor draft defaults to edit mode')
check(buildBlockExample('artifact-editor', 'saved').payload.mode === 'view', 'artifact-editor saved is view mode')

// metadata / envelope constants
for (const type of types) {
  const b = BLOCK_EXAMPLES[type]
  check(b.v === 1 && b.id.startsWith('blk_demo_') && b.version === 3 && b.seq === 6 && typeof b.updatedAt === 'string', `${type} envelope constants`)
  check(!('response' in b), `${type} default example has no response`)
}

console.log(`checked ${checks} assertions across ${types.length} types and ${stateCases} type×state examples`)
if (failures > 0) {
  console.error(`FAILED: ${failures} assertion(s)`)
  process.exit(1)
}
console.log('PASS: all block examples valid (validateBlockEnvelope) and state adaptations verified')
