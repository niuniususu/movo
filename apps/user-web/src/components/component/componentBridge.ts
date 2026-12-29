/**
 * Custom HTML component bridge (T-0099 §2.3, t12).
 *
 * A custom component is an admin-configured HTML page stored in the agent's
 * `pages[]` (`kind: "component"`, e.g. `poster-result`) and triggered by a
 * `payload.ui.type === "custom.<name>"` directive carrying a `componentId`.
 * `CustomComponentCard` renders it inline in the message stream inside an
 * opaque-origin `<iframe sandbox="allow-scripts allow-forms" srcdoc=...>`
 * (same sandbox level as interaction pages; no same-origin access, no token).
 *
 * This module has two halves:
 *  1. Page-side script (`componentBridgeScript` / `injectComponentBridge`),
 *     injected by the host into the srcdoc after the component HTML:
 *       - `window.MovoComponent.emit(action, payload)` → posts
 *         `movo:component-action {requestId, componentId, action, data}` to the
 *         host and resolves `{ok, error?, message?}` when the host answers with
 *         `movo:component-action-result {requestId, ok, error?, message?}`.
 *       - `MovoComponent.onInit(fn)` / `MovoComponent.getData()` /
 *         `MovoComponent.getTheme()` / `MovoComponent.componentId` /
 *         `MovoComponent.ready()`; the host sends
 *         `movo:component-init {componentId, data, theme}` once the card has
 *         loaded the page HTML + the `dataRef` payload. A `CustomEvent`
 *         `movo:component-init` (detail `{componentId, data, theme}`) is
 *         dispatched on `window` as well.
 *       - Theme: the bridge mirrors the host's `theme` (`'dark' | 'light'`) to
 *         `document.documentElement.dataset.movoTheme`. On a host theme switch
 *         the host posts `movo:component-theme {theme}`; the bridge updates the
 *         dataset and dispatches a `CustomEvent` `movo:component-theme`
 *         (detail `{theme}`) on `window`. Components that only read `data`
 *         are unaffected.
 *       - Reports document height as `movo:component-height {height}` so the
 *         card can size the opaque iframe without DOM access.
 *  2. Host-side helpers: `validateComponentAction` builds the single-line user
 *     message `[组件操作] {"componentId":"…","action":"…","data":…}` and
 *     enforces the 8000-char cap; `normalizeComponentRun` / height helpers.
 *
 * Security: the host only trusts `event.source === iframe.contentWindow`
 * (`event.origin` is the string `'null'` for an opaque sandbox). The
 * `componentId` in the action must equal the card's own componentId. The page
 * never receives the host auth token.
 */

export const COMPONENT_BRIDGE_ID = 'movo-component-bridge'
/** Prefix of the user message produced by a component action (agent-facing contract). */
export const COMPONENT_ACTION_PREFIX = '[组件操作]'
/** Max length (JS string length) of the whole single-line message, prefix included. */
export const COMPONENT_ACTION_MAX_CHARS = 8000
/** `action`: 1–64 chars, starts with a letter, then letters/digits/_ . : - */
export const COMPONENT_ACTION_PATTERN = /^[A-Za-z][A-Za-z0-9_.:-]{0,63}$/
/** The page-side `emit()` resolves `{ok:false,error:'timeout'}` after this long without a host answer. */
export const COMPONENT_ACTION_TIMEOUT_MS = 5000

export interface MovoComponentActionBody {
  componentId: string
  action: string
  data: any
}

export type ComponentActionValidation =
  | { ok: true; code: ''; message: ''; componentId: string; action: string; data: any; text: string }
  | { ok: false; code: 'component_mismatch' | 'invalid_action' | 'invalid_payload' | 'too_large'; message: string }

function invalid(code: 'component_mismatch' | 'invalid_action' | 'invalid_payload' | 'too_large', message: string): ComponentActionValidation {
  return { ok: false, code, message }
}

/** Escape U+2028/U+2029 so the JSON stays on one physical line in every consumer. */
function singleLineJson(value: unknown): string | null {
  try {
    const json = JSON.stringify(value)
    if (typeof json !== 'string') return null
    return json.replace(/\u2028/g, '\\u2028').replace(/\u2029/g, '\\u2029')
  } catch {
    return null
  }
}

/**
 * Host-side validation of a `movo:component-action` message. Builds the exact
 * user message text: `[组件操作] ` + single-line JSON
 * `{"componentId","action","data"}`. Over 8000 chars → rejected (nothing sent).
 */
