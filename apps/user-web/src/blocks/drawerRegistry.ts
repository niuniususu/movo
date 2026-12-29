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
  /** Block type that owns this drawer (`config-drawer` / `itinerary-plan`). */
  blockType?: string
  /** Short entry label shown in the top-right trigger / dropdown. */
  label?: string
  /** Optional secondary line (block title) shown in the dropdown. */
  hint?: string
  /** Human state label (待配置 / 待确认 / 已提交 …). */
  stateLabel?: string
}

export type DrawerScope = string

/** scope → (blockId → candidate). Reactive so computed properties update. */
const scopes = reactive(new Map<string, Map<string, DrawerCandidate>>())

/**
 * scope → explicit "open this drawer" request. A card click writes a new nonce so
 * the same block can be re-opened after its drawer was closed. Reactive so
 * computed properties (active drawer id, open request prop) update.
 */
const openRequests = reactive(new Map<string, { blockId: string; nonce: number }>())
let openNonce = 0

/**
 * scope → ordered list of ChatBlocks surface tokens that currently qualify to
 * render the top-right trigger + drawer panel. Several ChatBlocks instances may
 * briefly claim the same scope (for example while blocks move between messages
 * or two panes share a session); only the first token in the list may render,
 * so the conversation can never show two trigger pills or two stacked drawers.
 */
const surfaceClaims = reactive(new Map<string, string[]>())
let surfaceTokenSeq = 0

export function createDrawerSurfaceToken(): string {
  surfaceTokenSeq += 1
  return `ds-${surfaceTokenSeq}`
}

/** Register a ChatBlocks instance as a trigger/drawer renderer for `scope`. */
export function claimDrawerSurface(scope: DrawerScope, token: string): () => void {
  const key = scopeKey(scope)
  let list = surfaceClaims.get(key)
  if (!list) {
    list = reactive<string[]>([])
    surfaceClaims.set(key, list)
  }
  if (!list.includes(token)) list.push(token)
  return () => {
    const current = surfaceClaims.get(key)
    if (!current) return
    const index = current.indexOf(token)
    if (index >= 0) current.splice(index, 1)
    if (current.length === 0) surfaceClaims.delete(key)
  }
}

/** The single ChatBlocks instance allowed to render the trigger/drawer for `scope`. */
export function drawerSurfaceOwner(scope: DrawerScope): string {
  const list = surfaceClaims.get(scopeKey(scope))
  return list && list.length ? list[0] : ''
}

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
    blockType: typeof candidate.blockType === 'string' ? candidate.blockType : '',
    label: typeof candidate.label === 'string' ? candidate.label : '',
    hint: typeof candidate.hint === 'string' ? candidate.hint : '',
    stateLabel: typeof candidate.stateLabel === 'string' ? candidate.stateLabel : '',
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

/**
 * Record an explicit request to open one drawer block. Each call bumps a global
 * monotonic nonce, so clicking the same card again always produces a new value
 * and the drawer's watcher fires even if the previous request was for that block.
 */
export function requestOpenDrawer(scope: DrawerScope, blockId: string): void {
  const key = scopeKey(scope)
  const id = typeof blockId === 'string' ? blockId.trim() : ''
  if (!id) return
  openNonce += 1
  openRequests.set(key, { blockId: id, nonce: openNonce })
}

/**
 * Clear the explicit open request for a scope. When `blockId` is supplied the
 * request is only cleared if it still points at that block (closing a drawer
 * that was opened by another block must not drop a newer request).
 */
export function clearOpenDrawerRequest(scope: DrawerScope, blockId?: string): void {
  const key = scopeKey(scope)
  const req = openRequests.get(key)
  if (!req) return
  if (typeof blockId === 'string' && blockId && req.blockId !== blockId) return
  openRequests.delete(key)
}

/** Nonce of the explicit open request for `blockId` in this scope (0 when none). */
export function openDrawerRequest(scope: DrawerScope, blockId: string): number {
  const req = openRequests.get(scopeKey(scope))
  if (!req || req.blockId !== blockId) return 0
  return req.nonce
}

/** Block id explicitly requested to open in this scope, or '' when none. */
export function requestedDrawerIdForScope(scope: DrawerScope): string {
  const req = openRequests.get(scopeKey(scope))
  return req ? req.blockId : ''
}

/**
 * Remove one block candidate from a scope (e.g. ChatBlocks unmount). Also drops
 * an explicit open request that pointed at the removed block, so the active
 * drawer can never stick on a block that no longer exists.
 */
export function withdrawDrawerCandidate(scope: DrawerScope, blockId: string): void {
  const key = scopeKey(scope)
  const bucket = scopes.get(key)
  if (bucket) {
    bucket.delete(blockId)
    if (bucket.size === 0) scopes.delete(key)
  }
  const req = openRequests.get(key)
  if (req && req.blockId === blockId) openRequests.delete(key)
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

/** Test-only helper: drop every published candidate and pending open request. */
export function clearDrawerCandidates(): void {
  scopes.clear()
  openRequests.clear()
  surfaceClaims.clear()
}

/**
 * All drawer candidates of a scope, newest first (updatedAt desc, seq desc, then
 * blockId asc for a stable order). Used by the top-right trigger: one candidate
 * renders the classic pill, several render a dropdown of every drawer block in
 * the conversation. Test-only explicit candidates are not supported here.
 */
export function drawerCandidatesForScope(scope: DrawerScope): DrawerCandidate[] {
  const bucket = scopes.get(scopeKey(scope))
  if (!bucket) return []
  return Array.from(bucket.values()).slice().sort((a, b) => {
    const ta = timeOf(a.updatedAt)
    const tb = timeOf(b.updatedAt)
    if (ta !== tb) return tb - ta
    const sa = seqOf(a.seq)
    const sb = seqOf(b.seq)
    if (sa !== sb) return sb - sa
    return a.blockId < b.blockId ? -1 : a.blockId > b.blockId ? 1 : 0
  })
}
