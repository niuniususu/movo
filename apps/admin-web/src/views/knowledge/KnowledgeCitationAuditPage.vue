<template>
  <div class="kl-page">
    <header class="kl-head">
      <div>
        <h1>{{ t('knowledgeLoop.audit.title') }}</h1>
        <p>{{ t('knowledgeLoop.audit.subtitle') }}</p>
      </div>
      <div class="kl-head-actions">
        <n-select v-model:value="limit" :options="limitOptions" size="small" style="width: 118px" @update:value="load" />
        <n-button size="small" secondary :loading="loading" @click="load">
          <template #icon><n-icon><RefreshOutline /></n-icon></template>
          {{ t('knowledgeLoop.audit.refresh') }}
        </n-button>
      </div>
    </header>

    <n-alert type="info" class="kl-how" :title="t('knowledgeLoop.audit.howTitle')">
      {{ t('knowledgeLoop.audit.how') }}
    </n-alert>
    <n-alert v-if="errorText" type="error" :title="errorText" />

    <div v-if="loading && !result" class="kl-card kl-loading">
      <n-spin size="medium" />
      <span>{{ t('knowledgeLoop.audit.loading') }}</span>
    </div>

    <template v-else-if="result">
      <div class="kl-window-line">
        <span>{{ t('knowledgeLoop.audit.examinedWindow', { limit: result.window.limit, count: result.window.examinedAnswers }) }}</span>
        <span v-if="result.generatedAt">{{ t('knowledgeLoop.audit.generatedAt', { time: formatTime(result.generatedAt) }) }}</span>
      </div>

      <div class="kl-stat-grid">
        <div v-for="card in summaryCards" :key="card.key" class="kl-card kl-stat" :class="`tone-${card.tone}`">
          <span class="kl-stat-label">{{ card.label }}</span>
          <strong class="kl-stat-value">{{ card.value }}</strong>
          <span class="kl-stat-hint">{{ card.hint }}</span>
        </div>
      </div>

      <div v-if="result.limitations.length" class="kl-card kl-limitations">
        <div class="kl-limitations-title">{{ t('knowledgeLoop.audit.limitationsTitle') }}</div>
        <ul>
          <li v-for="item in result.limitations" :key="item">{{ limitationLabel(item) }}</li>
        </ul>
      </div>

      <div v-if="!result.answers.length" class="kl-card kl-loading">
        <n-empty :description="t('knowledgeLoop.audit.empty')" />
      </div>

      <article v-for="answer in result.answers" :key="answer.id" class="kl-card kl-answer">
        <header class="kl-answer-head">
          <div class="kl-answer-title">
            <n-tag size="small" :bordered="false" :type="outcomeTagType(answer.outcome)">
              {{ outcomeLabel(answer.outcome) }}
            </n-tag>
            <strong>{{ answer.sessionTitle || t('knowledgeLoop.audit.untitledSession') }}</strong>
            <span class="kl-muted">{{ formatTime(answer.createdAt) }}</span>
          </div>
          <div class="kl-answer-meta">
            <span v-if="answer.citationCount" class="kl-counts">
              <span class="tone-ok">{{ t('knowledgeLoop.audit.status.passed') }} {{ answer.counts.passed }}</span>
              <span class="tone-bad">{{ t('knowledgeLoop.audit.status.lost') }} {{ answer.counts.lost }}</span>
              <span class="tone-warn">{{ t('knowledgeLoop.audit.status.unverified') }} {{ answer.counts.unverified }}</span>
            </span>
            <n-button size="tiny" quaternary @click="toggle(answer.id)">
              <template #icon>
                <n-icon>
                  <ChevronUpOutline v-if="isExpanded(answer.id)" />
                  <ChevronDownOutline v-else />
                </n-icon>
              </template>
              {{ isExpanded(answer.id) ? t('knowledgeLoop.audit.collapse') : t('knowledgeLoop.audit.expand') }}
            </n-button>
          </div>
        </header>
        <p class="kl-answer-excerpt">{{ answer.excerpt }}</p>
        <div v-if="isExpanded(answer.id)" class="kl-citation-list">
          <p v-if="!answer.citations.length" class="kl-no-citation">{{ t('knowledgeLoop.audit.noReferenceDetail') }}</p>
          <div
            v-for="(citation, index) in answer.citations"
            :key="`${answer.id}:${citation.citationId}:${index}`"
            class="kl-citation"
            :class="`state-${citation.status}`"
          >
            <div class="kl-citation-head">
              <n-tag size="small" :bordered="false" :type="citationTagType(citation.status)">
                {{ citationStatusLabel(citation.status) }}
              </n-tag>
              <strong>{{ citation.documentName || citation.title || citation.citationId || '—' }}</strong>
              <span class="kl-muted">{{ attributionLabel(citation.attribution) }}</span>
            </div>
            <p v-if="citation.snippet" class="kl-citation-snippet">{{ citation.snippet }}</p>
            <dl class="kl-citation-meta">
              <div><dt>{{ t('knowledgeLoop.audit.citationId') }}</dt><dd class="kl-mono">{{ citation.citationId || '—' }}</dd></div>
              <div><dt>{{ t('knowledgeLoop.audit.document') }}</dt><dd class="kl-mono">{{ citation.documentId || '—' }}</dd></div>
              <div><dt>{{ t('knowledgeLoop.audit.chunk') }}</dt><dd class="kl-mono">{{ citation.chunkId || '—' }}</dd></div>
              <div><dt>{{ t('knowledgeLoop.audit.page') }}</dt><dd>{{ citation.pageNo ?? '—' }}</dd></div>
              <div><dt>{{ t('knowledgeLoop.audit.channels') }}</dt><dd>{{ citation.channels.join(', ') || '—' }}</dd></div>
              <div><dt>{{ t('knowledgeLoop.audit.anchor') }}</dt><dd>{{ anchorLabel(citation) }}</dd></div>
              <div v-if="citation.reason"><dt>{{ t('knowledgeLoop.audit.reason') }}</dt><dd>{{ reasonLabel(citation.reason) }}</dd></div>
            </dl>
          </div>
          <p v-if="answer.candidateSourceCount" class="kl-candidate-note">
            {{ t('knowledgeLoop.audit.candidateNote', { count: answer.candidateSourceCount }) }}
          </p>
        </div>
      </article>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { NAlert, NButton, NEmpty, NIcon, NSelect, NSpin, NTag } from 'naive-ui';
