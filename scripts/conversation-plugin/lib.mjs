// T-0111b / GitHub #42 — Conversation Plugin composer (pure library).
//
// 把一个已发布业务 Agent 的「发布快照」抽成对话能力包（Conversation Plugin），
// 再把多个包静态合成为一份标准业务 Agent 配置。不依赖平台服务代码，只依赖
// 输入快照的字段名（snake_case，来自 GET /business-agents/{id}/versions）。
//
// 设计见 docs/adr/0048-conversation-plugin-packages.md（docs 仓）。
import crypto from 'node:crypto'

export const MANIFEST_SCHEMA = 'conversation-plugin/0.1'

/** 进包字段（snake_case 快照键 → manifest 里的 camelCase 键）。 */
const PACKAGE_LISTS = [
  ['skill_ids', 'skillIds'],
  ['tool_allowlist', 'toolAllowlist'],
  ['tool_approval', 'toolApproval'],
  ['plugin_ids', 'pluginIds'],
]

/** 宿主字段：必须所有包一致，否则冲突拒绝（v0 规则）。 */
const HOST_AGREEMENT_FIELDS = [
  'model_instance_id',
  'reasoning_level',
  'knowledge_base_ids',
  'knowledge_qa_enabled',
  'sub_agents',
  'cards',
  'entry',
]

export class ComposeError extends Error {
  constructor(code, message, detail) {
    super(message)
    this.name = 'ComposeError'
    this.code = code
    this.detail = detail ?? null
  }
}

/** 键排序的确定性 JSON，用于比较与校验和。 */
export function stableStringify(value) {
  if (Array.isArray(value)) return '[' + value.map(stableStringify).join(',') + ']'
  if (value && typeof value === 'object') {
    return '{' + Object.keys(value).sort().map((k) => JSON.stringify(k) + ':' + stableStringify(value[k])).join(',') + '}'
  }
  return JSON.stringify(value === undefined ? null : value)
}

function uniq(list) {
  return [...new Set((list || []).map((x) => String(x)))]
}

function asArray(v) {
  return Array.isArray(v) ? v : []
}

function asObject(v) {
  return v && typeof v === 'object' && !Array.isArray(v) ? v : {}
}

/**
 * 从 admin API 的发布快照抽出一个对话能力包 manifest。
 * @param {{ agentKey: string, version: number, snapshot: object, sourceAgentId?: string }} input
 */
export function packageFromPublished({ agentKey, version, snapshot, sourceAgentId = '' }) {
  const s = asObject(snapshot)
  if (!s.key) throw new ComposeError('BAD_SNAPSHOT', `snapshot for ${agentKey}@v${version} has no key`)
  if (s.key !== agentKey) {
    throw new ComposeError('BAD_SNAPSHOT', `snapshot key ${s.key} does not match requested agent ${agentKey}`)
  }
  const contents = {
    instructions: String(s.instructions || ''),
    skillIds: uniq(asArray(s.skill_ids)),
    defaultSkillId: String(s.default_skill_id || ''),
    toolAllowlist: uniq(asArray(s.tool_allowlist)),
    toolApproval: uniq(asArray(s.tool_approval)),
    pluginIds: uniq(asArray(s.plugin_ids)),
    pages: asArray(s.pages).map((p) => structuredClone(p)),
    flows: asArray(s.flows).map((f) => structuredClone(f)),
    uiBindings: asArray(s.ui_bindings).map((b) => structuredClone(b)),
  }
  const host = {
    modelInstanceId: String(s.model_instance_id || ''),
    reasoningLevel: String(s.reasoning_level || ''),
    knowledgeBaseIds: uniq(asArray(s.knowledge_base_ids)),
    knowledgeQaEnabled: Boolean(s.knowledge_qa_enabled),
    subAgents: asArray(s.sub_agents).map((x) => structuredClone(x)),
    cards: asArray(s.cards).map((x) => structuredClone(x)),
    entry: asObject(s.entry),
  }
  return {
    packageKey: agentKey,
    packageVersion: Number(version),
    sourceAgentId: String(sourceAgentId || ''),
    name: String(s.name || agentKey),
    description: String(s.description || ''),
    icon: String(s.icon || ''),
    themeId: String(s.theme_id || ''),
    checksum: 'sha256:' + crypto.createHash('sha256').update(stableStringify(contents), 'utf8').digest('hex'),
    contents,
    host,
  }
}

