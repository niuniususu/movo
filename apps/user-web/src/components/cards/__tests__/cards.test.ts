import { BUILTIN_CARD_VERSION, registerBuiltinCards } from '../builtins'
import { MAX_CARD_SOURCE_LENGTH, parseCardBlock } from '../parseCardBlock'
import {
  normalizeRiskLevel,
  parseChecklistCard,
  parseCompareTableCard,
  parseMetricsCard,
  parseRiskListCard,
} from '../parsers'
import { normalizeCardType, registerCard, registeredCardTypes, resolveCard } from '../registry'
import type { CardBlock, ChecklistCardBlock, CompareTableCardBlock, MetricsCardBlock, RiskListCardBlock } from '../types'

// Tiny assertion helpers keep this test type-checkable by the app's tsconfig
// (which does not include @types/node). Run it with esbuild, see README.md.
function fail(message: string): never {
  throw new Error(message)
}
function ok(value: unknown, message = 'expected a truthy value'): asserts value {
  if (!value) fail(message)
}
function equal(actual: unknown, expected: unknown, message = ''): void {
  if (!Object.is(actual, expected)) fail(`${message} expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`)
}
function deepEqual(actual: unknown, expected: unknown, message = ''): void {
  const a = JSON.stringify(actual)
  const b = JSON.stringify(expected)
  if (a !== b) fail(`${message} expected ${b}, got ${a}`)
}
function throws(fn: () => unknown, pattern: RegExp): void {
  let thrown: unknown
  try {
    fn()
  } catch (error) {
    thrown = error
  }
  if (!(thrown instanceof Error) || !pattern.test(thrown.message)) fail(`expected error ${pattern}, got ${String(thrown)}`)
}

const ctx = (cardType: string, version = '1.0.0') => ({ cardType, version })
const record = (value: unknown) => value as Record<string, unknown>

// ---- registry wiring -------------------------------------------------------

registerBuiltinCards()
for (const type of ['metrics', 'checklist', 'risk-list', 'compare-table']) {
  ok(registeredCardTypes().includes(type), `${type} is registered`)
  const definition = resolveCard(type)
  equal(definition?.version, BUILTIN_CARD_VERSION)
  ok(definition?.component, `${type} has a component`)
  equal(typeof definition?.parse, 'function')
}
equal(resolveCard('unknown-type'), undefined)
equal(normalizeCardType(' Risk-List '), 'risk-list')
equal(normalizeCardType(42), '')

// ---- real sample: contract-review agent (contract-review, 2026-12-25) ------
// Captured verbatim from the model's ```movo-card``` output for a four-clause
// procurement contract review. Keeps the parser honest against real LLM JSON.
const contractReviewSample = `{
  "cardType": "risk-list",
  "title": "合同风险清单",
  "subtitle": "采购合同条款审查",
  "items": [
    {
      "level": "high",
      "clause": "第1条",
      "issue": "甲方付款后乙方交付期限长达180日，且甲方预先放弃对逾期交货的全部违约责任主张权，乙方延迟交付无任何违约成本；同时未约定甲方在乙方逾期时的合同解除权与退款、利息返还安排。",
      "suggestion": "将交付期限缩短为合理期限（如收到预付款后60日内，可按批次约定），删除“甲方不得因交付延迟主张任何违约责任”的表述；增加逾期违约金条款（如每逾期一日按合同总价0.5%计付，累计上限10%），并约定逾期超过30日甲方有权解除合同、要求全额返还预付款及利息。"
    },
    {
      "level": "high",
      "clause": "第2条",
      "issue": "验收标准完全以乙方单方出具的出厂检验报告为准，甲方无独立检验权；异议期仅到货后24小时，客观上无法完成数量清点与质量检测，逾期即视为验收合格，隐蔽瑕疵将被视为已接受，甲方后续质量索赔基本被阻断。",
      "suggestion": "验收标准改为国家标准/行业标准或双方书面确认的技术协议、样品，约定必要时由双方共同或甲方委托有资质第三方检测，检测费由责任方承担；异议期延长至到货后15个工作日，并明确隐蔽瑕疵不受异议期限制，乙方仍应承担责任。"
    },
    {
      "level": "medium",
      "clause": "第3条",
      "issue": "“乙方所在地仲裁委员会”未指明具体仲裁机构名称，若乙方所在地无仲裁委员会或存在多个机构，可能因约定不明导致仲裁条款无效而回归诉讼，产生管辖争议；且由乙方所在地管辖，增加甲方异地维权的差旅、时间与举证成本。",
      "suggestion": "写明具体仲裁机构全称（如“××仲裁委员会”），或改为由甲方所在地人民法院诉讼管辖；如坚持仲裁，应同时约定仲裁地、仲裁规则、仲裁语言及费用承担，确保条款可执行。"
    },
    {
      "level": "medium",
      "clause": "第4条",
      "issue": "质保期仅30日，明显短于同类货物通常质量保证期，且未约定质保期起算点（到货、验收合格或实际投入使用），起算点不明易生争议；“因甲方使用不当造成损坏”由乙方主张，但未约定举证责任，乙方可能据此拒赔全部质量问题。",
      "suggestion": "将质保期延长至验收合格之日起12个月或按产品国家标准执行；明确质保期内乙方免费维修、更换、退款的义务与响应时限；约定使用不当由乙方承担举证责任，非因甲方故意或重大过失造成的损坏，乙方不得免责。"
    }
  ],
  "note": "本清单系站在甲方（采购方）立场，仅就上述四条条款所作的初步审查意见，未结合合同全文、标的物性质、金额及交易背景；建议在谈判中优先处理第1、2条高风险条款，并结合全文与实际情况最终确定修改方案。"
}`

