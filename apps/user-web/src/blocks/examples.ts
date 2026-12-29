/**
 * MOVO 标准块示例库（陈列墙 / 本地自测共用）。
 *
 * 每个 type 都给一份真实、丰富的中文示例；`buildBlockExample(type, state)` 会按
 * 状态做必要适配（交互类 submitted 带 response、任务类 failed 改写阶段与章节、
 * live-preview 按 running / done 切换 HTML 与章节状态等），返回一个全新的信封。
 *
 * 仅依赖 `./types` 与 `./specs`，不引入任何运行时依赖。
 */
import type { BlockAction, BlockEnvelope, BlockMeta, BlockResponse } from './types'
import { BLOCK_SPECS, specOf } from './specs'

const ARTIFACT_ID = 'art_demo_001'
const STAMP = '2026-12-27T09:20:00Z'

type Payload = Record<string, any>

interface ExampleBase {
  meta: BlockMeta
  payload: Payload
  actions?: BlockAction[]
}

interface ExampleDraft {
  meta: BlockMeta
  payload: Payload
  actions?: BlockAction[]
  response?: BlockResponse
}

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

// ============================================================================
// A. 内容与数据
// ============================================================================

const CONTENT_BASES: Record<string, ExampleBase> = {
  markdown: {
    meta: { title: '华东区渠道复盘', subtitle: '2026 年第四季度 · 渠道分析助手', icon: '📝', tone: 'info' },
    payload: {
      text: [
        '# 华东区渠道复盘（2026 Q4）',
        '',
        '本季度华东区全渠道销售额 **3,860 万元**，同比增长 **21.4%**，完成季度目标的 108%。增长主要来自小程序会员复购与线下门店的节日礼盒组合。',
        '',
        '## 核心结论',
        '',
        '- **小程序渠道**：销售额 1,286 万元，同比增长 23.4%，是增速最快的渠道。',
        '- **直营门店**：销售额 1,920 万元，同比增长 12.8%，坪效提升 6.2%。',
        '- **经销渠道**：销售额 654 万元，同比增长 4.1%，库存周转天数上升 3 天，需要关注。',
        '',
        '## 下季度建议',
        '',
        '1. 把「会员复购」列为小程序渠道第一优先级，围绕双旦、春节设计两档复购活动。',
        '2. 对库存周转超过 45 天的 6 家经销门店做一次专项盘点。',
        '3. 把周报口径与财务月报对齐，统一使用含税销售额。',
        '',
        '> 数据口径：2026-10-01 至 2026-12-20，含税销售额，已剔除退货与取消订单。',
      ].join('\n'),
    },
  },
  code: {
    meta: { title: '同比增长计算', subtitle: 'src/utils/growth.ts · TypeScript', icon: '🧮', tone: 'neutral' },
    payload: {
      filename: 'src/utils/growth.ts',
      language: 'typescript',
      code: [
        '/** 计算两个周期的同比增长率（%），保留 1 位小数。 */',
        'export function yoyGrowth(current: number, previous: number): number | null {',
        '  if (!Number.isFinite(current) || !Number.isFinite(previous) || previous === 0) {',
        '    return null',
        '  }',
        '  return Math.round(((current - previous) / previous) * 1000) / 10',
        '}',
        '',
        '// 小程序渠道：2026Q4 为 1286 万元，2025Q4 为 1042 万元',
        'yoyGrowth(1286, 1042) // => 23.4',
      ].join('\n'),
    },
  },
  metrics: {
    meta: { title: '华东区核心指标', subtitle: '2026 年第四季度 · 含税销售额', icon: '📊', tone: 'info' },
    payload: {
      items: [
        { label: '全渠道销售额', value: 3860, unit: '万元', detail: '同比增长 21.4%', tone: 'positive' },
        { label: '小程序渠道增速', value: 23.4, unit: '%', detail: '环比提升 4.8 个百分点', tone: 'positive' },
        { label: '经销库存周转', value: 48, unit: '天', detail: '同比增加 3 天，需关注', tone: 'warning' },
      ],
      note: '口径：2026-10-01 至 2026-12-20 含税销售额，已剔除退货与取消订单。',
    },
  },
  table: {
    meta: { title: '重点门店销售表现', subtitle: '2026 年第四季度 · 5 家重点门店', icon: '📋', tone: 'info' },
    payload: {
      columns: [
        { key: 'store', label: '门店', align: 'left' },
        { key: 'region', label: '区域', align: 'left' },
        { key: 'sales', label: '销售额（万元）', align: 'right' },
        { key: 'yoy', label: '同比增长', align: 'right' },
        { key: 'rate', label: '目标达成率', align: 'right' },
      ],
      rows: [
        { store: '上海静安旗舰店', region: '上海', sales: 486.2, yoy: '+18.6%', rate: '112%' },
        { store: '杭州湖滨店', region: '浙江', sales: 362.5, yoy: '+24.1%', rate: '109%' },
        { store: '南京新街口店', region: '江苏', sales: 318.7, yoy: '+9.8%', rate: '97%' },
        { store: '苏州观前店', region: '江苏', sales: 286.4, yoy: '+15.2%', rate: '104%' },
        { store: '宁波天一店', region: '浙江', sales: 254.9, yoy: '+6.4%', rate: '92%' },
      ],
      caption: '重点门店销售表现（2026 年第四季度）',
      source: '数据来源：渠道销售日报 · 口径：含税销售额',
    },
  },
  'compare-table': {
    meta: { title: '四套增长方案对比', subtitle: '投入产出测算 · 高亮列：预计年回报', icon: '⚖️', tone: 'info' },
    payload: {
      columns: [
        { key: 'plan', label: '方案', align: 'left' },
        { key: 'cost', label: '首年投入（万元）', align: 'right' },
        { key: 'roi', label: '预计年回报（万元）', align: 'right' },
        { key: 'payback', label: '回本周期', align: 'right' },
        { key: 'scene', label: '适配场景', align: 'left' },
      ],
      rows: [
        { plan: 'A. 会员复购计划', cost: 120, roi: 260, payback: '7 个月', scene: '存量会员运营' },
        { plan: 'B. 抖音直播投放', cost: 180, roi: 310, payback: '9 个月', scene: '新客拉新' },
        { plan: 'C. 门店联合促销', cost: 90, roi: 165, payback: '8 个月', scene: '线下客流转化' },
        { plan: 'D. 私域社群裂变', cost: 60, roi: 128, payback: '6 个月', scene: '低成本拉新' },
      ],
      highlight: 'roi',
      caption: '四套增长方案投入产出对比（测算）',
      source: '数据来源：市场部 2026-12 方案测算表 · 回报为区间中位值',
    },
  },
  chart: {
    meta: { title: '华东区各渠道月度销售额', subtitle: '2026 年 Q4 · 单位：万元', icon: '📈', tone: 'info' },
    payload: {
      chartType: 'line',
      unit: '万元',
      series: [
        { name: '小程序渠道', data: [{ label: '10月', value: 386 }, { label: '11月', value: 432 }, { label: '12月', value: 468 }] },
        { name: '直营门店', data: [{ label: '10月', value: 602 }, { label: '11月', value: 648 }, { label: '12月', value: 670 }] },
        { name: '经销渠道', data: [{ label: '10月', value: 204 }, { label: '11月', value: 221 }, { label: '12月', value: 229 }] },
      ],
      caption: '小程序渠道连续三个月领跑增速，12 月销售额达 468 万元。',
    },
  },
  'risk-list': {
    meta: { title: '合作合同风险初筛', subtitle: '3 条风险 · 1 条高风险', icon: '🛡️', tone: 'warning' },
    payload: {
      items: [
        { level: 'high', clause: '第 7.2 条 · 排他条款', issue: '合作期内不得与同类竞品平台合作，范围未限定渠道，可能影响其他线上渠道的投放。', suggestion: '将排他范围限定为「线下直营门店同类会员活动」，并保留线上渠道自主权。' },
        { level: 'medium', clause: '第 5.1 条 · 结算周期', issue: '结算周期为「验收后 60 个工作日」，长于公司常规的 30 个自然日。', suggestion: '改为验收后 30 个自然日内支付，并约定逾期违约金。' },
        { level: 'low', clause: '第 9.3 条 · 保密期限', issue: '保密期限仅约定 2 年，未覆盖合作结束后的数据留存周期。', suggestion: '延长至合作终止后 5 年，并增加数据删除义务。' },
      ],
      note: '以上为 AI 初审意见，不构成法律意见；重大条款请法务复核。',
    },
  },
  checklist: {
    meta: { title: '「双旦焕新季」上线检查', subtitle: '3 / 5 已完成 · 距上线还有 2 天', icon: '✅', tone: 'info' },
    payload: {
      items: [
        { label: '确认活动预算已获审批', detail: '预算编号 B-2026-121，审批人：陈晨', checked: true },
        { label: '完成门店物料设计并下单', detail: '含堆头、价签与礼盒手提袋', checked: true },
        { label: '配置小程序活动页与优惠券', detail: '上线前需完成一次全流程下单测试', checked: true },
        { label: '向 32 家门店下发执行手册', detail: '12 月 18 日前完成店长培训', checked: false },
        { label: '确认售后与退换货口径', detail: '礼盒类商品 7 天无理由退换', checked: false },
      ],
      note: '3 / 5 已完成，剩余两项需在 12 月 18 日前完成。',
    },
  },
  image: {
    meta: { title: '门店陈列参考', subtitle: '节日主题堆头与礼盒陈列', icon: '🖼️', tone: 'neutral' },
    payload: {
      src: 'https://images.unsplash.com/photo-1441986300917-64674bd600d8?auto=format&fit=crop&w=1200&q=80',
      alt: '明亮整洁的零售门店内景，货架上陈列着各类商品',
      caption: '示例图片：门店陈列参考（来源 Unsplash）',
    },
  },
  file: {
    meta: { title: '复盘报告 PDF', subtitle: '华东区渠道复盘 · v2', icon: '📎', tone: 'info' },
    payload: {
      name: '2026Q4_华东区渠道复盘.pdf',
      kind: 'pdf',
      size: '2.4 MB',
      summary: '含 32 家门店与 5 个线上渠道的四季度复盘，附区域明细与下季度行动建议。',
      artifactId: ARTIFACT_ID,
      version: 2,
    },
  },
  timeline: {
    meta: { title: 'Q4 渠道复盘关键节点', subtitle: '2026 年 10 月 – 12 月', icon: '🗓️', tone: 'neutral' },
    payload: {
      items: [
        { time: '2026-10-08', title: '启动 Q4 渠道复盘', detail: '确认分析范围：32 家直营门店、5 个线上渠道。', tone: 'info' },
        { time: '2026-11-15', title: '完成双十一大促', detail: '全渠道单日销售额 486 万元，同比增长 32%。', tone: 'positive' },
        { time: '2026-12-05', title: '发现经销库存积压', detail: '6 家经销门店周转天数超过 45 天，进入重点跟进名单。', tone: 'warning' },
        { time: '2026-12-27', title: '复盘报告定稿', detail: '报告已保存为 v2，并同步至渠道周会。', tone: 'positive' },
      ],
    },
  },
  tabs: {
    meta: { title: '复盘要点速览', subtitle: '核心结论 / 区域明细 / 行动建议', icon: '🗂️', tone: 'info' },
    payload: {
      defaultTab: 0,
      tabs: [
        { label: '核心结论', content: '本季度华东区全渠道销售额 3,860 万元，同比增长 21.4%，完成季度目标的 108%。\n\n小程序渠道同比增长 23.4%，是增长最快的渠道；直营门店坪效提升 6.2%；经销渠道库存周转天数上升 3 天，需要重点关注。\n\n整体判断：增长主要由会员复购驱动，下一季度应继续放大存量会员价值，同时控制经销库存风险。' },
        { label: '区域明细', content: '上海：销售额 1,086 万元，同比增长 17.2%，静安旗舰店单店贡献 486.2 万元。\n\n浙江：销售额 842 万元，同比增长 25.8%，杭州湖滨店与宁波天一店表现分化明显。\n\n江苏：销售额 796 万元，同比增长 12.4%，南京新街口店目标达成率 97%，需跟进原因。\n\n其他区域合计 1,136 万元，同比增长 19.1%。' },
        { label: '行动建议', content: '1. 围绕双旦、春节设计两档会员复购活动，目标复购率提升 15%。\n\n2. 对库存周转超过 45 天的 6 家经销门店开展专项盘点，两周内给出去化方案。\n\n3. 统一周报与财务月报口径为含税销售额，由数据平台在每周一自动生成。' },
      ],
    },
  },
  collapse: {
    meta: { title: '数据口径与计算说明', subtitle: '补充说明 · 默认展开', icon: '📐', tone: 'neutral' },
    payload: {
      summary: '数据口径与计算说明',
      content: '销售额均为含税金额，统计区间为 2026-10-01 至 2026-12-20，已剔除退货与取消订单。\n\n同比增长 =（本期销售额 − 去年同期销售额）÷ 去年同期销售额 × 100%，保留 1 位小数。门店坪效 = 含税销售额 ÷ 营业面积，单位为元 / 平方米 / 月。\n\n经销库存周转天数 = 平均库存金额 ÷ 日均销售成本，数据来自经销商的周度库存上报，存在 1–3 天的口径差异。',
      open: true,
    },
  },
  a2ui: {
    meta: { title: '2026 上半年月收入', subtitle: 'A2UI 表面 · 服务端快照', icon: '📊', tone: 'info' },
    payload: {
      presentation: 'card',
      source: 'args',
      toolName: 'a2ui',
      warnings: [],
      surfaces: [{
        surfaceId: 'revenue',
        catalogId: 'dsh-a2ui/catalog/v1',
        order: ['root', 'title', 'chart', 'confirm'],
        components: {
          root: { id: 'root', component: 'Column', children: ['title', 'chart', 'confirm'] },
          title: { id: 'title', component: 'Text', text: '2026 上半年月收入（万元）' },
          chart: { id: 'chart', component: 'BarChart', categories: ['1 月', '2 月', '3 月', '4 月', '5 月', '6 月'], series: [{ label: '收入', values: [42, 48, 51, 55, 58, 61] }] },
          confirm: { id: 'confirm', component: 'Button', text: '按此口径生成报告', action: { event: { name: 'confirm', context: { range: '2026H1' } } } },
        },
        dataModel: {},
        sendDataModel: false,
      }],
    },
  },
  component: {
    meta: { title: '出行方案比选', subtitle: 'custom.tripOptions · 业务组件', icon: '🧩', tone: 'info' },
    payload: {
      componentId: 'trip-options',
      dataRef: 'pay_demo_trip_options',
      title: '出行方案比选',
    },
  },
}

