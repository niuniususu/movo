<template>
  <section class="pp-step">
    <header class="pp-step-head">
      <span class="pp-step-index">02</span>
      <div>
        <h2 class="pp-step-title">绑定工具</h2>
        <p class="pp-step-desc">从工具目录里挑出这个 Agent 可以使用的工具。工具来自平台控制项、业务工具连接和组织插件，未选择任何工具时不限制平台工具。</p>
      </div>
    </header>

    <n-card :bordered="false" class="pp-card" size="large">
      <n-spin :show="loading">
        <n-alert v-if="error" type="error" :bordered="false" class="pp-alert">
          工具目录加载失败：{{ error }}。
          <n-button text type="primary" size="small" @click="emit('retry')">重试</n-button>
          <div class="pp-muted">在目录恢复前，下方只展示当前 allowlist 里已有的名称，不会写入假数据。</div>
        </n-alert>

        <div class="pp-toolbar">
          <n-input
            v-model:value="keyword"
            class="pp-search"
            clearable
            placeholder="搜索工具名称、key 或描述"
            aria-label="搜索工具"
          >
            <template #prefix>
              <n-icon :component="SearchOutline" />
            </template>
          </n-input>
          <div class="pp-toolbar-meta">
            <span>
              已选 <strong>{{ draft.toolAllowlist.length }}</strong> 个 allowlist 名称
            </span>
            <span v-if="summary" class="pp-muted">
              目录共 {{ summary.total }} 个工具（基础 {{ summary.base }} · 业务 {{ summary.business }} · 插件 {{ summary.plugin }}）
            </span>
            <n-button size="small" secondary :disabled="!hasAllowlist" @click="clearAllowlist">清空 allowlist</n-button>
          </div>
        </div>

        <n-alert
          :type="hasAllowlist ? 'info' : 'default'"
          :bordered="false"
          class="pp-alert"
          :title="hasAllowlist ? `当前状态：仅放行已选的 ${draft.toolAllowlist.length} 个 allowlist 名称` : '当前状态：allowlist 为空，全部平台工具可用'"
        >
          非空 allowlist 只放行选中的平台工具；插件工具不受 allowlist 影响，由步骤④的插件绑定控制。
        </n-alert>

        <div v-if="hasSuggestions" class="pp-ai-suggest-bar">
          <div>
            <n-icon :component="SparklesOutline" />
            <strong> AI 推荐了 {{ suggestedCatalogItems.length }} 个工具</strong>
            （已在列表中置顶并高亮）。推荐不会自动生效，勾选后才会写入 allowlist。
          </div>
          <n-button
            size="small"
            type="primary"
            secondary
            :disabled="!missingSuggestedNames.length"
            @click="selectSuggested"
          >
            {{ missingSuggestedNames.length ? `全部勾选推荐（${missingSuggestedNames.length} 个名称）` : '已全部勾选' }}
          </n-button>
        </div>

        <div v-if="!filteredItems.length && !loading" class="pp-preview-empty" style="height: auto">
          <n-empty :description="items.length ? '没有匹配的工具，试试其它关键词' : '工具目录为空'">
            <template v-if="keyword" #extra>
              <n-button size="small" secondary @click="keyword = ''">清空搜索</n-button>
            </template>
          </n-empty>
        </div>

        <div v-for="group in grouped" :key="group.category" class="pp-group">
          <div class="pp-group-head">
            <span class="pp-group-title">{{ group.category }}</span>
            <span class="pp-group-count">
              {{ group.items.length }} 个工具<template v-if="groupSelectedCount(group.items)"> · 已选 {{ groupSelectedCount(group.items) }}</template>
            </span>
          </div>

          <div class="pp-tool-list">
            <div
              v-for="item in group.items"
              :key="item.key"
              class="pp-tool-row"
              :class="{
                'is-selected': stateOf(item) !== 'none',
                'is-suggested': isSuggested(item),
                'is-disabled': isPlugin(item),
              }"
              @click="onRowClick(item)"
            >
              <div class="pp-tool-check" @click.stop>
                <n-checkbox
                  :checked="stateOf(item) === 'all'"
                  :indeterminate="stateOf(item) === 'partial'"
                  :disabled="isPlugin(item)"
                  :aria-label="`选择工具 ${item.label || item.name || item.key}`"
                  @update:checked="toggle(item, $event)"
                />
              </div>

              <div class="pp-tool-main">
                <div class="pp-tool-title-line">
                  <span class="pp-tool-name">{{ item.label || item.name || item.key }}</span>
                  <n-tag v-if="isSuggested(item)" size="tiny" type="primary" :bordered="false">AI 推荐</n-tag>
                  <n-tag v-if="item.layer === 'base'" size="tiny" :bordered="false">基础</n-tag>
                  <n-tag v-else-if="item.layer === 'business'" size="tiny" type="info" :bordered="false">业务</n-tag>
                  <n-tag v-else-if="isPlugin(item)" size="tiny" :bordered="false">插件</n-tag>
                  <n-tag v-if="item.enabled === false" size="tiny" type="error" :bordered="false">已停用</n-tag>
                  <n-tag v-if="isPlugin(item)" size="tiny" :bordered="false" type="default">
                    插件工具（无需加入 allowlist）
                  </n-tag>
                </div>
                <div class="pp-tool-key">{{ item.key }}</div>
                <div v-if="allowlistHint(item)" class="pp-tool-key">写入 allowlist：{{ allowlistHint(item) }}</div>
                <p v-if="item.description" class="pp-tool-desc">{{ item.description }}</p>
                <p v-if="isPlugin(item)" class="pp-muted">
                  插件由步骤④插件绑定控制：先绑定并启用该插件，它提供的工具才会出现在运行时。
                </p>
              </div>
            </div>
          </div>
        </div>

        <div v-if="missingDelegateTools.length" class="pp-warning-box">
          当前 allowlist 非空，但既没有通用调度工具 <code class="pp-code">call_business_agent</code>，
          也缺少子 Agent 的专用委托工具：<code class="pp-code">{{ missingDelegateTools.join('、') }}</code>。
          运行时编译会跳过未列入 allowlist 的委托工具，已绑定的子 Agent 将无法被调用。
          <div class="pp-chips" style="margin-top: 6px">
            <n-button size="tiny" secondary type="warning" @click="addDelegateTools">
              补上专用委托工具
            </n-button>
            <n-button size="tiny" secondary @click="addGenericDelegateTool">
              只加入通用调度工具 call_business_agent
            </n-button>
          </div>
        </div>

        <div v-if="otherSelected.length" class="pp-other-section">
          <div class="pp-other-head">
            <strong>其它已选</strong>
            <span class="pp-muted">
              这些名称不在当前工具目录里（可能是历史编译名、已删除的工具或子 Agent 委托工具）。默认原样保留，可按需移除。
            </span>
          </div>
          <div v-for="name in otherSelected" :key="name" class="pp-other-item">
            <code class="pp-code">{{ name }}</code>
            <n-button text type="error" size="tiny" @click="removeOther(name)">移除</n-button>
          </div>
        </div>
      </n-spin>
    </n-card>
  </section>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue';
