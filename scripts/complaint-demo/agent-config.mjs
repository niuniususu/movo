// 投诉处理单 · Agent 配置（纯函数，setup.mjs 与 selftest.mjs 共用）。
// 这里没有任何平台代码：只产出 admin-api /api/business-agents 的配置对象。
import crypto from 'node:crypto'

export const AGENT_KEY = 'complaint-desk'
export const AGENT_NAME = '投诉处理专员'
export const AGENT_DESC = '受理投诉 → 真实上传凭证 → 建单并实时展示处理进度（受理→核实→处理→回复草稿）→ 生成可编辑的处理回复草稿，支持批注修订。'
export const PAGE_ID = 'complaint-form'
export const FLOW_ID = 'complaint-handling'
export const JOB_TITLE = '投诉处理进度'

/** admin external tools 的展示名（也是编译后工具名的可读前缀与摘要输入）。 */
export const TOOL_NAMES = {
  open_form: 'complaint_open_form',
  create: 'complaint_create',
  status: 'complaint_status',
  draft: 'complaint_reply_draft',
  revise: 'complaint_revise_reply',
}

/**
 * 复刻 chat-api `dsh_runtime/profile/tools.py::_name("http", tool_id, name)`：
 *   safe = re.sub(r"[^a-zA-Z0-9_]+", "_", label).strip("_").lower() or "tool"
 *   digest = sha256("http:{tool_id}:{label}")[:10]
 *   return f"askai_http_{safe[:80]}_{digest}"
 * 这个编译名才是模型看到的工具名、toolAllowlist 的条目、以及 uiBindings[].tool 的匹配值。
 */
export function compiledToolName(toolId, label) {
  const safe = String(label || '').replace(/[^a-zA-Z0-9_]+/g, '_').replace(/^_+|_+$/g, '').toLowerCase() || 'tool'
  const digest = crypto.createHash('sha256').update(`http:${toolId}:${label}`).digest('hex').slice(0, 10)
  return `askai_http_${safe.slice(0, 80)}_${digest}`
}

/** 业务服务地址（runtime host 容器内经 host.docker.internal 访问宿主机端口）。 */
export function defaultMockPublicUrl() {
  return String(process.env.MOVO_MOCK_PUBLIC_URL || 'http://host.docker.internal:17892').replace(/\/+$/, '')
}

