<template>
  <div class="parsing-page">
    <header class="parsing-hero">
      <div>
        <div class="hero-eyebrow">DOCUMENT PARSING STUDIO</div>
        <h1>{{ t('parsing.title') }}</h1>
        <p>{{ t('parsing.subtitle') }}</p>
      </div>
      <div class="hero-actions">
        <span class="hero-chip">Docling</span>
        <span class="hero-chip mineru">MinerU API</span>
        <span class="hero-chip mineru">MinerU Self-hosted</span>
        <n-button secondary size="small" :loading="loading" @click="loadAll">{{ t('parsing.refresh') }}</n-button>
      </div>
    </header>

    <n-alert v-if="loadError" type="error" :bordered="false" class="load-alert">{{ loadError }}</n-alert>

    <n-spin :show="loading">
      <div class="studio-card">
        <n-tabs v-model:value="activeTab" type="line" animated @update:value="handleTab">
          <n-tab-pane name="workbench" :tab="t('parsing.tab.workbench')">
            <div class="workbench-grid">
              <section class="control-panel">
                <div class="panel-kicker">01 · INPUT</div>
                <h2>{{ t('parsing.workbench.title') }}</h2>
                <p class="panel-hint">{{ t('parsing.workbench.hint') }}</p>

                <div class="file-picker" :class="{ chosen: !!selectedFile }" @dragover.prevent @drop.prevent="onDrop">
                  <input ref="fileInput" type="file" class="native-file" @change="onFileChange" />
                  <div class="file-mark">{{ selectedFile ? 'FILE' : '＋' }}</div>
                  <template v-if="selectedFile">
                    <strong class="file-name">{{ selectedFile.name }}</strong>
                    <span class="file-meta">{{ fileSize(selectedFile.size) }}</span>
                  </template>
                  <template v-else>
                    <strong>{{ t('parsing.workbench.chooseFile') }}</strong>
                    <span class="file-meta">PDF · DOCX · PPTX · XLSX · PNG / JPG</span>
                  </template>
                  <n-button size="small" secondary @click="chooseFile">{{ selectedFile ? t('parsing.workbench.changeFile') : t('parsing.workbench.chooseFile') }}</n-button>
                </div>

                <label class="field">
                  <span class="field-label">{{ t('parsing.workbench.provider') }}</span>
                  <n-select v-model:value="workbenchParser" :options="parserOptions" :disabled="parsing" />
                </label>

                <n-button type="primary" strong block :loading="parsing" :disabled="!selectedFile || parsing" @click="parseNow">
                  {{ parsing ? t('parsing.workbench.parsing') : t('parsing.workbench.parse') }}
                </n-button>
                <p class="limit-note">{{ t('parsing.workbench.supported') }}</p>

                <div v-if="resultError" class="result-error">
                  <strong>{{ t('parsing.workbench.failed', { reason: '' }) }}</strong>
                  <p>{{ resultError }}</p>
                </div>
              </section>

              <section class="result-panel">
                <template v-if="result">
                  <div class="result-head">
                    <div>
                      <div class="panel-kicker">02 · RESULT</div>
                      <h2>{{ t('parsing.workbench.result') }}</h2>
                    </div>
                    <span class="elapsed">{{ elapsedMs }} ms</span>
                  </div>
                  <div class="result-stats">
                    <div class="stat-card parser-stat"><span>{{ t('parsing.workbench.parser') }}</span><b>{{ result.parser }}</b></div>
                    <div class="stat-card"><span>{{ t('parsing.workbench.chars') }}</span><b>{{ result.markdownChars }}</b></div>
                    <div class="stat-card"><span>{{ t('parsing.workbench.pages') }}</span><b>{{ result.raw?.pages ?? '—' }}</b></div>
                    <div class="stat-card"><span>{{ t('parsing.workbench.rawChunks') }}</span><b>{{ result.rawChunks?.length || 0 }}</b></div>
                    <div class="stat-card"><span>{{ t('parsing.workbench.ragChunks') }}</span><b>{{ result.ragChunks?.length || 0 }}</b></div>
                  </div>
                  <div v-if="fallbackInfo" class="fallback-alert">{{ t('parsing.workbench.fallback', { info: fallbackInfo }) }}</div>

                  <div class="result-tabs">
                    <div class="result-tab-head">
                      <span class="tab-label markdown">{{ t('parsing.workbench.markdown') }}</span>
                      <span class="tab-label raw">{{ t('parsing.workbench.structured') }}</span>
                    </div>
                    <div class="code-view">
                      <div class="code-block markdown-view">
                        <pre>{{ result.markdown || t('parsing.workbench.noPreview') }}</pre>
                      </div>
                      <div class="code-block raw-view">
                        <pre>{{ structuredJson }}</pre>
                      </div>
                    </div>
                  </div>
                </template>
                <div v-else class="result-empty">
                  <div class="empty-glyph">{ }</div>
                  <strong>{{ t('parsing.workbench.result') }}</strong>
                  <p>{{ t('parsing.workbench.empty') }}</p>
                </div>
              </section>
            </div>
          </n-tab-pane>

          <n-tab-pane name="settings" :tab="t('parsing.tab.settings')">
            <div v-if="settings" class="settings-wrap">
              <div class="settings-head">
                <div>
                  <div class="panel-kicker">PARSER ROUTING</div>
                  <h2>{{ t('parsing.settings.title') }}</h2>
                  <p class="panel-hint">{{ t('parsing.settings.hint') }}</p>
                </div>
                <n-button type="primary" :loading="saving" @click="saveSettings">{{ saving ? t('parsing.settings.saving') : t('parsing.settings.save') }}</n-button>
              </div>

              <div class="routing-card">
                <div class="routing-fields">
                  <label class="field">
                    <span class="field-label">{{ t('parsing.settings.provider') }}</span>
                    <n-select v-model:value="settings.provider" :options="providerOptions" />
                    <span class="field-hint">{{ t('parsing.settings.providerHint') }}</span>
                  </label>
                  <label class="switch-field">
                    <span>
                      <strong>{{ t('parsing.settings.fallback') }}</strong>
                      <em>{{ t('parsing.settings.fallbackHint') }}</em>
                    </span>
                    <n-switch v-model:value="settings.fallbackEnabled" />
                  </label>
                </div>
              </div>

              <div class="provider-grid">
                <section class="provider-card api-card">
                  <header class="provider-head">
                    <div>
                      <div class="provider-kicker">CLOUD API</div>
                      <h3>{{ t('parsing.settings.apiTitle') }}</h3>
                    </div>
                    <label class="mini-switch"><span>{{ t('parsing.settings.apiEnabled') }}</span><n-switch v-model:value="settings.mineruApi.enabled" size="small" /></label>
                  </header>
                  <div class="provider-form">
                    <label class="field"><span class="field-label">{{ t('parsing.settings.baseUrl') }}</span><n-input v-model:value="settings.mineruApi.baseUrl" placeholder="https://mineru.net" /></label>
                    <label class="field">
                      <span class="field-label">{{ t('parsing.settings.apiKey') }}</span>
                      <n-input v-model:value="settings.mineruApi.apiKey" type="password" show-password-on="click" placeholder="••••••••••••" />
                      <span class="key-state" :class="{ configured: settings.mineruApi.apiKeyConfigured }">
                        {{ settings.mineruApi.apiKeyConfigured ? t('parsing.settings.apiKeyConfigured', { masked: settings.mineruApi.apiKeyMasked || '' }) : t('parsing.settings.apiKeyNotConfigured') }}
                      </span>
                      <span class="field-hint">{{ t('parsing.settings.apiKeyKeep') }}</span>
                      <n-checkbox v-if="settings.mineruApi.apiKeyConfigured" v-model:checked="settings.mineruApi.clearApiKey">{{ t('parsing.settings.clearKey') }}</n-checkbox>
                    </label>
                    <div class="inline-fields">
                      <label class="field"><span class="field-label">{{ t('parsing.settings.modelVersion') }}</span><n-select v-model:value="settings.mineruApi.modelVersion" :options="modelVersionOptions" /></label>
                      <label class="field"><span class="field-label">{{ t('parsing.settings.language') }}</span><n-select v-model:value="settings.mineruApi.language" :options="languageOptions" /></label>
                      <label class="field"><span class="field-label">{{ t('parsing.settings.ocrMode') }}</span><n-select v-model:value="settings.mineruApi.ocrMode" :options="ocrOptions" /></label>
                    </div>
                    <div class="toggle-row">
                      <label class="mini-switch"><span>{{ t('parsing.settings.enableFormula') }}</span><n-switch v-model:value="settings.mineruApi.enableFormula" size="small" /></label>
                      <label class="mini-switch"><span>{{ t('parsing.settings.enableTable') }}</span><n-switch v-model:value="settings.mineruApi.enableTable" size="small" /></label>
                      <label class="field compact"><span class="field-label">{{ t('parsing.settings.pollTimeout') }}</span><n-input-number v-model:value="settings.mineruApi.pollTimeoutSeconds" :min="30" :max="1800" :step="30" size="small" /></label>
                    </div>
                  </div>
                </section>

                <section class="provider-card self-card">
                  <header class="provider-head">
                    <div>
                      <div class="provider-kicker">SELF-HOSTED · V1 TASKS</div>
                      <h3>{{ t('parsing.settings.selfHostedTitle') }}</h3>
                    </div>
                    <label class="mini-switch"><span>{{ t('parsing.settings.selfHostedEnabled') }}</span><n-switch v-model:value="settings.mineruSelfHosted.enabled" size="small" /></label>
                  </header>
                  <div class="provider-form">
                    <label class="field"><span class="field-label">{{ t('parsing.settings.baseUrl') }}</span><n-input v-model:value="settings.mineruSelfHosted.baseUrl" placeholder="http://mineru.internal:8000" /></label>
                    <label class="field">
                      <span class="field-label">{{ t('parsing.settings.apiKey') }}</span>
                      <n-input v-model:value="settings.mineruSelfHosted.apiKey" type="password" show-password-on="click" placeholder="可选：本地服务未启用鉴权可留空" />
                      <span class="key-state" :class="{ configured: settings.mineruSelfHosted.apiKeyConfigured }">
                        {{ settings.mineruSelfHosted.apiKeyConfigured ? t('parsing.settings.apiKeyConfigured', { masked: settings.mineruSelfHosted.apiKeyMasked || '' }) : t('parsing.settings.apiKeyNotConfigured') }}
                      </span>
                      <span class="field-hint">{{ t('parsing.settings.apiKeyKeep') }}</span>
                      <n-checkbox v-if="settings.mineruSelfHosted.apiKeyConfigured" v-model:checked="settings.mineruSelfHosted.clearApiKey">{{ t('parsing.settings.clearKey') }}</n-checkbox>
                    </label>
                    <div class="inline-fields">
                      <label class="field"><span class="field-label">{{ t('parsing.settings.tier') }}</span><n-select v-model:value="settings.mineruSelfHosted.tier" :options="tierOptions" /></label>
                      <label class="field"><span class="field-label">{{ t('parsing.settings.ocrMode') }}</span><n-select v-model:value="settings.mineruSelfHosted.ocrMode" :options="ocrOptions" /></label>
                      <label class="field"><span class="field-label">{{ t('parsing.settings.pollTimeout') }}</span><n-input-number v-model:value="settings.mineruSelfHosted.pollTimeoutSeconds" :min="30" :max="1800" :step="30" size="small" /></label>
                    </div>
                  </div>
                </section>
              </div>

              <section class="webui-config-card">
                <div>
                  <div class="provider-kicker">OFFICIAL WEBUI · DEBUG ONLY</div>
                  <h3>{{ t('parsing.settings.webuiTitle') }}</h3>
                  <p class="panel-hint">{{ t('parsing.settings.webuiHint') }}</p>
                </div>
                <label class="field webui-input"><span class="field-label">{{ t('parsing.settings.webuiUrl') }}</span><n-input v-model:value="settings.mineruWebuiUrl" placeholder="http://mineru.internal:7860" /></label>
              </section>

              <div class="settings-foot">
                <span v-if="settings.updatedAt">Updated {{ formatTime(settings.updatedAt) }}</span>
                <n-button type="primary" :loading="saving" @click="saveSettings">{{ saving ? t('parsing.settings.saving') : t('parsing.settings.save') }}</n-button>
              </div>
            </div>
          </n-tab-pane>

          <n-tab-pane name="webui" :tab="t('parsing.tab.webui')">
            <div class="webui-pane">
              <div class="webui-head">
                <div>
                  <div class="panel-kicker">ADMIN DEBUG TAB</div>
                  <h2>{{ t('parsing.webui.title') }}</h2>
                  <p class="panel-hint">{{ t('parsing.webui.hint') }}</p>
                </div>
                <div class="webui-actions" v-if="settings?.mineruWebuiUrl">
                  <a class="external-link" :href="settings.mineruWebuiUrl" target="_blank" rel="noopener noreferrer">{{ t('parsing.webui.openExternal') }} ↗</a>
                </div>
              </div>
              <div v-if="settings?.mineruWebuiUrl" class="webui-frame-wrap">
                <iframe :src="settings.mineruWebuiUrl" class="webui-frame" :title="t('parsing.webui.title')" referrerpolicy="no-referrer"></iframe>
              </div>
              <div v-else class="webui-empty">
                <div class="empty-glyph">UI</div>
                <strong>{{ t('parsing.webui.notConfigured') }}</strong>
                <n-button type="primary" secondary @click="activeTab = 'settings'">{{ t('parsing.webui.configure') }}</n-button>
              </div>
            </div>
          </n-tab-pane>
        </n-tabs>
      </div>
    </n-spin>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import {
  NAlert, NButton, NCheckbox, NInput, NInputNumber, NSelect, NSpin, NSwitch, NTabPane, NTabs, useMessage,
} from 'naive-ui';
import { t } from '@/composables/i18n';
import {
  fetchParsingSettings,
  runParsingWorkbench,
  updateParsingSettings,
  type ParsingSettings,
  type ParsingWorkbenchResult,
} from '@/api/parsing';

