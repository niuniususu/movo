// T-0110b / GitHub #38 · DSH 插件 skills → MOVO Skill 桥接（共享模块）
//
// 只读本地插件包里的 SKILL.md 与文本资源；经 admin-api（默认 /admin-api/api）
// 把技能写进 MOVO 的 ordinary Skill 生命周期（草稿 → 发布 → 启用）。
// Node 24，无第三方依赖。管理员令牌优先取 --token / MOVO_ADMIN_TOKEN，
// 其次读 tokens 文件（默认 D:/movo-poc/poc/tokens.json）。

import fs from 'node:fs'
import path from 'node:path'
import os from 'node:os'
import crypto from 'node:crypto'
import { fileURLToPath } from 'node:url'

export const HERE = path.dirname(fileURLToPath(import.meta.url))

// Agent Skills 规范 + MOVO skill_directory.py 只接受这三类资源目录。
export const RESOURCE_PREFIXES = ['references/', 'scripts/', 'assets/']
export const MAX_FILE_BYTES = 8 * 1024 * 1024
export const MAX_FILES = 1000
export const MAX_UNCOMPRESSED_BYTES = 16 * 1024 * 1024
export const MAX_NAME_LENGTH = 120
export const MAX_DESCRIPTION_LENGTH = 1000 // MOVO skill_md 上限 1024，留一点余量
const SKIP_DIRS = new Set(['node_modules', '.git', '.hg', '.svn', '__pycache__', '.venv', 'venv'])

export const sha256 = (value) => crypto.createHash('sha256').update(value).digest('hex')

export function stableStringify(value) {
  if (Array.isArray(value)) return '[' + value.map(stableStringify).join(',') + ']'
  if (value && typeof value === 'object') {
    return '{' + Object.keys(value).sort()
      .filter((key) => value[key] !== undefined)
      .map((key) => JSON.stringify(key) + ':' + stableStringify(value[key])).join(',') + '}'
  }
  return JSON.stringify(value)
}

export function parseArgs(argv) {
  const out = { positional: [], values: new Map() }
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i]
    if (arg === '--') { out.positional.push(...argv.slice(i + 1)); break }
    if (!arg.startsWith('--')) { out.positional.push(arg); continue }
    const eq = arg.indexOf('=')
    let key
    let value
    if (eq > 0) {
      key = arg.slice(2, eq)
      value = arg.slice(eq + 1)
    } else {
      key = arg.slice(2)
      const next = argv[i + 1]
      if (next !== undefined && !next.startsWith('--')) { value = next; i += 1 } else value = true
    }
    const list = out.values.get(key) ?? []
    list.push(value)
    out.values.set(key, list)
  }
  return {
    positional: out.positional,
    all(key) { return out.values.get(key) ?? [] },
    get(key, fallback = undefined) {
      const list = out.values.get(key)
      return list === undefined ? fallback : list[list.length - 1]
    },
    has(key) { return out.values.has(key) },
  }
}

export function defaultTokensPath() {
  if (process.env.MOVO_TOKENS) return process.env.MOVO_TOKENS
  if (process.env.MOVO_TOKENS_FILE) return process.env.MOVO_TOKENS_FILE
  const candidates = [
    path.resolve(HERE, '../../../poc/tokens.json'),
    path.resolve(process.cwd(), 'poc/tokens.json'),
    path.resolve(process.cwd(), '../poc/tokens.json'),
  ]
  return candidates.find((candidate) => fs.existsSync(candidate)) ?? candidates[0]
}

export function defaultDesktopModules() {
  return process.env.MOVO_DSH_DESKTOP_NODE_MODULES
    || path.join(os.homedir(), '.dsh', 'profiles', 'desktop', 'node_modules')
}

// ---------------------------------------------------------------------------
// SKILL.md frontmatter：只解析桥接需要的顶层字段，支持块标量（| / >）、引号与嵌套 map。
// ---------------------------------------------------------------------------