import { ChevronDownOutline, ChevronUpOutline, RefreshOutline } from '@vicons/ionicons5';
import { useLocale, t } from '@/composables/i18n';
import {
  fetchKnowledgeCitationAudit,
  type CitationAnswerOutcome,
  type CitationVerificationStatus,
  type KnowledgeCitationAuditItem,
  type KnowledgeCitationAuditResult,
} from '@/api/knowledge-loop';
import { knowledgeLoopErrorText } from './knowledgeLoopError';

const { locale } = useLocale();
const limitOptions = [
  { label: '10', value: 10 },
  { label: '20', value: 20 },
  { label: '50', value: 50 },
];
const limit = ref(20);
const loading = ref(false);
const errorText = ref('');
const result = ref<KnowledgeCitationAuditResult | null>(null);
const expanded = ref<Set<string>>(new Set());
let requestCode = 0;

const summaryCards = computed(() => {
  const summary = result.value?.summary;
  if (!summary) return [];
  return [
    {
      key: 'answers',
      tone: 'neutral',
      label: t('knowledgeLoop.audit.summary.answers'),
      value: summary.answers,
      hint: t('knowledgeLoop.audit.summary.answersHint', {
        withRefs: summary.answersWithReferences,
        withoutRefs: summary.answersWithoutReferences,
      }),
    },
    {
      key: 'no-reference',
      tone: 'muted',
      label: t('knowledgeLoop.audit.summary.noReference'),
      value: summary.answersWithoutReferences,
      hint: t('knowledgeLoop.audit.summary.noReferenceHint', { count: summary.answersWithReferences }),
    },
    {
      key: 'passed',
      tone: 'ok',
      label: t('knowledgeLoop.audit.summary.passed'),
      value: summary.passed,
      hint: t('knowledgeLoop.audit.summary.passedHint', { count: summary.answersPassed }),
    },
    {
      key: 'lost',
      tone: 'bad',
      label: t('knowledgeLoop.audit.summary.lost'),
      value: summary.lost,
      hint: t('knowledgeLoop.audit.summary.lostHint', { count: summary.answersLost }),
    },
    {
      key: 'unverified',
      tone: 'warn',
      label: t('knowledgeLoop.audit.summary.unverified'),
      value: summary.unverified,
      hint: t('knowledgeLoop.audit.summary.unverifiedHint', { count: summary.answersUnverified }),
    },
    {
      key: 'candidates',
      tone: 'muted',
      label: t('knowledgeLoop.audit.summary.candidates'),
      value: summary.candidateSources,
      hint: t('knowledgeLoop.audit.summary.candidatesHint'),
    },
  ];
});

