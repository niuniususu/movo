<script setup lang="ts">
/**
 * ConfigInlineForm — inline conversation form for small `config-drawer` blocks.
 *
 * `assessConfigPresentation(payload)` decides the presentation: configurations
 * with at most CONFIG_INLINE_MAX_ITEMS items render as a normal conversation
 * form; larger ones stay in ConfigDrawerBlock and open the right-side drawer.
 * The top-right 配置 entry keeps opening the live ConfigDrawer in both cases.
 */
import { computed, onMounted, reactive, ref, watch } from 'vue'
import type { BlockAction, BlockEnvelope, BlockSubmit } from '../../blocks/types'
import { assessConfigPresentation } from '../../blocks/configPresentation'
import { describeBlockSubmission } from '../../blocks/blockSubmission'
import { asNumber, asRecord, asString, isBlank } from './blockForm'
import BlockShell from './BlockShell.vue'

const props = defineProps<{ block: BlockEnvelope }>()

const emit = defineEmits<{
  (e: 'submit', payload: BlockSubmit): void
  (e: 'action', action: BlockAction): void
}>()

const meta = computed(() => asRecord(props.block && props.block.meta))
const payload = computed(() => asRecord(props.block && props.block.payload))
const presentation = computed(() => assessConfigPresentation(payload.value))
const state = computed(() => asString(props.block && props.block.state).trim().toLowerCase() || 'pending')
const response = computed(() => asRecord(props.block && props.block.response))
const responseValues = computed(() => asRecord(response.value.values))
const submitted = computed(() => state.value === 'submitted' || Object.keys(response.value).length > 0)
const editable = computed(() => !submitted.value && (state.value === 'pending' || state.value === ''))

const shellBlock = computed<BlockEnvelope>(() => {
  if (asString(meta.value.title).trim()) return props.block
  return { ...props.block, meta: { ...meta.value, title: presentation.value.entryLabel || '配置' } }
})

const selectedTemplateId = ref('')
const optionValues = reactive<Record<string, any>>({})
const fieldValues = reactive<Record<string, any>>({})
const showErrors = ref(false)

function resetValues(): void {
  const p = presentation.value
  for (const key of Object.keys(optionValues)) delete optionValues[key]
  for (const key of Object.keys(fieldValues)) delete fieldValues[key]
  selectedTemplateId.value = p.defaultTemplateId
  for (const o of p.optionFields) optionValues[o.name] = o.initial
  for (const f of p.formFields) fieldValues[f.name] = f.initial
}

onMounted(resetValues)
watch(() => String(props.block && props.block.id), () => { showErrors.value = false; resetValues() })

// Server-side value changes for the SAME block (a conversational edit from
// chat or a linked config update) refresh the inline inputs, so the form
// shows the new values and becomes editable again when the block was reset to
// pending. Local typing never changes this signature.
const serverValueSignature = computed(() => {
  const p = presentation.value
  return JSON.stringify({
    template: p.defaultTemplateId,
    options: p.optionFields.map((o) => [o.name, o.initial]),
    fields: p.formFields.map((f) => [f.name, f.initial]),
  })
})
watch(serverValueSignature, () => { showErrors.value = false; resetValues() })

const missingFields = computed(() => presentation.value.formFields.filter((f) => {
  if (!f.required) return false
  const value = fieldValues[f.name]
  return f.type === 'checkbox' ? value !== true : isBlank(value)
}))

let lastEmitAt = 0
function onSubmit(): void {
  if (!editable.value) return
  if (Date.now() - lastEmitAt < 1000) return
  showErrors.value = true
  if (missingFields.value.length > 0) return
  lastEmitAt = Date.now()
  const options: Record<string, any> = {}
  for (const o of presentation.value.optionFields) {
    options[o.name] = o.type === 'checkbox' ? optionValues[o.name] === true : asString(optionValues[o.name])
  }
  const fields: Record<string, any> = {}
  for (const f of presentation.value.formFields) {
    const raw = fieldValues[f.name]
    if (f.type === 'checkbox') fields[f.name] = raw === true
    else if (f.type === 'number') {
      const n = asNumber(raw)
      fields[f.name] = n !== null ? n : ''
    } else fields[f.name] = asString(raw).trim()
  }
  emit('submit', {
    actionKey: 'submit',
    values: { templateId: selectedTemplateId.value, options, fields },
    prompt: presentation.value.followUpPrompt,
  })
}

function openDrawer(): void {
  emit('action', { key: 'open-drawer', label: '修改配置', kind: 'open_panel' })
}

const summary = computed(() => {
  if (!Object.keys(responseValues.value).length && state.value !== 'submitted') return null
  return describeBlockSubmission({
    prefix: '',
    blockId: asString(props.block && props.block.id),
    actionKey: asString(response.value.actionKey) || 'submit',
    values: responseValues.value,
  }, props.block)
})

