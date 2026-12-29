/**
 * Presentation rules for `config-drawer` configuration blocks.
 *
 * The rule is deterministic so the Agent does not have to choose a layout:
 * a small configuration (few fields/options) renders as an inline conversation
 * form; a large one stays a compact card whose primary action opens the right
 * drawer. In both cases the top-right 配置 entry (DrawerTriggerBar) can reopen
 * the live configuration at any time.
 *
 * Pure helpers only — no Vue imports, safe to unit test with Node.
 */

export type ConfigFieldType = 'text' | 'textarea' | 'number' | 'date' | 'select' | 'checkbox'

export interface ConfigOption { value: string; label: string }

export interface ConfigFieldDef {
  name: string
  label: string
  type: ConfigFieldType
  required: boolean
  placeholder: string
  initial: any
  options: ConfigOption[]
}

export interface ConfigTemplateDef {
  id: string
  name: string
  description: string
  recommended: boolean
  badge: string
  previewUrl: string
}

export interface ConfigPresentation {
  inline: boolean
  items: number
  templates: ConfigTemplateDef[]
  optionFields: ConfigFieldDef[]
  formFields: ConfigFieldDef[]
  templateTitle: string
  configTitle: string
  templateDescription: string
  configDescription: string
  submitLabel: string
  followUpPrompt: string
  defaultTemplateId: string
  entryLabel: string
}

/** At most this many configuration items still render inline in the conversation. */
export const CONFIG_INLINE_MAX_ITEMS = 4
export const CONFIG_DEFAULT_FOLLOW_UP = '我已确认配置，请按所选模板和参数继续。'

type AnyRecord = Record<string, any>

function rec(value: unknown): AnyRecord {
  return value && typeof value === 'object' && !Array.isArray(value) ? (value as AnyRecord) : {}
}

function arr(value: unknown): any[] {
  return Array.isArray(value) ? value : []
}

function str(value: unknown, fallback = ''): string {
  if (typeof value === 'string') return value
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  return fallback
}

function safePreviewUrl(raw: unknown): string {
  const value = str(raw).trim()
  if (!value) return ''
  if (/^https?:\/\//i.test(value)) return value
  if (value.startsWith('/') && !value.startsWith('//') && !value.includes('\\')) return value
  return ''
}

function normalizeOptionList(raw: unknown): ConfigOption[] {
  return arr(raw).map((opt, i) => {
    if (opt && typeof opt === 'object') {
      const o = opt as AnyRecord
      const value = o.value !== undefined && o.value !== null
        ? o.value
        : o.default !== undefined && o.default !== null
          ? o.default
          : o.label !== undefined && o.label !== null ? o.label : String(i)
      return { value: str(value), label: str(o.label, str(value)) }
    }
    return { value: str(opt, String(i + 1)), label: str(opt, String(i + 1)) }
  })
}

const FIELD_TYPES: ConfigFieldType[] = ['text', 'textarea', 'number', 'date', 'select', 'checkbox']

function extractFields(raw: unknown, kind: 'form' | 'option'): ConfigFieldDef[] {
  return arr(raw).filter((f) => f && typeof f === 'object' && !Array.isArray(f)).map((rawField, i) => {
    const f = rawField as AnyRecord
    const name = str(f.name).trim() || `${kind === 'form' ? 'field' : 'option'}_${i + 1}`
    const type = FIELD_TYPES.includes(f.type) ? (f.type as ConfigFieldType) : (kind === 'option' ? 'select' : 'text')
    const options = normalizeOptionList(f.options)
    const hasValue = f.value !== undefined && f.value !== null
    const hasDefault = f.default !== undefined && f.default !== null
    let initial: any = hasValue ? f.value : hasDefault ? f.default : ''
    if (type === 'checkbox') initial = initial === true || initial === 'true' || initial === 1 || initial === '1' || initial === 'on'
    else if (!hasValue && !hasDefault && kind === 'option' && options[0]) initial = options[0].value
    return {
      name,
      label: str(f.label).trim() || name,
      type,
      required: f.required === true,
      placeholder: str(f.placeholder),
      initial,
      options,
    }
  })
}

export function assessConfigPresentation(payloadRaw: unknown): ConfigPresentation {
  const payload = rec(payloadRaw)
  const steps = arr(payload.steps).filter((s) => s && typeof s === 'object') as AnyRecord[]
  const templateStep = steps.find((s) => s.kind === 'template-gallery') || steps.find((s) => s.id === 'template') || steps.find((s) => s.kind !== 'form') || {}
  const configStep = steps.find((s) => s.kind === 'form') || steps.find((s) => s.id === 'config') || steps.find((s) => s !== templateStep) || {}
  const templates: ConfigTemplateDef[] = arr(templateStep.items)
    .filter((it) => it && typeof it === 'object')
    .map((rawItem, i) => {
      const it = rawItem as AnyRecord
      const id = str(it.id).trim() || `template-${i + 1}`
      const preview = it.previewUrl !== undefined ? it.previewUrl : (it.preview !== undefined ? it.preview : it.image)
      return {
        id,
        name: str(it.name).trim() || str(it.label).trim() || str(it.title).trim() || id,
        description: str(it.description).trim() || str(it.desc).trim(),
        recommended: it.recommended === true,
        badge: str(it.badge).trim(),
        previewUrl: safePreviewUrl(preview),
      }
    })
  const optionRaw = arr(templateStep.optionFields).length ? arr(templateStep.optionFields) : arr(payload.optionFields)
  const formRaw = arr(configStep.fields).length ? arr(configStep.fields) : arr(payload.fields)
  const optionFields = extractFields(optionRaw, 'option')
  const formFields = extractFields(formRaw, 'form')
  // Multiple templates behave as one more choice the user has to make.
  const items = formFields.length + optionFields.length + (templates.length > 1 ? 1 : 0)
  const recommended = templates.find((t) => t.recommended) || templates[0]
  return {
    inline: items >= 1 && items <= CONFIG_INLINE_MAX_ITEMS,
    items,
    templates,
    optionFields,
    formFields,
    templateTitle: str(templateStep.title).trim() || '选择模板',
    configTitle: str(configStep.title).trim() || '确认配置信息',
    templateDescription: str(templateStep.description).trim(),
    configDescription: str(configStep.description).trim(),
    submitLabel: str(configStep.submitLabel).trim() || str(payload.submitLabel).trim() || '确认',
    followUpPrompt: str(payload.followUpPrompt).trim() || CONFIG_DEFAULT_FOLLOW_UP,
    defaultTemplateId: recommended ? recommended.id : '',
    entryLabel: str(payload.entryLabel).trim() || '配置',
  }
}