import {
  NAlert,
  NButton,
  NCard,
  NCheckbox,
  NEmpty,
  NIcon,
  NInput,
  NSpin,
  NTag,
  useDialog,
  useMessage,
} from 'naive-ui';
import { SearchOutline, SparklesOutline } from '@vicons/ionicons5';
import type { ToolCatalogItem, ToolCatalogSummary } from '@/api/business-agents';
import {
  PIPELINE_DELEGATE_TOOL,
  delegateToolName,
  isPluginCatalogItem,
  toolAllowlistNames,
  uniqueStrings,
  type PipelineDraft,
} from './types';

const props = defineProps<{
  draft: PipelineDraft;
  items: ToolCatalogItem[];
  categories: string[];
  summary?: ToolCatalogSummary;
  loading: boolean;
  error: string;
  /** Allowlist names recommended by the AI assistant (highlight only until applied here). */
  suggestedAllowlist: string[];
  /** Catalog keys recommended by the AI assistant. */
  suggestedKeys: string[];
}>();

const emit = defineEmits<{
  (e: 'retry'): void;
}>();

const dialog = useDialog();
const message = useMessage();
const keyword = ref('');

const hasSuggestions = computed(
  () => (props.suggestedAllowlist || []).length > 0 || (props.suggestedKeys || []).length > 0,
);
const hasAllowlist = computed(() => props.draft.toolAllowlist.length > 0);

