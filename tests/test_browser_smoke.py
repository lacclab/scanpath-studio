"""A real browser on the running app: it loads, the figure draws, a popover opens.

Most tests open the app in Full (``?ui=full``), which draws every
control; one opens it as a first visit does, in Essentials.

``AppTest`` runs no frontend, so nothing else in the suite sees what the app's
CSS and page scripts do to Streamlit's page: the true-scale plot iframe, the
rail's popovers, the scripts that reach into the parent document. A Streamlit
release that changes the markup those rely on breaks the app without failing
any other test, and the package pins no upper bound on Streamlit.

Needs Playwright and its Chromium (``pip install playwright`` then
``playwright install chromium``); skipped without them. CI runs it in its own
job (``ci.yml`` → *Browser smoke test*).
"""

from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from scanpath_studio.shared.constants import SELECTOR_ROW_FLOORS_REM

sync_api = pytest.importorskip("playwright.sync_api")

ROOT = Path(__file__).resolve().parents[1]

pytestmark = pytest.mark.timeout(300)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture(scope="module")
def app_url():
    """The app on a free loopback port, saving nothing to the recovery cache.

    A loopback server is a desktop copy, which opens a first visit with no
    dataset; these tests drive the default dataset, so it is turned off."""
    port = _free_port()
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            str(ROOT / "streamlit_app.py"),
            "--server.port",
            str(port),
            "--server.address",
            "127.0.0.1",
            "--server.headless",
            "true",
            "--browser.gatherUsageStats",
            "false",
        ],
        cwd=ROOT,
        env={**os.environ, "SCANPATH_STUDIO_PERSIST": "0", "SCANPATH_OPEN_EMPTY": "0"},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    url = f"http://127.0.0.1:{port}"
    deadline = time.time() + 120
    while True:
        if proc.poll() is not None:
            pytest.fail(f"the app exited with code {proc.returncode}")
        try:
            with urllib.request.urlopen(f"{url}/_stcore/health", timeout=2):
                break
        except OSError:
            if time.time() > deadline:
                proc.terminate()
                pytest.fail("the app did not answer its health check in 120 s")
            time.sleep(0.5)
    yield url
    proc.terminate()
    proc.wait(timeout=30)


@pytest.fixture(scope="module")
def pw():
    """The module's one Playwright driver: a thread runs only one at a time."""
    with sync_api.sync_playwright() as driver:
        yield driver


def _launch(pw, **options):
    """Chromium with ``options``, or skip the test when Playwright has none."""
    try:
        return pw.chromium.launch(**options)
    except sync_api.Error as exc:
        pytest.skip(f"no Chromium for Playwright ({exc.message.splitlines()[0]})")


@pytest.fixture(scope="module")
def browser(pw):
    browser = _launch(pw)
    yield browser
    browser.close()


def _open(browser, url: str):
    """A fresh browser context's page on ``url``, its uncaught errors collected,
    settled and with the sample invitation dismissed."""
    page = browser.new_context(viewport={"width": 1440, "height": 900}).new_page()
    page.errors = []
    page.on("pageerror", lambda exc: page.errors.append(str(exc)))
    page.goto(url)
    _settle(page)
    _dismiss_sample_invitation(page)
    return page


@pytest.fixture(scope="module")
def page(app_url, browser):
    """One page on the app's first visit in Full, which draws every control
    the tests below reach for (a first visit opens in Essentials)."""
    page = _open(browser, f"{app_url}/?ui=full")
    yield page
    page.context.close()


@pytest.fixture(scope="module")
def simple_page(app_url, browser):
    """One page on the app's first visit, which opens in Essentials."""
    page = _open(browser, app_url)
    yield page
    page.context.close()


def _settle(page, quiet_ms: int = 1500, timeout_s: float = 150) -> None:
    """Wait until Streamlit has stopped running the script for ``quiet_ms``."""
    page.locator('[data-testid="stApp"]').wait_for(timeout=timeout_s * 1000)
    status = page.locator('[data-testid="stStatusWidget"]')
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if not status.count():
            page.wait_for_timeout(quiet_ms)
            if not status.count():
                return
        page.wait_for_timeout(250)
    pytest.fail("the app never stopped running")


def _dismiss_sample_invitation(page) -> None:
    button = page.locator(".st-key-sample_invitation_dismiss button")
    if button.is_visible():
        button.click()
        _settle(page)


def _next_frame(page) -> None:
    """Wait for the browser's next animation frame. A scroll made before the
    call has been reported by then: scroll events go out before a frame's
    callbacks."""
    page.evaluate("() => new Promise(done => requestAnimationFrame(() => done()))")


def _open_select(page, name: str) -> None:
    """Open the select labelled ``name`` the way a user does: scroll it into
    view, then click it.

    Streamlit's select closes its list when anything holding the box scrolls.
    Playwright's click scrolls an off-screen target into view itself, and the
    browser reports that scroll on its next frame, after the click has opened
    the list, which then closes again. Waiting one animation frame after the
    scroll lets the browser report it first."""
    box = page.get_by_role("combobox", name=name)
    box.scroll_into_view_if_needed()
    _next_frame(page)
    box.click()


def _plot_frame(page, key: str):
    """The iframe holding the true-scale plot drawn under ``key``.

    Only child frames: while a new figure loads, the page holds a copy of the
    old one (``figure_hold.js``) in an open shadow root, which locators pierce,
    so the page itself would match until that copy is dropped."""
    deadline = time.time() + 60
    while time.time() < deadline:
        for frame in page.frames:
            if frame is page.main_frame:
                continue
            try:
                if frame.locator(f"#truescale-{key}").count():
                    return frame
            except sync_api.Error:
                continue
        page.wait_for_timeout(500)
    pytest.fail(f"no plot iframe holds #truescale-{key}")


def _seek_burst(slider) -> None:
    """Send the replay's time slider several input events in one task, as a
    script does, ending on frame 0, and wait two animation frames.

    The slider's document records every unhandled promise rejection from then
    on (read back with `_unhandled_rejections`): `pageerror` can miss a
    rejection that carries no reason."""
    slider.evaluate(
        """slider => {
            if (!window.__spsRejections) {
                window.__spsRejections = [];
                window.addEventListener('unhandledrejection', event => {
                    window.__spsRejections.push(String(event.reason));
                });
            }
            for (const value of [slider.max, 0, 1, slider.max, 0, 1, 0]) {
                slider.value = value;
                slider.dispatchEvent(new Event('input', {bubbles: true}));
            }
            const frame = () => new Promise(done => requestAnimationFrame(done));
            return frame().then(frame);
        }"""
    )


def _unhandled_rejections(target) -> list[str]:
    """The rejections recorded since `_seek_burst` in ``target``'s document."""
    return target.evaluate("() => window.__spsRejections || []")


@pytest.mark.parametrize(
    "path", ["data", "corpus-analysis", "help-faq", "help-feedback", "help-tutorials"]
)
def test_first_visit_respects_the_requested_page(app_url, browser, path):
    with browser.new_context() as context:
        page = context.new_page()
        page.goto(f"{app_url}/{path}")
        if path.startswith("help-"):
            title = (
                "Task guides"
                if path == "help-tutorials"
                else "Troubleshooting & feedback"
            )
            page.get_by_role("dialog", name=title).wait_for()
        else:
            target = (
                ".st-key-data_identity" if path == "data" else ".st-key-corpus_pool_bar"
            )
            page.locator(target).wait_for()
        _settle(page)
        assert not page.locator(".st-key-sample_invitation_replay button").is_visible()
        if not path.startswith("help-"):
            assert page.url.split("?")[0] == f"{app_url}/{path}"


def test_help_menu_opens_five_destinations_over_the_current_view(app_url, browser):
    with browser.new_context() as context:
        page = context.new_page()
        page.goto(f"{app_url}/corpus-analysis")
        trigger = page.get_by_role("button", name=re.compile("Help · (Dev|Stable)"))
        trigger.click()
        items = page.get_by_role("menu").get_by_role("menuitem")
        expected = [
            "Task guides",
            "Troubleshooting & feedback",
            "Keyboard shortcuts",
            "Documentation ↗",
            "About & citation",
        ]
        sync_api.expect(items).to_have_count(len(expected))
        for index, name in enumerate(expected):
            sync_api.expect(items.nth(index)).to_have_accessible_name(
                re.compile("^" + re.escape(name) + r"( \(opens in new tab\))?$")
            )
        docs = items.filter(has_text="Documentation ↗")
        sync_api.expect(docs).to_have_attribute("target", "_blank")
        items.first.click()
        dialog = page.get_by_role("dialog", name="Task guides")
        sync_api.expect(dialog).to_be_visible()
        page.keyboard.press("Escape")
        sync_api.expect(dialog).to_have_count(0)
        sync_api.expect(trigger).to_be_focused()
        assert page.url.split("?")[0] == f"{app_url}/corpus-analysis"
        trigger.click()
        items.filter(has_text="Keyboard shortcuts").click()
        shortcuts = page.get_by_role("dialog", name="Keyboard shortcuts")
        sync_api.expect(shortcuts.get_by_role("table")).to_contain_text("Cmd/Ctrl + Z")


def test_about_downloads_software_references_without_closing_the_preview(
    app_url, browser
):
    from scanpath_studio.shared.citation import software_bibtex, software_ris

    with browser.new_context() as context:
        page = context.new_page()
        page.goto(f"{app_url}/help-about")
        about = page.get_by_role("dialog", name="About Scanpath Studio")
        about.get_by_role("tab", name="Citation", exact=True).click()
        about.get_by_text("BibTeX", exact=True).click()
        preview = about.locator("code").filter(has_text="@software{")
        sync_api.expect(preview).to_be_visible()
        for label, suffix, reference in (
            ("BibTeX (.bib)", "bib", software_bibtex()),
            ("RIS (.ris)", "ris", software_ris()),
        ):
            with page.expect_download() as event:
                about.get_by_role("button", name=label, exact=True).click()
            download = event.value
            assert download.suggested_filename == f"scanpath_studio.{suffix}"
            assert (
                download.path().read_text(encoding="utf-8").strip() == reference.strip()
            )
            sync_api.expect(preview).to_be_visible()


def test_import_walkthrough_returns_to_the_data_tab_that_opened_help(app_url, browser):
    with browser.new_context() as context:
        page = context.new_page()
        page.goto(f"{app_url}/data")
        # The first run loads the sample data, longer than an `expect` waits.
        _settle(page)
        library = page.get_by_role("tab", name="Dataset library", exact=True)
        library.click()
        saved = page.locator(".st-key-storage_session")
        sync_api.expect(saved).to_be_visible()
        page.get_by_role("button", name=re.compile("Help · (Dev|Stable)")).click()
        page.get_by_role("menuitem", name="Task guides", exact=True).click()
        chooser = page.get_by_role("dialog", name="Task guides", exact=True)
        chooser.get_by_text("Import and check a recording", exact=True).click()
        chooser.get_by_role("button", name="Show me in the app", exact=True).click()
        sync_api.expect(library).to_have_attribute("aria-selected", "true")
        guide = page.locator(".st-key-tour_card")
        guide.get_by_role("button", name="Exit", exact=True).click()
        sync_api.expect(library).to_have_attribute("aria-selected", "true")
        sync_api.expect(saved).to_be_visible()


def test_phone_dataset_list_sorts_by_participant_count(app_url, browser):
    with browser.new_context(viewport={"width": 390, "height": 844}) as context:
        page = context.new_page()
        page.goto(f"{app_url}/data")
        page.get_by_role("tab", name="Dataset library").click()
        grid = page.locator(".st-key-dataset_table_grid")
        counts = grid.locator(
            '[class*="st-key-dsc_participants_"] .sps-ds-num:not(.sps-ds-gap)'
        )
        counts.first.wait_for()
        _settle(page)
        largest = max(
            counts.all_text_contents(), key=lambda text: int(text.replace(",", ""))
        )
        grid.get_by_role("button", name="Participants", exact=True).click()
        sync_api.expect(counts.first).to_have_text(largest)


def test_overview_opens_the_right_table_and_all_six_stay_on_the_page(app_url, browser):
    with browser.new_context(viewport={"width": 390, "height": 844}) as context:
        page = context.new_page()
        page.goto(f"{app_url}/data?source=demo")
        page.get_by_role("button", name=re.compile(r"^Words 6,024")).click()
        # The Words heading can already sit inside this viewport before the
        # page scrolls to it, and that scroll runs from an iframe that loads
        # later. Wait for the scroll itself: one that starts after the click
        # on Texts below would carry Texts back out of view.
        # The script sets the section 56 px below the scroller's top.
        page.wait_for_function(
            """() => {
                const el = document.querySelector(".st-key-data_table_words");
                return !!el && el.getBoundingClientRect().top < 120;
            }"""
        )
        links = page.locator(".st-key-data_table_links")
        for label in (
            "Fixations",
            "Words",
            "Raw gaze samples",
            "Participants",
            "Trials",
            "Texts",
        ):
            sync_api.expect(
                links.get_by_role("link", name=label, exact=True)
            ).to_have_count(1)
            sync_api.expect(
                page.get_by_role("heading", name=label, exact=True)
            ).to_have_count(1)
        links.get_by_role("link", name="Texts", exact=True).click()
        sync_api.expect(
            page.get_by_role("heading", name="Texts", exact=True)
        ).to_be_in_viewport()


def test_a_second_table_link_keeps_its_scroll_position(browser):
    from scanpath_studio.ui.html_embed import scroll_to_section_script

    with browser.new_context(viewport={"width": 390, "height": 844}) as context:
        page = context.new_page()
        page.clock.install()
        page.set_content(
            '<main style="height:600px;overflow:auto">'
            '<a href="#texts">Texts</a><div style="height:900px"></div>'
            '<h3 class="st-key-data_table_words">Words</h3><div style="height:900px"></div>'
            '<h3 id="texts">Texts</h3><div style="height:900px"></div></main>'
            "<iframe hidden></iframe>"
        )
        frame = page.frames[1]
        frame.set_content(scroll_to_section_script("data_table_words"))
        sync_api.expect(page.get_by_role("heading", name="Words")).to_be_in_viewport()
        page.get_by_role("link", name="Texts").click()
        page.clock.run_for(1500)
        sync_api.expect(page.get_by_role("heading", name="Texts")).to_be_in_viewport()


def test_dataset_editor_saves_or_discards_the_text_typed_with_the_click(
    app_url, browser
):
    with browser.new_context() as context:
        page = context.new_page()
        page.goto(f"{app_url}/data?source=demo")
        edit = page.get_by_role("button", name="Edit dataset", exact=True)
        description = page.get_by_role("textbox", name="Description", exact=True)
        edit.click()
        _settle(page)
        description.fill("Two readers in the pilot.")
        page.get_by_role("button", name="Save changes", exact=True).click()
        edit.click()
        sync_api.expect(description).to_have_value("Two readers in the pilot.")
        _settle(page)
        description.fill("Discard this description.")
        page.get_by_role("button", name="✕ Cancel", exact=True).click()
        page.get_by_role("button", name="✕ Leave", exact=True).click()
        edit.click()
        sync_api.expect(description).to_have_value("Two readers in the pilot.")


def test_dataset_editor_can_remove_an_uploaded_metadata_file_by_name(app_url, browser):
    with browser.new_context() as context:
        page = context.new_page()
        page.goto(f"{app_url}/data?source=demo")
        page.get_by_role("button", name="Edit dataset", exact=True).click()
        upload = page.get_by_role(
            "region", name="Participant metadata table (optional)"
        )
        upload.locator('input[type="file"]').set_input_files(
            {
                "name": "readers.csv",
                "mimeType": "text/csv",
                "buffer": b"participant_id,reader_group\nl7_183,first\n",
            }
        )
        column = page.get_by_text("reader_group", exact=True)
        sync_api.expect(column.first).to_be_visible()
        _settle(page)
        upload.get_by_role("button", name="Remove readers.csv", exact=True).click()
        sync_api.expect(column).to_have_count(0)


