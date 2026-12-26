<template>
  <n-drawer
    :show="show"
    :width="drawerWidth"
    placement="right"
    @update:show="handleShowUpdate"
  >
    <n-drawer-content
      class="preview-drawer"
      :title="previewTitle"
      closable
      :native-scrollbar="true"
      body-content-style="padding: 0"
    >
      <div v-if="component" class="preview-page">
        <div class="preview-meta">
          <div class="preview-chips">
            <span class="meta-chip meta-chip--layer">layer · {{ layerLabel(component.layer) }}</span>
            <span class="meta-chip meta-chip--kind" :class="`kind-${component.kind}`">
              {{ kindLabel(component.kind) }} {{ component.kind }}
            </span>
            <span class="meta-chip">display · {{ displayLabel(component.display) }}</span>
            <span class="meta-chip">v{{ component.version ?? 1 }}</span>
          </div>
          <span class="sandbox-chip">
            <n-icon :component="ShieldCheckmarkOutline" />
            沙箱预览
          </span>
        </div>

        <p v-if="component.description" class="preview-desc">{{ component.description }}</p>

        <div class="preview-key-row">
          <span class="preview-key">key · {{ component.key }}</span>
          <span v-if="usageText" class="preview-usage">
            <n-icon :component="PeopleOutline" />
            {{ usageText }}
          </span>
        </div>

        <div v-if="!hasCustomHtml" class="fallback-note">
          <n-icon :component="InformationCircleOutline" />
          <span>该组件未配置 HTML，当前使用内置只读预览展示 schema 字段 / actions。</span>
        </div>

        <p class="preview-hint">
          <n-icon :component="ShieldCheckmarkOutline" />
          组件内容在独立沙箱 iframe 中渲染，允许执行脚本与表单交互，不会影响后台页面。
        </p>

        <div class="preview-frame-shell">
          <iframe
            :srcdoc="previewHtml"
            sandbox="allow-scripts allow-forms"
            referrerpolicy="no-referrer"
            title="组件沙箱预览"
            class="preview-frame"
          ></iframe>
        </div>
      </div>

      <div v-else class="preview-missing">
        <n-empty description="没有可预览的组件" />
        <n-button size="small" @click="handleShowUpdate(false)">关闭</n-button>
      </div>

      <template #footer>
        <div class="preview-footer">
          <span>预览为只读展示，如需修改请关闭后点击「编辑」。</span>
          <n-button size="small" @click="handleShowUpdate(false)">关闭</n-button>
        </div>
      </template>
    </n-drawer-content>
  </n-drawer>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import { NButton, NDrawer, NDrawerContent, NEmpty, NIcon } from 'naive-ui';
import { InformationCircleOutline, PeopleOutline, ShieldCheckmarkOutline } from '@vicons/ionicons5';
import type { UiComponent } from '@/api/ui-components';
import { buildPreviewHtml } from './previewHtml';

const props = defineProps<{
  show: boolean;
  component: UiComponent | null;
}>();

const emit = defineEmits<{ (e: 'update:show', value: boolean): void }>();

const drawerWidth = 'min(960px, 97vw)';

const previewHtml = computed(() => {
  const component = props.component;
  if (!component) return '';
  return buildPreviewHtml({
    kind: component.kind,
    display: component.display,
    name: component.name,
    title: component.title || component.name,
    description: component.description,
    html: component.html,
    schema: component.schema,
    actions: component.actions,
  });
});

const previewTitle = computed(() => props.component?.title || props.component?.name || props.component?.key || '组件预览');

const hasCustomHtml = computed(() => Boolean(props.component?.html && props.component.html.trim()));

const usageText = computed(() => {
  const component = props.component;
  if (!component) return '';
  const count =
    typeof component.usageCount === 'number'
      ? component.usageCount
      : Array.isArray(component.usedBy)
        ? component.usedBy.length
        : undefined;
  if (typeof count !== 'number') return '';
  return `被 ${count} 个 Agent 使用`;
});

function kindLabel(kind: string): string {
  if (kind === 'form') return '表单';
  if (kind === 'component') return '组件';
  if (kind === 'html') return 'HTML';
  return kind;
}

