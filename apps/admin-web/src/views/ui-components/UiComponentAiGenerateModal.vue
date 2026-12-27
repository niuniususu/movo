<template>
  <n-modal
    :show="show"
    preset="card"
    class="ai-modal"
    title="AI 生成组件"
    :bordered="false"
    :style="{ width: '620px', maxWidth: 'calc(100vw - 32px)' }"
    :mask-closable="!generating"
    :closable="!generating"
    :close-on-esc="!generating"
    @update:show="handleShowUpdate"
  >
    <p class="ai-desc">
      用一句话描述想要的交互页面，AI 会生成一个组件草稿；生成后会在编辑器里打开，<strong>不会自动保存到组件库</strong>，确认或修改后再点保存。
    </p>

    <div class="ai-form">
      <label class="ai-field">
        <span class="ai-label">需求描述 <i class="ai-required">*</i></span>
        <n-input
          v-model:value="prompt"
          type="textarea"
          class="ai-prompt"
          :autosize="{ minRows: 5, maxRows: 10 }"
          :maxlength="4000"
          show-count
          :disabled="generating"
          placeholder="示例：做一个旅行需求收集表单，包含目的地、出行日期、人数和预算，提交后显示确认提示。"
          :input-props="{ 'aria-label': '需求描述' }"
        />
        <span class="ai-hint">说清页面用途、需要收集或展示哪些信息，以及提交后的效果。</span>
      </label>

      <div class="ai-row">
        <div class="ai-field">
          <span class="ai-label">类型 kind</span>
          <n-radio-group v-model:value="kind" name="uc-ai-kind" size="small" :disabled="generating" class="ai-radio">
            <n-radio-button value="component">组件 component</n-radio-button>
            <n-radio-button value="form">表单 form</n-radio-button>
            <n-radio-button value="html">HTML html</n-radio-button>
          </n-radio-group>
          <span class="ai-hint">组件用 actions 交互；表单用 schema 字段；HTML 为完整页面模板。</span>
        </div>
        <div class="ai-field">
          <span class="ai-label">展示方式 display</span>
          <n-radio-group v-model:value="display" name="uc-ai-display" size="small" :disabled="generating" class="ai-radio">
            <n-radio-button value="inline">内嵌 inline</n-radio-button>
            <n-radio-button value="drawer">抽屉 drawer</n-radio-button>
          </n-radio-group>
          <span class="ai-hint">Agent 页面以什么方式呈现。</span>
        </div>
      </div>

      <n-alert v-if="errorMessage" type="error" :bordered="false" class="ai-alert">
        {{ errorMessage }}
      </n-alert>
    </div>

    <template #footer>
      <n-space justify="end">
        <n-button :disabled="generating" @click="handleShowUpdate(false)">取消</n-button>
        <n-button type="primary" :loading="generating" :disabled="generating || !canGenerate" @click="runGenerate">
          {{ generating ? '生成中…' : '生成草稿' }}
        </n-button>
      </n-space>
    </template>
  </n-modal>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { NAlert, NButton, NInput, NModal, NRadioButton, NRadioGroup, NSpace } from 'naive-ui';
import {
  aiGenerateUiComponent,
  type UiComponentAiModelInfo,
  type UiComponentAiGenerateResult,
  type UiComponentDisplay,
  type UiComponentDraft,
  type UiComponentKind,
} from '@/api/ui-components';
import { readUiComponentError } from './uiComponentErrors';

const props = defineProps<{ show: boolean }>();
const emit = defineEmits<{
  (e: 'update:show', value: boolean): void;
  (e: 'generated', draft: UiComponentDraft, model?: UiComponentAiModelInfo): void;
}>();

const prompt = ref('');
const kind = ref<UiComponentKind>('component');
const display = ref<UiComponentDisplay>('inline');
const generating = ref(false);
const errorMessage = ref('');

const canGenerate = computed(() => Boolean(prompt.value.trim()));

watch(
  () => props.show,
  (visible) => {
    if (!visible) return;
    prompt.value = '';
    kind.value = 'component';
    display.value = 'inline';
    errorMessage.value = '';
    generating.value = false;
  },
);

function handleShowUpdate(value: boolean): void {
  if (!value && generating.value) return;
  emit('update:show', value);
}

async function runGenerate(): Promise<void> {
  if (generating.value) return;
  const text = prompt.value.trim();
  if (!text) {
    errorMessage.value = '请先填写需求描述';
    return;
  }
  generating.value = true;
  errorMessage.value = '';
  try {
    const result: UiComponentAiGenerateResult = await aiGenerateUiComponent({
      prompt: text,
      kind: kind.value,
      display: display.value,
    });
    if (result.ok === false) {
      errorMessage.value = 'AI 生成失败，请稍后重试或换一段需求描述。';
      return;
    }
    emit('generated', result.draft, result.model);
    emit('update:show', false);
  } catch (error) {
    errorMessage.value = readUiComponentError(error, 'AI 生成失败，请稍后重试').message;
  } finally {
    generating.value = false;
  }
}
</script>

<style scoped>
.ai-desc {
  margin: 0 0 14px;
  color: #66758f;
  font-size: 13px;
  line-height: 1.7;
}

.ai-desc strong {
  color: #2d4f8f;
  font-weight: 700;
}

.ai-form {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.ai-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}

.ai-label {
  color: #263553;
  font-size: 12.5px;
  font-weight: 700;
}

.ai-required {
  color: #d54941;
  font-style: normal;
}

.ai-row {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.ai-radio {
  flex-wrap: wrap;
}

.ai-hint {
  color: #8794a8;
  font-size: 12px;
  line-height: 1.6;
}

.ai-alert {
  margin-top: 2px;
}

@media (max-width: 560px) {
  .ai-row {
    grid-template-columns: 1fr;
  }
}
</style>