def test_phone_view_choices_stay_with_figure_in_both_modes(app_url, browser):
    with browser.new_context(viewport={"width": 390, "height": 844}) as context:
        page = context.new_page()
        page.goto(f"{app_url}/?source=demo&ui=essentials&animate=0")
        _plot_frame(page, "single").locator(".scatterlayer .trace").first.wait_for()
        _settle(page)
        _dismiss_sample_invitation(page)

        def box(key):
            return page.locator(f".st-key-{key}").bounding_box()

        def below(lower, upper):
            a, b = box(lower), box(upper)
            assert a["y"] >= b["y"] + b["height"] - 1

        below("tour_grp_views", "tour_grp_plot")
        below("tour_grp_subtabs", "tour_grp_views")
        below("rail_palette_tiles", "tour_grp_views")
        below("tour_grp_subtabs", "rail_palette_tiles")
        views = box("tour_grp_views")
        assert views["y"] + views["height"] <= 844
        sync_api.expect(page.locator(".sps-browse summary")).to_be_hidden()
        page.get_by_role("button", name="Heatmap", exact=True).click()
        _settle(page)
        page.locator(".st-key-ui_mode_switch").get_by_text("Full", exact=True).click()
        _settle(page)
        below("tour_grp_view_modes", "tour_grp_plot")
        below("rail_palette_tiles", "tour_grp_views")
        below("tour_grp_subtabs", "rail_palette_tiles")
        assert box("tour_grp_viz_controls")["height"] > 0
        page.set_viewport_size({"width": 1440, "height": 900})
        plot = box("tour_grp_plot")
        assert box("scanpath_rail")["x"] >= plot["x"] + plot["width"]
        assert abs(box("tour_grp_subtabs")["x"] - plot["x"]) < 1


def _assert_rail_tile_layout(expected):
    """Assert the view tiles sit inside the palette's column, in rows of two."""
    x, _, width, _ = expected[-1]
    for left, _, tile_width, height in expected[:-1]:
        assert x <= left and left + tile_width <= x + width + 1
        assert 44 <= height < 64
    for left, right in zip(expected[:6:2], expected[1:6:2], strict=True):
        assert left[1] == right[1] and left[0] + left[2] <= right[0]
    assert expected[0][1] < expected[2][1] < expected[4][1] < expected[-1][1]


def _assert_controls_hold_across_modes(page, positions, expected, tiles, contrast):
    """Assert switching UI modes keeps the controls' positions and selection."""
    for mode in ("Essentials", "Full"):
        page.locator(".st-key-ui_mode_switch").get_by_text(mode, exact=True).click()
        _settle(page)
        actual = positions()
        assert actual[:-1] == expected[:-1]
        assert actual[-1][0] == expected[-1][0]
        assert page.locator(".st-key-design_shell").is_visible() == (mode == "Full")
        assert tiles[2].get_attribute("kind") == "primary"
        assert contrast.get_attribute("kind") == "primary"
        assert page.locator(".st-key-rail_compare").is_visible() == (mode == "Full")
        assert page.locator(".st-key-adv_only_rail_animation").is_visible() == (
            mode == "Full"
        )


def _assert_rail_section_order(page, grid, palette):
    """Assert the rail stacks views, saved designs, palette, modes title, compare row."""
    saved = page.locator(".st-key-design_shell").bounding_box()
    assert grid.bounding_box()["y"] + grid.bounding_box()["height"] <= saved["y"]
    assert saved["y"] + saved["height"] <= palette.bounding_box()["y"]
    tiles_box = page.locator(".st-key-rail_palette_tiles").bounding_box()
    modes_title = page.locator(".st-key-rail_modes_head").bounding_box()
    compare_row = page.locator(".st-key-split_mode_compare").bounding_box()
    assert tiles_box["y"] + tiles_box["height"] <= modes_title["y"]
    assert modes_title["y"] + modes_title["height"] <= compare_row["y"]


def test_browsing_widens_the_live_figure_and_restores_the_heading(page):
    page.set_viewport_size({"width": 1280, "height": 720})
    toggle = page.locator(".sps-browse summary")
    heading = page.locator(".st-key-plot_controls_header h2")
    sync_api.expect(heading).to_be_visible()
    sync_api.expect(toggle).to_have_accessible_name("Hide controls")
    button = toggle.bounding_box()
    title = heading.bounding_box()
    assert abs(button["y"] - title["y"]) < 10
    assert button["x"] > title["x"]
    assert button["height"] >= 32
    # A heading's height includes padding. Measure just its lines and check
    # for clipping as well as wrapping.
    assert heading.evaluate("""e => {
        const css = getComputedStyle(e);
        const height = e.clientHeight - parseFloat(css.paddingTop) - parseFloat(css.paddingBottom);
        return height <= parseFloat(css.lineHeight) + 1 && e.scrollWidth <= e.clientWidth + 1;
    }""")
    frame = next(f for f in page.frames if f.locator(".js-plotly-plot").count())
    graph = frame.locator(".js-plotly-plot").first
    before = graph.bounding_box()["width"]
    toggle.focus()
    toggle.press("Enter")
    sync_api.expect(heading).to_be_hidden()
    sync_api.expect(toggle).to_be_focused()
    sync_api.expect(toggle).to_have_accessible_name("Show controls")
    assert toggle.bounding_box() == pytest.approx(button, abs=1)
    frame.wait_for_function(
        "w => document.querySelector('.js-plotly-plot').getBoundingClientRect().width > w",
        arg=before + 10,
    )
    sync_api.expect(
        page.get_by_role("button", name=re.compile(r"Next trial$")).first
    ).to_be_visible()
    toggle.press("Space")
    sync_api.expect(heading).to_be_visible()
    assert not frame.is_detached()
    page.set_viewport_size({"width": 1440, "height": 900})


def test_updated_labels_reach_their_icons_and_upload_buttons(page):
    # Exercise the page's real observer across text removal, an attribute
    # replacement and a change to the uploader's field name.
    page.evaluate("""() => {
        const area = document.createElement('div');
        area.id = 'name-probe';
        area.innerHTML = `
            <button><span data-testid="stIconMaterial">add</span><b>Add</b></button>
            <div data-testid="stFileUploader">
              <label>Words table</label>
              <div data-testid="stFileUploaderDropzone"><button>Browse</button></div>
            </div>`;
        document.body.appendChild(area);
    }""")
    area = page.locator("#name-probe")
    icon = area.locator("span")
    button = area.locator("button").first
    upload = area.locator("button").last
    try:
        sync_api.expect(icon).to_have_attribute("aria-hidden", "true")
        sync_api.expect(upload).to_have_accessible_name("Upload words")
        area.locator("b").evaluate("e => e.remove()")
        sync_api.expect(button).to_have_accessible_name("add")
        button.evaluate("e => e.setAttribute('aria-label', ':material/add: **New**')")
        area.locator("label").evaluate("e => e.firstChild.data = 'Fixations table'")
        sync_api.expect(icon).to_have_attribute("aria-hidden", "true")
        sync_api.expect(button).to_have_accessible_name("New")
        sync_api.expect(upload).to_have_accessible_name("Upload fixations")
    finally:
        area.evaluate("e => e.remove()")


def test_shared_controls_keep_their_positions_and_selection(app_url, browser):
    page = _open(browser, f"{app_url}/?ui=full&source=demo&animate=0")
    try:
        grid = page.locator(".st-key-tour_grp_views")
        replay_tile = grid.get_by_role("button", name="Replay", exact=True)
        tiles = [
            replay_tile,
            *(
                grid.get_by_role("button", name=name, exact=True)
                for name in (
                    "Scanpath",
                    "Heatmap",
                    "Illustration",
                    "Gaze over time",
                    "Custom",
                )
            ),
        ]
        palette = page.locator(".st-key-rail_palette_tiles")

        def positions():
            header = page.locator(".st-key-plot_controls_header").bounding_box()
            boxes = [element.bounding_box() for element in [*tiles, palette]]
            return [
                (
                    box["x"] - header["x"],
                    box["y"] - header["y"],
                    box["width"],
                    box["height"],
                )
                for box in boxes
            ]

        tiles[2].click()
        _settle(page)
        contrast = palette.get_by_role("button", name=re.compile(r"^High contrast"))
        contrast.click()
        _settle(page)
        expected = positions()
        _assert_rail_tile_layout(expected)
        _assert_controls_hold_across_modes(page, positions, expected, tiles, contrast)
        _assert_rail_section_order(page, grid, palette)
        animation_switch = page.locator(".st-key-single_animate input")
        # From Heatmap, the Replay tile replays the Scanpath design, alone lit.
        replay_tile.click()
        _settle(page)
        assert animation_switch.is_checked()
        assert [tile.get_attribute("kind") for tile in tiles] == [
            "primary",
            *["secondary"] * 5,
        ]
        page.locator(".st-key-single_animate label").click()
        _settle(page)
        assert replay_tile.get_attribute("kind") == "secondary"
        assert tiles[1].get_attribute("kind") == "primary"
        compare = page.locator(".st-key-single_compare_toggle")
        compare.locator("label").click()
        _settle(page)
        page.locator(".st-key-ui_mode_switch").get_by_text(
            "Essentials", exact=True
        ).click()
        _settle(page)
        assert compare.is_visible() and compare.locator("input").is_checked()
        assert positions()[:-1] == expected[:-1]
        compare.locator("label").click()
        _settle(page)
        assert not compare.is_visible()
        assert tiles[1].get_attribute("kind") == "primary"
        assert not page.locator('[data-testid="stException"]').count()
        assert page.errors == []
    finally:
        page.context.close()


def test_grid_box_layout_and_undo(app_url, browser):
    page = _open(browser, f"{app_url}/?source=synthetic&ui=full")
    try:
        editor = page.locator(".st-key-plot_editor_tabs")
        editor.get_by_role("tab", name="Axes", exact=True).click()
        grid = editor.get_by_role("button", name="Coordinate grid")
        grid.click()
        menu = page.get_by_role("dialog", name="Coordinate grid")
        enabled = menu.get_by_role("checkbox", name="Show coordinate grid")
        if not enabled.is_checked():
            menu.get_by_text("Show coordinate grid", exact=True).click()
            _settle(page)
        menu.get_by_text("Grid spacing and labels", exact=True).click()
        number = menu.get_by_role("spinbutton", name="Grid label size (px)", exact=True)
        sync_api.expect(number).to_be_visible()
        box = menu.get_by_test_id("stNumberInput").filter(has=number)
        assert number.evaluate("el => getComputedStyle(el).textAlign") == "right"
        for name in ("stNumberInputStepUp", "stNumberInputStepDown"):
            sync_api.expect(box.get_by_test_id(name)).to_be_hidden()
        old = number.input_value()
        number.fill("22")
        number.press("Enter")
        _settle(page)
        sync_api.expect(number).to_have_value("22")
        page.keyboard.press("Escape")
        _settle(page)
        page.locator(".st-key-viz_undo button:visible").first.click()
        _settle(page)
        grid.click()
        _settle(page)
        sync_api.expect(number).to_be_visible()
        sync_api.expect(number).to_have_value(old)
        detail = menu.get_by_text("Grid spacing and labels", exact=True)
        detail.click()
        _settle(page)
        page.keyboard.press("Escape")
        _settle(page)
        grid.click()
        sync_api.expect(detail).to_be_visible()
        sync_api.expect(number).to_be_hidden()
        assert page.errors == []
    finally:
        page.context.close()


def _ends_a_run(message: bytes | str) -> bool:
    """Whether the server's message is the end of a script run."""
    from streamlit.proto.ForwardMsg_pb2 import ForwardMsg

    return (
        isinstance(message, bytes)
        and ForwardMsg.FromString(message).WhichOneof("type") == "script_finished"
    )


class _HeldLine:
    """A page's connection to the server, whose replies can be held back."""

    def __init__(self, page) -> None:
        self.page = page
        self.held: list[bytes | str] = []
        self.holding = False
        self.socket = None
        page.route_web_socket("**/_stcore/stream", self._relay)

    def _relay(self, socket) -> None:
        self.socket = socket
        socket.connect_to_server().on_message(
            lambda message: (
                self.held.append(message) if self.holding else socket.send(message)
            )
        )

    def wait_for_answer(self, runs: int = 1) -> None:
        """Wait until the held replies include the end of ``runs`` script runs."""
        for _ in range(300):
            if sum(map(_ends_a_run, self.held)) >= runs:
                return
            self.page.wait_for_timeout(100)
        pytest.fail("the server never answered")

    def release(self) -> None:
        """Let the replies through in order, and the page show each run before
        the next one's. A reply that arrives meanwhile joins the end."""
        while self.held:
            message = self.held.pop(0)
            self.socket.send(message)
            if _ends_a_run(message):
                self.page.wait_for_timeout(1000)
        self.holding = False


@pytest.fixture
def held_line(app_url, browser):
    page = browser.new_context(viewport={"width": 1440, "height": 900}).new_page()
    line = _HeldLine(page)
    page.goto(f"{app_url}/?ui=full&source=demo")
    _settle(page)
    _dismiss_sample_invitation(page)
    yield line
    page.context.close()


def test_a_menu_closed_before_the_server_answers_stays_closed(held_line):
    """The reply to a menu's opening says "open", and here it arrives after the
    menu was closed again: with Escape, a click outside and its own button."""
    page = held_line.page
    menu = page.locator(".st-key-plot_menu_fix button").first
    body = page.locator('[data-testid="stPopoverBody"]')
    for close in (
        lambda: page.keyboard.press("Escape"),
        lambda: page.locator('[data-testid="stMain"]').click(
            position={"x": 5, "y": 300}
        ),
        menu.click,
    ):
        held_line.holding = True
        menu.click()
        body.wait_for()
        held_line.wait_for_answer()
        close()
        body.wait_for(state="detached")
        page.evaluate(
            """() => {
                window.menuSeen = false;
                const look = () => {
                    window.menuSeen ||= !!document.querySelector(
                        '[data-testid="stPopoverBody"]');
                    window.menuWatch = requestAnimationFrame(look);
                };
                look();
            }"""
        )
        held_line.release()
        _settle(page)
        seen = page.evaluate(
            "() => { cancelAnimationFrame(window.menuWatch); return menuSeen; }"
        )
        assert not seen
        assert menu.get_attribute("aria-expanded") == "false"


@pytest.mark.parametrize("drag_out", [False, True])
def test_a_menu_opened_again_before_the_server_answers_stays_open(held_line, drag_out):
    """The late replies say open, closed and open: the reader's last word. A
    press inside the menu let go outside it does not close it."""
    page = held_line.page
    menu = page.locator(".st-key-plot_menu_fix button").first
    held_line.holding = True
    for runs, act in enumerate(
        (menu.click, lambda: page.keyboard.press("Escape"), menu.click), start=1
    ):
        act()
        held_line.wait_for_answer(runs)
    if drag_out:
        box = page.locator('[data-testid="stPopoverBody"]').bounding_box()
        page.mouse.move(box["x"] + 8, box["y"] + 8)
        page.mouse.down()
        page.mouse.move(box["x"] - 60, box["y"] + 8)
        page.mouse.up()
    held_line.release()
    _settle(page)
    assert menu.get_attribute("aria-expanded") == "true"


def test_a_menu_opened_after_another_stays_open(held_line):
    """The late reply for the first menu neither closes the second one nor
    brings the first one back."""
    page = held_line.page
    first = page.locator(".st-key-plot_menu_fix button").first
    second = page.locator(".st-key-plot_menu_sac button").first
    held_line.holding = True
    first.click()
    held_line.wait_for_answer()
    second.click()
    sync_api.expect(first).to_have_attribute("aria-expanded", "false")
    held_line.release()
    _settle(page)
    assert first.get_attribute("aria-expanded") == "false"
    assert second.get_attribute("aria-expanded") == "true"


def test_a_menu_with_a_tooltip_opens_again_after_it_was_closed(simple_page):
    """Such a menu is drawn with two copies of its button."""
    page = simple_page
    more = page.locator(".st-key-iconpop_more_picker button:visible").first
    body = page.locator('[data-testid="stPopoverBody"]')
    for open_menu in (more.click, lambda: more.press("Enter"), more.click):
        open_menu()
        body.wait_for()
        _settle(page)
        assert body.is_visible()
        page.keyboard.press("Escape")
        body.wait_for(state="detached")


def test_the_finder_reopens_a_menu_it_closed(app_url, browser):
    """Keeping a closed menu shut does not hold back the setting finder."""
    page = _open(browser, f"{app_url}/?ui=full&source=demo")
    try:
        finder = page.get_by_role("combobox", name="Find a plot setting")
        for typed, setting, menu in (
            ("saccade color", "Saccade color, width and direction arrows", "sac"),
            ("word box", "Word box outline, fill and opacity", "boxes"),
            ("saccade color", "Saccade color, width and direction arrows", "sac"),
        ):
            finder.fill(typed)
            page.get_by_role("option", name=setting).click()
            _settle(page)
            opened = page.locator(f".st-key-plot_menu_{menu} button").first
            assert opened.get_attribute("aria-expanded") == "true"
            assert page.locator('[data-testid="stPopoverBody"]:visible').count() == 1
    finally:
        page.context.close()


