#!/usr/bin/env node
// 模板离线自检：文件齐全、脚本语法、表单 helper 契约、业务响应无 __movo_ui、E2E 骨架可跑。
// 运行：node scripts/business-template/selftest.mjs
import fs from 'node:fs'
import path from 'node:path'
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const NODE = process.execPath
let failed = 0
const check = (name, ok, detail) => {
  if (!ok) failed += 1
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${ok || detail === undefined ? '' : '  → ' + String(detail).slice(0, 300)}`)
}
const read = (rel) => fs.readFileSync(path.join(HERE, rel), 'utf8')

const files = [
  'README.md', 'CHECKLIST.md', 'selftest.mjs',
  'reference/README.md', 'reference/mock-business.mjs', 'reference/form.html',
  'reference/instructions.md', 'reference/setup.mjs', 'reference/e2e-skeleton.mjs',
]
for (const rel of files) check(`file exists & non-empty: ${rel}`, fs.existsSync(path.join(HERE, rel)) && fs.statSync(path.join(HERE, rel)).size > 0)

for (const rel of ['reference/mock-business.mjs', 'reference/setup.mjs', 'reference/e2e-skeleton.mjs', 'selftest.mjs']) {
  const r = spawnSync(NODE, ['--check', path.join(HERE, rel)], { encoding: 'utf8' })
  check(`node --check ${rel}`, r.status === 0, (r.stderr || '').trim().split('\n')[0])
}

const form = read('reference/form.html')
// 说明性注释里可能提到 __movo_ui / fetch / allow-same-origin；契约检查只看去掉注释后的代码。
const stripCode = (text) => text.replace(/<!--[\s\S]*?-->/g, '').replace(/^\s*\/\/.*$/gm, '')
const formCode = stripCode(form)
check('form: file input uses data-bind + type=file + multiple', /<input[^>]*data-bind="attachments"[^>]*type="file"[^>]*multiple/.test(formCode))
check('form: uses MovoForm helper API', ['window.MovoForm', 'getFiles', 'state', 'onChange'].every((s) => formCode.includes(s)))
check('form: posts movo:form-submit with values+labels, no attachments self-assembly', formCode.includes("type: 'movo:form-submit'") && formCode.includes('values: values') && formCode.includes('labels: LABELS') && !/values\.attachments\s*=/.test(formCode))
check('form: no same-origin storage/fetch, no __movo_ui', !/localStorage|sessionStorage|fetch\s*\(/.test(formCode) && !formCode.includes('__movo_ui') && !/allow-same-origin/.test(formCode))

const mock = stripCode(read('reference/mock-business.mjs'))
check('mock: never emits __movo_ui', !mock.includes('__movo_ui'))
check('mock: real HTTP server, no framework / no MOVO imports', mock.includes("from 'node:http'") && !/from ['"]@|movo_ui|services\/|dsh_runtime/.test(mock))

const setup = read('reference/setup.mjs')
check('setup: builds external HTTP tools via admin API', setup.includes('/admin-api/api/tools') && setup.includes("type: 'http'") && setup.includes('/api/business-agents'))
check('setup: computes compiled tool names (toolAllowlist + uiBindings.tool)', setup.includes('compiledToolName') && setup.includes('toolAllowlist: [names.open_form, names.create, names.draft]') && setup.includes('uiBindings'))
check('setup: maps open_form + artifact directives, no explicit __movo_ui', setup.includes("type: 'open_form'") && setup.includes("type: 'artifact'") && setup.includes("html: '$.draftHtml'") && !setup.includes("__movo_ui:"))
check('setup: no DSH plugin (pluginIds empty) & no degradation', setup.includes('pluginIds: []') && setup.includes('不降级'))
check('setup: file schema field documented (type file, options)', setup.includes("type: 'file'") && setup.includes('maxFiles') && setup.includes('maxSizeMb'))

const ins = read('reference/instructions.md')
check('instructions: placeholders for compiled tool names', ['{{OPEN_FORM_TOOL}}', '{{CREATE_TOOL}}', '{{DRAFT_TOOL}}'].every((s) => ins.includes(s)))
check('instructions: gate hints (form submitted before create)', ins.includes('[交互页提交]') && ins.includes('不要调用「建单」'))

for (const rel of ['README.md', 'CHECKLIST.md']) {
  const doc = read(rel)
  for (const needle of ['external HTTP', 'uiBindings', 'file', 'MovoForm', 'setup.mjs', 'node --check', 'E2E', '不依赖 DSH 插件']) {
    check(`${rel} mentions ${needle}`, doc.includes(needle))
  }
}

// T-0099: 流程/组件/工具编排 + 自定义组件契约 + AI 生成组件提示 + 示例组件
const docs = read('README.md')
for (const needle of ['流程 / 组件 / 工具怎么编排', '内置组件', '附件解析卡', '自定义组件契约', 'MovoComponent.emit', 'movo:component-init', '让 AI 生成组件', 'custom.posterResult', 'componentId', '步骤徽标', 'run: {', '8000']) {
  check(`README orchestration/component docs mention: ${needle}`, docs.includes(needle))
}
for (const rel of ['examples/result-card.component.html', 'examples/ai-generate-component-prompt.md']) {
  check(`example exists & non-empty: ${rel}`, fs.existsSync(path.join(HERE, rel)) && fs.statSync(path.join(HERE, rel)).size > 800)
}
const exampleHtml = stripCode(read('examples/result-card.component.html'))
check('example component follows contract (emit / ready / init / self-contained / safe DOM)', exampleHtml.includes('MovoComponent') && exampleHtml.includes('.emit(') && exampleHtml.includes("'movo:component-ready'") && exampleHtml.includes("'movo:component-init'")
  && !/<script[^>]+src=/i.test(exampleHtml) && !/<link\b/i.test(exampleHtml) && !/https?:\/\//i.test(exampleHtml) && !/localStorage|sessionStorage|fetch\s*\(/.test(exampleHtml) && !exampleHtml.includes('__movo_ui') && !/\.origin\b/.test(exampleHtml))
check('example component renders data with textContent (no innerHTML with data)', /createElement\('dt'\)/.test(exampleHtml) && /textContent\s*=/.test(exampleHtml) && !/\.innerHTML\s*=/.test(exampleHtml))
const promptDoc = read('examples/ai-generate-component-prompt.md')
check('AI-generate-component prompt template covers contract + review checklist', promptDoc.includes('MovoComponent.emit') && promptDoc.includes('movo:component-init') && promptDoc.includes('自包含') && promptDoc.includes('8000') && promptDoc.includes('审核清单') && promptDoc.includes('componentId'))
check('CHECKLIST mentions component orchestration', ['kind', 'componentId', 'movo:component-init', 'MovoComponent.emit', 'custom.*'].every((needle) => read('CHECKLIST.md').includes(needle)))

const e2e = spawnSync(NODE, [path.join(HERE, 'reference', 'e2e-skeleton.mjs')], { encoding: 'utf8' })
check('reference e2e-skeleton.mjs runs green (API smoke)', e2e.status === 0, (e2e.stdout || e2e.stderr || '').split('\n').filter((l) => l.startsWith('FAIL')).join(' | '))
console.log(`\n${failed === 0 ? 'TEMPLATE SELFTEST OK' : 'TEMPLATE SELFTEST FAILED (' + failed + ')'}`)
process.exit(failed === 0 ? 0 : 1)
