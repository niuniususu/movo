#!/usr/bin/env node
// 海报业务 · 本地 mock 业务服务（T-0099 / t13；宿主机端口 17893）
//
// 「业务接口不感知 UI」的示例：所有响应都是业务 JSON，永远没有 __movo_ui；
// 由业务 Agent 版本里的 uiBindings 映射出 open_form / job / custom.posterResult。
// 不 import 任何 MOVO 平台代码，也不需要 DSH 插件。
//
// 启动：node scripts/poster-demo/mock-service.mjs
// 环境变量：
//   PORT                        监听端口，默认 17893
//   HOST                        监听地址，默认 0.0.0.0
//   MOVO_GATEWAY_URL            进度推送网关，默认 http://localhost:3000
//   MOVO_JOB_PUSH               1=真实推送进度（默认）；0=不推送、立即完成
//   MOVO_PUSH_INITIAL_DELAY_MS  生成后首次推送前的等待（等 job 在 MOVO 注册），默认 1800
//   MOVO_PUSH_STEP_MS           相邻推送间隔，默认 650（8 次推送约 6.4s）
//   MOVO_PUSH_MAX_ATTEMPTS      404/网络错误时的最大重试次数，默认 15
//   MOVO_PUSH_RETRY_MS          重试间隔，默认 500
//
// 路由：
//   GET  /health
//   POST /api/poster/prepare                  读取方案要点 → 海报结构化信息 + 模板列表（打开确认抽屉前的业务意图）
//   POST /api/poster/generate                 创建生成任务 → {ok, ticketId, callbackToken, jobTitle, ...}
//   GET  /api/poster/status/{ticketId}?waitSeconds=N   任务状态（0–25 长轮询）
//   POST /api/poster/edit                     取生成结果（不带 instruction）或按修改指令出修改版（带 instruction / templateId / 字段覆盖）
// 进度推送：POST {MOVO_GATEWAY_URL}/askai-api/api/jobs/{ticketId}/progress  Header: x-movo-job-token: <callbackToken>
//
// 仅测试用：请求头 x-mock-no-push: 1 → 本次生成跳过真实推送并立即完成（setup.mjs 冒烟用；工具调用不会带这个头）。
import http from 'node:http'
import crypto from 'node:crypto'
import { pathToFileURL } from 'node:url'

export const TEMPLATES = [
  { id: 'tpl-aurora', name: '星云极光', mood: '科技 · 发布会', description: '深蓝紫渐变 + 光晕，适合新品发布与科技活动', recommended: true },
  { id: 'tpl-editorial', name: '白纸编辑', mood: '极简 · 品牌', description: '米白纸感 + 大字号标题，信息清晰克制', recommended: false },
  { id: 'tpl-festival', name: '暖阳市集', mood: '活泼 · 市集', description: '橙黄暖色 + 圆形装饰，适合市集与快闪活动', recommended: false },
]
export const TEMPLATE_IDS = TEMPLATES.map((t) => t.id)
export const DEFAULT_SIZE = '1080×1440 px（3:4 竖版）'
export const DEFAULT_TONE = '科技蓝 × 暖橙点缀'
export const JOB_TITLE = '海报生成进度'
export const RESULT_TITLE = '海报生成结果'
export const MAX_BODY_BYTES = 256 * 1024
const TICKET_RE = /^pst-\d{8}-[A-F0-9]{8}$/

/** 8 次进度推送：排队 → 排版 → 渲染 → 质检 → 完成（100，done）。 */
export const PROGRESS_PLAN = [
  { percent: 6, status: 'running', stage: '排队中，准备渲染资源', code: 'queued' },
  { percent: 20, status: 'running', stage: '排版文字与装饰元素', code: 'layout' },
  { percent: 36, status: 'running', stage: '排版文字与装饰元素', code: 'layout' },
  { percent: 52, status: 'running', stage: '渲染主视觉', code: 'render' },
  { percent: 68, status: 'running', stage: '渲染高清海报', code: 'render' },
  { percent: 84, status: 'running', stage: '渲染高清海报', code: 'render' },
  { percent: 94, status: 'running', stage: '质检与导出', code: 'export' },
  { percent: 100, status: 'done', stage: '已完成', code: 'done' },
]

function nowIso() { return new Date().toISOString() }
function sleep(ms) { return new Promise((resolve) => setTimeout(resolve, Math.max(0, Number(ms) || 0))) }
function text(value, max) { return String(value == null ? '' : value).trim().slice(0, max) }

function xml(value) {
  return String(value == null ? '' : value)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&apos;')
}

function wrap(textValue, perLine, maxLines) {
  const chars = Array.from(String(textValue || ''))
  const lines = []
  for (let i = 0; i < chars.length && lines.length < maxLines; i += perLine) lines.push(chars.slice(i, i + perLine).join(''))
  return lines
}

/** 深检 __movo_ui 键（仅用于自检/setup 冒烟断言）。 */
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

export function templateById(id) {
  return TEMPLATES.find((t) => t.id === id) || null
}