const sample = parseCardBlock(contractReviewSample)
ok(sample, 'real contract-review output parses')
equal(sample.cardType, 'risk-list')
equal(sample.version, BUILTIN_CARD_VERSION)
equal(sample.title, '合同风险清单')
equal(sample.subtitle, '采购合同条款审查')
equal(sample.note?.startsWith('本清单系站在甲方'), true)
{
  const risk = sample as RiskListCardBlock
  equal(risk.items.length, 4)
  deepEqual(risk.items.map(item => item.level), ['high', 'high', 'medium', 'medium'])
  equal(risk.items[0].clause, '第1条')
  ok(risk.items.every(item => item.issue.length > 20 && item.suggestion.length > 20))
}

// ---- movo-card envelope fallbacks -----------------------------------------

for (const source of [
  '',
  '   ',
  '{',
  '[]',
  '"metrics"',
  'null',
  '{}',
  '{"cardType":"unknown-card","items":[{"label":"A"}]}',
  '{"cardType":"risk-list"}',
  '{"cardType":"risk-list","items":[]}',
  '{"cardType":"risk-list","items":[{"level":"high","clause":"第1条","issue":"问题"}]}',
  '{"cardType":"risk-list","items":[{"level":"extreme","clause":"第1条","issue":"问题","suggestion":"建议"}]}',
  '{"cardType":"metrics","items":[{"label":""}]}',
  '{"cardType":"compare-table","columns":[],"rows":[]}',
]) {
  equal(parseCardBlock(source), null, `invalid source falls back: ${source.slice(0, 60)}`)
}
equal(parseCardBlock('x'.repeat(MAX_CARD_SOURCE_LENGTH + 1)), null)
equal(parseCardBlock('{"cardType":"Risk-List","items":[{"level":"高","clause":"1","issue":"i","suggestion":"s"}]}')?.cardType, 'risk-list')

// ---- metrics ---------------------------------------------------------------

{
  const raw = record({
    title: '关键指标',
    items: [
      { label: '营收', value: 1234.5, unit: '万元', detail: '同比', tone: 'positive' },
      { label: '逾期', value: 0, tone: 'invalid' },
    ],
  })
  const card = parseMetricsCard(raw, ctx('metrics')) as MetricsCardBlock | null
  ok(card)
  equal(card.items[0].value, '1234.5')
  equal(card.items[0].unit, '万元')
  equal(card.items[0].tone, 'positive')
  equal(card.items[1].value, '0')
  equal(card.items[1].tone, undefined)
  equal(card.cardType, 'metrics')
  equal(parseMetricsCard(record({ items: [{ label: '  ' }] }), ctx('metrics')), null)
  equal(parseMetricsCard(record({ items: [] }), ctx('metrics')), null)
  equal(parseMetricsCard(record({ items: Array.from({ length: 13 }, (_, i) => ({ label: `m${i}` })) }), ctx('metrics')), null)
  const xss = parseMetricsCard(record({ items: [{ label: '<img src=x onerror=alert(1)>' }] }), ctx('metrics'))
  equal(xss?.items[0].label, '<img src=x onerror=alert(1)>')
}

// ---- checklist -------------------------------------------------------------

