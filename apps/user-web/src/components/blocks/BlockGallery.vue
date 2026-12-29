<script setup lang="ts">
/**
 * MOVO 标准组件陈列墙（Gallery）
 *
 * 独立预览页：不依赖 naive-ui / router / 登录 / API。
 * - 左侧按家族列出 BLOCK_SPECS 的全部标准块；右侧是类型说明、状态矩阵、实时预览、
 *   事件日志与 payload 编辑器（{meta,state,payload,actions}）。
 * - 交互只记录到事件日志，不发起网络请求。
 * - URL `?embed=1` 隐藏大标题与左栏（改为紧凑类型选择器），保留完整功能。
 * - 监听 `movo:block-preview` 消息替换预览；挂载后向父窗口发送 `movo:block-gallery-ready`。
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import type { BlockAction, BlockEnvelope, BlockSubmit } from '../../blocks/types'
import {
  BLOCK_FAMILIES,
  BLOCK_FAMILY_LABELS,
  BLOCK_SPECS,
  BLOCK_STATE_LABELS,
  specOf,
} from '../../blocks/specs'
import { BLOCK_EXAMPLES, buildBlockExample } from '../../blocks/examples'
import { validateBlockEnvelope } from '../../blocks/validate'
import BlockRenderer from './BlockRenderer.vue'

defineOptions({ name: 'BlockGallery' })

/* ------------------------------------------------------------ 初始参数 */

const initialParams = typeof window !== 'undefined' ? new URLSearchParams(window.location.search) : new URLSearchParams()
const isEmbed = initialParams.get('embed') === '1'
const compact = initialParams.get('compact') === '1'

function resolveInitialType(): string {
  const raw = initialParams.get('type') || ''
  return specOf(raw) ? raw : 'task'
}

const initialType = resolveInitialType()
const initialSpec = specOf(initialType)
const requestedInitialState = initialParams.get('state') || ''
const initialState = initialSpec && initialSpec.states.includes(requestedInitialState as never)
  ? requestedInitialState
  : initialType === 'task'
    ? 'running'
    : (initialSpec?.states[0] || 'pending')

const galleryAuthToken = (() => { try { return localStorage.getItem('auth_token') || '' } catch { return '' } })()
const selectedType = ref<string>(initialType)
const current = ref<BlockEnvelope>(buildBlockExample(initialType, initialState))
const editorText = ref<string>(toEditorJson(current.value))
const errors = ref<string[]>([])
const viewMode = ref<'single' | 'all'>(initialParams.get('view') === 'all' ? 'all' : 'single')

interface GalleryEvent {
  id: number
  time: string
  text: string
}
const events = ref<GalleryEvent[]>([])
const logRef = ref<HTMLElement | null>(null)
let eventSeq = 0

/* ------------------------------------------------------------ 派生数据 */

const familyGroups = computed(() =>
  BLOCK_FAMILIES.map((family) => ({
    family,
    label: BLOCK_FAMILY_LABELS[family],
    specs: BLOCK_SPECS.filter((spec) => spec.family === family),
  })).filter((group) => group.specs.length > 0),
)
const totalTypes = BLOCK_SPECS.length
const familyCount = familyGroups.value.length
const totalStates = BLOCK_SPECS.reduce((sum, spec) => sum + spec.states.length, 0)

const currentSpec = computed(() => specOf(current.value.type))
const familyLabel = computed(() => (currentSpec.value ? BLOCK_FAMILY_LABELS[currentSpec.value.family] : '未知家族'))
const currentStates = computed<string[]>(() => (currentSpec.value?.states || []) as string[])
const currentState = computed(() => String(current.value.state || ''))

/* ------------------------------------------------------------ 工具函数 */

function cloneBlock(block: BlockEnvelope): BlockEnvelope {
  return JSON.parse(JSON.stringify(block)) as BlockEnvelope
}

function toEditorJson(block: BlockEnvelope): string {
  return JSON.stringify(
    {
      meta: block.meta || {},
      state: block.state,
      payload: block.payload,
      actions: block.actions || [],
    },
    null,
    2,
  )
}

function stateLabel(state: string): string {
  return BLOCK_STATE_LABELS[state] || state
}

function nowLabel(): string {
  const d = new Date()
  return [d.getHours(), d.getMinutes(), d.getSeconds()].map((n) => String(n).padStart(2, '0')).join(':')
}

function safeJson(value: unknown): string {
  try {
    const text = JSON.stringify(value === undefined ? {} : value)
    return text.length > 800 ? text.slice(0, 800) + '…' : text
  } catch {
    return '{}'
  }
}

function pushEvent(text: string): void {
  events.value.push({ id: ++eventSeq, time: nowLabel(), text })
  if (events.value.length > 80) events.value.splice(0, events.value.length - 80)
  void nextTick(() => {
    if (logRef.value) logRef.value.scrollTop = logRef.value.scrollHeight
  })
}

