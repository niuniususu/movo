<template>
  <div class="base-agents-page">
    <header class="library-hero">
      <div class="hero-copy">
        <div class="hero-eyebrow">BASE AGENT LIBRARY</div>
        <h1>基础 Agent 库</h1>
        <p>维护可复用的生产职能 Agent：默认工具、标准 UI 块、职责与系统指令。内置项也可以编辑、复制和删除。</p>
      </div>
      <div class="hero-actions">
        <n-button secondary size="small" @click="goBack">{{ t('baseAgents.backToPacks') }}</n-button>
        <n-button secondary size="small" :loading="loading" @click="refresh">{{ t('baseAgents.refresh') }}</n-button>
        <n-button type="primary" size="small" @click="newAgent">＋ {{ t('baseAgents.new') }}</n-button>
      </div>
    </header>

    <n-alert v-if="loadError" type="error" :bordered="false" class="load-alert">{{ loadError }}</n-alert>

    <div class="library-grid" :class="{ 'has-preview': !!draft }">
      <aside class="library-panel">
        <div class="library-toolbar">
          <div class="counters">
            <span class="counter builtin">{{ t('baseAgents.builtinCount', { count: builtinCount }) }}</span>
            <span class="counter custom">{{ t('baseAgents.customCount', { count: customCount }) }}</span>
          </div>
        </div>
        <n-input v-model:value="keyword" clearable size="small" :placeholder="t('baseAgents.searchPlaceholder')" />
        <div class="agent-list">
          <button
            v-for="row in filteredRows"
            :key="row.id"
            type="button"
            class="agent-row"
            :class="{ active: !isNew && selectedId === row.id }"
            @click="selectRow(row)"
          >
            <span class="agent-glyph" :class="row.source">{{ (row.name || row.id || 'A').slice(0, 1) }}</span>
            <span class="agent-row-copy">
              <span class="agent-row-top">
                <strong>{{ row.name }}</strong>
                <em :class="['source-chip', row.source]">{{ row.source === 'builtin' ? t('baseAgents.source.builtin') : t('baseAgents.source.custom') }}</em>
              </span>
              <span class="agent-row-id">{{ row.id }} · v{{ row.version }}</span>
              <span class="agent-row-use" v-if="row.usage">
                {{ usageSummary(row.usage) }}
              </span>
            </span>
          </button>
          <div v-if="!loading && !filteredRows.length" class="list-empty">{{ t('baseAgents.listEmpty') }}</div>
          <div v-if="loading && !rows.length" class="list-empty">{{ t('status.loading') }}</div>
        </div>
        <p class="library-note">{{ t('baseAgents.libNote') }}</p>
      </aside>

      <main class="editor-column">
        <n-spin :show="loading">
          <div v-if="draft" class="agent-editor">
            <div class="editor-head">
              <div class="editor-identity">
                <span class="agent-glyph big" :class="draft.source">{{ (draft.name || draft.id || 'A').slice(0, 1) }}</span>
                <div>
                  <div class="editor-name-line">
                    <h2>{{ draft.name || draft.id }}</h2>
                    <span v-if="dirty" class="dirty-pill">{{ t('baseAgents.editor.unsaved') }}</span>
                  </div>
                  <div class="editor-meta">
                    <span class="source-chip" :class="draft.source">{{ draft.source === 'builtin' ? t('baseAgents.source.builtin') : t('baseAgents.source.custom') }}</span>
                    <code>{{ draft.id }}</code>
                    <span>v{{ draft.version }}</span>
                    <span v-if="draft.revision">{{ t('baseAgents.editor.revision', { revision: draft.revision }) }}</span>
                  </div>
                </div>
              </div>
              <div class="editor-actions">
                <n-button size="small" secondary :disabled="isNew || dirty || duplicateBusy" @click="openDuplicate">{{ t('baseAgents.actions.duplicate') }}</n-button>
                <n-popconfirm
                  v-if="!isNew"
                  :positive-text="t('baseAgents.actions.delete')"
                  :negative-text="t('businessPacks.cancel')"
                  @positive-click="deleteCurrent"
                >
                  <template #trigger>
                    <n-button size="small" type="error" secondary :loading="deleting" :disabled="saving">{{ t('baseAgents.actions.delete') }}</n-button>
                  </template>
                  <div class="confirm-copy">{{ t('baseAgents.actions.deleteConfirm', { name: draft.name }) }}</div>
                  <div v-if="hasUsage" class="confirm-usage">{{ usageDetail }}</div>
                </n-popconfirm>
                <n-button size="small" type="primary" :loading="saving" :disabled="!dirty" @click="saveAgent">{{ t('baseAgents.actions.save') }}</n-button>
              </div>
            </div>

            <div v-if="!isNew && draft.usage" class="usage-banner" :class="{ used: hasUsage }">
              <span class="usage-title">{{ t('baseAgents.usage.title') }}</span>
              <span v-if="draft.usage.packs.length">{{ t('baseAgents.usage.packs', { count: draft.usage.packs.length }) }} <code>{{ draft.usage.packs.join(', ') }}</code></span>
              <span v-if="draft.usage.agents.length">{{ t('baseAgents.usage.agents', { count: draft.usage.agents.length }) }}</span>
              <span v-if="!hasUsage">{{ t('baseAgents.usage.none') }}</span>
            </div>

            <section class="editor-section">
              <div class="section-heading"><span class="section-index">01</span><h3>{{ t('baseAgents.editor.identity') }}</h3></div>
              <div class="form-grid two">
                <label class="field">
                  <span class="field-label">{{ t('baseAgents.editor.id') }}</span>
                  <n-input v-model:value="draft.id" :disabled="!isNew" placeholder="custom-agent" />
                  <span class="field-hint">{{ t('baseAgents.editor.idHint') }}</span>
                </label>
                <label class="field">
                  <span class="field-label">{{ t('baseAgents.editor.name') }}</span>
                  <n-input v-model:value="draft.name" :placeholder="t('baseAgents.editor.name')" />
                </label>
                <label class="field">
                  <span class="field-label">{{ t('baseAgents.editor.version') }}</span>
                  <n-input v-model:value="draft.version" placeholder="1.0.0" />
                </label>
                <label class="field">
                  <span class="field-label">{{ t('baseAgents.editor.description') }}</span>
                  <n-input v-model:value="draft.description" :placeholder="t('baseAgents.editor.description')" />
                </label>
                <label class="field span-2">
                  <span class="field-label">{{ t('baseAgents.editor.responsibility') }}</span>
                  <n-input v-model:value="draft.responsibility" type="textarea" :autosize="{ minRows: 2, maxRows: 4 }" />
                </label>
              </div>
            </section>

            <section class="editor-section">
              <div class="section-heading"><span class="section-index">02</span><h3>{{ t('baseAgents.editor.tools') }} / {{ t('baseAgents.editor.uiBlocks') }}</h3></div>
              <div class="form-grid two">
                <label class="field">
                  <span class="field-label">{{ t('baseAgents.editor.tools') }}</span>
                  <n-select
                    v-model:value="draft.tools"
                    :options="toolOptions"
                    multiple filterable tag clearable :max-tag-count="4"
                    :placeholder="t('baseAgents.editor.toolsPlaceholder')"
                  />
                </label>
                <label class="field">
                  <span class="field-label">{{ t('baseAgents.editor.uiBlocks') }}</span>
                  <n-select
                    v-model:value="draft.uiBlocks"
                    :options="blockOptions"
                    multiple filterable clearable :max-tag-count="4"
                    :placeholder="t('baseAgents.editor.uiBlocksPlaceholder')"
                  />
                </label>
                <label class="field span-2">
                  <span class="field-label">{{ t('baseAgents.editor.capabilities') }}</span>
                  <n-select
                    v-model:value="draft.capabilities"
                    :options="capabilityOptions"
                    multiple filterable tag clearable :max-tag-count="5"
                    :placeholder="t('baseAgents.editor.capabilitiesPlaceholder')"
                  />
                </label>
              </div>
              <p class="section-note">{{ t('baseAgents.editor.capabilitiesNote') }}</p>
            </section>

            <section class="editor-section">
              <div class="section-heading"><span class="section-index">03</span><h3>{{ t('baseAgents.editor.instructions') }}</h3></div>
              <n-input
                v-model:value="draft.instructions"
                type="textarea"
                :autosize="{ minRows: 7, maxRows: 15 }"
                :placeholder="t('baseAgents.editor.instructionsPlaceholder')"
              />
            </section>

            <n-collapse class="advanced-collapse">
              <n-collapse-item :title="t('baseAgents.editor.contracts')" name="contracts">
                <p class="section-note">{{ t('baseAgents.editor.contractsHint') }}</p>
                <div class="form-grid two">
                  <label class="field">
                    <span class="field-label">{{ t('baseAgents.editor.inputContract') }}</span>
                    <n-input v-model:value="inputContractJson" type="textarea" :autosize="{ minRows: 7, maxRows: 16 }" class="code-input" />
                  </label>
                  <label class="field">
                    <span class="field-label">{{ t('baseAgents.editor.outputContract') }}</span>
                    <n-input v-model:value="outputContractJson" type="textarea" :autosize="{ minRows: 7, maxRows: 16 }" class="code-input" />
                  </label>
                </div>
              </n-collapse-item>
            </n-collapse>

            <footer class="editor-foot">
              <div class="foot-meta">
                <span v-if="draft.contentDigest">{{ t('baseAgents.editor.digest') }}: <code>{{ draft.contentDigest }}</code></span>
                <span v-if="draft.updatedAt">{{ t('baseAgents.editor.updatedAt') }}: {{ formatTime(draft.updatedAt) }}</span>
              </div>
              <div class="foot-actions">
                <n-button secondary :disabled="!dirty || saving" @click="resetDraft">{{ t('businessPacks.cancel') }}</n-button>
                <n-button type="primary" :loading="saving" :disabled="!dirty" @click="saveAgent">{{ t('baseAgents.actions.save') }}</n-button>
              </div>
            </footer>
          </div>
          <div v-else class="editor-empty">
            <div class="empty-mark">A</div>
            <strong>{{ t('baseAgents.editor.selectTitle') }}</strong>
            <p>{{ t('baseAgents.editor.selectHint') }}</p>
          </div>
        </n-spin>
      </main>
      <ConfigPreviewPanel
        v-if="draft"
        class="library-preview"
        :tools="draft.tools || []"
        :blocks="draft.uiBlocks || []"
        :capabilities="draft.capabilities || []"
        :title="draft.name || draft.id"
        :subtitle="t('configPreview.subtitle.agent')"
      />
    </div>

    <n-modal
      :show="duplicateVisible"
      preset="dialog"
      :title="t('baseAgents.actions.duplicateTitle')"
      :positive-text="t('baseAgents.actions.duplicateSubmit')"
      :negative-text="t('businessPacks.cancel')"
      :positive-button-props="{ loading: duplicateBusy }"
      :mask-closable="!duplicateBusy"
      @positive-click="submitDuplicate"
      @update:show="handleDuplicateVisible"
    >
      <div class="duplicate-form">
        <label class="field">
          <span class="field-label">{{ t('baseAgents.actions.duplicateId') }}</span>
          <n-input v-model:value="duplicateNewId" placeholder="trade-custom" />
        </label>
        <label class="field">
          <span class="field-label">{{ t('baseAgents.actions.duplicateName') }}</span>
          <n-input v-model:value="duplicateName" />
        </label>
        <div v-if="duplicateError" class="duplicate-error">{{ duplicateError }}</div>
      </div>
    </n-modal>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { useRouter } from 'vue-router';