/**
 * 合成多个对话能力包。返回标准业务 Agent 配置（camelCase，admin API 的 payload 形状）
 * 与一份可审计的 manifest。任何冲突都会抛 ComposeError（code 前缀 CONFLICT_*）。
 *
 * @param {Array<ReturnType<typeof packageFromPublished>>} packages
 * @param {{ key: string, name: string, description?: string, icon?: string, themeId?: string }} host
 */
export function composePackages(packages, host) {
  const pkgs = asArray(packages)
  if (pkgs.length === 0) throw new ComposeError('NO_PACKAGES', 'at least one package is required')
  const key = String(host?.key || '').trim()
  const name = String(host?.name || '').trim()
  if (!key) throw new ComposeError('HOST_KEY_REQUIRED', 'composed agent needs an explicit key')
  if (!name) throw new ComposeError('HOST_NAME_REQUIRED', 'composed agent needs an explicit name')
  if (pkgs.some((p) => p.packageKey === key)) {
    throw new ComposeError('HOST_KEY_CONFLICT', `composed agent key ${key} must differ from every package key`)
  }
  const seenKeys = new Set()
  for (const p of pkgs) {
    if (seenKeys.has(p.packageKey)) throw new ComposeError('DUPLICATE_PACKAGE', `package ${p.packageKey} is listed twice`)
    seenKeys.add(p.packageKey)
  }

  const decisions = []
  const mergeList = (snake, camel, sourceOf) => {
    const out = []
    for (const p of pkgs) {
      for (const v of asArray(p.contents?.[camel] ?? p.contents?.[snake])) {
        if (!out.includes(v)) out.push(v)
      }
    }
    decisions.push({ field: camel, rule: 'union-dedupe', result: out, from: sourceOf })
    return out
  }

  // ---- lists: union, first-seen order --------------------------------------
  const skillIds = mergeList('skill_ids', 'skillIds', Object.fromEntries(pkgs.map((p) => [p.packageKey, p.contents.skillIds])))
  const toolAllowlist = mergeList('tool_allowlist', 'toolAllowlist', Object.fromEntries(pkgs.map((p) => [p.packageKey, p.contents.toolAllowlist])))
  const toolApproval = mergeList('tool_approval', 'toolApproval', Object.fromEntries(pkgs.map((p) => [p.packageKey, p.contents.toolApproval])))
  const pluginIds = mergeList('plugin_ids', 'pluginIds', Object.fromEntries(pkgs.map((p) => [p.packageKey, p.contents.pluginIds])))

  // ---- defaultSkillId: all non-empty values must agree ---------------------
  const defaults = [...new Set(pkgs.map((p) => p.contents.defaultSkillId).filter(Boolean))]
  if (defaults.length > 1) {
    throw new ComposeError('CONFLICT_DEFAULT_SKILL', `packages disagree on defaultSkillId: ${defaults.join(' vs ')}`, { defaults })
  }
  const defaultSkillId = defaults[0] || ''
  if (defaultSkillId && !skillIds.includes(defaultSkillId)) {
    throw new ComposeError('DEFAULT_SKILL_NOT_BOUND', `defaultSkillId ${defaultSkillId} is not in the merged skillIds`)
  }

  // ---- pages by id ----------------------------------------------------------
  const pages = []
  const pageOwner = new Map()
  for (const p of pkgs) {
    for (const page of asArray(p.contents.pages)) {
      const id = String(page?.id || '')
      if (!id) throw new ComposeError('BAD_PAGE', `package ${p.packageKey} has a page without id`)
      const existing = pageOwner.get(id)
      if (existing) {
        if (stableStringify(existing.page) !== stableStringify(page)) {
          throw new ComposeError('CONFLICT_PAGE_ID', `page id ${id} is defined differently by ${existing.owner} and ${p.packageKey}`, { pageId: id, owners: [existing.owner, p.packageKey] })
        }
        decisions.push({ field: 'pages', rule: 'same-id-identical-dedupe', id, owners: [existing.owner, p.packageKey] })
        continue
      }
      pageOwner.set(id, { owner: p.packageKey, page })
      pages.push(structuredClone(page))
    }
  }

  // ---- flows by id ----------------------------------------------------------
  const flows = []
  const flowOwner = new Map()
  for (const p of pkgs) {
    for (const flow of asArray(p.contents.flows)) {
      const id = String(flow?.id || '')
      if (!id) throw new ComposeError('BAD_FLOW', `package ${p.packageKey} has a flow without id`)
      const existing = flowOwner.get(id)
      if (existing) {
        if (stableStringify(existing.flow) !== stableStringify(flow)) {
          throw new ComposeError('CONFLICT_FLOW_ID', `flow id ${id} is defined differently by ${existing.owner} and ${p.packageKey}`, { flowId: id, owners: [existing.owner, p.packageKey] })
        }
        decisions.push({ field: 'flows', rule: 'same-id-identical-dedupe', id, owners: [existing.owner, p.packageKey] })
        continue
      }
      flowOwner.set(id, { owner: p.packageKey, flow })
      flows.push(structuredClone(flow))
    }
  }
  // flow references must resolve inside the merged page set
  for (const flow of flows) {
    for (const step of asArray(flow.steps)) {
      if (step?.type === 'open_form' && step.pageId && !pageOwner.has(step.pageId)) {
        throw new ComposeError('FLOW_DANGLING_PAGE', `flow ${flow.id} step references missing page ${step.pageId}`)
      }
      if (step?.componentId && !pageOwner.has(step.componentId)) {
        throw new ComposeError('FLOW_DANGLING_COMPONENT', `flow ${flow.id} step references missing component ${step.componentId}`)
      }
    }
  }

  // ---- uiBindings by tool ---------------------------------------------------
  const uiBindings = []
  const bindingOwner = new Map()
  for (const p of pkgs) {
    for (const binding of asArray(p.contents.uiBindings)) {
      const tool = String(binding?.tool || '')
      if (!tool) throw new ComposeError('BAD_UI_BINDING', `package ${p.packageKey} has a uiBinding without tool`)
      const existing = bindingOwner.get(tool)
      if (existing) {
        if (stableStringify(existing.binding) !== stableStringify(binding)) {
          throw new ComposeError('CONFLICT_UI_BINDING', `uiBinding for tool ${tool} differs between ${existing.owner} and ${p.packageKey}`, { tool, owners: [existing.owner, p.packageKey] })
        }
        decisions.push({ field: 'uiBindings', rule: 'same-tool-identical-dedupe', tool, owners: [existing.owner, p.packageKey] })
        continue
      }
      bindingOwner.set(tool, { owner: p.packageKey, binding })
      uiBindings.push(structuredClone(binding))
    }
  }

  // ---- host agreement fields ------------------------------------------------
  const hostResolved = {}
  for (const snake of HOST_AGREEMENT_FIELDS) {
    const camel = snake.replace(/_([a-z])/g, (_, c) => c.toUpperCase())
    const values = new Map()
    for (const p of pkgs) values.set(stableStringify(p.host?.[camel]), { value: p.host?.[camel], owners: [...(values.get(stableStringify(p.host?.[camel]))?.owners || []), p.packageKey] })
    if (values.size > 1) {
      throw new ComposeError('CONFLICT_HOST_FIELD', `packages disagree on host field ${camel}`, { field: camel, values: Object.fromEntries([...values].map(([k, v]) => [k, v.owners])) })
    }
    hostResolved[camel] = structuredClone([...values.values()][0].value)
  }

  // ---- instructions: prefixed, in package order -----------------------------
  const header = [
    '# 多能力包对话（宿主自动合成）',
    '',
    `本对话同时安装了 ${pkgs.length} 个对话能力包：`,
    ...pkgs.map((p) => `- ${p.name}（${p.packageKey}）：${p.description || '见下方说明'}`),
    '',
    '每个包只在用户意图属于它时生效：先判断用户的意图属于哪个包，再只使用该包的工具、页面、流程与规则，不要混用不同包的工具或界面。',
    '如果一个请求确实跨包，先完成当前包需要的步骤，再明确告诉用户接下来切换到哪个包。',
  ].join('\n')
  const sections = pkgs.map((p) => {
    const tag = `## 能力包：${p.name}（${p.packageKey}@v${p.packageVersion}）`
    const desc = p.description ? `适用场景：${p.description}\n\n` : ''
    return `${tag}\n\n${desc}${p.contents.instructions.trim()}`
  })
  // No trailing newline: admin API strips() instructions on write, and the composed
  // config should compare equal to what the API reads back.
  const instructions = [header, ...sections].join('\n\n---\n\n').trim()

  const config = {
    key,
    name,
    description: String(host.description ?? ''),
    icon: String(host.icon ?? ''),
    themeId: String(host.themeId ?? ''),
    instructions,
    skillIds,
    defaultSkillId,
    knowledgeBaseIds: hostResolved.knowledgeBaseIds,
    knowledgeQaEnabled: hostResolved.knowledgeQaEnabled,
    modelInstanceId: hostResolved.modelInstanceId,
    toolAllowlist,
    toolApproval,
    pluginIds,
    subAgents: hostResolved.subAgents,
    cards: hostResolved.cards,
    entry: hostResolved.entry,
    pages,
    flows,
    uiBindings,
    reasoningLevel: hostResolved.reasoningLevel,
  }

  const manifest = {
    schemaVersion: MANIFEST_SCHEMA,
    generatedAt: new Date().toISOString(),
    host: { key, name, description: config.description, icon: config.icon, themeId: config.themeId },
    packages: pkgs.map((p) => ({
      packageKey: p.packageKey,
      packageVersion: p.packageVersion,
      sourceAgentId: p.sourceAgentId,
      name: p.name,
      description: p.description,
      checksum: p.checksum,
      contributes: {
        instructionsChars: p.contents.instructions.length,
        skillIds: p.contents.skillIds,
        toolAllowlist: p.contents.toolAllowlist,
        toolApproval: p.contents.toolApproval,
        pluginIds: p.contents.pluginIds,
        pages: asArray(p.contents.pages).map((x) => x.id),
        flows: asArray(p.contents.flows).map((x) => x.id),
        uiBindings: asArray(p.contents.uiBindings).map((x) => x.tool),
      },
    })),
    merged: {
      instructionsChars: instructions.length,
      skillIds,
      defaultSkillId,
      toolAllowlist,
      toolApproval,
      pluginIds,
      pages: pages.map((x) => x.id),
      flows: flows.map((x) => x.id),
      uiBindings: uiBindings.map((x) => x.tool),
      host: {
        modelInstanceId: config.modelInstanceId,
        reasoningLevel: config.reasoningLevel,
        knowledgeBaseIds: config.knowledgeBaseIds,
        knowledgeQaEnabled: config.knowledgeQaEnabled,
        subAgents: config.subAgents.map((x) => x.key),
        cards: config.cards.length,
        entry: config.entry,
      },
    },
    decisions,
  }
  return { config, manifest }
}

/** 把一个合成后的 config 与 admin API 里已有 Agent 行做等值比较（只比可写字段）。 */
export function sameAgentConfig(agentRow, config) {
  const fields = ['name', 'description', 'icon', 'themeId', 'instructions', 'skillIds', 'defaultSkillId', 'knowledgeBaseIds', 'knowledgeQaEnabled', 'modelInstanceId', 'toolAllowlist', 'toolApproval', 'pluginIds', 'subAgents', 'cards', 'entry', 'pages', 'flows', 'uiBindings', 'reasoningLevel']
  return fields.every((f) => stableStringify(agentRow?.[f] ?? null) === stableStringify(config?.[f] ?? null))
}
