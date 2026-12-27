import { apiClient } from './client';

/* -------------------------------------------------------------------------- */
/* Types                                                                      */
/* -------------------------------------------------------------------------- */

export type UiComponentKind = 'form' | 'component' | 'html';
export type UiComponentDisplay = 'inline' | 'drawer';
export type UiComponentLayer = 'L2' | 'L3';

export interface UiComponentAction {
  name: string;
  label: string;
  fields?: Record<string, string>;
}

export interface UiComponentSchemaOption {
  value: string;
  label: string;
}

export interface UiComponentSchemaField {
  name: string;
  label: string;
  /** text | textarea | number | date | select | checkbox | file (backend may add more). */
  type: string;
  required?: boolean;
  options?: UiComponentSchemaOption[];
  placeholder?: string;
  [key: string]: any;
}

export interface UiComponentSchema {
  fields?: UiComponentSchemaField[];
  [key: string]: any;
}

/**
 * A reusable Agent page definition stored in the tenant's UI component library.
 * `name` is the canonical display name; `title` is the optional page title alias.
 */
export interface UiComponent {
  id: string;
  key: string;
  name: string;
  title?: string;
  description?: string;
  kind: UiComponentKind;
  display: UiComponentDisplay;
  schema?: UiComponentSchema;
  actions?: UiComponentAction[];
  html?: string;
  tags?: string[];
  /** Page lifetime in seconds (5–86400); backend default is 1800. */
  ttlSeconds?: number;
  layer?: UiComponentLayer;
  sourceAgent?: string;
  version?: number;
  createdAt?: string;
  updatedAt?: string;
  usedBy?: string[];
  usageCount?: number;
}

/** Payload accepted by `createUiComponent` (key required) and `updateUiComponent` (key ignored). */
export interface UiComponentInput {
  key?: string;
  name: string;
  title?: string;
  description?: string;
  kind: UiComponentKind;
  display: UiComponentDisplay;
  schema?: UiComponentSchema | null;
  actions?: UiComponentAction[];
  html?: string;
  tags?: string[];
  /** Page lifetime in seconds (5–86400); omit / null to use the backend default 1800. */
  ttlSeconds?: number | null;
  layer?: UiComponentLayer;
}

export interface UiComponentImportResult {
  imported: number;
  updated: number;
  skipped: number;
  items?: UiComponent[];
}

/**
 * An unsaved component definition. Used by AI draft generation, export bundles
 * and as an editor prefill. It deliberately carries no library `id`, so saving
 * an AI draft always creates a new component and never updates an existing one.
 */
export interface UiComponentDraft {
  key: string;
  name: string;
  title?: string;
  description?: string;
  kind: UiComponentKind;
  display: UiComponentDisplay;
  schema?: UiComponentSchema;
  actions?: UiComponentAction[];
  html: string;
  tags?: string[];
  ttlSeconds?: number;
}

/** `POST /api/ui-components/ai-generate` request body. */
export interface UiComponentAiGenerateInput {
  prompt: string;
  kind?: UiComponentKind;
  display?: UiComponentDisplay;
  agentId?: string;
  currentHtml?: string;
}

/** Backend currently returns `{name, displayName, instanceId}`; older callers may see a plain string. */
export type UiComponentAiModelInfo =
  | string
  | { name?: string; displayName?: string; instanceId?: string; [key: string]: any };

export interface UiComponentAiGenerateResult {
  ok: boolean;
  draft: UiComponentDraft;
  model?: UiComponentAiModelInfo;
}

/** Versioned export bundle produced by `GET /api/ui-components/{id}/export`. */
export interface UiComponentImportBundle {
  format: 'movo-ui-component@1';
  component: Record<string, any>;
}

export interface UiComponentExportResult {
  format: string;
  exportedAt: string;
  component: UiComponentDraft;
}

/** `POST /api/ui-components/import` request body. */
export interface UiComponentImportPayload {
  bundle?: UiComponentImportBundle;
  html?: string;
  key?: string;
  name?: string;
  title?: string;
  description?: string;
  kind?: UiComponentKind;
  display?: UiComponentDisplay;
  ttlSeconds?: number;
  overwrite?: boolean;
}

/* -------------------------------------------------------------------------- */
/* Normalization helpers                                                     */
/* -------------------------------------------------------------------------- */