// ============================================================================
// B. 对话内交互
// ============================================================================

const INTERACTION_BASES: Record<string, ExampleBase> = {
  confirm: {
    meta: { title: '确认发布活动方案', subtitle: '提交后将同步到项目排期', icon: '✅', tone: 'warning' },
    payload: {
      message: '确认在 12 月 20 日上线「双旦焕新季」活动，并向华东区 32 家门店推送执行手册？',
      details: [
        { label: '活动周期', value: '2026-12-20 至 2027-01-05' },
        { label: '投放预算', value: '50 万元（已审批）' },
        { label: '覆盖门店', value: '华东区 32 家直营门店' },
        { label: '负责人', value: '陈晨 · 市场部' },
      ],
      risk: 'medium',
      confirmLabel: '确认发布',
      cancelLabel: '暂不发布',
      allowReason: true,
    },
  },
  choice: {
    meta: { title: '选择主投放渠道', subtitle: '单选 · 提交后我会据此细化投放方案', icon: '🎯', tone: 'info' },
    payload: {
      question: '「双旦焕新季」的主投放渠道选哪一个？',
      options: [
        { value: 'wechat', label: '微信小程序', description: '会员复购率最高，预计触达 18 万会员，转化周期约 3 天。' },
        { value: 'douyin', label: '抖音直播', description: '拉新效率高，单场直播预计带来 2.5 万新客，需搭配达人佣金。' },
        { value: 'store', label: '门店联合促销', description: '适合线下客流转化，32 家门店同步执行，物料准备约 1 周。' },
        { value: 'private', label: '私域社群', description: '成本最低，适合老客召回，但覆盖人数有限（约 4.2 万人）。' },
      ],
      multiple: false,
    },
  },
  clarify: {
    meta: { title: '补齐活动关键信息', subtitle: '4 个问题 · 回答后生成投放方案', icon: '❓', tone: 'info' },
    payload: {
      questions: [
        { id: 'market', question: '这次活动重点覆盖哪些区域？（可多选）', options: [{ value: 'east', label: '华东' }, { value: 'south', label: '华南' }, { value: 'north', label: '华北' }, { value: 'west', label: '西南' }], multiple: true },
        { id: 'budget', question: '本次活动的总预算区间？', options: [{ value: 'under_30', label: '30 万元以内' }, { value: '30_50', label: '30–50 万元' }, { value: '50_100', label: '50–100 万元' }, { value: 'over_100', label: '100 万元以上' }], multiple: false },
        { id: 'launch', question: '希望的上线时间？', options: [{ value: 'dec20', label: '12 月 20 日前' }, { value: 'jan01', label: '元旦前' }, { value: 'spring', label: '春节前' }], multiple: false },
        { id: 'goal', question: '用一句话描述活动最想达成的目标' },
      ],
      submitLabel: '提交回答',
      followUpPrompt: '我已补充活动信息，请帮我生成投放方案。',
    },
  },
  form: {
    meta: { title: '活动简报表单', subtitle: '带 * 的为必填项', icon: '📝', tone: 'info' },
    payload: {
      fields: [
        { name: 'campaign', label: '活动名称', type: 'text', required: true, placeholder: '例：双旦焕新季' },
        { name: 'budget', label: '预算（万元）', type: 'number', required: true, default: 50, placeholder: '请输入预算金额' },
        { name: 'launchDate', label: '上线日期', type: 'date', required: true, default: '2026-12-20' },
        { name: 'channel', label: '主投放渠道', type: 'select', required: true, default: 'wechat', options: [{ value: 'wechat', label: '微信小程序' }, { value: 'douyin', label: '抖音直播' }, { value: 'store', label: '门店联合促销' }, { value: 'private', label: '私域社群' }] },
        { name: 'notes', label: '补充说明', type: 'textarea', placeholder: '补充目标人群、合作资源或风险说明' },
        { name: 'agree', label: '我已确认预算与排期，并知悉上线时间', type: 'checkbox', required: true },
      ],
      submitLabel: '提交活动简报',
      note: '提交后将生成活动排期草稿，并由市场部负责人审批。',
      followUpPrompt: '活动简报已提交，请帮我生成排期草稿。',
    },
  },
  slots: {
    meta: { title: '补齐行程信息', subtitle: '还差 4 个槽位即可生成行程', icon: '🧩', tone: 'info' },
    payload: {
      items: [
        { key: 'destination', label: '目的地', value: '', required: true, placeholder: '例如：成都' },
        { key: 'days', label: '出行天数', value: '', required: true, placeholder: '请选择天数', options: [{ value: '3', label: '3 天 2 晚' }, { value: '4', label: '4 天 3 晚' }, { value: '5', label: '5 天 4 晚' }] },
        { key: 'travelers', label: '出行人数', value: '2', required: true, placeholder: '几位同行？' },
        { key: 'budget', label: '人均预算', value: '', required: false, placeholder: '例如：3000–5000 元' },
        { key: 'preference', label: '偏好', value: '美食与亲子体验', required: false, placeholder: '如：人文、美食、自然风光' },
      ],
      submitLabel: '生成行程草案',
      followUpPrompt: '已补齐行程信息，请生成一份行程草案。',
    },
  },
  auth: {
    meta: { title: '授权访问飞书日历', subtitle: '需要 3 项权限 · 可随时撤销', icon: '🔐', tone: 'info' },
    payload: {
      provider: '飞书',
      scopes: ['calendar:read', 'calendar:write', 'contact:read'],
      why: '为了把「双旦焕新季」的 6 个关键节点写入你的日历，并邀请项目成员参加启动会。',
      authorizeUrl: 'https://open.feishu.cn/app/example/oauth',
      policyNote: '仅用于读取日历空闲时间与创建日程，不会读取你的聊天记录。授权可在「设置 → 已授权应用」中随时撤销。',
    },
  },
  feedback: {
    meta: { title: '这份周报对你有帮助吗？', subtitle: '你的反馈会用于改进报告质量', icon: '💬', tone: 'neutral' },
    payload: {
      question: '这份渠道周报是否解决了你的问题？',
      reasons: ['结论清晰', '数据翔实', '图表易读', '仍需补充数据', '排版不够清楚', '其他'],
    },
  },
  'config-drawer': {
    meta: { title: '海报配置', subtitle: '选择模板与行程信息，确认后生成海报', icon: 'sliders', tone: 'info' },
    payload: {
      entryLabel: '海报配置',
      followUpPrompt: '我已确认海报配置并点击生成，请按所选模板和参数生成海报。',
      steps: [
        {
          id: 'template',
          kind: 'template-gallery',
          title: '选择模板',
          description: '挑一个喜欢的风格，并设置输出规格',
          items: [
            { id: 'tpl-aurora', name: '星云极光', description: '深蓝紫渐变 + 极光光晕，适合科技/高端线路', previewUrl: '/poster-templates/tpl-aurora.svg', recommended: true, badge: '推荐' },
            { id: 'tpl-editorial', name: '白纸编辑', description: '米白纸感 + 衬线大标题，适合深度慢游与人文线路', previewUrl: '/poster-templates/tpl-editorial.svg' },
            { id: 'tpl-festival', name: '暖阳市集', description: '橙黄暖色 + 手写感动感笔触，适合亲子、节庆与限时优惠', previewUrl: '/poster-templates/tpl-festival.svg' },
          ],
          optionFields: [
            { name: 'ratio', label: '比例', type: 'select', value: '3:4', options: [{ value: '3:4', label: '竖版 3:4' }, { value: '1:1', label: '方图 1:1' }, { value: '4:3', label: '横版 4:3' }] },
            { name: 'resolution', label: '分辨率', type: 'select', value: '1k', options: [{ value: '1k', label: '标准 1K' }, { value: '2k', label: '高清 2K' }] },
            { name: 'count', label: '张数', type: 'select', value: '1', options: [{ value: '1', label: '1 张' }, { value: '2', label: '2 张' }, { value: '4', label: '4 张' }] },
          ],
        },
        {
          id: 'config',
          kind: 'form',
          title: '确认配置信息',
          description: '来自行程文档的解析结果，可直接修改',
          fields: [
            { name: 'title', label: '主标题', type: 'text', required: true, value: '云南大理丽江 5 天 4 晚慢游之旅' },
            { name: 'destination', label: '目的地', type: 'text', value: '云南·大理·丽江' },
            { name: 'date', label: '出行日期', type: 'text', value: '2027-03-18' },
            { name: 'days', label: '行程天数', type: 'number', value: 5 },
            { name: 'price', label: '参考价格', type: 'text', value: '¥3,680 起 / 人' },
            { name: 'highlights', label: '行程亮点（每行一条）', type: 'textarea', value: '洱海骑行与日落咖啡\n玉龙雪山冰川公园\n丽江古城纳西风情' },
            { name: 'audience', label: '适合人群', type: 'text', value: '情侣、朋友与亲子家庭' },
          ],
          submitLabel: '确认并生成海报',
        },
      ],
    },
  },
  'itinerary-plan': {
    meta: { title: '云南 5 天 4 晚行程规划', subtitle: '昆明 · 大理 · 丽江｜先确认行程，再生成完整路书', icon: '🗺️', tone: 'info' },
    payload: {
      title: '云南 5 天 4 晚慢游行程',
      subtitle: '昆明进、丽江出，节奏舒缓，适合第一次去云南的情侣或朋友同行',
      templateName: '路线图攻略',
      templateId: 'tpl-route-map',
      trip: {
        destination: '云南 · 昆明 / 大理 / 丽江',
        dateRange: '2027-03-18 至 2027-03-22',
        days: 5,
        travelers: '2 人',
        budget: '人均 ¥4,500（不含往返大交通）',
        pace: '轻松慢游',
        transport: '高铁 + 包车',
        interests: ['洱海骑行', '古城人文', '雪山风光', '滇味美食'],
      },
      plan: {
        days: [
          {
            day: 1, date: '2027-03-18', city: '昆明', theme: '抵达春城 · 翠湖漫步',
            items: [
              { time: '10:30', kind: 'traffic', title: '抵达昆明长水机场', detail: '乘地铁 6 号线转 3 号线到市区，约 50 分钟；行李多可打车。' },
              { time: '12:30', kind: 'food', title: '午餐：文林街过桥米线', detail: '老字号「建新园」，人均约 ¥35。' },
              { time: '14:30', kind: 'spot', title: '翠湖公园与云南大学老校区', detail: '免费漫步，3 月可见红嘴鸥，校园里的老建筑很适合拍照。' },
              { time: '18:30', kind: 'food', title: '晚餐：南强街巷小吃', detail: '烤乳扇、豆花米线、官渡粑粑，边逛边吃。' },
              { time: '21:00', kind: 'stay', title: '入住翠湖旁酒店', detail: '步行可达夜市，第二天去昆明站约 20 分钟。' },
            ],
            tip: '第一天以适应海拔为主，别排太满；地铁末班车约 23:00。',
          },
          {
            day: 2, date: '2027-03-19', city: '昆明 → 大理', theme: '高铁去大理 · 古城慢逛',
            items: [
              { time: '08:30', kind: 'traffic', title: '昆明站 → 大理站', detail: '高铁约 2 小时 05 分，建议提前 3 天购票并选靠窗座位。' },
              { time: '11:30', kind: 'spot', title: '大理古城', detail: '复兴路 → 人民路，慢慢逛小店与扎染铺。' },
              { time: '12:30', kind: 'food', title: '午餐：再回首凉鸡米线', detail: '古城内老店，凉鸡米线配卤鸡皮很受欢迎。' },
              { time: '15:00', kind: 'spot', title: '崇圣寺三塔倒影公园', detail: '在倒影公园拍三塔全景，下午光线更柔和。' },
              { time: '18:00', kind: 'stay', title: '入住洱海西岸才村客栈', detail: '临海房看洱海日落，晚上安静。' },
            ],
            tip: '古城到才村打车约 15 分钟，晚高峰请提前出发。',
          },
          {
            day: 3, date: '2027-03-20', city: '大理 · 环洱海', theme: '洱海西线一日 · 喜洲与海舌',
            items: [
              { time: '08:30', kind: 'traffic', title: '才村租电动车 / 包车出发', detail: '环洱海西线约 40 公里，包车约 ¥350 / 天。' },
              { time: '09:30', kind: 'spot', title: '喜洲古镇', detail: '严家大院、转角楼与稻田，体验白族扎染。' },
              { time: '12:00', kind: 'food', title: '午餐：喜洲粑粑 + 白族酸辣鱼', detail: '甜咸两种粑粑各来一个，酸辣鱼两人份足够。' },
              { time: '14:00', kind: 'spot', title: '海舌生态公园', detail: '洱海边的湿地步道，尽头是伸入湖中的半岛。' },
              { time: '20:00', kind: 'show', title: '大理古城夜游', detail: '人民路街头艺人表演与灯光夜市，感受古城的夜生活。' },
              { time: '21:30', kind: 'stay', title: '返回才村客栈', detail: '夜路较暗，骑行请开灯并慢行。' },
            ],
            tip: '环洱海紫外线强，务必防晒；电动车注意电量与还车时间。',
          },
          {
            day: 4, date: '2027-03-21', city: '大理 → 丽江', theme: '高铁去丽江 · 古城与演出',
            items: [
              { time: '08:00', kind: 'traffic', title: '大理站 → 丽江站', detail: '高铁约 1 小时 22 分，到站后打车约 20 分钟到古城口。' },
              { time: '10:30', kind: 'stay', title: '入住大研古城客栈', detail: '先放行李、稍作休息，客栈可帮忙接驳行李。' },
              { time: '12:00', kind: 'food', title: '午餐：纳西烤鱼与鸡豆凉粉', detail: '古城内「88 号小吃店」，人气高建议错峰。' },
              { time: '14:00', kind: 'spot', title: '黑龙潭公园', detail: '晴天可拍玉龙雪山倒影，门票已含古城维护费。' },
              { time: '16:30', kind: 'spot', title: '束河古镇', detail: '比大研安静，适合喝茶发呆。' },
              { time: '19:30', kind: 'show', title: '《丽水金沙》民族歌舞演出', detail: '约 70 分钟，建议提前一天订票。' },
            ],
            tip: '大研古城内不能开车，行李可请客栈帮忙接驳。',
          },
          {
            day: 5, date: '2027-03-22', city: '丽江 · 玉龙雪山', theme: '雪山与蓝月谷 · 返程',
            items: [
              { time: '07:30', kind: 'traffic', title: '包车前往玉龙雪山景区', detail: '车程约 40 分钟，提前一天和司机约好出发时间。' },
              { time: '08:30', kind: 'spot', title: '玉龙雪山冰川公园大索道', detail: '上到 4506 米观景台，大索道票需提前实名预约。' },
              { time: '11:30', kind: 'spot', title: '蓝月谷', detail: '雪山融水形成的蓝色湖泊，沿栈道慢慢走。' },
              { time: '12:30', kind: 'food', title: '午餐：景区内简餐', detail: '选择不多，可自带干粮和热水。' },
              { time: '15:30', kind: 'tip', title: '伴手礼采购', detail: '嘉华鲜花饼、东巴纸笔记本，古城内多家门店可打包。' },
              { time: '17:00', kind: 'traffic', title: '返回丽江三义机场 / 丽江站', detail: '结束 5 天 4 晚行程，建议预留 2 小时到机场。' },
            ],
            tip: '大索道票需提前实名预约；海拔高，备好氧气瓶与巧克力，避免剧烈运动。',
          },
        ],
        route: [
          { name: '昆明', days: '第 1 天', note: '抵达 · 翠湖 · 滇池' },
          { name: '大理', days: '第 2-3 天', note: '洱海 · 喜洲 · 古城' },
          { name: '丽江', days: '第 4-5 天', note: '玉龙雪山 · 大研古城' },
        ],
        navigation: [
          { from: '昆明站', to: '大理站', mode: '高铁', duration: '2 小时 05 分', distance: '328 km', tip: '建议提前 3 天购票，选靠窗座位看沿途风景。' },
          { from: '大理古城', to: '喜洲古镇', mode: '自驾 / 包车', duration: '35 分钟', distance: '21 km', tip: '环洱海西线早出发，避开正午人流。' },
          { from: '大理站', to: '丽江站', mode: '高铁', duration: '1 小时 22 分', distance: '159 km', tip: '到丽江后打车约 20 分钟到古城口。' },
        ],
        practical: {
          weather: '3 月云南早晚温差大：昆明 12–23°C，丽江 5–18°C，建议叠穿并带防晒。',
          packing: ['薄羽绒或冲锋衣', 'SPF50 防晒霜与墨镜', '舒适步行鞋', '保湿护肤品', '身份证与常用药'],
          booking: ['玉龙雪山大索道需提前 1–3 天预约', '昆明→大理、大理→丽江高铁票', '洱海边的热门民宿至少提前 2 周'],
          tips: ['初到高原第一天不要剧烈运动，多喝水', '古城内石板路多，拉杆箱不如背包方便', '景区餐厅偏贵，可到古城外围本地人餐馆'],
          budgetNote: '不含往返云南的大交通；住宿按中档民宿双人间估算。',
          budget: [
            { item: '往返机票（示例）', amount: '¥1,800 / 人', note: '提前 3 周预订更划算' },
            { item: '住宿 4 晚', amount: '¥1,600 / 间', note: '大理 2 晚 + 丽江 2 晚，中档民宿' },
            { item: '城际交通', amount: '¥420 / 人', note: '昆明→大理→丽江高铁 + 市内打车' },
            { item: '门票与体验', amount: '¥560 / 人', note: '玉龙雪山套票、洱海骑行租车等' },
          ],
        },
        sources: [
          { title: '云南省文化和旅游厅 · 春季出行提示', url: 'https://example.com/yunnan/spring-tips' },
          { title: '12306 中国铁路 · 昆明—大理—丽江时刻', url: 'https://example.com/rail/yunnan' },
          { title: '玉龙雪山景区预约须知（离线摘录，无链接）' },
        ],
      },
      confirmLabel: '确认行程，生成路书',
      reviseLabel: '按意见修改行程',
      feedbackPlaceholder: '哪里需要调整？比如「第 3 天想多留半天在洱海」…',
      followUpPrompt: '我已确认行程规划，请按此计划生成路书。',
      revisePrompt: '我提交了行程规划的修改意见，请按意见调整后重新给出行程规划。',
    },
  },
  'outline-plan': {
    meta: { title: '2027 年度会务服务采购项目 · 标书大纲', subtitle: '8 章 · 合计 100 分 · 约 17,600 字｜先确认大纲，再开始编写标书', icon: '📑', tone: 'info' },
    payload: {
      title: '投标文件（技术标）编写大纲',
      subtitle: '按招标文件评分办法逐项对应，确认后按此大纲逐章编写',
      templateName: '政务会务',
      templateId: 'bid-gov',
      doc: {
        projectName: '2027 年度会务服务采购项目',
        purchaser: '杭州市西湖风景名胜区管理委员会',
        bidType: '技术标',
        bidDeadline: '2027-01-15',
        budget: '120 万元',
        bidder: '浙江远行文旅有限公司',
      },
      sections: [
        {
          id: 'ch1', title: '项目理解与总体方案',
          summary: '梳理采购需求与项目背景，提出「会务全流程管家」的总体服务思路。',
          points: ['逐条解读招标需求与评分办法，明确响应重点', '提炼西湖景区会务场景的特点与难点', '给出总体服务目标与实施路径'],
          score: 10, words: 2600, required: true,
        },
        {
          id: 'ch2', title: '会务服务流程与实施方案',
          summary: '覆盖会前筹备、会中执行、会后收尾的全流程服务方案。',
          points: ['会前：需求确认、方案报审、场地与供应商落实', '会中：签到接待、会场调度、设备与茶歇保障', '会后：资料归档、费用结算与复盘报告'],
          score: 15, words: 3400, required: true,
        },
        {
          id: 'ch3', title: '智慧会务与数字化管理',
          summary: '用数字化工具提升报名、签到、调度与数据统计效率。',
          points: ['线上报名与电子签到，实时统计到场情况', '会场大屏与议程提醒，统一调度各工作组', '会后自动生成数据看板与执行报告'],
          score: 12, words: 1800,
        },
        {
          id: 'ch4', title: '服务团队与人员配置',
          summary: '明确项目组织架构、关键岗位与人员保障机制。',
          points: ['项目经理负责制，设统筹、接待、技术、安保四个小组', '关键岗位资历与同类项目经验一览', '人员备份与高峰期增援机制'],
          score: 12, words: 2200,
        },
        {
          id: 'ch5', title: '类似业绩与履约能力',
          summary: '以同类会务项目业绩证明履约能力与服务经验。',
          points: ['近三年政府类会务项目业绩清单', '典型项目案例：规模、内容与客户评价', '资质证书、信用记录与履约保障'],
          score: 15, words: 2400, required: true,
        },
        {
          id: 'ch6', title: '质量保障与应急预案',
          summary: '建立全流程质量控制点，并针对突发情况给出预案。',
          points: ['三级质量检查与关键节点验收', '恶劣天气、设备故障、人员缺勤等应急预案', '投诉响应与整改闭环机制'],
          score: 10, words: 2100,
        },
        {
          id: 'ch7', title: '报价响应',
          summary: '按招标文件报价要求说明费用构成与合理性。',
          points: ['分项报价与总价一览', '费用构成与测算依据说明', '报价优惠与服务承诺的对应关系'],
          score: 15, words: 1600, required: true,
        },
        {
          id: 'ch8', title: '服务承诺与增值服务',
          summary: '给出可量化的服务承诺，并提出差异化增值服务。',
          points: ['响应时限、到场时限与满意度承诺', '免费增值服务：会务礼仪培训、影像记录', '服务期后的持续支持与回访安排'],
          score: 11, words: 1500,
        },
      ],
      confirmLabel: '确认大纲，开始编写标书',
      reviseLabel: '按意见调整大纲',
      feedbackPlaceholder: '希望增加/删减/调整哪些章节？…',
      followUpPrompt: '我已确认标书大纲，请开始编写标书。',
      revisePrompt: '我提交了大纲的修改意见，请按意见调整后重新给出大纲。',
    },
  },
}

