<template>
  <section class="hn-library" :aria-label="t('hotNotes.library.title')">
    <header class="hn-lib-head">
      <div class="hn-lib-heading">
        <span class="hn-overline">{{ t('hotNotes.library.step') }}</span>
        <div class="hn-lib-title-row">
          <h2>{{ t('hotNotes.library.title') }}</h2>
          <span class="hn-count-pill">{{ t('hotNotes.library.count', { count: notes.length }) }}</span>
        </div>
      </div>
      <n-button size="small" secondary round :loading="loading" @click="emit('refresh')">
        <template #icon><n-icon><RefreshOutline /></n-icon></template>
        {{ t('hotNotes.refresh') }}
      </n-button>
    </header>

    <n-input
      v-model:value="query"
      clearable
      size="large"
      class="hn-lib-filter"
      :placeholder="t('hotNotes.library.filterPlaceholder')"
    >
      <template #prefix><n-icon><SearchOutline /></n-icon></template>
    </n-input>

    <n-alert v-if="error" type="error" class="hn-lib-alert" :title="error" />

    <div v-if="loading && !notes.length" class="hn-empty hn-empty-loading">
      <n-spin size="medium" />
      <span>{{ t('hotNotes.loading') }}</span>
    </div>
    <div v-else-if="!notes.length" class="hn-empty">
      <div class="hn-empty-art"><n-icon><ImagesOutline /></n-icon></div>
      <strong>{{ t('hotNotes.library.emptyTitle') }}</strong>
      <p>{{ t('hotNotes.library.emptyBody') }}</p>
    </div>
    <div v-else-if="!filteredNotes.length" class="hn-empty hn-empty-small">
      <div class="hn-empty-art"><n-icon><SearchOutline /></n-icon></div>
      <strong>{{ t('hotNotes.library.noMatch') }}</strong>
    </div>
    <div v-else class="hn-note-grid">
      <article
        v-for="note in filteredNotes"
        :key="note.id"
        class="hn-note-card"
        role="button"
        tabindex="0"
        :aria-label="note.title || t('hotNotes.untitled')"
        @click="emit('open', note.id)"
        @keydown.enter.prevent="emit('open', note.id)"
        @keydown.space.prevent="emit('open', note.id)"
      >
        <div class="hn-cover">
          <img v-if="coverUrls[note.id]" :src="coverUrls[note.id]" :alt="note.title || t('hotNotes.untitled')" loading="lazy" />
          <div v-else class="hn-cover-placeholder" aria-hidden="true">
            <n-icon><ImageOutline /></n-icon>
          </div>
          <span class="hn-source-badge" :class="`is-${sourceKind(note.sources)}`">{{ sourceLabel(note.sources) }}</span>
          <span class="hn-cover-count">
            <n-icon><ImageOutline /></n-icon>
            {{ t('hotNotes.library.images', { count: downloadedImageCount(note) }) }}
          </span>
        </div>
        <div class="hn-note-body">
          <h3 class="hn-note-title">{{ note.title || t('hotNotes.untitled') }}</h3>
          <div class="hn-note-byline">
            <span class="hn-avatar-dot" aria-hidden="true">{{ authorInitial(note) }}</span>
            <span class="hn-author-name">{{ note.author?.nickname || t('hotNotes.unknownAuthor') }}</span>
            <span class="hn-byline-dot" aria-hidden="true">·</span>
            <time :datetime="note.lastCollectedAt">{{ formatDate(note.lastCollectedAt) }}</time>
          </div>
          <div class="hn-note-stats">
            <span><n-icon><HeartOutline /></n-icon>{{ formatCount(note.stats?.liked) }}</span>
            <span><n-icon><BookmarkOutline /></n-icon>{{ formatCount(note.stats?.collected) }}</span>
            <span><n-icon><ChatbubbleEllipsesOutline /></n-icon>{{ formatCount(note.stats?.commented) }}</span>
          </div>
          <div v-if="note.tags?.length" class="hn-note-tags">
            <span v-for="tag in note.tags.slice(0, 3)" :key="tag">#{{ tag }}</span>
            <span v-if="note.tags.length > 3" class="hn-tag-more">+{{ note.tags.length - 3 }}</span>
          </div>
          <div v-if="note.downloadFailed" class="hn-note-warning">
            <n-icon><AlertCircleOutline /></n-icon>
            <span>{{ t('hotNotes.downloadFailed', { count: note.downloadFailed }) }}</span>
          </div>
        </div>
      </article>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue';
