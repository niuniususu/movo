#!/usr/bin/env node
// 模板参考 · E2E 骨架（API 级冒烟可直接跑；浏览器级步骤留给验收脚本按注释扩展）
//
// 用法：node reference/e2e-skeleton.mjs
//   - 自己拉起 reference/mock-business.mjs 的同一份实现（随机端口），不依赖运行中的服务或模型；
//   - 断言业务接口只返回业务 JSON（无 __movo_ui），且按 uiBindings 的最小子集求值能得到 open_form / artifact 指令。
// 浏览器级 E2E（真实平台）建议按下面顺序在 overlay-verify/ 里实现（本骨架不驱动浏览器）：
//   1. 以业务 Agent 开会话，发一句触发投诉/申请的话 → 断言对话内出现内联 form 卡片（iframe sandbox="allow-scripts allow-forms"）；
//   2. 选择真实文件上传 → 断言 input.dataset.movoUploadState==='done'、状态文本出现文件名；
//   3. 不填必填项时提交按钮禁用；填全后点击提交 → 对话出现 [交互页提交] 消息；
//   4. 模型调用建单工具 → 业务响应无 __movo_ui → payload.ui.type==='job'（或模板里的 artifact）出现；
//   5. 进度卡 SSE 从 0 推进到 100%，最后状态 done；
//   6. 模型调用取草稿工具 → 产出物卡片出现、右侧栏可打开；编辑保存 v2、批注提交给 AI → v3 resolved；
//   7. 刷新后对话历史/产出物仍在；console/page error 为 0。
import { createBusinessMock, FORM_ID } from './mock-business.mjs'

let failed = 0
function check(name, ok, detail) {
  if (!ok) failed += 1
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${ok || detail === undefined ? '' : '  → ' + JSON.stringify(detail).slice(0, 300)}`)
}

const svc = createBusinessMock({ port: 0, host: '127.0.0.1' })
const { port } = await svc.start()
const base = `http://127.0.0.1:${port}`
const json = async (method, p, body) => {
  const res = await fetch(base + p, { method, headers: { Accept: 'application/json', ...(body === undefined ? {} : { 'Content-Type': 'application/json' }) }, body: body === undefined ? undefined : JSON.stringify(body) })
  return { status: res.status, body: await res.json() }
}
const noUi = (v) => !JSON.stringify(v).includes('__movo_ui')

try {
  const health = await json('GET', '/health')
  check('health ok', health.status === 200 && health.body.ok === true && health.body.service === 'business-template-mock', health.body)

  const intent = await json('POST', '/api/form-intent', { topic: '模板冒烟' })
  check('form intent: business JSON, no __movo_ui', intent.body.ok === true && intent.body.formId === FORM_ID && noUi(intent.body), intent.body)

  const bad = await json('POST', '/api/requests', { contactName: '', need: '', attachments: [] })
  check('create validation: ok:false with fields', bad.body.ok === false && bad.body.code === 'invalid_request' && Array.isArray(bad.body.fields), bad.body)

  const created = await json('POST', '/api/requests', {
    contactName: '模板验收', need: '这是一条模板冒烟服务申请', attachments: [{ fileId: 'smoke-1', name: '凭证.pdf', size: 12, mime: 'application/pdf', url: 'http://127.0.0.1:1/not-fetched' }],
  })
  check('create: {ok, requestId, status}', created.body.ok === true && /^REQ-/.test(created.body.requestId || '') && created.body.status === 'accepted' && noUi(created.body), created.body)

  const draft = await json('GET', `/api/requests/${encodeURIComponent(created.body.requestId)}/reply`)
  check('reply draft: title/summary/draftHtml, static HTML, no __movo_ui', draft.body.ok === true && draft.body.title && draft.body.summary && /^<!doctype html>/.test(draft.body.draftHtml) && !/<script/i.test(draft.body.draftHtml) && noUi(draft.body), { title: draft.body.title })

  // uiBindings 最小求值（与运行时相同的 JSONPath-lite；这里只验模板里声明的那两条）
  const pick = (path, root) => path.replace(/^\$\./, '').split('.').reduce((acc, k) => (acc == null ? undefined : acc[k]), root)
  const artifact = { type: 'artifact', title: pick('$.title', draft.body), data: { html: pick('$.draftHtml', draft.body), summary: pick('$.summary', draft.body) } }
  const openForm = { type: 'open_form', title: pick('$.title', intent.body), pageId: pick('$.formId', intent.body), data: {} }
  check('uiBindings evaluate to open_form', openForm.type === 'open_form' && openForm.pageId === FORM_ID)
  check('uiBindings evaluate to artifact', artifact.type === 'artifact' && artifact.data.html === draft.body.draftHtml && artifact.artifactId === undefined)

  const notFound = await json('GET', '/api/requests/REQ-NOPE/reply')
  check('unknown request → ok:false not_found', notFound.body.ok === false && notFound.body.code === 'not_found')
} catch (err) {
  failed += 1
  console.error('E2E SKELETON ERROR', err)
} finally {
  await svc.stop()
}
console.log(failed === 0 ? '\nE2E SKELETON OK (API smoke; browser steps in header comments)' : `\nE2E SKELETON FAILED (${failed})`)
process.exit(failed === 0 ? 0 : 1)
