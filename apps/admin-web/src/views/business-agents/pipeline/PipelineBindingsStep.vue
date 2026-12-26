<template>
  <section class="pp-step">
    <header class="pp-step-head">
      <span class="pp-step-index">04</span>
      <div>
        <h2 class="pp-step-title">Skills / 插件 / 子 Agent</h2>
        <p class="pp-step-desc">给 Agent 绑定可复用的 Skill、可加载的插件，以及可委派的子 Agent。三类相互独立，按需选择。</p>
      </div>
    </header>

    <n-card :bordered="false" class="pp-card" size="large">
      <n-spin :show="loading">
        <n-alert v-if="error" type="error" :bordered="false" class="pp-alert">
          部分选项加载失败：{{ error }}。
          <n-button text type="primary" size="small" @click="emit('retry')">重试</n-button>
        </n-alert>

        <!-- Plugins -->
        <div class="pp-binding-block">
          <div class="pp-block-head">
            <div>
              <h3 class="pp-block-title">插件（DSH Plugins）</h3>
              <p class="pp-block-desc">插件决定 Agent 能使用哪些插件工具。组织级已启用的插件才会出现在这里。</p>
            </div>
            <n-tag size="small" :bordered="false" :type="pluginMode === 'inherit' ? 'success' : 'info'">
              {{ pluginMode === 'inherit' ? '继承全部已启用插件' : `仅绑定 ${draft.pluginIds.length} 个插件` }}
            </n-tag>
          </div>

          <n-alert
            :type="pluginMode === 'inherit' ? 'default' : 'info'"
            :bordered="false"
            :title="pluginMode === 'inherit' ? '当前：pluginIds 为空 → 继承全部已启用插件' : `当前：仅绑定选中的 ${draft.pluginIds.length} 个插件`"
          >
            {{
              pluginMode === 'inherit'
                ? '组织内后续新启用的插件也会自动生效，适合让 Agent 跟随平台的插件策略。'
                : '未勾选的插件不会加载到该 Agent；后续新启用的插件也不会自动加入。'
            }}
          </n-alert>

          <div class="pp-mode-options" role="radiogroup" aria-label="插件绑定方式">
            <div
              class="pp-mode-card"
              :class="{ 'is-active': pluginMode === 'inherit' }"
              role="radio"
              :aria-checked="pluginMode === 'inherit'"
              tabindex="0"
              @click="chooseMode('inherit')"
              @keydown.enter.prevent="chooseMode('inherit')"
              @keydown.space.prevent="chooseMode('inherit')"
            >
              <span class="pp-radio-dot" :class="{ 'is-on': pluginMode === 'inherit' }" aria-hidden="true"></span>
              <div>
                <div class="pp-mode-title">继承全部已启用插件（pluginIds 为空）</div>
                <div class="pp-muted">不单独限制插件：组织里启用的插件都可被该 Agent 加载。</div>
              </div>
            </div>
            <div
              class="pp-mode-card"
              :class="{ 'is-active': pluginMode === 'custom', 'is-disabled': !enabledOrgPlugins.length }"
              role="radio"
              :aria-checked="pluginMode === 'custom'"
              :aria-disabled="!enabledOrgPlugins.length"
              :tabindex="enabledOrgPlugins.length ? 0 : -1"
              @click="chooseMode('custom')"
              @keydown.enter.prevent="chooseMode('custom')"
              @keydown.space.prevent="chooseMode('custom')"
            >
              <span class="pp-radio-dot" :class="{ 'is-on': pluginMode === 'custom' }" aria-hidden="true"></span>
              <div>
                <div class="pp-mode-title">只绑定选中的插件（pluginIds 非空）</div>
                <div class="pp-muted">
                  {{ enabledOrgPlugins.length ? '切换到这一项会先选中当前全部已启用插件，再按需取消。' : '当前没有已启用的组织插件，只能继承全部。' }}
                </div>
              </div>
            </div>
          </div>

          <template v-if="pluginMode === 'custom'">
            <div v-if="!enabledOrgPlugins.length" class="pp-muted">没有已启用的组织插件可供绑定。</div>
            <div class="pp-list">
              <div
                v-for="plugin in enabledOrgPlugins"
                :key="plugin.id"
                class="pp-option-row"
                :class="{ 'is-selected': isPluginSelected(plugin.id) }"
                role="checkbox"
                :aria-checked="isPluginSelected(plugin.id)"
                tabindex="0"
                @click="togglePluginById(plugin.id)"
                @keydown.enter.prevent="togglePluginById(plugin.id)"
                @keydown.space.prevent="togglePluginById(plugin.id)"
              >
                <div @click.stop>
                  <n-checkbox
                    :checked="isPluginSelected(plugin.id)"
                    :aria-label="`绑定插件 ${plugin.name}`"
                    @update:checked="setPluginChecked(plugin.id, $event)"
                  />
                </div>
                <div class="pp-option-main">
                  <div class="pp-option-title-line">
                    <span class="pp-option-name">{{ plugin.name }}</span>
                    <n-tag v-if="plugin.version" size="tiny" :bordered="false">v{{ plugin.version }}</n-tag>
                    <n-tag v-if="suggestedPluginIds.includes(plugin.id)" size="tiny" type="primary" :bordered="false">
                      AI 推荐
                    </n-tag>
                  </div>
                  <p v-if="plugin.description" class="pp-option-desc">{{ plugin.description }}</p>
                  <div class="pp-tool-key">
                    工具（{{ pluginToolCount(plugin) }}）：
                    {{ pluginToolNames(plugin).join('、') || '—' }}
                  </div>
                </div>
              </div>
            </div>

            <div v-if="boundUnavailablePlugins.length" class="pp-unavailable">
              <strong>已绑定但当前未启用 / 不可用的插件</strong>
              <div v-for="row in boundUnavailablePlugins" :key="row.id" class="pp-other-item">
                <code class="pp-code">{{ row.label }}</code>
                <n-button text type="error" size="tiny" @click="removePluginId(row.id)">移除</n-button>
              </div>
              <div class="pp-muted">
                这些 id 仍在 pluginIds 里，保存时会原样保留；如果插件安装记录已被删除，保存会被后端拒绝，请先移除。
              </div>
            </div>

            <div v-if="suggestedPluginIds.length" class="pp-muted">
              AI 推荐的插件已用「AI 推荐」标记；如果它们尚未勾选，可以逐个勾选（或回到步骤①重新应用建议）。
            </div>
          </template>
        </div>

        <!-- Skills -->
        <div class="pp-binding-block">
          <div class="pp-block-head">
            <div>
              <h3 class="pp-block-title">Skills</h3>
              <p class="pp-block-desc">
                只有已发布的 Skill 才能新绑定；已在原配置里绑定的 Skill 会保留可选项。发布 Agent 时会把每个 Skill 固化到当前发布版本。
              </p>
            </div>
            <n-tag size="small" :bordered="false" :type="draft.skillIds.length ? 'info' : 'default'">
              已绑定 {{ draft.skillIds.length }} 个 Skill
            </n-tag>
          </div>

          <div v-if="!skills.length && !loading" class="pp-muted">还没有 Skill。</div>
          <div v-else class="pp-list">
            <div
              v-for="skill in sortedSkills"
              :key="skill.id"
              class="pp-option-row"
              :class="{ 'is-selected': isSkillSelected(skill.id), 'is-disabled': !skillSelectable(skill) }"
              role="checkbox"
              :aria-checked="isSkillSelected(skill.id)"
              :aria-disabled="!skillSelectable(skill)"
              :tabindex="skillSelectable(skill) ? 0 : -1"
              @click="toggleSkill(skill)"
              @keydown.enter.prevent="toggleSkill(skill)"
              @keydown.space.prevent="toggleSkill(skill)"
            >
              <div @click.stop>
                <n-checkbox
                  :checked="isSkillSelected(skill.id)"
                  :disabled="!skillSelectable(skill)"
                  :aria-label="`绑定 Skill ${skill.name || skill.id}`"
                  @update:checked="setSkillChecked(skill.id, $event)"
                />
              </div>
              <div class="pp-option-main">
                <div class="pp-option-title-line">
                  <span class="pp-option-name">{{ skill.name || skill.id }}</span>
                  <n-tag v-if="skillPublished(skill)" size="tiny" type="success" :bordered="false">
                    已发布 v{{ skill.lifecycle?.publishedVersion }}
                  </n-tag>
                  <n-tag v-else size="tiny" type="warning" :bordered="false">未发布</n-tag>
                  <n-tag v-if="skill.lifecycle?.hasUnpublishedChanges" size="tiny" type="warning" :bordered="false">
                    有未发布改动
                  </n-tag>
                  <n-tag v-if="skill.enabled === false" size="tiny" :bordered="false">已停用</n-tag>
                </div>
                <p v-if="skill.description" class="pp-option-desc">{{ skill.description }}</p>
                <div v-if="!skillPublished(skill)" class="pp-comp-reason">
                  <template v-if="skillSelectable(skill)">
                    这是原配置已绑定的 Skill，目前未发布；发布 Agent 前请先到 Skill 管理发布它，或取消绑定。
                  </template>
                  <template v-else>仅已发布的 Skill 可新绑定。</template>
                </div>
              </div>
            </div>
          </div>

          <div v-if="boundUnknownSkills.length" class="pp-unavailable">
            <strong>已绑定但不在 Skill 列表中的 id</strong>
            <div v-for="id in boundUnknownSkills" :key="id" class="pp-other-item">
              <code class="pp-code">{{ id }}</code>
              <n-button text type="error" size="tiny" @click="removeSkillId(id)">移除</n-button>
            </div>
            <div class="pp-muted">这些 id 可能已被删除或不可见，发布校验会失败。</div>
          </div>

          <div v-if="draft.skillIds.length || draft.defaultSkillId" class="pp-default-skill">
            <div class="pp-summary-label" style="margin-bottom: 4px">默认 Skill（可选）</div>
            <n-select
              v-model:value="defaultSkillValue"
              :options="defaultSkillOptions"
              size="small"
              filterable
              aria-label="默认 Skill"
            />
            <div v-if="defaultSkillInvalid" class="pp-warn-text">
              默认 Skill 不在已绑定列表中，发布时会被校验拦截；请重新选择、清除默认值，或把对应 Skill 勾选回来。
            </div>
            <div v-else-if="!draft.skillIds.length" class="pp-muted">先绑定至少一个 Skill 才能设置默认 Skill。</div>
          </div>

          <div v-if="unpublishedBoundSkills.length" class="pp-warning-box">
            有 {{ unpublishedBoundSkills.length }} 个已绑定的 Skill 尚未发布，发布 Agent 时会被后端拦截（bound skill is not published）。
            请先到 Skill 管理发布，或取消这些绑定。
            <div class="pp-chips" style="margin-top: 4px">
              <code v-for="id in unpublishedBoundSkills" :key="id" class="pp-code">{{ skillLabel(id) }}</code>
            </div>
          </div>
        </div>

        <!-- Sub agents -->
        <div class="pp-binding-block">
          <div class="pp-block-head">
            <div>
              <h3 class="pp-block-title">子 Agent</h3>
              <p class="pp-block-desc">
                绑定后，这个 Agent 可以把子任务委派给其它业务 Agent（对方需为 active 且已发布，且不能形成循环）。
                非空 allowlist 时别忘了把委托工具也列入 allowlist。
              </p>
            </div>
            <n-tag size="small" :bordered="false" :type="draft.subAgents.length ? 'info' : 'default'">
              已绑定 {{ draft.subAgents.length }} 个子 Agent
            </n-tag>
          </div>

          <div v-if="!candidateAgents.length && !loading" class="pp-muted">没有可绑定的其它 active Agent。</div>
          <div v-else class="pp-list">
            <div
              v-for="agent in candidateAgents"
              :key="agent.id"
              class="pp-option-row"
              :class="{ 'is-selected': subAgentKeys.has(agent.key), 'is-disabled': !!subAgentDisabledReason(agent) }"
              role="checkbox"
              :aria-checked="subAgentKeys.has(agent.key)"
              :aria-disabled="!!subAgentDisabledReason(agent)"
              :tabindex="subAgentDisabledReason(agent) ? -1 : 0"
              @click="toggleSubAgent(agent)"
              @keydown.enter.prevent="toggleSubAgent(agent)"
              @keydown.space.prevent="toggleSubAgent(agent)"
            >
              <div @click.stop>
                <n-checkbox
                  :checked="subAgentKeys.has(agent.key)"
                  :disabled="!!subAgentDisabledReason(agent)"
                  :aria-label="`绑定子 Agent ${agent.name || agent.key}`"
                  @update:checked="setSubAgentChecked(agent, $event)"
                />
              </div>
              <div class="pp-option-main">
                <div class="pp-option-title-line">
                  <span class="pp-option-name">{{ agent.name || agent.key }}</span>
                  <code class="pp-code">{{ agent.key }}</code>
                  <n-tag size="tiny" :bordered="false" :type="isAgentUsable(agent) ? 'success' : 'default'">
                    v{{ agent.publishedVersion || 0 }}
                  </n-tag>
                  <n-tag v-if="agent.status !== 'active'" size="tiny" type="warning" :bordered="false">
                    {{ agent.status || '未知状态' }}
                  </n-tag>
                </div>
                <p v-if="agent.description" class="pp-option-desc">{{ agent.description }}</p>
                <div v-if="subAgentDisabledReason(agent)" class="pp-comp-reason">{{ subAgentDisabledReason(agent) }}</div>
              </div>
            </div>
          </div>

          <div v-if="draft.subAgents.length" class="pp-list">
            <div class="pp-block-head">
              <h4 class="pp-block-title" style="font-size: 13px">已绑定的子 Agent（{{ draft.subAgents.length }}）</h4>
              <span class="pp-muted">下面的「委派说明」会作为委派工具的说明展示给模型，可留空。</span>
            </div>
            <div v-for="binding in draft.subAgents" :key="binding.key" class="pp-summary-card">
              <div class="pp-option-title-line">
                <strong class="pp-option-name">{{ subAgentName(binding.key) }}</strong>
                <code class="pp-code">{{ binding.key }}</code>
                <n-tag v-if="!subAgentExists(binding.key)" size="tiny" type="warning" :bordered="false">
                  不在当前 Agent 列表中
                </n-tag>
              </div>
              <div class="pp-subagent-desc">
                <span class="pp-summary-label">委派说明</span>
                <n-input
                  v-model:value="binding.description"
                  size="small"
                  placeholder="这个子 Agent 擅长什么、什么时候该委派给它（可选）"
                  :maxlength="500"
                />
              </div>
            </div>
          </div>
        </div>
      </n-spin>
    </n-card>
  </section>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import {
  NAlert,
  NButton,
  NCard,
  NCheckbox,
  NInput,
  NSelect,
  NSpin,
  NTag,
  useMessage,
  type SelectOption,
} from 'naive-ui';
import type { BusinessAgent } from '@/api/business-agents';
import type { DshPlugin } from '@/api/dsh-plugins';
import type { SkillItem } from '@/api/skills';
import { uniqueStrings, type PluginMode, type PipelineDraft } from './types';

