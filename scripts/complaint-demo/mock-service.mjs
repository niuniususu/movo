#!/usr/bin/env node
// 投诉处理单 · 本地 mock 业务服务（T-0098）。
//
// 这是一个「业务接口不感知 UI」的示例业务后端：
//   - 只返回业务 JSON，响应里永远没有 __movo_ui；
//   - 不 import 任何 MOVO 平台代码，也不加载 DSH 插件；
//   - 由业务 Agent 的 uiBindings 把 JSON 字段声明式映射成
//     open_form / job / artifact 指令。
//
// 启动（宿主机端口，默认 17892）：
//   node scripts/complaint-demo/mock-service.mjs
// 环境变量：
//   PORT                          监听端口，默认 17892
//   HOST                          监听地址，默认 0.0.0.0（容器可经 host.docker.internal 访问）
//   MOVO_GATEWAY_URL              MOVO 网关地址，默认 http://localhost:3000
//   MOVO_JOB_PUSH                 1=真实推进度（默认），0=只记账不推送（离线调试）
//   MOVO_PUSH_INITIAL_DELAY_MS    建单后首次推进度前的等待（等 job 指令在 MOVO 注册），默认 1800
//   MOVO_PUSH_STEP_MS             相邻进度推送间隔，默认 750
//   MOVO_PUSH_MAX_ATTEMPTS        单次推送遇到 404/网络错误时的最大尝试次数，默认 15
//   MOVO_PUSH_RETRY_MS            重试间隔，默认 500
//
// 路由：
//   GET  /health
//   POST /api/complaint-form-intent            打开投诉表单前取业务意图 → {ok, formId, title, summary}
//   POST /api/complaints                       建单 → {ok, ticketId, callbackToken, status, stage, percent, ...}
//   GET  /api/complaints/{ticketId}?waitSeconds=20
//                                              查询进度（waitSeconds 可长轮询到处理完成，0–25）
//   GET  /api/complaints/{ticketId}/reply-draft
//                                              处理完成后的回复草稿 → {ok, title, summary, draftHtml, ...}
//   POST /api/complaints/{ticketId}/reply-revision
//                                              按批注生成回复草稿的下一版 → {ok, documentRef, title, summary, draftHtml, revision}
// 进度由本服务主动推送到 MOVO Job Hub：
//   POST {MOVO_GATEWAY_URL}/askai-api/api/jobs/{ticketId}/progress
//   Header: x-movo-job-token: <callbackToken>
//   阶段：受理 → 核实 → 处理 → 回复草稿（percent 5 → 100，最后一步 status=done）
//
// 仅测试用：请求头 `x-mock-no-push: 1` 时，本次建单跳过真实推送并立即完成
// （setup.mjs 的离线冒烟用它跑通 建单→草稿；工具调用不会带这个头）。
import http from 'node:http'
import crypto from 'node:crypto'
import { pathToFileURL } from 'node:url'

export const COMPLAINT_TYPES = ['商品质量问题', '物流配送问题', '服务态度问题', '价格与发票问题', '其他问题']
export const DEMANDS = ['退款', '换货/补发', '赔偿', '道歉与整改', '其他诉求']
export const FORM_ID = 'complaint-form'
export const FORM_TITLE = '提交投诉信息'
export const JOB_TITLE = '投诉处理进度'
export const MAX_BODY_BYTES = 512 * 1024
const PHONE_RE = /^1[3-9]\d{9}$/
const TICKET_RE = /^CPT-\d{8}-[A-F0-9]{8}$/
const TOKEN_RE = /^cbt_[a-f0-9]{32}$/

/** 进度脚本：受理 → 核实 → 处理 → 回复草稿。percent 严格递增，最后一步 status=done。 */
export const PROGRESS_PLAN = [
  { percent: 5, status: 'running', stage: '受理', code: 'accepted', text: '投诉已受理，正在登记工单' },
  { percent: 15, status: 'running', stage: '受理', code: 'accepted', text: '已分配投诉处理专员' },
  { percent: 32, status: 'running', stage: '核实', code: 'verifying', text: '正在核实订单与凭证信息' },
  { percent: 48, status: 'running', stage: '核实', code: 'verifying', text: '已联系相关业务方确认情况' },
  { percent: 64, status: 'running', stage: '处理', code: 'processing', text: '正在制定处理方案' },
  { percent: 80, status: 'running', stage: '处理', code: 'processing', text: '处理方案已确认，正在生成回复' },
  { percent: 92, status: 'running', stage: '回复草稿', code: 'drafting', text: '正在生成处理回复草稿' },
  { percent: 100, status: 'done', stage: '回复草稿', code: 'done', text: '处理回复草稿已生成，可打开文档查看与编辑' },
]

