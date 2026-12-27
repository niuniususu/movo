<template>
  <div class="ui-components-page page-stack">
    <header class="page-head">
      <div class="page-head-copy">
        <div class="page-title-row">
          <span class="page-title-icon"><n-icon :component="AppsOutline" /></span>
          <h1 class="page-title">UI 组件库</h1>
        </div>
        <p class="page-subtitle">
          集中管理可复用的表单、自定义组件与 HTML 模板。组件库是业务 Agent 页面配置的统一来源，可以预览、复制，也可以从已有 Agent 导入。
        </p>
        <p class="page-relation-hint">
          UI 组件不是工具——工具负责干活，组件负责展示与收集交互；组件建好后到「业务 Agent → 流水线向导 → 绑定 UI」里使用。
        </p>
      </div>
      <div class="page-head-actions">
        <n-button secondary @click="blockGalleryVisible = true">
          <template #icon><n-icon :component="GridOutline" /></template>
          标准块陈列墙
        </n-button>
        <n-button secondary @click="openAiGenerate">
          <template #icon><n-icon :component="SparklesOutline" /></template>
          AI 生成
        </n-button>
        <n-button secondary @click="openImport('html')">
          <template #icon><n-icon :component="CloudUploadOutline" /></template>
          导入
        </n-button>
        <n-button secondary @click="openImport('agent')">
          <template #icon><n-icon :component="DownloadOutline" /></template>
          从 Agent 导入
        </n-button>
        <n-button type="primary" strong @click="openCreate">
          <template #icon><n-icon :component="AddOutline" /></template>
          新建组件
        </n-button>
      </div>
    </header>

    <n-card class="library-card" :bordered="false" size="large">
      <div class="library-toolbar">
        <n-input v-model:value="keyword" clearable placeholder="搜索组件名称、key、描述或标签" class="keyword-input">
          <template #prefix><n-icon :component="SearchOutline" /></template>
        </n-input>
        <div class="kind-chips" role="group" aria-label="按组件类型筛选">
          <button
            v-for="item in kindFilters"
            :key="item.value"
            type="button"
            class="filter-chip"
            :class="{ active: kindFilter === item.value }"
            :aria-pressed="kindFilter === item.value"
            @click="kindFilter = item.value"
          >
            <span v-if="item.value !== 'all'" class="chip-dot" :class="`dot-${item.value}`" aria-hidden="true"></span>
            <span>{{ item.label }}</span>
            <em v-if="item.en">{{ item.en }}</em>
            <span class="chip-count">{{ item.count }}</span>
          </button>
        </div>
        <div class="toolbar-tail">
          <span class="result-count">{{ resultCountText }}</span>
          <n-button quaternary circle :loading="loading" title="刷新组件库" aria-label="刷新组件库" @click="load">
            <template #icon><n-icon :component="RefreshOutline" /></template>
          </n-button>
        </div>
      </div>

      <div class="list-body">
        <n-spin :show="loading && components.length > 0">
          <div v-if="loading && !components.length" class="uc-grid" aria-hidden="true">
            <div v-for="index in 6" :key="index" class="uc-card uc-card--skeleton">
              <div class="skeleton-head">
                <n-skeleton circle :width="40" :height="40" />
                <div class="skeleton-lines">
                  <n-skeleton text :width="'58%'" />
                  <n-skeleton text :width="'36%'" />
                </div>
              </div>
              <n-skeleton text :repeat="2" />
              <n-skeleton text :width="'72%'" />
              <div class="skeleton-foot">
                <n-skeleton text :width="'34%'" />
                <n-skeleton text :width="'44%'" />
              </div>
            </div>
          </div>

          <div v-else-if="loadError && !components.length" class="empty-shell">
            <span class="empty-state-icon empty-state-icon--error"><n-icon :component="CloudOfflineOutline" /></span>
            <h2 class="empty-title">组件库加载失败</h2>
            <p class="empty-desc">{{ loadError }}</p>
            <n-button type="primary" :loading="loading" @click="load">
              <template #icon><n-icon :component="RefreshOutline" /></template>
              重试
            </n-button>
          </div>

          <template v-else-if="components.length">
            <n-alert v-if="loadError" type="error" :bordered="false" class="list-alert" closable @close="loadError = ''">
              <div class="list-alert-row">
                <span>刷新失败，当前展示上次加载的数据：{{ loadError }}</span>
                <n-button text type="primary" size="small" @click="load">重试</n-button>
              </div>
            </n-alert>

            <div v-if="filteredComponents.length" class="uc-grid">
              <article v-for="component in filteredComponents" :key="component.id || component.key" class="uc-card">
                <div class="uc-head">
                  <span class="uc-kind-icon" :class="`kind-${component.kind}`">
                    <n-icon :component="kindIcon(component.kind)" />
                  </span>
                  <div class="uc-titles">
                    <h2 class="uc-name" :title="componentTitle(component)">{{ componentTitle(component) }}</h2>
                    <div class="uc-key" :title="component.key">
                      {{ component.key }}<template v-if="component.name && component.name !== componentTitle(component)"> · {{ component.name }}</template>
                    </div>
                  </div>
                  <span class="uc-version">v{{ component.version ?? 1 }}</span>
                </div>

                <div class="uc-badges">
                  <span class="kind-badge" :class="`kind-${component.kind}`">
                    {{ kindLabel(component.kind) }} <em>{{ component.kind }}</em>
                  </span>
                  <span class="meta-badge">{{ displayLabel(component.display) }}</span>
                  <span class="meta-badge">{{ layerLabel(component.layer) }}</span>
                </div>

                <p class="uc-desc" :class="{ 'is-empty': !component.description }">
                  {{ component.description || '暂无描述' }}
                </p>

                <div v-if="component.tags?.length" class="uc-tags">
                  <n-tag v-for="tag in component.tags" :key="tag" size="small" :bordered="false" round class="uc-tag">{{ tag }}</n-tag>
                </div>

                <div v-if="usageText(component) || originText(component)" class="uc-meta-row">
                  <span v-if="usageText(component)" class="uc-usage" :class="{ 'is-zero': usageCount(component) === 0 }">
                    <n-icon :component="PeopleOutline" />
                    {{ usageText(component) }}
                  </span>
                  <span v-if="originText(component)" class="uc-origin" :title="originText(component)">{{ originText(component) }}</span>
                </div>

                <div class="uc-actions">
                  <n-button size="small" secondary @click="openPreview(component)">预览</n-button>
                  <n-button size="small" secondary @click="openEdit(component)">编辑</n-button>
                  <n-button
                    size="small"
                    secondary
                    :loading="duplicatingId === component.id"
                    :disabled="Boolean(duplicatingId)"
                    @click="duplicateComponent(component)"
                  >
                    复制
                  </n-button>
                  <n-popconfirm
                    :negative-text="'取消'"
                    :positive-text="'删除'"
                    :positive-button-props="{ type: 'error', loading: deletingId === component.id }"
                    @positive-click="confirmDelete(component)"
                  >
                    <template #trigger>
                      <n-button size="small" quaternary type="error" :disabled="deletingId === component.id">删除</n-button>
                    </template>
                    <div class="delete-confirm">
                      <div>确定删除「{{ componentTitle(component) }}」吗？</div>
                      <div class="delete-confirm-hint">删除后不可恢复；如果组件正被 Agent 引用，会提示具体的引用列表。</div>
                    </div>
                  </n-popconfirm>
                </div>
              </article>
            </div>

            <div v-else class="empty-shell empty-shell--compact">
              <span class="empty-state-icon"><n-icon :component="SearchOutline" /></span>
              <h2 class="empty-title">没有匹配的组件</h2>
              <p class="empty-desc">试试更换关键词，或清除类型筛选后再看。</p>
              <n-button secondary @click="clearFilters">清除筛选</n-button>
            </div>
          </template>

          <div v-else-if="!loadError" class="empty-shell">
            <div class="empty-visual" aria-hidden="true">
              <span class="empty-visual-item kind-form"><n-icon :component="DocumentTextOutline" /></span>
              <span class="empty-visual-item kind-component"><n-icon :component="CubeOutline" /></span>
              <span class="empty-visual-item kind-html"><n-icon :component="CodeSlashOutline" /></span>
            </div>
            <h2 class="empty-title">组件库还是空的</h2>
            <p class="empty-desc">
              把可复用的表单、自定义组件与 HTML 模板放进同一个库，业务 Agent 就能直接引用它们来配置页面。可以从零新建，也可以把现有 Agent 已发布的页面导入。
            </p>
            <div class="empty-kinds">
              <span class="empty-kind"><b>表单</b>用 schema 字段生成录入表单</span>
              <span class="empty-kind"><b>组件</b>用 actions 定义确认、修改等交互</span>
              <span class="empty-kind"><b>HTML</b>用自包含模板完整自定义页面</span>
            </div>
            <div class="empty-actions">
              <n-button type="primary" @click="openCreate">
                <template #icon><n-icon :component="AddOutline" /></template>
                新建组件
              </n-button>
              <n-button secondary @click="openAiGenerate">
                <template #icon><n-icon :component="SparklesOutline" /></template>
                AI 生成
              </n-button>
              <n-button secondary @click="openImport('html')">
                <template #icon><n-icon :component="CloudUploadOutline" /></template>
                导入
              </n-button>
              <n-button secondary @click="openImport('agent')">
                <template #icon><n-icon :component="DownloadOutline" /></template>
                从 Agent 导入
              </n-button>
            </div>
          </div>
        </n-spin>
      </div>
    </n-card>

    <UiComponentPreviewDrawer v-model:show="previewVisible" :component="previewComponent" />

    <UiComponentEditorDrawer
      v-model:show="editorVisible"
      :component="editingComponent"
      :existing-keys="existingKeys"
      @saved="handleSaved"
    />

    <UiComponentImportModal
      v-model:show="importVisible"
      :initial-tab="importInitialTab"
      @imported="handleImported"
    />

    <UiComponentAiGenerateModal v-model:show="aiGenerateVisible" @generated="handleAiGenerated" />

    <n-modal
      v-model:show="blockGalleryVisible"
      preset="card"
      title="标准块陈列墙"
      :bordered="false"
      :style="{ width: 'min(1320px, 96vw)', maxWidth: '96vw' }"
      :content-style="{ padding: '0' }"
      :header-style="{ padding: '14px 20px' }"
      display-directive="show"
      class="block-gallery-modal"
    >
      <p class="block-gallery-note">业务只配主题/文案/动作，AI 运行时只填数据与文案；每个块可切换状态并编辑 payload 验证。</p>
      <iframe
        v-if="blockGalleryVisible"
        class="block-gallery-frame"
        src="/block-gallery.html?embed=1"
        title="MOVO 标准组件陈列墙"
      ></iframe>
    </n-modal>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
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
  NTag,
  useMessage,
} from 'naive-ui';
import {
  AddOutline,
  AppsOutline,
  CloudOfflineOutline,
  CodeSlashOutline,
  CloudUploadOutline,
  CubeOutline,
  DocumentTextOutline,
  DownloadOutline,
  GridOutline,
  PeopleOutline,
  RefreshOutline,
  SearchOutline,
  SparklesOutline,
} from '@vicons/ionicons5';
import {
  createUiComponent,
  deleteUiComponent,
  listUiComponents,
  type UiComponent,
  type UiComponentDraft,
  type UiComponentImportResult,
  type UiComponentInput,
  type UiComponentKind,
} from '@/api/ui-components';
import { formatAdminDateTime } from '@/composables/adminTimezone';
import UiComponentAiGenerateModal from './UiComponentAiGenerateModal.vue';
import UiComponentEditorDrawer from './UiComponentEditorDrawer.vue';
import UiComponentImportModal from './UiComponentImportModal.vue';
import UiComponentPreviewDrawer from './UiComponentPreviewDrawer.vue';
import { readUiComponentError } from './uiComponentErrors';

