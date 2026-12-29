<template>
  <div class="pack-workbench">
    <header class="wb-hero">
      <div class="hero-copy">
        <div class="hero-eyebrow">{{ t('businessPacks.eyebrow') }}</div>
        <h1>{{ t('businessPacks.title') }}</h1>
        <p>{{ t('businessPacks.subtitle') }}</p>
      </div>
      <div class="hero-actions">
        <n-button size="small" ghost class="hero-button" data-template-market @click="openTemplateMarket">{{ t('businessPacks.templates.button') }}</n-button>
        <n-button size="small" ghost class="hero-button" data-clone-pack @click="openClone">克隆模板</n-button>
        <n-button size="small" ghost class="hero-button" data-manifest-json @click="openManifest">JSON 清单</n-button>
        <n-button size="small" ghost class="hero-button" @click="openBaseAgents">{{ t('baseAgents.title') }}</n-button>
        <span class="sync-pill" :class="{ dirty }">
          <span class="sync-dot" />{{ dirty ? t('status.dirty') : t('status.clean') }}
        </span>
        <n-popconfirm
          :positive-text="t('businessPacks.refresh')"
          :negative-text="t('businessPacks.cancel')"
          @positive-click="reloadAll"
        >
          <template #trigger>
            <n-button size="small" ghost :loading="loadingCatalog" class="hero-button">{{ t('businessPacks.refresh') }}</n-button>
          </template>
          {{ t('businessPacks.refreshConfirm') }}
        </n-popconfirm>
      </div>
    </header>

    <n-alert v-if="catalogError" type="error" :bordered="false" class="catalog-alert">
      {{ catalogError }}
    </n-alert>

    <div v-if="loadingCatalog && !packs.length" class="wb-loading"><span class="big-spinner" /> {{ t('status.loading') }}</div>

    <div v-else class="wb-grid">
      <aside class="pack-rail">
        <div class="rail-head">
          <span>{{ t('businessPacks.rail.title') }}</span>
          <em>{{ packs.length }}</em>
        </div>
        <p class="rail-sub">{{ t('businessPacks.rail.note') }}</p>
        <div class="pack-list">
          <button
            v-for="summary in packs"
            :key="summary.id"
            type="button"
            class="pack-card"
            :class="{ active: summary.id === activePackId }"
            @click="selectPack(summary.id)"
          >
            <div class="pack-card-top">
              <span class="pack-id">{{ summary.id }}</span>
              <span class="mode-pill" :class="summaryMode(summary)">{{ summaryMode(summary) === 'custom' ? t('businessPacks.mode.custom') : t('businessPacks.mode.composed') }}</span>
            </div>
            <strong>{{ summary.displayName || summary.name }}</strong>
            <p>{{ summary.profession ? summary.profession + ' · ' : '' }}{{ summary.displayDescription || summary.description }}</p>
            <div class="pack-card-foot">
              <span>v{{ summary.version }}</span>
              <span>{{ t('businessPacks.rail.stageCount', { count: summary.stages }) }}</span>
              <span v-if="summary.id === activePackId && dirty" class="modified-mark">{{ t('businessPacks.rail.modified') }}</span>
            </div>
          </button>
        </div>
        <div class="rail-foot">
          <span class="foot-mark">M</span>
          <div><strong>{{ t('businessPacks.rail.builtin') }}</strong><span>{{ packs.length ? 'image-design / research-brief / travel-roadbook' : '—' }}</span></div>
        </div>
      </aside>

      <main class="pack-main">
        <n-spin :show="loadingPack">
              <BusinessPackEditor
                v-if="pack"
                v-model:pack="editorPack"
                :base-agents="baseAgents"
                :standard-blocks="standardBlocks"
                :ui-components="uiComponents"
                :sub-agents="subAgentOptions"
                @active-stage="activeStageId = $event"
              />
          <div v-else class="main-loading">{{ t('status.loading') }}</div>
        </n-spin>
        <BusinessPackRequiresCheck v-if="pack" :pack="pack" />
      </main>

      <aside class="inspector">
        <div class="inspector-card">
          <div class="inspector-bar">
            <span class="compile-state" :class="compileClass">
              <span class="state-dot" />{{ compileStateLabel }}
            </span>
            <n-button size="tiny" secondary :loading="compiling" :disabled="!pack" @click="runCompile">⟳ {{ t('businessPacks.preview.compile') }}</n-button>
          </div>

          <n-tabs v-model:value="activeTab" type="segment" size="small" animated @update:value="handleTab">
            <n-tab-pane name="insight" :tab="t('businessPacks.preview.tab.insight')">
              <ConfigPreviewPanel
                v-if="activeStagePreview"
                embedded
                :title="activeStagePreview.stage.title || activeStagePreview.stage.id"
                :subtitle="t('configPreview.subtitle.stage')"
                :tools="activeStagePreview.tools"
                :blocks="activeStagePreview.blocks"
                :capabilities="activeStagePreview.capabilities"
                :inherited-hint="activeStagePreview.inheritedHint || undefined"
                :capabilities-derived="activeStagePreview.capabilitiesDerived"
              />
              <div v-else class="main-loading">{{ t('status.loading') }}</div>
            </n-tab-pane>
            <n-tab-pane name="compile" :tab="t('businessPacks.preview.tab.compile')">
              <BusinessPackCompiledPreview :compiled="compiled" :errors="compileErrors" :error="compileError" :loading="compiling" />
            </n-tab-pane>
            <n-tab-pane name="diff" :tab="t('businessPacks.preview.tab.diff')">
              <BusinessPackDiffView :diff="diff" :loading="diffLoading" :error="diffError" @refresh="refreshDiff" />
            </n-tab-pane>
            <n-tab-pane name="runtime" :tab="t('businessPacks.preview.tab.runtime')">
              <BusinessPackRuntimeView
                :runtime="runtime"
                :loading="runtimeLoading"
                :error="runtimeError"
                :versions="versions"
                :versions-loading="versionsLoading"
                :rollback-busy="rollbackBusy"
                @refresh="refreshRuntime"
                @rollback="handleRollback"
              />
            </n-tab-pane>
          </n-tabs>

          <footer class="apply-bar">
            <div class="apply-meta">
              <span class="next-version">{{ t('actions.nextVersion', { version: nextVersion }) }}</span>
              <span v-if="agentId" class="agent-id">Agent {{ shortAgentId }}</span>
            </div>
            <div v-if="agentId" class="agent-link-row">
              <n-button size="tiny" secondary @click="openConfig">{{ t('actions.openConfig') }}</n-button>
            </div>
            <div class="apply-buttons">
              <n-popconfirm
                :positive-text="t('actions.applyDraft')"
                :negative-text="t('businessPacks.cancel')"
                @positive-click="applyCurrent(false)"
              >
                <template #trigger>
                  <n-button size="small" secondary :disabled="!canApply || applyBusy" :loading="applyBusy && !publishIntent">
                    {{ t('actions.applyDraft') }}
                  </n-button>
                </template>
                {{ t('actions.applyDraftConfirm') }}
              </n-popconfirm>
              <n-popconfirm
                :positive-text="t('actions.applyPublish')"
                :negative-text="t('businessPacks.cancel')"
                @positive-click="applyCurrent(true)"
              >
                <template #trigger>
                  <n-button size="small" type="primary" :disabled="!canApply || applyBusy" :loading="applyBusy && publishIntent">
                    {{ t('actions.applyPublish') }}
                  </n-button>
                </template>
                {{ t('actions.applyPublishConfirm', { version: nextVersion }) }}
              </n-popconfirm>
            </div>
            <n-alert v-if="diff?.willOverwriteActive" type="warning" :bordered="false" class="conflict-alert">
              <div class="conflict-title">⚠ 将覆盖已有业务 Agent「{{ diff.agentName }}」（{{ diff.agentKey }}）</div>
              <div v-for="reason in (diff.conflict?.reasons || [])" :key="reason" class="conflict-reason">· {{ reason }}</div>
              <div v-if="diff.preserved" class="conflict-reason">
                保留：手工工具 {{ diff.preserved.manualTools.length }} 个、手工 UI 页面 {{ diff.preserved.pages }} 个、flows {{ diff.preserved.flows }} 条、uiBindings {{ diff.preserved.uiBindings }} 条、其它子 Agent {{ diff.preserved.subAgents }} 个
              </div>
              <n-checkbox v-model:checked="overwriteConfirmed" class="conflict-check">
                我确认覆盖：业务包生成的提示词与工具将以本包为准
              </n-checkbox>
            </n-alert>
            <p v-if="applyBlockedReason" class="apply-tip">{{ applyBlockedReason }}</p>
          </footer>
        </div>
      </aside>
    </div>

    <n-modal v-model:show="cloneOpen" preset="card" style="width: 460px" title="克隆模板为新的业务包">
      <div class="clone-form" data-clone-form>
        <label class="clone-field"><span>新业务包 ID</span><n-input v-model:value="cloneForm.id" placeholder="my-pack-copy" /></label>
        <label class="clone-field"><span>显示名称</span><n-input v-model:value="cloneForm.name" placeholder="我的业务包" /></label>
        <label class="clone-field"><span>业务 Agent key</span><n-input v-model:value="cloneForm.agentKey" placeholder="my-pack-copy" /></label>
        <label class="clone-field"><span>Agent 名称</span><n-input v-model:value="cloneForm.agentName" placeholder="我的业务助手" /></label>
        <label class="clone-field"><span>版本</span><n-input v-model:value="cloneForm.version" placeholder="0.1.0" /></label>
        <p class="clone-hint">只复制模板清单（阶段、uiKit、presentation）；不会修改原模板。克隆后编辑并点击「应用草稿」才会创建新的业务 Agent。</p>
      </div>
      <template #footer>
        <div class="clone-actions">
          <n-button size="small" secondary @click="cloneOpen = false">取消</n-button>
          <n-button size="small" type="primary" :loading="cloneBusy" :disabled="!cloneForm.id || !cloneForm.name || !cloneForm.agentKey || !cloneForm.agentName" @click="confirmClone">克隆</n-button>
        </div>
      </template>
    </n-modal>

    <BusinessPackTemplateMarket
      v-model:show="templateMarketOpen"
      :pack="pack"
      :existing-pack-ids="packs.map((item) => item.id)"
      @installed="handleTemplateInstalled"
    />

    <n-modal v-model:show="manifestOpen" preset="card" style="width: 880px" title="业务包 JSON 清单（高级编辑）">
      <div class="manifest-body" data-manifest-form>
        <p class="manifest-hint">直接编辑完整清单后应用：可写 <code>preset:&lt;name&gt;</code>、<code>component:&lt;key&gt;</code>、<code>gate.blockType</code> 为 a2ui / component、<code>uiKit</code>、<code>requires[]</code> 等表单未完全暴露的字段。应用后仍需校验、依赖检查、应用草稿 / 发布；不会修改其它业务包。</p>
        <textarea
          v-model="manifestText"
          class="manifest-textarea"
          data-manifest-textarea
          spellcheck="false"
          aria-label="业务包 JSON 清单"
        />
        <p v-if="manifestError" class="manifest-error" data-manifest-error role="alert">{{ manifestError }}</p>
      </div>
      <template #footer>
        <div class="clone-actions">
          <n-button size="small" secondary @click="manifestOpen = false">取消</n-button>
          <n-button size="small" type="primary" data-manifest-apply @click="applyManifest">应用并校验</n-button>
        </div>
      </template>
    </n-modal>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { useRouter } from 'vue-router';