/* ------------------------------------------------------------ 全部示例缓存 */

const allExampleCache = new Map<string, BlockEnvelope>()
function exampleOf(type: string): BlockEnvelope {
  let cached = allExampleCache.get(type)
  if (!cached) {
    const source = BLOCK_EXAMPLES[type]
    cached = source ? cloneBlock(source) : buildBlockExample(type)
    allExampleCache.set(type, cached)
  }
  return cached
}

/* ------------------------------------------------------------ 切换与编辑 */

function selectType(type: string): void {
  const spec = specOf(type)
  if (!spec) return
  const block = buildBlockExample(type, spec.states[0])
  current.value = block
  selectedType.value = type
  errors.value = []
  editorText.value = toEditorJson(block)
  viewMode.value = 'single'
}

function openTypeFromAll(type: string): void {
  selectType(type)
}

function onSelectChange(event: Event): void {
  const target = event.target as HTMLSelectElement | null
  if (target && specOf(target.value)) selectType(target.value)
}

function setState(state: string): void {
  const type = current.value.type
  const block = buildBlockExample(type, state)
  current.value = block
  selectedType.value = type
  errors.value = []
  editorText.value = toEditorJson(block)
}

function restoreExample(): void {
  const type = current.value.type
  const spec = specOf(type)
  const state = currentState.value
  const nextState = spec && spec.states.includes(state as never) ? state : spec?.states[0]
  const block = buildBlockExample(type, nextState)
  current.value = block
  errors.value = []
  editorText.value = toEditorJson(block)
}

function toggleAllView(): void {
  viewMode.value = viewMode.value === 'all' ? 'single' : 'all'
}

function applyEditor(): void {
  let parsed: any
  try {
    parsed = JSON.parse(editorText.value)
  } catch (err) {
    errors.value = ['JSON 解析失败：' + (err instanceof Error ? err.message : String(err))]
    return
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    errors.value = ['JSON 根节点必须是对象，形如 { "meta": {}, "state": "…", "payload": {}, "actions": [] }']
    return
  }
  // 编辑器只暴露 meta/state/payload/actions；id/type/family/seq 等信封字段沿用当前块。
  const candidate = {
    ...current.value,
    meta: parsed.meta,
    state: parsed.state,
    payload: parsed.payload,
    actions: parsed.actions,
  } as BlockEnvelope
  const result = validateBlockEnvelope(candidate)
  if (!result.ok) {
    errors.value = result.errors.length ? result.errors : ['校验失败：未知原因']
    return
  }
  errors.value = []
  current.value = candidate
  selectedType.value = candidate.type
}

/* ------------------------------------------------------------ 预览事件 */

function describeAction(action: BlockAction): string {
  switch (action.kind) {
    case 'open_artifact':
      return 'action: open_artifact ' + (action.artifactId || '')
    case 'export_artifact':
      return 'action: export_artifact ' + (action.artifactId || '') + (action.format ? ' ' + action.format : '')
    case 'send_prompt':
      return 'action: send_prompt ' + (action.prompt || '')
    case 'open_url':
      return 'action: open_url ' + (action.url || '')
    case 'copy':
      return 'action: copy ' + (action.text || '')
    case 'open_panel':
      return 'action: open_panel ' + (action.panel?.kind || '') + (action.panel?.title ? ' ' + action.panel.title : '')
    case 'dismiss':
      return 'action: dismiss ' + action.key
    default:
      return 'action: ' + String((action as any).kind || 'unknown') + ' ' + String(action.key || '')
  }
}

function onAction(action: BlockAction, _block?: BlockEnvelope): void {
  if (!action || typeof action !== 'object') return
  pushEvent(describeAction(action).trim())
}

function onSubmit(payload: BlockSubmit, _block?: BlockEnvelope): void {
  if (!payload || typeof payload !== 'object') return
  const actionKey = payload.actionKey || 'submit'
  pushEvent('submit: ' + actionKey + ' ' + safeJson(payload.values ?? {}))
}

/* ------------------------------------------------------------ 父页面消息 */

function onWindowMessage(event: MessageEvent): void {
  const data: any = event.data
  if (!data || typeof data !== 'object' || data.type !== 'movo:block-preview') return
  let block: any = data.block
  if (typeof block === 'string') {
    try {
      block = JSON.parse(block)
    } catch (err) {
      console.warn('[block-gallery] 忽略无法解析的 movo:block-preview block：', err)
      return
    }
  }
  const result = validateBlockEnvelope(block)
  if (!result.ok) {
    console.warn('[block-gallery] 忽略非法的 movo:block-preview 消息：', result.errors)
    return
  }
  const next = block as BlockEnvelope
  current.value = next
  selectedType.value = next.type
  errors.value = []
  editorText.value = toEditorJson(next)
  viewMode.value = 'single'
  pushEvent('preview: ' + next.type + ' ' + next.id)
}

