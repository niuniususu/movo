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
                    <n-alert v-if="packMeta" type="info" :bordered="false" class="pack-prompt-alert">
                      <strong>提示词由业务包生成，是唯一生效版本。</strong>
                      当前 Agent 由业务包「{{ packMeta.packId }}」v{{ packMeta.packVersion }}（{{ packMeta.mode === 'custom' ? '自定义流程' : '基础 Agent 组合' }}）管理：这里的提示词就是运行时的最终系统提示词，没有另一份「未编译」提示词。要改提示词，请到业务包工作台修改阶段指令 / 业务约束后重新「应用并发布」。
                      <a class="pack-prompt-link" href="#" @click.prevent="goPackWorkbench">去业务包工作台 →</a>
                    </n-alert>
                    <n-form-item :label="t('businessAgents.form.instructions')">
                      <n-input
                        v-model:value="form.instructions"
                        class="config-instructions-input"
                        type="textarea"
                        :readonly="!!packMeta"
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
                  <KnowledgeBindingHealth :fields="form" data-testid="knowledge-binding-health-tools" />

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
                  <KnowledgeBindingHealth :fields="form" data-testid="knowledge-binding-health-knowledge" />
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

                <!-- 流程与界面 -->
                <div v-else-if="activeSection === 'flows'" class="config-section flows-section" data-section-body="flows">
                  <n-alert type="info" :bordered="false" class="flows-intro">
                    流程 = 用户完成一件事要经过的几个阶段。每个阶段由一次「工具返回结果 → 弹出界面」的绑定触发：先在这里看全每个流程的所有阶段，再点阶段或绑定修改。改完点右上角「保存」写入草稿，点「发布」才会在对话中生效。
                    <span class="flows-intro-note">注意：插件工具直接返回的界面（例如路书插件的 travel_plan_form）不经过这里的绑定，对应阶段会显示「尚未绑定触发工具」，属正常。</span>
                  </n-alert>

                  <div class="flows-stats" data-flows-stats>
                    <span class="flows-stat"><strong>{{ form.flows.length }}</strong> 个流程</span>
                    <span class="flows-stat"><strong>{{ totalStageCount }}</strong> 个阶段</span>
                    <span class="flows-stat"><strong>{{ agentPages.length }}</strong> 个界面</span>
                    <span class="flows-stat"><strong>{{ form.uiBindings.length }}</strong> 条绑定</span>
                  </div>

                  <!-- AI 生成流程 -->
                  <section class="flows-block ai-flow-card" data-ai-flow>
                    <header class="flows-block-head">
                      <div class="flows-block-heading">
                        <h3 class="flows-block-title">AI 生成流程</h3>
                        <p class="flows-block-desc">用一两句话描述业务需求，AI 会结合本 Agent 的页面和工具，给出流程、界面绑定，以及还缺哪些 UI 或工具。生成的是建议：点「应用到草稿」后仍可修改，保存/发布后才生效。</p>
                      </div>
                    </header>
                    <div class="ai-flow-input-row">
                      <n-input
                        v-model:value="aiFlow.intent"
                        class="ai-flow-intent"
                        type="textarea"
                        :autosize="{ minRows: 2, maxRows: 5 }"
                        maxlength="4000"
                        placeholder="例如：用户想投标，先填投标需求表单，然后编制与审校，确认审校后生成投标书。"
                      />
                      <n-button type="primary" class="ai-flow-run-btn" :loading="aiFlow.loading" :disabled="aiFlow.loading" @click="runAiFlowSuggest">
                        {{ aiFlow.loading ? 'AI 正在分析…' : '让 AI 生成流程建议' }}
                      </n-button>
                    </div>
                    <p v-if="aiFlow.error" class="field-hint field-hint-error ai-flow-error" data-ai-flow-error>{{ aiFlow.error }}</p>
                    <div v-if="aiFlow.result?.proposal" class="ai-flow-result" data-ai-flow-result>
                      <p v-if="aiFlow.result.proposal.rationale" class="ai-flow-rationale">AI 理由：{{ aiFlow.result.proposal.rationale }}</p>
                      <div v-if="aiFlow.result.proposal.flows.length" class="ai-flow-block" data-ai-proposed-flows>
                        <div class="ai-flow-block-title">建议的流程（{{ aiFlow.result.proposal.flows.length }} 个）</div>
                        <div v-for="(flow, fi) in aiFlow.result.proposal.flows" :key="`ai-flow-${fi}`" class="ai-flow-flow">
                          <div class="ai-flow-flow-title">{{ flow.title }} <code>{{ flow.id }}</code></div>
                          <div class="stage-track">
                            <template v-for="(step, si) in flow.steps" :key="`ai-step-${fi}-${si}`">
                              <div class="stage-card stage-card--readonly" :class="`stage-card--${stageKind(step)}`">
                                <span class="stage-card-top">
                                  <span class="stage-num">{{ si + 1 }}</span>
                                  <span class="stage-type">{{ stageTypeLabel(step.type) }}</span>
                                </span>
                                <span class="stage-card-title">{{ stageTitle(step) }}</span>
                                <span v-if="stageTarget(step)" class="stage-card-target">{{ stageTarget(step) }}</span>
                              </div>
                              <span v-if="si < flow.steps.length - 1" class="stage-arrow" aria-hidden="true">→</span>
                            </template>
                          </div>
                        </div>
                      </div>
                      <div v-if="aiFlow.result.proposal.uiBindings.length" class="ai-flow-block" data-ai-proposed-bindings>
                        <div class="ai-flow-block-title">建议的界面绑定（{{ aiFlow.result.proposal.uiBindings.length }} 条）</div>
                        <div v-for="(binding, bi) in aiFlow.result.proposal.uiBindings" :key="`ai-bind-${bi}`" class="ai-flow-binding">
                          <span class="ai-flow-binding-tool">{{ toolLabel(binding.tool) }}</span>
                          <span class="ai-flow-binding-when">{{ whenLabel(binding.when) }}</span>
                          <span class="stage-arrow" aria-hidden="true">→</span>
                          <span>{{ directiveLabel(binding) }}</span>
                        </div>
                      </div>
                      <div v-if="aiFlow.result.proposal.recommendedTools.length" class="ai-flow-block" data-ai-recommended-tools>
                        <div class="ai-flow-block-title">建议加入白名单的工具（{{ aiFlow.result.proposal.recommendedTools.length }} 个）</div>
                        <div class="ai-flow-tags">
                          <span v-for="tool in aiFlow.result.proposal.recommendedTools" :key="tool" class="ai-flow-tag">{{ toolLabel(tool) }} <code>{{ tool }}</code></span>
                        </div>
                      </div>
                      <div v-if="aiFlow.result.proposal.newUiNeeds.length" class="ai-flow-block ai-flow-gaps" data-ai-new-ui>
                        <div class="ai-flow-block-title">需要新建的 UI（{{ aiFlow.result.proposal.newUiNeeds.length }} 个）</div>
                        <div v-for="(need, ni) in aiFlow.result.proposal.newUiNeeds" :key="`ai-need-${ni}`" class="ai-flow-gap">
                          <div>
                            <span class="page-kind-badge" :class="need.kind === 'component' ? 'page-kind--component' : 'page-kind--form'">{{ need.kind === 'component' ? '交互组件' : '表单' }}</span>
                            <strong class="ai-flow-gap-title">{{ need.title }}</strong>
                            <span class="ai-flow-gap-purpose">{{ need.purpose }}</span>
                          </div>
                          <div v-if="need.fields.length" class="field-hint">字段：{{ need.fields.join('；') }}</div>
                          <div v-if="need.actions.length" class="field-hint">动作：{{ need.actions.map((a) => a.label || a.name).join('、') }}</div>
                        </div>
                        <p class="field-hint">当前 Agent 的页面里没有匹配的 UI：建好页面并绑定到本 Agent（流水线向导 → 绑定 UI / UI 组件库）后，再让 AI 生成一次。</p>
                      </div>
                      <div v-if="aiFlow.result.proposal.missingTools.length" class="ai-flow-block" data-ai-missing-tools>
                        <div class="ai-flow-block-title">缺少的工具（{{ aiFlow.result.proposal.missingTools.length }} 个）</div>
                        <div v-for="(item, mi) in aiFlow.result.proposal.missingTools" :key="`ai-missing-${mi}`" class="ai-flow-gap">
                          <strong class="ai-flow-gap-title">{{ item.need }}</strong>
                          <span class="ai-flow-gap-purpose">{{ item.reason }}</span>
                        </div>
                      </div>
                      <div v-if="aiFlow.result.proposal.questions.length" class="ai-flow-block" data-ai-questions>
                        <div class="ai-flow-block-title">建议先确认的问题</div>
                        <ul class="ai-flow-questions">
                          <li v-for="(question, qi) in aiFlow.result.proposal.questions" :key="`ai-q-${qi}`">{{ question }}</li>
                        </ul>
                      </div>
                      <div v-if="aiFlow.result.warnings?.length" class="ai-flow-block ai-flow-warnings">
                        <div class="ai-flow-block-title">已自动忽略不合法的建议</div>
                        <ul class="ai-flow-questions">
                          <li v-for="(warning, wi) in aiFlow.result.warnings" :key="`ai-w-${wi}`">{{ warning }}</li>
                        </ul>
                      </div>
                      <div class="ai-flow-apply-row">
                        <template v-if="!aiFlow.confirmApply">
                          <n-button type="primary" size="small" class="ai-flow-apply-btn" @click="askApplyAiFlow">应用到草稿</n-button>
                          <span class="field-hint">只改草稿：替换现有流程与绑定，并加入建议的工具；点右上角「保存」/「发布」才持久化/生效。</span>
                        </template>
                        <template v-else>
                          <span class="ai-flow-confirm-text">
                            将用 AI 建议替换现有 {{ form.flows.length }} 个流程、{{ form.uiBindings.length }} 条绑定<template v-if="aiExtraTools.length">，并把 {{ aiExtraTools.length }} 个工具加入白名单</template>。只改草稿。
                          </span>
                          <n-button type="primary" size="small" class="ai-flow-apply-confirm" @click="applyAiFlowProposal">确认替换</n-button>
                          <n-button size="small" secondary @click="aiFlow.confirmApply = false">取消</n-button>
                        </template>
                      </div>
                    </div>
                  </section>

                  <!-- 流程与阶段 -->
                  <section class="flows-block" data-flows-block="flows">
                    <header class="flows-block-head">
                      <div class="flows-block-heading">
                        <h3 class="flows-block-title">流程与阶段</h3>
                        <p class="flows-block-desc">一个流程就是一条从左到右的阶段轨道；点任意阶段卡，在下方修改它的标题、类型和目标页面。</p>
                      </div>
                      <n-button secondary size="small" class="flows-add-flow-btn" @click="addFlow">
                        <template #icon><n-icon :component="AddOutline" /></template>
                        新建流程
                      </n-button>
                    </header>

                    <div v-if="!form.flows.length" class="flows-empty" data-flows-empty>
                      还没有流程。没有流程时界面仍可由绑定直接弹出，但对话里不会出现「第 N 步 / 共 M 步」的流程进度。点「新建流程」开始。
                    </div>

                    <article v-for="(flow, fi) in form.flows" :key="`flow-${fi}`" class="flow-card" :data-flow-card="flow.id">
                      <header class="flow-card-head">
                        <div class="flow-card-title-row">
                          <span class="flow-card-index">流程 {{ fi + 1 }}</span>
                          <h4 class="flow-card-title">{{ flow.title || '（未命名流程）' }}</h4>
                          <code class="flow-card-id">{{ flow.id || '（缺少 ID）' }}</code>
                          <span class="flow-card-count">{{ flow.steps.length }} 个阶段</span>
                        </div>
                        <div class="flow-card-actions">
                          <n-button text size="small" type="primary" class="flow-rename-btn" @click="startRenameFlow(fi)">
                            <template #icon><n-icon :component="CreateOutline" /></template>
                            重命名
                          </n-button>
                          <n-button text size="small" type="error" class="flow-delete-btn" @click="removeFlow(fi)">
                            <template #icon><n-icon :component="TrashOutline" /></template>
                            删除流程
                          </n-button>
                        </div>
                      </header>

                      <div v-if="flowRename.index === fi" class="flow-rename-row" data-flow-rename>
                        <n-input v-model:value="flowRename.title" size="small" class="flow-rename-title" maxlength="120" placeholder="流程名称，例如：标书编制" />
                        <n-input v-model:value="flowRename.id" size="small" class="flow-rename-id" maxlength="48" placeholder="流程 ID，例如：bid" />
                        <n-button size="small" type="primary" class="flow-rename-save" @click="finishRenameFlow(fi)">确定</n-button>
                        <n-button size="small" secondary class="flow-rename-cancel" @click="flowRename.index = -1">取消</n-button>
                      </div>
                      <p v-if="flowRename.index === fi" class="field-hint flow-rename-hint">
                        流程 ID 用于运行记录：小写字母开头，只能含小写字母、数字、下划线、短横线（2–48 位）。改 ID 后旧运行记录不会跟随。
                      </p>

                      <div class="stage-track" role="list" :aria-label="`${flow.title || flow.id} 的阶段`">
                        <template v-for="(step, si) in flow.steps" :key="`step-${si}`">
                          <div class="stage-item" role="listitem">
                            <button
                              type="button"
                              class="stage-card"
                              :class="[`stage-card--${stageKind(step)}`, { 'is-selected': selectedStage.flow === fi && selectedStage.step === si }]"
                              :data-stage-card="`${flow.id}:${si}`"
                              :data-stage-type="step.type"
                              :aria-pressed="selectedStage.flow === fi && selectedStage.step === si"
                              @click="selectStage(fi, si)"
                            >
                              <span class="stage-card-top">
                                <span class="stage-num">{{ si + 1 }}</span>
                                <span class="stage-type">{{ stageTypeLabel(step.type) }}</span>
                                <span v-if="step.optional" class="stage-optional">可选</span>
                              </span>
                              <span class="stage-card-title">{{ stageTitle(step) }}</span>
                              <span v-if="stageTarget(step)" class="stage-card-target">{{ stageTarget(step) }}</span>
                              <span class="stage-card-trigger" :class="{ 'is-unbound': !stageTriggers(step).length }">
                                {{ stageTriggerText(step) }}
                              </span>
                            </button>
                          </div>
                          <span v-if="si < flow.steps.length - 1" class="stage-arrow" aria-hidden="true">→</span>
                        </template>
                        <button type="button" class="stage-add-card" :data-stage-add="flow.id" @click="addStage(fi)">
                          <n-icon :component="AddOutline" />
                          <span>添加阶段</span>
                        </button>
                      </div>

                      <div v-if="selectedStep && selectedStage.flow === fi" class="stage-editor" data-stage-editor>
                        <div class="stage-editor-head">
                          <span class="stage-editor-title">编辑阶段 {{ selectedStage.step + 1 }} / {{ flow.steps.length }}</span>
                          <n-button text size="small" class="stage-editor-close" @click="closeStage">收起</n-button>
                        </div>
                        <div class="flow-field-grid">
                          <div class="flow-field flow-field--wide">
                            <label class="flow-label">阶段标题（给用户看的步骤名）</label>
                            <n-input
                              :value="selectedStep.title || ''"
                              size="small"
                              class="stage-title-input"
                              maxlength="100"
                              placeholder="例如：确认投标需求"
                              @update:value="(value) => setStageTitle(fi, selectedStage.step, value)"
                            />
                          </div>
                          <div class="flow-field">
                            <label class="flow-label">阶段类型</label>
                            <n-select
                              :value="selectedStep.type"
                              size="small"
                              class="stage-type-select"
                              :options="stageTypeOptions"
                              @update:value="(value) => setStageType(fi, selectedStage.step, value)"
                            />
                          </div>
                          <div v-if="selectedStep.type === 'open_form'" class="flow-field">
                            <label class="flow-label">目标页面（表单）</label>
                            <n-select
                              :value="selectedStep.pageId || null"
                              size="small"
                              class="stage-page-select"
                              filterable
                              :options="formPageOptions"
                              placeholder="选择表单页面"
                              @update:value="(value) => setStageTarget(fi, selectedStage.step, 'pageId', value)"
                            />
                          </div>
                          <div v-if="selectedStep.type === 'custom'" class="flow-field">
                            <label class="flow-label">目标组件（交互组件）</label>
                            <n-select
                              :value="selectedStep.componentId || null"
                              size="small"
                              class="stage-component-select"
                              filterable
                              :options="componentPageOptions"
                              placeholder="选择交互组件"
                              @update:value="(value) => setStageTarget(fi, selectedStage.step, 'componentId', value)"
                            />
                          </div>
                        </div>
                        <p v-if="stagePageProblem(selectedStep)" class="field-hint field-hint-error stage-page-problem">{{ stagePageProblem(selectedStep) }}</p>
                        <div class="stage-editor-foot">
                          <div class="stage-editor-optional">
                            <n-switch
                              :value="!!selectedStep.optional"
                              size="small"
                              class="stage-optional-switch"
                              @update:value="(value) => setStageOptional(fi, selectedStage.step, value)"
                            />
                            <span>可选阶段（没完成也不阻塞后面的阶段）</span>
                          </div>
                          <div class="stage-editor-actions">
                            <n-button size="small" secondary class="stage-move-up" :disabled="selectedStage.step === 0" @click="moveStage(fi, selectedStage.step, -1)">上移</n-button>
                            <n-button size="small" secondary class="stage-move-down" :disabled="selectedStage.step === flow.steps.length - 1" @click="moveStage(fi, selectedStage.step, 1)">下移</n-button>
                            <n-button size="small" secondary type="error" class="stage-remove-btn" @click="removeStage(fi, selectedStage.step)">删除阶段</n-button>
                          </div>
                        </div>
                      </div>
                    </article>
                  </section>

                  <!-- 界面绑定 -->
                  <section class="flows-block" data-flows-block="bindings">
                    <header class="flows-block-head">
                      <div class="flows-block-heading">
                        <h3 class="flows-block-title">界面绑定（工具结果 → 界面）</h3>
                        <p class="flows-block-desc">模型调用某个工具后，若返回结果满足条件，就自动弹出对应界面。流程里每个阶段就是靠这里的绑定触发的；按工具的中文名选择即可，不必记编译名。</p>
                      </div>
                      <n-button secondary size="small" class="flows-add-binding-btn" @click="openNewBinding">
                        <template #icon><n-icon :component="AddOutline" /></template>
                        新增绑定
                      </n-button>
                    </header>

                    <div v-if="!form.uiBindings.length" class="flows-empty" data-bindings-empty>
                      还没有界面绑定。没有绑定时，工具结果只作为普通文字返回，不会弹出表单、进度卡或交互组件。
                    </div>

                    <div
                      v-for="(binding, bi) in form.uiBindings"
                      :key="`binding-${bi}`"
                      class="binding-row"
                      :class="{ 'is-editing': bindingEditor.open && bindingEditor.index === bi }"
                      :data-binding-row="binding.tool"
                    >
                      <div class="binding-main">
                        <div class="binding-tool">
                          <span class="binding-tool-label">{{ toolLabel(binding.tool) }}</span>
                          <code class="binding-tool-code">{{ binding.tool }}</code>
                          <span v-if="!form.toolAllowlist.includes(binding.tool)" class="binding-warn">不在工具白名单</span>
                        </div>
                        <div class="binding-flow">
                          <span class="binding-when"><span class="binding-k">何时弹出</span> {{ whenLabel(binding.when) }}</span>
                          <span class="binding-arrow" aria-hidden="true">→</span>
                          <span class="binding-ui"><span class="binding-k">界面</span> {{ directiveLabel(binding) }}</span>
                          <span v-if="bindingStage(binding)" class="binding-stage">阶段 {{ bindingStage(binding) }}</span>
                        </div>
                      </div>
                      <div class="binding-actions">
                        <n-button text size="small" type="primary" class="binding-edit-btn" @click="openEditBinding(bi)">编辑</n-button>
                        <n-button text size="small" type="error" class="binding-delete-btn" @click="removeBinding(bi)">删除</n-button>
                      </div>
                    </div>

                    <div v-if="bindingEditor.open" class="binding-editor" data-binding-editor>
                      <div class="binding-editor-head">
                        <span class="binding-editor-title">{{ bindingEditor.index === -1 ? '新增界面绑定' : '编辑界面绑定' }}</span>
                        <span class="binding-editor-sub">{{ bindingEditor.index === -1 ? '选一个工具，指定它返回后弹出什么界面' : `工具：${toolLabel(bindingEditor.tool)}` }}</span>
                        <n-button text size="small" class="binding-editor-cancel" @click="closeBindingEditor">取消</n-button>
                      </div>
                      <div class="flow-field-grid">
                        <div class="flow-field flow-field--wide">
                          <label class="flow-label">触发工具（本 Agent 工具白名单里的工具）</label>
                          <n-select
                            v-model:value="bindingEditor.tool"
                            size="small"
                            filterable
                            class="binding-tool-select"
                            :options="bindingToolOptions"
                            placeholder="选择工具"
                          />
                        </div>
                        <div class="flow-field">
                          <label class="flow-label">什么时候弹出这个界面</label>
                          <n-select v-model:value="bindingEditorWhenMode" size="small" class="binding-when-mode" :options="whenModeOptions" />
                        </div>
                        <div v-if="bindingEditorWhenMode === 'custom'" class="flow-field">
                          <label class="flow-label">自定义条件（高级，JSONPath：返回值里某个字段为真）</label>
                          <n-input v-model:value="bindingEditor.when" size="small" class="binding-when-input" placeholder="$.ok" />
                        </div>
                        <div class="flow-field">
                          <label class="flow-label">界面类型</label>
                          <n-select v-model:value="bindingEditorKind" size="small" class="binding-kind-select" :options="bindingKindOptions" />
                        </div>
                        <div v-if="bindingEditorKind === 'open_form'" class="flow-field">
                          <label class="flow-label">目标页面（表单）</label>
                          <n-select v-model:value="bindingEditorPageId" size="small" filterable class="binding-page-select" :options="formPageOptions" placeholder="选择表单页面" />
                        </div>
                        <template v-if="bindingEditorKind === 'custom'">
                          <div class="flow-field">
                            <label class="flow-label">目标组件（交互组件）</label>
                            <n-select v-model:value="bindingEditorComponentId" size="small" filterable class="binding-component-select" :options="componentPageOptions" placeholder="选择交互组件" />
                          </div>
                          <div class="flow-field">
                            <label class="flow-label">自定义类型名（custom.&lt;名称&gt;）</label>
                            <n-input v-model:value="bindingEditorCustomName" size="small" class="binding-custom-name" placeholder="例如 bidReview" />
                          </div>
                        </template>
                      </div>
                      <p v-if="bindingEditorKind === 'open_form' && !formPageOptions.length" class="field-hint field-hint-error">本 Agent 还没有表单页：先到「流水线向导 → 绑定 UI」添加表单页，再回来绑定。</p>
                      <p v-if="bindingEditorKind === 'custom' && !componentPageOptions.length" class="field-hint field-hint-error">本 Agent 还没有交互组件页：先到「流水线向导 → 绑定 UI」从组件库添加交互组件，再回来绑定。</p>
                      <p v-if="!form.toolAllowlist.length" class="field-hint field-hint-error">本 Agent 还没有配置工具白名单：先到「工具与审批」勾选工具，这里才有可选的触发工具。</p>
                      <div v-if="bindingEditorSlots.length" class="binding-slots">
                        <div class="binding-slots-title">界面里显示什么（从工具返回结果里取哪些字段）</div>
                        <div class="flow-field-grid">
                          <div v-for="slot in bindingEditorSlots" :key="slot.key" class="flow-field">
                            <label class="flow-label">
                              {{ slot.label }}
                              <span v-if="slot.required" class="slot-required">必填</span>
                            </label>
                            <n-input
                              :value="slotField(slot.key)"
                              size="small"
                              class="binding-slot-input"
                              :data-slot="slot.key"
                              :placeholder="`工具返回里的字段名，例如 ${slot.defaultField}`"
                              @update:value="(value) => setSlotField(slot.key, value)"
                            >
                              <template #prefix><span class="slot-prefix">$.</span></template>
                            </n-input>
                          </div>
                        </div>
                        <div class="binding-slots-foot">
                          <n-button size="small" secondary class="binding-fill-defaults" @click="fillDefaultSlots">填入常用字段名</n-button>
                          <span class="field-hint">不知道填什么？先点「填入常用字段名」，再按工具实际返回改；固定文字或复杂映射用下面的高级 JSON。</span>
                        </div>
                        <p v-if="bindingEditorKind === 'custom'" class="field-hint">交互组件的「组件数据」是一组字段（对象），仍在下面的高级 JSON 里维护。</p>
                      </div>
                      <div class="flow-field">
                        <n-button text size="small" type="primary" class="binding-advanced-toggle" @click="bindingEditor.showJson = !bindingEditor.showJson">
                          {{ bindingEditor.showJson ? '收起高级 JSON' : '高级：直接编辑结果映射 JSON' }}
                        </n-button>
                        <template v-if="bindingEditor.showJson">
                          <n-input
                            v-model:value="bindingEditor.jsonText"
                            class="mono-input binding-json-input"
                            type="textarea"
                            :autosize="{ minRows: 4, maxRows: 12 }"
                          />
                          <p class="field-hint">
                            这是这条绑定的完整「结果映射」（工具返回结果 → 界面）。一般不用改；改动上面的字段槽位会重写这里，保存此绑定时以这里的 JSON 为准。
                          </p>
                        </template>
                      </div>
                      <p v-if="bindingEditor.error" class="field-hint field-hint-error binding-editor-error" data-binding-error>{{ bindingEditor.error }}</p>
                      <div class="binding-editor-actions">
                        <n-button type="primary" size="small" class="binding-save-btn" @click="commitBindingEditor">保存此绑定</n-button>
                        <span class="field-hint">只写入草稿；点右上角「保存」持久化，点「发布」后在对话中生效。</span>
                      </div>
                    </div>
                  </section>

                  <!-- 界面清单 -->
                  <section class="flows-block" data-flows-block="pages">
                    <header class="flows-block-head">
                      <div class="flows-block-heading">
                        <h3 class="flows-block-title">界面清单（本 Agent 已绑定的页面）</h3>
                        <p class="flows-block-desc">表单页和交互组件页在「流水线向导 → 绑定 UI」里从 UI 组件库选择并保存为 pages 快照；这里只读展示，供上面选目标时对照。</p>
                      </div>
                      <n-button secondary size="small" class="flows-goto-pipeline-btn" @click="openPipeline">去流水线向导绑定 UI</n-button>
                    </header>
                    <div v-if="!agentPages.length" class="flows-empty">本 Agent 还没有绑定任何页面。到「流水线向导 → 绑定 UI」从组件库选择表单或交互组件。</div>
                    <div v-for="page in agentPages" :key="page.id" class="page-row" :data-page-id="page.id">
                      <span class="page-kind-badge" :class="pageKind(page) === 'component' ? 'page-kind--component' : 'page-kind--form'">
                        {{ pageKind(page) === 'component' ? '交互组件' : '表单' }}
                      </span>
                      <span class="page-title">{{ page.title }}</span>
                      <code class="page-id">{{ page.id }}</code>
                      <span class="page-usage">{{ pageUsage(page) }}</span>
                    </div>
                  </section>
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
  AddOutline,
  AlertCircleOutline,
  ArrowBackOutline,
  BookOutline,
  ChatbubbleEllipsesOutline,
  ChevronBackOutline,
  ChevronForwardOutline,
  ColorPaletteOutline,
  ConstructOutline,
  CreateOutline,
  ExtensionPuzzleOutline,
  GitNetworkOutline,
  LayersOutline,
  PersonOutline,
  PlayCircleOutline,
  RocketOutline,
  SaveOutline,
  SparklesOutline,
  StopCircleOutline,
  TimeOutline,
  TrashOutline,
} from '@vicons/ionicons5';
import {
  aiSuggestFlow,
  disableBusinessAgent,
  enableBusinessAgent,
  fetchBusinessAgent,
  fetchBusinessAgentPlugins,
  fetchBusinessAgents,
  fetchBusinessAgentThemes,
  publishBusinessAgent,
  updateBusinessAgent,
  type BusinessAgent,
  type BusinessAgentAiFlowResult,
  type BusinessAgentFlow,
  type BusinessAgentFlowStep,
  type BusinessAgentPage,
  type BusinessAgentPayload,
  type BusinessAgentPluginOption,
  type BusinessAgentSubAgent,
  type BusinessAgentTheme,
  type BusinessAgentUiBinding,
} from '@/api/business-agents';
import { fetchSkills, type SkillItem } from '@/api/skills';
import { fetchToolCatalog, fetchTools, type ExternalToolItem, type ToolCatalogItem } from '@/api/tools';
import { fetchModelInstances, fetchReasoningPresets, type ModelInstanceItem } from '@/api/models';
import { fetchDirectoryTree, type KnowledgeDirectoryNode } from '@/api/knowledge-directories';
import { t } from '@/composables/i18n';
import BusinessAgentVersionsDrawer from './BusinessAgentVersionsDrawer.vue';
import KnowledgeBindingHealth from './KnowledgeBindingHealth.vue';

