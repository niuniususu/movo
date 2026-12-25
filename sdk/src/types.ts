/**
 * Wire types for the MOVO normalized event API v1
 * (`POST {baseUrl}/askai-api/api/v1/chat/stream`, NDJSON).
 */

/** Per-turn tool credentials (map of tool authKey / external tool id / tool name to headers or token). */
export type ToolAuth = Record<string, unknown>;

export interface MovoMessage {
  /** Usually "user" or "assistant". */
  role: string;
  content: string;
  images?: Array<Record<string, unknown>>;
  documents?: Array<Record<string, unknown>>;
  knowledge_references?: Array<Record<string, unknown>>;
}

export interface MovoErrorInfo {
  code: string;
  message: string;
  status?: number;
  retryable?: boolean;
  [key: string]: unknown;
}

/** An artifact delivered by a tool call (file/image/document metadata). */
export interface MovoArtifact {
  type?: string;
  filename?: string;
  title?: string;
  url?: string;
  object_path?: string;
  [key: string]: unknown;
}

export interface MovoEventBase {
  /** Event protocol version: always 1. */
  v: 1;
  /** Per-stream sequence number, starting at 1 and increasing by 1 per event. */
  seq: number;
  /** Event time in epoch milliseconds. */
  ts: number;
  type: string;
}

export interface MessageDeltaEvent extends MovoEventBase {
  type: "message.delta";
  /** Incremental text of the assistant message currently being streamed. */
  text: string;
}

export interface MessageDoneEvent extends MovoEventBase {
  type: "message.done";
  /** Authoritative full text of the assistant message that just closed. */
  text: string;
}

export interface ToolCallEvent extends MovoEventBase {
  type: "tool.call";
  callId: string;
  name: string;
  displayName: string;
  /** "started" when the call begins; "completed" when it finishes (successfully or not). */
  status: "started" | "completed";
  /** Tool arguments (present on started and completed). */
  input?: unknown;
  /** Tool result summary on success, error message on failure. */
  output?: unknown;
  /** Present on completed: true when the tool succeeded, false when it failed. */
  ok?: boolean;
  /** Present on completed with ok=false. */
  error?: MovoErrorInfo;
}

export interface ArtifactCreatedEvent extends MovoEventBase {
  type: "artifact.created";
  artifact: MovoArtifact;
}

export interface ApprovalRequiredEvent extends MovoEventBase {
  type: "approval.required";
  [key: string]: unknown;
}

export interface QuestionAskedEvent extends MovoEventBase {
  type: "question.asked";
  [key: string]: unknown;
}

export interface RunCompletedEvent extends MovoEventBase {
  type: "run.completed";
  reason: string;
}

export interface RunCancelledEvent extends MovoEventBase {
  type: "run.cancelled";
  reason: string;
}

export interface RunFailedEvent extends MovoEventBase {
  type: "run.failed";
  reason?: string;
  error?: MovoErrorInfo;
}

export type RunTerminalEvent = RunCompletedEvent | RunCancelledEvent | RunFailedEvent;

export type KnownMovoEvent =
  | MessageDeltaEvent
  | MessageDoneEvent
  | ToolCallEvent
  | ArtifactCreatedEvent
  | ApprovalRequiredEvent
  | QuestionAskedEvent
  | RunCompletedEvent
  | RunCancelledEvent
  | RunFailedEvent;

/**
 * A normalized v1 event. The server may add new event types later; unknown
 * types are still delivered to `onEvent` unchanged (see `UnknownMovoEvent`).
 */
export type MovoEvent = KnownMovoEvent;

/** Shape of an event whose `type` this SDK version does not know yet. */
export interface UnknownMovoEvent extends MovoEventBase {
  [key: string]: unknown;
}

/** Public, user-facing view of a published (active) business agent. */
export interface PublicBusinessAgent {
  key: string;
  name: string;
  description: string;
  icon: string;
  themeId: string;
  entry: Record<string, unknown>;
  cards: Array<Record<string, unknown>>;
  status: "active";
}
