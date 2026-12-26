#!/usr/bin/env node
// 团队出行方案比选 · 本地 mock 业务服务（T-0101 / 工单 #4；宿主机端口 17894）
//
// 「业务接口不感知 UI」：所有响应都是业务 JSON，永远没有 __movo_ui；
// 由业务 Agent 版本里的 uiBindings 映射出 open_form / job / custom.tripOptions / artifact。
// 不 import 任何 MOVO 平台代码，也不需要 DSH 插件。
//
// 启动：node scripts/trip-demo/mock-service.mjs
// 环境变量：
//   PORT                        监听端口，默认 17894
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
//   POST /api/trip/open-form                 用户需求要点 → {ok, formData:{…预填}, title, pageId}
//   POST /api/trip/propose                   表单值/需求要点 + 可选 feedback → {ok, ticketId, callbackToken, jobTitle, …}
//   POST /api/trip/options                   取方案（可 waitSeconds 长轮询）→ pending / options[3]
//   POST /api/trip/confirm                   生成出团确认书 → {ok, title, summary, html}（未知 ticket/option → 400）
// 进度推送：POST {MOVO_GATEWAY_URL}/askai-api/api/jobs/{ticketId}/progress  Header: x-movo-job-token: <callbackToken>
//
// 仅测试用：请求头 x-mock-no-push: 1 → 本次生成跳过真实推送并立即完成（setup / e2e-smoke 用；工具调用不会带这个头）。
import http from 'node:http'
import crypto from 'node:crypto'
import { pathToFileURL } from 'node:url'

export const SERVICE_NAME = 'trip-demo-mock'
export const JOB_TITLE = '方案生成进度'
export const OPTIONS_TITLE = '出行方案比选'
export const OPTIONS_SUBTITLE = '同一组出行条件下，三套取舍不同的路线。选一套，即可生成出团确认书。'
export const INTERESTS = ['自然风光', '温泉康养', '人文古迹', '美食体验', '亲子']
export const MAX_BODY_BYTES = 256 * 1024
const TICKET_RE = /^trip-\d{8}-[A-F0-9]{8}$/

/** 8 个阶段：收集需求 → 筛选目的地 → 比较交通 → 匹配酒店 → 组合行程 → 核价 → 生成方案 → 完成（5→100）。 */
export const PROGRESS_PLAN = [
  { percent: 5, status: 'running', stage: '收集需求', code: 'collect' },
  { percent: 18, status: 'running', stage: '筛选目的地', code: 'destinations' },
  { percent: 32, status: 'running', stage: '比较交通', code: 'transport' },
  { percent: 46, status: 'running', stage: '匹配酒店', code: 'hotels' },
  { percent: 60, status: 'running', stage: '组合行程', code: 'itinerary' },
  { percent: 74, status: 'running', stage: '核价', code: 'pricing' },
  { percent: 88, status: 'running', stage: '生成方案', code: 'compose' },
  { percent: 100, status: 'done', stage: '完成', code: 'done' },
]

export const DEFAULT_FORM = {
  departureCity: '上海',
  destination: '杭州',
  days: 3,
  people: 4,
  budget: 2000,
  interests: [],
}