const message = useMessage();
const loading = ref(true);
const loadError = ref('');
const saving = ref(false);
const activeTab = ref('workbench');
const settings = ref<ParsingSettings | null>(null);
const fileInput = ref<HTMLInputElement | null>(null);
const selectedFile = ref<File | null>(null);
const workbenchParser = ref('auto');
const parsing = ref(false);
const result = ref<ParsingWorkbenchResult | null>(null);
const resultError = ref('');
const elapsedMs = ref(0);

const providerOptions = [
  { label: t('parsing.workbench.providerDocling'), value: 'docling' },
  { label: t('parsing.workbench.providerMineruApi'), value: 'mineru_api' },
  { label: t('parsing.workbench.providerSelfHosted'), value: 'mineru_self_hosted' },
  { label: t('parsing.workbench.providerAuto'), value: 'auto' },
];
const parserOptions = [
  { label: t('parsing.workbench.providerAuto'), value: 'auto' },
  { label: t('parsing.workbench.providerDocling'), value: 'docling' },
  { label: t('parsing.workbench.providerMineruApi'), value: 'mineru_api' },
  { label: t('parsing.workbench.providerSelfHosted'), value: 'mineru_self_hosted' },
];
const modelVersionOptions = [
  { label: 'vlm（推荐）', value: 'vlm' },
  { label: 'pipeline', value: 'pipeline' },
  { label: 'MinerU-HTML', value: 'MinerU-HTML' },
];
const languageOptions = [
  { label: '中文 ch', value: 'ch' },
  { label: 'English en', value: 'en' },
  { label: '日本語 japan', value: 'japan' },
];
const ocrOptions = [
  { label: 'auto', value: 'auto' },
  { label: 'txt（不启用 OCR）', value: 'txt' },
  { label: 'ocr（强制 OCR）', value: 'ocr' },
];
const tierOptions = [
  { label: 'auto', value: 'auto' },
  { label: 'flash', value: 'flash' },
  { label: 'basic', value: 'basic' },
  { label: 'standard', value: 'standard' },
  { label: 'advanced', value: 'advanced' },
];

