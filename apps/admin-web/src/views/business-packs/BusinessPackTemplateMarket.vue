<template>
  <n-modal
    :show="show"
    preset="card"
    style="width: 980px; max-width: 94vw"
    :title="t('businessPacks.templates.title')"
    @update:show="emit('update:show', $event)"
  >
    <div class="tm-body" data-template-market>
      <p class="tm-sub">{{ t('businessPacks.templates.subtitle') }}</p>

      <section class="tm-save" data-template-save>
        <div class="tm-save-head">
          <div class="tm-save-copy">
            <strong>{{ t('businessPacks.templates.saveTitle') }}</strong>
            <span class="tm-current">
              {{ pack ? `${pack.presentation?.displayName || pack.name} · ${pack.id} · v${pack.version}` : t('businessPacks.templates.noPack') }}
            </span>
          </div>
          <n-button size="small" type="primary" secondary data-template-save-run :disabled="!pack" :loading="saving" @click="saveCurrent">
            {{ saving ? t('businessPacks.templates.saving') : t('businessPacks.templates.save') }}
          </n-button>
        </div>
        <div class="tm-save-grid">
          <label class="tm-field">
            <span>{{ t('businessPacks.templates.saveName') }}</span>
            <n-input v-model:value="saveName" size="small" :maxlength="120" :disabled="!pack" :placeholder="t('businessPacks.templates.saveNamePlaceholder')" />
          </label>
          <label class="tm-field">
            <span>{{ t('businessPacks.templates.saveTags') }}</span>
            <n-input v-model:value="saveTags" size="small" :disabled="!pack" :placeholder="t('businessPacks.templates.saveTagsPlaceholder')" />
          </label>
          <label class="tm-field tm-field-full">
            <span>{{ t('businessPacks.templates.saveDescription') }}</span>
            <n-input v-model:value="saveDescription" size="small" :maxlength="1000" :disabled="!pack" />
          </label>
        </div>
        <p class="tm-hint">{{ t('businessPacks.templates.saveHint') }}</p>
      </section>

      <div class="tm-list-head">
        <div class="tm-counts">
          <span class="tm-count builtin">{{ t('businessPacks.templates.builtinCount', { count: builtinTemplates.length }) }}</span>
          <span class="tm-count custom">{{ t('businessPacks.templates.customCount', { count: customTemplates.length }) }}</span>
        </div>
        <n-button size="tiny" secondary data-template-refresh :loading="loading" @click="loadTemplates">
          {{ t('businessPacks.templates.refresh') }}
        </n-button>
      </div>
      <div v-if="loadError" class="tm-error" role="alert">{{ loadError }}</div>

      <n-spin :show="loading">
        <div class="tm-sections">
          <section v-for="group in groups" :key="group.key" class="tm-section" :data-template-section="group.key">
            <h4 class="tm-section-title">
              {{ group.label }} <span>{{ group.items.length }}</span>
            </h4>
            <p v-if="!group.items.length" class="tm-empty">{{ group.empty }}</p>
            <div v-else class="tm-grid">
              <article v-for="item in group.items" :key="item.id" class="tm-card" :data-template-card="item.id">
                <div class="tm-card-head">
                  <span class="tm-avatar" aria-hidden="true">{{ item.avatar || '📦' }}</span>
                  <div class="tm-card-title">
                    <strong>{{ item.displayName || item.name }}</strong>
                    <div class="tm-card-meta">
                      <span class="tm-source" :class="item.source">{{ item.source === 'builtin' ? t('businessPacks.templates.builtin') : t('businessPacks.templates.custom') }}</span>
                      <span>v{{ item.version }}</span>
                      <span>{{ t('businessPacks.templates.stages', { count: item.stages }) }}</span>
                    </div>
                  </div>
                </div>
                <p class="tm-desc">{{ item.description }}</p>
                <p class="tm-flow">
                  <template v-for="(stage, index) in (item.packPreview?.stages || []).slice(0, 4)" :key="stage.id || index">
                    <span>{{ stage.title || stage.id }}</span>
                    <i v-if="index < Math.min(item.packPreview.stages.length, 4) - 1">→</i>
                  </template>
                  <em v-if="(item.packPreview?.stages?.length || 0) > 4">+{{ item.packPreview.stages.length - 4 }}</em>
                </p>
                <div v-if="item.tags.length" class="tm-tags">
                  <span v-for="tag in item.tags" :key="tag" class="tm-tag">{{ tag }}</span>
                </div>
                <div class="tm-card-foot">
                  <span class="tm-kit">{{ item.uiKit?.name ? 'uiKit · ' + item.uiKit.name : 'uiKit · —' }}</span>
                  <div class="tm-card-actions">
                    <n-popconfirm
                      v-if="item.source === 'custom'"
                      :positive-text="t('businessPacks.templates.delete')"
                      :negative-text="t('businessPacks.templates.cancel')"
                      @positive-click="removeTemplate(item)"
                    >
                      <template #trigger>
                        <n-button size="tiny" quaternary type="error" :loading="deletingId === item.id">
                          {{ t('businessPacks.templates.delete') }}
                        </n-button>
                      </template>
                      {{ t('businessPacks.templates.deleteConfirm', { name: item.displayName || item.name }) }}
                    </n-popconfirm>
                    <n-button size="tiny" type="primary" secondary data-template-install :disabled="!item.packPreview" @click="openInstall(item)">
                      {{ t('businessPacks.templates.install') }}
                    </n-button>
                  </div>
                </div>
              </article>
            </div>
          </section>
        </div>
      </n-spin>
    </div>
    <template #footer>
      <div class="tm-actions">
        <n-button size="small" secondary @click="emit('update:show', false)">{{ t('businessPacks.templates.close') }}</n-button>
      </div>
    </template>
  </n-modal>

  <n-modal
    v-model:show="installOpen"
    preset="card"
    style="width: 460px; max-width: 94vw"
    :title="t('businessPacks.templates.installTitle', { name: installTarget?.displayName || installTarget?.name || '' })"
  >
    <div class="tm-install-form" data-template-install-form>
      <label class="tm-field">
        <span>{{ t('businessPacks.templates.newPackId') }}</span>
        <n-input v-model:value="installForm.id" size="small" placeholder="my-pack-copy" />
      </label>
      <label class="tm-field">
        <span>{{ t('businessPacks.templates.newPackName') }}</span>
        <n-input v-model:value="installForm.name" size="small" />
      </label>
      <label class="tm-field">
        <span>{{ t('businessPacks.templates.newAgentKey') }}</span>
        <n-input v-model:value="installForm.agentKey" size="small" placeholder="my-pack-copy" />
      </label>
      <label class="tm-field">
        <span>{{ t('businessPacks.templates.newAgentName') }}</span>
        <n-input v-model:value="installForm.agentName" size="small" />
      </label>
      <label class="tm-field">
        <span>{{ t('businessPacks.templates.version') }}</span>
        <n-input v-model:value="installForm.version" size="small" placeholder="0.1.0" />
      </label>
      <p v-if="installIssue" class="tm-issue" role="alert" data-template-install-issue>{{ installIssue }}</p>
      <p class="tm-hint">{{ t('businessPacks.templates.installHint') }}</p>
    </div>
    <template #footer>
      <div class="tm-actions">
        <n-button size="small" secondary @click="installOpen = false">{{ t('businessPacks.templates.cancel') }}</n-button>
        <n-button
          size="small"
          type="primary"
          data-template-install-confirm
          :loading="installing"
          :disabled="!!installIssue"
          @click="confirmInstall"
        >
          {{ installing ? t('businessPacks.templates.installing') : t('businessPacks.templates.installConfirm') }}
        </n-button>
      </div>
    </template>
  </n-modal>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue';
