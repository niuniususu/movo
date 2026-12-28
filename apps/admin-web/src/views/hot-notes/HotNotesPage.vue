<template>
  <n-config-provider :theme-overrides="themeOverrides">
    <div class="hn-page">
      <header class="hn-hero">
        <div class="hn-hero-copy">
          <span class="hn-eyebrow"><span class="hn-eyebrow-dot" aria-hidden="true"></span>{{ t('hotNotes.eyebrow') }}</span>
          <h1>{{ t('hotNotes.title') }}</h1>
          <p class="hn-hero-sub">{{ t('hotNotes.subtitle') }}</p>
          <div class="hn-hero-pills">
            <span><n-icon><LinkOutline /></n-icon>{{ t('hotNotes.hero.pillLink') }}</span>
            <span><n-icon><SearchOutline /></n-icon>{{ t('hotNotes.hero.pillSearch') }}</span>
            <span><n-icon><ImagesOutline /></n-icon>{{ t('hotNotes.hero.pillAssets') }}</span>
          </div>
        </div>
        <div class="hn-hero-stats">
          <div class="hn-hero-stat"><strong>{{ notes.length }}</strong><span>{{ t('hotNotes.stats.saved') }}</span></div>
          <div class="hn-hero-stat"><strong>{{ totalImages }}</strong><span>{{ t('hotNotes.stats.images') }}</span></div>
          <div class="hn-hero-stat"><strong>{{ formatCount(totalInteractions) }}</strong><span>{{ t('hotNotes.stats.interactions') }}</span></div>
        </div>
      </header>

      <n-alert v-if="notice" :type="notice.type" closable class="hn-page-alert" @close="notice = null">
        {{ notice.text }}
      </n-alert>

      <div class="hn-layout">
        <section class="hn-workbench" :aria-label="t('hotNotes.workbench.title')">
          <header class="hn-workbench-head">
            <div>
              <span class="hn-overline">{{ t('hotNotes.workbench.step') }}</span>
              <h2>{{ t('hotNotes.workbench.title') }}</h2>
            </div>
            <n-tag size="small" round :bordered="false" :type="configured ? 'success' : 'warning'">
              {{ configured ? t('hotNotes.config.ready') : t('hotNotes.config.notReady') }}
            </n-tag>
          </header>

          <n-alert v-if="!settingsLoading && !configured" type="warning" class="hn-setup-alert">
            <div class="hn-setup-row">
              <p>{{ settingsError || t('hotNotes.config.hint') }}</p>
              <n-button size="small" secondary type="warning" @click="activeTab = 'settings'">
                <template #icon><n-icon><SettingsOutline /></n-icon></template>
                {{ t('hotNotes.config.go') }}
              </n-button>
            </div>
          </n-alert>

          <div class="hn-tabs" role="tablist" :aria-label="t('hotNotes.workbench.title')">
            <button id="hn-tab-link" type="button" role="tab" class="hn-tab" :class="{ active: activeTab === 'link' }" :aria-selected="activeTab === 'link'" aria-controls="hn-panel-link" @click="activeTab = 'link'">
              <n-icon><LinkOutline /></n-icon><span>{{ t('hotNotes.tabs.link') }}</span>
            </button>
            <button id="hn-tab-search" type="button" role="tab" class="hn-tab" :class="{ active: activeTab === 'search' }" :aria-selected="activeTab === 'search'" aria-controls="hn-panel-search" @click="activeTab = 'search'">
              <n-icon><SearchOutline /></n-icon><span>{{ t('hotNotes.tabs.search') }}</span>
            </button>
            <button id="hn-tab-settings" type="button" role="tab" class="hn-tab" :class="{ active: activeTab === 'settings' }" :aria-selected="activeTab === 'settings'" aria-controls="hn-panel-settings" @click="activeTab = 'settings'">
              <n-icon><SettingsOutline /></n-icon><span>{{ t('hotNotes.tabs.settings') }}</span>
            </button>
          </div>

          <div v-if="activeTab === 'link'" id="hn-panel-link" role="tabpanel" aria-labelledby="hn-tab-link" class="hn-panel">
            <p class="hn-panel-lead">{{ t('hotNotes.link.lead') }}</p>
            <label class="hn-field-block">
              <span class="hn-field-caption">{{ t('hotNotes.tabs.link') }}</span>
              <n-input
                v-model:value="linkText"
                type="textarea"
                :autosize="{ minRows: 4, maxRows: 7 }"
                :maxlength="4000"
                show-count
                :disabled="collectingLink"
                :placeholder="t('hotNotes.link.placeholder')"
                @keydown.ctrl.enter.prevent="submitLink"
              />
            </label>
            <div class="hn-options-row">
              <n-checkbox v-model:checked="downloadLink" :disabled="collectingLink">{{ t('hotNotes.downloadMedia') }}</n-checkbox>
              <span class="hn-hint">{{ t('hotNotes.downloadMediaHint') }}</span>
            </div>
            <n-button type="primary" size="large" block :loading="collectingLink" :disabled="collectingLink || !linkText.trim()" @click="submitLink">
              <template #icon><n-icon><CloudDownloadOutline /></n-icon></template>
              {{ collectingLink ? t('hotNotes.link.submitting') : t('hotNotes.link.submit') }}
            </n-button>
            <p class="hn-wait-hint">{{ t('hotNotes.link.wait') }}</p>
            <div v-if="linkResult" class="hn-link-result">
              <div class="hn-result-icon"><n-icon><CheckmarkCircleOutline /></n-icon></div>
              <div class="hn-result-text">
                <strong>{{ t('hotNotes.link.done') }}</strong>
                <span>{{ linkResult.note.title || t('hotNotes.untitled') }}</span>
                <p v-if="linkResult.duplicate">{{ t('hotNotes.link.duplicate') }}</p>
              </div>
              <n-button size="small" secondary type="primary" @click="openRecord(linkResult.note.id)">
                {{ t('hotNotes.link.view') }}
              </n-button>
            </div>
          </div>

          <div v-else-if="activeTab === 'search'" id="hn-panel-search" role="tabpanel" aria-labelledby="hn-tab-search" class="hn-panel">
            <p class="hn-panel-lead">{{ t('hotNotes.search.lead') }}</p>
            <label class="hn-field-block">
              <span class="hn-field-caption">{{ t('hotNotes.search.keyword') }}</span>
              <n-input
                v-model:value="searchForm.keyword"
                size="large"
                clearable
                :maxlength="100"
                :disabled="searching"
                :placeholder="t('hotNotes.search.placeholder')"
                @keydown.enter.prevent="submitSearch"
              >
                <template #prefix><n-icon><SearchOutline /></n-icon></template>
              </n-input>
            </label>
            <div class="hn-search-grid">
              <label class="hn-field-block">
                <span class="hn-field-caption">{{ t('hotNotes.search.sort') }}</span>
                <n-select v-model:value="searchForm.sort" :options="sortOptions" :disabled="searching" />
              </label>
              <label class="hn-field-block">
                <span class="hn-field-caption">{{ t('hotNotes.search.noteType') }}</span>
                <n-select v-model:value="searchForm.noteType" :options="noteTypeOptions" :disabled="searching" />
              </label>
              <label class="hn-field-block">
                <span class="hn-field-caption">{{ t('hotNotes.search.limit') }}</span>
                <n-input-number v-model:value="searchForm.limit" :min="1" :max="20" :precision="0" :disabled="searching" style="width: 100%" />
              </label>
            </div>
            <p class="hn-hint">{{ t('hotNotes.search.limitHint') }}</p>
            <div class="hn-options-row">
              <n-checkbox v-model:checked="downloadSearch" :disabled="searching">{{ t('hotNotes.downloadMedia') }}</n-checkbox>
              <span class="hn-hint">{{ t('hotNotes.downloadMediaHint') }}</span>
            </div>
            <n-button type="primary" size="large" block :loading="searching" :disabled="searching || !searchForm.keyword.trim()" @click="submitSearch">
              <template #icon><n-icon><SparklesOutline /></n-icon></template>
              {{ searching ? t('hotNotes.search.submitting') : t('hotNotes.search.submit') }}
            </n-button>
            <p class="hn-wait-hint">{{ t('hotNotes.search.wait') }}</p>
            <div v-if="searchJob" class="hn-job">
              <div class="hn-job-head">
                <span>{{ t('hotNotes.job.title') }}</span>
                <span v-if="searchJob.limit < searchJob.requested" class="hn-job-cap">{{ t('hotNotes.job.limited', { count: searchJob.limit }) }}</span>
              </div>
              <div class="hn-job-stats">
                <div class="hn-job-stat"><strong>{{ searchJob.searchReturned }}</strong><span>{{ t('hotNotes.job.searchReturned') }}</span></div>
                <div class="hn-job-stat"><strong>{{ searchJob.collected }}</strong><span>{{ t('hotNotes.job.collected') }}</span></div>
                <div class="hn-job-stat"><strong>{{ searchJob.created }}</strong><span>{{ t('hotNotes.job.created') }}</span></div>
                <div class="hn-job-stat"><strong>{{ searchJob.updated }}</strong><span>{{ t('hotNotes.job.updated') }}</span></div>
                <div class="hn-job-stat"><strong>{{ searchJob.failed }}</strong><span>{{ t('hotNotes.job.failed') }}</span></div>
              </div>
              <p v-if="searchJob.searchReturned === 0" class="hn-job-empty">{{ t('hotNotes.job.noResults') }}</p>
              <div v-if="searchJob.failures.length" class="hn-job-failures">
                <span class="hn-job-failures-title">{{ t('hotNotes.job.failures') }}</span>
                <ul>
                  <li v-for="failure in searchJob.failures" :key="failure.noteId">
                    <span class="hn-fail-title">{{ failure.title || failure.noteId }}</span>
                    <span class="hn-fail-code">{{ hotNotesCodeText(failure.code, failure.message) }}</span>
                  </li>
                </ul>
              </div>
            </div>
          </div>

          <div v-else id="hn-panel-settings" role="tabpanel" aria-labelledby="hn-tab-settings" class="hn-panel">
            <HotNotesSettingsPanel
              :settings="settings"
              :loading="settingsLoading"
              :load-error="settingsError"
              @saved="onSettingsSaved"
              @retry="loadSettings"
            />
          </div>
        </section>

        <HotNoteLibrary
          :notes="notes"
          :loading="notesLoading"
          :error="notesError"
          @refresh="loadNotes"
          @open="openRecord"
        />
      </div>

      <footer class="hn-compliance">
        <span class="hn-compliance-icon"><n-icon><ShieldCheckmarkOutline /></n-icon></span>
        <p><strong>{{ t('hotNotes.complianceTitle') }}</strong>{{ t('hotNotes.compliance') }}</p>
      </footer>

      <HotNoteDetailDrawer v-model:show="detailOpen" :record-id="detailRecordId" @deleted="onDeleted" />
    </div>
  </n-config-provider>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue';