def test_finding_a_setting_opens_its_editor_and_keeps_the_chart(app_url, browser):
    page = _open(browser, f"{app_url}/?ui=full&source=demo")
    try:
        page.get_by_role("button", name="Gaze over time", exact=True).click()
        _settle(page)
        plot = _plot_frame(page, "single").locator(".js-plotly-plot")

        def axes():
            return plot.evaluate(
                "p => [p.layout.xaxis.title.text, p.layout.yaxis.title.text]"
            )

        expected = [
            "Time since first trial fixation (s)",
            "Horizontal screen position (px)",
        ]
        assert axes() == expected
        playback = page.get_by_role("switch", name="Playback", exact=True)
        for enabled in (True, False):
            playback.focus()
            playback.press("Space")
            _settle(page)
            assert playback.is_checked() == enabled
        assert axes() == expected

        finder = page.get_by_role("combobox", name="Find a plot setting")
        finder.fill("legend")
        page.get_by_role(
            "option", name="Legend position, arrangement and text size"
        ).click()
        body = page.locator('[data-testid="stPopoverBody"]:visible')
        body.locator(".st-key-rail_rows_legends").wait_for()
        assert (
            body.locator(".st-key-plot_detail_legend_layout details").get_attribute(
                "open"
            )
            is not None
        )
        assert (
            page.get_by_role("tab", name="Figure", exact=True).get_attribute(
                "aria-selected"
            )
            == "true"
        )
        page.keyboard.press("Escape")
        finder.fill("fixation index")
        page.get_by_role(
            "option", name="Axes · fixation index, time and position"
        ).click()
        _settle(page)
        assert (
            page.get_by_role("tab", name="Axes", exact=True).get_attribute(
                "aria-selected"
            )
            == "true"
        )
        assert axes() == expected
        assert page.errors == []
    finally:
        page.context.close()


def test_phone_corpus_overview_and_profile_show_data_above_the_fold(app_url, browser):
    with browser.new_context(viewport={"width": 390, "height": 844}) as context:
        page = context.new_page()
        page.goto(f"{app_url}/corpus-analysis")
        chart = page.locator('[data-testid="stPlotlyChart"]').first
        trace = chart.locator(".scatterlayer .trace").first
        trace.wait_for()
        _settle(page)
        assert trace.bounding_box()["y"] < 844
        box = chart.bounding_box()
        lookup = page.get_by_role("combobox", name="Find a text")
        assert lookup.bounding_box()["y"] >= box["y"] + box["height"] - 1

        page.goto(f"{app_url}/corpus-analysis?corpus_subtab=Per+text")
        page.get_by_role("button", name="Chart settings").wait_for()
        trace.wait_for()
        _settle(page)
        assert trace.bounding_box()["y"] < 844


def test_the_page_renders_without_an_exception(page):
    assert page.locator('[data-testid="stTopNavLink"]').count() >= 3
    assert not page.locator('[data-testid="stException"]').count()


def test_the_scanpath_figure_draws(page):
    frame = _plot_frame(page, "single")
    frame.locator("#truescale-single.js-plotly-plot").wait_for(timeout=60_000)
    # Plotly has drawn: the figure's own SVG layers and at least one trace.
    assert frame.locator("#truescale-single .main-svg").count() >= 1
    assert frame.locator("#truescale-single .scatterlayer .trace").count() >= 1


def test_fixation_settings_and_visibility_are_independent(page):
    row = page.locator(".st-key-plot_layer_fix")
    switch = row.get_by_role("switch", name="Fixations")
    sync_api.expect(switch).to_be_checked()
    row.get_by_role("button", name="Fixations", exact=True).click()
    body = page.locator('[data-testid="stPopoverBody"]')
    body.first.wait_for(state="visible", timeout=15_000)
    # The layer menus draw their fields in the run that opening them starts;
    # Escape pressed during it can leave the menu open over the page.
    _settle(page)
    assert "Size" in body.first.inner_text()
    sync_api.expect(switch).to_be_checked()
    page.keyboard.press("Escape")
    _settle(page)
    sync_api.expect(body).to_have_count(0)
    for shown in (False, True):
        switch.press("Space")
        _settle(page)
        assert switch.is_checked() == shown
        frame = _plot_frame(page, "single")
        assert (
            frame.locator("#truescale-single").evaluate(
                "plot => plot.data.some(t => t.name === 'Fixations')"
            )
            == shown
        )


def test_figure_and_filter_menus_stay_editable_after_undo(app_url, browser):
    page = _open(browser, f"{app_url}/?ui=full&source=synthetic")
    try:
        editor = page.locator(".st-key-plot_editor_tabs")
        editor.get_by_role("tab", name="Figure", exact=True).click()
        labels = editor.get_by_role("button", name="Title & labels")
        labels.click()
        title = (
            page.get_by_role("dialog", name="Title & labels")
            .get_by_test_id("stCheckbox")
            .filter(has_text="Show title")
        )
        title.locator("label").click()
        _settle(page)
        page.keyboard.press("Escape")
        page.locator(".st-key-viz_undo").get_by_role("button").click()
        _settle(page)
        labels.click()
        sync_api.expect(title.get_by_role("checkbox")).not_to_be_checked()
        title.locator("label").click()
        _settle(page)
        sync_api.expect(title.get_by_role("checkbox")).to_be_checked()
        page.keyboard.press("Escape")

        editor.get_by_role("tab", name="Layers", exact=True).click()
        row = editor.locator(".st-key-plot_filter_row")
        filters = row.get_by_role("button", name="Filters & highlights")
        button_height = filters.bounding_box()["height"]
        filters.click()
        maximum = page.get_by_role(
            "spinbutton", name="Fixation index range (max)", exact=True
        )
        sync_api.expect(maximum).to_have_value("9")
        short = page.get_by_role("combobox", name="Short fixations", exact=True)
        for mode in ("Hide", "Show"):
            short.click()
            page.get_by_role("option", name=mode, exact=True).click()
            _settle(page)
            sync_api.expect(short).to_be_visible()
            assert row.get_by_text("Active", exact=True).is_visible() == (
                mode == "Hide"
            )
            sync_api.expect(maximum).to_have_value("9")
            assert filters.bounding_box()["height"] == button_height
        assert page.errors == []
    finally:
        page.context.close()


def test_a_trial_change_covers_the_figure_until_the_next_one_draws(page):
    """▶ puts the page's own card over the figure at the click — before the
    rerun has even reached the server — and the new figure's draw takes it down."""
    toggle = page.locator(".sps-browse summary")
    toggle.click()
    heading = page.locator(".st-key-plot_controls_header h2")
    sync_api.expect(heading).to_be_hidden()
    old = _plot_frame(page, "single")
    old.evaluate("window.__previousTrial = true")
    page.locator(".st-key-single_next_trial button").first.click()
    assert page.locator(".sps-trial-loading").count() == 1
    # The info row, the old trial's until the run reaches it, dims with it.
    marked = "document.documentElement.hasAttribute('data-sps-trial-loading')"
    assert page.evaluate(marked)
    _settle(page)
    page.locator(".sps-trial-loading").wait_for(state="detached", timeout=30_000)
    assert not page.evaluate(marked)
    frame = _plot_frame(page, "single")
    assert not frame.evaluate("!!window.__previousTrial")
    assert frame.locator("#truescale-single .main-svg").count() >= 1
    sync_api.expect(heading).to_be_hidden()
    toggle.click()
    sync_api.expect(heading).to_be_visible()


def test_a_new_figure_keeps_the_old_one_on_screen_until_it_draws(page):
    """Heatmap is a new document in the figure's frame: the old figure is held
    over it until the new one draws, so it never blinks out, and the heatmap's
    own button comes under the figure, so nothing above it moves."""
    _plot_frame(page, "single")
    page.evaluate(
        """() => {
        window.__hold = [];
        new MutationObserver((records) => {
          for (const r of records) {
            for (const n of r.addedNodes) {
              if (n.classList && n.classList.contains('sps-figure-hold')) {
                window.__hold.push(['held',
                  !!n.shadowRoot.querySelector('.main-svg'), n.inert]);
              }
            }
            for (const n of r.removedNodes) {
              if (n.classList && n.classList.contains('sps-figure-hold')) {
                window.__hold.push(['dropped']);
              }
            }
          }
        }).observe(document.body, {childList: true, subtree: true});
        window.addEventListener('sps-plot-drawn', () => window.__hold.push(['drawn']));
      }"""
    )
    figure = page.locator(".st-key-tour_grp_plot iframe").first
    top = figure.bounding_box()["y"]
    page.locator(".st-key-viz_view_heatmap button").first.click()
    _settle(page)
    page.locator(".sps-figure-hold").wait_for(state="detached", timeout=30_000)
    events = page.evaluate("window.__hold")
    # A copy of the old figure, out of the tab order, until the new one draws.
    assert events[:3] == [["held", True, True], ["drawn"], ["dropped"]], events
    box = figure.bounding_box()
    assert box["y"] == top
    pin = page.get_by_role(
        "button", name="Use this heatmap range for other trials", exact=True
    )
    assert pin.bounding_box()["y"] >= box["y"] + box["height"]
    # The page is shared: back to the scanpath for the tests after this one.
    page.locator(".st-key-viz_view_scanpath button").first.click()
    _settle(page)


def test_keyboard_steps_trials_from_the_page_and_plot(app_url, browser):
    page = _open(browser, f"{app_url}/?ui=full")
    try:
        previous = page.locator(".st-key-single_prev_trial button").first
        next_trial = page.locator(".st-key-single_next_trial button").first
        picker = page.locator(".st-key-single_trial_id input").first
        sync_api.expect(previous).to_be_disabled()

        picker.focus()
        page.keyboard.press("ArrowRight")
        sync_api.expect(previous).to_be_disabled()
        page.keyboard.press("Escape")
        picker.blur()
        page.keyboard.press("ArrowRight")
        sync_api.expect(previous).to_be_enabled(timeout=30_000)
        _settle(page)

        frame = _plot_frame(page, "single")
        frame.locator(".plotly .nsewdrag").first.click()
        page.keyboard.press("ArrowLeft")
        sync_api.expect(previous).to_be_disabled(timeout=30_000)
        _settle(page)
        next_trial.focus()
        page.keyboard.press("ArrowRight")
        sync_api.expect(previous).to_be_enabled(timeout=30_000)
        assert page.errors == []
    finally:
        page.context.close()


def test_keyboard_undoes_and_redoes_a_plot_change(app_url, browser):
    page = _open(browser, f"{app_url}/?ui=essentials")
    try:
        heatmap = page.locator(".st-key-viz_view_heatmap button").first
        heatmap.click()
        _settle(page)
        sync_api.expect(heatmap).to_have_attribute("kind", "primary")
        page.evaluate("document.activeElement.blur()")
        page.keyboard.press("ControlOrMeta+z")
        sync_api.expect(heatmap).to_have_attribute("kind", "secondary", timeout=30_000)
        _settle(page)
        page.keyboard.press("ControlOrMeta+Shift+z")
        sync_api.expect(heatmap).to_have_attribute("kind", "primary", timeout=30_000)
        _settle(page)
        # Right after a click on a control, as well as from the page.
        heatmap.focus()
        page.keyboard.press("ControlOrMeta+z")
        sync_api.expect(heatmap).to_have_attribute("kind", "secondary", timeout=30_000)
        _settle(page)
        page.keyboard.press(
            "ControlOrMeta+y" if sys.platform != "darwin" else "Meta+Shift+z"
        )
        sync_api.expect(heatmap).to_have_attribute("kind", "primary", timeout=30_000)
        _settle(page)
        # In a text field the browser's own undo keeps the key.
        page.evaluate(
            "document.querySelector('.st-key-viz_undo button').addEventListener("
            "'click', () => { window.__undone = true; }, true)"
        )
        page.locator(".st-key-single_trial_id input").first.focus()
        page.keyboard.press("ControlOrMeta+z")
        assert not page.evaluate("!!window.__undone")
        assert page.errors == []
    finally:
        page.context.close()


def test_keyboard_controls_replay_without_changing_trial(simple_page):
    page = simple_page
    frame = _plot_frame(page, "single_anim")
    timeline = frame.get_by_role("slider", name="Replay time")
    timeline.focus()
    page.keyboard.press("End")
    sync_api.expect(timeline).to_have_value(timeline.get_attribute("max"))
    page.keyboard.press("Home")
    page.keyboard.press("ArrowRight")
    sync_api.expect(timeline).to_have_value("1")
    page.keyboard.press("ArrowLeft")
    sync_api.expect(timeline).to_have_value("0")
    page.keyboard.press("Space")
    sync_api.expect(timeline).not_to_have_value("0")
    page.keyboard.press("Space")

    # Space on the page controls this same player without moving focus.
    next_trial = page.locator(".st-key-single_next_trial button").first
    next_trial.focus()
    next_trial.blur()
    paused = timeline.input_value()
    page.keyboard.press("Space")
    sync_api.expect(timeline).not_to_have_value(paused)
    page.keyboard.press("Space")
    sync_api.expect(
        page.locator(".st-key-single_prev_trial button").first
    ).to_be_disabled()
    assert page.errors == []


def test_a_burst_of_replay_seeks_lands_on_the_last_frame(simple_page):
    page = simple_page
    frame = _plot_frame(page, "single_anim")
    timeline = frame.get_by_role("slider", name="Replay time")
    last = int(timeline.get_attribute("max"))
    # Whether the plot shows frame k: every trace the frame sets holds its points.
    shows = """k => {
        const gd = document.querySelector('#truescale-single_anim');
        const f = gd._spsFrameAt(k);
        const points = v => JSON.stringify(v == null ? null : Array.from(v));
        return f.traces.every((t, i) => ['x', 'y'].every(
            axis => points(gd.data[t][axis]) === points(f.data[i][axis])));
    }"""
    timeline.focus()
    page.keyboard.press("End")
    frame.wait_for_function(shows, arg=last)
    assert not frame.evaluate(shows, 0)
    _seek_burst(timeline)
    sync_api.expect(timeline).to_have_value("0")
    frame.wait_for_function(shows, arg=0)
    assert _unhandled_rejections(frame) == []
    assert page.errors == []


def test_keyboard_steps_comparison_b_at_a_boundary(app_url, browser):
    page = _open(browser, f"{app_url}/?ui=full")
    try:
        page.locator(".st-key-single_compare_toggle label").click()
        _settle(page)
        position = page.locator(".st-key-single_compare_pos").get_by_role("slider")
        position.focus()
        page.keyboard.press("End")
        next_b = page.locator(".st-key-single_compare_next button").first
        sync_api.expect(next_b).to_be_disabled(timeout=30_000)
        _settle(page)
        previous_b = page.locator(".st-key-single_compare_prev button").first
        previous_b.focus()
        page.keyboard.press("Shift+ArrowLeft")
        sync_api.expect(next_b).to_be_enabled(timeout=30_000)
        _settle(page)
        next_b.focus()
        page.keyboard.press("Shift+ArrowRight")
        sync_api.expect(next_b).to_be_disabled(timeout=30_000)
        _settle(page)
        page.keyboard.press("Shift+ArrowLeft")
        sync_api.expect(next_b).to_be_enabled(timeout=30_000)
        sync_api.expect(
            page.locator(".st-key-single_prev_trial button").first
        ).to_be_disabled()
        assert page.errors == []
    finally:
        page.context.close()


def test_the_tour_card_shows_nothing_until_its_stylesheet_applies(app_url, browser):
    """Streamlit draws a markdown block's raw HTML — the card's stylesheet —
    only once it has fetched its HTML renderer, a script of its own. Without
    it, the card must stay clipped to its 1px slot, not show its text and
    buttons inline at the top of the page."""
    blocked = []

    def block(route):
        blocked.append(route.request.url)
        route.abort()

    context = browser.new_context(viewport={"width": 1440, "height": 900})
    other = context.new_page()
    try:
        other.route(re.compile(r"/rehype-raw[^/]*\.js"), block)
        other.goto(app_url)
        _settle(other)
        if not blocked:
            pytest.skip("this Streamlit fetches no separate rehype-raw script")
        other.locator(".st-key-sample_invitation_replay button").click()
        card = other.locator(".st-key-tour_card")
        card.wait_for(state="attached", timeout=30_000)
        assert card.bounding_box()["height"] <= 1
    finally:
        context.close()


