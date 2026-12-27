<template>
  <n-drawer
    :show="show"
    :width="drawerWidth"
    placement="right"
    :mask-closable="!saving"
    :close-on-esc="!saving"
    :auto-focus="false"
    @update:show="handleShowUpdate"
  >
    <n-drawer-content
      class="editor-drawer"
      :title="isEditing ? '编辑组件' : '新建组件'"
      :closable="!saving"
      :native-scrollbar="true"
      body-content-style="padding: 0"
    >
      <div ref="editorBodyRef" class="editor-layout">
        <div class="editor-columns">
          <div class="editor-main">
            <div class="editor-intro">
              <span class="editor-intro-icon"><n-icon :component="LayersOutline" /></span>
              <div>
                <h2>{{ isEditing ? '编辑组件定义' : '创建一个可复用组件' }}</h2>
                <p>组件库是 Agent 页面配置的统一来源；保存后可在业务 Agent 的页面配置中复用。</p>
              </div>
            </div>

            <n-alert v-if="errorMessage" type="error" :bordered="false" class="editor-alert" closable @close="errorMessage = ''">
              {{ errorMessage }}
            </n-alert>

            <section class="editor-section">
              <div class="section-heading">
                <h3>基本信息</h3>
                <span>名称、标识与展示方式</span>
              </div>
              <div class="form-grid">
                <label class="form-field">
                  <span class="field-label">名称 <i class="required">*</i></span>
                  <n-input
                    v-model:value="form.name"
                    placeholder="例如：行程需求表单"
                    :maxlength="120"
                    :disabled="saving"
                    @update:value="handleNameUpdate"
                  />
                  <span v-if="fieldErrors.name" class="field-error">{{ fieldErrors.name }}</span>
                  <span v-else class="field-hint">展示在组件库卡片与 Agent 页面中的名称</span>
                </label>
                <label class="form-field">
                  <span class="field-label">展示标题 <span class="field-optional">title · 可选</span></span>
                  <n-input v-model:value="form.title" placeholder="留空则使用名称" :maxlength="200" :disabled="saving" />
                  <span class="field-hint">作为 Agent 页面标题展示；留空时回退为名称</span>
                </label>

                <label class="form-field">
                  <span class="field-label">key <i class="required">*</i></span>
                  <n-input
                    v-model:value="form.key"
                    placeholder="trip-request-form"
                    :maxlength="48"
                    :disabled="saving || isEditing"
                    :input-props="{ spellcheck: 'false', autocomplete: 'off' }"
                    @update:value="handleKeyUpdate"
                  />
                  <span v-if="fieldErrors.key" class="field-error">{{ fieldErrors.key }}</span>
                  <span v-else-if="isEditing" class="field-hint">key 创建后不可修改</span>
                  <span v-else class="field-hint">小写字母开头，2–48 位小写字母、数字、- 或 _</span>
                </label>
                <div class="form-field">
                  <span class="field-label">层级 layer</span>
                  <n-select v-model:value="form.layer" :options="layerOptions" :disabled="saving" />
                  <span class="field-hint">L2 业务公共组件，L3 业务专属组件</span>
                </div>

                <div class="form-field">
                  <span class="field-label">类型 kind</span>
                  <n-radio-group v-model:value="form.kind" name="uc-editor-kind" size="small" :disabled="saving" class="kind-radio">
                    <n-radio-button value="form">表单 form</n-radio-button>
                    <n-radio-button value="component">组件 component</n-radio-button>
                    <n-radio-button value="html">HTML html</n-radio-button>
                  </n-radio-group>
                  <span class="field-hint">表单用 schema 定义字段；组件用 actions 定义动作；HTML 为完整页面模板</span>
                </div>
                <div class="form-field">
                  <span class="field-label">展示方式 display</span>
                  <n-radio-group v-model:value="form.display" name="uc-editor-display" size="small" :disabled="saving" class="display-radio">
                    <n-radio-button value="inline">内嵌 inline</n-radio-button>
                    <n-radio-button value="drawer">抽屉 drawer</n-radio-button>
                  </n-radio-group>
                  <span class="field-hint">Agent 页面以什么方式呈现</span>
                </div>
                <div class="form-field">
                  <span class="field-label">页面有效期 ttlSeconds</span>
                  <n-input
                    v-model:value="form.ttlSecondsText"
                    clearable
                    placeholder="留空默认 1800（秒）"
                    :maxlength="5"
                    :disabled="saving"
                    :input-props="{ inputmode: 'numeric', autocomplete: 'off', spellcheck: 'false', 'aria-label': '页面有效期 ttlSeconds' }"
                    @update:value="handleTtlUpdate"
                  />
                  <span class="field-hint">整数秒，范围 5–86400；留空使用默认 1800 秒（30 分钟）</span>
                </div>

                <label class="form-field span-2">
                  <span class="field-label">描述 <span class="field-optional">可选</span></span>
                  <n-input
                    v-model:value="form.description"
                    type="textarea"
                    :autosize="{ minRows: 2, maxRows: 5 }"
                    placeholder="说明这个组件解决什么问题、在什么场景使用"
                    :maxlength="2000"
                    :disabled="saving"
                  />
                </label>

                <label class="form-field span-2">
                  <span class="field-label">标签 <span class="field-optional">逗号分隔</span></span>
                  <n-input v-model:value="form.tagsText" placeholder="例如：行程, 表单, 需求收集" :disabled="saving" />
                  <span class="field-hint">{{ parsedTagsPreview || '用标签帮助检索与归类组件' }}</span>
                </label>
              </div>
            </section>

            <section v-if="form.kind === 'form'" class="editor-section">
              <div class="section-heading">
                <h3>表单字段 <span class="section-count">{{ form.fields.length }}</span></h3>
                <span>schema.fields</span>
              </div>
              <p class="section-hint">
                字段会保存到 <code>schema.fields</code>；select 与 checkbox 需填写选项，可写成 <code>value=显示文案</code> 自定义展示文案。
              </p>
              <div v-if="form.fields.length" class="schema-table">
                <div class="schema-head">
                  <span>字段名 name</span>
                  <span>中文标签 label</span>
                  <span>类型 type</span>
                  <span class="center">必填</span>
                  <span></span>
                </div>
                <div v-for="(field, index) in form.fields" :key="field.uid" class="schema-row">
                  <div class="schema-grid">
                    <n-input
                      v-model:value="field.name"
                      size="small"
                      placeholder="fieldName"
                      :maxlength="64"
                      :disabled="saving"
                      :input-props="{ spellcheck: 'false', 'aria-label': '字段名' }"
                    />
                    <n-input
                      v-model:value="field.label"
                      size="small"
                      placeholder="中文标签"
                      :maxlength="120"
                      :disabled="saving"
                      :input-props="{ 'aria-label': '中文标签' }"
                    />
                    <n-select v-model:value="field.type" size="small" :options="fieldTypeOptions" :disabled="saving" />
                    <n-switch v-model:value="field.required" size="small" :disabled="saving" aria-label="是否必填" />
                    <n-button
                      quaternary
                      circle
                      size="small"
                      class="row-remove"
                      :disabled="saving"
                      title="删除字段"
                      aria-label="删除字段"
                      @click="removeField(index)"
                    >
                      <template #icon><n-icon :component="TrashOutline" /></template>
                    </n-button>
                  </div>
                  <div v-if="field.type === 'select' || field.type === 'checkbox'" class="schema-options-row">
                    <span class="options-label">选项</span>
                    <n-input
                      v-model:value="field.optionsText"
                      size="small"
                      placeholder="例如：leisure=休闲, business=商务"
                      :disabled="saving"
                      :input-props="{ 'aria-label': '字段选项' }"
                    />
                  </div>
                  <div v-else-if="field.type === 'file'" class="schema-options-row">
                    <span class="options-label">文件</span>
                    <span class="options-note">文件字段的选项（accept / maxFiles 等）会原样保留。</span>
                  </div>
                </div>
              </div>
              <div v-else class="inline-empty">还没有字段。添加字段后，右侧会即时生成表单预览。</div>
              <n-button class="add-row-btn" secondary dashed :disabled="saving || form.fields.length >= 200" @click="addField">
                <template #icon><n-icon :component="AddOutline" /></template>
                添加字段
              </n-button>
            </section>

            <section v-if="form.kind === 'component'" class="editor-section">
              <div class="section-heading">
                <h3>组件动作 <span class="section-count">{{ form.actions.length }}</span></h3>
                <span>actions</span>
              </div>
              <p class="section-hint">
                定义组件可以发出的动作（emit）以及随动作提交的字段；字段值为给用户看的文案，如 <code>instruction → 修改要求</code>。
              </p>
              <div v-if="form.actions.length" class="action-editor-list">
                <div v-for="(action, actionIndex) in form.actions" :key="action.uid" class="action-editor">
                  <div class="action-editor-head">
                    <span class="action-index">动作 {{ actionIndex + 1 }}</span>
                    <n-button quaternary size="small" :disabled="saving" @click="removeAction(actionIndex)">
                      <template #icon><n-icon :component="TrashOutline" /></template>
                      删除动作
                    </n-button>
                  </div>
                  <div class="action-fields-inline">
                    <label class="mini-field">
                      <span class="mini-label">动作名 name <i class="required">*</i></span>
                      <n-input
                        v-model:value="action.name"
                        size="small"
                        placeholder="confirm"
                        :maxlength="64"
                        :disabled="saving"
                        :input-props="{ spellcheck: 'false', 'aria-label': '动作名' }"
                      />
                    </label>
                    <label class="mini-field">
                      <span class="mini-label">按钮文案 label <i class="required">*</i></span>
                      <n-input
                        v-model:value="action.label"
                        size="small"
                        placeholder="确认提交"
                        :maxlength="60"
                        :disabled="saving"
                        :input-props="{ 'aria-label': '按钮文案' }"
                      />
                    </label>
                  </div>
                  <div class="action-fields-block">
                    <div class="action-fields-head">
                      <span class="mini-label">附带字段 <span class="field-optional">fields · 键值映射</span></span>
                      <n-button text type="primary" size="small" :disabled="saving || action.fields.length >= 30" @click="addActionField(action)">
                        <template #icon><n-icon :component="AddOutline" /></template>
                        添加字段
                      </n-button>
                    </div>
                    <div v-if="action.fields.length" class="action-field-rows">
                      <div v-for="(field, fieldIndex) in action.fields" :key="field.uid" class="action-field-row">
                        <n-input
                          v-model:value="field.key"
                          size="small"
                          placeholder="字段名，如 instruction"
                          :maxlength="64"
                          :disabled="saving"
                          :input-props="{ spellcheck: 'false', 'aria-label': '动作字段名' }"
                        />
                        <n-input
                          v-model:value="field.value"
                          size="small"
                          placeholder="展示文案，如 修改要求"
                          :maxlength="120"
                          :disabled="saving"
                          :input-props="{ 'aria-label': '动作字段文案' }"
                        />
                        <n-button
                          quaternary
                          circle
                          size="small"
                          class="row-remove"
                          :disabled="saving"
                          title="删除附带字段"
                          aria-label="删除附带字段"
                          @click="removeActionField(action, fieldIndex)"
                        >
                          <template #icon><n-icon :component="CloseOutline" /></template>
                        </n-button>
                      </div>
                    </div>
                    <p v-else class="action-fields-empty">该动作不附带字段，将直接以空负载触发。</p>
                  </div>
                </div>
              </div>
              <div v-else class="inline-empty">还没有动作。添加动作后，右侧会显示内置的动作预览。</div>
              <n-button class="add-row-btn" secondary dashed :disabled="saving || form.actions.length >= 20" @click="addAction">
                <template #icon><n-icon :component="AddOutline" /></template>
                添加动作
              </n-button>
            </section>

            <section class="editor-section">
              <div class="section-heading">
                <h3>HTML 源码 <span class="field-optional">form / component / html 均可用</span></h3>
                <span>iframe srcdoc</span>
              </div>
              <p class="section-hint html-source-note">
                <strong>以 HTML 为准，所有类型都可直接编辑 HTML。</strong>
                form、component、html 三类共用这份源码：填写后实时预览与 Agent 页面都以它为准，留空时才回退到 schema / actions 的内置只读预览。
                建议使用自包含 HTML（内联样式与脚本），不要引用外链脚本或样式。HTML 为空时可保存并查看内置只读预览，但绑定为 Agent 页面时需要填写 HTML。
              </p>
              <div class="form-field html-field">
                <span class="sr-only">HTML 模板内容</span>
                <n-input
                  v-model:value="form.html"
                  type="textarea"
                  class="html-input"
                  :autosize="{ minRows: 10, maxRows: 28 }"
                  placeholder="<div>…</div>"
                  :input-props="{ spellcheck: 'false', autocomplete: 'off', 'aria-label': 'HTML 模板内容' }"
                  :disabled="saving"
                />
              </div>
              <div class="html-foot">
                <span :class="{ 'field-error': htmlChars > 250000 }">{{ htmlChars }} 字符 / 上限 250,000</span>
                <span v-if="htmlChars > 250000" class="field-error">HTML 超过 250,000 字符上限，请精简</span>
                <span v-if="form.html.trim()">已填写 HTML，预览以它为准</span>
                <span v-else>留空：将展示内置只读预览</span>
              </div>
            </section>
          </div>

          <aside class="editor-preview">
            <div class="preview-head-row">
              <div class="preview-head-title"><span class="live-dot"></span>实时预览</div>
              <n-tag size="small" :bordered="false" type="info" round>沙箱 iframe</n-tag>
            </div>
            <p class="preview-sub">随左侧内容即时刷新，仅用于查看效果。</p>
            <div class="preview-frame-shell">
              <iframe
                :srcdoc="editorPreviewHtml"
                sandbox="allow-scripts allow-forms"
                referrerpolicy="no-referrer"
                title="组件实时预览"
                class="preview-frame"
              ></iframe>
            </div>
          </aside>
        </div>
      </div>

      <template #footer>
        <div class="editor-footer">
          <span class="editor-footer-hint">保存后可前往业务 Agent 的页面配置中复用</span>
          <n-space :size="10">
            <n-button
              :disabled="saving || exporting || !isEditing"
              :loading="exporting"
              :title="isEditing ? '导出当前已保存的组件 JSON' : '先保存组件后再导出 JSON'"
              @click="exportCurrent"
            >
              导出 JSON
            </n-button>
            <n-button :disabled="saving" @click="requestClose">取消</n-button>
            <n-button type="primary" :loading="saving" :disabled="saving" @click="saveComponent">
              {{ isEditing ? '保存修改' : '创建组件' }}
            </n-button>
          </n-space>
        </div>
      </template>
    </n-drawer-content>
  </n-drawer>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, reactive, ref, watch } from 'vue';
