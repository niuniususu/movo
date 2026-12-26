// 模板参考 · setup 骨架（复制到新业务目录后改写常量即可；不做生成器）
//
// 只用现有 admin/user API：创建/更新 external HTTP 工具 → 计算编译后的模型侧工具名 →
// 创建/更新并发布业务 Agent（pages / flows / uiBindings / toolAllowlist）→ 读回校验 + 公共接口探测。
// 不依赖 DSH 插件；不降级：平台不支持 uiBindings / schema file 字段时直接失败并给出原因。
//
// 运行前：启动 mock 业务服务（node reference/mock-business.mjs），并准备含 adminToken/userToken 的 tokens 文件。
// 环境变量：MOVO_BASE_URL、MOVO_TOKENS、MOVO_MOCK_PUBLIC_URL、MOVO_MOCK_HOST_URL、MOVO_TEMPLATE_SETUP_OUT。
import fs from 'node:fs'
import path from 'node:path'
import crypto from 'node:crypto'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const BASE = (process.env.MOVO_BASE_URL || 'http://localhost:3000').replace(/\/+$/, '')
const TOKENS_PATH = process.env.MOVO_TOKENS || 'D:/movo-poc/poc/tokens.json'
const OUT_PATH = process.env.MOVO_TEMPLATE_SETUP_OUT || path.join(HERE, 'dist', 'setup.json')
// 工具配置里的业务地址（runtime host 容器视角）；宿主机直连地址用于 setup 自己的健康检查。
const MOCK_PUBLIC_URL = (process.env.MOVO_MOCK_PUBLIC_URL || 'http://host.docker.internal:17899').replace(/\/+$/, '')
const MOCK_HOST_URL = (process.env.MOVO_MOCK_HOST_URL || 'http://127.0.0.1:17899').replace(/\/+$/, '')

// ---- 改写这里：业务标识 ---------------------------------------------------
const AGENT_KEY = 'service-request-desk'      // ^[a-z][a-z0-9_-]{1,47}$
const AGENT_NAME = '服务申请专员'
const AGENT_DESC = '填写服务申请并上传附件 → 建单 → 生成可编辑的处理回复草稿。'
const PAGE_ID = 'service-request-form'
const FLOW_ID = 'service-request'
// ---------------------------------------------------------------------------

const out = { startedAt: new Date().toISOString(), base: BASE, degraded: false, tools: [], checks: {}, steps: [] }
const log = (...args) => { const line = args.map((x) => (typeof x === 'string' ? x : JSON.stringify(x))).join(' '); console.log(line); out.steps.push(line) }
const assert = (cond, msg) => { if (!cond) throw new Error(msg) }

async function api(method, p, body, token) {
  const headers = { Accept: 'application/json' }
  if (token) headers.Authorization = 'Bearer ' + token
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  const res = await fetch(BASE + p, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) })
  const text = await res.text()
  let json
  try { json = JSON.parse(text) } catch { json = { _raw: text.slice(0, 1000) } }
  return { status: res.status, json, text }
}
const detailOf = (r) => (r.json && typeof r.json === 'object' ? JSON.stringify(r.json.detail || r.json._raw || r.json) : String(r.text || '')).slice(0, 800)
const listOf = (j) => (Array.isArray(j) ? j : (j && Array.isArray(j.data) ? j.data : (j && j.data && Array.isArray(j.data.items) ? j.data.items : [])))

/** 与 chat-api dsh_runtime/profile/tools.py::_name 相同的编译规则。 */
function compiledToolName(toolId, label) {
  const safe = String(label).replace(/[^a-zA-Z0-9_]+/g, '_').replace(/^_+|_+$/g, '').toLowerCase() || 'tool'
  const digest = crypto.createHash('sha256').update(`http:${toolId}:${label}`).digest('hex').slice(0, 10)
  return `askai_http_${safe.slice(0, 80)}_${digest}`
}

