<template>
  <div class="ordinary-skill-page">
    <n-spin :show="loading">
      <div v-if="skill" class="ordinary-shell">
        <div class="ordinary-topbar">
          <n-button secondary size="small" class="ordinary-back-btn" @click="goBack">
            <template #icon>
              <span class="ordinary-icon" aria-hidden="true">
                <svg viewBox="0 0 24 24"><path d="M19 12H5" /><path d="m12 19-7-7 7-7" /></svg>
              </span>
            </template>
            {{ t('skillOrdinary.backToList') }}
          </n-button>
          <div class="ordinary-topbar-actions">
            <n-button class="ordinary-history-btn" size="small" secondary @click="versionHistoryVisible = true">
              <template #icon>
                <span class="ordinary-icon" aria-hidden="true">
                  <svg viewBox="0 0 24 24"><path d="M3 12a9 9 0 1 0 3-6.7" /><path d="M3 4v5h5" /><path d="M12 7v5l3 2" /></svg>
                </span>
              </template>
              {{ t('skillVersions.history') }}
            </n-button>
            <n-button class="ordinary-export-btn" size="small" secondary :loading="exporting" @click="handleExportSkillMd">
              <template #icon>
                <span class="ordinary-icon" aria-hidden="true">
                  <svg viewBox="0 0 24 24"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" /><path d="m7 10 5 5 5-5" /><path d="M12 15V3" /></svg>
                </span>
              </template>
              {{ t('skillMd.export') }}
            </n-button>
            <n-button class="ordinary-save-btn" size="small" :loading="saving" :disabled="publishing" @click="saveDraft">
              <template #icon>
                <span class="ordinary-icon" aria-hidden="true">
                  <svg viewBox="0 0 24 24"><path d="M5 3h11l3 3v15H5z" /><path d="M8 3v6h8V3" /><path d="M8 21v-7h8v7" /></svg>
                </span>
              </template>
              {{ t('legacy.save_draft') }}
            </n-button>
            <n-button class="ordinary-publish-btn" size="small" type="primary" :loading="publishing" :disabled="saving" @click="handlePublish">
              <template #icon>
                <span class="ordinary-icon" aria-hidden="true">
                  <svg viewBox="0 0 24 24"><path d="M12 3v12" /><path d="m7 8 5-5 5 5" /><path d="M5 14v5h14v-5" /></svg>
                </span>
              </template>
              {{ t('legacy.publish') }}
            </n-button>
          </div>
        </div>

        <div class="ordinary-hero">
          <div class="ordinary-hero-main">
            <div class="ordinary-type">{{ t('skillOrdinary.typeLabel') }}</div>
            <h1 class="ordinary-title">{{ skill.name }}</h1>
            <div class="ordinary-tags">
              <n-tag class="ordinary-status-tag" size="small" :bordered="false" :type="statusTagType">{{ statusText }}</n-tag>
              <n-tag v-if="hasUnsavedChanges" class="ordinary-unsaved-tag" size="small" :bordered="false" type="warning">{{ t('skillOrdinary.unsavedChanges') }}</n-tag>
              <n-tag v-if="publishedVersion" class="ordinary-version-tag" size="small" :bordered="false" type="default">{{ t('skillOrdinary.currentVersion') }} v{{ publishedVersion }}</n-tag>
            </div>
          </div>
          <div class="ordinary-enable-box">
            <span class="ordinary-enable-label">{{ t('skillOrdinary.enableLabel') }}</span>
            <n-tooltip :disabled="!enableBlocked">
              <template #trigger>
                <span class="ordinary-enable-trigger">
                  <n-switch
                    class="ordinary-enabled-switch"
                    :value="skill.enabled === true"
                    :loading="switchingEnabled"
                    :disabled="enableBlocked || switchingEnabled"
                    @update:value="handleEnabledUpdate"
                  />
                </span>
              </template>
              {{ t('skillOrdinary.enableBlockedHint') }}
            </n-tooltip>
            <span class="ordinary-enable-state" :class="{ 'ordinary-enable-state-on': skill.enabled }">
              {{ skill.enabled ? t('skillOrdinary.enabledOn') : t('skillOrdinary.enabledOff') }}
            </span>
          </div>
        </div>

        <div v-if="isDraft || hasUnpublishedChanges || hasUnsavedChanges || enableBlocked" class="ordinary-hints">
          <div v-if="isDraft" class="ordinary-hint ordinary-hint-draft">{{ t('skillOrdinary.draftHint') }}</div>
          <div v-else-if="hasUnpublishedChanges" class="ordinary-hint ordinary-hint-unpublished">{{ t('skillOrdinary.unpublishedChangesHint') }}</div>
          <div v-if="hasUnsavedChanges" class="ordinary-hint ordinary-hint-unsaved">{{ t('skillOrdinary.unsavedChangesHint') }}</div>
          <div v-if="enableBlocked" class="ordinary-enable-block-hint">{{ t('skillOrdinary.enableBlockedHint') }}</div>
        </div>

        <n-card class="ordinary-card" :bordered="false">
          <div class="ordinary-field">
            <label class="ordinary-label">{{ t('skillOrdinary.nameLabel') }}</label>
            <n-input
              v-model:value="name"
              class="ordinary-name-input"
              maxlength="120"
              :placeholder="t('skillOrdinary.namePlaceholder')"
            />
          </div>
          <div class="ordinary-field">
            <label class="ordinary-label">{{ t('skillOrdinary.descriptionLabel') }}</label>
            <n-input
              v-model:value="description"
              class="ordinary-description-input"
              type="textarea"
              :autosize="{ minRows: 2, maxRows: 5 }"
              :placeholder="t('skillOrdinary.descriptionPlaceholder')"
            />
          </div>
          <div class="ordinary-field ordinary-field-markdown">
            <label class="ordinary-label">
              {{ t('skillOrdinary.instructionsLabel') }}
              <span class="ordinary-required" aria-hidden="true">*</span>
            </label>
            <n-input
              v-model:value="markdown"
              class="ordinary-markdown-input"
              type="textarea"
              :autosize="{ minRows: 16, maxRows: 40 }"
              :placeholder="t('skillOrdinary.instructionsPlaceholder')"
            />
            <div class="ordinary-markdown-hint">{{ t('skillOrdinary.instructionsHint') }}</div>
          </div>
        </n-card>
      </div>

      <n-empty v-else-if="!loading" class="ordinary-empty" :description="loadError || t('skillOrdinary.notFound')">
        <template #extra>
          <n-button secondary @click="goBack">{{ t('skillOrdinary.backToList') }}</n-button>
        </template>
      </n-empty>
    </n-spin>

    <SkillVersionHistoryModal
      v-model:show="versionHistoryVisible"
      :skill-id="skill?.id || ''"
      :skill-name="skill?.name || ''"
      :current-version="publishedVersion"
      @rolled-back="handleSkillRolledBack"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { NTooltip, useMessage } from 'naive-ui';
