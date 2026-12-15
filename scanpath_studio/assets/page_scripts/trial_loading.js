/*
 * The browser half of a trial change's card.
 *
 * A trial change is a whole rerun the browser waits out with the old figure
 * on screen: the server's run, then the page's every update over the
 * connection, then the new figure's draw. A card drawn by the script
 * (`loading.card`) can only cover the first, so this one is drawn by the page
 * at the click and taken down by the new figure's first draw. Like every card
 * it shows nothing for `loading.DELAY_S`, so a quick step never flickers.
 *
 * It never writes into the elements React draws: the card is a node of its
 * own at the end of `.stApp` (for the theme's colours and fonts), fixed over
 * the figure's box and moved with it each frame while it shows. A change
 * Streamlit reruns for is said by its status widget; a click that starts no
 * rerun (the picker's current option, a slider let go where it was) takes the
 * card down unseen, and so does a run that ends without a new figure in the
 * stage.
 *
 * `__CFG__` is `loading.trial_loading_config()`: the card's markup, the
 * stage, the controls that change the trial and the delay.
 */
var cfg = __CFG__;
// A rerun shows Streamlit's status widget within a round trip, about 1 s on a
// slow mobile connection; a click with none by now started none.
var NO_RUN_MS = 3000;
// The figure draws just before its run ends; past this, it isn't coming.
var SETTLE_MS = 800;
var MAX_MS = 300000;
var node = null, started = 0, sawRun = false, idleSince = 0;
var timer = 0, frame = 0, pickerWasOpen = false, slid = null;
function stage() { return document.querySelector(cfg.stage); }
function running() {
  return !!document.querySelector('[data-testid="stStatusWidget"]');
}
function inside(el, keys) {
  for (var i = 0; i < keys.length; i++) {
    if (el.closest(".st-key-" + keys[i])) { return true; }
  }
  return false;
}
function pickerOpen() {
  for (var i = 0; i < cfg.pickers.length; i++) {
    if (document.querySelector(
      ".st-key-" + cfg.pickers[i] + ' [aria-expanded="true"]'
    )) { return true; }
  }
  return false;
}
function elapsed(s) {
  if (s < 10) { return s.toFixed(1) + " s"; }
  if (s < 60) { return Math.round(s) + " s"; }
  var m = Math.floor(Math.round(s) / 60), r = Math.round(s) % 60;
  return r ? m + " min " + r + " s" : m + " min";
}
// While the card is up, the page is marked so the trial's info row, still the
// old trial's until the run reaches it, dims with the figure (styles.py).
var root = document.documentElement;
function stop() {
  if (timer) { clearInterval(timer); timer = 0; }
  if (frame) { cancelAnimationFrame(frame); frame = 0; }
  if (node) { node.remove(); node = null; }
  root.removeAttribute("data-sps-trial-loading");
}
function place() {
  frame = 0;
  if (!node) { return; }
  var s = stage();
  if (!s || !node.isConnected) { stop(); return; }
  var box = (s.children[1] || s).getBoundingClientRect();
  var top = Math.max(box.top, 0);
  var bottom = Math.min(box.bottom, window.innerHeight);
  // A script card in the stage says it better; a hidden stage needs none.
  if (s.querySelector(".sps-reveal") || box.width <= 0 || bottom <= top) {
    node.style.display = "none";
  } else {
    node.style.display = "";
    node.style.left = box.left + "px";
    node.style.top = top + "px";
    node.style.width = box.width + "px";
    node.style.height = bottom - top + "px";
  }
  frame = requestAnimationFrame(place);
}
function tick() {
  if (!node) { return; }
  var now = performance.now(), waited = now - started;
  var time = node.querySelector(".sps-card-time");
  if (time) { time.textContent = elapsed(waited / 1000); }
  if (running()) {
    sawRun = true;
    idleSince = 0;
  } else if (sawRun) {
    idleSince = idleSince || now;
    if (now - idleSince >= SETTLE_MS) { stop(); }
  } else if (waited >= NO_RUN_MS) {
    stop();
  }
  if (waited >= MAX_MS) { stop(); }
}
function start() {
  if (!stage()) { return; }
  stop();
  started = performance.now();
  sawRun = false;
  idleSince = 0;
  node = document.createElement("div");
  node.className = "sps-trial-loading";
  node.style.animationDelay = cfg.delayMs + "ms";
  node.innerHTML = cfg.card;
  (document.querySelector(".stApp") || document.body).appendChild(node);
  root.style.setProperty("--sps-trial-delay", cfg.delayMs + "ms");
  root.setAttribute("data-sps-trial-loading", "");
  place();
  timer = setInterval(tick, 250);
}
function sliderValue() {
  var thumb = document.querySelector(cfg.sliderThumb);
  return thumb ? thumb.value : null;
}
function settleSlider() {
  if (slid === null) { return; }
  var before = slid;
  slid = null;
  setTimeout(function () {
    if (sliderValue() !== before) { start(); }
  }, 0);
}
document.addEventListener("pointerdown", function (e) {
  var t = e.target;
  if (!t || !t.closest) { return; }
  pickerWasOpen = pickerOpen();
  slid = t.closest(cfg.sliderSel) ? sliderValue() : null;
}, true);
document.addEventListener("click", function (e) {
  var t = e.target;
  if (!t || !t.closest) { return; }
  var button = t.closest("button");
  if (button && !button.disabled && inside(button, cfg.steps)) {
    start();
    return;
  }
  var option = t.closest('[role="option"]');
  if (option && pickerWasOpen
      && option.getAttribute("aria-selected") !== "true") {
    start();
  }
}, true);
document.addEventListener("pointerup", settleSlider, true);
document.addEventListener("keydown", function (e) {
  var t = e.target;
  if (!t || !t.closest) { return; }
  if (e.key === "Enter" && inside(t, cfg.pickers)
      && t.getAttribute("aria-expanded") === "true") {
    start();
  } else if (t.closest(cfg.sliderSel)) {
    slid = sliderValue();
  }
}, true);
document.addEventListener("keyup", settleSlider, true);
window.addEventListener(cfg.drawnEvent, function (e) {
  var s = stage();
  if (node && s && e.detail && s.contains(e.detail)) { stop(); }
});
