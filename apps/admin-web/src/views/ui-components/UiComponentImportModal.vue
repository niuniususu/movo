<template>
  <n-modal
    :show="show"
    preset="card"
    class="import-modal"
    title="导入组件"
    :bordered="false"
    :style="{ width: '680px', maxWidth: 'calc(100vw - 32px)' }"
    :mask-closable="!importing"
    :closable="!importing"
    :close-on-esc="!importing"
    @update:show="handleShowUpdate"
  >
    <n-tabs v-model:value="activeTab" type="line" class="import-tabs" animated>
      <n-tab-pane name="agent" tab="从 Agent 导入" display-directive="show">
        <p class="import-desc">
          选择一个业务 Agent，把它当前的交互页面导入组件库（优先已发布版本，尚未发布时使用草稿页面）。按 key 去重，已存在的组件会跳过；导入结果会按新增、更新、跳过的数量提示。
        </p>

        <n-alert v-if="loadError" type="error" :bordered="false" class="import-alert">
          <div class="import-alert-row">
            <span>{{ loadError }}</span>
            <n-button text type="primary" size="small" @click="loadAgents">重试</n-button>
          </div>
        </n-alert>

        <template v-else>
          <n-input
            v-model:value="agentKeyword"
            clearable
            size="small"
            placeholder="搜索 Agent 名称、key 或描述"
            class="agent-search"
            :disabled="importing"
          >
            <template #prefix><n-icon :component="SearchOutline" /></template>
          </n-input>

          <div class="agent-list-shell">
            <div v-if="loading && !agents.length" class="agent-loading">
              <div v-for="index in 3" :key="index" class="agent-loading-row">
                <n-skeleton circle :width="18" :height="18" />
                <div class="agent-loading-lines">
                  <n-skeleton text :width="'44%'" />
                  <n-skeleton text :width="'76%'" />
                </div>
              </div>
            </div>
            <div v-else-if="filteredAgents.length" class="agent-list" role="listbox" aria-label="选择要导入的 Agent">
              <button
                v-for="agent in filteredAgents"
                :key="agent.id"
                type="button"
                role="option"
                class="agent-option"
                :class="{ active: selectedAgentId === agent.id }"
                :aria-selected="selectedAgentId === agent.id"
                :disabled="importing"
                @click="selectedAgentId = agent.id"
              >
                <span class="agent-radio" aria-hidden="true"></span>
                <span class="agent-info">
                  <span class="agent-name">{{ agent.name || agent.key || agent.id }}</span>
                  <span class="agent-meta">{{ agent.key || agent.id }}<template v-if="agent.description"> · {{ agent.description }}</template></span>
                </span>
                <span class="agent-status" :class="`agent-status--${agent.status}`">{{ agentStatusLabel(agent.status) }}</span>
              </button>
            </div>
            <div v-else class="agent-empty">
              <n-empty :description="agents.length ? '没有匹配的 Agent' : '还没有可导入的业务 Agent'">
                <template #extra>
                  <span class="agent-empty-hint">
                    {{ agents.length ? '换一个关键词试试。' : '请先在「业务 Agent」中创建并发布带有页面的 Agent。' }}
                  </span>
                </template>
              </n-empty>
            </div>
          </div>

          <div v-if="selectedAgent" class="import-note">
            <template v-if="selectedAgent.publishedVersion > 0">
              将导入「{{ selectedAgent.name || selectedAgent.key }}」已发布的 v{{ selectedAgent.publishedVersion }} 页面
            </template>
            <template v-else>
              该 Agent 尚未发布，将改用当前草稿页面导入（草稿可能还未对外生效）。
            </template>
          </div>

          <n-alert v-if="importError" type="error" :bordered="false" class="import-alert import-alert--bottom">
            {{ importError }}
          </n-alert>
        </template>
      </n-tab-pane>

      <n-tab-pane name="html" tab="导入 HTML" display-directive="show">
        <p class="import-desc">
          选择本地 <code>.html</code> 文件或直接粘贴 HTML，创建新的 HTML 组件（或覆盖同 key 的已有组件）。HTML 以自包含模板为宜，内联样式与脚本；form / component / html 三类都可以直接用 HTML 作为页面。
        </p>

        <div class="html-source-row">
          <n-button secondary size="small" :disabled="importing || readingFile" :loading="readingFile" @click="pickHtmlFile">
            <template #icon><n-icon :component="DocumentTextOutline" /></template>
            选择本地 .html 文件
          </n-button>
          <span class="html-file-name" :title="htmlFileName">{{ htmlFileName || '未选择文件（.html / .htm）' }}</span>
          <input
            ref="fileInputRef"
            type="file"
            accept=".html,.htm,text/html"
            class="html-file-input"
            tabindex="-1"
            aria-hidden="true"
            @change="handleFileChange"
          />
        </div>

        <n-input
          v-model:value="htmlText"
          type="textarea"
          class="html-textarea"
          :autosize="{ minRows: 8, maxRows: 14 }"
          placeholder="粘贴 HTML，例如：<div class=&quot;card&quot;>…</div>"
          :input-props="{ spellcheck: 'false', autocomplete: 'off', 'aria-label': '导入的 HTML 内容' }"
          :disabled="importing || readingFile"
        />
        <div class="html-count-row">
          <span :class="{ 'is-over': htmlText.length > 250000 }">{{ htmlText.length }} 字符 / 上限 250,000</span>
          <span>以 HTML 为准：导入后所有类型都可继续在编辑器里直接改 HTML</span>
        </div>

        <div class="import-grid">
          <label class="import-field">
            <span class="import-label">key <span class="import-optional">可选，留空自动生成</span></span>
            <n-input
              v-model:value="htmlKey"
              size="small"
              placeholder="例如：trip-plan-html"
              :maxlength="48"
              :disabled="importing"
              :input-props="{ spellcheck: 'false', autocomplete: 'off', 'aria-label': '导入组件的 key' }"
            />
          </label>
          <label class="import-field">
            <span class="import-label">名称 name <span class="import-optional">可选</span></span>
            <n-input
              v-model:value="htmlName"
              size="small"
              placeholder="留空则使用 key 或文件名"
              :maxlength="120"
              :disabled="importing"
              :input-props="{ 'aria-label': '导入组件的名称' }"
            />
          </label>
          <div class="import-field">
            <span class="import-label">类型 kind</span>
            <n-radio-group v-model:value="htmlKind" name="uc-import-html-kind" size="small" :disabled="importing" class="import-radio">
              <n-radio-button value="html">HTML html</n-radio-button>
              <n-radio-button value="form">表单 form</n-radio-button>
              <n-radio-button value="component">组件 component</n-radio-button>
            </n-radio-group>
          </div>
          <div class="import-field">
            <span class="import-label">展示方式 display</span>
            <n-radio-group v-model:value="htmlDisplay" name="uc-import-html-display" size="small" :disabled="importing" class="import-radio">
              <n-radio-button value="inline">内嵌 inline</n-radio-button>
              <n-radio-button value="drawer">抽屉 drawer</n-radio-button>
            </n-radio-group>
          </div>
        </div>

        <div class="import-check-row">
          <n-checkbox v-model:checked="overwrite" :disabled="importing">覆盖同 key 的已有组件（overwrite）</n-checkbox>
        </div>

        <n-alert v-if="htmlError" type="error" :bordered="false" class="import-alert import-alert--bottom">
          {{ htmlError }}
        </n-alert>
      </n-tab-pane>

      <n-tab-pane name="json" tab="粘贴 JSON" display-directive="show">
        <p class="import-desc">
          粘贴从组件库「导出 JSON」得到的 <code>movo-ui-component@1</code> bundle（包含 format 与 component），或一个组件对象。导入按组件 key 去重；未勾选覆盖时遇到同 key 会跳过。
        </p>

        <n-input
          v-model:value="jsonText"
          type="textarea"
          class="json-textarea"
          :autosize="{ minRows: 10, maxRows: 18 }"
          placeholder='{"format":"movo-ui-component@1","exportedAt":"…","component":{"key":"trip-plan","name":"行程计划","kind":"html","display":"inline","html":"<div>…</div>"}}'
          :input-props="{ spellcheck: 'false', autocomplete: 'off', 'aria-label': '粘贴的组件 JSON' }"
          :disabled="importing"
        />

        <div class="json-preview-row">
          <span v-if="jsonPreview" class="json-preview">
            已识别：{{ jsonPreview.format }} · key {{ jsonPreview.key }} · {{ jsonPreview.name }} · {{ jsonPreview.kind }}
          </span>
          <span v-else-if="jsonText.trim()" class="json-preview is-muted">尚未解析为对象，请检查 JSON 是否完整。</span>
          <span v-else class="json-preview is-muted">粘贴导出内容后会在这里显示识别摘要。</span>
          <span class="json-count">{{ jsonText.length }} 字符</span>
        </div>

        <div class="import-check-row">
          <n-checkbox v-model:checked="overwrite" :disabled="importing">覆盖同 key 的已有组件（overwrite）</n-checkbox>
        </div>

        <n-alert v-if="jsonError" type="error" :bordered="false" class="import-alert import-alert--bottom">
          {{ jsonError }}
        </n-alert>
      </n-tab-pane>
    </n-tabs>

    <template #footer>
      <n-space justify="end">
        <n-button :disabled="importing" @click="handleShowUpdate(false)">取消</n-button>
        <n-button type="primary" :loading="importing" :disabled="importing || !canSubmit" @click="runImport">
          {{ primaryLabel }}
        </n-button>
      </n-space>
    </template>
  </n-modal>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import {
  NAlert,
  NButton,
  NCheckbox,
  NEmpty,
  NIcon,
  NInput,
  NModal,
  NRadioButton,
  NRadioGroup,
  NSkeleton,
  NSpace,
  NTabPane,
  NTabs,
  useMessage,
} from 'naive-ui';
import { DocumentTextOutline, SearchOutline } from '@vicons/ionicons5';
import { fetchBusinessAgents, type BusinessAgent } from '@/api/business-agents';
import {
  importUiComponent,
  importUiComponentsFromAgent,
  type UiComponentDisplay,
  type UiComponentImportBundle,
  type UiComponentImportPayload,
  type UiComponentImportResult,
  type UiComponentKind,
} from '@/api/ui-components';
import { readUiComponentError } from './uiComponentErrors';