async function load() {
  const current = ++requestCode;
  loading.value = true;
  errorText.value = '';
  try {
    const data = await fetchKnowledgeCitationAudit({ limit: limit.value });
    if (current !== requestCode) return;
    result.value = data;
    const next = new Set<string>();
    for (const answer of data.answers) {
      if (answer.counts.lost > 0) next.add(answer.id);
    }
    if (!next.size && data.answers.length) {
      const first = data.answers.find((answer) => answer.outcome === 'unverified') || data.answers[0];
      if (first) next.add(first.id);
    }
    expanded.value = next;
  } catch (error) {
    if (current === requestCode) errorText.value = knowledgeLoopErrorText(error, 'knowledgeLoop.audit.loadFailed');
  } finally {
    if (current === requestCode) loading.value = false;
  }
}

function isExpanded(id: string): boolean {
  return expanded.value.has(id);
}

function toggle(id: string) {
  const next = new Set(expanded.value);
  if (next.has(id)) next.delete(id);
  else next.add(id);
  expanded.value = next;
}

function formatTime(value: string | null): string {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  try {
    return new Intl.DateTimeFormat(locale.value === 'en-US' ? 'en-US' : 'zh-CN', {
      year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit',
    }).format(date);
  } catch {
    return date.toLocaleString();
  }
}

function outcomeLabel(outcome: CitationAnswerOutcome): string {
  const key = `knowledgeLoop.audit.outcome.${outcome}`;
  const label = t(key);
  return label === key ? outcome : label;
}

function outcomeTagType(outcome: CitationAnswerOutcome): 'success' | 'error' | 'warning' | 'default' {
  if (outcome === 'passed') return 'success';
  if (outcome === 'lost') return 'error';
  if (outcome === 'unverified') return 'warning';
  return 'default';
}

function citationStatusLabel(status: CitationVerificationStatus): string {
  const key = `knowledgeLoop.audit.status.${status}`;
  const label = t(key);
  return label === key ? status : label;
}

function citationTagType(status: CitationVerificationStatus): 'success' | 'error' | 'warning' {
  if (status === 'passed') return 'success';
  if (status === 'lost') return 'error';
  return 'warning';
}

function reasonLabel(reason: string): string {
  const key = `knowledgeLoop.audit.reason.${reason}`;
  const label = t(key);
  return label === key ? reason : label;
}

function attributionLabel(attribution: string): string {
  const key = `knowledgeLoop.audit.attribution.${attribution}`;
  const label = t(key);
  return label === key ? attribution : label;
}

function limitationLabel(code: string): string {
  const key = `knowledgeLoop.audit.limitation.${code}`;
  const label = t(key);
  return label === key ? code : label;
}

function anchorLabel(citation: KnowledgeCitationAuditItem): string {
  if (citation.anchorStatus === 'mismatch') {
    return t('knowledgeLoop.audit.anchor.mismatch', { keys: citation.anchorMismatches.join(', ') || '—' });
  }
  const key = `knowledgeLoop.audit.anchor.${citation.anchorStatus}`;
  const label = t(key);
  return label === key ? citation.anchorStatus || '—' : label;
}

onMounted(() => {
  void load();
});
</script>

