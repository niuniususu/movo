<script setup lang="ts">
import { computed } from 'vue'
import type { BlockAction, BlockEnvelope, BlockSubmit } from '../../blocks/types'
import BlockShell from './BlockShell.vue'
import BlockStateBadge from './BlockStateBadge.vue'
import {
  actionButtonClass,
  asArray,
  asRecord,
  asText,
  diffLines,
  normalizeActions,
  toVersionNumber,
  versionLabel,
} from './contentBlockHelpers'
import type { DiffLine } from './contentBlockHelpers'
import { isRecord } from './blockForm'

const props = defineProps<{ block: BlockEnvelope }>()

const emit = defineEmits<{
  (e: 'action', action: BlockAction): void
  (e: 'submit', payload: BlockSubmit): void
}>()

const payload = computed(() => asRecord(props.block && props.block.payload))
const meta = computed(() => asRecord(props.block && props.block.meta))
const blockType = computed(() => asText(props.block && props.block.type))
const blockState = computed(() => asText(props.block && props.block.state).trim().toLowerCase())
const actions = computed<BlockAction[]>(() => normalizeActions(props.block))
const artifactId = computed(() => asText(payload.value.artifactId).trim())
const payloadVersion = computed(() => toVersionNumber(payload.value.version))
const payloadTitle = computed(() => asText(payload.value.title).trim())
/** BlockShell header 已显示 meta.title（缺省为类型默认名），正文只在 payload.title 不同的时候再展示。 */
const showPayloadTitle = computed(() => payloadTitle.value !== '' && payloadTitle.value !== asText(meta.value.title).trim())

function emitAction(action: BlockAction): void {
  emit('action', action)
}

// ---------------- artifact ----------------
const ARTIFACT_KIND_LABELS: Record<string, string> = {
  html: 'HTML 文档',
  doc: '文档',
  document: '文档',
  docx: 'Word 文档',
  md: 'Markdown',
  markdown: 'Markdown',
  pdf: 'PDF',
  sheet: '表格',
  xlsx: '表格',
  slide: '演示文稿',
  pptx: '演示文稿',
}
const artifactKind = computed(() => asText(payload.value.kind).trim())
const artifactKindLabel = computed(() => {
  const kind = artifactKind.value
  if (!kind) return ''
  return ARTIFACT_KIND_LABELS[kind.toLowerCase()] || kind
})
const artifactSummary = computed(() => asText(payload.value.summary).trim())
const artifactAuthor = computed(() => asText(payload.value.author).trim())

const aiOpenAction = computed<BlockAction | undefined>(() => {
  for (const action of actions.value) {
    if (action.kind === 'open_artifact') return action
  }
  return undefined
})

const artifactMainAction = computed<BlockAction>(() => {
  const fromAi = aiOpenAction.value
  if (fromAi) {
    const action: BlockAction = { ...fromAi, label: fromAi.label || '打开文档', style: fromAi.style || 'primary' }
    if (!action.artifactId) action.artifactId = artifactId.value
    if (action.version === undefined && payloadVersion.value !== undefined) action.version = payloadVersion.value
    return action
  }
  const action: BlockAction = {
    key: 'open',
    label: '打开文档',
    kind: 'open_artifact',
    artifactId: artifactId.value,
    style: 'primary',
  }
  if (payloadVersion.value !== undefined) action.version = payloadVersion.value
  return action
})

// ---------------- artifact-editor ----------------
type EditorMode = 'view' | 'edit' | 'comment'
interface EditorModeMeta {
  label: string
  hint: string
  badge: string
}
const EDITOR_MODES: Record<EditorMode, EditorModeMeta> = {
  view: { label: '查看文档', hint: '以只读方式查看当前文档内容', badge: '查看模式' },
  edit: { label: '编辑文档', hint: '进入编辑模式，可修改文档内容', badge: '编辑模式' },
  comment: { label: '添加评论', hint: '进入评论模式，可在文档上添加批注', badge: '评论模式' },
}
const editorMode = computed<EditorMode>(() => {
  const raw = asText(payload.value.mode).trim().toLowerCase()
  if (raw === 'edit' || raw === 'comment') return raw
  return 'view'
})
const editorMeta = computed<EditorModeMeta>(() => EDITOR_MODES[editorMode.value])
const editorMainAction = computed<BlockAction>(() => {
  const action: BlockAction = {
    key: 'open',
    label: editorMeta.value.label,
    kind: 'open_artifact',
    artifactId: artifactId.value,
    style: 'primary',
  }
  if (payloadVersion.value !== undefined) action.version = payloadVersion.value
  return action
})

// ---------------- comments ----------------
interface CommentItem {
  id: string
  anchor: string
  text: string
  author: string
  createdAt: string
  status: 'open' | 'resolved'
}
const commentItems = computed<CommentItem[]>(() =>
  asArray(payload.value.items).map((raw, index) => {
    const item = asRecord(raw)
    const rawStatus = asText(item.status).trim().toLowerCase()
    const resolved = rawStatus === 'resolved' || rawStatus === 'closed' || rawStatus === 'done' || rawStatus === '已解决'
    const status: 'open' | 'resolved' = resolved ? 'resolved' : 'open'
    return {
      id: asText(item.id).trim() || String(index + 1),
      anchor: asText(item.anchor).trim(),
      text: asText(item.text),
      author: asText(item.author).trim() || '匿名用户',
      createdAt: asText(item.createdAt).trim(),
      status,
    }
  }),
)
const commentResolvedCount = computed(() => commentItems.value.filter((item) => item.status === 'resolved').length)
const commentOpenCount = computed(() => {
  if (commentItems.value.length === 0) {
    const declared = payload.value.unresolved
    if (typeof declared === 'number' && Number.isFinite(declared)) return Math.max(0, declared)
    if (typeof declared === 'string' && declared.trim() !== '' && Number.isFinite(Number(declared))) return Math.max(0, Number(declared))
  }
  return commentItems.value.filter((item) => item.status !== 'resolved').length
})