def test_the_app_stylesheet_does_not_wait_for_the_markdown_renderer(page):
    """The app's stylesheet is a style-only `st.html`, so it applies without
    the script a markdown block's raw HTML waits for: with that script never
    arriving, the off-screen Data page is still hidden."""
    blocked = []

    def block(route):
        blocked.append(route.request.url)
        route.abort()

    context = page.context.browser.new_context(viewport={"width": 1440, "height": 900})
    other = context.new_page()
    try:
        other.route(re.compile(r"/rehype-raw[^/]*\.js"), block)
        other.goto(page.url)
        _settle(other)
        if not blocked:
            pytest.skip("this Streamlit fetches no separate rehype-raw script")
        hidden = other.locator(".st-key-data_setup_page_offscreen")
        hidden.wait_for(state="attached", timeout=30_000)
        assert hidden.evaluate("el => getComputedStyle(el).display") == "none"
    finally:
        context.close()


def test_the_app_stylesheet_reaches_the_page_rule_for_rule(page):
    """Compacted and passed through `st.html`'s sanitizer, the stylesheet on
    the page holds every rule of the documented one, unchanged."""
    from scanpath_studio.ui.styles import get_app_css

    source = re.sub(r"^\s*<style>|</style>\s*$", "", get_app_css().strip())
    found = page.evaluate(
        """(source) => {
          const norm = (sheet) =>
            [...sheet.cssRules].map((r) => r.cssText.replace(/\\s+/g, " "));
          const live = [...document.querySelectorAll("style")].find((s) =>
            s.textContent.includes(".st-key-data_setup_page_offscreen"));
          const probe = document.createElement("style");
          probe.textContent = source;
          document.head.appendChild(probe);
          const want = norm(probe.sheet);
          probe.remove();
          return {want, got: live ? norm(live.sheet) : null};
        }""",
        source,
    )
    assert found["got"] is not None, "the app stylesheet is not on the page"
    assert found["got"] == found["want"]


def test_no_script_error_reached_the_page(page):
    assert page.errors == []


def _turn_order_labels_on_off_and_on(page, click, chart):
    """Set elapsed-time axes, turn order labels on, undo, redo by hand; return the chart."""
    editor = page.locator(".st-key-plot_editor_tabs")
    editor.get_by_role("tab", name="Axes", exact=True).click()
    _open_select(page, "Axis layout")
    page.get_by_role("option", name="Elapsed time by fixation index").click()
    _settle(page)
    editor.get_by_role("tab", name="Layers", exact=True).click()
    click("plot_menu_fix")
    page.locator('[class*="st-key-_global_show_fixation_index_"] label').click()
    _settle(page)
    # Closing a layer menu reruns the app, which can redraw the figure's
    # frame under a read of it.
    page.keyboard.press("Escape")
    _settle(page)
    first = chart()
    assert first["axes"] == [
        "Fixation order",
        "Time since first trial fixation (s)",
    ]
    assert first["mode"] == "markers+text"
    click("viz_undo")
    assert chart()["mode"] == "markers"
    click("plot_menu_fix")
    page.locator('[class*="st-key-_global_show_fixation_index_"] label').click()
    _settle(page)
    page.keyboard.press("Escape")
    _settle(page)
    assert chart() == first
    assert page.locator(".st-key-viz_redo button").first.is_disabled()
    return first


def _assert_reset_undoes_and_holds(click, switch, chart, first, default, second):
    """Assert a reset undoes, redoes, holds across modes and views, and repeats."""
    click("viz_undo")
    assert chart() == first
    click("viz_redo")
    assert chart() == default
    switch("Essentials")
    assert chart() == default
    click("viz_view_heatmap")
    assert "heatmap colorbar" in chart()["layers"]
    switch("Full")
    click("viz_view_illustration")
    click("single_next_trial")
    click("reset_viz_settings_btn")
    click("reset_viz_confirm")
    reset_second = chart()
    assert reset_second["layers"] == default["layers"]
    assert len(reset_second["points"]) == len(second["points"])
    click("reset_viz_settings_btn")
    click("reset_viz_confirm")
    assert chart() == reset_second


def test_chart_controls_survive_navigation_presets_and_reset(app_url, browser):
    page = _open(browser, f"{app_url}/?ui=full")

    def click(key):
        page.locator(f".st-key-{key} button").first.click()
        _settle(page)

    def switch(mode):
        page.locator(".st-key-ui_mode_switch").get_by_text(mode, exact=True).click()
        _settle(page)

    def chart():
        frame = _plot_frame(page, "single")
        frame.locator("#truescale-single .main-svg").first.wait_for()
        return frame.locator("#truescale-single").evaluate(
            """plot => {
                const fix = plot._fullData.find(t => t.name === "Fixations");
                return {
                    axes: [plot.layout.xaxis.title?.text, plot.layout.yaxis.title?.text],
                    layers: plot.data.map(t => t.name),
                    points: fix ? Array.from(fix.x, (x, i) => [x, fix.y[i]]) : [],
                    mode: fix?.mode,
                };
            }"""
        )

    try:
        default = chart()
        first = _turn_order_labels_on_off_and_on(page, click, chart)

        switch("Essentials")
        assert chart() == first
        click("single_next_trial")
        second = chart()
        assert second["points"] != first["points"]
        click("hidden_note_to_advanced")
        assert chart() == second

        click("viz_view_heatmap")
        heatmap = chart()
        assert "heatmap colorbar" in heatmap["layers"]
        switch("Essentials")
        assert chart() == heatmap
        switch("Full")
        click("viz_view_custom")
        assert chart() == second
        click("single_prev_trial")
        assert chart() == first
        click("reset_viz_settings_btn")
        click("reset_viz_cancel")
        assert chart() == first
        click("reset_viz_settings_btn")
        click("reset_viz_confirm")
        assert chart() == default
        _assert_reset_undoes_and_holds(click, switch, chart, first, default, second)
        assert not page.locator('[data-testid="stException"]').count()
        assert page.errors == []
    finally:
        page.context.close()


@pytest.mark.parametrize(
    ("width", "query", "most_lines"),
    [
        (768, "", 3),
        (900, "", 3),
        (1000, "", 2),
        (1280, "", 2),
        # One-trial rows of three tracks: A's and Compare's B.
        (1000, "&source=synthetic&compare=synthetic:synthetic_2line_demo", 2),
    ],
)
def test_a_narrow_full_window_gives_the_pickers_their_width(
    app_url, browser, width, query, most_lines
):
    """Full mode in a window whose rail leaves the selector row too narrow for
    one line: the row wraps, and the dataset and trial pickers keep their
    floors (`SELECTOR_ROW_FLOORS_REM`) rather than shrinking to a sliver, so
    the dataset's name shows and "Select dataset" stays on one line. The
    scrubber gives way first, so a row takes no more lines than it must."""
    page = _open(browser, f"{app_url}/?ui=full{query}")
    try:
        _check_picker_widths(page, width, most_lines, compare="&compare=" in query)
    finally:
        page.context.close()


def test_one_trial_with_screens_keeps_both_pickers_wide(app_url, browser):
    """Filter each reading to one trial, leaving only its screen navigator."""
    page = _open(
        browser, f"{app_url}/?ui=full&source=demo&compare=l7_183:l7_183_2_2_6_Ele"
    )
    try:
        for target, reader in (("trials", "l37_273"), ("compare", "l7_183")):
            page.locator(f".st-key-iconpop_filter_{target} button").first.click()
            for label, option in (("Text", "2_2_6_Ele"), ("Participant", reader)):
                page.get_by_role("combobox", name=label, exact=True).fill(option)
                page.get_by_role("option", name=option, exact=True).click()
                _settle(page)
            page.keyboard.press("Escape")

        screen_a = page.locator(".st-key-single_screen_id")
        screen_b = page.locator(".st-key-single_compare_screen_id")
        assert screen_a.is_visible() and screen_b.is_visible()
        assert not page.locator(
            ".st-key-single_trial_pos, .st-key-single_compare_pos"
        ).count()
        for width, most_lines in ((700, 3), (1000, 2), (1280, 2), (1440, 1), (1900, 1)):
            _check_picker_widths(page, width, most_lines, compare=True)
            # Both navigators wrap together even though B has fewer buttons.
            assert screen_a.bounding_box()["x"] == pytest.approx(
                screen_b.bounding_box()["x"], abs=1
            ), width
    finally:
        page.context.close()


def _check_picker_widths(page, width, most_lines, *, compare):
    page.set_viewport_size({"width": width, "height": 900})
    _next_frame(page)
    rows = [("data_source_picker", "single_trial_id")]
    if compare:
        rows.append(("cmp_dataset", "single_compare_trial"))
    for dataset, trial in rows:
        boxes = page.evaluate(
            """([dataset, trial]) => {
            const box = el => el.getBoundingClientRect();
            const picker = key => document.querySelector(`.st-key-${key}`);
            const column = key => picker(key).closest('[data-testid="stColumn"]');
            const row = column(dataset).parentElement;
            const rail = document.querySelector('.st-key-scanpath_rail');
            return {
                rem: parseFloat(getComputedStyle(document.documentElement).fontSize),
                rail: box(rail.closest('[data-testid="stColumn"]')).left,
                row: box(row).width,
                right: Math.max(...[...row.children].map(col => box(col).right)),
                lines: new Set([...row.children].map(col => Math.round(box(col).top))).size,
                label: box(picker(dataset).querySelector("label")).height,
                pickers: [dataset, trial].map(key => ({
                    key,
                    width: box(column(key)).width,
                    right: box(picker(key).querySelector('[data-testid="stSelectbox"] [role="group"]')).right,
                })),
            };
        }""",
            [dataset, trial],
        )
        rem = boxes["rem"]
        assert boxes["label"] < 2 * rem, boxes
        for picker, floor in zip(
            boxes["pickers"], SELECTOR_ROW_FLOORS_REM[:2], strict=True
        ):
            assert picker["width"] >= min(floor * rem, boxes["row"]) - 1, boxes
            assert picker["right"] <= boxes["rail"], boxes
        assert boxes["right"] <= boxes["rail"], boxes
        assert boxes["lines"] <= most_lines, boxes
    assert page.errors == []


def test_the_rail_fits_between_the_header_and_the_window_edge(app_url, browser):
    """The rail scrolls on its own, so every control in it is reachable only if
    its box stays on screen: below Streamlit's header, which is drawn over the
    page, and above the window's bottom edge, at the top of the page and with
    the page scrolled to its end. A select near the rail's end, scrolled into
    view, opens on a click."""
    page = _open(browser, f"{app_url}/?ui=full")
    rail = """() => {
        const controls = document.querySelector('.st-key-scanpath_rail');
        const col = controls.closest('[data-testid="stColumn"]');
        const box = col.getBoundingClientRect();
        return {
            sticky: getComputedStyle(col).position === 'sticky',
            scrollable: ['auto', 'scroll'].includes(getComputedStyle(col).overflowY),
            clipped: controls.clientHeight < controls.scrollHeight - 1,
            mask: getComputedStyle(controls).maskImage,
            top: box.top,
            bottom: box.bottom,
            header: document.querySelector('[data-testid="stHeader"]')
                .getBoundingClientRect().bottom,
            window: window.innerHeight,
            scrolls: col.scrollHeight > col.clientHeight,
            page: document.querySelector('[data-testid="stMain"]').scrollTop,
        };
    }"""
    try:
        page.locator(".st-key-plot_editor_tabs").get_by_role(
            "tab", name="Axes", exact=True
        ).click()
        _settle(page)
        at_top = page.evaluate(rail)
        assert at_top["scrolls"], "the rail no longer overflows; pick a taller one"
        page.locator('[data-testid="stMain"]').evaluate(
            "main => { main.scrollTop = main.scrollHeight; }"
        )
        at_end = page.evaluate(rail)
        assert at_end["page"] > 0, "the page no longer scrolls; the check is moot"
        for where in (at_top, at_end):
            assert where["sticky"] and where["scrollable"], where
            assert not where["clipped"] and where["mask"] == "none", where
            assert where["top"] >= where["header"], where
            assert where["bottom"] <= where["window"], where
        page.locator('[data-testid="stMain"]').evaluate(
            "main => { main.scrollTop = 0; }"
        )
        page.locator(".st-key-scanpath_rail").evaluate(
            """rail => {
                const col = rail.closest('[data-testid="stColumn"]');
                col.scrollTop = col.scrollHeight;
            }"""
        )
        _next_frame(page)
        box = page.get_by_role("combobox", name="Axis layout").bounding_box()
        assert box["y"] + box["height"] <= at_top["bottom"], (box, at_top)
        page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.get_by_role("option", name="Elapsed time by fixation index").wait_for()
    finally:
        page.context.close()


def test_the_page_keeps_its_width_whether_or_not_it_scrolls(app_url, pw):
    """The Scanpath view fits its figure to the column's width and the window's
    height, so the page can end within a few pixels of the window's bottom
    edge. Where a scrollbar takes room, a column that narrowed as the page
    started to scroll would shrink the figure until the page fit, which takes
    the scrollbar away, widens the column and grows the figure back, so the
    whole page would shake every frame. The page keeps its scrollbar's room
    whether it scrolls or not, so the column never changes width with it."""
    # Playwright launches with `--hide-scrollbars`; without it, headless
    # Chromium draws Streamlit's thin scrollbar in its own room, as Windows,
    # Linux and a Mac set to always show scroll bars do. The `room` check
    # below fails rather than passes should a browser give it none.
    browser = _launch(pw, ignore_default_args=["--hide-scrollbars"])
    try:
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()
        page.goto(app_url)
        _settle(page)
        frame = _plot_frame(page, "single_anim")
        frame.locator("#truescale-single_anim .main-svg").first.wait_for()
        measure = """() => {
            const main = document.querySelector('[data-testid="stMain"]');
            const plot = [...document.querySelectorAll('iframe')]
                .find(f => f.title === 'Animated scanpath replay');
            return {
                scrolls: main.scrollHeight > main.clientHeight,
                room: main.offsetWidth - main.clientWidth,
                column: main.clientWidth,
                plot: plot.getBoundingClientRect().width,
            };
        }"""
        scrolling = page.evaluate(measure)
        assert scrolling["scrolls"], "the page no longer scrolls; the check is moot"
        assert scrolling["room"] > 0, "the scrollbar takes no room"
        page.locator('[data-testid="stMainBlockContainer"]').evaluate(
            "block => { block.style.height = '200px'; block.style.overflow = 'hidden'; }"
        )
        _next_frame(page)
        _next_frame(page)
        fitting = page.evaluate(measure)
        assert not fitting["scrolls"], "the page still scrolls; the check is moot"
        assert fitting["column"] == scrolling["column"], (scrolling, fitting)
        assert fitting["plot"] == scrolling["plot"], (scrolling, fitting)
    finally:
        browser.close()


def test_simple_opens_on_the_replay_with_its_own_controls(simple_page):
    """A first visit opens in Essentials: the replay draws, the ＋ More list
    opens, the switch shows, and a Full-only rail popover is hidden."""
    page = simple_page
    frame = _plot_frame(page, "single_anim")
    frame.locator("#truescale-single_anim.js-plotly-plot").wait_for(timeout=60_000)
    assert frame.locator("#truescale-single_anim .main-svg").count() >= 1
    assert page.locator(".st-key-tour_grp_ui_mode").first.is_visible()
    assert not page.locator(".st-key-plot_menu_fix").first.is_visible()
    page.locator(".st-key-iconpop_more_picker button").first.click()
    body = page.locator('[data-testid="stPopoverBody"]')
    body.first.wait_for(state="visible", timeout=15_000)
    assert "Switch to Full" in body.first.inner_text()
    page.keyboard.press("Escape")
    assert not page.locator('[data-testid="stException"]').count()
    assert page.errors == []