import {
  NAlert,
  NButton,
  NDrawer,
  NDrawerContent,
  NIcon,
  NInput,
  NRadioButton,
  NRadioGroup,
  NSelect,
  NSpace,
  NSwitch,
  NTag,
  useMessage,
} from 'naive-ui';
import { AddOutline, CloseOutline, LayersOutline, TrashOutline } from '@vicons/ionicons5';
import {
  createUiComponent,
  exportUiComponent,
  updateUiComponent,
  type UiComponent,
  type UiComponentAction,
  type UiComponentDisplay,
  type UiComponentDraft,
  type UiComponentInput,
  type UiComponentKind,
  type UiComponentLayer,
  type UiComponentSchemaField,
} from '@/api/ui-components';
import { buildPreviewHtml, type UiComponentPreviewSource } from './previewHtml';
import { readUiComponentError } from './uiComponentErrors';

const props = defineProps<{
  show: boolean;
  /** A saved library component (edit mode) or an unsaved draft such as an AI-generated one (create mode). */
  component: UiComponent | UiComponentDraft | null;
  /** Existing component keys, used to keep auto-generated / duplicate keys unique. */
  existingKeys?: string[];
}>();

const emit = defineEmits<{
  (e: 'update:show', value: boolean): void;
  (e: 'saved', component: UiComponent, mode: 'create' | 'edit'): void;
}>();

