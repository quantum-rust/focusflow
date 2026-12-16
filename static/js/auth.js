/**
 * FocusFlow API key handling, shared by the kiosk, admin and schedule pages.
 *
 * Every /api/ request must send "Authorization: Bearer <key>". The key is
 * kept in this browser's localStorage. It can be given once by opening a
 * page with "#key=<key>" on the end of the address (the part after # is
 * never sent to the server), or typed into the prompt that appears when
 * no key is stored or the server refuses it.
 *
 * Pages call FocusFlowAuth.fetch(url, options) instead of fetch(). Without
 * a key it doesn't contact the server: it shows the prompt and rejects.
 *
 * On the tablet page, pair.js sets window.FocusFlowPairing: then a missing
 * or refused key shows the tablet's own set-up screen (a QR code for a
 * parent to scan) instead of the prompt, which stays one tap away.
 */
'use strict';

(function () {
  const LS_KEY = 'focusflow_api_key';

  function getKey() {
    try { return localStorage.getItem(LS_KEY) || ''; } catch (e) { return ''; }
  }

  function setKey(key) {
    try {
      if (key) localStorage.setItem(LS_KEY, key); else localStorage.removeItem(LS_KEY);
    } catch (e) { /* storage unavailable: the prompt will come back */ }
  }

  // "#key=..." in the address: store it, then remove it from the address bar.
  function takeKeyFromAddress() {
    const m = /(?:^#|&)key=([^&]*)/.exec(location.hash);
    if (!m) return false;
    setKey(decodeURIComponent(m[1]).trim());
    const rest = location.hash.replace(/(^#|&)key=[^&]*/, '$1').replace(/^#&/, '#');
    // The FocusFlow apps add ?setup=<time> to force a real page load; drop it.
    const query = new URLSearchParams(location.search);
    query.delete('setup');
    const search = query.toString() ? `?${query}` : '';
    history.replaceState(null, '', location.pathname + search + (rest === '#' ? '' : rest));
    return true;
  }
  takeKeyFromAddress();
  // A key handed over while the page is open (the FocusFlow apps do this
  // after a set-up QR code) only changes the #: take it and start afresh.
  window.addEventListener('hashchange', () => {
    if (takeKeyFromAddress()) location.reload();
  });

  class AuthError extends Error {}

  // In the FocusFlow Admin app, pass the key on so its background watcher
  // (notifications) can use it. Only once the server has accepted it.
  let toldApp = null;
  function tellApp(key) {
    const app = window.FocusFlowApp;
    if (!app || typeof app.setApiKey !== 'function' || toldApp === key) return;
    try { app.setApiKey(key); toldApp = key; } catch (e) { /* not in the app */ }
  }

  // --- Key prompt ----------------------------------------------------------

  let prompt = null;
  // Once a key is refused, keep saying so rather than the plain request.
  let refused = false;
  const ASK = 'Enter the API key to connect to FocusFlow.';
  const REFUSED = 'The server refused that API key. Enter the right key.';
  const TABLET_ONLY = 'This device has a tablet token, which only shows the display. ' +
    'Enter a parent token to use this page.';

  // The tablet's set-up screen replaces the prompt, unless someone chose
  // to type a key instead.
  let typeKeyInstead = false;
  function showPrompt(message) {
    const pairing = window.FocusFlowPairing;
    if (pairing && !typeKeyInstead && pairing.show(message)) return;
    if (prompt) {
      prompt.querySelector('.ff-auth-msg').textContent = message;
      return;
    }
    prompt = document.createElement('div');
    prompt.className = 'ff-auth';
    prompt.setAttribute('role', 'dialog');
    prompt.setAttribute('aria-modal', 'true');
    prompt.style.cssText = 'position:fixed;inset:0;z-index:1000;display:flex;' +
      'align-items:center;justify-content:center;background:rgba(0,0,0,0.85);' +
      'font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;';

    const box = document.createElement('form');
    box.style.cssText = 'background:#fff;color:#333;border-radius:8px;padding:1.25rem;' +
      'width:min(22rem,90vw);display:grid;gap:0.75rem;box-sizing:border-box;';

    const title = document.createElement('div');
    title.textContent = 'FocusFlow API key';
    title.style.cssText = 'font-weight:700;font-size:1.2rem;color:#1F6F9F;';

    const msg = document.createElement('div');
    msg.className = 'ff-auth-msg';
    msg.textContent = message;
    msg.style.cssText = 'font-size:0.95rem;color:#555;';

    const input = document.createElement('input');
    input.type = 'password';
    input.autocomplete = 'off';
    input.required = true;
    input.placeholder = 'API key or set-up link';
    input.setAttribute('aria-label', 'API key');
    input.style.cssText = 'padding:0.6rem;font-size:1rem;border:1px solid #ccc;' +
      'border-radius:4px;width:100%;box-sizing:border-box;';

    const save = document.createElement('button');
    save.type = 'submit';
    save.textContent = 'Save';
    save.style.cssText = 'padding:0.6rem;font-size:1rem;font-weight:600;border:none;' +
      'border-radius:4px;background:#1F6F9F;color:#fff;cursor:pointer;';

    box.append(title, msg, input, save);
    box.addEventListener('submit', e => {
      e.preventDefault();
      // A whole set-up link pasted (focusflow://...?token=... or ...#key=...):
      // keep just the key.
      const typed = input.value.trim();
      const inLink = /fft_[0-9a-f]{8}_[A-Za-z0-9_-]{40,}/.exec(typed);
      setKey(inLink ? inLink[0] : typed);
      location.reload();
    });
    // Keep taps here from reaching the page (fullscreen, tap-to-hear).
    prompt.addEventListener('click', e => e.stopPropagation());
    prompt.appendChild(box);
    (document.body || document.documentElement).appendChild(prompt);
    input.focus();
  }

  // --- Fetch wrapper ---------------------------------------------------------

  async function authFetch(url, options = {}) {
    const key = getKey();
    if (!key) {
      showPrompt(refused ? REFUSED : ASK);
      throw new AuthError('No API key');
    }
    const headers = new Headers(options.headers || {});
    headers.set('Authorization', `Bearer ${key}`);
    const res = await fetch(url, { ...options, headers });
    if (res.status === 401) {
      setKey('');
      tellApp('');
      refused = true;
      showPrompt(REFUSED);
      throw new AuthError('API key refused');
    }
    if (res.status === 403) {
      const body = await res.clone().json().catch(() => ({}));
      if (body.code === 'role') {
        // A tablet token on a parent page: ask for a parent token.
        setKey('');
        tellApp('');
        refused = true;
        showPrompt(TABLET_ONLY);
        throw new AuthError('Tablet token');
      }
    }
    tellApp(key);
    return res;
  }

  window.FocusFlowAuth = {
    fetch: authFetch,
    hasKey: () => Boolean(getKey()),
    forget: () => setKey(''),
    // Save a key the page obtained (tablet set-up) and start afresh.
    useKey: key => { setKey(key); refused = false; location.reload(); },
    // Show the classic key prompt instead of the tablet's set-up screen.
    askForKey: () => { typeKeyInstead = true; showPrompt(refused ? REFUSED : ASK); },
    AuthError,
  };
})();
