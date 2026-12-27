"""The column-mapping form: which file column holds each canonical field.

Drawn on the 🗂️ Data page, in the setup wizard's steps and in ✏️ Edit
dataset. :func:`column_mapping_ui` draws the form and returns the mapping;
:func:`column_mapping_from_state` and :func:`column_mapping_in_state` return
the same mapping without drawing it. The field specs (`WORD_FIELD_SPECS`,
`FIX_FIELD_SPECS`, `RAW_GAZE_FIELD_SPECS`), the word box's two coordinate
formats, and the state tints and ✨ flags every mapping row shares live here
too.
"""

from __future__ import annotations

import html
from collections.abc import Callable, Collection, Mapping, Sequence
from functools import partial
from typing import TYPE_CHECKING, Any, NamedTuple, Required, TypedDict, Unpack, cast

import pandas as pd
import streamlit as st

from ..dataio.column_names import is_multipleye_entry, stored_source_recipe
from ..dataio.data import (
    NUMERIC_SCHEMA_FIELDS,
    frame_fingerprint,
    mapping_value_preview,
    time_unit_ms,
    time_value_preview,
    user_columns,
    wrong_column_note,
)
from ..dataio.data_fields import (
    ALL_UNIT_KEYS,
    ALTERNATIVES,
    BOX_ROW,
    FIELD,
    FORM_ORDER,
    ROW_WORD_ORDER,
    TABLE_SETTING_KEYS,
    TIME_UNITS,
    UNIT_SUFFIX,
    Place,
    TableKind,
    Value,
    keys_placed,
    unit_key,
)
from ..dataio.mapping_document import BOX_FORMAT_EDGES, BOX_FORMAT_ORIGIN
from ..shared.icons import ICONS, icon_html, spoken
from ..shared.keyword_check import check_keywords
from .dataset_registry import dataset_display_name
from .fields import LABEL_GAP, plain, row_label, title_parts, tooltip
from .widget_model import ModelMenu, dataset_owner

if TYPE_CHECKING:
    from streamlit.delta_generator import DeltaGenerator

#: The literal a select may hold for "not mapped" in settings saved by older
#: versions; read as unmapped.
NONE_OPTION = "(none)"


#: `label | field | note` for one column-mapping row. Its own triple rather
#: than the rail `Form`'s: the mapping renders full-width on the 🗂️ Data
#: page and inside the upload wizard, not in the rail's ~28rem popover, so there
#: is room for the "✨ auto-detected …" note beside the field instead of under it.
_MAPPING_ROW_W = (0.24, 0.40, 0.36)

#: `label | ✨` on a grid cell's first line, with the select on its second.
#: Stacking is what makes a packed theme read as two rows — every field
#: name on one line, every control on the next — instead of as a ragged
#: run of label-field pairs. The flag is one glyph and takes only what it needs.
GRID_LABEL_W = (0.85, 0.15)


#: Shown in a select with nothing chosen. The select has a real empty state
#: rather than a `"(none)"` *option*, so this is placeholder text, not a value
#: anyone can pick.
UNMAPPED_PLACEHOLDER = "Not mapped"


# Word-box geometry is one rectangle in two interchangeable encodings. The
# mapping UI shows a format picker plus four fields instead of all eight at once;
# both encodings normalize to canonical x/y/width/height in
# ``data.normalize``, so the returned schema still carries all eight keys.
_WORD_BOX = ALTERNATIVES[TableKind.WORDS]
_BOX_SUBFIELDS: dict[str, list[tuple[Any, ...]]] = {
    fmt: [(key, FIELD[TableKind.WORDS, key].label) for key in _WORD_BOX.groups[group]]
    for fmt, group in ((BOX_FORMAT_EDGES, "edges"), (BOX_FORMAT_ORIGIN, "origin"))
}
_ALL_BOX_KEYS = [key for fields in _BOX_SUBFIELDS.values() for key, _ in fields]

#: The word-box row: `Word box * + format radio | four coordinate
#: selects`. The head is wide enough for the title and both radio options
#: without wrapping (a wrapped radio would push the selects beside it out of
#: line with every other row on the page); the four selects split the rest
#: evenly.
_BOX_ROW_W = (0.26, 0.185, 0.185, 0.185, 0.185)


def _default_box_format(proposed: dict[str, str | None]) -> str:
    """Which box encoding to show first, from what auto-detect found.

    Prefer the format with the most recognized fields. Edges wins a tie."""
    return max(
        _BOX_SUBFIELDS,
        key=lambda fmt: sum(bool(proposed.get(k)) for k, _ in _BOX_SUBFIELDS[fmt]),
    )


# The groups the mapping form draws apart (`data_fields.Place`), and the
# per-screen fields it resolves from auto-detection without drawing a row.
_ADVANCED_MAPPING_KEYS = keys_placed(Place.ADVANCED)
_MEASURE_MAPPING_KEYS = keys_placed(Place.MEASURE)
HIDDEN_MAPPING_KEYS = keys_placed(Place.RESOLVED)


def _form_spec(table: TableKind, key: str) -> dict[str, Any]:
    """One row of the mapping form, as `column_mapping_ui` reads it."""
    if key == BOX_ROW:
        return {
            "key": BOX_ROW,
            "kind": "box",
            "label": _WORD_BOX.label,
            "required": True,
            "help": _WORD_BOX.help,
        }
    entry = FIELD[table, key]
    spec = {
        "key": key,
        "label": entry.label,
        "required": entry.required is not None,
        "help": entry.help,
    }
    return {**spec, "multi": True} if entry.multi else spec


WORD_FIELD_SPECS: list[dict[str, Any]] = [
    _form_spec(TableKind.WORDS, key) for key in FORM_ORDER[TableKind.WORDS]
]
FIX_FIELD_SPECS: list[dict[str, Any]] = [
    _form_spec(TableKind.FIXATIONS, key) for key in FORM_ORDER[TableKind.FIXATIONS]
]
RAW_GAZE_FIELD_SPECS: list[dict[str, Any]] = [
    _form_spec(TableKind.RAW_GAZE, key) for key in FORM_ORDER[TableKind.RAW_GAZE]
]


def mapping_sources(*, exclude: str | None = None) -> list[str]:
    """Other uploads whose setup describes the user's own columns."""
    return [
        name
        for name, entry in (st.session_state.get("_datasets") or {}).items()
        if name != exclude and not is_multipleye_entry(entry)
    ]


def mapping_choices(
    kind: TableKind, schema: dict[str, Any], *, wizard: bool
) -> dict[str, Any]:
    """The mapping controls a saved schema answers, including deliberate blanks."""
    choices: dict[str, Any] = {}
    for key, value in schema.items():
        field = FIELD.get((kind, key))
        if field is None or field.place in (Place.RESOLVED, Place.OFF):
            continue
        # Only Add also offers several columns for Participant and Text ID.
        if field.multi or (
            wizard
            and kind is not TableKind.RAW_GAZE
            and key in ("participant", "text_id")
        ):
            value = (
                list(value)
                if isinstance(value, (tuple, list))
                else [value]
                if value
                else []
            )
        choices[key] = value
        if field.value is Value.TIME:
            # No declaration means use this column's header, even when the
            # previous pick had a declared unit.
            unit = schema.get(unit_key(key))
            choices[unit_key(key)] = str(unit).lower() if unit else None
    if kind is TableKind.WORDS and any(choices.get(k) for k in _ALL_BOX_KEYS):
        choices["box_format"] = _default_box_format(choices)
    if wizard:
        choices.update({key: schema.get(key) for key in sorted(TABLE_SETTING_KEYS)})
    return choices


def render_mapping_copy(
    row: DeltaGenerator,
    sources: list[str],
    *,
    prefix: str,
    on_copy: Callable[[], None],
) -> None:
    """Selecting a source is harmless until the user asks to copy it."""
    key = f"{prefix}_copy_from"
    if st.session_state.get(key) not in sources:
        st.session_state[key] = sources[0]
    source = row.selectbox(
        "Dataset to copy from",
        sources,
        format_func=dataset_display_name,
        key=key,
        label_visibility="collapsed",
        width=260,
    )
    entry = st.session_state["_datasets"][source]
    available = any((stored_source_recipe(entry).get("schemas") or {}).values())
    row.button(
        "Copy column mapping",
        key=f"{prefix}_copy_mapping",
        on_click=on_copy,
        disabled=not available,
        help="Copy only the column mapping. Your recording setup and other choices stay the same."
        if available
        else "This dataset has no saved column mapping.",
    )


class _Picks(NamedTuple):
    """How a mapping's choices are made: drawn as widgets, or read from state.

    ``pick(field_key, label, help)`` chooses one column, ``box_format(spec)``
    the word box's coordinate format, ``multi(spec, default, label)`` the
    columns of a multi-column field, and ``unit(field_key)`` a mapped time
    column's declared unit.
    """

    pick: Callable[[str, str, str | None], str | None]
    box_format: Callable[[dict[str, Any]], str]
    multi: Callable[[dict[str, Any], object, str], list[str]]
    unit: Callable[[str], str | None]


