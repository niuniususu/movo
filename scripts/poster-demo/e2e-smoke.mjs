#!/usr/bin/env node
// 海报业务 · 业务侧 API 冒烟（对运行中的 mock 业务服务做真实 HTTP 往返；不驱动浏览器、不需要 tokens）
//
// 用法：先启动 mock（node scripts/poster-demo/mock-service.mjs），再：
//   node scripts/poster-demo/e2e-smoke.mjs
// 环境变量：MOVO_MOCK_HOST_URL（默认 http://127.0.0.1:17893）
// 说明：带 x-mock-no-push: 1 头跳过真实进度推送（本脚本只验业务闭环：prepare→generate→status→edit 取结果→edit 修改→再来一张，
//       以及「所有响应不含 __movo_ui」）。含真实进度卡 SSE / 抽屉 / 结果组件 / [组件操作] 的完整浏览器 E2E 由
//       overlay-verify/t99-compose-e2e.mjs 负责。
import { containsMovoUi } from './agent-config.mjs'

const BASE = (process.env.MOVO_MOCK_HOST_URL || 'http://127.0.0.1:17893').replace(/\/+$/, '')
let failed = 0
const results = []
function check(name, ok, detail) {
  results.push({ name, ok: Boolean(ok) })
  if (!ok) failed += 1
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${ok || detail === undefined ? '' : '  → ' + JSON.stringify(detail).slice(0, 300)}`)
}
async function call(method, p, body, headers) {
  const h = { Accept: 'application/json', ...(headers || {}) }
  if (body !== undefined) h['Content-Type'] = 'application/json'
  const res = await fetch(BASE + p, { method, headers: h, body: body === undefined ? undefined : JSON.stringify(body) })
  const text = await res.text()
  let json
  try { json = JSON.parse(text) } catch { json = { _raw: text.slice(0, 300) } }
  return { status: res.status, json }
}

const startedAt = new Date().toISOString()
const DATA_URL = /^data:image\/svg\+xml;base64,[A-Za-z0-9+/=]+$/
try {
  const health = await call('GET', '/health')
  check('mock health ok', health.status === 200 && health.json.ok === true && health.json.service === 'poster-demo-mock', health.json)

  const BRIEF = ['活动名称：星河笔记·秋季新品发布会', '活动时间：2026-10-18 14:00', '活动地点：上海·西岸艺术中心 B1 厅', '海报尺寸：1080×1440 px（3:4 竖版）', '风格基调：科技蓝 × 暖橙点缀', '活动亮点：', '- AI 笔记 2.0 首发', '- 300 位创作者到场', '- 限时早鸟票'].join('\n')
  const prep = await call('POST', '/api/poster/prepare', { brief: BRIEF, fileName: '发布会方案.docx' })
  const pj = prep.json
  check('prepare: parsed fields + 3 templates + formData, no __movo_ui', pj.ok === true && pj.title === '确认海报信息' && pj.formData.parsed.eventName === '星河笔记·秋季新品发布会' && pj.formData.parsed.date === '2026-10-18 14:00' && pj.formData.parsed.venue === '上海·西岸艺术中心 B1 厅' && pj.formData.parsed.highlights.length === 3 && pj.formData.templates.length === 3 && pj.formData.templates.some((t) => t.recommended) && !containsMovoUi(pj), { parsed: pj.parsed, used: pj.source && pj.source.used })
  check('prepare: recommended template is tpl-aurora', pj.formData.parsed.templateId === 'tpl-aurora', pj.formData.parsed.templateId)

  const bad = await call('POST', '/api/poster/generate', { eventName: '', templateId: 'nope' })
  check('invalid generate: {ok:false, code:invalid_request, fields}', bad.json.ok === false && bad.json.code === 'invalid_request' && Array.isArray(bad.json.fields) && bad.json.fields.length === 2, bad.json)

  const genBody = { eventName: pj.formData.parsed.eventName, templateId: pj.formData.parsed.templateId, date: pj.formData.parsed.date, venue: pj.formData.parsed.venue, size: pj.formData.parsed.size, tone: pj.formData.parsed.tone, highlights: pj.formData.parsed.highlights, variant: 1 }
  const gen = await call('POST', '/api/poster/generate', genBody, { 'x-mock-no-push': '1' })
  const gj = gen.json
  check('generate: {ok, ticketId pst-…, callbackToken cbt_…, jobTitle, percent 0}, no __movo_ui', gj.ok === true && /^pst-\d{8}-[A-F0-9]{8}$/.test(gj.ticketId || '') && /^cbt_[a-f0-9]{32}$/.test(gj.callbackToken || '') && gj.jobTitle === '海报生成进度' && gj.percent === 0 && gj.templateId === 'tpl-aurora' && gj.variant === 1 && !containsMovoUi(gj), gj)

  const ticketId = gj.ticketId
  const status = await call('GET', `/api/poster/status/${encodeURIComponent(ticketId)}?waitSeconds=3`)
  check('status (no-push): ready, done, percent 100, version 1, no callbackToken, no __movo_ui', status.json.ok === true && status.json.ready === true && status.json.status === 'done' && status.json.percent === 100 && status.json.version === 1 && !('callbackToken' in status.json) && !containsMovoUi(status.json), status.json)

  const res1 = await call('POST', '/api/poster/edit', { ticketId, waitSeconds: 3 })
  const rj1 = res1.json
  check('edit (no instruction): result v1 with data URL image + title/summary/fileName/fields, no __movo_ui', rj1.ok === true && rj1.mode === 'result' && rj1.title === '海报生成结果' && rj1.version === 1 && rj1.variant === 1 && rj1.templateId === 'tpl-aurora' && DATA_URL.test(rj1.imageUrl || '') && rj1.imageUrl.length > 2000 && rj1.downloadName.endsWith('v1.svg') && rj1.summary.includes('第 1 版') && rj1.fields.eventName === genBody.eventName && !containsMovoUi(rj1), { version: rj1.version, templateName: rj1.templateName, imageChars: (rj1.imageUrl || '').length, fileName: rj1.downloadName })

  const mod = await call('POST', '/api/poster/edit', { ticketId, waitSeconds: 3, instruction: '把标题改成「星空之夜发布会」，换成白纸编辑模板，亮点改为 AI 笔记 2.0 首发、限时早鸟票' })
  const rj2 = mod.json
  check('edit (instruction): modified v2 — template + title + highlights changed, new image, instruction echoed', rj2.ok === true && rj2.mode === 'modified' && rj2.version === 2 && rj2.ticketId === ticketId && rj2.templateId === 'tpl-editorial' && rj2.templateName === '白纸编辑' && rj2.fields.eventName === '星空之夜发布会' && rj2.fields.highlights.length === 2 && rj2.imageUrl !== rj1.imageUrl && DATA_URL.test(rj2.imageUrl) && rj2.instruction.includes('白纸编辑') && rj2.summary.includes('第 2 版') && !containsMovoUi(rj2), { version: rj2.version, templateId: rj2.templateId, eventName: rj2.fields && rj2.fields.eventName })

  const gen2 = await call('POST', '/api/poster/generate', { ...genBody, variant: 2 }, { 'x-mock-no-push': '1' })
  const res3 = await call('POST', '/api/poster/edit', { ticketId: gen2.json.ticketId, waitSeconds: 3 })
  check('regenerate: new ticketId + variant 2 → different image from v1', gen2.json.ok === true && gen2.json.ticketId !== ticketId && res3.json.ok === true && res3.json.variant === 2 && res3.json.imageUrl !== rj1.imageUrl && res3.json.imageUrl !== rj2.imageUrl, { ticketId: gen2.json.ticketId, variant: res3.json.variant })

  const unknown = await call('POST', '/api/poster/edit', { ticketId: 'pst-20261226-00000000', waitSeconds: 0 })
  check('unknown ticket → ok:false not_found', unknown.json.ok === false && unknown.json.code === 'not_found', unknown.json)

  console.log('\nFollow-up (browser E2E, done by overlay-verify/t99-compose-e2e.mjs): 上传 docx→解析卡→做成海报→抽屉确认→生成进度卡 SSE 0→100%→结果组件→再来一张/我要修改 [组件操作]→新结果；问答基于解析内容')
} catch (err) {
  failed += 1
  console.error('E2E SMOKE ERROR:', String((err && err.message) || err), '\n先启动 mock：node scripts/poster-demo/mock-service.mjs')
}
console.log(`\n${failed === 0 ? 'E2E SMOKE OK' : 'E2E SMOKE FAILED'} — ${results.filter((r) => r.ok).length}/${results.length} checks (${startedAt})`)
process.exit(failed === 0 ? 0 : 1)
