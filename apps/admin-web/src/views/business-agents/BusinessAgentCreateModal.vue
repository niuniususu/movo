<template>
  <n-modal
    :show="show"
    preset="card"
    class="agent-create-modal"
    :title="t('businessAgents.create.title')"
    :bordered="false"
    :mask-closable="!saving"
    :close-on-esc="!saving"
    :closable="!saving"
    :style="{ width: '520px', maxWidth: 'calc(100vw - 32px)' }"
    @update:show="handleShowUpdate"
  >
    <p class="create-subtitle">{{ t('businessAgents.create.subtitle') }}</p>

    <n-alert v-if="errorMessage" type="error" :bordered="false" class="create-error">
      {{ errorMessage }}
    </n-alert>

    <n-form class="create-form" label-placement="top" :show-feedback="false" @submit.prevent>
      <div class="create-field">
        <n-form-item :label="t('businessAgents.form.key')">
          <n-input
            v-model:value="form.key"
            class="create-key-input"
            placeholder="contract-review"
            maxlength="48"
            :disabled="saving"
            @keyup.enter="submit"
          />
        </n-form-item>
        <p class="create-hint">{{ t('businessAgents.form.keyHint') }}</p>
      </div>

      <div class="create-field">
        <n-form-item :label="t('businessAgents.form.name')">
          <n-input
            v-model:value="form.name"
            class="create-name-input"
            maxlength="120"
            :placeholder="t('businessAgents.form.namePlaceholder')"
            :disabled="saving"
            @keyup.enter="submit"
          />
        </n-form-item>
      </div>

      <div class="create-field">
        <n-form-item :label="t('businessAgents.form.descriptionOptional')">
          <n-input
            v-model:value="form.description"
            class="create-description-input"
            type="textarea"
            :autosize="{ minRows: 3, maxRows: 5 }"
            maxlength="2000"
            :placeholder="t('businessAgents.form.descriptionPlaceholder')"
            :disabled="saving"
          />
        </n-form-item>
      </div>
    </n-form>

    <template #footer>
      <n-space justify="end">
        <n-button :disabled="saving" @click="handleShowUpdate(false)">{{ t('businessAgents.cancel') }}</n-button>
        <n-button
          class="create-submit-btn"
          type="primary"
          :loading="saving"
          :disabled="saving"
          @click="submit"
        >
          {{ saving ? t('businessAgents.create.submitting') : t('businessAgents.create.submit') }}
        </n-button>
      </n-space>
    </template>
  </n-modal>
</template>

<script setup lang="ts">
import { reactive, ref, watch } from 'vue';
import { NAlert, NButton, NForm, NFormItem, NInput, NModal, NSpace, useMessage } from 'naive-ui';
import { createBusinessAgent, type BusinessAgent, type BusinessAgentPayload } from '@/api/business-agents';
import { t } from '@/composables/i18n';

const props = defineProps<{
  show: boolean;
}>();

const emit = defineEmits<{
  'update:show': [value: boolean];
  created: [agent: BusinessAgent];
}>();

const message = useMessage();
const saving = ref(false);
const errorMessage = ref('');
const KEY_RE = /^[a-z][a-z0-9_-]{1,47}$/;

const form = reactive({
  key: '',
  name: '',
  description: '',
});

function reset(): void {
  form.key = '';
  form.name = '';
  form.description = '';
  errorMessage.value = '';
  saving.value = false;
}

function errorText(error: any): string {
  const detail = error?.response?.data?.detail;
  if (typeof detail === 'string' && detail) return detail;
  if (Array.isArray(detail)) return detail.map((item: any) => item?.msg || JSON.stringify(item)).join('; ');
  return error?.message || String(error);
}

function buildDraftPayload(): BusinessAgentPayload | null {
  errorMessage.value = '';
  const key = form.key.trim();
  if (!KEY_RE.test(key)) {
    errorMessage.value = t('businessAgents.form.keyInvalid');
    return null;
  }
  const name = form.name.trim();
  if (!name) {
    errorMessage.value = t('businessAgents.form.nameRequired');
    return null;
  }
  // A new agent starts with backend defaults for every section; the rest of the
  // configuration is filled on the dedicated config page right after creation.
  // Business agents are intent-routing + tool orchestration, so they default to
  // the lowest reasoning level (thinking off for providers that expose that
  // switch). It can still be raised per agent on the config page.
  return {
    key,
    name,
    description: form.description.trim(),
    icon: '',
    themeId: '',
    pluginIds: [],
    instructions: '',
    skillIds: [],
    defaultSkillId: '',
    knowledgeBaseIds: [],
    knowledgeQaEnabled: false,
    modelInstanceId: '',
    toolAllowlist: [],
    toolApproval: [],
    subAgents: [],
    cards: [],
    entry: {},
    reasoningLevel: 'off',
  };
}

async function submit(): Promise<void> {
  if (saving.value) return;
  const payload = buildDraftPayload();
  if (!payload) return;
  saving.value = true;
  try {
    const created = await createBusinessAgent(payload);
    message.success(t('businessAgents.msg.created'));
    emit('created', created);
    emit('update:show', false);
  } catch (error: any) {
    errorMessage.value = t('businessAgents.msg.actionFailed', { reason: errorText(error) });
  } finally {
    saving.value = false;
  }
}

function handleShowUpdate(value: boolean): void {
  if (!value && saving.value) return;
  emit('update:show', value);
}

watch(
  () => props.show,
  (show) => {
    if (show) reset();
  },
);

watch(
  () => [form.key, form.name, form.description] as const,
  () => {
    if (errorMessage.value) errorMessage.value = '';
  },
);
</script>

<style scoped>
.create-subtitle {
  margin: 0 0 16px;
  color: #66758f;
  font-size: 13px;
  line-height: 1.65;
}
.create-error {
  margin-bottom: 14px;
}
.create-form {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.create-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.create-field :deep(.n-form-item) {
  margin-bottom: 0;
}
.create-field :deep(.n-form-item-label) {
  padding-bottom: 6px;
  color: #26344f;
  font-size: 13px;
  font-weight: 600;
}
.create-hint {
  margin: 0;
  color: #7a8797;
  font-size: 12px;
  line-height: 1.55;
}
.create-submit-btn {
  min-width: 108px;
}
</style>
