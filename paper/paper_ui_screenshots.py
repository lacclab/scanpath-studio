"""Manuscript screenshots of the running application.

The screenshot driver opens the running app in headless Chromium and saves
the interface as a reader sees it.

Run the app first on the port the driver uses::

    uv run streamlit run streamlit_app.py --server.address 127.0.0.1 --server.port 8599

then, from the same directory::

    PAPER_FIGURES_DIR=../overleaf/figures \
        uv run --with playwright python paper/paper_ui_screenshots.py

Playwright is not a package dependency — it is pulled in for the run above.
Its Chromium build comes from ``playwright install chromium``; set
``PAPER_CHROME`` to point at another Chrome/Chromium binary instead.

Captured in the app's **light** theme at a 2x device scale factor, with
Streamlit's local-dev toolbar hidden, so the images stand up to print.

Every figure is taken from the sample data.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from playwright.sync_api import Frame, Locator, Page, sync_playwright

URL = os.environ.get("PAPER_APP_URL", "http://localhost:8599")
OUT = Path(os.environ.get("PAPER_FIGURES_DIR", Path(__file__).parent / "figures"))
CHROME = os.environ.get("PAPER_CHROME")

#: Wide enough that the scanpath renders at true scale rather than fitted down.
VIEWPORT = {"width": 1680, "height": 1050}

#: A chart's labels keep their size as the window narrows, so a chart captured
#: in a narrower window is a panel whose labels can be read in print.
CHART_VIEWPORT = {"width": 1000, "height": 1050}

#: The Deploy button and the ⋮ menu are local-dev chrome; they have no place in
#: a manuscript figure.
HIDE_CSS = """
[data-testid="stAppDeployButton"],
[data-testid="stMainMenu"],
[data-testid="stToolbarActions"],
header [data-testid="stActionButtonIcon"] { display: none !important; }
"""

#: Trailing whitespace to keep when a capture is trimmed, in device pixels.
TRIM_PAD = 48

#: Numbered callouts for the annotated Scanpath View, in reading order:
#: (selector, which visible match). Each is a keyed container of the Scanpath
#: View, four of them the in-app tour's own spotlight targets. A badge sits on
#: its region's top-right corner, where the app leaves space, and stays inside
#: the page.
REGION_CALLOUTS = (
    ('[data-testid="stTopNavLinkContainer"]', "last"),  # the views and dialogs
    (".st-key-tour_grp_ui_mode", "first"),  # the Essentials | Full switch
    (".st-key-tour_grp_trial_picker", "first"),  # dataset and trial pickers
    (".st-key-tour_grp_chips", "first"),  # the trial's summary chips
    (".st-key-tour_grp_plot", "first"),  # the figure
    (".st-key-scanpath_rail", "first"),  # the plot controls
    (".st-key-tour_grp_subtabs", "first"),  # the subtabs
)

CALLOUT_JS = """(callouts) => {
  // The screenshot starts at the top, even when Reset scrolled down the rail.
  document.querySelectorAll('*').forEach(el => { if (el.scrollTop) el.scrollTop = 0; });
  document.querySelectorAll('.region-callout').forEach(el => el.remove());
  callouts.forEach(([selector, which], i) => {
    const shown = [...document.querySelectorAll(selector)]
      .filter(el => el.getBoundingClientRect().width > 0);
    const target = which === 'last' ? shown[shown.length - 1] : shown[0];
    if (!target) throw new Error(`no visible ${selector}`);
    const box = target.getBoundingClientRect();
    const badge = document.createElement('div');
    badge.className = 'region-callout';
    badge.textContent = String(i + 1);
    badge.style.cssText = [
      'position:absolute', 'z-index:2147483647', 'width:26px', 'height:26px',
      'border-radius:50%', 'background:#d55e00', 'color:#fff',
      'font:700 14px/26px system-ui,sans-serif', 'text-align:center',
      'box-shadow:0 0 0 3px #fff,0 2px 6px rgba(0,0,0,.35)',
      `left:${Math.min(box.right, innerWidth - 16) + window.scrollX - 14}px`,
      `top:${Math.max(box.top, 16) + window.scrollY - 14}px`,
    ].join(';');
    document.body.appendChild(badge);
  });
}"""


# --- browser plumbing --------------------------------------------------------


def settle(page: Page, quiet: float = 1.5, timeout: float = 120) -> None:
    """Block until Streamlit has stopped rerunning for ``quiet`` seconds."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not page.locator('[data-testid="stStatusWidget"]').count():
            page.wait_for_timeout(int(quiet * 1000))
            if not page.locator('[data-testid="stStatusWidget"]').count():
                return
        page.wait_for_timeout(250)
    print("  ! the app never went idle", flush=True)