/** Sentinel option value for "no default skill" (`defaultSkillId = ''`). */
const NO_DEFAULT_SKILL = '__pipeline_no_default_skill__';

const props = defineProps<{
  draft: PipelineDraft;
  pluginMode: PluginMode;
  plugins: DshPlugin[];
  skills: SkillItem[];
  agents: BusinessAgent[];
  loading: boolean;
  error: string;
  currentAgentId: string;
  currentAgentKey: string;
  /** Skill ids bound when the page loaded: they stay selectable even if unpublished. */
  originalSkillIds: string[];
  suggestedPluginIds: string[];
}>();

const emit = defineEmits<{
  (e: 'update:pluginMode', mode: PluginMode): void;
  (e: 'retry'): void;
}>();

const message = useMessage();

/* ------------------------------ plugins ------------------------------ */

const enabledOrgPlugins = computed(() =>
  (props.plugins || []).filter((plugin) => plugin && plugin.id && plugin.scope !== 'personal' && plugin.enabled),
);

const allPluginById = computed(() => {
  const map = new Map<string, DshPlugin>();
  for (const plugin of props.plugins || []) if (plugin?.id) map.set(plugin.id, plugin);
  return map;
});

function isPluginSelected(id: string): boolean {
  return props.draft.pluginIds.includes(id);
}

