/**
 * MOVO conversation-card collector.
 *
 * ONE pass over the assistant turn's execution state (`state.order`) that
 * turns every completed tool item into ordered message cards. Standard blocks,
 * A2UI surfaces, custom HTML components, inline interaction pages and legacy
 * artifact cards all come out of this single function so that ordering,
 * dedupe and "what counts as a completed directive" follow the same rules.
 *
 * Pure (no Vue imports) so it can be unit-tested under node.
 */
import {
  isCustomComponentDirective,
  normalizeUiRun,
  readUiDirective,
  type MovoUiDirective,
  type MovoUiRun,
} from '../components/interaction/movoUi'
import { extractA2uiFromToolPayload } from '../components/a2ui/extract'
import type { A2uiPayload } from '../components/a2ui/types'

export type MessageCardSource = 'block' | 'a2ui' | 'component' | 'interaction' | 'artifact'

export interface BlockCardRef {
  source: 'block'
  key: string
  /** Position in the message order (0-based). */
  order: number
  blockId: string
  blockType: string
  seq?: number
  state?: string
}

export interface A2uiCardRef {
  source: 'a2ui'
  key: string
  order: number
  payload: A2uiPayload
}

export interface ComponentCardRef {
  source: 'component'
  key: string
  order: number
  componentId: string
  title: string
  dataRef?: string
  data?: any
  run: MovoUiRun | null
}

export interface InteractionCardRef {
  source: 'interaction'
  key: string
  order: number
  interactionId: string
  pageId?: string
  run: MovoUiRun | null
}

export interface ArtifactCardRef {
  source: 'artifact'
  key: string
  order: number
  artifactId: string
  title: string
  version: number
  author: string
  kind: string
  summary: string
  run: MovoUiRun | null
}

export type MessageCard =
  | BlockCardRef
  | A2uiCardRef
  | ComponentCardRef
  | InteractionCardRef
  | ArtifactCardRef

interface StateLike {
  order?: unknown
  items?: Record<string, any>
}

function cleanText(value: unknown): string {
  return typeof value === 'string' ? value.trim() : ''
}

function normalizeArtifact(raw: MovoUiDirective): Omit<ArtifactCardRef, 'source' | 'key' | 'order' | 'run'> | null {
  const artifactId = cleanText(raw.artifactId)
  if (!artifactId) return null
  const parsedVersion = Number(raw.version ?? 0)
  const data = raw.data && typeof raw.data === 'object' ? raw.data : {}
  return {
    artifactId,
    title: cleanText(raw.title) || '路书',
    version: Number.isFinite(parsedVersion) && parsedVersion > 0 ? parsedVersion : 0,
    kind: cleanText(raw.kind) || 'html',
    author: cleanText(raw.author) || 'agent',
    summary: cleanText(raw.summary) || cleanText(raw.latestSummary) || cleanText(data.summary) || '',
  }
}

/**
 * Collect every conversation card of one assistant message in execution order.
 *
 * - Standard blocks: completed tool directives `type === 'block'` plus
 *   `payload.uiBlocks[]` extras, deduped by blockId (first occurrence wins).
 * - A2UI: successful `a2ui` tool calls, folded from their own arguments. The
 *   payload key (call id / item id) is the dedupe key.
 * - Custom HTML components: `custom.*` directives carrying a componentId,
 *   deduped by `componentId:dataRef` (or the originating item id).
 * - Inline interaction pages: `open_form` directives with an interactionId,
 *   deduped by interactionId.
 * - Legacy artifact directives: deduped by artifactId keeping the highest
 *   version (stable at the first position, like the previous artifact store).
 */
