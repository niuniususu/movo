// 团队出行方案比选 · Agent 配置（纯函数；setup.mjs 与 selftest.mjs 共用）。
// 不包含任何平台代码：只产出 admin-api /api/business-agents 的配置对象。
// 编排：open_form(trip-form, inline) → job(trip_propose) → custom.tripOptions(trip-options, inline)
//       → artifact(trip_confirm 出团确认书)。用户点「选择此方案」→ [组件操作] choose → trip_confirm。
// 所有 UI 指令都来自 uiBindings；业务接口（mock-service.mjs）只返回业务 JSON，不含 __movo_ui。
import crypto from 'node:crypto'

export const AGENT_KEY = 'group-trip-desk'
export const AGENT_NAME = '团队出行方案比选'
export const AGENT_DESC = '说出出行想法 → 预填并提交出行需求表单 → 异步生成进度 → 三套方案比选组件（选择此方案 / 再改一改）→ 生成出团确认书。支持对话改需求与方案问答。'
export const PAGE_FORM_ID = 'trip-form'
export const PAGE_OPTIONS_ID = 'trip-options'
export const FLOW_ID = 'trip'
export const FLOW_TITLE = '团队出行方案比选'
export const STEP_TITLES = {
  open_form: '确认出行需求',
  job: '生成备选方案',
  custom: '比选方案',
  artifact: '出团确认书',
}
export const JOB_TITLE = '方案生成进度'
export const OPTIONS_TITLE = '出行方案比选'
export const CONFIRM_TITLE = '出团确认书'

/** external tools 的展示名（也是编译后工具名的可读前缀与摘要输入）。 */
export const TOOL_NAMES = {
  open_form: 'trip_open_form',
  propose: 'trip_propose',
  options: 'trip_options',
  confirm: 'trip_confirm',
}

/** 兴趣偏好（checkbox 多选，值 = 标签，和 mock / 表单 HTML 保持一致）。 */
export const INTERESTS = ['自然风光', '温泉康养', '人文古迹', '美食体验', '亲子']

/** 页面组件 actions 元数据（T-0101 F1）：仅 component 页；name 与 [组件操作].action 一致。 */
export const COMPONENT_ACTIONS = [
  { name: 'choose', label: '选择此方案', fields: { optionId: '方案' } },
  { name: 'revise', label: '再改一改', fields: { instruction: '修改要求' } },
]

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

/** mock 业务服务地址（runtime host 容器内经 host.docker.internal 访问宿主机端口）。 */
export function defaultMockPublicUrl() {
  return String(process.env.MOVO_MOCK_PUBLIC_URL || 'http://host.docker.internal:17894').replace(/\/+$/, '')
}

const INTEREST_HINT = `interests 是字符串数组，取值：${INTERESTS.join(' / ')}。`

