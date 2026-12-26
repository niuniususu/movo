<template>
  <div ref="pageRef" class="agent-config-page">
    <n-spin :show="loading">
      <div v-if="agent" class="agent-config-shell">
        <header class="config-topbar">
          <div class="topbar-main">
            <n-button secondary size="small" class="config-back-btn" @click="goBack">
              <template #icon>
                <n-icon :component="ArrowBackOutline" />
              </template>
              {{ t('businessAgents.config.backToList') }}
            </n-button>

            <span class="config-avatar" aria-hidden="true">
              <img v-if="avatarImage" :src="avatarImage" alt="" />
              <template v-else>{{ avatarGlyph }}</template>
            </span>

            <div class="topbar-title">
              <div class="topbar-title-line">
                <h1 class="config-name" :title="displayName">{{ displayName }}</h1>
                <n-tag class="config-status-tag" size="small" :bordered="false" :type="statusTagType(form.status)">
                  {{ statusLabel(form.status) }}
                </n-tag>
                <n-tag v-if="isDirty" class="config-unsaved-tag" size="small" :bordered="false" type="warning">
                  {{ t('businessAgents.config.unsaved') }}
                </n-tag>
              </div>
              <div class="topbar-meta">
                <code class="config-key">{{ form.key }}</code>
                <span class="config-version-pill" :class="{ 'config-version-pill-none': publishedVersion === 0 }">
                  <n-icon :component="TimeOutline" />
                  {{ versionText }}
                </span>
              </div>
            </div>
          </div>

          <div class="topbar-actions">
            <n-button
              secondary
              size="small"
              class="config-pipeline-btn"
              :disabled="saving || publishing || statusBusy || loading"
              @click="openPipeline"
            >
              <template #icon>
                <n-icon :component="GitNetworkOutline" />
              </template>
              {{ t('businessAgents.config.switchToPipeline') }}
            </n-button>
            <n-button
              secondary
              size="small"
              class="config-history-btn"
              :disabled="saving || publishing || statusBusy"
              @click="openVersions"
            >
              <template #icon>
                <n-icon :component="TimeOutline" />
              </template>
              {{ t('businessAgents.config.history') }}
            </n-button>
            <n-button
              secondary
              size="small"
              class="config-save-btn"
              :loading="saving"
              :disabled="publishing || statusBusy || loading"
              @click="save"
            >
              <template #icon>
                <n-icon :component="SaveOutline" />
              </template>
              {{ saving ? t('businessAgents.form.saving') : t('businessAgents.form.save') }}
            </n-button>
            <n-button
              type="primary"
              size="small"
              class="config-publish-btn"
              :loading="publishing"
              :disabled="saving || statusBusy || loading"
              @click="ask('publish')"
            >
              <template #icon>
                <n-icon :component="RocketOutline" />
              </template>
              {{ t('businessAgents.action.publish') }}
            </n-button>
            <n-button
              v-if="form.status === 'disabled'"
              secondary
              size="small"
              class="config-enable-btn"
              :loading="statusBusy"
              :disabled="saving || publishing || loading"
              @click="ask('enable')"
            >
              <template #icon>
                <n-icon :component="PlayCircleOutline" />
              </template>
              {{ t('businessAgents.action.enable') }}
            </n-button>
            <n-button
              v-else
              secondary
              type="warning"
              size="small"
              class="config-disable-btn"
              :loading="statusBusy"
              :disabled="saving || publishing || loading"
              @click="ask('disable')"
            >
              <template #icon>
                <n-icon :component="StopCircleOutline" />
              </template>
              {{ t('businessAgents.action.disable') }}
            </n-button>
          </div>
        </header>

        <div class="config-workspace">
          <aside class="config-nav-card">
            <div class="config-nav-heading">
              <span class="config-nav-title">{{ t('businessAgents.config.navTitle') }}</span>
              <span class="config-nav-subtitle">{{ t('businessAgents.config.navHint') }}</span>
            </div>
            <nav class="config-nav-list" :aria-label="t('businessAgents.config.navTitle')">
              <button
                v-for="section in sections"
                :key="section.key"
                type="button"
                class="config-nav-item"
                :class="{ 'is-active': activeSection === section.key }"
                :data-section="section.key"
                :aria-current="activeSection === section.key ? 'page' : undefined"
                @click="selectSection(section.key)"
              >
                <span class="config-nav-icon" aria-hidden="true">
                  <n-icon :component="section.icon" />
                </span>
                <span class="config-nav-label">{{ t(section.labelKey) }}</span>
                <span v-if="badgeFor(section.key)" class="config-nav-badge">{{ badgeFor(section.key) }}</span>
              </button>
            </nav>
            <div class="config-nav-tip">
              <div class="config-nav-tip-title">{{ t('businessAgents.config.tipTitle') }}</div>
              <p class="config-nav-tip-line">{{ t('businessAgents.config.tipSave') }}</p>
              <p class="config-nav-tip-line">{{ t('businessAgents.config.tipPublish') }}</p>
            </div>
          </aside>

          <main class="config-main">
            <section
              ref="panelRef"
              class="config-panel"
              role="region"
              aria-labelledby="config-panel-title"
              :data-panel="activeSection"
            >
              <header class="panel-header">
                <span class="panel-icon" aria-hidden="true">
                  <n-icon :component="currentSection.icon" />
                </span>
                <div class="panel-heading">
                  <div class="panel-kicker">{{ currentSectionIndex + 1 }} / {{ sections.length }}</div>
                  <h2 id="config-panel-title" class="panel-title">{{ t(currentSection.labelKey) }}</h2>
                  <p class="panel-desc">{{ t(currentSection.descKey) }}</p>
                </div>
              </header>

              <n-alert v-if="formError" type="error" :bordered="false" class="config-form-alert">
                {{ formError }}
              </n-alert>

              <n-form class="config-form" label-placement="top" :show-feedback="false" @submit.prevent>
                <!-- 基本信息 -->
                <div v-if="activeSection === 'basic'" class="config-section" data-section-body="basic">
                  <div class="field-grid">
                    <div class="field-block">
                      <n-form-item :label="t('businessAgents.form.name')">
                        <n-input
                          v-model:value="form.name"
                          class="config-name-input"
                          maxlength="120"
                          :placeholder="t('businessAgents.form.namePlaceholder')"
                        />
                      </n-form-item>
                    </div>
                    <div class="field-block">
                      <n-form-item :label="t('businessAgents.form.icon')">
                        <n-input
                          v-model:value="form.icon"
                          class="config-icon-input"
                          maxlength="200"
                          :placeholder="t('businessAgents.form.iconPlaceholder')"
                        />
                      </n-form-item>
                    </div>
                  </div>

                  <div class="field-block">
                    <n-form-item :label="t('businessAgents.form.description')">
                      <n-input
                        v-model:value="form.description"
                        class="config-description-input"
                        type="textarea"
                        :autosize="{ minRows: 3, maxRows: 6 }"
                        maxlength="2000"
                        :placeholder="t('businessAgents.form.descriptionPlaceholder')"
                      />
                    </n-form-item>
                  </div>

                  <div class="field-block">
                    <n-form-item>
                      <template #label>
                        <span class="label-with-badge">
                          {{ t('businessAgents.form.key') }}
                          <span class="readonly-badge">{{ t('businessAgents.config.readonly') }}</span>
                        </span>
                      </template>
                      <n-input
                        v-model:value="form.key"
                        class="config-key-input"
                        disabled
                        placeholder="contract-review"
                        maxlength="48"
                      />
                    </n-form-item>
                    <p class="field-hint">{{ t('businessAgents.form.keyHint') }}</p>
                  </div>
                </div>

                <!-- 提示词与模型 -->
                <div v-else-if="activeSection === 'prompt'" class="config-section" data-section-body="prompt">
                  <div class="field-block">
                    <n-form-item :label="t('businessAgents.form.instructions')">
                      <n-input
                        v-model:value="form.instructions"
                        class="config-instructions-input"
                        type="textarea"
                        :autosize="{ minRows: 12, maxRows: 26 }"
                        maxlength="20000"
                        show-count
                        :placeholder="t('businessAgents.form.instructionsPlaceholder')"
                      />
                    </n-form-item>
                    <p class="field-hint">{{ t('businessAgents.config.instructionsHint') }}</p>
                  </div>

                  <div class="field-grid">
                    <div class="field-block">
                      <n-form-item :label="t('businessAgents.form.modelInstanceId')">
                        <n-select
                          v-model:value="form.modelInstanceId"
                          class="config-model-select"
                          filterable
                          clearable
                          :options="modelOptions"
                          :placeholder="t('businessAgents.form.modelPlaceholder')"
                          :loading="optionsLoading"
                        />
                      </n-form-item>
                    </div>
                    <div class="field-block">
                      <n-form-item :label="t('businessAgents.form.reasoningLevel')">
                        <n-select
                          v-model:value="form.reasoningLevel"
                          class="config-reasoning-select"
                          filterable
                          tag
                          clearable
                          :options="reasoningOptions"
                          :placeholder="t('businessAgents.form.reasoningLevelPlaceholder')"
                        />
                      </n-form-item>
                    </div>
                  </div>
                </div>

                <!-- 技能 -->
                <div v-else-if="activeSection === 'skills'" class="config-section" data-section-body="skills">
                  <div class="field-block">
                    <n-form-item :label="t('businessAgents.form.skillIds')">
                      <n-select
                        v-model:value="form.skillIds"
                        class="config-skills-select"
                        multiple
                        filterable
                        clearable
                        :options="skillOptions"
                        :placeholder="t('businessAgents.form.skillIdsPlaceholder')"
                        :loading="optionsLoading"
                      />
                    </n-form-item>
                    <p class="field-hint">{{ t('businessAgents.config.skillsHint') }}</p>
                  </div>

                  <div class="field-block">
                    <n-form-item :label="t('businessAgents.form.defaultSkillId')">
                      <n-select
                        v-model:value="form.defaultSkillId"
                        class="config-default-skill-select"
                        filterable
                        clearable
                        :options="defaultSkillOptions"
                        :placeholder="t('businessAgents.form.defaultSkillPlaceholder')"
                      />
                    </n-form-item>
                    <p class="field-hint">{{ t('businessAgents.config.defaultSkillHint') }}</p>
                  </div>
                </div>

                <!-- 工具与审批 -->
                <div v-else-if="activeSection === 'tools'" class="config-section" data-section-body="tools">
                  <p class="field-hint tool-binding-hint">
                    基础工具由平台提供（不可新增、删除或编辑），按需绑定；非空 allowlist 只放行勾选的平台工具；插件工具在「插件」步骤绑定，无需加入 allowlist。
                  </p>
                  <p v-if="toolCatalogFailed" class="field-hint field-hint-error tool-binding-hint">
                    工具目录加载失败，已回退为旧版工具列表。
                  </p>
                  <div class="field-block">
                    <n-form-item :label="t('businessAgents.form.toolAllowlist')">
                      <n-select
                        v-model:value="form.toolAllowlist"
                        class="config-allowlist-select"
                        multiple
                        filterable
                        tag
                        clearable
                        :options="toolAllowlistOptions"
                        :placeholder="t('businessAgents.form.toolAllowlistPlaceholder')"
                      />
                    </n-form-item>
                    <p class="field-hint">{{ t('businessAgents.form.toolAllowlistHint') }}</p>
                  </div>

                  <div class="field-block">
                    <n-form-item :label="t('businessAgents.form.toolApproval')">
                      <n-select
                        v-model:value="form.toolApproval"
                        class="config-approval-select"
                        multiple
                        filterable
                        tag
                        clearable
                        :options="toolApprovalOptions"
                        :placeholder="t('businessAgents.form.toolApprovalPlaceholder')"
                      />
                    </n-form-item>
                    <p class="field-hint">{{ t('businessAgents.form.toolApprovalHint') }}</p>
                  </div>
                </div>

                <!-- 子 Agent -->
                <div v-else-if="activeSection === 'subAgents'" class="config-section" data-section-body="subAgents">
                  <div class="field-block">
                    <n-form-item :label="t('businessAgents.form.subAgents')">
                      <n-select
                        class="config-subagents-select"
                        :value="subAgentKeys"
                        multiple
                        filterable
                        clearable
                        :options="subAgentOptions"
                        :placeholder="t('businessAgents.form.subAgents')"
                        :loading="optionsLoading || agentsLoading"
                        @update:value="updateSubAgentKeys"
                      />
                    </n-form-item>
                    <p v-if="agentsError" class="field-hint field-hint-error">
                      {{ t('businessAgents.config.subAgentsLoadFailed') }}
                    </p>
                    <p v-else class="field-hint">{{ t('businessAgents.form.subAgentsHint') }}</p>
                  </div>

                  <div v-if="form.subAgents.length" class="sub-agent-list">
                    <div class="sub-agent-list-title">{{ t('businessAgents.config.subAgentNotesTitle') }}</div>
                    <div v-for="binding in form.subAgents" :key="binding.key" class="sub-agent-row">
                      <code class="sub-agent-key" :title="binding.key">{{ binding.key }}</code>
                      <n-input
                        v-model:value="binding.description"
                        size="small"
                        maxlength="500"
                        :placeholder="t('businessAgents.form.subAgentDescPlaceholder')"
                      />
                    </div>
                  </div>
                </div>

                <!-- 知识 -->
                <div v-else-if="activeSection === 'knowledge'" class="config-section" data-section-body="knowledge">
                  <div class="field-block">
                    <n-form-item :label="t('businessAgents.form.knowledgeQaEnabled')">
                      <div class="switch-row">
                        <n-switch v-model:value="form.knowledgeQaEnabled" class="config-knowledge-switch" />
                        <span class="switch-state" :class="{ 'switch-state-on': form.knowledgeQaEnabled }">
                          {{ form.knowledgeQaEnabled ? t('businessAgents.config.on') : t('businessAgents.config.off') }}
                        </span>
                      </div>
                    </n-form-item>
                    <p class="field-hint">{{ t('businessAgents.config.knowledgeQaHint') }}</p>
                  </div>

                  <div class="field-block">
                    <n-form-item :label="t('businessAgents.form.knowledgeBaseIds')">
                      <n-select
                        v-model:value="form.knowledgeBaseIds"
                        class="config-knowledge-select"
                        multiple
                        filterable
                        tag
                        clearable
                        :options="knowledgeOptions"
                        :placeholder="t('businessAgents.form.knowledgeBaseIdsPlaceholder')"
                        :loading="optionsLoading"
                      />
                    </n-form-item>
                    <p class="field-hint">{{ t('businessAgents.config.knowledgeBaseHint') }}</p>
                  </div>
                </div>

                <!-- 插件 -->
                <div v-else-if="activeSection === 'plugins'" class="config-section" data-section-body="plugins">
                  <div class="field-block">
                    <n-form-item :label="t('businessAgents.form.pluginIds')">
                      <n-select
                        v-model:value="form.pluginIds"
                        class="config-plugins-select"
                        multiple
                        filterable
                        clearable
                        :options="pluginOptions"
                        :placeholder="t('businessAgents.form.pluginIdsPlaceholder')"
                        :loading="optionsLoading"
                      />
                    </n-form-item>
                    <p v-if="pluginsError" class="field-hint field-hint-error">
                      {{ t('businessAgents.form.pluginsLoadFailed') }}
                    </p>
                    <p v-else-if="!optionsLoading && !plugins.length" class="field-hint">
                      {{ t('businessAgents.form.pluginsEmpty') }}
                    </p>
                    <p v-else class="field-hint">{{ t('businessAgents.form.pluginIdsHint') }}</p>
                  </div>
                </div>

                <!-- 外观 -->
                <div v-else-if="activeSection === 'appearance'" class="config-section" data-section-body="appearance">
                  <div class="field-block">
                    <n-form-item :label="t('businessAgents.form.themeId')">
                      <n-select
                        v-model:value="form.themeId"
                        class="config-theme-select"
                        filterable
                        clearable
                        :options="themeOptions"
                        :placeholder="t('businessAgents.form.themeIdPlaceholder')"
                        :loading="optionsLoading"
                      />
                    </n-form-item>
                    <p v-if="themesError" class="field-hint field-hint-error">
                      {{ t('businessAgents.form.themesLoadFailed') }}
                    </p>
                    <p v-else class="field-hint">{{ t('businessAgents.form.themeIdHint') }}</p>
                  </div>

                  <div class="field-block">
                    <n-form-item :label="t('businessAgents.form.cards')">
                      <n-input
                        v-model:value="form.cardsText"
                        class="config-cards-input mono-input"
                        type="textarea"
                        :autosize="{ minRows: 5, maxRows: 12 }"
                        placeholder='[{"type": "contract-review"}]'
                      />
                    </n-form-item>
                    <p class="field-hint">{{ t('businessAgents.form.cardsHint') }}</p>
                  </div>

                  <div class="field-block">
                    <n-form-item :label="t('businessAgents.form.entry')">
                      <n-input
                        v-model:value="form.entryText"
                        class="config-entry-input mono-input"
                        type="textarea"
                        :autosize="{ minRows: 4, maxRows: 10 }"
                        placeholder='{"welcome": "…", "examples": ["…"]}'
                      />
                    </n-form-item>
                    <p class="field-hint">{{ t('businessAgents.form.entryHint') }}</p>
                  </div>
                </div>
              </n-form>

              <footer class="panel-footer">
                <n-button secondary size="small" class="config-prev-btn" :disabled="currentSectionIndex === 0" @click="stepSection(-1)">
                  <template #icon>
                    <n-icon :component="ChevronBackOutline" />
                  </template>
                  {{ t('businessAgents.config.previous') }}
                </n-button>
                <span class="panel-footer-hint">{{ t('businessAgents.config.switchHint') }}</span>
                <n-button
                  secondary
                  size="small"
                  class="config-next-btn"
                  :disabled="currentSectionIndex === sections.length - 1"
                  @click="stepSection(1)"
                >
                  {{ t('businessAgents.config.next') }}
                  <template #icon>
                    <n-icon :component="ChevronForwardOutline" />
                  </template>
                </n-button>
              </footer>
            </section>
          </main>
        </div>
      </div>

      <div v-else-if="!loading" class="config-unavailable">
        <span class="config-unavailable-icon" aria-hidden="true">
          <n-icon :component="AlertCircleOutline" />
        </span>
        <h1>{{ t('businessAgents.config.notFound') }}</h1>
        <p>{{ loadError || t('businessAgents.config.notFoundHint') }}</p>
        <n-space justify="center">
          <n-button secondary class="config-retry-btn" :loading="loading" @click="loadAgent(true)">
            {{ t('businessAgents.config.retry') }}
          </n-button>
          <n-button type="primary" class="config-back-to-list-btn" @click="goBack">
            {{ t('businessAgents.config.backToList') }}
          </n-button>
        </n-space>
      </div>

      <div v-else class="config-loading-placeholder" aria-hidden="true"></div>
    </n-spin>

    <BusinessAgentVersionsDrawer v-model:show="versionsVisible" :agent="agent" @changed="handleVersionChanged" />

    <n-modal
      :show="!!pending"
      preset="dialog"
      class="config-confirm-modal"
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
      <p v-if="pending?.kind === 'publish' && isDirty" class="confirm-note">
        {{ t('businessAgents.config.publishAutoSaveNote') }}
      </p>
    </n-modal>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref, watch, type Component } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import {
  NAlert,
  NButton,
  NForm,
  NFormItem,
  NIcon,
  NInput,
  NModal,
  NSelect,
  NSpace,
  NSpin,
  NSwitch,
  NTag,
  useMessage,
  type SelectGroupOption,
  type SelectOption,
} from 'naive-ui';
import {
  AlertCircleOutline,
  ArrowBackOutline,
  BookOutline,
  ChatbubbleEllipsesOutline,
  ChevronBackOutline,
  ChevronForwardOutline,
  ColorPaletteOutline,
  ConstructOutline,
  ExtensionPuzzleOutline,
  GitNetworkOutline,
  PersonOutline,
  PlayCircleOutline,
  RocketOutline,
  SaveOutline,
  SparklesOutline,
  StopCircleOutline,
  TimeOutline,
} from '@vicons/ionicons5';
import {
  disableBusinessAgent,
  enableBusinessAgent,
  fetchBusinessAgent,
  fetchBusinessAgentPlugins,
  fetchBusinessAgents,
  fetchBusinessAgentThemes,
  publishBusinessAgent,
  updateBusinessAgent,
  type BusinessAgent,
  type BusinessAgentPayload,
  type BusinessAgentPluginOption,
  type BusinessAgentSubAgent,
  type BusinessAgentTheme,
} from '@/api/business-agents';
import { fetchSkills, type SkillItem } from '@/api/skills';
import { fetchToolCatalog, fetchTools, type ExternalToolItem, type ToolCatalogItem } from '@/api/tools';
import { fetchModelInstances, fetchReasoningPresets, type ModelInstanceItem } from '@/api/models';
import { fetchDirectoryTree, type KnowledgeDirectoryNode } from '@/api/knowledge-directories';
import { t } from '@/composables/i18n';
import BusinessAgentVersionsDrawer from './BusinessAgentVersionsDrawer.vue';