def _assemble_mapping(
    field_specs: list[dict[str, Any]],
    proposed: dict[str, str | None],
    only_keys: list[str] | None,
    picks: _Picks,
) -> dict[str, str | None]:
    """Build the schema dict, deferring every *choice* to ``picks``.

    The **shape** of a mapping — which keys exist, that a ``kind: "box"`` field
    expands into all eight box keys with the inactive four set to ``None``, that
    a ``multi`` field collapses to a plain string when exactly one column is
    picked — is defined once, here; :func:`column_mapping_ui` supplies the
    choices by rendering widgets.
    """
    mapping: dict[str, str | None] = {}
    for spec in field_specs:
        key = spec["key"]
        # When ``only_keys`` is given, handle just that subset (the wizard
        # renders fields in grouped, ordered steps).
        if only_keys is not None and key not in only_keys:
            continue
        default = proposed.get(key)
        # Resolved from auto-detection, never offered as a row.
        if key in HIDDEN_MAPPING_KEYS:
            mapping[key] = default
            continue
        label = spec["label"] + (" *" if spec.get("required") else "")
        if spec.get("kind") == "box":
            fmt = picks.box_format(spec)
            # Always emit all eight box keys; only the active format's four
            # get a column, the rest stay None.
            mapping.update({box_key: None for box_key in _ALL_BOX_KEYS})
            for sub_key, sub_label in _BOX_SUBFIELDS[fmt]:
                # The four coordinates *are* the required Word box, so
                # each carries the `*` its parent does. A star on the group
                # heading alone would read as one optional-looking row
                # of four beneath a required title.
                sub_star = " *" if spec.get("required") else ""
                mapping[sub_key] = picks.pick(sub_key, sub_label + sub_star, None)
            continue
        if spec.get("multi"):
            chosen_cols = picks.multi(spec, default, label)
            if not chosen_cols:
                mapping[key] = None
            elif len(chosen_cols) == 1:
                mapping[key] = chosen_cols[0]
            else:
                mapping[key] = list(chosen_cols)  # ty: ignore[invalid-assignment] -- a composite id is a list of columns
            continue
        mapping[key] = picks.pick(key, label, spec.get("help"))
        if mapping[key] and unit_key(key) in ALL_UNIT_KEYS:
            # A mapped time column's declared unit — None reads it from the
            # header — returned even when None, so clearing a saved one clears it.
            mapping[unit_key(key)] = picks.unit(key)
    return mapping


#: Set once the user has pressed **✅ Add dataset** on a wizard that still has a
#: required field unmapped. Until then a blank required field is simply *not
#: filled in yet* — colouring it red on arrival would paint a fresh upload with
#: errors before the user has done anything wrong.
ADD_ATTEMPTED_KEY = "_wizard_add_attempted"

#: The field's state is a **tint on the select itself**, not a dot and a
#: sentence beside it, which would be longer than the control it describes.
#: Low-alpha rgba so it tints whatever the active theme paints underneath
#: rather than assuming a light background. Only the two states that need
#: acting on are tinted: a mapping the user chose is simply *filled*. `user`
#: keeps its own name in `_field_state` — it is what moves a field **out** of
#: amber once someone picks — but has no colour of its own.
_FIELD_TINT = {
    "auto": "rgba(234, 179, 8, 0.16)",
    "missing": "rgba(239, 68, 68, 0.20)",
    # A numeric field mapped to a column that is mostly not numbers.
    "invalid": "rgba(239, 68, 68, 0.20)",
}


#: Fields the user has actually interacted with this session. Deliberately ONE
#: key, and deliberately *outside* the `col_map_` namespace:
#: `wizard._collect_column_mapping` sweeps every `col_map_*` key into the saved
#: config, so a per-field marker named that way would travel in users' configs
#: as if it were part of the mapping.
TOUCHED_FIELDS_KEY = "_mapping_touched_fields"


def mark_field_touched(state_key: str) -> None:
    """Record that the user moved this field (the select's ``on_change``).

    What separates *auto-detected and left alone* from *the user chose this* —
    which are the same value, and different claims. Picking the detected column
    by hand is an approval, and should read as one.
    """
    st.session_state.setdefault(TOUCHED_FIELDS_KEY, set()).add(state_key)


class _FieldClaim(NamedTuple):
    """What one mapping row's state is decided from: the column chosen, the
    one detection proposed, and who has acted on the row."""

    chosen: object
    default: object
    is_required: bool
    attempted: bool
    touched: bool
    #: ``default`` is the dataset's saved mapping, not a guess.
    saved: bool = False


def _field_state(claim: _FieldClaim, detected_label: str) -> tuple[str, str]:
    """``(state, hover)`` for one mapping row.

    ``state`` keys `_FIELD_TINT`: **user** they chose it or it is saved,
    **auto** detection found it and nobody has touched it, **missing** it is
    required and still empty *after* an add was attempted (before that, empty
    is simply not filled in yet). ``""`` is the neutral, untinted row.

    The rules are about who decided:

    * **Choosing a value is an approval**, even when it is the value detection
      already proposed — so a touched field leaves amber. Amber means "nobody
      has looked at this yet", which stops being true the moment they pick.
    * **Clearing a detected field goes neutral**, not amber: the ✕ is a decision
      that this column is *not* the one, and leaving it amber would keep
      flagging a suggestion the user has just rejected. It stays red only when
      the field is required and an add has been attempted, because then it is
      genuinely blocking.
    * **A saved default is a decision already made**, not a suggestion: a row
      holding it is plain, with no ✨, and a row moved off it says what it was.

    ``hover`` is the ✨ icon's tooltip, and the only place the detected column
    name is written: inline, the name would run past the width of the control
    it annotates, and it is looked at once.
    """
    if claim.chosen in (None, NONE_OPTION):
        return _unmapped_field_state(claim, detected_label)
    return _mapped_field_state(claim, detected_label)


def _unmapped_field_state(claim: _FieldClaim, detected_label: str) -> tuple[str, str]:
    """`_field_state` for a row with no column."""
    if claim.is_required and claim.attempted:
        return "missing", "required — pick a column"
    if claim.default:
        return "", f"{detected_label} `{claim.default}` · not used"
    return "", ""


def _mapped_field_state(claim: _FieldClaim, detected_label: str) -> tuple[str, str]:
    """`_field_state` for a row holding a column."""
    chosen, default = claim.chosen, claim.default
    if claim.saved:
        return _saved_field_state(claim, detected_label)
    if claim.touched:
        if default and chosen != default:
            return "user", f"{detected_label} `{default}` · overridden"
        return "user", f"{detected_label} `{default}` · confirmed" if default else ""
    if default and chosen == default:
        return "auto", f"{detected_label} `{default}`"
    if default:
        return "user", f"{detected_label} `{default}` · overridden"
    return "user", ""


def _saved_field_state(claim: _FieldClaim, detected_label: str) -> tuple[str, str]:
    """`_field_state` for a row holding a column, over a saved mapping."""
    if claim.default and claim.chosen != claim.default:
        return "user", f"{detected_label} `{claim.default}` · changed"
    return "user", ""


#: A table marker belongs to the live editor. Only column choices and
#: units from the mapping document travel to another session.
def _mapped_columns_key(state_key_prefix: str) -> str:
    """Session key holding the ``(dataset, columns)`` ``state_key_prefix`` maps."""
    return f"_mapped_columns_{state_key_prefix}"


def upload_file_ids(prefix: str) -> tuple[Any, ...]:
    """The current upload, including a replacement sent with a picker edit."""
    files = st.session_state.get(f"{prefix}_upload") or ()
    uploads = files if isinstance(files, (list, tuple)) else (files,)
    return tuple(getattr(f, "file_id", None) for f in uploads)


def mapping_editor(prefix: str) -> ModelMenu:
    """Scope a column picker to the table and files it was drawn for."""
    return ModelMenu(
        owner=lambda: (
            *dataset_owner(_mapped_columns_key(prefix)),
            upload_file_ids(prefix),
        )
    )


def claim_mapping(state_key_prefix: str, dataset: object) -> None:
    """Record that ``state_key_prefix``'s keys now describe ``dataset``.

    For a writer that seeds mapping keys for a table nobody has read yet — the
    wizard starting a fresh dataset, a setup restored into it. The columns are
    left unknown, so that dataset's first sighting counts as the *same* dataset
    (the stale-only rule of :func:`forget_mapping_for_other_table` keeps every
    pick its table can honour), while any other dataset that meets the keys
    first — the demo, after ✕ Cancel — drops them. Without it the marker would
    still name whatever those keys used to
    describe, and the new table would clear exactly what was just restored.
    """
    st.session_state[_mapped_columns_key(state_key_prefix)] = (dataset, None)


