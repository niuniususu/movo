<template>
  <section class="requires-card" data-requires-check>
    <div class="requires-head">
      <div class="requires-copy">
        <span class="requires-eyebrow">REQUIRES[]</span>
        <strong class="requires-title">依赖检查</strong>
        <span class="requires-sub">{{ declaredText }}</span>
      </div>
      <n-button size="small" secondary data-requires-check-run :loading="loading" :disabled="!pack" @click="runCheck">
        依赖检查
      </n-button>
    </div>

    <p v-if="!result && !error" class="requires-hint">
      发布前检查清单声明的插件、模型、知识库、技能、工具、UI 组件与子 Agent 在当前租户是否可用；未声明依赖时可跳过。
    </p>
    <div v-if="error" class="requires-error" role="alert">{{ error }}</div>

    <template v-if="result">
      <div class="requires-summary" data-requires-summary>
        <span class="sum-pill" :class="result.summary.ok ? 'ready' : 'blocked'">{{ result.summary.ok ? '通过' : '未通过' }}</span>
        <span class="sum-pill missing">缺失 {{ result.summary.missing.length }}</span>
        <span class="sum-pill unverifiable">无法验证 {{ result.summary.unverifiable.length }}</span>
        <span class="sum-pill optional">可选提醒 {{ result.summary.warnings.length }}</span>
        <time v-if="checkedAtText" class="checked-at">{{ checkedAtText }}</time>
      </div>
      <p v-if="!result.items.length" class="requires-empty" data-requires-empty>清单未声明 requires[]，无依赖需要检查。</p>
      <ul v-else class="requires-list">
        <li
          v-for="item in result.items"
          :key="item.kind + ':' + item.key"
          class="requires-item"
          :class="[item.status, { optional: !item.required }]"
        >
          <span class="item-dot" aria-hidden="true" />
          <div class="item-body">
            <div class="item-line">
              <strong>{{ item.label || item.key }}</strong>
              <span class="item-kind">{{ kindLabel(item.kind) }}</span>
              <span v-if="!item.required" class="item-optional">可选</span>
              <code v-if="item.label">{{ item.key }}</code>
            </div>
            <p>{{ item.detail }}</p>
          </div>
          <span class="item-status">{{ statusLabel(item.status) }}</span>
        </li>
      </ul>
      <p v-if="stale" class="requires-stale" data-requires-stale>清单已变更，以上结果可能过期，请重新检查。</p>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { NButton } from 'naive-ui';
import {
  checkBusinessPackDraftRequires,
  type BusinessPackRequirementKind,
  type BusinessPackSpec,
  type RequirementCheckResult,
  type RequirementCheckStatus,
} from '@/api/business-packs';

const props = defineProps<{ pack: BusinessPackSpec | null }>();

const KIND_LABELS: Record<BusinessPackRequirementKind, string> = {
  plugin: '插件',
  model: '模型',
  knowledge: '知识库',
  skill: '技能',
  tool: '工具',
  'ui-component': 'UI 组件',
  subagent: '子 Agent',
};

const STATUS_LABELS: Record<RequirementCheckStatus, string> = {
  ok: '就绪',
  missing: '缺失',
  unverifiable: '无法验证',
};

const loading = ref(false);
const error = ref('');
const result = ref<RequirementCheckResult | null>(null);
const checkedJson = ref('');
const checkedPackId = ref('');
let seq = 0;

const declaredText = computed(() => {
  const count = props.pack?.requires?.length || 0;
  return count ? `已声明 ${count} 项依赖` : '未声明 requires[]';
});

const stale = computed(() => {
  if (!result.value || !props.pack) return false;
  if (checkedPackId.value !== props.pack.id) return true;
  try { return JSON.stringify(props.pack) !== checkedJson.value; } catch { return true; }
});

const checkedAtText = computed(() => {
  const raw = result.value?.summary?.checkedAt;
  if (!raw) return '';
  const date = new Date(raw);
  if (Number.isNaN(date.getTime())) return raw;
  return `检查于 ${date.toLocaleTimeString('zh-CN', { hour12: false })}`;
});

function kindLabel(kind: BusinessPackRequirementKind): string {
  return KIND_LABELS[kind] || kind;
}

function statusLabel(status: RequirementCheckStatus): string {
  return STATUS_LABELS[status] || status;
}

function checkError(error: any): string {
  const detail = error?.response?.data?.detail;
  if (Array.isArray(detail)) {
    return detail.map((item: any) => {
      const location = Array.isArray(item?.loc) ? item.loc.join('.') : '';
      return `${location ? location + ': ' : ''}${item?.msg || JSON.stringify(item)}`;
    }).join('; ');
  }
  if (typeof detail === 'string' && detail) return detail;
  return error?.message || String(error);
}