type SectionKey = 'basic' | 'prompt' | 'skills' | 'tools' | 'subAgents' | 'knowledge' | 'plugins' | 'appearance';
type ConfirmKind = 'publish' | 'disable' | 'enable';

interface ConfigSection {
  key: SectionKey;
  labelKey: string;
  descKey: string;
  icon: Component;
}

interface ConfirmState {
  kind: ConfirmKind;
}

const sections: ConfigSection[] = [
  { key: 'basic', labelKey: 'businessAgents.config.nav.basic', descKey: 'businessAgents.config.desc.basic', icon: PersonOutline },
  { key: 'prompt', labelKey: 'businessAgents.config.nav.prompt', descKey: 'businessAgents.config.desc.prompt', icon: ChatbubbleEllipsesOutline },
  { key: 'skills', labelKey: 'businessAgents.config.nav.skills', descKey: 'businessAgents.config.desc.skills', icon: SparklesOutline },
  { key: 'tools', labelKey: 'businessAgents.config.nav.tools', descKey: 'businessAgents.config.desc.tools', icon: ConstructOutline },
  { key: 'subAgents', labelKey: 'businessAgents.config.nav.subAgents', descKey: 'businessAgents.config.desc.subAgents', icon: GitNetworkOutline },
  { key: 'knowledge', labelKey: 'businessAgents.config.nav.knowledge', descKey: 'businessAgents.config.desc.knowledge', icon: BookOutline },
  { key: 'plugins', labelKey: 'businessAgents.config.nav.plugins', descKey: 'businessAgents.config.desc.plugins', icon: ExtensionPuzzleOutline },
  { key: 'appearance', labelKey: 'businessAgents.config.nav.appearance', descKey: 'businessAgents.config.desc.appearance', icon: ColorPaletteOutline },
];

