#!/usr/bin/env node
// T-0111b — offline self-test for the Conversation Plugin composer (pure functions only).
// Run: node scripts/conversation-plugin/selftest.mjs
import assert from 'node:assert/strict'
import { packageFromPublished, composePackages, sameAgentConfig, ComposeError, stableStringify, MANIFEST_SCHEMA } from './lib.mjs'

let pass = 0
const failures = []
function check(name, fn) {
  try { fn(); pass++; console.log('PASS ', name) } catch (e) { failures.push(name); console.log('FAIL ', name, '—', e?.message || e) }
}
function expectCode(code, fn) {
  try { fn() } catch (e) {
    assert.ok(e instanceof ComposeError, 'expected ComposeError, got ' + (e && e.message))
    assert.equal(e.code, code, `expected ${code}, got ${e.code}`)
    return
  }
  assert.fail(`expected ComposeError ${code} but nothing was thrown`)
}

const snapA = {
  key: 'pkg-a', name: '包 A', description: 'A', icon: '', theme_id: '',
  instructions: 'A 的说明。', skill_ids: ['sk-shared', 'sk-a'], default_skill_id: '',
  knowledge_base_ids: [], knowledge_qa_enabled: false, model_instance_id: '',
  tool_allowlist: ['tool_a', 'shared_tool'], tool_approval: ['tool_a'], plugin_ids: ['plug-a'],
  sub_agents: [], cards: [], entry: {}, reasoning_level: '',
  pages: [{ id: 'page-a', title: 'A 表单', html: '<form>A</form>', schema: { fields: [] } }],
  flows: [{ id: 'flow-a', title: 'A 流程', steps: [{ type: 'open_form', pageId: 'page-a' }, { type: 'artifact' }] }],
  ui_bindings: [{ tool: 'tool_a', when: '$.ok', ui: { type: 'open_form', pageId: 'page-a' } }],
}
const snapB = {
  key: 'pkg-b', name: '包 B', description: 'B', icon: '', theme_id: '',
  instructions: 'B 的说明。', skill_ids: ['sk-b'], default_skill_id: '',
  knowledge_base_ids: [], knowledge_qa_enabled: false, model_instance_id: '',
  tool_allowlist: ['tool_b', 'shared_tool'], tool_approval: [], plugin_ids: ['plug-b', 'plug-a'],
  sub_agents: [], cards: [], entry: {}, reasoning_level: '',
  pages: [{ id: 'page-b', title: 'B 表单', html: '<form>B</form>' }],
  flows: [{ id: 'flow-b', title: 'B 流程', steps: [{ type: 'open_form', pageId: 'page-b' }] }],
  ui_bindings: [],
}

const pkgA = packageFromPublished({ agentKey: 'pkg-a', version: 3, snapshot: snapA, sourceAgentId: 'id-a' })
const pkgB = packageFromPublished({ agentKey: 'pkg-b', version: 7, snapshot: snapB, sourceAgentId: 'id-b' })
const host = { key: 'combo-a-b', name: '组合 A+B', description: 'd', icon: '🧩', themeId: '' }

check('packageFromPublished extracts manifest fields', () => {
  assert.equal(pkgA.packageKey, 'pkg-a')
  assert.equal(pkgA.packageVersion, 3)
  assert.equal(pkgA.name, '包 A')
  assert.deepEqual(pkgA.contents.toolAllowlist, ['tool_a', 'shared_tool'])
  assert.deepEqual(pkgA.contents.pluginIds, ['plug-a'])
  assert.equal(pkgA.contents.pages[0].id, 'page-a')
  assert.ok(pkgA.checksum.startsWith('sha256:'))
})
check('packageFromPublished checksum is deterministic and content-sensitive', () => {
  const again = packageFromPublished({ agentKey: 'pkg-a', version: 3, snapshot: snapA })
  assert.equal(again.checksum, pkgA.checksum)
  const changed = packageFromPublished({ agentKey: 'pkg-a', version: 3, snapshot: { ...snapA, instructions: 'A 的说明（改）' } })
  assert.notEqual(changed.checksum, pkgA.checksum)
})
check('packageFromPublished rejects mismatched key', () => {
  expectCode('BAD_SNAPSHOT', () => packageFromPublished({ agentKey: 'other', version: 1, snapshot: snapA }))
})

