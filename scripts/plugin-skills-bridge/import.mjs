#!/usr/bin/env node
// T-0110b / GitHub #38 · 把 DSH 插件包自带的 Agent Skills（SKILL.md）桥接成 MOVO ordinary Skill
//
// 用法（Node 24，无第三方依赖）：
//   node import.mjs --plugin <插件目录> --list
//   node import.mjs --from-desktop dsh-expert --skill analytics-reporting --out map.json
//   node import.mjs --from-desktop dsh-expert --skill marketing-review --skill analytics-reporting --out map.json
//   node import.mjs --plugin <dir> --skill <name> --dry-run
//
// 关键选项：
//   --plugin <dir>           本地插件包根目录（含 package.json / skills 目录）
//   --from-desktop <name>    ~/.dsh/profiles/desktop/node_modules/<name>（可用 --node-modules 改根目录）
//   --skill <name|dir>       可重复；按 frontmatter name、目录名或相对目录匹配；不传时单个 skill 自动选，多个必须显式指定或 --all
//   --list                   只列出发现的 skills，不写任何东西
//   --dry-run                只输出计划（不创建/更新/发布/启用）
//   --out <file>             把映射 JSON 同时写入文件（默认打印到 stdout）
//   --release-notes <text>   发布说明（默认 "Imported from DSH plugin <plugin>"）
//   --scenario <text>        可选：覆盖 MOVO Skill 的 scenario（when_to_use 的来源）；默认保留现值/空
//   --force                  资源强制重传一次（内容相同的重试/损坏修复用）
//   --force-name             允许覆盖同名但不是本桥接创建的 ordinary Skill
//   --base-url <url>         默认 http://localhost:3000 或 MOVO_BASE_URL
//   --admin-prefix <prefix>  默认 /admin-api/api
//   --token <token>          默认 MOVO_ADMIN_TOKEN，否则读 --tokens / MOVO_TOKENS 指向的 tokens.json 的 adminToken
//   --tokens <file>          默认 D:/movo-poc/poc/tokens.json（相对仓库 ../poc/tokens.json）
//   --save-token             401 自动用同目录 credentials.json 重新登录后写回 tokens 文件（默认只改内存）
//
// 幂等：优先按 config.pluginSkillsBridge 的 marker（plugin + skill + dir）匹配；找不到再按同名
// ordinary Skill 匹配。元数据/资源/版本都没变时不 PUT、不 publish、不 PATCH。会先 GET 最新配置，
// 只写本桥接拥有的字段；其它字段（例如其他人在 config 里加的键）保留。

import fs from 'node:fs'
import path from 'node:path'
import {
  AdminApi, connectApi, defaultDesktopModules, parseArgs, listPluginSkills, loadSkillSource,
  buildMarker, sameMarker, sameSkillMd, desiredConfig, sha256, writeJsonFile, nowIso, ApiError,
} from './lib.mjs'

const HELP = `DSH 插件 skills → MOVO Skill 桥接（T-0110b / #38）

用法：
  node import.mjs --plugin <插件目录> --list
  node import.mjs --from-desktop <插件包名> --skill <skill 名> [--skill ...] [--out map.json]
  node import.mjs --plugin <插件目录> --skill <name> [--dry-run] [--out map.json]

选项：--skill、--all、--list、--dry-run、--out、--release-notes、--scenario、--force、--force-name、
      --plugin、--from-desktop、--node-modules、--plugin-name、--base-url、--admin-prefix、--token、
      --tokens、--save-token、--quiet
`

function log(message) { process.stderr.write(message + '\n') }