def _mapping_state_keys(
    state_key_prefix: str, field_specs: list[dict[str, Any]]
) -> list[str]:
    """Every session key the mapping widgets for ``field_specs`` write."""
    keys: list[str] = []
    for spec in field_specs:
        if spec.get("kind") == "box":
            keys.append(f"{state_key_prefix}_box_format")
            keys.extend(f"{state_key_prefix}_{box_key}" for box_key in _ALL_BOX_KEYS)
            continue
        keys.append(f"{state_key_prefix}_{spec['key']}")
        if unit_key(spec["key"]) in ALL_UNIT_KEYS:
            keys.append(f"{state_key_prefix}_{unit_key(spec['key'])}")
    return keys


def _claimed_choice(key: str, prefix: str, columns: set[str]) -> bool:
    """An explicit blank or a complete word box in a freshly seeded setup."""
    value = st.session_state.get(key)
    if key != f"{prefix}_box_format":
        return value is None or (isinstance(value, list) and not value)
    return (
        isinstance(value, str)
        and value in _BOX_SUBFIELDS
        and all(
            st.session_state.get(f"{prefix}_{part}") in columns
            for part, _ in _BOX_SUBFIELDS[value]
        )
    )


def forget_mapping_for_other_table(
    df: pd.DataFrame,
    state_key_prefix: str,
    field_specs: list[dict[str, Any]],
    *,
    dataset: object = None,
) -> None:
    """Drop a stored mapping that was made for a *different* table.

    A mapping widget owns its key once it has rendered, and a key that exists
    beats the ``index=`` computed from auto-detection — that is what makes a
    user's override stick. But the app switches data sources in place, so the
    same keys outlive the table they describe: a field left at ``(none)`` for
    one table would stay ``(none)`` on the next even though auto-detection found
    the column there, and the user would have to set a field the app had already
    detected.

    The discriminator is the **column universe**, not the data: a new file with
    the same headers is the case where keeping the mapping is the whole point,
    while different headers mean this mapping was never about this table. The
    first sighting of a prefix only *records* the signature — it must not clear,
    or it would wipe the ``col_map_*`` keys a deep link or a restored config
    seeds before any widget renders (``url_state.seed_column_mapping``).

    Even then it clears only what has gone stale — a pick naming a column the new
    table still has survives. That is not tidiness: the wizard *grows* its own
    frame mid-flow (``_wizard_filename_derive`` appends ``file_part_N``), so a
    signature change is routine there and dropping the whole mapping would reset
    steps the user had already filled in. What gets cleared is a field left at
    ``(none)`` or pointing at a column that is gone — in both cases there is no
    user choice to lose, and auto-detection deserves another go.

    **The column universe alone is not the table.** Two datasets that
    share an AOI file have identical headers by construction, so under a
    columns-only signature the second would silently inherit every pick made for
    the first — with nothing cleared or said, because every pick still names
    a real column. ``dataset`` is the caller's identity for the data the
    mapping describes (the source key on the 🗂️ Data page, the add-dataset
    wizard's own), and a change of dataset drops **every** pick, however valid
    it still looks: a choice made for one dataset is not a choice for another.
    The same-dataset rules above still apply, so the wizard growing its own
    frame keeps what was filled in. A caller seeding keys *for* a dataset whose
    table has not been read yet stamps it first with :func:`claim_mapping`.
    """
    # A planned read may gain or lose columns just because a pick changed.
    # Its full header is the stable set of choices on the screen.
    header = st.session_state.get(f"{state_key_prefix}_header")
    columns_seen = tuple(str(column) for column in (header or df.columns))
    signature = (dataset, columns_seen)
    marker = _mapped_columns_key(state_key_prefix)
    previous = st.session_state.get(marker)
    st.session_state[marker] = signature
    if not (isinstance(previous, tuple) and len(previous) == 2):
        return  # first sighting: record only
    if previous == signature:
        return
    keys = _mapping_state_keys(state_key_prefix, field_specs)
    if previous[0] != dataset:
        # How the table's files are written and cleaned names no column, so it
        # stays when only the columns change.
        settings = [f"{state_key_prefix}_{key}" for key in sorted(TABLE_SETTING_KEYS)]
        for key in (*keys, *settings):
            st.session_state.pop(key, None)
            st.session_state.get(TOUCHED_FIELDS_KEY, set()).discard(key)
        # The stashed upload header is the other dataset's file too, and
        # `_mapping_options` offers it ahead of this table's own columns: left
        # behind, it would blank every pick this table's columns could honour.
        st.session_state.pop(f"{state_key_prefix}_header", None)
        st.session_state[marker] = (dataset, tuple(map(str, df.columns)))
        return
    columns = set(columns_seen)
    for key in keys:
        stored = st.session_state.get(key)
        if previous[1] is None and _claimed_choice(key, state_key_prefix, columns):
            continue
        if isinstance(stored, str) and stored != NONE_OPTION and stored in columns:
            continue
        # A declared unit goes with its column: kept while that column is.
        if (
            key.endswith(UNIT_SUFFIX)
            and stored in TIME_UNITS
            and str(st.session_state.get(key.removesuffix(UNIT_SUFFIX))) in columns
        ):
            continue
        # The multi-capable Trial ID. Keep a composite whose every component
        # survived; a partial one is not a mapping the user can have meant.
        if (
            isinstance(stored, (list, tuple))
            and stored
            and all(column in columns for column in stored)
        ):
            continue
        # The box *format* is a property of the table (which four columns it
        # has), not a preference, so it is re-derived from the new proposal.
        st.session_state.pop(key, None)
        # The approval goes with the answer it approved: a field
        # re-proposed for a different table has not been confirmed by anyone.
        st.session_state.get(TOUCHED_FIELDS_KEY, set()).discard(key)


def _mapping_options(df: pd.DataFrame, state_key_prefix: str) -> list[Any]:
    """The columns a mapping field may name.

    The file's full header, not `df.columns`: the planned read narrows `df` to
    only the columns it decided to *parse* (auto-detect + the optional-field
    registry + whatever a `col_map_*` key already names, session-wide), so a
    column nobody has named yet is never in it. And since those `col_map_*`
    keys have no dataset scoping, re-uploading the same file for a *second*
    dataset would narrow the read to exactly what was kept last time, as if the
    picker *remembered* which fields to hide. `uploads.read_uploaded_frame` stashes
    the file's real header the moment it reads it, independent of what the plan
    parsed. Empty outside an upload context (the 🗂️ Data page's remap editor has
    no raw file to ask, and offers only what survived the original import by
    design) — fall back to the parsed frame there.
    """
    full_header = st.session_state.get(f"{state_key_prefix}_header")
    return list(full_header) if full_header else user_columns(df)


#: A time unit's name, by its milliseconds per unit (`data.time_unit_ms`).
_TIME_UNIT_NAMES = {
    1000.0: "seconds",
    1.0: "milliseconds",
    1e-3: "microseconds",
    1e-6: "nanoseconds",
}


#: A time column's unit choices: ``None`` reads it from the header.
_UNIT_OPTIONS: tuple[str | None, ...] = (None, *TIME_UNITS)


def _seed_unit_key(state_key: str, default: object) -> None:
    """:func:`_seed_select_key` for a time unit, whose stored spelling may be
    upper case (`"S"`), which every reader takes as its lower-case unit."""
    if default:
        default = str(default).lower()
    stored = st.session_state.get(state_key)
    if isinstance(stored, str) and stored.lower() != stored:
        st.session_state[state_key] = stored.lower()
    _seed_select_key(state_key, default, list(_UNIT_OPTIONS))


def _stored_unit(state_key: str, default: object) -> str | None:
    """A time field's declared unit as its session key holds it, seeded from
    ``default`` (the proposal) the first time; ``None`` reads the header."""
    _seed_unit_key(state_key, default)
    unit = st.session_state.get(state_key)
    return str(unit) if unit else None


def time_unit_note(df: pd.DataFrame, column: str, declared: str | None) -> str:
    """The line under a time field whose values are not in milliseconds:
    the unit, where it comes from, and a value read as milliseconds. Empty for
    a column in milliseconds, the common case, which needs no note."""
    factor = time_unit_ms(column, declared)
    if factor == 1.0:
        return ""
    name = _TIME_UNIT_NAMES.get(factor, "another unit")
    source = "set under More fields" if declared else "detected"
    sample = time_value_preview(df, column, declared, limit=1)
    return f"In {name}, {source}" + (f": {sample}" if sample else "")


