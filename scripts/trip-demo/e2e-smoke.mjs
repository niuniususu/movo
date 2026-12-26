#!/usr/bin/env node
// 团队出行方案比选（scripts/trip-demo）· 业务侧 API 冒烟
// 对运行中的 mock 业务服务做真实 HTTP 往返；不驱动浏览器、不需要 tokens、不调用 MOVO runtime。
//
// 用法：先启动 mock（node scripts/trip-demo/mock-service.mjs，默认 17894），再：
//   node scripts/trip-demo/e2e-smoke.mjs
// 环境变量：MOVO_MOCK_HOST_URL（默认 http://127.0.0.1:17894）
// 说明：
//   - propose 带 x-mock-no-push:1 头（mock 专用）跳过真实 Job 进度推送，立即 finalize；这样冒烟不会往正在运行的
//     gateway 发只存在于内存的 ticket。真实 8 阶段进度推送（5→100、404 重试、done 后 finalize）由 selftest.mjs 的假网关覆盖。
//   - 覆盖：open_form 预填 → propose → options（3 套）→ confirm（选 B，自包含确认书，总价=人数×人均）→
//     feedback「第三天改成温泉，人均预算降到 1200」→ propose v2 → options（新方案名/价格/行程确实变化）→ confirm 新版；
//     以及未知 ticket / option → 400、未知 options → not_found、非法 propose → invalid_request、所有响应无 __movo_ui。
//   - 真正的浏览器 E2E（对话 → 表单预填提交 → 进度卡 → 比选组件点击 [组件操作] choose/revise → 确认书 artifact）
//     需要 lead 在重建后的新栈里验证，本脚本不涉及。
import { containsMovoUi, PAGE_FORM_ID } from './agent-config.mjs'

const BASE = (process.env.MOVO_MOCK_HOST_URL || 'http://127.0.0.1:17894').replace(/\/+$/, '')
let failed = 0
const results = []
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
  return { status: res.status, json, text }
}
function selfContained(html) {
  return typeof html === 'string' && html.length > 1000
    && !/<script\b/i.test(html) && !/<link\b/i.test(html) && !/<iframe\b/i.test(html)
    && !/https?:\/\//i.test(html) && !/@import\b/i.test(html)
    && !/\b(?:src|href)\s*=/i.test(html)
}
function money(n) { return String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, ',') }

