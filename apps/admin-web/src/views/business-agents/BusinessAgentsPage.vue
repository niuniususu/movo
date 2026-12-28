<template>
  <div class="page-stack business-agents-page">
    <div class="page-head">
      <h1 class="page-title">{{ t('businessAgents.title') }}</h1>
      <p class="page-subtitle">{{ t('businessAgents.subtitle') }}</p>
    </div>

    <n-card class="list-card" :bordered="false" size="large">
      <div class="toolbar">
        <n-input v-model:value="keyword" clearable :placeholder="t('businessAgents.searchPlaceholder')" class="keyword-input" />
        <n-space :size="10">
          <n-button secondary :loading="loading" @click="load">{{ t('businessAgents.refresh') }}</n-button>
          <n-button type="primary" strong @click="openCreate">{{ t('businessAgents.create') }}</n-button>
        </n-space>
      </div>

      <n-alert v-if="loadError" type="error" :bordered="false" class="list-alert">{{ loadError }}</n-alert>

      <n-spin :show="loading">
        <n-data-table
          v-if="filteredRows.length"
          :columns="columns"
          :data="filteredRows"
          :row-key="rowKey"
          :bordered="false"
          size="small"
          :scroll-x="1150"
        />
        <div v-else class="empty-shell">
          <n-empty :description="loadError ? t('businessAgents.msg.loadFailed') : t('businessAgents.empty')">
            <template #extra>
              <div class="empty-extra">
                <n-text depth="3">{{ t('businessAgents.emptyHint') }}</n-text>
                <n-button type="primary" size="small" @click="openCreate">{{ t('businessAgents.create') }}</n-button>
              </div>
            </template>
          </n-empty>
        </div>
      </n-spin>
    </n-card>

    <BusinessAgentCreateModal v-model:show="createVisible" @created="handleCreated" />

    <BusinessAgentVersionsDrawer
      v-model:show="versionsVisible"
      :agent="versionsAgent"
      @changed="handleVersionChanged"
    />

    <BusinessAgentPreviewDrawer v-model:show="previewVisible" :agent="previewAgent" />

    <n-modal
      :show="!!pending"
      preset="dialog"
      :title="confirmTitle"
      :positive-text="t('businessAgents.confirm')"
      :negative-text="t('businessAgents.cancel')"
      :positive-button-props="{ type: confirmPositiveType, loading: confirmBusy }"
      :mask-closable="!confirmBusy"
      :closable="!confirmBusy"
      @positive-click="confirmAction"
      @update:show="handleConfirmVisible"
    >
      <div class="confirm-text">{{ confirmText }}</div>
      <n-text v-if="pending?.kind === 'delete' && pending.agent.publishedVersion > 0" depth="3" class="confirm-note">
        {{ t('businessAgents.deletePublishedNote') }}
      </n-text>
    </n-modal>
  </div>
</template>

<script setup lang="ts">
import { computed, h, onMounted, ref } from 'vue';
import { useRouter } from 'vue-router';
import {
  NAlert,
  NButton,
  NCard,
  NDataTable,
  NEmpty,
  NInput,
  NModal,
  NSpace,
  NSpin,
  NTag,
  NText,
  useMessage,
  type DataTableColumns,
} from 'naive-ui';
import {
  deleteBusinessAgent,
  disableBusinessAgent,
  enableBusinessAgent,
  fetchBusinessAgents,
  publishBusinessAgent,
  type BusinessAgent,
} from '@/api/business-agents';
import { t, useLocale } from '@/composables/i18n';
import { formatAdminDateTime } from '@/composables/adminTimezone';
import BusinessAgentCreateModal from './BusinessAgentCreateModal.vue';
import BusinessAgentVersionsDrawer from './BusinessAgentVersionsDrawer.vue';
import BusinessAgentPreviewDrawer from './BusinessAgentPreviewDrawer.vue';

type ConfirmKind = 'publish' | 'disable' | 'enable' | 'delete';
interface ConfirmState {
  kind: ConfirmKind;
  agent: BusinessAgent;
}

const message = useMessage();
const { locale } = useLocale();
const router = useRouter();

const loading = ref(false);
const loadError = ref('');
const rows = ref<BusinessAgent[]>([]);
const keyword = ref('');
let requestSequence = 0;

const createVisible = ref(false);
const versionsVisible = ref(false);
const versionsAgent = ref<BusinessAgent | null>(null);
const previewVisible = ref(false);
const previewAgent = ref<BusinessAgent | null>(null);
const pending = ref<ConfirmState | null>(null);
const confirmBusy = ref(false);

