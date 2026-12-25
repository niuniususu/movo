<template>
  <n-drawer :show="show" :width="800" placement="right" @update:show="handleShowUpdate">
    <n-drawer-content
      :title="`${t('businessAgents.versions.title')}${agent ? ' · ' + agent.name : ''}`"
      closable
      :native-scrollbar="false"
    >
      <div class="versions-toolbar">
        <n-text depth="3">
          <code class="mono">{{ agent?.key }}</code>
          · {{ t('businessAgents.col.version') }}:
          <strong>{{ currentVersion > 0 ? `v${currentVersion}` : t('businessAgents.version.none') }}</strong>
        </n-text>
        <n-space :size="8">
          <n-button size="small" secondary :loading="loading" @click="load">{{ t('businessAgents.versions.refresh') }}</n-button>
          <n-popconfirm
            :positive-text="t('businessAgents.confirm')"
            :negative-text="t('businessAgents.cancel')"
            @positive-click="publish"
          >
            <template #trigger>
              <n-button size="small" type="primary" :loading="publishing" :disabled="!agent || loading">
                {{ t('businessAgents.versions.publishNew') }}
              </n-button>
            </template>
            {{ t('businessAgents.publishConfirm', { version: currentVersion + 1 }) }}
          </n-popconfirm>
        </n-space>
      </div>

      <n-alert v-if="loadError" type="error" :bordered="false" class="versions-alert">{{ loadError }}</n-alert>

      <n-spin :show="loading">
        <n-empty v-if="!loading && !versions.length" :description="t('businessAgents.versions.empty')">
          <template #extra>
            <n-text depth="3">{{ t('businessAgents.versions.emptyHint') }}</n-text>
          </template>
        </n-empty>
        <div v-else class="version-list">
          <div
            v-for="item in versions"
            :key="item.version"
            class="version-card"
            :class="{ 'version-card-current': item.version === currentVersion }"
          >
            <div class="version-head">
              <div class="version-title">
                <span class="version-number mono">v{{ item.version }}</span>
                <n-tag v-if="item.version === currentVersion" size="small" type="success" :bordered="false">
                  {{ t('businessAgents.versions.current') }}
                </n-tag>
                <span v-if="snapshotName(item)" class="version-name">{{ snapshotName(item) }}</span>
              </div>
              <n-popconfirm
                v-if="item.version !== currentVersion"
                :positive-text="t('businessAgents.confirm')"
                :negative-text="t('businessAgents.cancel')"
                @positive-click="rollback(item.version)"
              >
                <template #trigger>
                  <n-button
                    size="small"
                    type="warning"
                    secondary
                    :loading="rollingBack === item.version"
                    :disabled="rollingBack !== null || publishing"
                  >
                    {{ t('businessAgents.versions.rollback') }}
                  </n-button>
                </template>
                {{ t('businessAgents.versions.rollbackConfirm', { key: agent?.key || '', version: item.version }) }}
              </n-popconfirm>
            </div>

            <div class="version-meta">
              <span>{{ t('businessAgents.versions.publishedAt') }}: {{ formatAdminDateTime(item.publishedAt) }}</span>
              <span v-if="item.publishedBy">{{ t('businessAgents.versions.publishedBy') }}: {{ item.publishedBy }}</span>
            </div>

            <div class="version-section">
              <div class="version-section-label">{{ t('businessAgents.versions.instructions') }}</div>
              <div class="version-instructions">{{ instructionsText(item) }}</div>
              <n-button
                v-if="fullInstructions(item).length > INSTRUCTIONS_PREVIEW"
                text
                type="primary"
                size="small"
                @click="toggleExpanded(item.version)"
              >
                {{ expanded.has(item.version) ? t('businessAgents.versions.less') : t('businessAgents.versions.more') }}
              </n-button>
            </div>

            <div class="version-section">
              <div class="version-section-label">{{ t('businessAgents.versions.skillPins') }}</div>
              <div v-if="skillPins(item).length" class="chip-list">
                <span v-for="pin in skillPins(item)" :key="`${pin.skillId}-${pin.version}`" class="chip" :title="pin.skillId">
                  {{ pin.name || pin.skillId }} <em class="mono">v{{ pin.version }}</em>
                </span>
              </div>
              <n-text v-else depth="3" class="empty-line">{{ t('businessAgents.versions.skillPinsEmpty') }}</n-text>
            </div>

            <div v-if="subAgents(item).length" class="version-section">
              <div class="version-section-label">{{ t('businessAgents.versions.subAgents') }}</div>
              <div class="chip-list">
                <span v-for="sub in subAgents(item)" :key="sub.key" class="chip" :title="sub.description">
                  {{ sub.key }}<template v-if="sub.description"> · {{ sub.description }}</template>
                </span>
              </div>
            </div>

            <div v-if="hasTheme(item)" class="version-section">
              <div class="version-section-label">{{ t('businessAgents.versions.theme') }}</div>
              <div class="chip-list">
                <span class="chip mono">{{ themeText(item) }}</span>
              </div>
            </div>

            <div v-if="hasPluginIds(item)" class="version-section">
              <div class="version-section-label">{{ t('businessAgents.versions.pluginIds') }}</div>
              <div v-if="pluginIds(item).length" class="chip-list">
                <span v-for="id in pluginIds(item)" :key="id" class="chip mono" :title="id">{{ id }}</span>
              </div>
              <n-text v-else depth="3" class="empty-line">{{ t('businessAgents.versions.pluginIdsEmpty') }}</n-text>
            </div>

            <div v-if="hasToolApproval(item)" class="version-section">
              <div class="version-section-label">{{ t('businessAgents.versions.toolApproval') }}</div>
              <div v-if="toolApproval(item).length" class="chip-list">
                <span v-for="name in toolApproval(item)" :key="name" class="chip mono" :title="name">{{ name }}</span>
              </div>
              <n-text v-else depth="3" class="empty-line">{{ t('businessAgents.versions.toolApprovalEmpty') }}</n-text>
            </div>
          </div>
        </div>
      </n-spin>
    </n-drawer-content>
  </n-drawer>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue';
