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
check(types.length === 50, 'BLOCK_SPECS should have 50 types, got ' + types.length)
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

// ---- config-drawer (48th standard block: interaction family, two-step drawer) ----
const drawerSpec = specOf('config-drawer')
check(!!drawerSpec && drawerSpec.family === 'interaction', 'config-drawer is an interaction-family spec')
check(!!drawerSpec && JSON.stringify(drawerSpec.states) === JSON.stringify(['pending', 'running', 'submitted', 'done', 'failed', 'expired', 'cancelled']), 'config-drawer states match protocol')
const drawerBase = BLOCK_EXAMPLES['config-drawer']
check(drawerBase.state === 'pending' && drawerBase.family === 'interaction', 'config-drawer default example is pending interaction')
check(drawerBase.payload.entryLabel === '海报配置', 'config-drawer entryLabel')
check(Array.isArray(drawerBase.payload.steps) && drawerBase.payload.steps.length === 2, 'config-drawer has two steps')
check(drawerBase.payload.steps[0].kind === 'template-gallery' && drawerBase.payload.steps[0].items.length >= 2, 'config-drawer template-gallery has items')
check(drawerBase.payload.steps[0].items.every((it: any) => typeof it.previewUrl === 'string' && it.previewUrl.startsWith('/poster-templates/')), 'config-drawer previews are same-origin /poster-templates paths')
check(drawerBase.payload.steps[0].items.some((it: any) => it.recommended === true), 'config-drawer has a recommended template')
check(drawerBase.payload.steps[0].optionFields.map((o: any) => o.name).join(',') === 'ratio,resolution,count', 'config-drawer optionFields ratio/resolution/count')
check(drawerBase.payload.steps[1].kind === 'form' && drawerBase.payload.steps[1].fields.some((f: any) => f.required === true), 'config-drawer form step has required fields')
check(typeof drawerBase.payload.followUpPrompt === 'string' && drawerBase.payload.followUpPrompt.length > 0, 'config-drawer followUpPrompt')
check(!('response' in drawerBase), 'config-drawer pending has no response')
const drawerSub = buildBlockExample('config-drawer', 'submitted')
check(drawerSub.state === 'submitted' && drawerSub.response!.actionKey === 'submit', 'config-drawer submitted response actionKey submit')
check(drawerSub.response!.values!.templateId === 'tpl-aurora', 'config-drawer submitted templateId')
check(drawerSub.response!.values!.options.ratio === '3:4' && drawerSub.response!.values!.options.resolution === '1k' && drawerSub.response!.values!.options.count === '1', 'config-drawer submitted options')
check(drawerSub.response!.values!.fields.title === '云南大理丽江 5 天 4 晚慢游之旅', 'config-drawer submitted fields')
for (const st of ['running', 'done', 'failed']) {
  const b = buildBlockExample('config-drawer', st)
  check(b.state === st && !!b.response, `config-drawer/${st} keeps the submitted response`)
}
check(buildBlockExample('config-drawer', 'done').meta.subtitle === '海报已生成', 'config-drawer done subtitle')
check(buildBlockExample('config-drawer', 'running').meta.subtitle.includes('正在生成'), 'config-drawer running subtitle')
check(!('response' in buildBlockExample('config-drawer', 'expired')) && !('response' in buildBlockExample('config-drawer', 'cancelled')), 'config-drawer expired/cancelled have no response')

