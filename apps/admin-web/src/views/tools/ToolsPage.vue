<template>
  <div class="tools-page page-stack">
    <header class="page-head">
      <div class="page-head-copy">
        <div class="page-title-row">
          <span class="page-title-icon"><n-icon :component="BuildOutline" /></span>
          <h1 class="page-title">工具中心</h1>
        </div>
        <p class="page-subtitle">
          基础工具由平台统一提供、不可删除，可按需停用；业务工具可编辑、停用与删除；插件工具由插件管理统一启停。
        </p>
      </div>
      <div class="page-head-actions">
        <n-button secondary :loading="loading" @click="load">
          <template #icon><n-icon :component="RefreshOutline" /></template>
          刷新
        </n-button>
        <n-button type="primary" strong @click="goCreate">
          <template #icon><n-icon :component="AddOutline" /></template>
          新建工具
        </n-button>
      </div>
    </header>

    <section class="summary-grid" aria-label="工具概览">
      <button
        v-for="card in summaryCards"
        :key="card.key"
        type="button"
        class="summary-card"
        :class="[`summary-card--${card.key}`, { active: layerFilter === card.key }]"
        :aria-pressed="layerFilter === card.key"
        :title="card.title"
        @click="layerFilter = card.key"
      >
        <span class="summary-icon"><n-icon :component="summaryCardIcon(card.key)" /></span>
        <span class="summary-body">
          <span class="summary-label">{{ card.label }}</span>
          <span class="summary-value">{{ card.value }}<em>个</em></span>
          <span class="summary-note">{{ card.note }}</span>
        </span>
      </button>
    </section>

    <n-card class="catalog-card" :bordered="false" size="large">
      <div class="catalog-toolbar">
        <div class="catalog-toolbar-row">
          <n-input v-model:value="keyword" clearable placeholder="搜索工具名称、描述或 key" class="keyword-input">
            <template #prefix><n-icon :component="SearchOutline" /></template>
          </n-input>
          <div class="toolbar-tail">
            <span v-if="resultCountText" class="result-count">{{ resultCountText }}</span>
            <n-button quaternary circle :loading="loading" title="刷新工具目录" aria-label="刷新工具目录" @click="load">
              <template #icon><n-icon :component="RefreshOutline" /></template>
            </n-button>
          </div>
        </div>
        <div class="category-chips" role="group" aria-label="按分类筛选">
          <button
            type="button"
            class="category-chip"
            :class="{ active: category === 'all' }"
            :aria-pressed="category === 'all'"
            @click="category = 'all'"
          >
            全部 <span class="category-count">{{ items.length }}</span>
          </button>
          <button
            v-for="option in categoryOptions"
            :key="option.name"
            type="button"
            class="category-chip"
            :class="{ active: category === option.name }"
            :aria-pressed="category === option.name"
            :disabled="option.count === 0 && category !== option.name"
            @click="category = option.name"
          >
            {{ option.name }} <span class="category-count">{{ option.count }}</span>
          </button>
        </div>
      </div>

      <div class="catalog-body">
        <n-spin :show="loading && items.length > 0">
          <div v-if="loading && !items.length" class="tool-grid" aria-hidden="true">
            <div v-for="index in 6" :key="index" class="tool-card tool-card--skeleton">
              <div class="skeleton-head">
                <n-skeleton circle :width="42" :height="42" />
                <div class="skeleton-lines">
                  <n-skeleton text :width="'58%'" />
                  <n-skeleton text :width="'34%'" />
                </div>
              </div>
              <n-skeleton text :width="'64%'" />
              <n-skeleton text :repeat="2" />
              <div class="skeleton-foot">
                <n-skeleton text :width="'38%'" />
                <n-skeleton text :width="'36%'" />
              </div>
            </div>
          </div>

          <div v-else-if="loadError && !items.length" class="empty-shell">
            <span class="empty-state-icon empty-state-icon--error"><n-icon :component="CloudOfflineOutline" /></span>
            <h2 class="empty-title">工具目录加载失败</h2>
            <p class="empty-desc">{{ loadError }}</p>
            <n-button type="primary" :loading="loading" @click="load">
              <template #icon><n-icon :component="RefreshOutline" /></template>
              重试
            </n-button>
          </div>

          <template v-else-if="items.length">
            <n-alert v-if="loadError" type="error" :bordered="false" class="list-alert" closable @close="loadError = ''">
              <div class="list-alert-row">
                <span>刷新失败，当前展示上次加载的工具目录：{{ loadError }}</span>
                <n-button text type="primary" size="small" @click="load">重试</n-button>
              </div>
            </n-alert>

            <template v-if="layerGroups.length">
              <section
                v-for="group in layerGroups"
                :key="group.layer"
                class="layer-group"
                :class="`layer-group--${group.layer}`"
              >
                <div class="layer-head">
                  <span class="layer-mark"><n-icon :component="layerIcon(group.layer)" /></span>
                  <div class="layer-heading">
                    <h2 class="layer-title">
                      {{ layerLabel(group.layer) }}
                      <span class="layer-count">{{ group.items.length }}</span>
                    </h2>
                    <p class="layer-note">{{ layerNote(group.layer) }}</p>
                  </div>
                  <span class="layer-rule" aria-hidden="true"></span>
                </div>

                <template v-for="section in group.sections" :key="section.key">
                  <div
                    v-if="section.title"
                    class="business-group-head"
                    :data-business-group="section.title"
                  >
                    <h3 class="business-group-title">{{ section.title }}</h3>
                    <span class="business-group-count">{{ section.items.length }} 个工具</span>
                    <span class="layer-rule" aria-hidden="true"></span>
                  </div>
                  <div class="tool-grid">
                  <article
                    v-for="item in section.items"
                    :key="item.key"
                    class="tool-card"
                    :class="[`tool-card--${item.layer}`, { 'is-disabled': !item.enabled }]"
                  >
                    <div class="tool-head">
                      <span class="tool-icon" :class="`tool-icon--${item.layer}`">
                        <span class="tool-icon-glyph" aria-hidden="true">{{ toolIconGlyph(item) }}</span>
                      </span>
                      <div class="tool-title-wrap">
                        <h3 class="tool-name" :title="toolName(item)">{{ toolName(item) }}</h3>
                        <div class="tool-key" :title="item.key">{{ item.key }}</div>
                      </div>
                    </div>

                    <div class="tool-badges">
                      <span class="layer-badge" :class="`layer-badge--${item.layer}`">{{ layerLabel(item.layer) }}</span>
                      <span class="tool-category">{{ item.category }}</span>
                      <span v-if="item.configurable" class="config-badge">需配置</span>
                    </div>

                    <p class="tool-desc" :class="{ 'is-empty': !item.description }">{{ item.description || '暂无描述' }}</p>
                    <div class="tool-source">来源 <span :title="item.source">{{ item.source || '未标注' }}</span></div>

                    <div class="tool-foot">
                      <div class="tool-state">
                        <template v-if="item.toggleable">
                          <n-switch
                            :value="item.enabled"
                            size="small"
                            :loading="isToggling(item.key)"
                            :disabled="isToggling(item.key)"
                            :aria-label="`${item.enabled ? '停用' : '启用'}${toolName(item)}`"
                            @update:value="(value: boolean) => toggleTool(item, value)"
                          />
                          <span class="state-label" :class="{ 'state-label--off': !item.enabled }">
                            {{ item.enabled ? '已启用' : '已停用' }}
                          </span>
                        </template>
                        <span v-else class="state-pill" :class="{ 'state-pill--off': !item.enabled }">
                          <i class="state-dot" aria-hidden="true"></i>{{ item.enabled ? '已启用' : '已停用' }}
                        </span>
                      </div>

                      <div class="tool-actions">
                        <n-button v-if="item.configurable && item.configUrl" size="small" secondary @click="openConfig(item)">
                          配置
                        </n-button>
                        <n-button v-if="item.layer === 'business'" size="small" secondary @click="openEdit(item)">
                          编辑
                        </n-button>
                        <n-button
                          v-if="item.layer === 'plugin'"
                          size="small"
                          quaternary
                          type="primary"
                          @click="openPluginManager"
                        >
                          插件管理
                        </n-button>
                        <n-button
                          v-if="item.layer === 'business' && toolAccessExtension && businessToolId(item)"
                          class="access-action"
                          size="small"
                          quaternary
                          circle
                          title="访问权限"
                          aria-label="访问权限"
                          @click="openAccess(item)"
                        >
                          <template #icon><n-icon :component="ShieldCheckmarkOutline" /></template>
                        </n-button>
                        <n-tooltip v-if="item.layer === 'base'" trigger="hover" :delay="250" placement="top">
                          <template #trigger>
                            <span
                              class="lock-mark"
                              tabindex="0"
                              role="img"
                              aria-label="基础工具不可删除，可停用"
                            >
                              <n-icon :component="LockClosedOutline" />
                            </span>
                          </template>
                          基础工具不可删除，可停用
                        </n-tooltip>
                        <n-popconfirm
                          v-if="item.deletable"
                          :negative-text="'取消'"
                          :positive-text="'删除'"
                          :positive-button-props="{ type: 'error', loading: deletingKey === item.key }"
                          @positive-click="confirmDelete(item)"
                        >
                          <template #trigger>
                            <n-button size="small" quaternary type="error" :disabled="deletingKey === item.key">
                              删除
                            </n-button>
                          </template>
                          <div class="delete-confirm">
                            <div>确定删除「{{ toolName(item) }}」吗？</div>
                            <div class="delete-confirm-hint">删除后不可恢复；如有 Agent 或知识库正在引用，会在此提示。</div>
                          </div>
                        </n-popconfirm>
                      </div>
                    </div>
                  </article>
                  </div>
                </template>
              </section>
            </template>

            <div v-else class="empty-shell empty-shell--compact">
              <span class="empty-state-icon"><n-icon :component="SearchOutline" /></span>
              <h2 class="empty-title">没有找到匹配的工具</h2>
              <p class="empty-desc">试试调整关键词，或者清除分类与层级筛选后再看。</p>
              <n-button secondary @click="clearFilters">清除筛选</n-button>
            </div>
          </template>

          <div v-else class="empty-shell">
            <span class="empty-state-icon"><n-icon :component="ExtensionPuzzleOutline" /></span>
            <h2 class="empty-title">工具目录还是空的</h2>
            <p class="empty-desc">
              工具目录由平台基础工具、插件工具与业务工具汇总而成。你可以先新建一个 HTTP / MCP 工具，接入后它会自动出现在这里。
            </p>
            <div class="empty-actions">
              <n-button type="primary" @click="goCreate">
                <template #icon><n-icon :component="AddOutline" /></template>
                新建工具
              </n-button>
              <n-button secondary :loading="loading" @click="load">刷新目录</n-button>
            </div>
          </div>
        </n-spin>
      </div>
    </n-card>

    <n-modal
      v-if="toolAccessExtension"
      v-model:show="accessVisible"
      preset="card"
      :title="`访问权限 · ${accessTool ? toolName(accessTool) : ''}`"
      style="width: min(760px, calc(100vw - 32px))"
    >
      <ResourceAccessExtensionPanel
        v-if="accessVisible && accessTool && businessToolId(accessTool)"
        :resource-id="businessToolId(accessTool)"
        :extension="toolAccessExtension"
      />
    </n-modal>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue';
