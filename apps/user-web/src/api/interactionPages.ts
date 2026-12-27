/**
 * MOVO interaction pages, server-side interaction state machine, job progress
 * channel and job artifacts API client (T-0095 protocol v2).
 *
 * New v2 functions throw `InteractionHttpError` for non-2xx responses so the UI
 * can react to the server state machine (`interaction_expired` /
 * `interaction_cancelled` / `interaction_already_submitted` ...). Legacy page
 * lookups keep their previous forgiving signatures.
 */

const API_BASE = '/askai-api/api'

/**
 * Optional action metadata a component/interaction page declares for its
 * `movo:component-action` emits. `fields` maps a data key to the label shown
 * in the user-message card (declaration order is preserved). Older pages have
 * no `actions`; callers must treat it as optional.
 */
export interface ComponentActionMeta {
  name: string
  label: string
  fields?: Record<string, string>
}

export interface InteractionPageMeta {
  id: string
  title: string
  description?: string
  schema?: Record<string, any> | null
  ttlSeconds?: number
  /** Where the page is presented: `inline` in the message stream, otherwise the right-side drawer. */
  display?: 'inline' | 'drawer' | string
  /** `component` for custom HTML components; older servers omit it. */
  kind?: string
  /** Optional action metadata (parallel backend contract); older pages have no key. */
  actions?: ComponentActionMeta[]
}

export interface InteractionPage extends InteractionPageMeta {
  html: string
  agentKey?: string
  version?: number
}

export interface JobDirective {
  jobId: string
  pushToken?: string
  title?: string
  [key: string]: any
}

/** Artifact reference embedded in a public `JobState` (no auth header needed for `url`). */
export interface JobArtifactRef {
  id: string
  title?: string
  fileName?: string
  mime?: string
  width?: number | null
  height?: number | null
  url: string
}

export interface JobArtifactPublic {
  id: string
  jobId: string
  title: string
  fileName?: string
  mime?: string
  width?: number | null
  height?: number | null
  size?: number | null
  url: string
  createdAt?: string
}

export interface JobPreviewSection {
  id: string
  title: string
  status: 'pending' | 'running' | 'done' | 'failed' | 'skipped' | string
  note?: string
  citations?: string[]
}

/** Preview metadata carried in JobState (never the html itself). */
export interface JobPreviewMeta {
  version: number
  title?: string
  summary?: string
  sections?: JobPreviewSection[]
  updatedAt?: number | string
}

/** Full in-progress draft html fetched from GET /jobs/{jobId}/preview. */
export interface JobPreview extends JobPreviewMeta {
  jobId: string
  html: string
  status?: string
  percent?: number
  stage?: string
}

export interface JobState {
  jobId: string
  status: string
  percent: number
  stage?: string
  title?: string
  imageUrl?: string | null
  detail?: Record<string, any> | null
  seq?: number
  updatedAt?: number | string
  artifact?: JobArtifactRef | null
  preview?: JobPreviewMeta | null
}

export type InteractionStatus = 'pending' | 'submitted' | 'expired' | 'cancelled'

export interface InteractionSubmission {
  action?: string
  values?: Record<string, any>
  labels?: Record<string, string>
  optionKeys?: string[]
  text?: string
  submittedAt?: string
}

export interface InteractionPublic {
  id: string
  sessionId?: string
  pageId: string
  pageTitle?: string
  agentKey?: string
  status: InteractionStatus | string
  source?: string
  createdAt?: string
  expiresAt?: string
  resolvedAt?: string | null
  ttlSeconds?: number
  data?: Record<string, any> | null
  schema?: Record<string, any> | null
  submission?: InteractionSubmission | null
}

export interface InteractionContinuation {
  text: string
  agentKey?: string
  sessionId?: string
}

export interface InteractionSubmitResponse {
  ok: boolean
  interaction: InteractionPublic
  continuation: InteractionContinuation
}

export interface UiManifest {
  protocol?: {
    version?: number
    types?: string[]
    limits?: Record<string, number>
    [key: string]: any
  }
  agent?: { key?: string; version?: number; [key: string]: any }
  pages?: Array<Record<string, any>>
  flows?: Array<Record<string, any>>
  [key: string]: any
}

/** Typed error carrying the HTTP status and the server `detail.code` (e.g. `interaction_expired`). */
export class InteractionHttpError extends Error {
  readonly status: number
  readonly code: string
  readonly detail?: any

  constructor(status: number, code: string, message?: string, detail?: any) {
    super(message || code)
    this.name = 'InteractionHttpError'
    this.status = status
    this.code = code
    this.detail = detail
    // Keep `instanceof` working when the class is transpiled to ES5-style helpers.
    Object.setPrototypeOf(this, InteractionHttpError.prototype)
  }
}

