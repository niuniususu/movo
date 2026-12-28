/**
 * Reactive cross-component state for editable HTML artifacts (T-0096).
 *
 *  - `artifactMetaMap`: latest known metadata per artifactId. Updated from
 *    `payload.ui` artifact directives (live + history), server list/detail
 *    reads and manual saves, so the conversation card always shows the newest
 *    version / author / summary even for older messages.
 *  - `artifactOpenRequest`: tiny open bus. Both the in-conversation card and
 *    the "产出物" drawer (a nested child of the toolbar host) can request that
 *    ChatWindow's ArtifactDrawer open an artifact.
 *  - `artifactRuntime`: the active conversation context (sessionId / token)
 *    so nested drawers can read the server artifact list without prop drilling.
 */
import { reactive, ref } from 'vue'
import { ensureMessageExecutionV3 } from '../../features/execution-v3/stores/messageExecution'
import { readUiDirective } from '../interaction/movoUi'
import type { ArtifactDirective, ArtifactDirectiveView, ArtifactMeta } from './artifactTypes'

export const artifactMetaMap = reactive<Record<string, ArtifactMeta>>({})

export const artifactRuntime = reactive<{ sessionId?: string; authToken?: string }>({
  sessionId: undefined,
  authToken: undefined,
})

export function setArtifactRuntime(context: { sessionId?: string; authToken?: string }): void {
  artifactRuntime.sessionId = context.sessionId
  artifactRuntime.authToken = context.authToken
}

export function artifactMetaOf(artifactId: string | null | undefined): ArtifactMeta | null {
  if (!artifactId) return null
  return artifactMetaMap[artifactId] || null
}

function cleanText(value: unknown): string | undefined {
  if (value === null || value === undefined) return undefined
  const text = String(value).trim()
  return text || undefined
}

/**
 * Merge metadata into the registry. Higher versions win; lower/older reports
 * only fill missing fields and never downgrade version/author/summary.
 */
export function noteArtifactMeta(input: {
  artifactId?: string | null
  version?: number | string | null
  title?: string | null
  author?: string | null
  kind?: string | null
  summary?: string | null
  updatedAt?: string | null
}): void {
  const artifactId = cleanText(input.artifactId)
  if (!artifactId) return
  const parsedVersion = Number(input.version ?? 0)
  const incomingVersion = Number.isFinite(parsedVersion) && parsedVersion > 0 ? parsedVersion : 0
  const incoming = {
    title: cleanText(input.title),
    author: cleanText(input.author),
    kind: cleanText(input.kind),
    summary: cleanText(input.summary),
    updatedAt: cleanText(input.updatedAt),
  }
  const existing = artifactMetaMap[artifactId]
  if (!existing) {
    artifactMetaMap[artifactId] = {
      artifactId,
      version: incomingVersion,
      title: incoming.title,
      author: incoming.author,
      kind: incoming.kind,
      summary: incoming.summary,
      updatedAt: incoming.updatedAt,
    }
    return
  }
  if (incomingVersion > existing.version) {
    existing.version = incomingVersion
    if (incoming.title) existing.title = incoming.title
    if (incoming.author) existing.author = incoming.author
    if (incoming.kind) existing.kind = incoming.kind
    // A newer version's summary replaces the old one; keep the old text only
    // until the new summary is known (avoids a blank card while loading).
    if (incoming.summary) existing.summary = incoming.summary
    if (incoming.updatedAt) existing.updatedAt = incoming.updatedAt
    return
  }
  if (incomingVersion === existing.version) {
    if (incoming.title) existing.title = incoming.title
    if (incoming.author) existing.author = incoming.author
    if (incoming.kind) existing.kind = incoming.kind
    if (incoming.summary) existing.summary = incoming.summary
    if (incoming.updatedAt) existing.updatedAt = incoming.updatedAt
    return
  }
  // Older information: fill blanks only.
  if (!existing.title && incoming.title) existing.title = incoming.title
  if (!existing.kind && incoming.kind) existing.kind = incoming.kind
  if (!existing.summary && incoming.summary) existing.summary = incoming.summary
}

/* ------------------------------------------------------------------ */
/* Open bus                                                            */
/* ------------------------------------------------------------------ */