import { useRouter } from 'vue-router';
import {
  NAlert,
  NButton,
  NCard,
  NIcon,
  NInput,
  NModal,
  NPopconfirm,
  NSkeleton,
  NSpin,
  NSwitch,
  NTooltip,
  useMessage,
} from 'naive-ui';
import {
  AddOutline,
  BriefcaseOutline,
  BuildOutline,
  CloudOfflineOutline,
  CubeOutline,
  ExtensionPuzzleOutline,
  LayersOutline,
  LockClosedOutline,
  RefreshOutline,
  SearchOutline,
  ShieldCheckmarkOutline,
} from '@vicons/ionicons5';
import {
  deleteToolCatalogItem,
  fetchToolCatalog,
  setToolCatalogEnabled,
  type ToolCatalogItem,
  type ToolLayer,
} from '@/api/tools';
import ResourceAccessExtensionPanel from '@/components/resources/ResourceAccessExtensionPanel.vue';
import adminProductUiExtension from '@movo-admin-product-extension';

defineOptions({ name: 'ToolsPage' });

type LayerFilter = 'all' | ToolLayer;

const router = useRouter();
const message = useMessage();
const toolAccessExtension = adminProductUiExtension.toolAccess;

const LAYER_ORDER: ToolLayer[] = ['base', 'plugin', 'business'];
/** Display-only fallback so the category row still makes sense when the API omits `categories`. */
const FALLBACK_CATEGORIES = [
  '联网检索',
  '文档与文件',
  '视觉与媒体',
  '内容与演示',
  '数据与知识',
  '执行沙箱',
  '技能与扩展',
  '交互与编排',
  '业务工具',
  '插件工具',
];
const CATEGORY_ICONS: Record<string, string> = {
  联网检索: '🌐',
  文档与文件: '📄',
  视觉与媒体: '🎨',
  内容与演示: '📽️',
  数据与知识: '📚',
  执行沙箱: '⚙️',
  技能与扩展: '🧩',
  交互与编排: '🧭',
  业务工具: '🧰',
  插件工具: '🧩',
};

