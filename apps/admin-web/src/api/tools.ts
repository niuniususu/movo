import { apiClient } from './client';

export type ToolType = 'http' | 'mcp';
export type ToolStatus = 'active' | 'disabled';
export type TestStatus = 'untested' | 'passed' | 'failed';

export interface ExternalToolItem {
  id: string;
  mainId: string;
  name: string;
  /** 工具中心与业务 Agent 配置里展示的中文名；不改变模型调用名。 */
  displayName?: string;
  /** 业务工具所属业务分组（如「标书编制」）；基础/插件工具不使用。 */
  businessGroup?: string;
  type: ToolType;
  description: string;
  usageHint: string;
  tags: string[];
  status: ToolStatus;
  config: Record<string, any>;
  lastTestStatus: TestStatus;
  lastTestAt: string;
  lastTestMessage: string;
  discoveredTools: Array<{ name: string; description: string; inputSchema?: Record<string, any>; outputSchema?: Record<string, any> }>;
  createdAt: string;
  updatedAt: string;
}

export interface ToolPayload {
  name: string;
  displayName?: string;
  businessGroup?: string;
  type: ToolType;
  description: string;
  usageHint: string;
  tags: string[];
  status: ToolStatus;
  config: Record<string, any>;
}

export async function fetchTools(): Promise<ExternalToolItem[]> {
  const { data } = await apiClient.get<ExternalToolItem[]>('/api/tools');
  return data;
}

export async function fetchTool(id: string): Promise<ExternalToolItem> {
  const { data } = await apiClient.get<ExternalToolItem>(`/api/tools/${id}`);
  return data;
}

export async function createTool(payload: ToolPayload): Promise<ExternalToolItem> {
  const { data } = await apiClient.post<ExternalToolItem>('/api/tools', payload);
  return data;
}

export async function updateTool(id: string, payload: ToolPayload): Promise<ExternalToolItem> {
  const { data } = await apiClient.put<ExternalToolItem>(`/api/tools/${id}`, payload);
  return data;
}

export async function patchTool(id: string, payload: Partial<ToolPayload>): Promise<ExternalToolItem> {
  const { data } = await apiClient.patch<ExternalToolItem>(`/api/tools/${id}`, payload);
  return data;
}

export async function deleteTool(id: string): Promise<{ id: string }> {
  const { data } = await apiClient.delete<{ id: string }>(`/api/tools/${id}`);
  return data;
}

function toolTestTimeoutMs(payload?: ToolPayload): number {
  const timeoutSeconds = Number(payload?.config?.timeoutSeconds || 15);
  const safeTimeoutSeconds = Number.isFinite(timeoutSeconds) && timeoutSeconds > 0 ? timeoutSeconds : 15;
  return Math.max(10000, Math.ceil((safeTimeoutSeconds + 10) * 1000));
}

export async function testTool(id: string, input: Record<string, any>, timeoutSeconds?: number): Promise<Record<string, any>> {
  const timeout = Number(timeoutSeconds || 15);
  const { data } = await apiClient.post<Record<string, any>>(
    `/api/tools/${id}/test`,
    { input },
    { timeout: Math.max(10000, Math.ceil(((Number.isFinite(timeout) && timeout > 0 ? timeout : 15) + 10) * 1000)) },
  );
  return data;
}

export async function testDraftTool(payload: ToolPayload, input: Record<string, any>): Promise<Record<string, any>> {
  const { data } = await apiClient.post<Record<string, any>>('/api/tools/test-draft', { tool: payload, input }, { timeout: toolTestTimeoutMs(payload) });
  return data;
}

export async function discoverMcpTools(id: string): Promise<{ success: boolean; message: string; tools: ExternalToolItem['discoveredTools'] }> {
  const { data } = await apiClient.post<{ success: boolean; message: string; tools: ExternalToolItem['discoveredTools'] }>(`/api/tools/${id}/discover`);
  return data;
}

export async function generateToolDescription(payload: {
  name: string;
  type: ToolType;
  existingDescription?: string;
}): Promise<{ description: string }> {
  const { data } = await apiClient.post<{ description: string }>('/api/tools/generate-description', payload);
  return data;
}

/* -------------------------------------------------------------------------- */
/* Unified tool catalog (T-0106b)                                             */
/* -------------------------------------------------------------------------- */

