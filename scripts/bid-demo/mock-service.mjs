#!/usr/bin/env node
// 标书编制助手 · 本地 mock 业务服务（T-0103 / 工单 #13；宿主机端口 17895）
//
// 「业务接口不感知 UI」：所有响应都是业务 JSON，永远没有 __movo_ui；
// 由业务 Agent 版本里的 uiBindings 映射出 open_form / job / custom.bidReview / artifact。
// 不 import 任何 MOVO 平台代码，也不需要 DSH 插件。
//
// 启动：node scripts/bid-demo/mock-service.mjs
// 环境变量：
//   PORT                        监听端口，默认 17895
//   HOST                        监听地址，默认 0.0.0.0
//   MOVO_GATEWAY_URL            进度推送网关，默认 http://localhost:3000
//   MOVO_JOB_PUSH               1=真实推送进度（默认）；0=不推送、立即完成
//   MOVO_PUSH_INITIAL_DELAY_MS  创建任务后首次推送前的等待（等 job 在 MOVO 注册），默认 1800
//   MOVO_PUSH_STEP_MS           相邻推送间隔，默认 650（8 次推送约 6.4s）
//   MOVO_PUSH_MAX_ATTEMPTS      404/网络错误时的最大重试次数，默认 15
//   MOVO_PUSH_RETRY_MS          重试间隔，默认 500
//
// 路由：
//   GET  /health
//   POST /api/bid/open-form                 用户需求要点 → {ok, title:"确认投标需求", formData:{…预填}, …}
//   POST /api/bid/propose                   表单值/需求要点 + 可选 feedback → {ok, ticketId, callbackToken, jobTitle, version, form, …}
//   POST /api/bid/review                    取审校（可 waitSeconds 长轮询）→ pending / 审校看板数据
//   POST /api/bid/assemble                  生成投标书静态 HTML → {ok, title, summary, html, version}（未知/未完成 → 400）
// 进度推送：POST {MOVO_GATEWAY_URL}/askai-api/api/jobs/{ticketId}/progress  Header: x-movo-job-token: <callbackToken>
//
// 仅测试用：请求头 x-mock-no-push: 1 → 本次生成跳过真实推送并立即完成（setup / e2e-smoke 用；工具调用不会带这个头）。
// 所有数据为 mock 演示数据，仅用于流程演示，不构成真实投标或法务意见。
import http from 'node:http'
import crypto from 'node:crypto'
import { pathToFileURL } from 'node:url'

export const SERVICE_NAME = 'bid-demo-mock'
export const JOB_TITLE = '标书编制进度'
export const REVIEW_TITLE = '投标审校看板'
export const MAX_BODY_BYTES = 256 * 1024
const TICKET_RE = /^bid-\d{8}-[A-F0-9]{8}$/
export const BID_TYPES = ['技术标', '商务标', '技术+商务']
export const BIDDERS = ['浙江远行文旅有限公司', '上海远行会展有限公司']
export const DEFAULT_SERVICE_SCOPE = '会务活动整体策划、嘉宾接待、物料制作、现场执行与应急保障等全过程服务。'

/** 8 个阶段：解析招标文件 → 提取资格条件 → 拆解评分项 → 匹配公司资质 → 规划章节蓝图 → 匹配业绩案例 → 生成章节初稿 → 完成编制（5→100）。 */
export const PROGRESS_PLAN = [
  { percent: 5, status: 'running', stage: '解析招标文件', code: 'parse' },
  { percent: 18, status: 'running', stage: '提取资格条件', code: 'qualifications' },
  { percent: 32, status: 'running', stage: '拆解评分项', code: 'scoring' },
  { percent: 46, status: 'running', stage: '匹配公司资质', code: 'capability' },
  { percent: 60, status: 'running', stage: '规划章节蓝图', code: 'outline' },
  { percent: 74, status: 'running', stage: '匹配业绩案例', code: 'cases' },
  { percent: 88, status: 'running', stage: '生成章节初稿', code: 'drafting' },
  { percent: 100, status: 'done', stage: '完成编制', code: 'done' },
]

export const DEFAULT_FORM = {
  projectName: '2027 年度会务服务采购项目',
  purchaser: '杭州市西湖风景名胜区管理委员会',
  bidType: '技术标',
  budget: 1200000,
  bidder: '浙江远行文旅有限公司',
  serviceScope: DEFAULT_SERVICE_SCOPE,
  notes: '',
}

/** 8 个评分项（合计 100 分），章节与之一一对应（第 1..8 章）。 */
export const SCORE_DEFS = [
  { id: 'S1', title: '项目理解与总体方案', maxScore: 10 },
  { id: 'S2', title: '会务服务流程与实施方案', maxScore: 15 },
  { id: 'S3', title: '智慧会务与数字化管理', maxScore: 12 },
  { id: 'S4', title: '服务团队与人员配置', maxScore: 12 },
  { id: 'S5', title: '类似业绩与履约能力', maxScore: 15 },
  { id: 'S6', title: '质量保障与应急预案', maxScore: 10 },
  { id: 'S7', title: '报价响应', maxScore: 15 },
  { id: 'S8', title: '服务承诺与增值服务', maxScore: 11 },
]

export const CHAPTER_WORDS_V1 = [2600, 3400, 1800, 2200, 2400, 2100, 1600, 1500]
export const CUSTOM_WORD_BUMP = 200
export const SMART_CHAPTER_WORDS = 3200

export const SMART_GAP = '智慧会务：签到小程序 / AI 议程助理 / 大屏数据看板 尚缺 2 项说明'
export const PERFORMANCE_GAP = '类似业绩：近三年同类会务服务业绩 2/3，缺 1 项合同或中标通知书扫描件'

/** 5 项资格条件（mock 自造；v1 起类似业绩为 warn）。 */
export const QUALIFICATION_DEFS = [
  { label: '营业执照', status: 'ok', detail: '已提供营业执照副本扫描件，经营范围覆盖会议及展览服务。' },
  { label: '会务服务相关经验', status: 'ok', detail: '已提供近三年会务服务合同及履约评价，满足采购文件要求。' },
  { label: '社保缴纳证明', status: 'ok', detail: '已提供项目团队近 6 个月社保缴纳证明。' },
  { label: '信用中国无失信记录', status: 'ok', detail: '信用中国查询结果：无失信被执行人、重大税收违法失信记录。' },
  { label: '类似业绩', status: 'warn', detail: '近三年同类会务服务业绩 2/3，尚缺 1 项合同或中标通知书扫描件。' },
]

const BASE_ITEM_NOTES = [
  '已完整响应项目背景、服务目标与总体思路，章节结构清晰。',
  '会务服务全流程、岗位分工与时间节点均有专章响应。',
  '已列智慧会务模块，但签到小程序/AI 议程助理/大屏数据看板三项中仅覆盖 1 项',
  '项目负责人、核心团队与备份人员配置齐全，岗位职责明确。',
  '近三年同类会务服务业绩 2/3，缺 1 项合同或中标通知书扫描件',
  '质量检查节点、应急响应流程与演练机制已覆盖。',
  '', // S7 由报价动态生成
  '服务承诺、增值服务与后续回访机制完整。',
]
const SMART_NOTE_S3 = '已深化：签到小程序、AI 议程助理、大屏数据看板'
const CUSTOM_NOTE_S1 = '已结合补充要求作定制化补充。'

