import { apiClient } from './client';

export type ParsingProvider = 'docling' | 'mineru_api' | 'mineru_self_hosted' | 'auto';

export interface MinerUApiSettings {
  enabled: boolean;
  baseUrl: string;
  apiKey?: string;
  clearApiKey?: boolean;
  apiKeyConfigured?: boolean;
  apiKeyMasked?: string;
  modelVersion: string;
  language: string;
  ocrMode: 'auto' | 'txt' | 'ocr';
  enableFormula: boolean;
  enableTable: boolean;
  pollTimeoutSeconds: number;
}

export interface MinerUSelfHostedSettings {
  enabled: boolean;
  baseUrl: string;
  apiKey?: string;
  clearApiKey?: boolean;
  apiKeyConfigured?: boolean;
  apiKeyMasked?: string;
  tier: 'auto' | 'flash' | 'basic' | 'standard' | 'advanced';
  ocrMode: 'auto' | 'txt' | 'ocr';
  pollTimeoutSeconds: number;
}

export interface ParsingSettings {
  provider: ParsingProvider;
  fallbackEnabled: boolean;
  mineruApi: MinerUApiSettings;
  mineruSelfHosted: MinerUSelfHostedSettings;
  mineruWebuiUrl: string;
  updatedAt?: string;
}

export interface ParsingSettingsResponse {
  settings: ParsingSettings;
}

export interface ParsingRawChunk {
  chunkId?: string;
  ordinal?: number;
  text?: string;
  [key: string]: any;
}

export interface ParsingWorkbenchResult {
  markdown: string;
  raw: Record<string, any>;
  rawChunks: ParsingRawChunk[];
  ragChunks: ParsingRawChunk[];
  parser: string;
  markdownChars: number;
}

export async function fetchParsingSettings(): Promise<ParsingSettings> {
  const { data } = await apiClient.get<ParsingSettingsResponse>('/api/parsing/settings');
  return data.settings;
}

export async function updateParsingSettings(payload: ParsingSettings): Promise<ParsingSettings> {
  const { data } = await apiClient.put<ParsingSettingsResponse>('/api/parsing/settings', payload, { timeout: 30000 });
  return data.settings;
}

export async function runParsingWorkbench(file: File, parser: string): Promise<ParsingWorkbenchResult> {
  const form = new FormData();
  form.append('file', file, file.name);
  form.append('parser', parser || '');
  const { data } = await apiClient.post<ParsingWorkbenchResult>('/api/parsing/workbench/parse', form, { timeout: 300000 });
  return data;
}