// ============================================================================
// C. 任务与进度
// ============================================================================

const PREVIEW_STYLE = [
  ':root { color-scheme: light; }',
  '* { box-sizing: border-box; }',
  'body { margin: 0; padding: 32px 36px 44px; font-family: "PingFang SC", "Microsoft YaHei", system-ui, -apple-system, sans-serif; color: #1f2937; background: #ffffff; line-height: 1.75; font-size: 14px; }',
  '.doc { max-width: 760px; margin: 0 auto; }',
  '.eyebrow { display: inline-block; font-size: 12px; letter-spacing: .08em; color: #2563eb; background: #eff6ff; border-radius: 999px; padding: 4px 12px; font-weight: 600; }',
  'h1 { font-size: 28px; line-height: 1.35; margin: 16px 0 8px; color: #0f172a; letter-spacing: -.01em; }',
  '.lede { font-size: 15px; color: #475569; margin: 0 0 20px; }',
  '.meta { display: flex; flex-wrap: wrap; gap: 8px 20px; font-size: 12px; color: #64748b; padding: 12px 0; border-top: 1px solid #e2e8f0; border-bottom: 1px solid #e2e8f0; margin-bottom: 24px; }',
  'h2 { font-size: 18px; margin: 28px 0 10px; color: #0f172a; padding-left: 10px; border-left: 4px solid #2563eb; line-height: 1.4; }',
  'p { margin: 0 0 12px; }',
  'strong { color: #0f172a; }',
  '.kpis { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin: 16px 0 22px; }',
  '.kpi { background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 12px; padding: 14px 16px; }',
  '.kpi .label { font-size: 12px; color: #64748b; }',
  '.kpi .value { font-size: 24px; font-weight: 700; color: #0f172a; margin: 2px 0; letter-spacing: -.02em; }',
  '.kpi .delta { font-size: 12px; color: #16a34a; }',
  '.kpi .delta.warn { color: #b45309; }',
  'table { width: 100%; border-collapse: collapse; font-size: 13px; margin: 12px 0 18px; }',
  'th { text-align: left; background: #f1f5f9; color: #334155; font-weight: 600; padding: 9px 12px; border-bottom: 1px solid #e2e8f0; }',
  'td { padding: 9px 12px; border-bottom: 1px solid #eef2f7; }',
  'td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; }',
  '.up { color: #15803d; font-weight: 600; }',
  'ul { padding-left: 20px; margin: 0 0 14px; }',
  'li { margin-bottom: 6px; }',
  'blockquote { margin: 20px 0 0; padding: 12px 16px; background: #f8fafc; border-left: 3px solid #94a3b8; border-radius: 0 8px 8px 0; color: #475569; font-size: 13px; }',
  '.pending { border: 1px dashed #cbd5e1; border-radius: 12px; padding: 18px 20px; color: #64748b; background: #f8fafc; font-size: 13px; display: flex; gap: 10px; align-items: center; margin: 12px 0 4px; }',
  '.spinner { width: 14px; height: 14px; border-radius: 50%; border: 2px solid #bfdbfe; border-top-color: #2563eb; display: inline-block; animation: spin 1s linear infinite; flex: none; }',
  '@keyframes spin { to { transform: rotate(360deg); } }',
  '.failed { border: 1px solid #fecaca; background: #fef2f2; color: #991b1b; border-radius: 12px; padding: 16px 18px; font-size: 13px; margin: 12px 0 4px; }',
  '.footer { margin-top: 28px; padding-top: 12px; border-top: 1px solid #e2e8f0; font-size: 12px; color: #94a3b8; }',
  '@media (max-width: 560px) { body { padding: 20px 18px 28px; } .kpis { grid-template-columns: 1fr; } h1 { font-size: 22px; } }',
].join('\n')

