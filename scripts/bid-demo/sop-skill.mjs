// T-0112b · 标书编制 SOP Skill（ordinary）：源文件解析 + 幂等 ensure（创建 / 更新 / 发布 / 启用）。
//
// 源文件：scripts/bid-demo/skill/bid-sop/SKILL.md（frontmatter: name / description；正文可含
// {{OPEN_FORM_TOOL}} 等占位符，由 compiledNames 渲染）。SKILL.md 是唯一事实源；
// admin 里的 Skill 由本模块从源文件生成，不手工维护第二份。
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
export const SOP_SKILL_DIR = path.join(HERE, 'skill', 'bid-sop')
export const SOP_SKILL_FILE = path.join(SOP_SKILL_DIR, 'SKILL.md')
export const SOP_SKILL_SLUG = 'bid-sop'
export const SOP_SKILL_SCENARIO = '标书编制助手（bid-desk）的作业细则：主流程字段、修改分支、问答口径与失败处理'

/** 极简 frontmatter：只认顶层 `key: value` 单行。 */
export function parseFrontmatter(text) {
  const m = /^---\r?\n([\s\S]*?)\r?\n---\r?\n?/.exec(text)
  if (!m) return { data: {}, body: text }
  const data = {}
  for (const line of m[1].split(/\r?\n/)) {
    const mm = /^([A-Za-z0-9_-]+):\s*(.*)$/.exec(line)
    if (mm) data[mm[1]] = mm[2].trim()
  }
  return { data, body: text.slice(m[0].length) }
}

export function loadSopSource(file = SOP_SKILL_FILE) {
  const raw = fs.readFileSync(file, 'utf8')
  const { data, body } = parseFrontmatter(raw)
  const name = String(data.name || '').trim()
  const description = String(data.description || '').trim()
  if (!name) throw new Error('SKILL.md frontmatter 缺少 name：' + file)
  if (!description) throw new Error('SKILL.md frontmatter 缺少 description：' + file)
  if (description.length > 1000) throw new Error('SKILL.md description 超过 1000 字：' + description.length)
  return { name, description, template: body.trim(), raw }
}

/** 把 {{OPEN_FORM_TOOL}} / {{PROPOSE_TOOL}} / {{REVIEW_TOOL}} / {{ASSEMBLE_TOOL}} 换成编译后的真实工具名。 */
export function renderSop(template, compiledNames) {
  const map = {
    OPEN_FORM_TOOL: compiledNames.open_form,
    PROPOSE_TOOL: compiledNames.propose,
    REVIEW_TOOL: compiledNames.review,
    ASSEMBLE_TOOL: compiledNames.assemble,
  }
  let out = String(template)
  for (const [key, value] of Object.entries(map)) {
    if (!value) throw new Error('renderSop: missing compiled name for ' + key)
    out = out.split(`{{${key}}}`).join(value)
  }
  const left = /\{\{[A-Z_]+\}\}/.exec(out)
  if (left) throw new Error('renderSop: unresolved placeholder ' + left[0])
  return out.trim()
}

function sameSkillMd(a, b) {
  return JSON.stringify(a || null) === JSON.stringify(b || null)
}

/**
 * 幂等 ensure 标书编制 SOP Skill。
 * @param {(method:string, path:string, body?:any) => Promise<{status:number, json:any, text?:string}>} call
 * @param {{open_form:string, propose:string, review:string, assemble:string}} compiledNames
 */