type SectionKey = 'basic' | 'prompt' | 'skills' | 'tools' | 'flows' | 'subAgents' | 'knowledge' | 'plugins' | 'appearance';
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
  { key: 'flows', labelKey: 'businessAgents.config.nav.flows', descKey: 'businessAgents.config.desc.flows', icon: LayersOutline },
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
const packMeta = computed<any>(() => {
  const entry = (agent.value as any)?.entry;
  const meta = entry && typeof entry === 'object' ? entry.businessPack : null;
  return meta && typeof meta === 'object' && meta.packId ? meta : null;
});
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
  flows: [] as BusinessAgentFlow[],
  uiBindings: [] as BusinessAgentUiBinding[],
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
  if (key === 'flows') return form.flows.length || '';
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
  form.flows = cloneJson(detail.flows || []);
  form.uiBindings = cloneJson(detail.uiBindings || []);
  form.status = detail.status || 'draft';
  closeStage();
  flowRename.index = -1;
  closeBindingEditor();
  aiFlow.intent = '';
  aiFlow.loading = false;
  aiFlow.error = '';
  aiFlow.result = null;
  aiFlow.confirmApply = false;
  formError.value = '';
}

function goPackWorkbench(): void {
  void router.push({ name: 'BusinessPacks' });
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
    activeSection.value = sectionFromQuery();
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

/* -------------------------------------------------------------------------- */
/* 流程与界面（flows / uiBindings）                                              */
/* -------------------------------------------------------------------------- */

function cloneJson<T>(value: T): T {
  return JSON.parse(JSON.stringify(value ?? null)) as T;
}

function sectionFromQuery(): SectionKey {
  const requested = String(route.query.section || '');
  return (sections.some((item) => item.key === requested) ? requested : 'basic') as SectionKey;
}

/** Pages are owned by the pipeline wizard (pages snapshot); this section only reads them. */
const agentPages = computed<BusinessAgentPage[]>(() => agent.value?.pages || []);

function pageKind(page: BusinessAgentPage): 'form' | 'component' {
  return page.kind === 'component' ? 'component' : 'form';
}

const formPages = computed(() => agentPages.value.filter((page) => pageKind(page) === 'form'));
const componentPages = computed(() => agentPages.value.filter((page) => pageKind(page) === 'component'));

const formPageOptions = computed<SelectOption[]>(() =>
  formPages.value.map((page) => ({ label: `${page.title}（${page.id}）`, value: page.id })),
);
const componentPageOptions = computed<SelectOption[]>(() =>
  componentPages.value.map((page) => ({ label: `${page.title}（${page.id}）`, value: page.id })),
);

const stageTypeOptions: SelectOption[] = [
  { label: '打开表单 · 用户在表单里填写或确认', value: 'open_form' },
  { label: '任务进度 · 后台任务的进度卡', value: 'job' },
  { label: '交互组件 · 自定义看板 / 比选卡', value: 'custom' },
  { label: '产出物 · HTML 文档（标书 / 路书等）', value: 'artifact' },
];

const bindingKindOptions: SelectOption[] = [
  { label: '打开表单', value: 'open_form' },
  { label: '任务进度', value: 'job' },
  { label: '交互组件', value: 'custom' },
  { label: '产出物', value: 'artifact' },
];

const STAGE_TYPE_LABELS: Record<string, string> = {
  open_form: '表单',
  job: '任务',
  custom: '组件',
  artifact: '产出',
};

function stageKind(step: BusinessAgentFlowStep): string {
  return STAGE_TYPE_LABELS[step.type] ? step.type : 'open_form';
}

function stageTypeLabel(type: string): string {
  return STAGE_TYPE_LABELS[type] || type || '未知';
}

function stageTargetPage(step: BusinessAgentFlowStep): BusinessAgentPage | undefined {
  if (step.type === 'open_form') return agentPages.value.find((page) => page.id === step.pageId);
  if (step.type === 'custom') return agentPages.value.find((page) => page.id === step.componentId);
  return undefined;
}

function stageTitle(step: BusinessAgentFlowStep): string {
  const title = String(step.title || '').trim();
  if (title) return title;
  const page = stageTargetPage(step);
  if (page?.title) return page.title;
  return stageTypeLabel(step.type);
}

function stageTarget(step: BusinessAgentFlowStep): string {
  if (step.type === 'open_form') {
    const page = stageTargetPage(step);
    if (page) return `页面 · ${page.title}`;
    return step.pageId ? `页面 · ${step.pageId}（不在 pages 里）` : '还没选目标页面';
  }
  if (step.type === 'custom') {
    const page = stageTargetPage(step);
    if (page) return `组件 · ${page.title}`;
    return step.componentId ? `组件 · ${step.componentId}（不在 pages 里）` : '还没选目标组件';
  }
  return '';
}

/** 工具目录：编译名 → 中文显示名（工具中心 displayName / label）。 */
const toolLabelMap = computed(() => {
  const map = new Map<string, string>();
  for (const item of toolCatalogItems.value) {
    const label = String(item.label || item.displayName || item.name || '').trim();
    if (!label) continue;
    const names = new Set<string>();
    if (item.compiledName) names.add(String(item.compiledName));
    for (const name of item.compiledNames || []) names.add(String(name));
    if (item.allowlistName) names.add(String(item.allowlistName));
    if (item.name) names.add(String(item.name));
    for (const name of names) if (name && !map.has(name)) map.set(name, label);
  }
  return map;
});

function toolLabel(tool: string): string {
  const name = String(tool || '');
  const fromCatalog = toolLabelMap.value.get(name);
  if (fromCatalog) return fromCatalog;
  const external = tools.value.find((item) => item.name === name);
  return external?.displayName || name;
}

function bindingMatchesStep(binding: BusinessAgentUiBinding, step: BusinessAgentFlowStep): boolean {
  const type = String(binding.ui?.type || '');
  if (step.type === 'open_form') return type === 'open_form' && String(binding.ui?.pageId || '') === String(step.pageId || '');
  if (step.type === 'custom') return type.startsWith('custom.') && String(binding.ui?.componentId || '') === String(step.componentId || '');
  return type === step.type;
}

function stageTriggers(step: BusinessAgentFlowStep): string[] {
  return form.uiBindings.filter((binding) => bindingMatchesStep(binding, step)).map((binding) => toolLabel(binding.tool));
}

function stageTriggerText(step: BusinessAgentFlowStep): string {
  // job / artifact 绑定不带 flow id：多个流程共用同类型阶段时无法归属到单个工具，只说明「由这类绑定触发」。
  if (step.type === 'job' || step.type === 'artifact') {
    const bindings = form.uiBindings.filter((binding) => String(binding.ui?.type || '') === step.type);
    if (!bindings.length) return '尚未绑定触发工具';
    const sameTypeSteps = form.flows.reduce(
      (total, flow) => total + flow.steps.filter((item) => item.type === step.type).length,
      0,
    );
    if (bindings.length === 1 && sameTypeSteps === 1) return `由「${toolLabel(bindings[0].tool)}」触发`;
    return `由「${stageTypeLabel(step.type)}」类绑定触发`;
  }
  const names = stageTriggers(step);
  return names.length ? `由「${names.join('」「')}」触发` : '尚未绑定触发工具';
}

function bindingStage(binding: BusinessAgentUiBinding): string {
  for (const flow of form.flows) {
    const index = flow.steps.findIndex((step) => bindingMatchesStep(binding, step));
    if (index >= 0) return `${flow.title || flow.id} · 第 ${index + 1} 步`;
  }
  return '';
}

function directiveLabel(binding: BusinessAgentUiBinding): string {
  const ui = binding.ui || ({} as any);
  const type = String(ui.type || '');
  if (type === 'open_form') {
    const page = agentPages.value.find((item) => item.id === ui.pageId);
    return `打开表单「${page?.title || ui.pageId || '未选页面'}」`;
  }
  if (type === 'job') return '任务进度卡';
  if (type === 'artifact') return '产出物（HTML 文档）';
  if (type.startsWith('custom.')) {
    const page = agentPages.value.find((item) => item.id === ui.componentId);
    return `交互组件「${page?.title || ui.componentId || '未选组件'}」`;
  }
  return type || '（缺少界面类型）';
}

function pageUsage(page: BusinessAgentPage): string {
  const uses: string[] = [];
  form.flows.forEach((flow) => {
    flow.steps.forEach((step, index) => {
      const referenced = (step.type === 'open_form' && step.pageId === page.id) || (step.type === 'custom' && step.componentId === page.id);
      if (referenced) uses.push(`流程「${flow.title || flow.id}」第 ${index + 1} 步`);
    });
  });
  form.uiBindings.forEach((binding) => {
    const ui = binding.ui || ({} as any);
    if (ui.pageId === page.id || ui.componentId === page.id) uses.push(`绑定「${toolLabel(binding.tool)}」`);
  });
  return uses.length ? uses.join(' · ') : '未被流程或绑定引用';
}

const selectedStage = reactive({ flow: -1, step: -1 });
const selectedStep = computed<BusinessAgentFlowStep | null>(
  () => form.flows[selectedStage.flow]?.steps?.[selectedStage.step] || null,
);
const totalStageCount = computed(() => form.flows.reduce((total, flow) => total + (flow.steps?.length || 0), 0));

function selectStage(flowIndex: number, stepIndex: number): void {
  selectedStage.flow = flowIndex;
  selectedStage.step = stepIndex;
}

function closeStage(): void {
  selectedStage.flow = -1;
  selectedStage.step = -1;
}

function stagePageProblem(step: BusinessAgentFlowStep): string {
  if (step.type === 'open_form') {
    if (!formPages.value.length) return '本 Agent 还没有表单页：先到「流水线向导 → 绑定 UI」添加表单页。';
    if (!step.pageId) return '打开表单阶段必须选择一个目标页面。';
    if (!formPages.value.some((page) => page.id === step.pageId)) return `页面 ${step.pageId} 不在本 Agent 的表单页里，请重新选择。`;
  }
  if (step.type === 'custom') {
    if (!componentPages.value.length) return '本 Agent 还没有交互组件页：先到「流水线向导 → 绑定 UI」从组件库添加交互组件。';
    if (!step.componentId) return '交互组件阶段必须选择一个目标组件。';
    if (!componentPages.value.some((page) => page.id === step.componentId)) return `组件 ${step.componentId} 不在本 Agent 的交互组件页里，请重新选择。`;
  }
  return '';
}

const flowRename = reactive({ index: -1, title: '', id: '' });

function nextFlowId(): string {
  let index = form.flows.length + 1;
  while (form.flows.some((flow) => flow.id === `flow-${index}`)) index += 1;
  return `flow-${index}`;
}

function addFlow(): void {
  const id = nextFlowId();
  const title = `新流程 ${form.flows.length + 1}`;
  form.flows.push({ id, title, steps: [] });
  closeStage();
  flowRename.index = form.flows.length - 1;
  flowRename.title = title;
  flowRename.id = id;
}

function startRenameFlow(flowIndex: number): void {
  const flow = form.flows[flowIndex];
  if (!flow) return;
  flowRename.index = flowIndex;
  flowRename.title = flow.title || '';
  flowRename.id = flow.id || '';
}

function finishRenameFlow(flowIndex: number): void {
  const flow = form.flows[flowIndex];
  if (!flow) {
    flowRename.index = -1;
    return;
  }
  flow.title = flowRename.title.trim();
  flow.id = flowRename.id.trim();
  flowRename.index = -1;
}

function removeFlow(flowIndex: number): void {
  form.flows.splice(flowIndex, 1);
  if (flowRename.index === flowIndex) flowRename.index = -1;
  closeStage();
}

function addStage(flowIndex: number): void {
  const flow = form.flows[flowIndex];
  if (!flow) return;
  const step: BusinessAgentFlowStep = { type: 'open_form', title: '新阶段' };
  const first = formPages.value[0];
  if (first) step.pageId = first.id;
  flow.steps.push(step);
  selectStage(flowIndex, flow.steps.length - 1);
}

function setStageTitle(flowIndex: number, stepIndex: number, value: any): void {
  const step = form.flows[flowIndex]?.steps?.[stepIndex];
  if (!step) return;
  step.title = String(value ?? '');
}

function setStageType(flowIndex: number, stepIndex: number, value: any): void {
  const step = form.flows[flowIndex]?.steps?.[stepIndex];
  if (!step) return;
  const type = String(value || '');
  if (!STAGE_TYPE_LABELS[type]) return;
  step.type = type;
  if (type === 'open_form') {
    delete step.componentId;
    if (!step.pageId || !formPages.value.some((page) => page.id === step.pageId)) {
      const first = formPages.value[0];
      if (first) step.pageId = first.id;
      else delete step.pageId;
    }
  } else if (type === 'custom') {
    delete step.pageId;
    if (!step.componentId || !componentPages.value.some((page) => page.id === step.componentId)) {
      const first = componentPages.value[0];
      if (first) step.componentId = first.id;
      else delete step.componentId;
    }
  } else {
    delete step.pageId;
    delete step.componentId;
  }
}

function setStageTarget(flowIndex: number, stepIndex: number, field: 'pageId' | 'componentId', value: any): void {
  const step = form.flows[flowIndex]?.steps?.[stepIndex];
  if (!step) return;
  const target = String(value || '');
  if (target) step[field] = target;
  else delete step[field];
}

function setStageOptional(flowIndex: number, stepIndex: number, value: boolean): void {
  const step = form.flows[flowIndex]?.steps?.[stepIndex];
  if (!step) return;
  if (value) step.optional = true;
  else delete step.optional;
}

function moveStage(flowIndex: number, stepIndex: number, delta: number): void {
  const flow = form.flows[flowIndex];
  if (!flow) return;
  const target = stepIndex + delta;
  if (target < 0 || target >= flow.steps.length) return;
  const [item] = flow.steps.splice(stepIndex, 1);
  flow.steps.splice(target, 0, item);
  if (selectedStage.flow === flowIndex && selectedStage.step === stepIndex) selectedStage.step = target;
}

function removeStage(flowIndex: number, stepIndex: number): void {
  const flow = form.flows[flowIndex];
  if (!flow) return;
  flow.steps.splice(stepIndex, 1);
  if (selectedStage.flow !== flowIndex) return;
  if (!flow.steps.length) {
    closeStage();
  } else if (selectedStage.step === stepIndex) {
    selectedStage.step = Math.min(stepIndex, flow.steps.length - 1);
  } else if (selectedStage.step > stepIndex) {
    selectedStage.step -= 1;
  }
}

interface BindingEditorState {
  open: boolean;
  index: number;
  tool: string;
  when: string;
  ui: Record<string, any>;
  jsonText: string;
  /** 高级：直接编辑结果映射 JSON（默认折叠；含复杂 data 对象时自动展开）。 */
  showJson: boolean;
  error: string;
}

const bindingEditor = reactive<BindingEditorState>({
  open: false,
  index: -1,
  tool: '',
  when: '',
  ui: {},
  jsonText: '',
  showJson: false,
  error: '',
});

/* ---- T-0114a：把 JSONPath 藏到「高级」后面：触发条件预设 + 结果映射字段槽位 ---- */

const whenModeOptions: SelectOption[] = [
  { label: '工具返回成功时（读取返回的 ok 字段）', value: 'ok' },
  { label: '总是触发（不判断返回值）', value: 'always' },
  { label: '自定义返回字段（高级）', value: 'custom' },
];

const bindingEditorWhenMode = computed<string>({
  get: () => {
    const when = String(bindingEditor.when || '').trim();
    if (!when) return 'always';
    if (when === '$.ok') return 'ok';
    return 'custom';
  },
  set: (value: any) => {
    const mode = String(value || '');
    if (mode === 'ok') bindingEditor.when = '$.ok';
    else if (mode === 'always') bindingEditor.when = '';
    else if (mode === 'custom' && !String(bindingEditor.when || '').trim()) bindingEditor.when = '$.ok';
  },
});

/** 绑定列表行的人话摘要（不暴露 JSONPath）。 */
function whenLabel(when?: string | null): string {
  const raw = String(when || '').trim();
  if (!raw) return '总是触发';
  if (raw === '$.ok') return '工具返回成功时';
  if (raw.startsWith('$.')) return `返回里 ${raw.slice(2)} 为真时`;
  return raw;
}

interface UiSlot {
  /** ui 对象里的路径，如 title / data / data.html */
  key: string;
  label: string;
  defaultField: string;
  required?: boolean;
}

const UI_SLOTS: Record<string, UiSlot[]> = {
  open_form: [
    { key: 'title', label: '界面标题', defaultField: 'title' },
    { key: 'data', label: '表单预填数据', defaultField: 'formData' },
  ],
  job: [
    { key: 'jobId', label: '任务 ID', defaultField: 'ticketId', required: true },
    { key: 'pushToken', label: '进度推送令牌', defaultField: 'callbackToken' },
    { key: 'title', label: '进度卡标题', defaultField: 'jobTitle' },
  ],
  artifact: [
    { key: 'title', label: '文档标题', defaultField: 'title' },
    { key: 'data.html', label: 'HTML 内容', defaultField: 'html', required: true },
    { key: 'data.summary', label: '摘要', defaultField: 'summary' },
  ],
  custom: [{ key: 'title', label: '卡片标题', defaultField: 'title' }],
};

const bindingEditorSlots = computed<UiSlot[]>(() => UI_SLOTS[bindingEditorKind.value] || []);

function uiGetPath(ui: any, path: string): any {
  return path.split('.').reduce((current: any, part: string) => {
    if (current && typeof current === 'object' && !Array.isArray(current)) return current[part];
    return undefined;
  }, ui);
}

function uiSetPath(ui: any, path: string, value: any): void {
  const parts = path.split('.');
  let target = ui;
  for (const part of parts.slice(0, -1)) {
    if (!target[part] || typeof target[part] !== 'object' || Array.isArray(target[part])) target[part] = {};
    target = target[part];
  }
  const leaf = parts[parts.length - 1];
  if (value === undefined) delete target[leaf];
  else target[leaf] = value;
}

/** 槽位显示的是「工具返回里的字段名」（不带 $.）；固定值/复杂映射显示为空、留在高级 JSON 里。 */
function slotField(key: string): string {
  const raw = uiGetPath(bindingEditor.ui, key);
  if (typeof raw === 'string' && raw.startsWith('$.')) return raw.slice(2);
  return '';
}

function setSlotField(key: string, value: any): void {
  const text = String(value ?? '').trim();
  const current = uiGetPath(bindingEditor.ui, key);
  if (!text) {
    if (typeof current === 'string' && current.startsWith('$.')) uiSetPath(bindingEditor.ui, key, undefined);
  } else {
    uiSetPath(bindingEditor.ui, key, text.startsWith('$.') ? text : `$.${text}`);
  }
  syncBindingJson();
}

function fillDefaultSlots(): void {
  for (const slot of bindingEditorSlots.value) {
    const current = uiGetPath(bindingEditor.ui, slot.key);
    if (current === undefined || current === null || (typeof current === 'string' && current.startsWith('$.'))) {
      if (!slotField(slot.key)) uiSetPath(bindingEditor.ui, slot.key, `$.${slot.defaultField}`);
    }
  }
  syncBindingJson();
}

function bindingHasExtraUiFields(ui: Record<string, any>): boolean {
  const allowed = new Set(['type', 'pageId', 'componentId', ...bindingEditorSlots.value.map((slot) => slot.key.split('.')[0])]);
  return Object.keys(ui || {}).some((key) => !allowed.has(key));
}

function syncBindingJson(): void {
  bindingEditor.jsonText = JSON.stringify(bindingEditor.ui, null, 2);
}

function camelName(raw: string): string {
  const parts = String(raw || '').split(/[^A-Za-z0-9]+/).filter(Boolean);
  if (!parts.length) return 'ui';
  const head = parts[0].charAt(0).toLowerCase() + parts[0].slice(1);
  return head + parts.slice(1).map((part) => part.charAt(0).toUpperCase() + part.slice(1)).join('');
}

const bindingEditorKind = computed<string>({
  get: () => {
    const type = String(bindingEditor.ui?.type || '');
    if (type.startsWith('custom.')) return 'custom';
    if (type === 'open_form' || type === 'job' || type === 'artifact') return type;
    return 'open_form';
  },
  set: (value: any) => {
    const kind = String(value || '');
    const ui = bindingEditor.ui || (bindingEditor.ui = {});
    if (kind === 'custom') {
      delete ui.pageId;
      if (!ui.componentId) {
        const first = componentPages.value[0];
        if (first) ui.componentId = first.id;
      }
      const suffix = String(ui.type || '').startsWith('custom.') ? String(ui.type).slice(7) : camelName(String(ui.componentId || 'ui'));
      ui.type = `custom.${suffix}`;
    } else if (kind === 'open_form') {
      delete ui.componentId;
      ui.type = 'open_form';
      if (!ui.pageId) {
        const first = formPages.value[0];
        if (first) ui.pageId = first.id;
      }
    } else if (kind === 'job' || kind === 'artifact') {
      delete ui.pageId;
      delete ui.componentId;
      ui.type = kind;
    }
    syncBindingJson();
  },
});

const bindingEditorCustomName = computed<string>({
  get: () => {
    const type = String(bindingEditor.ui?.type || '');
    return type.startsWith('custom.') ? type.slice(7) : '';
  },
  set: (value: any) => {
    const name = String(value || '').trim() || 'ui';
    bindingEditor.ui.type = `custom.${name}`;
    syncBindingJson();
  },
});

const bindingEditorPageId = computed<string | null>({
  get: () => String(bindingEditor.ui?.pageId || '') || null,
  set: (value: any) => {
    const next = String(value || '');
    if (next) bindingEditor.ui.pageId = next;
    else delete bindingEditor.ui.pageId;
    syncBindingJson();
  },
});

const bindingEditorComponentId = computed<string | null>({
  get: () => String(bindingEditor.ui?.componentId || '') || null,
  set: (value: any) => {
    const next = String(value || '');
    if (next) bindingEditor.ui.componentId = next;
    else delete bindingEditor.ui.componentId;
    syncBindingJson();
  },
});

const bindingToolOptions = computed<SelectOption[]>(() => {
  const seen = new Set<string>();
  const options: SelectOption[] = [];
  const push = (name: string, suffix = '') => {
    if (!name || seen.has(name)) return;
    seen.add(name);
    const label = toolLabel(name);
    options.push({ label: label === name ? `${name}${suffix}` : `${label} · ${name}${suffix}`, value: name });
  };
  for (const name of form.toolAllowlist) push(name);
  if (bindingEditor.open && bindingEditor.tool) {
    push(bindingEditor.tool, form.toolAllowlist.includes(bindingEditor.tool) ? '' : ' · 不在白名单');
  }
  return options;
});

// 一旦改动编辑器里的内容，就清掉上一次「保存此绑定」留下的报错。
watch(
  () => [bindingEditor.jsonText, bindingEditor.tool, bindingEditor.when, bindingEditorKind.value],
  () => {
    if (bindingEditor.error) bindingEditor.error = '';
  },
);

function openNewBinding(): void {
  const used = new Set(form.uiBindings.map((binding) => binding.tool));
  const tool = form.toolAllowlist.find((name) => !used.has(name)) || form.toolAllowlist[0] || '';
  const ui: Record<string, any> = { type: 'open_form' };
  const first = formPages.value[0];
  if (first) ui.pageId = first.id;
  bindingEditor.open = true;
  bindingEditor.index = -1;
  bindingEditor.tool = tool;
  bindingEditor.when = '$.ok';
  bindingEditor.ui = ui;
  bindingEditor.showJson = false;
  bindingEditor.error = '';
  syncBindingJson();
}

function openEditBinding(index: number): void {
  const binding = form.uiBindings[index];
  if (!binding) return;
  bindingEditor.open = true;
  bindingEditor.index = index;
  bindingEditor.tool = binding.tool || '';
  bindingEditor.when = binding.when || '';
  bindingEditor.ui = cloneJson(binding.ui || {});
  bindingEditor.showJson = bindingHasExtraUiFields(bindingEditor.ui);
  bindingEditor.error = '';
  syncBindingJson();
}

function closeBindingEditor(): void {
  bindingEditor.open = false;
  bindingEditor.index = -1;
  bindingEditor.showJson = false;
  bindingEditor.error = '';
}

function removeBinding(index: number): void {
  form.uiBindings.splice(index, 1);
  if (bindingEditor.open) {
    if (bindingEditor.index === index) closeBindingEditor();
    else if (bindingEditor.index > index) bindingEditor.index -= 1;
  }
}

function uiDirectiveProblem(ui: any, where: string): string {
  if (!ui || typeof ui !== 'object' || Array.isArray(ui)) return `${where}缺少 ui 对象`;
  const type = String(ui.type || '').trim();
  if (type === 'open_form') {
    const pageId = String(ui.pageId || '');
    if (!pageId) return `${where}是打开表单，还没选目标页面`;
    const page = agentPages.value.find((item) => item.id === pageId);
    if (!page) return `${where}引用的页面 ${pageId} 不在本 Agent 的 pages 里`;
    if (pageKind(page) === 'component') return `${where}是打开表单，目标页面必须是表单页`;
  } else if (type.startsWith('custom.')) {
    if (!/^custom\.[A-Za-z0-9_-][A-Za-z0-9_.-]{0,63}$/.test(type)) return `${where}的自定义类型名不合法（custom.<名称>）`;
    const componentId = String(ui.componentId || '');
    if (!componentId) return `${where}是交互组件，还没选目标组件`;
    const page = agentPages.value.find((item) => item.id === componentId);
    if (!page) return `${where}引用的组件 ${componentId} 不在本 Agent 的 pages 里`;
    if (pageKind(page) !== 'component') return `${where}是交互组件，目标必须是交互组件页（kind=component）`;
  } else if (type === 'job') {
    if (!String(ui.jobId || '').trim()) return `${where}是任务进度界面，必须指定「任务 ID」取自工具返回的哪个字段（例如 ticketId）`;
  } else if (type === 'artifact') {
    const data = ui.data;
    if (!data || typeof data !== 'object' || !String(data.html || '').trim()) {
      return `${where}是产出物界面，必须指定「HTML 内容」取自工具返回的哪个字段（例如 html）`;
    }
  } else {
    return `${where}的界面类型不合法（open_form / job / artifact / custom.<名称>）`;
  }
  return '';
}

function validateBindingDraft(): string {
  const tool = bindingEditor.tool.trim();
  if (!tool) return '请选择触发工具';
  if (!/^[a-zA-Z][a-zA-Z0-9_]{0,127}$/.test(tool)) return '工具名不合法';
  if (form.uiBindings.some((binding, index) => binding.tool === tool && index !== bindingEditor.index)) {
    return `工具「${toolLabel(tool)}」已经有一条绑定；每个工具只能绑定一个界面`;
  }
  const when = bindingEditor.when.trim();
  if (when && !when.startsWith('$.')) return '自定义触发条件需是以 $. 开头的路径（例如 $.ok）；一般直接用上面的预设即可';
  return '';
}

function commitBindingEditor(): void {
  bindingEditor.error = '';
  let parsed: any;
  try {
    parsed = JSON.parse(bindingEditor.jsonText || '{}');
  } catch {
    bindingEditor.error = '结果映射 JSON 解析失败，请检查格式（引号、逗号、括号）';
    return;
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    bindingEditor.error = '结果映射必须是一个 JSON 对象';
    return;
  }
  bindingEditor.ui = parsed;
  const problem = validateBindingDraft() || uiDirectiveProblem(parsed, '这条绑定');
  if (problem) {
    bindingEditor.error = problem;
    return;
  }
  const original = bindingEditor.index >= 0 ? form.uiBindings[bindingEditor.index] : null;
  const next: BusinessAgentUiBinding = {
    ...(original || {}),
    tool: bindingEditor.tool.trim(),
    ui: cloneJson(parsed),
  };
  const when = bindingEditor.when.trim();
  if (when) next.when = when;
  else delete next.when;
  if (bindingEditor.index >= 0) form.uiBindings.splice(bindingEditor.index, 1, next);
  else form.uiBindings.push(next);
  closeBindingEditor();
  message.success('绑定已写入草稿：点右上角「保存」持久化，点「发布」后在对话中生效');
}

function validateFlowsAndBindings(): string {
  const seenFlowIds = new Set<string>();
  for (const [flowIndex, flow] of form.flows.entries()) {
    const fid = String(flow.id || '').trim();
    const name = String(flow.title || '').trim() || fid || `第 ${flowIndex + 1} 个流程`;
    if (!KEY_RE.test(fid)) return `流程「${name}」的 ID 不合法：小写字母开头，只能含小写字母、数字、下划线、短横线（2–48 位）`;
    if (seenFlowIds.has(fid)) return `流程 ID「${fid}」重复，请改名`;
    seenFlowIds.add(fid);
    if (!String(flow.title || '').trim()) return `流程「${fid}」缺少名称`;
    if (String(flow.title).length > 120) return `流程「${name}」的名称不能超过 120 字`;
    if (!flow.steps.length) return `流程「${name}」还没有阶段：请至少添加一个阶段`;
    for (const [stepIndex, step] of flow.steps.entries()) {
      const label = `流程「${name}」第 ${stepIndex + 1} 步`;
      if (!STAGE_TYPE_LABELS[step.type]) return `${label}的类型不合法（open_form / job / artifact / custom）`;
      if (step.title && String(step.title).length > 100) return `${label}的标题不能超过 100 字`;
      if (step.type === 'open_form') {
        const page = agentPages.value.find((item) => item.id === step.pageId);
        if (!step.pageId) return `${label}（打开表单）还没选目标页面`;
        if (!page) return `${label}引用的页面 ${step.pageId} 不在本 Agent 的 pages 里`;
        if (pageKind(page) === 'component') return `${label}是打开表单，目标页面必须是表单页`;
      }
      if (step.type === 'custom') {
        const page = agentPages.value.find((item) => item.id === step.componentId);
        if (!step.componentId) return `${label}（交互组件）还没选目标组件`;
        if (!page) return `${label}引用的组件 ${step.componentId} 不在本 Agent 的 pages 里`;
        if (pageKind(page) !== 'component') return `${label}是交互组件，目标必须是交互组件页（kind=component）`;
      }
    }
  }
  const seenTools = new Set<string>();
  for (const [index, binding] of form.uiBindings.entries()) {
    const where = `第 ${index + 1} 条绑定`;
    const tool = String(binding.tool || '').trim();
    if (!/^[a-zA-Z][a-zA-Z0-9_]{0,127}$/.test(tool)) return `${where}的工具名不合法`;
    if (seenTools.has(tool)) return `工具「${toolLabel(tool)}」重复绑定了多个界面`;
    seenTools.add(tool);
    const when = String(binding.when || '').trim();
    if (when && !when.startsWith('$.')) return `${where}的触发条件需以 $. 开头（如 $.ok），留空表示总是触发`;
    const problem = uiDirectiveProblem(binding.ui, where);
    if (problem) return problem;
  }
  return '';
}

/* ---- T-0114b：AI 生成流程（建议只进草稿；保存/发布后才生效） ---- */

interface AiFlowState {
  intent: string;
  loading: boolean;
  error: string;
  result: BusinessAgentAiFlowResult | null;
  confirmApply: boolean;
}

const aiFlow = reactive<AiFlowState>({ intent: '', loading: false, error: '', result: null, confirmApply: false });

const aiExtraTools = computed<string[]>(() => {
  const list = aiFlow.result?.proposal?.recommendedTools || [];
  return list.filter((tool) => tool && !form.toolAllowlist.includes(tool));
});

async function runAiFlowSuggest(): Promise<void> {
  if (aiFlow.loading) return;
  const intent = aiFlow.intent.trim();
  aiFlow.confirmApply = false;
  if (!intent) {
    aiFlow.error = '先用一两句话描述你的业务需求（用户要做什么、会经历哪些环节）';
    return;
  }
  aiFlow.loading = true;
  aiFlow.error = '';
  aiFlow.result = null;
  try {
    const res = await aiSuggestFlow(intent, agent.value?.id);
    aiFlow.result = res;
    if (!res.ok) aiFlow.error = res.error || 'AI 没有给出可用的建议';
  } catch (error: any) {
    aiFlow.error = `AI 生成失败：${errorText(error)}`;
  } finally {
    aiFlow.loading = false;
  }
}

function askApplyAiFlow(): void {
  const proposal = aiFlow.result?.proposal;
  if (!proposal) return;
  if (!form.flows.length && !form.uiBindings.length && !aiExtraTools.value.length) {
    applyAiFlowProposal();
    return;
  }
  aiFlow.confirmApply = true;
}

function applyAiFlowProposal(): void {
  const proposal = aiFlow.result?.proposal;
  if (!proposal) return;
  form.flows = cloneJson(proposal.flows || []);
  form.uiBindings = cloneJson(proposal.uiBindings || []);
  const extra = aiExtraTools.value;
  if (extra.length) form.toolAllowlist = [...form.toolAllowlist, ...extra];
  closeStage();
  closeBindingEditor();
  flowRename.index = -1;
  aiFlow.confirmApply = false;
  message.success('已应用到草稿：请检查阶段与绑定，点右上角「保存」持久化，点「发布」生效');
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

  const flowsProblem = validateFlowsAndBindings();
  if (flowsProblem) return fail(flowsProblem, 'flows');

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
    flows: cloneJson(form.flows),
    uiBindings: cloneJson(form.uiBindings),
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
.pack-prompt-alert { margin-bottom: 10px; border-radius: 10px; font-size: 12px; line-height: 1.7; }
.pack-prompt-link { margin-left: 6px; color: #3157d5; font-weight: 600; }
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

/* ---- 流程与界面（T-0113a） ---- */
.flows-section {
  gap: 0;
}
.flows-intro {
  margin-bottom: 14px;
}
.flows-intro-note {
  display: block;
  margin-top: 4px;
  color: #7a8797;
  font-size: 12px;
}
.flows-stats {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 18px;
  padding: 10px 14px;
  margin-bottom: 18px;
  border-radius: 10px;
  background: #f6f8fd;
  color: #5a6880;
  font-size: 12.5px;
}
.flows-stat strong {
  margin-right: 2px;
  color: #17233d;
  font-size: 15px;
}
.flows-block {
  margin-bottom: 26px;
  min-width: 0;
}
.flows-block-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 10px;
}
.flows-block-heading {
  min-width: 0;
}
.flows-block-title {
  margin: 0 0 4px;
  color: #17233d;
  font-size: 15px;
  font-weight: 700;
}
.flows-block-desc {
  margin: 0;
  color: #7a8797;
  font-size: 12.5px;
  line-height: 1.65;
}
.flows-empty {
  padding: 14px 16px;
  border: 1px dashed #cdd7e8;
  border-radius: 10px;
  background: #fbfcff;
  color: #7a8797;
  font-size: 12.5px;
  line-height: 1.7;
}
.flow-card {
  padding: 14px 14px 12px;
  margin-bottom: 12px;
  border: 1px solid #e1e8f4;
  border-radius: 12px;
  background: #fff;
}
.flow-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}
.flow-card-title-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  min-width: 0;
}
.flow-card-index {
  padding: 1px 8px;
  border-radius: 999px;
  background: #edf3ff;
  color: #366aff;
  font-size: 11px;
  font-weight: 700;
}
.flow-card-title {
  margin: 0;
  color: #17233d;
  font-size: 15px;
  font-weight: 700;
}
.flow-card-id {
  padding: 1px 6px;
  border-radius: 6px;
  background: #f2f5fa;
  color: #5a6880;
  font-size: 11.5px;
}
.flow-card-count {
  color: #7a8797;
  font-size: 11.5px;
}
.flow-card-actions {
  display: flex;
  gap: 2px;
}
.flow-rename-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 6px;
}
.flow-rename-title {
  flex: 1 1 220px;
}
.flow-rename-id {
  flex: 0 1 180px;
}
.flow-rename-hint {
  margin-bottom: 10px;
}
.stage-track {
  display: flex;
  align-items: stretch;
  gap: 8px;
  flex-wrap: wrap;
}
.stage-item {
  display: flex;
}
.stage-card {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 4px;
  min-width: 156px;
  max-width: 230px;
  padding: 10px 12px;
  border: 1px solid #dfe7f4;
  border-radius: 10px;
  background: #fbfcff;
  cursor: pointer;
  text-align: left;
  font-family: inherit;
  transition: border-color 0.15s, box-shadow 0.15s, background 0.15s;
}
.stage-card:hover {
  border-color: #9db9ff;
}
.stage-card.is-selected {
  border-color: #366aff;
  background: #fff;
  box-shadow: 0 0 0 2px rgba(54, 106, 255, 0.18);
}
.stage-card-top {
  display: flex;
  align-items: center;
  gap: 6px;
}
.stage-num {
  display: inline-grid;
  place-items: center;
  width: 20px;
  height: 20px;
  border-radius: 50%;
  background: #e8eefc;
  color: #366aff;
  font-size: 11px;
  font-weight: 700;
}
.stage-type {
  padding: 0 7px;
  border-radius: 999px;
  background: #eef4ff;
  color: #2f6bff;
  font-size: 11px;
  font-weight: 700;
  line-height: 18px;
}
.stage-card--job .stage-type,
.stage-card--job .stage-num {
  background: #f2efff;
  color: #6b4fd8;
}
.stage-card--custom .stage-type,
.stage-card--custom .stage-num {
  background: #e7f8f5;
  color: #0d8f86;
}
.stage-card--artifact .stage-type,
.stage-card--artifact .stage-num {
  background: #fff4e0;
  color: #b26a00;
}
.stage-optional {
  padding: 0 5px;
  border: 1px dashed #c8d2e2;
  border-radius: 999px;
  color: #7a8797;
  font-size: 10.5px;
  line-height: 16px;
}
.stage-card-title {
  color: #17233d;
  font-size: 13px;
  font-weight: 600;
  line-height: 1.45;
  overflow-wrap: anywhere;
}
.stage-card-target {
  color: #5a6880;
  font-size: 11.5px;
  line-height: 1.5;
}
.stage-card-trigger {
  color: #366aff;
  font-size: 11.5px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}
