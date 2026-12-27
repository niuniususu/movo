import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import test from 'node:test'
import {
  describeBlockSubmission,
  parseBlockSubmission,
  type BlockSubmissionPayload,
} from '../src/blocks/blockSubmission'
import type { BlockEnvelope } from '../src/blocks/types'

const PREFIX = '我已确认海报配置并点击生成，请按所选模板和参数生成海报。'

const DRAWER_VALUES = {
  templateId: 'tpl-aurora',
  options: { ratio: '3:4', resolution: '2k', count: '2' },
  fields: {
    title: '云南大理丽江 5 天 4 晚慢游之旅',
    destination: '云南·大理·丽江',
    days: 5,
    highlights: '洱海骑行与日落咖啡\n玉龙雪山冰川公园\n丽江古城纳西风情',
    audience: '',
  },
}

const DRAWER_BLOCK = {
  id: 'poster_config_drawer_ab12',
  type: 'config-drawer',
  meta: { title: '海报配置', subtitle: '选择模板与行程信息，确认后生成海报' },
  payload: {
    steps: [
      {
        id: 'template',
        kind: 'template-gallery',
        items: [
          { id: 'tpl-aurora', name: '星云极光' },
          { id: 'tpl-editorial', name: '白纸编辑' },
        ],
        optionFields: [
          { name: 'ratio', label: '比例', type: 'select', options: [{ value: '3:4', label: '竖版 3:4' }, { value: '1:1', label: '方图 1:1' }] },
          { name: 'resolution', label: '分辨率', type: 'select', options: [{ value: '1k', label: '标准 1K' }, { value: '2k', label: '高清 2K' }] },
          { name: 'count', label: '张数', type: 'select', options: [{ value: '1', label: '1 张' }, { value: '2', label: '2 张' }, { value: '4', label: '4 张' }] },
        ],
      },
      {
        id: 'config',
        kind: 'form',
        fields: [
          { name: 'title', label: '主标题', type: 'text' },
          { name: 'destination', label: '目的地', type: 'text' },
          { name: 'days', label: '行程天数', type: 'number' },
          { name: 'highlights', label: '行程亮点（每行一条）', type: 'textarea' },
          { name: 'audience', label: '适合人群', type: 'text' },
        ],
      },
    ],
  },
} as unknown as BlockEnvelope

function payloadOf(values: Record<string, any>, actionKey = 'submit', prefix = ''): BlockSubmissionPayload {
  return { prefix, blockId: 'blk_test_123', actionKey, values }
}

function contentOf(values: Record<string, any>, prefix = PREFIX): string {
  return prefix + '\n\n[块提交] ' + JSON.stringify({ blockId: 'poster_config_drawer_ab12', actionKey: 'submit', values })
}

/* ---------------------------------------------------------------- parsing */

test('parseBlockSubmission: prefix + JSON values', () => {
  const parsed = parseBlockSubmission(contentOf(DRAWER_VALUES))
  assert.ok(parsed)
  assert.equal(parsed.prefix, PREFIX)
  assert.equal(parsed.blockId, 'poster_config_drawer_ab12')
  assert.equal(parsed.actionKey, 'submit')
  assert.deepEqual(parsed.values, DRAWER_VALUES)
  assert.ok(!parsed.truncated)
})

test('parseBlockSubmission: marker at the very beginning', () => {
  const parsed = parseBlockSubmission('[块提交] {"blockId":"abc_123","actionKey":"submit","values":{"a":1}}')
  assert.ok(parsed)
  assert.equal(parsed.prefix, '')
  assert.equal(parsed.blockId, 'abc_123')
  assert.equal(parsed.actionKey, 'submit')
  assert.deepEqual(parsed.values, { a: 1 })
})

test('parseBlockSubmission: no marker -> null', () => {
  assert.equal(parseBlockSubmission('普通用户消息，只有文字和 { 花括号'), null)
  assert.equal(parseBlockSubmission(''), null)
  assert.equal(parseBlockSubmission(undefined as unknown as string), null)
})

