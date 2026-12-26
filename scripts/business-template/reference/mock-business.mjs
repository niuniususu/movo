#!/usr/bin/env node
// 模板参考 · 最小 mock 业务服务骨架（业务接口不感知 UI）
// —— 复制到你的业务目录后按需改写；只用 Node 标准库，不依赖任何 MOVO 代码或 DSH 插件。
//
// 约定：
//   * 响应永远是业务 JSON（ok/业务字段），绝不包含 __movo_ui；
//   * UI 指令由业务 Agent 版本配置里的 uiBindings 映射出来（见 agent-config / setup.mjs）；
//   * 长耗时业务在这里主动推进度：POST {MOVO_GATEWAY_URL}/askai-api/api/jobs/{jobId}/progress
//     Header: x-movo-job-token: <推给 job.pushToken 的业务回调 token>
//     body:   {status:"running"|"done", percent, stage, title, detail:{...}}
//     job 指令在工具结果被处理后才在 MOVO 注册，所以首次推送遇到 404 要退避重试。
//     完整示例（受理→核实→处理→回复草稿、404 重试、凭签 url 读凭证）见
//     ../../complaint-demo/mock-service.mjs。
//
// 启动：node reference/mock-business.mjs     （PORT 默认 17899）
import http from 'node:http'
import crypto from 'node:crypto'
import { pathToFileURL } from 'node:url'

export const FORM_ID = 'service-request-form'
export const FORM_TITLE = '填写服务申请'

export function createBusinessMock(options = {}) {
  const port = options.port ?? Number(process.env.PORT || 17899)
  const host = options.host ?? process.env.HOST ?? '0.0.0.0'
  const requests = new Map()

  function json(res, status, payload) {
    res.writeHead(status, { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' })
    res.end(JSON.stringify(payload))
  }

  async function readJson(req) {
    const chunks = []
    for await (const chunk of req) chunks.push(chunk)
    if (!chunks.length) return {}
    try { return JSON.parse(Buffer.concat(chunks).toString('utf8')) || {} } catch { return null }
  }

  const server = http.createServer(async (req, res) => {
    const url = new URL(req.url || '/', 'http://mock.local')
    const pathname = url.pathname.replace(/\/+$/, '') || '/'
    const method = String(req.method || 'GET').toUpperCase()

    if (method === 'GET' && pathname === '/health') {
      return json(res, 200, { ok: true, service: 'business-template-mock', requests: requests.size })
    }
    // 1) open_form 的业务来源：返回业务意图（页面 id 与标题）
    if (method === 'POST' && pathname === '/api/form-intent') {
      const body = await readJson(req)
      return json(res, 200, { ok: true, formId: FORM_ID, title: FORM_TITLE, summary: `请填写服务申请：${String(body.topic || '通用服务').slice(0, 80)}` })
    }
    // 2) 建单：接收表单 values（含 file 字段的 [{fileId,name,size,mime(,url)}]）
    if (method === 'POST' && pathname === '/api/requests') {
      const body = await readJson(req)
      if (!body || typeof body !== 'object') return json(res, 400, { ok: false, code: 'invalid_json', message: '请求体不是合法 JSON' })
      const errors = []
      if (!String(body.contactName || '').trim()) errors.push({ field: 'contactName', message: '缺少联系人' })
      if (!String(body.need || '').trim()) errors.push({ field: 'need', message: '缺少需求描述' })
      if (!Array.isArray(body.attachments) || !body.attachments.some((f) => f && f.fileId)) errors.push({ field: 'attachments', message: '请至少上传 1 个附件' })
      if (errors.length) return json(res, 200, { ok: false, code: 'invalid_request', message: errors.map((e) => e.message).join('；'), fields: errors })
      const requestId = `REQ-${Date.now().toString(36).toUpperCase()}-${crypto.randomBytes(2).toString('hex').toUpperCase()}`
      const record = {
        requestId,
        createdAt: new Date().toISOString(),
        contactName: String(body.contactName).trim().slice(0, 40),
        need: String(body.need).trim().slice(0, 2000),
        attachments: body.attachments.filter((f) => f && f.fileId).slice(0, 10).map((f) => ({ fileId: String(f.fileId), name: String(f.name || ''), size: Number(f.size) || 0, mime: String(f.mime || '') })),
      }
      requests.set(requestId, record)
      // 若需要进度卡：在这里生成 callbackToken，先通过建单响应返回（uiBindings 映射到 job.pushToken），
      // 再异步把进度推到 /askai-api/api/jobs/{requestId}/progress。
      return json(res, 200, { ok: true, requestId, status: 'accepted', message: `申请已受理：${requestId}` })
    }
    // 3) 取回复草稿（或业务结果文档）：返回 title / summary / draftHtml
    const match = pathname.match(/^\/api\/requests\/([^/]+)\/reply$/)
    if (method === 'GET' && match) {
      const record = requests.get(decodeURIComponent(match[1]))
      if (!record) return json(res, 200, { ok: false, code: 'not_found', message: '未找到该申请' })
      const title = `服务申请处理回复（${record.requestId}）`
      const summary = `已受理 ${record.contactName} 的服务申请，处理方案见文档。`
      const draftHtml = [
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8" /><title>' + escapeHtml(title) + '</title>',
        '<style>body{font:15px/1.7 sans-serif;color:#1f2937;margin:24px}h1{font-size:22px}article{max-width:760px;margin:0 auto}</style></head><body><article>',
        '<h1>' + escapeHtml(title) + '</h1>',
        '<p>尊敬的 ' + escapeHtml(record.contactName) + '：</p>',
        '<p>您提交的服务申请（' + escapeHtml(record.requestId) + '）已处理完成，申请内容如下：</p>',
        '<blockquote>' + escapeHtml(record.need) + '</blockquote>',
        '<p>附件 ' + record.attachments.length + ' 份已登记。</p>',
        '<h2>处理结论</h2><p>（在这里写业务处理结论；正文可直接在产出物里编辑。）</p>',
        '<p>本文档为回复草稿，可直接编辑文字或添加批注后提交给 AI 修订。</p>',
        '</article></body></html>',
      ].join('\n')
      return json(res, 200, { ok: true, requestId: record.requestId, title, summary, draftHtml })
    }
    return json(res, 404, { ok: false, code: 'not_found', message: '接口不存在' })
  })

  return {
    server,
    requests,
    start: () => new Promise((resolve, reject) => {
      server.once('error', reject)
      server.listen(port, host, () => resolve({ port: server.address().port, host }))
    }),
    stop: () => new Promise((resolve) => server.close(() => resolve())),
  }
}

function escapeHtml(value) {
  return String(value == null ? '' : value).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;')
}

if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url) {
  const svc = createBusinessMock()
  svc.start().then(({ port }) => {
    console.log(`[template-mock] listening on http://${svc.server.address().address}:${port}`)
    console.log('[template-mock] GET /health | POST /api/form-intent | POST /api/requests | GET /api/requests/{requestId}/reply')
  }).catch((err) => { console.error(err); process.exit(1) })
  process.on('SIGINT', () => { void svc.stop().then(() => process.exit(0)) })
}
