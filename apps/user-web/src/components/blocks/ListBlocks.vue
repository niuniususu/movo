<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { BlockAction, BlockEnvelope, BlockSubmit } from '../../blocks/types'
import BlockShell from './BlockShell.vue'
import { asArray, asRecord, asText, normalizeRiskLevel, normalizeTone, riskLabel } from './contentBlockHelpers'
import type { RiskKey, ToneKey } from './contentBlockHelpers'

const props = defineProps<{ block: BlockEnvelope }>()

defineEmits<{
  (e: 'action', action: BlockAction): void
  (e: 'submit', payload: BlockSubmit): void
}>()

const payload = computed(() => asRecord(props.block && props.block.payload))
const blockType = computed(() => asText(props.block && props.block.type))

// ---------------- risk-list ----------------
interface RiskItem {
  level: RiskKey
  label: string
  clause: string
  issue: string
  suggestion: string
}

const riskItems = computed<RiskItem[]>(() =>
  asArray(payload.value.items).map((raw) => {
    const item = asRecord(raw)
    const level = normalizeRiskLevel(item.level)
    return {
      level,
      label: riskLabel(level),
      clause: asText(item.clause).trim(),
      issue: asText(item.issue).trim(),
      suggestion: asText(item.suggestion).trim(),
    }
  }),
)
const riskNote = computed(() => asText(payload.value.note).trim())

// ---------------- checklist ----------------
interface ChecklistItem {
  label: string
  detail: string
  checked: boolean
}

const checklistItems = computed<ChecklistItem[]>(() =>
  asArray(payload.value.items).map((raw) => {
    const item = asRecord(raw)
    return {
      label: asText(item.label).trim() || asText(item.text).trim() || '待办事项',
      detail: asText(item.detail).trim(),
      checked: item.checked === true,
    }
  }),
)
const checklistNote = computed(() => asText(payload.value.note).trim())

/** 仅本地展示状态：勾选不提交、不改服务端。 */
const localChecked = ref<Record<number, boolean>>({})
watch(checklistItems, () => {
  localChecked.value = {}
})

function isChecked(index: number): boolean {
  const local = localChecked.value[index]
  if (typeof local === 'boolean') return local
  return checklistItems.value[index] ? checklistItems.value[index].checked === true : false
}

function toggleCheck(index: number, event?: Event): void {
  const target = event && event.target ? (event.target as HTMLInputElement) : null
  const next = target ? !!target.checked : !isChecked(index)
  localChecked.value = { ...localChecked.value, [index]: next }
}

const checklistDone = computed(() =>
  checklistItems.value.reduce((count, _item, index) => count + (isChecked(index) ? 1 : 0), 0),
)
const checklistTotal = computed(() => checklistItems.value.length)
const checklistProgress = computed(() =>
  checklistTotal.value ? Math.round((checklistDone.value / checklistTotal.value) * 100) : 0,
)

// ---------------- timeline ----------------
interface TimelineItem {
  time: string
  title: string
  detail: string
  tone: ToneKey
}

const timelineItems = computed<TimelineItem[]>(() =>
  asArray(payload.value.items).map((raw) => {
    const item = asRecord(raw)
    return {
      time: asText(item.time).trim(),
      title: asText(item.title).trim() || '未命名节点',
      detail: asText(item.detail).trim(),
      tone: normalizeTone(item.tone),
    }
  }),
)
</script>