const { config, manifest } = composePackages([pkgA, pkgB], host)
check('compose: manifest schema + both packages listed in order', () => {
  assert.equal(manifest.schemaVersion, MANIFEST_SCHEMA)
  assert.deepEqual(manifest.packages.map((p) => `${p.packageKey}@v${p.packageVersion}`), ['pkg-a@v3', 'pkg-b@v7'])
  assert.equal(manifest.host.key, 'combo-a-b')
})
check('compose: instructions have routing header + both prefixed sections in order', () => {
  const ia = config.instructions.indexOf('## 能力包：包 A（pkg-a@v3）')
  const ib = config.instructions.indexOf('## 能力包：包 B（pkg-b@v7）')
  assert.ok(ia > 0 && ib > ia, 'sections should be present in order')
  assert.ok(config.instructions.includes('A 的说明。') && config.instructions.includes('B 的说明。'))
  assert.ok(config.instructions.startsWith('# 多能力包对话（宿主自动合成）'))
})
check('compose: lists are union-deduped with first-seen order', () => {
  assert.deepEqual(config.toolAllowlist, ['tool_a', 'shared_tool', 'tool_b'])
  assert.deepEqual(config.skillIds, ['sk-shared', 'sk-a', 'sk-b'])
  assert.deepEqual(config.toolApproval, ['tool_a'])
  assert.deepEqual(config.pluginIds, ['plug-a', 'plug-b'])
})
check('compose: pages / flows / uiBindings merged by id / tool', () => {
  assert.deepEqual(config.pages.map((p) => p.id), ['page-a', 'page-b'])
  assert.deepEqual(config.flows.map((f) => f.id), ['flow-a', 'flow-b'])
  assert.deepEqual(config.uiBindings.map((b) => b.tool), ['tool_a'])
  assert.deepEqual(manifest.merged.pages, ['page-a', 'page-b'])
})
check('compose: host display fields come from the explicit host argument', () => {
  assert.equal(config.key, 'combo-a-b')
  assert.equal(config.name, '组合 A+B')
  assert.equal(config.icon, '🧩')
  assert.equal(config.themeId, '')
})
check('compose: input snapshots are not mutated', () => {
  assert.equal(snapA.pages[0].html, '<form>A</form>')
  config.pages[0].html = 'mutated'
  assert.equal(snapA.pages[0].html, '<form>A</form>')
})

