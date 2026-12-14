/*
 * What a screen reader announces.
 *
 * Streamlit sets a widget's `aria-label` to its label string as written, so a
 * switch labelled `:material/movie: Animate` would be announced with the
 * shortcode, and the ligature of every icon it draws (`restart_alt`,
 * `filter_alt`) read as part of the button or tab around it. This strips
 * shortcodes and `**` from every `aria-label`, names each file uploader's
 * button after its field, and hides icon glyphs from assistive technology,
 * unless the glyph is all that names its control. Labels are fixed at the
 * source where they can be (`fields.accessible_name`); this covers the
 * visible labels that keep an icon (toggles and checkboxes take no `icon=`)
 * and the glyphs Streamlit draws itself.
 */
var SHORTCODE = /:material\/[a-z0-9_]+:/g;
var GLYPH = '[data-testid="stIconMaterial"], span[role="img"][translate="no"]';
var NAMED = 'button, a, [role="tab"], [role="button"], label, [role="option"]';
var pending = false;
function clean(value) {
    return value.replace(SHORTCODE, " ").replace(/\*\*/g, "")
        .replace(/\s+/g, " ").trim();
}
function textWithout(el) {
    var copy = el.cloneNode(true);
    copy.querySelectorAll(GLYPH).forEach(function (g) { g.remove(); });
    return (copy.textContent || "").trim();
}
function update() {
    pending = false;
    document.querySelectorAll('[aria-label*=":material/"], [aria-label*="**"]')
        .forEach(function (el) {
            var value = el.getAttribute("aria-label");
            var fixed = clean(value);
            if (fixed !== value) { el.setAttribute("aria-label", fixed); }
        });
    document.querySelectorAll('[data-testid="stFileUploader"]').forEach(function (widget) {
        var label = widget.querySelector('label');
        if (!label) { return; }
        var field = clean(label.textContent).trim()
            .replace(/ table(?:\(s\))?(?: \(optional\))?$/i, "");
        if (!field) { return; }
        var name = "Upload " + field.charAt(0).toLowerCase() + field.slice(1);
        widget.querySelectorAll('[data-testid="stFileUploaderDropzone"] button:not([data-testid="stFileChip"] button), input[type="file"]')
            .forEach(function (control) {
                if (control.getAttribute("aria-label") !== name) {
                    control.setAttribute("aria-label", name);
                }
            });
    });
    document.querySelectorAll(GLYPH).forEach(function (g) {
        if (g.getAttribute("aria-hidden") === "true") { return; }
        var owner = g.closest(NAMED);
        if (owner && !owner.getAttribute("aria-label")
                && !textWithout(owner)) { return; }
        g.setAttribute("aria-hidden", "true");
    });
}
function schedule() {
    if (pending) { return; }
    pending = true;
    requestAnimationFrame(update);
}
new MutationObserver(schedule).observe(document.body, {
    childList: true,
    subtree: true,
    attributes: true,
    attributeFilter: ["aria-label"],
});
update();