<template>
  <BlockShell :block="block">
    <!-- risk-list -->
    <div v-if="blockType === 'risk-list'" class="risk-list">
      <template v-if="riskItems.length">
        <article v-for="(item, i) in riskItems" :key="i" class="risk-item" :class="'risk-item--' + item.level">
          <div class="risk-item__head">
            <span class="risk-badge">{{ item.label }}</span>
            <span v-if="item.clause" class="risk-clause">{{ item.clause }}</span>
          </div>
          <p v-if="item.issue" class="risk-row">
            <span class="risk-row__label">问题</span>
            <span class="risk-row__text">{{ item.issue }}</span>
          </p>
          <p v-if="item.suggestion" class="risk-row risk-row--suggestion">
            <span class="risk-row__label">建议</span>
            <span class="risk-row__text">{{ item.suggestion }}</span>
          </p>
          <p v-if="!item.clause && !item.issue && !item.suggestion" class="blk-empty">暂无详情</p>
        </article>
        <p v-if="riskNote" class="list-note">{{ riskNote }}</p>
      </template>
      <p v-else class="blk-empty">暂无数据</p>
    </div>

    <!-- checklist -->
    <div v-else-if="blockType === 'checklist'" class="checklist">
      <template v-if="checklistItems.length">
        <div class="checklist__summary">
          <span>已完成 {{ checklistDone }} / {{ checklistTotal }}</span>
          <div
            class="checklist__bar"
            role="progressbar"
            aria-valuemin="0"
            aria-valuemax="100"
            :aria-valuenow="checklistProgress"
            :aria-label="'完成进度 ' + checklistProgress + '%'"
          >
            <span class="checklist__bar-fill" :style="{ width: checklistProgress + '%' }"></span>
          </div>
        </div>
        <ul class="checklist__list">
          <li v-for="(item, i) in checklistItems" :key="i" class="checklist__item" :class="{ 'is-checked': isChecked(i) }">
            <label class="checklist__label">
              <input
                type="checkbox"
                class="checklist__input"
                :checked="isChecked(i)"
                @change="toggleCheck(i, $event)"
              />
              <span class="checklist__body">
                <span class="checklist__title">{{ item.label }}</span>
                <span v-if="item.detail" class="checklist__detail">{{ item.detail }}</span>
              </span>
            </label>
          </li>
        </ul>
        <p v-if="checklistNote" class="list-note">{{ checklistNote }}</p>
      </template>
      <p v-else class="blk-empty">暂无数据</p>
    </div>

    <!-- timeline -->
    <div v-else-if="blockType === 'timeline'" class="timeline">
      <template v-if="timelineItems.length">
        <ol class="timeline__list">
          <li
            v-for="(item, i) in timelineItems"
            :key="i"
            class="timeline__item"
            :class="'timeline__item--' + item.tone"
          >
            <div class="timeline__rail" aria-hidden="true">
              <span class="timeline__dot"></span>
              <span v-if="i < timelineItems.length - 1" class="timeline__line"></span>
            </div>
            <div class="timeline__content">
              <div v-if="item.time" class="timeline__time">{{ item.time }}</div>
              <div class="timeline__title">{{ item.title }}</div>
              <p v-if="item.detail" class="timeline__detail">{{ item.detail }}</p>
            </div>
          </li>
        </ol>
      </template>
      <p v-else class="blk-empty">暂无数据</p>
    </div>

    <p v-else class="blk-empty">暂不支持的内容</p>
  </BlockShell>
</template>

