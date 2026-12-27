/**
 * MOVO block action bus (protocol v1).
 *
 * Components only emit `action(action)`; they never execute side effects.
 * The platform registers handlers per action `kind` (see ChatBlocks for the
 * default set: send_prompt / open_artifact / export_artifact / open_url /
 * copy / dismiss). Handlers run in registration order; the first one returning
 * `true` (or a truthy promise) marks the action handled. When no handler
 * claims it, the optional fallback runs.
 */
import type { BlockAction, BlockActionContext } from './types'

export type BlockActionHandler = (ctx: BlockActionContext) => boolean | void | Promise<boolean | void>

export type BlockActionFallback = (ctx: BlockActionContext) => boolean | void | Promise<boolean | void>

const handlersByKind = new Map<string, Set<BlockActionHandler>>()

/** Register a handler for an action kind. Returns an idempotent unsubscribe function. */
export function registerBlockActionHandler(kind: string, handler: BlockActionHandler): () => void {
  if (!kind || typeof handler !== 'function') return () => {}
  let set = handlersByKind.get(kind)
  if (!set) {
    set = new Set<BlockActionHandler>()
    handlersByKind.set(kind, set)
  }
  set.add(handler)
  let active = true
  return () => {
    if (!active) return
    active = false
    const current = handlersByKind.get(kind)
    if (!current) return
    current.delete(handler)
    if (current.size === 0) handlersByKind.delete(kind)
  }
}

/** Number of handlers currently registered for a kind (diagnostics/tests). */
export function blockActionHandlerCount(kind: string): number {
  return handlersByKind.get(kind)?.size || 0
}

/** Remove every registered handler (tests / teardown). */
export function clearBlockActionHandlers(): void {
  handlersByKind.clear()
}

/**
 * Dispatch a block action through the registered handlers, then the fallback.
 * Returns true when any handler (or the fallback) handled it.
 * A throwing handler is isolated: it is logged and the next handler still runs.
 */
export async function dispatchBlockAction(
  ctx: BlockActionContext,
  fallback?: BlockActionFallback,
): Promise<boolean> {
  const kind = ctx?.action?.kind
  if (typeof kind === 'string' && kind) {
    const set = handlersByKind.get(kind)
    if (set && set.size) {
      // Snapshot: handlers may unsubscribe while iterating.
      for (const handler of Array.from(set)) {
        try {
          const result = await handler(ctx)
          if (result === true) return true
        } catch (error) {
          try { console.warn('[movo-block] action handler failed', kind, error) } catch { /* ignore */ }
        }
      }
    }
  }
  if (typeof fallback === 'function') {
    try {
      const result = await fallback(ctx)
      if (result === true) return true
      return result === undefined ? true : Boolean(result)
    } catch (error) {
      try { console.warn('[movo-block] action fallback failed', kind, error) } catch { /* ignore */ }
    }
  }
  return false
}

/** Build the BlockActionContext for a dispatched action. */
export function blockActionContext(
  block: BlockActionContext['block'],
  action?: BlockAction,
  values?: Record<string, any>,
): BlockActionContext {
  return { block, action, values }
}
