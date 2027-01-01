"""Streamlit controls for the live figure and the trial export bundle."""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from functools import cached_property
from pathlib import PurePath
from typing import TYPE_CHECKING, Any, NamedTuple, cast

import pandas as pd
import streamlit as st

from ..dataio import dataset_credit
from ..dataio import metadata as _metadata_mod
from ..dataio.column_names import ColumnNames, active_all
from ..dataio.column_names import active as active_column_names
from ..dataio.data import (
    FrameKey,
    frame_fingerprint,
    text_column,
    trial_keys,
    vouch_for_frames,
)
from ..dataio.item_annotations import highlighted_kinds, records_of
from ..dataio.metadata import Grain
from ..dataio.selection import included_selection
from ..figures.animation_export import EXPORT_FRAME_CAP
from ..figures.bundle_snippet import BundleFiles, MetadataFile, bundle_code
from ..figures.code_snippet import INSTALL_COMMAND, SNIPPET_STATE_KEY, cite_comment
from ..figures.export import (
    DEFAULT_PATH_PATTERN,
    DEFAULT_PRINT_DPI,
    PATTERN_EXTRA_FIELDS,
    AllTrials,
    ArchiveNames,
    BundleContents,
    ExportOptions,
    ExportRequest,
    NamingExample,
    OneParticipant,
    OneText,
    OneTrial,
    PreviousBundle,
    Scope,
    SomeTrials,
    bulk_export,
    bundle_contents,
    bundle_member_names,
    count_export,
    describe_plan,
    missing_browser_note,
    naming_example,
    path_structure_error,
    pattern_error,
    plan_from_counts,
    resolve_export_path,
    scoped_trials,
    screen_choices,
    summarize_export,
    trial_pairs,
)
from ..figures.export_archive import DiskBundle, build_download
from ..figures.export_formats import TABLE_FORMAT_LABELS, TABLE_FORMATS
from ..figures.export_formats import table_format as as_table_format
from ..figures.export_status import (
    EXPORTER_VERSION,
    ExportStage,
    ExportStatus,
    format_duration,
    progress_caption,
)
from ..figures.export_video import bundle_minutes_limit, estimated_seconds
from ..figures.rail_settings import (
    build_figure_settings,
    replay_settings,
    snippet_settings_at_api_defaults,
)
from ..figures.view_request import ViewRequest
from ..shared import progress
from ..shared.constants import GENERATED_SOURCES, computed_measures_enabled, plural
from ..shared.icons import ICONS, md_literal
from ..shared.session_keys import (
    EXPORT_SELECTION,
    SELECTION_READING,
    SELECTION_STATE_KEYS,
    SINGLE_COMPARE_TOGGLE,
    SINGLE_PLAYBACK_SPEED,
)
from . import loading, original_screen
from .cite_button import render_cite_button
from .controls import selected_hover_text
from .data_source import current_dataset_name, current_dataset_token, uploaded_stimulus
from .fields import panel_field
from .selection_ui import render_include_selection
from .widget_model import ModelMenu

if TYPE_CHECKING:
    from types import ModuleType

    import plotly.graph_objects as go
    from streamlit.delta_generator import DeltaGenerator
    from streamlit.elements.lib.mutable_expander_container import ExpanderContainer

    from ..dataio.metadata import MetadataTable

#: The *Trials to include* radio's choices, in order. *All* is the whole dataset,
#: ignoring the trial filters; *All filtered trials* the current selection.
_SCOPE_CHOICES = (
    "This trial",
    "All",
    "All filtered trials",
    "All trials of one participant",
    "All trials of one text",
)


def _bundle_editor(
    st: ModuleType, grain: Grain | None = None, participant_key: str | None = None
) -> ModelMenu:
    """Retire a dataset's export controls when their source or parent changes."""
    from .widget_model import ModelMenu, dataset_owner

    def owner() -> tuple[Any, ...]:
        state = st.session_state
        source = dataset_owner()
        if grain is not None:
            attached = state.get(grain.session_key)
            if attached is not None:
                # Joining or replacing a stored table creates a new frame.
                vouch_for_frames(attached.frame)
                return (
                    *source,
                    attached.source_name,
                    frame_fingerprint(attached.frame),
                    attached.id_columns,
                    attached.participant_column,
                )
        if participant_key is not None:
            return (*source, state.get(participant_key))
        return source

    return ModelMenu(owner=owner)


def _bundle_field(
    st: ModuleType,
    kind: str,
    label: str,
    *,
    grain: Grain | None = None,
    participant_key: str | None = None,
    **options: Any,  # noqa: ANN401 — the widget's own arguments, passed through
) -> Any:  # noqa: ANN401 — whatever the widget returns
    return panel_field(
        st, kind, label, editor=_bundle_editor(st, grain, participant_key), **options
    )


def _render_scope_picker(
    st: ModuleType,
    combos: pd.DataFrame,
    key_prefix: str,
    *,
    combos_all: pd.DataFrame | None = None,
    selected_participant: str | None = None,
    selected_trial: str | None = None,
) -> Scope:
    """Render the scope radio + dependent selectors, and return the scope.

    The whole-dataset choice lives inside the "Trials to include" radio (an
    extra "All" option that ignores the trial filters) rather than as a
    separate checkbox; both "All" choices are always offered, since they
    coincide only when no filter is active.
    """
    label = _bundle_editor(st).draw(
        st.radio,
        "Trials to include",
        options=list(_SCOPE_CHOICES),
        # Default to the filtered subset (respect what the user narrowed to).
        index=2,
        key=f"{key_prefix}_scope",
        format_func=lambda label: (
            "All trials, ignoring filters" if label == "All" else label
        ),
        horizontal=True,
        label_visibility="collapsed",
    )
    active = combos_all if label == "All" and combos_all is not None else combos
    # Both the scope summary and the build plan need the screen selection
    # before counting trials.
    return _pick_scope(
        st,
        label,
        active,
        key_prefix,
        selected_participant=selected_participant,
        selected_trial=selected_trial,
    )


def _pick_scope(
    st: ModuleType,
    label: str,
    active: pd.DataFrame,
    key_prefix: str,
    *,
    selected_participant: str | None,
    selected_trial: str | None,
) -> Scope:
    """The scope radio choice ``label`` names, with the selectors it needs."""
    if label in ("All", "All filtered trials"):
        return AllTrials(ignore_filters=label == "All")
    if label == "This trial":
        return _pick_trial(st, active, key_prefix, selected_participant, selected_trial)
    if label == "All trials of one participant":
        return OneParticipant(
            None if active.empty else _pick_participant(st, active, key_prefix)
        )
    return _pick_text(st, active, key_prefix)


def _scope_select(
    st: ModuleType,
    name: str,
    options: list[str],
    key: str,
    *,
    participant_key: str | None = None,
) -> str | None:
    if key in st.session_state and st.session_state[key] not in options:
        st.session_state[key] = options[0] if options else None
    return cast(
        "str | None",
        _bundle_field(
            st,
            "selectbox",
            name,
            options=options,
            key=key,
            vocabulary=tuple(options),
            participant_key=participant_key,
        ),
    )


def _pick_participant(
    st: ModuleType, active: pd.DataFrame, key_prefix: str
) -> str | None:
    ids = sorted(active["participant_id"].dropna().astype(str).unique())
    return _scope_select(st, "Participant", ids, f"{key_prefix}_scope_pid")


def _pick_trial(
    st: ModuleType,
    active: pd.DataFrame,
    key_prefix: str,
    selected_participant: str | None,
    selected_trial: str | None,
) -> OneTrial:
    """*This trial*: the one on screen, else a participant's trial picked here."""
    if active.empty:
        return OneTrial(None, None)
    if selected_participant is not None and selected_trial is not None:
        return OneTrial(str(selected_participant), str(selected_trial))
    pid = _pick_participant(st, active, key_prefix)
    trials = active.loc[
        active["participant_id"].astype(str) == str(pid), "trial_id"
    ].astype(str)
    return OneTrial(
        pid,
        _scope_select(
            st,
            "Trial",
            sorted(trials.unique()),
            f"{key_prefix}_scope_trial",
            participant_key=f"{key_prefix}_scope_pid",
        ),
    )


