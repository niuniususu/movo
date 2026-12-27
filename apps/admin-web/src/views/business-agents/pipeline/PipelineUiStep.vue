<template>
  <section class="pp-step">
    <header class="pp-step-head">
      <span class="pp-step-index">03</span>
      <div>
        <h2 class="pp-step-title">绑定 UI</h2>
        <p class="pp-step-desc">
          选择组件库里的组件作为本 Agent 的页面 / 组件；保存时会把当前内容写入 Agent 的 pages 快照。只读的旧页面会原样保留。
        </p>
      </div>
    </header>

    <n-alert type="info" :bordered="false" class="pp-alert" title="工具 ≠ UI 组件">
      <strong>工具</strong>是模型调用的动作（搜索、导出、生成标书…）；<strong>UI 组件</strong>是对话里给人看的界面（表单、审校看板、结果卡），在本步骤从组件库选择并绑定为 Agent 的 pages。<strong>插件</strong>是提供能力（工具/渲染协议）的包，例如 A2UI 插件带来 A2UI 界面生成工具；业务 UI 组件不放 A2UI 插件里。工具结果展示成哪个组件、流程按什么阶段推进，到「高级编辑 → 流程与界面」里查看和修改（复杂流程才需要）。
    </n-alert>

    <n-alert v-if="suggestedKinds.length" type="info" :bordered="false" class="pp-alert">
      AI 建议优先考虑 {{ suggestedKinds.map(kindLabel).join('、') }} 类型的组件，最终选择由你决定。
    </n-alert>

    <div class="pp-ui-grid">
      <n-card :bordered="false" class="pp-card" size="large">
        <n-spin :show="loading">
          <n-alert v-if="error" type="error" :bordered="false" class="pp-alert">
            UI 组件库加载失败：{{ error }}。
            <n-button text type="primary" size="small" @click="emit('retry')">重试</n-button>
          </n-alert>

          <div class="pp-toolbar">
            <div class="pp-toolbar-meta">
              <span>
                已选 <strong>{{ draft.pages.length }}</strong> / {{ PIPELINE_PAGE_LIMIT }} 页
                <template v-if="draft.pages.length">（来自组件库 {{ selectedLibraryPages.length }} 个<template v-if="legacyPages.length"> · 已有页面 {{ legacyPages.length }} 个</template>）</template>
              </span>
            </div>
            <n-button size="small" secondary @click="goLibrary">打开 UI 组件库</n-button>
          </div>

          <div v-if="!components.length && !loading" class="pp-preview-empty" style="height: auto">
            <n-empty description="组件库还没有可绑定的组件">
              <template #extra>
                <span class="pp-muted">可以先到 UI 组件库新建组件，或从已有 Agent 的页面导入。</span>
              </template>
            </n-empty>
          </div>

          <div v-else class="pp-comp-grid">
            <div
              v-for="item in components"
              :key="item.id || item.key"
              class="pp-comp-card"
              :class="{
                'is-selected': isSelected(item),
                'is-previewing': previewKey === item.key,
                'is-disabled': !isSelected(item) && !!disabledReason(item),
              }"
              @click="previewKey = item.key"
            >
              <div @click.stop>
                <n-checkbox
                  :checked="isSelected(item)"
                  :disabled="checkboxDisabled(item)"
                  :aria-label="`绑定组件 ${item.title || item.name || item.key}`"
                  @update:checked="bindComponent(item, $event)"
                />
              </div>

              <div class="pp-comp-body">
                <div class="pp-option-title-line">
                  <span class="pp-comp-name">{{ item.title || item.name || item.key }}</span>
                </div>
                <div class="pp-chips">
                  <n-tag
                    size="tiny"
                    :bordered="false"
                    :type="item.kind === 'form' ? 'info' : item.kind === 'component' ? 'success' : 'default'"
                  >
                    {{ kindLabel(item.kind) }}
                  </n-tag>
                  <n-tag size="tiny" :bordered="false">{{ displayLabel(item.display) }}</n-tag>
                  <n-tag v-if="isSuggestedKind(item)" size="tiny" type="primary" :bordered="false">AI 推荐类型</n-tag>
                  <n-tag v-if="isLocked(item) && isSelected(item)" size="tiny" type="warning" :bordered="false">
                    被流程引用
                  </n-tag>
                  <n-tag v-if="isSelected(item)" size="tiny" type="success" :bordered="false">已绑定</n-tag>
                </div>
                <span class="pp-comp-key">{{ item.key }}</span>
                <p v-if="item.description" class="pp-comp-desc">{{ item.description }}</p>
                <div v-if="(item.tags || []).length" class="pp-chips">
                  <n-tag v-for="tag in item.tags" :key="tag" size="tiny" :bordered="false">{{ tag }}</n-tag>
                </div>
                <div v-if="disabledReason(item)" class="pp-comp-reason">{{ disabledReason(item) }}</div>
              </div>
            </div>
          </div>

          <div v-if="legacyPages.length" class="pp-legacy-section">
            <div class="pp-other-head">
              <strong>当前已有页面（不在组件库中）</strong>
              <span class="pp-muted">保留原样，不会随组件库变化，也不会被取消绑定。</span>
            </div>
            <div class="pp-legacy-list">
              <div v-for="page in legacyPages" :key="page.id" class="pp-legacy-row">
                <strong>{{ page.title || page.id }}</strong>
                <code class="pp-code">{{ page.id }}</code>
                <n-tag size="tiny" :bordered="false">{{ kindLabel(page.kind) }}</n-tag>
                <n-tag v-if="referencedIds.includes(page.id)" size="tiny" type="warning" :bordered="false">
                  被流程引用
                </n-tag>
              </div>
            </div>
            <div class="pp-toolbar" style="margin: 10px 0 0">
              <span class="pp-muted">这些页面来自历史配置，可在高级编辑里修改或删除。</span>
              <n-button size="small" secondary @click="goAdvanced">去高级编辑</n-button>
            </div>
          </div>
        </n-spin>
      </n-card>

      <aside class="pp-preview-panel" aria-label="组件预览">
        <div class="pp-preview-head">
          <div class="pp-option-title-line" style="justify-content: space-between">
            <span class="pp-preview-title">
              {{ previewComponent ? previewComponent.title || previewComponent.name || previewComponent.key : '组件预览' }}
            </span>
            <n-tag v-if="previewComponent" size="tiny" :bordered="false" type="info">
              {{ kindLabel(previewComponent.kind) }}
            </n-tag>
          </div>
          <span v-if="previewComponent" class="pp-comp-key">
            {{ previewComponent.key }}<template v-if="isSelected(previewComponent)"> · 已绑定</template>
          </span>
          <span v-else class="pp-muted">点击左侧组件卡片查看预览</span>
        </div>
        <iframe
          v-if="previewComponent && previewHtml"
          :key="previewComponent.key"
          class="pp-preview-frame"
          :srcdoc="previewHtml"
          sandbox="allow-scripts allow-forms"
          title="组件预览"
        ></iframe>
        <div v-else class="pp-preview-empty">
          {{ previewComponent ? '这个组件没有可供预览的 HTML 内容。' : '暂无可预览的组件。' }}
        </div>
      </aside>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { NAlert, NButton, NCard, NCheckbox, NEmpty, NSpin, NTag, useMessage } from 'naive-ui';
