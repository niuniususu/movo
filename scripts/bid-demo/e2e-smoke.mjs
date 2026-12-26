#!/usr/bin/env node
// 标书编制助手（scripts/bid-demo）· 业务侧 API 冒烟
// 对运行中的 mock 业务服务做真实 HTTP 往返；不驱动浏览器、不需要 tokens、不调用 MOVO runtime。
//
// 用法：先启动 mock（node scripts/bid-demo/mock-service.mjs，默认 17895），再：
//   node scripts/bid-demo/e2e-smoke.mjs
// 环境变量：MOVO_MOCK_HOST_URL（默认 http://127.0.0.1:17895）
// 说明：
//   - propose 带 x-mock-no-push:1 头（mock 专用）跳过真实 Job 进度推送，立即 finalize；这样冒烟不会往正在运行的
//     gateway 发只存在于内存的 ticket。真实 8 阶段进度推送（5→100、404 重试、done 后 finalize）由 selftest.mjs 的假网关覆盖。
//   - 覆盖：open_form 预填 → propose → review（v1：8 个评分项、73%、5 项资格、2 条缺口、8 章蓝图）→ assemble（自包含、8 章）→
//     feedback「把第 3 章智慧会务写深一点，并补充大屏数据看板」v2（S3 covered、85%、缺口 1 条、第 3 章 3200 字、第 5 章 3 个案例）→
//     feedback「预算改成 150 万」v3（预算 1500000、报价 94% = 1,410,000、继承 v2 的第 3 章深化）→
//     feedback 泛化要求 v4（定制版、字数略增、feedbackEcho 回显）→ 错误码与「响应无 __movo_ui」。
//   - 真正的浏览器 E2E（对话 → 表单预填提交 → 进度卡 → 审校看板组件点击 [组件操作] confirm/revise → 投标书 artifact）
//     需要 lead 在运行栈里验证，本脚本不涉及。
import { containsMovoUi, PAGE_FORM_ID } from './agent-config.mjs'

const BASE = (process.env.MOVO_MOCK_HOST_URL || 'http://127.0.0.1:17895').replace(/\/+$/, '')
let failed = 0
const results = []
const allResponses = []
function check(name, ok, detail) {
  results.push({ name, ok: Boolean(ok) })
  if (!ok) failed += 1
  const suffix = ok || detail === undefined ? '' : '  → ' + JSON.stringify(detail).slice(0, 400)
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${suffix}`)
}
async function call(method, p, body, headers) {
  const h = { Accept: 'application/json', ...(headers || {}) }
  if (body !== undefined) h['Content-Type'] = 'application/json'
  const res = await fetch(BASE + p, { method, headers: h, body: body === undefined ? undefined : JSON.stringify(body) })
  const text = await res.text()
  let json
  try { json = JSON.parse(text) } catch { json = { _raw: text.slice(0, 300) } }
  allResponses.push({ p, status: res.status, text })
  return { status: res.status, json, text }
}
function selfContained(html) {
  return typeof html === 'string' && html.length > 5000
    && !/<script\b/i.test(html) && !/<link\b/i.test(html) && !/<iframe\b/i.test(html)
    && !/https?:\/\//i.test(html) && !/@import\b/i.test(html)
    && !/\b(?:src|href)\s*=/i.test(html)
}
function money(n) { return String(Math.round(Number(n) || 0)).replace(/\B(?=(\d{3})+(?!\d))/g, ',') }
function pad2(n) { return String(n).padStart(2, '0') }
function plusDaysIso(days) {
  const d = new Date(); d.setDate(d.getDate() + days)
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`
}

