/**
 * FocusFlow sound player, shared by the tablet and the admin pages.
 *
 * FocusFlowSounds.play(src, clip) plays a sound file with an uploaded
 * sound's settings: clip = {volume: 0-1, start: seconds, end: seconds or
 * null}. It resolves true when the sound has finished (or was stopped), and
 * false if it couldn't play, so the caller can fall back to a tone.
 * With {exclusive: true} (previews) it first stops anything playing; the
 * tablet leaves that off, so two people's sounds can overlap.
 * FocusFlowSounds.stop() stops whatever is playing.
 */
(function () {
  'use strict';
  const MAX_MS = 10000;   // never let one sound hold things up longer
  const playing = new Set();   // {audio, finish}

  function stop() {
    Array.from(playing).forEach(p => p.finish(true));
  }

  function play(src, clip, opts) {
    if (opts && opts.exclusive) stop();
    return new Promise(resolve => {
      const audio = new Audio(src);
      const c = clip || {};
      const start = Number(c.start) || 0;
      const end = c.end == null ? null : Number(c.end);
      audio.volume = Math.min(1, Math.max(0, c.volume == null ? 1 : Number(c.volume)));
      let timer = null, settled = false;
      const me = {
        audio,
        finish(ok) {
          if (settled) return;
          settled = true;
          clearTimeout(timer);
          audio.pause();
          playing.delete(me);
          resolve(ok);
        },
      };
      playing.add(me);
      const cap = end != null ? Math.min(MAX_MS, (end - start) * 1000 + 250) : MAX_MS;
      timer = setTimeout(() => me.finish(true), cap);
      audio.addEventListener('ended', () => me.finish(true));
      audio.addEventListener('timeupdate', () => {
        if (end != null && audio.currentTime >= end) me.finish(true);
      });
      const begin = () => {
        if (start > 0) {
          try { audio.currentTime = start; } catch (e) { /* plays from the start */ }
        }
        audio.play().catch(err => {
          console.warn(`Sound playback failed (${src}).`, err);
          me.finish(false);
        });
      };
      // Seeking needs the file's metadata first.
      if (start > 0 && audio.readyState < 1) {
        audio.addEventListener('loadedmetadata', begin, { once: true });
        audio.addEventListener('error', () => me.finish(false), { once: true });
        audio.load();
      } else {
        begin();
      }
    });
  }

  window.FocusFlowSounds = { play, stop };
})();
