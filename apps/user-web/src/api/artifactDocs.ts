/**
 * Editable HTML artifact documents API client (T-0096, design §3).
 *
 * Routes live under chat-api `/api` (gateway `/askai-api/api`):
 *   GET    /artifacts?sessionId=
 *   GET    /artifacts/{id}
 *   GET    /artifacts/{id}/versions/{n}
 *   GET    /artifacts/{id}/download?version=n
 *   GET    /artifacts/{id}/export?format=md|docx|pdf&version=n
 *   POST   /artifacts/{id}/versions
 *   POST   /artifacts/{id}/comments
 *   DELETE /artifacts/{id}/comments/{cid}
 *   POST   /artifacts/{id}/comments/submit
 *
 * Non-2xx responses throw `ArtifactHttpError` carrying the HTTP status and the
 * server `detail.code` (e.g. `version_conflict` with `currentVersion`).
 */

const API_BASE = '/askai-api/api'

export interface ArtifactSummary {
  artifactId: string
  title: string
  kind?: string
  currentVersion: number
  lastAuthor?: string
  latestSummary?: string
  updatedAt?: string | null
}

export interface ArtifactInfo extends ArtifactSummary {
  createdAt?: string | null
}

export interface ArtifactCommentRect {
  x: number
  y: number
  w: number
  h: number
}

export interface ArtifactCommentAnchor {
  selector: string
  text: string
  rect: ArtifactCommentRect
}

export type ArtifactCommentStatus = 'open' | 'submitted' | 'resolved' | string

export interface ArtifactComment {
  id: string
  version: number
  anchor: ArtifactCommentAnchor
  comment: string
  status: ArtifactCommentStatus
  createdAt?: string | null
  batchId?: string | null
  resolvedVersion?: number | null
}

export interface ArtifactVersionInfo {
  version: number
  author?: string
  summary?: string
  createdAt?: string | null
}

export interface ArtifactVersionContent extends ArtifactVersionInfo {
  html: string
}

export interface ArtifactDetail {
  artifact: ArtifactInfo
  versions: ArtifactVersionInfo[]
  comments: ArtifactComment[]
}

export interface ArtifactVersionResponse {
  artifact: { artifactId: string; title?: string; currentVersion: number }
  version: ArtifactVersionContent
}

export interface ArtifactSaveResponse {
  ok: boolean
  artifact: { artifactId: string; currentVersion: number; updatedAt?: string | null }
  version: ArtifactVersionInfo
}

export interface ArtifactCommentAddResponse {
  ok: boolean
  comment: ArtifactComment
}

export interface ArtifactCommentSubmitResponse {
  ok: boolean
  batchId: string
  count: number
  continuation: { text: string }
}

export interface ArtifactAuthOptions {
  authToken?: string
}

/** Typed error carrying the HTTP status and the server `detail.code` (e.g. `version_conflict`). */
export class ArtifactHttpError extends Error {
  readonly status: number
  readonly code: string
  readonly detail?: any
  readonly currentVersion?: number

  constructor(status: number, code: string, message?: string, detail?: any) {
    super(message || code)
    this.name = 'ArtifactHttpError'
    this.status = status
    this.code = code
    this.detail = detail
    const current = detail && typeof detail === 'object' ? Number(detail.currentVersion) : NaN
    if (Number.isFinite(current) && current > 0) this.currentVersion = current
    Object.setPrototypeOf(this, ArtifactHttpError.prototype)
  }
}

function authTokenOf(explicit?: string): string {
  if (explicit) return explicit
  return typeof window !== 'undefined' ? (window.localStorage.getItem('auth_token') || '') : ''
}

function authHeaders(explicit?: string): Record<string, string> {
  const token = authTokenOf(explicit)
  return token ? { Authorization: `Bearer ${token}` } : {}
}

function queryString(params: Record<string, string | number | undefined>): string {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === '') continue
    search.set(key, String(value))
  }
  const text = search.toString()
  return text ? `?${text}` : ''
}

async function readHttpError(response: Response): Promise<ArtifactHttpError> {
  let body: any = null
  try { body = await response.json() } catch { body = null }
  let detail: any = body && typeof body === 'object' ? (body.detail ?? body) : null
  // FastAPI HTTPException -> {detail:{code,message,...}}; tolerate a flat {code,message} too.
  if (detail && typeof detail === 'object' && !detail.code && detail.detail && typeof detail.detail === 'object') {
    detail = detail.detail
  }
  let code = ''
  let message = ''
  if (detail && typeof detail === 'object') {
    code = typeof detail.code === 'string' ? detail.code : ''
    message = typeof detail.message === 'string' ? detail.message : ''
  } else if (typeof detail === 'string') {
    message = detail
  }
  if (!code) code = `http_${response.status}`
  if (!message) message = response.statusText || code
  return new ArtifactHttpError(response.status, code, message, detail)
}