const items = ref<ToolCatalogItem[]>([]);
const catalogCategories = ref<string[]>([]);
const loading = ref(true);
const loadError = ref('');
let loadSequence = 0;

const keyword = ref('');
const category = ref('all');
const layerFilter = ref<LayerFilter>('all');
const toggling = reactive<Record<string, boolean>>({});
const deletingKey = ref('');

const accessVisible = ref(false);
const accessTool = ref<ToolCatalogItem | null>(null);

function errorDetail(error: any, fallback: string): string {
  const detail = error?.response?.data?.detail;
  if (typeof detail === 'string' && detail.trim()) return detail.trim();
  if (Array.isArray(detail)) {
    const text = detail
      .map((entry: any) => (typeof entry === 'string' ? entry : entry?.msg || JSON.stringify(entry)))
      .filter(Boolean)
      .join('；');
    if (text) return text;
  }
  const rawMessage = typeof error?.message === 'string' ? error.message : '';
  if (rawMessage && !/^Request failed with status code \d+$/i.test(rawMessage)) return rawMessage;
  return fallback;
}

/* -------------------------------------------------------------------------- */
/* Lookups                                                                    */
/* -------------------------------------------------------------------------- */

function layerLabel(layer: ToolLayer): string {
  if (layer === 'base') return '基础工具 L1';
  if (layer === 'plugin') return '插件工具 L2';
  return '业务工具 L3';
}

function layerIcon(layer: ToolLayer) {
  if (layer === 'base') return CubeOutline;
  if (layer === 'plugin') return ExtensionPuzzleOutline;
  return BriefcaseOutline;
}

