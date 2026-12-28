import { apiClient } from './client';

export type BusinessPackMode = 'composed' | 'custom';

export interface BusinessPackGate {
  type?: 'block-submitted';
  blockType: string;
  actionKeys: string[];
  description?: string;
}

export interface BusinessPackStage {
  id: string;
  title: string;
  baseAgent?: string | null;
  role?: string;
  goal: string;
  tools: string[];
  uiBlocks: string[];
  gate?: BusinessPackGate | null;
  instructions?: string;
  inputs?: string[];
  outputs?: string[];
}

export interface BusinessPackSpec {
  schemaVersion: 1;
  id: string;
  name: string;
  version: string;
  description: string;
  agentKey: string;
  agentName: string;
  agentDescription: string;
  mode: BusinessPackMode;
  stages: BusinessPackStage[];
  constraints: string[];
  domain: Record<string, unknown>;
  examples: string[];
}

export interface BaseAgentContract {
  id: string;
  name: string;
  version: string;
  description: string;
  responsibility: string;
  tools: string[];
  capabilities: string[];
  uiBlocks: string[];
  inputContract: Record<string, unknown>;
  outputContract: Record<string, unknown>;
  instructions: string;
  source?: 'builtin' | 'custom' | string;
  builtin?: boolean;
  revision?: number;
  contentDigest?: string;
  createdAt?: string;
  updatedAt?: string;
  updatedBy?: string;
  usage?: { packs: string[]; agents: string[] };
}

export interface BaseAgentListResult {
  baseAgents: BaseAgentContract[];
  builtinCount: number;
  customCount: number;
}

export interface BaseAgentDeleteResult {
  deleted: boolean;
  id: string;
  affectedPacks: string[];
  affectedAgentKeys: string[];
}

export interface BusinessPackSummary {
  id: string;
  name: string;
  version: string;
  description: string;
  agentKey: string;
  agentName: string;
  mode?: BusinessPackMode;
  stages: number;
  baseAgents: Array<string | null>;
}

export interface BusinessPackCatalog {
  baseAgents: BaseAgentContract[];
  packs: BusinessPackSummary[];
  standardBlocks: string[];
}

export interface CompiledPublicStage {
  id: string;
  title: string;
  role: string;
  baseAgent: string;
  baseAgentName: string;
  tools: string[];
  uiBlocks: string[];
  gate: BusinessPackGate | null;
  inputs: string[];
  outputs: string[];
}

export interface CompiledAgent {
  key: string;
  name: string;
  description: string;
  instructions: string;
  toolAllowlist: string[];
  pages: unknown[];
  flows: unknown[];
  uiBindings: unknown[];
  entry: {
    businessPack: {
      schemaVersion: number;
      packId: string;
      packVersion: string;
      fingerprint: string;
      mode: BusinessPackMode;
      stages: Array<Record<string, unknown>>;
      [key: string]: unknown;
    };
    [key: string]: unknown;
  };
}

export interface CompiledBusinessPack {
  packId: string;
  packName: string;
  packVersion: string;
  fingerprint: string;
  mode: BusinessPackMode;
  baseAgents: Array<{ id: string; name: string; version: string }>;
  agent: CompiledAgent;
  ui: {
    mode: BusinessPackMode;
    standardBlocks: string[];
    stages: CompiledPublicStage[];
    gates: Array<Record<string, unknown> & { stageId: string }>;
  };
  warnings: string[];
}

export interface PackDiffChange {
  field: string;
  before: unknown;
  after: unknown;
}

export interface BusinessPackDiff {
  exists: boolean;
  identical: boolean;
  agentId: string | null;
  agentKey: string;
  agentName: string;
  draftRevision: number;
  publishedVersion: number;
  changedFields: string[];
  changes: PackDiffChange[];
  packId: string;
  packVersion: string;
  fingerprint: string;
  draftFingerprint: string;
  warnings: string[];
}

export interface ApplyDraftResult {
  applied: boolean;
  created: boolean;
  published: boolean;
  publishedVersion: number;
  packId: string;
  packVersion: string;
  fingerprint: string;
  warnings: string[];
  agent: {
    id: string;
    key: string;
    name: string;
    status: string;
    publishedVersion: number;
    draftRevision: number;
    toolAllowlist: string[];
    entry: Record<string, any>;
  };
}