/** Some deployments wrap payloads in a `{data: ...}` ApiResponse envelope; unwrap it when present. */
function unwrapEnvelope<T = any>(body: any): T {
  if (body && typeof body === 'object' && !Array.isArray(body)) {
    const keys = Object.keys(body)
    if (keys.length === 1 && keys[0] === 'data') return body.data as T
    if ('data' in body && body.data && typeof body.data === 'object'
      && !('artifact' in body) && !('artifacts' in body) && !('version' in body)
      && !('comment' in body) && !('continuation' in body) && !('ok' in body)) {
      return body.data as T
    }
  }
  return body as T
}

async function requestJson<T>(path: string, options: {
  method?: string
  body?: unknown
  authToken?: string
  accept?: string
} = {}): Promise<T> {
  const headers: Record<string, string> = {
    Accept: options.accept || 'application/json',
    ...authHeaders(options.authToken),
  }
  const init: RequestInit = { method: options.method || 'GET', headers }
  if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json'
    init.body = JSON.stringify(options.body)
  }
  const response = await fetch(`${API_BASE}${path}`, init)
  if (!response.ok) throw await readHttpError(response)
  if (response.status === 204) return undefined as T
  try {
    return unwrapEnvelope<T>(await response.json())
  } catch {
    return undefined as T
  }
}

function asString(value: unknown, fallback = ''): string {
  return typeof value === 'string' ? value : (value === null || value === undefined ? fallback : String(value))
}

function normalizeSummary(raw: any): ArtifactSummary {
  const record = raw && typeof raw === 'object' ? raw : {}
  return {
    artifactId: asString(record.artifactId || record.id || record._id),
    title: asString(record.title),
    kind: asString(record.kind, 'html') || 'html',
    currentVersion: Number(record.currentVersion ?? record.version ?? 0) || 0,
    lastAuthor: asString(record.lastAuthor || record.author, 'agent') || 'agent',
    latestSummary: asString(record.latestSummary || record.summary),
    updatedAt: record.updatedAt ?? null,
  }
}

function normalizeVersionInfo(raw: any): ArtifactVersionInfo {
  const record = raw && typeof raw === 'object' ? raw : {}
  return {
    version: Number(record.version ?? 0) || 0,
    author: asString(record.author, 'agent') || 'agent',
    summary: asString(record.summary),
    createdAt: record.createdAt ?? null,
  }
}

function normalizeAnchor(raw: any): ArtifactCommentAnchor {
  const record = raw && typeof raw === 'object' ? raw : {}
  const rect = record.rect && typeof record.rect === 'object' ? record.rect : {}
  const num = (value: unknown): number => {
    const parsed = Number(value)
    return Number.isFinite(parsed) ? parsed : 0
  }
  return {
    selector: asString(record.selector),
    text: asString(record.text),
    rect: { x: num(rect.x), y: num(rect.y), w: num(rect.w), h: num(rect.h) },
  }
}

function normalizeComment(raw: any): ArtifactComment {
  const record = raw && typeof raw === 'object' ? raw : {}
  return {
    id: asString(record.id || record._id),
    version: Number(record.version ?? 0) || 0,
    anchor: normalizeAnchor(record.anchor),
    comment: asString(record.comment),
    status: asString(record.status, 'open') || 'open',
    createdAt: record.createdAt ?? null,
    batchId: record.batchId ?? null,
    resolvedVersion: record.resolvedVersion ?? null,
  }
}

/* ------------------------------------------------------------------ */
/* Reads                                                               */
/* ------------------------------------------------------------------ */

export async function listArtifacts(sessionId: string, options: ArtifactAuthOptions = {}): Promise<ArtifactSummary[]> {
  const qs = queryString({ sessionId })
  const body = await requestJson<any>(`/artifacts${qs}`, { authToken: options.authToken })
  const raw = Array.isArray(body) ? body : (Array.isArray(body?.artifacts) ? body.artifacts : Array.isArray(body?.items) ? body.items : [])
  return (raw as any[]).map(normalizeSummary).filter((item) => Boolean(item.artifactId))
}

