import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import test from 'node:test'
import { strToU8, zipSync } from 'fflate'

import { AskaiSkillProvider } from '../src/askai-skill-provider.mjs'
import { registerSkillResourceTool } from '../src/skill-resource-tool.mjs'
import { SkillInvocationTracker } from '../src/skill-invocation-tracker.mjs'

function bundledSkill(name, files) {
  const archive = Buffer.from(zipSync(Object.fromEntries(
    Object.entries(files).map(([path, text]) => [`${name}/${path}`, strToU8(text)]),
  )))
  return {
    name,
    version: 'skill-v1',
    source_id: `source-${name}`,
    display_name: name,
    source_scope: 'organization',
    kind: 'workflow',
    description: name,
    when_to_use: `Use ${name}`,
    content: `# ${name}`,
    bundle_root: `${name}/`,
    bundle_digest: createHash('sha256').update(archive).digest('hex'),
    bundle_archive_base64: archive.toString('base64'),
  }
}

function invoked(skillName) {
  return { type: 'tool/call', data: { name: 'skill', arguments: { name: skillName } } }
}

test('two bundled Skills read their references alternately regardless of which was invoked last', async () => {
  const root = await mkdtemp(join(tmpdir(), 'movo-multi-skill-resources-'))
  const plainNotes = bundledSkill('plain-notes', { 'SKILL.md': '# plain-notes' })
  delete plainNotes.bundle_archive_base64
  delete plainNotes.bundle_digest
  delete plainNotes.bundle_root
  const profile = {
    skills: [
      bundledSkill('analytics-reporting', {
        'SKILL.md': '# analytics-reporting',
        'references/metric-definitions.md': 'Revenue = gross bookings - refunds',
        'references/shared-guidance.md': 'Analytics shared guidance',
      }),
      bundledSkill('marketing-review', {
        'SKILL.md': '# marketing-review',
        'references/marketing-copy-playbook.md': 'Lead with the customer outcome.',
        'references/shared-guidance.md': 'Marketing shared guidance',
      }),
      // Mirrors T-0110b: selected, but it has no package resources of its own.
      plainNotes,
    ],
  }
  try {
    const provider = new AskaiSkillProvider(profile, { storageRoot: root })
    const invocations = new SkillInvocationTracker(profile)
    let contract
    const ctx = { tools: { register(value) { contract = value; return () => {} } } }
    registerSkillResourceTool(ctx, { provider, invocations })
    const exec = { agent: { id: 'session-multi' } }
    const read = (args, execContext = exec) => contract.execute(args, execContext)

    invocations.observe('session-multi', invoked('marketing-review'))
    invocations.observe('session-multi', invoked('plain-notes'))
    assert.equal(invocations.current('session-multi'), 'plain-notes')

    assert.deepEqual(
      await read({ path: 'references/marketing-copy-playbook.md' }),
      {
        skill: 'marketing-review',
        path: 'references/marketing-copy-playbook.md',
        content: 'Lead with the customer outcome.',
        startLine: 1, endLine: 1, totalLines: 1, truncated: false,
      },
    )

    invocations.observe('session-multi', invoked('analytics-reporting'))
    const analytics = await read({ path: 'references/metric-definitions.md' })
    assert.equal(analytics.skill, 'analytics-reporting')
    assert.equal(analytics.content, 'Revenue = gross bookings - refunds')
    const marketingAgain = await read({ path: 'references/marketing-copy-playbook.md' })
    assert.equal(marketingAgain.skill, 'marketing-review')
    assert.equal(marketingAgain.content, 'Lead with the customer outcome.')

    // Selected Skills remain addressable after the turn that invoked them ends.
    invocations.observe('session-multi', { type: 'turn/end', data: {} })
    assert.equal((await read({ path: 'references/metric-definitions.md' })).skill, 'analytics-reporting')

    // A path present in both packages must be disambiguated with an explicit Skill name.
    await assert.rejects(read({ path: 'references/shared-guidance.md' }), /ambiguous across selected Skills/)
    assert.equal(
      (await read({ skill: 'analytics-reporting', path: 'references/shared-guidance.md' })).content,
      'Analytics shared guidance',
    )
    assert.equal(
      (await read({ skill: 'marketing-review', path: 'references/shared-guidance.md' })).content,
      'Marketing shared guidance',
    )
    await assert.rejects(read({ path: 'references/missing.md' }), /not found in any selected Skill/)
    await assert.rejects(
      read({ path: 'references/missing.md' }, { agent: { id: 'session-unknown' } }),
      /Select or invoke a Skill/,
    )
  } finally {
    await rm(root, { recursive: true, force: true })
  }
})

test('explicit skill parameter reads a package without consulting the latest invocation', async () => {
  const calls = []
  let contract
  const ctx = { tools: { register(value) { contract = value; return () => {} } } }
  const provider = {
    hasResourceBundles: () => true,
    async readTextResource(name, options) {
      calls.push({ name, options })
      return { skill: name, content: `${name}:${options.path}` }
    },
  }
  registerSkillResourceTool(ctx, {
    provider,
    invocations: { current: () => 'analytics-reporting', selected: () => ['analytics-reporting', 'marketing-review'] },
  })
  assert.deepEqual(
    await contract.execute(
      { skill: 'marketing-review', path: 'references/marketing-copy-playbook.md', line_count: 5 },
      { agent: { id: 'session-a' } },
    ),
    { skill: 'marketing-review', content: 'marketing-review:references/marketing-copy-playbook.md' },
  )
  assert.deepEqual(calls, [{
    name: 'marketing-review',
    options: { path: 'references/marketing-copy-playbook.md', startLine: undefined, lineCount: 5 },
  }])
})