test('parseBlockSubmission: truncated JSON still returns a tolerant payload', () => {
  const full = JSON.stringify({ blockId: 'poster_config_drawer_ab12', actionKey: 'submit', values: DRAWER_VALUES })
  const truncatedContent = PREFIX + '\n\n[块提交] ' + full.slice(0, 140)
  const parsed = parseBlockSubmission(truncatedContent)
  assert.ok(parsed)
  assert.equal(parsed.truncated, true)
  assert.equal(parsed.prefix, PREFIX)
  assert.equal(parsed.blockId, 'poster_config_drawer_ab12')
  assert.equal(parsed.actionKey, 'submit')
  assert.deepEqual(parsed.values, {})
  assert.ok(!JSON.stringify(parsed).includes('云南'))
})

test('parseBlockSubmission: truncation before blockId closes leaves a safe empty id', () => {
  const parsed = parseBlockSubmission('请继续\n\n[块提交] {"blockId":"poster_conf')
  assert.ok(parsed)
  assert.equal(parsed.truncated, true)
  assert.equal(parsed.prefix, '请继续')
  assert.equal(parsed.blockId, '')
  assert.equal(parsed.actionKey, '')
  assert.deepEqual(parsed.values, {})
})

test('parseBlockSubmission: invalid JSON with readable ids -> truncated payload', () => {
  const parsed = parseBlockSubmission('已提交\n[块提交] {"blockId":"form_ab12","actionKey":"submit","values":{broken')
  assert.ok(parsed)
  assert.equal(parsed.truncated, true)
  assert.equal(parsed.blockId, 'form_ab12')
  assert.equal(parsed.actionKey, 'submit')
  assert.deepEqual(parsed.values, {})
})

test('parseBlockSubmission: marker without any JSON still returns a safe object', () => {
  const parsed = parseBlockSubmission('普通说明 [块提交] 后面没有内容')
  assert.ok(parsed)
  assert.equal(parsed.truncated, true)
  assert.equal(parsed.prefix, '普通说明')
  assert.equal(parsed.blockId, '')
  assert.deepEqual(parsed.values, {})
})

test('parseBlockSubmission: complete JSON followed by trailing prose still parses', () => {
  const parsed = parseBlockSubmission('[块提交] {"blockId":"blk_123","actionKey":"submit","values":{"x":"y"}} 谢谢')
  assert.ok(parsed)
  assert.equal(parsed.blockId, 'blk_123')
  assert.deepEqual(parsed.values, { x: 'y' })
  assert.ok(!parsed.truncated)
})

/* -------------------------------------------------------------- drawer card */

test('describeBlockSubmission: config-drawer resolves template, option labels and field labels', () => {
  const summary = describeBlockSubmission(payloadOf(DRAWER_VALUES, 'submit', PREFIX), DRAWER_BLOCK)
  assert.equal(summary.heading, '海报配置 · 已提交')
  assert.equal(summary.subtitle, PREFIX)
  assert.equal(summary.templateName, '星云极光')
  assert.deepEqual(summary.chips, ['模板：星云极光', '竖版 3:4', '高清 2K', '2 张'])
  assert.deepEqual(summary.rows.map((row) => row.label), ['主标题', '目的地', '行程天数', '行程亮点（每行一条）', '适合人群'])
  assert.equal(summary.rows[0].value, '云南大理丽江 5 天 4 晚慢游之旅')
  assert.equal(summary.rows[2].value, '5')
  assert.equal(summary.rows[3].value, '洱海骑行与日落咖啡 / 玉龙雪山冰川公园 / 丽江古城纳西风情')
  assert.equal(summary.rows[4].value, '—')
})

test('describeBlockSubmission: drawer without option metadata falls back to raw key: value chips', () => {
  const block = {
    id: 'poster_config_drawer_ab12',
    type: 'config-drawer',
    meta: { title: '海报配置' },
    payload: { steps: [{ kind: 'template-gallery', items: [{ id: 'tpl-aurora', name: '星云极光' }] }] },
  } as unknown as BlockEnvelope
  const summary = describeBlockSubmission(payloadOf(DRAWER_VALUES), block)
  assert.deepEqual(summary.chips, ['模板：星云极光', 'ratio：3:4', 'resolution：2k', 'count：2'])
  assert.ok(summary.rows.some((row) => row.label === 'title' && row.value.includes('云南')))
})

