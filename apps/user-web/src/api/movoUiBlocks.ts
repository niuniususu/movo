/**
 * MOVO UI block API client (protocol v1).
 *
 * Routes (served under the shared askai API prefix, same as interactionPages):
 *   GET  /movo-ui/blocks/{id}                 → { block }
 *   POST /movo-ui/blocks/{id}/actions         → { block }
 *   GET  /movo-ui/blocks?conversationId=…     → { blocks }
 */
import type { BlockEnvelope, BlockSubmit } from '../blocks/types'

const API_BASE = '/askai-api/api'

export class MovoBlockHttpError extends Error {
  readonly status: number
  readonly code: string
  readonly detail?: any

  constructor(status: number, code: string, message?: string, detail?: any) {
    super(message || code || `HTTP ${status}`)
    this.name = 'MovoBlockHttpError'
    this.status = status
    this.code = code
    this.detail = detail
    Object.setPrototypeOf(this, MovoBlockHttpError.prototype)
  }
}

function authTokenOf(explicit?: string): string {
  if (explicit) return explicit
  return typeof window !== 'undefined' && typeof window.localStorage !== 'undefined'
    ? (window.localStorage.getItem('auth_token') || '')
    : ''
}

function authHeaders(explicit?: string): Record<string, string> {
  const token = authTokenOf(explicit)
  return token ? { Authorization: `Bearer ${token}` } : {}
}

function errorMessageFromBody(body: any, status: number, statusText: string): { code: string; message: string; detail: any } {
  const detail = body && typeof body === 'object' ? (body.detail ?? body.error ?? body) : body
  let code = ''
  let message = ''
  if (detail && typeof detail === 'object' && !Array.isArray(detail)) {
    code = typeof detail.code === 'string' ? detail.code : (typeof detail.error === 'string' ? detail.error : '')
    message = typeof detail.message === 'string' ? detail.message : (typeof detail.msg === 'string' ? detail.msg : '')
  } else if (typeof detail === 'string') {
    message = detail
  }
  if (!code) code = `http_${status}`
  if (!message) message = statusText || code
  return { code, message, detail }
}

async function readHttpError(response: Response): Promise<MovoBlockHttpError> {
  let body: any = null
  try {
    body = await response.json()
  } catch { body = null }
  const { code, message, detail } = errorMessageFromBody(body, response.status, response.statusText)
  return new MovoBlockHttpError(response.status, code, message, detail)
}

async function readJson(response: Response): Promise<any> {
  if (response.status === 204) return undefined
  const text = await response.text()
  if (!text) return undefined
  try {
    return JSON.parse(text)
  } catch {
    return undefined
  }
}

/** Human-readable message for any thrown value (network errors, HTTP errors, strings). */
export function blockErrorMessage(error: unknown): string {
  if (error instanceof MovoBlockHttpError) {
    return error.message || error.code || `请求失败（HTTP ${error.status}）`
  }
  if (error instanceof Error) return error.message || '请求失败，请稍后重试'
  if (typeof error === 'string' && error.trim()) return error
  return '请求失败，请稍后重试'
}

function blockFromBody(body: any): BlockEnvelope | null {
  if (!body || typeof body !== 'object') return null
  const value = body.block && typeof body.block === 'object' ? body.block : body
  if (!value || typeof value !== 'object' || typeof value.id !== 'string' || typeof value.type !== 'string') return null
  return value as BlockEnvelope
}

/** GET a full block envelope. Returns null for 404 / malformed responses (never throws for those). */
export async function fetchMovoBlock(id: string, authToken?: string): Promise<BlockEnvelope | null> {
  const blockId = typeof id === 'string' ? id.trim() : ''
  if (!blockId) return null
  const response = await fetch(`${API_BASE}/movo-ui/blocks/${encodeURIComponent(blockId)}`, {
    method: 'GET',
    headers: { Accept: 'application/json', ...authHeaders(authToken) },
  })
  if (response.status === 404) return null
  if (!response.ok) throw await readHttpError(response)
  return blockFromBody(await readJson(response))
}

export interface SubmitBlockActionPayload {
  actionKey: string
  values?: Record<string, any>
  prompt?: string
}

/** POST an interaction response to a block; returns the updated envelope. */
export async function submitMovoBlockAction(
  id: string,
  payload: SubmitBlockActionPayload,
  authToken?: string,
): Promise<BlockEnvelope> {
  const blockId = typeof id === 'string' ? id.trim() : ''
  if (!blockId) throw new Error('缺少 blockId')
  const actionKey = typeof payload?.actionKey === 'string' ? payload.actionKey.trim() : ''
  if (!actionKey) throw new Error('缺少 actionKey')
  const body: Record<string, any> = { actionKey }
  if (payload.values !== undefined) body.values = payload.values
  if (payload.prompt !== undefined) body.prompt = payload.prompt
  const response = await fetch(`${API_BASE}/movo-ui/blocks/${encodeURIComponent(blockId)}/actions`, {
    method: 'POST',
    headers: { Accept: 'application/json', 'Content-Type': 'application/json', ...authHeaders(authToken) },
    body: JSON.stringify(body),
  })
  if (!response.ok) throw await readHttpError(response)
  const block = blockFromBody(await readJson(response))
  if (!block) throw new Error('提交响应缺少有效的块数据')
  return block
}

/**
 * GET blocks of a conversation (empty when conversationId is missing).
 * `messageId` narrows the list to blocks produced by one assistant message —
 * used by the live chat to discover a running block (e.g. image generation)
 * before the tool finishes and its directive is persisted.
 */
export async function listMovoBlocks(conversationId: string, authToken?: string, messageId?: string): Promise<BlockEnvelope[]> {
  const conversation = typeof conversationId === 'string' ? conversationId.trim() : ''
  if (!conversation) return []
  let search = `conversationId=${encodeURIComponent(conversation)}`
  if (typeof messageId === 'string' && messageId.trim()) search += `&messageId=${encodeURIComponent(messageId.trim())}`
  const response = await fetch(`${API_BASE}/movo-ui/blocks?${search}`, {
    method: 'GET',
    headers: { Accept: 'application/json', ...authHeaders(authToken) },
  })
  if (!response.ok) throw await readHttpError(response)
  const body = await readJson(response)
  const rows = body && Array.isArray(body.blocks) ? body.blocks : []
  return rows
    .filter((row: any) => row && typeof row === 'object' && typeof row.id === 'string' && typeof row.type === 'string')
    .map((row: any) => row as BlockEnvelope)
}
