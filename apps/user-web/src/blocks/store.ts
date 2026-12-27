/**
 * MOVO block store (protocol v1).
 *
 * The block envelope is replaced in place on upsert: a stale response (older
 * `seq`/`version`) never overwrites a newer one, and first-seen order is kept.
 * `createBlockStore` returns a plain reactive store backed by a Vue `reactive`
 * Map, usable from `ChatBlocks` (one store per message) and from pure tests.
 */
import { reactive } from 'vue'
import type { BlockEnvelope } from './types'

export interface BlockStoreState {
  /** id → latest accepted envelope. Vue reactive Map (insertion order = first seen). */
  blocks: Map<string, BlockEnvelope>
  /** First-seen id order. */
  order: string[]
  /** Locally dismissed block ids (dismiss action); never sent to the server. */
  hidden: Set<string>
}

export interface BlockStore {
  readonly state: BlockStoreState
  /** Upsert a block if it is newer than the stored one (or unknown). Returns true when stored. */
  upsert(block: unknown): boolean
  get(id: string): BlockEnvelope | undefined
  has(id: string): boolean
  /** Locally hide/show a block (dismiss). Hidden blocks stay in the store. */
  setLocalHidden(id: string, hidden?: boolean): void
  isLocalHidden(id: string): boolean
  /** Drop every block, order entry and local-hidden mark. */
  reset(): void
}

function asRecord(value: unknown): Record<string, any> | null {
  return value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, any> : null
}

function seqOf(block: Record<string, any>): number | null {
  const n = Number(block.seq)
  return block.seq !== undefined && block.seq !== null && Number.isFinite(n) ? n : null
}

function versionOf(block: Record<string, any>): number | null {
  const n = Number(block.version)
  return block.version !== undefined && block.version !== null && Number.isFinite(n) ? n : null
}

/**
 * True when `next` should replace `previous`.
 * - Higher `seq` wins; lower `seq` is stale and discarded.
 * - Same `seq`: higher `version` wins, lower is stale, equal only wins when content differs.
 * - Missing `seq`: compare `version` the same way; both missing → accept (content differs).
 */
export function isNewerBlock(next: unknown, previous: unknown): boolean {
  const a = asRecord(next)
  const b = asRecord(previous)
  if (!a) return false
  if (!b) return true
  const aSeq = seqOf(a)
  const bSeq = seqOf(b)
  if (aSeq !== null && bSeq !== null && aSeq !== bSeq) return aSeq > bSeq
  if (aSeq !== null && bSeq === null) return true
  if (aSeq === null && bSeq !== null) return false
  const aVer = versionOf(a)
  const bVer = versionOf(b)
  if (aVer !== null && bVer !== null && aVer !== bVer) return aVer > bVer
  if (aVer !== null && bVer === null) return true
  if (aVer === null && bVer !== null) return false
  return contentKey(a) !== contentKey(b)
}

function contentKey(block: Record<string, any>): string {
  try {
    return JSON.stringify(block)
  } catch {
    return String(block)
  }
}

function normalize(raw: unknown): BlockEnvelope | null {
  const record = asRecord(raw)
  if (!record) return null
  const id = typeof record.id === 'string' ? record.id.trim() : ''
  const type = typeof record.type === 'string' ? record.type.trim() : ''
  if (!id || !type) return null
  return {
    ...record,
    id,
    type,
    meta: asRecord(record.meta) || {},
    payload: asRecord(record.payload) || {},
  } as BlockEnvelope
}

export function createBlockStore(): BlockStore {
  const state = reactive<BlockStoreState>({
    blocks: new Map<string, BlockEnvelope>(),
    order: [],
    hidden: new Set<string>(),
  })

  function upsert(raw: unknown): boolean {
    const block = normalize(raw)
    if (!block) return false
    const previous = state.blocks.get(block.id)
    if (previous && !isNewerBlock(block, previous)) return false
    if (!previous) state.order.push(block.id)
    state.blocks.set(block.id, block)
    return true
  }

  function get(id: string): BlockEnvelope | undefined {
    return state.blocks.get(id)
  }

  function has(id: string): boolean {
    return state.blocks.has(id)
  }

  function setLocalHidden(id: string, hidden = true): void {
    if (!id) return
    if (hidden) state.hidden.add(id)
    else state.hidden.delete(id)
  }

  function isLocalHidden(id: string): boolean {
    return state.hidden.has(id)
  }

  function reset(): void {
    state.blocks.clear()
    state.order.splice(0, state.order.length)
    state.hidden.clear()
  }

  return { state, upsert, get, has, setLocalHidden, isLocalHidden, reset }
}
