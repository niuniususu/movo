/**
 * Pure-logic tests for the drawer trigger presentation + the per-scope candidate list
 * (itinerary-plan moved into the drawer, top-right dropdown for several drawers).
 * Run: node esbuild tests/drawer-trigger.test.ts --bundle --platform=node --format=esm --outfile=.tmp-drawer-trigger.test.mjs && node .tmp-drawer-trigger.test.mjs
 */
import assert from 'node:assert/strict'
import test from 'node:test'
import {
  clearDrawerCandidates,
  drawerCandidatesForScope,
  publishDrawerCandidate,
  withdrawDrawerCandidate,
} from '../src/blocks/drawerRegistry'
import {
  drawerStateKey,
  drawerTriggerView,
  isDrawerBlockType,
} from '../src/blocks/drawerPresentation'

const configBlock = (patch: Record<string, any> = {}) => ({
  id: 'roadbook_config_drawer_a1b2',
  type: 'config-drawer',
  state: 'pending',
  meta: { title: '路书配置', subtitle: '选择路书模板并核对需求' },
  payload: { entryLabel: '路书配置' },
  ...patch,
})

const planBlock = (patch: Record<string, any> = {}) => ({
  id: 'roadbook_plan_a1b2',
  type: 'itinerary-plan',
  state: 'pending',
  meta: { title: '行程规划 · 先确认再生成路书', subtitle: '核对每日安排' },
  payload: { title: '云南大理丽江 5 天 4 晚路书', plan: { days: [] } },
  ...patch,
})

test('only config-drawer and itinerary-plan are drawer-type blocks', () => {
  assert.equal(isDrawerBlockType('config-drawer'), true)
  assert.equal(isDrawerBlockType('itinerary-plan'), true)
  assert.equal(isDrawerBlockType('outline-plan'), false)
  assert.equal(isDrawerBlockType('form'), false)
  assert.equal(isDrawerBlockType(undefined), false)
})

test('config-drawer trigger view: entryLabel, hint and state labels', () => {
  const view = drawerTriggerView(configBlock())
  assert.ok(view)
  assert.equal(view!.blockId, 'roadbook_config_drawer_a1b2')
  assert.equal(view!.blockType, 'config-drawer')
  assert.equal(view!.label, '路书配置')
  assert.equal(view!.hint, '选择路书模板并核对需求')
  assert.equal(view!.state, 'pending')
  assert.equal(view!.stateLabel, '待配置')
  assert.equal(drawerTriggerView(configBlock({ state: 'submitted' }))!.stateLabel, '已提交')
  assert.equal(drawerTriggerView(configBlock({ state: 'done' }))!.stateLabel, '已完成')
  assert.equal(drawerTriggerView(configBlock({ state: 'failed' }))!.stateLabel, '失败')
  // empty state → pending; missing entryLabel falls back to the meta title.
  const bare = drawerTriggerView({ id: 'c1', type: 'config-drawer', state: '', meta: { title: '海报配置' }, payload: {} })!
  assert.equal(bare.state, 'pending')
  assert.equal(bare.stateLabel, '待配置')
  assert.equal(bare.label, '海报配置')
  assert.equal(bare.hint, '')
})

test('itinerary-plan trigger view: fixed 行程规划 label and confirm / revise states', () => {
  const view = drawerTriggerView(planBlock())
  assert.ok(view)
  assert.equal(view!.label, '行程规划')
  assert.equal(view!.hint, '行程规划 · 先确认再生成路书')
  assert.equal(view!.state, 'pending')
  assert.equal(view!.stateLabel, '待确认')
  assert.equal(drawerTriggerView(planBlock({ state: 'submitted', response: { actionKey: 'confirm' } }))!.stateLabel, '已确认')
  assert.equal(drawerTriggerView(planBlock({ state: 'submitted', response: { actionKey: 'revise' } }))!.stateLabel, '已提意见')
  assert.equal(drawerTriggerView(planBlock({ state: 'running' }))!.stateLabel, '处理中')
  assert.equal(drawerTriggerView(planBlock({ state: 'done' }))!.stateLabel, '已完成')
  assert.equal(drawerTriggerView(planBlock({ state: 'failed' }))!.stateLabel, '失败')
  assert.equal(drawerTriggerView(planBlock({ state: 'expired' }))!.stateLabel, '已过期')
  assert.equal(drawerTriggerView(planBlock({ state: 'cancelled' }))!.stateLabel, '已取消')
})