const PREVIEW_HEAD = [
  '<!doctype html>',
  '<html lang="zh-CN">',
  '<head>',
  '<meta charset="utf-8">',
  '<meta name="viewport" content="width=device-width, initial-scale=1">',
  '<title>2026 年第四季度华东区渠道复盘</title>',
  '<style>',
  PREVIEW_STYLE,
  '</style>',
  '</head>',
  '<body>',
  '<article class="doc">',
  '<span class="eyebrow">渠道复盘 · 2026 Q4</span>',
  '<h1>2026 年第四季度<br>华东区渠道复盘</h1>',
  '<p class="lede">全渠道销售额 3,860 万元，同比增长 21.4%；小程序渠道成为增长主引擎，经销渠道库存周转需要关注。</p>',
  '<div class="meta"><span>报告日期：2026-12-27</span><span>数据口径：2026-10-01 至 2026-12-20</span><span>作者：渠道分析助手</span></div>',
  '<h2>执行摘要</h2>',
  '<p>本季度华东区全渠道销售额 <strong>3,860 万元</strong>，同比增长 <strong>21.4%</strong>，完成季度目标的 108%。增长主要来自小程序会员复购与线下门店的节日礼盒组合，经销渠道整体保持平稳。</p>',
  '<div class="kpis">',
  '<div class="kpi"><div class="label">全渠道销售额</div><div class="value">3,860 万元</div><div class="delta">同比增长 21.4%</div></div>',
  '<div class="kpi"><div class="label">小程序渠道增速</div><div class="value">23.4%</div><div class="delta">环比提升 4.8 个百分点</div></div>',
  '<div class="kpi"><div class="label">经销库存周转</div><div class="value">48 天</div><div class="delta warn">同比增加 3 天</div></div>',
  '</div>',
  '<h2>区域销售表现</h2>',
  '<p>上海、浙江、江苏三地合计贡献全渠道销售额的 70.6%。其中上海静安旗舰店单店销售额 486.2 万元，目标达成率 112%，为表现最好的门店。</p>',
  '<table>',
  '<thead><tr><th>门店</th><th>区域</th><th class="num">销售额（万元）</th><th class="num">同比增长</th><th class="num">目标达成率</th></tr></thead>',
  '<tbody>',
  '<tr><td>上海静安旗舰店</td><td>上海</td><td class="num">486.2</td><td class="num up">+18.6%</td><td class="num">112%</td></tr>',
  '<tr><td>杭州湖滨店</td><td>浙江</td><td class="num">362.5</td><td class="num up">+24.1%</td><td class="num">109%</td></tr>',
  '<tr><td>南京新街口店</td><td>江苏</td><td class="num">318.7</td><td class="num up">+9.8%</td><td class="num">97%</td></tr>',
  '<tr><td>苏州观前店</td><td>江苏</td><td class="num">286.4</td><td class="num up">+15.2%</td><td class="num">104%</td></tr>',
  '<tr><td>宁波天一店</td><td>浙江</td><td class="num">254.9</td><td class="num up">+6.4%</td><td class="num">92%</td></tr>',
  '</tbody>',
  '</table>',
  '<h2>渠道增长来源</h2>',
  '<p>小程序渠道本季度销售额 1,286 万元，同比增长 23.4%，增长主要来自会员复购与节日礼盒；直营门店销售额 1,920 万元，同比增长 12.8%；经销渠道销售额 654 万元，同比增长 4.1%。</p>',
  '<ul>',
  '<li><strong>会员复购</strong>：复购会员数同比增长 18.2%，贡献小程序渠道增量的 64%。</li>',
  '<li><strong>节日礼盒</strong>：礼盒类商品销售额 412 万元，客单价提升至 268 元。</li>',
  '<li><strong>经销渠道</strong>：库存周转天数升至 48 天，6 家门店超过 45 天，需要关注。</li>',
  '</ul>',
].join('\n')

const PREVIEW_TAIL_DONE = [
  '<h2>行动建议</h2>',
  '<ul>',
  '<li>把「会员复购」列为小程序渠道第一优先级，围绕双旦、春节设计两档复购活动。</li>',
  '<li>对库存周转超过 45 天的 6 家经销门店做一次专项盘点，两周内给出去化方案。</li>',
  '<li>统一周报与财务月报口径为含税销售额，由数据平台在每周一自动生成。</li>',
  '</ul>',
  '<h2>风险与数据口径</h2>',
  '<p>本报告销售额均为含税金额，统计区间为 2026-10-01 至 2026-12-20，已剔除退货与取消订单。经销库存周转来自经销商周度上报，存在 1–3 天的口径差异。</p>',
  '<blockquote>风险提示：经销渠道库存数据样本为 6 家门店，结论仅作定性参考；对外发布前请结合财务月报复核。</blockquote>',
  '<h2>附录：门店明细</h2>',
  '<table>',
  '<thead><tr><th>门店</th><th>区域</th><th class="num">销售额（万元）</th><th class="num">目标达成率</th></tr></thead>',
  '<tbody>',
  '<tr><td>上海静安旗舰店</td><td>上海</td><td class="num">486.2</td><td class="num">112%</td></tr>',
  '<tr><td>杭州湖滨店</td><td>浙江</td><td class="num">362.5</td><td class="num">109%</td></tr>',
  '<tr><td>南京新街口店</td><td>江苏</td><td class="num">318.7</td><td class="num">97%</td></tr>',
  '<tr><td>苏州观前店</td><td>江苏</td><td class="num">286.4</td><td class="num">104%</td></tr>',
  '<tr><td>宁波天一店</td><td>浙江</td><td class="num">254.9</td><td class="num">92%</td></tr>',
  '</tbody>',
  '</table>',
].join('\n')

const PREVIEW_TAIL_RUNNING = [
  '<h2>行动建议</h2>',
  '<div class="pending"><span class="spinner"></span><span>正在生成第 4 节「行动建议」，已完成 3 / 6 个章节…</span></div>',
].join('\n')

const PREVIEW_TAIL_FAILED = [
  '<h2>行动建议</h2>',
  '<div class="failed"><strong>第 4 节生成中断：</strong>模型服务响应超时，已完成的前 3 个章节已保留。请重试生成剩余内容。</div>',
].join('\n')

const PREVIEW_FOOT = [
  '<div class="footer">本报告由 MOVO 渠道分析助手生成，数据引用已标注来源，请在对外发布前人工复核。</div>',
  '</article>',
  '</body>',
  '</html>',
].join('\n')

function previewHtml(mode: 'running' | 'done' | 'failed'): string {
  const tail = mode === 'done' ? PREVIEW_TAIL_DONE : mode === 'failed' ? PREVIEW_TAIL_FAILED : PREVIEW_TAIL_RUNNING
  return [PREVIEW_HEAD, tail, PREVIEW_FOOT].join('\n')
}

const TASK_BASES: Record<string, ExampleBase> = {
  task: {
    meta: { title: '华东区渠道复盘报告', subtitle: '数据截至 2026-12-20 · 渠道分析助手', icon: '📈', tone: 'info' },
    payload: {
      percent: 47,
      stage: '正在撰写第 4 节「行动建议」',
      detail: '已完成数据清洗与区域拆分，正在汇总下季度行动项。',
      elapsedSeconds: 86,
      sections: [
        { id: 's1', title: '执行摘要', status: 'done', note: '已完成 2 轮校验' },
        { id: 's2', title: '区域销售表现', status: 'done', note: '覆盖 32 家门店' },
        { id: 's3', title: '渠道增长来源', status: 'done', note: '含小程序同比拆分' },
        { id: 's4', title: '行动建议', status: 'running', note: '正在生成 5 条可执行建议' },
        { id: 's5', title: '风险与数据口径', status: 'pending', note: '等待数据核对' },
        { id: 's6', title: '附录：门店明细', status: 'pending' },
      ],
    },
  },
  subtasks: {
    meta: { title: '渠道复盘子任务', subtitle: '3 个分组 · 8 项子任务', icon: '🧱', tone: 'info' },
    payload: {
      groups: [{ id: 'data', title: '数据准备' }, { id: 'analysis', title: '分析建模' }, { id: 'writing', title: '报告撰写' }],
      items: [
        { id: 't1', title: '拉取 32 家门店销售明细', status: 'done', detail: '共 18,420 条记录', group: 'data' },
        { id: 't2', title: '清洗退货与取消订单', status: 'done', detail: '剔除 326 条异常记录', group: 'data' },
        { id: 't3', title: '对齐财务月报口径', status: 'done', detail: '统一为含税销售额', group: 'data' },
        { id: 't4', title: '按渠道拆分同比增速', status: 'running', detail: '正在计算经销渠道同比', group: 'analysis' },
        { id: 't5', title: '识别库存积压门店', status: 'pending', group: 'analysis' },
        { id: 't6', title: '生成区域热力图', status: 'pending', group: 'analysis' },
        { id: 't7', title: '撰写执行摘要与行动建议', status: 'pending', group: 'writing' },
        { id: 't8', title: '汇总附录数据表', status: 'pending', group: 'writing' },
      ],
    },
  },
  stages: {
    meta: { title: '报告生成阶段', subtitle: '5 个阶段 · 已用时 2 分 2 秒', icon: '🪜', tone: 'info' },
    payload: {
      stages: [
        { id: 'st1', title: '需求澄清', status: 'done', durationMs: 12000, note: '确认华东区范围与口径' },
        { id: 'st2', title: '数据拉取与清洗', status: 'done', durationMs: 48000, note: '32 家门店、18,420 条记录' },
        { id: 'st3', title: '渠道对比分析', status: 'running', durationMs: 62000, note: '正在计算经销渠道同比' },
        { id: 'st4', title: '生成报告', status: 'pending', note: '等待分析完成' },
        { id: 'st5', title: '质检与交付', status: 'pending', note: '核对数据口径与引用来源' },
      ],
    },
  },
  'live-preview': {
    meta: { title: '华东区渠道复盘报告', subtitle: '流式预览 · 已完成 3 / 6 个章节', icon: '📖', tone: 'info' },
    payload: {
      html: previewHtml('running'),
      summary: '全渠道销售额 3,860 万元，同比增长 21.4%；小程序渠道是增长主引擎，经销渠道库存周转需要关注。',
      sections: [
        { id: 'lp1', title: '执行摘要', status: 'done', note: '含 3 项核心指标' },
        { id: 'lp2', title: '区域销售表现', status: 'done', note: '含 5 家重点门店' },
        { id: 'lp3', title: '渠道增长来源', status: 'done', note: '含小程序同比拆分' },
        { id: 'lp4', title: '行动建议', status: 'running', note: '正在生成 3 条可执行建议' },
        { id: 'lp5', title: '风险与数据口径', status: 'pending', note: '等待生成' },
        { id: 'lp6', title: '附录：门店明细', status: 'pending', note: '等待生成' },
      ],
      open: true,
    },
  },
  'partial-failure': {
    meta: { title: '数据源接入部分失败', subtitle: '3 个数据源已接入，1 个失败', icon: '⚠️', tone: 'warning' },
    payload: {
      message: '已生成报告主体，但「经销库存」数据源接入失败，相关结论暂未包含。',
      items: [
        { id: 'src_store', title: '直营门店销售明细', status: 'done' },
        { id: 'src_mini', title: '小程序渠道订单', status: 'done' },
        { id: 'src_fin', title: '财务月报口径', status: 'done' },
        { id: 'src_dealer', title: '经销库存与周转', status: 'failed', error: '数据源连接超时（30s）' },
      ],
      retryable: true,
      retryPrompt: '请重试接入经销库存数据源，并把结果补充到渠道复盘报告中。',
    },
  },
  deliverables: {
    meta: { title: '交付物清单', subtitle: '华东区渠道复盘 · 共 3 项', icon: '📦', tone: 'info' },
    payload: {
      items: [
        { artifactId: ARTIFACT_ID, title: '华东区渠道复盘报告', kind: 'report', version: 2, state: 'done', summary: '含执行摘要、区域表现、增长来源与行动建议。', formats: ['html', 'pdf', 'docx'] },
        { artifactId: 'art_demo_002', title: '区域销售明细表', kind: 'spreadsheet', version: 1, state: 'done', summary: '32 家门店 × 5 个渠道的月度销售与同比明细。', formats: ['xlsx', 'csv'] },
        { artifactId: 'art_demo_003', title: '渠道对比图表集', kind: 'chart', version: 1, state: 'running', summary: '正在渲染 4 张对比图表。', formats: ['png'] },
      ],
    },
  },
  receipt: {
    meta: { title: '渠道周报已生成', subtitle: '任务完成回执', icon: '🧾', tone: 'positive' },
    payload: {
      summary: '已生成《2026 年第 51 周渠道周报》，并同步至渠道周会资料库。',
      fields: [
        { label: '报告周期', value: '2026-12-15 至 2026-12-21' },
        { label: '覆盖门店', value: '32 家直营门店' },
        { label: '数据来源', value: '渠道销售日报、小程序订单、财务月报' },
        { label: '负责人', value: '陈晨 · 市场部' },
      ],
      at: '2026-12-27T09:20:00Z',
      ok: true,
    },
  },
}

// ============================================================================
// D. 制品工作台
// ============================================================================

