<script setup lang="ts">
/**
 * ConfigDrawer — standard `config-drawer` block renderer.
 *
 * Renders one Teleport: the overlay + right-side drawer panel into <body>. The
 * top-right trigger / dropdown that opens it is DrawerTriggerBar (rendered by
 * ChatBlocks into #movo-block-drawer-anchor for every drawer-type block).
 *
 * Step 1 picks a template (preview grid + recommended badge + optionFields),
 * step 2 renders the dynamic form fields prefilled by the Agent. Submitting
 * emits `submit` with { actionKey, values: { templateId, options, fields }, prompt };
 * the host posts the existing block action and feeds state/response back through
 * `block`. Once submitted (or whenever a response exists) the drawer turns into a
 * read-only summary. Local edits survive same-id polling updates.
 */
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import type { BlockEnvelope, BlockSubmit } from '../../blocks/types'
import { asArray, asNumber, asRecord, asString, formatDateTime, formatDisplayValue, isBlank, isRecord } from './blockForm'

const props = withDefaults(defineProps<{
  block: BlockEnvelope
  submitting?: boolean
  submitError?: string
  /** Monotonic nonce from drawerRegistry: >0 means "open now" (from an inline card). */
  openRequest?: number
  /** Bumped by ChatBlocks after a successful submit: close this drawer. */
  closeRequest?: number
}>(), { submitting: false, submitError: '', openRequest: 0, closeRequest: 0 })

const emit = defineEmits<{
  (e: 'submit', payload: BlockSubmit): void
  (e: 'close'): void
}>()

type AnyRecord = Record<string, any>

interface DrawerOption { value: string; label: string }
interface DrawerTemplate { id: string; name: string; description: string; previewUrl: string; recommended: boolean; badge: string }
type DrawerOptionFieldType = 'select' | 'text' | 'number' | 'checkbox'
interface DrawerOptionField { name: string; label: string; type: DrawerOptionFieldType; initial: any; options: DrawerOption[] }
type DrawerFieldType = 'text' | 'textarea' | 'number' | 'date' | 'select' | 'checkbox'
interface DrawerField { name: string; label: string; type: DrawerFieldType; required: boolean; placeholder: string; initial: any; options: DrawerOption[]; min: string; max: string; step: string }
interface SummaryOptionRow { name: string; label: string; value: string; valueLabel: string }
interface SummaryFieldRow { name: string; label: string; value: string }

const FIELD_TYPES: DrawerFieldType[] = ['text', 'textarea', 'number', 'date', 'select', 'checkbox']
const DEFAULT_FOLLOW_UP = '我已确认海报配置，请按所选模板和参数生成海报。'