const KEY_RE = /^[a-z][a-z0-9_-]{1,47}$/;

const route = useRoute();
const router = useRouter();
const message = useMessage();

const pageRef = ref<HTMLElement | null>(null);
const panelRef = ref<HTMLElement | null>(null);
const loading = ref(false);
const loadError = ref('');
const saving = ref(false);
const publishing = ref(false);
const statusBusy = ref(false);
const optionsLoading = ref(false);
const agentsLoading = ref(false);
const agentsError = ref(false);
const formError = ref('');
const versionsVisible = ref(false);
const pending = ref<ConfirmState | null>(null);
const activeSection = ref<SectionKey>('basic');
const agent = ref<BusinessAgent | null>(null);
const agents = ref<BusinessAgent[]>([]);
const baseSnapshot = ref('');

const skills = ref<SkillItem[]>([]);
const tools = ref<ExternalToolItem[]>([]);
const toolCatalogItems = ref<ToolCatalogItem[]>([]);
const toolCatalogFailed = ref(false);
const models = ref<ModelInstanceItem[]>([]);
const directories = ref<KnowledgeDirectoryNode[]>([]);
const reasoningLevels = ref<string[]>([]);
const themes = ref<BusinessAgentTheme[]>([]);
const plugins = ref<BusinessAgentPluginOption[]>([]);
const themesError = ref(false);
const pluginsError = ref(false);