import {
  NAlert, NButton, NCollapse, NCollapseItem, NInput, NModal, NPopconfirm, NSelect, NSpin, useMessage,
} from 'naive-ui';
import { t, useLocale } from '@/composables/i18n';
import ConfigPreviewPanel from './ConfigPreviewPanel.vue';
import {
  EXTRA_TOOL_NAMES, blockDisplayName, capabilityDisplayName, toolDisplayName,
} from './configGuides';
import {
  createBaseAgent,
  deleteBaseAgent,
  duplicateBaseAgent,
  fetchBaseAgents,
  fetchBusinessPackCatalog,
  updateBaseAgent,
  type BaseAgentContract,
} from '@/api/business-packs';

const router = useRouter();
const message = useMessage();
const { locale } = useLocale();

const loading = ref(true);
const loadError = ref('');
const rows = ref<BaseAgentContract[]>([]);
const builtinCount = ref(0);
const customCount = ref(0);
const keyword = ref('');
const standardBlocks = ref<string[]>([]);

const selectedId = ref('');
const draft = ref<BaseAgentContract | null>(null);
const isNew = ref(false);
const baseline = ref('');
const inputContractJson = ref('{}');
const outputContractJson = ref('{}');
const saving = ref(false);
const deleting = ref(false);

const duplicateVisible = ref(false);
const duplicateNewId = ref('');
const duplicateName = ref('');
const duplicateBusy = ref(false);
const duplicateError = ref('');

