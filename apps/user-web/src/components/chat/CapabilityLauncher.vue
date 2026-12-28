<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { fetchBusinessCapabilities, type BusinessCapabilityAgent, type BusinessCapabilityEntry } from '../../api/businessCapabilities'
import { useLocale } from '../../composables/i18n'

/**
 * New-conversation capability launcher.
 *
 * Shows the published business agents that opted into default-chat routing as
 * one-click prepared tasks. Clicking a card asks the chat shell to start an
 * agent-bound turn with the prepared prompt — no agent picker or extra dialog.
 */

const props = defineProps<{ disabled?: boolean }>()
const emit = defineEmits<{ (e: 'use', payload: { agentKey: string; agentName: string; title: string; prompt: string }): void }>()

const { locale } = useLocale()
const agents = ref<BusinessCapabilityAgent[]>([])
const loading = ref(false)

const entries = computed(() => agents.value.flatMap(agent => agent.capabilities.map(capability => ({
  agentKey: agent.key,
  agentName: agent.name,
  agentIcon: agent.icon || agent.name.slice(0, 1),
  capability,
}))))

function use(agentKey: string, agentName: string, capability: BusinessCapabilityEntry): void {
  if (props.disabled) return
  emit('use', { agentKey, agentName, title: capability.title, prompt: capability.prompt })
}

onMounted(async () => {
  loading.value = true
  try {
    agents.value = await fetchBusinessCapabilities()
  } catch {
    agents.value = []
  } finally {
    loading.value = false
  }
})
</script>

<template>
  <section v-if="entries.length" class="capability-launcher" data-capability-launcher :aria-label="locale === 'en' ? 'Quick capabilities' : '快捷能力'">
    <div class="capability-head">
      <span class="capability-eyebrow">{{ locale === 'en' ? 'Quick start' : '快捷能力' }}</span>
      <span class="capability-sub">{{ locale === 'en' ? 'Pick a prepared task, or type your own below' : '选一项直接开始，也可以在下方输入你的任务' }}</span>
    </div>
    <div class="capability-grid">
      <button
        v-for="entry in entries"
        :key="entry.agentKey + '::' + entry.capability.title"
        type="button"
        class="capability-card"
        :disabled="disabled"
        :data-capability-agent="entry.agentKey"
        :data-capability-title="entry.capability.title"
        @click="use(entry.agentKey, entry.agentName, entry.capability)"
      >
        <span class="capability-card-top">
          <span class="capability-card-icon" aria-hidden="true">{{ entry.agentIcon }}</span>
          <span class="capability-card-title">{{ entry.capability.title }}</span>
          <span class="capability-card-go" aria-hidden="true">→</span>
        </span>
        <span v-if="entry.capability.description" class="capability-card-desc">{{ entry.capability.description }}</span>
        <span class="capability-card-from">{{ locale === 'en' ? `by ${entry.agentName}` : `由 ${entry.agentName} 提供` }}</span>
      </button>
    </div>
  </section>
</template>

<style scoped>
.capability-launcher { margin: 0 0 18px; }
.capability-head { display: flex; align-items: baseline; gap: 8px; margin-bottom: 8px; padding: 0 2px; }
.capability-eyebrow { font-size: 12px; font-weight: 700; letter-spacing: .04em; color: #4b5b75; }
.capability-sub { font-size: 11px; color: #8a97ad; }
.capability-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 9px; }
.capability-card {
  display: flex; flex-direction: column; align-items: stretch; gap: 5px;
  min-width: 0; padding: 11px 12px 10px; text-align: left; cursor: pointer;
  border: 1px solid #e2e8f2; border-radius: 13px; background: #fff;
  box-shadow: 0 1px 2px rgba(28, 48, 86, .04);
  transition: border-color .16s, box-shadow .16s, transform .16s;
  font: inherit; color: inherit;
}
.capability-card:hover:not(:disabled) { border-color: #aebfdd; box-shadow: 0 6px 18px rgba(35, 60, 110, .1); transform: translateY(-1px); }
.capability-card:focus-visible { outline: 2px solid #5b7fd1; outline-offset: 2px; }
.capability-card:disabled { opacity: .55; cursor: default; }
.capability-card-top { display: flex; align-items: center; gap: 7px; min-width: 0; }
.capability-card-icon {
  flex: none; display: grid; place-items: center; width: 22px; height: 22px; border-radius: 7px;
  background: #edf2ff; color: #3f5d9d; font-size: 12px; font-weight: 760;
}
.capability-card-title { flex: 1; min-width: 0; font-size: 13px; font-weight: 680; color: #1f2c44; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.capability-card-go { flex: none; color: #8ea0bf; font-size: 13px; transition: color .16s, transform .16s; }
.capability-card:hover:not(:disabled) .capability-card-go { color: #3f5d9d; transform: translateX(2px); }
.capability-card-desc { font-size: 11px; line-height: 1.5; color: #78869c; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.capability-card-from { margin-top: 1px; font-size: 10px; color: #a0acbd; }
@media (max-width: 760px) { .capability-grid { grid-template-columns: 1fr; } }
</style>