def time_unit_picker(
    host: DeltaGenerator,
    *,
    prefix: str,
    field_key: str,
    field_label: str,
    column: str,
    proposed: dict[str, Any],
) -> None:
    """The unit select of a time field drawn with ``unit_picker`` off: same
    session key and choices as the one under the field, titled
    "<field> unit" so it can sit apart from it (the add screen's
    *More fields*)."""
    state_key = f"{prefix}_{unit_key(field_key)}"
    _seed_unit_key(state_key, proposed.get(unit_key(field_key)))
    detected = _TIME_UNIT_NAMES.get(time_unit_ms(column), "milliseconds")
    help_text = (
        f"The unit of {field_label}'s values. By default it comes from the "
        "header, such as `dur [s]`, or the tracker's documented unit; otherwise "
        "milliseconds. Change it only when the header does not say."
    )
    field_head(host, state_key, f"{field_label} unit", help_text)
    mapping_editor(prefix).draw(
        host.selectbox,
        f"{field_label} unit",
        options=list(_UNIT_OPTIONS),
        # "Auto": the header's unit, or milliseconds — short enough to read
        # whole in a quarter-width cell.
        format_func=lambda unit: (
            f"Auto: {detected}" if unit is None else TIME_UNITS[unit].capitalize()
        ),
        key=state_key,
        help=help_text,
        label_visibility="collapsed",
    )


def _seed_select_key(state_key: str, default: object, options: list[Any]) -> None:
    """Settle one single-column field's key before it is read.

    Absent key -> seed from auto-detection. Present but holding something this
    table cannot offer -> blank it: that is an old `"(none)"` from a saved
    config, or a column a new upload does not have, and Streamlit raises on a
    stored value outside `options`. Present and already None -> left alone,
    because that is the user having cleared it on purpose.
    """
    if state_key in st.session_state:
        stored = st.session_state[state_key]
        if stored is not None and stored not in options:
            st.session_state[state_key] = None
    else:
        st.session_state[state_key] = default if default in options else None


def _seed_box_format_key(fmt_key: str, proposed: dict[str, Any]) -> None:
    """Seed the word box's format via session state (no `index=`), so it
    survives reruns and never fights a default arg.

    A stored value that is not a format (a hand-edited or older cache) is
    reset to the first, as the format radio itself resets one."""
    if fmt_key not in st.session_state:
        st.session_state[fmt_key] = _default_box_format(proposed)
    elif st.session_state[fmt_key] not in _BOX_SUBFIELDS:
        st.session_state[fmt_key] = next(iter(_BOX_SUBFIELDS))


def _seed_multi_key(state_key: str, default: object, df: pd.DataFrame) -> list[str]:
    """Settle a multi-column field's key; returns the auto-detected columns.

    A source may *declare* a composite id (PoTeC's reader + text). Seeded via
    session state instead of `default=` so the stale-column reset below never
    fights a default arg. A new upload changes the column universe — silently
    keeping stale picks would leave the field empty (`_seed_select_key` blanks
    a stale value itself; a multiselect would not), so unknown columns are
    dropped, falling back to the auto-proposal when nothing survives.
    """
    parts = default if isinstance(default, (list, tuple)) else [default]
    proposed_default: list[str] = [
        c for c in parts if c is not None and c in df.columns
    ]
    stored = st.session_state.get(state_key)
    if stored is None:
        st.session_state[state_key] = proposed_default
    else:
        valid = [c for c in stored if c in df.columns]
        if len(valid) != len(stored):
            st.session_state[state_key] = valid or proposed_default
    return proposed_default


def column_mapping_from_state(
    df: pd.DataFrame,
    state_key_prefix: str,
    field_specs: list[dict[str, Any]],
    proposed: dict[str, str | None],
    *,
    dataset: object = None,
) -> dict[str, str | None]:
    """The mapping :func:`column_mapping_ui` returns, without drawing it.

    For a run where the panels are not on screen. The keys are settled exactly
    as the widgets settle them (the same seeding, the same stale-pick clearing,
    the same dataset scoping), so opening the panels later shows what this
    returned, and a mapping made in the panels keeps applying while they are
    closed because the panels edit the same plain session values.
    """
    forget_mapping_for_other_table(df, state_key_prefix, field_specs, dataset=dataset)
    options = _mapping_options(df, state_key_prefix)

    def _pick(field_key: str, _label: str, _help: str | None) -> str | None:
        state_key = f"{state_key_prefix}_{field_key}"
        choices = [ROW_WORD_ORDER, *options] if field_key == "word_order" else options
        _seed_select_key(state_key, proposed.get(field_key), choices)
        chosen = cast("str | None", st.session_state[state_key])
        return None if chosen in (None, NONE_OPTION) else chosen

    def _pick_box_format(_spec: dict[str, Any]) -> str:
        fmt_key = f"{state_key_prefix}_box_format"
        _seed_box_format_key(fmt_key, proposed)
        fmt = cast("str", st.session_state[fmt_key])
        return fmt

    def _pick_multi(spec: dict[str, Any], default: object, _label: str) -> list[str]:
        state_key = f"{state_key_prefix}_{spec['key']}"
        _seed_multi_key(state_key, default, df)
        return list(st.session_state[state_key])

    def _pick_unit(field_key: str) -> str | None:
        state_key = f"{state_key_prefix}_{unit_key(field_key)}"
        _seed_unit_key(state_key, proposed.get(unit_key(field_key)))
        unit = st.session_state[state_key]
        return unit if isinstance(unit, str) else None

    return _assemble_mapping(
        field_specs,
        proposed,
        None,
        _Picks(_pick, _pick_box_format, _pick_multi, _pick_unit),
    )


def column_mapping_in_state(
    state_key_prefix: str,
    field_specs: list[dict[str, Any]],
    proposed: dict[str, str | None],
) -> dict[str, str | None]:
    """The mapping :func:`column_mapping_ui` returns for the keys as they
    stand, read before the panels draw: a field not drawn yet holds
    ``proposed``. Nothing is seeded, so the panels drawn after it still settle
    their keys themselves."""
    session = st.session_state

    def _pick(field_key: str, _label: str, _help: str | None) -> str | None:
        chosen = cast(
            "str | None",
            session.get(f"{state_key_prefix}_{field_key}", proposed.get(field_key)),
        )
        return None if chosen in (None, NONE_OPTION, "") else chosen

    def _pick_box_format(_spec: dict[str, Any]) -> str:
        chosen = cast("str | None", session.get(f"{state_key_prefix}_box_format"))
        if chosen is not None and chosen in _BOX_SUBFIELDS:
            return chosen
        return _default_box_format(proposed)

    def _pick_multi(spec: dict[str, Any], default: object, _label: str) -> list[str]:
        chosen = session.get(f"{state_key_prefix}_{spec['key']}", default)
        parts = chosen if isinstance(chosen, (list, tuple)) else [chosen]
        return [c for c in parts if c not in (None, NONE_OPTION, "")]

    def _pick_unit(field_key: str) -> str | None:
        key = unit_key(field_key)
        chosen = session.get(f"{state_key_prefix}_{key}", proposed.get(key))
        unit = str(chosen).lower() if chosen else None
        return unit if unit in _UNIT_OPTIONS else None

    return _assemble_mapping(
        field_specs,
        proposed,
        None,
        _Picks(_pick, _pick_box_format, _pick_multi, _pick_unit),
    )


class MappingForm(TypedDict, total=False):
    """The keywords of :func:`column_mapping_ui` after the frame."""

    table_label: Required[str]
    #: Prefix of every session key the form writes.
    state_key_prefix: Required[str]
    field_specs: Required[list[dict[str, Any]]]
    #: Auto-detection's pick per field (or, when editing, the saved mapping).
    proposed: Required[dict[str, str | None]]
    #: Open the expander when there are ``problems`` (default on).
    expand_on_problem: bool
    #: What blocks this table, said above the fields.
    problems: list[str] | None
    container: DeltaGenerator | None
    #: Draw inside an expander (default on).
    use_expander: bool
    #: Draw just these fields, in the caller's own grouping.
    only_keys: list[str] | None
    #: Draw the form's title and lead-in (default on).
    header: bool
    #: Omit a lead-in already shown for the preceding table.
    show_guidance: bool
    #: What the ✨ hover calls the proposed column (default "auto-detected").
    detected_label: str
    #: The dataset's saved mapping. Fields are measured against it instead of
    #: ``proposed``, which still seeds a field with no pick: a field holding it
    #: draws plain rather than amber, and the lead-in says so.
    saved_mapping: dict[str, Any] | None
    columns_per_row: int
    stack_labels: bool | None
    dataset: object
    #: Display names for the offered columns.
    option_labels: dict[str, Any] | None
    box_format_lock: str | None
    #: Draw a time field's unit select under its column. Off, the unit is read
    #: from session state and set with :func:`time_unit_picker` (a full form's
    #: *More fields*, or the caller's), and the field says its unit only when
    #: it is not milliseconds. Defaults to on only with ``only_keys``.
    unit_picker: bool


