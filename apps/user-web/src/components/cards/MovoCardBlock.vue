<script setup lang="ts">
import { computed } from 'vue'
import './builtins'
import './cards.css'
import { resolveCard } from './registry'
import type { CardBlock } from './types'

const props = defineProps<{ card: CardBlock }>()
const definition = computed(() => resolveCard(props.card.cardType))
</script>

<template>
  <section
    v-if="definition"
    class="movo-card"
    :class="`movo-card--${card.cardType}`"
    :data-card-type="card.cardType"
    :data-card-version="definition.version"
    :aria-label="card.title || card.cardType"
  >
    <header v-if="card.title || card.subtitle" class="movo-card__header">
      <h3 v-if="card.title" class="movo-card__title">{{ card.title }}</h3>
      <p v-if="card.subtitle" class="movo-card__subtitle">{{ card.subtitle }}</p>
    </header>
    <component :is="definition.component" :card="card" />
    <p v-if="card.note" class="movo-card__note">{{ card.note }}</p>
  </section>
</template>
