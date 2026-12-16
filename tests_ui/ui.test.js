const { JSDOM } = require('jsdom'); const fs = require('fs');
const BASE = process.env.BASE_URL || 'http://127.0.0.1:8000', WEB = require('path').join(__dirname, '..', 'web');
let pass = 0; const ok = (c, m) => { if (!c) { console.log('FAIL ' + m); process.exitCode = 1; throw new Error(m); } pass++; console.log('PASS ' + m); };
const sleep = ms => new Promise(r => setTimeout(r, ms));
async function until(fn, m, t = 60000) { const t0 = Date.now(); for (;;) { let v; try { v = fn(); } catch (_) {} if (v) return v; if (Date.now() - t0 > t) ok(false, 'timeout waiting for: ' + m); await sleep(150); } }

let cookie = '';
const jarFetch = async (url, o = {}) => {
  const res = await fetch(url.startsWith('http') ? url : BASE + url, { ...o, headers: { ...(o.headers || {}), Cookie: cookie }, redirect: 'manual' });
  const sc = res.headers.getSetCookie ? res.headers.getSetCookie() : [];
  for (const c of sc) { const kv = c.split(';')[0]; if (kv.endsWith('=') ) cookie = ''; else cookie = kv; }
  return res;
};

async function openPage(path = '/chat') {
  const html = fs.readFileSync(WEB + '/chat.html', 'utf8').replace(/<script src="https[^"]*"><\/script>/g, '').replace(/<link[^>]*>/g, '');
  const dom = new JSDOM(html, { url: BASE + path, runScripts: 'outside-only', pretendToBeVisual: true });
  const w = dom.window;
  w.fetch = jarFetch; w.TextDecoder = TextDecoder; w.matchMedia = () => ({ matches: true, addEventListener() {} });
  w.HTMLElement.prototype.scrollTo = function () {};
  w.eval(fs.readFileSync(WEB + '/static/common.js', 'utf8'));
  w.eval(fs.readFileSync(WEB + '/static/chat.js', 'utf8'));
  return w;
}
const q = (w, s) => w.document.querySelector(s), qa = (w, s) => [...w.document.querySelectorAll(s)];
const send = (w, text) => { const i = q(w, '#input'); i.value = text; i.dispatchEvent(new w.Event('input')); q(w, '#composer').requestSubmit(); };

