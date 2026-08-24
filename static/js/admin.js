/**
 * FocusFlow Admin Panel Client
 *
 * Polls the server for active/upcoming tasks and provides controls to
 * mark tasks as complete or missed, clear flags, and add new tasks
 * to the schedule.
 *
 * Dependencies: None (vanilla ES6+).
 * Target: Desktop/tablet admin interface.
 */

'use strict';

(function () {
  // --- CONSTANTS ----------------------------------------------------------

  /** Polling interval for /api/state in milliseconds. */
  const POLL_INTERVAL_MS = 5000;

  /** Maps the form's day-type selector to server-compatible day arrays. */
  const DAY_TYPE_MAP = {
    all: ['sun', 'mon', 'tue', 'wed', 'thu', 'fri', 'sat'],
    weekday: ['mon', 'tue', 'wed', 'thu', 'fri'],
    weekend: ['sat', 'sun'],
  };

  // --- DOM ELEMENTS -------------------------------------------------------

  const elLoading = document.getElementById('loading');
  const elAdminPanel = document.getElementById('admin-panel');
  const elActiveTasks = document.getElementById('active-tasks');
  const elTaskForm = document.getElementById('task-form');
  const elEditPerson = document.getElementById('edit-person');
  const elEditTask = document.getElementById('edit-task');
  const elEditStart = document.getElementById('edit-start');
  const elEditDuration = document.getElementById('edit-duration');
  const elEditDays = document.getElementById('edit-days');
  const elSaveBtn = document.getElementById('save-btn');
  const elFeedback = document.getElementById('save-feedback');

  // --- STATE --------------------------------------------------------------

  /** Buttons currently in an async operation (to prevent double-submit). */
  const pendingButtons = new Set();

  // --- HELPERS ------------------------------------------------------------

  /**
   * Escape HTML special characters to prevent XSS when building innerHTML.
   *
   * @param {string} str - Raw string.
   * @returns {string} Escaped string safe for innerHTML.
   */
  function escapeHtml(str) {
    const div = document.createElement('div');
    div.textContent = str;
    return div.innerHTML;
  }

  /**
   * Disable a button during an async operation and re-enable on completion.
   *
   * @param {HTMLButtonElement} btn - The button to guard.
   * @param {Promise} promise - The async operation to await.
   * @returns {Promise} The original promise (pass-through).
   */
  function withDisabledButton(btn, promise) {
    if (pendingButtons.has(btn)) return promise;
    pendingButtons.add(btn);
    btn.disabled = true;
    return promise.finally(() => {
      btn.disabled = false;
      pendingButtons.delete(btn);
    });
  }

  /**
   * Show a brief feedback message after a save attempt.
   *
   * @param {string} msg - Message to display.
   * @param {boolean} [isError=false] - Whether the message is an error.
   */
  function showFeedback(msg, isError = false) {
    if (!elFeedback) return;
    elFeedback.textContent = msg;
    elFeedback.className = `save-feedback ${isError ? 'error' : 'success'}`;
    setTimeout(() => {
      if (elFeedback) elFeedback.textContent = '';
    }, 4000);
  }

  // --- API CALLS ----------------------------------------------------------

  /**
   * Mark a task as complete or missed.
   *
   * @param {string} person - Person/group identifier.
   * @param {string} task - Task name.
   * @param {string} action - Either "complete" or "missed".
   * @returns {Promise<boolean>} True if the request succeeded.
   */
  async function resolveTask(person, task, action) {
    try {
      const res = await fetch('/api/task/resolve', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ person, task, action }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error || `HTTP ${res.status}`);
      }
      return true;
    } catch (err) {
      console.error('resolveTask failed:', err);
      alert(`Failed to mark task: ${err.message}`);
      return false;
    }
  }

  /**
   * Clear a task flag (undo complete or missed).
   *
   * @param {string} person - Person/group identifier.
   * @param {string} task - Task name.
   * @returns {Promise<boolean>} True if the request succeeded.
   */
  async function clearFlag(person, task) {
    try {
      const res = await fetch('/api/task/clear', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ person, task }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error || `HTTP ${res.status}`);
      }
      return true;
    } catch (err) {
      console.error('clearFlag failed:', err);
      alert(`Failed to clear flag: ${err.message}`);
      return false;
    }
  }

  // --- RENDER -------------------------------------------------------------

  /**
   * Render the list of active and upcoming tasks with action buttons.
   *
   * @param {Array<Object>} data - State array from /api/state.
   */
  function renderTasks(data) {
    elActiveTasks.innerHTML = '';
    const allTasks = [];

    data.forEach(p => {
      if (p.active_task) {
        allTasks.push({
          person: p.person,
          task: p.active_task.task,
          start: p.active_task.start,
          duration: p.active_task.duration_min,
          status: p.state,
          start_ms: p.active_task.start_ms,
          end_ms: p.active_task.end_ms,
        });
      }
      p.upcoming.forEach(u => {
        allTasks.push({
          person: p.person,
          task: u.task,
          start: u.start,
          duration: 0,
          status: 'idle',
          start_ms: u.start_ms,
          end_ms: 0,
        });
      });
    });

    allTasks.sort((a, b) => a.start_ms - b.start_ms);

    if (allTasks.length === 0) {
      const li = document.createElement('li');
      li.style.cssText = 'padding:1rem;color:#666;';
      li.textContent = 'No tasks scheduled.';
      elActiveTasks.appendChild(li);
      return;
    }

    for (const t of allTasks) {
      const li = document.createElement('li');
      li.className = 'task-item';

      // --- Task info (XSS-safe: using textContent) ---
      const infoDiv = document.createElement('div');
      infoDiv.className = 'task-info';

      const nameDiv = document.createElement('div');
      nameDiv.className = 'task-name';
      nameDiv.textContent = `${t.person.replace(/_/g, ' ').toUpperCase()} — ${t.task}`;

      const metaDiv = document.createElement('div');
      metaDiv.className = 'task-meta';
      metaDiv.textContent = `${t.start} (${t.duration}m)`;

      // Status badge.
      const statusBadge = document.createElement('span');
      statusBadge.className = `task-status status-${t.status}`;
      statusBadge.textContent = t.status.toUpperCase();
      metaDiv.appendChild(statusBadge);

      infoDiv.append(nameDiv, metaDiv);

      // --- Action buttons ---
      const actionDiv = document.createElement('div');

      if (t.status === 'active' || t.status === 'overtime') {
        const grp = document.createElement('div');
        grp.className = 'btn-group';

        const btnComplete = document.createElement('button');
        btnComplete.className = 'btn btn-success';
        btnComplete.textContent = 'Complete';
        btnComplete.addEventListener('click', () =>
          handleResolve(t.person, t.task, 'complete', btnComplete),
        );

        const btnMissed = document.createElement('button');
        btnMissed.className = 'btn btn-danger';
        btnMissed.textContent = 'Missed';
        btnMissed.addEventListener('click', () =>
          handleResolve(t.person, t.task, 'missed', btnMissed),
        );

        grp.append(btnComplete, btnMissed);
        actionDiv.appendChild(grp);
      } else if (t.status === 'missed') {
        const btn = document.createElement('button');
        btn.className = 'btn btn-clear';
        btn.textContent = 'Clear Missed';
        btn.addEventListener('click', () =>
          handleClear(t.person, t.task, btn),
        );
        actionDiv.appendChild(btn);
      } else if (t.status === 'complete') {
        const btn = document.createElement('button');
        btn.className = 'btn btn-clear';
        btn.textContent = 'Undo';
        btn.addEventListener('click', () =>
          handleClear(t.person, t.task, btn),
        );
        actionDiv.appendChild(btn);
      } else if (t.status === 'done') {
        const span = document.createElement('span');
        span.style.cssText = 'color:green;font-size:0.8rem;';
        span.textContent = 'RESOLVED';
        actionDiv.appendChild(span);
      } else {
        const span = document.createElement('span');
        span.style.cssText = 'color:#999;font-size:0.8rem;';
        span.textContent = 'Upcoming';
        actionDiv.appendChild(span);
      }

      li.append(infoDiv, actionDiv);
      elActiveTasks.appendChild(li);
    }
  }

  // --- EVENT HANDLERS -----------------------------------------------------

  /**
   * Handle a resolve-task button click with confirmation and disabled state.
   *
   * @param {string} person - Person identifier.
   * @param {string} task - Task name.
   * @param {string} action - "complete" or "missed".
   * @param {HTMLButtonElement} btn - The clicked button.
   */
  async function handleResolve(person, task, action, btn) {
    if (!confirm(`Mark ${task} as ${action}?`)) return;
    await withDisabledButton(btn, resolveTask(person, task, action));
    loadState();
  }

  /**
   * Handle a clear-flag button click with disabled state.
   *
   * @param {string} person - Person identifier.
   * @param {string} task - Task name.
   * @param {HTMLButtonElement} btn - The clicked button.
   */
  async function handleClear(person, task, btn) {
    await withDisabledButton(btn, clearFlag(person, task));
    loadState();
  }

  /**
   * Handle the add-task form submission.
   * Fetches the current schedule, appends the new task, and POSTs back.
   *
   * @param {Event} e - The submit event.
   */
  async function handleFormSubmit(e) {
    e.preventDefault();

    const person = elEditPerson.value.trim();
    const task = elEditTask.value.trim();
    const start = elEditStart.value;
    const duration = parseInt(elEditDuration.value, 10);
    const daysType = elEditDays.value;
    const days = DAY_TYPE_MAP[daysType] || DAY_TYPE_MAP.all;

    if (!person || !task || !start || !duration || duration <= 0) {
      showFeedback('Please fill in all fields correctly.', true);
      return;
    }

    try {
      // Fetch current schedule.
      const schedRes = await fetch('/api/schedule');
      if (!schedRes.ok) throw new Error('Failed to load schedule.');
      const sched = await schedRes.json();

      // Append the new task.
      if (!sched.schedules[person]) {
        sched.schedules[person] = { color: '#6d4aff', beeps: 1, tasks: [] };
      }
      sched.schedules[person].tasks.push({ task, start, duration_min: duration, days });

      // Save.
      const saveRes = await fetch('/api/schedule', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(sched),
      });
      if (!saveRes.ok) {
        const err = await saveRes.json().catch(() => ({}));
        throw new Error(err.error || `HTTP ${saveRes.status}`);
      }

      showFeedback('Task saved successfully.');
      elTaskForm.reset();
      loadState();
    } catch (err) {
      console.error('Save failed:', err);
      showFeedback(`Save failed: ${err.message}`, true);
    }
  }

  // --- DATA LOADING -------------------------------------------------------

  /**
   * Fetch /api/state and render the task list.
   */
  async function loadState() {
    try {
      const res = await fetch('/api/state');
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      renderTasks(data);
      elLoading.style.display = 'none';
      elAdminPanel.style.display = 'block';
    } catch (err) {
      console.error('loadState failed:', err);
      elLoading.textContent = 'Error loading data.';
    }
  }

  // --- INIT ---------------------------------------------------------------

  elTaskForm.addEventListener('submit', handleFormSubmit);
  loadState();
  setInterval(loadState, POLL_INTERVAL_MS);
})();