/*
 * A click on an embedded iframe closes an open popover.
 *
 * Streamlit dismisses a popover on a `click` on the page's document, and a
 * click inside an iframe (the scanpath plot above all, which spans the whole
 * main column) lands in that iframe's document instead. What the page does
 * see is its window losing focus to the frame, so on `blur` with an
 * `<iframe>` now active, and not one inside a popover, this clicks every
 * expanded popover trigger, which toggles it shut.
 */
window.addEventListener("blur", function () {
    setTimeout(function () {
        var active = document.activeElement;
        if (!active || active.tagName !== "IFRAME") { return; }
        if (active.closest('[data-st-overlay-root="true"]')) { return; }
        document.querySelectorAll(
            '[data-testid="stPopover"] button[aria-expanded="true"]'
        ).forEach(function (trigger) { trigger.click(); });
    }, 0);
});
