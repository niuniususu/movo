<template>
  <div class="kl-page">
    <header class="kl-head">
      <div>
        <h1>{{ t('knowledgeLoop.retrieval.title') }}</h1>
        <p>{{ t('knowledgeLoop.retrieval.subtitle') }}</p>
      </div>
      <n-button size="small" secondary :disabled="testing" @click="resetForm">
        <template #icon><n-icon><RefreshOutline /></n-icon></template>
        {{ t('knowledgeLoop.retrieval.reset') }}
      </n-button>
    </header>

    <section class="kl-card">
      <p class="kl-callout">{{ t('knowledgeLoop.retrieval.intro') }}</p>
      <div class="kl-form-grid">
        <label class="kl-field kl-span-all">
          <span class="kl-label">{{ t('knowledgeLoop.retrieval.queryLabel') }}</span>
          <n-input
            v-model:value="query"
            type="textarea"
            :autosize="{ minRows: 3, maxRows: 7 }"
            :maxlength="4000"
            show-count
            :placeholder="t('knowledgeLoop.retrieval.queryPlaceholder')"
            @keydown="onQueryKeydown"
          />
        </label>
        <label class="kl-field">
          <span class="kl-label">{{ t('knowledgeLoop.retrieval.knowledgeBaseLabel') }}</span>
          <n-select
            v-model:value="knowledgeBaseId"
            :options="directoryOptions"
            clearable
            filterable
            :loading="directoriesLoading"
            :placeholder="t('knowledgeLoop.retrieval.knowledgeBaseAll')"
            @update:value="onDirectoryChange"
          />
          <span v-if="directoriesError" class="kl-hint kl-hint-error">{{ directoriesError }}</span>
        </label>
        <label class="kl-field kl-field-narrow">
          <span class="kl-label">{{ t('knowledgeLoop.retrieval.topNLabel') }}</span>
          <n-input-number v-model:value="topN" :min="1" :max="20" :precision="0" style="width: 100%" />
        </label>
        <label class="kl-field kl-span-all">
          <span class="kl-label">{{ t('knowledgeLoop.retrieval.documentsLabel') }}</span>
          <n-select
            v-model:value="documentIds"
            :options="documentOptions"
            multiple
            filterable
            remote
            clearable
            :loading="documentsLoading"
            :placeholder="t('knowledgeLoop.retrieval.documentsPlaceholder')"
            @search="onDocumentSearch"
            @update:value="onDocumentsChange"
          />
          <span v-if="documentsError" class="kl-hint kl-hint-error">{{ documentsError }}</span>
          <span v-else class="kl-hint">{{ t('knowledgeLoop.retrieval.documentsHint', { count: loadedDocumentCount }) }}</span>
        </label>
      </div>
      <div class="kl-form-actions">
        <n-button type="primary" :loading="testing" :disabled="!query.trim()" @click="submit">
          <template #icon><n-icon><SearchOutline /></n-icon></template>
          {{ testing ? t('knowledgeLoop.retrieval.submitting') : t('knowledgeLoop.retrieval.submit') }}
        </n-button>
        <span class="kl-hint">{{ t('knowledgeLoop.retrieval.submitHint') }}</span>
      </div>
      <n-alert v-if="errorText" type="error" class="kl-alert" :title="errorText" />
    </section>

    <section v-if="testing" class="kl-card kl-loading">
      <n-spin size="medium" />
      <span>{{ t('knowledgeLoop.retrieval.submitting') }}</span>
    </section>

    <section v-if="result && !testing" class="kl-card">
      <header class="kl-result-head">
        <div>
          <h2>{{ t('knowledgeLoop.retrieval.resultTitle') }}</h2>
          <p class="kl-result-meta">
            {{ t('knowledgeLoop.retrieval.resultMeta', {
              mode: modeLabel(result.retrievalMode),
              total: result.total,
              duration: result.durationMs,
              upstream: result.upstreamTotal,
            }) }}
          </p>
        </div>
        <n-tag size="small" :type="result.total ? 'success' : 'warning'" :bordered="false">
          {{ result.total ? t('knowledgeLoop.retrieval.hitsTag') : t('knowledgeLoop.retrieval.noHitsTag') }}
        </n-tag>
      </header>
      <div class="kl-scope-line">
        <span>{{ t('knowledgeLoop.retrieval.scopeKnowledgeBase', { value: scopeDirectoryLabel }) }}</span>
        <span>{{ t('knowledgeLoop.retrieval.scopeDocuments', { count: result.scope.documentsInScope }) }}</span>
        <span>{{ t('knowledgeLoop.retrieval.scopeIndexed', { count: result.scope.indexedDocumentsInScope }) }}</span>
        <span v-if="result.scope.documentIds.length">{{ t('knowledgeLoop.retrieval.scopeDocumentsSelected', { count: result.scope.documentIds.length }) }}</span>
      </div>

      <n-alert v-if="!result.total" type="warning" class="kl-alert" :title="t('knowledgeLoop.retrieval.noHitsTitle')">
        <p class="kl-alert-body">{{ noHitText }}</p>
        <p v-if="result.diagnostics.droppedResults" class="kl-alert-body">
          {{ t('knowledgeLoop.retrieval.dropped', { count: result.diagnostics.droppedResults }) }}
        </p>
      </n-alert>

      <div v-else class="kl-hit-list">
        <article v-for="(hit, index) in result.items" :key="`${hit.documentId}:${hit.chunkId}`" class="kl-hit">
          <header class="kl-hit-head">
            <div class="kl-hit-title">
              <span class="kl-rank">{{ index + 1 }}</span>
              <strong>{{ hit.documentName }}</strong>
              <n-tag v-for="channel in hit.channels" :key="channel" size="small" :bordered="false" type="info">
                {{ channelLabel(channel) }}
              </n-tag>
            </div>
            <div class="kl-hit-scores">
              <span>{{ t('knowledgeLoop.retrieval.score') }} <b>{{ formatScore(hit.rankScore) }}</b></span>
              <span v-if="hit.rerankScore !== null">{{ t('knowledgeLoop.retrieval.rerankScore') }} <b>{{ formatScore(hit.rerankScore) }}</b></span>
              <span v-if="hit.fusionScore !== null">{{ t('knowledgeLoop.retrieval.fusionScore') }} <b>{{ formatScore(hit.fusionScore) }}</b></span>
              <span>{{ t('knowledgeLoop.retrieval.vectorScore') }} <b>{{ formatScore(hit.score) }}</b></span>
            </div>
          </header>
          <p class="kl-hit-text">{{ hit.snippet }}</p>
          <footer class="kl-hit-foot">
            <span v-if="hit.titlePath.length">{{ hit.titlePath.join(' / ') }}</span>
            <span v-if="hit.pageNo !== null && hit.pageNo !== ''">{{ t('knowledgeLoop.retrieval.page', { page: hit.pageNo }) }}</span>
            <span>{{ t('knowledgeLoop.retrieval.anchor') }}: {{ anchorSummary(hit) }}</span>
            <span>{{ t('knowledgeLoop.retrieval.chunk') }}: <code class="kl-mono">{{ hit.chunkId }}</code></span>
          </footer>
          <details v-if="hasAnchorDetail(hit)" class="kl-anchor-details">
            <summary>{{ t('knowledgeLoop.retrieval.anchorDetail') }}</summary>
            <pre>{{ prettyAnchor(hit.sourceAnchor) }}</pre>
          </details>
        </article>
      </div>
      <p v-if="result.diagnostics.droppedResults" class="kl-hint kl-warn-note">
        {{ t('knowledgeLoop.retrieval.dropped', { count: result.diagnostics.droppedResults }) }}
      </p>
      <p class="kl-footnote">{{ t('knowledgeLoop.retrieval.disclaimer') }}</p>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue';