export interface InteractionAuthOptions {
  authToken?: string
}

function authTokenOf(explicit?: string): string {
  if (explicit) return explicit
  return typeof window !== 'undefined' ? (window.localStorage.getItem('auth_token') || '') : ''
}

function authHeaders(explicit?: string): Record<string, string> {
  const token = authTokenOf(explicit)
  return token ? { Authorization: `Bearer ${token}` } : {}
}

function queryString(params: Record<string, string | undefined>): string {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value) search.set(key, value)
  }
  const text = search.toString()
  return text ? `?${text}` : ''
}

async function readHttpError(response: Response): Promise<InteractionHttpError> {
  let detail: any = null
  try {
    const body = await response.json()
    detail = body && typeof body === 'object' ? (body.detail ?? null) : null
  } catch { detail = null }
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
  return new InteractionHttpError(response.status, code, message, detail)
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
    return await response.json() as T
  } catch {
    return undefined as T
  }
}

function asInteractionEnvelope(body: any): InteractionPublic {
  const value = body && typeof body === 'object' && body.interaction && typeof body.interaction === 'object'
    ? body.interaction
    : body
  return value as InteractionPublic
}

function normalizeJobState(raw: any, fallbackJobId = ''): JobState {
  const record = raw && typeof raw === 'object' ? raw : {}
  const percent = Number(record.percent ?? 0)
  const artifact = record.artifact && typeof record.artifact === 'object' ? record.artifact as JobArtifactRef : null
  return {
    ...record,
    jobId: String(record.jobId || fallbackJobId),
    status: String(record.status || 'connecting'),
    percent: Number.isFinite(percent) ? percent : 0,
    artifact,
  } as JobState
}

function normalizeArtifact(raw: any): JobArtifactPublic {
  const record = raw && typeof raw === 'object' ? raw : {}
  return {
    ...record,
    id: String(record.id || record._id || ''),
    jobId: String(record.jobId || ''),
    title: String(record.title || record.fileName || '生成结果'),
    fileName: record.fileName ? String(record.fileName) : undefined,
    url: String(record.url || ''),
  } as JobArtifactPublic
}

/* ------------------------------------------------------------------ */
/* Legacy interaction page lookups (kept compatible)                   */
/* ------------------------------------------------------------------ */

export async function listInteractionPages(params: {
  sessionId?: string
  agentKey?: string
  authToken?: string
}): Promise<{ agentKey: string; pages: InteractionPageMeta[] }> {
  const qs = queryString({ sessionId: params.sessionId, agentKey: params.agentKey })
  if (!qs) return { agentKey: '', pages: [] }
  try {
    const response = await fetch(`${API_BASE}/interaction-pages${qs}`, {
      headers: { Accept: 'application/json', ...authHeaders(params.authToken) },
    })
    if (!response.ok) return { agentKey: '', pages: [] }
    const body = await response.json()
    return {
      agentKey: String(body?.agentKey || ''),
      pages: Array.isArray(body?.pages)
        ? body.pages
          .filter((p: any) => p && typeof p.id === 'string')
          .map((p: any) => ({
            ...p,
            id: String(p.id),
            title: String(p.title || ''),
            schema: p.schema && typeof p.schema === 'object' ? p.schema : null,
            ttlSeconds: typeof p.ttlSeconds === 'number' ? p.ttlSeconds : undefined,
          }))
        : [],
    }
  } catch {
    return { agentKey: '', pages: [] }
  }
}

/**
 * Keep only well-shaped action metadata (`{name,label,fields?}`). The backend
 * contract is optional; malformed entries are ignored rather than breaking the
 * page lookup (the structured-message card falls back to raw names).
 */
function normalizeComponentActions(raw: unknown): ComponentActionMeta[] | undefined {
  if (!Array.isArray(raw)) return undefined
  const actions: ComponentActionMeta[] = []
  for (const item of raw) {
    if (!item || typeof item !== 'object' || Array.isArray(item)) continue
    const record = item as Record<string, unknown>
    const name = typeof record.name === 'string' ? record.name.trim() : ''
    if (!name) continue
    const label = typeof record.label === 'string' && record.label.trim() ? record.label.trim() : name
    let fields: Record<string, string> | undefined
    if (record.fields && typeof record.fields === 'object' && !Array.isArray(record.fields)) {
      const entries = Object.entries(record.fields as Record<string, unknown>)
        .filter(([, value]) => typeof value === 'string') as Array<[string, string]>
      if (entries.length) fields = Object.fromEntries(entries)
    }
    actions.push(fields ? { name, label, fields } : { name, label })
  }
  return actions
}