type RawRecord = Record<string, any>;

function asRecord(value: unknown): RawRecord | null {
  return value && typeof value === 'object' && !Array.isArray(value) ? (value as RawRecord) : null;
}

function clean(value: unknown): string {
  if (typeof value === 'number' && Number.isFinite(value)) return String(value);
  return typeof value === 'string' ? value.trim() : '';
}

function optionalText(value: unknown): string | undefined {
  return typeof value === 'string' ? value : undefined;
}

function normalizeKind(value: unknown): UiComponentKind {
  const kind = clean(value).toLowerCase();
  if (kind === 'component' || kind === 'html') return kind;
  return 'form';
}

function normalizeTags(value: unknown): string[] {
  const raw: unknown[] = Array.isArray(value)
    ? value
    : typeof value === 'string'
      ? value.split(/[,，]/)
      : [];
  const seen = new Set<string>();
  const tags: string[] = [];
  for (const entry of raw) {
    const tag = clean(entry);
    if (!tag || seen.has(tag)) continue;
    seen.add(tag);
    tags.push(tag);
  }
  return tags;
}

function normalizeAgentNames(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  const names: string[] = [];
  for (const entry of value) {
    if (typeof entry === 'string') {
      const name = entry.trim();
      if (name && !names.includes(name)) names.push(name);
      continue;
    }
    const record = asRecord(entry);
    if (!record) continue;
    const name = clean(record.name) || clean(record.agentName) || clean(record.key) || clean(record.id);
    if (name && !names.includes(name)) names.push(name);
  }
  return names;
}

function normalizeActionFields(value: unknown): Record<string, string> | undefined {
  const record = asRecord(value);
  if (!record) return undefined;
  const fields: Record<string, string> = {};
  for (const [key, rawValue] of Object.entries(record)) {
    const fieldKey = key.trim();
    if (!fieldKey) continue;
    if (typeof rawValue === 'string') {
      fields[fieldKey] = rawValue;
    } else if (typeof rawValue === 'number') {
      fields[fieldKey] = String(rawValue);
    }
  }
  return Object.keys(fields).length ? fields : undefined;
}

function normalizeActions(value: unknown): UiComponentAction[] | undefined {
  if (!Array.isArray(value)) return undefined;
  const actions: UiComponentAction[] = [];
  for (const entry of value) {
    const record = asRecord(entry);
    if (!record) continue;
    const name = clean(record.name);
    const label = clean(record.label) || name;
    const fields = normalizeActionFields(record.fields);
    actions.push(fields ? { name, label, fields } : { name, label });
  }
  return actions;
}

function countValue(value: unknown): number {
  if (Array.isArray(value)) return value.length;
  if (typeof value === 'number' && Number.isFinite(value)) return value;
  if (typeof value === 'string' && value.trim() && Number.isFinite(Number(value))) return Number(value);
  return 0;
}

/** TTL is numeric only; null / "" / NaN from the API are treated as "not set". */
function normalizeTtlSeconds(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isFinite(value) ? value : undefined;
}

function normalizeUiComponent(raw: any): UiComponent {
  const record: RawRecord = asRecord(raw) ?? {};
  const key = clean(record.key);
  const id = clean(record.id) || clean(record._id) || key;
  const name = clean(record.name) || clean(record.title) || key || '未命名组件';
  const title = clean(record.title) || undefined;
  const description = optionalText(record.description);
  const html = typeof record.html === 'string' ? record.html : undefined;
  const schema = asRecord(record.schema) ?? undefined;
  const actions = normalizeActions(record.actions);
  const tags = normalizeTags(record.tags);
  const layer: UiComponentLayer = clean(record.layer).toUpperCase() === 'L2' ? 'L2' : 'L3';
  const sourceAgent =
    clean(record.sourceAgent) || clean(record.source_agent) || clean(record.source) || undefined;
  const versionRaw = record.version;
  const version =
    typeof versionRaw === 'number' && Number.isFinite(versionRaw)
      ? versionRaw
      : typeof versionRaw === 'string' && versionRaw.trim() && Number.isFinite(Number(versionRaw))
        ? Number(versionRaw)
        : undefined;
  const createdAt = clean(record.createdAt) || clean(record.created_at) || clean(record.created) || undefined;
  const updatedAt = clean(record.updatedAt) || clean(record.updated_at) || clean(record.updated) || undefined;
  const usedBy = normalizeAgentNames(record.usedBy ?? record.used_by);
  const usageRaw = record.usageCount ?? record.usage_count;
  const usageCount = typeof usageRaw === 'number' && Number.isFinite(usageRaw) ? usageRaw : undefined;
  const ttlSeconds = normalizeTtlSeconds(record.ttlSeconds);

  return {
    id,
    key,
    name,
    title,
    description,
    kind: normalizeKind(record.kind),
    display: clean(record.display).toLowerCase() === 'drawer' ? 'drawer' : 'inline',
    schema,
    actions,
    html,
    tags,
    ttlSeconds,
    layer,
    sourceAgent,
    version,
    createdAt,
    updatedAt,
    usedBy: usedBy.length ? usedBy : undefined,
    usageCount,
  };
}