def _pick_text(st: ModuleType, active: pd.DataFrame, key_prefix: str) -> OneText:
    """*All trials of one text*, by the trials' text id."""
    text_col = text_column(active)
    if active.empty:
        return OneText(None)
    if text_col is None:
        st.info(
            "These trials map no Text ID (their text IDs are only "
            "trial IDs), so they can't be exported by text."
        )
        return OneText(None)
    texts = sorted(active[text_col].dropna().astype(str).unique())
    return OneText(_scope_select(st, "Text", texts, f"{key_prefix}_scope_text"))


def _metadata_fields(
    attached: MetadataTable | None, key: str, grain: str
) -> tuple[str, ...] | None:
    """Keep an explicit publication selection when the attached table changes."""
    import streamlit as st

    if attached is None or not attached.fields:
        return None
    labels = {field.name: field.label for field in attached.fields}
    names = list(labels)
    state = st.session_state
    selection_key = f"{key}_selection"
    stored = state.get(key)
    if selection_key not in state:
        # A session from before explicit selections were tracked can already
        # have a partial or cleared picker. Preserve that choice.
        state[selection_key] = (
            tuple(stored) if stored is not None and set(stored) != set(names) else None
        )
    selection = state[selection_key]
    allowed = set(names if selection is None else selection)
    current = [name for name in names if name in allowed]
    if stored is None or list(stored) != current:
        state[key] = current

    def remember_selection() -> None:
        state[selection_key] = tuple(state[key])

    _bundle_field(
        st,
        "multiselect",
        f"{grain.title()} fields to include",
        options=names,
        format_func=labels.__getitem__,
        key=key,
        vocabulary=tuple(labels.items()),
        grain=Grain(grain),
        on_change=remember_selection,
        help=f"The {grain} ID is included with the fields you choose.",
    )
    if selection and not current:
        st.caption(
            f"The attached {grain} table has none of your selected fields. "
            "Choose fields to include this table in the bundle."
        )
    return None if selection is None else tuple(current)


#: Each grain's stem in its export field picker's widget key.
_FIELD_PICKER_STEMS = {
    "participant": "meta",
    "trial": "trial_meta",
    "text": "text_meta",
}


def _render_metadata_field_picker(
    key_prefix: str, grain: str
) -> tuple[str, ...] | None:
    """The export's field picker for one grain's attached metadata table."""
    from scanpath_studio.dataio import metadata as md

    key = f"{key_prefix}_{_FIELD_PICKER_STEMS[grain]}_fields"
    return _metadata_fields(md.active(md.Grain(grain)), key, grain)


def _render_naming_options(
    st: ModuleType, options: ExportOptions, example: NamingExample, key_prefix: str
) -> str:
    """Show the selected path and keep a mistyped pattern in the field for editing."""
    fields = example.fields
    available = ", ".join(
        f"`{{{k}}}`" for k in sorted(set(fields) | set(PATTERN_EXTRA_FIELDS))
    )
    heading, fields_slot = st.columns([4, 1], vertical_alignment="bottom")
    heading.markdown("### File naming")
    field_menu = "Placeholders"
    with fields_slot.popover(
        field_menu, help="The `{…}` fields the path pattern can use."
    ):
        st.markdown(available)
    path_pattern = _bundle_field(
        st,
        "text_input",
        "File path pattern",
        value=DEFAULT_PATH_PATTERN,
        key=f"{key_prefix}_path_pattern",
        help="Path inside the ZIP. Use `/` for folders and `{…}` placeholders.",
    )
    error = path_structure_error(path_pattern) or pattern_error(
        path_pattern, fields, field_menu=field_menu
    )
    if error:
        st.error(error)
        return ""
    if example.fixed_path:
        st.caption(f"Example: `{example.fixed_path}` (fixed bundle path)")
    elif example.artifact:
        plain, path = (
            resolve_export_path(
                path_pattern,
                fields,
                artifact=example.artifact,
                ext=example.ext,
                used=ArchiveNames(names),
            )
            for names in ((), bundle_member_names(options))
        )
        clash = (
            f" (`{plain}` is taken by another file in the bundle, so the next free "
            "name is used)"
            if path != plain
            else ""
        )
        st.caption(f"Example: `{path}`{clash}")
    return cast("str", path_pattern)


def _render_bundle_figures(st: ModuleType, key_prefix: str) -> ExportOptions:
    """Collect formats and print settings before the optional tables and layers."""
    # Figures are the headline artifact, so they lead with a single
    # multi-select of formats (pills) rather than a column of checkboxes.
    st.markdown("### Figures")
    fig_formats = (
        _bundle_field(
            st,
            "pills",
            "Formats",
            options=["PDF", "SVG", "PNG", "TIFF", "HTML"],
            selection_mode="multi",
            default=["PDF"],
            key=f"{key_prefix}_figfmts",
            help=(
                "PDF and SVG are vector images, PNG and TIFF are pixel images, and HTML is "
                "interactive. Creating PDF, SVG, PNG or TIFF files requires Chrome, Chromium or"
                " Edge. HTML needs no additional browser installation."
            ),
        )
        or []
    )
    include_pdf = "PDF" in fig_formats
    include_svg = "SVG" in fig_formats
    include_png = "PNG" in fig_formats
    include_html = "HTML" in fig_formats
    # Asked only while HTML is picked, as for the current figure above.
    html_self_contained = include_html and bool(
        _bundle_field(
            st,
            "checkbox",
            "Self-contained HTML (opens offline, larger file)",
            display="Self-contained HTML",
            value=False,
            key=f"{key_prefix}_html_self_contained",
            help=(
                "Include the plotting library so the bundle's HTML figures open offline "
                "(adds about 4.8 MB per figure). Otherwise, an internet connection is "
                "needed when you open them."
            ),
        )
    )
    # The bundle's static figures need a browser on the server,
    # which the current figure's PNG/SVG do not — said only when it is
    # missing, and only while one of those formats is picked.
    include_tiff = "TIFF" in fig_formats
    if note := missing_browser_note(
        static_formats=include_pdf or include_svg or include_png or include_tiff
    ):
        st.warning(note, icon=ICONS["warning"])
    # Only surface the scale stepper when PNG is on, and keep it narrow
    # with `width` (columns would nest inside the row's own): a 1–4 stepper
    # stretched across the whole field column reads as a text box.
    width_mm = None
    dpi = DEFAULT_PRINT_DPI
    if any(f in fig_formats for f in ("PDF", "SVG", "PNG", "TIFF")):
        width_mm = _bundle_field(
            st,
            "number_input",
            "Print width (mm)",
            min_value=1.0,
            max_value=1000.0,
            value=None,
            key=f"{key_prefix}_print_width",
            help="Leave empty to keep each figure’s own size.",
        )
    if width_mm and (include_png or include_tiff):
        dpi = _bundle_field(
            st,
            "number_input",
            "Print resolution (dpi)",
            min_value=50,
            max_value=1200,
            value=DEFAULT_PRINT_DPI,
            key=f"{key_prefix}_print_dpi",
        )
    if (include_png or include_tiff) and not width_mm:
        png_scale = _bundle_field(
            st,
            "number_input",
            "Image scale" if include_tiff else "PNG scale",
            min_value=1,
            max_value=4,
            value=2,
            width=140,
            key=f"{key_prefix}_scale",
            help="Higher values give sharper images and larger files.",
        )
    else:
        png_scale = int(st.session_state.get(f"{key_prefix}_scale", 2))
    compact_png = include_png and _bundle_field(
        st,
        "toggle",
        "Smaller PNG files",
        key=f"{key_prefix}_compact_pngs",
        help="Uses lossless compression to reduce file size. Building the ZIP takes longer.",
    )

    return ExportOptions(
        include_png=include_png,
        include_tiff=include_tiff,
        width_mm=width_mm,
        dpi=int(dpi),
        include_svg=include_svg,
        include_pdf=include_pdf,
        include_html=include_html,
        html_self_contained=html_self_contained,
        png_scale=int(png_scale),
        compact_png=compact_png,
    )


#: The *Videos* sizes, against the replay's own on screen.
_VIDEO_SCALES = (0.5, 0.75, 1.0, 1.5, 2.0)


