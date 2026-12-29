<script setup lang="ts">
/**
 * ItineraryPlanBody — the full `itinerary-plan` content: read-only plan (days /
 * route / navigation / practical info / sources), confirm-or-revise feedback area
 * and the manual 「编辑行程」 editor. Shared by ItineraryPlanDrawer (the drawer panel)
 * and the block-gallery preview; the inline chat entry is the compact reference in
 * ItineraryPlanBlock.vue.
 */
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import type { BlockEnvelope, BlockSubmit } from '../../blocks/types'
import { asArray, asRecord, asString, isHttpUrl, isRecord, makeUid } from './blockForm'

const props = defineProps<{ block: BlockEnvelope; hideTitle?: boolean }>()

const emit = defineEmits<{
  (e: 'submit', payload: BlockSubmit): void
}>()

const payload = computed(() => asRecord(props.block && props.block.payload))
const rawState = computed(() => asString(props.block && props.block.state).trim().toLowerCase())
const metaTitle = computed(() => asString(props.block && props.block.meta && props.block.meta.title).trim())
const metaSubtitle = computed(() => asString(props.block && props.block.meta && props.block.meta.subtitle).trim())

// ---------------- payload-level copy ----------------
const payloadTitle = computed(() => {
  const own = asString(payload.value.title).trim()
  if (own) return own
  return asString(asRecord(payload.value.plan).title).trim()
})
const payloadSubtitle = computed(() => {
  const own = asString(payload.value.subtitle).trim()
  if (own) return own
  return asString(asRecord(payload.value.plan).subtitle).trim()
})
const planSummary = computed(() => asString(asRecord(payload.value.plan).summary).trim())
const templateName = computed(() => asString(payload.value.templateName).trim())
const templateId = computed(() => asString(payload.value.templateId).trim())
const revisionNote = computed(() => asString(payload.value.revisionNote).trim())
/** 抽屉标题已显示 meta.title / meta.subtitle；正文只在 payload 提供了不同文案时再展示。 */
const showPayloadTitle = computed(() => !props.hideTitle && payloadTitle.value !== '' && payloadTitle.value !== metaTitle.value)
const showPayloadSubtitle = computed(() => payloadSubtitle.value !== '' && payloadSubtitle.value !== metaSubtitle.value)

const confirmLabel = computed(() => asString(payload.value.confirmLabel).trim() || '确认行程，生成路书')
const reviseLabel = computed(() => asString(payload.value.reviseLabel).trim() || '按意见修改行程')
const feedbackPlaceholder = computed(() => asString(payload.value.feedbackPlaceholder).trim() || '哪里需要调整？…')
const followUpPrompt = computed(() => asString(payload.value.followUpPrompt).trim() || '我已确认行程规划，请按此计划生成路书。')
const revisePrompt = computed(() => asString(payload.value.revisePrompt).trim() || '我提交了行程规划的修改意见，请按意见调整后重新给出行程规划。')
/**
 * Prompt sent when an already-confirmed plan is edited and confirmed again.
 * It must read as an explicit "regenerate now": otherwise the agent may treat
 * a similar plan as the same version and skip `roadbook_generate`.
 */
const resubmitPrompt = computed(() =>
  asString(payload.value.resubmitPrompt).trim()
  || '我已修改并重新确认行程规划（同一张行程规划块的本次提交，改版内容见 [块提交] 的 values.plan/trip）。请立即调用 roadbook_generate，planBlockId 使用本块，按本次提交的行程重新生成一版路书；这是用户明确的重提交，必须生成新版本，不要再次询问，也不要因为与上一版相似而跳过。',
)

// ---------------- state / response ----------------
const response = computed<Record<string, any> | null>(() => {
  const raw = props.block && props.block.response
  return isRecord(raw) ? raw : null
})
const hasResponse = computed(() => response.value !== null)
const responseActionKey = computed(() => asString(response.value && response.value.actionKey).trim())
const responseFeedback = computed(() => asString(asRecord(response.value && response.value.values).feedback).trim())
const responseValues = computed(() => asRecord(response.value && response.value.values))
const savedPlan = computed(() => asRecord(responseValues.value.plan))
const savedTrip = computed(() => asRecord(responseValues.value.trip))
/** 只有 pending（或空 state 且没有 response）才可交互；其它状态默认只读。 */
const isInteractive = computed(() => (rawState.value === '' || rawState.value === 'pending') && !hasResponse.value)
/**
 * A confirmed itinerary can be reopened for editing: the user adjusts days /
 * trip fields and confirms again to regenerate the roadbook. Revise feedback
 * cards and expired/cancelled cards stay read-only.
 */
const canReedit = computed(() =>
  hasResponse.value
  && responseActionKey.value === 'confirm'
  && !['expired', 'cancelled'].includes(rawState.value),
)
const canModify = computed(() => isInteractive.value || canReedit.value)

type ReceiptTone = 'info' | 'positive' | 'warning' | 'critical' | 'neutral'
interface PlanReceipt {
  text: string
  feedback: string
  tone: ReceiptTone
  icon: string
}

const receipt = computed<PlanReceipt>(() => {
  const state = rawState.value
  const key = responseActionKey.value
  const feedback = responseFeedback.value
  if (state === 'failed') {
    if (key === 'confirm') return { text: '已确认行程，但路书生成失败，请稍后重试', feedback: '', tone: 'critical', icon: '⚠️' }
    return { text: '行程规划生成失败，请让 Agent 重新生成', feedback: '', tone: 'critical', icon: '⚠️' }
  }
  if (state === 'expired') return { text: '该行程规划已失效，请让 Agent 重新生成', feedback: '', tone: 'warning', icon: '⌛' }
  if (state === 'cancelled') return { text: '该行程规划已取消，请让 Agent 重新生成', feedback: '', tone: 'neutral', icon: 'ℹ️' }
  if (key === 'revise') {
    if (state === 'done') return { text: '已完成 · 已按修改意见调整行程', feedback, tone: 'positive', icon: '✅' }
    return { text: '已提交修改意见 · 调整后的行程规划见后续新卡片', feedback, tone: 'info', icon: '⏳' }
  }
  if (key === 'confirm') {
    if (state === 'done') return { text: '已完成', feedback: '', tone: 'positive', icon: '✅' }
    return { text: '已确认行程 · 路书生成结果见下方卡片', feedback: '', tone: 'positive', icon: '✅' }
  }
  if (state === 'done') return { text: '已完成', feedback: '', tone: 'positive', icon: '✅' }
  if (state === 'running') return { text: 'Agent 正在处理行程规划…', feedback: '', tone: 'info', icon: '⏳' }
  if (state === 'submitted') return { text: '已提交，等待 Agent 处理…', feedback: '', tone: 'info', icon: '⏳' }
  return { text: '当前为只读状态，如需调整请让 Agent 重新生成', feedback: '', tone: 'neutral', icon: 'ℹ️' }
})

// ---------------- trip overview chips ----------------
function textList(value: unknown): string[] {
  if (typeof value === 'string') {
    return value.split(/[,，、;；]/).map((item) => item.trim()).filter((item) => item !== '')
  }
  return asArray(value).map((item) => asString(item).trim()).filter((item) => item !== '')
}