function unwrapUiPayload(raw: any): any {
  if (Array.isArray(raw)) return raw;
  const record = asRecord(raw);
  if (!record) return raw;
  if ('items' in record) return record;
  if (record.data !== undefined && record.data !== null && typeof record.data === 'object') return record.data;
  return record;
}

function pickComponentPayload(raw: any): any {
  const record = asRecord(raw);
  if (!record) return raw;
  for (const field of ['item', 'component', 'uiComponent']) {
    const candidate = asRecord(record[field]);
    if (candidate) return candidate;
  }
  return record;
}

function normalizeComponentList(raw: any): UiComponent[] {
  const payload = unwrapUiPayload(raw);
  const rows: any[] = Array.isArray(payload)
    ? payload
    : Array.isArray(payload?.items)
      ? payload.items
      : [];
  return rows.filter((row) => asRecord(row) !== null).map(normalizeUiComponent);
}

/** Project the full component record onto the export / draft shape (no id or usage stats). */
function draftFromComponent(component: UiComponent): UiComponentDraft {
  return {
    key: component.key,
    name: component.name,
    title: component.title,
    description: component.description,
    kind: component.kind,
    display: component.display,
    schema: component.schema,
    actions: component.actions,
    html: component.html ?? '',
    tags: component.tags,
    ttlSeconds: component.ttlSeconds,
  };
}

function normalizeImportResult(raw: any): UiComponentImportResult {
  const payload: RawRecord = asRecord(unwrapUiPayload(raw)) ?? {};
  const result: UiComponentImportResult = {
    imported: countValue(payload.imported),
    updated: countValue(payload.updated),
    skipped: countValue(payload.skipped),
    items: [],
  };
  if (Array.isArray(payload.items)) {
    result.items = payload.items.filter((row: unknown) => asRecord(row) !== null).map(normalizeUiComponent);
  }
  return result;
}

/* -------------------------------------------------------------------------- */
/* API                                                                       */
/* -------------------------------------------------------------------------- */

/**
 * `GET /api/ui-components` (optional `q` / `kind` filters).
 *
 * The backend may answer with a bare array or `{items, total}`; this function
 * always resolves to the normalized `UiComponent[]` array.
 */
export async function listUiComponents(params: { q?: string; kind?: string } = {}): Promise<UiComponent[]> {
  const query: Record<string, string> = {};
  if (typeof params.q === 'string' && params.q.trim()) query.q = params.q.trim();
  if (typeof params.kind === 'string' && params.kind.trim()) query.kind = params.kind.trim();
  const { data } = await apiClient.get<any>('/api/ui-components', { params: query });
  return normalizeComponentList(data);
}

/** `GET /api/ui-components/{id}` */
export async function getUiComponent(id: string): Promise<UiComponent> {
  const { data } = await apiClient.get<any>(`/api/ui-components/${encodeURIComponent(id)}`);
  const payload = pickComponentPayload(unwrapUiPayload(data));
  return normalizeUiComponent(payload);
}

/** `POST /api/ui-components` */
export async function createUiComponent(payload: UiComponentInput): Promise<UiComponent> {
  const { data } = await apiClient.post<any>('/api/ui-components', payload);
  const created = pickComponentPayload(unwrapUiPayload(data));
  return normalizeUiComponent(created);
}

/**
 * `PUT /api/ui-components/{id}`.
 * The server owns `id` / `key`; callers must not try to change them.
 */
