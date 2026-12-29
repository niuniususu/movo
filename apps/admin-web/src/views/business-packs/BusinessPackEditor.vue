<template>
  <div class="pack-editor">
    <section class="editor-section identity-section">
      <div class="section-head">
        <div>
          <div class="eyebrow">01 · MANIFEST</div>
          <h2 class="section-title">{{ t('businessPacks.editor.meta') }}</h2>
        </div>
        <span class="mode-badge" :class="pack.mode">{{ modeLabel(pack.mode) }}</span>
      </div>

      <div class="field-grid two">
        <label class="field span-2">
          <span class="field-label">{{ t('businessPacks.editor.name') }}</span>
          <n-input v-model:value="pack.name" placeholder="Business pack name" />
        </label>
        <label class="field">
          <span class="field-label">{{ t('businessPacks.editor.packId') }}</span>
          <n-input v-model:value="pack.id" placeholder="sample-pack" />
        </label>
        <label class="field">
          <span class="field-label">{{ t('businessPacks.editor.version') }}</span>
          <n-input v-model:value="pack.version" placeholder="1.0.0" />
        </label>
        <label class="field">
          <span class="field-label">{{ t('businessPacks.editor.agentKey') }}</span>
          <n-input v-model:value="pack.agentKey" placeholder="sample-agent" />
        </label>
        <label class="field">
          <span class="field-label">{{ t('businessPacks.editor.agentName') }}</span>
          <n-input v-model:value="pack.agentName" placeholder="Sample Agent" />
        </label>
        <label class="field span-2">
          <span class="field-label">{{ t('businessPacks.editor.description') }}</span>
          <n-input v-model:value="pack.description" type="textarea" :autosize="{ minRows: 1, maxRows: 3 }" />
        </label>
        <label class="field span-2">
          <span class="field-label">{{ t('businessPacks.editor.agentDescription') }}</span>
          <n-input v-model:value="pack.agentDescription" type="textarea" :autosize="{ minRows: 1, maxRows: 3 }" />
        </label>
      </div>

      <div class="mode-row">
        <div class="mode-copy">
          <span class="field-label">{{ t('businessPacks.editor.mode') }}</span>
          <p>{{ t('businessPacks.editor.modeSwitch') }}</p>
        </div>
        <n-radio-group v-model:value="mode" class="mode-switch">
          <n-radio-button value="composed">{{ t('businessPacks.mode.composed') }}</n-radio-button>
          <n-radio-button value="custom">{{ t('businessPacks.mode.custom') }}</n-radio-button>
        </n-radio-group>
      </div>
      <div class="mode-hint" :class="pack.mode">{{ pack.mode === 'composed' ? t('businessPacks.modeHint.composed') : t('businessPacks.modeHint.custom') }}</div>
      <div v-if="pack.uiKit && (pack.uiKit.name || pack.uiKit.theme)" class="mode-hint ui-kit-summary" data-pack-uikit>
        <strong>UI Kit</strong> {{ pack.uiKit.name || '—' }}
        <template v-if="pack.uiKit.theme"> · 主题 {{ pack.uiKit.theme }}</template>
        · {{ (pack.uiKit.blocks || []).length }} 个块 · {{ (pack.uiKit.components || []).length }} 个组件
        <template v-if="pack.uiKit.copy && Object.keys(pack.uiKit.copy).length"> · {{ Object.keys(pack.uiKit.copy).length }} 条文案</template>
      </div>
    </section>

    <section class="editor-section stages-section">
      <div class="section-head">
        <div>
          <div class="eyebrow">02 · FLOW</div>
          <h2 class="section-title">{{ t('businessPacks.editor.stages') }} <span class="count-chip">{{ pack.stages.length }}</span></h2>
        </div>
        <n-button type="primary" size="small" secondary @click="addStage">＋ {{ t('businessPacks.editor.addStage') }}</n-button>
      </div>
      <p class="section-help">{{ t('businessPacks.editor.stagesHint') }}</p>

      <div class="stage-list">
        <article v-for="(stage, index) in pack.stages" :key="stage.id + '-' + index" class="stage-card" :class="{ expanded: expanded === stage.id }">
          <div class="stage-bar">
            <button type="button" class="stage-summary" :aria-expanded="expanded === stage.id" @click="toggle(stage.id)">
              <span class="stage-index">{{ index + 1 }}</span>
              <span class="stage-title-wrap">
                <strong>{{ stage.title || t('businessPacks.editor.stage', { index: index + 1 }) }}</strong>
                <span class="stage-meta">
                  <span v-if="pack.mode === 'composed'" class="role-pill base">{{ baseAgentName(stage.baseAgent) }}</span>
                  <span v-else class="role-pill custom">{{ stage.role || t('businessPacks.editor.roleDefault') }}</span>
                  <span>{{ t('businessPacks.editor.toolCount', { count: effectiveToolCount(stage) }) }}</span>
                  <span v-if="stage.gate" class="gate-pill">⚑ {{ stage.gate.blockType }}</span>
                </span>
              </span>
              <span class="chevron">{{ expanded === stage.id ? '▴' : '▾' }}</span>
            </button>
            <div class="stage-actions">
              <n-button size="tiny" quaternary :disabled="index === 0" :title="t('businessPacks.editor.up')" @click="moveStage(index, -1)">↑</n-button>
              <n-button size="tiny" quaternary :disabled="index === pack.stages.length - 1" :title="t('businessPacks.editor.down')" @click="moveStage(index, 1)">↓</n-button>
              <n-button size="tiny" quaternary :disabled="pack.stages.length === 1" :title="t('businessPacks.editor.remove')" @click="removeStage(index)">×</n-button>
            </div>
          </div>

          <div v-if="expanded === stage.id" class="stage-body">
            <div class="field-grid two">
              <label class="field">
                <span class="field-label">{{ t('businessPacks.editor.stageTitle') }}</span>
                <n-input v-model:value="stage.title" :placeholder="t('businessPacks.editor.stageTitle')" />
              </label>
              <label class="field">
                <span class="field-label">{{ t('businessPacks.editor.stageId') }}</span>
                <n-input v-model:value="stage.id" placeholder="stage-id" />
              </label>
              <label v-if="pack.mode === 'composed'" class="field">
                <span class="field-label">{{ t('businessPacks.editor.baseAgent') }}</span>
                <n-select
                  :value="stage.baseAgent || null"
                  :options="baseAgentOptions"
                  :placeholder="t('businessPacks.editor.baseAgentPlaceholder')"
                  @update:value="value => setBaseAgent(stage, value)"
                />
              </label>
              <label class="field" :class="{ 'span-2': pack.mode === 'custom' }">
                <span class="field-label">{{ t('businessPacks.editor.role') }}</span>
                <n-input v-model:value="stage.role" :placeholder="t('businessPacks.editor.rolePlaceholder')" />
              </label>
              <label class="field span-2">
                <span class="field-label">{{ t('businessPacks.editor.goal') }}</span>
                <n-input v-model:value="stage.goal" type="textarea" :autosize="{ minRows: 2, maxRows: 4 }" />
              </label>
              <label class="field span-2">
                <span class="field-label">{{ t('businessPacks.editor.tools') }}</span>
                <n-select
                  :value="stage.tools"
                  :options="toolOptions(stage)"
                  multiple filterable tag clearable
                  :max-tag-count="3"
                  :placeholder="t('businessPacks.editor.toolsPlaceholder')"
                  @update:value="value => setTools(stage, value)"
                />
              </label>
              <label class="field span-2">
                <span class="field-label">{{ t('businessPacks.editor.uiBlocks') }}</span>
                <n-select
                  :value="stage.uiBlocks"
                  :options="blockOptionsFor(stage)"
                  multiple filterable clearable
                  :max-tag-count="4"
                  :placeholder="t('businessPacks.editor.uiBlocksPlaceholder')"
                  @update:value="value => setBlocks(stage, value)"
                />
                <span v-if="disallowedBlocks(stage).length" class="field-hint block-hint">
                  当前基础 Agent 未开放：{{ disallowedBlocks(stage).join('、') }}（基础 Agent 的可用标准块已决定业务包的上限，可到「基础 Agent 库」补充）
                </span>
              </label>
            </div>

            <div class="gate-box" :class="{ on: stage.gate }">
              <div class="gate-switch-row">
                <div>
                  <div class="gate-title">{{ t('businessPacks.editor.gate') }}</div>
                  <p class="gate-help">{{ t('businessPacks.editor.gateHint') }}</p>
                </div>
                <n-switch :value="!!stage.gate" @update:value="toggleGate(stage)" />
              </div>
              <div v-if="stage.gate" class="field-grid gate-grid">
                <label class="field">
                  <span class="field-label">{{ t('businessPacks.editor.gateType') }}</span>
                  <n-select :value="stage.gate.blockType" :options="gateBlockOptions(stage)" @update:value="value => setGateBlock(stage, value)" />
                </label>
                <label class="field">
                  <span class="field-label">{{ t('businessPacks.editor.gateActions') }}</span>
                  <n-input
                    :value="(stage.gate.actionKeys || []).join(', ')"
                    :placeholder="t('businessPacks.editor.gateActionsPlaceholder')"
                    @update:value="value => setGateActions(stage, value)"
                  />
                </label>
                <label class="field span-2">
                  <span class="field-label">{{ t('businessPacks.editor.gateDesc') }}</span>
                  <n-input v-model:value="stage.gate.description" />
                </label>
              </div>
            </div>

            <label class="field instructions-field">
              <span class="field-label">{{ t('businessPacks.editor.instructions') }}</span>
              <n-input
                v-model:value="stage.instructions"
                type="textarea"
                :autosize="{ minRows: 3, maxRows: 9 }"
                :placeholder="t('businessPacks.editor.instructionsPlaceholder')"
              />
            </label>
          </div>
        </article>
      </div>

      <button type="button" class="add-stage-line" @click="addStage">＋ {{ t('businessPacks.editor.addStage') }}</button>
    </section>

    <section class="editor-section bindings-section">
      <div class="section-head">
        <div>
          <div class="eyebrow">03 · BINDINGS</div>
          <h2 class="section-title">UI 组件与业务子 Agent 绑定</h2>
        </div>
      </div>
      <p class="section-help">UI 组件库里的自定义组件与已存在的业务 Agent 可以随本业务包一起绑定到生成的业务 Agent 上：组件会成为该 Agent 的交互页面快照；子 Agent 会获得 delegate_to_&lt;key&gt; 专用工具并可被委派。</p>
      <div class="field-grid two bindings-grid">
        <label class="field">
          <span class="field-label">UI 组件库（自定义组件）</span>
          <n-select
            :value="pack.uiComponents || []"
            :options="uiComponentOptions"
            multiple filterable clearable
            :max-tag-count="3"
            placeholder="选择要绑定到业务 Agent 的 UI 组件"
            @update:value="value => setBindings('uiComponents', value)"
          />
        </label>
        <label class="field">
          <span class="field-label">业务子 Agent（可委派的下属 Agent）</span>
          <n-select
            :value="pack.subAgents || []"
            :options="subAgentSelectOptions"
            multiple filterable clearable
            :max-tag-count="3"
            placeholder="选择可被该业务 Agent 调用的业务子 Agent"
            @update:value="value => setBindings('subAgents', value)"
          />
        </label>
      </div>
    </section>

    <section class="editor-section routing-section">
      <div class="section-head">
        <div>
          <div class="eyebrow">04 · DISCOVERY</div>
          <h2 class="section-title">通用对话路由与快捷能力</h2>
        </div>
      </div>
      <p class="section-help">开启后，通用对话会按关键词、Agent 名称、描述与快捷任务判断用户意图并转交给本 Agent；快捷能力会展示在新建会话页，点击即可带上预设任务直接开始，不需要用户先想好怎么说。编译 / 应用后会写入 Agent 的入口配置（entry.routing / entry.capabilities）。</p>
      <div class="routing-toggle">
        <span>允许通用对话自动路由到本 Agent</span>
        <n-switch :value="!!pack.routing?.enabled" @update:value="setRoutingEnabled" />
      </div>
      <div class="field-grid">
        <label class="field span-2">
          <span class="field-label">意图关键词（逗号、顿号或换行分隔）</span>
          <n-input v-model:value="routingKeywordsText" placeholder="路书，行程规划，旅行攻略" />
        </label>
        <label class="field span-2">
          <span class="field-label">快捷能力（每行一条：标题 || 描述 || 点击后发送的任务提示词）</span>
          <n-input
            v-model:value="routingCapabilitiesText"
            type="textarea"
            :autosize="{ minRows: 3, maxRows: 10 }"
            placeholder="云南 5 天 4 晚路书 || 先确认行程规划，再生成可编辑路书 || 帮我规划一次云南旅行…"
          />
        </label>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { NButton, NInput, NRadioButton, NRadioGroup, NSelect, NSwitch } from 'naive-ui';