export async function ensureSopSkill(call, compiledNames, { log = () => {}, dryRun = false } = {}) {
  const source = loadSopSource()
  const body = renderSop(source.template, compiledNames)
  const skillMd = { name: SOP_SKILL_SLUG, description: source.description }
  const releaseNotes = 'T-0112b：标书编制 SOP 迁入 ordinary Skill（instructions 只留身份/路由/硬门禁）'

  const listRes = await call('GET', '/admin-api/api/skills')
  if (listRes.status !== 200) throw new Error(`list skills failed: HTTP ${listRes.status}`)
  const listed = Array.isArray(listRes.json) ? listRes.json : (listRes.json && listRes.json.data) || []
  const candidates = listed.filter((s) => s && s.type === 'ordinary' && s.name === source.name)
  if (candidates.length > 1) throw new Error(`同名 ordinary Skill 多于一个：${candidates.map((s) => s.id).join(', ')}`)
  let existing = candidates[0] || null
  let action = 'unchanged'

  if (dryRun) {
    if (!existing) {
      return { skillId: null, action: 'would-create', name: source.name, description: source.description, bodyChars: body.length, publishedVersion: null, enabled: false }
    }
    const changed = !(existing.description === source.description && String(existing.scenario || '') === SOP_SKILL_SCENARIO
      && String(existing.skillMarkdown ?? '') === body && sameSkillMd(existing.config && existing.config.skillMd, skillMd))
    const lc = existing.lifecycle || {}
    const needsPublish = !lc.publishedVersion || lc.hasUnpublishedChanges === true || changed
    return {
      skillId: existing.id, action: (changed || needsPublish || existing.enabled !== true) ? 'would-update' : 'unchanged',
      name: source.name, description: source.description, bodyChars: body.length,
      publishedVersion: lc.publishedVersion || null, enabled: existing.enabled === true,
    }
  }

  if (!existing) {
    const payload = {
      name: source.name, description: source.description, scenario: SOP_SKILL_SCENARIO,
      type: 'ordinary', config: { skillMarkdown: body, skillMd }, skillMarkdown: body, enabled: false,
    }
    const created = await call('POST', '/admin-api/api/skills', payload)
    if (created.status >= 300) throw new Error(`create skill failed: HTTP ${created.status} ${JSON.stringify(created.json).slice(0, 500)}`)
    const id = (created.json && (created.json.id || (created.json.data && created.json.data.id))) || ''
    if (!id) throw new Error('create skill: response has no id')
    action = 'created'
    log(`+ 新建 Skill「${source.name}」→ ${id}（草稿）`)
    const got = await call('GET', `/admin-api/api/skills/${id}`)
    if (got.status !== 200) throw new Error(`get skill failed: HTTP ${got.status}`)
    existing = got.json
  }

  const id = existing.id
  const metadataChanged = !(
    existing.type === 'ordinary'
    && existing.name === source.name
    && existing.description === source.description
    && String(existing.scenario || '') === SOP_SKILL_SCENARIO
    && String(existing.skillMarkdown ?? '') === body
    && sameSkillMd(existing.config && existing.config.skillMd, skillMd)
  )
  if (metadataChanged && action !== 'created') {
    const payload = {
      name: source.name, description: source.description, scenario: SOP_SKILL_SCENARIO,
      type: 'ordinary', config: { ...(existing.config || {}), skillMarkdown: body, skillMd },
      skillMarkdown: body, enabled: Boolean(existing.enabled),
    }
    const updated = await call('PUT', `/admin-api/api/skills/${id}`, payload)
    if (updated.status >= 300) throw new Error(`update skill failed: HTTP ${updated.status} ${JSON.stringify(updated.json).slice(0, 500)}`)
    action = 'updated'
    log(`~ 更新 Skill「${source.name}」（${id}）`)
  }

  let current = await call('GET', `/admin-api/api/skills/${id}`)
  if (current.status !== 200) throw new Error(`get skill failed: HTTP ${current.status}`)
  let skill = current.json
  const lc = skill.lifecycle || {}
  if (!lc.publishedVersion || lc.hasUnpublishedChanges) {
    const published = await call('POST', `/admin-api/api/skills/${id}/publish`, { releaseNotes })
    if (published.status >= 300) throw new Error(`publish skill failed: HTTP ${published.status} ${JSON.stringify(published.json).slice(0, 500)}`)
    const version = (published.json && ((published.json.release && published.json.release.version) || published.json.version)) || ''
    log(`↑ 发布 Skill「${source.name}」→ v${version}`)
    if (action !== 'created') action = 'updated'
    current = await call('GET', `/admin-api/api/skills/${id}`)
    skill = current.json
  }
  if (skill.enabled !== true) {
    const enabled = await call('PATCH', `/admin-api/api/skills/${id}/enabled`, { enabled: true })
    if (enabled.status >= 300) throw new Error(`enable skill failed: HTTP ${enabled.status} ${JSON.stringify(enabled.json).slice(0, 500)}`)
    log(`✓ 启用 Skill「${source.name}」`)
    if (action !== 'created') action = 'updated'
    current = await call('GET', `/admin-api/api/skills/${id}`)
    skill = current.json
  }

  if (String(skill.skillMarkdown ?? '') !== body) throw new Error('skill read-back mismatch: skillMarkdown differs from rendered SOP')
  if (skill.enabled !== true) throw new Error('skill read-back mismatch: not enabled')
  return {
    skillId: id,
    action,
    name: source.name,
    description: source.description,
    bodyChars: body.length,
    publishedVersion: (skill.lifecycle && skill.lifecycle.publishedVersion) || null,
    enabled: skill.enabled === true,
  }
}
