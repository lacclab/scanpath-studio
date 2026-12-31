"""Deep links, plot-config save/restore, share links, and view-nav state.

The URL/deep-link contract, the plot-config save/restore round-trip, the
Share-link builder/widget, and the Corpus⇄Scanpath view toggle live in this one
focused module. ``app.py`` imports these; nothing here imports back from
``app`` (no cycle).
"""

from __future__ import annotations

import json
import math
import os
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, SupportsFloat, TypeGuard, cast
from urllib.parse import parse_qsl, urlencode

import pandas as pd
import streamlit as st

from scanpath_studio.ui import original_screen
from scanpath_studio.ui.cite_button import render_cite_button
from scanpath_studio.ui.html_embed import embed_html_iframe

from ..dataio import sample_store
from ..dataio.column_names import (
    is_multipleye_entry,
)
from ..dataio.corpora import LINK_TOKENS, find_dataset
from ..dataio.data import share_dataset_fingerprint
from ..dataio.dataset_identity import (
    dataset_share_id,
    match_upload,
    own_dataset_names,
)
from ..dataio.experimental_setup import format_provenance_param, parse_provenance_param
from ..dataio.item_annotations import clean_tags
from ..dataio.mapping_document import MappingDocument
from ..dataio.readings import reading_key
from ..dataio.selection import included_selection, picked_names
from ..figures.authoring import (
    DEFAULT_LAYOUT,
    authoring_json,
    default_events,
    draft_filename,
    layout_text,
    parse_authoring_document,
    sample_draft,
)
from ..figures.chart_axes import GAZE_OVER_TIME
from ..figures.code_snippet import (
    DEFAULT_OUTPUT,
    INSTALL_COMMAND,
    SNIPPET_STATE_KEY,
    SOURCE_AUTHOR,
    SOURCE_DEMO,
    SOURCE_ONESTOP,
    SOURCE_SYNTHETIC,
    SOURCE_UNKNOWN,
    SOURCE_UPLOAD,
    UNKNOWN_SOURCE_NOTE,
    SnippetSource,
    app_code,
    cite_comment,
    own_columns,
    reproduction_code,
    upload_caveats,
    upload_source,
)
from ..figures.compared_readings import (
    COMPARED,
    ComparedReading,
    ReadingFiles,
    chosen_window,
    compare_value,
    parse_compare_value,
    read_compared,
    shared_extras,
    window_pair,
)
from ..figures.figure_mode import Mode
from ..figures.figure_style import (
    COLOR_BARS,
    COLORSCALES,
    COMPARE_SIDE_LETTERS,
    CUSTOM_PALETTE,
    DEFAULT_FIXATION_HOVER_FIELDS,
    DEFAULT_WORD_HOVER_MEASURE,
    FIXATION_DURATION_FLAGS,
    FIXATION_FLAG_CATEGORIES,
    FIXATION_FLAG_MARKERS,
    FIXATION_FLAG_MODES,
    LEGEND_KIND_LABELS,
    MAX_COMPARE_SCANPATHS,
    NO_SACCADE_TYPES,
    PALETTES,
    SACCADE_CLASS_EDITABLE,
    SACCADE_CLASS_ORDER,
    UNIFORM_COLOR_FIELD,
    background_state,
    default_word_hover_fields,
)
from ..figures.link_defaults import latest_version, link_version, shorten
from ..figures.presets import palette_state
from ..figures.settings_document import (
    LAYER_STATE_KEYS,
    REPLAY_ONLY_FIXATIONS,
    SECTIONS,
    editor_sections,
    has_plot_section,
    read_document,
    uses_released_sections,
)
from ..figures.settings_kinds import (
    BOUNDS,
    HEX_COLOR,
    LINK_PARAMS,
    MAX_LINK_VALUE_CHARS,
    SETTINGS,
    Bounded,
    Choice,
    Color,
    Text,
    Toggle,
    clamp,
    coerce_bool,
    legend_size,
    parse_fixation_window,
    parse_playback_speed,
    read_link_value,
    read_text,
    sanitize_session_value,
    strip_markup,
)
from ..figures.view_links import (
    AUTHORING_LINK_SOURCES,
    CORPUS_SOURCE_TOKEN,
    GATED_URL_PARAMS,
    REMOVED_LINK_SOURCES,
    SHAREABLE_SOURCES,
    corpus_slugs,
    legend_state,
    options_state,
    settings_params,
    shown_link_value,
    slugify_corpus,
    state_options,
)
from ..figures.view_request import LINK_ALIASES, ViewRequest, encode_link, link_params
from ..shared import documents, link_names
from ..shared.constants import (
    AUTHOR_CHOICE,
    DATA_CURRENT,
    DATA_WORKSPACE_REQUEST,
    DEMO_CHOICE,
    MANUAL_SAMPLE_CHOICES,
    ONESTOP_CHOICE,
    PUBLIC_DATASETS_CHOICE,
    SETUP_OVERRIDE_SESSION_KEYS,
    SYNTHETIC_CHOICE,
    VIEW_DATA,
    VIEW_SCANPATH,
    builtin_source,
    builtin_token,
    drift_correction_enabled,
    plural,
    preprocessing_enabled,
    upload_identity,
)
from ..shared.documents import DocumentError
from ..shared.icons import ICONS, md_literal
from ..shared.session_keys import (
    AUTO_REPLAY_FIXATIONS,
    COMPARE_CORPUS_PARAM,
    COMPARE_DATASET_DIGEST_PARAM,
    COMPARE_DATASET_ID_PARAM,
    COMPARE_DATASET_PARAM,
    COMPARE_EXTRA_COUNT,
    COMPARE_EXTRA_FIX_RANGE_PARAMS,
    COMPARE_EXTRA_FIX_RANGES,
    COMPARE_EXTRA_PARAMS,
    COMPARE_EXTRA_SLOTS,
    COMPARE_EXTRA_STATE_KEYS,
    COMPARE_EXTRA_STYLE_PARAMS,
    COMPARE_FIX_RANGE_PARAM,
    COMPARE_IDENTITY_STATE_KEY,
    COMPARE_LAYOUT_PARAM,
    COMPARE_PARAM,
    COMPARE_SCREEN_PARAM,
    COMPARE_SOURCE_PARAM,
    COMPARE_SOURCE_STATE_KEY,
    COMPARE_STIMULUS_PARAM,
    COMPARE_STYLE_PARAMS,
    EXPORT_PARAMS,
    FIX_RANGE_ALL_TRIALS_PARAM,
    FIX_RANGE_PARAM,
    FIXATION_FLAG_TAGS,
    GLOBAL_SHOW_FIXATIONS,
    HIGHLIGHT_TAGS,
    LEGEND_PARAMS,
    LINK_HANDED_OVER_STATE_KEY,
    LINK_SETUP_STATE_KEY,
    LINK_STATE_KEYS,
    MATCH_COLUMNS_PARAM,
    MATCH_LINK_STATE_KEY,
    MATCH_SELECTED_PARAM,
    MATCH_SHARE_STATE_KEY,
    MATCH_VIEW_LINK_VALUES,
    MULTI_N_COLS,
    MULTI_SHOW_SELECTED,
    MULTI_VIEW,
    MULTI_VIEW_OVERLAY,
    ORIGINAL_SCREEN_SHOWN,
    PARAM_CORPUS,
    PARAM_DATASET,
    PARAM_DATASET_DIGEST,
    PARAM_DATASET_ID,
    PARAM_LINK_DEFAULTS,
    PARAM_MATCH,
    PARAM_MATCH_VIEW,
    PARAM_PREPARE,
    PENDING_COMPARE_STATE_KEY,
    PLOT_CONFIG_SCHEMA_VERSION,
    PUBLIC_DATASET_CHOICE,
    REPLAY_FIXATIONS_PARAM,
    SAME_DATASET,
    SELECTION_READING,
    SELECTION_STATE_KEYS,
    SETUP_PARAMS,
    SETUP_PROVENANCE_PARAM,
    SETUP_PROVENANCE_STATE_KEY,
    SINGLE_ANIMATE,
    SINGLE_COMPARE_FIX_RANGE,
    SINGLE_COMPARE_SCREEN_ID,
    SINGLE_COMPARE_TOGGLE,
    SINGLE_DATA_PANEL,
    SINGLE_FIX_RANGE,
    SINGLE_FIX_RANGE_ALL_TRIALS,
    SINGLE_SCREEN_ID,
    TRIAL_SUMMARY_FIELDS,
    TRIAL_SUMMARY_SEEDED,
    compare_extra_key,
    compare_filter_state_keys,
    compare_state_keys,
)
from .controls import (
    clear_replay_layer_restore,
    color_field_options,
    forget_color_range,
    forget_design_selection,
    fresh_settings,
    numeric_field_options,
)
from .data_source import current_dataset_token
from .mapping_ui import claim_mapping
from .selection_ui import render_include_selection
from .widget_model import edit_model

# URL query-param → session_state key map for the deep-link API. Used by
# `apply_url_preset()` to preset widgets when the page is opened from an
# external tool with a deep link.
#
# Selection prefixes — the trial pickers a URL deep link seeds so the link lands
# on the requested trial. There's only the Scanpath view's `single` picker: the
# Comparisons subtab reuses that same selection instead of rendering its own
# `select_trial`, so there's no second picker to seed. Keep this list in sync
# with the `key_prefix=` values passed to `select_trial` in tabs.py.
_SELECTION_PREFIXES = ("single",)


#: The settings file's `design` section: the finer design choices, each
#: under its link param's name.
_DESIGN_PARAMS = (
    "heatmap_opacity_auto",
    "heatmap_opacity",
    "title_font_size",
    "caption_font_size",
    "caption_color",
    "show_plot_frame",
    "show_credit",
    "plot_frame_color",
    "saccade_arrow_size",
    "anim_grow_start",
    "anim_fade_opacity",
    "fixation_outline_width",
    "fixation_outline_color",
    "coordinate_grid_font_size",
    *(
        f"{bar}_colorbar_{name}"
        for bar in COLOR_BARS
        for name in ("thickness", "length_auto", "length")
    ),
)


#: The settings a source's own declared monitor or typeface overwrites
#: the first time that source is seeded (`app.seed_canvas_state`: the canvas
#: pair, and `dataset_setup.FONT_SNAP_KEYS`). A link that carries one names it under
#: `LINK_SETUP_STATE_KEY`, so the snap keeps the sender's value. A recording
#: setup the recipient saved for that dataset (`dataset_setup.apply_setup_override`) is
#: applied on the same first seeding, and keeps a linked value the same way.
_SOURCE_SNAPPED_KEYS = frozenset(
    {
        "global_canvas_width",
        "global_canvas_height",
        "global_base_font_size",
        "global_font_family",
        "global_scale_text_to_boxes",
        *SETUP_OVERRIDE_SESSION_KEYS,
    }
)


def _current_link_params() -> Mapping[str, str]:
    """Read Streamlit's query once, including the last value for repeated keys."""
    query = st.query_params
    return link_params(query.to_dict() if hasattr(query, "to_dict") else query)


def _link_handed_over(part: str, signature: object) -> bool:
    """Whether this session already took ``part`` from a link that said
    ``signature`` there. Another link, or a new session, hands it over again.

    For a key the app removes again: `setdefault` on every rerun would refill
    it from the address bar, over what the user has done since."""
    seen = st.session_state.get(LINK_HANDED_OVER_STATE_KEY) or {}
    return bool(part in seen and seen[part] == signature)


def _mark_link_handed_over(part: str, signature: object) -> None:
    """Record ``part`` as taken. Call it after the keys are written: a run
    stopped in between then writes them again."""
    seen = st.session_state.get(LINK_HANDED_OVER_STATE_KEY) or {}
    st.session_state[LINK_HANDED_OVER_STATE_KEY] = {**seen, part: signature}


def _incoming_param(param: str) -> str:
    """The spelling the reader saw in the URL, for its notices."""
    current = LINK_ALIASES.get(param)
    if current and st.query_params.get("v") == "2" and current in st.query_params:
        return current
    return param


def warn_invalid_link_param(param: str, raw: object) -> None:
    st.warning(
        f"Ignored the link's invalid {_incoming_param(param)}={shown_link_value(raw)}."
    )


def _link_replay_draws_fixations(qp: Mapping[str, str]) -> bool:
    """Whether a link that opens a replay with ``show_fixations=0`` draws them.

    Released links without a replay switch always drew fixations. Version 2
    honors the fixation switch in either mode."""
    raw = qp.get(REPLAY_FIXATIONS_PARAM)
    if raw is None:
        return qp.get("v") != "2"
    try:
        return coerce_bool(raw)
    except (ValueError, TypeError):
        warn_invalid_link_param(REPLAY_FIXATIONS_PARAM, raw)
        return True


def _extra_link_params(
    extras: Sequence[ComparedReading], params: dict[str, str], caveats: list[str]
) -> dict[int, int]:
    """Scanpaths C and D's params (`COMPARE_EXTRA_PARAMS`), numbered in the
    order they are kept. A reading from a dataset only a built-in token can
    name travels; one from an upload or a public corpus is left out, and the
    caveat says so.

    Returns each kept reading's slot on the link mapped to the slot its
    settings are under in the session: D moves up to ``compare2`` when C is
    left out, and its ``cmp3_*`` settings go with it (`_renumber_extra_params`)."""
    kept: dict[int, int] = {}
    slots = iter(COMPARE_EXTRA_SLOTS)
    for reading in extras:
        if not reading.named:
            continue
        token = SHAREABLE_SOURCES.get(reading.dataset) if reading.dataset else None
        if reading.dataset and not token:
            caveats.append(
                f"Scanpath {reading.letter} comes from a dataset a link can't "
                "name, so the link leaves it out."
            )
            continue
        link_slot = next(slots)
        kept[link_slot] = reading.slot
        names = COMPARE_EXTRA_PARAMS[link_slot]
        params[names["trial"]] = compare_value(*reading.ids)
        if token:
            params[names["source"]] = token
        if reading.screen:
            params[names["screen"]] = reading.screen
    return kept


def _moved_name(name: str, own_slot: int, link_slot: int) -> str:
    """``name`` (a ``cmp_d_*`` param) as the letter ``link_slot`` spells it."""
    own = COMPARE_SIDE_LETTERS[own_slot].lower()
    link = COMPARE_SIDE_LETTERS[link_slot].lower()
    return name.replace(f"cmp_{own}_", f"cmp_{link}_", 1)


def _extra_landing_keys(kept: Mapping[int, int]) -> dict[str, str]:
    """For each style param of a reading that moves up a letter on the link,
    the session key it restores into on the recipient's side."""
    return {
        name: COMPARE_STYLE_PARAMS[_moved_name(name, own_slot, link_slot)]
        for link_slot, own_slot in kept.items()
        if link_slot != own_slot
        for name in COMPARE_EXTRA_STYLE_PARAMS[own_slot]
    }


def _renumber_extra_params(params: dict[str, Any], kept: Mapping[int, int]) -> None:
    """Write a reading's own settings under the letter it took on the link:
    D's ``cmp_d_*`` and window become ``cmp_c_*`` when it moved up to C."""
    for link_slot, own_slot in sorted(kept.items()):
        if link_slot == own_slot:
            continue
        for name in COMPARE_EXTRA_STYLE_PARAMS[own_slot]:
            if name in params:
                params[_moved_name(name, own_slot, link_slot)] = params.pop(name)
        window = COMPARE_EXTRA_FIX_RANGE_PARAMS[own_slot]
        if window in params:
            params[COMPARE_EXTRA_FIX_RANGE_PARAMS[link_slot]] = params.pop(window)


def _seed_linked_extras(qp: Mapping[str, str]) -> None:
    """Fill Compare's slots after B from ``compare2`` / ``compare3`` and
    their screen and source params, stopping at the first slot a link does
    not name.

    Every slot key is written, a slot the link leaves out with nothing, so the
    recovery cache cannot put back the recipient's own C and D into a link's
    comparison. A reading of a dataset the app no longer has ends the list."""
    state = st.session_state
    count = 0
    for slot in COMPARE_EXTRA_SLOTS:
        names = COMPARE_EXTRA_PARAMS[slot]
        ids = parse_compare_value(qp.get(names["trial"])) if count + 2 == slot else None
        if str(qp.get(names["source"]) or "").lower() in REMOVED_LINK_SOURCES:
            ids = None
        if ids is None:
            for part in ("dataset", "trial", "screen_id"):
                state[compare_extra_key(slot, part)] = None
            continue
        state[compare_extra_key(slot, "trial")] = compare_value(*ids)
        state[compare_extra_key(slot, "dataset")] = (
            _source_choice_for_param(qp.get(names["source"])) or SAME_DATASET
        )
        screen = qp.get(names["screen"])
        state[compare_extra_key(slot, "screen_id")] = (
            str(screen) if screen not in (None, "") else None
        )
        count += 1
    state[COMPARE_EXTRA_COUNT] = count


def _source_choice_for_param(value: object) -> str | None:
    """Invert `SHAREABLE_SOURCES`: a ``?source=``-style token → the data choice.

    Used by `cmp_source`, which names scanpath **B's** corpus in the
    same vocabulary. An unknown token falls back to a same-dataset comparison.
    """
    if not value:
        return None
    token = str(value).lower()
    for choice, param in SHAREABLE_SOURCES.items():
        if param == token:
            return choice
    return None


# ---------------------------------------------------------------------------
# Every public corpus on the link — `?source=corpus&corpus=…`
#
# `SHAREABLE_SOURCES` above works for sources whose *identity is the token*.
# The public corpora can't: `dataset_registry.public_dataset_registry()` is a catalogue that
# varies per machine, so there is no fixed token per corpus to freeze. One
# generic token names the kind and a second param names the corpus.
def registry_corpus_slugs() -> dict[str, str]:
    """``registry label -> slug`` for every corpus a link can name right now.

    A slug **two** entries would claim is dropped from both — so it is neither
    emitted nor resolvable, and the link degrades onto the existing "doesn't move
    the picker" path: `slugify_corpus` is not injective (``ZuCo-1`` and
    ``ZuCo 1`` slug alike). Refusing to answer costs the recipient one link.
    Picking a winner opens the wrong corpus, silently, which is the worst
    failure this feature can have.

    Reads `dataset_registry.public_dataset_registry()` — the *function*, never
    the static `PUBLIC_DATASET_REGISTRY` dict.
    """
    from scanpath_studio.ui.dataset_registry import public_dataset_registry

    return corpus_slugs(public_dataset_registry())


def corpus_choice_for_slug(value: str | None) -> str | None:
    """A ``?corpus=`` slug → its registry label, or ``None``.

    ``None`` covers an unknown slug (a corpus this app does not offer) and a
    slug two entries would answer to (`registry_corpus_slugs` has already
    dropped that one). All degrade the way `_source_choice_for_param`
    does: the link simply doesn't move the picker. Never guess a near match — a
    slug resolving to the wrong corpus opens the wrong data silently.
    """
    if not value:
        return None
    slug = slugify_corpus(value)
    for label, known in registry_corpus_slugs().items():
        if known == slug:
            return label
    return None


def _selected_corpus(data_choice: str) -> tuple[str, dict[str, Any]]:
    """Which registry corpus a share is describing: ``(label, spec)``.

    ``("", {})`` when the active source is not a public corpus.

    `app.resolve_data_source` collapses **any** registry label to
    `PUBLIC_DATASETS_CHOICE` and stashes the label on `public_dataset_choice`, so
    that is where the answer lives for a link built from the running app. A
    caller holding the label itself (the tests do) is honoured as-is.
    """
    from scanpath_studio.ui.dataset_registry import public_dataset_registry

    registry = public_dataset_registry()
    if data_choice in registry:
        return str(data_choice), registry[data_choice]
    if data_choice == PUBLIC_DATASETS_CHOICE:
        chosen = st.session_state.get(PUBLIC_DATASET_CHOICE)
        if chosen in registry:
            return str(chosen), registry[chosen]
    return "", {}


def _apply_url_legends(qp: Mapping[str, str]) -> None:
    """Seed each ``legend_<kind>=SPEC`` param's three Legends keys.

    One param per legend rather than three generic ones, written only for a
    legend moved off Auto (`_build_share_query`), so an ordinary link carries
    none. A malformed one is reported and ignored, like every other param.
    """
    from ..figures.plots import parse_legend_spec

    for param, kind in LEGEND_PARAMS.items():
        if param not in qp:
            continue
        try:
            spec = parse_legend_spec(qp[param])
        except ValueError:
            warn_invalid_link_param(param, qp[param])
            continue
        if spec.get("size") is not None:
            spec["size"] = legend_size(spec["size"])
        for key, value in legend_state(kind, spec).items():
            st.session_state.setdefault(key, value)


def _apply_url_palette(qp: Mapping[str, str]) -> None:
    """Expand a ``?palette=<name>`` deep link into its colour session keys.

    A palette is a preset over the ordinary colour keys, so it must be applied
    *before* the generic ``LINK_PARAMS`` loop — and any colour the same link
    states explicitly has to win over it. Both fall out of skipping the keys the
    URL already carries and using ``setdefault`` for the rest.
    """
    name = qp.get("palette")
    if name not in PALETTES:
        return
    explicit = {LINK_PARAMS[k] for k in qp if k in LINK_PARAMS}
    for state_key, value in palette_state(name, include_compare=True).items():
        if state_key not in explicit:
            st.session_state.setdefault(state_key, value)