import { NAlert, NButton, NCheckbox, NInput, NModal, NPopconfirm, NSpin, NTabPane, NTabs, useMessage } from 'naive-ui';
import { t } from '@/composables/i18n';
import {
  applyBusinessPackDraft,
  compileBusinessPackDraft,
  diffBusinessPackDraft,
  fetchBusinessPack,
  cloneBusinessPack,
  fetchBusinessPackCatalog,
  fetchBusinessPackRuntime,
  type BaseAgentContract,
  type BusinessPackDiff,
  type BusinessPackRuntimeState,
  type BusinessPackSpec,
  type BusinessPackSummary,
  type BusinessPackTemplate,
  type CompiledBusinessPack,
} from '@/api/business-packs';
import {
  activateBusinessAgentVersion,
  fetchBusinessAgents,
  fetchBusinessAgentVersions,
  type BusinessAgentVersion,
} from '@/api/business-agents';
import { listUiComponents, type UiComponent } from '@/api/ui-components';
import BusinessPackEditor from './BusinessPackEditor.vue';
import BusinessPackCompiledPreview from './BusinessPackCompiledPreview.vue';
import BusinessPackDiffView from './BusinessPackDiffView.vue';
import BusinessPackRuntimeView from './BusinessPackRuntimeView.vue';
import ConfigPreviewPanel from './ConfigPreviewPanel.vue';
import BusinessPackRequiresCheck from './BusinessPackRequiresCheck.vue';
import BusinessPackTemplateMarket from './BusinessPackTemplateMarket.vue';
import { capabilityRefForTool } from './configGuides';

