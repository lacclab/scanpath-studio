/* The replay's clock, run after `newPlot` with `{plot_id}` replaced by a plain
 * string replace (plotly.py's `post_script`, or the docs site's own loader), so
 * the braces need no escaping.
 *
 * Plotly's own ▶ Play steps a frame on the first display tick *after* its
 * duration and restarts the next frame's clock from there, so every hold rounds
 * up to whole ticks and the rounding accumulates: on a 60 Hz screen a 40 ms
 * frame lasts 50 ms, and a 20.8 s reading replays in 26 s. No duration can fix
 * that from the figure, since the tick is the viewer's. So every HTML surface
 * embeds this player, which shows whichever frame the wall clock has reached,
 * reading the frame times, the speed and the autoplay intent off
 * `layout.meta`, where `plots.make_scanpath_animation` stamps them.
 * `plots.animation_player_post_script` documents what it does on the page.
 *
 * `__FRAME_AT_TIME__` becomes `frame_at_time.js`.
 *
 * As part of an exported file, Scanpath Studio's code may be shared under any
 * terms, but not as a general figure program: see "Additional permission for
 * exported files" in NOTICE,
 * https://github.com/lacclab/scanpath-studio/blob/main/NOTICE
 */
(function () {
  var gd = document.getElementById('{plot_id}');
  if (!gd) { return; }
  __FRAME_AT_TIME__
  var terminal = gd._spsTerminal, previewLimit = 0;
  if (terminal) {
    var clock = gd.layout.meta;
    gd._spsFrameAt = function (i) {
      return frameAtTime(terminal, clock.scanpath_fixation_steps, clock.scanpath_frame_times_ms[i], String(i), previewLimit);
    };
  }
  var readFrame = gd._spsFrameAt;
  var tries = 0;
  // Plain Plotly HTML attaches named frames after newPlot resolves. Packed
  // pages already have a reader and need no named frames.
  (function init() {
    var meta = gd.layout && gd.layout.meta;
    var td = gd._transitionData;
    if (typeof Plotly === 'undefined' || !gd.on || !meta ||
        !(readFrame || (td && td._frames && td._frames.length))) {
      if (++tries < 200) { setTimeout(init, 50); }
      return;
    }
    run(meta);
  })();

  function run(meta) {
    var times = meta.scanpath_frame_times_ms;
    var speed = meta.scanpath_playback_speed;
    if (!times || !times.length || !(speed > 0)) { return; }
    var last = times.length - 1;
    var jump = {mode: 'immediate', frame: {duration: 0, redraw: false},
                transition: {duration: 0}};
    // Restart and the time slider draw their frame in full, as the figure's
    // own Restart button and slider steps do.
    var leap = {mode: 'immediate', frame: {duration: 0, redraw: true},
                transition: {duration: 0}};
    var shown = 0, raf = null, t0 = 0, resume = false, bar = null;
    var exactTime = null, eventIndex = -1;
    var readings = meta.scanpath_fixation_steps || [], events = [];
    readings.forEach(function (r, side) {
      r.times.forEach(function (ms, index) { events.push({ms: ms, side: side, index: index}); });
    });
    events.sort(function (a, b) { return a.ms - b.ms || a.side - b.side || a.index - b.index; });
    // A fixation or its following gap can fit completely between grid frames.
    // Redraw at those boundaries without changing the movie grid or its slider.
    var wordEdges = [];
    readings.forEach(function (run) {
      if (run.word_slot == null) { return; }
      run.times.forEach(function (ms, i) {
        wordEdges.push(ms);
        if (run.durations[i] > 0) { wordEdges.push(ms + run.durations[i]); }
      });
    });
    wordEdges.sort(function (a, b) { return a - b; });
    var template = terminal;
    var sampleRuns = readings.filter(function (r) { return r.sample_times && (r.sample_times.length || (r.missing_steps || []).length); });
    var stepRun = !events.length && sampleRuns.length ? sampleRuns[0] : null;
    var sampleIndex = -1, selectedSample = null;
    function frameTemplate() {
      if (!template) { template = readFrame ? readFrame(last) : gd._transitionData._frames[last]; }
      return template;
    }
    function observation(run, index) {
      var gaps = run.missing_steps || [], lo = 0, hi = gaps.length;
      while (lo < hi) {
        var mid = (lo + hi) >>> 1;
        if (gaps[mid] <= index) { lo = mid + 1; } else { hi = mid; }
      }
      var missing = lo > 0 && gaps[lo - 1] === index;
      var point = index - lo;
      var stamp = missing ? run.missing_timestamps[lo - 1] : run.timestamps[point];
      return {run: run, index: point, missing: missing, stamp: stamp,
              time: missing ? stamp - run.origin : run.sample_times[point]};
    }
    function currentSample(run, time, count) {
      var lo = 0, hi = count;
      while (lo < hi) {
        var mid = (lo + hi) >>> 1;
        if (observation(run, mid).time <= time) { lo = mid + 1; } else { hi = mid; }
      }
      return lo - 1;
    }

    function frameAt(ms, grid = times) {  // the last frame whose reading time has been reached
      var lo = 0, hi = grid.length - 1;
      while (lo < hi) {
        var mid = (lo + hi + 1) >> 1;
        if (grid[mid] <= ms) { lo = mid; } else { hi = mid - 1; }
      }
      return lo;
    }
    // An 'immediate' animate drops every frame still queued, rejects each
    // dropped draw's promise without a reason and then emits
    // plotly_animationinterrupted. A draw rejected that way after such an
    // event is expected; any other rejection (an error, or a frame Plotly
    // could not find) still reaches the page as an unhandled rejection.
    var interruptions = 0;
    gd.on('plotly_animationinterrupted', function () { interruptions++; });
    var pendingSeek = null;
    function animate(frame, options) {
      pendingSeek = null;  // a direct draw supersedes a seek not yet drawn
      var before = interruptions;
      Plotly.animate(gd, frame, options).catch(function (error) {
        if (error !== undefined || interruptions === before) { throw error; }
      });
    }
    function draw(k, options) {
      var frame = previewLimit && !terminal ? frameAtTime(frameTemplate(), readings, times[k], String(k), previewLimit) :
        (readFrame ? readFrame(k) : [String(k)]);
      animate(frame, options);
      if (readFrame) {
        if (bar) { bar.at(k); }
        else if (gd.layout.sliders && gd.layout.sliders[0] && gd.layout.sliders[0].active !== k) {
          Plotly.relayout(gd, {'sliders[0].active': k});
        }
      }
    }
    function show(k) {
      shown = k;
      exactTime = null; eventIndex = -1; sampleIndex = -1; selectedSample = null;
      draw(k, jump);
    }
    // A late tick skips frames rather than falling behind the clock.
    function tick() {
      if (!gd.isConnected) { raf = null; leave(); return; }
      var ms = (performance.now() - t0) * speed, k = frameAt(ms);
      var edge = wordEdges.length ? wordEdges[frameAt(ms, wordEdges)] : -1;
      if (edge > times[k] && edge <= ms && k < last) {
        if (exactTime !== edge) {
          shown = k; exactTime = edge; eventIndex = -1;
          animate(frameAtTime(frameTemplate(), readings, edge, 'word-edge', previewLimit), jump);
          if (bar) { bar.at(k); }
        }
      } else if (k !== shown) { show(k); }
      raf = k < last ? requestAnimationFrame(tick) : null;
    }
    function stop() {
      if (raf !== null) { cancelAnimationFrame(raf); raf = null; }
    }
    function play() {
      if (raf !== null) { return; }  // already playing: keep the clock
      var start = exactTime;
      if (start === null) { show(shown < last ? shown : 0); start = times[shown]; }
      else if (eventIndex >= 0 && wordEdges.length) {
        // Return from a manual step to the actual interval at this time.
        eventIndex = -1;
        animate(frameAtTime(frameTemplate(), readings, start, 'resume', previewLimit), jump);
        if (bar) { bar.at(shown); }
      }
      t0 = performance.now() - start / speed;
      raf = requestAnimationFrame(tick);
    }
    // Restart, and the toolbar's time slider. Seeks made before the running
    // script returns (a script sending several input events at once) draw
    // once, the last of them, rather than queueing frames that only replace
    // each other.
    function seek(k) {
      stop();
      exactTime = null; eventIndex = -1; sampleIndex = -1; selectedSample = null;
      shown = k;
      var queued = pendingSeek !== null;
      pendingSeek = k;
      if (queued) { return; }
      Promise.resolve().then(function () {
        var target = pendingSeek;
        pendingSeek = null;
        if (target !== null) { draw(target, leap); }
      });
    }
    function step(direction) {
      stop();
      if (stepRun) {
        var cursor = exactTime === null ? times[shown] : exactTime;
        var count = stepRun.sample_times.length + (stepRun.missing_steps || []).length;
        var index = sampleIndex < 0 ? currentSample(stepRun, cursor, count) : sampleIndex;
        if (direction < 0 && sampleIndex < 0 && index >= 0 && observation(stepRun, index).time < cursor) { index++; }
        sampleIndex = Math.min(count - 1, Math.max(0, index + direction));
        selectedSample = observation(stepRun, sampleIndex);
        exactTime = selectedSample.time;
        shown = frameAt(exactTime);
        animate(frameAtTime(frameTemplate(), readings, exactTime, 'sample-step', previewLimit, selectedSample), leap);
        var point = selectedSample.index;
        var position = selectedSample.missing ? 'Tracking lost' : '(' + stepRun.x[point] + ', ' + stepRun.y[point] + ')';
        bar.at(shown, (stepRun.label ? stepRun.label + ' · ' : '') + 'Sample ' + (sampleIndex + 1) +
          ', ' + selectedSample.stamp + ' ms, ' + position);
        return;
      }
      var i = eventIndex;
      if (i < 0) {
        // From a frame (playing, paused or scrubbed), step from the fixation
        // it shows: the latest one whose onset it has reached.
        var ms = exactTime === null ? times[shown] : exactTime;
        i = -1;
        while (i + 1 < events.length && events[i + 1].ms <= ms) { i++; }
      }
      i = Math.max(0, Math.min(i + direction, events.length - 1));
      var e = events[i], r = readings[e.side], j = e.index;
      selectedSample = null; eventIndex = i; exactTime = e.ms; shown = frameAt(e.ms);
      var frame = frameAtTime(frameTemplate(), readings, e.ms, 'fixation-step', previewLimit, null, {run: r, index: j});
      animate(frame, leap);
      var words = r.words[j], duration = r.durations[j];
      var recorded = Array.isArray(r.recorded) ? r.recorded[j] : r.recorded;
      var detail = (r.label ? r.label + ' · ' : '') + 'Fixation ' + (r.ids[j] || (j + 1)) +
        ', ' + (recorded ? 'onset ' : 'estimated onset ') + e.ms + ' ms' +
        (duration == null ? '' : ', duration ' + duration + ' ms') + (words ? ', ' + words : '');
      bar.at(shown, detail);
    }

    // Whatever put a frame on screen — this clock, the slider, Restart — Play
    // resumes from it.
    gd.on('plotly_animatingframe', function (e) {
      var k = parseInt(e && e.name, 10);
      if (k >= 0 && k <= last) {
        shown = k;
        if (bar) { bar.at(k); }
      }
    });
    gd.on('plotly_buttonclicked', function (e) {
      var name = e && e.button && e.button.name;
      if (name === 'play') { play(); }
      else if (readFrame && name === 'restart') { seek(0); }
      else { stop(); }
    });
    gd.on('plotly_sliderstart', stop);
    gd.on('plotly_sliderchange', function (e) {
      if (!e || !e.interaction) { return; }
      if (readFrame && e.step) { seek(Number(e.step.args[0][0])); } else { stop(); }
    });
    // A background tab gets no ticks; carry on from the same frame on return.
    function onVisibility() {
      if (!gd.isConnected) { stop(); leave(); return; }
      if (document.hidden) { resume = raf !== null; stop(); }
      else if (resume) { resume = false; play(); }
    }
    // A page that swaps content without reloading (the docs site) can drop the
    // plot; let go of the document then, so the plot can be collected.
    function leave() {
      document.removeEventListener('visibilitychange', onVisibility);
    }
    document.addEventListener('visibilitychange', onVisibility);

    // Right-click on the replay opens the app's shared menu
    // (`context_menu.MENU_JS`), when the page holding this frame has one:
    // play or pause, restart, copy the frame, or the Playback settings.
    function sharedMenu() {
      try {
        var host = window.parent;
        if (!host || host === window || !window.frameElement) { return null; }
        return host.__spsMenu || null;
      } catch (e) { return null; }
    }
    // The rest the app does: the Replay preset tile's menu item of the
    // same name, picked through the app's menu (`controls._animation_tile_menu`).
    function animationTile(action) {
      try {
        var state = window.parent.__spsMenuTargets;
        var source = state && state.sources.context_menu;
        if (!source || !source.data.targets['st-key-viz_view_animation']) { return; }
        state.nonce += 1;
        source.send('pick', { target: 'viz_view_animation', action: action, nonce: state.nonce });
      } catch (e) { /* not inside the app */ }
    }
    if (typeof gd.addEventListener === 'function') {
      gd.addEventListener('contextmenu', function (e) {
        var menu = sharedMenu();
        if (!menu) { return; }
        if (menu.justLongPressed()) { e.preventDefault(); return; }
        e.preventDefault();
        var box = window.frameElement.getBoundingClientRect();
        var x = box.left + e.clientX, y = box.top + e.clientY;
        menu.show({
          x: x, y: y, title: 'Replay',
          items: [
            { action: 'toggle', label: raf === null ? 'Play' : 'Pause' },
            { action: 'restart', label: 'Restart' },
            { action: 'copy_image', label: 'Copy this frame as an image' },
            '-',
            { action: 'settings', label: 'Playback settings…' },
            { action: 'export', label: 'Export video…' },
          ],
          themeFrom: window.frameElement, returnFocus: null, docs: [document],
          onPick: function (action) {
            if (action === 'toggle') {
              if (raf === null) { play(); } else { stop(); }
            } else if (action === 'restart') {
              seek(0);
              play();
            } else if (action === 'copy_image') {
              menu.copy(Plotly.toImage(gd, { format: 'png', scale: 2 })
                .then(function (url) { return fetch(url); })
                .then(function (r) { return r.blob(); }), x, y);
            } else if (action === 'settings') {
              if (!menu.openSettings('animation')) { animationTile('settings'); }
            } else if (action === 'export') {
              animationTile('export');
            }
          },
        });
      });
    }

    // A page whose figure has its own controls hidden (`plots.replay_page`)
    // gets this toolbar above the figure instead, in the embedder's slot
    // (`{plot_id}-transport`) when it has one.
    if (meta.scanpath_toolbar > 0) { bar = toolbar(meta.scanpath_toolbar); }

    // Plotly's ▶ Play button, where it is drawn: this clock takes over what it does.
    var edit = {};
    (gd.layout.updatemenus || []).forEach(function (menu, i) {
      (menu.buttons || []).forEach(function (button, j) {
        if (button.name === 'play') {
          edit['updatemenus[' + i + '].buttons[' + j + '].execute'] = false;
        }
      });
    });
    // A page that asks for reduced motion stays paused: the reader starts
    // the replay with ▶ or Space.
    var reduceMotion = typeof window.matchMedia === 'function' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    var from = askedFrame();
    Promise.resolve(Plotly.relayout(gd, edit)).then(function () {
      if (from !== null) { seek(from); }
      if (meta.scanpath_autoplay && !reduceMotion) { play(); }
    });

    // The app's figure menu (*Replay from this fixation*) leaves the
    // fixation's order label on the page that holds this replay's frame, for
    // the replay it starts to open at. Older asks, or one for a fixation this
    // replay doesn't draw, start from the beginning.
    function askedFrame() {
      var host = null, ask = null;
      try {
        host = window.parent;
        if (!host || host === window) { return null; }
        ask = host.__spsReplayFrom;
        host.__spsReplayFrom = null;
      } catch (e) { return null; }
      if (!ask || !(Date.now() - ask.at < 120000)) { return null; }
      var run = readings[0];
      if (!run || !run.ids) { return null; }
      for (var i = 0; i < run.ids.length; i++) {
        if (String(run.ids[i]) === String(ask.order)) { return frameAt(run.times[i]); }
      }
      return null;
    }

    // The colour scheme of the page showing the replay. Inside the app the
    // replay is a same-origin iframe, and Streamlit sets `color-scheme` on
    // `.stApp` to the active theme; prefers-color-scheme would be the
    // computer's setting instead, which can differ. A saved replay, or a page
    // the frame can't read, is light, like the toolbar's buttons.
    function pageScheme() {
      try {
        var host = window.parent;
        if (!host || host === window) return 'light';
        var app = host.document.querySelector('.stApp');
        if (!app) return 'light';
        var scheme = host.getComputedStyle(app).colorScheme || '';
        return /\bdark\b/.test(scheme) && !/\blight\b/.test(scheme) ? 'dark' : 'light';
      } catch (e) {
        return 'light';
      }
    }

    // One row: ▶ Play, ⏸ Pause, ⟲ Restart, the time slider and its readout.
    // The labels, the readout's text and the font are the figure's own
    // controls', so the two never disagree.
    function toolbar(px) {
      var menu = (gd.layout.updatemenus || [])[0] || {};
      var slider = (gd.layout.sliders || [])[0] || {};
      var steps = slider.steps || [];
      var prefix = (slider.currentvalue && slider.currentvalue.prefix) || '';
      var slot = document.getElementById(gd.id + '-transport');
      if (!slot) {
        slot = document.createElement('div');
        slot.style.width = gd.style.width;
        gd.parentNode.insertBefore(slot, gd);
      }
      slot.setAttribute('data-sps-transport', '');
      slot.setAttribute('role', 'group');
      slot.setAttribute('aria-label', 'Replay controls');
      var st = slot.style;
      st.display = 'flex';
      st.flexWrap = 'wrap';
      st.rowGap = '4px';
      st.alignItems = 'center';
      st.gap = '6px';
      st.boxSizing = 'border-box';
      st.height = 'auto';
      st.minHeight = px + 'px';
      st.fontFamily = (menu.font && menu.font.family) || 'sans-serif';
      st.fontSize = '13px';
      st.color = '#444';
      function label(name, fallback) {
        var found = (menu.buttons || []).filter(function (b) { return b.name === name; });
        return (found[0] && found[0].label) || fallback;
      }
      function button(name, fallback, fn) {
        var b = document.createElement('button');
        b.type = 'button';
        b.textContent = label(name, fallback);
        b.setAttribute('data-name', name);
        if (name === 'previous' || name === 'next') {
          b.title = name === 'previous' ? 'Previous fixation' : 'Next fixation';
          b.setAttribute('aria-label', b.title);
        }
        var bs = b.style;
        bs.height = Math.max(24, px - 8) + 'px';
        bs.minWidth = '24px';
        bs.padding = '0 8px';
        bs.font = 'inherit';
        bs.color = 'inherit';
        bs.background = '#fff';
        bs.border = '1px solid #ccc';
        bs.borderRadius = '4px';
        bs.cursor = 'pointer';
        bs.whiteSpace = 'nowrap';
        b.addEventListener('click', fn);
        slot.appendChild(b);
        return b;
      }
      button('play', 'Play', play);
      button('pause', 'Pause', stop);
      button('restart', 'Restart', function () { seek(0); });
      if (events.length || sampleRuns.length) {
        var previous = button('previous', '‹', function () { step(-1); });
        var next = button('next', '›', function () { step(1); });
        function labelSteps() {
          var unit = stepRun ? 'gaze sample' : 'fixation';
          previous.title = 'Previous ' + unit; next.title = 'Next ' + unit;
          previous.setAttribute('aria-label', previous.title); next.setAttribute('aria-label', next.title);
        }
        labelSteps();
        if (sampleRuns.length + (events.length ? 1 : 0) > 1) {
          var picker = document.createElement('select');
          picker.setAttribute('aria-label', 'Step by');
          picker.title = 'Choose what the arrows step through. Changing this setting pauses the replay.';
          function option(value, text) {
            var o = document.createElement('option'); o.value = value; o.textContent = text; picker.appendChild(o);
          }
          if (events.length) { option('fixation', 'Fixations'); }
          sampleRuns.forEach(function (run, i) { option(String(i), run.label ? 'Samples · ' + run.label : 'Gaze samples'); });
          picker.addEventListener('change', function () {
            stop(); sampleIndex = -1; eventIndex = -1;
            stepRun = picker.value === 'fixation' ? null : sampleRuns[Number(picker.value)];
            labelSteps();
          });
          slot.appendChild(picker);
        }
      }
      if (sampleRuns.some(function (r) { return r.history !== 'current' && r.sample_times.length > 2000; })) {
        var preview = button('sampled', 'Sampled preview', function () {
          stop(); previewLimit = previewLimit ? 0 : 2000;
          preview.setAttribute('aria-pressed', String(!!previewLimit));
          preview.textContent = previewLimit ? 'Sampled preview on' : 'Sampled preview';
          if (exactTime === null) { seek(shown); }
          else { animate(frameAtTime(frameTemplate(), readings, exactTime, 'preview', previewLimit, selectedSample), leap); }
        });
        preview.setAttribute('aria-pressed', 'false');
        preview.title = 'Show up to 2,000 evenly spaced gaze samples per reading at a time. You can still step through every sample. The preview limit does not apply to exports.';
      }
      var range = document.createElement('input');
      range.type = 'range';
      range.min = '0';
      range.max = String(last);
      range.step = '1';
      range.setAttribute('aria-label', 'Replay time');
      range.setAttribute('aria-keyshortcuts', 'Space');
      range.title = 'Drag to pause and move through the replay. Arrow keys step one frame. Home and End jump to the start and finish. Space plays or pauses.';
      range.style.flex = '1 1 88px';
      range.style.minWidth = '80px';
      range.style.margin = '0 4px';
      // Grabbing the handle stops the clock; dragging it shows each frame.
      range.addEventListener('pointerdown', stop);
      range.addEventListener('input', function () {
        seek(parseInt(range.value, 10) || 0);
      });
      function togglePlayback() {
        if (raf === null) { play(); } else { stop(); }
      }
      slot.addEventListener('sps-toggle-replay', togglePlayback);
      range.addEventListener('keydown', function (e) {
        if (e.defaultPrevented || e.isComposing ||
            e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
        if (e.key === ' ') {
          e.preventDefault();
          if (!e.repeat) togglePlayback();
        } else if (['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown',
                    'Home', 'End', 'PageUp', 'PageDown'].includes(e.key)) {
          // Even at a limit, where the native slider emits no input event.
          stop();
        }
      });
      slot.appendChild(range);
      var readout = document.createElement('span');
      readout.setAttribute('aria-hidden', 'true');
      readout.style.colorScheme = pageScheme();
      readout.style.color = 'CanvasText';
      readout.style.background = 'Canvas';
      readout.style.borderRadius = '4px';
      readout.style.padding = '2px 4px';
      readout.style.whiteSpace = 'nowrap';
      readout.style.fontVariantNumeric = 'tabular-nums';
      function clockText(k, ms) {
        // The slider's tenths of a second cannot represent a word appearing
        // or disappearing between steps. Use the actual draw time throughout.
        if (wordEdges.length) {
          return prefix + (ms / 1000).toFixed(3) + ' / ' + (times[last] / 1000).toFixed(3) + ' s';
        }
        return prefix + ((steps[k] && steps[k].label) || '');
      }
      var widest = clockText(last, times[last]);
      readout.style.minWidth = widest.length + 'ch';
      readout.style.textAlign = 'right';
      slot.appendChild(readout);
      var detail = document.createElement('span');
      detail.setAttribute('role', 'status');
      detail.setAttribute('aria-live', 'polite');
      detail.style.position = 'absolute';
      detail.style.width = '1px';
      detail.style.height = '1px';
      detail.style.overflow = 'hidden';
      detail.style.clipPath = 'inset(50%)';
      slot.appendChild(detail);
      // Keep keyboard navigation in the same order as the wrapped rows.
      var zoom = slot.querySelector('[data-toolbar]');
      if (zoom) slot.appendChild(zoom);
      // Where the row is too narrow for it, the buttons drop their words for
      // their symbols before the row wraps: a second row would push the
      // figure down and shrink it, moving it on every switch between the
      // replay and the still figure. Their names stay their accessible names.
      // Only a label that starts with a symbol has one to fall back to; a
      // worded one (the sampled preview, which also rewrites its own label)
      // keeps its words.
      var named = [].slice.call(slot.querySelectorAll('button[data-name]'));
      named.forEach(function (b) {
        var full = b.textContent, glyph = full.split(' ')[0];
        if (glyph !== full && !/[A-Za-z]/.test(glyph)) {
          b.setAttribute('data-full', full);
          b.setAttribute('data-glyph', glyph);
          if (!b.getAttribute('aria-label')) b.setAttribute('aria-label', full);
        }
      });
      var rowWidth = -1;
      function fitRow() {
        var cs = getComputedStyle(slot);
        var width = slot.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
        if (width === rowWidth) return;
        rowWidth = width;
        named.forEach(function (b) {
          if (b.hasAttribute('data-full')) b.textContent = b.getAttribute('data-full');
        });
        if (slot.offsetHeight <= px + 1) return;
        named.forEach(function (b) {
          if (b.hasAttribute('data-glyph')) b.textContent = b.getAttribute('data-glyph');
        });
      }
      fitRow();
      if (window.ResizeObserver) new ResizeObserver(fitRow).observe(slot);
      function at(k, announcement) {
        var ms = exactTime === null ? times[k] : exactTime;
        var text = clockText(k, ms);
        // While playing, show a short index beside the time. Only deliberate
        // steps announce the full details through the live region.
        if (!announcement && wordEdges.length && readings.length === 1) {
          var run = readings[0];
          var i = frameAt(ms, run.times);
          if (run.times[i] <= ms && ms < run.times[i] + run.durations[i]) {
            text = 'Fixation ' + (run.ids[i] || (i + 1)) + ' · ' + text;
          }
        }
        range.value = String(k);
        range.setAttribute('aria-valuetext', text);
        readout.textContent = announcement || text;
        readout.title = readout.textContent;
        readout.style.overflow = 'hidden';
        readout.style.textOverflow = 'ellipsis';
        readout.style.maxWidth = announcement ? '50%' : '';
        detail.textContent = announcement || '';
      }
      at(shown);
      return {at: at};
    }
  }
})();
