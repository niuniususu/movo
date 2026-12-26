import type {
  BusinessAgent,
  BusinessAgentPage,
  BusinessAgentSubAgent,
  ToolCatalogItem,
} from '@/api/business-agents';

/**
 * The slice of a business agent the pipeline wizard edits. It is a closed set
 * on purpose: shared fields (flows, uiBindings, icon, cards, entry, ...) are
 * never lifted into the draft and therefore cannot be clobbered by a save.
 */
export interface PipelineDraft {
  name: string;
  key: string;
  description: string;
  instructions: string;
  modelInstanceId: string;
  toolAllowlist: string[];
  pages: BusinessAgentPage[];
  /** Empty = inherit every enabled organization plugin; non-empty = only these ids. */
  pluginIds: string[];
  skillIds: string[];
  defaultSkillId: string;
  subAgents: BusinessAgentSubAgent[];
}

export type PipelineStep = 0 | 1 | 2 | 3 | 4;
export type PluginMode = 'inherit' | 'custom';

export const PIPELINE_PAGE_LIMIT = 20;
export const PIPELINE_KEY_RE = /^[a-z][a-z0-9_-]{1,47}$/;
export const PIPELINE_DESCRIPTION_SOFT_LIMIT = 200;
export const PIPELINE_DELEGATE_TOOL = 'call_business_agent';

/** Deep clone for plain JSON data (pages, actions, schemas, bindings). */
export function cloneValue<T>(value: T): T {
  if (value === undefined) return value;
  return JSON.parse(JSON.stringify(value ?? null)) as T;
}

export function uniqueStrings(values: Array<string | null | undefined>): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const raw of values) {
    const value = String(raw ?? '').trim();
    if (!value || seen.has(value)) continue;
    seen.add(value);
    out.push(value);
  }
  return out;
}

/** Extract the editable draft from the full agent document returned by GET. */
export function draftFromAgent(agent: BusinessAgent): PipelineDraft {
  return {
    name: agent.name || '',
    key: agent.key || '',
    description: agent.description || '',
    instructions: agent.instructions || '',
    modelInstanceId: agent.modelInstanceId || '',
    toolAllowlist: uniqueStrings(agent.toolAllowlist || []),
    pages: cloneValue(Array.isArray(agent.pages) ? agent.pages : []).map((page) => {
      // Keep every stored field (including future ones); only fill the id/title
      // fallbacks the rest of the wizard reads.
      return { ...page, id: String(page.id || ''), title: String(page.title || '') } as BusinessAgentPage;
    }),
    pluginIds: uniqueStrings(agent.pluginIds || []),
    skillIds: uniqueStrings(agent.skillIds || []),
    defaultSkillId: agent.defaultSkillId || '',
    subAgents: (Array.isArray(agent.subAgents) ? agent.subAgents : []).map((item) => ({
      key: String(item?.key || ''),
      description: String(item?.description || ''),
    })),
  };
}

export function isDraftDirty(draft: PipelineDraft, original: PipelineDraft): boolean {
  return JSON.stringify(draft) !== JSON.stringify(original);
}

export function isPluginCatalogItem(item: ToolCatalogItem): boolean {
  return item.layer === 'plugin' || String(item.source || '').startsWith('plugin:');
}

/**
 * Names that represent one catalog tool in `agent.toolAllowlist`:
 * - base platform tools: allowlistName / controlName / key (all the internal tool name)
 * - business HTTP tools: the compiled `askai_http_*` name
 * - business MCP tools: every compiled name in `compiledNames`
 * - plugin tools: none (plugin tools are controlled by the plugin binding, not the allowlist)
 */
export function toolAllowlistNames(item: ToolCatalogItem): string[] {
  if (isPluginCatalogItem(item)) return [];
  const candidates: Array<string | null | undefined> = [
    item.allowlistName,
    item.controlName,
    item.compiledName,
    ...(Array.isArray(item.compiledNames) ? item.compiledNames : []),
  ];
  const names = uniqueStrings(candidates);
  if (names.length) return names;
  return item.key ? [item.key] : [];
}

/** Dedicated agent-as-tool name compiled for a sub-agent binding. */
export function delegateToolName(key: string): string {
  return `delegate_to_${String(key || '').trim().replace(/-/g, '_')}`;
}

/** Display label for a catalog key used by AI suggestions. */
export function toolDisplayName(item: ToolCatalogItem): string {
  return item.name || item.label || item.key;
}
