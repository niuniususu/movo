import { MovoApiError, MovoConfigError, MovoProtocolError } from "./errors.js";
import type {
  MovoEvent,
  MovoMessage,
  PublicBusinessAgent,
  RunTerminalEvent,
  ToolAuth,
} from "./types.js";

const GATEWAY_PREFIX = "/askai-api";

export interface MovoClientOptions {
  /** MOVO origin, e.g. `http://localhost:3000` (or `http://localhost:3000/askai-api`). */
  baseUrl: string;
  /** User bearer token (without the `Bearer ` prefix). */
  token: string;
  /** Default business agent for `chat()` and `getBusinessAgent()`. */
  agentKey?: string;
  /** Default per-turn tool credentials for `chat()`. */
  toolAuth?: ToolAuth;
  /** Default conversation id for `chat()` (continues an existing conversation). */
  conversationId?: string;
  /** Extra headers sent with every request. */
  headers?: Record<string, string>;
  /** Custom fetch implementation (defaults to the global fetch, Node.js >= 18). */
  fetch?: typeof fetch;
}

export interface ChatInput {
  messages: MovoMessage[];
  /** Overrides the client-level `agentKey` for this turn. */
  agentKey?: string;
  /** Overrides the client-level `conversationId` for this turn. */
  conversationId?: string;
  /** Overrides the client-level `toolAuth` for this turn. */
  toolAuth?: ToolAuth;
  knowledgeQaEnabled?: boolean;
  knowledgeBaseIds?: string[];
  modelId?: string;
  model?: string;
  reasoningLevel?: string;
  outputSpec?: Record<string, unknown>;
  timezone?: string;
  /** Extra headers for this request. */
  headers?: Record<string, string>;
  /** Abort the HTTP request (and the stream). */
  signal?: AbortSignal;
  /** Called once per normalized event, in stream order. May be async; events are awaited sequentially. */
  onEvent?: (event: MovoEvent) => void | Promise<void>;
}

export type ChatStatus = "completed" | "cancelled" | "failed" | "incomplete";

export interface ChatResult {
  /** Every normalized v1 event received, in order. */
  events: MovoEvent[];
  /**
   * Final answer text: the authoritative `message.done.text` of the last
   * assistant message (or, if the stream ended mid-message, the deltas
   * accumulated after the last `message.done`).
   */
  text: string;
  status: ChatStatus;
  /** The single terminal run event, when the stream reached one. */
  terminal?: RunTerminalEvent;
  /** Conversation id (from the `X-Conversation-Id` response header). */
  conversationId?: string;
  /** Assistant message id (from the `X-Message-Id` response header). */
  messageId?: string;
  /** User turn id (from the `X-User-Message-Id` response header). */
  userMessageId?: string;
}

export interface GetAgentOptions {
  signal?: AbortSignal;
  headers?: Record<string, string>;
}

export interface MovoClient {
  /** API root actually used, e.g. `http://localhost:3000/askai-api`. */
  readonly apiBase: string;
  /** Run one chat turn against the normalized event API v1 and read its NDJSON stream. */
  chat(input: ChatInput): Promise<ChatResult>;
  /** Read the public info of a published (active) business agent. */
  getBusinessAgent(key?: string, options?: GetAgentOptions): Promise<PublicBusinessAgent>;
}

function normalizeApiBase(baseUrl: string): string {
  const trimmed = String(baseUrl ?? "").trim().replace(/\/+$/, "");
  if (!trimmed) {
    throw new MovoConfigError("baseUrl must not be empty (e.g. http://localhost:3000)");
  }
  return trimmed.endsWith(GATEWAY_PREFIX) ? trimmed : `${trimmed}${GATEWAY_PREFIX}`;
}

async function toApiError(response: Response): Promise<MovoApiError> {
  const status = response.status;
  let detail: unknown;
  let code = `http_${status}`;
  let message = `MOVO API request failed with HTTP ${status}`;
  let retryable: boolean | undefined;
  const text = await response.text().catch(() => "");
  if (text) {
    let parsed: unknown;
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = text;
    }
    detail = parsed;
    if (parsed && typeof parsed === "object" && "detail" in parsed) {
      const raw = (parsed as { detail?: unknown }).detail;
      if (typeof raw === "string") {
        code = raw;
        message = `MOVO API request failed with HTTP ${status}: ${raw}`;
      } else if (raw && typeof raw === "object") {
        const record = raw as Record<string, unknown>;
        if (typeof record.code === "string") code = record.code;
        if (typeof record.message === "string") message = record.message;
        if (typeof record.retryable === "boolean") retryable = record.retryable;
      }
    }
  }
  return new MovoApiError(message, { status, code, detail, retryable });
}

function isV1Event(value: unknown): value is MovoEvent {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const record = value as Record<string, unknown>;
  return (
    record.v === 1 &&
    typeof record.type === "string" &&
    record.type.length > 0 &&
    typeof record.seq === "number" &&
    Number.isFinite(record.seq) &&
    typeof record.ts === "number" &&
    Number.isFinite(record.ts)
  );
}