test('itinerary-plan hint falls back to meta.subtitle and the plan title', () => {
  const a = drawerTriggerView(planBlock({ meta: { title: '' }, payload: { title: '', plan: { title: '大理 4 日' } } }))!
  assert.equal(a.hint, '大理 4 日')
  const b = drawerTriggerView(planBlock({ meta: { title: '', subtitle: '核对每日安排' } }))!
  assert.equal(b.hint, '核对每日安排')
  const c = drawerTriggerView({ id: 'p', type: 'itinerary-plan' })!
  assert.equal(c.label, '行程规划')
  assert.equal(c.state, 'pending')
  assert.equal(c.stateLabel, '待确认')
})

test('drawerTriggerView rejects non-drawer blocks and blocks without an id', () => {
  assert.equal(drawerTriggerView({ id: 'x', type: 'metrics' }), null)
  assert.equal(drawerTriggerView({ type: 'itinerary-plan' }), null)
  assert.equal(drawerTriggerView({ id: '   ', type: 'config-drawer' }), null)
  assert.equal(drawerTriggerView(null), null)
  assert.equal(drawerTriggerView('config-drawer'), null)
})

test('drawerStateKey defaults empty states to pending', () => {
  assert.equal(drawerStateKey(''), 'pending')
  assert.equal(drawerStateKey(null), 'pending')
  assert.equal(drawerStateKey('submitted'), 'submitted')
})

test('drawerCandidatesForScope lists newest first, then seq desc, then blockId', () => {
  clearDrawerCandidates()
  publishDrawerCandidate({ blockId: 'cfg', sessionId: 's1', updatedAt: 1000, seq: 3, state: 'submitted', blockType: 'config-drawer', label: '路书配置', hint: '', stateLabel: '已提交' })
  publishDrawerCandidate({ blockId: 'plan-b', sessionId: 's1', updatedAt: 2000, seq: 1, state: 'pending', blockType: 'itinerary-plan', label: '行程规划', hint: '第二版', stateLabel: '待确认' })
  publishDrawerCandidate({ blockId: 'plan-a', sessionId: 's1', updatedAt: 2000, seq: 1, state: 'pending', blockType: 'itinerary-plan', label: '行程规划', hint: '第一版', stateLabel: '待确认' })
  publishDrawerCandidate({ blockId: 'other', sessionId: 's2', updatedAt: 9999, seq: 9, blockType: 'config-drawer' })
  const list = drawerCandidatesForScope('s1')
  assert.deepEqual(list.map((c) => c.blockId), ['plan-a', 'plan-b', 'cfg'])
  assert.equal(list.length, 3)
  assert.equal(list[0].label, '行程规划')
  assert.equal(list[0].hint, '第一版')
  assert.equal(list[0].stateLabel, '待确认')
  assert.equal(list[0].blockType, 'itinerary-plan')
  assert.equal(list[2].label, '路书配置')
  assert.equal(drawerCandidatesForScope('s2').length, 1)
  assert.deepEqual(drawerCandidatesForScope('nope'), [])
})

test('drawerCandidatesForScope reflects re-publish, withdraw and missing metadata', () => {
  clearDrawerCandidates()
  publishDrawerCandidate({ blockId: 'cfg', sessionId: 's1', updatedAt: 1000, seq: 1 })
  publishDrawerCandidate({ blockId: 'plan', sessionId: 's1', updatedAt: 1500, seq: 1, blockType: 'itinerary-plan' })
  let list = drawerCandidatesForScope('s1')
  assert.deepEqual(list.map((c) => c.blockId), ['plan', 'cfg'])
  assert.equal(list[1].label, '')
  assert.equal(list[1].stateLabel, '')
  // A submitted config is refreshed with newer updatedAt → moves to the top.
  publishDrawerCandidate({ blockId: 'cfg', sessionId: 's1', updatedAt: 3000, seq: 2, state: 'submitted', label: '路书配置', stateLabel: '已提交' })
  list = drawerCandidatesForScope('s1')
  assert.deepEqual(list.map((c) => c.blockId), ['cfg', 'plan'])
  assert.equal(list[0].stateLabel, '已提交')
  withdrawDrawerCandidate('s1', 'plan')
  assert.deepEqual(drawerCandidatesForScope('s1').map((c) => c.blockId), ['cfg'])
  withdrawDrawerCandidate('s1', 'cfg')
  assert.deepEqual(drawerCandidatesForScope('s1'), [])
})