function setPluginChecked(pluginId: string, checked: boolean): void {
  const current = new Set(props.draft.pluginIds);
  if (checked) {
    current.add(pluginId);
  } else {
    current.delete(pluginId);
    if (!current.size) {
      message.warning('至少保留一个插件；若要使用全部已启用插件，请选择「继承全部已启用插件」。');
      return;
    }
  }
  props.draft.pluginIds = Array.from(current);
}

function togglePluginById(pluginId: string): void {
  setPluginChecked(pluginId, !isPluginSelected(pluginId));
}

function removePluginId(pluginId: string): void {
  const next = props.draft.pluginIds.filter((id) => id !== pluginId);
  if (props.pluginMode === 'custom' && !next.length) {
    message.warning('至少保留一个插件；若要使用全部已启用插件，请选择「继承全部已启用插件」。');
    return;
  }
  props.draft.pluginIds = next;
}

function chooseMode(mode: PluginMode): void {
  if (mode === props.pluginMode) return;
  if (mode === 'inherit') {
    emit('update:pluginMode', 'inherit');
    props.draft.pluginIds = [];
    return;
  }
  if (!enabledOrgPlugins.value.length) {
    message.warning('当前没有已启用的组织插件，只能继承全部已启用插件。');
    return;
  }
  emit('update:pluginMode', 'custom');
  // A custom (non-empty) selection starts from all currently enabled plugins; the user unchecks what is not needed.
  if (!props.draft.pluginIds.length) {
    props.draft.pluginIds = enabledOrgPlugins.value.map((plugin) => plugin.id);
  }
}

