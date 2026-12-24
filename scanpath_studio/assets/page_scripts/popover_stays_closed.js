/*
 * A popover closed in the browser stays closed.
 *
 * A popover that tells the server when it opens (`on_change`) also takes its
 * open state from the server's replies. The reply to its opening can arrive
 * after the reader has closed it again, on a slow connection or computer, and
 * Streamlit then opens it once more. So when a popover that was closed here
 * opens without its trigger having been clicked, this clicks it shut. The
 * observer runs before the page paints, so the popover never shows, and the
 * click tells the server that it is closed.
 *
 * An open popover closes on a click outside it, and this one is outside every
 * other popover: the one the reader went on to would close as well. Streamlit
 * lets a click pass that began with a press inside a popover, so a press on an
 * open one comes first.
 *
 * The popover is what is remembered, not its trigger: one with a `help` tip is
 * drawn with two triggers, and a click reaches only one of them.
 *
 * Finding a setting is the one way the server itself opens a popover. The
 * finder takes the focus for every search, which forgets what was closed.
 */
var POPOVER = '[data-testid="stPopover"]';
var TRIGGER = POPOVER + " button[aria-expanded]";
var FINDER = ".st-key-plot_setting_finder";
var closed = new WeakSet();
function near(target, selector) {
    return target instanceof Element ? target.closest(selector) : null;
}
document.addEventListener("click", function (event) {
    var trigger = near(event.target, TRIGGER);
    if (trigger) { closed.delete(trigger.closest(POPOVER)); }
}, true);
document.addEventListener("focusin", function (event) {
    if (near(event.target, FINDER)) { closed = new WeakSet(); }
}, true);
function shut(trigger) {
    var body = document.querySelector('[data-testid="stPopoverBody"]');
    if (body) {
        body.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true }));
    }
    trigger.click();
}
new MutationObserver(function (records) {
    records.forEach(function (record) {
        var trigger = record.target;
        if (!trigger.matches(TRIGGER)) { return; }
        var popover = trigger.closest(POPOVER);
        if (trigger.getAttribute("aria-expanded") !== "true") {
            closed.add(popover);
        } else if (closed.has(popover)) {
            shut(trigger);
        }
    });
}).observe(document.body, {
    subtree: true, attributes: true, attributeFilter: ["aria-expanded"]
});
