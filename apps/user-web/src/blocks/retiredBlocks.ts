/**
 * Card families that are retired for now.
 *
 * ChatBlocks hides these even when an older conversation still carries their
 * persisted directive, so switching a feature off does not require rewriting
 * message history. Keep the prefixes in sync with the block ids the backend
 * used to mint (see roadbook/booking.py: OPTIONS_PREFIX / RECEIPT_PREFIX).
 */
export const RETIRED_BLOCK_ID_PREFIXES: readonly string[] = ['roadbook_booking_']

/** True when the block belongs to a retired card family and must not render. */
export function isRetiredBlockId(id: unknown): boolean {
  const value = typeof id === 'string' ? id.trim() : ''
  if (!value) return false
  return RETIRED_BLOCK_ID_PREFIXES.some((prefix) => value.startsWith(prefix))
}
