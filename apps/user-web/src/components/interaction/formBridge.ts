/**
 * Interaction-page bridge (T-0098 §4.2): opaque-origin sandbox + standard file
 * upload helper.
 *
 * Interaction pages are rendered in `<iframe sandbox="allow-scripts allow-forms"
 * srcdoc=...>`: no `allow-same-origin`, so the page runs in an opaque origin.
 * It cannot fetch the host API with the user's credentials, cannot read the
 * host DOM, and cannot use localStorage. Everything goes through postMessage.
 *
 * This module has two halves:
 *  1. Page-side script (`formBridgeScript` / `injectFormBridge`), injected by
 *     the host into the srcdoc. It turns every
 *     `<input type="file" data-bind="...">` into an upload widget: on `change`
 *     it posts `movo:file-upload-request` to the host, receives
 *     `movo:file-upload-result` / `movo:file-upload-error`, keeps the uploaded
 *     refs per bind and exposes `window.MovoForm`. It also reports the document
 *     height (`movo:form-height`) so the inline card can size itself without
 *     same-origin DOM access.
 *  2. Host-side helpers: `uploadInteractionFile` (authenticated multipart POST to
 *     chat-api `POST /api/uploads` -> `/askai-api/api/uploads`) and
 *     `createFileUploadBridge` (per-iframe state machine that validates
 *     messages, uploads files, and merges file refs into the submitted values).
 *
 * The server contract (backend-uploads): multipart field `file`; optional
 * `maxSizeMb`; 200 response is the bare object
 * `{fileId, name, size, mime, url}`; errors are `{detail: {code, message}}` or
 * `{detail: "<code>"}`. Submission values carry
 * `[{fileId, name, size, mime, url}]` (always an array, even for one file;
 * `url` is the signed download link added at backend-uploads' request).
 */

export const INTERACTION_API_BASE = '/askai-api/api'
export const INTERACTION_UPLOAD_PATH = `${INTERACTION_API_BASE}/uploads`
/** multipart form field name expected by chat-api `POST /api/uploads`. */
export const INTERACTION_UPLOAD_FIELD = 'file'
/** Platform hard cap (design §4.1: schema maxSizeMb <= 50, server cap 20 by default). */
export const INTERACTION_UPLOAD_MAX_MB = 50
export const INTERACTION_UPLOAD_MAX_FILES = 10
export const FORM_BRIDGE_ID = 'movo-form-bridge'

export interface InteractionFileRef {
  fileId: string
  name: string
  size: number
  mime: string
  url?: string
}

/**
 * The exact shape carried in `movo:form-submit` values for a file field.
 * `url` is the absolute signed download link returned by chat-api (GET without
 * Authorization, expires after ~1h) so business tools can read the bytes; the
 * four identity fields `fileId/name/size/mime` are always present. Confirmed
 * with backend-uploads (t5): submit validation checks fileId ownership and
 * keeps extra fields as-is.
 */
export interface InteractionFileSubmitRef {
  fileId: string
  name: string
  size: number
  mime: string
  url: string
}

export interface InteractionFileFieldOptions {
  maxFiles?: number
  maxSizeMb?: number
  accept?: string[] | string
}

/* ------------------------------------------------------------------ */
/* Errors                                                              */
/* ------------------------------------------------------------------ */

export class InteractionUploadError extends Error {
  readonly code: string
  readonly status?: number

  constructor(code: string, message?: string, status?: number) {
    super(message || code)
    this.name = 'InteractionUploadError'
    this.code = code
    this.status = status
    Object.setPrototypeOf(this, InteractionUploadError.prototype)
  }
}

function errorText(error: unknown): string {
  if (error instanceof Error && error.message) return error.message
  return '上传失败，请稍后重试'
}

/** Map a transport/HTTP error to a short, user-facing Chinese message. */
export function uploadErrorInfo(error: unknown): { code: string; message: string; status?: number } {
  const code = error instanceof InteractionUploadError ? error.code : 'upload_failed'
  const status = error instanceof InteractionUploadError ? error.status : undefined
  let message = errorText(error)
  switch (code) {
    case 'missing_file':
      message = '没有选择文件'
      break
    case 'empty_file':
      message = '文件为空，请重新选择'
      break
    case 'file_too_large':
      message = errorText(error) || '文件超过大小上限'
      break
    case 'too_many_files':
      message = errorText(error) || '选择的文件数量超过上限'
      break
    case 'invalid_max_size':
      message = '文件大小限制配置无效，请联系管理员'
      break
    case 'invalid_token':
    case 'session_not_found':
    case 'session_expired':
    case 'unauthorized':
      message = '登录已失效，请重新登录后再上传'
      break
    case 'user_scope_mismatch':
    case 'tenant_scope_mismatch':
    case 'forbidden':
      message = '没有上传权限'
      break
    case 'storage_backend_unsupported':
      message = '存储服务暂不可用，请稍后重试'
      break
    case 'network_error':
      message = '网络异常，文件上传失败，请重试'
      break
    default:
      if (status === 413) message = '文件超过大小上限'
      else if (status === 401) message = '登录已失效，请重新登录后再上传'
      else if (status === 403) message = '没有上传权限'
      else if (status === 400 && /^http_400$/.test(code)) message = '上传请求无效，请重试'
      break
  }
  return { code, message, status }
}

/* ------------------------------------------------------------------ */
/* Host: upload one file with the user's auth                          */
/* ------------------------------------------------------------------ */

function hostAuthToken(explicit?: string): string {
  if (explicit) return explicit
  try {
    return typeof window !== 'undefined' ? (window.localStorage.getItem('auth_token') || '') : ''
  } catch {
    return ''
  }
}

