<script setup lang="ts">
/**
 * OutlinePlanBlock — standard `outline-plan` block (interaction family).
 *
 * A confirm-or-revise outline card for bids / long documents: the Agent writes
 * the outline into `payload` (doc overview chips + ordered sections with
 * summary / points / score / words), the user either confirms it (→ starts
 * writing the bid) or submits feedback to revise it. The block owns no state
 * machine: while `state` is pending (or empty) and there is no response it
 * renders the feedback textarea + two buttons and emits `submit`; every other
 * state is read-only and shows a receipt bar above the outline.
 *
 * No v-html, no naive-ui, no third-party dependencies.
 */
import { computed, onBeforeUnmount, ref } from 'vue'
import type { BlockAction, BlockEnvelope, BlockSubmit } from '../../blocks/types'
import { asArray, asRecord, asString, isRecord, makeUid } from './blockForm'
import BlockShell from './BlockShell.vue'

const props = defineProps<{ block: BlockEnvelope }>()

const emit = defineEmits<{
  (e: 'action', action: BlockAction): void
  (e: 'submit', payload: BlockSubmit): void
}>()

const payload = computed(() => asRecord(props.block && props.block.payload))
const rawState = computed(() => asString(props.block && props.block.state).trim().toLowerCase())
const metaTitle = computed(() => asString(props.block && props.block.meta && props.block.meta.title).trim())
const metaSubtitle = computed(() => asString(props.block && props.block.meta && props.block.meta.subtitle).trim())

// ---------------- payload-level copy ----------------
const payloadTitle = computed(() => asString(payload.value.title).trim())
const payloadSubtitle = computed(() => asString(payload.value.subtitle).trim())
const templateName = computed(() => asString(payload.value.templateName).trim())
const templateId = computed(() => asString(payload.value.templateId).trim())
const revisionNote = computed(() => asString(payload.value.revisionNote).trim())
/** BlockShell 已显示 meta.title / meta.subtitle；正文只在 payload 提供了不同文案时再展示。 */
const showPayloadTitle = computed(() => payloadTitle.value !== '' && payloadTitle.value !== metaTitle.value)
const showPayloadSubtitle = computed(() => payloadSubtitle.value !== '' && payloadSubtitle.value !== metaSubtitle.value)

const confirmLabel = computed(() => asString(payload.value.confirmLabel).trim() || '确认大纲，开始编写标书')
const reviseLabel = computed(() => asString(payload.value.reviseLabel).trim() || '按意见调整大纲')
const feedbackPlaceholder = computed(() => asString(payload.value.feedbackPlaceholder).trim() || '希望增加/删减/调整哪些章节？…')
const followUpPrompt = computed(() => asString(payload.value.followUpPrompt).trim() || '我已确认标书大纲，请开始编写标书。')
const revisePrompt = computed(() => asString(payload.value.revisePrompt).trim() || '我提交了大纲的修改意见，请按意见调整后重新给出大纲。')

// ---------------- state / response ----------------
const response = computed<Record<string, any> | null>(() => {
  const raw = props.block && props.block.response
  return isRecord(raw) ? raw : null
})
const hasResponse = computed(() => response.value !== null)
const responseActionKey = computed(() => asString(response.value && response.value.actionKey).trim())
const responseFeedback = computed(() => asString(asRecord(response.value && response.value.values).feedback).trim())
/** 只有 pending（或空 state 且没有 response）才可交互；其它状态一律只读。 */
const isInteractive = computed(() => (rawState.value === '' || rawState.value === 'pending') && !hasResponse.value)

type ReceiptTone = 'info' | 'positive' | 'warning' | 'critical' | 'neutral'
interface OutlineReceipt {
  text: string
  feedback: string
  tone: ReceiptTone
  icon: string
}