defineOptions({ name: 'UiComponentsPage' });

type KindFilter = 'all' | UiComponentKind;
type ImportTab = 'agent' | 'html' | 'json';

const message = useMessage();

const components = ref<UiComponent[]>([]);
const loading = ref(true);
const loadError = ref('');
let loadSequence = 0;

const keyword = ref('');
const kindFilter = ref<KindFilter>('all');

const previewVisible = ref(false);
const previewComponent = ref<UiComponent | null>(null);
const editorVisible = ref(false);
/** Saved component (edit mode), unsaved draft such as AI output (create mode), or null. */
const editingComponent = ref<UiComponent | UiComponentDraft | null>(null);
const importVisible = ref(false);
const importInitialTab = ref<ImportTab>('agent');
const aiGenerateVisible = ref(false);
const blockGalleryVisible = ref(false);
const duplicatingId = ref('');
const deletingId = ref('');

const existingKeys = computed(() => components.value.map((component) => component.key).filter(Boolean));

function kindLabel(kind: UiComponentKind): string {
  if (kind === 'form') return '表单';
  if (kind === 'component') return '组件';
  if (kind === 'html') return 'HTML';
  return kind;
}

function kindIcon(kind: UiComponentKind) {
  if (kind === 'form') return DocumentTextOutline;
  if (kind === 'component') return CubeOutline;
  return CodeSlashOutline;
}

