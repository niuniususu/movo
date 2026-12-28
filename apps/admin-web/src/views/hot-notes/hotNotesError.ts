import axios from 'axios';
import { t } from '@/composables/i18n';

export function hotNotesCodeText(code: string, fallback = ''): string {
  if (!code) return fallback || t('hotNotes.errors.unknown');
  const key = `hotNotes.errors.${code}`;
  const translated = t(key);
  if (translated !== key) return translated;
  return fallback || t('hotNotes.errors.unknown');
}

export function hotNotesErrorText(error: unknown): string {
  if (axios.isAxiosError(error)) {
    if (error.code === 'ECONNABORTED' || error.code === 'ETIMEDOUT') return t('hotNotes.errors.timeout');
    if (!error.response) return t('hotNotes.errors.network');
    const status = error.response.status;
    const detail = (error.response.data as { detail?: unknown } | undefined)?.detail;
    if (status === 401) return t('hotNotes.errors.unauthorized');
    if (typeof detail === 'string') return detail;
    if (Array.isArray(detail)) return t('hotNotes.errors.validation');
    if (detail && typeof detail === 'object') {
      const payload = detail as { code?: unknown; message?: unknown };
      if (typeof payload.code === 'string') {
        return hotNotesCodeText(payload.code, typeof payload.message === 'string' ? payload.message : '');
      }
    }
    return t('hotNotes.errors.unknown');
  }
  if (error instanceof Error && error.message) return error.message;
  return t('hotNotes.errors.unknown');
}