const receipt = computed<OutlineReceipt>(() => {
  const state = rawState.value
  const key = responseActionKey.value
  const feedback = responseFeedback.value
  if (state === 'failed') {
    if (key === 'confirm') return { text: '已确认大纲，但标书编写失败，请稍后重试', feedback: '', tone: 'critical', icon: '⚠️' }
    if (key === 'revise') return { text: '大纲调整失败，请稍后重试', feedback, tone: 'critical', icon: '⚠️' }
    return { text: '大纲规划生成失败，请让 Agent 重新生成', feedback: '', tone: 'critical', icon: '⚠️' }
  }
  if (state === 'expired') return { text: '该大纲规划已失效，请让 Agent 重新生成', feedback: '', tone: 'warning', icon: '⌛' }
  if (state === 'cancelled') return { text: '该大纲规划已取消，请让 Agent 重新生成', feedback: '', tone: 'neutral', icon: 'ℹ️' }
  if (key === 'revise') {
    if (state === 'done') return { text: '已完成 · 已按修改意见调整大纲', feedback, tone: 'positive', icon: '✅' }
    return { text: '已提交修改意见，Agent 正在调整大纲…', feedback, tone: 'info', icon: '⏳' }
  }
  if (key === 'confirm') {
    if (state === 'done') return { text: '已完成', feedback: '', tone: 'positive', icon: '✅' }
    return { text: '已确认大纲，正在编写标书…', feedback: '', tone: 'positive', icon: '✅' }
  }
  if (state === 'done') return { text: '已完成', feedback: '', tone: 'positive', icon: '✅' }
  if (state === 'running') return { text: 'Agent 正在处理大纲规划…', feedback: '', tone: 'info', icon: '⏳' }
  if (state === 'submitted') return { text: '已提交，等待 Agent 处理…', feedback: '', tone: 'info', icon: '⏳' }
  return { text: '当前为只读状态，如需调整请让 Agent 重新生成', feedback: '', tone: 'neutral', icon: 'ℹ️' }
})

// ---------------- doc overview chips ----------------
interface DocChip { key: string; label: string; value: string }
const docChips = computed<DocChip[]>(() => {
  const doc = asRecord(payload.value.doc)
  const chips: DocChip[] = []
  const add = (key: string, label: string, value: string): void => {
    const text = value.trim()
    if (text) chips.push({ key, label, value: text })
  }
  add('projectName', '项目名称', asString(doc.projectName))
  add('purchaser', '采购人', asString(doc.purchaser))
  add('bidType', '标书类型', asString(doc.bidType))
  add('bidDeadline', '截止', asString(doc.bidDeadline))
  add('budget', '预算', asString(doc.budget))
  add('bidder', '投标人', asString(doc.bidder))
  return chips
})

// ---------------- sections ----------------
function groupDigits(n: number): string {
  const fixed = Math.round(n * 100) / 100
  const [intPart, decPart] = String(fixed).split('.')
  const grouped = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, ',')
  return decPart ? `${grouped}.${decPart}` : grouped
}

function numericValue(value: unknown): number | null {
  if (typeof value === 'number' && Number.isFinite(value)) return value
  if (typeof value === 'string' && value.trim() !== '') {
    const n = Number(value.trim())
    if (Number.isFinite(n)) return n
  }
  return null
}

function scoreTextOf(value: unknown): string {
  const n = numericValue(value)
  if (n !== null) return `${groupDigits(n)} 分`
  const text = asString(value).trim()
  if (!text) return ''
  return /分\s*$/.test(text) ? text : `${text} 分`
}

function wordsTextOf(value: unknown): string {
  const n = numericValue(value)
  if (n !== null) return `约 ${groupDigits(n)} 字`
  return asString(value).trim()
}

interface OutlineSectionView {
  key: string
  num: string
  id: string
  title: string
  summary: string
  points: string[]
  scoreText: string
  wordsText: string
  scoreValue: number | null
  wordsValue: number | null
  required: boolean
}

const sections = computed<OutlineSectionView[]>(() => {
  const out: OutlineSectionView[] = []
  const raw = asArray(payload.value.sections)
  raw.forEach((item, index) => {
    if (!isRecord(item)) return
    const id = asString(item.id).trim() || `section-${index + 1}`
    const points = asArray(item.points)
      .map((p) => asString(p).trim())
      .filter((p) => p !== '')
    out.push({
      key: `${id}-${index}`,
      num: String(index + 1).padStart(2, '0'),
      id,
      title: asString(item.title).trim() || `第 ${index + 1} 章`,
      summary: asString(item.summary).trim(),
      points,
      scoreText: scoreTextOf(item.score),
      wordsText: wordsTextOf(item.words),
      scoreValue: numericValue(item.score),
      wordsValue: numericValue(item.words),
      required: item.required === true,
    })
  })
  return out
})

