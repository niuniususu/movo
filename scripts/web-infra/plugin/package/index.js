/**
 * movo-web-tools v0.2.0 — MOVO T-0105b (#19) host infrastructure tools.
 *
 * Five thin, stateless tools that proxy to the host-side `web-infra` bridge
 * (scripts/web-infra/bridge.py, default http://host.docker.internal:17896):
 *   web_extract -> POST /extract     (fetch HTML + webxtract 0.0.7)
 *   ocr_image   -> POST /ocr         (RapidOCR, local ONNX, no external calls)
 *   file_export -> POST /doc/export  (docx/pdf/xlsx/md -> scripts/web-infra/files/)
 *   file_read   -> POST /doc/read    (text out of exported files or public URLs)
 *   notify_send -> POST /notify      (webhook/feishu/wecom/dingtalk/email)
 *
 * v0.2.0 removed the old `web_search` tool (free Keenable search was
 * unreliable). The bridge keeps GET /search only as a legacy endpoint.
 *
 * The runtime host container has no direct internet, so the bridge must run on
 * the Windows host. The plugin keeps no state. Every tool is failure-safe:
 * errors come back as `{ok:false, error}` JSON text blocks, never thrown.
 */

export const name = 'movo-web-tools'
export const inject = ['tools']

const BRIDGE_URL = (process.env.MOVO_WEB_INFRA_BRIDGE || 'http://host.docker.internal:17896').replace(/\/+$/, '')
const EXTRACT_TIMEOUT_MS = 65_000
const OCR_TIMEOUT_MS = 60_000
const EXPORT_TIMEOUT_MS = 120_000
const READ_TIMEOUT_MS = 90_000
const NOTIFY_TIMEOUT_MS = 30_000
const EXPORT_FORMATS = ['docx', 'pdf', 'xlsx', 'md']
const NOTIFY_CHANNELS = ['webhook', 'feishu', 'wecom', 'dingtalk', 'email']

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
  ctx.effect(() => ctx.tools.register(buildExtractTool()), 'web-infra: web_extract')
  ctx.effect(() => ctx.tools.register(buildOcrTool()), 'web-infra: ocr_image')
  ctx.effect(() => ctx.tools.register(buildFileExportTool()), 'web-infra: file_export')
  ctx.effect(() => ctx.tools.register(buildFileReadTool()), 'web-infra: file_read')
  ctx.effect(() => ctx.tools.register(buildNotifyTool()), 'web-infra: notify_send')
}

