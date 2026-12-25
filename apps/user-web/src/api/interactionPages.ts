/** Agent-bound interaction pages + job progress channel (base version). */

export interface InteractionPageMeta {
  id: string
  title: string
  description?: string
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
  updatedAt?: number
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

export async function listInteractionPages(params: {
  sessionId?: string
  agentKey?: string
  authToken?: string
}): Promise<{ agentKey: string; pages: InteractionPageMeta[] }> {
  const qs = queryString({ sessionId: params.sessionId, agentKey: params.agentKey })
  if (!qs) return { agentKey: '', pages: [] }
  try {
    const response = await fetch(`/askai-api/api/interaction-pages${qs}`, {
      headers: { Accept: 'application/json', ...authHeaders(params.authToken) },
    })
    if (!response.ok) return { agentKey: '', pages: [] }
    const body = await response.json()
    return {
      agentKey: String(body?.agentKey || ''),
      pages: Array.isArray(body?.pages) ? body.pages.filter((p: any) => p && typeof p.id === 'string') : [],
    }
  } catch {
    return { agentKey: '', pages: [] }
  }
}

export async function getInteractionPage(pageId: string, params: {
  sessionId?: string
  agentKey?: string
  authToken?: string
}): Promise<InteractionPage | null> {
  const qs = queryString({ sessionId: params.sessionId, agentKey: params.agentKey })
  try {
    const response = await fetch(`/askai-api/api/interaction-pages/${encodeURIComponent(pageId)}${qs}`, {
      headers: { Accept: 'application/json', ...authHeaders(params.authToken) },
    })
    if (!response.ok) return null
    const body = await response.json()
    const page = body?.page
    if (!page || typeof page.html !== 'string') return null
    return { id: String(page.id), title: String(page.title || ''), description: String(page.description || ''), html: page.html, agentKey: String(body?.agentKey || ''), version: Number(body?.version || 0) }
  } catch {
    return null
  }
}

export async function registerJob(params: {
  jobId: string
  pushToken: string
  sessionId?: string
  authToken?: string
}): Promise<boolean> {
  try {
    const response = await fetch(`/askai-api/api/jobs/${encodeURIComponent(params.jobId)}/register`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json', ...authHeaders(params.authToken) },
      body: JSON.stringify({ pushToken: params.pushToken, sessionId: params.sessionId || '' }),
    })
    return response.ok
  } catch {
    return false
  }
}

/** Subscribe to a job's SSE state feed with fetch + Authorization (EventSource cannot set headers). */
export async function streamJobEvents(jobId: string, options: {
  authToken?: string
  signal?: AbortSignal
  onState: (state: JobState) => void
}): Promise<void> {
  const response = await fetch(`/askai-api/api/jobs/${encodeURIComponent(jobId)}/events`, {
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
      const state = JSON.parse(data)
      if (state && typeof state === 'object') options.onState(state as JobState)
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
