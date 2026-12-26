/**
 * movo-web-tools — MOVO T-0104a org-level web infrastructure tools.
 *
 * Three thin, stateless tools that proxy to the host-side `web-infra` bridge
 * (scripts/web-infra/bridge.py, default http://host.docker.internal:17896):
 *   web_search  -> GET  /search   (modsearch CLI / Keenable, keyless)
 *   web_extract -> POST /extract  (fetch HTML + webxtract 0.0.7)
 *   ocr_image   -> POST /ocr      (RapidOCR, local ONNX, no external calls)
 *
 * The runtime host container has no direct internet, so the bridge must run on
 * the Windows host. The plugin keeps no state. Every tool is failure-safe:
 * errors come back as `{ok:false, error}` JSON text blocks, never thrown.
 */

export const name = 'movo-web-tools'
export const inject = ['tools']

const BRIDGE_URL = (process.env.MOVO_WEB_INFRA_BRIDGE || 'http://host.docker.internal:17896').replace(/\/+$/, '')
const SEARCH_TIMEOUT_MS = 75_000
const EXTRACT_TIMEOUT_MS = 65_000
const OCR_TIMEOUT_MS = 60_000
const DEFAULT_RESULTS = 5
const MAX_RESULTS = 10

function textBlock(value) {
  return [{ type: 'text', text: JSON.stringify(value) }]
}

function textOf(value) {
  return typeof value === 'string' ? value : ''
}

function errorText(err, timeoutMs) {
  if (!err) return 'unknown error'
  if (err.name === 'TimeoutError' || err.name === 'AbortError') return `web-infra bridge timeout after ${timeoutMs}ms`
  const cause = err.cause && (err.cause.code || err.cause.message)
  return String(err.message || cause || err).slice(0, 300)
}

async function readJson(res) {
  try {
    return await res.json()
  } catch {
    return null
  }
}

const SEARCH_ITEM_SCHEMA = {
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
}

const EXTRACT_OUTPUT_SCHEMA = {
  type: 'object',
  additionalProperties: false,
  required: ['ok', 'url'],
  properties: {
    ok: { type: 'boolean' },
    url: { type: 'string' },
    finalUrl: { type: 'string' },
    title: { type: 'string' },
    author: { type: 'string' },
    site: { type: 'string' },
    published: { type: 'string' },
    publishedAt: { type: 'string' },
    description: { type: 'string' },
    language: { type: 'string' },
    isArticle: { type: 'boolean' },
    wordCount: { type: 'number' },
    markdown: { type: 'string' },
    truncated: { type: 'boolean' },
    contentChars: { type: 'number' },
    extractorType: { type: 'string' },
    fallback: { type: 'string' },
    sourceTruncated: { type: 'boolean' },
    ms: { type: 'number' },
    error: { type: 'string' },
    code: { type: 'string' },
    contentType: { type: 'string' },
  },
}

export function apply(ctx) {
  ctx.effect(() => ctx.tools.register(buildSearchTool()), 'web-infra: web_search')
  ctx.effect(() => ctx.tools.register(buildExtractTool()), 'web-infra: web_extract')
  ctx.effect(() => ctx.tools.register(buildOcrTool()), 'web-infra: ocr_image')
}