function unwrapUploadRef(body: any): any {
  if (!body || typeof body !== 'object') return null
  if (typeof body.fileId === 'string' && body.fileId) return body
  if (body.file && typeof body.file === 'object' && typeof body.file.fileId === 'string') return body.file
  if (body.data && typeof body.data === 'object') {
    if (typeof body.data.fileId === 'string') return body.data
    if (body.data.file && typeof body.data.file === 'object') return body.data.file
  }
  return null
}

function normalizeRef(raw: any): InteractionFileRef {
  return {
    fileId: String(raw?.fileId ?? ''),
    name: String(raw?.name ?? ''),
    size: Number(raw?.size ?? 0) || 0,
    mime: String(raw?.mime ?? raw?.contentType ?? ''),
    url: typeof raw?.url === 'string' ? raw.url : '',
  }
}

/**
 * Upload one file to chat-api `POST /api/uploads` with the host-held auth token.
 * Never call this from page code; only the host calls it on behalf of the page.
 */
export async function uploadInteractionFile(file: Blob, options: {
  authToken?: string
  filename?: string
  maxSizeMb?: number
  signal?: AbortSignal
} = {}): Promise<InteractionFileRef> {
  const name = options.filename || (typeof File !== 'undefined' && file instanceof File ? file.name : '') || 'file'
  const form = new FormData()
  form.append(INTERACTION_UPLOAD_FIELD, file, name)
  const maxSizeMb = Number(options.maxSizeMb)
  if (Number.isFinite(maxSizeMb) && maxSizeMb > 0) {
    form.append('maxSizeMb', String(Math.min(Math.floor(maxSizeMb), INTERACTION_UPLOAD_MAX_MB)))
  }
  const token = hostAuthToken(options.authToken)
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (token) headers.Authorization = `Bearer ${token}`
  let response: Response
  try {
    response = await fetch(INTERACTION_UPLOAD_PATH, {
      method: 'POST',
      headers,
      body: form,
      signal: options.signal,
    })
  } catch (error) {
    if (error && (error as any).name === 'AbortError') throw error
    throw new InteractionUploadError('network_error', '网络异常，文件上传失败，请重试')
  }
  let body: any = null
  try { body = await response.json() } catch { body = null }
  if (!response.ok) {
    const detail = body && typeof body === 'object' ? (body.detail ?? null) : null
    let code = ''
    let message = ''
    if (typeof detail === 'string') {
      // FastAPI HTTPException from the auth dependency sends a bare string code.
      code = detail
    } else if (detail && typeof detail === 'object') {
      code = typeof detail.code === 'string' ? detail.code : ''
      message = typeof detail.message === 'string' ? detail.message : ''
    }
    if (!code) code = `http_${response.status}`
    throw new InteractionUploadError(code, message || response.statusText || code, response.status)
  }
  const raw = unwrapUploadRef(body)
  if (!raw) throw new InteractionUploadError('invalid_response', '上传接口返回格式不正确', response.status)
  const ref = normalizeRef(raw)
  if (!ref.fileId) throw new InteractionUploadError('invalid_response', '上传接口未返回 fileId', response.status)
  return ref
}

/* ------------------------------------------------------------------ */
/* Host: schema field options (pages[].schema.fields[] with type=file) */
/* ------------------------------------------------------------------ */

export function resolveFileFieldOptions(
  schema: Record<string, any> | null | undefined,
  bind: string,
): InteractionFileFieldOptions {
  const fields = schema && typeof schema === 'object' && Array.isArray((schema as any).fields) ? (schema as any).fields : []
  const field = fields.find((item: any) => item && item.name === bind && item.type === 'file')
  const options = field && field.options && typeof field.options === 'object' && !Array.isArray(field.options)
    ? field.options
    : {}
  const out: InteractionFileFieldOptions = {}
  const maxFiles = Number(options.maxFiles)
  if (Number.isFinite(maxFiles) && maxFiles >= 1) out.maxFiles = Math.min(Math.floor(maxFiles), INTERACTION_UPLOAD_MAX_FILES)
  const maxSizeMb = Number(options.maxSizeMb)
  if (Number.isFinite(maxSizeMb) && maxSizeMb > 0) out.maxSizeMb = Math.min(Math.floor(maxSizeMb), INTERACTION_UPLOAD_MAX_MB)
  if (options.accept !== undefined) out.accept = options.accept
  return out
}

/* ------------------------------------------------------------------ */
/* Values: file refs as submitted values                               */
/* ------------------------------------------------------------------ */

export function isFileRefLike(value: any): boolean {
  return Boolean(value && typeof value === 'object' && !Array.isArray(value) && typeof value.fileId === 'string' && value.fileId)
}

export function toSubmitFileRef(ref: any): InteractionFileSubmitRef {
  return {
    fileId: String(ref?.fileId ?? ''),
    name: String(ref?.name ?? ''),
    size: Number(ref?.size ?? 0) || 0,
    mime: String(ref?.mime ?? ''),
    url: String(ref?.url ?? ''),
  }
}

/**
 * Normalize a page-supplied file value to `[{fileId,name,size,mime,url}]`:
 * a single ref object becomes a one-element array, arrays are mapped to the
 * five-field shape. Returns `undefined` when nothing file-like was found.
 */
export function normalizeSubmittedFileValue(value: any): InteractionFileSubmitRef[] | undefined {
  if (isFileRefLike(value)) return [toSubmitFileRef(value)]
  if (Array.isArray(value)) {
    const mapped = value.map((item) => (isFileRefLike(item) ? toSubmitFileRef(item) : item))
    if (mapped.some((item, index) => item !== value[index])) return mapped as InteractionFileSubmitRef[]
  }
  return undefined
}

/* ------------------------------------------------------------------ */
/* Host: form metadata (labels / optionKeys) from the opaque iframe     */
/* ------------------------------------------------------------------ */

