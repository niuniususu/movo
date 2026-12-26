// 海报业务 · Agent 配置（纯函数；setup.mjs 与 selftest.mjs 共用）。
// 不包含任何平台代码：只产出 admin-api /api/business-agents 的配置对象。
// T-0099 编排：open_form(poster-form, drawer) → job(poster_generate) → custom.posterResult(poster-result 自定义组件, inline)
// 所有 UI 指令都来自 uiBindings；业务接口（mock-service.mjs）只返回业务 JSON，不含 __movo_ui。
import crypto from 'node:crypto'

export const AGENT_KEY = 'poster-agent'
export const AGENT_NAME = '海报设计师'
export const AGENT_DESC = '上传方案文档 → 平台解析 → 确认海报信息（抽屉）→ 异步生成进度 → 自定义结果组件（下载 / 再来一张 / 我要修改）→ 对话内修改与问答。'
export const PAGE_FORM_ID = 'poster-form'
export const PAGE_RESULT_ID = 'poster-result'
export const FLOW_ID = 'poster'
export const FLOW_TITLE = 'AI 海报生成'
export const STEP_TITLES = { open_form: '确认海报信息', job: '生成海报', custom: '生成结果' }
export const JOB_TITLE = '海报生成进度'
export const RESULT_TITLE = '海报生成结果'

/** external tools 的展示名（也是编译后工具名的可读前缀与摘要输入）。 */
export const TOOL_NAMES = {
  prepare: 'poster_prepare',
  generate: 'poster_generate',
  edit: 'poster_edit',
}

/**
 * 复刻 chat-api dsh_runtime/profile/tools.py::_name("http", tool_id, name)：
 *   safe = name 非 [a-zA-Z0-9_] 字符替 "_"，去首尾 "_"，转小写，最多 80 字符
 *   digest = sha256("http:{tool_id}:{name}").hex[:10]
 * 这个编译名才是模型看到的工具名、toolAllowlist 的条目、uiBindings[].tool 的匹配值。
 */
export function compiledToolName(toolId, label) {
  const safe = String(label || '').replace(/[^a-zA-Z0-9_]+/g, '_').replace(/^_+|_+$/g, '').toLowerCase() || 'tool'
  const digest = crypto.createHash('sha256').update(`http:${toolId}:${label}`).digest('hex').slice(0, 10)
  return `askai_http_${safe.slice(0, 80)}_${digest}`
}

export function defaultMockPublicUrl() {
  return String(process.env.MOVO_MOCK_PUBLIC_URL || 'http://host.docker.internal:17893').replace(/\/+$/, '')
}

export const TEMPLATES = [
  { id: 'tpl-aurora', label: '星云极光', mood: '科技 · 发布会' },
  { id: 'tpl-editorial', label: '白纸编辑', mood: '极简 · 品牌' },
  { id: 'tpl-festival', label: '暖阳市集', mood: '活泼 · 市集' },
]
export const TEMPLATE_IDS = TEMPLATES.map((t) => t.id)