export type ToolLayer = 'base' | 'plugin' | 'business';

/**
 * One row of `GET /api/tools/catalog`.
 *
 * Base tools are platform capabilities (L1), plugin tools come from DSH plugin
 * installations (L2) and business tools are the external HTTP/MCP connections
 * created through `/tools` (L3). Only business tools are deletable.
 */
export interface ToolCatalogItem {
  key: string;
  name?: string;
  label?: string;
  /** 业务工具的中文显示名（后端 displayName || name 写入 label）。 */
  displayName?: string;
  /** 业务工具所属业务分组；基础/插件工具不使用。 */
  businessGroup?: string;
  description?: string;
  category: string;
  layer: ToolLayer;
  source: string;
  enabled: boolean;
  deletable: boolean;
  toggleable: boolean;
  configurable?: boolean;
  configUrl?: string;
  configKind?: string;
  controlName?: string;
  allowlistName?: string;
  compiledName?: string;
  compiledNames?: string[];
  externalId?: string;
  /** The current catalog service exposes the external tool id as `toolId`. */
  toolId?: string;
  id?: string;
  icon?: string;
  pluginId?: string;
  pluginName?: string;
  pluginVersion?: string;
  pluginEnabled?: boolean;
  availability?: string;
  toolType?: string;
}

export interface ToolCatalogSummary {
  total: number;
  base: number;
  plugin: number;
  business: number;
  enabled: number;
}

export interface ToolCatalog {
  items: ToolCatalogItem[];
  categories: string[];
  summary?: ToolCatalogSummary;
}

function catalogText(value: unknown): string {
  return typeof value === 'string' ? value.trim() : '';
}

function catalogFlag(value: unknown, fallback: boolean): boolean {
  if (typeof value === 'boolean') return value;
  if (value === 'true' || value === 1) return true;
  if (value === 'false' || value === 0) return false;
  return fallback;
}

function normalizeToolLayer(raw: unknown, key: string, source: string, hasExternalId: boolean): ToolLayer {
  const value = catalogText(raw).toLowerCase();
  if (value === 'base' || value === 'plugin' || value === 'business') return value;
  if (hasExternalId || key.startsWith('tool:')) return 'business';
  if (source.toLowerCase().includes('plugin')) return 'plugin';
  return 'base';
}

function normalizeToolCatalogItem(raw: any): ToolCatalogItem {
  const key = catalogText(raw?.key) || catalogText(raw?.id) || catalogText(raw?.externalId) || catalogText(raw?.toolId);
  const source = catalogText(raw?.source);
  const toolId = catalogText(raw?.toolId) || catalogText(raw?.tool_id) || (key.startsWith('tool:') ? key.slice(5) : '');
  const externalId = catalogText(raw?.externalId) || catalogText(raw?.external_id) || toolId;
  const layer = normalizeToolLayer(raw?.layer, key, source, Boolean(externalId));
  const name = catalogText(raw?.name) || catalogText(raw?.label) || key;
  const compiledNamesRaw = Array.isArray(raw?.compiledNames)
    ? raw.compiledNames
    : Array.isArray(raw?.compiled_names)
      ? raw.compiled_names
      : [];
  const compiledNames = compiledNamesRaw.map((value: unknown) => catalogText(value)).filter(Boolean);

  return {
    ...raw,
    key,
    name,
    label: catalogText(raw?.label) || name,
    displayName: catalogText(raw?.displayName) || catalogText(raw?.display_name) || undefined,
    businessGroup: catalogText(raw?.businessGroup) || catalogText(raw?.business_group) || undefined,
    description: typeof raw?.description === 'string' ? raw.description : '',
    category: catalogText(raw?.category) || '其他',
    layer,
    source,
    enabled: catalogFlag(raw?.enabled, true),
    deletable: catalogFlag(raw?.deletable, layer === 'business'),
    toggleable: catalogFlag(raw?.toggleable, layer !== 'plugin'),
    configurable: catalogFlag(raw?.configurable, false),
    configUrl: catalogText(raw?.configUrl) || catalogText(raw?.config_url) || undefined,
    configKind: catalogText(raw?.configKind) || catalogText(raw?.config_kind) || undefined,
    controlName: catalogText(raw?.controlName) || catalogText(raw?.control_name) || undefined,
    allowlistName: catalogText(raw?.allowlistName) || catalogText(raw?.allowlist_name) || undefined,
    compiledName: catalogText(raw?.compiledName) || catalogText(raw?.compiled_name) || undefined,
    compiledNames,
    externalId: externalId || undefined,
    toolId: toolId || undefined,
    id: catalogText(raw?.id) || undefined,
    icon: typeof raw?.icon === 'string' ? raw.icon : undefined,
    pluginId: catalogText(raw?.pluginId) || undefined,
    pluginName: catalogText(raw?.pluginName) || undefined,
    pluginVersion: catalogText(raw?.pluginVersion) || undefined,
    pluginEnabled: typeof raw?.pluginEnabled === 'boolean' ? raw.pluginEnabled : undefined,
    availability: catalogText(raw?.availability) || undefined,
    toolType: catalogText(raw?.toolType) || undefined,
  };
}