const boundUnavailablePlugins = computed<Array<{ id: string; label: string }>>(() => {
  if (props.pluginMode !== 'custom') return [];
  const enabledIds = new Set(enabledOrgPlugins.value.map((plugin) => plugin.id));
  return props.draft.pluginIds
    .filter((id) => !enabledIds.has(id))
    .map((id) => {
      const found = allPluginById.value.get(id);
      const state = found ? (!found.enabled ? '已停用' : found.scope === 'personal' ? '个人插件' : '当前不可用') : '不在插件安装列表中';
      return {
        id,
        label: found ? `${found.name} · v${found.version || '?'}（${state}）` : `${id}（${state}）`,
      };
    });
});

function pluginToolNames(plugin: DshPlugin): string[] {
  if (Array.isArray(plugin.tool_names) && plugin.tool_names.length) return uniqueStrings(plugin.tool_names);
  const discovered = plugin.availability?.discovered_tools;
  return Array.isArray(discovered) ? uniqueStrings(discovered) : [];
}

function pluginToolCount(plugin: DshPlugin): number {
  const raw = (plugin as any).tool_count;
  const parsed = typeof raw === 'number' ? raw : Number(raw);
  if (raw !== undefined && raw !== null && Number.isFinite(parsed)) return parsed;
  return pluginToolNames(plugin).length;
}