const message = useMessage();
const router = useRouter();

const cloneOpen = ref(false);
const cloneBusy = ref(false);
const templateMarketOpen = ref(false);
const manifestOpen = ref(false);
const manifestText = ref('');
const manifestError = ref('');
const cloneForm = ref({ id: '', name: '', agentKey: '', agentName: '', version: '0.1.0' });
/** Clones created from templates in this session (not persisted until apply-draft). */
const localClones = ref<BusinessPackSummary[]>([]);
const localCloneManifests = ref<Record<string, BusinessPackSpec>>({});
const loadingCatalog = ref(true);
const catalogError = ref('');
const baseAgents = ref<BaseAgentContract[]>([]);
const uiComponents = ref<UiComponent[]>([]);
const subAgentOptions = ref<Array<{ key: string; name: string; description: string }>>([]);
const standardBlocks = ref<string[]>([]);
const packs = ref<BusinessPackSummary[]>([]);
const activePackId = ref('');
const pack = ref<BusinessPackSpec | null>(null);
const baselineJson = ref('');
const loadingPack = ref(false);

const compiled = ref<CompiledBusinessPack | null>(null);
const compileErrors = ref<string[]>([]);
const compileError = ref('');
const compiling = ref(false);
const compilePending = ref(false);
const activeTab = ref('insight');
const activeStageId = ref<string | null>(null);

const diff = ref<BusinessPackDiff | null>(null);
const diffLoading = ref(false);
const diffError = ref('');
const diffRequested = ref(false);

const runtime = ref<BusinessPackRuntimeState | null>(null);
const runtimeLoading = ref(false);
const runtimeError = ref('');
const versions = ref<BusinessAgentVersion[]>([]);
const versionsLoading = ref(false);
const appliedAgentId = ref<string | null>(null);
const applyBusy = ref(false);
const publishIntent = ref(false);
const rollbackBusy = ref<number | null>(null);
const overwriteConfirmed = ref(false);

let compileTimer: number | undefined;
let compileSeq = 0;
let diffSeq = 0;
let runtimeSeq = 0;
let versionsSeq = 0;
let packSeq = 0;

const editorPack = computed<BusinessPackSpec>({
  get: () => pack.value as BusinessPackSpec,
  set: (value: BusinessPackSpec) => { pack.value = value; },
});

const dirty = computed(() => {
  if (!pack.value || !baselineJson.value) return false;
  try { return JSON.stringify(pack.value) !== baselineJson.value; } catch { return false; }
});

const activeStagePreview = computed(() => {
  const current = pack.value;
  const stage = current?.stages.find((item) => item.id === activeStageId.value) || current?.stages[0];
  if (!current || !stage) return null;
  const base = current.mode === 'composed' && stage.baseAgent
    ? baseAgents.value.find((agent) => agent.id === stage.baseAgent)
    : undefined;
  const tools = stage.tools.length ? stage.tools : (base?.tools || []);
  const blocks = stage.uiBlocks.length ? stage.uiBlocks : (base?.uiBlocks || []);
  const capabilities = tools.map(capabilityRefForTool).filter(Boolean);
  let inheritedHint = '';
  if (base && current.mode === 'composed' && (!stage.tools.length || !stage.uiBlocks.length)) {
    inheritedHint = t('configPreview.inheritedFrom', { agent: base.name || base.id });
  }
  return {
    stage, tools, blocks, capabilities, inheritedHint,
    capabilitiesDerived: capabilities.length > 0,
  };
});