function unquoteScalar(raw) {
  const value = raw.trim()
  if (value.length >= 2 && value.startsWith('"') && value.endsWith('"')) {
    return value.slice(1, -1).replace(/\\n/g, '\n').replace(/\\t/g, '\t').replace(/\\"/g, '"').replace(/\\\\/g, '\\')
  }
  if (value.length >= 2 && value.startsWith("'") && value.endsWith("'")) {
    return value.slice(1, -1).replace(/''/g, "'")
  }
  // 行尾注释

  if (value.startsWith('[') && value.endsWith(']')) {
    return value.slice(1, -1).split(',').map((item) => unquoteScalar(item)).filter((item) => item !== '')
  }
  return value
}

function blockScalar(lines, indicator) {
  const style = indicator[0] // | or >
  const chomp = indicator.includes('-') ? 'strip' : indicator.includes('+') ? 'keep' : 'clip'
  const contentLines = [...lines]
  while (contentLines.length && contentLines[contentLines.length - 1].trim() === '') contentLines.pop()
  const firstNonEmpty = contentLines.find((line) => line.trim() !== '')
  const indent = firstNonEmpty ? (firstNonEmpty.match(/^[ \t]*/)?.[0]?.length ?? 0) : 0
  const stripped = contentLines.map((line) => (line.trim() === '' ? '' : line.slice(Math.min(indent, line.length))))
  let text
  if (style === '|') {
    text = stripped.join('\n')
  } else {
    // folded（>）：段落内换行变空格，空行保留为段落分隔
    const paragraphs = []
    let current = []
    for (const line of stripped) {
      if (line === '') {
        if (current.length) { paragraphs.push(current.join(' ')); current = [] }
        paragraphs.push('')
      } else current.push(line)
    }
    if (current.length) paragraphs.push(current.join(' '))
    text = paragraphs.join('\n').replace(/\n{2,}/g, '\n\n')
  }
  if (chomp === 'strip') return text.replace(/\n+$/, '')
  if (chomp === 'keep') return text + '\n'
  return text
}

function indentOf(line) {
  return (line.match(/^[ \t]*/)?.[0] ?? '').length
}

function parseNestedMap(lines) {
  const result = {}
  const meaningful = lines.filter((line) => line.trim() !== '' && !line.trim().startsWith('#'))
  if (!meaningful.length) return result
  const baseIndent = Math.min(...meaningful.filter((line) => !line.trim().startsWith('- ')).map(indentOf))
  for (let i = 0; i < meaningful.length; i += 1) {
    const line = meaningful[i]
    const trimmed = line.trim()
    if (trimmed.startsWith('- ')) continue
    const match = /^([A-Za-z0-9_.-]+):\s*(.*)$/.exec(trimmed)
    if (!match) continue
    const key = match[1]
    const raw = match[2].trim()
    const childLines = []
    let j = i + 1
    while (j < meaningful.length && indentOf(meaningful[j]) > baseIndent) { childLines.push(meaningful[j]); j += 1 }
    if (raw === '') {
      const listItems = childLines.map((item) => item.trim()).filter((item) => item.startsWith('- '))
      if (listItems.length) result[key] = listItems.map((item) => unquoteScalar(item.slice(2).trim()))
      else if (childLines.length) result[key] = parseNestedMap(childLines)
      else result[key] = ''
    } else {
      result[key] = unquoteScalar(raw)
    }
    i = j - 1
  }
  return result
}

export function parseFrontmatter(text) {
  const normalized = String(text ?? '').replace(/^\uFEFF/, '').replace(/\r\n?/g, '\n')
  const lines = normalized.split('\n')
  if (lines[0].trim() !== '---') return { data: {}, body: normalized, raw: '' }
  let end = -1
  for (let i = 1; i < lines.length; i += 1) {
    if (lines[i].trim() === '---' || lines[i].trim() === '...') { end = i; break }
  }
  if (end < 0) return { data: {}, body: normalized, raw: '' } // 没有闭合的 frontmatter 当作正文
  const front = lines.slice(1, end).join('\n')
  const body = lines.slice(end + 1).join('\n').replace(/^\n+/, '')
  const data = {}
  const frontLines = front.split('\n')
  for (let i = 0; i < frontLines.length; i += 1) {
    const line = frontLines[i]
    if (!line.trim() || line.trim().startsWith('#') || /^[ \t]/.test(line)) continue
    const match = /^([A-Za-z0-9_-]+):(?:\s+(.*))?$/.exec(line)
    if (!match) continue
    const key = match[1]
    const raw = (match[2] ?? '').trim()
    // 收集后续缩进行（或空行）
    let j = i + 1
    const block = []
    while (j < frontLines.length && (frontLines[j].trim() === '' || /^[ \t]/.test(frontLines[j]))) {
      block.push(frontLines[j]); j += 1
    }
    if (/^[|>][+-]?[0-9]?$/.test(raw)) {
      data[key] = blockScalar(block, raw).replace(/^\n+/, '')
    } else if (raw === '') {
      if (block.some((item) => item.trim() !== '')) {
        if (block.some((item) => /^\s*-\s/.test(item))) {
          data[key] = block.map((item) => item.trim()).filter((item) => item.startsWith('- '))
            .map((item) => unquoteScalar(item.slice(2).trim()))
        } else if (block.some((item) => /^\s+[A-Za-z0-9_.-]+:/.test(item))) {
          data[key] = parseNestedMap(block)
        } else {
          data[key] = block.map((item) => item.trim()).join(' ').trim()
        }
      } else {
        data[key] = ''
      }
    } else {
      data[key] = unquoteScalar(raw)
    }
    i = j - 1
  }
  return { data, body, raw: front }
}

export function firstParagraph(body) {
  const lines = String(body ?? '').split('\n')
  const paragraph = []
  for (const line of lines) {
    const trimmed = line.trim()
    if (!trimmed) {
      if (paragraph.length) break
      continue
    }
    if (/^#{1,6}\s/.test(trimmed) || trimmed.startsWith('```') || trimmed.startsWith('<!--') || trimmed === '---') {
      if (paragraph.length) break
      continue
    }
    paragraph.push(trimmed.replace(/^[-*+]\s+/, '').replace(/[*_`]/g, ''))
  }
  return paragraph.join(' ').trim()
}

export function slugify(value, fallbackSource = '') {
  let slug = String(value ?? '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 64).replace(/-+$/g, '')
  if (!slug) slug = 'skill-' + sha256(String(fallbackSource || value || 'skill')).slice(0, 8)
  return slug
}

// ---------------------------------------------------------------------------
// 发现插件目录里的 skills（每个 SKILL.md 目录 = 一个 skill）
// ---------------------------------------------------------------------------

export function discoverSkillDirs(rootDir) {
  const root = path.resolve(rootDir)
  if (!fs.existsSync(root)) throw new Error('插件目录不存在：' + root)
  const found = []
  const stack = [root]
  while (stack.length) {
    const dir = stack.pop()
    let entries
    try { entries = fs.readdirSync(dir, { withFileTypes: true }) } catch { continue }
    for (const entry of entries) {
      if (entry.isSymbolicLink()) continue
      if (entry.isDirectory()) {
        if (SKIP_DIRS.has(entry.name)) continue
        stack.push(path.join(dir, entry.name))
      } else if (entry.isFile() && entry.name === 'SKILL.md') {
        found.push(dir)
      }
    }
  }
  found.sort()
  // 如果父 skill 目录里又出现嵌套 SKILL.md（例如 references/ 里放了示例），只保留最外层 skill。
  const accepted = []
  for (const dir of [...found].sort((a, b) => a.length - b.length)) {
    if (accepted.some((parent) => dir === parent || dir.startsWith(parent + path.sep))) {
      // 除非它处在另一个 skill 的 SKILL.md 同级目录结构里（例如 a/skills/x），
      // 这类嵌套几乎都是资源示例，不作为独立 skill 暴露。
      continue
    }
    accepted.push(dir)
  }
  return accepted.sort()
}

export function readPluginMeta(pluginDir) {
  const pkgPath = path.join(pluginDir, 'package.json')
  let pkg = null
  if (fs.existsSync(pkgPath)) {
    try { pkg = JSON.parse(fs.readFileSync(pkgPath, 'utf8')) } catch { pkg = null }
  }
  const label = pkg?.name || path.basename(pluginDir)
  return {
    name: String(label).replace(/^@[^/]+\//, ''), // @scope/pkg → pkg，便于 marker / --from-desktop 对齐
    packageName: pkg?.name || '',
    version: String(pkg?.version || ''),
    description: String(pkg?.description || ''),
    hasSkillsDir: typeof pkg?.dsh?.skillsDir === 'string' ? pkg.dsh.skillsDir : '',
  }
}

export function listPluginSkills({ pluginDir, pluginName }) {
  const root = path.resolve(pluginDir)
  const meta = readPluginMeta(root)
  const key = pluginName || meta.name || path.basename(root)
  const dirs = discoverSkillDirs(root)
  const skills = dirs.map((skillDir) => {
    const text = fs.readFileSync(path.join(skillDir, 'SKILL.md'), 'utf8')
    const { data, body } = parseFrontmatter(text)
    const relDir = path.relative(root, skillDir).split(path.sep).join('/') || '.'
    const dirName = path.basename(skillDir)
    const rawName = typeof data.name === 'string' && data.name.trim() ? data.name.trim() : dirName
    const description = (typeof data.description === 'string' && data.description.trim())
      ? data.description.trim().replace(/\s+/g, ' ')
      : firstParagraph(body) || rawName
    return {
      pluginKey: key,
      sourceName: rawName,
      slug: slugify(rawName, relDir),
      dirName,
      dir: skillDir,
      relDir,
      description: description.slice(0, MAX_DESCRIPTION_LENGTH),
    }
  })
  return { pluginDir: root, meta, pluginKey: key, skills }
}

// ---------------------------------------------------------------------------
// 读取一个 skill 目录并映射成 MOVO Skill 的期望状态
// ---------------------------------------------------------------------------

const utf8Decoder = new TextDecoder('utf-8', { fatal: true })

function readTextOrNull(buffer) {
  try {
    const text = utf8Decoder.decode(buffer)
    if (text.includes('\u0000')) return null
    return text
  } catch { return null }
}

export function loadSkillSource({ pluginDir, pluginKey, pluginVersion = '', sourceName = '', skillDir, sourceRelDir }) {
  const dir = path.resolve(skillDir)
  const skillMdPath = path.join(dir, 'SKILL.md')
  if (!fs.existsSync(skillMdPath)) throw new Error('缺少 SKILL.md：' + dir)
  const mdText = fs.readFileSync(skillMdPath, 'utf8')
  const { data, body } = parseFrontmatter(mdText)
  const dirName = path.basename(dir)
  const rawName = (typeof data.name === 'string' && data.name.trim()) ? data.name.trim() : (sourceName || dirName)
  const slug = slugify(rawName, sourceRelDir || dirName)
  const description = ((typeof data.description === 'string' && data.description.trim())
    ? data.description.trim().replace(/\s+/g, ' ')
    : firstParagraph(body) || rawName).slice(0, MAX_DESCRIPTION_LENGTH)
  const content = body.trim()
  if (!content) throw new Error('SKILL.md 正文为空：' + skillMdPath)

  const skillMd = { name: slug, description }
  for (const key of ['license', 'compatibility', 'metadata']) {
    if (data[key] !== undefined && data[key] !== '' && !(typeof data[key] === 'object' && !Array.isArray(data[key]) && Object.keys(data[key]).length === 0)) {
      skillMd[key] = data[key]
    }
  }
  const allowedTools = data.allowedTools ?? data['allowed-tools']
  if (allowedTools !== undefined && allowedTools !== '' && !(Array.isArray(allowedTools) && allowedTools.length === 0)) {
    skillMd.allowedTools = allowedTools
  }

  const resources = []
  const skipped = []
  let totalBytes = 0
  const allFiles = []
  const walk = (current) => {
    let entries
    try { entries = fs.readdirSync(current, { withFileTypes: true }) } catch { return }
    for (const entry of entries.sort((a, b) => a.name.localeCompare(b.name))) {
      const full = path.join(current, entry.name)
      if (entry.isSymbolicLink()) { skipped.push({ path: toPosix(path.relative(dir, full)), reason: 'symlink' }); continue }
      if (entry.isDirectory()) { walk(full); continue }
      if (entry.isFile()) allFiles.push(full)
    }
  }
  walk(dir)

  for (const full of allFiles) {
    const rel = toPosix(path.relative(dir, full))
    if (rel === 'SKILL.md') continue
    if (!RESOURCE_PREFIXES.some((prefix) => rel.startsWith(prefix))) continue // 非白名单路径不提示（例如 examples/README），只在统计里体现
    const size = fs.statSync(full).size
    if (size > MAX_FILE_BYTES) { skipped.push({ path: rel, reason: 'file-too-large', size }); continue }
    if (resources.length >= MAX_FILES) { skipped.push({ path: rel, reason: 'too-many-files', size }); continue }
    if (totalBytes + size > MAX_UNCOMPRESSED_BYTES) { skipped.push({ path: rel, reason: 'total-too-large', size }); continue }
    const text = readTextOrNull(fs.readFileSync(full))
    if (text === null) { skipped.push({ path: rel, reason: 'binary-or-non-utf8', size }); continue }
    resources.push({ path: rel, size, content: text, sha256: sha256(text) })
    totalBytes += size
  }

  const ignoredRootFiles = []
  // 记录有但 MOVO 目录服务不接收的资源（让映射 JSON 可审计）
  for (const full of allFiles) {
    const rel = toPosix(path.relative(dir, full))
    if (rel === 'SKILL.md') continue
    if (!RESOURCE_PREFIXES.some((prefix) => rel.startsWith(prefix))) {
      ignoredRootFiles.push({ path: rel, size: fs.statSync(full).size, reason: 'path-not-allowed-by-movo' })
    }
  }

  const resourceDigest = sha256(stableStringify(resources.map((item) => ({ path: item.path, sha256: item.sha256 }))))
  const sourceDigest = sha256(stableStringify({ skillMarkdown: content, skillMd, resources: resources.map((item) => ({ path: item.path, sha256: item.sha256 })) }))

  return {
    dir, sourceRelDir: sourceRelDir ?? toPosix(path.relative(pluginDir, dir)), pluginKey, pluginVersion,
    sourceName: rawName, name: rawName.slice(0, MAX_NAME_LENGTH), slug, description, skillMd,
    body: content, resources, skipped, ignoredRootFiles, resourceDigest, sourceDigest,
    frontmatterKeys: Object.keys(data), frontmatter: data, skillMdSha256: sha256(mdText),
  }
}

function toPosix(value) { return String(value).split(path.sep).join('/') }

export function buildMarker({ pluginKey, pluginVersion, sourceName, relDir, slug, sourceDigest, resourceDigest }) {
  return {
    schema: 1,
    source: 'dsh-plugin',
    plugin: pluginKey,
    pluginVersion: pluginVersion || '',
    skill: sourceName,
    dir: relDir,
    slug,
    sourceDigest,
    resourceDigest,
  }
}

export function sameMarker(existing, desired) {
  if (!existing || typeof existing !== 'object') return false
  return existing.schema === desired.schema
    && existing.plugin === desired.plugin
    && existing.skill === desired.skill
    && existing.dir === desired.dir
    && existing.sourceDigest === desired.sourceDigest
    && existing.resourceDigest === desired.resourceDigest
    && existing.pluginVersion === desired.pluginVersion
}

export function sameSkillMd(a, b) {
  const pick = (value) => {
    const source = value && typeof value === 'object' ? value : {}
    const out = {}
    for (const key of ['name', 'description', 'license', 'compatibility', 'metadata', 'allowedTools']) {
      if (source[key] !== undefined && source[key] !== '') out[key] = source[key]
    }
    return out
  }
  return stableStringify(pick(a)) === stableStringify(pick(b))
}

export function desiredConfig(existingConfig, body, skillMd, marker) {
  const preserved = existingConfig && typeof existingConfig === 'object' ? { ...existingConfig } : {}
  return { ...preserved, skillMarkdown: body, skillMd, pluginSkillsBridge: marker }
}

// ---------------------------------------------------------------------------
// admin-api 客户端
// ---------------------------------------------------------------------------

export class ApiError extends Error {
  constructor(message, status, body) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.body = body
  }
}

export class AdminApi {
  constructor({ baseUrl = 'http://localhost:3000', adminPrefix = '/admin-api/api', token, tokenRefresher = null, verbose = true }) {
    this.baseUrl = baseUrl.replace(/\/+$/, '')
    this.adminPrefix = adminPrefix
    this.token = token || ''
    this.tokenRefresher = tokenRefresher
    this.verbose = verbose
  }

  url(pathname) {
    return this.baseUrl + this.adminPrefix + pathname
  }

  async request(method, pathname, body, { allowEmpty = true } = {}) {
    const send = async () => fetch(this.url(pathname), {
      method,
      headers: {
        Accept: 'application/json',
        ...(this.token ? { Authorization: 'Bearer ' + this.token } : {}),
        ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
      },
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal: AbortSignal.timeout(120_000),
    })
    let response
    try {
      response = await send()
      if (response.status === 401 && this.tokenRefresher) {
        await this.tokenRefresher()
        response = await send()
      }
    } catch (error) {
      if (error instanceof ApiError) throw error
      throw new ApiError(`请求失败 ${method} ${pathname}: ${error.message}`, 0)
    }
    const text = await response.text()
    let data = null
    if (text) { try { data = JSON.parse(text) } catch { data = text } }
    if (!response.ok) {
      const detail = data && typeof data === 'object' ? (data.detail ?? data.message ?? data) : data
      throw new ApiError(`${method} ${pathname} → HTTP ${response.status}: ${typeof detail === 'string' ? detail : JSON.stringify(detail)}`, response.status, data)
    }
    if (data === null && !allowEmpty) throw new ApiError(`${method} ${pathname} 返回空响应`, response.status)
    return data
  }

  get(pathname) { return this.request('GET', pathname) }
  post(pathname, body = {}) { return this.request('POST', pathname, body) }
  put(pathname, body = {}) { return this.request('PUT', pathname, body) }
  patch(pathname, body = {}) { return this.request('PATCH', pathname, body) }
  delete(pathname) { return this.request('DELETE', pathname) }
}

export function tokenFromArgs(args) {
  if (args.get('token')) return { token: String(args.get('token')), tokensPath: '', tokens: null }
  if (process.env.MOVO_ADMIN_TOKEN) return { token: process.env.MOVO_ADMIN_TOKEN, tokensPath: '', tokens: null }
  const tokensPath = path.resolve(args.get('tokens') || defaultTokensPath())
  if (!fs.existsSync(tokensPath)) {
    throw new Error(`找不到令牌：请传 --token、设置 MOVO_ADMIN_TOKEN，或提供 tokens 文件（尝试过 ${tokensPath}）`)
  }
  const tokens = JSON.parse(fs.readFileSync(tokensPath, 'utf8').replace(/^\uFEFF/, ''))
  if (!tokens.adminToken) throw new Error('tokens 文件缺少 adminToken：' + tokensPath)
  return { token: tokens.adminToken, tokensPath, tokens }
}

// 令牌过期时（401）用同目录 credentials.json 的 adminUsername/adminPassword 重新登录；
// 只更新内存里的 token，默认不改写共享 tokens 文件（--save-token 才写回）。
export async function makeTokenRefresher({ baseUrl, tokensPath, tokens, saveToken, log = () => {} }) {
  if (!tokensPath || !tokens) return null
  const credentialsPath = path.join(path.dirname(tokensPath), 'credentials.json')
  if (!fs.existsSync(credentialsPath)) return null
  return async () => {
    const creds = JSON.parse(fs.readFileSync(credentialsPath, 'utf8').replace(/^\uFEFF/, ''))
    if (!creds.adminUsername || !creds.adminPassword) return
    log(`admin token 可能已过期 → 用 ${credentialsPath} 管理员账号重新登录`)
    const response = await fetch(baseUrl.replace(/\/+$/, '') + '/admin-api/api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username: creds.adminUsername, password: creds.adminPassword }),
      signal: AbortSignal.timeout(60_000),
    })
    const data = await response.json().catch(() => ({}))
    if (!response.ok || !data.token) throw new Error(`管理员重新登录失败（HTTP ${response.status}）`)
    tokens.adminToken = data.token
    if (data.profile) tokens.adminProfile = data.profile
    if (saveToken) fs.writeFileSync(tokensPath, JSON.stringify(tokens, null, 2) + '\n', 'utf8')
    return data.token
  }
}

export function connectApi(args, { onTokenRefresh = null } = {}) {
  const baseUrl = String(args.get('base-url') || process.env.MOVO_BASE_URL || 'http://localhost:3000').replace(/\/+$/, '')
  const adminPrefix = String(args.get('admin-prefix') || process.env.MOVO_ADMIN_PREFIX || '/admin-api/api')
  const { token, tokensPath, tokens } = tokenFromArgs(args)
  const api = new AdminApi({ baseUrl, adminPrefix, token })
  const refresher = makeTokenRefresher({
    baseUrl, tokensPath, tokens, saveToken: args.has('save-token'),
    log: (message) => { if (!args.has('quiet')) process.stderr.write('[auth] ' + message + '\n') },
  })
  if (refresher) {
    api.tokenRefresher = async () => {
      const next = await refresher()
      if (next) { api.token = next; if (onTokenRefresh) onTokenRefresh(next) }
    }
  }
  return { api, baseUrl, tokensPath, tokens }
}

export function writeJsonFile(filePath, value) {
  const resolved = path.resolve(filePath)
  fs.mkdirSync(path.dirname(resolved), { recursive: true })
  fs.writeFileSync(resolved, JSON.stringify(value, null, 2) + '\n', 'utf8')
  return resolved
}

export function readJsonFile(filePath) {
  return JSON.parse(fs.readFileSync(filePath, 'utf8').replace(/^\uFEFF/, ''))
}

export function nowIso() { return new Date().toISOString() }