test('describeBlockSubmission: string option lists map by their own value', () => {
  const block = {
    id: 'poster_config_drawer_ab12',
    type: 'config-drawer',
    meta: { title: '海报配置' },
    payload: {
      steps: [
        { kind: 'template-gallery', items: [{ id: 'tpl-aurora', name: '星云极光' }], optionFields: [{ name: 'ratio', label: '比例', options: ['3:4', '1:1'] }, { name: 'count', label: '张数', options: ['1 张', '2 张'] }] },
      ],
    },
  } as unknown as BlockEnvelope
  const summary = describeBlockSubmission(payloadOf({ templateId: 'tpl-aurora', options: { ratio: '3:4', count: '2 张' } }), block)
  assert.deepEqual(summary.chips, ['模板：星云极光', '3:4', '2 张'])
})

test('describeBlockSubmission: unknown templateId falls back to the raw id chip', () => {
  const values = { ...DRAWER_VALUES, templateId: 'tpl-missing' }
  const summary = describeBlockSubmission(payloadOf(values), DRAWER_BLOCK)
  assert.equal(summary.templateName, undefined)
  assert.ok(summary.chips.includes('模板：tpl-missing'))
})

test('describeBlockSubmission: block=null degrades to readable key rows, never raw JSON', () => {
  const summary = describeBlockSubmission(payloadOf(DRAWER_VALUES, 'submit', PREFIX), null)
  assert.equal(summary.heading, '已提交配置')
  assert.equal(summary.subtitle, PREFIX)
  assert.equal(summary.templateName, undefined)
  assert.deepEqual(summary.chips, [])
  const labels = summary.rows.map((row) => row.label)
  assert.ok(labels.includes('templateId'))
  assert.ok(labels.includes('ratio'))
  assert.ok(labels.includes('resolution'))
  assert.ok(labels.includes('count'))
  assert.ok(labels.includes('title'))
  assert.ok(labels.includes('highlights'))
  const allValues = summary.rows.map((row) => row.value).join(' | ')
  assert.ok(!allValues.includes('"blockId"'))
  assert.ok(!allValues.includes('{'))
  assert.ok(summary.rows.every((row) => row.value.length <= 300))
})

test('describeBlockSubmission: truncated payload with no values yields a safe generic summary', () => {
  const payload: BlockSubmissionPayload = { prefix: PREFIX, blockId: 'poster_config_drawer_ab12', actionKey: 'submit', values: {}, truncated: true }
  const summary = describeBlockSubmission(payload, null)
  assert.equal(summary.heading, '已提交配置')
  assert.equal(summary.subtitle, PREFIX)
  assert.deepEqual(summary.rows, [])
  assert.deepEqual(summary.chips, [])
  assert.ok(!JSON.stringify(summary).includes('[块提交]'))
})

/* ----------------------------------------------------------- other block kinds */

test('describeBlockSubmission: form maps payload field labels, options and types', () => {
  const block = {
    id: 'form_1',
    type: 'form',
    meta: { title: '补充活动信息' },
    payload: {
      fields: [
        { name: 'name', label: '姓名', type: 'text' },
        { name: 'age', label: '人数', type: 'number' },
        { name: 'tags', label: '渠道', type: 'multiselect', options: [{ value: 'a', label: '线上' }, { value: 'b', label: '线下' }] },
        { name: 'agree', label: '同意条款', type: 'checkbox' },
      ],
    },
  } as unknown as BlockEnvelope
  const summary = describeBlockSubmission(payloadOf({ values: { name: '张三', age: 30, tags: ['a', 'b'], agree: true, extra: '备注' } }), block)
  assert.equal(summary.heading, '补充活动信息 · 已提交')
  assert.deepEqual(summary.rows, [
    { label: '姓名', value: '张三' },
    { label: '人数', value: '30' },
    { label: '渠道', value: '线上、线下' },
    { label: '同意条款', value: '是' },
    { label: 'extra', value: '备注' },
  ])
})

test('describeBlockSubmission: form without a block flattens inner values under raw keys', () => {
  const summary = describeBlockSubmission(payloadOf({ values: { name: '张三', age: 30, tags: ['a', 'b'] } }), null)
  assert.equal(summary.heading, '已提交配置')
  assert.deepEqual(summary.rows, [
    { label: 'name', value: '张三' },
    { label: 'age', value: '30' },
    { label: 'tags', value: 'a、b' },
  ])
})

