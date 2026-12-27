<template>
  <div class="pp-page">
    <div class="pp-shell">
      <!-- Initial load -->
      <div v-if="loading && !agent" class="pp-state-shell" aria-busy="true">
        <div class="pp-state-card">
          <n-spin size="medium" />
          <span class="pp-muted">正在加载 Agent 配置…</span>
        </div>
      </div>

      <!-- Load failure -->
      <div v-else-if="loadError || !agent || !draft || !original" class="pp-state-shell">
        <div class="pp-state-card">
          <span class="pp-step-title">加载 Agent 失败</span>
          <n-alert type="error" :bordered="false" class="pp-alert" style="max-width: 560px; text-align: left">
            {{ loadError || '未找到对应的 Agent。' }}
          </n-alert>
          <div class="pp-chips">
            <n-button secondary size="small" @click="goBack">返回列表</n-button>
            <n-button type="primary" size="small" :loading="loading" @click="loadAgent()">重试</n-button>
          </div>
        </div>
      </div>

      <!-- Wizard -->
      <template v-else>
        <header class="pp-topbar">
          <div class="pp-topbar-main">
            <n-button secondary size="small" class="pp-back-btn" @click="goBack">
              <template #icon>
                <n-icon :component="ArrowBackOutline" />
              </template>
              返回列表
            </n-button>

            <span class="pp-avatar" aria-hidden="true">
              <img v-if="avatarImage" :src="avatarImage" alt="" />
              <template v-else>{{ avatarGlyph }}</template>
            </span>

            <div class="pp-title-block">
              <div class="pp-title-line">
                <h1 class="pp-agent-name" :title="agent.name || agent.key">{{ agent.name || agent.key || '未命名 Agent' }}</h1>
                <n-tag size="small" :bordered="false" :type="agentStatusType">{{ agentStatusLabel }}</n-tag>
                <n-tag v-if="dirty" size="small" type="warning" :bordered="false">未保存</n-tag>
              </div>
              <div class="pp-agent-meta">
                <code class="pp-key">{{ agent.key }}</code>
                <span class="pp-version-pill" :class="{ 'pp-version-pill--none': !agent.publishedVersion }">
                  <n-icon :component="TimeOutline" />
                  {{ agent.publishedVersion > 0 ? `已发布 v${agent.publishedVersion}` : '尚未发布' }}
                </span>
                <span>配置流水线</span>
              </div>
            </div>
          </div>

          <div class="pp-topbar-actions">
            <n-button secondary size="small" :disabled="saving || publishing" @click="openAdvanced">
              <template #icon>
                <n-icon :component="CodeSlashOutline" />
              </template>
              高级编辑
            </n-button>
          </div>
        </header>

        <div class="pp-stepper-card">
          <div class="pp-stepper-head">
            <span class="pp-stepper-kicker">配置流水线 · 5 步</span>
            <span class="pp-stepper-progress">第 {{ current + 1 }} 步 / 共 5 步 · {{ STEPS[current].title }}</span>
          </div>
          <n-steps
            :current="current"
            :vertical="isNarrow"
            size="small"
            class="pp-steps"
            @update:current="onStepClick"
          >
            <n-step
              v-for="(step, index) in STEPS"
              :key="step.key"
              :title="step.title"
              :disabled="index > current"
            />
          </n-steps>
        </div>

        <div class="pp-body">
          <!-- ① intent & basics + AI assistant -->
          <div v-show="current === 0" class="pp-basics-grid">
            <PipelineBasicsStep
              :draft="draft"
              :original-key="original.key"
              :models="models"
              :loading="optionsLoading"
              :error="optionErrors.models"
              @retry="loadOptions"
            />
            <PipelineAiAssistant
              :key="assistantKey"
              :agent-id="agentId"
              :tool-names="toolNames"
              @apply="applySuggestion"
            />
          </div>

          <!-- ② tools -->
          <div v-show="current === 1">
            <PipelineToolsStep
              :draft="draft"
              :items="catalogItems"
              :categories="catalogCategories"
              :summary="catalogSummary"
              :loading="optionsLoading"
              :error="optionErrors.tools"
              :suggested-allowlist="suggestedToolAllowlist"
              :suggested-keys="suggestedToolKeys"
              @retry="loadOptions"
            />
          </div>

          <!-- ③ UI -->
          <div v-show="current === 2">
            <PipelineUiStep
              :draft="draft"
              :components="components"
              :loading="optionsLoading"
              :error="optionErrors.ui"
              :referenced-ids="referencedPageIds"
              :suggested-kinds="suggestedUiKinds"
              @retry="loadOptions"
            />
          </div>

          <!-- ④ skills / plugins / sub agents -->
          <div v-show="current === 3">
            <PipelineBindingsStep
              v-model:plugin-mode="pluginMode"
              :draft="draft"
              :plugins="plugins"
              :skills="skills"
              :agents="allAgents"
              :loading="optionsLoading"
              :error="bindingsError"
              :current-agent-id="agentId"
              :current-agent-key="agent.key || original.key"
              :original-skill-ids="original.skillIds"
              :suggested-plugin-ids="suggestedPluginIds"
              @retry="loadOptions"
            />
          </div>

          <!-- ⑤ preview & publish -->
          <div v-show="current === 4">
            <PipelinePreviewStep
              :draft="draft"
              :original="original"
              :dirty="dirty"
              :models="models"
              :catalog-items="catalogItems"
              :components="components"
              :plugins="plugins"
              :skills="skills"
              :agents="allAgents"
              :status="agent.status || 'draft'"
              :published-version="Number(agent.publishedVersion || 0)"
              :published-at="agent.publishedAt || ''"
              :flow-count="flowCount"
              :ui-binding-count="uiBindingCount"
              :referenced-ids="referencedPageIds"
              :loading="optionsLoading"
              :error="previewOptionsError"
              @retry="loadOptions"
              @open-flows="openFlowsEditor"
            />
          </div>
        </div>

        <n-alert v-if="actionError" type="error" :bordered="false" closable @close="actionError = ''">
          {{ actionError }}
        </n-alert>

        <footer class="pp-footer">
          <div class="pp-footer-left">
            <n-button secondary :disabled="current === 0 || saving || publishing" @click="goPrev">
              <template #icon>
                <n-icon :component="ArrowBackOutline" />
              </template>
              上一步
            </n-button>
          </div>

          <div class="pp-footer-info">
            <template v-if="current < 4">
              第 {{ current + 1 }} / 5 步 · <strong>{{ STEPS[current].title }}</strong>
            </template>
            <template v-else-if="dirty">
              <span class="pp-footer-hint">有未保存的改动，保存或发布后才会生效。</span>
            </template>
            <template v-else>当前没有未保存的改动。</template>
          </div>

          <div v-if="current < 4" class="pp-footer-right">
            <n-button type="primary" @click="goNext">
              下一步
              <template #icon>
                <n-icon :component="ArrowForwardOutline" />
              </template>
            </n-button>
          </div>
          <div v-else class="pp-footer-right">
            <n-button
              secondary
              :loading="reloading"
              :disabled="saving || publishing || loading"
              @click="handleReload"
            >
              <template #icon>
                <n-icon :component="RefreshOutline" />
              </template>
              重新加载
            </n-button>
            <n-button
              secondary
              :loading="saving"
              :disabled="publishing || loading || !dirty"
              @click="handleSaveDraft"
            >
              <template #icon>
                <n-icon :component="SaveOutline" />
              </template>
              保存草稿
            </n-button>
            <n-button
              type="primary"
              :loading="publishing"
              :disabled="saving || loading"
              @click="handlePublish"
            >
              <template #icon>
                <n-icon :component="CloudUploadOutline" />
              </template>
              保存并发布
            </n-button>
          </div>
        </footer>
      </template>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue';
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router';
import {
  NAlert,
  NButton,
  NIcon,
  NSpin,
  NStep,
  NSteps,
  NTag,
  useDialog,
  useMessage,
} from 'naive-ui';
import {
  ArrowBackOutline,
  ArrowForwardOutline,
  CloudUploadOutline,
  CodeSlashOutline,
  RefreshOutline,
  SaveOutline,
  TimeOutline,
} from '@vicons/ionicons5';
import {
  aiSuggest,
  fetchBusinessAgents,
  fetchBusinessAgent,
  fetchToolCatalog,
  patchBusinessAgent,
  publishBusinessAgent,
  type BusinessAgent,
  type BusinessAgentAiSuggestion,
  type BusinessAgentPipelinePatch,
  type ToolCatalogItem,
  type ToolCatalogSummary,
} from '@/api/business-agents';
import { fetchModelInstances, type ModelInstanceItem } from '@/api/models';
import { listDshPlugins, type DshPlugin } from '@/api/dsh-plugins';
import { fetchSkills, type SkillItem } from '@/api/skills';
import { listUiComponents, type UiComponent } from '@/api/ui-components';
import PipelineBasicsStep from './pipeline/PipelineBasicsStep.vue';
import PipelineAiAssistant from './pipeline/PipelineAiAssistant.vue';
import PipelineToolsStep from './pipeline/PipelineToolsStep.vue';
import PipelineUiStep from './pipeline/PipelineUiStep.vue';
import PipelineBindingsStep from './pipeline/PipelineBindingsStep.vue';
import PipelinePreviewStep from './pipeline/PipelinePreviewStep.vue';
import './pipeline/pipeline.css';
import {
  PIPELINE_KEY_RE,
  PIPELINE_PAGE_LIMIT,
  cloneValue,
  draftFromAgent,
  isDraftDirty,
  isPluginCatalogItem,
  toolDisplayName,
  uniqueStrings,
  type PipelineDraft,
  type PipelineStep,
  type PluginMode,
} from './pipeline/types';