function rowKey(row: BusinessAgent): string {
  return row.id;
}

function errorText(error: any): string {
  const detail = error?.response?.data?.detail;
  if (typeof detail === 'string' && detail) return detail;
  if (Array.isArray(detail)) return detail.map((item: any) => item?.msg || JSON.stringify(item)).join('; ');
  return error?.message || String(error);
}

function statusLabel(status: string): string {
  const key = `businessAgents.status.${status || 'draft'}`;
  const label = t(key);
  return label === key ? status || 'draft' : label;
}

function statusTagType(status: string): 'success' | 'warning' | 'default' {
  return status === 'active' ? 'success' : status === 'disabled' ? 'default' : 'warning';
}

const filteredRows = computed(() => {
  const query = keyword.value.trim().toLowerCase();
  if (!query) return rows.value;
  return rows.value.filter((row) =>
    [row.key, row.name, row.description].some((value) => String(value || '').toLowerCase().includes(query)),
  );
});

async function load(): Promise<void> {
  const sequence = ++requestSequence;
  loading.value = true;
  loadError.value = '';
  try {
    const items = await fetchBusinessAgents();
    if (sequence !== requestSequence) return;
    rows.value = items;
    if (versionsAgent.value) {
      const fresh = items.find((item) => item.id === versionsAgent.value?.id);
      if (fresh) versionsAgent.value = fresh;
    }
  } catch (error: any) {
    if (sequence !== requestSequence) return;
    loadError.value = `${t('businessAgents.msg.loadFailed')}: ${errorText(error)}`;
  } finally {
    if (sequence === requestSequence) loading.value = false;
  }
}

function openCreate(): void {
  createVisible.value = true;
}

function handleCreated(created: BusinessAgent): void {
  createVisible.value = false;
  void router.push({ name: 'BusinessAgentPipeline', params: { id: created.id } });
}

function handleConfigure(row: BusinessAgent): void {
  void router.push({ name: 'BusinessAgentConfig', params: { id: row.id } });
}

function handlePipeline(row: BusinessAgent): void {
  void router.push({ name: 'BusinessAgentPipeline', params: { id: row.id } });
}

function openVersions(row: BusinessAgent): void {
  versionsAgent.value = row;
  versionsVisible.value = true;
}

function openPreview(row: BusinessAgent): void {
  previewAgent.value = row;
  previewVisible.value = true;
}

function ask(kind: ConfirmKind, agent: BusinessAgent): void {
  pending.value = { kind, agent };
}

async function handleVersionChanged(): Promise<void> {
  await load();
}

const confirmTitle = computed(() => {
  const kind = pending.value?.kind;
  if (kind === 'publish') return t('businessAgents.publishConfirmTitle');
  if (kind === 'disable') return t('businessAgents.disableConfirmTitle');
  if (kind === 'enable') return t('businessAgents.enableConfirmTitle');
  if (kind === 'delete') return t('businessAgents.deleteConfirmTitle');
  return '';
});

const confirmText = computed(() => {
  const current = pending.value;
  if (!current) return '';
  const { kind, agent } = current;
  if (kind === 'publish') return t('businessAgents.publishConfirm', { version: agent.publishedVersion + 1 });
  if (kind === 'disable') return t('businessAgents.disableConfirm', { key: agent.key });
  if (kind === 'enable') return t('businessAgents.enableConfirm', { key: agent.key });
  return t('businessAgents.deleteConfirm', { key: agent.key });
});

const confirmPositiveType = computed<'primary' | 'warning' | 'error'>(() => {
  const kind = pending.value?.kind;
  if (kind === 'delete') return 'error';
  if (kind === 'disable') return 'warning';
  return 'primary';
});

function handleConfirmVisible(value: boolean): void {
  if (!value && !confirmBusy.value) pending.value = null;
}

async function confirmAction(): Promise<void> {
  const current = pending.value;
  if (!current || confirmBusy.value) return;
  confirmBusy.value = true;
  const { kind, agent } = current;
  try {
    if (kind === 'publish') {
      const result = await publishBusinessAgent(agent.id);
      message.success(t('businessAgents.msg.published', { version: result.publishedVersion }));
    } else if (kind === 'disable') {
      await disableBusinessAgent(agent.id);
      message.success(t('businessAgents.msg.disabled'));
    } else if (kind === 'enable') {
      const result = await enableBusinessAgent(agent);
      message.success(
        result.via === 'activate'
          ? t('businessAgents.msg.enabledViaActivate', { version: agent.publishedVersion })
          : t('businessAgents.msg.enabled'),
      );
    } else {
      const result = await deleteBusinessAgent(agent.id);
      message.success(result.disabled ? t('businessAgents.msg.deletedDisabled') : t('businessAgents.msg.deleted'));
    }
    pending.value = null;
    await load();
  } catch (error: any) {
    message.error(t('businessAgents.msg.actionFailed', { reason: errorText(error) }));
    pending.value = null;
  } finally {
    confirmBusy.value = false;
  }
}

