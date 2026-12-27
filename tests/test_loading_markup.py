"""The loading card's markup and the plot-size bookkeeping."""

from __future__ import annotations

from html.parser import HTMLParser

import pytest

from scanpath_studio.shared.constants import SELECTOR_ROW_FLOORS_REM, SELECTOR_ROW_GRID
from scanpath_studio.shared.progress import Snapshot
from scanpath_studio.ui import loading


class _LiveRegions(HTMLParser):
    """The text inside each live region (``role="status"``) of some markup."""

    def __init__(self):
        super().__init__()
        self.regions: list[str] = []
        self._depth = 0

    def handle_starttag(self, tag, attrs):
        if self._depth:
            self._depth += 1
        elif dict(attrs).get("role") == "status":
            self._depth = 1
            self.regions.append("")

    def handle_endtag(self, tag):
        if self._depth:
            self._depth -= 1

    def handle_data(self, data):
        if self._depth:
            self.regions[-1] += data


def _snap(**overrides) -> Snapshot:
    base = dict(
        title="Loading PoTeC",
        steps=("Reading files", "Normalizing", "Building the trial list"),
        step_seconds=(2.4, None, None),
        current=1,
        done=312,
        total=900,
        unit="files",
        detail=None,
        elapsed=4.2,
        finished=False,
    )
    base.update(overrides)
    return Snapshot(**base)


def test_elapsed_reads_naturally_at_every_scale():
    assert loading.format_elapsed(0.84) == "0.8 s"
    assert loading.format_elapsed(42.4) == "42 s"
    assert loading.format_elapsed(125) == "2 min 5 s"
    assert loading.format_elapsed(120) == "2 min"


def test_counts_name_their_unit_and_bytes_read_as_megabytes():
    assert loading.format_count(312, 900, "files") == "312 of 900 files"
    assert loading.format_count(1200, None, "rows") == "1,200 rows"
    assert loading.format_count(120_000_000, 450_000_000, "bytes") == "120 of 450 MB"
    assert loading.format_count(3_200_000, None, "bytes") == "3.2 MB so far"
    assert loading.format_count(None, None, "files") == ""


def test_the_head_carries_title_time_and_last_load_and_escapes_the_title():
    html = loading.head_html(_snap(title="Load <b>x</b>"), last=6.0)
    assert "Load &lt;b&gt;x&lt;/b&gt;" in html
    assert "4.2 s · last load 6.0 s" in html
    assert 'role="status"' in html
    assert 'class="sps-ring"' in html


def test_the_live_region_announces_the_title_and_step_not_the_clock():
    """The head repaints about four times a second. A live region around the
    elapsed time would have a screen reader read the clock out on every tick;
    around the title and the current step, it speaks once per step."""
    html = loading.head_html(_snap(), last=6.0, step_list=True)
    assert "sps-ring" not in html
    live = _LiveRegions()
    live.feed(html)
    (said,) = live.regions
    assert "Loading PoTeC" in said and "Normalizing" in said
    assert "4.2 s" not in said and "last load" not in said
    assert "312" not in said  # nor the count
    assert "4.2 s · last load 6.0 s" in html  # still on the card, just not spoken


def test_a_card_with_no_steps_announces_its_title_alone():
    live = _LiveRegions()
    live.feed(loading.head_html(_snap(steps=(), current=0)))
    assert live.regions == ["Loading PoTeC"]


def test_the_detail_line_joins_step_detail_and_count():
    html = loading.detail_html(_snap(detail="archive"))
    assert "Normalizing · archive · 312 of 900 files" in html


def test_the_step_list_marks_done_current_and_todo():
    html = loading.steps_html(_snap())
    assert html.count("sps-step-done") == 1
    assert html.count("sps-step-now") == 1
    assert html.count("sps-step-todo") == 1
    assert "2.4 s" in html and "312 of 900 files" in html
    assert "check_circle" in html  # icon_html("step_done") ligature


def test_the_bar_is_determinate_only_with_a_total():
    assert 'aria-valuenow="35"' in loading.bar_html(_snap())
    assert "sps-bar-indeterminate" in loading.bar_html(_snap(total=None))


def test_a_finished_task_shows_a_full_bar_not_a_sliding_one():
    """The page card stays up, every step ticked, until the view draws — a
    bar still sliding there would say the load is still working."""
    html = loading.bar_html(_snap(finished=True, done=None, total=None))
    assert 'aria-valuenow="100"' in html
    assert "sps-bar-indeterminate" not in html


def test_the_size_box_holds_the_exact_iframe_height():
    html = loading.size_box_html(960, 702, card_key="single")
    assert "height:702px" in html


def test_the_size_box_caps_its_card_at_the_figures_width():
    """The card's own container is capped at the figure's width, so its grid
    track is the figure's width in a wide column and the column's in a narrow
    one — no intrinsic sizing, so it can neither overflow nor collapse."""
    html = loading.size_box_html(960, 702, card_key="single_anim")
    assert html.startswith('<div class="sps-size-box"')
    assert "<style>.st-key-sps_card_single_anim{max-width:960px}</style>" in html


def test_a_card_key_that_is_not_a_plain_name_is_refused():
    """The key goes into a raw `<style>` selector: anything but a plain name
    would make the rule invalid — the card unstyled — so it fails loudly."""
    with pytest.raises(ValueError, match="must be a plain name"):
        loading.size_box_html(960, 702, card_key="single anim")
    with pytest.raises(ValueError, match="must be a plain name"):
        loading.size_box_html(960, 702, card_key="x}body{display:none")


def test_the_scanpath_skeleton_follows_the_selector_grid_and_plot_height():
    html = loading.skeleton_html("scanpath", plot_height=640)
    tracks = loading.selector_row_tracks()
    assert f"grid-template-columns:{tracks}" in html
    # Each track carries the real row's floor as well as its weight;
    # the actions track above all, whose weight is nominal.
    assert f"minmax(0, {SELECTOR_ROW_GRID[2]}fr)" in tracks
    assert (
        f"minmax({SELECTOR_ROW_FLOORS_REM[3]}rem, {SELECTOR_ROW_GRID[3]}fr)" in tracks
    )
    assert "height:640px" in html
    assert "sps-sk-scanpath" in html
    assert "sps-sk-corpus" in loading.skeleton_html("corpus")
    assert "sps-sk-table" in loading.skeleton_html("data")


def test_an_animation_estimate_is_taller_than_the_static_one():
    static_w, static_h = loading.estimate_plot_size(1680, 1050)
    anim_w, anim_h = loading.estimate_plot_size(1680, 1050, animation=True)
    assert static_w == anim_w
    assert anim_h > static_h > 0


def test_plot_size_prefers_the_recorded_size(monkeypatch):
    store: dict = {}
    monkeypatch.setattr(loading, "_session", lambda: store)
    assert loading.plot_size("single", 1680, 1050) == loading.estimate_plot_size(
        1680, 1050
    )
    loading.record_plot_size("single", 900, 612)
    assert loading.plot_size("single", 1680, 1050) == (900, 612)
    assert loading.recorded_plot_height("single", 480) == 612
    assert loading.recorded_plot_height("compare", 480) == 480
