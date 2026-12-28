<template>
  <div class="compiled-preview">
    <div v-if="loading && !compiled" class="loading-line">
      <span class="spinner" /> {{ t('businessPacks.preview.compiling') }}
    </div>

    <div v-if="error || errors.length" class="error-box">
      <div class="error-title">{{ t('businessPacks.preview.failed') }}</div>
      <ul v-if="errors.length" class="error-list">
        <li v-for="(item, index) in errors" :key="index">{{ item }}</li>
      </ul>
      <p v-else class="error-message">{{ error }}</p>
    </div>

    <template v-if="compiled && !error && !errors.length">
      <div class="compile-hero" :class="{ refreshing: loading }">
        <div class="hero-mark">✓</div>
        <div class="hero-copy">
          <strong>{{ t('businessPacks.preview.success') }}</strong>
          <span>{{ t('businessPacks.preview.auto') }}</span>
        </div>
        <button class="fingerprint" type="button" :title="t('businessPacks.preview.copy')" @click="copyFingerprint">
          <span class="fingerprint-label">{{ t('businessPacks.preview.fingerprint') }}</span>
          <code>{{ compiled.fingerprint }}</code>
          <span class="copy-mark">{{ copied ? t('businessPacks.preview.copied') : t('businessPacks.preview.copy') }}</span>
        </button>
      </div>

      <div class="stat-grid">
        <div class="stat-card"><span class="stat-value">{{ compiled.ui.stages.length }}</span><span class="stat-label">{{ t('businessPacks.preview.stages') }}</span></div>
        <div class="stat-card"><span class="stat-value">{{ compiled.agent.toolAllowlist.length }}</span><span class="stat-label">{{ t('businessPacks.preview.tools') }}</span></div>
        <div class="stat-card"><span class="stat-value">{{ compiled.ui.standardBlocks.length }}</span><span class="stat-label">{{ t('businessPacks.preview.blocks') }}</span></div>
        <div class="stat-card"><span class="stat-value">{{ compiled.agent.instructions.length }}</span><span class="stat-label">{{ t('businessPacks.preview.chars') }}</span></div>
      </div>

      <n-alert v-if="compiled.warnings.length" type="warning" :bordered="false" class="preview-alert" :title="t('businessPacks.preview.warnings')">
        <ul class="warning-list">
          <li v-for="(item, index) in compiled.warnings" :key="index">{{ item }}</li>
        </ul>
      </n-alert>

      <section class="preview-section">
        <div class="section-label">{{ t('businessPacks.preview.baseAgents') }}</div>
        <div v-if="compiled.baseAgents.length" class="tag-cloud">
          <span v-for="agent in compiled.baseAgents" :key="agent.id" class="agent-chip">
            <span class="agent-dot" />{{ agent.name }}<em>{{ agent.id }}</em>
          </span>
        </div>
        <div v-else class="muted-line">{{ t('businessPacks.mode.custom') }} · {{ t('businessPacks.editor.role') }}</div>
      </section>

      <section class="preview-section">
        <div class="section-label">{{ t('businessPacks.preview.stageTimeline') }}</div>
        <div class="stage-timeline">
          <article v-for="(stage, index) in compiled.ui.stages" :key="stage.id" class="timeline-stage">
            <div class="stage-number">{{ index + 1 }}</div>
            <div class="stage-body">
              <div class="stage-heading">
                <strong>{{ stage.title }}</strong>
                <code>{{ stage.id }}</code>
              </div>
              <div class="stage-role">{{ stage.role || '—' }}<span v-if="stage.baseAgent"> · {{ stage.baseAgentName }}</span></div>
              <div class="chip-row">
                <span v-for="tool in stage.tools" :key="tool" class="mini-chip tool">{{ tool }}</span>
              </div>
              <div class="chip-row blocks-row">
                <span v-for="block in stage.uiBlocks" :key="block" class="mini-chip block">{{ block }}</span>
              </div>
              <div class="gate-line" :class="{ 'has-gate': stage.gate }">
                <template v-if="stage.gate">
                  <span class="gate-badge">{{ t('businessPacks.preview.gate') }}</span>
                  <span>{{ stage.gate.blockType }}</span>
                  <span class="gate-actions">{{ t('businessPacks.preview.actions') }}: {{ (stage.gate.actionKeys || []).join(' / ') || '—' }}</span>
                </template>
                <template v-else>{{ t('businessPacks.preview.gateNone') }}</template>
              </div>
            </div>
          </article>
        </div>
      </section>

      <section v-if="compiled.agent.entry?.routing?.enabled || (compiled.agent.entry?.capabilities || []).length" class="preview-section">
        <div class="section-label">通用对话入口与快捷能力（只在配置与新建会话页展示，运行时它就是这一个业务子 Agent）</div>
        <div class="muted-line">
          通用对话自动路由：{{ compiled.agent.entry?.routing?.enabled ? '开启' : '关闭' }}
          <template v-if="(compiled.agent.entry?.routing?.keywords || []).length">
            · 关键词：{{ (compiled.agent.entry?.routing?.keywords || []).join('、') }}
          </template>
        </div>
        <div v-if="(compiled.agent.entry?.capabilities || []).length" class="tag-cloud">
          <span v-for="item in compiled.agent.entry?.capabilities || []" :key="item.title" class="mini-chip block" :title="item.prompt">{{ item.title }}</span>
        </div>
        <div v-if="!(compiled.agent.entry?.capabilities || []).length" class="muted-line">还没有快捷能力卡片；可在左侧「通用对话路由与快捷能力」里填写。</div>
      </section>

      <section class="preview-section">
        <div class="section-label">{{ t('businessPacks.preview.tools') }}</div>
        <div class="tag-cloud">
          <span v-for="tool in compiled.agent.toolAllowlist" :key="tool" class="mini-chip tool">{{ tool }}</span>
        </div>
        <div class="section-note">{{ t('businessPacks.preview.runtimeHelpers') }}: business_pack_status · business_pack_restart</div>
      </section>

      <section class="preview-section">
        <div class="section-label">{{ t('businessPacks.preview.instructions') }}</div>
        <div class="section-note">下面这段是系统写给 AI 模型看的执行规范，里面的英文（config-drawer、actionKey 等）是卡片和按钮的内部名字，<strong>不需要你读懂或手写</strong>：只要在左边用中文写清业务要求、选好卡片，系统会自动把它翻译成这段规范。业务 Agent 实际运行用的就是这段最终指令，不存在另一份「未编译」的提示词。</div>
        <pre class="instructions-preview">{{ compiled.agent.instructions }}</pre>
      </section>

      <section class="preview-section">
        <div class="section-label">绑定的 UI 组件（来自 UI 组件库）</div>
        <div v-if="(compiled.ui.uiComponents || []).length" class="tag-cloud">
          <span v-for="item in compiled.ui.uiComponents" :key="item.key" class="mini-chip block">{{ item.title || item.name }} · {{ item.key }} · {{ item.kind }}</span>
        </div>
        <div v-else class="muted-line">未绑定 UI 组件。可在上方「UI 组件与业务子 Agent 绑定」里选择；应用后会成为业务 Agent 的 pages 快照。</div>
      </section>

      <section class="preview-section">
        <div class="section-label">可委派的业务子 Agent</div>
        <div v-if="(compiled.ui.subAgents || []).length" class="tag-cloud">
          <span v-for="item in compiled.ui.subAgents" :key="item.key" class="mini-chip tool">{{ item.name }} · delegate_to_{{ item.key }}</span>
        </div>
        <div v-else class="muted-line">未绑定业务子 Agent。绑定后会为其生成 delegate_to_&lt;key&gt; 专用委托工具并加入工具白名单。</div>
      </section>
    </template>

    <div v-else-if="!loading && !error && !errors.length" class="empty-preview">{{ t('businessPacks.preview.noInstructions') }}</div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue';