/**
 * LABELS-01: metadata computed inside the page (injected bridge) and posted as
 * `movo:form-meta { labels, optionKeys }`. The host cannot read the opaque
 * iframe DOM, so this is the primary source for human labels.
 */
export interface InteractionFormMeta {
  labels?: Record<string, string>
  optionKeys?: string[]
}

export interface NormalizedFormMeta {
  labels: Record<string, string>
  optionKeys: string[]
}

/** Defensive normalisation of an untrusted `movo:form-meta` payload. */
export function normalizeFormMeta(raw: any): NormalizedFormMeta {
  const labels: Record<string, string> = {}
  const optionKeys: string[] = []
  if (!raw || typeof raw !== 'object') return { labels, optionKeys }
  const rawLabels = raw.labels && typeof raw.labels === 'object' && !Array.isArray(raw.labels) ? raw.labels : {}
  for (const key of Object.keys(rawLabels)) {
    if (!key || key.length > 128) continue
    const value = rawLabels[key]
    if (typeof value !== 'string') continue
    const text = value.replace(/\s+/g, ' ').trim().slice(0, 60)
    if (text) labels[key] = text
  }
  const rawKeys = Array.isArray(raw.optionKeys) ? raw.optionKeys : []
  for (const key of rawKeys) {
    if (typeof key !== 'string' || !key || key.length > 128) continue
    if (!optionKeys.includes(key)) optionKeys.push(key)
  }
  return { labels, optionKeys }
}

/**
 * Merge human labels for the submitted values. Precedence per key:
 *   1. explicit `labels` sent by the page with `movo:form-submit` (page knows best)
 *   2. `movo:form-meta` computed by the injected bridge inside the iframe
 *   3. legacy same-origin DOM derivation (kept as a best-effort fallback)
 *   4. the raw key
 * `optionKeys` is the union of DOM-derived, page-meta and page-explicit markers,
 * filtered to keys that are actually present in `values`.
 */
export function mergeFormLabels(
  values: Record<string, any>,
  derived: { labels?: Record<string, string>; optionKeys?: string[] } | null | undefined,
  pageMeta?: InteractionFormMeta | NormalizedFormMeta | null,
  explicitLabels?: Record<string, any> | null,
  explicitOptionKeys?: string[] | null,
): { labels: Record<string, string>; optionKeys: string[] } {
  const dom = derived && typeof derived === 'object' ? derived : {}
  const domLabels = dom.labels && typeof dom.labels === 'object' ? dom.labels : {}
  const domKeys = Array.isArray(dom.optionKeys) ? dom.optionKeys : []
  const meta = normalizeFormMeta(pageMeta)
  const explicit = explicitLabels && typeof explicitLabels === 'object' && !Array.isArray(explicitLabels) ? explicitLabels : {}
  const explicitKeys = Array.isArray(explicitOptionKeys) ? explicitOptionKeys : []
  const labels: Record<string, string> = {}
  const optionKeys: string[] = []
  const keys = values && typeof values === 'object' ? Object.keys(values) : []
  for (const key of keys) {
    const own = typeof explicit[key] === 'string' && explicit[key] ? String(explicit[key]) : ''
    const fromMeta = meta.labels[key] || ''
    const fromDom = typeof domLabels[key] === 'string' ? domLabels[key] : ''
    labels[key] = (own || fromMeta || fromDom || key).slice(0, 60)
    if (meta.optionKeys.includes(key) || domKeys.includes(key) || explicitKeys.includes(key)) {
      if (!optionKeys.includes(key)) optionKeys.push(key)
    }
  }
  // Preserve explicit labels for keys not present in values (old behaviour).
  for (const key of Object.keys(explicit)) {
    if (Object.prototype.hasOwnProperty.call(labels, key)) continue
    const own = explicit[key]
    if (typeof own === 'string' && own) labels[key] = own.slice(0, 60)
  }
  return { labels, optionKeys }
}

/* ------------------------------------------------------------------ */
/* Host: per-iframe upload bridge                                      */
/* ------------------------------------------------------------------ */

export interface FileUploadBridgeOptions {
  /** Explicit auth token; falls back to `localStorage.auth_token` when omitted. */
  getAuthToken?: () => string | undefined | null
  /** Post a message to the current iframe's contentWindow. */
  post: (message: Record<string, any>) => void
  /** Schema field options for one `data-bind` (from pages[].schema.fields[]). */
  getFieldOptions?: (bind: string) => InteractionFileFieldOptions
  /** Called when an upload fails (host-level notice; the page also got the error). */
  onError?: (info: { bind: string; code: string; message: string }) => void
}

interface BindUploadState {
  selectionId: string
  count: number
  slots: Array<InteractionFileRef | undefined>
  /** Server-reported failures that arrived before the upload request (e.g. maxFiles). */
  rejected?: { code: string; message: string }
  /** Files of this selection whose bytes the page has not posted yet (async `file.arrayBuffer()`). */
  pendingReads: number
}

/** Safety cap for `waitIdle()`: a lost page message must never freeze the submit button. */
const UPLOAD_WAIT_TIMEOUT_MS = 20000

const BIND_PATTERN = /^[A-Za-z_][A-Za-z0-9_.-]{0,63}$/

/** One upload request from the page: raw bytes (preferred) or a Blob/File fallback. */
interface UploadSource {
  bytes?: any
  file?: any
  fileName?: string
  fileMime?: string
}

/**
 * Validate the buffer posted from the iframe. Accepts ArrayBuffer (the normal
 * path), any ArrayBufferView, or a plain byte array (defensive / tests).
 */
