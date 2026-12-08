/* One replay frame at a time `ms`, from the terminal frame and the readings'
 * reveal plan: the browser's copy of `replay_frames.at_time`. It is the frame
 * reader of a compact replay page and the player's fixation steps. Its output
 * is checked trace for trace against the public Plotly figure.
 */
function frameAtTime(terminal, readings, ms, name) {
  if (!terminal.data) { return Object.assign({}, terminal, {name: name}); }
  var data = terminal.data.slice();
  function upper(values, bound) {
    var lo = 0, hi = values.length;
    while (lo < hi) {
      var mid = (lo + hi) >>> 1;
      if (values[mid] <= bound) { lo = mid + 1; } else { hi = mid; }
    }
    return lo;
  }
  function reveal(slot, count) {
    var t = data[slot];
    function masked(values) {
      return values.slice(0, count).concat(Array(values.length - count).fill(null));
    }
    data[slot] = Object.assign({}, t, {x: masked(t.x), y: masked(t.y)});
  }
  readings.forEach(function (run) {
    var count = Math.max(1, upper(run.times, ms)), i = count - 1;
    run.points.forEach(function (slot) { reveal(slot, count); });
    if (run.saccades != null) { reveal(run.saccades, i * 3); }
    if (run.arrows != null) { reveal(run.arrows, upper(run.segments, i - 1)); }
    var frac = 1;
    if (run.grow) {
      var d = run.durations[i];
      if (d && d > 0) { frac = Math.min(1, Math.max(run.grow_start, (ms - run.times[i]) / d)); }
    }
    (run.trails || []).forEach(function (slot) {
      var g = data[slot], m = g.marker || {}, changes = {};
      var sizes = typeof m.size === 'number' ? g.x.map(function () { return m.size; }) : m.size;
      if (!Array.isArray(sizes)) { return; }
      if (frac < 1) {
        changes.size = sizes.slice();
        changes.size[i] = changes.size[i] * frac;
      }
      if (run.fade) {
        var full = m.opacity == null ? 1 : +m.opacity;
        changes.opacity = sizes.map(function (_, k) { return k < i ? full * run.fade_opacity : full; });
      }
      if (changes.size || changes.opacity) {
        data[slot] = Object.assign({}, g, {marker: Object.assign({}, m, changes)});
      }
    });
    if (run.order != null) {
      var o = data[run.order], c = run.order_colors;
      var colors = o.x.map(function (_, k) { return k < i ? c[0] : c[1]; });
      data[run.order] = Object.assign({}, o, {textfont: Object.assign({}, o.textfont || {}, {color: colors})});
    }
    if (run.current == null) { return; }
    var source = terminal.data[run.points[0]];
    var t = data[run.current];
    data[run.current] = Object.assign({}, t, {
      x: [source.x[i]], y: [source.y[i]], marker: Object.assign({}, t.marker, {size: [(run.sizes[i] - 8) * frac + 8]})
    });
  });
  return {name: name, traces: terminal.traces, data: data};
}
