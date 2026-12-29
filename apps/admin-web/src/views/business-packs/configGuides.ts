/**
 * Human-readable metadata used by configuration previews in the business-pack
 * studio. Runtime tool definitions remain the source of truth for what an agent
 * can call; guides only explain the name in the editor and never grant access.
 */
import type { ToolCatalogItem } from '@/api/tools';

export type Locale = 'zh-CN' | 'en-US';
export type LocalizedPair = readonly [zh: string, en: string];
export type ToolRisk = 'read' | 'write' | 'dangerous' | 'unknown';
export type ToolApproval = 'none' | 'required' | 'unknown';
export type LocalizedText = { 'zh-CN': string; 'en-US': string };

export interface ToolGuide {
  name: LocalizedText;
  purpose: LocalizedText;
  when: LocalizedText;
  category: LocalizedText;
  risk: ToolRisk;
  approval: ToolApproval;
  capabilityRef: string;
}

export interface BlockGuide {
  type: string;
  name: string;
  summary: string;
  family: string;
  states: string[];
}

export interface CatalogGuide {
  label: string;
  purpose: string;
  category: string;
  layer: string;
}

export function localize(pair: LocalizedPair, locale: string): string {
  return locale === 'en-US' ? pair[1] : pair[0];
}

export function localizedText(pair: LocalizedPair): LocalizedText {
  return { 'zh-CN': pair[0], 'en-US': pair[1] };
}

function tool(
  name: LocalizedPair,
  purpose: LocalizedPair,
  when: LocalizedPair,
  category: LocalizedPair,
  risk: ToolRisk,
  capabilityRef: string,
  approval: ToolApproval = 'none',
): ToolGuide {
  return {
    name: localizedText(name),
    purpose: localizedText(purpose),
    when: localizedText(when),
    category: localizedText(category),
    risk,
    approval,
    capabilityRef,
  };
}

const CAPABILITY_CATEGORY: LocalizedPair = ['能力调用', 'Capabilities'];
const RETRIEVAL_CATEGORY: LocalizedPair = ['检索与证据', 'Retrieval & evidence'];
const CONTENT_CATEGORY: LocalizedPair = ['内容生成', 'Content generation'];
const DOCUMENT_CATEGORY: LocalizedPair = ['文档处理', 'Document workflows'];
const WORKFLOW_CATEGORY: LocalizedPair = ['流程协作', 'Workflow collaboration'];

