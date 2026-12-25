<template>
  <n-drawer :show="show" :width="800" placement="right" @update:show="handleShowUpdate">
    <n-drawer-content
      :title="isEdit ? t('businessAgents.form.titleEdit') : t('businessAgents.form.titleCreate')"
      closable
      :native-scrollbar="false"
    >
      <n-spin :show="optionsLoading">
        <n-alert v-if="formError" type="error" :bordered="false" class="form-alert">{{ formError }}</n-alert>

        <n-form label-placement="top" :show-feedback="false" class="agent-form" @submit.prevent>
          <div class="form-grid">
            <n-form-item :label="t('businessAgents.form.key')">
              <n-input v-model:value="form.key" :disabled="isEdit" placeholder="contract-review" maxlength="48" />
            </n-form-item>
            <n-form-item :label="t('businessAgents.form.name')">
              <n-input v-model:value="form.name" maxlength="120" :placeholder="t('businessAgents.form.name')" />
            </n-form-item>
          </div>
          <n-text depth="3" class="field-hint">{{ t('businessAgents.form.keyHint') }}</n-text>

          <n-form-item :label="t('businessAgents.form.description')">
            <n-input v-model:value="form.description" type="textarea" :autosize="{ minRows: 2, maxRows: 4 }" maxlength="2000" />
          </n-form-item>

          <div class="form-grid">
            <n-form-item :label="t('businessAgents.form.icon')">
              <n-input v-model:value="form.icon" maxlength="200" :placeholder="t('businessAgents.form.iconPlaceholder')" />
            </n-form-item>
            <n-form-item :label="t('businessAgents.form.themeId')">
              <n-select
                v-model:value="form.themeId"
                filterable
                clearable
                :options="themeOptions"
                :placeholder="t('businessAgents.form.themeIdPlaceholder')"
                :loading="optionsLoading"
              />
            </n-form-item>
          </div>
          <n-text v-if="themesError" type="error" class="field-hint">{{ t('businessAgents.form.themesLoadFailed') }}</n-text>
          <n-text v-else depth="3" class="field-hint">{{ t('businessAgents.form.themeIdHint') }}</n-text>

          <n-form-item :label="t('businessAgents.form.pluginIds')">
            <n-select
              v-model:value="form.pluginIds"
              multiple
              filterable
              clearable
              :options="pluginOptions"
              :placeholder="t('businessAgents.form.pluginIdsPlaceholder')"
              :loading="optionsLoading"
            />
          </n-form-item>
          <n-text v-if="pluginsError" type="error" class="field-hint">{{ t('businessAgents.form.pluginsLoadFailed') }}</n-text>
          <n-text v-else-if="!optionsLoading && !plugins.length" depth="3" class="field-hint">{{ t('businessAgents.form.pluginsEmpty') }}</n-text>
          <n-text v-else depth="3" class="field-hint">{{ t('businessAgents.form.pluginIdsHint') }}</n-text>

          <n-form-item :label="t('businessAgents.form.instructions')">
            <n-input
              v-model:value="form.instructions"
              type="textarea"
              :autosize="{ minRows: 7, maxRows: 18 }"
              maxlength="20000"
              show-count
              :placeholder="t('businessAgents.form.instructionsPlaceholder')"
            />
          </n-form-item>

          <n-form-item :label="t('businessAgents.form.skillIds')">
            <n-select
              v-model:value="form.skillIds"
              multiple
              filterable
              clearable
              :options="skillOptions"
              :placeholder="t('businessAgents.form.skillIdsPlaceholder')"
              :loading="optionsLoading"
            />
          </n-form-item>

          <n-form-item :label="t('businessAgents.form.defaultSkillId')">
            <n-select
              v-model:value="form.defaultSkillId"
              filterable
              clearable
              :options="defaultSkillOptions"
              :placeholder="t('businessAgents.form.defaultSkillPlaceholder')"
            />
          </n-form-item>

          <n-form-item :label="t('businessAgents.form.toolAllowlist')">
            <n-select
              v-model:value="form.toolAllowlist"
              multiple
              filterable
              tag
              clearable
              :options="toolOptions"
              :placeholder="t('businessAgents.form.toolAllowlistPlaceholder')"
            />
          </n-form-item>
          <n-text depth="3" class="field-hint">{{ t('businessAgents.form.toolAllowlistHint') }}</n-text>

          <n-form-item :label="t('businessAgents.form.toolApproval')">
            <n-select
              v-model:value="form.toolApproval"
              multiple
              filterable
              tag
              clearable
              :options="toolApprovalOptions"
              :placeholder="t('businessAgents.form.toolApprovalPlaceholder')"
            />
          </n-form-item>
          <n-text depth="3" class="field-hint">{{ t('businessAgents.form.toolApprovalHint') }}</n-text>

          <n-form-item :label="t('businessAgents.form.subAgents')">
            <n-select
              :value="subAgentKeys"
              multiple
              filterable
              clearable
              :options="subAgentOptions"
              :placeholder="t('businessAgents.form.subAgents')"
              @update:value="updateSubAgentKeys"
            />
          </n-form-item>
          <n-text depth="3" class="field-hint">{{ t('businessAgents.form.subAgentsHint') }}</n-text>
          <div v-if="form.subAgents.length" class="sub-agent-list">
            <div v-for="binding in form.subAgents" :key="binding.key" class="sub-agent-row">
              <code class="sub-agent-key">{{ binding.key }}</code>
              <n-input
                v-model:value="binding.description"
                size="small"
                maxlength="500"
                :placeholder="t('businessAgents.form.subAgentDescPlaceholder')"
              />
            </div>
          </div>

          <n-form-item :label="t('businessAgents.form.knowledgeBaseIds')">
            <n-select
              v-model:value="form.knowledgeBaseIds"
              multiple
              filterable
              tag
              clearable
              :options="knowledgeOptions"
              :placeholder="t('businessAgents.form.knowledgeBaseIdsPlaceholder')"
              :loading="optionsLoading"
            />
          </n-form-item>

          <div class="form-grid">
            <n-form-item :label="t('businessAgents.form.modelInstanceId')">
              <n-select
                v-model:value="form.modelInstanceId"
                filterable
                clearable
                :options="modelOptions"
                :placeholder="t('businessAgents.form.modelPlaceholder')"
                :loading="optionsLoading"
              />
            </n-form-item>
            <n-form-item :label="t('businessAgents.form.reasoningLevel')">
              <n-select
                v-model:value="form.reasoningLevel"
                filterable
                tag
                clearable
                :options="reasoningOptions"
                :placeholder="t('businessAgents.form.reasoningLevelPlaceholder')"
              />
            </n-form-item>
          </div>

          <n-form-item :label="t('businessAgents.form.knowledgeQaEnabled')">
            <div class="switch-row">
              <n-switch v-model:value="form.knowledgeQaEnabled" />
              <n-text depth="3">{{ form.knowledgeQaEnabled ? t('businessAgents.status.active') : t('businessAgents.status.disabled') }}</n-text>
            </div>
          </n-form-item>

          <n-form-item :label="t('businessAgents.form.cards')">
            <n-input
              v-model:value="form.cardsText"
              type="textarea"
              class="mono-input"
              :autosize="{ minRows: 4, maxRows: 12 }"
              placeholder='[{"type": "contract-review"}]'
            />
          </n-form-item>
          <n-text depth="3" class="field-hint">{{ t('businessAgents.form.cardsHint') }}</n-text>

          <n-form-item :label="t('businessAgents.form.entry')">
            <n-input
              v-model:value="form.entryText"
              type="textarea"
              class="mono-input"
              :autosize="{ minRows: 3, maxRows: 10 }"
              placeholder='{"welcome": "…", "examples": ["…"]}'
            />
          </n-form-item>
          <n-text depth="3" class="field-hint">{{ t('businessAgents.form.entryHint') }}</n-text>

          <n-form-item :label="t('businessAgents.form.status')">
            <div class="status-row">
              <n-tag size="small" :type="statusTagType(form.status)" :bordered="false">{{ statusLabel(form.status) }}</n-tag>
              <n-text depth="3" class="field-hint inline-hint">
                {{ isEdit ? t('businessAgents.form.statusEditHint') : t('businessAgents.form.statusCreateHint') }}
              </n-text>
            </div>
          </n-form-item>
        </n-form>
      </n-spin>

      <template #footer>
        <n-space justify="end">
          <n-button :disabled="saving" @click="handleShowUpdate(false)">{{ t('businessAgents.cancel') }}</n-button>
          <n-button type="primary" :loading="saving" @click="submit">{{ saving ? t('businessAgents.form.saving') : t('businessAgents.form.save') }}</n-button>
        </n-space>
      </template>
    </n-drawer-content>
  </n-drawer>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue';
