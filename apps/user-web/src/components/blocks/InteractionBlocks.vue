<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import type { BlockAction, BlockEnvelope, BlockSubmit } from '../../blocks/types'
import BlockShell from './BlockShell.vue'
import BlockStateBadge from './BlockStateBadge.vue'
import {
  actionLabelFor,
  asArray,
  asRecord,
  asString,
  fieldIsMissing,
  finalizeFieldValue,
  formatDisplayValue,
  initialFieldValue,
  interactionNotice,
  isBlank,
  isHttpUrl,
  isInteractionReadonly,
  isRecord,
  makeUid,
  normalizeFields,
  normalizeOptions,
  responseRows,
  statusKind,
} from './blockForm'
import type { NormalizedField, OptionItem } from './blockForm'

const props = defineProps<{ block: BlockEnvelope }>()

const emit = defineEmits<{
  (e: 'action', action: BlockAction): void
  (e: 'submit', payload: BlockSubmit): void
}>()

const payload = computed<Record<string, any>>(() => asRecord(props.block.payload))
const blockType = computed(() => asString(props.block.type))
const readonly = computed(() => isInteractionReadonly(props.block))
const notice = computed(() => interactionNotice(props.block))
const locked = computed(() => readonly.value || notice.value !== '')
const rows = computed(() => responseRows(props.block.response?.values))
const stateKind = computed(() => statusKind(props.block.state))
const uid = makeUid('ib', props.block.id)

const INTERACTION_TYPES = ['confirm', 'choice', 'clarify', 'form', 'slots', 'auth', 'feedback']
const showFooter = computed(() => !locked.value && INTERACTION_TYPES.includes(blockType.value))

/* ---------------------------------------------------------------- confirm */
const confirmReason = ref('')
const confirmReasonId = uid + '-confirm-reason'
const confirmMessage = computed(() => asString(payload.value.message) || '请确认是否继续此操作')
const risk = computed(() => {
  const r = asString(payload.value.risk).toLowerCase()
  return r === 'low' || r === 'medium' || r === 'high' ? r : ''
})
const riskLabel = computed(() => (risk.value === 'low' ? '低风险' : risk.value === 'medium' ? '中风险' : risk.value === 'high' ? '高风险' : ''))
const confirmDetails = computed(() =>
  asArray(payload.value.details)
    .filter(isRecord)
    .map((d) => ({ label: asString(d.label, '—'), value: formatDisplayValue(d.value) })),
)
const allowReason = computed(() => payload.value.allowReason === true)
const confirmOkLabel = computed(() => asString(payload.value.confirmLabel).trim() || actionLabelFor(props.block, 'confirm', '确认'))
const confirmCancelLabel = computed(() => asString(payload.value.cancelLabel).trim() || actionLabelFor(props.block, 'cancel', '取消'))

function submitConfirm(decision: 'confirm' | 'cancel') {
  if (locked.value) return
  if (decision === 'cancel') {
    emit('submit', { actionKey: 'cancel', values: { decision: 'cancel' } })
    return
  }
  const values: Record<string, any> = { decision: 'confirm' }
  const reason = confirmReason.value.trim()
  if (allowReason.value && reason) values.reason = reason
  emit('submit', { actionKey: 'confirm', values })
}

/* ----------------------------------------------------------------- choice */
interface ChoiceItem {
  value: any
  label: string
  description: string
}

const choiceItems = computed<ChoiceItem[]>(() =>
  asArray(payload.value.options).map((opt, i) => {
    if (isRecord(opt)) {
      const value = opt.value !== undefined && opt.value !== null ? opt.value : opt.label !== undefined ? opt.label : String(i)
      return {
        value,
        label: asString(opt.label, asString(opt.value, '选项 ' + (i + 1))),
        description: asString(opt.description),
      }
    }
    return { value: opt, label: asString(opt, '选项 ' + (i + 1)), description: '' }
  }),
)
const choiceQuestion = computed(() => asString(payload.value.question))
const choiceMultiple = computed(() => payload.value.multiple === true)
const singleIndex = ref<number | null>(null)
const multiIndices = ref<number[]>([])
const choiceSelectedCount = computed(() => (choiceMultiple.value ? multiIndices.value.length : singleIndex.value === null ? 0 : 1))
const choiceName = uid + '-choice'
const choiceSubmitLabel = computed(() => asString(payload.value.submitLabel).trim() || actionLabelFor(props.block, 'submit', '提交选择'))

function isChoiceSelected(i: number): boolean {
  return choiceMultiple.value ? multiIndices.value.includes(i) : singleIndex.value === i
}