def visible(locator: Locator) -> list[Locator]:
    return [el for el in locator.all() if el.is_visible()]


def trim(path: Path) -> None:
    """Crop the dead uniform margin off the bottom and right of a capture."""
    try:
        from PIL import Image
    except ImportError:  # optional — the untrimmed capture is still usable
        return
    im = Image.open(path).convert("RGB")
    w, h = im.size
    px = im.load()
    bg = px[w - 4, h - 4]
    bottom = h
    while bottom > 1 and all(px[x, bottom - 1] == bg for x in range(0, w, 4)):
        bottom -= 1
    bottom = min(h, bottom + TRIM_PAD)
    right = w
    while right > 1 and all(px[right - 1, y] == bg for y in range(0, bottom, 4)):
        right -= 1
    right = min(w, right + TRIM_PAD)
    if (right, bottom) != (w, h):
        im.crop((0, 0, right, bottom)).save(path)


def crop_to_content(path: Path, pad: int = TRIM_PAD, *, framed: bool = True) -> None:
    """Crop a plot capture to what it draws: the text, fixations and legend.

    The plot's frame and the empty canvas around the passage are dropped, so
    a panel in a multi-panel figure spends its width on the reading. A chart
    has grid lines where a screen view has a frame, so it passes
    ``framed=False`` and keeps every line it draws.
    """
    try:
        import numpy as np
        from PIL import Image
    except ImportError:  # optional — the uncropped capture is still usable
        return
    pixels = np.asarray(Image.open(path).convert("RGB")).copy()
    ink = pixels.min(axis=2) < 243
    # The plot's frame is a line spanning nearly the whole capture: paint any
    # such row or column out, so it is neither content nor left in the margin.
    if framed:
        frame_cols, frame_rows = ink.mean(axis=0) > 0.6, ink.mean(axis=1) > 0.6
        pixels[:, frame_cols] = 255
        pixels[frame_rows, :] = 255
        ink[:, frame_cols] = False
        ink[frame_rows, :] = False
    im = Image.fromarray(pixels)
    rows, cols = np.flatnonzero(ink.any(axis=1)), np.flatnonzero(ink.any(axis=0))
    if not len(rows) or not len(cols):
        return
    h, w = ink.shape
    im.crop(
        (
            max(0, cols[0] - pad),
            max(0, rows[0] - pad),
            min(w, cols[-1] + 1 + pad),
            min(h, rows[-1] + 1 + pad),
        )
    ).save(path)


def shot(
    page: Page,
    name: str,
    locator: Locator | None = None,
    **kw: Any,  # noqa: ANN401 — Playwright's screenshot options, passed through
) -> None:
    # Tidy the page before every capture. A click Playwright had to scroll into
    # view leaves the page — or the control rail, which has a scroll area of its
    # own — part-way down; the control it pressed keeps focus, and Streamlit
    # renders that control's help tooltip while it has focus or the pointer.
    page.mouse.move(2, 2)
    page.evaluate("""() => {
      if (document.activeElement) document.activeElement.blur();
      window.scrollTo(0, 0);
      document.querySelectorAll('*').forEach(el => { if (el.scrollTop) el.scrollTop = 0; });
      document.querySelectorAll('[data-testid="stTooltipContent"], [role="tooltip"]')
        .forEach(el => {
          const host = el.closest('[data-baseweb="popover"]') || el;
          host.style.display = 'none';
        });
    }""")
    page.wait_for_timeout(500)
    path = OUT / f"{name}.png"
    (locator or page).screenshot(path=str(path), **kw)
    if kw.get("full_page"):
        # A full-page capture remounts the component iframes; let the app come
        # back before anything goes looking for the plot again.
        settle(page, quiet=2.0)
    trim(path)
    print(f"  {path.name} ({path.stat().st_size // 1024} KB)", flush=True)


def shot_block(page: Page, name: str, locator: Locator, max_h: int = 1000) -> None:
    """Capture one panel: no sticky header over it, no dead tail below it."""
    page.locator('[data-testid="stHeader"]').evaluate_all(
        "els => els.forEach(e => (e.style.visibility = 'hidden'))"
    )
    locator.evaluate(
        "(el, h) => { el.dataset.shotStyle = el.style.cssText;"
        " el.style.maxHeight = h + 'px'; el.style.overflow = 'hidden'; }",
        max_h,
    )
    page.wait_for_timeout(400)
    shot(page, name, locator=locator)
    locator.evaluate("el => { el.style.cssText = el.dataset.shotStyle || ''; }")
    page.locator('[data-testid="stHeader"]').evaluate_all(
        "els => els.forEach(e => (e.style.visibility = ''))"
    )


