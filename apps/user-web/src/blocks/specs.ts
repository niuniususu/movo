import type { BlockFamily, BlockState, BlockTone } from './types'

export interface BlockSpec {
  type: string
  family: BlockFamily
  name: string
  summary: string
  /** States this block can meaningfully show (gallery state matrix). */
  states: BlockState[]
  /** Retired: kept only so old conversations render; new writes are rejected by the server. */
  retired?: boolean
}

export const BLOCK_FAMILY_LABELS: Record<BlockFamily, string> = {
  content: '内容与数据',
  interaction: '对话内交互',
  task: '任务与进度',
  artifact: '制品工作台',
  action: '操作卡',
  system: '系统状态与引用',
}

export const BLOCK_TONE_BADGE: Record<BlockTone, { label: string; cls: string }> = {
  neutral: { label: '常规', cls: 'blk-badge--neutral' },
  info: { label: '信息', cls: 'blk-badge--info' },
  positive: { label: '完成', cls: 'blk-badge--positive' },
  warning: { label: '注意', cls: 'blk-badge--warning' },
  critical: { label: '风险', cls: 'blk-badge--critical' },
}

/** Shared, human-readable labels for the state vocabulary. */
export const BLOCK_STATE_LABELS: Record<string, string> = {
  idle: '空闲', pending: '待处理', queued: '排队中', running: '进行中', done: '已完成',
  submitted: '已提交', partial: '部分完成', failed: '失败', cancelled: '已取消',
  expired: '已过期', error: '出错', draft: '草稿', saved: '已保存', exporting: '导出中',
  exported: '已导出', open: '待处理', resolved: '已解决', active: '生效中',
}

const BASICS: BlockState[] = ['pending', 'running', 'done', 'failed']

