/**
 * movo-travel-tools — MOVO T-0096 travel planning scenario tools.
 *
 * Three host-side tools for the `travel-roadbook` business agent:
 *   travel_plan_form     -> open the right-side "确认行程需求" HTML form (movo.ui v2 `open_form`)
 *   travel_search        -> real web search through the host-side search bridge
 *                           (modsearch CLI / Keenable; reachable from the runtime host
 *                           container at http://host.docker.internal:17890)
 *   travel_save_roadbook -> publish the roadbook HTML as an editable `artifact` v2 directive
 *
 * The plugin keeps no state: every call is independent, so it is safe across
 * replicas / restarts. `travel_search` never throws — failures come back as
 * `{ok:false, error}` so the model can continue and mark the gap as 以官方为准.
 */

export const name = 'movo-travel-tools'
export const inject = ['tools']

// Host-side search bridge. Overridable for local tests; the default is the
// address that is reachable from inside the DSH runtime host container.
const SEARCH_BRIDGE_URL = (process.env.MOVO_TRAVEL_SEARCH_BRIDGE || 'http://host.docker.internal:17890').replace(/\/+$/, '')
const SEARCH_TIMEOUT_MS = 70_000
const MAX_RESULTS_DEFAULT = 5
const MAX_RESULTS_LIMIT = 8

// t96-design §1 / §5.2 limits for the `artifact` directive.
const MAX_HTML_CHARS = 250_000
const MAX_TITLE_CHARS = 200
const MAX_SUMMARY_CHARS = 1000

const PLAN_FORM_PAGE_ID = 'travel-form'
const PLAN_FORM_TITLE = '确认行程需求'
const PLAN_FORM_TTL_SECONDS = 1800
const PLAN_FORM_DATA_MAX_CHARS = 16_000

const UI_SCHEMA = {
  type: 'object',
  additionalProperties: true,
  required: ['type'],
  properties: {
    v: { type: 'number' },
    type: { type: 'string' },
    pageId: { type: 'string' },
    title: { type: 'string' },
    ttlSeconds: { type: 'number' },
    kind: { type: 'string' },
    artifactId: { type: 'string' },
    data: { type: 'object', additionalProperties: true },
  },
}

function textBlock(value) {
  return [{ type: 'text', text: JSON.stringify(value) }]
}

/** Structured-clone a plain object, returning null for anything else. */
function plainObject(value) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null
  try {
    const clone = JSON.parse(JSON.stringify(value))
    return clone && typeof clone === 'object' && !Array.isArray(clone) ? clone : null
  } catch {
    return null
  }
}

function errorText(err) {
  if (!err) return 'unknown error'
  if (err.name === 'TimeoutError' || err.name === 'AbortError') return `search bridge timeout after ${SEARCH_TIMEOUT_MS}ms`
  const cause = err.cause && (err.cause.code || err.cause.message)
  return String(err.message || cause || err).slice(0, 300)
}

export function apply(ctx) {
  ctx.effect(() => ctx.tools.register(buildPlanFormTool()), 'travel: travel_plan_form')
  ctx.effect(() => ctx.tools.register(buildSearchTool()), 'travel: travel_search')
  ctx.effect(() => ctx.tools.register(buildSaveRoadbookTool()), 'travel: travel_save_roadbook')
}

