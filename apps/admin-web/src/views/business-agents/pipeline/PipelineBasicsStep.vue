<template>
  <section class="pp-step">
    <header class="pp-step-head">
      <span class="pp-step-index">01</span>
      <div>
        <h2 class="pp-step-title">意图与基本信息</h2>
        <p class="pp-step-desc">先用一句话描述你要的 Agent，再核对名称、指令与模型；右侧的 AI 配置助手可以帮你起草。</p>
      </div>
    </header>

    <n-card :bordered="false" class="pp-card" size="large">
      <n-spin :show="loading">
        <n-alert v-if="error" type="error" :bordered="false" class="pp-alert">
          模型实例列表加载失败：{{ error }}。
          <n-button text type="primary" size="small" @click="emit('retry')">重试</n-button>
        </n-alert>

        <n-form class="pp-form" label-placement="top" :show-feedback="false">
          <div class="pp-grid-2">
            <n-form-item label="名称">
              <n-input
                v-model:value="draft.name"
                placeholder="例如：标书编制助手"
                :maxlength="80"
                clearable
                @blur="nameTouched = true"
              />
              <span v-if="nameTouched && nameError" class="pp-error-text">{{ nameError }}</span>
            </n-form-item>

            <n-form-item label="Key">
              <n-input
                v-model:value="draft.key"
                :readonly="keyLocked"
                placeholder="例如：bid-writer"
                :maxlength="48"
                @input="keyEdited = true"
                @blur="keyTouched = true"
              />
              <span v-if="keyTouched && keyError" class="pp-error-text">{{ keyError }}</span>
              <span v-else class="pp-muted">
                {{ keyLocked ? '已有 Agent 的 key 不可修改。' : '小写字母开头，仅含小写字母、数字、- 与 _，长度 2–48。' }}
              </span>
            </n-form-item>
          </div>

          <n-form-item label="描述">
            <n-input
              v-model:value="draft.description"
              type="textarea"
              placeholder="用一两句话说明这个 Agent 为谁解决什么问题"
              :maxlength="DESCRIPTION_LIMIT"
              show-count
              :autosize="{ minRows: 2, maxRows: 4 }"
            />
          </n-form-item>

          <n-form-item label="模型实例">
            <n-select
              :value="modelValue"
              :options="modelOptions"
              :loading="loading"
              filterable
              placeholder="跟随默认模型"
              @update:value="onModelChange"
            />
            <span class="pp-muted">不指定时跟随系统默认的 chat 模型。</span>
          </n-form-item>

          <n-form-item label="指令（Instructions）">
            <n-input
              v-model:value="draft.instructions"
              type="textarea"
              class="pp-mono-input"
              placeholder="你是一个……请按以下步骤完成任务：1. ……"
              :autosize="{ minRows: 10, maxRows: 22 }"
              show-count
            />
          </n-form-item>
        </n-form>

        <div class="pp-template-row">
          <span class="pp-template-label">模板</span>
          <n-space :size="8" align="center">
            <n-button
              v-for="tpl in INSTRUCTIONS_TEMPLATES"
              :key="tpl.id"
              size="small"
              round
              secondary
              @click="applyTemplate(tpl.id)"
            >
              {{ tpl.label }}
            </n-button>
          </n-space>
          <span class="pp-muted">选择模板会自动填充指令，填入后仍可继续修改。</span>
        </div>
      </n-spin>
    </n-card>
  </section>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import {
  NAlert,
  NButton,
  NCard,
  NForm,
  NFormItem,
  NInput,
  NSelect,
  NSpace,
  NSpin,
  useDialog,
  useMessage,
  type SelectOption,
} from 'naive-ui';
import type { ModelInstanceItem } from '@/api/models';
import { INSTRUCTIONS_TEMPLATES } from './templates';
import { PIPELINE_DESCRIPTION_SOFT_LIMIT, PIPELINE_KEY_RE, type PipelineDraft } from './types';

const DESCRIPTION_LIMIT = PIPELINE_DESCRIPTION_SOFT_LIMIT;
/** Sentinel option value for "follow the system default chat model" (`modelInstanceId = ''`). */
const DEFAULT_MODEL = '__pipeline_default_model__';

const props = defineProps<{
  draft: PipelineDraft;
  originalKey: string;
  models: ModelInstanceItem[];
  loading: boolean;
  error: string;
}>();

const emit = defineEmits<{
  (e: 'retry'): void;
}>();

const dialog = useDialog();
const message = useMessage();

const nameTouched = ref(false);
const keyTouched = ref(false);
const keyEdited = ref(false);

const keyLocked = computed(() => String(props.originalKey || '').trim() !== '');
const nameError = computed(() => (String(props.draft.name || '').trim() ? '' : '请填写 Agent 名称。'));
const keyError = computed(() => {
  const value = String(props.draft.key || '').trim();
  if (!value) return '请填写 key。';
  if (!PIPELINE_KEY_RE.test(value)) return 'key 需以小写字母开头，仅含小写字母、数字、- 或 _，长度 2–48。';
  return '';
});

/** Only a new agent whose key is still empty gets a slug auto-filled from the name. */
function slugFromName(name: string): string {
  const ascii = String(name || '')
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '');
  if (/^[a-z][a-z0-9_-]{1,47}$/.test(ascii)) return ascii.slice(0, 48);
  return `agent-${Date.now().toString(36).slice(-6)}`;
}

watch(
  () => props.draft.name,
  (name) => {
    if (keyLocked.value || keyEdited.value) return;
    if (!String(props.draft.key || '').trim()) {
      props.draft.key = slugFromName(name);
    }
  },
);

const modelOptions = computed<SelectOption[]>(() => {
  const options: SelectOption[] = [{ label: '跟随默认模型', value: DEFAULT_MODEL }];
  const seen = new Set<string>();
  for (const model of props.models || []) {
    if (!model || !model.id || seen.has(model.id)) continue;
    seen.add(model.id);
    const base = model.displayName || model.modelName || model.id;
    const suffix = model.displayName && model.modelName && model.modelName !== model.displayName ? ` · ${model.modelName}` : '';
    const flags = `${model.isDefault ? ' · 默认' : ''}${model.status && model.status !== 'active' ? ` · ${model.status}` : ''}`;
    options.push({ label: `${base}${suffix}${flags}`, value: model.id });
  }
  const current = String(props.draft.modelInstanceId || '').trim();
  if (current && !seen.has(current)) {
    options.push({ label: `${current}（当前不可用）`, value: current });
  }
  return options;
});

const modelValue = computed<string>({
  get: () => String(props.draft.modelInstanceId || '').trim() || DEFAULT_MODEL,
  set: (value: string) => {
    props.draft.modelInstanceId = value === DEFAULT_MODEL ? '' : String(value || '');
  },
});

function onModelChange(value: string): void {
  modelValue.value = value;
}

function applyTemplate(id: string): void {
  const tpl = INSTRUCTIONS_TEMPLATES.find((item) => item.id === id);
  if (!tpl) return;
  const current = String(props.draft.instructions || '');
  const fill = () => {
    props.draft.instructions = tpl.instructions;
    message.success(`已填入「${tpl.label}」模板指令，可继续修改`);
  };
  if (current.trim() && current.trim() !== tpl.instructions.trim()) {
    dialog.warning({
      title: '覆盖现有指令？',
      content: `将用「${tpl.label}」模板替换当前的指令内容。原内容会丢失，保存前仍可在步骤⑤「重新加载」丢弃全部修改。`,
      positiveText: '覆盖为模板',
      negativeText: '取消',
      onPositiveClick: fill,
    });
    return;
  }
  fill();
}
</script>