async function runCheck(): Promise<void> {
  if (!props.pack || loading.value) return;
  let snapshot: BusinessPackSpec;
  try {
    snapshot = JSON.parse(JSON.stringify(props.pack)) as BusinessPackSpec;
  } catch {
    error.value = '当前清单无法序列化，请检查 JSON 清单。';
    return;
  }
  const current = ++seq;
  loading.value = true;
  error.value = '';
  try {
    const checked = await checkBusinessPackDraftRequires(snapshot);
    if (current !== seq) return;
    result.value = checked;
    checkedJson.value = JSON.stringify(snapshot);
    checkedPackId.value = snapshot.id;
  } catch (cause: any) {
    if (current !== seq) return;
    result.value = null;
    error.value = `依赖检查失败：${checkError(cause)}`;
  } finally {
    if (current === seq) loading.value = false;
  }
}

// A manifest edit or pack switch invalidates any in-flight response; the last
// result stays visible with a stale hint until the operator checks again.
watch(() => props.pack, (value) => {
  seq += 1;
  loading.value = false;
  error.value = '';
  if (value && result.value && value.id !== checkedPackId.value) result.value = null;
}, { deep: true });
</script>

<style scoped>
.requires-card { display: flex; flex-direction: column; gap: 9px; margin-top: 12px; padding: 12px 14px; border: 1px solid #dfe6f0; border-radius: 14px; background: linear-gradient(160deg, #f8faff, #ffffff 62%); box-shadow: 0 4px 14px rgba(24, 40, 73, .035); }
.requires-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.requires-copy { display: flex; align-items: baseline; flex-wrap: wrap; gap: 8px; min-width: 0; }
.requires-eyebrow { font-size: 9px; font-weight: 760; letter-spacing: .16em; color: #7d8fb0; }
.requires-title { font-size: 13px; color: #17243e; }
.requires-sub { font-size: 11px; color: #7d8fb0; }
.requires-hint { margin: 0; font-size: 11px; line-height: 1.6; color: #6c7e9a; }
.requires-error { padding: 7px 9px; border-radius: 8px; background: #fdf0ee; color: #a2362b; font-size: 12px; line-height: 1.5; }
.requires-summary { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; }
.sum-pill { padding: 2px 8px; border-radius: 999px; font-size: 10px; font-weight: 700; line-height: 1.6; }
.sum-pill.ready { background: #e5f6ef; color: #167356; }
.sum-pill.blocked { background: #fde8e6; color: #a2362b; }
.sum-pill.missing { background: #f1f4fa; color: #4a5f82; }
.sum-pill.unverifiable { background: #fdf3df; color: #8a5a12; }
.sum-pill.optional { background: #eef2f9; color: #64748b; }
.checked-at { margin-left: auto; font-size: 10px; color: #8a99af; }
.requires-empty { margin: 0; font-size: 11px; color: #64748b; }
.requires-list { display: flex; flex-direction: column; gap: 5px; margin: 0; padding: 0; list-style: none; max-height: 250px; overflow-y: auto; }
.requires-item { display: flex; align-items: flex-start; gap: 8px; padding: 7px 9px; border: 1px solid #e7edf5; border-radius: 10px; background: #fff; }
.requires-item.optional { background: #fbfcfe; }
.item-dot { flex: none; width: 7px; height: 7px; margin-top: 5px; border-radius: 50%; background: #9fb0c7; }
.requires-item.ok .item-dot { background: #2fae83; }
.requires-item.missing .item-dot { background: #d95c4d; }
.requires-item.unverifiable .item-dot { background: #d79a34; }
.item-body { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.item-line { display: flex; align-items: center; flex-wrap: wrap; gap: 5px; font-size: 11px; color: #1c2c4a; }
.item-line strong { font-weight: 680; overflow-wrap: anywhere; }
.item-line code { font-size: 10px; color: #7d8fb0; overflow-wrap: anywhere; }
.item-kind { padding: 1px 6px; border-radius: 999px; background: #eef3fc; color: #3b5b93; font-size: 9px; font-weight: 700; }
.item-optional { padding: 1px 6px; border-radius: 999px; background: #f1f4f8; color: #6c7e9a; font-size: 9px; font-weight: 700; }
.item-body p { margin: 0; font-size: 10px; line-height: 1.5; color: #6c7e9a; overflow-wrap: anywhere; }
.item-status { flex: none; font-size: 10px; font-weight: 700; white-space: nowrap; color: #64748b; }
.requires-item.ok .item-status { color: #167356; }
.requires-item.missing .item-status { color: #a2362b; }
.requires-item.unverifiable .item-status { color: #8a5a12; }
.requires-stale { margin: 0; font-size: 10px; color: #8a5a12; }
</style>
