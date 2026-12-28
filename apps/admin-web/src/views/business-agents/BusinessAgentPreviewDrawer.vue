<template>
  <n-drawer :show="show" :width="720" @update:show="emit('update:show', $event)">
    <n-drawer-content :title="agent ? `配置预览 · ${agent.name}` : '配置预览'" closable>
      <div v-if="!agent" class="bp-empty">没有可预览的业务 Agent。</div>
      <template v-else>
        <header class="bp-head">
          <div class="bp-head-main">
            <h2>{{ agent.name }}</h2>
            <code>{{ agent.key }}</code>
            <p>{{ agent.description || '（暂无描述）' }}</p>
          </div>
          <div class="bp-head-tags">
            <n-tag size="small" :bordered="false" :type="agent.status === 'active' ? 'success' : agent.status === 'disabled' ? 'default' : 'warning'">
              {{ agent.status || 'draft' }}
            </n-tag>
            <span class="bp-version">草稿 r{{ agent.draftRevision || 0 }} · 已发布 v{{ agent.publishedVersion || 0 }}</span>
          </div>
        </header>

        <n-alert v-if="packMeta" type="info" :bordered="false" class="bp-pack-banner">
          <strong>由业务包「{{ packMeta.packId }}」v{{ packMeta.packVersion }} 生成</strong>
          <span>{{ packMeta.mode === 'custom' ? '自定义流程' : '基础 Agent 组合' }} · 指纹 {{ packMeta.fingerprint }}</span>
          <span>提示词、工具白名单由业务包渲染并作为唯一来源；模型 / 技能 / 知识 / 插件仍可在此 Agent 上单独调整。</span>
        </n-alert>

        <n-alert v-else type="default" :bordered="false" class="bp-pack-banner">
          这是手工配置 / 非业务包管理的业务 Agent：指令为该 Agent 自己的提示词，不经过业务包渲染。
        </n-alert>

        <div class="bp-stats">
          <div class="bp-stat"><strong>{{ (agent.toolAllowlist || []).length }}</strong><span>工具</span></div>
          <div class="bp-stat"><strong>{{ (agent.pages || []).length }}</strong><span>UI 页面 / 组件</span></div>
          <div class="bp-stat"><strong>{{ (agent.subAgents || []).length }}</strong><span>业务子 Agent</span></div>
          <div class="bp-stat"><strong>{{ packStages.length }}</strong><span>流程阶段</span></div>
          <div class="bp-stat"><strong>{{ (agent.instructions || '').length }}</strong><span>提示词字数</span></div>
        </div>

        <section v-if="packStages.length" class="bp-section">
          <div class="bp-section-title">业务流程（来自业务包）</div>
          <div class="bp-stages">
            <article v-for="(stage, index) in packStages" :key="stage.id || index" class="bp-stage">
              <div class="bp-stage-no">{{ index + 1 }}</div>
              <div class="bp-stage-body">
                <strong>{{ stage.title || stage.id }}</strong>
                <span class="bp-stage-meta">{{ stage.role || '—' }}<template v-if="stage.baseAgent"> · {{ stage.baseAgent }}</template><template v-if="stage.gate"> · 确认闸门：{{ stage.gate.blockType }}</template></span>
                <div class="bp-chips">
                  <span v-for="tool in (stage.tools || [])" :key="tool" class="bp-chip tool">{{ tool }}</span>
                  <span v-for="block in (stage.uiBlocks || [])" :key="block" class="bp-chip block">{{ block }}</span>
                </div>
              </div>
            </article>
          </div>
        </section>

        <section v-if="routingEnabled || routingKeywords.length || capabilityEntries.length" class="bp-section">
          <div class="bp-section-title">
            通用对话入口与快捷能力
            <span class="bp-section-note">只在配置与新建会话页展示；真实对话里它就是这一个业务子 Agent</span>
          </div>
          <div class="bp-pack-banner">
            通用对话自动路由：{{ routingEnabled ? '开启' : '关闭' }}
            <template v-if="routingKeywords.length"> · 意图关键词：{{ routingKeywords.join('、') }}</template>
          </div>
          <div v-if="capabilityEntries.length" class="bp-chips" style="margin-top: 8px">
            <span v-for="item in capabilityEntries" :key="item.title" class="bp-chip block" :title="item.prompt">{{ item.title }}</span>
          </div>
          <div v-else class="bp-empty">还没有快捷能力卡片；可在业务包工作台「通用对话路由与快捷能力」或本 Agent 的入口配置（entry.capabilities）中填写。</div>
        </section>

        <section class="bp-section">
          <div class="bp-section-title">
            最终系统提示词
            <span class="bp-section-note">就是运行时使用的 prompt（业务包渲染结果；不再另设「未编译」版）</span>
          </div>
          <pre class="bp-prompt">{{ agent.instructions || '（无提示词）' }}</pre>
        </section>

        <section class="bp-section">
          <div class="bp-section-title">工具白名单 <span class="bp-section-note">{{ (agent.toolAllowlist || []).length }} 个</span></div>
          <div v-if="(agent.toolAllowlist || []).length" class="bp-chips">
            <span v-for="tool in agent.toolAllowlist" :key="tool" class="bp-chip tool">{{ tool }}</span>
          </div>
          <div v-else class="bp-empty">未限制工具（空白名单）</div>
        </section>

        <section class="bp-section">
          <div class="bp-section-title">UI 页面 / 组件 <span class="bp-section-note">{{ (agent.pages || []).length }} 个</span></div>
          <div v-if="(agent.pages || []).length" class="bp-pages">
            <div v-for="page in agent.pages" :key="page.id" class="bp-page-card">
              <div class="bp-page-head">
                <strong>{{ page.title || page.name || page.id }}</strong>
                <code>{{ page.id }}</code>
                <n-tag size="tiny" :bordered="false" type="info">{{ page.kind || 'form' }}</n-tag>
                <span class="bp-page-display">{{ page.display || 'inline' }}</span>
              </div>
              <div v-if="page.schema && page.schema.fields" class="bp-page-meta">
                字段：{{ (page.schema.fields || []).map((f: any) => f.label || f.name).join('、') }}
              </div>
              <div v-if="(page.actions || []).length" class="bp-page-meta">
                动作：{{ (page.actions || []).map((a: any) => `${a.label || a.name} (${a.name})`).join('、') }}
              </div>
              <details class="bp-page-preview">
                <summary>展开组件预览</summary>
                <iframe :srcdoc="page.html || ''" sandbox="allow-scripts" class="bp-page-frame" title="UI component preview" />
              </details>
            </div>
          </div>
          <div v-else class="bp-empty">未绑定 UI 页面或组件。</div>
        </section>

        <section class="bp-section">
          <div class="bp-section-title">业务子 Agent <span class="bp-section-note">{{ (agent.subAgents || []).length }} 个（通过 delegate_to_&lt;key&gt; 委派）</span></div>
          <div v-if="(agent.subAgents || []).length" class="bp-subs">
            <div v-for="sub in agent.subAgents" :key="sub.key" class="bp-sub-card">
              <strong>{{ sub.key }}</strong>
              <code>{{ sub.key }} → delegate_to_{{ sub.key }}</code>
              <p>{{ sub.description || '（无说明）' }}</p>
            </div>
          </div>
          <div v-else class="bp-empty">未绑定业务子 Agent。</div>
        </section>

        <section class="bp-section">
          <div class="bp-section-title">其它运行绑定</div>
          <div class="bp-bind-grid">
            <div><span>模型</span><strong>{{ modelLabel }}</strong></div>
            <div><span>技能</span><strong>{{ (agent.skillIds || []).length }} 个</strong></div>
            <div><span>知识库</span><strong>{{ (agent.knowledgeBaseIds || []).length }} 个</strong></div>
            <div><span>插件</span><strong>{{ (agent.pluginIds || []).length }} 个</strong></div>
            <div><span>flows</span><strong>{{ (agent.flows || []).length }} 条</strong></div>
            <div><span>uiBindings</span><strong>{{ (agent.uiBindings || []).length }} 条</strong></div>
          </div>
        </section>
      </template>
    </n-drawer-content>
  </n-drawer>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import { NAlert, NDrawer, NDrawerContent, NTag } from 'naive-ui';