import { t, useLocale } from '@/composables/i18n';
import { EXTRA_TOOL_NAMES, blockDisplayName, toolDisplayName } from './configGuides';
import type {
  BaseAgentContract,
  BusinessPackMode,
  BusinessPackSpec,
  BusinessPackStage,
} from '@/api/business-packs';
import type { UiComponent } from '@/api/ui-components';

const props = defineProps<{
  baseAgents: BaseAgentContract[];
  standardBlocks: string[];
  uiComponents?: UiComponent[];
  subAgents?: Array<{ key: string; name: string; description: string }>;
}>();
const pack = defineModel<BusinessPackSpec>('pack', { required: true });

function ensureRouting() {
  if (!pack.value.routing) pack.value.routing = { enabled: false, keywords: [], capabilities: [] };
  if (!Array.isArray(pack.value.routing.keywords)) pack.value.routing.keywords = [];
  if (!Array.isArray(pack.value.routing.capabilities)) pack.value.routing.capabilities = [];
  return pack.value.routing;
}
const routingKeywordsText = computed({
  get: () => (pack.value.routing?.keywords || []).join('，'),
  set: (value: string) => {
    const seen = new Set<string>();
    ensureRouting().keywords = String(value || '')
      .split(/[,，、\n]/)
      .map(item => item.trim())
      .filter(item => item && !seen.has(item) && (seen.add(item), true));
  },
});
const routingCapabilitiesText = computed({
  get: () => (pack.value.routing?.capabilities || [])
    .map(item => [item.title || '', item.description || '', item.prompt || ''].join(' || '))
    .join('\n'),
  set: (value: string) => {
    ensureRouting().capabilities = String(value || '')
      .split('\n')
      .map(line => line.trim())
      .filter(Boolean)
      .map((line) => {
        const parts = line.split('||').map(part => part.trim());
        return { title: parts[0] || '', description: parts[1] || '', prompt: parts[2] || parts[1] || '' };
      })
      .filter(item => item.title && item.prompt);
  },
});
function setRoutingEnabled(value: boolean) {
  ensureRouting().enabled = Boolean(value);
}
const expanded = ref<string | null>(null);
const emit = defineEmits<{ (event: 'active-stage', id: string | null): void }>();
const { locale } = useLocale();