function buildSearchTool() {
  return {
    name: 'web_search',
    description:
      '联网搜索（免费渠道 Keenable）：返回与查询相关的网页结果，每条含标题、URL、摘要、来源、发布时间。' +
      '需要网页正文时，对搜索结果里的 URL 再调用 web_extract。搜索结果只是线索，回答用户时要读取正文并附上来源链接。',
    parameters: {
      type: 'object',
      properties: {
        query: {
          type: 'string',
          description: '搜索关键词，尽量具体；支持中文，例如「杭州西湖 2027 年度会务服务 招标公告」。',
        },
        max_results: {
          type: 'integer',
          minimum: 1,
          maximum: 10,
          description: '返回结果条数，1–10，默认 5。',
        },
      },
      required: ['query'],
      additionalProperties: false,
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        required: ['ok', 'query', 'engine', 'items', 'count'],
        properties: {
          ok: { type: 'boolean' },
          query: { type: 'string' },
          engine: { type: 'string' },
          items: { type: 'array', items: SEARCH_ITEM_SCHEMA },
          count: { type: 'number' },
          error: { type: 'string' },
        },
      },
      render: (_args, value) => textBlock(value),
    },
    async execute(args) {
      const query = textOf(args && args.query).trim()
      const failed = (error) => ({
        ok: false, query, engine: 'keenable', items: [], count: 0, error,
      })
      if (!query) return failed('query is required')

      const requested = Number(args && args.max_results)
      const limit = Number.isFinite(requested) && requested > 0
        ? Math.min(MAX_RESULTS, Math.max(1, Math.trunc(requested)))
        : DEFAULT_RESULTS
      try {
        const res = await fetch(`${BRIDGE_URL}/search?q=${encodeURIComponent(query)}&n=${limit}`, {
          method: 'GET',
          headers: { accept: 'application/json' },
          signal: AbortSignal.timeout(SEARCH_TIMEOUT_MS),
        })
        const body = await readJson(res)
        if (!res.ok || !body || typeof body !== 'object') {
          return failed(`web-infra bridge HTTP ${res.status}`)
        }
        if (body.ok === false) {
          return failed(String(body.error || 'search bridge returned ok=false').slice(0, 300))
        }
        const items = (Array.isArray(body.items) ? body.items : []).slice(0, limit).map((it) => ({
          title: textOf(it && it.title),
          url: textOf(it && it.url),
          snippet: textOf(it && it.snippet),
          source: textOf(it && it.source),
          publishedAt: textOf(it && (it.publishedAt || it.published_at)),
        }))
        return {
          ok: true,
          query: textOf(body.query) || query,
          engine: textOf(body.engine) || 'keenable',
          items,
          count: items.length,
        }
      } catch (err) {
        return failed(errorText(err, SEARCH_TIMEOUT_MS))
      }
    },
  }
}

function buildExtractTool() {
  return {
    name: 'web_extract',
    description:
      '抓取指定 URL 的 HTML 并用 webxtract 提取正文：返回标题、作者、发布时间、语言与正文 Markdown（最多约 20000 字符，超出时 truncated=true）。' +
      '用于读搜索结果或用户给出的网页正文；只支持 http/https 的 HTML 页面，PDF、图片、JSON 等非 HTML 返回 not_html。' +
      'SSRF 防护会拒绝内网/回环地址；抓不到时不要编造正文，直接说明。',
    parameters: {
      type: 'object',
      properties: {
        url: {
          type: 'string',
          description: '要提取正文的 http/https 网页地址（例如 web_search 返回的 URL）。',
        },
      },
      required: ['url'],
      additionalProperties: false,
    },
    output: {
      schema: EXTRACT_OUTPUT_SCHEMA,
      render: (_args, value) => textBlock(value),
    },
    async execute(args) {
      const url = textOf(args && args.url).trim()
      const fail = (error, extra = {}) => ({ ok: false, url, error, ...extra })
      if (!url) return fail('url is required')
      try {
        const parsed = new URL(url)
        if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
          return fail('invalid_url: only http/https URLs are allowed', { code: 'invalid_url' })
        }
      } catch {
        return fail('invalid_url: malformed URL', { code: 'invalid_url' })
      }

      try {
        const res = await fetch(`${BRIDGE_URL}/extract`, {
          method: 'POST',
          headers: { 'content-type': 'application/json', accept: 'application/json' },
          body: JSON.stringify({ url }),
          signal: AbortSignal.timeout(EXTRACT_TIMEOUT_MS),
        })
        const body = await readJson(res)
        if (!res.ok || !body || typeof body !== 'object') {
          return fail(`web-infra bridge HTTP ${res.status}`)
        }
        if (body.ok === false) {
          const extra = {}
          if (body.contentType) extra.contentType = textOf(body.contentType)
          if (body.code) extra.code = textOf(body.code)
          if (body.finalUrl) extra.finalUrl = textOf(body.finalUrl)
          return fail(String(body.error || 'extract failed').slice(0, 300), extra)
        }
        const out = { ok: true, url: textOf(body.url) || url }
        for (const key of ['finalUrl', 'title', 'author', 'site', 'published', 'publishedAt', 'description', 'language', 'extractorType', 'fallback']) {
          if (typeof body[key] === 'string') out[key] = body[key]
        }
        for (const key of ['isArticle', 'truncated', 'sourceTruncated']) {
          if (typeof body[key] === 'boolean') out[key] = body[key]
        }
        for (const key of ['wordCount', 'contentChars', 'ms']) {
          if (typeof body[key] === 'number' && Number.isFinite(body[key])) out[key] = body[key]
        }
        out.markdown = textOf(body.markdown)
        return out
      } catch (err) {
        return fail(errorText(err, EXTRACT_TIMEOUT_MS))
      }
    },
  }
}

