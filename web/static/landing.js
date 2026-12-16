(function () {
  'use strict';
  const { api, logo } = window.HA;
  document.getElementById('logo').replaceWith(logo('w-7 h-7'));

  // signed-in visitors get a direct way back into the chat
  api('/api/auth/me').then(() => {
    document.getElementById('nav-cta').innerHTML =
      '<a href="/chat" class="px-4 py-2 text-sm font-semibold rounded-[10px] bg-tide text-white hover:bg-tide-700 transition-colors">Open chat</a>';
    const hero = document.querySelector('#hero-cta a'); hero.href = '/chat'; hero.textContent = 'Open your chats';
    const foot = document.getElementById('foot-cta'); foot.href = '/chat'; foot.textContent = 'Open your chats';
  }).catch(() => {});

  // live numbers from the trained model (falls back to the static copy)
  api('/api/meta').then(m => {
    const set = (k, v) => document.querySelectorAll(`[data-meta="${k}"]`).forEach(e => { if (v != null) e.textContent = v; });
    set('diseases', m.diseases); set('symptoms', m.symptoms); set('llm_model', m.llm_model);
    if (m.data) {
      set('ambiguity', Math.round((m.data.rows_sharing_vector_with_other_disease || 0) * 100) + '%');
      set('rows', Math.round((m.data.rows_raw || 0) / 1000) + 'k');
    }
    if (m.test) set('top3', Math.round(m.test.top3 * 100) + '%');
    if (m.test_partial_3) set('top3p', Math.round(m.test_partial_3.top3 * 100) + '%');
  }).catch(() => {});
})();
