"""Which screen and recording setup a dataset uses.

A dataset's setup comes from, in order: the snapshot an added dataset
recorded, the setup the user saved for a built-in or public dataset on
✏️ Edit dataset (`dataset_setup_override`), the monitor the source declares
(the demo, the manual samples and the public corpora's
registry), and last an estimate from the data's extent. `resolve_source_monitor`
answers the screen alone, `active_setup_snapshot` the whole setup, and
`source_setup_snapshot` what the source states before any override.

The session half writes a setup onto the figure's ``global_*`` keys and puts
back what it replaced (`save_dataset_setup_override`,
`remember_setup_before_wizard`).
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import replace
from typing import Any

import pandas as pd
import streamlit as st

from scanpath_studio.dataio.data import FrameKey, compute_canvas_size, frame_fingerprint
from scanpath_studio.dataio.experimental_setup import Provenance, SetupSnapshot
from scanpath_studio.figures.figure_style import (
    DEFAULT_FIGURE_SIZE,
    background_state,
)
from scanpath_studio.figures.rail_settings import resolved_background_color
from scanpath_studio.shared.constants import (
    DATASET_SETUP_OVERRIDES_KEY,
    DEMO_CHOICE,
    MANUAL_SAMPLE_CHOICES,
    ONESTOP_CHOICE,
    PUBLIC_DATASETS_CHOICE,
    SETUP_OVERRIDE_FOR_KEY,
    SETUP_OVERRIDE_RESTORE_KEY,
    SETUP_OVERRIDE_SESSION_KEYS,
    UPLOAD_CHOICE,
)
from scanpath_studio.ui.data_source import current_dataset_token
from scanpath_studio.ui.dataset_registry import public_dataset_registry


def _public_dataset_monitor(data_choice: str | None) -> tuple[int, int] | None:
    """The selected public corpus' real monitor size, or None.

    None when another data source is active, or when the selected dataset
    doesn't declare a monitor (canvas then defaults to data extents)."""
    if data_choice != PUBLIC_DATASETS_CHOICE:
        return None
    spec = public_dataset_registry().get(
        st.session_state.get("public_dataset_choice", "")
    )
    monitor = spec.get("monitor") if spec else None
    return (int(monitor[0]), int(monitor[1])) if monitor else None


#: The recording-setup values a fresh session pins before anything declares
#: otherwise (`app.seed_canvas_state`'s `defaults`). The canvas is absent because it
#: is the source's own (`resolve_source_monitor`), and the DPI because it is
#: derived from the canvas and the physical width. The share link reads the
#: same table to leave a setting off while it still equals it
#: (`url_state._link_defaults`).
SETUP_DEFAULTS = {
    "global_monitor_width_mm": 597.0,
    "global_viewing_distance_mm": 800.0,
    "global_base_font_size": 16,
    "global_stimulus_font_pt": 12.0,
    "global_use_stimulus_font_pt": False,
}