import { t } from '@/composables/i18n';
import {
  exportSkillMd,
  fetchSkill,
  publishSkill,
  setSkillEnabled,
  updateSkill,
  type SkillItem,
  type SkillPayload,
} from '@/api/skills';
import SkillVersionHistoryModal from './SkillVersionHistoryModal.vue';

const route = useRoute();
const router = useRouter();
const message = useMessage();

const loading = ref(false);
const loadError = ref('');
const saving = ref(false);
const publishing = ref(false);
const exporting = ref(false);
const switchingEnabled = ref(false);
const versionHistoryVisible = ref(false);

const skill = ref<SkillItem | null>(null);
const name = ref('');
const description = ref('');
const markdown = ref('');

let loadSequence = 0;

const publishedVersion = computed(() => String(skill.value?.lifecycle?.publishedVersion || ''));
const isDraft = computed(() => {
  const lifecycle = skill.value?.lifecycle;
  if (!lifecycle) return !publishedVersion.value;
  return lifecycle.publicationStatus === 'draft' && !lifecycle.publishedVersion;
});
const hasUnpublishedChanges = computed(() => Boolean(skill.value?.lifecycle?.hasUnpublishedChanges) && !isDraft.value);
const enableBlocked = computed(() => isDraft.value);
const hasUnsavedChanges = computed(() => {
  if (!skill.value) return false;
  return name.value !== (skill.value.name || '')
    || description.value !== (skill.value.description || '')
    || markdown.value !== String(skill.value.skillMarkdown ?? skill.value.config?.skillMarkdown ?? '');
});
const statusText = computed(() => {
  if (isDraft.value) return t('skillOrdinary.draft');
  if (hasUnpublishedChanges.value) return t('skillOrdinary.unpublishedChanges');
  return publishedVersion.value ? `v${publishedVersion.value}` : t('skillOrdinary.draft');
});
const statusTagType = computed<'warning' | 'success'>(() => (isDraft.value || hasUnpublishedChanges.value ? 'warning' : 'success'));

function errorText(error: any): string {
  const detail = error?.response?.data?.detail;
  if (typeof detail === 'string' && detail) return detail;
  if (Array.isArray(detail)) return detail.map((item: any) => item?.msg || JSON.stringify(item)).join('; ');
  if (detail && typeof detail === 'object') return detail.message || detail.msg || JSON.stringify(detail);
  return error?.message || String(error);
}

