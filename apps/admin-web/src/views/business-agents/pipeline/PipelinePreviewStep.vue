<template>
  <section class="pp-step">
    <header class="pp-step-head">
      <span class="pp-step-index">05</span>
      <div>
        <h2 class="pp-step-title">预览与发布</h2>
        <p class="pp-step-desc">确认将要保存的内容。保存草稿不会影响线上已发布版本；保存并发布会先生成新草稿版本，再发布并启用这个 Agent。</p>
      </div>
    </header>

    <n-alert v-if="error" type="error" :bordered="false" class="pp-alert">
      部分选项数据加载失败：{{ error }}。摘要里未解析的名称会直接显示原始 key。
      <n-button text type="primary" size="small" @click="emit('retry')">重试</n-button>
    </n-alert>

    <!-- Basic info + instructions -->
    <n-card :bordered="false" class="pp-card" size="large">
      <div class="pp-chips" style="margin-bottom: 12px">
        <n-tag size="small" :bordered="false" :type="statusType">{{ statusLabel }}</n-tag>
        <n-tag size="small" :bordered="false" :type="publishedVersion > 0 ? 'info' : 'default'">
          {{ publishedVersion > 0 ? `发布版本 v${publishedVersion}` : '尚未发布' }}
        </n-tag>
        <n-tag v-if="dirty" size="small" type="warning" :bordered="false">有未保存的改动</n-tag>
        <n-tag v-else size="small" :bordered="false">与已保存草稿一致</n-tag>
        <span v-if="publishedAt" class="pp-muted">最近发布：{{ formatTime(publishedAt) }}</span>
      </div>

      <div class="pp-kv-list">
        <div class="pp-kv-row">
          <span class="pp-kv-key">名称</span>
          <span class="pp-kv-value">
            <template v-if="draft.name.trim()">{{ draft.name }}</template>
            <span v-else class="pp-summary-value--empty">未填写</span>
          </span>
        </div>
        <div class="pp-kv-row">
          <span class="pp-kv-key">Key</span>
          <span class="pp-kv-value">
            <code class="pp-code">{{ draft.key || '—' }}</code>
            <span class="pp-muted">（已有 Agent 的 key 不可修改）</span>
          </span>
        </div>
        <div class="pp-kv-row">
          <span class="pp-kv-key">描述</span>
          <span class="pp-kv-value">
            <template v-if="draft.description.trim()">{{ draft.description }}</template>
            <span v-else class="pp-summary-value--empty">（未填写）</span>
          </span>
        </div>
        <div class="pp-kv-row">
          <span class="pp-kv-key">模型实例</span>
          <span class="pp-kv-value">{{ modelLabel(draft.modelInstanceId) }}</span>
        </div>
      </div>

      <div class="pp-divider"></div>

      <div class="pp-block-head">
        <div>
          <span class="pp-summary-label">指令（Instructions）</span>
          <span class="pp-muted"> · {{ (draft.instructions || '').trim().length }} 字</span>
        </div>
        <button
          v-if="(draft.instructions || '').trim()"
          type="button"
          class="pp-link-btn"
          @click="expanded = !expanded"
        >
          {{ expanded ? '收起指令' : '展开完整指令' }}
        </button>
      </div>
      <pre
        v-if="(draft.instructions || '').trim()"
        class="pp-instructions-preview"
        :class="{ 'is-expanded': expanded }"
        style="margin-top: 8px"
      >{{ draft.instructions }}</pre>
      <div v-else class="pp-muted" style="margin-top: 6px">还没有填写指令。建议至少说明 Agent 的角色、工作步骤与输出要求。</div>
    </n-card>

    <!-- Binding summary -->
    <n-card :bordered="false" class="pp-card" size="large">
      <h3 class="pp-block-title" style="margin-bottom: 12px">绑定摘要</h3>
      <div class="pp-summary-grid">
        <div class="pp-summary-card">
          <div class="pp-summary-title">
            <span>工具</span>
            <n-tag size="tiny" :bordered="false" :type="draft.toolAllowlist.length ? 'info' : 'default'">
              {{ draft.toolAllowlist.length ? `${draft.toolAllowlist.length} 个 allowlist 名称` : 'allowlist 为空' }}
            </n-tag>
          </div>
          <div class="pp-summary-value">
            {{ draft.toolAllowlist.length ? '仅放行下列工具；插件工具不受 allowlist 影响。' : '继承全部平台工具与业务工具（不限制）。' }}
          </div>
          <div v-if="draft.toolAllowlist.length" class="pp-chips">
            <n-tag v-for="name in draft.toolAllowlist.slice(0, 8)" :key="name" size="small" :bordered="false">
              {{ toolLabel(name) }}
            </n-tag>
            <n-tag v-if="draft.toolAllowlist.length > 8" size="small" :bordered="false">
              +{{ draft.toolAllowlist.length - 8 }}
            </n-tag>
          </div>
        </div>

        <div class="pp-summary-card">
          <div class="pp-summary-title">
            <span>UI 页面 / 组件</span>
            <n-tag size="tiny" :bordered="false" :type="draft.pages.length ? 'info' : 'default'">
              {{ draft.pages.length }} 页
            </n-tag>
          </div>
          <div v-if="draft.pages.length" class="pp-chips">
            <n-tag v-for="page in draft.pages" :key="page.id" size="small" :bordered="false">
              {{ page.title || page.id }}
            </n-tag>
          </div>
          <div v-else class="pp-summary-value pp-summary-value--empty">未绑定页面 / 组件。</div>
          <div v-if="legacyPageCount" class="pp-muted">
            其中 {{ legacyPageCount }} 个已有页面不在组件库中，会原样保留。
          </div>
        </div>

        <div class="pp-summary-card">
          <div class="pp-summary-title">
            <span>插件</span>
            <n-tag size="tiny" :bordered="false" :type="draft.pluginIds.length ? 'info' : 'success'">
              {{ draft.pluginIds.length ? `仅绑定 ${draft.pluginIds.length} 个插件` : '继承全部已启用插件' }}
            </n-tag>
          </div>
          <div v-if="draft.pluginIds.length" class="pp-chips">
            <n-tag v-for="id in draft.pluginIds" :key="id" size="small" :bordered="false">
              {{ pluginLabel(id) }}
            </n-tag>
          </div>
          <div v-else class="pp-summary-value">
            pluginIds 为空：组织内所有已启用的插件都可被加载（后续新启用的插件也自动生效）。
          </div>
        </div>

        <div class="pp-summary-card">
          <div class="pp-summary-title">
            <span>Skills</span>
            <n-tag size="tiny" :bordered="false" :type="draft.skillIds.length ? 'info' : 'default'">
              {{ draft.skillIds.length }} 个
            </n-tag>
          </div>
          <div v-if="draft.skillIds.length" class="pp-chips">
            <n-tag v-for="id in draft.skillIds" :key="id" size="small" :bordered="false">
              {{ skillLabel(id) }}<template v-if="draft.defaultSkillId === id"> · 默认</template>
            </n-tag>
          </div>
          <div v-else class="pp-summary-value pp-summary-value--empty">未绑定 Skill。</div>
        </div>

        <div class="pp-summary-card">
          <div class="pp-summary-title">
            <span>子 Agent</span>
            <n-tag size="tiny" :bordered="false" :type="draft.subAgents.length ? 'info' : 'default'">
              {{ draft.subAgents.length }} 个
            </n-tag>
          </div>
          <div v-if="draft.subAgents.length" class="pp-chips">
            <n-tag v-for="binding in draft.subAgents" :key="binding.key" size="small" :bordered="false">
              {{ subAgentLabel(binding.key) }}
            </n-tag>
          </div>
          <div v-else class="pp-summary-value pp-summary-value--empty">未绑定子 Agent。</div>
        </div>

        <div class="pp-summary-card">
          <div class="pp-summary-title">
            <span>其它配置（不随向导修改）</span>
          </div>
          <div class="pp-summary-value">
            流程 flows {{ flowCount }} 条 · UI 绑定 uiBindings {{ uiBindingCount }} 条
          </div>
          <n-button text type="primary" size="small" class="pp-open-flows-btn" @click="emit('open-flows')">
            查看并编辑「流程与界面」→
          </n-button>
          <div class="pp-muted">图标、开场白、卡片、工具审批、知识库等其它字段同样不在本向导的修改范围，保存时保持原值。</div>
        </div>
      </div>
    </n-card>

    <!-- Save payload -->
    <n-card :bordered="false" class="pp-card" size="large">
      <h3 class="pp-block-title" style="margin-bottom: 4px">将保存的字段</h3>
      <p class="pp-block-desc" style="margin-bottom: 10px">
        只提交与本页加载时相比有变化的字段；未列出的字段一律不发送，因而不存在被覆盖的风险。
      </p>
      <div class="pp-field-list">
        <n-tag
          v-for="field in managedFields"
          :key="field.key"
          size="small"
          :bordered="false"
          :type="field.changed ? 'primary' : 'default'"
        >
          {{ field.label }}<template v-if="field.changed"> · 有变化</template>
        </n-tag>
      </div>

      <div class="pp-divider"></div>

      <div class="pp-block-head" style="margin-bottom: 8px">
        <h4 class="pp-block-title" style="font-size: 13px">变更概要（原值 → 新值）</h4>
        <span class="pp-muted">{{ diffs.length ? `${diffs.length} 个字段有变化` : '没有检测到改动' }}</span>
      </div>
      <div v-if="diffs.length" class="pp-diff-list">
        <div v-for="row in diffs" :key="row.field" class="pp-diff-row">
          <span class="pp-diff-field">{{ row.label }}</span>
          <span class="pp-diff-from" :title="row.fromTitle">{{ row.from }}</span>
          <span class="pp-diff-arrow">→</span>
          <span class="pp-diff-to" :title="row.toTitle">{{ row.to }}</span>
          <span v-if="row.delta" class="pp-diff-more">{{ row.delta }}</span>
        </div>
      </div>
      <div v-else class="pp-muted">
        当前草稿与已保存的内容一致。「保存草稿」不会提交任何字段；「保存并发布」会直接发布当前草稿的内容。
      </div>

      <template v-if="unpublishedBoundSkills.length || warnings.length">
        <div class="pp-divider"></div>
        <n-alert v-if="unpublishedBoundSkills.length || warnings.length" type="warning" :bordered="false">
          <template #header>发布前请注意</template>
          <ul class="pp-ai-question-list">
            <li v-for="(warning, index) in warnings" :key="index">{{ warning }}</li>
          </ul>
          <div class="pp-muted">
            这些是前端能提前发现的阻塞项；最终校验以后端发布接口为准，失败时会在这里显示后端返回的原因。
          </div>
        </n-alert>
      </template>
    </n-card>
  </section>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue';
