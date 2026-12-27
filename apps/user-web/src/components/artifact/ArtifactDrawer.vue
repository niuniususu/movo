<script setup lang="ts">
/**
 * Right-side drawer for one editable HTML artifact (T-0096 §4.2).
 *
 * Preview / edit text / add comments / submit comments to AI / version history
 * / download. The html is rendered in a sandboxed iframe WITHOUT
 * `allow-same-origin`; all interaction goes through the injected bridge script
 * (`artifactBridge.ts`) and `postMessage`. The server (`/api/artifacts/...`) is
 * the source of truth for metadata, versions and comments.
 */
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { NDrawer, NDrawerContent } from 'naive-ui'
import {
  ArtifactHttpError,
  addArtifactComment,
  deleteArtifactComment,
  downloadArtifactFile,
  exportArtifactFile,
  getArtifactDetail,
  getArtifactVersion,
  saveArtifactVersion,
  submitArtifactComments,
  type ArtifactComment,
  type ArtifactCommentAnchor,
  type ArtifactDetail,
  type ArtifactExportFormat,
  type ArtifactInfo,
  type ArtifactVersionInfo,
  type ArtifactVersionResponse,
} from '../../api/artifactDocs'
import { injectArtifactBridge } from './artifactBridge'
import { noteArtifactMeta } from './artifactStore'
import type { ArtifactMode, ArtifactNoticeKind } from './artifactTypes'

const props = withDefaults(defineProps<{
  show: boolean
  artifactId?: string | null
  sessionId?: string
  authToken?: string
  /** Highest artifact version observed in conversation directives for this artifact. */
  incomingVersion?: number
}>(), {
  artifactId: null,
  sessionId: '',
  authToken: '',
  incomingVersion: 0,
})

const emit = defineEmits<{
  (e: 'update:show', value: boolean): void
  (e: 'send-continuation', text: string): void
  (e: 'saved', payload: { artifactId: string; version: number }): void
}>()

const frame = ref<HTMLIFrameElement | null>(null)
const loading = ref(false)
const loaded = ref(false)
const loadError = ref('')
const detail = ref<ArtifactDetail | null>(null)
const versions = ref<ArtifactVersionInfo[]>([])
const comments = ref<ArtifactComment[]>([])
const artifact = ref<ArtifactInfo | null>(null)
const currentVersion = ref(0)
const viewVersion = ref(0)
const viewAuthorRaw = ref('agent')
const viewSummary = ref('')
const html = ref('')
const mode = ref<ArtifactMode>('view')
const frameNonce = ref(0)
const frameReady = ref(false)
const saving = ref(false)
const submittingComments = ref(false)
const downloading = ref(false)
const exportingFormat = ref<ArtifactExportFormat | ''>('')
const exportMenuOpen = ref(false)
const exportMenuRef = ref<HTMLElement | null>(null)
const busy = ref(false)
const noticeText = ref('')
const noticeKind = ref<ArtifactNoticeKind>('info')
const updateAvailable = ref(0)
const versionsPanelOpen = ref(false)
const selectNonce = ref(0)

let openSeq = 0
const AUTO_REFRESH_INTERVAL_MS = 3000
let autoRefreshTimer: number | undefined
let refreshDetailInFlight = false
let detailRequestSeq = 0
let detailEpoch = 0
let reloadLatestInFlight = 0

const title = computed(() => artifact.value?.title || '')
const openComments = computed(() => comments.value.filter((item) => item.status === 'open'))
const closedComments = computed(() => comments.value.filter((item) => item.status !== 'open'))
const isLatest = computed(() => loaded.value && viewVersion.value === currentVersion.value)
const canSubmit = computed(() => loaded.value && isLatest.value && openComments.value.length > 0 && !busy.value && !submittingComments.value)
const exportBusy = computed(() => exportingFormat.value !== '')
const EXPORT_OPTIONS: ReadonlyArray<{ format: ArtifactExportFormat; label: string }> = [
  { format: 'md', label: 'Markdown (.md)' },
  { format: 'docx', label: 'Word (.docx)' },
  { format: 'pdf', label: 'PDF (.pdf)' },
]
const versionOptions = computed<ArtifactVersionInfo[]>(() => {
  const list = [...versions.value]
  const seen = new Set(list.map((item) => item.version))
  if (viewVersion.value && !seen.has(viewVersion.value)) {
    list.push({ version: viewVersion.value, author: viewAuthorRaw.value, summary: viewSummary.value, createdAt: null })
  }
  return list.sort((a, b) => b.version - a.version)
})
const versionBadgeText = computed(() => (viewVersion.value ? `v${viewVersion.value}` : '—'))
const frameKey = computed(() => `${props.artifactId || ''}:${viewVersion.value}:${frameNonce.value}`)
const srcdoc = computed(() => (html.value ? injectArtifactBridge(html.value) : ''))

/* ------------------------------------------------------------------ */
/* Labels / messages                                                   */
/* ------------------------------------------------------------------ */

function authorLabel(author?: string | null): string {
  return author === 'user' ? '我' : 'AI'
}

function statusLabel(status?: string | null): string {
  switch (status) {
    case 'open': return '待提交'
    case 'submitted': return '已提交'
    case 'resolved': return '已解决'
    default: return String(status || '')
  }
}