// ---------------------------------------------------------------------------
// 基础工具
// ---------------------------------------------------------------------------
function nowIso() { return new Date().toISOString() }
function sleep(ms) { return new Promise((resolve) => setTimeout(resolve, Math.max(0, Number(ms) || 0))) }
function text(value, max) { return String(value == null ? '' : value).trim().slice(0, max) }
function pad2(n) { return String(n).padStart(2, '0') }
function isoDate(d) { return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}` }
function money(n) { return String(Math.round(Number(n) || 0)).replace(/\B(?=(\d{3})+(?!\d))/g, ',') }

/** 深检 __movo_ui 键（仅用于自检/setup 断言）。 */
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

/** 默认投标截止时间：今天 + 21 天（本地日期，YYYY-MM-DD）。 */
export function defaultBidDeadline() {
  const d = new Date()
  d.setDate(d.getDate() + 21)
  return isoDate(d)
}

/** 把日期输入规范成 YYYY-MM-DD；无法识别返回 ''。支持 2027-01-15 / 2027/1/15 / 2027 年 1 月 15 日。 */
export function normalizeDate(value) {
  const s = text(value, 60)
  if (!s) return ''
  let y = 0; let m = 0; let d = 0
  let match = s.match(/(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})\s*[日号]?/)
  if (match) {
    y = Number(match[1]); m = Number(match[2]); d = Number(match[3])
  } else {
    match = s.match(/(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]?/)
    if (!match) return ''
    const now = new Date()
    y = now.getFullYear(); m = Number(match[1]); d = Number(match[2])
    const probe = new Date(y, m - 1, d)
    if (probe.getTime() < new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime()) y += 1
  }
  const date = new Date(y, m - 1, d)
  if (date.getFullYear() !== y || date.getMonth() !== m - 1 || date.getDate() !== d) return ''
  return `${y}-${pad2(m)}-${pad2(d)}`
}

function dateCn(value) {
  const d = value instanceof Date ? value : new Date(value)
  if (Number.isNaN(d.getTime())) return ''
  return `${d.getFullYear()}年${d.getMonth() + 1}月${d.getDate()}日`
}

function amountFromParts(numText, unitText) {
  const n = Number(String(numText == null ? '' : numText).replace(/[,，]/g, ''))
  if (!Number.isFinite(n) || n <= 0) return null
  const unit = String(unitText || '')
  const factor = /万|w|W/.test(unit) ? 10000 : 1
  const value = Math.round(n * factor)
  return value > 0 ? value : null
}

/** 从自然语言里解析预算金额（元）：支持「预算 120 万」「1200000 元」「120w」「预算：1,200,000」。 */
export function budgetFromRequirementText(raw) {
  const s = String(raw || '')
  let m = s.match(/(?:预算|预算金额|最高限价|控制价|限价)\s*(?:为|是|约|在|[：:])?\s*(?:人民币)?\s*[¥￥]?\s*(\d[\d,]*(?:\.\d+)?)\s*(万元|万|w|W|元|块)?/)
  if (m) return amountFromParts(m[1], m[2])
  m = s.match(/(?:人民币)?\s*[¥￥]?\s*(\d[\d,]*(?:\.\d+)?)\s*(万元|万|w|W)(?![a-zA-Z])/)
  if (m) return amountFromParts(m[1], m[2])
  m = s.match(/(?:人民币)?\s*[¥￥]?\s*(\d[\d,]*(?:\.\d+)?)\s*元/)
  if (m) return amountFromParts(m[1], '元')
  return null
}

/** 从 feedback 的修改要求里解析新预算（元）；无预算语义返回 null。 */
export function budgetFromFeedback(feedback) {
  const fb = text(feedback, 1000)
  if (!fb) return null
  let m = fb.match(/(?:预算|预算金额|报价|金额|总价)[^。；;\n]{0,30}?(?:改成|改为|调整为|调整到|调到|调成|降到|降为|增加到|提高到|增加至|提高至)\s*(?:人民币)?\s*[¥￥]?\s*(\d[\d,]*(?:\.\d+)?)\s*(万元|万|w|W|元|块)?/)
  if (m) return amountFromParts(m[1], m[2])
  m = fb.match(/(?:预算|预算金额|报价|金额|总价)\s*(?:按|按照|定为|定在|是|为|约|[：:])?\s*(?:人民币)?\s*[¥￥]?\s*(\d[\d,]*(?:\.\d+)?)\s*(万元|万|w|W|元|块)?/)
  if (m) return amountFromParts(m[1], m[2])
  m = fb.trim().match(/^(?:请|把|将)?\s*(?:预算|预算金额|报价|金额|总价)?\s*(?:改成|改为|调整为|调整到|调到|调成|降到|降为|增加到|提高到|增加至|提高至|按|按照)?\s*(?:人民币)?\s*[¥￥]?\s*(\d[\d,]*(?:\.\d+)?)\s*(万元|万|w|W|元|块)?\s*$/i)
  if (m) return amountFromParts(m[1], m[2])
  return null
}

/** 解析 feedback：是否深化第 3 章（smart）、是否带预算（budgetFromText）、是否泛化定制（custom）。 */
export function parseFeedback(feedback) {
  const fb = text(feedback, 1000)
  const smart = /智慧会务|数字化|第\s*(?:3|三)\s*章|签到|AI\s*议程/i.test(fb)
  const budgetFromText = budgetFromFeedback(fb)
  const mentionsBudget = /预算|金额|报价|总价/.test(fb)
  const recognized = smart || budgetFromText !== null
  const custom = Boolean(fb) && !recognized
  return { feedback: fb, smart, budgetFromText, mentionsBudget, custom }
}

// ---------------------------------------------------------------------------
// open-form：从自然语言抽取表单字段（mock 语义：关键词 + 简单正则，不是 NLP）
// ---------------------------------------------------------------------------
function cleanProjectName(value) {
  let out = text(value, 80)
  out = out.replace(/^[\s「“"'《【]+|[\s」”"'》】]+$/g, '')
  out = out.replace(/^(?:请|麻烦|帮我|帮忙|给我|我要|我们|我想|需要|想|要|做|写|编制|准备|投标|参与|响应|对|关于|针对|为|给|按|按照|根据|一个|一份|本次|这次|这个)+/, '')
  out = out.replace(/^的+/, '').trim()
  out = out.replace(/[，,。；;]+$/g, '').trim()
  return text(out, 80)
}

function projectNameFromText(raw) {
  let m = raw.match(/(?:项目名称|项目名|采购项目名称)\s*(?:是|为|[：:])\s*[「“"'《【]?\s*([^，,。；;\n」”"'》】]{2,80})/)
  if (m) return cleanProjectName(m[1])
  m = raw.match(/[「“"'《【]([^」”"'》】\n]{2,80}?(?:项目|采购|工程|标书|招标))[」”"'》】]/)
  if (m) return cleanProjectName(m[1])
  m = raw.match(/(?:投标|编制|制作|准备|做|写|投|响应|参与)\s*(?:一个|一份|个)?\s*([^，,。；;\n]{2,60}?(?:项目|采购|工程))(?=[，,。；;\n的]|技术标|商务标|技术\+商务|技术＋商务|标书|投标|$|\s)/)
  if (m) return cleanProjectName(m[1])
  m = raw.match(/([^，,。；;\n]{2,60}?(?:项目|采购|工程))\s*(?:的)?\s*(?:标书|投标文件|技术标|商务标|技术\+商务|技术＋商务|投标)/)
  if (m) return cleanProjectName(m[1])
  m = raw.match(/([^，,。；;\n]{2,60}?(?:项目|采购|工程))/)
  if (m) return cleanProjectName(m[1])
  return ''
}

function cleanPartyText(value) {
  let out = text(value, 100)
  out = out.replace(/^[\s「“"'《【]+|[\s」”"'》】]+$/g, '')
  out = out.replace(/^(?:请|麻烦|帮我|帮忙|给我|我要|我们|我想|需要|想|要|做|写|编制|准备|投标|参与|响应|为|给|按|按照|根据)+/, '')
  out = out.split(/\s+(?=(?:预算|截止|投标|开标|项目|标书|采购方式|联系人|服务范围|备注|补充))/)[0]
  out = out.replace(/[，,。；;]+$/g, '').trim()
  return text(out, 100)
}

function purchaserFromText(raw, projectName) {
  let m = raw.match(/(?:采购人|采购单位|采购方)(?:名称)?\s*(?:是|为|[：:])?\s*[「“"']?\s*([^，,。；;\n」”"']{2,60})/)
  if (m) return cleanPartyText(m[1])
  m = raw.match(/由\s*([^，,。；;\n]{2,40}?)\s*(?:采购|组织实施)/)
  if (m) return cleanPartyText(m[1])
  m = raw.match(/([^，,。；;\n]{2,40}?)\s*的\s*(?:标书|投标文件)/)
  if (m) {
    const candidate = cleanPartyText(m[1])
    if (candidate && candidate !== projectName && !/(项目|采购|工程|标书|做|编制|投标|写|准备|投)/.test(m[1])) return candidate
  }
  return ''
}

function bidTypeFromText(raw) {
  const s = String(raw || '')
  if (/技术\s*[+＋和与及、]\s*商务|商务\s*[+＋和与及、]\s*技术|技术标.{0,6}商务标|商务标.{0,6}技术标/.test(s)) return '技术+商务'
  if (/商务标|商务部分|商务文件|报价标/.test(s)) return '商务标'
  if (/技术标|技术部分|技术文件|技术方案/.test(s)) return '技术标'
  return ''
}

function normalizeBidType(value) {
  const s = text(value, 30).replace(/＋/g, '+').replace(/\s+/g, '')
  if (!s) return ''
  if (/^技术标$|^商务标$|^技术\+商务$/.test(s)) return s
  if (/^技术\+?商务标?$/.test(s)) return '技术+商务'
  return s
}

function normalizeBidder(value) {
  const s = text(value, 80)
  if (!s) return ''
  if (/上海远行/.test(s)) return '上海远行会展有限公司'
  if (/浙江远行|杭州远行/.test(s)) return '浙江远行文旅有限公司'
  return s
}

/** 只从自然语言里识别已知投标主体别名；识别不到返回 ''（不能把整句原文当公司名）。 */
function bidderFromText(raw) {
  const s = String(raw || '')
  if (/上海远行/.test(s)) return '上海远行会展有限公司'
  if (/浙江远行|杭州远行/.test(s)) return '浙江远行文旅有限公司'
  return ''
}

function deadlineFromText(raw) {
  let m = raw.match(/(?:投标)?(?:截止|递交|提交|开标|响应截止)(?:时间|日期)?\s*(?:为|是|[：:])?\s*(\d{4}\s*[-/.年]\s*\d{1,2}\s*[-/.月]\s*\d{1,2}\s*[日号]?)/)
  if (!m) m = raw.match(/(?:于|在)\s*(\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日)/)
  if (!m) m = raw.match(/(\d{4}\s*[-/.年]\s*\d{1,2}\s*[-/.月]\s*\d{1,2}\s*[日号]?)/)
  if (m) {
    const d = normalizeDate(m[1])
    if (d) return d
  }
  return ''
}

function serviceScopeFromText(raw) {
  const m = raw.match(/服务(?:范围(?:与响应重点)?|内容|重点)\s*(?:是|为|[：:])?\s*(?:包括|含|涵盖)?\s*([^。；;\n]{2,400})/)
  if (!m) return ''
  const cut = m[1].split(/[，,]\s*(?=(?:补充说明|补充要求|备注|其他要求|预算|截止|投标截止|采购人|投标主体|服务范围))/)[0]
  return text(cut.replace(/[，,]\s*$/, ''), 2000)
}

function notesFromText(raw) {
  const m = raw.match(/(?:补充说明|补充要求|备注|其他要求)\s*(?:是|为|[：:])?\s*([^。；;\n]{2,500})/)
  return m ? text(m[1], 1000) : ''
}

function explicitBudget(value) {
  if (value === undefined || value === null || String(value).trim() === '') return null
  const s = String(value).trim()
  if (/^-?[\d,.]+$/.test(s)) {
    const n = Number(s.replace(/,/g, ''))
    return Number.isFinite(n) && n > 0 ? Math.round(n) : null
  }
  const m = s.match(/^(\d[\d,]*(?:\.\d+)?)\s*(万元|万|w|W|元|块)?$/)
  return m ? amountFromParts(m[1], m[2]) : null
}

/**
 * 从需求自然语言里抽取表单字段（mock 语义：关键词 + 简单正则，不是 NLP）。
 * 显式字段优先；没给的尽量从文本里找；仍缺的用安全默认值。
 */
export function extractBidRequirement(input = {}) {
  const raw = text(input.requirement ?? input.brief ?? input.message ?? '', 4000)
  const used = []
  const projectName = projectNameFromText(raw)
  if (projectName) used.push('projectName')
  const purchaser = purchaserFromText(raw, projectName)
  if (purchaser) used.push('purchaser')
  const bidDeadline = deadlineFromText(raw)
  if (bidDeadline) used.push('bidDeadline')
  const budget = budgetFromRequirementText(raw)
  if (budget !== null) used.push('budget')
  const bidType = bidTypeFromText(raw)
  if (bidType) used.push('bidType')
  const bidder = bidderFromText(raw)
  if (bidder) used.push('bidder')
  const serviceScope = serviceScopeFromText(raw)
  if (serviceScope) used.push('serviceScope')
  const notes = notesFromText(raw)
  if (notes) used.push('notes')

  const formData = {
    projectName: text(input.projectName, 120) || projectName || DEFAULT_FORM.projectName,
    purchaser: text(input.purchaser, 120) || purchaser || DEFAULT_FORM.purchaser,
    bidDeadline: normalizeDate(input.bidDeadline) || bidDeadline || defaultBidDeadline(),
    bidType: normalizeBidType(input.bidType) || bidType || DEFAULT_FORM.bidType,
    budget: explicitBudget(input.budget) ?? budget ?? DEFAULT_FORM.budget,
    bidder: normalizeBidder(input.bidder) || bidder || DEFAULT_FORM.bidder,
    serviceScope: text(input.serviceScope, 2000) || serviceScope || DEFAULT_SERVICE_SCOPE,
    notes: text(input.notes, 1000) || notes || '',
  }
  return { formData, used, rawChars: raw.length }
}

// ---------------------------------------------------------------------------
// 表单规范化 / 校验（propose 用；缺必填就报错，不做默认填充）
// ---------------------------------------------------------------------------
const FIELD_KEYS = ['projectName', 'purchaser', 'bidDeadline', 'bidType', 'budget', 'bidder', 'serviceScope', 'notes']

function parseBudgetField(raw) {
  if (raw === undefined || raw === null || String(raw).trim() === '') return { provided: false, invalid: false, value: DEFAULT_FORM.budget }
  const s = String(raw).trim()
  let value = null
  if (/^-?[\d,.]+$/.test(s)) {
    const n = Number(s.replace(/,/g, ''))
    if (Number.isFinite(n) && n > 0) value = Math.round(n)
  } else {
    const m = s.match(/^(\d[\d,]*(?:\.\d+)?)\s*(万元|万|w|W|元|块)?$/i)
    if (m) value = amountFromParts(m[1], m[2])
  }
  if (!(Number.isFinite(value) && value > 0)) return { provided: true, invalid: true, value: null }
  return { provided: true, invalid: false, value }
}

/**
 * 把提交的表单规范成固定字段；meta 记录日期/预算是否缺失或非法。
 * 注意：budget 选填——缺省用 DEFAULT_FORM.budget；显式给了非正数才报 invalid。
 */
export function normalizeBidForm(source) {
  const s = source && typeof source === 'object' ? source : {}
  const rawDeadline = s.bidDeadline
  const deadlineProvided = rawDeadline !== undefined && rawDeadline !== null && String(rawDeadline).trim() !== ''
  const deadline = normalizeDate(rawDeadline)
  const budget = parseBudgetField(s.budget)
  const form = {
    projectName: text(s.projectName, 120),
    purchaser: text(s.purchaser, 120),
    bidDeadline: deadline,
    bidType: text(s.bidType, 30).replace(/＋/g, '+'),
    budget: budget.value,
    bidder: text(s.bidder, 80),
    serviceScope: text(s.serviceScope, 2000),
    notes: text(s.notes, 1000),
  }
  return {
    form,
    meta: {
      deadlineProvided,
      deadlineInvalid: deadlineProvided && !deadline,
      budgetProvided: budget.provided,
      budgetInvalid: budget.invalid,
    },
  }
}

export function validateBidForm(form, meta = {}) {
  const f = form || {}
  const m = meta || {}
  const errors = []
  if (!f.projectName) errors.push({ field: 'projectName', message: '缺少项目名称' })
  if (!f.bidDeadline) errors.push({ field: 'bidDeadline', message: m.deadlineInvalid ? '投标截止时间无效，请用 YYYY-MM-DD' : '缺少投标截止时间' })
  if (!f.bidType) errors.push({ field: 'bidType', message: '缺少标书类型' })
  if (!f.bidder) errors.push({ field: 'bidder', message: '缺少投标主体' })
  if (m.budgetInvalid || f.budget === null || f.budget === undefined || !(Number(f.budget) > 0)) {
    errors.push({ field: 'budget', message: '预算金额需为正数（元）' })
  }
  return errors
}

function pickFormFields(body) {
  const out = {}
  for (const key of FIELD_KEYS) if (body && body[key] !== undefined) out[key] = body[key]
  return out
}
function pickFormObject(body) {
  for (const key of ['form', 'values', 'formData']) {
    const v = body && body[key]
    if (v && typeof v === 'object' && !Array.isArray(v)) return v
  }
  return null
}

/** 解析 propose 的入参：form 对象 / 平铺字段优先（严格校验）；没有表单值才用 requirement 需求要点。 */
export function resolveProposeForm(body) {
  const b = body && typeof body === 'object' ? body : {}
  const formObj = pickFormObject(b)
  const flat = pickFormFields(b)
  if (formObj || Object.keys(flat).length) {
    const norm = normalizeBidForm({ ...flat, ...(formObj || {}) })
    return { form: norm.form, meta: norm.meta, errors: validateBidForm(norm.form, norm.meta), source: 'form' }
  }
  const requirement = text(b.requirement ?? b.brief ?? b.message ?? '', 4000)
  if (!requirement) {
    return { form: null, meta: {}, errors: [{ field: 'form', message: '缺少表单值（form）或需求要点（requirement）' }], source: 'none' }
  }
  const extracted = extractBidRequirement({ ...flat, requirement })
  const norm = normalizeBidForm(extracted.formData)
  return { form: norm.form, meta: norm.meta, errors: validateBidForm(norm.form, norm.meta), source: 'requirement' }
}

/** 报价 = 预算 × 94%（整数元）。 */
export function bidQuote(form) {
  const budget = Number(form && form.budget)
  if (!Number.isFinite(budget) || budget <= 0) return 0
  return Math.round(budget * 0.94)
}

// ---------------------------------------------------------------------------
// 审校看板数据（v1 默认 73%；深化第 3 章后 85%）
// ---------------------------------------------------------------------------
/**
 * 生成审校数据（纯函数）。
 * @param {object} opts
 * @param {object} opts.form 规范化后的表单
 * @param {number} [opts.version] 版本号
 * @param {boolean} [opts.smart] 是否已深化第 3 章（S3 covered）
 * @param {boolean} [opts.customized] 是否已应用泛化定制（章节字数略增）
 * @param {string} [opts.feedbackEcho] 用户修改要求原文回显
 */
export function buildBidReview(opts = {}) {
  const form = opts.form || {}
  const version = Number(opts.version) > 0 ? Math.round(Number(opts.version)) : 1
  const smart = Boolean(opts.smart)
  const customized = Boolean(opts.customized)
  const feedbackEcho = text(opts.feedbackEcho, 1000)
  const quote = bidQuote(form)

  const statuses = ['covered', 'covered', smart ? 'covered' : 'partial', 'covered', 'partial', 'covered', 'covered', 'covered']
  const items = SCORE_DEFS.map((def, index) => {
    let note = BASE_ITEM_NOTES[index]
    if (index === 2) note = smart ? SMART_NOTE_S3 : BASE_ITEM_NOTES[2]
    if (index === 6) note = `报价 ¥${money(quote)}（预算的 94%）`
    if (index === 0 && customized) note = BASE_ITEM_NOTES[0] + CUSTOM_NOTE_S1
    return {
      id: def.id,
      title: def.title,
      maxScore: def.maxScore,
      chapter: `第 ${index + 1} 章`,
      chapterTitle: def.title,
      status: statuses[index],
      note,
    }
  })

  const totalScore = SCORE_DEFS.reduce((sum, item) => sum + item.maxScore, 0)
  const coveredScore = items.reduce((sum, item) => sum + (item.status === 'covered' ? item.maxScore : 0), 0)
  const coveredCount = items.filter((item) => item.status === 'covered').length
  const partialCount = items.filter((item) => item.status === 'partial').length
  const gaps = smart ? [PERFORMANCE_GAP] : [SMART_GAP, PERFORMANCE_GAP]

  const words = CHAPTER_WORDS_V1.map((w) => w + (customized ? CUSTOM_WORD_BUMP : 0))
  if (smart) words[2] = SMART_CHAPTER_WORDS
  const chapters = SCORE_DEFS.map((def, index) => ({
    no: index + 1,
    title: def.title,
    words: words[index],
    score: def.maxScore,
  }))
  const wordCount = chapters.reduce((sum, ch) => sum + ch.words, 0)

  return {
    title: REVIEW_TITLE,
    subtitle: `${form.projectName || DEFAULT_FORM.projectName} · ${form.bidType || DEFAULT_FORM.bidType}`,
    version,
    summary: {
      totalScore,
      coveredScore,
      coverage: totalScore > 0 ? Math.round(coveredScore / totalScore * 100) : 0,
      coveredCount,
      partialCount,
      gapCount: gaps.length,
      wordCount,
    },
    items,
    qualifications: QUALIFICATION_DEFS.map((q) => ({ label: q.label, status: q.status, detail: q.detail })),
    gaps,
    chapters,
    feedbackEcho,
  }
}

/** 从 feedback 截一句给文档用（最长 80 字）。 */
function feedbackExcerpt(feedback) {
  const s = String(feedback || '').replace(/\s+/g, ' ').trim()
  if (!s) return ''
  return s.length > 80 ? s.slice(0, 80) + '…' : s
}

// ---------------------------------------------------------------------------
// 投标书 HTML（自包含、无 script、无外链；所有动态文本一律 esc）
// ---------------------------------------------------------------------------
function esc(value) {
  return String(value == null ? '' : value)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;')
}

function listHtml(items) {
  return `<ul class="points">${(Array.isArray(items) ? items : []).map((item) => `<li>${esc(item)}</li>`).join('')}</ul>`
}

function tableHtml(headers, rows, className = 'data-table') {
  const head = (headers || []).map((h) => `<th>${esc(h)}</th>`).join('')
  const body = (rows || []).map((row) => `<tr>${row.map((cell) => `<td>${esc(cell)}</td>`).join('')}</tr>`).join('')
  return `<table class="${className}"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`
}

/** 人民币大写（整数元）：1128000 → 人民币壹佰壹拾贰万捌仟元整。 */
export function chineseUpperAmount(amount) {
  const n = Math.max(0, Math.round(Number(amount) || 0))
  if (n === 0) return '人民币零元整'
  const digits = ['零', '壹', '贰', '叁', '肆', '伍', '陆', '柒', '捌', '玖']
  const units = ['', '拾', '佰', '仟']
  const big = ['', '万', '亿', '兆']
  const groups = []
  let rest = n
  while (rest > 0) { groups.push(rest % 10000); rest = Math.floor(rest / 10000) }
  let result = ''
  for (let gi = groups.length - 1; gi >= 0; gi -= 1) {
    const group = groups[gi]
    if (group === 0) {
      if (result && !result.endsWith('零')) result += '零'
      continue
    }
    let part = ''
    let zeroPending = false
    for (let i = 3; i >= 0; i -= 1) {
      const d = Math.floor(group / Math.pow(10, i)) % 10
      if (d === 0) {
        if (part) zeroPending = true
      } else {
        if (zeroPending) { part += '零'; zeroPending = false }
        part += digits[d] + units[i]
      }
    }
    if (result && group < 1000 && !result.endsWith('零')) result += '零'
    result += part + big[gi]
  }
  result = result.replace(/零+/g, '零').replace(/零$/, '')
  return '人民币' + result + '元整'
}

const PERFORMANCE_CASES = [
  {
    title: '2024 年杭州国际文旅博览会会务服务项目',
    purchaser: '杭州市文化和旅游发展中心',
    amount: '¥986,000',
    period: '2024 年 10 月',
    scope: '嘉宾接待、会场执行与志愿者管理',
  },
  {
    title: '2025 年浙江省数字文旅大会会务执行项目',
    purchaser: '浙江省文化和旅游信息中心',
    amount: '¥1,280,000',
    period: '2025 年 6 月',
    scope: '会议策划、注册签到与媒体接待',
  },
  {
    title: '2026 年西湖景区年度会议服务项目',
    purchaser: '杭州市西湖风景名胜区管理委员会',
    amount: '¥1,120,000',
    period: '2026 年 3 月',
    scope: '全年会议保障、智慧会务与现场应急',
  },
]

function caseHtml(item, index) {
  return [
    '<div class="case">',
    `<div class="case-head"><span class="case-no">案例 ${index + 1}</span><h4>${esc(item.title)}</h4></div>`,
    `<dl class="case-meta">`,
    `<div><dt>采购人</dt><dd>${esc(item.purchaser)}</dd></div>`,
    `<div><dt>合同金额</dt><dd>${esc(item.amount)}</dd></div>`,
    `<div><dt>服务时间</dt><dd>${esc(item.period)}</dd></div>`,
    `<div><dt>服务内容</dt><dd>${esc(item.scope)}</dd></div>`,
    '</dl>',
    '</div>',
  ].join('')
}

function chapterOneHtml({ form, customized, excerpt }) {
  const notes = form.notes ? `<p class="after-note"><strong>补充说明：</strong>${esc(form.notes)}</p>` : ''
  const custom = customized && excerpt
    ? `<p class="feedback-note">针对补充要求「${esc(excerpt)}」，本章已对项目理解与总体方案作定制化完善。</p>`
    : ''
  return [
    `<p>${esc(form.purchaser)} 拟对「${esc(form.projectName)}」开展采购。我司 ${esc(form.bidder)} 在充分研读采购需求的基础上，形成本技术响应方案。</p>`,
    `<p><strong>需求理解：</strong>${esc(form.serviceScope || DEFAULT_SERVICE_SCOPE)}</p>`,
    '<h3>1.1 项目理解</h3>',
    listHtml([
      `项目背景：${form.projectName} 是采购人 ${form.purchaser} 为本年度重点工作组织的重要采购项目。`,
      `服务目标：围绕采购人需求提供可执行、可检查、可复盘的会务服务，确保各环节衔接顺畅。`,
      '重点难点：参会人员多、议程并行、现场变数大，需要在人员配置、流程控时和应急保障上提前准备。',
    ]),
    '<h3>1.2 总体思路</h3>',
    '<p>围绕“一个目标、两条主线、三个阶段、四项保障”组织总体方案：以采购人满意为目标；以会务服务流程与数字化管理为两条主线；覆盖会前筹备、会中执行、会后收尾三个阶段；落实组织、人员、质量、应急四项保障。</p>',
    '<h3>1.3 响应重点</h3>',
    listHtml([
      '对采购文件所列服务范围逐项响应，不遗漏、不偏移。',
      '用明确的岗位、时间节点与交付物支撑方案落地。',
      '对可能出现的风险给出可执行的预案与责任分工。',
    ]),
    notes,
    custom,
  ].filter(Boolean).join('\n')
}

function chapterTwoHtml({ form }) {
  return [
    `<p>结合「${esc(form.projectName)}」的服务范围，我方将会务服务划分为会前筹备、会中执行、会后收尾三个阶段，明确每个阶段的交付物与责任人，确保流程可视、节点可控、结果可验收。</p>`,
    '<h3>2.1 会前筹备（T-30 至 T-1）</h3>',
    listHtml([
      '成立项目组并确定单一联络人，建立日报与周例会机制。',
      '编制项目执行手册、总体排期与分论坛议程，明确关键节点。',
      '完成场地踏勘、动线设计与会场功能分区。',
      '完成主视觉、导视、证件与会议物料的设计、打样与制作。',
      '完成嘉宾邀请、报名注册与接待信息核对。',
    ]),
    '<h3>2.2 会中执行</h3>',
    listHtml([
      '签到注册与嘉宾引导：设置签到通道与咨询服务台，安排专人引导。',
      '会场调度与议程控时：每场设置控时员，按议程推进并提示超时。',
      '嘉宾一对一接待：根据接待等级安排车辆、休息室与随行人员。',
      '设备巡检与物料补给：开场前完成巡检，会中定时巡查并补位。',
      '影像记录与信息报送：按节点形成图文简报与影像素材。',
    ]),
    '<h3>2.3 会后收尾</h3>',
    listHtml([
      '资料归档与成果交付：会议资料、签到数据与影像素材分类归档。',
      '费用结算与票据：按合同约定提交结算清单与合规票据。',
      '满意度回访与复盘报告：收集参会方意见，输出改进清单。',
    ]),
    `<p><strong>服务范围响应：</strong>${esc(form.serviceScope || DEFAULT_SERVICE_SCOPE)}</p>`,
  ].join('\n')
}

function chapterThreeHtml({ form, smart }) {
  if (!smart) {
    return [
      '<p>本章概述智慧会务模块的规划思路。当前版本已规划在线报名与信息收集、电子议程展示及现场基础核验能力，作为会务服务的数字化补充。</p>',
      '<h3>3.1 智慧会务模块概览</h3>',
      listHtml([
        '在线报名与参会信息收集',
        '电子议程展示与信息发布',
        '现场基础核验与人工登记',
        '会后数据汇总与归档',
      ]),
      '<h3>3.2 后续深化方向</h3>',
      '<p>将在后续版本中进一步细化移动端签到、智能议程服务与现场数据可视化的实施方案与设备清单。</p>',
    ].join('\n')
  }
  return [
    `<p>围绕「${esc(form.projectName)}」的智慧会务需求，本章在原有在线报名与议程展示基础上，补充签到小程序、AI 议程助理与大屏数据看板三项能力，形成“会前—会中—会后”的数据闭环。</p>`,
    '<h3>3.1 签到小程序</h3>',
    '<p>参会嘉宾通过手机扫描二维码进入签到小程序，完成身份核验、电子票确认与座位/动线指引。小程序支持分论坛签到、异常补签与实时人数统计，并向现场指挥席同步签到率。</p>',
    listHtml([
      '扫码签到：支持二维码识别、电子票核验与重复签到提示。',
      '异常处理：提供人工补签、代签审核与签到记录留痕。',
      '实时统计：按分会场、时间段汇总签到人数与到场率。',
    ]),
    '<h3>3.2 AI 议程助理</h3>',
    '<p>AI 议程助理基于大会日程、嘉宾信息与场馆地图，为参会嘉宾和工作人员提供自然语言问答、日程提醒、议程变更推送与接待任务提示，降低现场问询压力。</p>',
    listHtml([
      '议程问答：可查询议程时间、会场位置、嘉宾与就餐安排。',
      '日程提醒：按参会人关注的分论坛推送开场与变更提醒。',
      '接待协同：为联络员生成接待要点与任务提醒。',
    ]),
    '<h3>3.3 大屏数据看板</h3>',
    '<p>大屏数据看板汇聚签到率、分会场到场分布、议程进度、嘉宾接待状态与互动热度等指标，按分钟级刷新，为现场指挥和应急调度提供数据依据。</p>',
    listHtml([
      '实时态势：签到率、到场人数与分会场热力分布。',
      '议程监控：各会场进度、延迟提示与超时预警。',
      '指挥调度：异常事件、物资与人员位置的可视化呈现。',
    ]),
    '<h3>3.4 数据安全与运行保障</h3>',
    listHtml([
      '按最小必要原则收集数据，敏感字段脱敏展示并限制导出权限。',
      '活动前完成压力测试与断网降级演练，保留纸质签到备用方案。',
      '安排现场技术值守，关键设备准备备份并按演练流程切换。',
    ]),
  ].join('\n')
}

function chapterFourHtml({ form }) {
  return [
    `<p>我司为「${esc(form.projectName)}」组建专职项目团队，实行项目总负责人负责制，并设置备份人员保证关键岗位不断档。</p>`,
    '<h3>4.1 组织架构与岗位配置</h3>',
    tableHtml(['岗位', '人数', '主要职责'], [
      ['项目总负责人', '1', '统筹项目全局，作为采购人对接窗口，对交付质量负责'],
      ['会务执行经理', '1', '编制执行手册，统筹现场各工作组与议程推进'],
      ['智慧会务工程师', '2', '智慧会务系统的实施、联调与现场值守'],
      ['嘉宾接待组', '6', '嘉宾联络、接送安排与一对一接待'],
      ['会场与物料组', '4', '场地布置、导视搭建、物料制作与补给'],
      ['质量与应急保障组', '3', '质量巡检、风险排查、应急响应与复盘'],
    ], 'data-table compact'),
    '<h3>4.2 人员保障</h3>',
    listHtml([
      '核心人员均为我司正式员工，社保缴纳证明随资格文件提供。',
      '关键岗位设置 AB 角，人员临时缺位时可在 30 分钟内补位。',
      '上岗前统一完成项目培训、礼仪培训与应急演练。',
      '服务期内保持通讯畅通，项目负责人电话 7×24 小时响应。',
    ]),
  ].join('\n')
}

function chapterFiveHtml({ form, version }) {
  const list = [caseHtml(PERFORMANCE_CASES[0], 0), caseHtml(PERFORMANCE_CASES[1], 1)]
  if (version >= 2) {
    list.push(caseHtml(PERFORMANCE_CASES[2], 2))
  } else {
    list.push('<div class="case pending"><div class="case-head"><span class="case-no">案例 3</span><h4>待补充</h4></div><p>第 3 个同类会务服务业绩案例尚缺 1 项合同或中标通知书扫描件，待补充后在此列示。</p></div>')
  }
  return [
    `<p>近三年，我司承担了多个同类会务服务项目，具备与「${esc(form.projectName)}」相匹配的履约能力。（以下业绩案例均为 mock 演示数据）</p>`,
    '<h3>5.1 类似业绩案例</h3>',
    ...list,
    '<h3>5.2 履约能力说明</h3>',
    listHtml([
      '具备独立完成会务策划、现场执行与应急保障的项目团队。',
      '建立了供应商管理与物料制作的质量控制流程。',
      '项目完成后提供满意度回访与复盘报告，持续改进服务。',
    ]),
  ].join('\n')
}

function chapterSixHtml({ form }) {
  return [
    `<p>针对「${esc(form.projectName)}」，我方建立“三级质量检查 + 双人复核 + 现场巡检”的质量保障机制，并针对常见风险制定应急预案。</p>`,
    '<h3>6.1 质量保障措施</h3>',
    listHtml([
      '三级质量检查：工作组自检、项目经理复检、质量组抽检。',
      '双人复核：议程、嘉宾名单与物料清单关键信息双人核对。',
      '现场巡检：开场前 2 小时完成首轮巡检，会中每 2 小时巡查一次。',
      '满意度回访：会后发放满意度问卷并形成改进清单。',
    ]),
    '<h3>6.2 应急预案</h3>',
    tableHtml(['风险场景', '预防措施', '应急响应'], [
      ['嘉宾临时变动', '提前确认到场信息并保留替换名单', '启动接待调整单，同步车辆、座位与物料'],
      ['设备故障', '关键设备双备份，活动前完成通电与联调', '10 分钟内切换备份设备并通知主持人'],
      ['极端天气', '提前查看天气预警，准备室内备选动线', '启用备用动线并通知参会人'],
      ['人员缺位', '关键岗位设置 AB 角并留存通讯录', '30 分钟内由备份人员补位'],
      ['网络与数据异常', '完成压力测试并准备离线签到方案', '切换离线流程，活动后补录数据'],
    ], 'data-table compact risk-table'),
    '<h3>6.3 演练与复盘</h3>',
    '<p>活动前至少组织一次全流程桌面推演和一次现场演练；活动结束后 5 个工作日内提交复盘报告，列明问题、责任人与改进时限。</p>',
  ].join('\n')
}

function chapterSevenHtml({ form, quote, upper }) {
  return [
    `<p>我方按照采购预算的 94% 进行报价，报价覆盖${esc(form.serviceScope || DEFAULT_SERVICE_SCOPE)}所涉及的全部费用，不再另行收取未列明费用。</p>`,
    `<table class="data-table quote-table"><thead><tr><th>项目</th><th>金额 / 说明</th></tr></thead><tbody>`,
    `<tr><td>采购预算</td><td class="num">¥${esc(money(form.budget))}</td></tr>`,
    `<tr><td>投标报价（含税）</td><td class="num total">¥${esc(money(quote))}</td></tr>`,
    `<tr><td>报价大写</td><td>${esc(upper)}</td></tr>`,
    `<tr><td>报价比例</td><td>采购预算的 94%</td></tr>`,
    '</tbody></table>',
    '<p class="note">上述报价为含税价，包含会务策划、人员、物料、设备与税费等履行采购需求所需的全部费用。报价为 mock 演示数据，仅用于流程演示，不构成真实报价或要约。</p>',
  ].join('\n')
}

function chapterEightHtml({ form, excerpt, customized }) {
  return [
    `<p>围绕「${esc(form.projectName)}」，我方向采购人 ${esc(form.purchaser)} 作出如下服务承诺，并免费提供增值服务。</p>`,
    '<h3>8.1 服务承诺</h3>',
    listHtml([
      '严格按采购文件与合同约定履约，不转包、不降低服务标准。',
      '项目团队主要成员保持稳定，未经采购人同意不随意更换。',
      '活动期间 7×24 小时响应，一般问题 30 分钟内响应、2 小时内给出处理方案。',
      '服务结束后 5 个工作日内提交完整资料与复盘报告。',
    ]),
    '<h3>8.2 增值服务</h3>',
    listHtml([
      '免费提供会前全流程演练与技术压力测试各一次。',
      '免费提供会后影像素材整理与会议资料电子归档一份。',
      '免费提供满意度问卷设计与数据统计报告。',
      '活动结束后一年内，采购人需要补取会议资料时提供协助。',
    ]),
    customized && excerpt ? `<p class="after-note"><strong>补充要求：</strong>${esc(excerpt)}</p>` : '',
  ].filter(Boolean).join('\n')
}

/**
 * 生成投标书文档（纯函数；自检可用固定 now）。
 * @param {object} opts
 * @param {object} opts.form 规范化后的表单
 * @param {object} opts.review buildBidReview 的结果
 * @param {number} [opts.version] 版本号
 * @param {boolean} [opts.smart] 是否已深化第 3 章
 * @param {boolean} [opts.customized] 是否已应用泛化定制
 * @param {Date} [opts.now] 生成时间
 */
export function buildBidDocument(opts = {}) {
  const form = { ...DEFAULT_FORM, ...(opts.form || {}) }
  const review = opts.review
  if (!review || !Array.isArray(review.items) || !Array.isArray(review.chapters)) throw new Error('buildBidDocument requires a review')
  const version = Number(opts.version) > 0 ? Math.round(Number(opts.version)) : (Number(review.version) > 0 ? Math.round(Number(review.version)) : 1)
  const smart = Boolean(opts.smart)
  const customized = Boolean(opts.customized)
  const now = opts.now instanceof Date ? opts.now : new Date()
  const generatedAt = now.toISOString()
  const generatedDate = dateCn(now)
  const quote = bidQuote(form)
  const upper = chineseUpperAmount(quote)
  const excerpt = feedbackExcerpt(review.feedbackEcho || '')
  const coverage = Number(review.summary && review.summary.coverage) || 0
  const title = `投标书（技术标）· ${form.projectName}`.slice(0, 200)
  const summary = `共 8 章 / 评分项覆盖 ${coverage}% / 报价 ¥${money(quote)} / 待补充 ${review.gaps.length} 项`

  const items = review.items
  const chapterTitles = review.chapters.map((c) => ({ no: c.no, title: c.title }))
  const chapterHtml = [
    chapterOneHtml({ form, customized, excerpt }),
    chapterTwoHtml({ form }),
    chapterThreeHtml({ form, smart: smart || (review.items[2] && review.items[2].status === 'covered') }),
    chapterFourHtml({ form }),
    chapterFiveHtml({ form, version }),
    chapterSixHtml({ form }),
    chapterSevenHtml({ form, quote, upper }),
    chapterEightHtml({ form, excerpt, customized }),
  ]
  const chaptersBlock = review.chapters.map((chapter, index) => {
    const def = review.items[index] || {}
    return [
      `<section class="chapter" id="chapter-${chapter.no}">`,
      `<div class="chapter-head"><span class="chap-no">第 ${esc(chapter.no)} 章</span><h2>${esc(chapter.title)}</h2><span class="chap-meta">评分项 ${esc(def.id || '')} · ${esc(def.maxScore == null ? '' : def.maxScore + ' 分')} · 约 ${esc(money(chapter.words))} 字</span></div>`,
      chapterHtml[index] || '',
      '</section>',
    ].join('\n')
  }).join('\n')

  const tocItems = chapterTitles.map((c) => `<li><span class="toc-no">第 ${esc(c.no)} 章</span><span class="toc-title">${esc(c.title)}</span><span class="toc-dots"></span><span class="toc-words">约 ${esc(money((review.chapters.find((x) => x.no === c.no) || {}).words || 0))} 字</span></li>`).join('')
  const letterPoints = [
    '完全响应采购文件所列采购需求与技术、商务要求，不存在重大偏离。',
    '按采购文件要求提供真实、有效的资格证明文件与业绩材料。',
    '中标后严格履行合同义务，接受采购人的监督与检查。',
    '承诺投标文件所载内容真实有效，并承担相应责任。',
  ].map((p) => `<li>${esc(p)}</li>`).join('')

  const scoreRows = review.items.map((item) => `<tr><td>${esc(item.id)} ${esc(item.title)}</td><td class="num">${esc(item.maxScore)} 分</td><td>${esc(item.chapter)} · ${esc(item.chapterTitle)}</td><td><span class="tag tag-${esc(item.status === 'covered' ? 'ok' : (item.status === 'partial' ? 'warn' : 'bad'))}">${esc(item.status === 'covered' ? '已覆盖' : (item.status === 'partial' ? '部分覆盖' : '待补充'))}</span></td></tr>`).join('')
  const qualRows = review.qualifications.map((q) => `<tr><td>${esc(q.label)}</td><td><span class="tag tag-${esc(q.status === 'ok' ? 'ok' : (q.status === 'warn' ? 'warn' : 'bad'))}">${esc(q.status === 'ok' ? '符合' : (q.status === 'warn' ? '待补充' : '缺失'))}</span></td><td>${esc(q.detail)}</td></tr>`).join('')
  // v1 的智慧会务缺口在文档里用中性表述，三项深化模块的完整名称只在第 3 章深化稿（v2 起）出现。
  const displayGaps = review.gaps.map((gap) => String(gap).replace('签到小程序 / AI 议程助理 / 大屏数据看板', '三项智慧会务深化模块'))
  const gapSummary = displayGaps.length
    ? `<ul class="points gap-points">${displayGaps.map((gap) => `<li>${esc(gap)}</li>`).join('')}</ul>`
    : '<p class="note">无待补充项。</p>'

  const html = `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>${esc(title)}</title>