import {
  NAlert, NButton, NCheckbox, NConfigProvider, NIcon, NInput, NInputNumber, NSelect, NTag,
  type GlobalThemeOverrides, type SelectOption,
} from 'naive-ui';
import {
  CheckmarkCircleOutline, CloudDownloadOutline, ImagesOutline, LinkOutline, SearchOutline, SettingsOutline,
  ShieldCheckmarkOutline, SparklesOutline,
} from '@vicons/ionicons5';
import { t } from '@/composables/i18n';
import {
  fetchHotNotes, fetchHotNotesSettings, ingestHotNoteLink, searchHotNotes, type HotNote, type HotNotesNoteType,
  type HotNotesSettings, type HotNotesSort, type SearchJob,
} from '@/api/hot-notes';
import HotNoteDetailDrawer from './HotNoteDetailDrawer.vue';
import HotNoteLibrary from './HotNoteLibrary.vue';
import HotNotesSettingsPanel from './HotNotesSettingsPanel.vue';
import { hotNotesCodeText, hotNotesErrorText } from './hotNotesError';
import { downloadedImageCount, formatCount, totalInteractions as sumNoteInteractions } from './hotNotesFormat';

type WorkbenchTab = 'link' | 'search' | 'settings';
type PageNotice = { type: 'success' | 'error' | 'warning' | 'info'; text: string };