export async function getInteractionPage(pageId: string, params: {
  sessionId?: string
  agentKey?: string
  authToken?: string
}): Promise<InteractionPage | null> {
  const qs = queryString({ sessionId: params.sessionId, agentKey: params.agentKey })
  try {
    const response = await fetch(`${API_BASE}/interaction-pages/${encodeURIComponent(pageId)}${qs}`, {
      headers: { Accept: 'application/json', ...authHeaders(params.authToken) },
    })
    if (!response.ok) return null
    const body = await response.json()
    const page = body?.page
    if (!page || typeof page.html !== 'string') return null
    // `actions` is defined on the page meta by the backend contract; accepting
    // a top-level copy too keeps the card working if a server nests it flat.
    const rawActions = page.actions !== undefined ? page.actions : body?.actions
    return {
      id: String(page.id),
      title: String(page.title || ''),
      description: String(page.description || ''),
      html: page.html,
      schema: page.schema && typeof page.schema === 'object' ? page.schema : null,
      ttlSeconds: typeof page.ttlSeconds === 'number' ? page.ttlSeconds : undefined,
      display: page.display === 'inline' ? 'inline' : 'drawer',
      kind: typeof page.kind === 'string' ? page.kind : (typeof body?.kind === 'string' ? body.kind : undefined),
      actions: normalizeComponentActions(rawActions),
      agentKey: String(body?.agentKey || ''),
      version: Number(body?.version || 0),
    }
  } catch {
    return null
  }
}

/* ------------------------------------------------------------------ */
/* v2 interactions (server-side state machine)                         */
/* ------------------------------------------------------------------ */

export async function listInteractions(params: {
  sessionId: string
  status?: InteractionStatus | string
  pageId?: string
  limit?: number
} & InteractionAuthOptions): Promise<InteractionPublic[]> {
  const qs = queryString({
    sessionId: params.sessionId,
    status: params.status,
    pageId: params.pageId,
    limit: params.limit !== undefined ? String(params.limit) : undefined,
  })
  const body = await requestJson<any>(`/interactions${qs}`, { authToken: params.authToken })
  const items = Array.isArray(body?.items) ? body.items : Array.isArray(body) ? body : []
  return items.filter((item: any) => item && typeof item.id === 'string') as InteractionPublic[]
}

export async function getInteraction(id: string, options: InteractionAuthOptions = {}): Promise<InteractionPublic> {
  const body = await requestJson<any>(`/interactions/${encodeURIComponent(id)}`, { authToken: options.authToken })
  return asInteractionEnvelope(body)
}

export async function createInteraction(body: {
  sessionId: string
  pageId: string
  agentKey?: string
  ttlSeconds?: number
}, options: InteractionAuthOptions = {}): Promise<InteractionPublic> {
  const payload: Record<string, any> = { sessionId: body.sessionId, pageId: body.pageId }
  if (body.agentKey) payload.agentKey = body.agentKey
  if (typeof body.ttlSeconds === 'number' && Number.isFinite(body.ttlSeconds)) payload.ttlSeconds = body.ttlSeconds
  const response = await requestJson<any>('/interactions', {
    method: 'POST',
    body: payload,
    authToken: options.authToken,
  })
  return asInteractionEnvelope(response)
}

export async function submitInteraction(id: string, body: {
  action?: string
  values: Record<string, any>
  labels?: Record<string, string>
  optionKeys?: string[]
}, options: InteractionAuthOptions = {}): Promise<InteractionSubmitResponse> {
  const payload: Record<string, any> = {
    action: body.action || 'submit',
    values: body.values && typeof body.values === 'object' ? body.values : {},
  }
  if (body.labels && typeof body.labels === 'object') payload.labels = body.labels
  if (Array.isArray(body.optionKeys)) payload.optionKeys = body.optionKeys
  const response = await requestJson<any>(`/interactions/${encodeURIComponent(id)}/submit`, {
    method: 'POST',
    body: payload,
    authToken: options.authToken,
  })
  const continuation = response?.continuation && typeof response.continuation === 'object'
    ? response.continuation
    : {}
  return {
    ok: response?.ok !== false,
    interaction: asInteractionEnvelope(response),
    continuation: {
      ...continuation,
      text: typeof continuation.text === 'string' ? continuation.text : '',
    },
  }
}

export async function cancelInteraction(id: string, options: InteractionAuthOptions = {}): Promise<InteractionPublic> {
  const response = await requestJson<any>(`/interactions/${encodeURIComponent(id)}/cancel`, {
    method: 'POST',
    body: {},
    authToken: options.authToken,
  })
  return asInteractionEnvelope(response)
}

