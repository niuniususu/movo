// 标书编制助手 · Agent 配置（纯函数；setup.mjs 与 selftest.mjs 共用）。
// 不包含任何平台代码：只产出 admin-api /api/business-agents 的配置对象。
// 编排：open_form(bid-form, inline) → job(bid_propose) → custom.bidReview(bid-review, inline)
//       → artifact(bid_assemble 出投标书)。用户点「确认审校，生成标书」→ [组件操作] confirm → bid_assemble。
// 所有 UI 指令都来自 uiBindings；业务接口（mock-service.mjs）只返回业务 JSON，不含 __movo_ui。
import crypto from 'node:crypto'

export const AGENT_KEY = 'bid-desk'
export const AGENT_NAME = '标书编制助手'
export const AGENT_DESC = '说出投标需求 → 预填并提交投标需求表单 → 异步编制进度 → 投标审校看板（确认审校，生成标书 / 需要修改）→ 逐章生成投标书 artifact。支持对话改版与审校问答；所有数据为 mock 演示数据。'
export const PAGE_FORM_ID = 'bid-form'
export const PAGE_REVIEW_ID = 'bid-review'
export const FLOW_ID = 'bid'
export const FLOW_TITLE = '标书编制'
export const STEP_TITLES = {
  open_form: '确认投标需求',
  job: '编制与审校',
  custom: '投标审校',
  artifact: '投标书',
}
export const JOB_TITLE = '标书编制进度'
export const REVIEW_TITLE = '投标审校看板'
export const FORM_TITLE = '确认投标需求'

/** external tools 的展示名（也是编译后工具名的可读前缀与摘要输入）。 */
export const TOOL_NAMES = {
  open_form: 'bid_open_form',
  propose: 'bid_propose',
  review: 'bid_review',
  assemble: 'bid_assemble',
}

/** 标书类型 / 投标主体（select 选项，值 = 标签，和 mock / 表单 HTML 保持一致）。 */
export const BID_TYPES = ['技术标', '商务标', '技术+商务']
export const BIDDERS = ['浙江远行文旅有限公司', '上海远行会展有限公司']

/**
 * 页面组件 actions 元数据（T-0101 F1）：仅 component 页；name 与 [组件操作].action 一致。
 * confirm 没有字段（payload 里的 ticketId/version 由组件自动带上，不向用户收集），所以不写 fields。
 */
export const COMPONENT_ACTIONS = [
  { name: 'confirm', label: '确认审校，生成标书' },
  { name: 'revise', label: '需要修改', fields: { instruction: '修改要求' } },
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
  return String(process.env.MOVO_MOCK_PUBLIC_URL || 'http://host.docker.internal:17895').replace(/\/+$/, '')
}

