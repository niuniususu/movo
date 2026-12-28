<template>
  <aside class="config-preview" :class="{ embedded }" data-config-preview :data-preview-tab="tab">
    <header class="pv-head">
      <div class="pv-head-copy">
        <span class="pv-eyebrow">CONFIG PREVIEW</span>
        <h3>{{ title || t('configPreview.title') }}</h3>
        <p v-if="subtitle">{{ subtitle }}</p>
      </div>
      <span class="pv-live"><i />{{ t('configPreview.live') }}</span>
    </header>

    <div v-if="inheritedHint" class="pv-inherited">{{ inheritedHint }}</div>

    <div class="pv-summary" aria-label="config summary">
      <div><strong>{{ tools.length }}</strong><span>{{ t('configPreview.counts.tools') }}</span></div>
      <div><strong>{{ blocks.length }}</strong><span>{{ t('configPreview.counts.blocks') }}</span></div>
      <div><strong>{{ capabilities.length }}</strong><span>{{ t('configPreview.counts.capabilities') }}</span></div>
    </div>

    <div class="pv-tabs" role="tablist">
      <button type="button" role="tab" :aria-selected="tab === 'tools'" :class="{ active: tab === 'tools' }" data-pv-tab="tools" @click="tab = 'tools'">
        {{ t('configPreview.tabs.tools') }}<span>{{ tools.length }}</span>
      </button>
      <button type="button" role="tab" :aria-selected="tab === 'blocks'" :class="{ active: tab === 'blocks' }" data-pv-tab="blocks" @click="tab = 'blocks'">
        {{ t('configPreview.tabs.blocks') }}<span>{{ blocks.length }}</span>
      </button>
      <button type="button" role="tab" :aria-selected="tab === 'capabilities'" :class="{ active: tab === 'capabilities' }" data-pv-tab="capabilities" @click="tab = 'capabilities'">
        {{ t('configPreview.tabs.capabilities') }}<span>{{ capabilities.length }}</span>
      </button>
    </div>

    <div class="pv-body">
      <template v-if="tab === 'tools'">
        <div v-if="!tools.length" class="pv-empty">
          <strong>{{ t('configPreview.empty.tools') }}</strong>
          <p>{{ t('configPreview.empty.toolsHint') }}</p>
        </div>
        <div v-else class="pv-tool-list" data-pv-tools>
          <article v-for="row in toolRows" :key="row.name" class="pv-tool-card" :data-preview-tool="row.name">
            <button type="button" class="pv-tool-head" :aria-expanded="expandedTools.has(row.name)" @click="toggleTool(row.name)">
              <span class="pv-tool-copy">
                <strong>{{ row.label }}</strong>
                <code v-if="row.label !== row.name">{{ row.name }}</code>
              </span>
              <span class="pv-risk" :class="row.risk">{{ riskLabel(row.risk) }}</span>
              <span class="pv-caret" :class="{ open: expandedTools.has(row.name) }">›</span>
            </button>
            <p class="pv-purpose">{{ row.purpose }}</p>
            <div v-if="expandedTools.has(row.name)" class="pv-tool-detail">
              <dl>
                <template v-if="row.when">
                  <dt>{{ t('configPreview.tool.when') }}</dt>
                  <dd>{{ row.when }}</dd>
                </template>
                <dt>{{ t('configPreview.tool.approval') }}</dt>
                <dd>{{ approvalLabel(row.approval) }}</dd>
                <dt>{{ t('configPreview.tool.category') }}</dt>
                <dd>{{ row.category || t('configPreview.tool.uncategorized') }}</dd>
                <dt>{{ t('configPreview.tool.source') }}</dt>
                <dd>{{ sourceLabel(row.source) }}</dd>
              </dl>
              <p v-if="!row.known && row.catalogMissing" class="pv-callout">{{ t('configPreview.tool.notInCatalog') }}</p>
            </div>
          </article>
        </div>
      </template>

      <template v-else-if="tab === 'blocks'">
        <div v-if="!blocks.length" class="pv-empty">
          <strong>{{ t('configPreview.empty.blocks') }}</strong>
          <p>{{ t('configPreview.empty.blocksHint') }}</p>
        </div>
        <template v-else>
          <div class="pv-block-picker" role="listbox" :aria-label="t('configPreview.blocks.pick')">
            <button
              v-for="name in blocks"
              :key="name"
              type="button"
              role="option"
              :aria-selected="selectedBlock === name"
              :class="{ active: selectedBlock === name }"
              :data-preview-block="name"
              @click="selectedBlock = name"
            >
              {{ blockDisplayName(name) }}
            </button>
          </div>
          <div v-if="blockGuide" class="pv-block-info">
            <div class="pv-block-title">
              <strong>{{ blockGuide.name }}</strong>
              <code>{{ blockGuide.type }}</code>
              <span>{{ familyLabel(blockGuide.family) }}</span>
            </div>
            <p>{{ blockGuide.summary }}</p>
          </div>
          <p v-else class="pv-callout">{{ t('configPreview.blocks.unknown', { type: selectedBlock }) }}</p>
          <div v-if="blockGuide && blockGuide.states.length > 1" class="pv-states" role="group" :aria-label="t('configPreview.blocks.states')">
            <button
              v-for="state in blockGuide.states"
              :key="state"
              type="button"
              :aria-pressed="previewState === state"
              :class="{ active: previewState === state }"
              @click="previewState = state"
            >{{ stateLabel(state) }}</button>
          </div>
          <div class="pv-frame-wrap">
            <div v-if="frameLoading" class="pv-frame-loading">{{ t('configPreview.blocks.loading') }}</div>
            <iframe
              :key="frameSrc"
              class="pv-frame"
              :class="{ loaded: !frameLoading }"
              :src="frameSrc"
              :title="t('configPreview.blocks.frameTitle')"
              sandbox="allow-scripts allow-same-origin"
              @load="frameLoading = false"
            />
          </div>
          <p class="pv-frame-note">
            {{ t('configPreview.blocks.note') }}
            <a :href="fullPreviewUrl" target="_blank" rel="noopener noreferrer">{{ t('configPreview.blocks.open') }} ↗</a>
          </p>
        </template>
      </template>

      <template v-else>
        <div v-if="!capabilities.length" class="pv-empty">
          <strong>{{ t('configPreview.empty.capabilities') }}</strong>
          <p>{{ t('configPreview.empty.capabilitiesHint') }}</p>
        </div>
        <template v-else>
          <p v-if="capabilitiesDerived" class="pv-callout">{{ t('configPreview.capabilities.derived') }}</p>
          <div class="pv-cap-list" data-pv-capabilities>
            <article v-for="row in capabilityRows" :key="row.ref" class="pv-cap-card" :class="{ missing: row.missing }" :data-preview-capability="row.ref">
              <div class="pv-cap-head">
                <strong>{{ row.label }}</strong>
                <span v-if="row.missing" class="pv-warn">{{ t('configPreview.capabilities.missingTool') }}</span>
                <span v-else-if="row.known" class="pv-ok">{{ t('configPreview.capabilities.linked') }}</span>
              </div>
              <code class="pv-ref">{{ row.ref }}</code>
              <p v-if="row.purpose">{{ row.purpose }}</p>
              <div v-if="row.toolName" class="pv-provider">
                {{ t('configPreview.capabilities.provider') }}：<strong>{{ row.providerLabel }}</strong>
                <code>{{ row.toolName }}</code>
              </div>
              <p v-if="row.missing" class="pv-warning-copy">{{ t('configPreview.capabilities.missingHint', { tool: row.toolName || '' }) }}</p>
              <p v-else-if="!row.known" class="pv-callout">{{ t('configPreview.capabilities.unknown') }}</p>
            </article>
          </div>
          <p class="pv-frame-note">{{ t('configPreview.capabilities.note') }}</p>
        </template>
      </template>
    </div>
  </aside>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue';