onMounted(() => {
  window.addEventListener('message', onWindowMessage)
  void nextTick(() => {
    try {
      window.parent.postMessage({ type: 'movo:block-gallery-ready' }, '*')
    } catch {
      /* ignore */
    }
  })
})

onBeforeUnmount(() => {
  window.removeEventListener('message', onWindowMessage)
})
</script>

<template>
  <div class="block-gallery" :class="{ 'is-embed': isEmbed, 'is-compact': compact }">
    <div class="gallery-inner">
      <header v-if="!isEmbed" class="gallery-header">
        <div class="gallery-header__copy">
          <div class="gallery-eyebrow">MOVO · BLOCK GALLERY</div>
          <h1 class="gallery-title">MOVO 标准组件陈列墙</h1>
          <p class="gallery-subtitle">
            业务只配主题、文案与动作，AI 运行时只填数据与文案；每个块可切换状态并编辑 payload 验证。
          </p>
        </div>
        <div class="gallery-stats" aria-label="标准块统计">
          <div class="stat"><strong>{{ totalTypes }}</strong><span>标准块</span></div>
          <div class="stat"><strong>{{ familyCount }}</strong><span>大族</span></div>
          <div class="stat"><strong>{{ totalStates }}</strong><span>状态示例</span></div>
        </div>
      </header>

      <div v-if="isEmbed && !compact" class="embed-toolbar">
        <span class="embed-brand">MOVO 标准组件陈列墙</span>
        <label class="embed-label" for="gallery-type-select">类型</label>
        <select
          id="gallery-type-select"
          class="type-select"
          :value="selectedType"
          aria-label="选择标准块类型"
          @change="onSelectChange"
        >
          <optgroup v-for="group in familyGroups" :key="group.family" :label="group.label">
            <option v-for="spec in group.specs" :key="spec.type" :value="spec.type">
              {{ spec.name }} · {{ spec.type }}
            </option>
          </optgroup>
        </select>
        <span class="embed-count">{{ totalTypes }} 个类型 · {{ familyCount }} 大族 · {{ totalStates }} 状态示例</span>
        <button
          type="button"
          class="toggle-btn embed-toggle"
          :class="{ 'is-active': viewMode === 'all' }"
          :aria-pressed="viewMode === 'all'"
          @click="toggleAllView"
        >
          {{ viewMode === 'all' ? '返回单块视图' : '全部类型' }}
        </button>
      </div>

      <div class="gallery-layout" :class="{ 'is-embed': isEmbed }">
        <aside v-if="!isEmbed" class="gallery-sidebar" aria-label="标准块类型导航">
          <div class="sidebar-head">
            <span class="sidebar-title">标准块类型</span>
            <span class="sidebar-count">{{ totalTypes }}</span>
          </div>
          <nav class="sidebar-nav">
            <section v-for="group in familyGroups" :key="group.family" class="sidebar-group">
              <h2 class="sidebar-group__title">
                <span>{{ group.label }}</span>
                <span class="sidebar-group__count">{{ group.specs.length }}</span>
              </h2>
              <ul class="sidebar-list">
                <li v-for="spec in group.specs" :key="spec.type">
                  <button
                    type="button"
                    class="type-item"
                    :class="{ 'is-active': viewMode === 'single' && selectedType === spec.type }"
                    :aria-current="viewMode === 'single' && selectedType === spec.type ? 'true' : undefined"
                    :data-gallery-type="spec.type"
                    @click="selectType(spec.type)"
                  >
                    <span class="type-item__name">{{ spec.name }}</span>
                    <code class="type-item__code">{{ spec.type }}</code>
                  </button>
                </li>
              </ul>
            </section>
          </nav>
        </aside>

        <main class="gallery-main">
          <template v-if="viewMode === 'single'">
            <section v-if="!compact" class="panel type-overview" aria-label="当前标准块">
              <div class="type-overview__head">
                <div class="type-overview__copy">
                  <div class="type-overview__meta">
                    <span class="family-chip">{{ familyLabel }}</span>
                    <code class="type-code">{{ current.type }}</code>
                  </div>
                  <h2 class="type-name">{{ currentSpec?.name || current.type }}</h2>
                  <p class="type-summary">{{ currentSpec?.summary || '未知标准块类型' }}</p>
                </div>
                <button
                  v-if="!isEmbed"
                  type="button"
                  class="toggle-btn"
                  @click="toggleAllView"
                >
                  全部类型
                </button>
              </div>
              <div class="state-matrix">
                <span class="state-matrix__label">状态矩阵</span>
                <div class="state-chips" role="group" aria-label="切换块状态">
                  <button
                    v-for="state in currentStates"
                    :key="state"
                    type="button"
                    class="state-chip"
                    :class="{ 'is-active': currentState === state }"
                    :aria-pressed="currentState === state"
                    :data-gallery-state="state"
                    @click="setState(state)"
                  >
                    <span class="state-chip__dot" aria-hidden="true"></span>
                    <span>{{ stateLabel(state) }}</span>
                    <code>{{ state }}</code>
                  </button>
                </div>
              </div>
            </section>

            <section class="panel preview-panel" aria-label="实时预览">
              <div v-if="!compact" class="panel-head">
                <div>
                  <h3 class="panel-title">实时预览</h3>
                  <p class="panel-hint">交互只记录到下方事件日志，不会发起网络请求</p>
                </div>
                <code class="preview-id" :title="current.id">{{ current.id }}</code>
              </div>
              <div class="preview-stage" data-gallery-preview>
                <BlockRenderer :block="current" context="gallery" :auth-token="galleryAuthToken" @action="onAction" @submit="onSubmit" />
              </div>
            </section>

            <section v-if="!compact" class="panel event-panel" aria-label="事件日志">
              <div class="panel-head panel-head--compact">
                <div>
                  <h3 class="panel-title">事件日志</h3>
                  <p class="panel-hint">记录预览中的 action / submit，不发送任何请求</p>
                </div>
                <button type="button" class="text-btn" :disabled="!events.length" @click="events = []">清空</button>
              </div>
              <div
                ref="logRef"
                class="event-log"
                data-gallery-event-log
                role="log"
                aria-live="polite"
                aria-label="预览事件日志"
              >
                <p v-if="!events.length" class="event-empty">
                  还没有事件。点击预览里的按钮、提交交互或切换状态后再来看这里。
                </p>
                <div v-for="ev in events" :key="ev.id" class="event-line">
                  <span class="event-time">{{ ev.time }}</span>
                  <code class="event-text">{{ ev.text }}</code>
                </div>
              </div>
            </section>

            <section v-if="!compact" class="panel editor-panel" aria-label="Payload 编辑">
              <div class="panel-head">
                <div>
                  <h3 class="panel-title">Payload 编辑</h3>
                  <p class="panel-hint">
                    编辑 meta / state / payload / actions 后点击「应用修改」，校验通过才会替换当前预览
                  </p>
                </div>
                <div class="editor-actions">
                  <button type="button" class="btn btn--ghost" @click="restoreExample">恢复示例</button>
                  <button type="button" class="btn btn--primary" @click="applyEditor">应用修改</button>
                </div>
              </div>
              <textarea
                v-model="editorText"
                class="editor"
                data-gallery-editor
                spellcheck="false"
                autocomplete="off"
                autocapitalize="off"
                aria-label="标准块 JSON 编辑区"
              ></textarea>
              <div v-if="errors.length" class="errors" data-gallery-errors role="alert">
                <p class="errors__title">校验未通过，当前预览未改动（{{ errors.length }} 项）</p>
                <ul class="errors__list">
                  <li v-for="(err, i) in errors" :key="i">{{ err }}</li>
                </ul>
              </div>
              <p v-else class="editor-tip">
                提示：<code>state</code> 可改成任意共享状态词；<code>payload</code> 必须保持为对象；<code>actions</code> 最多 8 个。
              </p>
            </section>
          </template>

          <section v-else class="all-view" data-gallery-all aria-label="全部类型示例">
            <div class="all-view__head">
              <div>
                <h2 class="all-title">全部类型 · 示例总览</h2>
                <p class="all-subtitle">
                  按家族展示全部 {{ totalTypes }} 个标准块的默认示例，点击任意卡片进入编辑视图
                </p>
              </div>
              <button type="button" class="toggle-btn is-active" @click="viewMode = 'single'">返回单块视图</button>
            </div>
            <section v-for="group in familyGroups" :key="group.family" class="all-group">
              <div class="all-group__head">
                <h3 class="all-group__title">{{ group.label }}</h3>
                <code class="all-group__key">{{ group.family }}</code>
                <span class="all-group__count">{{ group.specs.length }} 个类型</span>
              </div>
              <div class="all-grid">
                <article
                  v-for="spec in group.specs"
                  :key="spec.type"
                  class="all-card"
                  role="button"
                  tabindex="0"
                  :aria-label="`查看 ${spec.name}（${spec.type}）示例`"
                  :data-gallery-card="spec.type"
                  @click="openTypeFromAll(spec.type)"
                  @keydown.enter.prevent="openTypeFromAll(spec.type)"
                  @keydown.space.prevent="openTypeFromAll(spec.type)"
                >
                  <header class="all-card__head">
                    <div class="all-card__titles">
                      <h4 class="all-card__name">{{ spec.name }}</h4>
                      <code class="all-card__type">{{ spec.type }}</code>
                    </div>
                    <span class="all-card__go" aria-hidden="true">编辑 →</span>
                  </header>
                  <p class="all-card__summary">{{ spec.summary }}</p>
                  <div class="all-card__preview" aria-hidden="true" inert>
                    <BlockRenderer :block="exampleOf(spec.type)" context="gallery" :auth-token="galleryAuthToken" />
                  </div>
                </article>
              </div>
            </section>
          </section>
        </main>
      </div>

      <footer v-if="!isEmbed" class="gallery-footer">
        <span>MOVO 标准块协议 v1 · {{ totalTypes }} 个类型 / {{ familyCount }} 大族 / {{ totalStates }} 个状态示例</span>
        <span>示例数据均为演示用途 · 不发起任何网络请求</span>
      </footer>
    </div>
  </div>
