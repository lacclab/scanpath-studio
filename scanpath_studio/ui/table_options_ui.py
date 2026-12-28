"""The controls that say how a table's files are written and how its rows are
cleaned, shared by the add screen and ✏️ Edit dataset.

*File format* sits under an upload box: the separator, the encoding and
whether the first row names the columns (`text_files.TextFormat`), over the
first rows as they are then read. *Missing-value codes* and *Remove repeated
rows* are settings of the table's column mapping (`table_cleaning`), and
`check_rows` says beside the mapping what they find.

Each control edits ``<prefix>_<setting>``, beside the mapping's own keys, so a
setup file and *Start from* carry it.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from functools import partial
from typing import TYPE_CHECKING, Any, NamedTuple

import pandas as pd
import streamlit as st

from ..dataio.data import (
    FrameKey,
    assign_derived,
    frame_cache,
    frame_fingerprint,
    read_table_sample,
)
from ..dataio.data_fields import (
    DELIMITER_KEY,
    DROP_REPEATED_KEY,
    ENCODING_KEY,
    HEADER_KEY,
    MISSING_CODES_KEY,
    TableKind,
    TableName,
    column_fields,
)
from ..dataio.table_cleaning import (
    COMMON_CODES,
    SuspectedCode,
    as_setting,
    clean,
    code_text,
    coded_cells,
    missing_codes,
    repeated_note,
    repeated_rows,
    suspected_codes,
    without_codes,
)
from ..dataio.text_files import (
    DELIMITERS,
    ENCODINGS,
    TextFormat,
    detected_delimiter,
    encoding_label,
    holds_text,
    looks_like_data,
)
from ..shared.constants import plural
from ..shared.icons import ICONS, md_literal
from . import loading
from .mapping_ui import field_head, mapping_editor, upload_file_ids
from .widget_model import ModelMenu, dataset_owner, discard_editor_value

if TYPE_CHECKING:  # pragma: no cover - typing only
    from streamlit.delta_generator import DeltaGenerator
    from streamlit.runtime.uploaded_file_manager import UploadedFile

#: The rows the *File format* preview shows.
_PREVIEW_ROWS = 5


def set_option(prefix: str, key: str, value: object) -> None:
    """Set one of the table's settings from a button's callback."""
    state_key = f"{prefix}_{key}"
    # Retire the control drawn for the setting, so its last value cannot come
    # back over this one.
    discard_editor_value(state_key)
    st.session_state[state_key] = value


# --- how the files are written ------------------------------------------------


@st.cache_data(show_spinner=False, max_entries=32)
def _c_detected_delimiter(
    _uploaded: UploadedFile,
    file_key: tuple[Any, ...],  # noqa: ARG001 — the cache key
    form: TextFormat,
) -> str | None:
    try:
        return detected_delimiter(_uploaded, form)
    except (OSError, ValueError):  # the read itself says what is wrong
        return None


@st.cache_data(show_spinner=False, max_entries=32)
def _c_first_rows(
    _uploaded: UploadedFile,
    file_key: tuple[Any, ...],  # noqa: ARG001 — the cache key
    kind: TableName | None,
    form: TextFormat,
) -> pd.DataFrame:
    try:
        return read_table_sample(_uploaded, kind=kind, text_format=form).head(
            _PREVIEW_ROWS
        )
    except Exception:  # the upload box says why the file cannot be read
        return pd.DataFrame()


def _file_key(uploaded: UploadedFile) -> tuple[Any, ...]:
    return tuple(getattr(uploaded, name, None) for name in ("file_id", "name", "size"))


def _text_files(files: Sequence[UploadedFile]) -> list[UploadedFile]:
    return [f for f in files if holds_text(str(getattr(f, "name", "")))]


def file_format_menu(
    host: DeltaGenerator,
    prefix: str,
    files: Sequence[UploadedFile],
    *,
    kind: TableName | None,
    form: TextFormat | None,
) -> None:
    """The *File format* menu of an upload box holding text files; nothing for
    workbooks, Parquet and R files, which say how they are written. ``form`` is
    the format in force; ``None``, when a setting names none or the files wait to
    be read, shows no rows."""
    texts = _text_files(files)
    if not texts:
        return
    menu = host.popover(
        "File format",
        width="content",
        key=f"wiz_file_format_{prefix}",
    )
    menu.caption(
        "How the text files here are written. Change it when the first rows look wrong."
    )
    first = texts[0]
    detected = _c_detected_delimiter(
        first, _file_key(first), (form or TextFormat())._replace(delimiter=None)
    )
    automatic = "Automatic"
    if detected is not None and detected in DELIMITERS:
        automatic += f": {DELIMITERS[detected].lower()}"
    # Scoped to the files alone: the columns, which scope the mapping's own
    # pickers, are read after this menu is drawn, and change with it.
    editor = ModelMenu(owner=lambda: (*dataset_owner(), upload_file_ids(prefix)))
    delimiter_key = f"{prefix}_{DELIMITER_KEY}"
    editor.draw(
        menu.selectbox,
        "Columns are separated by",
        options=_choices(DELIMITERS, delimiter_key),
        format_func=lambda sep: DELIMITERS.get(sep, sep) or automatic,
        key=delimiter_key,
        help="Spaces: any number of spaces between two columns.",
    )
    encoding_key = f"{prefix}_{ENCODING_KEY}"
    editor.draw(
        menu.selectbox,
        "Text encoding",
        options=_choices(ENCODINGS, encoding_key),
        format_func=lambda codec: encoding_label(codec) if codec else "Automatic",
        key=encoding_key,
        help="Automatic reads UTF-8, and other files as Western European. "
        "Set it when letters look wrong.",
    )
    header_key = f"{prefix}_{HEADER_KEY}"
    if not isinstance(st.session_state.get(header_key), bool):
        st.session_state[header_key] = True
    editor.draw(
        menu.checkbox,
        "First row has the column names",
        key=header_key,
        help="Off: the first row is data, and the columns are named column_1, "
        "column_2 and so on.",
    )
    if form is None:
        return
    rows = _c_first_rows(first, _file_key(first), kind, form)
    if len(rows.columns):
        menu.caption(f"First rows of {md_literal(str(first.name))}:")
        menu.dataframe(rows, width="stretch", hide_index=True)


def _choices(offered: Iterable[str], key: str) -> list[str]:
    """A format setting's choices: ``""`` for working it out from the file,
    those ``offered``, and the setting's own value, since a setup file can name
    an encoding or a separator the list leaves out."""
    stored = str(st.session_state.get(key) or "")
    st.session_state[key] = stored
    return list(dict.fromkeys(["", *offered, stored]))


def file_format_hints(
    host: DeltaGenerator,
    prefix: str,
    files: Sequence[UploadedFile],
    *,
    columns: Sequence[Any],
    form: TextFormat,
) -> None:
    """Beside the upload, what suggests its *File format* is not the file's:
    column names that are numbers, or a single column."""
    if not _text_files(files):
        return
    if form.header and looks_like_data(columns):
        names = ", ".join(f"`{md_literal(str(c))}`" for c in list(columns)[:3])
        host.warning(
            f"The column names look like data ({names}). If the file has no row of "
            "column names, its first row is missing from the dataset."
        )
        host.button(
            "Read the first row as data",
            key=f"{prefix}_first_row_is_data",
            on_click=partial(set_option, prefix, HEADER_KEY, False),
        )
    elif len(columns) == 1 and form.delimiter is None:
        host.warning(
            "Only one column was found. If the file has more, set what separates "
            "them under **File format**."
        )


# --- how the rows are cleaned -------------------------------------------------


def cleaning_in_state(
    prefix: str, saved: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """The table's cleaning settings as its controls hold them, ``None`` for
    one that is off; ``saved`` is what a control not drawn yet starts from."""
    saved = saved or {}
    codes = st.session_state.get(
        f"{prefix}_{MISSING_CODES_KEY}", saved.get(MISSING_CODES_KEY)
    )
    drop = st.session_state.get(
        f"{prefix}_{DROP_REPEATED_KEY}", saved.get(DROP_REPEATED_KEY)
    )
    return {
        MISSING_CODES_KEY: as_setting(missing_codes_given(codes)) or None,
        DROP_REPEATED_KEY: True if drop is True else None,
    }


def cleaning_settings(schema: Mapping[str, Any]) -> dict[str, Any]:
    """The cleaning settings of ``schema`` alone."""
    keys = (MISSING_CODES_KEY, DROP_REPEATED_KEY)
    return {key: schema[key] for key in keys if key in schema}


def missing_codes_given(value: object) -> list[object]:
    """A stored *Missing-value codes* value as a list: a setup file may hold
    one number, or a string of them."""
    if value is None or value == "":
        return []
    if isinstance(value, str):
        return list(value.replace(",", " ").split())
    return list(value) if isinstance(value, (list, tuple)) else [value]


_CODES_HELP = (
    "Numbers the table writes for “no value”, such as -99. Every cell holding one "
    "is read as missing, in the number columns only: word text and participant, "
    "trial, text and screen IDs are left alone. Type a number to add your own."
)


def missing_codes_field(
    cell: DeltaGenerator, prefix: str, saved: Mapping[str, Any] | None = None
) -> None:
    """The *Missing-value codes* picker, in a mapping field's shape."""
    key = f"{prefix}_{MISSING_CODES_KEY}"
    # The control holds text, which is what a typed entry comes back as; an
    # entry that is no number goes.
    chosen = cleaning_in_state(prefix, saved)[MISSING_CODES_KEY] or []
    shown = [code_text(code) for code in chosen]
    if st.session_state.get(key) != shown:
        st.session_state[key] = shown
    options = list(dict.fromkeys([*map(code_text, COMMON_CODES[:4]), *shown]))
    field_head(cell, key, "Missing-value codes", _CODES_HELP)
    mapping_editor(prefix).draw(
        cell.multiselect,
        "Missing-value codes",
        options=options,
        key=key,
        help=_CODES_HELP,
        label_visibility="collapsed",
        placeholder="None",
        accept_new_options=True,
        select_all=False,
    )