import {
  NAlert,
  NButton,
  NDrawer,
  NDrawerContent,
  NForm,
  NFormItem,
  NInput,
  NSelect,
  NSpace,
  NSpin,
  NSwitch,
  NTag,
  NText,
  useMessage,
  type SelectOption,
} from 'naive-ui';
import {
  createBusinessAgent,
  fetchBusinessAgentPlugins,
  fetchBusinessAgentThemes,
  updateBusinessAgent,
  type BusinessAgent,
  type BusinessAgentPayload,
  type BusinessAgentPluginOption,
  type BusinessAgentSubAgent,
  type BusinessAgentTheme,
} from '@/api/business-agents';
import { fetchSkills, type SkillItem } from '@/api/skills';
import { fetchTools, type ExternalToolItem } from '@/api/tools';
import { fetchModelInstances, fetchReasoningPresets, type ModelInstanceItem } from '@/api/models';
import { fetchDirectoryTree, type KnowledgeDirectoryNode } from '@/api/knowledge-directories';
import { t } from '@/composables/i18n';

const props = defineProps<{
  show: boolean;
  agent: BusinessAgent | null;
  agents: BusinessAgent[];
}>();

const emit = defineEmits<{
  'update:show': [value: boolean];
  saved: [agent: BusinessAgent];
}>();