const EXTRA_TOOLS = EXTRA_TOOL_NAMES;
const SPEC_FIELDS: Array<keyof BaseAgentContract> = [
  'id', 'name', 'version', 'description', 'responsibility', 'tools', 'capabilities',
  'uiBlocks', 'inputContract', 'outputContract', 'instructions',
];

const filteredRows = computed(() => {
  const query = keyword.value.trim().toLowerCase();
  if (!query) return rows.value;
  return rows.value.filter((row) => [row.id, row.name, row.responsibility, row.description]
    .some((value) => String(value || '').toLowerCase().includes(query)));
});

const toolOptions = computed(() => {
  const names = new Set<string>(EXTRA_TOOLS);
  for (const row of rows.value) for (const tool of row.tools || []) names.add(tool);
  for (const tool of draft.value?.tools || []) names.add(tool);
  return [...names].sort().map((name) => {
    const title = toolDisplayName(name, [], locale.value);
    return { label: title === name ? name : `${title} · ${name}`, value: name };
  });
});

const blockOptions = computed(() => [...new Set([...standardBlocks.value, ...(draft.value?.uiBlocks || [])])]
  .sort().map((name) => {
    const title = blockDisplayName(name);
    return { label: title === name ? name : `${title} · ${name}`, value: name };
  }));