const allowlistSet = computed(() => new Set(props.draft.toolAllowlist));

/** Catalog key -> allowlist names. Plugin tools never participate. */
function namesOf(item: ToolCatalogItem): string[] {
  return toolAllowlistNames(item);
}

function stateOf(item: ToolCatalogItem): 'none' | 'partial' | 'all' {
  const names = namesOf(item);
  if (!names.length) return 'none';
  let selected = 0;
  for (const name of names) if (allowlistSet.value.has(name)) selected += 1;
  if (selected === 0) return 'none';
  return selected === names.length ? 'all' : 'partial';
}

function isPlugin(item: ToolCatalogItem): boolean {
  return isPluginCatalogItem(item);
}

function isSuggested(item: ToolCatalogItem): boolean {
  if (isPluginCatalogItem(item)) return false;
  if ((props.suggestedKeys || []).includes(item.key)) return true;
  return namesOf(item).some((name) => (props.suggestedAllowlist || []).includes(name));
}

/** Show the written allowlist name(s) when they differ from the catalog key. */
function allowlistHint(item: ToolCatalogItem): string {
  if (isPluginCatalogItem(item)) return '';
  const names = namesOf(item);
  if (!names.length) return '';
  if (names.length === 1 && names[0] === item.key) return '';
  return names.join('、');
}

function toggle(item: ToolCatalogItem, checked: boolean): void {
  if (isPluginCatalogItem(item)) return;
  const names = namesOf(item);
  if (!names.length) return;
  const current = new Set(props.draft.toolAllowlist);
  if (checked) names.forEach((name) => current.add(name));
  else names.forEach((name) => current.delete(name));
  props.draft.toolAllowlist = Array.from(current);
}

function onRowClick(item: ToolCatalogItem): void {
  if (isPluginCatalogItem(item)) return;
  toggle(item, stateOf(item) !== 'all');
}

const otherSelected = computed<string[]>(() => {
  const covered = new Set<string>();
  for (const item of props.items) for (const name of namesOf(item)) covered.add(name);
  return props.draft.toolAllowlist.filter((name) => !covered.has(name));
});

const selectedCatalogCount = computed(
  () => props.items.filter((item) => !isPluginCatalogItem(item) && stateOf(item) === 'all').length,
);

const orderedCategories = computed<string[]>(() => {
  const list: string[] = [];
  for (const category of props.categories || []) {
    if (category && !list.includes(category)) list.push(category);
  }
  for (const item of props.items) {
    const category = groupNameOf(item);
    if (!list.includes(category)) list.push(category);
  }
  return list;
});

/**
 * 业务工具按业务分组展示；目录未提供 businessGroup 时回退旧 category
 * （仅当其不是旧的泛化分组「业务工具」），再回退「未分组」。
 */
function groupNameOf(item: ToolCatalogItem): string {
  if (item.layer === 'business') {
    const businessGroup = String(item.businessGroup || '').trim();
    if (businessGroup) return businessGroup;
    const category = String(item.category || '').trim();
    if (category && category !== '业务工具') return category;
    return '未分组';
  }
  return item.category || '未分类';
}

const filteredItems = computed<ToolCatalogItem[]>(() => {
  const query = keyword.value.trim().toLowerCase();
  if (!query) return props.items;
  return props.items.filter((item) =>
    [
      item.name,
      item.label,
      item.key,
      item.description,
      item.category,
      item.businessGroup,
      item.allowlistName,
      item.compiledName,
      ...(Array.isArray(item.compiledNames) ? item.compiledNames : []),
    ].some((value) => String(value || '').toLowerCase().includes(query)),
  );
});

