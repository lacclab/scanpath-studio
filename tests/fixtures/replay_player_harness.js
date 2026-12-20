// Drive `plots.animation_player_post_script` against a fake Plotly on a
// simulated 60 Hz display, so tests/test_replay_player.py can check *when* each
// replay frame reaches the screen without a browser.
//
//   node replay_player_harness.js config.json
//
// config = {script, meta, frames, steps}: `script` is the post_script with its
// `{plot_id}` placeholder still in, `meta` is the figure's `layout.meta`, `frames`
// its frame count, and `steps` a list of [op, arg] run in order. A page's
// layout (`plots.replay_page`) also passes `updatemenus` and `sliders`, and
// `slot: true` gives the page a `gd-transport` element for the toolbar.
// `parent` is the page around the replay's frame: absent for a page of its own,
// `{scheme}` for an app whose `.stApp` has that computed `color-scheme`, or
// `"cross-origin"` for a parent document the frame may not read.
//   ["run_until", ms]   advance the clock, firing display ticks and timers
//   ["click", name]     press the play / pause / restart button
//   ["slider", k]       drag the time slider to frame k
//   ["hide"] ["show"]   the tab goes to the background / comes back
//   ["detach"]          the plot leaves the page (the docs' instant navigation)
//   ["toolbar", name]   press the player's own toolbar button
//   ["seek", k]         grab the toolbar's time slider and drag it to frame k
//   ["key", props]      send a keydown event to the focused replay slider
//   ["seek_burst", ks]  send the toolbar's time slider one input event per frame
//                       in ks, all from one script, as a page script can
//   ["fail_next", how]  the next Plotly.animate rejects: "missing" without a
//                       reason (a frame Plotly cannot find), "error" with one
//   ["animate", k]      another script on the page animates the plot to frame k
// `queue: true` makes Plotly.animate settle on the next display tick, and a
// newer call reject every unsettled one without a reason and then emit
// plotly_animationinterrupted, as Plotly's 'immediate' mode does.
// Prints {shown, relayouts, native, unhandled, listeners, toolbar} as JSON:
// every frame put on screen with the time it happened, every Plotly.relayout,
// every button whose own Plotly command ran, every unhandled promise rejection,
// how many visibilitychange listeners remain, and the toolbar the player drew
// (null without one).
"use strict";

const fs = require("fs");

const config = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const TICK_MS = 1000 / 60;

let now = 0;
let rafSeq = 0;
let rafs = new Map();
let timers = [];
const listeners = {};
const visibilityListeners = [];
const log = { shown: [], relayouts: [], native: [], unhandled: [] };
process.on("unhandledRejection", (reason) => log.unhandled.push(String(reason)));
let unsettled = [];
let failNext = null;

// Just enough of an element for the toolbar the player builds.
class FakeElement {
  constructor(tag) {
    this.tagName = tag;
    this.style = {};
    this.attributes = {};
    this.children = [];
    this.listeners = {};
    this.textContent = "";
    this.value = "";
  }
  setAttribute(key, value) {
    this.attributes[key] = String(value);
  }
  getAttribute(key) {
    return key in this.attributes ? this.attributes[key] : null;
  }
  hasAttribute(key) {
    return key in this.attributes;
  }
  querySelector(selector) {
    if (selector !== "[data-toolbar]") throw new Error(`unknown selector ${selector}`);
    return this.children.find((child) => "data-toolbar" in child.attributes) || null;
  }
  querySelectorAll(selector) {
    if (selector !== "button[data-name]") throw new Error(`unknown selector ${selector}`);
    return this.children.filter((c) => c.tagName === "button" && "data-name" in c.attributes);
  }
  // A row `config.slot_width` px wide: its buttons' labels (10px a character)
  // either fit on one row or wrap to a second, far taller.
  get clientWidth() {
    return config.slot_width || 100000;
  }
  get offsetHeight() {
    const chars = this.children.reduce((n, c) => n + (c.tagName === "button" ? c.textContent.length : 0), 0);
    return chars * 10 > this.clientWidth ? 1000 : 0;
  }
  appendChild(child) {
    // Appending an existing child moves it to the end, as in the browser.
    const index = this.children.indexOf(child);
    if (index !== -1) this.children.splice(index, 1);
    this.children.push(child);
    return child;
  }
  addEventListener(event, fn) {
    (this.listeners[event] = this.listeners[event] || []).push(fn);
  }
  dispatch(event, props = {}) {
    (this.listeners[event] || []).forEach((fn) => fn({
      type: event, preventDefault() { this.defaultPrevented = true; }, ...props,
    }));
  }
}
const slot = config.slot ? new FakeElement("div") : null;
if (slot) {
  const zoom = new FakeElement("div");
  zoom.setAttribute("data-toolbar", "");
  slot.appendChild(zoom);
}
const inserted = [];