// ---------------- versions ----------------
interface VersionItem {
  version: string
  author: string
  summary: string
  createdAt: string
  current: boolean
}
const versionsCurrent = computed<string | null>(() => {
  const raw = payload.value.currentVersion
  if (raw === null || raw === undefined || raw === '') return null
  return String(raw).trim()
})
const versionItems = computed<VersionItem[]>(() =>
  asArray(payload.value.items).map((raw) => {
    const item = asRecord(raw)
    const versionText = asText(item.version).trim()
    const isCurrent =
      item.current === true ||
      (versionsCurrent.value !== null && versionText !== '' && versionText === versionsCurrent.value)
    return {
      version: versionText || '—',
      author: asText(item.author).trim(),
      summary: asText(item.summary).trim(),
      createdAt: asText(item.createdAt).trim(),
      current: isCurrent,
    }
  }),
)

const DIFF_LINE_LIMIT = 400

interface VersionDiff {
  from: string
  to: string
  lines: DiffLine[]
  truncated: boolean
  beforeTotal: number
  afterTotal: number
}

function toTextLines(value: unknown): string[] {
  if (value === null || value === undefined) return []
  const text = asText(value).replace(/\r\n?/g, '\n')
  if (text === '') return []
  return text.split('\n')
}

const versionDiff = computed<VersionDiff | null>(() => {
  const raw = payload.value.diff
  if (raw === null || raw === undefined || typeof raw !== 'object' || Array.isArray(raw)) return null
  const diff = raw as Record<string, any>
  if (diff.before === undefined && diff.after === undefined) return null
  const beforeLines = toTextLines(diff.before)
  const afterLines = toTextLines(diff.after)
  const truncated = beforeLines.length > DIFF_LINE_LIMIT || afterLines.length > DIFF_LINE_LIMIT
  return {
    from: asText(diff.from).trim(),
    to: asText(diff.to).trim(),
    lines: diffLines(beforeLines.slice(0, DIFF_LINE_LIMIT), afterLines.slice(0, DIFF_LINE_LIMIT)),
    truncated,
    beforeTotal: beforeLines.length,
    afterTotal: afterLines.length,
  }
})

// ---------------- revision-request ----------------
type RevisionStatus = 'pending' | 'running' | 'done' | 'failed'
interface RevisionStatusMeta {
  label: string
  badgeState: string
}
const REVISION_STATUS_META: Record<RevisionStatus, RevisionStatusMeta> = {
  pending: { label: '待提交', badgeState: 'pending' },
  running: { label: 'Agent 生成中', badgeState: 'running' },
  done: { label: '已完成', badgeState: 'done' },
  failed: { label: '失败', badgeState: 'failed' },
}
const revisionStatus = computed<RevisionStatus>(() => {
  const raw = asText(payload.value.status).trim().toLowerCase()
  if (raw === 'running' || raw === 'in_progress' || raw === 'processing') return 'running'
  if (raw === 'done' || raw === 'completed' || raw === 'success' || raw === 'succeeded' || raw === 'resolved') return 'done'
  if (raw === 'failed' || raw === 'error' || raw === 'failure' || raw === 'cancelled' || raw === 'rejected') return 'failed'
  if (raw === 'pending' || raw === 'todo' || raw === 'queued') return 'pending'
  // payload.status 缺省时回退到 block.state（running / done / failed / pending）。
  if (raw === '') {
    const fallback = blockState.value
    if (fallback === 'running' || fallback === 'in_progress' || fallback === 'processing' || fallback === 'active') return 'running'
    if (fallback === 'done' || fallback === 'completed' || fallback === 'success' || fallback === 'succeeded') return 'done'
    if (fallback === 'failed' || fallback === 'error' || fallback === 'cancelled' || fallback === 'expired') return 'failed'
  }
  return 'pending'
})
const revisionStatusMeta = computed<RevisionStatusMeta>(() => REVISION_STATUS_META[revisionStatus.value])

type StepState = 'done' | 'active' | 'todo' | 'failed'
interface RevisionStep {
  key: string
  label: string
  state: StepState
}

function mapRevisionStepStatus(raw: unknown): StepState {
  const value = asText(raw).trim().toLowerCase()
  if (value === 'done') return 'done'
  if (value === 'running' || value === 'active') return 'active'
  if (value === 'failed') return 'failed'
  return 'todo'
}