const startedAt = new Date().toISOString()
const BRIEF = '请按杭州西湖景区 2027 年度会务服务项目帮我编制技术标，采购人：杭州市西湖风景名胜区管理委员会，投标截止时间 2027 年 1 月 15 日，预算 120 万元，投标主体是上海远行，服务范围：会议策划、嘉宾接待与现场执行，补充说明：需要驻场保障'
const PROJECT = '杭州西湖景区 2027 年度会务服务项目'
const PURCHASER = '杭州市西湖风景名胜区管理委员会'
try {
  const health = await call('GET', '/health')
  check('health: ok, service=bid-demo-mock, port, scoring S1..S8',
    health.status === 200 && health.json.ok === true && health.json.service === 'bid-demo-mock'
    && Array.isArray(health.json.scoring) && health.json.scoring.length === 8, health.json)

  const open = await call('POST', '/api/bid/open-form', { requirement: BRIEF })
  const fd = open.json.formData || {}
  check('open-form: parse 项目名 / 采购人 / 截止 2027-01-15 / 预算 1200000 / 技术标 / 上海远行 / 服务范围 / 补充说明; title 确认投标需求; pageId bid-form; no __movo_ui',
    open.status === 200 && open.json.ok === true && open.json.title === '确认投标需求' && open.json.pageId === PAGE_FORM_ID
    && fd.projectName === PROJECT && fd.purchaser === PURCHASER && fd.bidDeadline === '2027-01-15'
    && fd.budget === 1200000 && fd.bidType === '技术标' && fd.bidder === '上海远行会展有限公司'
    && fd.serviceScope === '会议策划、嘉宾接待与现场执行' && fd.notes === '需要驻场保障'
    && !containsMovoUi(open.json) && !open.text.includes('__movo_ui'), { formData: fd, used: open.json.source && open.json.source.used })

  const openDefault = await call('POST', '/api/bid/open-form', {})
  const dfd = openDefault.json.formData || {}
  check('open-form (no args): defaults projectName 2027 年度会务服务采购项目 / purchaser 杭州市西湖风景名胜区管理委员会 / deadline today+21 / budget 1200000 / 技术标 / 浙江远行文旅有限公司',
    openDefault.json.ok === true && dfd.projectName === '2027 年度会务服务采购项目' && dfd.purchaser === PURCHASER
    && dfd.bidDeadline === plusDaysIso(21) && dfd.budget === 1200000 && dfd.bidType === '技术标' && dfd.bidder === '浙江远行文旅有限公司', dfd)

  const bad = await call('POST', '/api/bid/propose', {})
  check('invalid propose (no form/requirement): {ok:false, code:invalid_request, fields}', bad.status === 200 && bad.json.ok === false
    && bad.json.code === 'invalid_request' && Array.isArray(bad.json.fields) && bad.json.fields.length >= 1, bad.json)
  const badForm = await call('POST', '/api/bid/propose', { form: { projectName: '', bidDeadline: 'not-a-date', bidType: '', bidder: '', budget: 0 } })
  check('invalid propose form: lists projectName / bidDeadline / bidType / bidder / budget',
    badForm.json.ok === false && badForm.json.code === 'invalid_request'
    && ['projectName', 'bidDeadline', 'bidType', 'bidder', 'budget'].every((f) => (badForm.json.fields || []).some((x) => x.field === f)), badForm.json.fields)

  const prop = await call('POST', '/api/bid/propose', { form: fd }, { 'x-mock-no-push': '1' })
  const pj = prop.json
  check('propose (no-push): ok, ticketId bid-YYYYMMDD-HEX8, callbackToken cbt_…, jobTitle 标书编制进度, version 1, form echo has budget, no __movo_ui',
    prop.status === 200 && pj.ok === true && /^bid-\d{8}-[A-F0-9]{8}$/.test(pj.ticketId || '') && /^cbt_[a-f0-9]{32}$/.test(pj.callbackToken || '')
    && pj.jobTitle === '标书编制进度' && pj.title === '标书编制中' && pj.version === 1 && pj.percent === 0
    && pj.form && pj.form.budget === 1200000 && !containsMovoUi(pj), { ticketId: pj.ticketId, jobTitle: pj.jobTitle, version: pj.version })
  const ticketId = pj.ticketId

  const rev = await call('POST', '/api/bid/review', { ticketId, waitSeconds: 5 })
  const rj = rev.json
  const items1 = rj.items || []
  const quals1 = rj.qualifications || []
  const gaps1 = rj.gaps || []
  const chapters1 = rj.chapters || []
  check('review v1: title 投标审校看板, subtitle 项目名 · 技术标, version 1, feedbackEcho ""',
    rev.status === 200 && rj.ok === true && rj.ticketId === ticketId && rj.title === '投标审校看板' && rj.subtitle === `${PROJECT} · 技术标`
    && rj.version === 1 && rj.feedbackEcho === '' && !containsMovoUi(rj), { title: rj.title, subtitle: rj.subtitle, version: rj.version })
  check('review v1 summary: totalScore 100, coveredScore 73, coverage 73, coveredCount 6, partialCount 2, gapCount 2, wordCount 17600',
    rj.summary && rj.summary.totalScore === 100 && rj.summary.coveredScore === 73 && rj.summary.coverage === 73
    && rj.summary.coveredCount === 6 && rj.summary.partialCount === 2 && rj.summary.gapCount === 2 && rj.summary.wordCount === 17600, rj.summary)
  check('review v1 items: 8 items S1..S8, scores 10/15/12/12/15/10/15/11 = 100, chapters 第 1 章 .. 第 8 章',
    items1.length === 8 && items1.map((it) => it.id).join(',') === 'S1,S2,S3,S4,S5,S6,S7,S8'
    && items1.map((it) => it.maxScore).join(',') === '10,15,12,12,15,10,15,11'
    && items1.every((it, i) => it.chapter === `第 ${i + 1} 章` && it.chapterTitle && it.title && it.note)
    && items1.map((it) => it.status).join(',') === 'covered,covered,partial,covered,partial,covered,covered,covered',
    items1.map((it) => `${it.id}:${it.status}`))
  check('review v1 S3 partial note names 签到小程序/AI 议程助理/大屏数据看板 三项仅覆盖 1 项; S5 partial 业绩 2/3; S7 note 报价 ¥1,128,000（预算的 94%）',
    items1[2].status === 'partial' && items1[2].note.includes('签到小程序/AI 议程助理/大屏数据看板三项中仅覆盖 1 项')
    && items1[4].status === 'partial' && items1[4].note.includes('2/3')
    && items1[6].status === 'covered' && items1[6].note === '报价 ¥1,128,000（预算的 94%）', { s3: items1[2].note, s5: items1[4].note, s7: items1[6].note })
  check('review v1 gaps: 2 gaps contain 智慧会务 尚缺 2 项说明 + 类似业绩 2/3 缺扫描件',
    gaps1.length === 2 && gaps1.some((g) => g.includes('智慧会务：签到小程序 / AI 议程助理 / 大屏数据看板 尚缺 2 项说明'))
    && gaps1.some((g) => g.includes('类似业绩：近三年同类会务服务业绩 2/3，缺 1 项合同或中标通知书扫描件')), gaps1)
  check('review v1 qualifications: 5 items, 4 ok + 类似业绩 warn, labels exact',
    quals1.length === 5 && quals1.filter((q) => q.status === 'ok').length === 4
    && quals1.find((q) => q.label === '类似业绩' && q.status === 'warn' && q.detail.includes('2/3'))
    && ['营业执照', '会务服务相关经验', '社保缴纳证明', '信用中国无失信记录', '类似业绩'].every((l) => quals1.some((q) => q.label === l)), quals1)
  check('review v1 chapters: 8 chapters {no,title,words,score}, words [2600,3400,1800,2200,2400,2100,1600,1500], scores = maxScore',
    chapters1.length === 8 && chapters1.every((c, i) => c.no === i + 1 && c.title === items1[i].title && c.score === items1[i].maxScore)
    && chapters1.map((c) => c.words).join(',') === '2600,3400,1800,2200,2400,2100,1600,1500', chapters1.map((c) => `${c.no}:${c.words}`))

  const asm = await call('POST', '/api/bid/assemble', { ticketId, action: 'confirm', version: 1 })
  const aj = asm.json
  const html1 = aj.html || ''
  check('assemble v1: title 投标书（技术标）· 项目名, summary 共 8 章 / 覆盖 73% / 报价 ¥1,128,000 / 待补充 2 项, version 1',
    asm.status === 200 && aj.ok === true && aj.title === `投标书（技术标）· ${PROJECT}` && aj.version === 1
    && aj.summary === '共 8 章 / 评分项覆盖 73% / 报价 ¥1,128,000 / 待补充 2 项' && !containsMovoUi(aj), { title: aj.title, summary: aj.summary })
  check('assemble v1 html: self-contained (no script/link/iframe/external URL/src/href), > 5000 chars, 8 chapter headings, 投标函, 目录, 索引表, 资格清单, 报价表, 声明, 含税, 大写, mock',
    selfContained(html1) && html1.includes('投标函') && html1.includes('目录') && html1.includes('评分项响应索引表')
    && html1.includes('资格证明清单表') && html1.includes('报价表') && html1.includes('服务承诺与增值服务') && html1.includes('质量保障与应急预案')
    && [1, 2, 3, 4, 5, 6, 7, 8].every((n) => html1.includes(`第 ${n} 章`))
    && html1.includes('本文件由 mock 演示数据自动生成，仅用于流程演示，不构成真实投标文件或法律意见')
    && html1.includes('含税') && html1.includes('¥1,128,000') && html1.includes('人民币壹佰壹拾贰万捌仟元整')
    && html1.includes('含税') && html1.includes('mock'), { chars: html1.length })

  // feedback v2：深化第 3 章
  const FB2 = '把第 3 章智慧会务写深一点，并补充大屏数据看板'
  const prop2 = await call('POST', '/api/bid/propose', { form: fd, feedback: FB2, previousTicketId: ticketId }, { 'x-mock-no-push': '1' })
  check('re-propose v2: new ticket, version 2, no __movo_ui', prop2.json.ok === true && prop2.json.ticketId !== ticketId && prop2.json.version === 2 && !containsMovoUi(prop2.json),
    { ticketId: prop2.json.ticketId, version: prop2.json.version })
  const ticketId2 = prop2.json.ticketId
  const rev2 = await call('POST', '/api/bid/review', { ticketId: ticketId2, waitSeconds: 5 })
  const rj2 = rev2.json
  check('review v2: version 2, feedbackEcho echoes FB2, S3 covered (note 已深化…), S5 still partial; coveredScore 85, coverage 85, counts 7/1/1, wordCount 19000',
    rev2.status === 200 && rj2.ok === true && rj2.version === 2 && rj2.feedbackEcho === FB2
    && rj2.items[2].status === 'covered' && rj2.items[2].note === '已深化：签到小程序、AI 议程助理、大屏数据看板'
    && rj2.items[4].status === 'partial' && rj2.summary.coveredScore === 85 && rj2.summary.coverage === 85
    && rj2.summary.coveredCount === 7 && rj2.summary.partialCount === 1 && rj2.summary.gapCount === 1 && rj2.summary.wordCount === 19000,
    { summary: rj2.summary, s3: rj2.items && rj2.items[2] })
  check('review v2: gaps has only 类似业绩; chapters[2].words 1800 → 3200, other chapter words unchanged',
    rj2.gaps.length === 1 && rj2.gaps[0].includes('类似业绩') && rj2.chapters[2].words === 3200
    && rj2.chapters.every((c, i) => (i === 2 ? c.words === 3200 : c.words === chapters1[i].words)),
    { gaps: rj2.gaps, c3: rj2.chapters[2] })
  const asm2 = await call('POST', '/api/bid/assemble', { ticketId: ticketId2, action: 'confirm' })
  const html2 = asm2.json.html || ''
  check('assemble v2: summary 覆盖 85% / 待补充 1 项, html differs from v1, includes 签到小程序 / AI 议程助理 / 大屏数据看板 and 3 业绩案例 (含 2026 年西湖景区年度会议服务项目)',
    asm2.status === 200 && asm2.json.ok === true && asm2.json.version === 2
    && asm2.json.summary === '共 8 章 / 评分项覆盖 85% / 报价 ¥1,128,000 / 待补充 1 项'
    && selfContained(html2) && html2 !== html1
    && html2.includes('签到小程序') && html2.includes('AI 议程助理') && html2.includes('大屏数据看板')
    && html2.includes('2026 年西湖景区年度会议服务项目') && html2.includes('案例 3') && !html1.includes('2026 年西湖景区年度会议服务项目'),
    { title: asm2.json.title, summary: asm2.json.summary, chars: html2.length })

  // feedback v3：预算改成 150 万（累计继承 v2 的第 3 章深化）
  const prop3 = await call('POST', '/api/bid/propose', { form: fd, feedback: '预算改成 150 万', previousTicketId: ticketId2 }, { 'x-mock-no-push': '1' })
  const pj3 = prop3.json
  check('re-propose v3: version 3, form.budget updated to 1500000 via feedback',
    pj3.ok === true && pj3.version === 3 && pj3.budget === 1500000 && pj3.form && pj3.form.budget === 1500000, { version: pj3.version, budget: pj3.budget })
  const ticketId3 = pj3.ticketId
  const rev3 = await call('POST', '/api/bid/review', { ticketId: ticketId3, waitSeconds: 5 })
  const rj3 = rev3.json
  check('review v3: S7 note 报价 ¥1,410,000（预算的 94%）; 继承 v2 的第 3 章深化（S3 covered, coverage 85, gapCount 1）; feedbackEcho 预算改成 150 万',
    rev3.status === 200 && rj3.ok === true && rj3.version === 3 && rj3.items[6].note === '报价 ¥1,410,000（预算的 94%）'
    && rj3.items[2].status === 'covered' && rj3.summary.coverage === 85 && rj3.summary.gapCount === 1
    && rj3.feedbackEcho === '预算改成 150 万', { s7: rj3.items && rj3.items[6], summary: rj3.summary, echo: rj3.feedbackEcho })
  const asm3 = await call('POST', '/api/bid/assemble', { ticketId: ticketId3, action: 'confirm', version: 3 })
  const html3 = asm3.json.html || ''
  check('assemble v3: summary 报价 ¥1,410,000, html self-contained, differs from v1/v2, includes 大写 壹佰肆拾壹万元整 and 含税; budget 1500000',
    asm3.status === 200 && asm3.json.ok === true && asm3.json.version === 3
    && asm3.json.summary === '共 8 章 / 评分项覆盖 85% / 报价 ¥1,410,000 / 待补充 1 项'
    && asm3.json.quote === 1410000 && selfContained(html3) && html3 !== html1 && html3 !== html2
    && html3.includes('¥1,410,000') && html3.includes('人民币壹佰肆拾壹万元整') && html3.includes('含税'), { summary: asm3.json.summary, chars: html3.length })

  // feedback v4：泛化要求 → 定制版（smart 继承，章节字数略增）
  const FB4 = '整体表述再精炼一点，突出西湖景区特色'
  const prop4 = await call('POST', '/api/bid/propose', { form: { ...fd, budget: 1500000 }, feedback: FB4, previousTicketId: ticketId3 }, { 'x-mock-no-push': '1' })
  const ticketId4 = prop4.json.ticketId
  const rev4 = await call('POST', '/api/bid/review', { ticketId: ticketId4, waitSeconds: 5 })
  const rj4 = rev4.json
  check('review v4 (generic feedback): version 4, feedbackEcho echoes FB4, S1 note carries 定制化, wordCount increases vs v3, gaps preserved (1), coverage stays 85',
    prop4.json.ok === true && prop4.json.version === 4 && rev4.json.ok === true && rj4.version === 4 && rj4.feedbackEcho === FB4
    && rj4.items[0].note.includes('定制化') && rj4.summary.wordCount > rj3.summary.wordCount
    && rj4.summary.gapCount === 1 && rj4.summary.coverage === 85, { wordCount: rj4.summary && rj4.summary.wordCount, s1: rj4.items && rj4.items[0].note })
  const asm4 = await call('POST', '/api/bid/assemble', { ticketId: ticketId4, action: 'confirm' })
  const html4 = asm4.json.html || ''
  check('assemble v4: html differs from v3, mentions the custom feedback excerpt, still self-contained and no __movo_ui',
    asm4.status === 200 && asm4.json.ok === true && asm4.json.version === 4 && selfContained(html4) && html4 !== html3
    && html4.includes('整体表述再精炼一点') && !containsMovoUi(asm4.json), { chars: html4.length })

  // 错误码
  const nfTicket = await call('POST', '/api/bid/assemble', { ticketId: 'bid-20260101-DEADBEEF' })
  check('assemble unknown ticket → HTTP 400 JSON {ok:false, error}', nfTicket.status === 400 && nfTicket.json.ok === false
    && typeof nfTicket.json.error === 'string' && !containsMovoUi(nfTicket.json), nfTicket.json)
  const nfReview = await call('POST', '/api/bid/review', { ticketId: 'bid-20260101-DEADBEEF', waitSeconds: 0 })
  check('review unknown ticket → HTTP 200 {ok:false, code:not_found}', nfReview.status === 200 && nfReview.json.ok === false
    && nfReview.json.code === 'not_found' && !containsMovoUi(nfReview.json), nfReview.json)
  check('no __movo_ui in any response body/text', allResponses.every((r) => !r.text.includes('__movo_ui')), allResponses.filter((r) => r.text.includes('__movo_ui')).map((r) => r.p))

  console.log('\nFollow-up (browser E2E on the running stack): 对话提需求 → bid_open_form → bid-form inline 预填 → [交互页提交] → bid_propose 进度卡（8 阶段 5→100）→ bid_review(waitSeconds) → bid-review 审校看板 → 点「确认审校，生成标书」[组件操作] confirm → bid_assemble → 投标书 artifact；「需要修改」/对话改需求 → 新 ticket → 新看板。')
} catch (err) {
  failed += 1
  console.error('E2E SMOKE ERROR:', String((err && err.message) || err), '\n先启动 mock：node scripts/bid-demo/mock-service.mjs（默认 17895）')
}
console.log(`\n${failed === 0 ? 'E2E SMOKE OK' : 'E2E SMOKE FAILED'} — ${results.filter((r) => r.ok).length}/${results.length} checks (${startedAt})`)
process.exit(failed === 0 ? 0 : 1)