const baseAgentMap = computed(() => new Map(props.baseAgents.map((agent) => [agent.id, agent])));
const baseAgentOptions = computed(() => props.baseAgents.map((agent) => ({
  label: agent.name + ' · ' + agent.id + (agent.source === 'custom' ? ' · ' + t('baseAgents.source.custom') : ''),
  value: agent.id,
})));
const uiComponentOptions = computed(() => (props.uiComponents || []).map((item) => ({
  label: `${item.title || item.name} · ${item.key} · ${item.kind}`,
  value: item.key,
})));
const subAgentSelectOptions = computed(() => (props.subAgents || []).map((item) => ({
  label: `${item.name} · ${item.key}`,
  value: item.key,
})));
const extraTools = EXTRA_TOOL_NAMES;

watch(() => pack.value.id, () => {
  expanded.value = pack.value.stages[0]?.id ?? null;
}, { immediate: true });
watch(expanded, (id) => emit('active-stage', id), { immediate: true });

const mode = computed<BusinessPackMode>({
  get: () => pack.value.mode,
  set: (next: BusinessPackMode) => {
    pack.value.mode = next;
    if (next === 'custom') {
      for (const stage of pack.value.stages) stage.baseAgent = null;
    } else {
      const fallback = props.baseAgents[0]?.id || 'intake';
      for (const stage of pack.value.stages) {
        if (!stage.baseAgent) stage.baseAgent = fallback;
      }
    }
  },
});