const OPTION_IDS = ['A', 'B', 'C']
const DAY_TITLES_MAX = 30
const THEME_CATALOG = {
  classic: {
    label: '经典',
    premium: 0,
    names: ['经典城市漫游', '自然山水轻户外', '人文寻味深度线'],
    taglines: [
      '第一次来最稳妥：地标、老街与慢节奏一次收齐，团队出行更省心。',
      '多一点风景，少一点打卡；适合想走走看看的团队。',
      '博物馆、老街与本地味道，慢下来读一座城。',
    ],
    titles: [
      ['城市地标 · 初次见面', '博物馆与老街', '湖畔慢行 · 咖啡时间', '本地市集 · 自由探索'],
      ['山野轻徒步 · 呼吸新鲜空气', '湖畔骑行 · 风景线', '茶园漫步 · 轻户外', '日落观景 · 自由活动'],
      ['博物馆 · 城市脉络', '古城老街 · 寻味', '手作体验 · 在地文化', '夜市烟火 · 慢游'],
    ],
    highlights: [
      ['核心地标一次打卡', '舒适酒店连住', '含 2 顿本地特色餐', '全程专车接送'],
      ['自然风光轻徒步', '景区首道门票', '近郊民宿体验', '小团节奏更自在'],
      ['博物馆深度讲解', '老街美食探店', '人文主题住宿', '小团慢节奏'],
    ],
    summary: '以城市地标与老街为主线，步行和车程搭配，留出自由活动时间。',
  },
  hotspring: {
    label: '温泉康养',
    premium: 260,
    names: ['温泉康养轻享线', '山野温泉私汤线', '湖景温泉度假线'],
    taglines: [
      '把节奏放慢，住进温泉里；适合想好好休息的团队。',
      '山林、汤池与私汤时光，疗愈感更强。',
      '湖畔温泉加轻人文，泡汤和风景两不误。',
    ],
    titles: [
      ['温泉康养 · 泡汤放松', '山居温泉 · 私汤时光', '温泉小镇 · 慢生活', '汤泉理疗 · 舒缓身心'],
      ['山野温泉 · 森林汤池', '露天温泉 · 山景泡汤', '温泉徒步 · 轻户外', '温泉民宿 · 静养'],
      ['湖景温泉 · 湖畔泡汤', '温泉古镇 · 人文慢游', '私汤民宿 · 美食搭配', '温泉夜市 · 自由体验'],
    ],
    highlights: [
      ['温泉门票与泡汤体验', '舒适酒店连住', '含 2 顿本地特色餐', '全程专车接送'],
      ['山野温泉 · 森林汤池', '景区首道门票', '温泉民宿体验', '小团节奏更自在'],
      ['湖景温泉 · 湖畔泡汤', '古镇美食探店', '温泉主题住宿', '小团慢节奏'],
    ],
    summary: '泡汤前后留足休息时间，建议自备泳衣；当晚入住温泉酒店或同等级住宿。',
  },
  nature: {
    label: '自然风光',
    premium: 80,
    names: ['山水自然轻徒步', '湖光山色慢行线', '森林氧吧深度线'],
    taglines: [
      '把时间交给山水，适合喜欢户外的团队。',
      '少走一点路，多看一点风景；节奏轻松。',
      '住进森林里，认真呼吸几天。',
    ],
    titles: [
      ['山野轻徒步 · 呼吸新鲜空气', '湖畔骑行 · 风景线', '茶园漫步 · 轻户外', '日落观景 · 自由活动'],
      ['湖光山色 · 慢行', '森林步道 · 听风', '溪谷探幽 · 亲水', '观景点 · 日落时分'],
      ['森林氧吧 · 轻徒步', '高山草甸 · 野餐', '溪边咖啡 · 放空', '林间星空 · 自由活动'],
    ],
    highlights: [
      ['自然风光轻徒步', '景区首道门票', '近郊民宿体验', '小团节奏更自在'],
      ['湖景步道慢行', '景区首道门票', '湖边民宿体验', '小团节奏更自在'],
      ['森林步道深度游', '景区首道门票', '山间木屋体验', '小团节奏更自在'],
    ],
    summary: '以自然风光为主线，步行强度适中，预留拍照和休息时间。',
  },
  culture: {
    label: '人文古迹',
    premium: 60,
    names: ['人文古迹寻访线', '博物馆与老街线', '历史名城深度线'],
    taglines: [
      '在博物馆和老街里把一座城读懂。',
      '文物、建筑与市井生活交替出现，不赶场。',
      '适合对历史与地方文化有兴趣的团队。',
    ],
    titles: [
      ['博物馆 · 城市脉络', '古城老街 · 寻味', '手作体验 · 在地文化', '夜市烟火 · 慢游'],
      ['博物馆深度讲解', '历史建筑漫步', '老街手作体验', '地方戏曲 · 晚间自由'],
      ['历史名城 · 城墙漫步', '古城遗址 · 讲解', '传统市集 · 寻宝', '夜色老城 · 慢游'],
    ],
    highlights: [
      ['博物馆深度讲解', '老街美食探店', '人文主题住宿', '小团慢节奏'],
      ['专业讲解随行', '重点场馆预约', '老城主题住宿', '小团慢节奏'],
      ['古迹门票与讲解', '古城内步行游览', '特色客栈体验', '小团慢节奏'],
    ],
    summary: '以人文古迹与博物馆为主线，讲解与自由参观结合。',
  },
  food: {
    label: '美食体验',
    premium: 70,
    names: ['本地美食寻味线', '街头小吃暴走线', '烟火市集慢游线'],
    taglines: [
      '把当地味道排进行程，边走边吃。',
      '小吃、夜市与老字号一次打卡。',
      '上午看风景，下午钻进市集。',
    ],
    titles: [
      ['老街早餐 · 城市醒来', '本地菜馆 · 招牌菜', '夜市小吃 · 自由探索', '市集采买 · 手信时间'],
      ['街头小吃 · 边走边吃', '老字号 · 经典味道', '菜市场漫步 · 烟火气', '夜市 · 自由觅食'],
      ['早茶时光 · 慢慢吃', '地方风味 · 厨艺体验', '市集寻味 · 手作', '夜宵地图 · 自由选择'],
    ],
    highlights: [
      ['本地菜馆 2 顿正餐', '老街美食探店', '美食主题住宿', '小团慢节奏'],
      ['街头小吃体验', '老字号套餐', '市中心酒店', '小团慢节奏'],
      ['早茶与地方风味', '市集寻味体验', '老城特色住宿', '小团慢节奏'],
    ],
    summary: '以本地味道为主线，正餐和小吃搭配，留出自选觅食时间。',
  },
  family: {
    label: '亲子',
    premium: 130,
    names: ['亲子轻松欢乐线', '自然亲子研学线', '乐园亲子度假线'],
    taglines: [
      '节奏慢一点、休息多一点，大人孩子都不累。',
      '在自然里边玩边学，适合带孩子同行。',
      '乐园加度假酒店，孩子放电大人放松。',
    ],
    titles: [
      ['抵达 · 亲子轻松开场', '亲子乐园 · 欢乐半天', '公园野餐 · 自由活动', '手工体验 · 温馨收尾'],
      ['自然课堂 · 认识植物', '亲子农场 · 采摘体验', '小溪玩水 · 安全戏水', '亲子手作 · 自然笔记'],
      ['乐园 · 亲子欢乐日', '度假酒店 · 泳池时光', '亲子剧场 · 互动演出', '自由活动 · 轻松返程'],
    ],
    highlights: [
      ['亲子友好行程', '儿童体验项目', '亲子主题住宿', '全程专车接送'],
      ['自然研学体验', '亲子农场活动', '家庭房住宿', '小团节奏更自在'],
      ['亲子乐园门票', '儿童友好餐饮', '度假酒店连住', '全程专车接送'],
    ],
    summary: '行程节奏放缓、休息点加密，优先选择亲子友好设施与餐厅。',
  },
}

function nowIso() { return new Date().toISOString() }
function sleep(ms) { return new Promise((resolve) => setTimeout(resolve, Math.max(0, Number(ms) || 0))) }
function text(value, max) { return String(value == null ? '' : value).trim().slice(0, max) }
function round10(n) { return Math.round(Number(n) / 10) * 10 }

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

