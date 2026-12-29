/* One replay frame at a time `ms`, from the terminal frame and the readings'
 * reveal plan: the browser's copy of `replay_frames.at_time`. It is the frame
 * reader of a compact replay page and the player's fixation steps. Its output
 * is checked trace for trace against the public Plotly figure.
 *
 * As part of an exported file, Scanpath Studio's code may be shared under any
 * terms, but not as a general figure program: see "Additional permission for
 * exported files" in NOTICE,
 * https://github.com/lacclab/scanpath-studio/blob/main/NOTICE
 */
function frameAtTime(terminal, readings, ms, name, previewLimit, selectedSample, selectedFixation) {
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
  function lower(values, bound) {
    var lo = 0, hi = values.length;
    while (lo < hi) {
      var mid = (lo + hi) >>> 1;
      if (values[mid] < bound) { lo = mid + 1; } else { hi = mid; }
    }
    return lo;
  }
  function reveal(slot, count, start) {
    var t = data[slot];
    start = start || 0;
    function masked(values) {
      return Array(start).fill(null).concat(values.slice(start, count))
        .concat(Array(values.length - Math.max(count, start)).fill(null));
    }
    data[slot] = Object.assign({}, t, {x: masked(t.x), y: masked(t.y)});
  }
  // Where a reading that carries a spotlight looks now, or null: `_gaze_position`.
  function gazeOf(run) {
    var i, x, y;
    if (run.sample_times) {
      if (selectedSample && selectedSample.run === run) {
        i = selectedSample.index;
        if (selectedSample.missing && run.valid_until) { return null; }
      } else {
        i = upper(run.sample_times, ms) - 1;
        if (run.valid_until && ms >= run.valid_until[i]) { return null; }
      }
      x = run.x; y = run.y;
    } else {
      i = selectedFixation && selectedFixation.run === run ?
        selectedFixation.index : upper(run.times, ms) - 1;
      x = run.gaze[0]; y = run.gaze[1];
    }
    return i < 0 || x[i] == null || y[i] == null ? null : [tenth(x[i]), tenth(y[i])];
  }
  function tenth(v) { return Math.floor(v * 10 + 0.5) / 10; }
  // The shaded box with a circle left out round each gaze: `_shade_around`.
  var followed = readings.filter(function (run) { return run.spotlight; });
  if (followed.length) {
    var light = followed[0].spotlight, edge = light.box;
    var gazes = followed.map(gazeOf).filter(function (g) { return g; });
    var sx = [edge[0], edge[2], edge[2], edge[0], edge[0]];
    var sy = [edge[1], edge[1], edge[3], edge[3], edge[1]];
    gazes.forEach(function (g, i) {
      var seen = gazes.slice(0, i).some(function (o) { return o[0] === g[0] && o[1] === g[1]; });
      if (seen) { return; }
      sx.push(null); sy.push(null);
      var others = gazes.map(function (o) { return [o[0] - g[0], o[1] - g[1]]; })
        .filter(function (d) { return d[0] !== 0 || d[1] !== 0; });
      light.ring.forEach(function (u) {
        var px = Math.min(edge[2] - g[0], Math.max(edge[0] - g[0], light.radius * u[0]));
        var py = Math.min(edge[3] - g[1], Math.max(edge[1] - g[1], light.radius * u[1]));
        var scale = 1;
        others.forEach(function (d) {
          var past = (px * d[0] + py * d[1]) / (d[0] * d[0] + d[1] * d[1]) - 0.5;
          if (past > 0) { px = px - past * d[0]; py = py - past * d[1]; }
        });
        others.forEach(function (d) {
          var along = (px * d[0] + py * d[1]) / (d[0] * d[0] + d[1] * d[1]);
          if (along > 0.5) { scale = Math.min(scale, 0.5 / along); }
        });
        [[px, edge[0] - g[0], edge[2] - g[0]], [py, edge[1] - g[1], edge[3] - g[1]]].forEach(function (p) {
          if (p[0] > p[2] && p[2] >= 0) { scale = Math.min(scale, p[2] / p[0]); }
          else if (p[0] < p[1] && p[1] <= 0) { scale = Math.min(scale, p[1] / p[0]); }
        });
        sx.push(tenth(Math.min(edge[2], Math.max(edge[0], g[0] + scale * px))));
        sy.push(tenth(Math.min(edge[3], Math.max(edge[1], g[1] + scale * py))));
      });
    });
    data[light.slot] = Object.assign({}, data[light.slot], {x: sx, y: sy});
  }
  readings.forEach(function (run) {
    if (run.sample_times) {
      var times = run.sample_times, end = upper(times, ms);
      if (selectedSample && selectedSample.run === run) { end = selectedSample.index + 1; }
      var mode = run.history || 'interval', start = 0;
      if (mode === 'current') {
        start = Math.max(0, end - 1);
        var hidden = selectedSample && selectedSample.run === run ?
          selectedSample.missing : end && !run.hold && ms >= run.valid_until[start];
        if (!run.hold && hidden) { start = end; }
      } else if (mode !== 'all' && run.interval) {
        start = upper(times, ms - run.interval);
      }
      var count = end - start, limit = previewLimit ? Math.min(previewLimit, count) : count;
      function take(arr) {
        if (limit === count) { return arr.slice(start, end); }
        return Array.from({length: limit}, function (_, i) {
          return arr[start + Math.round(i * (count - 1) / (limit - 1))];
        });
      }
      var stamps = take(run.timestamps);
      var samples = {type: 'scatter', x: take(run.x), y: take(run.y), customdata: stamps};
      var marker = {};
      if (run.time_color) { marker.color = stamps; }
      if (end && mode !== 'current' && run.fade) {
        var span = mode === 'trail' ? run.interval : Math.max(ms - times[0], 1);
        marker.opacity = take(times).map(function (t) {
          return run.opacity * (1 - 0.8 * Math.min(1, (ms - t) / span));
        });
      }
      if (Object.keys(marker).length) { samples.marker = marker; }
      data[run.sample_slot] = samples;
      return;
    }
    // The user can step through individual fixations with identical timestamps.
    var picked = selectedFixation && selectedFixation.run === run;
    var count = picked ? selectedFixation.index + 1 : upper(run.times, ms), i = count - 1;
    if (run.word_slot != null) {
      var box = run.word_boxes[i], duration = run.durations[i];
      var active = box && (picked || (duration > 0 && ms < run.times[i] + duration));
      data[run.word_slot] = Object.assign({}, data[run.word_slot], {
        x: active ? [box[0], box[2], box[2], box[0], box[0]] : Array(5).fill(null),
        y: active ? [box[1], box[1], box[3], box[3], box[1]] : Array(5).fill(null)
      });
    }
    // A trail keeps only the last `run.trail_length` fixations before the current one.
    var first = run.trail_length != null ? Math.max(0, i - run.trail_length) : 0;
    run.points.forEach(function (slot) { reveal(slot, count, first); });
    if (run.saccades != null) { reveal(run.saccades, Math.max(0, i) * 3, first * 3); }
    if (run.arrows != null) { reveal(run.arrows, upper(run.segments, i - 1), lower(run.segments, first)); }
    if (!count) {
      if (run.current != null) { reveal(run.current, 0); }
      return;
    }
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
        // A native replay's final frame keeps the original opacity on its last fixation.
        var full = Array.isArray(m.opacity) ? m.opacity[m.opacity.length - 1] : m.opacity;
        if (full == null) { full = 1; }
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