function displayLabel(display: string): string {
  return display === 'drawer' ? '抽屉 drawer' : '内嵌 inline';
}

function layerLabel(layer: string | undefined): string {
  return layer === 'L2' ? 'L2 · 业务公共' : 'L3 · 业务专属';
}

function componentTitle(component: UiComponent): string {
  return component.title || component.name || component.key || '未命名组件';
}

function usageCount(component: UiComponent): number | undefined {
  if (typeof component.usageCount === 'number') return component.usageCount;
  if (Array.isArray(component.usedBy)) return component.usedBy.length;
  return undefined;
}

function usageText(component: UiComponent): string {
  const count = usageCount(component);
  return typeof count === 'number' ? `被 ${count} 个 Agent 使用` : '';
}

function originText(component: UiComponent): string {
  if (component.sourceAgent) return `来自 Agent · ${component.sourceAgent}`;
  if (component.updatedAt) return `更新于 ${formatAdminDateTime(component.updatedAt)}`;
  return '';
}

function kindCount(kind: UiComponentKind): number {
  return components.value.filter((component) => component.kind === kind).length;
}

const kindFilters = computed<Array<{ value: KindFilter; label: string; en?: string; count: number }>>(() => [
  { value: 'all', label: '全部', count: components.value.length },
  { value: 'form', label: '表单', en: 'form', count: kindCount('form') },
  { value: 'component', label: '组件', en: 'component', count: kindCount('component') },
  { value: 'html', label: 'HTML', en: 'html', count: kindCount('html') },
]);

