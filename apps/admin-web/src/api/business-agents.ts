import { apiClient } from './client';

export interface BusinessAgentSubAgent {
  key: string;
  description: string;
}

export interface BusinessAgentEntry {
  welcome?: string;
  examples?: Array<string | Record<string, any>>;
  [key: string]: any;
}

export interface BusinessAgent {
  id: string;
  key: string;
  name: string;
  description: string;
  icon: string;
  themeId: string;
  instructions: string;
  skillIds: string[];
  defaultSkillId: string;
  knowledgeBaseIds: string[];
  knowledgeQaEnabled: boolean;
  modelInstanceId: string;
  toolAllowlist: string[];
  subAgents: BusinessAgentSubAgent[];
  cards: Array<Record<string, any>>;
  entry: BusinessAgentEntry;
  status: 'draft' | 'active' | 'disabled' | string;
  draftRevision: number;
  publishedVersion: number;
  publishedAt: string;
  createdAt: string;
  updatedAt: string;
  createdBy: string;
  updatedBy: string;
}

export interface BusinessAgentPayload {
  key: string;
  name: string;
  description: string;
  icon: string;
  themeId: string;
  instructions: string;
  skillIds: string[];
  defaultSkillId: string;
  knowledgeBaseIds: string[];
  knowledgeQaEnabled: boolean;
  modelInstanceId: string;
  toolAllowlist: string[];
  subAgents: BusinessAgentSubAgent[];
  cards: Array<Record<string, any>>;
  entry: BusinessAgentEntry;
  reasoningLevel?: string;
  status?: string;
}

export interface BusinessAgentSkillPin {
  skillId: string;
  version: string;
  digest?: string;
  name?: string;
}

export interface BusinessAgentVersionSnapshot {
  key?: string;
  name?: string;
  description?: string;
  icon?: string;
  theme_id?: string;
  themeId?: string;
  instructions?: string;
  skill_ids?: string[];
  skillIds?: string[];
  default_skill_id?: string;
  defaultSkillId?: string;
  knowledge_base_ids?: string[];
  knowledge_qa_enabled?: boolean;
  model_instance_id?: string;
  modelInstanceId?: string;
  tool_allowlist?: string[];
  toolAllowlist?: string[];
  sub_agents?: BusinessAgentSubAgent[];
  subAgents?: BusinessAgentSubAgent[];
  cards?: Array<Record<string, any>>;
  entry?: BusinessAgentEntry;
  skill_pins?: BusinessAgentSkillPin[];
  skillPins?: BusinessAgentSkillPin[];
  reasoning_level?: string;
  reasoningLevel?: string;
}

export interface BusinessAgentVersion {
  version: number;
  key: string;
  publishedAt: string;
  publishedBy: string;
  snapshot: BusinessAgentVersionSnapshot;
}

export interface BusinessAgentPublishResult {
  id: string;
  key: string;
  publishedVersion: number;
}

export interface BusinessAgentDeleteResult {
  deleted: boolean;
  disabled: boolean;
}

function agentPath(id: string): string {
  return `/api/business-agents/${encodeURIComponent(id)}`;
}

export async function fetchBusinessAgents(): Promise<BusinessAgent[]> {
  const { data } = await apiClient.get<BusinessAgent[]>('/api/business-agents');
  return Array.isArray(data) ? data : [];
}

export async function fetchBusinessAgent(id: string): Promise<BusinessAgent> {
  const { data } = await apiClient.get<BusinessAgent>(agentPath(id));
  return data;
}

export async function createBusinessAgent(payload: BusinessAgentPayload): Promise<BusinessAgent> {
  const { data } = await apiClient.post<BusinessAgent>('/api/business-agents', payload);
  return data;
}

export async function updateBusinessAgent(id: string, payload: Omit<BusinessAgentPayload, 'key'>): Promise<BusinessAgent> {
  const { data } = await apiClient.patch<BusinessAgent>(agentPath(id), payload);
  return data;
}

export async function publishBusinessAgent(id: string): Promise<BusinessAgentPublishResult> {
  const { data } = await apiClient.post<BusinessAgentPublishResult>(`${agentPath(id)}/publish`);
  return data;
}

export async function fetchBusinessAgentVersions(id: string): Promise<BusinessAgentVersion[]> {
  const { data } = await apiClient.get<BusinessAgentVersion[]>(`${agentPath(id)}/versions`);
  return Array.isArray(data) ? data : [];
}

export async function activateBusinessAgentVersion(id: string, version: number): Promise<BusinessAgentPublishResult> {
  const { data } = await apiClient.post<BusinessAgentPublishResult>(`${agentPath(id)}/activate/${version}`);
  return data;
}

export async function disableBusinessAgent(id: string): Promise<BusinessAgent> {
  const { data } = await apiClient.post<BusinessAgent>(`${agentPath(id)}/disable`);
  return data;
}

export interface BusinessAgentEnableResult {
  agent: BusinessAgent | null;
  /** `activate` means the backend had no /enable route and the published version was re-activated instead. */
  via: 'enable' | 'activate';
}

/**
 * Re-enable a disabled agent.
 *
 * The admin API exposes POST /{id}/enable; older builds only allow re-activation
 * of an existing published version. When /enable is missing (404/405) fall back
 * to activating the currently published version so the UI keeps working.
 */
export async function enableBusinessAgent(agent: BusinessAgent): Promise<BusinessAgentEnableResult> {
  try {
    const { data } = await apiClient.post<BusinessAgent>(`${agentPath(agent.id)}/enable`);
    return { agent: data, via: 'enable' };
  } catch (error: any) {
    const status = error?.response?.status;
    if ((status === 404 || status === 405) && agent.publishedVersion > 0) {
      await activateBusinessAgentVersion(agent.id, agent.publishedVersion);
      const { data } = await apiClient.get<BusinessAgent>(agentPath(agent.id));
      return { agent: data, via: 'activate' };
    }
    throw error;
  }
}

export async function deleteBusinessAgent(id: string): Promise<BusinessAgentDeleteResult> {
  const { data } = await apiClient.delete<BusinessAgentDeleteResult>(agentPath(id));
  return data;
}