def test_index_chart_announces_its_visible_fixations_and_axes(app_url, browser):
    url = (
        f"{app_url}/?ui=full&source=synthetic&animate=0&x_field=order_in_trial"
        "&fixclass_short_mode=Hide&fixclass_short_threshold_ms=160"
    )
    page = _open(browser, url)
    try:
        frame = _plot_frame(page, "single")
        iframe = frame.frame_element()
        name = iframe.get_attribute("title") or iframe.get_attribute("aria-label") or ""
        assert "1 fixation shown of 9 recorded" in name
        assert "fixation order" in name.lower() and "vertical" in name.lower()
        assert page.errors == []
    finally:
        page.context.close()


def _save_replay_download(surface, words, fixations, target):
    """Write the replay's self-contained HTML download through ``surface`` to
    ``target``; return the replay figure."""
    from scanpath_studio import api
    from scanpath_studio.dataio.synthetic import PARTICIPANT, TRIAL
    from scanpath_studio.figures import plots
    from scanpath_studio.ui import tabs

    options = dict(autoplay=False, anim_grid_step_ms=100)
    if surface == "api":
        figure = api.animate_scanpath(words, fixations, PARTICIPANT, TRIAL, **options)
        api.save_figure(figure, target)
    else:
        figure, _ = plots.build_scanpath_replay(
            words,
            fixations,
            compact=True,
            canvas_width=800,
            canvas_height=600,
            base_font_size=16,
            **options,
        )
        view = tabs._ReplayView.from_figure(
            figure, plot_key="browser", download_name="reading", signature="test"
        )
        target.write_text(
            tabs._replay_page_html(view, self_contained=True), encoding="utf-8"
        )
    return figure


@pytest.mark.parametrize("surface", ["api", "app"])
def test_saved_replay_steps_and_scrubs_between_recorded_onsets(
    browser, tmp_path, surface
):
    """Press the shared transport buttons on a real, self-contained HTML download."""
    from functools import partial
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    from scanpath_studio.dataio.synthetic import load_synthetic_data

    words, fixations = load_synthetic_data()
    fixations = fixations.iloc[:4].assign(
        timestamp_ms=[0, 30, 60, 220],
        duration_ms=[10, 18, 100, 50],
        word_id=[0, 0, 1, 2],
    )
    target = tmp_path / "replay.html"
    figure = _save_replay_download(surface, words, fixations, target)
    group = figure.layout.meta["scanpath_fixation_steps"][0]
    current = int(figure.frames[0].traces[group["current"]])
    handler = partial(SimpleHTTPRequestHandler, directory=tmp_path)
    with (
        ThreadingHTTPServer(("127.0.0.1", 0), handler) as server,
        browser.new_context() as context,
    ):
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/replay.html")

            # Compact app pages and full Python figures both seek without retaining
            # a second copy of the replay in Plotly's named frame registry.
            def registered_frames():
                return page.locator(".js-plotly-plot").evaluate(
                    "gd => gd._transitionData?._frames?.length || 0"
                )

            def expect_point(x):
                page.wait_for_function(
                    "([i,x]) => document.querySelector('.js-plotly-plot')._fullData[i].x[0] === x",
                    arg=[current, float(x)],
                    timeout=5000,
                )

            assert registered_frames() == 0
            for button, number, x, duration, word in (
                ("Next fixation", 2, 135, 18, "The"),
                ("Next fixation", 3, 225, 100, "cat"),
                ("Previous fixation", 2, 135, 18, "The"),
            ):
                page.get_by_role("button", name=button).click()
                expect_point(x)
                detail = page.get_by_role("status").inner_text()
                assert (
                    f"Fixation {number}" in detail
                    and f"duration {duration} ms" in detail
                    and word in detail
                )
            page.get_by_role("slider", name="Replay time").press("End")
            expect_point(325)
            # The end shows the fourth fixation; Previous goes to the third.
            page.get_by_role("button", name="Previous fixation").click()
            expect_point(225)
            assert "onset 60 ms" in page.get_by_role("status").inner_text()
            # A burst of seeks lands on the last one without a rejected promise.
            _seek_burst(page.get_by_role("slider", name="Replay time"))
            expect_point(fixations.iloc[0]["x"])
            sync_api.expect(
                page.get_by_role("slider", name="Replay time")
            ).to_have_value("0")
            assert registered_frames() == 0
            assert _unhandled_rejections(page) == []
            assert errors == []
        finally:
            server.shutdown()
            thread.join()


def test_packed_replay_with_native_plotly_controls(browser, tmp_path):
    """The docs keep Plotly's slider and buttons on the packed replay."""
    import plotly.io as pio

    from scanpath_studio.dataio.synthetic import load_synthetic_data
    from scanpath_studio.figures import plots

    words, fixations = load_synthetic_data()
    figure, _ = plots.build_scanpath_replay(
        words,
        fixations,
        autoplay=False,
        anim_grid_step_ms=100,
        canvas_width=800,
        canvas_height=600,
        base_font_size=16,
    )
    data, player = plots.replay_page(figure, toolbar=False)
    path = tmp_path / "native.html"
    pio.write_html(data, path, validate=False, post_script=player)
    group = figure.layout.meta["scanpath_fixation_steps"][0]
    current = int(figure.frames[0].traces[group["current"]])
    last = len(figure.frames) - 1
    with browser.new_context() as context:
        page = context.new_page()
        page.goto(path.as_uri())

        def expect_frame(index):
            frame = figure.frames[index]
            x = frame.data[list(frame.traces).index(current)].x[0]
            page.wait_for_function(
                """([index, current, x]) => {
                  const gd = document.querySelector('.js-plotly-plot');
                  return gd.layout.sliders[0].active === index && gd._fullData[current].x[0] === x;
                }""",
                arg=[index, current, float(x)],
            )

        rail = page.locator(".slider-rail-rect")
        box = rail.bounding_box()
        page.mouse.click(box["x"] + box["width"] - 1, box["y"] + box["height"] / 2)
        expect_frame(last)
        page.locator(".updatemenu-button").filter(has_text="Restart").click()
        expect_frame(0)
        page.locator(".updatemenu-button").filter(has_text="Play").click()
        expect_frame(last)
        assert (
            page.locator(".js-plotly-plot").evaluate(
                "gd => gd._transitionData._frames.length"
            )
            == 0
        )


def test_mixed_script_passage_keeps_each_label_in_its_box_in_html_and_svg(
    browser, tmp_path
):
    from scanpath_studio.api import save_figure
    from tests.test_mixed_script_reading import mixed_script_figure

    figure, words, _ = mixed_script_figure()
    labels = words.text.tolist()
    target = tmp_path / "passage.html"
    save_figure(figure, target)
    # Inspect the glyph boxes in the Plotly figure and in the saved, standalone vector.
    inspect = """labels => {
        const boxes = [...document.querySelectorAll('.shapelayer path')]
            .map(p => p.getBoundingClientRect());
        return labels.map(label => {
            const node = [...document.querySelectorAll('.textpoint text')].find(el =>
                el.textContent.replace(/[\u2067\u2069]/g, '') === label);
            if (!node) return false;
            const b = node.getBoundingClientRect();
            return b.width > 0 && b.height > 0 && boxes.some(rect =>
                b.x >= rect.x - 1 && b.right <= rect.right + 1 &&
                b.y >= rect.y - 1 && b.bottom <= rect.bottom + 1);
        });
    }"""
    with browser.new_context() as context:
        page = context.new_page()
        page.goto(target.as_uri())
        page.wait_for_selector(".textpoint text")
        assert dict(zip(labels, page.evaluate(inspect, labels))) == dict.fromkeys(
            labels, True
        )
        vector = page.evaluate("""async () => {
            const gd = document.querySelector('.js-plotly-plot');
            const url = await Plotly.toImage(gd, {format: 'svg', width: gd.layout.width, height: gd.layout.height});
            return decodeURIComponent(url.slice(url.indexOf(',') + 1));
        }""")
        page.set_content(vector)
        assert dict(zip(labels, page.evaluate(inspect, labels))) == dict.fromkeys(
            labels, True
        )


@pytest.mark.parametrize("mode", ["essentials", "full"])
def test_clicking_a_fixation_keeps_the_trial_tabs_available(app_url, browser, mode):
    with browser.new_context() as context:
        page = context.new_page()
        page.goto(f"{app_url}/?ui={mode}&source=synthetic&animate=0")
        _settle(page)
        _dismiss_sample_invitation(page)
        assert not page.locator('[data-testid="stException"]').count()
        frame = _plot_frame(page, "single")
        uid = frame.evaluate(
            """document.getElementById('truescale-single')._fullData.find(t => t.name === 'Fixations').uid"""
        )
        frame.locator(f".trace{uid} .point").nth(6).click(force=True)
        _settle(page)
        sync_api.expect(
            page.get_by_text("Inspect a fixation", exact=True)
        ).to_have_count(0)
        sync_api.expect(
            page.get_by_role("tab", name=re.compile("Export"))
        ).to_be_visible()


def test_live_comparison_exports_a_physical_svg_and_reopenable_panel_settings(
    app_url, browser
):
    import json
    import xml.etree.ElementTree as ET

    from scanpath_studio.figures.animation_export import chrome_available

    if not chrome_available():
        pytest.skip("native SVG renderer is unavailable")
    with browser.new_context(accept_downloads=True) as context:
        page = context.new_page()
        page.goto(
            f"{app_url}/?ui=full&source=synthetic&compare=synthetic:synthetic_2line_demo&cmp_layout=Side+by+side"
        )
        _settle(page)
        _dismiss_sample_invitation(page)
        page.get_by_role("tab", name=re.compile("Export")).click()
        page.get_by_text("Manuscript panel proof", exact=True).click()
        page.get_by_text(re.compile("Stimulus words · .* pt")).wait_for()
        _settle(page)
        assert not page.locator('[data-testid="stException"]').count()
        with page.expect_download() as download:
            page.get_by_role("button", name="Save panel settings", exact=True).click()
        config = json.loads(download.value.path().read_text())
        assert config["selection"]["participant_id"] == "synthetic"
        assert config["selection"]["compared"][0]["participant_id"] == "synthetic"
        assert config["mode"] == "comparison"
        page.get_by_role("button", name="Prepare manuscript SVG", exact=True).click()
        with page.expect_download(timeout=60000) as download:
            page.get_by_role(
                "button", name="Download manuscript SVG", exact=True
            ).click(timeout=60000)
        root = ET.parse(download.value.path()).getroot()
        assert root.get("width") == f"{config['export']['width']:g}mm"
        assert "A · " in "".join(root.itertext()) and "B · " in "".join(root.itertext())


def test_upload_blocker_focuses_its_field_and_a_time_shows_its_conversions(
    app_url, browser
):
    page = _open(browser, f"{app_url}/?ui=full")
    try:
        upload = page.locator(".st-key-col_map_fix_upload input[type=file]")
        page.locator(".st-key-add_dataset_menu button").first.click()
        page.get_by_role("button", name="Import files", exact=True).click()
        _settle(page)
        upload.set_input_files(
            {
                "name": "pilot.csv",
                "mimeType": "text/csv",
                "buffer": b"participant_id,reading,x,y,looking [s]\np1,t1,20,30,0.12\np1,t1,23,35,0.245\n",
            }
        )
        field = page.locator(".st-key-col_map_fix_trial_cell input:not([type=hidden])")
        field.wait_for()
        _settle(page)
        page.get_by_role("button", name="Add dataset", exact=True).click()
        # The blocker can show before the rerun that drew it ends; a later
        # delta of that rerun redraws the combobox and closes a menu the
        # keyboard opened, so follow the link only once the app is idle.
        _settle(page)
        blocker = page.get_by_role("link", name="missing Trial ID")
        blocker.focus()
        blocker.press("Enter")
        sync_api.expect(field).to_be_focused()
        # The blocker moves focus to the combobox. Open its menu with the
        # keyboard before filtering, just as a reader following the link can.
        field.press("ArrowDown")
        sync_api.expect(field).to_have_attribute("aria-expanded", "true")
        field.fill("reading")
        page.get_by_role("option", name="reading", exact=True).click()
        blocker.wait_for(state="detached")
        # A time column in seconds says so under the field, with a value read
        # in milliseconds, as it maps.
        duration = page.locator(
            ".st-key-col_map_fix_duration_cell input:not([type=hidden])"
        )
        duration.click()
        duration.fill("looking")
        page.get_by_role("option", name="looking [s]", exact=True).click()
        page.get_by_text("In seconds, detected: 0.12 → 120 ms", exact=False).wait_for()
    finally:
        page.context.close()


def test_reduced_motion_keeps_a_steady_tour_target_as_the_keyboard_advances(
    app_url, browser
):
    with browser.new_context(reduced_motion="reduce") as context:
        page = context.new_page()
        page.goto(f"{app_url}/?ui=full")
        # The tour's first card is a welcome with nothing to point at.
        for key, target in (
            ("sample_invitation_replay", None),
            ("tour_sp_next", "plot"),
            ("tour_sp_next", "trial_picker"),
        ):
            action = page.locator(f".st-key-{key} button")
            action.focus()
            action.press("Enter")
            if target is None:
                page.get_by_text("Step 1 of", exact=False).wait_for(timeout=60000)
                continue
            page.wait_for_function(
                """selector => {
                    const el = document.querySelector(selector);
                    if (!el || !el.getBoundingClientRect().width) return false;
                    const style = getComputedStyle(el);
                    return style.outlineStyle === "solid"
                        && parseFloat(style.outlineWidth) >= 2
                        && style.animationName === "none";
                }""",
                arg=f".st-key-tour_grp_{target}",
                timeout=60000,
            )


def test_prepare_single_figure_keeps_draft_when_opening_a_saved_figure(
    app_url, browser
):
    import json

    import plotly.graph_objects as go

    from scanpath_studio.api import publication_figure

    page = _open(browser, f"{app_url}/?ui=full&prepare=1")
    try:
        editor = page.frame_locator('iframe[title="Publication figure workspace"]')
        editor.locator("#sheet > svg").wait_for()
        editor.get_by_role("button", name="Download PNG", exact=True).wait_for()
        assert not editor.get_by_label("Width (mm)", exact=True).count()
        assert not editor.get_by_role("button", name="Replay clip").count()

        def click(label):
            editor.get_by_role("button", name=label, exact=True).click()

        click("Caption and description")
        editor.get_by_label("Caption", exact=True).fill("Close reading")
        editor.get_by_label("Caption", exact=True).press("Tab")
        click("Save or open")
        saved = publication_figure(go.Figure(go.Bar(y=[2, 4])), name="Chart")
        editor.locator("#upload").set_input_files(
            {
                "name": "chart.json",
                "mimeType": "application/json",
                "buffer": json.dumps(saved).encode(),
            }
        )
        editor.locator("#figure-name").filter(has_text="Chart").wait_for()
        assert not editor.get_by_role("button", name="Label events").count()
        click("Save or open")
        click("Return to starting figure")
        click("Caption and description")
        assert (
            editor.get_by_label("Caption", exact=True).input_value() == "Close reading"
        )
        assert not page.errors
    finally:
        page.context.close()


def test_the_saccade_type_legend_has_its_menu_and_stacks_in_the_editor(
    app_url, browser
):
    """The types' legend is a Plotly legend of its own, which the right-click
    menu and the editor's Stacked arrangement reach like the default one."""
    page = _open(browser, f"{app_url}/?ui=full&prepare=1&saccade_color_mode=By type")
    try:
        frame = _plot_frame(page, "single")
        types = frame.locator("#truescale-single .legend3")
        types.get_by_text("Forward", exact=True).click(button="right", force=True)
        page.get_by_role("menu", name="Legend", exact=True).wait_for()
        page.keyboard.press("Escape")

        editor = page.frame_locator('iframe[title="Publication figure workspace"]')
        row = editor.locator("#sheet .legend3")
        row.wait_for()
        editor.get_by_role("button", name="Legend", exact=True).click()
        editor.get_by_label("Arrangement", exact=True).select_option("Stacked")
        row.wait_for(state="detached")
        box = editor.locator("#sheet .legend .bg").bounding_box()
        entries = editor.locator("#sheet .legend .traces")
        assert entries.count() > 3
        assert box["height"] > 3 * entries.first.bounding_box()["height"]
        assert not page.errors
    finally:
        page.context.close()