</template>

<style scoped>
/* ---------- 基础与全局（仅陈列墙页面使用） ---------- */
:global(html),
:global(body) {
  margin: 0;
  padding: 0;
  background: #f6f7f9;
}

.block-gallery {
  box-sizing: border-box;
  min-height: 100vh;
  padding: 28px 24px 36px;
  background: #f6f7f9;
  color: #1f2937;
  font-family: 'PingFang SC', 'Microsoft YaHei', 'Segoe UI', system-ui, -apple-system, sans-serif;
  font-size: 14px;
  line-height: 1.5;
  -webkit-font-smoothing: antialiased;
}

.block-gallery *,
.block-gallery *::before,
.block-gallery *::after {
  box-sizing: border-box;
}

.block-gallery button,
.block-gallery select,
.block-gallery textarea {
  font-family: inherit;
}

.gallery-inner {
  max-width: 1280px;
  margin: 0 auto;
}

/* embed 模式：隐藏大标题与左栏，收紧留白，保留完整功能 */
.block-gallery.is-embed {
  padding: 12px 14px 18px;
}

.block-gallery.is-embed .gallery-inner {
  max-width: 1400px;
}

/* ---------- 顶部标题区 ---------- */
.gallery-header {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 20px 28px;
  flex-wrap: wrap;
  margin-bottom: 18px;
  padding: 24px 28px;
  background: #ffffff;
  border: 1px solid #e5e9f0;
  border-radius: 18px;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
}