def close_tour(page: Page) -> None:
    """Dismiss the spotlight tour card — the welcome one or the wizard's."""
    for _ in range(3):
        btns = visible(page.locator(".st-key-tour_sp_close button")) or visible(
            page.locator('.st-key-tour_card button:has-text("Skip")')
        )
        if not btns:
            return
        btns[0].click()
        settle(page)


def plot_frame(page: Page, key: str) -> Frame:
    """The srcdoc iframe holding the true-scale plot rendered under ``key``."""
    for _ in range(80):
        for frame in page.frames:
            try:
                if frame.locator(f"#truescale-{key}").count():
                    return frame
            except Exception:
                pass
        page.wait_for_timeout(500)
    raise RuntimeError(f"no plot frame for #truescale-{key} — is a trial selected?")


def shot_plot(page: Page, name: str, key: str, *, framed: bool = True) -> None:
    """Capture the figure alone, without the surrounding application."""
    frame = plot_frame(page, key)
    el = frame.locator(f"#truescale-{key}")
    el.wait_for(state="visible")
    page.wait_for_timeout(1500)  # let Plotly finish drawing
    # The zoom toolbar is an interaction affordance, not part of the figure.
    frame.locator(f"#zoombar-{key}").evaluate_all(
        "els => els.forEach(e => (e.style.visibility = 'hidden'))"
    )
    shot(page, name, locator=el)
    crop_to_content(OUT / f"{name}.png", framed=framed)


def nav(page: Page, label: str) -> None:
    page.locator(f'[data-testid="stTopNavLink"]:has-text("{label}")').first.click()
    settle(page, quiet=2.0)
    close_tour(page)


def number_regions(page: Page) -> None:
    """Put a numbered badge on each region of the Scanpath View."""
    page.evaluate(CALLOUT_JS, [list(c) for c in REGION_CALLOUTS])
    page.wait_for_timeout(300)


def clear_region_numbers(page: Page) -> None:
    page.evaluate(
        "() => document.querySelectorAll('.region-callout').forEach(el => el.remove())"
    )


def filter_trials(page: Page, field: str, drop: str) -> None:
    """Narrow the trial list in the Filter trials menu by removing ``drop``
    from the values selected for ``field``."""
    page.locator(".st-key-iconpop_filter_trials button").first.click()
    settle(page)
    menu = page.locator('[data-testid="stPopoverBody"]').last
    values = menu.locator(f'[class*="st-key-_filter_{field}_"]')
    values.get_by_role("button", name=f"Remove {drop}").click()
    settle(page, quiet=2.0)
    page.keyboard.press("Escape")
    settle(page)


def clear_trial_filters(page: Page) -> None:
    page.locator(".st-key-iconpop_filter_trials button").first.click()
    settle(page)
    page.locator(".st-key-clear_all_filters_panel button").first.click()
    settle(page, quiet=2.0)
    page.keyboard.press("Escape")
    settle(page)


def toggle(page: Page, container_key: str) -> None:
    page.locator(f".st-key-{container_key} label").first.click()
    settle(page, quiet=2.0)


def deep_link(page: Page, params: dict) -> None:
    """Open a view through the app's own URL contract (``url_state``).

    Every layer a figure depends on is named explicitly: the app restores the
    previous session's plot settings on load, so anything left unsaid is
    inherited from whatever ran last rather than from the defaults. The page
    opens in Full mode unless ``params`` names another ``ui``.
    """
    page.goto(
        f"{URL}/?{urlencode({'ui': 'full', **params})}",
        wait_until="domcontentloaded",
    )
    settle(page, quiet=2.5)
    close_tour(page)
    if not page.locator(
        '[data-testid="stTopNavLink"][aria-current]:has-text("Scanpath")'
    ).count():
        nav(page, "Scanpath")
    settle(page, quiet=2.0)