const ARTIFACT_BASES: Record<string, ExampleBase> = {
  artifact: {
    meta: { title: '华东区渠道复盘报告', subtitle: '草稿 · v2 · 可编辑 HTML 文档', icon: '📄', tone: 'info' },
    payload: {
      artifactId: ARTIFACT_ID,
      title: '2026Q4 华东区渠道复盘报告',
      kind: 'html',
      version: 2,
      summary: '基于 32 家门店与 5 个线上渠道的销售数据，复盘四季度增长来源与待改进环节。',
      author: '渠道分析助手',
    },
    actions: [
      { key: 'open_artifact', label: '打开文档', style: 'primary', kind: 'open_artifact', artifactId: ARTIFACT_ID, version: 2 },
    ],
  },
  'artifact-editor': {
    meta: { title: '编辑渠道复盘报告', subtitle: '草稿 · v2 · 编辑模式', icon: '✏️', tone: 'info' },
    payload: { artifactId: ARTIFACT_ID, version: 2, mode: 'edit' },
    actions: [
      { key: 'open_artifact', label: '打开编辑器', style: 'primary', kind: 'open_artifact', artifactId: ARTIFACT_ID, version: 2 },
    ],
  },
  comments: {
    meta: { title: '文档评论', subtitle: 'v2 · 2 条待处理 / 共 4 条', icon: '💬', tone: 'info' },
    payload: {
      artifactId: ARTIFACT_ID,
      version: 2,
      items: [
        { id: 'c1', anchor: '第 2 节 · 增长来源', text: '这里能否补充小程序渠道的同比数据？', author: '王敏（市场部）', createdAt: '2026-12-27T08:12:00Z', status: 'open' },
        { id: 'c2', anchor: '第 3 节 · 门店表现', text: '门店口径建议与财务月报保持一致。', author: '李强（财务部）', createdAt: '2026-12-27T07:45:00Z', status: 'open' },
        { id: 'c3', anchor: '执行摘要', text: '已补充同比数据并说明口径。', author: '渠道分析助手', createdAt: '2026-12-26T10:30:00Z', status: 'resolved' },
        { id: 'c4', anchor: '第 4 节 · 行动建议', text: '建议把「会员复购」列为下季度重点。', author: '周婷（运营部）', createdAt: '2026-12-26T09:05:00Z', status: 'resolved' },
      ],
      unresolved: 2,
    },
  },
  versions: {
    meta: { title: '版本历史', subtitle: '当前 v2 · 对比 v1 → v2', icon: '🕘', tone: 'info' },
    payload: {
      artifactId: ARTIFACT_ID,
      currentVersion: 2,
      items: [
        { version: 2, author: '渠道分析助手', summary: '补充小程序渠道同比数据，统一门店口径', createdAt: '2026-12-27T08:30:00Z', current: true },
        { version: 1, author: '渠道分析助手', summary: '初稿：四季度渠道复盘', createdAt: '2026-12-26T09:00:00Z' },
      ],
      diff: {
        from: 1,
        to: 2,
        before: [
          '## 渠道增长来源',
          '小程序渠道销售额 1,280 万元，同比增长 18.6%。',
          '门店口径暂按渠道日报统计。',
        ].join('\n'),
        after: [
          '## 渠道增长来源',
          '小程序渠道销售额 1,286 万元，同比增长 23.4%；增长主要来自会员复购与节日礼盒。',
          '门店口径已与财务月报对齐，统一使用含税销售额。',
        ].join('\n'),
      },
    },
  },
  'revision-request': {
    meta: { title: 'AI 修订请求', subtitle: 'v2 → 等待提交', icon: '🔄', tone: 'info' },
    payload: {
      artifactId: ARTIFACT_ID,
      fromVersion: 2,
      note: '请补充小程序渠道的同比数据，并把门店口径与财务月报对齐。',
      status: 'pending',
      commentCount: 3,
    },
  },
  'export-menu': {
    meta: { title: '导出报告', subtitle: '2026Q4 华东区渠道复盘报告 · v2', icon: '📤', tone: 'info' },
    payload: {
      artifactId: ARTIFACT_ID,
      version: 2,
      formats: ['html', 'md', 'docx', 'pdf'],
      note: '导出保留目录、表格与数据来源；PDF 适合对外发送，HTML 适合二次编辑。',
    },
  },
}

// ============================================================================
// E. 操作卡
// ============================================================================

const ACTION_BASES: Record<string, ExampleBase> = {
  'action-entry': {
    meta: { title: '渠道周报助手', subtitle: '选择范围，一键生成周报', icon: '⚡', tone: 'info' },
    payload: {
      icon: '📊',
      ctaLabel: '生成渠道周报',
      badge: '推荐',
      panel: {
        kind: 'form',
        title: '生成渠道周报',
        subtitle: '选择统计范围与输出偏好，提交后约 1 分钟生成',
        payload: {
          fields: [
            { name: 'reportType', label: '周报类型', type: 'select', required: true, default: 'weekly', options: [{ value: 'weekly', label: '销售周报' }, { value: 'inventory', label: '库存周报' }, { value: 'promotion', label: '活动效果周报' }] },
            { name: 'region', label: '统计区域', type: 'select', required: true, default: 'east', options: [{ value: 'east', label: '华东' }, { value: 'south', label: '华南' }, { value: 'north', label: '华北' }, { value: 'all', label: '全国' }] },
            { name: 'startDate', label: '开始日期', type: 'date', required: true, default: '2026-12-15' },
            { name: 'endDate', label: '结束日期', type: 'date', required: true, default: '2026-12-21' },
            { name: 'includeOnline', label: '包含线上渠道', type: 'checkbox', default: true },
            { name: 'note', label: '补充关注点', type: 'textarea', placeholder: '例如：重点看小程序会员复购与经销库存周转' },
          ],
          submitLabel: '开始生成',
          note: '生成完成后会在对话中返回报告入口，你可以继续追问或导出。',
        },
      },
    },
  },
  'action-panel': {
    meta: { title: '新建渠道合作申请', subtitle: '填写申请信息，提交后进入审批流程', icon: '🧾', tone: 'info' },
    payload: {
      panelKind: 'form',
      title: '新建渠道合作申请',
      subtitle: '提交后由市场部负责人审批，审批结果将回传对话',
      payload: {
        fields: [
          { name: 'applicant', label: '申请人', type: 'text', required: true, default: '陈晨', placeholder: '填写姓名' },
          { name: 'partner', label: '合作方名称', type: 'text', required: true, placeholder: '例如：杭州悦享生活有限公司' },
          { name: 'amount', label: '合作金额（元）', type: 'number', required: true, default: 120000, placeholder: '不含税金额' },
          { name: 'startDate', label: '合作开始日期', type: 'date', required: true, default: '2027-01-01' },
          { name: 'type', label: '合作类型', type: 'select', required: true, default: 'promotion', options: [{ value: 'promotion', label: '联合促销' }, { value: 'channel', label: '渠道分销' }, { value: 'member', label: '会员权益互通' }] },
          { name: 'reason', label: '申请理由', type: 'textarea', required: true, default: '双旦会员焕新活动投放，预计带来 2.5 万新客。', placeholder: '说明合作背景、预期收益与风险控制措施' },
          { name: 'agree', label: '我确认以上信息真实完整', type: 'checkbox', required: true, default: true },
        ],
        submitLabel: '提交申请',
        note: '提交后可在「我的申请」中查看审批进度。',
      },
    },
  },
  suggestions: {
    meta: { title: '下一步可以这样问', subtitle: '点击即可发送', icon: '✨', tone: 'neutral' },
    payload: {
      items: [
        { label: '按区域拆分销售', prompt: '请按区域拆分华东区 11 月渠道销售额，找出增长最快的区域。', icon: '🗺️' },
        { label: '排查下滑门店', prompt: '对比各门店环比数据，列出下滑超过 15% 的门店并分析可能原因。', icon: '🔍' },
        { label: '生成渠道周报', prompt: '帮我生成一份 2026 年第 51 周的渠道周报。', icon: '📝' },
        { label: '对比竞品策略', prompt: '对比我们与主要竞品在会员运营上的策略差异。', icon: '⚖️' },
      ],
    },
  },
  'result-receipt': {
    meta: { title: '活动申请已提交', subtitle: '审批单号 AP-2026-1227-018', icon: '✅', tone: 'positive' },
    payload: {
      ok: true,
      title: '活动申请已提交',
      message: '「双旦焕新季」活动申请已进入审批流程，预计 1 个工作日内完成审批。',
      fields: [
        { label: '审批单号', value: 'AP-2026-1227-018' },
        { label: '活动预算', value: '50 万元' },
        { label: '活动周期', value: '2026-12-20 至 2027-01-05' },
        { label: '当前审批人', value: '市场部负责人 · 王敏' },
      ],
      at: '2026-12-27T09:20:00Z',
    },
  },
  wizard: {
    meta: { title: '创建活动审批', subtitle: '共 3 步 · 预计 2 分钟', icon: '🧭', tone: 'info' },
    payload: {
      steps: [
        {
          id: 'basic',
          title: '基本信息',
          description: '告诉我们活动名称与核心目标',
          fields: [
            { name: 'campaignName', label: '活动名称', type: 'text', required: true, default: '双旦焕新季', placeholder: '例：双旦焕新季' },
            { name: 'goal', label: '核心目标', type: 'select', required: true, default: 'member_repeat', options: [{ value: 'member_repeat', label: '提升会员复购' }, { value: 'new_customer', label: '拉新获客' }, { value: 'clear_stock', label: '库存去化' }] },
          ],
        },
        {
          id: 'budget',
          title: '预算与排期',
          description: '设定投放预算与活动周期',
          fields: [
            { name: 'budget', label: '预算（万元）', type: 'number', required: true, default: 50 },
            { name: 'startDate', label: '开始日期', type: 'date', required: true, default: '2026-12-20' },
            { name: 'endDate', label: '结束日期', type: 'date', required: true, default: '2027-01-05' },
          ],
        },
        {
          id: 'confirm',
          title: '确认并提交',
          description: '核对信息后提交，审批结果将回传对话',
          fields: [
            { name: 'remark', label: '给审批人的备注', type: 'textarea', default: '已与财务确认预算，请优先审批。', placeholder: '补充需要审批人关注的信息' },
          ],
        },
      ],
      submitLabel: '提交活动审批',
      followUpPrompt: '活动审批已提交，请告诉我审批进度。',
    },
  },
  'link-card': {
    meta: { title: '参考报告', subtitle: '国家统计局 · 2026 年 11 月社零数据', icon: '🔗', tone: 'info' },
    payload: {
      title: '2026 年 11 月社会消费品零售总额数据发布',
      subtitle: '国家统计局：11 月社零总额同比增长 4.8%，线上零售增速快于线下。',
      url: 'https://www.stats.gov.cn/sj/zxfb/',
      domain: 'www.stats.gov.cn',
    },
  },
}

// ============================================================================
// F. 系统与引用
// ============================================================================

const SYSTEM_BASES: Record<string, ExampleBase> = {
  error: {
    meta: { title: '数据获取失败', subtitle: '错误码 UPSTREAM_TIMEOUT', icon: '⚠️', tone: 'critical' },
    payload: {
      message: '获取华东区门店销售数据超时，本次分析未能完成。',
      code: 'UPSTREAM_TIMEOUT',
      retryable: true,
      detail: '上游数据服务在 30 秒内未响应。你可以稍后重试，或缩小查询范围后重试。',
      suggestions: ['只查询直营门店', '改用最近 7 天数据', '联系数据管理员'],
      retryPrompt: '请重试生成华东区渠道周报，这次只查询直营门店。',
    },
  },
  quota: {
    meta: { title: 'AI 分析额度提醒', subtitle: '每日 00:00 重置', icon: '🎫', tone: 'warning' },
    payload: {
      message: '今日 AI 深度分析额度即将用完，仅剩 3 次。',
      remaining: 3,
      limit: 50,
      resetAt: '2026-12-28T00:00:00+08:00',
      actionLabel: '升级套餐',
      actionPrompt: '查看我的套餐与额度，了解如何升级到团队版。',
    },
  },
  running: {
    meta: { title: '正在分析渠道数据', subtitle: '预计还需约 1 分钟', icon: '⏳', tone: 'info' },
    payload: {
      stage: '正在检索 12 个数据源',
      detail: '已完成 8 / 12 个数据源的核对，正在比对门店口径…',
      elapsedSeconds: 42,
      cancellable: true,
    },
  },
  'tool-trace': {
    meta: { title: '工具调用轨迹', subtitle: '3 个步骤 · 已用时 4.6 秒', icon: '🛠️', tone: 'neutral' },
    payload: {
      items: [
        { name: 'search_knowledge', label: '检索内部知识库', status: 'done', durationMs: 820, summary: '命中 6 篇相关文档' },
        { name: 'query_sales', label: '查询销售数据', status: 'done', durationMs: 1540, summary: '返回 32 家门店的月度销售数据' },
        { name: 'run_analysis', label: '生成渠道对比', status: 'running', durationMs: 2300, summary: '正在计算同比增速与目标达成率…' },
      ],
    },
  },
  resume: {
    meta: { title: '任务中断恢复', subtitle: '已保存已完成的 3 个步骤', icon: '▶️', tone: 'warning' },
    payload: {
      message: '上次的渠道分析任务在「渠道对比」步骤中断，已保存已完成的 3 个步骤。',
      state: 'resumable',
      detail: '中断原因：网络连接中断（2026-12-27 16:42）。点击「继续执行」将从断点恢复，无需重新开始。',
      actionLabel: '继续执行',
      followUpPrompt: '继续上次中断的华东区渠道分析任务。',
    },
  },
  empty: {
    meta: { title: '开始一次渠道分析', subtitle: '试试这些示例问题', icon: '✨', tone: 'neutral' },
    payload: {
      title: '还没有渠道分析记录',
      description: '你可以让我从销售数据中找出增长机会，或从这些示例问题开始：',
      examples: [
        { label: '区域增长概览', prompt: '分析华东区各渠道 11 月销售表现，找出增长最快的区域。' },
        { label: '门店异常排查', prompt: '对比各门店环比数据，列出下滑超过 15% 的门店并分析可能原因。' },
        { label: '生成渠道周报', prompt: '帮我生成一份 2026 年第 51 周渠道周报。' },
      ],
    },
  },
  citations: {
    meta: { title: '引用来源', subtitle: '共 4 条 · 2 条高可信', icon: '📚', tone: 'neutral' },
    payload: {
      items: [
        { id: 'c1', title: '2026 年 11 月社会消费品零售总额数据', url: 'https://www.stats.gov.cn/sj/zxfb/', publisher: '国家统计局', date: '2026-12-15', note: '口径：全国社会消费品零售总额，用于校验行业同比增速。', credibility: 'high' },
        { id: 'c2', title: '2026Q4 华东区渠道销售日报（内部）', publisher: 'MOVO 数据平台', date: '2026-12-21', note: '口径：含税销售额，已剔除退货与取消订单；覆盖 32 家直营门店。', credibility: 'high' },
        { id: 'c3', title: '2026 零售渠道数字化趋势研究摘要', publisher: '市场研究部', date: '2026-11-02', note: '用于参考行业线上化率，非公司经营数据。', credibility: 'medium' },
        { id: 'c4', title: '渠道经销商库存周转调研纪要', publisher: '运营部访谈记录', date: '2026-12-05', note: '样本为 6 家经销门店，结论仅作定性参考。', credibility: 'low' },
      ],
    },
  },
  'ai-label': {
    meta: { title: 'AI 生成标识', subtitle: 'AI 辅助生成 · 请核对后使用', icon: '✦', tone: 'neutral' },
    payload: {
      text: '本报告由 AI 辅助生成，数据引用已标注来源，请在对外发布前人工复核。',
      model: 'DeepSeek V4',
      generatedAt: '2026-12-27T09:20:00Z',
      notice: 'AI 生成内容可能存在偏差，重要决策请结合原始数据。',
    },
  },
}