<style scoped>
.kl-page { display: flex; flex-direction: column; gap: 16px; width: 100%; max-width: 1240px; padding: 16px 24px 32px; box-sizing: border-box; }
.kl-head { display: flex; align-items: flex-start; justify-content: space-between; flex-wrap: wrap; gap: 12px 16px; }
.kl-head h1 { margin: 0; font-size: 20px; line-height: 1.35; font-weight: 700; color: #1c2740; }
.kl-head p { max-width: 880px; margin: 6px 0 0; color: #65748e; font-size: 13px; line-height: 1.65; }
.kl-head-actions { display: flex; align-items: center; gap: 8px; }
.kl-how { border-radius: 12px; }
.kl-card { padding: 18px 20px; border: 1px solid #e4e9f3; border-radius: 14px; background: #fff; box-shadow: 0 8px 22px rgba(24, 42, 84, 0.04); }
.kl-window-line { display: flex; flex-wrap: wrap; gap: 4px 16px; color: #7b89a1; font-size: 12px; }
.kl-stat-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(168px, 1fr)); gap: 12px; }
.kl-stat { display: flex; flex-direction: column; gap: 5px; padding: 14px 16px; border-top: 3px solid #d8e1ee; }
.kl-stat.tone-ok { border-top-color: #2fa36b; }
.kl-stat.tone-bad { border-top-color: #d64b57; }
.kl-stat.tone-warn { border-top-color: #d99a32; }
.kl-stat.tone-muted { border-top-color: #a7b3c7; }
.kl-stat-label { color: #65748e; font-size: 12px; }
.kl-stat-value { color: #1b2842; font-size: 24px; font-weight: 700; line-height: 1.2; }
.kl-stat-hint { color: #8290a8; font-size: 11.5px; line-height: 1.5; }
.kl-stat.tone-ok .kl-stat-value { color: #208255; }
.kl-stat.tone-bad .kl-stat-value { color: #c53c4a; }
.kl-stat.tone-warn .kl-stat-value { color: #b47a1f; }
.kl-limitations { padding: 12px 18px; background: #f9fbff; box-shadow: none; }
.kl-limitations-title { color: #526180; font-size: 12px; font-weight: 600; margin-bottom: 4px; }
.kl-limitations ul { margin: 0; padding-left: 18px; color: #76859d; font-size: 12px; line-height: 1.65; }
.kl-loading { display: flex; align-items: center; justify-content: center; gap: 12px; min-height: 110px; color: #65748e; font-size: 13px; }
.kl-answer { display: flex; flex-direction: column; gap: 8px; }
.kl-answer-head { display: flex; align-items: flex-start; justify-content: space-between; flex-wrap: wrap; gap: 8px 16px; }
.kl-answer-title { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; min-width: 0; color: #1c2740; font-size: 13.5px; }
.kl-answer-title strong { font-weight: 600; word-break: break-word; }
.kl-muted { color: #8a97ae; font-size: 12px; }
.kl-answer-meta { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 12px; }
.kl-counts { display: inline-flex; flex-wrap: wrap; gap: 4px 10px; font-size: 12px; }
.tone-ok { color: #208255; }
.tone-bad { color: #c53c4a; }
.tone-warn { color: #a86e12; }
.kl-answer-excerpt { margin: 0; color: #33415c; font-size: 13px; line-height: 1.68; word-break: break-word; }
.kl-citation-list { display: flex; flex-direction: column; gap: 10px; margin-top: 4px; padding-top: 12px; border-top: 1px dashed #e4e9f3; }
.kl-no-citation { margin: 0; color: #65748e; font-size: 13px; }
.kl-citation { display: flex; flex-direction: column; gap: 8px; padding: 12px 14px; border: 1px solid #e6ebf5; border-left: 3px solid #c8d3e6; border-radius: 10px; background: #fbfcff; }
.kl-citation.state-passed { border-left-color: #37a370; }
.kl-citation.state-lost { border-left-color: #d64b57; }
.kl-citation.state-unverified { border-left-color: #d99a32; }
.kl-citation-head { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; color: #1c2740; font-size: 13px; }
.kl-citation-head strong { font-weight: 600; word-break: break-word; }
.kl-citation-snippet { margin: 0; padding: 8px 10px; border-radius: 8px; background: #f3f6fb; color: #526180; font-size: 12px; line-height: 1.6; white-space: pre-wrap; word-break: break-word; }
.kl-citation-meta { display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 6px 18px; margin: 0; }
.kl-citation-meta div { display: flex; align-items: baseline; gap: 8px; min-width: 0; }
.kl-citation-meta dt { flex: none; color: #8794ab; font-size: 11.5px; }
.kl-citation-meta dt::after { content: ':'; }
.kl-citation-meta dd { margin: 0; min-width: 0; color: #3d4c69; font-size: 12px; line-height: 1.55; word-break: break-word; }
.kl-mono { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 11.5px; color: #65748e; word-break: break-all; }
.kl-candidate-note { margin: 0; color: #8491a8; font-size: 12px; }
@media (max-width: 1050px) { .kl-stat-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); } }
@media (max-width: 900px) { .kl-page { padding: 12px 14px 24px; } .kl-stat-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 560px) { .kl-stat-grid { grid-template-columns: 1fr; } }
:global(html.dark) .kl-card { border-color: #273248; background: #161d2d; box-shadow: none; }
:global(html.dark) .kl-head h1, :global(html.dark) .kl-answer-title, :global(html.dark) .kl-citation-head { color: #e6ecf7; }
:global(html.dark) .kl-head p, :global(html.dark) .kl-window-line, :global(html.dark) .kl-muted, :global(html.dark) .kl-tone-muted { color: #96a3bd; }
:global(html.dark) .kl-stat { border-color: #273248; }
:global(html.dark) .kl-stat-label, :global(html.dark) .kl-stat-hint { color: #96a3bd; }
:global(html.dark) .kl-stat-value { color: #e6ecf7; }
:global(html.dark) .kl-limitations { background: #1a2234; }
:global(html.dark) .kl-limitations-title, :global(html.dark) .kl-limitations ul { color: #9eabc3; }
:global(html.dark) .kl-answer-excerpt, :global(html.dark) .kl-citation-meta dd { color: #d3dcec; }
:global(html.dark) .kl-citation { border-color: #283349; background: #1a2234; }
:global(html.dark) .kl-citation-snippet { background: #121927; color: #b9c6dd; }
:global(html.dark) .kl-citation-list { border-top-color: #2a354a; }
</style>