const trip = computed(() => {
  if (Object.keys(savedTrip.value).length) return savedTrip.value
  const fromPayload = asRecord(payload.value.trip)
  return Object.keys(fromPayload).length ? fromPayload : asRecord(asRecord(payload.value.plan).trip)
})
const tripNotes = computed(() => asString(trip.value.notes).trim())
interface TripChip { key: string; label: string; value: string }
const tripChips = computed<TripChip[]>(() => {
  const t = trip.value
  const chips: TripChip[] = []
  const add = (key: string, label: string, value: string): void => {
    const text = value.trim()
    if (text) chips.push({ key, label, value: text })
  }
  add('destination', '目的地', asString(t.destination))
  const dateRangeText = asString(t.dateRange).trim()
    || [asString(t.startDate).trim(), asString(t.endDate).trim()].filter(Boolean).join(' – ')
  add('dateRange', '日期', dateRangeText)
  const daysRaw = t.days
  const daysNum = typeof daysRaw === 'number' ? daysRaw : Number(asString(daysRaw).trim())
  if (Number.isFinite(daysNum) && daysNum > 0) add('days', '天数', `${daysNum} 天`)
  else add('days', '天数', asString(daysRaw))
  const travelersRaw = t.travelers
  if (typeof travelersRaw === 'number' && Number.isFinite(travelersRaw)) add('travelers', '同行', `${travelersRaw} 人`)
  else add('travelers', '同行', asString(travelersRaw))
  add('budget', '预算', asString(t.budget))
  add('pace', '节奏', asString(t.pace))
  add('transport', '交通', asString(t.transport))
  add('interests', '兴趣', textList(t.interests).join('、'))
  return chips
})

// ---------------- plan / days ----------------
const plan = computed<Record<string, any> | null>(() => {
  if (Object.keys(savedPlan.value).length && Array.isArray(savedPlan.value.days)) return savedPlan.value
  const raw = payload.value.plan
  return isRecord(raw) ? raw : null
})

const ITEM_KINDS: Record<string, { icon: string; label: string }> = {
  traffic: { icon: '🚄', label: '交通' },
  spot: { icon: '📍', label: '景点' },
  food: { icon: '🍜', label: '美食' },
  stay: { icon: '🏨', label: '住宿' },
  show: { icon: '🎭', label: '演出' },
  tip: { icon: '💡', label: '贴士' },
  other: { icon: '›', label: '其他' },
}

interface PlanItemView { time: string; title: string; detail: string; kind: string; icon: string; kindLabel: string }
interface PlanDayView { key: string; day: number; date: string; city: string; title: string; theme: string; tip: string; items: PlanItemView[] }

function normalizeDayNumber(raw: unknown, fallback: number): number {
  if (typeof raw === 'number' && Number.isFinite(raw) && raw > 0) return Math.floor(raw)
  const parsed = Number(asString(raw).trim())
  return Number.isFinite(parsed) && parsed > 0 ? Math.floor(parsed) : fallback
}

function normalizePlanDay(raw: Record<string, any>, index: number): PlanDayView {
  const day = normalizeDayNumber(raw.day, index + 1)
  const items: PlanItemView[] = []
  for (const itemRaw of asArray(raw.items)) {
    if (!isRecord(itemRaw)) continue
    const time = asString(itemRaw.time).trim()
    // Older roadbook prompts wrote { name, note } for schedule items; newer
    // ones write { title, detail }. Read both shapes so nothing is dropped.
    const title = (asString(itemRaw.title).trim() || asString(itemRaw.name).trim())
    const detail = (asString(itemRaw.detail).trim() || asString(itemRaw.note).trim() || asString(itemRaw.description).trim())
    if (!time && !title && !detail) continue
    const rawKind = asString(itemRaw.kind).trim().toLowerCase()
    const kindMeta = ITEM_KINDS[rawKind] || ITEM_KINDS.other
    items.push({
      time,
      title: title || detail,
      detail: title ? detail : '',
      kind: ITEM_KINDS[rawKind] ? rawKind : 'other',
      icon: kindMeta.icon,
      kindLabel: kindMeta.label,
    })
  }
  const rawTitle = asString(raw.title).trim().replace(/^day\s*\d+\s*[·:：\-—]?\s*/i, '').trim()
  const rawTheme = asString(raw.theme).trim()
  const title = rawTitle || rawTheme
  return {
    key: `${day}-${index}`,
    day,
    date: asString(raw.date).trim(),
    city: asString(raw.city).trim(),
    title,
    // Keep the theme as a secondary line only when a distinct title exists.
    theme: rawTitle ? (rawTheme && rawTheme !== rawTitle ? rawTheme : '') : '',
    tip: asString(raw.tip).trim(),
    items,
  }
}

const days = computed<PlanDayView[]>(() => {
  if (!plan.value) return []
  return asArray(plan.value.days).filter(isRecord).map((raw, i) => normalizePlanDay(raw, i))
})

// ---------------- route / navigation ----------------
interface RouteNodeView { name: string; days: string; note: string }
const routeNodes = computed<RouteNodeView[]>(() => {
  if (!plan.value) return []
  return asArray(plan.value.route)
    .filter(isRecord)
    .map((raw) => ({
      name: asString(raw.name).trim(),
      days: asString(raw.days).trim(),
      note: asString(raw.note).trim(),
    }))
    .filter((node) => node.name !== '')
})

interface NavLegView { from: string; to: string; mode: string; duration: string; distance: string; tip: string }
const navLegs = computed<NavLegView[]>(() => {
  if (!plan.value) return []
  const normalize = (value: unknown): NavLegView[] => asArray(value)
    .filter(isRecord)
    .map((raw) => ({
      from: asString(raw.from).trim(),
      to: asString(raw.to).trim(),
      mode: asString(raw.mode).trim(),
      duration: asString(raw.duration).trim(),
      distance: asString(raw.distance).trim(),
      tip: (asString(raw.tip).trim() || asString(raw.note).trim() || asString(raw.description).trim()),
    }))
    .filter((leg) => leg.from !== '' || leg.to !== '')
  const topLevel = normalize(plan.value.navigation)
  if (topLevel.length) return topLevel
  // Older plans attach each leg to its day (days[].navigation) instead of
  // plan.navigation; collect them so the drawer still shows transport details.
  return asArray(plan.value.days).filter(isRecord).flatMap((day) => normalize(day.navigation))
})

// ---------------- practical info ----------------
const practical = computed(() => asRecord(plan.value && plan.value.practical))
const weather = computed(() => asString(practical.value.weather).trim())
const budgetNote = computed(() => asString(practical.value.budgetNote).trim())
interface BudgetRowView { item: string; amount: string; note: string }
const budgetRows = computed<BudgetRowView[]>(() =>
  asArray(practical.value.budget)
    .filter(isRecord)
    .map((raw) => ({
      item: asString(raw.item).trim(),
      amount: asString(raw.amount).trim(),
      note: asString(raw.note).trim(),
    }))
    .filter((row) => row.item !== '' || row.amount !== '' || row.note !== ''),
)
interface PracticalList { key: string; title: string; items: string[] }
const practicalLists = computed<PracticalList[]>(() => {
  const defs: Array<{ key: string; title: string }> = [
    { key: 'tips', title: '实用贴士' },
    { key: 'packing', title: '行前打包' },
    { key: 'booking', title: '预订提醒' },
  ]
  const out: PracticalList[] = []
  for (const def of defs) {
    const items = textList(practical.value[def.key])
    if (items.length) out.push({ key: def.key, title: def.title, items })
  }
  return out
})
const hasPractical = computed(() =>
  weather.value !== '' || budgetRows.value.length > 0 || budgetNote.value !== '' || practicalLists.value.length > 0,
)

// ---------------- sources ----------------
interface SourceView { title: string; url: string; linkable: boolean }
const sources = computed<SourceView[]>(() => {
  if (!plan.value) return []
  const out: SourceView[] = []
  for (const raw of asArray(plan.value.sources)) {
    if (!isRecord(raw)) continue
    const title = asString(raw.title).trim()
    const url = asString(raw.url).trim()
    const linkable = isHttpUrl(url)
    const label = title || (linkable ? url : '')
    if (!label) continue
    out.push({ title: label, url: linkable ? url : '', linkable })
  }
  return out
})

// ---------------- interaction ----------------
const feedback = ref('')
const error = ref('')
const feedbackId = makeUid('plan-feedback', props.block && props.block.id)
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