const BASES: Record<string, ExampleBase> = {
  ...CONTENT_BASES,
  ...INTERACTION_BASES,
  ...TASK_BASES,
  ...ARTIFACT_BASES,
  ...ACTION_BASES,
  ...SYSTEM_BASES,
}

// ============================================================================
// 状态适配
// ============================================================================

const INTERACTION_TYPES = new Set(['confirm', 'choice', 'clarify', 'form', 'slots', 'auth', 'feedback'])
const PANEL_TYPES = new Set(['action-entry', 'action-panel', 'wizard'])

/** 交互提交后服务端记录的 response.values（与各组件实际 emit 的形状一致）。 */
const SUBMITTED_VALUES: Record<string, Record<string, any>> = {
  confirm: { decision: 'confirm', reason: '预算与排期已确认，可以发布。' },
  choice: { selected: 'wechat' },
  clarify: { answers: { market: ['east', 'south'], budget: '30_50', launch: 'dec20', goal: '提升会员复购率 15%，并带动礼盒销量。' } },
  form: { values: { campaign: '双旦焕新季', budget: 50, launchDate: '2026-12-20', channel: 'wechat', notes: '重点面向华东区会员复购人群，搭配节日礼盒。', agree: true } },
  slots: { values: { destination: '成都', days: '4', travelers: '2', budget: '3000-5000', preference: '美食与亲子体验' } },
  auth: { decision: 'authorize' },
  feedback: { rating: 'up' },
  'action-entry': { values: { values: { reportType: 'weekly', region: 'east', startDate: '2026-12-15', endDate: '2026-12-21', includeOnline: true, note: '重点看小程序会员复购与经销库存周转。' } } },
  'action-panel': { values: { values: { applicant: '陈晨', partner: '杭州悦享生活有限公司', amount: 120000, startDate: '2027-01-01', type: 'promotion', reason: '双旦会员焕新活动投放，预计带来 2.5 万新客。', agree: true } } },
  wizard: { values: { values: { campaignName: '双旦焕新季', goal: 'member_repeat', budget: 50, startDate: '2026-12-20', endDate: '2027-01-05', remark: '已与财务确认预算，请优先审批。' } } },
}

const SUBMITTED_ACTION_KEYS: Record<string, string> = {
  confirm: 'confirm',
  choice: 'submit',
  clarify: 'submit',
  form: 'submit',
  slots: 'submit',
  auth: 'authorize',
  feedback: 'feedback',
  'action-entry': 'submit',
  'action-panel': 'submit',
  wizard: 'submit',
}

const SUBMITTED_SUBTITLES: Record<string, string> = {
  confirm: '已提交 · 确认发布',
  choice: '已提交 · 已选择微信小程序',
  clarify: '已提交 · 4 个问题已回答',
  form: '已提交 · 活动简报',
  slots: '已提交 · 行程信息已补齐',
  auth: '已提交 · 已授权访问飞书日历',
  feedback: '已提交 · 感谢你的反馈',
  'action-entry': '已提交 · 生成渠道周报',
  'action-panel': '已提交 · 等待审批',
  wizard: '已提交 · 等待审批',
}

const STATE_SUBTITLES: Record<string, string> = {
  expired: '已过期 · 请重新发起',
  cancelled: '已取消',
  failed: '提交失败 · 请稍后重试',
}

/** config-drawer 提交后的 response.values（与 ConfigDrawer emit 的形状一致）。 */
const CONFIG_DRAWER_SUBMITTED_VALUES: Record<string, any> = {
  templateId: 'tpl-aurora',
  options: { ratio: '3:4', resolution: '1k', count: '1' },
  fields: {
    title: '云南大理丽江 5 天 4 晚慢游之旅',
    destination: '云南·大理·丽江',
    date: '2027-03-18',
    days: 5,
    price: '¥3,680 起 / 人',
    highlights: '洱海骑行与日落咖啡\n玉龙雪山冰川公园\n丽江古城纳西风情',
    audience: '情侣、朋友与亲子家庭',
  },
}

function adaptConfigDrawer(state: string, draft: ExampleDraft): void {
  if (state === 'pending') return
  if (state === 'expired' || state === 'cancelled') {
    draft.meta.subtitle = state === 'expired' ? '已过期 · 请重新发起配置' : '已取消 · 配置未提交'
    draft.meta.tone = state === 'expired' ? 'warning' : 'neutral'
    return
  }
  // submitted / running / done / failed are all post-submit states: keep the recorded response
  // so the drawer can show the read-only summary (and the generation status on top).
  draft.response = { actionKey: 'submit', values: clone(CONFIG_DRAWER_SUBMITTED_VALUES), submittedAt: STAMP }
  if (state === 'submitted') {
    draft.meta.subtitle = '已提交 · 等待 Agent 生成海报'
    draft.meta.tone = 'positive'
  } else if (state === 'running') {
    draft.meta.subtitle = 'Agent 正在生成海报…'
    draft.meta.tone = 'info'
  } else if (state === 'done') {
    draft.meta.subtitle = '海报已生成'
    draft.meta.tone = 'positive'
  } else if (state === 'failed') {
    draft.meta.subtitle = '生成失败 · 请稍后重试'
    draft.meta.tone = 'critical'
  }
}

/** itinerary-plan 的额外变体：buildBlockExample('itinerary-plan', 'revise' | 'submitted-revise')。 */
function isItineraryReviseVariant(type: string, state?: string): boolean {
  return type === 'itinerary-plan' && (state === 'revise' || state === 'submitted-revise')
}

/** outline-plan 的额外变体：buildBlockExample('outline-plan', 'revise' | 'submitted-revise')。 */
function isOutlineReviseVariant(type: string, state?: string): boolean {
  return type === 'outline-plan' && (state === 'revise' || state === 'submitted-revise')
}

function adaptOutlinePlan(state: string, draft: ExampleDraft, variant = ''): void {
  const p = draft.payload
  if (variant === 'revise') {
    // 已提交修改意见：state 仍是 submitted，response.actionKey = 'revise'，并展示 Agent 调整后的 revisionNote。
    p.revisionNote = '第 2 章补充会前踩点与彩排安排；第 4 章增加一名持证会务礼仪督导；第 8 章删去与评分无关的培训承诺。'
    draft.response = {
      actionKey: 'revise',
      values: { feedback: '第 2 章补充会前踩点和彩排安排，第 4 章加一名会务礼仪督导，第 8 章的培训承诺删掉。' },
      submittedAt: STAMP,
    }
    draft.meta.subtitle = '已提交修改意见 · Agent 正在调整大纲'
    draft.meta.tone = 'info'
    return
  }
  if (state === 'pending') return
  if (state === 'expired' || state === 'cancelled') {
    draft.meta.subtitle = state === 'expired' ? '已过期 · 请让 Agent 重新生成标书大纲' : '已取消 · 大纲尚未确认'
    draft.meta.tone = state === 'expired' ? 'warning' : 'neutral'
    return
  }
  // submitted / running / done / failed 都是确认后的状态：保留 confirm 回执，显示标书编写进度。
  draft.response = { actionKey: 'confirm', values: { decision: 'confirm' }, submittedAt: STAMP }
  if (state === 'submitted') {
    draft.meta.subtitle = '已确认大纲 · 正在编写标书'
    draft.meta.tone = 'positive'
  } else if (state === 'running') {
    draft.meta.subtitle = 'Agent 正在按大纲编写标书…'
    draft.meta.tone = 'info'
  } else if (state === 'done') {
    draft.meta.subtitle = '标书已生成 · 已完成'
    draft.meta.tone = 'positive'
  } else if (state === 'failed') {
    draft.meta.subtitle = '标书编写失败 · 请稍后重试'
    draft.meta.tone = 'critical'
  }
}

function adaptItineraryPlan(state: string, draft: ExampleDraft, variant = ''): void {
  const p = draft.payload
  if (variant === 'revise') {
    // 已提交修改意见：state 仍是 submitted，response.actionKey = 'revise'，并展示 Agent 调整后的 revisionNote。
    p.revisionNote = '第 3 天改为环洱海慢游，少安排一个购物点，并补充一家适合带孩子吃的餐厅。'
    draft.response = {
      actionKey: 'revise',
      values: { feedback: '第 3 天想多留半天在洱海，少安排购物点，再加一家适合带孩子吃的餐厅。' },
      submittedAt: STAMP,
    }
    draft.meta.subtitle = '已提交修改意见 · Agent 正在调整行程'
    draft.meta.tone = 'info'
    return
  }
  if (state === 'pending') return
  if (state === 'expired' || state === 'cancelled') {
    draft.meta.subtitle = state === 'expired' ? '已过期 · 请让 Agent 重新生成行程规划' : '已取消 · 行程规划未提交'
    draft.meta.tone = state === 'expired' ? 'warning' : 'neutral'
    return
  }
  // submitted / running / done / failed 都是确认后的状态：保留 confirm 回执，显示路书生成进度。
  draft.response = { actionKey: 'confirm', values: { decision: 'confirm' }, submittedAt: STAMP }
  if (state === 'submitted') {
    draft.meta.subtitle = '已确认行程 · 正在生成路书'
    draft.meta.tone = 'positive'
  } else if (state === 'running') {
    draft.meta.subtitle = 'Agent 正在生成路书…'
    draft.meta.tone = 'info'
  } else if (state === 'done') {
    draft.meta.subtitle = '路书已生成 · 已完成'
    draft.meta.tone = 'positive'
  } else if (state === 'failed') {
    draft.meta.subtitle = '路书生成失败 · 请稍后重试'
    draft.meta.tone = 'critical'
  }
}

function adaptInteraction(type: string, state: string, draft: ExampleDraft): void {
  if (state === 'submitted' || (type === 'wizard' && state === 'done')) {
    draft.response = { actionKey: SUBMITTED_ACTION_KEYS[type] || 'submit', values: clone(SUBMITTED_VALUES[type] || {}), submittedAt: STAMP }
    draft.meta.subtitle = type === 'wizard' && state === 'done' ? '审批已通过 · 已完成' : SUBMITTED_SUBTITLES[type] || '已提交'
    draft.meta.tone = 'positive'
    return
  }
  if (STATE_SUBTITLES[state]) {
    draft.meta.subtitle = STATE_SUBTITLES[state]
    if (state === 'failed') draft.meta.tone = 'critical'
  }
}

function adaptTask(state: string, draft: ExampleDraft): void {
  const p = draft.payload
  const sections = p.sections as Array<Record<string, any>>
  const setSections = (statuses: string[], notes: string[] = []) => {
    sections.forEach((sec, i) => {
      sec.status = statuses[i] || sec.status
      if (notes[i] !== undefined) sec.note = notes[i]
    })
  }
  if (state === 'queued') {
    p.percent = 0
    p.stage = '排队中，即将开始'
    p.detail = '任务已进入队列，前面还有 2 个任务。'
    p.elapsedSeconds = 0
    setSections(['pending', 'pending', 'pending', 'pending', 'pending', 'pending'], ['等待开始', '等待开始', '等待开始', '等待开始', '等待开始', '等待开始'])
    draft.meta.subtitle = '排队中 · 前面还有 2 个任务'
    return
  }
  if (state === 'running') return
  if (state === 'done') {
    p.percent = 100
    p.stage = '报告已生成'
    p.detail = '全部 6 个章节已完成，可打开文档查看或导出。'
    p.elapsedSeconds = 312
    setSections(['done', 'done', 'done', 'done', 'done', 'done'], ['已完成 2 轮校验', '覆盖 32 家门店', '含小程序同比拆分', '已生成 5 条可执行建议', '已核对数据口径', '已汇总 32 家门店明细'])
    draft.meta.subtitle = '全部 6 个章节已完成 · 用时 5 分 12 秒'
    draft.meta.tone = 'positive'
    return
  }
  if (state === 'partial') {
    p.percent = 76
    p.stage = '部分章节已完成，等待补充数据'
    p.detail = '4 个章节完成，2 个章节未能获取到足够数据。'
    p.elapsedSeconds = 240
    setSections(['done', 'done', 'done', 'done', 'failed', 'pending'], ['已完成 2 轮校验', '覆盖 32 家门店', '含小程序同比拆分', '已生成 5 条可执行建议', '数据源连接超时，口径说明未能生成', '等待重试'])
    draft.meta.subtitle = '部分完成 · 4 / 6 个章节已完成'
    draft.meta.tone = 'warning'
    return
  }
  if (state === 'failed') {
    p.percent = 58
    p.stage = '任务失败：数据源连接超时'
    p.detail = '获取门店明细时上游数据服务 30 秒未响应，已保留已完成章节。'
    p.elapsedSeconds = 132
    setSections(['done', 'done', 'done', 'failed', 'pending', 'pending'], ['已完成 2 轮校验', '覆盖 32 家门店', '含小程序同比拆分', '行动建议生成中断：上游数据服务超时', '等待重试', '等待重试'])
    draft.meta.subtitle = '执行失败 · 已保留已完成章节'
    draft.meta.tone = 'critical'
    return
  }
  if (state === 'cancelled') {
    p.percent = 31
    p.stage = '任务已取消'
    p.detail = '你已取消本次报告生成，已完成的内容已保留。'
    p.elapsedSeconds = 48
    setSections(['done', 'done', 'cancelled', 'pending', 'pending', 'pending'], ['已完成 2 轮校验', '覆盖 32 家门店', '已取消', '等待开始', '等待开始', '等待开始'])
    draft.meta.subtitle = '已取消 · 已保留已完成章节'
    draft.meta.tone = 'neutral'
  }
}

