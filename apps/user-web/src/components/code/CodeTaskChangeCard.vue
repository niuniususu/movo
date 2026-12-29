<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import CheckmarkCircleOutline from '@vicons/ionicons5/es/CheckmarkCircleOutline'
import ChevronDownOutline from '@vicons/ionicons5/es/ChevronDownOutline'
import ChevronUpOutline from '@vicons/ionicons5/es/ChevronUpOutline'
import GitCompareOutline from '@vicons/ionicons5/es/GitCompareOutline'
import RefreshOutline from '@vicons/ionicons5/es/RefreshOutline'
import { undoDshTaskChanges } from '../../platform'
import type { DshTaskChangeSet } from '../../platform/types'
import { taskChangeCardMessages } from '../../locales/codeWorkspaceMessages'
import MovoCardShell from '../blocks/MovoCardShell.vue'

const props = defineProps<{ sessionId: string; changes: DshTaskChangeSet; locale?: 'zh' | 'en' }>()
const emit = defineEmits<{
  (event: 'review', changes: DshTaskChangeSet, path?: string): void
  (event: 'undone', changes: DshTaskChangeSet): void
}>()
const current = ref(props.changes)
const expanded = ref(false)
const confirmUndo = ref(false)
const undoing = ref(false)
const error = ref('')
const copy = <K extends keyof typeof taskChangeCardMessages>(key: K) => taskChangeCardMessages[key][props.locale === 'en' ? 'en' : 'zh']
let confirmTimer: ReturnType<typeof setTimeout> | undefined
watch(() => props.changes, value => { current.value = value }, { deep: true })
const visibleFiles = computed(() => expanded.value ? current.value.files : current.value.files.slice(0, 3))
const remaining = computed(() => Math.max(0, current.value.files.length - visibleFiles.value.length))

function requestUndo() {
  if (!confirmUndo.value) {
    confirmUndo.value = true
    clearTimeout(confirmTimer)
    confirmTimer = setTimeout(() => { confirmUndo.value = false }, 5_000)
    return
  }
  void undo()
}
async function undo() {
  undoing.value = true; error.value = ''; confirmUndo.value = false
  try {
    current.value = await undoDshTaskChanges(props.sessionId, current.value.task_id)
    emit('undone', current.value)
  } catch (value) {
    error.value = value instanceof Error ? value.message : String(value)
  } finally { undoing.value = false }
}
onBeforeUnmount(() => clearTimeout(confirmTimer))
</script>

<template>
  <MovoCardShell class="change-card" :class="{ undone: current.undone }">
    <header>
      <div class="summary-icon"><CheckmarkCircleOutline v-if="current.undone" /><GitCompareOutline v-else /></div>
      <div class="summary-copy">
        <strong>{{ current.undone ? copy('undone') : taskChangeCardMessages.edited[locale === 'en' ? 'en' : 'zh'](current.files.length) }}</strong>
        <span v-if="!current.undone"><b>+{{ current.additions }}</b><i>-{{ current.deletions }}</i></span>
      </div>
      <button v-if="current.undo_available" type="button" class="undo-button" :class="{ confirm: confirmUndo }" :disabled="undoing" @click="requestUndo"><RefreshOutline />{{ undoing ? copy('undoing') : confirmUndo ? copy('confirmUndo') : copy('undo') }}</button>
      <button v-if="!current.undone" type="button" class="review-button" @click="emit('review', current)">{{ copy('review') }}</button>
    </header>
    <div v-if="!current.undone" class="file-list">
      <button v-for="file in visibleFiles" :key="file.path" type="button" class="file-row" :title="file.path" @click="emit('review', current, file.path)">
        <span>{{ file.path }}</span>
        <code v-if="file.binary">BIN</code>
        <code v-else><b>+{{ file.additions || 0 }}</b><i>-{{ file.deletions || 0 }}</i></code>
      </button>
      <button v-if="remaining || expanded && current.files.length > 3" type="button" class="expand-button" @click="expanded = !expanded">
        {{ expanded ? copy('showLess') : taskChangeCardMessages.showMore[locale === 'en' ? 'en' : 'zh'](remaining) }}
        <ChevronUpOutline v-if="expanded" /><ChevronDownOutline v-else />
      </button>
    </div>
    <p v-if="error" class="undo-error">{{ error }}</p>
  </MovoCardShell>