export interface ArtifactOpenRequest {
  artifactId: string
  seq: number
  /** Conversation that asked for the drawer; only that pane's host opens it. */
  sessionId?: string
}

export const artifactOpenRequest = ref<ArtifactOpenRequest | null>(null)
let openSeq = 0

/**
 * Ask the chat pane that owns `sessionId` to open the ArtifactDrawer for
 * `artifactId`. Several panes stay mounted (v-show) at the same time, each with
 * its own ArtifactDrawerHost: without a scope every host would open a drawer
 * and closing one would reveal the next layer.
 */
export function requestOpenArtifact(artifactId: string, sessionId?: string): void {
  const id = cleanText(artifactId)
  if (!id) return
  openSeq += 1
  const scope = cleanText(sessionId)
  artifactOpenRequest.value = { artifactId: id, seq: openSeq, ...(scope ? { sessionId: scope } : {}) }
}

/* ------------------------------------------------------------------ */
/* Directive reading                                                   */
/* ------------------------------------------------------------------ */

function normalizeDirective(raw: any): ArtifactDirectiveView | null {
  if (!raw || typeof raw !== 'object') return null
  if (raw.type !== 'artifact') return null
  const artifactId = cleanText(raw.artifactId)
  if (!artifactId) return null
  const parsedVersion = Number(raw.version ?? 0)
  const data = raw.data && typeof raw.data === 'object' ? raw.data : {}
  return {
    artifactId,
    title: cleanText(raw.title) || '路书',
    version: Number.isFinite(parsedVersion) && parsedVersion > 0 ? parsedVersion : 0,
    kind: cleanText(raw.kind) || 'html',
    author: cleanText(raw.author) || 'agent',
    summary: cleanText(raw.summary) || cleanText(raw.latestSummary) || cleanText(data.summary) || '',
  }
}

/**
 * Read an artifact directive from a V3 tool item payload.
 *
 * v2 `payload.ui` wins (object or JSON string); otherwise the legacy
 * `__movo_ui` / result envelopes are consulted through `readUiDirective`.
 * Returns null for every other directive type (never throws).
 */
export function readArtifactDirective(payload: unknown, item?: unknown): ArtifactDirectiveView | null {
  try {
    const direct = readUiDirective(payload, item)
    if (direct && direct.type === 'artifact') return normalizeDirective(direct)
    const candidates: unknown[] = []
    const record = payload && typeof payload === 'object' ? payload as Record<string, any> : null
    if (record && typeof record.ui === 'string') candidates.push(record.ui)
    if (item && typeof item === 'object') {
      const inner = (item as Record<string, any>).payload
      if (inner && inner !== payload && typeof inner.ui === 'string') candidates.push(inner.ui)
    }
    for (const raw of candidates) {
      try {
        const parsed = JSON.parse(String(raw))
        if (parsed && typeof parsed === 'object' && parsed.type === 'artifact') return normalizeDirective(parsed)
      } catch { /* not JSON: ignore */ }
    }
  } catch { /* malformed payload: ignore */ }
  return null
}

/** Collect artifact directives from all completed tool items of assistant messages (live + history). */
export function collectArtifactDirectives(messages: any[]): ArtifactDirectiveView[] {
  const out: ArtifactDirectiveView[] = []
  for (const msg of messages || []) {
    if (!msg || msg.role !== 'assistant') continue
    let store: ReturnType<typeof ensureMessageExecutionV3>
    try { store = ensureMessageExecutionV3(msg) } catch { continue }
    const state = store.state
    for (const id of state.order || []) {
      const item = state.items?.[id]
      if (!item || item.kind !== 'tool' || item.status !== 'completed') continue
      const directive = readArtifactDirective(item.payload, item)
      if (directive) out.push(directive)
    }
  }
  return out
}

/** Highest directive version per artifactId. */
export function latestDirectiveVersions(list: ArtifactDirectiveView[]): Record<string, number> {
  const out: Record<string, number> = {}
  for (const item of list) {
    if (!item || !item.artifactId) continue
    const current = out[item.artifactId] || 0
    if (item.version > current) out[item.artifactId] = item.version
  }
  return out
}

/** Test-only helper: clear the registry. */
export function resetArtifactStore(): void {
  for (const key of Object.keys(artifactMetaMap)) delete artifactMetaMap[key]
  artifactOpenRequest.value = null
  openSeq = 0
}
