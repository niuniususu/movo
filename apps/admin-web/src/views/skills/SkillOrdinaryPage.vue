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
            <n-button class="ordinary-export-zip-btn" size="small" secondary :loading="exportingZip" @click="handleExportSkillZip">
              <template #icon>
                <span class="ordinary-icon" aria-hidden="true">
                  <svg viewBox="0 0 24 24"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" /><path d="m7 10 5 5 5-5" /><path d="M12 15V3" /></svg>
                </span>
              </template>
              {{ t('skillFiles.exportZip') }}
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

        <n-card class="ordinary-card ordinary-files-card" :bordered="false">
          <div class="files-head">
            <div class="files-head-text">
              <div class="files-title">{{ t('skillFiles.title') }}</div>
              <div class="files-subtitle">{{ t('skillFiles.subtitle') }}</div>
            </div>
            <div class="files-toolbar">
              <n-button class="ordinary-file-new-btn" size="small" secondary @click="openNewFile()">
                <template #icon>
                  <span class="ordinary-icon" aria-hidden="true">
                    <svg viewBox="0 0 24 24"><path d="M5 12h14" /><path d="M12 5v14" /></svg>
                  </span>
                </template>
                {{ t('skillFiles.newFile') }}
              </n-button>
              <n-select
                v-model:value="uploadDir"
                class="ordinary-file-upload-dir"
                size="small"
                :options="uploadDirOptions"
                :aria-label="t('skillFiles.uploadDir')"
                style="width: 128px"
              />
              <n-button class="ordinary-file-upload-btn" size="small" secondary :loading="fileUploading" @click="triggerUpload">
                {{ t('skillFiles.uploadFile') }}
              </n-button>
              <input
                ref="fileInputRef"
                class="ordinary-file-upload-input"
                type="file"
                multiple
                accept=".md,.markdown,.txt,.json,.yaml,.yml,.csv,.py,.js,.ts,.tsx,.jsx,.sh,.html,.css,.xml,.toml,.ini,.cfg,.sql,.svg"
                @change="handleUploadChange"
              />
              <n-button class="ordinary-file-refresh-btn" size="small" quaternary :loading="filesLoading" @click="reloadFiles">
                {{ t('skillFiles.refresh') }}
              </n-button>
            </div>
          </div>

          <n-alert v-if="filesError" type="error" :bordered="false" class="files-alert">{{ filesError }}</n-alert>

          <div class="files-layout">
            <aside class="files-tree" data-testid="skill-files-tree">
              <button
                type="button"
                class="file-node file-node-skillmd"
                :class="{ 'file-node-active': editorMode === 'skillmd' }"
                data-path="SKILL.md"
                @click="selectSkillMd"
              >
                <span class="file-node-name">SKILL.md</span>
                <span class="file-node-badge">{{ t('skillFiles.readonly') }}</span>
              </button>
              <div v-for="group in fileGroups" :key="group.key" class="file-group" :data-group="group.key">
                <div class="file-group-title">
                  <span class="file-group-name">{{ group.label }}</span>
                  <span class="file-group-count">{{ group.files.length }}</span>
                </div>
                <div v-if="!group.files.length" class="file-group-empty">{{ t('skillFiles.groupEmpty') }}</div>
                <div v-for="file in group.files" :key="file.path" class="file-row">
                  <button
                    type="button"
                    class="file-node"
                    :class="{ 'file-node-active': editorMode === 'file' && selectedPath === file.path }"
                    :data-path="file.path"
                    :title="file.path"
                    @click="selectFile(file.path)"
                  >
                    <span class="file-node-name">{{ file.path.slice(group.key.length + 1) }}</span>
                    <span class="file-node-size">{{ formatFileSize(file.size) }}</span>
                  </button>
                  <n-button
                    class="ordinary-file-delete-btn"
                    size="tiny"
                    quaternary
                    circle
                    :loading="fileDeleting === file.path"
                    :title="t('skillFiles.delete')"
                    :aria-label="t('skillFiles.delete') + ' ' + file.path"
                    @click.stop="askDeleteFile(file.path)"
                  >
                    <svg viewBox="0 0 24 24" width="13" height="13" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                      <path d="M3 6h18" /><path d="M8 6V4h8v2" /><path d="M6 6l1 14h10l1-14" />
                    </svg>
                  </n-button>
                </div>
              </div>
            </aside>

            <section class="files-editor" data-testid="skill-files-editor">
              <template v-if="editorMode === 'skillmd'">
                <div class="files-editor-head">
                  <span class="files-editor-path">SKILL.md</span>
                  <span class="file-node-badge">{{ t('skillFiles.readonly') }}</span>
                </div>
                <div class="files-editor-hint">{{ t('skillFiles.skillMdHint') }}</div>
                <pre class="files-skillmd-preview">{{ markdown }}</pre>
              </template>

              <template v-else-if="editorMode === 'new'">
                <div class="files-editor-head">
                  <span class="files-editor-path">{{ t('skillFiles.newFile') }}</span>
                </div>
                <label class="files-field-label" for="ordinary-new-file-path">{{ t('skillFiles.pathLabel') }}</label>
                <n-input
                  id="ordinary-new-file-path"
                  v-model:value="newPath"
                  class="ordinary-file-path-input"
                  size="small"
                  :placeholder="t('skillFiles.pathPlaceholder')"
                  @keydown.enter.prevent="saveNewFile"
                />
                <div class="files-editor-hint">{{ t('skillFiles.pathHint') }}</div>
                <label class="files-field-label">{{ t('skillFiles.contentLabel') }}</label>
                <n-input
                  v-model:value="newContent"
                  class="ordinary-file-content-input"
                  type="textarea"
                  :autosize="{ minRows: 10, maxRows: 24 }"
                  :placeholder="t('skillFiles.contentPlaceholder')"
                />
                <div class="files-editor-actions">
                  <n-button class="ordinary-file-save-btn" type="primary" size="small" :loading="fileSaving" @click="saveNewFile">
                    {{ t('skillFiles.save') }}
                  </n-button>
                  <n-button size="small" :disabled="fileSaving" @click="cancelNewFile">{{ t('skillFiles.cancel') }}</n-button>
                </div>
              </template>

              <template v-else-if="editorMode === 'file'">
                <div class="files-editor-head">
                  <span class="files-editor-path">{{ selectedPath }}</span>
                  <span v-if="contentsLoading" class="file-node-badge">{{ t('skillFiles.loading') }}</span>
                </div>
                <div v-if="contentsError" class="files-editor-hint files-editor-warn">{{ contentsError }}</div>
                <n-input
                  v-model:value="draftContent"
                  class="ordinary-file-content-input"
                  type="textarea"
                  :autosize="{ minRows: 10, maxRows: 24 }"
                  :placeholder="t('skillFiles.contentPlaceholder')"
                  :disabled="contentsLoading"
                />
                <div class="files-editor-actions">
                  <n-button
                    class="ordinary-file-save-btn"
                    type="primary"
                    size="small"
                    :loading="fileSaving"
                    :disabled="contentsLoading"
                    @click="saveExistingFile"
                  >
                    {{ t('skillFiles.save') }}
                  </n-button>
                  <n-button
                    class="ordinary-file-delete-selected-btn"
                    size="small"
                    secondary
                    :loading="fileDeleting === selectedPath"
                    @click="askDeleteFile(selectedPath)"
                  >
                    {{ t('skillFiles.delete') }}
                  </n-button>
                </div>
              </template>

              <div v-else class="files-editor-empty">{{ t('skillFiles.emptyHint') }}</div>
            </section>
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
import { NTooltip, useDialog, useMessage } from 'naive-ui';
import { t } from '@/composables/i18n';
import {
  deleteSkillFile,
  exportSkillMd,
  exportSkillZip,
  fetchSkill,
  listSkillFiles,
  publishSkill,
  putSkillFile,
  setSkillEnabled,
  updateSkill,
  type SkillFileEntry,
  type SkillItem,
  type SkillPayload,
} from '@/api/skills';
import SkillVersionHistoryModal from './SkillVersionHistoryModal.vue';
import { readZipTextEntries } from './skillZipRead';