type ImportTab = 'agent' | 'html' | 'json';

const props = defineProps<{ show: boolean; initialTab?: ImportTab }>();
const emit = defineEmits<{
  (e: 'update:show', value: boolean): void;
  (e: 'imported', result: UiComponentImportResult): void;
}>();

const KEY_RE = /^[a-z][a-z0-9_-]{1,47}$/;
const HTML_MAX_CHARS = 250000;
const HTML_FILE_MAX_BYTES = 2 * 1024 * 1024;

const message = useMessage();
const agents = ref<BusinessAgent[]>([]);
const loading = ref(false);
const loadError = ref('');
const loadSequence = ref(0);
const selectedAgentId = ref('');
const agentKeyword = ref('');
const importing = ref(false);
const importError = ref('');

const activeTab = ref<ImportTab>('agent');
const overwrite = ref(false);

const htmlText = ref('');
const htmlKey = ref('');
const htmlName = ref('');
const htmlKind = ref<UiComponentKind>('html');
const htmlDisplay = ref<UiComponentDisplay>('inline');
const htmlFileName = ref('');
const htmlError = ref('');
const readingFile = ref(false);
const fileInputRef = ref<HTMLInputElement | null>(null);

const jsonText = ref('');
const jsonError = ref('');

const selectedAgent = computed(() => agents.value.find((agent) => agent.id === selectedAgentId.value) || null);
const filteredAgents = computed(() => {
  const keyword = agentKeyword.value.trim().toLowerCase();
  if (!keyword) return agents.value;
  return agents.value.filter((agent) =>
    `${agent.name || ''} ${agent.key || ''} ${agent.description || ''}`.toLowerCase().includes(keyword),
  );
});

