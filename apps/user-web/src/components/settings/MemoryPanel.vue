<script setup lang="ts">
import MemoryLabel from './MemoryLabel.vue'
import productUiExtension from "@movo-product-extension"
import { computed, ref, onMounted } from 'vue'
import { NButton, NInput, NSwitch, NPopconfirm, NSpin } from 'naive-ui'
import { createApiClient } from '../../api/client'
import { getLocale } from '../../composables/i18n'
import { labels } from '../../locales/memory'
import {
  formatMemoryTime, kindLabel, normalizeMemoryState, originLabel, sourceSummary, statusLabel, statusTone,
  type MemoryItem, type MemoryState,
} from './memoryPresentation'

type Action = 'enable' | 'disable' | 'summary' | 'clear'
type ErrorKind = 'error' | 'conflict' | 'invalid'
const api = createApiClient({ baseURL: '/askai-api/api', timeout: 10000 })
const locale = computed(() => getLocale())
const l = computed(() => labels[locale.value])
const state = ref<MemoryState>()
const busy = ref(false)
const error = ref<ErrorKind>()
const editing = ref(false)
const draft = ref('')
const editingItemId = ref<string | null>(null)
const itemDraft = ref('')

function clearEditors() {
  editing.value = false
  draft.value = ''
  editingItemId.value = null
  itemDraft.value = ''
}

async function post(payload: Record<string, unknown>) {
  if (busy.value || !state.value) return false
  busy.value = true
  error.value = undefined
  try {
    const result = await api.post<MemoryState>('/memory', { version: state.value.version, ...payload })
    state.value = normalizeMemoryState(result.data)
    return true
  } catch (e: any) {
    const status = e?.response?.status
    error.value = status === 409 ? 'conflict' : status === 422 ? 'invalid' : 'error'
    return false
  } finally { busy.value = false }
}

async function load() {
  if (busy.value) return
  busy.value = true
  error.value = undefined
  try {
    state.value = normalizeMemoryState((await api.get<MemoryState>('/memory')).data)
    clearEditors()
  } catch { error.value = 'error' }
  finally { busy.value = false }
}

async function sync(action: Action) {
  if (busy.value) return
  const content = action === 'summary' ? draft.value : ''
  if (await post({ action, content })) { editing.value = false; draft.value = '' }
}

function startSummaryEdit() {
  if (!state.value) return
  error.value = undefined
  draft.value = state.value.summary
  editing.value = true
}

function startItemEdit(item: MemoryItem) {
  error.value = undefined
  editingItemId.value = item.id
  itemDraft.value = item.headline
}

function cancelItemEdit() {
  editingItemId.value = null
  itemDraft.value = ''
}

async function saveItem(item: MemoryItem) {
  const content = itemDraft.value.trim()
  if (busy.value || !content || content === item.headline.trim()) return
  if (await post({ action: 'edit_item', item_id: item.id, content })) cancelItemEdit()
}

async function removeItem(item: MemoryItem) {
  if (busy.value) return
  if (await post({ action: 'delete_item', item_id: item.id }) && editingItemId.value === item.id) cancelItemEdit()
}

onMounted(load)
</script>