import type { BusinessAgent } from '@/api/business-agents';

const props = defineProps<{ show: boolean; agent: BusinessAgent | null }>();
const emit = defineEmits<{ (event: 'update:show', value: boolean): void }>();

const modelLabel = computed(() => {
  const agent: any = props.agent;
  return agent?.modelName || agent?.modelInstanceId || '默认模型';
});

const packMeta = computed<any>(() => {
  const entry: any = (props.agent as any)?.entry;
  const meta = entry && typeof entry === 'object' ? entry.businessPack : null;
  return meta && typeof meta === 'object' && meta.packId ? meta : null;
});

const packStages = computed<any[]>(() => {
  const stages = packMeta.value?.stages;
  return Array.isArray(stages) ? stages : [];
});

const entryConfig = computed<any>(() => {
  const entry: any = (props.agent as any)?.entry;
  return entry && typeof entry === 'object' ? entry : {};
});
const routingEnabled = computed(() => Boolean(entryConfig.value.routing?.enabled));
const routingKeywords = computed<string[]>(() => (
  Array.isArray(entryConfig.value.routing?.keywords)
    ? entryConfig.value.routing.keywords.map((item: any) => String(item)).filter(Boolean)
    : []
));
const capabilityEntries = computed<any[]>(() => (
  Array.isArray(entryConfig.value.capabilities)
    ? entryConfig.value.capabilities.filter((item: any) => item && typeof item === 'object' && item.title && item.prompt)
    : []
));
</script>