// ---- 改写这里：external HTTP 工具定义 -------------------------------------
// inputSchema 节点：{name, type: String|Integer|Number|Boolean|Object|Array, location: Body|Query|Path|Header, required, description}
// - Path 参数在 url 里写 {name} 占位；Query 参数会拼到查询串；Body 参数汇总成 JSON body。
// - 数组参数用 type:"Array" 且不给 children（items 为任意），在 description 里写清元素形状，避免模型多传字段被 schema 拒绝。
function toolDefs(base) {
  return [
    {
      name: 'request_open_form', type: 'http', status: 'active', tags: ['template'],
      description: '打开「填写服务申请」表单（交互页，内联展示）。用户提出需求时先调用本工具；调用后一句话请用户在表单里填写并提交，不要先建单。',
      usageHint: '可选 topic：用户已提到的需求关键词。',
      config: {
        url: `${base}/api/form-intent`, method: 'POST', timeoutSeconds: 20, authType: 'none', headers: { Accept: 'application/json' },
        inputSchema: [{ name: 'topic', type: 'String', location: 'Body', required: false, description: '可选：需求关键词' }],
      },
    },
    {
      name: 'request_create', type: 'http', status: 'active', tags: ['template'],
      description: '提交服务申请（建单）：参数取自 [交互页提交] 消息的 values。仅在用户提交表单之后调用；attachments 原样复制 values.attachments。',
      usageHint: 'attachments 每项 {fileId,name,size,mime,url}，至少 1 项。',
      config: {
        url: `${base}/api/requests`, method: 'POST', timeoutSeconds: 30, authType: 'none', headers: { Accept: 'application/json' },
        inputSchema: [
          { name: 'contactName', type: 'String', location: 'Body', required: true, description: '联系人' },
          { name: 'need', type: 'String', location: 'Body', required: true, description: '需求描述（至少 5 个字）' },
          { name: 'attachments', type: 'Array', location: 'Body', required: true, description: '附件文件引用数组，来自 values.attachments，每项 {fileId,name,size,mime,url}' },
        ],
      },
    },
    {
      name: 'request_reply_draft', type: 'http', status: 'active', tags: ['template'],
      description: '取回复草稿：返回 {ok, title, summary, draftHtml, ...}，系统据此展示可编辑的回复文档。只在建单成功后调用。',
      usageHint: '只传 requestId。',
      config: {
        url: `${base}/api/requests/{requestId}/reply`, method: 'GET', timeoutSeconds: 25, authType: 'none', headers: { Accept: 'application/json' },
        inputSchema: [{ name: 'requestId', type: 'Path', location: 'Path', required: true, description: '建单返回的申请单号' }],
      },
    },
  ]
}

// ---- 改写这里：Agent 配置（pages / flows / uiBindings） -------------------
function buildConfig(html, instructionsTemplate, names) {
  const instructions = String(instructionsTemplate)
    .split('{{OPEN_FORM_TOOL}}').join(names.open_form)
    .split('{{CREATE_TOOL}}').join(names.create)
    .split('{{DRAFT_TOOL}}').join(names.draft)
    .trim()
  return {
    key: AGENT_KEY, name: AGENT_NAME, description: AGENT_DESC,
    instructions,
    themeId: '', icon: '', skillIds: [], defaultSkillId: '', knowledgeBaseIds: [], knowledgeQaEnabled: false,
    modelInstanceId: '', pluginIds: [], toolApproval: [],
    toolAllowlist: [names.open_form, names.create, names.draft],
    subAgents: [], cards: [], entry: {}, reasoningLevel: '',
    pages: [{
      id: PAGE_ID, title: '填写服务申请', description: '填写联系人、需求并上传附件。',
      html, ttlSeconds: 1800,
      display: 'inline', // 内联在对话消息流里；drawer = 右侧抽屉
      schema: {
        fields: [
          { name: 'contactName', label: '联系人', type: 'text', required: true },
          { name: 'need', label: '需求描述', type: 'textarea', required: true },
          // file 字段：options.maxFiles（默认 1，≤10）、maxSizeMb（默认 10，≤50；平台硬上限 20MB）、accept（mime 精确值/前缀或扩展名数组）
          { name: 'attachments', label: '附件', type: 'file', required: true, options: { maxFiles: 3, maxSizeMb: 10, accept: ['image/*', 'application/pdf', '.pdf'] } },
        ],
      },
    }],
    // flow 步骤：open_form（按 pageId 匹配）→ 可选 job（需要进度卡时加）→ artifact（回复文档）。
    // 完整三步示例（含 job 进度与修订）见 ../../complaint-demo/agent-config.mjs。
    flows: [{ id: FLOW_ID, title: '服务申请处理', steps: [{ type: 'open_form', pageId: PAGE_ID }, { type: 'artifact' }] }],
    // uiBindings：tool 必须是编译后的模型侧工具名；ui 是一段普通 JSON，字符串 "$.a.b" 表示对工具结果 JSON 的整值引用。
    // 业务接口只返回业务 JSON（不含 __movo_ui），UI 指令完全由这里声明式映射出来。
    uiBindings: [
      { tool: names.open_form, when: '$.ok', ui: { type: 'open_form', title: '$.title', pageId: '$.formId', data: {} } },
      { tool: names.draft, when: '$.ok', ui: { type: 'artifact', title: '$.title', data: { html: '$.draftHtml', summary: '$.summary' } } },
      // 需要进度卡时（业务返回 ticketId 与 callbackToken）：
      // { tool: names.create, when: '$.ok', ui: { type: 'job', jobId: '$.requestId', pushToken: '$.callbackToken', title: '处理进度' } },
    ],
  }
}