export async function updateUiComponent(id: string, payload: UiComponentInput): Promise<UiComponent> {
  const { data } = await apiClient.put<any>(`/api/ui-components/${encodeURIComponent(id)}`, payload);
  const updated = pickComponentPayload(unwrapUiPayload(data));
  return normalizeUiComponent(updated);
}

/** `DELETE /api/ui-components/{id}`. A 409 response carries the referencing agents. */
export async function deleteUiComponent(id: string): Promise<void> {
  await apiClient.delete(`/api/ui-components/${encodeURIComponent(id)}`);
}

/**
 * `POST /api/ui-components/import-from-agent` `{agentId}`.
 * Imports the published pages of an Agent into the component library.
 */
export async function importUiComponentsFromAgent(agentId: string): Promise<UiComponentImportResult> {
  const { data } = await apiClient.post<any>('/api/ui-components/import-from-agent', { agentId });
  return normalizeImportResult(data);
}

/**
 * `POST /api/ui-components/ai-generate`
 * Returns an unsaved draft; callers must open it in the editor and let the user
 * review / save explicitly (this function never persists anything).
 */
export async function aiGenerateUiComponent(payload: UiComponentAiGenerateInput): Promise<UiComponentAiGenerateResult> {
  const body: RawRecord = { prompt: payload.prompt };
  if (payload.kind) body.kind = payload.kind;
  if (payload.display) body.display = payload.display;
  if (typeof payload.agentId === 'string' && payload.agentId.trim()) body.agentId = payload.agentId.trim();
  if (typeof payload.currentHtml === 'string' && payload.currentHtml) body.currentHtml = payload.currentHtml;
  const { data } = await apiClient.post<any>('/api/ui-components/ai-generate', body, { timeout: 240000 });
  const record: RawRecord = asRecord(unwrapUiPayload(data)) ?? {};
  const rawDraft: RawRecord = asRecord(record.draft) ?? {};
  const rawModel = record.model;
  const modelRecord = asRecord(rawModel);
  let model: UiComponentAiModelInfo | undefined;
  if (typeof rawModel === 'string' && rawModel.trim()) model = rawModel.trim();
  else if (modelRecord) model = modelRecord as UiComponentAiModelInfo;
  return {
    ok: record.ok !== false,
    draft: draftFromComponent(normalizeUiComponent(rawDraft)),
    model,
  };
}

/** `POST /api/ui-components/import` — paste HTML, a raw component or an export bundle. */
export async function importUiComponent(payload: UiComponentImportPayload): Promise<UiComponentImportResult> {
  const body: RawRecord = {};
  if (payload.bundle) {
    // Current admin-api reads the bundle fields at the top level (`format` + `component`);
    // send them alongside the `bundle` wrapper so either request shape is accepted.
    body.bundle = payload.bundle;
    body.format = payload.bundle.format;
    body.component = payload.bundle.component;
  } else {
    if (typeof payload.html !== 'string') throw new Error('导入需要提供 html 或 bundle');
    body.html = payload.html;
    if (payload.key !== undefined) body.key = payload.key;
    if (payload.name !== undefined) body.name = payload.name;
    if (payload.title !== undefined) body.title = payload.title;
    if (payload.description !== undefined) body.description = payload.description;
    if (payload.kind !== undefined) body.kind = payload.kind;
    if (payload.display !== undefined) body.display = payload.display;
    if (payload.ttlSeconds !== undefined) body.ttlSeconds = payload.ttlSeconds;
  }
  if (payload.overwrite !== undefined) body.overwrite = payload.overwrite;
  const { data } = await apiClient.post<any>('/api/ui-components/import', body);
  return normalizeImportResult(data);
}

/** `GET /api/ui-components/{id}/export` — returns the versioned export bundle. */
export async function exportUiComponent(id: string): Promise<UiComponentExportResult> {
  const { data } = await apiClient.get<any>(`/api/ui-components/${encodeURIComponent(id)}/export`);
  const record: RawRecord = asRecord(unwrapUiPayload(data)) ?? {};
  const rawComponent: RawRecord = asRecord(record.component) ?? {};
  return {
    format: clean(record.format) || 'movo-ui-component@1',
    exportedAt: clean(record.exportedAt) || clean(record.exported_at),
    component: draftFromComponent(normalizeUiComponent(rawComponent)),
  };
}