export interface BusinessPackRuntimeRun {
  runId: string;
  conversationId: string;
  agentId: string;
  agentVersion: number;
  packId: string;
  packVersion: string;
  fingerprint: string;
  staleFingerprint: boolean;
  mode: BusinessPackMode;
  status: string;
  currentStageIndex: number;
  currentStage: { id: string; title: string; role: string; baseAgent: string };
  totalStages: number;
  completedStages: Array<{ index: number; id: string; title: string }>;
  restartCount: number;
  stageStartedAt: string;
  createdAt: string;
  updatedAt: string;
}

export interface BusinessPackRuntimeState {
  agentKey: string;
  agentId: string | null;
  agentName: string;
  agentStatus: string;
  publishedVersion: number;
  draftRevision: number;
  mode: BusinessPackMode;
  packId: string;
  packVersion: string;
  fingerprint: string;
  stages: Array<{ index: number; id: string; title: string; role: string }>;
  runs: BusinessPackRuntimeRun[];
}

export async function fetchBusinessPackCatalog(): Promise<BusinessPackCatalog> {
  const { data } = await apiClient.get<BusinessPackCatalog>('/api/business-packs/catalog');
  return data;
}

export async function fetchBaseAgents(): Promise<BaseAgentListResult> {
  const { data } = await apiClient.get<BaseAgentListResult>('/api/business-packs/base-agents');
  return data;
}

export async function createBaseAgent(payload: BaseAgentContract): Promise<BaseAgentContract> {
  const { data } = await apiClient.post<BaseAgentContract>('/api/business-packs/base-agents', payload);
  return data;
}

export async function updateBaseAgent(id: string, payload: BaseAgentContract): Promise<BaseAgentContract> {
  const { data } = await apiClient.put<BaseAgentContract>(`/api/business-packs/base-agents/${encodeURIComponent(id)}`, payload);
  return data;
}

export async function duplicateBaseAgent(id: string, newId: string, name: string): Promise<BaseAgentContract> {
  const { data } = await apiClient.post<BaseAgentContract>(
    `/api/business-packs/base-agents/${encodeURIComponent(id)}/duplicate`, { newId, name },
  );
  return data;
}

export async function deleteBaseAgent(id: string): Promise<BaseAgentDeleteResult> {
  const { data } = await apiClient.delete<BaseAgentDeleteResult>(`/api/business-packs/base-agents/${encodeURIComponent(id)}`);
  return data;
}

export async function fetchBusinessPack(id: string): Promise<BusinessPackSpec> {
  const { data } = await apiClient.get<BusinessPackSpec>(`/api/business-packs/packs/${encodeURIComponent(id)}`);
  return data;
}

export async function compileBusinessPack(id: string): Promise<CompiledBusinessPack> {
  const { data } = await apiClient.post<CompiledBusinessPack>(`/api/business-packs/packs/${encodeURIComponent(id)}/compile`, {}, { timeout: 30000 });
  return data;
}

export async function compileBusinessPackDraft(pack: BusinessPackSpec): Promise<CompiledBusinessPack> {
  const { data } = await apiClient.post<CompiledBusinessPack>('/api/business-packs/compile', { pack }, { timeout: 30000 });
  return data;
}

export async function diffBusinessPackDraft(pack: BusinessPackSpec): Promise<BusinessPackDiff> {
  const { data } = await apiClient.post<BusinessPackDiff>('/api/business-packs/diff', { pack }, { timeout: 30000 });
  return data;
}

export async function applyBusinessPackDraft(pack: BusinessPackSpec, publish = false): Promise<ApplyDraftResult> {
  const { data } = await apiClient.post<ApplyDraftResult>(
    '/api/business-packs/apply-draft',
    { pack, publish },
    { timeout: 60000 },
  );
  return data;
}

export async function fetchBusinessPackRuntime(agentKey: string, limit = 20): Promise<BusinessPackRuntimeState> {
  const { data } = await apiClient.get<BusinessPackRuntimeState>(
    `/api/business-packs/runtime/${encodeURIComponent(agentKey)}`,
    { params: { limit }, timeout: 30000 },
  );
  return data;
}