const agentId = computed(() => appliedAgentId.value || diff.value?.agentId || runtime.value?.agentId || null);
const shortAgentId = computed(() => {
  const value = agentId.value || '';
  return value.length > 12 ? `${value.slice(0, 8)}…` : value;
});

const nextVersion = computed(() => {
  const published = diff.value?.publishedVersion ?? runtime.value?.publishedVersion ?? 0;
  return published + 1;
});

const canApply = computed(() => !!pack.value && !!compiled.value && !compiling.value && !compilePending.value
  && !compileError.value && compileErrors.value.length === 0 && !applyBusy.value);

const applyBlockedReason = computed(() => {
  if (!pack.value) return '';
  if (compiling.value || compilePending.value) return t('status.loading');
  if (compileError.value || compileErrors.value.length) return t('actions.compileFirst');
  return '';
});

const compileStateLabel = computed(() => {
  if (compiling.value || compilePending.value) return t('businessPacks.preview.compiling');
  if (compileError.value || compileErrors.value.length) return t('businessPacks.preview.failed');
  if (compiled.value) return t('businessPacks.preview.success');
  return t('status.noCompile');
});

const compileClass = computed(() => {
  if (compiling.value || compilePending.value) return 'pending';
  if (compileError.value || compileErrors.value.length) return 'failed';
  if (compiled.value) return 'ok';
  return 'idle';
});

function summaryMode(summary: BusinessPackSummary): 'composed' | 'custom' {
  if (summary.mode) return summary.mode;
  return summary.baseAgents.some(Boolean) ? 'composed' : 'custom';
}

function errorParts(error: any): { message: string; errors: string[] } {
  const detail = error?.response?.data?.detail;
  if (Array.isArray(detail)) {
    return {
      message: '',
      errors: detail.map((item: any) => {
        const location = Array.isArray(item?.loc) ? item.loc.filter((part: any) => part !== 'pack' && part !== 'body').join('.') : '';
        return `${location ? location + ': ' : ''}${item?.msg || JSON.stringify(item)}`;
      }),
    };
  }
  if (detail && typeof detail === 'object') {
    if (Array.isArray(detail.errors)) return { message: String(detail.message || ''), errors: detail.errors.map(String) };
    if (detail.message) return { message: String(detail.message), errors: [] };
    return { message: JSON.stringify(detail), errors: [] };
  }
  if (typeof detail === 'string' && detail) return { message: detail, errors: [] };
  return { message: error?.message || String(error), errors: [] };
}

function errorSummary(error: any): string {
  const parts = errorParts(error);
  return parts.errors.length ? parts.errors.join('; ') : parts.message;
}

function resetInspection(): void {
  window.clearTimeout(compileTimer);
  compileSeq += 1;
  diffSeq += 1;
  runtimeSeq += 1;
  versionsSeq += 1;
  compiled.value = null;
  compileErrors.value = [];
  compileError.value = '';
  compiling.value = false;
  compilePending.value = true;
  diff.value = null;
  diffRequested.value = false;
  diffLoading.value = false;
  diffError.value = '';
  runtime.value = null;
  runtimeLoading.value = false;
  runtimeError.value = '';
  versions.value = [];
  versionsLoading.value = false;
  rollbackBusy.value = null;
  applyBusy.value = false;
  publishIntent.value = false;
  overwriteConfirmed.value = false;
}

async function loadCatalog(): Promise<void> {
  loadingCatalog.value = true;
  catalogError.value = '';
  try {
    const data = await fetchBusinessPackCatalog();
    baseAgents.value = data.baseAgents || [];
    standardBlocks.value = data.standardBlocks || [];
    const known = new Set((data.packs || []).map((item) => item.id));
    packs.value = [...(data.packs || []), ...localClones.value.filter((item) => !known.has(item.id))];
    const [components, agents] = await Promise.all([
      listUiComponents().catch(() => [] as UiComponent[]),
      fetchBusinessAgents().catch(() => [] as any[]),
    ]);
    uiComponents.value = components || [];
    subAgentOptions.value = (agents || []).map((agent: any) => ({
      key: agent.key, name: agent.name || agent.key, description: agent.description || '',
    }));
  } catch (error: any) {
    catalogError.value = `${t('businessPacks.catalogFailed')}: ${errorSummary(error)}`;
  } finally {
    loadingCatalog.value = false;
  }
}

async function reloadAll(): Promise<void> {
  const previous = activePackId.value;
  await loadCatalog();
  const target = previous || packs.value[0]?.id || '';
  if (target) await selectPack(target, true);
}

async function selectPack(id: string, force = false): Promise<void> {
  if (!id) return;
  if (!force && id === activePackId.value && pack.value) return;
  const localManifest = localCloneManifests.value[id];
  if (localManifest) {
    resetInspection();
    activePackId.value = id;
    pack.value = JSON.parse(JSON.stringify(localManifest)) as BusinessPackSpec;
    baselineJson.value = '';
    appliedAgentId.value = null;
    loadingPack.value = false;
    await runCompile();
    return;
  }
  const seq = ++packSeq;
  loadingPack.value = true;
  try {
    const detail = await fetchBusinessPack(id);
    if (seq !== packSeq) return;
    resetInspection();
    activePackId.value = id;
    pack.value = JSON.parse(JSON.stringify(detail)) as BusinessPackSpec;
    baselineJson.value = JSON.stringify(pack.value);
    appliedAgentId.value = null;
  } catch (error: any) {
    if (seq !== packSeq) return;
    message.error(t('actions.failed', { reason: errorSummary(error) }));
  } finally {
    if (seq === packSeq) loadingPack.value = false;
  }
}