import { NButton, NInput, NModal, NPopconfirm, NSpin, useMessage } from 'naive-ui';
import { t } from '@/composables/i18n';
import {
  deleteBusinessPackTemplate,
  fetchBusinessPackTemplates,
  installBusinessPackTemplate,
  saveBusinessPackTemplate,
  type BusinessPackSpec,
  type BusinessPackTemplate,
} from '@/api/business-packs';

const props = defineProps<{ show: boolean; pack: BusinessPackSpec | null; existingPackIds?: string[] }>();
const emit = defineEmits<{
  (event: 'update:show', value: boolean): void;
  (event: 'installed', payload: { pack: BusinessPackSpec; template: BusinessPackTemplate }): void;
}>();
const message = useMessage();

const templates = ref<BusinessPackTemplate[]>([]);
const loading = ref(false);
const loadError = ref('');
const saving = ref(false);
const saveName = ref('');
const saveDescription = ref('');
const saveTags = ref('');
const deletingId = ref('');

const installOpen = ref(false);
const installing = ref(false);
const installTarget = ref<BusinessPackTemplate | null>(null);
const installForm = reactive({ id: '', name: '', agentKey: '', agentName: '', version: '0.1.0' });

const PACK_ID_RE = /^[a-z][a-z0-9-]{1,47}$/;
const AGENT_KEY_RE = /^[a-z][a-z0-9_-]{1,47}$/;
const VERSION_RE = /^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z.-]+)?$/;