_MAPPING_FORM_REQUIRED = ("table_label", "state_key_prefix", "field_specs", "proposed")

#: What each word-box sub-field holds, for the note under an empty one.
_BOX_COORDINATE = {
    "x": "horizontal position",
    "y": "vertical position",
    "width": "width",
    "height": "height",
    "left": "left edge",
    "right": "right edge",
    "top": "top edge",
    "bottom": "bottom edge",
}


def column_mapping_ui(
    df: pd.DataFrame, **form: Unpack[MappingForm]
) -> dict[str, str | None]:
    """Render a column-mapping expander letting users override the inferred mapping.

    Renders into ``container`` — the 🗂️ Data page's mapping slot, or the setup
    wizard's own step. With no container it renders inline, wherever the caller
    already is.

    Returns a mapping {field_key: column_name_or_None}. Fields marked
    ``multi: True`` (Trial ID) render as a multiselect: picking several columns
    yields a list, meaning "build this ID on the fly by joining the columns'
    values" (see ``data.trial_id_series``); a single pick stays a plain string.
    A field marked ``kind: "box"`` (the word box) renders a coordinate-format
    radio plus the four sub-fields for that format, and expands into all eight
    box keys (the four inactive ones set to None) so the returned schema keeps
    its fixed shape.

    ``columns_per_row`` packs several fields onto one line, so a mapping fits
    on a screen and can be checked against itself. The default of 1 is the
    🗂️ Data page's editor: one field per row.

    ``stack_labels`` picks the row shape: label *above* the control (the wizard)
    or ``label | field`` beside it (the Data page). It defaults to
    ``columns_per_row > 1``, which is right for both of those — but a caller
    that renders **one** field into a cell of a row it built itself still wants
    the stacked shape; inferred from the field count, that field's title would
    sit beside it while every neighbour has its title above.

    ``dataset`` names the data this mapping is for, so picks made for one
    dataset never carry into another with the same headers — see
    :func:`forget_mapping_for_other_table`.

    ``box_format_lock`` is the reason the word box can only be *Origin + size*
    here — ✏️ Edit dataset's stored Words table, whose edges were turned into
    a width and a height when it was added. The format radio is then drawn
    disabled with the reason beneath it, and the box maps as origin + size
    whatever it holds; its stored value is never rewritten.
    """
    check_keywords(form, MappingForm, _MAPPING_FORM_REQUIRED, "column_mapping_ui")
    return _MappingFormRun(df, form).render()


def _required_mapping_keys(field_specs: list[dict[str, Any]]) -> set[str]:
    """The fields that *must* be filled, for the row colour.

    A `kind="box"` spec is required under its own key ("box"), but what the
    user actually fills are its four coordinate sub-fields — which are not in
    `field_specs` at all, so without them here `_field_state` would see them as
    optional and leave them neutral after a failed add. Only the active
    format's four ever render, so naming all eight is safe and needs no format
    resolution.
    """
    required = {str(spec["key"]) for spec in field_specs if spec.get("required")}
    if any(spec.get("kind") == "box" and spec.get("required") for spec in field_specs):
        required.update(_ALL_BOX_KEYS)
    return required


#: Fields few datasets have, with how *More fields* names them. A full form
#: draws them in that fold unless the table already maps them.
MORE_FIELD_NAMES = {
    "event_type": "event type",
    "landing_letter": "landing position",
    "landing_offset": "landing position",
}


def more_fields_title(
    keys: Collection[str], *, time_fields: int, missing_codes: bool = False
) -> str:
    """The *More fields* fold's title: the fields under it, then the time
    units when the table has a time field, then the missing-value codes."""
    names = dict.fromkeys(MORE_FIELD_NAMES[key] for key in keys)
    if time_fields:
        names["time units" if time_fields > 1 else "time unit"] = None
    if missing_codes:
        names["missing-value codes"] = None
    return "More fields: " + ", ".join(names) if names else "More fields"


#: Key prefix of a grid cell's title line. `styles.py` gives every such line
#: one height, so a title with a ✨ button beside it, one with a plain ✨ and
#: one with nothing all leave their selects on the same line.
FIELD_HEAD_KEY = "sps_mhead_"


def field_head(
    cell: DeltaGenerator, key: str, field_label: str, help_text: str | None
) -> DeltaGenerator:
    """A grid cell's title line, keyed ``FIELD_HEAD_KEY + key``; returns the
    flag slot beside the title."""
    head = cell.container(key=f"{FIELD_HEAD_KEY}{key}")
    label_col, flag_col = head.columns(
        GRID_LABEL_W, gap=None, vertical_alignment="center"
    )
    row_label(label_col, field_label, help_text)
    return flag_col


def _duration_samples(
    field_col: DeltaGenerator, df: pd.DataFrame, column: str, declared: str | None
) -> None:
    """A couple of the duration column's values, read as milliseconds."""
    samples = (
        time_value_preview(df, column, declared, limit=2)
        if declared
        else mapping_value_preview(
            df, "duration", column, limit=2, show_time_input=True
        )
    )
    if samples:
        field_col.caption(samples)