/** Stable labels for built-in tools that base agents reference by default. */
export const TOOL_GUIDES: Record<string, ToolGuide> = {
  ui_block: tool(
    ['渲染业务块', 'Render UI blocks'],
    ['把一个结构化标准块渲染到对话里，例如表格、清单、确认卡或进度卡。', 'Render one structured standard block in the conversation, such as a table, checklist, confirmation or progress card.'],
    ['需要结构化呈现或请用户确认、选择时；普通短回答不包成块。', 'Use when structured display or user confirmation is needed; do not wrap short prose answers.'],
    ['交互呈现', 'Conversation UI'], 'write', 'ui.block@v1'),
  intake_extract_brief: tool(
    ['抽取结构化需求', 'Extract structured brief'],
    ['按字段 schema 从用户消息和附件中提取需求，保留来源并列出缺项。', 'Extract brief fields from the user request and attachments using a schema, keeping sources and missing fields.'],
    ['信息散落在文本、文档或图片中，需要先归并为可确认的 Brief 时。', 'Use when requirements are spread across text, documents or images and must become a confirmable brief.'],
    ['需求整理', 'Intake'], 'read', 'intake.extract_brief@v1'),
  image_design_prepare: tool(
    ['准备视觉设计需求', 'Prepare visual design brief'],
    ['把视觉请求、资料和参考图整理成可编辑的设计 Brief，并打开配置抽屉供确认。', 'Turn a visual request and references into an editable design brief and a confirmation drawer.'],
    ['制作海报、封面或主视觉之前，需要先让用户确认文案、风格和规格时。', 'Before producing a poster, cover or key visual that needs copy, style and size confirmation.'],
    ['视觉设计', 'Visual design'], 'write', 'image_design.prepare@v1'),
  image_design_generate: tool(
    ['生成视觉设计图片', 'Generate visual design images'],
    ['只读取用户已经提交的设计抽屉，按确认的模板、文案和规格生成图片并登记资产。', 'Read the submitted design drawer and generate images from the confirmed template, copy and options.'],
    ['用户已提交设计配置抽屉之后；绝不能绕过确认直接生成。', 'Only after the user submitted the design drawer; never bypass confirmation.'],
    ['视觉设计', 'Visual design'], 'write', 'image_design.generate@v1'),
  external_search: tool(
    ['外部搜索', 'External web search'],
    ['调用配置好的联网搜索 Provider；运行时通常以原生 web_search 暴露给模型。', 'Call the configured web-search provider; at runtime it is usually exposed as native web_search.'],
    ['问题需要公开网页事实、时效信息或外部链接时。', 'Use for public-web facts, fresh information or external links.'],
    RETRIEVAL_CATEGORY, 'read', 'research.search_web@v1'),
  web_collect: tool(
    ['采集网页', 'Collect web pages'],
    ['按明确的网址抓取网页正文，或把远程文档、图片下载为受管附件。', 'Fetch explicit URLs as text or download remote documents and images as governed attachments.'],
    ['已有明确来源链接，需要读全文或保存材料时；不是开放式搜索。', 'Use when exact source URLs are known and you need full text or saved material, not open-ended search.'],
    RETRIEVAL_CATEGORY, 'read', 'research.collect_url@v1'),
  progressive_research: tool(
    ['渐进式深度研究', 'Progressive research'],
    ['围绕复杂问题多轮检索、评估证据覆盖并补齐缺口，形成可引用的证据包。', 'Run bounded multi-round web research, evaluate coverage after each round and return cited evidence.'],
    ['需要比较多来源、覆盖多个维度或形成研究结论时；单点查询用搜索即可。', 'Use for multi-source comparison, coverage analysis or a researched conclusion; simple lookups need only search.'],
    RETRIEVAL_CATEGORY, 'read', 'research.progressive@v1'),
  knowledge_search: tool(
    ['企业知识检索', 'Enterprise knowledge search'],
    ['在已授权的知识库或文档范围内检索原文片段，返回可引用的证据而不是成品答案。', 'Search authorized knowledge bases or documents and return citable evidence, not a finished answer.'],
    ['问题需要企业内部资料、制度或文档依据时；答案要引用来源。', 'Use when the answer needs internal documents, policies or citations to source material.'],
    RETRIEVAL_CATEGORY, 'read', 'knowledge.search@v1'),
  knowledge_read_document: tool(
    ['读取知识文档', 'Read knowledge document'],
    ['按原文顺序翻阅指定的已授权知识文档，并可分段续读；不是相似度片段检索。', 'Read an authorized document in source order, continuing by cursor; this is not similarity search.'],
    ['检索命中后需要核对上下文、完整段落或原文细节时。', 'Use after a search hit when surrounding context or the full original passage is needed.'],
    RETRIEVAL_CATEGORY, 'read', 'knowledge.read_document@v1'),
  artifact_export: tool(
    ['导出交付物', 'Export deliverable'],
    ['把已经写好的交付物导出为 DOCX、PDF、Markdown、XLSX 或 PPTX。', 'Export an already-authored deliverable as DOCX, PDF, Markdown, XLSX or PPTX.'],
    ['用户需要可下载文件，或已有产出物需要转换格式时；不要用它凭空创建内容。', 'Use when the user needs a downloadable file or format conversion; do not use it to invent content.'],
    CONTENT_CATEGORY, 'write', 'artifact.export@v1'),
  presentation_create: tool(
    ['生成演示文稿', 'Create presentation'],
    ['根据业务 Brief 规划页面、生成整页视觉并保存为演示文稿产物。', 'Plan slides, generate full-page visuals and save a presentation artifact from a business brief.'],
    ['用户要制作 PPT 或汇报演示时。', 'Use when the user asks for a PPT or slide presentation.'],
    CONTENT_CATEGORY, 'write', 'presentation.create@v1'),
  table_generate: tool(
    ['生成电子表格', 'Generate spreadsheet'],
    ['按结构化工作簿规格生成可下载的 XLSX 文件。', 'Render a downloadable XLSX workbook from a structured spreadsheet specification.'],
    ['用户明确需要单独的表格附件时；普通回答里的表格不需要调用。', 'Use only when the user explicitly needs a separate spreadsheet attachment.'],
    CONTENT_CATEGORY, 'write', 'artifact.table_generate@v1'),
  document_transform: tool(
    ['文档保真翻译', 'Translate document faithfully'],
    ['翻译已有 DOCX 或 XLSX 文件，同时保留结构和格式。', 'Translate an existing DOCX or XLSX while preserving structure and formatting.'],
    ['用户要求翻译已有文档，而不只是翻译一段文本时。', 'Use when the user wants an existing document translated, not just a passage of text.'],
    DOCUMENT_CATEGORY, 'write', 'document.transform@v1'),
  document_fill_form: tool(
    ['填写文档模板', 'Fill document template'],
    ['用已有事实填写 DOCX 或 XLSX 模板，并保留原格式。', 'Fill an existing DOCX or XLSX template with supplied facts while retaining formatting.'],
    ['已有模板和确定数据，需要生成填写后的文件时。', 'Use when a template and confirmed facts exist and a filled file is needed.'],
    DOCUMENT_CATEGORY, 'write', 'document.fill_form@v1'),
  document_review_source: tool(
    ['读取原文位置', 'Read source locations'],
    ['把原始 DOCX 读成带编号的段落与表格单元格，供有出处的审阅。', 'Read an original DOCX as numbered paragraphs and table cells for source-grounded review.'],
    ['审阅质量、引用位置或修改建议需要精确回指原文时。', 'Use when review feedback needs to point back to exact source locations.'],
    DOCUMENT_CATEGORY, 'read', 'document.review_source@v1'),
  review_check: tool(
    ['按标准检查交付物', 'Check deliverable against criteria'],
    ['按逐条评审标准判断草稿、计划或报告是否通过，返回阻断项、风险和建议；不替人改写。', 'Judge a draft or plan against explicit criteria and return blocking items and warnings without rewriting it.'],
    ['交付前需要独立质检、逐条验收或判断是否可发布时。', 'Use before delivery for independent quality checks or gate readiness.'],
    ['质量检查', 'Quality review'], 'read', 'review.check@v1'),
  trade_compare_offers: tool(
    ['比较报价', 'Compare offers'],
    ['按金额、币种、库存、有效期等确定性比较报价，给出排序与待处理项；不询价、不下单。', 'Determine offer ranking from price, availability and validity; it never queries offers, orders or pays.'],
    ['已有供应商报价，需要公平比较或选出候选方案时。', 'Use when supplier offers are available and need comparison or shortlisting.'],
    ['交易与采购', 'Trade & procurement'], 'read', 'trade.compare_offers@v1'),
  business_pack_status: tool(
    ['查看业务包进度', 'Check business-pack progress'],
    ['读取当前会话的流程阶段、允许的工具和 UI 块、闸门与已完成阶段。', 'Read the current stage, allowed tools and blocks, gate and completed stages for this conversation.'],
    ['业务包运行中需要确认当前阶段或是否可推进时。', 'Use during a packed run to confirm the current stage or whether it may advance.'],
    WORKFLOW_CATEGORY, 'read', 'business_pack.status@v1'),
  business_pack_restart: tool(
    ['重新开始业务任务', 'Restart business-pack run'],
    ['在用户明确要开始新一轮独立任务时，重置到阶段 1；不用于绕过确认或修复报错。', 'Reset a run to stage 1 only when the user explicitly starts a new independent task; never bypass a gate.'],
    ['上一轮已完成，用户明确发起全新任务时。', 'Use only after a completed run and an explicit new independent request.'],
    WORKFLOW_CATEGORY, 'write', 'business_pack.restart@v1'),
};

