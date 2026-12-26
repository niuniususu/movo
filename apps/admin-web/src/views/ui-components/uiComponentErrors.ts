/**
 * Error extraction for UI component API calls.
 *
 * FastAPI `detail` may be a string, a validation-error array, or an object that
 * also carries the referencing Agent list for a 409 delete conflict.
 */
export interface UiComponentErrorInfo {
  status?: number;
  message: string;
  agents: string[];
}

function namesFrom(value: unknown): string[] {
  const names: string[] = [];
  const push = (raw: unknown) => {
    if (typeof raw === 'string') {
      for (const part of raw.split(/[,，、;；\n]/)) {
        const name = part.trim();
        if (name && !names.includes(name)) names.push(name);
      }
      return;
    }
    if (raw && typeof raw === 'object') {
      const record = raw as Record<string, unknown>;
      const name =
        (typeof record.name === 'string' && record.name.trim()) ||
        (typeof record.agentName === 'string' && record.agentName.trim()) ||
        (typeof record.key === 'string' && record.key.trim()) ||
        (typeof record.id === 'string' && record.id.trim()) ||
        '';
      if (name && !names.includes(name)) names.push(name);
    }
  };
  if (Array.isArray(value)) value.forEach(push);
  else push(value);
  return names;
}

export function readUiComponentError(error: unknown, fallback: string): UiComponentErrorInfo {
  const response = (error as any)?.response;
  const status = typeof response?.status === 'number' ? response.status : undefined;
  const payload = response?.data;
  if (typeof payload === 'string') {
    return { status, message: payload.trim() || fallback, agents: [] };
  }

  const record = payload && typeof payload === 'object' ? (payload as Record<string, unknown>) : {};
  let detail: unknown = record.detail ?? record.message ?? record.error ?? record.msg;
  let agentsSource: unknown =
    record.agents ?? record.referencedAgents ?? record.referenced_agents ?? record.usedBy;

  if (detail && typeof detail === 'object' && !Array.isArray(detail)) {
    const detailRecord = detail as Record<string, unknown>;
    agentsSource = agentsSource ?? detailRecord.agents ?? detailRecord.referencedAgents ?? detailRecord.referenced_agents;
    detail = detailRecord.message ?? detailRecord.msg ?? detailRecord.detail ?? detailRecord.error ?? '';
  }

  let message = '';
  if (Array.isArray(detail)) {
    message = detail
      .map((item) => {
        if (typeof item === 'string') return item;
        if (item && typeof item === 'object') {
          const entry = item as Record<string, unknown>;
          return (
            (typeof entry.msg === 'string' && entry.msg) ||
            (typeof entry.message === 'string' && entry.message) ||
            JSON.stringify(item)
          );
        }
        return String(item ?? '');
      })
      .filter(Boolean)
      .join('；');
  } else if (typeof detail === 'string') {
    message = detail.trim();
  }

  if (!message) {
    const rawMessage = typeof (error as any)?.message === 'string' ? (error as any).message : '';
    if (rawMessage && !/^Request failed with status code \d+$/i.test(rawMessage)) message = rawMessage;
  }

  return { status, message: message || fallback, agents: namesFrom(agentsSource) };
}
