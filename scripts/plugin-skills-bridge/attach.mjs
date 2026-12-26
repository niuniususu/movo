#!/usr/bin/env node
// T-0110b / GitHub #38 · 把桥接出来的 MOVO Skill 并集绑定到业务 Agent 并发布
//
// 用法（Node 24，无第三方依赖）：
//   node attach.mjs --agent t106-e2e-pipeline --map ../t110-evidence/skills-bridge-map.json [--dry-run]
//   node attach.mjs --agent <key|id> --id <skillId> [--id ...] [--out attach.json]
//
// 行为：
//   1. 先 GET /skills 校验每个目标 Skill 已发布（publishedVersion 非空，publicationStatus=published）。
//   2. GET /business-agents 取目标 Agent 最新配置，skillIds 取并集（保留原顺序，新 id 追加）；
//      只 PATCH skillIds 这一个字段，不传其它字段 → 其它字段不会被覆盖；defaultSkillId 不动。
//   3. 需要时 POST /{id}/publish（写新 Agent 版本，并由 admin-api 把每个绑定 Skill 的最新发布版写进
//      skill_pins）；读回 agent 与 versions 校验。
//      - skillIds 已有目标 id 且最新版本已 pin 到目标 Skill 的最新发布版 → 不 PATCH、不 publish（幂等）。
//      - skillIds 已有目标 id，但 Skill 刚被重新发布（版本变了）→ 不 PATCH，仅 publish 刷新 pin。
//   4. --dry-run 只读：打印将发生的并集 / 是否需要发布 / pin 是否过期。
//
// 选项：--agent、--map、--id/--ids、--dry-run、--out、--base-url、--admin-prefix、--token、--tokens、
//       --save-token、--quiet。--tokens 默认同 import.mjs（D:/movo-poc/poc/tokens.json）。

import path from 'node:path'
import {
  ApiError, connectApi, parseArgs, readJsonFile, writeJsonFile, nowIso,
} from './lib.mjs'

const HELP = `把桥接的 MOVO Skill 绑定到业务 Agent（T-0110b / #38）

用法：
  node attach.mjs --agent <key|id> --map <import 输出的映射 JSON> [--dry-run] [--out attach.json]
  node attach.mjs --agent <key|id> --id <skillId> [--id ...]

选项：--agent（必填）、--map、--id/--ids（可重复/逗号分隔）、--dry-run、--out、--base-url、
      --admin-prefix、--token、--tokens、--save-token、--quiet
`

function log(message) { process.stderr.write(message + '\n') }

function snapshotAgentFields(agent) {
  const fields = ['name', 'description', 'instructions', 'defaultSkillId', 'knowledgeBaseIds', 'knowledgeQaEnabled',
    'modelInstanceId', 'toolAllowlist', 'toolApproval', 'pluginIds', 'subAgents', 'cards', 'entry', 'pages', 'flows',
    'uiBindings', 'reasoningLevel', 'status']
  return Object.fromEntries(fields.map((field) => [field, JSON.stringify(agent[field] ?? null)]))
}

function collectIds(args) {
  const ids = []
  for (const value of [...args.all('id'), ...args.all('ids')]) {
    ids.push(...String(value).split(',').map((part) => part.trim()).filter(Boolean))
  }
  if (args.get('map')) {
    const mapPath = path.resolve(String(args.get('map')))
    const map = readJsonFile(mapPath)
    for (const skill of map.skills ?? []) if (skill?.skillId) ids.push(String(skill.skillId))
  }
  return [...new Set(ids)]
}

