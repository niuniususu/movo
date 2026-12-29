<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { fetchBusinessCapabilities, type BusinessCapabilityAgent, type BusinessCapabilityEntry } from '../../api/businessCapabilities'
import {
  collectAgentExamples,
  resolveAgentAvatar,
  type CapabilityAgentExamples,
  type CapabilityExample,
} from './capabilityLauncher'
import { useLocale } from '../../composables/i18n'

/**
 * New-conversation capability launcher.
 *
 * Shows the published business agents that opted into default-chat routing as
 * one-click prepared tasks. Clicking a card asks the chat shell to start an
 * agent-bound turn with the prepared prompt — no agent picker or extra dialog.
 *
 * Each card also renders the agent's public avatar (image URL or emoji/text,
 * falling back to the legacy icon / name initial). Agents that expose
 * `examplePrompts` get a compact row of clickable example chips below the
 * grid; clicking one uses the exact same `use` event as a capability card.
 * The existing `data-capability-*` attributes stay on the capability cards.
 */

const props = defineProps<{ disabled?: boolean }>()
const emit = defineEmits<{ (e: 'use', payload: { agentKey: string; agentName: string; title: string; prompt: string }): void }>()

const { locale } = useLocale()
const agents = ref<BusinessCapabilityAgent[]>([])
const loading = ref(false)

const entries = computed(() => agents.value.flatMap(agent => (Array.isArray(agent.capabilities) ? agent.capabilities : []).map(capability => ({
  agentKey: agent.key,
  agentName: agent.name,
  avatar: resolveAgentAvatar(agent),
  capability,
}))))
const agentExamples = computed(() => collectAgentExamples(agents.value))

function use(agentKey: string, agentName: string, capability: BusinessCapabilityEntry): void {
  if (props.disabled) return
  emit('use', { agentKey, agentName, title: capability.title, prompt: capability.prompt })
}