const themeOverrides: GlobalThemeOverrides = {
  common: {
    primaryColor: '#e52e4c',
    primaryColorHover: '#f14b63',
    primaryColorPressed: '#c31f3b',
    primaryColorSuppl: '#e52e4c',
    borderRadius: '12px',
  },
  Button: { fontWeight: '600', heightLarge: '44px' },
};

const activeTab = ref<WorkbenchTab>('link');
const notice = ref<PageNotice | null>(null);
const settings = ref<HotNotesSettings | null>(null);
const settingsLoading = ref(true);
const settingsError = ref('');
const notes = ref<HotNote[]>([]);
const notesLoading = ref(true);
const notesError = ref('');

const linkText = ref('');
const downloadLink = ref(true);
const collectingLink = ref(false);
const linkResult = ref<{ note: HotNote; duplicate: boolean } | null>(null);

const searchForm = reactive<{
  keyword: string;
  sort: HotNotesSort;
  noteType: HotNotesNoteType;
  limit: number | null;
}>({ keyword: '', sort: 'popular', noteType: 'image', limit: 10 });
const downloadSearch = ref(true);
const searching = ref(false);
const searchJob = ref<SearchJob | null>(null);

const detailOpen = ref(false);
const detailRecordId = ref('');

const configured = computed(() => Boolean(settings.value?.cookieConfigured && settings.value?.signUrl));
const totalImages = computed(() => notes.value.reduce((sum, note) => sum + downloadedImageCount(note), 0));
const totalInteractions = computed(() => notes.value.reduce((sum, note) => sum + sumNoteInteractions(note), 0));
const sortOptions = computed<SelectOption[]>(() => [
  { label: t('hotNotes.sort.popular'), value: 'popular' },
  { label: t('hotNotes.sort.general'), value: 'general' },
  { label: t('hotNotes.sort.latest'), value: 'latest' },
]);
const noteTypeOptions = computed<SelectOption[]>(() => [
  { label: t('hotNotes.noteType.image'), value: 'image' },
  { label: t('hotNotes.noteType.all'), value: 'all' },
  { label: t('hotNotes.noteType.video'), value: 'video' },
]);

