<template>
  <aside class="pp-ai-card" aria-label="AI 配置助手">
    <div class="pp-ai-head">
      <span class="pp-ai-icon" aria-hidden="true">
        <n-icon :component="SparklesOutline" />
      </span>
      <div>
        <h2 class="pp-ai-title">AI 配置助手</h2>
        <p class="pp-ai-subtitle">描述你要的 Agent，AI 自动生成名称、指令与推荐工具。</p>
      </div>
    </div>

    <n-input
      v-model:value="intent"
      type="textarea"
      placeholder="例如：做一个帮业务员写标书、能联网检索、能导出 Word 并通知负责人的助手"
      :autosize="{ minRows: 3, maxRows: 6 }"
      :maxlength="2000"
      :disabled="loading"
      aria-label="描述你要的 Agent"
    />

    <div class="pp-ai-actions">
      <n-button type="primary" :loading="loading" :disabled="!intent.trim()" @click="generate">
        <template #icon>
          <n-icon :component="SparklesOutline" />
        </template>
        生成配置方案
      </n-button>
      <span class="pp-muted">只生成建议，不会自动保存。</span>
    </div>

    <n-alert v-if="error" type="error" :bordered="false">
      生成失败：{{ error }}
      <div class="pp-muted">请稍后重试；如果持续失败，可直接在左侧手动填写。</div>
    </n-alert>

    <div v-if="loading" class="pp-muted">正在分析意图并生成配置方案，模型可能需要十几秒……</div>

    <div v-if="result && suggestion" class="pp-ai-result">
      <div class="pp-ai-result-head">
        <n-tag size="small" :bordered="false" :type="result.source === 'model' ? 'success' : 'default'">
          {{ result.source === 'model' ? '模型生成' : '规则建议' }}
        </n-tag>
        <span v-if="result.source === 'model' && modelLabel">{{ modelLabel }}</span>
        <span v-if="result.source === 'heuristic'" class="pp-muted">未使用模型，以下为按关键词规则生成的方案。</span>
        <n-tag v-if="applied" size="small" type="info" :bordered="false">已应用到表单</n-tag>
      </div>

      <n-alert v-if="result.warning" type="warning" :bordered="false">{{ result.warning }}</n-alert>

      <div class="pp-ai-field">
        <span class="pp-ai-label">名称</span>
        <p class="pp-ai-value">{{ suggestion.name || '—' }}</p>
      </div>
      <div class="pp-ai-field">
        <span class="pp-ai-label">Key</span>
        <p class="pp-ai-value">
          <code class="pp-code">{{ suggestion.key || '—' }}</code>
        </p>
      </div>
      <div class="pp-ai-field">
        <span class="pp-ai-label">描述</span>
        <p class="pp-ai-value">{{ suggestion.description || '—' }}</p>
      </div>

      <div>
        <span class="pp-ai-label">推荐工具</span>
        <div v-if="recommendedTools.length" class="pp-chips">
          <n-tag v-for="key in recommendedTools" :key="key" size="small" :bordered="false" type="info">
            {{ toolLabel(key) }}
          </n-tag>
        </div>
        <span v-else class="pp-muted">没有推荐工具。</span>
      </div>

      <div>
        <span class="pp-ai-label">推荐插件</span>
        <div v-if="recommendedPlugins.length" class="pp-chips">
          <n-tag v-for="name in recommendedPlugins" :key="name" size="small" :bordered="false">
            {{ name }}
          </n-tag>
        </div>
        <span v-else class="pp-muted">没有推荐插件。</span>
      </div>

      <div v-if="suggestion.rationale">
        <span class="pp-ai-label">推荐理由</span>
        <p class="pp-ai-value">{{ suggestion.rationale }}</p>
      </div>

      <div>
        <span class="pp-ai-label">指令预览</span>
        <pre
          class="pp-ai-instructions"
          :class="{ 'is-expanded': expanded }"
        >{{ suggestion.instructions || '（没有生成指令）' }}</pre>
        <button
          v-if="String(suggestion.instructions || '').trim()"
          type="button"
          class="pp-link-btn"
          @click="expanded = !expanded"
        >
          {{ expanded ? '收起指令' : '展开完整指令' }}
        </button>
      </div>

      <div v-if="questions.length">
        <span class="pp-ai-label">待确认</span>
        <ul class="pp-ai-question-list">
          <li v-for="(question, index) in questions" :key="index">{{ question }}</li>
        </ul>
      </div>

      <div class="pp-ai-apply">
        <n-button type="primary" secondary block @click="apply">
          应用建议
        </n-button>
        <span class="pp-muted">
          应用后会覆盖名称、描述与指令（key 保持不变），并预选推荐插件；推荐工具会在步骤②高亮，勾选后才会生效。
        </span>
      </div>
    </div>
  </aside>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue';
import { NAlert, NButton, NIcon, NInput, NTag } from 'naive-ui';
import { SparklesOutline } from '@vicons/ionicons5';
import { aiSuggest, type BusinessAgentAiSuggestion, type BusinessAgentAiSuggestResult } from '@/api/business-agents';
import { uniqueStrings } from './types';

const props = defineProps<{
  agentId: string;
  /** Catalog key -> Chinese display name, to render recommended tools nicely. */
  toolNames: Record<string, string>;
}>();

const emit = defineEmits<{
  (e: 'apply', suggestion: BusinessAgentAiSuggestion): void;
}>();

const intent = ref('');
const loading = ref(false);
const error = ref('');
const result = ref<BusinessAgentAiSuggestResult | null>(null);
const expanded = ref(false);
const applied = ref(false);

const suggestion = computed<BusinessAgentAiSuggestion | null>(() => {
  return result.value && result.value.suggestion ? result.value.suggestion : null;
});

const recommendedTools = computed<string[]>(() => {
  const list = suggestion.value?.recommendedTools;
  return Array.isArray(list) ? uniqueStrings(list) : [];
});

const recommendedPlugins = computed<string[]>(() => {
  const list = suggestion.value?.recommendedPlugins;
  return Array.isArray(list) ? uniqueStrings(list) : [];
});

const questions = computed<string[]>(() => {
  const list = suggestion.value?.questions;
  return Array.isArray(list) ? list.filter((item) => String(item || '').trim()) : [];
});

const modelLabel = computed(() => {
  const model = result.value?.model;
  if (!model) return '';
  return model.displayName || model.name || '';
});

function toolLabel(key: string): string {
  const name = props.toolNames?.[key];
  return name && name !== key ? `${name}` : key;
}

function errorText(err: any): string {
  const detail = err?.response?.data?.detail;
  if (typeof detail === 'string' && detail) return detail;
  if (Array.isArray(detail)) {
    return detail.map((item: any) => item?.msg || JSON.stringify(item)).join('; ');
  }
  if (err?.code === 'ECONNABORTED') return '请求超时，模型仍在处理或服务繁忙';
  return err?.message || String(err);
}

async function generate(): Promise<void> {
  const text = String(intent.value || '').trim();
  if (!text || loading.value) return;
  loading.value = true;
  error.value = '';
  result.value = null;
  applied.value = false;
  expanded.value = false;
  try {
    const response = await aiSuggest(text, props.agentId);
    if (!response || !response.suggestion) {
      throw new Error('服务未返回建议内容');
    }
    result.value = response;
  } catch (err: any) {
    error.value = errorText(err);
  } finally {
    loading.value = false;
  }
}

function apply(): void {
  if (!suggestion.value) return;
  emit('apply', suggestion.value);
  applied.value = true;
}
</script>