def test_a_figure_saved_in_the_editor_joins_the_open_saved_figures(app_url, browser):
    """Saving lists the figure under Export → Saved figures at once, and a press
    there opens it."""
    page = _open(browser, f"{app_url}/?ui=full&prepare=1")
    try:
        frames = 'iframe[title="Publication figure workspace"]'
        editor = page.frame_locator(f".st-key-prepare_figure_scanpath {frames}")
        editor.locator("#sheet > svg").wait_for()
        page.locator(".st-key-saved_figures summary").click()
        saved = page.frame_locator(f".st-key-saved_figures {frames}")
        saved.get_by_text(
            "Figures you save on this device will appear here."
        ).wait_for()

        editor.get_by_role("button", name="Save or open", exact=True).click()
        editor.get_by_label("Figure name", exact=True).fill("Canal draft")
        editor.get_by_label("Figure name", exact=True).press("Tab")
        editor.get_by_role("button", name="Save on this device", exact=True).click()

        saved.get_by_role("button", name="Canal draft").click()
        saved.locator("#figure-name").filter(has_text="Canal draft").wait_for()
        saved.locator("#sheet > svg").wait_for()
        assert not page.errors
    finally:
        page.context.close()


def test_prepare_figure_picks_a_file_format_in_one_press(app_url, browser):
    """The file formats are a row of buttons, all in view, not a browser
    select; a press keeps focus on the button it pressed."""
    page = _open(browser, f"{app_url}/?ui=full&prepare=1")
    try:
        editor = page.frame_locator('iframe[title="Publication figure workspace"]')
        editor.locator("#sheet > svg").wait_for()
        assert not editor.locator("select[aria-label='File format']").count()
        formats = editor.get_by_role("group", name="File format", exact=True)
        assert formats.get_by_role("button").all_text_contents() == [
            "PNG",
            "SVG",
            "PDF",
            "TIFF",
            "HTML",
        ]
        svg = editor.get_by_role("button", name="File format: SVG", exact=True)
        svg.click()
        editor.get_by_role("button", name="Download SVG", exact=True).wait_for()
        svg = editor.get_by_role("button", name="File format: SVG", exact=True)
        assert svg.get_attribute("aria-pressed") == "true"
        png = editor.get_by_role("button", name="File format: PNG", exact=True)
        assert png.get_attribute("aria-pressed") == "false"
        assert editor.locator(":focus").get_attribute("aria-label") == (
            "File format: SVG"
        )
        assert not page.errors
    finally:
        page.context.close()


def _fixation_field(page, order, name):
    """The ``name`` field in the table row of the ``order``-th fixation."""
    row = page.get_by_role("row", name=f"Fixation {order}", exact=True)
    return row.get_by_label(name, exact=True)


def _fixation_word(page, order):
    """The word the table says the ``order``-th fixation is on."""
    row = page.get_by_role("row", name=f"Fixation {order}", exact=True)
    return row.locator(".word")


def _word_field(page, word_id, name):
    page.get_by_role("tab", name="Words", exact=True).click()
    row = page.get_by_role("row", name=re.compile(rf"^Word {word_id},"))
    return row.get_by_label(name, exact=True)


def _shows(field, value):
    sync_api.expect(field).to_have_value(str(value))


def _marker_center(marker):
    box = marker.bounding_box()
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


def _drag(page, item, dx, dy, *, hold_ms=0):
    """Drag ``item`` by mouse, first holding still for ``hold_ms``."""
    x, y = _marker_center(item)
    page.mouse.move(x, y)
    page.mouse.down()
    page.wait_for_timeout(hold_ms)
    page.mouse.move(x + dx, y + dy, steps=4)
    page.mouse.up()


def _touch(page, kind, *place):
    page.touch_session.send(
        "Input.dispatchTouchEvent",
        {"type": kind, "touchPoints": [dict(zip("xy", place))] if place else []},
    )


def _hold_by_touch(page, item):
    # Playwright's tap releases immediately. Send the press and release separately.
    page.touch_session = page.context.new_cdp_session(page)
    page.touch_session.send("Emulation.setTouchEmulationEnabled", {"enabled": True})
    x, y = _marker_center(item)
    _touch(page, "touchStart", x, y)
    # Longer than the hold that opens a menu or times a new fixation.
    page.wait_for_timeout(500)
    return x, y


def test_the_draw_canvas_says_what_comes_first(app_url, browser):
    """A blank page supports free drawing. Words and fixations each change
    the guidance, and an empty path returns to Draw mode."""
    page = _open(browser, f"{app_url}/?ui=full")
    try:
        page.locator(".st-key-add_dataset_menu button").first.click()
        page.locator(".st-key-add_manual_dataset_btn").get_by_role(
            "button", name="Draw a scanpath", exact=True
        ).click()
        _settle(page)
        empty = page.get_by_text("Click anywhere to place your first fixation")
        empty.wait_for()
        canvas = page.locator(".authoring-canvas")
        canvas.click(position={"x": 100, "y": 100})
        page.get_by_text("1 fixation · 220 ms").wait_for()
        assert not empty.is_visible()
        page.get_by_role("button", name="Select & move").click()
        page.get_by_role("button", name="Delete fixation 1").click()
        empty.wait_for()
        # The app redraws the text field once it hears of the deletion.
        _settle(page)
        draw = page.get_by_role("button", name="Draw", exact=True)
        assert draw.get_attribute("aria-pressed") == "true"
        page.get_by_role("textbox", name="Stimulus text").fill("The quick brown fox.")
        page.get_by_role("textbox", name="Stimulus text").press("Control+Enter")
        _settle(page)
        page.get_by_text("Click a word to place your first fixation").wait_for()
        assert not empty.is_visible()
        zoom = page.get_by_role("group", name="Zoom")
        zoom.get_by_role("button", name="150%").click()
        assert (
            zoom.get_by_role("button", name="150%").get_attribute("aria-pressed")
            == "true"
        )
        fit = zoom.get_by_role("button", name="Fit")
        assert fit.get_attribute("aria-pressed") == "false"
        assert page.get_by_role("button", name="✕ Close").count() == 1
        # Fixations kept after the text is cleared are content: no message
        # over them.
        page.locator(".authoring-canvas .word-box").nth(2).click()
        sync_api.expect(_fixation_word(page, 1)).to_have_text("brown")
        _settle(page)
        page.get_by_role("textbox", name="Stimulus text").fill("")
        page.get_by_role("textbox", name="Stimulus text").press("Control+Enter")
        _settle(page)
        assert page.locator(".authoring-canvas .fixation").count()
        sync_api.expect(_fixation_word(page, 1)).to_have_text("–")
        assert not empty.is_visible()
        assert not page.errors
    finally:
        page.context.close()


def test_drawing_by_keyboard_and_editing_in_the_table(app_url, browser):
    """Place a visit by keyboard, then give it another place and duration."""
    page = _open(browser, f"{app_url}/?source=author")
    try:
        page.get_by_role("button", name="Try a sentence").click()
        words = page.locator(".authoring-canvas .word-box")
        words.first.press("ArrowRight")
        sync_api.expect(words.nth(1)).to_be_focused()
        page.keyboard.press("Enter")
        marker = page.locator(".authoring-canvas .fixation.selected")
        marker.wait_for()
        sync_api.expect(words.nth(1)).to_be_focused()
        sync_api.expect(_fixation_word(page, 1)).to_have_text("small")
        x = _fixation_field(page, 1, "X")
        x.fill("80")
        x.press("Enter")
        sync_api.expect(_fixation_word(page, 1)).to_have_text("A")
        sync_api.expect(marker).to_have_accessible_name("1. A · 220 ms")
        duration = _fixation_field(page, 1, "Duration (ms)")
        duration.fill("400")
        duration.press("Tab")
        page.get_by_text("1 fixation · 400 ms").wait_for()
        page.get_by_role("button", name="Clear fixations").click()
        page.get_by_text("0 fixations", exact=True).wait_for()
        page.get_by_role("button", name="Undo", exact=True).click()
        page.get_by_text("1 fixation · 400 ms").wait_for()
        assert not page.errors
    finally:
        page.context.close()


@pytest.fixture
def drawing_page(app_url, browser):
    """Start directly in Draw, with the second of two fixations selected."""
    page = _open(browser, f"{app_url}/?source=author")
    try:
        page.get_by_role("button", name="Try a sentence").click()
        canvas = page.locator(".authoring-canvas")
        for index in range(2):
            canvas.locator(".word-box").nth(index).click()
            canvas.locator(f'.selected[data-fixation-id="{index + 1}"]').wait_for()
        yield page
        assert not page.errors
    finally:
        page.context.close()


def test_draw_canvas_fixation_menu_preserves_selection_until_a_pick(drawing_page):
    page = drawing_page
    canvas = page.locator(".authoring-canvas")
    first = canvas.locator('.fixation[data-fixation-id="1"]')
    menu = page.get_by_role("menu", name="Fixation 1 · 220 ms", exact=True)
    for mode in ("Draw", "Select & move"):
        page.get_by_role("button", name=mode, exact=True).click()
        first.click(button="right")
        menu.wait_for()
        canvas.click(position={"x": 20, "y": 20})
        menu.wait_for(state="hidden")
        _settle(page)
        assert canvas.locator(".fixation").count() == 2
        assert canvas.locator(".selected").get_attribute("data-fixation-id") == "2"

    first.press("Shift+F10")
    menu.wait_for()
    page.keyboard.press("Escape")
    sync_api.expect(first).to_be_focused()
    first.click(button="right")
    menu.get_by_role("menuitem", name="Edit duration…", exact=True).click()
    sync_api.expect(_fixation_field(page, 1, "Duration (ms)")).to_be_focused()
    first.click(button="right")
    menu.get_by_role("menuitem", name="Delete fixation", exact=True).click()
    first.wait_for(state="detached")
    page.get_by_role("button", name="Undo", exact=True).click()
    first.wait_for()


def test_draw_canvas_word_and_empty_space_menus(drawing_page):
    page = drawing_page
    canvas = page.locator(".authoring-canvas")
    marker = canvas.locator('.fixation[data-fixation-id="2"]')
    position = marker.get_attribute("cx"), marker.get_attribute("cy")
    word = canvas.locator(".word-label").nth(2).text_content()
    canvas.locator(".word-box").nth(2).click(button="right")
    menu = page.get_by_role("menu", name=f"Word “{word}”", exact=True)
    menu.get_by_role("menuitem", name="Assign fixation 2 to this word").click()
    sync_api.expect(_fixation_word(page, 2)).to_have_text("bird")
    assert (marker.get_attribute("cx"), marker.get_attribute("cy")) == position
    assert canvas.locator(".assigned").get_attribute("data-word-id") == "3"

    page.get_by_role("button", name="Select & move").click()
    canvas.click(button="right", position={"x": 20, "y": 20})
    menu = page.get_by_role("menu", name="Drawing area", exact=True)
    menu.get_by_role("menuitem", name="Add fixation here").click()
    canvas.locator('.selected[data-fixation-id="3"]').wait_for()
    sync_api.expect(_fixation_word(page, 3)).to_have_text("–")


@pytest.mark.parametrize("with_words", [False, True], ids=["blank", "word"])
def test_draw_canvas_hold_and_drag_places_one_fixation_at_press(
    app_url, browser, with_words
):
    page = _open(browser, f"{app_url}/?source=author")
    try:
        canvas = page.locator(".authoring-canvas")
        words = canvas.locator(".word-box")
        if with_words:
            page.get_by_role("button", name="Try a sentence").click()
            words.nth(2).wait_for()
            x, y = _marker_center(words.first)
            end_x, _ = _marker_center(words.nth(2))
        else:
            assert page.get_by_role("textbox", name="Stimulus text").input_value() == ""
            box = canvas.bounding_box()
            x, y = box["x"] + 140, box["y"] + 100
            end_x = x + 60
        x, y = round(x), round(y)
        box = canvas.bounding_box()
        pressed = x - box["x"], y - box["y"]
        page.mouse.move(x, y)
        page.mouse.down()
        # Small hand movements during the hold should neither cancel nor move it.
        page.mouse.move(x + 5, y)
        preview = page.locator(".duration-popover strong")
        sync_api.expect(preview).to_have_text("220 ms")
        page.mouse.move(end_x, y, steps=6)
        sync_api.expect(preview).not_to_have_text("220 ms")
        adjusted = preview.inner_text().removesuffix(" ms")
        assert float(adjusted) > 220
        page.mouse.up()

        _shows(_fixation_field(page, 1, "Duration (ms)"), adjusted)
        marker = canvas.locator(".fixation")
        sync_api.expect(marker).to_have_count(1)
        box = canvas.bounding_box()
        cx, cy = _marker_center(marker)
        assert (cx - box["x"], cy - box["y"]) == pytest.approx(pressed, abs=1)
        sync_api.expect(_fixation_word(page, 1)).to_have_text(
            "A" if with_words else "–"
        )
        assert not page.errors
    finally:
        page.context.close()


@pytest.mark.parametrize("mode", ["Draw", "Select & move"])
@pytest.mark.parametrize("hold_ms", [0, 400], ids=["at-once", "after-a-pause"])
def test_draw_canvas_dragging_a_fixation_always_moves_it(drawing_page, mode, hold_ms):
    """However long it is held first, and also while the app is still busy with
    the drag before."""
    page = drawing_page
    page.get_by_role("button", name=mode, exact=True).click()
    canvas = page.locator(".authoring-canvas")
    boxes = canvas.locator(".word-box")
    first = canvas.locator('.fixation[data-fixation-id="1"]')
    second = canvas.locator('.fixation[data-fixation-id="2"]')
    third_word = _marker_center(boxes.nth(2))
    x, y = _marker_center(first)
    _drag(page, first, third_word[0] - x, third_word[1] - y, hold_ms=hold_ms)
    _drag(page, second, 0, 90, hold_ms=hold_ms)
    placed = [_marker_center(marker) for marker in (first, second)]
    assert placed[0] == pytest.approx(third_word, abs=1)
    _settle(page)
    # The word a fixation counts towards is the one it now lies on.
    sync_api.expect(_fixation_word(page, 1)).to_have_text("bird")
    sync_api.expect(_fixation_word(page, 2)).to_have_text("–")
    for order in (1, 2):
        _shows(_fixation_field(page, order, "Duration (ms)"), 220)
        for side in ("X", "Y"):
            assert _fixation_field(page, order, side).input_value().isdigit()
    for marker, place in zip((first, second), placed, strict=True):
        assert _marker_center(marker) == pytest.approx(place, abs=1)
    assert canvas.locator(".fixation").count() == 2
    page.get_by_role("button", name="Undo", exact=True).click()
    sync_api.expect(_fixation_word(page, 2)).to_have_text("small")
    sync_api.expect(_fixation_word(page, 1)).to_have_text("bird")


def test_draw_canvas_duration_goes_to_the_fixation_added_after_an_undo(drawing_page):
    page = drawing_page
    canvas = page.locator(".authoring-canvas")
    page.get_by_role("button", name="Delete fixation 2").click()
    page.get_by_role("button", name="Undo", exact=True).click()
    box = canvas.bounding_box()
    page.mouse.click(box["x"] + 200, box["y"] + box["height"] - 60)
    _drag(page, page.locator(".handle.duration"), 50, 0)
    _settle(page)
    durations = [_fixation_field(page, n, "Duration (ms)") for n in (1, 2, 3)]
    for field, ms in zip(durations, (220, 220, 320), strict=True):
        _shows(field, ms)


@pytest.mark.parametrize("mode", ["Draw", "Select & move"])
def test_draw_canvas_handle_changes_the_selected_fixations_duration(drawing_page, mode):
    page = drawing_page
    page.get_by_role("button", name=mode, exact=True).click()
    second = page.locator('.fixation[data-fixation-id="2"]')
    handle = page.locator(".handle.duration")
    place, width = _marker_center(second), second.bounding_box()["width"]
    _drag(page, handle, 50, 0)
    _shows(_fixation_field(page, 2, "Duration (ms)"), 320)
    page.get_by_text("2 fixations · 540 ms").wait_for()
    assert second.bounding_box()["width"] > width
    assert _marker_center(second) == pytest.approx(place, abs=1)
    # Escape puts it back, and the next drag starts from what it is now.
    x, y = _marker_center(handle)
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 40, y, steps=3)
    sync_api.expect(page.locator(".duration-popover strong")).to_have_text("400 ms")
    page.keyboard.press("Escape")
    page.mouse.up()
    _shows(_fixation_field(page, 2, "Duration (ms)"), 320)
    _drag(page, handle, -60, 0)
    _shows(_fixation_field(page, 2, "Duration (ms)"), 200)
    _settle(page)
    _shows(_fixation_field(page, 2, "Duration (ms)"), 200)
    assert page.locator(".fixation").count() == 2


