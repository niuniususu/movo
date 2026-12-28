import { apiClient } from './client';

export interface KnowledgeRetrievalTestPayload {
  query: string;
  knowledgeBaseId?: string;
  documentIds?: string[];
  topN?: number;
  rerank?: boolean | null;
}

export interface KnowledgeRetrievalHit {
  documentId: string;
  chunkId: string;
  chunkStage: string;
  generationId: string;
  documentName: string;
  knowledgeBaseId: string;
  titlePath: string[];
  pageNo: number | string | null;
  contentType: string;
  snippet: string;
  sourceAnchor: Record<string, unknown>;
  sourceChunkIds: string[];
  channels: string[];
  score: number;
  distance: number | null;
  rerankScore: number | null;
  fusionScore: number | null;
  rankScore: number;
  matchType: string;
  ordinal: number;
}

export interface KnowledgeRetrievalScope {
  knowledgeBaseId: string;
  documentIds: string[];
  documentsInScope: number;
  indexedDocumentsInScope: number;
}

export type KnowledgeRetrievalNoHitReason =
  | ''
  | 'scope_empty'
  | 'no_indexed_documents'
  | 'results_outside_tenant_scope'
  | 'no_match'
  | 'unknown';

export interface KnowledgeRetrievalDiagnostics {
  status: 'hit' | 'no_hits';
  reason: KnowledgeRetrievalNoHitReason;
  droppedResults: number;
}

export interface KnowledgeRetrievalTestResult {
  query: string;
  retrievalMode: string;
  topN: number;
  durationMs: number;
  total: number;
  upstreamTotal: number;
  scope: KnowledgeRetrievalScope;
  diagnostics: KnowledgeRetrievalDiagnostics;
  items: KnowledgeRetrievalHit[];
}

export type CitationVerificationStatus = 'passed' | 'lost' | 'unverified';
export type CitationAnswerOutcome = CitationVerificationStatus | 'no_reference';
export type CitationAnchorStatus = 'matched' | 'not_provided' | 'mismatch' | 'unavailable' | string;

export interface KnowledgeCitationAuditItem {
  citationId: string;
  documentId: string;
  chunkId: string;
  title: string;
  documentName: string;
  snippet: string;
  channels: string[];
  attribution: string;
  storedCitationStatus: string;
  status: CitationVerificationStatus;
  reason: string;
  anchorStatus: CitationAnchorStatus;
  anchorMismatches: string[];
  citedAnchor: Record<string, unknown>;
  actualAnchor: Record<string, unknown> | null;
  pageNo: number | string | null;
  documentStatus: string;
  chunkStage: string;
}

export interface KnowledgeCitationAuditAnswer {
  id: string;
  messageId: string;
  sessionId: string;
  sessionTitle: string;
  userId: string;
  createdAt: string | null;
  excerpt: string;
  contentLength: number;
  outcome: CitationAnswerOutcome;
  citationCount: number;
  counts: { passed: number; lost: number; unverified: number };
  referenceCount: number;
  candidateSourceCount: number;
  citations: KnowledgeCitationAuditItem[];
}

export interface KnowledgeCitationAuditSummary {
  answers: number;
  answersWithReferences: number;
  answersWithoutReferences: number;
  answersPassed: number;
  answersLost: number;
  answersUnverified: number;
  citations: number;
  passed: number;
  lost: number;
  unverified: number;
  candidateSources: number;
}

export interface KnowledgeCitationAuditResult {
  generatedAt: string | null;
  window: { limit: number; sessionId: string; examinedAnswers: number };
  summary: KnowledgeCitationAuditSummary;
  answers: KnowledgeCitationAuditAnswer[];
  limitations: string[];
}

export async function runKnowledgeRetrievalTest(payload: KnowledgeRetrievalTestPayload) {
  const { data } = await apiClient.post<KnowledgeRetrievalTestResult>('/api/knowledge/retrieval/test', payload, { timeout: 60000 });
  return data;
}

export async function fetchKnowledgeCitationAudit(params: { limit?: number; sessionId?: string } = {}) {
  const { data } = await apiClient.get<KnowledgeCitationAuditResult>('/api/knowledge/citations/audit', {
    params: { limit: params.limit ?? 20, ...(params.sessionId ? { sessionId: params.sessionId } : {}) },
    timeout: 60000,
  });
  return data;
}