.stage-card-trigger.is-unbound {
  color: #b26a00;
}
.stage-arrow {
  display: flex;
  align-items: center;
  padding: 0 1px;
  color: #a9b6ca;
  font-size: 16px;
}
.stage-add-card {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 3px;
  min-width: 96px;
  padding: 10px 12px;
  border: 1px dashed #b9c7de;
  border-radius: 10px;
  background: #fff;
  color: #366aff;
  font-size: 12px;
  font-family: inherit;
  cursor: pointer;
}
.stage-add-card:hover {
  border-color: #366aff;
  background: #f6f9ff;
}
.stage-editor {
  margin-top: 12px;
  padding: 12px 12px 10px;
  border: 1px solid #e3eaf6;
  border-radius: 10px;
  background: #f7f9fe;
}
.stage-editor-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
}
.stage-editor-title {
  color: #26344f;
  font-size: 12.5px;
  font-weight: 700;
}
.flow-field-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px 14px;
}
.flow-field {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
}
.flow-field--wide {
  grid-column: 1 / -1;
}
.flow-label {
  color: #26344f;
  font-size: 12px;
  font-weight: 600;
}
.stage-editor-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  margin-top: 10px;
}
.stage-editor-optional {
  display: flex;
  align-items: center;
  gap: 8px;
  color: #5a6880;
  font-size: 12px;
}
.stage-editor-actions {
  display: flex;
  gap: 6px;
}
.stage-page-problem {
  margin-top: 6px;
}
.binding-row {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 12px;
  margin-bottom: 8px;
  border: 1px solid #e3eaf6;
  border-radius: 10px;
  background: #fff;
}
.binding-row.is-editing {
  border-color: #366aff;
  box-shadow: 0 0 0 2px rgba(54, 106, 255, 0.14);
}
.binding-main {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
}
.binding-tool {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.binding-tool-label {
  color: #17233d;
  font-size: 13px;
  font-weight: 600;
}
.binding-tool-code {
  color: #7a8797;
  font-size: 11px;
}
.binding-warn {
  padding: 0 7px;
  border-radius: 999px;
  background: #fff4e0;
  color: #b26a00;
  font-size: 11px;
  line-height: 18px;
}
.binding-flow {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  color: #26344f;
  font-size: 12.5px;
}
.binding-k {
  margin-right: 2px;
  color: #7a8797;
  font-size: 11px;
}
.binding-when code {
  padding: 1px 5px;
  border-radius: 5px;
  background: #f2f5fa;
  font-size: 11.5px;
}
.binding-arrow {
  color: #a9b6ca;
}
.binding-stage {
  padding: 0 8px;
  border-radius: 999px;
  background: #edf3ff;
  color: #366aff;
  font-size: 11px;
  line-height: 18px;
}
.binding-actions {
  display: flex;
  gap: 2px;
  flex: none;
}
.binding-editor {
  padding: 12px;
  margin: 10px 0 4px;
  border: 1px solid #cfdcf5;
  border-radius: 12px;
  background: #f7f9fe;
}
.binding-editor-head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}
.binding-editor-title {
  color: #17233d;
  font-size: 13px;
  font-weight: 700;
}
.binding-editor-sub {
  flex: 1;
  color: #7a8797;
  font-size: 12px;
}
.binding-editor-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-top: 10px;
}
.page-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding: 8px 10px;
  margin-bottom: 6px;
  border: 1px solid #e8edf7;
  border-radius: 8px;
  background: #fff;
  font-size: 12.5px;
}
.page-kind-badge {
  padding: 0 8px;
  border-radius: 999px;
  background: #eef4ff;
  color: #2f6bff;
  font-size: 11px;
  font-weight: 700;
  line-height: 18px;
}
.page-kind--component {
  background: #e7f8f5;
  color: #0d8f86;
}
.page-title {
  color: #17233d;
  font-weight: 600;
}
.page-id {
  color: #7a8797;
  font-size: 11px;
}
.page-usage {
  margin-left: auto;
  color: #5a6880;
  font-size: 11.5px;
}
.slot-required {
  margin-left: 4px;
  padding: 0 5px;
  border-radius: 999px;
  background: #fdeef0;
  color: #c4374d;
  font-size: 10.5px;
  font-weight: 600;
  line-height: 16px;
}
.slot-prefix {
  color: #7a8797;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
}
.binding-slots {
  margin-top: 12px;
  padding: 10px 12px 8px;
  border: 1px solid #e3eaf6;
  border-radius: 10px;
  background: #fff;
}
.binding-slots-title {
  margin-bottom: 8px;
  color: #26344f;
  font-size: 12.5px;
  font-weight: 700;
}
.binding-slots-foot {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-top: 8px;
}
.binding-advanced-toggle {
  margin-top: 2px;
}
.stage-card--readonly {
  cursor: default;
}
.ai-flow-card {
  padding: 14px 14px 12px;
  border: 1px solid #d9e4fb;
  border-radius: 12px;
  background: linear-gradient(180deg, #f8faff, #ffffff);
}
.ai-flow-input-row {
  display: flex;
  align-items: flex-start;
  gap: 10px;
}
.ai-flow-intent {
  flex: 1;
  min-width: 0;
}
.ai-flow-run-btn {
  flex: none;
}
.ai-flow-error {
  margin-top: 8px;
}
.ai-flow-result {
  margin-top: 12px;
}
.ai-flow-rationale {
  margin: 0 0 8px;
  color: #26344f;
  font-size: 12.5px;
  line-height: 1.6;
}
.ai-flow-block {
  margin-bottom: 12px;
}
.ai-flow-block-title {
  margin-bottom: 6px;
  color: #26344f;
  font-size: 12.5px;
  font-weight: 700;
}
.ai-flow-flow {
  margin-bottom: 8px;
}
.ai-flow-flow-title {
  margin-bottom: 6px;
  color: #17233d;
  font-size: 12.5px;
  font-weight: 600;
}
.ai-flow-flow-title code {
  margin-left: 4px;
  color: #7a8797;
  font-size: 11px;
}
.ai-flow-binding {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding: 3px 0;
  color: #26344f;
  font-size: 12.5px;
}
.ai-flow-binding-tool {
  font-weight: 600;
}
.ai-flow-binding-when {
  color: #7a8797;
  font-size: 11.5px;
}
.ai-flow-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.ai-flow-tag {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 9px;
  border-radius: 999px;
  background: #edf3ff;
  color: #2f6bff;
  font-size: 11.5px;
}
.ai-flow-tag code {
  color: #5a6880;
  font-size: 10.5px;
}
.ai-flow-gaps {
  padding: 10px 12px 8px;
  border: 1px solid #f1e0c0;
  border-radius: 10px;
  background: #fffaf0;
}
.ai-flow-gap {
  padding: 4px 0;
  color: #26344f;
  font-size: 12.5px;
  line-height: 1.6;
}
.ai-flow-gap-title {
  margin: 0 6px;
  color: #17233d;
}
.ai-flow-gap-purpose {
  color: #5a6880;
  font-size: 12px;
}
.ai-flow-questions {
  margin: 0;
  padding-left: 18px;
  color: #26344f;
  font-size: 12.5px;
  line-height: 1.7;
}
.ai-flow-warnings {
  padding: 8px 12px;
  border: 1px dashed #cdd7e8;
  border-radius: 10px;
  background: #fbfcff;
  color: #7a8797;
}
.ai-flow-apply-row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-top: 4px;
  padding-top: 10px;
  border-top: 1px dashed #d9e4fb;
}
.ai-flow-confirm-text {
  color: #b26a00;
  font-size: 12.5px;
}
@media (max-width: 680px) {
  .flow-field-grid {
    grid-template-columns: 1fr;
  }
  .binding-row {
    flex-direction: column;
  }
  .ai-flow-input-row {
    flex-direction: column;
    align-items: stretch;
  }
  .page-usage {
    margin-left: 0;
    flex-basis: 100%;
  }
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