const structuredJson = computed(() => {
  if (!result.value) return '';
  try { return JSON.stringify(result.value.raw ?? {}, null, 2); } catch { return String(result.value.raw); }
});

const fallbackInfo = computed(() => {
  const fallback = result.value?.raw?.parserFallback;
  if (!fallback || !fallback.used) return '';
  return [fallback.primary, fallback.primaryError].filter(Boolean).join(' → ');
});

function errorText(error: any): string {
  const detail = error?.response?.data?.detail;
  if (typeof detail === 'string' && detail) return detail;
  if (Array.isArray(detail)) return detail.map((item: any) => item?.msg || JSON.stringify(item)).join('; ');
  if (detail && typeof detail === 'object') return detail.message || JSON.stringify(detail);
  return error?.message || String(error);
}

function fileSize(bytes: number): string {
  if (bytes < 1024) return bytes + ' B';
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB';
  return (bytes / 1024 / 1024).toFixed(1) + ' MB';
}

function formatTime(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString(undefined, { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });
}

async function loadAll(): Promise<void> {
  loading.value = true;
  loadError.value = '';
  try {
    settings.value = await fetchParsingSettings();
  } catch (error: any) {
    loadError.value = t('parsing.settings.loadFailed', { reason: errorText(error) });
  } finally {
    loading.value = false;
  }
}