function normalizeUploadBytes(value: any): ArrayBuffer | ArrayBufferView | null {
  if (typeof ArrayBuffer === 'undefined') return null
  if (Object.prototype.toString.call(value) === '[object ArrayBuffer]') return value as ArrayBuffer
  if (ArrayBuffer.isView(value)) return value as ArrayBufferView
  if (Array.isArray(value) && value.length <= INTERACTION_UPLOAD_MAX_MB * 1024 * 1024) {
    for (const item of value) {
      if (typeof item !== 'number' || !Number.isInteger(item) || item < 0 || item > 255) return null
    }
    return new Uint8Array(value)
  }
  return null
}

export interface FileUploadBridge {
  /** Drop all uploaded refs (new page / iframe reload). In-flight uploads still finish and settle. */
  reset(): void
  /** True while at least one upload request is in flight. */
  isBusy(): boolean
  /** Resolves when every in-flight upload has settled (immediately when idle). */
  waitIdle(): Promise<void>
  /** Handle one message from the iframe. Returns true when the message belongs to the file protocol. */
  handleMessage(message: any): boolean
  /** Merge uploaded refs into the values that will be submitted. */
  mergeValues(values: Record<string, any>): Record<string, any>
}

export function createFileUploadBridge(options: FileUploadBridgeOptions): FileUploadBridge {
  const byBind = new Map<string, BindUploadState>()
  let inflight = 0
  /** Sum of `entry.pendingReads`: selections announced by the page whose bytes are still being read. */
  let pendingReads = 0
  const waiters: Array<() => void> = []

  function settle(): void {
    if (inflight > 0 || pendingReads > 0 || !waiters.length) return
    const pending = waiters.splice(0)
    for (const resolve of pending) resolve()
  }

  function beginUpload(): void {
    inflight += 1
  }

  function endUpload(): void {
    inflight = Math.max(0, inflight - 1)
    settle()
  }

  /**
   * T-0098 t8: disk-backed `File` objects selected inside an opaque-origin
   * sandbox crash the host's fetch with net::ERR_ALPN_NEGOTIATION_FAILED when
   * put straight into FormData. The page therefore reads the bytes itself
   * (`file.arrayBuffer()`) and posts the buffer; the host rebuilds a fresh
   * Blob/File from those bytes (`message.bytes`, `message.fileMime`). The
   * legacy `message.file` path stays supported as a fallback.
   */
  async function runUpload(bind: string, entry: BindUploadState, index: number, requestId: string, source: UploadSource): Promise<void> {
    beginUpload()
    try {
      const fieldOptions = options.getFieldOptions ? options.getFieldOptions(bind) : {}
      if (entry.rejected) {
        throw new InteractionUploadError(entry.rejected.code, entry.rejected.message)
      }
      let name = String(source.fileName || '').trim()
      let blob: Blob
      if (source.bytes !== undefined && source.bytes !== null) {
        // Preferred path: bytes read inside the iframe → fresh host-realm Blob.
        const bytes = normalizeUploadBytes(source.bytes)
        if (!bytes) throw new InteractionUploadError('invalid_file', '未收到文件数据，请重新选择')
        blob = new Blob([bytes as any], { type: String(source.fileMime || '') })
        if (!name) name = 'file'
      } else {
        // Fallback for in-memory File objects (message.file) and older page scripts.
        const file = source.file
        if (typeof Blob === 'undefined' || !(file instanceof Blob)) {
          throw new InteractionUploadError('invalid_file', '未收到文件数据，请重新选择')
        }
        blob = file
        if (!name) name = (typeof File !== 'undefined' && file instanceof File ? file.name : '') || 'file'
      }
      if (blob.size <= 0) throw new InteractionUploadError('empty_file', '文件为空，请重新选择')
      const maxSizeMb = fieldOptions.maxSizeMb
      if (maxSizeMb && blob.size > maxSizeMb * 1024 * 1024) {
        throw new InteractionUploadError('file_too_large', `文件超过大小上限（${maxSizeMb}MB）`)
      }
      if (blob.size > INTERACTION_UPLOAD_MAX_MB * 1024 * 1024) {
        throw new InteractionUploadError('file_too_large', `文件超过大小上限（${INTERACTION_UPLOAD_MAX_MB}MB）`)
      }
      const token = options.getAuthToken ? options.getAuthToken() : undefined
      const ref = await uploadInteractionFile(blob, {
        authToken: token || undefined,
        filename: name,
        maxSizeMb,
      })
      if (byBind.get(bind) === entry) entry.slots[index] = ref
      options.post({ type: 'movo:file-upload-result', requestId, index, ref })
    } catch (error) {
      const info = uploadErrorInfo(error)
      options.post({ type: 'movo:file-upload-error', requestId, index, code: info.code, message: info.message })
      try { options.onError?.({ bind, code: info.code, message: info.message }) } catch { /* notice is best effort */ }
    } finally {
      endUpload()
    }
  }

  return {
    reset(): void {
      byBind.clear()
      pendingReads = 0
      settle()
    },

    isBusy(): boolean {
      // A selection whose bytes are still being read in the page is "in flight" too:
      // the submit that follows the change event must wait for those bytes.
      return inflight > 0 || pendingReads > 0
    },

    waitIdle(): Promise<void> {
      if (inflight <= 0 && pendingReads <= 0) return Promise.resolve()
      return new Promise<void>((resolve) => {
        let done = false
        let timer: ReturnType<typeof setTimeout> | undefined
        const finish = (): void => {
          if (done) return
          done = true
          if (timer !== undefined) clearTimeout(timer)
          const at = waiters.indexOf(finish)
          if (at >= 0) waiters.splice(at, 1)
          resolve()
        }
        waiters.push(finish)
        if (typeof setTimeout === 'function') {
          timer = setTimeout(finish, UPLOAD_WAIT_TIMEOUT_MS)
        }
      })
    },

    handleMessage(message: any): boolean {
      if (!message || typeof message !== 'object') return false
      const type = String(message.type || '')
      if (!type.startsWith('movo:file-')) return false
      if (type === 'movo:file-selection') {
        const bind = String(message.bind || '')
        const selectionId = String(message.selectionId || '')
        const count = Number(message.count)
        if (!BIND_PATTERN.test(bind) || !selectionId) return true
        if (!Number.isInteger(count) || count < 1) return true
        // A newer selection supersedes the previous one: drop its unread count.
        const previous = byBind.get(bind)
        if (previous) pendingReads = Math.max(0, pendingReads - previous.pendingReads)
        const fieldOptions = options.getFieldOptions ? options.getFieldOptions(bind) : {}
        const maxFiles = fieldOptions.maxFiles || INTERACTION_UPLOAD_MAX_FILES
        const accepted = Math.min(count, INTERACTION_UPLOAD_MAX_FILES)
        const entry: BindUploadState = {
          selectionId,
          count: accepted,
          slots: new Array(accepted).fill(undefined),
          pendingReads: count,
        }
        pendingReads += count
        if (count > maxFiles) {
          entry.rejected = { code: 'too_many_files', message: `最多选择 ${maxFiles} 个文件` }
        }
        byBind.set(bind, entry)
        return true
      }
      if (type === 'movo:file-read-error') {
        // The page could not read a selected file (arrayBuffer/FileReader failed).
        const bind = String(message.bind || '')
        const selectionId = String(message.selectionId || '')
        const entry = byBind.get(bind)
        if (entry && entry.selectionId === selectionId && entry.pendingReads > 0) {
          entry.pendingReads -= 1
          pendingReads = Math.max(0, pendingReads - 1)
        }
        settle()
        const info = { code: String(message.code || 'file_read_failed'), message: String(message.message || '无法读取所选文件，请重新选择') }
        try { options.onError?.({ bind, code: info.code, message: info.message }) } catch { /* notice is best effort */ }
        return true
      }
      if (type === 'movo:file-upload-request') {
        const bind = String(message.bind || '')
        const selectionId = String(message.selectionId || '')
        const requestId = String(message.requestId || '')
        const index = Number(message.index)
        const entry = byBind.get(bind)
        if (entry && entry.selectionId === selectionId && entry.pendingReads > 0) {
          // Bytes for this file arrived: it is now a real in-flight upload.
          entry.pendingReads -= 1
          pendingReads = Math.max(0, pendingReads - 1)
        }
        if (!entry || entry.selectionId !== selectionId || !requestId) { settle(); return true }
        if (!Number.isInteger(index) || index < 0 || index >= entry.count) return true
        const source: UploadSource = {
          bytes: message.bytes,
          file: message.file,
          fileName: typeof message.fileName === 'string' ? message.fileName : '',
          fileMime: typeof message.fileMime === 'string' ? message.fileMime : '',
        }
        void runUpload(bind, entry, index, requestId, source)
        return true
      }
      // Unknown movo:file-* page message: consume, never forward it as a form event.
      return true
    },

    mergeValues(values: Record<string, any>): Record<string, any> {
      const source = values && typeof values === 'object' ? values : {}
      const out: Record<string, any> = { ...source }
      // Normalize any file refs the page assembled itself (e.g. via MovoForm.getFiles).
      for (const key of Object.keys(out)) {
        const normalized = normalizeSubmittedFileValue(out[key])
        if (normalized !== undefined) out[key] = normalized
      }
      // Auto-fill binds the page left empty: the helper owns the uploaded refs.
      for (const [bind, entry] of byBind) {
        const refs = entry.slots
          .filter((ref): ref is InteractionFileRef => Boolean(ref && ref.fileId))
          .map(toSubmitFileRef)
        if (!refs.length) continue
        const current = out[bind]
        const isEmpty = current === undefined || current === null || current === ''
          || (Array.isArray(current) && current.length === 0)
        if (isEmpty) out[bind] = refs
      }
      return out
    },
  }
}

