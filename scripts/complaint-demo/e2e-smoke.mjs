#!/usr/bin/env node
// 投诉处理单 · 业务侧 API 冒烟（对运行中的 mock 业务服务做真实 HTTP 往返；不驱动浏览器、不需要 tokens）
//
// 用法：先启动 mock（node scripts/complaint-demo/mock-service.mjs），再：
//   node scripts/complaint-demo/e2e-smoke.mjs
// 环境变量：MOVO_MOCK_HOST_URL（默认 http://127.0.0.1:17892）
// 说明：带 x-mock-no-push: 1 头跳过真实进度推送（本脚本只验业务闭环与「响应不含 __movo_ui」）；
//       含真实进度卡 SSE / 产出物 / 批注修订的完整浏览器 E2E 由验收脚本 overlay-verify/t98-complaint-e2e.mjs 负责。
import { containsMovoUi } from './agent-config.mjs'

const BASE = (process.env.MOVO_MOCK_HOST_URL || 'http://127.0.0.1:17892').replace(/\/+$/, '')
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
try {
  const health = await call('GET', '/health')
  check('mock health ok', health.status === 200 && health.json.ok === true && health.json.service === 'complaint-demo-mock', health.json)

  const intent = await call('POST', '/api/complaint-form-intent', { topic: '商品质量问题' })
  check('open-form intent: {ok, formId:complaint-form, title} & no __movo_ui', intent.json.ok === true && intent.json.formId === 'complaint-form' && intent.json.title === '提交投诉信息' && !containsMovoUi(intent.json), intent.json)

  const bad = await call('POST', '/api/complaints', { complaintType: '', contactPhone: '123' })
  check('invalid complaint: ok:false + fields', bad.json.ok === false && bad.json.code === 'invalid_request' && Array.isArray(bad.json.fields), bad.json)

  const complaint = {
    complaintType: '商品质量问题', orderNo: 'MO202612260001', contactName: '验收测试用户', contactPhone: '13800000001', demand: '退款',
    description: '收到的商品外包装破损，商品表面有明显划痕，申请退货退款。',
    vouchers: [{ fileId: 'smoke-voucher-001', name: '破损商品照片.jpg', size: 2048, mime: 'image/jpeg' }],
  }
  const created = await call('POST', '/api/complaints', complaint, { 'x-mock-no-push': '1' })
  const cj = created.json
  check('create complaint: {ok, ticketId, callbackToken, status accepted}', cj.ok === true && /^CPT-\d{8}-[A-F0-9]{8}$/.test(cj.ticketId || '') && /^cbt_[a-f0-9]{32}$/.test(cj.callbackToken || '') && cj.status === 'accepted' && !containsMovoUi(cj), cj)

  const ticketId = cj.ticketId
  const status = await call('GET', `/api/complaints/${encodeURIComponent(ticketId)}?waitSeconds=3`)
  check('status (no-push): ready, percent 100, no callbackToken, no __movo_ui', status.json.ok === true && status.json.ready === true && status.json.percent === 100 && !('callbackToken' in status.json) && !containsMovoUi(status.json), status.json)

  const draft = await call('GET', `/api/complaints/${encodeURIComponent(ticketId)}/reply-draft`)
  const dj = draft.json
  check('reply draft: title/summary/draftHtml static HTML, no __movo_ui', dj.ok === true && typeof dj.title === 'string' && dj.title.includes('MO202612260001') && dj.title.length <= 200 && dj.summary.length > 0 && dj.draftHtml.startsWith('<!doctype html>') && dj.draftHtml.includes(ticketId) && !/<script/i.test(dj.draftHtml) && !containsMovoUi(dj), { title: dj.title, summary: dj.summary, htmlChars: (dj.draftHtml || '').length })

  const documentRef = 'art_0123456789abcdef'
  const rev = await call('POST', `/api/complaints/${encodeURIComponent(ticketId)}/reply-revision`, { documentRef, revisionNote: '补充 24 小时内电话回访的承诺' })
  const rj = rev.json
  check('reply revision: documentRef echoed, replyVersion 2, 修订说明, no __movo_ui', rj.ok === true && rj.documentRef === documentRef && rj.replyVersion === 2 && rj.draftHtml.includes('修订说明') && rj.replyVersion === dj.replyVersion + 1 && !containsMovoUi(rj), { replyVersion: rj.replyVersion, title: rj.title })

  const unknown = await call('GET', '/api/complaints/CPT-20261226-00000000/reply-draft')
  check('unknown ticket → ok:false not_found', unknown.json.ok === false && unknown.json.code === 'not_found', unknown.json)

  console.log('\nFollow-up (browser E2E, done by overlay-verify/t98-complaint-e2e.mjs): 内联表单 → 真实上传凭证 → 提交 → 建单 job 指令 → 进度卡 SSE 0→100% → 回复草稿 artifact → 编辑 v2 → 批注修订 v3')
} catch (err) {
  failed += 1
  console.error('E2E SMOKE ERROR:', String(err && err.message || err), '\n先启动 mock：node scripts/complaint-demo/mock-service.mjs')
}
console.log(`\n${failed === 0 ? 'E2E SMOKE OK' : 'E2E SMOKE FAILED'} — ${results.filter((r) => r.ok).length}/${results.length} checks (${startedAt})`)
process.exit(failed === 0 ? 0 : 1)