function onChoiceChange(i: number, e: Event) {
  if (locked.value) return
  const target = e.target as HTMLInputElement | null
  const checked = !!(target && target.checked)
  if (choiceMultiple.value) {
    if (checked) {
      if (!multiIndices.value.includes(i)) multiIndices.value = [...multiIndices.value, i]
    } else {
      multiIndices.value = multiIndices.value.filter((x) => x !== i)
    }
  } else {
    singleIndex.value = checked ? i : null
  }
}

function submitChoice() {
  if (locked.value) return
  if (choiceMultiple.value) {
    if (!multiIndices.value.length) return
    const selected = [...multiIndices.value].sort((a, b) => a - b).map((i) => choiceItems.value[i]?.value)
    emit('submit', { actionKey: 'submit', values: { selected } })
    return
  }
  if (singleIndex.value === null) return
  emit('submit', { actionKey: 'submit', values: { selected: choiceItems.value[singleIndex.value]?.value } })
}

/* ---------------------------------------------------------------- clarify */
interface ClarifyQuestion {
  id: string
  question: string
  options: OptionItem[]
  multiple: boolean
}

const clarifyQuestions = computed<ClarifyQuestion[]>(() =>
  asArray(payload.value.questions)
    .filter(isRecord)
    .map((q, i) => ({
      id: asString(q.id) || 'q_' + (i + 1),
      question: asString(q.question) || '问题 ' + (i + 1),
      options: normalizeOptions(q.options),
      multiple: q.multiple === true,
    })),
)
const clarifyAnswers = reactive<Record<string, any>>({})
for (const q of clarifyQuestions.value) {
  clarifyAnswers[q.id] = q.options.length ? (q.multiple ? [] : '') : ''
}
const clarifySubmitLabel = computed(() => asString(payload.value.submitLabel).trim() || actionLabelFor(props.block, 'submit', '提交回答'))

function isClarifyAnswered(q: ClarifyQuestion): boolean {
  const a = clarifyAnswers[q.id]
  if (q.options.length) return q.multiple ? Array.isArray(a) && a.length > 0 : !isBlank(a)
  return !isBlank(a)
}
const clarifyMissingCount = computed(() => clarifyQuestions.value.filter((q) => !isClarifyAnswered(q)).length)
const clarifyComplete = computed(() => clarifyMissingCount.value === 0)

function clarifyName(qi: number): string {
  return uid + '-clarify-' + qi
}

function isClarifyOptionActive(q: ClarifyQuestion, opt: OptionItem): boolean {
  const a = clarifyAnswers[q.id]
  return q.multiple ? Array.isArray(a) && a.includes(opt.value) : a === opt.value
}

function submitClarify() {
  if (locked.value || !clarifyComplete.value) return
  const answers: Record<string, any> = {}
  for (const q of clarifyQuestions.value) {
    const a = clarifyAnswers[q.id]
    answers[q.id] = Array.isArray(a) ? [...a] : a
  }
  emit('submit', { actionKey: 'submit', values: { answers } })
}

/* ------------------------------------------------------------------- form */
const formFields = computed<NormalizedField[]>(() => normalizeFields(payload.value.fields))
const formValues = reactive<Record<string, any>>({})
for (const f of formFields.value) formValues[f.name] = initialFieldValue(f)
const formShowErrors = ref(false)
const formNote = computed(() => asString(payload.value.note))
const formSubmitLabel = computed(() => asString(payload.value.submitLabel).trim() || actionLabelFor(props.block, 'submit', '提交'))
const formMissingCount = computed(() => formFields.value.filter((f) => fieldIsMissing(f, formValues[f.name])).length)

function fieldId(i: number): string {
  return uid + '-f' + i
}

function inputType(f: NormalizedField): string {
  if (f.type === 'number') return 'number'
  if (f.type === 'date') return 'date'
  return 'text'
}

function isFieldMissing(f: NormalizedField): boolean {
  return fieldIsMissing(f, formValues[f.name])
}

function onFileChange(f: NormalizedField, e: Event) {
  const target = e.target as HTMLInputElement | null
  const file = target && target.files && target.files[0]
  formValues[f.name] = file ? file.name : ''
}

function submitForm() {
  if (locked.value) return
  formShowErrors.value = true
  if (formMissingCount.value > 0) return
  const values: Record<string, any> = {}
  for (const f of formFields.value) values[f.name] = finalizeFieldValue(f, formValues[f.name])
  emit('submit', { actionKey: 'submit', values: { values } })
}

/* ------------------------------------------------------------------ slots */
interface SlotEntry {
  key: string
  label: string
  required: boolean
  placeholder: string
  options: OptionItem[]
  initial: any
}

