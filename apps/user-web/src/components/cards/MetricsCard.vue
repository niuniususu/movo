<script setup lang="ts">
import type { MetricsCardBlock } from './types'

defineProps<{ card: MetricsCardBlock }>()
</script>

<template>
  <div class="movo-metrics" role="list">
    <div
      v-for="(item, index) in card.items"
      :key="index"
      class="movo-metrics__item"
      :class="item.tone ? `movo-metrics__item--${item.tone}` : ''"
      role="listitem"
    >
      <span class="movo-metrics__label">{{ item.label }}</span>
      <div v-if="item.value !== undefined" class="movo-metrics__value">
        <span class="movo-metrics__number">{{ item.value }}</span>
        <span v-if="item.unit" class="movo-metrics__unit">{{ item.unit }}</span>
      </div>
      <p v-if="item.detail" class="movo-metrics__detail">{{ item.detail }}</p>
    </div>
  </div>
</template>
