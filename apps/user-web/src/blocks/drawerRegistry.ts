/**
 * Global reactive registry of `config-drawer` block candidates, grouped by scope
 * (sessionId || ''). Every ChatBlocks instance publishes the config-drawer blocks
 * it owns; the single active candidate per scope (newest updatedAt, then seq)
 * renders the top-right trigger + drawer.
 *
 * Pure TypeScript + Vue reactivity only (no third-party deps) so it is testable
 * in node without mounting components.
 */
import { reactive } from 'vue'

export interface DrawerCandidate {
  blockId: string
  /** Session scope; missing/empty means the default (new-session) scope. */
  sessionId?: string
  /** Date.parse(block.updatedAt) or 0 when missing/invalid. */
  updatedAt?: number
  seq?: number
  state?: string
}

export type DrawerScope = string

/** scope → (blockId → candidate). Reactive so computed properties update. */
const scopes = reactive(new Map<string, Map<string, DrawerCandidate>>())

function scopeKey(scope: unknown): DrawerScope {
  return typeof scope === 'string' ? scope : ''
}

function timeOf(value: unknown): number {
  const n = typeof value === 'number' ? value : Number(value)
  return Number.isFinite(n) ? n : 0
}

function seqOf(value: unknown): number {
  const n = typeof value === 'number' ? value : Number(value)
  return Number.isFinite(n) ? n : -1
}

/** True when `a` should win over `b`: newer updatedAt, then larger seq. */
function outranks(a: DrawerCandidate, b: DrawerCandidate): boolean {
  const ta = timeOf(a.updatedAt)
  const tb = timeOf(b.updatedAt)
  if (ta !== tb) return ta > tb
  return seqOf(a.seq) > seqOf(b.seq)
}

function normalize(candidate: DrawerCandidate): DrawerCandidate {
  return {
    blockId: candidate.blockId,
    sessionId: scopeKey(candidate.sessionId),
    updatedAt: timeOf(candidate.updatedAt),
    seq: seqOf(candidate.seq),
    state: typeof candidate.state === 'string' ? candidate.state : '',
  }
}

/** Publish (or refresh) one candidate under its scope. Same blockId replaces in place. */
export function publishDrawerCandidate(candidate: DrawerCandidate | null | undefined): void {
  if (!candidate || typeof candidate.blockId !== 'string' || !candidate.blockId) return
  const scope = scopeKey(candidate.sessionId)
  let bucket = scopes.get(scope)
  if (!bucket) {
    bucket = reactive(new Map<string, DrawerCandidate>())
    scopes.set(scope, bucket)
  }
  bucket.set(candidate.blockId, normalize(candidate))
}

/** Remove one block candidate from a scope (e.g. ChatBlocks unmount). */
export function withdrawDrawerCandidate(scope: DrawerScope, blockId: string): void {
  const key = scopeKey(scope)
  const bucket = scopes.get(key)
  if (!bucket) return
  bucket.delete(blockId)
  if (bucket.size === 0) scopes.delete(key)
}

/**
 * Id of the active drawer block for a scope, or '' when there is none.
 * When `candidates` is supplied the registry is ignored and the winner is
 * computed from that list (filtered to the same scope) — handy for pure tests.
 */
export function activeDrawerIdForScope(scope: DrawerScope, candidates?: DrawerCandidate[]): string {
  const key = scopeKey(scope)
  let pool: DrawerCandidate[]
  if (Array.isArray(candidates)) {
    pool = candidates.filter((c) => !!c && typeof c.blockId === 'string' && c.blockId !== '' && scopeKey(c.sessionId) === key)
  } else {
    const bucket = scopes.get(key)
    pool = bucket ? Array.from(bucket.values()) : []
  }
  let best: DrawerCandidate | null = null
  for (const c of pool) {
    if (!best || outranks(c, best)) best = c
  }
  return best ? best.blockId : ''
}

/** Test-only helper: drop every published candidate. */
export function clearDrawerCandidates(): void {
  scopes.clear()
}
