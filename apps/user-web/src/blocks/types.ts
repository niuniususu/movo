/**
 * MOVO unified business block protocol (v1).
 * AI fills data + copy (meta / payload / actions); the platform owns the shell,
 * state machine and interaction. See docs/business-agent-block-protocol.md.
 */

export type BlockFamily = 'content' | 'interaction' | 'task' | 'artifact' | 'action' | 'system'

/** Shared state vocabulary. Renderers map unknown values to a neutral badge. */
export type BlockState =
  | 'idle' | 'pending' | 'queued' | 'running' | 'done' | 'submitted'
  | 'partial' | 'failed' | 'cancelled' | 'expired' | 'error'
  | 'draft' | 'saved' | 'exporting' | 'exported' | 'open' | 'resolved' | 'active'

export type BlockTone = 'neutral' | 'info' | 'positive' | 'warning' | 'critical'

export interface BlockMeta {
  title?: string
  subtitle?: string
  icon?: string
  tone?: BlockTone
}

export type BlockActionKind =
  | 'send_prompt' | 'open_artifact' | 'open_url' | 'open_panel'
  | 'copy' | 'export_artifact' | 'dismiss' | 'component_event'

export interface BlockPanel {
  kind: 'form' | 'confirm' | 'choice' | 'result' | 'wizard'
  title?: string
  subtitle?: string
  payload: Record<string, any>
}

export interface BlockAction {
  key: string
  label: string
  style?: 'primary' | 'default' | 'danger'
  kind: BlockActionKind
  /** send_prompt */
  prompt?: string
  /** open_artifact / export_artifact */
  artifactId?: string
  version?: number
  format?: string
  /** open_url */
  url?: string
  /** copy */
  text?: string
  /** open_panel */
  panel?: BlockPanel
}

export interface BlockResponse {
  actionKey: string
  values?: Record<string, any>
  submittedAt?: string
}

export interface BlockEnvelope {
  v?: number
  id: string
  type: string
  family?: BlockFamily
  meta: BlockMeta
  state?: BlockState | string
  payload: Record<string, any>
  actions?: BlockAction[]
  /** Server-recorded interaction response (present after state=submitted). */
  response?: BlockResponse
  /** Values edited from chat that wait for the user to confirm again (block reset to pending). */
  draftValues?: Record<string, any>
  seq?: number
  version?: number
  updatedAt?: string
  createdAt?: string
  conversationId?: string
  /** Assistant message that produced (or most recently updated) this block. */
  messageId?: string
  /** Soft-retired block (feature switched off): never listed or rendered as a card. */
  hidden?: boolean
}

export interface BlockActionContext {
  block: BlockEnvelope
  action?: BlockAction
  values?: Record<string, any>
}

/** Response emitted by an interaction block (confirm/choice/form/...). */
export interface BlockSubmit {
  actionKey: string
  values?: Record<string, any>
  /** Optional follow-up prompt to send to the Agent after the response is recorded. */
  prompt?: string
}