/** payload.steps 自定义阶段优先；为空/非法时回退默认 3 步（待提交 / Agent 生成中 / 已完成）。 */
const revisionCustomSteps = computed<RevisionStep[]>(() => {
  const out: RevisionStep[] = []
  asArray(payload.value.steps).forEach((raw, index) => {
    if (!isRecord(raw)) return
    const label = asText(raw.label).trim() || asText(raw.title).trim() || `步骤 ${index + 1}`
    const key = `${asText(raw.key).trim() || asText(raw.id).trim() || 'step'}-${index + 1}`
    out.push({ key, label, state: mapRevisionStepStatus(raw.status) })
  })
  return out
})
const revisionUsesCustomSteps = computed(() => revisionCustomSteps.value.length > 0)

const revisionSteps = computed<RevisionStep[]>(() => {
  if (revisionUsesCustomSteps.value) return revisionCustomSteps.value
  const order: Array<{ key: string; label: string }> = [
    { key: 'pending', label: '待提交' },
    { key: 'running', label: 'Agent 生成中' },
    { key: 'done', label: '已完成' },
  ]
  const status = revisionStatus.value
  return order.map((step, index) => {
    let state: StepState = 'todo'
    if (status === 'failed') {
      if (index === 0) state = 'done'
      else if (index === 1) state = 'failed'
    } else {
      const currentIndex = status === 'pending' ? 0 : status === 'running' ? 1 : 2
      if (index < currentIndex) state = 'done'
      else if (index === currentIndex) state = status === 'done' ? 'done' : 'active'
    }
    return { key: step.key, label: step.label, state }
  })
})
const revisionHasActiveStep = computed(() => revisionSteps.value.some((step) => step.state === 'active'))

const revisionFromVersion = computed(() => asText(payload.value.fromVersion).trim())
const revisionResultVersion = computed(() => asText(payload.value.resultVersion).trim())
const revisionHasVersions = computed(() => revisionFromVersion.value !== '' || revisionResultVersion.value !== '')
const revisionNote = computed(() => asText(payload.value.note).trim())
const revisionSummary = computed(() => asText(payload.value.summary).trim())
const revisionStage = computed(() => asText(payload.value.stage).trim())
const revisionStageActive = computed(() => revisionStatus.value === 'running' || revisionHasActiveStep.value)
/** 阶段行只在 payload.stage 有值时显示（旧 payload 不显示，保持原行为）；active 时带 spinner。 */
const revisionStageVisible = computed(() => revisionStage.value !== '')
const revisionPercent = computed<number | null>(() => {
  const raw = payload.value.percent
  if (raw === null || raw === undefined || raw === '') return null
  const value = typeof raw === 'number' ? raw : Number(asText(raw).trim())
  if (!Number.isFinite(value)) return null
  return Math.max(0, Math.min(100, Math.round(value)))
})
const revisionCommentCount = computed<number | null>(() => {
  const raw = payload.value.commentCount
  if (raw === null || raw === undefined || raw === '') return null
  const value = typeof raw === 'number' ? raw : Number(asText(raw).trim())
  if (!Number.isFinite(value) || value < 0) return null
  return Math.floor(value)
})
const revisionOpenArtifactId = computed(() => asText(payload.value.artifactId).trim())
const revisionOpenVersion = computed<number | undefined>(() => {
  const parsed = toVersionNumber(revisionResultVersion.value.replace(/^v/i, ''))
  return parsed !== undefined && Number.isInteger(parsed) && parsed > 0 ? parsed : undefined
})
const revisionCanOpen = computed(() => revisionStatus.value === 'done' && revisionOpenArtifactId.value !== '')
const revisionOpenAction = computed<BlockAction | null>(() => {
  if (!revisionCanOpen.value) return null
  const action: BlockAction = {
    key: 'open',
    label: '打开新版本',
    kind: 'open_artifact',
    artifactId: revisionOpenArtifactId.value,
    style: 'primary',
  }
  if (revisionOpenVersion.value !== undefined) action.version = revisionOpenVersion.value
  return action
})
function openRevisionArtifact(): void {
  if (revisionOpenAction.value) emitAction(revisionOpenAction.value)
}

// ---------------- export-menu ----------------
const DEFAULT_EXPORT_FORMATS = ['html', 'md', 'docx', 'pdf']
const EXPORT_FORMAT_LABELS: Record<string, string> = { html: 'HTML', md: 'Markdown', docx: 'Word', pdf: 'PDF' }
const exportFormats = computed<string[]>(() => {
  const raw = asArray(payload.value.formats)
    .map((item) => asText(item).trim().toLowerCase())
    .filter((item) => item !== '')
  const unique: string[] = []
  for (const item of raw) {
    if (unique.indexOf(item) < 0) unique.push(item)
  }
  return unique.length ? unique : DEFAULT_EXPORT_FORMATS.slice()
})
function exportFormatLabel(format: string): string {
  return EXPORT_FORMAT_LABELS[format] || format.toUpperCase()
}
const exportNote = computed(() => asText(payload.value.note).trim())
const exportState = computed<'idle' | 'exporting' | 'exported' | 'error'>(() => {
  const state = blockState.value
  if (state === 'exporting') return 'exporting'
  if (state === 'exported') return 'exported'
  if (state === 'error' || state === 'failed') return 'error'
  return 'idle'
})
const exportErrorMessage = computed(() => asText(payload.value.error).trim() || '导出失败，请稍后重试')
const exportActions = computed<BlockAction[]>(() =>
  exportFormats.value.map((format) => {
    const action: BlockAction = {
      key: 'export-' + format,
      label: '导出 ' + exportFormatLabel(format),
      kind: 'export_artifact',
      artifactId: artifactId.value,
      format,
      style: format === 'pdf' ? 'primary' : 'default',
    }
    if (payloadVersion.value !== undefined) action.version = payloadVersion.value
    return action
  }),
)

