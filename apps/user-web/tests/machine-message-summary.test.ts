/**
 * Pure-logic tests for user-message summaries and tolerant [路书批注] parsing.
 * Run: esbuild tests/machine-message-summary.test.ts --bundle --platform=node --format=esm --outfile=... && node ...
 */
import assert from 'node:assert/strict'
import test from 'node:test'
import { describeUserMessage } from '../src/components/chat/machineMessageSummary'
import {
  containsRawHtmlDocument,
  parseArtifactComments,
  parseStructuredMessage,
} from '../src/components/chat/structured/parse'

const HTML = '<!doctype html><html><head><style>.a{color:red}</style></head><body><div><p>第二天·大理古城</p></div><div class="day"><h2>Day 3</h2><section>洱海骑行</section></div></body></html>'

function artifactCommentsPayload(overrides: Record<string, unknown> = {}) {
  return {
    artifactId: 'art_secret_123',
    title: '云南路书',
    version: 2,
    comments: [
      { id: 'c1', comment: '第二天想改成洱海骑行', anchor: { selector: '#day-2', text: '第二天·大理古城' } },
      { id: 'c2', comment: '预算再低一点', anchor: { selector: '#budget', text: '人均 5000' } },
    ],
    html: HTML,
    ...overrides,
  }
}

test('plain text collapses whitespace and truncates with an ellipsis', () => {
  assert.equal(describeUserMessage('  你好\n\n  世界   啊  '), '你好 世界 啊')
  const out = describeUserMessage('a'.repeat(50), 10)
  assert.equal(out.length, 10)
  assert.ok(out.endsWith('…'))
  assert.equal(describeUserMessage('', 90), '')
  assert.equal(describeUserMessage('   ', 90), '')
  assert.equal(describeUserMessage(undefined as unknown as string, 90), '')
})

test('[路书批注] with leading/trailing prose summarizes title, version and count without JSON/HTML', () => {
  const content = '请按下面意见改一下：\n\n[路书批注] ' + JSON.stringify(artifactCommentsPayload()) + '\n\n改完告诉我'
  const out = describeUserMessage(content, 220)
  assert.equal(out, '对「云南路书」提交了 2 条修改意见（v2）')
  for (const leak of ['artifactId', 'art_secret_123', 'comment', '<', 'html', '{"']) {
    assert.ok(!out.includes(leak), `summary leaked ${leak}: ${out}`)
  }
})

test('[路书批注] without title and without extractable count falls back to a generic summary', () => {
  assert.equal(describeUserMessage('[路书批注] ' + JSON.stringify({ artifactId: 'art_x', html: HTML })), '提交了文档修改意见')
  assert.equal(
    describeUserMessage('[路书批注] ' + JSON.stringify({ artifactId: 'art_x', title: '', comments: [{ comment: 'a' }], html: '' })),
    '提交了 1 条文档修改意见',
  )
  assert.equal(
    describeUserMessage('[路书批注] ' + JSON.stringify({ artifactId: 'art_x', title: '', version: 3, comments: [{ comment: 'a' }, { comment: 'b' }], html: '' })),
    '提交了 2 条文档修改意见（v3）',
  )
  assert.equal(
    describeUserMessage('[路书批注] ' + JSON.stringify({ artifactId: 'art_x', title: '海报', comments: [], html: '' })),
    '对「海报」提交了 0 条修改意见',
  )
})

test('[路书批注] tolerates truncated JSON: recovers title/version/count by regex and never leaks HTML', () => {
  const full = '[路书批注] ' + JSON.stringify(artifactCommentsPayload())
  const truncated = full.slice(0, full.indexOf('"html"') + 40)
  const out = describeUserMessage(truncated, 220)
  assert.ok(out.includes('对「云南路书」提交了 2 条修改意见'), out)
  assert.ok(out.includes('v2'), out)
  assert.ok(!out.includes('<') && !out.includes('DOCTYPE') && !out.includes('artifactId'), out)
  const noTitleTruncated = '[路书批注] {"artifactId":"art_x","comments":[{"comment":"改一下"},{"comment":"再改"'
  assert.equal(describeUserMessage(noTitleTruncated), '提交了 2 条文档修改意见')
})

test('[路书批注] summary is clipped to maxLen including the version suffix', () => {
  const longTitle = '超长标题'.repeat(30)
  const out = describeUserMessage('[路书批注] ' + JSON.stringify(artifactCommentsPayload({ title: longTitle })), 30)
  assert.ok(out.length <= 30, out)
  assert.ok(out.endsWith('…'), out)
  assert.ok(out.startsWith('对「超长标题'), out)
})