const hasSections = computed(() => sections.value.length > 0)
const totalScore = computed(() => {
  const nums = sections.value.map((s) => s.scoreValue).filter((n): n is number => n !== null)
  return nums.length ? nums.reduce((a, b) => a + b, 0) : null
})
const totalWords = computed(() => {
  const nums = sections.value.map((s) => s.wordsValue).filter((n): n is number => n !== null)
  return nums.length ? nums.reduce((a, b) => a + b, 0) : null
})
const requiredCount = computed(() => sections.value.filter((s) => s.required).length)

// ---------------- interaction ----------------
const feedback = ref('')
const error = ref('')
const feedbackId = makeUid('outline-feedback', props.block && props.block.id)
const errorId = `${feedbackId}-error`

let guardTimer: ReturnType<typeof setTimeout> | null = null
let guardLocked = false
/** 本地 500ms 连点 guard（不持久禁用按钮，也不改本地 state）。 */
function acquireGuard(): boolean {
  if (guardLocked) return false
  guardLocked = true
  if (guardTimer !== null) clearTimeout(guardTimer)
  guardTimer = setTimeout(() => {
    guardLocked = false
    guardTimer = null
  }, 500)
  return true
}

onBeforeUnmount(() => {
  if (guardTimer !== null) {
    clearTimeout(guardTimer)
    guardTimer = null
  }
  guardLocked = false
})

function onFeedbackInput(): void {
  if (feedback.value.length > 500) feedback.value = feedback.value.slice(0, 500)
  if (error.value) error.value = ''
}

function onRevise(): void {
  if (!isInteractive.value) return
  const text = feedback.value.trim()
  if (!text) {
    error.value = '请先写下要调整的地方'
    return
  }
  if (!acquireGuard()) return
  error.value = ''
  emit('submit', {
    actionKey: 'revise',
    values: { feedback: text },
    prompt: revisePrompt.value,
  })
}

function onConfirm(): void {
  if (!isInteractive.value) return
  if (!acquireGuard()) return
  error.value = ''
  emit('submit', {
    actionKey: 'confirm',
    values: { decision: 'confirm' },
    prompt: followUpPrompt.value,
  })
}
</script>