const canSubmit = computed(() => {
  if (importing.value) return false;
  if (activeTab.value === 'agent') return Boolean(selectedAgentId.value);
  if (activeTab.value === 'html') return Boolean(htmlText.value.trim()) && !readingFile.value;
  return Boolean(jsonText.value.trim());
});

const primaryLabel = computed(() => {
  if (activeTab.value === 'html') return '导入 HTML';
  if (activeTab.value === 'json') return '导入 JSON';
  return '开始导入';
});

interface JsonPreview {
  format: string;
  key: string;
  name: string;
  kind: string;
}

const jsonPreview = computed<JsonPreview | null>(() => {
  const raw = jsonText.value.trim();
  if (!raw) return null;
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return null;
    const record = parsed as Record<string, any>;
    const componentRecord =
      record.component && typeof record.component === 'object' && !Array.isArray(record.component)
        ? (record.component as Record<string, any>)
        : record;
    return {
      format: typeof record.format === 'string' && record.format.trim() ? record.format.trim() : '未标注格式',
      key: String(componentRecord.key ?? '—'),
      name: String(componentRecord.name ?? componentRecord.title ?? '—'),
      kind: String(componentRecord.kind ?? '—'),
    };
  } catch {
    return null;
  }
});

function agentStatusLabel(status: string): string {
  if (status === 'active') return '已启用';
  if (status === 'disabled') return '已停用';
  if (status === 'draft') return '草稿';
  return status || '未知';
}