<style scoped>
.bp-empty { color: #8a99ae; font-size: 12px; padding: 6px 0; }
.bp-head { display: flex; justify-content: space-between; gap: 16px; padding: 4px 0 12px; border-bottom: 1px solid #e8edf4; }
.bp-head-main h2 { margin: 0 0 2px; font-size: 18px; color: #17243e; }
.bp-head-main code { font-size: 11px; color: #7f8fa8; }
.bp-head-main p { margin: 6px 0 0; font-size: 12px; color: #5c6f8c; line-height: 1.6; }
.bp-head-tags { display: flex; flex-direction: column; align-items: flex-end; gap: 6px; flex: none; }
.bp-version { font-size: 11px; color: #7f8fa8; white-space: nowrap; }
.bp-pack-banner { margin: 12px 0 0; border-radius: 10px; display: flex; flex-direction: column; gap: 3px; font-size: 12px; line-height: 1.6; }
.bp-stats { display: grid; grid-template-columns: repeat(5, 1fr); gap: 8px; margin: 14px 0 4px; }
.bp-stat { border: 1px solid #e4eaf3; border-radius: 10px; padding: 8px 10px; display: flex; flex-direction: column; gap: 1px; background: #fafbfe; }
.bp-stat strong { font-size: 17px; color: #1d3050; }
.bp-stat span { font-size: 10px; color: #7d8da5; }
.bp-section { margin-top: 18px; }
.bp-section-title { font-size: 12px; font-weight: 700; color: #33496b; letter-spacing: .03em; margin-bottom: 8px; display: flex; align-items: baseline; flex-wrap: wrap; gap: 6px; }
.bp-section-note { font-weight: 400; color: #8a99ae; font-size: 10px; }
.bp-stages { display: flex; flex-direction: column; gap: 8px; }
.bp-stage { display: flex; gap: 10px; border: 1px solid #e4eaf3; border-radius: 11px; padding: 9px 11px; background: #fff; }
.bp-stage-no { flex: none; width: 22px; height: 22px; border-radius: 7px; background: #eaf1ff; color: #2e56c9; display: grid; place-items: center; font-size: 11px; font-weight: 700; }
.bp-stage-body { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.bp-stage-body strong { font-size: 12px; color: #1b2c47; }
.bp-stage-meta { font-size: 10px; color: #7b8ca5; }
.bp-chips { display: flex; flex-wrap: wrap; gap: 4px; }
.bp-chip { border-radius: 6px; padding: 1px 7px; font-size: 10px; line-height: 1.7; }
.bp-chip.tool { background: #eef4ff; color: #2e4f97; }
.bp-chip.block { background: #f0f8f4; color: #256a4d; }
.bp-prompt { margin: 0; max-height: 280px; overflow: auto; padding: 12px; border-radius: 10px; background: #131c2e; color: #d5def0; font-size: 11px; line-height: 1.65; white-space: pre-wrap; word-break: break-word; }
.bp-pages { display: flex; flex-direction: column; gap: 8px; }
.bp-page-card { border: 1px solid #e4eaf3; border-radius: 11px; padding: 9px 11px; background: #fff; }
.bp-page-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.bp-page-head strong { font-size: 12px; color: #1b2c47; }
.bp-page-head code { font-size: 10px; color: #8191a9; }
.bp-page-display { font-size: 10px; color: #8a99ae; }
.bp-page-meta { font-size: 10px; color: #6f819b; margin-top: 4px; line-height: 1.6; }
.bp-page-preview summary { cursor: pointer; font-size: 11px; color: #3157d5; margin-top: 6px; }
.bp-page-frame { width: 100%; height: 260px; border: 1px solid #e4eaf3; border-radius: 8px; margin-top: 6px; background: #fff; }
.bp-subs { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.bp-sub-card { border: 1px solid #e4eaf3; border-radius: 11px; padding: 9px 11px; background: #fff; display: flex; flex-direction: column; gap: 3px; }
.bp-sub-card strong { font-size: 12px; color: #1b2c47; }
.bp-sub-card code { font-size: 10px; color: #3157d5; }
.bp-sub-card p { margin: 0; font-size: 10px; color: #7b8ca5; line-height: 1.55; }
.bp-bind-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
.bp-bind-grid > div { border: 1px solid #e4eaf3; border-radius: 10px; padding: 7px 10px; display: flex; flex-direction: column; gap: 2px; background: #fafbfe; }
.bp-bind-grid span { font-size: 10px; color: #8a99ae; }
.bp-bind-grid strong { font-size: 11px; color: #2b3f60; word-break: break-word; }
</style>
