/**
 * Decides which conversation blocks ChatBlocks should hydrate from the block
 * list API when they are not referenced by a completed-tool directive.
 *
 * Long-running tools (image generation, the roadbook progress task card) write
 * their block to the store BEFORE the tool returns, and the roadbook progress
 * card is not part of any directive at all. Hydrating by message id keeps such
 * cards visible after the turn ends, a reply is sent or the page is reloaded.
 */
import { isTerminalState } from './specs'
import { isRetiredBlockId } from './retiredBlocks'

export interface HydratableMessageBlock {
  id?: unknown
  type?: unknown
  state?: unknown
  messageId?: unknown
  createdAt?: unknown
  updatedAt?: unknown
}

export interface HydrationScope {
  /** Assistant message that owns this block host (may be empty on legacy hosts). */
  messageId?: string
  /** Block ids already carried by completed-tool directives of this message. */
  directiveIds: ReadonlySet<string>
  /**
   * Epoch ms when this ChatBlocks host mounted. A streaming assistant message
   * has no message id until the server answers with `X-Message-Id`; during
   * that short window only blocks born at/after this moment can belong to it.
   */
  hostStartedAt?: number
}

/** Browser/server clock skew allowance for the no-message-id window. */
export const HYDRATION_CLOCK_SKEW_MS = 2000

function blockBornAt(block: HydratableMessageBlock): number {
  const raw = block.createdAt !== undefined && block.createdAt !== null ? block.createdAt : block.updatedAt
  if (typeof raw !== 'string' || !raw.trim()) return NaN
  return Date.parse(raw)
}

export function shouldHydrateMessageBlock(
  block: HydratableMessageBlock | null | undefined,
  scope: HydrationScope,
): boolean {
  if (!block || typeof block !== 'object') return false
  const id = typeof block.id === 'string' ? block.id.trim() : ''
  if (!id) return false
  if (isRetiredBlockId(id)) return false
  if (scope.directiveIds.has(id)) return false
  const mid = String(scope.messageId || '').trim()
  if (mid) return String(block.messageId || '') === mid
  // No message id yet (the assistant message is still streaming, before the
  // server assigned one). A conversation can still carry non-terminal blocks
  // from an EARLIER interrupted turn, so "non-terminal" alone is not safe:
  // only a block born with this very turn may be attached. Fail closed when
  // either timestamp is unavailable.
  if (isTerminalState(String(block.state || ''))) return false
  const startedAt = Number(scope.hostStartedAt)
  if (!Number.isFinite(startedAt) || startedAt <= 0) return false
  const bornAt = blockBornAt(block)
  if (!Number.isFinite(bornAt)) return false
  return bornAt >= startedAt - HYDRATION_CLOCK_SKEW_MS
}