function applySkill(detail: SkillItem): void {
  skill.value = detail;
  name.value = detail.name || '';
  description.value = detail.description || '';
  markdown.value = String(detail.skillMarkdown ?? detail.config?.skillMarkdown ?? '');
}

function goBack(): void {
  router.push('/skills');
}

async function loadDetail(): Promise<void> {
  const id = String(route.params.id || '');
  if (!id) {
    skill.value = null;
    return;
  }
  const sequence = ++loadSequence;
  loading.value = true;
  loadError.value = '';
  try {
    const detail = await fetchSkill(id);
    if (sequence !== loadSequence || id !== String(route.params.id || '')) return;
    if (detail.type !== 'ordinary') {
      message.warning(t('skillOrdinary.notOrdinary'));
      await router.replace(`/skills/${detail.id}/config`);
      return;
    }
    applySkill(detail);
  } catch (error: any) {
    if (sequence !== loadSequence) return;
    skill.value = null;
    loadError.value = t('skillOrdinary.loadFailed', { reason: errorText(error) });
    message.error(loadError.value);
  } finally {
    if (sequence === loadSequence) loading.value = false;
  }
}

async function saveDraft(): Promise<boolean> {
  if (!skill.value || saving.value) return false;
  if (!name.value.trim()) {
    message.warning(t('skillOrdinary.nameRequired'));
    return false;
  }
  if (!markdown.value.trim()) {
    message.warning(t('skillOrdinary.instructionsRequired'));
    return false;
  }
  saving.value = true;
  try {
    const payload: SkillPayload = {
      name: name.value.trim(),
      description: description.value,
      scenario: skill.value.scenario || '',
      type: 'ordinary',
      config: { ...(skill.value.config || {}) },
      enabled: skill.value.enabled === true,
      skillMarkdown: markdown.value,
    };
    const updated = await updateSkill(skill.value.id, payload);
    applySkill({ ...skill.value, ...updated });
    message.success(t('skillOrdinary.saved'));
    return true;
  } catch (error: any) {
    message.error(t('skillOrdinary.saveFailed', { reason: errorText(error) }));
    return false;
  } finally {
    saving.value = false;
  }
}

async function handlePublish(): Promise<void> {
  if (!skill.value || publishing.value) return;
  if (!markdown.value.trim()) {
    message.warning(t('skillOrdinary.instructionsRequired'));
    return;
  }
  publishing.value = true;
  try {
    if (hasUnsavedChanges.value) {
      const saved = await saveDraft();
      if (!saved) return;
    }
    const result = await publishSkill(skill.value.id);
    if (result?.status === 'pending_approval') {
      message.info(t('automation.requestSubmitted'));
      return;
    }
    if (result?.skill?.id) {
      applySkill(result.skill);
    } else {
      await loadDetail();
    }
    const version = result?.release?.version || result?.skill?.lifecycle?.publishedVersion || '';
    message.success(version ? t('skillOrdinary.published', { version }) : t('skillOrdinary.publishedNoVersion'));
  } catch (error: any) {
    message.error(t('skillOrdinary.publishFailed', { reason: errorText(error) }));
  } finally {
    publishing.value = false;
  }
}

async function handleEnabledUpdate(value: boolean): Promise<void> {
  if (!skill.value || switchingEnabled.value) return;
  if (value && enableBlocked.value) {
    message.warning(t('skillOrdinary.enableBlockedHint'));
    return;
  }
  if (skill.value.enabled === value) return;
  switchingEnabled.value = true;
  try {
    const updated = await setSkillEnabled(skill.value.id, value);
    // Keep any unsaved edits in the form: only merge the server-side status fields.
    skill.value = { ...skill.value, ...updated };
    message.success(value ? t('skillOrdinary.enabledSuccess') : t('skillOrdinary.disabledSuccess'));
  } catch (error: any) {
    message.error(t('skillOrdinary.enableFailed', { reason: errorText(error) }));
  } finally {
    switchingEnabled.value = false;
  }
}

async function handleSkillRolledBack(_updated: SkillItem): Promise<void> {
  await loadDetail();
}