async function loadAgents(): Promise<void> {
  const seq = ++loadSequence.value;
  loading.value = true;
  loadError.value = '';
  try {
    const rows = await fetchBusinessAgents();
    if (seq !== loadSequence.value) return;
    agents.value = Array.isArray(rows) ? rows : [];
    if (selectedAgentId.value && !agents.value.some((agent) => agent.id === selectedAgentId.value)) {
      selectedAgentId.value = '';
    }
  } catch (error) {
    if (seq !== loadSequence.value) return;
    agents.value = [];
    selectedAgentId.value = '';
    loadError.value = readUiComponentError(error, '加载业务 Agent 失败').message;
  } finally {
    if (seq === loadSequence.value) loading.value = false;
  }
}

watch(
  () => props.show,
  (visible) => {
    if (!visible) return;
    activeTab.value = props.initialTab || 'agent';
    selectedAgentId.value = '';
    agentKeyword.value = '';
    importError.value = '';
    importing.value = false;
    overwrite.value = false;
    htmlText.value = '';
    htmlKey.value = '';
    htmlName.value = '';
    htmlKind.value = 'html';
    htmlDisplay.value = 'inline';
    htmlFileName.value = '';
    htmlError.value = '';
    readingFile.value = false;
    jsonText.value = '';
    jsonError.value = '';
    if (fileInputRef.value) fileInputRef.value.value = '';
    loadAgents();
  },
);

function handleShowUpdate(value: boolean): void {
  if (!value && importing.value) return;
  emit('update:show', value);
}

function pickHtmlFile(): void {
  if (importing.value || readingFile.value) return;
  fileInputRef.value?.click();
}

function deriveKeyFromFilename(filename: string): string {
  const base = filename.replace(/^.*[\\/]/, '').replace(/\.html?$/i, '');
  const candidate = base
    .toLowerCase()
    .replace(/[^a-z0-9_-]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .replace(/-+/g, '-')
    .slice(0, 48);
  return KEY_RE.test(candidate) ? candidate : '';
}

/** Fallback key when neither the user nor the filename yields a valid key. */
function autoHtmlKey(): string {
  const fromFile = htmlFileName.value ? deriveKeyFromFilename(htmlFileName.value) : '';
  if (fromFile) return fromFile;
  const ascii = htmlName.value
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 40);
  if (KEY_RE.test(ascii)) return ascii;
  let hash = 2166136261;
  const seed = `${htmlName.value.trim() || 'html'}:${htmlText.value.length}`;
  for (let index = 0; index < seed.length; index += 1) {
    hash ^= seed.charCodeAt(index);
    hash = Math.imul(hash, 16777619);
  }
  return `html-${(hash >>> 0).toString(36).padStart(6, '0').slice(0, 6)}`;
}

async function handleFileChange(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement | null;
  const file = input?.files && input.files[0] ? input.files[0] : null;
  if (!file) return;
  if (file.size > HTML_FILE_MAX_BYTES) {
    htmlError.value = '文件过大（超过 2 MB），请精简 HTML 后再导入';
    if (input) input.value = '';
    return;
  }
  readingFile.value = true;
  htmlError.value = '';
  try {
    const text = await file.text();
    htmlText.value = text;
    htmlFileName.value = file.name;
    const base = file.name.replace(/^.*[\\/]/, '').replace(/\.html?$/i, '').trim();
    if (base && !htmlName.value.trim()) htmlName.value = base.slice(0, 120);
    if (!htmlKey.value.trim()) htmlKey.value = deriveKeyFromFilename(file.name);
  } catch {
    htmlError.value = '读取本地文件失败，请重试或改用粘贴 HTML';
  } finally {
    readingFile.value = false;
    if (input) input.value = '';
  }
}