/* ------------------------------- skills ------------------------------- */

const originalSkillSet = computed(() => new Set(props.originalSkillIds || []));
const skillById = computed(() => {
  const map = new Map<string, SkillItem>();
  for (const skill of props.skills || []) if (skill?.id) map.set(skill.id, skill);
  return map;
});

/** A Skill can be pinned at publish only when it has a published version. */
function skillPublished(skill: SkillItem): boolean {
  const version = skill?.lifecycle?.publishedVersion;
  return !!version && String(version).trim() !== '';
}

function skillSelectable(skill: SkillItem): boolean {
  return skillPublished(skill) || originalSkillSet.value.has(skill.id) || props.draft.skillIds.includes(skill.id);
}

function isSkillSelected(id: string): boolean {
  return props.draft.skillIds.includes(id);
}

const sortedSkills = computed<SkillItem[]>(() => {
  const list = (props.skills || []).filter((skill) => !!skill?.id);
  return [...list].sort((a, b) => {
    const selectedDiff = Number(isSkillSelected(b.id)) - Number(isSkillSelected(a.id));
    if (selectedDiff) return selectedDiff;
    return Number(skillPublished(b)) - Number(skillPublished(a));
  });
});

const boundUnknownSkills = computed<string[]>(() => {
  const known = new Set((props.skills || []).map((skill) => skill.id));
  return props.draft.skillIds.filter((id) => !known.has(id));
});