const builtinTemplates = computed(() => templates.value.filter((item) => item.source === 'builtin'));
const customTemplates = computed(() => templates.value.filter((item) => item.source === 'custom'));
const groups = computed(() => [
  { key: 'builtin', label: t('businessPacks.templates.builtin'), items: builtinTemplates.value, empty: '' },
  { key: 'custom', label: t('businessPacks.templates.custom'), items: customTemplates.value, empty: t('businessPacks.templates.empty') },
]);

const installIssue = computed(() => {
  if (!installOpen.value) return '';
  const id = installForm.id.trim();
  const agentKey = installForm.agentKey.trim();
  const version = installForm.version.trim();
  if (!PACK_ID_RE.test(id)) return t('businessPacks.templates.invalidPackId');
  if (!AGENT_KEY_RE.test(agentKey)) return t('businessPacks.templates.invalidAgentKey');
  if (!installForm.name.trim() || !installForm.agentName.trim()) return t('businessPacks.templates.required');
  if (!VERSION_RE.test(version)) return t('businessPacks.templates.invalidVersion');
  if ((props.existingPackIds || []).includes(id)) return t('businessPacks.templates.idTaken');
  return '';
});

function errorSummary(error: any): string {
  const detail = error?.response?.data?.detail;
  if (Array.isArray(detail)) {
    return detail.map((item: any) => {
      const location = Array.isArray(item?.loc) ? item.loc.filter((part: any) => part !== 'body').join('.') : '';
      return `${location ? location + ': ' : ''}${item?.msg || JSON.stringify(item)}`;
    }).join('; ');
  }
  if (detail && typeof detail === 'object') return String(detail.message || JSON.stringify(detail));
  if (typeof detail === 'string' && detail) return detail;
  return error?.message || String(error);
}

function resetSaveForm(): void {
  saveName.value = props.pack?.name || '';
  saveDescription.value = props.pack?.presentation?.displayDescription || props.pack?.description || '';
  saveTags.value = '';
}

async function loadTemplates(): Promise<void> {
  loading.value = true;
  loadError.value = '';
  try {
    templates.value = await fetchBusinessPackTemplates();
  } catch (error: any) {
    loadError.value = `${t('businessPacks.templates.loadFailed')}: ${errorSummary(error)}`;
  } finally {
    loading.value = false;
  }
}