def test_draw_canvas_word_box_is_resized_by_its_corner(drawing_page):
    page = drawing_page
    page.get_by_role("button", name="Select & move").click()
    word = page.locator('.word-box[data-word-id="3"]')
    word.click()
    before = word.bounding_box()
    _drag(page, page.locator('[data-corner="left bottom"]'), -10, 30)
    after = word.bounding_box()
    assert after["x"] == pytest.approx(before["x"] - 10, abs=1)
    assert after["height"] == pytest.approx(before["height"] + 30, abs=1)
    for side in ("Left", "Bottom"):
        assert _word_field(page, 3, side).input_value().isdigit()
    # The opposite corner stays.
    _shows(_word_field(page, 3, "Right"), 239)
    _shows(_word_field(page, 3, "Top"), 70)
    _settle(page)
    assert word.bounding_box() == pytest.approx(after, abs=1)


def test_draw_canvas_quick_clicks_all_place_a_fixation(drawing_page):
    page = drawing_page
    canvas = page.locator(".authoring-canvas")
    box = canvas.bounding_box()
    for index in range(5):
        page.mouse.click(box["x"] + 60 + 60 * index, box["y"] + box["height"] - 40)
    _settle(page)
    sync_api.expect(canvas.locator(".fixation")).to_have_count(7)
    for _ in range(5):
        page.get_by_role("button", name="Undo", exact=True).click()
    sync_api.expect(canvas.locator(".fixation")).to_have_count(2)


def test_draw_canvas_escape_puts_a_dragged_fixation_back(drawing_page):
    page = drawing_page
    first = page.locator('.fixation[data-fixation-id="1"]')
    place = _marker_center(first)
    page.mouse.move(*place)
    page.mouse.down()
    page.mouse.move(place[0] + 60, place[1] + 40, steps=3)
    assert _marker_center(first) != place
    page.keyboard.press("Escape")
    assert _marker_center(first) == pytest.approx(place, abs=1)
    page.mouse.up()
    _settle(page)
    assert _marker_center(first) == pytest.approx(place, abs=1)


def test_draw_canvas_words_can_be_moved_and_put_back(drawing_page):
    page = drawing_page
    canvas = page.locator(".authoring-canvas")
    word = canvas.locator('.word-box[data-word-id="2"]')
    page.get_by_role("button", name="Select & move").click()
    start = word.bounding_box()
    # By its edge: a fixation lies on its middle.
    page.mouse.move(start["x"] + 4, start["y"] + 4)
    page.mouse.down()
    page.mouse.move(start["x"] + 4, start["y"] + 84, steps=4)
    page.mouse.up()
    assert word.bounding_box()["y"] == pytest.approx(start["y"] + 80, abs=1)
    _settle(page)
    # The fixation stayed, and nothing is under it any more.
    page.get_by_role("tab", name="Fixations", exact=True).click()
    sync_api.expect(_fixation_word(page, 2)).to_have_text("–")
    right = _word_field(page, 2, "Right")
    right.fill("500")
    right.press("Enter")
    sync_api.expect(word).to_have_attribute("width", "391")
    # Off the canvas is refused, also when the edge is there already.
    left = _word_field(page, 2, "Left")
    for _ in range(2):
        left.fill("-50")
        left.press("Enter")
        _shows(left, 0)
    page.get_by_role("button", name="Reset word boxes").click()
    sync_api.expect(word).not_to_have_attribute("x", "0")
    assert word.bounding_box() == pytest.approx(start, abs=1)
    page.get_by_role("tab", name="Fixations", exact=True).click()
    sync_api.expect(_fixation_word(page, 2)).to_have_text("small")


def test_draw_canvas_touch_times_a_new_fixation_then_taps_again(drawing_page):
    page = drawing_page
    canvas = page.locator(".authoring-canvas")
    x, y = _hold_by_touch(page, canvas)
    page.locator(".duration-popover").wait_for()
    _touch(page, "touchMove", x, y + 50)
    sync_api.expect(page.locator(".duration-popover strong")).to_have_text("120 ms")
    _touch(page, "touchEnd")
    _shows(_fixation_field(page, 3, "Duration (ms)"), 120)
    sync_api.expect(canvas.locator(".fixation")).to_have_count(3)
    sync_api.expect(_fixation_word(page, 3)).to_have_text("–")
    assert not page.get_by_role("menu").is_visible()
    # A listener left over from the drag would swallow this ordinary tap.
    _touch(page, "touchStart", x + 80, y)
    _touch(page, "touchEnd")
    sync_api.expect(canvas.locator(".fixation")).to_have_count(4)
    _shows(_fixation_field(page, 4, "Duration (ms)"), 220)


def test_draw_canvas_touch_opens_a_menu_or_moves_the_fixation(drawing_page):
    page = drawing_page
    page.get_by_role("button", name="Select & move").click()
    first = page.locator('.fixation[data-fixation-id="1"]')
    x, y = _hold_by_touch(page, first)
    menu = page.get_by_role("menu", name="Fixation 1 · 220 ms", exact=True)
    assert not menu.is_visible()
    _touch(page, "touchEnd")
    menu.wait_for()
    page.keyboard.press("Escape")
    sync_api.expect(first).to_be_focused()
    selected = page.locator(".authoring-canvas .fixation.selected")
    assert selected.get_attribute("data-fixation-id") == "2"

    _hold_by_touch(page, first)
    _touch(page, "touchMove", x, y + 60)
    _touch(page, "touchEnd")
    sync_api.expect(selected).to_have_attribute("data-fixation-id", "1")
    assert _marker_center(first) == pytest.approx((x, y + 60), abs=1)
    assert not menu.is_visible()


@pytest.mark.parametrize("delay_ms", [0, 150])
def test_draw_canvas_download_immediately_after_a_drag(drawing_page, delay_ms):
    import json

    page = drawing_page
    second = page.locator('.fixation[data-fixation-id="2"]')
    # Raw clicks at the button's place: a locator's click would wait until the
    # button is ready, which a person does not.
    button = page.get_by_role("button", name="Download draft (JSON)")
    target = _marker_center(button)
    _drag(page, second, 0, 60)
    y = float(second.get_attribute("cy"))
    with page.expect_download() as download:
        page.wait_for_timeout(delay_ms)
        page.mouse.click(*target)
    events = json.loads(download.value.path().read_text())["fixations"]
    assert events[1]["y"] == y != events[0]["y"]


def test_draw_canvas_download_press_can_span_the_redraw(drawing_page):
    """The button that took the press is the one still there on release."""
    import json

    page = drawing_page
    second = page.locator('.fixation[data-fixation-id="2"]')
    target = _marker_center(page.get_by_role("button", name="Download draft (JSON)"))
    _drag(page, second, 0, 60)
    y = float(second.get_attribute("cy"))
    page.mouse.move(*target)
    page.mouse.down()
    _settle(page)
    with page.expect_download() as download:
        page.mouse.up()
    events = json.loads(download.value.path().read_text())["fixations"]
    assert events[1]["y"] == y != events[0]["y"]


def test_draw_canvas_quick_swipe_in_draw_pans_from_a_marker(drawing_page):
    page = drawing_page
    page.get_by_role("button", name="200%", exact=True).click()
    second = page.locator('.fixation[data-fixation-id="2"]')
    x, y = _marker_center(second)
    page.touch_session = page.context.new_cdp_session(page)
    page.touch_session.send("Emulation.setTouchEmulationEnabled", {"enabled": True})
    for kind, delta in [("touchStart", 0), ("touchMove", 65), ("touchMove", 100)]:
        _touch(page, kind, x - delta, y)
    _touch(page, "touchEnd")
    view = page.get_by_role("region", name="Drawing area")
    page.wait_for_function("el => el.scrollLeft > 0", arg=view.element_handle())
    assert page.locator(".authoring-canvas .fixation").count() == 2


def test_draw_tables_edit_the_drawing_and_can_be_hidden(drawing_page):
    page = drawing_page
    canvas = page.locator(".authoring-canvas")
    first = canvas.locator('.fixation[data-fixation-id="1"]')
    selected = canvas.locator(".fixation.selected")
    for name, attribute in (("X", "cx"), ("Y", "cy")):
        field = _fixation_field(page, 1, name)
        field.fill("321")
        field.press("Enter")
        sync_api.expect(first).to_have_attribute(attribute, "321")
    sync_api.expect(selected).to_have_attribute("data-fixation-id", "1")
    sync_api.expect(_fixation_word(page, 1)).to_have_text("–")
    # A duration must be above 0: the last good one comes back.
    duration = _fixation_field(page, 1, "Duration (ms)")
    duration.fill("0")
    duration.press("Enter")
    _shows(duration, 220)
    # Second in reading order now.
    order = _fixation_field(page, 1, "Order")
    order.fill("2")
    order.press("Enter")
    sync_api.expect(first.locator("title")).to_have_text("2. No word · 220 ms")
    _shows(_fixation_field(page, 2, "X"), 321)

    # A row in the Words table shows the word and its fixations on the canvas.
    page.get_by_role("tab", name="Words", exact=True).click()
    page.get_by_role("row", name=re.compile("^Word 2,")).click()
    sync_api.expect(canvas.locator(".fixation.inspected")).to_have_attribute(
        "data-fixation-id", "2"
    )
    width = canvas.bounding_box()["width"]
    page.get_by_role("button", name="Hide the tables").click()
    sync_api.expect(page.get_by_role("tablist", name="Tables")).to_be_hidden()
    assert canvas.bounding_box()["width"] > width
    page.get_by_role("button", name="Show the tables").click()
    page.get_by_role("row", name=re.compile("^Word 2,")).wait_for()


def test_draw_canvas_loading_a_reading_starts_in_select_mode(drawing_page):
    page = drawing_page
    page.get_by_text("Start from a Sample data reading", exact=True).click()
    use = page.get_by_role("button", name="Use this reading")
    use.click()
    # Nothing is left lying over the drawing it opened.
    sync_api.expect(use).to_be_hidden()
    sync_api.expect(page.get_by_text("Draft file (JSON)")).to_be_hidden()
    edit = page.get_by_role("button", name="Select & move")
    sync_api.expect(edit).to_have_attribute("aria-pressed", "true")
    canvas = page.locator(".authoring-canvas")
    count = canvas.locator(".fixation").count()
    assert count > 2
    # A late fixation should bring its row into view in the adjacent table.
    canvas.locator(".fixation").last.press("Enter")
    rows = page.locator(".rows")
    page.wait_for_function(
        "rows => rows.scrollTop + rows.clientHeight >= rows.scrollHeight - 35",
        arg=rows.element_handle(),
    )
    first = canvas.locator(".fixation").first
    first_id = first.get_attribute("data-fixation-id")
    first.click()
    sync_api.expect(canvas.locator(".selected")).to_have_attribute(
        "data-fixation-id", first_id
    )
    page.wait_for_function("rows => rows.scrollTop === 0", arg=rows.element_handle())
    assert canvas.locator(".fixation").count() == count
    layers = page.get_by_role("button", name="Layers", exact=True)
    layers.click()
    page.get_by_role("menuitemcheckbox", name="Saccades").click()
    assert not canvas.locator(".path").is_visible()
    layers.click()
    sync_api.expect(layers).to_have_attribute("aria-expanded", "true")
    layers.click()
    sync_api.expect(layers).to_have_attribute("aria-expanded", "false")


def test_more_opens_the_bundle_and_the_scope_stays_visible(app_url, browser):
    page = _open(browser, f"{app_url}/?source=demo&ui=essentials")
    try:
        subtabs = page.locator(".st-key-single_subtab")
        subtabs.get_by_role("tab", name=re.compile(r"More$")).click()
        _settle(page)
        subtabs.get_by_role("button", name="Export bundle").click()
        _settle(page)
        panel = subtabs.locator("details").filter(has_text="Trials to include").first
        trial = panel.get_by_text("This trial", exact=True)
        sync_api.expect(trial).to_be_visible()
        trial.click()
        _settle(page)
        sync_api.expect(trial).to_be_visible()
        sync_api.expect(panel).to_contain_text("1 trial ·")
        subtabs.get_by_role("tab", name=re.compile(r"Share$")).click()
        _settle(page)
        subtabs.get_by_role("tab", name=re.compile(r"Export$")).click()
        _settle(page)
        sync_api.expect(panel).to_have_count(1)
        sync_api.expect(trial).to_be_hidden()
        assert not page.errors
    finally:
        page.context.close()


def test_copy_link_offers_manual_copy_when_the_browser_refuses(app_url, browser):
    page = _open(browser, f"{app_url}/?source=demo&ui=full")
    try:
        subtabs = page.locator(".st-key-single_subtab")
        subtabs.get_by_role("tab", name=re.compile(r"Share$")).click()
        _settle(page)
        frame = next(f for f in page.frames if f.locator("#sps-share-url").count())
        # A browser can refuse the legacy fallback by returning false, too.
        frame.evaluate("""() => {
            Object.defineProperty(navigator, "clipboard", {value: undefined});
            document.execCommand = () => false;
        }""")
        frame.get_by_role("button", name="Copy link").click()
        assert "copy the selected link" in frame.get_by_role("status").inner_text()
        assert frame.get_by_label("Shareable link").evaluate(
            "e => document.activeElement === e && e.selectionStart === 0 && e.selectionEnd === e.value.length"
        )
        assert not page.errors
    finally:
        page.context.close()


def test_a_subtab_switch_keeps_the_tab_bar_in_place(app_url, browser):
    """Scrolled to the bottom of a tall subtab, a switch to a shorter one
    leaves the tab bar where it was on screen. Only the selected subtab is
    drawn, so the page gets shorter, and without the reserve the browser
    pulls the scroll back and the bar jumps down the screen."""
    page = _open(browser, f"{app_url}/?ui=full")
    try:
        subtabs = page.locator(".st-key-single_subtab")
        bar = subtabs.get_by_role("tablist")
        subtabs.get_by_role("tab", name=re.compile(r"Export$")).click()
        _settle(page)
        tall = subtabs.bounding_box()["height"]
        page.evaluate(
            "() => { const main = document.querySelector('[data-testid=\"stMain\"]');"
            " main.scrollTop = main.scrollHeight; }"
        )
        _next_frame(page)
        # Scrolled at all, or nothing could have jumped.
        assert page.evaluate(
            "() => document.querySelector('[data-testid=\"stMain\"]').scrollTop"
        )
        before = bar.bounding_box()["y"]

        subtabs.get_by_role("tab", name=re.compile(r"Share$")).click()
        _settle(page)

        panel = subtabs.get_by_role("tabpanel")
        assert panel.bounding_box()["height"] < tall  # the page did get shorter
        assert abs(bar.bounding_box()["y"] - before) <= 1
        assert not page.errors
    finally:
        page.context.close()


def test_download_tracks_the_displayed_trial_and_comparison(app_url, browser, tmp_path):
    """A replaced plot and a round trip through Essentials both update the offline figure."""
    page = _open(browser, f"{app_url}/?ui=full&animate=0")

    def points(plot):
        plot.locator(".main-svg").first.wait_for()
        return plot.evaluate(
            """gd => gd._fullData.filter(t => t.mode?.includes("markers") && t.x && t.y)
                .map(t => Array.from(t.x, (x, i) => [x, t.y[i]]))"""
        )

    def download(key, filename):
        page.get_by_role("tab", name=re.compile("Export")).click()
        live = points(_plot_frame(page, key).locator(f"#truescale-{key}"))
        assert any(live)
        with page.expect_download(timeout=60_000) as saved:
            page.get_by_role("button", name=re.compile("Download HTML")).first.click()
        target = tmp_path / filename
        saved.value.save_as(target)
        offline = page.context.new_page()
        try:
            offline.route(re.compile(r"^https?://"), lambda route: route.abort())
            offline.goto(target.as_uri())
            assert points(offline.locator(".js-plotly-plot")) == live
        finally:
            offline.close()
        return saved.value.suggested_filename, live

    try:
        page.get_by_role("tab", name=re.compile("Export")).click()
        page.locator('[data-testid="stButtonGroup"]').get_by_text(
            "HTML", exact=True
        ).first.click()
        _settle(page)
        embed = page.get_by_role(
            "checkbox", name=re.compile("Self-contained HTML")
        ).first
        if not embed.is_checked():
            embed.click(force=True)
            _settle(page)
        name, first = download("single", "first.html")
        page.locator(".st-key-single_next_trial button").first.click()
        _settle(page)
        next_name, second = download("single", "second.html")
        assert name != next_name and first != second
        page.locator(".st-key-single_compare_toggle label").click()
        _settle(page)
        for mode in ("Essentials", "Full"):
            page.locator(".st-key-ui_mode_switch").get_by_text(mode, exact=True).click()
            _settle(page)
        assert page.locator(".st-key-single_compare_toggle input").is_checked()
        compare_name, comparison = download("compare", "comparison.html")
        assert compare_name != next_name and comparison != second
        assert page.errors == []
    finally:
        page.context.close()