function modeLabel(value: BusinessPackMode): string {
  return value === 'custom' ? t('businessPacks.mode.custom') : t('businessPacks.mode.composed');
}

function baseAgentName(id?: string | null): string {
  if (!id) return '—';
  const agent = baseAgentMap.value.get(id);
  return agent ? `${agent.name} · ${id}` : id;
}

function toggle(stageId: string): void {
  expanded.value = expanded.value === stageId ? null : stageId;
}

function setBaseAgent(stage: BusinessPackStage, value: any): void {
  stage.baseAgent = value || null;
}

function setTools(stage: BusinessPackStage, value: any): void {
  stage.tools = Array.from(new Set((value || []).map((item: any) => String(item).trim()).filter(Boolean)));
}

function setBlocks(stage: BusinessPackStage, value: any): void {
  stage.uiBlocks = Array.from(new Set((value || []).map((item: any) => String(item).trim()).filter(Boolean)));
  if (stage.gate && !resolvedBlocks(stage).includes(stage.gate.blockType)) stage.gate = null;
}

function resolvedBlocks(stage: BusinessPackStage): string[] {
  if (stage.uiBlocks.length) return stage.uiBlocks;
  if (pack.value.mode === 'composed' && stage.baseAgent) {
    return baseAgentMap.value.get(stage.baseAgent)?.uiBlocks || [];
  }
  return [];
}