_REPEATED_HELP = (
    "Leaves out each row that is the same as an earlier row of the table in every "
    "column the dataset reads. The first copy stays."
)


def repeated_rows_box(
    host: DeltaGenerator, prefix: str, saved: Mapping[str, Any] | None = None
) -> None:
    """The *Remove repeated rows* tick box."""
    key = f"{prefix}_{DROP_REPEATED_KEY}"
    if not isinstance(st.session_state.get(key), bool):
        on = cleaning_in_state(prefix, saved)[DROP_REPEATED_KEY]
        st.session_state[key] = on is True
    mapping_editor(prefix).draw(
        host.checkbox, "Remove repeated rows", key=key, help=_REPEATED_HELP
    )


class _CodeChecks(NamedTuple):
    """What a table's number columns hold in place of a value."""

    suspected: list[SuspectedCode]
    #: How many cells each code given empties.
    coded: dict[float, int]


class _CopyChecks(NamedTuple):
    """The rows that repeat an earlier one, and what they do to the dataset."""

    repeated: int
    certain: bool
    note: str


@st.cache_data(show_spinner=False, max_entries=16)
def _c_code_checks(
    _frame: pd.DataFrame,
    _schema: Mapping[str, Any],
    kind: str,
    source: FrameKey,  # noqa: ARG001 — the cache key
    schema_key: tuple[Any, ...],  # noqa: ARG001 — the cache key
) -> _CodeChecks:
    table = TableKind(kind)
    return _CodeChecks(
        suspected_codes(table, _frame, _schema), coded_cells(table, _frame, _schema)
    )