// ---------------- manual edit mode ----------------
// The user can hand-edit the plan data (title / trip overview / daily items)
// while the block is still pending. Saving emits a normal `confirm` submit whose
// values carry the full edited plan (plus trip) so roadbook_generate uses the
// user's numbers. Fields the editor does not expose (route / navigation /
// practical / sources / any extra keys on trip, days or items) are deep-copied
// from the original payload and preserved verbatim.
interface PlanDraftItem { time: string; title: string; detail: string; kind: string; origin?: Record<string, any> }
interface PlanDraftDay { date: string; city: string; theme: string; tip: string; items: PlanDraftItem[]; origin?: Record<string, any> }
interface PlanDraftTrip { destination: string; dateRange: string; days: string; travelers: string; budget: string; pace: string; transport: string; interests: string }
interface PlanDraft { hasTitle: boolean; title: string; trip: PlanDraftTrip; days: PlanDraftDay[] }

const ITEM_KIND_OPTIONS = Object.keys(ITEM_KINDS)
const TRIP_SELECT_OPTIONS: Record<'budget' | 'pace' | 'transport', string[]> = {
  budget: ['经济', '舒适', '品质', '待定'],
  pace: ['轻松', '适中', '紧凑', '待定'],
  transport: ['高铁', '飞机', '自驾', '包车', '公共交通', '待定'],
}

function isItemKind(value: string): boolean {
  return Object.prototype.hasOwnProperty.call(ITEM_KINDS, value)
}

function cloneJson<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

function normalizeDraftKind(raw: unknown): string {
  const kind = asString(raw).trim().toLowerCase()
  return isItemKind(kind) ? kind : 'other'
}

function newDraftItem(): PlanDraftItem {
  return { time: '', title: '', detail: '', kind: 'other' }
}

/** Build a fresh editable draft from the CURRENT payload (re-entering edit never reuses an old draft). */
function buildDraftFromPayload(): PlanDraft {
  // Reopening a confirmed plan starts from what the user submitted last time
  // (response.values.plan / trip), not from the agent's original payload.
  const planRaw = asRecord(plan.value)
  const tripRaw = asRecord(trip.value)
  const draftDays: PlanDraftDay[] = asArray(planRaw.days).filter(isRecord).map((rawDay) => {
    const items: PlanDraftItem[] = []
    for (const rawItem of asArray(rawDay.items)) {
      if (!isRecord(rawItem)) continue
      const time = asString(rawItem.time)
      const title = asString(rawItem.title) || asString(rawItem.name)
      const detail = asString(rawItem.detail) || asString(rawItem.note)
      // Mirror the read-only view: completely empty placeholder rows are not shown and not editable.
      if (!time.trim() && !title.trim() && !detail.trim()) continue
      items.push({
        time,
        title,
        detail,
        kind: normalizeDraftKind(rawItem.kind),
        origin: cloneJson(rawItem),
      })
    }
    return {
      date: asString(rawDay.date),
      city: asString(rawDay.city),
      theme: asString(rawDay.theme) || asString(rawDay.title).replace(/^day\s*\d+\s*[·:：\-—]?\s*/i, '').trim(),
      tip: asString(rawDay.tip),
      items,
      origin: cloneJson(rawDay),
    }
  })
  const rawDays = tripRaw.days
  const daysText = typeof rawDays === 'number' && Number.isFinite(rawDays) ? String(rawDays) : asString(rawDays).trim()
  // 真实路书规划卡把标题放在 payload.plan.title；顶部 payload.title 可能不存在。
  // 两者任一有值就允许在编辑器里修改标题。
  const rawTitle = asString(savedPlan.value.title) || asString(payload.value.title)
  const planTitle = asString(planRaw.title)
  const hasTitle = (Object.prototype.hasOwnProperty.call(payload.value, 'title')
      && payload.value.title !== null
      && payload.value.title !== undefined)
    || planTitle.trim() !== ''
  return {
    hasTitle,
    title: rawTitle || planTitle,
    trip: {
      destination: asString(tripRaw.destination),
      dateRange: asString(tripRaw.dateRange),
      days: daysText || String(draftDays.length || ''),
      travelers: asString(tripRaw.travelers),
      budget: asString(tripRaw.budget).trim(),
      pace: asString(tripRaw.pace).trim(),
      transport: asString(tripRaw.transport).trim(),
      interests: textList(tripRaw.interests).join('，'),
    },
    days: draftDays,
  }
}

/** Base choices for a trip select, plus the original value when it is not in the list (kept selectable). */
function draftSelectOptions(field: 'budget' | 'pace' | 'transport'): string[] {
  const out: string[] = ['', ...TRIP_SELECT_OPTIONS[field]]
  const fromPlan = asRecord(plan.value && plan.value.trip)
  const original = asString(trip.value[field]).trim() || asString(fromPlan[field]).trim()
  const current = draft.value ? asString(draft.value.trip[field]).trim() : ''
  for (const extra of [original, current]) {
    if (extra && !out.includes(extra)) out.push(extra)
  }
  return out
}
const budgetOptions = computed(() => draftSelectOptions('budget'))
const paceOptions = computed(() => draftSelectOptions('pace'))
const transportOptions = computed(() => draftSelectOptions('transport'))
function optionLabel(value: string): string {
  return value === '' ? '未设置' : value
}

const editing = ref(false)
const draft = ref<PlanDraft | null>(null)
const editError = ref('')
const editErrorId = `${feedbackId}-edit-error`
const isEditing = computed(() => editing.value && canModify.value && draft.value !== null)

function editFieldId(field: string): string { return `${feedbackId}-edit-${field}` }
function editDayFieldId(dayIndex: number, field: string): string { return `${feedbackId}-edit-day-${dayIndex}-${field}` }
function editItemFieldId(dayIndex: number, itemIndex: number, field: string): string { return `${feedbackId}-edit-item-${dayIndex}-${itemIndex}-${field}` }

function clearEditState(): void {
  editing.value = false
  draft.value = null
  editError.value = ''
}

function onEditInput(): void {
  if (editError.value) editError.value = ''
}

function startEdit(): void {
  if (!canModify.value) return
  draft.value = buildDraftFromPayload()
  editError.value = ''
  editing.value = true
}

function cancelEdit(): void {
  clearEditState()
}

function addDay(): void {
  const d = draft.value
  if (!d) return
  d.days.push({ date: '', city: '', theme: '', tip: '', items: [newDraftItem()] })
  d.trip.days = String(d.days.length)
  onEditInput()
}

function removeDay(dayIndex: number): void {
  const d = draft.value
  if (!d || dayIndex < 0 || dayIndex >= d.days.length) return
  d.days.splice(dayIndex, 1)
  d.trip.days = String(d.days.length)
  onEditInput()
}

function addItem(dayIndex: number): void {
  const d = draft.value
  const day = d && d.days[dayIndex]
  if (!day) return
  day.items.push(newDraftItem())
  onEditInput()
}

function removeItem(dayIndex: number, itemIndex: number): void {
  const d = draft.value
  const day = d && d.days[dayIndex]
  if (!day || itemIndex < 0 || itemIndex >= day.items.length) return
  day.items.splice(itemIndex, 1)
  onEditInput()
}