/** 4 个 external HTTP 工具定义（展示名 → 编译名由工具 id 决定）。 */
export function toolDefinitions(publicBase = defaultMockPublicUrl()) {
  const base = String(publicBase).replace(/\/+$/, '')
  const flatFields = [
    { name: 'projectName', type: 'String', description: '项目名称，如「杭州西湖景区 2027 年度会务服务项目」' },
    { name: 'purchaser', type: 'String', description: '采购人' },
    { name: 'bidDeadline', type: 'String', description: '投标截止时间，YYYY-MM-DD' },
    { name: 'bidType', type: 'String', description: `标书类型：${BID_TYPES.join(' / ')}` },
    { name: 'budget', type: 'Number', description: '预算金额（元）' },
    { name: 'bidder', type: 'String', description: `投标主体：${BIDDERS.join(' / ')}` },
    { name: 'serviceScope', type: 'String', description: '服务范围与响应重点' },
    { name: 'notes', type: 'String', description: '补充说明' },
  ]
  return [
    {
      name: TOOL_NAMES.open_form,
      type: 'http',
      status: 'active',
      tags: ['bid', 'ui'],
      description: '打开「确认投标需求」内联表单（pageId=bid-form）：把用户的投标想法整理成表单预填。用户提到要投什么项目、采购人、截止时间、预算、标书类型或投标主体时调用；把用户需求原文放进 requirement（也可同时填已知字段），系统随后用 uiBindings 打开已预填的表单。调用后用一句话请用户核对/补充并提交表单，不要用文字逐项追问，也不要在用户提交前调用 bid_propose。',
      usageHint: '除 requirement 外都可省略；mock 会从 requirement 里用关键词/正则做简单抽取并补默认值（默认项目名称「2027 年度会务服务采购项目」、采购人「杭州市西湖风景名胜区管理委员会」、截止日期为今天+21 天、预算 1200000 元、标书类型「技术标」、投标主体「浙江远行文旅有限公司」）。',
      config: {
        url: `${base}/api/bid/open-form`,
        method: 'POST',
        timeoutSeconds: 20,
        authType: 'none',
        headers: { Accept: 'application/json' },
        inputSchema: [
          { name: 'requirement', type: 'String', location: 'Body', required: false, description: '可选：用户投标需求的自然语言要点（如「帮我投杭州西湖景区 2027 年度会务服务项目技术标，采购人：杭州市西湖风景名胜区管理委员会，预算 120 万，截止 2027 年 1 月 15 日」）' },
          ...flatFields.map((f) => ({ ...f, location: 'Body', required: false, description: '可选：' + f.description })),
        ],
      },
    },
    {
      name: TOOL_NAMES.propose,
      type: 'http',
      status: 'active',
      tags: ['bid', 'business'],
      description: '开始编制投标书（异步任务）：必须在用户提交「确认投标需求」表单（[交互页提交] 且 pageId=bid-form）之后调用。把提交消息里的 values 原样放进 form（或平铺传同名字段；也可以传需求要点 requirement）。返回 {ok, ticketId, callbackToken, jobTitle, version, form, ...}，系统据此注册进度卡。调用后立刻调用 bid_review(ticketId, waitSeconds:25) 等编制完成并取审校看板，不要跳过等待。用户要修改 / 点了「需要修改」时再次调用本工具：form 用最近一次 bid_propose 返回的 form 或最近一次表单值，feedback 传修改要求原文，previousTicketId 传当前审校看板的 ticketId。',
      usageHint: 'form 优先（object，字段 projectName/purchaser/bidDeadline/bidType/budget/bidder/serviceScope/notes）；也可以平铺同名字段；feedback 是用户修改要求原文（mock 识别「智慧会务/数字化/第 3 章/签到/AI 议程」深化第 3 章，识别「预算/金额」后的数字更新预算）；previousTicketId 仅用于版本递增与继承上一版已生效的修改。',
      config: {
        url: `${base}/api/bid/propose`,
        method: 'POST',
        timeoutSeconds: 25,
        authType: 'none',
        headers: { Accept: 'application/json' },
        inputSchema: [
          { name: 'form', type: 'Object', location: 'Body', required: false, description: '可选：表单值对象（来自 [交互页提交] values 或最近一次 bid_propose 返回的 form，包含 projectName、purchaser、bidDeadline、bidType、budget、bidder、serviceScope、notes）；推荐原样传入' },
          ...flatFields.map((f) => ({ ...f, location: 'Body', required: false, description: '可选：' + f.description + '（未放在 form 里时平铺传）' })),
          { name: 'requirement', type: 'String', location: 'Body', required: false, description: '可选：用户需求要点（没有表单值时用来抽取；有表单时以表单为准）' },
          { name: 'feedback', type: 'String', location: 'Body', required: false, description: '可选：用户修改要求原文，如「把第 3 章智慧会务写深一点」「预算改成 150 万」；首次生成不要传' },
          { name: 'previousTicketId', type: 'String', location: 'Body', required: false, description: '可选：当前（上一版）审校看板的 ticketId，用于版本递增与继承上一版已生效的修改；首次生成不要传' },
        ],
      },
    },
    {
      name: TOOL_NAMES.review,
      type: 'http',
      status: 'active',
      tags: ['bid', 'business'],
      description: '取当前 ticketId 的投标审校结果（只读）：编制完成后返回 {ok:true, ticketId, title:"投标审校看板", subtitle:"<项目名> · <标书类型>", version, summary:{totalScore,coveredScore,coverage,coveredCount,partialCount,gapCount,wordCount}, items:[8 个评分项], qualifications:[5 项资格条件], gaps:[待补充/风险], chapters:[8 章蓝图], feedbackEcho}，系统据此展示自定义审校组件（custom.bidReview / bid-review）。生成中返回 {ok:false, pending:true, message:"标书编制中，请稍候"}：带 waitSeconds 再调用。只有 ok:true 才会出审校看板。本工具不生成/不修改标书；要改需求先调用 bid_propose。',
      usageHint: 'ticketId 必填（来自最近一次 bid_propose）；waitSeconds 可选，建议 25（服务端最多等 25 秒）；feedback 只做回显（无 ticket feedback 时作为 feedbackEcho 返回），不触发重新编制。',
      config: {
        url: `${base}/api/bid/review`,
        method: 'POST',
        timeoutSeconds: 45,
        authType: 'none',
        headers: { Accept: 'application/json' },
        inputSchema: [
          { name: 'ticketId', type: 'String', location: 'Body', required: true, description: 'bid_propose 返回的 ticketId（形如 bid-20261226-AB12CD34）' },
          { name: 'waitSeconds', type: 'Number', location: 'Body', required: false, description: '可选：等待编制完成的最长秒数（0–25），建议 25' },
          { name: 'feedback', type: 'String', location: 'Body', required: false, description: '可选：仅用于回显（ticket 没有 feedback 时作为 feedbackEcho 返回），不触发重新编制' },
        ],
      },
    },
    {
      name: TOOL_NAMES.assemble,
      type: 'http',
      status: 'active',
      tags: ['bid', 'business'],
      description: '按已确认审校的 ticketId 生成「投标书（技术标）」静态 HTML（artifact）：只有在用户确认审校后才调用——收到 [组件操作] {"componentId":"bid-review","action":"confirm","data":{"ticketId":"…","version":N}}，或用户明确说“确认审校，生成标书”。传入当前审校看板对应 ticketId（action 可传 "confirm"，version 可忽略）。返回 {ok, title:"投标书（技术标）· <项目名>", summary, html, version}，系统据此展示投标书 artifact。不要自己编造投标书内容、报价或资质；未知 ticketId / 尚未编制完成会返回 HTTP 400 业务错误。',
      usageHint: 'ticketId 取当前审校看板对应、最近一次 bid_review 的 ticketId；action 可选，组件确认时传 "confirm"；version 可选并忽略。',
      config: {
        url: `${base}/api/bid/assemble`,
        method: 'POST',
        timeoutSeconds: 25,
        authType: 'none',
        headers: { Accept: 'application/json' },
        inputSchema: [
          { name: 'ticketId', type: 'String', location: 'Body', required: true, description: '当前审校看板对应的 ticketId（最近一次 bid_propose 返回）' },
          { name: 'action', type: 'String', location: 'Body', required: false, description: '可选：组件确认时传 "confirm"，其它值忽略' },
          { name: 'version', type: 'Number', location: 'Body', required: false, description: '可选：审校看板版本号，仅回显/忽略；以 ticket 的最新版本为准' },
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
    '{{REVIEW_TOOL}}': compiledNames.review,
    '{{ASSEMBLE_TOOL}}': compiledNames.assemble,
  }
  let out = String(template || '')
  for (const [key, value] of Object.entries(map)) out = out.split(key).join(String(value || ''))
  return out.trim()
}

function options(values) { return values.map((value) => ({ value, label: value })) }

/** pages：bid-form（kind=form，inline，无 file / 无 actions） + bid-review（kind=component，inline，带 actions）。 */
export function buildPages(formHtml, reviewHtml) {
  return [
    {
      id: PAGE_FORM_ID,
      kind: 'form',
      title: FORM_TITLE,
      description: '预填并核对项目名称、采购人、投标截止时间、标书类型、预算金额、投标主体、服务范围与补充说明；提交后开始编制与审校。',
      html: formHtml,
      ttlSeconds: 1800,
      display: 'inline',
      schema: {
        fields: [
          { name: 'projectName', label: '项目名称', type: 'text', required: true, placeholder: '例如：杭州西湖景区 2027 年度会务服务项目' },
          { name: 'purchaser', label: '采购人', type: 'text', required: false, placeholder: '例如：杭州市西湖风景名胜区管理委员会' },
          { name: 'bidDeadline', label: '投标截止时间', type: 'date', required: true },
          { name: 'bidType', label: '标书类型', type: 'select', required: true, options: options(BID_TYPES) },
          { name: 'budget', label: '预算金额（元）', type: 'number', required: false, placeholder: '例如：1200000' },
          { name: 'bidder', label: '投标主体', type: 'select', required: true, options: options(BIDDERS) },
          { name: 'serviceScope', label: '服务范围与响应重点', type: 'textarea', required: false, placeholder: '例如：会务活动策划、嘉宾接待、物料制作、现场执行与应急保障…' },
          { name: 'notes', label: '补充说明', type: 'textarea', required: false, placeholder: '例如：需要驻场保障；重点关注智慧会务与应急方案…' },
        ],
      },
    },
    {
      id: PAGE_REVIEW_ID,
      kind: 'component',
      title: REVIEW_TITLE,
      description: '自定义 HTML 组件：展示投标审校结果（评分项覆盖矩阵 / 资格条件清单 / 待补充与风险 / 章节蓝图 / 摘要），提供「确认审校，生成标书」（emit("confirm",{ticketId,version})）与「需要修改」（emit("revise",{instruction})）。',
      html: reviewHtml,
      display: 'inline',
      actions: COMPONENT_ACTIONS.map((item) => (item.fields ? { ...item, fields: { ...item.fields } } : { ...item })),
    },
  ]
}

/** flow：open_form(bid-form) → job → custom(bid-review，必须带 componentId) → artifact，每步带 title。 */
export function buildFlows() {
  return [{
    id: FLOW_ID,
    title: FLOW_TITLE,
    steps: [
      { type: 'open_form', pageId: PAGE_FORM_ID, title: STEP_TITLES.open_form },
      { type: 'job', title: STEP_TITLES.job },
      { type: 'custom', componentId: PAGE_REVIEW_ID, title: STEP_TITLES.custom },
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
      tool: compiledNames.review,
      when: '$.ok',
      ui: {
        type: 'custom.bidReview',
        componentId: PAGE_REVIEW_ID,
        title: '$.title',
        data: {
          ticketId: '$.ticketId',
          title: '$.title',
          subtitle: '$.subtitle',
          version: '$.version',
          summary: '$.summary',
          items: '$.items',
          qualifications: '$.qualifications',
          gaps: '$.gaps',
          chapters: '$.chapters',
          feedbackEcho: '$.feedbackEcho',
        },
      },
    },
    {
      tool: compiledNames.assemble,
      when: '$.ok',
      // artifact 的 html/summary 必须放在 data 里（movo_ui.protocol.normalize_directive 校验 data.html）。
      ui: { type: 'artifact', title: '$.title', data: { html: '$.html', summary: '$.summary' } },
    },
  ]
}

export function buildBidAgentConfig({ compiledNames, formHtml, reviewHtml, instructionsTemplate, skillIds = [] }) {
  const names = [compiledNames.open_form, compiledNames.propose, compiledNames.review, compiledNames.assemble]
  return {
    key: AGENT_KEY,
    name: AGENT_NAME,
    description: AGENT_DESC,
    instructions: renderInstructions(instructionsTemplate, compiledNames),
    themeId: '',
    icon: '',
    skillIds: [...skillIds],
    defaultSkillId: '',
    knowledgeBaseIds: [],
    knowledgeQaEnabled: false,
    modelInstanceId: '',
    pluginIds: [],
    toolApproval: [],
    toolAllowlist: names,
    subAgents: [],
    cards: [],
    entry: {},
    reasoningLevel: '',
    pages: buildPages(formHtml, reviewHtml),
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