export const BLOCK_SPECS: BlockSpec[] = [
  // ---- A. content & data -------------------------------------------------
  { type: 'markdown', family: 'content', name: '富文本', summary: '标题、段落、列表、引用等文本内容', states: BASICS },
  { type: 'code', family: 'content', name: '代码块', summary: '带语言与文件名的代码', states: BASICS },
  { type: 'metrics', family: 'content', name: '指标卡', summary: 'KPI 数值、单位、趋势与口径', states: BASICS },
  { type: 'table', family: 'content', name: '数据表格', summary: '列定义与行数据，支持来源与说明', states: BASICS },
  { type: 'compare-table', family: 'content', name: '对比表', summary: '多方案/多来源横向对比', states: BASICS },
  { type: 'chart', family: 'content', name: '图表', summary: '柱状/折线/饼图，只给数据不给图代码', states: BASICS },
  { type: 'risk-list', family: 'content', name: '风险清单', summary: '条款、问题、建议与风险等级', states: BASICS },
  { type: 'checklist', family: 'content', name: '清单', summary: '可勾选事项与说明', states: BASICS },
  { type: 'image', family: 'content', name: '图片', summary: '图片（https）与说明', states: BASICS },
  { type: 'file', family: 'content', name: '文件卡', summary: '附件/产出文件的名称、类型、大小与入口', states: BASICS, retired: true },
  { type: 'timeline', family: 'content', name: '时间线', summary: '按时间排列的事件与说明', states: BASICS },
  { type: 'tabs', family: 'content', name: '标签页', summary: '多页签内容切换', states: BASICS },
  { type: 'collapse', family: 'content', name: '折叠块', summary: '默认折叠的补充说明', states: BASICS },
  { type: 'a2ui', family: 'content', name: 'A2UI 界面', summary: 'dsh-a2ui 工具生成的组件树界面（服务端快照，可回放）', states: ['done', 'pending', 'submitted', 'failed'] },
  { type: 'component', family: 'content', name: '业务组件', summary: 'custom.* 沙箱 HTML 业务组件（服务端快照，可回放）', states: ['done', 'pending', 'submitted', 'failed'] },
  // ---- B. conversation interaction ----------------------------------------
  { type: 'confirm', family: 'interaction', name: '确认卡', summary: '批准/拒绝、风险提示与原因', states: ['pending', 'submitted', 'expired', 'cancelled', 'failed'] },
  { type: 'choice', family: 'interaction', name: '选项卡', summary: '单选/多选，选择后回传 Agent', states: ['pending', 'submitted', 'expired', 'cancelled', 'failed'] },
  { type: 'clarify', family: 'interaction', name: '澄清问题卡', summary: '一个或多个待澄清问题', states: ['pending', 'submitted', 'expired', 'cancelled', 'failed'] },
  { type: 'form', family: 'interaction', name: '表单卡', summary: '字段 schema 驱动的对话内表单', states: ['pending', 'submitted', 'expired', 'cancelled', 'failed'] },
  { type: 'slots', family: 'interaction', name: '槽位补齐卡', summary: '补齐缺失参数（日期/人数/预算等）', states: ['pending', 'submitted', 'expired', 'cancelled', 'failed'] },
  { type: 'auth', family: 'interaction', name: '授权请求卡', summary: '展示授权范围与可撤销说明', states: ['pending', 'submitted', 'expired', 'cancelled', 'failed'] },
  { type: 'feedback', family: 'interaction', name: '反馈卡', summary: '赞踩与原因', states: ['pending', 'submitted', 'failed'] },
  { type: 'config-drawer', family: 'interaction', name: '配置抽屉', summary: '右上角可随时打开的抽屉：分步模板选择/预览图/参数与动态配置表单，确认后通知 Agent', states: ['pending', 'running', 'submitted', 'done', 'failed', 'expired', 'cancelled'] },
  { type: 'itinerary-plan', family: 'interaction', name: '行程规划卡', summary: '先确认行程再生成：逐日安排、路线与导航、预算与贴士，可确认或提意见修改', states: ['pending', 'running', 'submitted', 'done', 'failed', 'expired', 'cancelled'] },
  { type: 'outline-plan', family: 'interaction', name: '大纲规划卡', summary: '标书/长文档大纲确认：章节结构、要点、分值与字数，可确认或提修改意见', states: ['pending', 'running', 'submitted', 'done', 'failed', 'expired', 'cancelled'] },
  // ---- C. task & progress -------------------------------------------------
  { type: 'task', family: 'task', name: '任务卡', summary: '总进度、阶段与说明', states: ['queued', 'running', 'done', 'partial', 'failed', 'cancelled'] },
  { type: 'subtasks', family: 'task', name: '子任务清单卡', summary: '分组子任务与逐项状态', states: ['queued', 'running', 'done', 'partial', 'failed', 'cancelled'] },
  { type: 'stages', family: 'task', name: '阶段时间线', summary: '阶段名称、状态与耗时', states: ['queued', 'running', 'done', 'partial', 'failed', 'cancelled'] },
  { type: 'live-preview', family: 'task', name: '流式预览卡', summary: '结构化速览 + 待生成章节加载态', states: ['running', 'done', 'failed'] },
  { type: 'partial-failure', family: 'task', name: '部分失败卡', summary: '失败项、原因与重试入口', states: ['partial', 'failed', 'done'] },
  { type: 'deliverables', family: 'task', name: '交付物清单卡', summary: '一次任务多个产物与状态', states: ['running', 'done', 'partial', 'failed'], retired: true },
  { type: 'receipt', family: 'task', name: '完成回执卡', summary: '任务完成摘要与结果字段', states: ['done', 'partial', 'failed', 'cancelled'] },
  // ---- D. artifact workbench ----------------------------------------------
  { type: 'artifact', family: 'artifact', name: '文档入口卡', summary: '打开可编辑 HTML 产出物', states: ['draft', 'saved', 'running', 'error'], retired: true },
  { type: 'artifact-editor', family: 'artifact', name: '文档编辑卡', summary: '按查看/编辑/评论模式打开文档', states: ['draft', 'saved', 'running', 'error'], retired: true },
  { type: 'comments', family: 'artifact', name: '评论线程卡', summary: '圈选评论列表与解决状态', states: ['open', 'resolved', 'running'], retired: true },
  { type: 'versions', family: 'artifact', name: '版本时间线卡', summary: '版本历史、当前版本与文本差异', states: ['saved', 'draft', 'running'], retired: true },
  { type: 'revision-request', family: 'artifact', name: 'AI 修订状态卡', summary: '提交给 Agent 重新生成的状态', states: ['pending', 'running', 'done', 'failed'], retired: true },
  { type: 'export-menu', family: 'artifact', name: '导出菜单卡', summary: 'HTML/Markdown/Word/PDF 导出与状态', states: ['saved', 'exporting', 'exported', 'error'], retired: true },
  // ---- E. action cards ----------------------------------------------------
  { type: 'action-entry', family: 'action', name: '操作入口卡', summary: '对话流入口，点击弹出 AI 定义的操作面板', states: ['pending', 'running', 'done', 'submitted', 'cancelled'] },
  { type: 'action-panel', family: 'action', name: '操作面板', summary: '行内面板骨架（form/confirm/choice/result/wizard）', states: ['pending', 'running', 'done', 'submitted', 'cancelled'] },
  { type: 'suggestions', family: 'action', name: '下一步建议', summary: '可点击的下一步提示词', states: ['pending', 'done'] },
  { type: 'result-receipt', family: 'action', name: '执行回执卡', summary: '操作提交后的成功/失败与结果', states: ['done', 'failed', 'partial'] },
  { type: 'wizard', family: 'action', name: '多步向导', summary: '分步填写并在最后一步提交', states: ['pending', 'running', 'done', 'submitted', 'cancelled'] },
  { type: 'link-card', family: 'action', name: '外链卡', summary: '外部链接入口', states: ['pending', 'done'] },
  // ---- F. system & citations ----------------------------------------------
  { type: 'error', family: 'system', name: '错误重试块', summary: '可重试 / 需你操作 / 不可恢复', states: ['failed', 'error'] },
  { type: 'quota', family: 'system', name: '额度提示卡', summary: '限流、额度与重置时间', states: ['pending', 'failed', 'error'] },
  { type: 'running', family: 'system', name: '运行中提示', summary: '当前阶段、已用时与取消入口', states: ['running', 'queued', 'done', 'failed'] },
  { type: 'tool-trace', family: 'system', name: '工具调用轨迹', summary: '默认折叠的工具名、耗时与摘要', states: ['running', 'done', 'failed'] },
  { type: 'resume', family: 'system', name: '中断恢复卡', summary: '断线可续、后台任务完成提示', states: ['pending', 'running', 'done', 'failed', 'cancelled'] },
  { type: 'empty', family: 'system', name: '空状态引导', summary: '示例问题与快捷入口', states: ['idle', 'pending'] },
  { type: 'citations', family: 'system', name: '引用来源', summary: '来源列表、口径、时效与可信度', states: ['done', 'running', 'failed'] },
  { type: 'ai-label', family: 'system', name: 'AI 生成标识', summary: '模型、生成时间与使用提醒', states: ['done', 'pending'] },
]

const SPEC_MAP: Record<string, BlockSpec> = Object.fromEntries(BLOCK_SPECS.map(s => [s.type, s]))

export function specOf(type: string): BlockSpec | undefined { return SPEC_MAP[type] }

export const BLOCK_FAMILIES: BlockFamily[] = ['content', 'interaction', 'task', 'artifact', 'action', 'system']

/** States after which a block no longer needs polling. */
export const BLOCK_TERMINAL_STATES = new Set<string>(['done', 'submitted', 'failed', 'cancelled', 'expired', 'error', 'partial', 'saved', 'exported', 'resolved', 'idle'])

export function isTerminalState(state: unknown): boolean {
  return typeof state === 'string' && BLOCK_TERMINAL_STATES.has(state)
}