def reset_viz(page: Page) -> None:
    """Press ♻️ Reset at the foot of the rail, so a run never inherits the last one's view.

    The fixation-index window in particular is not named in this script's
    links, so a window left behind by an earlier run would silently subset
    every figure.
    """
    btns = visible(page.locator(".st-key-reset_viz_settings_btn button"))
    if not btns:
        print("  ! no reset button", flush=True)
        return
    btns[0].click()
    # The button opens a confirmation dialog. On a slow dataset the app may
    # not go idle before the dialog draws, so wait for the dialog itself
    # rather than for a quiet spell, and for it to close after confirming.
    confirm = page.get_by_role("button", name="Reset it")
    confirm.wait_for(state="visible", timeout=180_000)
    confirm.click()
    confirm.wait_for(state="hidden", timeout=180_000)
    settle(page, quiet=2.5)


def set_fix_window(page: Page, lo: int, hi: int) -> None:
    """Set the reading's fixation window using the two exact index fields."""
    editor = page.locator(".st-key-plot_editor_tabs")
    editor.get_by_role("tab", name="Layers", exact=True).click()
    editor.get_by_role("button", name="Filters & highlights").click()
    menu = page.locator('[data-testid="stPopoverBody"]')
    lower = menu.get_by_role("spinbutton", name="Fixation index range (min)")
    upper = menu.get_by_role("spinbutton", name="Fixation index range (max)")
    # When both ends move beyond the old maximum, move the upper end first
    # so the editor never has to reorder the pair.
    bounds = [(lower, lo), (upper, hi)]
    if lo > int(upper.input_value()):
        bounds.reverse()
    for field, target in bounds:
        if int(field.input_value()) != target:
            field.fill(str(target))
            field.press("Enter")
            settle(page)
    if (int(lower.input_value()), int(upper.input_value())) != (lo, hi):
        raise RuntimeError(f"The fixation window did not reach {lo}–{hi}.")
    page.keyboard.press("Escape")
    settle(page)


def shot_zoomed_plot(page: Page, name: str, key: str, w0: int, w1: int) -> None:
    """Capture the plot's own zoom/pan viewport, framed on words ``w0``–``w1``.

    The figure always draws the whole passage's word boxes — no setting crops
    the canvas to part of a text — so a sentence-sized figure comes from the
    plot's zoom (1×–8×, a CSS transform over the SVG, so it stays crisp) panned
    onto the words in question, which is how a reader would look at one there.
    """
    frame = plot_frame(page, key)
    frame.locator(f"#truescale-{key}").wait_for(state="visible")
    page.wait_for_timeout(1500)
    info = frame.evaluate(
        """([key, w0, w1]) => {
      const d = document, gd = d.getElementById('truescale-' + key);
      const outer = d.getElementById('fit-' + key), box = d.getElementById('box-' + key);
      const zoombar = d.getElementById('zoombar-' + key);
      if (zoombar) zoombar.style.visibility = 'hidden';
      const scaleOf = () => parseFloat(/scale\\(([\\d.]+)\\)/.exec(box.style.transform)[1]);
      const xs = Array.from(gd._fullData[0].x), ys = Array.from(gd._fullData[0].y);
      const xa = gd._fullLayout.xaxis, ya = gd._fullLayout.yaxis;
      const px = [], py = [];
      for (let i = w0; i <= w1; i++) {
        px.push(xa.l2p(xs[i]) + xa._offset);
        py.push(ya.l2p(ys[i]) + ya._offset);
      }
      // The word trace is anchored at box centres; pad for the glyphs, for the
      // fixations snapped above them, and for their index labels. Asymmetric,
      // because the schematic's saccade arcs rise above the line they leave.
      const PAD_X = 90, PAD_TOP = 58, PAD_BOTTOM = 48;
      const x0 = Math.min(...px) - PAD_X, x1 = Math.max(...px) + PAD_X;
      const y0 = Math.min(...py) - PAD_TOP, y1 = Math.max(...py) + PAD_BOTTOM;
      const base = scaleOf(), cw = outer.clientWidth, ch = outer.clientHeight;
      // The toolbar zooms in 1.25x steps, so take as many as still fit.
      const want = Math.min(cw / (x1 - x0), ch / (y1 - y0));
      const steps = Math.max(0, Math.floor(Math.log(want / base) / Math.log(1.25)));
      for (let i = 0; i < steps; i++) d.getElementById('zoomin-' + key).click();
      const s = scaleOf();
      // Shrink the scroll viewport onto the words too, so the capture is the
      // sentence and not a sentence in a field of white.
      const h = Math.min(ch, Math.round((y1 - y0) * s));
      const w = Math.min(cw, Math.round((x1 - x0) * s));
      outer.style.height = h + 'px';
      outer.style.width = w + 'px';
      outer.scrollLeft = ((x0 + x1) / 2) * s - w / 2;
      outer.scrollTop = ((y0 + y1) / 2) * s - h / 2;
      return {steps, zoom: d.getElementById('zoomlabel-' + key).textContent, w, h};
    }""",
        [key, w0, w1],
    )
    print(
        f"  zoom {info['zoom']} ({info['steps']} steps) → {info['w']}x{info['h']}",
        flush=True,
    )
    page.wait_for_timeout(800)
    shot(page, name, locator=frame.locator(f"#fit-{key}"))