const filteredComponents = computed(() => {
  const query = keyword.value.trim().toLowerCase();
  return components.value.filter((component) => {
    if (kindFilter.value !== 'all' && component.kind !== kindFilter.value) return false;
    if (!query) return true;
    const haystack = [
      component.title || '',
      component.name || '',
      component.key || '',
      component.description || '',
      ...(component.tags || []),
    ]
      .join(' ')
      .toLowerCase();
    return haystack.includes(query);
  });
});

const resultCountText = computed(() => {
  const total = components.value.length;
  if (!total) return '';
  const showingFilters = Boolean(keyword.value.trim()) || kindFilter.value !== 'all';
  return showingFilters ? `筛选出 ${filteredComponents.value.length} / ${total} 个` : `共 ${total} 个组件`;
});

function clearFilters(): void {
  keyword.value = '';
  kindFilter.value = 'all';
}

async function load(): Promise<void> {
  const seq = ++loadSequence;
  loading.value = true;
  try {
    const rows = await listUiComponents();
    if (seq !== loadSequence) return;
    components.value = rows;
    loadError.value = '';
  } catch (error) {
    if (seq !== loadSequence) return;
    const info = readUiComponentError(error, '加载组件库失败');
    loadError.value = info.message;
  } finally {
    if (seq === loadSequence) loading.value = false;
  }
}

function openCreate(): void {
  editingComponent.value = null;
  editorVisible.value = true;
}

function openEdit(component: UiComponent): void {
  editingComponent.value = component;
  editorVisible.value = true;
}

function openPreview(component: UiComponent): void {
  previewComponent.value = component;
  previewVisible.value = true;
}

function openImport(tab: ImportTab = 'agent'): void {
  importInitialTab.value = tab;
  importVisible.value = true;
}

function openAiGenerate(): void {
  aiGenerateVisible.value = true;
}

/**
 * Open the AI draft in the editor without persisting it: the draft has no
 * server id yet, so the editor must treat it as a "create" form prefilled
 * with the generated values. Saving is an explicit user action.
 */
