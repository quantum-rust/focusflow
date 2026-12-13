/**
 * FocusFlow Kiosk Client
 *
 * Polls the server for pre-computed schedule state and renders either an
 * idle clock view or a task board with attention and active tasks.
 *
 * Rendering model (dual-slot):
 *   - attention_task: overtime / missed / complete task pinned to top slot
 *     until parent resolves it (no auto-resolution principle).
 *   - active_task:    the currently in-window task, displayed beneath the
 *     attention card so an overdue task never masks the live one.
 *   - upcoming:       future tasks after the active task.
 *
 * Supports per-person media files for activation and completion sounds,
 * per-person mute toggles (set on the server), offline state caching, and
 * gentle empty-schedule messaging.
 *
 * Dependencies: None (vanilla ES6+, uses Web Audio API).
 * Target: Kiosk displays / wall-mounted screens.
 */

'use strict';

(function () {
  // --- CONSTANTS ----------------------------------------------------------

  /** How far in the future (ms) a task must be to remain visible in the board. */
  const VISIBILITY_WINDOW_MS = 90 * 60 * 1000;

  /** Polling interval for /api/state in milliseconds. */
  const POLL_INTERVAL_MS = 1000;

  /** Interval for re-syncing server time. */
  const TIME_SYNC_INTERVAL_MS = 60 * 1000;

  /** Number of consecutive fetch failures before showing the reconnect overlay. */
  const MAX_FETCH_FAILURES = 3;

  /** localStorage key for the offline state cache. */
  const LS_STATE_KEY = 'focusflow_last_state';

  // --- DOM ELEMENTS -------------------------------------------------------

  const elHeader = document.getElementById('header');
  const elHeaderClock = document.getElementById('header-clock');
  const elHeaderDate = document.getElementById('header-date');
  const elHeaderDay = document.getElementById('header-day');
  const elIdleView = document.getElementById('idle-view');
  const elTasksContainer = document.getElementById('tasks-container');
  const elIdleBigClock = document.getElementById('idle-big-clock');
  const elIdleBigDate = document.getElementById('idle-big-date');
  const elIdleSchedule = document.getElementById('idle-schedule');
  const elReconnectOverlay = document.getElementById('reconnect-overlay');

  // --- STATE --------------------------------------------------------------

  /** Offset (ms) between server time and client time. */
  let serverTimeOffset = 0;

  /**
   * Which tasks each person's sounds last played for:
   * {person: {active: taskKey or null, complete: taskKey or null}}.
   * Tracked per task, not per person state, so a new task still gets its
   * start sound while an older one is overdue or missed.
   */
  const soundedTasks = {};

  /** Last good /api/state payload (for offline cache + fallback render). */
  let lastGoodData = null;

  /** Consecutive fetch failure counter. */
  let fetchFailures = 0;

  // --- AUDIO ---------------------------------------------------------------

  /** Lazily-initialised AudioContext for synth beep tones. */
  let audioCtx = null;

  function initAudio() {
    if (!audioCtx) {
      audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    }
  }

  function ensureAudioRunning() {
    if (audioCtx && audioCtx.state === 'suspended') {
      audioCtx.resume();
    }
  }

  function playTone(freq, durationMs, count = 1, spacingMs = null) {
    if (!audioCtx) return;
    const gap = spacingMs || (durationMs + 150);
    for (let i = 0; i < count; i++) {
      const osc = audioCtx.createOscillator();
      const gain = audioCtx.createGain();
      osc.connect(gain);
      gain.connect(audioCtx.destination);
      osc.frequency.value = freq;
      osc.type = 'sine';
      const start = audioCtx.currentTime + (i * gap / 1000);
      gain.gain.setValueAtTime(0, start);
      gain.gain.linearRampToValueAtTime(0.3, start + 0.02);
      gain.gain.linearRampToValueAtTime(0, start + durationMs / 1000);
      osc.start(start);
      osc.stop(start + durationMs / 1000);
    }
  }

  /** Returns how long the beeps take, in ms. */
  function playBeeps(beepCount = 1) {
    playTone(660, 120, beepCount, 270);
    return beepCount * 270;
  }

  /** Returns how long the chime takes, in ms. */
  function playAscendingTone() {
    playTone(523, 150, 1);
    setTimeout(() => playTone(659, 150, 1), 200);
    setTimeout(() => playTone(784, 300, 1), 400);
    return 700;
  }

  /**
   * Attempt to play a media file, falling back to a synth-based function
   * if the file is missing, the path is null, or playback fails.
   */
  function playSoundWithFallback(soundPath, fallbackFn) {
    // Resolves when the sound has finished (or after 10 s at most), so a
    // spoken announcement can follow it instead of talking over it.
    return new Promise(resolve => {
      const fallback = () => setTimeout(resolve, fallbackFn() || 0);
      if (!soundPath) { fallback(); return; }
      const audio = new Audio(soundPath);
      const cap = setTimeout(resolve, 10000);
      const done = () => { clearTimeout(cap); resolve(); };
      audio.addEventListener('ended', done);
      audio.play().catch(err => {
        console.warn(`Media playback failed (${soundPath}), using fallback.`, err);
        clearTimeout(cap);
        fallback();
      });
    });
  }

  /**
   * Play the activation sound for a person, respecting mute preference.
   */
  function playActivationSound(person, soundPath, beepCount = 1) {
    initAudio();
    if (isMuted(person)) return Promise.resolve();
    return playSoundWithFallback(soundPath, () => playBeeps(beepCount));
  }

  /**
   * Play the completion sound for a person, respecting mute preference.
   */
  function playCompleteSound(person, soundPath) {
    initAudio();
    if (isMuted(person)) return Promise.resolve();
    return playSoundWithFallback(soundPath, playAscendingTone);
  }

  /** Per-person mute flags, as reported by the server in /api/state. */
  const mutedByPerson = {};

  /**
   * Check the per-person mute flag set from the admin page.
   */
  function isMuted(person) {
    return mutedByPerson[person] === true;
  }

  // --- SPEECH (people with low vision or no sight) -------------------------

  /** A person whose tasks are spoken: schedule "sight" is "low" or "none". */
  function speaks(p) {
    return p.sight === 'low' || p.sight === 'none';
  }

  /**
   * Say something aloud. In the FocusFlow kiosk app this uses Android's
   * text-to-speech (the FocusFlowKiosk bridge); in a browser, the Web
   * Speech API if it has one. `now` drops anything still queued first.
   */
  function speak(text, now = false) {
    const bridge = window.FocusFlowKiosk;
    try {
      if (bridge && typeof bridge.speak === 'function') {
        if (now) bridge.speakNow(text); else bridge.speak(text);
        return;
      }
    } catch (e) {
      console.warn('Kiosk speech failed', e);
    }
    if ('speechSynthesis' in window) {
      if (now) window.speechSynthesis.cancel();
      window.speechSynthesis.speak(new SpeechSynthesisUtterance(text));
    }
  }

  const sayName = p => p.person.replace(/_/g, ' ');
  // Task names are often in capitals; lower case stops them being spelt out.
  const sayTask = t => t.task.toLowerCase();

  function sayMinutes(ms) {
    const m = Math.ceil(ms / 60000);
    if (m <= 1) return ms > 0 ? 'less than a minute' : 'no time';
    if (m < 60) return `${m} minutes`;
    const h = Math.floor(m / 60), rem = m % 60;
    return `${h} hour${h > 1 ? 's' : ''}` + (rem ? ` ${rem} minutes` : '');
  }

  /** "16:30" -> "4:30 PM", which speech engines read naturally. */
  function sayClock(hhmm) {
    const [h, m] = hhmm.split(':').map(Number);
    return `${((h + 11) % 12) + 1}${m ? `:${pad2(m)}` : ''} ${h < 12 ? 'AM' : 'PM'}`;
  }

  /** What is said when a task changes state. */
  function announcement(p, t, st) {
    const name = sayName(p), task = sayTask(t);
    if (st === 'active') return `${name}, time to ${task}. ${sayMinutes(t.end_ms - now())}.`;
    if (st === 'overtime') return `${name}, time's up for ${task}. Waiting for a parent.`;
    if (st === 'complete') return `Well done ${name}. ${task} is complete.`;
    if (st === 'missed') return `${name}, ${task} was missed.`;
    return null;
  }

  /** Everything about a person's tasks right now, for tap-to-repeat. */
  function statusText(p) {
    const parts = [`${sayName(p)}.`];
    if (p.stars) {
      parts.push(p.stars.reward_ready
        ? 'Your star is complete. Well done! Ask for your reward.'
        : `Your star has ${p.stars.points} of ${p.stars.target} points.`);
    }
    const at = p.attention_task;
    if (at) {
      if (p.attention_state === 'overtime') parts.push(`Time's up for ${sayTask(at)}. Waiting for a parent.`);
      else if (p.attention_state === 'missed') parts.push(`${sayTask(at)} was missed.`);
      else if (p.attention_state === 'complete') parts.push(`${sayTask(at)} is complete.`);
    }
    if (p.active_task) {
      parts.push(`Now: ${sayTask(p.active_task)}, ${sayMinutes(p.active_task.end_ms - now())} left.`);
    }
    const next = p.upcoming.find(u => u.start_ms > now());
    if (next) {
      parts.push(`Next: ${sayTask(next)} at ${sayClock(next.start)}, in ${sayMinutes(next.start_ms - now())}.`);
    } else if (!p.active_task && !at) {
      parts.push('No more tasks today.');
    }
    return parts.join(' ');
  }

  /** The tasks a person's start and completion sounds belong to right now. */
  function soundKeys(p) {
    return {
      active: p.active_task ? taskKey(p.active_task) : null,
      complete: p.attention_state === 'complete' && p.attention_task
        ? taskKey(p.attention_task) : null,
    };
  }

  /** Last announced state of each task, per person: {person: {key: state}}. */
  const spokenStates = {};
  const taskKey = t => `${t.task}|${t.start_ms}`;

  function taskStates(p) {
    const cur = {};
    if (p.active_task) cur[taskKey(p.active_task)] = ['active', p.active_task];
    if (p.attention_task && p.attention_state) {
      cur[taskKey(p.attention_task)] = [p.attention_state, p.attention_task];
    }
    return cur;
  }

  /**
   * Announce each task that has changed state since the last poll, after
   * the person's sound (if one is playing) has finished. Muted people
   * aren't announced, but can still tap to hear.
   */
  function announceChanges(p, afterSound) {
    const prev = spokenStates[p.person];
    const cur = taskStates(p);
    spokenStates[p.person] = Object.fromEntries(
      Object.entries(cur).map(([k, [st]]) => [k, st]));
    if (!speaks(p) || isMuted(p.person)) return;
    const lines = Object.entries(cur)
      .filter(([k, [st]]) => !prev || prev[k] !== st)
      .map(([, [st, t]]) => announcement(p, t, st))
      .filter(Boolean);
    if (lines.length) afterSound.then(() => lines.forEach(line => speak(line)));
  }

  // --- TIME SYNC -----------------------------------------------------------

  async function syncTime() {
    try {
      const res = await FocusFlowAuth.fetch('/api/time');
      const data = await res.json();
      serverTimeOffset = (data.timestamp * 1000) - Date.now();
    } catch (err) {
      console.warn('Time sync failed, using client clock.', err);
    }
  }

  function now() {
    return Date.now() + serverTimeOffset;
  }

  // --- FORMAT HELPERS ------------------------------------------------------

  function formatCountdown(ms) {
    if (ms <= 0) return '0:00';
    const s = Math.ceil(ms / 1000);
    const m = Math.floor(s / 60);
    const sec = s % 60;
    return `${m}:${sec < 10 ? '0' : ''}${sec}`;
  }

  function formatDuration(ms) {
    if (ms <= 0) return 'now';
    const m = Math.ceil(ms / 60000);
    if (m < 60) return `${m} min`;
    const h = Math.floor(m / 60);
    const rem = m % 60;
    return `${h}h ${rem}m`;
  }

  function pad2(n) {
    return n < 10 ? `0${n}` : String(n);
  }

  // --- DOM BUILDER ---------------------------------------------------------

  /**
   * Create a DOM element with attributes and children in one call.
   */
  /**
   * Black or white text, whichever reads better on a person's colour.
   * Light colours are offered to people with a colour deficiency, so text can't
   * always be white.
   */
  function textColourOn(hex) {
    if (!/^#[0-9a-f]{6}$/i.test(hex || '')) return '#fff';
    const [r, g, b] = [1, 3, 5].map(i => {
      const c = parseInt(hex.slice(i, i + 2), 16) / 255;
      return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
    });
    const y = 0.2126 * r + 0.7152 * g + 0.0722 * b;
    // Contrast with white is (1.05)/(y+0.05); with black (y+0.05)/0.05.
    return (y + 0.05) / 0.05 > 1.05 / (y + 0.05) ? '#111' : '#fff';
  }

  function el(tag, opts = {}) {
    const node = document.createElement(tag);
    if (opts.className) node.className = opts.className;
    if (opts.text != null) node.textContent = opts.text;
    if (opts.style) Object.assign(node.style, opts.style);
    if (opts.children) node.append(...opts.children);
    return node;
  }

  // --- RENDER: IDLE VIEW ---------------------------------------------------

  /** The person's reward star: one gold point per good day since their last reward. */
  function starFor(p, size) {
    return FocusFlowStar.svg(Math.min(p.stars.points, p.stars.target), {
      size, stroke: '#263238', ready: p.stars.reward_ready,
      label: `${p.person.replace(/_/g, ' ')}: ${p.stars.points} of ${p.stars.target} star points`,
    });
  }

  function renderIdleStars(data) {
    const elStars = document.getElementById('idle-stars');
    elStars.replaceChildren(...data.filter(p => p.stars).map(p => {
      const item = el('div', { className: 'idle-star' });
      item.append(starFor(p, '10vw'), el('div', { text: p.person.replace(/_/g, ' ') }),
        el('small', { text: p.stars.reward_ready ? 'Reward earned!'
          : `${p.stars.points} of ${p.stars.target}` }));
      return item;
    }));
  }

  function renderIdle(data) {
    elHeader.style.display = 'none';
    elHeader.classList.remove('clock-visible');
    elTasksContainer.style.display = 'none';
    elTasksContainer.classList.remove('visible');
    elIdleView.style.display = 'flex';

    const t = new Date(now());
    elIdleBigClock.textContent = `${pad2(t.getHours())}:${pad2(t.getMinutes())}`;
    elIdleBigDate.textContent = t.toLocaleDateString('en-US', {
      weekday: 'long', month: 'long', day: 'numeric',
    });
    renderIdleStars(data);

    // Flatten and sort upcoming tasks across all persons.
    let upcoming = [];
    data.forEach(p => {
      p.upcoming.forEach(u => upcoming.push({ ...u, person: p.person }));
    });
    upcoming.sort((a, b) => a.start_ms - b.start_ms);
    upcoming = upcoming.slice(0, 4);

    if (upcoming.length === 0) {
      elIdleSchedule.innerHTML = '';
      const empty = el('div', {
        text: 'Enjoy your free time today!',
        style: {
          color: '#666', textAlign: 'center',
          fontSize: '2vw', marginTop: '2vh',
        },
      });
      elIdleSchedule.appendChild(empty);
      return;
    }

    elIdleSchedule.innerHTML = '';
    for (const u of upcoming) {
      const item = el('div', { className: 'sched-item' }, );
      item.append(
        el('span', { className: 'sched-time', text: u.start }),
        el('span', {
          className: 'sched-person',
          text: u.person.replace(/_/g, ' ').toUpperCase(),
        }),
        el('span', { className: 'sched-task', text: u.task }),
      );
      elIdleSchedule.appendChild(item);
    }
  }

  // --- RENDER: ATTENTION CARD (top slot) -----------------------------------

  /**
   * Build the attention card: overtime, missed, or complete task
   * pinned to the top of the column until parent resolution.
   */
  function buildAttentionCard(p) {
    const at = p.attention_task;
    const st = p.attention_state;
    if (!at || !st) return null;

    const cls = st === 'complete' ? 'complete'
      : st === 'missed' ? 'missed'
      : 'active';  // overtime renders on person colour with red timer

    const card = el('div', { className: `task-card ${cls}` });

    if (st === 'complete') {
      card.append(
        el('div', { className: 'card-check', text: '\u2713' }),
        el('div', { className: 'card-task', text: at.task }),
        el('div', { className: 'card-complete-label', text: 'COMPLETE' }),
      );
    } else if (st === 'missed') {
      card.append(
        el('div', { className: 'card-check', text: '\u2715' }),
        el('div', { className: 'card-task', text: at.task }),
        el('div', { className: 'card-complete-label', text: 'MISSED' }),
      );
    } else if (p.color_deficiency) {
      // Overtime for a person with a colour deficiency: a red timer may not stand out,
      // so use stripes and a TIME'S UP label instead of colour alone.
      card.classList.add('overtime-cvd');
      card.style.backgroundColor = p.color;
      card.style.color = textColourOn(p.color);
      card.append(
        el('div', { className: 'card-alert', text: '\u23F0 TIME\u2019S UP' }),
        el('div', { className: 'card-task', text: at.task }),
        el('div', { className: 'card-next', text: 'Waiting for parent' }),
      );
    } else {
      // Overtime — persistent red timer until parent resolves.
      card.style.backgroundColor = p.color;
      card.style.color = textColourOn(p.color);
      card.append(
        el('div', { className: 'card-task', text: at.task }),
        el('div', {
          className: 'card-countdown',
          text: '0:00',
          style: { color: '#ff5252' },
        }),
        el('div', { className: 'card-next', text: 'Waiting for parent' }),
      );
    }
    return card;
  }

  // --- RENDER: TASKS BOARD -------------------------------------------------

  function renderTasks(data) {
    elHeader.style.display = 'flex';
    elHeader.classList.add('clock-visible');
    elTasksContainer.style.display = 'flex';
    elTasksContainer.classList.add('visible');
    elIdleView.style.display = 'none';

    const t = new Date(now());
    elHeaderClock.textContent = `${pad2(t.getHours())}:${pad2(t.getMinutes())}`;
    elHeaderDate.textContent = t.toLocaleDateString('en-US', {
      month: 'short', day: 'numeric',
    });
    elHeaderDay.textContent = t.toLocaleDateString('en-US', { weekday: 'short' });

    const currentTime = now();

    // Column visibility: show if any attention/active task exists,
    // or an upcoming task starts within the visibility window.
    const cols = data.filter(p => {
      if (p.state !== 'idle') return true;
      if (p.upcoming.length > 0) {
        return (p.upcoming[0].start_ms - currentTime) <= VISIBILITY_WINDOW_MS;
      }
      return false;
    });

    if (cols.length === 0) {
      renderIdle(data);
      return;
    }

    elTasksContainer.innerHTML = '';

    for (const p of cols) {
      const col = el('div', { className: 'person-col' });

      // Column heading.
      const heading = el('div', {
        className: 'person-heading',
        text: p.person.replace(/_/g, ' ').toUpperCase() + (speaks(p) ? ' \uD83D\uDD0A' : ''),
      });
      if (p.stars) heading.appendChild(starFor(p, '3.4vw'));
      col.appendChild(heading);

      // Low vision / no sight: tap anywhere in the column to hear it again.
      if (speaks(p)) {
        col.classList.add('speaks');
        col.addEventListener('click', () => speak(statusText(p), true));
      }

      // 1. Attention card (overtime / missed / complete) — top slot.
      const attentionCard = buildAttentionCard(p);
      if (attentionCard) col.appendChild(attentionCard);

      // 2. Active task card — displayed beneath the attention card.
      if (p.active_task) {
        const at = p.active_task;
        const card = el('div', { className: 'task-card active' });
        card.style.backgroundColor = p.color;
        card.style.color = textColourOn(p.color);
        card.append(
          el('div', { className: 'card-task', text: at.task }),
          el('div', {
            className: 'card-countdown',
            text: formatCountdown(at.end_ms - currentTime),
          }),
        );
        col.appendChild(card);
      }

      // 3. Upcoming tasks (max 2, only those after the active task ends).
      let shown = 0;
      const afterMs = p.active_task ? p.active_task.end_ms
        : (p.attention_task ? p.attention_task.end_ms : currentTime);
      for (const u of p.upcoming) {
        if (shown >= 2) break;
        if (u.start_ms > afterMs) {
          const label = formatDuration(u.start_ms - currentTime);
          col.appendChild(el('div', {
            className: 'task-card upcoming',
            children: [
              el('div', { className: 'card-task', text: u.task }),
              el('div', { className: 'card-countdown', text: u.start }),
              el('div', { className: 'card-next', text: `in ${label}` }),
            ],
          }));
          shown++;
        }
      }

      // Filler cards if nothing upcoming was shown.
      if (shown === 0 && !p.active_task && !p.attention_task) {
        col.appendChild(el('div', {
          className: 'task-card free',
          children: [el('div', { className: 'card-task', text: 'No upcoming tasks' })],
        }));
      } else if (shown === 0 && !p.active_task && p.attention_task) {
        // Attention card only — no active task running.
        col.appendChild(el('div', {
          className: 'task-card free',
          children: [el('div', { className: 'card-task', text: 'Waiting for next task' })],
        }));
      }

      elTasksContainer.appendChild(col);
    }
  }

  // --- RENDER DISPATCH -----------------------------------------------------

  /**
   * Decide which view to render from a state array.
   */
  function render(data) {
    const hasBoard = data.some(p =>
      p.state !== 'idle' ||
      (p.upcoming.length > 0 &&
       (p.upcoming[0].start_ms - now()) <= VISIBILITY_WINDOW_MS));
    if (hasBoard) {
      renderTasks(data);
    } else {
      renderIdle(data);
    }
  }

  // --- MAIN LOOP -----------------------------------------------------------

  function tick() {
    ensureAudioRunning();
    FocusFlowAuth.fetch('/api/state')
      .then(res => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.json();
      })
      .then(data => {
        fetchFailures = 0;
        elReconnectOverlay.classList.remove('visible');

        if (!Array.isArray(data)) return;

        data.forEach(p => { mutedByPerson[p.person] = p.muted === true; });

        // Audio: detect state transitions per person, then speak any
        // announcements once that person's sound has finished.
        data.forEach(p => {
          const prev = soundedTasks[p.person] || {};
          const cur = soundKeys(p);
          let sound = Promise.resolve();
          if (cur.active && cur.active !== prev.active) {
            sound = playActivationSound(p.person, p.sound, p.beeps);
          }
          if (cur.complete && cur.complete !== prev.complete) {
            sound = sound.then(() => playCompleteSound(p.person, p.complete_sound));
          }
          soundedTasks[p.person] = cur;
          announceChanges(p, sound);
        });

        // Render fresh state and cache it.
        lastGoodData = data;
        saveCachedState();
        render(data);
      })
      .catch(err => {
        // No key or a refused key: the key prompt is showing instead.
        if (err instanceof FocusFlowAuth.AuthError) return;
        console.error('Fetch failed', err);
        fetchFailures++;
        if (fetchFailures >= MAX_FETCH_FAILURES) {
          elReconnectOverlay.classList.add('visible');
        }
      });
  }

  // --- OFFLINE CACHE (LocalStorage) -----------------------------------------

  function saveCachedState() {
    if (!lastGoodData) return;
    try {
      localStorage.setItem(LS_STATE_KEY, JSON.stringify({
        data: lastGoodData,
        ts: now(),
      }));
    } catch (e) {
      // Storage may be full or unavailable in kiosk mode — non-fatal.
    }
  }

  function loadCachedState() {
    try {
      const cached = JSON.parse(localStorage.getItem(LS_STATE_KEY));
      if (cached && Array.isArray(cached.data)) {
        // Seed transition tracking so no stale audio fires on reconnect.
        cached.data.forEach(p => {
          soundedTasks[p.person] = soundKeys(p);
          spokenStates[p.person] = Object.fromEntries(
            Object.entries(taskStates(p)).map(([k, [st]]) => [k, st]));
        });
        // Only render from cache if the first live poll hasn't arrived yet.
        if (!lastGoodData) {
          render(cached.data);
        }
      }
    } catch (e) {
      console.warn('Failed to parse cached state:', e);
    }
  }

  // --- FULLSCREEN ----------------------------------------------------------

  function enterFullscreen() {
    const docEl = document.documentElement;
    if (!docEl.fullscreenElement && !docEl.webkitFullscreenElement) {
      if (docEl.requestFullscreen) docEl.requestFullscreen();
      else if (docEl.webkitRequestFullscreen) docEl.webkitFullscreen;
    }
    document.removeEventListener('click', enterFullscreen);
    document.removeEventListener('touchstart', enterFullscreen);
  }

  // --- INIT ----------------------------------------------------------------

  loadCachedState();           // Instant paint from cache, if available.
  syncTime().then(tick);
  setInterval(tick, POLL_INTERVAL_MS);
  setInterval(syncTime, TIME_SYNC_INTERVAL_MS);

  // On the idle clock, a tap reads out the next task for everyone whose
  // tasks are spoken.
  elIdleView.addEventListener('click', () => {
    const people = (lastGoodData || []).filter(speaks);
    if (people.length) speak(people.map(statusText).join(' '), true);
  });

  document.addEventListener('click', enterFullscreen);
  document.addEventListener('touchstart', enterFullscreen);
})();