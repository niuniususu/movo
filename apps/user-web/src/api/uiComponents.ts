/**
 * API client for custom HTML components (T-0099 §2.3, t12).
 *
 * A component is stored like any interaction page in the agent's `pages[]`
 * (`kind: "component"`); its HTML is served by the existing
 * `GET /api/interaction-pages/{componentId}` endpoint (same lookup the
 * interaction drawer uses: `sessionId` and/or `agentKey` plus the bearer token;
 * gateway prefix `/askai-api`). Its data is the directive's payload stored
 * server-side behind `dataRef`, read with `GET /api/ui/payloads/{ref}`.
 */
import { getInteractionPage, getPayload, type InteractionPage } from './interactionPages'

export interface ComponentLookupOptions {
  sessionId?: string
  agentKey?: string
  authToken?: string
}

export interface ComponentPage extends InteractionPage {
  /** `"component"` for custom components; kept loose for older servers. */
  kind?: string
}

function clean(value: unknown): string {
  return typeof value === 'string' ? value.trim() : ''
}

/** Fetch the component HTML + metadata. Returns null when missing/unavailable (never throws). */
export async function fetchComponentPage(componentId: string, options: ComponentLookupOptions = {}): Promise<ComponentPage | null> {
  const id = clean(componentId)
  if (!id) return null
  const page = await getInteractionPage(id, {
    sessionId: clean(options.sessionId) || undefined,
    agentKey: clean(options.agentKey) || undefined,
    authToken: options.authToken,
  })
  if (!page || typeof page.html !== 'string' || !page.html) return null
  return page as ComponentPage
}

/**
 * Fetch the data stored behind a directive `dataRef` (`GET /askai-api/api/ui/payloads/{ref}`).
 * Throws on HTTP/network failure (caller shows a retry state).
 */
export async function fetchComponentPayload(ref: string, options: { authToken?: string } = {}): Promise<any> {
  const id = clean(ref)
  if (!id) throw new Error('component_data_ref_missing')
  const payload = await getPayload(id, { authToken: options.authToken })
  return payload && typeof payload === 'object' ? payload.data : null
}