// ---------------- footer actions（所有 D 族块） ----------------
interface FooterButton {
  action: BlockAction
  disabled: boolean
}

const footerButtons = computed<FooterButton[]>(() => {
  const out: FooterButton[] = []
  const push = (action: BlockAction, disabled = false): void => {
    out.push({ action, disabled })
  }
  if (blockType.value === 'artifact') {
    const fromAi = aiOpenAction.value
    const main = artifactMainAction.value
    push(main, !main.artifactId)
    for (const action of actions.value) {
      if (fromAi && action === fromAi) continue
      push(action)
    }
    return out
  }
  if (blockType.value === 'artifact-editor') {
    const main = editorMainAction.value
    push(main, !main.artifactId)
    for (const action of actions.value) {
      if (action.kind === 'open_artifact') continue
      push(action)
    }
    return out
  }
  if (blockType.value === 'export-menu') {
    for (const action of actions.value) {
      const format = asText(action.format).trim().toLowerCase()
      if (action.kind === 'export_artifact' && exportFormats.value.indexOf(format) >= 0) continue
      push(action)
    }
    return out
  }
  if (blockType.value === 'revision-request' && revisionCanOpen.value) {
    // 已由组件内 data-revision-open 主按钮提供「打开新版本」，footer 不再重复渲染 open_artifact。
    for (const action of actions.value) {
      if (action.kind === 'open_artifact') continue
      push(action)
    }
    return out
  }
  for (const action of actions.value) push(action)
  return out
})
</script>

