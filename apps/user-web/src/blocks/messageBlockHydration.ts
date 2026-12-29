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
}

export interface HydrationScope {
  /** Assistant message that owns this block host (may be empty on legacy hosts). */
  messageId?: string
  /** Block ids already carried by completed-tool directives of this message. */
  directiveIds: ReadonlySet<string>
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
  // Without a message id the only safe signal is a non-terminal block: a
  // conversation runs one turn at a time, so it belongs to the running turn.
  return !isTerminalState(String(block.state || ''))
}