import { useRoute, useRouter } from 'vue-router';
import type { BusinessAgentPageAction } from '@/api/business-agents';
import type { UiComponent, UiComponentAction } from '@/api/ui-components';
import {
  PIPELINE_PAGE_LIMIT,
  cloneValue,
  type PipelineDraft,
} from './types';

const props = defineProps<{
  draft: PipelineDraft;
  components: UiComponent[];
  loading: boolean;
  error: string;
  /** Page ids referenced by flows / uiBindings — those pages must stay bound. */
  referencedIds: string[];
  suggestedKinds: string[];
}>();

const emit = defineEmits<{
  (e: 'retry'): void;
}>();

const message = useMessage();
const route = useRoute();
const router = useRouter();

const previewKey = ref('');

const referencedSet = computed(() => new Set(props.referencedIds || []));
const componentByKey = computed(() => {
  const map = new Map<string, UiComponent>();
  for (const item of props.components || []) if (item && item.key) map.set(item.key, item);
  return map;
});
const libraryKeySet = computed(() => new Set(componentByKey.value.keys()));

const selectedKeys = computed(() => new Set(props.draft.pages.map((page) => page.id)));
const selectedLibraryPages = computed(() => props.draft.pages.filter((page) => libraryKeySet.value.has(page.id)));
const legacyPages = computed(() => props.draft.pages.filter((page) => !libraryKeySet.value.has(page.id)));

const previewComponent = computed<UiComponent | null>(() => componentByKey.value.get(previewKey.value) || null);
const previewHtml = computed(() => {
  const html = previewComponent.value?.html;
  return typeof html === 'string' ? html : '';
});

/** Pick a sensible default preview (first bound component, else first bindable one). */
watch(
  () => props.components,
  (list) => {
    const items = list || [];
    if (previewKey.value && items.some((item) => item.key === previewKey.value)) return;
    const firstSelected = items.find((item) => selectedKeys.value.has(item.key));
    const firstBindable = items.find((item) => !bindBlockReason(item));
    const next = firstSelected || firstBindable || items[0];
    previewKey.value = next ? next.key : '';
  },
  { immediate: true },
);