// ---- itinerary-plan (49th standard block: interaction family, confirm-or-revise plan) ----
const planSpec = specOf('itinerary-plan')
check(!!planSpec && planSpec.family === 'interaction', 'itinerary-plan is an interaction-family spec')
check(!!planSpec && planSpec.name === '行程规划卡', 'itinerary-plan name is 行程规划卡')
check(!!planSpec && planSpec.summary === '先确认行程再生成：逐日安排、路线与导航、预算与贴士，可确认或提意见修改', 'itinerary-plan summary matches protocol')
check(!!planSpec && JSON.stringify(planSpec.states) === JSON.stringify(['pending', 'running', 'submitted', 'done', 'failed', 'expired', 'cancelled']), 'itinerary-plan states match protocol')
const planBase = BLOCK_EXAMPLES['itinerary-plan']
check(planBase.state === 'pending' && planBase.family === 'interaction', 'itinerary-plan default example is pending interaction')
check(planBase.payload.templateName === '路线图攻略', 'itinerary-plan templateName')
check(planBase.payload.plan.days.length === 5, 'itinerary-plan has 5 days')
const planDayKinds = new Set(planBase.payload.plan.days.flatMap((d: any) => d.items.map((it: any) => it.kind)))
for (const kind of ['spot', 'food', 'traffic', 'stay', 'show', 'tip']) check(planDayKinds.has(kind), 'itinerary-plan items include kind ' + kind)
check(planBase.payload.plan.days.every((d: any) => typeof d.day === 'number' && !!d.city && Array.isArray(d.items) && d.items.length > 0), 'itinerary-plan days have day/city/items')
check(planBase.payload.plan.route.length === 3, 'itinerary-plan route has 3 nodes')
check(planBase.payload.plan.navigation.length >= 2 && planBase.payload.plan.navigation.every((n: any) => !!n.from && !!n.to), 'itinerary-plan navigation has from/to legs')
check(planBase.payload.plan.practical.budget.length === 4, 'itinerary-plan budget has 4 rows')
check(Array.isArray(planBase.payload.plan.practical.tips) && planBase.payload.plan.practical.tips.length >= 2, 'itinerary-plan has tips')
check(Array.isArray(planBase.payload.plan.practical.packing) && planBase.payload.plan.practical.packing.length >= 2, 'itinerary-plan has packing list')
check(Array.isArray(planBase.payload.plan.practical.booking) && planBase.payload.plan.practical.booking.length >= 2, 'itinerary-plan has booking list')
check(typeof planBase.payload.plan.practical.weather === 'string' && planBase.payload.plan.practical.weather.length > 0, 'itinerary-plan has weather')
check(Array.isArray(planBase.payload.plan.sources) && planBase.payload.plan.sources.some((s: any) => typeof s.url === 'string' && /^https?:\/\//.test(s.url)), 'itinerary-plan sources include an http(s) url')
check(typeof planBase.payload.confirmLabel === 'string' && typeof planBase.payload.reviseLabel === 'string', 'itinerary-plan confirm/revise labels')
check(typeof planBase.payload.followUpPrompt === 'string' && planBase.payload.followUpPrompt.length > 0, 'itinerary-plan followUpPrompt')
check(typeof planBase.payload.revisePrompt === 'string' && planBase.payload.revisePrompt.length > 0, 'itinerary-plan revisePrompt')
check(!('response' in planBase), 'itinerary-plan pending has no response')
const planSub = buildBlockExample('itinerary-plan', 'submitted')
check(planSub.state === 'submitted' && planSub.response!.actionKey === 'confirm' && planSub.response!.values!.decision === 'confirm', 'itinerary-plan submitted response is confirm')
const planRevise = buildBlockExample('itinerary-plan', 'revise')
check(planRevise.state === 'submitted' && planRevise.response!.actionKey === 'revise', 'itinerary-plan revise example is submitted + revise')
check(typeof planRevise.response!.values!.feedback === 'string' && planRevise.response!.values!.feedback.length > 0, 'itinerary-plan revise response carries feedback')
check(typeof planRevise.payload.revisionNote === 'string' && planRevise.payload.revisionNote.length > 0, 'itinerary-plan revise example has revisionNote')
check(validateBlockEnvelope(planRevise).ok, 'itinerary-plan revise example is valid')
for (const st of ['running', 'done', 'failed']) {
  const b = buildBlockExample('itinerary-plan', st)
  check(b.state === st && !!b.response && b.response.actionKey === 'confirm', `itinerary-plan/${st} keeps the confirm response`)
}
check(buildBlockExample('itinerary-plan', 'done').meta.subtitle.includes('已完成'), 'itinerary-plan done subtitle')
check(buildBlockExample('itinerary-plan', 'running').meta.subtitle.includes('正在生成'), 'itinerary-plan running subtitle')
check(!('response' in buildBlockExample('itinerary-plan', 'expired')) && !('response' in buildBlockExample('itinerary-plan', 'cancelled')), 'itinerary-plan expired/cancelled have no response')

// ---- outline-plan (50th standard block: interaction family, bid / long-doc outline) ----
const outlineSpec = specOf('outline-plan')
check(!!outlineSpec && outlineSpec.family === 'interaction', 'outline-plan is an interaction-family spec')
check(!!outlineSpec && outlineSpec.name === '大纲规划卡', 'outline-plan name is 大纲规划卡')
check(!!outlineSpec && outlineSpec.summary === '标书/长文档大纲确认：章节结构、要点、分值与字数，可确认或提修改意见', 'outline-plan summary matches protocol')
check(!!outlineSpec && JSON.stringify(outlineSpec.states) === JSON.stringify(['pending', 'running', 'submitted', 'done', 'failed', 'expired', 'cancelled']), 'outline-plan states match protocol')
const outlineBase = BLOCK_EXAMPLES['outline-plan']
check(outlineBase.state === 'pending' && outlineBase.family === 'interaction', 'outline-plan default example is pending interaction')
check(outlineBase.payload.templateName === '政务会务', 'outline-plan templateName 政务会务')
check(outlineBase.payload.doc.projectName === '2027 年度会务服务采购项目', 'outline-plan doc.projectName')
check(outlineBase.payload.doc.purchaser === '杭州市西湖风景名胜区管理委员会', 'outline-plan doc.purchaser')
check(outlineBase.payload.doc.bidType === '技术标' && outlineBase.payload.doc.bidDeadline === '2027-01-15', 'outline-plan doc bidType + deadline')
check(outlineBase.payload.doc.budget === '120 万元' && outlineBase.payload.doc.bidder === '浙江远行文旅有限公司', 'outline-plan doc budget + bidder')
check(Array.isArray(outlineBase.payload.sections) && outlineBase.payload.sections.length === 8, 'outline-plan has 8 sections')
const outlineTitles = [
  '项目理解与总体方案', '会务服务流程与实施方案', '智慧会务与数字化管理', '服务团队与人员配置',
  '类似业绩与履约能力', '质量保障与应急预案', '报价响应', '服务承诺与增值服务',
]
check(outlineBase.payload.sections.map((s: any) => s.title).join('|') === outlineTitles.join('|'), 'outline-plan section titles + order')
check(outlineBase.payload.sections.map((s: any) => s.score).join(',') === '10,15,12,12,15,10,15,11', 'outline-plan section scores')
check(outlineBase.payload.sections.map((s: any) => s.words).join(',') === '2600,3400,1800,2200,2400,2100,1600,1500', 'outline-plan section words')
check(outlineBase.payload.sections.every((s: any) => typeof s.id === 'string' && !!s.id && typeof s.summary === 'string' && s.summary.length > 0), 'outline-plan sections have id + summary')
check(outlineBase.payload.sections.every((s: any) => Array.isArray(s.points) && s.points.length >= 2 && s.points.length <= 3), 'outline-plan sections have 2–3 points')
check(outlineBase.payload.sections.some((s: any) => s.required === true), 'outline-plan marks required sections')
check(!('revisionNote' in outlineBase.payload), 'outline-plan pending has no revisionNote')
check(typeof outlineBase.payload.confirmLabel === 'string' && outlineBase.payload.confirmLabel.length > 0, 'outline-plan confirmLabel')
check(typeof outlineBase.payload.reviseLabel === 'string' && outlineBase.payload.reviseLabel.length > 0, 'outline-plan reviseLabel')
check(typeof outlineBase.payload.feedbackPlaceholder === 'string' && outlineBase.payload.feedbackPlaceholder.length > 0, 'outline-plan feedbackPlaceholder')
check(typeof outlineBase.payload.followUpPrompt === 'string' && outlineBase.payload.followUpPrompt.length > 0, 'outline-plan followUpPrompt')
check(typeof outlineBase.payload.revisePrompt === 'string' && outlineBase.payload.revisePrompt.length > 0, 'outline-plan revisePrompt')
check(!('response' in outlineBase), 'outline-plan pending has no response')
const outlineSub = buildBlockExample('outline-plan', 'submitted')
check(outlineSub.state === 'submitted' && outlineSub.response!.actionKey === 'confirm' && outlineSub.response!.values!.decision === 'confirm', 'outline-plan submitted response is confirm')
const outlineRevise = buildBlockExample('outline-plan', 'revise')
check(outlineRevise.state === 'submitted' && outlineRevise.response!.actionKey === 'revise', 'outline-plan revise example is submitted + revise')
check(typeof outlineRevise.response!.values!.feedback === 'string' && outlineRevise.response!.values!.feedback.length > 0, 'outline-plan revise response carries feedback')
check(typeof outlineRevise.payload.revisionNote === 'string' && outlineRevise.payload.revisionNote.length > 0, 'outline-plan revise example has revisionNote')
check(outlineRevise.payload.sections.length === 8, 'outline-plan revise keeps all 8 sections')
check(validateBlockEnvelope(outlineRevise).ok, 'outline-plan revise example is valid')
check(buildBlockExample('outline-plan', 'submitted-revise').response!.actionKey === 'revise', 'outline-plan submitted-revise alias works')
for (const st of ['running', 'done', 'failed']) {
  const b = buildBlockExample('outline-plan', st)
  check(b.state === st && !!b.response && b.response.actionKey === 'confirm', `outline-plan/${st} keeps the confirm response`)
}
check(buildBlockExample('outline-plan', 'done').meta.subtitle.includes('已完成'), 'outline-plan done subtitle')
check(buildBlockExample('outline-plan', 'running').meta.subtitle.includes('正在'), 'outline-plan running subtitle')
check(!('response' in buildBlockExample('outline-plan', 'expired')) && !('response' in buildBlockExample('outline-plan', 'cancelled')), 'outline-plan expired/cancelled have no response')
check(!('revisionNote' in buildBlockExample('outline-plan', 'submitted').payload), 'outline-plan revisionNote only on the revise variant')
console.log(`checked ${checks} assertions across ${types.length} types and ${stateCases} type×state examples`)
if (failures > 0) {
  console.error(`FAILED: ${failures} assertion(s)`)
  process.exit(1)
}
console.log('PASS: all block examples valid (validateBlockEnvelope) and state adaptations verified')