def _manual_sample_document(
    source: str,
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    """The synthetic sample's ``(words, events, layout)``, drawn from its draft.

    The seed text until it has been edited, the draft afterwards — the same
    document the editor shows, so viewing the sample never needs the editor.
    """
    from scanpath_studio.figures.authoring import (
        DEFAULT_LAYOUT,
        layout_text,
        sample_draft,
    )

    draft = st.session_state.get("_manual_scanpath_drafts", {}).get(source)
    if draft is None:
        draft = sample_draft(source)
    text, layout, events = draft
    layout: dict[str, Any] = {**DEFAULT_LAYOUT, **layout}
    return layout_text(text, **layout), events, layout


def manual_sample_frames(source: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The synthetic sample's words and fixations (see `_manual_sample_document`)."""
    from scanpath_studio.figures.authoring import authored_fixations

    words, events, _layout = _manual_sample_document(source)
    return words, authored_fixations(words, events)


def manual_sample_canvas(source: str) -> tuple[int, int]:
    """The canvas the authoring editor draws the sample on, as a figure size.

    The sample declares its own screen: without it the figure inherits the
    previous source's (the demo's 2560 × 1440) and six words sit in a corner.
    """
    from scanpath_studio.figures.authoring import canvas_size

    words, _events, layout = _manual_sample_document(source)

    return canvas_size(words, layout)


def declared_screen_provenance(data_choice: str | None) -> Provenance:
    """How well a source's declared screen is known: ``MEASURED`` for a
    recorded monitor, ``ASSUMED`` for a public corpus whose registry entry
    gives only a canvas its data fits (``monitor_assumed``)."""
    label = (
        st.session_state.get("public_dataset_choice", "")
        if data_choice == PUBLIC_DATASETS_CHOICE
        else data_choice
    )
    spec = public_dataset_registry().get(label or "") or {}
    return Provenance.ASSUMED if spec.get("monitor_assumed") else Provenance.MEASURED


def _declared_monitor(data_choice: str | None) -> tuple[int, int] | None:
    """The presentation monitor a built-in or public source declares, or
    ``None`` when it declares none."""
    # OneStop local export + bundled demo share the same experimental setup,
    # cited once at `onestop.ONESTOP_MONITOR`.
    if data_choice in (ONESTOP_CHOICE, DEMO_CHOICE):
        from ..dataio.onestop import ONESTOP_MONITOR

        return ONESTOP_MONITOR[0], ONESTOP_MONITOR[1]
    if data_choice in MANUAL_SAMPLE_CHOICES:
        return manual_sample_canvas(data_choice)
    if (monitor := _public_dataset_monitor(data_choice)) is not None:
        return monitor[0], monitor[1]
    # A public corpus reached by its own registry *label* rather than through the
    # `Public datasets` picker still declares a monitor — `_public_dataset_monitor`
    # only answers for `PUBLIC_DATASETS_CHOICE`, but `data_source_choice` holds the
    # label (the flat picker) and `data_source` names B by label too.
    # `active_setup_snapshot` compensates the same way; without this fallback a
    # public corpus would fall through to `compute_canvas_size` and report its
    # rounded data extents as an ESTIMATED canvas — which `setups_comparable`,
    # gating the overlay on the canvas, would refuse to overlay with its own
    # declared screen, and which would scan the whole corpus per rerun.
    if declared := (public_dataset_registry().get(data_choice) or {}).get("monitor"):
        return int(declared[0]), int(declared[1])
    return None


def resolve_source_monitor(
    data_choice: str | None,
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
    *,
    own_setup: bool = True,
) -> tuple[int, int, bool]:
    """The presentation monitor for a data source: ``(width, height, authoritative)``.

    The one source → monitor table, shared by `app.seed_canvas_state` and the setup
    snapshots. `authoritative` means the source declares a real presentation
    monitor, so the canvas should snap to it rather than to data-derived extents
    (which undershoot, because text rarely fills the screen).

    A **stored upload** answers for itself when it recorded a setup snapshot;
    otherwise switching to one would leave the canvas on the *previous*
    source's monitor.

    ``words`` / ``fixations`` are read by the **last** branch alone, which
    estimates a canvas from data extents when nothing else declared one. Pass
    ``None`` for both to say "don't estimate": the answer degrades to
    `DEFAULT_FIGURE_SIZE`, still non-authoritative, and the row scan is skipped.
    Only a caller that will discard a non-authoritative size may do that.

    A built-in or public dataset whose recording setup the user saved on
    ✏️ Edit dataset answers with that screen, authoritatively — it is this
    dataset's setup now (`dataset_setup_override`). ``own_setup=False`` asks
    for what the source itself declares instead: the share link's elision
    (`url_state._link_defaults`) needs what a *recipient* resolves, and the
    recipient has no override.
    """
    if own_setup and (
        override := dataset_setup_override(setup_override_token(data_choice))
    ):
        return override.canvas_width, override.canvas_height, True
    if (declared := _declared_monitor(data_choice)) is not None:
        return declared[0], declared[1], True
    stored = (st.session_state.get("_datasets") or {}).get(data_choice)
    if isinstance(stored, dict) and isinstance(stored.get("setup"), dict):
        snapshot = SetupSnapshot.from_dict(stored["setup"], fallback=SetupSnapshot())
        # Authoritative only when the screen was actually *known*: an assumed or
        # estimated canvas must not snap over a canvas the user has since tuned.
        return (
            snapshot.canvas_width,
            snapshot.canvas_height,
            snapshot.screen_provenance is Provenance.MEASURED,
        )
    if data_choice is None or data_choice == UPLOAD_CHOICE:
        # Uploaded data (the setup wizard passes data_choice=None) defaults to a
        # common 1440p monitor until the Recording-setup step says otherwise.
        return DEFAULT_FIGURE_SIZE[0], DEFAULT_FIGURE_SIZE[1], False
    derived_w, derived_h = compute_canvas_size(words, fixations)
    return derived_w, derived_h, False


def capture_setup_snapshot(
    provenance: Mapping[str, Provenance] | None = None,
) -> SetupSnapshot:
    """The resolved ``global_*`` geometry as a `SetupSnapshot`.

    Reads the same keys `app.seed_canvas_state` resolves, so there is no second list
    of key names to keep in sync. ``provenance`` overrides the per-group
    provenance — the wizard passes what the user answered; a built-in corpus that
    declares its own monitor passes ``MEASURED``.
    """
    ss = st.session_state
    base = SetupSnapshot()
    groups = dict(base.provenance)
    groups.update(provenance or {})
    return SetupSnapshot(
        canvas_width=int(ss.get("global_canvas_width", base.canvas_width)),
        canvas_height=int(ss.get("global_canvas_height", base.canvas_height)),
        monitor_width_mm=float(
            ss.get("global_monitor_width_mm", base.monitor_width_mm)
        ),
        viewing_distance_mm=float(
            ss.get("global_viewing_distance_mm", base.viewing_distance_mm)
        ),
        base_font_size=int(ss.get("global_base_font_size", base.base_font_size)),
        font_family=str(ss.get("global_font_family", base.font_family)),
        line_spacing=float(ss.get("global_line_spacing", base.line_spacing)),
        scale_text_to_boxes=bool(
            ss.get("global_scale_text_to_boxes", base.scale_text_to_boxes)
        ),
        screen_provenance=groups["screen"],
        geometry_provenance=groups["geometry"],
        text_provenance=groups["text"],
    )


def setup_override_token(data_choice: str | None) -> str | None:
    """The dataset a recording-setup override is filed under: the public
    corpus' label behind ``PUBLIC_DATASETS_CHOICE``, else the choice itself."""
    if data_choice == PUBLIC_DATASETS_CHOICE:
        chosen = st.session_state.get("public_dataset_choice")
        return str(chosen) if chosen else None
    return data_choice


def dataset_setup_override(token: str | None) -> SetupSnapshot | None:
    """The recording setup the user saved for a built-in or public dataset, or
    ``None`` when they saved none (the corpus' own declaration stands).

    An upload's setup lives on its own ``_datasets`` entry, so a name that is an
    upload never answers here, even if an override was once filed under it.
    """
    if not token or token in (st.session_state.get("_datasets") or {}):
        return None
    payload = (st.session_state.get(DATASET_SETUP_OVERRIDES_KEY) or {}).get(token)
    if not isinstance(payload, dict):
        return None
    return SetupSnapshot.from_dict(payload, fallback=SetupSnapshot())


def setup_override_session_values(snapshot: SetupSnapshot) -> dict[str, Any]:
    """The ``global_*`` values a saved setup puts on the figure — the keys the
    add flow publishes, plus the DPI those imply."""
    return {
        "global_canvas_width": int(snapshot.canvas_width),
        "global_canvas_height": int(snapshot.canvas_height),
        "global_monitor_width_mm": float(snapshot.monitor_width_mm),
        "global_viewing_distance_mm": float(snapshot.viewing_distance_mm),
        "global_display_dpi": round(
            float(snapshot.canvas_width) / (float(snapshot.monitor_width_mm) / 25.4),
            2,
        ),
        "global_base_font_size": int(snapshot.base_font_size),
        # The setup's size is in px, so the figure's point size is off.
        "global_use_stimulus_font_pt": False,
        "global_font_family": str(snapshot.font_family),
        "global_line_spacing": float(snapshot.line_spacing),
        "global_scale_text_to_boxes": bool(snapshot.scale_text_to_boxes),
        **setup_color_values(snapshot),
    }


def setup_color_values(snapshot: SetupSnapshot) -> dict[str, str]:
    """The figure's text and background color keys, for each color the setup
    records. A dataset that records none keeps the figure's own."""
    values: dict[str, str] = {}
    if snapshot.text_color is not None:
        values["global_text_color"] = snapshot.text_color
    if snapshot.background_color is not None:
        values.update(background_state(snapshot.background_color))
    return values


def restore_setup_override_stash(skip: frozenset[Any] = frozenset()) -> None:
    """Put back what the ``global_*`` keys held before an override was applied.
    ``skip`` — keys a share link just seeded, which win."""
    st.session_state.pop(SETUP_OVERRIDE_FOR_KEY, None)
    stashed = st.session_state.pop(SETUP_OVERRIDE_RESTORE_KEY, None)
    for key, value in (stashed or {}).items():
        if key in skip:
            continue
        if value is None:
            st.session_state.pop(key, None)
        else:
            st.session_state[key] = value


#: The setup keys only some setups write (`setup_color_values`).
_COLOR_KEYS = frozenset({"global_text_color", "global_bg_choice", "global_bg_custom"})


def apply_setup_override(
    token: str, snapshot: SetupSnapshot, skip: frozenset[Any] = frozenset()
) -> None:
    """Write ``snapshot`` onto the figure as ``token``'s setup, remembering what
    it replaced. ``skip`` — keys a share link just seeded, which win."""
    apply_dataset_values(token, setup_override_session_values(snapshot), skip)


def apply_dataset_values(
    token: str, values: Mapping[str, Any], skip: frozenset[Any] = frozenset()
) -> None:
    """Write ``values`` (``global_*`` setup keys) onto the figure as dataset
    ``token``'s own, remembering what they replaced so leaving it puts that
    back (`restore_setup_override_stash`)."""
    # An edit can fill in previously skipped measurements. Save each original
    # value the first time the correction covers that particular setting.
    originals = dict(st.session_state.get(SETUP_OVERRIDE_RESTORE_KEY) or {})
    # A color the setup no longer records gives the figure its own back.
    for key in _COLOR_KEYS & originals.keys() - values.keys():
        before = originals.pop(key)
        if before is None:
            st.session_state.pop(key, None)
        else:
            st.session_state[key] = before
    for key, value in values.items():
        originals.setdefault(key, None if key in skip else st.session_state.get(key))
        if key not in skip:
            st.session_state[key] = value
    st.session_state[SETUP_OVERRIDE_RESTORE_KEY] = originals
    st.session_state[SETUP_OVERRIDE_FOR_KEY] = token


def upload_setup_values(name: str | None) -> dict[str, Any] | None:
    """The ``global_*`` values an added dataset's recording setup puts on the
    figure, or ``None`` when ``name`` is no added dataset.

    Only what its setup records: the screen, the physical size (unless it was
    skipped) and the text sizing each when stored. The typeface always — one
    set up before the add screen's *Font* question, or answered *I don't know*,
    has the default font. A color only when recorded.
    """
    stored = (st.session_state.get("_datasets") or {}).get(name) if name else None
    if not isinstance(stored, dict):
        return None
    setup = stored.get("setup") if isinstance(stored.get("setup"), dict) else {}
    snapshot = SetupSnapshot.from_dict(setup, fallback=SetupSnapshot())
    keys = {"global_font_family", *setup_color_values(snapshot)}
    if {"canvas_width", "canvas_height"} <= setup.keys():
        keys |= {"global_canvas_width", "global_canvas_height"}
    if {"monitor_width_mm", "viewing_distance_mm"} <= setup.keys() and (
        snapshot.geometry_provenance is not Provenance.SKIPPED
    ):
        keys |= {
            "global_monitor_width_mm",
            "global_viewing_distance_mm",
            "global_display_dpi",
        }
    if {"base_font_size", "line_spacing", "scale_text_to_boxes"} & setup.keys():
        keys |= {
            "global_base_font_size",
            "global_use_stimulus_font_pt",
            "global_line_spacing",
            "global_scale_text_to_boxes",
        }
    return {
        key: value
        for key, value in setup_override_session_values(snapshot).items()
        if key in keys
    }


def open_setup_values() -> dict[str, Any]:
    """The setup values of the dataset whose setup the figure holds now, or
    none when it holds no dataset's own."""
    token = st.session_state.get(SETUP_OVERRIDE_FOR_KEY)
    if (override := dataset_setup_override(token)) is not None:
        return setup_override_session_values(override)
    return upload_setup_values(token) or {}


#: The font controls a declared stimulus typeface overwrites, and where
#: `seed_canvas_state` parks their pre-snap values so leaving that corpus can put
#: them back. All are wire format (share link + saved config), which is why
#: leaking one across a source switch outlives the session that caused it. The
#: base size is not one: it is the axis, legend and hover text, the user's own.
FONT_SNAP_KEYS = (
    "global_font_family",
    "global_scale_text_to_boxes",
    "global_use_stimulus_font_pt",
)
FONT_SNAP_RESTORE_KEY = "_font_snap_restore"
#: What the snap wrote: the open dataset's declared font, as the figure opened.
FONT_SNAP_VALUES_KEY = "_font_snap_values"

#: The setup keys that describe the screen the stimulus was shown on: a fact
#: about a dataset's recording, never part of a figure's look.
SCREEN_KEYS = (
    "global_canvas_width",
    "global_canvas_height",
    "global_monitor_width_mm",
    "global_viewing_distance_mm",
    "global_display_dpi",
)


_SIZING_KEYS = frozenset({"global_scale_text_to_boxes", "global_use_stimulus_font_pt"})


def opened_values(defaults: Mapping[str, Any]) -> dict[str, Any]:
    """The setup values the open dataset's figure starts with: its recorded setup,
    then the font its word table declares, then ``defaults``."""
    declared = st.session_state.get(FONT_SNAP_VALUES_KEY) or {}
    return {**defaults, **SETUP_DEFAULTS, **declared, **open_setup_values()}


def setup_keys_of_dataset(
    settings: Mapping[Any, Any], defaults: Mapping[str, Any]
) -> frozenset[str]:
    """The setup keys of ``settings``, the figure now, that belong to the open
    dataset rather than to the user: its screen always, and the font, text size
    and colors still as the dataset opened. ``defaults`` — what a setting is
    where the dataset records none."""
    opened = opened_values(defaults)

    def unchanged(key: str) -> bool:
        return bool(settings.get(key, opened.get(key)) == opened.get(key))

    text_keys = set(SETUP_OVERRIDE_SESSION_KEYS) - {*SCREEN_KEYS, *_COLOR_KEYS}
    own = {*SCREEN_KEYS, *filter(unchanged, text_keys)}
    # How the text is sized is one choice: a point size counts only while the
    # text isn't scaled to its boxes.
    if not own >= _SIZING_KEYS:
        own -= _SIZING_KEYS
    # The two colors go together, so the text stays readable.
    if unchanged("global_text_color") and (
        resolved_background_color(settings) == resolved_background_color(opened)
    ):
        own |= _COLOR_KEYS
    return frozenset(own)


def reapply_dataset_setup(held: Collection[str] = ()) -> None:
    """Put the open dataset's own setup back on the figure after a preset or
    *Reset* cleared the plot settings. ``held`` — the settings the preset
    itself holds, which stay.

    What the setup leaves open is the source's: its screen and font snap in
    again on the next run (`app.seed_canvas_state`)."""
    values = {k: v for k, v in open_setup_values().items() if k not in held}
    st.session_state.update(values)
    if "global_canvas_width" not in {*values, *held}:
        st.session_state.pop("_canvas_seeded_for", None)
    if "global_font_family" not in {*values, *held}:
        st.session_state.pop("_font_seeded_for", None)


def dataset_text_color() -> str | None:
    """The text color the open dataset's setup records, or ``None``."""
    color = open_setup_values().get("global_text_color")
    return None if color is None else str(color)


#: What the figure's setup keys held when ➕ Add dataset was opened. The add
#: screen publishes the answers the user chooses onto those shared keys as they
#: are given; leaving it — adding the dataset or cancelling — puts these back,
#: so the answers stay with the new dataset and never reach the one it was
#: opened over.
WIZARD_SETUP_BEFORE_KEY = "_wizard_setup_before"


def remember_setup_before_wizard() -> None:
    """Note the figure's setup keys as ➕ Add dataset opens."""
    if WIZARD_SETUP_BEFORE_KEY not in st.session_state:
        st.session_state[WIZARD_SETUP_BEFORE_KEY] = {
            key: st.session_state[key]
            for key in SETUP_OVERRIDE_SESSION_KEYS
            if key in st.session_state
        }


def restore_setup_before_wizard() -> None:
    """Put back the setup keys the add screen found (`remember_setup_before_wizard`)."""
    before = st.session_state.pop(WIZARD_SETUP_BEFORE_KEY, None)
    if before is None:
        return
    for key in SETUP_OVERRIDE_SESSION_KEYS:
        if key in before:
            st.session_state[key] = before[key]
        else:
            st.session_state.pop(key, None)


def save_dataset_setup_override(token: str, payload: dict[str, Any] | None) -> None:
    """✅ Save changes for a built-in or public dataset's Recording setup.

    ``payload`` (a ``SetupSnapshot.to_dict()``) becomes the dataset's own setup
    and applies to the figure at once, as an upload's saved setup does;
    ``None`` drops it — *Reset to the corpus's setup* — and puts back what the figure
    showed before it, so the corpus' declared screen snaps in again. Only this
    dataset's entry changes: another dataset's override is never touched.
    """
    overrides = dict(st.session_state.get(DATASET_SETUP_OVERRIDES_KEY) or {})
    if payload is None:
        overrides.pop(token, None)
        st.session_state[DATASET_SETUP_OVERRIDES_KEY] = overrides
        if st.session_state.get(SETUP_OVERRIDE_FOR_KEY) == token:
            restore_setup_override_stash()
        # Re-snap the canvas to what the source itself declares.
        st.session_state.pop("_canvas_seeded_for", None)
        return
    snapshot = SetupSnapshot.from_dict(payload, fallback=SetupSnapshot())
    overrides[token] = snapshot.to_dict()
    st.session_state[DATASET_SETUP_OVERRIDES_KEY] = overrides
    apply_setup_override(token, snapshot)


def _declared_setup_snapshot(choice: str | None) -> SetupSnapshot | None:
    """What a built-in source itself declares (``active_setup_snapshot``'s
    answer without an override), or ``None`` when it declares nothing."""
    declared = (
        choice in (ONESTOP_CHOICE, DEMO_CHOICE)
        or _public_dataset_monitor(choice) is not None
        # A public corpus reached by its own label rather than through the
        # `Public datasets` picker still declares a monitor in the registry.
        or bool((public_dataset_registry().get(choice) or {}).get("monitor"))
    )
    if not declared:
        return None
    snapshot = capture_setup_snapshot(
        {
            # The corpus declares its presentation monitor, so the screen is
            # measured (or assumed, where it declares only a canvas). The
            # physical size / viewing distance are *not* — no registry entry
            # records them, so they stay honestly "assumed".
            "screen": declared_screen_provenance(choice),
            "geometry": Provenance.ASSUMED,
            "text": Provenance.MEASURED,
        }
    )
    token = setup_override_token(choice)
    if token and st.session_state.get(SETUP_OVERRIDE_FOR_KEY) == token:
        # The live keys hold this dataset's override: the source's own values
        # are the ones it replaced, and its screen the one it declares.
        stashed = st.session_state.get(SETUP_OVERRIDE_RESTORE_KEY) or {}
        width, height, _ = resolve_source_monitor(choice, None, None, own_setup=False)
        fields = {"canvas_width": int(width), "canvas_height": int(height)}
        for key, name, cast in (
            ("global_monitor_width_mm", "monitor_width_mm", float),
            ("global_viewing_distance_mm", "viewing_distance_mm", float),
            ("global_base_font_size", "base_font_size", int),
            ("global_font_family", "font_family", str),
            ("global_line_spacing", "line_spacing", float),
            ("global_scale_text_to_boxes", "scale_text_to_boxes", bool),
        ):
            value = stashed.get(key)
            fields[name] = (
                cast(value) if value is not None else getattr(SetupSnapshot(), name)
            )
        snapshot = replace(snapshot, **fields)
    return snapshot


@st.cache_data(show_spinner=False, max_entries=8)
def _c_canvas_size(
    _words: pd.DataFrame | None,
    _fixations: pd.DataFrame | None,
    fingerprints: tuple[FrameKey, ...],  # noqa: ARG001 — the cache key
) -> tuple[int, int]:
    """`compute_canvas_size`, cached on the frames' fingerprints."""
    return compute_canvas_size(_words, _fixations)


def cached_canvas_size(
    words: pd.DataFrame | None, fixations: pd.DataFrame | None
) -> tuple[int, int]:
    """The data-extent screen estimate, without rescanning every row per rerun
    — ✏️ Edit dataset asks it on every render while its form is open."""
    return _c_canvas_size(
        words, fixations, (frame_fingerprint(words), frame_fingerprint(fixations))
    )


def source_setup_snapshot(
    data_choice: str | None,
    words: pd.DataFrame | None = None,
    fixations: pd.DataFrame | None = None,
) -> SetupSnapshot:
    """A built-in or public dataset's setup **as its source states it** — what
    ✏️ Edit dataset's *Reset to the corpus's setup* returns to.

    A corpus that declares its monitor reports it as measured; one that does
    not gets the extent of its data, estimated, as `data_source.snapshot_for`
    does.
    """
    declared = _declared_setup_snapshot(data_choice)
    if declared is not None:
        return declared
    width, height, authoritative = resolve_source_monitor(
        data_choice, None, None, own_setup=False
    )
    if not authoritative and (words is not None or fixations is not None):
        width, height = cached_canvas_size(words, fixations)
    return SetupSnapshot(
        canvas_width=int(width),
        canvas_height=int(height),
        screen_provenance=(
            declared_screen_provenance(data_choice)
            if authoritative
            else Provenance.ESTIMATED
        ),
        geometry_provenance=Provenance.ASSUMED,
        text_provenance=Provenance.ASSUMED,
    )


def active_setup_snapshot(
    data_choice: str | None = None,
) -> SetupSnapshot | None:
    """A source's recorded setup, or ``None`` when it has none.

    A stored upload carries the snapshot the wizard captured; a built-in or
    public dataset whose setup the user saved on ✏️ Edit dataset reports that
    (`dataset_setup_override`); a built-in corpus that declares a monitor
    reports it as ``MEASURED``; anything else has nothing to say, and saying
    nothing is the honest answer (a caller must not print "assumed 2560x1440"
    for a corpus that never claimed one).

    ``data_choice`` defaults to the active source, but callers that already know
    which source they are describing — `url_state._build_share_query` is handed one —
    should pass it rather than re-reading session state.
    """
    choice = data_choice if data_choice is not None else current_dataset_token()
    stored = (st.session_state.get("_datasets") or {}).get(choice)
    if isinstance(stored, dict) and isinstance(stored.get("setup"), dict):
        return SetupSnapshot.from_dict(stored["setup"], fallback=SetupSnapshot())
    if (override := dataset_setup_override(setup_override_token(choice))) is not None:
        return override
    if (declared := _declared_setup_snapshot(choice)) is not None:
        return declared
    # An unfinished import owns its own setup, even with another dataset open.
    if choice not in (None, UPLOAD_CHOICE):
        return None
    payload = st.session_state.get("_wizard_setup_snapshot")
    if isinstance(payload, dict):
        return SetupSnapshot.from_dict(payload, fallback=SetupSnapshot())
    return None