/** Only http(s), single-slash same-origin paths, or MOVO file paths may become img src. */
function safePreviewUrl(raw: unknown): string {
  const value = asString(raw).trim()
  if (!value) return ''
  if (/^https?:\/\//i.test(value)) return value
  if (value.startsWith('/') && !value.startsWith('//') && !value.includes('\\')) return value
  return ''
}

function normalizeOptionList(raw: unknown): DrawerOption[] {
  return asArray(raw).map((opt, i) => {
    if (isRecord(opt)) {
      const value = opt.value !== undefined && opt.value !== null
        ? opt.value
        : opt.default !== undefined && opt.default !== null
          ? opt.default
          : opt.label !== undefined && opt.label !== null
            ? opt.label
            : String(i)
      return { value: asString(value), label: asString(opt.label, asString(value)) }
    }
    return { value: asString(opt, String(i + 1)), label: asString(opt, String(i + 1)) }
  })
}

function toChecked(raw: unknown): boolean {
  return raw === true || raw === 'true' || raw === 1 || raw === '1' || raw === 'on'
}

function normalizeFieldInput(f: DrawerField, raw: unknown): any {
  if (f.type === 'checkbox') return toChecked(raw)
  if (raw === undefined || raw === null) return ''
  if (typeof raw === 'string') return raw
  if (typeof raw === 'number' || typeof raw === 'boolean') return String(raw)
  return ''
}

function normalizeOptionInput(o: DrawerOptionField, raw: unknown): any {
  if (o.type === 'checkbox') return toChecked(raw)
  if (raw === undefined || raw === null) return ''
  return asString(raw)
}

function cleanFieldValue(f: DrawerField, raw: unknown): any {
  if (f.type === 'checkbox') return raw === true
  if (f.type === 'number') {
    const n = asNumber(raw)
    return n !== null ? n : ''
  }
  if (f.type === 'select') return asString(raw)
  return asString(raw).trim()
}

/* ------------------------------------------------------------------ data */

const meta = computed<AnyRecord>(() => asRecord(props.block && props.block.meta))
const payload = computed<AnyRecord>(() => asRecord(props.block && props.block.payload))
const rawSteps = computed<AnyRecord[]>(() => asArray(payload.value.steps).filter(isRecord))
const templateStep = computed<AnyRecord>(() => {
  const list = rawSteps.value
  return list.find((s) => s.kind === 'template-gallery') || list.find((s) => s.id === 'template') || list.find((s) => s.kind !== 'form') || {}
})
const configStep = computed<AnyRecord>(() => {
  const list = rawSteps.value
  const tpl = templateStep.value
  return list.find((s) => s.kind === 'form') || list.find((s) => s.id === 'config') || list.find((s) => s !== tpl) || {}
})

const title = computed(() => asString(meta.value.title).trim() || '配置')
const subtitle = computed(() => asString(meta.value.subtitle).trim())
const entryLabel = computed(() => asString(payload.value.entryLabel).trim() || asString(meta.value.title).trim() || '配置')
const followUpPrompt = computed(() => asString(payload.value.followUpPrompt).trim() || DEFAULT_FOLLOW_UP)
/**
 * Prompt used when an already-submitted drawer is edited and submitted again.
 * An image-design drawer regenerates directly from itself (no new prepare
 * round); other flows keep their normal follow-up prompt.
 */
const resubmitPrompt = computed(() => {
  const explicit = asString(payload.value.resubmitPrompt).trim()
  if (explicit) return explicit
  if (isRecord(payload.value.imageDesign)) {
    return '我已修改设计配置并重新提交（同一张设计确认块的本次提交）。请直接调用 image_design_generate，drawerBlockId 使用本次 [块提交] 的 blockId，按本次提交的模板、文案和参数重新生成，不要再次调用 image_design_prepare，也不要新建配置块。'
  }
  return followUpPrompt.value
})
const submitLabel = computed(() => asString(configStep.value.submitLabel).trim() || asString(payload.value.submitLabel).trim() || '确认并生成海报')
const templateTitle = computed(() => asString(templateStep.value.title).trim() || '选择模板')
const configTitle = computed(() => asString(configStep.value.title).trim() || '确认配置信息')
const templateDescription = computed(() => asString(templateStep.value.description).trim())
const configDescription = computed(() => asString(configStep.value.description).trim())
const formNote = computed(() => asString(configStep.value.note).trim() || asString(payload.value.note).trim())

const templates = computed<DrawerTemplate[]>(() =>
  asArray(templateStep.value.items)
    .filter(isRecord)
    .map((it, i) => {
      const id = asString(it.id).trim() || `template-${i + 1}`
      const name = asString(it.name).trim() || asString(it.label).trim() || asString(it.title).trim() || id
      return {
        id,
        name,
        description: asString(it.description).trim() || asString(it.desc).trim(),
        previewUrl: safePreviewUrl(it.previewUrl !== undefined ? it.previewUrl : (it.preview !== undefined ? it.preview : it.image)),
        recommended: it.recommended === true,
        badge: asString(it.badge).trim(),
      }
    }),
)

const optionFields = computed<DrawerOptionField[]>(() => {
  const raw = asArray(templateStep.value.optionFields).length ? asArray(templateStep.value.optionFields) : asArray(payload.value.optionFields)
  return raw.filter(isRecord).map((f, i) => {
    const name = asString(f.name).trim() || `option_${i + 1}`
    const rawType = asString(f.type, 'select')
    const type: DrawerOptionFieldType = rawType === 'checkbox' || rawType === 'text' || rawType === 'number' ? rawType : 'select'
    const options = normalizeOptionList(f.options)
    const initial = f.value !== undefined && f.value !== null
      ? f.value
      : f.default !== undefined && f.default !== null
        ? f.default
        : (options[0] ? options[0].value : '')
    return { name, label: asString(f.label).trim() || name, type, initial, options }
  })
})

const formFields = computed<DrawerField[]>(() => {
  const raw = asArray(configStep.value.fields).length ? asArray(configStep.value.fields) : asArray(payload.value.fields)
  return raw.filter(isRecord).map((f, i) => {
    const name = asString(f.name).trim() || `field_${i + 1}`
    const rawType = asString(f.type, 'text') as DrawerFieldType
    const type: DrawerFieldType = FIELD_TYPES.includes(rawType) ? rawType : 'text'
    const initial = f.value !== undefined && f.value !== null
      ? f.value
      : (f.default !== undefined && f.default !== null ? f.default : '')
    return {
      name,
      label: asString(f.label).trim() || name,
      type,
      required: f.required === true,
      placeholder: asString(f.placeholder),
      initial,
      options: normalizeOptionList(f.options),
      min: asString(f.min),
      max: asString(f.max),
      step: asString(f.step),
    }
  })
})

/* ----------------------------------------------------------------- state */

const state = computed(() => asString(props.block && props.block.state).trim())
const effectiveState = computed(() => state.value || 'pending')
const response = computed<AnyRecord>(() => asRecord(props.block && props.block.response))
const hasResponse = computed(() => Object.keys(response.value).length > 0)
const showSummary = computed(() => effectiveState.value === 'submitted' || hasResponse.value)
/** Submitted configurations stay editable: reopen the same drawer, change values, submit again. */
const canModify = computed(() =>
  hasResponse.value && !['expired', 'cancelled', 'failed', 'error'].includes(effectiveState.value),
)
const editMode = ref(false)
const editable = computed(() =>
  (!hasResponse.value && effectiveState.value === 'pending')
  || (editMode.value && canModify.value),
)

const TRIGGER_STATE_TEXT: Record<string, string> = {
  pending: '待配置', submitted: '已提交', running: '生成中', done: '已完成',
  failed: '失败', expired: '已过期', cancelled: '已取消', error: '出错',
}
const triggerStateText = computed(() => TRIGGER_STATE_TEXT[effectiveState.value] || effectiveState.value || '待配置')

const open = ref(false)
const stepIndex = ref(0)
const selectedTemplateId = ref('')
const optionValues = reactive<Record<string, any>>({})
const fieldValues = reactive<Record<string, any>>({})
const showErrors = ref(false)
const previewFailed = reactive(new Set<string>())
const panelRef = ref<HTMLElement | null>(null)

const stepKey = computed(() => {
  if (showSummary.value && !editable.value) return 'config'
  return stepIndex.value === 0 ? 'template' : 'config'
})

const selectedTemplate = computed<DrawerTemplate | null>(() => templates.value.find((t) => t.id === selectedTemplateId.value) || null)
const canGoNext = computed(() => editable.value && !!selectedTemplateId.value)

function resetLocalState(): void {
  const resp = asRecord(props.block && props.block.response)
  const respValues = asRecord(resp.values)
  const respOptions = asRecord(respValues.options)
  const respFields = asRecord(respValues.fields)
  const tpls = templates.value
  const respTpl = asString(respValues.templateId).trim()
  const fallbackTpl = (tpls.find((t) => t.recommended) || tpls[0] || { id: '' }).id
  selectedTemplateId.value = respTpl || fallbackTpl
  for (const key of Object.keys(optionValues)) delete optionValues[key]
  for (const o of optionFields.value) {
    const raw = Object.prototype.hasOwnProperty.call(respOptions, o.name) ? respOptions[o.name] : o.initial
    optionValues[o.name] = normalizeOptionInput(o, raw)
  }
  for (const key of Object.keys(fieldValues)) delete fieldValues[key]
  for (const f of formFields.value) {
    const raw = Object.prototype.hasOwnProperty.call(respFields, f.name) ? respFields[f.name] : f.initial
    fieldValues[f.name] = normalizeFieldInput(f, raw)
  }
  stepIndex.value = 0
  showErrors.value = false
  previewFailed.clear()
  editMode.value = false
}

// Initialise ONLY when the block identity changes: polling updates for the same
// block (seq/state bumps while pending) must never overwrite what the user typed.
watch(
  () => props.block && props.block.id,
  () => { resetLocalState() },
  { immediate: true },
)

// A conversational edit from chat (or a linked config update) changes the
// SAME block's payload/response: the form must show the new values, and a
// submitted block that was reset to pending becomes editable again. Only the
// server-side values are part of the signature, so seq/state bumps that carry
// the same values never overwrite what the user is typing.
const serverValueSignature = computed(() => {
  const resp = asRecord(props.block && props.block.response)
  return JSON.stringify({
    template: (templates.value.find((t) => t.recommended) || templates.value[0] || { id: '' }).id,
    options: optionFields.value.map((o) => [o.name, o.initial]),
    fields: formFields.value.map((f) => [f.name, f.initial]),
    response: asRecord(resp.values),
  })
})
watch(serverValueSignature, () => { resetLocalState() })

// If the payload gains a new field while still pending, give it its default
// without touching values the user already edited.
watch(
  () => optionFields.value.map((o) => o.name).join('\u0000'),
  () => {
    for (const o of optionFields.value) {
      if (!Object.prototype.hasOwnProperty.call(optionValues, o.name)) optionValues[o.name] = normalizeOptionInput(o, o.initial)
    }
  },
)
watch(
  () => formFields.value.map((f) => f.name).join('\u0000'),
  () => {
    for (const f of formFields.value) {
      if (!Object.prototype.hasOwnProperty.call(fieldValues, f.name)) fieldValues[f.name] = normalizeFieldInput(f, f.initial)
    }
  },
)

function fieldMissing(f: DrawerField): boolean {
  if (!f.required) return false
  const value = fieldValues[f.name]
  if (f.type === 'checkbox') return value !== true
  return isBlank(value)
}
const missingFields = computed<DrawerField[]>(() => formFields.value.filter((f) => fieldMissing(f)))

/* ------------------------------------------------------------- navigation */

function selectTemplate(id: string): void {
  if (!editable.value) return
  selectedTemplateId.value = id
}

function goStep(index: number): void {
  if (!editable.value) return
  if (index === 0) {
    stepIndex.value = 0
    return
  }
  if (!selectedTemplateId.value) return
  stepIndex.value = 1
}

function goNext(): void {
  if (!editable.value || !selectedTemplateId.value) return
  stepIndex.value = 1
}

function goPrev(): void {
  if (!editable.value) return
  stepIndex.value = 0
}

/** Summary → edit mode: keep the recorded values as the starting point. */
function startEditing(): void {
  if (!canModify.value) return
  resetLocalState()
  editMode.value = true
  stepIndex.value = 0
}

function cancelEditing(): void {
  resetLocalState()
  editMode.value = false
}

function onPrimarySubmit(): void {
  if (!editable.value || props.submitting || stepIndex.value !== 1) return
  showErrors.value = true
  if (missingFields.value.length > 0) return
  const options: Record<string, any> = {}
  for (const o of optionFields.value) {
    const raw = optionValues[o.name]
    options[o.name] = o.type === 'checkbox' ? raw === true : asString(raw)
  }
  const fields: Record<string, any> = {}
  for (const f of formFields.value) fields[f.name] = cleanFieldValue(f, fieldValues[f.name])
  emit('submit', {
    actionKey: 'submit',
    values: {
      templateId: selectedTemplateId.value,
      options,
      fields,
    },
    prompt: editMode.value ? resubmitPrompt.value : followUpPrompt.value,
  })
}

/* ---------------------------------------------------------------- summary */

const summary = computed(() => {
  const resp = response.value
  const respValues = asRecord(resp.values)
  const respOptions = asRecord(respValues.options)
  const respFields = asRecord(respValues.fields)
  const tplId = asString(respValues.templateId).trim() || selectedTemplateId.value
  const tpl = templates.value.find((t) => t.id === tplId) || null
  const options: SummaryOptionRow[] = []
  const seenOptions = new Set<string>()
  for (const o of optionFields.value) {
    seenOptions.add(o.name)
    const raw = Object.prototype.hasOwnProperty.call(respOptions, o.name) ? respOptions[o.name] : optionValues[o.name]
    const rawStr = asString(raw)
    let valueLabel = rawStr
    if (o.type === 'checkbox') valueLabel = toChecked(raw) ? '是' : '否'
    else {
      const hit = o.options.find((x) => x.value === rawStr)
      if (hit) valueLabel = hit.label
    }
    if (valueLabel === '') continue
    options.push({ name: o.name, label: o.label, value: rawStr, valueLabel })
  }
  for (const [key, raw] of Object.entries(respOptions)) {
    if (seenOptions.has(key)) continue
    const valueLabel = formatDisplayValue(raw)
    if (valueLabel === '' || valueLabel === '—' || valueLabel === '-') continue
    options.push({ name: key, label: key, value: asString(raw), valueLabel })
  }
  const fields: SummaryFieldRow[] = []
  const seenFields = new Set<string>()
  for (const f of formFields.value) {
    seenFields.add(f.name)
    const raw = Object.prototype.hasOwnProperty.call(respFields, f.name) ? respFields[f.name] : fieldValues[f.name]
    const text = f.type === 'checkbox' ? (toChecked(raw) ? '是' : '否') : formatDisplayValue(raw)
    // Only show fields that actually carry a value: empty placeholders ("—")
    // made a submitted summary look broken when many optional fields exist.
    if (text === '' || text === '—' || text === '-') continue
    fields.push({ name: f.name, label: f.label, value: text })
  }
  for (const [key, raw] of Object.entries(respFields)) {
    if (seenFields.has(key)) continue
    const text = formatDisplayValue(raw)
    if (text === '' || text === '—' || text === '-') continue
    fields.push({ name: key, label: key, value: text })
  }
  return {
    templateId: tplId,
    templateName: tpl ? tpl.name : (tplId || '—'),
    templateDescription: tpl ? tpl.description : '',
    templatePreviewUrl: tpl ? tpl.previewUrl : '',
    templateRecommended: tpl ? tpl.recommended : false,
    options,
    fields,
    submittedAt: formatDateTime(resp.submittedAt),
  }
})

const summaryStatusText = computed(() => {
  const s = effectiveState.value
  if (s === 'done') return '已生成'
  if (s === 'running') return 'Agent 正在生成…'
  if (s === 'submitted') return '已提交，等待 Agent 处理'
  if (s === 'failed' || s === 'error') return '配置处理失败'
  if (s === 'expired') return '配置已过期'
  if (s === 'cancelled') return '配置已取消'
  return '已提交'
})

const summaryStatusTone = computed<'ok' | 'running' | 'error' | 'muted' | 'info'>(() => {
  const s = effectiveState.value
  if (s === 'done') return 'ok'
  if (s === 'running') return 'running'
  if (s === 'failed' || s === 'error') return 'error'
  if (s === 'expired' || s === 'cancelled') return 'muted'
  return 'info'
})

const stateAlert = computed(() => {
  const s = effectiveState.value
  if (s === 'failed' || s === 'error') return '配置处理失败，暂时无法继续编辑。'
  if (s === 'expired') return '该配置已过期，无法继续编辑。'
  if (s === 'cancelled') return '该配置已取消，无法继续编辑。'
  return ''
})

const readonlyNotice = computed(() => {
  const s = effectiveState.value
  if (s === 'running') return 'Agent 正在生成…'
  if (s === 'done') return '已生成'
  return stateAlert.value || `当前状态：${triggerStateText.value}，无法继续编辑。`
})

/* --------------------------------------------------------- open / close UI */

let savedBodyOverflow: string | null = null
let bodyLocked = false

function lockBodyScroll(): void {
  if (typeof document === 'undefined' || bodyLocked) return
  savedBodyOverflow = document.body.style.overflow
  document.body.style.overflow = 'hidden'
  bodyLocked = true
}

function unlockBodyScroll(): void {
  if (typeof document === 'undefined' || !bodyLocked) return
  document.body.style.overflow = savedBodyOverflow === null ? '' : savedBodyOverflow
  savedBodyOverflow = null
  bodyLocked = false
}

function focusPanel(): void {
  const el = panelRef.value
  if (el && typeof el.focus === 'function') el.focus()
}

function openDrawer(): void {
  if (open.value) return
  open.value = true
  lockBodyScroll()
  dispatchDrawerOpened()
  void nextTick(focusPanel)
}

function closeDrawer(): void {
  if (!open.value) return
  open.value = false
  editMode.value = false
  unlockBodyScroll()
  emit('close')
}

function onDocumentKeydown(event: KeyboardEvent): void {
  if (!open.value) return
  if (event.key === 'Escape' || event.key === 'Esc') {
    event.preventDefault()
    event.stopPropagation()
    closeDrawer()
  }
}

function onPreviewError(id: string): void {
  previewFailed.add(id)
}

// A card click bumps `openRequest`; a drawer that is already mounted for the
// same block opens again even if it was closed in between (new nonce each click).
watch(
  () => props.openRequest,
  (v) => { if (v > 0) openDrawer() },
)

watch(
  () => props.closeRequest,
  (value, oldValue) => {
    if (value > (oldValue || 0) && open.value) closeDrawer()
  },
)

/* Only one drawer layer may stay open at a time: when another standard-block
   drawer opens, this one closes itself. */
const DRAWER_EVENT = 'movo:standard-drawer-opened'
const drawerInstanceId = `cfg:${String((props.block && props.block.id) || '')}`
function dispatchDrawerOpened(): void {
  if (typeof window === 'undefined') return
  window.dispatchEvent(new CustomEvent(DRAWER_EVENT, { detail: { id: drawerInstanceId } }))
}
function onOtherDrawerOpened(event: Event): void {
  const detail = (event as CustomEvent).detail as { id?: string } | undefined
  if (!detail || detail.id === drawerInstanceId) return
  if (open.value) closeDrawer()
}

/** Clicking anywhere in the conversation (outside the panel and its trigger/menu) dismisses the drawer. */
function onDocumentOutsideClick(event: MouseEvent): void {
  if (!open.value) return
  const target = event.target as Node | null
  if (!target) return
  if (panelRef.value && panelRef.value.contains(target)) return
  const el = target instanceof Element ? target : null
  if (el && el.closest('[data-drawer-trigger-root], [data-drawer-menu], [data-drawer-menu-backdrop], [data-block-drawer-anchor]')) return
  closeDrawer()
}

onMounted(() => {
  if (typeof document !== 'undefined') {
    document.addEventListener('keydown', onDocumentKeydown)
    document.addEventListener('click', onDocumentOutsideClick, true)
  }
  if (typeof window !== 'undefined') window.addEventListener(DRAWER_EVENT, onOtherDrawerOpened)
  // Freshly mounted because a card asked for this block: honour the request now.
  if (props.openRequest > 0) openDrawer()
})

onBeforeUnmount(() => {
  if (typeof document !== 'undefined') {
    document.removeEventListener('keydown', onDocumentKeydown)
    document.removeEventListener('click', onDocumentOutsideClick, true)
  }
  if (typeof window !== 'undefined') window.removeEventListener(DRAWER_EVENT, onOtherDrawerOpened)
  unlockBodyScroll()
})
</script>

<template>
  <Teleport to="body">
    <div v-if="open" class="cfg-layer">
      <div class="cfg-overlay" data-drawer-overlay @click="closeDrawer" />
      <aside
        ref="panelRef"
        class="cfg-drawer"
        data-config-drawer
        :data-config-drawer-step="stepKey"
        :data-drawer-state="effectiveState"
        role="dialog"
        aria-modal="true"
        :aria-label="title"
        tabindex="-1"
      >
        <header class="cfg-head">
          <div class="cfg-head__main">
            <h2 class="cfg-head__title">{{ title }}</h2>
            <p v-if="subtitle" class="cfg-head__subtitle">{{ subtitle }}</p>
          </div>
          <button type="button" class="cfg-close" aria-label="关闭配置" @click="closeDrawer">
            <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false">
              <path d="M6 6l12 12M18 6L6 18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" />
            </svg>
          </button>
        </header>

        <nav v-if="editable" class="cfg-steps" aria-label="配置步骤">
          <button
            type="button"
            class="cfg-step-tab"
            :class="{ 'is-current': stepIndex === 0, 'is-done': stepIndex > 0 }"
            :aria-current="stepIndex === 0 ? 'step' : undefined"
            :disabled="stepIndex === 0"
            @click="goStep(0)"
          >
            <span class="cfg-step-tab__num">1</span>
            <span class="cfg-step-tab__label">{{ templateTitle }}</span>
          </button>
          <span class="cfg-steps__line" aria-hidden="true" />
          <button
            type="button"
            class="cfg-step-tab"
            :class="{ 'is-current': stepIndex === 1 }"
            :aria-current="stepIndex === 1 ? 'step' : undefined"
            :disabled="stepIndex === 1 || !selectedTemplateId"
            @click="goStep(1)"
          >
            <span class="cfg-step-tab__num">2</span>
            <span class="cfg-step-tab__label">{{ configTitle }}</span>
          </button>
        </nav>

        <div class="cfg-body">
          <!-- step 1: template gallery + output options -->
          <template v-if="editable && stepIndex === 0">
            <div class="cfg-intro">
              <h3 class="cfg-intro__title">{{ templateTitle }}</h3>
              <p v-if="templateDescription" class="cfg-intro__desc">{{ templateDescription }}</p>
            </div>
            <div v-if="!templates.length" class="cfg-empty" role="status">暂无可选模板，请稍后重试或重新发起配置。</div>
            <div v-else class="cfg-tpl-grid" role="radiogroup" :aria-label="templateTitle">
              <button
                v-for="tpl in templates"
                :key="tpl.id"
                type="button"
                class="cfg-tpl"
                :class="{ 'is-selected': selectedTemplateId === tpl.id }"
                :data-template-card="tpl.id"
                :data-template-id="tpl.id"
                :data-selected="selectedTemplateId === tpl.id ? 'true' : 'false'"
                role="radio"
                :aria-checked="selectedTemplateId === tpl.id"
                @click="selectTemplate(tpl.id)"
              >
                <div class="cfg-tpl__preview">
                  <img
                    v-if="tpl.previewUrl && !previewFailed.has(tpl.id)"
                    class="cfg-tpl__img"
                    :src="tpl.previewUrl"
                    :alt="tpl.name + ' 预览图'"
                    loading="lazy"
                    decoding="async"
                    @error="onPreviewError(tpl.id)"
                  />
                  <div v-else class="cfg-tpl__preview-empty">
                    <svg viewBox="0 0 24 24" width="26" height="26" aria-hidden="true" focusable="false">
                      <rect x="3" y="4" width="18" height="16" rx="2.5" fill="none" stroke="currentColor" stroke-width="1.6" />
                      <circle cx="8.5" cy="9.5" r="1.5" fill="currentColor" />
                      <path d="M4 17l5-4.5 3.2 2.8L16 11l4 4.6" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" />
                    </svg>
                    <span>{{ previewFailed.has(tpl.id) ? '预览图加载失败' : '暂无预览图' }}</span>
                  </div>
                  <span
                    v-if="tpl.badge || tpl.recommended"
                    class="cfg-tpl__badge"
                    :class="{ 'is-recommended': tpl.recommended || tpl.badge }"
                  >{{ tpl.badge || '推荐' }}</span>
                  <span v-if="selectedTemplateId === tpl.id" class="cfg-tpl__check" aria-hidden="true">
                    <svg viewBox="0 0 24 24" width="14" height="14" focusable="false">
                      <path d="M5 12.5l4.2 4.2L19 7" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" />
                    </svg>
                  </span>
                </div>
                <div class="cfg-tpl__body">
                  <div class="cfg-tpl__name">{{ tpl.name }}</div>
                  <div v-if="tpl.description" class="cfg-tpl__desc">{{ tpl.description }}</div>
                </div>
              </button>
            </div>

            <div v-if="optionFields.length" class="cfg-options">
              <h3 class="cfg-section-title">输出规格</h3>
              <div class="cfg-options__grid">
                <div v-for="opt in optionFields" :key="opt.name" class="cfg-field">
                  <label class="cfg-field__label" :for="'cfg-opt-' + opt.name">{{ opt.label }}</label>
                  <select
                    v-if="opt.type === 'select' && opt.options.length"
                    :id="'cfg-opt-' + opt.name"
                    v-model="optionValues[opt.name]"
                    class="cfg-input cfg-select"
                    :name="opt.name"
                    :data-option-field="opt.name"
                  >
                    <option v-for="o in opt.options" :key="o.value" :value="o.value">{{ o.label }}</option>
                  </select>
                  <input
                    v-else-if="opt.type === 'checkbox'"
                    :id="'cfg-opt-' + opt.name"
                    type="checkbox"
                    class="cfg-checkbox"
                    :name="opt.name"
                    :data-option-field="opt.name"
                    v-model="optionValues[opt.name]"
                  />
                  <input
                    v-else
                    :id="'cfg-opt-' + opt.name"
                    class="cfg-input"
                    :type="opt.type === 'number' ? 'number' : 'text'"
                    :name="opt.name"
                    :data-option-field="opt.name"
                    v-model="optionValues[opt.name]"
                  />
                </div>
              </div>
            </div>
          </template>

          <!-- step 2: dynamic form prefilled by the Agent -->
          <template v-else-if="editable">
            <div class="cfg-intro">
              <h3 class="cfg-intro__title">{{ configTitle }}</h3>
              <p v-if="configDescription" class="cfg-intro__desc">{{ configDescription }}</p>
            </div>
            <div v-if="!formFields.length" class="cfg-empty" role="status">暂无可填写的配置项，可直接确认生成。</div>
            <div v-else class="cfg-form">
              <template v-for="(f, i) in formFields" :key="f.name">
                <div v-if="f.type === 'checkbox'" class="cfg-field cfg-field--checkbox">
                  <input
                    :id="'cfg-field-' + i"
                    type="checkbox"
                    class="cfg-checkbox"
                    :name="f.name"
                    v-model="fieldValues[f.name]"
                  />
                  <label class="cfg-checkbox-label" :for="'cfg-field-' + i">
                    {{ f.label }}<span v-if="f.required" class="cfg-field__req">*</span>
                  </label>
                </div>
                <div v-else class="cfg-field">
                  <label class="cfg-field__label" :for="'cfg-field-' + i">
                    {{ f.label }}<span v-if="f.required" class="cfg-field__req" aria-hidden="true">*</span>
                  </label>
                  <textarea
                    v-if="f.type === 'textarea'"
                    :id="'cfg-field-' + i"
                    class="cfg-input cfg-textarea"
                    :class="{ 'cfg-input--invalid': showErrors && fieldMissing(f) }"
                    :name="f.name"
                    :placeholder="f.placeholder"
                    :min="f.min || undefined"
                    :max="f.max || undefined"
                    :step="f.step || undefined"
                    :aria-required="f.required ? 'true' : undefined"
                    :aria-invalid="showErrors && fieldMissing(f) ? 'true' : undefined"
                    rows="3"
                    v-model="fieldValues[f.name]"
                  />
                  <select
                    v-else-if="f.type === 'select'"
                    :id="'cfg-field-' + i"
                    class="cfg-input cfg-select"
                    :class="{ 'cfg-input--invalid': showErrors && fieldMissing(f) }"
                    :name="f.name"
                    :aria-required="f.required ? 'true' : undefined"
                    v-model="fieldValues[f.name]"
                  >
                    <option v-if="!f.required" value="">{{ f.placeholder || '请选择' }}</option>
                    <option v-for="o in f.options" :key="o.value" :value="o.value">{{ o.label }}</option>
                  </select>
                  <input
                    v-else
                    :id="'cfg-field-' + i"
                    class="cfg-input"
                    :class="{ 'cfg-input--invalid': showErrors && fieldMissing(f) }"
                    :type="f.type === 'number' ? 'number' : (f.type === 'date' ? 'date' : 'text')"
                    :name="f.name"
                    :placeholder="f.placeholder"
                    :aria-required="f.required ? 'true' : undefined"
                    :aria-invalid="showErrors && fieldMissing(f) ? 'true' : undefined"
                    v-model="fieldValues[f.name]"
                  />
                  <p v-if="showErrors && fieldMissing(f)" class="cfg-field__error" role="alert">请填写{{ f.label }}</p>
                </div>
              </template>
            </div>
            <div v-if="showErrors && missingFields.length" class="cfg-alert" data-drawer-error role="alert">
              请填写必填项：{{ missingFields.map((f) => f.label).join('、') }}
            </div>
            <div v-if="props.submitError" class="cfg-alert cfg-alert--submit" data-drawer-submit-error role="alert">
              提交失败：{{ props.submitError }}
            </div>
            <p v-if="formNote" class="cfg-note">{{ formNote }}</p>
          </template>

          <!-- read-only summary once submitted / response recorded -->
          <template v-else-if="showSummary">
            <div class="cfg-summary" data-config-drawer-summary>
              <div class="cfg-summary__status" :class="'is-' + summaryStatusTone" role="status" aria-live="polite">
                <span class="cfg-summary__dot" aria-hidden="true" />
                <span>{{ summaryStatusText }}</span>
              </div>
              <div v-if="stateAlert" class="cfg-alert" role="alert">{{ stateAlert }}</div>
              <section class="cfg-summary__card">
                <div class="cfg-summary__label">已提交的模板</div>
                <div class="cfg-summary__tpl">
                  <div v-if="summary.templatePreviewUrl" class="cfg-summary__thumb">
                    <img :src="summary.templatePreviewUrl" :alt="summary.templateName + ' 预览图'" loading="lazy" decoding="async" />
                  </div>
                  <div class="cfg-summary__tpl-info">
                    <div class="cfg-summary__tpl-name">
                      <span>{{ summary.templateName }}</span>
                      <span v-if="summary.templateRecommended" class="cfg-tpl__badge cfg-tpl__badge--inline">推荐</span>
                    </div>
                    <div v-if="summary.templateDescription" class="cfg-summary__tpl-desc">{{ summary.templateDescription }}</div>
                  </div>
                </div>
              </section>
              <section v-if="summary.options.length" class="cfg-summary__card">
                <div class="cfg-summary__label">输出规格</div>
                <dl class="cfg-summary__list">
                  <template v-for="row in summary.options" :key="'opt-' + row.name">
                    <dt>{{ row.label }}</dt>
                    <dd :data-summary-option="row.name">{{ row.valueLabel }}</dd>
                  </template>
                </dl>
              </section>
              <section v-if="summary.fields.length" class="cfg-summary__card">
                <div class="cfg-summary__label">配置信息</div>
                <dl class="cfg-summary__list">
                  <template v-for="row in summary.fields" :key="'fld-' + row.name">
                    <dt>{{ row.label }}</dt>
                    <dd :data-summary-field="row.name">{{ row.value }}</dd>
                  </template>
                </dl>
              </section>
              <p v-if="summary.submittedAt" class="cfg-summary__time">提交时间：{{ summary.submittedAt }}</p>
            </div>
          </template>

          <!-- read-only status-only states (failed / expired / cancelled / running / done without response) -->
          <template v-else>
            <div class="cfg-statusonly" role="status">
              <span class="cfg-statusonly__dot" :class="'is-' + summaryStatusTone" aria-hidden="true" />
              <p class="cfg-statusonly__text">{{ readonlyNotice }}</p>
              <p v-if="effectiveState === 'failed' || effectiveState === 'error'" class="cfg-statusonly__sub">如需重新配置，请关闭后发起新的配置。</p>
            </div>
          </template>
        </div>

        <footer class="cfg-foot">
          <template v-if="editable">
            <template v-if="stepIndex === 0">
              <button
                v-if="editMode && canModify"
                type="button"
                class="cfg-btn cfg-btn--ghost"
                data-drawer-cancel-edit
                @click="cancelEditing"
              >取消修改</button>
              <span class="cfg-foot__hint">{{ canGoNext ? '已选择模板，下一步填写配置信息' : '请先选择一个模板' }}</span>
              <button
                type="button"
                class="cfg-btn cfg-btn--primary"
                data-drawer-next
                :disabled="!canGoNext"
                @click="goNext"
              >下一步：{{ configTitle }}</button>
            </template>
            <template v-else>
              <button type="button" class="cfg-btn cfg-btn--ghost" data-drawer-prev :disabled="Boolean(submitting)" @click="goPrev">上一步</button>
              <button
                v-if="editMode && canModify"
                type="button"
                class="cfg-btn cfg-btn--ghost"
                data-drawer-cancel-edit
                :disabled="Boolean(submitting)"
                @click="cancelEditing"
              >取消修改</button>
              <span class="cfg-foot__spacer" />
              <button
                type="button"
                class="cfg-btn cfg-btn--primary"
                data-drawer-submit
                :disabled="Boolean(submitting)"
                :aria-busy="Boolean(submitting)"
                @click="onPrimarySubmit"
              >{{ submitting ? '提交中…' : submitLabel }}</button>
            </template>
          </template>
          <template v-else>
            <template v-if="canModify">
              <span class="cfg-foot__hint">可修改已提交的内容并重新提交</span>
              <span class="cfg-foot__spacer" />
              <button type="button" class="cfg-btn cfg-btn--ghost" data-drawer-close @click="closeDrawer">关闭</button>
              <button type="button" class="cfg-btn cfg-btn--primary" data-drawer-edit @click="startEditing">修改配置</button>
            </template>
            <template v-else>
              <span class="cfg-foot__hint">当前为只读状态</span>
              <button type="button" class="cfg-btn cfg-btn--primary" data-drawer-close @click="closeDrawer">关闭</button>
            </template>
          </template>
        </footer>
      </aside>
    </div>
  </Teleport>
</template>

<style scoped>
/* ---------------------------------------------------------------- layer */
.cfg-layer { position: fixed; inset: 0; z-index: 2400; }
.cfg-overlay { position: absolute; inset: 0; background: rgba(15, 23, 42, 0.46); backdrop-filter: blur(2px); animation: cfg-fade 0.2s ease-out; }
.cfg-drawer {
  position: absolute;
  top: 0;
  right: 0;
  bottom: 0;
  width: min(560px, 100vw);
  max-width: 100vw;
  display: flex;
  flex-direction: column;
  box-sizing: border-box;
  background: var(--m-bg, #fff);
  color: var(--m-text, #111827);
  border-left: 1px solid var(--m-border, #e5e7eb);
  box-shadow: -18px 0 48px rgba(15, 23, 42, 0.22);
  outline: none;
  font-size: 14px;
  line-height: 1.55;
  text-align: left;
  overflow-wrap: anywhere;
  animation: cfg-slide-in 0.24s cubic-bezier(0.2, 0.7, 0.2, 1);
}
@keyframes cfg-slide-in { from { transform: translateX(100%); } to { transform: translateX(0); } }
@keyframes cfg-fade { from { opacity: 0; } to { opacity: 1; } }
@media (prefers-reduced-motion: reduce) { .cfg-drawer, .cfg-overlay { animation: none; } }

/* --------------------------------------------------------------- header */
.cfg-head { flex: none; display: flex; align-items: flex-start; gap: 12px; padding: 20px 22px 14px; border-bottom: 1px solid var(--m-border, #e5e7eb); }
.cfg-head__main { flex: 1; min-width: 0; }
.cfg-head__title { margin: 0; font-size: 18px; font-weight: 700; line-height: 1.4; color: var(--m-text, #111827); }
.cfg-head__subtitle { margin: 4px 0 0; font-size: 13px; line-height: 1.55; color: var(--m-muted, #6b7280); }
.cfg-close { flex: none; width: 32px; height: 32px; display: inline-flex; align-items: center; justify-content: center; padding: 0; border: 1px solid transparent; border-radius: 8px; background: transparent; color: var(--m-muted, #6b7280); cursor: pointer; }
.cfg-close:hover { background: var(--m-bg-soft, #f3f4f6); color: var(--m-text, #111827); }
.cfg-close:focus-visible { outline: 2px solid var(--m-primary, #2563eb); outline-offset: 1px; }

/* ---------------------------------------------------------------- steps */
.cfg-steps { flex: none; display: flex; align-items: center; gap: 8px; padding: 12px 22px; border-bottom: 1px solid var(--m-border, #e5e7eb); }
.cfg-step-tab { display: inline-flex; align-items: center; gap: 8px; padding: 5px 10px; border: 1px solid transparent; border-radius: 999px; background: transparent; color: var(--m-muted, #6b7280); font-family: inherit; font-size: 13px; font-weight: 500; line-height: 1.4; cursor: pointer; }
.cfg-step-tab:disabled { cursor: default; }
.cfg-step-tab.is-current { color: var(--m-primary, #2563eb); background: rgba(37, 99, 235, 0.08); border-color: rgba(37, 99, 235, 0.25); font-weight: 600; }
.cfg-step-tab.is-done { color: var(--m-text, #111827); }
.cfg-step-tab.is-done:hover { background: var(--m-bg-soft, #f3f4f6); }
.cfg-step-tab:focus-visible { outline: 2px solid var(--m-primary, #2563eb); outline-offset: 1px; }
.cfg-step-tab__num { display: inline-flex; align-items: center; justify-content: center; width: 20px; height: 20px; border-radius: 50%; background: var(--m-bg-soft, #f3f4f6); font-size: 12px; font-weight: 700; color: inherit; }
.cfg-step-tab.is-current .cfg-step-tab__num { background: var(--m-primary, #2563eb); color: #fff; }
.cfg-steps__line { flex: 1; min-width: 12px; height: 1px; background: var(--m-border, #e5e7eb); }

/* ----------------------------------------------------------------- body */
.cfg-body { flex: 1 1 auto; min-height: 0; overflow-y: auto; overscroll-behavior: contain; padding: 18px 22px 24px; }
.cfg-intro { margin-bottom: 14px; }
.cfg-intro__title { margin: 0; font-size: 15px; font-weight: 700; line-height: 1.45; color: var(--m-text, #111827); }
.cfg-intro__desc { margin: 4px 0 0; font-size: 13px; line-height: 1.55; color: var(--m-muted, #6b7280); }
.cfg-section-title { margin: 20px 0 10px; font-size: 13px; font-weight: 700; color: var(--m-text, #111827); }
.cfg-empty { padding: 28px 16px; border: 1px dashed var(--m-border, #d1d5db); border-radius: 12px; text-align: center; font-size: 13px; color: var(--m-muted, #6b7280); }

/* ------------------------------------------------------------ templates */
.cfg-tpl-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; }
.cfg-tpl { position: relative; display: flex; flex-direction: column; padding: 0; overflow: hidden; border: 1.5px solid var(--m-border, #e5e7eb); border-radius: 14px; background: var(--m-bg, #fff); color: inherit; font-family: inherit; text-align: left; cursor: pointer; transition: border-color 0.15s ease, box-shadow 0.15s ease, transform 0.15s ease; }
.cfg-tpl:hover { border-color: rgba(37, 99, 235, 0.55); box-shadow: 0 6px 18px rgba(15, 23, 42, 0.08); }
.cfg-tpl:focus-visible { outline: 2px solid var(--m-primary, #2563eb); outline-offset: 2px; }
.cfg-tpl.is-selected { border-color: var(--m-primary, #2563eb); box-shadow: 0 0 0 2px rgba(37, 99, 235, 0.18), 0 8px 22px rgba(37, 99, 235, 0.14); }
.cfg-tpl__preview { position: relative; width: 100%; aspect-ratio: 3 / 4; overflow: hidden; background: var(--m-bg-soft, #f3f4f6); }
.cfg-tpl__img { display: block; width: 100%; height: 100%; object-fit: cover; }
.cfg-tpl__preview-empty { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 6px; height: 100%; font-size: 12px; color: var(--m-muted, #9ca3af); }
.cfg-tpl__badge { position: absolute; top: 10px; left: 10px; padding: 2px 9px; border-radius: 999px; background: rgba(255, 255, 255, 0.92); color: var(--m-primary, #2563eb); font-size: 11px; font-weight: 700; line-height: 1.6; box-shadow: 0 2px 8px rgba(15, 23, 42, 0.12); }
.cfg-tpl__badge.is-recommended { background: linear-gradient(135deg, #f59e0b, #f97316); color: #fff; }
.cfg-tpl__check { position: absolute; top: 10px; right: 10px; display: inline-flex; align-items: center; justify-content: center; width: 24px; height: 24px; border-radius: 50%; background: var(--m-primary, #2563eb); color: #fff; box-shadow: 0 2px 8px rgba(37, 99, 235, 0.35); }
.cfg-tpl__body { display: flex; flex-direction: column; gap: 4px; min-width: 0; padding: 10px 12px 12px; }
.cfg-tpl__name { font-size: 14px; font-weight: 700; line-height: 1.4; color: var(--m-text, #111827); }
.cfg-tpl__desc { font-size: 12px; line-height: 1.55; color: var(--m-muted, #6b7280); }

/* ---------------------------------------------------------------- forms */
.cfg-options { margin-top: 20px; }
.cfg-options__grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 12px; }
.cfg-form { display: flex; flex-direction: column; gap: 14px; }
.cfg-field { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
.cfg-field__label { font-size: 13px; font-weight: 600; line-height: 1.45; color: var(--m-text, #111827); }
.cfg-field__req { margin-left: 3px; color: var(--m-danger, #dc2626); }
.cfg-input { box-sizing: border-box; width: 100%; min-height: 38px; padding: 8px 11px; border: 1px solid var(--m-border, #d1d5db); border-radius: 9px; background: var(--m-bg, #fff); color: var(--m-text, #111827); font-family: inherit; font-size: 14px; line-height: 1.5; outline: none; transition: border-color 0.15s ease, box-shadow 0.15s ease; }
.cfg-input:focus { border-color: var(--m-primary, #2563eb); box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.14); }
.cfg-textarea { resize: vertical; min-height: 88px; }
.cfg-select { cursor: pointer; }
.cfg-input--invalid { border-color: var(--m-danger, #dc2626); }
.cfg-field--checkbox { flex-direction: row; align-items: center; gap: 8px; padding: 10px 12px; border: 1px solid var(--m-border, #e5e7eb); border-radius: 10px; background: var(--m-bg-soft, #f9fafb); }
.cfg-checkbox { flex: none; width: 16px; height: 16px; margin: 0; accent-color: var(--m-primary, #2563eb); }
.cfg-checkbox-label { font-size: 13px; line-height: 1.5; color: var(--m-text, #111827); cursor: pointer; }
.cfg-field__error { margin: 0; font-size: 12px; color: var(--m-danger, #dc2626); }
.cfg-alert { margin-top: 12px; padding: 10px 12px; border: 1px solid rgba(220, 38, 38, 0.28); border-radius: 10px; background: rgba(254, 226, 226, 0.45); color: var(--m-danger, #b91c1c); font-size: 13px; line-height: 1.55; }
.cfg-note { margin: 14px 0 0; font-size: 12px; line-height: 1.55; color: var(--m-muted, #6b7280); }

/* --------------------------------------------------------------- footer */
.cfg-foot { flex: none; display: flex; align-items: center; justify-content: flex-end; gap: 10px; padding: 14px 22px; border-top: 1px solid var(--m-border, #e5e7eb); background: var(--m-bg, #fff); }
.cfg-foot__hint { flex: 1; min-width: 0; font-size: 12px; color: var(--m-muted, #6b7280); }
.cfg-foot__spacer { flex: 1; }
.cfg-btn { display: inline-flex; align-items: center; justify-content: center; min-height: 38px; padding: 8px 16px; border: 1px solid transparent; border-radius: 10px; font-family: inherit; font-size: 14px; font-weight: 600; line-height: 1.4; white-space: nowrap; cursor: pointer; transition: filter 0.15s ease, background 0.15s ease; }
.cfg-btn:focus-visible { outline: 2px solid var(--m-primary, #2563eb); outline-offset: 2px; }
.cfg-btn:disabled { opacity: 0.55; cursor: not-allowed; }
.cfg-btn--primary { background: var(--m-primary, #2563eb); color: #fff; }
.cfg-btn--primary:hover:not(:disabled) { filter: brightness(1.07); }
.cfg-btn--ghost { background: transparent; border-color: var(--m-border, #d1d5db); color: var(--m-text, #111827); }
.cfg-btn--ghost:hover:not(:disabled) { background: var(--m-bg-soft, #f3f4f6); }

/* -------------------------------------------------------------- summary */
.cfg-summary { display: flex; flex-direction: column; gap: 14px; }
.cfg-summary__status { display: flex; align-items: center; gap: 8px; padding: 10px 12px; border-radius: 10px; background: rgba(37, 99, 235, 0.07); color: var(--m-primary, #2563eb); font-size: 13px; font-weight: 600; }
.cfg-summary__status.is-ok { background: rgba(5, 150, 105, 0.08); color: var(--m-success, #059669); }
.cfg-summary__status.is-running { background: rgba(217, 119, 6, 0.1); color: #b45309; }
.cfg-summary__status.is-error { background: rgba(220, 38, 38, 0.08); color: var(--m-danger, #b91c1c); }
.cfg-summary__status.is-muted { background: var(--m-bg-soft, #f3f4f6); color: var(--m-muted, #6b7280); }
.cfg-summary__dot { flex: none; width: 8px; height: 8px; border-radius: 50%; background: currentColor; }
.cfg-summary__status.is-running .cfg-summary__dot { animation: cfg-pulse 1.2s ease-in-out infinite; }
@keyframes cfg-pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.3; } }
@media (prefers-reduced-motion: reduce) { .cfg-summary__status.is-running .cfg-summary__dot { animation: none; } }
.cfg-summary__card { padding: 14px; border: 1px solid var(--m-border, #e5e7eb); border-radius: 12px; background: var(--m-bg, #fff); }
.cfg-summary__label { margin-bottom: 8px; font-size: 12px; font-weight: 700; letter-spacing: 0.02em; color: var(--m-muted, #6b7280); }
.cfg-summary__tpl { display: flex; align-items: flex-start; gap: 12px; }
.cfg-summary__thumb { flex: none; width: 72px; height: 96px; overflow: hidden; border: 1px solid var(--m-border, #e5e7eb); border-radius: 8px; background: var(--m-bg-soft, #f3f4f6); }
.cfg-summary__thumb img { display: block; width: 100%; height: 100%; object-fit: cover; }
.cfg-summary__tpl-info { flex: 1; min-width: 0; }
.cfg-summary__tpl-name { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; font-size: 15px; font-weight: 700; color: var(--m-text, #111827); }
.cfg-summary__tpl-desc { margin-top: 4px; font-size: 12.5px; line-height: 1.6; color: var(--m-muted, #6b7280); }
.cfg-tpl__badge--inline { position: static; box-shadow: none; }
.cfg-summary__list { display: grid; grid-template-columns: minmax(90px, auto) 1fr; gap: 8px 16px; margin: 0; }
.cfg-summary__list dt { font-size: 13px; line-height: 1.6; color: var(--m-muted, #6b7280); }
.cfg-summary__list dd { margin: 0; font-size: 13.5px; font-weight: 500; line-height: 1.6; white-space: pre-wrap; color: var(--m-text, #111827); overflow-wrap: anywhere; }
.cfg-summary__time { margin: 0; font-size: 12px; color: var(--m-muted, #6b7280); }
.cfg-statusonly { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 10px; min-height: 200px; padding: 24px 12px; text-align: center; }
.cfg-statusonly__dot { width: 12px; height: 12px; border-radius: 50%; background: var(--m-muted, #6b7280); }
.cfg-statusonly__dot.is-ok { background: var(--m-success, #059669); }
.cfg-statusonly__dot.is-running { background: #d97706; }
.cfg-statusonly__dot.is-error { background: var(--m-danger, #dc2626); }
.cfg-statusonly__dot.is-info { background: var(--m-primary, #2563eb); }
.cfg-statusonly__text { margin: 0; font-size: 15px; font-weight: 600; color: var(--m-text, #111827); }
.cfg-statusonly__sub { margin: 0; font-size: 13px; color: var(--m-muted, #6b7280); }

@media (max-width: 420px) {
  .cfg-head, .cfg-steps, .cfg-body, .cfg-foot { padding-left: 16px; padding-right: 16px; }
  .cfg-tpl-grid { gap: 10px; }
}
</style>