async function loadSettings() {
  settingsLoading.value = true;
  settingsError.value = '';
  try {
    settings.value = await fetchHotNotesSettings();
  } catch (error) {
    settingsError.value = hotNotesErrorText(error);
  } finally {
    settingsLoading.value = false;
  }
}

async function loadNotes() {
  notesLoading.value = true;
  notesError.value = '';
  try {
    notes.value = await fetchHotNotes(100);
  } catch (error) {
    notesError.value = hotNotesErrorText(error);
  } finally {
    notesLoading.value = false;
  }
}

function onSettingsSaved(saved: HotNotesSettings) {
  settings.value = saved;
  settingsError.value = '';
}

function openRecord(recordId: string) {
  detailRecordId.value = recordId;
  detailOpen.value = true;
}

async function onDeleted(note: HotNote) {
  notice.value = { type: 'success', text: `${t('hotNotes.detail.deleted')} · ${note.title || t('hotNotes.untitled')}` };
  await loadNotes();
}

async function submitLink() {
  if (collectingLink.value) return;
  const text = linkText.value.trim();
  if (!text) return;
  collectingLink.value = true;
  notice.value = null;
  linkResult.value = null;
  try {
    const result = await ingestHotNoteLink({ text, downloadMedia: downloadLink.value });
    linkResult.value = result;
    const title = result.note.title || t('hotNotes.untitled');
    notice.value = {
      type: 'success',
      text: t(result.duplicate ? 'hotNotes.notice.linkRefreshed' : 'hotNotes.notice.linkSaved', { title }),
    };
    linkText.value = '';
    await loadNotes();
  } catch (error) {
    notice.value = { type: 'error', text: hotNotesErrorText(error) };
  } finally {
    collectingLink.value = false;
  }
}

