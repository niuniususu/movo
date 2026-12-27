import axios from 'axios';
import { apiClient } from './client';
import { listDshPlugins } from './dsh-plugins';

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
  /** Installation ids of the organization DSH plugins this agent may load. Empty = all enabled plugins. */
  pluginIds?: string[];
  instructions: string;
  skillIds: string[];
  defaultSkillId: string;
  knowledgeBaseIds: string[];
  knowledgeQaEnabled: boolean;
  modelInstanceId: string;
  reasoningLevel?: string;
  toolAllowlist: string[];
  /** Tool names that must go through human approval before running (overrides tool defaults). */
  toolApproval: string[];
  subAgents: BusinessAgentSubAgent[];
  cards: Array<Record<string, any>>;
  entry: BusinessAgentEntry;
  /** Declarative interactive pages (form / component snapshots) exposed by this agent. */
  pages?: BusinessAgentPage[];
  /** Declarative flows. Edited in the advanced editor's 流程与界面 section; the pipeline wizard only counts them. */
  flows?: BusinessAgentFlow[];
  /** Declarative UI bindings. Edited in the advanced editor's 流程与界面 section; the pipeline wizard only counts them. */
  uiBindings?: BusinessAgentUiBinding[];
  status: 'draft' | 'active' | 'disabled' | string;
  draftRevision: number;
  publishedVersion: number;
  publishedAt: string;
  createdAt: string;
  updatedAt: string;
  createdBy: string;
  updatedBy: string;
}

/** One action declared on a `kind=component` page (T-0099 / T-0101). */
export interface BusinessAgentPageAction {
  name: string;
  label: string;
  fields?: Record<string, string>;
}

/**
 * A declarative interactive page stored in `agent.pages[]`.
 *
 * The backend only accepts `kind: 'form' | 'component'` (a UI-library component with
 * `kind: 'html'` cannot be stored as an agent page) and requires a non-empty `html`.
 */
export interface BusinessAgentPage {
  id: string;
  kind: 'form' | 'component' | string;
  title: string;
  /** Display name copied from the UI component library (optional, kept for traceability). */
  name?: string;
  display?: 'inline' | 'drawer' | string;
  html?: string;
  schema?: Record<string, any> | null;
  actions?: BusinessAgentPageAction[];
  ttlSeconds?: number;
  [key: string]: any;
}

export interface BusinessAgentPayload {
  key: string;
  name: string;
  description: string;
  icon: string;
  themeId: string;
  /** Installation ids of organization DSH plugins; empty array = no restriction (all enabled plugins). */
  pluginIds: string[];
  instructions: string;
  skillIds: string[];
  defaultSkillId: string;
  knowledgeBaseIds: string[];
  knowledgeQaEnabled: boolean;
  modelInstanceId: string;
  toolAllowlist: string[];
  /** Tool names that must go through human approval before running. */
  toolApproval: string[];
  subAgents: BusinessAgentSubAgent[];
  cards: Array<Record<string, any>>;
  entry: BusinessAgentEntry;
  reasoningLevel?: string;
  /** Declarative flows (steps of one user journey). */
  flows?: BusinessAgentFlow[];
  /** Tool result JSON → movo.ui directive bindings. */
  uiBindings?: BusinessAgentUiBinding[];
  status?: string;
}

/** One stage of a declarative flow (`flows[].steps[]`). */
export interface BusinessAgentFlowStep {
  /** open_form (form page) | job (progress card) | custom (interactive component) | artifact (produced document). */
  type: 'open_form' | 'job' | 'artifact' | 'custom' | string;
  /** Human readable step title shown on the progress badge (max 100 chars). */
  title?: string;
  /** Target page id for `open_form` steps. */
  pageId?: string;
  /** Target kind=component page id for `custom` steps. */
  componentId?: string;
  /** Optional step: a never-started optional step does not block later steps. */
  optional?: boolean;
  [key: string]: any;
}

/** A declarative flow: the ordered stages one user journey goes through. */
export interface BusinessAgentFlow {
  id: string;
  title: string;
  steps: BusinessAgentFlowStep[];
  [key: string]: any;
}

/** The `movo.ui` directive template produced by a uiBinding (values may be `$.field` paths). */
export interface BusinessAgentUiDirective {
  /** open_form | job | artifact | custom.<name> */
  type: string;
  pageId?: string;
  componentId?: string;
  [key: string]: any;
}