/** Tools that are valid in pack manifests but are normally platform helpers. */
export const EXTRA_TOOL_NAMES = [
  'ui_block', 'a2ui', 'intake_extract_brief', 'review_check', 'trade_compare_offers',
  'business_pack_status', 'business_pack_restart', 'call_business_agent',
];

export function guideForCapability(ref: string): ToolGuide | undefined {
  return Object.values(TOOL_GUIDES).find((guide) => guide.capabilityRef === ref);
}

export function capabilityRefForTool(name: string): string {
  return TOOL_GUIDES[name]?.capabilityRef || '';
}

export function guideForTool(name: string): ToolGuide | undefined {
  return TOOL_GUIDES[name];
}

export function findCatalogGuide(name: string, items: ToolCatalogItem[]): CatalogGuide | undefined {
  const item = items.find((row) => (
    row.compiledName === name || row.allowlistName === name || row.name === name ||
    row.key === name || row.key === `tool:${name}` || (row.compiledNames || []).includes(name)
  ));
  if (!item) return undefined;
  return {
    label: String(item.displayName || item.label || item.name || ''),
    purpose: String(item.description || ''),
    category: String(item.category || ''),
    layer: String(item.layer || ''),
  };
}

const block = (type: string, name: string, summary: string, family: string, states: string[]): BlockGuide => ({
  type, name, summary, family, states,
});
const BASICS = ['pending', 'running', 'done', 'failed'];
const INTERACTION = ['pending', 'submitted', 'expired', 'cancelled', 'failed'];
const WORKFLOW = ['queued', 'running', 'done', 'partial', 'failed', 'cancelled'];
const DRAWER = ['pending', 'running', 'submitted', 'done', 'failed', 'expired', 'cancelled'];

