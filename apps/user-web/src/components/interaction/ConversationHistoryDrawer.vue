<script setup lang="ts">
/**
 * Standard "对话历史" drawer.
 *
 *  - 历史会话: this user's conversations (title / last preview / time); clicking
 *    one asks the host to switch to it.
 *  - 本对话: an outline of the user turns in the open conversation; clicking
 *    one scrolls the thread to that turn.
 *
 * Both are platform capabilities, independent of any business agent.
 */
import { computed, ref, watch } from 'vue'
import { NDrawer, NDrawerContent } from 'naive-ui'
import { listSessionsPaged, type SessionSummary } from '../../api/sessions'
import { formatAppTime } from '../../composables/appTimezone'
import { describeUserMessage } from '../chat/machineMessageSummary'
import { parseInteractionSubmission } from './interactionSubmission'

const props = defineProps<{
  show: boolean
  messages: any[]
  sessionId?: string
  userId?: string
  mainId?: string
  authToken?: string
}>()

const emit = defineEmits<{
  (e: 'update:show', value: boolean): void
  (e: 'select-session', id: string): void
  (e: 'jump-turn', index: number): void
  (e: 'new-chat'): void
}>()

const tab = ref<'sessions' | 'turns'>('sessions')
const loading = ref(false)
const failed = ref(false)
const sessions = ref<SessionSummary[]>([])
let loadSeq = 0