def apply_url_preset() -> str | None:
    """Read `st.query_params` and preset Streamlit session state for deep links.

    Returns the URL-requested `source` ("onestop"/"demo"/"upload") or `None`.
    Call this at the very top of `main()` — before any widgets render — so
    session_state values are picked up as the widgets' initial values.

    URL schema (all params optional):
        ?source=onestop          → force "OneStop (local export)" data source
                                   (also demo / synthetic / upload —
                                   see main())
        ?source=corpus&corpus=potec
                                 → a public corpus: one entry of
                                   `dataset_registry.public_dataset_registry()`.
                                   Resolved in main(); an unresolvable slug
                                   leaves the picker alone and says so.
        &participant=p001        → preselect participant (Participant mode)
        &trial_id=p001_3_Adv     → land on this exact trial id, any picker mode
                                   (applied after combos build — see
                                   apply_url_trial_selection; emitted by Share)
        &screen=intro            → open this child screen of a multipart trial
        &compare=p002:t37        → compare with this participant and trial
        &cmp_dataset=Study&cmp_dataset_id=…
                                 → find scanpath B in a local upload by ID
                                   or in an independent import by name
        &cmp_source=corpus&cmp_corpus=potec
                                 → open B from an installed public corpus
        &tab=animation           → open the replay
        &match=same_text         → open Comparisons on this Match field
                                   (checked there — see comparisons_tab.match_from_link)
        &match_view=overlay      → … in its Overlay view (only beside match)
        &heatmap_colorscale=Greens
        &show_fixation_index=0
        &show_saccades=1
        &show_heatmap=1
        ...etc — see settings_kinds.LINK_PARAMS
        &defaults=1              → every setting the link doesn't name is at
                                   this version of the defaults (link_defaults)

    External tools can deep-link into this app via the URL schema above to
    land on a specific trial with the reviewer's preferred viz settings.
    """
    qp = _current_link_params()
    if not qp:
        return None

    _warn_unknown_link_defaults(qp)
    _seed_link_participant(qp)
    _apply_url_palette(qp)
    _apply_url_legends(qp)
    # Whether this run seeds the fixation layer from the link (it re-applies
    # on every rerun, as `setdefault`), for the replay check below.
    fixations_unseeded = GLOBAL_SHOW_FIXATIONS not in st.session_state
    _seed_link_settings(qp)
    _seed_link_provenance(qp)
    _seed_link_view(qp, fixations_unseeded=fixations_unseeded)
    _seed_link_compare(qp)
    _seed_link_drawing(qp)

    source = qp.get("source")
    return source.lower() if source else None


def _seed_link_participant(qp: Mapping[str, str]) -> None:
    """Seed selection state for every `select_trial` host (the prefixes in
    `_SELECTION_PREFIXES`). `?participant=` maps onto Participant mode with
    the matching participant. Seeding every prefix keeps a non-first picker
    from defaulting to "Trial" mode and landing on the alphabetically-first
    trial instead of the deep-linked one."""
    if "participant" not in qp:
        return
    # Capture the deep-link participant ONCE, in a dedicated key the live
    # selector never overwrites. The OneStop loader keys its per-pid shard
    # fast-path off this — so it loads one pid for an embedded review deep
    # link, while ordinary in-app participant switching just *filters*
    # already-loaded data instead of re-invoking the loader.
    st.session_state.setdefault("_deeplink_participant", str(qp["participant"]))
    for prefix in _SELECTION_PREFIXES:
        st.session_state.setdefault(f"{prefix}_select_trial_mode", "Participant")
        st.session_state.setdefault(f"{prefix}_participant", str(qp["participant"]))


#: The compared scanpaths' own styles, fixation filters and windows. The app
#: removes one to say "as the figure's" (a word-box opacity set back to it), and
#: moves them with their scanpath when another is removed, so a link hands them
#: over once.
_COMPARED_SETTING_KEYS = frozenset(
    {SINGLE_COMPARE_FIX_RANGE, *COMPARE_EXTRA_FIX_RANGES.values()}
).union(
    *(
        compare_state_keys(slot) | compare_filter_state_keys(slot)
        for slot in range(MAX_COMPARE_SCANPATHS)
    )
)


#: The settings a link hands over once, by part: the app removes them itself.
#: The picked fixations and words belong to the link's reading, and opening
#: another one clears them.
_ONCE_PER_LINK: dict[str, frozenset[str]] = {
    "compared settings": _COMPARED_SETTING_KEYS,
    "picked items": frozenset(SELECTION_STATE_KEYS.values()),
}


def _linked_values(
    qp: Mapping[str, str], state_keys: Collection[str]
) -> tuple[tuple[str, str], ...]:
    """The link's own values for ``state_keys``, by param."""
    return tuple(
        (url_key, str(qp[url_key]))
        for url_key, state_key in LINK_PARAMS.items()
        if state_key in state_keys and url_key in qp
    )


def _take_back_linked_picks(qp: Mapping[str, str]) -> dict[str, object]:
    """Take back the link's picked items, whose reading didn't open, and return
    them by session key."""
    return {
        key: st.session_state.pop(key)
        for name, key in SELECTION_STATE_KEYS.items()
        if name in qp and key in st.session_state
    }


def _seed_link_settings(qp: Mapping[str, str]) -> None:
    """Every setting the link carries (`LINK_PARAMS`), each read and held to
    its control's range."""
    snapped_from_link: set[str] = set()
    once = {part: _linked_values(qp, keys) for part, keys in _ONCE_PER_LINK.items()}
    taken = [part for part, values in once.items() if _link_handed_over(part, values)]
    settled = frozenset().union(*(_ONCE_PER_LINK[part] for part in taken))
    for url_key in LINK_PARAMS:
        if url_key not in qp:
            continue
        # A link naming a gated-off feature is ignored *silently* — no
        # "unavailable in this build" warning. Only a session with the feature
        # on writes such a param; this only has to not crash, and not leave a
        # value the rail can't show but the Share writer would emit.
        if url_key in GATED_URL_PARAMS and not GATED_URL_PARAMS[url_key]():
            continue
        read = _read_link_setting(url_key, qp[url_key])
        if read is None:
            continue
        state_key, value = read
        if state_key in settled:
            continue
        if state_key in _SOURCE_SNAPPED_KEYS and state_key not in st.session_state:
            snapped_from_link.add(state_key)
        st.session_state.setdefault(state_key, value)
    # A design or Reset takes these off the URL and Undo puts them back: the
    # link without them is no new link.
    for part, values in once.items():
        if values and part not in taken:
            _mark_link_handed_over(part, values)

    # A source that declares its own monitor or typeface snaps the canvas
    # and font controls to it the first time it is seeded — on a recipient's
    # first run, that is, *after* this link has seeded them — so without a word
    # from here the sender's canvas would be replaced by the corpus default the
    # link had just been careful not to repeat. `app.main` scopes this to the
    # source the link resolves to (`scope_link_setup`) and `app.seed_canvas_state`
    # consumes it (`link_setup_keys_for`), leaving the named keys alone.
    if snapped_from_link:
        st.session_state.setdefault(
            LINK_SETUP_STATE_KEY, {"keys": sorted(snapped_from_link), "choice": None}
        )


def _read_link_setting(url_key: str, raw: str) -> tuple[str, object] | None:
    """``(session key, value)`` for the link's ``url_key=raw``, or ``None``
    (and a warning) when it doesn't read."""
    try:
        state_key, value, clamped = read_link_value(url_key, raw)
    except (ValueError, TypeError, OverflowError):
        warn_invalid_link_param(url_key, raw)
        return None
    # A bounded widget's value is clamped so a hand-crafted out-of-range
    # link can't crash the slider / number_input on render, and the reader
    # says so: the figure is not the one the link describes.
    if clamped != value:
        shown = (
            ",".join(str(v) for v in clamped)
            if isinstance(clamped, (tuple, list))
            else str(clamped)
        )
        st.warning(
            f"The link's {_incoming_param(url_key)}={shown_link_value(raw)} is outside the "
            f"control's range; used {shown}."
        )
    return state_key, clamped


def _seed_link_provenance(qp: Mapping[str, str]) -> None:
    """Badge the values this link is carrying with how the *sender* knew
    them, so an assumed monitor arrives labelled as assumed instead of
    looking measured. Parsing is deliberately forgiving — unknown groups and
    unknown provenance words are dropped, never raised on — because a mangled
    param should cost the recipient badges, not the link."""
    if SETUP_PROVENANCE_PARAM not in qp:
        return
    arrived = parse_provenance_param(str(qp[SETUP_PROVENANCE_PARAM]))
    if arrived:
        st.session_state.setdefault(
            SETUP_PROVENANCE_STATE_KEY, {g: str(p) for g, p in arrived.items()}
        )


def _seed_link_view(qp: Mapping[str, str], *, fixations_unseeded: bool) -> None:
    """The replay tab, A's screen, and Comparisons' Match and its view.
    ``fixations_unseeded``: the fixation layer was not set before this run
    seeded it."""
    # `tab=animation` opens the replay.
    if (qp.get("tab") or "").lower() == "animation":
        st.session_state.setdefault("single_animate", True)
        if (
            fixations_unseeded
            and st.session_state.get(SINGLE_ANIMATE)
            and st.session_state.get(GLOBAL_SHOW_FIXATIONS) is False
            and _link_replay_draws_fixations(qp)
        ):
            # The replay draws the fixations, and leaving it returns to the
            # static figure without them, as the switch's own replay does.
            st.session_state[GLOBAL_SHOW_FIXATIONS] = True
            st.session_state[AUTO_REPLAY_FIXATIONS] = True
    # Once: the screen picker removes its key on a trial without screens.
    screen = qp.get("screen")
    if screen not in (None, "") and not _link_handed_over("screen", str(screen)):
        st.session_state.setdefault(SINGLE_SCREEN_ID, str(screen))
        _mark_link_handed_over("screen", str(screen))
    # `?match=` waits for the Comparisons subtab, the only place that knows the
    # dataset's Match options; `setdefault` reads it once, as the link stays in
    # the address bar for the whole session.
    if qp.get(PARAM_MATCH) in (None, ""):
        return
    st.session_state.setdefault(MATCH_LINK_STATE_KEY, {"value": str(qp[PARAM_MATCH])})
    # Its *View*, read only beside it: alone it would open nothing.
    raw_view = qp.get(PARAM_MATCH_VIEW)
    if raw_view not in (None, ""):
        view = MATCH_VIEW_LINK_VALUES.get(str(raw_view).strip().lower())
        if view is None:
            warn_invalid_link_param(PARAM_MATCH_VIEW, raw_view)
        else:
            st.session_state.setdefault(MULTI_VIEW, view)


#: Everything in a link that says which readings it compares with A.
_COMPARED_READING_PARAMS = (
    COMPARE_PARAM,
    COMPARE_SCREEN_PARAM,
    COMPARE_SOURCE_PARAM,
    COMPARE_CORPUS_PARAM,
    COMPARE_DATASET_PARAM,
    COMPARE_DATASET_ID_PARAM,
    COMPARE_DATASET_DIGEST_PARAM,
    *(name for names in COMPARE_EXTRA_PARAMS.values() for name in names.values()),
)


def _compared_readings_signature(qp: Mapping[str, str]) -> tuple[str | None, ...]:
    return tuple(qp.get(name) for name in _COMPARED_READING_PARAMS)


def _open_linked_compare(ids: tuple[str, str], source: str, screen: str | None) -> None:
    """Turn Compare on with a link's scanpath B: its dataset ``source``, and
    its ids parked for B's picker, whose own key holds a *label* that only
    exists once the picker's list does. B's previous reading is dropped."""
    state = st.session_state
    _forget_compared_reading()
    state[SINGLE_COMPARE_TOGGLE] = True
    state[COMPARE_SOURCE_STATE_KEY] = source
    # B's own screen, for B's navigator — which keeps it only when B's
    # trial has that screen, as A's does with `screen=`.
    if screen:
        state[SINGLE_COMPARE_SCREEN_ID] = str(screen)
    participant, trial = ids
    state[PENDING_COMPARE_STATE_KEY] = {
        "participant_id": participant,
        "trial_id": trial,
    }


def _forget_compared_reading() -> None:
    """Drop scanpath B's reading, its picker's label and its screen."""
    for key in (
        PENDING_COMPARE_STATE_KEY,
        COMPARE_IDENTITY_STATE_KEY,
        "single_compare_trial",
        SINGLE_COMPARE_SCREEN_ID,
    ):
        st.session_state.pop(key, None)


def _seed_link_compare(qp: Mapping[str, str]) -> None:
    """`?compare=<participant>:<trial>` opens Compare on B (and C and D), once
    per distinct comparison: the link stays in the address bar while the user
    picks another B. `cmp_source` names B's built-in corpus; a link without it
    compares within A's dataset, and says so before the recovery cache can
    substitute the recipient's last B. Uploads and public corpora resolve after
    the cache restores the local data and download-folder choice
    (`resolve_link_compare_source`)."""
    compare_ids = parse_compare_value(qp.get(COMPARE_PARAM))
    if compare_ids is None or _linked_compare_source_kind(qp) is not None:
        return
    signature = _compared_readings_signature(qp)
    if _link_handed_over("compare", signature):
        return
    _open_linked_compare(
        compare_ids,
        _source_choice_for_param(qp.get(COMPARE_SOURCE_PARAM)) or SAME_DATASET,
        qp.get(COMPARE_SCREEN_PARAM),
    )
    _seed_linked_extras(qp)
    _mark_link_handed_over("compare", signature)


def _seed_link_drawing(qp: Mapping[str, str]) -> None:
    """A drawn scanpath the link carries in full, as a draft of its source,
    once per distinct drawing."""
    author_source = (qp.get("source") or "").lower()
    if author_source not in AUTHORING_LINK_SOURCES or not any(
        key in qp for key in ("author_text", "author_events", "author_layout")
    ):
        return
    text = str(qp.get("author_text", ""))
    signature = (
        author_source,
        text,
        qp.get("author_layout"),
        qp.get("author_events"),
    )
    if _link_handed_over("drawing", signature):
        return
    source_key = AUTHORING_LINK_SOURCES[author_source]
    drafts = st.session_state.setdefault("_manual_scanpath_drafts", {})
    try:
        document = parse_authoring_document(
            json.dumps(
                {
                    "schema": 2,
                    "text": text,
                    "layout": documents.loads(str(qp.get("author_layout", "{}"))),
                    "fixations": documents.loads(str(qp.get("author_events", "[]"))),
                }
            )
        )
    except (ValueError, TypeError, OverflowError, RecursionError):
        st.warning("Ignored the link's unreadable authored scanpath.")
        if author_source == "author":
            drafts.setdefault(
                source_key,
                (text, dict(DEFAULT_LAYOUT), default_events(layout_text(text))),
            )
        _mark_link_handed_over("drawing", signature)
        return
    events = (
        document.events
        if "author_events" in qp
        else default_events(layout_text(text, **document.layout))
    )
    drafts.setdefault(source_key, (text, document.layout, events))
    _mark_link_handed_over("drawing", signature)


def link_sets(state_key: str) -> bool:
    """Whether the open deep link carries a value for ``state_key``.

    For a setting whose default depends on the dataset — the raw-gaze layer —
    rather than on a source's declared screen, so it is not scoped the way
    `link_setup_keys_for` is: a link to an uploaded dataset names no source
    this app can open, yet its `show_raw_gaze=0` is still the sender's explicit
    choice. It holds while the link's view params are on the URL, which is also
    exactly while `apply_url_preset` keeps re-seeding them; choosing a design
    takes them off (`controls._drop_linked_view_params`)."""
    try:
        params = _current_link_params()
    except Exception:
        return False
    return any(
        target == state_key and url_key in params
        for url_key, target in LINK_PARAMS.items()
    )


#: A link to an added dataset this session doesn't hold, kept so the
#: notice stays up (the link's params are dropped once it is read) until
#: another dataset is opened: ``{"message": str, "choice": str | None}``.
LINK_DATASET_MISSING_KEY = "_link_dataset_missing"


def missing_dataset_message(
    name: str, participant: str | None = None, trial: str | None = None
) -> str:
    """What a recipient reads when a link names a dataset they don't have."""
    # Every part comes from the link, so none of it is read as markdown.
    shown = md_literal(name)
    participant = md_literal(participant) if participant else participant
    trial = md_literal(trial) if trial else trial
    if trial and participant:
        what = f"trial {trial} of participant {participant} in **{shown}**"
    elif trial:
        what = f"trial {trial} in **{shown}**"
    else:
        what = f"**{shown}**"
    return (
        f"This link shows {what}, which isn't available here, so nothing from "
        "the link was applied. Ask the sender for the data files and the setup "
        f"file ({ICONS['edit']} Edit dataset → Download setup file), then add the "
        f"dataset with {ICONS['add']} Add dataset → Import files."
    )


def resolve_link_dataset(seeded: Iterable[str], current: str | None) -> str | None:
    """Open the added dataset a link names (`?dataset=`).

    Match the upload by its local ID or portable name, then verify its recording
    tables if the link includes a digest. Return the matched local storage key.
    If no recording matches, keep the recipient's current view:
    every key ``apply_url_preset`` seeded this run (``seeded``) is dropped, the
    link's params are cleared so the next run does not seed them again, and a
    notice saying which dataset is missing — and how to get it — is parked
    under :data:`LINK_DATASET_MISSING_KEY`. ``current`` is the dataset open now,
    which the notice is tied to.
    """
    try:
        params = st.query_params
        name = params.get(PARAM_DATASET)
    except Exception:
        return None
    if not name or params.get("source"):
        return None
    state = st.session_state
    share_id = params.get(PARAM_DATASET_ID)
    match = match_upload(state, name, share_id, params.get(PARAM_DATASET_DIGEST))
    if match.token is not None:
        return match.token
    if match.problem == "ambiguous":
        message = (
            f"More than one dataset matches **{md_literal(str(name))}**. "
            "The shared view was not opened. Give each dataset a distinct name and reopen the link."
        )
    elif match.problem == "missing":
        message = missing_dataset_message(
            str(name), params.get("participant"), params.get("trial_id")
        )
    else:
        message = (
            f"Your copy of **{md_literal(str(name))}** contains different data. The shared view "
            "was not opened. Ask the sender for their data files and setup file."
        )
    for key in seeded:
        st.session_state.pop(key, None)
    params.clear()
    st.session_state[LINK_DATASET_MISSING_KEY] = {
        "message": message,
        "choice": current,
    }
    return None


def link_dataset_notice(current: str | None) -> str | None:
    """The missing-dataset notice while it holds — until another dataset is
    opened than the one that was open when the link was read."""
    held = st.session_state.get(LINK_DATASET_MISSING_KEY)
    if not isinstance(held, dict):
        return None
    if held.get("choice") is None:
        # A fresh session has no dataset open until the picker resolves one.
        held["choice"] = current
    elif held.get("choice") != current:
        st.session_state.pop(LINK_DATASET_MISSING_KEY, None)
        return None
    return str(held.get("message") or "") or None


def _linked_compare_source_kind(params: Mapping[str, str]) -> str | None:
    if COMPARE_DATASET_PARAM in params or COMPARE_DATASET_ID_PARAM in params:
        return "upload"
    source = str(params.get(COMPARE_SOURCE_PARAM) or "").lower()
    if (
        COMPARE_CORPUS_PARAM in params
        or source == CORPUS_SOURCE_TOKEN
        or source in LINK_TOKENS
    ):
        return "public"
    return "removed" if _removed_compare_source(params) else None


def _removed_compare_source(params: Mapping[str, str]) -> str | None:
    """The name of scanpath B's dataset when the app no longer has it. A link
    without `cmp_source` compares within A's own dataset."""
    token = params.get(COMPARE_SOURCE_PARAM) or params.get("source") or ""
    return REMOVED_LINK_SOURCES.get(str(token).lower())


def _linked_public_comparison(
    source: str, slug: str | None
) -> tuple[str | None, str | None]:
    """Check B against this installation's catalogue and files, without downloading."""
    from .data_source import public_dataset_readiness
    from .dataset_registry import public_dataset_registry, public_datasets_enabled

    if source in ("", CORPUS_SOURCE_TOKEN) and not slug:
        return None, (
            "Only scanpath A is open. The link doesn't name a public corpus for "
            "scanpath B. Ask the sender for a new link."
        )
    label = (
        corpus_choice_for_slug(slug)
        if source in ("", CORPUS_SOURCE_TOKEN)
        else _source_choice_for_param(source)
    )
    if not public_datasets_enabled() or label not in public_dataset_registry():
        shown = md_literal(str(label or slug or source))
        return None, (
            f"Only scanpath A is open. This app doesn't offer **{shown}** for "
            "scanpath B. Reopen the link in an installation that offers this corpus."
        )
    ready, reason = public_dataset_readiness(label, refresh=True)
    if not ready:
        return None, (
            f"Only scanpath A is open. {md_literal(reason)} "
            "Reopen the link when the corpus is available."
        )
    return label, None


def _linked_upload_comparison(
    name: str, share_id: str | None, digest: str | None, primary: str | None
) -> tuple[str | None, str | None]:
    """Validate B's upload before changing either comparison picker."""
    notice = None
    match = match_upload(st.session_state, name, share_id, digest)
    token = match.token
    if match.problem == "ambiguous":
        notice = (
            f"Only scanpath A is open. More than one dataset matches **{md_literal(name)}**. "
            "Give each dataset a distinct name and reopen the link."
        )
    elif match.problem == "different":
        notice = (
            f"Only scanpath A is open. Your copy of **{md_literal(name)}** contains "
            "different data. Ask the sender for the recording used for scanpath B, "
            "then reopen the link."
        )
    elif token is None or token == primary:
        token = None
        shown = md_literal(name)
        dataset = f"**{shown}**" if shown else "the linked dataset"
        notice = (
            f"Only scanpath A is open. Scanpath B needs {dataset}. Ask the sender "
            f"for the files, add the dataset under the same name with "
            f"{ICONS['add']} Add dataset → Import files, then reopen the link."
        )
    return token, notice