(async () => {
  // sign up + sign in through the same API the login page uses
  const email = 'ui' + Date.now() + '@example.com';
  await jarFetch('/api/auth/register', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: 'Ravi Kumar', email, password: 'Strong123', age: 41, gender: 'male' }) });
  const lr = await jarFetch('/api/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ email, password: 'Strong123' }) });
  ok(lr.status === 200 && cookie.startsWith('ha_session='), 'login via API sets session cookie');

  let w = await openPage();
  await until(() => q(w, '#u-name').textContent.trim() === 'Ravi Kumar', 'user name shown in sidebar');
  ok(q(w, '#u-meta').textContent.includes('41'), 'age/gender shown');
  w.__seen = ''; new w.MutationObserver(ms => ms.forEach(m => m.addedNodes.forEach(n => { w.__seen += (n.textContent || '') + ' '; }))).observe(q(w, '#thread'), { childList: true, subtree: true });
  w.__locked = false; new w.MutationObserver(() => { if (q(w, '#input').disabled) w.__locked = true; }).observe(q(w, '#input'), { attributes: true, attributeFilter: ['disabled'] });
  ok(!!q(w, '[data-empty]') && qa(w, '[data-empty] button').length === 3, 'empty state with 3 example prompts');
  ok(q(w, '#send').disabled, 'send disabled when input empty');
  await until(() => q(w, '#status').textContent.includes('ready'), 'LLM status pill shows ready');

  // --- first message: stays safe against HTML injection
  send(w, 'I have fever and headache <img src=x onerror="window.__xss=1"> and ache all over');
  await until(() => /Working on it/.test(w.__seen), 'working indicator appeared');
  await until(() => w.__locked, 'composer was locked while the agent worked (observed)');
  await until(() => /Checking for urgent/.test(w.__seen) && /ensemble/.test(w.__seen), 'agent step labels were shown live (observed via DOM mutations)');
  await until(() => qa(w, '[data-q]').length === 3, 'question with Yes/No/Not sure buttons');
  ok(!w.__xss && !q(w, '#thread img'), 'injected HTML was NOT rendered (no <img>, no script)');
  ok(q(w, '#chat-title').textContent !== 'New chat', 'chat titled from symptoms: ' + q(w, '#chat-title').textContent);
  ok(qa(w, '#chat-list button[aria-current]').length === 1, 'chat appears in sidebar, highlighted');
  await until(() => !q(w, '#input').disabled, 'composer unlocked after reply');
  const btns = () => qa(w, '[data-q]');
  ok(btns().every(b => !b.disabled), 'quick-reply buttons enabled on the latest question');

  // --- answer questions until the result card
  for (let i = 0; i < 6 && !/Possibilities that fit/.test(q(w, '#thread').textContent); i++) {
    const yes = btns().filter(b => !b.disabled && b.dataset.q === 'Yes').pop(); if (!yes) { await sleep(300); continue; }
    const n = qa(w, '[data-role="assistant"]').length; yes.click();
    await until(() => qa(w, '[data-role="assistant"]').length > n && !q(w, '#input').disabled, 'reply #' + (i + 1));
  }
  await until(() => /Possibilities that fit/.test(q(w, '#thread').textContent), 'result card rendered');
  const t = q(w, '#thread').textContent;
  ok(/confidence/.test(t) && /About /.test(t) && /not a medical/.test(t), 'result shows confidence, disease info, disclaimer');
  ok(qa(w, '.bar-fill').length >= 1, 'probability bars drawn');
  ok(qa(w, '[data-q]').every(b => b.disabled), 'old question buttons are disabled after the result');
  ok(qa(w, 'details').length >= 4, 'collapsible sections present (' + qa(w, 'details').length + ')');
  const chatId = new URLSearchParams(w.location.search).get('c'); ok(!!chatId, 'URL remembers chat id ?c=' + chatId);

  // --- reload page: the old chat can be reopened with its history
  w.close(); w = await openPage('/chat?c=' + chatId);
  await until(() => /Possibilities that fit/.test(q(w, '#thread').textContent), 'old chat restored after reload');
  ok(qa(w, '[data-role="user"]').length >= 2, 'user messages restored');

  // --- New chat then back to old chat via sidebar
  q(w, '#new-chat').click();
  await until(() => q(w, '[data-empty]'), 'new chat shows empty state');
  ok(q(w, '#chat-title').textContent === 'New chat', 'title resets');
  qa(w, '#chat-list button')[0].click();
  await until(() => /Possibilities that fit/.test(q(w, '#thread').textContent), 'clicking old chat in sidebar reopens it');

  // --- rename and delete through the dialog
  const row = qa(w, '#chat-list > div.group')[0];
  row.querySelector('button[title="Rename"]').click();
  await until(() => q(w, '#modal').classList.contains('flex'), 'rename dialog opens');
  q(w, '#modal-input').value = 'My fever chat'; q(w, '#modal-ok').click();
  await until(() => q(w, '#chat-title').textContent === 'My fever chat', 'rename applied to header');
  qa(w, '#chat-list > div.group')[0].querySelector('button[title="Delete"]').click();
  await until(() => q(w, '#modal').classList.contains('flex'), 'delete confirm opens');
  q(w, '#modal-ok').click();
  await until(() => !qa(w, '#chat-list button').some(b => b.textContent.includes('My fever chat')), 'chat removed from list');
  await until(() => q(w, '[data-empty]'), 'returns to empty state after deleting active chat');

  // --- logout closes the session
  const lastCookie = cookie; q(w, '#logout').click();
  let me; for (let i = 0; i < 40; i++) { await sleep(150); me = await fetch(BASE + '/api/auth/me', { headers: { Cookie: lastCookie } }); if (me.status === 401) break; }
  ok(me.status === 401, 'logout click closed the session on the server (token no longer valid)');
  console.log(`\nALL ${pass} UI CHECKS PASSED`); process.exit(0);
})().catch(e => { console.error(e.message); process.exit(1); });