const slotItems = computed<SlotEntry[]>(() =>
  asArray(payload.value.items)
    .filter(isRecord)
    .map((it, i) => ({
      key: asString(it.key) || 'slot_' + (i + 1),
      label: asString(it.label) || asString(it.key) || '字段 ' + (i + 1),
      required: it.required === true,
      placeholder: asString(it.placeholder),
      options: normalizeOptions(it.options),
      initial: it.value,
    })),
)
const slotValues = reactive<Record<string, any>>({})
for (const it of slotItems.value) slotValues[it.key] = it.initial !== undefined && it.initial !== null ? it.initial : ''
const slotsShowErrors = ref(false)
const slotsSubmitLabel = computed(() => asString(payload.value.submitLabel).trim() || actionLabelFor(props.block, 'submit', '提交'))

function slotMissing(it: SlotEntry): boolean {
  return it.required && isBlank(slotValues[it.key])
}

function slotFieldId(i: number): string {
  return uid + '-s' + i
}

function submitSlots() {
  if (locked.value) return
  slotsShowErrors.value = true
  if (slotItems.value.some((it) => slotMissing(it))) return
  const values: Record<string, any> = {}
  for (const it of slotItems.value) values[it.key] = slotValues[it.key]
  emit('submit', { actionKey: 'submit', values: { values } })
}

/* ------------------------------------------------------------------- auth */
const authProvider = computed(() => asString(payload.value.provider) || '第三方服务')
const authScopes = computed(() =>
  asArray(payload.value.scopes)
    .map((s) => (isRecord(s) ? asString(s.label, asString(s.scope, asString(s.name))) : asString(s)))
    .filter((s) => s.trim() !== ''),
)
const authWhy = computed(() => asString(payload.value.why))
const authPolicyNote = computed(() => asString(payload.value.policyNote))
const authUrl = computed(() => {
  const u = asString(payload.value.authorizeUrl).trim()
  return isHttpUrl(u) ? u : ''
})
const authOkLabel = computed(() => actionLabelFor(props.block, 'authorize', '授权'))
const authDenyLabel = computed(() => actionLabelFor(props.block, 'deny', '拒绝'))

function submitAuth(decision: 'authorize' | 'deny') {
  if (locked.value) return
  if (decision === 'authorize' && authUrl.value && typeof window !== 'undefined') {
    try {
      window.open(authUrl.value, '_blank', 'noopener')
    } catch {
      /* popup blocked — still record the decision */
    }
  }
  emit('submit', {
    actionKey: decision === 'authorize' ? 'authorize' : 'deny',
    values: { decision },
  })
}

/* --------------------------------------------------------------- feedback */
const feedbackQuestion = computed(() => asString(payload.value.question))
const feedbackReasons = computed(() => asArray(payload.value.reasons).map((r) => asString(r)).filter((r) => r.trim() !== ''))
const feedbackRating = ref<'' | 'up' | 'down'>('')
const feedbackReasonChoice = ref('')
const feedbackReasonText = ref('')
const feedbackReasonId = uid + '-feedback-reason'
const feedbackHasSelect = computed(() => feedbackReasons.value.length > 0)
const feedbackReason = computed(() => {
  if (feedbackHasSelect.value) {
    return feedbackReasonChoice.value === '__other__' ? feedbackReasonText.value.trim() : feedbackReasonChoice.value.trim()
  }
  return feedbackReasonText.value.trim()
})

function setRating(rating: 'up' | 'down') {
  if (locked.value) return
  feedbackRating.value = rating
  if (rating === 'up') {
    feedbackReasonChoice.value = ''
    feedbackReasonText.value = ''
  }
}

function submitFeedback() {
  if (locked.value || !feedbackRating.value) return
  const values: Record<string, any> = { rating: feedbackRating.value }
  const reason = feedbackReason.value
  if (feedbackRating.value === 'down' && reason) values.reason = reason
  emit('submit', { actionKey: 'feedback', values })
}
</script>