/** 4 个 external HTTP 工具定义（展示名 → 编译名由工具 id 决定）。 */
export function toolDefinitions(publicBase = defaultMockPublicUrl()) {
  const base = String(publicBase).replace(/\/+$/, '')
  return [
    {
      name: TOOL_NAMES.open_form,
      type: 'http',
      status: 'active',
      tags: ['trip', 'ui'],
      description: '打开「确认出行需求」内联表单（pageId=trip-form）：把用户的出行想法整理成表单预填。用户提到想去哪里、玩几天、几个人、人均预算或兴趣时调用；把用户需求原文放进 requirement（也可同时填已知字段），系统随后用 uiBindings 打开已预填的表单。调用后用一句话请用户核对/补充并提交表单，不要用文字逐项追问，也不要在用户提交前调用 trip_propose。',
      usageHint: `除 requirement 外都可省略；mock 会从 requirement 里做简单抽取并补默认值。${INTEREST_HINT}`,
      config: {
        url: `${base}/api/trip/open-form`,
        method: 'POST',
        timeoutSeconds: 20,
        authType: 'none',
        headers: { Accept: 'application/json' },
        inputSchema: [
          { name: 'requirement', type: 'String', location: 'Body', required: false, description: '可选：用户出行需求的自然语言要点（如「从上海出发去杭州玩 3 天，6 个人，人均预算 2500，想泡温泉」）' },
          { name: 'departureCity', type: 'String', location: 'Body', required: false, description: '可选：出发城市' },
          { name: 'destination', type: 'String', location: 'Body', required: false, description: '可选：目的地' },
          { name: 'startDate', type: 'String', location: 'Body', required: false, description: '可选：出发日期，YYYY-MM-DD' },
          { name: 'days', type: 'Number', location: 'Body', required: false, description: '可选：天数' },
          { name: 'people', type: 'Number', location: 'Body', required: false, description: '可选：出行人数' },
          { name: 'budget', type: 'Number', location: 'Body', required: false, description: '可选：人均预算（元）' },
          { name: 'interests', type: 'Array', location: 'Body', required: false, description: `可选：兴趣偏好字符串数组。${INTEREST_HINT}` },
          { name: 'notes', type: 'String', location: 'Body', required: false, description: '可选：特殊要求' },
        ],
      },
    },
    {
      name: TOOL_NAMES.propose,
      type: 'http',
      status: 'active',
      tags: ['trip', 'business'],
      description: '开始生成团队出行备选方案（异步任务）：必须在用户提交「确认出行需求」表单（[交互页提交] 且 pageId=trip-form）之后调用。把提交消息里的 values 原样放进 form（或平铺传同名字段；也可以传需求要点 requirement）。返回 {ok, ticketId, callbackToken, jobTitle, ...}，系统据此注册进度卡。调用后立刻调用 trip_options(ticketId, waitSeconds:25) 等生成完成并取比选卡，不要跳过等待。用户要改需求/点了「再改一改」时再次调用本工具：form 用最近一次表单值，feedback 传修改要求原文，previousTicketId 传当前比选卡的 ticketId。',
      usageHint: `form 优先（object，字段 departureCity/destination/startDate/days/people/budget/interests/notes）；${INTEREST_HINT}；feedback 是用户修改要求原文；previousTicketId 仅用于版本递增。`,
      config: {
        url: `${base}/api/trip/propose`,
        method: 'POST',
        timeoutSeconds: 25,
        authType: 'none',
        headers: { Accept: 'application/json' },
        inputSchema: [
          { name: 'form', type: 'Object', location: 'Body', required: false, description: '可选：表单值对象（来自 [交互页提交] values，包含 departureCity、destination、startDate、days、people、budget、interests、notes）；推荐原样传入' },
          { name: 'departureCity', type: 'String', location: 'Body', required: false, description: '出发城市（未放在 form 里时平铺传）' },
          { name: 'destination', type: 'String', location: 'Body', required: false, description: '目的地' },
          { name: 'startDate', type: 'String', location: 'Body', required: false, description: '出发日期，YYYY-MM-DD' },
          { name: 'days', type: 'Number', location: 'Body', required: false, description: '天数' },
          { name: 'people', type: 'Number', location: 'Body', required: false, description: '出行人数' },
          { name: 'budget', type: 'Number', location: 'Body', required: false, description: '人均预算（元）' },
          { name: 'interests', type: 'Array', location: 'Body', required: false, description: `兴趣偏好字符串数组。${INTEREST_HINT}` },
          { name: 'notes', type: 'String', location: 'Body', required: false, description: '特殊要求' },
          { name: 'requirement', type: 'String', location: 'Body', required: false, description: '可选：用户需求要点（没有表单值时用来抽取；有表单时以表单为准）' },
          { name: 'feedback', type: 'String', location: 'Body', required: false, description: '可选：用户修改要求原文，如「第三天改成温泉」「人均预算降到 1200」；首次生成不要传' },
          { name: 'previousTicketId', type: 'String', location: 'Body', required: false, description: '可选：当前（上一版）比选卡的 ticketId，用于方案版本递增；首次生成不要传' },
        ],
      },
    },
    {
      name: TOOL_NAMES.options,
      type: 'http',
      status: 'active',
      tags: ['trip', 'business'],
      description: '取当前 ticketId 的方案比选结果（3 套，只读）：生成完成后返回 {ok:true, ticketId, title, subtitle, options:[{id:"A"|"B"|"C", name, pricePerPerson, days, highlights, itinerary:[{day,title,summary}], included, excluded, tagline}], version, feedback}，系统据此展示自定义比选组件（custom.tripOptions / trip-options）。生成中返回 {ok:false, pending:true, message:"方案生成中，请稍候"}：带 waitSeconds 再调用。只有 ok:true 才会出比选卡。本工具不生成/不修改方案；要改需求先调用 trip_propose。',
      usageHint: 'ticketId 必填（来自最近一次 trip_propose）；waitSeconds 可选，建议 25（服务端最多等 25 秒）；feedback 只做回显，不触发重新生成。',
      config: {
        url: `${base}/api/trip/options`,
        method: 'POST',
        timeoutSeconds: 45,
        authType: 'none',
        headers: { Accept: 'application/json' },
        inputSchema: [
          { name: 'ticketId', type: 'String', location: 'Body', required: true, description: 'trip_propose 返回的 ticketId（形如 trip-20261226-AB12CD34）' },
          { name: 'waitSeconds', type: 'Number', location: 'Body', required: false, description: '可选：等待生成完成的最长秒数（0–25），建议 25' },
          { name: 'feedback', type: 'String', location: 'Body', required: false, description: '可选：仅用于回显，不触发重新生成；要改方案请调用 trip_propose（feedback）' },
        ],
      },
    },
    {
      name: TOOL_NAMES.confirm,
      type: 'http',
      status: 'active',
      tags: ['trip', 'business'],
      description: '按已选方案生成「出团确认书」静态 HTML（artifact）：只有在用户选定方案后才调用——收到 [组件操作] {"componentId":"trip-options","action":"choose","data":{"optionId":"B"}}，或用户明确说选某套方案。传入当前比选卡对应 ticketId 与 optionId（A/B/C）。返回 {ok, title:"出团确认书 · <方案名>", summary, html}，系统据此展示出团确认书。不要自己编造价格或确认书；未知 ticketId / optionId 会返回 HTTP 400 业务错误。',
      usageHint: 'ticketId 取最近一次 trip_propose 的返回值（= 当前比选卡）；optionId 取 A/B/C 或 choose 动作的 data.optionId。',
      config: {
        url: `${base}/api/trip/confirm`,
        method: 'POST',
        timeoutSeconds: 25,
        authType: 'none',
        headers: { Accept: 'application/json' },
        inputSchema: [
          { name: 'ticketId', type: 'String', location: 'Body', required: true, description: '当前比选卡对应的 ticketId（最近一次 trip_propose 返回）' },
          { name: 'optionId', type: 'String', location: 'Body', required: true, description: '方案 id：A / B / C（来自 trip_options 或 choose 动作的 data.optionId）' },
        ],
      },
    },
  ]
}