# --- the captures ------------------------------------------------------------

#: Subtab label → figure name, in bar order.
SUBTABS = {
    "Annotations": "fig_ui_tab_annotations",
    "Stimulus & Context": "fig_ui_tab_stimulus",
    "Comparisons": "fig_ui_tab_comparisons",
    "Export": "fig_ui_tab_export",
    "Share": "fig_ui_tab_share",
}

#: The sample-data trial every figure is taken from.
DEMO_TRIAL = {
    "source": "demo",
    "participant": "l37_273",
    "trial_id": "l37_273_2_1_1_Ele",
}

#: The trial filter shown in the numbered interface: the field in the Filter
#: trials menu and the value taken out of it. The trial above stays listed.
TRIAL_FILTER = ("difficulty_level", "Adv")

#: Zero-based positions of “Our clients want to know how well their stores are
#: delivering on that experience.” and the reader's fixations on that sentence.
SENTENCE_WORDS = (92, 105)
SENTENCE_FIXATIONS = (58, 67)


def capture_numbered_interface(page: Page) -> None:
    """The Scanpath View with its regions numbered and a trial filter in use:
    the trial counter then reads against the trials that remain."""
    print("numbered interface", flush=True)
    filter_trials(page, *TRIAL_FILTER)
    number_regions(page)
    shot(page, "fig_interface_numbered", full_page=True)
    clear_region_numbers(page)
    clear_trial_filters(page)


def capture_gaze_over_time(page: Page) -> None:
    """The Gaze over time preset's chart, then back to the Scanpath preset."""
    print("gaze over time", flush=True)
    page.locator(".st-key-viz_view_gaze_over_time button").first.click()
    settle(page, quiet=2.5)
    page.set_viewport_size(CHART_VIEWPORT)
    settle(page, quiet=2.5)
    shot_plot(page, "fig_ui_plot_gaze_over_time", "single", framed=False)
    page.set_viewport_size(VIEWPORT)
    settle(page, quiet=2.5)
    page.locator(".st-key-viz_view_scanpath button").first.click()
    settle(page, quiet=2.5)


def capture_heatmap_and_comparison(page: Page) -> None:
    """The Heatmap preset's and the side-by-side comparison's pictures."""
    print("heatmap", flush=True)
    page.locator(".st-key-viz_view_heatmap button").first.click()
    settle(page, quiet=2.5)
    shot_plot(page, "fig_ui_plot_heatmap", "single")
    shot(page, "fig_ui_scanpath_heatmap", full_page=True)
    page.locator(".st-key-viz_view_scanpath button").first.click()
    settle(page, quiet=2.5)

    print("comparison", flush=True)
    toggle(page, "split_mode_compare")
    shot_plot(page, "fig_ui_plot_comparison", "compare")
    shot(page, "fig_ui_scanpath_compare", full_page=True)
    toggle(page, "split_mode_compare")


def capture_subtabs(page: Page) -> None:
    """Each subtab under the plot, ending back on Annotations."""
    print("subtabs", flush=True)
    tabs = page.locator('[data-testid="stTabs"]').first
    for label, name in SUBTABS.items():
        page.locator(f'[data-testid="stTab"]:has-text("{label}")').first.click()
        settle(page, quiet=2.0)
        if label == "Comparisons":
            # Two of the demo's readers share a text, so *Same text* finds one other
            # reading; the reader's other texts fill the grid's first row.
            # A menu's widget key carries its vocabulary (`_multi_gen_col_<hash>`).
            page.locator('[class*="st-key-_multi_gen_col_"]').first.click()
            page.get_by_role("option", name="Same participant — other texts").click()
            settle(page, quiet=3.0)
        # The Comparisons grid runs long; its table and first row say enough.
        shot_block(page, name, tabs, max_h=985 if "comparisons" in name else 1000)
    page.locator('[data-testid="stTab"]:has-text("Annotations")').first.click()
    settle(page, quiet=1.5)


