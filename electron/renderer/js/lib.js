'use strict';
/* Small helpers shared by the Studio screens. No framework: every screen builds its DOM with h() and never
   puts user text into innerHTML, so a script line can never run as markup. */

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
    else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2).toLowerCase(), v);
    else if (k === 'for') el.htmlFor = v;
    else if (['value', 'checked', 'disabled', 'hidden', 'selected', 'readOnly', 'textContent'].includes(k)) el[k] = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid == null || kid === false) continue;
    el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

/* A <select>: options are [value, label] pairs (or {value,label,disabled}); the value is set after the options exist. */
function select(options, value, attrs = {}) {
  const el = h('select', { class: 'select', ...attrs },
    options.map((o) => {
      const [v, label, extra] = Array.isArray(o) ? o : [o.value, o.label, o];
      return h('option', { value: v, disabled: extra && extra.disabled }, label);
    }));
  el.value = value;
  if (el.value !== String(value) && el.options.length) el.selectedIndex = 0;
  return el;
}

const ICONS = {
  plus: 'M12 5v14M5 12h14',
  trash: 'M4 7h16M10 11v6M14 11v6M6 7l1 12h10l1-12M9 7V4h6v3',
  up: 'M6 14l6-6 6 6',
  down: 'M6 10l6 6 6-6',
  gear: 'M12 15a3 3 0 100-6 3 3 0 000 6zM19 12l2-1-2-4-2 1a7 7 0 00-2-1l-.5-2h-4L10 7a7 7 0 00-2 1L6 7l-2 4 2 1a7 7 0 000 2l-2 1 2 4 2-1a7 7 0 002 1l.5 2h4l.5-2a7 7 0 002-1l2 1 2-4-2-1a7 7 0 000-2z',
  check: 'M5 12l5 5 9-10',
  alert: 'M12 4l9 16H3zM12 10v4M12 17v.5',
  folder: 'M3 7h7l2 2h9v10H3z',
  copy: 'M9 9h10v11H9zM5 15V4h10',
  close: 'M6 6l12 12M18 6L6 18',
  play: 'M8 5l11 7-11 7z',
  spark: 'M12 3l2 6 6 2-6 2-2 6-2-6-6-2 6-2z',
  search: 'M11 18a7 7 0 100-14 7 7 0 000 14zM20 20l-4-4',
  film: 'M4 5h16v14H4zM8 5v14M16 5v14M4 9h4M4 15h4M16 9h4M16 15h4',
  mic: 'M12 15a3 3 0 003-3V6a3 3 0 00-6 0v6a3 3 0 003 3zM6 11a6 6 0 0012 0M12 17v4M9 21h6',
  star: 'M12 4l2.4 5 5.4.7-4 3.8 1 5.4-4.8-2.6-4.8 2.6 1-5.4-4-3.8 5.4-.7z',
};
function icon(name) {
  const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  s.setAttribute('viewBox', '0 0 24 24');
  s.setAttribute('class', 'ico');
  s.setAttribute('aria-hidden', 'true');
  const p = document.createElementNS('http://www.w3.org/2000/svg', 'path');
  p.setAttribute('d', ICONS[name] || '');
  s.append(p);
  return s;
}

/* ---- backend calls (Electron main process forwards these to the Flask server) */
async function call(endpoint, method = 'GET', body) {
  const res = await window.api.pythonRequest(endpoint, method, body);
  if (res.status >= 400) {
    const err = new Error((res.data && res.data.error) || `The request failed (${res.status}).`);
    err.status = res.status;
    err.data = res.data;          // the screen may need more than the message (for example which videos use a voice)
    throw err;
  }
  return res.data;
}

function debounce(fn, ms) {
  let t = null;
  const wrapped = (...a) => { clearTimeout(t); t = setTimeout(() => { t = null; fn(...a); }, ms); };
  wrapped.flush = (...a) => { if (t) { clearTimeout(t); t = null; fn(...a); } };
  wrapped.cancel = () => { clearTimeout(t); t = null; };
  wrapped.pending = () => t !== null;
  return wrapped;
}

/* ---- toasts */
function toast(message, kind = 'info') {
  let box = $('#toasts');
  if (!box) { box = h('div', { id: 'toasts', 'aria-live': 'polite' }); document.body.append(box); }
  const t = h('button', { class: `toast ${kind}`, type: 'button', title: 'Dismiss', onclick: () => t.remove() }, message);
  box.append(t);
  setTimeout(() => t.remove(), kind === 'error' ? 9000 : 3800);
}

/* ---- confirm dialog (a styled <dialog>, resolves true/false) */
function ask({ title, body, confirm = 'Continue', cancel = 'Cancel', danger = false }) {
  return new Promise((resolve) => {
    const dlg = h('dialog', { class: 'modal' },
      h('h2', {}, title),
      body ? h('p', {}, body) : null,
      h('div', { class: 'modal-actions' },
        h('button', { class: 'btn quiet', type: 'button', onclick: () => dlg.close('no') }, cancel),
        h('button', { class: `btn ${danger ? 'danger' : 'primary'}`, type: 'button', onclick: () => dlg.close('yes') }, confirm)));
    dlg.addEventListener('close', () => { resolve(dlg.returnValue === 'yes'); dlg.remove(); });
    document.body.append(dlg);
    dlg.showModal();
  });
}

/* Run an async action on a button: disables it, shows a busy label, reports errors as a toast. */
async function busy(btn, label, fn) {
  const text = btn ? btn.textContent : '';
  if (btn) { btn.disabled = true; btn.classList.add('is-busy'); if (label) btn.textContent = label; }
  try { return await fn(); } catch (e) { toast(e.message, 'error'); return undefined; } finally {
    if (btn && btn.isConnected) { btn.disabled = false; btn.classList.remove('is-busy'); btn.textContent = text; }
  }
}

const plural = (n, word, many) => `${n} ${n === 1 ? word : (many || word + 's')}`;
const titleCase = (s) => String(s || '').replace(/[_.]+/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const fileUrl = (p) => 'file:///' + String(p).replace(/\\/g, '/').replace(/^\/+/, '').split('/').map(encodeURIComponent).join('/').replace(/^([A-Za-z])%3A/, '$1:');
const words = (t) => String(t || '').trim().split(/\s+/).filter(Boolean).length;
const baseName = (p) => String(p || '').split(/[\\/]/).pop();
const ago = (ts) => {
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 90) return 'just now';
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} d ago`;
};