def _render_bundle_videos(
    st: ModuleType, key_prefix: str, figures: ExportOptions, playback_speed: float
) -> ExportOptions:
    """``figures`` with the *Videos* choices: each trial's replay as MP4 or GIF.
    The size and the frame cap show at all times, greyed out until a format
    makes them count."""
    st.markdown("### Videos")
    formats = (
        _bundle_field(
            st,
            "pills",
            "Replay videos",
            options=["MP4", "GIF"],
            selection_mode="multi",
            default=[],
            key=f"{key_prefix}_videofmts",
            help=(
                "A video of each trial's replay, played with the Playback settings in "
                "Plot controls. MP4 files are usually smaller than GIF. Creating "
                "either requires Chrome, Chromium or Edge."
            ),
        )
        or []
    )
    idle = not formats
    scale = _bundle_field(
        st,
        "select_slider",
        "Resolution",
        options=list(_VIDEO_SCALES),
        value=1.0,
        format_func=lambda s: f"{s:g}×",
        disabled=idle,
        key=f"{key_prefix}_video_scale",
        help="At 1×, a video has the replay's size on screen. Lower values make "
        "smaller files; higher values make sharper images and larger files.",
    )
    capped = _bundle_field(
        st,
        "checkbox",
        f"At most {EXPORT_FRAME_CAP} frames per video",
        display="Frame cap",
        value=True,
        disabled=idle,
        key=f"{key_prefix}_video_cap",
        help=f"Draw at most {EXPORT_FRAME_CAP} frames for each video, so the export "
        "is quicker. Each video lasts as long as before; each kept frame is held "
        "a little longer.",
    )
    if note := missing_browser_note(videos=not idle):
        st.warning(note, icon=ICONS["warning"])
    if idle:
        return figures
    # Those settings are greyed out in Plot controls until Playback is on.
    st.caption(
        f"The videos play at ×{playback_speed:g}, with your **Playback settings**. "
        "To change them, turn on **Playback** in Plot controls."
    )
    return replace(
        figures,
        include_mp4="MP4" in formats,
        include_gif="GIF" in formats,
        video_scale=float(scale),
        video_frame_cap=EXPORT_FRAME_CAP if capped else None,
    )


def render_export_options(
    st_module: ModuleType,
    combos: pd.DataFrame,
    key_prefix: str = "export",
    *,
    combos_all: pd.DataFrame | None = None,
    title_pattern: str = "",
    caption_pattern: str = "",
    selected_participant: str | None = None,
    selected_trial: str | None = None,
    screen_options: list[str] | None = None,
    example_for: Callable[..., Any] = naming_example,
    playback_speed: float = 1.0,
) -> ExportOptions:
    """Render the bulk-export options UI and return a populated ExportOptions.

    ``screen_options`` are the dataset's screen ids (:func:`screen_choices`);
    when there are any, a *Screens* picker narrows the bundle to some of them.

    ``combos`` is the currently filtered trial pool; ``combos_all`` (when given)
    is the whole loaded dataset. Picking the "All" scope switches the scope
    picker — and the export itself — to ``combos_all`` so the trial filters
    are ignored. ``title_pattern``/``caption_pattern`` come from the Scanpath
    rail's **📐 Figure** → **Title & labels** — this panel has no
    copy of that setting of its own. ``playback_speed`` is the videos'.
    """
    st = st_module
    # No expander — the options are always displayed.
    with st.container():
        scope_help = (
            "Trial filters apply to every choice except *All trials, ignoring filters*."
        )
        if screen_options:
            scope_help += " The screen selection applies to all choices."
        st.markdown("### Trials to include", help=scope_help)
        # The whole-dataset choice lives inside the scope radio.
        scope = _render_scope_picker(
            st,
            combos,
            key_prefix,
            combos_all=combos_all,
            selected_participant=selected_participant,
            selected_trial=selected_trial,
        )
        screens = _render_screen_picker(st, screen_options or [], key_prefix)

        figures = _render_bundle_figures(st, key_prefix)
        figures = _render_bundle_videos(st, key_prefix, figures, playback_speed)
        st.markdown("### Also include")
        # Per-layer figure breakdown for publication editing.
        separable_layers = _bundle_field(
            st,
            "toggle",
            "Layers as separate files",
            value=False,
            key=f"{key_prefix}_layers",
            help="Export each visual layer as a separate file.",
        )
        # Layers are static vectors/rasters — HTML can't be split. When no
        # vector/raster format is picked, they fall back to SVG (which needs
        # Kaleido/Chrome, unlike the browser-free HTML the user chose), so warn.
        if separable_layers and not figures.raster_formats():
            st.caption(
                f"{ICONS['warning']} HTML figures can't be split, so the layers "
                "export as **SVG**, which needs Chrome, Chromium or Edge. Pick SVG, "
                "PDF, TIFF or PNG above to choose the layer format."
            )
        include_plot_config = _bundle_field(
            st,
            "toggle",
            "Settings file (JSON)",
            value=True,
            key=f"{key_prefix}_cfg",
            help="Include the figure's settings file.",
        )
        include_annotations = _bundle_field(
            st,
            "toggle",
            "Annotations (JSON)",
            value=False,
            key=f"{key_prefix}_annotations",
            help="Include the annotations on the exported trials, fixations and words "
            "as annotations.json, and flag and tag columns in the fixation and word "
            "tables. You can import it on "
            f"{ICONS['view_data']} Data Management → Annotations.",
        )
        table_choices = ["Fixations", "Raw gaze", "Word measures"]
        if computed_measures_enabled():
            table_choices.append("Computed measures")
        tabular = (
            _bundle_field(
                st,
                "pills",
                "Tabular data",
                options=table_choices,
                vocabulary=tuple(table_choices),
                selection_mode="multi",
                default=[],
                key=f"{key_prefix}_tabular",
                help=(
                    "Choose the data tables to include. Word measures are the reading "
                    "measures provided in your dataset; the app does not compute them."
                ),
            )
            or []
        )
        include_fixations = "Fixations" in tabular
        include_raw_gaze = "Raw gaze" in tabular
        include_measures = "Word measures" in tabular
        include_analysis_family = "Computed measures" in tabular
        any_table = bool(tabular)
        if any_table:
            table_format = as_table_format(
                _bundle_field(
                    st,
                    "segmented_control",
                    "Table format",
                    options=list(TABLE_FORMATS),
                    format_func=TABLE_FORMAT_LABELS.__getitem__,
                    default="csv",
                    key=f"{key_prefix}_fmt",
                )
            )
            combine_trials = _bundle_field(
                st,
                "toggle",
                "Combine all trials into one file per table",
                value=False,
                key=f"{key_prefix}_combine",
                help="Write each table once under aggregate/, with all exported "
                "trials in it, instead of one file per trial.",
            )
        else:
            table_format = as_table_format(st.session_state.get(f"{key_prefix}_fmt"))
            combine_trials = bool(st.session_state.get(f"{key_prefix}_combine", False))

        metadata_fields, trial_metadata_fields, text_metadata_fields = (
            _render_metadata_field_picker(key_prefix, grain)
            for grain in _FIELD_PICKER_STEMS
        )
        naming_slot = st.container()
        if title_pattern or caption_pattern:
            st.caption(
                "The figures use the title and caption set in Plot controls under "
                f"**{ICONS['figure']} Figure** → **Title & labels**."
            )

    from .data_source import current_dataset_name

    options = replace(
        figures,
        include_plot_config=include_plot_config,
        include_annotations=include_annotations,
        include_fixations=include_fixations,
        include_raw_gaze=include_raw_gaze,
        include_measures=include_measures,
        include_analysis_family=include_analysis_family,
        combine_trials=combine_trials,
        separable_layers=separable_layers,
        table_format=table_format,
        title_pattern=title_pattern,
        caption_pattern=caption_pattern,
        # This panel only runs inside the app, so the picker's label is
        # available; `pattern_fields` itself stays session-free.
        dataset_name=current_dataset_name(),
        metadata_fields=metadata_fields,
        trial_metadata_fields=trial_metadata_fields,
        text_metadata_fields=text_metadata_fields,
        scope=scope,
        screens=screens,
    )
    pool = (
        combos_all if options.export_unfiltered and combos_all is not None else combos
    )
    with naming_slot:
        try:
            example = example_for(options, scoped_trials(pool, scope))
        except ValueError as error:
            st.error(str(error))
            options.path_pattern = ""
        else:
            options.path_pattern = _render_naming_options(
                st, options, example, key_prefix
            )
    return options