function buildExtractTool() {
  return {
    name: 'web_extract',
    description:
      '抓取指定 URL 的 HTML 并用 webxtract 提取正文：返回标题、作者、发布时间、语言与正文 Markdown（最多约 20000 字符，超出时 truncated=true）。' +
      '用于读用户给出的网页正文；只支持 http/https 的 HTML 页面，PDF、图片、JSON 等非 HTML 返回 not_html。' +
      'SSRF 防护会拒绝内网/回环地址；抓不到时不要编造正文，直接说明。要读本桥导出的 docx/xlsx/pdf/md 文件，请用 file_read。',
    parameters: {
      type: 'object',
      properties: {
        url: {
          type: 'string',
          description: '要提取正文的 http/https 网页地址。',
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

function buildFileExportTool() {
  return {
    name: 'file_export',
    description:
      '把内容导出成真实文件并保存到宿主机桥的 files 目录：format 支持 docx / pdf / xlsx / md。' +
      'docx、pdf 用 content（Markdown 文本，或简单 HTML 文档；docx 支持 # 标题、列表、表格，HTML 的 h1-h3/p/li/table 会转成可读文本）；' +
      'xlsx 用 rows（二维数组，首行当表头；或对象数组，键当表头），可用 sheet_name 指定工作表名；md 原样写入 content。' +
      'title 作为文档标题，filename 可指定文件名（自动补正确扩展名）。返回 {ok, format, filename, bytes, url}。' +
      '返回的 url 是宿主机桥地址，可用 file_read 回读；文件只在宿主机本地保留。',
    parameters: {
      type: 'object',
      properties: {
        format: {
          type: 'string',
          enum: ['docx', 'pdf', 'xlsx', 'md'],
          description: '输出格式：docx、pdf、xlsx 或 md。',
        },
        filename: {
          type: 'string',
          description: '可选文件名（不含目录；扩展名会按 format 补全/替换）。不填则用 title 或时间戳。',
        },
        title: {
          type: 'string',
          description: '可选文档标题；docx/pdf 会写在正文前，md 不自动添加。',
        },
        content: {
          type: 'string',
          description: 'docx/pdf/md 必填：Markdown 文本，或简单 HTML 文档（如已有 artifact 的 HTML）。',
        },
        rows: {
          type: 'array',
          description: 'xlsx 必填：二维数组（首行可当表头）或对象数组（例如 [{"名称":"甲","数量":2}]）。',
        },
        sheet_name: {
          type: 'string',
          description: 'xlsx 工作表名，默认 Sheet1。',
        },
      },
      required: ['format'],
      additionalProperties: false,
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        required: ['ok'],
        properties: {
          ok: { type: 'boolean' },
          format: { type: 'string' },
          filename: { type: 'string' },
          bytes: { type: 'number' },
          url: { type: 'string' },
          ms: { type: 'number' },
          error: { type: 'string' },
          code: { type: 'string' },
        },
      },
      render: (_args, value) => textBlock(value),
    },
    async execute(args) {
      const a = args && typeof args === 'object' ? args : {}
      const format = textOf(a.format).trim().toLowerCase()
      const fail = (error, code) => ({ ok: false, ...(code ? { code } : {}), error: String(error).slice(0, 300) })
      if (!EXPORT_FORMATS.includes(format)) {
        return fail('format must be one of docx, pdf, xlsx, md')
      }
      if (format === 'xlsx') {
        if (!Array.isArray(a.rows)) return fail('rows is required for format xlsx and must be an array')
      } else if (!textOf(a.content).trim()) {
        return fail(`content is required for format ${format}`)
      }
      const payload = { format }
      if (textOf(a.filename).trim()) payload.filename = a.filename.trim()
      if (textOf(a.title).trim()) payload.title = a.title.trim()
      if (typeof a.content === 'string') payload.content = a.content
      if (Array.isArray(a.rows)) payload.rows = a.rows
      if (textOf(a.sheet_name).trim()) payload.sheet_name = a.sheet_name.trim()

      try {
        const res = await fetch(`${BRIDGE_URL}/doc/export`, {
          method: 'POST',
          headers: { 'content-type': 'application/json', accept: 'application/json' },
          body: JSON.stringify(payload),
          signal: AbortSignal.timeout(EXPORT_TIMEOUT_MS),
        })
        const body = await readJson(res)
        if (!res.ok || !body || typeof body !== 'object') {
          return fail(`web-infra bridge HTTP ${res.status}`)
        }
        if (body.ok === false) {
          return fail(String(body.error || 'export failed'), textOf(body.code) || undefined)
        }
        const out = { ok: true, format: textOf(body.format) || format }
        if (typeof body.filename === 'string') out.filename = body.filename
        if (typeof body.bytes === 'number' && Number.isFinite(body.bytes)) out.bytes = body.bytes
        if (typeof body.url === 'string') out.url = body.url
        if (typeof body.ms === 'number' && Number.isFinite(body.ms)) out.ms = body.ms
        return out
      } catch (err) {
        return fail(errorText(err, EXPORT_TIMEOUT_MS))
      }
    },
  }
}

function buildFileReadTool() {
  return {
    name: 'file_read',
    description:
      '读取本桥 /files/ 下导出的文件，或抓取一个公开 http(s) URL 并按扩展名文本化：支持 md / html / csv / txt 直接读、docx 抽段落+表格、xlsx 读单元格、pdf 抽文字。' +
      '返回 {ok, text, chars, truncated, format}，最多 20000 字符（truncated=true 表示还有更多）。' +
      '只能读本桥导出的文件或公网地址；其他内网/回环地址会被 SSRF 防护拒绝。读不到就如实说，不要编造内容。',
    parameters: {
      type: 'object',
      properties: {
        url: {
          type: 'string',
          description: '必填：本桥返回的文件 URL（http://host.docker.internal:17896/files/...），或任意公开 http/https 文件/网页 URL。',
        },
      },
      required: ['url'],
      additionalProperties: false,
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        required: ['ok', 'text', 'chars', 'truncated', 'format'],
        properties: {
          ok: { type: 'boolean' },
          text: { type: 'string' },
          chars: { type: 'number' },
          truncated: { type: 'boolean' },
          format: { type: 'string' },
          url: { type: 'string' },
          ms: { type: 'number' },
          error: { type: 'string' },
          code: { type: 'string' },
        },
      },
      render: (_args, value) => textBlock(value),
    },
    async execute(args) {
      const url = textOf(args && args.url).trim()
      const fail = (error, code, format = '') => ({
        ok: false, text: '', chars: 0, truncated: false, format, ...(code ? { code } : {}), error: String(error).slice(0, 300),
      })
      if (!url) return fail('url is required')
      try {
        const parsed = new URL(url)
        if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
          return fail('invalid_url: only http/https URLs are allowed', 'invalid_url')
        }
      } catch {
        return fail('invalid_url: malformed URL', 'invalid_url')
      }
      try {
        const res = await fetch(`${BRIDGE_URL}/doc/read`, {
          method: 'POST',
          headers: { 'content-type': 'application/json', accept: 'application/json' },
          body: JSON.stringify({ url }),
          signal: AbortSignal.timeout(READ_TIMEOUT_MS),
        })
        const body = await readJson(res)
        if (!res.ok || !body || typeof body !== 'object') {
          return fail(`web-infra bridge HTTP ${res.status}`)
        }
        if (body.ok === false) {
          return fail(String(body.error || 'read failed'), textOf(body.code) || undefined, textOf(body.format))
        }
        const out = {
          ok: true,
          text: textOf(body.text),
          chars: typeof body.chars === 'number' && Number.isFinite(body.chars) ? body.chars : textOf(body.text).length,
          truncated: body.truncated === true,
          format: textOf(body.format),
        }
        if (typeof body.url === 'string') out.url = body.url
        if (typeof body.ms === 'number' && Number.isFinite(body.ms)) out.ms = body.ms
        return out
      } catch (err) {
        return fail(errorText(err, READ_TIMEOUT_MS))
      }
    },
  }
}

function buildNotifyTool() {
  return {
    name: 'notify_send',
    description:
      '发送通知：channel 支持 webhook、feishu、wecom、dingtalk、email。' +
      'webhook 会向 webhook_url POST JSON {title,text,source:"movo-web-tools",ts}；feishu/wecom/dingtalk 用各自的群机器人文本消息格式（标题+正文拼成一段）；' +
      'email 需要宿主桥已配置 SMTP（scripts/web-infra/notify.env 或环境变量），并传 to、subject。' +
      'webhook_url 必须是 http/https；仅允许 host.docker.internal / localhost / 127.0.0.1 作为本地接收器，其它内网地址被 SSRF 防护拒绝。' +
      '返回 {ok, channel, delivered, status}；未真正送达时 ok=false、delivered=false，不要对用户谎称已发送。',
    parameters: {
      type: 'object',
      properties: {
        channel: {
          type: 'string',
          enum: ['webhook', 'feishu', 'wecom', 'dingtalk', 'email'],
          description: '通知渠道：webhook、feishu、wecom、dingtalk 或 email。',
        },
        text: {
          type: 'string',
          description: '必填：通知正文。',
        },
        title: {
          type: 'string',
          description: '可选标题；feishu/wecom/dingtalk 会把「标题\\n正文」作为消息文本。',
        },
        webhook_url: {
          type: 'string',
          description: 'webhook 及 feishu/wecom/dingtalk 必填：http/https 接收地址（群机器人 webhook）。',
        },
        to: {
          type: 'string',
          description: 'email 必填：收件人地址（多个可用逗号分隔）。',
        },
        subject: {
          type: 'string',
          description: 'email 可选主题，默认用 title 或「MOVO 通知」。',
        },
      },
      required: ['channel', 'text'],
      additionalProperties: false,
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        required: ['ok', 'channel', 'delivered'],
        properties: {
          ok: { type: 'boolean' },
          channel: { type: 'string' },
          delivered: { type: 'boolean' },
          status: { type: 'number' },
          ms: { type: 'number' },
          error: { type: 'string' },
          code: { type: 'string' },
        },
      },
      render: (_args, value) => textBlock(value),
    },
    async execute(args) {
      const a = args && typeof args === 'object' ? args : {}
      const channel = textOf(a.channel).trim().toLowerCase()
      const fail = (error, code, status) => ({
        ok: false,
        channel,
        delivered: false,
        ...(typeof status === 'number' && Number.isFinite(status) ? { status } : {}),
        ...(code ? { code } : {}),
        error: String(error).slice(0, 300),
      })
      if (!NOTIFY_CHANNELS.includes(channel)) {
        return fail('channel must be one of webhook, feishu, wecom, dingtalk, email')
      }
      if (!textOf(a.text).trim()) return fail('text is required')
      const payload = { channel, text: a.text }
      for (const key of ['title', 'webhook_url', 'to', 'subject']) {
        if (textOf(a[key]).trim()) payload[key] = a[key].trim()
      }
      if ((channel === 'webhook' || channel === 'feishu' || channel === 'wecom' || channel === 'dingtalk') && !payload.webhook_url) {
        return fail(`webhook_url is required for channel ${channel}`)
      }
      try {
        const res = await fetch(`${BRIDGE_URL}/notify`, {
          method: 'POST',
          headers: { 'content-type': 'application/json', accept: 'application/json' },
          body: JSON.stringify(payload),
          signal: AbortSignal.timeout(NOTIFY_TIMEOUT_MS),
        })
        const body = await readJson(res)
        if (!res.ok || !body || typeof body !== 'object') {
          return fail(`web-infra bridge HTTP ${res.status}`)
        }
        const out = {
          ok: body.ok === true,
          channel: textOf(body.channel) || channel,
          delivered: body.delivered === true,
        }
        if (typeof body.status === 'number' && Number.isFinite(body.status)) out.status = body.status
        if (typeof body.ms === 'number' && Number.isFinite(body.ms)) out.ms = body.ms
        if (out.ok !== true || out.delivered !== true) {
          out.ok = false
          out.delivered = false
          out.error = String(body.error || 'notification was not delivered').slice(0, 300)
          if (textOf(body.code)) out.code = body.code
        }
        return out
      } catch (err) {
        return fail(errorText(err, NOTIFY_TIMEOUT_MS))
      }
    },
  }
}