const capabilityOptions = computed(() => {
  const names = new Set<string>();
  for (const row of rows.value) for (const cap of row.capabilities || []) names.add(cap);
  for (const cap of draft.value?.capabilities || []) names.add(cap);
  return [...names].sort().map((name) => {
    const title = capabilityDisplayName(name, locale.value);
    return { label: title === name ? name : `${title} · ${name}`, value: name };
  });
});

const dirty = computed(() => {
  if (!draft.value) return false;
  if (isNew.value) return true;
  return snapshot(draft.value) !== baseline.value;
});

const hasUsage = computed(() => {
  const usage = draft.value?.usage;
  return Boolean(usage && ((usage.packs || []).length || (usage.agents || []).length));
});
const usageDetail = computed(() => {
  const usage = draft.value?.usage;
  if (!usage) return '';
  return t('baseAgents.actions.deleteAffected', {
    count: (usage.packs || []).length, agents: (usage.agents || []).length,
  });
});

function specPayload(record: BaseAgentContract): Record<string, any> {
  const payload: Record<string, any> = {};
  for (const field of SPEC_FIELDS) payload[field] = record[field];
  return payload;
}

function snapshot(record: BaseAgentContract): string {
  try { return JSON.stringify(specPayload(record)); } catch { return ''; }
}

function errorText(error: any): string {
  const detail = error?.response?.data?.detail;
  if (typeof detail === 'string' && detail) return detail;
  if (Array.isArray(detail)) return detail.map((item: any) => item?.msg || JSON.stringify(item)).join('; ');
  if (detail && typeof detail === 'object') return detail.message || JSON.stringify(detail);
  return error?.message || String(error);
}

function formatTime(value: string): string {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString(undefined, { year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });
}

function usageSummary(usage?: { packs: string[]; agents: string[] }): string {
  if (!usage) return '';
  const parts: string[] = [];
  if (usage.packs?.length) parts.push(t('baseAgents.usage.packs', { count: usage.packs.length }));
  if (usage.agents?.length) parts.push(t('baseAgents.usage.agents', { count: usage.agents.length }));
  return parts.join(' · ') || t('baseAgents.usage.none');
}

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