def _render_screen_picker(
    st: ModuleType, screen_options: list[str], key_prefix: str
) -> tuple[str, ...] | None:
    """The *Screens* row: which screens of each multipart trial go in. Nothing
    picked is every screen (``None``); drawn only for a dataset with screens."""
    if not screen_options:
        return None
    key = f"{key_prefix}_screens"
    # A pick from another dataset names screens this one does not have.
    held = st.session_state.get(key)
    if held is not None:
        kept = [screen for screen in held if screen in screen_options]
        if kept != list(held):
            st.session_state[key] = kept
    picked = (
        _bundle_field(
            st,
            "multiselect",
            "Screens",
            options=screen_options,
            key=key,
            vocabulary=tuple(screen_options),
            placeholder="All screens",
            help="Export only these screens of each trial. Leave empty for all "
            "screens. Trials that show none of the picked screens are left out.",
        )
        or []
    )
    return tuple(cast("list[str]", picked)) if picked else None


def _dataset_table_names() -> dict[str, ColumnNames]:
    """The open dataset's column-name map per table, as the exporters take it."""
    return {
        table: active_column_names(st.session_state, table)
        for table in ("fixations", "words", "raw_gaze")
    }


def _render_redaction_notes(
    words_filtered: pd.DataFrame,
    fixations_filtered: pd.DataFrame,
    viz_settings: dict[str, Any],
) -> None:
    """With redaction on, name what a saved HTML can still show: the selected
    tooltip fields and the stimulus image."""
    if not viz_settings.get("redact_text"):
        return
    selected = selected_hover_text(
        words_filtered,
        fixations_filtered,
        viz_settings.get("word_hover_fields"),
        viz_settings.get("fixation_hover_fields"),
    )
    if selected:
        st.caption(
            "These selected tooltip fields can appear in saved HTML. Review them under Figure → Hover fields."
        )
        st.text(", ".join(selected))
    if viz_settings.get("show_stimulus_image"):
        st.caption(
            "The stimulus image can contain readable text. Turn it off under Stimulus to omit it."
        )


def _bundle_expander(*, editing: bool) -> ExpanderContainer | None:
    """The Export bundle expander, or None while the publication editor is open
    and the bundle's expander is closed."""
    if editing:
        bundle = st.expander(
            "Export bundle", key="publication_bundle", on_change="rerun"
        )
        return bundle if bundle.open else None
    # Outside the editor, opening and folding the panel stays in the browser.
    # A rerun just to fold it could interrupt a build.
    return st.expander(
        "Export bundle", expanded=st.session_state.get("publication_bundle", False)
    )


def bundle_figure_settings(
    viz_settings: dict[str, Any],
    *,
    line_spacing: float,
    scale_text_to_boxes: bool,
) -> dict[str, Any]:
    """The settings every figure of the export bundle is rebuilt with."""
    # The batch draws raw gaze when the rail does — forced off, a
    # raw-gaze-only dataset would export blank figures. Each trial's own
    # samples are handed to its figure inside `bulk_export`.
    bulk_settings = build_figure_settings(
        viz_settings, effective_show_raw_gaze=bool(viz_settings.get("show_raw_gaze"))
    )
    bulk_settings["line_spacing"] = line_spacing
    bulk_settings["scale_text_to_boxes"] = scale_text_to_boxes
    bulk_settings.update(
        {
            key: viz_settings[key]
            for key in (
                "show_stimulus_image",
                "stimulus_image_opacity",
                "stimulus_image_offset_x",
                "stimulus_image_offset_y",
                "stimulus_image_scale",
                "illustration_label",
            )
            if key in viz_settings
        }
    )
    if original_screen.is_shown():
        # The app put the open screen on its original image; the bundle does so
        # for the answer screens and draws the others' words.
        bulk_settings.update(
            show_stimulus_image=False,
            show_text=True,
            original_image_screens=sorted(original_screen.ANSWER_SCREENS),
        )
    # The export may include an uploaded page while another screen is open.
    if replacement := uploaded_stimulus():
        target, uri = replacement
        bulk_settings["stimulus_image_upload_target"] = target.page
        bulk_settings["stimulus_image_upload_uri"] = uri
    # The items picked by hand go on the figure of the reading they are in.
    reading = st.session_state.get(SELECTION_READING)
    picked = included_selection(st.session_state)
    if picked and isinstance(reading, tuple):
        _dataset, participant, trial, screen = reading
        bulk_settings.update(
            picked, picked_items_reading=(str(participant), str(trial), screen)
        )
    bulk_settings["data_source"] = current_dataset_token()
    # A dataset of the user's own can hold a built-in source's token as its name.
    bulk_settings["data_source_own"] = bulk_settings["data_source"] in (
        st.session_state.get("_datasets") or {}
    )
    bulk_settings["data_source_label"] = current_dataset_name()
    bulk_settings["dataset_references"] = dataset_credit.references(st.session_state)
    bulk_settings["synthetic_source"] = (
        bulk_settings["data_source"] in GENERATED_SOURCES
    )
    # The bulk export rebuilds every figure from scratch, so the drift
    # correction must ride along or the batch silently differs from
    # the corrected figure on screen. Applied per trial inside `bulk_export`
    # (figures only — the exported tables stay uncorrected by design).
    bulk_settings["align_algorithm"] = viz_settings.get("align_algorithm", "Off")
    bulk_settings["align_connectors"] = bool(viz_settings.get("align_connectors"))
    # The rail's title/caption pattern is the single source of truth —
    # bulk export reads it back rather than keeping its own copy.
    bulk_settings["title_pattern"] = viz_settings.get("title_pattern", "")
    bulk_settings["caption_pattern"] = viz_settings.get("caption_pattern", "")
    bulk_settings["preprocessing"] = dict(
        st.session_state.get("_preprocessing_settings") or {}
    )
    report = st.session_state.get("_preprocessing_report")
    bulk_settings["preprocessing_report"] = (
        report.to_dict("records") if isinstance(report, pd.DataFrame) else []
    )
    return bulk_settings


def bundle_replay_settings(viz_settings: Mapping[str, Any]) -> dict[str, Any]:
    """The *Playback settings* every video of the export bundle is made with,
    whether or not Replay is on in the plot."""
    speed = st.session_state.get(SINGLE_PLAYBACK_SPEED, 1.0)
    return {**replay_settings(viz_settings), "playback_speed": float(speed or 1.0)}


def bundle_metadata(bulk_settings: dict[str, Any]) -> dict[Any, Any]:
    """Each attached metadata table by grain, its fingerprint stamped on
    ``bulk_settings``."""
    # No `pixels_per_degree`: the export's saccade table gives amplitudes in px
    # only, with no visual-angle conversion.
    # Ship each attached metadata table with the bundle, as its own file.
    #
    # The **fingerprint** goes in the settings dict, not the frame. `sig` below
    # hashes `figure_settings` through `json.dumps(..., default=str)`, and
    # `default=str` on a DataFrame falls through to `repr(df)`, which pandas
    # truncates past 60 rows — so re-uploading a corrected table of the same
    # shape would produce an identical signature and serve the *stale* cached
    # zip, with the pre-edit `metadata/participants.csv` inside it. The frame itself
    # goes to the bundle beside the settings, unhashed. Each grain has its own
    # fingerprint: the tables can be attached, replaced or cleared
    # independently, so one shared signature would serve a stale zip whenever
    # only one of them changed.
    metadata = {}
    for grain in _metadata_mod.Grain:
        attached = _metadata_mod.active(grain)
        if attached is not None and not attached.frame.empty:
            bulk_settings[f"{grain}_metadata_fingerprint"] = frame_fingerprint(
                attached.frame
            )
            metadata[grain] = attached.frame
    return metadata


#: Set by Stop on a running bundle build, read (and dropped) by the next run
#: of the Export panel, which says the build was stopped. Internal: never on
#: the wire, never in the recovery cache.
_BULK_EXPORT_STOPPED = "_bulk_export_stopped"

#: The session's replaced disk bundle, which `DiskBundle.retire` keeps on disk
#: for a while so a download already under way can finish. One per session.
#: Internal: never on the wire, never in the recovery cache.
_BULK_EXPORT_RETIRED = "_bulk_export_retired"


def _retire_bulk_bundle(bundle: bytes | DiskBundle | None) -> None:
    """Let go of a replaced bundle without cutting off its download.

    A disk bundle is deleted after a grace period, or at once when the session
    retires another. A bundle held in memory needs nothing."""
    if not isinstance(bundle, DiskBundle):
        return
    earlier = st.session_state.get(_BULK_EXPORT_RETIRED)
    if earlier is not None and earlier is not bundle:
        earlier.close()
    st.session_state[_BULK_EXPORT_RETIRED] = bundle
    bundle.retire()


def _drop_bulk_export_cache() -> None:
    """Forget the session's bundle; its download keeps working for a while."""
    cache = st.session_state.pop("_bulk_export_cache", None)
    if cache:
        _retire_bulk_bundle(cache["data"])