export async function getArtifactDetail(id: string, options: ArtifactAuthOptions = {}): Promise<ArtifactDetail> {
  const body = await requestJson<any>(`/artifacts/${encodeURIComponent(id)}`, { authToken: options.authToken })
  const artifact = normalizeSummary(body?.artifact || {})
  if (!artifact.artifactId) artifact.artifactId = id
  return {
    artifact: artifact as ArtifactInfo,
    versions: Array.isArray(body?.versions) ? body.versions.map(normalizeVersionInfo) : [],
    comments: Array.isArray(body?.comments) ? body.comments.map(normalizeComment) : [],
  }
}

export async function getArtifactVersion(id: string, version: number, options: ArtifactAuthOptions = {}): Promise<ArtifactVersionResponse> {
  const body = await requestJson<any>(`/artifacts/${encodeURIComponent(id)}/versions/${encodeURIComponent(String(version))}`, { authToken: options.authToken })
  const versionRaw = body?.version && typeof body.version === 'object' ? body.version : {}
  const artifactRaw = body?.artifact && typeof body.artifact === 'object' ? body.artifact : {}
  return {
    artifact: {
      artifactId: asString(artifactRaw.artifactId, id) || id,
      title: asString(artifactRaw.title),
      currentVersion: Number(artifactRaw.currentVersion ?? 0) || 0,
    },
    version: {
      ...normalizeVersionInfo(versionRaw),
      version: Number(versionRaw.version ?? version) || version,
      html: asString(versionRaw.html),
    },
  }
}

/* ------------------------------------------------------------------ */
/* Writes                                                              */
/* ------------------------------------------------------------------ */

export async function saveArtifactVersion(id: string, body: {
  baseVersion: number
  html: string
  summary?: string
}, options: ArtifactAuthOptions = {}): Promise<ArtifactSaveResponse> {
  const payload: Record<string, any> = { baseVersion: body.baseVersion, html: body.html }
  if (typeof body.summary === 'string' && body.summary) payload.summary = body.summary
  const response = await requestJson<any>(`/artifacts/${encodeURIComponent(id)}/versions`, {
    method: 'POST',
    body: payload,
    authToken: options.authToken,
  })
  return {
    ok: response?.ok !== false,
    artifact: {
      artifactId: asString(response?.artifact?.artifactId, id) || id,
      currentVersion: Number(response?.artifact?.currentVersion ?? 0) || 0,
      updatedAt: response?.artifact?.updatedAt ?? null,
    },
    version: normalizeVersionInfo(response?.version),
  }
}

export async function addArtifactComment(id: string, body: {
  version: number
  anchor: ArtifactCommentAnchor
  comment: string
}, options: ArtifactAuthOptions = {}): Promise<ArtifactCommentAddResponse> {
  const response = await requestJson<any>(`/artifacts/${encodeURIComponent(id)}/comments`, {
    method: 'POST',
    body: { version: body.version, anchor: body.anchor, comment: body.comment },
    authToken: options.authToken,
  })
  return { ok: response?.ok !== false, comment: normalizeComment(response?.comment) }
}

export async function deleteArtifactComment(id: string, commentId: string, options: ArtifactAuthOptions = {}): Promise<boolean> {
  const response = await requestJson<any>(`/artifacts/${encodeURIComponent(id)}/comments/${encodeURIComponent(commentId)}`, {
    method: 'DELETE',
    authToken: options.authToken,
  })
  return response?.ok !== false
}

export async function submitArtifactComments(id: string, body: {
  commentIds: string[]
  version: number
}, options: ArtifactAuthOptions = {}): Promise<ArtifactCommentSubmitResponse> {
  const response = await requestJson<any>(`/artifacts/${encodeURIComponent(id)}/comments/submit`, {
    method: 'POST',
    body: { commentIds: body.commentIds, version: body.version },
    authToken: options.authToken,
  })
  const continuation = response?.continuation && typeof response.continuation === 'object' ? response.continuation : {}
  return {
    ok: response?.ok !== false,
    batchId: asString(response?.batchId),
    count: Number(response?.count ?? body.commentIds.length) || body.commentIds.length,
    continuation: { text: asString(continuation.text) },
  }
}

/* ------------------------------------------------------------------ */
/* Download                                                            */
/* ------------------------------------------------------------------ */