test('describeBlockSubmission: choice maps option labels for single and multiple selections', () => {
  const block = {
    id: 'choice_1',
    type: 'choice',
    meta: { title: '选择方案' },
    payload: { options: [{ value: 'a', label: '方案 A' }, { value: 'b', label: '方案 B' }, '方案 C'] },
  } as unknown as BlockEnvelope
  const multi = describeBlockSubmission(payloadOf({ selected: ['a', 'b'] }), block)
  assert.equal(multi.heading, '选择方案 · 已提交')
  assert.equal(multi.rows[0].value, '方案 A、方案 B')
  const single = describeBlockSubmission(payloadOf({ selected: '方案 C' }), block)
  assert.equal(single.rows[0].value, '方案 C')
  const noBlock = describeBlockSubmission(payloadOf({ selected: ['a', 'b'] }), null)
  assert.equal(noBlock.rows[0].value, 'a、b')
})

test('describeBlockSubmission: confirm uses decision for the heading and shows the reason', () => {
  const block = { id: 'confirm_1', type: 'confirm', meta: { title: '确认发布' }, payload: {} } as unknown as BlockEnvelope
  const confirmed = describeBlockSubmission(payloadOf({ decision: 'confirm', reason: '内容已核对' }, 'confirm'), block)
  assert.equal(confirmed.heading, '确认发布 · 已确认')
  assert.deepEqual(confirmed.rows, [{ label: '原因', value: '内容已核对' }])
  const cancelled = describeBlockSubmission(payloadOf({ decision: 'cancel' }, 'cancel'), block)
  assert.equal(cancelled.heading, '确认发布 · 已取消')
  assert.deepEqual(cancelled.rows, [])
})

test('describeBlockSubmission: feedback maps up/down rating and reason', () => {
  const block = { id: 'feedback_1', type: 'feedback', meta: { title: '这份周报对你有帮助吗？' }, payload: {} } as unknown as BlockEnvelope
  const up = describeBlockSubmission(payloadOf({ rating: 'up' }, 'feedback'), block)
  assert.equal(up.heading, '这份周报对你有帮助吗？ · 已点赞')
  const down = describeBlockSubmission(payloadOf({ rating: 'down', reason: '数据缺失' }, 'feedback'), block)
  assert.equal(down.heading, '这份周报对你有帮助吗？ · 已点踩')
  assert.deepEqual(down.rows, [{ label: '原因', value: '数据缺失' }])
  const noTitle = describeBlockSubmission(payloadOf({ rating: 'up' }, 'feedback'), null)
  assert.equal(noTitle.heading, '已点赞')
})

test('describeBlockSubmission: cancel / deny action keys map to 已取消 / 已拒绝', () => {
  assert.match(describeBlockSubmission(payloadOf({}, 'cancel'), null).heading, /已取消/)
  assert.match(describeBlockSubmission(payloadOf({}, 'deny'), null).heading, /已拒绝/)
  const block = { id: 'auth_1', type: 'auth', meta: { title: '授权访问日历' }, payload: {} } as unknown as BlockEnvelope
  assert.match(describeBlockSubmission(payloadOf({ decision: 'deny' }, 'deny'), block).heading, /已拒绝/)
})

/* ------------------------------------------------------------- formatting */

test('describeBlockSubmission: unknown block type formats primitives, arrays and nested objects', () => {
  const long = '长'.repeat(600)
  const summary = describeBlockSubmission(
    payloadOf({
      flag: true,
      count: 3,
      tags: ['甲', '乙'],
      text: '第一行\n第二行',
      empty: '',
      nested: { a: 1, b: 'x' },
      long,
    }),
    { id: 'unknown_1', type: 'some-unknown-type', meta: {}, payload: {} } as unknown as BlockEnvelope,
  )
  assert.equal(summary.heading, '已提交配置')
  const byLabel = Object.fromEntries(summary.rows.map((row) => [row.label, row.value]))
  assert.equal(byLabel.flag, '是')
  assert.equal(byLabel.count, '3')
  assert.equal(byLabel.tags, '甲、乙')
  assert.equal(byLabel.text, '第一行 / 第二行')
  assert.equal(byLabel.empty, '—')
  assert.equal(byLabel.nested, '{"a":1,"b":"x"}')
  assert.ok(byLabel.long.length <= 300)
  assert.ok(byLabel.long.endsWith('…'))
  assert.ok(summary.rows.every((row) => row.value.length <= 300))
})

