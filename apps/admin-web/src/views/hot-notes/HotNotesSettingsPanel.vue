<template>
  <div class="hn-settings-panel">
    <n-alert v-if="notice" :type="notice.type" closable class="hn-settings-notice" @close="notice = null">
      {{ notice.text }}
    </n-alert>

    <div v-if="loading" class="hn-settings-loading">
      <n-spin size="medium" />
      <span>{{ t('hotNotes.loading') }}</span>
    </div>
    <div v-else-if="loadError" class="hn-settings-loading hn-settings-load-error">
      <n-alert type="error" :title="loadError" />
      <n-button secondary @click="emit('retry')">
        <template #icon><n-icon><RefreshOutline /></n-icon></template>
        {{ t('hotNotes.detail.retry') }}
      </n-button>
    </div>
    <template v-else>
      <p class="hn-settings-lead">{{ t('hotNotes.settings.lead') }}</p>

      <section class="hn-settings-section">
        <header class="hn-settings-section-head">
          <span class="hn-settings-section-icon"><n-icon><ShieldCheckmarkOutline /></n-icon></span>
          <h3>{{ t('hotNotes.settings.connectionTitle') }}</h3>
        </header>
        <label class="hn-field">
          <span class="hn-field-label">
            {{ t('hotNotes.settings.cookie') }}
            <span v-if="settings?.cookieConfigured" class="hn-configured-pill">
              {{ t('hotNotes.settings.cookieConfigured', { masked: settings.cookieMasked }) }}
            </span>
          </span>
          <n-input
            v-model:value="form.cookie"
            type="textarea"
            :autosize="{ minRows: 3, maxRows: 5 }"
            :maxlength="12000"
            :disabled="form.clearCookie || saving"
            :placeholder="t('hotNotes.settings.cookiePlaceholder')"
          />
          <span class="hn-field-hint">{{ t('hotNotes.settings.cookieHint') }}</span>
        </label>
        <n-checkbox v-model:checked="form.clearCookie" :disabled="saving">
          {{ t('hotNotes.settings.clearCookie') }}
        </n-checkbox>
        <label class="hn-field">
          <span class="hn-field-label">{{ t('hotNotes.settings.signUrl') }}</span>
          <n-input v-model:value="form.signUrl" :disabled="saving" :placeholder="t('hotNotes.settings.signUrlPlaceholder')" />
          <span class="hn-field-hint">{{ t('hotNotes.settings.signHint') }}</span>
        </label>
        <label class="hn-field">
          <span class="hn-field-label">{{ t('hotNotes.settings.proxyUrl') }}</span>
          <n-input v-model:value="form.proxyUrl" :disabled="saving" :placeholder="t('hotNotes.settings.proxyUrlPlaceholder')" />
        </label>
      </section>

      <section class="hn-settings-section">
        <header class="hn-settings-section-head">
          <span class="hn-settings-section-icon"><n-icon><SettingsOutline /></n-icon></span>
          <h3>{{ t('hotNotes.settings.pacingTitle') }}</h3>
        </header>
        <div class="hn-settings-grid">
          <label class="hn-field">
            <span class="hn-field-label">{{ t('hotNotes.settings.timeout') }}</span>
            <n-input-number v-model:value="form.requestTimeoutSeconds" :min="3" :max="120" :precision="0" :disabled="saving" style="width: 100%" />
          </label>
          <label class="hn-field">
            <span class="hn-field-label">{{ t('hotNotes.settings.delay') }}</span>
            <n-input-number v-model:value="form.requestDelaySeconds" :min="0" :max="60" :precision="1" :step="0.5" :disabled="saving" style="width: 100%" />
          </label>
          <label class="hn-field">
            <span class="hn-field-label">{{ t('hotNotes.settings.maxNotes') }}</span>
            <n-input-number v-model:value="form.maxSearchNotes" :min="1" :max="20" :precision="0" :disabled="saving" style="width: 100%" />
          </label>
        </div>
      </section>

      <n-button type="primary" size="large" block :loading="saving" :disabled="saving" @click="saveSettings">
        <template #icon><n-icon><SaveOutline /></n-icon></template>
        {{ saving ? t('hotNotes.settings.saving') : t('hotNotes.settings.save') }}
      </n-button>
    </template>
  </div>
</template>