function summaryCardIcon(key: LayerFilter) {
  if (key === 'all') return LayersOutline;
  return layerIcon(key);
}

function layerNote(layer: ToolLayer): string {
  if (layer === 'base') return '平台统一提供 · 可停用，不可删除';
  if (layer === 'plugin') return '随插件安装 · 在此只读，启停请前往插件管理';
  return '外部接入 · 可编辑配置、停用与删除';
}

function toolName(item: ToolCatalogItem): string {
  return item.label || item.name || item.key;
}

function toolIconGlyph(item: ToolCatalogItem): string {
  const icon = (item.icon || '').trim();
  const isUrl = /^(?:[a-z][a-z0-9+.-]*:|\/)/i.test(icon);
  const isAsciiName = /^[A-Za-z0-9_:-]+$/.test(icon);
  if (icon && !isUrl && !isAsciiName) return icon;
  return CATEGORY_ICONS[item.category] || (item.layer === 'plugin' ? '🧩' : item.layer === 'business' ? '🧰' : '🧭');
}

function businessToolId(item: ToolCatalogItem): string {
  return (
    item.externalId ||
    item.toolId ||
    (item.key.startsWith('tool:') ? item.key.slice('tool:'.length) : '') ||
    item.id ||
    ''
  ).trim();
}

function isToggling(key: string): boolean {
  return Boolean(toggling[key]);
}

/* -------------------------------------------------------------------------- */
/* Derived lists                                                              */
/* -------------------------------------------------------------------------- */

const categoryOptions = computed(() => {
  const names: string[] = [];
  const add = (raw: string) => {
    const name = String(raw || '').trim();
    if (name && !names.includes(name)) names.push(name);
  };
  for (const name of catalogCategories.value) add(name);
  for (const item of items.value) add(item.category);
  for (const name of FALLBACK_CATEGORIES) add(name);
  return names.map((name) => ({
    name,
    count: items.value.filter((item) => matchesCategory(item, name)).length,
  }));
});

/**
 * 「业务工具」是旧的服务端分类名，语义是“全部业务工具”；业务工具现在按业务分组
 * 分块后，该 chip 仍应筛选出全部业务工具，其余分类按 category 精确匹配。
 */
function matchesCategory(item: ToolCatalogItem, name: string): boolean {
  if (name === '业务工具') return item.layer === 'business' || item.category === name;
  if (item.category === name) return true;
  return item.layer === 'business' && businessGroupOf(item) === name;
}

const filteredItems = computed(() => {
  const query = keyword.value.trim().toLowerCase();
  return items.value.filter((item) => {
    if (layerFilter.value !== 'all' && item.layer !== layerFilter.value) return false;
    if (category.value !== 'all' && !matchesCategory(item, category.value)) return false;
    if (!query) return true;
    return [toolName(item), item.key, item.description || '', item.category, item.businessGroup || ''].some((text) =>
      text.toLowerCase().includes(query),
    );
  });
});

/**
 * 业务工具按业务分组再分块；目录未提供 businessGroup 时回退旧 category
 * （仅当其不是旧的泛化分组「业务工具」），再回退「未分组」。
 */
function businessGroupOf(item: ToolCatalogItem): string {
  const businessGroup = String(item.businessGroup || '').trim();
  if (businessGroup) return businessGroup;
  const category = String(item.category || '').trim();
  if (category && category !== '业务工具') return category;
  return '未分组';
}

interface LayerSection {
  key: string;
  title?: string;
  items: ToolCatalogItem[];
}

const layerGroups = computed(() => {
  const groups: Array<{ layer: ToolLayer; items: ToolCatalogItem[]; sections: LayerSection[] }> = [];
  for (const layer of LAYER_ORDER) {
    const rows = filteredItems.value.filter((item) => item.layer === layer);
    if (!rows.length) continue;
    let sections: LayerSection[];
    if (layer === 'business') {
      const map = new Map<string, ToolCatalogItem[]>();
      for (const item of rows) {
        const name = businessGroupOf(item);
        const list = map.get(name) || [];
        list.push(item);
        map.set(name, list);
      }
      sections = Array.from(map.entries()).map(([name, list]) => ({
        key: `business:${name}`,
        title: name,
        items: list,
      }));
    } else {
      sections = [{ key: layer, items: rows }];
    }
    groups.push({ layer, items: rows, sections });
  }
  return groups;
});

const summaryCards = computed(() => {
  const all = items.value;
  const base = all.filter((item) => item.layer === 'base');
  const plugin = all.filter((item) => item.layer === 'plugin');
  const business = all.filter((item) => item.layer === 'business');
  const enabledIn = (rows: ToolCatalogItem[]) => rows.filter((item) => item.enabled).length;
  return [
    {
      key: 'all' as LayerFilter,
      label: '全部工具',
      value: all.length,
      note: `${enabledIn(all)} 个已启用`,
      title: '显示全部工具',
    },
    {
      key: 'base' as LayerFilter,
      label: '基础工具 L1',
      value: base.length,
      note: `${enabledIn(base)} 个已启用 · 不可删除`,
      title: '只查看基础工具 L1',
    },
    {
      key: 'plugin' as LayerFilter,
      label: '插件工具 L2',
      value: plugin.length,
      note: `${enabledIn(plugin)} 个已启用 · 由插件管理`,
      title: '只查看插件工具 L2',
    },
    {
      key: 'business' as LayerFilter,
      label: '业务工具 L3',
      value: business.length,
      note: `${enabledIn(business)} 个已启用 · 可编辑 / 删除`,
      title: '只查看业务工具 L3',
    },
  ];
});

