<template>
  <n-alert v-if="warnings.length" class="kb-health" type="warning" :show-icon="true" role="status">
    <template #header>{{ t('knowledgeLoop.health.title') }}</template>
    <ul class="kb-health-list">
      <li v-for="warning in warnings" :key="warning.code">
        <strong>{{ t(`knowledgeLoop.health.${warning.code}.title`) }}</strong>
        <p>{{ t(`knowledgeLoop.health.${warning.code}.body`) }}</p>
      </li>
    </ul>
    <p class="kb-health-note">{{ t('knowledgeLoop.health.note') }}</p>
  </n-alert>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import { NAlert } from 'naive-ui';
import { t } from '@/composables/i18n';
import { knowledgeBindingWarnings, type KnowledgeBindingFields } from './knowledgeBindingHealth';

const props = defineProps<{ fields: KnowledgeBindingFields }>();
const warnings = computed(() => knowledgeBindingWarnings(props.fields));
</script>

<style scoped>
.kb-health { margin: 12px 0 4px; border-radius: 10px; }
.kb-health-list { margin: 0; padding-left: 18px; display: flex; flex-direction: column; gap: 8px; }
.kb-health-list li { font-size: 12.5px; line-height: 1.6; }
.kb-health-list strong { font-weight: 600; }
.kb-health-list p { margin: 2px 0 0; opacity: 0.9; }
.kb-health-note { margin: 8px 0 0; font-size: 12px; opacity: 0.78; line-height: 1.55; }
</style>