/** 把 instructions.md 里的 {{..._TOOL}} 占位换成编译后的真实工具名。 */
export function renderInstructions(template, compiledNames) {
  const map = {
    '{{OPEN_FORM_TOOL}}': compiledNames.open_form,
    '{{PROPOSE_TOOL}}': compiledNames.propose,
    '{{OPTIONS_TOOL}}': compiledNames.options,
    '{{CONFIRM_TOOL}}': compiledNames.confirm,
  }
  let out = String(template || '')
  for (const [key, value] of Object.entries(map)) out = out.split(key).join(String(value || ''))
  return out.trim()
}

function options(values) { return values.map((value) => ({ value, label: value })) }

/** pages：trip-form（kind=form，inline，无 file 字段） + trip-options（kind=component，inline，带 actions）。 */
export function buildPages(formHtml, optionsHtml) {
  return [
    {
      id: PAGE_FORM_ID,
      kind: 'form',
      title: '确认出行需求',
      description: '预填并核对出发城市、目的地、出发日期、天数、人数、人均预算与兴趣偏好；提交后开始生成三套出行方案。',
      html: formHtml,
      ttlSeconds: 1800,
      display: 'inline',
      schema: {
        fields: [
          { name: 'departureCity', label: '出发城市', type: 'text', required: true, placeholder: '例如：上海' },
          { name: 'destination', label: '目的地', type: 'text', required: false, placeholder: '例如：杭州' },
          { name: 'startDate', label: '出发日期', type: 'date', required: true },
          { name: 'days', label: '天数', type: 'number', required: true, placeholder: '例如：3' },
          { name: 'people', label: '人数', type: 'number', required: true, placeholder: '例如：6' },
          { name: 'budget', label: '人均预算（元）', type: 'number', required: false, placeholder: '例如：2000' },
          { name: 'interests', label: '兴趣偏好', type: 'checkbox', required: false, options: options(INTERESTS) },
          { name: 'notes', label: '特殊要求', type: 'textarea', required: false, placeholder: '例如：老人同行，行程别太赶；想住得离景区近一点…' },
        ],
      },
    },
    {
      id: PAGE_OPTIONS_ID,
      kind: 'component',
      title: OPTIONS_TITLE,
      description: '自定义 HTML 组件：并排展示三套出行方案（名称 / 人均价格 / 天数 / 亮点 / 逐日行程 / 含项 / 不含项），提供「选择此方案」（emit("choose",{optionId})）与「再改一改」（emit("revise",{instruction})）。',
      html: optionsHtml,
      display: 'inline',
      actions: COMPONENT_ACTIONS.map((item) => ({ ...item, fields: { ...item.fields } })),
    },
  ]
}