// Named like the figure's own buttons (`plots._animation_play_buttons`).
const menus = config.updatemenus || [
  { buttons: ["play", "pause", "restart"].map((name) => ({ name })) },
];
const buttons = menus[0].buttons.map((b) => ({ ...b, execute: true }));
const gd = {
  id: "gd",
  style: { width: "960px" },
  parentNode: {
    insertBefore(element) {
      inserted.push(element);
    },
  },
  isConnected: true,
  layout: {
    meta: config.meta,
    updatemenus: [{ ...menus[0], buttons }],
    sliders: config.sliders || [],
  },
  _transitionData: {
    _frames: Array.from({ length: config.frames }, (_, k) => ({ name: String(k) })),
  },
  _spsTerminal: config.terminal,
  on(event, fn) {
    (listeners[event] = listeners[event] || []).push(fn);
  },
};

function emit(event, data) {
  (listeners[event] || []).forEach((fn) => fn(data));
}

global.window = {};
if (config.reduceMotion) {
  // The page's `prefers-reduced-motion: reduce`, the one query the player asks.
  global.window.matchMedia = (query) => ({
    matches: query === "(prefers-reduced-motion: reduce)",
  });
}
if (config.parent === "cross-origin") {
  Object.defineProperty(global.window, "parent", {
    get() {
      return {
        get document() {
          throw new Error("SecurityError: cross-origin frame");
        },
      };
    },
  });
} else if (config.parent) {
  const app = { className: "stApp" };
  global.window.parent = {
    document: { querySelector: (sel) => (sel === ".stApp" ? app : null) },
    getComputedStyle: (el) => ({ colorScheme: el === app ? config.parent.scheme : "" }),
  };
} else {
  global.window.parent = global.window;
}
global.getComputedStyle = () => ({ paddingLeft: "0px", paddingRight: "0px" });
global.performance = { now: () => now };
global.requestAnimationFrame = (cb) => {
  rafs.set(++rafSeq, cb);
  return rafSeq;
};
global.cancelAnimationFrame = (id) => {
  rafs.delete(id);
};
global.setTimeout = (cb, ms) => {
  timers.push({ at: now + (ms || 0), cb });
};
global.document = {
  hidden: false,
  getElementById: (id) => (id === "gd" ? gd : id === "gd-transport" ? slot : null),
  createElement: (tag) => new FakeElement(tag),
  addEventListener: (event, fn) => {
    if (event === "visibilitychange") visibilityListeners.push(fn);
  },
  removeEventListener: (event, fn) => {
    const at = visibilityListeners.indexOf(fn);
    if (event === "visibilitychange" && at >= 0) visibilityListeners.splice(at, 1);
  },
};
global.Plotly = {
  // Real Plotly draws the frame and then emits `plotly_animatingframe`.
  animate(target, names) {
    const name = String(names.name ?? names[0]);
    if (config.terminal) {
      const slot = config.meta.scanpath_fixation_steps[0].word_slot;
      (log.words ||= []).push([now, names.data[slot].x[0]]);
    }
    if (failNext) {
      const how = failNext;
      failNext = null;
      return how === "error" ? Promise.reject(new Error("draw failed")) : Promise.reject();
    }
    if (config.queue && unsettled.length) {
      unsettled.splice(0).forEach((draw) => draw.reject());
      emit("plotly_animationinterrupted", []);
    }
    log.shown.push([name, now]);
    emit("plotly_animatingframe", { name });
    if (!config.queue) return Promise.resolve();
    return new Promise((resolve, reject) => unsettled.push({ resolve, reject }));
  },
  relayout(target, edit) {
    log.relayouts.push(edit);
    for (const [path, value] of Object.entries(edit)) {
      const m = /^updatemenus\[(\d+)\]\.buttons\[(\d+)\]\.(\w+)$/.exec(path);
      if (m) target.layout.updatemenus[+m[1]].buttons[+m[2]][m[3]] = value;
    }
    return Promise.resolve();
  },
};