const STEPS = [
  { key: 'basics', title: '意图与基本信息' },
  { key: 'tools', title: '绑定工具' },
  { key: 'ui', title: '绑定 UI' },
  { key: 'bindings', title: 'Skills / 插件 / 子 Agent' },
  { key: 'preview', title: '预览与发布' },
];

const route = useRoute();
const router = useRouter();
const dialog = useDialog();
const message = useMessage();

const agentId = computed(() => String(route.params.id || ''));

/* ------------------------------ agent state ------------------------------ */

const agent = ref<BusinessAgent | null>(null);
const draft = ref<PipelineDraft | null>(null);
const original = ref<PipelineDraft | null>(null);
const loading = ref(false);
const loadError = ref('');
const current = ref<PipelineStep>(0);
const pluginMode = ref<PluginMode>('inherit');
const actionError = ref('');
const saving = ref(false);
const publishing = ref(false);
const reloading = ref(false);

const dirty = computed(() => {
  if (!draft.value || !original.value) return false;
  return isDraftDirty(draft.value, original.value);
});

function errorText(error: any): string {
  const detail = error?.response?.data?.detail;
  if (typeof detail === 'string' && detail) return detail;
  if (Array.isArray(detail)) return detail.map((item: any) => item?.msg || JSON.stringify(item)).join('; ');
  if (error?.code === 'ECONNABORTED') return '请求超时，请重试';
  return error?.message || String(error);
}