function actionButton(
  label: string,
  type: 'default' | 'primary' | 'warning' | 'error',
  onClick: () => void,
  solid = false,
) {
  return h(
    NButton,
    { size: 'tiny', secondary: !solid, type, onClick },
    { default: () => label },
  );
}

const columns = computed<DataTableColumns<BusinessAgent>>(() => {
  void locale.value;
  return [
    {
      title: t('businessAgents.col.key'),
      key: 'key',
      width: 150,
      render: (row) => h('code', { class: 'agent-key' }, row.key),
    },
    {
      title: t('businessAgents.col.name'),
      key: 'name',
      width: 310,
      render: (row) =>
        h('div', { class: 'agent-name-cell' }, [
          h('strong', { class: 'agent-name' }, row.name || row.key),
          h('span', { class: 'agent-desc', title: row.description || '' }, row.description || '—'),
        ]),
    },
    {
      title: t('businessAgents.col.status'),
      key: 'status',
      width: 100,
      render: (row) =>
        h(
          NTag,
          { size: 'small', bordered: false, type: statusTagType(row.status) },
          { default: () => statusLabel(row.status) },
        ),
    },
    {
      title: t('businessAgents.col.version'),
      key: 'publishedVersion',
      width: 110,
      render: (row) =>
        row.publishedVersion > 0
          ? h('span', { class: 'agent-version' }, `v${row.publishedVersion}`)
          : h(NText, { depth: 3 }, { default: () => t('businessAgents.version.none') }),
    },
    {
      title: t('businessAgents.col.updatedAt'),
      key: 'updatedAt',
      width: 170,
      render: (row) => formatAdminDateTime(row.updatedAt || row.createdAt),
    },
    {
      title: t('businessAgents.col.actions'),
      key: 'actions',
      width: 310,
      fixed: 'right',
      render: (row) =>
        h('div', { class: 'business-agents-actions' }, [
          actionButton('预览配置', 'default', () => openPreview(row)),
          actionButton(t('businessAgents.action.configure'), 'primary', () => handleConfigure(row), true),
          actionButton(t('businessAgents.action.pipeline'), 'primary', () => handlePipeline(row)),
          actionButton(t('businessAgents.action.versions'), 'default', () => openVersions(row)),
          actionButton(t('businessAgents.action.publish'), 'primary', () => ask('publish', row)),
          row.status === 'disabled'
            ? actionButton(t('businessAgents.action.enable'), 'default', () => ask('enable', row))
            : actionButton(t('businessAgents.action.disable'), 'warning', () => ask('disable', row)),
          actionButton(t('businessAgents.action.delete'), 'error', () => ask('delete', row)),
        ]),
    },
  ];
});

onMounted(() => {
  void load();
});
</script>

<style scoped>
.page-head {
  min-width: 0;
}
.page-title {
  margin: 0;
  font-size: 20px;
  font-weight: 700;
  line-height: 1.3;
}
.page-subtitle {
  margin: 6px 0 0;
  font-size: 13px;
  line-height: 1.6;
  opacity: 0.68;
}
.toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 14px;
}
.keyword-input {
  width: 300px;
  max-width: 100%;
}
.list-alert {
  margin-bottom: 12px;
}
.empty-shell {
  padding: 44px 0 36px;
}
.empty-extra {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
}
.confirm-text {
  line-height: 1.7;
  white-space: pre-wrap;
}
.confirm-note {
  display: block;
  margin-top: 8px;
  font-size: 12px;
  line-height: 1.6;
}
:deep(.business-agents-actions) {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}
:deep(.agent-key) {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  padding: 2px 6px;
  border-radius: 5px;
  background: rgba(128, 128, 128, 0.12);
  white-space: nowrap;
}
:deep(.agent-name-cell) {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  max-width: 276px;
}
:deep(.agent-name) {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 13px;
  line-height: 1.4;
}
:deep(.agent-desc) {
  font-size: 12px;
  opacity: 0.66;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 100%;
}
:deep(.agent-version) {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-weight: 600;
}
</style>