function allowedBaseBlocks(stage: BusinessPackStage): string[] {
  if (pack.value.mode !== 'composed' || !stage.baseAgent) return [];
  return baseAgentMap.value.get(stage.baseAgent)?.uiBlocks || [];
}

function disallowedBlocks(stage: BusinessPackStage): string[] {
  const allowed = allowedBaseBlocks(stage);
  if (!allowed.length) return [];
  const allow = new Set(allowed);
  // component:<key> capability tokens are validated by the compiler against
  // the UI component library + pack.uiComponents, not against the base agent.
  return (stage.uiBlocks || []).filter((block) => !block.startsWith('component:') && !allow.has(block));
}

function blockOptionsFor(stage: BusinessPackStage) {
  const allowed = allowedBaseBlocks(stage);
  const allow = new Set(allowed);
  const standard = props.standardBlocks.map((block) => {
    const title = blockDisplayName(block);
    const disallowed = allowed.length > 0 && !allow.has(block);
    return {
      label: (title === block ? block : `${title} · ${block}`) + (disallowed ? '（基础 Agent 未开放）' : ''),
      value: block,
      disabled: disallowed,
    };
  });
  // Unified capability catalog: bound UI-library components are selectable as
  // `component:<key>` stage capabilities (they must also be in uiComponents).
  const bound = new Set(pack.value.uiComponents || []);
  const capabilities = (props.uiComponents || []).map((item) => ({
    label: `业务组件 · ${item.title || item.name} · component:${item.key}` + (bound.has(item.key) ? '' : '（先在上方绑定该 UI 组件）'),
    value: `component:${item.key}`,
    disabled: !bound.has(item.key),
  }));
  return [...standard, ...capabilities];
}

function setBindings(field: 'uiComponents' | 'subAgents', value: any): void {
  const clean = Array.from(new Set((value || []).map((item: any) => String(item).trim()).filter(Boolean)));
  (pack.value as any)[field] = clean;
}

function effectiveToolCount(stage: BusinessPackStage): number {
  if (stage.tools.length) return stage.tools.length;
  if (pack.value.mode === 'composed' && stage.baseAgent) {
    return baseAgentMap.value.get(stage.baseAgent)?.tools.length || 0;
  }
  return 0;
}

function toolOptions(stage: BusinessPackStage): Array<{ label: string; value: string }> {
  const names = new Set<string>(extraTools);
  for (const agent of props.baseAgents) for (const tool of agent.tools) names.add(tool);
  for (const tool of stage.tools) names.add(tool);
  return [...names].sort().map((tool) => {
    const title = toolDisplayName(tool, [], locale.value);
    return { label: title === tool ? tool : `${title} · ${tool}`, value: tool };
  });
}

function gateBlockOptions(stage: BusinessPackStage): Array<{ label: string; value: string }> {
  const blocks = resolvedBlocks(stage).filter((block) => !block.startsWith('component:'));
  return (blocks.length ? blocks : props.standardBlocks).map((block) => {
    const title = blockDisplayName(block);
    return { label: title === block ? block : `${title} · ${block}`, value: block };
  });
}

