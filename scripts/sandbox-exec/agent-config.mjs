// T-0105c（GitHub #20）— `sandbox_exec` external HTTP 工具 + `data-analyst` Agent 的纯配置。
//
// 为什么用「外部 HTTP 工具」而不是 DSH 插件：
//   * org 级插件工具在 chat-api 的 session-composer 里不受 toolAllowlist 过滤
//     （pluginIds 为空 = 所有 enabled 插件都可见），无法表达「只对显式授权的 Agent 可见」；
//   * 外部 HTTP 工具由 chat-api 编译为 ToolProfileDefinition，可以带 `config.restricted=true`，
//     编译期只有 toolAllowlist 显式包含其编译名的 Agent 才能看到（见 compiler.py）。
// 所以这里不安装任何插件，只注册 1 个 external HTTP 工具。
//
// 编译名公式（与 chat-api profile/tools.py::_name 完全一致）：
//   askai_http_<sanitised name>_<sha256("http:{toolId}:{label}").hex[:10]>
import crypto from 'node:crypto'

export const AGENT_KEY = 'data-analyst'
export const AGENT_NAME = '数据分析员'
export const AGENT_DESC = '用沙箱里的 Python/Node 做数据计算、批处理与文档数据处理；不直接执行 shell'
export const TOOL_NAME = 'sandbox_exec'

// runtime-host 容器访问宿主机端口用的地址；本地自检脚本直连 127.0.0.1。
export const DEFAULT_BRIDGE_PUBLIC_URL = 'http://host.docker.internal:17897'
export const DEFAULT_BRIDGE_LOCAL_URL = 'http://127.0.0.1:17897'

// 不改桥的代码：桥自身最长 30s（quotas.json max_timeout_s），工具侧给 45s 的 HTTP 超时余量。
export const TOOL_TIMEOUT_SECONDS = 45

/** chat-api dsh_runtime/profile/tools.py::_name("http", tool_id, label) 的 JS 复刻。 */
export function compiledToolName(toolId, label) {
  const safe = String(label || '').replace(/[^a-zA-Z0-9_]+/g, '_').replace(/^_+|_+$/g, '').toLowerCase() || 'tool'
  const digest = crypto.createHash('sha256').update(`http:${toolId}:${label}`).digest('hex').slice(0, 10)
  return `askai_http_${safe.slice(0, 80)}_${digest}`
}

/** 是否是我们这个沙箱工具过去/现在可能编译出的名字（用于更新 Agent 时清理旧 id 留下的残entry）。 */
export function isSandboxToolName(name) {
  return /^askai_http_sandbox_exec_[0-9a-f]{10}$/.test(String(name || ''))
}

/**
 * 外部 HTTP 工具定义（送 admin-api POST/PUT /api/tools 的 body）。
 * `config.restricted: true` 是 T-0105c 新增的可见性开关，chat-api 编译期读取。
 */
export function toolDefinition(publicBase = DEFAULT_BRIDGE_PUBLIC_URL) {
  const base = String(publicBase || DEFAULT_BRIDGE_PUBLIC_URL).replace(/\/+$/, '')
  return {
    name: TOOL_NAME,
    type: 'http',
    status: 'disabled', // 真正启用由 setup.mjs 在 gate/隔离自检通过后 PATCH；POST 时平台强制 disabled
    tags: ['sandbox', 'code', 'data'],
    description:
      '在隔离沙箱里运行一段自包含的 Python 或 Node 代码，用来做数据计算、批处理、格式转换与统计汇总。'
      + '这是你唯一的代码执行工具（不提供 shell）。每次调用都是新的临时容器：无网络、无宿主文件、无持久化，'
      + '/work 是当次临时目录，调用结束即销毁。用 print()/console.log() 把要看的数字或结果写到 stdout。'
      + '返回一个 JSON 文本：{ok, exit_code, stdout, stderr, duration_ms, truncated, language, timeout_seconds, ...}。'
      + 'ok=true 仅表示沙箱执行完了（exit_code 可能非 0）；ok=false 时 error 是 timeout / quota_exceeded / '
      + 'invalid_request / concurrency_limit 之一，按 message 处理。stdout/stderr 各自最多约 64KB，超出会置 truncated=true。',
    usageHint:
      'code 必填，是要执行的完整源代码字符串；language 必填，只能是 python 或 node；stdin 可选，作为程序的标准输入；'
      + 'timeout_seconds 可选（默认 10，最大 30，最小 0.1）。把数据用 JSON 字面量嵌进代码或放进 stdin，不要依赖上一次调用的文件。'
      + '不要放 API key、密码等敏感信息；沙箱不能联网，需要外部资料先用别的工具取回再传入。',
    config: {
      url: `${base}/exec`,
      method: 'POST',
      timeoutSeconds: TOOL_TIMEOUT_SECONDS,
      authType: 'none',
      headers: { Accept: 'application/json' },
      restricted: true,
      riskLevel: 'dangerous',
      inputSchema: [
        {
          name: 'code',
          type: 'String',
          location: 'Body',
          required: true,
          description: '要执行的完整源代码（自包含）。Python 用 print()、Node 用 console.log() 输出结果。',
        },
        {
          name: 'language',
          type: 'String',
          location: 'Body',
          required: true,
          description: '代码语言：python 或 node（小写）。',
        },
        {
          name: 'stdin',
          type: 'String',
          location: 'Body',
          required: false,
          description: '可选：程序的标准输入文本（UTF-8）。',
        },
        {
          name: 'timeout_seconds',
          type: 'Number',
          location: 'Body',
          required: false,
          description: '可选：本次执行的超时秒数（默认 10，最大 30）。超时返回 ok:false,error:"timeout"。',
        },
      ],
    },
  }
}

/** instructions.md 的 {{SANDBOX_EXEC_TOOL}} → 真实编译名。 */
export function renderInstructions(template, compiledName) {
  return String(template || '').split('{{SANDBOX_EXEC_TOOL}}').join(String(compiledName || '')).trim()
}

/** 新建 Agent 的完整 payload（POST /admin-api/api/business-agents）。 */
export function buildAgentConfig({ compiledName, instructionsTemplate }) {
  return {
    key: AGENT_KEY,
    name: AGENT_NAME,
    description: AGENT_DESC,
    icon: '',
    themeId: '',
    instructions: renderInstructions(instructionsTemplate, compiledName),
    skillIds: [],
    defaultSkillId: '',
    knowledgeBaseIds: [],
    knowledgeQaEnabled: false,
    modelInstanceId: '',
    pluginIds: [],
    toolApproval: [],
    toolAllowlist: [compiledName],
    subAgents: [],
    cards: [],
    entry: {},
    reasoningLevel: '',
    pages: [],
    flows: [],
    uiBindings: [],
  }
}

/** 已有 Agent 的最小 PATCH：只改我们拥有的字段，保留它的 pluginIds 与其它 allowlist 条目。 */
export function buildAgentPatch({ existingAllowlist, compiledName, instructionsTemplate }) {
  const kept = (Array.isArray(existingAllowlist) ? existingAllowlist : [])
    .filter((name) => typeof name === 'string' && name.trim() && !isSandboxToolName(name))
  return {
    name: AGENT_NAME,
    description: AGENT_DESC,
    instructions: renderInstructions(instructionsTemplate, compiledName),
    toolAllowlist: Array.from(new Set([...kept, compiledName])),
  }
}