import { NAlert, NButton, NCard, NTag } from 'naive-ui';
import type { ToolCatalogItem } from '@/api/business-agents';
import type { UiComponent } from '@/api/ui-components';
import type { DshPlugin } from '@/api/dsh-plugins';
import type { SkillItem } from '@/api/skills';
import type { ModelInstanceItem } from '@/api/models';
import type { BusinessAgent } from '@/api/business-agents';
import {
  PIPELINE_DELEGATE_TOOL,
  PIPELINE_PAGE_LIMIT,
  delegateToolName,
  isPluginCatalogItem,
  toolAllowlistNames,
  toolDisplayName,
  uniqueStrings,
  type PipelineDraft,
} from './types';

const props = defineProps<{
  draft: PipelineDraft;
  original: PipelineDraft;
  dirty: boolean;
  models: ModelInstanceItem[];
  catalogItems: ToolCatalogItem[];
  components: UiComponent[];
  plugins: DshPlugin[];
  skills: SkillItem[];
  agents: BusinessAgent[];
  status: string;
  publishedVersion: number;
  publishedAt: string;
  flowCount: number;
  uiBindingCount: number;
  /** Page ids referenced by flows / uiBindings (must remain bound). */
  referencedIds: string[];
  loading: boolean;
  error: string;
}>();

