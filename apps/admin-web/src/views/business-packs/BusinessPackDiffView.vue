<template>
  <div class="diff-view">
    <div class="diff-toolbar">
      <div>
        <div class="eyebrow">AGENT DRAFT DIFF</div>
        <div class="diff-title">
          <strong v-if="diff?.identical">{{ t('businessPacks.diff.identical') }}</strong>
          <strong v-else-if="diff && !diff.exists">{{ t('businessPacks.diff.newAgent') }}</strong>
          <strong v-else-if="diff">{{ diff.changedFields.length }} {{ t('businessPacks.diff.changed') }}</strong>
          <strong v-else>{{ t('businessPacks.diff.notRun') }}</strong>
        </div>
      </div>
      <n-button size="small" secondary :loading="loading" @click="$emit('refresh')">{{ t('businessPacks.diff.diff') }}</n-button>
    </div>

    <n-spin :show="loading">
      <div v-if="error" class="diff-error">{{ error }}</div>
      <template v-else-if="diff">
        <div class="summary-grid">
          <div class="summary-card"><span>{{ t('businessPacks.diff.draftRevision') }}</span><b>{{ diff.exists ? diff.draftRevision : '—' }}</b></div>
          <div class="summary-card"><span>{{ t('businessPacks.diff.publishedVersion') }}</span><b>{{ diff.exists ? 'v' + diff.publishedVersion : '—' }}</b></div>
          <div class="summary-card wide"><span>{{ t('businessPacks.diff.baseline') }} → {{ t('businessPacks.diff.target') }}</span><code>{{ diff.draftFingerprint || '—' }} → {{ diff.fingerprint }}</code></div>
        </div>

        <div v-if="diff.identical" class="identical-box">
          <div class="identical-mark">✓</div>
          <div>
            <strong>{{ t('businessPacks.diff.empty') }}</strong>
            <p>{{ t('businessPacks.diff.hint') }}</p>
          </div>
        </div>

        <template v-else>
          <div class="change-list">
            <article v-for="change in diff.changes" :key="change.field" class="change-card">
              <header class="change-head">
                <span class="field-name">{{ fieldLabel(change.field) }}</span>
                <code>{{ change.field }}</code>
              </header>
              <div class="diff-columns" :class="{ single: change.before == null }">
                <div v-if="change.before != null" class="diff-side before">
                  <div class="side-label"><span class="side-dot before" />{{ t('businessPacks.diff.before') }}</div>
                  <pre>{{ formatValue(change.field, change.before) }}</pre>
                </div>
                <div class="diff-side after">
                  <div class="side-label"><span class="side-dot after" />{{ t('businessPacks.diff.after') }}</div>
                  <pre>{{ formatValue(change.field, change.after) }}</pre>
                </div>
              </div>
            </article>
          </div>
          <p class="preserve-note">{{ t('businessPacks.diff.hint') }}</p>
        </template>
      </template>
      <div v-else class="diff-empty">{{ t('businessPacks.diff.hint') }}</div>
    </n-spin>
  </div>
</template>

<script setup lang="ts">
import { NButton, NSpin } from 'naive-ui';
import { t } from '@/composables/i18n';
import type { BusinessPackDiff } from '@/api/business-packs';

defineProps<{ diff: BusinessPackDiff | null; loading: boolean; error: string }>();
defineEmits<{ (event: 'refresh'): void }>();

function fieldLabel(field: string): string {
  const key = `businessPacks.field.${field}`;
  const label = t(key);
  return label === key ? field : label;
}

function formatValue(field: string, value: unknown): string {
  if (value == null) return '—';
  if (typeof value === 'string') return value || '（空）';
  if (field === 'entry.businessPack' && typeof value === 'object') {
    const meta = value as Record<string, any>;
    return JSON.stringify({
      packId: meta.packId,
      packVersion: meta.packVersion,
      mode: meta.mode,
      fingerprint: meta.fingerprint,
      stages: Array.isArray(meta.stages) ? meta.stages.map((stage: any) => ({ id: stage.id, title: stage.title, gate: stage.gate?.blockType || null })) : [],
    }, null, 2);
  }
  if (typeof value === 'object') {
    try { return JSON.stringify(value, null, 2); } catch { return String(value); }
  }
  return String(value);
}
</script>

<style scoped>
.diff-view { display: flex; flex-direction: column; gap: 12px; }
.diff-toolbar { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.eyebrow { font-size: 9px; letter-spacing: .15em; font-weight: 760; color: #8796ad; margin-bottom: 3px; }
.diff-title strong { font-size: 14px; color: #1e2d49; }
.diff-error { border: 1px solid #f2c4be; background: #fff5f3; color: #9f2c22; border-radius: 10px; padding: 10px 12px; font-size: 12px; line-height: 1.5; word-break: break-word; }
.summary-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 7px; margin-bottom: 11px; }
.summary-card { display: flex; flex-direction: column; gap: 2px; border: 1px solid #e2e8f1; border-radius: 10px; padding: 8px 9px; background: #f8fafd; }
.summary-card.wide { grid-column: 1 / -1; }
.summary-card span { font-size: 10px; color: #7889a1; }
.summary-card b { color: #20304f; font-size: 15px; }
.summary-card code { color: #3b4e70; font-size: 10px; font-family: ui-monospace, Consolas, monospace; word-break: break-all; }
.identical-box { display: flex; gap: 10px; border: 1px solid #bfe6d8; background: #effbf6; border-radius: 12px; padding: 11px; margin-bottom: 10px; }
.identical-mark { display: grid; place-items: center; flex: none; width: 24px; height: 24px; border-radius: 50%; background: #0f8a64; color: white; font-size: 12px; font-weight: 800; }
.identical-box strong { font-size: 12px; color: #125c47; }
.identical-box p { margin: 4px 0 0; font-size: 11px; color: #4c7a6e; line-height: 1.55; }
.change-list { display: flex; flex-direction: column; gap: 9px; }
.change-card { border: 1px solid #e0e7f0; border-radius: 11px; overflow: hidden; background: #fff; }
.change-head { display: flex; align-items: baseline; gap: 7px; flex-wrap: wrap; padding: 8px 10px; background: #f7f9fc; border-bottom: 1px solid #e8edf4; }
.field-name { font-size: 12px; font-weight: 700; color: #223353; }
.change-head code { font-size: 9px; color: #8b9ab0; font-family: ui-monospace, Consolas, monospace; }
.diff-columns { display: grid; grid-template-columns: 1fr 1fr; }
.diff-columns.single { grid-template-columns: 1fr; }
.diff-side { min-width: 0; padding: 8px 9px; }
.diff-side + .diff-side { border-left: 1px solid #e8edf4; }
.side-label { display: flex; align-items: center; gap: 5px; font-size: 9px; font-weight: 700; letter-spacing: .06em; text-transform: uppercase; color: #7b8da7; margin-bottom: 5px; }
.side-dot { width: 5px; height: 5px; border-radius: 50%; background: #c2a06a; }
.side-dot.after { background: #1c9b74; }
.diff-side pre { margin: 0; max-height: 220px; overflow: auto; white-space: pre-wrap; word-break: break-word; font-size: 10px; line-height: 1.55; color: #334566; font-family: ui-monospace, 'SFMono-Regular', Consolas, monospace; }
.diff-side.before pre { color: #8a5c46; }
.preserve-note { margin: 10px 0 0; font-size: 10px; color: #8796ad; line-height: 1.55; }
.diff-empty { border: 1px dashed #d8e0eb; border-radius: 11px; padding: 18px 12px; color: #8291a8; font-size: 12px; line-height: 1.6; }
</style>