export function collectMessageCards(state: StateLike | null | undefined): MessageCard[] {
  const cards: MessageCard[] = []
  if (!state || !Array.isArray(state.order) || !state.items) return cards
  const seenBlocks = new Set<string>()
  const seenA2ui = new Set<string>()
  const seenComponents = new Set<string>()
  const seenInteractions = new Set<string>()
  const artifactIndex = new Map<string, number>()

  const pushBlock = (candidate: any, itemId: string): void => {
    if (!candidate || typeof candidate !== 'object' || candidate.type !== 'block') return
    const blockId = typeof candidate.blockId === 'string' ? candidate.blockId.trim() : ''
    if (!blockId || seenBlocks.has(blockId)) return
    seenBlocks.add(blockId)
    cards.push({
      source: 'block',
      key: `block:${blockId}`,
      order: cards.length,
      blockId,
      blockType: typeof candidate.blockType === 'string' ? candidate.blockType : '',
      ...(typeof candidate.seq === 'number' ? { seq: candidate.seq } : {}),
      ...(typeof candidate.state === 'string' ? { state: candidate.state } : {}),
    })
  }

  for (const itemId of state.order) {
    const item = state.items[itemId]
    if (!item || item.kind !== 'tool' || item.status !== 'completed') continue
    const payload = item.payload

    let directive: MovoUiDirective | null = null
    try {
      directive = readUiDirective(payload, item)
    } catch {
      directive = null
    }

    if (directive) {
      if (directive.type === 'block') pushBlock(directive, itemId)
      else if (directive.type === 'open_form') {
        const interactionId = directive.interactionId ? String(directive.interactionId) : ''
        if (interactionId && !seenInteractions.has(interactionId)) {
          seenInteractions.add(interactionId)
          cards.push({
            source: 'interaction',
            key: `${itemId}:${interactionId}`,
            order: cards.length,
            interactionId,
            ...(directive.pageId ? { pageId: String(directive.pageId) } : {}),
            run: normalizeUiRun(directive.run),
          })
        }
      } else if (isCustomComponentDirective(directive)) {
        const componentId = String(directive.componentId).trim()
        // New server snapshots: the directive also carries the `component` block
        // id. Render the block (platform shell + replayable state) and skip the
        // legacy component card. Historic directives without blockId keep the
        // legacy renderer.
        const persistedBlockId = typeof directive.blockId === 'string' ? directive.blockId.trim() : ''
        if (persistedBlockId) {
          pushBlock({
            type: 'block',
            blockId: persistedBlockId,
            blockType: typeof directive.blockType === 'string' ? directive.blockType : 'component',
            ...(typeof directive.seq === 'number' ? { seq: directive.seq } : {}),
            ...(typeof directive.state === 'string' ? { state: directive.state } : {}),
          }, itemId)
        }
        const dataRef = typeof directive.dataRef === 'string' && directive.dataRef ? directive.dataRef : undefined
        const dedupeKey = `${componentId}:${dataRef || itemId}`
        if (!persistedBlockId && componentId && !seenComponents.has(dedupeKey)) {
          seenComponents.add(dedupeKey)
          cards.push({
            source: 'component',
            key: `${itemId}:${componentId}`,
            order: cards.length,
            componentId,
            title: directive.title ? String(directive.title) : '',
            ...(dataRef ? { dataRef } : {}),
            ...(!dataRef && directive.data !== undefined ? { data: directive.data } : {}),
            run: normalizeUiRun(directive.run),
          })
        }
      } else if (directive.type === 'artifact') {
        const artifact = normalizeArtifact(directive)
        if (artifact) {
          const run = normalizeUiRun(directive.run)
          const index = artifactIndex.get(artifact.artifactId)
          if (index === undefined) {
            artifactIndex.set(artifact.artifactId, cards.length)
            cards.push({
              source: 'artifact',
              key: `${itemId}:${artifact.artifactId}`,
              order: cards.length,
              ...artifact,
              run,
            })
          } else {
            const existing = cards[index] as ArtifactCardRef
            // Same artifact reported more than once in one turn: keep the highest version.
            if (artifact.version >= existing.version) {
              cards[index] = { ...existing, ...artifact, key: existing.key, run: run || existing.run }
            }
          }
        }
      }
    }

    // v2 tool results may carry additional block directives in payload.uiBlocks[]
    // (e.g. bid_finish renders four review blocks alongside its artifact card).
    const rawExtras = payload && typeof payload === 'object' ? (payload as any).uiBlocks : null
    if (Array.isArray(rawExtras)) {
      for (const extra of rawExtras) pushBlock(extra, itemId)
    }

    // A2UI surfaces are produced by a successful `a2ui` tool call. New turns
    // persist them as a standard `a2ui` block (directive type=block above), so
    // the block is the single source of truth and the execution-state fold is
    // skipped. Historic messages without a block still use the legacy fold.
    const persistedA2ui = Boolean(directive && directive.type === 'block' && directive.blockType === 'a2ui')
    if (!persistedA2ui) {
      try {
        const a2ui = extractA2uiFromToolPayload(payload && typeof payload === 'object' ? payload : {}, item, itemId)
        if (a2ui && !seenA2ui.has(a2ui.key)) {
          seenA2ui.add(a2ui.key)
          cards.push({ source: 'a2ui', key: `a2ui:${a2ui.key}`, order: cards.length, payload: a2ui })
        }
      } catch {
        /* malformed A2UI payloads never break other cards */
      }
    }
  }

  return cards
}

/** Block directives only, in message order (used by the block runtime host). */
export function collectBlockRefs(state: StateLike | null | undefined): BlockCardRef[] {
  return collectMessageCards(state).filter((card): card is BlockCardRef => card.source === 'block')
}
