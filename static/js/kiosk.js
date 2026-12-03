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

  /** Previous per-person states for audio transition detection. */
  const prevStates = {};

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

  function playBeeps(beepCount = 1) {
    playTone(660, 120, beepCount, 270);
  }

  function playAscendingTone() {
    playTone(523, 150, 1);
    setTimeout(() => playTone(659, 150, 1), 200);
    setTimeout(() => playTone(784, 300, 1), 400);
  }

  /**
   * Attempt to play a media file, falling back to a synth-based function
   * if the file is missing, the path is null, or playback fails.
   */
  function playSoundWithFallback(soundPath, fallbackFn) {
    if (soundPath) {
      const audio = new Audio(soundPath);
      audio.play().catch(err => {
        console.warn(`Media playback failed (${soundPath}), using fallback.`, err);
        fallbackFn();
      });
    } else {
      fallbackFn();
    }
  }

  /**
   * Play the activation sound for a person, respecting mute preference.
   */
  function playActivationSound(person, soundPath, beepCount = 1) {
    initAudio();
    if (isMuted(person)) return;
    playSoundWithFallback(soundPath, () => playBeeps(beepCount));
  }

  /**
   * Play the completion sound for a person, respecting mute preference.
   */
  function playCompleteSound(person, soundPath) {
    initAudio();
    if (isMuted(person)) return;
    playSoundWithFallback(soundPath, playAscendingTone);
  }

  /** Per-person mute flags, as reported by the server in /api/state. */
  const mutedByPerson = {};

  /**
   * Check the per-person mute flag set from the admin page.
   */
  function isMuted(person) {
    return mutedByPerson[person] === true;
  }

  // --- TIME SYNC -----------------------------------------------------------

  async function syncTime() {
    try {
      const res = await fetch('/api/time');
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
  function el(tag, opts = {}) {
    const node = document.createElement(tag);
    if (opts.className) node.className = opts.className;
    if (opts.text != null) node.textContent = opts.text;
    if (opts.style) Object.assign(node.style, opts.style);
    if (opts.children) node.append(...opts.children);
    return node;
  }

  // --- RENDER: IDLE VIEW ---------------------------------------------------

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
    } else {
      // Overtime — persistent red timer until parent resolves.
      card.style.backgroundColor = p.color;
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
      col.appendChild(el('div', {
        className: 'person-heading',
        text: p.person.replace(/_/g, ' ').toUpperCase(),
      }));

      // 1. Attention card (overtime / missed / complete) — top slot.
      const attentionCard = buildAttentionCard(p);
      if (attentionCard) col.appendChild(attentionCard);

      // 2. Active task card — displayed beneath the attention card.
      if (p.active_task) {
        const at = p.active_task;
        const card = el('div', { className: 'task-card active' });
        card.style.backgroundColor = p.color;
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
    fetch('/api/state')
      .then(res => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.json();
      })
      .then(data => {
        fetchFailures = 0;
        elReconnectOverlay.classList.remove('visible');

        if (!Array.isArray(data)) return;

        data.forEach(p => { mutedByPerson[p.person] = p.muted === true; });

        // Audio: detect state transitions per person.
        data.forEach(p => {
          const prev = prevStates[p.person];
          if (p.state === 'active' && prev !== 'active') {
            playActivationSound(p.person, p.sound, p.beeps);
          }
          if (p.state === 'complete' && prev !== 'complete') {
            playCompleteSound(p.person, p.complete_sound);
          }
          prevStates[p.person] = p.state;
        });

        // Render fresh state and cache it.
        lastGoodData = data;
        saveCachedState();
        render(data);
      })
      .catch(err => {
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
          prevStates[p.person] = p.state;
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

  document.addEventListener('click', enterFullscreen);
  document.addEventListener('touchstart', enterFullscreen);
})();