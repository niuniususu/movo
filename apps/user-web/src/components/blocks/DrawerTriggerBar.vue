<script setup lang="ts">
/**
 * DrawerTriggerBar — top-right entry for drawer-type blocks.
 *
 * Rendered by ChatBlocks into #movo-block-drawer-anchor. With exactly one drawer
 * block in the conversation it is the classic pill (label + state); with several
 * (for example a submitted 路书配置 plus a pending 行程规划) it becomes a single
 * "配置" button with a count that opens a dropdown listing every config drawer of
 * this conversation. Choosing an entry asks ChatBlocks to open that block's drawer.
 */
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import type { DrawerTriggerInfo } from '../../blocks/drawerPresentation'

const props = withDefaults(defineProps<{
  candidates: DrawerTriggerInfo[]
  activeId?: string
  /** True while the active block's drawer is open (aria-expanded only). */
  open?: boolean
}>(), { activeId: '', open: false })

const emit = defineEmits<{
  (e: 'open', blockId: string): void
}>()

const menuOpen = ref(false)
const buttonRef = ref<HTMLButtonElement | null>(null)
const menuRef = ref<HTMLElement | null>(null)
const menuStyle = ref<Record<string, string>>({})

const single = computed<DrawerTriggerInfo | null>(() =>
  props.candidates.length === 1 ? props.candidates[0] : null,
)
const count = computed(() => props.candidates.length)
const activeCandidate = computed<DrawerTriggerInfo | null>(() =>
  props.candidates.find((c) => c.blockId === props.activeId) || props.candidates[0] || null,
)
const buttonState = computed(() => (activeCandidate.value ? activeCandidate.value.state : 'pending'))
const buttonTitle = computed(() => {
  if (single.value) return single.value.label
  return `本对话有 ${count.value} 个配置：` + props.candidates.map((c) => c.label).join('、')
})

function onClick(): void {
  if (single.value) {
    emit('open', single.value.blockId)
    return
  }
  if (menuOpen.value) closeMenu(true)
  else openMenu()
}

function openMenu(): void {
  if (props.candidates.length < 2) return
  menuOpen.value = true
  void nextTick(() => {
    positionMenu()
    const first = menuRef.value && menuRef.value.querySelector<HTMLElement>('[data-drawer-menu-item]')
    if (first) first.focus({ preventScroll: true })
  })
}

function closeMenu(restoreFocus = false): void {
  if (!menuOpen.value) return
  menuOpen.value = false
  if (restoreFocus && buttonRef.value) buttonRef.value.focus({ preventScroll: true })
}

function positionMenu(): void {
  if (typeof window === 'undefined') return
  const btn = buttonRef.value
  if (!btn) return
  const rect = btn.getBoundingClientRect()
  const width = Math.min(304, Math.max(220, window.innerWidth - 16))
  const left = Math.max(8, Math.min(window.innerWidth - width - 8, rect.right - width))
  const top = Math.max(8, rect.bottom + 6)
  menuStyle.value = {
    position: 'fixed',
    top: `${Math.round(top)}px`,
    left: `${Math.round(left)}px`,
    width: `${width}px`,
  }
}

function choose(candidate: DrawerTriggerInfo): void {
  if (!candidate || !candidate.blockId) return
  emit('open', candidate.blockId)
  closeMenu(true)
}

function onDocumentKeydown(event: KeyboardEvent): void {
  if (!menuOpen.value) return
  if (event.key === 'Escape' || event.key === 'Esc') {
    event.preventDefault()
    event.stopPropagation()
    closeMenu(true)
  }
}

function onDocumentScroll(event: Event): void {
  if (!menuOpen.value) return
  const target = event.target as Node | null
  if (target && menuRef.value && menuRef.value.contains(target)) return
  closeMenu(false)
}

function onViewportResize(): void {
  if (menuOpen.value) positionMenu()
}

watch(menuOpen, (value) => {
  if (typeof window === 'undefined') return
  if (value) {
    window.addEventListener('resize', onViewportResize)
    window.addEventListener('scroll', onDocumentScroll, true)
  } else {
    window.removeEventListener('resize', onViewportResize)
    window.removeEventListener('scroll', onDocumentScroll, true)
  }
})

// The dropdown is only meaningful while several candidates exist; a candidate
// disappearing (block removed / scope switch) must not leave a dangling menu.
watch(() => props.candidates.length, (n) => {
  if (n < 2) closeMenu(false)
})

onBeforeUnmount(() => {
  if (typeof window === 'undefined') return
  window.removeEventListener('resize', onViewportResize)
  window.removeEventListener('scroll', onDocumentScroll, true)
})

if (typeof document !== 'undefined') document.addEventListener('keydown', onDocumentKeydown, true)
onBeforeUnmount(() => {
  if (typeof document !== 'undefined') document.removeEventListener('keydown', onDocumentKeydown, true)
})
</script>

