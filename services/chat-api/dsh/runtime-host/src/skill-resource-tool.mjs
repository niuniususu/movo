export const SKILL_RESOURCE_READ_TOOL = 'skill_resource_read'

const PARAMETERS = Object.freeze({
  type: 'object',
  properties: {
    skill: {
      type: 'string',
      minLength: 1,
      description: 'Name of the Skill package that owns the resource. Optional when the path identifies exactly one selected Skill; pass it when several selected Skills share the path.',
    },
    path: {
      type: 'string',
      minLength: 1,
      description: 'Path relative to the Skill package, for example assets/contacts.json.',
    },
    start_line: {
      type: 'integer',
      minimum: 1,
      description: 'First line to return. Defaults to 1.',
    },
    line_count: {
      type: 'integer',
      minimum: 1,
      maximum: 500,
      description: 'Maximum number of lines to return. Defaults to 200.',
    },
  },
  required: ['path'],
  additionalProperties: false,
})

function selectedSkillNames(invocations, sessionId) {
  const selected = typeof invocations?.selected === 'function' ? invocations.selected(sessionId) : undefined
  const names = Array.isArray(selected) ? selected.filter(name => typeof name === 'string' && name) : []
  if (names.length > 0) return [...new Set(names)]
  // Older/injected trackers may only expose the most recent Skill.
  const current = invocations?.current?.(sessionId)
  return current ? [current] : []
}

async function readFromSelectedSkills(provider, skillNames, options) {
  if (skillNames.length === 1) return await provider.readTextResource(skillNames[0], options)
  const matches = []
  const failures = []
  for (const skillName of skillNames) {
    try {
      matches.push({ skillName, result: await provider.readTextResource(skillName, options) })
      if (matches.length > 1) break
    } catch (error) {
      failures.push(`${skillName}: ${error?.message ?? String(error)}`)
    }
  }
  if (matches.length === 1) return matches[0].result
  if (matches.length > 1) {
    throw new Error(
      `Skill resource path is ambiguous across selected Skills (${matches.map(match => match.skillName).join(', ')}): `
      + `${options.path}. Pass skill to choose one.`,
    )
  }
  throw new Error(
    `Skill resource was not found in any selected Skill (${skillNames.join(', ')}): ${options.path}`
    + (failures.length > 0 ? ` [${failures.join('; ')}]` : ''),
  )
}

export function registerSkillResourceTool(ctx, { provider, invocations }) {
  if (!provider?.hasResourceBundles()) return undefined
  return ctx.tools.register({
    name: SKILL_RESOURCE_READ_TOOL,
    description: 'Read a UTF-8 text resource from a selected MOVO Skill package. Use relative paths named in SKILL.md, such as assets/*.json or references/*.md. Pass skill to choose the package when several selected Skills contain the path.',
    parameters: PARAMETERS,
    output: {
      schema: { type: 'object' },
      render: (_args, value) => [{ type: 'text', text: JSON.stringify(value) }],
    },
    isConcurrencySafe: () => true,
    execute: async (args, exec) => {
      const sessionId = exec.agent?.id
      if (!sessionId) throw new Error('Skill resource read requires an active session')
      const options = {
        path: args.path,
        startLine: args.start_line,
        lineCount: args.line_count,
      }
      const requestedSkill = typeof args.skill === 'string' ? args.skill.trim() : ''
      if (requestedSkill) return await provider.readTextResource(requestedSkill, options)
      const skillNames = selectedSkillNames(invocations, sessionId)
      if (skillNames.length === 0) throw new Error('Select or invoke a Skill before reading package resources')
      return await readFromSelectedSkills(provider, skillNames, options)
    },
  })
}
