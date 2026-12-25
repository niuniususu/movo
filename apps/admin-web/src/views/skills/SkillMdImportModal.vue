<template>
  <n-modal
    :show="show"
    preset="card"
    :title="t('skillMd.title')"
    style="width: min(720px, calc(100vw - 32px))"
    @update:show="handleShowUpdate"
  >
    <div class="skill-md-import">
      <n-text depth="3" class="skill-md-desc">{{ t('skillMd.desc') }}</n-text>

      <n-alert v-if="errorMessage" type="error" :bordered="false" class="skill-md-error">{{ errorMessage }}</n-alert>

      <div class="skill-md-file-row">
        <label class="skill-md-file-button" :class="{ 'skill-md-file-button-disabled': importing }">
          <span>{{ t('skillMd.chooseFile') }}</span>
          <input
            ref="fileInputRef"
            class="skill-md-file-input"
            type="file"
            accept=".md,.markdown,text/markdown,text/plain"
            :disabled="importing"
            @change="handleFileChange"
          />
        </label>
        <n-text depth="3" class="skill-md-file-hint">{{ fileHint }}</n-text>
      </div>

      <n-form-item :label="t('skillMd.pasteLabel')" :show-feedback="false">
        <n-input
          v-model:value="content"
          type="textarea"
          class="skill-md-textarea"
          :autosize="{ minRows: 12, maxRows: 20 }"
          :placeholder="t('skillMd.pastePlaceholder')"
          :disabled="importing"
        />
      </n-form-item>
    </div>

    <template #footer>
      <n-space justify="end">
        <n-button :disabled="importing" @click="handleShowUpdate(false)">{{ t('skillMd.cancel') }}</n-button>
        <n-button type="primary" :loading="importing" :disabled="!content.trim()" @click="submit">
          {{ importing ? t('skillMd.importing') : t('skillMd.importAction') }}
        </n-button>
      </n-space>
    </template>
  </n-modal>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { NAlert, NButton, NFormItem, NInput, NModal, NSpace, NText, useMessage } from 'naive-ui';
import { importSkillMd, type SkillItem } from '@/api/skills';
import { t } from '@/composables/i18n';

const MAX_SKILL_MD_BYTES = 1024 * 1024;

const props = defineProps<{ show: boolean }>();

const emit = defineEmits<{
  'update:show': [value: boolean];
  imported: [skill: SkillItem];
}>();

const message = useMessage();
const fileInputRef = ref<HTMLInputElement | null>(null);
const content = ref('');
const fileName = ref('');
const errorMessage = ref('');
const importing = ref(false);

const fileHint = computed(() => (fileName.value ? t('skillMd.fileLoaded', { name: fileName.value }) : t('skillMd.fileHint')));

function errorText(error: any): string {
  const detail = error?.response?.data?.detail;
  if (typeof detail === 'string' && detail) return detail;
  if (detail && typeof detail === 'object') return detail.message || detail.msg || JSON.stringify(detail);
  if (Array.isArray(detail)) return detail.map((item: any) => item?.msg || JSON.stringify(item)).join('; ');
  return error?.message || String(error);
}

function resetState(): void {
  content.value = '';
  fileName.value = '';
  errorMessage.value = '';
  importing.value = false;
  if (fileInputRef.value) fileInputRef.value.value = '';
}

async function handleFileChange(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  if (!file) return;
  errorMessage.value = '';
  if (file.size > MAX_SKILL_MD_BYTES) {
    errorMessage.value = t('skillMd.fileTooLarge');
    fileName.value = '';
    input.value = '';
    return;
  }
  try {
    const buffer = await file.arrayBuffer();
    content.value = new TextDecoder('utf-8', { fatal: true }).decode(buffer);
    fileName.value = file.name;
  } catch (error: any) {
    content.value = '';
    fileName.value = '';
    input.value = '';
    errorMessage.value = t('skillMd.fileReadFailed', {
      reason: error instanceof TypeError ? t('skillMd.fileNotUtf8') : error?.message || String(error),
    });
  }
}

async function submit(): Promise<void> {
  if (importing.value) return;
  const text = content.value;
  if (!text.trim()) {
    errorMessage.value = t('skillMd.contentRequired');
    return;
  }
  importing.value = true;
  errorMessage.value = '';
  try {
    const created = await importSkillMd(text);
    message.success(t('skillMd.importSuccess', { name: created?.name || fileName.value || 'SKILL.md' }));
    emit('imported', created);
    emit('update:show', false);
  } catch (error: any) {
    errorMessage.value = t('skillMd.importFailed', { reason: errorText(error) });
  } finally {
    importing.value = false;
  }
}

function handleShowUpdate(value: boolean): void {
  if (!value && importing.value) return;
  emit('update:show', value);
}

watch(
  () => props.show,
  (show) => {
    if (show) resetState();
  },
  { immediate: true },
);
</script>

<style scoped>
.skill-md-import {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.skill-md-desc {
  font-size: 13px;
  line-height: 1.65;
}
.skill-md-error {
  margin: 0;
}
.skill-md-file-row {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.skill-md-file-button {
  position: relative;
  display: inline-flex;
  align-items: center;
  height: 34px;
  padding: 0 14px;
  border-radius: 6px;
  border: 1px solid #d6e0ef;
  background: #fff;
  color: #22314f;
  font-size: 13px;
  cursor: pointer;
  overflow: hidden;
  transition: border-color 0.2s ease, color 0.2s ease;
}
.skill-md-file-button:hover {
  border-color: #2d63ff;
  color: #2d63ff;
}
.skill-md-file-button-disabled {
  opacity: 0.55;
  cursor: not-allowed;
  pointer-events: none;
}
.skill-md-file-input {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  opacity: 0;
  cursor: pointer;
}
.skill-md-file-hint {
  font-size: 12px;
  line-height: 1.55;
}
.skill-md-textarea :deep(textarea) {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  line-height: 1.6;
}
</style>