def capture_corpus_and_data(page: Page) -> None:
    """The Corpus Analysis page and the Data page's library, current dataset
    and *Saved work* tabs."""
    print("corpus analysis", flush=True)
    nav(page, "Corpus Analysis")
    page.wait_for_timeout(2000)
    shot(page, "fig_ui_corpus", full_page=True)

    print("data management", flush=True)
    nav(page, "Data")
    page.wait_for_timeout(1500)
    page.locator('[data-testid="stTab"]:has-text("Dataset library")').first.click()
    settle(page, quiet=2.5)
    shot(page, "fig_ui_data", full_page=True)
    page.locator('[data-testid="stTab"]:has-text("Current dataset")').first.click()
    settle(page, quiet=2.0)
    shot(
        page,
        "fig_ui_data_datasets",
        locator=page.locator(".st-key-data_overview").first,
    )

    # Recovery, the backup file and the reset live on the Data page's
    # *Saved work* tab.
    print("saved work", flush=True)
    page.locator('[data-testid="stTab"]:has-text("Saved work")').first.click()
    settle(page, quiet=2.0)
    shot(page, "fig_ui_session", locator=page.locator(".st-key-data_setup_page").first)
    page.locator('[data-testid="stTab"]:has-text("Current dataset")').first.click()
    settle(page, quiet=2.0)


def capture_add_dataset(page: Page) -> None:
    """The Import files wizard, then cancelled so the app is left as found."""
    print("add dataset", flush=True)
    visible(page.locator('button:has-text("Add dataset")'))[0].click()
    settle(page, quiet=1.5)
    visible(page.locator('button:has-text("Import files")'))[0].click()
    settle(page, quiet=2.5)
    page.wait_for_timeout(3000)  # the wizard's own tour card arrives late
    close_tour(page)
    close_tour(page)
    shot(page, "fig_ui_data_add", full_page=True)

    # Leave the app as it was found.
    cancel = visible(page.locator('button:has-text("Cancel")'))
    if cancel:
        cancel[0].click()
        settle(page, quiet=2.0)
    leave = visible(page.locator('button:has-text("Discard and leave")'))
    if leave:
        leave[0].click()
        settle(page, quiet=2.0)


def capture_sentence_schematic(page: Page) -> None:
    """The linear-reading schematic, zoomed to one sentence's fixations."""
    print("sentence schematic", flush=True)
    deep_link(
        page,
        {
            **DEMO_TRIAL,
            # The linear-reading schematic: fixations snapped to their line
            # (keeping their own x), saccades arced over the text.
            "snap_fixations": 1,
            "saccade_render_mode": "Arc",
            "show_fixation_index": 1,
            "highlight_style": "Mark text",
            "highlight_column": "is_in_aspan",
            "show_word_boxes": 1,
            "show_labels": 1,
            "show_fixations": 1,
            "show_saccades": 1,
            "show_heatmap": 0,
            "show_raw_gaze": 0,
            "full_monitor": 0,
            "palette": "Default (colorblind-safe)",
        },
    )
    set_fix_window(page, *SENTENCE_FIXATIONS)
    shot_zoomed_plot(page, "fig_ui_plot_sentence_schematic", "single", *SENTENCE_WORDS)


def capture(page: Page) -> None:
    # The app restores the last session's dataset, view and plot settings, so
    # neither the trial nor the layers can be left to chance: name the trial in
    # the URL, then reset the view to the app's own defaults.
    deep_link(page, DEMO_TRIAL)
    reset_viz(page)

    print("scanpath", flush=True)
    shot_plot(page, "fig_ui_plot_scanpath", "single")
    shot(page, "fig_interface", full_page=True)

    capture_numbered_interface(page)
    capture_gaze_over_time(page)
    capture_heatmap_and_comparison(page)
    capture_subtabs(page)
    capture_corpus_and_data(page)
    capture_add_dataset(page)

    # The figure that needs a view of its own comes last, because it leaves
    # the app somewhere the ones above would rather not start from.
    capture_sentence_schematic(page)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    print(f"{URL} → {OUT}", flush=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME)
        ctx = browser.new_context(
            viewport=VIEWPORT, device_scale_factor=2, color_scheme="light"
        )
        ctx.add_init_script(
            "document.addEventListener('DOMContentLoaded', () => {"
            "const s = document.createElement('style');"
            f"s.textContent = {HIDE_CSS!r};"
            "document.head.appendChild(s);});"
        )
        page = ctx.new_page()
        capture(page)
        browser.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