/** Tool result JSON → movo.ui directive binding (`uiBindings[]`). */
export interface BusinessAgentUiBinding {
  tool: string;
  /** JSONPath-lite condition, e.g. `$.ok`; empty means always. */
  when?: string;
  ui: BusinessAgentUiDirective;
  [key: string]: any;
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
  plugin_ids?: string[];
  pluginIds?: string[];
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
  tool_approval?: string[];
  toolApproval?: string[];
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

/** A theme pack listed by the public theme catalog (`GET /askai-api/api/themes`). */
export interface BusinessAgentTheme {
  id: string;
  name: string;
  description?: string;
}

/** The subset of an organization DSH plugin installation that the business-agent form binds. */
export interface BusinessAgentPluginOption {
  id: string;
  name: string;
  version: string;
  enabled: boolean;
}

function agentPath(id: string): string {
  return `/api/business-agents/${encodeURIComponent(id)}`;
}

export async function fetchBusinessAgents(): Promise<BusinessAgent[]> {
  const { data } = await apiClient.get<BusinessAgent[]>('/api/business-agents');
  return Array.isArray(data) ? data : [];
}

/**
 * Public theme catalog served by chat-api. Admin-web talks to it through the
 * gateway's `/askai-api` prefix (no admin bearer token is needed or sent).
 */
export async function fetchBusinessAgentThemes(): Promise<BusinessAgentTheme[]> {
  const { data } = await axios.get<{ themes?: BusinessAgentTheme[] }>('/askai-api/api/themes', { timeout: 10000 });
  const rows: any[] = Array.isArray(data?.themes) ? data.themes : Array.isArray(data as any) ? (data as any) : [];
  return rows
    .filter((row) => row && typeof row.id === 'string' && row.id)
    .map((row) => ({
      id: row.id,
      name: typeof row.name === 'string' && row.name ? row.name : row.id,
      description: typeof row.description === 'string' ? row.description : '',
    }));
}

/**
 * Organization DSH plugin installations (`GET /admin-api/api/dsh-plugins`).
 * The admin API proxies chat-api's `{code, data}` envelope; `listDshPlugins`
 * unwraps it. Only installation id / name / version / enabled are kept.
 */
export async function fetchBusinessAgentPlugins(): Promise<BusinessAgentPluginOption[]> {
  const plugins = await listDshPlugins();
  return (Array.isArray(plugins) ? plugins : [])
    .filter((plugin) => plugin && plugin.id && plugin.scope !== 'personal')
    .map((plugin) => ({
      id: plugin.id,
      name: plugin.name || plugin.id,
      version: plugin.version || '',
      enabled: !!plugin.enabled,
    }));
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

/* -------------------------------------------------------------------------- */
/* Pipeline wizard (#26 / T-0106c): partial managed-field PATCH, AI suggestion  */
/* and the read-only tool catalog that backs step ② of the wizard.             */
/* -------------------------------------------------------------------------- */

/**
 * The only fields the pipeline wizard writes. Everything else on the agent
 * (`flows`, `uiBindings`, `icon`, `cards`, `entry`, `toolApproval`, ...) is left
 * for the advanced editor and is never part of this PATCH payload.
 */
export interface BusinessAgentPipelinePatch {
  name?: string;
  description?: string;
  instructions?: string;
  modelInstanceId?: string;
  toolAllowlist?: string[];
  /** Empty array = inherit every enabled organization plugin; non-empty = only those installation ids. */
  pluginIds?: string[];
  skillIds?: string[];
  defaultSkillId?: string;
  subAgents?: BusinessAgentSubAgent[];
  pages?: BusinessAgentPage[];
}

/**
 * Partial PATCH: send only the managed fields that changed so the backend's
 * `exclude_unset` update path keeps every other stored field untouched.
 */
export async function patchBusinessAgent(id: string, payload: BusinessAgentPipelinePatch): Promise<BusinessAgent> {
  const { data } = await apiClient.patch<BusinessAgent>(agentPath(id), payload);
  return data;
}

export interface BusinessAgentAiSuggestion {
  name: string;
  key: string;
  description: string;
  instructions: string;
  /** Catalog keys (`external_search`, `tool:<toolId>`), never plugin tools. */
  recommendedTools?: string[];
  /** Display names of installed organization plugins. */
  recommendedPlugins?: string[];
  /** Plugin installation ids matching recommendedPlugins, directly usable as `pluginIds`. */
  recommendedPluginIds?: string[];
  /** Allowlist names (compiled tool names) matching recommendedTools. */
  recommendedToolAllowlist?: string[];
  /** UI kinds the model thinks fit the intent (`form` / `component`). */
  recommendedUiKinds?: string[];
  rationale?: string;
  questions?: string[];
}

export interface BusinessAgentAiSuggestResult {
  ok: boolean;
  source: 'model' | 'heuristic';
  suggestion: BusinessAgentAiSuggestion;
  model?: { name?: string; displayName?: string; instanceId?: string } | null;
  warning?: string;
}

/**
 * `POST /api/business-agents/ai-suggest` — ask the platform model (or the
 * deterministic heuristic fallback) for a configuration proposal.
 *
 * Generous timeout: a model call is much slower than the client's 10s default.
 */
export async function aiSuggest(intent: string, agentId?: string): Promise<BusinessAgentAiSuggestResult> {
  const body: Record<string, string> = { intent };
  if (agentId) body.agentId = agentId;
  const { data } = await apiClient.post<BusinessAgentAiSuggestResult>('/api/business-agents/ai-suggest', body, {
    timeout: 180000,
  });
  // Defensive unwrap for `{ code, data }` envelopes used by a few admin proxies.
  const raw = data as any;
  const result = raw && !raw.suggestion && raw.data && raw.data.suggestion ? raw.data : raw;
  return result as BusinessAgentAiSuggestResult;
}

/** One UI component the AI thinks must be created before the flow can work. */
export interface BusinessAgentAiNewUiNeed {
  title: string;
  kind: 'form' | 'component' | string;
  purpose: string;
  fields: string[];
  actions: Array<{ name: string; label: string }>;
}

/** Draft proposal returned by `POST /business-agents/ai-suggest-flow` (T-0114b). */
export interface BusinessAgentAiFlowProposal {
  flows: BusinessAgentFlow[];
  uiBindings: BusinessAgentUiBinding[];
  recommendedTools: string[];
  newUiNeeds: BusinessAgentAiNewUiNeed[];
  missingTools: Array<{ need: string; reason: string }>;
  questions: string[];
  rationale: string;
}

export interface BusinessAgentAiFlowResult {
  ok: boolean;
  source?: string;
  error?: string;
  warnings?: string[];
  model?: { name?: string; displayName?: string; instanceId?: string } | null;
  proposal?: BusinessAgentAiFlowProposal;
}

/**
 * Ask the tenant's default chat model for a flow + UI-binding draft. Nothing is
 * written by the backend; the caller applies the proposal to the local draft.
 */
export async function aiSuggestFlow(intent: string, agentId?: string): Promise<BusinessAgentAiFlowResult> {
  const body: Record<string, string> = { intent };
  if (agentId) body.agentId = agentId;
  const { data } = await apiClient.post<BusinessAgentAiFlowResult>('/api/business-agents/ai-suggest-flow', body, {
    timeout: 180000,
  });
  const raw = data as any;
  const result = raw && !raw.proposal && raw.data && raw.data.proposal ? raw.data : raw;
  return result as BusinessAgentAiFlowResult;
}

export type ToolCatalogLayer = 'base' | 'plugin' | 'business';

export interface ToolCatalogItem {
  /** Catalog identity: internal tool name (base), `<plugin>:<tool>` (plugin), `tool:<toolId>` (business). */
  key: string;
  name: string;
  label?: string;
  /** 业务工具所属业务分组（如「标书编制」）；基础/插件工具不使用。 */
  businessGroup?: string;
  description?: string;
  category: string;
  layer: ToolCatalogLayer | string;
  /** `platform`, `plugin:<pluginName>` or `external`. */
  source: string;
  enabled: boolean;
  deletable?: boolean;
  toggleable?: boolean;
  configurable?: boolean;
  configUrl?: string | null;
  configKind?: string | null;
  controlName?: string | null;
  /** Name to write into `agent.toolAllowlist` (base / HTTP business tools). */
  allowlistName?: string | null;
  compiledName?: string | null;
  /** MCP business tools may compile to several names; write every one of them. */
  compiledNames?: string[];
  icon?: string | null;
  pluginId?: string;
  pluginName?: string;
  pluginVersion?: string;
  toolId?: string;
  toolType?: string;
}

export interface ToolCatalogSummary {
  total: number;
  base: number;
  plugin: number;
  business: number;
  enabled: number;
}

export interface ToolCatalogResponse {
  items: ToolCatalogItem[];
  categories: string[];
  summary?: ToolCatalogSummary;
}

/**
 * `GET /api/tools/catalog` — read-only view over platform controls, plugin
 * tools and business (external) tools. Accepts either the documented
 * `{ items, categories, summary }` object or a bare array.
 */
export async function fetchToolCatalog(): Promise<ToolCatalogResponse> {
  const { data } = await apiClient.get<ToolCatalogResponse | ToolCatalogItem[]>('/api/tools/catalog');
  if (Array.isArray(data)) {
    return { items: data, categories: [] };
  }
  const raw = (data || {}) as Partial<ToolCatalogResponse>;
  return {
    items: Array.isArray(raw.items) ? raw.items : [],
    categories: Array.isArray(raw.categories) ? raw.categories : [],
    summary: raw.summary,
  };
}