check('conflict: page id defined differently is rejected', () => {
  const snapB2 = { ...snapB, pages: [...snapB.pages, { id: 'page-a', title: '冲突页', html: '<form>X</form>' }] }
  expectCode('CONFLICT_PAGE_ID', () => composePackages([pkgA, packageFromPublished({ agentKey: 'pkg-b', version: 1, snapshot: snapB2 })], host))
})
check('conflict: flow id defined differently is rejected', () => {
  const snapB2 = { ...snapB, flows: [...snapB.flows, { id: 'flow-a', title: '冲突流程', steps: [] }] }
  expectCode('CONFLICT_FLOW_ID', () => composePackages([pkgA, packageFromPublished({ agentKey: 'pkg-b', version: 1, snapshot: snapB2 })], host))
})
check('conflict: same tool with a different uiBinding is rejected', () => {
  const snapB2 = { ...snapB, ui_bindings: [{ tool: 'tool_a', when: '$.ok', ui: { type: 'job' } }] }
  expectCode('CONFLICT_UI_BINDING', () => composePackages([pkgA, packageFromPublished({ agentKey: 'pkg-b', version: 1, snapshot: snapB2 })], host))
})
check('conflict: same uiBinding for the same tool is deduped', () => {
  const snapB2 = { ...snapB, ui_bindings: [structuredClone(snapA.ui_bindings[0])] }
  const { config: c2, manifest: m2 } = composePackages([pkgA, packageFromPublished({ agentKey: 'pkg-b', version: 1, snapshot: snapB2 })], host)
  assert.equal(c2.uiBindings.length, 1)
  assert.ok(m2.decisions.some((d) => d.rule === 'same-tool-identical-dedupe'))
})
check('conflict: identical page id is deduped with a decision record', () => {
  const snapB2 = { ...snapB, pages: [...snapB.pages, structuredClone(snapA.pages[0])] }
  const { config: c2, manifest: m2 } = composePackages([pkgA, packageFromPublished({ agentKey: 'pkg-b', version: 1, snapshot: snapB2 })], host)
  assert.deepEqual(c2.pages.map((p) => p.id), ['page-a', 'page-b'])
  assert.ok(m2.decisions.some((d) => d.rule === 'same-id-identical-dedupe' && d.id === 'page-a'))
})
check('conflict: host field disagreement (model) is rejected', () => {
  const snapB2 = { ...snapB, model_instance_id: 'model-1' }
  expectCode('CONFLICT_HOST_FIELD', () => composePackages([pkgA, packageFromPublished({ agentKey: 'pkg-b', version: 1, snapshot: snapB2 })], host))
})
check('conflict: host field disagreement (knowledgeQaEnabled) is rejected', () => {
  const snapB2 = { ...snapB, knowledge_qa_enabled: true }
  expectCode('CONFLICT_HOST_FIELD', () => composePackages([pkgA, packageFromPublished({ agentKey: 'pkg-b', version: 1, snapshot: snapB2 })], host))
})
check('conflict: defaultSkillId disagreement is rejected', () => {
  const sA = { ...snapA, default_skill_id: 'sk-a' }
  const sB = { ...snapB, skill_ids: ['sk-shared', 'sk-b', 'sk-x'], default_skill_id: 'sk-b' }
  expectCode('CONFLICT_DEFAULT_SKILL', () => composePackages([packageFromPublished({ agentKey: 'pkg-a', version: 1, snapshot: sA }), packageFromPublished({ agentKey: 'pkg-b', version: 1, snapshot: sB })], host))
})
check('conflict: defaultSkillId must be part of merged skillIds', () => {
  const sA = { ...snapA, default_skill_id: 'sk-missing' }
  expectCode('DEFAULT_SKILL_NOT_BOUND', () => composePackages([packageFromPublished({ agentKey: 'pkg-a', version: 1, snapshot: sA }), pkgB], host))
})
check('conflict: composed key must differ from every package key', () => {
  expectCode('HOST_KEY_CONFLICT', () => composePackages([pkgA, pkgB], { ...host, key: 'pkg-a' }))
})
check('conflict: duplicate package is rejected', () => {
  expectCode('DUPLICATE_PACKAGE', () => composePackages([pkgA, pkgA], host))
})
check('conflict: empty package list is rejected', () => {
  expectCode('NO_PACKAGES', () => composePackages([], host))
})
check('conflict: flow referencing a missing page is rejected', () => {
  const sA = { ...snapA, flows: [{ id: 'flow-a', title: 'A', steps: [{ type: 'open_form', pageId: 'page-ghost' }] }] }
  expectCode('FLOW_DANGLING_PAGE', () => composePackages([packageFromPublished({ agentKey: 'pkg-a', version: 1, snapshot: sA })], host))
})
check('conflict: flow referencing a missing component is rejected', () => {
  const sA = { ...snapA, flows: [{ id: 'flow-a', title: 'A', steps: [{ type: 'custom', componentId: 'comp-ghost' }] }] }
  expectCode('FLOW_DANGLING_COMPONENT', () => composePackages([packageFromPublished({ agentKey: 'pkg-a', version: 1, snapshot: sA })], host))
})
check('host key / name are required', () => {
  expectCode('HOST_KEY_REQUIRED', () => composePackages([pkgA], { ...host, key: '' }))
  expectCode('HOST_NAME_REQUIRED', () => composePackages([pkgA], { ...host, name: '' }))
})
check('compose is deterministic (same inputs → same config, ignoring manifest timestamp)', () => {
  const a = composePackages([pkgA, pkgB], host)
  const b = composePackages([pkgA, pkgB], host)
  assert.equal(stableStringify(a.config), stableStringify(b.config))
})
check('sameAgentConfig compares the admin row shape with the composed config', () => {
  const row = { ...config }
  assert.equal(sameAgentConfig(row, config), true)
  assert.equal(sameAgentConfig({ ...row, toolAllowlist: ['tool_a'] }, config), false)
  assert.equal(sameAgentConfig({ ...row, pages: [] }, config), false)
})

console.log(`\n${failures.length ? `FAILED ${failures.length}` : 'ALL PASS'} — ${pass} checks passed, ${failures.length} failed`)
process.exitCode = failures.length ? 1 : 0