import { NAlert, NButton, NDrawer, NDrawerContent, NEmpty, NPopconfirm, NSpace, NSpin, NTag, NText, useMessage } from 'naive-ui';
import {
  activateBusinessAgentVersion,
  fetchBusinessAgentVersions,
  publishBusinessAgent,
  type BusinessAgent,
  type BusinessAgentSkillPin,
  type BusinessAgentSubAgent,
  type BusinessAgentVersion,
} from '@/api/business-agents';
import { t } from '@/composables/i18n';
import { formatAdminDateTime } from '@/composables/adminTimezone';

const INSTRUCTIONS_PREVIEW = 180;

const props = defineProps<{
  show: boolean;
  agent: BusinessAgent | null;
}>();

const emit = defineEmits<{
  'update:show': [value: boolean];
  changed: [];
}>();

const message = useMessage();
const loading = ref(false);
const loadError = ref('');
const versions = ref<BusinessAgentVersion[]>([]);
const currentVersion = ref(0);
const publishing = ref(false);
const rollingBack = ref<number | null>(null);
const expanded = ref<Set<number>>(new Set());
let requestSequence = 0;

function errorText(error: any): string {
  const detail = error?.response?.data?.detail;
  if (typeof detail === 'string' && detail) return detail;
  if (Array.isArray(detail)) return detail.map((item: any) => item?.msg || JSON.stringify(item)).join('; ');
  return error?.message || String(error);
}

function snapshotName(item: BusinessAgentVersion): string {
  return item.snapshot?.name || '';
}

function fullInstructions(item: BusinessAgentVersion): string {
  return String(item.snapshot?.instructions || '');
}

function instructionsText(item: BusinessAgentVersion): string {
  const text = fullInstructions(item).trim();
  if (!text) return t('businessAgents.versions.instructionsEmpty');
  if (expanded.value.has(item.version) || text.length <= INSTRUCTIONS_PREVIEW) return text;
  return `${text.slice(0, INSTRUCTIONS_PREVIEW)}…`;
}

function skillPins(item: BusinessAgentVersion): BusinessAgentSkillPin[] {
  return item.snapshot?.skill_pins || item.snapshot?.skillPins || [];
}

function subAgents(item: BusinessAgentVersion): BusinessAgentSubAgent[] {
  return item.snapshot?.sub_agents || item.snapshot?.subAgents || [];
}

function hasSnapshotKey(item: BusinessAgentVersion, ...keys: string[]): boolean {
  const snapshot = item.snapshot as Record<string, unknown> | undefined;
  if (!snapshot) return false;
  return keys.some((key) => Object.prototype.hasOwnProperty.call(snapshot, key));
}

function hasTheme(item: BusinessAgentVersion): boolean {
  return hasSnapshotKey(item, 'theme_id', 'themeId');
}

function themeText(item: BusinessAgentVersion): string {
  const value = item.snapshot?.theme_id ?? item.snapshot?.themeId ?? '';
  return String(value).trim() || t('businessAgents.form.themeDefault');
}