function buildPlanFormTool() {
  return {
    name: 'travel_plan_form',
    description:
      '在对话中渲染「确认行程需求」表单卡片（movo.ui v2 open_form，页面配置 display:inline），让用户确认目的地、出发日期、天数、人数、预算、兴趣偏好、节奏与交通方式。' +
      '当用户提出行程规划需求时先调用本工具；用户已经提到的信息（如目的地/日期/天数/人数/预算）放进 data 预填，未提到的字段不要猜。' +
      '调用后只用一句话提示用户在对话中的表单里确认（例如「请在下方表单核对并提交」），不要再用文字逐项追问，也不要先搜索。',
    parameters: {
      type: 'object',
      properties: {
        data: {
          type: 'object',
          description:
            '可选预填对象，键与表单字段一致：destination(string) / startDate(YYYY-MM-DD) / days(number) / travelers(number) / ' +
            'budget("经济"|"舒适"|"品质"|"不限") / interests(string[]：自然风光/美食/人文历史/亲子/摄影/慢生活) / ' +
            'pace("轻松"|"适中"|"紧凑") / transport("高铁"|"飞机"|"自驾"|"包车"|"公共交通") / notes(string)。',
          additionalProperties: true,
        },
      },
      additionalProperties: false,
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        required: ['ok', 'opened', '__movo_ui'],
        properties: {
          ok: { type: 'boolean' },
          opened: { type: 'boolean' },
          __movo_ui: UI_SCHEMA,
        },
      },
      render: (_args, value) => textBlock(value),
    },
    async execute(args) {
      let data = plainObject(args && args.data) || {}
      let serialized = ''
      try {
        serialized = JSON.stringify(data)
      } catch {
        data = {}
      }
      if (serialized.length > PLAN_FORM_DATA_MAX_CHARS) data = {}
      return {
        ok: true,
        opened: true,
        __movo_ui: {
          v: 2,
          type: 'open_form',
          pageId: PLAN_FORM_PAGE_ID,
          title: PLAN_FORM_TITLE,
          ttlSeconds: PLAN_FORM_TTL_SECONDS,
          data,
        },
      }
    },
  }
}

function buildSearchTool() {
  return {
    name: 'travel_search',
    description:
      '真实联网搜索（不是 MOCK）：通过宿主机搜索桥调用 modsearch / Keenable，返回与行程相关的网页结果（标题、URL、摘要、来源、发布时间）。' +
      '用户提交行程表单后，围绕目的地调用 3–5 次，分别查：天气与穿衣、景点门票与开放时间、城际/市内交通、近期活动或节庆。' +
      '返回 ok:false 时不要编造结果，可换更短的关键词重试一次，仍失败则在路书中注明并以官方信息为准。',
    parameters: {
      type: 'object',
      properties: {
        query: { type: 'string', description: '搜索关键词，尽量具体，例如「云南 12月 天气 穿衣」「丽江古城 门票 开放时间 2026」。' },
        maxResults: { type: 'number', description: '返回结果条数，1–8，默认 5。' },
      },
      required: ['query'],
      additionalProperties: false,
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        required: ['ok', 'query', 'fetchedAt', 'items'],
        properties: {
          ok: { type: 'boolean' },
          query: { type: 'string' },
          fetchedAt: { type: 'string' },
          items: {
            type: 'array',
            items: {
              type: 'object',
              additionalProperties: false,
              required: ['title', 'url', 'snippet', 'source', 'publishedAt'],
              properties: {
                title: { type: 'string' },
                url: { type: 'string' },
                snippet: { type: 'string' },
                source: { type: 'string' },
                publishedAt: { type: 'string' },
              },
            },
          },
          error: { type: 'string' },
        },
      },
      render: (_args, value) => textBlock(value),
    },
    async execute(args) {
      const fetchedAt = new Date().toISOString()
      const query = String((args && args.query) || '').trim()
      if (!query) return { ok: false, query: '', fetchedAt, items: [], error: 'query is required' }

      const requested = Number(args && args.maxResults)
      const limit = Number.isFinite(requested) && requested > 0
        ? Math.min(MAX_RESULTS_LIMIT, Math.max(1, Math.trunc(requested)))
        : MAX_RESULTS_DEFAULT
      const url = `${SEARCH_BRIDGE_URL}/search?q=${encodeURIComponent(query)}&n=${limit}`

      try {
        const res = await fetch(url, {
          method: 'GET',
          headers: { accept: 'application/json' },
          signal: AbortSignal.timeout(SEARCH_TIMEOUT_MS),
        })
        let body = null
        try {
          body = await res.json()
        } catch {
          body = null
        }
        if (!res.ok || !body || typeof body !== 'object') {
          return { ok: false, query, fetchedAt, items: [], error: `search bridge HTTP ${res.status}` }
        }
        if (body.ok === false) {
          return { ok: false, query, fetchedAt, items: [], error: String(body.error || 'search bridge returned ok=false').slice(0, 300) }
        }
        const rawItems = Array.isArray(body.items) ? body.items : []
        const items = rawItems.slice(0, limit).map((it) => ({
          title: String((it && it.title) || ''),
          url: String((it && it.url) || ''),
          snippet: String((it && it.snippet) || ''),
          source: String((it && it.source) || ''),
          publishedAt: String((it && (it.publishedAt || it.published_at)) || ''),
        }))
        return { ok: true, query: String(body.query || query), fetchedAt, items }
      } catch (err) {
        return { ok: false, query, fetchedAt, items: [], error: errorText(err) }
      }
    },
  }
}

