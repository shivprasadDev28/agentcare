/* AgentCare chat page. Vanilla JS, no build step. All text goes through textContent (see HA.h), so
   nothing the model or a user writes can inject HTML. */
(function () {
  'use strict';
  const { h, api, ApiError, streamMessage, toast, pct, cap, logo } = window.HA;
  const $ = id => document.getElementById(id);

  const els = {
    thread: $('thread'), scroller: $('scroller'), input: $('input'), send: $('send'), composer: $('composer'),
    list: $('chat-list'), title: $('chat-title'), status: $('status'), sidebar: $('sidebar'), scrim: $('scrim'),
  };
  const state = { user: null, chats: [], chatId: null, busy: false, pending: null, groups: [] };
  const ANSWER = { Yes: 'yes', No: 'no', 'Not sure': 'unsure' };
  const LABEL = { yes: 'Yes', no: 'No', unsure: 'Not sure' };
  const EXAMPLES = [
    'Fever, headache and body aches since yesterday',
    'Burning when I urinate and going often',
    'Dry cough and sore throat for three days',
  ];

  // ------------------------------------------------------------------ scrolling
  const nearBottom = () => els.scroller.scrollHeight - els.scroller.scrollTop - els.scroller.clientHeight < 160;
  const scrollDown = (force = true) => { if (force || nearBottom()) els.scroller.scrollTop = els.scroller.scrollHeight; };

  // -------------------------------------------------------------------- dialogs
  function ask({ title, body = '', ok = 'OK', input = null, danger = false }) {
    return new Promise(resolve => {
      const m = $('modal'), inp = $('modal-input'), okb = $('modal-ok'), cancel = $('modal-cancel');
      $('modal-title').textContent = title; $('modal-body').textContent = body; okb.textContent = ok;
      okb.className = 'px-4 py-2 rounded-[10px] text-sm font-semibold text-white ' + (danger ? 'bg-signal hover:bg-signal-700' : 'bg-tide hover:bg-tide-700');
      inp.classList.toggle('hidden', input === null); if (input !== null) inp.value = input;
      m.classList.remove('hidden'); m.classList.add('flex'); (input === null ? okb : inp).focus();
      const close = v => { m.classList.add('hidden'); m.classList.remove('flex'); cleanup(); resolve(v); };
      const onOk = () => close(input === null ? true : inp.value.trim() || null);
      const onKey = e => { if (e.key === 'Escape') close(null); if (e.key === 'Enter' && e.target === inp) onOk(); };
      const onBackdrop = e => { if (e.target === m) close(null); };
      const onCancel = () => close(null);
      function cleanup() { okb.removeEventListener('click', onOk); cancel.removeEventListener('click', onCancel); document.removeEventListener('keydown', onKey); m.removeEventListener('click', onBackdrop); }
      okb.addEventListener('click', onOk); cancel.addEventListener('click', onCancel); document.addEventListener('keydown', onKey); m.addEventListener('click', onBackdrop);
    });
  }

  // ------------------------------------------------------------------- sidebar
  const openSide = () => { els.sidebar.classList.add('sidebar-open'); els.scrim.classList.remove('hidden'); };
  const closeSide = () => { els.sidebar.classList.remove('sidebar-open'); els.scrim.classList.add('hidden'); };

  function bucket(iso) {
    const d = new Date(iso), n = new Date(), t0 = new Date(n.getFullYear(), n.getMonth(), n.getDate());
    if (d >= t0) return 'Today';
    if (d >= new Date(t0 - 864e5)) return 'Yesterday';
    if (d >= new Date(t0 - 7 * 864e5)) return 'Previous 7 days';
    return 'Earlier';
  }

  function renderList() {
    els.list.replaceChildren();
    if (!state.chats.length) {
      els.list.appendChild(h('p', { class: 'px-3 py-6 text-sm text-ink-300' }, 'Your conversations will appear here.'));
      return;
    }
    let last = null;
    for (const c of state.chats) {
      const b = bucket(c.updated_at);
      if (b !== last) { els.list.appendChild(h('p', { class: 'px-3 pt-4 pb-1.5 text-xs font-semibold text-ink-300' }, b)); last = b; }
      const active = c.id === state.chatId;
      els.list.appendChild(h('div', { class: 'group relative' },
        h('button', {
          type: 'button', 'aria-current': active ? 'true' : null,
          class: `w-full text-left rounded-[9px] pl-3 pr-16 py-2.5 transition-colors ${active ? 'bg-white/15' : 'hover:bg-white/10'}`,
          onclick: () => { closeSide(); openChat(c.id); },
        }, h('span', { class: 'block truncate text-[14.5px]' }, c.title)),
        h('div', { class: 'absolute right-1 top-1/2 -translate-y-1/2 flex items-center opacity-100 lg:opacity-0 group-hover:opacity-100 focus-within:opacity-100 transition-opacity' },
          h('button', { type: 'button', class: 'p-1.5 rounded-md text-ink-200 hover:bg-white/15 hover:text-white', 'aria-label': `Rename ${c.title}`, title: 'Rename', onclick: () => renameChat(c),
            html: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9M16.5 3.5a2.1 2.1 0 013 3L7 19l-4 1 1-4z"/></svg>' }),
          h('button', { type: 'button', class: 'p-1.5 rounded-md text-ink-200 hover:bg-white/15 hover:text-white', 'aria-label': `Delete ${c.title}`, title: 'Delete', onclick: () => deleteChat(c),
            html: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14"/></svg>' }))));
    }
  }

  async function refreshList() {
    try { state.chats = (await api('/api/chats')).chats; renderList(); }
    catch (e) { if (e.status === 401) return toLogin(); }
  }

  function upsertChat(c) {
    const i = state.chats.findIndex(x => x.id === c.id);
    const now = new Date().toISOString();
    const row = { ...(i >= 0 ? state.chats[i] : {}), ...c, updated_at: now };
    if (i >= 0) state.chats.splice(i, 1);
    state.chats.unshift(row);
    renderList();
  }

  async function renameChat(c) {
    const t = await ask({ title: 'Rename chat', input: c.title, ok: 'Save' });
    if (!t) return;
    try {
      await api(`/api/chats/${c.id}`, { method: 'PATCH', body: { title: t } });
      c.title = t; if (c.id === state.chatId) els.title.textContent = t; renderList();
    } catch (e) { toast(e.message, 'error'); }
  }

  async function deleteChat(c) {
    const yes = await ask({ title: 'Delete this chat?', body: `"${c.title}" and its messages will be removed permanently.`, ok: 'Delete', danger: true });
    if (!yes) return;
    try {
      await api(`/api/chats/${c.id}`, { method: 'DELETE' });
      state.chats = state.chats.filter(x => x.id !== c.id); renderList();
      if (c.id === state.chatId) newChat();
      toast('Chat deleted');
    } catch (e) { toast(e.message, 'error'); }
  }

  // ------------------------------------------------------------- small widgets
  const Spinner = (cls = 'w-3.5 h-3.5') => h('span', { class: `spin inline-block ${cls} rounded-full border-2 border-tide/30 border-t-tide shrink-0` });
  const Check = () => h('span', { class: 'inline-grid place-items-center w-3.5 h-3.5 rounded-full bg-tide text-white shrink-0',
    html: '<svg width="9" height="9" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12l5 5 9-10"/></svg>' });
  const Chevron = () => h('span', { class: 'chev inline-block text-ink-300',
    html: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M9 6l6 6-6 6"/></svg>' });

  function Details(title, body, { open = false, sub = null } = {}) {
    return h('details', { class: 'group/d rounded-[12px] border border-ink-200 bg-white', open: open ? true : null },
      h('summary', { class: 'flex items-center gap-2 px-3.5 py-2.5 text-[14.5px] font-semibold text-ink-700 select-none' },
        Chevron(), h('span', { class: 'flex-1' }, title), sub ? h('span', { class: 'text-xs font-normal text-ink-400' }, sub) : null),
      h('div', { class: 'px-3.5 pb-3.5 pt-0.5 text-[14.5px] leading-6 text-ink-600' }, body));
  }

  const Avatar = () => h('div', { class: 'w-8 h-8 shrink-0 rounded-full bg-tide text-white grid place-items-center mt-0.5' }, logo('w-[18px] h-[18px]'));
  const AssistantRow = (...kids) => h('div', { class: 'msg-in flex gap-3', 'data-role': 'assistant' }, Avatar(), h('div', { class: 'min-w-0 flex-1 space-y-3' }, kids));
  const Prose = text => h('div', { class: 'text-[15.5px] leading-7 text-ink whitespace-pre-line break-words' }, text);

  function UserBubble(text) {
    return h('div', { class: 'msg-in flex justify-end', 'data-role': 'user' },
      h('div', { class: 'max-w-[85%] rounded-[16px] rounded-br-[5px] bg-tide text-white px-4 py-2.5 text-[15.5px] leading-6 whitespace-pre-wrap break-words' }, text));
  }

  // -------------------------------------------------------------- message kinds
  function Alert(level, title, text) {
    const crisis = level === 'crisis';
    return h('div', { role: 'alert', class: `rounded-[14px] border-2 ${crisis ? 'border-tide bg-tide-50' : 'border-signal bg-signal-50'} px-4 py-3.5` },
      h('p', { class: `font-display font-bold text-[17px] ${crisis ? 'text-tide-700' : 'text-signal-700'}` }, title),
      h('p', { class: 'mt-1.5 text-[15px] leading-6 text-ink whitespace-pre-line' }, text));
  }

  function SourceChips(sources) {
    if (!sources || !sources.length) return null;
    return h('div', { class: 'flex flex-wrap gap-1.5' }, sources.map(s =>
      h('span', { class: 'rounded-full bg-ink-100 text-ink-500 text-xs px-2.5 py-1', title: s.id }, cap(s.title))));
  }

  const qBtnClass = chosen => 'px-4 py-2 rounded-full border text-[14.5px] font-semibold transition-colors disabled:cursor-default ' +
    (chosen ? 'bg-tide text-white border-tide' : 'bg-white text-tide-700 border-tide/40 hover:bg-tide-50 disabled:opacity-45 disabled:hover:bg-white');

  function renderQuestion(m, answered) {
    const p = m.payload || {};
    const btns = (p.options || ['Yes', 'No', 'Not sure']).map(label => h('button', {
      type: 'button', 'data-q': label, disabled: true,
      class: qBtnClass(answered === ANSWER[label]),
      onclick: () => answerQuestion(p.symptom, label, grp),
    }, label));
    const grp = h('div', { class: 'flex flex-wrap gap-2', role: 'group', 'aria-label': 'Answer' }, btns);
    state.groups.push({ el: grp, symptom: p.symptom });
    const leading = (p.leading || []).length
      ? Details('What I am considering so far', h('ul', { class: 'space-y-1' }, p.leading.map(l =>
        h('li', { class: 'flex justify-between gap-3' }, h('span', {}, cap(l.disease)), h('span', { class: 'num text-ink-400' }, pct(l.prob))))), { sub: 'updates as you answer' })
      : null;
    return AssistantRow(
      Prose(m.content),
      p.progress ? h('p', { class: 'text-xs text-ink-400' }, `Question ${p.progress.asked} of up to ${p.progress.max}`) : null,
      grp, leading);
  }

  function Bar(prob, top) {
    return h('div', { class: 'h-2 rounded-full bg-ink-100 overflow-hidden', role: 'presentation' },
      h('div', { class: `bar-fill h-full rounded-full ${top ? 'bg-tide' : 'bg-ink-300'}`, style: `width:${Math.max(2, prob * 100)}%` }));
  }

  function renderResult(m) {
    const p = m.payload || {};
    const tone = { low: 'bg-triage-100 text-triage-700', moderate: 'bg-tide-100 text-tide-700', high: 'bg-tide text-white' }[p.confidence_label] || 'bg-ink-100 text-ink-600';
    const alerts = (p.alerts || []).map(a => Alert('emergency', a.title, a.advice));

    const diff = h('div', { class: 'rounded-[14px] border border-ink-200 bg-white shadow-card' },
      h('div', { class: 'flex flex-wrap items-center gap-x-3 gap-y-1 px-4 pt-3.5 pb-1' },
        h('p', { class: 'font-display font-bold text-[17px] tracking-tight' }, 'Possibilities that fit your symptoms'),
        h('span', { class: `rounded-full px-2.5 py-0.5 text-xs font-semibold ${tone}` }, `${cap(p.confidence_label || '')} confidence`)),
      h('p', { class: 'px-4 text-[13px] text-ink-400' },
        `${p.models_agreeing} of ${p.n_models} models agree on the first one. Percentages are calibrated estimates, not diagnoses.`),
      h('div', { class: 'px-4 pb-3 pt-2 divide-y divide-ink-100' }, (p.top || []).map((t, i) =>
        h('div', { class: 'py-3' },
          h('div', { class: 'flex items-baseline gap-3' },
            h('p', { class: `flex-1 min-w-0 ${i === 0 ? 'font-display font-bold text-[18px]' : 'font-semibold text-[15.5px]'}` }, cap(t.disease)),
            h('span', { class: 'num font-bold text-[15.5px]' }, pct(t.prob))),
          h('p', { class: 'text-xs text-ink-400 mb-1.5' }, cap(t.category || '')),
          Bar(t.prob, i === 0),
          WhyThis(t)))));

    const sections = (p.sections || []).map((s, i) =>
      Details(s.title, h('div', {}, h('p', { class: 'whitespace-pre-line' }, s.text)), { open: i === 0 }));
    const aboutHead = h('p', { class: 'font-display font-bold text-[17px] tracking-tight pt-1' }, `About ${p.top && p.top[0] ? p.top[0].disease : 'this condition'}`);
    const limited = p.curated_card === false
      ? h('p', { class: 'text-[13px] text-ink-400' }, 'This condition has no written guide in my knowledge base yet, so the information below is limited. A doctor can tell you more.') : null;

    const votes = (p.model_votes || []).length
      ? Details('How each model voted', h('ul', { class: 'space-y-1' }, p.model_votes.map(v =>
        h('li', { class: 'flex justify-between gap-3' }, h('span', { class: 'text-ink-500' }, v.model), h('span', {}, `${cap(v.top)} `, h('span', { class: 'num text-ink-400' }, pct(v.prob)))))))
      : null;
    const trace = (p.trace || []).length
      ? Details('Agent steps', h('ul', { class: 'space-y-1' }, p.trace.map(t =>
        h('li', { class: 'flex justify-between gap-3' }, h('span', {}, t.label), h('span', { class: 'num text-ink-400' }, t.ms >= 1000 ? `${(t.ms / 1000).toFixed(1)} s` : `${t.ms} ms`)))), { sub: `${p.questions_asked} follow-up question${p.questions_asked === 1 ? '' : 's'}` })
      : null;

    const llm = p.llm || {};
    const v = llm.verification;
    const provenance = llm.used
      ? `Summary written by ${llm.model} and checked against the knowledge base${v ? ` (kept ${v.kept} of ${v.sentences_in} sentences)` : ''}.`
      : 'Summary built directly from the knowledge base (the language model was not used for this answer).';

    return AssistantRow(
      alerts,
      Prose(p.summary || m.content),
      diff,
      aboutHead, limited, sections,
      votes, trace,
      SourceChips(p.sources),
      h('p', { class: 'text-xs text-ink-400' }, provenance),
      h('p', { class: 'rounded-[10px] bg-triage-50 border border-triage-300/60 px-3.5 py-2.5 text-[13.5px] leading-5 text-ink-600' }, p.disclaimer),
      Feedback(m.id));
  }

  function WhyThis(t) {
    const ev = t.evidence || [], miss = t.typical_not_reported || [];
    if (!ev.length && !miss.length) return null;
    return h('details', { class: 'mt-2' },
      h('summary', { class: 'inline-flex items-center gap-1 text-[13.5px] font-semibold text-tide-700' }, Chevron(), 'Why this fits'),
      h('div', { class: 'mt-1.5 ml-5 space-y-2 text-[14px] leading-6 text-ink-600' },
        ev.length ? h('ul', { class: 'space-y-0.5' }, ev.map(e =>
          h('li', {}, h('span', { class: 'font-semibold text-ink' }, cap(e.symptom)),
            ` appears in about ${pct(e.rate)} of cases${e.lift >= 1.3 ? ', and points toward this more than the alternatives' : ''}.`))) : null,
        miss.length ? h('p', { class: 'text-ink-500' }, 'Often also seen: ' + miss.map(x => `${x.symptom} (${pct(x.rate)})`).join(', ') + '.') : null));
  }

  function Feedback(id) {
    const up = h('button', { type: 'button', class: 'p-1.5 rounded-md text-ink-300 hover:bg-ink-100 hover:text-tide', 'aria-label': 'This was helpful', title: 'Helpful',
      html: '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M7 11v9H4v-9h3zM7 11l4-8c1.5 0 2.5 1 2.5 2.5V9H19a2 2 0 012 2.3l-1.2 7A2 2 0 0117.8 20H7"/></svg>' });
    const down = h('button', { type: 'button', class: 'p-1.5 rounded-md text-ink-300 hover:bg-ink-100 hover:text-signal', 'aria-label': 'This was not helpful', title: 'Not helpful',
      html: '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="transform:rotate(180deg)"><path d="M7 11v9H4v-9h3zM7 11l4-8c1.5 0 2.5 1 2.5 2.5V9H19a2 2 0 012 2.3l-1.2 7A2 2 0 0117.8 20H7"/></svg>' });
    const row = h('div', { class: 'flex items-center gap-1 -ml-1.5' }, up, down);
    const rate = async r => {
      try { await api(`/api/messages/${id}/feedback`, { method: 'POST', body: { rating: r } }); row.replaceChildren(h('span', { class: 'text-xs text-ink-400 px-1.5' }, 'Thanks for the feedback.')); }
      catch (e) { toast(e.message, 'error'); }
    };
    up.onclick = () => rate(1); down.onclick = () => rate(-1);
    return id ? row : null;
  }

  function renderAnswer(m) {
    const p = m.payload || {};
    return AssistantRow(Prose(m.content), SourceChips(p.sources));
  }

  function renderMessage(m, answered) {
    if (m.role === 'user') return UserBubble(m.content);
    switch (m.kind) {
      case 'question': return renderQuestion(m, answered);
      case 'result': return renderResult(m);
      case 'answer': return renderAnswer(m);
      case 'alert': { const p = m.payload || {}; return AssistantRow(Alert(p.level, p.title || 'Please read this', m.content)); }
      case 'error': return AssistantRow(h('div', { class: 'rounded-[12px] bg-signal-50 border border-signal/30 px-4 py-3 text-[15px] text-signal-700' }, m.content));
      default: return AssistantRow(Prose(m.content));
    }
  }

  // ----------------------------------------------------------- question state
  function syncQuestions() {
    const lastEl = state.groups.length ? state.groups[state.groups.length - 1] : null;
    for (const g of state.groups) {
      const active = g === lastEl && !state.busy && state.pending && state.pending.symptom === g.symptom;
      g.el.querySelectorAll('button').forEach(b => { b.disabled = !active; });
    }
  }

  async function answerQuestion(symptom, label, grp) {
    if (state.busy) return;
    grp.querySelectorAll('button').forEach(b => { b.className = qBtnClass(b.dataset.q === label); });
    await send({ answer: { symptom, value: ANSWER[label] } });
  }

  // -------------------------------------------------------------- thread views
  function emptyState() {
    els.thread.replaceChildren(h('div', { class: 'pt-6 sm:pt-14', 'data-empty': '1' },
      h('h2', { class: 'font-display font-extrabold text-[30px] sm:text-[38px] leading-[1.1] tracking-tight max-w-xl' }, 'What are you feeling right now?'),
      h('p', { class: 'mt-3 max-w-lg text-[16px] leading-7 text-ink-500' },
        'Describe it in your own words. I will ask a few short questions, then show the conditions that fit best, with plain-language information and when to see a doctor.'),
      h('div', { class: 'mt-7 space-y-2 max-w-lg' },
        h('p', { class: 'text-sm text-ink-400' }, 'You could start with:'),
        EXAMPLES.map(t => h('button', { type: 'button', class: 'block w-full text-left rounded-[12px] border border-ink-200 bg-white px-4 py-3 text-[15px] hover:border-tide hover:bg-tide-50 transition-colors',
          onclick: () => { els.input.value = t; autosize(); els.input.focus(); updateSend(); } }, t)))));
  }

  function renderThread(messages) {
    els.thread.replaceChildren(); state.groups = [];
    messages.forEach((m, i) => {
      const nxt = messages[i + 1];
      const answered = m.kind === 'question' && nxt && nxt.role === 'user' && nxt.kind === 'answer' && nxt.payload && nxt.payload.answer ? nxt.payload.answer.value : null;
      const el = renderMessage(m, answered);
      el.classList.remove('msg-in');
      els.thread.appendChild(el);
    });
    syncQuestions(); scrollDown(true);
  }

  async function openChat(id) {
    if (state.busy) return toast('Please wait until I finish the current answer.');
    try {
      const d = await api(`/api/chats/${id}`);
      state.chatId = id; state.pending = d.chat.pending;
      els.title.textContent = d.chat.title;
      history.replaceState(null, '', `/chat?c=${id}`);
      if (d.messages.length) renderThread(d.messages); else emptyState();
      renderList(); syncQuestions();
      if (d.chat.busy) { setBusy(true); showBackgroundWork(); await waitIdle(id); setBusy(false); await openChat(id); }
      els.input.focus();
    } catch (e) {
      if (e.status === 401) return toLogin();
      toast(e.message, 'error');
      if (e.status === 404) newChat();
    }
  }

  function newChat() {
    if (state.busy) return toast('Please wait until I finish the current answer.');
    state.chatId = null; state.pending = null; state.groups = [];
    els.title.textContent = 'New chat'; history.replaceState(null, '', '/chat');
    emptyState(); renderList(); closeSide(); els.input.value = ''; autosize(); updateSend(); els.input.focus();
  }

  // ------------------------------------------------------------ working view
  function Working() {
    const steps = h('ul', { class: 'space-y-1.5' });
    const draftLabel = h('p', { class: 'hidden mt-3 text-xs text-ink-400' }, 'Draft summary. It is checked against the knowledge base before you see the final version.');
    const draft = h('div', { class: 'hidden mt-1 text-[15px] leading-7 text-ink-600 whitespace-pre-line caret' });
    const dots = h('div', { class: 'dots mt-1', 'aria-hidden': 'true' }, h('span'), h('span'), h('span'));
    const open = {};
    const root = AssistantRow(h('div', { class: 'rounded-[14px] border border-ink-200 bg-white px-4 py-3.5 shadow-card', 'aria-busy': 'true' },
      h('p', { class: 'text-sm font-semibold text-ink-600 mb-2' }, 'Working on it'), steps, dots, draftLabel, draft));
    return {
      root,
      status(d) {
        dots.classList.add('hidden');
        if (d.phase === 'start') {
          const mark = h('span', { class: 'grid place-items-center w-4 h-4' }, Spinner());
          const ms = h('span', { class: 'num text-xs text-ink-300 ml-auto' });
          const li = h('li', { class: 'flex items-center gap-2.5 text-[14.5px] text-ink-600' }, mark, h('span', {}, d.label), ms);
          open[d.step] = { mark, ms }; steps.appendChild(li);
        } else if (open[d.step]) {
          open[d.step].mark.replaceChildren(Check());
          open[d.step].ms.textContent = d.ms >= 1000 ? `${(d.ms / 1000).toFixed(1)} s` : `${d.ms} ms`;
          delete open[d.step];
        }
        scrollDown(false);
      },
      token(t) { draftLabel.classList.remove('hidden'); draft.classList.remove('hidden'); draft.textContent += t; scrollDown(false); },
    };
  }

  function showBackgroundWork() {
    const w = Working(); w.root.dataset.bg = '1'; els.thread.appendChild(w.root); scrollDown(true);
  }

  const sleep = ms => new Promise(r => setTimeout(r, ms));
  async function waitIdle(id, maxMs = 300000) {
    const t0 = Date.now();
    while (Date.now() - t0 < maxMs) {
      await sleep(1800);
      try { if (!(await api(`/api/chats/${id}`)).chat.busy) return true; } catch (_) { /* keep trying */ }
    }
    return false;
  }

  // -------------------------------------------------------------------- send
  function setBusy(on) {
    state.busy = on; els.input.disabled = on; updateSend(); syncQuestions();
    els.composer.setAttribute('aria-busy', on ? 'true' : 'false');
    if (!on && window.matchMedia('(min-width: 1024px)').matches) els.input.focus();
  }
  const updateSend = () => { els.send.disabled = state.busy || !els.input.value.trim(); };
  function autosize() { els.input.style.height = 'auto'; els.input.style.height = Math.min(els.input.scrollHeight, 160) + 'px'; }

  async function send({ text = '', answer = null }) {
    if (state.busy) return;
    text = text.trim();
    if (!text && !answer) return;
    setBusy(true);
    let bubble = null, work = null;
    try {
      if (!state.chatId) {
        const { chat } = await api('/api/chats', { method: 'POST', body: {} });
        state.chatId = chat.id; upsertChat(chat); history.replaceState(null, '', `/chat?c=${chat.id}`);
        els.thread.replaceChildren();
      }
      const es = els.thread.querySelector('[data-empty]'); if (es) es.remove();
      bubble = UserBubble(text || LABEL[answer.value]); els.thread.appendChild(bubble);
      work = Working(); els.thread.appendChild(work.root); scrollDown(true);

      let final = null;
      await streamMessage(state.chatId, answer ? { text: '', answer } : { text }, (ev, d) => {
        if (ev === 'status') work.status(d);
        else if (ev === 'token') work.token(d.text);
        else if (ev === 'message') final = d;
      });
      work.root.remove(); work = null;
      if (final) {
        state.pending = final.chat.pending;
        const el = renderMessage(final.message, null);
        els.thread.appendChild(el);
        if (final.chat.title) { els.title.textContent = final.chat.title; }
        upsertChat({ id: state.chatId, title: final.chat.title || els.title.textContent });
        setBusy(false); scrollDown(true);
      } else {
        // stream ended without a final message (connection dropped): reload what the server saved
        setBusy(false); await recover();
      }
    } catch (e) {
      if (work) work.root.remove();
      if (e instanceof ApiError && e.status === 401) return toLogin();
      if (e instanceof ApiError && e.status === 409) { toast(e.message); setBusy(false); return recover(); }
      if (e instanceof ApiError && e.status === 0) {
        if (bubble) bubble.remove();
        if (text) { els.input.value = text; autosize(); }
        toast(e.message, 'error'); setBusy(false); return;
      }
      els.thread.appendChild(renderMessage({ role: 'assistant', kind: 'error', content: e.message || 'Something went wrong. Please try again.' }, null));
      setBusy(false); scrollDown(true);
    } finally { if (state.busy) setBusy(false); updateSend(); }
  }

  async function recover() {
    const id = state.chatId; if (!id) return;
    setBusy(true);
    const w = Working(); els.thread.appendChild(w.root);
    await waitIdle(id, 240000);
    setBusy(false); await openChat(id); refreshList();
  }

  function toLogin() { location.href = '/login?expired=1'; }

  // ---------------------------------------------------------------- status pill
  async function refreshHealth() {
    try {
      const d = await api('/api/health');
      const ok = d.llm && d.llm.ok;
      els.status.replaceChildren(
        h('span', { class: `inline-block w-2 h-2 rounded-full ${ok ? 'bg-tide' : 'bg-triage'}` }),
        h('span', { title: (d.llm && d.llm.detail) || '' }, ok ? `${d.llm.model} ready` : 'Offline mode: rule-based symptom reading'));
    } catch (_) { els.status.replaceChildren(h('span', { class: 'inline-block w-2 h-2 rounded-full bg-signal' }), h('span', {}, 'Server unreachable')); }
  }

  // ----------------------------------------------------------------------- init
  async function init() {
    for (const el of document.querySelectorAll('#logo')) el.replaceWith(logo(el.className));
    let me;
    try { me = await api('/api/auth/me'); } catch (e) { return toLogin(); }
    state.user = me.user;
    const u = me.user;
    $('avatar').textContent = (u.name || '?').trim()[0].toUpperCase();
    $('u-name').textContent = u.name;
    $('u-meta').textContent = [u.age != null ? `${u.age} yrs` : null, u.gender && u.gender !== 'prefer_not_to_say' ? cap(u.gender) : null].filter(Boolean).join(' · ') || u.email;

    $('open-side').addEventListener('click', openSide);
    $('close-side').addEventListener('click', closeSide);
    els.scrim.addEventListener('click', closeSide);
    $('new-chat').addEventListener('click', newChat);
    $('logout').addEventListener('click', async () => {
      try { await api('/api/auth/logout', { method: 'POST' }); } catch (_) { /* leave anyway */ }
      location.href = '/login';
    });
    els.input.addEventListener('input', () => { autosize(); updateSend(); });
    els.input.addEventListener('keydown', e => {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); els.composer.requestSubmit(); }
    });
    els.composer.addEventListener('submit', e => {
      e.preventDefault();
      const t = els.input.value; if (!t.trim() || state.busy) return;
      els.input.value = ''; autosize(); updateSend();
      send({ text: t });
    });

    await refreshList();
    refreshHealth(); setInterval(refreshHealth, 30000);
    const want = parseInt(new URLSearchParams(location.search).get('c') || '', 10);
    if (want && state.chats.some(c => c.id === want)) await openChat(want); else newChat();
  }

  // exposed for tests
  window.AgentCareChat = { state, send, openChat, newChat, renderMessage };
  init();
})();
