<script setup lang="ts">
import { computed } from 'vue'
import { resolveArtifactPresentation } from '../../registries'
import { t } from '../../composables/i18n'
import type { ArtifactItem } from '../../features/execution-v3/domain/delivery'
import { resolveArtifactKind } from '../../features/execution-v3/domain/artifactKind'
import MovoCardShell from '../blocks/MovoCardShell.vue'

const props = defineProps<{ artifact: ArtifactItem }>()
const emit = defineEmits<{
  (e: 'open',     a: ArtifactItem): void
  (e: 'edit',     a: ArtifactItem): void
  (e: 'preview',  a: ArtifactItem): void
  (e: 'export',   a: ArtifactItem): void
  (e: 'download', a: ArtifactItem): void
  (e: 'copy',     a: ArtifactItem): void
}>()

const desc = computed(() => resolveArtifactPresentation(props.artifact))
const title = computed(() => props.artifact.title || props.artifact.filename || t(desc.value.labelKey))
const subtitle = computed(() => props.artifact.filename || t(desc.value.labelKey))
const downloadLabel = computed(() => {
  const kind = resolveArtifactKind(props.artifact)
  return (kind === 'ppt' || kind === 'pptx') && !desc.value.actions.includes('edit')
    ? t('artifact.download_to_edit')
    : t('ui.download')
})
const has = (action: string) => desc.value.actions.includes(action as any)
</script>

<template>
  <MovoCardShell class="movo-artifact-row" @click="emit('open', artifact)">
    <div class="movo-artifact-row__main">
      <div class="movo-artifact-row__icon">
        <img :src="desc.icon" :alt="t(desc.labelKey)" class="movo-artifact-row__img" loading="lazy" />
      </div>
      <div class="movo-artifact-row__copy">
        <div class="movo-artifact-row__title">{{ title }}</div>
        <div class="movo-artifact-row__subtitle">{{ subtitle }}</div>
      </div>
      <button v-if="has('edit')"     type="button" class="movo-artifact-row__btn movo-artifact-row__btn--primary" @click.stop="emit('edit', artifact)">{{ t('ui.edit') }}</button>
      <button v-if="has('preview')"  type="button" class="movo-artifact-row__btn" @click.stop="emit('preview', artifact)">{{ t('ui.preview') }}</button>
      <button v-if="has('export')"   type="button" class="movo-artifact-row__btn movo-artifact-row__btn--success" @click.stop="emit('export', artifact)">{{ t('ui.export') }}</button>
      <button v-if="has('download')" type="button" class="movo-artifact-row__btn movo-artifact-row__btn--primary" @click.stop="emit('download', artifact)">{{ downloadLabel }}</button>
      <button v-if="has('copy')"     type="button" class="movo-artifact-row__btn" @click.stop="emit('copy', artifact)">{{ t('ui.copy') }}</button>
    </div>
  </MovoCardShell>
</template>

<style scoped>
/* Shell (frame, radius, padding, colours) comes from MovoCardShell; these
 * rules only lay out the artifact row and its action buttons. */
.movo-artifact-row { cursor: pointer; }
.movo-artifact-row__main { display: flex; align-items: center; gap: 12px; min-width: 0; }
.movo-artifact-row__icon {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: center;
  width: 40px;
  height: 40px;
  border-radius: 12px;
  background: var(--m-bg-soft, #f8fafc);
}
.movo-artifact-row__img { width: 32px; height: 32px; object-fit: contain; }
.movo-artifact-row__copy { flex: 1 1 0%; min-width: 0; }
.movo-artifact-row__title { font-size: 14px; font-weight: 600; color: var(--m-text, #1e293b); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.movo-artifact-row__subtitle { font-size: 12px; color: var(--m-muted, #94a3b8); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.movo-artifact-row__btn {
  flex: none;
  min-height: 44px;
  padding: 0 8px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: var(--m-text, #475569);
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
}
.movo-artifact-row__btn:hover { color: var(--m-primary-hover, #1d4ed8); }
.movo-artifact-row__btn:focus-visible { outline: 2px solid var(--m-primary, #2563eb); outline-offset: 2px; }
.movo-artifact-row__btn--primary { color: var(--m-primary, #2563eb); }
.movo-artifact-row__btn--success { color: var(--m-success, #047857); }
</style>
