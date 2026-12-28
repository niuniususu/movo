import assert from 'node:assert/strict'
import { labels } from '../src/locales/memory'
import {
  formatMemoryTime, kindLabel, normalizeMemoryState, originLabel, sourceSummary, sourceTitle, statusLabel, statusTone,
} from '../src/components/settings/memoryPresentation'

assert.deepEqual(Object.keys(labels.zh).sort(), Object.keys(labels.en).sort(), 'zh/en label keys must match')

assert.equal(kindLabel('preference', 'zh'), '偏好')
assert.equal(kindLabel('experience', 'zh'), '经历')
assert.equal(kindLabel('self_assessment', 'en'), 'Self-assessment')
assert.equal(kindLabel('mystery_kind', 'zh'), '其他')
assert.equal(kindLabel('__proto__', 'en'), 'Other')
assert.equal(kindLabel(null, 'zh'), '其他')

assert.equal(originLabel('automatic', 'zh'), '自动学习')
assert.equal(originLabel('manual', 'en'), 'Manual')
assert.equal(originLabel('legacy', 'zh'), '旧版摘要')
assert.equal(originLabel('something-else', 'en'), 'Unknown source')

assert.equal(statusLabel({ status: 'active', confirmed: false }, 'zh'), '生效中')
assert.equal(statusLabel({ status: 'active', confirmed: true }, 'zh'), '已确认')
assert.equal(statusLabel({ status: 'provisional', confirmed: false }, 'en'), 'Provisional')
assert.equal(statusLabel({ status: 'unresolved', confirmed: false }, 'zh'), '存在冲突')
assert.equal(statusLabel(undefined, 'en'), 'Active')
assert.equal(statusTone({ status: 'unresolved' }), 'tone-danger')
assert.equal(statusTone({ status: 'provisional' }), 'tone-warn')
assert.equal(statusTone({ status: 'active', confirmed: true }), 'tone-ok')
assert.equal(statusTone({ status: 'active', confirmed: false }), 'tone-muted')

assert.equal(formatMemoryTime(null, 'zh'), '')
assert.equal(formatMemoryTime('not-a-date', 'zh'), '')
assert.match(formatMemoryTime('2026-12-18T12:00:00+00:00', 'en'), /2026/)

const source = {
  session_id: 's1', title: 'Budget review', time: '2026-12-18T12:00:00+00:00',
  kind: 'preference', status: 'active', support: 2, confirmed: true,
  outcome: null, quote: 'Keep it brief', episode: 'Shorter updates',
}
const summary = sourceSummary(source, 'zh')
assert.match(summary, /^Budget review · /)
assert.match(summary, /偏好/)
assert.match(summary, /已确认/)
assert.match(summary, /支持 2 次/)
assert.equal(sourceTitle({ ...source, title: null }, 'en'), 'Untitled chat')
assert.equal(sourceTitle({ ...source, title: null, session_id: null }, 'en'), '')
assert.equal(sourceTitle({ ...source, title: '  Named  ' }, 'en'), 'Named')
const quiet = sourceSummary({ ...source, title: null, support: 1 }, 'en')
assert.ok(quiet.startsWith('Untitled chat · '))
assert.ok(!quiet.includes('Supported'))
const noChat = sourceSummary({ ...source, title: null, session_id: null, kind: 'mystery_kind', support: 0 }, 'zh')
assert.ok(!noChat.includes('未命名对话'))
assert.match(noChat, /其他/)
assert.equal(sourceSummary({ ...source, title: null, session_id: null, time: null, kind: null, support: 0, confirmed: false }, 'en'), 'Active')

const legacy = normalizeMemoryState({ enabled: true, version: 4, summary: 'Legacy line' })
assert.deepEqual(legacy, { enabled: true, version: 4, summary: 'Legacy line', items: [] })
const bare = normalizeMemoryState(null)
assert.deepEqual(bare, { enabled: false, version: 0, summary: '', items: [] })
const state = normalizeMemoryState({
  enabled: true, version: 2, summary: 'Line',
  items: [
    { id: 'a', headline: 'Line', content: 'Detail', kind: 'preference', origin: 'automatic', status: 'active', support: 2, confirmed: true, core: true, edited: false, episode: 'Why', updated: '2026-12-18T12:00:00+00:00', sources: [source] },
    { id: 'b', content: 'Content fallback' },
    { id: 'bad' },
    { content: 'Missing id' },
  ],
})
assert.deepEqual(state.items.map(item => item.id), ['a', 'b'])
assert.equal(state.items[1].headline, 'Content fallback')
assert.equal(state.items[1].origin, 'unknown')
assert.equal(state.items[1].status, 'active')
assert.deepEqual(state.items[1].sources, [])
assert.equal(state.items[0].sources.length, 1)
assert.equal(state.items[0].sources[0].title, 'Budget review')

console.log('Memory presentation checks passed')