const grouped = computed<Array<{ category: string; items: ToolCatalogItem[] }>>(() => {
  const map = new Map<string, ToolCatalogItem[]>();
  for (const item of filteredItems.value) {
    const category = groupNameOf(item);
    const list = map.get(category) || [];
    list.push(item);
    map.set(category, list);
  }
  return orderedCategories.value
    .filter((category) => (map.get(category) || []).length > 0)
    .map((category) => {
      const list = [...(map.get(category) || [])];
      // AI-recommended tools float to the top of their group; otherwise catalog order is kept.
      list.sort((a, b) => Number(isSuggested(b)) - Number(isSuggested(a)));
      return { category, items: list };
    });
});

function groupSelectedCount(list: ToolCatalogItem[]): number {
  return list.filter((item) => !isPluginCatalogItem(item) && stateOf(item) === 'all').length;
}

const suggestedCatalogItems = computed(() => props.items.filter((item) => isSuggested(item)));

const missingSuggestedNames = computed<string[]>(() => {
  const wanted = new Set<string>();
  for (const name of props.suggestedAllowlist || []) if (String(name || '').trim()) wanted.add(String(name).trim());
  for (const key of props.suggestedKeys || []) {
    const item = props.items.find((entry) => entry.key === key);
    if (item) namesOf(item).forEach((name) => wanted.add(name));
  }
  return Array.from(wanted).filter((name) => !allowlistSet.value.has(name));
});

function selectSuggested(): void {
  const missing = missingSuggestedNames.value;
  if (!missing.length) return;
  props.draft.toolAllowlist = uniqueStrings([...props.draft.toolAllowlist, ...missing]);
  message.success(`已勾选 AI 推荐工具，新增 ${missing.length} 个 allowlist 名称`);
}

/**
 * Non-empty allowlist + bound sub-agents: the compiler keeps only listed tools.
 * Either the generic dispatcher `call_business_agent` is listed (it reaches
 * every bound sub-agent), or every `delegate_to_<key>` tool must be listed.
 */
const missingDelegateTools = computed<string[]>(() => {
  if (!props.draft.toolAllowlist.length) return [];
  if (!props.draft.subAgents.length) return [];
  const allow = new Set(props.draft.toolAllowlist);
  if (allow.has(PIPELINE_DELEGATE_TOOL)) return [];
  const required = uniqueStrings(props.draft.subAgents.map((item) => delegateToolName(item.key)));
  return required.filter((name) => !allow.has(name));
});

function addDelegateTools(): void {
  const missing = missingDelegateTools.value;
  if (!missing.length) return;
  props.draft.toolAllowlist = uniqueStrings([...props.draft.toolAllowlist, ...missing]);
  message.success(`已补上子 Agent 委托工具：${missing.join('、')}`);
}

function addGenericDelegateTool(): void {
  if (props.draft.toolAllowlist.includes(PIPELINE_DELEGATE_TOOL)) return;
  props.draft.toolAllowlist = uniqueStrings([...props.draft.toolAllowlist, PIPELINE_DELEGATE_TOOL]);
  message.success('已加入通用调度工具 call_business_agent');
}

function clearAllowlist(): void {
  if (!props.draft.toolAllowlist.length) return;
  dialog.warning({
    title: '清空 allowlist？',
    content:
      '清空后 allowlist 为空 = 不再限制，所有平台工具与业务工具都可用（包括未在当前目录列出的编译工具）。若只想放开部分工具，请逐个取消勾选。',
    positiveText: '清空 allowlist',
    negativeText: '取消',
    onPositiveClick: () => {
      props.draft.toolAllowlist = [];
      message.success('已清空 allowlist：保存后恢复为全部平台工具可用');
    },
  });
}

function removeOther(name: string): void {
  props.draft.toolAllowlist = props.draft.toolAllowlist.filter((item) => item !== name);
}
</script>