.gallery-header__copy {
  min-width: 0;
}

.gallery-eyebrow {
  margin-bottom: 8px;
  color: #2563eb;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.14em;
}

.gallery-title {
  margin: 0;
  color: #0f172a;
  font-size: 27px;
  font-weight: 700;
  line-height: 1.3;
  letter-spacing: -0.01em;
}

.gallery-subtitle {
  max-width: 720px;
  margin: 9px 0 0;
  color: #64748b;
  font-size: 13.5px;
  line-height: 1.65;
}

.gallery-stats {
  display: flex;
  gap: 10px;
  flex: none;
}

.stat {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  min-width: 78px;
  padding: 10px 14px;
  background: #f8fafc;
  border: 1px solid #eef2f7;
  border-radius: 12px;
}

.stat strong {
  color: #0f172a;
  font-size: 20px;
  font-weight: 700;
  line-height: 1.25;
  font-variant-numeric: tabular-nums;
}

.stat span {
  margin-top: 2px;
  color: #64748b;
  font-size: 11.5px;
  white-space: nowrap;
}

/* ---------- embed 工具条 ---------- */
.embed-toolbar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 12px;
  margin-bottom: 12px;
  padding: 10px 14px;
  background: #ffffff;
  border: 1px solid #e5e9f0;
  border-radius: 12px;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.03);
}

.embed-brand {
  color: #0f172a;
  font-size: 13.5px;
  font-weight: 700;
  white-space: nowrap;
}

.embed-label {
  color: #64748b;
  font-size: 12px;
  white-space: nowrap;
}

.type-select {
  height: 32px;
  max-width: 100%;
  padding: 0 28px 0 10px;
  color: #1f2937;
  font-size: 12.5px;
  background-color: #ffffff;
  border: 1px solid #dbe2ec;
  border-radius: 8px;
  cursor: pointer;
}

.type-select:focus-visible {
  outline: 2px solid #2563eb;
  outline-offset: 1px;
}

.embed-count {
  color: #94a3b8;
  font-size: 11.5px;
  white-space: nowrap;
}

.embed-toggle {
  margin-left: auto;
}

/* ---------- 通用按钮 ---------- */
.toggle-btn {
  flex: none;
  padding: 7px 14px;
  color: #334155;
  font-size: 12.5px;
  font-weight: 600;
  background: #ffffff;
  border: 1px solid #dbe2ec;
  border-radius: 9px;
  cursor: pointer;
  transition: background-color 0.15s ease, border-color 0.15s ease, color 0.15s ease;
}

