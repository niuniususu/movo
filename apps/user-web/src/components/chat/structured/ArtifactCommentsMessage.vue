<script setup lang="ts">
/**
 * Friendly card for a `[路书批注] {artifactId, title, version, comments, html}`
 * user message (produced by chat-api when the user submits the roadbook's open
 * comments). The comments are always visible; the expanded details only show
 * artifact metadata and the HTML's character count.
 *
 * The embedded current-version HTML is NEVER rendered (not even in details):
 * the card only reads `html.length`.
 */
import { computed } from 'vue'
import StructuredMessageCard from './StructuredMessageCard.vue'
import type { ArtifactCommentsPayload } from './parse'

const props = defineProps<{ payload: ArtifactCommentsPayload }>()

const count = computed(() => props.payload.comments.length)
const title = computed(() => props.payload.title.trim() || '路书批注')
const badge = computed(() => {
  const countText = `${count.value} 条批注`
  return props.payload.version === undefined ? countText : `v${props.payload.version} · ${countText}`
})
const htmlNote = computed(() => props.payload.html.length
  ? `已附当前版本 HTML · ${props.payload.html.length} 字符`
  : '未附带 HTML')
</script>

<template>
  <StructuredMessageCard
    data-artifact-comments
    :title="title"
    :badge="badge"
    variant="comments"
  >
    <template #default>
      <ol v-if="payload.comments.length" class="acm-list">
        <li
          v-for="(item, index) in payload.comments"
          :key="item.id || index"
          class="acm-item"
        >
          <span class="acm-item__index" aria-hidden="true">{{ index + 1 }}</span>
          <div class="acm-item__main">
            <p class="acm-item__comment">{{ item.comment || '（未填写批注文字）' }}</p>
            <p v-if="item.text" class="acm-item__quote">「{{ item.text }}」</p>
            <p v-if="item.selector" class="acm-item__selector">{{ item.selector }}</p>
          </div>
        </li>
      </ol>
      <p v-else class="acm-empty">无批注</p>
    </template>
    <template #details>
      <div class="movo-structured-field">
        <dt>产物 ID</dt>
        <dd>{{ payload.artifactId }}</dd>
      </div>
      <div class="movo-structured-field">
        <dt>版本</dt>
        <dd>{{ payload.version === undefined ? '—' : `v${payload.version}` }}</dd>
      </div>
      <div class="movo-structured-field">
        <dt>批注条数</dt>
        <dd>{{ count }} 条</dd>
      </div>
      <div class="movo-structured-field">
        <dt>附带 HTML</dt>
        <dd>{{ htmlNote }}</dd>
      </div>
    </template>
  </StructuredMessageCard>
</template>

<style scoped>
.acm-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.acm-item {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  min-width: 0;
}
.acm-item + .acm-item {
  border-top: 1px dashed var(--mv-border, #e2e8f0);
  padding-top: 8px;
}
.acm-item__index {
  flex: none;
  display: inline-grid;
  place-items: center;
  width: 18px;
  height: 18px;
  margin-top: 1px;
  border-radius: 999px;
  background: var(--mv-surface-3, #f1f5f9);
  color: var(--mv-text-muted, #64748b);
  font-size: 11px;
  font-weight: 600;
  line-height: 1;
}
.acm-item__main { flex: 1 1 auto; min-width: 0; }
.acm-item__comment {
  margin: 0;
  color: var(--mv-text, #1e293b);
  font-size: 12.5px;
  line-height: 1.55;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.acm-item__quote {
  margin: 3px 0 0;
  color: var(--mv-text-muted, #64748b);
  font-size: 11.5px;
  line-height: 1.5;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.acm-item__selector {
  margin: 2px 0 0;
  color: var(--mv-text-subtle, #94a3b8);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11px;
  line-height: 1.4;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.acm-empty {
  margin: 0;
  color: var(--mv-text-muted, #64748b);
  font-size: 12.5px;
}
</style>