const flush = () => new Promise((resolve) => setImmediate(resolve));

async function runUntil(until) {
  for (;;) {
    const nextTick = (Math.floor(now / TICK_MS + 1e-9) + 1) * TICK_MS;
    const nextTimer = timers.reduce((t, x) => Math.min(t, x.at), Infinity);
    const next = Math.min(nextTick, nextTimer);
    if (next > until) {
      now = until;
      return;
    }
    now = next;
    if (next === nextTimer) {
      const due = timers.filter((x) => x.at <= now);
      timers = timers.filter((x) => x.at > now);
      due.forEach((x) => x.cb());
    } else {
      // A display tick runs every callback queued before it, like a browser.
      const due = rafs;
      rafs = new Map();
      unsettled.splice(0).forEach((draw) => draw.resolve());
      due.forEach((cb) => cb(now));
    }
    await flush();
  }
}

function click(name) {
  const button = buttons.find((b) => b.name === name);
  // Plotly runs the button's own command unless `execute` is false, then emits.
  if (button.execute !== false) {
    log.native.push(name);
    if (name === "restart") Plotly.animate(gd, ["0"]);
  }
  emit("plotly_buttonclicked", { button, menu: { buttons } });
}

function slider(k) {
  emit("plotly_sliderstart", {});
  emit("plotly_sliderchange", { interaction: true });
  Plotly.animate(gd, [String(k)]); // the slider step's own command
}

function toolbarEl() {
  return slot || inserted[0];
}

function toolbarButton(name) {
  const button = toolbarEl().children.find((c) => c.attributes["data-name"] === name);
  button.dispatch("click");
}

function seek(k) {
  const range = toolbarEl().children.find((c) => c.type === "range");
  range.dispatch("pointerdown");
  range.value = String(k);
  range.dispatch("input");
}

function seekBurst(ks) {
  const range = toolbarEl().children.find((c) => c.type === "range");
  for (const k of ks) {
    range.value = String(k);
    range.dispatch("input");
  }
}

function setHidden(hidden) {
  document.hidden = hidden;
  visibilityListeners.slice().forEach((fn) => fn());
}

(async () => {
  // plotly.py wraps a post_script in `.then(function(){ ... })`.
  new Function(config.script.split("{plot_id}").join("gd"))();
  await flush();
  for (const [op, arg] of config.steps) {
    if (op === "run_until") await runUntil(arg);
    else if (op === "click") click(arg);
    else if (op === "slider") slider(arg);
    else if (op === "hide") setHidden(true);
    else if (op === "show") setHidden(false);
    else if (op === "detach") gd.isConnected = false;
    else if (op === "toolbar") toolbarButton(arg);
    else if (op === "seek") seek(arg);
    else if (op === "seek_burst") seekBurst(arg);
    else if (op === "fail_next") failNext = arg;
    else if (op === "animate") Plotly.animate(gd, [String(arg)]).catch(() => {});
    else if (op === "key") toolbarEl().children.find((c) => c.type === "range").dispatch("keydown", arg);
    else throw new Error(`unknown step ${op}`);
    await flush();
  }
  log.listeners = visibilityListeners.length;
  const bar = toolbarEl();
  log.toolbar = bar
    ? {
        in_slot: bar === slot,
        inserted: inserted.length,
        attributes: bar.attributes,
        height: bar.style.height,
        minHeight: bar.style.minHeight,
        wrap: bar.style.flexWrap,
        zoomLast: bar.children.at(-1) === bar.querySelector("[data-toolbar]"),
        width: bar.style.width,
        font: bar.style.fontFamily,
        buttons: bar.children.filter((c) => c.tagName === "button").map((c) => c.textContent),
        names: bar.children
          .filter((c) => c.tagName === "button")
          .map((c) => c.attributes["aria-label"] || c.textContent),
        range: (({ min, max, value, attributes }) => ({ min, max, value, attributes }))(
          bar.children.find((c) => c.type === "range"),
        ),
        readout: bar.children.find((c) => c.attributes["aria-hidden"] === "true").textContent,
        readout_style: bar.children.find((c) => c.attributes["aria-hidden"] === "true").style,
      }
    : null;
  process.stdout.write(JSON.stringify(log));
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