function applyAgent(detail: BusinessAgent): void {
  agent.value = detail;
  const next = draftFromAgent(detail);
  original.value = next;
  draft.value = cloneValue(next);
  pluginMode.value = next.pluginIds.length ? 'custom' : 'inherit';
}

let loadSequence = 0;
async function loadAgent(options: { resetStep?: boolean } = {}): Promise<void> {
  const id = agentId.value;
  if (!id) {
    agent.value = null;
    draft.value = null;
    original.value = null;
    loadError.value = '缺少 Agent id。';
    return;
  }
  const sequence = ++loadSequence;
  loading.value = true;
  loadError.value = '';
  try {
    const detail = await fetchBusinessAgent(id);
    if (sequence !== loadSequence) return;
    if (!detail || typeof detail !== 'object') throw new Error('后端没有返回 Agent 配置');
    applyAgent(detail);
    if (options.resetStep) current.value = 0;
  } catch (error: any) {
    if (sequence !== loadSequence) return;
    agent.value = null;
    draft.value = null;
    original.value = null;
    loadError.value = errorText(error);
  } finally {
    if (sequence === loadSequence) loading.value = false;
  }
}

const agentStatusLabel = computed(() => {
  const map: Record<string, string> = { active: '已启用', disabled: '已停用', draft: '草稿' };
  const status = String(agent.value?.status || 'draft');
  return map[status] || status;
});
const agentStatusType = computed<'success' | 'warning' | 'default'>(() => {
  const status = String(agent.value?.status || 'draft');
  if (status === 'active') return 'success';
  if (status === 'disabled') return 'default';
  return 'warning';
});