</template>

<style scoped>
/* Shell (frame, radius, background, text colour) comes from MovoCardShell;
 * these rules only style the header, file list and states with --m-* tokens. */
section.change-card { padding: 0; overflow: hidden; font-size: 13px; line-height: 1.5; }
.change-card header { display: flex; min-height: 54px; align-items: center; gap: 9px; border-bottom: 1px solid var(--m-border, #edf0f4); padding: 8px 12px; }
.summary-icon { display: grid; width: 30px; height: 30px; flex: none; place-items: center; border-radius: 8px; background: var(--m-bg-subtle, #f1f5f9); color: var(--m-muted, #64748b); }
.summary-icon svg { width: 17px; }
.summary-copy { display: flex; min-width: 0; flex: 1; flex-direction: column; gap: 2px; }
.summary-copy strong { font-size: 12px; font-weight: 650; color: var(--m-text); }
.summary-copy span { display: flex; gap: 7px; font: 10px ui-monospace, SFMono-Regular, Menlo, monospace; }
.summary-copy b, .file-row b { color: var(--m-success, #16a34a); }
.summary-copy i, .file-row i { color: var(--m-danger, #dc2626); font-style: normal; }
.undo-button, .review-button { display: flex; height: 32px; flex: none; align-items: center; justify-content: center; border-radius: 8px; padding: 0 10px; font-size: 11px; font-weight: 600; cursor: pointer; }
.undo-button { gap: 4px; border: 0; background: transparent; color: var(--m-muted, #64748b); }
.undo-button:hover { background: var(--m-bg-soft, #f1f5f9); color: var(--m-text, #334155); }
.undo-button.confirm { background: var(--m-warning-soft, #fff7ed); color: var(--m-warning, #c2410c); }
.undo-button svg { width: 13px; }
.review-button { border: 1px solid var(--m-border-strong, #d5dde8); background: var(--m-bg, #fff); color: var(--m-text, #334155); }
.review-button:hover { border-color: var(--m-primary-border, #93b4f8); background: var(--m-primary-soft, #eff6ff); color: var(--m-primary-hover, #1d4ed8); }
.file-list { padding: 4px 0; }
.file-row { display: flex; width: 100%; height: 34px; align-items: center; gap: 12px; border: 0; background: transparent; padding: 0 12px; color: var(--m-text, #475569); text-align: left; cursor: pointer; }
.file-row:hover { background: var(--m-bg-soft, #f8fafc); }
.file-row>span { min-width: 0; flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font: 11px ui-monospace, SFMono-Regular, Menlo, monospace; }
.file-row code { display: flex; flex: none; gap: 6px; color: var(--m-muted, #64748b); font: 10px ui-monospace, SFMono-Regular, Menlo, monospace; }
.expand-button { display: flex; height: 31px; align-items: center; gap: 4px; border: 0; background: transparent; padding: 0 12px; color: var(--m-muted, #64748b); font-size: 10px; cursor: pointer; }
.expand-button:hover { color: var(--m-primary, #1d4ed8); }
.expand-button svg { width: 12px; }
.undo-error { margin: 0; border-top: 1px solid var(--m-danger-border, #fecaca); background: var(--m-danger-soft, #fef2f2); padding: 8px 12px; color: var(--m-danger, #b91c1c); font-size: 10px; white-space: pre-wrap; }
.change-card.undone { border-color: var(--m-success-border, #bbf7d0); background: color-mix(in srgb, var(--m-success, #16a34a) 9%, var(--m-bg, #fff)); }
.change-card.undone header { border: 0; }
.change-card.undone .summary-icon { background: var(--m-success-soft, #dcfce7); color: var(--m-success, #15803d); }
</style>