const unpublishedBoundSkills = computed<string[]>(() => {
  const known = skillById.value;
  return props.draft.skillIds.filter((id) => {
    const skill = known.get(id);
    return skill ? !skillPublished(skill) : false;
  });
});

function setSkillChecked(skillId: string, checked: boolean): void {
  const skill = skillById.value.get(skillId);
  if (checked) {
    if (skill && !skillSelectable(skill)) {
      message.warning('仅已发布的 Skill 可新绑定');
      return;
    }
    if (!props.draft.skillIds.includes(skillId)) props.draft.skillIds = [...props.draft.skillIds, skillId];
    return;
  }
  props.draft.skillIds = props.draft.skillIds.filter((id) => id !== skillId);
  if (props.draft.defaultSkillId === skillId) {
    props.draft.defaultSkillId = '';
    message.info('已取消的 Skill 是当前默认 Skill，默认值已一并清空。');
  }
}

function toggleSkill(skill: SkillItem): void {
  if (!skillSelectable(skill) && !isSkillSelected(skill.id)) {
    message.warning('仅已发布的 Skill 可新绑定');
    return;
  }
  setSkillChecked(skill.id, !isSkillSelected(skill.id));
}

function removeSkillId(id: string): void {
  props.draft.skillIds = props.draft.skillIds.filter((item) => item !== id);
  if (props.draft.defaultSkillId === id) props.draft.defaultSkillId = '';
}

function skillLabel(id: string): string {
  return skillById.value.get(id)?.name || id;
}

const defaultSkillInvalid = computed(
  () => !!props.draft.defaultSkillId && !props.draft.skillIds.includes(props.draft.defaultSkillId),
);

const defaultSkillOptions = computed<SelectOption[]>(() => {
  const options: SelectOption[] = [{ label: '不指定默认 Skill', value: NO_DEFAULT_SKILL }];
  for (const id of props.draft.skillIds) {
    const skill = skillById.value.get(id);
    if (!skill) {
      options.push({ label: `${id}（不在 Skill 列表中）`, value: id });
      continue;
    }
    const version = skill.lifecycle?.publishedVersion ? ` · v${skill.lifecycle.publishedVersion}` : ' · 未发布';
    options.push({ label: `${skill.name || id}${version}`, value: id });
  }
  if (defaultSkillInvalid.value) {
    const found = skillById.value.get(props.draft.defaultSkillId);
    options.push({
      label: `${found ? found.name || found.id : props.draft.defaultSkillId}（不在已绑定列表中）`,
      value: props.draft.defaultSkillId,
    });
  }
  return options;
});