interface FormFieldRow {
  uid: number;
  name: string;
  label: string;
  type: string;
  required: boolean;
  optionsText: string;
  extra: Record<string, any>;
}

interface ActionFieldRow {
  uid: number;
  key: string;
  value: string;
}

interface ActionRow {
  uid: number;
  name: string;
  label: string;
  fields: ActionFieldRow[];
}

interface EditorForm {
  name: string;
  title: string;
  key: string;
  kind: UiComponentKind;
  display: UiComponentDisplay;
  layer: UiComponentLayer;
  description: string;
  tagsText: string;
  html: string;
  /** Kept as text so the input can be left blank (backend default 1800s). */
  ttlSecondsText: string;
  fields: FormFieldRow[];
  actions: ActionRow[];
}

const KEY_RE = /^[a-z][a-z0-9_-]{1,47}$/;
const FIELD_NAME_RE = /^[A-Za-z_][A-Za-z0-9_.-]{0,63}$/;
const ACTION_NAME_RE = /^[A-Za-z][A-Za-z0-9_.:-]{0,63}$/;
const BASE_FIELD_TYPES = ['text', 'textarea', 'number', 'date', 'select', 'checkbox', 'file'] as const;
const FIELD_TYPE_LABELS: Record<string, string> = {
  text: '文本 text',
  textarea: '多行文本 textarea',
  number: '数字 number',
  date: '日期 date',
  select: '下拉单选 select',
  checkbox: '多选 checkbox',
  file: '文件 file',
};

const message = useMessage();
const drawerWidth = 'min(1120px, 97vw)';
const layerOptions = [
  { label: 'L2 · 业务公共', value: 'L2' },
  { label: 'L3 · 业务专属', value: 'L3' },
];

let uidSeed = 0;
function nextUid(): number {
  uidSeed += 1;
  return uidSeed;
}

const editingId = ref('');
const isEditing = computed(() => Boolean(editingId.value));
const saving = ref(false);
const exporting = ref(false);
const errorMessage = ref('');
const fieldErrors = reactive({ name: '', key: '' });
const keyTouched = ref(false);
const editorBodyRef = ref<HTMLElement | null>(null);
const schemaExtras = ref<Record<string, any>>({});
const sourceHadSchema = ref(false);
let occupiedKeySet = new Set<string>();
let autoKeyMode: 'slug' | 'hash' | '' = '';