function buildSaveRoadbookTool() {
  return {
    name: 'travel_save_roadbook',
    description:
      '把路书 HTML 保存为会话里的可编辑产出物（movo.ui v2 artifact，kind=html）。首次生成不带 artifactId → 新建 v1；' +
      '收到 [路书批注] 修订时把原 artifactId 原样带回 → 追加新版本并自动解决对应批注。' +
      'html 必须是自包含的完整 HTML 文档（inline CSS，无外链资源/字体/脚本，无 <script>），1..250000 字符，原样保存。',
    parameters: {
      type: 'object',
      properties: {
        title: { type: 'string', description: '路书标题，例如「云南 5 天 4 晚路书」，≤200 字符。' },
        html: { type: 'string', description: '完整 HTML 文档（<!doctype html>…），自包含、无脚本、≤250000 字符。' },
        summary: { type: 'string', description: '本版本摘要，例如「首版：昆大丽 5 天 4 晚」或「按 2 条批注修订」。' },
        artifactId: { type: 'string', description: '修订已有路书时必填：原产出物 id（art_…），首版不要传。' },
      },
      required: ['title', 'html'],
      additionalProperties: false,
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        required: ['ok', 'title', 'chars', 'artifactId'],
        properties: {
          ok: { type: 'boolean' },
          title: { type: 'string' },
          chars: { type: 'number' },
          artifactId: { oneOf: [{ type: 'string' }, { type: 'null' }] },
          error: { type: 'string' },
          __movo_ui: UI_SCHEMA,
        },
      },
      render: (_args, value) => textBlock(value),
    },
    async execute(args) {
      const title = String((args && args.title) || '').trim()
      const html = typeof (args && args.html) === 'string' ? args.html : ''
      const rawSummary = args && args.summary
      const summary = typeof rawSummary === 'string' ? rawSummary.trim().slice(0, MAX_SUMMARY_CHARS) : ''
      const rawArtifactId = args && args.artifactId
      const artifactId = typeof rawArtifactId === 'string' ? rawArtifactId.trim() : ''
      const chars = html.length
      const fail = (error) => ({ ok: false, title, chars, artifactId: artifactId || null, error })

      if (!title) return fail('title is required')
      if (title.length > MAX_TITLE_CHARS) return fail(`title exceeds ${MAX_TITLE_CHARS} chars`)
      if (!html.trim()) return fail('html is required')
      if (chars > MAX_HTML_CHARS) return fail(`html exceeds ${MAX_HTML_CHARS} chars`)

      // t96-design §1/§5.2: data.html is passed through untouched; artifactId is
      // only present on revisions (the platform validates ownership + bumps version).
      const directive = {
        v: 2,
        type: 'artifact',
        title,
        kind: 'html',
        data: { html, summary },
      }
      if (artifactId) directive.artifactId = artifactId
      return { ok: true, title, chars, artifactId: artifactId || null, __movo_ui: directive }
    },
  }
}
