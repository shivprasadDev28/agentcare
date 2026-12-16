/* Shared helpers: DOM builder, API client, toasts, formatting. No dependencies. */
(function () {
  'use strict';

  /** h('div.cls#id', {attr: v, onclick: fn}, child, 'text', [children]) -> HTMLElement (text is always escaped) */
  function h(tag, attrs, ...kids) {
    const m = /^([a-z0-9]+)((?:[.#][\w-]+)*)$/i.exec(tag) || [null, tag, ''];
    const el = document.createElement(m[1]);
    (m[2].match(/[.#][\w-]+/g) || []).forEach(t => t[0] === '.' ? el.classList.add(t.slice(1)) : (el.id = t.slice(1)));
    if (attrs && (typeof attrs !== 'object' || attrs instanceof Node || Array.isArray(attrs))) { kids.unshift(attrs); attrs = null; }
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === 'class') el.className += (el.className ? ' ' : '') + v;
      else if (k === 'html') el.innerHTML = v;            // only for trusted static SVG
      else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
      else if (k === 'dataset') Object.assign(el.dataset, v);
      else el.setAttribute(k, v === true ? '' : v);
    }
    (function add(list) {
      for (const c of list) {
        if (c == null || c === false) continue;
        if (Array.isArray(c)) add(c);
        else el.appendChild(c instanceof Node ? c : document.createTextNode(String(c)));
      }
    })(kids);
    return el;
  }

  class ApiError extends Error {
    constructor(status, message) { super(message); this.status = status; }
  }

  async function api(path, opts = {}) {
    const init = { method: opts.method || 'GET', credentials: 'same-origin', headers: { Accept: 'application/json' } };
    if (opts.body !== undefined) { init.headers['Content-Type'] = 'application/json'; init.body = JSON.stringify(opts.body); }
    let res;
    try { res = await fetch(path, init); }
    catch (e) { throw new ApiError(0, 'Cannot reach the server. Check that the backend is running.'); }
    let data = null;
    try { data = await res.json(); } catch (_) { /* empty body */ }
    if (!res.ok) {
      const d = data && data.detail;
      throw new ApiError(res.status, typeof d === 'string' ? d : (Array.isArray(d) && d[0] && d[0].msg) || `Request failed (${res.status})`);
    }
    return data;
  }

  /** POST a chat message and consume the server-sent events stream. */
  async function streamMessage(chatId, body, on) {
    let res;
    try {
      res = await fetch(`/api/chats/${chatId}/messages?stream=1`, {
        method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' }, body: JSON.stringify(body),
      });
    } catch (e) { throw new ApiError(0, 'Cannot reach the server. Check that the backend is running.'); }
    if (!res.ok) {
      let d = null; try { d = (await res.json()).detail; } catch (_) {}
      throw new ApiError(res.status, typeof d === 'string' ? d : `Request failed (${res.status})`);
    }
    const reader = res.body.getReader(); const dec = new TextDecoder(); let buf = '';
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let i;
      while ((i = buf.indexOf('\n\n')) >= 0) {
        const block = buf.slice(0, i); buf = buf.slice(i + 2);
        let ev = 'message', data = '';
        for (const line of block.split('\n')) {
          if (line.startsWith('event:')) ev = line.slice(6).trim();
          else if (line.startsWith('data:')) data += line.slice(5).trim();
        }
        if (data) { try { on(ev, JSON.parse(data)); } catch (e) { console.error('bad event', e); } }
      }
    }
  }

  function toast(msg, kind = 'info') {
    let box = document.getElementById('toasts');
    if (!box) { box = h('div#toasts', { class: 'fixed z-[100] bottom-4 left-1/2 -translate-x-1/2 flex flex-col gap-2 items-center px-3', 'aria-live': 'polite' }); document.body.appendChild(box); }
    const t = h('div', { class: `msg-in max-w-md rounded-xl px-4 py-2.5 text-sm shadow-card ${kind === 'error' ? 'bg-signal text-white' : 'bg-ink text-white'}`, role: 'status' }, msg);
    box.appendChild(t); setTimeout(() => t.remove(), 4500);
  }

  const pct = p => `${Math.round(p * 1000) / 10}%`.replace(/\.0%$/, '%');
  const cap = s => s ? s[0].toUpperCase() + s.slice(1) : s;
  const LOGO = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" aria-hidden="true"><circle cx="4.5" cy="12" r="2.3" fill="currentColor" stroke="none"/><path d="M6.8 12H10c3 0 3-6 6-6h1.2M10 12c3 0 3 6 6 6h1.2"/><circle cx="19.3" cy="6" r="2.2"/><circle cx="19.3" cy="18" r="2.2"/></svg>`;
  const logo = (cls = 'w-6 h-6') => h('span', { class: cls + ' inline-block', html: LOGO });

  window.HA = { h, api, ApiError, streamMessage, toast, pct, cap, logo, LOGO };
})();