function handleAiGenerated(draft: UiComponentDraft): void {
  aiGenerateVisible.value = false;
  // Draft carries no server id, so the editor opens in create mode and saving is explicit.
  editingComponent.value = draft;
  editorVisible.value = true;
}

function handleSaved(_component: UiComponent, mode: 'create' | 'edit'): void {
  editorVisible.value = false;
  editingComponent.value = null;
  message.success(mode === 'edit' ? '组件已保存' : '组件已创建');
  void load();
}

function handleImported(result: UiComponentImportResult): void {
  importVisible.value = false;
  const summary = `导入完成：新增 ${result.imported} 个，更新 ${result.updated} 个，跳过 ${result.skipped} 个`;
  if (result.imported + result.updated > 0) message.success(summary, { duration: 6000, keepAliveOnHover: true });
  else message.info(summary, { duration: 6000, keepAliveOnHover: true });
  void load();
}

function nextCopyKey(baseKey: string): string {
  const occupied = new Set(components.value.map((component) => (component.key || '').toLowerCase()));
  const make = (suffix: string) => {
    const head = baseKey.slice(0, 48 - suffix.length).replace(/[-_]+$/g, '');
    return `${head}${suffix}`;
  };
  const first = make('-copy');
  if (!occupied.has(first.toLowerCase())) return first;
  for (let index = 2; index < 1000; index += 1) {
    const candidate = make(`-copy-${index}`);
    if (!occupied.has(candidate.toLowerCase())) return candidate;
  }
  return make(`-copy-${Date.now().toString(36).slice(-4)}`);
}

function cloneForCreate(component: UiComponent): UiComponentInput {
  const newKey = nextCopyKey(component.key);
  const copyName = `${component.name || componentTitle(component)}（副本）`;
  const sourceTitle = component.title || componentTitle(component);
  const payload: UiComponentInput = {
    key: newKey,
    name: copyName,
    title: `${sourceTitle}（副本）`,
    description: component.description || '',
    kind: component.kind,
    display: component.display,
    layer: component.layer || 'L3',
    tags: [...(component.tags || [])],
    html: component.html || '',
  };
  if (component.schema) payload.schema = JSON.parse(JSON.stringify(component.schema));
  if (component.actions) payload.actions = JSON.parse(JSON.stringify(component.actions));
  if (typeof component.ttlSeconds === 'number' && Number.isFinite(component.ttlSeconds)) {
    payload.ttlSeconds = component.ttlSeconds;
  }
  return payload;
}

async function duplicateComponent(component: UiComponent): Promise<void> {
  if (duplicatingId.value) return;
  duplicatingId.value = component.id;
  try {
    const payload = cloneForCreate(component);
    const created = await createUiComponent(payload);
    const key = created.key || payload.key || '';
    message.success(`已复制为「${key || payload.name}」`);
    await load();
  } catch (error) {
    const info = readUiComponentError(error, '复制组件失败');
    message.error(`复制失败：${info.message}`, { duration: 6000, keepAliveOnHover: true });
  } finally {
    duplicatingId.value = '';
  }
}

async function confirmDelete(component: UiComponent): Promise<boolean> {
  if (deletingId.value) return false;
  deletingId.value = component.id;
  try {
    await deleteUiComponent(component.id);
    components.value = components.value.filter((row) => row.id !== component.id);
    message.success(`已删除「${componentTitle(component)}」`);
    return true;
  } catch (error) {
    const info = readUiComponentError(error, '删除组件失败');
    if (info.status === 409) {
      const text = info.agents.length
        ? `无法删除：该组件正被 ${info.agents.length} 个 Agent 引用（${info.agents.join('、')}），请先解绑后再删除。`
        : `无法删除：${info.message}`;
      message.error(text, { duration: 8000, keepAliveOnHover: true });
    } else {
      message.error(`删除失败：${info.message}`, { duration: 6000, keepAliveOnHover: true });
    }
    return false;
  } finally {
    deletingId.value = '';
  }
}

onMounted(() => {
  void load();
});
</script>