function unwrapCatalogPayload(raw: any): any {
  if (Array.isArray(raw)) return raw;
  if (raw && typeof raw === 'object') {
    if ('items' in raw || 'categories' in raw || 'summary' in raw) return raw;
    if (raw.data && typeof raw.data === 'object') return raw.data;
  }
  return raw;
}

/**
 * `GET /api/tools/catalog` -> normalized catalog.
 *
 * Tolerates both a bare `{items, categories, summary}` response and a bare
 * array / `{data}` envelope; callers always receive an array of items.
 */
export async function fetchToolCatalog(): Promise<ToolCatalog> {
  const { data } = await apiClient.get<any>('/api/tools/catalog');
  const payload = unwrapCatalogPayload(data);
  const rawItems: any[] = Array.isArray(payload)
    ? payload
    : Array.isArray(payload?.items)
      ? payload.items
      : [];
  const seen = new Set<string>();
  const items: ToolCatalogItem[] = [];
  for (const rawItem of rawItems) {
    if (!rawItem || typeof rawItem !== 'object') continue;
    const item = normalizeToolCatalogItem(rawItem);
    if (!item.key || seen.has(item.key)) continue;
    seen.add(item.key);
    items.push(item);
  }

  const categories: string[] = [];
  const rawCategories = Array.isArray(payload?.categories) ? payload.categories : [];
  for (const rawCategory of rawCategories) {
    const category = catalogText(rawCategory);
    if (category && !categories.includes(category)) categories.push(category);
  }
  for (const item of items) {
    if (item.category && !categories.includes(item.category)) categories.push(item.category);
  }

  const summary: ToolCatalogSummary = {
    total: items.length,
    base: items.filter((item) => item.layer === 'base').length,
    plugin: items.filter((item) => item.layer === 'plugin').length,
    business: items.filter((item) => item.layer === 'business').length,
    enabled: items.filter((item) => item.enabled).length,
  };
  return { items, categories, summary };
}

/** `PATCH /api/tools/catalog/{key}` `{enabled}`; returns the fresh item when provided. */
export async function setToolCatalogEnabled(key: string, enabled: boolean): Promise<ToolCatalogItem | null> {
  const { data } = await apiClient.patch<any>(`/api/tools/catalog/${encodeURIComponent(key)}`, { enabled });
  const payload = unwrapCatalogPayload(data);
  if (payload && typeof payload === 'object' && !Array.isArray(payload)) {
    const rawItem = payload.item && typeof payload.item === 'object' ? payload.item : payload;
    if (rawItem && typeof rawItem === 'object' && (rawItem.key || rawItem.enabled !== undefined)) {
      const item = normalizeToolCatalogItem(rawItem);
      if (item.key) return item;
    }
  }
  return null;
}

/**
 * `DELETE /api/tools/catalog/{key}` — the catalog route is the contract.
 *
 * Older admin-api builds only exposed `DELETE /api/tools/{id}`. When the
 * catalog route is missing (404/405) and a business tool id is known, fall back
 * to the legacy endpoint so the page keeps working across a rolling deploy.
 */
export async function deleteToolCatalogItem(key: string, externalId?: string): Promise<void> {
  try {
    await apiClient.delete(`/api/tools/catalog/${encodeURIComponent(key)}`);
  } catch (error: any) {
    const status = error?.response?.status;
    if ((status === 404 || status === 405) && externalId) {
      await deleteTool(externalId);
      return;
    }
    throw error;
  }
}
