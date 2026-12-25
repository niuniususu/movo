/**
 * Helpers for the `[交互页提交] {...}` user messages produced when a user
 * submits an agent-bound interaction page (drawer form).
 *
 * The message text is the agent-facing contract; the UI turns it into a
 * compact, readable "form submitted" card instead of showing raw JSON.
 */

export const INTERACTION_SUBMIT_PREFIX = '[交互页提交]'

export interface InteractionSubmissionPayload {
  pageId?: string
  action?: string
  pageTitle?: string
  labels?: Record<string, string>
  /** Keys whose value is a machine id (radio/select) and should be shown via `labels[key]`. */
  optionKeys?: string[]
  values?: Record<string, unknown>
}

/** Parse a user message; returns null for ordinary text (or malformed payloads). */
export function parseInteractionSubmission(content: unknown): InteractionSubmissionPayload | null {
  const text = String(content ?? '').trim()
  if (!text.startsWith(INTERACTION_SUBMIT_PREFIX)) return null
  const json = text.slice(INTERACTION_SUBMIT_PREFIX.length).trim()
  if (!json.startsWith('{')) return null
  try {
    const parsed = JSON.parse(json)
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return null
    if (!parsed.pageId && !parsed.values && !parsed.action) return null
    return parsed as InteractionSubmissionPayload
  } catch {
    return null
  }
}

/** Human-readable value text for the submission detail list. */
export function formatSubmissionValue(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—'
  if (Array.isArray(value)) return value.length ? value.map(item => formatSubmissionValue(item)).join('、') : '—'
  if (typeof value === 'object') {
    try { return JSON.stringify(value) } catch { return String(value) }
  }
  if (typeof value === 'boolean') return value ? '是' : '否'
  return String(value)
}

export interface SubmissionField {
  key: string
  label: string
  text: string
}

/** Label + text pairs for a submission payload, preserving value order. */
export function submissionFields(payload: InteractionSubmissionPayload): SubmissionField[] {
  const values = payload.values && typeof payload.values === 'object' ? payload.values : {}
  const labels = payload.labels && typeof payload.labels === 'object' ? payload.labels : {}
  const optionKeys = Array.isArray(payload.optionKeys) ? payload.optionKeys : []
  return Object.keys(values).map(key => {
    const raw = (values as Record<string, unknown>)[key]
    if (optionKeys.includes(key)) {
      // e.g. templateId "tpl-editorial" chosen from a radio card titled "白纸编辑"
      const optionName = typeof labels[key] === 'string' && labels[key] ? String(labels[key]) : formatSubmissionValue(raw)
      return { key, label: '所选项', text: optionName }
    }
    return {
      key,
      label: typeof labels[key] === 'string' && labels[key] ? String(labels[key]) : key,
      text: formatSubmissionValue(raw),
    }
  })
}