function useExample(group: CapabilityAgentExamples, example: CapabilityExample): void {
  if (props.disabled) return
  emit('use', { agentKey: group.key, agentName: group.agentName, title: example.title, prompt: example.prompt })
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
  <section v-if="entries.length || agentExamples.length" class="capability-launcher" data-capability-launcher :aria-label="locale === 'en' ? 'Quick capabilities' : '快捷能力'">
    <div class="capability-head">
      <span class="capability-eyebrow">{{ locale === 'en' ? 'Quick start' : '快捷能力' }}</span>
      <span class="capability-sub">{{ locale === 'en' ? 'Pick a prepared task, or type your own below' : '选一项直接开始，也可以在下方输入你的任务' }}</span>
    </div>
    <div v-if="entries.length" class="capability-grid">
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
          <span class="capability-card-icon" :class="{ 'capability-card-icon--image': entry.avatar.kind === 'image' }" aria-hidden="true">
            <img v-if="entry.avatar.kind === 'image'" class="capability-card-icon-img" :src="entry.avatar.src" alt="" loading="lazy" referrerpolicy="no-referrer" />
            <template v-else>{{ entry.avatar.text }}</template>
          </span>
          <span class="capability-card-title">{{ entry.capability.title }}</span>
          <span class="capability-card-go" aria-hidden="true">→</span>
        </span>
        <span v-if="entry.capability.description" class="capability-card-desc">{{ entry.capability.description }}</span>
        <span class="capability-card-from">{{ locale === 'en' ? `by ${entry.agentName}` : `由 ${entry.agentName} 提供` }}</span>
      </button>
    </div>
    <div v-if="agentExamples.length" class="capability-examples" data-capability-examples>
      <div
        v-for="group in agentExamples"
        :key="'examples::' + group.key"
        class="capability-example-group"
        :data-capability-example-group="group.key"
      >
        <span class="capability-example-agent">
          <span class="capability-example-avatar" :class="{ 'capability-example-avatar--image': group.avatar.kind === 'image' }" aria-hidden="true">
            <img v-if="group.avatar.kind === 'image'" class="capability-example-avatar-img" :src="group.avatar.src" alt="" loading="lazy" referrerpolicy="no-referrer" />
            <template v-else>{{ group.avatar.text }}</template>
          </span>
          <span class="capability-example-name">{{ group.displayName }}</span>
          <span v-if="group.profession" class="capability-example-profession">{{ group.profession }}</span>
        </span>
        <button
          v-for="example in group.examples"
          :key="group.key + '::' + example.prompt"
          type="button"
          class="capability-example-chip"
          :disabled="disabled"
          :title="example.prompt"
          :data-capability-example="example.prompt"
          :data-capability-example-agent="group.key"
          @click="useExample(group, example)"
        >{{ example.prompt }}</button>
      </div>
    </div>
  </section>
</template>

<style scoped>
.capability-launcher { margin: 0 0 18px; }
.capability-head { display: flex; align-items: baseline; gap: 8px; margin-bottom: 8px; padding: 0 2px; }
.capability-eyebrow { font-size: 12px; font-weight: 700; letter-spacing: .04em; color: var(--m-text, #4b5b75); }
.capability-sub { font-size: 11px; color: var(--m-muted, #8a97ad); }
.capability-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 9px; }
.capability-card {
  display: flex; flex-direction: column; align-items: stretch; gap: 5px;
  min-width: 0; padding: 11px 12px 10px; text-align: left; cursor: pointer;
  border: 1px solid var(--m-border, #e2e8f2); border-radius: 13px; background: var(--m-bg, #fff);
  box-shadow: 0 1px 2px rgba(28, 48, 86, .04);
  transition: border-color .16s, box-shadow .16s, transform .16s;
  font: inherit; color: inherit;
}
.capability-card:hover:not(:disabled) { border-color: var(--m-primary-border, #aebfdd); box-shadow: 0 6px 18px color-mix(in srgb, var(--m-primary, #3f5d9d) 16%, transparent); transform: translateY(-1px); }
.capability-card:focus-visible { outline: 2px solid var(--m-primary, #5b7fd1); outline-offset: 2px; }
.capability-card:disabled { opacity: .55; cursor: default; }
.capability-card-top { display: flex; align-items: center; gap: 7px; min-width: 0; }
.capability-card-icon {
  flex: none; display: grid; place-items: center; width: 22px; height: 22px; border-radius: 7px;
  background: var(--m-primary-soft, #edf2ff); color: var(--m-primary, #3f5d9d); font-size: 12px; font-weight: 760;
  line-height: 1; overflow: hidden;
}
.capability-card-icon--image { background: var(--m-bg-subtle, #f1f5f9); }
.capability-card-icon-img { display: block; width: 100%; height: 100%; object-fit: cover; }
.capability-card-title { flex: 1; min-width: 0; font-size: 13px; font-weight: 680; color: var(--m-text-strong, #1f2c44); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.capability-card-go { flex: none; color: var(--m-muted, #8ea0bf); font-size: 13px; transition: color .16s, transform .16s; }
.capability-card:hover:not(:disabled) .capability-card-go { color: var(--m-primary, #3f5d9d); transform: translateX(2px); }
.capability-card-desc { font-size: 11px; line-height: 1.5; color: var(--m-muted, #78869c); display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.capability-card-from { margin-top: 1px; font-size: 10px; color: var(--m-muted, #a0acbd); }
.capability-examples { display: flex; flex-direction: column; gap: 8px; margin-top: 10px; padding-top: 10px; border-top: 1px dashed var(--m-border, #e2e8f2); }
.capability-example-group { display: flex; align-items: center; flex-wrap: wrap; gap: 6px 7px; min-width: 0; }
.capability-example-agent { display: inline-flex; align-items: center; gap: 5px; flex: none; min-width: 0; }
.capability-example-avatar {
  flex: none; display: grid; place-items: center; width: 18px; height: 18px; border-radius: 6px;
  background: var(--m-primary-soft, #edf2ff); color: var(--m-primary, #3f5d9d);
  font-size: 10px; font-weight: 700; line-height: 1; overflow: hidden;
}
.capability-example-avatar--image { background: var(--m-bg-subtle, #f1f5f9); }
.capability-example-avatar-img { display: block; width: 100%; height: 100%; object-fit: cover; }
.capability-example-name { font-size: 11px; font-weight: 650; color: var(--m-text, #1f2c44); white-space: nowrap; }
.capability-example-profession { font-size: 10px; color: var(--m-muted, #8a97ad); white-space: nowrap; }
.capability-example-chip {
  display: inline-block; max-width: min(100%, 300px); padding: 3px 10px;
  border: 1px solid var(--m-border, #e2e8f2); border-radius: 999px;
  background: var(--m-bg-soft, #f8fafc); color: var(--m-text, #334155);
  font: inherit; font-size: 11px; line-height: 1.55; text-align: left;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  cursor: pointer; transition: border-color .16s, background-color .16s, color .16s;
}
.capability-example-chip:hover:not(:disabled) { border-color: var(--m-primary-border, #aebfdd); background: var(--m-primary-soft, #edf2ff); color: var(--m-primary, #3f5d9d); }
.capability-example-chip:focus-visible { outline: 2px solid var(--m-primary, #5b7fd1); outline-offset: 2px; }
.capability-example-chip:disabled { opacity: .55; cursor: default; }
@media (max-width: 760px) { .capability-grid { grid-template-columns: 1fr; } }
</style>