async function runAttach(args) {
  const { api, baseUrl } = connectApi(args)
  const agentArg = String(args.get('agent') || '').trim()
  if (!agentArg) throw new Error('缺少 --agent <key|id>（--help 看用法）')
  const dryRun = args.has('dry-run')
  const ids = collectIds(args)
  if (!ids.length) throw new Error('没有可绑定的 skill id：传 --map <import 输出.json> 或 --id <skillId>')

  // ── 1. 校验目标 Skill 已发布 ─────────────────────────────────────────────
  const allSkills = await api.get('/skills')
  const byId = new Map(allSkills.map((skill) => [skill.id, skill]))
  const skills = []
  for (const id of ids) {
    const skill = byId.get(id)
    if (!skill) throw new Error('目标 Skill 不存在：' + id)
    const lifecycle = skill.lifecycle || {}
    if (lifecycle.publicationStatus !== 'published' || !lifecycle.publishedVersion) {
      throw new Error(`目标 Skill 尚未发布，不能绑定：${skill.name || id}（${id}）。先 import.mjs 发布并启用。`)
    }
    if (skill.enabled !== true) {
      throw new Error(`目标 Skill 处于停用状态，绑定后不会进 catalog：${skill.name || id}（${id}）。先 PATCH /skills/${id}/enabled。`)
    }
    skills.push({
      skillId: id, name: skill.name, type: skill.type,
      publishedVersion: String(lifecycle.publishedVersion),
      hasUnpublishedChanges: Boolean(lifecycle.hasUnpublishedChanges),
      packageDigest: skill.package?.digest || '',
    })
  }

  // ── 2. 读最新 Agent，算并集 ──────────────────────────────────────────────
  const agents = await api.get('/business-agents')
  const agent = agents.find((item) => item.key === agentArg || item.id === agentArg)
  if (!agent) throw new Error(`找不到业务 Agent：${agentArg}（按 key 或 id 匹配）`)
  const beforeFields = snapshotAgentFields(agent)
  const beforeIds = [...(agent.skillIds ?? [])]
  const mergedIds = [...beforeIds]
  const addedIds = []
  for (const id of ids) if (!mergedIds.includes(id)) { mergedIds.push(id); addedIds.push(id) }

  let versionsBefore = await api.get(`/business-agents/${agent.id}/versions`)
  versionsBefore = Array.isArray(versionsBefore) ? versionsBefore : []
  const latestBefore = versionsBefore[0] ?? null
  const pinsBefore = Array.isArray(latestBefore?.snapshot?.skill_pins) ? latestBefore.snapshot.skill_pins : []
  const pinBySkill = new Map(pinsBefore.map((pin) => [String(pin.skillId || ''), pin]))
  const stalePins = skills.filter((skill) => {
    const pin = pinBySkill.get(skill.skillId)
    return !pin || String(pin.version) !== skill.publishedVersion
  }).map((skill) => ({
    skillId: skill.skillId, name: skill.name, targetVersion: skill.publishedVersion,
    pinnedVersion: pinBySkill.get(skill.skillId)?.version ?? null,
  }))

  const changedIds = addedIds.length > 0
  const willPublish = changedIds || stalePins.length > 0 || !latestBefore
  const plan = {
    agent: {
      id: agent.id, key: agent.key, name: agent.name,
      publishedVersionBefore: agent.publishedVersion,
      skillIdsBefore: beforeIds, skillIdsAfter: mergedIds, addedIds, removedIds: [],
      defaultSkillIdBefore: agent.defaultSkillId, defaultSkillIdAfter: agent.defaultSkillId,
    },
    skills,
    pins: { latestAgentVersion: latestBefore?.version ?? null, before: pinsBefore, stale: stalePins, wouldRefresh: willPublish },
    actions: [
      ...(changedIds ? ['patch-skillIds'] : []),
      ...(willPublish ? ['publish-agent'] : []),
    ],
  }

  if (dryRun) {
    log(`[dry-run] Agent ${agent.key}：skillIds ${beforeIds.length} → ${mergedIds.length}（新增 ${addedIds.length}）；需要发布 Agent=${willPublish}`)
    process.stdout.write(JSON.stringify({ schema: 1, generator: 'scripts/plugin-skills-bridge/attach.mjs', generatedAt: nowIso(), baseUrl, dryRun: true, ...plan, result: 'dry-run' }, null, 2) + '\n')
    return 0
  }

  // ── 3. PATCH（只 skillIds）+ publish（需要时）──────────────────────────────
  const actions = []
  let publishResult = null
  if (changedIds) {
    await api.patch(`/business-agents/${agent.id}`, { skillIds: mergedIds })
    actions.push('patch-skillIds')
    log(`~ PATCH Agent ${agent.key} skillIds：+${addedIds.length}`)
  }
  if (willPublish) {
    publishResult = await api.post(`/business-agents/${agent.id}/publish`, {})
    actions.push(`publish-agent:v${publishResult.publishedVersion}`)
    log(`↑ publish Agent ${agent.key} → v${publishResult.publishedVersion}`)
  } else {
    log(`= Agent ${agent.key} 已是目标 skillIds 且 pin 最新，无需改动`)
  }

  // ── 4. 读回校验 ──────────────────────────────────────────────────────────
  const afterAgent = await api.get(`/business-agents/${agent.id}`)
  const afterFields = snapshotAgentFields(afterAgent)
  const fieldDiffs = Object.keys(beforeFields).filter((field) => beforeFields[field] !== afterFields[field])
  const versionsAfter = await api.get(`/business-agents/${agent.id}/versions`)
  const latestAfter = versionsAfter[0] ?? null
  const pinsAfter = Array.isArray(latestAfter?.snapshot?.skill_pins) ? latestAfter.snapshot.skill_pins : []
  const pinAfterBySkill = new Map(pinsAfter.map((pin) => [String(pin.skillId || ''), pin]))
  const pinChecks = skills.map((skill) => {
    const pin = pinAfterBySkill.get(skill.skillId)
    return {
      skillId: skill.skillId, name: skill.name, targetVersion: skill.publishedVersion,
      pinnedVersion: pin?.version ?? null, pinnedDigest: pin?.digest ?? null,
      pinnedToLatest: Boolean(pin) && String(pin.version) === skill.publishedVersion,
    }
  })

  const checks = {
    everyTargetSkillIdPresent: skills.every((skill) => afterAgent.skillIds?.includes(skill.skillId)),
    skillIdsEqualUnion: JSON.stringify(afterAgent.skillIds) === JSON.stringify(mergedIds),
    defaultSkillIdUnchanged: afterAgent.defaultSkillId === agent.defaultSkillId,
    otherFieldsUnchanged: fieldDiffs.filter((field) => field !== 'status').length === 0,
    fieldDiffs,
    pinnedToLatest: pinChecks.every((check) => check.pinnedToLatest),
    latestSnapshotContainsTargetIds: skills.every((skill) => (latestAfter?.snapshot?.skill_ids ?? []).includes(skill.skillId)),
    publishedVersionAdvanced: !willPublish || afterAgent.publishedVersion === publishResult?.publishedVersion,
  }
  const failed = Object.entries(checks).filter(([key, value]) => typeof value === 'boolean' && value === false).map(([key]) => key)
  const result = {
    schema: 1,
    generator: 'scripts/plugin-skills-bridge/attach.mjs',
    generatedAt: nowIso(),
    baseUrl,
    dryRun: false,
    agent: {
      id: agent.id, key: agent.key, name: agent.name,
      publishedVersionBefore: agent.publishedVersion,
      publishedVersionAfter: afterAgent.publishedVersion,
      skillIdsBefore: beforeIds, skillIdsAfter: afterAgent.skillIds,
      addedIds, removedIds: [],
      defaultSkillIdBefore: agent.defaultSkillId, defaultSkillIdAfter: afterAgent.defaultSkillId,
    },
    skills,
    pins: {
      latestAgentVersionBefore: latestBefore?.version ?? null,
      latestAgentVersionAfter: latestAfter?.version ?? null,
      staleBefore: stalePins,
      after: pinChecks,
      raw: pinsAfter,
    },
    actions,
    checks,
    result: failed.length ? 'failed' : (actions.length ? 'updated' : 'unchanged'),
    failures: failed,
    publishResult,
  }

  const outPath = args.get('out')
  if (outPath) writeJsonFile(String(outPath), result)
  process.stdout.write(JSON.stringify(result, null, 2) + '\n')
  if (failed.length) {
    log('校验失败：' + failed.join(', '))
    return 1
  }
  log(`完成：Agent ${agent.key} skillIds=${afterAgent.skillIds.length}；最新 pin 全部对齐=${checks.pinnedToLatest}；结果=${result.result}`)
  return 0
}

async function main() {
  const args = parseArgs(process.argv.slice(2))
  if (args.has('help') || args.has('h')) { process.stdout.write(HELP); return 0 }
  try {
    return await runAttach(args)
  } catch (error) {
    process.stderr.write('ERROR: ' + (error instanceof Error ? error.message : String(error)) + '\n')
    return 1
  }
}

process.exitCode = await main()