<template>
  <BlockShell :block="block">
    <div class="outline" data-outline-plan>
      <!-- 只读回执 / 状态提示 -->
      <div
        v-if="!isInteractive"
        class="outline-receipt"
        :class="'outline-receipt--' + receipt.tone"
        data-outline-submitted
        role="status"
        aria-live="polite"
      >
        <span class="outline-receipt__icon" aria-hidden="true">{{ receipt.icon }}</span>
        <div class="outline-receipt__body">
          <p class="outline-receipt__text">{{ receipt.text }}</p>
          <p v-if="receipt.feedback" class="outline-receipt__feedback">
            <span class="outline-receipt__feedback-label">修改意见</span>
            <span class="outline-receipt__feedback-text">{{ receipt.feedback }}</span>
          </p>
        </div>
      </div>

      <!-- 按意见调整后的淡色 banner -->
      <div v-if="revisionNote" class="outline-revision-note" data-outline-revision-note>
        <span class="outline-revision-note__label">已按你的意见调整：</span>
        <span class="outline-revision-note__text">{{ revisionNote }}</span>
      </div>

      <header v-if="showPayloadTitle || showPayloadSubtitle || templateName" class="outline__intro">
        <h3 v-if="showPayloadTitle" class="outline__title">{{ payloadTitle }}</h3>
        <p v-if="showPayloadSubtitle" class="outline__subtitle">{{ payloadSubtitle }}</p>
        <span
          v-if="templateName"
          class="outline__template"
          :title="templateId ? '模板 ID：' + templateId : undefined"
        >模板：{{ templateName }}</span>
      </header>

      <ul v-if="docChips.length" class="outline-doc" aria-label="项目概览">
        <li
          v-for="chip in docChips"
          :key="chip.key"
          class="outline-doc__chip"
          :data-outline-doc="chip.key"
        >
          <span class="outline-doc__label">{{ chip.label }}</span>
          <span class="outline-doc__value">{{ chip.value }}</span>
        </li>
      </ul>

      <template v-if="hasSections">
        <p class="outline-totals" data-outline-totals>
          <span>共 {{ sections.length }} 章</span>
          <span v-if="requiredCount">其中必备 {{ requiredCount }} 章</span>
          <span v-if="totalScore !== null">合计 {{ groupDigits(totalScore) }} 分</span>
          <span v-if="totalWords !== null">约 {{ groupDigits(totalWords) }} 字</span>
        </p>
        <ol class="outline-list" aria-label="大纲章节">
          <li
            v-for="sec in sections"
            :key="sec.key"
            class="outline-section"
            data-outline-section
            :data-section-id="sec.id"
            :class="{ 'outline-section--required': sec.required }"
          >
            <div class="outline-section__head">
              <span class="outline-section__num" aria-hidden="true">{{ sec.num }}</span>
              <h4 class="outline-section__title">{{ sec.title }}</h4>
              <span v-if="sec.required" class="outline-section__required">必备</span>
            </div>
            <p v-if="sec.summary" class="outline-section__summary">{{ sec.summary }}</p>
            <ul v-if="sec.points.length" class="outline-section__points">
              <li v-for="(point, pi) in sec.points" :key="pi">{{ point }}</li>
            </ul>
            <div v-if="sec.scoreText || sec.wordsText" class="outline-section__meta">
              <span v-if="sec.scoreText" class="outline-badge outline-badge--score" :data-outline-score="sec.scoreText">{{ sec.scoreText }}</span>
              <span v-if="sec.wordsText" class="outline-badge outline-badge--words" :data-outline-words="sec.wordsText">{{ sec.wordsText }}</span>
            </div>
          </li>
        </ol>
      </template>
      <p v-else class="outline-empty" data-outline-empty>暂无大纲内容</p>

      <!-- 交互区：仅 pending / 空 state 且无 response 时渲染 -->
      <div v-if="isInteractive" class="outline-feedback">
        <label class="outline-feedback__label" :for="feedbackId">大纲修改意见</label>
        <textarea
          :id="feedbackId"
          v-model="feedback"
          class="outline-feedback__input"
          data-outline-feedback
          rows="3"
          maxlength="500"
          :placeholder="feedbackPlaceholder"
          aria-label="大纲修改意见"
          :aria-invalid="error ? 'true' : undefined"
          :aria-describedby="error ? errorId : undefined"
          @input="onFeedbackInput"
        ></textarea>
        <div class="outline-feedback__foot">
          <p v-if="error" :id="errorId" class="outline-feedback__error" data-outline-error role="alert">{{ error }}</p>
          <span class="outline-feedback__count">{{ feedback.length }}/500</span>
        </div>
        <div class="outline-actions">
          <button type="button" class="outline-btn" data-outline-revise @click="onRevise">{{ reviseLabel }}</button>
          <button type="button" class="outline-btn outline-btn--primary" data-outline-confirm @click="onConfirm">{{ confirmLabel }}</button>
        </div>
      </div>
    </div>
  </BlockShell>
</template>