<template>
  <BlockShell :block="block">
    <!-- artifact -->
    <template v-if="blockType === 'artifact'">
      <div class="artifact">
        <h4 v-if="showPayloadTitle" class="artifact__title">{{ payloadTitle }}</h4>
        <div v-if="artifactKindLabel || payloadVersion !== undefined || artifactAuthor" class="artifact__meta">
          <span v-if="artifactKindLabel" class="artifact__chip">{{ artifactKindLabel }}</span>
          <span v-if="payloadVersion !== undefined" class="artifact__chip artifact__chip--version">v{{ payloadVersion }}</span>
          <span v-if="artifactAuthor" class="artifact__author">作者：{{ artifactAuthor }}</span>
        </div>
        <p v-if="artifactSummary" class="artifact__summary">{{ artifactSummary }}</p>
        <p
          v-if="!showPayloadTitle && !artifactKindLabel && payloadVersion === undefined && !artifactAuthor && !artifactSummary"
          class="blk-empty"
        >暂无文档信息</p>
      </div>
    </template>

    <!-- artifact-editor -->
    <template v-else-if="blockType === 'artifact-editor'">
      <div class="editor">
        <div class="editor__row">
          <span class="editor__mode" :class="'editor__mode--' + editorMode">{{ editorMeta.badge }}</span>
          <span class="editor__hint">{{ editorMeta.hint }}</span>
        </div>
        <p v-if="payloadVersion !== undefined" class="editor__version">文档版本 v{{ payloadVersion }}</p>
      </div>
    </template>

    <!-- comments -->
    <template v-else-if="blockType === 'comments'">
      <div class="comments">
        <template v-if="commentItems.length">
          <div class="comments__summary">
            <span class="comments__count comments__count--open">待处理 {{ commentOpenCount }}</span>
            <span class="comments__count comments__count--resolved">已解决 {{ commentResolvedCount }}</span>
            <span v-if="payloadVersion !== undefined" class="comments__version">版本 v{{ payloadVersion }}</span>
          </div>
          <ul class="comments__list">
            <li
              v-for="(item, i) in commentItems"
              :key="item.id + '-' + i"
              class="comment-card"
              :class="'comment-card--' + item.status"
            >
              <div class="comment-card__head">
                <span class="comment-card__author">{{ item.author }}</span>
                <span v-if="item.createdAt" class="comment-card__time">{{ item.createdAt }}</span>
                <span class="comment-card__state">
                  <BlockStateBadge :state="item.status" :label="item.status === 'resolved' ? '已解决' : '待处理'" />
                </span>
              </div>
              <blockquote v-if="item.anchor" class="comment-card__anchor">{{ item.anchor }}</blockquote>
              <p v-if="item.text" class="comment-card__text">{{ item.text }}</p>
              <p v-else class="comment-card__text comment-card__text--empty">（无评论正文）</p>
            </li>
          </ul>
        </template>
        <p v-else class="blk-empty">暂无评论</p>
      </div>
    </template>

    <!-- versions -->
    <template v-else-if="blockType === 'versions'">
      <div class="versions">
        <template v-if="versionItems.length">
          <ol class="versions__list">
            <li
              v-for="(item, i) in versionItems"
              :key="i"
              class="version-item"
              :class="{ 'is-current': item.current }"
            >
              <div class="version-item__rail" aria-hidden="true">
                <span class="version-item__dot"></span>
                <span v-if="i < versionItems.length - 1" class="version-item__line"></span>
              </div>
              <div class="version-item__body">
                <div class="version-item__head">
                  <span class="version-item__tag">{{ versionLabel(item.version) }}</span>
                  <BlockStateBadge v-if="item.current" state="done" label="当前版本" />
                  <span v-if="item.author" class="version-item__author">{{ item.author }}</span>
                  <span v-if="item.createdAt" class="version-item__time">{{ item.createdAt }}</span>
                </div>
                <p v-if="item.summary" class="version-item__summary">{{ item.summary }}</p>
              </div>
            </li>
          </ol>
        </template>
        <p v-else class="blk-empty">暂无版本记录</p>

        <section v-if="versionDiff" class="diff" aria-label="版本差异">
          <div class="diff__head">
            <span class="diff__title">版本差异</span>
            <span v-if="versionDiff.from || versionDiff.to" class="diff__range">v{{ versionDiff.from || '—' }} → v{{ versionDiff.to || '—' }}</span>
          </div>
          <div class="diff__lines" role="group" aria-label="逐行差异">
            <template v-if="versionDiff.lines.length">
              <div
                v-for="(line, li) in versionDiff.lines"
                :key="li"
                class="diff__line"
                :class="'diff__line--' + line.type"
              >
                <span class="diff__sign" aria-hidden="true">{{ line.type === 'removed' ? '-' : line.type === 'added' ? '+' : ' ' }}</span>
                <span class="diff__text">{{ line.text }}</span>
              </div>
            </template>
            <p v-else class="diff__empty">两个版本内容一致</p>
          </div>
          <p v-if="versionDiff.truncated" class="diff__notice">
            文本较长，仅比对前 {{ DIFF_LINE_LIMIT }} 行（修改前共 {{ versionDiff.beforeTotal }} 行，修改后共 {{ versionDiff.afterTotal }} 行）。
          </p>
        </section>
      </div>
    </template>

    <!-- revision-request -->
    <template v-else-if="blockType === 'revision-request'">
      <div class="revision">
        <div class="revision__top">
          <BlockStateBadge :state="revisionStatusMeta.badgeState" :label="revisionStatusMeta.label" />
          <span v-if="revisionHasVersions" class="revision__versions">
            <span class="revision__ver">{{ versionLabel(revisionFromVersion) }}</span>
            <span class="revision__arrow" aria-hidden="true">→</span>
            <span class="revision__ver revision__ver--result">{{ revisionResultVersion ? versionLabel(revisionResultVersion) : '待生成' }}</span>
          </span>
          <span v-if="revisionCommentCount !== null" class="revision__comments" data-revision-comment-count>{{ revisionCommentCount }} 条批注</span>
        </div>
        <h4 v-if="showPayloadTitle" class="revision__title">{{ payloadTitle }}</h4>
        <div v-if="revisionPercent !== null" class="revision__progress-wrap">
          <div
            class="revision__progress"
            data-revision-percent
            :data-revision-percent-value="revisionPercent"
            role="progressbar"
            aria-label="修订进度"
            aria-valuemin="0"
            aria-valuemax="100"
            :aria-valuenow="revisionPercent"
          >
            <span class="revision__progress-bar" :style="{ width: revisionPercent + '%' }"></span>
          </div>
          <span class="revision__progress-text">{{ revisionPercent }}%</span>
        </div>
        <p
          v-if="revisionStageVisible"
          class="revision__stage"
          :class="{ 'revision__stage--active': revisionStageActive }"
          data-revision-stage
        >
          <span v-if="revisionStageActive" class="revision__spinner" aria-hidden="true"></span>
          <span>{{ revisionStage }}</span>
        </p>
        <ol class="revision__steps" aria-label="修订状态">
          <li
            v-for="(step, si) in revisionSteps"
            :key="step.key"
            class="revision__step"
            :class="'revision__step--' + step.state"
            :aria-current="step.state === 'active' ? 'step' : undefined"
            data-revision-step
            :data-revision-step-state="step.state"
          >
            <span class="revision__step-dot" aria-hidden="true">{{ step.state === 'done' ? '✓' : step.state === 'failed' ? '!' : si + 1 }}</span>
            <span class="revision__step-label">{{ step.label }}</span>
            <span v-if="si < revisionSteps.length - 1" class="revision__step-line" aria-hidden="true"></span>
          </li>
        </ol>
        <p v-if="revisionNote" class="revision__block">
          <span class="revision__block-label">修订说明</span>
          <span class="revision__block-text">{{ revisionNote }}</span>
        </p>
        <p v-if="revisionSummary" class="revision__block">
          <span class="revision__block-label">结果摘要</span>
          <span class="revision__block-text">{{ revisionSummary }}</span>
        </p>
        <div v-if="revisionCanOpen" class="revision__actions">
          <button type="button" class="blk-btn blk-btn--primary" data-revision-open @click="openRevisionArtifact">打开新版本</button>
        </div>
      </div>
    </template>

    <!-- export-menu -->
    <template v-else-if="blockType === 'export-menu'">
      <div class="export">
        <p class="export__hint">选择导出格式</p>
        <div class="export__grid" role="group" aria-label="导出格式">
          <button
            v-for="action in exportActions"
            :key="action.key"
            type="button"
            class="export__btn"
            :class="{ 'export__btn--primary': action.style === 'primary' }"
            :disabled="exportState === 'exporting' || !artifactId"
            @click="emitAction(action)"
          >{{ action.label }}</button>
        </div>
        <p v-if="exportState === 'exporting'" class="export__status export__status--loading" role="status" aria-live="polite">
          <span class="export__spinner" aria-hidden="true"></span>正在导出，请稍候…
        </p>
        <p v-else-if="exportState === 'error'" class="export__status export__status--error" role="alert">{{ exportErrorMessage }}</p>
        <p v-else-if="exportState === 'exported'" class="export__status export__status--done" role="status">已导出，请查收文件</p>
        <p v-if="!artifactId" class="export__status export__status--error">缺少文档标识，暂时无法导出</p>
        <p v-if="exportNote" class="export__note">{{ exportNote }}</p>
      </div>
    </template>

    <p v-else class="blk-empty">暂不支持的内容</p>

    <template v-if="footerButtons.length" #footer>
      <div class="blk-actions">
        <button
          v-for="(btn, bi) in footerButtons"
          :key="btn.action.key + '-' + bi"
          type="button"
          :class="actionButtonClass(btn.action)"
          :disabled="btn.disabled"
          @click="emitAction(btn.action)"
        >{{ btn.action.label }}</button>
      </div>
    </template>
  </BlockShell>
