/**
 * Shared reactive registry of server-side interaction records (T-0095 v2).
 *
 * `InteractionDrawerHost` (toolbar / manual drawer) and `InteractionInlineCard`
 * (in-conversation form) both read and write the same map, so a status change
 * made in one place (submit / cancel / expire / reopen) is reflected everywhere
 * without a page reload. The server record stays the source of truth.
 */
import { reactive } from 'vue'
import type { InteractionPublic } from '../../api/interactionPages'

export const interactionRecords = reactive<Record<string, InteractionPublic>>({})

/** Merge one server record into the shared map; a terminal state never regresses to pending. */
export function mergeInteractionRecord(item: InteractionPublic | null | undefined): void {
  if (!item || typeof item.id !== 'string' || !item.id) return
  const existing = interactionRecords[item.id]
  if (existing && existing.status !== 'pending' && item.status === 'pending') return
  interactionRecords[item.id] = { ...(existing || {}), ...item } as InteractionPublic
}

export function mergeInteractionRecords(items: InteractionPublic[] | null | undefined): void {
  for (const item of items || []) mergeInteractionRecord(item)
}

export function clearInteractionRecords(): void {
  for (const key of Object.keys(interactionRecords)) delete interactionRecords[key]
}