async function saveCurrent(): Promise<void> {
  if (!props.pack || saving.value) return;
  let snapshot: BusinessPackSpec;
  try {
    snapshot = JSON.parse(JSON.stringify(props.pack)) as BusinessPackSpec;
  } catch {
    message.error(t('businessPacks.templates.actionFailed', { reason: 'manifest is not serializable' }));
    return;
  }
  saving.value = true;
  try {
    const tags = saveTags.value.split(/[,，\n]/).map((item) => item.trim()).filter(Boolean);
    const saved = await saveBusinessPackTemplate({
      pack: snapshot,
      name: saveName.value.trim() || undefined,
      description: saveDescription.value.trim() || undefined,
      tags,
    });
    templates.value = [saved, ...templates.value.filter((item) => item.id !== saved.id)];
    message.success(t('businessPacks.templates.saved', { name: saved.displayName || saved.name }));
  } catch (error: any) {
    message.error(t('businessPacks.templates.actionFailed', { reason: errorSummary(error) }));
  } finally {
    saving.value = false;
  }
}

function openInstall(item: BusinessPackTemplate): void {
  const baseId = (item.packPreview?.id || 'template').replace(/[^a-z0-9-]/g, '-').replace(/^-+|-+$/g, '') || 'template';
  let candidate = `${baseId}-copy`.slice(0, 48).replace(/-+$/, '');
  let n = 1;
  while ((props.existingPackIds || []).includes(candidate)) {
    n += 1;
    candidate = `${baseId}-copy-${n}`.slice(0, 48).replace(/-+$/, '');
  }
  installTarget.value = item;
  installForm.id = candidate;
  installForm.name = `${item.packPreview?.displayName || item.displayName || item.name} 副本`;
  installForm.agentKey = candidate;
  installForm.agentName = item.packPreview?.agentName || item.name;
  installForm.version = '0.1.0';
  installOpen.value = true;
}

async function confirmInstall(): Promise<void> {
  const target = installTarget.value;
  if (!target || installing.value || installIssue.value) return;
  installing.value = true;
  try {
    const result = await installBusinessPackTemplate(target.id, {
      id: installForm.id.trim(),
      name: installForm.name.trim(),
      agentKey: installForm.agentKey.trim(),
      agentName: installForm.agentName.trim(),
      version: installForm.version.trim(),
    });
    installOpen.value = false;
    emit('installed', { pack: result.pack, template: target });
  } catch (error: any) {
    message.error(t('businessPacks.templates.actionFailed', { reason: errorSummary(error) }));
  } finally {
    installing.value = false;
  }
}

async function removeTemplate(item: BusinessPackTemplate): Promise<void> {
  if (deletingId.value) return;
  deletingId.value = item.id;
  try {
    await deleteBusinessPackTemplate(item.id);
    templates.value = templates.value.filter((entry) => entry.id !== item.id);
    message.success(t('businessPacks.templates.deleted', { name: item.displayName || item.name }));
  } catch (error: any) {
    message.error(t('businessPacks.templates.actionFailed', { reason: errorSummary(error) }));
  } finally {
    deletingId.value = '';
  }
}

watch(() => props.show, (value) => {
  if (!value) return;
  resetSaveForm();
  void loadTemplates();
});
</script>

