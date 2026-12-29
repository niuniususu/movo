/**
 * Cross-message block refresh signals.
 *
 * A conversational edit (`business_pack_update_block`) can change a block that
 * belongs to an EARLIER assistant message — for example a submitted
 * config-drawer or itinerary-plan returns to `pending` (未提交) with new
 * values, and the linked configuration block is updated too. Every ChatBlocks
 * instance owns one message, so a conversation-level tick tells all instances
 * to re-fetch their blocks when a turn ends (or when a live poll detects a
 * change). `notifyBlockChanged` gives block-scoped readers such as the
 * `[块提交]` receipt card a signal to reload the envelope they render.
 *
 * Pure Vue reactivity, no DOM access — safe to import from tests.
 */
import { reactive } from 'vue'

const conversationTicks = reactive<Record<string, number>>({})
const blockTicks = reactive<Record<string, number>>({})

function keyOf(value: unknown): string {
  return typeof value === 'string' ? value.trim() : ''
}

/** Monotonic tick for one conversation; changes whenever its blocks may have changed. */
export function conversationBlocksTick(sessionId: unknown): number {
  const key = keyOf(sessionId)
  return key ? (conversationTicks[key] || 0) : 0
}

/** Ask every block host of the conversation to re-fetch its blocks once. */
export function requestConversationBlocksRefresh(sessionId: unknown): void {
  const key = keyOf(sessionId)
  if (!key) return
  conversationTicks[key] = (conversationTicks[key] || 0) + 1
}

/** Monotonic tick for one block; changes whenever a host stored a newer envelope. */
export function blockChangeTick(blockId: unknown): number {
  const key = keyOf(blockId)
  return key ? (blockTicks[key] || 0) : 0
}

/** Tell block-scoped readers (submission receipt, etc.) that the envelope changed. */
export function notifyBlockChanged(blockId: unknown): void {
  const key = keyOf(blockId)
  if (!key) return
  blockTicks[key] = (blockTicks[key] || 0) + 1
}

/** Test helper: drop every recorded tick. */
export function resetBlockRefreshBus(): void {
  for (const key of Object.keys(conversationTicks)) delete conversationTicks[key]
  for (const key of Object.keys(blockTicks)) delete blockTicks[key]
}