<template>
  <section class="memory">
    <h3>{{ l.title }}</h3>
    <div v-if="error" role="alert" class="row alert">
      <span>{{ l[error] }}</span>
      <NButton size="small" :disabled="busy" @click="load()">{{ l.refresh }}</NButton>
    </div>
    <NSpin v-if="!state && busy" size="small" />
    <template v-if="state">
      <div class="row">
        <div><MemoryLabel kind="personal">{{ l.enabled }}</MemoryLabel><p>{{ l.hint }}</p></div>
        <NSwitch :value="state.enabled" :disabled="busy || editing || editingItemId !== null" :aria-label="l.enabled"
          @update:value="v => sync(v ? 'enable' : 'disable')" />
      </div>
      <div class="row">
        <div><MemoryLabel kind="summary">{{ l.summary }}</MemoryLabel><p>{{ editing ? l.help : l.description }}</p></div>
        <NButton v-if="!editing" secondary :disabled="busy || editingItemId !== null" @click="startSummaryEdit">{{ l.manage }}</NButton>
      </div>
      <div v-if="editing" class="editor">
        <NInput v-model:value="draft" type="textarea" :aria-label="l.summary" :rows="7" :disabled="busy" :placeholder="l.content" />
        <div class="actions">
          <NButton :disabled="busy" @click="editing = false; draft = ''">{{ l.cancel }}</NButton>
          <NButton type="primary" :loading="busy" :disabled="!draft.trim() || draft === state.summary" @click="sync('summary')">{{ l.save }}</NButton>
        </div>
      </div>
      <p v-if="state.summary && !state.items.length" class="legacy">{{ l.legacy }}</p>
      <div v-if="state.items.length" class="memories">
        <div class="memories-head">
          <MemoryLabel kind="summary">{{ l.itemsTitle }}</MemoryLabel>
          <p>{{ l.itemsHint }}</p>
        </div>
        <article v-for="item in state.items" :key="item.id" class="memory-item">
          <template v-if="editingItemId === item.id">
            <NInput v-model:value="itemDraft" type="textarea" :aria-label="l.editItem" :rows="3" :maxlength="2400"
              :disabled="busy" placeholder="" />
            <p class="hint">{{ l.editHelp }}</p>
            <div class="actions">
              <NButton :disabled="busy" @click="cancelItemEdit">{{ l.cancel }}</NButton>
              <NButton type="primary" :loading="busy" :disabled="!itemDraft.trim() || itemDraft.trim() === item.headline.trim()"
                @click="saveItem(item)">{{ l.save }}</NButton>
            </div>
          </template>
          <template v-else>
            <header class="item-head">
              <div class="pills">
                <span v-if="item.kind" class="pill">{{ kindLabel(item.kind, locale) }}</span>
                <span class="pill">{{ originLabel(item.origin, locale) }}</span>
                <span v-if="item.origin === 'automatic'" class="pill" :class="statusTone(item)">{{ statusLabel(item, locale) }}</span>
                <span v-if="item.edited" class="pill tone-edited">{{ l.edited }}</span>
              </div>
              <div class="item-tools">
                <NButton size="tiny" secondary :disabled="busy || editing" @click="startItemEdit(item)">{{ l.edit }}</NButton>
                <NPopconfirm @positive-click="removeItem(item)">
                  <template #trigger>
                    <NButton size="tiny" secondary type="error" :disabled="busy || editing">{{ l.deleteItem }}</NButton>
                  </template>
                  {{ l.confirmItem }}
                </NPopconfirm>
              </div>
            </header>
            <p class="item-headline">{{ item.headline }}</p>
            <p v-if="item.content && item.content !== item.headline" class="item-detail">{{ item.content }}</p>
            <p v-if="item.episode" class="item-why"><span>{{ l.why }}</span>{{ item.episode }}</p>
            <p v-if="item.origin === 'manual'" class="source-note">{{ l.manualNote }}</p>
            <p v-else-if="item.origin === 'legacy'" class="source-note">{{ l.legacyNote }}</p>
            <p v-else-if="!item.sources.length" class="source-note">{{ l.noSource }}</p>
            <ul v-if="item.sources.length" class="sources">
              <li v-for="(source, index) in item.sources" :key="index" class="source">
                <p class="source-line">{{ sourceSummary(source, locale) }}</p>
                <p v-if="source.episode && source.episode !== item.episode" class="item-why">
                  <span>{{ l.why }}</span>{{ source.episode }}
                </p>
                <p v-if="source.quote" class="quote">“{{ source.quote }}”</p>
              </li>
            </ul>
            <p v-if="item.edited && item.updated" class="item-time">{{ l.updated }} {{ formatMemoryTime(item.updated, locale) }}</p>
          </template>
        </article>
      </div>
      <div class="row">
        <div><MemoryLabel kind="clear">{{ l.clear }}</MemoryLabel><p>{{ l.remove }}</p></div>
        <NPopconfirm @positive-click="sync('clear')">
          <template #trigger>
            <NButton secondary type="error" :disabled="busy || editing || editingItemId !== null || (!state.summary && !state.items.length)">{{ l.delete }}</NButton>
          </template>
          {{ l.confirm }}
        </NPopconfirm>
      </div>
    </template>
    <component :is="productUiExtension.memoryPanel" v-if="productUiExtension.memoryPanel" />
  </section>
</template>

<style scoped>
.memory { font-size: 14px; padding: 4px 0; }
h3 { font-size: 16px; font-weight: 600; margin: 0 0 4px; }
.row { display:flex; align-items:center; justify-content:space-between; gap:24px; padding:18px 0; }
.row + .row, .editor + .row, .memories + .row, .legacy + .row { border-top:1px solid rgba(128,144,165,.22); }
.alert { gap:12px; flex-wrap:wrap; }
p { margin:5px 0 0; opacity:.7; font-size:13px; line-height:1.65; }
.actions { display:flex; justify-content:flex-end; gap:8px; margin:10px 0 16px; }
.legacy { margin:0 0 16px; padding:10px 12px; border-radius:10px; background:rgba(128,144,165,.08); }
.memories { padding:18px 0 4px; border-top:1px solid rgba(128,144,165,.22); }
.memories-head p { margin-top:4px; }
.memory-item { margin-top:12px; padding:14px 16px; border:1px solid rgba(128,144,165,.22); border-radius:12px; background:rgba(128,144,165,.04); }
.item-head { display:flex; align-items:flex-start; justify-content:space-between; gap:12px; }
.pills { display:flex; flex-wrap:wrap; gap:6px; }
.pill { display:inline-flex; align-items:center; padding:2px 8px; border-radius:999px; font-size:12px; line-height:1.6; white-space:nowrap; background:rgba(128,144,165,.12); }
.pill.tone-ok { background:rgba(46,160,100,.16); }
.pill.tone-warn { background:rgba(210,150,30,.18); }
.pill.tone-danger { background:rgba(210,60,60,.16); }
.pill.tone-muted { opacity:.8; }
.pill.tone-edited { background:rgba(55,106,255,.1); color:var(--primary-color, #376aff); }
.item-tools { display:flex; align-items:center; gap:6px; flex:none; }
.item-headline { margin-top:10px; font-size:14px; font-weight:600; line-height:1.6; opacity:1; white-space:pre-wrap; word-break:break-word; }
.item-detail { white-space:pre-wrap; word-break:break-word; }
.item-why { margin-top:6px; opacity:.78; word-break:break-word; }
.item-why span { margin-right:6px; font-weight:600; opacity:.9; }
.source-note { margin-top:8px; font-size:12px; opacity:.55; }
.sources { list-style:none; margin:10px 0 0; padding:0; display:flex; flex-direction:column; gap:8px; }
.source { padding:8px 10px; border-radius:8px; background:rgba(128,144,165,.06); }
.source-line { margin:0; font-size:12.5px; line-height:1.6; opacity:.85; word-break:break-word; }
.quote { margin-top:4px; font-size:12px; opacity:.6; font-style:italic; word-break:break-word; }
.item-time { margin-top:8px; font-size:12px; opacity:.5; }
.hint { margin:8px 0 0; }
</style>