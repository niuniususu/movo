<template>
  <n-modal
    :show="show"
    preset="card"
    class="import-modal"
    title="从 Agent 导入组件"
    :bordered="false"
    :style="{ width: '580px', maxWidth: 'calc(100vw - 32px)' }"
    :mask-closable="!importing"
    :closable="!importing"
    :close-on-esc="!importing"
    @update:show="handleShowUpdate"
  >
    <p class="import-desc">
      选择一个业务 Agent，把它当前的交互页面导入组件库（优先已发布版本，尚未发布时使用草稿页面）。按 key 去重，已存在的组件会跳过；导入结果会按新增、更新、跳过的数量提示。
    </p>

    <n-alert v-if="loadError" type="error" :bordered="false" class="import-alert">
      <div class="import-alert-row">
        <span>{{ loadError }}</span>
        <n-button text type="primary" size="small" @click="loadAgents">重试</n-button>
      </div>
    </n-alert>

    <template v-else>
      <n-input
        v-model:value="agentKeyword"
        clearable
        size="small"
        placeholder="搜索 Agent 名称、key 或描述"
        class="agent-search"
        :disabled="importing"
      >
        <template #prefix><n-icon :component="SearchOutline" /></template>
      </n-input>

      <div class="agent-list-shell">
        <div v-if="loading && !agents.length" class="agent-loading">
          <div v-for="index in 3" :key="index" class="agent-loading-row">
            <n-skeleton circle :width="18" :height="18" />
            <div class="agent-loading-lines">
              <n-skeleton text :width="'44%'" />
              <n-skeleton text :width="'76%'" />
            </div>
          </div>
        </div>
        <div v-else-if="filteredAgents.length" class="agent-list" role="listbox" aria-label="选择要导入的 Agent">
          <button
            v-for="agent in filteredAgents"
            :key="agent.id"
            type="button"
            role="option"
            class="agent-option"
            :class="{ active: selectedAgentId === agent.id }"
            :aria-selected="selectedAgentId === agent.id"
            :disabled="importing"
            @click="selectedAgentId = agent.id"
          >
            <span class="agent-radio" aria-hidden="true"></span>
            <span class="agent-info">
              <span class="agent-name">{{ agent.name || agent.key || agent.id }}</span>
              <span class="agent-meta">{{ agent.key || agent.id }}<template v-if="agent.description"> · {{ agent.description }}</template></span>
            </span>
            <span class="agent-status" :class="`agent-status--${agent.status}`">{{ agentStatusLabel(agent.status) }}</span>
          </button>
        </div>
        <div v-else class="agent-empty">
          <n-empty :description="agents.length ? '没有匹配的 Agent' : '还没有可导入的业务 Agent'">
            <template #extra>
              <span class="agent-empty-hint">
                {{ agents.length ? '换一个关键词试试。' : '请先在「业务 Agent」中创建并发布带有页面的 Agent。' }}
              </span>
            </template>
          </n-empty>
        </div>
      </div>

      <div v-if="selectedAgent" class="import-note">
        <template v-if="selectedAgent.publishedVersion > 0">
          将导入「{{ selectedAgent.name || selectedAgent.key }}」已发布的 v{{ selectedAgent.publishedVersion }} 页面
        </template>
        <template v-else>
          该 Agent 尚未发布，将改用当前草稿页面导入（草稿可能还未对外生效）。
        </template>
      </div>

      <n-alert v-if="importError" type="error" :bordered="false" class="import-alert import-alert--bottom">
        {{ importError }}
      </n-alert>
    </template>

    <template #footer>
      <n-space justify="end">
        <n-button :disabled="importing" @click="handleShowUpdate(false)">取消</n-button>
        <n-button type="primary" :loading="importing" :disabled="importing || !selectedAgentId" @click="runImport">
          开始导入
        </n-button>
      </n-space>
    </template>
  </n-modal>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import {
  NAlert,
  NButton,
  NEmpty,
  NIcon,
  NInput,
  NModal,
  NSkeleton,
  NSpace,
  useMessage,
} from 'naive-ui';
import { SearchOutline } from '@vicons/ionicons5';
import { fetchBusinessAgents, type BusinessAgent } from '@/api/business-agents';
import { importUiComponentsFromAgent, type UiComponentImportResult } from '@/api/ui-components';
import { readUiComponentError } from './uiComponentErrors';

const props = defineProps<{ show: boolean }>();
const emit = defineEmits<{
  (e: 'update:show', value: boolean): void;
  (e: 'imported', result: UiComponentImportResult): void;
}>();

const message = useMessage();
const agents = ref<BusinessAgent[]>([]);
const loading = ref(false);
const loadError = ref('');
const loadSequence = ref(0);
const selectedAgentId = ref('');
const agentKeyword = ref('');
const importing = ref(false);
const importError = ref('');

const selectedAgent = computed(() => agents.value.find((agent) => agent.id === selectedAgentId.value) || null);
const filteredAgents = computed(() => {
  const keyword = agentKeyword.value.trim().toLowerCase();
  if (!keyword) return agents.value;
  return agents.value.filter((agent) =>
    `${agent.name || ''} ${agent.key || ''} ${agent.description || ''}`.toLowerCase().includes(keyword),
  );
});