function openClone(): void {
  if (!pack.value) return;
  const baseId = pack.value.id;
  let suffix = 'copy';
  let n = 1;
  while (packs.value.some((item) => item.id === `${baseId}-${suffix}`) || localCloneManifests.value[`${baseId}-${suffix}`]) {
    n += 1;
    suffix = `copy-${n}`;
  }
  const id = `${baseId}-${suffix}`;
  cloneForm.value = {
    id,
    name: `${pack.value.name} 副本`,
    agentKey: id,
    agentName: pack.value.agentName,
    version: '0.1.0',
  };
  cloneOpen.value = true;
}

function openManifest(): void {
  if (!pack.value) return;
  manifestError.value = '';
  manifestText.value = JSON.stringify(pack.value, null, 2);
  manifestOpen.value = true;
}

function applyManifest(): void {
  if (!pack.value) return;
  let parsed: any;
  try {
    parsed = JSON.parse(manifestText.value);
  } catch (error: any) {
    manifestError.value = `JSON 解析失败：${error?.message || error}`;
    return;
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    manifestError.value = '清单必须是 JSON 对象';
    return;
  }
  if (parsed.id !== pack.value.id) {
    manifestError.value = `清单 id (${parsed.id}) 必须与当前业务包 id (${pack.value.id}) 一致；如需新业务包请使用克隆模板。`;
    return;
  }
  manifestError.value = '';
  pack.value = parsed as BusinessPackSpec;
  manifestOpen.value = false;
  message.success('JSON 清单已应用到表单，正在校验…');
}

async function confirmClone(): Promise<void> {
  if (!pack.value || cloneBusy.value) return;
  cloneBusy.value = true;
  try {
    const sourceId = pack.value.id;
    const result = await cloneBusinessPack(sourceId, { ...cloneForm.value });
    const cloned = result.pack;
    localCloneManifests.value = { ...localCloneManifests.value, [cloned.id]: cloned };
    const summary = summaryFromPack(cloned);
    if (!packs.value.some((item) => item.id === cloned.id)) {
      localClones.value = [...localClones.value, summary];
      packs.value = [...packs.value, summary];
    }
    resetInspection();
    activePackId.value = cloned.id;
    pack.value = JSON.parse(JSON.stringify(cloned)) as BusinessPackSpec;
    baselineJson.value = '';
    appliedAgentId.value = null;
    cloneOpen.value = false;
    message.success(`已克隆模板 ${sourceId} → ${cloned.id}；修改后点击「应用草稿」创建新的业务 Agent`);
    await runCompile();
  } catch (error: any) {
    message.error(t('actions.failed', { reason: errorSummary(error) }));
  } finally {
    cloneBusy.value = false;
  }
}

/** Left-rail card for a pack that only exists in this workbench session. */
function summaryFromPack(cloned: BusinessPackSpec): BusinessPackSummary {
  return {
    id: cloned.id,
    name: cloned.name,
    version: cloned.version,
    description: cloned.description,
    agentKey: cloned.agentKey,
    agentName: cloned.agentName,
    mode: cloned.mode,
    stages: cloned.stages.length,
    baseAgents: cloned.stages.map((stage) => stage.baseAgent || null),
    displayName: cloned.presentation?.displayName || cloned.name,
    profession: cloned.presentation?.profession || '',
    displayDescription: cloned.presentation?.displayDescription || cloned.description,
    avatar: cloned.presentation?.avatar || '',
    examplePrompts: cloned.presentation?.examplePrompts || [],
    uiKit: cloned.uiKit,
  };
}

function openTemplateMarket(): void {
  templateMarketOpen.value = true;
}

async function handleTemplateInstalled(payload: { pack: BusinessPackSpec; template: BusinessPackTemplate }): Promise<void> {
  const cloned = payload.pack;
  localCloneManifests.value = { ...localCloneManifests.value, [cloned.id]: cloned };
  const summary = summaryFromPack(cloned);
  if (!packs.value.some((item) => item.id === cloned.id)) {
    localClones.value = [...localClones.value, summary];
    packs.value = [...packs.value, summary];
  }
  resetInspection();
  activePackId.value = cloned.id;
  pack.value = JSON.parse(JSON.stringify(cloned)) as BusinessPackSpec;
  baselineJson.value = '';
  appliedAgentId.value = null;
  templateMarketOpen.value = false;
  message.success(t('businessPacks.templates.installed', { name: payload.template.displayName || payload.template.name, id: cloned.id }));
  await runCompile();
}

async function runCompile(): Promise<void> {
  if (!pack.value) return;
  window.clearTimeout(compileTimer);
  const seq = ++compileSeq;
  compiling.value = true;
  compileError.value = '';
  compileErrors.value = [];
  compilePending.value = false;
  try {
    const result = await compileBusinessPackDraft(JSON.parse(JSON.stringify(pack.value)) as BusinessPackSpec);
    if (seq !== compileSeq) return;
    compiled.value = result;
  } catch (error: any) {
    if (seq !== compileSeq) return;
    compiled.value = null;
    const parts = errorParts(error);
    compileError.value = parts.errors.length ? '' : parts.message;
    compileErrors.value = parts.errors;
  } finally {
    if (seq === compileSeq) {
      compiling.value = false;
      compilePending.value = false;
    }
  }
}