const notice = computed(() => {
  switch (state.value) {
    case 'expired': return '该配置已过期，请在对话中重新发起。'
    case 'cancelled': return '该配置已取消。'
    case 'failed':
    case 'error': return '该配置未能完成，请在对话中重新发起。'
    default: return '当前配置暂不可编辑。'
  }
})
</script>

<template>
  <BlockShell :block="shellBlock">
    <div class="ci" data-config-inline :data-config-inline-state="state">
      <template v-if="summary">
        <div v-if="summary.chips.length" class="ci__chips">
          <span v-for="(chip, i) in summary.chips" :key="i" class="ci__chip" data-config-inline-chip>{{ chip }}</span>
        </div>
        <dl v-if="summary.rows.length" class="ci__rows">
          <div v-for="(row, i) in summary.rows" :key="i" class="ci__row" data-config-inline-row>
            <dt>{{ row.label }}</dt>
            <dd>{{ row.value }}</dd>
          </div>
        </dl>
        <p class="ci__hint">配置已提交，可随时在右上角「配置」中查看或修改。</p>
      </template>

      <template v-else-if="editable">
        <p v-if="presentation.templateDescription || presentation.configDescription" class="ci__desc">
          {{ presentation.templateDescription || presentation.configDescription }}
        </p>
        <div v-if="presentation.templates.length" class="ci__templates" role="radiogroup" aria-label="选择模板">
          <button
            v-for="tpl in presentation.templates"
            :key="tpl.id"
            type="button"
            class="ci__tpl"
            :class="{ 'is-selected': selectedTemplateId === tpl.id }"
            role="radio"
            :aria-checked="selectedTemplateId === tpl.id"
            :data-config-inline-template="tpl.id"
            @click="selectedTemplateId = tpl.id"
          >
            <span class="ci__tpl-name">{{ tpl.name }}<span v-if="tpl.recommended || tpl.badge" class="ci__tpl-badge">{{ tpl.badge || '推荐' }}</span></span>
            <span v-if="tpl.description" class="ci__tpl-desc">{{ tpl.description }}</span>
          </button>
        </div>

        <div v-if="presentation.optionFields.length" class="ci__grid">
          <div v-for="o in presentation.optionFields" :key="'opt-' + o.name" class="ci__field">
            <label class="ci__label" :for="'ci-opt-' + o.name">{{ o.label }}</label>
            <select
              v-if="o.type === 'select' && o.options.length"
              :id="'ci-opt-' + o.name"
              v-model="optionValues[o.name]"
              class="ci__input ci__select"
              :name="o.name"
              :data-option-field="o.name"
            >
              <option v-for="op in o.options" :key="op.value" :value="op.value">{{ op.label }}</option>
            </select>
            <label v-else-if="o.type === 'checkbox'" class="ci__check">
              <input v-model="optionValues[o.name]" type="checkbox" :name="o.name" :data-option-field="o.name" />
              <span>{{ o.label }}</span>
            </label>
            <input
              v-else
              :id="'ci-opt-' + o.name"
              v-model="optionValues[o.name]"
              class="ci__input"
              :type="o.type === 'number' ? 'number' : 'text'"
              :name="o.name"
              :data-option-field="o.name"
            />
          </div>
        </div>

        <div v-if="presentation.formFields.length" class="ci__grid">
          <template v-for="f in presentation.formFields" :key="'fld-' + f.name">
            <label v-if="f.type === 'checkbox'" class="ci__check ci__check--field">
              <input v-model="fieldValues[f.name]" type="checkbox" :name="f.name" :data-config-inline-field="f.name" />
              <span>{{ f.label }}<span v-if="f.required" class="ci__req">*</span></span>
            </label>
            <div v-else class="ci__field">
              <label class="ci__label" :for="'ci-fld-' + f.name">
                {{ f.label }}<span v-if="f.required" class="ci__req">*</span>
              </label>
              <textarea
                v-if="f.type === 'textarea'"
                :id="'ci-fld-' + f.name"
                v-model="fieldValues[f.name]"
                class="ci__input ci__textarea"
                :class="{ 'is-invalid': showErrors && missingFields.includes(f) }"
                :name="f.name"
                :placeholder="f.placeholder"
                :data-config-inline-field="f.name"
                rows="3"
              />
              <select
                v-else-if="f.type === 'select'"
                :id="'ci-fld-' + f.name"
                v-model="fieldValues[f.name]"
                class="ci__input ci__select"
                :class="{ 'is-invalid': showErrors && missingFields.includes(f) }"
                :name="f.name"
                :data-config-inline-field="f.name"
              >
                <option v-if="!f.required" value="">{{ f.placeholder || '请选择' }}</option>
                <option v-for="op in f.options" :key="op.value" :value="op.value">{{ op.label }}</option>
              </select>
              <input
                v-else
                :id="'ci-fld-' + f.name"
                v-model="fieldValues[f.name]"
                class="ci__input"
                :class="{ 'is-invalid': showErrors && missingFields.includes(f) }"
                :type="f.type === 'number' ? 'number' : (f.type === 'date' ? 'date' : 'text')"
                :name="f.name"
                :placeholder="f.placeholder"
                :data-config-inline-field="f.name"
              />
              <p v-if="showErrors && missingFields.includes(f)" class="ci__error" role="alert">请填写{{ f.label }}</p>
            </div>
          </template>
        </div>

        <p v-if="showErrors && missingFields.length" class="ci__error" role="alert">
          请填写必填项：{{ missingFields.map((f) => f.label).join('、') }}
        </p>
        <p class="ci__hint">共 {{ presentation.items }} 个配置项，也可在右上角「配置」中打开完整配置面板。</p>
      </template>

      <p v-else class="ci__notice">{{ notice }}</p>
    </div>

    <template #footer>
      <template v-if="editable">
        <button
          type="button"
          class="movo-block-btn movo-block-btn--primary ci__submit"
          data-config-inline-submit
          @click="onSubmit"
        >{{ presentation.submitLabel }}</button>
      </template>
      <template v-else-if="summary">
        <button type="button" class="movo-block-btn ci__open" data-config-inline-open @click="openDrawer">修改配置</button>
      </template>
    </template>
  </BlockShell>