import { t, useLocale } from '@/composables/i18n';
import { fetchToolCatalog, type ToolCatalogItem } from '@/api/tools';
import {
  TOOL_GUIDES, blockDisplayName, defaultPreviewState, findCatalogGuide,
  guideForBlock, guideForCapability, localize, toolDisplayName,
  type BlockGuide, type ToolGuide, type ToolRisk, type ToolApproval,
} from './configGuides';

const props = withDefaults(defineProps<{
  tools?: string[];
  blocks?: string[];
  capabilities?: string[];
  title?: string;
  subtitle?: string;
  inheritedHint?: string;
  capabilitiesDerived?: boolean;
  embedded?: boolean;
}>(), { tools: () => [], blocks: () => [], capabilities: () => [], capabilitiesDerived: false, embedded: false });

const { locale } = useLocale();
const tab = ref<'tools' | 'blocks' | 'capabilities'>('blocks');
const catalog = ref<ToolCatalogItem[]>([]);
const catalogLoaded = ref(false);
const selectedBlock = ref('');
const previewState = ref('pending');
const frameLoading = ref(true);
const expandedTools = ref(new Set<string>());

const blockGuide = computed<BlockGuide | undefined>(() => guideForBlock(selectedBlock.value));
const fullPreviewUrl = computed(() => `/block-gallery.html?embed=1&type=${encodeURIComponent(selectedBlock.value || 'task')}`);
const frameSrc = computed(() => {
  const type = selectedBlock.value || 'task';
  const state = previewState.value || 'pending';
  return `/block-gallery.html?embed=1&compact=1&type=${encodeURIComponent(type)}&state=${encodeURIComponent(state)}`;
});