{
  const card = parseChecklistCard(record({
    title: '核对清单',
    items: [
      { label: '主体资格', checked: true, detail: '营业执照' },
      { label: '授权文件', checked: 'yes' },
    ],
  }), ctx('checklist')) as ChecklistCardBlock | null
  ok(card)
  equal(card.items[0].checked, true)
  equal(card.items[0].detail, '营业执照')
  equal(card.items[1].checked, false)
  equal(parseChecklistCard(record({ items: [{ label: 'A', checked: true }] }), ctx('checklist'))?.items[0].checked, true)
  equal(parseChecklistCard(record({ items: [{ detail: 'no label' }] }), ctx('checklist')), null)
  equal(parseChecklistCard(record({ items: Array.from({ length: 41 }, (_, i) => ({ label: `c${i}` })) }), ctx('checklist')), null)
}

// ---- risk-list -------------------------------------------------------------

for (const [input, expected] of [
  ['high', 'high'], ['HIGH', 'high'], ['critical', 'high'], ['高风险', 'high'], ['严重', 'high'],
  ['medium', 'medium'], ['moderate', 'medium'], ['中风险', 'medium'],
  ['low', 'low'], ['minor', 'low'], ['低风险', 'low'],
  ['unknown', null], ['', null], [3, null],
] as const) {
  equal(normalizeRiskLevel(input), expected, `risk level ${String(input)}`)
}
{
  const card = parseRiskListCard(record({
    title: '风险',
    items: [{ level: '高', clause: ' 第5.2条 ', issue: ' 问题 ', suggestion: ' 建议 ' }],
  }), ctx('risk-list')) as RiskListCardBlock | null
  ok(card)
  deepEqual(card.items[0], { level: 'high', clause: '第5.2条', issue: '问题', suggestion: '建议' })
  equal(parseRiskListCard(record({ items: [{ level: 'high', clause: 'x', issue: 'y' }] }), ctx('risk-list')), null)
  equal(parseRiskListCard(record({ items: [{ level: 'high', clause: 'x', issue: '', suggestion: 'z' }] }), ctx('risk-list')), null)
  equal(parseRiskListCard(record({ items: [{ level: 'high', clause: 'x', issue: 'y', suggestion: 'z' }] }), ctx('risk-list'))?.items.length, 1)
}

// ---- compare-table ---------------------------------------------------------

{
  const card = parseCompareTableCard(record({
    title: '方案对比',
    columns: [{ key: 'item', label: '对比项' }, { key: 'a', label: '方案 A', align: 'right' }, 'b'],
    rows: [
      { item: '价格', a: 100, b: '120' },
      ['周期', '30 天', '45 天'],
    ],
  }), ctx('compare-table')) as CompareTableCardBlock | null
  ok(card)
  deepEqual(card.columns, [
    { key: 'item', label: '对比项' },
    { key: 'a', label: '方案 A', align: 'right' },
    { key: 'b', label: 'b' },
  ])
  deepEqual(card.rows, [
    { item: '价格', a: '100', b: '120' },
    { item: '周期', a: '30 天', b: '45 天' },
  ])
  equal(parseCompareTableCard(record({ columns: ['a', 'a'], rows: [['1', '2']] }), ctx('compare-table')), null)
  equal(parseCompareTableCard(record({ columns: ['__proto__'], rows: [['1']] }), ctx('compare-table')), null)
  equal(parseCompareTableCard(record({ columns: ['a'], rows: [['']] }), ctx('compare-table')), null)
  equal(parseCompareTableCard(record({ columns: ['a'], rows: [['x']] }), ctx('compare-table'))?.rows[0].a, 'x')
}

// ---- extension API ---------------------------------------------------------

{
  const component = { render: () => null }
  registerCard('stat-strip', {
    component,
    version: '2.1.0',
    parse: (raw, context) => ({
      cardType: context.cardType,
      version: context.version,
      items: Array.isArray(raw.items) ? raw.items.map(String) : [],
    }),
  })
  const custom = parseCardBlock('{"cardType":"stat-strip","items":["A",1]}')
  ok(custom)
  equal(custom.cardType, 'stat-strip')
  equal(custom.version, '2.1.0')
  deepEqual((custom as unknown as { items: string[] }).items, ['A', '1'])
  equal(resolveCard('stat-strip')?.version, '2.1.0')
  ok(registeredCardTypes().includes('stat-strip'))
  registerCard('broken-card', {
    component,
    version: '1.0.0',
    parse: () => { throw new Error('parser exploded') },
  })
  equal(parseCardBlock('{"cardType":"broken-card"}'), null)
  throws(() => registerCard('Bad Type', { component, version: '1.0.0', parse: () => null }), /Invalid card type/)
  throws(() => registerCard('no-version', { component, version: ' ', parse: () => null }), /version/)
  throws(() => registerCard('no-parser', { component, version: '1.0.0' } as never), /parse function/)
}

console.log('movo-card tests passed: registry, real contract-review sample, 4 built-ins, fallbacks, extension API')