/** Validate + rebuild the edited plan, preserving every non-edited field from the original payload. */
function buildEditedValues(): { plan: Record<string, any>; trip: Record<string, any> } | null {
  const d = draft.value
  if (!d) return null
  if (d.days.length < 1) {
    editError.value = '请至少保留一天的行程'
    return null
  }
  for (let di = 0; di < d.days.length; di++) {
    const day = d.days[di]
    if (day.items.length < 1) {
      editError.value = `第 ${di + 1} 天至少需要一条行程，请添加或恢复条目`
      return null
    }
    for (let ii = 0; ii < day.items.length; ii++) {
      const item = day.items[ii]
      if (!isItemKind(item.kind)) {
        editError.value = `第 ${di + 1} 天第 ${ii + 1} 条行程的类型无效，请重新选择`
        return null
      }
      if (!item.title.trim()) {
        editError.value = `第 ${di + 1} 天第 ${ii + 1} 条行程缺少标题`
        return null
      }
    }
  }

  const planRaw = asRecord(plan.value)
  const tripRaw = asRecord(trip.value)

  const editedDays = d.days.map((day, di) => {
    const dayBase = isRecord(day.origin) ? cloneJson(day.origin) : {}
    const items = day.items.map((item) => {
      const itemBase = isRecord(item.origin) ? cloneJson(item.origin) : {}
      return {
        ...itemBase,
        time: item.time.trim().slice(0, 20),
        kind: item.kind,
        title: item.title.trim().slice(0, 100),
        detail: item.detail.trim().slice(0, 600),
      }
    })
    return {
      ...dayBase,
      day: di + 1,
      date: day.date.trim().slice(0, 40),
      city: day.city.trim().slice(0, 40),
      theme: day.theme.trim().slice(0, 80),
      tip: day.tip.trim().slice(0, 400),
      items,
    }
  })

  const parsedDays = Number(d.trip.days.trim())
  const tripDays = Number.isFinite(parsedDays) && parsedDays >= 1
    ? Math.floor(parsedDays)
    : editedDays.length

  const editedTrip: Record<string, any> = {
    ...cloneJson(tripRaw),
    destination: d.trip.destination.trim(),
    dateRange: d.trip.dateRange.trim(),
    days: tripDays,
    travelers: d.trip.travelers.trim(),
    budget: d.trip.budget.trim(),
    pace: d.trip.pace.trim(),
    transport: d.trip.transport.trim(),
    interests: d.trip.interests.split(/[,，、]/).map((entry) => entry.trim()).filter((entry) => entry !== ''),
  }

  // Deep copy of the ORIGINAL plan: only the edited keys (title / days, and an
  // existing plan.trip when the original plan carried one) are overwritten;
  // route / navigation / practical / sources / any extra keys stay verbatim.
  const editedPlan: Record<string, any> = {
    ...cloneJson(planRaw),
    days: editedDays,
  }
  if (isRecord(planRaw.trip)) editedPlan.trip = editedTrip
  if (d.hasTitle) editedPlan.title = d.title.trim().slice(0, 100)

  return { plan: editedPlan, trip: editedTrip }
}

function onSaveEdit(): void {
  if (!editing.value || !canModify.value) return
  const built = buildEditedValues()
  if (!built) return
  editError.value = ''
  clearEditState()
  emit('submit', {
    actionKey: 'confirm',
    values: { decision: 'confirm', plan: built.plan, trip: built.trip },
    prompt: canReedit.value ? resubmitPrompt.value : followUpPrompt.value,
  })
}

// A transition to a state that can no longer be edited always leaves edit mode.
watch(canModify, (can) => {
  if (!can && editing.value) clearEditState()
})
</script>

