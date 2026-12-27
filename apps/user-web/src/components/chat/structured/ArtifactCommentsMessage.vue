<script setup lang="ts">
/**
 * Right-aligned receipt card for a `[路书批注] {artifactId, title, version, comments, html}`
 * user message (produced by chat-api when the user submits the roadbook's open comments).
 *
 * Visual language follows `BlockSubmissionMessage.vue` (light, right-aligned receipt)
 * but keeps its own `acm-*` class names and the `data-artifact-comments` hooks.
 *
 * Privacy contract: the embedded current-version HTML, the artifactId and the raw
 * JSON are NEVER rendered — only the human-readable title / version / comments.
 * When the parser had to degrade (truncated JSON) the card still shows whatever
 * comments could be recovered and says so; it never falls back to raw text.
 */
import { computed } from 'vue'
import type { ArtifactCommentsPayload } from './parse'

const props = defineProps<{ payload: ArtifactCommentsPayload }>()

const degraded = computed(() => props.payload.degraded === true)
const comments = computed(() => (Array.isArray(props.payload.comments) ? props.payload.comments : []))
const count = computed(() => comments.value.length)
const title = computed(() => String(props.payload.title || '').trim())
const heading = computed(() => {
  if (degraded.value) return '文档修改意见 · 已提交'
  return title.value ? `${title.value} · 修改意见` : '修改意见'
})
const versionText = computed(() => (
  typeof props.payload.version === 'number' && Number.isFinite(props.payload.version)
    ? `v${props.payload.version}`
    : ''
))
const footer = computed(() => {
  if (degraded.value) return count.value ? `已提交给 AI 修改 · 已读取 ${count.value} 条` : '已提交给 AI 修改'
  return `已提交给 AI 修改 · 共 ${count.value} 条`
})
</script>

<template>
  <div
    class="acm"
    role="group"
    :aria-label="heading"
    data-artifact-comments
    data-structured-card="comments"
    :data-artifact-comments-degraded="degraded ? 'true' : undefined"
  >
    <div class="acm__head">
      <span class="acm__icon" aria-hidden="true">
        <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
          <path d="M21 15a2 2 0 0 1-2 2H8l-4 3V5a2 2 0 0 1 2-2h13a2 2 0 0 1 2 2z" />
          <path d="M8 8h8M8 12h5" />
        </svg>
      </span>
      <div class="acm__titles">
        <div class="acm__title-row">
          <span class="acm__title" data-artifact-comments-title>{{ heading }}</span>
          <span v-if="versionText" class="acm__version">{{ versionText }}</span>
        </div>
      </div>
    </div>

    <ol v-if="comments.length" class="acm-list">
      <li
        v-for="(item, index) in comments"
        :key="item.id || index"
        class="acm-item"
        :data-artifact-comment="item.id || undefined"
      >
        <span class="acm-item__index" aria-hidden="true">{{ index + 1 }}</span>
        <div class="acm-item__main">
          <p class="acm-item__comment" data-artifact-comment-text>{{ item.comment || '（未填写批注文字）' }}</p>
          <p v-if="item.text" class="acm-item__quote">「{{ item.text }}」</p>
          <p v-if="item.selector" class="acm-item__selector">{{ item.selector }}</p>
        </div>
      </li>
    </ol>
    <p v-else class="acm__empty">{{ degraded ? '内容较长，已发送给 AI 修改' : '暂无批注' }}</p>

    <p class="acm__footer">{{ footer }}</p>
  </div>
</template>

<style scoped>
.acm {
  align-self: flex-end;
  box-sizing: border-box;
  width: min(100%, 560px);
  min-width: 0;
  max-width: 100%;
  margin-left: auto;
  padding: 14px 16px 12px;
  border: 1px solid var(--mv-border, #e2e8f0);
  border-radius: var(--mv-radius-lg, 16px);
  background:
    radial-gradient(120% 150% at 100% 0%, var(--mv-brand-soft, #eff6ff) 0%, rgba(255, 255, 255, 0) 58%),
    linear-gradient(180deg, var(--mv-surface, #ffffff) 0%, var(--mv-surface-2, #f8fafc) 100%);
  box-shadow: var(--mv-shadow, 0 1px 2px rgba(15, 23, 42, 0.05));
  color: var(--mv-text, #1e293b);
  font-size: 13px;
  line-height: 1.5;
  text-align: left;
  overflow: hidden;
}
.acm *,
.acm *::before,
.acm *::after { box-sizing: border-box; }
.acm__head {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  min-width: 0;
}
.acm__icon {
  flex: none;
  display: inline-grid;
  place-items: center;
  width: 26px;
  height: 26px;
  margin-top: 1px;
  border-radius: 9px;
  background: var(--mv-brand-soft-strong, #dbeafe);
  color: var(--mv-brand, #2563eb);
}
.acm__titles {
  flex: 1 1 auto;
  min-width: 0;
}
.acm__title-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px 8px;
  min-width: 0;
}
.acm__title {
  flex: 0 1 auto;
  min-width: 0;
  color: var(--mv-text-strong, #0f172a);
  font-size: 14px;
  font-weight: 650;
  line-height: 1.45;
  overflow-wrap: anywhere;
}
.acm__version {
  flex: none;
  display: inline-flex;
  align-items: center;
  padding: 1px 8px;
  border: 1px solid var(--mv-brand-soft-strong, #dbeafe);
  border-radius: 999px;
  background: var(--mv-brand-soft, #eff6ff);
  color: var(--mv-brand-hover, #1d4ed8);
  font-size: 11px;
  font-weight: 600;
  line-height: 1.5;
  white-space: nowrap;
}
.acm-list {
  list-style: none;
  margin: 11px 0 0;
  padding: 10px 0 0;
  display: flex;
  flex-direction: column;
  gap: 9px;
  border-top: 1px dashed var(--mv-border, #e2e8f0);
}
.acm-item {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  min-width: 0;
}
.acm-item + .acm-item {
  border-top: 1px dashed var(--mv-border, #e2e8f0);
  padding-top: 9px;
}
.acm-item__index {
  flex: none;
  display: inline-grid;
  place-items: center;
  width: 19px;
  height: 19px;
  margin-top: 1px;
  border-radius: 999px;
  background: var(--mv-brand-soft-strong, #dbeafe);
  color: var(--mv-brand-hover, #1d4ed8);
  font-size: 11px;
  font-weight: 600;
  line-height: 1;
}
.acm-item__main { flex: 1 1 auto; min-width: 0; }
.acm-item__comment {
  margin: 0;
  color: var(--mv-text, #1e293b);
  font-size: 13px;
  font-weight: 500;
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
.acm__empty {
  margin: 11px 0 0;
  padding-top: 10px;
  border-top: 1px dashed var(--mv-border, #e2e8f0);
  color: var(--mv-text-muted, #64748b);
  font-size: 12.5px;
  line-height: 1.55;
}
.acm__footer {
  margin: 10px 0 0;
  color: var(--mv-text-subtle, #94a3b8);
  font-size: 11.5px;
  line-height: 1.5;
}
</style>