function displayLabel(display: string): string {
  return display === 'drawer' ? '抽屉 drawer' : '内嵌 inline';
}

function layerLabel(layer: string | undefined): string {
  return layer === 'L2' ? 'L2 · 业务公共' : 'L3 · 业务专属';
}

function handleShowUpdate(value: boolean): void {
  emit('update:show', value);
}
</script>

<style scoped>
.preview-drawer :deep(.n-drawer-header) {
  padding: 16px 24px;
  border-bottom: 1px solid #edf1f7;
}

.preview-drawer :deep(.n-drawer-header__main) {
  overflow: hidden;
  color: #17233d;
  font-size: 16px;
  font-weight: 800;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.preview-drawer :deep(.n-drawer-body) {
  background: #f4f7fc;
}

.preview-drawer :deep(.n-drawer-body-content-wrapper) {
  padding: 0 !important;
}

.preview-drawer :deep(.n-drawer-footer) {
  padding: 12px 24px;
  border-top: 1px solid #edf1f7;
  background: #fff;
}

.preview-page {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 18px 22px 22px;
}

.preview-meta {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.preview-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.meta-chip {
  display: inline-flex;
  align-items: center;
  padding: 3px 9px;
  border: 1px solid #dde6f3;
  border-radius: 999px;
  background: #fff;
  color: #5e6e88;
  font-size: 11.5px;
  font-weight: 600;
  line-height: 1.6;
  white-space: nowrap;
}

.meta-chip--layer {
  border-color: #cbdcff;
  background: #f0f5ff;
  color: #2c58c9;
}

.meta-chip--kind.kind-form {
  border-color: #cfe0ff;
  background: #edf4ff;
  color: #2b5fd9;
}

.meta-chip--kind.kind-component {
  border-color: #dbd2ff;
  background: #f3efff;
  color: #6545c9;
}

.meta-chip--kind.kind-html {
  border-color: #ffdfba;
  background: #fff5e8;
  color: #b16a0d;
}

.sandbox-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 10px;
  border-radius: 999px;
  background: #eaf8f0;
  color: #0f7f58;
  font-size: 11.5px;
  font-weight: 650;
  white-space: nowrap;
}

.sandbox-chip .n-icon {
  font-size: 14px;
}

.preview-desc {
  margin: 0;
  color: #65748d;
  font-size: 13px;
  line-height: 1.7;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.preview-key-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.preview-key {
  color: #8491a6;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, 'Courier New', monospace;
  font-size: 11.5px;
  overflow-wrap: anywhere;
}

.preview-usage {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: #64758f;
  font-size: 12px;
}

.preview-usage .n-icon {
  font-size: 14px;
  color: #8797ae;
}

.fallback-note,
.preview-hint {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  margin: 0;
  padding: 8px 10px;
  border-radius: 8px;
  font-size: 12px;
  line-height: 1.6;
}

.fallback-note {
  background: #fff8eb;
  color: #946310;
}

.fallback-note .n-icon,
.preview-hint .n-icon {
  flex: none;
  margin-top: 2px;
  font-size: 14px;
}

.preview-hint {
  margin: 0;
  padding: 0;
  color: #8491a5;
}

.preview-frame-shell {
  overflow: hidden;
  border: 1px solid #dce5f2;
  border-radius: 13px;
  background: #fff;
  box-shadow: 0 14px 38px rgba(20, 42, 94, 0.1);
}

.preview-frame {
  display: block;
  width: 100%;
  height: 70vh;
  min-height: 460px;
  border: 0;
  background: #f4f7fc;
}

.preview-missing {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 14px;
  min-height: 360px;
  padding: 24px;
}

.preview-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  width: 100%;
  color: #8592a6;
  font-size: 12px;
}

@media (max-width: 640px) {
  .preview-page {
    padding: 14px 12px 18px;
  }

  .preview-frame {
    height: 64vh;
    min-height: 380px;
  }

  .preview-footer > span {
    display: none;
  }

  .preview-footer {
    justify-content: flex-end;
  }
}
</style>
