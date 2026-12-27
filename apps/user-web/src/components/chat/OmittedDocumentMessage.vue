<script setup lang="ts">
/**
 * Compact receipt shown in place of a user message whose text is a raw HTML
 * document (for example a forwarded / pasted page source). The document text
 * is still sent to the agent verbatim and stored unchanged — this card only
 * prevents the chat bubble from rendering the HTML source itself.
 */
import { computed } from 'vue'

const props = defineProps<{ length?: number }>()

const chars = computed(() => {
  const value = Number(props.length)
  return Number.isFinite(value) && value > 0 ? Math.round(value) : 0
})
</script>

<template>
  <div
    class="odm"
    role="group"
    aria-label="已发送当前文档内容"
    data-omitted-document
    :data-omitted-document-length="chars || undefined"
  >
    <span class="odm__icon" aria-hidden="true">
      <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
        <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" />
        <path d="M14 3v5h5M9 13h6M9 17h4" />
      </svg>
    </span>
    <div class="odm__body">
      <div class="odm__title">已发送当前文档内容</div>
      <p class="odm__hint">
        <template v-if="chars">约 {{ chars }} 字符，</template>已省略 HTML 原文，Agent 仍会收到完整内容
      </p>
    </div>
  </div>
</template>

<style scoped>
.odm {
  align-self: flex-end;
  box-sizing: border-box;
  display: flex;
  align-items: flex-start;
  gap: 10px;
  width: min(100%, 560px);
  min-width: 0;
  max-width: 100%;
  margin-left: auto;
  padding: 13px 16px 12px;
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
.odm *,
.odm *::before,
.odm *::after { box-sizing: border-box; }
.odm__icon {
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
.odm__body {
  flex: 1 1 auto;
  min-width: 0;
}
.odm__title {
  color: var(--mv-text-strong, #0f172a);
  font-size: 14px;
  font-weight: 650;
  line-height: 1.45;
  overflow-wrap: anywhere;
}
.odm__hint {
  margin: 2px 0 0;
  color: var(--mv-text-muted, #64748b);
  font-size: 12px;
  line-height: 1.55;
  overflow-wrap: anywhere;
}
</style>
