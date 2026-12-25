/**
 * Extract A2UI surfaces from an assistant turn's V3 execution store.
 *
 * Sources, in order of preference (the plugin persists the same messages in
 * both places):
 *  1. `payload.args.messages` of a successful `a2ui` tool item — the raw
 *     payload the model submitted (already accepted by the plugin validator).
 *  2. `payload.result.data.meta.presentationMeta.messages` (or any nested
 *     `meta` / `presentationMeta` object carrying `messages` or `surfaces`) —
 *     used when `args` is missing (e.g. a projection that only forwards meta).
 *
 * Failed or still-running `a2ui` calls never render anything.
 */
import { cloneJson, isPlainObject, pointerSet } from './binding'
import { A2UI_DEFAULT_CATALOG, type A2uiComponentDef, type A2uiPayload, type A2uiSurfaceState } from './types'

interface ToolItemLike {
  id?: string
  kind?: string
  status?: string
  payload?: unknown
}

export interface A2uiSourceState {
  items: Record<string, ToolItemLike>
  order: string[]
}

function str(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

function parseMaybeJson(value: unknown): unknown {
  if (typeof value !== 'string') return value
  const text = value.trim()
  if (!text || (text[0] !== '{' && text[0] !== '[')) return value
  try {
    return JSON.parse(text)
  } catch {
    return value
  }
}

function normalizeComponents(raw: unknown): A2uiComponentDef[] {
  const out: A2uiComponentDef[] = []
  if (Array.isArray(raw)) {
    for (const entry of raw) {
      if (!isPlainObject(entry)) continue
      const id = str(entry.id)
      if (!id) continue
      out.push({ ...entry, id, component: str(entry.component) } as A2uiComponentDef)
    }
  } else if (isPlainObject(raw)) {
    for (const [key, entry] of Object.entries(raw)) {
      if (!isPlainObject(entry)) continue
      const id = str(entry.id) || key
      out.push({ ...entry, id, component: str(entry.component) } as A2uiComponentDef)
    }
  }
  return out
}

/**
 * Fold A2UI messages (`createSurface` / `updateComponents` /
 * `updateDataModel` / `deleteSurface`) into surfaces, mirroring the plugin's
 * `applyMessageBatch`. Unknown or malformed messages are skipped.
 */
export function foldA2uiMessages(messages: unknown): A2uiSurfaceState[] {
  const surfaces = new Map<string, A2uiSurfaceState>()
  if (!Array.isArray(messages)) return []
  for (const raw of messages) {
    const message = parseMaybeJson(raw)
    if (!isPlainObject(message)) continue
    const create = isPlainObject(message.createSurface) ? message.createSurface : undefined
    if (create) {
      const surfaceId = str(create.surfaceId)
      if (!surfaceId) continue
      const components: Record<string, A2uiComponentDef> = {}
      const order: string[] = []
      for (const def of normalizeComponents(create.components)) {
        if (!(def.id in components)) order.push(def.id)
        components[def.id] = def
      }
      surfaces.set(surfaceId, {
        surfaceId,
        catalogId: str(create.catalogId) || A2UI_DEFAULT_CATALOG,
        components,
        order,
        dataModel: 'dataModel' in create ? cloneJson(create.dataModel) : {},
        sendDataModel: create.sendDataModel === true,
      })
      continue
    }
    const update = isPlainObject(message.updateComponents) ? message.updateComponents : undefined
    if (update) {
      const surfaceId = str(update.surfaceId)
      const surface = surfaceId ? surfaces.get(surfaceId) : undefined
      if (!surface) continue
      for (const def of normalizeComponents(update.components)) {
        if (!(def.id in surface.components)) surface.order.push(def.id)
        surface.components[def.id] = def
      }
      continue
    }
    const data = isPlainObject(message.updateDataModel) ? message.updateDataModel : undefined
    if (data) {
      const surface = surfaces.get(str(data.surfaceId))
      if (!surface) continue
      const pointer = typeof data.path === 'string' ? data.path : '/'
      if (pointer === '' || pointer === '/') {
        surface.dataModel = cloneJson('value' in data ? data.value : {})
      } else {
        const next = pointerSet(surface.dataModel, pointer, 'value' in data ? data.value : null)
        if (next !== surface.dataModel) surface.dataModel = next
      }
      continue
    }
    const remove = isPlainObject(message.deleteSurface) ? message.deleteSurface : undefined
    if (remove) {
      const surfaceId = str(remove.surfaceId)
      if (surfaceId) surfaces.delete(surfaceId)
    }
  }
  return [...surfaces.values()]
}

function metaCandidates(payload: Record<string, unknown>): unknown[] {
  const result = parseMaybeJson(payload.result)
  const data = parseMaybeJson(payload.data)
  const list: unknown[] = [
    payload.meta,
    payload.presentationMeta,
    isPlainObject(payload.meta) ? payload.meta.presentationMeta : undefined,
  ]
  if (isPlainObject(result)) {
    const rdata = parseMaybeJson(result.data)
    list.push(result.meta, result.presentationMeta, result.data, result.dataExport)
    if (isPlainObject(rdata)) {
      list.push(rdata.meta, rdata.presentationMeta, rdata.data, rdata)
      if (isPlainObject(rdata.meta)) list.push(rdata.meta.presentationMeta)
    }
    if (isPlainObject(result.meta)) list.push(result.meta.presentationMeta)
  }
  if (isPlainObject(data)) {
    list.push(data.meta, data.presentationMeta, data)
    if (isPlainObject(data.meta)) list.push(data.meta.presentationMeta)
  }
  return list.map((entry) => parseMaybeJson(entry))
}

function looksLikePresentationMeta(value: unknown): value is Record<string, unknown> {
  if (!isPlainObject(value)) return false
  const kind = str(value.kind)
  if (kind && kind !== 'a2ui') return false
  return Array.isArray(value.messages) || Array.isArray(value.surfaces) || kind === 'a2ui'
}

function findPresentationMeta(payload: Record<string, unknown>): Record<string, unknown> | undefined {
  for (const candidate of metaCandidates(payload)) {
    if (looksLikePresentationMeta(candidate)) return candidate
  }
  return undefined
}

function hasFullComponents(value: unknown): boolean {
  if (!isPlainObject(value)) return false
  const components = value.components
  if (Array.isArray(components)) return components.length > 0
  return isPlainObject(components) && Object.keys(components).length > 0
}

/**
 * Extract one renderable payload from an `a2ui` tool item. Returns null when
 * the call did not succeed or carries no full component definitions.
 */
export function extractA2uiFromToolPayload(
  payload: Record<string, unknown>,
  item?: ToolItemLike,
  fallbackKey = 'a2ui',
): A2uiPayload | null {
  if (!isPlainObject(payload)) return null
  const name = str(payload.name) || str(payload.toolName)
  if (name !== 'a2ui' && !name.endsWith('.a2ui') && !name.endsWith('/a2ui')) return null
  const ok = payload.ok === true
    || (payload.ok === undefined && (item?.status === 'completed' || payload.status === 'completed') && !payload.error)
  if (!ok) return null

  const argsRaw = parseMaybeJson(payload.args)
  const args: Record<string, unknown> = isPlainObject(argsRaw) ? argsRaw : {}
  const meta = findPresentationMeta(payload)

  const argsMessages = Array.isArray(args.messages) ? args.messages : []
  const metaMessages = Array.isArray(meta?.messages) ? meta.messages : []
  let messages: unknown[] = []
  let source: 'args' | 'meta' = 'args'
  if (argsMessages.length > 0) {
    messages = argsMessages
    source = 'args'
  } else if (metaMessages.length > 0) {
    messages = metaMessages
    source = 'meta'
  }

  let surfaces = messages.length > 0 ? foldA2uiMessages(messages) : []
  if (surfaces.length === 0) {
    // Last resort: `surfaces` entries that already carry full component definitions.
    const argsSurfaces = Array.isArray(args.surfaces) ? args.surfaces : []
    const metaSurfaces = Array.isArray(meta?.surfaces) ? meta.surfaces : []
    const direct = argsSurfaces.some(hasFullComponents) ? argsSurfaces : metaSurfaces.filter(hasFullComponents)
    if (direct.length > 0) {
      surfaces = foldA2uiMessages(direct.map((entry) => ({ createSurface: entry })))
      if (surfaces.length > 0) source = argsSurfaces.some(hasFullComponents) ? 'args' : 'meta'
    }
  }
  if (surfaces.length === 0) return null

  const title = str(args.title) || str(meta?.title)
  const presentationRaw = str(args.presentation) || str(meta?.presentation)
  const warnings = Array.isArray(meta?.warnings) ? meta.warnings.filter((entry): entry is string => typeof entry === 'string') : []
  return {
    key: str(payload.callId) || item?.id || fallbackKey,
    title,
    presentation: presentationRaw === 'compact' ? 'compact' : 'card',
    surfaces,
    warnings,
    source,
    toolName: name,
  }
}

/** Extract every renderable A2UI payload of an assistant turn, in store order. */
export function extractA2uiPayloads(state: A2uiSourceState | null | undefined): A2uiPayload[] {
  if (!state || !isPlainObject(state.items) || !Array.isArray(state.order)) return []
  const out: A2uiPayload[] = []
  for (const id of state.order) {
    const item = state.items[id]
    if (!item || !isPlainObject(item)) continue
    const payload = parseMaybeJson(item.payload)
    if (!isPlainObject(payload)) continue
    if (item.kind && item.kind !== 'tool') continue
    const extracted = extractA2uiFromToolPayload(payload, item, id)
    if (extracted) out.push(extracted)
  }
  return out
}
