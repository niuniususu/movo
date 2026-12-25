<template>
  <n-modal
    :show="show"
    preset="card"
    :title="`${t('skillVersions.title')}${skillName ? ' · ' + skillName : ''}`"
    style="width: 780px; max-width: calc(100vw - 32px)"
    @update:show="emit('update:show', $event)"
  >
    <div class="history-toolbar">
      <n-text depth="3">
        {{ t('skillVersions.current') }}: <strong class="mono">{{ currentVersion || '—' }}</strong>
      </n-text>
      <n-button size="small" secondary :loading="loading" @click="load">{{ t('skillVersions.refresh') }}</n-button>
    </div>

    <n-alert v-if="loadError" type="error" :bordered="false" class="history-alert">{{ loadError }}</n-alert>

    <n-spin :show="loading">
      <n-empty v-if="!loading && !releases.length" :description="t('skillVersions.empty')">
        <template #extra>
          <n-text depth="3">{{ t('skillVersions.emptyHint') }}</n-text>
        </template>
      </n-empty>
      <div v-else class="release-list">
        <div
          v-for="release in releases"
          :key="release.id"
          class="release-card"
          :class="{ 'release-card-current': release.isCurrent }"
        >
          <div class="release-head">
            <div class="release-title">
              <span class="release-version mono">v{{ release.version }}</span>
              <n-tag v-if="release.isCurrent" size="small" type="success" :bordered="false">{{ t('skillVersions.current') }}</n-tag>
            </div>
            <span class="release-time">{{ formatAdminDateTime(release.createdAt) }}</span>
          </div>
          <div class="release-notes">{{ release.releaseNotes || t('skillVersions.noNotes') }}</div>
          <div class="release-foot">
            <span class="release-digest mono" :title="release.digest">{{ t('skillVersions.digest') }}: {{ release.digest ? release.digest.slice(0, 16) : '—' }}</span>
            <n-popconfirm
              v-if="!release.isCurrent"
              :positive-text="t('businessAgents.confirm')"
              :negative-text="t('legacy.cancel')"
              @positive-click="rollback(release)"
            >
              <template #trigger>
                <n-button size="small" type="warning" secondary :loading="rollingBack === release.version" :disabled="!!rollingBack">
                  {{ t('skillVersions.rollback') }}
                </n-button>
              </template>
              {{ t('skillVersions.rollbackConfirm', { name: skillName || skillId, version: release.version }) }}
            </n-popconfirm>
          </div>
        </div>
      </div>
    </n-spin>

    <template #footer>
      <n-space justify="end">
        <n-button @click="emit('update:show', false)">{{ t('skillVersions.close') }}</n-button>
      </n-space>
    </template>
  </n-modal>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue';
import { NAlert, NButton, NEmpty, NModal, NPopconfirm, NSpace, NSpin, NTag, NText, useMessage } from 'naive-ui';
import { fetchSkillReleases, rollbackSkill, type SkillItem, type SkillRelease } from '@/api/skills';
import { t } from '@/composables/i18n';
import { formatAdminDateTime } from '@/composables/adminTimezone';

const props = defineProps<{
  show: boolean;
  skillId: string;
  skillName: string;
  currentVersion: string;
}>();

const emit = defineEmits<{
  'update:show': [value: boolean];
  'rolled-back': [skill: SkillItem, version: string];
}>();

const message = useMessage();
const loading = ref(false);
const loadError = ref('');
const releases = ref<SkillRelease[]>([]);
const rollingBack = ref('');
let requestSequence = 0;

function errorText(error: any): string {
  const detail = error?.response?.data?.detail;
  if (typeof detail === 'string' && detail) return detail;
  if (Array.isArray(detail)) return detail.map((item: any) => item?.msg || JSON.stringify(item)).join('; ');
  return error?.message || String(error);
}

async function load(): Promise<void> {
  const skillId = props.skillId;
  if (!skillId) {
    releases.value = [];
    return;
  }
  const sequence = ++requestSequence;
  loading.value = true;
  loadError.value = '';
  try {
    const items = await fetchSkillReleases(skillId);
    if (sequence === requestSequence && skillId === props.skillId) releases.value = items;
  } catch (error: any) {
    if (sequence === requestSequence) {
      releases.value = [];
      loadError.value = `${t('skillVersions.loadFailed')}: ${errorText(error)}`;
    }
  } finally {
    if (sequence === requestSequence) loading.value = false;
  }
}

async function rollback(release: SkillRelease): Promise<void> {
  if (rollingBack.value) return;
  rollingBack.value = release.version;
  try {
    const result = await rollbackSkill(props.skillId, release.version);
    message.success(t('skillVersions.rolledBack', { version: release.version }));
    emit('rolled-back', result.skill, release.version);
    await load();
  } catch (error: any) {
    message.error(`${t('businessAgents.msg.actionFailed', { reason: errorText(error) })}`);
  } finally {
    rollingBack.value = '';
  }
}

watch(
  () => [props.show, props.skillId] as const,
  ([show, skillId]) => {
    requestSequence += 1;
    releases.value = [];
    loadError.value = '';
    rollingBack.value = '';
    loading.value = false;
    if (show && skillId) void load();
  },
  { immediate: true },
);
</script>

<style scoped>
.history-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 14px;
}
.history-alert {
  margin-bottom: 12px;
}
.release-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  max-height: min(62vh, 640px);
  overflow: auto;
  padding-right: 2px;
}
.release-card {
  border: 1px solid rgba(128, 128, 128, 0.25);
  border-radius: 10px;
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.release-card-current {
  border-color: rgba(24, 160, 88, 0.55);
  box-shadow: inset 3px 0 0 rgba(24, 160, 88, 0.65);
}
.release-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.release-title {
  display: flex;
  align-items: center;
  gap: 8px;
}
.release-version {
  font-size: 15px;
  font-weight: 700;
}
.release-time,
.release-digest {
  font-size: 12px;
  opacity: 0.68;
}
.release-notes {
  font-size: 13px;
  line-height: 1.6;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.release-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}
</style>