async function runImport(): Promise<void> {
  if (importing.value) return;
  if (activeTab.value === 'agent') {
    await runAgentImport();
    return;
  }
  if (activeTab.value === 'html') {
    await runHtmlImport();
    return;
  }
  await runJsonImport();
}

async function runAgentImport(): Promise<void> {
  if (!selectedAgentId.value) return;
  importing.value = true;
  importError.value = '';
  try {
    const result = await importUiComponentsFromAgent(selectedAgentId.value);
    emit('imported', result);
    emit('update:show', false);
  } catch (error) {
    const info = readUiComponentError(error, '从 Agent 导入失败');
    importError.value = info.message;
    message.error(info.message);
  } finally {
    importing.value = false;
  }
}

async function submitImport(payload: UiComponentImportPayload, setError: (message: string) => void, fallback: string): Promise<void> {
  importing.value = true;
  setError('');
  try {
    const result = await importUiComponent(payload);
    emit('imported', result);
    emit('update:show', false);
  } catch (error) {
    const info = readUiComponentError(error, fallback);
    setError(info.message);
    message.error(info.message);
  } finally {
    importing.value = false;
  }
}

async function runHtmlImport(): Promise<void> {
  if (importing.value || readingFile.value) return;
  const html = htmlText.value;
  if (!html.trim()) {
    htmlError.value = '请粘贴 HTML 或选择本地 .html 文件';
    return;
  }
  if (html.length > HTML_MAX_CHARS) {
    htmlError.value = 'HTML 超过 250,000 字符上限，请精简后再导入';
    return;
  }
  const key = htmlKey.value.trim();
  if (key && !KEY_RE.test(key)) {
    htmlError.value = 'key 需以小写字母开头，2–48 位小写字母、数字、- 或 _';
    return;
  }
  // key / name are optional in the UI: the API requires both, so derive fallbacks
  // from the filename or a short hash and fall back to the key for the display name.
  const fileBase = htmlFileName.value.replace(/^.*[\\/]/, '').replace(/\.html?$/i, '').trim();
  const effectiveKey = key || autoHtmlKey();
  const effectiveName = (htmlName.value.trim() || fileBase || effectiveKey).slice(0, 120);
  const payload: UiComponentImportPayload = {
    html,
    key: effectiveKey,
    name: effectiveName,
    kind: htmlKind.value,
    display: htmlDisplay.value,
    overwrite: overwrite.value,
  };
  await submitImport(payload, (text) => { htmlError.value = text; }, '导入 HTML 失败');
}

async function runJsonImport(): Promise<void> {
  if (importing.value) return;
  const raw = jsonText.value.trim();
  if (!raw) {
    jsonError.value = '请粘贴导出的 JSON bundle';
    return;
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    jsonError.value = 'JSON 格式有误，请检查括号、引号或逗号是否完整';
    return;
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    jsonError.value = 'JSON 顶层需为对象（导出 bundle 或组件对象）';
    return;
  }
  const record = parsed as Record<string, any>;
  let bundle: UiComponentImportBundle;
  if (record.format === 'movo-ui-component@1' && record.component && typeof record.component === 'object' && !Array.isArray(record.component)) {
    bundle = { format: 'movo-ui-component@1', component: record.component as Record<string, any> };
  } else if (record.format === undefined && typeof record === 'object' && ('key' in record || 'html' in record)) {
    // Be forgiving: a bare component object is wrapped as a v1 bundle.
    const { id: _id, ...rest } = record;
    bundle = { format: 'movo-ui-component@1', component: rest };
  } else {
    jsonError.value = '仅支持 format 为 movo-ui-component@1 且含 component 的导出 JSON';
    return;
  }
  await submitImport({ bundle, overwrite: overwrite.value }, (text) => { jsonError.value = text; }, '导入 JSON 失败');
}
</script>

<style scoped>
.import-desc {
  margin: 0 0 14px;
  color: #66758f;
  font-size: 13px;
  line-height: 1.7;
}

.import-desc code {
  padding: 1px 5px;
  border-radius: 4px;
  background: #eef3fb;
  color: #3c5a8f;
  font-size: 12px;
}