const route = useRoute();
const router = useRouter();
const message = useMessage();
const dialog = useDialog();

const loading = ref(false);
const loadError = ref('');
const saving = ref(false);
const publishing = ref(false);
const exporting = ref(false);
const exportingZip = ref(false);
const switchingEnabled = ref(false);
const versionHistoryVisible = ref(false);

const skill = ref<SkillItem | null>(null);
const name = ref('');
const description = ref('');
const markdown = ref('');

// T-0084: directory files panel (references/ scripts/ assets/).
type FileGroupKey = 'references' | 'scripts' | 'assets';
type FileEditorMode = 'none' | 'skillmd' | 'new' | 'file';
const RESOURCE_PREFIXES: FileGroupKey[] = ['references', 'scripts', 'assets'];
const MAX_FILE_BYTES = 8 * 1024 * 1024;

const files = ref<SkillFileEntry[]>([]);
const filesLoading = ref(false);
const filesError = ref('');
const fileContents = ref<Record<string, string>>({});
const contentsLoaded = ref(false);
const contentsLoading = ref(false);
const contentsError = ref('');
const editorMode = ref<FileEditorMode>('none');
const selectedPath = ref('');
const newPath = ref('references/');
const newContent = ref('');
const draftContent = ref('');
const fileSaving = ref(false);
const fileDeleting = ref('');
const fileUploading = ref(false);
const uploadDir = ref<FileGroupKey>('references');
const fileInputRef = ref<HTMLInputElement | null>(null);

