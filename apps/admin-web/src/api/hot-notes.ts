import { apiClient } from './client';

export type HotNotesSort = 'general' | 'popular' | 'latest';
export type HotNotesNoteType = 'all' | 'image' | 'video';

export interface HotNotesSettings {
  signUrl: string;
  proxyUrl: string;
  requestTimeoutSeconds: number;
  requestDelaySeconds: number;
  maxSearchNotes: number;
  cookieConfigured: boolean;
  cookieMasked: string;
  updatedAt: string;
}

export interface HotNotesSettingsInput {
  cookie: string;
  clearCookie?: boolean;
  signUrl: string;
  proxyUrl: string;
  requestTimeoutSeconds: number;
  requestDelaySeconds: number;
  maxSearchNotes: number;
}

export interface HotNotesMedia {
  id: string;
  kind: 'image' | 'video' | string;
  role: 'cover' | 'image' | 'video' | string;
  ordinal: number;
  mime: string;
  size: number;
  sha256: string;
  downloaded: boolean;
  error: string;
  url: string;
}

export interface HotNoteAuthor {
  id?: string;
  nickname?: string;
  avatarUrl?: string;
}

export interface HotNoteStats {
  liked?: number | null;
  collected?: number | null;
  commented?: number | null;
  shared?: number | null;
}

export interface HotNote {
  id: string;
  platform: string;
  noteId: string;
  sourceUrl: string;
  title: string;
  description: string;
  noteType: string;
  author: HotNoteAuthor;
  tags: string[];
  stats: HotNoteStats;
  rawStats: Record<string, string | null>;
  publishedAt: string | null;
  updatedAt: string | null;
  media: HotNotesMedia[];
  sources: string[];
  keywords: string[];
  collectedAt: string;
  lastCollectedAt: string;
  collectedBy: string;
  downloadFailed: number;
}

export interface LinkIngestInput {
  text: string;
  downloadMedia: boolean;
}

export interface LinkIngestResponse {
  note: HotNote;
  duplicate: boolean;
}

export interface SearchCollectInput {
  keyword: string;
  sort: HotNotesSort;
  noteType: HotNotesNoteType;
  page: number;
  limit: number;
  downloadMedia: boolean;
}

export interface SearchFailure {
  noteId: string;
  title: string;
  code: string;
  message: string;
}

export interface SearchJob {
  keyword: string;
  sort: HotNotesSort;
  noteType: HotNotesNoteType;
  page: number;
  requested: number;
  limit: number;
  searchReturned: number;
  collected: number;
  created: number;
  updated: number;
  failed: number;
  failures: SearchFailure[];
}

export interface SearchCollectResponse {
  job: SearchJob;
  items: HotNote[];
}

interface SettingsEnvelope { settings: HotNotesSettings; }
interface NotesEnvelope { items: HotNote[]; }
interface NoteEnvelope { note: HotNote; }

export async function fetchHotNotesSettings(): Promise<HotNotesSettings> {
  const { data } = await apiClient.get<SettingsEnvelope>('/api/hot-notes/settings', { timeout: 15000 });
  return data.settings;
}

export async function updateHotNotesSettings(payload: HotNotesSettingsInput): Promise<HotNotesSettings> {
  const { data } = await apiClient.put<SettingsEnvelope>('/api/hot-notes/settings', payload, { timeout: 30000 });
  return data.settings;
}

export async function ingestHotNoteLink(payload: LinkIngestInput): Promise<LinkIngestResponse> {
  const { data } = await apiClient.post<LinkIngestResponse>('/api/hot-notes/ingest-link', payload, { timeout: 600000 });
  return data;
}

export async function searchHotNotes(payload: SearchCollectInput): Promise<SearchCollectResponse> {
  const { data } = await apiClient.post<SearchCollectResponse>('/api/hot-notes/search', payload, { timeout: 900000 });
  return data;
}

export async function fetchHotNotes(limit = 100): Promise<HotNote[]> {
  const { data } = await apiClient.get<NotesEnvelope>('/api/hot-notes/notes', { params: { limit }, timeout: 20000 });
  return data.items || [];
}

export async function fetchHotNote(recordId: string): Promise<HotNote> {
  const { data } = await apiClient.get<NoteEnvelope>(`/api/hot-notes/notes/${encodeURIComponent(recordId)}`, { timeout: 20000 });
  return data.note;
}

export async function deleteHotNote(recordId: string): Promise<void> {
  await apiClient.delete(`/api/hot-notes/notes/${encodeURIComponent(recordId)}`, { timeout: 30000 });
}

export async function fetchHotNoteMedia(recordId: string, mediaId: string): Promise<Blob> {
  const { data } = await apiClient.get<Blob>(`/api/hot-notes/notes/${encodeURIComponent(recordId)}/media/${encodeURIComponent(mediaId)}`, {
    responseType: 'blob', timeout: 120000,
  });
  return data;
}

export async function fetchHotNoteArchive(recordId: string): Promise<Blob> {
  const { data } = await apiClient.get<Blob>(`/api/hot-notes/notes/${encodeURIComponent(recordId)}/media.zip`, {
    responseType: 'blob', timeout: 180000,
  });
  return data;
}