const form = reactive<EditorForm>({
  name: '',
  title: '',
  key: '',
  kind: 'form',
  display: 'inline',
  layer: 'L3',
  description: '',
  tagsText: '',
  html: '',
  ttlSecondsText: '',
  fields: [],
  actions: [],
});

function emptyForm(): EditorForm {
  return {
    name: '',
    title: '',
    key: '',
    kind: 'form',
    display: 'inline',
    layer: 'L3',
    description: '',
    tagsText: '',
    html: '',
    ttlSecondsText: '',
    fields: [],
    actions: [],
  };
}

/* -------------------------------------------------------------------------- */
/* Normalization between API shapes and editor rows                            */
/* -------------------------------------------------------------------------- */

function optionsToText(options: unknown): string {
  if (!Array.isArray(options)) return '';
  return options
    .map((option) => {
      if (typeof option === 'string') return option;
      if (!option || typeof option !== 'object') return '';
      const value = String((option as any).value ?? '').trim();
      const label = String((option as any).label ?? '').trim();
      if (!value && !label) return '';
      if (label && label !== value) return `${value}=${label}`;
      return value || label;
    })
    .filter(Boolean)
    .join(', ');
}

function parseOptionsText(rawText: string): Array<{ value: string; label: string }> {
  const options: Array<{ value: string; label: string }> = [];
  for (const chunk of rawText.split(/[,，\n]/)) {
    const entry = chunk.trim();
    if (!entry) continue;
    let separator = entry.indexOf('=');
    if (separator < 0) separator = entry.indexOf('＝');
    let value = entry;
    let label = entry;
    if (separator > 0) {
      value = entry.slice(0, separator).trim();
      label = entry.slice(separator + 1).trim() || value;
    }
    if (value) options.push({ value, label });
  }
  return options;
}

function fieldRowFromSource(rawField: any): FormFieldRow {
  const type = typeof rawField.type === 'string' && rawField.type.trim() ? rawField.type.trim() : 'text';
  const extra: Record<string, any> = { ...rawField };
  delete extra.name;
  delete extra.label;
  delete extra.type;
  delete extra.required;
  delete extra.options;
  if (type === 'file' && rawField.options !== undefined) {
    // File fields use an options object (accept / maxFiles) instead of a choice array.
    extra.options = rawField.options;
  }
  return {
    uid: nextUid(),
    name: String(rawField.name ?? ''),
    label: String(rawField.label ?? ''),
    type,
    required: rawField.required === true,
    optionsText: type === 'file' ? '' : optionsToText(rawField.options),
    extra,
  };
}

function actionRowsFromSource(rawActions: any): ActionRow[] {
  if (!Array.isArray(rawActions)) return [];
  return rawActions
    .filter((rawAction) => rawAction && typeof rawAction === 'object')
    .map((rawAction) => {
      const rawFields =
        rawAction.fields && typeof rawAction.fields === 'object' && !Array.isArray(rawAction.fields)
          ? Object.entries(rawAction.fields)
          : [];
      return {
        uid: nextUid(),
        name: String(rawAction.name ?? ''),
        label: String(rawAction.label ?? ''),
        fields: rawFields.map(([key, value]) => ({
          uid: nextUid(),
          key,
          value: typeof value === 'string' ? value : String(value ?? ''),
        })),
      };
    });
}

function isActiveFieldRow(row: FormFieldRow): boolean {
  return Boolean(row.name.trim() || row.label.trim());
}

function isActiveActionFieldRow(row: ActionFieldRow): boolean {
  return Boolean(row.key.trim() || row.value.trim());
}

function isActiveActionRow(row: ActionRow): boolean {
  return Boolean(row.name.trim() || row.label.trim() || row.fields.some(isActiveActionFieldRow));
}

function composeField(row: FormFieldRow): UiComponentSchemaField {
  const field: UiComponentSchemaField = {
    ...row.extra,
    name: row.name.trim(),
    label: row.label.trim() || row.name.trim(),
    type: row.type,
    required: row.required,
  };
  if (row.type === 'file') {
    if (row.extra.options !== undefined) field.options = row.extra.options;
    else delete field.options;
  } else {
    delete field.options;
    const options = parseOptionsText(row.optionsText);
    if (options.length) field.options = options;
  }
  return field;
}

function composeAction(row: ActionRow): UiComponentAction {
  const fields: Record<string, string> = {};
  for (const fieldRow of row.fields) {
    const key = fieldRow.key.trim();
    if (key) fields[key] = fieldRow.value.trim();
  }
  const action: UiComponentAction = { name: row.name.trim(), label: row.label.trim() };
  if (Object.keys(fields).length) action.fields = fields;
  return action;
}

function parseTags(input: string): string[] {
  const seen = new Set<string>();
  const tags: string[] = [];
  for (const chunk of input.split(/[,，\n]/)) {
    const tag = chunk.trim();
    if (!tag || seen.has(tag)) continue;
    seen.add(tag);
    tags.push(tag);
  }
  return tags;
}

/* -------------------------------------------------------------------------- */
/* Key generation                                                              */
/* -------------------------------------------------------------------------- */

function kindSlug(kind: UiComponentKind): string {
  return kind === 'component' ? 'component' : kind === 'html' ? 'html' : 'form';
}

function slugFromName(name: string): string {
  const slug = name
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .replace(/-+/g, '-');
  if (!slug) return '';
  let base = slug;
  if (!/^[a-z]/.test(base) || base.length < 2) base = `${kindSlug(form.kind)}-${base}`;
  base = base.slice(0, 48).replace(/[-_]+$/g, '');
  return KEY_RE.test(base) ? base : '';
}

function shortHash(value: string): string {
  let hash = 2166136261;
  for (let i = 0; i < value.length; i += 1) {
    hash ^= value.charCodeAt(i);
    hash = Math.imul(hash, 16777619);
  }
  return (hash >>> 0).toString(36).padStart(5, '0').slice(0, 6);
}

function fallbackKey(name: string): string {
  return `${kindSlug(form.kind)}-${shortHash(name)}`;
}

function ensureUniqueKey(base: string): string {
  const normalized = base.slice(0, 48).replace(/[-_]+$/g, '');
  if (!normalized) return '';
  if (!occupiedKeySet.has(normalized.toLowerCase())) return normalized;
  for (let index = 2; index < 1000; index += 1) {
    const suffix = `-${index}`;
    const head = normalized.slice(0, 48 - suffix.length).replace(/[-_]+$/g, '');
    const candidate = `${head}${suffix}`;
    if (!occupiedKeySet.has(candidate.toLowerCase())) return candidate;
  }
  return normalized;
}