async function loadDiff(switchTab = false): Promise<void> {
  if (!pack.value) return;
  if (switchTab) activeTab.value = 'diff';
  diffRequested.value = true;
  const seq = ++diffSeq;
  diffLoading.value = true;
  diffError.value = '';
  try {
    const result = await diffBusinessPackDraft(JSON.parse(JSON.stringify(pack.value)) as BusinessPackSpec);
    if (seq !== diffSeq) return;
    diff.value = result;
    overwriteConfirmed.value = false;
    if (result.agentId) {
      appliedAgentId.value = result.agentId;
      await loadVersions();
    }
  } catch (error: any) {
    if (seq !== diffSeq) return;
    diff.value = null;
    diffError.value = t('actions.failed', { reason: errorSummary(error) });
  } finally {
    if (seq === diffSeq) diffLoading.value = false;
  }
}

function refreshDiff(): void {
  void loadDiff(true);
}

async function loadRuntime(switchTab = false): Promise<void> {
  if (!pack.value) return;
  if (switchTab) activeTab.value = 'runtime';
  const seq = ++runtimeSeq;
  runtimeLoading.value = true;
  runtimeError.value = '';
  try {
    const result = await fetchBusinessPackRuntime(pack.value.agentKey);
    if (seq !== runtimeSeq) return;
    runtime.value = result;
    if (result.agentId) {
      appliedAgentId.value = result.agentId;
      await loadVersions();
    }
  } catch (error: any) {
    if (seq !== runtimeSeq) return;
    runtime.value = null;
    if (error?.response?.status === 404) {
      runtimeError.value = t('businessPacks.runtime.notApplied');
    } else {
      runtimeError.value = t('actions.failed', { reason: errorSummary(error) });
    }
  } finally {
    if (seq === runtimeSeq) runtimeLoading.value = false;
  }
}

function refreshRuntime(): void {
  void loadRuntime(true);
}

async function loadVersions(): Promise<void> {
  const id = agentId.value;
  if (!id) { versions.value = []; return; }
  const seq = ++versionsSeq;
  versionsLoading.value = true;
  try {
    const result = await fetchBusinessAgentVersions(id);
    if (seq === versionsSeq && agentId.value === id) versions.value = result || [];
  } catch {
    if (seq === versionsSeq) versions.value = [];
  } finally {
    if (seq === versionsSeq) versionsLoading.value = false;
  }
}

function handleTab(name: string | number): void {
  const tab = String(name);
  activeTab.value = tab;
  if (tab === 'diff' && !diffRequested.value && !diffLoading.value) void loadDiff(false);
  if (tab === 'runtime' && !runtimeLoading.value) void loadRuntime(false);
}

async function applyCurrent(publish: boolean): Promise<void> {
  if (!pack.value || !canApply.value) {
    if (!canApply.value) message.warning(t('actions.compileFirst'));
    return;
  }
  publishIntent.value = publish;
  applyBusy.value = true;
  const seq = compileSeq;
  try {
    const result = await applyBusinessPackDraft(
      JSON.parse(JSON.stringify(pack.value)) as BusinessPackSpec, publish, overwriteConfirmed.value,
    );
    appliedAgentId.value = result.agent.id;
    baselineJson.value = JSON.stringify(pack.value);
    message.success(publish
      ? t('actions.appliedPublish', { version: result.publishedVersion })
      : t('actions.appliedDraft'));
    overwriteConfirmed.value = false;
    diff.value = null;
    diffRequested.value = false;
    runtime.value = null;
    await loadDiff(false);
    await loadRuntime(false);
    if (seq === compileSeq) activeTab.value = publish ? 'runtime' : 'diff';
  } catch (error: any) {
    message.error(t('actions.failed', { reason: errorSummary(error) }));
  } finally {
    applyBusy.value = false;
    publishIntent.value = false;
  }
}

async function handleRollback(version: number): Promise<void> {
  const id = agentId.value;
  if (!id || rollbackBusy.value !== null) return;
  rollbackBusy.value = version;
  try {
    await activateBusinessAgentVersion(id, version);
    message.success(t('actions.rollbackDone', { version }));
    await Promise.all([loadVersions(), loadRuntime(false), diffRequested.value ? loadDiff(false) : Promise.resolve()]);
  } catch (error: any) {
    message.error(t('actions.failed', { reason: errorSummary(error) }));
  } finally {
    rollbackBusy.value = null;
  }
}

function openConfig(): void {
  if (!agentId.value) return;
  void router.push({ name: 'BusinessAgentConfig', params: { id: agentId.value } });
}

function openBaseAgents(): void {
  void router.push({ name: 'BusinessBaseAgents' });
}

watch(pack, (value) => {
  if (!value) return;
  compilePending.value = true;
  window.clearTimeout(compileTimer);
  compileTimer = window.setTimeout(() => { void runCompile(); }, 420);
}, { deep: true });

onMounted(async () => {
  await loadCatalog();
  const first = packs.value[0]?.id || '';
  if (first) await selectPack(first);
});

onBeforeUnmount(() => {
  window.clearTimeout(compileTimer);
  compileSeq += 1;
  diffSeq += 1;
  runtimeSeq += 1;
  versionsSeq += 1;
  packSeq += 1;
});
</script>

