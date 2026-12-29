import assert from 'node:assert/strict'
import test from 'node:test'
import { describeBlockSubmission, type BlockSubmissionPayload } from '../src/blocks/blockSubmission'
import { assessConfigPresentation, CONFIG_INLINE_MAX_ITEMS } from '../src/blocks/configPresentation'
import type { BlockEnvelope } from '../src/blocks/types'

function sub(values: Record<string, any>, actionKey: string): BlockSubmissionPayload {
  return { prefix: '', blockId: 'blk_test_123', actionKey, values }
}

test('component event receipt: readable Chinese labels and flattened data, no raw JSON', () => {
  const block = {
    id: 'gatecomp_e2e', type: 'component', meta: { title: '投标审校看板' },
    payload: { componentId: 'bid-review', title: '投标审校看板' },
  } as unknown as BlockEnvelope
  const summary = describeBlockSubmission(
    sub({ componentId: 'bid-review', action: 'confirm', data: { ticketId: 'bid-20261226-18BD7FFC', version: 2 } }, 'confirm'),
    block,
  )
  assert.equal(summary.heading, '投标审校看板 · 已确认')
  assert.deepEqual(summary.rows, [
    { label: '组件', value: '投标审校看板' },
    { label: '操作', value: '确认' },
    { label: '单据编号', value: 'bid-20261226-18BD7FFC' },
    { label: '版本', value: '2' },
  ])
  const values = summary.rows.map((row) => row.value).join(' | ')
  assert.ok(!values.includes('{'))
  assert.ok(!('componentId' in Object.fromEntries(summary.rows.map((r) => [r.label, r.value]))))
})

test('component event receipt: choose action falls back gracefully when block lookup fails', () => {
  const summary = describeBlockSubmission(
    sub({ componentId: 'trip-options', action: 'choose', data: { optionId: 'A' } }, 'choose'),
    null,
  )
  assert.equal(summary.heading, '已选择')
  assert.deepEqual(summary.rows, [
    { label: '组件', value: 'trip-options' },
    { label: '操作', value: '选择方案' },
    { label: '方案', value: 'A' },
  ])
})

test('a2ui event receipt: localised labels, formatted time and context rows', () => {
  const block = {
    id: 'a2ui_call_x', type: 'a2ui', meta: { title: '1 月首周销售速览' },
    payload: { presentation: 'card' },
  } as unknown as BlockEnvelope
  const summary = describeBlockSubmission(
    sub({
      surfaceId: 'jan-week1-sales',
      sourceComponentId: 'publishButton',
      timestamp: 1767000000000,
      context: { decision: 'publish' },
      userMessage: '确认发布这份周报',
    }, 'publish_weekly_report'),
    block,
  )
  assert.equal(summary.heading, '1 月首周销售速览 · 已提交')
  const byLabel = Object.fromEntries(summary.rows.map((row) => [row.label, row.value]))
  assert.equal(byLabel['触发组件'], 'publishButton')
  assert.equal(byLabel['界面'], 'jan-week1-sales')
  assert.match(byLabel['提交时间'], /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/)
  assert.equal(byLabel['补充说明'], '确认发布这份周报')
  assert.ok(summary.rows.some((row) => row.label === '决定'))
  assert.equal(summary.rows.some((row) => ['surfaceId', 'sourceComponentId', 'timestamp', 'context', 'userMessage'].includes(row.label)), false)
})

test('config presentation: small config renders inline, large config opens the drawer', () => {
  const small = assessConfigPresentation({
    steps: [
      { kind: 'template-gallery', items: [{ id: 'tpl-a', name: '默认模板' }] },
      { kind: 'form', fields: [{ name: 'title', label: '标题', type: 'text', required: true }, { name: 'ratio', label: '比例', type: 'select', options: [{ value: '1:1', label: '方图' }, { value: '4:3', label: '横图' }] }] },
    ],
  })
  assert.equal(CONFIG_INLINE_MAX_ITEMS, 4)
  assert.equal(small.inline, true)
  assert.equal(small.items, 2)
  assert.equal(small.defaultTemplateId, 'tpl-a')
  assert.equal(small.formFields[0].required, true)
  // Optional select fields start empty (same as ConfigDrawer); optionFields start at their first option.
  assert.equal(small.formFields[1].initial, '')
  const withOptions = assessConfigPresentation({ steps: [{ kind: 'template-gallery', items: [{ id: 't' }], optionFields: [{ name: 'ratio', label: '比例', type: 'select', options: [{ value: '1:1', label: '方图' }] }] }, { kind: 'form', fields: [{ name: 'title', label: '标题' }] }] })
  assert.equal(withOptions.inline, true)
  assert.equal(withOptions.optionFields[0].initial, '1:1')

  const large = assessConfigPresentation({
    steps: [
      { kind: 'template-gallery', items: [{ id: 'a' }, { id: 'b' }, { id: 'c' }], optionFields: [{ name: 'ratio' }, { name: 'resolution' }, { name: 'count' }] },
      { kind: 'form', fields: Array.from({ length: 7 }, (_, i) => ({ name: `f${i}`, label: `字段${i}` })) },
    ],
  })
  assert.equal(large.inline, false)
  assert.equal(large.items, 11)
})

test('config presentation: threshold boundary and recommended template', () => {
  const fields = (n: number) => Array.from({ length: n }, (_, i) => ({ name: `f${i}`, label: `字段${i}` }))
  const single = { kind: 'form', fields: fields(4) }
  assert.equal(assessConfigPresentation({ steps: [single] }).inline, true)
  assert.equal(assessConfigPresentation({ steps: [{ kind: 'form', fields: fields(5) }] }).inline, false)
  // Two templates count as one extra choice item: 4 fields + 2 templates → 5 → drawer.
  const mixed = assessConfigPresentation({
    steps: [
      { kind: 'template-gallery', items: [{ id: 'a' }, { id: 'b' }] },
      { kind: 'form', fields: fields(4) },
    ],
  })
  assert.equal(mixed.items, 5)
  assert.equal(mixed.inline, false)
  const rec = assessConfigPresentation({ steps: [{ kind: 'template-gallery', items: [{ id: 'a' }, { id: 'b', recommended: true }] }, { kind: 'form' }] })
  assert.equal(rec.defaultTemplateId, 'b')
  const empty = assessConfigPresentation({})
  assert.equal(empty.inline, false)
  assert.equal(empty.items, 0)
})

test('a2ui event receipt: resolves the clicked button label and surface title from the block payload', () => {
  const block = {
    id: 'a2ui_call_gate', type: 'a2ui', meta: { title: '阶段一 · 确认评审' },
    payload: {
      surfaces: [{
        surfaceId: 'gate-review',
        components: {
          title: { component: 'Text', text: '阶段一 · 确认评审' },
          confirmButton: { component: 'Button', child: 'confirmLabel' },
          confirmLabel: { component: 'Text', text: '确认评审，进入下一阶段' },
        },
      }],
    },
  } as unknown as BlockEnvelope
  const summary = describeBlockSubmission(
    sub({ surfaceId: 'gate-review', sourceComponentId: 'confirmButton', timestamp: 1767000000000, context: { decision: 'confirm' } }, 'confirm_review'),
    block,
  )
  const byLabel = Object.fromEntries(summary.rows.map((row) => [row.label, row.value]))
  assert.equal(byLabel['触发组件'], '确认评审，进入下一阶段')
  assert.equal(byLabel['界面'], '阶段一 · 确认评审')
  assert.equal(byLabel['决定'], '确认')
})