const emit = defineEmits<{
  (e: 'retry'): void;
  (e: 'open-flows'): void;
}>();

const expanded = ref(false);

const statusLabel = computed(() => {
  const map: Record<string, string> = { active: '已启用', disabled: '已停用', draft: '草稿' };
  return map[props.status] || props.status || '草稿';
});
const statusType = computed<'success' | 'warning' | 'default'>(() => {
  if (props.status === 'active') return 'success';
  if (props.status === 'disabled') return 'default';
  return 'warning';
});

function formatTime(value: string): string {
  if (!value) return '';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  const pad = (num: number) => String(num).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

/* --------------------------- label resolution --------------------------- */

const modelById = computed(() => {
  const map = new Map<string, ModelInstanceItem>();
  for (const model of props.models || []) if (model?.id) map.set(model.id, model);
  return map;
});

const pluginById = computed(() => {
  const map = new Map<string, DshPlugin>();
  for (const plugin of props.plugins || []) if (plugin?.id) map.set(plugin.id, plugin);
  return map;
});

const skillById = computed(() => {
  const map = new Map<string, SkillItem>();
  for (const skill of props.skills || []) if (skill?.id) map.set(skill.id, skill);
  return map;
});

const agentByKey = computed(() => {
  const map = new Map<string, BusinessAgent>();
  for (const agent of props.agents || []) if (agent?.key) map.set(agent.key, agent);
  return map;
});

const libraryKeySet = computed(() => new Set((props.components || []).map((item) => item.key)));
const legacyPageCount = computed(
  () => (props.draft.pages || []).filter((page) => !libraryKeySet.value.has(page.id)).length,
);

function modelLabel(id: string): string {
  if (!id) return '跟随默认模型';
  const model = modelById.value.get(id);
  return model ? `${model.displayName || model.modelName || id}${model.status && model.status !== 'active' ? '（已停用）' : ''}` : id;
}

/** Resolve an allowlist name (or a catalog key) to its Chinese tool name. */
function toolLabel(nameOrKey: string): string {
  for (const item of props.catalogItems || []) {
    if (isPluginCatalogItem(item)) continue;
    if (item.key === nameOrKey) return toolDisplayName(item);
    if (toolAllowlistNames(item).includes(nameOrKey)) return toolDisplayName(item);
  }
  return nameOrKey;
}

function pluginLabel(id: string): string {
  const plugin = pluginById.value.get(id);
  return plugin ? `${plugin.name}${plugin.version ? ` v${plugin.version}` : ''}` : id;
}

function skillLabel(id: string): string {
  return skillById.value.get(id)?.name || id;
}

function subAgentLabel(key: string): string {
  return agentByKey.value.get(key)?.name || key;
}

const unpublishedBoundSkills = computed<string[]>(() =>
  (props.draft.skillIds || []).filter((id) => {
    const skill = skillById.value.get(id);
    return !!skill && !String(skill.lifecycle?.publishedVersion || '').trim();
  }).map((id) => skillLabel(id)),
);

/* ------------------------------ field lists ------------------------------ */

type DraftKey = keyof PipelineDraft;
const FIELD_META: Array<{ key: DraftKey; label: string; isArray?: boolean }> = [
  { key: 'name', label: '名称' },
  { key: 'description', label: '描述' },
  { key: 'instructions', label: '指令' },
  { key: 'modelInstanceId', label: '模型实例' },
  { key: 'toolAllowlist', label: '工具 allowlist', isArray: true },
  { key: 'pages', label: 'UI 页面', isArray: true },
  { key: 'pluginIds', label: '插件绑定', isArray: true },
  { key: 'skillIds', label: 'Skills', isArray: true },
  { key: 'defaultSkillId', label: '默认 Skill' },
  { key: 'subAgents', label: '子 Agent', isArray: true },
];

function fieldChanged(field: DraftKey): boolean {
  return JSON.stringify(props.draft[field]) !== JSON.stringify(props.original[field]);
}

const managedFields = computed(() =>
  FIELD_META.map((field) => ({ key: field.key, label: field.label, changed: fieldChanged(field.key) })),
);

/* ------------------------------- formatting ------------------------------- */

function shortText(value: unknown, max = 72): string {
  const text = String(value ?? '').replace(/\s+/g, ' ').trim();
  if (!text) return '（空）';
  return text.length > max ? `${text.slice(0, max)}…` : text;
}

function shortLongText(value: unknown, max = 160): string {
  const text = String(value ?? '').replace(/\s+/g, ' ').trim();
  if (!text) return '（空）';
  return text.length > max ? `${text.slice(0, max)}…` : text;
}

function shortList(values: string[], max = 4): string {
  const clean = values.map((value) => String(value ?? '').trim()).filter(Boolean);
  if (!clean.length) return '—';
  return clean.length <= max ? clean.join('、') : `${clean.slice(0, max).join('、')} 等 ${clean.length} 项`;
}

function arrayDelta(field: DraftKey): string {
  const before = (props.original[field] as unknown as any[]) || [];
  const after = (props.draft[field] as unknown as any[]) || [];
  const idOf = (value: any) => (field === 'pages' ? value?.id : field === 'subAgents' ? value?.key : value);
  const beforeSet = new Set((before || []).map(idOf).filter((value) => value !== undefined));
  const afterSet = new Set((after || []).map(idOf).filter((value) => value !== undefined));
  const added = [...afterSet].filter((value) => !beforeSet.has(value)).length;
  const removed = [...beforeSet].filter((value) => !afterSet.has(value)).length;
  if (!added && !removed) return '';
  return `新增 ${added} · 移除 ${removed}`;
}

function summarize(field: DraftKey, value: unknown): string {
  if (field === 'instructions') {
    const text = String(value ?? '');
    return text.trim() ? `${text.trim().length} 字：${shortText(text, 80)}` : '（空）';
  }
  if (field === 'modelInstanceId') return modelLabel(String(value || ''));
  if (field === 'toolAllowlist') {
    const list = (value as string[]) || [];
    return list.length ? `${list.length} 个 allowlist 名称：${shortList(list.map((name) => toolLabel(name)))}` : '继承全部平台工具（allowlist 为空）';
  }
  if (field === 'pluginIds') {
    const list = (value as string[]) || [];
    return list.length ? `仅 ${list.length} 个插件：${shortList(list.map((id) => pluginLabel(id)))}` : '继承全部已启用插件（pluginIds 为空）';
  }
  if (field === 'pages') {
    const list = (value as any[]) || [];
    return list.length ? `${list.length} 页：${shortList(list.map((page) => page?.title || page?.id))}` : '未绑定页面';
  }
  if (field === 'skillIds') {
    const list = (value as string[]) || [];
    return list.length ? `${list.length} 个：${shortList(list.map((id) => skillLabel(id)))}` : '未绑定 Skill';
  }
  if (field === 'defaultSkillId') return value ? skillLabel(String(value)) : '未指定';
  if (field === 'subAgents') {
    const list = (value as any[]) || [];
    return list.length ? `${list.length} 个：${shortList(list.map((binding) => subAgentLabel(binding?.key)))}` : '未绑定子 Agent';
  }
  return shortLongText(value);
}

const diffs = computed(() =>
  FIELD_META.filter((field) => fieldChanged(field.key)).map((field) => {
    const beforeValue = props.original[field.key];
    const afterValue = props.draft[field.key];
    return {
      field: field.key,
      label: field.label,
      from: summarize(field.key, beforeValue),
      fromTitle: typeof beforeValue === 'string' ? beforeValue : JSON.stringify(beforeValue, null, 2),
      to: summarize(field.key, afterValue),
      toTitle: typeof afterValue === 'string' ? afterValue : JSON.stringify(afterValue, null, 2),
      delta: field.isArray ? arrayDelta(field.key) : '',
    };
  }),
);

/* ---------------------------- publish warnings ---------------------------- */

const warnings = computed<string[]>(() => {
  const out: string[] = [];
  const draft = props.draft;

  if (unpublishedBoundSkills.value.length) {
    out.push(
      `有 ${unpublishedBoundSkills.value.length} 个已绑定的 Skill 尚未发布：${unpublishedBoundSkills.value.join('、')}。发布 Agent 时后端会拦截（bound skill is not published），请先发布这些 Skill 或取消绑定。`,
    );
  }
  if (draft.defaultSkillId && !draft.skillIds.includes(draft.defaultSkillId)) {
    out.push('默认 Skill 不在已绑定的 Skill 列表中，发布时会被校验拦截，请在步骤④重新选择或清除默认值。');
  }

  const pageIssues: string[] = [];
  const seen = new Set<string>();
  const pages = draft.pages || [];
  if (pages.length > PIPELINE_PAGE_LIMIT) pageIssues.push(`页面数量 ${pages.length} 超过上限 ${PIPELINE_PAGE_LIMIT}`);
  for (const page of pages) {
    const id = String(page?.id || '');
    if (!/^[a-z][a-z0-9_-]{1,47}$/.test(id)) pageIssues.push(`页面 id「${id || '空'}」不符合小写 key 格式`);
    if (seen.has(id)) pageIssues.push(`页面 id 重复：${id}`);
    seen.add(id);
    if (!String(page?.title || '').trim()) pageIssues.push(`页面 ${id} 缺少标题`);
    if (page?.kind !== 'form' && page?.kind !== 'component') pageIssues.push(`页面 ${id} 的 kind 不是 form / component`);
    if (typeof page?.html !== 'string' || !page.html.trim()) pageIssues.push(`页面 ${id} 缺少 html 内容`);
  }
  out.push(...pageIssues);

  if (draft.toolAllowlist.length && draft.subAgents.length && !draft.toolAllowlist.includes(PIPELINE_DELEGATE_TOOL)) {
    const allow = new Set(draft.toolAllowlist);
    // The generic dispatcher `call_business_agent` (checked above) reaches every
    // bound sub-agent; otherwise each dedicated `delegate_to_<key>` must be listed.
    const required = uniqueStrings(draft.subAgents.map((binding) => delegateToolName(binding.key)));
    const missing = required.filter((name) => !allow.has(name));
    if (missing.length) {
      out.push(
        `工具 allowlist 非空，但既没有通用调度工具 call_business_agent，也缺少子 Agent 的专用委托工具：${missing.join('、')}。运行时编译会跳过未列入 allowlist 的委托工具，绑定的子 Agent 将无法被调用（可在步骤②一键补上）。`,
      );
    }
  }

  const referenced = props.referencedIds || [];
  const missingRefs = referenced.filter((id) => !pages.some((page) => page.id === id));
  if (missingRefs.length) {
    out.push(`流程或 uiBindings 引用的页面不在已选页面中：${missingRefs.join('、')}。`);
  }

  return out;
});
</script>