test('[块提交] maps actionKey to a readable receipt', () => {
  const confirm = '[块提交] ' + JSON.stringify({ blockId: 'blk_1', actionKey: 'confirm', values: { a: 1 } })
  assert.equal(describeUserMessage(confirm), '已确认提交')
  const revise = '请修改\n[块提交] ' + JSON.stringify({ blockId: 'blk_1', actionKey: 'revise', values: {} }) + ' 谢谢'
  assert.equal(describeUserMessage(revise), '已提交修改意见')
  const submit = '[块提交] ' + JSON.stringify({ blockId: 'blk_1', actionKey: 'submit', values: { secret: 'x' } })
  assert.equal(describeUserMessage(submit), '已提交配置')
  assert.equal(describeUserMessage('[块提交] {"blockId":"blk_1","actionKey":"confirm","values":{"x":"y"'), '已确认提交')
  assert.equal(describeUserMessage('[块提交] 后面没有 JSON'), '已提交配置')
})

test('[交互页提交] uses pageTitle when present and a generic label otherwise', () => {
  assert.equal(describeUserMessage('[交互页提交] ' + JSON.stringify({ pageId: 'p1', pageTitle: '海报确认', values: { a: 1 } })), '已提交「海报确认」')
  assert.equal(describeUserMessage('[交互页提交] ' + JSON.stringify({ pageId: 'p1', values: { a: 1 } })), '已提交表单')
  assert.equal(describeUserMessage('[交互页提交] {"pageTitle":"半截'), '已提交表单')
})

test('[组件操作] never exposes JSON and [A2UI action] keeps only the readable head', () => {
  const component = '[组件操作] ' + JSON.stringify({ componentId: 'poster-result', action: 'modify', data: { instruction: '换成白纸编辑模板', version: 2 } })
  assert.equal(describeUserMessage(component), '操作了页面组件')
  const a2ui = '[A2UI action] 选择了 经典套餐\n\n```json\n' + JSON.stringify({ version: '1.0', action: { name: 'choose', surfaceId: 's', sourceComponentId: 'c', context: { a: 1 } } }) + '\n```'
  assert.equal(describeUserMessage(a2ui), '选择了 经典套餐')
  assert.equal(describeUserMessage('[A2UI action]\n\n```json\n{"version":"1.0"}\n```'), '执行了界面操作')
  assert.equal(describeUserMessage('[A2UI action]'), '执行了界面操作')
  const longHead = '[A2UI action] ' + '选择了一个特别长的选项'.repeat(10) + '\n\n```json\n{}\n```'
  assert.ok(describeUserMessage(longHead, 20).length <= 20)
})

test('raw HTML documents (and long block-tag prose) summarize as a document receipt', () => {
  assert.equal(describeUserMessage(HTML), '已发送文档内容')
  assert.equal(describeUserMessage('请看这个页面：' + HTML, 220), '已发送文档内容')
  assert.equal(describeUserMessage('<html><body><p>hi</p></body></html>'), '已发送文档内容')
  const longBlocks = '说明文字 '.repeat(200) + '<div>一</div><section>二</section><p>三</p>'
  assert.equal(describeUserMessage(longBlocks), '已发送文档内容')
  const shortBlocks = '一段话 <div>一</div> 结束'
  assert.equal(describeUserMessage(shortBlocks), '一段话 <div>一</div> 结束')
})

test('every returned summary respects maxLen and never returns raw JSON/HTML', () => {
  const samples = [
    'x'.repeat(500),
    HTML,
    '[路书批注] ' + JSON.stringify(artifactCommentsPayload()),
    '[块提交] ' + JSON.stringify({ blockId: 'b', actionKey: 'confirm', values: { long: 'v'.repeat(1000) } }),
    '[交互页提交] ' + JSON.stringify({ pageTitle: '页'.repeat(200) }),
    '[组件操作] ' + JSON.stringify({ componentId: 'c', action: 'go', data: {} }),
    '[A2UI action] ' + '选'.repeat(200) + '\n\n```json\n{}\n```',
  ]
  for (const sample of samples) {
    for (const maxLen of [12, 30, 90, 220]) {
      const out = describeUserMessage(sample, maxLen)
      assert.ok(out.length <= maxLen, `${out.length} > ${maxLen}: ${out}`)
      assert.ok(!out.includes('<div') && !out.includes('DOCTYPE') && !out.includes('artifactId'), out)
    }
  }
})