test('describeBlockSubmission: subtitle is clipped to 120 chars and strips marker residue', () => {
  const longPrefix = '提'.repeat(300)
  const summary = describeBlockSubmission(payloadOf({}, 'submit', longPrefix), null)
  assert.ok(summary.subtitle.length <= 120)
  assert.ok(summary.subtitle.endsWith('…'))
  const dirty = '请继续 [块提交] {"blockId":"abc_123","actionKey":"submit","values":{"x":"y"}}'
  const cleaned = describeBlockSubmission(payloadOf({}, 'submit', dirty), null)
  assert.ok(!cleaned.subtitle.includes('[块提交]'))
  assert.ok(!cleaned.subtitle.includes('blockId'))
  assert.equal(cleaned.subtitle, '请继续')
})

test('describeBlockSubmission: falls back to block.meta.subtitle when prefix is empty', () => {
  const summary = describeBlockSubmission(payloadOf({}, 'submit', ''), DRAWER_BLOCK)
  assert.equal(summary.subtitle, '选择模板与行程信息，确认后生成海报')
})

test('describeBlockSubmission: XSS-looking strings stay plain text and payload JSON is never dumped', () => {
  const xss = '<img src=x onerror=alert(1)>'
  const summary = describeBlockSubmission(payloadOf({ values: { title: xss } }), null)
  assert.ok(summary.rows.some((row) => row.value === xss))
  assert.ok(!JSON.stringify(summary).includes('"blockId"'))
  assert.ok(!JSON.stringify(summary).includes('actionKey'))
  const source = readFileSync(resolve(process.cwd(), 'src/components/blocks/BlockSubmissionMessage.vue'), 'utf8')
  assert.doesNotMatch(source, /v-html/)
  assert.match(source, /\{\{\s*summary\.heading\s*\}\}/)
  assert.match(source, /data-block-submission-row/)
  assert.match(source, /data-block-submission-chip/)
  assert.match(source, /data-block-submission-truncated/)
  assert.match(source, /role="group"/)
})

test('describeBlockSubmission: malformed payload / block never throws', () => {
  assert.doesNotThrow(() => describeBlockSubmission(null, null))
  assert.doesNotThrow(() => describeBlockSubmission({} as BlockSubmissionPayload, { id: 'x', type: 'config-drawer' } as BlockEnvelope))
  const summary = describeBlockSubmission(undefined, undefined)
  assert.equal(summary.heading, '已提交配置')
  assert.deepEqual(summary.rows, [])
  const cyclic: Record<string, any> = { name: 'loop' }
  cyclic.self = cyclic
  const safe = describeBlockSubmission(payloadOf(cyclic), null)
  assert.ok(safe.rows.length > 0)
})

/* --------------------------------------------------------- itinerary-plan card */

const ITINERARY_BLOCK = {
  id: 'roadbook_plan_7x3q',
  type: 'itinerary-plan',
  state: 'pending',
  meta: { title: '行程规划 · 先确认再生成路书', subtitle: '核对每日安排' },
  payload: {
    title: '云南大理丽江 5 天 4 晚慢游路书',
    trip: { destination: '云南·大理·丽江', dateRange: '2027-01-10 至 2027-01-14', days: 5, budget: '舒适', pace: '轻松', transport: '飞机', interests: ['户外', '美食'] },
    plan: {
      title: '云南大理丽江 5 天 4 晚慢游路书',
      days: [
        { day: 1, date: '2027-01-10', city: '杭州 → 大理', theme: '抵达洱海', items: [{ time: '上午', title: '杭州飞往大理', kind: 'traffic' }, { title: '洱海边酒店入住', kind: 'stay' }] },
        { day: 2, date: '2027-01-11', city: '大理', theme: '环洱海', items: [{ title: '洱海生态廊道骑行', kind: 'spot' }] },
      ],
    },
  },
} as unknown as BlockEnvelope