import { NAlert, NButton, NIcon, NInput, NSpin } from 'naive-ui';
import {
  AlertCircleOutline, BookmarkOutline, ChatbubbleEllipsesOutline, HeartOutline, ImageOutline,
  ImagesOutline, RefreshOutline, SearchOutline,
} from '@vicons/ionicons5';
import { t } from '@/composables/i18n';
import { fetchHotNoteMedia, type HotNote } from '@/api/hot-notes';
import {
  authorInitial, coverMedia, downloadedImageCount, formatCount, formatDate, sourceKind, sourceLabel,
} from './hotNotesFormat';

const props = defineProps<{ notes: HotNote[]; loading: boolean; error: string }>();
const emit = defineEmits<{ (e: 'refresh'): void; (e: 'open', recordId: string): void }>();

const query = ref('');
const coverUrls = ref<Record<string, string>>({});
let coverGeneration = 0;

const filteredNotes = computed(() => {
  const needle = query.value.trim().toLowerCase();
  if (!needle) return props.notes;
  return props.notes.filter((note) => [
    note.title, note.description, note.author?.nickname || '', note.noteId, ...(note.tags || []), ...(note.keywords || []),
  ].some((value) => String(value || '').toLowerCase().includes(needle)));
});

function revokeCovers() {
  for (const url of Object.values(coverUrls.value)) URL.revokeObjectURL(url);
  coverUrls.value = {};
}

async function loadCovers(notes: HotNote[]) {
  const generation = ++coverGeneration;
  revokeCovers();
  const queue = notes
    .map((note) => ({ noteId: note.id, media: coverMedia(note) }))
    .filter((item): item is { noteId: string; media: NonNullable<ReturnType<typeof coverMedia>> } => Boolean(item.media));
  const worker = async () => {
    while (queue.length) {
      if (generation !== coverGeneration) return;
      const job = queue.shift();
      if (!job) return;
      try {
        const blob = await fetchHotNoteMedia(job.noteId, job.media.id);
        if (generation !== coverGeneration) return;
        coverUrls.value = { ...coverUrls.value, [job.noteId]: URL.createObjectURL(blob) };
      } catch {
        // A missing thumbnail leaves the placeholder in place; the note itself is still usable.
      }
    }
  };
  await Promise.all([worker(), worker(), worker(), worker()]);
}

watch(() => props.notes, (notes) => { void loadCovers(notes); }, { immediate: true });
onUnmounted(() => { coverGeneration += 1; revokeCovers(); });
</script>