let loadSequence = 0;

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

const currentSection = computed<ConfigSection>(() => sections.find((item) => item.key === activeSection.value) || sections[0]);
const currentSectionIndex = computed(() => Math.max(0, sections.findIndex((item) => item.key === activeSection.value)));
const publishedVersion = computed(() => agent.value?.publishedVersion || 0);
const isDirty = computed(() => !!agent.value && editableSnapshot() !== baseSnapshot.value);
const displayName = computed(() => form.name.trim() || form.key || t('businessAgents.config.title'));
const versionText = computed(() =>
  publishedVersion.value > 0
    ? t('businessAgents.config.currentVersion', { version: publishedVersion.value })
    : t('businessAgents.version.none'),
);
const avatarImage = computed(() => {
  const icon = form.icon.trim();
  return /^(https?:\/\/|data:image\/|\/)/i.test(icon) ? icon : '';
});
const avatarGlyph = computed(() => {
  const icon = form.icon.trim();
  const chars = Array.from(icon);
  if (!avatarImage.value && chars.length && chars.length <= 4 && !/^[a-z0-9_-]+$/i.test(icon)) return icon;
  const source = form.name.trim() || form.key || 'A';
  return Array.from(source)[0]?.toUpperCase() || 'A';
});
const confirmBusy = computed(() => saving.value || publishing.value || statusBusy.value);

function editableSnapshot(): string {
  // `status` changes through publish/disable/enable and is not part of PATCH;
  // it must never make the editable form look dirty.
  const { status: _status, ...editable } = form;
  void _status;
  return JSON.stringify(editable);
}