const message = useMessage();
const optionsLoading = ref(false);
const saving = ref(false);
const formError = ref('');
const skills = ref<SkillItem[]>([]);
const tools = ref<ExternalToolItem[]>([]);
const models = ref<ModelInstanceItem[]>([]);
const directories = ref<KnowledgeDirectoryNode[]>([]);
const reasoningLevels = ref<string[]>([]);
const themes = ref<BusinessAgentTheme[]>([]);
const plugins = ref<BusinessAgentPluginOption[]>([]);
const themesError = ref(false);
const pluginsError = ref(false);

const KEY_RE = /^[a-z][a-z0-9_-]{1,47}$/;

const form = reactive({
  key: '',
  name: '',
  description: '',
  icon: '',
  themeId: '' as string | null,
  pluginIds: [] as string[],
  instructions: '',
  skillIds: [] as string[],
  defaultSkillId: null as string | null,
  knowledgeBaseIds: [] as string[],
  knowledgeQaEnabled: false,
  modelInstanceId: null as string | null,
  toolAllowlist: [] as string[],
  toolApproval: [] as string[],
  subAgents: [] as BusinessAgentSubAgent[],
  cardsText: '',
  entryText: '',
  reasoningLevel: null as string | null,
  status: 'draft',
});

const isEdit = computed(() => !!props.agent);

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