<style scoped>
.blk-empty {
  margin: 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--m-muted, #6b7280);
}
.list-note {
  margin: 8px 0 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--m-muted, #6b7280);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

/* ---------- risk-list ---------- */
.risk-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.risk-item {
  position: relative;
  padding: 10px 12px 10px 14px;
  border: 1px solid var(--m-border, #e5e7eb);
  border-left: 4px solid var(--m-border, #e5e7eb);
  border-radius: 8px;
  background: var(--m-bg, #fff);
}
.risk-item--high { border-left-color: var(--m-danger, #dc2626); }
.risk-item--medium { border-left-color: var(--m-warning, #b45309); }
.risk-item--low { border-left-color: var(--m-positive, #15803d); }
.risk-item__head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 4px;
}
.risk-badge {
  flex: 0 0 auto;
  display: inline-block;
  font-size: 11px;
  line-height: 1.6;
  font-weight: 600;
  padding: 1px 8px;
  border-radius: 999px;
  border: 1px solid transparent;
  white-space: nowrap;
}
.risk-item--high .risk-badge {
  color: var(--m-danger, #dc2626);
  background: var(--m-danger-soft, #fef2f2);
  border-color: #fecaca;
}
.risk-item--medium .risk-badge {
  color: var(--m-warning, #b45309);
  background: var(--m-warning-soft, #fffbeb);
  border-color: #fde68a;
}
.risk-item--low .risk-badge {
  color: var(--m-positive, #15803d);
  background: var(--m-positive-soft, #f0fdf4);
  border-color: #bbf7d0;
}
.risk-item--unknown .risk-badge {
  color: var(--m-muted, #6b7280);
  background: var(--m-bg-soft, #f3f4f6);
  border-color: var(--m-border, #e5e7eb);
}
.risk-clause {
  font-size: 13px;
  font-weight: 600;
  line-height: 1.55;
  color: var(--m-text, #111827);
  overflow-wrap: anywhere;
}
.risk-row {
  display: flex;
  gap: 8px;
  margin: 4px 0 0;
  font-size: 13px;
  line-height: 1.65;
  color: var(--m-text, #111827);
}
.risk-row__label {
  flex: 0 0 auto;
  font-size: 12px;
  line-height: 1.65;
  color: var(--m-muted, #6b7280);
}
.risk-row__text {
  flex: 1 1 auto;
  min-width: 0;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

/* ---------- checklist ---------- */
.checklist__summary {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 8px;
  font-size: 12px;
  color: var(--m-muted, #6b7280);
}
.checklist__bar {
  flex: 1 1 auto;
  height: 4px;
  border-radius: 999px;
  background: var(--m-bg-soft, #eef2f7);
  overflow: hidden;
}
.checklist__bar-fill {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: var(--m-primary, #2563eb);
  transition: width 0.2s ease;
}
.checklist__list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.checklist__item {
  border: 1px solid var(--m-border, #e5e7eb);
  border-radius: 8px;
  background: var(--m-bg, #fff);
}
.checklist__label {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 9px 12px;
  cursor: pointer;
}
.checklist__input {
  flex: 0 0 auto;
  width: 16px;
  height: 16px;
  margin: 2px 0 0;
  accent-color: var(--m-primary, #2563eb);
  cursor: pointer;
}
.checklist__body {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.checklist__title {
  font-size: 14px;
  line-height: 1.55;
  color: var(--m-text, #111827);
  overflow-wrap: anywhere;
}
.checklist__detail {
  font-size: 12px;
  line-height: 1.6;
  color: var(--m-muted, #6b7280);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.checklist__item.is-checked .checklist__title {
  text-decoration: line-through;
  color: var(--m-muted, #6b7280);
}
.checklist__item.is-checked .checklist__detail {
  color: var(--m-muted, #6b7280);
}

/* ---------- timeline ---------- */
.timeline__list {
  list-style: none;
  margin: 0;
  padding: 0;
}
.timeline__item {
  display: flex;
  gap: 12px;
}
.timeline__rail {
  flex: 0 0 auto;
  display: flex;
  flex-direction: column;
  align-items: center;
  width: 14px;
}
.timeline__dot {
  flex: 0 0 auto;
  width: 10px;
  height: 10px;
  margin-top: 5px;
  border-radius: 50%;
  background: var(--m-primary, #2563eb);
  box-shadow: 0 0 0 3px var(--m-primary-soft, #eff6ff);
}
.timeline__item--positive .timeline__dot {
  background: var(--m-positive, #15803d);
  box-shadow: 0 0 0 3px var(--m-positive-soft, #f0fdf4);
}
.timeline__item--warning .timeline__dot {
  background: var(--m-warning, #b45309);
  box-shadow: 0 0 0 3px var(--m-warning-soft, #fffbeb);
}
.timeline__item--critical .timeline__dot {
  background: var(--m-danger, #dc2626);
  box-shadow: 0 0 0 3px var(--m-danger-soft, #fef2f2);
}
.timeline__item--info .timeline__dot,
.timeline__item--neutral .timeline__dot {
  background: var(--m-primary, #2563eb);
  box-shadow: 0 0 0 3px var(--m-primary-soft, #eff6ff);
}
.timeline__line {
  flex: 1 1 auto;
  width: 2px;
  min-height: 18px;
  margin: 4px 0;
  border-radius: 2px;
  background: var(--m-border, #e5e7eb);
}
.timeline__content {
  flex: 1 1 auto;
  min-width: 0;
  padding-bottom: 16px;
}
.timeline__item:last-child .timeline__content {
  padding-bottom: 0;
}
.timeline__time {
  margin-bottom: 2px;
  font-size: 12px;
  line-height: 1.5;
  color: var(--m-muted, #6b7280);
}
.timeline__title {
  font-size: 14px;
  font-weight: 600;
  line-height: 1.5;
  color: var(--m-text, #111827);
  overflow-wrap: anywhere;
}
.timeline__detail {
  margin: 4px 0 0;
  font-size: 13px;
  line-height: 1.65;
  color: var(--m-muted, #6b7280);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
</style>
