/**
 * Pure checks that keep knowledge tool allowlisting and knowledge bindings aligned.
 * The allowlist semantics mirror chat-api's profile compiler: an empty allowlist
 * admits every non-restricted platform tool, a non-empty one is authoritative.
 */
export const KNOWLEDGE_SEARCH_TOOL = 'knowledge_search';
export const KNOWLEDGE_READ_TOOL = 'knowledge_read_document';

export interface KnowledgeBindingFields {
  toolAllowlist?: string[] | null;
  knowledgeBaseIds?: string[] | null;
  knowledgeQaEnabled?: boolean | null;
}

export type KnowledgeBindingWarningCode = 'scope_too_broad' | 'knowledge_search_not_allowlisted';

export interface KnowledgeBindingWarning {
  code: KnowledgeBindingWarningCode;
}

function normalizedNames(values: string[] | null | undefined): string[] {
  const seen = new Set<string>();
  const names: string[] = [];
  for (const raw of values || []) {
    const value = String(raw ?? '').trim();
    if (!value || seen.has(value)) continue;
    seen.add(value);
    names.push(value);
  }
  return names;
}

export function knowledgeBindingWarnings(fields: KnowledgeBindingFields): KnowledgeBindingWarning[] {
  const allowlist = normalizedNames(fields.toolAllowlist);
  const knowledgeBases = normalizedNames(fields.knowledgeBaseIds);
  const qaEnabled = Boolean(fields.knowledgeQaEnabled);
  const hasAllowlist = allowlist.length > 0;
  const searchAllowed = !hasAllowlist || allowlist.includes(KNOWLEDGE_SEARCH_TOOL);
  const readAllowed = !hasAllowlist || allowlist.includes(KNOWLEDGE_READ_TOOL);
  const hasKnowledgeBases = knowledgeBases.length > 0;
  const explicitlyEnabled = allowlist.includes(KNOWLEDGE_SEARCH_TOOL) || allowlist.includes(KNOWLEDGE_READ_TOOL);
  const hasKnowledgeIntent = hasKnowledgeBases || qaEnabled || explicitlyEnabled;
  if (!hasKnowledgeIntent) return [];

  const warnings: KnowledgeBindingWarning[] = [];
  if ((hasKnowledgeBases || qaEnabled) && !searchAllowed) {
    warnings.push({ code: 'knowledge_search_not_allowlisted' });
  }
  if (!hasKnowledgeBases && (searchAllowed || readAllowed)) {
    warnings.push({ code: 'scope_too_broad' });
  }
  return warnings;
}