function kindLabel(kind?: string): string {
  if (kind === 'form') return '表单';
  if (kind === 'component') return '组件';
  if (kind === 'html') return 'HTML';
  return kind || '未知';
}

function displayLabel(display?: string): string {
  if (display === 'drawer') return '抽屉';
  if (display === 'inline') return '行内';
  return display || '行内';
}

function isSelected(item: UiComponent): boolean {
  return selectedKeys.value.has(item.key);
}

function isSuggestedKind(item: UiComponent): boolean {
  return (props.suggestedKinds || []).includes(String(item.kind || ''));
}

function isLocked(item: UiComponent): boolean {
  return referencedSet.value.has(item.key);
}

/** Backend publish validation only accepts form/component pages with non-empty html. */
function bindBlockReason(item: UiComponent): string {
  if (item.kind !== 'form' && item.kind !== 'component') return '仅 form / component 可绑定为 Agent 页面';
  if (typeof item.html !== 'string' || !item.html.trim()) return '组件缺少 html，不能作为 Agent 页面';
  return '';
}

function disabledReason(item: UiComponent): string {
  if (isSelected(item)) return isLocked(item) ? '被流程或 uiBindings 引用，不能取消绑定' : '';
  const blocked = bindBlockReason(item);
  if (blocked) return blocked;
  if (props.draft.pages.length >= PIPELINE_PAGE_LIMIT) return `已达 ${PIPELINE_PAGE_LIMIT} 页上限，请先取消部分已选组件`;
  return '';
}

function checkboxDisabled(item: UiComponent): boolean {
  return !!disabledReason(item);
}

/** Only keep the action keys the backend accepts for component pages. */
function mapActions(actions: UiComponentAction[]): BusinessAgentPageAction[] {
  const mapped: BusinessAgentPageAction[] = [];
  for (const action of actions) {
    if (!action) continue;
    const entry: BusinessAgentPageAction = {
      name: String((action as any).name || ''),
      label: String((action as any).label || ''),
    };
    const fields = (action as any).fields;
    if (fields && typeof fields === 'object' && !Array.isArray(fields)) entry.fields = cloneValue(fields);
    mapped.push(entry);
  }
  return mapped;
}

/**
 * Snapshot one UI-library component into the agent page shape the backend stores.
 * `id` must be the component `key` (both share the same lowercase regex).
 */
function pageFromComponent(item: UiComponent): PipelineDraft['pages'][number] {
  const page: PipelineDraft['pages'][number] = {
    id: item.key,
    kind: item.kind === 'form' ? 'form' : 'component',
    title: String(item.title || item.name || item.key).slice(0, 200),
    display: item.display === 'drawer' ? 'drawer' : 'inline',
    html: String(item.html || ''),
    name: String(item.name || item.title || item.key),
  };
  if (item.kind === 'form' && item.schema !== undefined && item.schema !== null) {
    page.schema = cloneValue(item.schema);
  }
  if (item.kind === 'component' && Array.isArray(item.actions) && item.actions.length) {
    page.actions = mapActions(item.actions);
  }
  if (typeof item.ttlSeconds === 'number' && Number.isFinite(item.ttlSeconds)) {
    page.ttlSeconds = item.ttlSeconds;
  }
  return page;
}

/** Library component order first, pre-existing non-library pages afterwards. */
function reorderPages(): void {
  const order = new Map<string, number>();
  (props.components || []).forEach((item, index) => order.set(item.key, index));
  const library = props.draft.pages
    .filter((page) => order.has(page.id))
    .sort((a, b) => (order.get(a.id) as number) - (order.get(b.id) as number));
  const legacy = props.draft.pages.filter((page) => !order.has(page.id));
  props.draft.pages = [...library, ...legacy];
}

function bindComponent(item: UiComponent, checked: boolean): void {
  if (checked) {
    if (isSelected(item)) return;
    const blocked = bindBlockReason(item);
    if (blocked) {
      message.warning(blocked);
      return;
    }
    if (props.draft.pages.length >= PIPELINE_PAGE_LIMIT) {
      message.warning(`页面最多 ${PIPELINE_PAGE_LIMIT} 个，请先取消部分已选组件`);
      return;
    }
    // Copy at binding time: later library edits do not silently rewrite the snapshot.
    props.draft.pages.push(pageFromComponent(item));
  } else {
    if (!isSelected(item)) return;
    if (isLocked(item)) {
      message.warning('这个页面被流程或 uiBindings 引用，不能取消绑定');
      return;
    }
    props.draft.pages = props.draft.pages.filter((page) => page.id !== item.key);
  }
  reorderPages();
}

function goLibrary(): void {
  void router.push({ name: 'UiComponents' });
}

function goAdvanced(): void {
  const id = String(route.params.id || '');
  void router.push({ name: 'BusinessAgentConfig', params: { id } });
}
</script>