function pad2(n) { return String(n).padStart(2, '0') }
function isoDate(d) { return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}` }
function defaultStartDate() {
  const d = new Date()
  d.setDate(d.getDate() + 7)
  return isoDate(d)
}
function dateCn(value) {
  const d = value instanceof Date ? value : new Date(value)
  if (Number.isNaN(d.getTime())) return ''
  return `${d.getFullYear()}年${d.getMonth() + 1}月${d.getDate()}日`
}
function money(n) { return String(Math.round(Number(n) || 0)).replace(/\B(?=(\d{3})+(?!\d))/g, ',') }

function clampInt(value, min, max) {
  const n = Math.floor(Number(value))
  if (!Number.isFinite(n)) return null
  if (n < min || n > max) return null
  return n
}

function chineseCount(token) {
  const s = String(token || '').trim()
  if (/^\d+$/.test(s)) return Number(s)
  const map = { 一: 1, 二: 2, 两: 2, 三: 3, 四: 4, 五: 5, 六: 6, 七: 7, 八: 8, 九: 9, 十: 10 }
  if (s === '十') return 10
  if (s.length === 1) return map[s] || null
  if (s.length === 2 && s[0] === '十') return 10 + (map[s[1]] || 0)
  if (s.length === 2 && s[1] === '十') return (map[s[0]] || 0) * 10
  return null
}

/** 把日期输入规范成 YYYY-MM-DD；无法识别返回 ''。 */
export function normalizeDate(value) {
  const s = String(value == null ? '' : value).trim()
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

/** 兴趣偏好归一化：只保留 5 个合法值，去重。 */
export function normalizeInterests(value) {
  const raw = Array.isArray(value) ? value : (typeof value === 'string' ? value.split(/[、,，;；\s]+/) : [])
  const out = []
  for (const item of raw) {
    const v = text(item, 20)
    if (INTERESTS.includes(v) && !out.includes(v)) out.push(v)
  }
  return out
}

function budgetFromValue(value) {
  if (value === undefined || value === null || String(value).trim() === '') return null
  const n = Number(value)
  if (!Number.isFinite(n) || n < 0) return null
  return Math.round(n)
}

function dayFromFeedback(feedback) {
  const fb = String(feedback || '')
  if (/最后一天/.test(fb) && /温泉|泡汤|汤泉|私汤/.test(fb)) return 'last'
  const m = fb.match(/第\s*([一二两三四五六七八九十\d]+)\s*天[^。；;\n]{0,16}?(?:温泉|泡汤|汤泉|私汤)/)
  if (!m) return null
  const n = chineseCount(m[1])
  return Number.isFinite(n) && n >= 1 ? Math.floor(n) : null
}

function budgetFromFeedback(feedback) {
  const fb = String(feedback || '')
  let m = fb.match(/人均\s*预算[^\d]{0,8}(\d+(?:\.\d+)?)/)
  if (!m) m = fb.match(/预算[^\d]{0,8}(\d+(?:\.\d+)?)/)
  if (!m) m = fb.match(/人均[^\d]{0,10}(\d+(?:\.\d+)?)/)
  if (!m) m = fb.match(/(\d+(?:\.\d+)?)\s*元(?:\s*\/\s*人)?/)
  if (m) {
    const n = Number(m[1])
    if (Number.isFinite(n) && n > 0) return Math.round(n)
  }
  // 「1200」「预算 1200」这类没有单位的说法：去掉「第3天」「3天」「6人」等后再找一个 3–6 位数字。
  if (/预算|便宜|省钱|性价比|实惠|降到|改为|改成/.test(fb) || /^\s*\d{3,6}\s*$/.test(fb)) {
    const stripped = fb
      .replace(/第\s*[一二两三四五六七八九十\d]+\s*天/g, '')
      .replace(/\d+\s*(?:天|晚|人|位|个)/g, '')
      .replace(/\d+\s*(?:年|月|日|号)/g, '')
    const digits = stripped.match(/(\d{3,6})/)
    if (digits) {
      const n = Number(digits[1])
      if (Number.isFinite(n) && n > 0) return Math.round(n)
    }
  }
  return null
}

const THEME_KEYWORDS = [
  ['hotspring', /温泉|泡汤|汤泉|私汤|康养/],
  ['family', /亲子|带娃|带孩子|儿童|小孩/],
  ['food', /美食|好吃的|小吃|探店|吃货|寻味/],
  ['culture', /人文|古迹|历史|博物馆|古镇|文化/],
  ['nature', /自然|山水|风光|户外|徒步|爬山|湖光山色|森林/],
]
function themeFromFeedback(feedback) {
  const fb = String(feedback || '')
  for (const [theme, re] of THEME_KEYWORDS) if (re.test(fb)) return theme
  return ''
}
function themeFromInterests(interests) {
  const list = Array.isArray(interests) ? interests : []
  if (list.includes('温泉康养')) return 'hotspring'
  if (list.includes('亲子')) return 'family'
  if (list.includes('美食体验')) return 'food'
  if (list.includes('人文古迹')) return 'culture'
  if (list.includes('自然风光')) return 'nature'
  return ''
}

/** 解析 feedback：主题、预算上限、温泉日、是否只是泛泛的定制要求。 */
export function parseFeedback(feedback) {
  const fb = text(feedback, 500)
  const theme = themeFromFeedback(fb)
  let budgetCap = budgetFromFeedback(fb)
  const mentionsBudget = /预算|便宜|省钱|性价比|实惠/.test(fb)
  const hotspringDay = theme === 'hotspring' ? dayFromFeedback(fb) : null
  const recognized = Boolean(theme || budgetCap !== null || mentionsBudget || hotspringDay)
  const custom = Boolean(fb) && !recognized
  return { feedback: fb, theme, budgetCap, mentionsBudget, hotspringDay, custom }
}

/**
 * 从需求自然语言里抽取表单字段（mock 语义：关键词 + 简单正则，不是 NLP）。
 * 显式字段优先；没给的尽量从文本里找；仍缺的用安全默认值。
 */
export function extractTripRequirement(input = {}) {
  const raw = text(input.requirement ?? input.brief ?? input.message ?? '', 4000)
  const used = []
  const parsed = {}

  const explicitCity = text(input.departureCity, 30)
  const explicitDest = text(input.destination, 30)
  const explicitStart = normalizeDate(input.startDate)
  const explicitDays = clampInt(input.days, 1, DAY_TITLES_MAX)
  const explicitPeople = clampInt(input.people, 1, 60)
  const explicitBudget = budgetFromValue(input.budget)
  const explicitInterests = Array.isArray(input.interests) ? normalizeInterests(input.interests) : null
  const explicitNotes = text(input.notes, 500)

  let m
  m = raw.match(/从\s*([\u4e00-\u9fa5A-Za-z]{2,12}?)\s*(?:出发|启程|出发地)/)
  if (!m) m = raw.match(/^([\u4e00-\u9fa5]{2,10}?)\s*(?:到|去|出发)/)
  if (m) { parsed.departureCity = m[1]; used.push('departureCity') }

  m = raw.match(/目的地\s*(?:是|为|[：:])?\s*([\u4e00-\u9fa5]{2,12}?)(?=\s*(?:玩|旅游|旅行|度假|泡|住|待|游玩|学习|考察|团建|\d|，|,|。|；|;|$))/)
  if (!m) m = raw.match(/(?:去|到)\s*([\u4e00-\u9fa5]{2,12}?)(?=\s*(?:玩|旅游|旅行|度假|泡|住|待|游玩|学习|考察|团建|\d|，|,|。|；|;|$))/)
  if (m) { parsed.destination = m[1]; used.push('destination') }

  m = raw.match(/(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})\s*[日号]?/)
  if (m) {
    const d = normalizeDate(m[0])
    if (d) { parsed.startDate = d; used.push('startDate') }
  } else {
    m = raw.match(/(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]/)
    if (m) {
      const d = normalizeDate(m[0])
      if (d) { parsed.startDate = d; used.push('startDate') }
    }
  }

  m = raw.match(/(\d+|[一二两三四五六七八九十]+)\s*(?:天|日)(?:游|行程)?/)
  if (m) {
    const n = chineseCount(m[1])
    if (Number.isFinite(n) && n >= 1 && n <= DAY_TITLES_MAX) { parsed.days = n; used.push('days') }
  }

  m = raw.match(/(\d+|[一二两三四五六七八九十]+)\s*(?:个|位|名)?\s*(?:人|口)/)
  if (m) {
    const n = chineseCount(m[1])
    if (Number.isFinite(n) && n >= 1 && n <= 60) { parsed.people = n; used.push('people') }
  }

  let budget = null
  m = raw.match(/人均\s*预算[^\d]{0,8}(\d+(?:\.\d+)?)/)
  if (!m) m = raw.match(/预算[^\d]{0,8}(\d+(?:\.\d+)?)/)
  if (!m) m = raw.match(/人均[^\d]{0,8}(\d+(?:\.\d+)?)/)
  if (!m) m = raw.match(/(\d+(?:\.\d+)?)\s*元(?:\s*\/\s*人)?/)
  if (m) {
    const n = Number(m[1])
    if (Number.isFinite(n) && n > 0) { budget = Math.round(n); used.push('budget') }
  }

  const interests = []
  const INTEREST_RULES = [
    ['自然风光', /自然|山水|风光|户外|徒步|爬山|湖光山色|森林/],
    ['温泉康养', /温泉|泡汤|汤泉|私汤|康养/],
    ['人文古迹', /人文|古迹|历史|博物馆|古镇|文化/],
    ['美食体验', /美食|好吃的|小吃|探店|吃货|寻味/],
    ['亲子', /亲子|带娃|带孩子|儿童|小孩/],
  ]
  for (const [label, re] of INTEREST_RULES) if (re.test(raw)) interests.push(label)
  if (interests.length) used.push('interests')

  const formData = {
    departureCity: explicitCity || parsed.departureCity || DEFAULT_FORM.departureCity,
    destination: explicitDest || parsed.destination || DEFAULT_FORM.destination,
    startDate: explicitStart || parsed.startDate || defaultStartDate(),
    days: explicitDays || parsed.days || DEFAULT_FORM.days,
    people: explicitPeople || parsed.people || DEFAULT_FORM.people,
    budget: explicitBudget !== null ? explicitBudget : (budget !== null ? budget : DEFAULT_FORM.budget),
    interests: explicitInterests || interests || [],
    notes: explicitNotes,
  }
  return { formData, used, rawChars: raw.length }
}

/** 严格解析 [交互页提交] values：session 字段不做默认填充（缺必填就报错）。 */
export function normalizeSubmittedForm(source) {
  const s = source && typeof source === 'object' ? source : {}
  return {
    departureCity: text(s.departureCity, 30),
    destination: text(s.destination, 30),
    startDate: normalizeDate(s.startDate),
    days: clampInt(s.days, 1, DAY_TITLES_MAX) || 0,
    people: clampInt(s.people, 1, 60) || 0,
    budget: budgetFromValue(s.budget),
    interests: normalizeInterests(s.interests),
    notes: text(s.notes, 500),
  }
}

function validateSubmittedForm(form) {
  const errors = []
  if (!form.departureCity) errors.push({ field: 'departureCity', message: '缺少出发城市' })
  if (!form.startDate) errors.push({ field: 'startDate', message: '出发日期无效，请用 YYYY-MM-DD' })
  if (!form.days) errors.push({ field: 'days', message: '天数需为 1–30 的整数' })
  if (!form.people) errors.push({ field: 'people', message: '人数需为 1–60 的整数' })
  if (form.budget !== null && (!Number.isFinite(form.budget) || form.budget < 0)) {
    errors.push({ field: 'budget', message: '人均预算需为不小于 0 的数字' })
  }
  return errors
}

const FIELD_KEYS = ['departureCity', 'destination', 'startDate', 'days', 'people', 'budget', 'interests', 'notes']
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

/** 解析 propose 的入参：form 对象优先（严格校验）；没有 form 才用 requirement 需求要点。 */
export function resolveProposeForm(body) {
  const b = body && typeof body === 'object' ? body : {}
  const formObj = pickFormObject(b)
  if (formObj) {
    const form = normalizeSubmittedForm({ ...pickFormFields(b), ...formObj })
    return { form, errors: validateSubmittedForm(form), source: 'form' }
  }
  const requirement = text(b.requirement ?? b.brief ?? b.message ?? '', 4000)
  if (!requirement) {
    return { form: null, errors: [{ field: 'form', message: '缺少表单值（form）或需求要点（requirement）' }], source: 'none' }
  }
  const extracted = extractTripRequirement({ ...pickFormFields(b), requirement })
  const form = normalizeSubmittedForm(extracted.formData)
  return { form, errors: validateSubmittedForm(form), source: 'requirement' }
}

/** 取反馈对方案的增量：主题、预算上限（反馈里的 > 表单预算）、温泉日、定制标记。 */
function resolveTweaks(form, feedback) {
  const parsed = parseFeedback(feedback)
  const themeFromInterest = themeFromInterests(form.interests)
  const theme = parsed.theme || themeFromInterest || 'classic'
  let budgetCap = parsed.budgetCap
  if (budgetCap === null && parsed.mentionsBudget) {
    const base = form.budget && form.budget > 0 ? form.budget : form.days * 720
    budgetCap = Math.max(100, round10(base * 0.85))
  }
  if (budgetCap === null && form.budget && form.budget > 0) budgetCap = form.budget
  let hotspringDay = parsed.hotspringDay
  if (hotspringDay === 'last') hotspringDay = form.days
  if (hotspringDay !== null && (hotspringDay < 1 || hotspringDay > form.days)) hotspringDay = null
  return { ...parsed, theme, budgetCap, hotspringDay, feedbackTheme: parsed.theme }
}

function themeHighlights(theme, index) {
  const own = THEME_CATALOG[theme].highlights
  if (own) return own[index].slice()
  return THEME_CATALOG.classic.highlights[index].slice()
}

function buildItinerary(form, theme, index, tweaks) {
  const destination = form.destination
  const departure = form.departureCity
  const days = form.days
  const catalog = THEME_CATALOG[theme]
  const titles = catalog.titles[index]
  const list = []
  function dayTitle(mid) { return titles[mid % titles.length] }

  if (days === 1) {
    list.push({
      day: 1,
      title: `${destination} · ${dayTitle(0)}`,
      summary: `当日往返：从${departure}出发，精选「${dayTitle(0)}」体验，按约定时间返程。${catalog.summary}`,
    })
  } else {
    list.push({
      day: 1,
      title: `抵达${destination} · 轻松开场`,
      summary: `从${departure}出发抵达${destination}，接站后入住酒店，傍晚自由活动。${theme === 'hotspring' ? '当晚可先泡一场温泉放松。' : ''}`,
    })
    for (let day = 2; day <= days - 1; day += 1) {
      const title = dayTitle(day - 2)
      list.push({ day, title, summary: `今天的重点是「${title}」。${catalog.summary}` })
    }
    list.push({
      day: days,
      title: `${destination}自由活动 · 返程`,
      summary: `上午自由活动，午后按约定时间集合返程。${theme === 'hotspring' ? '如时间充裕，可再泡一次温泉。' : ''}`,
    })
  }

  // 反馈「第 N 天改成温泉」：把对应那天的行程真正换掉。
  if (tweaks && tweaks.hotspringDay) {
    const target = list.find((item) => item.day === tweaks.hotspringDay)
    if (target) {
      const isLast = target.day === days && days > 1
      target.title = isLast ? '温泉体验 · 轻松返程' : '温泉体验 · 泡汤放松'
      target.summary = `前往当地温泉，泡汤放松；请自备泳衣，泡汤前后注意补水。${isLast ? '傍晚按约定时间返程。' : ''}`
    }
  }
  // 预算反馈：把省钱的做法写进行程，而不只是改一个数字。
  if (tweaks && tweaks.budgetCap !== null && tweaks.budgetSource === 'feedback') {
    const target = list.find((item) => item.day === Math.min(2, days)) || list[0]
    if (target.day === 1 && days === 1) {
      target.summary += `已按人均 ¥${tweaks.budgetCap} 的预算筛选体验项目。`
    } else {
      target.title += ' · 轻预算'
      target.summary += `已按人均 ¥${tweaks.budgetCap} 的预算筛选住宿与用车，优先选择高性价比安排。`
    }
  }
  // 泛泛的修改要求：留一条可读的调整痕迹，避免「点了没变化」。
  if (tweaks && tweaks.custom) {
    const target = list.find((item) => item.day === Math.min(2, days)) || list[0]
    target.summary += `已参考你的要求「${tweaks.feedback.slice(0, 24)}」调整当天安排。`
  }
  // 主题类修改要求（温泉/亲子/美食…）：让行程文字里也能看到调整痕迹。
  if (tweaks && tweaks.feedbackTheme) {
    const target = list.find((item) => item.day === Math.min(2, days)) || list[0]
    target.summary += `已按你的要求把行程主题调整为${THEME_CATALOG[tweaks.feedbackTheme].label}。`
  }
  return list
}

function buildIncluded(theme, days) {
  const list = []
  list.push(days > 1 ? `${days - 1} 晚酒店住宿（双人标准间）` : '当日往返，不含住宿')
  if (theme === 'hotspring') list.push('温泉体验门票')
  list.push('行程所列景点首道门票')
  list.push(`${days} 天旅游用车`)
  list.push('中文司导服务')
  list.push('旅行意外险')
  if (theme === 'family') list.push('亲子友好设施与儿童餐椅（按需）')
  return list.slice(0, 7)
}
function buildExcluded() {
  return ['出发地往返大交通', '个人消费与酒水', '单房差', '行程外自选项目']
}

/** 生成 3 套方案（纯函数，自检直接可用）。 */
export function buildTripOptions({ form, feedback = '', version = 1 }) {
  const safeForm = { ...form, destination: form.destination || DEFAULT_FORM.destination }
  const tweaks = resolveTweaks(safeForm, feedback)
  tweaks.budgetSource = tweaks.budgetCap !== null && parseFeedback(feedback).budgetCap !== null ? 'feedback'
    : (tweaks.mentionsBudget && tweaks.budgetCap !== null ? 'feedback' : 'form')
  const theme = tweaks.theme
  const catalog = THEME_CATALOG[theme] || THEME_CATALOG.classic
  const extraPremium = (tweaks.hotspringDay ? 150 : 0) + (tweaks.custom ? 80 : 0) + (tweaks.feedbackTheme ? 80 : 0)
  const basePerDay = [520, 620, 720]
  let prices = [0, 1, 2].map((i) => round10(safeForm.days * basePerDay[i] + catalog.premium + extraPremium))
  const cap = tweaks.budgetCap
  if (cap > 0 && Math.max(...prices) > cap) {
    const scale = cap / Math.max(...prices)
    prices = prices.map((p) => Math.min(cap, Math.max(1, round10(p * scale))))
  }
  const nameSuffix = tweaks.budgetSource === 'feedback' && tweaks.budgetCap !== null
    ? '（轻预算版）'
    : (tweaks.feedbackTheme ? `（${catalog.label}版）` : (tweaks.custom ? '（定制版）' : ''))

  return [0, 1, 2].map((i) => {
    let highlights = themeHighlights(theme, i)
    if (tweaks.feedbackTheme) {
      highlights = highlights.slice()
      highlights[3] = `已按要求调整为${catalog.label}`
    }
    if (tweaks.hotspringDay) {
      highlights = highlights.slice()
      highlights[0] = `第 ${tweaks.hotspringDay} 天温泉体验`
    }
    if (tweaks.budgetSource === 'feedback' && tweaks.budgetCap !== null) {
      highlights = highlights.slice()
      highlights[2] = `人均预算控制在 ¥${money(tweaks.budgetCap)} 以内`
    }
    if (tweaks.custom) {
      highlights = highlights.slice()
      highlights[3] = '已按你的修改要求优化安排'
    }
    return {
      id: OPTION_IDS[i],
      name: `${safeForm.destination} · ${catalog.names[i]}${nameSuffix}`,
      pricePerPerson: prices[i],
      days: safeForm.days,
      tagline: catalog.taglines[i],
      highlights: [...new Set(highlights)].slice(0, 4),
      itinerary: buildItinerary(safeForm, theme, i, tweaks),
      included: buildIncluded(theme, safeForm.days),
      excluded: buildExcluded(),
    }
  })
}

// ---------------------------------------------------------------------------
// 出团确认书 HTML（自包含、无 script、无外链）
// ---------------------------------------------------------------------------
function esc(value) {
  return String(value == null ? '' : value)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;')
}
function listItems(items, max = 30) {
  return (Array.isArray(items) ? items : []).slice(0, max).map((item) => `<li>${esc(item)}</li>`).join('')
}

/** 生成出团确认书文档（纯函数；自检可用固定 now）。 */
export function buildConfirmation({ ticket, option, now = new Date() }) {
  const f = ticket.form || {}
  const people = Math.max(1, Number(f.people) || 1)
  const price = Math.max(0, Number(option.pricePerPerson) || 0)
  const total = price * people
  const days = Math.max(1, Number(option.days) || Number(f.days) || 1)
  const nights = Math.max(0, days - 1)
  const destination = f.destination || DEFAULT_FORM.destination
  const departure = f.departureCity || DEFAULT_FORM.departureCity
  const startDate = f.startDate || ''
  const generated = dateCn(now)
  const title = `出团确认书 · ${option.name}`.slice(0, 200)
  const summary = `${departure} → ${destination} · ${days} 天${nights ? ` ${nights} 晚` : ''} · ${people} 人 · 人均 ¥${money(price)} · 合计 ¥${money(total)}`
  const theme = (option.name || '').includes('温泉') ? 'hotspring' : ((option.name || '').includes('亲子') ? 'family' : 'classic')

  const highlights = (Array.isArray(option.highlights) ? option.highlights : []).map((h) => `<li>${esc(h)}</li>`).join('')
  const itinerary = (Array.isArray(option.itinerary) ? option.itinerary : []).map((day, index) => {
    const no = Number(day && day.day) || index + 1
    return `<div class="day"><div class="day-no">D${esc(no)}</div><div class="day-body"><h3>${esc(day && day.title)}</h3><p>${esc(day && day.summary)}</p></div></div>`
  }).join('')
  const included = listItems(option.included)
  const excluded = listItems(option.excluded)

  const tips = [
    '出发前请确认集合时间与地点，并携带有效身份证件。',
    '行程中请保持手机畅通，遵守团队约定的集合时间。',
    '出行前关注目的地天气，准备舒适的步行鞋与常用药品。',
    '如遇天气、交通或景区临时调整，将优先安排同等级替代方案。',
  ]
  if (theme === 'hotspring') tips.push('温泉体验请自备泳衣；饭后、酒后不宜立即入池。')
  if (theme === 'family') tips.push('亲子出行请留意儿童安全，行程中预留休息时间。')
  const notices = [
    '本确认书为意向确认，信息以签约时为准。',
    '报价为 mock 演示参考价，不含未列明的个人消费。',
    '出发日期、行程与价格可能因实际资源确认而调整，最终以正式合同为准。',
    '如需变更或取消，请提前与出行顾问确认相关规则。',
  ]

  const html = `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>${esc(title)}</title>
