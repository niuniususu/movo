<template>
  <n-drawer v-model:show="visible" :width="720" placement="right">
    <n-drawer-content :title="drawerTitle" closable :native-scrollbar="false" :body-content-style="{ padding: '0' }">
      <div class="hnd-body">
        <div v-if="loading" class="hnd-state">
          <n-spin size="medium" />
          <span>{{ t('hotNotes.detail.loading') }}</span>
        </div>
        <div v-else-if="error" class="hnd-state hnd-state-error">
          <n-alert type="error" :title="error" />
          <n-button secondary @click="reload">{{ t('hotNotes.detail.retry') }}</n-button>
        </div>
        <template v-else-if="detailNote">
          <header class="hnd-hero">
            <div class="hnd-hero-top">
              <span class="hnd-source-badge" :class="`is-${sourceKind(detailNote.sources)}`">{{ sourceLabel(detailNote.sources) }}</span>
              <span class="hnd-note-type">{{ detailNote.noteType === 'video' ? t('hotNotes.noteType.video') : t('hotNotes.noteType.image') }}</span>
            </div>
            <h2>{{ detailNote.title || t('hotNotes.untitled') }}</h2>
            <div class="hnd-author-row">
              <span class="hnd-avatar" aria-hidden="true">{{ authorInitial(detailNote) }}</span>
              <span class="hnd-author-name">{{ detailNote.author?.nickname || t('hotNotes.unknownAuthor') }}</span>
              <span class="hnd-dot" aria-hidden="true">·</span>
              <span>{{ t('hotNotes.detail.lastCollectedAt') }} {{ formatDateTime(detailNote.lastCollectedAt) }}</span>
            </div>
            <div v-if="detailNote.tags?.length" class="hnd-tags">
              <span v-for="tag in detailNote.tags" :key="tag">#{{ tag }}</span>
            </div>
          </header>

          <div v-if="actionError" class="hnd-inline-alert">
            <n-alert type="error" :title="actionError" />
          </div>

          <div class="hnd-stats">
            <div class="hnd-stat">
              <span class="hnd-stat-label"><n-icon><HeartOutline /></n-icon>{{ t('hotNotes.detail.liked') }}</span>
              <strong>{{ formatCount(detailNote.stats?.liked) }}</strong>
            </div>
            <div class="hnd-stat">
              <span class="hnd-stat-label"><n-icon><BookmarkOutline /></n-icon>{{ t('hotNotes.detail.collected') }}</span>
              <strong>{{ formatCount(detailNote.stats?.collected) }}</strong>
            </div>
            <div class="hnd-stat">
              <span class="hnd-stat-label"><n-icon><ChatbubbleEllipsesOutline /></n-icon>{{ t('hotNotes.detail.commented') }}</span>
              <strong>{{ formatCount(detailNote.stats?.commented) }}</strong>
            </div>
            <div class="hnd-stat">
              <span class="hnd-stat-label"><n-icon><ShareSocialOutline /></n-icon>{{ t('hotNotes.detail.shared') }}</span>
              <strong>{{ formatCount(detailNote.stats?.shared) }}</strong>
            </div>
          </div>

          <section class="hnd-section">
            <h3>{{ t('hotNotes.detail.copy') }}</h3>
            <p v-if="detailNote.description" class="hnd-copy">{{ detailNote.description }}</p>
            <p v-else class="hnd-muted">{{ t('hotNotes.detail.noCopy') }}</p>
          </section>

          <section class="hnd-section">
            <div class="hnd-section-head">
              <div>
                <h3>{{ t('hotNotes.detail.assets') }}</h3>
                <p class="hnd-hint">{{ assetsHint }}</p>
              </div>
              <n-button type="primary" size="small" :loading="zipping" :disabled="!downloadedCount || zipping" @click="downloadArchive">
                <template #icon><n-icon><DownloadOutline /></n-icon></template>
                {{ zipping ? t('hotNotes.detail.zipping') : t('hotNotes.detail.downloadZip') }}
              </n-button>
            </div>
            <p v-if="hasVideo" class="hnd-video-note">
              <n-icon><PlayCircleOutline /></n-icon>
              <span>{{ t('hotNotes.detail.videoSkipped') }}</span>
            </p>
            <div v-if="downloadedImages.length" class="hnd-gallery">
              <figure v-for="(item, index) in downloadedImages" :key="item.id" class="hnd-figure">
                <img
                  v-if="imageUrls[item.id]"
                  :src="imageUrls[item.id]"
                  :alt="t('hotNotes.detail.image', { index: item.ordinal || index + 1 })"
                  loading="lazy"
                />
                <div v-else-if="!item.downloaded || failedImages[item.id]" class="hnd-image-placeholder" :title="item.error || undefined">
                  <n-icon><AlertCircleOutline /></n-icon>
                  <span>{{ t('hotNotes.mediaFailed') }}</span>
                </div>
                <div v-else class="hnd-image-placeholder">
                  <n-spin size="small" />
                  <span>{{ t('hotNotes.detail.loadingImage') }}</span>
                </div>
                <span v-if="item.downloaded" class="hnd-image-index">{{ item.ordinal || index + 1 }}</span>
              </figure>
            </div>
            <div v-else class="hnd-no-images">{{ t('hotNotes.detail.noAssets') }}</div>
          </section>

          <section class="hnd-section">
            <h3>{{ t('hotNotes.detail.source') }}</h3>
            <a class="hnd-link" :href="detailNote.sourceUrl || undefined" target="_blank" rel="noopener noreferrer">
              <n-icon><OpenOutline /></n-icon>
              <span>{{ t('hotNotes.detail.openSource') }}</span>
            </a>
            <dl class="hnd-meta-list">
              <div><dt>{{ t('hotNotes.detail.publishedAt') }}</dt><dd>{{ formatDateTime(detailNote.publishedAt) }}</dd></div>
              <div><dt>{{ t('hotNotes.detail.collectedAt') }}</dt><dd>{{ formatDateTime(detailNote.collectedAt) }}</dd></div>
              <div><dt>{{ t('hotNotes.detail.lastCollectedAt') }}</dt><dd>{{ formatDateTime(detailNote.lastCollectedAt) }}</dd></div>
            </dl>
            <div v-if="detailNote.keywords?.length" class="hnd-keywords">
              <span class="hnd-meta-label">{{ t('hotNotes.detail.keywords') }}</span>
              <span v-for="keyword in detailNote.keywords" :key="keyword" class="hnd-keyword">{{ keyword }}</span>
            </div>
            <p v-if="detailNote.collectedBy" class="hnd-byline">{{ t('hotNotes.detail.by', { name: detailNote.collectedBy }) }}</p>
          </section>

          <footer class="hnd-footer">
            <n-popconfirm
              :positive-text="t('hotNotes.detail.confirmDelete')"
              :negative-text="t('hotNotes.detail.cancel')"
              @positive-click="removeNote"
            >
              <template #trigger>
                <n-button type="error" secondary :loading="deleting" :disabled="deleting">
                  <template #icon><n-icon><TrashOutline /></n-icon></template>
                  {{ deleting ? t('hotNotes.detail.deleting') : t('hotNotes.detail.delete') }}
                </n-button>
              </template>
              {{ t('hotNotes.detail.deleteConfirm') }}
            </n-popconfirm>
          </footer>
        </template>
      </div>
    </n-drawer-content>
  </n-drawer>