function resolvePlugin(args, listed) {
  const pluginArg = args.get('plugin')
  const desktopArg = args.get('from-desktop')
  if (pluginArg && desktopArg) throw new Error('--plugin 与 --from-desktop 只能二选一')
  if (!pluginArg && !desktopArg) throw new Error('缺少 --plugin <目录> 或 --from-desktop <插件包名>（--help 看用法）')
  if (desktopArg) {
    const nodeModules = path.resolve(args.get('node-modules') || defaultDesktopModules())
    const pluginDir = path.resolve(nodeModules, String(desktopArg))
    if (!fs.existsSync(pluginDir)) throw new Error(`桌面 profile 里找不到插件包：${pluginDir}（可用 --node-modules 指定 node_modules 根目录）`)
    return { pluginDir, pluginKey: String(args.get('plugin-name') || String(desktopArg).replace(/^@[^/]+\//, '')) }
  }
  return { pluginDir: path.resolve(String(pluginArg)), pluginKey: args.get('plugin-name') ? String(args.get('plugin-name')) : undefined }
}

function filterSkills(listed, args) {
  const wanted = args.all('skill').flatMap((value) => String(value).split(',')).map((value) => value.trim().toLowerCase()).filter(Boolean)
  if (!wanted.length) {
    if (args.has('all')) return [...listed.skills]
    if (listed.skills.length === 1) return [...listed.skills]
    if (listed.skills.length === 0) throw new Error('该插件里没有找到 SKILL.md')
    throw new Error(`发现 ${listed.skills.length} 个 skills，请用 --skill 指定（可重复）或 --all；先用 --list 查看名单`)
  }
  const selected = []
  const missing = []
  for (const want of wanted) {
    const hit = listed.skills.find((skill) => [skill.sourceName, skill.slug, skill.dirName, skill.relDir]
      .some((value) => value.toLowerCase() === want) || skill.relDir.toLowerCase().endsWith('/' + want))
    if (!hit) missing.push(want)
    else if (!selected.includes(hit)) selected.push(hit)
  }
  if (missing.length) {
    throw new Error(`找不到 skill：${missing.join(', ')}。可选：${listed.skills.map((skill) => skill.sourceName).join(', ')}`)
  }
  return selected
}

function printList(listed) {
  process.stdout.write(`插件 ${listed.pluginKey} ${listed.meta.version ? 'v' + listed.meta.version : ''} · ${listed.pluginDir}\n`)
  for (const skill of listed.skills) {
    process.stdout.write(`${skill.sourceName}\t${skill.relDir}\t${skill.description.slice(0, 120)}\n`)
  }
  process.stdout.write(`共 ${listed.skills.length} 个 skill\n`)
}

function findExisting(skills, marker, desired) {
  const byMarker = skills.find((skill) => {
    const value = skill?.config?.pluginSkillsBridge
    return value && value.plugin === marker.plugin && value.skill === marker.skill && value.dir === marker.dir
  })
  if (byMarker) return { skill: byMarker, matchedBy: 'marker' }
  const byName = skills.find((skill) => skill.name === desired.name)
  if (byName) return { skill: byName, matchedBy: 'name' }
  return { skill: null, matchedBy: null }
}

function encodePath(relPath) {
  return relPath.split('/').map((part) => encodeURIComponent(part)).join('/')
}

function sameFileList(files, resources) {
  const a = [...(files ?? [])].map((item) => `${item.path}:${item.size}`).sort()
  const b = resources.map((item) => `${item.path}:${item.size}`).sort()
  return a.length === b.length && a.every((value, index) => value === b[index])
}

function sameName(value) {
  return typeof value === 'string' && value.trim() !== ''
}

async function runImport(args) {
  const { api, baseUrl } = connectApi(args)
  const dryRun = args.has('dry-run')
  const force = args.has('force')
  const forceName = args.has('force-name')
  const releaseNotes = String(args.get('release-notes') || '')

  // ── 发现 ────────────────────────────────────────────────────────────────
  const pre = resolvePlugin(args)
  const listed = listPluginSkills({ pluginDir: pre.pluginDir, pluginName: pre.pluginKey })
  if (args.has('list')) { printList(listed); return 0 }
  const selected = filterSkills(listed, args)
  const plugin = {
    key: listed.pluginKey,
    name: listed.meta.name,
    packageName: listed.meta.packageName,
    version: listed.meta.version,
    description: listed.meta.description,
    skillsDir: listed.meta.hasSkillsDir,
    dir: listed.pluginDir,
    skillCount: listed.skills.length,
  }
  log(`插件 ${plugin.key}${plugin.version ? ' v' + plugin.version : ''} → 选中 ${selected.length} 个 skill：${selected.map((s) => s.sourceName).join(', ')}${dryRun ? '（dry-run）' : ''}`)

  const existingSkills = await api.get('/skills')
  const skillsBefore = new Map(existingSkills.map((skill) => [skill.id, skill]))

  // 预校验同名/跨插件冲突（不改任何东西）
  const wantedNames = new Set()
  for (const item of selected) {
    const source = loadSkillSource({
      pluginDir: listed.pluginDir, pluginKey: listed.pluginKey, pluginVersion: listed.meta.version,
      sourceName: item.sourceName, skillDir: item.dir, sourceRelDir: item.relDir,
    })
    const marker = buildMarker({
      pluginKey: listed.pluginKey, pluginVersion: listed.meta.version, sourceName: source.sourceName,
      relDir: item.relDir, slug: source.slug, sourceDigest: source.sourceDigest, resourceDigest: source.resourceDigest,
    })
    const existing = findExisting(existingSkills, marker, source).skill
    if (!existing) continue
    const existingMarker = existing.config?.pluginSkillsBridge
    if (existingMarker && (existingMarker.plugin !== marker.plugin || existingMarker.skill !== marker.skill || existingMarker.dir !== marker.dir)) {
      throw new Error(`同名 Skill「${source.name}」已由另一个来源桥接（${existingMarker.plugin} / ${existingMarker.skill} / ${existingMarker.dir}）；拒绝覆盖，请先改名或先处理冲突`)
    }
    if (existing.type !== 'ordinary') throw new Error(`同名 Skill「${source.name}」是 ${existing.type} 类型，不是本桥接的 ordinary Skill；拒绝覆盖（如确认要覆盖请先手工处理）`)
    if (!existingMarker && !forceName) {
      throw new Error(`同名 ordinary Skill「${source.name}」不是本桥接创建的（无 pluginSkillsBridge marker）；确认要认领/覆盖请加 --force-name`)
    }
    if (wantedNames.has(source.name)) throw new Error('本次选择里出现同名 skill：' + source.name)
    wantedNames.add(source.name)
  }

  const results = []
  let changed = 0

  for (const item of selected) {
    const source = loadSkillSource({
      pluginDir: listed.pluginDir, pluginKey: listed.pluginKey, pluginVersion: listed.meta.version,
      sourceName: item.sourceName, skillDir: item.dir, sourceRelDir: item.relDir,
    })
    const marker = buildMarker({
      pluginKey: listed.pluginKey, pluginVersion: listed.meta.version, sourceName: source.sourceName,
      relDir: item.relDir, slug: source.slug, sourceDigest: source.sourceDigest, resourceDigest: source.resourceDigest,
    })
    const scenario = args.has('scenario') ? String(args.get('scenario')) : undefined
    const found = findExisting(existingSkills, marker, source)
    let existing = found.skill
    const matchedBy = found.matchedBy ?? 'created'
    const entry = {
      name: source.name,
      slug: source.slug,
      skillId: existing?.id ?? null,
      action: 'unchanged',
      matchedBy,
      enabled: existing?.enabled ?? false,
      publishedVersionBefore: existing?.lifecycle?.publishedVersion || null,
      publishedVersion: existing?.lifecycle?.publishedVersion || null,
      source: {
        plugin: listed.pluginKey,
        pluginVersion: listed.meta.version,
        skillDir: item.dir,
        relDir: item.relDir,
        skillMdSha256: source.skillMdSha256,
        sourceDigest: source.sourceDigest,
        resourceDigest: source.resourceDigest,
        descriptionLength: source.description.length,
        bodyLength: source.body.length,
        resources: source.resources.map((resource) => ({ path: resource.path, size: resource.size })),
        skipped: [...source.skipped, ...source.ignoredRootFiles],
        frontmatterKeys: source.frontmatterKeys,
        frontmatter: source.frontmatter,
      },
    }

    if (!existing) {
      if (dryRun) {
        entry.action = 'would-create'
        entry.enabled = false
        entry.wouldPublish = true
        entry.wouldEnable = true
        results.push(entry)
        log(`  [dry-run] 新建 ${source.name}：${source.resources.length} 个资源，${source.body.length} 字正文`)
        continue
      }
      const payload = {
        name: source.name,
        description: source.description,
        scenario: scenario ?? '',
        type: 'ordinary',
        config: desiredConfig({}, source.body, source.skillMd, marker),
        skillMarkdown: source.body,
        enabled: false,
      }
      const created = await api.post('/skills', payload)
      entry.skillId = created.id
      entry.action = 'created'
      entry.matchedBy = 'created'
      existing = await api.get(`/skills/${created.id}`)
      entry.enabled = existing.enabled
      log(`  + 新建 Skill ${source.name} → ${created.id}（草稿）`)
    }

    const id = existing.id
    const currentScenario = scenario !== undefined ? scenario : String(existing.scenario || '')
    const metadataChanged = !(existing.type === 'ordinary'
      && existing.name === source.name
      && existing.description === source.description
      && String(existing.scenario || '') === currentScenario
      && String(existing.skillMarkdown ?? '') === source.body
      && sameSkillMd(existing.config?.skillMd, source.skillMd)
      && sameMarker(existing.config?.pluginSkillsBridge, marker))

    let files
    try { files = await api.get(`/skills/${id}/files`) } catch (error) {
      if (error instanceof ApiError && error.status === 404) files = []
      else throw error
    }
    const existingFileList = [...files].map((file) => ({ path: file.path, size: file.size }))
    const markerResourceDigest = existing.config?.pluginSkillsBridge?.resourceDigest
    const filesNeedSync = force || markerResourceDigest !== marker.resourceDigest || !sameFileList(existingFileList, source.resources)

    if (dryRun) {
      entry.action = (metadataChanged || filesNeedSync || existing.lifecycle?.hasUnpublishedChanges || existing.enabled !== true) ? 'would-update' : 'unchanged'
      entry.metadataChanged = metadataChanged
      entry.filesNeedSync = filesNeedSync
      entry.wouldPublish = !existing.lifecycle?.publishedVersion || existing.lifecycle?.hasUnpublishedChanges === true || metadataChanged || filesNeedSync
      entry.wouldEnable = existing.enabled !== true
      entry.resourceCountCurrent = existingFileList.length
      entry.resourceCountDesired = source.resources.length
      results.push(entry)
      log(`  [dry-run] ${entry.action === 'unchanged' ? '不变' : '将更新'} ${source.name}（${id}）：metadataChanged=${metadataChanged} filesNeedSync=${filesNeedSync} enabled=${existing.enabled}`)
      continue
    }

    const actions = []
    if (entry.action !== 'created') entry.action = 'unchanged'

    if (metadataChanged) {
      const payload = {
        name: source.name,
        description: source.description,
        scenario: currentScenario,
        type: 'ordinary',
        config: desiredConfig(existing.config, source.body, source.skillMd, marker),
        skillMarkdown: source.body,
        enabled: Boolean(existing.enabled),
      }
      await api.put(`/skills/${id}`, payload)
      actions.push('metadata-updated')
      entry.action = entry.action === 'created' ? 'created' : 'updated'
      log(`  ~ 更新元数据/正文 ${source.name}（${id}）`)
    }

    if (filesNeedSync) {
      const desiredPaths = new Set(source.resources.map((resource) => resource.path))
      let removed = 0
      for (const old of existingFileList) {
        if (desiredPaths.has(old.path)) continue
        await api.delete(`/skills/${id}/files/${encodePath(old.path)}`)
        removed += 1
      }
      let uploaded = 0
      for (const resource of source.resources) {
        await api.put(`/skills/${id}/files/${encodePath(resource.path)}`, { content: resource.content })
        uploaded += 1
      }
      actions.push(`files-synced:+${uploaded}/-${removed}`)
      if (entry.action !== 'created') entry.action = 'updated'
      log(`  ~ 同步资源 ${source.name}（${id}）：上传 ${uploaded}，删除 ${removed}`)
    }

    // 读最新草稿状态：确保发布，且最终 enabled=true（否则不进 catalog）
    let current = await api.get(`/skills/${id}`)
    if (!current.lifecycle?.publishedVersion || current.lifecycle?.hasUnpublishedChanges) {
      const versionBefore = current.lifecycle?.publishedVersion || null
      const published = await api.post(`/skills/${id}/publish`, {
        releaseNotes: releaseNotes || `Imported from DSH plugin ${listed.pluginKey}`,
      })
      actions.push(`published:${versionBefore || '-'}→${published.release.version}`)
      entry.publishedVersionBefore = versionBefore
      if (entry.action !== 'created') entry.action = 'updated'
      log(`  ↑ 发布 ${source.name} → v${published.release.version}`)
      current = published.skill || await api.get(`/skills/${id}`)
    }
    if (current.enabled !== true) {
      current = await api.patch(`/skills/${id}/enabled`, { enabled: true })
      actions.push('enabled')
      log(`  ✓ 启用 ${source.name}`)
      if (entry.action !== 'created') entry.action = 'updated'
    }

    const finalSkill = await api.get(`/skills/${id}`)
    entry.skillId = id
    entry.enabled = finalSkill.enabled === true
    entry.publishedVersion = finalSkill.lifecycle?.publishedVersion || null
    entry.publishedVersionBefore = entry.publishedVersionBefore ?? null
    entry.packageDigest = finalSkill.package?.digest || ''
    entry.packageSlug = finalSkill.package?.slug || ''
    entry.lifecycle = finalSkill.lifecycle || null
    entry.actions = actions
    entry.checks = {
      nameMatches: finalSkill.name === source.name,
      typeOrdinary: finalSkill.type === 'ordinary',
      skillMarkdownMatches: String(finalSkill.skillMarkdown ?? '') === source.body,
      markerPresent: Boolean(finalSkill.config?.pluginSkillsBridge),
      enabled: finalSkill.enabled === true,
      published: Boolean(finalSkill.lifecycle?.publishedVersion) && finalSkill.lifecycle?.publicationStatus === 'published',
      packageFiles: finalSkill.package?.files ?? null,
    }
    if (actions.length) changed += 1
    results.push(entry)
  }

  const mapping = {
    schema: 1,
    generator: 'scripts/plugin-skills-bridge/import.mjs',
    generatedAt: nowIso(),
    baseUrl,
    dryRun,
    plugin,
    skills: results,
  }

  const outPath = args.get('out')
  if (outPath && !dryRun) writeJsonFile(String(outPath), mapping)
  process.stdout.write(JSON.stringify(mapping, null, 2) + '\n')
  log(`完成：${results.length} 个 skills，${changed} 个有改动${dryRun ? '（dry-run，未写）' : ''}${outPath && !dryRun ? '；映射已写 ' + path.resolve(String(outPath)) : ''}`)
  return 0
}

async function main() {
  const args = parseArgs(process.argv.slice(2))
  if (args.has('help') || args.has('h')) { process.stdout.write(HELP); return 0 }
  try {
    return await runImport(args)
  } catch (error) {
    process.stderr.write('ERROR: ' + (error instanceof Error ? error.message : String(error)) + '\n')
    return 1
  }
}

process.exitCode = await main()