async function loadSessions(): Promise<void> {
  if (!props.userId || !props.authToken) { sessions.value = []; failed.value = false; return }
  const seq = ++loadSeq
  loading.value = true
  failed.value = false
  try {
    const page = await listSessionsPaged(props.userId, props.mainId, { limit: 30 }, props.authToken)
    if (seq !== loadSeq) return
    sessions.value = page.items
  } catch {
    if (seq === loadSeq) failed.value = true
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}

watch(() => props.show, (show) => {
  // Refresh on every open so a conversation created after the first look appears.
  if (show) void loadSessions()
})

watch(() => [props.userId, props.authToken, props.mainId] as const, () => {
  sessions.value = []
})

function sessionTitle(s: SessionSummary): string {
  return s.title?.trim() || '未命名对话'
}
function sessionTime(s: SessionSummary): string {
  return formatAppTime(s.last_message_at || s.updated_at, '')
}
function chooseSession(id: string): void {
  if (id && id !== props.sessionId) emit('select-session', id)
  emit('update:show', false)
}

function startNewChat(): void {
  emit('update:show', false)
  emit('new-chat')
}

interface TurnEntry { index: number; no: number; label: string; time: string; submitted: boolean }
const turns = computed<TurnEntry[]>(() => {
  const out: TurnEntry[] = []
  const list = props.messages || []
  list.forEach((msg, index) => {
    if (!msg || msg.role !== 'user' || msg.question_answer) return
    if (!String(msg.content || '').trim()) return
    const submission = parseInteractionSubmission(msg.content)
    // One shared, leak-free summary for every machine-shaped user message:
    // [路书批注] / [块提交] / [交互页提交] / [组件操作] / [A2UI action] / raw HTML.
    const label = describeUserMessage(String(msg.content), 90)
    out.push({
      index,
      no: out.length + 1,
      label,
      time: formatAppTime(msg.created_at || '', ''),
      submitted: Boolean(submission),
    })
  })
  return out
})
function chooseTurn(index: number): void {
  emit('update:show', false)
  emit('jump-turn', index)
}
</script>

<template>
  <n-drawer
    :show="show"
    placement="right"
    :width="'min(92vw, 400px)'"
    class="movo-history-drawer"
    @update:show="(value: boolean) => emit('update:show', value)"
  >
    <n-drawer-content title="对话历史" closable body-content-style="padding: 0; overflow: hidden;">
      <div class="chd" data-conversation-history>
        <div class="chd-new-wrap">
          <button type="button" class="chd-new" data-history-new-chat @click="startNewChat">
            <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M12 5v14M5 12h14" />
            </svg>
            <span>新建会话</span>
          </button>
        </div>
        <div class="chd-tabs" role="tablist">
          <button type="button" role="tab" class="chd-tab" :class="{ 'is-active': tab === 'sessions' }" :aria-selected="tab === 'sessions'" data-history-tab="sessions" @click="tab = 'sessions'">历史会话</button>
          <button type="button" role="tab" class="chd-tab" :class="{ 'is-active': tab === 'turns' }" :aria-selected="tab === 'turns'" data-history-tab="turns" @click="tab = 'turns'">本对话<span class="chd-count">{{ turns.length }}</span></button>
        </div>

        <div v-if="tab === 'sessions'" class="chd-list" data-history-sessions>
          <div v-if="loading && !sessions.length" class="chd-note">正在加载历史会话…</div>
          <div v-else-if="failed" class="chd-note">加载失败 <button type="button" class="chd-link" @click="loadSessions">重试</button></div>
          <div v-else-if="!sessions.length" class="chd-note">还没有历史会话</div>
          <button
            v-for="s in sessions"
            :key="s.id"
            type="button"
            class="chd-session"
            :class="{ 'is-current': s.id === sessionId }"
            :data-history-session="s.id"
            @click="chooseSession(s.id)"
          >
            <span class="chd-session__top">
              <span class="chd-session__title" :title="sessionTitle(s)">{{ sessionTitle(s) }}</span>
              <span v-if="s.id === sessionId" class="chd-current">当前</span>
            </span>
            <span v-if="s.last_message_preview" class="chd-session__preview">{{ s.last_message_preview }}</span>
            <span class="chd-session__meta">{{ sessionTime(s) }}<template v-if="s.message_count"> · {{ s.message_count }} 条消息</template></span>
          </button>
        </div>

        <div v-else class="chd-list" data-history-turns>
          <div v-if="!turns.length" class="chd-note">这条对话还没有消息</div>
          <button
            v-for="turn in turns"
            :key="turn.index"
            type="button"
            class="chd-turn"
            :data-history-turn="turn.index"
            :title="turn.label"
            @click="chooseTurn(turn.index)"
          >
            <span class="chd-turn__no">{{ turn.no }}</span>
            <span class="chd-turn__body">
              <span class="chd-turn__label">{{ turn.label }}</span>
              <span v-if="turn.time" class="chd-turn__time">{{ turn.time }}</span>
            </span>
          </button>
        </div>
      </div>
    </n-drawer-content>
  </n-drawer>
</template>

<style scoped>
.chd { height: calc(100vh - 64px); display: flex; flex-direction: column; background: #fff; color: #0f172a; font-size: 13px; }
.chd-new-wrap { flex: none; padding: 12px 12px 0; }
.chd-new { display: flex; align-items: center; justify-content: center; gap: 6px; width: 100%; height: 38px; padding: 0 12px; border: 1px solid #2563eb; border-radius: 10px; background: #2563eb; color: #fff; font: inherit; font-size: 13px; font-weight: 600; cursor: pointer; transition: background .15s, border-color .15s; }
.chd-new:hover { background: #1d4ed8; border-color: #1d4ed8; }
.chd-new:focus-visible { outline: 2px solid rgba(37, 99, 235, .45); outline-offset: 2px; }
.chd-tabs { display: flex; gap: 4px; padding: 8px 12px 0; border-bottom: 1px solid #e2e8f0; flex: none; }
.chd-tab { border: 0; background: transparent; padding: 8px 10px 9px; font: inherit; font-size: 13px; color: #64748b; cursor: pointer; border-bottom: 2px solid transparent; margin-bottom: -1px; }
.chd-tab.is-active { color: #2563eb; border-bottom-color: #2563eb; font-weight: 600; }
.chd-count { display: inline-block; margin-left: 5px; padding: 0 6px; border-radius: 999px; background: #f1f5f9; color: #64748b; font-size: 11px; font-weight: 500; }
.chd-list { flex: 1; overflow-y: auto; padding: 8px 8px 24px; }
.chd-note { padding: 40px 16px; text-align: center; color: #64748b; font-size: 12.5px; }
.chd-link { border: 0; background: transparent; color: #2563eb; cursor: pointer; font: inherit; text-decoration: underline; }
.chd-session, .chd-turn { display: flex; width: 100%; text-align: left; border: 0; background: transparent; border-radius: 10px; cursor: pointer; font: inherit; color: inherit; }
.chd-session { flex-direction: column; gap: 3px; padding: 10px 10px; margin-bottom: 2px; }
.chd-session:hover, .chd-turn:hover { background: #f8fafc; }
.chd-session.is-current { background: #eff6ff; }
.chd-session__top { display: flex; align-items: center; gap: 6px; min-width: 0; width: 100%; }
.chd-session__title { flex: 1; min-width: 0; font-weight: 600; font-size: 13px; color: #1e293b; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.chd-current { flex: none; font-size: 10.5px; color: #2563eb; background: #dbeafe; border-radius: 999px; padding: 1px 7px; }
.chd-session__preview { width: 100%; color: #64748b; font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.chd-session__meta { color: #94a3b8; font-size: 11px; }
.chd-turn { gap: 10px; align-items: flex-start; padding: 9px 10px; margin-bottom: 2px; }
.chd-turn__no { flex: none; display: inline-grid; place-items: center; min-width: 22px; height: 22px; padding: 0 4px; border-radius: 6px; background: #f1f5f9; color: #64748b; font-size: 11px; font-weight: 600; margin-top: 1px; }
.chd-turn__body { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.chd-turn__label { color: #1e293b; font-size: 12.5px; line-height: 1.45; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; overflow-wrap: anywhere; }
.chd-turn__time { color: #94a3b8; font-size: 11px; }
</style>
