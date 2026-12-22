"""The datasets a scanpath can open, their loaders, and comparison readiness.

The main view can configure locations, download a corpus or edit a mapping.
Compare reads the same dataset without drawing controls or starting a download.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping, MutableMapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NamedTuple, cast

import pandas as pd
import streamlit as st

from . import progress, sample_store
from .column_names import ColumnNames
from .constants import (
    AUTHOR_CHOICE,
    DATASET_STIMULUS_IMAGES_KEY,
    DEMO_CHOICE,
    EXAMPLE_CHOICE,
    MANUAL_SAMPLE_CHOICES,
    ONESTOP_CHOICE,
    PUBLIC_DATASETS_CHOICE,
    SYNTHETIC_CHOICE,
    UPLOAD_CHOICE,
    onestop_regime_for_choice,
)
from .data import (
    adopt_source,
    assign_derived,
    empty_fixations_frame,
    empty_words_frame,
    forget_frame_cache,
    frame_cache,
    frame_fingerprint,
    load_example_data,
    load_onestop_server_bundle,
    load_sample_data,
    match_stimulus_images,
    normalized_example_raw_gaze,
    normalized_sample_raw_gaze,
    stamp_source,
    stimulus_image_source,
)
from .experimental_setup import Provenance, SetupSnapshot
from .session_keys import (
    COMPARE_EXTRA_SLOTS,
    COMPARE_IDENTITY_STATE_KEY,
    COMPARE_SOURCE_STATE_KEY,
    SAME_DATASET,
    compare_extra_key,
)

Frames = tuple[pd.DataFrame, pd.DataFrame]


@dataclass(frozen=True)
class Demo:
    def load(self) -> Frames:
        return load_sample_data()


@dataclass(frozen=True)
class Example:
    """The generated example study (`example_study`)."""

    def load(self) -> Frames:
        """Its tables, or empty ones and the missing-installation message in
        the page."""
        try:
            return load_example_data()
        except FileNotFoundError as exc:
            st.error(str(exc))
            return pd.DataFrame(), pd.DataFrame()


@dataclass(frozen=True)
class Synthetic:
    def load(self) -> Frames:
        from .synthetic import load_synthetic_data

        return load_synthetic_data()


@dataclass(frozen=True)
class Public:
    label: str

    def location(self) -> str:
        from .dataset_registry import public_dataset_registry

        folder = (public_dataset_registry().get(self.label) or {}).get("folder")
        return cast("str", folder()) if folder else ""

    def load(self, root: str) -> Frames:
        """Read the corpus without rendering or downloading."""
        from . import datasets

        if regime := onestop_regime_for_choice(self.label):
            return datasets.onestop_raw_frames(
                root,
                regime=regime,
                parts=datasets.onestop_regime_parts(regime),
                variant="public",
            )
        return datasets.potec_raw_frames(root)


def _own_views(words: pd.DataFrame, fixations: pd.DataFrame) -> Frames:
    """A caller's own frames over the shared tables' buffers.

    Copy-on-write keeps a write to either out of the shared table, and each
    carries its own `stamp_source` label for `adopt_source` to take off."""
    return words.copy(deep=False), fixations.copy(deep=False)


@st.cache_resource(show_spinner=False)
def _shared_public_frames(source: Public, root: str) -> Frames:
    """The one raw copy of a public corpus, private to `editable_public_frames`.

    A resource, not `st.cache_data`: that unpickles the whole corpus on every
    rerun, and its entry can be larger than ``server.maxCacheDataSize``, where
    the next cached value evicts it and the next rerun reads the files again.
    It has no entry limit: the built-in datasets are few, and an evicted one
    that a session still shows would be read again on every rerun."""
    return stamp_source(source.load(root))


def editable_public_frames(source: Public, root: str) -> Frames:
    """Raw tables for the main view's mapping editor. Compare caches its normalized tables."""
    return _own_views(*_shared_public_frames(source, root))


@dataclass(frozen=True)
class ServerBundle:
    def load(self, participant: str | None) -> Frames:
        return load_onestop_server_bundle(participant=participant)


@dataclass(frozen=True)
class ManualSample:
    name: str

    def load(self) -> Frames:
        from .dataset_setup import manual_sample_frames

        return manual_sample_frames(self.name)


@dataclass(frozen=True)
class Authored:
    """Open the manual editor in the application shell."""


