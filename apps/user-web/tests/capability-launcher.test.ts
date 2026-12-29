/**
 * Pure-logic tests for the new-conversation capability launcher helpers
 * (avatar resolution + example prompt mapping/filtering).
 */
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import test from 'node:test'
import {
  EXAMPLE_PROMPT_TITLE_MAX_CHARS,
  MAX_VISIBLE_EXAMPLE_PROMPTS,
  collectAgentExamples,
  isImageAvatar,
  normalizeExamplePrompts,
  resolveAgentAvatar,
  shortPromptTitle,
} from '../src/components/chat/capabilityLauncher'

test('image avatars accept only http(s) and data:image values', () => {
  assert.equal(isImageAvatar('https://cdn.example.com/a.png'), true)
  assert.equal(isImageAvatar('  http://cdn.example.com/a.png  '), true)
  assert.equal(isImageAvatar('HTTPS://cdn.example.com/a.png'), true)
  assert.equal(isImageAvatar('data:image/png;base64,AAAA'), true)
  assert.equal(isImageAvatar('data:image/svg+xml;utf8,<svg/>'), true)
  assert.equal(isImageAvatar('🎨'), false)
  assert.equal(isImageAvatar('AI'), false)
  assert.equal(isImageAvatar('javascript:alert(1)'), false)
  assert.equal(isImageAvatar('data:text/html,<b>x</b>'), false)
  assert.equal(isImageAvatar(''), false)
  assert.equal(isImageAvatar('   '), false)
  assert.equal(isImageAvatar(null), false)
  assert.equal(isImageAvatar(42), false)
})

test('avatar precedence: image -> text/emoji -> legacy icon -> name initial', () => {
  assert.deepEqual(resolveAgentAvatar({ avatar: ' https://x/a.png ', icon: '🧭', name: '旅行' }), { kind: 'image', src: 'https://x/a.png', text: '' })
  assert.deepEqual(resolveAgentAvatar({ avatar: 'data:image/png;base64,AA', icon: '🧭', name: '旅行' }), { kind: 'image', src: 'data:image/png;base64,AA', text: '' })
  assert.deepEqual(resolveAgentAvatar({ avatar: '🎨', icon: '🧭', name: '视觉' }), { kind: 'text', src: '', text: '🎨' })
  assert.deepEqual(resolveAgentAvatar({ avatar: 'AI', icon: '🤖', name: '助手' }), { kind: 'text', src: '', text: 'AI' })
  assert.deepEqual(resolveAgentAvatar({ avatar: '', icon: '🧭', name: '旅行' }), { kind: 'text', src: '', text: '🧭' })
  assert.deepEqual(resolveAgentAvatar({ avatar: 'javascript:alert(1)', icon: '🧭', name: '旅行' }), { kind: 'text', src: '', text: 'java' })
  assert.deepEqual(resolveAgentAvatar({ icon: '', name: '旅行路书' }), { kind: 'text', src: '', text: '旅' })
  assert.deepEqual(resolveAgentAvatar({ icon: '', name: ' ' }), { kind: 'text', src: '', text: '·' })
  assert.deepEqual(resolveAgentAvatar(null), { kind: 'text', src: '', text: '·' })
})

test('text avatars are clamped by code point (emoji never split)', () => {
  assert.equal(resolveAgentAvatar({ avatar: '🎨✨', name: 'x' }).text, '🎨✨')
  assert.equal(resolveAgentAvatar({ avatar: '一二三四五六', name: 'x' }).text, '一二三四')
})

test('shortPromptTitle collapses whitespace and truncates at a code point boundary', () => {
  assert.equal(shortPromptTitle('  帮我规划\n  云南行程  '), '帮我规划 云南行程')
  assert.equal(shortPromptTitle('短标题'), '短标题')
  const long = '请'.repeat(EXAMPLE_PROMPT_TITLE_MAX_CHARS + 5)
  assert.equal(shortPromptTitle(long), '请'.repeat(EXAMPLE_PROMPT_TITLE_MAX_CHARS) + '…')
  assert.equal(shortPromptTitle('🎨'.repeat(MAX_VISIBLE_EXAMPLE_PROMPTS * 10)), '🎨'.repeat(EXAMPLE_PROMPT_TITLE_MAX_CHARS) + '…')
  assert.equal(shortPromptTitle('', 10), '')
  assert.equal(shortPromptTitle(null), '')
  assert.equal(shortPromptTitle('abcdef', 3), 'abc…')
})