.toggle-btn:hover {
  background: #f8fafc;
  border-color: #cbd5e1;
}

.toggle-btn.is-active {
  color: #1d4ed8;
  background: #eff6ff;
  border-color: #bfdbfe;
}

.toggle-btn:focus-visible,
.btn:focus-visible,
.text-btn:focus-visible,
.type-item:focus-visible,
.state-chip:focus-visible,
.all-card:focus-visible {
  outline: 2px solid #2563eb;
  outline-offset: 2px;
}

.btn {
  padding: 7px 15px;
  font-size: 12.5px;
  font-weight: 600;
  line-height: 1.5;
  border: 1px solid transparent;
  border-radius: 8px;
  cursor: pointer;
  transition: background-color 0.15s ease, border-color 0.15s ease, color 0.15s ease;
}

.btn--primary {
  color: #ffffff;
  background: #2563eb;
  border-color: #2563eb;
}

.btn--primary:hover {
  background: #1d4ed8;
  border-color: #1d4ed8;
}

.btn--ghost {
  color: #334155;
  background: #ffffff;
  border-color: #dbe2ec;
}

.btn--ghost:hover {
  background: #f8fafc;
  border-color: #cbd5e1;
}

.text-btn {
  padding: 4px 8px;
  color: #2563eb;
  font-size: 12px;
  font-weight: 600;
  background: transparent;
  border: 1px solid transparent;
  border-radius: 6px;
  cursor: pointer;
}

.text-btn:hover:not(:disabled) {
  background: #eff6ff;
}

.text-btn:disabled {
  color: #cbd5e1;
  cursor: default;
}

/* ---------- 两栏布局 ---------- */
.gallery-layout {
  display: grid;
  grid-template-columns: 260px minmax(0, 1fr);
  gap: 18px;
  align-items: start;
}

.gallery-layout.is-embed {
  grid-template-columns: minmax(0, 1fr);
  gap: 12px;
}

/* ---------- 左栏 ---------- */
.gallery-sidebar {
  position: sticky;
  top: 20px;
  align-self: start;
  max-height: calc(100vh - 40px);
  overflow: auto;
  padding: 14px 10px 16px;
  background: #ffffff;
  border: 1px solid #e5e9f0;
  border-radius: 16px;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
  scrollbar-width: thin;
}

.sidebar-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 2px 10px 10px;
  border-bottom: 1px solid #eef2f7;
}

.sidebar-title {
  color: #0f172a;
  font-size: 13px;
  font-weight: 700;
  letter-spacing: 0.01em;
}

.sidebar-count {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 24px;
  height: 20px;
  padding: 0 6px;
  color: #475569;
  font-size: 11px;
  font-weight: 600;
  background: #f1f5f9;
  border-radius: 999px;
  font-variant-numeric: tabular-nums;
}

.sidebar-nav {
  padding-top: 6px;
}

.sidebar-group + .sidebar-group {
  margin-top: 10px;
}

.sidebar-group__title {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 0;
  padding: 6px 10px 4px;
  color: #64748b;
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.02em;
}

.sidebar-group__count {
  color: #94a3b8;
  font-weight: 500;
  font-variant-numeric: tabular-nums;
}

.sidebar-list {
  margin: 0;
  padding: 0;
  list-style: none;
}

.type-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  width: 100%;
  padding: 7px 10px;
  color: #334155;
  font-size: 13px;
  text-align: left;
  background: transparent;
  border: 0;
  border-radius: 8px;
  cursor: pointer;
  transition: background-color 0.12s ease, color 0.12s ease;
}

.type-item:hover {
  background: #f1f5f9;
}

.type-item.is-active {
  color: #1d4ed8;
  font-weight: 600;
  background: #eff6ff;
  box-shadow: inset 3px 0 0 #2563eb;
}

.type-item__name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.type-item__code {
  flex: none;
  color: #94a3b8;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 10.5px;
}

.type-item.is-active .type-item__code {
  color: #60a5fa;
}

/* ---------- 右栏 ---------- */
.gallery-main {
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-width: 0;
}

.panel {
  padding: 18px 20px;
  background: #ffffff;
  border: 1px solid #e5e9f0;
  border-radius: 16px;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
  min-width: 0;
}

.type-overview__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}

.type-overview__copy {
  min-width: 0;
}

.type-overview__meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.family-chip {
  display: inline-flex;
  align-items: center;
  padding: 2px 9px;
  color: #4338ca;
  font-size: 11.5px;
  font-weight: 600;
  background: #eef2ff;
  border-radius: 999px;
}

.type-code {
  padding: 2px 7px;
  color: #475569;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11.5px;
  background: #f1f5f9;
  border-radius: 6px;
}