def resolve_link_compare_source(primary: str | None) -> str | None:
    """Select a linked upload or public B after the local session is restored.
    Without its dataset, or with one the app no longer has, only A opens."""
    params = st.query_params
    kind = _linked_compare_source_kind(params)
    if kind is None:
        return None
    ids = parse_compare_value(params.get(COMPARE_PARAM))
    if ids is None:
        return None
    name = str(params.get(COMPARE_DATASET_PARAM) or "")
    share_id = params.get(COMPARE_DATASET_ID_PARAM)
    digest = params.get(COMPARE_DATASET_DIGEST_PARAM)
    source = str(params.get(COMPARE_SOURCE_PARAM) or "").lower()
    slug = params.get(COMPARE_CORPUS_PARAM)
    state = st.session_state
    # A link opens a comparison once. A later rerun may reflect a manual
    # change to either picker, which the original URL must not undo.
    signature = _compared_readings_signature(params)
    previous = state.get("_linked_compare_source")
    if previous and _link_handed_over("compare", signature):
        chosen = state.get("_pending_source_choice") or state.get("data_source_choice")
        if previous["notice"] and (
            previous["primary"] != chosen or state.get(SINGLE_COMPARE_TOGGLE)
        ):
            state["_linked_compare_source"] = {**previous, "notice": None}
            return None
        return cast("str | None", previous["notice"])
    notice = None
    if kind == "public":
        token, notice = _linked_public_comparison(source, slug)
    elif kind == "removed":
        token = None
        # A link whose own dataset is gone already says so.
        if str(params.get("source") or "").lower() not in REMOVED_LINK_SOURCES:
            notice = (
                "Only scanpath A is open. The link compares it with a reading of "
                f"the {_removed_compare_source(params)}, which is no longer part of "
                "the app."
            )
    else:
        token, notice = _linked_upload_comparison(name, share_id, digest, primary)
    if token is None:
        _forget_compared_reading()
        state[SINGLE_COMPARE_TOGGLE] = False
        state[COMPARE_SOURCE_STATE_KEY] = SAME_DATASET
    else:
        _open_linked_compare(
            ids,
            SAME_DATASET if token == primary else token,
            params.get(COMPARE_SCREEN_PARAM),
        )
    # C and D follow B. Without it they are cleared, so the recovery cache
    # cannot put the recipient's own back beside a link that opens A alone.
    _seed_linked_extras({} if token is None else params)
    state["_linked_compare_source"] = {"primary": primary, "notice": notice}
    _mark_link_handed_over("compare", signature)
    return notice


def scope_link_setup(choice: str | None) -> None:
    """Tie the recording-setup keys a link seeded to the data source it resolved to.

    Called by `app.main` once its `?source=` dispatch has run, with the choice
    the link landed on — or ``None`` when it named no source this app can open
    (an uploaded dataset, a corpus this app does not offer, a server bundle
    with no data directory). Then there is nothing to protect: the
    recipient is on whatever source they already had, and it snaps to its own
    monitor exactly as if no link had been opened."""
    marker = st.session_state.get(LINK_SETUP_STATE_KEY)
    if not isinstance(marker, dict) or marker.get("choice") is not None:
        return  # nothing seeded this run, or already scoped on the first one
    if choice is None:
        st.session_state.pop(LINK_SETUP_STATE_KEY, None)
    else:
        st.session_state[LINK_SETUP_STATE_KEY] = {**marker, "choice": str(choice)}


def link_setup_keys_for(source_key: tuple[Any, ...]) -> frozenset[Any]:
    """The linked keys the source snap must leave alone for ``source_key``.

    ``source_key`` is `seed_canvas_state`'s ``(data_choice,
    public_dataset_choice)``: a public corpus the link named by its registry
    label is seeded under the collapsed picker choice, with the label second.
    Consumes the marker either way — it describes the first seeding only, so a
    link that is not honoured now never will be."""
    marker = st.session_state.pop(LINK_SETUP_STATE_KEY, None)
    if not isinstance(marker, dict) or marker.get("choice") is None:
        return frozenset()
    if marker["choice"] not in {str(part) for part in source_key if part}:
        return frozenset()
    return frozenset(marker.get("keys") or ())


# --- Settings-file schema versioning --------------------------------------
#
#: The format used by Share and export bundles. Released-file migrations live in settings_document.
PLOT_CONFIG_SCHEMA = PLOT_CONFIG_SCHEMA_VERSION