/** Labels and sample states mirrored from the standard block gallery. */
export const BLOCK_GUIDES: BlockGuide[] = [
  block('markdown', '富文本', '标题、段落、列表、引用等文本内容', 'content', BASICS),
  block('code', '代码块', '带语言与文件名的代码', 'content', BASICS),
  block('metrics', '指标卡', 'KPI 数值、单位、趋势与口径', 'content', BASICS),
  block('table', '数据表格', '列定义与行数据，支持来源与说明', 'content', BASICS),
  block('compare-table', '对比表', '多方案或多来源横向对比', 'content', BASICS),
  block('chart', '图表', '柱状、折线或饼图，只给数据不给图代码', 'content', BASICS),
  block('risk-list', '风险清单', '条款、问题、建议与风险等级', 'content', BASICS),
  block('checklist', '清单', '可勾选事项与说明', 'content', BASICS),
  block('image', '图片', '图片与说明', 'content', BASICS),
  block('file', '文件卡', '附件或产出文件的名称、类型、大小与入口', 'content', BASICS),
  block('timeline', '时间线', '按时间排列的事件与说明', 'content', BASICS),
  block('tabs', '标签页', '多页签内容切换', 'content', BASICS),
  block('collapse', '折叠块', '默认折叠的补充说明', 'content', BASICS),
  block('confirm', '确认卡', '批准或拒绝、风险提示与原因', 'interaction', INTERACTION),
  block('choice', '选项卡', '单选或多选，选择后回传 Agent', 'interaction', INTERACTION),
  block('clarify', '澄清问题卡', '一个或多个待澄清问题', 'interaction', INTERACTION),
  block('form', '表单卡', '字段 schema 驱动的对话内表单', 'interaction', INTERACTION),
  block('slots', '槽位补齐卡', '补齐缺失参数，例如日期、人数、预算', 'interaction', INTERACTION),
  block('auth', '授权请求卡', '展示授权范围与可撤销说明', 'interaction', INTERACTION),
  block('feedback', '反馈卡', '赞踩与原因', 'interaction', ['pending', 'submitted', 'failed']),
  block('config-drawer', '配置抽屉', '右上角可随时打开的抽屉：分步模板选择、参数与动态配置表单，确认后通知 Agent', 'interaction', DRAWER),
  block('itinerary-plan', '行程规划卡', '逐日安排、路线与导航、预算与贴士，可确认或修改', 'interaction', DRAWER),
  block('outline-plan', '大纲规划卡', '章节结构、要点、分值与字数，可确认或修改', 'interaction', DRAWER),
  block('task', '任务卡', '总进度、阶段与说明', 'task', WORKFLOW),
  block('subtasks', '子任务清单卡', '分组子任务与逐项状态', 'task', WORKFLOW),
  block('stages', '阶段时间线', '阶段名称、状态与耗时', 'task', WORKFLOW),
  block('live-preview', '流式预览卡', '结构化速览与待生成章节加载态', 'task', ['running', 'done', 'failed']),
  block('partial-failure', '部分失败卡', '失败项、原因与重试入口', 'task', ['partial', 'failed', 'done']),
  block('deliverables', '交付物清单卡', '一次任务的多个产物与状态', 'task', ['running', 'done', 'partial', 'failed']),
  block('receipt', '完成回执卡', '任务完成摘要与结果字段', 'task', ['done', 'partial', 'failed', 'cancelled']),
  block('artifact', '文档入口卡', '打开可编辑 HTML 产出物', 'artifact', ['draft', 'saved', 'running', 'error']),
  block('artifact-editor', '文档编辑卡', '按查看、编辑或评论模式打开文档', 'artifact', ['draft', 'saved', 'running', 'error']),
  block('comments', '评论线程卡', '圈选评论列表与解决状态', 'artifact', ['open', 'resolved', 'running']),
  block('versions', '版本时间线卡', '版本历史、当前版本与文本差异', 'artifact', ['saved', 'draft', 'running']),
  block('revision-request', 'AI 修订状态卡', '提交给 Agent 重新生成的状态', 'artifact', ['pending', 'running', 'done', 'failed']),
  block('export-menu', '导出菜单卡', 'HTML、Markdown、Word、PDF 导出与状态', 'artifact', ['saved', 'exporting', 'exported', 'error']),
  block('action-entry', '操作入口卡', '对话流入口，点击弹出 AI 定义的操作面板', 'action', ['pending', 'running', 'done', 'submitted', 'cancelled']),
  block('action-panel', '操作面板', '行内面板骨架，支持表单、确认、选项、结果与向导', 'action', ['pending', 'running', 'done', 'submitted', 'cancelled']),
  block('suggestions', '下一步建议', '可点击的下一步提示词', 'action', ['pending', 'done']),
  block('result-receipt', '执行回执卡', '操作提交后的成功、失败与结果', 'action', ['done', 'failed', 'partial']),
  block('wizard', '多步向导', '分步填写并在最后一步提交', 'action', ['pending', 'running', 'done', 'submitted', 'cancelled']),
  block('link-card', '外链卡', '外部链接入口', 'action', ['pending', 'done']),
  block('error', '错误重试块', '可重试、需用户操作或不可恢复', 'system', ['failed', 'error']),
  block('quota', '额度提示卡', '限流、额度与重置时间', 'system', ['pending', 'failed', 'error']),
  block('running', '运行中提示', '当前阶段、已用时与取消入口', 'system', ['running', 'queued', 'done', 'failed']),
  block('tool-trace', '工具调用轨迹', '默认折叠的工具名、耗时与摘要', 'system', ['running', 'done', 'failed']),
  block('resume', '中断恢复卡', '断线可续与后台任务完成提示', 'system', ['pending', 'running', 'done', 'failed', 'cancelled']),
  block('empty', '空状态引导', '示例问题与快捷入口', 'system', ['idle', 'pending']),
  block('citations', '引用来源', '来源列表、口径、时效与可信度', 'system', ['done', 'running', 'failed']),
  block('ai-label', 'AI 生成标识', '模型、生成时间与使用提醒', 'system', ['done', 'pending']),
  block('a2ui', 'A2UI 界面', 'dsh-a2ui 组件树界面（服务端块快照）', 'content', ['done', 'pending', 'submitted', 'failed']),
  block('component', '业务组件', 'custom.* 沙箱 HTML 业务组件（服务端块快照）', 'content', ['done', 'pending', 'submitted', 'failed']),
];

const BLOCK_MAP: Record<string, BlockGuide> = Object.fromEntries(BLOCK_GUIDES.map((item) => [item.type, item]));

export function guideForBlock(type: string): BlockGuide | undefined {
  return BLOCK_MAP[type];
}

export function blockDisplayName(type: string): string {
  return BLOCK_MAP[type]?.name || type;
}

export function toolDisplayName(name: string, catalog: ToolCatalogItem[], locale: string): string {
  const guide = TOOL_GUIDES[name];
  if (guide) return localize([guide.name['zh-CN'], guide.name['en-US']], locale);
  const fromCatalog = findCatalogGuide(name, catalog);
  return fromCatalog?.label || name;
}

export function capabilityDisplayName(ref: string, locale: string): string {
  const guide = guideForCapability(ref);
  if (guide) return localize([guide.name['zh-CN'], guide.name['en-US']], locale);
  return ref;
}

export function defaultPreviewState(guide: BlockGuide | undefined): string {
  if (!guide) return 'pending';
  if (guide.states.includes('pending')) return 'pending';
  if (guide.states.includes('running')) return 'running';
  return guide.states[0] || 'pending';
}