function handleNameUpdate(value: string): void {
  fieldErrors.name = '';
  if (isEditing.value || keyTouched.value) return;
  const slug = slugFromName(value);
  if (slug) {
    autoKeyMode = 'slug';
    form.key = ensureUniqueKey(slug);
    fieldErrors.key = '';
    return;
  }
  if (value.trim() && (autoKeyMode !== 'hash' || !KEY_RE.test(form.key))) {
    autoKeyMode = 'hash';
    form.key = ensureUniqueKey(fallbackKey(value));
    fieldErrors.key = '';
  }
}

function handleKeyUpdate(value: string): void {
  if (isEditing.value) return;
  keyTouched.value = value.trim().length > 0;
  autoKeyMode = '';
  fieldErrors.key = '';
}

function handleTtlUpdate(value: string): void {
  // Only digits are accepted; other characters are dropped as the user types/pastes.
  const digits = String(value ?? '').replace(/[^0-9]/g, '').slice(0, 5);
  if (digits !== form.ttlSecondsText) form.ttlSecondsText = digits;
  if (errorMessage.value) errorMessage.value = '';
}

/** Blank = use the backend default (1800s). Otherwise must be an integer in [5, 86400]. */
function parseTtlSeconds(): { value?: number; error?: string } {
  const raw = form.ttlSecondsText.trim();
  if (!raw) return {};
  if (!/^\d+$/.test(raw)) return { error: '页面有效期 ttlSeconds 需为 5–86400 之间的整数秒' };
  const value = Number(raw);
  if (!Number.isFinite(value) || value < 5 || value > 86400) {
    return { error: '页面有效期 ttlSeconds 需为 5–86400 之间的整数秒' };
  }
  return { value };
}

/* -------------------------------------------------------------------------- */
/* Live preview                                                               */
/* -------------------------------------------------------------------------- */

const parsedTagsPreview = computed(() => parseTags(form.tagsText).join(' · '));
const htmlChars = computed(() => form.html.length);

const fieldTypeOptions = computed(() => {
  const seen = new Set<string>(BASE_FIELD_TYPES);
  const options: Array<{ label: string; value: string }> = BASE_FIELD_TYPES.map((value) => ({
    label: FIELD_TYPE_LABELS[value],
    value,
  }));
  for (const row of form.fields) {
    if (row.type && !seen.has(row.type)) {
      seen.add(row.type);
      options.push({ label: `${row.type}（已有类型）`, value: row.type });
    }
  }
  return options;
});

const livePreviewSource = computed<UiComponentPreviewSource>(() => ({
  kind: form.kind,
  display: form.display,
  name: form.name.trim(),
  title: form.title.trim() || form.name.trim(),
  description: form.description.trim(),
  html: form.html,
  schema:
    form.kind === 'form'
      ? { fields: form.fields.filter(isActiveFieldRow).map(composeField) }
      : undefined,
  actions:
    form.kind === 'component'
      ? form.actions.filter(isActiveActionRow).map(composeAction)
      : undefined,
}));

const editorPreviewHtml = ref(buildPreviewHtml(livePreviewSource.value));
let previewTimer: number | undefined;

function clearPreviewTimer(): void {
  if (previewTimer !== undefined) {
    window.clearTimeout(previewTimer);
    previewTimer = undefined;
  }
}

watch(livePreviewSource, () => {
  clearPreviewTimer();
  previewTimer = window.setTimeout(() => {
    previewTimer = undefined;
    editorPreviewHtml.value = buildPreviewHtml(livePreviewSource.value);
  }, 160);
});

function refreshPreviewNow(): void {
  clearPreviewTimer();
  editorPreviewHtml.value = buildPreviewHtml(livePreviewSource.value);
}

onBeforeUnmount(clearPreviewTimer);

/* -------------------------------------------------------------------------- */
/* Drawer lifecycle                                                            */
/* -------------------------------------------------------------------------- */

/** Fill the editor form from a saved component or from an unsaved draft (e.g. AI generated). */
function applySourceToForm(source: UiComponent | UiComponentDraft): void {
  form.name = source.name || source.title || '';
  form.title = source.title || '';
  form.key = source.key || '';
  form.kind = source.kind === 'component' || source.kind === 'html' ? source.kind : 'form';
  form.display = source.display === 'drawer' ? 'drawer' : 'inline';
  const layer = (source as UiComponent).layer;
  form.layer = layer === 'L2' ? 'L2' : 'L3';
  form.description = source.description || '';
  form.tagsText = (source.tags || []).join(', ');
  form.html = source.html || '';
  form.ttlSecondsText =
    typeof source.ttlSeconds === 'number' && Number.isFinite(source.ttlSeconds) ? String(source.ttlSeconds) : '';

  const rawSchema =
    source.schema && typeof source.schema === 'object' && !Array.isArray(source.schema) ? source.schema : null;
  sourceHadSchema.value = Boolean(rawSchema);
  if (rawSchema) {
    const extras: Record<string, any> = { ...(rawSchema as Record<string, any>) };
    delete extras.fields;
    schemaExtras.value = extras;
    const rawFields = Array.isArray((rawSchema as Record<string, any>).fields)
      ? ((rawSchema as Record<string, any>).fields as any[])
      : [];
    form.fields = rawFields.filter((rawField) => rawField && typeof rawField === 'object').map(fieldRowFromSource);
  } else {
    schemaExtras.value = {};
    form.fields = [];
  }
  form.actions = actionRowsFromSource(source.actions);
}

function initialize(): void {
  saving.value = false;
  errorMessage.value = '';
  fieldErrors.name = '';
  fieldErrors.key = '';
  keyTouched.value = false;
  autoKeyMode = '';
  clearPreviewTimer();
  occupiedKeySet = new Set(
    (props.existingKeys || []).map((key) => String(key || '').trim().toLowerCase()).filter(Boolean),
  );

  const source = props.component;
  // Only a saved component carries a server id; an unsaved draft (AI output) stays in create mode.
  const sourceId = source && 'id' in source && typeof source.id === 'string' ? source.id : '';
  if (source && sourceId) {
    editingId.value = sourceId;
    keyTouched.value = true;
    applySourceToForm(source);
  } else if (source) {
    // Unsaved draft (AI generation etc.): prefill as a NEW component. The server id stays
    // empty so saving always creates; the generated key is kept unless the user edits it.
    editingId.value = '';
    keyTouched.value = Boolean(source.key);
    applySourceToForm(source);
  } else {
    editingId.value = '';
    schemaExtras.value = {};
    sourceHadSchema.value = false;
    Object.assign(form, emptyForm());
  }
  refreshPreviewNow();
}

