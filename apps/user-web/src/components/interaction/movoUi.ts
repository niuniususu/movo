/** Helpers for the MOVO UI directive protocol (`__movo_ui`) carried in tool results. */

export interface MovoUiDirective {
  type: string
  pageId?: string
  jobId?: string
  pushToken?: string
  title?: string
  data?: Record<string, any>
  [key: string]: any
}

/**
 * Read `__movo_ui` from a V3 tool item payload. The runtime projects a tool
 * result into `payload.result_summary` (compact JSON for UI tools); tolerate a
 * structured `result`/`output` as well so persisted and live shapes both work.
 */
export function readUiDirective(payload: unknown): MovoUiDirective | null {
  if (!payload || typeof payload !== 'object') return null
  const record = payload as Record<string, any>
  if (record.__movo_ui && typeof record.__movo_ui === 'object' && typeof record.__movo_ui.type === 'string') {
    return record.__movo_ui as MovoUiDirective
  }
  for (const raw of [record.result_summary, record.result, record.output]) {
    if (!raw) continue
    let value: any = raw
    if (typeof raw === 'string') {
      const text = raw.trim()
      if (!text.startsWith('{')) continue
      try { value = JSON.parse(text) } catch { continue }
    }
    if (value && typeof value === 'object' && value.__movo_ui && typeof value.__movo_ui.type === 'string') {
      return value.__movo_ui as MovoUiDirective
    }
  }
  return null
}