import { NAlert, NButton, NIcon, NInput, NInputNumber, NSelect, NSpin, NTag, type SelectOption } from 'naive-ui';
import { RefreshOutline, SearchOutline } from '@vicons/ionicons5';
import { t } from '@/composables/i18n';
import { fetchDirectoryTree, type KnowledgeDirectoryNode } from '@/api/knowledge-directories';
import { fetchKnowledgeDocuments } from '@/api/knowledge-documents';
import {
  runKnowledgeRetrievalTest,
  type KnowledgeRetrievalHit,
  type KnowledgeRetrievalTestResult,
} from '@/api/knowledge-loop';
import { knowledgeLoopErrorText } from './knowledgeLoopError';

const directories = ref<KnowledgeDirectoryNode[]>([]);
const directoriesLoading = ref(false);
const directoriesError = ref('');
const knowledgeBaseId = ref<string | null>(null);
const query = ref('');
const topN = ref<number | null>(8);
const documentIds = ref<string[]>([]);
const documentOptionsLoaded = ref<SelectOption[]>([]);
const documentLabelCache = reactive<Record<string, string>>({});
const loadedDocumentCount = ref(0);
const documentsLoading = ref(false);
const documentsError = ref('');
const testing = ref(false);
const errorText = ref('');
const result = ref<KnowledgeRetrievalTestResult | null>(null);
let documentSearchTimer: number | null = null;
let documentRequest = 0;

