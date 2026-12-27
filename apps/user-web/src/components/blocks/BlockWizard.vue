<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import type { BlockResponse, BlockSubmit } from '../../blocks/types'
import {
  asArray,
  asRecord,
  asString,
  fieldIsMissing,
  finalizeFieldValue,
  initialFieldValue,
  isRecord,
  makeUid,
  normalizeFields,
  responseRows,
} from './blockForm'
import type { NormalizedField } from './blockForm'

const props = defineProps<{
  payload: Record<string, any>
  state?: string
  response?: BlockResponse
  blockId?: string
}>()

const emit = defineEmits<{
  (e: 'submit', payload: BlockSubmit): void
}>()

const p = computed<Record<string, any>>(() => asRecord(props.payload))

interface WizardStep {
  id: string
  title: string
  description: string
  fields: NormalizedField[]
}

const steps = computed<WizardStep[]>(() =>
  asArray(p.value.steps)
    .filter(isRecord)
    .map((s, i) => ({
      id: asString(s.id) || 'step_' + i,
      title: asString(s.title) || '第 ' + (i + 1) + ' 步',
      description: asString(s.description),
      fields: normalizeFields(s.fields),
    })),
)

const uid = makeUid('wiz', props.blockId)
const currentStep = ref(0)
const showErrors = ref(false)
const localSubmitted = ref(false)
const values = reactive<Record<string, any>>({})
for (const step of steps.value) {
  for (const f of step.fields) {
    if (!(f.name in values)) values[f.name] = initialFieldValue(f)
  }
}

const readonly = computed(() => asString(props.state) === 'submitted' || !!props.response)
const submitted = computed(() => readonly.value || localSubmitted.value)
const fieldLabels = computed<Record<string, string>>(() => {
  const map: Record<string, string> = {}
  for (const step of steps.value) {
    for (const f of step.fields) map[f.name] = f.label
  }
  return map
})
const doneRows = computed(() => {
  const labels = fieldLabels.value
  return responseRows(props.response?.values).map((row) => {
    const subKey = row.key.indexOf('values.') === 0 ? row.key.slice(7) : row.key
    const label = labels[subKey] || labels[row.key]
    return label ? { key: row.key, label, text: row.text } : row
  })
})

watch(
  () => props.state,
  (state) => {
    const s = asString(state)
    if (s === 'failed' || s === 'error' || s === 'cancelled' || s === 'expired') localSubmitted.value = false
  },
)

const safeStepIndex = computed(() => Math.min(currentStep.value, Math.max(steps.value.length - 1, 0)))
const current = computed<WizardStep | null>(() => steps.value[safeStepIndex.value] || null)
const currentFields = computed<NormalizedField[]>(() => (current.value ? current.value.fields : []))
const isLast = computed(() => safeStepIndex.value >= steps.value.length - 1)
const submitLabel = computed(() => asString(p.value.submitLabel).trim() || '提交')
const missingCount = computed(
  () => currentFields.value.filter((f) => fieldIsMissing(f, values[f.name])).length,
)

function fieldId(i: number): string {
  return uid + '-f' + i
}

function inputType(f: NormalizedField): string {
  if (f.type === 'number') return 'number'
  if (f.type === 'date') return 'date'
  return 'text'
}

function fieldMissing(f: NormalizedField): boolean {
  return fieldIsMissing(f, values[f.name])
}

function onFileChange(f: NormalizedField, e: Event) {
  const target = e.target as HTMLInputElement | null
  const file = target && target.files && target.files[0]
  values[f.name] = file ? file.name : ''
}

function nextStep() {
  if (submitted.value) return
  showErrors.value = true
  if (missingCount.value > 0) return
  if (safeStepIndex.value < steps.value.length - 1) {
    currentStep.value = safeStepIndex.value + 1
    showErrors.value = false
  }
}

function prevStep() {
  if (submitted.value) return
  if (safeStepIndex.value > 0) {
    currentStep.value = safeStepIndex.value - 1
    showErrors.value = false
  }
}

function submitWizard() {
  if (submitted.value) return
  showErrors.value = true
  if (missingCount.value > 0) return
  for (let si = 0; si < steps.value.length; si += 1) {
    const missing = steps.value[si].fields.some((f) => fieldIsMissing(f, values[f.name]))
    if (missing) {
      currentStep.value = si
      return
    }
  }
  const out: Record<string, any> = {}
  for (const step of steps.value) {
    for (const f of step.fields) out[f.name] = finalizeFieldValue(f, values[f.name])
  }
  const submit: BlockSubmit = { actionKey: 'submit', values: { values: out } }
  const follow = asString(p.value.followUpPrompt).trim()
  if (follow) submit.prompt = follow
  localSubmitted.value = true
  emit('submit', submit)
}
</script>