<style scoped>
.clone-form { display: flex; flex-direction: column; gap: 10px; }
.clone-field { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: #475569; }
.clone-hint { margin: 2px 0 0; font-size: 12px; line-height: 1.6; color: #64748b; }
.clone-actions { display: flex; justify-content: flex-end; gap: 8px; }
.manifest-body { display: flex; flex-direction: column; gap: 8px; }
.manifest-hint { margin: 0; font-size: 12px; line-height: 1.6; color: #64748b; }
.manifest-hint code { padding: 1px 4px; border-radius: 4px; background: #eef2f9; color: #3157d5; font-size: 11px; }
.manifest-textarea { width: 100%; height: 52vh; min-height: 280px; padding: 10px; border: 1px solid #dfe6f0; border-radius: 10px; font-family: ui-monospace, Consolas, monospace; font-size: 12px; line-height: 1.5; color: #1c2c4a; resize: vertical; background: #fbfcfe; }
.manifest-textarea:focus { outline: none; border-color: #345ad6; box-shadow: 0 0 0 2px rgba(49, 87, 213, .12); }
.manifest-error { margin: 0; padding: 7px 9px; border-radius: 8px; background: #fdf0ee; color: #a2362b; font-size: 12px; line-height: 1.5; }
.pack-workbench { --ink: #17243e; --muted: #6c7e9a; --line: #e0e7f0; --accent: #3157d5; display: flex; flex-direction: column; gap: 14px; max-width: 1700px; margin: 0 auto; padding: 2px 2px 36px; }
.wb-hero { position: relative; overflow: hidden; display: flex; align-items: center; justify-content: space-between; gap: 20px; background: radial-gradient(900px 320px at 93% -20%, rgba(101, 132, 255, .45), transparent 60%), radial-gradient(560px 250px at 0% 130%, rgba(27, 145, 145, .28), transparent 65%), linear-gradient(120deg, #16213c 0%, #1d2c50 58%, #263b68 100%); border-radius: 20px; padding: 22px 24px; color: #fff; box-shadow: 0 16px 44px rgba(22, 35, 66, .18); }
.wb-hero::after { content: ''; position: absolute; right: 128px; top: -40px; width: 180px; height: 180px; border: 1px solid rgba(255,255,255,.1); border-radius: 50%; box-shadow: 0 0 0 34px rgba(255,255,255,.035), 0 0 0 68px rgba(255,255,255,.025); pointer-events: none; }
.hero-copy { position: relative; z-index: 1; min-width: 0; }
.hero-eyebrow { font-size: 9px; letter-spacing: .24em; font-weight: 760; color: #a9bcf0; margin-bottom: 5px; }
.hero-copy h1 { margin: 0; font-size: 26px; letter-spacing: -.02em; font-weight: 780; line-height: 1.15; }
.hero-copy p { margin: 7px 0 0; max-width: 760px; color: #c4d0ed; font-size: 12px; line-height: 1.6; }
.hero-actions { position: relative; z-index: 1; display: flex; align-items: center; flex-wrap: wrap; justify-content: flex-end; gap: 8px; flex: none; }
.sync-pill { display: inline-flex; align-items: center; gap: 6px; padding: 5px 10px; border-radius: 999px; background: rgba(255,255,255,.1); border: 1px solid rgba(255,255,255,.13); color: #d7e4ff; font-size: 10px; white-space: nowrap; }
.sync-pill.dirty { background: rgba(237, 171, 61, .18); border-color: rgba(255, 203, 117, .3); color: #ffe2ae; }
.sync-dot { width: 5px; height: 5px; border-radius: 50%; background: #6de1b3; }
.sync-pill.dirty .sync-dot { background: #ffc46b; }
.hero-button { border-color: rgba(255,255,255,.3) !important; color: #e1e9ff !important; }
.hero-button:hover { background: rgba(255,255,255,.1) !important; }
.catalog-alert { border-radius: 12px; }
.wb-loading { display: flex; justify-content: center; align-items: center; gap: 9px; min-height: 320px; color: #6f819d; font-size: 13px; }
.big-spinner { width: 16px; height: 16px; border-radius: 50%; border: 2px solid #c9d4e6; border-top-color: #3157d5; animation: spin .8s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
.wb-grid { display: grid; grid-template-columns: 236px minmax(0, 1fr) clamp(360px, 31vw, 472px); gap: 14px; align-items: start; }
.pack-rail { position: sticky; top: 84px; display: flex; flex-direction: column; gap: 10px; align-self: start; }
.rail-head { display: flex; align-items: center; justify-content: space-between; padding: 2px 3px 0; color: #354967; font-size: 11px; font-weight: 760; letter-spacing: .08em; text-transform: uppercase; }
.rail-head em { font-style: normal; display: inline-grid; place-items: center; min-width: 18px; height: 17px; border-radius: 999px; background: #e8eef9; color: #5b6f91; font-size: 9px; letter-spacing: 0; }
.rail-sub { margin: 0; padding: 0 3px; color: #8091a9; font-size: 10px; line-height: 1.55; }
.pack-list { display: flex; flex-direction: column; gap: 8px; }
.pack-card { display: flex; flex-direction: column; gap: 6px; width: 100%; text-align: left; border: 1px solid #dfe6f0; background: #fff; border-radius: 13px; padding: 11px; cursor: pointer; font: inherit; color: inherit; box-shadow: 0 4px 14px rgba(24, 40, 73, .035); transition: border-color .16s, transform .16s, box-shadow .16s; }
.pack-card:hover { border-color: #b4c4e5; transform: translateY(-1px); box-shadow: 0 8px 20px rgba(24, 40, 73, .075); }
.pack-card.active { border-color: #345ad6; background: linear-gradient(150deg, #f2f6ff, #ffffff 70%); box-shadow: 0 0 0 2px rgba(49, 87, 213, .1), 0 8px 22px rgba(33, 64, 146, .1); }
.pack-card-top { display: flex; align-items: center; justify-content: space-between; gap: 6px; }
.pack-id { font-size: 9px; font-family: ui-monospace, Consolas, monospace; color: #8a99af; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.mode-pill { flex: none; padding: 2px 6px; border-radius: 999px; background: #eaf2ff; color: #34569a; font-size: 9px; font-weight: 700; }
.mode-pill.custom { background: #f4edfc; color: #68488a; }
.pack-card strong { font-size: 12px; color: #1c2c4a; }
.pack-card p { margin: 0; color: #8191a8; font-size: 10px; line-height: 1.5; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.pack-card-foot { display: flex; align-items: center; flex-wrap: wrap; gap: 5px; padding-top: 6px; border-top: 1px dashed #e7edf5; color: #8898ae; font-size: 9px; }
.modified-mark { margin-left: auto; color: #9b6415; font-weight: 650; }
.rail-foot { display: flex; gap: 8px; align-items: center; border: 1px dashed #d4deeb; border-radius: 11px; padding: 9px; margin-top: 2px; }
.foot-mark { display: grid; place-items: center; flex: none; width: 23px; height: 23px; border-radius: 7px; background: #1e3056; color: #fff; font-size: 10px; font-weight: 760; }
.rail-foot div { display: flex; flex-direction: column; gap: 1px; min-width: 0; }
.rail-foot strong { font-size: 10px; color: #4d607f; }
.rail-foot span:not(.foot-mark) { font-size: 8px; color: #95a2b5; word-break: break-word; }
.pack-main { min-width: 0; }
.main-loading { display: grid; place-items: center; min-height: 300px; border: 1px dashed #d6e0ed; border-radius: 16px; color: #8493a9; font-size: 12px; }
.inspector { min-width: 0; }
.inspector-card { position: sticky; top: 84px; display: flex; flex-direction: column; max-height: calc(100vh - 205px); min-height: 0; overflow: hidden; border: 1px solid #dfe6f0; background: #fff; border-radius: 16px; padding: 11px; box-shadow: 0 12px 34px rgba(22, 38, 70, .07); }
.inspector-bar { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 9px; }
.compile-state { display: inline-flex; align-items: center; gap: 6px; font-size: 10px; font-weight: 650; color: #6f819b; }
.state-dot { width: 6px; height: 6px; border-radius: 50%; background: #a6b3c6; }
.compile-state.ok { color: #13715a; }
.compile-state.ok .state-dot { background: #10a57a; box-shadow: 0 0 0 3px rgba(16,165,122,.12); }
.compile-state.failed { color: #a2362b; }
.compile-state.failed .state-dot { background: #d04738; box-shadow: 0 0 0 3px rgba(208,71,56,.12); }
.compile-state.pending { color: #6a5aa5; }
.compile-state.pending .state-dot { background: #7d69bf; }
.inspector-card :deep(.n-tabs) { --n-tab-border-radius: 8px; display: flex; flex-direction: column; flex: 1; min-height: 0; }
.inspector-card :deep(.n-tabs-nav) { margin-bottom: 4px; }
.inspector-card :deep(.n-tabs-pane-wrapper) { flex: 1; min-height: 0; overflow-y: auto; overflow-x: hidden; padding-right: 2px; }
.inspector-card :deep(.n-tab-pane) { padding-top: 11px; }
.apply-bar { flex: none; margin-top: 13px; padding-top: 11px; border-top: 1px solid #e7edf5; display: flex; flex-direction: column; gap: 7px; }
.apply-meta { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.next-version { color: #536a8e; font-size: 10px; font-weight: 650; }
.agent-id { color: #8b9ab0; font-size: 9px; font-family: ui-monospace, Consolas, monospace; }
.agent-link-row { display: flex; justify-content: flex-start; }
.apply-buttons { display: flex; gap: 7px; flex-wrap: wrap; }
.apply-buttons > * { flex: 1; min-width: 126px; }
.apply-buttons :deep(.n-button) { width: 100%; }
.apply-tip { margin: 0; color: #a36b18; font-size: 10px; line-height: 1.4; }
.conflict-alert { border-radius: 10px; font-size: 11px; line-height: 1.55; }
.conflict-title { font-weight: 700; margin-bottom: 4px; }
.conflict-reason { color: #7a5a1c; }
.conflict-check { margin-top: 6px; }
@media (max-width: 1260px) {
  .wb-grid { grid-template-columns: 216px minmax(0, 1fr); }
  .inspector { grid-column: 1 / -1; }
  .inspector-card { position: static; max-height: none; overflow: visible; }
  .inspector-card :deep(.n-tabs-pane-wrapper) { max-height: none; overflow: visible; }
}
@media (max-width: 820px) {
  .wb-grid { grid-template-columns: 1fr; }
  .pack-rail { position: static; }
  .pack-list { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); }
  .rail-foot { display: none; }
  .wb-hero { align-items: flex-start; flex-direction: column; }
  .hero-actions { justify-content: flex-start; }
}
</style>