</template>

<style scoped>
.ci { display: flex; flex-direction: column; gap: 10px; min-width: 0; }
.ci__desc { margin: 0; font-size: 13px; color: var(--m-muted, #6b7280); }
.ci__templates { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 8px; }
.ci__tpl {
  display: flex; flex-direction: column; gap: 3px; min-width: 0; padding: 9px 11px; text-align: left;
  border: 1px solid var(--m-border, #e5e7eb); border-radius: 10px; background: var(--m-bg, #fff);
  color: var(--m-text, #111827); font-family: inherit; font-size: 13px; cursor: pointer;
}
.ci__tpl.is-selected { border-color: var(--m-primary, #2563eb); background: var(--m-primary-soft, #eff6ff); }
.ci__tpl-name { display: flex; align-items: center; gap: 6px; font-weight: 600; }
.ci__tpl-badge { padding: 0 6px; border-radius: 999px; background: var(--m-primary-soft, #eff6ff); color: var(--m-primary, #2563eb); font-size: 11px; font-weight: 600; }
.ci__tpl-desc { color: var(--m-muted, #6b7280); font-size: 12px; line-height: 1.45; }
.ci__grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 10px 12px; }
.ci__field { display: flex; flex-direction: column; gap: 5px; min-width: 0; }
.ci__label { font-size: 13px; font-weight: 500; color: var(--m-text, #111827); }
.ci__req { margin-left: 2px; color: var(--m-danger, #dc2626); }
.ci__input {
  width: 100%; box-sizing: border-box; padding: 7px 10px; font-size: 14px; font-family: inherit;
  color: var(--m-text, #111827); background: var(--m-bg, #fff);
  border: 1px solid var(--m-border-strong, #d1d5db); border-radius: var(--m-radius-sm, 8px); outline: none;
}
.ci__input:focus { border-color: var(--m-primary, #2563eb); box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.12); }
.ci__input.is-invalid { border-color: var(--m-danger, #dc2626); }
.ci__textarea { resize: vertical; min-height: 64px; line-height: 1.5; }
.ci__check { display: inline-flex; align-items: flex-start; gap: 8px; font-size: 13px; color: var(--m-text, #111827); cursor: pointer; }
.ci__check input { width: 16px; height: 16px; margin: 2px 0 0; flex: none; accent-color: var(--m-primary, #2563eb); }
.ci__check--field { padding-top: 4px; }
.ci__error { margin: 2px 0 0; font-size: 12px; color: var(--m-danger, #dc2626); }
.ci__hint { margin: 0; font-size: 12px; color: var(--m-muted, #6b7280); }
.ci__notice { margin: 0; font-size: 13px; color: var(--m-muted, #6b7280); }
.ci__chips { display: flex; flex-wrap: wrap; gap: 6px; }
.ci__chip { padding: 2px 8px; border-radius: 999px; background: var(--m-bg-subtle, #f3f4f6); color: var(--m-text, #111827); font-size: 12px; }
.ci__rows { display: flex; flex-direction: column; gap: 6px; margin: 0; }
.ci__row { display: grid; grid-template-columns: minmax(84px, max-content) 1fr; gap: 10px; font-size: 13px; }
.ci__row dt { color: var(--m-muted, #6b7280); }
.ci__row dd { margin: 0; color: var(--m-text, #111827); white-space: pre-wrap; word-break: break-word; }
.ci__submit, .ci__open { min-width: 108px; }
</style>