<style>
  :root { --ink:#1c2a27; --muted:#64716b; --line:#e3ddcf; --brand:#0c6f5d; --soft:#eef6f1; --paper:#fffdf8; --sand:#f6f1e4; }
  * { box-sizing: border-box; }
  html, body { margin: 0; padding: 0; background: #f4f1e8; color: var(--ink); font: 14px/1.7 -apple-system, "Segoe UI", "Microsoft YaHei", "PingFang SC", sans-serif; }
  .doc { max-width: 860px; margin: 0 auto; background: var(--paper); padding: 46px 50px 38px; box-shadow: 0 10px 36px rgba(28,42,39,.10); }
  .cover { position: relative; padding-bottom: 20px; border-bottom: 2px solid #1c2a27; }
  .kicker { margin: 0 0 8px; color: var(--brand); font-size: 11px; font-weight: 700; letter-spacing: .16em; }
  .cover h1 { margin: 0 0 6px; font-size: 34px; line-height: 1.25; letter-spacing: .02em; }
  .scheme { margin: 0; color: #24473e; font-size: 19px; font-weight: 700; }
  .tagline { margin: 4px 0 0; color: var(--muted); font-size: 13px; }
  .stamp { position: absolute; right: 2px; top: 6px; transform: rotate(-6deg); border: 2px solid #b5472f; color: #b5472f; border-radius: 8px; padding: 5px 10px; font-size: 13px; font-weight: 700; letter-spacing: .2em; opacity: .78; }
  .facts { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 1px; margin: 22px 0 8px; background: var(--line); border: 1px solid var(--line); border-radius: 10px; overflow: hidden; }
  .fact { background: var(--paper); padding: 10px 12px; min-width: 0; }
  .fact span { display: block; color: var(--muted); font-size: 11px; }
  .fact strong { display: block; margin-top: 2px; font-size: 14px; word-break: break-word; }
  section { margin-top: 24px; }
  h2 { margin: 0 0 10px; font-size: 17px; display: flex; align-items: center; gap: 8px; }
  h2 .no { display: inline-grid; place-items: center; width: 22px; height: 22px; border-radius: 6px; background: var(--soft); color: var(--brand); font-size: 11px; font-weight: 700; }
  .hl { display: flex; flex-wrap: wrap; gap: 6px; margin: 0; padding: 0; list-style: none; }
  .hl li { background: var(--soft); border: 1px solid #cfe5db; border-radius: 999px; padding: 2px 10px; font-size: 12px; color: #2a5d4f; }
  .day { display: flex; gap: 12px; padding: 11px 0; border-bottom: 1px dashed var(--line); }
  .day:last-child { border-bottom: 0; }
  .day-no { flex: none; width: 34px; height: 24px; display: inline-grid; place-items: center; background: var(--sand); border-radius: 6px; color: #745a20; font-size: 11px; font-weight: 800; letter-spacing: .02em; }
  .day-body h3 { margin: 0 0 2px; font-size: 14px; }
  .day-body p { margin: 0; color: #4f5f59; font-size: 12.5px; }
  .quote { border: 1px solid var(--line); border-radius: 10px; background: #fbf8f0; padding: 4px 14px; }
  .quote-row { display: flex; align-items: baseline; gap: 20px; padding: 9px 0; border-bottom: 1px dashed var(--line); }
  .quote-row:last-child { border-bottom: 0; }
  .quote-row span { width: 74px; color: var(--muted); font-size: 12px; }
  .quote-row strong { font-size: 15px; }
  .quote-row.total strong { color: var(--brand); font-size: 23px; letter-spacing: -.02em; }
  .note { margin: 8px 0 0; color: var(--muted); font-size: 11.5px; }
  .cols { display: grid; grid-template-columns: 1fr 1fr; gap: 18px; }
  .fee-box { border: 1px solid var(--line); border-radius: 10px; padding: 10px 14px; background: #fffefa; }
  .fee-box h3 { margin: 0 0 4px; font-size: 12px; color: #3e554d; }
  ul.plain { margin: 0; padding-left: 18px; }
  ul.plain li { font-size: 12px; color: #4f5f59; }
  ul.tips { margin: 0; padding-left: 20px; }
  ul.tips li { font-size: 12px; color: #4f5f59; margin: 3px 0; }
  .foot { margin-top: 26px; padding-top: 16px; border-top: 1px solid var(--line); color: #5f6c66; font-size: 12px; }
  .foot .key { color: #274d42; font-weight: 700; }
  .foot .stamp-line { margin-top: 4px; color: #7d8782; font-size: 11px; }
  @media (max-width: 680px) {
    .doc { padding: 24px 18px 22px; }
    .cover h1 { font-size: 26px; }
    .stamp { position: static; display: inline-block; margin-top: 8px; transform: none; }
    .facts { grid-template-columns: 1fr 1fr; }
    .cols { grid-template-columns: 1fr; }
  }
</style>
</head>
<body>
<main class="doc">
  <header class="cover">
    <p class="kicker">MOVO · 团队出行</p>
    <h1>出团确认书</h1>
    <p class="scheme">${esc(option.name)}</p>
    <p class="tagline">${esc(option.tagline || '')}</p>
    <div class="stamp">意向确认</div>
  </header>

  <div class="facts">
    <div class="fact"><span>出发地</span><strong>${esc(departure)}</strong></div>
    <div class="fact"><span>目的地</span><strong>${esc(destination)}</strong></div>
    <div class="fact"><span>出发日期</span><strong>${esc(startDate)}</strong></div>
    <div class="fact"><span>行程天数</span><strong>${esc(days)} 天${nights ? ` ${esc(nights)} 晚` : ''}</strong></div>
    <div class="fact"><span>出行人数</span><strong>${esc(people)} 人</strong></div>
    <div class="fact"><span>方案编号</span><strong>${esc(ticket.ticketId)} · 方案 ${esc(option.id)}</strong></div>
  </div>

  <section>
    <h2><span class="no">1</span>出团方案</h2>
    <ul class="hl">${highlights}</ul>
  </section>

  <section>
    <h2><span class="no">2</span>逐日行程</h2>
    ${itinerary}
  </section>

  <section>
    <h2><span class="no">3</span>报价</h2>
    <div class="quote">
      <div class="quote-row"><span>人均费用</span><strong>¥${money(price)} / 人</strong></div>
      <div class="quote-row"><span>出行人数</span><strong>${money(people)} 人</strong></div>
      <div class="quote-row total"><span>预估总价</span><strong>¥${money(total)}</strong></div>
    </div>
    <p class="note">预估总价 = 人均费用 × 出行人数。报价为 mock 演示参考价，最终以签约时为准。</p>
  </section>

  <section>
    <h2><span class="no">4</span>费用说明</h2>
    <div class="cols">
      <div class="fee-box"><h3>费用包含</h3><ul class="plain">${included}</ul></div>
      <div class="fee-box"><h3>费用不含</h3><ul class="plain">${excluded}</ul></div>
    </div>
  </section>

  <section>
    <h2><span class="no">5</span>出行提示</h2>
    <ul class="tips">${tips.map((tip) => `<li>${esc(tip)}</li>`).join('')}</ul>
  </section>

  <section>
    <h2><span class="no">6</span>注意事项</h2>
    <ul class="tips">${notices.map((item) => `<li>${esc(item)}</li>`).join('')}</ul>
  </section>

  <footer class="foot">
    <div class="key">本确认书为意向确认，信息以签约时为准。</div>
    <div class="stamp-line">生成日期：${esc(generated)} · 方案 ${esc(option.id)} · ${esc(ticket.ticketId)}</div>
  </footer>
</main>
</body>
</html>`

  return { title, summary, html, generatedAt: nowIso(), generatedDate: generated, total, pricePerPerson: price, people }
}

/**
 * 创建团队出行 mock 业务服务。options 全部可选：port, host, gatewayBaseUrl, pushEnabled,
 * initialDelayMs, stepMs, pushMaxAttempts, pushRetryMs, fetchImpl, quiet。
 */
export function createTripService(options = {}) {
  const env = process.env
  const config = {
    port: options.port ?? Number(env.PORT || 17894),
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
  const log = (...args) => { if (!config.quiet) console.log('[trip-mock]', ...args) }
  const tickets = new Map() // ticketId -> ticket record
  let seq = 0

  function newTicketId() {
    const d = new Date()
    const stamp = `${d.getFullYear()}${pad2(d.getMonth() + 1)}${pad2(d.getDate())}`
    for (let i = 0; i < 20; i += 1) {
      const id = `trip-${stamp}-${crypto.randomBytes(4).toString('hex').toUpperCase()}`
      if (!tickets.has(id)) return id
    }
    return `trip-${stamp}-${crypto.randomBytes(6).toString('hex').toUpperCase().slice(0, 8)}`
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
        days: ticket.form.days,
        people: ticket.form.people,
        optionsReady: step.status === 'done',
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
    ticket.stage = '完成'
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
          // 推送失败也要让业务闭环（结果可被 trip_options 取到），记录里仍有 ok 版本。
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

  function publicOptions(ticket) {
    return {
      ok: true,
      ticketId: ticket.ticketId,
      title: OPTIONS_TITLE,
      subtitle: OPTIONS_SUBTITLE,
      options: JSON.parse(JSON.stringify(ticket.options)),
      version: ticket.version,
      feedback: ticket.feedback,
      requestedAt: ticket.createdAt,
      generatedAt: ticket.doneAt,
      days: ticket.form.days,
      people: ticket.form.people,
      message: `已生成 ${ticket.options.length} 套方案，请用户比较后在比选卡中选一套。`,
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
        return send(res, 200, { ok: true, service: SERVICE_NAME, port: config.port, jobs: tickets.size, interests: INTERESTS, pushEnabled: config.pushEnabled, gatewayBaseUrl: config.gatewayBaseUrl, time: nowIso() })
      }

      if (method === 'POST' && pathname === '/api/trip/open-form') {
        const body = unwrapArgs(await readBody(req))
        const extracted = extractTripRequirement(body)
        return send(res, 200, {
          ok: true,
          title: '确认出行需求',
          pageId: 'trip-form',
          mode: 'prepared',
          formData: extracted.formData,
          source: { used: extracted.used, briefChars: extracted.rawChars },
          message: '出行需求已整理为表单预填，请用户核对/补充后提交。',
        })
      }

      if (method === 'POST' && pathname === '/api/trip/propose') {
        const body = unwrapArgs(await readBody(req))
        const { form, errors, source } = resolveProposeForm(body)
        if (errors.length || !form) {
          return send(res, 200, {
            ok: false,
            code: 'invalid_request',
            message: `出行方案生成参数不完整：${errors.map((e) => e.message).join('；')}`,
            fields: errors,
          })
        }
        const previousTicketId = text(body.previousTicketId ?? body.previous_ticket_id ?? body.ticketId, 128)
        const previous = previousTicketId ? tickets.get(previousTicketId) : null
        const feedback = text(body.feedback ?? body.instruction ?? '', 500)
        const version = previous ? previous.version + 1 : 1
        const noPush = String(req.headers['x-mock-no-push'] || '') === '1'
        const ticketId = newTicketId()
        const callbackToken = `cbt_${crypto.randomBytes(16).toString('hex')}`
        const createdAt = nowIso()
        seq += 1
        const ticket = {
          ticketId, callbackToken, createdAt, updatedAt: createdAt, doneAt: null, done: false,
          status: 'queued', stage: PROGRESS_PLAN[0].stage, percent: 0,
          form, feedback, version, previousTicketId: previous ? previous.ticketId : '', source, seq,
          options: buildTripOptions({ form, feedback, version }),
          progressLog: [], pushIncomplete: false,
        }
        tickets.set(ticketId, ticket)
        log(`propose ${ticketId} version=${version} ${form.departureCity}→${form.destination} ${form.days}天 ${form.people}人${feedback ? ` feedback=${feedback.slice(0, 30)}` : ''}`)
        scheduleProgress(ticket, { push: config.pushEnabled && !noPush })
        return send(res, 200, {
          ok: true,
          ticketId,
          callbackToken,
          jobTitle: JOB_TITLE,
          title: '出行方案生成中',
          status: 'queued',
          stage: ticket.stage,
          percent: 0,
          version,
          previousTicketId: ticket.previousTicketId,
          feedback,
          estimatedSeconds: Math.round(((noPush ? 0 : config.initialDelayMs) + config.stepMs * (PROGRESS_PLAN.length - 1)) / 1000),
          message: `出行方案生成任务已创建（${ticketId}）。进度会实时更新在进度卡上；完成后请调用 trip_options(ticketId, waitSeconds:25) 取方案。`,
          createdAt,
        })
      }

      if (method === 'POST' && pathname === '/api/trip/options') {
        const body = unwrapArgs(await readBody(req))
        const ticketId = text(body.ticketId ?? body.ticket_id, 128)
        const ticket = tickets.get(ticketId)
        if (!ticket) {
          return send(res, 200, { ok: false, code: 'not_found', ticketId, message: '未找到该出行方案任务，请重新调用 trip_propose 生成。' })
        }
        const waitSeconds = body.waitSeconds
        if (waitSeconds !== undefined && waitSeconds !== null && Number(waitSeconds) > 0) await waitDone(ticket, Number(waitSeconds))
        if (!ticket.done) {
          return send(res, 200, {
            ok: false, pending: true, code: 'pending', ticketId,
            status: ticket.status, stage: ticket.stage, percent: ticket.percent,
            message: '方案生成中，请稍候',
          })
        }
        if (ticket.status === 'failed' || !ticket.options.length) {
          return send(res, 200, { ok: false, code: 'generation_failed', ticketId, message: '出行方案生成失败，请重新调用 trip_propose 再试一次。' })
        }
        return send(res, 200, publicOptions(ticket))
      }

      if (method === 'POST' && pathname === '/api/trip/confirm') {
        const body = unwrapArgs(await readBody(req))
        const ticketId = text(body.ticketId ?? body.ticket_id, 128)
        const optionId = text(body.optionId ?? body.option_id, 8).toUpperCase()
        const ticket = tickets.get(ticketId)
        if (!ticket) return send(res, 400, { ok: false, code: 'not_found', error: `未找到该出行方案任务（${ticketId || '未提供 ticketId'}），请重新生成方案后再选择。`, message: '未找到该出行方案任务，请重新生成方案后再选择。' })
        if (!ticket.done) return send(res, 400, { ok: false, code: 'pending', error: '方案生成尚未完成，请稍候再生成出团确认书。', message: '方案生成尚未完成，请稍候再生成出团确认书。' })
        const option = ticket.options.find((item) => item.id === optionId)
        if (!option) return send(res, 400, { ok: false, code: 'not_found', error: `未找到方案 ${optionId || '（未提供 optionId）'}，可选方案为 A / B / C。`, message: '未找到所选方案，请重新在比选卡中选择。' })
        const doc = buildConfirmation({ ticket, option })
        log(`confirm ${ticketId} option=${optionId} ${option.name} total=${doc.total}`)
        return send(res, 200, {
          ok: true,
          ticketId,
          optionId,
          optionName: option.name,
          title: doc.title,
          summary: doc.summary,
          html: doc.html,
          total: doc.total,
          pricePerPerson: doc.pricePerPerson,
          people: doc.people,
          generatedAt: doc.generatedAt,
          generatedDate: doc.generatedDate,
        })
      }

      if (pathname.startsWith('/api/trip/')) return send(res, 404, { ok: false, code: 'not_found', message: '接口不存在' })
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
  const service = createTripService()
  const { port } = await service.start()
  console.log(`[trip-mock] listening on http://${service.config.host}:${port} (gateway=${service.config.gatewayBaseUrl}, push=${service.config.pushEnabled})`)
  console.log('[trip-mock] routes: GET /health | POST /api/trip/open-form | POST /api/trip/propose | POST /api/trip/options | POST /api/trip/confirm')
  const shutdown = async (signal) => {
    console.log(`[trip-mock] ${signal} received, shutting down…`)
    try { await service.stop() } catch { /* ignore */ }
    process.exit(0)
  }
  process.on('SIGINT', () => { void shutdown('SIGINT') })
  process.on('SIGTERM', () => { void shutdown('SIGTERM') })
}

if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url) {
  main().catch((err) => { console.error('[trip-mock] fatal:', err); process.exit(1) })
}