</template>

<style scoped>
.blk-empty {
  margin: 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--m-muted, #6b7280);
}

/* ---------- footer buttons ---------- */
.blk-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 8px;
}
.blk-btn {
  appearance: none;
  border: 1px solid var(--m-border, #e5e7eb);
  background: var(--m-bg, #fff);
  color: var(--m-text, #111827);
  font-size: 13px;
  line-height: 1.4;
  font-weight: 500;
  padding: 6px 12px;
  border-radius: 8px;
  cursor: pointer;
  transition: border-color 0.15s ease, color 0.15s ease, background-color 0.15s ease;
}
.blk-btn:hover {
  border-color: var(--m-primary, #2563eb);
  color: var(--m-primary, #2563eb);
}
.blk-btn--primary {
  background: var(--m-primary, #2563eb);
  border-color: var(--m-primary, #2563eb);
  color: #fff;
}
.blk-btn--primary:hover {
  color: #fff;
  filter: brightness(1.05);
}
.blk-btn--danger {
  color: var(--m-danger, #dc2626);
  border-color: var(--m-danger, #dc2626);
}
.blk-btn:focus-visible {
  outline: 2px solid var(--m-primary, #2563eb);
  outline-offset: 2px;
}
.blk-btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

/* ---------- artifact ---------- */
.artifact__title {
  margin: 0 0 6px;
  font-size: 15px;
  font-weight: 600;
  line-height: 1.5;
  color: var(--m-text, #111827);
  overflow-wrap: anywhere;
}
.artifact__meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 8px;
  font-size: 12px;
  color: var(--m-muted, #6b7280);
}
.artifact__chip {
  display: inline-block;
  padding: 1px 8px;
  border-radius: 999px;
  background: var(--m-bg-soft, #f3f4f6);
  color: var(--m-text, #111827);
  font-size: 11px;
  font-weight: 600;
  line-height: 1.6;
  white-space: nowrap;
}
.artifact__chip--version {
  background: var(--m-primary-soft, #eff6ff);
  color: var(--m-primary, #2563eb);
  font-variant-numeric: tabular-nums;
}
.artifact__author { font-size: 12px; }
.artifact__summary {
  margin: 8px 0 0;
  font-size: 13px;
  line-height: 1.7;
  color: var(--m-text, #111827);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

/* ---------- artifact-editor ---------- */
.editor__row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.editor__mode {
  display: inline-block;
  padding: 1px 8px;
  border-radius: 999px;
  background: var(--m-primary-soft, #eff6ff);
  color: var(--m-primary, #2563eb);
  font-size: 12px;
  font-weight: 600;
  line-height: 1.5;
  white-space: nowrap;
}
.editor__mode--edit {
  background: var(--m-warning-soft, #fffbeb);
  color: var(--m-warning, #b45309);
}
.editor__mode--comment {
  background: var(--m-positive-soft, #f0fdf4);
  color: var(--m-positive, #15803d);
}
.editor__hint {
  font-size: 13px;
  line-height: 1.6;
  color: var(--m-muted, #6b7280);
}
.editor__version {
  margin: 6px 0 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--m-muted, #6b7280);
  font-variant-numeric: tabular-nums;
}

/* ---------- comments ---------- */
.comments__summary {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}
.comments__count {
  display: inline-block;
  padding: 1px 8px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
  line-height: 1.5;
  white-space: nowrap;
}
.comments__count--open {
  color: var(--m-warning, #b45309);
  background: var(--m-warning-soft, #fffbeb);
}
.comments__count--resolved {
  color: var(--m-positive, #15803d);
  background: var(--m-positive-soft, #f0fdf4);
}
.comments__version {
  margin-left: auto;
  font-size: 12px;
  color: var(--m-muted, #6b7280);
  font-variant-numeric: tabular-nums;
}
.comments__list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.comment-card {
  padding: 10px 12px;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 10px;
  background: var(--m-bg, #fff);
}
.comment-card--resolved { background: var(--m-bg-soft, #f9fafb); }
.comment-card__head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}
.comment-card__author {
  font-size: 13px;
  font-weight: 600;
  color: var(--m-text, #111827);
}
.comment-card__time {
  font-size: 12px;
  color: var(--m-muted, #6b7280);
}
.comment-card__state { margin-left: auto; }
.comment-card__anchor {
  margin: 0 0 6px;
  padding: 6px 10px;
  border-left: 3px solid var(--m-primary, #2563eb);
  border-radius: 0 6px 6px 0;
  background: var(--m-primary-soft, #eff6ff);
  font-size: 12px;
  line-height: 1.6;
  color: var(--m-text, #111827);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.comment-card__text {
  margin: 0;
  font-size: 13px;
  line-height: 1.7;
  color: var(--m-text, #111827);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.comment-card__text--empty { color: var(--m-muted, #6b7280); }

/* ---------- versions ---------- */
.versions__list {
  list-style: none;
  margin: 0;
  padding: 0;
}
.version-item {
  display: flex;
  gap: 12px;
}
.version-item__rail {
  flex: 0 0 auto;
  display: flex;
  flex-direction: column;
  align-items: center;
  width: 14px;
}
.version-item__dot {
  flex: 0 0 auto;
  width: 10px;
  height: 10px;
  margin-top: 5px;
  border-radius: 50%;
  background: var(--m-border, #cbd5e1);
}
.version-item.is-current .version-item__dot {
  background: var(--m-primary, #2563eb);
  box-shadow: 0 0 0 3px var(--m-primary-soft, #eff6ff);
}
.version-item__line {
  flex: 1 1 auto;
  width: 2px;
  min-height: 16px;
  margin: 4px 0;
  border-radius: 2px;
  background: var(--m-border, #e5e7eb);
}
.version-item__body {
  flex: 1 1 auto;
  min-width: 0;
  padding-bottom: 14px;
}
.version-item:last-child .version-item__body { padding-bottom: 0; }
.version-item__head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 8px;
}
.version-item__tag {
  display: inline-block;
  padding: 1px 7px;
  border-radius: 6px;
  background: var(--m-bg-soft, #f3f4f6);
  color: var(--m-text, #111827);
  font-size: 12px;
  font-weight: 700;
  line-height: 1.5;
  font-variant-numeric: tabular-nums;
}
.version-item.is-current .version-item__tag {
  background: var(--m-primary-soft, #eff6ff);
  color: var(--m-primary, #2563eb);
}
.version-item__author { font-size: 12px; color: var(--m-text, #111827); }
.version-item__time { font-size: 12px; color: var(--m-muted, #6b7280); }
.version-item__summary {
  margin: 4px 0 0;
  font-size: 13px;
  line-height: 1.65;
  color: var(--m-text, #111827);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.diff {
  margin-top: 12px;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 10px;
  overflow: hidden;
  background: var(--m-bg, #fff);
}
.diff__head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding: 7px 12px;
  background: var(--m-bg-soft, #f9fafb);
  border-bottom: 1px solid var(--m-border, #e5e7eb);
}
.diff__title { font-size: 12px; font-weight: 600; color: var(--m-text, #111827); }
.diff__range {
  font-size: 12px;
  color: var(--m-muted, #6b7280);
  font-variant-numeric: tabular-nums;
}
.diff__lines {
  max-height: 420px;
  overflow: auto;
  padding: 4px 0;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, 'Liberation Mono', monospace;
  font-size: 12px;
  line-height: 1.65;
}
.diff__line {
  display: flex;
  gap: 6px;
  min-height: 1.65em;
  padding: 0 10px;
  white-space: pre;
}
.diff__line--removed {
  background: var(--m-danger-soft, #fef2f2);
  color: #991b1b;
}
.diff__line--added {
  background: var(--m-positive-soft, #f0fdf4);
  color: #166534;
}
.diff__line--same { color: var(--m-text, #111827); }
.diff__sign {
  flex: 0 0 auto;
  width: 10px;
  text-align: center;
  user-select: none;
  font-weight: 600;
  opacity: 0.8;
}
.diff__text {
  flex: 1 1 auto;
  min-width: 0;
  white-space: pre;
}
.diff__empty {
  margin: 0;
  padding: 10px 12px;
  font-family: inherit;
  font-size: 12px;
  color: var(--m-muted, #6b7280);
}
.diff__notice {
  margin: 0;
  padding: 6px 12px 8px;
  border-top: 1px dashed var(--m-border, #e5e7eb);
  font-size: 12px;
  line-height: 1.6;
  color: var(--m-muted, #6b7280);
}

/* ---------- revision-request ---------- */
.revision__top {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
}
.revision__versions {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--m-muted, #6b7280);
  font-variant-numeric: tabular-nums;
}
.revision__ver {
  display: inline-block;
  padding: 1px 7px;
  border-radius: 6px;
  background: var(--m-bg-soft, #f3f4f6);
  color: var(--m-text, #111827);
  font-weight: 600;
}
.revision__ver--result {
  background: var(--m-primary-soft, #eff6ff);
  color: var(--m-primary, #2563eb);
}
.revision__arrow { color: var(--m-muted, #6b7280); }
.revision__steps {
  list-style: none;
  display: flex;
  align-items: flex-start;
  margin: 0 0 10px;
  padding: 0;
}
.revision__step {
  position: relative;
  flex: 1 1 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  min-width: 0;
  text-align: center;
}
.revision__step-dot {
  position: relative;
  z-index: 1;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  border-radius: 50%;
  border: 1px solid var(--m-border, #e5e7eb);
  background: var(--m-bg, #fff);
  color: var(--m-muted, #6b7280);
  font-size: 11px;
  font-weight: 600;
  line-height: 1;
}
.revision__step--done .revision__step-dot {
  background: var(--m-positive, #15803d);
  border-color: var(--m-positive, #15803d);
  color: #fff;
}
.revision__step--active .revision__step-dot {
  background: var(--m-primary, #2563eb);
  border-color: var(--m-primary, #2563eb);
  color: #fff;
  box-shadow: 0 0 0 3px var(--m-primary-soft, #eff6ff);
}
.revision__step--failed .revision__step-dot {
  background: var(--m-danger, #dc2626);
  border-color: var(--m-danger, #dc2626);
  color: #fff;
}
.revision__step-label {
  font-size: 12px;
  line-height: 1.5;
  color: var(--m-muted, #6b7280);
}
.revision__step--done .revision__step-label,
.revision__step--active .revision__step-label {
  color: var(--m-text, #111827);
  font-weight: 600;
}
.revision__step--failed .revision__step-label {
  color: var(--m-danger, #dc2626);
  font-weight: 600;
}
.revision__step-line {
  position: absolute;
  top: 11px;
  left: 50%;
  width: 100%;
  height: 2px;
  background: var(--m-border, #e5e7eb);
  z-index: 0;
}
.revision__step--done .revision__step-line {
  background: var(--m-positive, #15803d);
  opacity: 0.45;
}
.revision__block {
  display: flex;
  gap: 8px;
  margin: 6px 0 0;
  font-size: 13px;
  line-height: 1.65;
  color: var(--m-text, #111827);
}
.revision__block-label {
  flex: 0 0 auto;
  font-size: 12px;
  line-height: 1.65;
  color: var(--m-muted, #6b7280);
}
.revision__block-text {
  flex: 1 1 auto;
  min-width: 0;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.revision__title {
  margin: 0 0 8px;
  font-size: 13.5px;
  font-weight: 700;
  line-height: 1.5;
  color: var(--m-text, #111827);
}
.revision__comments {
  display: inline-flex;
  align-items: center;
  padding: 1px 8px;
  border-radius: 999px;
  background: var(--m-bg-soft, #f3f4f6);
  color: var(--m-muted, #6b7280);
  font-size: 11.5px;
  font-weight: 500;
  line-height: 1.6;
  white-space: nowrap;
}
.revision__progress-wrap {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}
.revision__progress {
  flex: 1 1 auto;
  height: 6px;
  min-width: 0;
  border-radius: 999px;
  background: var(--m-bg-soft, #f3f4f6);
  overflow: hidden;
}
.revision__progress-bar {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: var(--m-primary, #2563eb);
  transition: width 0.3s ease;
}
.revision__progress-text {
  flex: none;
  font-size: 11.5px;
  line-height: 1.5;
  color: var(--m-muted, #6b7280);
  font-variant-numeric: tabular-nums;
}
.revision__stage {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 0 0 8px;
  font-size: 12.5px;
  font-weight: 500;
  line-height: 1.6;
  color: var(--m-text, #111827);
}
.revision__spinner {
  flex: none;
  width: 12px;
  height: 12px;
  border-radius: 50%;
  border: 2px solid var(--m-border, #e5e7eb);
  border-top-color: var(--m-primary, #2563eb);
  animation: revision-spin 0.8s linear infinite;
}
@keyframes revision-spin {
  to { transform: rotate(360deg); }
}
.revision__actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 10px;
}

/* ---------- export-menu ---------- */
.export {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.export__hint {
  margin: 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--m-muted, #6b7280);
}
.export__grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
  gap: 8px;
}
.export__btn {
  appearance: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-height: 34px;
  padding: 6px 12px;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 8px;
  background: var(--m-bg, #fff);
  color: var(--m-text, #111827);
  font-size: 13px;
  font-weight: 500;
  line-height: 1.4;
  cursor: pointer;
  transition: border-color 0.15s ease, color 0.15s ease, background-color 0.15s ease;
}
.export__btn:hover:not(:disabled) {
  border-color: var(--m-primary, #2563eb);
  color: var(--m-primary, #2563eb);
}
.export__btn--primary {
  background: var(--m-primary, #2563eb);
  border-color: var(--m-primary, #2563eb);
  color: #fff;
}
.export__btn--primary:hover:not(:disabled) {
  color: #fff;
  filter: brightness(1.05);
}
.export__btn:focus-visible {
  outline: 2px solid var(--m-primary, #2563eb);
  outline-offset: 2px;
}
.export__btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}
.export__status {
  margin: 0;
  font-size: 12px;
  line-height: 1.6;
}
.export__status--loading {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--m-muted, #6b7280);
}
.export__status--error { color: var(--m-danger, #dc2626); }
.export__status--done { color: var(--m-positive, #15803d); }
.export__spinner {
  display: inline-block;
  width: 12px;
  height: 12px;
  border-radius: 50%;
  border: 2px solid var(--m-border, #e5e7eb);
  border-top-color: var(--m-primary, #2563eb);
  animation: export-spin 0.8s linear infinite;
}
@keyframes export-spin {
  to { transform: rotate(360deg); }
}
.export__note {
  margin: 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--m-muted, #6b7280);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
</style>