<template>
  <div class="bw">
    <div v-if="submitted" class="bw-done" role="status">
      <div class="bw-done__head">
        <span class="bw-done__icon" aria-hidden="true">
          <svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.5l4.2 4.2L19 7" /></svg>
        </span>
        <span class="bw-done__title">已提交</span>
      </div>
      <dl v-if="doneRows.length" class="bw-kv">
        <template v-for="row in doneRows" :key="row.key">
          <dt>{{ row.label }}</dt>
          <dd>{{ row.text }}</dd>
        </template>
      </dl>
      <p v-else class="bw-muted">已记录你的提交。</p>
    </div>

    <template v-else>
      <p v-if="!steps.length" class="bw-muted">暂无可填写的步骤。</p>
      <template v-else-if="current">
        <ol class="bw-steps" aria-label="向导步骤">
          <li
            v-for="(step, si) in steps"
            :key="step.id + '-' + si"
            class="bw-steps__item"
            :class="{ 'is-current': si === safeStepIndex, 'is-done': si < safeStepIndex }"
            :aria-current="si === safeStepIndex ? 'step' : undefined"
          >
            <span class="bw-steps__num">{{ si < safeStepIndex ? '✓' : si + 1 }}</span>
            <span class="bw-steps__label">{{ step.title }}</span>
          </li>
        </ol>

        <div class="bw-step">
          <div class="bw-step__head">
            <p class="bw-step__title">{{ current.title }}</p>
            <span class="bw-step__count">第 {{ safeStepIndex + 1 }} / {{ steps.length }} 步</span>
          </div>
          <p v-if="current.description" class="bw-step__desc">{{ current.description }}</p>

          <div v-if="currentFields.length" class="bw-fields">
            <div
              v-for="(f, i) in currentFields"
              :key="f.name + '-' + i"
              class="bw-field"
              :class="{ 'is-missing': showErrors && fieldMissing(f) }"
            >
              <template v-if="f.type === 'checkbox'">
                <label class="bw-check" :for="fieldId(i)">
                  <input :id="fieldId(i)" :name="f.name" type="checkbox" v-model="values[f.name]" />
                  <span>{{ f.label }}<span v-if="f.required" class="bw-req">*</span></span>
                </label>
              </template>
              <template v-else>
                <label class="bw-label" :for="fieldId(i)">{{ f.label }}<span v-if="f.required" class="bw-req">*</span></label>
                <textarea
                  v-if="f.type === 'textarea'"
                  :id="fieldId(i)"
                  :name="f.name"
                  v-model="values[f.name]"
                  class="bw-textarea"
                  rows="3"
                  :placeholder="f.placeholder"
                ></textarea>
                <select
                  v-else-if="f.type === 'select'"
                  :id="fieldId(i)"
                  :name="f.name"
                  v-model="values[f.name]"
                  class="bw-select"
                >
                  <option value="">请选择</option>
                  <option v-for="(opt, oi) in f.options" :key="oi" :value="opt.value">{{ opt.label }}</option>
                </select>
                <template v-else-if="f.type === 'file'">
                  <input :id="fieldId(i)" :name="f.name" type="file" class="bw-file" @change="onFileChange(f, $event)" />
                  <p class="bw-hint">文件字段请在对话中上传附件</p>
                  <p v-if="values[f.name]" class="bw-file-name">已选择：{{ values[f.name] }}</p>
                </template>
                <input
                  v-else
                  :id="fieldId(i)"
                  :name="f.name"
                  :type="inputType(f)"
                  v-model="values[f.name]"
                  class="bw-input"
                  :placeholder="f.placeholder"
                />
              </template>
              <p v-if="showErrors && fieldMissing(f)" class="bw-error-text">{{ f.type === 'checkbox' ? '请勾选此项' : '请填写此项' }}</p>
            </div>
          </div>
          <p v-else class="bw-muted">本步骤无需填写。</p>
        </div>

        <div class="bw-actions">
          <button v-if="safeStepIndex > 0" type="button" class="bw-btn" @click="prevStep">上一步</button>
          <button v-if="!isLast" type="button" class="bw-btn is-primary" @click="nextStep">下一步</button>
          <button v-else type="button" class="bw-btn is-primary" @click="submitWizard">{{ submitLabel }}</button>
        </div>
      </template>
    </template>
  </div>
</template>