<template>
  <div class="dtb" data-drawer-trigger-root>
    <button
      v-if="single"
      ref="buttonRef"
      type="button"
      class="cfg-trigger"
      data-config-drawer-trigger
      data-block-drawer-trigger
      :data-drawer-state="single.state"
      :data-drawer-block-type="single.blockType"
      :data-drawer-block-id="single.blockId"
      :data-drawer-count="1"
      :title="single.label"
      aria-haspopup="dialog"
      :aria-expanded="open"
      @click="onClick"
    >
      <span class="cfg-trigger__dot" aria-hidden="true" />
      <span class="cfg-trigger__label">{{ single.label }}</span>
      <span class="cfg-trigger__state">{{ single.stateLabel }}</span>
    </button>
    <button
      v-else
      ref="buttonRef"
      type="button"
      class="cfg-trigger cfg-trigger--menu"
      data-config-drawer-trigger
      data-block-drawer-trigger
      data-drawer-menu-trigger
      :data-drawer-state="buttonState"
      :data-drawer-count="count"
      :title="buttonTitle"
      aria-haspopup="menu"
      :aria-expanded="menuOpen"
      aria-controls="movo-drawer-menu"
      @click="onClick"
    >
      <span class="cfg-trigger__dot" aria-hidden="true" />
      <span class="cfg-trigger__label">配置</span>
      <span class="cfg-trigger__count">{{ count }}</span>
      <svg class="cfg-trigger__caret" viewBox="0 0 24 24" width="12" height="12" aria-hidden="true" focusable="false">
        <path d="M6 9l6 6 6-6" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" />
      </svg>
    </button>
  </div>

  <Teleport to="body">
    <template v-if="menuOpen">
      <div class="dtb-backdrop" data-drawer-menu-backdrop @click="closeMenu(true)" />
      <div
        id="movo-drawer-menu"
        ref="menuRef"
        class="dtb-menu"
        role="menu"
        aria-label="本对话的配置"
        data-drawer-menu
        :style="menuStyle"
      >
        <div class="dtb-menu__head">本对话的配置<span class="dtb-menu__count">{{ count }}</span></div>
        <button
          v-for="c in candidates"
          :key="c.blockId"
          type="button"
          class="dtb-item"
          :class="{ 'is-current': c.blockId === activeId }"
          role="menuitemradio"
          :aria-checked="c.blockId === activeId"
          :data-drawer-menu-item="c.blockId"
          :data-drawer-block-type="c.blockType"
          :data-drawer-state="c.state"
          @click="choose(c)"
        >
          <span class="dtb-item__body">
            <span class="dtb-item__row">
              <span class="dtb-item__label">{{ c.label }}</span>
              <span class="dtb-item__state" :class="'is-' + c.state">{{ c.stateLabel }}</span>
            </span>
            <span v-if="c.hint" class="dtb-item__hint">{{ c.hint }}</span>
          </span>
          <svg v-if="c.blockId === activeId" class="dtb-item__check" viewBox="0 0 24 24" width="14" height="14" aria-hidden="true" focusable="false">
            <path d="M5 12.5l4.2 4.2L19 7" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" />
          </svg>
        </button>
      </div>
    </template>
  </Teleport>
</template>