test('normalizeExamplePrompts filters, trims, dedupes and caps per agent', () => {
  assert.ok(MAX_VISIBLE_EXAMPLE_PROMPTS >= 3 && MAX_VISIBLE_EXAMPLE_PROMPTS <= 4)
  const out = normalizeExamplePrompts(['  A  ', '', 42, null, 'A', 'B', 'B', 'C', 'D', 'E'])
  assert.deepEqual(out.map(example => example.prompt), ['A', 'B', 'C'])
  assert.equal(out[0].title, 'A')
  assert.deepEqual(normalizeExamplePrompts('nope'), [])
  assert.deepEqual(normalizeExamplePrompts(undefined), [])
  assert.deepEqual(normalizeExamplePrompts(['x'], 0), [])
  assert.deepEqual(normalizeExamplePrompts(['x', 'y'], 2).map(example => example.prompt), ['x', 'y'])
  // The prompt is sent verbatim (outer trim only); the title is one line.
  const multiline = normalizeExamplePrompts(['第一行\n第二行'])[0]
  assert.equal(multiline.prompt, '第一行\n第二行')
  assert.equal(multiline.title, '第一行 第二行')
})

test('collectAgentExamples maps public catalog agents and skips empty ones', () => {
  const groups = collectAgentExamples([
    { key: 'image-designer', name: 'image-designer', displayName: '视觉设计师', profession: ' 海报与视觉设计 ', avatar: '🎨', icon: '🖼', examplePrompts: ['A', 'B', 'C', 'D'] },
    { key: 'no-examples', name: 'No examples', avatar: '', icon: 'N', examplePrompts: [] },
    { key: 'blank-only', name: 'Blank', examplePrompts: ['  ', 3, null] },
    { key: 'named-only', name: '旅行路书', icon: '🧭', examplePrompts: [' 帮我规划行程 '] },
    null,
  ])
  assert.equal(groups.length, 2)
  assert.equal(groups[0].key, 'image-designer')
  assert.equal(groups[0].agentName, 'image-designer')
  assert.equal(groups[0].displayName, '视觉设计师')
  assert.equal(groups[0].profession, '海报与视觉设计')
  assert.deepEqual(groups[0].avatar, { kind: 'text', src: '', text: '🎨' })
  assert.deepEqual(groups[0].examples.map(example => example.prompt), ['A', 'B', 'C'])
  assert.equal(groups[1].displayName, '旅行路书')
  assert.equal(groups[1].profession, '')
  assert.deepEqual(groups[1].avatar, { kind: 'text', src: '', text: '🧭' })
  assert.equal(groups[1].examples[0].prompt, '帮我规划行程')
  assert.deepEqual(collectAgentExamples(null), [])
  assert.equal(collectAgentExamples([{ key: 'k', name: '', examplePrompts: ['p'] }], 1)[0].displayName, 'k')
})

test('CapabilityLauncher keeps the existing data-capability selectors on cards only', () => {
  const source = readFileSync(resolve(process.cwd(), 'src/components/chat/CapabilityLauncher.vue'), 'utf8')
  assert.match(source, /data-capability-launcher/)
  assert.match(source, /:data-capability-agent="entry\.agentKey"/)
  assert.match(source, /:data-capability-title="entry\.capability\.title"/)
  assert.equal((source.match(/data-capability-title/g) || []).length, 1)
  assert.equal((source.match(/data-capability-agent/g) || []).length, 1)
  assert.match(source, /data-capability-example=/)
  assert.match(source, /emit\('use', \{ agentKey: group\.key, agentName: group\.agentName, title: example\.title, prompt: example\.prompt \}\)/)
})