import { NAlert } from 'naive-ui';
import { t } from '@/composables/i18n';
import type { CompiledBusinessPack } from '@/api/business-packs';

const props = defineProps<{
  compiled: CompiledBusinessPack | null;
  errors: string[];
  error: string;
  loading: boolean;
}>();

const copied = ref(false);

async function copyFingerprint(): Promise<void> {
  const value = props.compiled?.fingerprint || '';
  if (!value || !navigator.clipboard) return;
  try {
    await navigator.clipboard.writeText(value);
    copied.value = true;
    window.setTimeout(() => { copied.value = false; }, 1400);
  } catch {
    copied.value = false;
  }
}
</script>

<style scoped>
.compiled-preview { display: flex; flex-direction: column; gap: 14px; }
.loading-line { display: flex; align-items: center; gap: 8px; color: #64748b; font-size: 12px; }
.spinner { width: 12px; height: 12px; border-radius: 50%; border: 2px solid #cbd5e1; border-top-color: #3157d5; animation: spin .8s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
.error-box { border: 1px solid #f2c4be; background: #fff5f3; border-radius: 12px; padding: 13px 14px; }
.error-title { font-weight: 700; color: #9f2c22; font-size: 13px; margin-bottom: 8px; }
.error-message { margin: 0; color: #9f2c22; font-size: 12px; line-height: 1.55; word-break: break-word; }
.error-list { margin: 0; padding-left: 18px; color: #9f2c22; font-size: 12px; line-height: 1.65; }
.compile-hero { display: flex; align-items: center; gap: 10px; border: 1px solid #bfe6d8; background: linear-gradient(135deg, #effbf6, #f8fffc); border-radius: 14px; padding: 12px; transition: opacity .2s; }
.compile-hero.refreshing { opacity: .62; }
.hero-mark { display: grid; place-items: center; flex: none; width: 28px; height: 28px; border-radius: 50%; background: #0f8a64; color: white; font-weight: 800; font-size: 14px; }
.hero-copy { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.hero-copy strong { color: #125c47; font-size: 13px; }
.hero-copy span { color: #4d7e70; font-size: 11px; }
.fingerprint { margin-left: auto; display: inline-flex; flex-direction: column; align-items: flex-end; gap: 1px; border: 1px solid #c7e7db; background: rgba(255,255,255,.76); border-radius: 9px; padding: 5px 8px; cursor: pointer; font: inherit; }
.fingerprint:hover { background: #fff; border-color: #7cc9b2; }
.fingerprint-label { font-size: 9px; letter-spacing: .12em; text-transform: uppercase; color: #648b80; }
.fingerprint code { color: #0c5d47; font-size: 11px; font-family: ui-monospace, 'SFMono-Regular', Consolas, monospace; }
.copy-mark { color: #6c8b83; font-size: 9px; }
.stat-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 7px; }
.stat-card { display: flex; flex-direction: column; gap: 2px; border: 1px solid #e3e9f2; background: #f8fafd; border-radius: 10px; padding: 8px 9px; }
.stat-value { font-size: 17px; font-weight: 760; color: #1c2b4a; line-height: 1.15; font-variant-numeric: tabular-nums; }
.stat-label { font-size: 10px; color: #718096; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.preview-alert :deep(.n-alert-body) { padding: 0; }
.preview-alert { border-radius: 11px; }
.warning-list { margin: 0; padding-left: 16px; font-size: 11px; line-height: 1.55; }
.preview-section { display: flex; flex-direction: column; gap: 7px; }
.section-label { font-size: 10px; font-weight: 750; letter-spacing: .12em; text-transform: uppercase; color: #6b7c98; }
.section-note { color: #8a99ae; font-size: 10px; line-height: 1.45; }
.tag-cloud { display: flex; flex-wrap: wrap; gap: 5px; }
.agent-chip { display: inline-flex; align-items: center; gap: 5px; padding: 4px 8px; border-radius: 999px; background: #eef3ff; color: #24428a; font-size: 11px; font-weight: 650; }
.agent-chip em { font-style: normal; font-weight: 400; color: #6e82aa; font-size: 10px; }
.agent-dot { width: 5px; height: 5px; border-radius: 50%; background: #4e72d9; }
.mini-chip { display: inline-flex; align-items: center; padding: 2px 6px; border-radius: 5px; font-size: 10px; line-height: 1.45; font-family: ui-monospace, 'SFMono-Regular', Consolas, monospace; word-break: break-all; }
.mini-chip.tool { background: #f0f4fa; color: #3c5072; border: 1px solid #e5ebf4; }
.mini-chip.block { background: #f5f0fb; color: #5c3e83; border: 1px solid #eee5f8; }
.muted-line { font-size: 11px; color: #7b8ba4; }
.stage-timeline { display: flex; flex-direction: column; gap: 8px; }
.timeline-stage { display: flex; gap: 9px; border: 1px solid #e2e8f1; border-radius: 11px; padding: 9px; background: #fff; }
.stage-number { flex: none; display: grid; place-items: center; width: 22px; height: 22px; border-radius: 7px; background: #23345c; color: #fff; font-size: 11px; font-weight: 700; }
.stage-body { min-width: 0; flex: 1; display: flex; flex-direction: column; gap: 5px; }
.stage-heading { display: flex; align-items: baseline; gap: 7px; flex-wrap: wrap; }
.stage-heading strong { font-size: 12px; color: #1d2b46; }
.stage-heading code { font-size: 9px; color: #8a99ae; font-family: ui-monospace, Consolas, monospace; }
.stage-role { font-size: 10px; color: #687991; }
.chip-row { display: flex; flex-wrap: wrap; gap: 4px; }
.blocks-row { opacity: .88; }
.gate-line { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; font-size: 10px; color: #8a99ae; padding-top: 2px; }
.gate-line.has-gate { color: #835817; }
.gate-badge { padding: 1px 5px; border-radius: 4px; background: #fff0d6; color: #8c5a10; font-weight: 700; }
.gate-actions { color: #9a7b4e; }
.instructions-preview { margin: 0; max-height: 280px; overflow: auto; padding: 11px; border-radius: 10px; background: #131c2e; color: #d5def0; font-size: 10px; line-height: 1.65; white-space: pre-wrap; word-break: break-word; font-family: ui-monospace, 'SFMono-Regular', Consolas, monospace; }
.empty-preview { color: #8a99ae; font-size: 12px; text-align: center; padding: 30px 8px; }
</style>