<style scoped>
/* ------------------------------------------------------------- trigger */
.cfg-trigger {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  max-width: min(320px, 60vw);
  padding: 7px 14px 7px 12px;
  border: 1px solid rgba(255, 255, 255, 0.35);
  border-radius: 999px;
  background: linear-gradient(135deg, var(--m-primary, #2563eb), #4f46e5);
  color: #fff;
  font-family: inherit;
  font-size: 13px;
  font-weight: 600;
  line-height: 1.2;
  white-space: nowrap;
  cursor: pointer;
  box-shadow: 0 6px 18px rgba(37, 99, 235, 0.28);
  transition: transform 0.15s ease, box-shadow 0.15s ease, filter 0.15s ease;
}
.cfg-trigger:hover { filter: brightness(1.06); box-shadow: 0 8px 22px rgba(37, 99, 235, 0.36); }
.cfg-trigger:active { transform: translateY(1px); }
.cfg-trigger:focus-visible { outline: 2px solid var(--m-primary, #2563eb); outline-offset: 2px; }
.cfg-trigger__dot { width: 8px; height: 8px; border-radius: 50%; background: #fde68a; box-shadow: 0 0 0 3px rgba(253, 230, 138, 0.25); flex: none; }
.cfg-trigger__label { overflow: hidden; text-overflow: ellipsis; }
.cfg-trigger__state { padding-left: 8px; border-left: 1px solid rgba(255, 255, 255, 0.3); font-size: 11px; font-weight: 500; opacity: 0.9; }
.cfg-trigger__count { display: inline-flex; align-items: center; justify-content: center; min-width: 18px; height: 18px; padding: 0 5px; border-radius: 999px; background: rgba(255, 255, 255, 0.24); font-size: 11px; font-weight: 700; line-height: 1; }
.cfg-trigger__caret { flex: none; margin-left: -2px; opacity: 0.85; transition: transform 0.15s ease; }
.cfg-trigger[aria-expanded="true"] .cfg-trigger__caret { transform: rotate(180deg); }
.cfg-trigger[data-drawer-state="submitted"] { background: linear-gradient(135deg, #2563eb, #0ea5e9); }
.cfg-trigger[data-drawer-state="running"] { background: linear-gradient(135deg, #d97706, #f59e0b); box-shadow: 0 6px 18px rgba(217, 119, 6, 0.28); }
.cfg-trigger[data-drawer-state="done"] { background: linear-gradient(135deg, #059669, #10b981); box-shadow: 0 6px 18px rgba(5, 150, 105, 0.28); }
.cfg-trigger[data-drawer-state="failed"], .cfg-trigger[data-drawer-state="error"] { background: linear-gradient(135deg, #dc2626, #ef4444); box-shadow: 0 6px 18px rgba(220, 38, 38, 0.26); }
.cfg-trigger[data-drawer-state="expired"], .cfg-trigger[data-drawer-state="cancelled"] { background: linear-gradient(135deg, #64748b, #94a3b8); box-shadow: 0 6px 18px rgba(100, 116, 139, 0.24); }

/* -------------------------------------------------------------- dropdown */
.dtb-backdrop { position: fixed; inset: 0; z-index: 2450; background: transparent; }
.dtb-menu {
  z-index: 2451;
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  gap: 2px;
  max-height: min(70vh, 460px);
  overflow-y: auto;
  padding: 6px;
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 14px;
  background: var(--m-bg, #fff);
  color: var(--m-text, #111827);
  box-shadow: 0 18px 44px rgba(15, 23, 42, 0.22);
  font-size: 13px;
  line-height: 1.5;
  text-align: left;
  animation: dtb-pop 0.14s ease-out;
}
@keyframes dtb-pop { from { opacity: 0; transform: translateY(-4px); } to { opacity: 1; transform: translateY(0); } }
@media (prefers-reduced-motion: reduce) { .dtb-menu { animation: none; } }
.dtb-menu__head { display: flex; align-items: center; justify-content: space-between; padding: 6px 10px 4px; font-size: 11.5px; font-weight: 600; letter-spacing: 0.02em; color: var(--m-muted, #6b7280); }
.dtb-menu__count { flex: none; }
.dtb-item { display: flex; align-items: flex-start; gap: 8px; width: 100%; box-sizing: border-box; padding: 9px 10px; border: 1px solid transparent; border-radius: 10px; background: transparent; color: inherit; font-family: inherit; text-align: left; cursor: pointer; }
.dtb-item:hover, .dtb-item:focus-visible { background: var(--m-bg-soft, #f3f4f6); outline: none; }
.dtb-item:focus-visible { border-color: var(--m-primary, #2563eb); }
.dtb-item.is-current { background: rgba(37, 99, 235, 0.07); border-color: rgba(37, 99, 235, 0.22); }
.dtb-item__body { display: flex; flex-direction: column; gap: 2px; flex: 1; min-width: 0; }
.dtb-item__row { display: flex; align-items: center; justify-content: space-between; gap: 8px; min-width: 0; }
.dtb-item__label { min-width: 0; font-size: 13.5px; font-weight: 600; color: var(--m-text, #111827); overflow-wrap: anywhere; }
.dtb-item__state { flex: none; padding: 1px 8px; border-radius: 999px; background: var(--m-bg-soft, #f3f4f6); color: var(--m-muted, #6b7280); font-size: 11px; font-weight: 600; line-height: 1.6; }
.dtb-item__state.is-pending { background: rgba(217, 119, 6, 0.1); color: #b45309; }
.dtb-item__state.is-submitted { background: rgba(37, 99, 235, 0.1); color: var(--m-primary, #2563eb); }
.dtb-item__state.is-running { background: rgba(217, 119, 6, 0.1); color: #b45309; }
.dtb-item__state.is-done { background: rgba(5, 150, 105, 0.1); color: var(--m-success, #059669); }
.dtb-item__state.is-failed, .dtb-item__state.is-error { background: rgba(220, 38, 38, 0.08); color: var(--m-danger, #b91c1c); }
.dtb-item__hint { font-size: 11.5px; line-height: 1.5; color: var(--m-muted, #6b7280); overflow-wrap: anywhere; }
.dtb-item__check { flex: none; margin-top: 3px; color: var(--m-primary, #2563eb); }
</style>