function adaptSubtasks(state: string, draft: ExampleDraft): void {
  const items = draft.payload.items as Array<Record<string, any>>
  const apply = (statuses: string[], details: Record<number, string> = {}) => {
    items.forEach((it, i) => {
      it.status = statuses[i] || 'pending'
      if (it.status === 'pending') it.detail = ''
      if (details[i] !== undefined) it.detail = details[i]
    })
  }
  if (state === 'queued') {
    apply(['pending', 'pending', 'pending', 'pending', 'pending', 'pending', 'pending', 'pending'])
    draft.meta.subtitle = '排队中 · 3 个分组，8 项子任务'
    return
  }
  if (state === 'running') return
  if (state === 'done') {
    apply(['done', 'done', 'done', 'done', 'done', 'done', 'done', 'done'])
    draft.meta.subtitle = '3 个分组 · 8 项子任务全部完成'
    draft.meta.tone = 'positive'
    return
  }
  if (state === 'partial') {
    apply(['done', 'done', 'done', 'done', 'failed', 'pending', 'done', 'pending'], { 4: '库存数据缺失：3 家门店未上报' })
    draft.meta.subtitle = '部分完成 · 1 项失败，2 项待完成'
    draft.meta.tone = 'warning'
    return
  }
  if (state === 'failed') {
    apply(['done', 'done', 'done', 'failed', 'pending', 'pending', 'pending', 'pending'], { 3: '数据源连接超时，未能计算经销渠道同比' })
    draft.meta.subtitle = '执行失败 · 已保留已完成的 3 项'
    draft.meta.tone = 'critical'
    return
  }
  if (state === 'cancelled') {
    apply(['done', 'done', 'cancelled', 'pending', 'pending', 'pending', 'pending', 'pending'], { 2: '已取消' })
    draft.meta.subtitle = '已取消 · 已保留已完成的 2 项'
    draft.meta.tone = 'neutral'
  }
}

function adaptStages(state: string, draft: ExampleDraft): void {
  const stages = draft.payload.stages as Array<Record<string, any>>
  const apply = (statuses: string[], notes: Record<number, string> = {}, durations: Record<number, number> = {}) => {
    stages.forEach((st, i) => {
      st.status = statuses[i] || 'pending'
      if (notes[i] !== undefined) st.note = notes[i]
      if (st.status === 'pending') delete st.durationMs
      if (durations[i] !== undefined) st.durationMs = durations[i]
    })
  }
  if (state === 'queued') {
    apply(['pending', 'pending', 'pending', 'pending', 'pending'], { 0: '等待开始', 1: '等待开始', 2: '等待开始', 3: '等待开始', 4: '等待开始' })
    draft.meta.subtitle = '排队中 · 5 个阶段等待开始'
    return
  }
  if (state === 'running') return
  if (state === 'done') {
    apply(['done', 'done', 'done', 'done', 'done'], { 2: '已完成渠道同比与目标达成率分析', 3: '已生成 6 个章节', 4: '已核对数据口径与引用来源' }, { 2: 64000, 3: 58000, 4: 9000 })
    draft.meta.subtitle = '5 个阶段全部完成 · 总耗时 3 分 11 秒'
    draft.meta.tone = 'positive'
    return
  }
  if (state === 'partial') {
    apply(['done', 'done', 'done', 'failed', 'pending'], { 3: '报告生成失败：模板渲染超时', 4: '等待重试' }, { 2: 64000 })
    draft.meta.subtitle = '部分完成 · 报告生成失败'
    draft.meta.tone = 'warning'
    return
  }
  if (state === 'failed') {
    apply(['done', 'done', 'failed', 'pending', 'pending'], { 2: '数据源连接超时，渠道对比分析未完成', 3: '等待重试', 4: '等待重试' })
    draft.meta.subtitle = '执行失败 · 数据源连接超时'
    draft.meta.tone = 'critical'
    return
  }
  if (state === 'cancelled') {
    apply(['done', 'done', 'cancelled', 'pending', 'pending'], { 2: '已取消', 3: '等待开始', 4: '等待开始' })
    draft.meta.subtitle = '已取消 · 已保留前 2 个阶段'
    draft.meta.tone = 'neutral'
  }
}

function adaptLivePreview(state: string, draft: ExampleDraft): void {
  const p = draft.payload
  const sections = p.sections as Array<Record<string, any>>
  if (state === 'done') {
    p.html = previewHtml('done')
    sections.forEach((sec) => { sec.status = 'done' })
    sections[3].note = '已生成 3 条可执行建议'
    sections[4].note = '已核对数据口径与风险提示'
    sections[5].note = '已汇总 32 家门店明细'
    draft.meta.subtitle = '流式预览 · 全部 6 个章节已完成'
    draft.meta.tone = 'positive'
    return
  }
  if (state === 'failed') {
    p.html = previewHtml('failed')
    sections.forEach((sec) => { sec.status = 'done' })
    sections[3].status = 'failed'
    sections[3].note = '生成中断：模型服务响应超时'
    sections[4].status = 'pending'
    sections[4].note = '等待重试'
    sections[5].status = 'pending'
    sections[5].note = '等待重试'
    p.summary = '已生成前 3 个章节，第 4 节「行动建议」生成中断，请重试生成剩余内容。'
    draft.meta.subtitle = '生成失败 · 已完成 3 / 6 个章节'
    draft.meta.tone = 'critical'
    return
  }
  p.html = previewHtml('running')
  sections.forEach((sec, i) => { sec.status = ['done', 'done', 'done', 'running', 'pending', 'pending'][i] })
  draft.meta.subtitle = '流式预览 · 已完成 3 / 6 个章节'
  draft.meta.tone = 'info'
}

function adaptPartialFailure(state: string, draft: ExampleDraft): void {
  const p = draft.payload
  const items = p.items as Array<Record<string, any>>
  if (state === 'failed') {
    p.message = '报告生成失败：4 个数据源均未成功接入。'
    const errors = ['数据源连接超时（30s）', '数据源连接超时（30s）', '财务月报口径读取失败（权限不足）', '数据源连接超时（30s）']
    items.forEach((it, i) => { it.status = 'failed'; it.error = errors[i] })
    p.retryable = true
    p.retryPrompt = '请重试接入全部数据源，并重新生成渠道复盘报告。'
    draft.meta.subtitle = '4 个数据源均失败 · 可重试'
    draft.meta.tone = 'critical'
    return
  }
  if (state === 'done') {
    p.message = '全部数据源已接入，报告已生成。'
    items.forEach((it) => { it.status = 'done'; delete it.error })
    p.retryable = false
    delete p.retryPrompt
    draft.meta.subtitle = '4 个数据源已全部接入'
    draft.meta.tone = 'positive'
    return
  }
  draft.meta.subtitle = '3 个数据源已接入，1 个失败 · 可重试'
  draft.meta.tone = 'warning'
}

function adaptDeliverables(state: string, draft: ExampleDraft): void {
  const items = draft.payload.items as Array<Record<string, any>>
  if (state === 'done') {
    items.forEach((it) => { it.state = 'done' })
    items[2].summary = '已渲染 4 张对比图表。'
    draft.meta.subtitle = '华东区渠道复盘 · 3 项全部完成'
    draft.meta.tone = 'positive'
    return
  }
  if (state === 'partial') {
    items[0].state = 'done'
    items[1].state = 'done'
    items[2].state = 'failed'
    items[2].summary = '图表渲染失败：图片服务超时，可稍后重试。'
    draft.meta.subtitle = '3 项交付物 · 2 项完成，1 项失败'
    draft.meta.tone = 'warning'
    return
  }
  if (state === 'failed') {
    items.forEach((it) => { it.state = 'failed' })
    items[0].summary = '报告生成失败：模板渲染超时。'
    items[1].summary = '明细表生成失败：数据源未就绪。'
    items[2].summary = '图表渲染失败：图片服务超时。'
    draft.meta.subtitle = '交付物生成失败'
    draft.meta.tone = 'critical'
  }
}

function adaptReceipt(state: string, draft: ExampleDraft): void {
  const p = draft.payload
  if (state === 'partial') {
    p.ok = false
    p.summary = '周报已生成，但缺少经销库存数据，部分结论待补充。'
    p.fields[2].value = '渠道销售日报、小程序订单（经销库存数据缺失）'
    draft.meta.subtitle = '部分完成回执'
    draft.meta.tone = 'warning'
    return
  }
  if (state === 'failed') {
    p.ok = false
    p.summary = '周报生成失败：数据源连接超时，未产出报告。'
    p.fields = [
      { label: '失败环节', value: '数据拉取与清洗' },
      { label: '错误码', value: 'UPSTREAM_TIMEOUT' },
      { label: '可重试', value: '是' },
    ]
    draft.meta.subtitle = '任务失败回执'
    draft.meta.tone = 'critical'
    return
  }
  if (state === 'cancelled') {
    p.ok = false
    p.summary = '任务已取消，未生成周报。'
    p.fields = [
      { label: '取消时间', value: '2026-12-27 17:18' },
      { label: '已保留进度', value: '数据清洗已完成 3 / 5' },
    ]
    draft.meta.subtitle = '任务已取消'
    draft.meta.tone = 'neutral'
  }
}

function adaptArtifact(type: string, state: string, draft: ExampleDraft): void {
  const p = draft.payload
  const setOpenLabel = (label: string) => {
    if (!draft.actions) return
    for (const action of draft.actions) if (action.kind === 'open_artifact') action.label = label
  }
  if (type === 'artifact') {
    if (state === 'saved') {
      draft.meta.subtitle = '已保存 · v2 · 可编辑 HTML 文档'
      draft.meta.tone = 'positive'
    } else if (state === 'running') {
      draft.meta.subtitle = '正在生成 · v2 · 请稍候'
      p.summary = '正在生成文档内容，预计 10 秒内完成…'
    } else if (state === 'error') {
      draft.meta.subtitle = '生成失败 · 模板组件加载超时'
      draft.meta.tone = 'critical'
      p.error = '文档渲染失败：模板组件加载超时，请稍后重试。'
      p.summary = '文档生成失败，尚未产出可查看的内容，请重试。'
    }
    return
  }
  if (type === 'artifact-editor') {
    if (state === 'saved') {
      p.mode = 'view'
      setOpenLabel('打开文档')
      draft.meta.subtitle = '已保存 · v2 · 查看模式'
      draft.meta.tone = 'positive'
    } else if (state === 'running') {
      draft.meta.subtitle = '正在同步最新版本…'
      draft.meta.tone = 'info'
    } else if (state === 'error') {
      p.mode = 'view'
      p.error = '编辑器加载失败：文档版本服务暂时不可用。'
      setOpenLabel('打开文档')
      draft.meta.subtitle = '编辑器加载失败，请稍后重试'
      draft.meta.tone = 'critical'
    }
    return
  }
  if (type === 'comments') {
    if (state === 'resolved') {
      for (const item of p.items as Array<Record<string, any>>) item.status = 'resolved'
      p.unresolved = 0
      draft.meta.subtitle = 'v2 · 全部 4 条评论已解决'
      draft.meta.tone = 'positive'
    } else if (state === 'running') {
      draft.meta.subtitle = 'v2 · AI 正在整理评论…'
      draft.meta.tone = 'info'
    } else {
      draft.meta.subtitle = 'v2 · 2 条待处理 / 共 4 条'
    }
    return
  }
  if (type === 'versions') {
    if (state === 'saved') return
    const v1 = { version: 1, author: '渠道分析助手', summary: '初稿：四季度渠道复盘', createdAt: '2026-12-26T09:00:00Z' }
    const v2 = { version: 2, author: '渠道分析助手', summary: '补充小程序渠道同比数据，统一门店口径', createdAt: '2026-12-27T08:30:00Z', current: true }
    const v3 = state === 'draft'
      ? { version: 3, author: '渠道分析助手', summary: '草稿 v3：已补充小程序同比数据（尚未保存）', createdAt: '2026-12-27T09:05:00Z', current: false }
      : { version: 3, author: '渠道分析助手', summary: '正在生成 v3：根据 2 条评论修订文档…', createdAt: '', current: false }
    p.currentVersion = 2
    p.items = [v3, v2, v1]
    p.diff = {
      from: 2,
      to: 3,
      before: ['## 渠道增长来源', '小程序渠道销售额 1,286 万元，同比增长 23.4%。', '门店口径暂按渠道日报统计。'].join('\n'),
      after: ['## 渠道增长来源', '小程序渠道销售额 1,286 万元，同比增长 23.4%；增长主要来自会员复购与节日礼盒。', '门店口径已与财务月报对齐，统一使用含税销售额。'].join('\n'),
    }
    draft.meta.subtitle = state === 'draft' ? '草稿 · 当前 v2 · 预览 v2 → v3' : '当前 v2 · 正在生成 v3'
    draft.meta.tone = 'info'
    return
  }
  if (type === 'revision-request') {
    if (state === 'pending') return
    const revisionSteps = (stage: number, failed = false) => [
      { key: 'read', label: '读取批注', status: 'done' },
      { key: 'rewrite', label: '按批注重写 HTML', status: failed ? 'failed' : stage === 1 ? 'running' : 'done' },
      { key: 'verify', label: '校验版式与链接', status: stage > 2 ? 'done' : 'pending' },
      { key: 'publish', label: '发布新版本', status: stage > 3 ? 'done' : 'pending' },
    ]
    if (state === 'running') {
      p.status = 'running'
      p.percent = 62
      p.stage = '正在按批注重写 HTML…'
      p.steps = revisionSteps(1)
      p.summary = '正在根据修订意见重新生成文档…'
      draft.meta.subtitle = 'v2 → 正在生成 v3'
      draft.meta.tone = 'info'
    } else if (state === 'done') {
      p.status = 'done'
      p.percent = 100
      p.stage = '已生成 v3，可打开新版本查看'
      p.steps = revisionSteps(4)
      p.resultVersion = 3
      p.summary = '已生成 v3：补充小程序同比数据并统一门店口径，共修改 4 处。'
      draft.meta.subtitle = 'v2 → v3 · 修订完成'
      draft.meta.tone = 'positive'
    } else if (state === 'failed') {
      p.status = 'failed'
      p.percent = 58
      p.stage = '重写 HTML 失败：模板渲染超时'
      p.steps = revisionSteps(1, true)
      p.summary = '修订失败：文档模板渲染超时，请稍后重试。'
      draft.meta.subtitle = 'v2 → 修订失败'
      draft.meta.tone = 'critical'
    }
    return
  }
  if (type === 'export-menu') {
    if (state === 'exporting') {
      draft.meta.subtitle = '正在导出 PDF · 请稍候'
      p.note = '正在生成 PDF 文件，预计 5 秒内完成…'
      draft.meta.tone = 'info'
    } else if (state === 'exported') {
      draft.meta.subtitle = 'PDF 已导出'
      p.note = '最近导出：PDF · 2026-12-27 17:25，可在下载目录查看。'
      draft.meta.tone = 'positive'
    } else if (state === 'error') {
      draft.meta.subtitle = '导出失败 · 请稍后重试'
      p.error = 'PDF 导出失败：导出服务暂时不可用，请稍后重试。'
      draft.meta.tone = 'critical'
    }
  }
}