@st.cache_data(show_spinner=False, max_entries=16)
def _c_copy_checks(
    _frame: pd.DataFrame,
    _schema: Mapping[str, Any],
    kind: str,
    keep: tuple[Any, ...],
    source: FrameKey,  # noqa: ARG001 — the cache key
    schema_key: tuple[Any, ...],  # noqa: ARG001 — the cache key
) -> _CopyChecks:
    table = TableKind(kind)
    frame = without_codes(table, _frame, _schema)
    repeated = repeated_rows(table, frame, _schema, keep)
    return _CopyChecks(repeated.rows, repeated.certain, repeated_note(table, repeated))


def _schema_key(schema: Mapping[str, Any]) -> tuple[Any, ...]:
    return tuple(
        sorted(
            (k, tuple(v) if isinstance(v, (list, tuple)) else v)
            for k, v in schema.items()
        )
    )


def check_rows(
    host: DeltaGenerator,
    prefix: str,
    kind: TableKind,
    frame: pd.DataFrame,
    schema: dict[str, Any],
    *,
    keep: Collection[Any],
) -> pd.DataFrame:
    """Say in ``host`` what looks like a missing-value code and which rows
    repeat, with the control that cleans each; put the table's settings in
    ``schema``; and return ``frame`` cleaned under them."""
    schema.update({k: v for k, v in cleaning_in_state(prefix).items() if v})
    kept = tuple(sorted(keep, key=str))
    # Only the columns mapped and the codes given change what is found.
    looked = column_fields(schema)
    if codes := schema.get(MISSING_CODES_KEY):
        looked[MISSING_CODES_KEY] = codes
    source, looked_key = frame_fingerprint(frame), _schema_key(looked)
    with loading.spinner("Checking the rows…"):
        coded = _c_code_checks(frame, looked, str(kind), source, looked_key)
        checks = _c_copy_checks(frame, looked, str(kind), kept, source, looked_key)
    _say_codes(host, prefix, coded)
    drops = schema.get(DROP_REPEATED_KEY) is True
    if checks.certain and (checks.repeated or drops):
        if not drops:
            host.warning(checks.note)
        elif checks.repeated:
            host.caption(
                f"{ICONS['confirm']} {plural(checks.repeated, 'repeated row')} left out."
            )
        else:
            host.caption("No row repeats an earlier one.")
        repeated_rows_box(host, prefix)
    elif checks.note:
        host.warning(checks.note)
    return _cleaned(kind, frame, schema, kept)