function fillForm(agent: BusinessAgent | null): void {
  const reasoning = (agent as (BusinessAgent & { reasoningLevel?: string }) | null)?.reasoningLevel || '';
  form.key = agent?.key || '';
  form.name = agent?.name || '';
  form.description = agent?.description || '';
  form.icon = agent?.icon || '';
  form.themeId = agent?.themeId || '';
  form.pluginIds = [...(agent?.pluginIds || [])];
  form.instructions = agent?.instructions || '';
  form.skillIds = [...(agent?.skillIds || [])];
  form.defaultSkillId = agent?.defaultSkillId || null;
  form.knowledgeBaseIds = [...(agent?.knowledgeBaseIds || [])];
  form.knowledgeQaEnabled = !!agent?.knowledgeQaEnabled;
  form.modelInstanceId = agent?.modelInstanceId || null;
  form.toolAllowlist = [...(agent?.toolAllowlist || [])];
  form.toolApproval = [...(agent?.toolApproval || [])];
  form.subAgents = (agent?.subAgents || []).map((item) => ({ key: item.key, description: item.description || '' }));
  form.cardsText = agent?.cards?.length ? JSON.stringify(agent.cards, null, 2) : '';
  form.entryText = agent?.entry && Object.keys(agent.entry).length ? JSON.stringify(agent.entry, null, 2) : '';
  form.reasoningLevel = reasoning || null;
  form.status = agent?.status || 'draft';
  formError.value = '';
}

async function loadOptions(): Promise<void> {
  optionsLoading.value = true;
  try {
    const [skillResult, toolResult, modelResult, directoryResult, presetResult, themeResult, pluginResult] = await Promise.allSettled([
      fetchSkills(),
      fetchTools(),
      fetchModelInstances(),
      fetchDirectoryTree(),
      fetchReasoningPresets(),
      fetchBusinessAgentThemes(),
      fetchBusinessAgentPlugins(),
    ]);
    if (skillResult.status === 'fulfilled') skills.value = skillResult.value || [];
    if (toolResult.status === 'fulfilled') tools.value = toolResult.value || [];
    if (modelResult.status === 'fulfilled') models.value = modelResult.value || [];
    if (directoryResult.status === 'fulfilled') directories.value = directoryResult.value || [];
    if (presetResult.status === 'fulfilled') {
      const levels = new Set<string>();
      for (const preset of presetResult.value || []) {
        for (const level of preset.levels || []) if (level) levels.add(String(level));
      }
      reasoningLevels.value = [...levels];
    }
    themes.value = themeResult.status === 'fulfilled' ? themeResult.value || [] : [];
    themesError.value = themeResult.status === 'rejected';
    plugins.value = pluginResult.status === 'fulfilled' ? pluginResult.value || [] : [];
    pluginsError.value = pluginResult.status === 'rejected';
  } finally {
    optionsLoading.value = false;
  }
}

const themeOptions = computed<SelectOption[]>(() => {
  const options: SelectOption[] = [
    { label: t('businessAgents.form.themeDefault'), value: '' },
    ...themes.value.map((theme) => ({
      label: theme.name && theme.name !== theme.id ? `${theme.name} · ${theme.id}` : theme.id,
      value: theme.id,
    })),
  ];
  const current = form.themeId || '';
  // Keep an unknown/legacy theme selectable so editing an agent never drops it silently.
  if (current && !options.some((option) => option.value === current)) {
    options.push({ label: `${current}${t('businessAgents.form.themeUnknown')}`, value: current });
  }
  return options;
});

const pluginOptions = computed<SelectOption[]>(() => {
  const bound = new Set(form.pluginIds);
  const options: SelectOption[] = plugins.value.map((plugin) => ({
    label: `${plugin.name}${plugin.version ? ` · v${plugin.version}` : ''}${plugin.enabled ? '' : t('businessAgents.form.pluginDisabled')}`,
    value: plugin.id,
    // A disabled installation cannot be newly bound; an existing binding stays removable.
    disabled: !plugin.enabled && !bound.has(plugin.id),
  }));
  for (const id of form.pluginIds) {
    if (!options.some((option) => option.value === id)) {
      options.push({ label: `${id}${t('businessAgents.form.pluginUnknown')}`, value: id });
    }
  }
  return options;
});

const skillOptions = computed<SelectOption[]>(() => {
  const options: SelectOption[] = skills.value.map((skill) => ({
    label: `${skill.name}${skill.lifecycle?.publishedVersion ? ` · v${skill.lifecycle.publishedVersion}` : ''}`,
    value: skill.id,
  }));
  for (const id of form.skillIds) {
    if (!options.some((option) => option.value === id)) options.push({ label: id, value: id });
  }
  return options;
});