async function readNdjson(
  response: Response,
  onEvent: (event: MovoEvent) => void | Promise<void>,
): Promise<MovoEvent[]> {
  if (!response.body) {
    throw new MovoProtocolError("The server response has no readable body");
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  const events: MovoEvent[] = [];
  let buffer = "";

  const handleLine = async (line: string): Promise<void> => {
    const trimmed = line.trim();
    if (!trimmed) return; // heartbeat / blank separator line
    let parsed: unknown;
    try {
      parsed = JSON.parse(trimmed);
    } catch {
      throw new MovoProtocolError("Malformed NDJSON line from server", trimmed.slice(0, 200));
    }
    if (!isV1Event(parsed)) {
      throw new MovoProtocolError("Stream line is not a normalized v1 event", trimmed.slice(0, 200));
    }
    events.push(parsed);
    await onEvent(parsed);
  };

  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let index = buffer.indexOf("\n");
      while (index >= 0) {
        const line = buffer.slice(0, index);
        buffer = buffer.slice(index + 1);
        await handleLine(line);
        index = buffer.indexOf("\n");
      }
    }
    buffer += decoder.decode();
    if (buffer.trim()) await handleLine(buffer);
  } catch (error) {
    await reader.cancel().catch(() => undefined);
    throw error;
  } finally {
    reader.releaseLock();
  }
  return events;
}

function statusFromTerminal(terminal: RunTerminalEvent | undefined): ChatStatus {
  if (!terminal) return "incomplete";
  if (terminal.type === "run.completed") return "completed";
  if (terminal.type === "run.cancelled") return "cancelled";
  return "failed";
}

/**
 * Create a MOVO client for the normalized event API v1.
 *
 * ```ts
 * const movo = createMovoClient({ baseUrl: "http://localhost:3000", token, agentKey: "contract-review" });
 * const result = await movo.chat({ messages: [{ role: "user", content: "帮我审查这份合同" }], onEvent: console.log });
 * ```
 */
export function createMovoClient(options: MovoClientOptions): MovoClient {
  if (!options || typeof options !== "object") {
    throw new MovoConfigError("createMovoClient(options) requires an options object");
  }
  if (typeof options.token !== "string" || !options.token.trim()) {
    throw new MovoConfigError("token is required");
  }
  const apiBase = normalizeApiBase(options.baseUrl);
  const token = options.token.trim();
  const resolvedFetch =
    options.fetch ?? (typeof globalThis.fetch === "function" ? globalThis.fetch.bind(globalThis) : undefined);
  if (!resolvedFetch) {
    throw new MovoConfigError("No fetch implementation available: use Node.js >= 18 or pass options.fetch");
  }
  const fetchImpl: typeof fetch = resolvedFetch;

  async function chat(input: ChatInput): Promise<ChatResult> {
    if (!input || !Array.isArray(input.messages) || input.messages.length === 0) {
      throw new MovoConfigError("chat() requires a non-empty messages array");
    }
    const payload: Record<string, unknown> = { messages: input.messages };
    const agentKey = input.agentKey ?? options.agentKey;
    if (agentKey) payload.agentKey = agentKey;
    const conversationId = input.conversationId ?? options.conversationId;
    if (conversationId) payload.conversationId = conversationId;
    const toolAuth = input.toolAuth ?? options.toolAuth;
    if (toolAuth !== undefined) payload.toolAuth = toolAuth;
    if (input.knowledgeQaEnabled !== undefined) payload.knowledgeQaEnabled = input.knowledgeQaEnabled;
    if (input.knowledgeBaseIds !== undefined) payload.knowledgeBaseIds = input.knowledgeBaseIds;
    if (input.modelId !== undefined) payload.modelId = input.modelId;
    if (input.model !== undefined) payload.model = input.model;
    if (input.reasoningLevel !== undefined) payload.reasoningLevel = input.reasoningLevel;
    if (input.outputSpec !== undefined) payload.outputSpec = input.outputSpec;
    if (input.timezone !== undefined) payload.timezone = input.timezone;

    const response = await fetchImpl(`${apiBase}/api/v1/chat/stream`, {
      method: "POST",
      headers: {
        Accept: "application/x-ndjson",
        "Content-Type": "application/json",
        ...options.headers,
        ...input.headers,
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify(payload),
      signal: input.signal,
    });
    if (!response.ok) {
      throw await toApiError(response);
    }

    let current = "";
    let text = "";
    let terminal: RunTerminalEvent | undefined;
    const events = await readNdjson(response, async (event) => {
      switch (event.type) {
        case "message.delta":
          current += event.text;
          text = current;
          break;
        case "message.done":
          text = event.text;
          current = "";
          break;
        case "run.completed":
        case "run.cancelled":
        case "run.failed":
          terminal = event;
          break;
        default:
          break;
      }
      await input.onEvent?.(event);
    });

    const result: ChatResult = {
      events,
      text,
      status: statusFromTerminal(terminal),
    };
    if (terminal) result.terminal = terminal;
    const resolvedConversationId =
      response.headers.get("x-conversation-id") ?? response.headers.get("x-session-id") ?? (conversationId || undefined);
    if (resolvedConversationId) result.conversationId = resolvedConversationId;
    const messageId = response.headers.get("x-message-id");
    if (messageId) result.messageId = messageId;
    const userMessageId = response.headers.get("x-user-message-id");
    if (userMessageId) result.userMessageId = userMessageId;
    return result;
  }

  async function getBusinessAgent(key?: string, requestOptions: GetAgentOptions = {}): Promise<PublicBusinessAgent> {
    const agentKey = key ?? options.agentKey;
    if (!agentKey) {
      throw new MovoConfigError("getBusinessAgent() requires a key or a client-level agentKey");
    }
    const response = await fetchImpl(`${apiBase}/api/business-agents/${encodeURIComponent(agentKey)}`, {
      method: "GET",
      headers: {
        Accept: "application/json",
        ...options.headers,
        ...requestOptions.headers,
        Authorization: `Bearer ${token}`,
      },
      signal: requestOptions.signal,
    });
    if (!response.ok) {
      throw await toApiError(response);
    }
    return (await response.json()) as PublicBusinessAgent;
  }

  return { apiBase, chat, getBusinessAgent };
}