<template>
  <BlockShell :block="block">
    <div class="ib">
      <div v-if="readonly" class="ib-result" role="status">
        <div class="ib-result__head">
          <span class="ib-result__check" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.5l4.2 4.2L19 7" /></svg>
          </span>
          <span class="ib-result__title">已提交</span>
        </div>
        <dl v-if="rows.length" class="ib-kv">
          <template v-for="row in rows" :key="row.key">
            <dt>{{ row.label }}</dt>
            <dd>{{ row.text }}</dd>
          </template>
        </dl>
        <p v-else class="ib-muted">已记录你的提交。</p>
      </div>
      <div v-else-if="notice" class="ib-notice" :class="'is-' + stateKind" role="status">
        <BlockStateBadge :state="block.state" />
        <span class="ib-notice__text">{{ notice }}</span>
      </div>

      <!-- confirm -->
      <div v-if="blockType === 'confirm'" class="ib-body">
        <div class="ib-confirm__head">
          <p class="ib-message">{{ confirmMessage }}</p>
          <span v-if="risk" class="ib-risk" :class="'is-' + risk">{{ riskLabel }}</span>
        </div>
        <dl v-if="confirmDetails.length" class="ib-kv">
          <template v-for="(d, i) in confirmDetails" :key="i">
            <dt>{{ d.label }}</dt>
            <dd>{{ d.value }}</dd>
          </template>
        </dl>
        <div v-if="allowReason" class="ib-field">
          <label class="ib-label" :for="confirmReasonId">原因<span class="ib-optional">（选填）</span></label>
          <textarea :id="confirmReasonId" v-model="confirmReason" class="ib-textarea" rows="2" placeholder="补充说明（选填）" :disabled="locked"></textarea>
        </div>
      </div>

      <!-- choice -->
      <div v-else-if="blockType === 'choice'" class="ib-body">
        <p v-if="choiceQuestion" class="ib-message">{{ choiceQuestion }}</p>
        <div v-if="choiceItems.length" class="ib-options" role="group" :aria-label="choiceQuestion || '请选择'">
          <label v-for="(opt, i) in choiceItems" :key="i" class="ib-option" :class="{ 'is-active': isChoiceSelected(i), 'is-disabled': locked }">
            <input :type="choiceMultiple ? 'checkbox' : 'radio'" :name="choiceName" :checked="isChoiceSelected(i)" :disabled="locked" @change="onChoiceChange(i, $event)" />
            <span class="ib-option__body">
              <span class="ib-option__label">{{ opt.label }}</span>
              <span v-if="opt.description" class="ib-option__desc">{{ opt.description }}</span>
            </span>
          </label>
        </div>
        <p v-else class="ib-muted">暂无可选项。</p>
        <p v-if="choiceMultiple && choiceItems.length && choiceSelectedCount === 0 && !locked" class="ib-hint">可多选，至少选择一项后提交。</p>
      </div>

      <!-- clarify -->
      <div v-else-if="blockType === 'clarify'" class="ib-body">
        <p v-if="!clarifyQuestions.length" class="ib-muted">暂无需澄清的问题。</p>
        <div v-for="(q, qi) in clarifyQuestions" :key="q.id" class="ib-question" :class="{ 'is-missing': !isClarifyAnswered(q) && !locked }">
          <p class="ib-question__text">{{ q.question }}<span class="ib-req">*</span></p>
          <div v-if="q.options.length" class="ib-chips" :role="q.multiple ? 'group' : 'radiogroup'" :aria-label="q.question">
            <label v-for="(opt, oi) in q.options" :key="oi" class="ib-chip" :class="{ 'is-active': isClarifyOptionActive(q, opt) }">
              <input :type="q.multiple ? 'checkbox' : 'radio'" :name="clarifyName(qi)" :value="opt.value" v-model="clarifyAnswers[q.id]" :disabled="locked" />
              <span>{{ opt.label }}</span>
            </label>
          </div>
          <input v-else v-model="clarifyAnswers[q.id]" type="text" class="ib-input" placeholder="请输入回答" :disabled="locked" />
        </div>
        <p v-if="clarifyQuestions.length && !clarifyComplete && !locked" class="ib-hint">还有 {{ clarifyMissingCount }} 题未回答，请完成所有问题后提交。</p>
      </div>

      <!-- form -->
      <div v-else-if="blockType === 'form'" class="ib-body">
        <p v-if="!formFields.length" class="ib-muted">暂无可填写的字段。</p>
        <div v-for="(f, i) in formFields" :key="f.name + '-' + i" class="ib-field" :class="{ 'is-missing': formShowErrors && isFieldMissing(f) }">
          <template v-if="f.type === 'checkbox'">
            <label class="ib-check" :for="fieldId(i)">
              <input :id="fieldId(i)" :name="f.name" type="checkbox" v-model="formValues[f.name]" :disabled="locked" />
              <span>{{ f.label }}<span v-if="f.required" class="ib-req">*</span></span>
            </label>
          </template>
          <template v-else>
            <label class="ib-label" :for="fieldId(i)">{{ f.label }}<span v-if="f.required" class="ib-req">*</span></label>
            <textarea v-if="f.type === 'textarea'" :id="fieldId(i)" :name="f.name" v-model="formValues[f.name]" class="ib-textarea" rows="3" :placeholder="f.placeholder" :disabled="locked"></textarea>
            <select v-else-if="f.type === 'select'" :id="fieldId(i)" :name="f.name" v-model="formValues[f.name]" class="ib-select" :disabled="locked">
              <option value="">请选择</option>
              <option v-for="(opt, oi) in f.options" :key="oi" :value="opt.value">{{ opt.label }}</option>
            </select>
            <template v-else-if="f.type === 'file'">
              <input :id="fieldId(i)" :name="f.name" type="file" class="ib-file" :disabled="locked" @change="onFileChange(f, $event)" />
              <p class="ib-hint">文件字段请在对话中上传附件</p>
              <p v-if="formValues[f.name]" class="ib-file-name">已选择：{{ formValues[f.name] }}</p>
            </template>
            <input v-else :id="fieldId(i)" :name="f.name" :type="inputType(f)" v-model="formValues[f.name]" class="ib-input" :placeholder="f.placeholder" :disabled="locked" />
          </template>
          <p v-if="formShowErrors && isFieldMissing(f)" class="ib-error-text">{{ f.type === 'checkbox' ? '请勾选此项' : '请填写此项' }}</p>
        </div>
        <p v-if="formNote" class="ib-note">{{ formNote }}</p>
      </div>

      <!-- slots -->
      <div v-else-if="blockType === 'slots'" class="ib-body">
        <p v-if="!slotItems.length" class="ib-muted">暂无需要补齐的信息。</p>
        <div v-for="(it, i) in slotItems" :key="it.key + '-' + i" class="ib-field" :class="{ 'is-missing': slotMissing(it) && !locked }">
          <label class="ib-label" :for="slotFieldId(i)">
            {{ it.label }}<span v-if="it.required" class="ib-req">*</span>
            <span v-if="slotMissing(it) && !locked" class="ib-optional">待补齐</span>
          </label>
          <select v-if="it.options.length" :id="slotFieldId(i)" v-model="slotValues[it.key]" class="ib-select" :disabled="locked">
            <option value="">请选择</option>
            <option v-for="(opt, oi) in it.options" :key="oi" :value="opt.value">{{ opt.label }}</option>
          </select>
          <input v-else :id="slotFieldId(i)" v-model="slotValues[it.key]" type="text" class="ib-input" :placeholder="it.placeholder" :disabled="locked" />
          <p v-if="slotMissing(it) && slotsShowErrors" class="ib-error-text">请填写此项</p>
        </div>
      </div>

      <!-- auth -->
      <div v-else-if="blockType === 'auth'" class="ib-body">
        <div class="ib-auth">
          <div class="ib-auth__provider">
            <span class="ib-auth__icon" aria-hidden="true">
              <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3l7 3v5c0 4.5-3 8.2-7 10-4-1.8-7-5.5-7-10V6l7-3Z" /><path d="M9 12l2 2 4-4" /></svg>
            </span>
            <div>
              <p class="ib-auth__name">连接 {{ authProvider }}</p>
              <p v-if="authWhy" class="ib-auth__why">{{ authWhy }}</p>
            </div>
          </div>
          <div v-if="authScopes.length" class="ib-auth__scopes">
            <p class="ib-label">申请权限</p>
            <ul class="ib-scope-list">
              <li v-for="(s, i) in authScopes" :key="i"><span class="ib-scope-dot" aria-hidden="true"></span><span>{{ s }}</span></li>
            </ul>
          </div>
          <p v-if="authPolicyNote" class="ib-note">{{ authPolicyNote }}</p>
        </div>
      </div>

      <!-- feedback -->
      <div v-else-if="blockType === 'feedback'" class="ib-body">
        <p v-if="feedbackQuestion" class="ib-message">{{ feedbackQuestion }}</p>
        <div class="ib-feedback__buttons" role="group" aria-label="反馈评价">
          <button type="button" class="ib-feedback-btn" :class="{ 'is-active': feedbackRating === 'up' }" :aria-pressed="feedbackRating === 'up'" :disabled="locked" @click="setRating('up')">
            <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 10v11H4a1 1 0 0 1-1-1v-9a1 1 0 0 1 1-1h3Z" /><path d="M7 10l4-7c1.5 0 2.6 1.2 2.6 2.7 0 .7-.2 1.4-.5 2L12 10h5.6a2 2 0 0 1 2 2.4l-1.3 6.4a2 2 0 0 1-2 1.6H7" /></svg>
            <span>有帮助</span>
          </button>
          <button type="button" class="ib-feedback-btn" :class="{ 'is-active': feedbackRating === 'down' }" :aria-pressed="feedbackRating === 'down'" :disabled="locked" @click="setRating('down')">
            <svg class="ib-thumb-down" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 10v11H4a1 1 0 0 1-1-1v-9a1 1 0 0 1 1-1h3Z" /><path d="M7 10l4-7c1.5 0 2.6 1.2 2.6 2.7 0 .7-.2 1.4-.5 2L12 10h5.6a2 2 0 0 1 2 2.4l-1.3 6.4a2 2 0 0 1-2 1.6H7" /></svg>
            <span>没帮助</span>
          </button>
        </div>
        <div v-if="feedbackRating === 'down'" class="ib-field">
          <label class="ib-label" :for="feedbackReasonId">原因<span class="ib-optional">（选填）</span></label>
          <template v-if="feedbackHasSelect">
            <select :id="feedbackReasonId" v-model="feedbackReasonChoice" class="ib-select" :disabled="locked">
              <option value="">请选择原因（选填）</option>
              <option v-for="(r, i) in feedbackReasons" :key="i" :value="r">{{ r }}</option>
              <option value="__other__">其他原因</option>
            </select>
            <input v-if="feedbackReasonChoice === '__other__'" v-model="feedbackReasonText" type="text" class="ib-input" placeholder="请补充原因（选填）" :disabled="locked" />
          </template>
          <input v-else :id="feedbackReasonId" v-model="feedbackReasonText" type="text" class="ib-input" placeholder="请补充原因（选填）" :disabled="locked" />
        </div>
      </div>

      <div v-else class="ib-body">
        <p class="ib-muted">暂不支持的交互类型：{{ block.type }}</p>
      </div>
    </div>

    <template v-if="showFooter" #footer>
      <div class="ib-actions">
        <template v-if="blockType === 'confirm'">
          <button type="button" class="ib-btn" :disabled="locked" @click="submitConfirm('cancel')">{{ confirmCancelLabel }}</button>
          <button type="button" class="ib-btn" :class="risk === 'high' ? 'is-danger' : 'is-primary'" :disabled="locked" @click="submitConfirm('confirm')">{{ confirmOkLabel }}</button>
        </template>
        <template v-else-if="blockType === 'choice'">
          <button type="button" class="ib-btn is-primary" :disabled="locked || choiceSelectedCount === 0" @click="submitChoice">{{ choiceSubmitLabel }}</button>
        </template>
        <template v-else-if="blockType === 'clarify'">
          <button type="button" class="ib-btn is-primary" :disabled="locked || !clarifyComplete" @click="submitClarify">{{ clarifySubmitLabel }}</button>
        </template>
        <template v-else-if="blockType === 'form'">
          <button type="button" class="ib-btn is-primary" :disabled="locked" @click="submitForm">{{ formSubmitLabel }}</button>
        </template>
        <template v-else-if="blockType === 'slots'">
          <button type="button" class="ib-btn is-primary" :disabled="locked" @click="submitSlots">{{ slotsSubmitLabel }}</button>
        </template>
        <template v-else-if="blockType === 'auth'">
          <button type="button" class="ib-btn" :disabled="locked" @click="submitAuth('deny')">{{ authDenyLabel }}</button>
          <button type="button" class="ib-btn is-primary" :disabled="locked" @click="submitAuth('authorize')">{{ authOkLabel }}</button>
        </template>
        <template v-else-if="blockType === 'feedback'">
          <button type="button" class="ib-btn is-primary" :disabled="locked || !feedbackRating" @click="submitFeedback">提交反馈</button>
        </template>
      </div>
    </template>
  </BlockShell>