const defaultSkillOptions = computed<SelectOption[]>(() => {
  const selected = new Set(form.skillIds);
  const options = skillOptions.value.filter((option) => selected.has(String(option.value)));
  if (form.defaultSkillId && !options.some((option) => option.value === form.defaultSkillId)) {
    options.push({ label: form.defaultSkillId, value: form.defaultSkillId });
  }
  return options;
});

const toolOptions = computed<SelectOption[]>(() => {
  const names = new Map<string, string>();
  for (const tool of tools.value) {
    if (tool.name) names.set(tool.name, tool.name);
    for (const discovered of tool.discoveredTools || []) {
      if (discovered.name && !names.has(discovered.name)) names.set(discovered.name, `${discovered.name} · ${tool.name}`);
    }
  }
  return [...names.entries()].map(([value, label]) => ({ label, value }));
});

const toolApprovalOptions = computed<SelectOption[]>(() => {
  const options = [...toolOptions.value];
  // Keep already-saved names selectable even when the tool is no longer listed.
  for (const name of form.toolApproval) {
    if (!options.some((option) => option.value === name)) options.push({ label: name, value: name });
  }
  return options;
});

function flattenDirectories(nodes: KnowledgeDirectoryNode[], depth = 0, out: SelectOption[] = []): SelectOption[] {
  for (const node of nodes) {
    out.push({ label: `${depth ? '— '.repeat(depth) : ''}${node.name}`, value: node.id });
    flattenDirectories(node.children || [], depth + 1, out);
  }
  return out;
}

const knowledgeOptions = computed<SelectOption[]>(() => {
  const options = flattenDirectories(directories.value);
  for (const id of form.knowledgeBaseIds) {
    if (!options.some((option) => option.value === id)) options.push({ label: id, value: id });
  }
  return options;
});

const modelOptions = computed<SelectOption[]>(() =>
  models.value.map((model) => ({
    label: `${model.displayName || model.modelName}${model.displayName && model.modelName ? ` · ${model.modelName}` : ''}`,
    value: model.id,
  })),
);

const reasoningOptions = computed<SelectOption[]>(() => reasoningLevels.value.map((level) => ({ label: level, value: level })));

const subAgentOptions = computed<SelectOption[]>(() => {
  const selfId = props.agent?.id;
  const bound = new Set(form.subAgents.map((item) => item.key));
  return props.agents
    .filter((agent) => agent.key && agent.id !== selfId)
    .map((agent) => {
      const usable = agent.status === 'active' && agent.publishedVersion > 0;
      const suffix = usable ? '' : ` · ${statusLabel(agent.status)}${agent.publishedVersion > 0 ? '' : ` / ${t('businessAgents.version.none')}`}`;
      return { label: `${agent.name} (${agent.key})${suffix}`, value: agent.key, disabled: !usable && !bound.has(agent.key) };
    });
});

const subAgentKeys = computed<string[]>(() => form.subAgents.map((item) => item.key));

function updateSubAgentKeys(keys: string[] | null): void {
  const next = keys || [];
  form.subAgents = next.map((key) => {
    const existing = form.subAgents.find((item) => item.key === key);
    if (existing) return existing;
    const target = props.agents.find((agent) => agent.key === key);
    return { key, description: (target?.description || '').slice(0, 500) };
  });
}

function fail(message: string): null {
  formError.value = message;
  return null;
}