function applyDraft(record: BaseAgentContract, fresh = false): void {
  const next = clone(record);
  draft.value = next;
  isNew.value = fresh;
  selectedId.value = fresh ? '' : next.id;
  baseline.value = fresh ? '' : snapshot(next);
  inputContractJson.value = JSON.stringify(next.inputContract || {}, null, 2);
  outputContractJson.value = JSON.stringify(next.outputContract || {}, null, 2);
}

async function reloadRows(preferId?: string): Promise<void> {
  const result = await fetchBaseAgents();
  rows.value = result.baseAgents || [];
  builtinCount.value = result.builtinCount || 0;
  customCount.value = result.customCount || 0;
  const targetId = preferId || selectedId.value;
  const target = rows.value.find((row) => row.id === targetId);
  if (target) applyDraft(target);
  else if (isNew.value && draft.value) {
    // Keep the unsaved new draft untouched while background list refreshes.
  } else if (selectedId.value && !rows.value.some((row) => row.id === selectedId.value)) {
    if (rows.value.length) applyDraft(rows.value[0]);
    else { draft.value = null; selectedId.value = ''; }
  }
}

async function refresh(): Promise<void> {
  loading.value = true;
  loadError.value = '';
  try {
    const [catalog] = await Promise.all([fetchBusinessPackCatalog(), reloadRows()]);
    standardBlocks.value = catalog.standardBlocks || [];
    if (!draft.value && rows.value.length) applyDraft(rows.value[0]);
  } catch (error: any) {
    loadError.value = t('baseAgents.msg.loadFailed') + ': ' + errorText(error);
  } finally {
    loading.value = false;
  }
}

function selectRow(row: BaseAgentContract): void {
  if (!isNew.value && selectedId.value === row.id) return;
  if (dirty.value && !window.confirm(t('baseAgents.actions.discard'))) return;
  applyDraft(row);
}

function resetDraft(): void {
  const current = rows.value.find((row) => row.id === selectedId.value);
  if (current) applyDraft(current);
}

function newAgent(): void {
  if (dirty.value && !window.confirm(t('baseAgents.actions.discard'))) return;
  const ids = new Set(rows.value.map((row) => row.id));
  let n = 1;
  while (ids.has('custom-agent-' + n)) n += 1;
  const now = new Date().toISOString();
  applyDraft({
    id: 'custom-agent-' + n,
    name: t('baseAgents.editor.newDescription'),
    version: '1.0.0',
    description: t('baseAgents.editor.newDescription'),
    responsibility: t('baseAgents.editor.newResponsibility'),
    tools: ['ui_block'],
    capabilities: ['ui.block@v1'],
    uiBlocks: ['task', 'config-drawer', 'markdown'],
    inputContract: { type: 'object', properties: {}, required: [] },
    outputContract: { type: 'object', properties: {}, required: [] },
    instructions: t('baseAgents.editor.newInstructions'),
    source: 'custom', builtin: false, revision: 0, createdAt: now, updatedAt: now,
  }, true);
  baseline.value = '';
  inputContractJson.value = JSON.stringify(draft.value?.inputContract || {}, null, 2);
  outputContractJson.value = JSON.stringify(draft.value?.outputContract || {}, null, 2);
}

function parseContract(text: string): Record<string, any> | null {
  try {
    const value = JSON.parse(text || '{}');
    if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('object required');
    return value;
  } catch {
    message.warning(t('baseAgents.msg.validationJson'));
    return null;
  }
}

async function saveAgent(): Promise<void> {
  const current = draft.value;
  if (!current || saving.value) return;
  if (!/^[a-z][a-z0-9-]{1,47}$/.test(current.id || '')) { message.warning(t('baseAgents.msg.validationId')); return; }
  if (!/^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z.-]+)?$/.test(current.version || '')) {
    message.warning(t('baseAgents.msg.validationVersion')); return;
  }
  if (![current.name, current.description, current.responsibility, current.instructions].every((value) => String(value || '').trim())) {
    message.warning(t('baseAgents.msg.validationRequired')); return;
  }
  const inputContract = parseContract(inputContractJson.value);
  if (!inputContract) return;
  const outputContract = parseContract(outputContractJson.value);
  if (!outputContract) return;
  const payload: BaseAgentContract = { ...clone(specPayload(current)), inputContract, outputContract } as BaseAgentContract;
  const wasNew = isNew.value;
  saving.value = true;
  try {
    const saved = wasNew ? await createBaseAgent(payload) : await updateBaseAgent(current.id, payload);
    await reloadRows(saved.id);
    applyDraft(rows.value.find((row) => row.id === saved.id) || saved);
    message.success(wasNew ? t('baseAgents.actions.created') : t('baseAgents.actions.saved', { version: saved.version }));
  } catch (error: any) {
    message.error(t('baseAgents.msg.actionFailed', { reason: errorText(error) }));
  } finally {
    saving.value = false;
  }
}

