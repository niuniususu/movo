<template>
  <div class="runtime-view">
    <div class="runtime-toolbar">
      <div>
        <div class="eyebrow">MOVO_BUSINESS_PACK_RUNS</div>
        <strong class="runtime-title">{{ t('businessPacks.runtime.title') }}</strong>
      </div>
      <n-button size="small" secondary :loading="loading" @click="$emit('refresh')">{{ t('businessPacks.runtime.refresh') }}</n-button>
    </div>

    <n-spin :show="loading">
      <div v-if="error" class="runtime-error">{{ error }}</div>
      <template v-else-if="runtime">
        <div class="agent-card">
          <div class="agent-line">
            <span class="status-dot" :class="runtime.agentStatus" />
            <strong>{{ runtime.agentName }}</strong>
            <code>{{ runtime.agentKey }}</code>
            <span class="status-pill">{{ statusLabel(runtime.agentStatus) }}</span>
          </div>
          <div class="meta-grid">
            <div><span>{{ t('businessPacks.runtime.publishedVersion') }}</span><b>{{ runtime.publishedVersion ? 'v' + runtime.publishedVersion : '—' }}</b></div>
            <div><span>{{ t('businessPacks.runtime.draftRevision') }}</span><b>{{ runtime.draftRevision }}</b></div>
            <div class="wide"><span>{{ t('businessPacks.runtime.title') }} · {{ runtime.packVersion }}</span><code>{{ runtime.fingerprint || '—' }}</code></div>
          </div>
        </div>

        <div v-if="!runtime.agentId" class="empty-card">{{ t('businessPacks.runtime.notApplied') }}</div>
        <template v-else>
          <template v-if="runtime.runs.length">
            <div class="section-bar">
              <span>{{ t('businessPacks.runtime.runs') }}</span>
              <em>{{ t('businessPacks.runtime.runCount', { count: runtime.runs.length }) }}</em>
            </div>
            <div class="run-list">
              <article v-for="run in runtime.runs" :key="run.runId" class="run-card">
                <header class="run-head">
                  <div class="run-conv">
                    <span class="conv-label">{{ t('businessPacks.runtime.conversation') }}</span>
                    <code>{{ shortId(run.conversationId) }}</code>
                  </div>
                  <time>{{ formatTime(run.updatedAt) }}</time>
                </header>
                <div class="run-tags">
                  <span class="run-tag">v{{ run.agentVersion || 0 }}</span>
                  <span class="run-tag">{{ run.packVersion }}</span>
                  <span v-if="run.restartCount" class="run-tag warn">{{ t('businessPacks.runtime.restarts', { count: run.restartCount }) }}</span>
                  <span class="run-tag">{{ run.mode }}</span>
                </div>
                <div v-if="run.staleFingerprint" class="stale-warning">{{ t('businessPacks.runtime.stale') }}</div>
                <div class="stage-track">
                  <template v-for="(stage, index) in runtime.stages" :key="stage.id">
                    <div class="track-step" :class="stepState(run, index)" :title="stage.title">
                      <span class="step-dot">{{ stepState(run, index) === 'done' ? '✓' : index + 1 }}</span>
                      <span class="step-name">{{ stage.title }}</span>
                    </div>
                  </template>
                </div>
                <div class="current-box">
                  <span class="current-kicker">{{ t('businessPacks.runtime.current') }}</span>
                  <strong>{{ run.currentStage.title || '—' }}</strong>
                  <span v-if="run.currentStage.role" class="current-role">{{ run.currentStage.role }}</span>
                </div>
                <div class="run-foot">{{ t('businessPacks.runtime.updated') }} {{ formatTime(run.updatedAt) }}</div>
              </article>
            </div>
          </template>
          <div v-else class="empty-card">{{ t('businessPacks.runtime.noRuns') }}</div>

          <section class="versions-section">
            <div class="section-bar"><span>{{ t('businessPacks.runtime.versions') }}</span><em>{{ versions.length }}</em></div>
            <div v-if="versionsLoading" class="versions-loading">{{ t('status.loading') }}</div>
            <div v-else-if="!versions.length" class="empty-versions">{{ t('businessPacks.runtime.versionsEmpty') }}</div>
            <div v-else class="version-list">
              <div v-for="version in versions" :key="version.version" class="version-row" :class="{ current: version.version === runtime.publishedVersion }">
                <div class="version-main">
                  <strong>v{{ version.version }}</strong>
                  <span>{{ formatTime(version.publishedAt) }} · {{ version.publishedBy || '—' }}</span>
                </div>
                <span v-if="version.version === runtime.publishedVersion" class="current-tag">{{ t('businessPacks.runtime.currentVersion') }}</span>
                <n-popconfirm
                  v-else
                  :positive-text="t('businessPacks.runtime.rollback')"
                  :negative-text="t('businessPacks.cancel')"
                  @positive-click="$emit('rollback', version.version)"
                >
                  <template #trigger>
                    <n-button size="tiny" type="warning" secondary :loading="rollbackBusy === version.version" :disabled="rollbackBusy !== null">
                      {{ t('businessPacks.runtime.rollback') }}
                    </n-button>
                  </template>
                  {{ t('businessPacks.runtime.rollbackConfirm', { version: version.version }) }}
                </n-popconfirm>
              </div>
            </div>
          </section>
          <p class="runtime-hint">{{ t('businessPacks.runtime.hint') }}</p>
        </template>
      </template>
      <div v-else class="empty-card">{{ t('businessPacks.runtime.noRuns') }}</div>
    </n-spin>
  </div>