test('parseArtifactComments: strict-compatible payload, prose before marker and trailing text', () => {
  const content = '先说明一下\n[路书批注] ' + JSON.stringify(artifactCommentsPayload()) + '\n以上，请修改'
  const payload = parseArtifactComments(content)
  assert.ok(payload)
  assert.equal(payload!.artifactId, 'art_secret_123')
  assert.equal(payload!.title, '云南路书')
  assert.equal(payload!.version, 2)
  assert.equal(payload!.comments.length, 2)
  assert.equal(payload!.comments[0].comment, '第二天想改成洱海骑行')
  assert.equal(payload!.comments[0].selector, '#day-2')
  assert.equal(payload!.comments[0].text, '第二天·大理古城')
  assert.equal(payload!.html, HTML)
  assert.equal(payload!.degraded, undefined)
  assert.equal(parseArtifactComments('普通消息，没有标记'), null)
  assert.equal(parseArtifactComments(''), null)
})

test('parseArtifactComments: string-aware brace matching survives braces inside strings', () => {
  const payload = artifactCommentsPayload({
    title: '含 { 花括号 } 的标题',
    comments: [{ id: 'c1', comment: '把 {"a":1} 改成 } 结尾', anchor: { selector: 'div > p:nth-child(2)', text: 'x' } }],
  })
  const parsed = parseArtifactComments('[路书批注] ' + JSON.stringify(payload) + ' tail {"not":"json"}')
  assert.ok(parsed)
  assert.equal(parsed!.title, '含 { 花括号 } 的标题')
  assert.equal(parsed!.comments[0].comment, '把 {"a":1} 改成 } 结尾')
  assert.equal(parsed!.degraded, undefined)
})

test('parseArtifactComments: truncated JSON degrades to a readable payload', () => {
  const full = '[路书批注] ' + JSON.stringify(artifactCommentsPayload())
  const cutAt = full.indexOf('"html"') + 30
  const truncated = full.slice(0, cutAt)
  const payload = parseArtifactComments(truncated)
  assert.ok(payload)
  assert.equal(payload!.degraded, true)
  assert.equal(payload!.title, '云南路书')
  assert.equal(payload!.version, 2)
  assert.equal(payload!.html, '')
  assert.equal(payload!.comments.length, 2)
  assert.equal(payload!.comments[0].comment, '第二天想改成洱海骑行')
  assert.equal(payload!.comments[1].comment, '预算再低一点')
  // A cut in the middle of the second comment still recovers the first one.
  const cutInside = full.slice(0, full.indexOf('预算再低一点') + 2)
  const partial = parseArtifactComments(cutInside)
  assert.ok(partial && partial.degraded === true)
  assert.equal(partial!.comments.length, 1)
  assert.equal(partial!.comments[0].comment, '第二天想改成洱海骑行')
})

test('parseArtifactComments: marker with no usable JSON still degrades (never null)', () => {
  const payload = parseArtifactComments('[路书批注] 内容被截断，没有 JSON 对象')
  assert.ok(payload)
  assert.equal(payload!.degraded, true)
  assert.equal(payload!.artifactId, '')
  assert.equal(payload!.title, '')
  assert.deepEqual(payload!.comments, [])
  assert.equal(payload!.html, '')
})

test('parseStructuredMessage dispatches [路书批注] anywhere in the text', () => {
  const result = parseStructuredMessage('请看批注\n[路书批注] ' + JSON.stringify(artifactCommentsPayload()))
  assert.equal(result?.kind, 'artifact-comments')
  const degraded = parseStructuredMessage('[路书批注] {"artifactId":"a","title":"T"')
  assert.equal(degraded?.kind, 'artifact-comments')
  if (degraded?.kind === 'artifact-comments') assert.equal(degraded.payload.degraded, true)
  assert.equal(parseStructuredMessage('普通文本'), null)
})

test('containsRawHtmlDocument detects doctype / html / long block-tag documents', () => {
  assert.equal(containsRawHtmlDocument(HTML), true)
  assert.equal(containsRawHtmlDocument('<HTML><body>x</body></HTML>'), true)
  assert.equal(containsRawHtmlDocument('前缀 <!DOCTYPE html><html>'), true)
  assert.equal(containsRawHtmlDocument('说明 '.repeat(300) + '<div>a</div><section>b</section>'), true)
  assert.equal(containsRawHtmlDocument('[路书批注] {"artifactId":"a"}'), true)
  assert.equal(containsRawHtmlDocument('普通的中文消息'), false)
  assert.equal(containsRawHtmlDocument('短文本 <div>一个标签</div> 结束'), false)
  assert.equal(containsRawHtmlDocument(''), false)
})