interface ToolRow {
  name: string;
  label: string;
  purpose: string;
  when: string;
  category: string;
  risk: ToolRisk;
  approval: ToolApproval;
  source: 'builtin' | 'catalog' | 'unknown';
  known: boolean;
  catalogMissing: boolean;
}

const toolRows = computed<ToolRow[]>(() => props.tools.map((name) => {
  const guide: ToolGuide | undefined = TOOL_GUIDES[name];
  if (guide) {
    return {
      name,
      label: localize([guide.name['zh-CN'], guide.name['en-US']], locale.value),
      purpose: localize([guide.purpose['zh-CN'], guide.purpose['en-US']], locale.value),
      when: localize([guide.when['zh-CN'], guide.when['en-US']], locale.value),
      category: localize([guide.category['zh-CN'], guide.category['en-US']], locale.value),
      risk: guide.risk, approval: guide.approval, source: 'builtin', known: true, catalogMissing: false,
    };
  }
  const fromCatalog = findCatalogGuide(name, catalog.value);
  if (fromCatalog) {
    return {
      name, label: fromCatalog.label || name, purpose: fromCatalog.purpose,
      when: '', category: fromCatalog.category, risk: 'unknown', approval: 'unknown',
      source: 'catalog', known: false, catalogMissing: false,
    };
  }
  return {
    name, label: toolDisplayName(name, catalog.value, locale.value),
    purpose: catalogLoaded.value ? t('configPreview.tool.unknownPurpose') : t('configPreview.tool.loadingPurpose'),
    when: '', category: '', risk: 'unknown', approval: 'unknown', source: 'unknown', known: false, catalogMissing: catalogLoaded.value,
  };
}));

const capabilityRows = computed(() => props.capabilities.map((ref) => {
  const guide = guideForCapability(ref);
  const toolEntry = guide ? Object.entries(TOOL_GUIDES).find(([, value]) => value === guide) : undefined;
  const toolName = toolEntry?.[0] || '';
  const toolLabel = guide ? localize([guide.name['zh-CN'], guide.name['en-US']], locale.value) : '';
  const known = Boolean(guide);
  const missing = known && !props.tools.includes(toolName);
  return {
    ref, known, missing, toolName, providerLabel: toolLabel,
    label: known ? toolLabel : t('configPreview.capabilities.customLabel'),
    purpose: guide ? localize([guide.purpose['zh-CN'], guide.purpose['en-US']], locale.value) : '',
  };
}));

