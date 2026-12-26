import type { UiComponentAction, UiComponentDisplay, UiComponentKind } from '@/api/ui-components';

/**
 * Data needed to render a UI component preview.
 * The editor passes its unsaved form state here; the list page passes a saved
 * component. HTML is rendered through iframe `srcdoc` only — never `v-html`.
 */
export interface UiComponentPreviewSource {
  kind: UiComponentKind;
  display?: UiComponentDisplay;
  name?: string;
  title?: string;
  description?: string;
  html?: string;
  schema?: { fields?: any[]; [key: string]: any } | null;
  actions?: UiComponentAction[] | null;
}

const KIND_LABEL: Record<UiComponentKind, string> = {
  form: '表单',
  component: '自定义组件',
  html: 'HTML 模板',
};

export function escapeHtml(value: unknown): string {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function text(value: unknown): string {
  return typeof value === 'string' ? value.trim() : '';
}

function previewDocument(title: string, body: string, extraStyle = ''): string {
  return [
    '<!doctype html>',
    '<html lang="zh-CN">',
    '<head>',
    '<meta charset="utf-8" />',
    '<meta name="viewport" content="width=device-width, initial-scale=1" />',
    `<title>${escapeHtml(title)}</title>`,
    '<style>',
    '* { box-sizing: border-box; }',
    'html, body { margin: 0; padding: 0; }',
    'body { min-height: 100vh; padding: 24px 16px; color: #16213d; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif; font-size: 14px; line-height: 1.6; background: radial-gradient(circle at 12% 0%, rgba(54, 106, 255, 0.1), transparent 34%), linear-gradient(180deg, #f6f8ff 0%, #f1f4fb 100%); }',
    '.preview-shell { width: 100%; max-width: 760px; margin: 0 auto; }',
    '.preview-card { overflow: hidden; border: 1px solid #e4eaf5; border-radius: 16px; background: #fff; box-shadow: 0 18px 44px rgba(22, 43, 94, 0.08), 0 2px 6px rgba(22, 43, 94, 0.04); }',
    '.preview-head { padding: 24px 26px 18px; border-bottom: 1px solid #eef2f8; }',
    '.preview-badge { display: inline-flex; align-items: center; border-radius: 999px; padding: 3px 10px; background: #eef4ff; color: #2b5bd7; font-size: 12px; font-weight: 650; letter-spacing: 0.01em; }',
    '.preview-title { margin: 12px 0 0; color: #111b3a; font-size: 22px; font-weight: 800; line-height: 1.35; overflow-wrap: anywhere; }',
    '.preview-desc { margin: 8px 0 0; color: #66758f; font-size: 13px; line-height: 1.7; white-space: pre-wrap; overflow-wrap: anywhere; }',
    '.preview-body { display: flex; flex-direction: column; gap: 16px; padding: 22px 26px 26px; }',
    '.field { display: flex; flex-direction: column; gap: 7px; min-width: 0; }',
    '.field-label { display: flex; align-items: center; gap: 5px; color: #26344f; font-size: 13px; font-weight: 650; overflow-wrap: anywhere; }',
    '.req { color: #d03050; font-weight: 800; }',
    '.mock-control { display: flex; align-items: center; justify-content: space-between; gap: 10px; min-height: 38px; padding: 8px 12px; border: 1px solid #dbe4f0; border-radius: 9px; background: #fbfcff; color: #9aa6b8; font-size: 13px; overflow-wrap: anywhere; }',
    '.mock-control.textarea { align-items: flex-start; min-height: 82px; }',
    '.mock-control.select::after { content: ""; flex: none; width: 6px; height: 6px; margin-right: 2px; border-right: 1.6px solid #8b98ae; border-bottom: 1.6px solid #8b98ae; transform: rotate(45deg); }',
    '.option-list { display: flex; flex-direction: column; gap: 7px; padding: 2px 0; }',
    '.option { display: flex; align-items: center; gap: 8px; color: #3e4e68; font-size: 13px; overflow-wrap: anywhere; }',
    '.option-box { flex: none; width: 15px; height: 15px; border: 1.5px solid #c3cfe0; border-radius: 4px; background: #fff; }',
    '.form-foot { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-top: 2px; padding-top: 18px; border-top: 1px dashed #e8edf6; }',
    '.form-foot-hint { color: #93a0b4; font-size: 12px; line-height: 1.5; }',
    '.mock-submit { display: inline-flex; flex: none; align-items: center; justify-content: center; padding: 8px 18px; border-radius: 9px; background: #366aff; color: #fff; font-size: 13px; font-weight: 650; box-shadow: 0 6px 14px rgba(54, 106, 255, 0.25); }',
    '.actions { display: flex; flex-direction: column; gap: 12px; }',
    '.action { padding: 16px; border: 1px solid #e6edf9; border-radius: 12px; background: #fbfcff; }',
    '.action-head { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 10px; }',
    '.action-btn { display: inline-flex; align-items: center; justify-content: center; padding: 7px 15px; border-radius: 8px; background: #366aff; color: #fff; font-size: 13px; font-weight: 650; box-shadow: 0 5px 12px rgba(54, 106, 255, 0.2); }',
    '.action-name { padding: 2px 7px; border: 1px solid #e2e9f5; border-radius: 5px; background: #fff; color: #73829b; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 11px; }',
    '.action-caption { margin: 11px 0 6px; color: #8a97ab; font-size: 12px; }',
    '.action-fields { display: flex; flex-wrap: wrap; gap: 6px; }',
    '.action-field { display: inline-flex; align-items: center; gap: 6px; padding: 4px 8px; border: 1px solid #e3eaf5; border-radius: 7px; background: #fff; font-size: 12px; color: #40506a; }',
    '.action-field code { color: #7c8aa1; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 11px; }',
    '.placeholder-card { padding: 46px 26px; border: 1px dashed #cfdaed; border-radius: 16px; background: rgba(255, 255, 255, 0.72); text-align: center; box-shadow: 0 10px 30px rgba(22, 43, 94, 0.04); }',
    '.placeholder-card .preview-badge { margin-bottom: 12px; }',
    '.placeholder-card h1 { margin: 0; color: #1a2947; font-size: 20px; font-weight: 800; line-height: 1.4; }',
    '.placeholder-card p { max-width: 430px; margin: 9px auto 0; color: #73819a; font-size: 13px; line-height: 1.75; }',
    '@media (max-width: 560px) { body { padding: 14px 10px; } .preview-head, .preview-body { padding-left: 18px; padding-right: 18px; } .preview-title { font-size: 19px; } .preview-card, .placeholder-card { border-radius: 13px; } }',
    extraStyle,
    '</style>',
    '</head>',
    '<body>',
    '<main class="preview-shell">',
    body,
    '</main>',
    '</body>',
    '</html>',
  ].join('\n');
}

function optionLabel(option: unknown): string {
  if (typeof option === 'string') return option;
  if (option && typeof option === 'object') {
    const record = option as Record<string, unknown>;
    return text(record.label) || text(record.value) || '';
  }
  return '';
}

function previewFieldHtml(rawField: any): string {
  const field = rawField && typeof rawField === 'object' ? rawField : {};
  const type = text(field.type).toLowerCase() || 'text';
  const label = text(field.label) || text(field.name) || '未命名字段';
  const placeholder = text(field.placeholder);
  const required = field.required === true;
  const options = Array.isArray(field.options) ? field.options : [];

  let control = '';
  if (type === 'checkbox') {
    if (options.length) {
      control = `<div class="option-list">${options
        .map((option: unknown) => `<span class="option"><i class="option-box"></i>${escapeHtml(optionLabel(option))}</span>`)
        .join('')}</div>`;
    } else {
      control = '<div class="mock-control">未配置选项</div>';
    }
  } else if (type === 'select') {
    control = `<div class="mock-control select">${escapeHtml(placeholder || `请选择${label}`)}</div>`;
  } else {
    let hint = placeholder || `请输入${label}`;
    let classes = 'mock-control';
    if (type === 'textarea') {
      classes += ' textarea';
      hint = placeholder || `请输入${label}`;
    } else if (type === 'number') {
      hint = placeholder || '请输入数字';
    } else if (type === 'date') {
      hint = placeholder || '请选择日期';
    } else if (type === 'file') {
      hint = placeholder || '选择文件';
    }
    control = `<div class="${classes}">${escapeHtml(hint)}</div>`;
  }

  return `<div class="field"><div class="field-label"><span>${escapeHtml(label)}</span>${
    required ? '<span class="req" aria-hidden="true">*</span>' : ''
  }</div>${control}</div>`;
}

function previewHeadHtml(source: UiComponentPreviewSource, kind: UiComponentKind): string {
  const title = text(source.title) || text(source.name) || '未命名组件';
  const description = text(source.description);
  return [
    '<header class="preview-head">',
    `<span class="preview-badge">${escapeHtml(KIND_LABEL[kind])} · 静态预览</span>`,
    `<h1 class="preview-title">${escapeHtml(title)}</h1>`,
    description ? `<p class="preview-desc">${escapeHtml(description)}</p>` : '',
    '</header>',
  ].join('');
}

function placeholderHtml(kind: UiComponentKind, title: string, message: string): string {
  return previewDocument(
    title,
    [
      '<section class="placeholder-card">',
      `<span class="preview-badge">${escapeHtml(KIND_LABEL[kind])} · 预览</span>`,
      `<h1>${escapeHtml(title)}</h1>`,
      `<p>${escapeHtml(message)}</p>`,
      '</section>',
    ].join(''),
  );
}

function buildFormPreviewHtml(source: UiComponentPreviewSource): string {
  const fields = Array.isArray(source.schema?.fields) ? source.schema!.fields! : [];
  const title = text(source.title) || text(source.name) || '未命名表单';
  if (!fields.length) {
    return placeholderHtml(
      'form',
      title,
      '尚未配置 schema 字段或 HTML。添加字段后，这里会显示内置表单的只读预览。',
    );
  }
  const body = [
    '<section class="preview-card">',
    previewHeadHtml(source, 'form'),
    '<div class="preview-body">',
    fields.map((field) => previewFieldHtml(field)).join('\n'),
    '<div class="form-foot">',
    '<span class="form-foot-hint">未配置 HTML · 内置只读预览</span>',
    '<span class="mock-submit">提交</span>',
    '</div>',
    '</div>',
    '</section>',
  ].join('');
  return previewDocument(title, body);
}

function buildComponentPreviewHtml(source: UiComponentPreviewSource): string {
  const actions = Array.isArray(source.actions) ? source.actions : [];
  const title = text(source.title) || text(source.name) || '未命名组件';
  if (!actions.length) {
    return placeholderHtml(
      'component',
      title,
      '尚未配置 actions 或 HTML。添加动作后，这里会显示内置组件动作的只读预览。',
    );
  }
  const actionsHtml = actions
    .map((action) => {
      const label = text(action?.label) || text(action?.name) || '未命名动作';
      const name = text(action?.name);
      const fields = action?.fields && typeof action.fields === 'object' ? Object.entries(action.fields) : [];
      const fieldsHtml = fields.length
        ? `<div class="action-caption">动作会附带以下字段：</div><div class="action-fields">${fields
            .map(
              ([key, fieldLabel]) =>
                `<span class="action-field">${escapeHtml(fieldLabel)} <code>${escapeHtml(key)}</code></span>`,
            )
            .join('')}</div>`
        : '';
      return [
        '<div class="action">',
        '<div class="action-head">',
        `<span class="action-btn">${escapeHtml(label)}</span>`,
        name ? `<code class="action-name">${escapeHtml(name)}</code>` : '',
        '</div>',
        fieldsHtml,
        '</div>',
      ].join('');
    })
    .join('\n');
  const body = [
    '<section class="preview-card">',
    previewHeadHtml(source, 'component'),
    '<div class="preview-body">',
    `<div class="actions">${actionsHtml}</div>`,
    '<div class="form-foot">',
    '<span class="form-foot-hint">未配置 HTML · 内置只读预览</span>',
    '<span class="form-foot-hint">动作按钮为静态示意</span>',
    '</div>',
    '</div>',
    '</section>',
  ].join('');
  return previewDocument(title, body);
}

/**
 * Renderable `srcdoc` for a component: the custom HTML when present, otherwise a
 * read-only built-in preview assembled from its schema fields / actions.
 */
export function buildPreviewHtml(source: UiComponentPreviewSource): string {
  const html = typeof source.html === 'string' ? source.html : '';
  if (html.trim()) return html;
  if (source.kind === 'form') return buildFormPreviewHtml(source);
  if (source.kind === 'component') return buildComponentPreviewHtml(source);
  const title = text(source.title) || text(source.name) || 'HTML 模板';
  return placeholderHtml('html', title, '尚未填写 HTML 模板。在编辑区填写后将在此实时预览。');
}