class _MappingFormRun:
    """One draw of :func:`column_mapping_ui`.

    Holds the form's settings and what its rows fill in as they render: the
    hosts the field groups draw into, the grid cursors, each time field's
    declared unit, and the cells to tint.
    """

    def __init__(self, df: pd.DataFrame, form: MappingForm) -> None:
        self.df = df
        self.form = form
        self.prefix = form["state_key_prefix"]
        self.field_specs = form["field_specs"]
        self.proposed = form["proposed"]
        saved = form.get("saved_mapping")
        self.proposal_saved = saved is not None
        #: What each field's flag compares the pick with.
        self.baseline = saved if saved is not None else self.proposed
        self.detected_label = form.get(
            "detected_label",
            "currently mapped" if saved is not None else "auto-detected",
        )
        self.option_labels = form.get("option_labels")
        self.columns_per_row = form.get("columns_per_row", 1)
        forget_mapping_for_other_table(
            df, self.prefix, self.field_specs, dataset=form.get("dataset")
        )
        self.options = _mapping_options(df, self.prefix)
        # ✏️ Edit dataset offers the stored *canonical* columns; the caller
        # passes the dataset's own names for them. The values stay canonical.
        self.labels = {
            column: (self.option_labels or {}).get(column, column)
            for column in self.options
        }
        self.vocabulary = tuple(self.labels.items())
        self.editor = mapping_editor(self.prefix)
        # Field colour: which rows *must* be filled, and whether the user has
        # already tried to add the dataset (before that, empty is not an error).
        self.required_keys = _required_mapping_keys(self.field_specs)
        self.add_attempted = bool(st.session_state.get(ADD_ATTEMPTED_KEY))
        # Only the Words table has a word box; its x / y are a box's corner.
        self.words_table = any(spec.get("kind") == "box" for spec in self.field_specs)
        stack_labels = form.get("stack_labels")
        self.stacked = (
            self.columns_per_row > 1 if stack_labels is None else stack_labels
        )
        #: state -> the keyed cells in that state, filled as rows render and
        #: emitted as ONE <style> block at the end. Per-row style tags would be
        #: one extra element per field on a page whose whole problem is length.
        self.tint_cells: dict[str, list[str]] = {}
        #: Each time field's declared unit, picked under its column (`_time_unit`).
        self.units: dict[str, str | None] = {}
        # Every row is `label | field`, and the multipart fields and the reading
        # measures sit in groups of their own after the ordinary rows: they are
        # all optional, and meaningless for most datasets. The groups are
        # skipped when the caller asks for a subset (`only_keys`) — that is the
        # wizard, which already groups these fields into its own ordered steps.
        self.group_advanced = form.get("only_keys") is None
        # A full form puts the units under *More fields*; a subset (the add
        # and edit grids) leaves them to its caller unless asked.
        self.unit_picker = form.get("unit_picker", not self.group_advanced)
        #: The full form's time fields, ``(field, label)``, for *More fields*.
        self.time_fields = [
            (str(spec["key"]), str(spec["label"]))
            for spec in self.field_specs
            if unit_key(str(spec["key"])) in ALL_UNIT_KEYS
        ]
        #: The rare fields *More fields* holds: those the table does not map.
        self.folded = [
            str(spec["key"])
            for spec in self.field_specs
            if self.group_advanced
            and spec["key"] in MORE_FIELD_NAMES
            and not self.baseline.get(spec["key"])
        ]
        self.hosts: dict[str, DeltaGenerator] = {}
        #: Grid cursor for `columns_per_row > 1`, one per host: the current
        #: row's columns and how many are used. Per host, so a field drawn
        #: under *More fields* between two main ones leaves the main row whole.
        self.grids: dict[int, tuple[Sequence[DeltaGenerator], int]] = {}
        #: The word box's own row. Reserved by `box_format` and drained by the
        #: four sub-field picks that follow it — a separate cursor from the
        #: grid, because the box is *one* top-level spec that expands into
        #: four, so it cannot borrow the group's `columns_per_row` without
        #: pulling the format radio into a cell meant for a select.
        self.box_cells: list[DeltaGenerator] = []
        self.box_used = 0

    def render(self) -> dict[str, str | None]:
        """Draw the form; return the mapping it holds."""
        form = self.form
        problems = form.get("problems")
        use_expander = form.get("use_expander", True)
        header = form.get("header", True)
        container = form.get("container")
        host = container if container is not None else st.container()
        # Render inside an expander by default; ``use_expander=False`` renders
        # inline, for a caller that already sits in an expander (the collapsed
        # wizard panel) — Streamlit does not nest them.
        section = (
            host.expander(
                f"Column mapping — {form['table_label']}",
                expanded=bool(form.get("expand_on_problem", True) and problems),
            )
            if use_expander
            else host.container()
        )
        with section:
            if not use_expander and header:
                st.markdown(f"**Column mapping — {form['table_label']}**")
            if header and form.get("show_guidance", True):
                st.caption(
                    "This dataset's current mapping. Change any column that "
                    "needs correcting."
                    if self.proposal_saved
                    else "Suggested from your file's column names. Check the "
                    "suggestions and change any that need correcting."
                )
            if problems:
                st.warning(
                    "Fix these before the app can use this table: "
                    + "; ".join(problems)
                )
            self._reserve_hosts()
            mapping = _assemble_mapping(
                self.field_specs,
                self.proposed,
                form.get("only_keys"),
                _Picks(
                    self.pick,
                    self.box_format,
                    self.multi,
                    lambda field_key: self.units.get(unit_key(field_key)),
                ),
            )
            self._more_units(mapping)
            _emit_field_tints(self.tint_cells)
        return mapping

    def _reserve_hosts(self) -> None:
        """The main rows' host, then the measures and advanced groups'.

        The hosts are reserved up front, so the two groups sit *after* every
        ordinary row no matter where its fields fall in the spec order
        (Streamlit lays containers out in creation order, and
        `_assemble_mapping` interleaves them).
        """
        self.hosts["main"] = st.container()
        if self.group_advanced and (self.folded or self.time_fields):
            self.hosts["more"] = st.expander(
                more_fields_title(self.folded, time_fields=len(self.time_fields))
            )
        measures_slot = st.container()
        advanced_slot = st.container()
        keys = {spec["key"] for spec in self.field_specs}
        if self.group_advanced and keys & _MEASURE_MAPPING_KEYS:
            self.hosts["measures"] = measures_slot.expander(
                f"{ICONS['settings']} Reading measures",
                expanded=any(self.proposed.get(key) for key in _MEASURE_MAPPING_KEYS),
            )
            self.hosts["measures"].caption(
                "Reading measures from your interest-area report (FFD, TFD, …). "
                "Corpus Analysis uses these values; the app does not compute them."
            )
        if self.group_advanced and keys & _ADVANCED_MAPPING_KEYS:
            # Open when the dataset actually uses one of them, so a multipart
            # corpus does not hide its screen mapping behind a fold.
            in_use = any(self._mapped(key) for key in _ADVANCED_MAPPING_KEYS)
            self.hosts["advanced"] = advanced_slot.expander(
                f"{ICONS['settings']} Screens & AOI blocks — advanced",
                expanded=bool(in_use),
            )
            self.hosts["advanced"].caption(
                "Only for trials that span several screens, or word boxes "
                "numbered in blocks. Leave empty otherwise."
            )

    def _more_units(self, mapping: Mapping[str, Any]) -> None:
        """Each mapped time field's unit, under *More fields*."""
        more = self.hosts.get("more")
        if more is None or self.unit_picker:
            return
        timed = [
            (key, label, mapping[key])
            for key, label in self.time_fields
            if isinstance(mapping.get(key), str)
        ]
        for key, label, column in timed:
            cell = (
                self._grid_cell(more) if self.columns_per_row > 1 else more.container()
            )
            time_unit_picker(
                cell,
                prefix=self.prefix,
                field_key=key,
                field_label=title_parts(label)[0],
                column=column,
                proposed=self.proposed,
            )
        if self.time_fields and not timed:
            more.caption("Map a time column to set its unit here.")

    def _mapped(self, key: str) -> bool:
        """Whether an advanced field is proposed or already holds a column."""
        # `NONE_OPTION` is the literal string the selectbox holds for "not
        # mapped" — truthy, so a bare `or` would keep the group open forever
        # once the widgets had rendered once.
        stored = st.session_state.get(f"{self.prefix}_{key}")
        if stored in (None, NONE_OPTION, ""):
            stored = None
        return bool(self.proposed.get(key) or stored)

    def _host_for(self, field_key: str) -> DeltaGenerator:
        """The container a field's row renders into (main, More fields,
        or Advanced)."""
        if field_key in self.folded:
            return self.hosts["more"]
        if self.group_advanced and field_key in _ADVANCED_MAPPING_KEYS:
            return self.hosts.get("advanced") or self.hosts["main"]
        if self.group_advanced and field_key in _MEASURE_MAPPING_KEYS:
            return self.hosts.get("measures") or self.hosts["main"]
        return self.hosts["main"]

    def _grid_cell(self, host: DeltaGenerator) -> DeltaGenerator:
        """The next free cell in a `columns_per_row`-wide grid."""
        cols, used = self.grids.get(id(host), ((), self.columns_per_row))
        if used >= self.columns_per_row:
            cols, used = host.columns(self.columns_per_row, gap=LABEL_GAP), 0
        self.grids[id(host)] = (cols, used + 1)
        return cols[used]

    def _row(
        self, field_key: str, field_label: str, help_text: str | None
    ) -> tuple[DeltaGenerator, DeltaGenerator]:
        """Where one field's control and its ✨ flag render.

        Two shapes. **One per row** (the default, and what the 🗂️ Data page's
        editor uses) is the `label | field | note` triple: the flag rides
        beside the control instead of under it, so a row is one line tall.

        **`columns_per_row > 1`** stacks label-over-field inside a
        grid cell instead, because four `label | field` pairs side by side would
        leave nothing but a sliver for each select. The label row reserves its
        own flag column *before* the select renders — the flag depends on the
        value the select returns, and a Streamlit container can be filled after
        later elements are written, which is what makes the order work.
        """
        host = self._host_for(field_key)
        head_key = f"{self.prefix}_{field_key}"
        if field_key in _ALL_BOX_KEYS and self.box_used < len(self.box_cells):
            # A box sub-field takes the next cell of the row the box reserved,
            # so the four sit side by side under one heading.
            cell = self.box_cells[self.box_used]
            self.box_used += 1
            return cell, field_head(cell, head_key, field_label, help_text)
        if self.stacked:
            # Label over field. Each cell writes its title first and
            # its select second, so across the row the titles line up on one
            # line and the controls on the next — and the select gets the cell's
            # full width instead of splitting it with the label, which is what
            # keeps a long column name legible.
            #
            # `host` itself is the cell when the caller supplied one (a single
            # field dropped into a row it laid out); only a multi-field group
            # cuts its own grid.
            cell = (
                self._grid_cell(host) if self.columns_per_row > 1 else host.container()
            )
            return cell, field_head(cell, head_key, field_label, help_text)
        label_col, field_col, note_col = host.columns(
            _MAPPING_ROW_W, gap=LABEL_GAP, vertical_alignment="center"
        )
        row_label(label_col, field_label, help_text)
        return field_col, note_col

    def _time_unit(
        self, field_col: DeltaGenerator, field_key: str, column: str
    ) -> str | None:
        """The unit picked for a time column: ``None`` reads it from the
        header (or the vendor's documented unit), the default."""
        state_key = f"{self.prefix}_{unit_key(field_key)}"
        _seed_unit_key(state_key, self.proposed.get(unit_key(field_key)))
        detected = _TIME_UNIT_NAMES.get(time_unit_ms(column), "milliseconds")
        return self.editor.draw(
            field_col.selectbox,
            "Unit",
            options=list(_UNIT_OPTIONS),
            format_func=lambda unit: (
                f"In {detected} (from the header)"
                if unit is None
                else f"In {TIME_UNITS[unit]}"
            ),
            key=state_key,
            help="The unit this column's times are in. They are read in "
            "milliseconds. By default the unit comes from the header, such as "
            "`dur [s]`, or the tracker's documented unit; otherwise milliseconds.",
            label_visibility="collapsed",
        )

    def pick(
        self, field_key: str, field_label: str, help_text: str | None
    ) -> str | None:
        """One single-column field: its select, notes and ✨ flag."""
        field_col, note_col = self._row(field_key, field_label, help_text)
        # The select goes in its own keyed container so the state tint has
        # something to attach to: Streamlit stamps `.st-key-<key>` on it, and
        # the one <style> block emitted at the end of this mapping lists the
        # cells per state (see `tint_cells`).
        cell_key = f"{self.prefix}_{field_key}_cell"
        field_col = field_col.container(key=cell_key)
        state_key = f"{self.prefix}_{field_key}"
        # The value lives in the KEY and `index` is always None, which
        # is precisely what turns Streamlit's own clear (✕) on — its selectbox
        # sets `clearable=(index is None)`. So the empty state is a real `None`
        # rather than a `"(none)"` sentinel option, and the ✕ sits *inside*
        # the control instead of beside it.
        labels = self.labels
        options = self.options
        vocabulary = self.vocabulary
        if field_key == "word_order":
            labels = {ROW_WORD_ORDER: "Row order", **self.labels}
            options = list(labels)
            vocabulary = tuple(labels.items())
        _seed_select_key(state_key, self.proposed.get(field_key), options)
        selected = self.editor.draw(
            field_col.selectbox,
            field_label,
            options=options,
            format_func=labels.__getitem__,
            vocabulary=vocabulary,
            index=None,
            placeholder="Automatic"
            if field_key == "word_order"
            else UNMAPPED_PLACEHOLDER,
            key=state_key,
            help=help_text,
            label_visibility="collapsed",
            # Marks the field as *decided by a person*, which is what takes it
            # out of amber even when the value is identical.
            on_change=partial(mark_field_touched, state_key),
        )
        # Never restore a value that this picker did not offer.
        chosen = selected if selected in labels else None
        state, hover = self._flag_state(field_key, chosen, state_key)
        # A numeric field mapped to a column of words is the one mapping
        # mistake that still loads: say so at the field, in red, as well as
        # above ✅ Add dataset.
        wrong_column = wrong_column_caption(
            self.df, field_key, chosen, fixations=not self.words_table
        )
        declared = self._field_notes(field_col, field_key, chosen)
        if wrong_column:
            state = "invalid"
            field_col.caption(f"{ICONS['warning']} {wrong_column}")
        if state:
            self.tint_cells.setdefault(state, []).append(cell_key)
        # The ✨ is a **button** while the row is amber, and pressing it
        # is the approval the select cannot report.
        #
        # Re-picking the value a select already holds fires no `on_change`:
        # Streamlit dedupes it in the frontend and does not even rerun (verified
        # in a browser, not inferred). The value lives in the
        # widget key with `index=None` — which is what makes the ✕ clear work —
        # so the detected column *is* the widget's value, and confirming it by
        # hand is invisible to Python by construction. A one-click confirm in
        # the space the flag already occupies is the only honest way to say "I
        # chose this" for that case.
        _render_field_flag(
            note_col,
            _FieldFlag(
                state=state,
                hover=hover,
                preview=value_preview_tip(self.df, field_key, chosen, declared),
                confirm_label=f"Confirm the detected {field_label} column",
                confirm_help=f"{hover}. Click to confirm this column and clear "
                "the mark.",
                cell_key=cell_key,
                state_key=state_key,
            ),
        )
        # `NONE_OPTION` is still tolerated on the way out: a config restored
        # before this run could have seeded it.
        return None if chosen in (None, NONE_OPTION) else chosen

    def _flag_state(
        self, field_key: str, chosen: str | None, state_key: str
    ) -> tuple[str, str]:
        """`_field_state` for one select, its hover naming the user's column.

        Surfaces what auto-detection found for this field, flags when the user
        has overridden it, and carries the row's colour so its state is
        readable without parsing the sentence. `(none)` gets its own wording,
        so a field detection found but the widget is not using does not read
        like one it is.
        """
        default = self.baseline.get(field_key)
        claim = _FieldClaim(
            chosen=chosen,
            default=default if default in self.df.columns else None,
            is_required=field_key in self.required_keys,
            attempted=self.add_attempted,
            touched=state_key in st.session_state.get(TOUCHED_FIELDS_KEY, ()),
            saved=self.proposal_saved,
        )
        state, hover = _field_state(claim, self.detected_label)
        if self.option_labels and default and hover:
            # "currently mapped `duration_ms`" names the user's column.
            hover = hover.replace(
                f"`{default}`", f"`{self.option_labels.get(default, default)}`"
            )
        return state, hover

    def _field_notes(
        self, field_col: DeltaGenerator, field_key: str, chosen: str | None
    ) -> str | None:
        """What a select draws under itself; returns a time column's unit."""
        if self.words_table and field_key in _ALL_BOX_KEYS and not chosen:
            field_col.caption(
                f"Choose the {_BOX_COORDINATE[field_key]} column for the Words table."
            )
        if not chosen or unit_key(field_key) not in ALL_UNIT_KEYS:
            return None
        if not self.unit_picker:
            declared = _stored_unit(
                f"{self.prefix}_{unit_key(field_key)}",
                self.proposed.get(unit_key(field_key)),
            )
            self.units[unit_key(field_key)] = declared
            note = time_unit_note(self.df, chosen, declared)
            if note:
                field_col.caption(note)
            return declared
        declared = self._time_unit(field_col, field_key, chosen)
        self.units[unit_key(field_key)] = declared
        if field_key == "duration":
            _duration_samples(field_col, self.df, chosen, declared)
        return declared

    def box_format(self, spec: dict[str, Any]) -> str:
        """The box's heading, its format radio, and the row its four
        sub-fields will render into.

        The description sits on the heading's hover, like every other
        explanation on this page, and the row is reserved *here*
        because `_assemble_mapping` calls this immediately before picking
        the four sub-fields — so by the time they ask `_row` for a cell,
        there is one waiting.
        """
        fmt_key = f"{self.prefix}_box_format"
        _seed_box_format_key(fmt_key, self.proposed)
        box_host = self.hosts["main"]
        # The box's row ends the grid row before it: a field after the box
        # starts a row below it, not in a gap above it.
        self.grids.pop(id(box_host), None)
        # Title, format radio and the four coordinate selects on **one**
        # line: stacked, they would cost three lines for one field, and the
        # radio would look like a heading for the row beneath rather than
        # the switch that chooses what it holds.
        #
        # The row can be sized before the radio returns because every format
        # in `_BOX_SUBFIELDS` has exactly four sub-fields; only their
        # *names* differ. `_BOX_ROW_W` gives the head enough room for
        # "Word box *" plus both radio options on one line.
        head = box_host
        if self.stacked:
            cells = box_host.columns(_BOX_ROW_W, gap=LABEL_GAP)
            head = cells[0]
            self.box_cells = list(cells[1:])
            self.box_used = 0
        _box_title(head, spec)
        # `st.radio` cannot disable one option, so a locked format
        # disables the whole radio and says why under it.
        lock = self.form.get("box_format_lock")
        chosen = self.editor.draw(
            head.radio,
            "Coordinate format",
            options=list(_BOX_SUBFIELDS),
            key=fmt_key,
            horizontal=True,
            label_visibility="collapsed",
            disabled=lock is not None,
            help=lock,
        )
        if lock is not None:
            head.caption(lock)
            return BOX_FORMAT_ORIGIN
        # A radio with options and no ``index=None`` always has one chosen.
        assert chosen is not None
        return chosen

    def multi(self, spec: dict[str, Any], default: object, label: str) -> list[str]:
        """One multi-column field (an id built from several columns)."""
        state_key = f"{self.prefix}_{spec['key']}"
        proposed_default = _seed_multi_key(state_key, default, self.df)
        field_col, note_col = self._row(spec["key"], label, spec.get("help"))
        # A keyed cell, like `pick`'s, so `_emit_field_tints`
        # has something to colour when this required field is left empty.
        cell_key = f"{self.prefix}_{spec['key']}_cell"
        field_col = field_col.container(key=cell_key)
        chosen_cols = self.editor.draw(
            field_col.multiselect,
            label,
            # The same widened list `pick` uses (`self.options`), not
            # `df.columns` again: Trial ID is the one field every dataset
            # composes, and it is a `multi: True` field precisely so several
            # raw columns can be joined into one id — the composable columns
            # are exactly the ones a narrowed parse is most likely to have
            # left out.
            options=self.options,
            format_func=self.labels.__getitem__,
            vocabulary=self.vocabulary,
            key=state_key,
            help=spec.get("help"),
            label_visibility="collapsed",
            # The single-column fields beside it read "Not mapped" when empty.
            placeholder=UNMAPPED_PLACEHOLDER,
            select_all=False,  # an id is a few columns, never all
            on_change=partial(mark_field_touched, state_key),
        )
        # The same amber / ✨-confirm / red rule the selects get
        # (red when required and empty after an add was attempted).
        state = multi_field_flag(
            note_col,
            state_key=state_key,
            cell_key=cell_key,
            chosen=list(chosen_cols),
            default=self._flag_default(spec["key"], proposed_default),
            required=spec["key"] in self.required_keys,
            detected_label=self.detected_label,
            saved=self.proposal_saved,
            preview=value_preview_tip(self.df, spec["key"], list(chosen_cols)),
        )
        if state:
            self.tint_cells.setdefault(state, []).append(cell_key)
        return list(chosen_cols)

    def _flag_default(self, field_key: str, proposed_default: list[str]) -> list[str]:
        """The columns a multi-column field's flag compares the pick with."""
        if not self.proposal_saved:
            return proposed_default
        saved = self.baseline.get(field_key)
        parts = saved if isinstance(saved, (list, tuple)) else [saved]
        return [c for c in parts if c is not None and c in self.df.columns]