/** flow：open_form(trip-form) → job → custom(trip-options) → artifact，每步带 title。 */
export function buildFlows() {
  return [{
    id: FLOW_ID,
    title: FLOW_TITLE,
    steps: [
      { type: 'open_form', pageId: PAGE_FORM_ID, title: STEP_TITLES.open_form },
      { type: 'job', title: STEP_TITLES.job },
      { type: 'custom', componentId: PAGE_OPTIONS_ID, title: STEP_TITLES.custom },
      { type: 'artifact', title: STEP_TITLES.artifact },
    ],
  }]
}

/** uiBindings：4 个工具各一条；全部 when="$.ok"；tool 为编译名。 */
export function buildUiBindings(compiledNames) {
  return [
    {
      tool: compiledNames.open_form,
      when: '$.ok',
      ui: { type: 'open_form', pageId: PAGE_FORM_ID, title: '$.title', data: '$.formData' },
    },
    {
      tool: compiledNames.propose,
      when: '$.ok',
      ui: { type: 'job', jobId: '$.ticketId', pushToken: '$.callbackToken', title: '$.jobTitle' },
    },
    {
      tool: compiledNames.options,
      when: '$.ok',
      ui: {
        type: 'custom.tripOptions',
        componentId: PAGE_OPTIONS_ID,
        title: '$.title',
        data: {
          ticketId: '$.ticketId',
          title: '$.title',
          subtitle: '$.subtitle',
          options: '$.options',
          version: '$.version',
          feedback: '$.feedback',
        },
      },
    },
    {
      tool: compiledNames.confirm,
      when: '$.ok',
      // artifact 的 html/summary 必须放在 data 里（movo_ui.protocol.normalize_directive 校验 data.html）。
      ui: { type: 'artifact', title: '$.title', data: { html: '$.html', summary: '$.summary' } },
    },
  ]
}

export function buildTripAgentConfig({ compiledNames, formHtml, optionsHtml, instructionsTemplate }) {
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
    toolAllowlist: [compiledNames.open_form, compiledNames.propose, compiledNames.options, compiledNames.confirm],
    subAgents: [],
    cards: [],
    entry: {},
    reasoningLevel: '',
    pages: buildPages(formHtml, optionsHtml),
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