function flattenDirectories(nodes: KnowledgeDirectoryNode[], depth = 0, out: SelectOption[] = []): SelectOption[] {
  for (const node of nodes) {
    out.push({ label: `${depth ? '— '.repeat(depth) : ''}${node.name}`, value: node.id });
    flattenDirectories(node.children || [], depth + 1, out);
  }
  return out;
}

const directoryOptions = computed<SelectOption[]>(() => flattenDirectories(directories.value));

const documentOptions = computed<SelectOption[]>(() => {
  const options = [...documentOptionsLoaded.value];
  for (const id of documentIds.value) {
    if (!options.some((option) => option.value === id)) {
      options.push({ label: documentLabelCache[id] || id, value: id });
    }
  }
  return options;
});

const scopeDirectoryLabel = computed(() => {
  const scoped = result.value?.scope.knowledgeBaseId || '';
  if (!scoped) return t('knowledgeLoop.retrieval.scopeAll');
  const label = directoryOptions.value.find((option) => option.value === scoped)?.label;
  return typeof label === 'string' && label ? label : scoped;
});

const noHitText = computed(() => {
  const reason = result.value?.diagnostics.reason || 'unknown';
  const key = `knowledgeLoop.retrieval.reason.${reason}`;
  const label = t(key);
  return label === key ? t('knowledgeLoop.retrieval.reason.unknown') : label;
});

async function loadDirectories() {
  directoriesLoading.value = true;
  directoriesError.value = '';
  try {
    directories.value = (await fetchDirectoryTree()) || [];
  } catch {
    directoriesError.value = t('knowledgeLoop.retrieval.directoryLoadFailed');
  } finally {
    directoriesLoading.value = false;
  }
}

async function loadDocuments(keyword = '') {
  const request = ++documentRequest;
  documentsLoading.value = true;
  documentsError.value = '';
  try {
    const data = await fetchKnowledgeDocuments({
      page: 1,
      pageSize: 50,
      keyword: keyword.trim() || undefined,
      directoryId: knowledgeBaseId.value || undefined,
    });
    if (request !== documentRequest) return;
    loadedDocumentCount.value = Number(data.total ?? data.items.length ?? 0);
    documentOptionsLoaded.value = (data.items || []).map((item) => {
      const label = item.name || item.originalFilename || item.id;
      documentLabelCache[item.id] = label;
      return { label, value: item.id };
    });
  } catch {
    if (request === documentRequest) documentsError.value = t('knowledgeLoop.retrieval.documentsLoadFailed');
  } finally {
    if (request === documentRequest) documentsLoading.value = false;
  }
}

function onDirectoryChange(value: string | null) {
  knowledgeBaseId.value = value || null;
  documentIds.value = [];
  documentOptionsLoaded.value = [];
  void loadDocuments('');
}

function onDocumentSearch(value: string) {
  if (documentSearchTimer !== null) window.clearTimeout(documentSearchTimer);
  documentSearchTimer = window.setTimeout(() => {
    documentSearchTimer = null;
    void loadDocuments(value);
  }, 300);
}