const uploadDirOptions = [
  { label: 'references/', value: 'references' },
  { label: 'scripts/', value: 'scripts' },
  { label: 'assets/', value: 'assets' },
];

const fileGroups = computed(() => RESOURCE_PREFIXES.map((key) => ({
  key,
  label: `${key}/`,
  files: files.value.filter((file) => file.path.startsWith(`${key}/`)),
})));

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
  const previousId = skill.value?.id;
  skill.value = detail;
  name.value = detail.name || '';
  description.value = detail.description || '';
  markdown.value = String(detail.skillMarkdown ?? detail.config?.skillMarkdown ?? '');
  if (previousId !== detail.id) {
    resetFilePanel();
    void loadFiles();
  }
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
    // A reload (route change / rollback) may have changed the package files.
    contentsLoaded.value = false;
    void loadFiles();
    if (editorMode.value === 'file' && selectedPath.value) void selectFile(selectedPath.value);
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

// ---------------------------------------------------------------------------
// T-0084: directory files (references/ scripts/ assets/) + ZIP export
// ---------------------------------------------------------------------------
function isResourceFilePath(path: string): boolean {
  if (!path || path !== path.trim() || path.includes('\\') || path.includes('..')) return false;
  return RESOURCE_PREFIXES.some((prefix) => path.startsWith(`${prefix}/`) && path.length > prefix.length + 1);
}

