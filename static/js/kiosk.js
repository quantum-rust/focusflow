(function () {
  'use strict';

  const VISIBILITY_WINDOW_MS = 90 * 60 * 1000;
  const POLL_INTERVAL_MS = 1000;

  // DOM Elements
  const elHeader = document.getElementById('header');
  const elHeaderClock = document.getElementById('header-clock');
  const elHeaderDate = document.getElementById('header-date');
  const elHeaderDay = document.getElementById('header-day');
  const elIdleView = document.getElementById('idle-view');
  const elTasksContainer = document.getElementById('tasks-container');
  const elIdleBigClock = document.getElementById('idle-big-clock');
  const elIdleBigDate = document.getElementById('idle-big-date');
  const elIdleSchedule = document.getElementById('idle-schedule');

  // ---- AUDIO ----
  let audioCtx = null;

  function initAudio() {
    if (!audioCtx) {
      audioCtx = new (window.AudioContext || window.webkitAudioContext)();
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

  function playAscendingTone() {
    if (!audioCtx) return;
    playTone(523, 150, 1);
    setTimeout(() => playTone(659, 150, 1), 200);
    setTimeout(() => playTone(784, 300, 1), 400);
  }

  function playActivationSound(beepCount = 1) {
    initAudio();
    playTone(660, 120, beepCount, 270);
  }

  function playCompleteSound() {
    initAudio();
    playAscendingTone();
  }

  // ---- HELPERS ----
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

  // ---- RENDER: IDLE ----
  function renderIdle(data) {
    elHeader.style.display = 'none';
    elTasksContainer.style.display = 'none';
    elTasksContainer.classList.remove('visible');
    elIdleView.style.display = 'flex';

    const now = new Date();
    elIdleBigClock.textContent = `${pad2(now.getHours())}:${pad2(now.getMinutes())}`;
    elIdleBigDate.textContent = now.toLocaleDateString('en-US', {
      weekday: 'long', month: 'long', day: 'numeric'
    });

    // Flatten upcoming tasks across all persons
    let upcoming = [];
    data.forEach(p => {
      p.upcoming.forEach(u => upcoming.push({ ...u, person: p.person }));
    });
    upcoming.sort((a, b) => a.start_ms - b.start_ms);
    upcoming = upcoming.slice(0, 4);

    if (upcoming.length === 0) {
      elIdleSchedule.innerHTML = '<div style="color:#666;text-align:center;font-size:2vw;margin-top:2vh;">No upcoming tasks</div>';
      return;
    }

    let html = '';
    for (const u of upcoming) {
      html += '<div class="sched-item">';
      html += `<span class="sched-time">${u.start}</span>`;
      html += `<span class="sched-person">${u.person.replace(/_/g, ' ').toUpperCase()}</span>`;
      html += `<span class="sched-task">${u.task}</span>`;
      html += '</div>';
    }
    elIdleSchedule.innerHTML = html;
  }

  // ---- RENDER: TASKS ----
  function renderTasks(data) {
    elHeader.style.display = 'flex';
    elTasksContainer.style.display = 'flex';
    elTasksContainer.classList.add('visible');
    elIdleView.style.display = 'none';
    elTasksContainer.innerHTML = '';

    const now = Date.now();

    // Filter visible columns
    const cols = data.filter(p => {
      if (p.state !== 'idle') return true;
      if (p.upcoming.length > 0) {
        return (p.upcoming[0].start_ms - now) <= VISIBILITY_WINDOW_MS;
      }
      return false;
    });

    if (cols.length === 0) {
      renderIdle(data);
      return;
    }

    for (const p of cols) {
      const col = document.createElement('div');
      col.className = 'person-col';

      // 1. Person heading
      const heading = document.createElement('div');
      heading.className = 'person-heading';
      heading.textContent = p.person.replace(/_/g, ' ').toUpperCase();
      col.appendChild(heading);

      // 2. Main card (active/complete/missed)
      if (p.active_task) {
        const at = p.active_task;
        const card = document.createElement('div');
        const cls = p.state === 'complete' ? 'complete'
          : p.state === 'missed' ? 'missed' : 'active';
        card.className = `task-card ${cls}`;

        if (p.state === 'complete') {
          card.innerHTML =
            '<div class="card-check">✓</div>'
            + `<div class="card-task">${at.task}</div>`
            + '<div class="card-complete-label">COMPLETE</div>';
        } else if (p.state === 'missed') {
          card.innerHTML =
            '<div class="card-check">✕</div>'
            + `<div class="card-task">${at.task}</div>`
            + '<div class="card-complete-label">MISSED</div>';
        } else {
          card.style.backgroundColor = p.color;
          const isOver = now > at.end_ms;
          const cd = isOver ? '0:00' : formatCountdown(at.end_ms - now);
          card.innerHTML =
            `<div class="card-task">${at.task}</div>`
            + `<div class="card-countdown"${isOver ? ' style="color:#ff5252"' : ''}>${cd}</div>`
            + `<div class="card-next">${isOver ? 'Waiting for parent' : ''}</div>`;
        }
        col.appendChild(card);
      }

      // 3. Upcoming tasks (next 2)
      let shown = 0;
      const afterMs = p.active_task ? p.active_task.end_ms : now;

      for (const u of p.upcoming) {
        if (shown >= 2) break;
        if (u.start_ms > afterMs) {
          const upCard = document.createElement('div');
          upCard.className = 'task-card upcoming';
          const label = formatDuration(u.start_ms - now);
          upCard.innerHTML =
            `<div class="card-task">${u.task}</div>`
            + `<div class="card-countdown">${u.start}</div>`
            + `<div class="card-next">in ${label}</div>`;
          col.appendChild(upCard);
          shown++;
        }
      }

      // Filler cards
      if (shown === 0 && !p.active_task) {
        const fc = document.createElement('div');
        fc.className = 'task-card free';
        fc.innerHTML = '<div class="card-task">No upcoming tasks</div>';
        col.appendChild(fc);
      } else if (shown === 0 && p.active_task) {
        const lc = document.createElement('div');
        lc.className = 'task-card free';
        lc.innerHTML = '<div class="card-task">Last task</div>';
        col.appendChild(lc);
      }

      elTasksContainer.appendChild(col);
    }
  }

  // ---- MAIN LOOP ----
  let prevStates = {};

  function tick() {
    fetch('/api/state')
      .then(r => r.json())
      .then(data => {
        // Audio: detect state transitions
        data.forEach(p => {
          const prev = prevStates[p.person];
          if (p.state === 'active' && prev !== 'active') {
            playActivationSound(p.beeps);
          }
          if (p.state === 'complete' && prev !== 'complete') {
            playCompleteSound();
          }
          prevStates[p.person] = p.state;
        });

        // Render
        const hasActive = data.some(p => p.state !== 'idle');
        if (hasActive) {
          renderTasks(data);
        } else {
          renderIdle(data);
        }
      })
      .catch(e => console.error('Fetch failed', e));
  }

  // ---- FULLSCREEN ----
  function enterFullscreen() {
    const elem = document.documentElement;
    if (elem.requestFullscreen) elem.requestFullscreen();
    else if (elem.webkitRequestFullscreen) elem.webkitRequestFullscreen();
    document.removeEventListener('click', enterFullscreen);
    document.removeEventListener('touchstart', enterFullscreen);
  }

  // ---- INIT ----
  tick();
  setInterval(tick, POLL_INTERVAL_MS);

  document.addEventListener('click', enterFullscreen);
  document.addEventListener('touchstart', enterFullscreen);
})();