function buildOcrTool() {
  return {
    name: 'ocr_image',
    description:
      '识别图片中的文字（本地 RapidOCR，无需外网）：返回纯文本 text 与逐行 lines（text、score）。' +
      '用户给图片 URL 或要求识别图片文字时调用；image_url 直接传用户给的公网图片链接，也可以传 http://host.docker.internal:17896/sample/ocr-test.png 样本。' +
      '没有图片地址时可用 image_base64（裸 base64 或 data:image/... 数据 URL）。对复杂版面、手写、模糊图片效果有限，识别不到时如实说明。',
    parameters: {
      type: 'object',
      properties: {
        image_url: {
          type: 'string',
          description: '图片地址（http/https 公网图片；本桥的 /sample/ 样本也允许）。与 image_base64 至少给一个。',
        },
        image_base64: {
          type: 'string',
          description: '图片内容：裸 base64 或 data:image/png;base64,... 数据 URL，≤10MB。与 image_url 至少给一个。',
        },
      },
      additionalProperties: false,
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        required: ['ok', 'text', 'lines', 'engine'],
        properties: {
          ok: { type: 'boolean' },
          text: { type: 'string' },
          lines: {
            type: 'array',
            items: {
              type: 'object',
              additionalProperties: false,
              required: ['text', 'score'],
              properties: {
                text: { type: 'string' },
                score: { type: 'number' },
              },
            },
          },
          engine: { type: 'string' },
          ms: { type: 'number' },
          error: { type: 'string' },
        },
      },
      render: (_args, value) => textBlock(value),
    },
    async execute(args) {
      const image_url = textOf(args && args.image_url).trim()
      const image_base64 = textOf(args && args.image_base64).trim()
      const failed = (error) => ({ ok: false, text: '', lines: [], engine: 'rapidocr', error })
      if (!image_url && !image_base64) return failed('image_url or image_base64 is required')

      const payload = {}
      if (image_url) payload.image_url = image_url
      if (image_base64) payload.image_base64 = image_base64
      try {
        const res = await fetch(`${BRIDGE_URL}/ocr`, {
          method: 'POST',
          headers: { 'content-type': 'application/json', accept: 'application/json' },
          body: JSON.stringify(payload),
          signal: AbortSignal.timeout(OCR_TIMEOUT_MS),
        })
        const body = await readJson(res)
        if (!res.ok || !body || typeof body !== 'object') {
          return failed(`web-infra bridge HTTP ${res.status}`)
        }
        if (body.ok === false) {
          return failed(String(body.error || 'ocr failed').slice(0, 300))
        }
        const lines = (Array.isArray(body.lines) ? body.lines : []).map((line) => ({
          text: textOf(line && line.text),
          score: typeof (line && line.score) === 'number' && Number.isFinite(line.score) ? line.score : 0,
        }))
        const out = {
          ok: true,
          text: textOf(body.text),
          lines,
          engine: textOf(body.engine) || 'rapidocr',
        }
        if (typeof body.ms === 'number' && Number.isFinite(body.ms)) out.ms = body.ms
        return out
      } catch (err) {
        return failed(errorText(err, OCR_TIMEOUT_MS))
      }
    },
  }
}