const ITINERARY_EDITED_VALUES = {
  decision: 'confirm',
  plan: {
    title: '云南大理丽江 5 天 4 晚慢游路书（手改版）',
    days: [
      { day: 1, date: '2027-01-10', city: '杭州 → 大理', theme: '抵达春城 · 手改主题', items: [{ title: '抵达昆明长水机场（手改标题）', kind: 'show' }, { title: '洱海日落摄影点', kind: 'spot' }] },
      { day: 2, date: '2027-01-11', city: '大理', theme: '环洱海', items: [{ title: '洱海生态廊道骑行', kind: 'spot' }] },
    ],
  },
  trip: { destination: '云南·大理·丽江（手改）', dateRange: '2027-01-10 至 2027-01-14', days: 2, budget: '品质', pace: '轻松', transport: '包车', interests: ['美食', '户外', '摄影'] },
}

test('describeBlockSubmission: itinerary-plan hand-edited confirm shows chips + day rows, never raw plan JSON', () => {
  const summary = describeBlockSubmission(payloadOf(ITINERARY_EDITED_VALUES, 'confirm', '我已确认行程规划'), ITINERARY_BLOCK)
  assert.equal(summary.heading, '行程规划 · 先确认再生成路书 · 已确认')
  assert.equal(summary.subtitle, '我已确认行程规划')
  assert.ok(summary.chips.includes('已手动编辑行程'))
  assert.ok(summary.chips.includes('目的地：云南·大理·丽江（手改）'))
  assert.ok(summary.chips.includes('2 天 · 3 项安排'))
  assert.ok(summary.chips.includes('预算：品质'))
  assert.ok(summary.chips.includes('交通：包车'))
  assert.ok(summary.chips.includes('兴趣：美食、户外、摄影'))
  const rows = summary.rows.map((row) => row.label)
  assert.deepEqual(rows, ['行程标题', '日期', '第 1 天', '第 2 天'])
  assert.equal(summary.rows[0].value, '云南大理丽江 5 天 4 晚慢游路书（手改版）')
  assert.equal(summary.rows[2].value, '2027-01-10 · 杭州 → 大理 · 抵达春城 · 手改主题 · 2 项安排')
  assert.equal(summary.rows[3].value, '2027-01-11 · 大理 · 环洱海 · 2 项安排'.replace('2 项', '1 项'))
  const all = summary.rows.map((row) => row.value).join(' | ')
  assert.ok(!all.includes('{'))
  assert.ok(!all.includes('"day"'))
  assert.ok(summary.rows.every((row) => row.value.length <= 300))
})

test('describeBlockSubmission: itinerary-plan revise shows the feedback row and falls back to the payload plan', () => {
  const summary = describeBlockSubmission(payloadOf({ feedback: '第 2 天太赶，想轻松一点' }, 'revise', '我提交了修改意见'), ITINERARY_BLOCK)
  assert.equal(summary.subtitle, '我提交了修改意见')
  assert.ok(!summary.chips.includes('已手动编辑行程'))
  assert.ok(summary.chips.includes('目的地：云南·大理·丽江'))
  assert.ok(summary.chips.includes('2 天 · 3 项安排'))
  assert.ok(summary.chips.includes('预算：舒适'))
  const byLabel = Object.fromEntries(summary.rows.map((row) => [row.label, row.value]))
  assert.equal(byLabel['修改意见'], '第 2 天太赶，想轻松一点')
  assert.equal(byLabel['第 1 天'], '2027-01-10 · 杭州 → 大理 · 抵达洱海 · 2 项安排')
})

test('describeBlockSubmission: itinerary-plan with block=null still recognises a hand-edited plan shape', () => {
  const summary = describeBlockSubmission(payloadOf(ITINERARY_EDITED_VALUES, 'confirm', '已确认'), null)
  assert.ok(summary.chips.includes('已手动编辑行程'))
  assert.ok(summary.rows.some((row) => row.label === '第 1 天'))
  assert.ok(!summary.rows.some((row) => row.label === 'plan' || row.label === 'trip'))
})
