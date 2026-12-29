<script setup lang="ts">
/**
 * ItineraryPlanDrawer — right-side drawer for the `itinerary-plan` block.
 *
 * Same chrome as the config drawer (overlay + slide-in panel + Escape/backdrop
 * close + body scroll lock) but wider, because the full itinerary (days, route,
 * practical info) and its manual editor live here. The actual content is
 * ItineraryPlanBody.vue, also used by the block gallery preview.
 *
 * `openRequest` is bumped by ChatBlocks when the reference card or the top-right
 * trigger/dropdown asks for this block; `closeRequest` is bumped after a
 * successful submit so the drawer gets out of the way of the next agent turn.
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import type { BlockEnvelope, BlockSubmit } from '../../blocks/types'
import { asRecord, asString } from './blockForm'
import ItineraryPlanBody from './ItineraryPlanBody.vue'

const props = withDefaults(defineProps<{
  block: BlockEnvelope
  submitting?: boolean
  submitError?: string
  /** Monotonic nonce from drawerRegistry: >0 means "open now". */
  openRequest?: number
  /** Monotonic nonce from ChatBlocks: >0 means "the last submit succeeded, close". */
  closeRequest?: number
}>(), { submitting: false, submitError: '', openRequest: 0, closeRequest: 0 })

const emit = defineEmits<{
  (e: 'submit', payload: BlockSubmit): void
  (e: 'close'): void
}>()

const meta = computed(() => asRecord(props.block && props.block.meta))
const title = computed(() => {
  const payload = asRecord(props.block && props.block.payload)
  const ownTitle = asString(payload.title).trim()
  if (ownTitle) return ownTitle
  const planTitle = asString(asRecord(payload.plan).title).trim()
  if (planTitle) return planTitle
  return asString(meta.value.title).trim() || '行程规划'
})
const subtitle = computed(() => {
  const own = asString(meta.value.subtitle).trim()
  if (own) return own
  return asString(asRecord(asRecord(props.block && props.block.payload).plan).subtitle).trim()
})
const stateKey = computed(() => asString(props.block && props.block.state).trim() || 'pending')

const open = ref(false)
const panelRef = ref<HTMLElement | null>(null)
let lastPayload: BlockSubmit | null = null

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
  if (el && typeof el.focus === 'function') el.focus({ preventScroll: true })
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

function onBodySubmit(payload: BlockSubmit): void {
  lastPayload = payload
  emit('submit', payload)
}

function retrySubmit(): void {
  if (!lastPayload || props.submitting) return
  emit('submit', lastPayload)
}

watch(() => props.openRequest, (value) => {
  if (value > 0) openDrawer()
})

watch(() => props.closeRequest, (value, oldValue) => {
  if (value > (oldValue || 0) && open.value) closeDrawer()
})

/* Only one standard-block drawer layer may stay open at a time. */
const DRAWER_EVENT = 'movo:standard-drawer-opened'
const drawerInstanceId = `plan:${String((props.block && props.block.id) || '')}`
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
    <div v-if="open" class="pd-layer">
      <div class="pd-overlay" data-drawer-overlay data-plan-drawer-overlay @click="closeDrawer" />
      <aside
        ref="panelRef"
        class="pd-drawer"
        data-itinerary-drawer
        :data-drawer-state="stateKey"
        role="dialog"
        aria-modal="true"
        :aria-label="title"
        tabindex="-1"
      >
        <header class="pd-head">
          <div class="pd-head__main">
            <h2 class="pd-head__title">{{ title }}</h2>
            <p v-if="subtitle" class="pd-head__subtitle">{{ subtitle }}</p>
          </div>
          <button type="button" class="pd-close" aria-label="关闭行程规划" data-plan-drawer-close @click="closeDrawer">
            <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false">
              <path d="M6 6l12 12M18 6L6 18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" />
            </svg>
          </button>
        </header>
        <div class="pd-body">
          <ItineraryPlanBody :block="block" hide-title @submit="onBodySubmit" />
          <div v-if="submitError" class="pd-alert" role="alert" data-plan-drawer-error>
            <span class="pd-alert__text">提交失败：{{ submitError }}</span>
            <button type="button" class="pd-alert__retry" data-plan-retry :disabled="Boolean(submitting)" @click="retrySubmit">
              {{ submitting ? '提交中…' : '重试' }}
            </button>
          </div>
        </div>
      </aside>
    </div>
  </Teleport>
</template>

<style scoped>
.pd-layer { position: fixed; inset: 0; z-index: 2400; }
.pd-overlay { position: absolute; inset: 0; background: rgba(15, 23, 42, 0.46); backdrop-filter: blur(2px); animation: pd-fade 0.2s ease-out; }
.pd-drawer {
  position: absolute;
  top: 0;
  right: 0;
  bottom: 0;
  width: min(760px, 100vw);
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
  animation: pd-slide-in 0.24s cubic-bezier(0.2, 0.7, 0.2, 1);
}
@keyframes pd-slide-in { from { transform: translateX(100%); } to { transform: translateX(0); } }
@keyframes pd-fade { from { opacity: 0; } to { opacity: 1; } }
@media (prefers-reduced-motion: reduce) { .pd-drawer, .pd-overlay { animation: none; } }
.pd-head { flex: none; display: flex; align-items: flex-start; gap: 12px; padding: 20px 22px 14px; border-bottom: 1px solid var(--m-border, #e5e7eb); }
.pd-head__main { flex: 1; min-width: 0; }
.pd-head__title { margin: 0; font-size: 18px; font-weight: 700; line-height: 1.4; color: var(--m-text, #111827); }
.pd-head__subtitle { margin: 4px 0 0; font-size: 13px; line-height: 1.55; color: var(--m-muted, #6b7280); }
.pd-close { flex: none; width: 32px; height: 32px; display: inline-flex; align-items: center; justify-content: center; padding: 0; border: 1px solid transparent; border-radius: 8px; background: transparent; color: var(--m-muted, #6b7280); cursor: pointer; }
.pd-close:hover { background: var(--m-bg-soft, #f3f4f6); color: var(--m-text, #111827); }
.pd-close:focus-visible { outline: 2px solid var(--m-primary, #2563eb); outline-offset: 1px; }
.pd-body { flex: 1 1 auto; min-height: 0; overflow-y: auto; overscroll-behavior: contain; padding: 18px 22px 28px; }
.pd-alert { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-top: 14px; padding: 10px 12px; border: 1px solid rgba(220, 38, 38, 0.28); border-radius: 10px; background: rgba(254, 226, 226, 0.45); color: var(--m-danger, #b91c1c); font-size: 13px; line-height: 1.55; }
.pd-alert__text { min-width: 0; overflow-wrap: anywhere; }
.pd-alert__retry { flex: none; padding: 3px 12px; border: 1px solid currentColor; border-radius: 6px; background: transparent; color: inherit; font-family: inherit; font-size: 12px; font-weight: 600; cursor: pointer; }
.pd-alert__retry:disabled { opacity: 0.55; cursor: not-allowed; }
</style>