@dataclass(frozen=True)
class Upload:
    """Open the add-dataset wizard in the application shell."""


@dataclass(frozen=True)
class Stored:
    name: str

    def load(self) -> dict[str, Any]:
        """The saved tables of this dataset."""
        return st.session_state["_datasets"][self.name]


def stored_filter_fields(entry: Mapping[str, Any]) -> tuple[str, ...] | None:
    """None requests automatic choices. An empty list selects no conditions.

    Older uploads without the field have always offered no conditions.
    """
    fields = cast("list[str] | tuple[str, ...] | None", entry.get("filter_fields", ()))
    return None if fields is None else tuple(fields)


DataSource = (
    Demo
    | Example
    | Synthetic
    | Public
    | Stored
    | Authored
    | ManualSample
    | ServerBundle
    | Upload
)


_BUILTINS: dict[str, DataSource] = {
    DEMO_CHOICE: Demo(),
    EXAMPLE_CHOICE: Example(),
    SYNTHETIC_CHOICE: Synthetic(),
    ONESTOP_CHOICE: ServerBundle(),
}


def source_for(token: str, *, authoring: bool = False) -> DataSource | None:
    """Resolve a picker's wire token, including the legacy public-corpus category."""
    if authoring or token == AUTHOR_CHOICE:
        return Authored()
    if token == UPLOAD_CHOICE:
        return Upload()
    if token in MANUAL_SAMPLE_CHOICES:
        return ManualSample(token)
    if token in (st.session_state.get("_datasets") or {}):
        return Stored(token)
    if token in _BUILTINS:
        return _BUILTINS[token]
    from .dataset_registry import public_dataset_registry

    registry = public_dataset_registry()
    if token == PUBLIC_DATASETS_CHOICE:
        choice = st.session_state.get("public_dataset_choice")
        token = (
            choice
            if isinstance(choice, str) and choice in registry
            else next(iter(registry), "")
        )
    return Public(token) if token in registry else None


def displayed_source(requested: str, session: Mapping[Any, Any]) -> str:
    """The source of the rows on screen after the loader has run.

    Keep the requested choice for locating or downloading a missing corpus.
    Its placeholder, including the controls and outputs for those rows,
    belongs to the sample data.
    """
    return DEMO_CHOICE if sample_data_stands_in(session) else requested


def sample_data_stands_in(session: Mapping[Any, Any]) -> bool:
    """Whether the rows on screen are the sample data's, shown in place of a
    selected corpus that isn't here."""
    from .dataset_registry import PLACEHOLDER_SHOWN_KEY

    return bool(session.get(PLACEHOLDER_SHOWN_KEY))


def current_dataset_token(session: Mapping[Any, Any] | None = None) -> str | None:
    """Concrete owner of the rows, including legacy public-picker choices."""
    state = st.session_state if session is None else session
    requested = state.get("data_source_choice")
    if requested == PUBLIC_DATASETS_CHOICE:
        requested = state.get("public_dataset_choice")
    return displayed_source(str(requested or ""), state) or None


class ImageTarget(NamedTuple):
    """The dataset and single reading screen a temporary upload replaces."""

    dataset: str
    page: tuple[str, str, str | None]


def image_target() -> ImageTarget | None:
    """Capture the screen the uploader is drawn for, before a later navigation."""
    from .dataset_identity import dataset_share_id
    from .plots import stimulus_page_key

    ss = st.session_state
    dataset = current_dataset_token()
    reading = ss.get("_share_selection")
    if not dataset or not reading:
        return None
    return ImageTarget(
        dataset_share_id(ss, dataset) or dataset, stimulus_page_key(reading)
    )


def uploaded_stimulus() -> tuple[ImageTarget, str] | None:
    """The current dataset's temporary page, including when viewing a sibling."""
    cached = st.session_state.get("_stimulus_image_upload_cache") or {}
    target = cached.get("target")
    if not isinstance(target, ImageTarget):
        return None
    active = image_target()
    if active is None or active.dataset != target.dataset:
        return None
    return target, str(cached["uri"])


def current_dataset_name() -> str:
    """The name the dataset picker shows for the source now loaded.

    Returns ``""`` rather than a placeholder when there is no session (headless
    render, import time): ``{dataset_name}`` then renders empty, which is the
    same thing an unnamed CLI render produces, instead of inventing a label
    that would disagree with the app.
    """
    try:
        from .dataset_registry import dataset_display_name

        token = current_dataset_token()
        return dataset_display_name(token) if token else ""
    except Exception:  # no ScriptRunContext — headless import, tests, docs
        return ""