</template>

<style scoped>
.ib {
  display: flex;
  flex-direction: column;
  gap: 12px;
  font-size: 14px;
  line-height: 1.55;
  color: var(--m-text, #111827);
}
.ib-body {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.ib-message {
  margin: 0;
  font-size: 14px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
}
.ib-muted {
  margin: 0;
  font-size: 13px;
  color: var(--m-muted, #6b7280);
}
.ib-hint {
  margin: 0;
  font-size: 12px;
  color: var(--m-muted, #6b7280);
}
.ib-note {
  margin: 0;
  font-size: 12px;
  color: var(--m-muted, #6b7280);
  white-space: pre-wrap;
}
.ib-error-text {
  margin: 2px 0 0;
  font-size: 12px;
  color: var(--m-danger, #dc2626);
}
.ib-req {
  margin-left: 2px;
  color: var(--m-danger, #dc2626);
}
.ib-optional {
  margin-left: 4px;
  font-size: 12px;
  font-weight: 400;
  color: var(--m-muted, #6b7280);
}
.ib-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  width: 100%;
}
.ib-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-height: 34px;
  padding: 6px 16px;
  font-size: 13px;
  font-weight: 500;
  font-family: inherit;
  line-height: 1.4;
  border-radius: 9px;
  border: 1px solid var(--m-border, #d1d5db);
  background: var(--m-bg, #fff);
  color: var(--m-text, #111827);
  cursor: pointer;
  transition: background 0.15s, border-color 0.15s, opacity 0.15s;
}
.ib-btn:hover:not(:disabled) {
  background: var(--m-bg-subtle, #f9fafb);
}
.ib-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.ib-btn.is-primary {
  background: var(--m-primary, #2563eb);
  border-color: var(--m-primary, #2563eb);
  color: #fff;
}
.ib-btn.is-primary:hover:not(:disabled) {
  background: var(--m-primary-hover, #1d4ed8);
  border-color: var(--m-primary-hover, #1d4ed8);
}
.ib-btn.is-danger {
  background: var(--m-danger, #dc2626);
  border-color: var(--m-danger, #dc2626);
  color: #fff;
}
.ib-btn.is-danger:hover:not(:disabled) {
  background: #b91c1c;
  border-color: #b91c1c;
}
.ib-btn:focus-visible,
.ib-feedback-btn:focus-visible {
  outline: 2px solid var(--m-primary, #2563eb);
  outline-offset: 2px;
}
.ib-result {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px 12px;
  border: 1px solid var(--m-success-border, #bbf7d0);
  border-radius: var(--m-radius-sm, 8px);
  background: var(--m-success-soft, #f0fdf4);
}
.ib-result__head {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  font-weight: 600;
  color: var(--m-success, #15803d);
}
.ib-result__check {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  flex: none;
  border-radius: 50%;
  background: var(--m-success, #16a34a);
  color: #fff;
}
.ib-result__title {
  line-height: 1.4;
}
.ib-notice {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 10px;
  border-radius: var(--m-radius-sm, 8px);
  border: 1px solid var(--m-border, #e5e7eb);
  background: var(--m-bg-subtle, #f9fafb);
  font-size: 13px;
  color: var(--m-muted, #6b7280);
}
.ib-notice.is-failed,
.ib-notice.is-cancelled {
  border-color: var(--m-danger-border, #fecaca);
  background: var(--m-danger-soft, #fef2f2);
  color: var(--m-danger, #b91c1c);
}
.ib-notice__text {
  min-width: 0;
  word-break: break-word;
}
.ib-kv {
  display: grid;
  grid-template-columns: minmax(64px, max-content) 1fr;
  gap: 4px 12px;
  margin: 0;
  font-size: 13px;
}
.ib-kv dt {
  color: var(--m-muted, #6b7280);
}
.ib-kv dd {
  margin: 0;
  color: var(--m-text, #111827);
  white-space: pre-wrap;
  word-break: break-word;
}
.ib-confirm__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
}
.ib-risk {
  flex: none;
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
  line-height: 1.5;
  white-space: nowrap;
}
.ib-risk.is-low {
  color: var(--m-success, #15803d);
  background: var(--m-success-soft, #dcfce7);
}
.ib-risk.is-medium {
  color: var(--m-warning, #b45309);
  background: var(--m-warning-soft, #fef3c7);
}
.ib-risk.is-high {
  color: var(--m-danger, #b91c1c);
  background: var(--m-danger-soft, #fee2e2);
}
.ib-field {
  display: flex;
  flex-direction: column;
  gap: 5px;
  padding: 6px 8px;
  margin: -6px -8px;
  border: 1px solid transparent;
  border-radius: var(--m-radius-sm, 8px);
  transition: background 0.15s, border-color 0.15s;
}
.ib-field.is-missing {
  border-color: var(--m-warning-border, #fde68a);
  background: var(--m-warning-soft, #fffbeb);
}
.ib-label {
  font-size: 13px;
  font-weight: 500;
  color: var(--m-text, #111827);
}
.ib-input,
.ib-textarea,
.ib-select {
  width: 100%;
  box-sizing: border-box;
  padding: 8px 10px;
  font-size: 14px;
  font-family: inherit;
  color: var(--m-text, #111827);
  background: var(--m-bg, #fff);
  border: 1px solid var(--m-border-strong, #d1d5db);
  border-radius: var(--m-radius-sm, 8px);
  outline: none;
  transition: border-color 0.15s, box-shadow 0.15s;
}
.ib-input:focus,
.ib-textarea:focus,
.ib-select:focus {
  border-color: var(--m-primary, #2563eb);
  box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.12);
}
.ib-input:disabled,
.ib-textarea:disabled,
.ib-select:disabled {
  background: var(--m-bg-subtle, #f9fafb);
  color: var(--m-muted, #6b7280);
  cursor: not-allowed;
}
.ib-textarea {
  resize: vertical;
  min-height: 64px;
  line-height: 1.5;
}
.ib-file {
  max-width: 100%;
  font-size: 13px;
  color: var(--m-text, #111827);
}
.ib-file-name {
  margin: 0;
  font-size: 12px;
  color: var(--m-muted, #6b7280);
}
.ib-check {
  display: inline-flex;
  align-items: flex-start;
  gap: 8px;
  font-size: 14px;
  cursor: pointer;
}
.ib-check input {
  width: 16px;
  height: 16px;
  margin: 3px 0 0;
  flex: none;
  accent-color: var(--m-primary, #2563eb);
}
.ib-options {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.ib-option {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 10px 12px;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: var(--m-radius-sm, 10px);
  background: var(--m-bg, #fff);
  cursor: pointer;
  transition: border-color 0.15s, background 0.15s;
}
.ib-option:hover {
  border-color: var(--m-primary, #2563eb);
}
.ib-option.is-active {
  border-color: var(--m-primary, #2563eb);
  background: var(--m-primary-soft, #eff6ff);
}
.ib-option.is-disabled {
  cursor: not-allowed;
  opacity: 0.72;
}
.ib-option input {
  width: 16px;
  height: 16px;
  margin: 3px 0 0;
  flex: none;
  accent-color: var(--m-primary, #2563eb);
}
.ib-option__body {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.ib-option__label {
  font-size: 14px;
  color: var(--m-text, #111827);
}
.ib-option__desc {
  font-size: 12px;
  line-height: 1.5;
  color: var(--m-muted, #6b7280);
}
.ib-question {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px 12px;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 10px;
  background: var(--m-bg-subtle, #f9fafb);
}
.ib-question.is-missing {
  border-color: var(--m-warning-border, #fde68a);
}
.ib-question__text {
  margin: 0;
  font-size: 14px;
  font-weight: 500;
  word-break: break-word;
}
.ib-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.ib-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  border: 1px solid var(--m-border-strong, #d1d5db);
  border-radius: 999px;
  background: var(--m-bg, #fff);
  font-size: 13px;
  cursor: pointer;
  transition: border-color 0.15s, background 0.15s;
}
.ib-chip input {
  width: 14px;
  height: 14px;
  margin: 0;
  accent-color: var(--m-primary, #2563eb);
}
.ib-chip.is-active {
  border-color: var(--m-primary, #2563eb);
  background: var(--m-primary-soft, #eff6ff);
  color: var(--m-primary, #1d4ed8);
}
.ib-auth {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.ib-auth__provider {
  display: flex;
  align-items: flex-start;
  gap: 10px;
}
.ib-auth__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  flex: none;
  border-radius: 10px;
  background: var(--m-primary-soft, #eff6ff);
  color: var(--m-primary, #2563eb);
}
.ib-auth__name {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
}
.ib-auth__why {
  margin: 4px 0 0;
  font-size: 13px;
  line-height: 1.55;
  color: var(--m-muted, #6b7280);
  white-space: pre-wrap;
  word-break: break-word;
}
.ib-auth__scopes {
  padding: 10px 12px;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 10px;
  background: var(--m-bg-subtle, #f9fafb);
}
.ib-scope-list {
  list-style: none;
  margin: 6px 0 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 13px;
}
.ib-scope-list li {
  display: flex;
  align-items: flex-start;
  gap: 6px;
}
.ib-scope-dot {
  width: 5px;
  height: 5px;
  flex: none;
  margin-top: 7px;
  border-radius: 50%;
  background: var(--m-primary, #2563eb);
}
.ib-feedback__buttons {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}
.ib-feedback-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 8px 14px;
  font-size: 13px;
  font-family: inherit;
  color: var(--m-text, #374151);
  background: var(--m-bg, #fff);
  border: 1px solid var(--m-border-strong, #d1d5db);
  border-radius: 10px;
  cursor: pointer;
  transition: border-color 0.15s, background 0.15s, color 0.15s;
}
.ib-feedback-btn:hover:not(:disabled) {
  border-color: var(--m-primary, #2563eb);
  color: var(--m-primary, #2563eb);
}
.ib-feedback-btn.is-active {
  border-color: var(--m-primary, #2563eb);
  background: var(--m-primary-soft, #eff6ff);
  color: var(--m-primary, #1d4ed8);
}
.ib-feedback-btn:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}
.ib-thumb-down {
  transform: rotate(180deg);
}
</style>