export function validateComponentAction(raw: any, expectedComponentId: string): ComponentActionValidation {
  if (!raw || typeof raw !== 'object') return invalid('invalid_payload', '组件操作消息格式不正确')
  const componentId = typeof raw.componentId === 'string' ? raw.componentId : ''
  const expected = String(expectedComponentId || '')
  if (!expected || componentId !== expected) return invalid('component_mismatch', '组件操作被拒绝：组件标识不匹配')
  const action = typeof raw.action === 'string' ? raw.action.trim() : ''
  if (!COMPONENT_ACTION_PATTERN.test(action)) {
    return invalid('invalid_action', '组件动作无效：action 必须是 1–64 位、以字母开头的字母/数字/下划线/点/冒号/连字符')
  }
  const data = raw.data === undefined ? null : raw.data
  const json = singleLineJson({ componentId, action, data })
  if (json === null) return invalid('invalid_payload', '组件操作数据无法序列化为 JSON')
  const text = `${COMPONENT_ACTION_PREFIX} ${json}`
  if (text.length > COMPONENT_ACTION_MAX_CHARS) {
    return invalid('too_large', `组件操作内容过长（${text.length} 字符，最多 ${COMPONENT_ACTION_MAX_CHARS} 字符），已取消发送`)
  }
  return { ok: true, code: '', message: '', componentId, action, data, text }
}

/* ------------------------------------------------------------------ */
/* Page-side bridge script (inlined into the iframe srcdoc)            */
/* ------------------------------------------------------------------ */

export function componentBridgeScript(componentId: string): string {
  const idJson = JSON.stringify(String(componentId || ''))
  const maxChars = String(COMPONENT_ACTION_MAX_CHARS)
  const timeoutMs = String(COMPONENT_ACTION_TIMEOUT_MS)
  return String.raw`(function () {
  if (window.__movoComponentBridgeInstalled) return;
  window.__movoComponentBridgeInstalled = true;

  var COMPONENT_ID = ${idJson};
  var MAX_CHARS = ${maxChars};
  var TIMEOUT_MS = ${timeoutMs};
  var ACTION_RE = /^[A-Za-z][A-Za-z0-9_.:-]{0,63}$/;
  var seq = 0;
  var pending = {};
  var initData = null;
  var initReceived = false;
  var initWatchers = [];
  var currentTheme = '';

  function post(msg) {
    try { window.parent.postMessage(msg, '*'); return true; } catch (e) { return false; }
  }
  function clone(value) {
    try { return value === undefined ? null : JSON.parse(JSON.stringify(value)); } catch (e) { return null; }
  }
  function applyTheme(theme) {
    var value = theme === 'dark' ? 'dark' : (theme === 'light' ? 'light' : '');
    if (!value) return currentTheme;
    currentTheme = value;
    try {
      if (document.documentElement) document.documentElement.dataset.movoTheme = value;
    } catch (e) { /* documentElement unavailable */ }
    return value;
  }
  function settle(requestId, result) {
    var fn = pending[requestId];
    if (!fn) return;
    delete pending[requestId];
    try { fn(result); } catch (e) { /* callback error */ }
  }

  // MovoComponent.emit(action, payload) -> Promise<{ok:boolean, error?:string, message?:string}>
  // Never rejects. Invalid action / non-JSON payload / over the 8000-char limit
  // are rejected IN THE HOST as well: the request is still posted (a preview
  // iframe without a host resolves {ok:false,error:'timeout'} after TIMEOUT_MS)
  // so the host's card can show the reason and the page gets the same message.
  function emit(action, payload) {
    return new Promise(function (resolve) {
      // A malformed action is still posted: the host validates it, answers
      // invalid_action and shows the reason in the card (single source of truth).
      var act = typeof action === 'string' ? action.trim() : '';
      var data = payload === undefined ? null : payload;
      var json;
      try { json = JSON.stringify(data); } catch (e) { json = undefined; }
      if (json === undefined) {
        resolve({ ok: false, error: 'invalid_payload', message: 'data 必须是可序列化为 JSON 的值（不能有循环引用或 BigInt）' });
        return;
      }
      var normalized;
      try { normalized = JSON.parse(json); } catch (e) {
        resolve({ ok: false, error: 'invalid_payload', message: 'data 必须是可序列化为 JSON 的值' });
        return;
      }
      var requestId = 'c' + (++seq);
      var timer = setTimeout(function () {
        settle(requestId, { ok: false, error: 'timeout', message: '宿主未响应组件操作，请重试' });
      }, TIMEOUT_MS);
      pending[requestId] = function (result) { clearTimeout(timer); resolve(result); };
      var sent = post({ type: 'movo:component-action', requestId: requestId, componentId: COMPONENT_ID, action: act, data: normalized });
      if (!sent) {
        delete pending[requestId];
        clearTimeout(timer);
        resolve({ ok: false, error: 'post_failed', message: '无法把组件操作发送给宿主' });
      }
    });
  }

  window.addEventListener('message', function (event) {
    if (event.source !== window.parent) return;
    var msg = event.data;
    if (!msg || typeof msg !== 'object') return;
    if (msg.type === 'movo:component-init') {
      if (msg.componentId && String(msg.componentId) !== COMPONENT_ID) return;
      initData = clone(msg.data === undefined ? null : msg.data);
      initReceived = true;
      var initTheme = applyTheme(msg.theme);
      try {
        window.dispatchEvent(new CustomEvent('movo:component-init', { detail: { componentId: COMPONENT_ID, data: clone(initData), theme: initTheme } }));
      } catch (e) { /* CustomEvent unavailable */ }
      var list = initWatchers.slice();
      for (var i = 0; i < list.length; i += 1) {
        try { list[i].fn(clone(initData)); } catch (e) { /* page callback error */ }
      }
    } else if (msg.type === 'movo:component-theme') {
      var nextTheme = applyTheme(msg.theme);
      try {
        window.dispatchEvent(new CustomEvent('movo:component-theme', { detail: { theme: nextTheme } }));
      } catch (e) { /* CustomEvent unavailable */ }
    } else if (msg.type === 'movo:component-action-result') {
      settle(String(msg.requestId || ''), msg.ok
        ? { ok: true }
        : { ok: false, error: String(msg.error || 'rejected'), message: String(msg.message || '组件操作被宿主拒绝') });
    }
  });

  var api = {
    version: 1,
    componentId: COMPONENT_ID,
    emit: emit,
    onInit: function (fn) {
      if (typeof fn !== 'function') return function () {};
      var entry = { fn: fn };
      initWatchers.push(entry);
      if (initReceived) {
        setTimeout(function () { try { entry.fn(clone(initData)); } catch (e) { /* page callback error */ } }, 0);
      }
      return function () { var at = initWatchers.indexOf(entry); if (at >= 0) initWatchers.splice(at, 1); };
    },
    getData: function () { return initReceived ? clone(initData) : null; },
    getTheme: function () { return currentTheme || null; },
    ready: function () { return initReceived; }
  };
  try { window.MovoComponent = api; } catch (e) { /* frozen window */ }

  /* ---------------- Height reporting (card sizing) ---------------- */
  var lastHeight = 0;
  var heightQueued = false;
  function reportHeight() {
    heightQueued = false;
    try {
      var doc = document.documentElement;
      var body = document.body;
      var height = Math.max(
        doc ? doc.scrollHeight : 0,
        body ? body.scrollHeight : 0,
        doc ? doc.offsetHeight : 0
      );
      height = Math.ceil(height || 0);
      if (height <= 0 || Math.abs(height - lastHeight) < 1) return;
      lastHeight = height;
      post({ type: 'movo:component-height', height: height });
    } catch (e) { /* measurement is best effort */ }
  }
  function queueHeight() {
    if (heightQueued) return;
    heightQueued = true;
    try { window.requestAnimationFrame(reportHeight); } catch (e) { setTimeout(reportHeight, 16); }
  }
  window.addEventListener('load', queueHeight);
  window.addEventListener('resize', queueHeight);
  document.addEventListener('DOMContentLoaded', queueHeight);
  document.addEventListener('input', queueHeight);
  document.addEventListener('change', queueHeight);
  try {
    if (typeof ResizeObserver !== 'undefined') {
      var ro = new ResizeObserver(queueHeight);
      if (document.documentElement) ro.observe(document.documentElement);
      if (document.body) ro.observe(document.body);
    }
  } catch (e) { /* ResizeObserver unavailable */ }
  if (document.fonts && document.fonts.ready && document.fonts.ready.then) {
    document.fonts.ready.then(queueHeight).catch(function () {});
  }
  queueHeight();
  setTimeout(queueHeight, 60);
  setTimeout(queueHeight, 300);
  setTimeout(queueHeight, 800);
})();`
}