#: The picker's "stay in this dataset" entry — B out of A's own pool, the
#: default.
THIS_DATASET = SAME_DATASET

#: Session key holding the picked secondary source name. Re-exported from
#: `session_keys` rather than spelled again: it is a deep-link-seeded key, and
#: two literals for one wire-format name is exactly the drift `session_keys.py`
#: exists to prevent.
COMPARE_SOURCE_KEY = COMPARE_SOURCE_STATE_KEY

#: The comparison dataset the last run resolved, so a switch can be told from a
#: re-render. Not a widget key — the picker's own key is the user's *pick*, and
#: this is what was actually loaded and filtered against.
COMPARE_SOURCE_RESOLVED_KEY = "_compare_source_resolved"


def compare_extra_resolved_key(slot: int) -> str:
    """The dataset scanpath C's or D's last run filtered against, as
    `COMPARE_SOURCE_RESOLVED_KEY` is B's."""
    return f"_compare{slot}_source_resolved"


def forget_compare_dataset(session: MutableMapping[Any, Any], token: str) -> None:
    """Let go of ``token`` as scanpath B's dataset once it is removed: the pick,
    what the last run resolved, B's remembered reading, and B's entry in the
    share selection; and the same of C and D (their pick, reading and screen,
    and what their last runs resolved). Until the Compare row draws again
    they would name a dataset that is gone, and a dataset that later takes
    the name would open as B, C or D on the old reading."""
    if session.get(COMPARE_SOURCE_KEY) == token:
        session.pop(COMPARE_SOURCE_KEY, None)
        session.pop(COMPARE_IDENTITY_STATE_KEY, None)
    if session.get(COMPARE_SOURCE_RESOLVED_KEY) == token:
        session.pop(COMPARE_SOURCE_RESOLVED_KEY, None)
    for slot in COMPARE_EXTRA_SLOTS:
        if session.get(compare_extra_key(slot, "dataset")) == token:
            for part in ("dataset", "trial", "screen_id"):
                session.pop(compare_extra_key(slot, part), None)
        if session.get(compare_extra_resolved_key(slot)) == token:
            session.pop(compare_extra_resolved_key(slot), None)
    selection = session.get("_share_selection") or {}
    if (selection.get("compare") or {}).get("source") == token:
        session["_share_selection"] = {
            k: v for k, v in selection.items() if k != "compare"
        }


#: Label substrings that route a registry entry to its loader. The locations
#: come from the `<key_prefix>_dir` session keys `dataset_registry._dataset_dir_input` writes,
#: plus the default each loader passes it. Read-only here: this module never
#: writes a location, it only reports whether one is usable.
_POTEC_LABEL_HINT = "PoTeC"


@dataclass(frozen=True, eq=False)
class SecondaryDataset:
    """One loaded comparison source: normalized frames plus what they were shown on.

    ``eq=False`` because the frames make dataclass equality ambiguous (pandas
    raises on a truth-valued comparison), and nothing compares these.
    """

    name: str
    words: pd.DataFrame
    fixations: pd.DataFrame
    combos: pd.DataFrame
    setup: SetupSnapshot
    composite_trial_columns: tuple[str, ...] = field(default=())
    #: The source's normalized raw gaze, when it carries any — an upload's, the
    #: bundled demo's or the example study's. The public corpora ship none.
    raw_gaze: pd.DataFrame | None = None
    #: B's column-name map per table — a stored upload's own, or the one its
    #: corpus' loader (or the demo's auto-detected schema) gives; empty when the
    #: source has none.
    column_names: Mapping[str, ColumnNames] = field(default_factory=dict)
    #: None selects the built-in defaults. An empty tuple offers no conditions.
    filter_fields: tuple[str, ...] | None = None
    filter_conflicts: dict[str, Any] = field(default_factory=dict)


