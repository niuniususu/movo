#!/usr/bin/env node
/**
 * 主题层静态校验（无依赖）：
 *   node src/theme/check-themes.mjs
 *
 * 校验项：
 *  1. tokens.css 的 :root 至少定义 20 个 --mv-* 变量；
 *  2. 至少两套主题（default 即 :root，acme 由 [data-mv-theme='acme'] 覆盖）；
 *  3. acme 覆盖了足够多的变量，且关键 token（底色 / 主色 / 侧栏 / 圆角）与 default 不同；
 *  4. registry.ts 中每个主题的 tokens 与 tokens.css 对应变量块逐项一致；
 *  5. apply.css 确实消费了变量，且不依赖 !important。
 *  6. chat-api 的公开主题清单（endpoints/themes.py）与 registry.ts 的
 *     id / name / description 完全一致（业务 Agent 绑定主题依赖这份清单）。
 */
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, join } from 'node:path'

const here = dirname(fileURLToPath(import.meta.url))
const tokensCss = readFileSync(join(here, '../styles/theme/tokens.css'), 'utf8')
const applyCss = readFileSync(join(here, '../styles/theme/apply.css'), 'utf8')
const registryTs = readFileSync(join(here, 'registry.ts'), 'utf8')
const themesPy = readFileSync(join(here, '../../../../services/chat-api/app/api/endpoints/themes.py'), 'utf8')

const failures = []
const check = (ok, message) => {
  if (!ok) failures.push(message)
}

/** 找到 selector 之后第一个 { ... } 块（支持嵌套）。 */
function blockAfter(source, marker) {
  const start = source.indexOf(marker)
  if (start < 0) return null
  const open = source.indexOf('{', start)
  if (open < 0) return null
  let depth = 0
  for (let i = open; i < source.length; i += 1) {
    if (source[i] === '{') depth += 1
    else if (source[i] === '}') {
      depth -= 1
      if (depth === 0) return source.slice(open + 1, i)
    }
  }
  return null
}

/** 解析 `--mv-xxx: value;` 映射（值保留原始文本，压缩空白）。 */
function parseTokens(block) {
  const map = new Map()
  if (!block) return map
  const re = /(--mv-[a-z0-9-]+)\s*:\s*([^;]+);/gi
  let m
  while ((m = re.exec(block))) map.set(m[1], m[2].trim().replace(/\s+/g, ' '))
  return map
}