const avatarImage = computed(() => {
  const icon = String(agent.value?.icon || '').trim();
  return /^(https?:\/\/|data:image\/|\/)/i.test(icon) ? icon : '';
});
const avatarGlyph = computed(() => {
  const icon = String(agent.value?.icon || '').trim();
  const chars = Array.from(icon);
  if (!avatarImage.value && chars.length && chars.length <= 4 && !/^[a-z0-9_-]+$/i.test(icon)) return icon;
  const source = String(agent.value?.name || agent.value?.key || 'A').trim() || 'A';
  return Array.from(source)[0]?.toUpperCase() || 'A';
});

/* ------------------------------- option data ------------------------------ */

const models = ref<ModelInstanceItem[]>([]);
const catalogItems = ref<ToolCatalogItem[]>([]);
const catalogCategories = ref<string[]>([]);
const catalogSummary = ref<ToolCatalogSummary | undefined>(undefined);
const components = ref<UiComponent[]>([]);
const plugins = ref<DshPlugin[]>([]);
const skills = ref<SkillItem[]>([]);
const allAgents = ref<BusinessAgent[]>([]);
const optionsLoading = ref(false);
const optionErrors = reactive<Record<'models' | 'tools' | 'ui' | 'plugins' | 'skills' | 'agents', string>>({
  models: '',
  tools: '',
  ui: '',
  plugins: '',
  skills: '',
  agents: '',
});

async function loadOptions(): Promise<void> {
  if (optionsLoading.value) return;
  optionsLoading.value = true;
  (Object.keys(optionErrors) as Array<keyof typeof optionErrors>).forEach((key) => {
    optionErrors[key] = '';
  });
  try {
    const [modelsResult, catalogResult, uiResult, pluginsResult, skillsResult, agentsResult] = await Promise.allSettled([
      fetchModelInstances(),
      fetchToolCatalog(),
      listUiComponents(),
      listDshPlugins(),
      fetchSkills(),
      fetchBusinessAgents(),
    ]);

    if (modelsResult.status === 'fulfilled') {
      models.value = Array.isArray(modelsResult.value) ? modelsResult.value : [];
    } else {
      optionErrors.models = errorText(modelsResult.reason);
    }

    if (catalogResult.status === 'fulfilled') {
      const catalog = catalogResult.value;
      catalogItems.value = Array.isArray(catalog?.items) ? catalog.items : [];
      catalogCategories.value = Array.isArray(catalog?.categories) ? catalog.categories : [];
      catalogSummary.value = catalog?.summary;
    } else {
      optionErrors.tools = errorText(catalogResult.reason);
    }

    if (uiResult.status === 'fulfilled') {
      components.value = Array.isArray(uiResult.value) ? uiResult.value : [];
    } else {
      optionErrors.ui = errorText(uiResult.reason);
    }

    if (pluginsResult.status === 'fulfilled') {
      plugins.value = Array.isArray(pluginsResult.value) ? pluginsResult.value : [];
    } else {
      optionErrors.plugins = errorText(pluginsResult.reason);
    }

    if (skillsResult.status === 'fulfilled') {
      skills.value = Array.isArray(skillsResult.value) ? skillsResult.value : [];
    } else {
      optionErrors.skills = errorText(skillsResult.reason);
    }

    if (agentsResult.status === 'fulfilled') {
      allAgents.value = Array.isArray(agentsResult.value) ? agentsResult.value : [];
    } else {
      optionErrors.agents = errorText(agentsResult.reason);
    }
  } finally {
    optionsLoading.value = false;
  }
}