.type-name {
  margin: 10px 0 4px;
  color: #0f172a;
  font-size: 20px;
  font-weight: 700;
  line-height: 1.35;
}

.type-summary {
  margin: 0;
  color: #64748b;
  font-size: 13.5px;
  line-height: 1.6;
}

.state-matrix {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px 12px;
  margin-top: 16px;
  padding-top: 14px;
  border-top: 1px dashed #e2e8f0;
}

.state-matrix__label {
  flex: none;
  color: #64748b;
  font-size: 12px;
  font-weight: 600;
}

.state-chips {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px;
}

.state-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 10px;
  color: #475569;
  font-size: 12px;
  line-height: 1.4;
  background: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 999px;
  cursor: pointer;
  transition: background-color 0.12s ease, border-color 0.12s ease, color 0.12s ease;
}

.state-chip:hover {
  background: #f8fafc;
  border-color: #cbd5e1;
}

.state-chip code {
  color: #94a3b8;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 10.5px;
}

.state-chip__dot {
  width: 6px;
  height: 6px;
  flex: none;
  background: currentColor;
  border-radius: 50%;
  opacity: 0.55;
}

.state-chip.is-active {
  color: #ffffff;
  background: #2563eb;
  border-color: #2563eb;
  box-shadow: 0 1px 2px rgba(37, 99, 235, 0.25);
}

.state-chip.is-active code {
  color: rgba(255, 255, 255, 0.78);
}

.state-chip.is-active .state-chip__dot {
  opacity: 1;
}

/* ---------- 预览 / 日志 / 编辑 ---------- */
.panel-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.panel-head--compact {
  align-items: center;
}

.panel-title {
  margin: 0;
  color: #0f172a;
  font-size: 15px;
  font-weight: 700;
  line-height: 1.4;
}

.panel-hint {
  margin: 3px 0 0;
  color: #94a3b8;
  font-size: 12px;
  line-height: 1.55;
}

.preview-id {
  max-width: 100%;
  padding: 3px 8px;
  overflow: hidden;
  color: #64748b;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11px;
  text-overflow: ellipsis;
  white-space: nowrap;
  background: #f8fafc;
  border: 1px solid #eef2f7;
  border-radius: 6px;
}

.preview-stage {
  min-height: 120px;
  margin-top: 14px;
  padding: 16px;
  overflow: hidden;
  background: #f8fafc;
  border: 1px solid #eef2f7;
  border-radius: 12px;
}

.event-log {
  min-height: 52px;
  max-height: 168px;
  margin-top: 12px;
  padding: 10px 12px;
  overflow: auto;
  color: #e2e8f0;
  background: #0f172a;
  border-radius: 10px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  line-height: 1.75;
  scrollbar-width: thin;
}

.event-empty {
  margin: 0;
  color: #94a3b8;
  font-family: 'PingFang SC', 'Microsoft YaHei', 'Segoe UI', system-ui, sans-serif;
  font-size: 12px;
  line-height: 1.6;
}

.event-line {
  display: flex;
  gap: 10px;
  align-items: baseline;
}

.event-time {
  flex: none;
  color: #64748b;
  font-variant-numeric: tabular-nums;
}

.event-text {
  min-width: 0;
  color: #a5f3fc;
  font-family: inherit;
  white-space: pre-wrap;
  word-break: break-word;
}

.editor-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.editor {
  display: block;
  width: 100%;
  min-height: 320px;
  max-height: 560px;
  margin-top: 12px;
  padding: 12px 14px;
  resize: vertical;
  color: #0f172a;
  background: #fbfcfe;
  border: 1px solid #dbe2ec;
  border-radius: 10px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  line-height: 1.65;
  tab-size: 2;
  outline: none;
  transition: border-color 0.15s ease, box-shadow 0.15s ease;
}

.editor:focus {
  border-color: #60a5fa;
  box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.12);
}

.errors {
  margin-top: 12px;
  padding: 10px 14px;
  color: #991b1b;
  font-size: 12.5px;
  line-height: 1.6;
  background: #fef2f2;
  border: 1px solid #fecaca;
  border-radius: 10px;
}

.errors__title {
  margin: 0 0 4px;
  font-weight: 600;
}

.errors__list {
  margin: 0;
  padding-left: 18px;
}

.errors__list li {
  margin: 2px 0;
  word-break: break-word;
}

.editor-tip {
  margin: 10px 0 0;
  color: #94a3b8;
  font-size: 12px;
  line-height: 1.6;
}

.editor-tip code {
  padding: 1px 5px;
  color: #475569;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11px;
  background: #f1f5f9;
  border-radius: 4px;
}

/* ---------- 全部类型视图 ---------- */
.all-view {
  display: flex;
  flex-direction: column;
  gap: 18px;
  min-width: 0;
}

