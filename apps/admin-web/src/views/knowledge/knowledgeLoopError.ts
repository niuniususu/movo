import { t } from '@/composables/i18n';

/** Translate a knowledge-loop API error, preferring server error codes over raw text. */
export function knowledgeLoopErrorText(error: unknown, fallbackKey: string): string {
  const axiosLike = error as { response?: { data?: { detail?: unknown } }; message?: string } | null;
  const detail = axiosLike?.response?.data?.detail;
  if (typeof detail === 'string' && detail.trim()) return detail;
  if (detail && typeof detail === 'object' && !Array.isArray(detail)) {
    const record = detail as { code?: unknown; message?: unknown };
    const code = String(record.code || '').trim();
    if (code) {
      const key = `knowledgeLoop.error.${code}`;
      const translated = t(key);
      if (translated !== key) return translated;
    }
    if (typeof record.message === 'string' && record.message.trim()) return record.message;
  }
  if (Array.isArray(detail) && detail.length) {
    const messages = detail
      .map((item) => (item && typeof item === 'object' ? String((item as { msg?: unknown }).msg || '') : String(item || '')))
      .filter(Boolean);
    if (messages.length) return messages.join('; ');
  }
  const message = String(axiosLike?.message || '').trim();
  if (message) return message;
  return t(fallbackKey);
}
