/**
 * Regression guards for conversational config edits:
 *
 * A chat edit (`business_pack_update_block`) resets the edited interaction
 * block to pending (未提交) and keeps the linked configuration in sync. The UI
 * must follow without a page reload: the old message's card/drawer/receipt
 * re-fetch the block, the form shows the new server values, and the receipt
 * shows the updated configuration with a 未提交 heading.
 */
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import test from 'node:test'
import { currentBlockValues, describeBlockSubmission } from '../src/blocks/blockSubmission'
import {
  blockChangeTick,
  conversationBlocksTick,
  notifyBlockChanged,
  requestConversationBlocksRefresh,
  resetBlockRefreshBus,
} from '../src/blocks/refreshBus'
import type { BlockEnvelope } from '../src/blocks/types'

const read = (path: string): string => readFileSync(resolve(process.cwd(), path), 'utf8')

const drawer = {
  id: 'cfg-1',
  type: 'config-drawer',
  family: 'interaction',
  state: 'pending',
  meta: { title: '设计需求确认 · 社媒营销' },
  payload: {
    steps: [
      {
        id: 'template',
        kind: 'template-gallery',
        items: [
          { id: 'tpl-a', name: '旧风格' },
          { id: 'tpl-b', name: '小红书笔记封面', recommended: true },
        ],
        optionFields: [
          { name: 'ratio', label: '比例', value: '1:1' },
          { name: 'count', label: '张数', initial: '2' },
        ],
      },
      {
        id: 'config',
        kind: 'form',
        fields: [
          { name: 'title', label: '主标题', value: '123木偶人' },
          { name: 'subtitle', label: '副标题', value: '一键出发 去吹风' },
        ],
      },
    ],
  },
} as unknown as BlockEnvelope

test('currentBlockValues rebuilds the edited config-drawer values from its payload', () => {
  const values = currentBlockValues(drawer)
  assert.equal(values.templateId, 'tpl-b')
  assert.deepEqual(values.options, { ratio: '1:1', count: '2' })
  assert.deepEqual(values.fields, { title: '123木偶人', subtitle: '一键出发 去吹风' })
})

test('the submission receipt shows the updated config with a 未提交 heading while pending', () => {
  const values = currentBlockValues(drawer)
  const summary = describeBlockSubmission(
    { prefix: '', blockId: 'cfg-1', actionKey: 'submit', values },
    drawer,
    { verb: '未提交', subtitle: '配置已在对话中修改，确认后才会生效' },
  )
  assert.equal(summary.heading, '设计需求确认 · 社媒营销 · 未提交')
  assert.equal(summary.subtitle, '配置已在对话中修改，确认后才会生效')
  assert.ok(summary.rows.some((row) => row.label === '主标题' && row.value === '123木偶人'))
  assert.ok(summary.chips.includes('模板：小红书笔记封面'))
  // Without a block title the fallback heading is still explicit.
  const fallback = describeBlockSubmission(
    { prefix: '', blockId: 'cfg-1', actionKey: 'submit', values },
    null,
    { verb: '未提交' },
  )
  assert.equal(fallback.heading, '未提交配置')
})

test('conversation-level refresh ticks are per conversation and monotonic', () => {
  resetBlockRefreshBus()
  assert.equal(conversationBlocksTick('conv-a'), 0)
  requestConversationBlocksRefresh('conv-a')
  assert.equal(conversationBlocksTick('conv-a'), 1)
  assert.equal(conversationBlocksTick('conv-b'), 0)
  requestConversationBlocksRefresh('conv-a')
  assert.equal(conversationBlocksTick('conv-a'), 2)
  notifyBlockChanged('cfg-1')
  assert.equal(blockChangeTick('cfg-1'), 1)
  assert.equal(blockChangeTick('cfg-other'), 0)
  requestConversationBlocksRefresh('')
  assert.equal(conversationBlocksTick(''), 0)
  resetBlockRefreshBus()
})

test('ChatBlocks refreshes its blocks when a turn ends or the conversation tick changes', () => {
  const host = read('src/components/blocks/ChatBlocks.vue')
  assert.match(host, /import\s*\{[\s\S]{0,200}conversationBlocksTick,[\s\S]{0,200}notifyBlockChanged,[\s\S]{0,200}requestConversationBlocksRefresh,[\s\S]{0,100}from '\.\.\/\.\.\/blocks\/refreshBus'/)
  assert.match(host, /watch\(\s*\(\) => conversationBlocksTick\(props\.sessionId\),/)
  assert.match(host, /if \(tick && tick !== previous\) refreshAllBlocks\(\)/)
  assert.match(host, /if \(\(wasLiveMessage && !live\) \|\| \(wasRunningTurn && !running\)\) \{\s*requestConversationBlocksRefresh\(props\.sessionId\)/)
  assert.match(host, /if \(blockStore\.upsert\(block\)\) notifyBlockChanged\(id\)/)
  // The always-mounted message body also signals a finished turn, so the
  // refresh fires even when the finishing message produced no card at all.
  const body = read('src/components/chat/AssistantMessageBody.vue')
  assert.match(body, /import \{ requestConversationBlocksRefresh \} from '\.\.\/\.\.\/blocks\/refreshBus'/)
  assert.match(body, /if \(wasLive && !live\) requestConversationBlocksRefresh\(props\.sessionId\)/)
})

test('config forms resync their local inputs from new server values', () => {
  const drawerSource = read('src/components/blocks/ConfigDrawer.vue')
  assert.match(drawerSource, /const serverValueSignature = computed\(\(\) => \{/)
  assert.match(drawerSource, /watch\(serverValueSignature, \(\) => \{ resetLocalState\(\) \}\)/)
  const inlineSource = read('src/components/blocks/ConfigInlineForm.vue')
  assert.match(inlineSource, /const serverValueSignature = computed\(\(\) => \{/)
  assert.match(inlineSource, /watch\(serverValueSignature, \(\) => \{ showErrors\.value = false; resetValues\(\) \}\)/)
})

test('the submission receipt follows the live block state', () => {
  const receipt = read('src/components/blocks/BlockSubmissionMessage.vue')
  assert.match(receipt, /import \{ blockChangeTick \} from '\.\.\/\.\.\/blocks\/refreshBus'/)
  assert.match(receipt, /blockChangeTick\(payload\.value\.blockId\)/)
  assert.match(receipt, /currentBlockValues\(b\), b\.draftValues/)
  assert.match(receipt, /verb: '未提交'/)
  assert.match(receipt, /if \(!state \|\| state === 'pending'\)/)
  assert.match(receipt, /const responseValues = b\.response/)
})

test('interaction cards show 未提交 while pending', () => {
  const shell = read('src/components/blocks/BlockShell.vue')
  assert.match(shell, /if \(state !== 'pending'\) return ''/)
  assert.match(shell, /return family === 'interaction' \? '未提交' : ''/)
  assert.match(shell, /:state-label="stateLabel"/)
})