<template>
  <div class="plan" data-block-type="itinerary-plan" data-itinerary-plan-body data-itinerary-plan>
      <!-- 只读回执 / 状态提示 -->
      <div
        v-if="!isInteractive"
        class="plan-receipt"
        :class="'plan-receipt--' + receipt.tone"
        data-plan-submitted
        role="status"
        aria-live="polite"
      >
        <span class="plan-receipt__icon" aria-hidden="true">{{ receipt.icon }}</span>
        <div class="plan-receipt__body">
          <p class="plan-receipt__text">{{ receipt.text }}</p>
          <p v-if="receipt.feedback" class="plan-receipt__feedback">
            <span class="plan-receipt__feedback-label">修改意见</span>
            <span class="plan-receipt__feedback-text">{{ receipt.feedback }}</span>
          </p>
        </div>
      </div>

      <!-- 按意见调整后的淡色 banner -->
      <div v-if="revisionNote" class="plan-revision-note" data-plan-revision-note>
        <span class="plan-revision-note__label">已按你的意见调整：</span>
        <span class="plan-revision-note__text">{{ revisionNote }}</span>
      </div>

      <!-- 手动编辑模式：仅 pending / 空 state 且无 response 时可进入；替换正文为表单 -->
      <div v-if="isEditing && draft" class="plan-edit" data-plan-editor>
        <div class="plan-edit__head">
          <h4 class="plan-edit__title">编辑行程</h4>
          <p class="plan-edit__hint">直接修改下面的行程内容，保存后将按修改后的行程生成路书；路线、导航、预算与贴士等其它信息保持不变。</p>
        </div>
        <p v-if="editError" :id="editErrorId" class="plan-edit__error" data-plan-error role="alert">{{ editError }}</p>

        <section class="plan-edit__section">
          <h5 class="plan-edit__section-title">基本信息</h5>
          <div v-if="draft.hasTitle" class="plan-edit__field">
            <label class="plan-edit__label" :for="editFieldId('title')">标题</label>
            <input
              :id="editFieldId('title')"
              v-model="draft.title"
              class="plan-edit__input"
              type="text"
              maxlength="100"
              autocomplete="off"
              name="title"
              data-plan-edit-field="title"
              @input="onEditInput"
            />
          </div>
          <div class="plan-edit__grid">
            <div class="plan-edit__field">
              <label class="plan-edit__label" :for="editFieldId('destination')">目的地</label>
              <input :id="editFieldId('destination')" v-model="draft.trip.destination" class="plan-edit__input" type="text" autocomplete="off" name="destination" data-plan-edit-field="destination" @input="onEditInput" />
            </div>
            <div class="plan-edit__field">
              <label class="plan-edit__label" :for="editFieldId('dateRange')">日期</label>
              <input :id="editFieldId('dateRange')" v-model="draft.trip.dateRange" class="plan-edit__input" type="text" autocomplete="off" name="dateRange" data-plan-edit-field="dateRange" @input="onEditInput" />
            </div>
            <div class="plan-edit__field">
              <label class="plan-edit__label" :for="editFieldId('days')">天数</label>
              <input :id="editFieldId('days')" v-model="draft.trip.days" class="plan-edit__input" type="number" min="1" step="1" inputmode="numeric" name="days" data-plan-edit-field="days" @input="onEditInput" />
            </div>
            <div class="plan-edit__field">
              <label class="plan-edit__label" :for="editFieldId('travelers')">同行</label>
              <input :id="editFieldId('travelers')" v-model="draft.trip.travelers" class="plan-edit__input" type="text" autocomplete="off" name="travelers" data-plan-edit-field="travelers" @input="onEditInput" />
            </div>
            <div class="plan-edit__field">
              <label class="plan-edit__label" :for="editFieldId('budget')">预算</label>
              <select :id="editFieldId('budget')" v-model="draft.trip.budget" class="plan-edit__input plan-edit__select" name="budget" data-plan-edit-field="budget" @change="onEditInput">
                <option v-for="opt in budgetOptions" :key="opt" :value="opt">{{ optionLabel(opt) }}</option>
              </select>
            </div>
            <div class="plan-edit__field">
              <label class="plan-edit__label" :for="editFieldId('pace')">节奏</label>
              <select :id="editFieldId('pace')" v-model="draft.trip.pace" class="plan-edit__input plan-edit__select" name="pace" data-plan-edit-field="pace" @change="onEditInput">
                <option v-for="opt in paceOptions" :key="opt" :value="opt">{{ optionLabel(opt) }}</option>
              </select>
            </div>
            <div class="plan-edit__field">
              <label class="plan-edit__label" :for="editFieldId('transport')">交通</label>
              <select :id="editFieldId('transport')" v-model="draft.trip.transport" class="plan-edit__input plan-edit__select" name="transport" data-plan-edit-field="transport" @change="onEditInput">
                <option v-for="opt in transportOptions" :key="opt" :value="opt">{{ optionLabel(opt) }}</option>
              </select>
            </div>
            <div class="plan-edit__field plan-edit__field--wide">
              <label class="plan-edit__label" :for="editFieldId('interests')">兴趣（用逗号分隔）</label>
              <input :id="editFieldId('interests')" v-model="draft.trip.interests" class="plan-edit__input" type="text" autocomplete="off" placeholder="如：美食，摄影，徒步" name="interests" data-plan-edit-field="interests" @input="onEditInput" />
            </div>
          </div>
          <p class="plan-edit__note">天数会在增删每日行程时自动同步。</p>
        </section>

        <section class="plan-edit__section">
          <h5 class="plan-edit__section-title">每日行程</h5>
          <div class="plan-edit-days">
            <article v-for="(day, di) in draft.days" :key="di" class="plan-edit-day" :data-plan-edit-day="di">
              <header class="plan-edit-day__head">
                <span class="plan-edit-day__num">第 {{ di + 1 }} 天</span>
                <button type="button" class="plan-btn plan-btn--sm plan-btn--danger" data-plan-edit-remove-day @click="removeDay(di)">删除这一天</button>
              </header>
              <div class="plan-edit__grid">
                <div class="plan-edit__field">
                  <label class="plan-edit__label" :for="editDayFieldId(di, 'date')">日期</label>
                  <input :id="editDayFieldId(di, 'date')" v-model="day.date" class="plan-edit__input" type="text" maxlength="40" autocomplete="off" name="date" data-plan-edit-day-field="date" @input="onEditInput" />
                </div>
                <div class="plan-edit__field">
                  <label class="plan-edit__label" :for="editDayFieldId(di, 'city')">城市</label>
                  <input :id="editDayFieldId(di, 'city')" v-model="day.city" class="plan-edit__input" type="text" maxlength="40" autocomplete="off" name="city" data-plan-edit-day-field="city" @input="onEditInput" />
                </div>
                <div class="plan-edit__field plan-edit__field--wide">
                  <label class="plan-edit__label" :for="editDayFieldId(di, 'theme')">主题</label>
                  <input :id="editDayFieldId(di, 'theme')" v-model="day.theme" class="plan-edit__input" type="text" maxlength="80" autocomplete="off" name="theme" data-plan-edit-day-field="theme" @input="onEditInput" />
                </div>
                <div class="plan-edit__field plan-edit__field--wide">
                  <label class="plan-edit__label" :for="editDayFieldId(di, 'tip')">当日贴士</label>
                  <textarea :id="editDayFieldId(di, 'tip')" v-model="day.tip" class="plan-edit__input plan-edit__textarea" rows="2" maxlength="400" name="tip" data-plan-edit-tip @input="onEditInput"></textarea>
                </div>
              </div>
              <div class="plan-edit-items">
                <div v-for="(item, ii) in day.items" :key="ii" class="plan-edit-item" data-plan-edit-item>
                  <div class="plan-edit-item__head">
                    <span class="plan-edit-item__num">第 {{ ii + 1 }} 条</span>
                    <button type="button" class="plan-btn plan-btn--sm plan-btn--danger" data-plan-edit-remove-item @click="removeItem(di, ii)">删除</button>
                  </div>
                  <div class="plan-edit__grid">
                    <div class="plan-edit__field">
                      <label class="plan-edit__label" :for="editItemFieldId(di, ii, 'time')">时间</label>
                      <input :id="editItemFieldId(di, ii, 'time')" v-model="item.time" class="plan-edit__input" type="text" maxlength="20" autocomplete="off" placeholder="如：09:00" name="time" data-plan-edit-item-field="time" @input="onEditInput" />
                    </div>
                    <div class="plan-edit__field">
                      <label class="plan-edit__label" :for="editItemFieldId(di, ii, 'kind')">类型</label>
                      <select :id="editItemFieldId(di, ii, 'kind')" v-model="item.kind" class="plan-edit__input plan-edit__select" name="kind" data-plan-edit-item-kind @change="onEditInput">
                        <option v-for="kindKey in ITEM_KIND_OPTIONS" :key="kindKey" :value="kindKey">{{ ITEM_KINDS[kindKey].label }}</option>
                      </select>
                    </div>
                    <div class="plan-edit__field plan-edit__field--wide">
                      <label class="plan-edit__label" :for="editItemFieldId(di, ii, 'title')">标题</label>
                      <input :id="editItemFieldId(di, ii, 'title')" v-model="item.title" class="plan-edit__input" type="text" maxlength="100" autocomplete="off" name="title" data-plan-edit-item-field="title" @input="onEditInput" />
                    </div>
                    <div class="plan-edit__field plan-edit__field--wide">
                      <label class="plan-edit__label" :for="editItemFieldId(di, ii, 'detail')">说明</label>
                      <textarea :id="editItemFieldId(di, ii, 'detail')" v-model="item.detail" class="plan-edit__input plan-edit__textarea" rows="2" maxlength="600" name="detail" data-plan-edit-item-field="detail" @input="onEditInput"></textarea>
                    </div>
                  </div>
                </div>
              </div>
              <button type="button" class="plan-btn plan-btn--dashed" data-plan-edit-add-item @click="addItem(di)">＋ 添加一条</button>
            </article>
          </div>
          <button type="button" class="plan-btn plan-btn--dashed" data-plan-edit-add-day @click="addDay">＋ 添加一天</button>
        </section>

        <div class="plan-edit__actions">
          <button type="button" class="plan-btn" data-plan-edit-cancel @click="cancelEdit">取消</button>
          <button type="button" class="plan-btn plan-btn--primary" data-plan-edit-save @click="onSaveEdit">保存修改并确认生成路书</button>
        </div>
      </div>
      <template v-else>
      <header v-if="showPayloadTitle || showPayloadSubtitle || templateName" class="plan__intro">
        <h3 v-if="showPayloadTitle" class="plan__title">{{ payloadTitle }}</h3>
        <p v-if="showPayloadSubtitle" class="plan__subtitle">{{ payloadSubtitle }}</p>
        <span
          v-if="templateName"
          class="plan__template"
          :title="templateId ? '模板 ID：' + templateId : undefined"
        >模板：{{ templateName }}</span>
      </header>
      <p v-if="planSummary" class="plan__summary" data-plan-summary>{{ planSummary }}</p>
      <p v-if="tripNotes" class="plan__notes" data-plan-notes>
        <span class="plan__notes-label">出行说明</span>
        <span class="plan__notes-text">{{ tripNotes }}</span>
      </p>

      <ul v-if="tripChips.length" class="plan-trip" aria-label="行程概览">
        <li
          v-for="chip in tripChips"
          :key="chip.key"
          class="plan-trip__chip"
          :data-trip-chip="chip.key"
        >
          <span class="plan-trip__label">{{ chip.label }}</span>
          <span class="plan-trip__value">{{ chip.value }}</span>
        </li>
      </ul>

      <template v-if="plan">
        <section class="plan-section">
          <h4 class="plan-section__title">每日行程</h4>
          <div v-if="days.length" class="plan-days">
            <article
              v-for="day in days"
              :key="day.key"
              class="plan-day"
              :data-plan-day="day.day"
            >
              <header class="plan-day__head">
                <span class="plan-day__num">第 {{ day.day }} 天</span>
                <span v-if="day.date" class="plan-day__date">{{ day.date }}</span>
                <span v-if="day.city" class="plan-day__city">{{ day.city }}</span>
              </header>
              <p v-if="day.title" class="plan-day__theme">{{ day.title }}</p>
              <p v-if="day.theme" class="plan-day__subtheme" data-plan-day-theme>{{ day.theme }}</p>
              <ol v-if="day.items.length" class="plan-items">
                <li
                  v-for="(item, ii) in day.items"
                  :key="ii"
                  class="plan-item"
                  data-plan-item
                  :data-plan-kind="item.kind"
                >
                  <span class="plan-item__icon" aria-hidden="true">{{ item.icon }}</span>
                  <div class="plan-item__body">
                    <div class="plan-item__head">
                      <span v-if="item.time" class="plan-item__time">{{ item.time }}</span>
                      <span class="plan-item__kind">{{ item.kindLabel }}</span>
                      <span class="plan-item__title">{{ item.title }}</span>
                    </div>
                    <p v-if="item.detail" class="plan-item__detail">{{ item.detail }}</p>
                  </div>
                </li>
              </ol>
              <p v-if="day.tip" class="plan-day__tip">
                <span class="plan-day__tip-icon" aria-hidden="true">💡</span>
                <span>{{ day.tip }}</span>
              </p>
            </article>
          </div>
          <p v-else class="plan-empty" data-plan-empty>行程数据暂不可用，请让 Agent 重新生成行程规划。</p>
        </section>

        <section v-if="routeNodes.length || navLegs.length" class="plan-section">
          <h4 class="plan-section__title">路线与导航</h4>
          <div v-if="routeNodes.length" class="plan-route" data-plan-route>
            <span class="plan-route__label">路线：</span>
            <span class="plan-route__track">
              <template v-for="(node, ni) in routeNodes" :key="ni">
                <span class="plan-route__node">
                  <span class="plan-route__name">{{ node.name }}</span>
                  <span v-if="node.days" class="plan-route__days">{{ node.days }}</span>
                  <span v-if="node.note" class="plan-route__note">{{ node.note }}</span>
                </span>
                <span v-if="ni < routeNodes.length - 1" class="plan-route__arrow" aria-hidden="true">→</span>
              </template>
            </span>
          </div>
          <ul v-if="navLegs.length" class="plan-nav" data-plan-nav aria-label="城际与市内交通">
            <li v-for="(leg, li) in navLegs" :key="li" class="plan-nav__leg" data-plan-nav-leg>
              <div class="plan-nav__head">
                <span class="plan-nav__pair">
                  <span>{{ leg.from || '—' }}</span>
                  <span aria-hidden="true">→</span>
                  <span>{{ leg.to || '—' }}</span>
                </span>
                <span v-if="leg.mode" class="plan-nav__mode">{{ leg.mode }}</span>
                <span v-if="leg.duration || leg.distance" class="plan-nav__meta">
                  <span v-if="leg.duration">{{ leg.duration }}</span>
                  <span v-if="leg.distance">{{ leg.distance }}</span>
                </span>
              </div>
              <p v-if="leg.tip" class="plan-nav__tip">{{ leg.tip }}</p>
            </li>
          </ul>
        </section>

        <section v-if="hasPractical" class="plan-section">
          <h4 class="plan-section__title">实用信息</h4>
          <p v-if="weather" class="plan-weather">
            <span class="plan-weather__label">天气</span>
            <span>{{ weather }}</span>
          </p>
          <div v-if="budgetRows.length" class="plan-budget-wrap">
            <table class="plan-budget" data-plan-budget>
              <caption>预算参考</caption>
              <thead>
                <tr>
                  <th scope="col">项目</th>
                  <th scope="col">金额</th>
                  <th scope="col">说明</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(row, ri) in budgetRows" :key="ri">
                  <td>{{ row.item }}</td>
                  <td class="plan-budget__amount">{{ row.amount }}</td>
                  <td>{{ row.note }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <p v-if="budgetNote" class="plan-budget-note">{{ budgetNote }}</p>
          <div v-if="practicalLists.length" class="plan-details">
            <details
              v-for="list in practicalLists"
              :key="list.key"
              class="plan-details__item"
              :open="list.key === 'tips'"
              :data-plan-details="list.key"
            >
              <summary class="plan-details__summary">
                {{ list.title }}
                <span class="plan-details__count">{{ list.items.length }}</span>
              </summary>
              <ul class="plan-details__list">
                <li v-for="(entry, ei) in list.items" :key="ei">{{ entry }}</li>
              </ul>
            </details>
          </div>
        </section>

        <section v-if="sources.length" class="plan-section">
          <details class="plan-sources">
            <summary class="plan-details__summary">
              参考来源
              <span class="plan-details__count">{{ sources.length }}</span>
            </summary>
            <ul class="plan-sources__list">
              <li v-for="(source, si) in sources" :key="si">
                <a
                  v-if="source.linkable"
                  :href="source.url"
                  target="_blank"
                  rel="noopener noreferrer"
                >{{ source.title }}</a>
                <span v-else>{{ source.title }}</span>
              </li>
            </ul>
          </details>
        </section>
      </template>
      <p v-else class="plan-empty" data-plan-empty>行程数据暂不可用，请让 Agent 重新生成行程规划。</p>

      <!-- 交互区：仅 pending / 空 state 且无 response 时渲染 -->
      <div v-if="isInteractive" class="plan-feedback">
        <label class="plan-feedback__label" :for="feedbackId">行程修改意见</label>
        <textarea
          :id="feedbackId"
          v-model="feedback"
          class="plan-feedback__input"
          data-plan-feedback
          rows="3"
          maxlength="500"
          :placeholder="feedbackPlaceholder"
          aria-label="行程修改意见"
          :aria-invalid="error ? 'true' : undefined"
          :aria-describedby="error ? errorId : undefined"
          @input="onFeedbackInput"
        ></textarea>
        <div class="plan-feedback__foot">
          <p v-if="error" :id="errorId" class="plan-feedback__error" data-plan-error role="alert">{{ error }}</p>
          <span class="plan-feedback__count">{{ feedback.length }}/500</span>
        </div>
        <div class="plan-actions">
          <button type="button" class="plan-btn" data-plan-edit @click="startEdit">编辑行程</button>
          <button type="button" class="plan-btn" data-plan-revise @click="onRevise">{{ reviseLabel }}</button>
          <button type="button" class="plan-btn plan-btn--primary" data-plan-confirm @click="onConfirm">{{ confirmLabel }}</button>
        </div>
      </div>
      <!-- 已确认的行程可以重新打开编辑并再次确认，用于修改后重新生成路书 -->
      <div v-else-if="canReedit && !isEditing" class="plan-actions plan-actions--submitted" data-plan-actions-saved>
        <button type="button" class="plan-btn plan-btn--primary" data-plan-reedit @click="startEdit">修改行程</button>
      </div>
      </template>
  </div>
</template>

<style scoped>
.plan {
  display: flex;
  flex-direction: column;
  gap: 12px;
  font-size: 13px;
  line-height: 1.6;
  color: var(--m-text, #111827);
}
.plan__intro { display: flex; flex-direction: column; gap: 4px; }
.plan__title { margin: 0; font-size: 15px; font-weight: 700; line-height: 1.5; color: var(--m-text, #111827); }
.plan__subtitle { margin: 0; font-size: 12.5px; line-height: 1.6; color: var(--m-muted, #6b7280); }
.plan__template {
  align-self: flex-start;
  display: inline-flex;
  align-items: center;
  padding: 1px 8px;
  border-radius: 999px;
  background: var(--m-primary-soft, rgba(37, 99, 235, 0.09));
  color: var(--m-primary, #2563eb);
  font-size: 11.5px;
  font-weight: 600;
  line-height: 1.6;
}

/* ---------- revision banner / receipt ---------- */
.plan-revision-note {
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
.plan-revision-note__label { flex: none; font-weight: 600; color: var(--m-primary, #2563eb); }
.plan-revision-note__text { flex: 1 1 220px; min-width: 0; white-space: pre-wrap; overflow-wrap: anywhere; }
.plan-receipt {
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
.plan-receipt--info { background: rgba(37, 99, 235, 0.07); border-color: rgba(37, 99, 235, 0.25); }
.plan-receipt--positive { background: rgba(21, 128, 61, 0.08); border-color: rgba(21, 128, 61, 0.25); }
.plan-receipt--warning { background: rgba(217, 119, 6, 0.09); border-color: rgba(217, 119, 6, 0.3); }
.plan-receipt--critical { background: rgba(220, 38, 38, 0.07); border-color: rgba(220, 38, 38, 0.28); }
.plan-receipt__icon { flex: none; font-size: 14px; line-height: 1.55; }
.plan-receipt__body { flex: 1 1 auto; min-width: 0; display: flex; flex-direction: column; gap: 3px; }
.plan-receipt__text { margin: 0; font-weight: 600; color: var(--m-text, #111827); }
.plan-receipt__feedback { margin: 0; display: flex; flex-wrap: wrap; gap: 2px 6px; font-size: 12.5px; }
.plan-receipt__feedback-label { flex: none; color: var(--m-muted, #6b7280); }
.plan-receipt__feedback-text { flex: 1 1 200px; min-width: 0; white-space: pre-wrap; overflow-wrap: anywhere; color: var(--m-text, #111827); }

/* ---------- trip chips ---------- */
.plan-trip { list-style: none; margin: 0; padding: 0; display: flex; flex-wrap: wrap; gap: 6px; }
.plan-trip__chip {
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
.plan-trip__label { flex: none; color: var(--m-muted, #6b7280); }
.plan-trip__value { min-width: 0; font-weight: 500; color: var(--m-text, #111827); overflow-wrap: anywhere; }

/* ---------- sections ---------- */
.plan-section { display: flex; flex-direction: column; gap: 8px; min-width: 0; }
.plan-section__title {
  margin: 0;
  padding-top: 10px;
  border-top: 1px solid var(--m-border, #e5e7eb);
  font-size: 12px;
  font-weight: 700;
  line-height: 1.6;
  letter-spacing: 0.02em;
  color: var(--m-muted, #6b7280);
}
.plan-empty {
  margin: 0;
  padding: 12px;
  border: 1px dashed var(--m-border, #e5e7eb);
  border-radius: 8px;
  background: var(--m-bg-soft, #f3f4f6);
  color: var(--m-muted, #6b7280);
  font-size: 12.5px;
  text-align: center;
}

/* ---------- days ---------- */
.plan-days { display: flex; flex-direction: column; gap: 8px; }
.plan-day {
  padding: 10px 12px;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 10px;
  background: var(--m-bg, #fff);
}
.plan-day__head { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 8px; }
.plan-day__num {
  display: inline-flex;
  align-items: center;
  padding: 1px 7px;
  border-radius: 6px;
  background: var(--m-primary-soft, rgba(37, 99, 235, 0.09));
  color: var(--m-primary, #2563eb);
  font-size: 12.5px;
  font-weight: 700;
  line-height: 1.55;
}
.plan-day__date { font-size: 12px; color: var(--m-muted, #6b7280); font-variant-numeric: tabular-nums; }
.plan-day__city { font-size: 12.5px; font-weight: 600; color: var(--m-text, #111827); }
.plan-day__theme { margin: 4px 0 0; font-size: 12.5px; line-height: 1.55; color: var(--m-muted, #6b7280); }
.plan-day__subtheme { margin: 2px 0 0; font-size: 12px; line-height: 1.55; color: var(--m-muted, #6b7280); }
.plan__summary {
  margin: 0;
  padding: 9px 12px;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: var(--m-radius-sm, 8px);
  background: var(--m-bg-subtle, #f9fafb);
  font-size: 13px;
  line-height: 1.65;
  color: var(--m-text, #111827);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.plan__notes {
  display: flex;
  gap: 8px;
  margin: 0;
  padding: 9px 12px;
  border: 1px solid var(--m-warning-border, #fde68a);
  border-radius: var(--m-radius-sm, 8px);
  background: var(--m-warning-soft, #fffbeb);
  font-size: 13px;
  line-height: 1.65;
  color: var(--m-text, #111827);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.plan__notes-label { flex: none; font-weight: 600; color: var(--m-muted, #6b7280); }
.plan-items { list-style: none; margin: 8px 0 0; padding: 0; display: flex; flex-direction: column; gap: 7px; }
.plan-item { display: flex; align-items: flex-start; gap: 7px; min-width: 0; }
.plan-item__icon { flex: none; width: 18px; text-align: center; font-size: 14px; line-height: 1.5; }
.plan-item__body { flex: 1 1 auto; min-width: 0; }
.plan-item__head { display: flex; flex-wrap: wrap; align-items: baseline; gap: 3px 6px; }
.plan-item__time {
  flex: none;
  padding: 0 5px;
  border-radius: 4px;
  background: var(--m-bg-soft, #f3f4f6);
  color: var(--m-muted, #6b7280);
  font-size: 11.5px;
  font-weight: 600;
  line-height: 1.65;
  font-variant-numeric: tabular-nums;
}
.plan-item__kind {
  flex: none;
  padding: 0 5px;
  border-radius: 4px;
  background: var(--m-bg-soft, #f3f4f6);
  color: var(--m-muted, #6b7280);
  font-size: 11px;
  line-height: 1.65;
}
.plan-item__title { font-size: 13px; font-weight: 600; line-height: 1.55; color: var(--m-text, #111827); }
.plan-item__detail {
  margin: 2px 0 0;
  font-size: 12.5px;
  line-height: 1.6;
  color: var(--m-muted, #6b7280);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.plan-day__tip {
  display: flex;
  align-items: flex-start;
  gap: 5px;
  margin: 8px 0 0;
  padding: 5px 8px;
  border-radius: 6px;
  background: rgba(217, 119, 6, 0.09);
  font-size: 12px;
  line-height: 1.55;
  color: var(--m-text, #111827);
}
.plan-day__tip-icon { flex: none; }

/* ---------- route / navigation ---------- */
.plan-route {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 6px;
  padding: 8px 10px;
  border-radius: 8px;
  background: var(--m-bg-soft, #f3f4f6);
  font-size: 12.5px;
  line-height: 1.6;
}
.plan-route__label { flex: none; font-weight: 600; color: var(--m-muted, #6b7280); }
.plan-route__track { display: inline-flex; flex-wrap: wrap; align-items: center; gap: 4px 6px; min-width: 0; }
.plan-route__node { display: inline-flex; flex-wrap: wrap; align-items: baseline; gap: 3px 5px; min-width: 0; }
.plan-route__name { font-weight: 600; color: var(--m-text, #111827); }
.plan-route__days {
  flex: none;
  padding: 0 5px;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 4px;
  background: var(--m-bg, #fff);
  color: var(--m-muted, #6b7280);
  font-size: 11px;
  line-height: 1.65;
  white-space: nowrap;
}
.plan-route__note { color: var(--m-muted, #6b7280); font-size: 11.5px; }
.plan-route__arrow { flex: none; color: var(--m-muted, #6b7280); }
.plan-nav { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.plan-nav__leg {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 7px 10px;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 8px;
  background: var(--m-bg, #fff);
}
.plan-nav__head { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; }
.plan-nav__pair { display: inline-flex; align-items: baseline; gap: 4px; font-size: 12.5px; font-weight: 600; color: var(--m-text, #111827); }
.plan-nav__mode {
  padding: 0 6px;
  border-radius: 4px;
  background: var(--m-primary-soft, rgba(37, 99, 235, 0.09));
  color: var(--m-primary, #2563eb);
  font-size: 11.5px;
  font-weight: 600;
  line-height: 1.65;
}
.plan-nav__meta { display: inline-flex; flex-wrap: wrap; gap: 3px 8px; font-size: 11.5px; color: var(--m-muted, #6b7280); font-variant-numeric: tabular-nums; }
.plan-nav__tip { margin: 0; font-size: 11.5px; line-height: 1.55; color: var(--m-muted, #6b7280); }

/* ---------- practical info ---------- */
.plan-weather { display: flex; flex-wrap: wrap; gap: 2px 6px; margin: 0; font-size: 12.5px; line-height: 1.6; }
.plan-weather__label { flex: none; font-weight: 600; color: var(--m-muted, #6b7280); }
.plan-budget-wrap { overflow-x: auto; }
.plan-budget { width: 100%; border-collapse: collapse; font-size: 12.5px; line-height: 1.55; }
.plan-budget caption { padding-bottom: 4px; text-align: left; font-size: 12px; font-weight: 600; color: var(--m-muted, #6b7280); }
.plan-budget th, .plan-budget td { padding: 5px 6px; border-bottom: 1px solid var(--m-border, #e5e7eb); text-align: left; vertical-align: top; }
.plan-budget thead th { font-size: 11.5px; font-weight: 600; color: var(--m-muted, #6b7280); background: var(--m-bg-soft, #f3f4f6); }
.plan-budget tbody tr:last-child td { border-bottom: none; }
.plan-budget__amount { font-weight: 600; white-space: nowrap; font-variant-numeric: tabular-nums; }
.plan-budget-note { margin: 0; font-size: 11.5px; line-height: 1.55; color: var(--m-muted, #6b7280); }
.plan-details { display: flex; flex-direction: column; gap: 5px; }
.plan-details__item, .plan-sources {
  padding: 6px 10px;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 8px;
  background: var(--m-bg, #fff);
  font-size: 12.5px;
}
.plan-details__summary { cursor: pointer; font-weight: 600; line-height: 1.6; color: var(--m-text, #111827); }
.plan-details__summary:focus-visible { outline: 2px solid var(--m-primary, #2563eb); outline-offset: 2px; border-radius: 4px; }
.plan-details__count {
  display: inline-block;
  margin-left: 4px;
  padding: 0 5px;
  border-radius: 999px;
  background: var(--m-bg-soft, #f3f4f6);
  color: var(--m-muted, #6b7280);
  font-size: 11px;
  font-weight: 500;
  line-height: 1.65;
}
.plan-details__list { margin: 6px 0 0; padding-left: 18px; display: flex; flex-direction: column; gap: 3px; font-size: 12.5px; line-height: 1.6; }
.plan-sources__list { margin: 6px 0 0; padding-left: 18px; display: flex; flex-direction: column; gap: 3px; font-size: 12px; line-height: 1.6; }
.plan-sources a { color: var(--m-primary, #2563eb); text-decoration: underline; text-underline-offset: 2px; overflow-wrap: anywhere; }
.plan-sources a:hover { text-decoration-thickness: 2px; }

/* ---------- feedback / actions ---------- */
.plan-feedback { display: flex; flex-direction: column; gap: 6px; padding-top: 10px; border-top: 1px solid var(--m-border, #e5e7eb); }
.plan-feedback__label { font-size: 12.5px; font-weight: 600; line-height: 1.5; color: var(--m-text, #111827); }
.plan-feedback__input {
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
.plan-feedback__input::placeholder { color: var(--m-muted, #9ca3af); }
.plan-feedback__input:focus { border-color: var(--m-primary, #2563eb); box-shadow: 0 0 0 2px var(--m-primary-soft, rgba(37, 99, 235, 0.15)); }
.plan-feedback__input[aria-invalid='true'] { border-color: var(--m-danger, #dc2626); }
.plan-feedback__foot { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; min-height: 18px; }
.plan-feedback__error { margin: 0; font-size: 12px; font-weight: 500; line-height: 1.5; color: var(--m-danger, #dc2626); }
.plan-feedback__count { flex: none; margin-left: auto; font-size: 11px; line-height: 1.6; color: var(--m-muted, #6b7280); font-variant-numeric: tabular-nums; }
.plan-actions { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 8px; margin-top: 2px; }
.plan-btn {
  appearance: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 7px 14px;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 8px;
  background: var(--m-bg, #fff);
  color: var(--m-text, #111827);
  font-family: inherit;
  font-size: 13px;
  font-weight: 600;
  line-height: 1.4;
  cursor: pointer;
  transition: background-color 0.15s ease, border-color 0.15s ease, color 0.15s ease;
}
.plan-btn:hover { border-color: var(--m-primary, #2563eb); color: var(--m-primary, #2563eb); }
.plan-btn:focus-visible { outline: 2px solid var(--m-primary, #2563eb); outline-offset: 2px; }
.plan-btn--primary { border-color: var(--m-primary, #2563eb); background: var(--m-primary, #2563eb); color: #fff; }
.plan-btn--primary:hover { border-color: #1d4ed8; background: #1d4ed8; color: #fff; }
.plan-btn--sm { padding: 3px 9px; border-radius: 6px; font-size: 12px; line-height: 1.5; }
.plan-btn--dashed { align-self: flex-start; border-style: dashed; background: transparent; color: var(--m-muted, #6b7280); }
.plan-btn--dashed:hover { color: var(--m-primary, #2563eb); border-color: var(--m-primary, #2563eb); }
.plan-btn--danger { border-color: rgba(220, 38, 38, 0.3); color: var(--m-danger, #dc2626); }
.plan-btn--danger:hover { border-color: #dc2626; background: rgba(220, 38, 38, 0.06); color: #b91c1c; }

/* ---------- manual edit mode ---------- */
.plan-edit { display: flex; flex-direction: column; gap: 12px; min-width: 0; }
.plan-edit__head { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
.plan-edit__title { margin: 0; font-size: 14px; font-weight: 700; line-height: 1.5; color: var(--m-text, #111827); }
.plan-edit__hint { margin: 0; font-size: 12px; line-height: 1.6; color: var(--m-muted, #6b7280); overflow-wrap: anywhere; }
.plan-edit__error {
  margin: 0;
  padding: 7px 10px;
  border: 1px solid rgba(220, 38, 38, 0.3);
  border-radius: 8px;
  background: rgba(220, 38, 38, 0.07);
  color: var(--m-danger, #dc2626);
  font-size: 12.5px;
  font-weight: 500;
  line-height: 1.55;
  overflow-wrap: anywhere;
}
.plan-edit__section { display: flex; flex-direction: column; gap: 8px; min-width: 0; }
.plan-edit__section-title {
  margin: 0;
  padding-top: 10px;
  border-top: 1px solid var(--m-border, #e5e7eb);
  font-size: 12px;
  font-weight: 700;
  line-height: 1.6;
  letter-spacing: 0.02em;
  color: var(--m-muted, #6b7280);
}
.plan-edit__grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
  gap: 8px;
  min-width: 0;
}
.plan-edit__field { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
.plan-edit__field--wide { grid-column: 1 / -1; }
.plan-edit__label { font-size: 12px; font-weight: 600; line-height: 1.5; color: var(--m-muted, #6b7280); }
.plan-edit__input {
  box-sizing: border-box;
  width: 100%;
  min-width: 0;
  padding: 6px 9px;
  border: 1px solid var(--m-border, #d1d5db);
  border-radius: 8px;
  background: var(--m-bg, #fff);
  color: var(--m-text, #111827);
  font-family: inherit;
  font-size: 13px;
  line-height: 1.5;
  outline: none;
  transition: border-color 0.15s ease, box-shadow 0.15s ease;
}
.plan-edit__input::placeholder { color: var(--m-muted, #9ca3af); }
.plan-edit__input:focus { border-color: var(--m-primary, #2563eb); box-shadow: 0 0 0 2px var(--m-primary-soft, rgba(37, 99, 235, 0.15)); }
.plan-edit__textarea { resize: vertical; min-height: 52px; }
.plan-edit__select { appearance: auto; }
.plan-edit__note { margin: 0; font-size: 11.5px; line-height: 1.55; color: var(--m-muted, #6b7280); }
.plan-edit-days { display: flex; flex-direction: column; gap: 10px; min-width: 0; }
.plan-edit-day {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
  padding: 10px 12px;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 10px;
  background: var(--m-bg-soft, #f9fafb);
}
.plan-edit-day__head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 6px 8px; }
.plan-edit-day__num { font-size: 12.5px; font-weight: 700; color: var(--m-primary, #2563eb); }
.plan-edit-items { display: flex; flex-direction: column; gap: 8px; min-width: 0; }
.plan-edit-item {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
  padding: 8px 10px;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 8px;
  background: var(--m-bg, #fff);
}
.plan-edit-item__head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 6px 8px; }
.plan-edit-item__num { font-size: 12px; font-weight: 600; color: var(--m-muted, #6b7280); }
.plan-edit__actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 8px;
  padding-top: 10px;
  border-top: 1px solid var(--m-border, #e5e7eb);
}
@media (max-width: 560px) {
  .plan-edit__grid { grid-template-columns: minmax(0, 1fr); }
  .plan-edit-day { padding: 8px; }
  .plan-edit-item { padding: 7px 8px; }
  .plan-edit__actions .plan-btn { flex: 1 1 auto; }
}
</style>