</template>

<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue';
import { NAlert, NButton, NDrawer, NDrawerContent, NIcon, NPopconfirm, NSpin } from 'naive-ui';
import {
  AlertCircleOutline, BookmarkOutline, ChatbubbleEllipsesOutline, DownloadOutline, HeartOutline, OpenOutline,
  PlayCircleOutline, ShareSocialOutline, TrashOutline,
} from '@vicons/ionicons5';
import { t } from '@/composables/i18n';
import {
  deleteHotNote, fetchHotNote, fetchHotNoteArchive, fetchHotNoteMedia, type HotNote,
} from '@/api/hot-notes';
import { hotNotesErrorText } from './hotNotesError';
import { authorInitial, downloadedImageCount, formatCount, formatDateTime, safeFilename, sourceKind, sourceLabel } from './hotNotesFormat';

const props = defineProps<{ show: boolean; recordId: string }>();
const emit = defineEmits<{ (e: 'update:show', value: boolean): void; (e: 'deleted', note: HotNote): void }>();

const visible = computed({ get: () => props.show, set: (value: boolean) => emit('update:show', value) });
const drawerTitle = computed(() => t('hotNotes.detail.title'));
const detailNote = ref<HotNote | null>(null);
const loading = ref(false);
const error = ref('');
const actionError = ref('');
const imageUrls = ref<Record<string, string>>({});
const failedImages = ref<Record<string, boolean>>({});
const zipping = ref(false);
const deleting = ref(false);
let generation = 0;

const downloadedImages = computed(() => (detailNote.value?.media || []).filter((item) => item.kind === 'image'));
const downloadedCount = computed(() => (detailNote.value ? downloadedImageCount(detailNote.value) : 0));
const hasVideo = computed(() => (detailNote.value?.media || []).some((item) => item.kind === 'video'));
const assetsHint = computed(() => {
  if (!detailNote.value) return '';
  return t('hotNotes.detail.assetsHint', { downloaded: downloadedCount.value, total: detailNote.value.media.length });
});

