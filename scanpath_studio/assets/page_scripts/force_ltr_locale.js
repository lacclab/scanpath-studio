/*
 * Every react-aria widget sees a left-to-right locale, whatever the browser's.
 *
 * The CSS `direction: ltr` rule in `styles.get_app_css` does not reach this:
 * Streamlit's own widgets (the trial-position slider among them) are built on
 * react-aria, whose `useLocale()` decides RTL straight from
 * `navigator.language`, never from the page's CSS `direction` or a
 * `dir="rtl"` attribute. Streamlit's shipped `Slider.*.js` flips its thumb's
 * percentage whenever that locale reads as RTL, so a Hebrew-locale browser
 * would draw the thumb at the mirrored position while the filled track (this
 * app's own CSS) stays physically left-to-right.
 *
 * This app has no RTL content of its own, so the page's `navigator` reports
 * en-US. The override is a property on the page's own `Navigator`, the object
 * React reads, so it holds for the page's lifetime. `languagechange` is the
 * event react-aria's locale cache listens for: Streamlit's chrome (top nav,
 * main menu) can have read and cached the real locale before this runs, and
 * the event makes every mounted consumer read it again.
 */
try {
    Object.defineProperty(navigator, "language", {
        get: function () { return "en-US"; },
        configurable: true,
    });
    Object.defineProperty(navigator, "languages", {
        get: function () { return ["en-US"]; },
        configurable: true,
    });
    window.dispatchEvent(new Event("languagechange"));
} catch (e) {
    /* A browser that refuses the redefinition leaves the page as it found it. */
}