const bindingsError = computed(() =>
  [
    optionErrors.plugins && `插件：${optionErrors.plugins}`,
    optionErrors.skills && `Skills：${optionErrors.skills}`,
    optionErrors.agents && `子 Agent 列表：${optionErrors.agents}`,
  ]
    .filter(Boolean)
    .join('；'),
);

const previewOptionsError = computed(() =>
  [
    optionErrors.models && `模型：${optionErrors.models}`,
    optionErrors.tools && `工具目录：${optionErrors.tools}`,
    optionErrors.ui && `UI 组件库：${optionErrors.ui}`,
    optionErrors.plugins && `插件：${optionErrors.plugins}`,
    optionErrors.skills && `Skills：${optionErrors.skills}`,
    optionErrors.agents && `Agent 列表：${optionErrors.agents}`,
  ]
    .filter(Boolean)
    .join('；'),
);

/** Catalog key -> display name for the AI assistant's recommended-tool tags. */
const toolNames = computed<Record<string, string>>(() => {
  const map: Record<string, string> = {};
  for (const item of catalogItems.value) {
    if (!item?.key || isPluginCatalogItem(item)) continue;
    map[item.key] = toolDisplayName(item);
  }
  return map;
});

/* --------------------------- referenced page ids --------------------------- */

/** Pages referenced from flows (steps[].pageId / componentId) or uiBindings[].ui.componentId. */
const referencedPageIds = computed<string[]>(() => {
  const doc = agent.value;
  if (!doc) return [];
  const ids = new Set<string>();
  const collect = (value: unknown) => {
    if (typeof value === 'string' && value.trim()) ids.add(value.trim());
  };
  for (const flow of (doc.flows || []) as any[]) {
    for (const step of (flow?.steps || []) as any[]) {
      collect(step?.pageId);
      collect(step?.componentId);
    }
  }
  for (const binding of (doc.uiBindings || []) as any[]) {
    collect(binding?.ui?.componentId);
  }
  return Array.from(ids);
});

const flowCount = computed(() => (Array.isArray(agent.value?.flows) ? agent.value!.flows!.length : 0));
const uiBindingCount = computed(() => (Array.isArray(agent.value?.uiBindings) ? agent.value!.uiBindings!.length : 0));

/* ----------------------------- AI suggestion state ----------------------------- */

const assistantKey = ref(0);
const suggestedToolAllowlist = ref<string[]>([]);
const suggestedToolKeys = ref<string[]>([]);
const suggestedPluginIds = ref<string[]>([]);
const suggestedUiKinds = ref<string[]>([]);

function resetSuggestions(): void {
  suggestedToolAllowlist.value = [];
  suggestedToolKeys.value = [];
  suggestedPluginIds.value = [];
  suggestedUiKinds.value = [];
  assistantKey.value += 1;
}

/** Prefer the explicit installation ids; fall back to matching display names against installed plugins. */
function resolveSuggestedPluginIds(suggestion: BusinessAgentAiSuggestion): string[] {
  const ids: string[] = [];
  if (Array.isArray(suggestion.recommendedPluginIds)) ids.push(...suggestion.recommendedPluginIds);
  if (!ids.length && Array.isArray(suggestion.recommendedPlugins)) {
    const names = new Set(
      suggestion.recommendedPlugins.map((name) => String(name || '').trim().toLowerCase()).filter(Boolean),
    );
    for (const plugin of plugins.value) {
      if (!plugin?.id || plugin.scope === 'personal') continue;
      if (names.has(String(plugin.name || '').toLowerCase()) || names.has(String(plugin.id).toLowerCase())) {
        ids.push(plugin.id);
      }
    }
  }
  return uniqueStrings(ids);
}