def public_dataset_readiness(label: str, *, refresh: bool = False) -> tuple[bool, str]:
    """Whether a public corpus can be loaded *silently*, and why not if it can't.

    Uses the existing readiness helpers — `datasets.potec_present` /
    `onestop_present` — so a corpus is never offered as B unless the very same
    check the main source picker runs says its files are there. A download is
    deliberately never triggered from here.

    Cached on the resolved location + source options: this runs for *every*
    registry entry on every rerun that Compare is on. Location changes bust the
    key. Opening a new link rechecks the files, which may have been added or
    removed since the picker last listed them, and so does a download, a
    deleted download or a visit to the Dataset library
    (`forget_public_readiness`).
    """
    args = (label, Public(label).location(), _short_name(label))
    if refresh:
        _public_ready_cached.clear(*args)
    return _public_ready_cached(*args)


def forget_public_readiness() -> None:
    """Check every corpus' files again the next time its readiness is asked.

    The answers are process-wide, so this asks again for every session: files
    one session downloaded or deleted are other sessions' files too.
    """
    _public_ready_cached.clear()


def _short_name(label: str) -> str:
    """What to call this corpus in a disabled entry's hint.

    The registry's own ``short`` name, not the label's prefix: two entries can
    share one prefix — the four OneStop datasets all split to ``"OneStop"`` —
    so a prefix-derived hint would tell the user to go and open one of several
    entries it couldn't tell apart.
    """
    from scanpath_studio import dataset_registry

    spec = dataset_registry.public_dataset_registry().get(label) or {}
    return str(spec.get("short") or "").strip() or label.split(" — ")[0]


@st.cache_data(show_spinner=False)
def _public_ready_cached(label: str, root: str, short: str) -> tuple[bool, str]:
    from scanpath_studio import datasets

    if not root:
        return False, (
            f"{short} has no data folder yet. Open it as the main dataset once first."
        )
    hint = f"Open {short} as the main dataset once to download or locate it."
    try:
        if regime := onestop_regime_for_choice(label):
            present = datasets.onestop_present(
                root,
                regime=regime,
                parts=datasets.onestop_regime_parts(regime),
                variant="public",
            )
        elif _POTEC_LABEL_HINT in label:
            present = datasets.potec_present(root)
        else:
            return False, f"{short} can't be used as a comparison dataset."
    except (OSError, ValueError, KeyError):
        # `KeyError` too: no one probe may take the whole app down through the
        # compare-B enumeration, which runs over *every* registry entry on every
        # rerun Compare is on.
        present = False
    return (True, "") if present else (False, hint)


def secondary_dataset_options(
    *, exclude: str | None = None
) -> list[tuple[str, bool, str]]:
    """Every source compare mode could draw B from: ``(name, ready, why_not)``.

    Stored uploads, the example study and the synthetic trial are always
    ready — they are in memory or in the package. The sample data is ready once
    it is on this computer (`sample_store.sample_folder`); until then the
    picker offers its download beside ``why_not``. Public corpora are always
    listed but ready only when their files are already where the main picker
    last looked, with ``why_not`` for one that isn't: a settings file naming it
    says why its B can't be drawn, and Compare's menu offers it only while it
    is picked (`tabs._compare_source_choices`), labelled as needing setup.

    The ``$ONESTOP_DATA_DIR`` **server bundle is deliberately not offered.**
    `data.load_onestop_server_bundle` is sub-second only when it is given a
    participant to load a per-pid shard for; without one it falls back to the
    full CSV exports — its own docstring says ~3 min and ~60 GB for the L2
    cohort. The picker has no participant to give at the moment it builds its
    options, so offering the bundle would mean blocking the whole app for
    minutes, and possibly OOM-ing the server, to draw one comparison trial. The
    same corpus is reachable as the public *OneStop* entries below.

    ``exclude`` drops one name (the active source — comparing a dataset with
    itself is what `THIS_DATASET` already means).
    """
    from scanpath_studio import dataset_registry

    options: list[tuple[str, bool, str]] = [
        (name, True, "") for name in sorted(st.session_state.get("_datasets") or {})
    ]
    # The built-ins in Select dataset's order.
    options.append((EXAMPLE_CHOICE, True, ""))
    options.append(_demo_readiness())
    options.append((SYNTHETIC_CHOICE, True, ""))
    if dataset_registry.public_datasets_enabled():
        options.extend(
            (label, *public_dataset_readiness(label))
            for label in dataset_registry.public_dataset_registry()
        )
    return [option for option in options if option[0] != exclude]


def _demo_readiness() -> tuple[str, bool, str]:
    """The sample data as a comparison source: ready once it is here. Until
    then the picker offers its download beside this reason
    (`app.sample_data_download_button`)."""
    if sample_store.sample_folder() is not None:
        return DEMO_CHOICE, True, ""
    return DEMO_CHOICE, False, "The sample data isn't downloaded yet."