const hasFilters = computed(
  () => Boolean(keyword.value.trim()) || category.value !== 'all' || layerFilter.value !== 'all',
);

const resultCountText = computed(() => {
  if (!items.value.length) return '';
  return hasFilters.value
    ? `筛选出 ${filteredItems.value.length} / ${items.value.length} 个工具`
    : `共 ${items.value.length} 个工具`;
});

/* -------------------------------------------------------------------------- */
/* Loading + actions                                                          */
/* -------------------------------------------------------------------------- */

async function load(): Promise<void> {
  const seq = ++loadSequence;
  loading.value = true;
  try {
    const catalog = await fetchToolCatalog();
    if (seq !== loadSequence) return;
    items.value = catalog.items;
    catalogCategories.value = catalog.categories;
    loadError.value = '';
    if (category.value !== 'all' && !catalog.items.some((item) => matchesCategory(item, category.value))) {
      category.value = 'all';
    }
    if (layerFilter.value !== 'all' && !catalog.items.some((item) => item.layer === layerFilter.value)) {
      layerFilter.value = 'all';
    }
  } catch (error) {
    if (seq !== loadSequence) return;
    loadError.value = errorDetail(error, '加载工具目录失败，请稍后重试');
  } finally {
    if (seq === loadSequence) loading.value = false;
  }
}

function clearFilters(): void {
  keyword.value = '';
  category.value = 'all';
  layerFilter.value = 'all';
}

function goCreate(): void {
  router.push('/tools/new');
}

function openConfig(item: ToolCatalogItem): void {
  const url = (item.configUrl || '').trim();
  if (!url) {
    message.warning('该工具暂无配置入口');
    return;
  }
  router.push(url);
}

function openEdit(item: ToolCatalogItem): void {
  const id = businessToolId(item);
  if (!id) {
    message.warning('该工具缺少 ID，暂时无法打开编辑页');
    return;
  }
  router.push(`/tools/${encodeURIComponent(id)}/edit`);
}

function openPluginManager(): void {
  router.push('/dsh-plugins');
}

function openAccess(item: ToolCatalogItem): void {
  if (!businessToolId(item)) return;
  accessTool.value = item;
  accessVisible.value = true;
}

async function toggleTool(item: ToolCatalogItem, enabled: boolean): Promise<void> {
  if (!item.toggleable || toggling[item.key]) return;
  toggling[item.key] = true;
  try {
    const updated = await setToolCatalogEnabled(item.key, enabled);
    const next = updated && typeof updated.enabled === 'boolean' ? updated.enabled : enabled;
    const current = items.value.find((row) => row.key === item.key);
    if (current) current.enabled = next;
    message.success(`${next ? '已启用' : '已停用'}「${toolName(item)}」`);
  } catch (error) {
    message.error(errorDetail(error, '更新工具状态失败'), { duration: 6000, keepAliveOnHover: true });
  } finally {
    delete toggling[item.key];
  }
}

async function confirmDelete(item: ToolCatalogItem): Promise<boolean> {
  if (deletingKey.value) return false;
  deletingKey.value = item.key;
  try {
    await deleteToolCatalogItem(item.key, businessToolId(item) || undefined);
    items.value = items.value.filter((row) => row.key !== item.key);
    message.success(`已删除「${toolName(item)}」`);
    if (category.value !== 'all' && !items.value.some((row) => matchesCategory(row, category.value))) {
      category.value = 'all';
    }
    if (layerFilter.value !== 'all' && !items.value.some((row) => row.layer === layerFilter.value)) {
      layerFilter.value = 'all';
    }
    return true;
  } catch (error) {
    message.error(errorDetail(error, '删除工具失败'), { duration: 6000, keepAliveOnHover: true });
    return false;
  } finally {
    deletingKey.value = '';
  }
}

onMounted(() => {
  void load();
});
</script>

<style scoped>
.tools-page {
  height: calc(100vh - 92px);
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.page-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 14px 18px;
  flex-wrap: wrap;
  padding: 0 2px;
}

.page-head-copy {
  min-width: 0;
}

.page-title-row {
  display: flex;
  align-items: center;
  gap: 10px;
}