function handleTab(name: string | number): void {
  activeTab.value = String(name);
}

async function saveSettings(): Promise<void> {
  if (!settings.value || saving.value) return;
  saving.value = true;
  try {
    const saved = await updateParsingSettings(settings.value);
    settings.value = saved;
    message.success(t('parsing.settings.saved'));
  } catch (error: any) {
    message.error(t('parsing.settings.actionFailed', { reason: errorText(error) }));
  } finally {
    saving.value = false;
  }
}

function chooseFile(): void {
  fileInput.value?.click();
}

function onFileChange(event: Event): void {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0] || null;
  if (file) {
    selectedFile.value = file;
    resultError.value = '';
  }
  input.value = '';
}

function onDrop(event: DragEvent): void {
  const file = event.dataTransfer?.files?.[0] || null;
  if (file) {
    selectedFile.value = file;
    resultError.value = '';
  }
}

async function parseNow(): Promise<void> {
  if (!selectedFile.value || parsing.value) return;
  parsing.value = true;
  resultError.value = '';
  result.value = null;
  const started = performance.now();
  try {
    const response = await runParsingWorkbench(selectedFile.value, workbenchParser.value === 'auto' ? '' : workbenchParser.value);
    result.value = response;
    elapsedMs.value = Math.round(performance.now() - started);
  } catch (error: any) {
    resultError.value = errorText(error);
  } finally {
    parsing.value = false;
  }
}

