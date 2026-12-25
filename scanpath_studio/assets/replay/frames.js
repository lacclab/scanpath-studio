/* The replay's frames as its HTML page carries them: frame 0 whole and the
 * changes after it (`plots.pack_replay_frames`). The player asks
 * `gd._spsFrameAt(index)` for one complete frame at a time, including on a
 * backwards seek.
 *
 * A delta node is `null` (unchanged), `[0, value]` (replaced),
 * `[1, {key: node}, [dropped keys]?]` (an object's changed keys), or
 * `[2, [indices], [values]]` (a same-length array's changed slots). Unchanged
 * values are shared between frames rather than copied: Plotly copies a frame's
 * objects before applying it and never writes into a frame.
 *
 * `__SCANPATH_PACKED_FRAMES__` becomes the JSON; `{plot_id}` stays literal for
 * plotly.py, as in the player.
 *
 * As part of an exported file, Scanpath Studio's code may be shared under any
 * terms, but not as a general figure program: see "Additional permission for
 * exported files" in NOTICE,
 * https://github.com/lacclab/scanpath-studio/blob/main/NOTICE
 */
(function () {
  var gd = document.getElementById('{plot_id}');
  if (!gd || typeof Plotly === 'undefined') { return; }
  var packed = __SCANPATH_PACKED_FRAMES__;
  var own = Object.prototype.hasOwnProperty;
  function patch(prev, node) {
    if (node === null) { return prev; }
    var out, i, k;
    if (node[0] === 0) { return node[1]; }
    if (node[0] === 1) {
      out = {};
      for (k in prev) { if (own.call(prev, k)) { out[k] = prev[k]; } }
      for (k in node[1]) { if (own.call(node[1], k)) { out[k] = patch(prev[k], node[1][k]); } }
      for (i = 0; node[2] && i < node[2].length; i++) { delete out[node[2][i]]; }
      return out;
    }
    out = prev.slice();
    for (i = 0; i < node[1].length; i++) { out[node[1][i]] = node[2][i]; }
    return out;
  }
  var state = {};
  function unpack(f) {
    var frame = {}, k;
    for (k in f) { if (own.call(f, k) && k !== 'p') { frame[k] = f[k]; } }
    if (f.p) {
      frame.data = f.p.map(function (node, i) {
        var slot = f.traces ? f.traces[i] : i;
        state[slot] = patch(state[slot], node);
        return state[slot];
      });
    }
    return frame;
  }
  // Keep only the current trace state. A backwards seek starts at frame zero.
  var index = -1, frame;
  gd._spsFrameAt = function (target) {
    if (target < index) { state = {}; index = -1; }
    while (index < target) { frame = unpack(packed[++index]); }
    return frame;
  };
})();