function onDocumentsChange(value: string[] | null) {
  documentIds.value = Array.isArray(value) ? value.filter(Boolean).slice(0, 100) : [];
}

async function submit() {
  if (testing.value) return;
  const text = query.value.trim();
  errorText.value = '';
  if (!text) {
    errorText.value = t('knowledgeLoop.retrieval.queryRequired');
    return;
  }
  testing.value = true;
  try {
    result.value = await runKnowledgeRetrievalTest({
      query: text,
      knowledgeBaseId: knowledgeBaseId.value || '',
      documentIds: documentIds.value.slice(0, 100),
      topN: Math.min(20, Math.max(1, Math.round(Number(topN.value || 8)))),
    });
  } catch (error) {
    errorText.value = knowledgeLoopErrorText(error, 'knowledgeLoop.retrieval.failed');
  } finally {
    testing.value = false;
  }
}

function resetForm() {
  query.value = '';
  knowledgeBaseId.value = null;
  documentIds.value = [];
  topN.value = 8;
  result.value = null;
  errorText.value = '';
  void loadDocuments('');
}

function onQueryKeydown(event: KeyboardEvent) {
  if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
    event.preventDefault();
    void submit();
  }
}

function channelLabel(channel: string): string {
  const key = `knowledgeLoop.retrieval.channel.${channel}`;
  const label = t(key);
  return label === key ? channel : label;
}

function modeLabel(mode: string): string {
  const key = `knowledgeLoop.retrieval.mode.${mode}`;
  const label = t(key);
  return label === key ? mode : label;
}

function formatScore(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  return value.toFixed(4).replace(/0+$/, '').replace(/\.$/, '');
}

function anchorSummary(hit: KnowledgeRetrievalHit): string {
  const anchor = hit.sourceAnchor || {};
  const parts: string[] = [];
  const pageNo = anchor.pageNo ?? hit.pageNo;
  if (pageNo !== null && pageNo !== undefined && pageNo !== '') parts.push(t('knowledgeLoop.retrieval.page', { page: String(pageNo) }));
  const table = anchor.tableContext;
  if (table && typeof table === 'object') {
    const record = table as Record<string, unknown>;
    const tableRef = String(record.tableRef || '').trim();
    if (tableRef) parts.push(tableRef);
    if (record.rowIndex !== null && record.rowIndex !== undefined) parts.push(`#${record.rowIndex}`);
  }
  return parts.join(' · ') || t('knowledgeLoop.retrieval.anchorNone');
}

function hasAnchorDetail(hit: KnowledgeRetrievalHit): boolean {
  return Object.keys(hit.sourceAnchor || {}).length > 0;
}

function prettyAnchor(anchor: Record<string, unknown>): string {
  try {
    return JSON.stringify(anchor, null, 2);
  } catch {
    return '';
  }
}

onMounted(() => {
  void Promise.allSettled([loadDirectories(), loadDocuments('')]);
});

onUnmounted(() => {
  if (documentSearchTimer !== null) window.clearTimeout(documentSearchTimer);
});
</script>

