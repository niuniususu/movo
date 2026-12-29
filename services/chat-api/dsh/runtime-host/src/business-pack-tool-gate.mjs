// Host-side stage gate for DSH plugin tools that bypass the external tool gateway.
// The chat-api stage-check endpoint decides; this bridge only forwards and enforces.
import { deferredToolOwners } from './deferred-plugin-registry.mjs'

export function pluginToolNames(modelProfile) {
  const profile = modelProfile?.toolProfile
  const direct = (modelProfile?.plugins ?? []).flatMap(plugin => plugin.tool_names ?? [])
  const deferred = deferredToolOwners(
    modelProfile?.deferredPlugins,
    profile?.tools?.map(tool => tool.name),
  ).map(owner => owner.tool.name)
  return new Set([...direct, ...deferred].filter(name => typeof name === 'string' && name))
}

export function installBusinessPackToolGate(ctx, { modelProfile, getModelProfile, request = fetch } = {}) {
  const resolveProfile = typeof getModelProfile === 'function' ? getModelProfile : () => modelProfile
  const profile = resolveProfile()
  const names = pluginToolNames(profile)
  const initialGatewayUrl = String(profile?.toolProfile?.gatewayUrl ?? '').replace(/\/+$/, '')
  const initialAccessToken = String(profile?.toolProfile?.accessToken ?? '')
  if (names.size === 0 || !initialGatewayUrl || !initialAccessToken || typeof ctx?.on !== 'function') return () => {}
  return ctx.on('tools/execute', async (exec, next) => {
    if (!names.has(exec.name)) return next()
    // Credentials are refreshed on the runtime's live modelProfile; never pin the
    // token captured at install time or a rotated lease would make the gate fail closed.
    const current = resolveProfile()
    const gatewayUrl = String(current?.toolProfile?.gatewayUrl ?? '').replace(/\/+$/, '')
    const accessToken = String(current?.toolProfile?.accessToken ?? '')
    if (!gatewayUrl || !accessToken) {
      throw new Error('MOVO business pack stage check unavailable; plugin tool was not executed')
    }
    // A malformed/partial tool call may arrive with non-object arguments; keep
    // the stage check reachable so the plugin can reject it with its own
    // validation error instead of the check failing with HTTP 422.
    const toolArguments =
      exec.arguments && typeof exec.arguments === 'object' && !Array.isArray(exec.arguments)
        ? exec.arguments
        : {}
    let response
    try {
      const timeout = AbortSignal.timeout(15_000)
      response = await request(`${gatewayUrl}/stage-check`, {
        method: 'POST',
        headers: { authorization: `Bearer ${accessToken}`, 'content-type': 'application/json' },
        body: JSON.stringify({
          sessionId: String(exec.agent?.id ?? ''),
          toolName: exec.name,
          actionId: String(exec.callId ?? ''),
          arguments: toolArguments,
        }),
        signal: exec.signal ? AbortSignal.any([exec.signal, timeout]) : timeout,
      })
    } catch (error) {
      console.warn('MOVO business pack stage check unavailable:', exec.name, error)
      throw new Error('MOVO business pack stage check unavailable; plugin tool was not executed')
    }
    let payload = {}
    try { payload = await response.json() } catch {}
    if (!response.ok) {
      const detail = payload?.detail
      const message = typeof detail === 'string' ? detail : detail?.message
      console.warn('MOVO business pack stage check failed:', exec.name, response.status, message ?? '')
      throw new Error(message || 'MOVO business pack stage check unavailable; plugin tool was not executed')
    }
    if (payload?.blocked === true) {
      const result = payload.result ?? {}
      const allowed = Array.isArray(result.allowedTools) ? result.allowedTools.join(', ') : ''
      const stage = result.currentStage?.title || result.currentStage?.id || ''
      const message = [result.code || 'business_pack_stage_blocked', result.message || 'plugin tool blocked by business pack stage gate', stage ? `stage=${stage}` : '', allowed ? `allowed=${allowed}` : '']
        .filter(Boolean).join(' | ')
      throw new Error(message)
    }
    return next()
  })
}