<style scoped>
.hn-library {
  background: #fffdfa;
  border: 1px solid #eee6dd;
  border-radius: 26px;
  padding: 24px;
  box-shadow: 0 24px 55px -42px rgba(81, 45, 24, 0.45);
  min-width: 0;
}
.hn-lib-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; margin-bottom: 18px; }
.hn-lib-heading { min-width: 0; }
.hn-overline { color: #a07e6c; font-size: 11px; font-weight: 700; letter-spacing: 0.18em; text-transform: uppercase; }
.hn-lib-title-row { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-top: 6px; }
.hn-lib-title-row h2 { margin: 0; font-family: 'Noto Serif SC', 'Songti SC', 'Times New Roman', serif; font-size: 26px; font-weight: 700; letter-spacing: -0.03em; color: #2a1b15; }
.hn-count-pill { display: inline-flex; align-items: center; padding: 2px 9px; border-radius: 999px; background: #fff0eb; color: #bb4d37; font-size: 12px; font-weight: 700; }
.hn-lib-filter { margin-bottom: 16px; }
.hn-lib-alert { margin-bottom: 14px; }
.hn-note-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(250px, 1fr)); gap: 16px; }
.hn-note-card { position: relative; display: flex; flex-direction: column; min-width: 0; background: #fff; border: 1px solid #f0e8e1; border-radius: 18px; overflow: hidden; cursor: pointer; transition: transform 0.18s ease, box-shadow 0.18s ease, border-color 0.18s ease; text-align: left; }
.hn-note-card:hover { transform: translateY(-3px); border-color: #efc9be; box-shadow: 0 18px 34px -22px rgba(111, 55, 35, 0.5); }
.hn-note-card:focus-visible { outline: 3px solid rgba(230, 46, 75, 0.35); outline-offset: 2px; }
.hn-cover { position: relative; aspect-ratio: 4 / 3; background: linear-gradient(135deg, #f8ebe4 0%, #f3e3d8 48%, #f9f2ec 100%); overflow: hidden; }
.hn-cover img { width: 100%; height: 100%; display: block; object-fit: cover; transition: transform 0.35s ease; }
.hn-note-card:hover .hn-cover img { transform: scale(1.035); }
.hn-cover-placeholder { width: 100%; height: 100%; display: grid; place-items: center; color: #c4a899; font-size: 36px; }
.hn-source-badge { position: absolute; top: 10px; left: 10px; display: inline-flex; align-items: center; padding: 3px 9px; border-radius: 999px; font-size: 11px; font-weight: 700; line-height: 1.5; color: #473026; background: rgba(255, 252, 248, 0.94); box-shadow: 0 2px 8px rgba(57, 28, 14, 0.13); backdrop-filter: blur(6px); }
.hn-source-badge.is-keyword { color: #b4253d; }
.hn-source-badge.is-both { color: #5c3ba4; }
.hn-cover-count { position: absolute; right: 10px; bottom: 10px; display: inline-flex; align-items: center; gap: 4px; padding: 3px 8px; border-radius: 999px; background: rgba(31, 20, 16, 0.68); color: #fffaf5; font-size: 11px; font-weight: 600; backdrop-filter: blur(6px); }
.hn-cover-count .n-icon { font-size: 12px; }
.hn-note-body { display: flex; flex-direction: column; gap: 8px; padding: 14px 14px 15px; flex: 1; }
.hn-note-title { margin: 0; font-size: 15px; font-weight: 700; line-height: 1.48; color: #2a1b15; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; min-height: 44px; }
.hn-note-byline { display: flex; align-items: center; gap: 5px; min-width: 0; color: #8c776c; font-size: 12px; }
.hn-avatar-dot { flex: 0 0 auto; display: inline-grid; place-items: center; width: 17px; height: 17px; border-radius: 50%; background: #ffe7df; color: #bf533c; font-size: 10px; font-weight: 700; }
.hn-author-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 100px; color: #6c564b; font-weight: 600; }
.hn-byline-dot { color: #cabbaf; }
.hn-note-stats { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; color: #6d584d; font-size: 12px; font-variant-numeric: tabular-nums; }
.hn-note-stats span { display: inline-flex; align-items: center; gap: 4px; }
.hn-note-stats .n-icon { font-size: 13px; color: #c57f70; }
.hn-note-tags { display: flex; flex-wrap: wrap; gap: 5px 8px; color: #a56d5c; font-size: 11px; line-height: 1.4; }
.hn-tag-more { color: #b6a39a; }
.hn-note-warning { display: flex; align-items: center; gap: 5px; margin-top: auto; padding-top: 6px; color: #b1691f; font-size: 11px; }
.hn-empty { min-height: 320px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 10px; padding: 28px; text-align: center; border: 1px dashed #ecdcd2; border-radius: 20px; background: linear-gradient(180deg, #fffdfa 0%, #fdf7f2 100%); color: #8b7569; }
.hn-empty strong { color: #3f2b22; font-size: 16px; }
.hn-empty p { margin: 0; max-width: 330px; line-height: 1.7; font-size: 13px; }
.hn-empty-small { min-height: 220px; }
.hn-empty-loading { flex-direction: row; gap: 12px; }
.hn-empty-art { display: grid; place-items: center; width: 54px; height: 54px; border-radius: 18px; background: #fff0e9; color: #cf7a66; font-size: 26px; transform: rotate(-4deg); }
@media (max-width: 640px) {
  .hn-library { padding: 18px; border-radius: 22px; }
  .hn-lib-title-row h2 { font-size: 22px; }
  .hn-note-grid { grid-template-columns: 1fr; }
}
</style>