def _box_title(head: DeltaGenerator, spec: dict[str, Any]) -> None:
    """The word box's heading, its description on hover."""
    star = " *" if spec.get("required") else ""
    title = html.escape(plain(spec["label"]) + star)
    if spec.get("help"):
        tip = tooltip(spec["label"], spec["help"])
        head.markdown(
            f'<div class="sps-box-title"><span class="sps-fhelp" '
            f'data-tip="{tip}" aria-label="{tip}">{title}</span></div>',
            unsafe_allow_html=True,
        )
    else:
        head.markdown(
            f'<div class="sps-box-title">{title}</div>',
            unsafe_allow_html=True,
        )


class MultiFieldFlag(TypedDict, total=False):
    """The keywords of :func:`multi_field_flag` after its host."""

    #: The multiselect's session key, which a confirm marks touched.
    state_key: Required[str]
    #: The key of the cell the multiselect sits in, which the tint targets.
    cell_key: Required[str]
    chosen: Required[list[Any]]
    #: The columns detection proposed.
    default: Required[list[Any]]
    required: Required[bool]
    detected_label: str
    #: ``default`` is the dataset's saved mapping, not a guess.
    saved: bool
    #: The picked columns' value preview (`value_preview_tip`).
    preview: str


_MULTI_FIELD_FLAG_REQUIRED = ("state_key", "cell_key", "chosen", "default", "required")


