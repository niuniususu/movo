import assert from 'node:assert/strict'
import { createExecutionStoreV3 } from '../src/features/execution-v3/stores/executionStore'
import type { ExecutionEventV3 } from '../src/features/execution-v3/domain/protocol'
import {
  aggregateToolTrace,
  aggregateToolTraceView,
  formatToolTraceDuration,
  redactTraceText,
  summarizeToolArgs,
  summarizeToolResult,
} from '../src/components/chat/trace/toolCallTrace'

let sequence = 0
function event(overrides: Partial<ExecutionEventV3>): ExecutionEventV3 {
  sequence += 1
  return {
    v: 3,
    event_id: `trace_event_${sequence}`,
    id: `trace_event_${sequence}`,
    ts: 1000,
    type: 'item.started',
    revision: sequence,
    payload: {},
    ...overrides,
  }
}

// 1. A turn with two successful calls, one failed call and one still running.
{
  const store = createExecutionStoreV3()
  store.applyEvent(event({ type: 'run.started', ts: 1000 }))
  store.applyEvent(event({
    type: 'item.started', item_kind: 'tool', item_id: 'call_a', ts: 1100,
    payload: { name: 'knowledge_search', display_name: '知识库检索', args: { query: '合同生效条款', top_k: 5 } },
  }))
  store.applyEvent(event({
    type: 'item.completed', item_kind: 'tool', item_id: 'call_a', ts: 1600,
    payload: { name: 'knowledge_search', display_name: '知识库检索', status: 'succeeded', ok: true, result_summary: '找到 3 条相关条款' },
  }))
  store.applyEvent(event({
    type: 'item.started', item_kind: 'tool', item_id: 'call_b', ts: 1700,
    payload: { name: 'artifact_export', display_name: '导出交付物', args: { filename: '合同生效条款.docx', format: 'docx', markdown: '合同自双方签字盖章之日起生效。' } },
  }))
  store.applyEvent(event({
    type: 'item.completed', item_kind: 'tool', item_id: 'call_b', ts: 2500,
    payload: {
      name: 'artifact_export', display_name: '导出交付物', status: 'succeeded', ok: true,
      result_summary: '{"success":true,"artifact":{"type":"docx","filename":"合同生效条款.docx","title":"分析报告"}}',
      artifacts: [{ type: 'docx', filename: '合同生效条款.docx' }],
    },
  }))
  store.applyEvent(event({
    type: 'item.started', item_kind: 'tool', item_id: 'call_c', ts: 2600,
    payload: { name: 'run_script', display_name: '运行脚本', args: { command: 'python check.py --token abc123', description: '校验条款' } },
  }))
  store.applyEvent(event({
    type: 'item.failed', item_kind: 'tool', item_id: 'call_c', ts: 3000,
    payload: { name: 'run_script', display_name: '运行脚本', status: 'failed', ok: false, error: 'SyntaxError: invalid syntax' },
  }))
  store.applyEvent(event({
    type: 'item.started', item_kind: 'tool', item_id: 'call_d', ts: 3100,
    payload: { name: 'web_search', display_name: '网页搜索', args: { query: '生效条款' } },
  }))

  const view = aggregateToolTraceView(store.state, 4100)
  assert.equal(view.total, 4)
  assert.equal(view.running, 1)
  assert.equal(view.failed, 1)
  assert.deepEqual(view.steps.map((step) => step.id), ['call_a', 'call_b', 'call_c', 'call_d'])
  assert.deepEqual(view.steps.map((step) => step.status), ['done', 'done', 'failed', 'running'])
  assert.equal(view.steps[0].name, '知识库检索')
  assert.equal(view.steps[0].durationMs, 500)
  assert.equal(view.steps[0].argsSummary, 'query: 合同生效条款 · top_k: 5')
  assert.equal(view.steps[0].resultSummary, '找到 3 条相关条款')
  assert.equal(view.steps[1].durationMs, 800)
  assert.equal(view.steps[1].resultSummary, '合同生效条款.docx')
  assert.match(view.steps[1].argsSummary, /filename: 合同生效条款\.docx/)
  assert.match(view.steps[1].argsSummary, /format: docx/)
  assert.equal(view.steps[2].errorSummary, 'SyntaxError: invalid syntax')
  assert.equal(view.steps[2].durationMs, 400)
  assert.doesNotMatch(view.steps[2].argsSummary, /abc123/)
  assert.equal(view.steps[3].durationMs, 1000)
  assert.equal(view.steps[3].resultSummary, '')
  assert.equal(view.durationMs, 500 + 800 + 400 + 1000)
  assert.equal(formatToolTraceDuration(view.durationMs), '2.7s')
  assert.equal(formatToolTraceDuration(350), '350ms')
  assert.equal(formatToolTraceDuration(0), '0ms')
  assert.equal(formatToolTraceDuration(65_000), '1m 5s')
  assert.equal(formatToolTraceDuration(null), '')

  // Same store rebuilt from persisted events (session reload / replay path).
  // A finalized turn also persists run.completed, which closes the open call.
  const replayed = createExecutionStoreV3([
    ...store.state.rawEvents,
    event({ type: 'run.completed', ts: 4100 }),
  ])
  const replayedView = aggregateToolTraceView(replayed.state, 4100)
  assert.equal(replayedView.steps[3].status, 'done')
  assert.equal(replayedView.steps[3].rawStatus, 'completed')
  assert.equal(replayedView.steps[3].durationMs, null)
  assert.deepEqual(
    replayedView.steps.slice(0, 3).map((step) => [step.id, step.status, step.durationMs, step.argsSummary, step.resultSummary, step.errorSummary]),
    view.steps.slice(0, 3).map((step) => [step.id, step.status, step.durationMs, step.argsSummary, step.resultSummary, step.errorSummary]),
  )
}

