<script setup lang="ts">
import type { ChecklistCardBlock } from './types'

defineProps<{ card: ChecklistCardBlock }>()
</script>

<template>
  <ul class="movo-checklist">
    <li
      v-for="(item, index) in card.items"
      :key="index"
      class="movo-checklist__item"
      :class="{ 'is-checked': item.checked }"
    >
      <span
        class="movo-checklist__box"
        role="img"
        :aria-label="item.checked ? '已完成' : '未完成'"
      >
        <svg v-if="item.checked" viewBox="0 0 12 12" aria-hidden="true">
          <path
            d="M2.5 6.2 5 8.7l4.5-5"
            fill="none"
            stroke="currentColor"
            stroke-width="1.8"
            stroke-linecap="round"
            stroke-linejoin="round"
          />
        </svg>
      </span>
      <span class="movo-checklist__body">
        <span class="movo-checklist__label">{{ item.label }}</span>
        <span v-if="item.detail" class="movo-checklist__detail">{{ item.detail }}</span>
      </span>
    </li>
  </ul>
</template>