<style scoped>
.kl-page { display: flex; flex-direction: column; gap: 16px; width: 100%; max-width: 1240px; padding: 16px 24px 32px; box-sizing: border-box; }
.kl-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; }
.kl-head h1 { margin: 0; font-size: 20px; line-height: 1.35; font-weight: 700; color: #1c2740; }
.kl-head p { max-width: 880px; margin: 6px 0 0; color: #65748e; font-size: 13px; line-height: 1.65; }
.kl-card { padding: 18px 20px; border: 1px solid #e4e9f3; border-radius: 14px; background: #fff; box-shadow: 0 8px 22px rgba(24, 42, 84, 0.04); }
.kl-callout { margin: 0 0 14px; padding: 9px 12px; border-radius: 9px; background: #f5f8ff; color: #4f6488; font-size: 12px; line-height: 1.6; }
.kl-form-grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) 170px; gap: 14px 16px; align-items: start; }
.kl-span-all { grid-column: 1 / -1; }
.kl-field { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
.kl-label { color: #44516c; font-size: 12px; font-weight: 600; }
.kl-hint { color: #77859d; font-size: 12px; line-height: 1.55; }
.kl-hint-error { color: #c45656; }
.kl-form-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; margin-top: 16px; }
.kl-alert { margin-top: 14px; }
.kl-alert-body { margin: 0 0 4px; font-size: 13px; line-height: 1.6; }
.kl-loading { display: flex; align-items: center; justify-content: center; gap: 12px; min-height: 96px; color: #65748e; font-size: 13px; }
.kl-result-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; }
.kl-result-head h2 { margin: 0; font-size: 16px; font-weight: 700; color: #1c2740; }
.kl-result-meta { margin: 6px 0 0; color: #65748e; font-size: 12.5px; line-height: 1.5; }
.kl-scope-line { display: flex; flex-wrap: wrap; gap: 6px 16px; margin: 12px 0 4px; color: #65748e; font-size: 12px; }
.kl-hit-list { display: flex; flex-direction: column; gap: 12px; margin-top: 12px; }
.kl-hit { display: flex; flex-direction: column; gap: 8px; padding: 14px 16px; border: 1px solid #e9eef7; border-radius: 12px; background: #fbfcff; }
.kl-hit-head { display: flex; align-items: flex-start; justify-content: space-between; flex-wrap: wrap; gap: 8px 16px; }
.kl-hit-title { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; min-width: 0; color: #1c2740; font-size: 13.5px; }
.kl-rank { display: inline-flex; align-items: center; justify-content: center; width: 24px; height: 24px; border-radius: 50%; background: #edf3ff; color: #3567f0; font-size: 12px; font-weight: 700; flex: none; }
.kl-hit-scores { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 12px; color: #71809a; font-size: 12px; white-space: nowrap; }
.kl-hit-scores b { color: #2a3a5a; font-weight: 600; }
.kl-hit-text { margin: 0; color: #2b3854; font-size: 13px; line-height: 1.68; white-space: pre-wrap; word-break: break-word; }
.kl-hit-foot { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 14px; color: #7b89a1; font-size: 12px; line-height: 1.5; }
.kl-mono { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 11.5px; color: #65748e; word-break: break-all; }
.kl-anchor-details summary { cursor: pointer; color: #526180; font-size: 12px; user-select: none; }
.kl-anchor-details pre { max-height: 220px; margin: 8px 0 0; padding: 10px 12px; overflow: auto; border-radius: 8px; background: #f2f6fc; color: #465573; font-size: 11.5px; line-height: 1.55; }
.kl-warn-note { margin: 12px 0 0; color: #a66a18; }
.kl-footnote { margin: 14px 0 0; padding-top: 10px; border-top: 1px dashed #e5eaf3; color: #8491a8; font-size: 12px; line-height: 1.6; }
@media (max-width: 900px) { .kl-page { padding: 12px 14px 24px; } .kl-form-grid { grid-template-columns: 1fr; } .kl-span-all { grid-column: auto; } }
:global(html.dark) .kl-card { border-color: #273248; background: #161d2d; box-shadow: none; }
:global(html.dark) .kl-head h1, :global(html.dark) .kl-result-head h2, :global(html.dark) .kl-hit-title { color: #e6ecf7; }
:global(html.dark) .kl-head p, :global(html.dark) .kl-result-meta, :global(html.dark) .kl-scope-line, :global(html.dark) .kl-hint, :global(html.dark) .kl-hit-foot { color: #96a3bd; }
:global(html.dark) .kl-label { color: #b9c5dc; }
:global(html.dark) .kl-callout { background: #1c263c; color: #a8b7d3; }
:global(html.dark) .kl-hit { border-color: #283349; background: #1a2234; }
:global(html.dark) .kl-hit-text { color: #d3dcec; }
:global(html.dark) .kl-hit-scores b { color: #e3ebf8; }
:global(html.dark) .kl-rank { background: #24345a; color: #9db8ff; }
:global(html.dark) .kl-anchor-details pre { background: #121927; color: #b9c6dd; }
:global(html.dark) .kl-footnote { border-top-color: #2a354a; color: #8491a8; }
</style>