</template>

<script setup lang="ts">
import { NButton, NPopconfirm, NSpin } from 'naive-ui';
import { t } from '@/composables/i18n';
import type { BusinessAgentVersion } from '@/api/business-agents';
import type { BusinessPackRuntimeRun, BusinessPackRuntimeState } from '@/api/business-packs';

defineProps<{
  runtime: BusinessPackRuntimeState | null;
  loading: boolean;
  error: string;
  versions: BusinessAgentVersion[];
  versionsLoading: boolean;
  rollbackBusy: number | null;
}>();
defineEmits<{ (event: 'refresh'): void; (event: 'rollback', version: number): void }>();

function statusLabel(status: string): string {
  const key = `businessPacks.status.${status || 'draft'}`;
  const label = t(key);
  return label === key ? status || 'draft' : label;
}

function stepState(run: BusinessPackRuntimeRun, index: number): 'done' | 'current' | 'todo' {
  if (run.completedStages.some((item) => item.index === index)) return 'done';
  if (index === run.currentStageIndex) return 'current';
  return 'todo';
}

function shortId(value: string): string {
  if (value.length <= 16) return value;
  return `${value.slice(0, 8)}…${value.slice(-5)}`;
}

function formatTime(value: string): string {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString(undefined, { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });
}
</script>

