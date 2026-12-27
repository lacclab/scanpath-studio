"""When may two datasets' readings share one set of pixel coordinates?

The overlay layout pools both trials into ONE `compute_axis_ranges`. Across two
monitors that is the union of two unrelated pixel spaces, so a cross-dataset
pair is not overlaid unless `setups_comparable` allows it: two corpora recorded
on the same screen, where the pixels already mean the same thing and nothing
needs rescaling.

The interesting assertions here are the two deliberate *omissions* — physical
geometry is not consulted, and `ASSUMED` provenance is not a match — because
both are choices a later reader would otherwise be tempted to "fix".
"""

from __future__ import annotations

from scanpath_studio.dataio.experimental_setup import (
    Provenance,
    SetupSnapshot,
    setups_comparable,
)


def _snapshot(
    width: int = 1920,
    height: int = 1080,
    *,
    screen: Provenance = Provenance.MEASURED,
    monitor_width_mm: float = 597.0,
    viewing_distance_mm: float = 800.0,
    geometry: Provenance = Provenance.ASSUMED,
) -> SetupSnapshot:
    return SetupSnapshot(
        canvas_width=width,
        canvas_height=height,
        monitor_width_mm=monitor_width_mm,
        viewing_distance_mm=viewing_distance_mm,
        screen_provenance=screen,
        geometry_provenance=geometry,
    )


def test_same_screen_measured_on_both_sides_is_comparable_and_silent():
    """No note at all — the control case for the caution tests below."""
    ok, reason = setups_comparable(_snapshot(), _snapshot())
    assert ok is True
    assert reason == ""


def test_measured_against_estimated_is_comparable():
    """A corpus whose canvas is inferred from data extents still *knows* a screen.

    `data_source.snapshot_for` reports ESTIMATED for exactly that case, so
    refusing it would block most built-in pairs for no gain.
    """
    ok, reason = setups_comparable(
        _snapshot(screen=Provenance.MEASURED),
        _snapshot(screen=Provenance.ESTIMATED),
    )
    assert ok is True
    assert reason == ""


def test_differing_canvas_is_not_comparable_and_names_both_screens():
    ok, reason = setups_comparable(_snapshot(2560, 1440), _snapshot(1680, 1050))
    assert ok is False
    assert "2560" in reason and "1440" in reason
    assert "1680" in reason and "1050" in reason


def test_assumed_screen_is_allowed_but_cautioned():
    """A matching canvas nobody recorded warns; it does not refuse.

    The motivating case: two OneStop regimes, both 2560x1440, both ASSUMED
    because the corpus records no screen. Refusing there would block exactly
    the comparison the feature exists for. The app cannot prove
    the two displays matched, but the user usually can — so the overlay is drawn
    and the caveat travels with it.
    """
    measured = _snapshot(screen=Provenance.MEASURED)
    assumed = _snapshot(screen=Provenance.ASSUMED)

    for pair in ((measured, assumed), (assumed, measured), (assumed, assumed)):
        allowed, note = setups_comparable(*pair)
        assert allowed is True
        assert note, "an unrecorded screen must still be disclosed"
        assert "1920×1080" in note

    # Grammar differs between one unknown side and two — both are user-facing.
    assert setups_comparable(assumed, assumed)[1].startswith("Neither dataset")
    assert setups_comparable(measured, assumed)[1].startswith("Scanpath B's dataset")
    assert setups_comparable(assumed, measured)[1].startswith("Scanpath A's dataset")


def test_a_differing_canvas_is_the_only_hard_refusal():
    """The canvas is the gate; everything else is a caveat."""
    allowed, _ = setups_comparable(
        _snapshot(2560, 1440, screen=Provenance.ASSUMED),
        _snapshot(2560, 1440, screen=Provenance.ASSUMED),
    )
    assert allowed is True
    allowed, _ = setups_comparable(
        _snapshot(2560, 1440, screen=Provenance.MEASURED),
        _snapshot(1680, 1050, screen=Provenance.MEASURED),
    )
    assert allowed is False


def test_physical_geometry_is_not_consulted():
    """Deliberate omission — nothing in the overlay path converts to degrees.

    Requiring `monitor_width_mm` / `viewing_distance_mm` to match would gate the
    feature on quantities it never reads, and every built-in corpus hard-codes
    `geometry: ASSUMED`, so the gate would be inert for the whole bundled
    catalogue. Guarded here so a later "tighten this up" cannot land silently.
    """
    ok, reason = setups_comparable(
        _snapshot(monitor_width_mm=597.0, viewing_distance_mm=800.0),
        _snapshot(monitor_width_mm=474.0, viewing_distance_mm=600.0),
    )
    assert ok is True
    assert reason == ""