def _bulk_export_task_key() -> tuple[Any, ...]:
    """The bundle build's progress task — one per session."""
    return ("bulk_export", loading.session_id())


def _stop_bulk_export(task_key: tuple[Any, ...], *, retry: bool = False) -> None:
    """Stop the build. A cancelled retry leaves its original download available."""
    progress.cancel(task_key)
    st.session_state[_BULK_EXPORT_STOPPED] = "retry" if retry else "build"
    if not retry:
        _drop_bulk_export_cache()


@st.cache_data(show_spinner=False, max_entries=16)
def _c_export_unit_count(
    _combos: pd.DataFrame,
    _words: pd.DataFrame,
    _fixations: pd.DataFrame,
    _raw_gaze: pd.DataFrame | None,
    frame_keys: tuple[FrameKey, ...],  # noqa: ARG001 — the cache key
    scope: Scope,
    screens: tuple[str, ...] | None,
) -> tuple[int, int] | None:
    """``(trials, screen units)`` the bundle will export, for the plan line
    above Build export. Cached on the four frames' fingerprints
    (``frame_keys``), the scope and the screens, since it walks every trial.

    ``None`` when screens contradict each other (Build export reports it) —
    returned, not raised, so that answer is cached too rather than re-walked
    on every rerun."""
    scoped = scoped_trials(_combos, scope)
    try:
        return count_export(scoped, _words, _fixations, _raw_gaze, screens)
    except ValueError:
        return None


@st.cache_data(show_spinner=False, max_entries=4)
def _c_bundle_contents(
    _request: ExportRequest,
    _options: ExportOptions,
    axes: tuple[str, str],  # noqa: ARG001 — the cache key
    frame_keys: tuple[FrameKey, ...],  # noqa: ARG001 — the cache key
    key: tuple[Any, ...],  # noqa: ARG001 — the cache key
) -> BundleContents | str:
    """*Preview bundle contents*, which walks every reading and takes seconds
    over a large corpus for a custom path pattern. Cached on the four frames'
    fingerprints (``frame_keys``), the axes and ``key``: the options, the
    settings (with the attached metadata tables' fingerprints), the names of
    the metadata fields a pattern can use, the column names and the annotations.

    An invalid plan's message is returned, not raised, so it is cached too."""
    try:
        return bundle_contents(_request, _options)
    except ValueError as error:
        return str(error)


@st.cache_data(show_spinner=False, max_entries=8)
def _c_export_screen_choices(
    _words: pd.DataFrame,
    _fixations: pd.DataFrame,
    _raw_gaze: pd.DataFrame | None,
    frame_keys: tuple[FrameKey, ...],  # noqa: ARG001 — the cache key
) -> list[str]:
    """The Export panel's *Screens* options, cached on the frames' fingerprints."""
    return screen_choices(_words, _fixations, _raw_gaze)


@dataclass(frozen=True, eq=False)
class ExportPool:
    """One coherent scope for both the preview and the exported tables."""

    combos: pd.DataFrame
    words: pd.DataFrame
    fixations: pd.DataFrame
    raw_gaze: pd.DataFrame

    @cached_property
    def keys(self) -> tuple[FrameKey, ...]:
        return tuple(
            frame_fingerprint(frame)
            for frame in (self.combos, self.words, self.fixations, self.raw_gaze)
        )


@dataclass(frozen=True, eq=False, kw_only=True)
class BundleSpec:
    """The print geometry and drawing settings shared by all exported trials."""

    canvas_width: int
    canvas_height: int
    base_font_size: int
    font_family: str
    x_field: str
    y_field: str
    figure_settings: dict[str, Any]
    color_categories: tuple[str, ...] | None = None
    stimulus_image_resolver: Callable[..., Any] | None = None
    metadata: dict[Any, Any] | None = None
    #: What the videos take beside ``figure_settings`` (`bundle_replay_settings`).
    replay_settings: dict[str, Any] = field(default_factory=dict)

    def settings_for(self, options: ExportOptions) -> dict[str, Any]:
        """The drawing settings of a bundle of ``options``: the replay's only
        count, and only then make a finished bundle stale, when it has videos."""
        if not options.video_formats():
            return self.figure_settings
        return {**self.figure_settings, **self.replay_settings}


def _bundle_unit_count(
    active: ExportPool, options: ExportOptions
) -> tuple[int, int] | None:
    """``(trials, screen units)`` the bundle will export, or None."""
    if active.combos.empty:
        return None
    # What Build export is about to write: a parent trial can hold many
    # screens, and each screen one file per format (and per layer).
    return _c_export_unit_count(
        active.combos,
        active.words,
        active.fixations,
        active.raw_gaze,
        active.keys,
        options.scope,
        options.screens,
    )


class _BuildRow(NamedTuple):
    """Build export and the slots that replace the previous run's messages."""

    run: bool
    stop_slot: DeltaGenerator
    warning_slot: DeltaGenerator
    status_slot: DeltaGenerator


def _render_build_button(
    options: ExportOptions,
    active: ExportPool,
    counts: tuple[int, int] | None,
    total_trials: int,
    *,
    replay_frames: int,
) -> _BuildRow:
    """Build export, disabled with the reason when there is nothing to build.
    ``replay_frames`` is the most frames a replay has."""
    plan = None if counts is None else plan_from_counts(*counts, options)
    minutes = 0
    if plan is not None and plan.video_files:
        formats = options.video_formats()
        frames = min(replay_frames, options.video_frame_cap or replay_frames)
        seconds = estimated_seconds(
            frames * plan.video_files // len(formats), formats, options.video_scale
        )
        minutes = math.ceil(seconds / 60)
    limit = bundle_minutes_limit() if minutes else None
    too_long = limit is not None and minutes > limit
    run_col, info_col = st.columns([1, 3])
    with run_col:
        nothing_ticked = not options.writes_anything()
        blocked = (
            "Correct the file path pattern above. Open Placeholders for the list of fields."
            if not options.path_pattern
            else "Choose at least one file to include."
            if nothing_ticked
            else "No trial matches the selected scope and screens."
            if active.combos.empty or counts == (0, 0)
            else "These videos take too long for one export here."
            if too_long
            else None
        )
        run = st.button(
            "Build export",
            type="primary",
            disabled=bool(blocked),
            help=blocked,
        )
        stop_slot = st.empty()
    if plan is None:
        if blocked:
            info_col.caption(blocked)
    else:
        summary = blocked or describe_plan(plan, total_trials=total_trials)
        if minutes:
            longest = (
                f"{minutes} min" if minutes < 60 else format_duration(minutes * 60)
            )
            subject = "video" if plan.video_files == 1 else "videos"
            summary += f" The {subject} can take about {longest}."
        info_col.caption(summary)
        if too_long:
            info_col.warning(
                "Other people use this server too, so the videos of one export can "
                f"take at most about {limit} min. Choose fewer trials or screens, one "
                "video format, a lower **Resolution** or **Frame cap**, or run the "
                "app on your computer.",
                icon=ICONS["warning"],
            )
    return _BuildRow(run, stop_slot, info_col.empty(), info_col.empty())


def _handle_interrupted_build(row: _BuildRow) -> None:
    """Stop a build an earlier run left going, or report a stop the user requested."""
    task_key = _bulk_export_task_key()
    if not row.run and progress.running(task_key):
        # A build an earlier run left going — the user clicked something else
        # mid-build. That run can no longer hand its bundle over, so stop it.
        progress.cancel(task_key)
    stopped = st.session_state.pop(_BULK_EXPORT_STOPPED, None)
    if stopped and not row.run:
        row.warning_slot.warning(
            "Retry stopped. The previous bundle is still available."
            if stopped == "retry"
            else "Export stopped, so no bundle was built. Click **Build export** to start again.",
            icon=ICONS["warning"],
        )


#: The settings that name the items picked by hand (`bundle_figure_settings`).
_PICKED_SETTINGS = (*SELECTION_STATE_KEYS, "picked_items_reading")


def _bundle_picks(settings: Mapping[str, Any], trials: pd.DataFrame) -> dict[str, Any]:
    """The part of ``settings`` that marks picked items in a bundle of
    ``trials``: empty when their reading is not one of them."""
    reading = settings.get("picked_items_reading")
    if reading is None or trials.empty:
        return {}
    participant, trial, _screen = reading
    own = trials["participant_id"].astype(str).eq(participant)
    if not (own & trials["trial_id"].astype(str).eq(trial)).any():
        return {}
    return {k: settings[k] for k in _PICKED_SETTINGS if k in settings}