.page-title-icon {
  display: grid;
  flex: none;
  place-items: center;
  width: 34px;
  height: 34px;
  border-radius: 10px;
  background: linear-gradient(135deg, #edf3ff, #e2ecff);
  color: #2d63ff;
  font-size: 19px;
  box-shadow: inset 0 0 0 1px rgba(54, 106, 255, 0.08);
}

.page-title {
  margin: 0;
  color: #111b3a;
  font-size: 22px;
  font-weight: 800;
  line-height: 1.3;
  letter-spacing: -0.01em;
}

.page-subtitle {
  max-width: 840px;
  margin: 7px 0 0 44px;
  color: #62728b;
  font-size: 13px;
  line-height: 1.65;
}

.page-head-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding-top: 2px;
}

.page-head-actions :deep(svg),
.empty-actions :deep(svg) {
  width: 16px;
  height: 16px;
}

/* ------------------------------- summary --------------------------------- */

.summary-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}

.summary-card {
  position: relative;
  display: flex;
  align-items: flex-start;
  gap: 12px;
  width: 100%;
  padding: 13px 14px;
  border: 1px solid #e3eaf4;
  border-radius: 12px;
  background: #fff;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
  box-shadow: 0 5px 16px rgba(22, 44, 96, 0.045);
  transition:
    border-color 0.2s ease,
    box-shadow 0.2s ease,
    background-color 0.2s ease,
    transform 0.2s ease;
}

.summary-card:hover {
  border-color: #bed1fb;
  box-shadow: 0 10px 24px rgba(33, 58, 126, 0.09);
  transform: translateY(-1px);
}

.summary-card:focus-visible,
.category-chip:focus-visible,
.lock-mark:focus-visible {
  outline: 2px solid #366aff;
  outline-offset: 2px;
}

