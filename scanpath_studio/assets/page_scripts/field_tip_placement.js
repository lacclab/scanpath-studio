/*
 * A field title's tooltip opens upward when it has no room below.
 *
 * The tooltip (`fields.row_label`, `.sps-fhelp::after` in `styles.py`) opens
 * below the title, and on a popover's last rows it would run past the
 * popover's bottom edge. That makes the popover scrollable while it shows;
 * where scrollbars take room the scrollbar narrows the rows, the title slides
 * out from under the pointer, the tooltip closes, the scrollbar goes, and
 * round again: the popover shakes for as long as the pointer rests there.
 * This marks a tooltip `sps-tip-up` when the box that clips it (the popover,
 * or the page) has no room for it below and more room above. A tooltip drawn
 * above the title can never make that box scrollable, since nothing scrolls
 * above its top.
 */
var GAP = 6;
function clipRect(el) {
    for (var box = el.parentElement; box && box !== document.body;
            box = box.parentElement) {
        if (getComputedStyle(box).overflowY !== "visible") {
            return box.getBoundingClientRect();
        }
    }
    return null;
}
function place(tip) {
    var view = document.documentElement.clientHeight;
    var clip = clipRect(tip);
    var top = Math.max(clip ? clip.top : 0, 0);
    var bottom = Math.min(clip ? clip.bottom : view, view);
    var r = tip.getBoundingClientRect();
    var height = parseFloat(getComputedStyle(tip, "::after").height);
    if (!(height > 0)) { height = 80; }
    var below = bottom - r.bottom;
    var above = r.top - top;
    tip.classList.toggle(
        "sps-tip-up", below < height + GAP && above > below
    );
}
function onEnter(ev) {
    var tip = ev.target instanceof Element
        && ev.target.closest(".sps-fhelp");
    if (tip) { place(tip); }
}
document.addEventListener("mouseover", onEnter, true);
document.addEventListener("focusin", onEnter, true);