def _with_picks(request: ExportRequest, picked: Mapping[str, Any]) -> ExportRequest:
    """``request`` marking ``picked`` in place of the items picked now."""
    settings = request.settings or {}
    kept = {k: v for k, v in settings.items() if k not in _PICKED_SETTINGS}
    return replace(request, settings={**kept, **picked})


class _BundleRequest(NamedTuple):
    """The bundle's request, and the keys its cached contents and its built
    zip are held under."""

    request: ExportRequest
    settings_key: str
    annotations_key: str
    names_key: str
    annotation_dataset: str | None
    color_categories: Any


def _bundle_request(
    active: ExportPool, spec: BundleSpec, options: ExportOptions
) -> _BundleRequest:
    """What the bundle exports, with the session's annotations when it asks
    for them and the dataset's column names."""
    figure_settings = spec.settings_for(options)
    # The session's annotations, only when the bundle writes them, or just the
    # marks its figures highlight. They are in the cache key then, so an edit
    # after a build is not served from the stale zip.
    import scanpath_studio.dataio.annotations as _annotations_mod

    annotation_records = None
    if options.include_annotations:
        annotation_records = _annotations_mod.current_records()
    elif kinds := highlighted_kinds(figure_settings):
        annotation_records = records_of(_annotations_mod.current_records(), kinds)
    # The file names the dataset its annotations were made on, as the
    # one 🗂️ Data → Annotations exports does.
    from scanpath_studio.ui.dataset_registry import dataset_display_name
    from scanpath_studio.ui.dataset_setup import active_setup_snapshot

    annotation_owner = _annotations_mod.current_dataset(st.session_state)
    annotation_dataset = None
    if annotation_owner is not None:
        annotation_dataset = dataset_display_name(annotation_owner)
    # A pick in the figure must not discard a finished bundle: the items it
    # marks are kept with it and compared on their own (`_bundle_picks`).
    settings_key = json.dumps(
        {k: v for k, v in figure_settings.items() if k not in _PICKED_SETTINGS},
        sort_keys=True,
        default=str,
    )
    # The figure on screen assigns category colours over the whole dataset's
    # labels, whichever trials the bundle exports.
    color_categories = spec.color_categories
    annotations_key = json.dumps(annotation_records, sort_keys=True, default=str)
    table_names = _dataset_table_names()
    # A renamed column changes every table's header.
    names_key = json.dumps(
        {t: n.to_payload() for t, n in table_names.items()}, sort_keys=True
    )
    request = ExportRequest(
        active.combos,
        active.words,
        active.fixations,
        canvas_width=spec.canvas_width,
        canvas_height=spec.canvas_height,
        base_font_size=spec.base_font_size,
        font_family=spec.font_family,
        x_field=spec.x_field,
        y_field=spec.y_field,
        # Each exported reading determines its own Illustration label.
        settings={
            k: v for k, v in figure_settings.items() if k != "illustration_reasons"
        },
        raw_gaze=active.raw_gaze,
        # The tables go out under the dataset's own names.
        column_names=table_names,
        metadata=spec.metadata or {},
        # Each trial's metadata rows, for `{table.field}`.
        metadata_rows_for=_metadata_mod.pattern_rows,
        annotation_records=annotation_records,
        annotation_dataset=annotation_dataset,
        stimulus_image_resolver=spec.stimulus_image_resolver,
        color_categories=color_categories,
        # Each settings file states the dataset's setup, as Share's does.
        setup=active_setup_snapshot(),
    )
    return _BundleRequest(
        request,
        settings_key,
        annotations_key,
        names_key,
        annotation_dataset,
        color_categories,
    )


def _render_bundle_preview(
    bundle: _BundleRequest,
    options: ExportOptions,
    active: ExportPool,
    axes: tuple[str, str],
) -> None:
    """*Preview bundle contents*: the files the bundle will hold, while open."""
    preview = st.expander(
        "Preview bundle contents", key="bulk_export_contents", on_change="rerun"
    )
    if preview.open and options.path_pattern:
        # The settings carry the attached tables' fingerprints; a pattern can
        # also name a field the table declares.
        metadata_fields = tuple(
            None if table is None else table.names
            for table in map(_metadata_mod.active, _metadata_mod.Grain)
        )
        contents = _c_bundle_contents(
            bundle.request,
            options,
            axes,
            active.keys,
            (
                repr(options),
                bundle.settings_key,
                metadata_fields,
                bundle.names_key,
                bundle.annotations_key,
            ),
        )
        if isinstance(contents, str):
            preview.error(contents)
        else:
            if options.width_mm and options.raster_formats():
                sizing = f"{options.width_mm:g} mm wide"
                if options.include_png or options.include_tiff:
                    sizing += f" · {options.dpi} dpi for raster figures"
                preview.caption(sizing)
            for note in contents.notes:
                preview.caption(note)
            preview.dataframe(pd.DataFrame(contents.files), hide_index=True)


#: What the bundle draws or does that its code leaves out: how the note names
#: it, and whether these settings have it.
_CODE_LEFT_OUT: dict[str, Callable[[Mapping[str, Any]], object]] = {
    "the original image of the answer screens": lambda s: s.get(
        "original_image_screens"
    ),
    "the drift correction": lambda s: s.get("align_algorithm", "Off") != "Off",
    "the preprocessing": lambda s: (s.get("preprocessing") or {}).get("enabled"),
    "the uploaded stimulus image": lambda s: (
        s.get("show_stimulus_image") and s.get("stimulus_image_upload_uri")
    ),
    "the stimulus image's alignment": lambda s: (
        s.get("show_stimulus_image")
        and (
            s.get("stimulus_image_offset_x")
            or s.get("stimulus_image_offset_y")
            or s.get("stimulus_image_scale", 1.0) != 1.0
        )
    ),
    "the reference you entered for the dataset": lambda s: any(
        ref.get("side") == "A" and ref.get("fields")
        for ref in s.get("dataset_references") or ()
    ),
}


def _code_scope(scope: Scope, filtered: ExportPool, whole: ExportPool) -> Scope:
    """``scope`` as a script names it. A script has no trial filters, so where
    they leave out some of the trials the scope covers, the rest are listed,
    unless they are one participant's or one text's trials."""
    if isinstance(scope, AllTrials) and scope.ignore_filters:
        return AllTrials()
    kept = scoped_trials(filtered.combos, scope)
    candidates: list[Scope] = [scope]
    for column, one in (
        ("participant_id", OneParticipant),
        (text_column(kept), OneText),
    ):
        if column in kept and kept[column].nunique(dropna=False) == 1:
            candidates.append(one(str(kept[column].iloc[0])))
    for candidate in candidates:
        if len(kept) == len(scoped_trials(whole.combos, candidate)):
            return candidate
    return SomeTrials(tuple(trial_pairs(kept)))


def _code_metadata(options: ExportOptions) -> dict[Grain, MetadataFile]:
    """The attached metadata tables the bundle writes or names, as files the
    code reads: under the name each was added with when that is a file's."""
    patterns = options.path_pattern + options.title_pattern + options.caption_pattern
    files = {}
    for grain in Grain:
        table = _metadata_mod.active(grain)
        if table is None or table.frame.empty:
            continue
        if options.metadata_fields_for(grain) == () and f"{{{grain}s." not in patterns:
            continue
        columns = table.id_columns or (table.id_column,)
        # The loader picks an ID column among all of the file's, and a table can
        # hold two that would do. Without the file as read, the app's own
        # column stands for one it may have had.
        raw = st.session_state.get(grain.raw_key)
        header = [grain.key] if raw is None else [str(c) for c in raw.columns]
        header = list(dict.fromkeys([*header, *columns]))
        named = grain.infer_id_column(
            pd.DataFrame([[""] * len(header)], columns=header)
        )
        file = PurePath(table.source_name).name
        files[grain] = MetadataFile(
            (file if PurePath(file).suffix else f"{grain}s.csv",),
            id_column=None if columns == (named,) else columns,
            participant_column=table.participant_column,
        )
    return files


def _names_own_columns(options: ExportOptions) -> bool:
    """Whether the bundle shows the dataset's own columns: in a table, or in
    a name, whose pattern can hold any."""
    patterns = ("path_pattern", "title_pattern", "caption_pattern")
    defaults = ExportOptions()
    return options.any_table() or any(
        getattr(options, name) != getattr(defaults, name) for name in patterns
    )