/** 把用户可能传的模板关键字（中文名 / id / 风格词）解析成模板 id。 */
export function detectTemplateId(instruction) {
  const s = String(instruction || '')
  if (!s) return ''
  for (const t of TEMPLATES) if (s.includes(t.id) || s.includes(t.name)) return t.id
  if (/极光|科技|蓝紫|深蓝|光晕|发布会/.test(s)) return 'tpl-aurora'
  if (/白纸|极简|米白|编辑|留白|克制/.test(s)) return 'tpl-editorial'
  if (/暖阳|市集|橙黄|活泼|快闪|橙色|暖色/.test(s)) return 'tpl-festival'
  return ''
}

/**
 * 从方案文本/字段里做简单抽取（mock 语义：关键词 + 行首标记，不是真实 NLP）。
 * 显式字段优先；没给的字段尽量从 brief 里找；仍缺的用安全默认值。
 */
export function extractPosterBrief(input = {}) {
  const brief = text(input.brief, 8000)
  const lines = brief.split(/\r?\n/).map((l) => l.trim()).filter(Boolean)
  const used = []

  function field(explicit, name, max) {
    const v = text(explicit, max)
    if (v) used.push(name)
    return v
  }
  function lineAfter(labelRe) {
    for (const line of lines) {
      const m = line.match(labelRe)
      if (m && m[1] && m[1].trim()) return m[1].trim()
    }
    return ''
  }

  let eventName = field(input.eventName, 'eventName', 60)
  if (!eventName) {
    eventName = lineAfter(/^(?:活动名称|活动主题|主题|名称|项目名称|发布会主题)\s*[：:]\s*(.+)$/)
    if (eventName) used.push('eventName:brief')
  }
  if (!eventName) {
    for (const line of lines) {
      if (/(发布会|大会|峰会|论坛|音乐节|市集|沙龙|展览|分享会)/.test(line) && line.length <= 48 && !/^[-•·*]/.test(line)) {
        eventName = line.replace(/^(?:活动名称|主题)\s*[：:]\s*/, '').trim()
        used.push('eventName:brief')
        break
      }
    }
  }
  if (!eventName) {
    const m = brief.match(/[《「“"]([^》」”"]{2,30})[》」”"]/)
    if (m) { eventName = m[1].trim(); used.push('eventName:brief') }
  }

  let date = field(input.date, 'date', 60)
  if (!date) {
    const m = brief.match(/(\d{4}\s*[年\-/.]\s*\d{1,2}\s*[月\-/.]\s*\d{1,2}\s*日?(?:\s*(?:上午|下午|晚上)?\s*\d{1,2}\s*[:：]\s*\d{2})?)/)
    if (m) { date = m[1].replace(/\s+/g, ' ').replace(/\s*年\s*/g, '-').replace(/\s*月\s*/g, '-').replace(/\s*日\s*/g, ' ').trim(); used.push('date:brief') }
  }

  let venue = field(input.venue, 'venue', 80)
  if (!venue) {
    venue = lineAfter(/^(?:活动地点|地点|地址|场地|举办地点|会场)\s*[：:]\s*(.+)$/)
    if (venue) used.push('venue:brief')
  }
  if (!venue) {
    const m = brief.match(/(?:在|于|地点[：:]?\s*)([^\n，。；、]{2,30}?(?:艺术中心|会展中心|中心|酒店|大厦|园区|广场|剧院|音乐厅|美术馆|厅)[^\n，。；、]{0,12})/)
    if (m) { venue = m[1].trim(); used.push('venue:brief') }
  }

  let size = field(input.size, 'size', 60)
  if (!size) {
    const m = brief.match(/(?:尺寸|规格)\s*[：:]\s*([^\n]+)/)
    if (m) { size = m[1].trim(); used.push('size:brief') }
  }
  if (!size) size = DEFAULT_SIZE

  let tone = field(input.tone, 'tone', 60)
  if (!tone) {
    const m = brief.match(/(?:风格基调|基调|风格|色调)\s*[：:]\s*([^\n]+)/)
    if (m) { tone = m[1].trim(); used.push('tone:brief') }
  }
  if (!tone) tone = DEFAULT_TONE

  let highlights = Array.isArray(input.highlights)
    ? input.highlights.map((h) => text(h, 80)).filter(Boolean).slice(0, 4)
    : (text(input.highlights, 300) ? text(input.highlights, 300).split(/[、;；\n]/).map((s) => s.trim()).filter(Boolean).slice(0, 4) : [])
  if (highlights.length) used.push('highlights')
  if (!highlights.length) {
    // 亮点：[...] 之后的行；或 "亮点：a、b、c"
    const inline = brief.match(/(?:活动亮点|亮点|精彩看点)[ \t]*[：:][ \t]*([^\n]+)/)
    if (inline) {
      highlights = inline[1].split(/[、,，;；]/).map((s) => s.trim()).filter(Boolean).slice(0, 4)
    }
    if (!highlights.length) {
      const idx = lines.findIndex((l) => /^(?:活动亮点|亮点|精彩看点)\s*[：:]?\s*$/.test(l))
      if (idx >= 0) {
        for (let i = idx + 1; i < lines.length && highlights.length < 4; i += 1) {
          const m = lines[i].match(/^[-•·*]\s*(.+)$/)
          if (m) highlights.push(m[1].trim().slice(0, 80))
          else if (/^(?:活动时间|时间|地点|活动地点|地址|主题|活动名称)/.test(lines[i])) break
        }
      }
    }
    if (!highlights.length) {
      for (const line of lines) {
        const m = line.match(/^[-•·*]\s*(.+)$/)
        if (m && highlights.length < 4) highlights.push(m[1].trim().slice(0, 80))
      }
    }
    if (highlights.length) used.push('highlights:brief')
  }

  const explicitTemplate = text(input.templateId, 40)
  let templateId = TEMPLATE_IDS.includes(explicitTemplate) ? explicitTemplate : ''
  if (templateId) used.push('templateId')
  if (!templateId) templateId = detectTemplateId(`${eventName} ${tone} ${brief.slice(0, 400)}`) || (TEMPLATES.find((t) => t.recommended) || TEMPLATES[0]).id

  return {
    parsed: {
      eventName: eventName || '新品发布活动',
      date,
      venue,
      size,
      tone,
      highlights,
      templateId,
      notes: text(input.notes, 2000),
    },
    used,
    missing: ['date', 'venue'].filter((k) => !(k === 'date' ? date : venue)),
    briefChars: brief.length,
    fileName: text(input.fileName, 200),
  }
}

/** 生成海报 SVG（1080×1440，自包含样式，无外链）。version>1 或 variant>1 时画面有可见差异。 */
export function buildPosterSvg({ templateId, fields, version = 1, variant = 1 }) {
  const f = fields || {}
  const titleLines = wrap(f.eventName || '活动海报', 8, 3)
  const titleSvg = titleLines.map((line, i) => `<text x="540" y="${470 + i * 104}" text-anchor="middle" class="title">${xml(line)}</text>`).join('')
  const highlights = (Array.isArray(f.highlights) ? f.highlights : []).slice(0, 3)
  const pills = highlights.map((h, i) => {
    const y = 830 + i * 86
    return `<rect x="150" y="${y}" width="780" height="64" rx="32" class="pill"/><text x="540" y="${y + 42}" text-anchor="middle" class="pillText">${xml(h)}</text>`
  }).join('')
  const palettes = {
    'tpl-aurora': {
      defs: '<linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#0a1640"/><stop offset="0.55" stop-color="#2a1a6b"/><stop offset="1" stop-color="#0b2a5c"/></linearGradient><radialGradient id="glow" cx="0.5" cy="0.5" r="0.5"><stop offset="0" stop-color="#ffb347" stop-opacity="0.55"/><stop offset="1" stop-color="#ffb347" stop-opacity="0"/></radialGradient>',
      bg: `<rect width="1080" height="1440" fill="url(#bg)"/><circle cx="${940 - (variant - 1) * 40}" cy="150" r="420" fill="url(#glow)"/><circle cx="80" cy="1300" r="360" fill="url(#glow)" opacity="0.55"/><circle cx="860" cy="1180" r="190" fill="none" stroke="#7f8cff" stroke-opacity="0.35" stroke-width="2"/>`,
      css: '.kicker{fill:#ffc670;font:600 34px "Microsoft YaHei","PingFang SC",sans-serif;letter-spacing:10px}.title{fill:#ffffff;font:700 96px "Microsoft YaHei","PingFang SC",sans-serif}.meta{fill:#d8dcff;font:400 38px "Microsoft YaHei","PingFang SC",sans-serif}.pill{fill:#ffffff;fill-opacity:0.1;stroke:#ffc670;stroke-width:2}.pillText{fill:#ffe3b0;font:500 30px "Microsoft YaHei","PingFang SC",sans-serif}.foot{fill:#9aa4d8;font:400 24px "Microsoft YaHei","PingFang SC",sans-serif}.badge{fill:#ffb347;font:700 28px "Microsoft YaHei","PingFang SC",sans-serif}',
    },
    'tpl-editorial': {
      defs: '',
      bg: `<rect width="1080" height="1440" fill="#f4efe4"/><rect x="90" y="90" width="900" height="1260" fill="none" stroke="#1b1b1b" stroke-width="3"/><rect x="150" y="600" width="${230 + (variant - 1) * 24}" height="16" fill="#c0392b"/>`,
      css: '.kicker{fill:#c0392b;font:700 30px "Microsoft YaHei","PingFang SC",sans-serif;letter-spacing:8px}.title{fill:#171717;font:700 92px "Microsoft YaHei","PingFang SC",sans-serif}.meta{fill:#333333;font:400 38px "Microsoft YaHei","PingFang SC",sans-serif}.pill{fill:none;stroke:#1b1b1b;stroke-width:2}.pillText{fill:#171717;font:500 30px "Microsoft YaHei","PingFang SC",sans-serif}.foot{fill:#8a8375;font:400 24px "Microsoft YaHei","PingFang SC",sans-serif}.badge{fill:#c0392b;font:700 28px "Microsoft YaHei","PingFang SC",sans-serif}',
    },
    'tpl-festival': {
      defs: '<linearGradient id="bg" x1="0" y1="0" x2="0.8" y2="1"><stop offset="0" stop-color="#ff8f3f"/><stop offset="1" stop-color="#ffd76e"/></linearGradient>',
      bg: `<rect width="1080" height="1440" fill="url(#bg)"/><circle cx="${120 + (variant - 1) * 30}" cy="180" r="150" fill="#fff3c4" fill-opacity="0.55"/><circle cx="960" cy="1260" r="230" fill="#ff6a2b" fill-opacity="0.28"/><circle cx="930" cy="240" r="70" fill="#fffbee" fill-opacity="0.8"/>`,
      css: '.kicker{fill:#5a1c0c;font:700 34px "Microsoft YaHei","PingFang SC",sans-serif;letter-spacing:8px}.title{fill:#431507;font:800 96px "Microsoft YaHei","PingFang SC",sans-serif}.meta{fill:#5a1c0c;font:400 38px "Microsoft YaHei","PingFang SC",sans-serif}.pill{fill:#fff7e6;fill-opacity:0.72;stroke:#7a2f12;stroke-width:2}.pillText{fill:#5a1c0c;font:500 30px "Microsoft YaHei","PingFang SC",sans-serif}.foot{fill:#7a3a1a;font:400 24px "Microsoft YaHei","PingFang SC",sans-serif}.badge{fill:#7a2f12;font:700 28px "Microsoft YaHei","PingFang SC",sans-serif}',
    },
  }
  const p = palettes[templateId] || palettes['tpl-aurora']
  const template = templateById(templateId) || { name: '海报' }
  const stamp = `v${version}${variant > 1 ? ` · 第 ${variant} 张` : ''}`
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="1440" viewBox="0 0 1080 1440"><defs>${p.defs}<style>${p.css} text{font-family:"Microsoft YaHei","PingFang SC",sans-serif}</style></defs><rect width="1080" height="1440" fill="#f4efe4"/>${p.bg}<text x="540" y="150" text-anchor="middle" class="kicker">${xml(template.name)} · MOCK PREVIEW</text><text x="540" y="330" text-anchor="middle" class="meta">${xml(f.date || '时间待定')}</text>${titleSvg}<text x="540" y="770" text-anchor="middle" class="meta">${xml(f.venue || '地点待定')}</text>${pills}<text x="540" y="1300" text-anchor="middle" class="foot">${xml(f.size || DEFAULT_SIZE)} · ${xml(f.tone || DEFAULT_TONE)}</text><text x="540" y="1344" text-anchor="middle" class="badge">${xml(stamp)}</text><text x="540" y="1386" text-anchor="middle" class="foot">示例预览 · 由 mock 业务服务生成，非真实出图</text></svg>`
  return { svg, width: 1080, height: 1440 }
}

function dataUrlOf(svg) {
  return 'data:image/svg+xml;base64,' + Buffer.from(svg, 'utf8').toString('base64')
}

function safeFileName(eventName, version) {
  const base = String(eventName || '活动海报').replace(/[\\/:*?"<>|\r\n]+/g, ' ').trim().slice(0, 40) || '活动海报'
  return `${base}-海报-v${version}.svg`
}

/** 从修改指令里解析文案覆盖（mock 语义；只认常见说法）。 */
export function parseRevisionInstruction(instruction) {
  const s = text(instruction, 800)
  const out = {}
  if (!s) return out
  const patterns = {
    eventName: /(?:活动名称|标题|主标题|主题|活动主题|名字)(?:改为|改成|换成|换为|修改为|更新为|写成)[：:\s]*[「“"'《]?([^」”"'》\n，。；;]{1,40})/,
    date: /(?:活动时间|时间|日期)(?:改为|改成|换成|换为|修改为|更新为)[：:\s]*([^\n，。；;]{2,40})/,
    venue: /(?:活动地点|地点|场地|地址)(?:改为|改成|换成|换为|修改为|更新为)[：:\s]*([^\n，。；;]{2,40})/,
    size: /(?:尺寸|规格)(?:改为|改成|换成|换为|修改为)[：:\s]*([^\n，。；;]{2,40})/,
    tone: /(?:基调|风格|色调)(?:改为|改成|换成|换为|修改为)[：:\s]*([^\n，。；;]{2,40})/,
  }
  for (const [key, re] of Object.entries(patterns)) {
    const m = s.match(re)
    if (m && m[1]) out[key] = m[1].trim().replace(/^[「“"'《]|[」”"'》]$/g, '')
  }
  const hl = s.match(/(?:亮点|看点)(?:改为|改成|换成|换为|修改为)[：:\s]*([^\n]{2,120})/)
  if (hl && hl[1]) out.highlights = hl[1].split(/[、,，;；]/).map((x) => x.trim()).filter(Boolean).slice(0, 4)
  return out
}

/**
 * 创建海报 mock 业务服务。options 全部可选：port, host, gatewayBaseUrl, pushEnabled, initialDelayMs, stepMs,
 * pushMaxAttempts, pushRetryMs, fetchImpl, quiet。
 */
export function createPosterService(options = {}) {
  const env = process.env
  const config = {
    port: options.port ?? Number(env.PORT || 17893),
    host: options.host ?? env.HOST ?? '0.0.0.0',
    gatewayBaseUrl: String(options.gatewayBaseUrl ?? env.MOVO_GATEWAY_URL ?? 'http://localhost:3000').replace(/\/+$/, ''),
    pushEnabled: options.pushEnabled ?? env.MOVO_JOB_PUSH !== '0',
    initialDelayMs: options.initialDelayMs ?? Number(env.MOVO_PUSH_INITIAL_DELAY_MS || 1800),
    stepMs: options.stepMs ?? Number(env.MOVO_PUSH_STEP_MS || 650),
    pushMaxAttempts: options.pushMaxAttempts ?? Number(env.MOVO_PUSH_MAX_ATTEMPTS || 15),
    pushRetryMs: options.pushRetryMs ?? Number(env.MOVO_PUSH_RETRY_MS || 500),
    fetchImpl: options.fetchImpl || globalThis.fetch,
    quiet: options.quiet ?? false,
  }
  const log = (...args) => { if (!config.quiet) console.log('[poster-mock]', ...args) }
  const posters = new Map() // ticketId -> poster record
  let seq = 0

  function newTicketId() {
    const d = new Date()
    const stamp = `${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, '0')}${String(d.getDate()).padStart(2, '0')}`
    for (let i = 0; i < 20; i += 1) {
      const id = `pst-${stamp}-${crypto.randomBytes(4).toString('hex').toUpperCase()}`
      if (!posters.has(id)) return id
    }
    return `pst-${stamp}-${crypto.randomBytes(6).toString('hex').toUpperCase().slice(0, 8)}`
  }

  function buildVersion(poster, { templateId, fields, instruction }) {
    const version = (poster.versions[poster.versions.length - 1]?.version || 0) + 1
    const built = buildPosterSvg({ templateId, fields, version, variant: poster.variant })
    const imageUrl = dataUrlOf(built.svg)
    return {
      version,
      templateId,
      templateName: (templateById(templateId) || { name: '海报' }).name,
      fields: { ...fields },
      variant: poster.variant,
      imageUrl,
      width: built.width,
      height: built.height,
      downloadName: safeFileName(fields.eventName, version),
      instruction: instruction || '',
      createdAt: nowIso(),
    }
  }

  function resultPayload(poster, version, { mode, message }) {
    return {
      ok: true,
      mode,
      ticketId: poster.ticketId,
      posterId: poster.posterId,
      title: RESULT_TITLE,
      summary: `${version.fields.eventName} · ${version.templateName} · 第 ${version.version} 版${version.instruction ? `（已按修改要求调整：${version.instruction.slice(0, 40)}）` : ''}`,
      version: version.version,
      variant: version.variant,
      templateId: version.templateId,
      templateName: version.templateName,
      imageUrl: version.imageUrl,
      width: version.width,
      height: version.height,
      downloadName: version.downloadName,
      fileName: version.downloadName,
      instruction: version.instruction || '',
      fields: version.fields,
      message,
      createdAt: version.createdAt,
    }
  }

  async function pushProgress(poster, step) {
    const jobId = poster.ticketId
    const url = `${config.gatewayBaseUrl}/askai-api/api/jobs/${encodeURIComponent(jobId)}/progress`
    const template = templateById(poster.templateId) || { name: '海报' }
    const payload = {
      status: step.status,
      percent: step.percent,
      stage: step.stage,
      title: JOB_TITLE,
      detail: {
        code: step.code,
        posterId: poster.posterId,
        ticketId: jobId,
        templateId: poster.templateId,
        templateName: template.name,
        variant: poster.variant,
        mock: true,
      },
    }
    if (step.status === 'done') {
      const planned = poster.versions[poster.versions.length - 1]
      if (planned) {
        payload.imageUrl = planned.imageUrl
        payload.detail = { ...payload.detail, width: planned.width, height: planned.height, downloadName: planned.downloadName, version: planned.version }
      }
    }
    const maxAttempts = Math.max(1, Number(config.pushMaxAttempts) || 1)
    for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
      try {
        const res = await config.fetchImpl(url, {
          method: 'POST',
          headers: { 'content-type': 'application/json', 'x-movo-job-token': poster.callbackToken },
          body: JSON.stringify(payload),
        })
        let bodyText = ''
        try { bodyText = await res.text() } catch { /* ignore */ }
        if (res.ok) return { percent: step.percent, stage: step.stage, status: step.status, ok: true, httpStatus: res.status, attempts: attempt, at: nowIso() }
        if (res.status !== 404 && res.status < 500) {
          return { percent: step.percent, stage: step.stage, status: step.status, ok: false, httpStatus: res.status, attempts: attempt, error: bodyText.slice(0, 200), at: nowIso() }
        }
        if (attempt === maxAttempts) {
          return { percent: step.percent, stage: step.stage, status: step.status, ok: false, httpStatus: res.status, attempts: attempt, error: bodyText.slice(0, 200), at: nowIso() }
        }
      } catch (err) {
        if (attempt === maxAttempts) {
          return { percent: step.percent, stage: step.stage, status: step.status, ok: false, httpStatus: 0, attempts: attempt, error: String((err && err.message) || err).slice(0, 200), at: nowIso() }
        }
      }
      await sleep(config.pushRetryMs)
    }
    return { percent: step.percent, stage: step.stage, status: step.status, ok: false, httpStatus: 0, attempts: maxAttempts, error: 'push failed', at: nowIso() }
  }

  function finalize(poster) {
    poster.done = true
    poster.doneAt = nowIso()
    poster.status = 'done'
    poster.percent = 100
    poster.stage = '已完成'
    poster.updatedAt = poster.doneAt
  }

  function scheduleProgress(poster, { push }) {
    const run = async () => {
      try {
        // 版本 1 的图在任务开始时就算好（进度到 100 时一起交付）。
        poster.versions.push(buildVersion(poster, { templateId: poster.templateId, fields: poster.fields, instruction: '' }))
        if (!push) {
          for (const step of PROGRESS_PLAN) applyStep(poster, step)
          finalize(poster)
          return
        }
        await sleep(config.initialDelayMs)
        for (let i = 0; i < PROGRESS_PLAN.length; i += 1) {
          const step = PROGRESS_PLAN[i]
          if (i > 0) await sleep(config.stepMs)
          applyStep(poster, step)
          const record = await pushProgress(poster, step)
          poster.progressLog.push(record)
          if (!record.ok) {
            log(`progress push failed for ${poster.ticketId} @${step.percent}%: HTTP ${record.httpStatus} ${record.error || ''}`)
            if (record.httpStatus === 403) break
          }
          if (step.status === 'done' && record.ok) {
            finalize(poster)
            return
          }
        }
        if (!poster.done) {
          // 推送失败也要让业务闭环（结果可被 poster_edit 取到），记录里仍有 ok 版本。
          poster.pushIncomplete = true
          finalize(poster)
          log(`progress for ${poster.ticketId} finished without a confirmed 100% push`)
        }
      } catch (err) {
        poster.error = String((err && err.stack) || err).slice(0, 500)
        poster.status = 'failed'
        poster.done = true
        poster.doneAt = nowIso()
        log(`progress scheduler crashed for ${poster.ticketId}:`, poster.error)
      }
    }
    poster.progressPromise = run()
    return poster.progressPromise
  }

  function applyStep(poster, step) {
    poster.percent = step.percent
    poster.stage = step.stage
    poster.status = step.status === 'done' ? 'done' : 'rendering'
    poster.updatedAt = nowIso()
  }

  async function waitDone(poster, waitSeconds) {
    const bounded = Math.max(0, Math.min(25, Number(waitSeconds) || 0))
    const deadline = Date.now() + bounded * 1000
    while (!poster.done && Date.now() < deadline) await sleep(50)
    return poster.done
  }

  function publicStatus(poster) {
    return {
      ok: true,
      ticketId: poster.ticketId,
      posterId: poster.posterId,
      status: poster.done ? 'done' : 'processing',
      stage: poster.stage,
      percent: poster.percent,
      ready: Boolean(poster.done),
      imageReady: Boolean(poster.done && poster.versions.length),
      version: poster.versions.length ? poster.versions[poster.versions.length - 1].version : 0,
      variant: poster.variant,
      templateId: poster.templateId,
      templateName: (templateById(poster.templateId) || { name: '海报' }).name,
      message: poster.done ? '海报已生成，可调用 poster_edit 取结果或出修改版。' : '海报仍在生成中，请稍后再查询。',
      createdAt: poster.createdAt,
      updatedAt: poster.updatedAt,
    }
  }

  async function readBody(req) {
    const chunks = []
    let size = 0
    for await (const chunk of req) {
      size += chunk.length
      if (size > MAX_BODY_BYTES) { const err = new Error('body_too_large'); err.code = 'body_too_large'; throw err }
      chunks.push(chunk)
    }
    if (!chunks.length) return {}
    let parsed
    try { parsed = JSON.parse(Buffer.concat(chunks).toString('utf8')) } catch { const err = new Error('invalid_json'); err.code = 'invalid_json'; throw err }
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : {}
  }

  function send(res, status, payload) {
    res.writeHead(status, { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store', 'x-content-type-options': 'nosniff' })
    res.end(JSON.stringify(payload))
  }

  function validateGenerate(body) {
    const errors = []
    const b = body && typeof body === 'object' ? body : {}
    const eventName = text(b.eventName, 60)
    if (!eventName) errors.push({ field: 'eventName', message: '缺少活动名称' })
    const templateId = text(b.templateId, 40)
    if (!TEMPLATE_IDS.includes(templateId)) errors.push({ field: 'templateId', message: `模板需为：${TEMPLATE_IDS.join(' / ')}` })
    const variantRaw = Number(b.variant)
    const variant = Number.isFinite(variantRaw) && variantRaw >= 1 ? Math.min(99, Math.floor(variantRaw)) : 1
    const highlights = Array.isArray(b.highlights) ? b.highlights.map((h) => text(h, 80)).filter(Boolean).slice(0, 4)
      : (text(b.highlights, 300) ? text(b.highlights, 300).split(/[、,，;；\n]/).map((s) => s.trim()).filter(Boolean).slice(0, 4) : [])
    return {
      errors,
      value: {
        eventName, templateId, variant,
        date: text(b.date, 60), venue: text(b.venue, 80), size: text(b.size, 60) || DEFAULT_SIZE, tone: text(b.tone, 60) || DEFAULT_TONE,
        highlights, notes: text(b.notes, 2000), posterId: text(b.posterId, 128),
      },
    }
  }

  const server = http.createServer(async (req, res) => {
    let url
    try { url = new URL(req.url || '/', 'http://mock.local') } catch { return send(res, 400, { ok: false, code: 'bad_request', message: '非法请求地址' }) }
    const method = String(req.method || 'GET').toUpperCase()
    const pathname = url.pathname.replace(/\/+$/, '') || '/'
    try {
      if (method === 'GET' && pathname === '/health') {
        return send(res, 200, { ok: true, service: 'poster-demo-mock', port: config.port, templates: TEMPLATE_IDS, jobs: posters.size, pushEnabled: config.pushEnabled, gatewayBaseUrl: config.gatewayBaseUrl, time: nowIso() })
      }

      if (method === 'POST' && pathname === '/api/poster/prepare') {
        const body = await readBody(req)
        const extracted = extractPosterBrief(body)
        const posterId = `pstn_${crypto.randomBytes(5).toString('hex')}`
        const formData = {
          parsed: extracted.parsed,
          templates: TEMPLATES.map((t) => ({ ...t })),
          notes: extracted.parsed.notes || '',
          source: { fileName: extracted.fileName, briefChars: extracted.briefChars, used: extracted.used },
        }
        return send(res, 200, {
          ok: true,
          posterId,
          title: '确认海报信息',
          subtitle: '解析已完成，请核对下面的字段并选择一个模板。',
          mode: 'prepared',
          parsed: extracted.parsed,
          templates: TEMPLATES.map((t) => ({ ...t })),
          formData,
          missing: extracted.missing,
          source: formData.source,
          message: extracted.missing.length
            ? `海报信息已整理，还有 ${extracted.missing.length} 项（${extracted.missing.join('、')}）可在确认抽屉里补充。`
            : '海报信息已整理，请用户在右侧确认抽屉里核对字段并选择模板。',
        })
      }

      if (method === 'POST' && pathname === '/api/poster/generate') {
        const body = await readBody(req)
        const { errors, value } = validateGenerate(body)
        if (errors.length) return send(res, 200, { ok: false, code: 'invalid_request', message: `生成参数不完整：${errors.map((e) => e.message).join('；')}`, fields: errors })
        const noPush = String(req.headers['x-mock-no-push'] || '') === '1'
        const ticketId = newTicketId()
        const callbackToken = `cbt_${crypto.randomBytes(16).toString('hex')}`
        const createdAt = nowIso()
        seq += 1
        const poster = {
          ticketId,
          posterId: value.posterId || `pstn_${crypto.randomBytes(5).toString('hex')}`,
          callbackToken,
          createdAt, updatedAt: createdAt, doneAt: null, done: false,
          status: 'queued', stage: '排队中，准备渲染资源', percent: 0,
          fields: { eventName: value.eventName, date: value.date, venue: value.venue, size: value.size, tone: value.tone, highlights: value.highlights, notes: value.notes },
          templateId: value.templateId, variant: value.variant, seq,
          versions: [], progressLog: [], pushIncomplete: false,
        }
        posters.set(ticketId, poster)
        log(`generate ${ticketId} template=${value.templateId} variant=${value.variant} event=${value.eventName}`)
        scheduleProgress(poster, { push: config.pushEnabled && !noPush })
        return send(res, 200, {
          ok: true,
          ticketId,
          posterId: poster.posterId,
          callbackToken,
          jobTitle: JOB_TITLE,
          title: '海报生成中',
          status: 'queued',
          stage: poster.stage,
          percent: 0,
          templateId: value.templateId,
          templateName: (templateById(value.templateId) || { name: '海报' }).name,
          variant: value.variant,
          estimatedSeconds: Math.round(((noPush ? 0 : config.initialDelayMs) + config.stepMs * (PROGRESS_PLAN.length - 1)) / 1000),
          message: `海报生成任务已创建（${ticketId}）。进度会实时更新在进度卡上；生成完成后请调用 poster_edit(ticketId) 取结果。`,
          createdAt,
        })
      }

      const statusMatch = pathname.match(/^\/api\/poster\/status\/([^/]+)$/)
      if (method === 'GET' && statusMatch) {
        const ticketId = decodeURIComponent(statusMatch[1])
        const poster = posters.get(ticketId)
        if (!poster) return send(res, 200, { ok: false, code: 'not_found', ticketId, message: '未找到该海报任务' })
        const waitSeconds = url.searchParams.get('waitSeconds')
        if (waitSeconds !== null) await waitDone(poster, Number(waitSeconds))
        return send(res, 200, publicStatus(poster))
      }

      if (method === 'POST' && pathname === '/api/poster/edit') {
        const body = await readBody(req)
        const ticketId = text(body.ticketId, 128)
        const poster = posters.get(ticketId)
        if (!poster) return send(res, 200, { ok: false, code: 'not_found', ticketId, message: '未找到该海报任务，请先用 poster_generate 创建生成任务' })
        const hasRevision = Boolean(text(body.instruction, 800) || text(body.templateId, 40) || text(body.eventName, 60) || text(body.date, 60) || text(body.venue, 80) || text(body.size, 60) || text(body.tone, 60) || Array.isArray(body.highlights))
        const waitSeconds = body.waitSeconds === undefined || body.waitSeconds === null ? 25 : Number(body.waitSeconds)
        await waitDone(poster, waitSeconds)
        if (!poster.done) {
          return send(res, 200, { ok: false, code: 'not_ready', ticketId, status: poster.status, stage: poster.stage, percent: poster.percent, message: '海报还在生成中，请稍后再调用 poster_edit(ticketId, waitSeconds:25) 等待完成。' })
        }
        if (poster.status === 'failed' || !poster.versions.length) {
          return send(res, 200, { ok: false, code: 'generation_failed', ticketId, message: '海报生成失败，请重新调用 poster_generate 再试一次。' })
        }
        if (!hasRevision) {
          const latest = poster.versions[poster.versions.length - 1]
          return send(res, 200, resultPayload(poster, latest, { mode: 'result', message: `已取到第 ${latest.version} 版海报（${latest.templateName}）。` }))
        }
        // 出一版修改版：模板/字段覆盖 + 指令解析；版本号 +1，画面有差异。
        const latest = poster.versions[poster.versions.length - 1]
        const instruction = text(body.instruction, 800)
        const fromInstruction = parseRevisionInstruction(instruction)
        const nextTemplate = TEMPLATE_IDS.includes(text(body.templateId, 40)) ? text(body.templateId, 40)
          : (detectTemplateId(instruction) || latest.templateId)
        const nextFields = { ...latest.fields, ...fromInstruction }
        for (const key of ['eventName', 'date', 'venue', 'size', 'tone', 'notes']) {
          const v = text(body[key], key === 'notes' ? 2000 : 80)
          if (v) nextFields[key] = v
        }
        if (Array.isArray(body.highlights)) nextFields.highlights = body.highlights.map((h) => text(h, 80)).filter(Boolean).slice(0, 4)
        const version = buildVersion(poster, { templateId: nextTemplate, fields: nextFields, instruction: instruction || '（按字段覆盖修改）' })
        poster.versions.push(version)
        poster.templateId = nextTemplate
        poster.fields = nextFields
        poster.updatedAt = nowIso()
        log(`edit ${ticketId} v${version.version} template=${nextTemplate}${instruction ? ` instruction=${instruction.slice(0, 40)}` : ''}`)
        return send(res, 200, resultPayload(poster, version, { mode: 'modified', message: `已生成第 ${version.version} 版海报（${version.templateName}）。` }))
      }

      if (pathname.startsWith('/api/poster/')) return send(res, 404, { ok: false, code: 'not_found', message: '接口不存在' })
      return send(res, 404, { ok: false, code: 'not_found', message: '接口不存在' })
    } catch (err) {
      if (err && (err.code === 'invalid_json' || err.code === 'body_too_large')) {
        return send(res, 400, { ok: false, code: err.code, message: err.code === 'invalid_json' ? '请求体不是合法 JSON' : '请求体过大' })
      }
      log('unhandled error:', (err && err.stack) || err)
      return send(res, 500, { ok: false, code: 'internal_error', message: '业务服务内部错误' })
    }
  })

  return {
    server, config, posters,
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
      await Promise.allSettled([...posters.values()].map((p) => p.progressPromise || Promise.resolve()))
      await new Promise((resolve) => server.close(() => resolve()))
    },
  }
}

async function main() {
  const service = createPosterService()
  const { port } = await service.start()
  console.log(`[poster-mock] listening on http://${service.config.host}:${port} (gateway=${service.config.gatewayBaseUrl}, push=${service.config.pushEnabled})`)
  console.log('[poster-mock] routes: GET /health | POST /api/poster/prepare | POST /api/poster/generate | GET /api/poster/status/{ticketId}?waitSeconds=N | POST /api/poster/edit')
  const shutdown = async (signal) => {
    console.log(`[poster-mock] ${signal} received, shutting down…`)
    try { await service.stop() } catch { /* ignore */ }
    process.exit(0)
  }
  process.on('SIGINT', () => { void shutdown('SIGINT') })
  process.on('SIGTERM', () => { void shutdown('SIGTERM') })
}

if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url) {
  main().catch((err) => { console.error('[poster-mock] fatal:', err); process.exit(1) })
}