function clearImageUrls() {
  for (const url of Object.values(imageUrls.value)) URL.revokeObjectURL(url);
  imageUrls.value = {};
}

function reset() {
  generation += 1;
  clearImageUrls();
  detailNote.value = null;
  loading.value = false;
  error.value = '';
  actionError.value = '';
  failedImages.value = {};
  zipping.value = false;
  deleting.value = false;
}

async function loadImages(note: HotNote, currentGeneration: number) {
  const queue = (note.media || []).filter((item) => item.downloaded && item.kind === 'image');
  const worker = async () => {
    while (queue.length) {
      if (currentGeneration !== generation) return;
      const item = queue.shift();
      if (!item) return;
      try {
        const blob = await fetchHotNoteMedia(note.id, item.id);
        if (currentGeneration !== generation) return;
        imageUrls.value = { ...imageUrls.value, [item.id]: URL.createObjectURL(blob) };
      } catch {
        if (currentGeneration === generation) failedImages.value = { ...failedImages.value, [item.id]: true };
      }
    }
  };
  await Promise.all([worker(), worker(), worker()]);
}

async function loadNote(recordId: string) {
  if (!recordId) return;
  const currentGeneration = ++generation;
  clearImageUrls();
  detailNote.value = null;
  loading.value = true;
  error.value = '';
  actionError.value = '';
  failedImages.value = {};
  try {
    const note = await fetchHotNote(recordId);
    if (currentGeneration !== generation) return;
    detailNote.value = note;
    loading.value = false;
    void loadImages(note, currentGeneration);
  } catch (caught) {
    if (currentGeneration !== generation) return;
    error.value = hotNotesErrorText(caught);
    loading.value = false;
  }
}

function reload() {
  void loadNote(props.recordId);
}

function triggerDownload(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  anchor.style.display = 'none';
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  // Keep the blob alive long enough for slower browsers to finish saving the archive.
  window.setTimeout(() => URL.revokeObjectURL(url), 60000);
}

async function downloadArchive() {
  const note = detailNote.value;
  if (!note || zipping.value) return;
  zipping.value = true;
  actionError.value = '';
  try {
    const blob = await fetchHotNoteArchive(note.id);
    triggerDownload(blob, `${safeFilename(note.title || note.noteId)}.zip`);
  } catch (caught) {
    actionError.value = hotNotesErrorText(caught);
  } finally {
    zipping.value = false;
  }
}

async function removeNote() {
  const note = detailNote.value;
  if (!note || deleting.value) return;
  deleting.value = true;
  actionError.value = '';
  try {
    await deleteHotNote(note.id);
    emit('deleted', note);
    visible.value = false;
  } catch (caught) {
    actionError.value = hotNotesErrorText(caught);
  } finally {
    deleting.value = false;
  }
}

watch(() => [props.show, props.recordId] as const, ([show, recordId]) => {
  if (show && recordId) void loadNote(recordId);
  else if (!show) reset();
}, { immediate: true });
onUnmounted(() => { generation += 1; clearImageUrls(); });
</script>