const SOLUTIONS = {
  商品质量问题: {
    lead: '经核实，您反馈的商品问题属实，我们向您致以诚挚的歉意。',
    items: [
      '为您办理退货退款，货款将在 3–5 个工作日内按原支付方式退回；',
      '退货产生的运费由平台承担，请在回复中确认上门取件时间；',
      '已将该批次商品的问题反馈给供应商复核，并加强出库质检。',
    ],
  },
  物流配送问题: {
    lead: '经核实，您的订单在配送环节存在延误，给您带来的不便我们深表歉意。',
    items: [
      '已联系承运方加急处理，并同步最新物流节点；',
      '按平台配送保障规则，向您的账户发放延迟配送补偿；',
      '后续将优化该线路的时效监控与异常预警。',
    ],
  },
  服务态度问题: {
    lead: '经核实，您反馈的服务态度问题属实，我们已向您郑重致歉。',
    items: [
      '已对相关客服进行约谈与专项培训，并纳入本月服务质量考核；',
      '由客服主管在 24 小时内电话回访，确认您的进一步诉求；',
      '如您同意，我们可在订单上追加一次服务关怀补偿。',
    ],
  },
  价格与发票问题: {
    lead: '经核实，您反馈的价格与发票问题已核实清楚，现将处理方案说明如下。',
    items: [
      '核对订单实付金额与活动规则，如有价差将在 3 个工作日内退还；',
      '电子发票将在核实后 1 个工作日内重新开具并发送至您预留的邮箱；',
      '同步优化商品价格与优惠信息的展示，避免再次产生误解。',
    ],
  },
  其他问题: {
    lead: '我们已认真阅读并核对了您反馈的情况，现给出如下处理方案。',
    items: [
      '安排专人与您一对一跟进，确认诉求细节后按平台规则处理；',
      '处理过程中会通过站内信或电话同步进展；',
      '如对处理结果仍有异议，可在 7 日内申请复核。',
    ],
  },
}

function nowIso() {
  return new Date().toISOString()
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, Math.max(0, Number(ms) || 0)))
}