function formatTime(value?: string | number | null): string {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

function setNotice(text: string, kind: ArtifactNoticeKind = 'info'): void {
  noticeText.value = text
  noticeKind.value = kind
}

function errorText(error: unknown): string {
  if (error instanceof ArtifactHttpError) {
    switch (error.code) {
      case 'artifact_not_found': return '文档不存在或已失效。'
      case 'version_not_found': return '该版本不存在。'
      case 'version_conflict': return error.currentVersion ? `保存冲突：已有更新版本 v${error.currentVersion}。` : '保存冲突：已有更新版本。'
      case 'invalid_html': return '页面内容为空或超出大小限制。'
      case 'comment_too_long': return '评论过长（最多 2000 字）。'
      case 'invalid_anchor': return '评论定位失败，请重新选择元素。'
      case 'comment_not_open':
      case 'comment_not_open_or_missing': return '评论状态已变化（可能已提交或已删除）。'
      case 'too_many_comments': return '未解决评论过多（最多 500 条）。'
      case 'export_unavailable': return '文档导出服务暂时不可用，请稍后重试。'
      default: return error.message || '操作失败，请稍后重试。'
    }
  }
  return '操作失败，请稍后重试。'
}

/* ------------------------------------------------------------------ */
/* Loading                                                             */
/* ------------------------------------------------------------------ */

function applyDetail(d: ArtifactDetail, allowVersionUpdate: boolean): void {
  detail.value = d
  versions.value = Array.isArray(d.versions) ? d.versions : []
  comments.value = Array.isArray(d.comments) ? d.comments : []
  artifact.value = d.artifact
  const incoming = Number(d.artifact?.currentVersion || 0)
  if (allowVersionUpdate || incoming >= currentVersion.value) currentVersion.value = incoming
  noteArtifactMeta({
    artifactId: d.artifact?.artifactId || props.artifactId,
    version: Math.max(incoming, currentVersion.value),
    title: d.artifact?.title,
    author: d.artifact?.lastAuthor,
    kind: d.artifact?.kind,
    summary: d.artifact?.latestSummary,
    updatedAt: d.artifact?.updatedAt,
  })
}

function applyVersion(content: ArtifactVersionResponse): void {
  html.value = content.version.html || ''
  viewVersion.value = Number(content.version.version || 0)
  viewAuthorRaw.value = content.version.author || 'agent'
  viewSummary.value = content.version.summary || ''
  const serverCurrent = Number(content.artifact?.currentVersion || 0)
  if (serverCurrent > currentVersion.value) currentVersion.value = serverCurrent
}

async function open(id: string): Promise<void> {
  const seq = ++openSeq
  detailEpoch += 1
  loading.value = true
  loaded.value = false
  loadError.value = ''
  setNotice('', 'info')
  updateAvailable.value = 0
  versionsPanelOpen.value = false
  exportMenuOpen.value = false
  mode.value = 'view'
  frameReady.value = false
  detail.value = null
  versions.value = []
  comments.value = []
  artifact.value = null
  html.value = ''
  viewVersion.value = 0
  currentVersion.value = 0
  viewAuthorRaw.value = 'agent'
  viewSummary.value = ''
  try {
    const d = await getArtifactDetail(id, { authToken: props.authToken })
    if (seq !== openSeq || props.artifactId !== id) return
    applyDetail(d, true)
    if (!currentVersion.value) throw new ArtifactHttpError(500, 'invalid_artifact', '文档缺少版本信息')
    const content = await getArtifactVersion(id, currentVersion.value, { authToken: props.authToken })
    if (seq !== openSeq || props.artifactId !== id) return
    applyVersion(content)
    loaded.value = true
    frameNonce.value += 1
  } catch (error) {
    if (seq !== openSeq) return
    loadError.value = errorText(error)
  } finally {
    if (seq === openSeq) loading.value = false
  }
}

function retryOpen(): void {
  if (props.artifactId) void open(props.artifactId)
}

async function reloadLatest(options: { noticeText?: string } = {}): Promise<boolean> {
  const id = props.artifactId
  if (!id) return false
  detailEpoch += 1
  reloadLatestInFlight += 1
  try {
    const d = await getArtifactDetail(id, { authToken: props.authToken })
    if (props.artifactId !== id) return false
    applyDetail(d, true)
    if (!currentVersion.value) return false
    const content = await getArtifactVersion(id, currentVersion.value, { authToken: props.authToken })
    if (props.artifactId !== id) return false
    applyVersion(content)
    mode.value = 'view'
    frameReady.value = false
    updateAvailable.value = 0
    frameNonce.value += 1
    if (options.noticeText) setNotice(options.noticeText, 'info')
    return true
  } catch (error) {
    setNotice(errorText(error), 'error')
    return false
  } finally {
    reloadLatestInFlight -= 1
  }
}

/** Refresh meta/versions/comments without touching the iframe (after comment changes). */
async function refreshDetailOnly(id: string, options: { fromAutoRefresh?: boolean; autoState?: string } = {}): Promise<void> {
  const requestSeq = ++detailRequestSeq
  const epoch = detailEpoch
  refreshDetailInFlight = true
  try {
    const d = await getArtifactDetail(id, { authToken: props.authToken })
    if (props.artifactId !== id || requestSeq !== detailRequestSeq || epoch !== detailEpoch) return
    // A poll request can outlive a mode switch or an edit/comment action; re-check
    // the safe state before applying its result so polling never interrupts input.
    if (options.fromAutoRefresh && (!canAutoRefresh() || options.autoState !== autoRefreshState())) return
    const incoming = Number(d.artifact?.currentVersion || 0)
    if (incoming > currentVersion.value) {
      // A newer version exists already (e.g. the AI revised while we were refreshing).
      await reloadLatest({ noticeText: `已更新到 v${incoming}` })
      return
    }
    applyDetail(d, false)
  } catch { /* keep the current view; the server remains authoritative on next action */ } finally {
    if (requestSeq === detailRequestSeq) refreshDetailInFlight = false
  }
}

/** Local state a poll started from; a response is dropped if anything moved since. */
function autoRefreshState(): string {
  return [
    mode.value,
    currentVersion.value,
    viewVersion.value,
    comments.value.map((item) => `${item.id}:${item.status}`).join(','),
  ].join('|')
}

/** Poll only in a quiet read-only state so a background update cannot interrupt input. */
function canAutoRefresh(): boolean {
  return props.show
    && !!props.artifactId
    && loaded.value
    && mode.value === 'view'
    && !loading.value
    && !saving.value
    && !busy.value
    && openComments.value.length === 0
    && reloadLatestInFlight === 0
}

function stopAutoRefresh(): void {
  if (autoRefreshTimer !== undefined) {
    window.clearInterval(autoRefreshTimer)
    autoRefreshTimer = undefined
  }
}

function startAutoRefresh(): void {
  stopAutoRefresh()
  if (!props.show || !props.artifactId) return
  autoRefreshTimer = window.setInterval(() => {
    // Re-check on every tick: the user may have switched mode or started an action.
    if (!canAutoRefresh() || refreshDetailInFlight) return
    const id = props.artifactId
    if (!id) return
    void refreshDetailOnly(id, { fromAutoRefresh: true, autoState: autoRefreshState() })
  }, AUTO_REFRESH_INTERVAL_MS)
}

/* ------------------------------------------------------------------ */
/* iframe bridge messaging                                             */
/* ------------------------------------------------------------------ */

function postToFrame(message: Record<string, any>): void {
  const win = frame.value?.contentWindow
  if (!win) return
  try { win.postMessage(message, '*') } catch { /* iframe gone */ }
}

function postMode(next: ArtifactMode): void {
  postToFrame({ type: 'movo:artifact-mode', mode: next })
}

function onFrameLoad(): void {
  // The bridge also posts `ready`; re-sending the mode on load covers the race
  // where the host listener is attached after the script already posted.
  postMode(mode.value)
}

let serializeResolver: ((html: string) => void) | null = null
let serializeRejecter: ((error: Error) => void) | null = null
let serializeTimer: number | undefined

function settleSerialize(htmlValue?: string, error?: Error): void {
  if (serializeTimer !== undefined) {
    window.clearTimeout(serializeTimer)
    serializeTimer = undefined
  }
  const resolve = serializeResolver
  const reject = serializeRejecter
  serializeResolver = null
  serializeRejecter = null
  if (error) {
    if (reject) reject(error)
    return
  }
  if (resolve) resolve(htmlValue || '')
}

function requestSerialize(): Promise<string> {
  return new Promise<string>((resolve, reject) => {
    if (!frame.value?.contentWindow) { reject(new Error('artifact-frame-unavailable')); return }
    if (serializeResolver || serializeRejecter) settleSerialize('', new Error('artifact-serialize-superseded'))
    serializeResolver = resolve
    serializeRejecter = reject
    postToFrame({ type: 'movo:artifact-serialize' })
    serializeTimer = window.setTimeout(() => {
      settleSerialize('', new Error('artifact-serialize-timeout'))
    }, 8000)
  })
}

function normalizeAnchor(raw: any): ArtifactCommentAnchor | null {
  if (!raw || typeof raw !== 'object') return null
  const selector = String(raw.selector || '').trim()
  if (!selector) return null
  const rectRaw = raw.rect && typeof raw.rect === 'object' ? raw.rect : {}
  const num = (value: unknown): number => {
    const parsed = Number(value)
    if (!Number.isFinite(parsed)) return 0
    return Math.round(Math.max(0, Math.min(1, parsed)) * 10000) / 10000
  }
  return {
    selector: selector.slice(0, 500),
    text: String(raw.text || '').replace(/\s+/g, ' ').trim().slice(0, 500),
    rect: { x: num(rectRaw.x), y: num(rectRaw.y), w: num(rectRaw.w), h: num(rectRaw.h) },
  }
}

function onWindowMessage(event: MessageEvent): void {
  const win = frame.value?.contentWindow
  if (!win || event.source !== win) return
  const data: any = event.data
  if (!data || typeof data !== 'object' || typeof data.type !== 'string') return
  if (data.type === 'movo:artifact-ready') {
    frameReady.value = true
    postMode(mode.value)
    return
  }
  if (data.type === 'movo:artifact-html') {
    settleSerialize(typeof data.html === 'string' ? data.html : '')
    return
  }
  if (data.type === 'movo:artifact-comment') {
    void handleBridgeComment(data.anchor, typeof data.comment === 'string' ? data.comment : '')
  }
}

function onDocumentClick(event: MouseEvent): void {
  if (!exportMenuOpen.value) return
  const root = exportMenuRef.value
  if (root && event.target instanceof Node && !root.contains(event.target)) exportMenuOpen.value = false
}

onMounted(() => {
  window.addEventListener('message', onWindowMessage)
  document.addEventListener('click', onDocumentClick)
})
onUnmounted(() => {
  stopAutoRefresh()
  window.removeEventListener('message', onWindowMessage)
  document.removeEventListener('click', onDocumentClick)
  if (serializeResolver || serializeRejecter) settleSerialize('', new Error('artifact-drawer-unmounted'))
})

/* ------------------------------------------------------------------ */
/* Modes                                                               */
/* ------------------------------------------------------------------ */

function setMode(next: ArtifactMode): void {
  if (!loaded.value) return
  if (next === mode.value) return
  if (next === 'edit') {
    if (!isLatest.value) { setNotice('历史版本只读，不能编辑。', 'warning'); return }
    if (saving.value || busy.value) return
    mode.value = 'edit'
    setNotice('可直接点击页面中的标题、段落、列表项修改文字，完成后点「保存」。', 'info')
    postMode('edit')
    return
  }
  if (next === 'comment') {
    if (!isLatest.value) { setNotice('历史版本只读，不能添加评论。', 'warning'); return }
    if (saving.value || busy.value) return
    mode.value = 'comment'
    setNotice('点击页面元素或拖拽框选区域，输入修改意见后点「添加」。', 'info')
    postMode('comment')
    return
  }
  if (mode.value === 'edit') { cancelEdit(); return }
  mode.value = 'view'
  postMode('view')
  setNotice('', 'info')
}

function cancelEdit(): void {
  if (saving.value) return
  mode.value = 'view'
  if (updateAvailable.value > currentVersion.value) {
    const target = updateAvailable.value
    void reloadLatest({ noticeText: `已加载最新版本 v${target}` })
    return
  }
  // Recreate the iframe from the last loaded html to discard unsaved DOM edits.
  frameNonce.value += 1
  frameReady.value = false
  setNotice('已取消编辑，未保存的修改已丢弃。', 'info')
}

async function selectVersion(version: number): Promise<void> {
  const id = props.artifactId
  if (!id || !loaded.value) return
  const target = Number(version)
  if (!Number.isFinite(target) || target < 1) return
  if (mode.value === 'edit') {
    setNotice('请先保存或取消当前编辑，再切换版本。', 'warning')
    selectNonce.value += 1
    return
  }
  if (target === viewVersion.value) {
    if (mode.value !== 'view') { mode.value = 'view'; postMode('view') }
    return
  }
  try {
    const content = await getArtifactVersion(id, target, { authToken: props.authToken })
    if (props.artifactId !== id) return
    applyVersion(content)
    mode.value = 'view'
    frameReady.value = false
    updateAvailable.value = 0
    frameNonce.value += 1
    setNotice(target === currentVersion.value ? '' : `正在查看历史版本 v${target}（只读）`, 'info')
  } catch (error) {
    selectNonce.value += 1
    setNotice(errorText(error), 'error')
  }
}

function onSelectVersionChange(event: Event): void {
  const value = Number((event.target as HTMLSelectElement | null)?.value || 0)
  void selectVersion(value)
}

/* ------------------------------------------------------------------ */
/* Save (manual edit)                                                  */
/* ------------------------------------------------------------------ */

async function onSave(): Promise<void> {
  const id = props.artifactId
  if (mode.value !== 'edit' || saving.value || busy.value || !id) return
  saving.value = true
  busy.value = true
  setNotice('正在保存…', 'info')
  try {
    const serialized = await requestSerialize()
    if (props.artifactId !== id) return
    const cleaned = String(serialized || '')
    if (!cleaned.trim()) throw new ArtifactHttpError(400, 'invalid_html', '页面内容为空')
    const response = await saveArtifactVersion(id, {
      baseVersion: currentVersion.value,
      html: cleaned,
      summary: '手动编辑',
    }, { authToken: props.authToken })
    if (props.artifactId !== id) return
    const newVersion = Number(response.version?.version || response.artifact?.currentVersion || currentVersion.value + 1)
    const serverCurrent = Number(response.artifact?.currentVersion || newVersion)
    currentVersion.value = Math.max(currentVersion.value, serverCurrent)
    viewVersion.value = newVersion
    viewAuthorRaw.value = response.version?.author || 'user'
    viewSummary.value = response.version?.summary || '手动编辑'
    html.value = cleaned
    mode.value = 'view'
    frameReady.value = false
    updateAvailable.value = 0
    frameNonce.value += 1
    noteArtifactMeta({
      artifactId: id,
      version: Math.max(newVersion, currentVersion.value),
      title: artifact.value?.title,
      author: 'user',
      summary: response.version?.summary || '手动编辑',
      updatedAt: response.artifact?.updatedAt || null,
    })
    setNotice(`已保存为 v${newVersion}`, 'success')
    emit('saved', { artifactId: id, version: newVersion })
    void refreshDetailOnly(id)
  } catch (error) {
    if (props.artifactId !== id) return
    if (error instanceof ArtifactHttpError && error.status === 409) {
      const latest = Number(error.currentVersion || 0)
      const ok = await reloadLatest()
      setNotice(
        ok
          ? (latest ? `保存冲突：已有更新版本 v${latest}，已为你重新加载最新版本。` : '保存冲突：已有更新版本，已为你重新加载最新版本。')
          : '保存冲突且重新加载失败，请稍后重试。',
        'error',
      )
    } else if (error instanceof Error && (error.message === 'artifact-serialize-timeout' || error.message === 'artifact-frame-unavailable')) {
      setNotice('保存失败：页面未响应，请重试。', 'error')
    } else if (error instanceof ArtifactHttpError) {
      setNotice(error.code === 'invalid_html' ? '保存失败：页面内容为空或超出大小限制。' : `保存失败：${error.message || '请稍后重试'}`, 'error')
    } else {
      setNotice('保存失败，请稍后重试。', 'error')
    }
  } finally {
    saving.value = false
    busy.value = false
  }
}

/* ------------------------------------------------------------------ */
/* Comments                                                            */
/* ------------------------------------------------------------------ */

function commentErrorText(error: unknown): string {
  if (error instanceof ArtifactHttpError) {
    switch (error.code) {
      case 'comment_too_long': return '评论过长（最多 2000 字）。'
      case 'invalid_anchor': return '评论定位失败，请重新选择元素。'
      case 'too_many_comments': return '未解决评论过多（最多 500 条）。'
      case 'artifact_not_found': return '文档不存在或已失效。'
      default: return `添加评论失败：${error.message || '请稍后重试'}`
    }
  }
  return '添加评论失败，请稍后重试。'
}

async function handleBridgeComment(anchorRaw: any, commentRaw: string): Promise<void> {
  const id = props.artifactId
  if (!id || !loaded.value) return
  const comment = String(commentRaw || '').trim().slice(0, 2000)
  if (!comment) return
  const anchor = normalizeAnchor(anchorRaw)
  if (!anchor) { setNotice('评论定位失败，请重新选择元素。', 'error'); return }
  if (saving.value) { setNotice('正在保存，请稍后添加评论。', 'warning'); return }
  if (!isLatest.value) { setNotice('历史版本只读，不能添加评论。', 'warning'); return }
  try {
    const response = await addArtifactComment(id, { version: currentVersion.value, anchor, comment }, { authToken: props.authToken })
    if (props.artifactId !== id) return
    if (response.comment && response.comment.id) {
      const rest = comments.value.filter((item) => item.id !== response.comment.id)
      comments.value = [...rest, response.comment]
    } else {
      await refreshDetailOnly(id)
    }
    setNotice('已添加评论，可继续选择或提交给 AI 修改。', 'success')
  } catch (error) {
    if (props.artifactId !== id) return
    setNotice(commentErrorText(error), 'error')
  }
}

async function onDeleteComment(comment: ArtifactComment): Promise<void> {
  const id = props.artifactId
  if (!id || busy.value) return
  busy.value = true
  try {
    await deleteArtifactComment(id, comment.id, { authToken: props.authToken })
    if (props.artifactId !== id) return
    comments.value = comments.value.filter((item) => item.id !== comment.id)
    setNotice('已删除评论。', 'info')
  } catch (error) {
    if (props.artifactId !== id) return
    if (error instanceof ArtifactHttpError && error.status === 409) {
      setNotice('该评论已提交，无法删除；已刷新评论列表。', 'warning')
      void refreshDetailOnly(id)
    } else {
      setNotice('删除评论失败，请稍后重试。', 'error')
    }
  } finally {
    busy.value = false
  }
}

async function onSubmitComments(): Promise<void> {
  const id = props.artifactId
  if (!id || busy.value || submittingComments.value) return
  const ids = openComments.value.map((item) => item.id)
  if (!ids.length) return
  busy.value = true
  submittingComments.value = true
  try {
    const response = await submitArtifactComments(id, { commentIds: ids, version: currentVersion.value }, { authToken: props.authToken })
    if (props.artifactId !== id) return
    const text = response.continuation && typeof response.continuation.text === 'string' ? response.continuation.text : ''
    comments.value = comments.value.map((item) => (ids.includes(item.id) ? { ...item, status: 'submitted', batchId: response.batchId || item.batchId || null } : item))
    if (mode.value === 'comment') {
      mode.value = 'view'
      postMode('view')
    }
    setNotice(`已提交 ${response.count || ids.length} 条评论给 AI，等待修订新版本…`, 'success')
    if (text) emit('send-continuation', text)
    void refreshDetailOnly(id)
  } catch (error) {
    if (props.artifactId !== id) return
    if (error instanceof ArtifactHttpError && error.status === 409) {
      setNotice('评论状态已变化（可能已提交或已删除），已刷新评论列表。', 'warning')
      void refreshDetailOnly(id)
    } else {
      setNotice(errorText(error) === '操作失败，请稍后重试。' ? '提交评论失败，请稍后重试。' : `提交评论失败：${errorText(error)}`, 'error')
    }
  } finally {
    busy.value = false
    submittingComments.value = false
  }
}

/* ------------------------------------------------------------------ */
/* Download                                                            */
/* ------------------------------------------------------------------ */

async function onDownload(): Promise<void> {
  const id = props.artifactId
  if (!id || downloading.value || !loaded.value) return
  downloading.value = true
  try {
    await downloadArtifactFile(id, {
      version: viewVersion.value || undefined,
      authToken: props.authToken,
      fallbackName: artifact.value?.title || title.value || '路书',
    })
    setNotice('已开始下载 HTML 文件。', 'info')
  } catch {
    setNotice('下载失败，请稍后重试。', 'error')
  } finally {
    downloading.value = false
  }
}

/* ------------------------------------------------------------------ */
/* Export (Markdown / Word / PDF)                                      */
/* ------------------------------------------------------------------ */

function toggleExportMenu(): void {
  if (!loaded.value || exportBusy.value) return
  exportMenuOpen.value = !exportMenuOpen.value
}

async function onExport(format: ArtifactExportFormat): Promise<void> {
  const id = props.artifactId
  if (!id || !loaded.value || exportBusy.value) return
  exportMenuOpen.value = false
  exportingFormat.value = format
  try {
    await exportArtifactFile(id, format, {
      version: viewVersion.value || undefined,
      authToken: props.authToken,
      fallbackName: artifact.value?.title || title.value || '路书',
    })
    if (props.artifactId !== id) return
    const selected = EXPORT_OPTIONS.find((item) => item.format === format)
    setNotice(`已开始下载 ${selected?.label || format} 文件。`, 'success')
  } catch (error) {
    if (props.artifactId !== id) return
    if (error instanceof ArtifactHttpError && error.code === 'export_unavailable') {
      setNotice(error.message ? `导出失败：${error.message}` : '导出失败：文档导出服务暂时不可用，请稍后重试。', 'error')
    } else {
      setNotice(`导出失败：${errorText(error)}`, 'error')
    }
  } finally {
    exportingFormat.value = ''
  }
}

/* ------------------------------------------------------------------ */
/* Reacting to new versions / open requests                            */
/* ------------------------------------------------------------------ */

function handleIncoming(version: number): void {
  if (!props.show || !loaded.value) return
  const numeric = Number(version || 0)
  if (!Number.isFinite(numeric) || numeric <= 0) return
  if (numeric <= currentVersion.value) {
    if (updateAvailable.value && numeric <= updateAvailable.value) updateAvailable.value = 0
    return
  }
  if (mode.value === 'edit' || saving.value) {
    updateAvailable.value = numeric
    setNotice(`有新版本 v${numeric} 可用；你正在编辑，已保留当前内容，保存前请先加载新版本。`, 'warning')
    return
  }
  void reloadLatest({ noticeText: `已更新到 v${numeric}` })
}

function loadLatestVersion(): void {
  const target = updateAvailable.value
  void reloadLatest({ noticeText: target ? `已加载最新版本 v${target}` : '已加载最新版本' })
}

watch(() => [props.show, props.artifactId] as const, ([show, id]) => {
  stopAutoRefresh()
  if (show && id) {
    void open(String(id))
    startAutoRefresh()
  }
}, { immediate: true })

watch(() => props.incomingVersion, (value) => { handleIncoming(Number(value || 0)) })

watch(() => props.show, (value) => {
  if (!value) {
    if (serializeResolver || serializeRejecter) settleSerialize('', new Error('artifact-drawer-closed'))
  }
})
</script>

<template>
  <n-drawer
    :show="show"
    placement="right"
    :width="'min(96vw, 1180px)'"
    class="movo-artifact-drawer"
    @update:show="(value: boolean) => emit('update:show', value)"
  >
    <n-drawer-content :native-scrollbar="false" body-content-style="padding: 0; overflow: hidden;">
      <div class="ad" data-artifact-drawer :data-artifact-id="artifactId || ''" :data-artifact-loaded-version="viewVersion" :data-artifact-current-version="currentVersion" data-artifact-auto-refresh="on">
        <header class="ad__top">
          <div class="ad__row ad__row--title">
            <span class="ad__glyph" aria-hidden="true">
              <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
                <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" /><path d="M14 2v6h6" /><path d="M8 13h8M8 17h5" />
              </svg>
            </span>
            <span class="ad__title" data-artifact-title :title="title">{{ title || '路书文档' }}</span>
            <span class="ad__version" data-artifact-version :data-artifact-author="viewAuthorRaw">{{ versionBadgeText }}</span>
            <span class="ad__author" data-artifact-author-label>{{ authorLabel(viewAuthorRaw) }}</span>
            <span v-if="!isLatest && loaded" class="ad__readonly-tag" data-artifact-readonly>历史版本 · 只读</span>
            <span class="ad__spacer"></span>
            <button type="button" class="ad__btn" data-artifact-download :disabled="downloading || !loaded" @click="onDownload">{{ downloading ? '下载中…' : '下载' }}</button>
            <div ref="exportMenuRef" class="ad__export" data-artifact-export>
              <button
                type="button"
                class="ad__btn"
                data-artifact-export-toggle
                aria-haspopup="menu"
                :aria-expanded="exportMenuOpen"
                :disabled="!loaded || exportBusy"
                @click="toggleExportMenu"
              >{{ exportingFormat ? '导出中…' : '导出为' }} ▾</button>
              <div v-if="exportMenuOpen" class="ad__export-menu" role="menu" data-artifact-export-menu>
                <button
                  v-for="opt in EXPORT_OPTIONS"
                  :key="opt.format"
                  type="button"
                  role="menuitem"
                  class="ad__export-item"
                  :data-artifact-export-format="opt.format"
                  :disabled="!loaded || exportBusy"
                  @click="onExport(opt.format)"
                >{{ opt.label }}</button>
              </div>
            </div>
            <button type="button" class="ad__close" data-artifact-close aria-label="关闭" @click="emit('update:show', false)">×</button>
          </div>
          <div class="ad__row ad__row--tools">
            <div class="ad__modes" role="group" aria-label="模式">
              <button type="button" class="ad__mode" :class="{ 'is-active': mode === 'view' }" data-artifact-mode-view :aria-pressed="mode === 'view'" :disabled="!loaded" @click="setMode('view')">预览</button>
              <button type="button" class="ad__mode" :class="{ 'is-active': mode === 'edit' }" data-artifact-mode-edit :aria-pressed="mode === 'edit'" :disabled="!loaded || !isLatest || saving" @click="setMode('edit')">编辑文字</button>
              <button type="button" class="ad__mode" :class="{ 'is-active': mode === 'comment' }" data-artifact-mode-comment :aria-pressed="mode === 'comment'" :disabled="!loaded || !isLatest || saving" @click="setMode('comment')">添加评论</button>
            </div>
            <button v-if="mode === 'edit'" type="button" class="ad__btn ad__btn--primary" data-artifact-save :disabled="saving || busy" @click="onSave">{{ saving ? '保存中…' : '保存' }}</button>
            <button v-if="mode === 'edit'" type="button" class="ad__btn" data-artifact-edit-cancel :disabled="saving" @click="cancelEdit">取消</button>
            <span class="ad__spacer"></span>
            <label class="ad__version-pick">
              <span>版本</span>
              <select :key="selectNonce" class="ad__select" data-artifact-version-select :value="String(viewVersion)" :disabled="!loaded" @change="onSelectVersionChange">
                <option v-for="opt in versionOptions" :key="'opt-' + opt.version" :value="String(opt.version)">v{{ opt.version }} · {{ authorLabel(opt.author) }}{{ opt.summary ? ' · ' + opt.summary : '' }}</option>
              </select>
            </label>
            <button type="button" class="ad__btn ad__btn--ghost" data-artifact-versions-toggle :aria-expanded="versionsPanelOpen" @click="versionsPanelOpen = !versionsPanelOpen">历史</button>
            <button
              type="button"
              class="ad__btn ad__btn--submit"
              data-artifact-submit-comments
              :data-artifact-open-comments="openComments.length"
              :disabled="!canSubmit"
              @click="onSubmitComments"
            >{{ submittingComments ? '提交中…' : '提交给 AI 修改 (' + openComments.length + ')' }}</button>
          </div>
          <div v-if="versionsPanelOpen" class="ad__versions" data-artifact-versions>
            <button
              v-for="item in versionOptions"
              :key="'hist-' + item.version"
              type="button"
              class="ad__version-item"
              :class="{ 'is-active': item.version === viewVersion }"
              :data-artifact-version-option="item.version"
              @click="selectVersion(item.version)"
            >
              <span class="ad__version-item__no">v{{ item.version }}</span>
              <span class="ad__version-item__author">{{ authorLabel(item.author) }}</span>
              <span class="ad__version-item__summary">{{ item.summary || '（无摘要）' }}</span>
              <span class="ad__version-item__time">{{ formatTime(item.createdAt) }}</span>
            </button>
          </div>
          <div v-if="noticeText" class="ad__notice" :class="'is-' + noticeKind" data-artifact-notice :data-artifact-notice-kind="noticeKind" role="status">{{ noticeText }}</div>
          <div v-if="updateAvailable > currentVersion" class="ad__update" data-artifact-update-available>
            <span>AI 已更新到 v{{ updateAvailable }}；你正在编辑，已保留当前内容。</span>
            <button type="button" class="ad__btn ad__btn--primary" data-artifact-load-latest @click="loadLatestVersion">加载新版本</button>
          </div>
        </header>
        <div class="ad__body">
          <div class="ad__main">
            <div v-if="loading && !loaded" class="ad__placeholder" data-artifact-loading>正在加载路书…</div>
            <div v-else-if="loadError" class="ad__placeholder ad__placeholder--error" data-artifact-load-error>
              <p>{{ loadError }}</p>
              <button type="button" class="ad__btn" @click="retryOpen">重试</button>
            </div>
            <iframe
              v-else-if="loaded && show"
              :key="frameKey"
              ref="frame"
              class="ad__frame"
              data-artifact-frame
              :srcdoc="srcdoc"
              sandbox="allow-scripts allow-forms"
              referrerpolicy="no-referrer"
              :title="title || '路书文档'"
              @load="onFrameLoad"
            />
            <div v-if="mode === 'edit' && loaded" class="ad__hint" data-artifact-mode-hint>编辑模式：点击页面中的标题、段落或列表项即可修改文字，完成后点「保存」。</div>
            <div v-if="mode === 'comment' && loaded" class="ad__hint" data-artifact-mode-hint>评论模式：点击页面元素或拖拽框选区域，然后输入修改意见。</div>
          </div>
          <aside v-if="loaded && show && (comments.length > 0 || mode === 'comment')" class="ad__comments" data-artifact-comments-panel>
            <div class="ad__comments-head">
              <span class="ad__comments-title">评论</span>
              <span class="ad__comments-count" data-artifact-comment-count>{{ openComments.length }} 条待提交</span>
            </div>
            <div v-if="openComments.length === 0" class="ad__comments-empty" data-artifact-comments-empty>暂无待提交的评论。切换到「添加评论」后在页面上点选或框选元素。</div>
            <ul v-else class="ad__comment-list" data-artifact-comment-list>
              <li v-for="(item, index) in openComments" :key="item.id" class="ad__comment" :data-artifact-comment="item.id" :data-artifact-comment-status="item.status">
                <div class="ad__comment-head">
                  <span class="ad__comment-no">{{ index + 1 }}</span>
                  <span class="ad__comment-status">{{ statusLabel(item.status) }}</span>
                  <span class="ad__comment-spacer"></span>
                  <button type="button" class="ad__comment-del" data-artifact-comment-delete :data-artifact-comment-id="item.id" :disabled="busy" @click="onDeleteComment(item)">删除</button>
                </div>
                <div class="ad__comment-text" data-artifact-comment-text>{{ item.comment }}</div>
                <div v-if="item.anchor && item.anchor.text" class="ad__comment-anchor" :title="item.anchor.selector">“{{ item.anchor.text.slice(0, 60) }}”</div>
              </li>
            </ul>
            <details v-if="closedComments.length" class="ad__closed" data-artifact-comments-history>
              <summary>已提交 / 已解决（{{ closedComments.length }}）</summary>
              <ul class="ad__comment-list">
                <li v-for="item in closedComments" :key="'closed-' + item.id" class="ad__comment is-closed" :data-artifact-comment="item.id" :data-artifact-comment-status="item.status">
                  <div class="ad__comment-head">
                    <span class="ad__comment-status">{{ statusLabel(item.status) }}</span>
                    <span class="ad__comment-spacer"></span>
                    <span v-if="item.status === 'resolved' && item.resolvedVersion" class="ad__comment-resolved">已在 v{{ item.resolvedVersion }} 解决</span>
                  </div>
                  <div class="ad__comment-text">{{ item.comment }}</div>
                </li>
              </ul>
            </details>
          </aside>
        </div>
      </div>
    </n-drawer-content>
  </n-drawer>
</template>

<style scoped>
.ad { display: flex; flex-direction: column; height: 100vh; min-height: 0; background: #fff; color: #0f172a; font-size: 13px; }
.ad__top { flex: none; border-bottom: 1px solid #e2e8f0; background: #f8fafc; padding: 10px 16px 10px; display: flex; flex-direction: column; gap: 8px; }
.ad__row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.ad__glyph { display: inline-grid; place-items: center; width: 28px; height: 28px; border-radius: 8px; background: #eff6ff; color: #2563eb; flex: none; }
.ad__title { font-size: 15px; font-weight: 700; color: #0f172a; max-width: 44vw; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ad__version { display: inline-grid; place-items: center; height: 20px; padding: 0 8px; border-radius: 999px; background: #dbeafe; color: #1d4ed8; font-size: 11.5px; font-weight: 700; line-height: 1; }
.ad__author { display: inline-grid; place-items: center; height: 20px; padding: 0 8px; border-radius: 999px; background: #e2e8f0; color: #475569; font-size: 11.5px; font-weight: 600; line-height: 1; }
.ad__readonly-tag { display: inline-grid; place-items: center; height: 20px; padding: 0 8px; border-radius: 999px; background: #fef3c7; color: #92400e; font-size: 11.5px; font-weight: 600; line-height: 1; }
.ad__spacer { flex: 1; }
.ad__modes { display: inline-flex; border: 1px solid #cbd5e1; border-radius: 9px; overflow: hidden; background: #fff; }
.ad__mode { border: 0; border-right: 1px solid #e2e8f0; background: transparent; color: #475569; padding: 5px 12px; font-size: 12.5px; font-weight: 600; cursor: pointer; }
.ad__mode:last-child { border-right: 0; }
.ad__mode:hover:not(:disabled) { background: #f1f5f9; }
.ad__mode.is-active { background: #2563eb; color: #fff; }
.ad__mode:disabled { opacity: .5; cursor: default; }
.ad__btn { border: 1px solid #cbd5e1; border-radius: 8px; background: #fff; color: #334155; padding: 5px 12px; font-size: 12.5px; font-weight: 600; cursor: pointer; white-space: nowrap; }
.ad__btn:hover:not(:disabled) { background: #f1f5f9; }
.ad__btn:disabled { opacity: .55; cursor: default; }
.ad__btn--primary { border-color: #2563eb; background: #2563eb; color: #fff; }
.ad__btn--primary:hover:not(:disabled) { background: #1d4ed8; border-color: #1d4ed8; }
.ad__btn--ghost { color: #475569; }
.ad__btn--submit { border-color: #bfdbfe; background: #eff6ff; color: #1d4ed8; }
.ad__btn--submit:hover:not(:disabled) { background: #dbeafe; }
.ad__export { position: relative; display: inline-flex; }
.ad__export-menu { position: absolute; top: calc(100% + 4px); right: 0; z-index: 30; min-width: 168px; display: flex; flex-direction: column; gap: 2px; padding: 5px; border: 1px solid #cbd5e1; border-radius: 9px; background: #fff; box-shadow: 0 8px 24px rgba(15, 23, 42, 0.14); }
.ad__export-item { border: 0; border-radius: 6px; background: transparent; color: #334155; padding: 6px 10px; font-size: 12.5px; font-weight: 600; text-align: left; white-space: nowrap; cursor: pointer; }
.ad__export-item:hover:not(:disabled) { background: #f1f5f9; }
.ad__export-item:disabled { opacity: .55; cursor: default; }
.ad__close { border: 0; background: transparent; color: #64748b; font-size: 22px; line-height: 1; width: 30px; height: 30px; border-radius: 8px; cursor: pointer; }
.ad__close:hover { background: #e2e8f0; color: #0f172a; }
.ad__version-pick { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; color: #64748b; }
.ad__select { max-width: 260px; border: 1px solid #cbd5e1; border-radius: 8px; background: #fff; color: #334155; padding: 4px 8px; font-size: 12.5px; }
.ad__versions { display: flex; flex-direction: column; gap: 4px; border: 1px solid #e2e8f0; border-radius: 10px; background: #fff; padding: 6px; max-height: 180px; overflow-y: auto; }
.ad__version-item { display: flex; align-items: center; gap: 8px; width: 100%; text-align: left; border: 0; border-radius: 7px; background: transparent; padding: 6px 8px; font-size: 12.5px; color: #334155; cursor: pointer; }
.ad__version-item:hover { background: #f1f5f9; }
.ad__version-item.is-active { background: #eff6ff; color: #1d4ed8; }
.ad__version-item__no { font-weight: 700; flex: none; }
.ad__version-item__author { flex: none; color: #64748b; font-size: 11.5px; }
.ad__version-item__summary { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ad__version-item__time { flex: none; color: #94a3b8; font-size: 11px; }
.ad__notice { border-radius: 8px; padding: 6px 10px; font-size: 12.5px; line-height: 1.5; background: #eff6ff; color: #1e40af; }
.ad__notice.is-success { background: #ecfdf5; color: #065f46; }
.ad__notice.is-warning { background: #fffbeb; color: #92400e; }
.ad__notice.is-error { background: #fef2f2; color: #991b1b; }
.ad__update { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; border-radius: 8px; padding: 6px 10px; background: #fffbeb; color: #92400e; font-size: 12.5px; }
.ad__body { flex: 1; min-height: 0; display: flex; }
.ad__main { position: relative; flex: 1; min-width: 0; display: flex; flex-direction: column; background: #e2e8f0; }
.ad__frame { display: block; flex: 1; width: 100%; min-height: 0; border: 0; background: #fff; }
.ad__placeholder { flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 10px; color: #64748b; background: #fff; padding: 32px; text-align: center; }
.ad__placeholder--error { color: #b91c1c; }
.ad__hint { flex: none; padding: 6px 14px; background: #eff6ff; color: #1e40af; font-size: 12px; border-top: 1px solid #bfdbfe; }
.ad__comments { flex: none; width: 292px; border-left: 1px solid #e2e8f0; background: #fff; overflow-y: auto; padding: 12px 12px 24px; display: flex; flex-direction: column; gap: 8px; }
.ad__comments-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.ad__comments-title { font-size: 13px; font-weight: 700; color: #0f172a; }
.ad__comments-count { font-size: 11.5px; color: #2563eb; background: #eff6ff; border-radius: 999px; padding: 2px 8px; font-weight: 600; }
.ad__comments-empty { font-size: 12px; color: #94a3b8; line-height: 1.6; padding: 8px 2px; }
.ad__comment-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 8px; }
.ad__comment { border: 1px solid #e2e8f0; border-radius: 10px; padding: 8px 10px; background: #f8fafc; }
.ad__comment.is-closed { background: #fff; }
.ad__comment-head { display: flex; align-items: center; gap: 6px; }
.ad__comment-no { display: inline-grid; place-items: center; width: 18px; height: 18px; border-radius: 999px; background: #2563eb; color: #fff; font-size: 11px; font-weight: 700; }
.ad__comment-status { font-size: 11px; font-weight: 600; color: #b45309; background: #fef3c7; border-radius: 999px; padding: 1px 7px; }
.ad__comment.is-closed .ad__comment-status { color: #475569; background: #e2e8f0; }
.ad__comment-spacer { flex: 1; }
.ad__comment-del { border: 0; background: transparent; color: #b91c1c; font-size: 12px; cursor: pointer; padding: 2px 4px; border-radius: 6px; }
.ad__comment-del:hover:not(:disabled) { background: #fee2e2; }
.ad__comment-del:disabled { opacity: .5; cursor: default; }
.ad__comment-text { margin-top: 6px; font-size: 12.5px; line-height: 1.55; color: #1e293b; white-space: pre-wrap; word-break: break-word; }
.ad__comment-anchor { margin-top: 5px; font-size: 11.5px; color: #64748b; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ad__comment-resolved { font-size: 11px; color: #047857; }
.ad__closed { margin-top: 4px; }
.ad__closed summary { cursor: pointer; font-size: 12px; color: #64748b; padding: 4px 0; user-select: none; }
.ad__closed .ad__comment-list { margin-top: 6px; }
</style>
