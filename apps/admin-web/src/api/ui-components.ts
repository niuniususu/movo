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
  layer?: UiComponentLayer;
}

export interface UiComponentImportResult {
  imported: number;
  updated: number;
  skipped: number;
  items?: UiComponent[];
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
  const payload: RawRecord = asRecord(unwrapUiPayload(data)) ?? {};
  const result: UiComponentImportResult = {
    imported: countValue(payload.imported),
    updated: countValue(payload.updated),
    skipped: countValue(payload.skipped),
  };
  if (Array.isArray(payload.items)) {
    result.items = payload.items.filter((row: unknown) => asRecord(row) !== null).map(normalizeUiComponent);
  }
  return result;
}
