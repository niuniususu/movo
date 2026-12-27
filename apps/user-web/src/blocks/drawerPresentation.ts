/**
 * Pure presentation helpers for drawer-type blocks (`config-drawer` + `itinerary-plan`).
 *
 * ChatBlocks publishes one DrawerCandidate per drawer block; the top-right trigger
 * shows a single pill when a conversation has one drawer and a dropdown when it has
 * several. Both labels and state copy live here so they can be tested without Vue.
 */

export const DRAWER_BLOCK_TYPES = ['config-drawer', 'itinerary-plan'] as const

export function isDrawerBlockType(type: unknown): boolean {
  return type === 'config-drawer' || type === 'itinerary-plan'
}

export interface DrawerTriggerInfo {
  blockId: string
  blockType: string
  label: string
  hint: string
  state: string
  stateLabel: string
}

type AnyRecord = Record<string, any>

function rec(value: unknown): AnyRecord {
  return value && typeof value === 'object' && !Array.isArray(value) ? (value as AnyRecord) : {}
}

function text(value: unknown): string {
  return typeof value === 'string' ? value.trim() : ''
}

const CONFIG_STATE_LABELS: Record<string, string> = {
  pending: '待配置', submitted: '已提交', running: '生成中', done: '已完成',
  failed: '失败', expired: '已过期', cancelled: '已取消', error: '出错',
}

const PLAN_STATE_LABELS: Record<string, string> = {
  pending: '待确认', running: '处理中', done: '已完成', failed: '失败',
  expired: '已过期', cancelled: '已取消', error: '出错',
}

/** Raw state used for colour coding (`pending` when the block state is empty). */
export function drawerStateKey(state: unknown): string {
  const value = text(state)
  return value || 'pending'
}

/**
 * Build the trigger/dropdown entry for a drawer block, or null when the type is
 * not drawer-capable. Tolerates missing meta/payload/response.
 */
export function drawerTriggerView(block: unknown): DrawerTriggerInfo | null {
  const b = rec(block)
  const type = text(b.type)
  if (!isDrawerBlockType(type)) return null
  const blockId = text(b.id)
  if (!blockId) return null
  const meta = rec(b.meta)
  const payload = rec(b.payload)
  const response = rec(b.response)
  const state = drawerStateKey(b.state)
  const actionKey = text(response.actionKey)

  if (type === 'config-drawer') {
    const label = text(payload.entryLabel) || text(meta.title) || '配置'
    const title = text(meta.title)
    const hint = title && title !== label ? title : text(meta.subtitle)
    return {
      blockId,
      blockType: type,
      label,
      hint,
      state,
      stateLabel: CONFIG_STATE_LABELS[state] || state,
    }
  }

  const label = '行程规划'
  const planTitle = text(payload.title) || text(rec(payload.plan).title)
  const hint = text(meta.title) || text(meta.subtitle) || planTitle
  let stateLabel = PLAN_STATE_LABELS[state] || state
  if (state === 'submitted') stateLabel = actionKey === 'revise' ? '已提意见' : '已确认'
  return { blockId, blockType: type, label, hint, state, stateLabel }
}
