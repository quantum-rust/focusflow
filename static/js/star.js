/**
 * The FocusFlow reward star: a seven-pointed star, one point per day.
 * Each point (shard) is white until earned, then golden. Used by the report
 * page and the tablet.
 *
 *   FocusFlowStar.svg(points, { size: '8rem', stroke: '#555', label: '...' })
 *
 * Built with DOM calls (no HTML strings).
 */
'use strict';

(function () {
  const NS = 'http://www.w3.org/2000/svg';
  const SHARDS = 7;
  const GOLD = '#FFD700';
  const WHITE = '#FFFFFF';
  const OUTER = 47;   // tip radius
  const INNER = 20;   // radius of the notches between tips

  function at(radius, degrees) {
    const a = (degrees * Math.PI) / 180;
    return `${(radius * Math.cos(a)).toFixed(2)},${(radius * Math.sin(a)).toFixed(2)}`;
  }

  /**
   * @param {number} points  earned points; the first `points` shards are gold
   * @param {object} opts    size (CSS length), stroke (outline colour),
   *                         label (accessible text), ready (reward earned: glow)
   */
  function svg(points, opts = {}) {
    const earned = Math.max(0, Math.min(SHARDS, Math.floor(points || 0)));
    const s = document.createElementNS(NS, 'svg');
    s.setAttribute('viewBox', '-50 -50 100 100');
    s.setAttribute('width', opts.size || '6rem');
    s.setAttribute('height', opts.size || '6rem');
    s.setAttribute('role', 'img');
    s.setAttribute('aria-label', opts.label || `${earned} of ${SHARDS} star points`);
    s.classList.add('ff-star');
    if (opts.ready) s.classList.add('ff-star-ready');

    const step = 360 / SHARDS;
    for (let i = 0; i < SHARDS; i++) {
      // Shard i: from the centre out to tip i, between its two notches.
      // Tip 0 points straight up; shards fill clockwise.
      const tip = -90 + i * step;
      const shard = document.createElementNS(NS, 'polygon');
      shard.setAttribute('points',
        `0,0 ${at(INNER, tip - step / 2)} ${at(OUTER, tip)} ${at(INNER, tip + step / 2)}`);
      shard.setAttribute('fill', i < earned ? GOLD : WHITE);
      shard.setAttribute('stroke', opts.stroke || '#555');
      shard.setAttribute('stroke-width', '1.5');
      shard.setAttribute('stroke-linejoin', 'round');
      s.appendChild(shard);
    }
    return s;
  }

  window.FocusFlowStar = { svg, SHARDS };
})();