.summary-card.active {
  border-color: #8eafff;
  background: linear-gradient(180deg, #fbfdff, #f3f7ff);
  box-shadow:
    0 0 0 3px rgba(54, 106, 255, 0.1),
    0 10px 24px rgba(33, 58, 126, 0.08);
}

.summary-icon {
  display: grid;
  flex: none;
  place-items: center;
  width: 40px;
  height: 40px;
  border-radius: 11px;
  font-size: 20px;
}

.summary-card--all .summary-icon {
  background: #eaf0ff;
  color: #2d63ff;
}

.summary-card--base .summary-icon {
  background: #e7f7f0;
  color: #0f8a68;
}

.summary-card--plugin .summary-icon {
  background: #f0ebff;
  color: #6a4dd1;
}

.summary-card--business .summary-icon {
  background: #fff2df;
  color: #b7740c;
}

.summary-body {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.summary-label {
  color: #687a94;
  font-size: 12px;
  font-weight: 600;
  line-height: 1.45;
}

.summary-value {
  color: #111b3a;
  font-size: 23px;
  font-weight: 700;
  line-height: 1.2;
  font-variant-numeric: tabular-nums;
}

.summary-value em {
  margin-left: 3px;
  color: #8491a6;
  font-size: 11.5px;
  font-style: normal;
  font-weight: 500;
}

.summary-note {
  color: #8c99ac;
  font-size: 11.5px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.summary-card.active .summary-label {
  color: #2c56bf;
}

/* ------------------------------- catalog --------------------------------- */

.catalog-card {
  flex: 1;
  min-height: 0;
  overflow: hidden;
  border: 1px solid #e6ebf5;
  border-radius: 12px;
  background: #fff;
  box-shadow: 0 6px 20px rgba(16, 38, 84, 0.05);
}

.catalog-card :deep(.n-card__content) {
  display: flex;
  flex-direction: column;
  gap: 13px;
  height: 100%;
  padding: 15px 18px 14px;
}

.catalog-toolbar {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 0 2px 12px;
  border-bottom: 1px solid #edf1f7;
}

.catalog-toolbar-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 9px 12px;
}

.keyword-input {
  flex: 0 1 360px;
  min-width: 210px;
  max-width: 380px;
}

.keyword-input :deep(svg) {
  width: 16px;
  height: 16px;
  fill: none;
  stroke: currentColor;
  stroke-width: 2;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.toolbar-tail {
  display: flex;
  align-items: center;
  gap: 7px;
  margin-left: auto;
}

.result-count {
  color: #8491a5;
  font-size: 12px;
  white-space: nowrap;
}

.category-chips {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.category-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 10px;
  border: 1px solid #e2e9f3;
  border-radius: 999px;
  background: #fff;
  color: #586a86;
  font: inherit;
  font-size: 12px;
  font-weight: 600;
  line-height: 1.6;
  white-space: nowrap;
  cursor: pointer;
  transition:
    border-color 0.16s ease,
    background-color 0.16s ease,
    color 0.16s ease,
    box-shadow 0.16s ease;
}

.category-chip:hover:not(:disabled) {
  border-color: #b9cdfa;
  color: #2c56bf;
}

.category-chip.active {
  border-color: #366aff;
  background: #eef4ff;
  color: #2651c4;
  box-shadow: 0 3px 10px rgba(54, 106, 255, 0.12);
}

.category-chip:disabled {
  cursor: not-allowed;
  opacity: 0.48;
}

.category-count {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 18px;
  height: 18px;
  padding: 0 5px;
  border-radius: 999px;
  background: #f0f4fa;
  color: #73829a;
  font-size: 10.5px;
  font-weight: 700;
}

.category-chip.active .category-count {
  background: #366aff;
  color: #fff;
}

.catalog-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 2px 2px 4px;
}

.catalog-body :deep(.n-spin-content) {
  min-height: 100%;
}

.list-alert {
  margin-bottom: 12px;
}

.list-alert-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

/* -------------------------------- layers --------------------------------- */

.layer-group + .layer-group {
  margin-top: 18px;
}

.layer-head {
  display: flex;
  align-items: center;
  gap: 9px;
  margin-bottom: 10px;
}

.layer-mark {
  display: grid;
  flex: none;
  place-items: center;
  width: 27px;
  height: 27px;
  border-radius: 8px;
  font-size: 16px;
}

.layer-group--base .layer-mark {
  background: #e7f7f0;
  color: #0f8a68;
}

.layer-group--plugin .layer-mark {
  background: #f0ebff;
  color: #6a4dd1;
}

.layer-group--business .layer-mark {
  background: #fff2df;
  color: #b7740c;
}

.layer-heading {
  min-width: 0;
}

.layer-title {
  display: flex;
  align-items: center;
  gap: 7px;
  margin: 0;
  color: #1a2845;
  font-size: 14px;
  font-weight: 800;
  line-height: 1.4;
}

.layer-count {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 20px;
  height: 20px;
  padding: 0 6px;
  border-radius: 999px;
  background: #eef3fb;
  color: #5f7292;
  font-size: 11px;
  font-weight: 700;
}

.layer-note {
  margin: 1px 0 0;
  color: #8a97aa;
  font-size: 11.5px;
  line-height: 1.5;
}

.layer-rule {
  flex: 1;
  height: 1px;
  margin-left: 6px;
  background: linear-gradient(90deg, #e7edf6, rgba(231, 237, 246, 0));
}

/* ---------------------------- business groups ---------------------------- */

.business-group-head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}

.tool-grid + .business-group-head {
  margin-top: 16px;
}

.business-group-title {
  margin: 0;
  color: #1a2845;
  font-size: 13px;
  font-weight: 800;
  line-height: 1.4;
}

.business-group-count {
  color: #8a97aa;
  font-size: 11.5px;
  line-height: 1.4;
  white-space: nowrap;
}

/* --------------------------------- cards --------------------------------- */

.tool-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
  gap: 12px;
  align-items: stretch;
}

.tool-card {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 9px;
  min-width: 0;
  padding: 14px;
  border: 1px solid #e3eaf4;
  border-radius: 12px;
  background: #fff;
  box-shadow:
    0 7px 20px rgba(22, 44, 96, 0.055),
    0 1px 2px rgba(22, 44, 96, 0.03);
  transition:
    border-color 0.2s ease,
    box-shadow 0.2s ease,
    transform 0.2s ease;
}

.tool-card:hover {
  border-color: rgba(54, 106, 255, 0.32);
  box-shadow:
    0 14px 32px rgba(33, 58, 126, 0.12),
    0 3px 8px rgba(33, 58, 126, 0.06);
  transform: translateY(-2px);
}

.tool-card.is-disabled {
  border-style: dashed;
  background: linear-gradient(180deg, #fbfcfe, #f6f8fc);
}

.tool-card.is-disabled:hover {
  border-color: #c4d2e8;
  box-shadow:
    0 10px 22px rgba(33, 58, 126, 0.08),
    0 1px 3px rgba(33, 58, 126, 0.04);
}

.tool-card--skeleton {
  cursor: default;
}

.tool-card--skeleton:hover {
  border-color: #e3eaf4;
  box-shadow:
    0 7px 20px rgba(22, 44, 96, 0.055),
    0 1px 2px rgba(22, 44, 96, 0.03);
  transform: none;
}

.skeleton-head {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 3px;
}

.skeleton-lines {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 7px;
}

.skeleton-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 3px;
  padding-top: 10px;
  border-top: 1px dashed #e9eef6;
}

.tool-head {
  display: flex;
  align-items: flex-start;
  gap: 10px;
}

.tool-icon {
  display: grid;
  flex: none;
  place-items: center;
  width: 42px;
  height: 42px;
  border-radius: 11px;
  font-size: 21px;
}

.tool-icon--base {
  background: #eaf1ff;
  color: #2d63ff;
}

.tool-icon--plugin {
  background: #f0ebff;
  color: #6a4dd1;
}

.tool-icon--business {
  background: #fff1dc;
  color: #b7740c;
}

.tool-card.is-disabled .tool-icon {
  filter: grayscale(0.35);
  opacity: 0.72;
}

.tool-icon-glyph {
  line-height: 1;
}

.tool-title-wrap {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

.tool-name {
  display: -webkit-box;
  margin: 0;
  overflow: hidden;
  color: #14213c;
  font-size: 15px;
  font-weight: 800;
  line-height: 1.4;
  overflow-wrap: anywhere;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}

.tool-card.is-disabled .tool-name {
  color: #56667f;
}

.tool-key {
  overflow: hidden;
  color: #8693a8;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, 'Courier New', monospace;
  font-size: 10.5px;
  line-height: 1.5;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.tool-badges {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.layer-badge {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 650;
  line-height: 1.65;
  white-space: nowrap;
}

.layer-badge--base {
  background: #e9f7f1;
  color: #0f8062;
}

.layer-badge--plugin {
  background: #f2edff;
  color: #6447c9;
}

.layer-badge--business {
  background: #fff4e4;
  color: #b17010;
}

.tool-category {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border: 1px solid #e6ecf5;
  border-radius: 999px;
  background: #fff;
  color: #6d7c93;
  font-size: 11px;
  line-height: 1.6;
  white-space: nowrap;
}

.config-badge {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border-radius: 999px;
  background: #fff6e8;
  color: #a9690b;
  font-size: 11px;
  font-weight: 600;
  line-height: 1.6;
  white-space: nowrap;
}

.tool-desc {
  display: -webkit-box;
  min-height: calc(1.6em * 2);
  margin: 0;
  overflow: hidden;
  color: #5b6c84;
  font-size: 12.5px;
  line-height: 1.6;
  overflow-wrap: anywhere;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}

.tool-desc.is-empty {
  color: #98a4b5;
}

.tool-source {
  overflow: hidden;
  color: #96a2b4;
  font-size: 11px;
  line-height: 1.5;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.tool-source span {
  color: #7d8ba1;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, 'Courier New', monospace;
  font-size: 10.5px;
}

.tool-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 10px;
  margin-top: auto;
  padding-top: 10px;
  border-top: 1px dashed #e9eef6;
}

.tool-state {
  display: inline-flex;
  align-items: center;
  flex: none;
  gap: 6px;
  min-height: 26px;
}

.state-label {
  color: #0f8062;
  font-size: 11.5px;
  font-weight: 600;
  white-space: nowrap;
}

.state-label--off {
  color: #8e9bae;
}

.state-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 9px;
  border-radius: 999px;
  background: #edf9f3;
  color: #0f8062;
  font-size: 11px;
  font-weight: 600;
  line-height: 1.6;
  white-space: nowrap;
}

.state-pill--off {
  background: #f1f4f8;
  color: #8793a5;
}

.state-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
}

.tool-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 4px 4px;
  min-width: 0;
}

.tool-actions :deep(.n-button) {
  padding: 0 8px;
  font-size: 12px;
}

.tool-actions :deep(.n-button.access-action) {
  width: 28px;
  height: 28px;
  padding: 0;
}

.access-action {
  color: #637592;
}

.lock-mark {
  display: inline-grid;
  place-items: center;
  width: 26px;
  height: 26px;
  margin-left: 2px;
  border-radius: 50%;
  color: #96a3b7;
  cursor: help;
  transition: color 0.16s ease, background-color 0.16s ease;
}

.lock-mark:hover {
  background: #f1f5fa;
  color: #5f7089;
}

.delete-confirm {
  max-width: 290px;
  color: #34445e;
  font-size: 13px;
  line-height: 1.6;
}

.delete-confirm-hint {
  margin-top: 5px;
  color: #8794a8;
  font-size: 12px;
  line-height: 1.6;
}

/* --------------------------------- empty --------------------------------- */

.empty-shell {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 12px;
  min-height: 340px;
  padding: 28px 20px;
  border: 1px dashed #d8e2f2;
  border-radius: 14px;
  background: linear-gradient(180deg, #fbfdff, #fff);
  text-align: center;
}

.empty-shell--compact {
  min-height: 270px;
}

.empty-state-icon {
  display: grid;
  place-items: center;
  width: 46px;
  height: 46px;
  border-radius: 13px;
  background: #eef4ff;
  color: #366aff;
  font-size: 24px;
}

.empty-state-icon--error {
  background: #fff0f2;
  color: #d03050;
}

.empty-title {
  margin: 0;
  color: #101c3d;
  font-size: 21px;
  font-weight: 800;
  line-height: 1.3;
}

.empty-desc {
  max-width: 600px;
  margin: 0;
  color: #65748c;
  font-size: 13px;
  line-height: 1.75;
}

.empty-actions {
  display: flex;
  align-items: center;
  justify-content: center;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 4px;
}

@media (max-width: 1180px) {
  .summary-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 900px) {
  .page-subtitle {
    margin-left: 0;
  }

  .tool-grid {
    grid-template-columns: repeat(auto-fill, minmax(270px, 1fr));
  }
}

@media (max-width: 640px) {
  .tools-page {
    height: auto;
    min-height: calc(100vh - 92px);
  }

  .summary-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .catalog-card {
    flex: none;
    overflow: visible;
  }

  .catalog-body {
    overflow: visible;
  }

  .keyword-input {
    flex-basis: 100%;
    max-width: none;
  }

  .toolbar-tail {
    margin-left: 0;
  }

  .tool-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .tool-desc {
    min-height: 0;
  }

  .empty-shell {
    min-height: 290px;
    padding: 24px 14px;
  }
}
</style>