onMounted(loadAll);
</script>

<style scoped>
.parsing-page { display: flex; flex-direction: column; gap: 14px; max-width: 1700px; margin: 0 auto; padding: 2px 2px 36px; }
.parsing-hero { display: flex; align-items: center; justify-content: space-between; gap: 18px; border-radius: 18px; padding: 18px 22px; color: #fff; background: radial-gradient(740px 250px at 88% -30%, rgba(103, 205, 177, .32), transparent 60%), linear-gradient(120deg, #14243a, #1d3550); box-shadow: 0 14px 38px rgba(22, 43, 61, .17); }
.hero-eyebrow { font-size: 9px; letter-spacing: .22em; font-weight: 760; color: #9fd8cd; margin-bottom: 4px; }
.parsing-hero h1 { margin: 0; font-size: 23px; letter-spacing: -.01em; }
.parsing-hero p { margin: 5px 0 0; max-width: 800px; font-size: 12px; line-height: 1.55; color: #c3d7d7; }
.hero-actions { display: flex; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: 6px; }
.hero-actions :deep(.n-button) { background: rgba(255,255,255,.1) !important; color: #eef5ff !important; border: 1px solid rgba(255,255,255,.24) !important; }
.hero-actions :deep(.n-button:hover) { background: rgba(255,255,255,.18) !important; }
.hero-chip { font-size: 9px; font-weight: 700; padding: 4px 8px; border-radius: 999px; background: rgba(255,255,255,.1); border: 1px solid rgba(255,255,255,.15); color: #dcefff; white-space: nowrap; }
.hero-chip.mineru { color: #b8f2de; border-color: rgba(129, 224, 193, .25); }
.load-alert { border-radius: 11px; }
.studio-card { border: 1px solid #dfe6f0; background: #fff; border-radius: 16px; padding: 4px 14px 14px; box-shadow: 0 10px 30px rgba(24, 40, 73, .05); }
.studio-card :deep(.n-tabs-nav) { margin-bottom: 4px; }
.workbench-grid { display: grid; grid-template-columns: 360px minmax(0, 1fr); gap: 14px; padding-top: 8px; }
.control-panel { display: flex; flex-direction: column; gap: 11px; border: 1px solid #e1e8f1; border-radius: 13px; padding: 14px; background: linear-gradient(160deg, #fafdff, #fff); align-self: start; }
.panel-kicker { font-size: 9px; letter-spacing: .16em; font-weight: 760; color: #7e9ba0; margin-bottom: 3px; font-family: ui-monospace, Consolas, monospace; }
.control-panel h2, .result-head h2, .settings-head h2, .webui-head h2 { margin: 0; font-size: 15px; color: #1b2d47; }
.panel-hint { margin: 5px 0 0; font-size: 11px; line-height: 1.55; color: #7c8ea6; max-width: 820px; }
.file-picker { position: relative; display: flex; flex-direction: column; align-items: center; gap: 5px; border: 1px dashed #b9cbe0; border-radius: 12px; background: #f8fbff; padding: 16px 12px; text-align: center; color: #3f5579; }
.file-picker.chosen { border-style: solid; border-color: #a8cdbf; background: #f4fbf8; }
.native-file { position: absolute; width: 1px; height: 1px; opacity: 0; pointer-events: none; }
.file-mark { display: grid; place-items: center; width: 33px; height: 33px; border-radius: 10px; background: #1f3a53; color: #fff; font-size: 10px; font-weight: 760; }
.file-name { font-size: 12px; word-break: break-all; }
.file-meta { font-size: 9px; color: #8698b0; }
.field { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.field-label { font-size: 10px; font-weight: 700; color: #586b89; }
.field-hint { font-size: 9px; line-height: 1.45; color: #8d9db2; }
.limit-note { margin: 0; font-size: 9px; line-height: 1.5; color: #93a1b5; }
.result-error { border: 1px solid #f1c3bc; border-radius: 10px; padding: 9px 10px; background: #fff5f3; color: #9f2c22; font-size: 11px; line-height: 1.5; word-break: break-word; }
.result-error p { margin: 3px 0 0; }
.result-panel { min-width: 0; display: flex; flex-direction: column; gap: 10px; }
.result-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.elapsed { font-size: 10px; color: #6d8299; font-family: ui-monospace, Consolas, monospace; background: #f1f5fa; border-radius: 999px; padding: 3px 8px; }
.result-stats { display: grid; grid-template-columns: 1.7fr repeat(4, minmax(0, 1fr)); gap: 6px; }
.stat-card { display: flex; flex-direction: column; gap: 1px; border: 1px solid #e1e8f1; border-radius: 9px; padding: 7px 8px; background: #f9fbfd; min-width: 0; }
.stat-card span { font-size: 9px; color: #8292a9; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.stat-card b { font-size: 14px; color: #223858; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.stat-card.parser-stat b { font-size: 12px; font-family: ui-monospace, Consolas, monospace; }
.fallback-alert { border: 1px solid #f0d7af; border-radius: 8px; padding: 6px 8px; background: #fffaf2; color: #8e5d17; font-size: 10px; line-height: 1.45; word-break: break-word; }
.result-tabs { border: 1px solid #e1e8f1; border-radius: 11px; overflow: hidden; }
.result-tab-head { display: flex; background: #f6f9fc; border-bottom: 1px solid #e3eaf2; }
.tab-label { flex: 1; text-align: center; font-size: 10px; font-weight: 700; padding: 7px; }
.tab-label.markdown { color: #314e7b; border-right: 1px solid #e3eaf2; }
.tab-label.raw { color: #516782; }
.code-view { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); min-height: 360px; max-height: 560px; }
.code-block { min-width: 0; overflow: auto; }
.code-block + .code-block { border-left: 1px solid #e3eaf2; }
.code-block pre { margin: 0; padding: 12px; white-space: pre-wrap; word-break: break-word; font-size: 10.5px; line-height: 1.62; font-family: ui-monospace, 'SFMono-Regular', Consolas, monospace; color: #2f4866; }
.markdown-view { background: #fff; }
.raw-view { background: #172235; }
.raw-view pre { color: #cdd9ec; }
.result-empty, .webui-empty { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px; min-height: 340px; border: 1px dashed #d4dfec; border-radius: 13px; color: #8494aa; text-align: center; font-size: 12px; }
.result-empty p { margin: 0; max-width: 340px; line-height: 1.5; }
.empty-glyph { display: grid; place-items: center; width: 46px; height: 46px; border-radius: 13px; background: #203953; color: #fff; font-family: ui-monospace, Consolas, monospace; font-size: 13px; font-weight: 760; }
.settings-wrap { display: flex; flex-direction: column; gap: 12px; padding-top: 8px; }
.settings-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; }
.routing-card { border: 1px solid #e0e8f1; border-radius: 12px; padding: 12px; background: #fafcff; }
.routing-fields { display: grid; grid-template-columns: minmax(220px, 1fr) minmax(260px, 1.3fr); gap: 14px; align-items: end; }
.switch-field { display: flex; align-items: center; justify-content: space-between; gap: 12px; border-left: 1px solid #e6edf5; padding-left: 14px; }
.switch-field span { display: flex; flex-direction: column; gap: 2px; }
.switch-field strong { font-size: 11px; color: #3c5373; }
.switch-field em { font-style: normal; font-size: 9px; color: #8d9cb1; line-height: 1.4; }
.provider-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.provider-card { border: 1px solid #dfe8f1; border-radius: 13px; padding: 13px; background: #fff; }
.provider-card.api-card { border-top: 3px solid #4f7fda; }
.provider-card.self-card { border-top: 3px solid #2c9a82; }
.provider-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; margin-bottom: 10px; }
.provider-kicker { font-size: 8px; letter-spacing: .14em; font-weight: 760; color: #8a9ab0; font-family: ui-monospace, Consolas, monospace; margin-bottom: 2px; }
.provider-head h3, .webui-config-card h3 { margin: 0; font-size: 13px; color: #213552; }
.mini-switch { display: inline-flex; align-items: center; gap: 6px; font-size: 10px; color: #5e7290; white-space: nowrap; }
.provider-form { display: flex; flex-direction: column; gap: 9px; }
.inline-fields { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
.toggle-row { display: flex; align-items: flex-end; flex-wrap: wrap; gap: 12px; padding-top: 2px; }
.field.compact { flex: 0 0 115px; }
.key-state { font-size: 9px; color: #9a7a4a; }
.key-state.configured { color: #18775e; }
.webui-config-card { display: grid; grid-template-columns: minmax(0, 1.1fr) minmax(260px, .9fr); gap: 16px; align-items: center; border: 1px solid #e0e8f1; border-radius: 12px; padding: 12px; background: linear-gradient(130deg, #fbfcff, #fff); }
.webui-input { align-self: center; }
.settings-foot { display: flex; align-items: center; justify-content: space-between; font-size: 9px; color: #8a9ab0; padding-top: 2px; }
.webui-pane { display: flex; flex-direction: column; gap: 10px; padding-top: 8px; }
.webui-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; }
.webui-actions { flex: none; }
.external-link { display: inline-flex; align-items: center; padding: 6px 10px; border: 1px solid #ccd9ea; border-radius: 8px; background: #fff; color: #31528a; font-size: 10px; font-weight: 650; text-decoration: none; }
.external-link:hover { border-color: #7c9fd9; background: #f4f8ff; }
.webui-frame-wrap { border: 1px solid #dbe4ef; border-radius: 12px; overflow: hidden; background: #f7f9fc; }
.webui-frame { display: block; width: 100%; height: calc(100vh - 370px); min-height: 520px; border: 0; background: #fff; }
.webui-empty { min-height: 360px; gap: 10px; }
@media (max-width: 1100px) {
  .workbench-grid { grid-template-columns: 1fr; }
  .provider-grid, .webui-config-card { grid-template-columns: 1fr; }
  .routing-fields { grid-template-columns: 1fr; }
  .switch-field { border-left: 0; padding-left: 0; border-top: 1px solid #e6edf5; padding-top: 10px; }
}
@media (max-width: 720px) {
  .parsing-hero { align-items: flex-start; flex-direction: column; }
  .result-stats { grid-template-columns: 1fr 1fr; }
  .code-view { grid-template-columns: 1fr; }
  .code-block + .code-block { border-left: 0; border-top: 1px solid #e3eaf2; }
  .inline-fields { grid-template-columns: 1fr; }
}
</style>