/** 3 个 external HTTP 工具定义（展示名 → 编译名由工具 id 决定）。 */
export function toolDefinitions(publicBase = defaultMockPublicUrl()) {
  const base = String(publicBase).replace(/\/+$/, '')
  return [
    {
      name: TOOL_NAMES.prepare,
      type: 'http',
      status: 'active',
      tags: ['poster', 'ui'],
      description: '整理海报信息并打开「确认海报信息」抽屉（交互页 poster-form，display=drawer）。当用户在对话输入框上传了方案文档（平台已解析，回合提示里有解析摘要/摘录）并表达要做海报后调用：把从解析摘要里读到的活动信息填进参数（未知的留空），可同时传 brief（要点摘要，≤4000 字，不要整篇粘贴）。返回 {ok, title, formData:{parsed, templates}, parsed, templates, missing, ...}，系统据此打开右侧抽屉。调用后用一句话请用户在抽屉里核对字段并选择模板；不要再用文字逐项追问，也不要在用户提交前调用 poster_generate。',
      usageHint: '字段都可以省略；mock 会从 brief 里做简单抽取并补默认值。highlights 是字符串数组。',
      config: {
        url: `${base}/api/poster/prepare`,
        method: 'POST',
        timeoutSeconds: 20,
        authType: 'none',
        headers: { Accept: 'application/json' },
        inputSchema: [
          { name: 'brief', type: 'String', location: 'Body', required: false, description: '可选：方案要点/摘要（≤4000 字），来自平台解析结果，不要整篇粘贴' },
          { name: 'fileName', type: 'String', location: 'Body', required: false, description: '可选：方案文档文件名（如 发布会方案.docx），用于抽屉提示' },
          { name: 'eventName', type: 'String', location: 'Body', required: false, description: '可选：活动名称' },
          { name: 'date', type: 'String', location: 'Body', required: false, description: '可选：活动时间' },
          { name: 'venue', type: 'String', location: 'Body', required: false, description: '可选：活动地点' },
          { name: 'size', type: 'String', location: 'Body', required: false, description: '可选：海报尺寸，如 1080×1440 px（3:4 竖版）' },
          { name: 'tone', type: 'String', location: 'Body', required: false, description: '可选：风格基调，如 科技蓝 × 暖橙点缀' },
          { name: 'highlights', type: 'Array', location: 'Body', required: false, description: '可选：亮点字符串数组（最多 4 条）' },
          { name: 'templateId', type: 'String', location: 'Body', required: false, description: '可选：模板 id（tpl-aurora / tpl-editorial / tpl-festival），不传则用推荐模板' },
          { name: 'notes', type: 'String', location: 'Body', required: false, description: '可选：补充说明' },
        ],
      },
    },
    {
      name: TOOL_NAMES.generate,
      type: 'http',
      status: 'active',
      tags: ['poster', 'business'],
      description: '开始生成海报（异步）：必须在用户提交「确认海报信息」表单（[交互页提交] 且 pageId=poster-form）之后调用，参数取自提交消息的 values。返回 {ok, ticketId, callbackToken, jobTitle, ...}，系统据此注册进度卡；业务服务随后把进度推送到进度卡。调用后立刻调用 poster_edit(ticketId, waitSeconds:25) 等待完成并取结果组件。「再来一张」时用同一套字段再调一次，并把 variant 设为上一张 +1。',
      usageHint: 'eventName 与 templateId 必填；highlights 是字符串数组；variant 默认 1。',
      config: {
        url: `${base}/api/poster/generate`,
        method: 'POST',
        timeoutSeconds: 25,
        authType: 'none',
        headers: { Accept: 'application/json' },
        inputSchema: [
          { name: 'eventName', type: 'String', location: 'Body', required: true, description: '活动名称（来自确认表单）' },
          { name: 'templateId', type: 'String', location: 'Body', required: true, description: '模板 id：tpl-aurora（星云极光）/ tpl-editorial（白纸编辑）/ tpl-festival（暖阳市集）' },
          { name: 'date', type: 'String', location: 'Body', required: false, description: '活动时间' },
          { name: 'venue', type: 'String', location: 'Body', required: false, description: '活动地点' },
          { name: 'size', type: 'String', location: 'Body', required: false, description: '海报尺寸' },
          { name: 'tone', type: 'String', location: 'Body', required: false, description: '风格基调' },
          { name: 'highlights', type: 'Array', location: 'Body', required: false, description: '亮点字符串数组（最多 4 条）' },
          { name: 'notes', type: 'String', location: 'Body', required: false, description: '补充说明' },
          { name: 'variant', type: 'Number', location: 'Body', required: false, description: '可选：第几张（「再来一张」时传上一张 variant + 1；默认 1）' },
          { name: 'posterId', type: 'String', location: 'Body', required: false, description: '可选：poster_prepare 返回的 posterId' },
        ],
      },
    },
    {
      name: TOOL_NAMES.edit,
      type: 'http',
      status: 'active',
      tags: ['poster', 'business'],
      description: '取生成结果 / 按修改要求出修改版：传入 ticketId（与可选 waitSeconds，默认 25：等待生成完成后返回），不带 instruction 时返回当前最新一版海报结果 {ok, title, summary, imageUrl(data URL), version, variant, templateId, templateName, downloadName, fields, ...}，系统据此展示自定义结果组件（下载 / 再来一张 / 我要修改）。带 instruction（用户修改文案/换模板的要求原文，或来自 [组件操作] modify 的 data.instruction）或 templateId 等字段覆盖时，生成下一版（version+1）并返回同样结构。生成完成（进度卡 100%）后才调用它。',
      usageHint: 'ticketId 必填；第一次取结果不要传 instruction；「我要修改」时传 instruction；也可直接传 templateId 换模板。',
      config: {
        url: `${base}/api/poster/edit`,
        method: 'POST',
        timeoutSeconds: 45,
        authType: 'none',
        headers: { Accept: 'application/json' },
        inputSchema: [
          { name: 'ticketId', type: 'String', location: 'Body', required: true, description: 'poster_generate 返回的 ticketId（形如 pst-20261226-AB12CD34）' },
          { name: 'instruction', type: 'String', location: 'Body', required: false, description: '可选：用户修改要求原文（不传=取当前结果；传了=生成修改版）' },
          { name: 'templateId', type: 'String', location: 'Body', required: false, description: '可选：换模板（tpl-aurora / tpl-editorial / tpl-festival）' },
          { name: 'eventName', type: 'String', location: 'Body', required: false, description: '可选：覆盖活动名称' },
          { name: 'date', type: 'String', location: 'Body', required: false, description: '可选：覆盖活动时间' },
          { name: 'venue', type: 'String', location: 'Body', required: false, description: '可选：覆盖活动地点' },
          { name: 'size', type: 'String', location: 'Body', required: false, description: '可选：覆盖尺寸' },
          { name: 'tone', type: 'String', location: 'Body', required: false, description: '可选：覆盖基调' },
          { name: 'highlights', type: 'Array', location: 'Body', required: false, description: '可选：覆盖亮点数组' },
          { name: 'waitSeconds', type: 'Number', location: 'Body', required: false, description: '可选：等待生成完成的最长秒数（0–25，默认 25）' },
        ],
      },
    },
  ]
}