export async function getPayload(ref: string, options: InteractionAuthOptions = {}): Promise<{ ref: string; data: any }> {
  const body = await requestJson<any>(`/ui/payloads/${encodeURIComponent(ref)}`, { authToken: options.authToken })
  return { ref: String(body?.ref || ref), data: body?.data ?? null }
}

export async function getUiManifest(params: {
  sessionId?: string
  agentKey?: string
} & InteractionAuthOptions = {}): Promise<UiManifest> {
  const qs = queryString({ sessionId: params.sessionId, agentKey: params.agentKey })
  const body = await requestJson<any>(`/ui/manifest${qs}`, { authToken: params.authToken })
  return (body && typeof body === 'object' ? body : {}) as UiManifest
}

/* ------------------------------------------------------------------ */
/* Jobs + artifacts                                                    */
/* ------------------------------------------------------------------ */

/** Legacy (v1) registration path; only used when a historic directive still carries a pushToken. */
export async function registerJob(params: {
  jobId: string
  pushToken: string
  sessionId?: string
  authToken?: string
}): Promise<boolean> {
  try {
    const response = await fetch(`${API_BASE}/jobs/${encodeURIComponent(params.jobId)}/register`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json', ...authHeaders(params.authToken) },
      body: JSON.stringify({ pushToken: params.pushToken, sessionId: params.sessionId || '' }),
    })
    return response.ok
  } catch {
    return false
  }
}

/** Snapshot of a job's durable state (reload/poll fallback). */
export async function getJob(jobId: string, options: InteractionAuthOptions = {}): Promise<JobState> {
  const body = await requestJson<any>(`/jobs/${encodeURIComponent(jobId)}`, { authToken: options.authToken })
  const job = body && typeof body === 'object' && body.job && typeof body.job === 'object' ? body.job : body
  return normalizeJobState(job, jobId)
}

/**
 * In-progress HTML draft of a progressive job. Available as soon as the
 * structured overview exists, while the job is still running; the html is
 * refetched whenever JobState.preview.version advances.
 */
export async function getJobPreview(jobId: string, options: InteractionAuthOptions = {}): Promise<JobPreview> {
  const body = await requestJson<any>(`/jobs/${encodeURIComponent(jobId)}/preview`, { authToken: options.authToken })
  const preview = body && typeof body === 'object' && body.preview && typeof body.preview === 'object' ? body.preview : body
  return {
    ...preview,
    jobId: String(preview?.jobId || jobId),
    html: String(preview?.html || ''),
    version: Number(preview?.version || 0),
    sections: Array.isArray(preview?.sections) ? preview.sections : [],
  } as JobPreview
}

/** Server-side job artifacts of one conversation; `url` is directly usable in `<img src>`. */
export async function listJobArtifacts(sessionId: string, options: InteractionAuthOptions = {}): Promise<JobArtifactPublic[]> {
  const qs = queryString({ sessionId })
  const body = await requestJson<any>(`/job-artifacts${qs}`, { authToken: options.authToken })
  const items = Array.isArray(body?.items) ? body.items : Array.isArray(body) ? body : []
  return items.map(normalizeArtifact).filter((item: JobArtifactPublic) => Boolean(item.url))
}

/** Subscribe to a job's SSE state feed with fetch + Authorization (EventSource cannot set headers). */
export async function streamJobEvents(jobId: string, options: {
  authToken?: string
  signal?: AbortSignal
  onState: (state: JobState) => void
}): Promise<void> {
  const response = await fetch(`${API_BASE}/jobs/${encodeURIComponent(jobId)}/events`, {
    headers: { Accept: 'text/event-stream', ...authHeaders(options.authToken) },
    signal: options.signal,
  })
  if (!response.ok || !response.body) throw new Error(`job stream unavailable (${response.status})`)
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  const flush = (block: string) => {
    let data = ''
    for (const line of block.split('\n')) {
      if (line.startsWith('data:')) data += (data ? '\n' : '') + line.slice(5).trimStart()
    }
    if (!data) return
    try {
      const parsed = JSON.parse(data)
      const raw = parsed && typeof parsed === 'object' && parsed.job && typeof parsed.job === 'object' ? parsed.job : parsed
      if (raw && typeof raw === 'object') options.onState(normalizeJobState(raw, jobId))
    } catch { /* ignore malformed event */ }
  }
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n')
    let index = buffer.indexOf('\n\n')
    while (index >= 0) {
      const block = buffer.slice(0, index)
      buffer = buffer.slice(index + 2)
      if (block.trim()) flush(block)
      index = buffer.indexOf('\n\n')
    }
  }
  if (buffer.trim()) flush(buffer)
}