def _comparison_frames(
    source: Demo | Example | Synthetic | Public, root: str = ""
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    """A comparison's normalized tables and their column names."""
    words, fixations, payloads = _shared_comparison_frames(source, root)
    return *_own_views(words, fixations), copy.deepcopy(payloads)


@st.cache_resource(show_spinner=False)
def _shared_comparison_frames(
    source: Demo | Example | Synthetic | Public, root: str
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    """Normalize a comparison's tables once per source and location, private to
    `_comparison_frames`. A resource for `_shared_public_frames`' reason."""
    from . import api, datasets

    progress.report()
    if isinstance(source, Public):
        words, fixations = source.load(root)
        if not onestop_regime_for_choice(source.label):
            loaded = datasets.normalize_potec(words, fixations, names="canonical")
        else:
            loaded = api.load_scanpath_data(words, fixations, names="canonical")
    else:
        # The example study's own loader raises, where `Example.load` would
        # draw its message here, in a cached function.
        tables = load_example_data() if isinstance(source, Example) else source.load()
        loaded = api.load_scanpath_data(*tables, names="canonical")
    words, fixations = stamp_source((loaded.words, loaded.fixations))
    return (
        words,
        fixations,
        {table: names.to_payload() for table, names in loaded.column_names.items()},
    )


def clear_shared_frames() -> None:
    """Drop the corpora kept for the main view and Compare."""
    _shared_public_frames.clear()
    _shared_comparison_frames.clear()


def snapshot_for(
    name: str, words: pd.DataFrame, fixations: pd.DataFrame
) -> SetupSnapshot:
    """One named source's own screen — never the live ``global_*`` keys.

    A stored upload carries the snapshot its wizard captured. Anything else goes
    through the one source→monitor table (`dataset_setup.resolve_source_monitor`): a corpus
    that declares a presentation monitor reports ``MEASURED``, and a corpus whose
    canvas is inferred from data extents reports ``ESTIMATED``. Monitor width,
    viewing distance and typography stay at their defaults, marked ``ASSUMED`` —
    no registry entry records them, and B's panel does not use them.

    **Name-driven, not B-specific.** The `global_*` keys describe
    whichever dataset is *active*, so resolving B through here and A through
    `dataset_setup.active_setup_snapshot` would report different provenance for the same
    corpus depending on which side of a comparison it landed on — and
    `experimental_setup.setups_comparable` gates on provenance, so that
    asymmetry would make the overlay legal one way round and illegal the other.
    Both sides go through this function.
    """
    from scanpath_studio import dataset_setup

    stored = (st.session_state.get("_datasets") or {}).get(name)
    if isinstance(stored, dict) and isinstance(stored.get("setup"), dict):
        return SetupSnapshot.from_dict(stored["setup"], fallback=SetupSnapshot())
    # A built-in or public dataset whose setup the user saved is that setup.
    if (override := dataset_setup.dataset_setup_override(name)) is not None:
        return override
    width, height, authoritative = dataset_setup.resolve_source_monitor(
        name, words, fixations
    )
    return SetupSnapshot(
        canvas_width=int(width),
        canvas_height=int(height),
        screen_provenance=(
            Provenance.MEASURED if authoritative else Provenance.ESTIMATED
        ),
        geometry_provenance=Provenance.ASSUMED,
        text_provenance=Provenance.ASSUMED,
    )


def _builtin_comparison_frames(
    source: Demo | Example | Synthetic | Public,
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]] | None:
    """A built-in's or a public corpus' tables as Compare reads them, or
    ``None`` when they cannot be read here: a corpus or the sample data not
    downloaded yet, or a built-in missing from this installation, which says
    so in the page."""
    root = ""
    if isinstance(source, Public):
        if not public_dataset_readiness(source.label)[0]:
            return None
        root = source.location()
    elif isinstance(source, Demo) and sample_store.sample_folder() is None:
        return None
    try:
        words, fixations, payloads = _comparison_frames(source, root)
    except FileNotFoundError as exc:
        # The tables are read in a cached function, so it raises and this draws.
        st.error(str(exc))
        return None
    adopt_source(words, fixations)
    return words, fixations, payloads


def load_secondary_dataset(name: str | None) -> SecondaryDataset | None:
    """Load one comparison source by name, or ``None`` when there is nothing to load.

    ``None`` / `THIS_DATASET` / an unready name all return ``None`` — the caller
    then draws B out of A's own pool.
    """
    from scanpath_studio.trial_picker import build_combo_options_for, combo_source

    if not name or name == THIS_DATASET:
        return None
    source = source_for(name)
    raw_gaze = None
    composite = ()
    filter_fields = None
    if isinstance(source, Stored):
        entry = source.load()
        words, fixations = entry["words"], entry["fixations"]
        composite = tuple(entry.get("composite_trial_columns") or ())
        filter_fields = stored_filter_fields(entry)
        raw_gaze = entry.get("raw_gaze")
        payloads = entry.get("column_names") or {}
    elif isinstance(source, (Demo, Example, Synthetic, Public)):
        if (frames := _builtin_comparison_frames(source)) is None:
            return None
        words, fixations, payloads = frames
    else:
        return None
    column_names = {
        table: ColumnNames.from_payload(payload) for table, payload in payloads.items()
    }
    if isinstance(source, (Demo, Example)):
        raw_gaze, schema, names = (
            normalized_sample_raw_gaze()
            if isinstance(source, Demo)
            else normalized_example_raw_gaze()
        )
        if schema and names is not None:
            column_names["raw_gaze"] = names
    has_fixations = fixations is not None and not fixations.empty
    raw_gaze = raw_gaze if raw_gaze is not None and not raw_gaze.empty else None
    # Any one table is a source: a reading B has no fixations for is listed
    # and drawn without that layer, as A's are.
    if not has_fixations and (words is None or words.empty) and raw_gaze is None:
        return None
    images = with_dataset_stimulus_images(
        name, words, fixations, slot="cmp_stimulus_images"
    )
    words, fixations = images.words, images.fixations
    words = empty_words_frame() if words is None else words
    fixations = empty_fixations_frame() if fixations is None else fixations
    # Every reading any of B's tables has (`data.trial_pool`'s rule).
    combos, _, _ = build_combo_options_for(
        combo_source(fixations, words, raw_gaze, composite_cols=composite), composite
    )
    return SecondaryDataset(
        name=name,
        words=words,
        fixations=fixations,
        combos=combos,
        setup=snapshot_for(
            name, words, fixations if has_fixations or raw_gaze is None else raw_gaze
        ),
        composite_trial_columns=composite,
        filter_fields=filter_fields,
        raw_gaze=raw_gaze,
        column_names=column_names,
    )


def corpus_dataset_frames(
    name: str,
) -> tuple[pd.DataFrame, pd.DataFrame, Mapping[str, Any] | None] | None:
    """One dataset's normalized Words and Fixations, for Corpus Analysis to
    group beside the open one, with its stored entry when it is one of the
    user's datasets (a recipe records the mapping it was imported with).

    ``None`` when ``name`` is no dataset this session can read without a
    download: a public corpus or the sample data not on this computer yet,
    or a dataset with no Words table, which has no reading measures to
    compare. A built-in's tables are read once per location
    (`frame_cache`), since `_comparison_frames` hands every call new frames.
    """
    source = source_for(name)
    entry: Mapping[str, Any] | None = None
    if isinstance(source, Stored):
        entry = source.load()
        words, fixations = entry.get("words"), entry.get("fixations")
    elif isinstance(source, (Demo, Example, Synthetic, Public)):
        location = source.location() if isinstance(source, Public) else ""
        frames = frame_cache(
            "corpus_compared_source",
            (name, location),
            lambda: _builtin_comparison_frames(source),
            keep=4,
        )
        if frames is None:
            # Not here yet: ask again on the next run, once it may be.
            forget_frame_cache("corpus_compared_source")
            return None
        words, fixations, _payloads = frames
    else:
        return None
    if not isinstance(words, pd.DataFrame) or words.empty:
        return None
    fixations = fixations if isinstance(fixations, pd.DataFrame) else None
    return words, empty_fixations_frame() if fixations is None else fixations, entry


def dataset_stimulus_images(token: str | None) -> dict[str, str] | None:
    """The folder of stimulus images ``token`` was pointed at, as
    ``{"folder", "pattern"}``, or ``None`` when it has none.

    Saved by the add screen and ✏️ Edit dataset (`DATASET_STIMULUS_IMAGES_KEY`)
    for any kind of dataset, so opening a dataset brings its own images and
    no other dataset's.
    """
    if not token:
        return None
    own = st.session_state.get(DATASET_STIMULUS_IMAGES_KEY) or {}
    return stimulus_image_source(own.get(token))


def active_stimulus_folder() -> tuple[str, str] | None:
    """``(folder, pattern)``: the local folder the open dataset's stimulus pages
    are matched from, or ``None``. The Share subtab's code snippet
    hands it to `api.attach_stimulus_images`, so a snippet that writes
    ``show_stimulus_image=True`` finds the same pages. The dataset is
    the one `_AppRun._prepare` attaches images for — the demo while it stands in for a
    missing corpus. A machine-local path, so ``None`` wherever local folders
    are not the user's own."""
    from .dataset_registry import local_filesystem_enabled

    if not local_filesystem_enabled():
        return None
    source = dataset_stimulus_images(current_dataset_token())
    return (source["folder"], source["pattern"]) if source else None


class StimulusImages(NamedTuple):
    """A dataset's frames with its stimulus images attached: how many
    rows its folder found an image for, or why the pattern was refused."""

    words: pd.DataFrame | None
    fixations: pd.DataFrame | None
    found: int = 0
    problem: str | None = None


def _attach_stimulus_images(
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
    folder: str,
    pattern: str,
) -> StimulusImages:
    """The frames with what ``folder`` + ``pattern`` find, or the frames
    themselves when it finds nothing — so nothing downstream is rebuilt for a
    folder that is empty, missing or unplugged — and why not, when the
    pattern is refused."""
    progress.report()  # a gated loading card shows for this build
    try:
        matches = [
            match_stimulus_images(frame, folder, pattern)
            for frame in (words, fixations)
        ]
    except ValueError as exc:
        return StimulusImages(words, fixations, 0, str(exc))
    found = sum(match.found for match in matches)
    if not found:
        return StimulusImages(words, fixations)
    out = tuple(
        match.apply(cast("pd.DataFrame", frame)) if match.found else frame
        for frame, match in zip((words, fixations), matches, strict=True)
    )
    # Named by what was found, not by when the folder last changed: a stray
    # file in it re-checks the folder without making every cache downstream
    # miss, and two checks that find the same files give the same frames.
    assign_derived(
        out,
        "stimulus_images",
        (words, fixations),
        (folder, pattern, tuple(match.signature for match in matches)),
    )
    return StimulusImages(*out, found, None)


def _stimulus_folder_stamp(folder: str) -> int | None:
    """When ``folder`` last changed, so a file added to it is found on the
    next run (the resolution is cached by it)."""
    try:
        return Path(folder).expanduser().stat().st_mtime_ns
    except OSError:
        return None


def cached_stimulus_images(
    slot: str,
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
    folder: str,
    pattern: str,
    *,
    keep: int = 1,
) -> StimulusImages:
    """`_attach_stimulus_images`, kept per frames + folder + pattern.

    The folder's own timestamp is in the key, so an image added to it is found
    on the next run (one added inside a subfolder waits for a restart or
    another change). A refused pattern is kept too, with its reason, rather
    than tried again on every run.
    """
    key = (
        frame_fingerprint(words),
        frame_fingerprint(fixations),
        folder,
        pattern,
        _stimulus_folder_stamp(folder),
    )
    return frame_cache(
        slot,
        key,
        lambda: _attach_stimulus_images(words, fixations, folder, pattern),
        keep=keep,
    )


def with_dataset_stimulus_images(
    token: str | None,
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
    *,
    slot: str = "stimulus_images",
) -> StimulusImages:
    """``words`` and ``fixations`` with ``token``'s own stimulus images
    attached, or as they are when it has none.

    The open dataset's (`slot` ``"stimulus_images"``, two kept so switching
    back is instant, as for the normalized frames) and Compare's B's
    (``"cmp_stimulus_images"``) each have a slot of their own, or the two would
    evict each other on every run.
    """
    from .dataset_registry import local_filesystem_enabled

    if not local_filesystem_enabled():
        return StimulusImages(words, fixations)
    source = dataset_stimulus_images(token)
    if source is None:
        return StimulusImages(words, fixations)
    return cached_stimulus_images(
        slot,
        words,
        fixations,
        source["folder"],
        source["pattern"],
        keep=2 if slot == "stimulus_images" else 1,
    )