function applySuggestion(suggestion: BusinessAgentAiSuggestion): void {
  const target = draft.value;
  if (!target) return;

  // Text fields: overwrite name / description / instructions as requested by "应用建议".
  if (typeof suggestion.name === 'string' && suggestion.name.trim()) {
    target.name = suggestion.name.trim().slice(0, 80);
  }
  if (typeof suggestion.description === 'string') {
    target.description = suggestion.description;
  }
  if (typeof suggestion.instructions === 'string' && suggestion.instructions.trim()) {
    target.instructions = suggestion.instructions;
  }
  // Existing agents keep their key (the input is read-only); only an empty key gets filled.
  if (!target.key.trim() && typeof suggestion.key === 'string' && suggestion.key.trim()) {
    target.key = suggestion.key.trim();
  }

  suggestedToolKeys.value = Array.isArray(suggestion.recommendedTools) ? uniqueStrings(suggestion.recommendedTools) : [];
  suggestedToolAllowlist.value = Array.isArray(suggestion.recommendedToolAllowlist)
    ? uniqueStrings(suggestion.recommendedToolAllowlist)
    : [];
  suggestedUiKinds.value = Array.isArray(suggestion.recommendedUiKinds)
    ? uniqueStrings(suggestion.recommendedUiKinds)
    : [];

  const pluginIds = resolveSuggestedPluginIds(suggestion);
  suggestedPluginIds.value = pluginIds;
  let pluginNote = '';
  if (pluginIds.length) {
    const wasInherit = target.pluginIds.length === 0;
    const next = uniqueStrings([...target.pluginIds, ...pluginIds]);
    if (next.length !== target.pluginIds.length) {
      target.pluginIds = next;
      pluginMode.value = 'custom';
      pluginNote = wasInherit
        ? `插件绑定已从「继承全部」改为仅推荐插件（${next.length} 个），可在步骤④调整`
        : `已把 ${pluginIds.length} 个推荐插件加入绑定，可在步骤④调整`;
    } else {
      pluginNote = '推荐插件已经在绑定列表中';
    }
  }

  actionError.value = '';
  message.success(
    `已应用建议：名称、描述与指令已更新${pluginNote ? `；${pluginNote}` : ''}。工具推荐已在步骤②高亮，勾选后才会写入 allowlist。`,
  );
}

/* ------------------------------- validation ------------------------------- */

function validateBasic(): string {
  const value = draft.value;
  if (!value) return '尚未加载 Agent 配置';
  if (!String(value.name || '').trim()) return '请填写 Agent 名称。';
  if (!PIPELINE_KEY_RE.test(String(value.key || '').trim())) {
    return 'Key 格式不正确：需以小写字母开头，仅含小写字母、数字、- 或 _，长度 2–48。';
  }
  return '';
}

function validatePages(): string {
  const value = draft.value;
  if (!value) return '尚未加载 Agent 配置';
  if (value.pages.length > PIPELINE_PAGE_LIMIT) {
    return `页面最多 ${PIPELINE_PAGE_LIMIT} 个，请先取消部分已选组件。`;
  }
  const seen = new Set<string>();
  for (const page of value.pages) {
    const id = String(page?.id || '');
    if (!id) return '存在缺少 id 的页面，请检查 UI 绑定。';
    if (seen.has(id)) return `页面 id 重复：${id}。请重新选择组件。`;
    seen.add(id);
  }
  return '';
}

function validateBindings(): string {
  const value = draft.value;
  if (!value) return '尚未加载 Agent 配置';
  if (value.defaultSkillId && !value.skillIds.includes(value.defaultSkillId)) {
    return '默认 Skill 必须属于已绑定的 Skill，请重新选择或清除默认值。';
  }
  if (pluginMode.value === 'custom' && !value.pluginIds.length) {
    return '插件绑定方式为「只绑定选中的插件」，但还没有选中任何插件；请至少选择一个，或改回「继承全部已启用插件」。';
  }
  return '';
}

function validateStep(step: number): string {
  if (step === 0) return validateBasic();
  if (step === 2) return validatePages();
  if (step === 3) return validateBindings();
  return '';
}

/* -------------------------------- navigation -------------------------------- */

function onStepClick(index: number): void {
  // n-steps reports the 1-based internal index; only completed/current steps are enabled anyway.
  const target = Number(index) - 1;
  if (!Number.isInteger(target) || target < 0 || target > current.value) return;
  actionError.value = '';
  current.value = target as PipelineStep;
}