<style scoped>
.ui-components-page {
  height: calc(100vh - 92px);
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 15px;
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

.page-relation-hint {
  display: inline-block;
  max-width: 840px;
  margin: 6px 0 0 44px;
  padding: 3px 10px;
  border-radius: 6px;
  background: #edf4ff;
  color: #35527f;
  font-size: 12px;
  line-height: 1.6;
}

.page-head-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding-top: 2px;
}

.page-head-actions :deep(svg),
.empty-actions :deep(svg),
.uc-actions :deep(svg) {
  width: 16px;
  height: 16px;
}

.library-card {
  flex: 1;
  min-height: 0;
  overflow: hidden;
  border: 1px solid #e6ebf5;
  border-radius: 12px;
  background: #fff;
  box-shadow: 0 6px 20px rgba(16, 38, 84, 0.05);
}

.library-card :deep(.n-card__content) {
  display: flex;
  flex-direction: column;
  gap: 13px;
  height: 100%;
  padding: 16px 18px 14px;
}

.library-toolbar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 9px 12px;
  padding: 0 2px 12px;
  border-bottom: 1px solid #edf1f7;
}

.keyword-input {
  flex: 0 1 320px;
  min-width: 210px;
  max-width: 360px;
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

.kind-chips {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.filter-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 9px;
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

.filter-chip:hover {
  border-color: #b9cdfa;
  color: #2c56bf;
}

.filter-chip.active {
  border-color: #366aff;
  background: #eef4ff;
  color: #2651c4;
  box-shadow: 0 3px 10px rgba(54, 106, 255, 0.12);
}

.filter-chip em {
  color: #8e9bb1;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 10.5px;
  font-style: normal;
  font-weight: 500;
}

.filter-chip.active em {
  color: #5c7ad3;
}

.chip-count {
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

.filter-chip.active .chip-count {
  background: #366aff;
  color: #fff;
}

.chip-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #a9b6c9;
}

.chip-dot.dot-form {
  background: #4f86ff;
}

.chip-dot.dot-component {
  background: #8a6de0;
}

.chip-dot.dot-html {
  background: #e3a03d;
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

.list-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 2px 2px 4px;
}

.list-body :deep(.n-spin-content) {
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

.uc-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
  gap: 14px;
  align-items: stretch;
}

.uc-card {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
  padding: 15px 15px 13px;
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

.uc-card:hover {
  border-color: rgba(54, 106, 255, 0.32);
  box-shadow:
    0 14px 32px rgba(33, 58, 126, 0.12),
    0 3px 8px rgba(33, 58, 126, 0.06);
  transform: translateY(-2px);
}

.uc-card--skeleton {
  cursor: default;
}

.uc-card--skeleton:hover {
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
  margin-bottom: 4px;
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
  margin-top: 4px;
  padding-top: 10px;
  border-top: 1px dashed #e9eef6;
}

.uc-head {
  display: flex;
  align-items: flex-start;
  gap: 10px;
}

.uc-kind-icon {
  display: grid;
  flex: none;
  place-items: center;
  width: 40px;
  height: 40px;
  border-radius: 11px;
  font-size: 21px;
}

.uc-kind-icon.kind-form {
  background: #eaf1ff;
  color: #2d63ff;
}

.uc-kind-icon.kind-component {
  background: #f0ebff;
  color: #6a4dd1;
}

.uc-kind-icon.kind-html {
  background: #fff1dc;
  color: #b7740c;
}

.uc-titles {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

.uc-name {
  display: -webkit-box;
  margin: 0;
  overflow: hidden;
  color: #14213c;
  font-size: 15.5px;
  font-weight: 800;
  line-height: 1.4;
  overflow-wrap: anywhere;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}

.uc-key {
  overflow: hidden;
  color: #8390a4;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, 'Courier New', monospace;
  font-size: 11px;
  line-height: 1.5;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.uc-version {
  flex: none;
  padding: 2px 7px;
  border-radius: 999px;
  background: #f4f7fb;
  color: #7d8ba1;
  font-size: 11px;
  font-weight: 700;
  line-height: 1.6;
}

.uc-badges {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.kind-badge {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 650;
  line-height: 1.65;
  white-space: nowrap;
}

.kind-badge em {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 10px;
  font-style: normal;
  font-weight: 600;
  opacity: 0.72;
}

.kind-badge.kind-form {
  background: #edf4ff;
  color: #2b5fd9;
}

.kind-badge.kind-component {
  background: #f2edff;
  color: #6447c9;
}

.kind-badge.kind-html {
  background: #fff4e4;
  color: #b17010;
}

.meta-badge {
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

.uc-desc {
  display: -webkit-box;
  min-height: calc(1.65em * 3);
  margin: 0;
  overflow: hidden;
  color: #5b6c84;
  font-size: 12.5px;
  line-height: 1.65;
  overflow-wrap: anywhere;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 3;
}

.uc-desc.is-empty {
  color: #98a4b5;
}

.uc-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.uc-tag {
  background: #f2f5fa !important;
  color: #62728a !important;
  font-size: 11px !important;
}

.uc-meta-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 5px 10px;
  min-height: 20px;
}

.uc-usage {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: #5e6f8a;
  font-size: 11.5px;
  font-weight: 600;
}

.uc-usage.is-zero {
  color: #97a3b5;
  font-weight: 500;
}

.uc-usage .n-icon {
  font-size: 13px;
  color: #8ea0bb;
}

.uc-origin {
  min-width: 0;
  overflow: hidden;
  color: #93a0b3;
  font-size: 11.5px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.uc-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px 5px;
  margin-top: auto;
  padding-top: 10px;
  border-top: 1px dashed #e9eef6;
}

.uc-actions :deep(.n-button) {
  padding: 0 9px;
  font-size: 12px;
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

.empty-shell {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 12px;
  min-height: 360px;
  padding: 30px 20px;
  border: 1px dashed #d8e2f2;
  border-radius: 14px;
  background: linear-gradient(180deg, #fbfdff, #fff);
  text-align: center;
}

.empty-shell--compact {
  min-height: 280px;
}

.empty-visual {
  display: flex;
  gap: 10px;
  margin-bottom: 2px;
}

.empty-visual-item {
  display: grid;
  place-items: center;
  width: 46px;
  height: 46px;
  border-radius: 13px;
  font-size: 24px;
  box-shadow: 0 6px 14px rgba(31, 54, 108, 0.08);
}

.empty-visual-item.kind-form {
  background: #eaf1ff;
  color: #2d63ff;
}

.empty-visual-item.kind-component {
  background: #f0ebff;
  color: #6a4dd1;
}

.empty-visual-item.kind-html {
  background: #fff1dc;
  color: #b7740c;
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

.empty-kinds {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  margin: 2px 0 4px;
}

.empty-kind {
  padding: 4px 11px;
  border-radius: 999px;
  background: #f3f6fb;
  color: #66758d;
  font-size: 12px;
  line-height: 1.6;
}

.empty-kind b {
  margin-right: 4px;
  color: #3e5373;
  font-weight: 700;
}

.empty-actions {
  display: flex;
  align-items: center;
  justify-content: center;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 4px;
}

@media (max-width: 900px) {
  .page-subtitle,
  .page-relation-hint {
    margin-left: 0;
  }

  .uc-grid {
    grid-template-columns: repeat(auto-fill, minmax(270px, 1fr));
  }
}

@media (max-width: 640px) {
  .ui-components-page {
    height: auto;
    min-height: calc(100vh - 92px);
  }

  .library-card {
    flex: none;
    overflow: visible;
  }

  .list-body {
    overflow: visible;
  }

  .keyword-input {
    flex-basis: 100%;
    max-width: none;
  }

  .toolbar-tail {
    margin-left: 0;
  }

  .uc-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .uc-desc {
    min-height: 0;
  }

  .empty-shell {
    min-height: 300px;
    padding: 24px 14px;
  }
}

/* 标准块陈列墙入口：iframe 承载 user-web 的独立陈列墙页面 */
.block-gallery-note {
  margin: 0;
  padding: 10px 20px;
  background: #f8fafc;
  border-bottom: 1px solid #e8edf5;
  color: #5b6b83;
  font-size: 12px;
  line-height: 1.6;
}

.block-gallery-frame {
  display: block;
  width: 100%;
  height: calc(100vh - 220px);
  min-height: 560px;
  max-height: 1100px;
  border: 0;
  background: #f6f7f9;
}

@media (max-width: 720px) {
  .block-gallery-frame {
    height: calc(100vh - 260px);
    min-height: 420px;
  }
}

</style>