def multi_field_flag(flag_host: DeltaGenerator, **field: Unpack[MultiFieldFlag]) -> str:
    """The ✨ flag of a *multi-column* picker, and its tint state.

    The identity pickers (Trial / Participant / Text ID) are multiselects, not
    single selects (`_MappingFormRun.pick`); this gives them the same rule, so an auto-detected id does
    not read like one somebody has checked: the columns detection proposed,
    untouched, are amber with a ✨ **button** that approves them; picking clears
    the amber; clearing goes neutral (or red once an add is attempted, for a
    required one). Returns the
    `_FIELD_TINT` state for the caller to paint (`mark_cells`)."""
    check_keywords(
        field,
        MultiFieldFlag,
        _MULTI_FIELD_FLAG_REQUIRED,
        "multi_field_flag",
    )
    chosen, default = field["chosen"], field["default"]
    state_key = field["state_key"]
    claim = _FieldClaim(
        chosen=" + ".join(chosen) if chosen else None,
        default=" + ".join(default) if default else None,
        is_required=field["required"],
        attempted=bool(st.session_state.get(ADD_ATTEMPTED_KEY)),
        touched=state_key in st.session_state.get(TOUCHED_FIELDS_KEY, ()),
        saved=field.get("saved", False),
    )
    state, hover = _field_state(claim, field.get("detected_label", "auto-detected"))
    _render_field_flag(
        flag_host,
        _FieldFlag(
            state=state,
            hover=hover,
            preview=field.get("preview", ""),
            confirm_label="Confirm the detected columns",
            confirm_help=f"{hover}. Click to confirm and clear the mark.",
            cell_key=field["cell_key"],
            state_key=state_key,
        ),
    )
    return state


def wrong_column_caption(
    df: pd.DataFrame, field_key: str, column: object, *, fixations: bool
) -> str:
    """The note drawn under a numeric field whose column is mostly not numbers.

    The same count and advice as the warning above ✅ Add dataset
    (`data.numeric_parse_issues`), at the field to change, from the same
    reading of the column (`data.column_parse`, kept per frame and column).
    ``""`` for a field that is not numeric, an unmapped one, or a column that
    reads as numbers.
    """
    if field_key not in NUMERIC_SCHEMA_FIELDS or not isinstance(column, str):
        return ""
    if column not in df.columns or pd.api.types.is_numeric_dtype(df[column]):
        return ""
    return wrong_column_note(
        df,
        column,
        field_key,
        fixations=fixations,
        fingerprint=frame_fingerprint(df),
    )


def value_preview_tip(
    df: pd.DataFrame | None,
    field_key: str,
    column: str | list[str] | None,
    declared: str | None = None,
) -> str:
    """`data.mapping_value_preview` for a picked column, as a tooltip line;
    ``declared`` is a time column's declared unit."""
    if column in (None, NONE_OPTION, "", []):
        return ""
    preview = (
        time_value_preview(df, column, declared)
        if declared and isinstance(column, str)
        else mapping_value_preview(df, field_key, column)
    )
    return f"Values: {preview}" if preview else ""


class _FieldFlag(NamedTuple):
    """One mapping row's ✨ flag: its state and hover (`_field_state`), the
    value preview, the confirm button's label and help, and the keys of the
    row's cell and its value."""

    state: str
    hover: str
    preview: str
    confirm_label: str
    confirm_help: str
    cell_key: str
    state_key: str


def _render_field_flag(host: DeltaGenerator, flag: _FieldFlag) -> None:
    """A mapping row's ✨ flag, in the slot beside its title.

    The ✨ is a **button** while the row is amber and an icon whose tooltip
    says what detection found otherwise. A few of the mapped column's values —
    and what the app reads them as — ride on the same tooltip, so the slot holds
    one glyph and every title line stays one line tall. A field with no ✨ has
    no value preview of its own: the upload's *Preview the first rows* shows
    every column.
    """
    hover, preview = flag.hover, flag.preview
    cell_key = flag.cell_key
    if flag.state == "auto":
        host.button(
            # Named for screen readers; only the ✨ shows.
            f"{ICONS['auto_detected']} {spoken(flag.confirm_label)}",
            wrap=True,
            key=f"{cell_key}_confirm",
            help=flag.confirm_help + (f"\n\n{preview}" if preview else ""),
            on_click=mark_field_touched,
            args=(flag.state_key,),
        )
        return
    if not hover:
        return
    # On the rail's CSS hover (`.sps-fhelp`, 120 ms) rather than the
    # browser's ~1 s native one.
    tip = tooltip(hover, preview)
    host.markdown(
        f'<span class="sps-map-flag sps-fhelp" tabindex="0" data-tip="{tip}" '
        f'aria-label="{tip}">{icon_html("auto_detected")}</span>',
        unsafe_allow_html=True,
    )


def mark_cells(cells_by_state: dict[str, Any]) -> None:
    """Paint mapping cells built outside `column_mapping_ui` —
    ``{state: [cell_key, …]}``, the same states and `<style>` block."""
    _emit_field_tints(
        {
            state: [str(k) for k in keys]
            for state, keys in cells_by_state.items()
            if keys
        }
    )


def _emit_field_tints(tint_cells: dict[str, list[str]]) -> None:
    """One <style> block tinting each mapping cell by its state.

    Written after the rows because a cell's state is only known once its widget
    has returned a value. Targets the box inside the select, not the Streamlit
    wrapper, so the colour lands on the box the user is looking at and not on
    the whole row.
    """
    rules = []
    for state, keys in tint_cells.items():
        tint = _FIELD_TINT.get(state)
        if not tint or not keys:
            continue
        # The painted node, checked against the live DOM: a selectbox
        # and a multiselect have the *same* shape —
        # `[data-testid="stSelectbox"|"stMultiSelect"] > div > div` is the box
        # carrying the background, and everything above it is transparent.
        # `!important` because the theme paints that node through an emotion
        # class that outranks a plain class selector.
        #
        # Don't target `[data-baseweb="select"]`: it matches **nothing** in this
        # Streamlit version. A `stSelectbox` fallback beside it would hide that by
        # tinting selectboxes anyway, while multiselects (Trial ID, the one
        # required one) silently never coloured.
        selector = ", ".join(
            f".st-key-{key} [data-testid='stSelectbox'] > div > div, "
            f".st-key-{key} [data-testid='stMultiSelect'] > div > div"
            for key in keys
        )
        rules.append(f"{selector} {{ background-color: {tint} !important; }}")
    if rules:
        st.markdown(f"<style>{''.join(rules)}</style>", unsafe_allow_html=True)