def test_a_phrase_underlines_words_without_changing_fixations(app_url, browser):
    page = _open(browser, f"{app_url}/?source=demo&ui=full&animate=0")
    try:

        def points():
            return _plot_frame(page, "single").evaluate("""() => {
                const trace = document.getElementById("truescale-single")._fullData.find(
                    t => t.name === "Fixations");
                return [Array.from(trace.x), Array.from(trace.y)];
            }""")

        before = points()
        assert len(before[0]) > 1
        page.get_by_role("tab", name=re.compile("Stimulus.*context")).first.click()
        page.get_by_role("button", name="Mark a phrase", exact=True).click()
        end = page.get_by_role("combobox", name="Last word", exact=True)
        end.click()
        end.press("ArrowDown")
        end.press("Enter")
        _settle(page)
        page.get_by_role("textbox", name="Phrase name").fill("Opening")
        page.get_by_role("button", name="Save phrase", exact=True).click()
        page.get_by_text("Phrase saved.", exact=False).wait_for()
        page.keyboard.press("Escape")
        _settle(page)
        sync_api.expect(
            _plot_frame(page, "single").locator(".sps-phrase")
        ).to_have_count(2)
        assert points() == before
        page.get_by_role("button", name="Select in AOIs", exact=True).click()
        panel = page.locator(".st-key-data_panel")
        sync_api.expect(panel.get_by_text("2 word boxes", exact=True)).to_be_visible()
        mark = panel.get_by_role("button", name="Mark as phrase")
        mark.click()
        name = page.get_by_role("textbox", name="Phrase name")
        name.fill("Second name")
        page.keyboard.press("Escape")
        for mode in ("Essentials", "Full"):
            page.locator(".st-key-ui_mode_switch").get_by_text(mode, exact=True).click()
            _settle(page)
            if mode == "Essentials":
                sync_api.expect(mark).to_be_hidden()
        mark.click()
        sync_api.expect(name).to_have_value("Second name")
        page.keyboard.press("Escape")
        _settle(page)
        assert points() == before
        page.get_by_role("tab", name=re.compile("Stimulus.*context")).first.click()
        page.get_by_role("button", name="Remove mark", exact=True).click()
        _settle(page)
        sync_api.expect(
            _plot_frame(page, "single").locator(".sps-phrase")
        ).to_have_count(0)
        assert points() == before
        assert not page.errors
    finally:
        page.context.close()


def test_fixation_click_selects_the_matching_table_row(app_url, browser):
    page = _open(
        browser, f"{app_url}/?ui=full&source=synthetic&animate=0&data_panel=fixations"
    )
    try:
        page.locator(".st-key-data_panel_grid").wait_for()
        for index in (6, 2):
            frame = _plot_frame(page, "single")
            # The table's link looks for a newly drawn figure on a timer, and
            # draws its layer once it listens there: a click before is lost.
            frame.locator("g.sps-data-link").wait_for(state="attached", timeout=30000)
            uid = frame.evaluate(
                """document.getElementById('truescale-single')._fullData.find(t => t.name === 'Fixations').uid"""
            )
            frame.locator(f".trace{uid} .point").nth(index).click(force=True)
            sync_api.expect(
                page.get_by_text(f"Fixation {index + 1}", exact=True)
            ).to_be_visible(timeout=30000)
            _settle(page)
        assert page.errors == []
    finally:
        page.context.close()


@pytest.mark.parametrize(
    ("symbol", "style", "redact"),
    [
        ("circle-open", "Shade box", False),
        ("star", "Underline", False),
        ("square-open", "Mark border", False),
        ("triangle-up-open", "Mark text", False),
        ("x", "Mark text", True),
    ],
)
def test_the_browser_saves_the_marks_the_builder_draws(
    app_url, browser, symbol, style, redact
):
    """The figure the browser saves or copies has the marks of the one the
    Python side writes, for each kind of mark."""
    from scanpath_studio import api
    from scanpath_studio.dataio.synthetic import load_synthetic_data

    picked = {
        "selected_fixations": ["2", "7"],
        "selected_words": ["2", "4"],
        "selected_fixation_symbol": symbol,
        "selected_word_style": style,
    }
    drawn = api.plot_scanpath(*load_synthetic_data(), **picked, redact_text=redact)
    traces = [t for t in drawn.data if t.name == "Selected"]
    labels = next(
        t for t in drawn.data if (t.meta or {}).get("scanpath_role") == "word"
    )
    link = "&".join(
        f"{name}={value if isinstance(value, str) else ','.join(value)}"
        for name, value in picked.items()
    )
    link += f"&redact_text={int(redact)}"
    page = _open(browser, f"{app_url}/?ui=full&source=synthetic&animate=0&{link}")
    try:
        frame = _plot_frame(page, "single")
        frame.locator("g.sps-data-link > *").first.wait_for(
            state="attached", timeout=30000
        )
        saved = frame.evaluate(
            """() => {
              const gd = document.getElementById('truescale-single');
              const { data, layout } = parent.__spsDataLink.marked(gd);
              const label = data.find((t) => t.meta && t.meta.scanpath_role === 'word');
              return {
                traces: data.filter((t) => t.name === 'Selected'),
                shapes: layout.shapes.slice((gd.layout.shapes || []).length),
                color: (label.textfont || {}).color,
              };
            }"""
        )
        assert page.errors == []
    finally:
        page.context.close()
    assert len(saved["traces"]) == len(traces) > 0
    for ours, theirs in zip(saved["traces"], traces, strict=True):
        assert ours["x"] == pytest.approx(list(theirs.x))
        assert ours["y"] == pytest.approx(list(theirs.y))
        marker = theirs.marker
        assert ours["marker"]["symbol"] == marker.symbol
        assert ours["marker"]["color"] == marker.color
        assert ours["marker"]["line"] == marker.line.to_plotly_json()
        sizes = marker.size if isinstance(marker.size, tuple) else [marker.size] * 2
        assert ours["marker"]["size"] == pytest.approx(list(sizes), abs=0.02)
    if style == "Mark text" and not redact:
        assert saved["shapes"] == []
        assert saved["color"] == list(labels.textfont.color)
        return
    boxes = [s.to_plotly_json() for s in drawn.layout.shapes]
    marks = [
        {k: v for k, v in box.items() if k not in ("name", "xref", "yref")}
        for box in boxes
        if box["line"]["width"] in (2.5, 3, 5)
    ]
    assert saved["shapes"] == marks != []


def test_the_export_button_saves_the_selection_unless_it_is_left_out(app_url, browser):
    page = _open(
        browser,
        f"{app_url}/?ui=full&source=synthetic&animate=0&selected_fixations=2,7"
        "&selected_fixation_color=%23ffc400",
    )

    def saved() -> str:
        button = page.locator(".sps-image-download")
        button.wait_for(timeout=30000)
        with page.expect_download() as download:
            button.click()
        return download.value.path().read_text(encoding="utf-8")

    try:
        _plot_frame(page, "single").locator("g.sps-data-link > *").first.wait_for(
            state="attached", timeout=30000
        )
        page.get_by_role("tab", name=re.compile("Export")).click()
        _settle(page)
        page.get_by_role("radio", name="SVG", exact=True).click(force=True)
        _settle(page)
        assert "rgb(255, 196, 0)" in saved()
        page.get_by_text("Include the selection", exact=True).click()
        _settle(page)
        assert "rgb(255, 196, 0)" not in saved()
        assert page.errors == []
    finally:
        page.context.close()


def test_marked_words_get_their_color_back_as_they_are_deselected(app_url, browser):
    """Words marked by text color are the figure's own text, tinted: closing the
    panel keeps them marked, and taking one out restores it."""
    page = _open(
        browser,
        f"{app_url}/?ui=full&source=synthetic&animate=0&data_panel=aois"
        "&selected_word_style=Mark text&selected_word_color=%23009e73",
    )

    def expect_tinted(count: int) -> None:
        text = _plot_frame(page, "single").locator(
            ".scatterlayer text[style*='rgb(0, 158, 115)']"
        )
        sync_api.expect(text).to_have_count(count, timeout=30000)

    toggle = page.locator(".st-key-data_panel_toggle button").first
    try:
        frame = _plot_frame(page, "single")
        frame.locator("g.sps-data-link").wait_for(state="attached", timeout=30000)
        frame.locator(".scatterlayer text").nth(1).click(force=True)
        expect_tinted(1)
        _settle(page)
        toggle.click()
        _settle(page)
        expect_tinted(1)
        words = _plot_frame(page, "single").locator(".scatterlayer text")
        words.nth(1).click(force=True, modifiers=["Control"])
        expect_tinted(0)
        _settle(page)
        expect_tinted(0)
        assert page.errors == []
    finally:
        page.context.close()


def test_modifier_click_adds_to_the_selection_and_takes_out(app_url, browser):
    """Cmd/Ctrl+click opens a closed panel, then adds and removes one at a time."""
    page = _open(browser, f"{app_url}/?ui=full&source=synthetic&animate=0")

    def click(index: int, modifier: str | None = "Control") -> None:
        frame = _plot_frame(page, "single")
        frame.locator("g.sps-data-link").wait_for(state="attached", timeout=30000)
        uid = frame.evaluate(
            """document.getElementById('truescale-single')._fullData.find(t => t.name === 'Fixations').uid"""
        )
        frame.locator(f".trace{uid} .point").nth(index).click(
            force=True, modifiers=[modifier] if modifier else []
        )

    def expect_rings(count: int) -> None:
        # Each selected fixation is ringed twice: a dark halo under a yellow line.
        rings = _plot_frame(page, "single").locator("g.sps-data-link circle")
        sync_api.expect(rings).to_have_count(2 * count, timeout=30000)

    panel = page.locator(".st-key-data_panel")
    try:
        click(6)
        sync_api.expect(panel.get_by_text("Fixation 7", exact=True)).to_be_visible(
            timeout=30000
        )
        _settle(page)
        # No wait between these two: the second adds to the first even though
        # the app has not answered it yet.
        click(2)
        click(5, "Meta")
        sync_api.expect(panel.get_by_text("3 fixations", exact=True)).to_be_visible(
            timeout=30000
        )
        _settle(page)
        expect_rings(3)
        click(2)
        sync_api.expect(panel.get_by_text("2 fixations", exact=True)).to_be_visible(
            timeout=30000
        )
        _settle(page)
        expect_rings(2)
        click(0, None)
        sync_api.expect(panel.get_by_text("Fixation 1", exact=True)).to_be_visible(
            timeout=30000
        )
        _settle(page)
        expect_rings(1)
        # A closed panel keeps the selection marked, and the next one adds to it.
        page.locator(".st-key-data_panel_toggle button").first.click()
        _settle(page)
        expect_rings(1)
        click(6)
        sync_api.expect(panel.get_by_text("2 fixations", exact=True)).to_be_visible(
            timeout=30000
        )
        assert page.errors == []
    finally:
        page.context.close()


def _link_picks(browser, steps: str) -> Any:
    """What ``steps`` returns or, without a return, the rows each pick reported,
    as the data link's own script runs over three fixations, at x 20, 60 and
    100."""
    from scanpath_studio.ui.data_panel import _LINK_JS

    context = browser.new_context()
    page = context.new_page()
    try:
        page.set_content("<iframe srcdoc=\"<div id='plot'></div>\"></iframe>")
        page.frame_locator("iframe").locator("#plot").wait_for(state="attached")
        return page.evaluate(
            """async ([source, steps]) => {
              const url = URL.createObjectURL(new Blob([source], { type: 'text/javascript' }));
              const link = (await import(url)).default;
              const inner = document.querySelector('iframe').contentDocument;
              const gd = inner.getElementById('plot');
              gd.innerHTML = '<svg class="main-svg"></svg>';
              gd.style.cssText = 'position:absolute;left:0;top:0;width:200px;height:100px';
              const axis = (length) => ({ _offset: 0, _length: length, d2p: Number, p2d: Number });
              gd._fullLayout = { width: 200, xaxis: axis(200), yaxis: axis(100) };
              gd._fullData = [{
                visible: true, xaxis: 'x', yaxis: 'y', x: [20, 60, 100], y: [50, 50, 50],
                marker: { size: 10 }, meta: { publication_event: ['1', '2', '3'] },
              }];
              const handlers = {};
              gd.on = (name, handler) => { handlers[name] = handler; };
              gd.removeListener = () => {};
              const picks = [];
              const run = (selected, pick_nonce, {
                open = true, other = [], parentElement = document.body,
              } = {}) => link({
                data: { plot_id: 'plot', table: 'Fixations', open, orders: ['1', '2', '3'], selected, pick_nonce,
                        style: { shape: 'circle-open', color: '#FFC400' }, ring_scales: { 'circle-open': 1 },
                        boxes: [], menu_boxes: [[10, 40, 30, 60], [50, 40, 70, 60]], spatial: true,
                        include: true, other: { table: 'AOIs', selected: other, style: { shape: 'Mark border', color: '#FFC400' } } },
                parentElement, setTriggerValue: (_, value) => picks.push(value),
              });
              const click = (x) => {
                for (const type of ['mousedown', 'mouseup']) {
                  gd.dispatchEvent(new inner.defaultView.MouseEvent(type, {
                    bubbles: true, button: 0, clientX: x, clientY: 50, metaKey: true,
                  }));
                }
              };
              const box = (from, to) => handlers.plotly_selected(
                { points: [], range: { x: [from, to], y: [0, 100] } });
              const rings = () => gd.querySelectorAll('g.sps-data-link circle, g.sps-data-link rect').length;
              const result = new Function('run', 'click', 'box', 'rings', 'picks', steps)(
                run, click, box, rings, picks);
              return result === undefined ? picks.map((pick) => pick.rows) : result;
            }""",
            [_LINK_JS, steps],
        )
    finally:
        context.close()


def test_quick_modifier_clicks_survive_a_run_that_knows_only_the_first(browser):
    """A run answering an earlier pick does not undo the ones after it."""
    picks = _link_picks(
        browser,
        """run([], null); click(100); click(20);
        run([2], picks[0].nonce); click(60);
        run([1], picks[2].nonce); click(100);""",
    )
    # Rows come in table order. Once a run answers the latest pick, its own
    # selection (here changed in the table meanwhile) is the one added to.
    assert picks == [[2], [0, 2], [0, 1, 2], [1, 2]]


def test_a_link_drawn_anew_keeps_its_marks_as_the_old_one_goes(browser):
    """Streamlit can mount the next link before it unmounts the last one, whose
    cleanup must leave the new one's marks and handlers alone."""
    marks, picks = _link_picks(
        browser,
        """const stop = run([0], null);
        run([0], null, { parentElement: document.createElement('div') });
        stop();
        const kept = rings();
        click(100);
        return [[kept, rings()], picks.map((pick) => pick.rows)];""",
    )
    # Each selected fixation is ringed twice.
    assert marks == [2, 4]
    assert picks == [[0, 2]]


def test_a_link_drawn_anew_adds_to_a_pick_no_run_has_answered(browser):
    picks = _link_picks(
        browser,
        """run([], null); click(100);
        run([], null, { parentElement: document.createElement('div') });
        click(20);""",
    )
    assert picks == [[2], [0, 2]]


@pytest.mark.parametrize("panel", ["true", "false"])
def test_the_whole_selection_is_marked_and_picked_from(browser, panel):
    """Panel open or closed, the figure marks both tables' rows, a click takes
    one out, and a shape around nothing clears them."""
    run = f"run([0], null, {{ open: {panel}, other: [0, 1] }});"
    # Each item is outlined twice: a dark halo under its own color.
    assert _link_picks(browser, f"{run} return rings();") == 6
    assert _link_picks(browser, f"{run} click(20);") == [[]]
    assert _link_picks(browser, f"{run} click(100);") == [[0, 2]]
    assert _link_picks(browser, f"{run} box(150, 190);") == [[]]