async function submitSearch() {
  if (searching.value) return;
  const keyword = searchForm.keyword.trim();
  if (!keyword) return;
  searching.value = true;
  notice.value = null;
  searchJob.value = null;
  try {
    const result = await searchHotNotes({
      keyword,
      sort: searchForm.sort,
      noteType: searchForm.noteType,
      page: 1,
      limit: searchForm.limit ?? 10,
      downloadMedia: downloadSearch.value,
    });
    searchJob.value = result.job;
    if (result.job.collected > 0) {
      notice.value = {
        type: 'success',
        text: t('hotNotes.notice.searchSaved', { created: result.job.created, updated: result.job.updated }),
      };
    }
    await loadNotes();
  } catch (error) {
    notice.value = { type: 'error', text: hotNotesErrorText(error) };
  } finally {
    searching.value = false;
  }
}

onMounted(() => {
  void loadSettings();
  void loadNotes();
});
</script>

<style scoped>
.hn-page {
  min-height: calc(100vh - 58px);
  padding: 22px 24px 34px;
  color: #2f1e17;
  background:
    radial-gradient(circle at 8% 0%, rgba(255, 209, 192, 0.34), transparent 29%),
    radial-gradient(circle at 100% 22%, rgba(221, 210, 255, 0.28), transparent 26%),
    linear-gradient(180deg, #fbf5ef 0%, #f8f1ea 52%, #f6efe8 100%);
}
.hn-page > * { max-width: 1440px; margin-left: auto; margin-right: auto; }
.hn-hero { position: relative; overflow: hidden; display: flex; align-items: flex-end; justify-content: space-between; gap: 30px; padding: 32px 36px; border-radius: 30px; border: 1px solid #f2d7cb; background: radial-gradient(circle at 78% 8%, rgba(255, 255, 255, 0.72) 0%, transparent 30%), linear-gradient(122deg, #ffe9e1 0%, #fff7ed 52%, #f3edff 100%); box-shadow: 0 26px 58px -42px rgba(116, 48, 27, 0.5); }
.hn-hero::before { content: ''; position: absolute; right: -66px; top: -112px; width: 300px; height: 300px; border-radius: 50%; border: 38px solid rgba(255, 255, 255, 0.34); pointer-events: none; }
.hn-hero::after { content: ''; position: absolute; right: 20%; bottom: -88px; width: 170px; height: 170px; border-radius: 50%; background: radial-gradient(circle, rgba(255, 197, 166, 0.34), transparent 68%); pointer-events: none; }
.hn-hero-copy { position: relative; z-index: 1; min-width: 0; max-width: 790px; }
.hn-eyebrow { display: inline-flex; align-items: center; gap: 8px; color: #a15e4d; font-size: 11px; font-weight: 800; letter-spacing: 0.2em; }
.hn-eyebrow-dot { width: 6px; height: 6px; border-radius: 50%; background: #e52e4c; box-shadow: 0 0 0 4px rgba(229, 46, 76, 0.12); }
.hn-hero h1 { margin: 9px 0 11px; font-family: 'Noto Serif SC', 'Songti SC', 'STSong', 'Times New Roman', serif; font-size: clamp(34px, 4vw, 50px); line-height: 1.12; font-weight: 700; letter-spacing: -0.035em; color: #2b1712; }
.hn-hero-sub { margin: 0; max-width: 710px; color: #705749; font-size: 14px; line-height: 1.82; }
.hn-hero-pills { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 18px; }
.hn-hero-pills span { display: inline-flex; align-items: center; gap: 6px; padding: 5px 11px; border-radius: 999px; border: 1px solid rgba(255, 255, 255, 0.86); background: rgba(255, 252, 247, 0.62); color: #674b3d; font-size: 11px; font-weight: 600; box-shadow: 0 4px 15px -11px rgba(89, 45, 25, 0.4); }
.hn-hero-pills .n-icon { font-size: 13px; color: #c76653; }
.hn-hero-stats { position: relative; z-index: 1; flex: 0 0 auto; display: grid; grid-template-columns: repeat(3, minmax(88px, 1fr)); gap: 10px; }
.hn-hero-stat { display: flex; flex-direction: column; gap: 4px; padding: 13px 14px 12px; border-radius: 18px; border: 1px solid rgba(255, 255, 255, 0.9); background: rgba(255, 253, 249, 0.68); box-shadow: 0 12px 26px -23px rgba(81, 40, 22, 0.5); backdrop-filter: blur(10px); }
.hn-hero-stat strong { font-family: 'Noto Serif SC', 'Songti SC', 'Times New Roman', serif; font-size: 27px; line-height: 1.15; letter-spacing: -0.03em; color: #3a2118; font-variant-numeric: tabular-nums; }
.hn-hero-stat span { color: #8e7467; font-size: 10px; font-weight: 600; line-height: 1.35; white-space: nowrap; }
.hn-page-alert { margin-top: 16px; }
.hn-layout { display: grid; grid-template-columns: minmax(0, 415px) minmax(0, 1fr); gap: 20px; align-items: start; margin-top: 20px; }
.hn-workbench { min-width: 0; padding: 24px; border-radius: 26px; border: 1px solid #eee5dc; background: #fffdfa; box-shadow: 0 24px 55px -42px rgba(81, 45, 24, 0.42); }
.hn-workbench-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; margin-bottom: 15px; }
.hn-overline { display: block; color: #a07e6c; font-size: 10px; font-weight: 700; letter-spacing: 0.17em; text-transform: uppercase; }
.hn-workbench-head h2 { margin: 6px 0 0; font-family: 'Noto Serif SC', 'Songti SC', 'Times New Roman', serif; font-size: 25px; line-height: 1.3; font-weight: 700; letter-spacing: -0.03em; color: #2d1c15; }
.hn-setup-alert { margin-bottom: 14px; }
.hn-setup-row { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 10px 12px; }
.hn-setup-row p { flex: 1 1 180px; margin: 0; font-size: 12px; line-height: 1.65; }
.hn-tabs { display: flex; gap: 4px; padding: 4px; border-radius: 15px; background: #f7f1eb; }
.hn-tab { flex: 1 1 0; display: inline-flex; align-items: center; justify-content: center; gap: 5px; min-width: 0; padding: 9px 7px; border: none; border-radius: 11px; background: transparent; color: #8a766a; font: inherit; font-size: 12px; font-weight: 600; white-space: nowrap; cursor: pointer; transition: background 0.16s ease, color 0.16s ease, box-shadow 0.16s ease; }
.hn-tab:hover { color: #b23c43; }
.hn-tab.active { background: #fff; color: #c52d44; box-shadow: 0 5px 15px -9px rgba(101, 50, 30, 0.45); }
.hn-tab:focus-visible { outline: 2px solid rgba(229, 46, 76, 0.38); outline-offset: 1px; }
.hn-tab .n-icon { font-size: 14px; }
.hn-panel { display: flex; flex-direction: column; gap: 12px; padding-top: 16px; }
.hn-panel-lead { margin: 0; color: #7e675a; font-size: 13px; line-height: 1.75; }
.hn-field-block { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
.hn-field-caption { color: #594236; font-size: 11px; font-weight: 700; letter-spacing: 0.02em; }
.hn-options-row { display: flex; align-items: flex-start; flex-wrap: wrap; gap: 6px 12px; }
.hn-options-row .hn-hint { flex: 1 1 170px; }
.hn-hint { margin: 0; color: #a08b7f; font-size: 10px; line-height: 1.55; }
.hn-wait-hint { margin: 0; padding: 0 2px; color: #aa9588; font-size: 10px; line-height: 1.65; }
.hn-search-grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.14fr) 88px; gap: 9px; }
.hn-link-result { display: flex; align-items: flex-start; gap: 10px; padding: 12px; border-radius: 15px; border: 1px solid #d9eedf; background: #f5fbf6; }
.hn-result-icon { flex: 0 0 auto; display: inline-grid; place-items: center; width: 28px; height: 28px; border-radius: 50%; background: #e1f3e6; color: #2e8750; font-size: 17px; }
.hn-result-text { flex: 1 1 0; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.hn-result-text strong { color: #2c6d47; font-size: 11px; }
.hn-result-text span { color: #4c3529; font-size: 12px; font-weight: 600; line-height: 1.5; overflow-wrap: anywhere; }
.hn-result-text p { margin: 2px 0 0; color: #7d8f7f; font-size: 10px; line-height: 1.55; }
.hn-job { display: flex; flex-direction: column; gap: 11px; margin-top: 2px; padding: 15px; border-radius: 18px; border: 1px solid #f0e1d6; background: linear-gradient(180deg, #fff9f4 0%, #fffdfa 100%); }
.hn-job-head { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 7px; color: #5b3b2e; font-size: 12px; font-weight: 700; }
.hn-job-cap { padding: 2px 8px; border-radius: 999px; background: #ffefdf; color: #9b643f; font-size: 10px; font-weight: 600; }
.hn-job-stats { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 6px; }
.hn-job-stat { display: flex; flex-direction: column; gap: 3px; min-width: 0; padding: 8px 8px 7px; border-radius: 11px; border: 1px solid #f7e9df; background: rgba(255, 255, 255, 0.8); }
.hn-job-stat strong { color: #3b241a; font-size: 20px; line-height: 1.15; font-variant-numeric: tabular-nums; }
.hn-job-stat span { color: #9b8173; font-size: 9px; line-height: 1.3; white-space: nowrap; }
.hn-job-empty { margin: 0; padding: 9px 11px; border-radius: 10px; background: #fff3e9; color: #92694e; font-size: 11px; line-height: 1.65; }
.hn-job-failures { padding-top: 10px; border-top: 1px dashed #ecd8ca; }
.hn-job-failures-title { display: block; margin-bottom: 6px; color: #9a6952; font-size: 10px; font-weight: 700; }
.hn-job-failures ul { display: flex; flex-direction: column; gap: 5px; margin: 0; padding: 0; list-style: none; }
.hn-job-failures li { display: flex; align-items: flex-start; justify-content: space-between; gap: 9px; font-size: 10px; line-height: 1.55; }
.hn-fail-title { min-width: 0; overflow: hidden; color: #5d4437; font-weight: 600; text-overflow: ellipsis; white-space: nowrap; }
.hn-fail-code { flex: 0 1 auto; max-width: 64%; color: #b1604e; text-align: right; overflow-wrap: anywhere; }
.hn-compliance { display: flex; align-items: flex-start; gap: 11px; margin-top: 20px; padding: 15px 18px; border-radius: 18px; border: 1px solid #ebe1d8; background: rgba(255, 252, 247, 0.72); }
.hn-compliance-icon { flex: 0 0 auto; display: inline-grid; place-items: center; width: 29px; height: 29px; border-radius: 10px; background: #f2ece5; color: #7e6655; font-size: 16px; }
.hn-compliance p { margin: 0; color: #8b766a; font-size: 11px; line-height: 1.72; }
.hn-compliance strong { display: block; margin-bottom: 1px; color: #5b4335; font-size: 11px; }
:deep(.hn-workbench .n-button--primary-type) { box-shadow: 0 12px 24px -17px rgba(195, 31, 59, 0.7); }
@media (max-width: 1080px) {
  .hn-layout { grid-template-columns: 1fr; }
  .hn-hero { align-items: flex-start; }
}
@media (max-width: 760px) {
  .hn-page { padding: 14px 12px 26px; }
  .hn-hero { flex-direction: column; gap: 18px; padding: 23px 22px; border-radius: 24px; }
  .hn-hero-stats { width: 100%; grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .hn-layout { gap: 14px; margin-top: 14px; }
  .hn-workbench { padding: 18px; border-radius: 22px; }
  .hn-tab { font-size: 11px; padding: 9px 5px; }
}
@media (max-width: 520px) {
  .hn-hero h1 { font-size: 35px; }
  .hn-hero-stat strong { font-size: 23px; }
  .hn-hero-stat { padding: 11px 10px; }
  .hn-hero-stat span { font-size: 9px; }
  .hn-search-grid { grid-template-columns: 1fr 1fr; }
  .hn-search-grid > :last-child { grid-column: 1 / -1; }
  .hn-job-stats { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .hn-workbench-head h2 { font-size: 22px; }
}
</style>
