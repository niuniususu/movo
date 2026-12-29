/**
 * Live process-card visibility rules for ChatBlocks.
 *
 * A long-running tool (image / poster generation, roadbook task, …) writes a
 * `running` block before it returns. The SAME block id is updated in place when
 * the work settles (`done` / `failed`), and the same renderer swaps its progress
 * bar for the result (image / receipt / error). While the assistant message is
 * still streaming, settled cards normally wait until the text finishes — but a
 * process card that is ALREADY on screen must not disappear and reappear: it
 * stays mounted and transitions in place from progress to result.
 *
 * Pure helpers only — no Vue imports, safe to unit test with Node.
 */

export const PROCESS_BLOCK_STATES: ReadonlySet<string> = new Set(['running', 'queued', 'exporting'])

export function isProcessBlockState(state: unknown): boolean {
  return typeof state === 'string' && PROCESS_BLOCK_STATES.has(state.trim().toLowerCase())
}

export interface LiveCardState {
  id: string
  state?: unknown
}

/**
 * Ids of process cards already shown in this live message (sticky until the
 * message settles). `previous` is kept as-is: a card that was running once keeps
 * rendering through its terminal transition (done / failed / partial / …).
 */
export function nextStickyProcessIds(
  previous: ReadonlySet<string>,
  entries: readonly LiveCardState[],
  live: boolean,
): Set<string> {
  if (!live) return new Set()
  const next = new Set(previous)
  for (const entry of entries) {
    if (entry && typeof entry.id === 'string' && entry.id && isProcessBlockState(entry.state)) next.add(entry.id)
  }
  return next
}

/**
 * Entries ChatBlocks may render while the message is still live:
 * running/queued/exporting process cards, plus any process card already shown
 * in this message that has just settled (running → done/failed).
 */
export function liveRenderedEntries<T>(
  entries: readonly T[],
  sticky: ReadonlySet<string>,
  read: (entry: T) => LiveCardState,
): T[] {
  return entries.filter(entry => {
    const card = read(entry)
    return isProcessBlockState(card.state) || sticky.has(card.id)
  })
}