function filenameFromDisposition(header: string | null): string {
  if (!header) return ''
  const star = /filename\*\s*=\s*UTF-8''([^;]+)/i.exec(header)
  if (star && star[1]) {
    try { return decodeURIComponent(star[1].trim().replace(/^"|"$/g, '')) } catch { /* fall through */ }
  }
  const plain = /filename\s*=\s*"?([^";]+)"?/i.exec(header)
  if (plain && plain[1]) {
    try { return decodeURIComponent(plain[1].trim()) } catch { return plain[1].trim() }
  }
  return ''
}

function safeFilename(name: string): string {
  const cleaned = name.replace(/[\\/:*?"<>|\r\n\t]+/g, ' ').trim()
  return cleaned || 'artifact.html'
}

function triggerBlobDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  anchor.style.display = 'none'
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  window.setTimeout(() => { try { URL.revokeObjectURL(url) } catch { /* noop */ } }, 4000)
}

export interface ArtifactDownloadOptions extends ArtifactAuthOptions {
  /** Version to download; omitted = server current version. */
  version?: number
  /** Title used for the saved filename when the server sends no Content-Disposition name. */
  fallbackName?: string
}

/** Fetch `/artifacts/{id}/download` with auth and trigger a browser `.html` download. */
export async function downloadArtifactFile(id: string, options: ArtifactDownloadOptions = {}): Promise<string> {
  const qs = options.version ? queryString({ version: options.version }) : ''
  const response = await fetch(`${API_BASE}/artifacts/${encodeURIComponent(id)}/download${qs}`, {
    headers: { Accept: 'text/html, application/xhtml+xml, */*', ...authHeaders(options.authToken) },
  })
  if (!response.ok) throw await readHttpError(response)
  const blob = await response.blob()
  let filename = filenameFromDisposition(response.headers.get('Content-Disposition'))
  if (!filename) {
    const base = safeFilename(options.fallbackName || 'artifact').replace(/\.html?$/i, '')
    filename = `${base}${options.version ? `-v${options.version}` : ''}.html`
  }
  if (!/\.html?$/i.test(filename)) filename += '.html'
  triggerBlobDownload(blob, filename)
  return filename
}

/* ------------------------------------------------------------------ */
/* Multi-format export (md / docx / pdf)                               */
/* ------------------------------------------------------------------ */

export type ArtifactExportFormat = 'md' | 'docx' | 'pdf'

export interface ArtifactExportOptions extends ArtifactAuthOptions {
  /** Version to export; omitted = server current version. */
  version?: number
  /** Title used for the saved filename when the server sends no Content-Disposition name. */
  fallbackName?: string
}

const ARTIFACT_EXPORT_META: Record<ArtifactExportFormat, { ext: string; accept: string }> = {
  md: { ext: '.md', accept: 'text/markdown, text/plain, */*' },
  docx: { ext: '.docx', accept: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document, application/octet-stream, */*' },
  pdf: { ext: '.pdf', accept: 'application/pdf, application/octet-stream, */*' },
}

/**
 * Fetch `/artifacts/{id}/export` with auth and trigger a browser download of
 * the requested format (md / docx / pdf). Non-2xx responses throw
 * `ArtifactHttpError` (e.g. `export_unavailable` when docx/pdf rendering failed).
 */
export async function exportArtifactFile(
  id: string,
  format: ArtifactExportFormat,
  options: ArtifactExportOptions = {},
): Promise<string> {
  const meta = ARTIFACT_EXPORT_META[format]
  if (!meta) throw new ArtifactHttpError(400, 'invalid_format', `Unsupported export format: ${String(format)}`)
  const qs = queryString({ format, version: options.version })
  const response = await fetch(`${API_BASE}/artifacts/${encodeURIComponent(id)}/export${qs}`, {
    headers: { Accept: meta.accept, ...authHeaders(options.authToken) },
  })
  if (!response.ok) throw await readHttpError(response)
  const blob = await response.blob()
  let filename = filenameFromDisposition(response.headers.get('Content-Disposition'))
  if (!filename) {
    const base = safeFilename(options.fallbackName || 'artifact').replace(/\.(?:html?|markdown|docx?|pdf|txt|xlsx?)$/i, '')
    filename = `${base}${options.version ? `-v${options.version}` : ''}${meta.ext}`
  }
  if (!filename.toLowerCase().endsWith(meta.ext)) filename += meta.ext
  triggerBlobDownload(blob, filename)
  return filename
}