<style scoped>
.runtime-view { display: flex; flex-direction: column; gap: 11px; }
.runtime-toolbar { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.eyebrow { font-size: 9px; letter-spacing: .13em; font-weight: 760; color: #8796ad; margin-bottom: 2px; font-family: ui-monospace, Consolas, monospace; }
.runtime-title { font-size: 14px; color: #1e2d49; }
.runtime-error { border: 1px solid #f2c4be; background: #fff5f3; color: #9f2c22; border-radius: 10px; padding: 10px 12px; font-size: 12px; line-height: 1.5; word-break: break-word; margin-bottom: 8px; }
.agent-card { border: 1px solid #dfe6f0; background: linear-gradient(145deg, #f6f9ff, #ffffff); border-radius: 12px; padding: 10px; margin-bottom: 10px; }
.agent-line { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.agent-line strong { font-size: 13px; color: #1c2c4b; }
.agent-line code { font-size: 10px; color: #7a8ca8; font-family: ui-monospace, Consolas, monospace; }
.status-dot { width: 7px; height: 7px; border-radius: 50%; background: #96a4b9; }
.status-dot.active { background: #11a378; box-shadow: 0 0 0 3px rgba(17,163,120,.13); }
.status-dot.draft { background: #d38f1c; }
.status-pill { margin-left: auto; font-size: 10px; padding: 2px 7px; border-radius: 999px; background: #eef2fa; color: #566985; }
.meta-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; margin-top: 9px; }
.meta-grid > div { display: flex; flex-direction: column; gap: 1px; }
.meta-grid > div.wide { grid-column: 1 / -1; }
.meta-grid span { font-size: 9px; color: #8796ad; }
.meta-grid b { font-size: 13px; color: #243658; }
.meta-grid code { font-size: 10px; color: #4f6387; font-family: ui-monospace, Consolas, monospace; word-break: break-all; }
.empty-card { border: 1px dashed #d6e0ed; background: #fafcff; color: #7d8da5; border-radius: 11px; padding: 15px 12px; font-size: 12px; line-height: 1.6; }
.section-bar { display: flex; align-items: center; justify-content: space-between; margin: 4px 0 7px; color: #4d607f; font-size: 11px; font-weight: 700; }
.section-bar em { font-style: normal; color: #8d9bb1; font-weight: 500; font-size: 10px; }
.run-list { display: flex; flex-direction: column; gap: 9px; }
.run-card { border: 1px solid #dfe6f0; background: #fff; border-radius: 12px; padding: 10px; }
.run-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
.run-conv { display: flex; align-items: center; gap: 5px; min-width: 0; }
.conv-label { font-size: 9px; color: #8b9ab0; }
.run-conv code { font-size: 10px; color: #33486b; font-family: ui-monospace, Consolas, monospace; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.run-head time { font-size: 10px; color: #8b9ab0; white-space: nowrap; }
.run-tags { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 6px; }
.run-tag { font-size: 9px; padding: 2px 6px; border-radius: 5px; background: #f1f4f9; color: #60738f; }
.run-tag.warn { background: #fff2dd; color: #8f5e13; }
.stale-warning { margin-top: 6px; padding: 5px 7px; border-radius: 6px; font-size: 10px; line-height: 1.4; background: #fff4e5; color: #8f5c13; }
.stage-track { display: flex; align-items: flex-start; gap: 0; margin: 10px 0 8px; overflow-x: auto; padding-bottom: 2px; }
.track-step { flex: 1 0 70px; display: flex; flex-direction: column; align-items: center; gap: 3px; position: relative; padding: 0 2px; min-width: 64px; }
.track-step::before { content: ''; position: absolute; top: 8px; left: -50%; width: 100%; height: 1px; background: #e2e8f1; z-index: 0; }
.track-step:first-child::before { display: none; }
.step-dot { position: relative; z-index: 1; display: grid; place-items: center; width: 17px; height: 17px; border-radius: 50%; background: #f1f4f9; color: #8a9ab0; font-size: 9px; font-weight: 700; border: 1px solid #dbe3ee; }
.step-name { font-size: 9px; color: #8392a8; text-align: center; line-height: 1.3; word-break: break-word; }
.track-step.done .step-dot { background: #e1f7ef; color: #0f8a64; border-color: #a8e2d1; }
.track-step.done::before { background: #bfe6d8; }
.track-step.current .step-dot { background: #3157d5; color: #fff; border-color: #3157d5; box-shadow: 0 0 0 3px rgba(49,87,213,.14); }
.track-step.current .step-name { color: #24428a; font-weight: 700; }
.current-box { display: flex; align-items: baseline; flex-wrap: wrap; gap: 5px; background: #f4f7ff; border-radius: 8px; padding: 7px 8px; }
.current-kicker { font-size: 9px; letter-spacing: .07em; text-transform: uppercase; color: #7688a6; }
.current-box strong { font-size: 11px; color: #263d70; }
.current-role { font-size: 10px; color: #7c8cab; }
.run-foot { margin-top: 6px; font-size: 9px; color: #98a6b9; }
.versions-section { margin-top: 13px; }
.versions-loading, .empty-versions { font-size: 11px; color: #8594aa; background: #f8fafd; border-radius: 9px; padding: 10px; }
.version-list { display: flex; flex-direction: column; gap: 5px; }
.version-row { display: flex; align-items: center; justify-content: space-between; gap: 7px; border: 1px solid #e3e9f1; border-radius: 9px; padding: 6px 7px; background: #fff; }
.version-row.current { border-color: #b9e1d4; background: #f5fcf9; }
.version-main { display: flex; flex-direction: column; gap: 1px; min-width: 0; }
.version-main strong { font-size: 11px; color: #243658; }
.version-main span { font-size: 9px; color: #8b9ab0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.current-tag { font-size: 9px; background: #dff6ee; color: #0f7657; border-radius: 999px; padding: 2px 6px; white-space: nowrap; }
.runtime-hint { margin: 10px 0 0; font-size: 10px; line-height: 1.5; color: #8a99ae; }
</style>