export function escapeHtml(value) {
  return String(value == null ? '' : value)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

function text(value, max) {
  return String(value == null ? '' : value).trim().slice(0, max)
}

function zhDate(iso) {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  const pad = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()} 年 ${pad(d.getMonth() + 1)} 月 ${pad(d.getDate())} 日`
}

/** 深检一个值里有没有 __movo_ui 键（只用于自检/离线断言）。 */
export function containsMovoUi(value) {
  if (Array.isArray(value)) return value.some(containsMovoUi)
  if (value && typeof value === 'object') {
    for (const [key, inner] of Object.entries(value)) {
      if (key === '__movo_ui') return true
      if (containsMovoUi(inner)) return true
    }
  }
  return false
}

/**
 * 构建可编辑回复草稿 HTML（自包含、无脚本、无外链）。
 * revision = { note, count } 时输出第 N 版并追加「修订说明」。
 */
export function buildReplyDraft(complaint, revision = {}) {
  const solution = SOLUTIONS[complaint.complaintType] || SOLUTIONS['其他问题']
  const version = 1 + Math.max(0, Number(revision.count) || 0)
  const created = zhDate(complaint.createdAt)
  const ticket = escapeHtml(complaint.ticketId)
  const orderNo = escapeHtml(complaint.orderNo)
  const name = escapeHtml(complaint.contactName)
  const type = escapeHtml(complaint.complaintType)
  const demand = escapeHtml(complaint.demand)
  const description = escapeHtml(complaint.description)
  const voucherNames = (complaint.vouchers || []).map((v) => escapeHtml(v.name || v.fileId || '凭证')).join('、') || '（未命名凭证）'
  const voucherCount = (complaint.vouchers || []).length
  const title = `关于订单 ${complaint.orderNo} 的投诉处理回复`
  const revisionBlock = version > 1
    ? [
        '<section>',
        '    <h2>修订说明</h2>',
        `    <p>本版（第 ${version} 版）根据您的批注对回复草稿进行了修订，修订要点如下：</p>`,
        `    <blockquote>${escapeHtml(text(revision.note, 800) || '按批注调整回复表述。')}</blockquote>`,
        '    <p>其余事实认定与处理方案保持不变。</p>',
        '  </section>',
      ].join('\n')
    : ''

  const html = `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>${escapeHtml(title)}</title>
<style>
  :root { --ink:#1f2937; --muted:#6b7280; --line:#e5e7eb; --brand:#1d4ed8; --soft:#eff6ff; --paper:#ffffff; --bg:#f3f5f9; }
  * { box-sizing: border-box; }
  html, body { margin: 0; padding: 0; background: var(--bg); color: var(--ink); font: 15px/1.75 -apple-system, "Segoe UI", "Microsoft YaHei", "PingFang SC", sans-serif; }
  .doc { max-width: 820px; margin: 24px auto; background: var(--paper); border: 1px solid var(--line); border-radius: 14px; padding: 36px 44px 28px; box-shadow: 0 10px 30px rgba(15, 23, 42, .06); }
  .doc-head { border-bottom: 2px solid var(--ink); padding-bottom: 16px; margin-bottom: 8px; }
  .eyebrow { margin: 0 0 6px; color: var(--brand); font-size: 12px; font-weight: 700; letter-spacing: .12em; }
  h1 { margin: 0 0 16px; font-size: 24px; line-height: 1.35; }
  .meta { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; margin: 0; }
  .meta div { background: var(--soft); border-radius: 9px; padding: 8px 12px; }
  .meta dt { color: var(--muted); font-size: 11px; font-weight: 600; letter-spacing: .04em; }
  .meta dd { margin: 2px 0 0; font-size: 13px; font-weight: 700; word-break: break-all; }
  section { padding-top: 18px; }
  h2 { margin: 0 0 8px; font-size: 16px; }
  p { margin: 6px 0; }
  blockquote { margin: 8px 0; padding: 10px 14px; border-left: 3px solid var(--brand); background: var(--soft); border-radius: 0 8px 8px 0; }
  ol, ul { margin: 6px 0; padding-left: 22px; }
  li { margin: 4px 0; }
  .timeline li strong { display: inline-block; min-width: 3em; }
  .plan li { margin: 6px 0; }
  .note { color: var(--muted); font-size: 12px; }
  .sign { text-align: right; margin-top: 22px; line-height: 1.9; }
  .foot { margin-top: 20px; padding-top: 12px; border-top: 1px dashed var(--line); color: var(--muted); font-size: 12px; }
  @media (max-width: 640px) { .doc { margin: 0; border-radius: 0; padding: 22px 18px; } .meta { grid-template-columns: 1fr; } }
</style>
</head>
<body>
<article class="doc">
  <header class="doc-head">
    <p class="eyebrow">客户投诉处理回复 · 草稿</p>
    <h1>${escapeHtml(title)}</h1>
    <dl class="meta">
      <div><dt>工单编号</dt><dd>${ticket}</dd></div>
      <div><dt>投诉类型</dt><dd>${type}</dd></div>
      <div><dt>回复版本</dt><dd>第 ${version} 版</dd></div>
    </dl>
  </header>
  <section>
    <h2>一、投诉事项</h2>
    <p>尊敬的 ${name}：</p>
    <p>感谢您对平台的信任与反馈。我们已收到您于 ${created} 提交的关于订单 ${orderNo} 的投诉，投诉诉求为「${demand}」。您描述的情况如下：</p>
    <blockquote>${description}</blockquote>
    <p>您随投诉提交了 ${voucherCount} 份凭证材料（${voucherNames}），我们已逐一登记，并在核实环节参考。</p>
  </section>
  <section>
    <h2>二、处理过程</h2>
    <ol class="timeline">
      <li><strong>受理：</strong>客服中心于提交当日受理工单 ${ticket}，登记投诉事项并分配处理专员。</li>
      <li><strong>核实：</strong>核对订单 ${orderNo} 的支付与履约记录，并结合您上传的凭证材料完成事实核实。</li>
      <li><strong>处理：</strong>依据平台服务规则与您的诉求，制定如下处理方案并完成内部审批。</li>
    </ol>
  </section>
  <section>
    <h2>三、处理结论</h2>
    <p>${escapeHtml(solution.lead)}</p>
    <ul class="plan">
      ${solution.items.map((item) => `<li>${escapeHtml(item)}</li>`).join('\n      ')}
    </ul>
  </section>
  <section>
    <h2>四、后续安排</h2>
    <p>上述方案将自您确认本回复之日起执行。处理过程中，专员会通过站内信或电话与您同步进展；如您对处理结果有异议，可在收到回复后 7 日内申请复核。</p>
    <p>再次感谢您的理解与支持，祝您生活愉快。</p>
  </section>
  ${revisionBlock}
  <p class="sign">客户服务中心<br />${created}</p>
  <div class="foot">本文档为处理回复草稿：可直接点击正文文字编辑，或在右侧添加批注后提交给 AI 修订；确认无误后再发送给客户。</div>
</article>
</body>
</html>
`
  const summaryBase = `${solution.lead}处理方案：${solution.items[0]}`
  const summary = `${summaryBase}${version > 1 ? `（第 ${version} 版，已按批注修订）` : ''}`.slice(0, 1800)
  return { title: title.slice(0, 200), summary, draftHtml: html, replyVersion: version }
}

/**
 * 创建 mock 业务服务。options 全部可选：
 *   port, host, gatewayBaseUrl, pushEnabled, initialDelayMs, stepMs, pushMaxAttempts, pushRetryMs, fetchImpl, quiet
 */
export function createComplaintService(options = {}) {
  const env = process.env
  const config = {
    port: options.port ?? Number(env.PORT || 17892),
    host: options.host ?? env.HOST ?? '0.0.0.0',
    gatewayBaseUrl: String(options.gatewayBaseUrl ?? env.MOVO_GATEWAY_URL ?? 'http://localhost:3000').replace(/\/+$/, ''),
    pushEnabled: options.pushEnabled ?? env.MOVO_JOB_PUSH !== '0',
    initialDelayMs: options.initialDelayMs ?? Number(env.MOVO_PUSH_INITIAL_DELAY_MS || 1800),
    stepMs: options.stepMs ?? Number(env.MOVO_PUSH_STEP_MS || 750),
    pushMaxAttempts: options.pushMaxAttempts ?? Number(env.MOVO_PUSH_MAX_ATTEMPTS || 15),
    pushRetryMs: options.pushRetryMs ?? Number(env.MOVO_PUSH_RETRY_MS || 500),
    fetchImpl: options.fetchImpl || globalThis.fetch,
    quiet: options.quiet ?? false,
  }
  const log = (...args) => { if (!config.quiet) console.log('[complaint-mock]', ...args) }
  const tickets = new Map()

  function newTicketId() {
    const d = new Date()
    const stamp = `${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, '0')}${String(d.getDate()).padStart(2, '0')}`
    for (let i = 0; i < 20; i += 1) {
      const id = `CPT-${stamp}-${crypto.randomBytes(4).toString('hex').toUpperCase()}`
      if (!tickets.has(id)) return id
    }
    return `CPT-${stamp}-${crypto.randomBytes(6).toString('hex').toUpperCase().slice(0, 8)}`
  }

  /** 用带签名的上传地址读取凭证字节（短超时；失败不阻塞建单，只记录）。 */
  async function verifyVoucher(voucher) {
    const base = {
      fileId: voucher.fileId,
      name: text(voucher.name, 200),
      size: Number(voucher.size) || 0,
      mime: text(voucher.mime, 120),
    }
    const url = typeof voucher.url === 'string' ? voucher.url : ''
    if (!/^https?:\/\//i.test(url)) return { ...base, readable: false, reason: 'no_url' }
    try {
      const controller = new AbortController()
      const timer = setTimeout(() => controller.abort(), 5000)
      try {
        const res = await config.fetchImpl(url, { method: 'GET', signal: controller.signal, redirect: 'follow' })
        if (!res.ok) return { ...base, readable: false, reason: `http_${res.status}` }
        const buf = Buffer.from(await res.arrayBuffer())
        return {
          ...base,
          readable: true,
          httpStatus: res.status,
          bytes: buf.length,
          sha256: crypto.createHash('sha256').update(buf).digest('hex').slice(0, 16),
          contentType: text(res.headers.get('content-type') || '', 120),
        }
      } finally {
        clearTimeout(timer)
      }
    } catch (err) {
      return { ...base, readable: false, reason: `fetch_failed:${String(err && err.message || err).slice(0, 80)}` }
    }
  }

  function validateCreate(body) {
    const errors = []
    const v = body && typeof body === 'object' && !Array.isArray(body) ? body : {}
    const complaintType = text(v.complaintType, 60)
    if (!COMPLAINT_TYPES.includes(complaintType)) errors.push({ field: 'complaintType', message: `投诉类型需为：${COMPLAINT_TYPES.join(' / ')}` })
    const orderNo = text(v.orderNo, 40)
    if (!orderNo) errors.push({ field: 'orderNo', message: '缺少订单号' })
    const contactName = text(v.contactName, 40)
    if (!contactName) errors.push({ field: 'contactName', message: '缺少联系人姓名' })
    const contactPhone = text(v.contactPhone, 20)
    if (!PHONE_RE.test(contactPhone)) errors.push({ field: 'contactPhone', message: '联系电话需为 11 位手机号' })
    const demand = text(v.demand, 60)
    if (!DEMANDS.includes(demand)) errors.push({ field: 'demand', message: `诉求需为：${DEMANDS.join(' / ')}` })
    const description = text(v.description, 2000)
    if (description.length < 5) errors.push({ field: 'description', message: '请把投诉情况描述清楚（至少 5 个字）' })
    const vouchersRaw = Array.isArray(v.vouchers) ? v.vouchers : []
    const vouchers = vouchersRaw
      .filter((item) => item && typeof item === 'object' && typeof item.fileId === 'string' && item.fileId.trim())
      .slice(0, 10)
      .map((item) => ({
        fileId: text(item.fileId, 120),
        name: text(item.name, 200),
        size: Number(item.size) || 0,
        mime: text(item.mime, 120),
        url: typeof item.url === 'string' ? item.url : '',
      }))
    if (!vouchers.length) errors.push({ field: 'vouchers', message: '请至少上传 1 份投诉凭证（交互页提交的 values.vouchers 文件引用）' })
    return { errors, value: { complaintType, orderNo, contactName, contactPhone, demand, description, vouchers } }
  }

  async function pushProgress(ticket, step) {
    const jobId = ticket.ticketId
    const url = `${config.gatewayBaseUrl}/askai-api/api/jobs/${encodeURIComponent(jobId)}/progress`
    const payload = {
      status: step.status,
      percent: step.percent,
      stage: step.stage,
      title: JOB_TITLE,
      detail: {
        code: step.code,
        text: step.text,
        ticketId: jobId,
        stageIndex: PROGRESS_PLAN.indexOf(step),
        replyReady: step.status === 'done',
      },
    }
    const maxAttempts = Math.max(1, Number(config.pushMaxAttempts) || 1)
    for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
      try {
        const res = await config.fetchImpl(url, {
          method: 'POST',
          headers: { 'content-type': 'application/json', 'x-movo-job-token': ticket.callbackToken },
          body: JSON.stringify(payload),
        })
        let bodyText = ''
        try { bodyText = await res.text() } catch { /* ignore */ }
        if (res.ok) {
          return { percent: step.percent, stage: step.stage, status: step.status, ok: true, httpStatus: res.status, attempts: attempt, at: nowIso() }
        }
        // 404：job 指令尚未在 MOVO 注册（工具结果还没被处理）→ 退避重试；
        // 403：pushToken 不匹配 → 重试无意义，直接记录失败。
        if (res.status !== 404 && res.status < 500) {
          return { percent: step.percent, stage: step.stage, status: step.status, ok: false, httpStatus: res.status, attempts: attempt, error: bodyText.slice(0, 200), at: nowIso() }
        }
        if (attempt === maxAttempts) {
          return { percent: step.percent, stage: step.stage, status: step.status, ok: false, httpStatus: res.status, attempts: attempt, error: bodyText.slice(0, 200), at: nowIso() }
        }
      } catch (err) {
        if (attempt === maxAttempts) {
          return { percent: step.percent, stage: step.stage, status: step.status, ok: false, httpStatus: 0, attempts: attempt, error: String(err && err.message || err).slice(0, 200), at: nowIso() }
        }
      }
      await sleep(config.pushRetryMs)
    }
    return { percent: step.percent, stage: step.stage, status: step.status, ok: false, httpStatus: 0, attempts: maxAttempts, error: 'push failed', at: nowIso() }
  }

  function scheduleProgress(ticket, { push }) {
    const run = async () => {
      try {
        if (!push) {
          // 只记账不推送：立刻按脚本走完，便于离线冒烟。
          for (const step of PROGRESS_PLAN) applyStep(ticket, step)
          ticket.done = true
          ticket.doneAt = nowIso()
          return
        }
        await sleep(config.initialDelayMs)
        let previousPushed = null
        for (let i = 0; i < PROGRESS_PLAN.length; i += 1) {
          const step = PROGRESS_PLAN[i]
          if (i > 0) await sleep(config.stepMs)
          applyStep(ticket, step)
          const record = await pushProgress(ticket, step)
          ticket.progressLog.push(record)
          previousPushed = record
          if (!record.ok) {
            log(`progress push failed for ${ticket.ticketId} @${step.percent}%: HTTP ${record.httpStatus} ${record.error || ''}`)
            if (record.httpStatus === 403) break
          }
          if (step.status === 'done' && record.ok) {
            ticket.done = true
            ticket.doneAt = nowIso()
          }
        }
        if (!ticket.done) {
          // 推送失败也要让业务闭环（草稿仍可生成），但在记录里标注 pushed=false。
          ticket.done = true
          ticket.doneAt = nowIso()
          ticket.pushed = false
          log(`progress for ${ticket.ticketId} finished without a confirmed 100% push (last=${JSON.stringify(previousPushed)})`)
        }
      } catch (err) {
        ticket.error = String(err && err.stack || err).slice(0, 500)
        ticket.done = true
        ticket.doneAt = nowIso()
        log(`progress scheduler crashed for ${ticket.ticketId}:`, ticket.error)
      }
    }
    ticket.progressPromise = run()
    return ticket.progressPromise
  }

  function applyStep(ticket, step) {
    ticket.percent = step.percent
    ticket.stage = step.stage
    ticket.status = step.status === 'done' ? 'done' : 'processing'
    ticket.updatedAt = nowIso()
  }

  async function waitDone(ticket, waitSeconds) {
    const bounded = Math.max(0, Math.min(25, Number(waitSeconds) || 0))
    const deadline = Date.now() + bounded * 1000
    while (!ticket.done && Date.now() < deadline) {
      await sleep(60)
    }
    return ticket.done
  }

  function publicStatus(ticket) {
    return {
      ok: true,
      ticketId: ticket.ticketId,
      status: ticket.status,
      stage: ticket.stage,
      percent: ticket.percent,
      ready: Boolean(ticket.done),
      replyReady: Boolean(ticket.done),
      statusLabel: ticket.done ? '处理完成，回复草稿已生成' : `处理中（${ticket.stage}）`,
      stages: [
        { name: '受理', percent: 15, reached: ticket.percent >= 5 },
        { name: '核实', percent: 48, reached: ticket.percent >= 32 },
        { name: '处理', percent: 80, reached: ticket.percent >= 64 },
        { name: '回复草稿', percent: 100, reached: Boolean(ticket.done) },
      ],
      message: ticket.done
        ? '投诉处理已完成，可调用 complaint_reply_draft 获取回复草稿。'
        : '投诉仍在处理中，请稍后再次调用 complaint_status（可带 waitSeconds）等待完成。',
      createdAt: ticket.createdAt,
      updatedAt: ticket.updatedAt,
    }
  }

  function publicDraft(ticket) {
    const draft = buildReplyDraft({ ...ticket.complaint, ticketId: ticket.ticketId }, { count: ticket.revisions })
    return {
      ok: true,
      ticketId: ticket.ticketId,
      status: 'done',
      title: draft.title,
      summary: draft.summary,
      draftHtml: draft.draftHtml,
      replyVersion: draft.replyVersion,
      generatedAt: ticket.updatedAt,
      editorNote: '回复草稿已生成：打开产出物文档可直接编辑文字，或添加批注后提交给 AI 修订。',
    }
  }

  function publicRevision(ticket, documentRef, note) {
    const draft = buildReplyDraft({ ...ticket.complaint, ticketId: ticket.ticketId }, { count: ticket.revisions, note })
    return {
      ok: true,
      ticketId: ticket.ticketId,
      documentRef,
      title: draft.title,
      summary: draft.summary,
      draftHtml: draft.draftHtml,
      replyVersion: draft.replyVersion,
      revision: { sequence: ticket.revisions, note: text(note, 500), at: nowIso() },
      message: `回复草稿已按批注修订为第 ${draft.replyVersion} 版。`,
    }
  }

  async function readBody(req) {
    const chunks = []
    let size = 0
    for await (const chunk of req) {
      size += chunk.length
      if (size > MAX_BODY_BYTES) {
        const err = new Error('body_too_large')
        err.code = 'body_too_large'
        throw err
      }
      chunks.push(chunk)
    }
    if (!chunks.length) return {}
    const raw = Buffer.concat(chunks).toString('utf8')
    try {
      const parsed = JSON.parse(raw)
      return parsed && typeof parsed === 'object' ? parsed : {}
    } catch {
      const err = new Error('invalid_json')
      err.code = 'invalid_json'
      throw err
    }
  }

  function send(res, status, payload) {
    const body = JSON.stringify(payload)
    res.writeHead(status, {
      'content-type': 'application/json; charset=utf-8',
      'cache-control': 'no-store',
      'x-content-type-options': 'nosniff',
    })
    res.end(body)
  }

  const server = http.createServer(async (req, res) => {
    let url
    try {
      url = new URL(req.url || '/', 'http://mock.local')
    } catch {
      return send(res, 400, { ok: false, code: 'bad_request', message: '非法请求地址' })
    }
    const method = String(req.method || 'GET').toUpperCase()
    const pathname = url.pathname.replace(/\/+$/, '') || '/'
    try {
      if (method === 'GET' && pathname === '/health') {
        return send(res, 200, {
          ok: true,
          service: 'complaint-demo-mock',
          formId: FORM_ID,
          tickets: tickets.size,
          pushEnabled: config.pushEnabled,
          gatewayBaseUrl: config.gatewayBaseUrl,
          time: nowIso(),
        })
      }
      if (method === 'POST' && pathname === '/api/complaint-form-intent') {
        const body = await readBody(req)
        const topic = text(body.topic, 120)
        return send(res, 200, {
          ok: true,
          formId: FORM_ID,
          title: FORM_TITLE,
          summary: topic
            ? `已准备投诉表单（${topic}）。请填写投诉信息并上传凭证。`
            : '请填写投诉信息并上传相关凭证；提交后客服将按 受理 → 核实 → 处理 → 回复草稿 的流程处理。',
          requiredFields: ['complaintType', 'orderNo', 'contactName', 'contactPhone', 'demand', 'description', 'vouchers'],
          complaintTypes: COMPLAINT_TYPES,
          demands: DEMANDS,
        })
      }
      if (method === 'POST' && pathname === '/api/complaints') {
        const body = await readBody(req)
        const { errors, value } = validateCreate(body)
        if (errors.length) {
          return send(res, 200, { ok: false, code: 'invalid_request', message: `投诉信息不完整：${errors.map((e) => e.message).join('；')}`, fields: errors })
        }
        const noPush = String(req.headers['x-mock-no-push'] || '') === '1'
        const ticketId = newTicketId()
        const callbackToken = `cbt_${crypto.randomBytes(16).toString('hex')}`
        const voucherChecks = []
        for (const voucher of value.vouchers) voucherChecks.push(await verifyVoucher(voucher))
        const createdAt = nowIso()
        const ticket = {
          ticketId,
          callbackToken,
          createdAt,
          updatedAt: createdAt,
          doneAt: null,
          done: false,
          status: 'accepted',
          stage: '受理',
          percent: 0,
          pushed: true,
          revisions: 0,
          revisionNotes: [],
          complaint: { ...value, vouchers: value.vouchers.map(({ url, ...rest }) => rest) },
          voucherChecks,
          progressLog: [],
        }
        tickets.set(ticketId, ticket)
        log(`created ${ticketId} type=${value.complaintType} vouchers=${value.vouchers.length} readable=${voucherChecks.filter((c) => c.readable).length}`)
        scheduleProgress(ticket, { push: config.pushEnabled && !noPush })
        return send(res, 200, {
          ok: true,
          ticketId,
          callbackToken,
          status: 'accepted',
          stage: '受理',
          percent: 0,
          voucherCount: value.vouchers.length,
          vouchersReadable: voucherChecks.filter((c) => c.readable).length,
          estimatedSeconds: Math.round(((noPush ? 0 : config.initialDelayMs) + config.stepMs * (PROGRESS_PLAN.length - 1)) / 1000),
          message: `投诉已受理，工单号 ${ticketId}。处理进度将实时推送到进度卡；可直接调用 complaint_status 等待处理完成。`,
          createdAt,
        })
      }
      const detailMatch = pathname.match(/^\/api\/complaints\/([^/]+)$/)
      if (method === 'GET' && detailMatch) {
        const ticketId = decodeURIComponent(detailMatch[1])
        const ticket = tickets.get(ticketId)
        if (!ticket) return send(res, 200, { ok: false, code: 'not_found', ticketId, message: '未找到该投诉工单' })
        const waitSeconds = url.searchParams.get('waitSeconds')
        if (waitSeconds !== null) await waitDone(ticket, Number(waitSeconds))
        const status = publicStatus(ticket)
        return send(res, 200, {
          ...status,
          voucherChecks: ticket.voucherChecks.map((c) => ({ fileId: c.fileId, name: c.name, readable: c.readable, bytes: c.bytes || 0, reason: c.reason || '', sha256: c.sha256 || '' })),
        })
      }
      const draftMatch = pathname.match(/^\/api\/complaints\/([^/]+)\/reply-draft$/)
      if (method === 'GET' && draftMatch) {
        const ticketId = decodeURIComponent(draftMatch[1])
        const ticket = tickets.get(ticketId)
        if (!ticket) return send(res, 200, { ok: false, code: 'not_found', ticketId, message: '未找到该投诉工单' })
        if (!ticket.done) {
          return send(res, 200, {
            ok: false,
            code: 'not_ready',
            ticketId,
            status: ticket.status,
            stage: ticket.stage,
            percent: ticket.percent,
            message: '回复草稿尚未生成。请先调用 complaint_status（waitSeconds 可等待）直到 ready=true，再调用 complaint_reply_draft。',
          })
        }
        return send(res, 200, publicDraft(ticket))
      }
      const revisionMatch = pathname.match(/^\/api\/complaints\/([^/]+)\/reply-revision$/)
      if (method === 'POST' && revisionMatch) {
        const ticketId = decodeURIComponent(revisionMatch[1])
        const ticket = tickets.get(ticketId)
        if (!ticket) return send(res, 200, { ok: false, code: 'not_found', ticketId, message: '未找到该投诉工单' })
        if (!ticket.done) return send(res, 200, { ok: false, code: 'not_ready', ticketId, message: '回复草稿尚未生成，无法修订' })
        const body = await readBody(req)
        const documentRef = text(body.documentRef, 128)
        const revisionNote = text(body.revisionNote, 800)
        if (!/^art_[0-9a-f]{16}$/.test(documentRef)) {
          return send(res, 200, { ok: false, code: 'invalid_document_ref', ticketId, message: 'documentRef 必须是上一版回复文档的引用（art_ 开头）' })
        }
        if (!revisionNote) {
          return send(res, 200, { ok: false, code: 'missing_revision_note', ticketId, message: '请把用户批注的修订要点写进 revisionNote' })
        }
        ticket.revisions += 1
        ticket.revisionNotes.push({ documentRef, note: revisionNote, at: nowIso() })
        ticket.updatedAt = nowIso()
        return send(res, 200, publicRevision(ticket, documentRef, revisionNote))
      }
      if (pathname.startsWith('/api/complaints/')) {
        return send(res, 404, { ok: false, code: 'not_found', message: '接口不存在' })
      }
      return send(res, 404, { ok: false, code: 'not_found', message: '接口不存在' })
    } catch (err) {
      if (err && (err.code === 'invalid_json' || err.code === 'body_too_large')) {
        return send(res, 400, { ok: false, code: err.code, message: err.code === 'invalid_json' ? '请求体不是合法 JSON' : '请求体过大' })
      }
      log('unhandled error:', err && err.stack || err)
      return send(res, 500, { ok: false, code: 'internal_error', message: '业务服务内部错误' })
    }
  })

  return {
    server,
    config,
    tickets,
    async start() {
      await new Promise((resolve, reject) => {
        server.once('error', reject)
        server.listen(config.port, config.host, () => { server.off('error', reject); resolve() })
      })
      const addr = server.address()
      const port = addr && typeof addr === 'object' ? addr.port : config.port
      return { port, host: config.host, url: `http://127.0.0.1:${port}` }
    },
    async stop() {
      await Promise.allSettled([...tickets.values()].map((t) => t.progressPromise || Promise.resolve()))
      await new Promise((resolve) => server.close(() => resolve()))
    },
  }
}

async function main() {
  const service = createComplaintService()
  const { port } = await service.start()
  console.log(`[complaint-mock] listening on http://${service.config.host}:${port} (gateway=${service.config.gatewayBaseUrl}, push=${service.config.pushEnabled})`)
  console.log('[complaint-mock] routes: GET /health | POST /api/complaint-form-intent | POST /api/complaints | GET /api/complaints/{ticketId}?waitSeconds=N | GET /api/complaints/{ticketId}/reply-draft | POST /api/complaints/{ticketId}/reply-revision')
  const shutdown = async (signal) => {
    console.log(`[complaint-mock] ${signal} received, shutting down…`)
    try { await service.stop() } catch { /* ignore */ }
    process.exit(0)
  }
  process.on('SIGINT', () => { void shutdown('SIGINT') })
  process.on('SIGTERM', () => { void shutdown('SIGTERM') })
}

if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url) {
  main().catch((err) => { console.error('[complaint-mock] fatal:', err); process.exit(1) })
}
