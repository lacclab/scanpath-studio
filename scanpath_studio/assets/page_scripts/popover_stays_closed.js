/*
 * A popover the reader closed stays closed.
 *
 * A popover that tells the server when it opens (`on_change`) also takes its
 * open state from the server's replies. The reply to its opening can arrive
 * after the reader has closed it again, on a slow connection or computer, and
 * Streamlit then opens it once more. So when a popover opens that the reader
 * last closed, this clicks it shut. The observer runs before the page paints,
 * so the popover never shows, and the click tells the server that it is closed.
 *
 * Only what the reader does counts, not that a popover closed: a late reply
 * can also close one that was closed and opened again, and the reply after it
 * opens it as asked. The listeners follow Streamlit's own rules: the trigger
 * toggles its popover, and Escape or a click outside every popover closes
 * those that are open, unless the click began with a press inside one, as a
 * slider let go outside does. What is remembered is the popover, since one with a
 * `help` tip is drawn with two triggers.
 *
 * The click that shuts one popover is outside every other, so the one the
 * reader went on to would close as well. Streamlit lets a click pass that began
 * with a press inside a popover, so a press on an open one comes first.
 *
 * Finding a setting is the one way the server itself opens a popover. The
 * finder takes the focus for every search, which forgets what was closed.
 */
var POPOVER = '[data-testid="stPopover"]';
var TRIGGER = POPOVER + " button[aria-expanded]";
var OVERLAY = '[data-st-overlay-root="true"]';
var FINDER = ".st-key-plot_setting_finder";
var closed = new WeakSet();
var shutting = false;
var pressedInside = false;
function near(target, selector) {
    return target instanceof Element ? target.closest(selector) : null;
}
function expanded(trigger) {
    return trigger.getAttribute("aria-expanded") === "true";
}
function closeOpen() {
    document.querySelectorAll(TRIGGER).forEach(function (trigger) {
        if (expanded(trigger)) { closed.add(trigger.closest(POPOVER)); }
    });
}
document.addEventListener("pointerdown", function (event) {
    // Not the press `shut` makes up.
    if (event.isTrusted) { pressedInside = !!near(event.target, OVERLAY); }
}, true);
document.addEventListener("click", function (event) {
    if (shutting) { return; }
    var trigger = near(event.target, TRIGGER);
    var inside = near(event.target, OVERLAY) || (pressedInside && !trigger);
    pressedInside = false;
    if (inside) { return; }
    closeOpen();
    if (trigger && !expanded(trigger)) {
        closed.delete(trigger.closest(POPOVER));
    }
}, true);
document.addEventListener("keydown", function (event) {
    // Escape in an open list inside a popover closes the list alone.
    var list = near(document.activeElement, OVERLAY + ' [aria-expanded="true"]');
    if (event.key === "Escape" && !list) { closeOpen(); }
}, true);
document.addEventListener("focusin", function (event) {
    if (near(event.target, FINDER)) { closed = new WeakSet(); }
}, true);
function shut(trigger) {
    var body = document.querySelector('[data-testid="stPopoverBody"]');
    if (body) {
        body.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true }));
    }
    shutting = true;
    try { trigger.click(); } finally { shutting = false; }
}
new MutationObserver(function (records) {
    var opened = new Set();
    records.forEach(function (record) {
        var trigger = record.target;
        if (trigger.matches(TRIGGER) && expanded(trigger)) {
            opened.add(trigger.closest(POPOVER));
        }
    });
    opened.forEach(function (popover) {
        if (closed.has(popover)) {
            shut(popover.querySelector("button[aria-expanded]"));
        }
    });
}).observe(document.body, {
    subtree: true, attributes: true, attributeFilter: ["aria-expanded"]
});
