/*
 * A color picked in a popover sticks when the popover is dismissed.
 *
 * Streamlit's color picker sends its value when its own small dialog closes:
 * on a click outside it, on Escape, or on a second click on its swatch. Every
 * rail color sits inside an `st.popover`, and a click on the page outside
 * that popover closes the popover on the same click, which unmounts the
 * picker before its own click handler runs: the swatch shows the new color
 * while the value is dropped without a rerun.
 *
 * So the press that starts any click outside an open picker (`pointerdown`,
 * which comes before both handlers' `click`) first clicks the picker's
 * swatch: the picker's own close-and-send path. A press inside the picker
 * (dragging in the color field, typing a hex value) is left alone, and so is
 * everything else: a picker that would have sent its value still sends it,
 * once. Capture on `window` runs before the popover's own capture listener on
 * `document`, so the picker sends before anything closes.
 */
// The open picker's swatch (the picker's own toggle button) and its dialog.
const OPEN_SWATCH = '.stColorPicker button[aria-expanded="true"]';
const PICKER_DIALOG =
    '[data-testid="stColorPickerPopover"], [role="dialog"][aria-label$="color picker"]';
window.addEventListener("pointerdown", (ev) => {
    const swatch = document.querySelector(OPEN_SWATCH);
    const target = ev.target;
    if (!swatch || !(target instanceof Node) || swatch.contains(target)) return;
    if (target instanceof Element && target.closest(PICKER_DIALOG)) return;
    swatch.click();
}, true);
