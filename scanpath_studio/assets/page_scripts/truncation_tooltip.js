/*
 * Hover a cut-off dropdown label to read all of it.
 *
 * Streamlit's selectbox ends a label that does not fit with an ellipsis, in
 * the open list and in the closed box alike, and gives neither a `title`, so
 * "OneStop · Information seeking (repeated)" can only be told apart from
 * "OneStop · Information seeking" by picking it. Wrapping is not an option:
 * the list is virtualized, with fixed row heights (`styles.menu_width_css`).
 *
 * So this sets the native `title` tooltip on hover, and only when the label is
 * actually truncated, on every selectbox and multiselect option in the app:
 * a dropdown row, or the closed box's current value (a react-aria combobox
 * `<input>`, whose text is its `value`). It is one delegated `mouseover`
 * listener because the option rows are portalled and recycled by the
 * virtualizer, so there is nothing stable to bind to, but every hover bubbles
 * to the document. `title` is refreshed on every hover because the
 * virtualizer recycles a row element for a different option as the list
 * scrolls.
 */
const TARGET = '[role="option"], input[role="combobox"]';
const clipped = (el) =>
    [el, ...el.querySelectorAll("*")].some(
        (node) => node.scrollWidth > node.clientWidth + 1
    );
document.addEventListener("mouseover", (ev) => {
    const el = ev.target instanceof Element && ev.target.closest(TARGET);
    if (!el) return;
    const text = (el.value ?? el.innerText ?? "").trim();
    if (text && clipped(el)) el.title = text;
    else el.removeAttribute("title");
}, true);
