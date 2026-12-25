<script setup lang="ts">
import type { CompareTableCardBlock } from './types'

defineProps<{ card: CompareTableCardBlock }>()
</script>

<template>
  <div class="movo-compare">
    <table class="movo-compare__table">
      <thead>
        <tr>
          <th
            v-for="column in card.columns"
            :key="column.key"
            scope="col"
            :style="column.align ? { textAlign: column.align } : undefined"
          >
            {{ column.label }}
          </th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="(row, rowIndex) in card.rows" :key="rowIndex">
          <template v-for="(column, columnIndex) in card.columns" :key="column.key">
            <th
              v-if="columnIndex === 0"
              scope="row"
              :style="column.align ? { textAlign: column.align } : undefined"
            >
              {{ row[column.key] }}
            </th>
            <td
              v-else
              :style="column.align ? { textAlign: column.align } : undefined"
            >
              {{ row[column.key] }}
            </td>
          </template>
        </tr>
      </tbody>
    </table>
  </div>
</template>
