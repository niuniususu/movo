import { t, useLocale } from '@/composables/i18n';
import type { HotNote, HotNotesMedia } from '@/api/hot-notes';

export function downloadedImageCount(note: HotNote): number {
  return (note.media || []).filter((item) => item.downloaded && item.kind === 'image').length;
}

export function totalInteractions(note: HotNote): number {
  const stats = note.stats || {};
  return (Number(stats.liked) || 0) + (Number(stats.collected) || 0) + (Number(stats.commented) || 0);
}

export function formatCount(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return '—';
  try {
    return new Intl.NumberFormat(useLocale().locale.value, { notation: 'compact', maximumFractionDigits: 1 }).format(Number(value));
  } catch {
    return String(value);
  }
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '—';
  try {
    return new Intl.DateTimeFormat(useLocale().locale.value, { year: 'numeric', month: 'short', day: 'numeric' }).format(date);
  } catch {
    return value.slice(0, 10);
  }
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '—';
  try {
    return new Intl.DateTimeFormat(useLocale().locale.value, {
      year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit',
    }).format(date);
  } catch {
    return value;
  }
}

export function sourceKind(sources: string[]): 'link' | 'keyword' | 'both' {
  const hasKeyword = (sources || []).includes('keyword');
  const hasLink = (sources || []).includes('link');
  if (hasKeyword && hasLink) return 'both';
  if (hasKeyword) return 'keyword';
  return 'link';
}

export function sourceLabel(sources: string[]): string {
  return t(`hotNotes.source.${sourceKind(sources)}`);
}

export function coverMedia(note: HotNote): HotNotesMedia | undefined {
  const images = (note.media || []).filter((item) => item.downloaded && item.kind === 'image');
  return images.find((item) => item.role === 'cover') || images[0];
}

export function authorInitial(note: HotNote): string {
  const name = String(note.author?.nickname || '').trim();
  return name ? name.slice(0, 1) : '·';
}

export function safeFilename(value: string): string {
  const cleaned = String(value || '').replace(/[\\/:*?"<>|｜\u0000-\u001f]+/g, '_').replace(/\s+/g, ' ').trim().slice(0, 60);
  return cleaned || 'hot-note';
}