function resetSelectedBlock(): void {
  if (!props.blocks.includes(selectedBlock.value)) selectedBlock.value = props.blocks[0] || '';
  const state = defaultPreviewState(guideForBlock(selectedBlock.value));
  if (previewState.value === 'pending' || !blockGuide.value?.states.includes(previewState.value)) previewState.value = state;
}

function resetSelectedTool(): void {
  const expanded = new Set(expandedTools.value);
  for (const name of [...expanded]) if (!props.tools.includes(name)) expanded.delete(name);
  if (props.tools.length && ![...expanded].length) expanded.add(props.tools[0]);
  expandedTools.value = expanded;
}

watch(() => props.blocks.join('|'), () => {
  resetSelectedBlock();
  if (tab.value === 'blocks' && !props.blocks.length && props.tools.length) tab.value = 'tools';
  if (tab.value === 'tools' && !props.tools.length && props.blocks.length) tab.value = 'blocks';
}, { immediate: true });
watch(() => props.tools.join('|'), resetSelectedTool, { immediate: true });
watch(selectedBlock, () => {
  const state = defaultPreviewState(blockGuide.value);
  if (!blockGuide.value?.states.includes(previewState.value)) previewState.value = state;
  frameLoading.value = true;
});
watch(previewState, () => { frameLoading.value = true; });

function toggleTool(name: string): void {
  const next = new Set(expandedTools.value);
  if (next.has(name)) next.delete(name); else next.add(name);
  expandedTools.value = next;
}
function riskLabel(risk: ToolRisk): string { return t(`configPreview.risk.${risk}`); }
function approvalLabel(value: ToolApproval): string { return t(`configPreview.approval.${value}`); }
function sourceLabel(value: ToolRow['source']): string { return t(`configPreview.tool.source.${value}`); }
function familyLabel(family: string): string { return t(`configPreview.family.${family}`); }
function stateLabel(state: string): string { return t(`configPreview.state.${state}`); }

onMounted(async () => {
  try {
    const result = await fetchToolCatalog();
    catalog.value = result.items || [];
  } catch {
    catalog.value = [];
  } finally {
    catalogLoaded.value = true;
  }
});
</script>

