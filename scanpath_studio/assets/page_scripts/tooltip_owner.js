/*
 * A `help=` tooltip shows only while its own trigger is hovered or focused.
 *
 * Streamlit's tooltip keeps its panel open for as long as focus is inside the
 * trigger, and it can leave several panels in the page at once: some still
 * open, some stuck half-closed (`data-exiting`) with no owner at all. CSS
 * alone can only ask "is *some* trigger hovered?", so hovering any tooltip
 * button would bring every stale panel back. This marks a panel owned
 * (`data-sps-tooltip-owned`) while its own trigger, the element whose
 * `aria-describedby` names the panel's id, is `:hover` or holds
 * `:focus-visible`; `styles.get_app_css` hides every panel that is not, once
 * the `data-sps-tooltip-owners` flag on `<html>` says this is running. It
 * reads only the browser's own hover and focus state and never touches
 * React's, so it cannot fight the component.
 *
 * A panel is judged the moment it appears, synchronously in a
 * `MutationObserver`, which runs before the browser paints, so a stale one is
 * never shown for a frame; pointer and focus moves re-judge at most once a
 * frame. Where this cannot run, the CSS floor in `styles.get_app_css` still
 * hides every panel while no trigger is hovered or keyboard-focused.
 */
var OWNED = "data-sps-tooltip-owned";
var PANEL = '[data-testid="stTooltipContent"], '
    + '[data-testid="stTooltipErrorContent"]';
var pending = false;
function ownerIsActive(tip) {
    if (!tip.id) { return false; }
    var owner = document.querySelector(
        '[aria-describedby~="' + CSS.escape(tip.id) + '"]'
    );
    return !!owner && (
        owner.matches(":hover")
        || owner.matches(":focus-visible")
        || !!owner.querySelector(":focus-visible")
    );
}
function update() {
    pending = false;
    var tips = document.querySelectorAll('[role="tooltip"]');
    for (var i = 0; i < tips.length; i++) {
        var tip = tips[i];
        if (!tip.querySelector(PANEL)) { continue; }
        var owned = ownerIsActive(tip);
        if (owned !== tip.hasAttribute(OWNED)) {
            tip.toggleAttribute(OWNED, owned);
        }
    }
}
function schedule() {
    if (pending) { return; }
    pending = true;
    requestAnimationFrame(update);
}
["pointerover", "pointerout", "focusin", "focusout", "keydown"].forEach(
    function (type) { document.addEventListener(type, schedule, true); }
);
new MutationObserver(update).observe(document.body, {
    childList: true,
    subtree: true,
    attributes: true,
    attributeFilter: ["aria-describedby"],
});
update();
document.documentElement.setAttribute("data-sps-tooltip-owners", "");
