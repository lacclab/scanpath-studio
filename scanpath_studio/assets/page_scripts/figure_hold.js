/*
 * Keep the figure on screen while its next one loads.
 *
 * A new figure in the plot stage is a new document in the same iframe: the
 * browser drops the old one at once and the new one shows its skeleton until
 * plotly.js has loaded and drawn, about half a second. So a change of figure
 * (Heatmap, a palette, the next trial) would blink the figure out.
 *
 * When the frame's `srcdoc` changes, the old document is still there for the
 * length of the mutation callback: its styles and body are copied into a node
 * of this script's own, fixed over the frame and moved with it each frame,
 * until the new figure's first draw (`cfg.drawnEvent`) takes it down. Past
 * `cfg.delayMs`, as every card waits, a veil dims it, saying the figure is out
 * of date; a trial change's card dims it instead. It never writes into the
 * elements React draws, takes no pointer events and is inert. A frame that is
 * replaced rather than reloaded loses its document first, so it gets no hold.
 *
 * `__CFG__` is `loading.figure_hold_config()`.
 */
var cfg = __CFG__;
// The figure draws well before this; past it, it isn't coming.
var MAX_MS = 30000;
var holds = [];

// The node and its subtree, without scripts or frames: a replay's figure
// script runs to tens of MB, so it is never cloned to be thrown away.
function copyTree(node) {
  if (node.nodeType === 1 && (node.tagName === "SCRIPT" || node.tagName === "IFRAME")) {
    return null;
  }
  var copy = node.cloneNode(false);
  for (var child = node.firstChild; child; child = child.nextSibling) {
    var sub = copyTree(child);
    if (sub) { copy.appendChild(sub); }
  }
  return copy;
}

function copyOf(doc) {
  var css = "";
  for (var i = 0; i < doc.styleSheets.length; i++) {
    try {
      var rules = doc.styleSheets[i].cssRules;
      for (var j = 0; j < rules.length; j++) { css += rules[j].cssText + "\n"; }
    } catch (e) { /* a cross-origin sheet: its rules can't be read */ }
  }
  var body = copyTree(doc.body);
  // A canvas copies blank; draw the old one's pixels into it where they can be
  // read (a WebGL canvas usually can't, and stays blank).
  var from = doc.body.querySelectorAll("canvas");
  var to = body.querySelectorAll("canvas");
  for (var c = 0; c < from.length && c < to.length; c++) {
    try {
      to[c].width = from[c].width;
      to[c].height = from[c].height;
      to[c].getContext("2d").drawImage(from[c], 0, 0);
    } catch (e) { /* tainted or WebGL */ }
  }
  // A zoomed figure is a scrolled box: the copy shows the same part of it.
  var scrolled = [];
  var ided = doc.body.querySelectorAll("[id]");
  for (var k = 0; k < ided.length; k++) {
    if (ided[k].scrollTop || ided[k].scrollLeft) {
      scrolled.push([ided[k].id, ided[k].scrollTop, ided[k].scrollLeft]);
    }
  }
  return {
    css: css, body: body, scrolled: scrolled,
    background: getComputedStyle(doc.body).backgroundColor,
  };
}

function drop(hold) {
  if (hold.frame) { cancelAnimationFrame(hold.frame); }
  hold.node.remove();
  holds = holds.filter(function (h) { return h !== hold; });
}

function place(hold) {
  hold.frame = 0;
  var iframe = hold.iframe;
  if (!iframe.isConnected || performance.now() - hold.started > MAX_MS) {
    drop(hold);
    return;
  }
  var box = iframe.getBoundingClientRect();
  if (box.width <= 0 || box.height <= 0) {
    hold.node.style.display = "none";
  } else {
    hold.node.style.display = "";
    hold.node.style.left = box.left + "px";
    hold.node.style.top = box.top + "px";
    hold.node.style.width = box.width + "px";
    hold.node.style.height = box.height + "px";
  }
  hold.frame = requestAnimationFrame(function () { place(hold); });
}

function hold(iframe) {
  var doc;
  try { doc = iframe.contentDocument; } catch (e) { return; }
  if (!doc || !doc.body || !doc.querySelector(".main-svg")) { return; }
  var copy = copyOf(doc);
  holds.filter(function (h) { return h.iframe === iframe; }).forEach(drop);
  var node = document.createElement("div");
  node.className = "sps-figure-hold";
  // A picture of what was there: no Tab stop, nothing for a screen reader.
  node.inert = true;
  node.setAttribute("aria-hidden", "true");
  var root = node.attachShadow({ mode: "open" });
  var style = document.createElement("style");
  // The copy's `body` is a div here: it keeps the document's box and none of
  // the page's inherited font or colour. The node under it takes the page's
  // colour and the copy its body's, so the next figure's skeleton never shows
  // through. The veil dims it after the delay, in the page's own colour;
  // `--sps-hold-veil` (styles.py) is 0 while a trial change's card already
  // dims it.
  style.textContent = copy.css +
    "\n:host { background: var(--sps-page-bg, #fff); }" +
    "\n.sps-hold-page { all: initial; display: block; margin: 0;" +
    " overflow: hidden; height: 100%; }" +
    "\n.sps-hold-veil { position: absolute; inset: 0; opacity: 0;" +
    " background: color-mix(in srgb, var(--sps-page-bg, #fff)" +
    " calc(var(--sps-hold-veil, 55) * 1%), transparent);" +
    " animation: sps-hold-in 0.15s ease " + cfg.delayMs + "ms forwards; }" +
    "\n@keyframes sps-hold-in { to { opacity: 1; } }" +
    "\n@media (prefers-reduced-motion: reduce) {" +
    " .sps-hold-veil { animation-duration: 0.01s; } }";
  var page = document.createElement("div");
  page.className = "sps-hold-page";
  page.style.background = copy.background;
  while (copy.body.firstChild) { page.appendChild(copy.body.firstChild); }
  var veil = document.createElement("div");
  veil.className = "sps-hold-veil";
  root.appendChild(style);
  root.appendChild(page);
  root.appendChild(veil);
  (document.querySelector(".stApp") || document.body).appendChild(node);
  copy.scrolled.forEach(function (at) {
    var el = root.getElementById(at[0]);
    if (el) { el.scrollTop = at[1]; el.scrollLeft = at[2]; }
  });
  var h = { iframe: iframe, node: node, frame: 0, started: performance.now() };
  holds.push(h);
  place(h);
}

new MutationObserver(function (records) {
  for (var i = 0; i < records.length; i++) {
    var target = records[i].target;
    if (target.tagName === "IFRAME" && target.closest(cfg.stage)) { hold(target); }
  }
}).observe(document.body, {
  subtree: true, attributes: true, attributeFilter: ["srcdoc"],
});

window.addEventListener(cfg.drawnEvent, function (e) {
  holds.filter(function (h) { return h.iframe === e.detail; }).forEach(drop);
});