<style scoped>
.config-preview { --pv-ink: #1c2c49; --pv-muted: #74849c; display: flex; flex-direction: column; min-width: 0; max-height: calc(100vh - 112px); position: sticky; top: 84px; border: 1px solid #dfe6f0; border-radius: 15px; background: #fff; box-shadow: 0 10px 30px rgba(24, 40, 73, .06); overflow: hidden; color: var(--pv-ink); }
.config-preview.embedded { position: static; max-height: none; border: 0; border-radius: 0; background: transparent; box-shadow: none; overflow: visible; }
.pv-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; padding: 13px 13px 11px; background: radial-gradient(500px 150px at 100% 0%, rgba(96, 127, 255, .16), transparent 70%), linear-gradient(135deg, #f7faff, #fff); border-bottom: 1px solid #ebf0f7; }
.pv-eyebrow { display: block; margin-bottom: 3px; color: #7c8ba4; font-size: 8px; font-weight: 780; letter-spacing: .17em; }
.pv-head h3 { margin: 0; font-size: 14px; line-height: 1.3; font-weight: 760; }
.pv-head p { margin: 4px 0 0; color: #8190a6; font-size: 10px; line-height: 1.45; }
.pv-live { display: inline-flex; flex: none; align-items: center; gap: 4px; padding: 3px 6px; border-radius: 999px; background: #eaf8f2; color: #1d795b; font-size: 8px; font-weight: 650; white-space: nowrap; }
.pv-live i { width: 5px; height: 5px; border-radius: 50%; background: #25a77e; }
.pv-inherited { padding: 7px 13px; background: #fffbeb; border-bottom: 1px solid #f6eccf; color: #8b6a16; font-size: 10px; line-height: 1.45; }
.pv-summary { display: grid; grid-template-columns: repeat(3, 1fr); gap: 1px; background: #e9eef5; border-bottom: 1px solid #e7edf5; }
.pv-summary div { display: flex; align-items: baseline; justify-content: center; gap: 4px; padding: 8px 4px; background: #fbfcfe; }
.pv-summary strong { font-size: 15px; line-height: 1; font-weight: 780; font-variant-numeric: tabular-nums; }
.pv-summary span { color: #7c8ba2; font-size: 9px; }
.pv-tabs { display: grid; grid-template-columns: repeat(3, 1fr); gap: 3px; margin: 9px 10px 0; padding: 3px; border-radius: 9px; background: #f1f4f9; }
.pv-tabs button { border: 0; border-radius: 7px; background: transparent; padding: 6px 3px; color: #60718b; font: inherit; font-size: 10px; font-weight: 650; cursor: pointer; white-space: nowrap; }
.pv-tabs button span { margin-left: 3px; color: #9aa7ba; font-size: 8px; font-variant-numeric: tabular-nums; }
.pv-tabs button.active { background: #fff; color: #1e3b78; box-shadow: 0 2px 6px rgba(32, 57, 105, .1); }
.pv-tabs button.active span { color: #5c74a0; }
.pv-body { flex: 1; min-height: 0; overflow-y: auto; padding: 10px; }
.embedded .pv-body { overflow: visible; padding: 2px 0 0; }
.pv-empty { border: 1px dashed #d8e1ed; border-radius: 11px; padding: 22px 14px; text-align: center; color: #8290a5; font-size: 11px; line-height: 1.55; }
.pv-empty strong { display: block; margin-bottom: 4px; color: #50627d; font-size: 12px; }
.pv-empty p { margin: 0; }
.pv-tool-list, .pv-cap-list { display: flex; flex-direction: column; gap: 7px; }
.pv-tool-card, .pv-cap-card { border: 1px solid #e1e8f2; border-radius: 11px; background: #fff; padding: 9px 10px; }
.pv-tool-card:hover, .pv-cap-card:hover { border-color: #c9d7ec; }
.pv-tool-head { display: flex; align-items: flex-start; gap: 6px; width: 100%; border: 0; background: transparent; padding: 0; color: inherit; cursor: pointer; text-align: left; font: inherit; }
.pv-tool-copy { display: flex; flex: 1; flex-direction: column; gap: 2px; min-width: 0; }
.pv-tool-copy strong { overflow-wrap: anywhere; font-size: 11.5px; line-height: 1.35; font-weight: 700; }
.pv-tool-copy code { overflow-wrap: anywhere; color: #8b99ad; font-family: ui-monospace, Consolas, monospace; font-size: 8.5px; }
.pv-risk { flex: none; margin-top: 1px; border-radius: 5px; padding: 2px 5px; font-size: 8px; font-weight: 700; white-space: nowrap; }
.pv-risk.read { background: #eaf6f1; color: #1e7c5f; }
.pv-risk.write { background: #edf3ff; color: #365da8; }
.pv-risk.dangerous { background: #fcecea; color: #b14435; }
.pv-risk.unknown { background: #eef1f5; color: #728198; }
.pv-caret { flex: none; color: #8b9bb2; font-size: 15px; line-height: 1; transform: rotate(0deg); transition: transform .14s; }
.pv-caret.open { transform: rotate(90deg); }
.pv-purpose { margin: 5px 0 0; color: #536781; font-size: 10px; line-height: 1.55; }
.pv-tool-detail { margin-top: 7px; padding-top: 7px; border-top: 1px dashed #e5ebf3; }
.pv-tool-detail dl { display: grid; grid-template-columns: 58px minmax(0, 1fr); gap: 4px 6px; margin: 0; font-size: 9.5px; line-height: 1.5; }
.pv-tool-detail dt { color: #8b9baf; }
.pv-tool-detail dd { margin: 0; color: #40546f; }
.pv-callout { margin: 6px 0 0; border-radius: 8px; padding: 7px 8px; background: #f7f9fc; color: #718199; font-size: 9.5px; line-height: 1.5; }
.pv-block-picker { display: flex; flex-wrap: wrap; gap: 5px; margin-bottom: 8px; }
.pv-block-picker button, .pv-states button { border: 1px solid #dce5f0; border-radius: 7px; background: #fbfcfe; padding: 4px 7px; color: #566a87; font: inherit; font-size: 9.5px; line-height: 1.3; cursor: pointer; }
.pv-block-picker button.active, .pv-states button.active { border-color: #7b94d1; background: #edf3ff; color: #284b8e; font-weight: 700; }
.pv-block-info { margin-bottom: 7px; }
.pv-block-title { display: flex; align-items: center; flex-wrap: wrap; gap: 5px; }
.pv-block-title strong { font-size: 11.5px; }
.pv-block-title code { color: #8b99ad; font-family: ui-monospace, Consolas, monospace; font-size: 8.5px; }
.pv-block-title span { border-radius: 4px; padding: 1px 5px; background: #f0f4fa; color: #7185a1; font-size: 8px; }
.pv-block-info p { margin: 4px 0 0; color: #62748d; font-size: 10px; line-height: 1.5; }
.pv-states { display: flex; flex-wrap: wrap; gap: 4px; margin: 2px 0 7px; }
.pv-states button { padding: 3px 6px; font-size: 8.5px; }
.pv-frame-wrap { position: relative; border: 1px solid #dfe7f2; border-radius: 11px; background: #f6f8fc; overflow: hidden; }
.pv-frame { display: block; width: 100%; height: 330px; border: 0; background: #fff; opacity: 0; transition: opacity .2s; }
.pv-frame.loaded { opacity: 1; }
.pv-frame-loading { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; color: #8493a9; font-size: 10px; pointer-events: none; }
.pv-frame-note { margin: 7px 1px 0; color: #8797ad; font-size: 9px; line-height: 1.5; }
.pv-frame-note a { color: #4167ad; font-weight: 600; text-decoration: none; white-space: nowrap; }
.pv-frame-note a:hover { text-decoration: underline; }
.pv-cap-card.missing { border-color: #f0d6ad; background: #fffcf5; }
.pv-cap-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 6px; }
.pv-cap-head strong { overflow-wrap: anywhere; font-size: 11.5px; line-height: 1.4; }
.pv-ref { display: block; margin-top: 3px; overflow-wrap: anywhere; color: #7d8da4; font-family: ui-monospace, Consolas, monospace; font-size: 8.5px; }
.pv-ok, .pv-warn { flex: none; border-radius: 4px; padding: 2px 5px; font-size: 8px; font-weight: 700; white-space: nowrap; }
.pv-ok { background: #eaf6f1; color: #1e7c5f; }
.pv-warn { background: #fff0d8; color: #9a5e12; }
.pv-cap-card p { margin: 5px 0 0; color: #61748d; font-size: 9.5px; line-height: 1.5; }
.pv-provider { margin-top: 6px; color: #6c7f99; font-size: 9.5px; line-height: 1.5; }
.pv-provider strong { color: #334d75; }
.pv-provider code { margin-left: 3px; color: #8b99ad; font-family: ui-monospace, Consolas, monospace; font-size: 8px; }
.pv-cap-card p.pv-warning-copy { border-radius: 7px; padding: 6px 7px; background: #fff5e3; color: #8b5e17; }
@media (max-width: 1300px) and (min-width: 1001px) {
  .config-preview:not(.embedded) { position: static; max-height: none; }
}
</style>