/** 给 admin-api /api/tools 的工具定义（展示名 → 编译名由工具 id 决定）。 */
export function toolDefinitions(publicBase = defaultMockPublicUrl()) {
  const base = String(publicBase).replace(/\/+$/, '')
  return [
    {
      name: TOOL_NAMES.open_form,
      type: 'http',
      status: 'active',
      tags: ['complaint', 'ui'],
      description: '打开投诉表单（交互页 complaint-form，内联展示）：让用户填写投诉类型、订单号、联系人、联系电话、诉求、情况描述，并真实上传投诉凭证。用户提出投诉、售后或维权诉求时先调用本工具；调用后用一句话请用户在表单里填写并提交，不要用文字逐项追问，不要先建单。',
      usageHint: '可选 topic：用户已提到的投诉类型或订单号（只作提示，不要猜没说的信息）。',
      config: {
        url: `${base}/api/complaint-form-intent`,
        method: 'POST',
        timeoutSeconds: 20,
        authType: 'none',
        headers: { Accept: 'application/json' },
        inputSchema: [
          { name: 'topic', type: 'String', location: 'Body', required: false, description: '可选的提示：用户已提到的投诉类型或订单号' },
        ],
      },
    },
    {
      name: TOOL_NAMES.create,
      type: 'http',
      status: 'active',
      tags: ['complaint', 'business'],
      description: '投诉建单：把 [交互页提交] 消息 values 里的投诉信息与已上传的凭证文件引用提交给业务服务，返回 {ok, ticketId, callbackToken, status, stage, percent, ...}。必须在用户提交投诉表单之后调用；vouchers 必须原样取自 values.vouchers，不要编造文件引用。',
      usageHint: 'vouchers 是数组，每一项形如 {fileId, name, size, mime, url}（url 为带签名的下载地址）；请整体原样复制。',
      config: {
        url: `${base}/api/complaints`,
        method: 'POST',
        timeoutSeconds: 30,
        authType: 'none',
        headers: { Accept: 'application/json' },
        inputSchema: [
          { name: 'complaintType', type: 'String', location: 'Body', required: true, description: '投诉类型：商品质量问题 / 物流配送问题 / 服务态度问题 / 价格与发票问题 / 其他问题' },
          { name: 'orderNo', type: 'String', location: 'Body', required: true, description: '订单号' },
          { name: 'contactName', type: 'String', location: 'Body', required: true, description: '联系人姓名' },
          { name: 'contactPhone', type: 'String', location: 'Body', required: true, description: '11 位手机号' },
          { name: 'demand', type: 'String', location: 'Body', required: true, description: '诉求：退款 / 换货/补发 / 赔偿 / 道歉与整改 / 其他诉求' },
          { name: 'description', type: 'String', location: 'Body', required: true, description: '投诉情况描述（至少 5 个字）' },
          {
            name: 'vouchers',
            type: 'Array',
            location: 'Body',
            required: true,
            description: '投诉凭证文件引用数组（来自 [交互页提交] values.vouchers），每项 {fileId, name, size, mime, url}；至少 1 项。',
          },
        ],
      },
    },
    {
      name: TOOL_NAMES.status,
      type: 'http',
      status: 'active',
      tags: ['complaint', 'business'],
      description: '查询投诉工单处理进度：返回 {ok, ticketId, status, stage, percent, ready, stages, message, ...}。stage 依次为 受理 → 核实 → 处理 → 回复草稿；waitSeconds>0 时服务端会等待处理完成或超时（最多 25 秒）。建单后用它等待处理完成，ready:true 后再调用 complaint_reply_draft。',
      usageHint: 'waitSeconds 建议传 20；返回 ready:false 时可再次调用。',
      config: {
        url: `${base}/api/complaints/{ticketId}`,
        method: 'GET',
        timeoutSeconds: 45,
        authType: 'none',
        headers: { Accept: 'application/json' },
        inputSchema: [
          { name: 'ticketId', type: 'String', location: 'Path', required: true, description: '建单返回的工单号，如 CPT-20261226-AB12CD34' },
          { name: 'waitSeconds', type: 'Number', location: 'Query', required: false, description: '可选：等待处理完成的最长秒数，0–25；建议 20' },
        ],
      },
    },
    {
      name: TOOL_NAMES.draft,
      type: 'http',
      status: 'active',
      tags: ['complaint', 'business'],
      description: '取投诉处理完成后的回复草稿（首次生成）：返回 {ok, ticketId, title, summary, draftHtml, replyVersion, ...}。仅当 complaint_status 返回 ready:true 后调用；只传 ticketId，不要传 artifactId。系统会依据 uiBindings 把 title/summary/draftHtml 展示为可编辑的回复文档。',
      usageHint: '只传 ticketId；返回 ok:false 时按 message 提示先等待处理完成。',
      config: {
        url: `${base}/api/complaints/{ticketId}/reply-draft`,
        method: 'GET',
        timeoutSeconds: 25,
        authType: 'none',
        headers: { Accept: 'application/json' },
        inputSchema: [
          { name: 'ticketId', type: 'String', location: 'Path', required: true, description: '建单返回的工单号' },
        ],
      },
    },
    {
      name: TOOL_NAMES.revise,
      type: 'http',
      status: 'active',
      tags: ['complaint', 'business'],
      description: '按用户对回复草稿的批注生成修订版：传入 ticketId、documentRef（[路书批注] 消息里的 artifactId，原样传入）与 revisionNote（批注要点）。返回新的 title/summary/draftHtml，并回显 documentRef（作为业务侧的回复文档引用）；系统据此为同一份回复文档追加新版本。',
      usageHint: 'documentRef 形如 art_ + 16 位十六进制；revisionNote 用一句中文概括批注要点。',
      config: {
        url: `${base}/api/complaints/{ticketId}/reply-revision`,
        method: 'POST',
        timeoutSeconds: 25,
        authType: 'none',
        headers: { Accept: 'application/json' },
        inputSchema: [
          { name: 'ticketId', type: 'String', location: 'Path', required: true, description: '本回复草稿对应的工单号' },
          { name: 'documentRef', type: 'String', location: 'Body', required: true, description: '批注消息里的 artifactId（回复文档引用），原样传入' },
          { name: 'revisionNote', type: 'String', location: 'Body', required: true, description: '把用户批注的修订要点浓缩成一句可执行的中文说明' },
        ],
      },
    },
  ]
}

/** 把 instructions.md 里的 {{..._TOOL}} 占位换成编译后的真实工具名。 */
export function renderInstructions(template, compiledNames) {
  const map = {
    '{{OPEN_FORM_TOOL}}': compiledNames.open_form,
    '{{CREATE_TOOL}}': compiledNames.create,
    '{{STATUS_TOOL}}': compiledNames.status,
    '{{DRAFT_TOOL}}': compiledNames.draft,
    '{{REVISE_TOOL}}': compiledNames.revise,
  }
  let out = String(template || '')
  for (const [key, value] of Object.entries(map)) out = out.split(key).join(String(value || ''))
  return out.trim()
}

function options(values) {
  return values.map((value) => ({ value, label: value }))
}

export const COMPLAINT_TYPES = ['商品质量问题', '物流配送问题', '服务态度问题', '价格与发票问题', '其他问题']
export const DEMANDS = ['退款', '换货/补发', '赔偿', '道歉与整改', '其他诉求']