function parseRegistryTokens(themeId) {
  const marker = new RegExp(`(^|\\n)\\s*['"]?${themeId}['"]?\\s*:\\s*\\{`).exec(registryTs)
  if (!marker) return null
  const fromTheme = registryTs.slice(marker.index)
  const tokensAt = fromTheme.indexOf('tokens:')
  if (tokensAt < 0) return null
  const block = blockAfter(fromTheme.slice(tokensAt), 'tokens:')
  const map = new Map()
  if (!block) return map
  const re = /['"](--mv-[a-z0-9-]+)['"]\s*:\s*['"]([^'"]*)['"]/g
  let m
  while ((m = re.exec(block))) map.set(m[1], m[2].trim())
  return map
}

const rootTokens = parseTokens(blockAfter(tokensCss, ':root {'))
const acmeBlock = blockAfter(tokensCss, "[data-mv-theme='acme'] {")
const acmeTokens = parseTokens(acmeBlock)

console.log(`tokens.css :root            → ${rootTokens.size} 个 --mv-* 变量`)
console.log(`tokens.css [acme] overrides → ${acmeTokens.size} 个 --mv-* 变量`)

check(rootTokens.size >= 20, `:root 只有 ${rootTokens.size} 个变量，要求 ≥ 20`)
check(acmeBlock !== null, "tokens.css 缺少 [data-mv-theme='acme'] 主题包")
check(acmeTokens.size >= 20, `acme 只覆盖了 ${acmeTokens.size} 个变量，要求 ≥ 20`)

const required = ['--mv-bg', '--mv-surface', '--mv-surface-2', '--mv-text', '--mv-text-muted', '--mv-border', '--mv-brand', '--mv-brand-fg', '--mv-radius', '--mv-shadow']
for (const name of required) {
  check(rootTokens.has(name), `:root 缺少必需变量 ${name}`)
  check(acmeTokens.has(name), `acme 缺少必需变量 ${name}`)
}

const mustDiffer = ['--mv-bg', '--mv-surface', '--mv-brand', '--mv-brand-fg', '--mv-sidebar-bg', '--mv-radius-lg', '--mv-user-bubble-bg']
let differing = 0
for (const name of mustDiffer) {
  const same = rootTokens.get(name) === acmeTokens.get(name)
  if (!same) differing += 1
  check(!same, `${name} 在 default 与 acme 中相同（${rootTokens.get(name)}），主题区分度不足`)
}
console.log(`关键 token 差异      → ${differing}/${mustDiffer.length}`)

const registryIds = [...registryTs.matchAll(/^\s{2}([a-z][a-z0-9-]*):\s*\{\s*$/gm)].map((m) => m[1])
check(registryIds.includes('default'), 'registry.ts 缺少 default 主题')
check(registryIds.includes('acme'), 'registry.ts 缺少 acme 主题')
check(/DEFAULT_THEME_ID\s*=\s*'default'/.test(registryTs), 'DEFAULT_THEME_ID 不是 default')
check(/dataset\.mvTheme\s*=/.test(registryTs), 'applyTheme 未设置 document.documentElement.dataset.mvTheme')

for (const id of registryIds) {
  const cssTokens = id === 'default' ? rootTokens : parseTokens(blockAfter(tokensCss, `[data-mv-theme='${id}'] {`))
  const regTokens = parseRegistryTokens(id)
  if (!regTokens) {
    failures.push(`registry.ts 无法解析 ${id} 的 tokens`)
    continue
  }
  let mismatch = 0
  for (const [name, value] of regTokens) {
    if (cssTokens.get(name) !== value) {
      mismatch += 1
      if (mismatch <= 3) failures.push(`${id}.${name}: registry='${value}' vs tokens.css='${cssTokens.get(name)}'`)
    }
  }
  for (const name of cssTokens.keys()) {
    if (!regTokens.has(name)) failures.push(`${id}.${name}: tokens.css 有定义但 registry 未登记`)
  }
  console.log(`registry ${id.padEnd(8)} → ${regTokens.size} 个 token，${mismatch === 0 ? '与 tokens.css 一致' : `${mismatch} 处不一致`}`)
}

// 6. 后端主题清单与 registry 一致（id / name / description）。
const manifest = [...themesPy.matchAll(/\{\s*"id":\s*"([^"]+)",\s*"name":\s*"([^"]+)",\s*"description":\s*"([^"]+)",?\s*\}/g)]
  .map((m) => ({ id: m[1], name: m[2], description: m[3] }))
const manifestIds = manifest.map((entry) => entry.id)
check(manifest.length > 0, 'chat-api themes.py 未解析到主题清单条目')
check(
  manifestIds.length === registryIds.length && registryIds.every((id, i) => manifestIds[i] === id),
  `chat-api themes.py 的主题 id [${manifestIds.join(', ')}] 与 registry [${registryIds.join(', ')}] 不一致`,
)
for (const entry of manifest) {
  const marker = new RegExp(`(^|\\n)\\s*['"]?${entry.id}['"]?\\s*:\\s*\\{`).exec(registryTs)
  if (!marker) continue
  const head = registryTs.slice(marker.index, marker.index + 800)
  const name = /name:\s*'([^']*)'/.exec(head)?.[1]
  const description = /description:\s*'([^']*)'/.exec(head)?.[1]
  check(name === entry.name, `${entry.id}.name: themes.py='${entry.name}' vs registry='${name}'`)
  check(description === entry.description, `${entry.id}.description: themes.py 与 registry 不一致`)
}
console.log(`chat-api themes.py       → ${manifest.length} 个主题条目（${manifestIds.join(', ')}）`)

const applyCode = applyCss.replace(/\/\*[\s\S]*?\*\//g, '')
const applyVarRefs = new Set([...applyCode.matchAll(/var\((--mv-[a-z0-9-]+)\)/g)].map((m) => m[1]))
const importantCount = (applyCode.match(/!important/g) || []).length
console.log(`apply.css            → 引用 ${applyVarRefs.size} 个变量，!important × ${importantCount}`)
check(applyVarRefs.size >= 15, `apply.css 只引用了 ${applyVarRefs.size} 个变量`)
check(importantCount === 0, `apply.css 含 ${importantCount} 个 !important（约定为 0）`)
check(/html\[data-mv-theme\]:not\(\.theme-dark\)/.test(applyCss), 'apply.css 规则未加 :not(.theme-dark) 暗色门禁')
for (const name of applyVarRefs) {
  check(rootTokens.has(name), `apply.css 引用了未定义的变量 ${name}`)
}

if (failures.length) {
  console.error('\n主题校验失败：')
  for (const failure of failures) console.error(`  ✗ ${failure}`)
  process.exit(1)
}
console.log('\n✓ 主题校验通过：≥20 变量、两套主题值不同、registry 与 CSS 一致、apply.css 无 !important。')
