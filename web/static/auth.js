(function () {
  'use strict';
  const { h, api, ApiError, logo } = window.HA;
  for (const id of ['logo', 'logo-m']) { const el = document.getElementById(id); if (el) el.replaceWith(logo(el.className)); }

  const err = document.getElementById('error');
  const btn = document.getElementById('submit');
  const showError = m => { err.textContent = m; err.classList.remove('hidden'); };
  const hideError = () => err.classList.add('hidden');
  const busy = (on, label) => {
    btn.disabled = on;
    btn.replaceChildren(...(on ? [h('span', { class: 'spin inline-block w-4 h-4 rounded-full border-2 border-white/40 border-t-white' }), label] : [label]));
  };

  document.querySelectorAll('[data-toggle]').forEach(b => b.addEventListener('click', () => {
    const inp = document.getElementById(b.dataset.toggle);
    const show = inp.type === 'password'; inp.type = show ? 'text' : 'password'; b.textContent = show ? 'Hide' : 'Show';
  }));

  const params = new URLSearchParams(location.search);
  const notice = document.getElementById('notice');
  if (notice && params.get('registered')) { notice.textContent = 'Account created. Sign in to start your first conversation.'; notice.classList.remove('hidden'); }
  if (notice && params.get('expired')) { notice.textContent = 'Your session ended. Please sign in again.'; notice.classList.remove('hidden'); }

  const login = document.getElementById('login-form');
  if (login) login.addEventListener('submit', async e => {
    e.preventDefault(); hideError();
    const email = login.elements.email.value.trim(), password = login.elements.password.value;
    if (!email || !password) return showError('Enter your email and password.');
    busy(true, 'Signing in');
    try {
      await api('/api/auth/login', { method: 'POST', body: { email, password } });
      const next = params.get('next');
      location.href = next && next.startsWith('/') && !next.startsWith('//') ? next : '/chat';
    } catch (ex) { showError(ex instanceof ApiError ? ex.message : 'Something went wrong. Try again.'); busy(false, 'Sign in'); }
  });

  const reg = document.getElementById('register-form');
  if (reg) reg.addEventListener('submit', async e => {
    e.preventDefault(); hideError();
    const v = { name: reg.elements.name.value.trim(), email: reg.elements.email.value.trim(), password: reg.elements.password.value,
                age: parseInt(reg.elements.age.value, 10), gender: reg.elements.gender.value };
    if (!v.name) return showError('Enter your name.');
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(v.email)) return showError('Enter a valid email address.');
    if (v.password.length < 8 || !/[A-Za-z]/.test(v.password) || !/\d/.test(v.password)) return showError('Password needs at least 8 characters, with a letter and a number.');
    if (!Number.isInteger(v.age) || v.age < 0 || v.age > 120) return showError('Enter an age between 0 and 120.');
    if (!v.gender) return showError('Select your sex.');
    if (!document.getElementById('agree').checked) return showError('Please confirm that you understand this is not a medical diagnosis.');
    busy(true, 'Creating account');
    try {
      await api('/api/auth/register', { method: 'POST', body: v });
      location.href = '/login?registered=1';
    } catch (ex) { showError(ex instanceof ApiError ? ex.message : 'Something went wrong. Try again.'); busy(false, 'Create account'); }
  });
})();