<script setup lang="ts">
import { reactive, ref, watch } from 'vue';
import { NAlert, NButton, NCheckbox, NIcon, NInput, NInputNumber, NSpin } from 'naive-ui';
import { RefreshOutline, SaveOutline, SettingsOutline, ShieldCheckmarkOutline } from '@vicons/ionicons5';
import { t } from '@/composables/i18n';
import { updateHotNotesSettings, type HotNotesSettings } from '@/api/hot-notes';
import { hotNotesErrorText } from './hotNotesError';

const props = defineProps<{ settings: HotNotesSettings | null; loading: boolean; loadError: string }>();
const emit = defineEmits<{ (e: 'saved', settings: HotNotesSettings): void; (e: 'retry'): void }>();

type PanelNotice = { type: 'success' | 'error' | 'warning' | 'info'; text: string };
const notice = ref<PanelNotice | null>(null);
const saving = ref(false);
const form = reactive<{
  cookie: string;
  clearCookie: boolean;
  signUrl: string;
  proxyUrl: string;
  requestTimeoutSeconds: number | null;
  requestDelaySeconds: number | null;
  maxSearchNotes: number | null;
}>({
  cookie: '', clearCookie: false, signUrl: '', proxyUrl: '',
  requestTimeoutSeconds: 15, requestDelaySeconds: 3, maxSearchNotes: 10,
});

function applySettings(settings: HotNotesSettings) {
  form.cookie = '';
  form.clearCookie = false;
  form.signUrl = settings.signUrl || '';
  form.proxyUrl = settings.proxyUrl || '';
  form.requestTimeoutSeconds = settings.requestTimeoutSeconds;
  form.requestDelaySeconds = settings.requestDelaySeconds;
  form.maxSearchNotes = settings.maxSearchNotes;
}

watch(() => props.settings, (value) => { if (value) applySettings(value); }, { immediate: true });

async function saveSettings() {
  if (saving.value) return;
  notice.value = null;
  const signUrl = form.signUrl.trim();
  if (!signUrl) {
    notice.value = { type: 'error', text: t('hotNotes.settings.signRequired') };
    return;
  }
  const cookie = form.clearCookie ? '' : form.cookie.trim();
  if (!form.clearCookie && !cookie && !props.settings?.cookieConfigured) {
    notice.value = { type: 'error', text: t('hotNotes.settings.cookieRequired') };
    return;
  }
  saving.value = true;
  try {
    const saved = await updateHotNotesSettings({
      cookie,
      clearCookie: form.clearCookie,
      signUrl,
      proxyUrl: form.proxyUrl.trim(),
      requestTimeoutSeconds: form.requestTimeoutSeconds ?? 15,
      requestDelaySeconds: form.requestDelaySeconds ?? 3,
      maxSearchNotes: form.maxSearchNotes ?? 10,
    });
    applySettings(saved);
    emit('saved', saved);
    notice.value = { type: 'success', text: t('hotNotes.settings.saved') };
  } catch (error) {
    notice.value = { type: 'error', text: hotNotesErrorText(error) };
  } finally {
    saving.value = false;
  }
}
</script>

<style scoped>
.hn-settings-panel { display: flex; flex-direction: column; gap: 16px; }
.hn-settings-notice { margin-bottom: 0; }
.hn-settings-loading { min-height: 220px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 12px; color: #8c776c; }
.hn-settings-load-error { align-items: stretch; }
.hn-settings-lead { margin: 0; color: #7d675b; font-size: 13px; line-height: 1.75; }
.hn-settings-section { padding: 18px; border: 1px solid #f0e5dc; border-radius: 18px; background: linear-gradient(180deg, #fffefc 0%, #fefaf5 100%); display: flex; flex-direction: column; gap: 13px; }
.hn-settings-section-head { display: flex; align-items: center; gap: 9px; }
.hn-settings-section-head h3 { margin: 0; font-size: 14px; font-weight: 700; color: #3a261d; letter-spacing: 0.01em; }
.hn-settings-section-icon { display: inline-grid; place-items: center; width: 26px; height: 26px; border-radius: 9px; background: #ffe9e1; color: #c7503e; font-size: 15px; }
.hn-field { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
.hn-field-label { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; color: #564136; font-size: 12px; font-weight: 700; letter-spacing: 0.01em; }
.hn-field-hint { color: #a08b7f; font-size: 11px; line-height: 1.55; }
.hn-configured-pill { display: inline-flex; padding: 1px 8px; border-radius: 999px; background: #e8f5eb; color: #3a7a4f; font-size: 10px; font-weight: 600; letter-spacing: 0; max-width: 100%; overflow-wrap: anywhere; }
.hn-settings-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; }
@media (max-width: 560px) { .hn-settings-grid { grid-template-columns: 1fr; } }
</style>
