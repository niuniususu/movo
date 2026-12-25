import { normalizeCardType, resolveCard } from './registry'
import type { CardBlock } from './types'

export const MAX_CARD_SOURCE_LENGTH = 48_000

/**
 * Parse the JSON body of a ```movo-card``` fence.
 * Returns null for malformed JSON, an unknown cardType or an invalid payload,
 * so callers can fall back to the plain code block without throwing.
 */
export function parseCardBlock(source: string): CardBlock | null {
  if (typeof source !== 'string' || !source.trim() || source.length > MAX_CARD_SOURCE_LENGTH) return null
  let raw: unknown
  try {
    raw = JSON.parse(source)
  } catch {
    return null
  }
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null
  const record = raw as Record<string, unknown>
  const cardType = normalizeCardType(record.cardType)
  if (!cardType) return null
  const definition = resolveCard(cardType)
  if (!definition) return null
  try {
    const parsed = definition.parse(record, { cardType, version: definition.version })
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return null
    return { ...(parsed as object), cardType, version: definition.version } as CardBlock
  } catch {
    return null
  }
}