function buildPayload(): BusinessAgentPayload | null {
  formError.value = '';
  const key = form.key.trim();
  if (!KEY_RE.test(key)) return fail(t('businessAgents.form.keyInvalid'));
  const name = form.name.trim();
  if (!name) return fail(t('businessAgents.form.nameRequired'));

  let cards: Array<Record<string, any>> = [];
  if (form.cardsText.trim()) {
    try {
      const parsed = JSON.parse(form.cardsText);
      if (
        !Array.isArray(parsed) ||
        parsed.some((card) => !card || typeof card !== 'object' || Array.isArray(card) || !String(card.type || '').trim())
      ) {
        return fail(t('businessAgents.form.cardsInvalid'));
      }
      cards = parsed;
    } catch {
      return fail(t('businessAgents.form.cardsInvalid'));
    }
  }

  let entry: Record<string, any> = {};
  if (form.entryText.trim()) {
    try {
      const parsed = JSON.parse(form.entryText);
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return fail(t('businessAgents.form.entryInvalid'));
      entry = parsed;
    } catch {
      return fail(t('businessAgents.form.entryInvalid'));
    }
  }

  const skillIds = [...new Set(form.skillIds.filter(Boolean))];
  const defaultSkillId = form.defaultSkillId || '';
  if (defaultSkillId && !skillIds.includes(defaultSkillId)) return fail(t('businessAgents.form.defaultSkillInvalid'));

  const subAgents = form.subAgents
    .filter((item) => item.key && item.key !== key)
    .map((item) => ({ key: item.key, description: (item.description || '').trim().slice(0, 500) }));

  return {
    key,
    name,
    description: form.description.trim(),
    icon: form.icon.trim(),
    themeId: (form.themeId || '').trim(),
    pluginIds: [...new Set(form.pluginIds.filter(Boolean))],
    instructions: form.instructions.trim(),
    skillIds,
    defaultSkillId,
    knowledgeBaseIds: [...new Set(form.knowledgeBaseIds.filter(Boolean))],
    knowledgeQaEnabled: !!form.knowledgeQaEnabled,
    modelInstanceId: form.modelInstanceId || '',
    toolAllowlist: [...new Set(form.toolAllowlist.map((item) => String(item).trim()).filter(Boolean))],
    toolApproval: [...new Set(form.toolApproval.map((item) => String(item).trim()).filter(Boolean))],
    subAgents,
    cards,
    entry,
    reasoningLevel: (form.reasoningLevel || '').trim(),
  };
}

async function submit(): Promise<void> {
  if (saving.value) return;
  const payload = buildPayload();
  if (!payload) return;
  saving.value = true;
  try {
    const saved = props.agent
      ? await updateBusinessAgent(props.agent.id, payload)
      : await createBusinessAgent(payload);
    message.success(props.agent ? t('businessAgents.msg.updated') : t('businessAgents.msg.created'));
    emit('saved', saved);
    emit('update:show', false);
  } catch (error: any) {
    formError.value = t('businessAgents.msg.actionFailed', { reason: errorText(error) });
  } finally {
    saving.value = false;
  }
}

function handleShowUpdate(value: boolean): void {
  if (!value && saving.value) return;
  emit('update:show', value);
}

watch(
  () => [props.show, props.agent?.id] as const,
  ([show]) => {
    if (!show) return;
    fillForm(props.agent);
    void loadOptions();
  },
  { immediate: true },
);

watch(
  () => [...form.skillIds],
  (ids) => {
    if (form.defaultSkillId && !ids.includes(form.defaultSkillId)) form.defaultSkillId = null;
  },
);
</script>

<style scoped>
.form-alert {
  margin-bottom: 14px;
}
.agent-form {
  padding-bottom: 8px;
}
.form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 16px;
}
.field-hint {
  display: block;
  margin: -8px 0 16px;
  font-size: 12px;
  line-height: 1.55;
}
.inline-hint {
  margin: 0;
}
.switch-row,
.status-row {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 34px;
}
.sub-agent-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin: -8px 0 18px;
}
.sub-agent-row {
  display: grid;
  grid-template-columns: 180px minmax(0, 1fr);
  gap: 10px;
  align-items: center;
}
.sub-agent-key {
  font-size: 12px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  padding: 4px 8px;
  border-radius: 6px;
  background: rgba(128, 128, 128, 0.12);
}
.mono-input :deep(textarea) {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
}
@media (max-width: 640px) {
  .form-grid {
    grid-template-columns: 1fr;
  }
  .sub-agent-row {
    grid-template-columns: 1fr;
  }
}
</style>