/** 业务 Agent 的 pages / flows / uiBindings（声明式，不含任何 __movo_ui 透传）。 */
export function buildPages(html) {
  return [{
    id: PAGE_ID,
    title: '提交投诉信息',
    description: '填写投诉类型、订单号、联系人、联系电话、诉求与情况描述，并真实上传投诉凭证；提交后按 受理→核实→处理→回复草稿 处理并生成可编辑的处理回复。',
    html,
    ttlSeconds: 1800,
    display: 'inline',
    schema: {
      fields: [
        { name: 'complaintType', label: '投诉类型', type: 'select', required: true, options: options(COMPLAINT_TYPES) },
        { name: 'orderNo', label: '订单号', type: 'text', required: true },
        { name: 'contactName', label: '联系人', type: 'text', required: true },
        { name: 'contactPhone', label: '联系电话', type: 'text', required: true },
        { name: 'demand', label: '诉求', type: 'select', required: true, options: options(DEMANDS) },
        { name: 'description', label: '情况描述', type: 'textarea', required: true },
        {
          name: 'vouchers',
          label: '投诉凭证',
          type: 'file',
          required: true,
          options: { maxFiles: 3, maxSizeMb: 10, accept: ['image/*', 'application/pdf', '.pdf'] },
        },
      ],
    },
  }]
}

export function buildFlows() {
  return [{
    id: FLOW_ID,
    title: '投诉处理（受理→核实→处理→回复草稿）',
    steps: [{ type: 'open_form', pageId: PAGE_ID }, { type: 'job' }, { type: 'artifact' }],
  }]
}

/** uiBindings[].tool 必须是编译后的模型侧工具名（= payload.name）。 */
export function buildUiBindings(compiledNames) {
  return [
    {
      tool: compiledNames.open_form,
      when: '$.ok',
      ui: { type: 'open_form', title: '$.title', pageId: '$.formId', data: {} },
    },
    {
      tool: compiledNames.create,
      when: '$.ok',
      ui: { type: 'job', title: JOB_TITLE, jobId: '$.ticketId', pushToken: '$.callbackToken' },
    },
    {
      tool: compiledNames.draft,
      when: '$.ok',
      ui: { type: 'artifact', title: '$.title', data: { html: '$.draftHtml', summary: '$.summary' } },
    },
    {
      tool: compiledNames.revise,
      when: '$.ok',
      ui: { type: 'artifact', artifactId: '$.documentRef', title: '$.title', data: { html: '$.draftHtml', summary: '$.summary' } },
    },
  ]
}

export function buildComplaintAgentConfig({ compiledNames, html, instructionsTemplate }) {
  return {
    key: AGENT_KEY,
    name: AGENT_NAME,
    description: AGENT_DESC,
    instructions: renderInstructions(instructionsTemplate, compiledNames),
    themeId: '',
    icon: '',
    skillIds: [],
    defaultSkillId: '',
    knowledgeBaseIds: [],
    knowledgeQaEnabled: false,
    modelInstanceId: '',
    pluginIds: [],
    toolApproval: [],
    toolAllowlist: [compiledNames.open_form, compiledNames.create, compiledNames.status, compiledNames.draft, compiledNames.revise],
    subAgents: [],
    cards: [],
    entry: {},
    reasoningLevel: '',
    pages: buildPages(html),
    flows: buildFlows(),
    uiBindings: buildUiBindings(compiledNames),
  }
}

/** 极简 JSONPath-lite 求值（与 §2.2 同语义），仅用于离线自检，不参与运行时。 */
export function resolvePath(root, path) {
  if (typeof path !== 'string' || !path.startsWith('$.')) throw new Error('bad path: ' + path)
  let cur = root
  for (const seg of path.slice(2).split('.')) {
    if (cur === null || cur === undefined || typeof cur !== 'object' || !(seg in cur)) throw new Error('missing path: ' + path)
    cur = cur[seg]
  }
  return cur
}

export function renderUiTemplate(template, root) {
  if (Array.isArray(template)) return template.map((v) => renderUiTemplate(v, root))
  if (template && typeof template === 'object') {
    const out = {}
    for (const [k, v] of Object.entries(template)) out[k] = renderUiTemplate(v, root)
    return out
  }
  if (typeof template === 'string') {
    if (template.startsWith('$$.')) return template.slice(1)
    if (template.startsWith('$.')) return resolvePath(root, template)
  }
  return template
}

/** 模拟运行时：按 tool 名找 binding，when 为真才物化；返回 {directive} 或 {skipped}。 */
export function evaluateBindings(bindings, toolName, businessJson) {
  const binding = bindings.find((b) => b.tool === toolName)
  if (!binding) return { skipped: 'no_binding' }
  if (binding.when) {
    let whenValue
    try { whenValue = resolvePath(businessJson, binding.when) } catch { return { skipped: 'when_missing' } }
    if (!whenValue) return { skipped: 'when_false' }
  }
  return { directive: renderUiTemplate(binding.ui, businessJson) }
}

/** 深检 __movo_ui 键（业务响应必须永远不含它）。 */
export function containsMovoUi(value) {
  if (Array.isArray(value)) return value.some(containsMovoUi)
  if (value && typeof value === 'object') {
    for (const [k, v] of Object.entries(value)) {
      if (k === '__movo_ui') return true
      if (containsMovoUi(v)) return true
    }
  }
  return false
}