async function main() {
  const tokens = JSON.parse(fs.readFileSync(TOKENS_PATH, 'utf8').replace(/^\uFEFF/, ''))
  const at = tokens.adminToken
  const ut = tokens.userToken
  assert(at && ut, 'tokens 文件需含 adminToken、userToken')

  // 0) 业务服务健康检查（宿主机直连地址）
  const health = await fetch(`${MOCK_HOST_URL}/health`).then((r) => r.json()).catch((e) => ({ ok: false, error: String(e) }))
  assert(health && health.ok === true, `mock 业务服务不可达：先启动 reference/mock-business.mjs（${MOCK_HOST_URL}/health）`)
  log('mock health:', health)

  // 1) external HTTP tools：创建或更新，再激活
  const existingTools = listOf((await api('GET', '/admin-api/api/tools', undefined, at)).json)
  const names = {}
  for (const def of toolDefs(MOCK_PUBLIC_URL)) {
    const found = existingTools.find((t) => t && t.name === def.name && String(t.type || 'http') === 'http')
    let res = found
      ? await api('PUT', `/admin-api/api/tools/${encodeURIComponent(found.id)}`, def, at)
      : await api('POST', '/admin-api/api/tools', def, at)
    if (res.status >= 300) throw new Error(`tool ${def.name} upsert failed: HTTP ${res.status} ${detailOf(res)}`)
    let doc = res.json
    if (doc.status !== 'active') { // POST 创建后默认 disabled
      const patched = await api('PATCH', `/admin-api/api/tools/${encodeURIComponent(doc.id)}`, { status: 'active' }, at)
      if (patched.status >= 300) throw new Error(`tool ${def.name} activate failed: ${detailOf(patched)}`)
      doc = patched.json
    }
    const key = def.name.replace(/^request_/, '').replace('reply_draft', 'draft')
    names[key] = compiledToolName(doc.id, def.name)
    out.tools.push({ name: def.name, id: doc.id, status: doc.status, compiledName: names[key] })
    log(`tool ready: ${def.name} → ${names[key]}`)
  }
  assert(names.open_form && names.create && names.draft, 'compiled tool names incomplete')

  // 2) Agent：创建或更新 → 发布 → 读回校验
  const html = fs.readFileSync(path.join(HERE, 'form.html'), 'utf8')
  const instructionsTemplate = fs.readFileSync(path.join(HERE, 'instructions.md'), 'utf8')
  const cfg = buildConfig(html, instructionsTemplate, names)
  assert(!/\{\{[A-Z_]+\}\}/.test(cfg.instructions), 'instructions 还有未替换的占位符')

  const agents = listOf((await api('GET', '/admin-api/api/business-agents', undefined, at)).json)
  const existing = agents.find((a) => a && a.key === AGENT_KEY)
  let save
  if (existing) {
    const payload = { ...cfg }
    delete payload.key
    save = await api('PATCH', `/admin-api/api/business-agents/${existing.id}`, payload, at)
  } else {
    save = await api('POST', '/admin-api/api/business-agents', cfg, at)
  }
  if (save.status >= 300) throw new Error(`agent save failed: HTTP ${save.status} ${detailOf(save)}（检查 admin-api 是否支持 uiBindings 与 schema file 字段）`)
  const aid = (save.json && (save.json.id || (save.json.data && save.json.data.id))) || (existing && existing.id)
  assert(aid, 'agent id missing after save')

  const pub = await api('POST', `/admin-api/api/business-agents/${encodeURIComponent(aid)}/publish`, {}, at)
  if (pub.status >= 300) throw new Error(`agent publish failed: HTTP ${pub.status} ${detailOf(pub)}（不降级）`)
  log('published', aid, detailOf(pub).slice(0, 160))

  const got = await api('GET', `/admin-api/api/business-agents/${encodeURIComponent(aid)}`, undefined, at)
  const gd = (got.json && got.json.data && got.json.data.id) ? got.json.data : got.json
  out.agent = { id: aid, key: gd.key, status: gd.status, publishedVersion: gd.publishedVersion, pluginIds: gd.pluginIds || [], toolAllowlist: gd.toolAllowlist || [], flow: gd.flows, uiBindings: gd.uiBindings }
  assert(gd.status === 'active' && Number(gd.publishedVersion) >= 1, 'agent not active/published: ' + JSON.stringify({ status: gd.status, publishedVersion: gd.publishedVersion }))
  assert((gd.pluginIds || []).length === 0, 'agent must not depend on a DSH plugin')
  assert(JSON.stringify(gd.toolAllowlist) === JSON.stringify([names.open_form, names.create, names.draft]), 'toolAllowlist mismatch')
  assert((gd.uiBindings || []).length === 2 && (gd.uiBindings || []).every((b) => b.ui && ['open_form', 'artifact'].includes(b.ui.type)), 'uiBindings missing on published agent')
  out.checks.published = true
  log('agent verified:', JSON.stringify({ status: gd.status, publishedVersion: gd.publishedVersion, allowlist: gd.toolAllowlist }).slice(0, 300))

  // 3) 公共接口探测（user token）
  const pages = await api('GET', `/askai-api/api/interaction-pages?agentKey=${AGENT_KEY}`, undefined, ut)
  const pageOne = await api('GET', `/askai-api/api/interaction-pages/${PAGE_ID}?agentKey=${AGENT_KEY}`, undefined, ut)
  const manifest = await api('GET', `/askai-api/api/ui/manifest?agentKey=${AGENT_KEY}`, undefined, ut)
  out.checks.publicPages = pages.status === 200 && pageOne.status === 200
  out.checks.publicManifest = manifest.status === 200
  log('probes: pages', pages.status, 'page', pageOne.status, 'manifest', manifest.status)
  assert(out.checks.publicPages, 'public interaction-pages probe failed')

  // 4) 业务冒烟（直接访问 mock，断言业务响应没有 __movo_ui）
  const post = async (p, body) => (await fetch(MOCK_HOST_URL + p, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) })).json()
  const intent = await post('/api/form-intent', {})
  assert(intent.ok === true && intent.formId === PAGE_ID && !JSON.stringify(intent).includes('__movo_ui'), 'form-intent smoke failed')
  const created = await post('/api/requests', { contactName: '模板验收', need: '这是一条模板冒烟服务申请', attachments: [{ fileId: 'smoke-1', name: 'demo.pdf', size: 12, mime: 'application/pdf' }] })
  assert(created.ok === true && created.requestId && !JSON.stringify(created).includes('__movo_ui'), 'create smoke failed')
  const draft = await (await fetch(`${MOCK_HOST_URL}/api/requests/${encodeURIComponent(created.requestId)}/reply`)).json()
  assert(draft.ok === true && draft.title && draft.summary && draft.draftHtml.startsWith('<!doctype html>') && !JSON.stringify(draft).includes('__movo_ui'), 'reply smoke failed')
  out.checks.businessSmoke = true
  out.ok = true
  out.finishedAt = new Date().toISOString()
  log('SETUP OK (template reference)')
}

let code = 0
try { await main() } catch (err) { code = 1; out.ok = false; out.error = String((err && err.stack) || err); console.error('SETUP ERROR', out.error); out.finishedAt = new Date().toISOString() }
fs.mkdirSync(path.dirname(OUT_PATH), { recursive: true })
fs.writeFileSync(OUT_PATH, JSON.stringify(out, null, 2))
console.log('setup result written to', OUT_PATH)
process.exit(code)