function toggleGate(stage: BusinessPackStage): void {
  if (stage.gate) {
    stage.gate = null;
    return;
  }
  const preferred = ['config-drawer', 'confirm', 'checklist', 'form', 'choice', 'task', 'markdown'];
  const available = resolvedBlocks(stage);
  let blockType = preferred.find((block) => available.includes(block)) || available[0] || '';
  if (!blockType) {
    blockType = 'confirm';
    stage.uiBlocks = [blockType];
  }
  stage.gate = {
    type: 'block-submitted',
    blockType,
    actionKeys: defaultGateActions(blockType),
    description: '',
  };
}

/** Buttons a user actually clicks on each standard card; auto-filled so operators
 * never have to know action-key vocabulary like ``submit`` / ``confirm``. */
function defaultGateActions(blockType: string): string[] {
  if (blockType === 'confirm' || blockType === 'itinerary-plan' || blockType === 'outline-plan') return ['confirm'];
  // a2ui / component events carry their own action names (button event name /
  // component emit action); leave the list empty so any event advances the gate
  // and the operator can narrow it by typing the action key.
  if (blockType === 'a2ui' || blockType === 'component') return [];
  return ['submit'];
}

function setGateBlock(stage: BusinessPackStage, value: any): void {
  if (!stage.gate) return;
  stage.gate.blockType = value;
  stage.gate.actionKeys = defaultGateActions(String(value || ''));
}

function setGateActions(stage: BusinessPackStage, value: any): void {
  if (!stage.gate) return;
  const keys = String(value || '').split(/[,，\s]+/).map((item: string) => item.trim()).filter(Boolean);
  stage.gate.actionKeys = Array.from(new Set(keys));
}

function addStage(): void {
  const used = new Set(pack.value.stages.map((stage) => stage.id));
  let number = pack.value.stages.length + 1;
  while (used.has(`stage-${number}`)) number += 1;
  const custom = pack.value.mode === 'custom';
  const stage: BusinessPackStage = {
    id: `stage-${number}`,
    title: t('businessPacks.editor.newStageTitle'),
    baseAgent: custom ? null : (props.baseAgents[0]?.id || 'intake'),
    role: custom ? t('businessPacks.editor.roleDefault') : '',
    goal: t('businessPacks.editor.newStageGoal'),
    tools: custom ? ['ui_block'] : [],
    uiBlocks: custom ? ['markdown'] : [],
    gate: null,
    instructions: '',
    inputs: [],
    outputs: [],
  };
  pack.value.stages.push(stage);
  expanded.value = stage.id;
}

function removeStage(index: number): void {
  if (pack.value.stages.length <= 1) return;
  const [removed] = pack.value.stages.splice(index, 1);
  if (removed && expanded.value === removed.id) {
    expanded.value = pack.value.stages[Math.max(0, index - 1)]?.id ?? null;
  }
}

function moveStage(index: number, delta: number): void {
  const target = index + delta;
  if (target < 0 || target >= pack.value.stages.length) return;
  const next = [...pack.value.stages];
  [next[index], next[target]] = [next[target], next[index]];
  pack.value.stages = next;
}
</script>