@st.cache_data(show_spinner=False, max_entries=8)
def _c_trial_keys(_frame: pd.DataFrame, fkey: FrameKey) -> set[Any]:
    """`data.trial_keys`, once per table."""
    del fkey  # the cache's key for the frame, not read
    return trial_keys(_frame)


def _needs_samples(chosen: pd.DataFrame, whole: ExportPool) -> bool:
    """Whether some of the ``chosen`` trials are recorded as raw gaze alone."""
    if whole.raw_gaze.empty:
        return False
    recorded = set().union(
        *(
            _c_trial_keys(t, frame_fingerprint(t))
            for t in (whole.words, whole.fixations)
        )
    )
    return not recorded.issuperset(trial_pairs(chosen))


def _bundle_code_state(
    spec: BundleSpec, whole: ExportPool, options: ExportOptions
) -> ViewRequest:
    """The bundle's figure settings as the code writes them: the plot's own
    screen, eye and font beside the settings every figure is built with."""
    drawn = st.session_state.get(SNIPPET_STATE_KEY)
    if not isinstance(drawn, ViewRequest):
        drawn = ViewRequest()
    given = spec.settings_for(options)
    settings = {
        **snippet_settings_at_api_defaults(given),
        "x_field": spec.x_field,
        "y_field": spec.y_field,
        "show_raw_gaze": bool(given.get("show_raw_gaze")) and not whole.raw_gaze.empty,
    }
    if given.get("show_stimulus_image") and "stimulus_image_opacity" in given:
        settings["stimulus_image_opacity"] = given["stimulus_image_opacity"]
    return ViewRequest(
        settings=settings,
        canvas=(int(spec.canvas_width), int(spec.canvas_height)),
        base_font_size=int(spec.base_font_size),
        font_family=spec.font_family,
        declared_font_family=drawn.declared_font_family,
        eye=drawn.eye,
        illustration_label=str(given.get("illustration_label", "Auto")).lower(),
        playback_speed=given.get("playback_speed", 1.0),
    )


def _code_notes(
    spec: BundleSpec, chosen: pd.DataFrame, metadata: Mapping[Grain, MetadataFile]
) -> tuple[str, ...]:
    """What the code leaves out of this bundle, and the files it can't name."""
    settings = spec.figure_settings
    left_out = [what for what, has in _CODE_LEFT_OUT.items() if has(settings)]
    if _bundle_picks(settings, chosen):
        left_out.append("the selected fixations and words")
    notes = []
    if left_out:
        *others, last = left_out
        listed = f"{', '.join(others)} and {last}" if others else last
        notes.append(f"The code leaves out {listed}.")
    if metadata:
        paths = ", ".join(
            f"`{path}`" for file in metadata.values() for path in file.paths
        )
        notes.append(
            f"The metadata was added in the app, so the code reads it from {paths}. "
            "Point it at your own files."
        )
    return tuple(notes)


def _render_bundle_code(
    options: ExportOptions, filtered: ExportPool, whole: ExportPool, spec: BundleSpec
) -> None:
    """*Code for this bundle*: the Python or the command that writes the same
    ZIP without the app, while open."""
    panel = st.expander(
        "Code for this bundle", key="bulk_export_code", on_change="rerun"
    )
    if not panel.open:
        return
    from .url_state import bundle_source, snippet_controls

    if whole.raw_gaze.empty:
        # The table is offered for every dataset, and lists nothing here.
        options = replace(options, include_raw_gaze=False)
    with panel:
        active = whole if options.export_unfiltered else filtered
        chosen = scoped_trials(active.combos, options.scope)
        if chosen.empty or not options.path_pattern or not options.writes_anything():
            st.caption("Choose the trials and files above to see the code.")
            return
        python, explicit = snippet_controls(
            "The compact code lists the choices that differ from the defaults. "
            "Select this to include the others too.",
            view="bundle",
        )
        scope = _code_scope(options.scope, filtered, whole)
        if isinstance(scope, SomeTrials):
            st.caption(
                f"The code lists the {len(chosen):,} trials that pass your filters."
            )
        state = _bundle_code_state(spec, whole, options)
        metadata = _code_metadata(options)
        code = bundle_code(
            bundle_source(
                current_dataset_token() or "",
                whole.words,
                whole.fixations,
                keep=_names_own_columns(options),
            ),
            state,
            replace(options, scope=scope),
            BundleFiles(metadata, samples=_needs_samples(chosen, whole)),
            explicit=explicit,
            extra_caveats=_code_notes(spec, chosen, metadata),
        )
        st.session_state["_bundle_code_current"] = code
        for note in code.caveats:
            st.caption(f"{ICONS['warning']} {note}")
        if python:
            _show_code(
                f"{cite_comment(python=True)}\n# {INSTALL_COMMAND}\n{code.python}",
                language="python",
                file_name="export_bundle.py",
            )
            return
        if code.cli_unsupported:
            st.caption(
                f"{ICONS['warning']} The `export` command doesn't cover "
                + ", ".join(code.cli_unsupported)
                + f". Use the {ICONS['python']} Python code instead."
            )
        if code.cli:
            _show_code(
                f"{cite_comment(python=False)}\n{INSTALL_COMMAND}\n\n{code.cli}",
                language="bash",
                file_name="export_bundle.sh",
            )


#: The most lines of code drawn on the page. The browser slows down on a block
#: of many thousands, so a longer one is a file to download.
_CODE_LINES_SHOWN = 2000


def _show_code(code: str, *, language: str, file_name: str) -> None:
    """``code``, scrolling inside its block when it lists many trials."""
    lines = code.count("\n") + 1
    if lines > _CODE_LINES_SHOWN:
        st.caption(f"The code is {lines:,} lines long, so it comes as a file.")
        st.download_button(
            "Download the code", code, file_name, key="bulk_export_code_file"
        )
        return
    st.code(code, language=language, height=480 if lines > 40 else "content")


@dataclass
class ExportIndicator:
    """Show one step at a time for a clip or bundle, in the final result's slot."""

    slot: DeltaGenerator
    caption: Callable[[ExportStatus], str]
    elapsed_s: float = 0.0

    def update(self, status: ExportStatus) -> None:
        self.elapsed_s = status.elapsed_s
        if status.stage in (ExportStage.READY, ExportStage.ERROR):
            self.slot.empty()
        elif status.stage != ExportStage.FINALIZING and status.fraction is not None:
            # ZIP compression can carry the final reading count, but the count
            # says nothing about how much compression is left.
            self.slot.progress(status.fraction, text=self.caption(status))
        else:
            elapsed = f" · {self.elapsed_s:.1f}s" if self.elapsed_s else ""
            self.slot.status(f"{status.message}{elapsed}")


def _build_bundle(
    row: _BuildRow,
    request: ExportRequest,
    options: ExportOptions,
    *,
    cache: dict[str, Any] | None,
    retry: bool,
    sig: tuple[Any, ...],
) -> dict[str, Any] | None:
    """Build or repair a bundle and return the session's resulting cache."""
    task_key = _bulk_export_task_key()
    row.status_slot.status("Preparing the export bundle…")
    indicator = ExportIndicator(row.status_slot, progress_caption)
    row.stop_slot.button(
        "Stop",
        key="bulk_export_stop",
        on_click=_stop_bulk_export,
        args=(task_key,),
        kwargs={"retry": retry},
        help="Stop this retry and keep the existing bundle."
        if retry
        else "Stop after the current screen, or the current frame of a video.",
    )
    try:
        with progress.task(task_key, title="Building the export bundle"):
            # A retry repairs the bundle this same signature built.
            bundle, built_progress = build_download(
                bulk_export,
                request,
                options,
                resume=PreviousBundle(
                    cast("dict[str, Any]", cache)["data"],
                    cast("dict[str, Any]", cache)["progress"],
                )
                if retry
                else None,
                status_callback=indicator.update,
            )
    except Exception as exc:
        if not retry:
            _drop_bulk_export_cache()
            cache = None
        row.warning_slot.warning(f"Couldn't build the export bundle: {exc}")
        return cache
    finally:
        row.stop_slot.empty()
        row.status_slot.empty()
    replaced = cache["data"] if cache else None
    cache = {"sig": sig, "data": bundle, "progress": built_progress}
    st.session_state["_bulk_export_cache"] = cache
    # A retry with nothing left to repair hands back the same bundle.
    if replaced is not bundle:
        _retire_bulk_bundle(replaced)
    return cache