/* ------------------------------------------------------------------ */
/* Page-side bridge script (inlined into the iframe srcdoc)            */
/* ------------------------------------------------------------------ */

const BRIDGE_SCRIPT = String.raw`(function () {
  if (window.__movoFormBridgeInstalled) return;
  window.__movoFormBridgeInstalled = true;

  var states = {};            // bind -> 'idle' | 'uploading' | 'done' | 'error'
  var refs = {};              // bind -> [{fileId,name,size,mime,url}]
  var errors = {};            // bind -> message
  var selections = {};        // bind -> current selectionId
  var batches = {};           // requestId -> { batch, index }
  var watchers = [];          // [{bind, fn}]
  var seq = 0;

  function post(msg, transfer) {
    try {
      if (transfer && transfer.length) window.parent.postMessage(msg, '*', transfer);
      else window.parent.postMessage(msg, '*');
    } catch (e) {
      try { window.parent.postMessage(msg, '*'); } catch (e2) { /* host unavailable */ }
    }
  }

  // Read a selected File into an ArrayBuffer inside the page. Disk-backed Files
  // from an opaque sandbox cannot be handed straight to the host's FormData
  // (host fetch fails with ERR_ALPN_NEGOTIATION_FAILED); raw bytes are safe.
  function readFileBytes(file) {
    if (file && typeof file.arrayBuffer === 'function') return file.arrayBuffer();
    return new Promise(function (resolve, reject) {
      try {
        var reader = new FileReader();
        reader.onload = function () { resolve(reader.result); };
        reader.onerror = function () { reject(reader.error || new Error('read failed')); };
        reader.readAsArrayBuffer(file);
      } catch (err) { reject(err); }
    });
  }

  function copyRef(ref) {
    return {
      fileId: String(ref && ref.fileId || ''),
      name: String(ref && ref.name || ''),
      size: Number(ref && ref.size || 0) || 0,
      mime: String(ref && ref.mime || ''),
      url: String(ref && ref.url || '')
    };
  }

  /* ---------------- Form metadata (labels / optionKeys) ----------------
   * LABELS-01: the iframe is opaque-origin, so the host can no longer read the
   * page DOM to derive human labels. Like the height report, the page computes
   * its own metadata here and posts it as movo:form-meta; legacy pages (e.g.
   * the t93 poster form) need zero changes.
   */
  function metaText(value) {
    return String(value == null ? '' : value).replace(/\s+/g, ' ').trim();
  }
  function metaAttr(value) {
    return String(value).replace(/\\/g, '\\\\').replace(/"/g, '\\"');
  }
  function controlTitle(control) {
    if (!control) return '';
    if (String(control.tagName || '').toUpperCase() === 'SELECT') {
      var sel = control.options && control.selectedIndex >= 0 ? control.options[control.selectedIndex] : null;
      return sel && String(sel.value || '') !== '' ? metaText(sel.textContent) : '';
    }
    var host = control.closest ? control.closest('label') : null;
    if (!host && control.closest) host = control.closest('.tpl, [data-option], li');
    if (host) {
      var inner = host.querySelector('.t-name, .name, .label, strong, h3, h4');
      return metaText(inner ? inner.textContent : host.textContent);
    }
    return metaText(control.getAttribute('aria-label') || control.getAttribute('title'));
  }
  function computeFormMeta() {
    var labels = {};
    var optionKeys = [];
    var candidates = [];
    function add(key) { if (key && candidates.indexOf(key) < 0) candidates.push(key); }
    try {
      var boundNodes = document.querySelectorAll('[data-bind]');
      for (var b = 0; b < boundNodes.length; b += 1) add(boundNodes[b].getAttribute('data-bind'));
    } catch (e) { /* no bound nodes */ }
    try {
      // Choice groups without data-bind (e.g. <input type="radio" name="template">
      // inside a .tpl card, submitted by the page as templateId): the checked
      // control's human title is the option label. Both the bare name and the
      // name + 'Id' variant are offered; the host keeps only keys present in values.
      var controls = document.querySelectorAll('input[type="radio"]:checked, input[type="checkbox"]:checked, select');
      for (var c = 0; c < controls.length; c += 1) {
        var ctl = controls[c];
        if (ctl.hasAttribute && ctl.hasAttribute('data-bind')) continue;
        var nm = metaText(ctl.getAttribute('name'));
        if (!nm) continue;
        if (!/Id$/.test(nm)) { add(nm); add(nm + 'Id'); } else { add(nm); }
      }
    } catch (e) { /* no choice groups */ }
    for (var k = 0; k < candidates.length; k += 1) {
      var key = String(candidates[k] || '');
      if (!key) continue;
      var label = '';
      var isOption = false;
      try {
        var node = document.querySelector('[data-bind="' + metaAttr(key) + '"]');
        if (node) {
          var id = node.getAttribute('id') || '';
          if (id) {
            var forNode = document.querySelector('label[for="' + metaAttr(id) + '"]');
            if (forNode) label = metaText(forNode.textContent);
          }
          if (!label) {
            var host = node.closest ? node.closest('label') : null;
            if (host) {
              var inner = host.querySelector('.name, .label, strong, h3, h4');
              label = metaText(inner ? inner.textContent : host.textContent);
            }
          }
          if (!label) label = metaText(node.getAttribute('aria-label') || node.getAttribute('placeholder'));
        }
        if (!label) {
          var names = [key];
          if (/Id$/.test(key) && key.length > 2) names.push(key.slice(0, -2));
          var control = null;
          for (var n = 0; n < names.length; n += 1) {
            control = document.querySelector('input[name="' + metaAttr(names[n]) + '"]:checked')
              || document.querySelector('select[name="' + metaAttr(names[n]) + '"]');
            if (control) break;
          }
          if (control) {
            label = controlTitle(control);
            if (label) isOption = true;
          }
        }
      } catch (e) { label = ''; }
      if (label) {
        labels[key] = label.slice(0, 60);
        if (isOption) optionKeys.push(key);
      }
    }
    return { labels: labels, optionKeys: optionKeys };
  }
  var lastMetaJson = '';
  function reportFormMeta() {
    try {
      var meta = computeFormMeta();
      var json = JSON.stringify(meta);
      if (json === lastMetaJson) return;
      lastMetaJson = json;
      post({ type: 'movo:form-meta', version: 1, labels: meta.labels, optionKeys: meta.optionKeys });
    } catch (e) { /* metadata is best effort; never break the page */ }
  }

  function copyRefs(list) {
    return (list || []).map(copyRef);
  }

  function eachInput(bind, fn) {
    var inputs = document.querySelectorAll('input[type="file"][data-bind]');
    for (var i = 0; i < inputs.length; i += 1) {
      if (inputs[i].getAttribute('data-bind') === bind) fn(inputs[i]);
    }
  }

  function firstInput(bind) {
    var inputs = document.querySelectorAll('input[type="file"][data-bind]');
    for (var i = 0; i < inputs.length; i += 1) {
      if (inputs[i].getAttribute('data-bind') === bind) return inputs[i];
    }
    return null;
  }

  function findStatusNode(bind, create) {
    var nodes = document.querySelectorAll('[data-movo-file-status]');
    for (var i = 0; i < nodes.length; i += 1) {
      if (nodes[i].getAttribute('data-movo-file-status') === bind) return nodes[i];
    }
    if (!create) return null;
    var input = firstInput(bind);
    if (!input) return null;
    var span = document.createElement('span');
    span.setAttribute('data-movo-file-status', bind);
    span.setAttribute('role', 'status');
    span.setAttribute('aria-live', 'polite');
    span.style.cssText = 'display:block;margin-top:6px;font:12px/1.5 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif;color:#64748b;';
    input.insertAdjacentElement('afterend', span);
    return span;
  }

  function emit(bind, name, detail) {
    try {
      // One document-level event per change; page callbacks can also use MovoForm.onChange.
      document.dispatchEvent(new CustomEvent(name, { detail: detail }));
    } catch (e) { /* CustomEvent unavailable */ }
  }

  function updateUi(bind) {
    var state = states[bind] || 'idle';
    var refsCopy = copyRefs(refs[bind]);
    eachInput(bind, function (input) {
      input.setAttribute('data-movo-upload-state', state);
      try {
        input.dataset.movoUploadState = state;
        input.dataset.movoFiles = JSON.stringify(refsCopy);
      } catch (e) { /* dataset unavailable */ }
    });
    var node = findStatusNode(bind, state !== 'idle');
    if (node) {
      if (state === 'uploading') {
        node.textContent = '上传中…';
        node.style.color = '#64748b';
      } else if (state === 'done') {
        node.textContent = '已上传：' + refsCopy.map(function (r) { return r.name; }).join('、');
        node.style.color = '#0f766e';
      } else if (state === 'error') {
        node.textContent = '上传失败：' + (errors[bind] || '请重试');
        node.style.color = '#b91c1c';
      } else {
        node.textContent = '';
      }
    }
    var api = window.MovoForm;
    if (api && api._notify) api._notify(bind);
  }

  function fail(bind, code, message) {
    refs[bind] = [];
    states[bind] = 'error';
    errors[bind] = message || '上传失败';
    eachInput(bind, function (input) { input.value = ''; });
    updateUi(bind);
    emit(bind, 'movo:file-upload-error', { bind: bind, code: code || 'upload_failed', message: errors[bind] });
  }

  function finish(batch) {
    if (batch.remaining > 0) return;
    if (selections[batch.bind] !== batch.selectionId) return;
    if (batch.failed) {
      fail(batch.bind, batch.errorCode, batch.errorMessage);
      return;
    }
    var list = [];
    for (var i = 0; i < batch.results.length; i += 1) {
      if (batch.results[i] && batch.results[i].fileId) list.push(batch.results[i]);
    }
    if (!list.length) {
      fail(batch.bind, 'invalid_response', '上传结果无效，请重试');
      return;
    }
    refs[batch.bind] = list;
    states[batch.bind] = 'done';
    errors[batch.bind] = '';
    updateUi(batch.bind);
    emit(batch.bind, 'movo:files-changed', { bind: batch.bind, files: copyRefs(list), state: 'done', error: '' });
  }

  document.addEventListener('change', function (event) {
    var input = event.target;
    if (!input || input.tagName !== 'INPUT' || input.type !== 'file') return;
    var bind = input.getAttribute('data-bind');
    if (!bind) return;
    var files = Array.prototype.slice.call(input.files || []);
    // A new selection supersedes every earlier in-flight batch of this bind.
    Object.keys(batches).forEach(function (id) {
      if (batches[id] && batches[id].batch.bind === bind) delete batches[id];
    });
    selections[bind] = '';
    errors[bind] = '';
    if (!files.length) {
      refs[bind] = [];
      states[bind] = 'idle';
      updateUi(bind);
      emit(bind, 'movo:files-changed', { bind: bind, files: [], state: 'idle', error: '' });
      return;
    }
    var multiple = input.hasAttribute('multiple');
    var limit = multiple ? 10 : 1;
    if (files.length > limit) {
      fail(bind, 'too_many_files', multiple ? '最多选择 10 个文件' : '只能选择一个文件');
      return;
    }
    var selectionId = 's' + (++seq);
    selections[bind] = selectionId;
    refs[bind] = [];
    states[bind] = 'uploading';
    updateUi(bind);
    post({ type: 'movo:file-selection', bind: bind, selectionId: selectionId, count: files.length });
    var batch = {
      bind: bind,
      selectionId: selectionId,
      remaining: files.length,
      results: new Array(files.length),
      failed: false,
      errorCode: '',
      errorMessage: ''
    };
    files.forEach(function (file, index) {
      var requestId = selectionId + '-' + index;
      batches[requestId] = { batch: batch, index: index };
      var fileName = String(file && file.name || '');
      var fileMime = String(file && file.type || '');
      var fileSize = Number(file && file.size || 0);
      readFileBytes(file).then(function (bytes) {
        // Selection may have been replaced while the bytes were being read.
        var current = batches[requestId];
        if (!current || current.batch !== batch) return;
        post({
          type: 'movo:file-upload-request',
          requestId: requestId,
          selectionId: selectionId,
          bind: bind,
          index: index,
          fileName: fileName,
          fileMime: fileMime,
          fileSize: fileSize,
          bytes: bytes
        }, [bytes]);
      }).catch(function () {
        var current = batches[requestId];
        if (!current || current.batch !== batch) return;
        delete batches[requestId];
        batch.remaining -= 1;
        if (!batch.failed) {
          batch.failed = true;
          batch.errorCode = 'file_read_failed';
          batch.errorMessage = '无法读取所选文件，请重新选择';
        }
        // Tell the host so its pending-read count settles (submit is not left waiting).
        post({
          type: 'movo:file-read-error',
          bind: bind,
          selectionId: selectionId,
          requestId: requestId,
          index: index,
          code: 'file_read_failed',
          message: batch.errorMessage
        });
        finish(batch);
      });
    });
  });

  window.addEventListener('message', function (event) {
    if (event.source !== window.parent) return;
    var msg = event.data;
    if (!msg || typeof msg !== 'object') return;
    if (msg.type === 'movo:file-upload-result') {
      var item = batches[msg.requestId];
      if (!item) return;
      delete batches[msg.requestId];
      item.batch.results[item.index] = copyRef(msg.ref);
      item.batch.remaining -= 1;
      finish(item.batch);
    } else if (msg.type === 'movo:file-upload-error') {
      var failedItem = batches[msg.requestId];
      if (!failedItem) return;
      delete batches[msg.requestId];
      var failed = failedItem.batch;
      failed.remaining -= 1;
      if (!failed.failed) {
        failed.failed = true;
        failed.errorCode = String(msg.code || 'upload_failed');
        failed.errorMessage = String(msg.message || '上传失败');
      }
      finish(failed);
    } else if (msg.type === 'movo:form-init') {
      // The page's own init handler (registered before this bridge) may rewrite
      // the DOM (e.g. build template radio cards). Report now, then again after.
      reportFormMeta();
      setTimeout(reportFormMeta, 0);
      setTimeout(reportFormMeta, 80);
    }
  });

  /* ---------------- MovoForm public API ---------------- */
  var api = {
    version: 1,
    getFiles: function (bind) { return copyRefs(refs[bind]); },
    state: function (bind) { return states[bind] || 'idle'; },
    error: function (bind) { return errors[bind] || ''; },
    submitValues: function (bind) {
      return copyRefs(refs[bind]).map(function (r) {
        return { fileId: r.fileId, name: r.name, size: r.size, mime: r.mime, url: r.url };
      });
    },
    onChange: function (bind, fn) {
      if (typeof fn !== 'function') return function () {};
      var entry = { bind: String(bind || ''), fn: fn };
      watchers.push(entry);
      return function () {
        var at = watchers.indexOf(entry);
        if (at >= 0) watchers.splice(at, 1);
      };
    },
    _notify: function (bind) {
      var list = copyRefs(refs[bind]);
      var state = states[bind] || 'idle';
      var error = errors[bind] || '';
      watchers.slice().forEach(function (entry) {
        if (entry.bind !== bind) return;
        try { entry.fn(list, state, error); } catch (e) { /* page callback error */ }
      });
    }
  };
  try { window.MovoForm = api; } catch (e) { /* frozen window */ }

  /* ---------------- Height reporting (inline card sizing) ---------------- */
  var lastHeight = 0;
  var heightQueued = false;
  function reportHeight() {
    heightQueued = false;
    try {
      var doc = document.documentElement;
      var body = document.body;
      var height = Math.max(
        doc ? doc.scrollHeight : 0,
        body ? body.scrollHeight : 0,
        doc ? doc.offsetHeight : 0
      );
      height = Math.ceil(height || 0);
      if (height <= 0 || Math.abs(height - lastHeight) < 1) return;
      lastHeight = height;
      post({ type: 'movo:form-height', height: height });
    } catch (e) { /* measurement is best effort */ }
  }
  function queueHeight() {
    if (heightQueued) return;
    heightQueued = true;
    try { window.requestAnimationFrame(reportHeight); } catch (e) { setTimeout(reportHeight, 16); }
  }
  window.addEventListener('load', queueHeight);
  window.addEventListener('resize', queueHeight);
  document.addEventListener('DOMContentLoaded', queueHeight);
  document.addEventListener('input', queueHeight);
  document.addEventListener('change', queueHeight);
  try {
    if (typeof ResizeObserver !== 'undefined') {
      var ro = new ResizeObserver(queueHeight);
      if (document.documentElement) ro.observe(document.documentElement);
      if (document.body) ro.observe(document.body);
    }
  } catch (e) { /* ResizeObserver unavailable */ }
  if (document.fonts && document.fonts.ready && document.fonts.ready.then) {
    document.fonts.ready.then(queueHeight).catch(function () {});
  }
  queueHeight();
  setTimeout(queueHeight, 60);
  setTimeout(queueHeight, 300);

  /* ---------------- Form metadata reporting (labels / optionKeys) ---------------- */
  // Capture phase: runs before the page's own click/submit handlers post
  // movo:form-submit, so the host already holds the freshest labels when the
  // submit message arrives (message order is preserved).
  document.addEventListener('click', function () { reportFormMeta(); }, true);
  document.addEventListener('submit', function () { reportFormMeta(); }, true);
  document.addEventListener('input', function () { reportFormMeta(); });
  document.addEventListener('change', function () { reportFormMeta(); });
  window.addEventListener('load', function () { reportFormMeta(); });
  document.addEventListener('DOMContentLoaded', function () { reportFormMeta(); });
  reportFormMeta();
  setTimeout(reportFormMeta, 60);
  setTimeout(reportFormMeta, 300);
})();`

/** The raw page-side bridge script (exported for tests). */
export function formBridgeScript(): string {
  return BRIDGE_SCRIPT
}

/**
 * Inject the bridge script into an interaction page html, right before the
 * closing `</body>` (or `</html>` / at the end for fragments). Idempotent: a
 * page that already carries the bridge is returned unchanged.
 */
export function injectFormBridge(html: string): string {
  const source = String(html || '')
  if (source.includes(`id="${FORM_BRIDGE_ID}"`)) return source
  const script = `<script id="${FORM_BRIDGE_ID}">${BRIDGE_SCRIPT}<\/script>`
  const lower = source.toLowerCase()
  let index = lower.lastIndexOf('</body>')
  if (index < 0) index = lower.lastIndexOf('</html>')
  if (index >= 0) return `${source.slice(0, index)}${script}${source.slice(index)}`
  return `${source}${script}`
}