function openDuplicate(): void {
  if (!draft.value || isNew.value || dirty.value) return;
  duplicateNewId.value = (draft.value.id + '-copy').slice(0, 48);
  duplicateName.value = draft.value.name + ' 副本';
  duplicateError.value = '';
  duplicateVisible.value = true;
}

function handleDuplicateVisible(value: boolean): void {
  if (!duplicateBusy.value) duplicateVisible.value = value;
}

async function submitDuplicate(): Promise<void> {
  if (!draft.value || duplicateBusy.value) return;
  if (!/^[a-z][a-z0-9-]{1,47}$/.test(duplicateNewId.value)) {
    duplicateError.value = t('baseAgents.msg.validationId'); return;
  }
  duplicateBusy.value = true;
  duplicateError.value = '';
  try {
    const saved = await duplicateBaseAgent(draft.value.id, duplicateNewId.value, duplicateName.value);
    duplicateVisible.value = false;
    await reloadRows(saved.id);
    applyDraft(rows.value.find((row) => row.id === saved.id) || saved);
    message.success(t('baseAgents.actions.duplicateDone', { id: saved.id }));
  } catch (error: any) {
    duplicateError.value = errorText(error);
  } finally {
    duplicateBusy.value = false;
  }
}

async function deleteCurrent(): Promise<void> {
  const current = draft.value;
  if (!current || deleting.value) return;
  if (isNew.value) {
    if (rows.value.length) applyDraft(rows.value[0]);
    else { draft.value = null; selectedId.value = ''; }
    return;
  }
  deleting.value = true;
  try {
    const result = await deleteBaseAgent(current.id);
    message.success(t('baseAgents.actions.deleteDone'));
    if ((result.affectedPacks || []).length || (result.affectedAgentKeys || []).length) {
      message.warning(t('baseAgents.actions.deleteAffected', {
        count: (result.affectedPacks || []).length, agents: (result.affectedAgentKeys || []).length,
      }));
    }
    selectedId.value = '';
    draft.value = null;
    await reloadRows();
    if (!draft.value && rows.value.length) applyDraft(rows.value[0]);
  } catch (error: any) {
    message.error(t('baseAgents.msg.actionFailed', { reason: errorText(error) }));
  } finally {
    deleting.value = false;
  }
}

function goBack(): void {
  void router.push({ name: 'BusinessPacks' });
}

onMounted(refresh);
</script>

