import { createApiClient } from './client'

const api = createApiClient({ baseURL: '/askai-api/api', timeout: 15000 })

export interface BusinessCapabilityEntry {
  title: string
  description: string
  prompt: string
}

export interface BusinessCapabilityAgent {
  key: string
  name: string
  description: string
  icon: string
  welcome: string
  capabilities: BusinessCapabilityEntry[]
}

/**
 * Public catalog behind the new-conversation capability launcher. Only agents
 * that opted into default-chat routing are returned, with public metadata and
 * the prepared task prompts — never instructions, tools or knowledge scope.
 */
export async function fetchBusinessCapabilities(): Promise<BusinessCapabilityAgent[]> {
  const { data } = await api.get('/business-agents')
  const agents = data?.agents
  return Array.isArray(agents) ? agents as BusinessCapabilityAgent[] : []
}