function adaptAction(type: string, state: string, draft: ExampleDraft): void {
  const p = draft.payload
  if (type === 'action-entry' || type === 'action-panel') {
    if (state === 'running') {
      draft.meta.subtitle = type === 'action-entry' ? '正在打开操作面板…' : '正在加载操作面板…'
      draft.meta.tone = 'info'
    } else if (state === 'done') {
      draft.meta.subtitle = type === 'action-entry' ? '操作已完成 · 可再次打开面板' : '操作已完成'
      draft.meta.tone = 'positive'
    } else if (state === 'cancelled') {
      draft.meta.subtitle = '操作已取消'
      draft.meta.tone = 'neutral'
    }
    return
  }
  if (type === 'suggestions') {
    if (state === 'done') {
      draft.meta.subtitle = '已选择下一步建议'
      draft.meta.tone = 'positive'
    }
    return
  }
  if (type === 'result-receipt') {
    if (state === 'failed') {
      p.ok = false
      p.title = '活动申请提交失败'
      p.message = '提交失败：审批系统暂时不可用，请稍后重试。'
      p.fields = [
        { label: '失败原因', value: '审批系统响应超时' },
        { label: '可重试', value: '是' },
        { label: '申请单号', value: '—' },
      ]
      draft.meta.title = '活动申请提交失败'
      draft.meta.subtitle = '提交失败 · 可重试'
      draft.meta.tone = 'critical'
    } else if (state === 'partial') {
      p.ok = false
      p.title = '活动申请部分提交成功'
      p.message = '申请单已创建，但附件未上传成功，请补充物料清单后重新提交。'
      p.fields = [
        { label: '审批单号', value: 'AP-2026-1227-018' },
        { label: '失败环节', value: '附件上传' },
        { label: '下一步', value: '补充物料清单后重新提交' },
      ]
      draft.meta.title = '活动申请部分提交成功'
      draft.meta.subtitle = '部分完成 · 附件待补充'
      draft.meta.tone = 'warning'
    }
    return
  }
  if (type === 'wizard') {
    if (state === 'running') {
      draft.meta.subtitle = '正在提交审批…'
      draft.meta.tone = 'info'
    } else if (state === 'cancelled') {
      draft.meta.subtitle = '向导已取消'
      draft.meta.tone = 'neutral'
    }
    return
  }
  if (type === 'link-card') {
    if (state === 'done') {
      draft.meta.subtitle = '已打开链接 · 国家统计局'
      draft.meta.tone = 'positive'
    }
  }
}

function adaptSystem(type: string, state: string, draft: ExampleDraft): void {
  const p = draft.payload
  if (type === 'error') {
    if (state === 'error') {
      p.message = '数据源返回错误：查询条件中的门店编号无效。'
      p.code = 'INVALID_ARGUMENT'
      p.retryable = false
      p.detail = '请检查门店编号后重新发起请求，或联系数据管理员核对门店主数据。'
      p.suggestions = ['查看可用的门店列表', '改用区域汇总口径', '联系数据管理员']
      delete p.retryPrompt
      draft.meta.title = '数据查询出错'
      draft.meta.subtitle = '错误码 INVALID_ARGUMENT'
      draft.meta.tone = 'critical'
    }
    return
  }
  if (type === 'quota') {
    if (state === 'failed') {
      p.message = '今日 AI 深度分析额度已用完，暂时无法继续分析。'
      p.remaining = 0
      p.limit = 50
      p.resetAt = '2026-12-28T00:00:00+08:00'
      p.actionLabel = '升级套餐'
      p.actionPrompt = '查看我的套餐与额度，了解如何升级到团队版。'
      draft.meta.title = '今日 AI 额度已用完'
      draft.meta.subtitle = '剩余 0 / 50 次 · 每日 00:00 重置'
      draft.meta.tone = 'critical'
    } else if (state === 'error') {
      p.message = '额度信息暂时无法获取，请稍后刷新重试。'
      delete p.remaining
      delete p.limit
      delete p.resetAt
      p.actionLabel = '查看用量'
      p.actionPrompt = '查看我今天的 AI 使用量与额度明细。'
      draft.meta.title = '额度查询失败'
      draft.meta.subtitle = '额度服务暂时不可用'
      draft.meta.tone = 'critical'
    }
    return
  }
  if (type === 'running') {
    if (state === 'queued') {
      p.stage = '排队中'
      p.detail = '前面还有 2 个任务，预计 30 秒后开始。'
      p.elapsedSeconds = 0
      p.cancellable = true
      draft.meta.title = '任务排队中'
      draft.meta.subtitle = '前面还有 2 个任务'
      draft.meta.tone = 'neutral'
    } else if (state === 'done') {
      p.stage = '分析已完成'
      p.detail = '已生成《华东区渠道复盘报告》，可在下方查看。'
      p.elapsedSeconds = 86
      p.cancellable = false
      draft.meta.title = '渠道分析已完成'
      draft.meta.subtitle = '用时 1 分 26 秒'
      draft.meta.tone = 'positive'
    } else if (state === 'failed') {
      p.stage = '任务执行失败'
      p.detail = '数据源连接超时，已停止本次分析，请重试。'
      p.elapsedSeconds = 64
      p.cancellable = false
      draft.meta.title = '渠道分析失败'
      draft.meta.subtitle = '数据源连接超时'
      draft.meta.tone = 'critical'
    }
    return
  }
  if (type === 'tool-trace') {
    const items = p.items as Array<Record<string, any>>
    if (state === 'done') {
      items[2].status = 'done'
      items[2].durationMs = 2460
      items[2].summary = '已生成 4 项对比结论'
      draft.meta.subtitle = '3 个步骤 · 已用时 4.8 秒'
      draft.meta.tone = 'positive'
    } else if (state === 'failed') {
      items[2].status = 'failed'
      items[2].durationMs = 2100
      items[2].summary = '执行失败：数据源连接超时'
      draft.meta.subtitle = '3 个步骤 · 1 个失败'
      draft.meta.tone = 'critical'
    }
    return
  }
  if (type === 'resume') {
    if (state === 'running') {
      p.state = 'resumed'
      p.message = '任务已恢复，正在继续执行「渠道对比」步骤…'
      p.detail = '已从保存的断点恢复，无需重新开始。'
      delete p.actionLabel
      delete p.followUpPrompt
      draft.meta.subtitle = '已从断点恢复 · 正在执行'
      draft.meta.tone = 'info'
    } else if (state === 'done') {
      p.state = 'resumed'
      p.message = '任务已恢复并完成，报告已生成。'
      p.detail = '恢复后完成了剩余 2 个步骤，共用时 1 分 26 秒。'
      delete p.actionLabel
      delete p.followUpPrompt
      draft.meta.subtitle = '已恢复并完成 · 共用时 1 分 26 秒'
      draft.meta.tone = 'positive'
    } else if (state === 'failed') {
      p.state = 'interrupted'
      p.message = '恢复失败：数据源仍不可用，进度已保存。'
      p.detail = '错误：UPSTREAM_TIMEOUT。你可以稍后再次尝试恢复任务。'
      p.actionLabel = '重新恢复'
      p.followUpPrompt = '请重新恢复上次失败的华东区渠道分析任务。'
      draft.meta.subtitle = '恢复失败 · 进度已保存'
      draft.meta.tone = 'critical'
    } else if (state === 'cancelled') {
      p.state = 'interrupted'
      p.message = '任务已取消，你可以随时重新开始。'
      p.detail = '已保存的 3 个步骤将在 7 天后过期。'
      p.actionLabel = '重新开始'
      p.followUpPrompt = '重新开始华东区渠道分析任务。'
      draft.meta.subtitle = '已取消 · 可重新开始'
      draft.meta.tone = 'neutral'
    }
    return
  }
  if (type === 'empty') {
    if (state === 'pending') {
      draft.meta.subtitle = '正在准备示例问题…'
    }
    return
  }
  if (type === 'citations') {
    if (state === 'running') {
      draft.meta.subtitle = '正在核验来源与口径…（已完成 2 / 4）'
      draft.meta.tone = 'info'
    } else if (state === 'failed') {
      draft.meta.subtitle = '来源核验失败，以下结果仅供参考'
      draft.meta.tone = 'critical'
    }
    return
  }
  if (type === 'ai-label') {
    if (state === 'pending') {
      p.text = 'AI 正在生成内容，完成后会在此标注模型与生成时间。'
      delete p.generatedAt
      draft.meta.subtitle = '正在生成内容…'
    }
  }
}

function adaptDraft(type: string, state: string, draft: ExampleDraft, variant = ''): void {
  if (type === 'config-drawer') {
    adaptConfigDrawer(state, draft)
    return
  }
  if (type === 'itinerary-plan') {
    adaptItineraryPlan(state, draft, variant)
    return
  }
  if (type === 'outline-plan') {
    adaptOutlinePlan(state, draft, variant)
    return
  }
  if (INTERACTION_TYPES.has(type)) {
    adaptInteraction(type, state, draft)
    return
  }
  if (PANEL_TYPES.has(type)) {
    adaptInteraction(type, state, draft)
    adaptAction(type, state, draft)
    return
  }
  switch (type) {
    case 'task':
      adaptTask(state, draft)
      break
    case 'subtasks':
      adaptSubtasks(state, draft)
      break
    case 'stages':
      adaptStages(state, draft)
      break
    case 'live-preview':
      adaptLivePreview(state, draft)
      break
    case 'partial-failure':
      adaptPartialFailure(state, draft)
      break
    case 'deliverables':
      adaptDeliverables(state, draft)
      break
    case 'receipt':
      adaptReceipt(state, draft)
      break
    case 'artifact':
    case 'artifact-editor':
    case 'comments':
    case 'versions':
    case 'revision-request':
    case 'export-menu':
      adaptArtifact(type, state, draft)
      break
    case 'action-entry':
    case 'action-panel':
    case 'suggestions':
    case 'result-receipt':
    case 'wizard':
    case 'link-card':
      adaptAction(type, state, draft)
      break
    case 'error':
    case 'quota':
    case 'running':
    case 'tool-trace':
    case 'resume':
    case 'empty':
    case 'citations':
    case 'ai-label':
      adaptSystem(type, state, draft)
      break
    default:
      break
  }
}

// ============================================================================
// 对外 API
// ============================================================================

/**
 * 生成某个标准块的完整示例信封（深拷贝，可安全编辑）。
 * - `state` 缺省用该类型 `spec.states[0]`；不在 `spec.states` 内时同样回退到默认状态。
 * - `itinerary-plan` / `outline-plan` 额外支持伪状态 `'revise'` / `'submitted-revise'`：返回 state='submitted'、
 *   response.actionKey='revise'（已提交修改意见）的示例；其余类型仍严格按 spec.states 回退。
 * - 未知 type 直接抛错（调用方应先查 `specOf` / `BLOCK_SPECS`）。
 */
export function buildBlockExample(type: string, state?: string): BlockEnvelope {
  const spec = specOf(type)
  if (!spec) throw new Error(`[blocks/examples] 未知块类型：${type}`)
  const base = BASES[type]
  if (!base) throw new Error(`[blocks/examples] 缺少示例：${type}`)
  const allowed = spec.states as string[]
  const reviseVariant = isItineraryReviseVariant(type, state) || isOutlineReviseVariant(type, state) ? 'revise' : ''
  const resolvedState = reviseVariant
    ? 'submitted'
    : typeof state === 'string' && allowed.includes(state) ? state : allowed[0] || 'pending'
  const draft: ExampleDraft = {
    meta: clone(base.meta),
    payload: clone(base.payload),
    ...(base.actions ? { actions: clone(base.actions) } : {}),
  }
  adaptDraft(type, resolvedState, draft, reviseVariant)
  const envelope: BlockEnvelope = {
    v: 1,
    id: `blk_demo_${type.replace(/[^a-z0-9]+/gi, '_')}`,
    type,
    family: spec.family,
    meta: draft.meta,
    state: resolvedState,
    payload: draft.payload,
    seq: 6,
    version: 3,
    updatedAt: STAMP,
  }
  if (draft.actions && draft.actions.length) envelope.actions = draft.actions
  if (draft.response) envelope.response = draft.response
  return envelope
}

/** 全部标准块的默认示例（键 = type，共 BLOCK_SPECS.length 项）。 */
export const BLOCK_EXAMPLES: Record<string, BlockEnvelope> = Object.fromEntries(
  BLOCK_SPECS.map((spec) => [spec.type, buildBlockExample(spec.type)]),
)

export const BLOCK_EXAMPLE_TYPES: string[] = BLOCK_SPECS.map((spec) => spec.type)