watch(
  () => props.show,
  (visible) => {
    if (visible) initialize();
    else clearPreviewTimer();
  },
  { immediate: true },
);

watch(
  () => props.component,
  () => {
    if (props.show) initialize();
  },
);

function handleShowUpdate(value: boolean): void {
  if (!value && saving.value) return;
  if (!value) clearPreviewTimer();
  emit('update:show', value);
}

function requestClose(): void {
  handleShowUpdate(false);
}

/* -------------------------------------------------------------------------- */
/* Static validation + payload                                                 */
/* -------------------------------------------------------------------------- */

function validateEditor(): string | null {
  const name = form.name.trim();
  if (!name) return '请填写组件名称';
  if (name.length > 120) return '组件名称不能超过 120 个字符';
  const key = form.key.trim();
  if (!key) return '请填写组件 key';
  if (!KEY_RE.test(key)) return 'key 需以小写字母开头，仅包含小写字母、数字、- 或 _，长度 2–48 位';
  if (!isEditing.value && occupiedKeySet.has(key.toLowerCase())) return '该 key 已被其他组件使用，请更换';
  if (form.title.trim().length > 200) return '展示标题不能超过 200 个字符';
  if (form.description.trim().length > 2000) return '描述不能超过 2000 个字符';
  if (htmlChars.value > 250000) return 'HTML 超过 250,000 字符上限，请精简';
  const parsedTags = parseTags(form.tagsText);
  if (parsedTags.length > 20) return '标签最多 20 个';
  if (parsedTags.some((tag) => tag.length > 40)) return '单个标签不能超过 40 个字符';
  const ttl = parseTtlSeconds();
  if (ttl.error) return ttl.error;

  if (form.kind === 'form') {
    const activeFields = form.fields.filter(isActiveFieldRow);
    if (activeFields.length > 200) return '表单字段不能超过 200 个';
    const seenNames = new Set<string>();
    for (let index = 0; index < form.fields.length; index += 1) {
      const row = form.fields[index];
      if (!isActiveFieldRow(row)) continue;
      const rowNumber = index + 1;
      const fieldName = row.name.trim();
      const label = row.label.trim();
      if (!fieldName) return `第 ${rowNumber} 个字段：请填写字段名 name`;
      if (!FIELD_NAME_RE.test(fieldName)) {
        return `第 ${rowNumber} 个字段：字段名需以字母或 _ 开头，仅包含字母、数字、_ . -，最长 64 位`;
      }
      if (seenNames.has(fieldName)) return `字段名重复：${fieldName}`;
      seenNames.add(fieldName);
      if (!label) return `第 ${rowNumber} 个字段「${fieldName}」：请填写中文标签 label`;
      if (label.length > 120) return `第 ${rowNumber} 个字段「${fieldName}」：中文标签不能超过 120 个字符`;
      if (!(BASE_FIELD_TYPES as readonly string[]).includes(row.type)) {
        return `第 ${rowNumber} 个字段「${fieldName}」：不支持的类型 ${row.type}`;
      }
      if (row.type === 'select' || row.type === 'checkbox') {
        const options = parseOptionsText(row.optionsText);
        if (!options.length) {
          return `第 ${rowNumber} 个字段「${fieldName}」：${row.type === 'select' ? '下拉' : '多选'}字段至少需要一个选项`;
        }
      }
    }
  }

  if (form.kind === 'component') {
    const activeActions = form.actions.filter(isActiveActionRow);
    if (activeActions.length > 20) return '组件动作不能超过 20 个';
    const seenActionNames = new Set<string>();
    for (let index = 0; index < form.actions.length; index += 1) {
      const action = form.actions[index];
      if (!isActiveActionRow(action)) continue;
      const rowNumber = index + 1;
      const actionName = action.name.trim();
      const label = action.label.trim();
      if (!actionName) return `第 ${rowNumber} 个动作：请填写动作名 name`;
      if (!ACTION_NAME_RE.test(actionName)) {
        return `第 ${rowNumber} 个动作：动作名需以字母开头，仅包含字母、数字、_ . : -，最长 64 位`;
      }
      if (seenActionNames.has(actionName)) return `动作名重复：${actionName}`;
      seenActionNames.add(actionName);
      if (!label) return `第 ${rowNumber} 个动作「${actionName}」：请填写按钮文案 label`;
      if (label.length > 60) return `第 ${rowNumber} 个动作「${actionName}」：按钮文案不能超过 60 个字符`;
      if (action.fields.length > 30) return `第 ${rowNumber} 个动作「${actionName}」：附带字段不能超过 30 个`;
      const seenFieldKeys = new Set<string>();
      for (const fieldRow of action.fields) {
        if (!isActiveActionFieldRow(fieldRow)) continue;
        const fieldKey = fieldRow.key.trim();
        const fieldValue = fieldRow.value.trim();
        if (!fieldKey) return `动作「${actionName}」：请填写附带字段名`;
        if (!fieldValue) return `动作「${actionName}」的字段「${fieldKey}」：请填写展示文案`;
        if (fieldKey.length > 64) return `动作「${actionName}」的字段名不能超过 64 个字符`;
        if (fieldValue.length > 120) return `动作「${actionName}」的字段「${fieldKey}」文案不能超过 120 个字符`;
        if (seenFieldKeys.has(fieldKey)) return `动作「${actionName}」的字段名重复：${fieldKey}`;
        seenFieldKeys.add(fieldKey);
      }
    }
  }

  if (form.kind === 'form' || sourceHadSchema.value) {
    try {
      const size = new TextEncoder().encode(
        JSON.stringify({
          ...schemaExtras.value,
          fields: form.fields.filter(isActiveFieldRow).map(composeField),
        }),
      ).length;
      if (size > 64000) return '表单 schema 过大（最多 64,000 字节），请精简字段、选项或默认值';
    } catch {
      // JSON serialization is validated by the API as a fallback.
    }
  }

  return null;
}

