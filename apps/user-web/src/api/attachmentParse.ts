/**
 * Attachment parse-status API client (T-0099 §1.1/§1.2, t10).
 *
 * Uploading a document (`POST /api/chat/upload-document`) returns at once with
 * `parse_status: "pending"` and `parse_key` (= object_path) while chat-api
 * parses it in the background. The frontend polls
 * `GET /api/chat/uploads/parse?object_path=…` (gateway prefix `/askai-api`,
 * bearer auth, owner-scoped) for the parse state and, once `done`, the parsed
 * text preview.
 *
 * Server response (bare object, no envelope):
 *   { object_path, status: "pending"|"parsing"|"done"|"failed"|"unsupported",
 *     chars, pages, truncated, error, markdown (only when done), engine? }
 * Unknown object_path / someone else's upload → 404.
 */

export const ATTACHMENT_PARSE_API_BASE = '/askai-api/api'
export const ATTACHMENT_PARSE_PATH = `${ATTACHMENT_PARSE_API_BASE}/chat/uploads/parse`

export type AttachmentParseStatus = 'pending' | 'parsing' | 'done' | 'failed' | 'unsupported'

export const ATTACHMENT_PARSE_STATUSES: readonly AttachmentParseStatus[] = ['pending', 'parsing', 'done', 'failed', 'unsupported']

/** Normalised parse state of one uploaded attachment. */
export interface AttachmentParseView {
  objectPath: string
  status: AttachmentParseStatus
  chars: number
  pages: number
  truncated: boolean
  error: string
  /** Present only when `status === 'done'` (full parsed text, markdown source). */
  markdown?: string
  engine?: string
}

/** Typed error carrying the HTTP status (0 = network/transport failure). */
export class AttachmentParseHttpError extends Error {
  readonly status: number
  readonly code: string

  constructor(status: number, code: string) {
    super(code)
    this.name = 'AttachmentParseHttpError'
    this.status = status
    this.code = code
    Object.setPrototypeOf(this, AttachmentParseHttpError.prototype)
  }
}

function asStatus(value: unknown): AttachmentParseStatus | '' {
  return typeof value === 'string' && (ATTACHMENT_PARSE_STATUSES as readonly string[]).includes(value)
    ? value as AttachmentParseStatus
    : ''
}

function asCount(value: unknown): number {
  const n = Number(value)
  return Number.isFinite(n) && n > 0 ? Math.floor(n) : 0
}

/**
 * Defensive normalisation of the parse response. Returns null when the body is
 * not a recognisable parse view (caller treats it as a silent failure).
 */
export function normalizeParseView(raw: any, fallbackObjectPath = ''): AttachmentParseView | null {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null
  const status = asStatus(raw.status)
  if (!status) return null
  const view: AttachmentParseView = {
    objectPath: typeof raw.object_path === 'string' && raw.object_path ? raw.object_path : String(fallbackObjectPath || ''),
    status,
    chars: asCount(raw.chars),
    pages: asCount(raw.pages),
    truncated: raw.truncated === true,
    error: typeof raw.error === 'string' ? raw.error : '',
  }
  if (typeof raw.engine === 'string' && raw.engine) view.engine = raw.engine
  // The server only sends `markdown` for `done`; never keep a preview for any other state.
  if (status === 'done' && typeof raw.markdown === 'string') view.markdown = raw.markdown
  return view
}

/** Whether polling may stop for this status (terminal states). */
export function isTerminalParseStatus(status: unknown): boolean {
  return status === 'done' || status === 'failed' || status === 'unsupported'
}

function authTokenOf(explicit?: string | null): string {
  if (explicit) return explicit
  try {
    return typeof window !== 'undefined' && window.localStorage ? (window.localStorage.getItem('auth_token') || '') : ''
  } catch {
    return ''
  }
}

/** Full request URL for one upload (`object_path` query is percent-encoded). */
export function attachmentParseUrl(objectPath: string): string {
  return `${ATTACHMENT_PARSE_PATH}?object_path=${encodeURIComponent(String(objectPath || ''))}`
}

/**
 * Fetch the parse state (and preview when done) of one chat upload.
 * Throws `AttachmentParseHttpError` on transport/HTTP/shape failures and the
 * original `AbortError` when `signal` aborts. Callers degrade silently.
 */
export async function fetchAttachmentParse(
  objectPath: string,
  options: { authToken?: string | null; signal?: AbortSignal } = {},
): Promise<AttachmentParseView> {
  const key = String(objectPath || '').trim()
  if (!key) throw new AttachmentParseHttpError(0, 'object_path_missing')
  const token = authTokenOf(options.authToken)
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (token) headers.Authorization = `Bearer ${token}`
  let response: Response
  try {
    response = await fetch(attachmentParseUrl(key), { method: 'GET', headers, signal: options.signal })
  } catch (error) {
    if (error && (error as any).name === 'AbortError') throw error
    throw new AttachmentParseHttpError(0, 'network_error')
  }
  if (!response.ok) throw new AttachmentParseHttpError(response.status, `http_${response.status}`)
  let body: any = null
  try { body = await response.json() } catch { body = null }
  const view = normalizeParseView(body, key)
  if (!view) throw new AttachmentParseHttpError(response.status, 'invalid_response')
  return view
}