def _migrate_plot_config(config: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    """``config`` as a current settings file, in a new dict
    (`documents.decode`), and the warning a newer file gets (``None``
    otherwise)."""
    notes: list[str] = []
    document = read_document(config, notes)
    return editor_sections(document, released=uses_released_sections(config)), next(
        iter(notes), None
    )


#: Every trial of the open dataset, before the trial filters, built on demand:
#: only a reading the filtered pool can't answer needs it.
AllTrials = Callable[[], pd.DataFrame]


@dataclass(frozen=True)
class TrialMiss:
    """Why a link's or an in-app request's reading couldn't be opened."""

    message: str
    #: The reading, when it is in the dataset and only the trial filters hide
    #: it: clearing them opens it.
    hidden: dict[str, Any] | None = None


def _readers_of(trials: pd.DataFrame, pid: str | None, tid: str) -> int:
    """How many readers ``trials`` holds trial ``tid`` for (only ``pid``, if given)."""
    if trials is None or trials.empty:
        return 0
    found = trials[trials["trial_id"].astype(str) == tid]
    if pid is not None:
        found = found[found["participant_id"].astype(str) == pid]
    return int(found["participant_id"].astype(str).nunique())


def _missing_reason(
    pid: str | None, tid: str, everything: AllTrials | None
) -> tuple[str, bool]:
    """Why trial ``tid`` (of ``pid``) isn't in the filtered pool, and whether
    only the trial filters hide it (rather than the dataset lacking it)."""
    named = f"participant {pid}'s trial {tid}" if pid is not None else f"trial {tid}"
    if everything is None:
        return f"{named} isn't in the filtered trials", False
    readers = _readers_of(everything(), pid, tid)
    if readers > 1:
        return _ambiguous(tid, readers), False
    if readers:
        return f"{named} is hidden by the trial filters", True
    if pid is not None:
        return f"this dataset has no trial {tid} for participant {pid}", False
    return f"this dataset has no trial {tid}", False


def _ambiguous(tid: str, readers: int) -> str:
    return f"trial {tid} belongs to {readers} participants and no participant is given"


def _match(
    selection: dict[str, Any], combos: pd.DataFrame, everything: AllTrials | None
) -> tuple[pd.Series | None, str, bool]:
    """`_match_selection`, with whether only the trial filters hide the reading."""
    pid = selection.get("participant_id")
    tid = selection.get("trial_id")
    if tid in (None, ""):
        return None, "no trial is given", False
    if combos is None or combos.empty:
        return None, "no trials pass the current filters", False
    tid = str(tid)
    pid = None if pid in (None, "") else str(pid)
    match = combos[combos["trial_id"].astype(str) == tid]
    if pid is not None:
        match = match[match["participant_id"].astype(str) == pid]
    if match.empty:
        return None, *_missing_reason(pid, tid, everything)
    # Several readers only when the request named none.
    readers = match["participant_id"].astype(str).nunique()
    if readers > 1:
        return None, _ambiguous(tid, readers), False
    return match.iloc[0], "", False


def _match_selection(
    selection: dict[str, Any],
    combos: pd.DataFrame,
    everything: AllTrials | None = None,
) -> tuple[pd.Series | None, str]:
    """Find the one reading ``selection`` names in ``combos``, or say why not.

    Returns ``(row, "")`` on a match and ``(None, reason)`` otherwise, the
    reason a short phrase a notice can quote. A **supplied participant is
    binding**: only that exact ``(participant, trial)`` pair matches, so a
    reader filtered out of the pool is reported as missing rather than replaced
    by another reader's trial of the same name. Only a request that *omitted*
    the participant (a trial-only link, `_build_share_query(include_participant=
    False)`) is looked up by trial id alone — and then only a unique match is
    taken; a trial id several readers share is reported as ambiguous.
    ``everything`` (the dataset's trials before the filters) tells a reading the
    filters hide from one the dataset doesn't have.
    """
    row, reason, _hidden = _match(selection, combos, everything)
    return row, reason


def _trial_miss(
    text: str,
    selection: dict[str, Any],
    combos: pd.DataFrame,
    everything: AllTrials | None,
) -> TrialMiss | None:
    """``None`` when ``selection`` is in ``combos``, else why not, offering the
    reading when only the trial filters hide it."""
    _row, reason, hidden = _match(selection, combos, everything)
    if not reason:
        return None
    return TrialMiss(f"{text}: {reason}.", selection if hidden else None)


#: Where a hidden reading's selection holds the picked items its link named.
_PICKS = "picked_items"


def clear_filters_and_open(selection: dict[str, Any]) -> None:
    """A miss notice's button: reset the trial filters, then open the reading
    they hid (a button ``on_click``), with the items its link marks."""
    from .trial_filters_ui import clear_trial_filters

    clear_trial_filters()
    if picks := selection.get(_PICKS):
        st.session_state.update(picks)
        st.session_state.pop(SELECTION_READING, None)
    request_trial(
        selection.get("participant_id"),
        selection.get("trial_id"),
        screen_id=selection.get("screen_id"),
    )


#: The screen a bundled-demo link or settings file opens when it names none.
#: Share names the screen of every multi-screen trial, so one without a screen
#: was saved on a single-screen demo trial, whose screen this is; a link made
#: without `screen=` (`api.app_link`) opens it too.
def _with_demo_screen(
    selection: dict[str, Any], *, demo: bool | None = None
) -> tuple[dict[str, Any], int]:
    from ..figures.settings_document import with_demo_screen

    if demo is None:
        demo = bool(current_dataset_token(st.session_state) == DEMO_CHOICE)
    return with_demo_screen(selection, demo=demo)


def _shift_linked_window(shift: int, raw: str | None, key: str) -> None:
    if not shift or raw is None:
        return
    try:
        linked = parse_fixation_window(raw)
    except ValueError:
        return  # The link reader already reported this value.
    if tuple(st.session_state.get(key) or ()) == linked:
        st.session_state[key] = (linked[0] + shift, linked[1] + shift)


#: Set while a link's scanpath B waits for the sample data: B is in the
#: bundled demo and the link names no screen for it, but the demo's files are
#: not on this computer yet, so the shift to its paragraph can't be counted.
#: `apply_url_trial_selection` seeds B once they are.
_DEMO_COMPARE_WAITING_KEY = "_url_demo_compare_waiting"


def _seed_demo_compare_screen(qp: Mapping[str, str]) -> None:
    """Open a linked scanpath B in the bundled demo on its paragraph when the
    link names no screen for it, shifting B's window as `_with_demo_screen`
    shifts A's.

    Runs once per link, with A's trial, after the open dataset is known: B is
    in the demo when the link names the demo as B's source, or names none and
    the open dataset is the demo. A B the link places in a public corpus or a
    local dataset is never the demo. Before the sample data is downloaded, B
    waits for it (`_DEMO_COMPARE_WAITING_KEY`) rather than open on the
    paragraph with its window unshifted; the link's parameters stay in the
    address for that later run."""
    compare_ids = parse_compare_value(qp.get(COMPARE_PARAM))
    if (
        compare_ids is None
        or qp.get(COMPARE_SCREEN_PARAM) not in (None, "")
        or _linked_compare_source_kind(qp) is not None
    ):
        return
    source_b = _source_choice_for_param(qp.get(COMPARE_SOURCE_PARAM))
    open_is_demo = current_dataset_token(st.session_state) == DEMO_CHOICE
    demo = source_b == DEMO_CHOICE or (not source_b and open_is_demo)
    if demo and sample_store.sample_folder() is None:
        st.session_state[_DEMO_COMPARE_WAITING_KEY] = True
        return
    participant_b, trial_b = compare_ids
    selection, shift = _with_demo_screen(
        {"participant_id": participant_b, "trial_id": trial_b}, demo=demo
    )
    if selection.get("screen_id") in (None, ""):
        return
    st.session_state.setdefault(SINGLE_COMPARE_SCREEN_ID, selection["screen_id"])
    _shift_linked_window(
        shift, qp.get(COMPARE_FIX_RANGE_PARAM), SINGLE_COMPARE_FIX_RANGE
    )


def _demo_compare_selection(compare: dict[str, Any]) -> dict[str, Any]:
    """A saved scanpath B, opening its paragraph when it is a bundled-demo B
    that names no screen (see `_with_demo_screen`). ``compare["source"]`` names
    B's dataset; none means A's."""
    from .data_source import THIS_DATASET

    source = compare.get("source")
    if source in (None, THIS_DATASET):
        demo = current_dataset_token(st.session_state) == DEMO_CHOICE
    else:
        demo = (
            builtin_source(source, lambda: own_dataset_names(st.session_state))
            == DEMO_CHOICE
        )
    return _with_demo_screen(compare, demo=demo)[0]


def _restore_selection(
    selection: dict[str, Any], combos: pd.DataFrame, key_prefix: str = "single"
) -> bool:
    """Best-effort: point a tab's trial picker at the saved ``(participant,
    trial)``. Returns True when that reading is found in the current
    (filtered) data — see :func:`_match_selection` for what counts as found,
    and for the reason when it is not. Mirrors the key scheme of
    ``trial_picker.select_trial`` for the given ``key_prefix``, which is one scheme
    for every dataset (a composite trial id gets no picker, or keys, of its
    own)."""
    row, _reason = _match_selection(selection, combos)
    if row is None:
        return False
    st.session_state[f"{key_prefix}_select_trial_mode"] = "Trial"
    # The picker renders a single dropdown keyed `<prefix>_trial_id` whose
    # *options* are readings — `readings.reading_key` of the participant and the
    # trial_field value (`unique_trial_id` when present) — so seed that
    # one key with this row's reading key, not a `<prefix>_<trial_field>` key,
    # which no widget reads. The slider (`<prefix>_trial_pos`) needs no
    # seeding: the picker mirrors it onto the selectbox's value before it
    # renders.
    trial_field = (
        "unique_trial_id" if "unique_trial_id" in combos.columns else "trial_id"
    )
    key = reading_key(row["participant_id"], row[trial_field])
    st.session_state[f"{key_prefix}_trial_id"] = key
    # Read once by `trial_picker.select_trial`: a trial chosen here is never mistaken
    # for one carried over from another dataset that happens to share its id.
    st.session_state[f"_{key_prefix}_trial_chosen"] = key
    if selection.get("screen_id") not in (None, ""):
        st.session_state[f"{key_prefix}_screen_id"] = str(selection["screen_id"])
    return True


def apply_url_trial_selection(
    combos: pd.DataFrame, everything: AllTrials | None = None
) -> TrialMiss | None:
    """Apply a ``?trial_id=`` deep link to the trial picker — exactly once.

    ``?trial_id=`` carries the canonical trial id, so it lands on the exact
    trial whichever picker mode produced the share link; it needs the built
    ``combos``, so it runs from ``main()`` after they exist. Reuses ``_restore_selection`` (the same seeding the plot-config
    restore uses), seeding *every* selection prefix so non-first tabs land on the
    trial too (mirrors the ``_SELECTION_PREFIXES`` loop in ``apply_url_preset``).
    The Share button emits this param; see ``_build_share_query``.

    Resolved like its in-app twin, :func:`apply_pending_trial_selection`: held
    over only while ``combos`` is *empty* (still loading — the OneStop shard, a
    big upload), and consumed once the pool can answer, hit or miss. A miss must
    not retry on every rerun and then jump the picker the moment a filter change
    brings the named reader back into the pool.

    Returns ``None`` when nothing was waiting or the reading opened, and
    otherwise a `TrialMiss` saying why the link could not land (its reading
    hidden by the trial filters or not in the dataset, a trial id several
    readers share with no reader named, …) for the caller to show in the page
    notices.

    A scanpath B in the bundled demo that waits for the sample data
    (`_seed_demo_compare_screen`) is seeded on the first run that finds it.
    """
    if st.session_state.get("_url_trial_applied"):
        if (
            st.session_state.get(_DEMO_COMPARE_WAITING_KEY)
            and sample_store.sample_folder() is not None
        ):
            del st.session_state[_DEMO_COMPARE_WAITING_KEY]
            _seed_demo_compare_screen(_current_link_params())
        return None
    qp = _current_link_params()
    trial_id = qp.get("trial_id")
    if not trial_id:
        return None
    if combos is None or combos.empty:
        return None
    st.session_state["_url_trial_applied"] = True
    selection, shift = _with_demo_screen(
        {
            "participant_id": qp.get("participant"),
            "trial_id": trial_id,
            "screen_id": qp.get("screen"),
        }
    )
    if miss := _trial_miss(
        "The link's trial couldn't be opened", selection, combos, everything
    ):
        picks = _take_back_linked_picks(qp)
        if picks and miss.hidden is not None:
            return replace(miss, hidden={**miss.hidden, _PICKS: picks})
        return miss
    _shift_linked_window(shift, qp.get(FIX_RANGE_PARAM), SINGLE_FIX_RANGE)
    _seed_demo_compare_screen(qp)
    for prefix in _SELECTION_PREFIXES:
        _restore_selection(selection, combos, key_prefix=prefix)
    return None


#: Where an in-app "open this trial" request waits for `combos` to exist.
PENDING_TRIAL_KEY = "_pending_trial_selection"

#: Preprocessing keys a settings file restored this run, applied by
#: :func:`apply_pending_preprocessing` before those widgets render next run.
PENDING_PREPROC_RESTORE_KEY = "_pending_preproc_restore"
PREPROC_KEY_PREFIX = "global_preproc_"


def apply_pending_preprocessing() -> None:
    """Write the preprocessing values a settings file restored on the last run.

    Call before the 🧹 Preprocessing widgets render."""
    pending = st.session_state.pop(PENDING_PREPROC_RESTORE_KEY, None)
    if isinstance(pending, dict):
        st.session_state.update(pending)


def request_trial(
    participant: str | None, trial_id: str | None, *, screen_id: str | None = None
) -> None:
    """Ask the app to open ``trial_id`` in the Scanpath view.

    ``screen_id`` also opens that screen of a multipart trial — Data
    Management → Annotations' **Open** on a screen annotation.

    Called from a *callback* — the reader/trial tables in Corpus Analysis have a
    "go to this trial" button — which runs before the script, so the trial pool
    it needs (``combos``) does not exist yet. The request is therefore parked and
    applied by :func:`apply_pending_trial_selection` once ``main`` has built the
    pool, which is the same shape as the ``?trial_id=`` deep link and reuses the
    same seeding.
    """
    if not trial_id:
        return
    st.session_state[PENDING_TRIAL_KEY] = {
        "participant_id": str(participant) if participant else None,
        "trial_id": str(trial_id),
        "screen_id": str(screen_id) if screen_id not in (None, "") else None,
    }
    go_scanpath()


def apply_pending_trial_selection(
    combos: pd.DataFrame, everything: AllTrials | None = None
) -> TrialMiss | None:
    """Consume a :func:`request_trial` hop, if one is waiting.

    Held over only while the pool cannot answer — an *empty* ``combos`` means
    still loading (the OneStop shard, a big upload), and dropping the request
    there would lose the click. Once the pool exists the request is resolved one
    way or the other and cleared either way: a request the pool has genuinely
    answered "not here" must not sit in session state and then fire later,
    silently re-pointing the picker the moment a filter change happens to bring
    that trial back into scope. Unlike the deep-link twin there is no once-flag —
    each click is its own request, and the key *is* the flag.

    Returns ``None`` when nothing was waiting or the reading opened, and
    otherwise a `TrialMiss` saying why it could not — a reader filtered out of
    the pool is never swapped for another reader's same-named trial — for the
    caller to show where the Open click lands.
    """
    selection = st.session_state.get(PENDING_TRIAL_KEY)
    if not selection or combos is None or combos.empty:
        return None
    st.session_state.pop(PENDING_TRIAL_KEY, None)
    if miss := _trial_miss("Couldn't open that trial", selection, combos, everything):
        return miss
    for prefix in _SELECTION_PREFIXES:
        _restore_selection(selection, combos, key_prefix=prefix)
    return None


def seed_column_mapping(
    mapping: object,
    *,
    overwrite: bool = False,
    dataset: object = None,
    for_add: bool = False,
) -> None:
    """Seed the ``col_map_*`` session keys from a setup file's ``column_mapping``
    so a restored setup pre-fills the wizard mapping + kept-field choices (and
    the user skips re-mapping). Stale values that don't match the current data are
    tolerated by the mapping widgets (selectbox index fallback / multiselect
    cleanup).

    ``overwrite`` controls the write semantics. Before any widget renders,
    ``setdefault`` (overwrite=False) is the safe write — it never clobbers a
    value a later widget will set. The wizard's "Restore a
    saved setup" step, however, runs *after* the mapping widgets were created on a
    previous render, so those keys already exist; ``setdefault`` would be a no-op
    and the restore would silently do nothing. There, pass ``overwrite=True`` so
    an explicit restore wins (the step reruns afterwards, and it runs before the
    mapping widgets re-instantiate, so writing the keys is safe).

    The mapping is scoped to a dataset, so a caller restoring keys *for*
    a dataset whose table has not been read yet names it as ``dataset`` — the
    wizard's *Start from* — and the keys are claimed for it
    (``mapping_ui.claim_mapping``): its first table keeps them, another dataset
    meeting them first drops them. Without ``dataset`` the keys describe
    whatever those prefixes already map, and the marker is left alone."""
    if not isinstance(mapping, dict):
        return
    written: set[str] = set()
    # Add draws participant and text as multiselects. The per-table mapping
    # form uses a single column for these choices.
    values = MappingDocument.read(mapping).keys_for_setup(
        for_add=for_add, clear=overwrite
    )
    for key, value in values.items():
        if overwrite or key not in st.session_state:
            st.session_state[key] = value
            written.add(key)
    if dataset is None:
        return
    for prefix in ("col_map_words", "col_map_fix", "col_map_raw_gaze"):
        if any(key.startswith(f"{prefix}_") for key in written):
            claim_mapping(prefix, dataset)


#: The settings in each section of a settings file that read by their kind
#: alone (`_RestoreContext.put_plain`), in reading order. A name's session key
#: follows from `settings_document.SECTIONS`, or from ``name=option`` for a
#: section that has no entry there.
_PLAIN_SECTIONS = {
    "illustration": "label_mode text",
    "preprocessing": "enabled=preproc_enabled "
    "discard_blink_adjacent=preproc_blink_adjacent short_policy=preproc_short_policy "
    "short_threshold_ms=preproc_short_threshold_ms "
    "merge_distance_chars=preproc_merge_distance_chars",
    "coloring": "heatmap_style heatmap_sigma_auto heatmap_sigma_px heatmap_norm "
    "heatmap_metric show_fixation_colorbar show_heatmap_colorbar "
    "show_raw_gaze_colorbar saccade_color "
    "saccade_style saccade_width saccade_opacity saccade_render_mode saccade_source "
    "saccade_arrow_position "
    "fixation_snap_to_line fixation_snap_position saccade_color_mode "
    "show_saccade_type_legend show_color_legend show_highlight_legend fixation_symbol "
    "fixation_color hollow_fixations fixation_opacity stimulus_image_opacity "
    "stimulus_image_offset_x stimulus_image_offset_y stimulus_image_scale "
    "fixation_colorbar_orientation fixation_colorbar_tickangle "
    "fixation_colorbar_tickfont_size heatmap_colorbar_orientation "
    "heatmap_colorbar_tickangle heatmap_colorbar_tickfont_size "
    "raw_gaze_colorbar_orientation raw_gaze_colorbar_tickangle "
    "raw_gaze_colorbar_tickfont_size",
    "sizing": "marker_size_scale show_duration_size_legend fixation_index_font_size "
    "fixation_index_position fixation_index_font_color base_font_size",
    "animation": "gaze_trail_ms grid_step_ms max_frames trail_length spotlight_size "
    "spotlight_shade fixation_gap_ms",
    "export": "dpi=export_dpi",
    "canvas_px": "width=canvas_width height=canvas_height",
    "axes": "reverse_x reverse_y coordinate_grid coordinate_grid_auto "
    "coordinate_grid_spacing crop_margin_auto crop_margin_px x_axis_title "
    "show_x_axis_title x_tick_suffix y_axis_title show_y_axis_title "
    "y_axis_title_position y_tick_suffix",
    "text": "scale_text_to_boxes line_spacing text_color font_color redact_text",
    "labels": "show_title show_caption title_pattern caption_pattern",
    "highlighting": "highlight_style highlight_text_color highlight_border_color "
    "selected_fixation_symbol selected_fixation_color selected_word_style "
    "selected_word_color",
    "raw_gaze": "color_mode color marker_size opacity",
    "word_boxes": "color fill_color line_opacity fill_opacity",
    "compare_view": "legend",
}
#: How a skipped setting is named, where its option's name won't do.
_SKIP_LABELS: dict[str, str] = {
    "preproc_short_policy": "short-fixation policy",
    "preproc_short_threshold_ms": "short-fixation threshold",
    "preproc_merge_distance_chars": "short-fixation merge distance",
    "heatmap_sigma_px": "heatmap blur",
    "heatmap_norm": "heatmap color scaling",
    "saccade_style": "saccade line style",
    "saccade_width": "saccade line width",
    "saccade_render_mode": "saccade line shape",
    "saccade_arrow_position": "arrow position",
    "fixation_snap_position": "snap position",
    "fixation_symbol": "fixation marker shape",
    "stimulus_image_opacity": "stimulus image opacity",
    "stimulus_image_offset_x": "stimulus image X offset",
    "stimulus_image_offset_y": "stimulus image Y offset",
    **{
        f"{bar}_colorbar_{part}": f"{bar.replace('_', ' ')} {label}"
        for bar in COLOR_BARS
        for part, label in (
            ("orientation", "color bar orientation"),
            ("tickangle", "tick angle"),
            ("tickfont_size", "tick size"),
        )
    },
    "base_font_size": "figure font size",
    "gaze_trail_ms": "gaze trail",
    "fixation_gap_ms": "fixation gap",
    "anim_grid_step_ms": "replay frame step",
    "anim_max_frames": "replay frame cap",
    "export_dpi": "DPI",
    "highlight_style": "text highlighting",
}


def _plain_fields(section: str, names: str) -> tuple[tuple[str, str, str], ...]:
    known = SECTIONS.get(section)
    fields: list[tuple[str, str, str]] = []
    for spec in names.split():
        name, _, option = spec.partition("=")
        if known is not None:
            option = known[name]
        if not isinstance(SETTINGS.get(link_names.state_key(option)), _PLAIN_KINDS):
            raise TypeError(f"{section}.{name} has no setting read by its kind")
        label = _SKIP_LABELS.get(option, option.replace("_", " "))
        fields.append((name, link_names.state_key(option), label))
    return tuple(fields)


_PLAIN_KINDS = (Toggle, Color, Text, Choice, Bounded)
_PLAIN_FIELDS = {
    section: _plain_fields(section, names) for section, names in _PLAIN_SECTIONS.items()
}
#: Settings whose ``null`` in a file says nothing, rather than being a value
#: to check.
_NULL_KEEPS = frozenset(
    {
        "global_raw_gaze_color_mode",
        "global_saccade_color_mode",
        "global_fixation_symbol",
        "global_coordinate_grid_spacing",
        "global_crop_margin",
        *(
            f"global_{bar}_colorbar_{part}"
            for bar in COLOR_BARS
            for part in ("orientation", "tickangle", "tickfont_size")
        ),
    }
)
#: One scanpath's style in a `compare` entry, and how a skipped one is named
#: after the scanpath's number.
_COMPARE_FIELDS = {
    "fixation_color": "fixation color",
    "saccade_color": "saccade color",
    "word_box_color": "word box color",
    "word_box_fill_color": "word box fill color",
    "raw_gaze_color": "raw gaze color",
    "heatmap_colorscale": "heatmap color scale",
    "saccade_style": "line style",
    "saccade_width": "line width",
    "hollow_fixations": "hollow",
    "fixation_opacity": "opacity",
    "label_pattern": "label",
}


@dataclass
class _RestoreContext:
    """Validated writes and diagnostics for one plot-config restoration."""

    config: dict[str, Any]
    applied: int = 0
    skipped: list[Any] = field(default_factory=list)

    def section(self, name: str) -> dict[str, Any]:
        value = self.config.get(name)
        return value if isinstance(value, dict) else {}

    @staticmethod
    def number(value: object) -> float | None:
        try:
            # A value that is no number raises, and reads as None.
            number = float(cast("SupportsFloat | str", value))
            return number if math.isfinite(number) else None
        except (TypeError, ValueError, OverflowError):
            return None

    def put(self, key: str, value: object) -> None:
        # A number on a clamped key is held to its control's range whichever
        # section wrote it: past it, Streamlit resets the control to its
        # minimum without a word.
        if key in BOUNDS:
            try:
                value = sanitize_session_value(key, value)
            except (TypeError, ValueError):
                self.skipped.append(key)
                return
        if key.startswith(PREPROC_KEY_PREFIX) and preprocessing_enabled():
            # The 🧹 Preprocessing widgets render before the restore runs, so
            # their keys can't be written now; they're held for the next run, where `app._preprocessing_settings` applies them
            # ahead of the widgets.
            st.session_state.setdefault(PENDING_PREPROC_RESTORE_KEY, {})[key] = value
        else:
            st.session_state[key] = value
        self.applied += 1

    def put_valid(
        self, key: str, value: object, skip_label: str, *, valid: bool
    ) -> None:
        if valid:
            self.put(key, value)
        else:
            self.skipped.append(skip_label)

    def put_color(self, key: str, value: object) -> None:
        """A ``#rrggbb`` colour, or a blank where the setting takes one;
        anything else leaves the setting as it is."""
        blank = value == "" and SETTINGS[key] == Color(blank_ok=True)
        if isinstance(value, str) and (blank or HEX_COLOR.fullmatch(value)):
            self.put(key, value)

    def put_option(self, key: str, value: object, skip_label: str) -> None:
        """One of the menu ``key``'s options, spelt exactly as it is (or a
        blank where the menu takes one)."""
        match SETTINGS[key]:
            case Choice(options=options, blank_ok=blank_ok):
                valid = value in options or (blank_ok and value == "")
                self.put_valid(key, value, skip_label, valid=valid)

    def put_setting(self, key: str, value: object, skip_label: str) -> None:
        """``value`` from a settings file for the setting ``key``, read by
        the setting's kind."""
        match SETTINGS[key]:
            case Toggle():
                self.put(key, bool(value))
            case Color():
                self.put_color(key, value)
            # Figure text from a file is text, never markup.
            case Text() if isinstance(value, str):
                self.put(key, strip_markup(value))
            case Choice():
                self.put_option(key, value, skip_label)
            case Bounded():
                self.put_number(value, key, skip_label)
            case Text():
                pass
            case setting:
                raise TypeError(f"{key} ({setting}) is read by hand")

    def put_plain(self, section: str, values: Mapping[str, object]) -> None:
        """The settings of ``section`` that read by their kind alone."""
        for name, key, label in _PLAIN_FIELDS[section]:
            if name in values and (values[name] is not None or key not in _NULL_KEEPS):
                self.put_setting(key, values[name], label)

    def put_number(self, value: object, key: str, skip_label: str) -> None:
        """A number for the bounded control ``key``, held to its range (a
        whole number for a whole-number control); one that is no number is
        skipped."""
        number = self.number(value)
        if number is None:
            self.skipped.append(skip_label)
            return
        lo, hi = BOUNDS[key]
        whole = isinstance(lo, int) and isinstance(hi, int)
        self.put(key, max(lo, min(int(number) if whole else float(number), hi)))


def _restore_window(
    selection: dict[str, Any], key: str, trial_key: str, restore: _RestoreContext
) -> None:
    if "fixation_window" not in selection:
        return
    window = selection["fixation_window"]
    parsed = window_pair(window)
    if window is not None and parsed is None:
        restore.skipped.append("fixation index window")
        return
    _put_window(parsed, key, trial_key, restore)


def _restore_picked(selection: dict[str, Any], restore: _RestoreContext) -> None:
    """The fixations and words the saved figure marks, or none. A selection
    made before the file was opened must not clear them."""
    for name, key in SELECTION_STATE_KEYS.items():
        if name not in selection:
            continue
        names = selection[name]
        if names is not None and not isinstance(names, list):
            restore.skipped.append(name.replace("_", " "))
            continue
        restore.put(key, list(picked_names(names)))
        st.session_state.pop(SELECTION_READING, None)


def _restore_reading_window(
    reading: ComparedReading, key: str, trial_key: str, restore: _RestoreContext
) -> None:
    """A compared reading's own window, as `_restore_window` puts back A's."""
    if "fixation window" in reading.problems:
        restore.skipped.append("fixation index window")
        return
    _put_window(reading.window, key, trial_key, restore)


def _put_window(
    window: tuple[int, int] | None, key: str, trial_key: str, restore: _RestoreContext
) -> None:
    restore.put(key, window)
    restore.put(f"{key}_user_set", window is not None)
    # A previous selection in this session must not clear the incoming window.
    # The slider clamps it against the selected screen's indices when it mounts.
    st.session_state.pop(trial_key, None)


def _restore_plot_config(
    config: dict[str, Any],
    combos: pd.DataFrame,
    fixations: pd.DataFrame,
    raw_gaze: pd.DataFrame | None = None,
    words: pd.DataFrame | None = None,
) -> tuple[int, list[Any]]:
    """Seed session_state from an uploaded plot-config dict so the rail
    widgets render with the saved settings. Returns ``(applied, skipped)`` where
    ``skipped`` lists human-readable labels that didn't fit the current data.

    Inverse of the config built by ``plot_config.build_plot_config``. Runs
    before any widget renders (see ``apply_uploaded_plot_config``); data-
    dependent fields are validated against the loaded data and skipped when they
    don't apply, so a config shared with a different dataset degrades gracefully.
    Each section has its reader below, called in the order the file is read."""
    # Upgrade a schema-10 (or flag a newer) saved config to the current
    # schema before reading its fields.
    config, migration_note = _migrate_plot_config(config)
    if migration_note:
        st.toast(migration_note, icon=ICONS["warning"])
    # The file decides the rail, not a choice held from another dataset.
    from scanpath_studio.ui.controls import forget_set_aside_values

    forget_set_aside_values()
    restore = _RestoreContext(config)
    _restore_layers(restore)
    for name in ("illustration", "preprocessing"):
        restore.put_plain(name, restore.section(name))
    _restore_coloring(restore, fixations)
    _restore_sizing(restore)
    _restore_legends(restore)
    _restore_animation(restore)
    _restore_export(restore)
    _restore_setup(restore)
    _restore_axes(restore, fixations, raw_gaze, words)
    _restore_text(restore)
    restore.put_plain("labels", restore.section("labels"))
    _restore_highlighting(restore)
    _restore_design(restore)
    _restore_raw_gaze_style(restore)
    # ⬚ Word boxes' style. Absent in a config saved before the section had one,
    # which keeps the seeded defaults — additive, so no schema bump.
    restore.put_plain("word_boxes", restore.section("word_boxes"))
    _restore_compare_view(restore)
    _restore_compare_styles(restore)
    _restore_readings(restore, combos)

    if has_plot_section(config) and restore.applied:
        forget_design_selection(st.session_state)
    return restore.applied, restore.skipped


def _restore_layers(restore: _RestoreContext) -> None:
    """The layer switches, and a replay's own fixations."""
    layers = restore.section("layers")
    mode = restore.section("mode")
    if (
        "fixations" in layers
        or "saccades" in layers
        or isinstance(mode.get("animate"), bool)
    ):
        clear_replay_layer_restore()
    if original_screen.SETTINGS & {LAYER_STATE_KEYS.get(name) for name in layers}:
        original_screen.hand_over()
    for cfg_key, state_key in LAYER_STATE_KEYS.items():
        if cfg_key in layers:
            restore.put(state_key, bool(layers[cfg_key]))
    if mode.get(REPLAY_ONLY_FIXATIONS) is True:
        st.session_state[AUTO_REPLAY_FIXATIONS] = True


def _restore_coloring(restore: _RestoreContext, fixations: pd.DataFrame) -> None:
    """The ``coloring`` section: palette, colour-by, scales, drift correction,
    saccade classes and the colour ranges."""
    coloring = restore.section("coloring")
    _restore_palette(restore, coloring)
    restore.put_plain("coloring", coloring)
    if "color_by" in coloring:
        restore.put_valid(
            "global_color_by",
            coloring["color_by"],
            "color-by field",
            valid=coloring["color_by"] in color_field_options(fixations),
        )
    for cfg_key, state_key in (
        ("fixation_colorscale", "global_fixation_colorscale"),
        ("heatmap_colorscale", "global_heatmap_colorscale"),
    ):
        val = coloring.get(cfg_key)
        if val is not None:
            restore.put_valid(
                state_key,
                val,
                cfg_key.replace("_", " ").replace("colorscale", "color scale"),
                valid=val in COLORSCALES,
            )
    _restore_drift_correction(restore, coloring)
    _restore_saccade_types(restore, coloring)
    _restore_color_ranges(restore, coloring)


def _restore_palette(restore: _RestoreContext, coloring: dict[str, Any]) -> None:
    """The palette. It goes FIRST — it presets the individual colour keys, and
    every explicit colour saved alongside it must overwrite that preset, not
    the other way round. Same ordering rule as the `?palette=` deep link."""
    palette = coloring.get("palette")
    if palette is None:
        return
    if isinstance(palette, str) and palette in PALETTES:
        for state_key, value in palette_state(palette, include_compare=True).items():
            restore.put(state_key, value)
        restore.put("global_palette", palette)
    elif palette != CUSTOM_PALETTE:
        restore.skipped.append("palette")
    # `Custom` is a legitimate saved value, not a bad one — it means the
    # config was written from hand-edited colours, which ride in the explicit
    # colour keys. Nothing to preset, and nothing to warn about.


def _restore_drift_correction(
    restore: _RestoreContext, coloring: dict[str, Any]
) -> None:
    """Vertical drift correction. Validated like the deep link — an algorithm
    this build does not ship must not reach the selectbox. Skipped entirely
    while the feature is gated off, silently, for the same reason the deep
    link is (this only has to not crash)."""
    if not drift_correction_enabled():
        return
    if "drift_correction" in coloring:
        restore.put_option(
            "global_drift_correction",
            coloring["drift_correction"],
            "drift correction",
        )
    if "drift_connectors" in coloring:
        restore.put("global_drift_connectors", bool(coloring["drift_connectors"]))


def _restore_saccade_types(restore: _RestoreContext, coloring: dict[str, Any]) -> None:
    """The saccade class colours and the reading-class filter."""
    class_colors = coloring.get("saccade_type_colors")
    if isinstance(class_colors, dict):
        for cls_name in SACCADE_CLASS_EDITABLE:
            restore.put_color(
                f"global_saccade_color_{cls_name}", class_colors.get(cls_name)
            )
    # Unknown class names are dropped rather than rejecting the whole config —
    # a class this build does not classify would crash the multiselect, and
    # silently widening the filter is the safe way to be wrong (it shows more
    # saccades, never fewer than the file asked for).
    saccade_types = coloring.get("saccade_types")
    if isinstance(saccade_types, list):
        kept = [cls for cls in SACCADE_CLASS_ORDER if cls in saccade_types]
        if kept or not saccade_types:
            restore.put("global_saccade_types", kept or [NO_SACCADE_TYPES])


def _restore_color_ranges(restore: _RestoreContext, coloring: dict[str, Any]) -> None:
    """The fixation and heatmap colour ranges.

    Stored even when their layer is off — the rail draws them as given
    (`controls._explicit_pair`). A stored range means *explicit*, so a config
    saved while the range was auto (`null`) restores as auto rather than
    keeping whatever range this session happened to hold. The writer records
    the figure's *gated* range, though, so `null` says "auto" only where the
    saved figure drew that range at all — a config saved with the heatmap off
    says nothing about the heatmap's range."""
    layers = restore.section("layers")
    in_effect = {
        "fixation_range": bool(layers.get("fixations"))
        and coloring.get("color_by") not in (None, UNIFORM_COLOR_FIELD, "line"),
        "heatmap_color_range": bool(layers.get("heatmap"))
        and coloring.get("heatmap_metric") in ("duration_ms", "counts"),
    }
    for cfg_key, state_key, label in (
        ("fixation_range", "global_fixation_color_range", "fixation color range"),
        ("heatmap_color_range", "global_heatmap_color_range", "heatmap color range"),
    ):
        rng = coloring.get(cfg_key)
        if isinstance(rng, (list, tuple)) and len(rng) == 2:
            lo, hi = restore.number(rng[0]), restore.number(rng[1])
            restore.put_valid(
                state_key, (lo, hi), label, valid=lo is not None and hi is not None
            )
        elif cfg_key in coloring and rng is None and in_effect[cfg_key]:
            forget_color_range(state_key)


def _restore_marker_sizes(
    restore: _RestoreContext, value: object, key: str, label: str
) -> None:
    """A ``[lo, hi]`` marker size range onto ``key``, as whole numbers held to
    its slider; a pair that is not two numbers is skipped as ``label``."""
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return
    lo, hi = restore.number(value[0]), restore.number(value[1])
    if lo is None or hi is None:
        restore.skipped.append(label)
    else:
        restore.put(key, clamp(key, (int(lo), int(hi))))


def _restore_sizing(restore: _RestoreContext) -> None:
    """The marker size and duration ranges, and the rest of ``sizing``."""
    sizing = restore.section("sizing")
    _restore_marker_sizes(
        restore,
        sizing.get("marker_size_range"),
        "global_marker_size_range",
        "marker size range",
    )
    durations = sizing.get("marker_duration_range")
    if isinstance(durations, (list, tuple)) and len(durations) == 2:
        lo, hi = restore.number(durations[0]), restore.number(durations[1])
        if lo is None or hi is None or not math.isfinite(lo + hi):
            restore.skipped.append("marker duration range")
        else:
            restore.put(
                "global_marker_duration_range",
                clamp("global_marker_duration_range", (round(lo), round(hi))),
            )
    restore.put_plain("sizing", sizing)


def _restore_legends(restore: _RestoreContext) -> None:
    """Each legend's placement; one that does not read is skipped alone."""
    legends = restore.config.get("legends")
    if not isinstance(legends, dict):
        return
    from ..figures.plots import normalize_legend_layout

    for kind in LEGEND_PARAMS.values():
        if kind not in legends:
            continue
        try:
            spec = normalize_legend_layout({kind: legends[kind]})[kind]
        except (ValueError, TypeError, AttributeError):
            restore.skipped.append(f"{LEGEND_KIND_LABELS[kind]} legend")
            continue
        if spec["size"] is not None:
            spec["size"] = legend_size(spec["size"])
        for key, value in legend_state(kind, spec).items():
            restore.put(key, value)


def _restore_text_value(
    restore: _RestoreContext, key: str, value: object, label: str
) -> None:
    """``value`` read as a link reads ``key``'s text; one that doesn't read
    is skipped as ``label``."""
    try:
        restore.put(key, read_text(key, value))  # ty: ignore[invalid-argument-type] -- a file's value of any type is read as a link's text, which refuses what doesn't read
    except (TypeError, ValueError):
        restore.skipped.append(label)


def _restore_animation(restore: _RestoreContext) -> None:
    """The animation frame grid and the replay speed."""
    animation = restore.section("animation")
    # An older saved replay has no word highlight. A partial settings edit
    # with no replay mode leaves the current preference alone.
    if (
        "highlight_current_word" not in animation
        and restore.section("mode").get("animate") is True
    ):
        restore.put("global_highlight_current_word", False)
    if "gaze_history" in animation:
        _restore_text_value(
            restore,
            "global_gaze_history",
            animation["gaze_history"],
            "gaze history",
        )
    for key in (
        "gaze_hold",
        "gaze_fade",
        "highlight_current_word",
        "trail_fixations",
        "gaze_spotlight",
        "estimate_onsets",
    ):
        if key in animation:
            try:
                restore.put("global_" + key, coerce_bool(animation[key]))
            except ValueError:
                restore.skipped.append(key)
    restore.put_plain("animation", animation)
    # The replay speed, against the ⚙ Playback slider's own options.
    if "playback_speed" in animation:
        try:
            restore.put(
                "single_playback_speed",
                parse_playback_speed(animation["playback_speed"]),
            )
        except (TypeError, ValueError):
            restore.skipped.append("playback speed")


def _restore_export(restore: _RestoreContext) -> None:
    """Export → Current figure's print size; a blank width is the
    screen-size PNG. Then the canvas size."""
    export = restore.section("export")
    if "width" in export:
        if export["width"] in (None, ""):
            restore.put("export_figure_width", None)
        else:
            restore.put_number(export["width"], "export_figure_width", "width")
    if "unit" in export:
        _restore_text_value(
            restore, "export_figure_width_unit", export["unit"], "width unit"
        )
    for name in ("export", "canvas_px"):
        restore.put_plain(name, restore.section(name))


def _restore_setup(restore: _RestoreContext) -> None:
    """The recording setup: only the settings the section states.

    The wizard's setup file also carries an `experimental_setup` — a
    `SetupSnapshot`, which has no `display_dpi` / `stimulus_font_pt` /
    `use_stimulus_font_pt` — and loading one through the settings-file
    uploader must not overwrite those three with the reader's own fallbacks."""
    setup = restore.section("experimental_setup")
    for key, label in (
        ("monitor_width_mm", "monitor width"),
        ("viewing_distance_mm", "viewing distance"),
    ):
        if key in setup:
            restore.put_number(setup[key], f"global_{key}", label)
    if "display_dpi" in setup:
        display_dpi = restore.number(setup["display_dpi"])
        restore.put_valid(
            "global_display_dpi",
            max(20.0, min(float(display_dpi), 1000.0))
            if display_dpi is not None
            else 96.0,
            "display DPI",
            valid=display_dpi is not None,
        )
    if "stimulus_font_pt" in setup:
        stimulus_font = restore.number(setup["stimulus_font_pt"])
        restore.put_valid(
            "global_stimulus_font_pt",
            max(4.0, min(float(stimulus_font), 144.0))
            if stimulus_font is not None
            else 12.0,
            "stimulus font",
            valid=stimulus_font is not None,
        )
    if "use_stimulus_font_pt" in setup:
        restore.put("global_use_stimulus_font_pt", bool(setup["use_stimulus_font_pt"]))


def _restore_axes(
    restore: _RestoreContext,
    fixations: pd.DataFrame,
    raw_gaze: pd.DataFrame | None,
    words: pd.DataFrame | None,
) -> None:
    """The axis fields, each one the data has; Gaze over time needs both."""
    axes = restore.section("axes")
    numeric = numeric_field_options(fixations, raw_gaze, words)
    if (axes.get("x_field"), axes.get("y_field")) == GAZE_OVER_TIME and not all(
        field in numeric for field in GAZE_OVER_TIME
    ):
        restore.skipped.append("Gaze over time (no recorded fixation onsets)")
    else:
        for cfg_key, state_key, label in (
            ("x_field", "global_x_field", "X axis field"),
            ("y_field", "global_y_field", "Y axis field"),
        ):
            val = axes.get(cfg_key)
            if val is not None:
                restore.put_valid(state_key, val, label, valid=val in numeric)
    _restore_axis_limits(restore, axes)
    restore.put_plain("axes", axes)


def _restore_axis_limits(restore: _RestoreContext, axes: dict[str, Any]) -> None:
    """The screen view's own axis limits and a chart axis's: a stored pair
    sets them, and a ``null`` puts that axis back to Auto, as the file's
    figure drew it. A chart's tick step is the same: ``null`` lets Plotly
    choose."""
    for cfg_key in ("x_tick_step", "y_tick_step"):
        if cfg_key in axes:
            label = f"{cfg_key[0]} tick step"
            if axes[cfg_key] is None:
                restore.put("global_" + cfg_key, None)
            else:
                restore.put_number(axes[cfg_key], "global_" + cfg_key, label)
    for cfg_key, label in (
        ("x_range", "horizontal axis range"),
        ("y_range", "vertical axis range"),
        ("chart_x_range", "horizontal chart axis range"),
        ("chart_y_range", "vertical chart axis range"),
    ):
        pair = axes.get(cfg_key)
        state_key = "global_" + cfg_key
        if cfg_key not in axes:
            continue
        if pair is None:
            forget_color_range(state_key)
            continue
        ends = (
            [restore.number(end) for end in pair]
            if isinstance(pair, (list, tuple)) and len(pair) == 2
            else []
        )
        lo, hi = (ends + [None, None])[:2]
        if lo is None or hi is None or lo == hi:
            restore.skipped.append(label)
        else:
            restore.put(state_key, (min(lo, hi), max(lo, hi)))


def _is_field_list(value: object) -> TypeGuard[list[str]]:
    """Whether ``value`` is a list of field names."""
    return isinstance(value, list) and all(isinstance(field, str) for field in value)


def _restore_text(restore: _RestoreContext) -> None:
    """The ``text`` section: the font and the hover fields."""
    text = restore.section("text")
    restore.put_plain("text", text)
    if isinstance(text.get("font_family"), str) and text["font_family"].strip():
        restore.put("global_font_family", text["font_family"])
    measure = text.get("word_hover_measure", DEFAULT_WORD_HOVER_MEASURE)
    has_measure = "word_hover_measure" in text and (
        measure is None or isinstance(measure, str)
    )
    if has_measure:
        restore.put("global_word_hover_measure", measure)
    word_hover_fields = text.get("word_hover_fields")
    if word_hover_fields is None and (has_measure or "word_hover_fields" in text):
        word_hover_fields = default_word_hover_fields(
            measure if isinstance(measure, str) else None
        )
    if _is_field_list(word_hover_fields):
        restore.put("global_word_hover_fields", word_hover_fields)
    fixation_hover_fields = text.get("fixation_hover_fields")
    if fixation_hover_fields is None and "fixation_hover_fields" in text:
        fixation_hover_fields = list(DEFAULT_FIXATION_HOVER_FIELDS)
    if _is_field_list(fixation_hover_fields):
        restore.put("global_fixation_hover_fields", fixation_hover_fields)


def _restore_highlighting(restore: _RestoreContext) -> None:
    """The highlight column, the fixation flags and the background."""
    highlighting = restore.section("highlighting")
    restore.put_plain("highlighting", highlighting)
    column = highlighting.get("highlight_column")
    if isinstance(column, str) and column:
        # The rail's `controls._hold_unavailable` clears this if it isn't a column in the
        # restored-onto data, so it needs no validation against words here.
        restore.put("global_highlight_column", column)
    if isinstance(tags := highlighting.get("highlight_tags"), list):
        restore.put(HIGHLIGHT_TAGS, clean_tags(tags))
    flags = highlighting.get("fixation_flags")
    if isinstance(flags, dict):
        # The writer saves every category.
        for cat in FIXATION_FLAG_CATEGORIES:
            spec = flags.get(cat)
            if isinstance(spec, dict):
                _restore_fixation_flag(restore, cat, spec)
    bg = highlighting.get("background_color")
    if isinstance(bg, str) and bg:
        for key, value in background_state(bg).items():
            restore.put(key, value)


def _restore_fixation_flag(
    restore: _RestoreContext, cat: str, spec: dict[str, Any]
) -> None:
    """One fixation class's highlight or hide: its mode, threshold, marker
    and colour."""
    mode = spec.get("mode")
    if mode in FIXATION_FLAG_MODES:
        restore.put(f"global_fixclass_{cat}_mode", mode)
    if cat in FIXATION_DURATION_FLAGS and spec.get("threshold_ms") is not None:
        threshold = _RestoreContext.number(spec["threshold_ms"])
        if threshold is not None:
            restore.put(f"global_fixclass_{cat}_threshold_ms", int(threshold))
    sym = spec.get("symbol")
    if isinstance(sym, str) and sym in FIXATION_FLAG_MARKERS:
        restore.put(f"global_fixclass_{cat}_symbol", sym)
    if cat == "tagged" and isinstance(spec.get("tags"), list):
        restore.put(FIXATION_FLAG_TAGS, clean_tags(spec["tags"]))
    restore.put_color(f"global_fixclass_{cat}_color", spec.get("color"))


def _restore_design(restore: _RestoreContext) -> None:
    """The finer design choices. Additive: a file with no `design` section
    changes none of them."""
    design = restore.section("design")
    for name in _DESIGN_PARAMS:
        if name not in design:
            continue
        value, state_key = design[name], LINK_PARAMS[name]
        label = name.replace("_", " ")
        match SETTINGS[state_key]:
            case Toggle():
                restore.put(state_key, bool(value))
            case Color():
                restore.put_valid(
                    state_key,
                    value,
                    label,
                    valid=isinstance(value, str)
                    and HEX_COLOR.fullmatch(value) is not None,
                )
            case Bounded():
                restore.put_number(value, state_key, label)


def _restore_raw_gaze_style(restore: _RestoreContext) -> None:
    """Raw gaze's own style. The section's `available` / `points` describe
    the trial the config was saved on, not a setting. Absent in a config saved
    before this existed, which keeps the seeded defaults."""
    gaze_style = restore.section("raw_gaze")
    restore.put_plain("raw_gaze", gaze_style)
    if "legend" in gaze_style:
        try:
            restore.put(
                "global_show_raw_gaze_legend", coerce_bool(gaze_style["legend"])
            )
        except ValueError:
            restore.skipped.append("raw gaze legend")


def _restore_compare_view(restore: _RestoreContext) -> None:
    """The compare *view* (layout + whose stimulus an overlay draws).

    Validated against the segmented controls' exact options for the same
    reason the URL params are: seeding a value outside them makes the widget
    raise. An absent section leaves the current values alone."""
    compare_view = restore.config.get("compare_view")
    if not isinstance(compare_view, dict):
        return
    # The A/B legend switch rides in the same section.
    restore.put_plain("compare_view", compare_view)
    for name, label in (
        ("layout", "compare layout"),
        ("stimulus", "compare stimulus source"),
    ):
        if name not in compare_view:
            continue
        try:
            value = read_text(f"single_compare_{name}", compare_view[name])
        except ValueError:
            restore.skipped.append(label)
            continue
        restore.put(f"single_compare_{name}", value)


def _restore_compare_styles(restore: _RestoreContext) -> None:
    """Per-scanpath comparison styling (cmp{idx}_*), A to D. A short or
    hand-edited list degrades gracefully — a missing field just keeps the
    seeded default."""
    compare = restore.config.get("compare")
    if not isinstance(compare, list):
        return
    for idx, entry in enumerate(compare[:4]):
        if isinstance(entry, dict):
            _restore_compare_entry(restore, idx, entry)


def _restore_compare_entry(
    restore: _RestoreContext, idx: int, entry: dict[str, Any]
) -> None:
    """Scanpath ``idx``'s own style, from its ``compare`` entry."""
    # A blank colour or colour scale is a real value (follow the
    # scanpath's fixation colour, or the figure's) and clears an
    # override the session already holds.
    for name, label in _COMPARE_FIELDS.items():
        if name in entry:
            restore.put_setting(
                f"cmp{idx}_{name}", entry[name], f"scanpath {idx + 1} {label}"
            )
    # The word-box opacities: null follows the figure's again.
    for part in ("line", "fill"):
        name = f"word_box_{part}_opacity"
        if name not in entry:
            continue
        if entry[name] is None:
            st.session_state.pop(f"cmp{idx}_{name}", None)
            restore.applied += 1
        else:
            restore.put_number(
                entry[name],
                f"cmp{idx}_{name}",
                f"scanpath {idx + 1} word box {part} opacity",
            )
    _restore_marker_sizes(
        restore,
        entry.get("marker_size_range"),
        f"cmp{idx}_marker_size_range",
        f"scanpath {idx + 1} marker size",
    )
    # B's, C's and D's own filters ride their entries. A's are the
    # config's ordinary `fixation_flags` / `saccade_types`, so an
    # entry-level copy on the first scanpath is not read.
    if idx >= 1:
        _restore_compare_filters(entry, restore.put, f"cmp{idx}")


def _restore_readings(restore: _RestoreContext, combos: pd.DataFrame) -> None:
    """The trial selection, its window, the figure mode and the readings it
    compares with theirs."""
    selection = restore.section("selection")
    if selection:
        selection, _shift = _with_demo_screen(selection)
        if _restore_selection(selection, combos):
            restore.applied += 1
            _restore_window(selection, SINGLE_FIX_RANGE, "_fix_range_trial", restore)
            _restore_picked(selection, restore)
            if isinstance(selection.get("window_all_trials"), bool):
                restore.put(
                    "single_fix_range_all_trials", selection["window_all_trials"]
                )
        else:
            _row, reason = _match_selection(selection, combos)
            restore.skipped.append(f"trial selection ({reason})")

    compared = _saved_compared(selection)
    _restore_figure_mode(restore.config, compared, combos, restore.put, restore.skipped)
    entries = selection.get(COMPARED) if isinstance(selection, dict) else None
    if (
        compared
        and isinstance(entries, list)
        and len(compared) < min(len(entries), MAX_COMPARE_SCANPATHS - 1)
    ):
        letter = COMPARE_SIDE_LETTERS[len(compared) + 1]
        restore.skipped.append(f"scanpath {letter} (the file names no reading for it)")
    if (
        compared
        and restore.section("mode").get("compare") is True
        and st.session_state.get(SINGLE_COMPARE_TOGGLE)
    ):
        _restore_reading_window(
            compared[0], SINGLE_COMPARE_FIX_RANGE, "_compare_fix_range_trial", restore
        )
        _restore_extra_windows(compared[1:], restore)


def _saved_compared(selection: object) -> tuple[ComparedReading, ...]:
    """The readings the file compares A with (`read_compared`), a bundled-demo
    B that names no screen opening its paragraph (`_demo_compare_selection`)."""
    if not isinstance(selection, dict):
        return ()
    entries = selection.get(COMPARED)
    if isinstance(entries, list) and entries and isinstance(entries[0], dict):
        selection = {
            **selection,
            COMPARED: [_demo_compare_selection(entries[0]), *entries[1:]],
        }
    return read_compared(selection)


def _compare_b_problem(
    reading: ComparedReading | None, combos: pd.DataFrame
) -> tuple[str | None, str]:
    """``(the reading's dataset or None, "")`` when a saved scanpath B, C or D
    can be requested, else ``(None, reason)``.

    A reading in the open dataset is checked against the pool now, by the same
    exact reader-and-trial rule as A. One in another dataset can only be
    checked once that dataset is loaded — Compare's picker reports it then (see
    `tabs` → the pending-compare consumer) — so here it is enough that the
    dataset is one this app can draw it from.
    """
    if reading is None or not reading.trial:
        return None, "the file has no second trial"
    if not reading.participant:
        return None, "the file's second trial has no participant"
    if "dataset" in reading.problems:
        return None, "the file has an invalid comparison dataset"
    source, problem = _saved_reading_source(reading)
    if problem:
        return None, problem
    if source in (None, "") or source == current_dataset_token(st.session_state):
        _row, reason = _match_selection(reading.entry(), combos)
        return None, reason
    problem = _secondary_dataset_problem(source)
    return (None, problem) if problem else (str(source), "")


def _saved_reading_source(reading: ComparedReading) -> tuple[str | None, str]:
    """``(the choice the reading's dataset is open under, "")``, or ``(None,
    reason)`` for a dataset of the user's that this session doesn't have."""
    source = reading.dataset
    if not source:
        return source, ""
    match = match_upload(st.session_state, source, reading.dataset_id)
    if match.token is not None:
        return match.token, ""
    if match.problem == "ambiguous":
        return None, f"more than one dataset matches {source}"
    if reading.dataset_id is not None:
        return None, f"its dataset {source} is not available here"
    # A built-in reading is named by its token or by the name it was
    # shown as.
    return builtin_token(source, lambda: own_dataset_names(st.session_state)), ""


def _secondary_dataset_problem(source: str) -> str:
    """Why a compared scanpath can't come from the other dataset ``source``,
    or ``""``."""
    from .data_source import secondary_dataset_options

    offered = {
        name: (ready, why)
        for name, ready, why in secondary_dataset_options(
            exclude=current_dataset_token(st.session_state)
        )
    }
    if source not in offered:
        return f"its dataset {source} is not available here"
    ready, why = offered[source]
    if not ready:
        return f"its dataset {source} is not ready ({why or 'not found'})"
    return ""


def _restore_figure_mode(
    config: dict[str, Any],
    compared: Sequence[ComparedReading],
    combos: pd.DataFrame,
    put: Callable[[str, object], None],
    skipped: list[Any],
) -> None:
    """Put the figure back in the mode it was saved in.

    ``mode`` is explicit both ways — a static file switches a running Animate
    or Compare *off*, so restoring a figure gives that figure. A comparison
    restores only with the B it names (requested through the same pending
    selection a ``?compare=`` link uses, so B's picker resolves it); when B
    cannot be named here, Compare stays off and the file's restore notice says
    why, rather than pairing A with whichever reading B's picker defaults to.
    """
    mode = config.get("mode")
    if not isinstance(mode, dict):
        return  # the file never said, so nothing is guessed
    if isinstance(mode.get("animate"), bool):
        put(SINGLE_ANIMATE, mode["animate"])
    if not isinstance(mode.get("compare"), bool):
        return
    if not mode["compare"]:
        put(SINGLE_COMPARE_TOGGLE, False)
        st.session_state.pop(PENDING_COMPARE_STATE_KEY, None)
        return
    second = compared[0] if compared else None
    source, reason = _compare_b_problem(second, combos)
    if reason or second is None:
        put(SINGLE_COMPARE_TOGGLE, False)
        st.session_state.pop(PENDING_COMPARE_STATE_KEY, None)
        skipped.append(f"comparison ({reason})")
        return
    put(SINGLE_COMPARE_TOGGLE, True)
    from .data_source import THIS_DATASET

    put(COMPARE_SOURCE_STATE_KEY, source or THIS_DATASET)
    st.session_state[PENDING_COMPARE_STATE_KEY] = {
        "participant_id": second.participant,
        "trial_id": second.trial,
    }
    if second.screen:
        put(SINGLE_COMPARE_SCREEN_ID, second.screen)
    else:
        st.session_state.pop(SINGLE_COMPARE_SCREEN_ID, None)
    _restore_compare_extras(compared[1:], combos, put, skipped)


def _restore_compare_extras(
    extras: Sequence[ComparedReading],
    combos: pd.DataFrame,
    put: Callable[[str, object], None],
    skipped: list[str],
) -> None:
    """Put Compare's slots after B back as the file names them, each checked
    as B is; the slots stop at the first reading that cannot be named here."""
    state = st.session_state
    for slot in COMPARE_EXTRA_SLOTS:
        for part in ("dataset", "trial", "screen_id"):
            state.pop(compare_extra_key(slot, part), None)
    count = 0
    for slot, reading in zip(COMPARE_EXTRA_SLOTS, extras, strict=False):
        source, reason = _compare_b_problem(reading, combos)
        if reason:
            skipped.append(f"scanpath {reading.letter} ({reason})")
            break
        put(compare_extra_key(slot, "dataset"), source or SAME_DATASET)
        put(compare_extra_key(slot, "trial"), compare_value(*reading.ids))
        if reading.screen:
            put(compare_extra_key(slot, "screen_id"), reading.screen)
        count += 1
    put(COMPARE_EXTRA_COUNT, count)


def _restore_extra_windows(
    extras: Sequence[ComparedReading], restore: _RestoreContext
) -> None:
    """C's and D's own windows, for each slot the file put back
    (`_restore_compare_extras`)."""
    count = int(st.session_state.get(COMPARE_EXTRA_COUNT) or 0)
    for slot, reading in zip(COMPARE_EXTRA_SLOTS, extras[:count], strict=False):
        _restore_reading_window(
            reading,
            COMPARE_EXTRA_FIX_RANGES[slot],
            f"_compare{slot}_fix_range_trial",
            restore,
        )


def apply_uploaded_plot_config(
    combos: pd.DataFrame,
    fixations: pd.DataFrame,
    raw_gaze: pd.DataFrame | None = None,
    words: pd.DataFrame | None = None,
) -> None:
    """Restore settings from a freshly uploaded plot-config JSON, once per file.

    Reads the file captured by 🔗 Share → Settings file's ``plot_config_upload``
    uploader (persisted in session_state across reruns) and writes the saved
    settings into session_state *before* the widgets render — the same mechanism
    as ``apply_url_preset``. Deduped by upload identity (``upload_identity``:
    the upload's ``file_id`` + a content hash) so manual tweaks made after a
    restore aren't clobbered on every rerun, while a fresh upload — another
    file, or the same one again — applies. Clearing the uploader forgets the
    marker. Call right after the trial combos are built, before the
    canvas/visualization controls."""
    replay = st.session_state.pop(_PLOT_CONFIG_TOAST_KEY, None)
    if replay is not None:
        applied, any_skipped = replay
        _toast_restored(applied, any_skipped=any_skipped)
    uploaded = st.session_state.get("plot_config_upload")
    if uploaded is None:
        st.session_state.pop("_plot_config_last_import", None)
        st.session_state.pop(PLOT_CONFIG_REJECTED_KEY, None)
        return
    signature = upload_identity(uploaded)
    if st.session_state.get("_plot_config_last_import") == signature:
        return
    # Stamp the signature up front so a malformed file isn't retried every rerun.
    st.session_state["_plot_config_last_import"] = signature
    st.session_state.pop("_plot_config_skipped", None)
    st.session_state.pop(PLOT_CONFIG_REJECTED_KEY, None)
    try:
        config = documents.loads(uploaded.getvalue())
        if not isinstance(config, dict):
            raise ValueError("expected a JSON object")
    except (ValueError, UnicodeDecodeError, RecursionError):
        _reject_settings_file("That file isn't a settings file.")
        return
    from ..figures import publication
    from . import publication_ui

    if config.get("schema") == publication.SCHEMA:
        try:
            publication_ui.restore(config)
        except ValueError as exc:
            _reject_settings_file(str(exc))
            return
        st.rerun()

    try:
        applied, skipped = _restore_plot_config(
            config, combos, fixations, raw_gaze, words
        )
    except Exception as exc:  # backstop for an unexpectedly shaped config
        # A `DocumentError` says on its own what the file is not.
        failed = f"Couldn't apply that settings file: {exc}"
        _reject_settings_file(
            str(exc) if isinstance(exc, DocumentError) else failed,
            unchanged=isinstance(exc, DocumentError),
        )
        return
    st.session_state["_plot_config_skipped"] = skipped
    staged = st.session_state.get(PENDING_PREPROC_RESTORE_KEY) or {}
    restaged = any(st.session_state.get(k) != v for k, v in staged.items())
    if restaged:
        # Preprocessing reshapes the frames this run already filtered and drew,
        # so run again with the restored values in place (the toast is replayed
        # by the next run's `apply_uploaded_plot_config`).
        st.session_state[_PLOT_CONFIG_TOAST_KEY] = (applied, bool(skipped))
        st.rerun()
    st.session_state.pop(PENDING_PREPROC_RESTORE_KEY, None)
    _toast_restored(applied, any_skipped=bool(skipped))


_PLOT_CONFIG_TOAST_KEY = "_plot_config_restored_toast"

#: Why the uploaded settings file wasn't applied, shown under the Restore
#: settings box (`tabs`) until the file is removed or another one is chosen:
#: the toast that also says it fades and appears far from the box.
PLOT_CONFIG_REJECTED_KEY = "_plot_config_rejected"


def _reject_settings_file(message: str, *, unchanged: bool = True) -> None:
    """Toast ``message`` and keep it, with whether anything was applied, for
    the note under the box. A restore that fails partway may have written
    some settings already."""
    st.toast(message, icon=ICONS["warning"])
    outcome = (
        "Nothing was changed."
        if unchanged
        else "Some of its settings may already be applied."
    )
    st.session_state[PLOT_CONFIG_REJECTED_KEY] = f"{message} {outcome}"


def _toast_restored(applied: int, *, any_skipped: bool) -> None:
    if applied:
        st.toast(
            f"Restored {plural(applied, 'setting')} from the settings file.",
            icon=ICONS["success"],
        )
    elif not any_skipped:
        _reject_settings_file("The settings file had no recognized settings.")


def _build_share_query(
    data_choice: str,
    *,
    include_participant: bool = True,
    include_trial: bool = True,
    with_digest: bool = True,
) -> tuple[str, list[Any]]:
    """Build the deep-link query string that reproduces the current view.

    Reads the resolved trial selection and visualization settings back out of
    ``st.session_state`` and encodes them with the same URL schema
    ``apply_url_preset`` / ``apply_url_trial_selection`` parse, so opening the
    link reopens the app on this trial with these settings.

    ``include_participant`` / ``include_trial`` let the caller leave the
    identifying half out of the link — a URL lands in browser history, proxy
    logs, ``Referer`` headers and chat previews, so naming a participant there
    is opt-out-able. Dropping only the participant still lands on the
    trial when its id is unique in the recipient's pool: ``_restore_selection``
    looks a participant-free request up by trial id alone. The
    view settings are unaffected either way.

    ``with_digest=False`` leaves out the content digest of an added dataset,
    which hashes every table of it in full the first time. A closed Share
    subtab builds its link but does not draw it; opening Share reruns with the
    digest.

    Returns ``(query_string, caveats)`` — ``caveats`` holds human-readable notes
    when the link can't fully reproduce the view (e.g. an uploaded data source
    a URL can't rebuild). The query string is URL-encoded and has no leading
    ``?``; the copy widget composes it onto the live origin client-side.

    The link is written in steps, each its own function below: the source,
    an authored draft, the readings, the settings, then what is pruned from
    them and what the link adds about itself.
    """

    params: dict[str, str] = {}
    caveats: list[Any] = []
    _source_link_params(data_choice, params, caveats, with_digest=with_digest)
    _authored_link_params(data_choice, params, caveats)
    selection = st.session_state.get("_share_selection") or {}
    _reading_link_params(
        selection,
        params,
        include_participant=include_participant,
        include_trial=include_trial,
    )
    # The second scanpath. Gated on `include_trial` for the same reason A's
    # trial is — lower-level callers may omit identity from a URL even though
    # the app's Share panel always includes it.
    compare = selection.get("compare") if include_trial else None
    extra_slots: dict[int, int] = {}
    if isinstance(compare, dict) and compare.get("trial_id") not in (None, ""):
        extra_slots = _compare_link_params(
            compare,
            params,
            caveats,
            include_participant=include_participant,
            with_digest=with_digest,
        )

    params.update(settings_params(st.session_state))
    # The two compare-view params describe a comparison, so they only travel
    # when one does. Their settings survive closing Compare, so the
    # generic value sweep above would otherwise stamp `cmp_layout`/`cmp_stimulus`
    # onto every later link — including ones where `compare=` was withheld
    # (`include_trial=False` / `include_participant=False`) or dropped because
    # B's corpus can't be rebuilt. They restore nothing on their own.
    if COMPARE_PARAM not in params:
        params.pop(COMPARE_LAYOUT_PARAM, None)
        params.pop(COMPARE_STIMULUS_PARAM, None)
    _prune_window(params, include_trial=include_trial)
    _prune_picked(params, caveats, include_trial=include_trial)
    _prune_compare_window(params)
    _prune_extra_windows(params, extra_slots)
    _prune_restated(data_choice, params, extra_slots)
    _renumber_extra_params(params, extra_slots)
    _export_and_replay_params(params)
    _link_notes(data_choice, params, caveats)
    return encode_link(params), caveats


def share_link_query(data_choice: str, **options: bool) -> tuple[str, list[Any]]:
    """The link Share → Link offers: `_build_share_query`'s, without what the
    recipient's app fills in itself.

    A setting at its default is left out (`link_defaults`), and so are the
    trial summary's fields while they are the ones the app chose for the
    dataset, which it chooses again from the recipient's copy
    (`link_protected_keys` keeps their own saved fields out of it)."""
    query, caveats = _build_share_query(data_choice, **options)
    state = st.session_state
    fields = state.get(TRIAL_SUMMARY_FIELDS)
    if fields and list(fields) == state.get(TRIAL_SUMMARY_SEEDED):
        params = parse_qsl(query, keep_blank_values=True)
        query = urlencode(
            [(k, v) for k, v in params if LINK_PARAMS.get(k) != TRIAL_SUMMARY_FIELDS]
        )
    return shorten(query), caveats


#: What a restart brings back of the replay and the compared scanpaths.
_SAVED_MODE_KEYS = COMPARE_EXTRA_STATE_KEYS | {
    SINGLE_ANIMATE,
    SINGLE_COMPARE_TOGGLE,
    SINGLE_COMPARE_SCREEN_ID,
    COMPARE_SOURCE_STATE_KEY,
    COMPARE_IDENTITY_STATE_KEY,
}


def link_protected_keys() -> frozenset[str]:
    """The settings this computer's saved ones must not fill in for the open
    link. A link that names its defaults describes the whole figure, so what
    it doesn't mention is a default, not the recipient's last choice.

    They stay saved (`persistence.restore_local_state`). What the linked view
    can't show is not held back at all: the page around the figure, the print
    size, and a comparison's styles without one. Nor is the recording setup,
    which is the dataset's."""
    params = st.query_params
    if link_version(params) is None:
        # A link that states the image or the words settles both, so the app's
        # own switch on an answer screen (`original_screen`) isn't resumed.
        stated = {LINK_PARAMS.get(name) for name in params}
        if stated & original_screen.SETTINGS:
            return original_screen.SETTINGS | {ORIGINAL_SCREEN_SHOWN}
        return frozenset()
    shown = LINK_STATE_KEYS - frozenset(SETUP_PARAMS.values())
    shown -= {
        *EXPORT_PARAMS.values(),
        MULTI_N_COLS,
        MULTI_SHOW_SELECTED,
        SINGLE_DATA_PANEL,
    }
    if COMPARE_PARAM not in params:
        shown -= {key for key in shown if str(key).startswith("cmp")}
    return shown | _SAVED_MODE_KEYS | {ORIGINAL_SCREEN_SHOWN}


def _warn_unknown_link_defaults(qp: Mapping[str, str]) -> None:
    """Say so when the link leaves out defaults this app doesn't have."""
    version = link_version(qp)
    if version == 0:
        warn_invalid_link_param(PARAM_LINK_DEFAULTS, qp[PARAM_LINK_DEFAULTS])
    elif version is not None and version > latest_version():
        st.warning(
            "This link was made with a newer version of Scanpath Studio, so some "
            "settings may look different here. Update the app to see the view as "
            "it was shared."
        )


def _source_link_params(
    data_choice: str,
    params: dict[str, str],
    caveats: list[Any],
    *,
    with_digest: bool,
) -> None:
    """The ``source`` a link opens: a built-in token, a public corpus, or the
    name of a dataset the user added."""
    source = SHAREABLE_SOURCES.get(data_choice)
    # Which public corpus this is, if any. Resolved only when
    # the choice isn't already a token of its own, so the ordinary sources never
    # pay for a registry lookup. `corpus_label` is the *registry label*, which is
    # what the picker collapsed away — see `_selected_corpus`.
    corpus_label, _ = ("", {}) if source else _selected_corpus(data_choice)
    if corpus_label and not source:
        # A corpus reachable by both tokens emits its own: OneStop's regimes
        # (`onestop_<regime>`). The generic token is additive.
        source = SHAREABLE_SOURCES.get(corpus_label)
    # Read through `registry_corpus_slugs`, not `corpus_slug` directly, so a slug
    # another entry would also answer to is never emitted: the reader refuses it,
    # and a link the recipient cannot resolve is worse than no link at all.
    corpus_slug_out = (
        registry_corpus_slugs().get(corpus_label, "")
        if corpus_label and not source
        else ""
    )
    if source:
        params["source"] = source
    elif corpus_slug_out:
        params["source"] = CORPUS_SOURCE_TOKEN
        params[PARAM_CORPUS] = corpus_slug_out
    else:
        _added_dataset_link_params(
            data_choice, params, caveats, with_digest=with_digest
        )


def _added_dataset_link_params(
    data_choice: str,
    params: dict[str, str],
    caveats: list[Any],
    *,
    with_digest: bool,
) -> None:
    """A dataset the user added: the link names it, and says what else the
    recipient needs.

    A link carries settings, never files — so for a dataset the user added
    there is nothing a URL could do that would save the recipient the
    upload. What it *can* do is name the route that saves them the
    re-mapping, which is a real second half of "load the same data": the
    column mapping and recording setup are exportable as JSON from the
    add-dataset screen's ⬇️ Download setup file, and re-applied from that screen's
    *Start from → A setup file*, so the caveat points there.

    The link names the dataset, so the recipient's app can open one of
    that name and say which is missing when it has none."""
    stored = (st.session_state.get("_datasets") or {}).get(data_choice)
    if stored is not None:
        from .dataset_registry import dataset_display_name

        params[PARAM_DATASET] = dataset_display_name(data_choice)
        # A stored dataset always has a share id.
        params[PARAM_DATASET_ID] = cast(
            "str", dataset_share_id(st.session_state, data_choice)
        )
        if with_digest:
            params[PARAM_DATASET_DIGEST] = share_dataset_fingerprint(stored)
    if stored and stored.get("authoring"):
        gaze = stored.get("raw_gaze")
        restore_gaze = (
            " Attach the same raw gaze table before opening the link."
            if gaze is not None and not gaze.empty
            else ""
        )
        caveats.append(
            "Send the editable draft with this link. Before opening the link, load the draft in "
            f"**Draw a scanpath** and save it as **{md_literal(params[PARAM_DATASET])}**."
            + restore_gaze
        )
    elif is_multipleye_entry(stored):
        # A session set is read as it is laid out, with no mapping to
        # send: the recipient adds the same session set.
        caveats.append(
            "A link can't carry this dataset's files, so the recipient needs "
            "the MultiplEYE session set too. They add it with "
            f"{ICONS['add']} **Add dataset → Import files → MultiplEYE "
            "session set**. The link names the dataset and carries the view "
            "settings."
        )
    else:
        caveats.append(
            "A link can't carry this dataset's files, so the recipient needs "
            "them too. Send the files with the setup file "
            f"({ICONS['edit']} **Edit dataset → Download setup file**). The "
            f"recipient adds the dataset with {ICONS['add']} **Add dataset → "
            "Import files** and restores the setup there. The link names the "
            "dataset and carries the view settings."
        )


def _authored_link_params(
    data_choice: str, params: dict[str, str], caveats: list[Any]
) -> None:
    """A drawing link carries one canvas. Keep other trials and details private."""
    if data_choice not in (AUTHOR_CHOICE, *MANUAL_SAMPLE_CHOICES):
        return
    from ..figures.authored_trials import simple
    from .drawing_trials import BOOKS

    book = st.session_state.get(BOOKS, {}).get(data_choice)
    if book and not simple(book.trials):
        caveats.append(
            "This link includes only the current drawing, without trial details. "
            "Download the editable draft to share all trials and their details."
        )
    draft = st.session_state.get("_manual_scanpath_drafts", {}).get(data_choice)
    if draft is not None:
        text, layout, events = draft
        params["author_text"] = text
        params["author_events"] = events.to_json(orient="records", double_precision=15)
        if layout != DEFAULT_LAYOUT:
            params["author_layout"] = json.dumps(layout, separators=(",", ":"))


def _reading_link_params(
    selection: Mapping[str, Any],
    params: dict[str, str],
    *,
    include_participant: bool,
    include_trial: bool,
) -> None:
    """Scanpath A's participant, trial and screen, as far as the caller lets
    the link name them."""
    participant = selection.get("participant_id")
    trial_id = selection.get("trial_id")
    screen_id = selection.get("screen_id")
    if include_participant and participant not in (None, ""):
        params["participant"] = str(participant)
    if include_trial and trial_id not in (None, ""):
        params["trial_id"] = str(trial_id)
    if include_trial and screen_id not in (None, ""):
        params["screen"] = str(screen_id)


def _compare_link_params(
    compare: dict[str, Any],
    params: dict[str, str],
    caveats: list[Any],
    *,
    include_participant: bool,
    with_digest: bool,
) -> dict[int, int]:
    """Scanpath B, and C and D beside it; returns the extra readings the link
    keeps (`_extra_link_params`). A built-in B has a source token; an uploaded
    B uses the same local ID and portable name as A."""
    participant_b = compare.get("participant_id")
    if include_participant and participant_b not in (None, ""):
        params[COMPARE_PARAM] = compare_value(participant_b, compare["trial_id"])
    else:
        # `compare=` has no trial-only spelling — it is `<pid>:<trial>`, and
        # a trial id alone is ambiguous across readers in B's corpus. Under
        # a programmatic link that drops participants, the comparison therefore
        # cannot travel, and the link must say so rather than arrive as a
        # single scanpath the recipient has no way to know was a pair.
        caveats.append(
            "The compared scanpath needs its participant id, which this link "
            "leaves out, so the link opens the first scanpath only."
        )
    source_b = compare.get("source")
    if source_b and COMPARE_PARAM in params:
        _compare_source_link_params(source_b, params, caveats, with_digest=with_digest)
    if COMPARE_PARAM not in params:
        return {}
    if compare.get("screen_id") not in (None, ""):
        params[COMPARE_SCREEN_PARAM] = str(compare["screen_id"])
    return _extra_link_params(shared_extras(st.session_state), params, caveats)


def _compare_source_link_params(
    source_b: str,
    params: dict[str, str],
    caveats: list[Any],
    *,
    with_digest: bool,
) -> None:
    """Where scanpath B comes from, when not from A's dataset: a built-in
    token, a dataset the user added, or a public corpus. A source the link
    can't name drops B from it."""
    token = SHAREABLE_SOURCES.get(source_b)
    if token:
        params[COMPARE_SOURCE_PARAM] = token
        return
    from .dataset_registry import dataset_display_name

    name_b = dataset_display_name(source_b)
    if share_id := dataset_share_id(st.session_state, source_b):
        params[COMPARE_DATASET_PARAM] = name_b
        params[COMPARE_DATASET_ID_PARAM] = share_id
        stored = st.session_state["_datasets"][source_b]
        if with_digest:
            params[COMPARE_DATASET_DIGEST_PARAM] = share_dataset_fingerprint(stored)
        files = (
            "MultiplEYE session set"
            if is_multipleye_entry(stored)
            else "data files and setup file"
        )
        caveats.append(
            f"Scanpath B uses **{md_literal(name_b)}**. Send its "
            f"{files} so the recipient can import it under "
            "that name before opening the link."
        )
    elif slug := registry_corpus_slugs().get(source_b):
        params[COMPARE_SOURCE_PARAM] = CORPUS_SOURCE_TOKEN
        params[COMPARE_CORPUS_PARAM] = slug
    else:
        params.pop(COMPARE_PARAM)
        caveats.append(
            f"The compared scanpath comes from **{md_literal(name_b)}**, "
            "which a link can't rebuild, so the link leaves it out."
        )


def _prune_window(params: dict[str, str], *, include_trial: bool) -> None:
    """Share a chosen window only alongside its reading, as in a settings file."""
    if not st.session_state.get(SINGLE_FIX_RANGE_ALL_TRIALS):
        params.pop(FIX_RANGE_ALL_TRIALS_PARAM, None)
    if (
        not include_trial
        or chosen_window(st.session_state, SINGLE_FIX_RANGE, "full_fix_range") is None
    ):
        params.pop(FIX_RANGE_PARAM, None)


def _prune_picked(
    params: dict[str, str], caveats: list[Any], *, include_trial: bool
) -> None:
    """The picked fixations and words, only beside their reading and while
    *Include the selection* is on."""
    included = included_selection(st.session_state)
    for name in SELECTION_STATE_KEYS:
        if name not in params:
            continue
        if not include_trial or name not in included:
            del params[name]
        elif len(params[name]) > MAX_LINK_VALUE_CHARS:
            del params[name]
            caveats.append(
                f"Too many {name.replace('_', ' ')} for a link, so the link leaves "
                "them out. The settings file keeps them."
            )


def _prune_compare_window(params: dict[str, str]) -> None:
    if (
        COMPARE_PARAM not in params
        or chosen_window(
            st.session_state, SINGLE_COMPARE_FIX_RANGE, "compare_full_fix_range"
        )
        is None
    ):
        params.pop(COMPARE_FIX_RANGE_PARAM, None)


def _prune_restated(
    data_choice: str, params: dict[str, str], extra_slots: Mapping[int, int]
) -> None:
    """The recording setup and Compare's per-scanpath styles travel only
    when they say something the recipient's own session would not: the
    generic sweeps stamp every seeded key, and a demo link that restated
    the demo's 2560x1440 would pin that canvas even where the source is later
    re-declared. The styles additionally need a comparison to describe — the
    same rule as `cmp_layout` / `cmp_stimulus`."""
    defaults = _link_defaults(data_choice)
    if COMPARE_PARAM in params and (palette := params.get("palette")) in PALETTES:
        # The link reader seeds the palette before applying individual overrides.
        defaults.update(palette_state(palette, include_compare=True))
    landing_keys = _extra_landing_keys(extra_slots)
    for url_key, state_key in {**SETUP_PARAMS, **COMPARE_STYLE_PARAMS}.items():
        if url_key not in params:
            continue
        # The recording setup is the *source's*: a link that cannot name the
        # source (an uploaded dataset) would pin its canvas on whatever the
        # recipient happens to have open. It travels in the dataset's own setup
        # file (⬇️ Download setup file) instead, which the source caveat
        # already points at.
        orphaned = (
            (url_key in COMPARE_STYLE_PARAMS and COMPARE_PARAM not in params)
            or (url_key in SETUP_PARAMS and "source" not in params)
            or _extra_style_orphaned(url_key, extra_slots)
        )
        # A reading that moves up a letter is seeded with that letter's
        # defaults on the recipient's side, so its value is tested against those.
        default_key = landing_keys.get(url_key, state_key)
        restated = default_key in defaults and _same_setting(
            st.session_state.get(state_key), defaults[default_key]
        )
        if orphaned or restated:
            params.pop(url_key)


def _export_and_replay_params(params: dict[str, str]) -> None:
    """The print size, only while a width is set; and a replay's tab and
    its layers."""
    # Without a width the PNG is drawn at the screen size, which needs
    # nothing said.
    if not st.session_state.get(EXPORT_PARAMS["export_width"]):
        for url_key in EXPORT_PARAMS:
            params.pop(url_key, None)
    if st.session_state.get("single_animate"):
        params["tab"] = "animation"
        # Preserve both layers when replay turned fixations on temporarily.
        if st.session_state.get(AUTO_REPLAY_FIXATIONS):
            params["show_fixations"] = "0"
            params[REPLAY_FIXATIONS_PARAM] = "1"
        elif params.get("show_fixations") == "0":
            params[REPLAY_FIXATIONS_PARAM] = "0"


def _link_notes(data_choice: str, params: dict[str, str], caveats: list[Any]) -> None:
    """What the link says about itself: the recording setup's provenance, a
    title field it can't fill, Prepare figure and a Comparisons Match."""
    # A compact provenance badge for the recording setup. The link carries
    # the setup's *values* wherever they differ from the corpus' own — but it
    # also carries how the sender's setup
    # was known: without this the recipient cannot tell a monitor the sender
    # measured from one the app assumed on their behalf. Metadata about
    # settings, not a setting — it takes no input and changes no figure, which
    # is why it stops here and never becomes a `render` flag or a builder
    # argument.
    from scanpath_studio.ui.dataset_setup import active_setup_snapshot

    snapshot = active_setup_snapshot(data_choice)
    if snapshot is not None:
        params[SETUP_PROVENANCE_PARAM] = format_provenance_param(snapshot)

    # A `{trials.font_size}`-style field reads a metadata table, and
    # the tables belong to the sender's dataset — they never ride a link. The
    # pattern travels; its value only resolves where the same table is attached.
    if any(
        st.session_state.get(show)
        and f"{{{table}." in str(st.session_state.get(key) or "")
        for show, key in (
            ("global_show_title", "global_title_pattern"),
            ("global_show_caption", "global_caption_pattern"),
        )
        for table in ("participants", "trials", "texts")
    ):
        caveats.append(
            "The title or caption uses a metadata table field (like "
            "`{trials.font_size}`). Links don't carry metadata tables, so the "
            "field shows empty unless the recipient attaches the same table."
        )
    if st.session_state.get("share_prepare_figure"):
        params[PARAM_PREPARE] = "1"
    # Shared from Comparisons, the link reopens it on the same Match field.
    if st.session_state.get(MATCH_SHARE_STATE_KEY):
        params[PARAM_MATCH] = str(st.session_state[MATCH_SHARE_STATE_KEY])
        if st.session_state.get(MULTI_VIEW) == MULTI_VIEW_OVERLAY:
            params[PARAM_MATCH_VIEW] = "overlay"
    else:
        # The grid's columns and its selected trial lay out the Comparisons
        # subtab, which only a `match=` opens.
        params.pop(MATCH_COLUMNS_PARAM, None)
        params.pop(MATCH_SELECTED_PARAM, None)


def _prune_extra_windows(params: dict[str, Any], kept: Mapping[int, int]) -> None:
    """C's and D's windows on B's terms: each travels only while the link
    names its reading (``kept``, `_extra_link_params`), once its slider was
    dragged, and while it cuts that reading's full range."""
    fulls = {
        reading.slot: reading.full_window for reading in shared_extras(st.session_state)
    }
    for slot in COMPARE_EXTRA_SLOTS:
        param = COMPARE_EXTRA_FIX_RANGE_PARAMS[slot]
        key = COMPARE_EXTRA_FIX_RANGES[slot]
        if (
            slot not in kept.values()
            or chosen_window(st.session_state, key, full=fulls.get(slot)) is None
        ):
            params.pop(param, None)


def _extra_style_orphaned(url_key: str, kept: Mapping[int, int]) -> bool:
    """Whether ``url_key`` styles scanpath C or D and the link does not name
    that reading (``kept``, `_extra_link_params`): a style for a scanpath the
    recipient will not draw."""
    return any(
        url_key in names and slot not in kept.values()
        for slot, names in COMPARE_EXTRA_STYLE_PARAMS.items()
    )


def _restore_compare_filters(
    entry: dict[str, Any], put: Callable[[str, object], None], prefix: str
) -> None:
    """Seed a later scanpath's filter keys from its saved-config ``compare``
    entry — the same validation A's ``fixation_flags`` / ``saccade_types``
    get, onto its ``cmp1_*`` (B), ``cmp2_*`` (C) or ``cmp3_*`` (D) keys. It
    saves no marker or colour (it draws with A's), so only each category's
    mode and threshold are read."""
    flags = entry.get("fixation_flags")
    if isinstance(flags, dict):
        for cat in FIXATION_FLAG_CATEGORIES:
            spec = flags.get(cat)
            if not isinstance(spec, dict):
                continue
            if spec.get("mode") in FIXATION_FLAG_MODES:
                put(f"{prefix}_fixclass_{cat}_mode", spec["mode"])
            if cat in FIXATION_DURATION_FLAGS and spec.get("threshold_ms") is not None:
                threshold = _RestoreContext.number(spec["threshold_ms"])
                if threshold is not None:
                    put(f"{prefix}_fixclass_{cat}_threshold_ms", int(threshold))
    classes = entry.get("saccade_types")
    if isinstance(classes, list):
        kept = [cls for cls in SACCADE_CLASS_ORDER if cls in classes]
        if kept or not classes:
            put(f"{prefix}_saccade_types", kept or [NO_SACCADE_TYPES])


def _link_defaults(data_choice: str) -> dict[str, Any]:
    """What a recipient's own session resolves for the settings a link
    carries only when they differ, as ``{session key: value}``.

    A key missing from the result has no default the sender can know, so it
    always travels: the canvas of a source that declares no monitor is estimated
    from the data extents, which this function does not have (and, on a session
    that has switched sources, the live canvas may not be that estimate at all).

    * **Canvas** — the source's declared monitor (`dataset_setup.resolve_source_monitor`,
      without frames: an authoritative source answers from its registry, and the
      recipient's first run snaps to exactly that).
    * **DPI** — derived, as `app.seed_canvas_state` pins it, from the canvas and
      physical width the recipient will have. Those are the sender's own (each
      either on the link or re-resolved to the same value), so a DPI that still
      follows from them is re-derived identically and need not be sent.
    * **Base font** — the factory 16. A source that declares its typeface
      snaps the font family, which every link carries, and not this size.
    * **Everything else** — the factory values a fresh session pins
      (`dataset_setup.SETUP_DEFAULTS`, `controls.compare_style_defaults`).

    The elision assumes a *fresh* recipient session. The recovery cache
    restores after the link's presets, so a recording setup left off takes the
    recipient's cached value rather than the default (`link_protected_keys`
    holds back the rest).
    """
    from scanpath_studio.ui.controls import compare_style_defaults
    from scanpath_studio.ui.dataset_setup import (
        SETUP_DEFAULTS,
        resolve_source_monitor,
    )

    defaults = dict(SETUP_DEFAULTS)
    # What the source itself declares: the recipient has none of this
    # session's own saved setup for it, so a canvas the sender saved travels.
    width, height, authoritative = resolve_source_monitor(
        data_choice, None, None, own_setup=False
    )
    if authoritative:
        lo, hi = BOUNDS["global_canvas_width"]
        defaults["global_canvas_width"] = min(max(int(width), lo), hi)
        defaults["global_canvas_height"] = min(max(int(height), lo), hi)
    # Any session value: one ``float()`` cannot read is skipped below.
    canvas: Any = st.session_state.get("global_canvas_width")
    monitor_mm = st.session_state.get(
        "global_monitor_width_mm", SETUP_DEFAULTS["global_monitor_width_mm"]
    )
    try:
        defaults["global_display_dpi"] = round(
            float(canvas) / (float(monitor_mm) / 25.4), 2
        )
    except (TypeError, ValueError, ZeroDivisionError):
        pass  # no canvas yet — the DPI, if set at all, travels as it is
    defaults.update(compare_style_defaults())
    return defaults


def _same_setting(value: object, default: object) -> bool:
    """Whether a session value restates ``default`` (the link's elision test).

    Colours compare case-blind (the pickers hand back lowercase hex, the
    constants are upper-case), numbers numerically (an int canvas against a
    float, a tuple range against a list), everything else by equality."""
    if isinstance(value, bool) or isinstance(default, bool):
        return value is default
    if isinstance(value, str) and isinstance(default, str):
        return value.strip().lower() == default.strip().lower()
    if isinstance(value, (list, tuple)) and isinstance(default, (list, tuple)):
        return len(value) == len(default) and all(
            _same_setting(a, b) for a, b in zip(value, default, strict=True)
        )
    try:
        # A pair that is not two numbers raises, and compares by equality.
        return math.isclose(
            float(cast("SupportsFloat | str", value)),
            float(cast("SupportsFloat | str", default)),
            rel_tol=0.0,
            abs_tol=1e-9,
        )
    except (TypeError, ValueError):
        return value == default


def _render_share_link_widget(query: str) -> None:
    """Render the current share link with its **Copy link** button.

    A same-origin ``st.iframe`` embed (same trick as the tour — see
    ``tour.render_spotlight_tour``) composes the full URL from the *live* address:
    ``window.parent.location.origin + pathname`` + the query string built
    server-side. Doing the origin/path join client-side means the link is correct
    wherever the app is served (localhost, Streamlit Cloud, a reverse proxy)
    without the server having to know its own public URL. Copy uses the async
    Clipboard API with a ``document.execCommand`` fallback for insecure contexts.

    A link too long for its one-line box gets a **Show full link** button, which
    wraps it and grows the frame to fit. The choice is kept in the browser tab's
    ``sessionStorage``: every setting change redraws the frame with a new link.
    """
    payload = json.dumps(query)
    embed_html_iframe(
        f"""
        <div class="sps-share">
          <div class="sps-share-row">
            <textarea id="sps-share-url" rows="1" readonly spellcheck="false"
                      aria-label="Shareable link"></textarea>
            <button id="sps-share-expand" type="button" aria-expanded="false"
                    aria-controls="sps-share-url" hidden>Show full link</button>
            <button id="sps-share-action" type="button">Copy link</button>
          </div>
          <div id="sps-share-status" class="sps-share-status"></div>
        </div>
        <style>
          .sps-share {{
            font-family: "Source Sans Pro", system-ui, sans-serif;
            color-scheme: light dark; color: inherit;
          }}
          .sps-share-row {{ display: flex; gap: 0.4rem; align-items: flex-start; }}
          #sps-share-url {{
            box-sizing: border-box; flex: 1 1 auto; min-width: 0;
            padding: 0.45rem 0.6rem;
            border: 1px solid rgba(128, 128, 128, 0.5); border-radius: 8px;
            background: rgba(128, 128, 128, 0.08); color: inherit;
            font-size: 0.85rem; font-family: ui-monospace, monospace;
            line-height: 1.25rem; resize: none; white-space: pre; overflow: hidden;
          }}
          /* Open, the link takes the full width below the buttons, which stay
             where they were clicked. */
          .sps-share.expanded .sps-share-row {{
            flex-wrap: wrap; justify-content: flex-end;
          }}
          .sps-share.expanded #sps-share-url {{
            order: 1; flex-basis: 100%; white-space: pre-wrap; word-break: break-all;
            max-height: 20rem; overflow-y: auto;
          }}
          .sps-share-row button {{
            flex: 0 0 auto; padding: 0.45rem 0.9rem; cursor: pointer;
            border: 1px solid rgba(128, 128, 128, 0.35); border-radius: 8px;
            white-space: nowrap; background: transparent; color: inherit;
            font: inherit; font-size: 0.9rem; line-height: 1.25rem;
          }}
          .sps-share-row button[hidden] {{ display: none; }}
          .sps-share-row button:hover {{ border-color: currentColor; }}
          .sps-share-status {{
            min-height: 1.1rem; margin-top: 0.35rem; font-size: 0.8rem;
            color: #2e7d32; font-weight: 600;
          }}
        </style>
        <script>
        (function () {{
          const query = {payload};
          // The iframe is its own document, so `inherit` yields the browser's
          // default (dark) text on a dark Streamlit theme. Same-origin: copy the
          // host app's text colour and scheme. Streamlit applies its theme after
          // first paint (and on a live theme switch), so keep it in sync.
          function syncTheme() {{
            try {{
              const p = window.parent;
              const host = p.document.querySelector(".stApp") || p.document.body;
              const cs = p.getComputedStyle(host);
              const root = document.documentElement.style;
              if (root.color !== cs.color) root.color = cs.color;
              if (root.colorScheme !== cs.colorScheme) root.colorScheme = cs.colorScheme;
              // A frame whose scheme differs from its document's is painted
              // opaque: a band of another shade behind the box.
              const own = window.frameElement.style;
              if (own.colorScheme !== cs.colorScheme) own.colorScheme = cs.colorScheme;
            }} catch (e) {{ /* cross-origin: keep the media-query fallback */ }}
          }}
          syncTheme();
          setInterval(syncTheme, 400);
          const loc = window.parent.location;
          const base = loc.origin + loc.pathname;
          const url = query ? base + "?" + query : base;
          const input = document.getElementById("sps-share-url");
          const status = document.getElementById("sps-share-status");
          const btn = document.getElementById("sps-share-action");
          input.value = url;
          input.addEventListener("focus", function () {{ input.select(); }});
          const box = document.querySelector(".sps-share");
          const toggle = document.getElementById("sps-share-expand");
          const frame = window.frameElement;
          const KEY = "sps-share-expanded";
          let expanded = false;
          try {{ expanded = sessionStorage.getItem(KEY) === "1"; }} catch (e) {{}}
          // Measured on one line first: whether the link needs the button at
          // all depends on the width, which a resize changes.
          function fit() {{
            if (!box.clientWidth) return;  // a hidden tab has no width to fit
            box.classList.remove("expanded");
            input.style.height = "";
            // Hiding a focused button drops the keyboard's place: give it back.
            const focused = document.activeElement === toggle;
            toggle.hidden = true;
            const cut = input.scrollWidth > input.clientWidth;
            toggle.hidden = !cut;
            if (focused && cut) toggle.focus({{ preventScroll: true }});
            const open = expanded && cut;
            toggle.textContent = open ? "Show less" : "Show full link";
            toggle.setAttribute("aria-expanded", String(open));
            box.classList.toggle("expanded", open);
            if (open) {{
              const borders = input.offsetHeight - input.clientHeight;
              input.style.height = input.scrollHeight + borders + "px";
            }}
            if (!frame) return;
            // `styles` holds the closed height and lets the container follow.
            const margins = 2 * box.getBoundingClientRect().top;
            frame.style.height = open
              ? Math.ceil(box.offsetHeight + margins) + "px" : "";
          }}
          toggle.addEventListener("click", function () {{
            expanded = !expanded;
            try {{ sessionStorage.setItem(KEY, expanded ? "1" : "0"); }} catch (e) {{}}
            fit();
          }});
          let width = 0;
          new ResizeObserver(function () {{
            // Only a new width rewraps the link; fit() itself changes the height.
            if (box.clientWidth === width) return;
            width = box.clientWidth;
            fit();
          }}).observe(box);
          function flash(msg) {{
            status.textContent = msg;
            setTimeout(function () {{ status.textContent = ""; }}, 2500);
          }}
          async function copy() {{
            try {{
              await navigator.clipboard.writeText(url);
              flash("✓ Link copied to clipboard");
            }} catch (err) {{
              input.focus();
              input.select();
              try {{
                document.execCommand("copy");
                flash("✓ Link copied to clipboard");
              }} catch (err2) {{
                flash("Press ⌘/Ctrl-C to copy the selected link");
              }}
            }}
          }}
          btn.addEventListener("click", copy);
        }})();
        </script>
        """,
        # One control row plus the transient copy-status line; a taller frame
        # leaves a visibly empty block before the note below.
        height=76,
        alt="Shareable link with a copy button",
        # Its Copy button must be reachable from the keyboard.
        focusable=True,
    )


# -----------------------------------------------------------------------------
# The API / CLI code that reproduces the figure on screen
# -----------------------------------------------------------------------------
#: These controls choose the recipe's language and verbosity for this session.
SNIPPET_FLAVOR_KEY = "snippet_flavor"
SNIPPET_EXPLICIT_KEY = "snippet_explicit"
SNIPPET_PURPOSE_KEY = "snippet_purpose"

#: What the code does with the view on screen.
SNIPPET_FIGURE = "Recreate the figure"
SNIPPET_APP = "Open it in the app"

_SNIPPET_FLAVORS = (f"{ICONS['python']} Python", f"{ICONS['cli']} CLI")


def _with_stimulus_folder(source: SnippetSource) -> SnippetSource:
    """``source`` with the local folder the app matched its stimulus pages
    from: the snippet then loads them with `attach_stimulus_images`, which it
    writes when the figure draws a page through ``show_stimulus_image``."""
    from .data_source import active_stimulus_folder

    folder = active_stimulus_folder()
    if folder is None:
        return source
    image_root, image_pattern = folder
    return replace(
        source,
        options={
            **source.options,
            "image_root": image_root,
            "image_pattern": image_pattern,
        },
    )


def _matched_images(folder: str, tables: Iterable[pd.DataFrame]) -> bool:
    """Whether any row's stimulus image lies in ``folder``. A dataset can have
    images of its own elsewhere, which stand while the folder matches none."""
    root = Path(folder).expanduser().resolve()
    return any(
        Path(os.path.normpath(str(path))).is_relative_to(root)
        for table in tables
        if "image_path" in table
        for path in table["image_path"].dropna().unique()
    )


def bundle_source(data_choice: str, *tables: pd.DataFrame, keep: bool) -> SnippetSource:
    """How the export bundle's code loads the open dataset, whose Words and
    Fixations are ``tables``. Its image folder is named when it matched any of
    their rows, and with ``keep`` the columns kept at its import are too."""
    source = _snippet_source(data_choice)
    folder = _with_stimulus_folder(source)
    if folder is not source and _matched_images(folder.options["image_root"], tables):
        source = folder
    if not keep or source.kind != SOURCE_UPLOAD:
        return source
    kept = dict.fromkeys(source.options.get("keep_columns", ()))
    for table in tables:
        kept.update(dict.fromkeys(own_columns(table.columns)))
    return replace(source, options={**source.options, "keep_columns": list(kept)})


def _snippet_source(data_choice: str) -> SnippetSource:
    """Describe the loaded data the way a script would have to load it.

    Dispatches on the registry entry's **stable identifier** (its `short`), not
    the display label — the same rule `corpus_slug` follows for the share link,
    and for the same reason: the label is copy and can be reworded.

    A corpus root is a *local path*, which is why it is emitted only when the
    path box is the user's own (`local_filesystem_enabled`). On a shared
    deployment the location comes from the server's configuration and the user
    never sees it, so quoting it back in a copyable snippet would hand every
    visitor the server's layout. There the snippet carries a placeholder.
    """
    from scanpath_studio.ui.dataset_registry import dataset_display_name

    # The name the dataset picker shows, which the snippet's notes quote.
    shown = dataset_display_name(data_choice)
    if (named := _named_snippet_source(data_choice)) is not None:
        return named
    stored = (st.session_state.get("_datasets") or {}).get(data_choice)
    if data_choice in (AUTHOR_CHOICE, *MANUAL_SAMPLE_CHOICES) or (
        stored and stored.get("authoring")
    ):
        path = draft_filename(shown) if stored else "scanpath.json"
        return SnippetSource(
            kind=SOURCE_AUTHOR,
            label=shown,
            options={"path": path},
            note=f"Download the editable draft as `{path}` and run the snippet in the same folder.",
        )
    return _stored_snippet_source(stored, shown)


#: The built-in datasets a snippet loads by name, by their choice.
_BUILTIN_SNIPPET_SOURCES = {
    DEMO_CHOICE: SOURCE_DEMO,
    SYNTHETIC_CHOICE: SOURCE_SYNTHETIC,
}


def _named_snippet_source(data_choice: str) -> SnippetSource | None:
    """A dataset the package has a loader for, a built-in or a public one, or
    ``None`` for any other."""
    from scanpath_studio.ui.dataset_registry import dataset_display_name

    if (builtin := _BUILTIN_SNIPPET_SOURCES.get(data_choice)) is not None:
        return SnippetSource(kind=builtin, label=dataset_display_name(data_choice))
    return _corpus_snippet_source(data_choice)


def _corpus_root(key: str, placeholder: str, *, downloadable: bool = False) -> str:
    """A corpus folder as the snippet names it: the path box ``key``'s own
    folder where it is the user's, else where the Download folder puts it
    (``downloadable``) or ``placeholder``."""
    from scanpath_studio.ui.dataset_registry import (
        download_target,
        local_filesystem_enabled,
    )

    if not local_filesystem_enabled():
        return placeholder
    # Before its box renders, a downloadable corpus is where the
    # Download folder puts it — the folder the snippet's reader has it in.
    fallback = download_target(placeholder) if downloadable else placeholder
    return str(st.session_state.get(key) or fallback)


def _corpus_snippet_source(data_choice: str) -> SnippetSource | None:
    """A public corpus or the OneStop server bundle, or ``None`` for any
    other dataset."""
    corpus_label, _ = _selected_corpus(data_choice)
    label = corpus_label or data_choice
    if (found := find_dataset(label)) is not None:
        corpus, dataset = found
        return SnippetSource(
            kind=corpus.key,
            label=label,
            options={
                "root": _corpus_root(
                    f"{corpus.folder_prefix}_dir", corpus.folder, downloadable=True
                ),
                **dataset.options,
            },
        )
    if data_choice != ONESTOP_CHOICE:
        return None
    # The 🗄️ server bundle is the lab export by definition; it has no
    # variant picker of its own. It is also read through a *different*
    # loader from the public one — `data.load_onestop_server_bundle`,
    # which takes the per-pid shards or the CSV.zip exports under
    # `$ONESTOP_DATA_DIR`. `load_onestop` is the public API's nearest
    # twin but reads the regime/part report layout, so the difference is
    # stated rather than papered over: a snippet that silently pointed
    # the wrong loader at the right folder would fail on the user's
    # machine with nothing to explain it.
    return SnippetSource(
        kind=SOURCE_ONESTOP,
        label=data_choice,
        options={
            "root": _corpus_root("onestop_lacclab_dir", "data/OneStop"),
            "regime": "ordinary",
            "variant": "lacclab",
            "parts": ["Paragraph"],
        },
        note=(
            "The app read this from OneStop (local export) "
            "(`$ONESTOP_DATA_DIR`). The snippet uses the public `load_onestop` "
            "loader, which expects the report files for each regime and part "
            "in that folder. If your folder is laid out differently, point the "
            "snippet at your reports."
        ),
    )


def _stored_snippet_source(stored: object, shown: str) -> SnippetSource:
    """A dataset the user added (``stored``), named ``shown``: its own
    loader, or a placeholder when nothing is stored under the choice."""
    if isinstance(stored, dict):
        from scanpath_studio.dataio.column_names import stored_source_recipe

        return upload_source(
            shown,
            stored_source_recipe(stored),
            words=_has_rows(stored.get("words")),
            fixations=_has_rows(stored.get("fixations")),
            samples_only=_samples_only(stored),
        )
    return SnippetSource(
        kind=SOURCE_UNKNOWN,
        label=shown,
        note=UNKNOWN_SOURCE_NOTE,
    )


def second_dataset_load(data_choice: str, *, letter: str = "B") -> ReadingFiles:
    """How Share → Code loads scanpath B (C, D for ``letter``) when it comes
    from ``data_choice``: the `ReadingFiles` fields its dataset decides.

    For an uploaded dataset, ``schemas`` holds its column mappings exactly as
    A's would be written (``word_schema`` / ``fixation_schema`` /
    ``raw_gaze_schema``), ``derive`` the rules that make the columns they name
    from its file names (`replayed_derive`), and ``caveats`` what adding it did
    that loading its files does not repeat (`upload_caveats`). A built-in or
    public dataset has a ``loader`` instead, the one A's snippet would call. A
    session set gets one caveat: B's recipe loads two tables, and a session set
    is not two tables."""
    stored = (st.session_state.get("_datasets") or {}).get(data_choice)
    if not isinstance(stored, dict):
        source = _named_snippet_source(data_choice)
        if source is None:
            return ReadingFiles()
        return ReadingFiles(
            loader=source.kind,
            loader_options=source.options,
            caveats=(source.note,) if source.note else (),
        )
    from scanpath_studio.dataio.column_names import stored_source_recipe

    if is_multipleye_entry(stored):
        return ReadingFiles(
            caveats=(
                "This dataset was added as a MultiplEYE session set, which "
                "`load_scanpath_data` does not read. Load its Words and fixation "
                "tables yourself and pass them as "
                + (
                    "`words_b` / `fixations_b`."
                    if letter == "B"
                    else f"scanpath {letter}'s `words` / `fixations`."
                ),
            )
        )
    recipe = stored_source_recipe(stored)
    source = upload_source(data_choice, recipe, words=True, fixations=True)
    derive = tuple(source.options.get("derive") or ())
    return ReadingFiles(
        schemas={
            option: source.options[option]
            for option in ("word_schema", "fixation_schema", "raw_gaze_schema")
            if source.options.get(option)
        },
        derive=derive,
        caveats=tuple(upload_caveats(recipe, derive_replayed=bool(derive))),
    )


def _has_rows(frame: object) -> bool:
    return frame is not None and not getattr(frame, "empty", True)


def _samples_only(stored: dict[str, Any]) -> bool:
    """A stored dataset whose only table is raw gaze."""

    def empty(frame: object) -> bool:
        return frame is None or bool(getattr(frame, "empty", True))

    return (
        empty(stored.get("words"))
        and empty(stored.get("fixations"))
        and not empty(stored.get("raw_gaze"))
    )


def _snippet_save_kwargs() -> dict[str, Any]:
    """`save_figure`'s size keywords for the PNG the Export subtab writes."""
    from scanpath_studio.figures.export import png_save_kwargs

    ss = st.session_state
    return png_save_kwargs(
        ss.get(EXPORT_PARAMS["export_width"]),
        ss.get(EXPORT_PARAMS["export_width_unit"]) or "mm",
        ss.get(EXPORT_PARAMS["export_dpi"]),
    )


def _render_code_snippet_body(data_choice: str) -> None:
    """Render Share → Code: the code that rebuilds the figure on screen, or the
    code that opens the app on it.

    Which reading is on screen comes from `tabs._publish_snippet_state`, written
    on the run that drew the figure. Nothing is rendered when no scanpath has
    been drawn this session (the Corpus view can reach this panel).
    """
    state = st.session_state.get(SNIPPET_STATE_KEY)
    if not isinstance(state, ViewRequest):
        st.caption(
            f"Open a trial on the {ICONS['view_scanpath']} Scanpath View to see "
            "the code that rebuilds its figure."
        )
        return

    purpose = edit_model(
        st.segmented_control,
        "What the code does",
        options=(SNIPPET_FIGURE, SNIPPET_APP),
        default=SNIPPET_FIGURE,
        key=SNIPPET_PURPOSE_KEY,
        label_visibility="collapsed",
    )
    if purpose == SNIPPET_APP:
        _render_app_code(data_choice, state)
    else:
        _render_figure_code(data_choice, state)


def snippet_controls(explicit_help: str, *, view: str = "") -> tuple[bool, bool]:
    """The language and **Show every option**, which every panel of code shares:
    ``(python, explicit)``. ``view`` names a panel other than Share's, whose
    controls are drawn in the same run."""
    flavor_col, explicit_col = st.columns([2, 3], vertical_alignment="center")
    flavor = edit_model(
        flavor_col.segmented_control,
        "Code language",
        options=_SNIPPET_FLAVORS,
        default=_SNIPPET_FLAVORS[0],
        key=(SNIPPET_FLAVOR_KEY, view),
        label_visibility="collapsed",
    )
    explicit = edit_model(
        explicit_col.checkbox,
        "Show every option",
        key=(SNIPPET_EXPLICIT_KEY, view),
        help=explicit_help,
    )
    return flavor != _SNIPPET_FLAVORS[1], bool(explicit)


def _render_figure_code(data_choice: str, state: ViewRequest) -> None:
    """The code that rebuilds the figure without the app.

    It is written from ``state``, the plot's own input, not a second reading
    of the widgets."""
    st.markdown(
        "**Reproduce this figure in code.** Paste it into a notebook or a "
        "terminal to rebuild this plot without the app."
    )
    python, explicit = snippet_controls(
        "The compact code lists changes that apply to this view. "
        "Select this to include the other figure options at their current values."
    )
    output = DEFAULT_OUTPUT[state.mode.builder]
    save_kwargs = _snippet_save_kwargs() if output.endswith(".png") else None
    if state.mode.animates:
        from ..figures.animation_export import EXPORT_FRAME_CAP, VIDEO_FORMATS

        fmt = str(st.session_state.get("anim_export_format", "HTML")).lower()
        if fmt in VIDEO_FORMATS:
            output = f"scanpath.{fmt}"
            save_kwargs = {"scale": st.session_state.get("anim_export_scale", 1.0)}
            if state.replay_frames > EXPORT_FRAME_CAP and st.session_state.get(
                "anim_export_limit", True
            ):
                save_kwargs["frame_cap"] = EXPORT_FRAME_CAP
    if data_choice in MANUAL_SAMPLE_CHOICES:
        # The sample view uses one fixed reading ID. Its downloaded draft
        # keeps the participant and trial the user gave the active drawing.
        from .drawing_trials import BOOKS

        if book := st.session_state.get(BOOKS, {}).get(data_choice):
            trial = book.current
            state = replace(
                state, participant=trial.participant_id, trial=trial.trial_id
            )
    code = reproduction_code(
        _with_stimulus_folder(_snippet_source(data_choice)),
        state,
        explicit=explicit,
        output=output,
        save_kwargs=save_kwargs,
    )
    # Inspectable from AppTest without re-deriving it (same trick as
    # `_share_query_current` above).
    st.session_state["_snippet_code_current"] = code
    for note in code.caveats:
        st.caption(f"{ICONS['warning']} " + note)
    if not python:
        if code.cli_unsupported:
            st.caption(
                f"{ICONS['warning']} `render` has no flag for "
                + ", ".join(f"`{name}`" for name in code.cli_unsupported)
                + f". The {ICONS['python']} Python code includes "
                + ("them." if len(code.cli_unsupported) > 1 else "it.")
            )
        # The install line rides *in* the copied block (one 📋 copies both), so
        # pasting into a fresh shell works without hunting for the package name.
        st.code(
            f"{cite_comment(python=False)}\n{INSTALL_COMMAND}\n\n{code.cli}",
            language="bash",
        )
    else:
        st.code(
            f"{cite_comment(python=True)}\n# {INSTALL_COMMAND}\n{code.python}",
            language="python",
        )
    render_cite_button(st, key="share_code", what="the figure this code draws")
    st.caption(
        f"{ICONS['info']} For the code that exports many trials, open "
        "**Export** → **Export bundle** → **Code for this bundle**."
    )


def _app_code_name(data_choice: str) -> str | None:
    """The name `api.app_link` finds ``data_choice`` by, or ``None`` for a
    drawing that is not saved as a dataset, which has none.

    A built-in or public dataset goes by its own name, not one the user gave it
    here, so the code opens it on another computer too."""
    from scanpath_studio.ui.dataset_registry import (
        dataset_display_name,
        picker_name_for,
    )

    if data_choice in (st.session_state.get("_datasets") or {}):
        return dataset_display_name(data_choice)
    if data_choice == AUTHOR_CHOICE or data_choice in st.session_state.get(
        "_manual_scanpath_drafts", {}
    ):
        return None
    return picker_name_for(_selected_corpus(data_choice)[0] or data_choice)


def _app_code_options(*, explicit: bool) -> dict[str, Any]:
    """The figure settings as `api.app_link` keywords, read where the Share link
    reads them: those a fresh session would not have, or all of them."""
    from scanpath_studio.ui.dataset_setup import open_setup_values

    state = st.session_state
    options = everything = state_options(state)
    window = chosen_window(state, SINGLE_FIX_RANGE, "full_fix_range")
    if not explicit:
        fresh = fresh_settings(options.get("palette"))
        # The dataset may open in its own font and colors, so a setting is left
        # out only when it matches those too.
        own = open_setup_values()
        options = {
            name: value
            for name, value in options.items()
            if any(
                not _same_setting(setting, fresh.get(key))
                or (key in own and not _same_setting(setting, own[key]))
                for key, setting in options_state({name: value}).items()
            )
        }
        # On the command line these two switch their layer or crop on.
        for name, switch in (
            ("coordinate_grid_spacing", "show_coordinate_grid"),
            ("crop_margin", "fit_to_monitor"),
        ):
            if name in options:
                options[switch] = everything[switch]
    if window is not None:
        options["fixation_index_range"] = window
    for name in SELECTION_STATE_KEYS.keys() - included_selection(state).keys():
        options.pop(name, None)
    return options


def _app_code_page(*, explicit: bool) -> dict[str, object]:
    """The page around the figure, as `api.app_link` keywords: the trial
    summary's fields, and the Comparisons subtab's Match when that is the view
    shared (what `_link_notes` writes on the link)."""
    state = st.session_state
    page: dict[str, object] = {}
    fields = state.get(TRIAL_SUMMARY_FIELDS)
    if fields is not None and (
        explicit or list(fields) != state.get(TRIAL_SUMMARY_SEEDED, list(fields))
    ):
        page["trial_summary_fields"] = list(fields)
    if state.get(MATCH_SHARE_STATE_KEY):
        page["match"] = str(state[MATCH_SHARE_STATE_KEY])
        if state.get(MULTI_VIEW) == MULTI_VIEW_OVERLAY:
            page["match_view"] = "overlay"
        if columns := state.get(MULTI_N_COLS):
            page["match_columns"] = int(columns)
        shown = bool(state.get(MULTI_SHOW_SELECTED))
        if explicit or shown:
            page["match_selected"] = shown
    return page


#: What a Share link carries and the code that opens the app can't: how the
#: note names it, and the settings it stands for. `tests/test_app_link.py` holds
#: every link setting to be here, a keyword of the code, or page chrome.
APP_CODE_LEFT_OUT: dict[str, tuple[str, ...]] = {
    "the title": ("global_show_title", "global_title_pattern"),
    "the caption": ("global_show_caption", "global_caption_pattern"),
    "the font": (
        "global_font_family",
        "global_base_font_size",
        "global_use_stimulus_font_pt",
        "global_stimulus_font_pt",
    ),
    "the screen setup": (
        "global_canvas_width",
        "global_canvas_height",
        "global_monitor_width_mm",
        "global_viewing_distance_mm",
        "global_display_dpi",
    ),
    "the stimulus image's alignment": (
        "global_stimulus_image_offset_x",
        "global_stimulus_image_offset_y",
        "global_stimulus_image_scale",
    ),
    "the drift correction": ("global_drift_correction", "global_drift_connectors"),
    "the preprocessing": (
        "global_preproc_enabled",
        "global_preproc_blink_adjacent",
        "global_preproc_short_policy",
        "global_preproc_short_threshold_ms",
        "global_preproc_merge_distance_chars",
    ),
    "the fixation range kept across trials": (SINGLE_FIX_RANGE_ALL_TRIALS,),
    "the export size": tuple(EXPORT_PARAMS.values()),
}


def _app_code_left_out(data_choice: str, state: ViewRequest) -> list[str]:
    """The names of what this view has and the code leaves out."""
    ss = st.session_state
    defaults = {**fresh_settings(), **_link_defaults(data_choice)}

    def changed(what: str) -> bool:
        return any(
            key in ss and key in defaults and not _same_setting(ss[key], defaults[key])
            for key in APP_CODE_LEFT_OUT[what]
        )

    used = {
        "the title": bool(state.title),
        "the caption": bool(state.caption),
        "the font": bool(state.font_family and state.non_default_font)
        or state.base_font_size != 16,
        # A dataset the user added keeps its own setup, which opens with it.
        "the screen setup": data_choice not in (ss.get("_datasets") or {})
        and changed("the screen setup"),
        "the stimulus image's alignment": changed("the stimulus image's alignment"),
        "the drift correction": bool(state.drift_correction),
        "the preprocessing": preprocessing_enabled()
        and bool(ss.get("global_preproc_enabled")),
        "the fixation range kept across trials": bool(
            ss.get(SINGLE_FIX_RANGE_ALL_TRIALS)
        ),
        "the export size": bool(ss.get(EXPORT_PARAMS["export_width"])),
    }
    left_out = ["the compared scanpaths"] if state.mode.compares else []
    return left_out + [what for what in APP_CODE_LEFT_OUT if used[what]]


def _app_code_caveats(data_choice: str, name: str, state: ViewRequest) -> list[str]:
    """What the code that opens the app needs or leaves out."""
    notes = []
    if data_choice in (st.session_state.get("_datasets") or {}):
        notes.append(
            f"The code opens **{md_literal(name)}** by name, so the app it opens "
            "needs a dataset of that name in its list."
        )
    if left_out := _app_code_left_out(data_choice, state):
        *others, last = left_out
        listed = f"{', '.join(others)} and {last}" if others else last
        notes.append(
            f"The code leaves out {listed}. To open the view with "
            "everything, share it as a **Link**."
        )
    return notes


def _render_app_code(data_choice: str, state: ViewRequest) -> None:
    """The code that opens the app on this reading with these settings."""
    st.markdown(
        "**Open this view from code.** Run it in a notebook, a script or a "
        "terminal to open Scanpath Studio on this trial with your visualization "
        "settings."
    )
    name = _app_code_name(data_choice)
    if name is None:
        st.caption("Save this drawing as a dataset to open it from code.")
        return
    python, explicit = snippet_controls(
        "The compact code lists the settings you changed. The app keeps its last "
        "value for any other. Select this to set the others too."
    )
    code = app_code(
        name,
        replace(
            state,
            # As the link: a replay that is asked for, also while the still
            # figure stands in for it.
            mode=Mode.from_flags(
                animate=bool(st.session_state.get(SINGLE_ANIMATE)),
                compare=state.mode.compares,
            ),
            settings=_app_code_options(explicit=explicit),
        ),
        _app_code_page(explicit=explicit),
    )
    st.session_state["_app_code_current"] = code
    for note in _app_code_caveats(data_choice, name, state):
        st.caption(f"{ICONS['warning']} " + note)
    if python:
        st.code(f"# {INSTALL_COMMAND}\n{code.python}", language="python")
    else:
        if code.cli_unsupported:
            st.caption(
                f"{ICONS['warning']} `open` has no flag for the current value of "
                + ", ".join(f"`{name}`" for name in code.cli_unsupported)
                + f". The {ICONS['python']} Python code sets "
                + ("them." if len(code.cli_unsupported) > 1 else "it.")
            )
        st.caption("The command starts the app if it isn't running.")
        st.code(f"{INSTALL_COMMAND}\n\n{code.cli}", language="bash")


#: The Share subtab's three ways to pass a figure on, as the options of
#: one switch. A segmented control rather than a nested ``st.tabs``: the app
#: keeps one tab bar per page, and only the chosen part is drawn.
SHARE_LINK = "Link"
SHARE_CODE = "Code"
SHARE_FILE = "Settings file"
SHARE_SECTIONS = (SHARE_LINK, SHARE_CODE, SHARE_FILE)
SHARE_SECTION_KEY = "share_section"


def render_share_body(
    data_choice: str,
    settings_file: Callable[[], None] | None = None,
    *,
    visible: bool = True,
) -> None:
    """Render the **Share** subtab: **Link · Code · Settings file**, one at a time.

    - **Link** — a deep link to the current view (data source + trial +
      visualization settings). Streamlit reruns after every relevant control
      change, so the query handed to the embedded **Refresh & Copy** button
      already reflects the current view when the user clicks it.
    - **Code** — the API / CLI snippet that reproduces the figure, or the one
      that opens the app on it.
    - **Settings file** — the settings to read, download or restore, drawn by
      ``settings_file``: a zero-argument callable from ``app.main``, which holds
      the resolved figure settings it writes. ``None`` where there is no figure
      to describe, and the option says so rather than vanishing. It runs only
      while the subtab is ``visible``: building the file re-reads every figure
      setting and slices the trial's raw gaze, which a subtab nobody is looking
      at should not pay for on every rerun.
    """
    choice = (
        edit_model(
            st.segmented_control,
            "Share as",
            options=SHARE_SECTIONS,
            format_func={
                SHARE_LINK: "Link · open this view",
                SHARE_CODE: "Code · recreate or open it",
                SHARE_FILE: "Settings file · restore settings",
            }.__getitem__,
            default=SHARE_LINK,
            key=SHARE_SECTION_KEY,
            label_visibility="collapsed",
        )
        or SHARE_LINK
    )
    stored = st.session_state.get("_datasets", {}).get(data_choice, {})
    if (
        visible
        and data_choice not in SHAREABLE_SOURCES
        and not _selected_corpus(data_choice)[0]
        and not stored.get("authoring")
        and data_choice not in (AUTHOR_CHOICE, *MANUAL_SAMPLE_CHOICES)
    ):
        st.caption(
            {
                SHARE_LINK: "The recipient needs this dataset to open the view. For a first import, send the original files and the dataset setup from Edit dataset.",
                SHARE_CODE: "Send the input files with the code so the recipient can recreate this reading.",
                SHARE_FILE: "Send the original data with the settings file. The recipient opens the dataset first, then restores the settings.",
            }[choice]
        )
    if visible and choice in (SHARE_LINK, SHARE_CODE):
        _render_draft_download(data_choice, stored)
    if visible:
        render_include_selection()
    if choice == SHARE_CODE:
        _render_code_snippet_body(data_choice)
        return
    if choice == SHARE_FILE:
        if not visible:
            return
        if settings_file is None:
            st.caption("Open a trial to save or restore its figure settings.")
        else:
            settings_file()
        return
    _render_share_link(data_choice, visible=visible)


def _render_draft_download(data_choice: str, stored: Mapping[str, Any]) -> None:
    """A drawn scanpath's editable draft (``stored``'s, a session draft's or
    a sample's), to send beside the link or the code."""
    payload = stored.get("authoring")
    if data_choice in (AUTHOR_CHOICE, *MANUAL_SAMPLE_CHOICES):
        from ..figures.authored_trials import trials_json
        from .drawing_trials import BOOKS

        book = st.session_state.get(BOOKS, {}).get(data_choice)
        draft = st.session_state.get("_manual_scanpath_drafts", {}).get(data_choice)
        if draft is None and data_choice in MANUAL_SAMPLE_CHOICES:
            draft = sample_draft(data_choice)
        if book is not None:
            payload = trials_json(book.trials)
        elif draft is not None:
            text, layout, events = draft
            payload = authoring_json(text, events, layout=layout)
    if not payload:
        return
    from .dataset_registry import dataset_display_name

    st.download_button(
        "Download editable draft",
        data=payload,
        file_name=draft_filename(dataset_display_name(data_choice))
        if stored
        else "scanpath.json",
        mime="application/json",
        key="share_authored_draft",
        on_click="ignore",
    )


def _render_share_link(data_choice: str, *, visible: bool) -> None:
    """Share → Link: the Prepare figure switch, the link's caveats and its
    copy widget. A closed subtab builds the link without drawing it."""
    st.markdown(
        "**Share this view.** The link reopens Scanpath Studio on the current "
        "trial with your visualization settings."
    )
    if visible:
        edit_model(
            st.checkbox,
            "Open Prepare figure for export with this link",
            key="share_prepare_figure",
        )
    query, caveats = share_link_query(data_choice, with_digest=visible)
    # Keep the rendered value inspectable in AppTest without duplicating the
    # browser-only URL composition logic.
    st.session_state["_share_query_current"] = (query, caveats)
    if not visible:
        # The browser shows a closed tab's last content the moment it is
        # clicked, before the rerun: a link drawn now, without its digest,
        # could be copied in that moment.
        return
    for note in caveats:
        st.caption(f"{ICONS['warning']} " + note)
    _render_share_link_widget(query)
    st.caption(
        "If the recipient runs Scanpath Studio at a different address or port, "
        "replace the start of the URL before opening it."
    )


# -----------------------------------------------------------------------------
# View navigation
# -----------------------------------------------------------------------------
# These *request* a view by writing `main_nav`; `menu.render_nav` reconciles the
# router to it on the next run. They are used as `on_click` callbacks, where
# Streamlit forbids `st.switch_page` — hence the request-then-reconcile split
# rather than navigating directly (`menu.switch_to_view` is the direct form, for
# top-level script code).
def go_scanpath() -> None:
    st.session_state["main_nav"] = VIEW_SCANPATH


def go_data() -> None:
    st.session_state[DATA_WORKSPACE_REQUEST] = DATA_CURRENT
    st.session_state["main_nav"] = VIEW_DATA