function errorText(error: any): string {
  const detail = error?.response?.data?.detail;
  if (typeof detail === 'string' && detail) return detail;
  if (Array.isArray(detail)) return detail.map((item: any) => item?.msg || JSON.stringify(item)).join('; ');
  if (detail && typeof detail === 'object') return detail.message || detail.msg || JSON.stringify(detail);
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

function badgeFor(key: SectionKey): string | number {
  if (key === 'skills') return form.skillIds.length || '';
  if (key === 'subAgents') return form.subAgents.length || '';
  if (key === 'knowledge') return form.knowledgeBaseIds.length || '';
  if (key === 'plugins') return form.pluginIds.length || '';
  return '';
}

function scrollAlertIntoView(): void {
  void nextTick(() => {
    const el = pageRef.value?.querySelector('.config-form-alert') as HTMLElement | null;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    if (rect.top < 12 || rect.bottom > window.innerHeight - 12) {
      el.scrollIntoView({ block: 'center', behavior: 'smooth' });
    }
  });
}

function ensurePanelVisible(): void {
  void nextTick(() => {
    const el = panelRef.value;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    if (rect.top < 8 || rect.bottom > window.innerHeight) {
      el.scrollIntoView({ block: 'start', behavior: 'smooth' });
    }
  });
}

function selectSection(key: SectionKey): void {
  activeSection.value = key;
  formError.value = '';
  ensurePanelVisible();
}

function stepSection(delta: number): void {
  const next = sections[currentSectionIndex.value + delta];
  if (next) selectSection(next.key);
}

function fillForm(detail: BusinessAgent): void {
  form.key = detail.key || '';
  form.name = detail.name || '';
  form.description = detail.description || '';
  form.icon = detail.icon || '';
  form.themeId = detail.themeId || '';
  form.pluginIds = [...(detail.pluginIds || [])];
  form.instructions = detail.instructions || '';
  form.skillIds = [...(detail.skillIds || [])];
  form.defaultSkillId = detail.defaultSkillId || null;
  form.knowledgeBaseIds = [...(detail.knowledgeBaseIds || [])];
  form.knowledgeQaEnabled = !!detail.knowledgeQaEnabled;
  form.modelInstanceId = detail.modelInstanceId || null;
  form.toolAllowlist = [...(detail.toolAllowlist || [])];
  form.toolApproval = [...(detail.toolApproval || [])];
  form.subAgents = (detail.subAgents || []).map((item) => ({ key: item.key, description: item.description || '' }));
  form.cardsText = detail.cards?.length ? JSON.stringify(detail.cards, null, 2) : '';
  form.entryText = detail.entry && Object.keys(detail.entry).length ? JSON.stringify(detail.entry, null, 2) : '';
  form.reasoningLevel = detail.reasoningLevel || null;
  form.status = detail.status || 'draft';
  formError.value = '';
}

function applyAgent(detail: BusinessAgent): void {
  agent.value = detail;
  fillForm(detail);
  baseSnapshot.value = editableSnapshot();
}

async function loadOptions(): Promise<void> {
  optionsLoading.value = true;
  try {
    const [skillResult, toolResult, catalogResult, modelResult, directoryResult, presetResult, themeResult, pluginResult] = await Promise.allSettled([
      fetchSkills(),
      fetchTools(),
      fetchToolCatalog(),
      fetchModelInstances(),
      fetchDirectoryTree(),
      fetchReasoningPresets(),
      fetchBusinessAgentThemes(),
      fetchBusinessAgentPlugins(),
    ]);
    if (skillResult.status === 'fulfilled') skills.value = skillResult.value || [];
    if (toolResult.status === 'fulfilled') tools.value = toolResult.value || [];
    if (catalogResult.status === 'fulfilled') {
      toolCatalogItems.value = Array.isArray(catalogResult.value?.items) ? catalogResult.value.items : [];
      toolCatalogFailed.value = false;
    } else {
      toolCatalogItems.value = [];
      toolCatalogFailed.value = true;
    }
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

async function loadAgents(): Promise<void> {
  agentsLoading.value = true;
  agentsError.value = false;
  try {
    agents.value = (await fetchBusinessAgents()) || [];
  } catch {
    agentsError.value = true;
  } finally {
    agentsLoading.value = false;
  }
}

async function loadAgent(resetSection = false): Promise<void> {
  const id = String(route.params.id || '');
  if (resetSection) {
    activeSection.value = 'basic';
    formError.value = '';
    pending.value = null;
    versionsVisible.value = false;
  }
  if (!id) {
    agent.value = null;
    return;
  }
  const sequence = ++loadSequence;
  loading.value = true;
  loadError.value = '';
  try {
    const detail = await fetchBusinessAgent(id);
    if (sequence !== loadSequence || id !== String(route.params.id || '')) return;
    applyAgent(detail);
  } catch (error: any) {
    if (sequence !== loadSequence) return;
    agent.value = null;
    loadError.value = t('businessAgents.config.loadFailed', { reason: errorText(error) });
  } finally {
    if (sequence === loadSequence) loading.value = false;
  }
}

async function refreshAgentFromServer(preserveForm = false): Promise<BusinessAgent | null> {
  const id = agent.value?.id || String(route.params.id || '');
  if (!id) return null;
  try {
    const fresh = await fetchBusinessAgent(id);
    agent.value = fresh;
    if (preserveForm) form.status = fresh.status || 'draft';
    else applyAgent(fresh);
    return fresh;
  } catch (error: any) {
    formError.value = t('businessAgents.config.refreshFailed', { reason: errorText(error) });
    scrollAlertIntoView();
    return null;
  }
}

function goBack(): void {
  void router.push('/business-agents');
}

function openVersions(): void {
  if (!agent.value || confirmBusy.value) return;
  versionsVisible.value = true;
}

function openPipeline(): void {
  if (saving.value || publishing.value || statusBusy.value || loading.value) return;
  if (isDirty.value && !window.confirm('当前有未保存的修改，切换到流水线向导后会丢失，确定继续？')) return;
  void router.push({ name: 'BusinessAgentPipeline', params: { id: String(route.params.id || '') } });
}

async function handleVersionChanged(): Promise<void> {
  await refreshAgentFromServer(false);
  void loadAgents();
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

/* -------------------------------------------------------------------------- */
/* 统一工具目录（T-0107b）：基础工具 / 业务工具 / 插件工具                    */
/* -------------------------------------------------------------------------- */

/** 目录成功返回且非空时按统一目录展示；否则回退旧的 fetchTools() 列表。 */
const toolCatalogReady = computed(() => !toolCatalogFailed.value && toolCatalogItems.value.length > 0);

function catalogOptionText(value: unknown): string {
  return typeof value === 'string' ? value.trim() : '';
}

function uniqueCatalogNames(values: Array<string | null | undefined>): string[] {
  const seen = new Set<string>();
  const names: string[] = [];
  for (const raw of values) {
    const name = catalogOptionText(raw);
    if (!name || seen.has(name)) continue;
    seen.add(name);
    names.push(name);
  }
  return names;
}

function catalogDisplayValue(item: ToolCatalogItem): string {
  return catalogOptionText(item.label) || catalogOptionText(item.name) || item.key;
}

function baseToolOption(item: ToolCatalogItem): SelectOption {
  const display = catalogDisplayValue(item);
  const callName = catalogOptionText(item.allowlistName) || catalogOptionText(item.controlName) || item.key;
  // 目录里有些基础工具的中文 label 已经带英文调用名（如「外部搜索（web_search）」），不重复追加；
  // 「代码执行（沙箱）」这类中文补充说明不算调用名，仍补上真实的 allowlist 名。
  const hasAsciiCallName = /[（(][^（）()]*[A-Za-z][^（）()]*[）)]/.test(display);
  const label = !callName || display.includes(callName) || hasAsciiCallName ? display : `${display}（${callName}）`;
  return { label: label || callName || item.key, value: callName || item.key };
}

function businessToolOptions(item: ToolCatalogItem): SelectOption[] {
  const rawName = catalogOptionText(item.name) || item.key;
  const display = catalogOptionText(item.displayName) || catalogOptionText(item.label) || rawName;
  const names = uniqueCatalogNames([
    item.allowlistName,
    item.compiledName,
    ...(Array.isArray(item.compiledNames) ? item.compiledNames : []),
  ]);
  const targets = names.length ? names : [item.key];
  const baseLabel = display && rawName && display !== rawName ? `${display}（${rawName}）` : (display || rawName);
  // MCP 连接可能编译出多个调用名：每个调用名单独一项，勾选哪项就写入哪个 allowlist 值。
  if (targets.length === 1) return [{ label: baseLabel, value: targets[0] }];
  return targets.map((value) => ({ label: `${baseLabel} · ${value}`, value }));
}

function pluginToolOption(item: ToolCatalogItem): SelectOption {
  const display = catalogDisplayValue(item);
  const callName = catalogOptionText(item.compiledName) || catalogOptionText(item.name) || item.key;
  return {
    label: display && callName && display !== callName ? `${display}（${callName}）` : (display || callName),
    value: item.key,
    // 插件工具由插件绑定控制，仅展示说明，绝不能写入 allowlist。
    disabled: true,
  };
}

/** 业务工具分组名：businessGroup → 旧 category（非「业务工具」）→ 未分组。 */
function catalogBusinessGroup(item: ToolCatalogItem): string {
  const businessGroup = catalogOptionText(item.businessGroup);
  if (businessGroup) return businessGroup;
  const category = catalogOptionText(item.category);
  if (category && category !== '业务工具') return category;
  return '未分组';
}

const toolCatalogGroups = computed(() => {
  const base: SelectOption[] = [];
  const business: SelectOption[] = [];
  const plugin: SelectOption[] = [];
  const businessGroups = new Map<string, { key: string; label: string; children: SelectOption[] }>();
  for (const item of toolCatalogItems.value) {
    if (item.layer === 'base') base.push(baseToolOption(item));
    else if (item.layer === 'business') {
      const options = businessToolOptions(item);
      business.push(...options);
      const name = catalogBusinessGroup(item);
      let group = businessGroups.get(name);
      if (!group) {
        group = { key: `business:${name}`, label: `业务工具 · ${name}`, children: [] };
        businessGroups.set(name, group);
      }
      group.children.push(...options);
    } else plugin.push(pluginToolOption(item));
  }
  return { base, business, businessGroups: [...businessGroups.values()], plugin };
});

const pluginSavedNames = computed(() => {
  const set = new Set<string>();
  for (const item of toolCatalogItems.value) {
    if (item.layer !== 'plugin') continue;
    for (const value of [item.name, item.compiledName, ...(item.compiledNames || [])]) {
      const text = catalogOptionText(value);
      if (text) set.add(text);
    }
  }
  return set;
});

function savedToolOption(name: string): SelectOption {
  if (pluginSavedNames.value.has(name)) {
    return { label: `${name}（插件工具 · 由插件绑定控制，无需 allowlist）`, value: name };
  }
  return { label: `${name}（已保存，未在目录）`, value: name };
}

const toolAllowlistOptions = computed<Array<SelectOption | SelectGroupOption>>(() => {
  if (!toolCatalogReady.value) {
    const options = [...toolOptions.value];
    // 保持旧行为：已保存但不在列表里的名称仍可显示、可移除。
    for (const name of form.toolAllowlist) {
      if (!options.some((option) => option.value === name)) options.push({ label: name, value: name });
    }
    return options;
  }
  const { base, business, businessGroups, plugin } = toolCatalogGroups.value;
  const groups: SelectGroupOption[] = [];
  if (base.length) groups.push({ type: 'group', key: 'base', label: '基础工具（平台内置）', children: base });
  for (const group of businessGroups) {
    groups.push({ type: 'group', key: group.key, label: group.label, children: group.children });
  }
  if (plugin.length) {
    groups.push({ type: 'group', key: 'plugin', label: '插件工具（由插件管理，无需加入 allowlist）', children: plugin });
  }
  const covered = new Set<string>();
  for (const option of [...base, ...business, ...plugin]) covered.add(String(option.value));
  const unknown: SelectOption[] = [];
  for (const name of form.toolAllowlist) {
    if (!name || covered.has(name)) continue;
    covered.add(name);
    unknown.push(savedToolOption(name));
  }
  if (unknown.length) groups.push({ type: 'group', key: 'saved', label: '已保存的其它名称（插件工具名 / 目录外）', children: unknown });
  return groups;
});

const toolApprovalOptions = computed<SelectOption[]>(() => {
  if (!toolCatalogReady.value) {
    const options = [...toolOptions.value];
    // 保持旧行为：已保存但不在列表里的名称仍可显示、可移除。
    for (const name of form.toolApproval) {
      if (!options.some((option) => option.value === name)) options.push({ label: name, value: name });
    }
    return options;
  }
  // 审批只针对可编译的工具（基础 + 业务）；插件工具不参与 allowlist / 审批。
  const { base, business } = toolCatalogGroups.value;
  const options: SelectOption[] = [...base, ...business];
  const covered = new Set<string>();
  for (const option of options) covered.add(String(option.value));
  for (const name of form.toolApproval) {
    if (!name || covered.has(name)) continue;
    covered.add(name);
    options.push(savedToolOption(name));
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
  const selfId = agent.value?.id;
  const bound = new Set(form.subAgents.map((item) => item.key));
  return agents.value
    .filter((item) => item.key && item.id !== selfId)
    .map((item) => {
      const usable = item.status === 'active' && item.publishedVersion > 0;
      const suffix = usable
        ? ''
        : ` · ${statusLabel(item.status)}${item.publishedVersion > 0 ? '' : ` / ${t('businessAgents.version.none')}`}`;
      return { label: `${item.name} (${item.key})${suffix}`, value: item.key, disabled: !usable && !bound.has(item.key) };
    });
});

const subAgentKeys = computed<string[]>(() => form.subAgents.map((item) => item.key));

function updateSubAgentKeys(keys: string[] | null): void {
  const next = keys || [];
  form.subAgents = next.map((key) => {
    const existing = form.subAgents.find((item) => item.key === key);
    if (existing) return existing;
    const target = agents.value.find((item) => item.key === key);
    return { key, description: (target?.description || '').slice(0, 500) };
  });
}

function fail(message: string, section?: SectionKey): null {
  if (section) activeSection.value = section;
  formError.value = message;
  scrollAlertIntoView();
  return null;
}

function buildPayload(): BusinessAgentPayload | null {
  formError.value = '';
  const key = form.key.trim();
  if (!KEY_RE.test(key)) return fail(t('businessAgents.form.keyInvalid'), 'basic');
  const name = form.name.trim();
  if (!name) return fail(t('businessAgents.form.nameRequired'), 'basic');

  let cards: Array<Record<string, any>> = [];
  if (form.cardsText.trim()) {
    try {
      const parsed = JSON.parse(form.cardsText);
      if (
        !Array.isArray(parsed) ||
        parsed.some((card) => !card || typeof card !== 'object' || Array.isArray(card) || !String(card.type || '').trim())
      ) {
        return fail(t('businessAgents.form.cardsInvalid'), 'appearance');
      }
      cards = parsed;
    } catch {
      return fail(t('businessAgents.form.cardsInvalid'), 'appearance');
    }
  }

  let entry: Record<string, any> = {};
  if (form.entryText.trim()) {
    try {
      const parsed = JSON.parse(form.entryText);
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
        return fail(t('businessAgents.form.entryInvalid'), 'appearance');
      }
      entry = parsed;
    } catch {
      return fail(t('businessAgents.form.entryInvalid'), 'appearance');
    }
  }

  const skillIds = [...new Set(form.skillIds.filter(Boolean))];
  const defaultSkillId = form.defaultSkillId || '';
  if (defaultSkillId && !skillIds.includes(defaultSkillId)) {
    return fail(t('businessAgents.form.defaultSkillInvalid'), 'skills');
  }

  const subAgents = form.subAgents
    .filter((item) => item.key && item.key !== key)
    .map((item) => ({ key: item.key, description: (item.description || '').trim().slice(0, 500) }));

  // PATCH intentionally carries the complete editable configuration so sections
  // that are not currently visible are never cleared by a save.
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

async function persistForm(announce = true): Promise<BusinessAgent | null> {
  if (!agent.value || saving.value) return null;
  const payload = buildPayload();
  if (!payload) return null;
  saving.value = true;
  try {
    const saved = await updateBusinessAgent(agent.value.id, payload);
    applyAgent(saved);
    if (announce) message.success(t('businessAgents.msg.updated'));
    return saved;
  } catch (error: any) {
    formError.value = t('businessAgents.msg.actionFailed', { reason: errorText(error) });
    scrollAlertIntoView();
    return null;
  } finally {
    saving.value = false;
  }
}

async function save(): Promise<void> {
  if (!agent.value || saving.value || publishing.value || statusBusy.value) return;
  await persistForm(true);
}

function ask(kind: ConfirmKind): void {
  if (!agent.value || saving.value || publishing.value || statusBusy.value) return;
  pending.value = { kind };
}

const confirmTitle = computed(() => {
  const kind = pending.value?.kind;
  if (kind === 'publish') return t('businessAgents.publishConfirmTitle');
  if (kind === 'disable') return t('businessAgents.disableConfirmTitle');
  if (kind === 'enable') return t('businessAgents.enableConfirmTitle');
  return '';
});

const confirmText = computed(() => {
  const current = pending.value;
  if (!current || !agent.value) return '';
  if (current.kind === 'publish') {
    return t('businessAgents.publishConfirm', { version: (agent.value.publishedVersion || 0) + 1 });
  }
  if (current.kind === 'disable') return t('businessAgents.disableConfirm', { key: agent.value.key });
  return t('businessAgents.enableConfirm', { key: agent.value.key });
});

const confirmPositiveType = computed<'primary' | 'warning' | 'error'>(() => {
  return pending.value?.kind === 'disable' ? 'warning' : 'primary';
});

function handleConfirmVisible(value: boolean): void {
  if (!value && !confirmBusy.value) pending.value = null;
}

async function confirmAction(): Promise<void> {
  const current = pending.value;
  const currentAgent = agent.value;
  if (!current || !currentAgent || confirmBusy.value) return;

  if (current.kind === 'publish') {
    publishing.value = true;
    try {
      if (isDirty.value) {
        const saved = await persistForm(false);
        if (!saved) {
          pending.value = null;
          return;
        }
      }
      const result = await publishBusinessAgent(currentAgent.id);
      message.success(t('businessAgents.msg.published', { version: result.publishedVersion }));
      pending.value = null;
      const fresh = await refreshAgentFromServer(false);
      if (!fresh) {
        agent.value = { ...currentAgent, status: 'active', publishedVersion: result.publishedVersion };
        form.status = 'active';
      }
      void loadAgents();
    } catch (error: any) {
      const reason = t('businessAgents.msg.actionFailed', { reason: errorText(error) });
      formError.value = reason;
      message.error(reason);
      pending.value = null;
      scrollAlertIntoView();
    } finally {
      publishing.value = false;
    }
    return;
  }

  statusBusy.value = true;
  try {
    if (current.kind === 'disable') {
      const updated = await disableBusinessAgent(currentAgent.id);
      agent.value = updated;
      form.status = updated.status || 'disabled';
      message.success(t('businessAgents.msg.disabled'));
    } else {
      const result = await enableBusinessAgent(currentAgent);
      let updated = result.agent;
      if (!updated) updated = await fetchBusinessAgent(currentAgent.id);
      agent.value = updated;
      form.status = updated.status || 'active';
      message.success(
        result.via === 'activate'
          ? t('businessAgents.msg.enabledViaActivate', { version: updated.publishedVersion })
          : t('businessAgents.msg.enabled'),
      );
    }
    pending.value = null;
    void loadAgents();
  } catch (error: any) {
    const reason = t('businessAgents.msg.actionFailed', { reason: errorText(error) });
    formError.value = reason;
    message.error(reason);
    pending.value = null;
    scrollAlertIntoView();
  } finally {
    statusBusy.value = false;
  }
}

watch(
  () => [...form.skillIds],
  (ids) => {
    if (form.defaultSkillId && !ids.includes(form.defaultSkillId)) form.defaultSkillId = null;
  },
);

watch(
  () => String(route.params.id || ''),
  (next, previous) => {
    if (next && next !== previous) void loadAgent(true);
  },
);

onMounted(() => {
  void loadAgent(true);
  void loadOptions();
  void loadAgents();
});
</script>

<style scoped>
.agent-config-page {
  min-height: calc(100vh - 120px);
  padding: 4px 0 28px;
  color: #17233d;
}
.agent-config-shell {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-width: 0;
}
.config-topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px 18px;
  flex-wrap: wrap;
  padding: 16px 20px;
  border: 1px solid #e6ebf5;
  border-radius: 16px;
  background:
    radial-gradient(circle at 92% -40%, rgba(45, 99, 255, 0.12), transparent 52%),
    linear-gradient(180deg, #ffffff, #f8faff);
  box-shadow: 0 6px 20px rgba(16, 38, 84, 0.05);
}
.topbar-main {
  display: flex;
  align-items: center;
  gap: 12px;
  flex: 1 1 360px;
  min-width: 0;
}
.config-back-btn {
  flex: none;
  border-radius: 9px;
}
.config-avatar {
  flex: none;
  width: 42px;
  height: 42px;
  border-radius: 12px;
  display: grid;
  place-items: center;
  overflow: hidden;
  background: linear-gradient(135deg, #3b74ff, #7da3ff);
  color: #ffffff;
  font-size: 20px;
  font-weight: 700;
  line-height: 1;
  box-shadow: 0 6px 14px rgba(45, 99, 255, 0.24);
}
.config-avatar img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.topbar-title {
  flex: 1 1 auto;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.topbar-title-line {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  flex-wrap: wrap;
}
.config-name {
  margin: 0;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: #0f1f45;
  font-size: 20px;
  line-height: 1.3;
  font-weight: 800;
}
.topbar-meta {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  min-width: 0;
  color: #66758f;
  font-size: 12px;
  line-height: 1.5;
}
.config-key {
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  padding: 1px 7px;
  border-radius: 5px;
  background: rgba(128, 128, 128, 0.1);
  color: #41577f;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11.5px;
}
.config-version-pill {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 1px 8px;
  border-radius: 999px;
  background: #eef3ff;
  color: #3458b5;
  font-size: 12px;
  font-weight: 600;
  line-height: 20px;
}
.config-version-pill .n-icon {
  font-size: 13px;
}
.config-version-pill-none {
  background: #f1f4f9;
  color: #7a8797;
  font-weight: 500;
}
.topbar-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: 0 0 auto;
  flex-wrap: wrap;
}
.topbar-actions :deep(.n-button) {
  border-radius: 9px;
}
.config-workspace {
  display: grid;
  grid-template-columns: 236px minmax(0, 1fr);
  gap: 16px;
  align-items: start;
  min-width: 0;
}
.config-nav-card {
  position: sticky;
  top: 12px;
  padding: 14px 10px 12px;
  border: 1px solid #e6ebf5;
  border-radius: 16px;
  background: #ffffff;
  box-shadow: 0 6px 20px rgba(16, 38, 84, 0.05);
}
.config-nav-heading {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 2px 10px 10px;
}
.config-nav-title {
  color: #26344f;
  font-size: 13px;
  font-weight: 700;
}
.config-nav-subtitle {
  color: #8593a8;
  font-size: 11px;
}
.config-nav-list {
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.config-nav-item {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 9px 10px;
  border: 1px solid transparent;
  border-radius: 10px;
  background: transparent;
  color: #3b4d6d;
  font-family: inherit;
  font-size: 13px;
  font-weight: 600;
  line-height: 1.35;
  text-align: left;
  cursor: pointer;
  transition:
    background-color 0.16s ease,
    border-color 0.16s ease,
    color 0.16s ease;
}
.config-nav-item:hover {
  background: #f4f7ff;
  color: #2149b5;
}
.config-nav-item:focus-visible {
  outline: 2px solid #7da3ff;
  outline-offset: 1px;
}
.config-nav-item.is-active {
  border-color: #cfe0ff;
  background: linear-gradient(90deg, #ecf3ff 0%, #f6f9ff 100%);
  color: #1d48c2;
  box-shadow: inset 3px 0 0 #366aff;
}
.config-nav-icon {
  flex: none;
  width: 28px;
  height: 28px;
  border-radius: 8px;
  display: grid;
  place-items: center;
  background: #f1f5ff;
  color: #5872b3;
  font-size: 16px;
  transition:
    background-color 0.16s ease,
    color 0.16s ease;
}
.config-nav-item.is-active .config-nav-icon {
  background: #366aff;
  color: #ffffff;
  box-shadow: 0 4px 10px rgba(54, 106, 255, 0.25);
}
.config-nav-label {
  flex: 1 1 auto;
  min-width: 0;
  overflow-wrap: anywhere;
}
.config-nav-badge {
  flex: none;
  min-width: 22px;
  padding: 0 7px;
  border-radius: 999px;
  background: #e9f0ff;
  color: #3458b5;
  font-size: 11px;
  line-height: 20px;
  text-align: center;
  font-weight: 700;
}
.config-nav-item.is-active .config-nav-badge {
  background: #ffffff;
}
.config-nav-tip {
  margin-top: 12px;
  padding: 12px 10px 2px;
  border-top: 1px solid #edf1f8;
}
.config-nav-tip-title {
  margin-bottom: 5px;
  color: #41577f;
  font-size: 12px;
  font-weight: 700;
}
.config-nav-tip-line {
  margin: 0 0 5px;
  color: #7a8797;
  font-size: 11.5px;
  line-height: 1.55;
}
.config-main {
  min-width: 0;
}
.config-panel {
  display: flex;
  flex-direction: column;
  min-width: 0;
  padding: 22px 24px 18px;
  border: 1px solid #e6ebf5;
  border-radius: 16px;
  background: #ffffff;
  box-shadow: 0 6px 20px rgba(16, 38, 84, 0.05);
  scroll-margin-top: 14px;
}
.panel-header {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding-bottom: 16px;
  margin-bottom: 18px;
  border-bottom: 1px solid #edf1f8;
}
.panel-icon {
  flex: none;
  width: 40px;
  height: 40px;
  border-radius: 12px;
  display: grid;
  place-items: center;
  background: linear-gradient(135deg, #eef4ff, #e3ecff);
  color: #366aff;
  font-size: 20px;
}
.panel-heading {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.panel-kicker {
  color: #84a0e8;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.08em;
}
.panel-title {
  margin: 0;
  color: #0f1f45;
  font-size: 18px;
  line-height: 1.35;
  font-weight: 800;
}
.panel-desc {
  margin: 0;
  color: #66758f;
  font-size: 12.5px;
  line-height: 1.6;
}
.config-form-alert {
  margin-bottom: 16px;
  border-radius: 10px;
}
.config-form {
  min-width: 0;
}
.config-section {
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.field-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 18px;
}
.field-block {
  display: flex;
  flex-direction: column;
  gap: 7px;
  min-width: 0;
  margin-bottom: 20px;
}
.field-block :deep(.n-form-item) {
  margin-bottom: 0;
}
.field-block :deep(.n-form-item-label) {
  padding-bottom: 0;
  color: #26344f;
  font-size: 13px;
  font-weight: 600;
}
.field-hint {
  margin: 0;
  color: #7a8797;
  font-size: 12px;
  line-height: 1.6;
}
.field-hint-error {
  color: #c4374d;
}
.tool-binding-hint {
  margin-bottom: 14px;
}
.label-with-badge {
  display: inline-flex;
  align-items: center;
  gap: 7px;
}
.readonly-badge {
  display: inline-flex;
  align-items: center;
  padding: 0 7px;
  border-radius: 999px;
  background: #f0f3f8;
  color: #7a8797;
  font-size: 10.5px;
  line-height: 18px;
  font-weight: 600;
}
.config-key-input :deep(input) {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}
.config-instructions-input :deep(textarea) {
  font-size: 13px;
  line-height: 1.75;
}
.mono-input :deep(textarea) {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  line-height: 1.65;
}
.switch-row {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 34px;
}
.switch-state {
  color: #7a8797;
  font-size: 12px;
}
.switch-state-on {
  color: #0f9964;
  font-weight: 600;
}
.sub-agent-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: -6px;
  margin-bottom: 16px;
}
.sub-agent-list-title {
  color: #41577f;
  font-size: 12px;
  font-weight: 700;
}
.sub-agent-row {
  display: grid;
  grid-template-columns: minmax(120px, 200px) minmax(0, 1fr);
  gap: 10px;
  align-items: center;
}
.sub-agent-key {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  padding: 5px 9px;
  border-radius: 7px;
  background: #f3f6fb;
  color: #3458b5;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
}
.panel-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  margin-top: 4px;
  padding-top: 16px;
  border-top: 1px solid #edf1f8;
}
.panel-footer :deep(.n-button) {
  border-radius: 9px;
}
.panel-footer-hint {
  flex: 1 1 auto;
  text-align: center;
  color: #8593a8;
  font-size: 12px;
}
.config-unavailable {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  padding: 64px 24px;
  border: 1px solid #e6ebf5;
  border-radius: 16px;
  background: #ffffff;
  text-align: center;
  box-shadow: 0 6px 20px rgba(16, 38, 84, 0.05);
}
.config-unavailable-icon {
  width: 52px;
  height: 52px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  background: #fff2f4;
  color: #d03050;
  font-size: 26px;
}
.config-unavailable h1 {
  margin: 4px 0 0;
  color: #0f1f45;
  font-size: 18px;
  font-weight: 800;
}
.config-unavailable p {
  max-width: 520px;
  margin: 0;
  color: #66758f;
  font-size: 13px;
  line-height: 1.65;
  overflow-wrap: anywhere;
}
.config-loading-placeholder {
  min-height: 360px;
}
.confirm-text {
  line-height: 1.7;
  white-space: pre-wrap;
}
.confirm-note {
  margin: 8px 0 0;
  color: #7a8797;
  font-size: 12px;
  line-height: 1.6;
}
@media (max-width: 1080px) {
  .config-workspace {
    grid-template-columns: 210px minmax(0, 1fr);
  }
}
@media (max-width: 900px) {
  .config-workspace {
    grid-template-columns: 1fr;
  }
  .config-nav-card {
    position: static;
    padding: 12px 10px 10px;
  }
  .config-nav-list {
    flex-direction: row;
    overflow-x: auto;
    gap: 6px;
    padding-bottom: 4px;
  }
  .config-nav-item {
    flex: 0 0 auto;
    width: auto;
    padding: 8px 11px;
  }
  .config-nav-item.is-active {
    box-shadow: inset 0 -3px 0 #366aff;
  }
  .config-nav-icon {
    width: 24px;
    height: 24px;
    border-radius: 7px;
    font-size: 14px;
  }
  .config-nav-tip {
    display: none;
  }
}
@media (max-width: 680px) {
  .config-topbar {
    padding: 14px;
    border-radius: 14px;
  }
  .config-panel {
    padding: 18px 16px 14px;
    border-radius: 14px;
  }
  .topbar-actions {
    width: 100%;
  }
  .config-name {
    white-space: normal;
    overflow-wrap: anywhere;
  }
  .field-grid {
    grid-template-columns: 1fr;
  }
  .sub-agent-row {
    grid-template-columns: 1fr;
  }
  .panel-footer-hint {
    flex-basis: 100%;
    order: 3;
    text-align: left;
  }
}
</style>
