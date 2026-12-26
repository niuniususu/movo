/**
 * iframe bridge for editable HTML artifacts (T-0096 §4.2).
 *
 * The artifact html is rendered in a sandboxed iframe
 * (`sandbox="allow-scripts allow-forms"`, deliberately WITHOUT
 * `allow-same-origin`). The host therefore cannot touch the iframe DOM; all
 * interaction goes through `postMessage` with this injected script:
 *
 *   host  -> iframe : {type:'movo:artifact-mode', mode:'view'|'edit'|'comment'}
 *                     {type:'movo:artifact-serialize'}
 *   iframe -> host  : {type:'movo:artifact-ready'}
 *                     {type:'movo:artifact-html', html}
 *                     {type:'movo:artifact-comment', anchor:{selector,text,rect}, comment}
 *
 * `edit` makes leaf text elements contenteditable; `serialize` strips all
 * editing/comment helpers and the bridge itself, keeps `<!doctype html>`, and
 * returns the full document. `comment` overlays a capture layer: click an
 * element or drag a rectangle, type a comment, and the anchor (stable CSS
 * selector, first 200 chars of text, document-normalized rect) is posted back.
 */

export const ARTIFACT_BRIDGE_ID = 'movo-artifact-bridge'

const BRIDGE_SCRIPT = String.raw`(function () {
  'use strict';
  var BRIDGE_ID = 'movo-artifact-bridge';
  var STYLE_ID = 'movo-artifact-bridge-style';
  var OVERLAY_ID = 'movo-artifact-overlay';
  var BOX_ID = 'movo-artifact-comment-box';
  var SELECTION_ID = 'movo-artifact-selection';
  var EDIT_CLASS = 'movo-artifact-editing';
  var TARGET_CLASS = 'movo-artifact-comment-target';
  var EDITABLE_SELECTOR = 'h1,h2,h3,h4,h5,h6,p,li,td,th,blockquote,figcaption,dt,dd';
  var BLOCK_TAGS = { DIV: 1, SECTION: 1, ARTICLE: 1, ASIDE: 1, HEADER: 1, FOOTER: 1, NAV: 1, MAIN: 1, TABLE: 1, THEAD: 1, TBODY: 1, TFOOT: 1, TR: 1, UL: 1, OL: 1, DL: 1, P: 1, H1: 1, H2: 1, H3: 1, H4: 1, H5: 1, H6: 1, BLOCKQUOTE: 1, PRE: 1, FIGURE: 1, FORM: 1, FIELDSET: 1, LI: 1, TD: 1, TH: 1, DT: 1, DD: 1, FIGCAPTION: 1, HR: 1 };
  var CSS_TEXT = '.movo-artifact-editing { outline: 1.5px dashed #60a5fa !important; outline-offset: 2px; cursor: text; } .movo-artifact-editing:focus { outline: 2px solid #2563eb !important; background-color: rgba(219,234,254,.22); } .movo-artifact-comment-target { outline: 2px solid #f59e0b !important; outline-offset: 2px; background-color: rgba(253,230,138,.25) !important; } #movo-artifact-overlay { position: fixed; left: 0; top: 0; right: 0; bottom: 0; z-index: 2147483000; cursor: crosshair; background: transparent; } #movo-artifact-selection { position: fixed; z-index: 2147483001; border: 2px solid #f59e0b; background: rgba(253,230,138,.28); border-radius: 4px; pointer-events: none; box-sizing: border-box; } #movo-artifact-comment-box { position: fixed; z-index: 2147483002; width: 280px; max-width: calc(100vw - 16px); background: #ffffff; color: #0f172a; border: 1px solid #cbd5e1; border-radius: 10px; box-shadow: 0 8px 28px rgba(15,23,42,.22); padding: 10px; font: 13px/1.45 sans-serif; box-sizing: border-box; text-align: left; } #movo-artifact-comment-box textarea { display: block; width: 100%; box-sizing: border-box; min-height: 64px; resize: vertical; border: 1px solid #cbd5e1; border-radius: 8px; padding: 6px 8px; font: inherit; color: #0f172a; background: #ffffff; outline: none; } #movo-artifact-comment-box textarea:focus { border-color: #2563eb; box-shadow: 0 0 0 2px rgba(37,99,235,.18); } #movo-artifact-comment-box .movo-ab-actions { display: flex; justify-content: flex-end; gap: 6px; margin-top: 8px; } #movo-artifact-comment-box button { font: inherit; border-radius: 7px; padding: 4px 12px; cursor: pointer; border: 1px solid #cbd5e1; background: #ffffff; color: #475569; } #movo-artifact-comment-box button.movo-ab-primary { background: #2563eb; border-color: #2563eb; color: #ffffff; }';

  var mode = 'view';
  var editable = [];
  var overlay = null;
  var selectionBox = null;
  var commentBox = null;
  var pendingAnchor = null;
  var drag = null;

  function post(msg) {
    try { window.parent.postMessage(msg, '*'); } catch (err) { /* parent unavailable */ }
  }

  function ensureStyle() {
    if (document.getElementById(STYLE_ID)) return;
    var style = document.createElement('style');
    style.id = STYLE_ID;
    style.textContent = CSS_TEXT;
    (document.head || document.documentElement).appendChild(style);
  }

  function dropEmptyClass(el) {
    try { if (el && el.getAttribute && el.getAttribute('class') === '') el.removeAttribute('class'); } catch (err) {}
  }

  /* ----------------------------- edit mode ----------------------------- */

  function hasBlockChild(el) {
    var kids = el.children || [];
    for (var i = 0; i < kids.length; i += 1) {
      if (BLOCK_TAGS[kids[i].tagName]) return true;
    }
    return false;
  }

  function applyEdit() {
    ensureStyle();
    var nodes = document.querySelectorAll(EDITABLE_SELECTOR);
    for (var i = 0; i < nodes.length; i += 1) {
      var el = nodes[i];
      if (!el || el.closest('#' + BOX_ID)) continue;
      if (hasBlockChild(el)) continue;
      try {
        el.setAttribute('contenteditable', 'true');
        el.classList.add(EDIT_CLASS);
        editable.push(el);
      } catch (err) {}
    }
  }

  function clearEdit() {
    for (var i = 0; i < editable.length; i += 1) {
      var el = editable[i];
      try {
        el.removeAttribute('contenteditable');
        el.classList.remove(EDIT_CLASS);
        dropEmptyClass(el);
      } catch (err) {}
    }
    editable = [];
    try {
      var leftovers = document.querySelectorAll('[contenteditable]');
      for (var j = 0; j < leftovers.length; j += 1) {
        leftovers[j].removeAttribute('contenteditable');
      }
      var marked = document.querySelectorAll('.' + EDIT_CLASS);
      for (var k = 0; k < marked.length; k += 1) {
        marked[k].classList.remove(EDIT_CLASS);
        dropEmptyClass(marked[k]);
      }
    } catch (err) {}
  }

  /* ---------------------------- comment mode --------------------------- */

  function escId(id) {
    if (window.CSS && typeof window.CSS.escape === 'function') return window.CSS.escape(id);
    return String(id).replace(/[^a-zA-Z0-9_-]/g, function (ch) { return '\\' + ch; });
  }

  function cssPath(el) {
    if (!el || el.nodeType !== 1) return '';
    if (el.id) return '#' + escId(el.id);
    var parts = [];
    var node = el;
    while (node && node.nodeType === 1) {
      var tag = String(node.tagName || '').toLowerCase();
      if (tag === 'body' || tag === 'html') { parts.unshift(tag); break; }
      if (node.id) { parts.unshift('#' + escId(node.id)); break; }
      var index = 1;
      var sib = node;
      while ((sib = sib.previousElementSibling)) {
        if (sib.tagName === node.tagName) index += 1;
      }
      parts.unshift(tag + ':nth-of-type(' + index + ')');
      node = node.parentElement;
    }
    return parts.join(' > ');
  }

  function textOf(el) {
    var text = '';
    try { text = el.innerText || el.textContent || ''; } catch (err) { text = ''; }
    return String(text).replace(/\s+/g, ' ').trim().slice(0, 200);
  }

  function round4(value) { return Math.round(value * 10000) / 10000; }
  function clamp01(value) { return Math.max(0, Math.min(1, value)); }

  function docSize() {
    var de = document.documentElement;
    var body = document.body;
    var w = Math.max(de ? de.scrollWidth : 0, body ? body.scrollWidth : 0, window.innerWidth || 0, 1);
    var h = Math.max(de ? de.scrollHeight : 0, body ? body.scrollHeight : 0, window.innerHeight || 0, 1);
    return { w: w, h: h };
  }

  function rectOfElement(el) {
    var rect = el.getBoundingClientRect();
    var size = docSize();
    var sx = window.pageXOffset || window.scrollX || 0;
    var sy = window.pageYOffset || window.scrollY || 0;
    return {
      x: round4(clamp01((rect.left + sx) / size.w)),
      y: round4(clamp01((rect.top + sy) / size.h)),
      w: round4(clamp01(rect.width / size.w)),
      h: round4(clamp01(rect.height / size.h))
    };
  }

  function rectOfViewportBox(box) {
    var size = docSize();
    var sx = window.pageXOffset || window.scrollX || 0;
    var sy = window.pageYOffset || window.scrollY || 0;
    return {
      x: round4(clamp01((box.left + sx) / size.w)),
      y: round4(clamp01((box.top + sy) / size.h)),
      w: round4(clamp01((box.right - box.left) / size.w)),
      h: round4(clamp01((box.bottom - box.top) / size.h))
    };
  }

  function eligibleAt(x, y) {
    var previous = overlay ? overlay.style.pointerEvents : '';
    if (overlay) overlay.style.pointerEvents = 'none';
    var list = [];
    try { list = document.elementsFromPoint(x, y) || []; } catch (err) { list = []; }
    if (!list.length) {
      var one = document.elementFromPoint(x, y);
      list = one ? [one] : [];
    }
    if (overlay) overlay.style.pointerEvents = previous;
    for (var i = 0; i < list.length; i += 1) {
      var el = list[i];
      if (!el || el.nodeType !== 1) continue;
      if (overlay && (el === overlay || overlay.contains(el))) continue;
      var tag = el.tagName;
      if (tag === 'HTML' || tag === 'BODY' || tag === 'SCRIPT' || tag === 'STYLE' || tag === 'HEAD' || tag === 'META' || tag === 'LINK' || tag === 'TITLE') continue;
      if (el.closest && el.closest('#' + BOX_ID)) continue;
      return el;
    }
    return document.body || document.documentElement;
  }

  function removeNode(node) {
    if (node && node.parentNode) node.parentNode.removeChild(node);
  }

  function removeCommentBox() {
    removeNode(commentBox);
    commentBox = null;
  }

  function clearTargetHighlight() {
    var marked = document.querySelectorAll('.' + TARGET_CLASS);
    for (var i = 0; i < marked.length; i += 1) {
      marked[i].classList.remove(TARGET_CLASS);
      dropEmptyClass(marked[i]);
    }
  }

  function clearSelection() {
    pendingAnchor = null;
    removeNode(selectionBox);
    selectionBox = null;
    removeCommentBox();
    clearTargetHighlight();
  }

  function placeSelectionBox(left, top, right, bottom) {
    removeNode(selectionBox);
    selectionBox = document.createElement('div');
    selectionBox.id = SELECTION_ID;
    selectionBox.setAttribute('data-artifact-selection', '');
    selectionBox.style.left = Math.round(left) + 'px';
    selectionBox.style.top = Math.round(top) + 'px';
    selectionBox.style.width = Math.max(2, Math.round(right - left)) + 'px';
    selectionBox.style.height = Math.max(2, Math.round(bottom - top)) + 'px';
    (document.body || document.documentElement).appendChild(selectionBox);
  }

  function showCommentBox(el) {
    removeCommentBox();
    ensureStyle();
    commentBox = document.createElement('div');
    commentBox.id = BOX_ID;
    commentBox.setAttribute('data-artifact-comment-box', '');
    var textarea = document.createElement('textarea');
    textarea.setAttribute('data-artifact-comment-input', '');
    textarea.setAttribute('placeholder', '输入修改意见，例如：把这里改成…');
    textarea.setAttribute('rows', '3');
    var actions = document.createElement('div');
    actions.className = 'movo-ab-actions';
    var cancel = document.createElement('button');
    cancel.type = 'button';
    cancel.setAttribute('data-artifact-comment-cancel', '');
    cancel.textContent = '取消';
    var add = document.createElement('button');
    add.type = 'button';
    add.className = 'movo-ab-primary';
    add.setAttribute('data-artifact-comment-add', '');
    add.textContent = '添加';
    actions.appendChild(cancel);
    actions.appendChild(add);
    commentBox.appendChild(textarea);
    commentBox.appendChild(actions);
    (document.body || document.documentElement).appendChild(commentBox);

    var rect = el.getBoundingClientRect();
    var vw = window.innerWidth || 800;
    var vh = window.innerHeight || 600;
    var boxW = Math.min(280, vw - 16);
    var boxH = 136;
    var left = Math.min(Math.max(8, rect.left), Math.max(8, vw - boxW - 8));
    var top = rect.bottom + 8;
    if (top + boxH > vh - 8) top = Math.max(8, rect.top - boxH - 8);
    commentBox.style.left = Math.round(left) + 'px';
    commentBox.style.top = Math.round(top) + 'px';

    function submit() {
      var text = String(textarea.value || '').trim();
      if (!text) { try { textarea.focus(); } catch (err) {} return; }
      var anchor = pendingAnchor;
      if (!anchor) return;
      post({ type: 'movo:artifact-comment', anchor: anchor, comment: text });
      clearSelection();
    }
    add.addEventListener('click', function (event) {
      event.preventDefault();
      event.stopPropagation();
      submit();
    });
    cancel.addEventListener('click', function (event) {
      event.preventDefault();
      event.stopPropagation();
      clearSelection();
    });
    textarea.addEventListener('keydown', function (event) {
      if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
        event.preventDefault();
        submit();
      }
    });
    try { textarea.focus(); } catch (err) {}
  }

  function chooseTarget(el, anchor) {
    clearTargetHighlight();
    removeNode(selectionBox);
    selectionBox = null;
    pendingAnchor = anchor;
    try { el.classList.add(TARGET_CLASS); } catch (err) {}
    showCommentBox(el);
  }

  function onOverlayDown(event) {
    if (event.button !== undefined && event.button !== 0) return;
    event.preventDefault();
    event.stopPropagation();
    clearSelection();
    drag = { x: event.clientX, y: event.clientY, moved: false };
  }

  function onWindowMove(event) {
    if (!drag) return;
    var dx = event.clientX - drag.x;
    var dy = event.clientY - drag.y;
    if (!drag.moved && Math.sqrt(dx * dx + dy * dy) < 6) return;
    drag.moved = true;
    var left = Math.min(drag.x, event.clientX);
    var top = Math.min(drag.y, event.clientY);
    var right = Math.max(drag.x, event.clientX);
    var bottom = Math.max(drag.y, event.clientY);
    placeSelectionBox(left, top, right, bottom);
  }

  function onWindowUp(event) {
    if (!drag) return;
    var start = drag;
    drag = null;
    if (start.moved) {
      var left = Math.min(start.x, event.clientX);
      var top = Math.min(start.y, event.clientY);
      var right = Math.max(start.x, event.clientX);
      var bottom = Math.max(start.y, event.clientY);
      if (right - left < 4 || bottom - top < 4) {
        clearSelection();
        return;
      }
      var target = eligibleAt(start.x, start.y);
      var box = { left: left, top: top, right: right, bottom: bottom };
      var dragAnchor = {
        selector: cssPath(target),
        text: textOf(target),
        rect: rectOfViewportBox(box)
      };
      chooseTarget(target, dragAnchor);
      placeSelectionBox(left, top, right, bottom);
      return;
    }
    var el = eligibleAt(event.clientX, event.clientY);
    var rect = el.getBoundingClientRect();
    var anchor = {
      selector: cssPath(el),
      text: textOf(el),
      rect: rectOfElement(el)
    };
    chooseTarget(el, anchor);
    placeSelectionBox(rect.left, rect.top, rect.right, rect.bottom);
  }

  function onWindowKey(event) {
    if (event.key === 'Escape') clearSelection();
  }

  function bindComment() {
    if (overlay) return;
    ensureStyle();
    overlay = document.createElement('div');
    overlay.id = OVERLAY_ID;
    overlay.setAttribute('data-artifact-overlay', '');
    (document.body || document.documentElement).appendChild(overlay);
    overlay.addEventListener('mousedown', onOverlayDown, true);
    window.addEventListener('mousemove', onWindowMove, true);
    window.addEventListener('mouseup', onWindowUp, true);
    window.addEventListener('keydown', onWindowKey, true);
  }

  function unbindComment() {
    if (overlay) {
      overlay.removeEventListener('mousedown', onOverlayDown, true);
      removeNode(overlay);
    }
    overlay = null;
    window.removeEventListener('mousemove', onWindowMove, true);
    window.removeEventListener('mouseup', onWindowUp, true);
    window.removeEventListener('keydown', onWindowKey, true);
    drag = null;
    clearSelection();
  }

  /* ------------------------------ lifecycle ---------------------------- */

  function cleanupMode() {
    clearEdit();
    unbindComment();
  }

  function setMode(next) {
    if (next !== 'view' && next !== 'edit' && next !== 'comment') next = 'view';
    if (next === mode) return;
    cleanupMode();
    mode = next;
    if (mode === 'edit') applyEdit();
    else if (mode === 'comment') bindComment();
  }

  function serialize() {
    var previousMode = mode;
    cleanupMode();
    mode = 'view';
    try {
      var styleEl = document.getElementById(STYLE_ID);
      removeNode(styleEl);
      var scriptEl = document.getElementById(BRIDGE_ID);
      removeNode(scriptEl);
      var editableLeft = document.querySelectorAll('[contenteditable]');
      for (var i = 0; i < editableLeft.length; i += 1) editableLeft[i].removeAttribute('contenteditable');
      var marked = document.querySelectorAll('.' + EDIT_CLASS);
      for (var j = 0; j < marked.length; j += 1) {
        marked[j].classList.remove(EDIT_CLASS);
        dropEmptyClass(marked[j]);
      }
      var targets = document.querySelectorAll('.' + TARGET_CLASS);
      for (var k = 0; k < targets.length; k += 1) {
        targets[k].classList.remove(TARGET_CLASS);
        dropEmptyClass(targets[k]);
      }
      var html = '<!doctype html>\n' + document.documentElement.outerHTML;
      post({ type: 'movo:artifact-html', html: html });
    } catch (err) {
      post({ type: 'movo:artifact-html', html: '' });
    }
    if (previousMode !== 'view') {
      mode = previousMode;
      if (mode === 'edit') applyEdit();
      else if (mode === 'comment') bindComment();
    }
  }

  window.addEventListener('message', function (event) {
    if (event.source !== window.parent) return;
    var data = event.data;
    if (!data || typeof data !== 'object' || typeof data.type !== 'string') return;
    if (data.type === 'movo:artifact-mode') setMode(String(data.mode || 'view'));
    else if (data.type === 'movo:artifact-serialize') serialize();
  });

  post({ type: 'movo:artifact-ready' });
})();`

/** The raw bridge script (exported for tests). */
export function artifactBridgeScript(): string {
  return BRIDGE_SCRIPT
}

/**
 * Inject the bridge script into an artifact html document, right before the
 * closing `</body>` (or `</html>` / at the end for fragments).
 */
export function injectArtifactBridge(html: string): string {
  const source = String(html || '')
  const script = `<script id="${ARTIFACT_BRIDGE_ID}">${BRIDGE_SCRIPT}<\/script>`
  const lower = source.toLowerCase()
  let index = lower.lastIndexOf('</body>')
  if (index < 0) index = lower.lastIndexOf('</html>')
  if (index >= 0) return `${source.slice(0, index)}${script}${source.slice(index)}`
  return `${source}${script}`
}