function agentStatusLabel(status: string): string {
  if (status === 'active') return '已启用';
  if (status === 'disabled') return '已停用';
  if (status === 'draft') return '草稿';
  return status || '未知';
}

async function loadAgents(): Promise<void> {
  const seq = ++loadSequence.value;
  loading.value = true;
  loadError.value = '';
  try {
    const rows = await fetchBusinessAgents();
    if (seq !== loadSequence.value) return;
    agents.value = Array.isArray(rows) ? rows : [];
    if (selectedAgentId.value && !agents.value.some((agent) => agent.id === selectedAgentId.value)) {
      selectedAgentId.value = '';
    }
  } catch (error) {
    if (seq !== loadSequence.value) return;
    agents.value = [];
    selectedAgentId.value = '';
    loadError.value = readUiComponentError(error, '加载业务 Agent 失败').message;
  } finally {
    if (seq === loadSequence.value) loading.value = false;
  }
}

watch(
  () => props.show,
  (visible) => {
    if (!visible) return;
    selectedAgentId.value = '';
    agentKeyword.value = '';
    importError.value = '';
    importing.value = false;
    loadAgents();
  },
);

function handleShowUpdate(value: boolean): void {
  if (!value && importing.value) return;
  emit('update:show', value);
}

async function runImport(): Promise<void> {
  if (importing.value || !selectedAgentId.value) return;
  importing.value = true;
  importError.value = '';
  try {
    const result = await importUiComponentsFromAgent(selectedAgentId.value);
    emit('imported', result);
    emit('update:show', false);
  } catch (error) {
    const info = readUiComponentError(error, '从 Agent 导入失败');
    importError.value = info.message;
    message.error(info.message);
  } finally {
    importing.value = false;
  }
}
</script>

<style scoped>
.import-desc {
  margin: 0 0 14px;
  color: #66758f;
  font-size: 13px;
  line-height: 1.7;
}

.import-alert {
  margin-bottom: 12px;
}

.import-alert--bottom {
  margin-top: 12px;
  margin-bottom: 0;
}

.import-alert-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.agent-search {
  margin-bottom: 10px;
}

.agent-search :deep(svg) {
  width: 16px;
  height: 16px;
  fill: none;
  stroke: currentColor;
  stroke-width: 2;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.agent-list-shell {
  overflow: hidden;
  min-height: 150px;
  max-height: 330px;
  overflow-y: auto;
  border: 1px solid #e5ebf5;
  border-radius: 12px;
  background: #fbfcff;
}

.agent-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 8px;
}

.agent-option {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 10px 12px;
  border: 1px solid transparent;
  border-radius: 9px;
  background: #fff;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
  transition: border-color 0.16s ease, background-color 0.16s ease, box-shadow 0.16s ease;
}

.agent-option:hover:not(:disabled) {
  border-color: #c6d7fb;
  background: #f8faff;
}

.agent-option.active {
  border-color: #94b2ff;
  background: #f1f6ff;
  box-shadow: 0 4px 12px rgba(54, 106, 255, 0.1);
}

.agent-option:disabled {
  cursor: not-allowed;
  opacity: 0.65;
}

.agent-radio {
  flex: none;
  width: 16px;
  height: 16px;
  border: 1.5px solid #b9c7da;
  border-radius: 50%;
  background: #fff;
  position: relative;
}

.agent-option.active .agent-radio {
  border-color: #366aff;
}

.agent-option.active .agent-radio::after {
  content: '';
  position: absolute;
  inset: 3px;
  border-radius: 50%;
  background: #366aff;
}

.agent-info {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

.agent-name {
  overflow: hidden;
  color: #17233d;
  font-size: 13.5px;
  font-weight: 700;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.agent-meta {
  overflow: hidden;
  color: #8794a8;
  font-size: 12px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.agent-status {
  flex: none;
  padding: 2px 8px;
  border-radius: 999px;
  background: #f0f3f8;
  color: #64748b;
  font-size: 11.5px;
  line-height: 1.7;
}

.agent-status--active {
  background: #eaf8f0;
  color: #0f8a5f;
}

.agent-status--disabled {
  background: #f4f5f8;
  color: #8793a5;
}

.agent-status--draft {
  background: #fff5e5;
  color: #c47c0b;
}

.agent-loading {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 16px;
}

.agent-loading-row {
  display: flex;
  align-items: center;
  gap: 12px;
}

.agent-loading-lines {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 7px;
}

.agent-empty {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 170px;
  padding: 18px;
}

.agent-empty-hint {
  color: #8491a5;
  font-size: 12px;
  line-height: 1.65;
}

.import-note {
  margin-top: 11px;
  padding: 8px 11px;
  border-radius: 8px;
  background: #f5f8ff;
  color: #5f7194;
  font-size: 12px;
  line-height: 1.6;
}
</style>