<style scoped>
.tm-body { display: flex; flex-direction: column; gap: 12px; max-height: 72vh; overflow-y: auto; padding-right: 3px; }
.tm-sub { margin: 0; font-size: 12px; line-height: 1.6; color: #64748b; }
.tm-save { display: flex; flex-direction: column; gap: 8px; padding: 11px 12px; border: 1px solid #dfe6f0; border-radius: 13px; background: linear-gradient(160deg, #f8faff, #ffffff 62%); }
.tm-save-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.tm-save-copy { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.tm-save-copy strong { font-size: 12px; color: #17243e; }
.tm-current { font-size: 10px; color: #7d8fb0; font-family: ui-monospace, Consolas, monospace; overflow-wrap: anywhere; }
.tm-save-grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 8px 10px; }
.tm-field { display: flex; flex-direction: column; gap: 4px; font-size: 11px; color: #475569; min-width: 0; }
.tm-field-full { grid-column: 1 / -1; }
.tm-hint { margin: 0; font-size: 11px; line-height: 1.55; color: #6c7e9a; }
.tm-list-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.tm-counts { display: flex; align-items: center; gap: 6px; }
.tm-count { padding: 2px 8px; border-radius: 999px; font-size: 10px; font-weight: 700; line-height: 1.6; }
.tm-count.builtin { background: #eaf2ff; color: #34569a; }
.tm-count.custom { background: #f4edfc; color: #68488a; }
.tm-error { padding: 7px 9px; border-radius: 8px; background: #fdf0ee; color: #a2362b; font-size: 12px; line-height: 1.5; }
.tm-sections { display: flex; flex-direction: column; gap: 14px; }
.tm-section-title { display: flex; align-items: center; gap: 6px; margin: 0 0 7px; font-size: 11px; font-weight: 760; letter-spacing: .06em; color: #354967; text-transform: uppercase; }
.tm-section-title span { display: inline-grid; place-items: center; min-width: 18px; height: 17px; border-radius: 999px; background: #e8eef9; color: #5b6f91; font-size: 9px; letter-spacing: 0; }
.tm-empty { margin: 0; padding: 14px; border: 1px dashed #d4deeb; border-radius: 11px; font-size: 11px; color: #7d8fb0; text-align: center; }
.tm-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(270px, 1fr)); gap: 10px; }
.tm-card { display: flex; flex-direction: column; gap: 7px; padding: 11px; border: 1px solid #dfe6f0; border-radius: 13px; background: #fff; box-shadow: 0 4px 14px rgba(24, 40, 73, .035); min-width: 0; }
.tm-card-head { display: flex; align-items: flex-start; gap: 8px; }
.tm-avatar { flex: none; display: grid; place-items: center; width: 32px; height: 32px; border-radius: 10px; background: #eef3fc; font-size: 17px; }
.tm-card-title { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
.tm-card-title strong { font-size: 12px; color: #1c2c4a; overflow-wrap: anywhere; }
.tm-card-meta { display: flex; align-items: center; flex-wrap: wrap; gap: 5px; font-size: 9px; color: #8898ae; }
.tm-source { padding: 1px 6px; border-radius: 999px; font-weight: 700; }
.tm-source.builtin { background: #eaf2ff; color: #34569a; }
.tm-source.custom { background: #f4edfc; color: #68488a; }
.tm-desc { margin: 0; font-size: 10px; line-height: 1.55; color: #6c7e9a; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.tm-flow { display: flex; align-items: center; flex-wrap: wrap; gap: 4px; margin: 0; font-size: 10px; color: #4d607f; }
.tm-flow i { font-style: normal; color: #9fb0c7; }
.tm-flow em { font-style: normal; color: #8a99af; }
.tm-tags { display: flex; flex-wrap: wrap; gap: 4px; }
.tm-tag { padding: 1px 7px; border-radius: 999px; background: #f1f4f9; color: #5b6f91; font-size: 9px; font-weight: 650; }
.tm-card-foot { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-top: auto; padding-top: 7px; border-top: 1px dashed #e7edf5; }
.tm-kit { font-size: 9px; color: #8a99af; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tm-card-actions { display: flex; align-items: center; gap: 4px; flex: none; }
.tm-actions { display: flex; justify-content: flex-end; gap: 8px; }
.tm-install-form { display: flex; flex-direction: column; gap: 9px; }
.tm-issue { margin: 0; padding: 6px 8px; border-radius: 8px; background: #fdf0ee; color: #a2362b; font-size: 11px; line-height: 1.5; }
@media (max-width: 640px) { .tm-save-grid { grid-template-columns: 1fr; } .tm-save-head { align-items: flex-start; flex-direction: column; } }
</style>