function goNext(): void {
  const problem = validateStep(current.value);
  if (problem) {
    actionError.value = problem;
    message.error(problem);
    return;
  }
  actionError.value = '';
  if (current.value < 4) current.value = (current.value + 1) as PipelineStep;
}

function goPrev(): void {
  actionError.value = '';
  if (current.value > 0) current.value = (current.value - 1) as PipelineStep;
}

function goBack(): void {
  void router.push('/business-agents');
}

function openAdvanced(): void {
  void router.push({ name: 'BusinessAgentConfig', params: { id: agentId.value } });
}

function openFlowsEditor(): void {
  void router.push({ name: 'BusinessAgentConfig', params: { id: agentId.value }, query: { section: 'flows' } });
}

/* -------------------------------- persistence -------------------------------- */

/**
 * Build a PATCH with ONLY the managed fields that actually changed since load.
 * Fields we never touch (flows, uiBindings, icon, themeId, cards, entry,
 * toolApproval, knowledge*, reasoningLevel, ...) are not even sent, so the
 * backend's exclude_unset PATCH cannot overwrite them.
 */
function buildPatch(): BusinessAgentPipelinePatch {
  const value = draft.value;
  const base = original.value;
  const patch: BusinessAgentPipelinePatch = {};
  if (!value || !base) return patch;
  const json = (input: unknown) => JSON.stringify(input);

  if (value.name !== base.name) patch.name = value.name.trim();
  if (value.description !== base.description) patch.description = value.description;
  if (value.instructions !== base.instructions) patch.instructions = value.instructions;
  if (value.modelInstanceId !== base.modelInstanceId) patch.modelInstanceId = value.modelInstanceId || '';
  if (json(value.toolAllowlist) !== json(base.toolAllowlist)) patch.toolAllowlist = uniqueStrings(value.toolAllowlist);
  if (json(value.pluginIds) !== json(base.pluginIds)) patch.pluginIds = uniqueStrings(value.pluginIds);
  if (json(value.skillIds) !== json(base.skillIds)) patch.skillIds = uniqueStrings(value.skillIds);
  if (value.defaultSkillId !== base.defaultSkillId) patch.defaultSkillId = value.defaultSkillId || '';
  if (json(value.subAgents) !== json(base.subAgents)) {
    patch.subAgents = value.subAgents.map((item) => ({
      key: String(item.key || '').trim(),
      description: String(item.description || '').trim(),
    }));
  }
  if (json(value.pages) !== json(base.pages)) patch.pages = cloneValue(value.pages);
  return patch;
}

/**
 * PATCH the changed managed fields and reset original/draft from the server
 * response. Returns the fresh agent (or the current one when nothing changed).
 */
async function persistDraft(): Promise<BusinessAgent | null> {
  const value = draft.value;
  if (!value || !agentId.value) return null;
  const problem = validateBasic();
  if (problem) throw new Error(problem);
  const patch = buildPatch();
  if (!Object.keys(patch).length) return agent.value;
  const saved = await patchBusinessAgent(agentId.value, patch);
  if (!saved || typeof saved !== 'object') throw new Error('保存后后端没有返回 Agent 配置');
  applyAgent(saved);
  return saved;
}

async function handleSaveDraft(): Promise<void> {
  if (saving.value || publishing.value) return;
  actionError.value = '';
  const problem = validateBasic() || validatePages() || validateBindings();
  if (problem) {
    actionError.value = problem;
    message.error(problem);
    return;
  }
  const hadChanges = Object.keys(buildPatch()).length > 0;
  saving.value = true;
  try {
    await persistDraft();
    message.success(hadChanges ? '草稿已保存（未发布）' : '没有需要保存的改动，草稿已是最新');
  } catch (error: any) {
    actionError.value = `保存失败：${errorText(error)}`;
    message.error(actionError.value);
  } finally {
    saving.value = false;
  }
}