<style scoped>
.bw {
  display: flex;
  flex-direction: column;
  gap: 12px;
  font-size: 14px;
  line-height: 1.55;
  color: var(--m-text, #111827);
}
.bw-muted {
  margin: 0;
  font-size: 13px;
  color: var(--m-muted, #6b7280);
}
.bw-steps {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-wrap: wrap;
  gap: 6px 14px;
}
.bw-steps__item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--m-muted, #6b7280);
  min-width: 0;
}
.bw-steps__num {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  flex: none;
  border-radius: 50%;
  background: var(--m-bg-subtle, #f3f4f6);
  border: 1px solid var(--m-border, #e5e7eb);
  font-size: 11px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}
.bw-steps__label {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 180px;
}
.bw-steps__item.is-current {
  color: var(--m-primary, #1d4ed8);
  font-weight: 600;
}
.bw-steps__item.is-current .bw-steps__num {
  background: var(--m-primary, #2563eb);
  border-color: var(--m-primary, #2563eb);
  color: #fff;
}
.bw-steps__item.is-done {
  color: var(--m-success, #15803d);
}
.bw-steps__item.is-done .bw-steps__num {
  background: var(--m-success-soft, #dcfce7);
  border-color: var(--m-success-border, #bbf7d0);
  color: var(--m-success, #15803d);
}
.bw-step {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 10px;
  background: var(--m-bg-subtle, #f9fafb);
}
.bw-step__head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
}
.bw-step__title {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  line-height: 1.5;
  word-break: break-word;
}
.bw-step__count {
  flex: none;
  font-size: 12px;
  color: var(--m-muted, #6b7280);
  white-space: nowrap;
}
.bw-step__desc {
  margin: 0;
  font-size: 13px;
  line-height: 1.55;
  color: var(--m-muted, #6b7280);
  white-space: pre-wrap;
  word-break: break-word;
}
.bw-fields {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.bw-field {
  display: flex;
  flex-direction: column;
  gap: 5px;
  padding: 6px 8px;
  margin: -6px -8px;
  border: 1px solid transparent;
  border-radius: 8px;
}
.bw-field.is-missing {
  border-color: var(--m-warning-border, #fde68a);
  background: var(--m-warning-soft, #fffbeb);
}
.bw-label {
  font-size: 13px;
  font-weight: 500;
}
.bw-req {
  margin-left: 2px;
  color: var(--m-danger, #dc2626);
}
.bw-input,
.bw-textarea,
.bw-select {
  width: 100%;
  box-sizing: border-box;
  padding: 8px 10px;
  font-size: 14px;
  font-family: inherit;
  color: var(--m-text, #111827);
  background: var(--m-bg, #fff);
  border: 1px solid var(--m-border-strong, #d1d5db);
  border-radius: 8px;
  outline: none;
  transition: border-color 0.15s, box-shadow 0.15s;
}
.bw-input:focus,
.bw-textarea:focus,
.bw-select:focus {
  border-color: var(--m-primary, #2563eb);
  box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.12);
}
.bw-textarea {
  resize: vertical;
  min-height: 64px;
  line-height: 1.5;
}
.bw-file {
  max-width: 100%;
  font-size: 13px;
}
.bw-file-name {
  margin: 0;
  font-size: 12px;
  color: var(--m-muted, #6b7280);
}
.bw-check {
  display: inline-flex;
  align-items: flex-start;
  gap: 8px;
  font-size: 14px;
  cursor: pointer;
}
.bw-check input {
  width: 16px;
  height: 16px;
  margin: 3px 0 0;
  flex: none;
  accent-color: var(--m-primary, #2563eb);
}
.bw-hint {
  margin: 0;
  font-size: 12px;
  color: var(--m-muted, #6b7280);
}
.bw-error-text {
  margin: 2px 0 0;
  font-size: 12px;
  color: var(--m-danger, #dc2626);
}
.bw-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 8px;
}
.bw-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-height: 34px;
  padding: 6px 16px;
  font-size: 13px;
  font-weight: 500;
  font-family: inherit;
  line-height: 1.4;
  border-radius: 9px;
  border: 1px solid var(--m-border-strong, #d1d5db);
  background: var(--m-bg, #fff);
  color: var(--m-text, #111827);
  cursor: pointer;
  transition: background 0.15s, border-color 0.15s;
}
.bw-btn:hover {
  background: var(--m-bg-subtle, #f9fafb);
}
.bw-btn.is-primary {
  background: var(--m-primary, #2563eb);
  border-color: var(--m-primary, #2563eb);
  color: #fff;
}
.bw-btn.is-primary:hover {
  background: var(--m-primary-hover, #1d4ed8);
  border-color: var(--m-primary-hover, #1d4ed8);
}
.bw-btn:focus-visible {
  outline: 2px solid var(--m-primary, #2563eb);
  outline-offset: 2px;
}
.bw-done {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px 12px;
  border: 1px solid var(--m-success-border, #bbf7d0);
  border-radius: 8px;
  background: var(--m-success-soft, #f0fdf4);
}
.bw-done__head {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  font-weight: 600;
  color: var(--m-success, #15803d);
}
.bw-done__icon {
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
.bw-kv {
  display: grid;
  grid-template-columns: minmax(64px, max-content) 1fr;
  gap: 4px 12px;
  margin: 0;
  font-size: 13px;
}
.bw-kv dt {
  color: var(--m-muted, #6b7280);
}
.bw-kv dd {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-word;
}
</style>