.import-tabs :deep(.n-tabs-nav) {
  margin-bottom: 4px;
}

.import-alert {
  margin-bottom: 12px;
}

.import-alert--bottom {
  margin-top: 12px;
  margin-bottom: 0;
}

.import-alert-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.agent-search {
  margin-bottom: 10px;
}

.agent-search :deep(svg) {
  width: 16px;
  height: 16px;
  fill: none;
  stroke: currentColor;
  stroke-width: 2;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.agent-list-shell {
  overflow: hidden;
  min-height: 150px;
  max-height: 330px;
  overflow-y: auto;
  border: 1px solid #e5ebf5;
  border-radius: 12px;
  background: #fbfcff;
}

.agent-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 8px;
}

.agent-option {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 10px 12px;
  border: 1px solid transparent;
  border-radius: 9px;
  background: #fff;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
  transition: border-color 0.16s ease, background-color 0.16s ease, box-shadow 0.16s ease;
}

.agent-option:hover:not(:disabled) {
  border-color: #c6d7fb;
  background: #f8faff;
}

.agent-option.active {
  border-color: #94b2ff;
  background: #f1f6ff;
  box-shadow: 0 4px 12px rgba(54, 106, 255, 0.1);
}

.agent-option:disabled {
  cursor: not-allowed;
  opacity: 0.65;
}

.agent-radio {
  flex: none;
  width: 16px;
  height: 16px;
  border: 1.5px solid #b9c7da;
  border-radius: 50%;
  background: #fff;
  position: relative;
}

.agent-option.active .agent-radio {
  border-color: #366aff;
}

.agent-option.active .agent-radio::after {
  content: '';
  position: absolute;
  inset: 3px;
  border-radius: 50%;
  background: #366aff;
}

.agent-info {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

.agent-name {
  overflow: hidden;
  color: #17233d;
  font-size: 13.5px;
  font-weight: 700;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.agent-meta {
  overflow: hidden;
  color: #8794a8;
  font-size: 12px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.agent-status {
  flex: none;
  padding: 2px 8px;
  border-radius: 999px;
  background: #f0f3f8;
  color: #64748b;
  font-size: 11.5px;
  line-height: 1.7;
}

.agent-status--active {
  background: #eaf8f0;
  color: #0f8a5f;
}

.agent-status--disabled {
  background: #f4f5f8;
  color: #8793a5;
}

.agent-status--draft {
  background: #fff5e5;
  color: #c47c0b;
}

.agent-loading {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 16px;
}

.agent-loading-row {
  display: flex;
  align-items: center;
  gap: 12px;
}

.agent-loading-lines {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 7px;
}

.agent-empty {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 170px;
  padding: 18px;
}

.agent-empty-hint {
  color: #8491a5;
  font-size: 12px;
  line-height: 1.65;
}

.import-note {
  margin-top: 11px;
  padding: 8px 11px;
  border-radius: 8px;
  background: #f5f8ff;
  color: #5f7194;
  font-size: 12px;
  line-height: 1.6;
}

.html-source-row {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 10px;
  min-width: 0;
}

.html-file-input {
  display: none;
}

.html-file-name {
  overflow: hidden;
  color: #6c7c95;
  font-size: 12.5px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.html-textarea :deep(textarea),
.json-textarea :deep(textarea) {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12.5px;
  line-height: 1.6;
}

.html-count-row,
.json-preview-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-top: 6px;
  color: #8491a5;
  font-size: 12px;
  line-height: 1.6;
  flex-wrap: wrap;
}

.html-count-row .is-over {
  color: #d54941;
  font-weight: 700;
}

.import-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px 14px;
  margin-top: 12px;
}

.import-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}

.import-label {
  color: #263553;
  font-size: 12.5px;
  font-weight: 700;
}

.import-optional {
  margin-left: 4px;
  color: #98a4b8;
  font-size: 11.5px;
  font-weight: 400;
}

.import-radio {
  flex-wrap: wrap;
}

.import-check-row {
  margin-top: 12px;
}

.json-preview {
  color: #35527f;
  min-width: 0;
  word-break: break-all;
}

.json-preview.is-muted {
  color: #98a4b8;
}

.json-count {
  flex: none;
  color: #98a4b8;
}

@media (max-width: 560px) {
  .import-grid {
    grid-template-columns: 1fr;
  }
}
</style>
