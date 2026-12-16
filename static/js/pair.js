/**
 * FocusFlow tablet set-up screen.
 *
 * When the tablet page has no key (or the server refuses it), auth.js calls
 * FocusFlowPairing.show() instead of asking for a key. This asks the server
 * for a set-up code (POST /api/pair/start, no key needed) and shows it with
 * a QR code. A parent scans the QR code with their phone, which opens
 * FocusFlow Admin's "Add a tablet" page, or types the code there. Once they
 * approve, POST /api/pair/status hands this tablet its key, which is saved
 * and the display starts.
 *
 * Only this tablet can collect the key: it checks with a secret (`poll`)
 * that is never shown on the screen.
 */
'use strict';

(function () {
  const POLL_MS = 2000;
  const RETRY_MS = 30000;
  let overlay = null;
  let pairing = null;      // {code, display, poll, expires_at}
  let timer = null;

  function el(tag, css, text) {
    const e = document.createElement(tag);
    if (css) e.style.cssText = css;
    if (text !== undefined) e.textContent = text;
    return e;
  }

  function build() {
    overlay = el('div', 'position:fixed;inset:0;z-index:1000;background:#0B3D5C;color:#fff;' +
      'display:flex;align-items:center;justify-content:center;padding:3vmin;box-sizing:border-box;' +
      'font-family:"Nunito",ui-rounded,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;');
    overlay.setAttribute('role', 'dialog');
    overlay.setAttribute('aria-labelledby', 'ff-pair-title');
    // Keep taps here from reaching the page (fullscreen, tap-to-hear).
    overlay.addEventListener('click', e => e.stopPropagation());

    const grid = el('div', 'display:flex;flex-wrap:wrap;gap:5vmin;align-items:center;' +
      'justify-content:center;max-width:100%;');
    const qrBox = el('div', 'background:#fff;border-radius:3vmin;padding:2.5vmin;' +
      'width:min(62vmin,46vw);aspect-ratio:1;box-sizing:border-box;display:flex;' +
      'align-items:center;justify-content:center;color:#0B3D5C;font-size:3vmin;text-align:center;');
    qrBox.className = 'ff-pair-qr';
    qrBox.textContent = 'Getting a set-up code…';

    const text = el('div', 'max-width:min(42rem,90vw);');
    const title = el('h1', 'margin:0 0 2vmin;font-size:max(28px,5.5vmin);font-weight:900;' +
      'letter-spacing:-0.01em;', 'Set up this tablet');
    title.id = 'ff-pair-title';
    const codeLabel = el('div', 'font-size:max(15px,2.4vmin);color:#CDEBF6;', 'Set-up code');
    const code = el('div', 'font-size:max(40px,9vmin);font-weight:900;letter-spacing:0.12em;' +
      'font-family:ui-monospace,SFMono-Regular,Menlo,monospace;margin:0 0 2vmin;', '…');
    code.className = 'ff-pair-code';
    const steps = el('ol', 'margin:0;padding-left:1.3em;font-size:max(17px,2.8vmin);' +
      'line-height:1.45;color:#E6F4F9;');
    [
      'On a parent’s phone, scan the QR code with the camera. FocusFlow Admin opens.',
      'Or open FocusFlow Admin, tap “Add a tablet” and enter the code.',
      'Name this tablet and approve it. It starts showing the day by itself.',
    ].forEach(t => steps.appendChild(el('li', 'margin:0.4em 0;', t)));
    const status = el('div', 'margin-top:2.5vmin;font-size:max(15px,2.3vmin);color:#7EC8E3;' +
      'min-height:1.4em;');
    status.className = 'ff-pair-status';
    status.setAttribute('role', 'status');
    const typeKey = el('button', 'margin-top:2vmin;background:none;border:none;color:#CDEBF6;' +
      'text-decoration:underline;font:inherit;font-size:max(14px,2vmin);cursor:pointer;padding:0;',
      'Enter a key instead');
    typeKey.type = 'button';
    typeKey.addEventListener('click', () => {
      hide();
      window.FocusFlowAuth.askForKey();
    });
    text.append(title, codeLabel, code, steps, status, typeKey);
    grid.append(qrBox, text);
    overlay.appendChild(grid);
    (document.body || document.documentElement).appendChild(overlay);
  }

  const $ = cls => overlay.querySelector('.' + cls);
  function setStatus(t) { $('ff-pair-status').textContent = t; }

  function hide() {
    clearTimeout(timer);
    timer = null;
    pairing = null;
    if (overlay) overlay.remove();
    overlay = null;
  }

  function later(fn, ms) {
    clearTimeout(timer);
    timer = setTimeout(fn, ms);
  }

  async function begin() {
    pairing = null;
    let res, body;
    try {
      res = await fetch('/api/pair/start', { method: 'POST' });
      body = await res.json().catch(() => ({}));
    } catch (e) {
      setStatus('Can’t reach FocusFlow. Trying again…');
      later(begin, 5000);
      return;
    }
    if (!res.ok) {
      setStatus(body.error || `FocusFlow refused (HTTP ${res.status}). Trying again soon.`);
      $('ff-pair-qr').textContent = 'No set-up code';
      $('ff-pair-code').textContent = '—';
      if (res.status !== 403) later(begin, RETRY_MS);
      return;
    }
    pairing = { ...body, expires_at: Date.now() + body.expires_in * 1000 };
    const svg = new DOMParser().parseFromString(body.qr_svg, 'image/svg+xml').documentElement;
    if (svg && svg.nodeName.toLowerCase() === 'svg') {
      svg.setAttribute('width', '100%');
      svg.setAttribute('height', '100%');
      svg.setAttribute('role', 'img');
      svg.setAttribute('aria-label', `QR code for set-up code ${body.display}`);
      $('ff-pair-qr').replaceChildren(document.importNode(svg, true));
    }
    $('ff-pair-code').textContent = body.display;
    later(poll, POLL_MS);
  }

  async function poll() {
    if (!pairing) return;
    const left = Math.max(0, Math.round((pairing.expires_at - Date.now()) / 60000));
    let res, body;
    try {
      res = await fetch('/api/pair/status', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ code: pairing.code, poll: pairing.poll }),
      });
      body = await res.json().catch(() => ({}));
    } catch (e) {
      setStatus('Can’t reach FocusFlow. Still trying…');
      later(poll, POLL_MS * 2);
      return;
    }
    if (!res.ok || body.status === 'expired') {
      setStatus('That code expired. Here’s a new one.');
      begin();
      return;
    }
    if (body.status === 'denied') {
      setStatus('A parent declined. Here’s a new code.');
      begin();
      return;
    }
    if (body.status === 'approved' && body.token) {
      setStatus(`Set up as ${body.name}. Starting…`);
      clearTimeout(timer);
      setTimeout(() => window.FocusFlowAuth.useKey(body.token), 800);
      return;
    }
    setStatus(`Waiting for a parent to approve… This code works for ${left} more minute${left === 1 ? '' : 's'}.`);
    later(poll, POLL_MS);
  }

  window.FocusFlowPairing = {
    /** Show the set-up screen (once). Returns true: auth.js needn't prompt. */
    show() {
      if (overlay) return true;
      build();
      begin();
      return true;
    },
  };
})();