const defaultSkillValue = computed<string>({
  get: () => props.draft.defaultSkillId || NO_DEFAULT_SKILL,
  set: (value: string) => {
    props.draft.defaultSkillId = value === NO_DEFAULT_SKILL ? '' : String(value || '');
  },
});

/* ------------------------------ sub-agents ------------------------------ */

const subAgentKeys = computed(() => new Set(props.draft.subAgents.map((item) => item.key)));

function isAgentUsable(agent: BusinessAgent): boolean {
  return agent.status === 'active' && Number(agent.publishedVersion || 0) > 0;
}

/** Selecting `targetKey` closes a cycle if the target can already reach this agent via its own bindings. */
function wouldCreateCycle(targetKey: string): boolean {
  const byKey = new Map<string, BusinessAgent>();
  for (const agent of props.agents || []) if (agent?.key) byKey.set(agent.key, agent);
  const stack: string[] = [targetKey];
  const visited = new Set<string>();
  while (stack.length) {
    const key = stack.pop() as string;
    if (!key || visited.has(key)) continue;
    visited.add(key);
    if (key === props.currentAgentKey) return true;
    const node = byKey.get(key);
    for (const sub of node?.subAgents || []) if (sub?.key) stack.push(sub.key);
  }
  return false;
}

const candidateAgents = computed<BusinessAgent[]>(() => {
  const list = (props.agents || []).filter(
    (agent) => agent && agent.id !== props.currentAgentId && agent.key !== props.currentAgentKey && agent.key,
  );
  const filtered = list.filter((agent) => isAgentUsable(agent) || subAgentKeys.value.has(agent.key) || agent.status === 'active');
  return [...filtered].sort((a, b) => {
    const boundDiff = Number(subAgentKeys.value.has(b.key)) - Number(subAgentKeys.value.has(a.key));
    if (boundDiff) return boundDiff;
    return Number(isAgentUsable(b)) - Number(isAgentUsable(a));
  });
});

function subAgentDisabledReason(agent: BusinessAgent): string {
  if (subAgentKeys.value.has(agent.key)) return '';
  if (agent.key === props.currentAgentKey) return '不能绑定自己';
  if (agent.status !== 'active') return '仅 active 状态的 Agent 可绑定';
  if (Number(agent.publishedVersion || 0) <= 0) return '尚未发布，不能绑定';
  if (wouldCreateCycle(agent.key)) return '会形成循环绑定';
  return '';
}

function setSubAgentChecked(agent: BusinessAgent, checked: boolean): void {
  if (checked) {
    if (subAgentKeys.value.has(agent.key)) return;
    const reason = subAgentDisabledReason(agent);
    if (reason) {
      message.warning(reason);
      return;
    }
    props.draft.subAgents.push({
      key: agent.key,
      description: String(agent.description || '').slice(0, 500),
    });
    return;
  }
  props.draft.subAgents = props.draft.subAgents.filter((item) => item.key !== agent.key);
}

function toggleSubAgent(agent: BusinessAgent): void {
  setSubAgentChecked(agent, !subAgentKeys.value.has(agent.key));
}

function subAgentAgent(key: string): BusinessAgent | undefined {
  return (props.agents || []).find((agent) => agent.key === key);
}

function subAgentName(key: string): string {
  const found = subAgentAgent(key);
  return found ? found.name || found.key : key;
}

function subAgentExists(key: string): boolean {
  return !!subAgentAgent(key);
}
</script>