/** 把 instructions.md 里的 {{..._TOOL}} 占位换成编译后的真实工具名。 */
export function renderInstructions(template, compiledNames) {
  const map = {
    '{{PREPARE_TOOL}}': compiledNames.prepare,
    '{{GENERATE_TOOL}}': compiledNames.generate,
    '{{EDIT_TOOL}}': compiledNames.edit,
  }
  let out = String(template || '')
  for (const [key, value] of Object.entries(map)) out = out.split(key).join(String(value || ''))
  return out.trim()
}

function options(values) { return values.map((value) => ({ value, label: value })) }

/** pages：poster-form（kind=form，drawer，无 file 字段） + poster-result（kind=component，inline）。 */
export function buildPages(formHtml, resultHtml) {
  return [
    {
      id: PAGE_FORM_ID,
      kind: 'form',
      title: '确认海报信息',
      description: '核对从方案文档解析出的活动名称、时间、地点、尺寸、基调与亮点，选择海报模板；提交后开始生成。',
      html: formHtml,
      ttlSeconds: 1800,
      display: 'drawer',
      schema: {
        fields: [
          { name: 'eventName', label: '活动名称', type: 'text', required: true },
          { name: 'date', label: '活动时间', type: 'text', required: false },
          { name: 'venue', label: '活动地点', type: 'text', required: false },
          { name: 'size', label: '海报尺寸', type: 'text', required: false },
          { name: 'tone', label: '风格基调', type: 'text', required: false },
          { name: 'templateId', label: '模板', type: 'select', required: true, options: options(TEMPLATE_IDS) },
        ],
      },
    },
    {
      id: PAGE_RESULT_ID,
      kind: 'component',
      title: RESULT_TITLE,
      description: '自定义 HTML 组件：展示生成的海报图，提供 下载 / 再来一张（MovoComponent.emit("regenerate")）/ 我要修改（emit("modify",{instruction})）。',
      html: resultHtml,
      display: 'inline',
      // T-0101: component action metadata -> the host renders `[组件操作]` as a
      // friendly card (page title + Chinese action/field labels, not raw JSON).
      actions: [
        { name: 'regenerate', label: '再来一张', fields: { ticketId: '工单号', templateId: '模板', variant: '变体', version: '版本' } },
        { name: 'modify', label: '我要修改', fields: { ticketId: '工单号', instruction: '修改要求', templateId: '模板', version: '版本' } },
      ],
    },
  ]
}

/** flow：open_form(poster-form) → job → custom(poster-result)，每步带 title（前端步骤徽标 / run API 可见）。 */
export function buildFlows() {
  return [{
    id: FLOW_ID,
    title: FLOW_TITLE,
    steps: [
      { type: 'open_form', pageId: PAGE_FORM_ID, title: STEP_TITLES.open_form },
      { type: 'job', title: STEP_TITLES.job },
      { type: 'custom', componentId: PAGE_RESULT_ID, title: STEP_TITLES.custom },
    ],
  }]
}

/** uiBindings：3 个工具各一条；全部 when="$.ok"；tool 为编译名。 */
export function buildUiBindings(compiledNames) {
  return [
    {
      tool: compiledNames.prepare,
      when: '$.ok',
      ui: { type: 'open_form', pageId: PAGE_FORM_ID, title: '$.title', data: '$.formData' },
    },
    {
      tool: compiledNames.generate,
      when: '$.ok',
      ui: { type: 'job', jobId: '$.ticketId', pushToken: '$.callbackToken', title: '$.jobTitle' },
    },
    {
      tool: compiledNames.edit,
      when: '$.ok',
      ui: {
        type: 'custom.posterResult',
        componentId: PAGE_RESULT_ID,
        title: '$.title',
        data: {
          imageUrl: '$.imageUrl',
          ticketId: '$.ticketId',
          version: '$.version',
          variant: '$.variant',
          templateId: '$.templateId',
          templateName: '$.templateName',
          fileName: '$.downloadName',
          summary: '$.summary',
          instruction: '$.instruction',
          mode: '$.mode',
          eventName: '$.fields.eventName',
          highlights: '$.fields.highlights',
        },
      },
    },
  ]
}

export function buildPosterAgentConfig({ compiledNames, formHtml, resultHtml, instructionsTemplate }) {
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
    toolAllowlist: [compiledNames.prepare, compiledNames.generate, compiledNames.edit],
    subAgents: [],
    cards: [],
    entry: {},
    reasoningLevel: '',
    pages: buildPages(formHtml, resultHtml),
    flows: buildFlows(),
    uiBindings: buildUiBindings(compiledNames),
  }
}

/** 极简 JSONPath-lite 求值（与运行时同语义），仅用于离线自检。 */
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
  // 与运行时同语义：when 通过后物化失败（路径取不到/类型不符）→ 不产出 UI，不抛错。
  try {
    return { directive: renderUiTemplate(binding.ui, businessJson) }
  } catch (err) {
    return { skipped: 'render_failed', error: String((err && err.message) || err) }
  }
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