<style scoped>
.outline {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--m-text, #111827);
}
.outline__intro { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.outline__title { margin: 0; font-size: 15px; font-weight: 700; line-height: 1.5; color: var(--m-text, #111827); overflow-wrap: anywhere; }
.outline__subtitle { margin: 0; font-size: 12.5px; line-height: 1.6; color: var(--m-muted, #6b7280); overflow-wrap: anywhere; }
.outline__template {
  align-self: flex-start;
  display: inline-flex;
  align-items: center;
  max-width: 100%;
  padding: 1px 8px;
  border-radius: 999px;
  background: var(--m-primary-soft, rgba(37, 99, 235, 0.09));
  color: var(--m-primary, #2563eb);
  font-size: 11.5px;
  font-weight: 600;
  line-height: 1.6;
  overflow-wrap: anywhere;
}

/* ---------- revision banner / receipt ---------- */
.outline-revision-note {
  display: flex;
  flex-wrap: wrap;
  gap: 2px 4px;
  padding: 7px 10px;
  border-left: 3px solid var(--m-primary, #2563eb);
  border-radius: 8px;
  background: var(--m-primary-soft, rgba(37, 99, 235, 0.08));
  font-size: 12.5px;
  line-height: 1.6;
  color: var(--m-text, #111827);
}
.outline-revision-note__label { flex: none; font-weight: 600; color: var(--m-primary, #2563eb); }
.outline-revision-note__text { flex: 1 1 220px; min-width: 0; white-space: pre-wrap; overflow-wrap: anywhere; }
.outline-receipt {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 8px 10px;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 8px;
  background: var(--m-bg-soft, #f3f4f6);
  font-size: 13px;
  line-height: 1.55;
}
.outline-receipt--info { background: rgba(37, 99, 235, 0.07); border-color: rgba(37, 99, 235, 0.25); }
.outline-receipt--positive { background: rgba(21, 128, 61, 0.08); border-color: rgba(21, 128, 61, 0.25); }
.outline-receipt--warning { background: rgba(217, 119, 6, 0.09); border-color: rgba(217, 119, 6, 0.3); }
.outline-receipt--critical { background: rgba(220, 38, 38, 0.07); border-color: rgba(220, 38, 38, 0.28); }
.outline-receipt__icon { flex: none; font-size: 14px; line-height: 1.55; }
.outline-receipt__body { flex: 1 1 auto; min-width: 0; display: flex; flex-direction: column; gap: 3px; }
.outline-receipt__text { margin: 0; font-weight: 600; color: var(--m-text, #111827); overflow-wrap: anywhere; }
.outline-receipt__feedback { margin: 0; display: flex; flex-wrap: wrap; gap: 2px 6px; font-size: 12.5px; }
.outline-receipt__feedback-label { flex: none; color: var(--m-muted, #6b7280); }
.outline-receipt__feedback-text { flex: 1 1 200px; min-width: 0; white-space: pre-wrap; overflow-wrap: anywhere; color: var(--m-text, #111827); }

/* ---------- doc chips ---------- */
.outline-doc { list-style: none; margin: 0; padding: 0; display: flex; flex-wrap: wrap; gap: 6px; }
.outline-doc__chip {
  display: inline-flex;
  align-items: baseline;
  gap: 4px;
  max-width: 100%;
  padding: 3px 9px;
  border-radius: 8px;
  background: var(--m-bg-soft, #f3f4f6);
  font-size: 12px;
  line-height: 1.5;
}
.outline-doc__label { flex: none; color: var(--m-muted, #6b7280); }
.outline-doc__value { min-width: 0; font-weight: 500; color: var(--m-text, #111827); overflow-wrap: anywhere; }

/* ---------- totals + sections ---------- */
.outline-totals {
  display: flex;
  flex-wrap: wrap;
  gap: 2px 10px;
  margin: 0;
  padding-top: 10px;
  border-top: 1px solid var(--m-border, #e5e7eb);
  font-size: 12px;
  line-height: 1.6;
  color: var(--m-muted, #6b7280);
  font-variant-numeric: tabular-nums;
}
.outline-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 8px; min-width: 0; }
.outline-section {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
  padding: 10px 12px;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 10px;
  background: var(--m-bg, #fff);
}
.outline-section--required { border-left: 3px solid var(--m-primary, #2563eb); }
.outline-section__head { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 8px; min-width: 0; }
.outline-section__num {
  flex: none;
  font-size: 12px;
  font-weight: 700;
  line-height: 1.6;
  color: var(--m-primary, #2563eb);
  font-variant-numeric: tabular-nums;
  letter-spacing: 0.02em;
}
.outline-section__title { margin: 0; flex: 1 1 160px; min-width: 0; font-size: 13.5px; font-weight: 700; line-height: 1.5; color: var(--m-text, #111827); overflow-wrap: anywhere; }
.outline-section__required {
  flex: none;
  display: inline-flex;
  align-items: center;
  padding: 0 6px;
  border-radius: 4px;
  background: var(--m-primary-soft, rgba(37, 99, 235, 0.09));
  color: var(--m-primary, #2563eb);
  font-size: 11px;
  font-weight: 600;
  line-height: 1.65;
}
.outline-section__summary { margin: 0; font-size: 12.5px; line-height: 1.6; color: var(--m-muted, #6b7280); overflow-wrap: anywhere; }
.outline-section__points { margin: 0; padding-left: 18px; display: flex; flex-direction: column; gap: 2px; font-size: 12.5px; line-height: 1.6; color: var(--m-text, #111827); }
.outline-section__points li { overflow-wrap: anywhere; }
.outline-section__meta { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 6px; }
.outline-badge {
  display: inline-flex;
  align-items: center;
  padding: 1px 8px;
  border-radius: 999px;
  font-size: 11.5px;
  font-weight: 600;
  line-height: 1.65;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.outline-badge--score { background: rgba(201, 162, 39, 0.14); color: #7a5c0a; }
.outline-badge--words { background: var(--m-bg-soft, #f3f4f6); color: var(--m-muted, #6b7280); }
.outline-empty {
  margin: 0;
  padding: 12px;
  border: 1px dashed var(--m-border, #e5e7eb);
  border-radius: 8px;
  text-align: center;
  font-size: 12.5px;
  color: var(--m-muted, #6b7280);
}

/* ---------- feedback / actions ---------- */
.outline-feedback { display: flex; flex-direction: column; gap: 6px; padding-top: 10px; border-top: 1px solid var(--m-border, #e5e7eb); }
.outline-feedback__label { font-size: 12.5px; font-weight: 600; line-height: 1.5; color: var(--m-text, #111827); }
.outline-feedback__input {
  box-sizing: border-box;
  width: 100%;
  min-height: 68px;
  padding: 8px 10px;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 8px;
  background: var(--m-bg, #fff);
  color: var(--m-text, #111827);
  font-family: inherit;
  font-size: 13px;
  line-height: 1.55;
  resize: vertical;
  outline: none;
  transition: border-color 0.15s ease, box-shadow 0.15s ease;
}
.outline-feedback__input::placeholder { color: var(--m-muted, #9ca3af); }
.outline-feedback__input:focus { border-color: var(--m-primary, #2563eb); box-shadow: 0 0 0 2px var(--m-primary-soft, rgba(37, 99, 235, 0.15)); }
.outline-feedback__input[aria-invalid='true'] { border-color: var(--m-danger, #dc2626); }
.outline-feedback__foot { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; min-height: 18px; }
.outline-feedback__error { margin: 0; font-size: 12px; font-weight: 500; line-height: 1.5; color: var(--m-danger, #dc2626); }
.outline-feedback__count { flex: none; margin-left: auto; font-size: 11px; line-height: 1.6; color: var(--m-muted, #6b7280); font-variant-numeric: tabular-nums; }
.outline-actions { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 8px; margin-top: 2px; }
.outline-btn {
  appearance: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  max-width: 100%;
  padding: 7px 14px;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 8px;
  background: var(--m-bg, #fff);
  color: var(--m-text, #111827);
  font-family: inherit;
  font-size: 13px;
  font-weight: 600;
  line-height: 1.4;
  text-align: center;
  overflow-wrap: anywhere;
  cursor: pointer;
  transition: background-color 0.15s ease, border-color 0.15s ease, color 0.15s ease;
}
.outline-btn:hover { border-color: var(--m-primary, #2563eb); color: var(--m-primary, #2563eb); }
.outline-btn:focus-visible { outline: 2px solid var(--m-primary, #2563eb); outline-offset: 2px; }
.outline-btn--primary { border-color: var(--m-primary, #2563eb); background: var(--m-primary, #2563eb); color: #fff; }
.outline-btn--primary:hover { border-color: #1d4ed8; background: #1d4ed8; color: #fff; }

@media (max-width: 420px) {
  .outline-section { padding: 9px 10px; }
  .outline-actions { justify-content: stretch; }
  .outline-btn { flex: 1 1 140px; }
}
</style>
