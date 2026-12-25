/** Error types thrown by the MOVO SDK. */

export interface MovoApiErrorInit {
  status: number;
  code?: string;
  detail?: unknown;
  retryable?: boolean;
  cause?: unknown;
}

/** A non-2xx HTTP response from the MOVO API (e.g. 401 invalid token, 404 unknown agent, 422 bad payload). */
export class MovoApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly detail?: unknown;
  readonly retryable?: boolean;

  constructor(message: string, init: MovoApiErrorInit) {
    super(message, init.cause === undefined ? undefined : { cause: init.cause });
    this.name = "MovoApiError";
    this.status = init.status;
    this.code = init.code ?? `http_${init.status}`;
    this.detail = init.detail;
    this.retryable = init.retryable;
  }
}

/** Invalid client configuration or call arguments (detected before any network request). */
export class MovoConfigError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "MovoConfigError";
  }
}

/** The server sent a stream line that is not a valid normalized v1 event. */
export class MovoProtocolError extends Error {
  readonly line?: string;

  constructor(message: string, line?: string) {
    super(message);
    this.name = "MovoProtocolError";
    this.line = line;
  }
}