/**
 * Inject the component bridge into the component HTML so that `MovoComponent`
 * exists BEFORE the component's own scripts run (components call
 * `MovoComponent.onInit(...)` at load time). Inserted right after the opening
 * `<head>` tag; for fragments without a head, before the first `<script>` (or
 * at the end of the body when there is no script at all). Idempotent: a
 * document that already carries the bridge is returned unchanged.
 */
export function injectComponentBridge(html: string, componentId: string): string {
  const source = String(html || '')
  if (source.includes(`id="${COMPONENT_BRIDGE_ID}"`)) return source
  const script = `<script id="${COMPONENT_BRIDGE_ID}">${componentBridgeScript(componentId)}<\/script>`
  const headOpen = /<head(?:\s[^>]*)?>/i.exec(source)
  if (headOpen && typeof headOpen.index === 'number') {
    const at = headOpen.index + headOpen[0].length
    return `${source.slice(0, at)}${script}${source.slice(at)}`
  }
  const firstScript = source.search(/<script(?:\s|>)/i)
  if (firstScript >= 0) return `${source.slice(0, firstScript)}${script}${source.slice(firstScript)}`
  const lower = source.toLowerCase()
  let index = lower.lastIndexOf('</body>')
  if (index < 0) index = lower.lastIndexOf('</html>')
  if (index >= 0) return `${source.slice(0, index)}${script}${source.slice(index)}`
  return `${script}${source}`
}