<style scoped>
.base-agents-page { --ink: #17243e; --muted: #6c7e9a; display: flex; flex-direction: column; gap: 14px; max-width: 1700px; margin: 0 auto; padding: 2px 2px 36px; }
.library-hero { display: flex; align-items: center; justify-content: space-between; gap: 18px; border-radius: 18px; padding: 18px 22px; color: #fff; background: radial-gradient(720px 250px at 88% -20%, rgba(110, 151, 255, .45), transparent 62%), linear-gradient(120deg, #17223e, #23365e); box-shadow: 0 14px 38px rgba(22, 35, 66, .16); }
.hero-eyebrow { font-size: 9px; letter-spacing: .22em; font-weight: 760; color: #a9bcf0; margin-bottom: 4px; }
.hero-copy h1 { margin: 0; font-size: 22px; letter-spacing: -.01em; }
.hero-copy p { margin: 5px 0 0; font-size: 12px; line-height: 1.55; color: #c3d0ec; max-width: 850px; }
.hero-actions { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 7px; }
.hero-actions :deep(.n-button) { background: rgba(255,255,255,.1) !important; color: #eef5ff !important; border: 1px solid rgba(255,255,255,.24) !important; }
.hero-actions :deep(.n-button:hover) { background: rgba(255,255,255,.18) !important; }
.hero-actions :deep(.n-button--primary-type) { background: #5f7dff !important; border-color: #5f7dff !important; color: #fff !important; }
.load-alert { border-radius: 11px; }
.library-grid { display: grid; grid-template-columns: 290px minmax(0, 1fr); gap: 14px; align-items: start; }
.library-grid.has-preview { grid-template-columns: 260px minmax(0, 1fr) 340px; }
.library-preview { min-width: 0; }
.library-panel { position: sticky; top: 84px; display: flex; flex-direction: column; gap: 9px; border: 1px solid #dfe6f0; background: #fff; border-radius: 15px; padding: 11px; box-shadow: 0 8px 26px rgba(24, 40, 73, .05); max-height: calc(100vh - 115px); }
.library-toolbar { display: flex; align-items: center; justify-content: space-between; }
.counters { display: flex; gap: 5px; flex-wrap: wrap; }
.counter { font-size: 9px; padding: 3px 7px; border-radius: 999px; font-weight: 700; }
.counter.builtin { background: #eaf2ff; color: #34569a; }
.counter.custom { background: #f2ecfa; color: #68488a; }
.agent-list { display: flex; flex-direction: column; gap: 5px; overflow: auto; padding-right: 2px; flex: 1; min-height: 120px; }
.agent-row { display: flex; align-items: flex-start; gap: 8px; width: 100%; border: 1px solid transparent; background: transparent; border-radius: 10px; padding: 8px; cursor: pointer; text-align: left; font: inherit; color: inherit; }
.agent-row:hover { background: #f5f8fd; }
.agent-row.active { background: #eef4ff; border-color: #b9cbef; box-shadow: 0 0 0 2px rgba(49,87,213,.07); }
.agent-glyph { flex: none; display: grid; place-items: center; width: 27px; height: 27px; border-radius: 8px; background: #22355d; color: #fff; font-weight: 760; font-size: 12px; }
.agent-glyph.custom { background: #6e4e9d; }
.agent-glyph.big { width: 38px; height: 38px; border-radius: 11px; font-size: 16px; }
.agent-row-copy { min-width: 0; flex: 1; display: flex; flex-direction: column; gap: 2px; }
.agent-row-top { display: flex; align-items: center; justify-content: space-between; gap: 5px; }
.agent-row-top strong { font-size: 12px; color: #1f2f4d; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.source-chip { font-style: normal; font-size: 9px; font-weight: 700; padding: 1px 5px; border-radius: 4px; background: #eaf2ff; color: #34569a; white-space: nowrap; }
.source-chip.custom { background: #f2ecfa; color: #68488a; }
.agent-row-id { font-size: 9px; color: #8a99ae; font-family: ui-monospace, Consolas, monospace; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.agent-row-use { font-size: 9px; color: #9a7b4e; line-height: 1.35; }
.list-empty { padding: 24px 8px; text-align: center; font-size: 11px; color: #8a99ae; }
.library-note { margin: 0; padding: 8px 4px 0; border-top: 1px dashed #e5ebf3; font-size: 10px; line-height: 1.5; color: #8594aa; }
.editor-column { min-width: 0; }
.agent-editor { border: 1px solid #dfe6f0; border-radius: 15px; background: #fff; box-shadow: 0 10px 30px rgba(24, 40, 73, .05); overflow: hidden; }
.editor-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 14px; padding: 14px 16px; border-bottom: 1px solid #e8edf4; background: linear-gradient(140deg, #f8fbff, #fff); }
.editor-identity { display: flex; align-items: center; gap: 10px; min-width: 0; }
.editor-name-line { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }
.editor-name-line h2 { margin: 0; font-size: 17px; color: #1b2b4a; }
.dirty-pill { font-size: 9px; color: #9b6415; background: #fff1db; border-radius: 999px; padding: 2px 7px; font-weight: 650; }
.editor-meta { display: flex; align-items: center; flex-wrap: wrap; gap: 5px; margin-top: 4px; font-size: 9px; color: #8a99ae; }
.editor-meta code { font-size: 9px; color: #627593; font-family: ui-monospace, Consolas, monospace; }
.editor-actions { display: flex; align-items: center; flex-wrap: wrap; justify-content: flex-end; gap: 6px; }
.usage-banner { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 12px; padding: 8px 16px; font-size: 10px; color: #667993; background: #f8fafd; border-bottom: 1px solid #edf1f6; }
.usage-banner.used { color: #8b5d18; background: #fffaf2; }
.usage-title { font-weight: 700; letter-spacing: .06em; text-transform: uppercase; font-size: 9px; }
.usage-banner code { font-family: ui-monospace, Consolas, monospace; font-size: 9px; }
.editor-section { padding: 14px 16px; border-bottom: 1px solid #edf1f6; }
.section-heading { display: flex; align-items: center; gap: 7px; margin-bottom: 10px; }
.section-index { display: inline-grid; place-items: center; width: 21px; height: 18px; border-radius: 5px; background: #eef3fb; color: #607698; font-size: 9px; font-weight: 760; font-family: ui-monospace, Consolas, monospace; }
.section-heading h3 { margin: 0; color: #2a3c5c; font-size: 13px; font-weight: 720; }
.form-grid { display: grid; gap: 10px 12px; }
.form-grid.two { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.span-2 { grid-column: span 2; }
.field { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.field-label { font-size: 10px; color: #586b89; font-weight: 700; }
.field-hint { font-size: 9px; color: #92a0b4; line-height: 1.4; }
.section-note { margin: 9px 0 0; font-size: 10px; line-height: 1.5; color: #8594aa; }
.advanced-collapse { padding: 2px 16px 4px; }
.advanced-collapse :deep(.n-collapse-item__header) { padding: 10px 0; font-size: 12px; }
.code-input :deep(textarea) { font-family: ui-monospace, 'SFMono-Regular', Consolas, monospace; font-size: 11px; }
.editor-foot { display: flex; justify-content: space-between; align-items: center; gap: 12px; padding: 11px 16px; background: #fbfcfe; }
.foot-meta { display: flex; flex-wrap: wrap; gap: 5px 14px; font-size: 9px; color: #8b9ab0; }
.foot-meta code { font-family: ui-monospace, Consolas, monospace; }
.foot-actions { display: flex; gap: 7px; }
.editor-empty { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px; min-height: 300px; border: 1px dashed #d6e0ed; border-radius: 15px; text-align: center; color: #8493a9; font-size: 12px; }
.editor-empty strong { color: #4c607f; }
.editor-empty p { margin: 0; max-width: 340px; line-height: 1.5; }
.empty-mark { display: grid; place-items: center; width: 46px; height: 46px; border-radius: 13px; background: #22355d; color: #fff; font-weight: 800; font-size: 18px; }
.confirm-copy { max-width: 380px; line-height: 1.55; }
.confirm-usage { margin-top: 6px; font-size: 11px; color: #a36b18; line-height: 1.5; }
.duplicate-form { display: flex; flex-direction: column; gap: 10px; }
.duplicate-error { color: #b42318; font-size: 11px; line-height: 1.45; }
@media (max-width: 1380px) and (min-width: 1001px) {
  .library-grid.has-preview { grid-template-columns: 230px minmax(0, 1fr) 310px; gap: 11px; }
}
@media (max-width: 1180px) and (min-width: 1001px) {
  .library-grid.has-preview { grid-template-columns: 230px minmax(0, 1fr); }
  .library-grid.has-preview .library-preview { grid-column: 1 / -1; }
  .library-preview :deep(.config-preview) { position: static; max-height: none; }
}
@media (max-width: 1000px) {
  .library-grid { grid-template-columns: 1fr; }
  .library-grid.has-preview { grid-template-columns: 1fr; }
  .library-grid.has-preview .library-preview { grid-column: auto; }
  .library-panel { position: static; max-height: none; }
  .agent-list { max-height: 300px; }
  .editor-head { flex-direction: column; }
}
@media (max-width: 720px) {
  .form-grid.two { grid-template-columns: 1fr; }
  .span-2 { grid-column: auto; }
  .library-hero { align-items: flex-start; flex-direction: column; }
}
</style>
