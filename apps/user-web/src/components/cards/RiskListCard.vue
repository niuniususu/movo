<script setup lang="ts">
import type { RiskLevel, RiskListCardBlock } from './types'

defineProps<{ card: RiskListCardBlock }>()

const RISK_LABELS: Record<RiskLevel, string> = {
  high: '高风险',
  medium: '中风险',
  low: '低风险',
}
</script>

<template>
  <ul class="movo-risks">
    <li
      v-for="(item, index) in card.items"
      :key="index"
      class="movo-risk"
      :class="`movo-risk--${item.level}`"
    >
      <div class="movo-risk__head">
        <span class="movo-risk__badge">{{ RISK_LABELS[item.level] }}</span>
        <span class="movo-risk__clause">
          <span class="movo-risk__clause-label">条款</span>
          {{ item.clause }}
        </span>
      </div>
      <dl class="movo-risk__body">
        <div class="movo-risk__row">
          <dt class="movo-risk__term">问题</dt>
          <dd class="movo-risk__desc">{{ item.issue }}</dd>
        </div>
        <div class="movo-risk__row">
          <dt class="movo-risk__term">建议</dt>
          <dd class="movo-risk__desc">{{ item.suggestion }}</dd>
        </div>
      </dl>
    </li>
  </ul>
</template>