def _render_bundle_download(cache: dict[str, Any], status_slot: DeltaGenerator) -> None:
    """The built bundle: what was made and what failed, Retry for failed
    figures, and its download — a partial zip still downloads."""
    bundle = cache["data"]
    built_progress = cache["progress"]
    # What was made and what failed; a partial zip still downloads.
    built = summarize_export(built_progress, len(bundle))
    getattr(status_slot, built.level)(built.message, icon=ICONS[built.level])
    if built_progress.missing_stimulus_images:
        count = built_progress.missing_stimulus_images
        st.warning(
            f"No readable stimulus image for {count:,} exported {'screen' if count == 1 else 'screens'}. Those figures omit the image."
        )
    if built_progress.errors:
        with st.expander(
            f"Export errors ({len(built_progress.errors):,})",
            expanded=built.expand_errors,
        ):
            for err in built_progress.errors:
                st.write(err)
    if built_progress.retryable_figures:
        st.button(
            "Retry failed files",
            on_click=st.session_state.__setitem__,
            args=("_bulk_retry_requested", True),
            help="Keep the successful files and retry the failed figures, layers "
            "and videos.",
        )
    filename = f"scanpath_export_{pd.Timestamp.now():%Y%m%d_%H%M%S}.zip"  # local time
    if isinstance(bundle, DiskBundle):
        st.link_button(
            "⬇ Download bundle (zip)",
            bundle.download_url(filename),
            type="primary",
        )
    else:
        st.download_button(
            "⬇ Download bundle (zip)",
            data=bundle,
            file_name=filename,
            mime="application/zip",
            type="primary",
        )


def _selection_summary(
    scope: Scope, counts: tuple[int, int], *, multipart: bool
) -> str:
    """The scope after the screen selection, using the build's own counts."""
    trials, screens = counts
    parts = [f"**{plural(trials, 'trial')}**"]
    if multipart:
        parts.append(f"**{plural(screens, 'screen')}**")
    if (
        isinstance(scope, OneTrial)
        and scope.participant is not None
        and scope.trial is not None
    ):
        parts.extend(
            [
                f"Participant {md_literal(scope.participant)}",
                f"Trial {md_literal(scope.trial)}",
            ]
        )
    elif isinstance(scope, AllTrials) and scope.ignore_filters:
        parts.append("Trial filters ignored")
    return " · ".join(parts)


def render_bulk_export(
    filtered: ExportPool,
    whole: ExportPool,
    spec: BundleSpec,
    *,
    selected: tuple[str, str],
) -> None:
    """Preview, build and download from the same selected pool."""
    screen_options = _c_export_screen_choices(
        whole.words, whole.fixations, whole.raw_gaze, whole.keys[1:]
    )
    figure_settings = spec.figure_settings
    x_field, y_field = spec.x_field, spec.y_field
    selected_participant, selected_trial = selected

    def example_for(options: ExportOptions, scoped: pd.DataFrame) -> NamingExample:
        pool = whole if options.export_unfiltered else filtered
        return naming_example(
            options,
            scoped,
            pool.words,
            pool.fixations,
            pool.raw_gaze,
            settings=figure_settings,
            axes=(x_field, y_field),
            column_names=active_all(st.session_state),
            metadata_rows_for=_metadata_mod.pattern_rows,
        )

    summary = st.container()
    options = render_export_options(
        st,
        filtered.combos,
        key_prefix="bulk_export",
        combos_all=whole.combos,
        title_pattern=figure_settings.get("title_pattern", ""),
        caption_pattern=figure_settings.get("caption_pattern", ""),
        selected_participant=selected_participant,
        selected_trial=selected_trial,
        screen_options=screen_options,
        example_for=example_for,
        playback_speed=float(spec.replay_settings.get("playback_speed") or 1.0),
    )
    active = whole if options.export_unfiltered else filtered
    counts = _bundle_unit_count(active, options)
    if counts is not None:
        summary.caption(
            _selection_summary(options.scope, counts, multipart=bool(screen_options))
        )
    bundle = _bundle_request(active, spec, options)
    _render_bundle_preview(bundle, options, active, (x_field, y_field))
    row = _render_build_button(
        options,
        active,
        counts,
        len(whole.combos),
        replay_frames=int(spec.replay_settings.get("anim_max_frames") or 360),
    )
    _handle_interrupted_build(row)
    _render_bundle_code(options, filtered, whole, spec)
    sig = (
        *active.keys,
        int(spec.canvas_width),
        int(spec.canvas_height),
        int(spec.base_font_size),
        str(spec.font_family),
        str(x_field),
        str(y_field),
        bundle.settings_key,
        bundle.color_categories,
        repr(options),
        bundle.annotations_key,
        bundle.annotation_dataset,
        EXPORTER_VERSION,
        bundle.names_key,
        bool(st.session_state.get(EXPORT_SELECTION, True)),
    )
    cache: dict[str, Any] | None = st.session_state.get("_bulk_export_cache")
    if cache and cache.get("sig") != sig:
        _drop_bulk_export_cache()
        cache = None

    retry = bool(
        st.session_state.pop("_bulk_retry_requested", False)
        and cache
        and cache["progress"].retryable_figures
    )
    # Clear the previous download and retry controls before a new build can block.
    download_slot = st.empty()
    picked = _bundle_picks(figure_settings, scoped_trials(active.combos, options.scope))
    if row.run or retry:
        # A retry adds the missing files to the bundle, marked as the rest are.
        marked = cache["picked"] if retry and cache else picked
        cache = _build_bundle(
            row,
            _with_picks(bundle.request, marked),
            options,
            cache=cache,
            retry=retry,
            sig=sig,
        )
        if cache:
            cache["picked"] = marked

    if cache and cache.get("sig") == sig:
        with download_slot.container():
            _render_bundle_download(cache, row.status_slot)
            if picked != cache["picked"]:
                st.caption(
                    "The selection has changed since this bundle was built. "
                    "Build it again to update the marks."
                )


@dataclass(frozen=True, eq=False, kw_only=True)
class CurrentFigure:
    """The live plot or replay and the actions bound to that view."""

    figure: go.Figure | None
    plot_id: str
    title: str
    animate: bool
    replay: Any
    settings_for: Callable[[], dict[str, Any]]
    save: Callable[[], None]
    print_size: Callable[[], dict[str, Any]]


def render_current(
    current: CurrentFigure, filtered: ExportPool, viz_settings: dict[str, Any]
) -> bool:
    """Show the live figure and return whether its publication editor is open."""
    from . import publication_ui

    st.markdown("#### Current figure")
    _render_redaction_notes(filtered.words, filtered.fixations, viz_settings)
    render_include_selection()
    quick_export = st.container()
    editing = publication_ui.render(
        current.figure,
        title=current.title,
        kind="replay" if current.animate else "scanpath",
        plot_id=current.plot_id,
        replay=current.replay,
        settings_for=current.settings_for,
    )
    publication_ui.render_saved()
    # The credit and references are shared by all downloads in this tab.
    render_cite_button(st, key="single_export", what="these exports")
    if editing:
        return True
    with quick_export:
        if current.animate and current.replay is not None:
            current.save()
        elif current.animate or current.figure is None:
            st.caption(
                "No figure to export for this selection. You can still export the tables in Export bundle."
            )
        else:
            current.save()
            if (current.figure.layout.meta or {}).get("scanpath_panels"):
                from . import panel_proof_ui

                panel_proof_ui.render(
                    current.figure, current.print_size(), current.settings_for
                )
    return False


def render_bundle(
    filtered: ExportPool,
    whole: ExportPool,
    *,
    editing: bool,
    animate: bool,
    selected: tuple[str, str],
    spec_for: Callable[[], BundleSpec],
) -> None:
    """Collect the expensive whole-dataset settings only for an open bundle panel."""
    st.caption(
        "Choose trials in **Export bundle** for a ZIP of figures, videos, tables or "
        "settings."
    )
    bundle = _bundle_expander(editing=editing)
    if bundle is None:
        return
    if st.session_state.get(SINGLE_COMPARE_TOGGLE):
        bundle.caption("The bundle draws each trial alone, without the comparison.")
    if animate:
        bundle.caption("To export each trial's replay, pick a format under **Videos**.")
    with bundle:
        render_bulk_export(filtered, whole, spec_for(), selected=selected)