<style scoped>
.pack-editor { display: flex; flex-direction: column; gap: 14px; }
.editor-section { background: #fff; border: 1px solid #e2e8f1; border-radius: 16px; padding: 16px; box-shadow: 0 8px 28px rgba(26, 43, 79, .045); }
.section-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; margin-bottom: 12px; }
.eyebrow { font-size: 9px; letter-spacing: .16em; font-weight: 780; color: #8a99af; margin-bottom: 3px; }
.section-title { margin: 0; font-size: 15px; font-weight: 760; color: #1b2a48; display: flex; align-items: center; gap: 6px; }
.count-chip { display: inline-grid; place-items: center; min-width: 20px; height: 18px; padding: 0 6px; border-radius: 999px; background: #edf2fb; color: #47618f; font-size: 10px; }
.section-help { margin: -4px 0 12px; font-size: 11px; line-height: 1.55; color: #7f8fa7; }
.mode-badge { font-size: 10px; font-weight: 700; border-radius: 999px; padding: 3px 9px; background: #eaf1ff; color: #2b4c96; }
.mode-badge.custom { background: #f3eefa; color: #604385; }
.field-grid { display: grid; gap: 10px; }
.field-grid.two { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.span-2 { grid-column: span 2; }
.field { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.field-label { font-size: 10px; font-weight: 700; letter-spacing: .02em; color: #566886; }
.field :deep(.n-input), .field :deep(.n-select) { font-size: 12px; }
.mode-row { display: flex; align-items: center; justify-content: space-between; gap: 14px; margin-top: 13px; padding-top: 13px; border-top: 1px dashed #e2e8f1; }
.mode-copy p { margin: 4px 0 0; font-size: 10px; color: #8a99ae; line-height: 1.45; max-width: 420px; }
.mode-switch { flex: none; }
.mode-hint { margin-top: 8px; border-radius: 9px; padding: 8px 10px; font-size: 11px; line-height: 1.5; }
.mode-hint.composed { background: #f0f5ff; color: #3c568a; }
.mode-hint.custom { background: #f7f1fc; color: #644886; }
.stage-list { display: flex; flex-direction: column; gap: 9px; }
.stage-card { border: 1px solid #dfe6f0; border-radius: 12px; background: #fbfcfe; overflow: hidden; transition: border-color .16s, box-shadow .16s; }
.stage-card.expanded { border-color: #b9c8e8; box-shadow: 0 5px 18px rgba(37, 63, 115, .07); background: #fff; }
.stage-bar { display: flex; align-items: stretch; gap: 2px; }
.stage-summary { flex: 1; display: flex; align-items: center; gap: 10px; min-width: 0; border: 0; background: transparent; padding: 10px 6px 10px 11px; text-align: left; cursor: pointer; font: inherit; color: inherit; }
.stage-summary:hover { background: #f4f7fd; }
.stage-index { flex: none; display: grid; place-items: center; width: 25px; height: 25px; border-radius: 8px; background: #22345c; color: #fff; font-size: 11px; font-weight: 760; }
.stage-title-wrap { min-width: 0; flex: 1; display: flex; flex-direction: column; gap: 3px; }
.stage-title-wrap strong { font-size: 12px; color: #1d2d4a; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.stage-meta { display: flex; align-items: center; flex-wrap: wrap; gap: 5px; font-size: 9px; color: #8292a9; }
.role-pill { padding: 1px 5px; border-radius: 4px; }
.role-pill.base { background: #eaf2ff; color: #355597; }
.role-pill.custom { background: #f4edfc; color: #68488a; }
.gate-pill { color: #7e591d; background: #fff1db; border-radius: 4px; padding: 1px 5px; }
.chevron { flex: none; color: #8a99ae; font-size: 11px; padding-right: 3px; }
.stage-actions { display: flex; align-items: center; gap: 1px; padding-right: 6px; }
.stage-body { display: flex; flex-direction: column; gap: 12px; padding: 4px 12px 13px; border-top: 1px solid #e7edf5; background: #fff; }
.gate-box { border: 1px solid #e5eaf2; border-radius: 10px; padding: 10px; background: #fafbfd; }
.gate-box.on { border-color: #ecd9b7; background: #fffaf2; }
.gate-switch-row { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.gate-title { font-size: 11px; font-weight: 720; color: #374b6c; }
.gate-help { margin: 4px 0 0; font-size: 10px; color: #8190a7; line-height: 1.5; max-width: 520px; }
.gate-grid { margin-top: 10px; }
.instructions-field { margin-top: 1px; }
.add-stage-line { margin-top: 10px; width: 100%; border: 1px dashed #b9c8df; border-radius: 10px; background: #f8faff; color: #496088; padding: 9px; font: inherit; font-size: 11px; font-weight: 650; cursor: pointer; }
.add-stage-line:hover { border-color: #6c8cd0; background: #f1f6ff; color: #294a8f; }
.bindings-grid { margin-top: 8px; }
.routing-toggle { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 10px; font-size: 11px; font-weight: 680; color: #374b6c; }
.routing-section .field-grid { margin-top: 4px; }
.block-hint { display: block; margin-top: 5px; color: #a36b18; font-size: 10px; line-height: 1.5; }
</style>