def test_skipped_geometry_does_not_block_a_shared_screen():
    """`SKIPPED` geometry hides px/degree, which the overlay never asks for."""
    ok, _ = setups_comparable(
        _snapshot(geometry=Provenance.SKIPPED),
        _snapshot(geometry=Provenance.SKIPPED),
    )
    assert ok is True


def test_reason_is_a_complete_sentence():
    """The UI caption, the CLI error and the API exception all quote it whole,
    each adding only what that surface does next."""
    _, reason = setups_comparable(_snapshot(2560, 1440), _snapshot(1680, 1050))
    assert reason[:1].isupper()
    assert reason.endswith(".")


def test_a_refusal_leaves_what_happens_next_to_the_surface():
    """The predicate says why the pair cannot overlay; each caller says what it
    does. Ending the reason with the app's fallback ("so they are shown side by
    side instead") would be false on two of the three surfaces quoting it,
    since `compare_scanpaths` and `render` raise."""
    _, reason = setups_comparable(_snapshot(2560, 1440), _snapshot(1680, 1050))
    assert "side by side" not in reason
    assert "instead" not in reason


def test_a_public_corpus_reports_its_declared_monitor_not_its_data_extents():
    """The gate allows the public-corpus pairs it exists to allow.

    `dataset_setup.resolve_source_monitor` must recognise a public corpus by its registry
    *label*, not only via `PUBLIC_DATASETS_CHOICE`: `data_source_choice` holds
    the label (the flat picker) and `data_source` names B by label too.
    Otherwise a public corpus falls through to `compute_canvas_size` and reports
    its rounded data extents as an ESTIMATED canvas — and `setups_comparable`
    gates the overlay on the canvas.
    """
    import pandas as pd

    from scanpath_studio.ui import dataset_registry, dataset_setup

    words = pd.DataFrame(
        {
            "x": [100.0, 200.0],
            "y": [50.0, 50.0],
            "width": [90.0, 90.0],
            "height": [40.0, 40.0],
        }
    )
    fixations = pd.DataFrame({"x": [120.0, 220.0], "y": [70.0, 70.0]})

    registry = dataset_registry.public_dataset_registry()
    declared = {
        label: spec["monitor"]
        for label, spec in registry.items()
        if spec.get("monitor")
    }
    assert declared, "no public corpus declares a monitor — test is vacuous"
    for label, monitor in declared.items():
        width, height, authoritative = dataset_setup.resolve_source_monitor(
            label, words, fixations
        )
        assert (width, height) == tuple(monitor), label
        assert authoritative is True, label


def test_the_app_and_its_snippets_frame_each_built_in_source_on_one_screen():
    """The screen a built-in source is drawn on has two lookups: the app's
    (`dataset_setup.resolve_source_monitor`, by picker token) and the one ``render``
    and the Python snippet use (`code_snippet.source_canvas`, by snippet
    kind). Wherever both answer, they name the same screen, so a figure
    reproduced from Share → Code frames the reading as the app did."""
    import pandas as pd

    from scanpath_studio.dataio.corpora import CORPORA
    from scanpath_studio.figures.code_snippet import source_canvas
    from scanpath_studio.shared.constants import (
        DEMO_CHOICE,
        EXAMPLE_CHOICE,
        ONESTOP_CHOICE,
    )
    from scanpath_studio.ui import dataset_registry, dataset_setup, url_state

    words = pd.DataFrame({"x": [100.0], "y": [50.0], "width": [90.0], "height": [40.0]})
    fixations = pd.DataFrame({"x": [120.0], "y": [70.0]})
    tokens = [
        DEMO_CHOICE,
        EXAMPLE_CHOICE,
        ONESTOP_CHOICE,
        *dataset_registry.public_dataset_registry(),
    ]
    # The snippet kinds of sources that publish their screen; every other kind
    # reads the screen off the data.
    publishes_screen = {"demo", "example", *(corpus.key for corpus in CORPORA)}
    compared = set()
    for token in tokens:
        source = url_state._snippet_source(token)
        kind = source.kind
        screen = source_canvas(kind, source.options)
        assert (screen is not None) == (kind in publishes_screen), token
        if screen is None:
            continue
        width, height, authoritative = dataset_setup.resolve_source_monitor(
            token, words, fixations, own_setup=False
        )
        assert (width, height) == tuple(screen), token
        assert authoritative is True, token
        compared.add(kind)
    assert compared == publishes_screen