function skillMdFileName(row: SkillItem, content: string): string {
  const frontmatter = content.match(/^---\r?\n([\s\S]*?)\r?\n---/);
  const nameLine = frontmatter?.[1].match(/^name:\s*["']?([^"'\r\n]+?)["']?\s*$/m);
  const base = String(nameLine?.[1] || row.name || row.id || 'SKILL')
    .trim()
    .replace(/[\\/:*?"<>|]+/g, '-')
    .replace(/\s+/g, '-');
  return `${base || 'SKILL'}.md`;
}

function downloadSkillMd(filename: string, content: string): void {
  const blob = new Blob([content], { type: 'text/markdown;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  link.style.display = 'none';
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function handleExportSkillMd(): Promise<void> {
  if (!skill.value || exporting.value) return;
  exporting.value = true;
  try {
    const result = await exportSkillMd(skill.value.id);
    const content = String(result?.content || '');
    if (!content.trim()) {
      message.error(t('skillMd.exportFailed', { reason: 'SKILL.md content is empty' }));
      return;
    }
    downloadSkillMd(skillMdFileName(skill.value, content), content);
    message.success(t('skillMd.exportSuccess'));
  } catch (error: any) {
    message.error(t('skillMd.exportFailed', { reason: errorText(error) }));
  } finally {
    exporting.value = false;
  }
}

onMounted(() => { void loadDetail(); });

watch(
  () => route.params.id,
  (nextId, previousId) => {
    if (String(nextId || '') === String(previousId || '')) return;
    void loadDetail();
  },
);
</script>

<style scoped>
.ordinary-skill-page {
  min-height: calc(100vh - 120px);
  padding: 4px 0 28px;
  color: #17233d;
}

.ordinary-shell {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.ordinary-topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.ordinary-topbar-actions {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.ordinary-icon {
  display: inline-grid;
  place-items: center;
  width: 14px;
  height: 14px;
}

.ordinary-icon svg {
  width: 14px;
  height: 14px;
  fill: none;
  stroke: currentColor;
  stroke-width: 2;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.ordinary-hero {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  flex-wrap: wrap;
  padding: 20px 24px;
  border: 1px solid #e6ebf5;
  border-radius: 14px;
  background:
    radial-gradient(circle at 92% -40%, rgba(45, 99, 255, 0.14), transparent 52%),
    linear-gradient(180deg, #ffffff, #f8faff);
  box-shadow: 0 6px 20px rgba(16, 38, 84, 0.05);
}

.ordinary-hero-main {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.ordinary-type {
  color: #2d63ff;
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.04em;
}

.ordinary-title {
  margin: 0;
  color: #0f1f45;
  font-size: 24px;
  font-weight: 800;
  line-height: 1.25;
  overflow-wrap: anywhere;
}

.ordinary-tags {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.ordinary-enable-box {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 14px;
  border: 1px solid #e3ebfb;
  border-radius: 999px;
  background: #fff;
}

.ordinary-enable-label {
  color: #4a5d7c;
  font-size: 13px;
  font-weight: 600;
}

.ordinary-enable-trigger {
  display: inline-flex;
}

.ordinary-enable-state {
  min-width: 44px;
  color: #7a8797;
  font-size: 12px;
}

.ordinary-enable-state-on {
  color: #0f9964;
  font-weight: 600;
}

.ordinary-hints {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.ordinary-hint {
  padding: 10px 14px;
  border-radius: 10px;
  font-size: 13px;
  line-height: 1.6;
  border: 1px solid transparent;
}

.ordinary-hint-draft {
  color: #8a5a00;
  background: #fff8e8;
  border-color: #ffe6b3;
}

.ordinary-hint-unpublished {
  color: #8a5a00;
  background: #fff8e8;
  border-color: #ffe6b3;
}

.ordinary-hint-unsaved {
  color: #4a5d7c;
  background: #f4f7fd;
  border-color: #e3ebfb;
}

.ordinary-enable-block-hint {
  color: #7a8797;
  font-size: 12px;
  padding-left: 4px;
}

.ordinary-card {
  border-radius: 14px;
  border: 1px solid #e6ebf5;
  background: #fff;
  box-shadow: 0 6px 20px rgba(16, 38, 84, 0.05);
}

.ordinary-card :deep(.n-card__content) {
  display: flex;
  flex-direction: column;
  gap: 20px;
  padding: 24px;
}

.ordinary-field {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.ordinary-label {
  color: #26344f;
  font-size: 13px;
  font-weight: 700;
}

.ordinary-required {
  color: #d03050;
  margin-left: 2px;
}

.ordinary-markdown-input :deep(textarea) {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, 'Liberation Mono', monospace;
  font-size: 13px;
  line-height: 1.7;
  padding: 12px 14px;
}

.ordinary-markdown-hint {
  color: #7a8797;
  font-size: 12px;
}

.ordinary-empty {
  padding: 80px 0;
}

@media (max-width: 768px) {
  .ordinary-hero {
    padding: 16px;
  }

  .ordinary-card :deep(.n-card__content) {
    padding: 16px;
  }
}
</style>