<style scoped>
.hnd-body { padding: 0 26px 30px; color: #39261d; }
.hnd-state { min-height: 360px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 14px; color: #8c776c; }
.hnd-state-error { align-items: stretch; }
.hnd-hero { padding: 6px 0 20px; border-bottom: 1px solid #f0e4da; }
.hnd-hero-top { display: flex; align-items: center; gap: 9px; margin-bottom: 11px; }
.hnd-source-badge { display: inline-flex; padding: 3px 9px; border-radius: 999px; background: #fff0eb; color: #b84c36; font-size: 11px; font-weight: 700; }
.hnd-source-badge.is-keyword { background: #ffe9ed; color: #b4253d; }
.hnd-source-badge.is-both { background: #f0e9ff; color: #5c3ba4; }
.hnd-note-type { color: #9b8377; font-size: 11px; font-weight: 600; }
.hnd-hero h2 { margin: 0; font-family: 'Noto Serif SC', 'Songti SC', 'Times New Roman', serif; font-size: 29px; line-height: 1.34; font-weight: 700; letter-spacing: -0.025em; color: #2b1a13; overflow-wrap: anywhere; }
.hnd-author-row { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; margin-top: 13px; color: #8b766b; font-size: 12px; line-height: 1.5; }
.hnd-avatar { display: inline-grid; place-items: center; width: 23px; height: 23px; border-radius: 50%; background: #ffe6dc; color: #ba4d38; font-size: 12px; font-weight: 700; }
.hnd-author-name { color: #5d4438; font-weight: 700; }
.hnd-dot { color: #c8b5a9; }
.hnd-tags { display: flex; flex-wrap: wrap; gap: 6px 10px; margin-top: 12px; color: #ad6754; font-size: 12px; line-height: 1.5; }
.hnd-inline-alert { margin-top: 16px; }
.hnd-stats { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 9px; margin-top: 18px; }
.hnd-stat { display: flex; flex-direction: column; gap: 5px; padding: 12px 13px; border-radius: 14px; background: #fff7f2; border: 1px solid #fae8dd; min-width: 0; }
.hnd-stat-label { display: inline-flex; align-items: center; gap: 5px; color: #9b796a; font-size: 11px; white-space: nowrap; }
.hnd-stat-label .n-icon { color: #cc806f; font-size: 13px; }
.hnd-stat strong { color: #3c241b; font-size: 21px; font-weight: 700; line-height: 1.2; letter-spacing: -0.02em; font-variant-numeric: tabular-nums; }
.hnd-section { margin-top: 24px; }
.hnd-section > h3, .hnd-section-head h3 { margin: 0 0 10px; color: #3a261d; font-size: 15px; font-weight: 700; letter-spacing: 0.01em; }
.hnd-section-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 14px; margin-bottom: 11px; }
.hnd-section-head h3 { margin-bottom: 4px; }
.hnd-hint { margin: 0; color: #9c8274; font-size: 11px; line-height: 1.55; }
.hnd-copy { margin: 0; padding: 15px 16px; border-radius: 15px; background: #fffaf6; border: 1px solid #f4e8df; color: #4c3428; font-size: 14px; line-height: 1.9; white-space: pre-wrap; overflow-wrap: anywhere; }
.hnd-muted { margin: 0; color: #a18c80; font-size: 13px; }
.hnd-video-note { display: flex; align-items: flex-start; gap: 7px; margin: 0 0 11px; padding: 9px 11px; border-radius: 11px; background: #fff8eb; color: #916224; font-size: 12px; line-height: 1.6; }
.hnd-video-note .n-icon { flex: 0 0 auto; margin-top: 2px; font-size: 14px; }
.hnd-gallery { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
.hnd-figure { position: relative; margin: 0; border-radius: 15px; overflow: hidden; background: #f7ece5; border: 1px solid #f4e7de; aspect-ratio: 4 / 3; }
.hnd-figure img { display: block; width: 100%; height: 100%; object-fit: cover; }
.hnd-image-placeholder { width: 100%; height: 100%; min-height: 140px; display: flex; flex-direction: column; justify-content: center; align-items: center; gap: 7px; padding: 14px; color: #a08375; font-size: 11px; text-align: center; background: repeating-linear-gradient(135deg, #fbf2ec, #fbf2ec 10px, #f9ede5 10px, #f9ede5 20px); }
.hnd-image-placeholder .n-icon { font-size: 23px; color: #c29b88; }
.hnd-image-index { position: absolute; left: 9px; top: 9px; display: inline-grid; place-items: center; min-width: 21px; height: 21px; padding: 0 5px; border-radius: 999px; background: rgba(41, 24, 16, 0.68); color: #fffaf5; font-size: 10px; font-weight: 700; backdrop-filter: blur(5px); }
.hnd-no-images { padding: 18px; border-radius: 14px; border: 1px dashed #ead7ca; background: #fffaf6; color: #a18b7e; font-size: 12px; text-align: center; }
.hnd-link { display: inline-flex; align-items: center; gap: 7px; padding: 9px 13px; border-radius: 11px; background: #fff1eb; color: #b53f38; text-decoration: none; font-size: 13px; font-weight: 700; transition: background 0.16s ease; }
.hnd-link:hover { background: #ffe6dc; }
.hnd-meta-list { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 11px; margin: 15px 0 0; }
.hnd-meta-list div { min-width: 0; }
.hnd-meta-list dt { margin-bottom: 3px; color: #a08b7f; font-size: 11px; }
.hnd-meta-list dd { margin: 0; color: #564033; font-size: 12px; line-height: 1.5; overflow-wrap: anywhere; }
.hnd-keywords { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin-top: 15px; }
.hnd-meta-label { margin-right: 2px; color: #a08b7f; font-size: 11px; }
.hnd-keyword { display: inline-flex; padding: 3px 9px; border-radius: 999px; background: #f0eaff; color: #6245a6; font-size: 11px; font-weight: 600; }
.hnd-byline { margin: 14px 0 0; color: #a08b7f; font-size: 11px; }
.hnd-footer { display: flex; align-items: center; justify-content: flex-start; padding-top: 22px; margin-top: 24px; border-top: 1px solid #f0e4da; }
@media (max-width: 560px) {
  .hnd-body { padding: 0 17px 24px; }
  .hnd-stats { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .hnd-meta-list { grid-template-columns: 1fr; }
  .hnd-gallery { grid-template-columns: 1fr; }
  .hnd-section-head { flex-direction: column; }
  .hnd-hero h2 { font-size: 24px; }
}
</style>