function formatFileSize(size: number): string {
  const value = Number(size) || 0;
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / (1024 * 1024)).toFixed(2)} MB`;
}

function replaceFiles(next: SkillFileEntry[] | undefined): void {
  if (Array.isArray(next)) files.value = next;
}

function resetFilePanel(): void {
  files.value = [];
  filesError.value = '';
  fileContents.value = {};
  contentsLoaded.value = false;
  contentsError.value = '';
  editorMode.value = 'none';
  selectedPath.value = '';
  newPath.value = 'references/';
  newContent.value = '';
  draftContent.value = '';
}

async function loadFiles(): Promise<void> {
  const current = skill.value;
  if (!current?.id) return;
  filesLoading.value = true;
  filesError.value = '';
  try {
    const list = await listSkillFiles(current.id);
    if (skill.value?.id !== current.id) return;
    files.value = list;
    if (editorMode.value === 'file' && selectedPath.value && !list.some((file) => file.path === selectedPath.value)) {
      editorMode.value = 'none';
      selectedPath.value = '';
    }
  } catch (error: any) {
    filesError.value = t('skillFiles.loadFailed', { reason: errorText(error) });
  } finally {
    filesLoading.value = false;
  }
}

async function reloadFiles(): Promise<void> {
  await loadFiles();
}

async function loadAllFileContents(force = false): Promise<void> {
  const current = skill.value;
  if (!current?.id) return;
  if (contentsLoaded.value && !force) return;
  if (contentsLoading.value) return;
  contentsLoading.value = true;
  contentsError.value = '';
  try {
    const blob = await exportSkillZip(current.id);
    const entries = await readZipTextEntries(await blob.arrayBuffer());
    const map: Record<string, string> = {};
    for (const [path, content] of Object.entries(entries)) {
      if (isResourceFilePath(path)) map[path] = content;
    }
    if (skill.value?.id !== current.id) return;
    fileContents.value = map;
    contentsLoaded.value = true;
  } catch (error: any) {
    contentsError.value = t('skillFiles.contentLoadFailed', { reason: errorText(error) });
  } finally {
    contentsLoading.value = false;
  }
}

function selectSkillMd(): void {
  editorMode.value = 'skillmd';
  selectedPath.value = 'SKILL.md';
  contentsError.value = '';
}

async function selectFile(path: string): Promise<void> {
  editorMode.value = 'file';
  selectedPath.value = path;
  contentsError.value = '';
  if (!(path in fileContents.value)) await loadAllFileContents();
  draftContent.value = fileContents.value[path] ?? '';
}

function openNewFile(prefix?: FileGroupKey): void {
  editorMode.value = 'new';
  selectedPath.value = '';
  newPath.value = prefix ? `${prefix}/` : 'references/';
  newContent.value = '';
  contentsError.value = '';
}

function cancelNewFile(): void {
  editorMode.value = 'none';
  newPath.value = 'references/';
  newContent.value = '';
}

async function saveNewFile(): Promise<void> {
  const current = skill.value;
  if (!current?.id || fileSaving.value) return;
  const path = newPath.value.trim();
  if (!isResourceFilePath(path)) {
    message.warning(t('skillFiles.pathInvalid'));
    return;
  }
  fileSaving.value = true;
  try {
    const result = await putSkillFile(current.id, path, newContent.value);
    replaceFiles(result.files);
    fileContents.value = { ...fileContents.value, [path]: newContent.value };
    selectedPath.value = path;
    editorMode.value = 'file';
    draftContent.value = newContent.value;
    newContent.value = '';
    contentsError.value = '';
    message.success(t('skillFiles.saved'));
  } catch (error: any) {
    message.error(t('skillFiles.saveFailed', { reason: errorText(error) }));
  } finally {
    fileSaving.value = false;
  }
}

async function saveExistingFile(): Promise<void> {
  const current = skill.value;
  const path = selectedPath.value;
  if (!current?.id || !path || fileSaving.value) return;
  fileSaving.value = true;
  try {
    const result = await putSkillFile(current.id, path, draftContent.value);
    replaceFiles(result.files);
    fileContents.value = { ...fileContents.value, [path]: draftContent.value };
    message.success(t('skillFiles.saved'));
  } catch (error: any) {
    message.error(t('skillFiles.saveFailed', { reason: errorText(error) }));
  } finally {
    fileSaving.value = false;
  }
}

function askDeleteFile(path: string): void {
  if (!path || !skill.value?.id) return;
  dialog.warning({
    title: t('skillFiles.deleteTitle'),
    content: t('skillFiles.deleteConfirm', { path }),
    positiveText: t('skillFiles.delete'),
    negativeText: t('skillFiles.cancel'),
    onPositiveClick: async () => {
      const current = skill.value;
      if (!current?.id || fileDeleting.value) return;
      fileDeleting.value = path;
      try {
        const result = await deleteSkillFile(current.id, path);
        replaceFiles(result.files);
        const nextContents = { ...fileContents.value };
        delete nextContents[path];
        fileContents.value = nextContents;
        if (selectedPath.value === path && editorMode.value === 'file') {
          selectedPath.value = '';
          editorMode.value = 'none';
        }
        message.success(t('skillFiles.deleted'));
      } catch (error: any) {
        message.error(t('skillFiles.deleteFailed', { reason: errorText(error) }));
      } finally {
        fileDeleting.value = '';
      }
    },
  });
}

function triggerUpload(): void {
  if (fileUploading.value) return;
  fileInputRef.value?.click();
}

function uploadFileName(raw: string): string {
  return String(raw || '').split(/[\\/]/).pop()?.trim() || '';
}

async function handleUploadChange(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement;
  const picked = Array.from(input.files || []);
  input.value = '';
  const current = skill.value;
  if (!current?.id || !picked.length || fileUploading.value) return;
  fileUploading.value = true;
  let ok = 0;
  let failed = 0;
  let firstError = '';
  let lastFiles: SkillFileEntry[] | undefined;
  let lastPath = '';
  const uploaded: Record<string, string> = {};
  try {
    for (const file of picked) {
      const base = uploadFileName(file.name);
      const path = `${uploadDir.value}/${base}`;
      try {
        if (!base || !isResourceFilePath(path)) throw new Error(t('skillFiles.pathInvalid'));
        if (file.size > MAX_FILE_BYTES) throw new Error(t('skillFiles.uploadTooLarge'));
        const content = await file.text();
        if (content.includes('\u0000')) throw new Error(t('skillFiles.uploadNotText'));
        const result = await putSkillFile(current.id, path, content);
        lastFiles = result.files;
        lastPath = path;
        uploaded[path] = content;
        ok += 1;
      } catch (error: any) {
        failed += 1;
        if (!firstError) firstError = errorText(error);
      }
    }
    replaceFiles(lastFiles);
    if (lastPath) {
      fileContents.value = { ...fileContents.value, ...uploaded };
      selectedPath.value = lastPath;
      editorMode.value = 'file';
      contentsError.value = '';
      draftContent.value = uploaded[lastPath] ?? '';
    }
    if (failed === 0) message.success(t('skillFiles.uploadSuccess', { count: ok }));
    else if (ok > 0) message.warning(t('skillFiles.uploadPartial', { ok, failed, reason: firstError }));
    else message.error(t('skillFiles.uploadFailed', { reason: firstError }));
  } finally {
    fileUploading.value = false;
  }
}

function downloadBlob(filename: string, blob: Blob): void {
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

async function handleExportSkillZip(): Promise<void> {
  if (!skill.value || exportingZip.value) return;
  exportingZip.value = true;
  try {
    const blob = await exportSkillZip(skill.value.id);
    const base = String(skill.value.package?.slug || skill.value.name || skill.value.id || 'skill')
      .trim()
      .replace(/[\\/:*?"<>|]+/g, '-')
      .replace(/\s+/g, '-');
    downloadBlob(`${base || 'skill'}.zip`, blob);
    message.success(t('skillFiles.exportZipSuccess'));
  } catch (error: any) {
    message.error(t('skillFiles.exportZipFailed', { reason: errorText(error) }));
  } finally {
    exportingZip.value = false;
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

/* T-0084: directory files panel */
.ordinary-files-card :deep(.n-card__content) {
  gap: 14px;
}

.files-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.files-head-text {
  min-width: 220px;
}

.files-title {
  color: #0f1f45;
  font-size: 15px;
  font-weight: 800;
}

.files-subtitle {
  margin-top: 4px;
  color: #7a8797;
  font-size: 12px;
  line-height: 1.6;
}

.files-toolbar {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.ordinary-file-upload-input {
  display: none;
}

.files-alert {
  margin: 0;
}

.files-layout {
  display: grid;
  grid-template-columns: minmax(220px, 280px) minmax(0, 1fr);
  gap: 14px;
  min-height: 320px;
}

.files-tree {
  display: flex;
  flex-direction: column;
  gap: 2px;
  max-height: 520px;
  padding: 8px;
  overflow: auto;
  border: 1px solid #e6ebf5;
  border-radius: 10px;
  background: #f8faff;
}

.file-node {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  min-width: 0;
  padding: 6px 8px;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: #26344f;
  font-size: 13px;
  text-align: left;
  cursor: pointer;
}

.file-node:hover {
  background: #eaf0fd;
}

.file-node-active {
  background: #e0eaff;
  color: #1d4ed8;
  font-weight: 600;
}

.file-node-name {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.file-node-size {
  flex: none;
  color: #8a96a8;
  font-size: 11px;
}

.file-node-badge {
  flex: none;
  padding: 1px 6px;
  border-radius: 999px;
  background: #e8eef9;
  color: #5b6b85;
  font-size: 11px;
  line-height: 1.6;
}

.file-row {
  display: flex;
  align-items: center;
  gap: 2px;
}

.file-row .file-node {
  flex: 1 1 auto;
}

.file-row .ordinary-file-delete-btn {
  flex: none;
  color: #8a96a8;
}

.file-group {
  display: flex;
  flex-direction: column;
  gap: 1px;
  margin-top: 6px;
}

.file-group-title {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 4px 8px 2px;
  color: #5b6b85;
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.02em;
}

.file-group-count {
  padding: 0 6px;
  border-radius: 999px;
  background: #e8eef9;
  color: #5b6b85;
  font-size: 11px;
  font-weight: 600;
}

.file-group-empty {
  padding: 3px 8px 5px 18px;
  color: #98a3b3;
  font-size: 12px;
}

.files-editor {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
  padding: 12px;
  border: 1px solid #e6ebf5;
  border-radius: 10px;
  background: #fff;
}

.files-editor-head {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.files-editor-path {
  min-width: 0;
  overflow-wrap: anywhere;
  color: #0f1f45;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 13px;
  font-weight: 700;
}

.files-editor-hint {
  color: #7a8797;
  font-size: 12px;
  line-height: 1.6;
}

.files-editor-warn {
  color: #b45309;
}

.files-field-label {
  color: #4a5d7c;
  font-size: 12px;
  font-weight: 700;
}

.files-editor-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.files-editor-empty {
  display: flex;
  flex: 1 1 auto;
  align-items: center;
  justify-content: center;
  min-height: 220px;
  padding: 16px;
  color: #8a96a8;
  font-size: 13px;
  line-height: 1.7;
  text-align: center;
}

.files-skillmd-preview {
  max-height: 360px;
  margin: 0;
  padding: 12px 14px;
  overflow: auto;
  border-radius: 8px;
  background: #f8faff;
  color: #26344f;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, 'Liberation Mono', monospace;
  font-size: 12px;
  line-height: 1.7;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.ordinary-file-content-input :deep(textarea) {
  padding: 10px 12px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, 'Liberation Mono', monospace;
  font-size: 12.5px;
  line-height: 1.7;
}

@media (max-width: 768px) {
  .ordinary-hero {
    padding: 16px;
  }

  .ordinary-card :deep(.n-card__content) {
    padding: 16px;
  }

  .files-layout {
    grid-template-columns: 1fr;
  }
}
</style>