async function handlePublish(): Promise<void> {
  if (saving.value || publishing.value) return;
  actionError.value = '';
  const problem = validateBasic() || validatePages() || validateBindings();
  if (problem) {
    actionError.value = problem;
    message.error(problem);
    return;
  }
  publishing.value = true;
  try {
    // 1) save the draft first (PATCH only changed managed fields)
    const saved = await persistDraft();
    if (!saved && !agent.value) throw new Error('保存草稿失败');
    // 2) publish the saved draft
    const result = await publishBusinessAgent(agentId.value);
    const version = Number(result?.publishedVersion ?? (Number(agent.value?.publishedVersion || 0) + 1));
    // 3) re-read the authoritative document (status / publishedVersion / publishedAt)
    try {
      const fresh = await fetchBusinessAgent(agentId.value);
      applyAgent(fresh);
    } catch {
      if (agent.value) {
        agent.value = {
          ...agent.value,
          status: 'active',
          publishedVersion: version,
          publishedAt: new Date().toISOString(),
        };
        const next = draftFromAgent(agent.value);
        original.value = next;
        draft.value = cloneValue(next);
      }
    }
    message.success(`已发布 v${version}，Agent 已启用`);
  } catch (error: any) {
    actionError.value = `发布失败：${errorText(error)}`;
    message.error(actionError.value);
  } finally {
    publishing.value = false;
  }
}

/* ------------------------------ discard guards ------------------------------ */

function confirmDiscard(content: string): Promise<boolean> {
  return new Promise<boolean>((resolve) => {
    let settled = false;
    const settle = (value: boolean) => {
      if (settled) return;
      settled = true;
      resolve(value);
    };
    dialog.warning({
      title: '有未保存的修改',
      content,
      positiveText: '丢弃修改并继续',
      negativeText: '继续编辑',
      onPositiveClick: () => settle(true),
      onNegativeClick: () => settle(false),
      onClose: () => settle(false),
      onMaskClick: () => settle(false),
    });
  });
}

onBeforeRouteLeave(async () => {
  if (!dirty.value || saving.value || publishing.value) return true;
  return confirmDiscard('离开后，当前流水线里尚未保存的改动将丢失。');
});

onBeforeRouteUpdate(async (to, from) => {
  if (String(to.params.id || '') === String(from.params.id || '')) return true;
  if (!dirty.value || saving.value || publishing.value) return true;
  return confirmDiscard('切换到另一个 Agent 后，当前流水线里尚未保存的改动将丢失。');
});

async function handleReload(): Promise<void> {
  if (reloading.value || saving.value || publishing.value) return;
  if (dirty.value) {
    const confirmed = await confirmDiscard('重新加载会丢弃当前所有未保存的修改，并恢复为服务器上最后一次保存的内容。');
    if (!confirmed) return;
  }
  reloading.value = true;
  actionError.value = '';
  try {
    await loadAgent();
    resetSuggestions();
    if (!loadError.value) message.success('已重新加载 Agent 配置');
  } finally {
    reloading.value = false;
  }
}

/* ---------------------------------- chrome ---------------------------------- */

const isNarrow = ref(false);
let mediaQuery: MediaQueryList | null = null;
function onMediaChange(event: MediaQueryListEvent): void {
  isNarrow.value = event.matches;
}

function onBeforeUnload(event: BeforeUnloadEvent): void {
  if (!dirty.value || saving.value || publishing.value) return;
  event.preventDefault();
  event.returnValue = '';
}

watch(agentId, (id, previous) => {
  if (id === previous) return;
  actionError.value = '';
  current.value = 0;
  void loadAgent();
  resetSuggestions();
});

onMounted(() => {
  void loadAgent();
  void loadOptions();
  if (typeof window !== 'undefined') {
    mediaQuery = window.matchMedia('(max-width: 860px)');
    isNarrow.value = mediaQuery.matches;
    mediaQuery.addEventListener('change', onMediaChange);
    window.addEventListener('beforeunload', onBeforeUnload);
  }
});

onBeforeUnmount(() => {
  if (typeof window !== 'undefined') window.removeEventListener('beforeunload', onBeforeUnload);
  if (mediaQuery) mediaQuery.removeEventListener('change', onMediaChange);
});
</script>