function buildEditorPayload(): UiComponentInput {
  const payload: UiComponentInput = {
    name: form.name.trim(),
    title: form.title.trim(),
    description: form.description.trim(),
    kind: form.kind,
    display: form.display,
    layer: form.layer,
    tags: parseTags(form.tagsText),
    html: form.html,
  };
  if (!editingId.value) payload.key = form.key.trim();
  if (form.kind === 'form' || sourceHadSchema.value) {
    payload.schema = {
      ...schemaExtras.value,
      fields: form.fields.filter(isActiveFieldRow).map(composeField),
    };
  }
  // `actions` is only meaningful for component pages; send an empty list for the
  // other kinds so a kind switch can never leave stale actions behind.
  payload.actions = form.kind === 'component' ? form.actions.filter(isActiveActionRow).map(composeAction) : [];
  const ttl = parseTtlSeconds();
  if (ttl.value !== undefined) payload.ttlSeconds = ttl.value;
  // Editing an existing component: an empty field explicitly clears the stored TTL
  // (the API accepts null for "unset"); on create, omitting it uses the 1800s default.
  else if (editingId.value) payload.ttlSeconds = null;
  return payload;
}

/* -------------------------------------------------------------------------- */
/* Row editing                                                                 */
/* -------------------------------------------------------------------------- */

function addField(): void {
  form.fields.push({ uid: nextUid(), name: '', label: '', type: 'text', required: false, optionsText: '', extra: {} });
}

function removeField(index: number): void {
  form.fields.splice(index, 1);
}

function addAction(): void {
  form.actions.push({ uid: nextUid(), name: '', label: '', fields: [] });
}

function removeAction(index: number): void {
  form.actions.splice(index, 1);
}

function addActionField(action: ActionRow): void {
  action.fields.push({ uid: nextUid(), key: '', value: '' });
}

function removeActionField(action: ActionRow, index: number): void {
  action.fields.splice(index, 1);
}

/* -------------------------------------------------------------------------- */
/* Save                                                                        */
/* -------------------------------------------------------------------------- */

function scrollEditorToTop(): void {
  void nextTick(() => {
    const body = editorBodyRef.value?.closest('.n-drawer-body') as HTMLElement | null;
    if (body) body.scrollTop = 0;
  });
}

async function saveComponent(): Promise<void> {
  if (saving.value) return;
  errorMessage.value = '';
  fieldErrors.name = '';
  fieldErrors.key = '';

  const problem = validateEditor();
  if (problem) {
    errorMessage.value = problem;
    const name = form.name.trim();
    const key = form.key.trim();
    if (!name) fieldErrors.name = '请填写组件名称';
    if (!key) fieldErrors.key = '请填写组件 key';
    else if (!KEY_RE.test(key)) fieldErrors.key = 'key 格式不正确';
    else if (!isEditing.value && occupiedKeySet.has(key.toLowerCase())) fieldErrors.key = '该 key 已被其他组件使用';
    message.warning(problem);
    scrollEditorToTop();
    return;
  }

  saving.value = true;
  const mode = isEditing.value ? 'edit' : 'create';
  try {
    const payload = buildEditorPayload();
    const saved = mode === 'edit'
      ? await updateUiComponent(editingId.value, payload)
      : await createUiComponent(payload);
    emit('saved', saved, mode);
  } catch (error) {
    const info = readUiComponentError(error, mode === 'edit' ? '保存组件失败' : '创建组件失败');
    errorMessage.value = info.message;
    message.error(info.message);
    scrollEditorToTop();
  } finally {
    saving.value = false;
  }
}