def _say_codes(host: DeltaGenerator, prefix: str, checks: _CodeChecks) -> None:
    for code, count in checks.coded.items():
        text = code_text(code)
        host.caption(
            f"{ICONS['confirm']} {plural(count, 'cell')} with `{text}` read as missing."
            if count
            else f"No number column holds `{text}`."
        )
    for suspect in checks.suspected:
        text = code_text(suspect.code)
        host.warning(
            f"{suspect.describe()} looks like a code for a missing value. It is "
            "read as a real number now."
        )
        codes = [*map(code_text, checks.coded), text]
        host.button(
            f"Read {text} as missing",
            key=f"{prefix}_code_{text}",
            on_click=partial(set_option, prefix, MISSING_CODES_KEY, codes),
        )


def _cleaned(
    kind: TableKind, frame: pd.DataFrame, schema: dict[str, Any], keep: tuple[Any, ...]
) -> pd.DataFrame:
    """``frame`` cleaned under ``schema``, for the checks the screen makes; the
    conversion cleans the table as uploaded itself."""
    if not (missing_codes(schema) or schema.get(DROP_REPEATED_KEY) is True):
        return frame
    cleaning = {**column_fields(schema), **cleaning_settings(schema)}
    params = (str(kind), _schema_key(cleaning), keep)

    def build() -> pd.DataFrame:
        cleaned = clean(kind, frame, schema, keep).frame
        assign_derived(cleaned, "clean_table", frame, params)
        return cleaned

    return frame_cache(f"cleaned_{kind}", (frame_fingerprint(frame), params), build)
