/**
 * FocusFlow Kiosk Client
 *
 * Polls the server for pre-computed schedule state and renders either an
 * idle clock view or a task board with active and upcoming tasks.
 *
 * Supports per-person media files for activation and completion sounds,
 * with automatic fallback to beep-based synthesis if no media file is
 * declared or playback fails.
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

  /** Consecutive fetch failure counter. */
  let fetchFailures = 0;

  // --- AUDIO ---------------------------------------------------------------
  //
  /** Lazily-initialised AudioContext for synth beep tones. */
  let audioCtx = null;

  /**
   * Initialise the AudioContext if it hasn't been created yet.
   * Must be called after a user gesture to satisfy autoplay policies.
   */
  function initAudio() {
    if (!audioCtx) {
      audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    }
  }

  /**
   * Ensure the AudioContext is running (browsers suspend it after inactivity).
   */
  function ensureAudioRunning() {
    if (audioCtx && audioCtx.state === 'suspended') {
      audioCtx.resume();
    }
  }

  /**
   * Play a sequence of sine-wave tones.
   *
   * @param {number} freq       - Frequency in Hz.
   * @param {number} durationMs - Duration of each tone in milliseconds.
   * @param {number} [count=1]  - Number of tones to play.
   * @param {number} [spacingMs] - Gap between tones (defaults to duration + 150ms).
   */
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

  /**
   * Play the default beep fallback for activation sounds.
   *
   * @param {number} [beepCount=1] - Number of beeps to play.
   */
  function playBeeps(beepCount = 1) {
    playTone(660, 120, beepCount, 270);
  }

  /**
   * Play an ascending three-note completion chime (C-E-G).
   */
  function playAscendingTone() {
    playTone(523, 150, 1);
    setTimeout(() => playTone(659, 150, 1), 200);
    setTimeout(() => playTone(784, 300, 1), 400);
  }

  /**
   * Attempt to play a media file, falling back to a synth-based function
   * if the file is missing, the path is null, or playback fails.
   *
   * @param {string|null} soundPath  - Relative path to media file, or null.
   * @param {Function}   fallbackFn - Function to call if media playback fails.
   */
  function playSoundWithFallback(soundPath, fallbackFn) {
    if (soundPath) {
      const audio = new Audio(soundPath);
      audio.play().catch(err => {
        console.warn(
          `Media playback failed (${soundPath}), using fallback.`,
          err,
        );
        fallbackFn();
      });
    } else {
      fallbackFn();
    }
  }

  /**
   * Play the activation sound for a person.
   *
   * Tries a per-person media file first. If none is declared or
   * playback fails, falls back to the configured number of beeps.
   *
   * @param {string|null} soundPath - Relative path to media file, or null.
   * @param {number} [beepCount=1]  - Number of beeps for fallback.
   */
  function playActivationSound(soundPath, beepCount = 1) {
    initAudio();
    playSoundWithFallback(soundPath, () => playBeeps(beepCount));
  }

  /**
   * Play the completion sound for a person.
   *
   * Tries a per-person media file first. If none is declared or
   * playback fails, falls back to the ascending three-note chime.
   *
   * @param {string|null} soundPath - Relative path to media file, or null.
   */
  function playCompleteSound(soundPath) {
    initAudio();
    playSoundWithFallback(soundPath, playAscendingTone);
  }

  // --- TIME SYNC -----------------------------------------------------------

  /**
   * Fetch server time and compute the offset from client clock.
   *
   * @returns {Promise<void>}
   */
  async function syncTime() {
    try {
      const res = await fetch('/api/time');
      const data = await res.json();
      serverTimeOffset = (data.timestamp * 1000) - Date.now();
    } catch (err) {
      console.warn('Time sync failed, using client clock.', err);
    }
  }

  /**
   * Return the current time in milliseconds, corrected for server offset.
   *
   * @returns {number} Server-aligned epoch milliseconds.
   */
  function now() {
    return Date.now() + serverTimeOffset;
  }

  // --- FORMAT HELPERS ------------------------------------------------------

  /**
   * Format a millisecond duration as M:SS (ceiling to nearest second).
   *
   * @param {number} ms - Milliseconds remaining.
   * @returns {string} Formatted countdown string.
   */
  function formatCountdown(ms) {
    if (ms <= 0) return '0:00';
    const s = Math.ceil(ms / 1000);
    const m = Math.floor(s / 60);
    const sec = s % 60;
    return `${m}:${sec < 10 ? '0' : ''}${sec}`;
  }

  /**
   * Format a millisecond duration as a human-readable relative string.
   *
   * @param {number} ms - Milliseconds until a task starts.
   * @returns {string} e.g. "5 min", "1h 30m", "now".
   */
  function formatDuration(ms) {
    if (ms <= 0) return 'now';
    const m = Math.ceil(ms / 60000);
    if (m < 60) return `${m} min`;
    const h = Math.floor(m / 60);
    const rem = m % 60;
    return `${h}h ${rem}m`;
  }

  /**
   * Pad a number to two digits with a leading zero.
   *
   * @param {number} n - Number to pad.
   * @returns {string} Two-digit string.
   */
  function pad2(n) {
    return n < 10 ? `0${n}` : String(n);
  }

  // --- RENDER: IDLE VIEW ---------------------------------------------------

  /**
   * Render the idle view (large clock + upcoming task preview).
   *
   * @param {Array<Object>} data - State array from /api/state.
   */
  function renderIdle(data) {
    elHeader.style.display = 'none';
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
      const empty = document.createElement('div');
      empty.style.cssText = 'color:#666;text-align:center;font-size:2vw;margin-top:2vh;';
      empty.textContent = 'No upcoming tasks';
      elIdleSchedule.innerHTML = '';
      elIdleSchedule.appendChild(empty);
      return;
    }

    elIdleSchedule.innerHTML = '';
    for (const u of upcoming) {
      const item = document.createElement('div');
      item.className = 'sched-item';

      const timeSpan = document.createElement('span');
      timeSpan.className = 'sched-time';
      timeSpan.textContent = u.start;

      const personSpan = document.createElement('span');
      personSpan.className = 'sched-person';
      personSpan.textContent = u.person.replace(/_/g, ' ').toUpperCase();

      const taskSpan = document.createElement('span');
      taskSpan.className = 'sched-task';
      taskSpan.textContent = u.task;

      item.append(timeSpan, personSpan, taskSpan);
      elIdleSchedule.appendChild(item);
    }
  }

  // --- RENDER: TASKS BOARD -------------------------------------------------

  /**
   * Create a DOM element with attributes and children in one call.
   *
   * @param {string} tag - HTML tag name.
   * @param {Object} [opts] - Optional properties.
   * @param {string} [opts.className] - Class to apply.
   * @param {string} [opts.text] - Text content (uses textContent, XSS-safe).
   * @param {Object} [opts.style] - Inline style overrides.
   * @param {HTMLElement[]} [opts.children] - Child elements to append.
   * @returns {HTMLElement} The created element.
   */
  function el(tag, opts = {}) {
    const node = document.createElement(tag);
    if (opts.className) node.className = opts.className;
    if (opts.text != null) node.textContent = opts.text;
    if (opts.style) Object.assign(node.style, opts.style);
    if (opts.children) node.append(...opts.children);
    return node;
  }

  /**
   * Render the active task board (columns per person with active + upcoming cards).
   *
   * @param {Array<Object>} data - State array from /api/state.
   */
  function renderTasks(data) {
    elHeader.style.display = 'flex';
    elHeader.classList.add('clock-visible');
    elTasksContainer.style.display = 'flex';
    elTasksContainer.classList.add('visible');
    elIdleView.style.display = 'none';
    elTasksContainer.innerHTML = '';

    const t = new Date(now());
    elHeaderClock.textContent = `${pad2(t.getHours())}:${pad2(t.getMinutes())}`;
    elHeaderDate.textContent = t.toLocaleDateString('en-US', {
      month: 'short', day: 'numeric',
    });
    elHeaderDay.textContent = t.toLocaleDateString('en-US', { weekday: 'short' });

    const currentTime = now();

    // Filter to only show columns with active tasks or imminent upcoming.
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

    for (const p of cols) {
      const col = el('div', { className: 'person-col' });

      // Column heading.
      col.appendChild(el('div', {
        className: 'person-heading',
        text: p.person.replace(/_/g, ' ').toUpperCase(),
      }));

      // Active / complete / missed card.
      if (p.active_task) {
        const at = p.active_task;
        const cls = p.state === 'complete' ? 'complete'
          : p.state === 'missed' ? 'missed'
          : 'active';
        const card = el('div', { className: `task-card ${cls}` });

        if (p.state === 'complete') {
          card.append(
            el('div', { className: 'card-check', text: '\u2713' }),
            el('div', { className: 'card-task', text: at.task }),
            el('div', { className: 'card-complete-label', text: 'COMPLETE' }),
          );
        } else if (p.state === 'missed') {
          card.append(
            el('div', { className: 'card-check', text: '\u2715' }),
            el('div', { className: 'card-task', text: at.task }),
            el('div', { className: 'card-complete-label', text: 'MISSED' }),
          );
        } else {
          card.style.backgroundColor = p.color;
          const isOver = currentTime > at.end_ms;
          card.append(
            el('div', { className: 'card-task', text: at.task }),
            el('div', {
              className: 'card-countdown',
              text: isOver ? '0:00' : formatCountdown(at.end_ms - currentTime),
              style: isOver ? { color: '#ff5252' } : null,
            }),
            el('div', {
              className: 'card-next',
              text: isOver ? 'Waiting for parent' : '',
            }),
          );
        }
        col.appendChild(card);
      }

      // Upcoming task cards (max 2, only those after the active task ends).
      let shown = 0;
      const afterMs = p.active_task ? p.active_task.end_ms : currentTime;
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

      // Filler cards.
      if (shown === 0 && !p.active_task) {
        col.appendChild(el('div', {
          className: 'task-card free',
          children: [el('div', { className: 'card-task', text: 'No upcoming tasks' })],
        }));
      } else if (shown === 0 && p.active_task) {
        col.appendChild(el('div', {
          className: 'task-card free',
          children: [el('div', { className: 'card-task', text: 'Last task' })],
        }));
      }

      elTasksContainer.appendChild(col);
    }
  }

  // --- MAIN LOOP -----------------------------------------------------------

  /**
   * Fetch /api/state, trigger audio on state transitions, and render.
   */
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

        // Audio: detect state transitions.
        data.forEach(p => {
          const prev = prevStates[p.person];
          if (p.state === 'active' && prev !== 'active') {
            playActivationSound(p.sound, p.beeps);
          }
          if (p.state === 'complete' && prev !== 'complete') {
            playCompleteSound(p.complete_sound);
          }
          prevStates[p.person] = p.state;
        });

        // Render.
        const hasActive = data.some(p => p.state !== 'idle');
        if (hasActive) {
          renderTasks(data);
        } else {
          renderIdle(data);
        }
      })
      .catch(err => {
        console.error('Fetch failed', err);
        fetchFailures++;
        if (fetchFailures >= MAX_FETCH_FAILURES) {
          elReconnectOverlay.classList.add('visible');
        }
      });
  }

  // --- FULLSCREEN ----------------------------------------------------------

  /**
   * Enter fullscreen on first user interaction (click or touch).
   * Removes its own listeners after firing once.
   */
  function enterFullscreen() {
    const docEl = document.documentElement;
    if (!document.fullscreenElement && !document.webkitFullscreenElement) {
      if (docEl.requestFullscreen) docEl.requestFullscreen();
      else if (docEl.webkitRequestFullscreen) docEl.webkitRequestFullscreen();
    }
    document.removeEventListener('click', enterFullscreen);
    document.removeEventListener('touchstart', enterFullscreen);
  }

  // --- INIT ----------------------------------------------------------------

  syncTime().then(tick);
  setInterval(tick, POLL_INTERVAL_MS);
  setInterval(syncTime, TIME_SYNC_INTERVAL_MS);

  document.addEventListener('click', enterFullscreen);
  document.addEventListener('touchstart', enterFullscreen);
})();