/** Download the saved component as {format, exportedAt, component}; re-importable via 「粘贴 JSON」. */
async function exportCurrent(): Promise<void> {
  if (!isEditing.value || exporting.value) return;
  exporting.value = true;
  try {
    const result = await exportUiComponent(editingId.value);
    const key = result.component?.key || form.key.trim() || editingId.value || 'ui-component';
    const blob = new Blob([JSON.stringify(result, null, 2)], { type: 'application/json;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = key + '.ui-component.json';
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    message.success('已导出 ' + key + '.ui-component.json');
  } catch (error) {
    const info = readUiComponentError(error, '导出组件失败');
    message.error(info.message, { duration: 6000, keepAliveOnHover: true });
  } finally {
    exporting.value = false;
  }
}
</script>

<style scoped>
.editor-drawer :deep(.n-drawer-header) {
  padding: 17px 24px;
  border-bottom: 1px solid #edf1f7;
}

.editor-drawer :deep(.n-drawer-header__main) {
  color: #17233d;
  font-size: 17px;
  font-weight: 800;
}

.editor-drawer :deep(.n-drawer-body) {
  background: #f4f7fc;
}

.editor-drawer :deep(.n-drawer-body-content-wrapper) {
  padding: 0 !important;
}

.editor-drawer :deep(.n-drawer-footer) {
  padding: 13px 24px;
  border-top: 1px solid #edf1f7;
  background: #fff;
}

.editor-layout {
  min-height: 100%;
  padding: 18px 22px 24px;
}

.editor-columns {
  display: grid;
  grid-template-columns: minmax(0, 1.12fr) minmax(0, 0.88fr);
  gap: 18px;
  align-items: start;
}

.editor-main {
  display: flex;
  flex-direction: column;
  gap: 13px;
  min-width: 0;
}

.editor-intro {
  display: flex;
  align-items: flex-start;
  gap: 11px;
  padding: 2px 2px 0;
}

.editor-intro-icon {
  display: grid;
  flex: none;
  place-items: center;
  width: 36px;
  height: 36px;
  border-radius: 10px;
  background: #eaf0ff;
  color: #2d63ff;
  font-size: 20px;
}

.editor-intro h2 {
  margin: 0;
  color: #17233d;
  font-size: 15px;
  font-weight: 800;
  line-height: 1.4;
}

.editor-intro p {
  margin: 4px 0 0;
  color: #6c7a92;
  font-size: 12.5px;
  line-height: 1.65;
}

.editor-alert {
  margin: 0;
}

.editor-section {
  padding: 17px 18px 16px;
  border: 1px solid #e4eaf4;
  border-radius: 13px;
  background: #fff;
  box-shadow: 0 4px 14px rgba(24, 48, 100, 0.035);
}

.section-heading {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
}

.section-heading h3 {
  display: flex;
  align-items: center;
  gap: 7px;
  margin: 0;
  color: #1a2845;
  font-size: 14px;
  font-weight: 800;
}

.section-heading > span {
  color: #8996ab;
  font-size: 11.5px;
}

.section-count {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 20px;
  height: 20px;
  padding: 0 6px;
  border-radius: 999px;
  background: #edf3ff;
  color: #3362d9;
  font-size: 11px;
  font-weight: 700;
}

.section-hint {
  margin: -2px 0 12px;
  color: #7b879b;
  font-size: 12px;
  line-height: 1.65;
}

.section-hint code {
  padding: 1px 5px;
  border-radius: 4px;
  background: #f1f5fc;
  color: #4a5f86;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11px;
}

.form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.span-2 {
  grid-column: span 2;
}

.form-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}

.field-label {
  display: flex;
  align-items: center;
  gap: 4px;
  color: #2a3852;
  font-size: 12.5px;
  font-weight: 650;
}

.field-optional {
  color: #8b97a9;
  font-size: 11.5px;
  font-weight: 500;
}

.required {
  color: #d03050;
  font-style: normal;
  font-weight: 800;
}

.field-hint {
  color: #8794a8;
  font-size: 11.5px;
  line-height: 1.55;
  overflow-wrap: anywhere;
}

.field-error {
  color: #d03050;
  font-size: 11.5px;
  line-height: 1.55;
}

.kind-radio,
.display-radio {
  display: flex;
  flex-wrap: wrap;
}

.kind-radio :deep(.n-radio-button),
.display-radio :deep(.n-radio-button) {
  font-size: 12px;
}

.schema-table {
  overflow: hidden;
  border: 1px solid #e6ecf6;
  border-radius: 10px;
}

.schema-head {
  display: grid;
  grid-template-columns: minmax(0, 1.1fr) minmax(0, 1.1fr) 124px 52px 28px;
  gap: 8px;
  padding: 8px 10px;
  background: #f7f9fd;
  color: #8693a8;
  font-size: 11px;
  font-weight: 600;
}

.schema-head .center {
  text-align: center;
}

.schema-row {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 9px 10px;
  border-top: 1px solid #edf1f7;
}

.schema-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.1fr) minmax(0, 1.1fr) 124px 52px 28px;
  gap: 8px;
  align-items: center;
}

.schema-grid :deep(.n-switch) {
  justify-self: center;
}

.row-remove {
  color: #8a96a8;
}

.row-remove:hover {
  color: #d03050;
}

.schema-options-row {
  display: flex;
  align-items: flex-start;
  gap: 8px;
}

.options-label {
  flex: none;
  padding-top: 4px;
  color: #7e8ca2;
  font-size: 11.5px;
}

.options-note {
  padding-top: 4px;
  color: #98a4b6;
  font-size: 11.5px;
}

.inline-empty {
  padding: 16px;
  border: 1px dashed #d7e1f0;
  border-radius: 10px;
  background: #fbfcff;
  color: #8492a8;
  font-size: 12px;
  text-align: center;
}

.add-row-btn {
  margin-top: 10px;
}

.action-editor-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.action-editor {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px;
  border: 1px solid #e6ecf6;
  border-radius: 10px;
  background: #fbfcff;
}

.action-editor-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.action-index {
  color: #5d6d86;
  font-size: 12px;
  font-weight: 700;
}

.action-fields-inline {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.mini-field {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
}

.mini-label {
  display: flex;
  align-items: center;
  gap: 4px;
  color: #475672;
  font-size: 12px;
  font-weight: 600;
}

.action-fields-block {
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.action-fields-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.action-field-rows {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.action-field-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.2fr) 28px;
  gap: 8px;
  align-items: center;
}

.action-fields-empty {
  margin: 0;
  color: #8f9bad;
  font-size: 11.5px;
}

.html-field {
  min-width: 0;
}

.html-input :deep(textarea) {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, 'Courier New', monospace;
  font-size: 12.5px;
  line-height: 1.7;
  tab-size: 2;
}

.html-foot {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 6px 12px;
  margin-top: 8px;
  color: #8a97aa;
  font-size: 11.5px;
}

.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  margin: -1px;
  padding: 0;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
  border: 0;
}

.editor-preview {
  position: sticky;
  top: 0;
  align-self: start;
  min-width: 0;
}

.preview-head-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.preview-head-title {
  display: flex;
  align-items: center;
  gap: 7px;
  color: #1c2a47;
  font-size: 13px;
  font-weight: 800;
}

.live-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #18a058;
  box-shadow: 0 0 0 4px rgba(24, 160, 88, 0.12);
}

.preview-sub {
  margin: 5px 0 10px;
  color: #8290a6;
  font-size: 11.5px;
  line-height: 1.6;
}

.preview-frame-shell {
  overflow: hidden;
  border: 1px solid #dfe7f3;
  border-radius: 13px;
  background: #fff;
  box-shadow: 0 14px 38px rgba(20, 42, 94, 0.1);
}

.preview-frame {
  display: block;
  width: 100%;
  height: clamp(380px, 66vh, 820px);
  border: 0;
  background: #f4f7fc;
}

.editor-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  width: 100%;
}

.editor-footer-hint {
  color: #8491a5;
  font-size: 12px;
}

@media (max-width: 1020px) {
  .editor-columns {
    grid-template-columns: minmax(0, 1fr);
  }

  .editor-preview {
    position: static;
  }
}

@media (max-width: 640px) {
  .editor-layout {
    padding: 14px 12px 18px;
  }

  .editor-section {
    padding: 14px 12px;
  }

  .form-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .span-2 {
    grid-column: auto;
  }

  .schema-head {
    display: none;
  }

  .schema-grid {
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) 102px 44px 28px;
  }

  .action-fields-inline {
    grid-template-columns: minmax(0, 1fr);
  }

  .editor-footer-hint {
    display: none;
  }

  .editor-drawer :deep(.n-drawer-footer) {
    padding: 12px 16px;
  }
}
</style>