function hasPluginIds(item: BusinessAgentVersion): boolean {
  return hasSnapshotKey(item, 'plugin_ids', 'pluginIds');
}

function pluginIds(item: BusinessAgentVersion): string[] {
  const value = item.snapshot?.plugin_ids ?? item.snapshot?.pluginIds;
  return Array.isArray(value) ? value.map((id) => String(id)).filter(Boolean) : [];
}

function hasToolApproval(item: BusinessAgentVersion): boolean {
  return hasSnapshotKey(item, 'tool_approval', 'toolApproval');
}

function toolApproval(item: BusinessAgentVersion): string[] {
  const value = item.snapshot?.tool_approval ?? item.snapshot?.toolApproval;
  return Array.isArray(value) ? value.map((name) => String(name)).filter(Boolean) : [];
}

function toggleExpanded(version: number): void {
  const next = new Set(expanded.value);
  if (next.has(version)) next.delete(version);
  else next.add(version);
  expanded.value = next;
}

async function load(): Promise<void> {
  const agentId = props.agent?.id;
  if (!agentId) {
    versions.value = [];
    return;
  }
  const sequence = ++requestSequence;
  loading.value = true;
  loadError.value = '';
  try {
    const items = await fetchBusinessAgentVersions(agentId);
    if (sequence === requestSequence && agentId === props.agent?.id) versions.value = items;
  } catch (error: any) {
    if (sequence === requestSequence) {
      versions.value = [];
      loadError.value = `${t('businessAgents.versions.loadFailed')}: ${errorText(error)}`;
    }
  } finally {
    if (sequence === requestSequence) loading.value = false;
  }
}

async function publish(): Promise<void> {
  const agent = props.agent;
  if (!agent || publishing.value) return;
  publishing.value = true;
  try {
    const result = await publishBusinessAgent(agent.id);
    currentVersion.value = result.publishedVersion;
    message.success(t('businessAgents.msg.published', { version: result.publishedVersion }));
    emit('changed');
    await load();
  } catch (error: any) {
    message.error(t('businessAgents.msg.actionFailed', { reason: errorText(error) }));
  } finally {
    publishing.value = false;
  }
}

async function rollback(version: number): Promise<void> {
  const agent = props.agent;
  if (!agent || rollingBack.value !== null) return;
  rollingBack.value = version;
  try {
    const result = await activateBusinessAgentVersion(agent.id, version);
    currentVersion.value = result.publishedVersion ?? version;
    message.success(t('businessAgents.msg.activated', { version: result.publishedVersion ?? version }));
    emit('changed');
    await load();
  } catch (error: any) {
    message.error(t('businessAgents.msg.actionFailed', { reason: errorText(error) }));
  } finally {
    rollingBack.value = null;
  }
}

function handleShowUpdate(value: boolean): void {
  emit('update:show', value);
}

watch(
  () => [props.show, props.agent?.id] as const,
  ([show]) => {
    requestSequence += 1;
    versions.value = [];
    loadError.value = '';
    publishing.value = false;
    rollingBack.value = null;
    expanded.value = new Set();
    loading.value = false;
    currentVersion.value = props.agent?.publishedVersion || 0;
    if (show && props.agent?.id) void load();
  },
  { immediate: true },
);
</script>

<style scoped>
.versions-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 14px;
}
.versions-alert {
  margin-bottom: 12px;
}
.version-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.version-card {
  border: 1px solid rgba(128, 128, 128, 0.25);
  border-radius: 10px;
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.version-card-current {
  border-color: rgba(24, 160, 88, 0.55);
  box-shadow: inset 3px 0 0 rgba(24, 160, 88, 0.65);
}
.version-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.version-title {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.version-number {
  font-size: 16px;
  font-weight: 700;
}
.version-name {
  font-size: 13px;
  opacity: 0.8;
}
.version-meta {
  display: flex;
  gap: 16px;
  flex-wrap: wrap;
  font-size: 12px;
  opacity: 0.7;
}
.version-section {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.version-section-label {
  font-size: 12px;
  font-weight: 600;
  opacity: 0.72;
}
.version-instructions {
  font-size: 13px;
  line-height: 1.65;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  padding: 8px 10px;
  border-radius: 8px;
  background: rgba(128, 128, 128, 0.09);
}
.chip-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 9px;
  border-radius: 999px;
  border: 1px solid rgba(128, 128, 128, 0.28);
  font-size: 12px;
  line-height: 20px;
  max-width: 100%;
  overflow-wrap: anywhere;
}
.chip em {
  font-style: normal;
  opacity: 0.72;
}
.empty-line {
  font-size: 12px;
}
.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}
</style>