.all-view__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
  padding: 18px 20px;
  background: #ffffff;
  border: 1px solid #e5e9f0;
  border-radius: 16px;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
}

.all-title {
  margin: 0 0 4px;
  color: #0f172a;
  font-size: 18px;
  font-weight: 700;
  line-height: 1.4;
}

.all-subtitle {
  margin: 0;
  color: #64748b;
  font-size: 12.5px;
  line-height: 1.6;
}

.all-group {
  padding: 16px 18px 18px;
  background: #ffffff;
  border: 1px solid #e5e9f0;
  border-radius: 16px;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
}

.all-group__head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 10px;
  margin-bottom: 12px;
}

.all-group__title {
  margin: 0;
  color: #0f172a;
  font-size: 15px;
  font-weight: 700;
}

.all-group__key {
  padding: 1px 6px;
  color: #64748b;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 10.5px;
  background: #f1f5f9;
  border-radius: 5px;
}

.all-group__count {
  margin-left: auto;
  color: #94a3b8;
  font-size: 12px;
}

.all-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
  gap: 14px;
}

.all-card {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
  padding: 12px 12px 10px;
  background: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  cursor: pointer;
  transition: border-color 0.15s ease, box-shadow 0.15s ease, transform 0.15s ease;
}

.all-card:hover {
  border-color: #93c5fd;
  box-shadow: 0 4px 14px rgba(37, 99, 235, 0.08);
  transform: translateY(-1px);
}

.all-card__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.all-card__titles {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 4px 8px;
  min-width: 0;
}

.all-card__name {
  margin: 0;
  color: #0f172a;
  font-size: 14px;
  font-weight: 700;
  line-height: 1.45;
}

.all-card__type {
  color: #94a3b8;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 10.5px;
}

.all-card__go {
  flex: none;
  color: #2563eb;
  font-size: 11.5px;
  font-weight: 600;
}

.all-card__summary {
  margin: 0;
  color: #64748b;
  font-size: 12px;
  line-height: 1.55;
}

.all-card__preview {
  position: relative;
  max-height: 400px;
  margin-top: 2px;
  padding-top: 6px;
  overflow: hidden;
  border-top: 1px dashed #eef2f7;
  pointer-events: none;
  user-select: none;
  -webkit-mask-image: linear-gradient(to bottom, #000 calc(100% - 22px), transparent);
  mask-image: linear-gradient(to bottom, #000 calc(100% - 22px), transparent);
}

/* ---------- 页脚 ---------- */
.gallery-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 6px 18px;
  margin-top: 20px;
  padding: 0 4px;
  color: #94a3b8;
  font-size: 11.5px;
  line-height: 1.6;
}

/* ---------- 响应式：窄屏堆叠 ---------- */
@media (max-width: 960px) {
  .block-gallery {
    padding: 18px 14px 28px;
  }

  .gallery-layout {
    grid-template-columns: minmax(0, 1fr);
  }

  .gallery-sidebar {
    position: static;
    max-height: 280px;
  }

  .gallery-header {
    padding: 20px 20px;
  }

  .gallery-title {
    font-size: 23px;
  }

  .gallery-stats {
    width: 100%;
  }

  .stat {
    flex: 1;
    min-width: 0;
  }

  .embed-toggle {
    margin-left: 0;
  }
}

@media (max-width: 640px) {
  .block-gallery {
    padding: 12px 10px 22px;
  }

  .block-gallery.is-embed {
    padding: 8px 8px 14px;
  }

  .panel {
    padding: 14px 14px;
  }

  .all-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .embed-brand {
    width: 100%;
  }

  .embed-count {
    width: 100%;
  }

  .preview-stage {
    padding: 10px;
  }
}

/* 仅渲染标准块本身：供管理端配置预览 iframe 嵌入（?embed=1&compact=1&type=...&state=...） */
.block-gallery.is-compact {
  min-height: 100vh;
  padding: 0;
  background: #ffffff;
}

.block-gallery.is-compact .gallery-inner {
  max-width: none;
}

.block-gallery.is-compact .gallery-layout {
  display: block;
}

.block-gallery.is-compact .gallery-main {
  display: block;
}

.block-gallery.is-compact .panel.preview-panel {
  padding: 0;
  border: 0;
  border-radius: 0;
  background: #ffffff;
  box-shadow: none;
}

.block-gallery.is-compact .preview-stage {
  min-height: 0;
  margin: 0;
  padding: 10px;
  border: 0;
  border-radius: 0;
  background: #ffffff;
  overflow: visible;
}

@media (prefers-reduced-motion: reduce) {
  .block-gallery *,
  .block-gallery *::before,
  .block-gallery *::after {
    transition: none !important;
  }
}

</style>