// 2. A turn without tool calls produces no trace at all.
{
  const store = createExecutionStoreV3()
  store.applyEvent(event({ type: 'run.started' }))
  store.applyEvent(event({ type: 'item.delta', item_kind: 'final_answer', item_id: 'answer', payload: { text: '你好' } }))
  store.applyEvent(event({ type: 'item.completed', item_kind: 'final_answer', item_id: 'answer', payload: { text: '你好', provisional: false } }))
  store.applyEvent(event({ type: 'run.completed' }))
  const view = aggregateToolTraceView(store.state)
  assert.equal(view.total, 0)
  assert.equal(view.durationMs, null)
  assert.deepEqual(view.steps, [])
}

// 3. Structural code-dispatch parents are absorbed into their visible child calls.
{
  const store = createExecutionStoreV3()
  store.applyEvent(event({
    type: 'item.started', item_kind: 'tool', item_id: 'run_code', ts: 100,
    payload: { name: 'run_code', display_name: '执行代码', args: { code: 'ls' } },
  }))
  store.applyEvent(event({
    type: 'item.started', item_kind: 'tool', item_id: 'child', ts: 110,
    payload: { name: 'bash', display_name: '执行命令', code_dispatch: true, parent_call_id: 'run_code', root_call_id: 'run_code', args: { command: 'ls -la' } },
  }))
  store.applyEvent(event({
    type: 'item.completed', item_kind: 'tool', item_id: 'child', ts: 210,
    payload: { name: 'bash', display_name: '执行命令', code_dispatch: true, parent_call_id: 'run_code', root_call_id: 'run_code', ok: true, result_summary: 'README.md' },
  }))
  store.applyEvent(event({
    type: 'item.completed', item_kind: 'tool', item_id: 'run_code', ts: 220,
    payload: { name: 'run_code', display_name: '执行代码', ok: true, result_summary: '{"success":true}' },
  }))
  const steps = aggregateToolTrace(store.state, 500)
  assert.equal(steps.length, 1)
  assert.equal(steps[0].id, 'child')
  assert.equal(steps[0].name, '执行命令')
  assert.equal(steps[0].argsSummary, 'command: ls -la')
  assert.equal(steps[0].resultSummary, 'README.md')
}

// 4. Secret redaction in arguments and results.
{
  assert.equal(redactTraceText('Authorization: Bearer abc.def-123'), 'Authorization: [已隐藏]')
  assert.equal(redactTraceText('curl -H "X-Api-Key: zzz" --token abc123'), 'curl -H "X-Api-Key: [已隐藏]" --token [已隐藏]')
  assert.equal(redactTraceText('https://user:pass@example.com/a'), 'https://[已隐藏]@example.com/a')
  const args = summarizeToolArgs({
    query: '合同',
    api_key: 'secret-key',
    nested: { authorization: 'Bearer xyz', safe: 'ok' },
    headers: 'Authorization: Bearer topsecret',
    command: 'curl -H "X-Api-Key: zzz" https://example.com',
  })
  assert.match(args, /query: 合同/)
  assert.match(args, /"safe":"ok"/)
  assert.doesNotMatch(args, /secret-key/)
  assert.doesNotMatch(args, /xyz/)
  assert.doesNotMatch(args, /topsecret/)
  assert.doesNotMatch(args, /zzz/)
  assert.equal(summarizeToolArgs('{"path":"a/b.md"}'), 'path: a/b.md')
  assert.equal(summarizeToolArgs(undefined), '')
  assert.equal(summarizeToolResult('', { artifacts: [{ filename: '报告.pdf' }, { filename: '报告.pdf' }] }), '报告.pdf')
  assert.equal(summarizeToolResult('{"success":true,"summary":"已生成报告"}'), '已生成报告')
  assert.equal(summarizeToolResult('纯文本结果'), '纯文本结果')
  const long = summarizeToolResult('x'.repeat(500))
  assert.equal(Array.from(long).length, 201)
  assert.ok(long.endsWith('…'))
}

console.log('tool-call-trace: all assertions passed')