const startedAt = new Date().toISOString()
const BRIEF = '6 个人从上海出发去杭州玩 4 天，人均预算 3000，想泡温泉和吃美食，2027-01-09 出发，希望节奏轻松一点'
try {
  const health = await call('GET', '/health')
  check('health: ok, service=trip-demo-mock', health.status === 200 && health.json.ok === true && health.json.service === 'trip-demo-mock', health.json)

  const open = await call('POST', '/api/trip/open-form', { requirement: BRIEF })
  const fd = (open.json.formData) || {}
  check('open-form: parse 上海→杭州 / 2027-01-09 / 4 天 / 6 人 / 预算 3000 / 温泉+美食; title 确认出行需求; pageId trip-form; no __movo_ui',
    open.status === 200 && open.json.ok === true && open.json.title === '确认出行需求' && open.json.pageId === PAGE_FORM_ID
    && fd.departureCity === '上海' && fd.destination === '杭州' && fd.startDate === '2027-01-09' && fd.days === 4 && fd.people === 6 && fd.budget === 3000
    && Array.isArray(fd.interests) && fd.interests.includes('温泉康养') && fd.interests.includes('美食体验') && !containsMovoUi(open.json) && !open.text.includes('__movo_ui'),
    { formData: fd, used: open.json.source && open.json.source.used })

  const bad = await call('POST', '/api/trip/propose', {})
  check('invalid propose (no form/requirement): {ok:false, code:invalid_request, fields}', bad.json.ok === false && bad.json.code === 'invalid_request' && Array.isArray(bad.json.fields) && bad.json.fields.length >= 1, bad.json)

  const prop = await call('POST', '/api/trip/propose', { form: fd }, { 'x-mock-no-push': '1' })
  const pj = prop.json
  check('propose (no-push): ok, ticketId trip-YYYYMMDD-HEX8, callbackToken cbt_…, jobTitle 方案生成进度, version 1, no __movo_ui',
    prop.status === 200 && pj.ok === true && /^trip-\d{8}-[A-F0-9]{8}$/.test(pj.ticketId || '') && /^cbt_[a-f0-9]{32}$/.test(pj.callbackToken || '')
    && pj.jobTitle === '方案生成进度' && pj.title === '出行方案生成中' && pj.version === 1 && pj.percent === 0 && !containsMovoUi(pj),
    { ticketId: pj.ticketId, jobTitle: pj.jobTitle, version: pj.version })
  const ticketId = pj.ticketId

  const opt = await call('POST', '/api/trip/options', { ticketId, waitSeconds: 5 })
  const oj = opt.json
  const opts1 = oj.options || []
  check('options: ok, title 出行方案比选, 3 options A/B/C with price/days/highlights/itinerary/included/excluded, version 1',
    opt.status === 200 && oj.ok === true && oj.ticketId === ticketId && oj.title === '出行方案比选' && oj.version === 1 && oj.feedback === ''
    && opts1.length === 3 && opts1.map((o) => o.id).join(',') === 'A,B,C' && opts1.every((o) => o.name && o.pricePerPerson > 0 && o.days === 4
      && Array.isArray(o.highlights) && o.highlights.length >= 3 && Array.isArray(o.itinerary) && o.itinerary.length === 4
      && o.itinerary.every((d, i) => d.day === i + 1 && d.title && d.summary) && Array.isArray(o.included) && Array.isArray(o.excluded))
    && !containsMovoUi(oj), { version: oj.version, options: opts1.map((o) => ({ id: o.id, name: o.name, price: o.pricePerPerson })) })

  const chosen = opts1[1]
  const conf = await call('POST', '/api/trip/confirm', { ticketId, optionId: 'B' })
  const cj = conf.json
  check('confirm (B): title 出团确认书 · <方案名>, summary, total = 6 × 人均, html self-contained (no script/external), required clauses present',
    conf.status === 200 && cj.ok === true && cj.title === `出团确认书 · ${chosen.name}` && cj.optionId === 'B' && cj.total === chosen.pricePerPerson * 6 && cj.people === 6
    && cj.summary.includes('6 人') && cj.summary.includes('合计 ¥' + money(chosen.pricePerPerson * 6)) && cj.pricePerPerson === chosen.pricePerPerson
    && selfContained(cj.html) && cj.html.includes(chosen.name) && cj.html.includes('出团确认书') && cj.html.includes('本确认书为意向确认，信息以签约时为准')
    && cj.html.includes('费用包含') && cj.html.includes('费用不含') && cj.html.includes('出行提示') && cj.html.includes('注意事项') && cj.html.includes('预估总价')
    && chosen.itinerary.every((d) => cj.html.includes('D' + d.day) && cj.html.includes(d.title)) && chosen.highlights.every((h) => cj.html.includes(h))
    && typeof cj.generatedDate === 'string' && /^\d{4}年\d{1,2}月\d{1,2}日$/.test(cj.generatedDate) && cj.html.includes(cj.generatedDate) && !containsMovoUi(cj),
    { title: cj.title, total: cj.total, summary: cj.summary, htmlChars: (cj.html || '').length })

  // 反馈改版：温泉 + 预算 1200
  const FB = '第三天改成温泉，人均预算降到 1200'
  const prop2 = await call('POST', '/api/trip/propose', { form: fd, feedback: FB, previousTicketId: ticketId }, { 'x-mock-no-push': '1' })
  check('re-propose (feedback + previousTicketId): new ticket, version 2, no __movo_ui', prop2.json.ok === true && prop2.json.ticketId !== ticketId && prop2.json.version === 2 && !containsMovoUi(prop2.json),
    { ticketId: prop2.json.ticketId, version: prop2.json.version })
  const opt2 = await call('POST', '/api/trip/options', { ticketId: prop2.json.ticketId, waitSeconds: 5 })
  const oj2 = opt2.json
  const opts2 = oj2.options || []
  check('revised options v2: echo feedback, 3 套, names carry （轻预算版） and differ from v1, prices ≤ 1200 and changed',
    opt2.status === 200 && oj2.ok === true && oj2.version === 2 && oj2.feedback === FB && opts2.length === 3
    && opts2.every((o, i) => o.name !== opts1[i].name && o.name.includes('（轻预算版）') && o.pricePerPerson > 0 && o.pricePerPerson <= 1200 && o.pricePerPerson !== opts1[i].pricePerPerson),
    { version: oj2.version, options: opts2.map((o) => ({ id: o.id, name: o.name, price: o.pricePerPerson })) })
  check('revised options v2: every option highlight 第 3 天温泉体验 + 人均预算控制在 ¥1,200 以内; day3 itinerary is 温泉体验',
    opts2.every((o) => o.highlights.includes('第 3 天温泉体验') && o.highlights.includes('人均预算控制在 ¥1,200 以内')
      && o.itinerary.length === 4 && /温泉/.test(o.itinerary[2].title + o.itinerary[2].summary) && o.itinerary[2].title !== opts1[0].itinerary[2].title),
    opts2.map((o) => ({ highlights: o.highlights, day3: o.itinerary[2].title })))
  const conf2 = await call('POST', '/api/trip/confirm', { ticketId: prop2.json.ticketId, optionId: 'A' })
  check('confirm revised v2: new title/total, html differs from v1 confirm, escapes kept self-contained', conf2.status === 200 && conf2.json.ok === true
    && conf2.json.title === `出团确认书 · ${opts2[0].name}` && conf2.json.total === opts2[0].pricePerPerson * 6 && conf2.json.html !== cj.html
    && selfContained(conf2.json.html) && !containsMovoUi(conf2.json), { title: conf2.json.title, total: conf2.json.total })

  // 边界
  const nfTicket = await call('POST', '/api/trip/confirm', { ticketId: 'trip-20260101-DEADBEEF', optionId: 'A' })
  check('confirm unknown ticket → HTTP 400 JSON {ok:false, error}', nfTicket.status === 400 && nfTicket.json.ok === false && typeof nfTicket.json.error === 'string' && !containsMovoUi(nfTicket.json), nfTicket.json)
  const nfOption = await call('POST', '/api/trip/confirm', { ticketId, optionId: 'Z' })
  check('confirm unknown option → HTTP 400 JSON {ok:false, error}', nfOption.status === 400 && nfOption.json.ok === false && typeof nfOption.json.error === 'string' && !containsMovoUi(nfOption.json), nfOption.json)
  const nfOptions = await call('POST', '/api/trip/options', { ticketId: 'trip-20260101-DEADBEEF', waitSeconds: 0 })
  check('options unknown ticket → HTTP 200 {ok:false, code:not_found}', nfOptions.status === 200 && nfOptions.json.ok === false && nfOptions.json.code === 'not_found' && !containsMovoUi(nfOptions.json), nfOptions.json)

  console.log('\nFollow-up (browser E2E on the rebuilt stack): 对话提需求 → trip_open_form → trip-form inline 预填 → [交互页提交] → trip_propose 进度卡（8 阶段 5→100）→ trip_options(waitSeconds) → trip-options 比选卡 → 点「选择此方案」[组件操作] choose → trip_confirm → 出团确认书 artifact；「再改一改」/对话改需求 → 新 ticket → 新比选卡。')
} catch (err) {
  failed += 1
  console.error('E2E SMOKE ERROR:', String((err && err.message) || err), '\n先启动 mock：node scripts/trip-demo/mock-service.mjs（默认 17894）')
}
console.log(`\n${failed === 0 ? 'E2E SMOKE OK' : 'E2E SMOKE FAILED'} — ${results.filter((r) => r.ok).length}/${results.length} checks (${startedAt})`)
process.exit(failed === 0 ? 0 : 1)