<style>
  :root { --ink:#17212e; --muted:#5c6976; --line:#d9e1e9; --brand:#1f4e79; --brand-ink:#173a5c; --soft:#eef3f8; --paper:#ffffff; --cream:#faf9f4; --warn:#8a5511; --bad:#a3281b; --ok:#08694d; }
  * { box-sizing: border-box; }
  html, body { margin: 0; padding: 0; background: #edf1f5; color: var(--ink); font: 14px/1.78 -apple-system, "Segoe UI", "Microsoft YaHei", "PingFang SC", sans-serif; }
  .doc { max-width: 900px; margin: 0 auto; background: var(--paper); padding: 46px 56px 36px; box-shadow: 0 10px 36px rgba(23, 33, 46, .10); }
  .mock-strip { margin: 0 0 18px; padding: 7px 12px; border: 1px solid #ecd9ad; border-left: 4px solid #b5892e; border-radius: 6px; background: #fbf6e9; color: #6d5625; font-size: 12px; line-height: 1.6; }
  .cover { position: relative; padding: 26px 0 30px; border-bottom: 3px double #1f4e79; }
  .kicker { margin: 0 0 8px; color: var(--brand); font-size: 11px; font-weight: 700; letter-spacing: .18em; }
  .doc-kind { margin: 0 0 10px; color: #33495c; font-size: 15px; font-weight: 600; }
  .cover h1 { margin: 0 0 10px; font: 700 34px/1.32 "Songti SC", "STSong", "SimSun", Georgia, serif; letter-spacing: .01em; word-break: break-word; }
  .cover-sub { margin: 0; color: var(--muted); font-size: 13px; }
  .stamp { position: absolute; right: 2px; top: 8px; transform: rotate(-5deg); border: 2px solid #b5472f; color: #b5472f; border-radius: 8px; padding: 5px 11px; font-size: 13px; font-weight: 700; letter-spacing: .18em; opacity: .78; }
  .cover-facts { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 1px; margin: 26px 0 0; background: var(--line); border: 1px solid var(--line); border-radius: 10px; overflow: hidden; }
  .fact { background: var(--paper); padding: 10px 12px; min-width: 0; }
  .fact span { display: block; color: var(--muted); font-size: 11px; }
  .fact strong { display: block; margin-top: 2px; font-size: 13.5px; word-break: break-word; }
  section { margin-top: 28px; }
  h2 { margin: 0 0 12px; font: 700 20px/1.4 "Songti SC", "STSong", "SimSun", Georgia, serif; display: flex; align-items: center; gap: 8px; }
  h2 .no { display: inline-grid; place-items: center; width: 24px; height: 24px; border-radius: 6px; background: var(--soft); color: var(--brand); font-size: 11px; font-weight: 700; font-family: -apple-system, "Segoe UI", "Microsoft YaHei", sans-serif; }
  .letter { border: 1px solid var(--line); border-radius: 12px; padding: 20px 22px; background: var(--cream); }
  .letter h2 { margin-bottom: 10px; }
  .letter p { margin: 8px 0; font-size: 13.5px; }
  .letter ol { margin: 8px 0 10px; padding-left: 22px; }
  .letter li { margin: 4px 0; font-size: 13px; }
  .sign { margin-top: 16px !important; text-align: right; color: #33495c; line-height: 2; }
  .toc-list { margin: 0; padding: 0; list-style: none; border-top: 1px solid var(--ink); }
  .toc-list li { display: flex; align-items: baseline; gap: 8px; padding: 8px 0; border-bottom: 1px solid var(--line); }
  .toc-no { flex: none; width: 58px; color: var(--brand); font-size: 12px; font-weight: 700; }
  .toc-title { font-size: 13.5px; font-weight: 600; }
  .toc-dots { flex: 1 1 auto; border-bottom: 1px dotted #aebbc8; transform: translateY(-3px); }
  .toc-words { flex: none; color: var(--muted); font-size: 11px; }
  .doc-meta { margin: 10px 0 0; color: var(--muted); font-size: 12px; }
  .chapter { border-top: 1px solid var(--line); padding-top: 24px; }
  .chapter-head { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 10px; margin-bottom: 10px; }
  .chap-no { flex: none; font-size: 12px; font-weight: 700; color: var(--brand-ink); background: var(--soft); border-radius: 6px; padding: 2px 8px; }
  .chapter-head h2 { margin: 0; font-size: 22px; flex: 1 1 auto; }
  .chap-meta { flex: 1 0 100%; color: var(--muted); font-size: 11px; }
  h3 { margin: 18px 0 6px; font-size: 15px; color: #223d55; }
  p { margin: 7px 0; }
  .points { margin: 6px 0 8px; padding-left: 21px; }
  .points li { margin: 3px 0; font-size: 13px; }
  .after-note, .feedback-note { border-left: 3px solid #b5892e; background: #fbf7ec; padding: 8px 12px; border-radius: 0 8px 8px 0; font-size: 12.5px; color: #5c4b25; }
  .note { color: var(--muted); font-size: 12px; }
  .data-table { width: 100%; border-collapse: collapse; margin: 8px 0 12px; font-size: 12.5px; }
  .data-table th { text-align: left; background: #eef3f8; color: #274158; font-weight: 700; padding: 8px 10px; border: 1px solid var(--line); }
  .data-table td { padding: 8px 10px; border: 1px solid var(--line); vertical-align: top; }
  .data-table.compact td, .data-table.compact th { padding: 6px 8px; font-size: 12px; }
  .data-table .num { text-align: right; white-space: nowrap; }
  .data-table .total { color: var(--brand); font-weight: 800; }
  .quote-table td:first-child { width: 28%; color: #33495c; font-weight: 600; }
  .tag { display: inline-block; border-radius: 999px; padding: 1px 8px; font-size: 11px; font-weight: 700; white-space: nowrap; border: 1px solid transparent; }
  .tag-ok { color: var(--ok); background: #e8f5ef; border-color: #c5e5d8; }
  .tag-warn { color: var(--warn); background: #fdf2dd; border-color: #efd9ad; }
  .tag-bad { color: var(--bad); background: #fdebe8; border-color: #f3c7c1; }
  .case { border: 1px solid var(--line); border-radius: 10px; padding: 11px 14px; margin: 8px 0; background: #fcfdfe; }
  .case.pending { border-style: dashed; color: var(--muted); background: #fbfaf5; }
  .case-head { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 8px; }
  .case-no { flex: none; font-size: 11px; font-weight: 700; color: var(--brand-ink); background: var(--soft); border-radius: 6px; padding: 1px 7px; }
  .case-head h4 { margin: 0; font-size: 13.5px; }
  .case-meta { display: grid; grid-template-columns: 1fr 1fr; gap: 4px 18px; margin: 8px 0 0; }
  .case-meta div { display: flex; gap: 8px; min-width: 0; }
  .case-meta dt { flex: none; color: var(--muted); font-size: 11.5px; }
  .case-meta dd { margin: 0; font-size: 12px; word-break: break-word; }
  .gap-points li { color: #7b4b0c; }
  .foot { margin-top: 30px; padding-top: 16px; border-top: 1px solid var(--line); color: #566472; font-size: 12px; }
  .foot .disclaimer { color: #4b3b14; font-weight: 700; }
  .foot .meta-line { margin-top: 5px; color: #84919e; font-size: 11px; }
  @page { size: A4; margin: 16mm 14mm; }
  @media print {
    html, body { background: #fff; }
    .doc { max-width: none; padding: 0; box-shadow: none; }
    .cover, .toc-block { break-after: page; }
    .chapter { break-before: auto; }
    h2, h3, .chapter-head { break-after: avoid; }
    .case, .letter { break-inside: avoid; }
  }
  @media (max-width: 700px) {
    html, body { background: #fff; }
    .doc { padding: 22px 18px 22px; box-shadow: none; }
    .cover h1 { font-size: 26px; }
    .stamp { position: static; display: inline-block; margin-top: 10px; transform: none; }
    .cover-facts { grid-template-columns: 1fr 1fr; }
    .case-meta { grid-template-columns: 1fr; }
    .letter { padding: 15px 15px; }
    h2 { font-size: 18px; }
  }
</style>
</head>
<body>
<main class="doc">
  <p class="mock-strip"><strong>mock 演示数据，仅用于流程演示，不构成真实投标或法务意见。</strong> 本文件由标书编制助手自动生成，项目、采购人、业绩与报价均为自造示例。</p>

  <header class="cover">
    <p class="kicker">MOVO · 标书编制助手</p>
    <p class="doc-kind">投标书（技术标）</p>
    <h1>${esc(form.projectName)}</h1>
    <p class="cover-sub">投标文件编制稿 · 版本 v${esc(version)}（第 ${esc(version)} 版）</p>
    <div class="stamp">mock 演示</div>
    <div class="cover-facts">
      <div class="fact"><span>项目名称</span><strong>${esc(form.projectName)}</strong></div>
      <div class="fact"><span>采购人</span><strong>${esc(form.purchaser)}</strong></div>
      <div class="fact"><span>投标主体</span><strong>${esc(form.bidder)}</strong></div>
      <div class="fact"><span>投标截止时间</span><strong>${esc(form.bidDeadline)}</strong></div>
      <div class="fact"><span>标书类型</span><strong>${esc(form.bidType)}</strong></div>
      <div class="fact"><span>版本</span><strong>v${esc(version)} · 第 ${esc(version)} 版</strong></div>
    </div>
  </header>

  <section class="letter" id="bid-letter">
    <h2>投标函</h2>
    <p>致：${esc(form.purchaser)}</p>
    <p>我方 ${esc(form.bidder)} 已认真研究「${esc(form.projectName)}」的采购需求，愿意按照采购文件要求提供相关服务，并郑重承诺：</p>
    <ol>${letterPoints}</ol>
    <p>我方投标报价为人民币 ¥${esc(money(quote))}（大写：${esc(upper)}），报价含税，具体见本文件报价表。</p>
    <p class="sign">投标主体：${esc(form.bidder)}（盖章）<br />日期：${esc(generatedDate)}</p>
  </section>

  <section class="toc-block" id="toc">
    <h2>目录</h2>
    <ol class="toc-list">${tocItems}</ol>
    <p class="doc-meta">共 8 章 · 约 ${esc(money(review.summary.wordCount))} 字 · 评分项自评覆盖率 ${esc(coverage)}% · 待补充 ${esc(review.gaps.length)} 项 · 版本 v${esc(version)}</p>
  </section>

  ${chaptersBlock}

  <section id="score-index">
    <h2>评分项响应索引表</h2>
    <table class="data-table"><thead><tr><th>评分项</th><th>分值</th><th>对应章节</th><th>自评状态</th></tr></thead><tbody>${scoreRows}</tbody></table>
    <p class="note">自评状态为依据 mock 审校规则生成的演示数据，不代表真实评审结论。</p>
  </section>

  <section id="qualification-index">
    <h2>资格证明清单表</h2>
    <table class="data-table"><thead><tr><th>资格条件</th><th>状态</th><th>说明</th></tr></thead><tbody>${qualRows}</tbody></table>
    <p class="note">以上资格条件与证明材料为 mock 演示数据，正式投标前须由人工与法务复核。</p>
  </section>

  <section id="quote-table">
    <h2>报价表</h2>
    <table class="data-table quote-table"><thead><tr><th>项目</th><th>金额 / 说明</th></tr></thead><tbody>
      <tr><td>采购预算</td><td class="num">¥${esc(money(form.budget))}</td></tr>
      <tr><td>投标报价（含税）</td><td class="num total">¥${esc(money(quote))}</td></tr>
      <tr><td>报价大写</td><td>${esc(upper)}</td></tr>
      <tr><td>报价比例</td><td>采购预算的 94%</td></tr>
      <tr><td>报价说明</td><td>含税；mock 演示数据，仅用于流程演示</td></tr>
    </tbody></table>
    <p class="note">总价 = 采购预算 × 94%（整数元）。报价为 mock 演示数据，不构成真实报价或要约。</p>
  </section>

  <section id="gaps-summary">
    <h2>资格待补充与风险提示</h2>
    ${gapSummary}
    <p class="note">本表为内部审校参考，正式投标前须由人工与法务复核并补齐材料。</p>
  </section>

  <section id="service-promise">
    <h2>服务承诺与增值服务</h2>
    <p>我方就「${esc(form.projectName)}」作出服务承诺：严格按照采购文件与合同履约，主要成员稳定，活动期间 7×24 小时响应，活动结束后 5 个工作日内提交完整资料与复盘报告。</p>
    <p>增值服务包括：免费提供会前全流程演练与技术压力测试各一次、会后影像素材整理与会议资料电子归档一份、满意度问卷设计与数据统计报告。详见第 8 章。</p>
  </section>

  <section id="quality-plan">
    <h2>质量保障与应急预案</h2>
    <p>质量保障实行“三级质量检查 + 双人复核 + 现场巡检”：工作组自检、项目经理复检、质量组抽检，关键信息双人核对，会场定时巡查。应急预案覆盖嘉宾临时变动、设备故障、极端天气、人员缺位、网络与数据异常等场景，并明确预防措施与响应动作。详见第 6 章。</p>
  </section>

  <footer class="foot">
    <div class="disclaimer">本文件由 mock 演示数据自动生成，仅用于流程演示，不构成真实投标文件或法律意见。</div>
    <div class="meta-line">生成日期：${esc(generatedDate)} · 版本 v${esc(version)} · 报价 ¥${esc(money(quote))} · 全稿约 ${esc(money(review.summary.wordCount))} 字</div>
  </footer>
</main>
</body>
</html>`

  return { title, summary, html, quote, budget: Number(form.budget) || 0, version, coverage, generatedAt, generatedDate }
}

// ---------------------------------------------------------------------------
// mock 服务（真实 HTTP；内存 ticket 状态）
// ---------------------------------------------------------------------------
/**
 * 创建标书编制 mock 业务服务。options 全部可选：port, host, gatewayBaseUrl, pushEnabled,
 * initialDelayMs, stepMs, pushMaxAttempts, pushRetryMs, fetchImpl, quiet。
 */
export function createBidService(options = {}) {
  const env = process.env
  const config = {
    port: options.port ?? Number(env.PORT || 17895),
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
  const log = (...args) => { if (!config.quiet) console.log('[bid-mock]', ...args) }
  const tickets = new Map() // ticketId -> ticket record
  let seq = 0

  function newTicketId() {
    const d = new Date()
    const stamp = `${d.getFullYear()}${pad2(d.getMonth() + 1)}${pad2(d.getDate())}`
    for (let i = 0; i < 20; i += 1) {
      const id = `bid-${stamp}-${crypto.randomBytes(4).toString('hex').toUpperCase()}`
      if (!tickets.has(id)) return id
    }
    return `bid-${stamp}-${crypto.randomBytes(6).toString('hex').toUpperCase().slice(0, 8)}`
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
        ticketId: jobId,
        revision: ticket.version,
        projectName: ticket.form.projectName,
        bidType: ticket.form.bidType,
        budget: ticket.form.budget,
        reviewReady: step.status === 'done',
        mock: true,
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

  function applyStep(ticket, step) {
    ticket.percent = step.percent
    ticket.stage = step.stage
    ticket.status = step.status === 'done' ? 'done' : 'running'
    ticket.updatedAt = nowIso()
  }
  function finalize(ticket) {
    ticket.done = true
    ticket.doneAt = nowIso()
    ticket.status = 'done'
    ticket.percent = 100
    ticket.stage = PROGRESS_PLAN[PROGRESS_PLAN.length - 1].stage
    ticket.updatedAt = ticket.doneAt
  }

  function scheduleProgress(ticket, { push }) {
    const run = async () => {
      try {
        if (!push) {
          for (const step of PROGRESS_PLAN) applyStep(ticket, step)
          finalize(ticket)
          return
        }
        await sleep(config.initialDelayMs)
        for (let i = 0; i < PROGRESS_PLAN.length; i += 1) {
          const step = PROGRESS_PLAN[i]
          if (i > 0) await sleep(config.stepMs)
          applyStep(ticket, step)
          const record = await pushProgress(ticket, step)
          ticket.progressLog.push(record)
          if (!record.ok) {
            log(`progress push failed for ${ticket.ticketId} @${step.percent}%: HTTP ${record.httpStatus} ${record.error || ''}`)
            if (record.httpStatus === 403) break
          }
          if (step.status === 'done' && record.ok) {
            finalize(ticket)
            return
          }
        }
        if (!ticket.done) {
          // 推送失败也要让业务闭环（结果可被 bid_review 取到），记录里仍有 ok 版本。
          ticket.pushIncomplete = true
          finalize(ticket)
          log(`progress for ${ticket.ticketId} finished without a confirmed 100% push`)
        }
      } catch (err) {
        ticket.error = String((err && err.stack) || err).slice(0, 500)
        ticket.status = 'failed'
        ticket.done = true
        ticket.doneAt = nowIso()
        log(`progress scheduler crashed for ${ticket.ticketId}:`, ticket.error)
      }
    }
    ticket.progressPromise = run()
    return ticket.progressPromise
  }

  async function waitDone(ticket, waitSeconds) {
    const bounded = Math.max(0, Math.min(25, Number(waitSeconds) || 0))
    const deadline = Date.now() + bounded * 1000
    while (!ticket.done && Date.now() < deadline) await sleep(50)
    return ticket.done
  }

  function publicReview(ticket, echoOverride) {
    const stored = ticket.review || {}
    const echo = ticket.feedback || echoOverride || ''
    return {
      ok: true,
      ticketId: ticket.ticketId,
      title: stored.title || REVIEW_TITLE,
      subtitle: stored.subtitle || '',
      version: stored.version || ticket.version,
      summary: JSON.parse(JSON.stringify(stored.summary || {})),
      items: JSON.parse(JSON.stringify(stored.items || [])),
      qualifications: JSON.parse(JSON.stringify(stored.qualifications || [])),
      gaps: JSON.parse(JSON.stringify(stored.gaps || [])),
      chapters: JSON.parse(JSON.stringify(stored.chapters || [])),
      feedbackEcho: echo,
      requestedAt: ticket.createdAt,
      generatedAt: ticket.doneAt,
      message: '投标审校看板已生成，请查看评分项覆盖情况并确认审校或提出修改要求。',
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

  /** 兼容运行时把参数包在 arguments / args / input 里的形状（正常 external HTTP 是平铺 body）。 */
  function unwrapArgs(body) {
    let out = body && typeof body === 'object' ? { ...body } : {}
    const candidates = []
    for (const key of ['arguments', 'args', 'input', 'params']) {
      const value = out[key]
      if (typeof value === 'string') {
        try { const parsed = JSON.parse(value); if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) candidates.push(parsed) } catch { /* ignore */ }
      } else if (value && typeof value === 'object' && !Array.isArray(value)) {
        candidates.push(value)
      }
    }
    for (const extra of candidates) out = { ...out, ...extra }
    return out
  }

  function send(res, status, payload) {
    res.writeHead(status, { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store', 'x-content-type-options': 'nosniff' })
    res.end(JSON.stringify(payload))
  }

  const server = http.createServer(async (req, res) => {
    let url
    try { url = new URL(req.url || '/', 'http://mock.local') } catch { return send(res, 400, { ok: false, code: 'bad_request', message: '非法请求地址' }) }
    const method = String(req.method || 'GET').toUpperCase()
    const pathname = url.pathname.replace(/\/+$/, '') || '/'
    try {
      if (method === 'GET' && pathname === '/health') {
        return send(res, 200, {
          ok: true,
          service: SERVICE_NAME,
          port: config.port,
          jobs: tickets.size,
          pushEnabled: config.pushEnabled,
          gatewayBaseUrl: config.gatewayBaseUrl,
          scoring: SCORE_DEFS.map((s) => `${s.id}:${s.maxScore}`),
          time: nowIso(),
        })
      }

      if (method === 'POST' && pathname === '/api/bid/open-form') {
        const body = unwrapArgs(await readBody(req))
        const extracted = extractBidRequirement(body)
        return send(res, 200, {
          ok: true,
          title: '确认投标需求',
          pageId: 'bid-form',
          mode: 'prepared',
          formData: extracted.formData,
          source: { used: extracted.used, briefChars: extracted.rawChars },
          message: '投标需求已整理为表单预填，请用户核对/补充后提交。',
        })
      }

      if (method === 'POST' && pathname === '/api/bid/propose') {
        const body = unwrapArgs(await readBody(req))
        const resolved = resolveProposeForm(body)
        if (resolved.errors.length || !resolved.form) {
          return send(res, 200, {
            ok: false,
            code: 'invalid_request',
            message: `投标书编制参数不完整：${resolved.errors.map((e) => e.message).join('；')}`,
            fields: resolved.errors,
          })
        }
        const previousTicketId = text(body.previousTicketId ?? body.previous_ticket_id ?? body.ticketId, 128)
        const previous = previousTicketId ? tickets.get(previousTicketId) : null
        const feedback = text(body.feedback ?? body.instruction ?? '', 1000)
        const version = previous ? previous.version + 1 : 1
        const form = { ...resolved.form }
        const parsedFeedback = parseFeedback(feedback)
        const smart = Boolean((previous && previous.smart) || parsedFeedback.smart)
        const customized = Boolean((previous && previous.customized) || parsedFeedback.custom)
        if (parsedFeedback.budgetFromText !== null) form.budget = parsedFeedback.budgetFromText
        else if (previous && !resolved.meta.budgetProvided) form.budget = previous.form.budget
        const budget = form.budget
        const noPush = String(req.headers['x-mock-no-push'] || '') === '1'
        const ticketId = newTicketId()
        const callbackToken = `cbt_${crypto.randomBytes(16).toString('hex')}`
        const createdAt = nowIso()
        seq += 1
        const review = buildBidReview({ form, version, smart, customized, feedbackEcho: feedback })
        const ticket = {
          ticketId, callbackToken, createdAt, updatedAt: createdAt, doneAt: null, done: false,
          status: 'queued', stage: PROGRESS_PLAN[0].stage, percent: 0,
          form, feedback, version, previousTicketId: previous ? previous.ticketId : '', source: resolved.source, seq,
          smart, customized, budgetFromFeedback: parsedFeedback.budgetFromText,
          review,
          progressLog: [], pushIncomplete: false,
        }
        tickets.set(ticketId, ticket)
        log(`propose ${ticketId} version=${version} ${form.projectName} budget=${budget}${feedback ? ` feedback=${feedback.slice(0, 40)}` : ''}${smart ? ' smart' : ''}${customized ? ' custom' : ''}`)
        scheduleProgress(ticket, { push: config.pushEnabled && !noPush })
        return send(res, 200, {
          ok: true,
          ticketId,
          callbackToken,
          jobTitle: JOB_TITLE,
          title: '标书编制中',
          status: 'queued',
          stage: ticket.stage,
          percent: 0,
          version,
          previousTicketId: ticket.previousTicketId,
          feedback,
          feedbackEcho: feedback,
          budget,
          form: JSON.parse(JSON.stringify(form)),
          estimatedSeconds: Math.round(((noPush ? 0 : config.initialDelayMs) + config.stepMs * (PROGRESS_PLAN.length - 1)) / 1000),
          message: `标书编制任务已创建（${ticketId}）。进度会实时更新在进度卡上；完成后请调用 bid_review(ticketId, waitSeconds:25) 取投标审校看板。`,
          createdAt,
        })
      }

      if (method === 'POST' && pathname === '/api/bid/review') {
        const body = unwrapArgs(await readBody(req))
        const ticketId = text(body.ticketId ?? body.ticket_id, 128)
        const ticket = tickets.get(ticketId)
        if (!ticket) {
          return send(res, 200, { ok: false, code: 'not_found', ticketId, message: '未找到该标书编制任务，请重新调用 bid_propose 开始编制。' })
        }
        const waitSeconds = body.waitSeconds
        if (waitSeconds !== undefined && waitSeconds !== null && Number(waitSeconds) > 0) await waitDone(ticket, Number(waitSeconds))
        if (!ticket.done) {
          return send(res, 200, {
            ok: false, pending: true, code: 'pending', ticketId,
            status: ticket.status, stage: ticket.stage, percent: ticket.percent,
            message: '标书编制中，请稍候',
          })
        }
        if (ticket.status === 'failed' || !ticket.review) {
          return send(res, 200, { ok: false, code: 'generation_failed', ticketId, message: '标书编制失败，请重新调用 bid_propose 再试一次。' })
        }
        const echo = text(body.feedback ?? '', 1000)
        return send(res, 200, publicReview(ticket, echo))
      }

      if (method === 'POST' && pathname === '/api/bid/assemble') {
        const body = unwrapArgs(await readBody(req))
        const ticketId = text(body.ticketId ?? body.ticket_id, 128)
        const ticket = tickets.get(ticketId)
        if (!ticket) return send(res, 400, { ok: false, code: 'not_found', error: `未找到该标书编制任务（${ticketId || '未提供 ticketId'}），请重新编制后再生成标书。`, message: '未找到该标书编制任务，请重新编制后再生成标书。' })
        if (!ticket.done) return send(res, 400, { ok: false, code: 'pending', error: '标书编制尚未完成，请稍候再生成投标书。', message: '标书编制尚未完成，请稍候再生成投标书。' })
        if (!ticket.review) return send(res, 400, { ok: false, code: 'generation_failed', error: '标书审校结果不可用，请重新编制后再生成标书。', message: '标书审校结果不可用，请重新编制后再生成标书。' })
        const doc = buildBidDocument({
          form: ticket.form,
          review: ticket.review,
          version: ticket.version,
          smart: ticket.smart,
          customized: ticket.customized,
        })
        log(`assemble ${ticketId} version=${ticket.version} quote=${doc.quote} chars=${doc.html.length}`)
        return send(res, 200, {
          ok: true,
          ticketId,
          title: doc.title,
          summary: doc.summary,
          html: doc.html,
          version: ticket.version,
          budget: doc.budget,
          quote: doc.quote,
          coverage: doc.coverage,
          generatedAt: doc.generatedAt,
          generatedDate: doc.generatedDate,
        })
      }

      if (pathname.startsWith('/api/bid/')) return send(res, 404, { ok: false, code: 'not_found', message: '接口不存在' })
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
    server, config, tickets,
    async start() {
      await new Promise((resolve, reject) => {
        server.once('error', reject)
        server.listen(config.port, config.host, () => { server.off('error', reject); resolve() })
      })
      const addr = server.address()
      const port = addr && typeof addr === 'object' ? addr.port : config.port
      config.port = port
      return { port, host: config.host, url: `http://127.0.0.1:${port}` }
    },
    async stop() {
      await Promise.allSettled([...tickets.values()].map((t) => t.progressPromise || Promise.resolve()))
      await new Promise((resolve) => server.close(() => resolve()))
    },
  }
}

async function main() {
  const service = createBidService()
  const { port } = await service.start()
  console.log(`[bid-mock] listening on http://${service.config.host}:${port} (gateway=${service.config.gatewayBaseUrl}, push=${service.config.pushEnabled})`)
  console.log('[bid-mock] routes: GET /health | POST /api/bid/open-form | POST /api/bid/propose | POST /api/bid/review | POST /api/bid/assemble')
  const shutdown = async (signal) => {
    console.log(`[bid-mock] ${signal} received, shutting down…`)
    try { await service.stop() } catch { /* ignore */ }
    process.exit(0)
  }
  process.on('SIGINT', () => { void shutdown('SIGINT') })
  process.on('SIGTERM', () => { void shutdown('SIGTERM') })
}

if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url) {
  main().catch((err) => { console.error('[bid-mock] fatal:', err); process.exit(1) })
}
