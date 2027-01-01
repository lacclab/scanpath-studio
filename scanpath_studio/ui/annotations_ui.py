"""The trial annotations' screens: the per-trial editor on 🗺️ Scanpath →
Annotations, and 🗂️ Data → **Annotations** (the dataset's table, its export,
import review and delete).

The annotations themselves — the store, its swap between datasets and the file
format — live in :mod:`scanpath_studio.dataio.annotations`; this module only draws
them and writes edits back through it.
"""

from __future__ import annotations

import html
import json
from collections.abc import Iterable, Mapping, Sequence
from functools import partial
from typing import TYPE_CHECKING, Any

import pandas as pd
import streamlit as st

from ..dataio.annotations import (
    OWNER_KEY,
    PARTS,
    RECEIPT_KEY,
    TRIALS,
    WIDGET_PREFIX,
    AnnotationsFileError,
    Entry,
    Key,
    Unit,
    annotate_items,
    apply_entries,
    dataset_units,
    deserialize,
    file_dataset,
    frame_csv,
    frame_entries,
    get_entry,
    has_trial_part,
    known_tags,
    live_store,
    read_csv,
    reading_key,
    reseed_editors,
    serialize,
    set_entry,
    store_to_frame,
    store_to_records,
    store_units,
    trial_set,
    write_units,
)
from ..dataio.data import PER_TRIAL_CACHE_ENTRIES, frame_fingerprint
from ..dataio.item_annotations import (
    FIXATIONS,
    ID_COLUMNS,
    WORDS,
    Change,
    Item,
    Mark,
    item_table,
)
from ..shared.constants import upload_limit_mb
from ..shared.icons import ICONS, md_literal
from .fields import PANEL_LABEL_W, panel_field, row_label

if TYPE_CHECKING:
    from io import BytesIO

    from streamlit.delta_generator import DeltaGenerator

# ---------------------------------------------------------------------------
# 🗺️ Scanpath → Annotations: the per-trial editor
# ---------------------------------------------------------------------------


#: The reading an editor writes — ``(participant_id, trial_id, screen_id or
#: None)`` — and its three widget keys (star, tags, note).
_Reading = tuple[str, str, str | None]
_EditorKeys = tuple[str, str, str]


def _tags(entry: Entry) -> list[str]:
    """An entry's tags (a normalized entry always holds a list)."""
    tags = entry.get("tags")
    return [str(tag) for tag in tags] if isinstance(tags, list) else []


def _add_tag_callback(
    tags_key: str, newtag_key: str, save_args: tuple[_Reading, _EditorKeys]
) -> None:
    """on_change for the 'add tag' input: append to the multiselect's state.

    Runs before the next rerun, so writing the multiselect's session_state here
    is allowed (the widget hasn't been instantiated yet that run). Saves the
    entry too, like every other editor field (see :func:`_save_entry_callback`)."""
    new_tag = str(st.session_state.get(newtag_key, "")).strip()
    if not new_tag:
        return
    current = list(st.session_state.get(tags_key, []))
    if new_tag not in current:
        st.session_state[tags_key] = current + [new_tag]
    st.session_state[newtag_key] = ""
    _save_entry_callback(*save_args)


def _save_entry_callback(reading: _Reading, keys: _EditorKeys) -> None:
    """Persist the editor's fields as soon as one changes, before the rerun.

    Widget callbacks run before the app body. Without this the picker reads the
    previous annotation store, then ``render_trial_annotations`` saves the new
    value later in the run — making the star marker appear one click behind the
    checkbox. And the run that switches dataset drops the editors'
    widget state in ``activate_dataset`` before any editor renders: a tag or a
    note saved only by the render body would be lost with it. Saved here, it is
    already in the outgoing dataset's store when the swap files that away.
    """
    participant_id, trial_id, screen_id = reading
    star_key, tags_key, note_key = keys
    entry = get_entry(participant_id, trial_id, screen_id)
    state = st.session_state
    set_entry(
        participant_id,
        trial_id,
        star=bool(state[star_key]) if star_key in state else bool(entry["star"]),
        tags=list(state[tags_key]) if tags_key in state else _tags(entry),
        note=str(state[note_key]) if note_key in state else str(entry["note"]),
        screen_id=screen_id,
    )
    scope = f"screen {screen_id}" if screen_id is not None else "whole trial"
    state[RECEIPT_KEY] = (
        state.get(OWNER_KEY),
        _receipt_reading(participant_id, trial_id, screen_id),
        f"Updated in this session for {participant_id} / {trial_id} ({scope}).",
    )


def _receipt_reading(
    participant_id: str, trial_id: str, screen_id: str | None
) -> tuple[str, str, str | None]:
    """The editor an edit receipt belongs to: its reading and its scope."""
    return (
        str(participant_id),
        str(trial_id),
        None if screen_id is None else str(screen_id),
    )


def widget_slug(
    participant_id: str, trial_id: str, screen_id: str | None = None
) -> str:
    """The per-trial editor's widget-key suffix: the store key, unambiguously.

    A JSON list keeps every id whole and writes the parent as ``null``.
    Joining the ids with ``__`` and writing the parent scope as the word
    ``parent`` would give ``("a__b", "c")`` and ``("a", "b__c")`` — or a
    trial's parent and its screen named ``parent`` — the same widget keys, so
    opening the one would seed its editor from the other's values and save
    them as its own.
    """
    ident = [str(participant_id), str(trial_id)]
    ident.append(None if screen_id is None else str(screen_id))
    return json.dumps(ident, ensure_ascii=False)


_SCOPE_SCREEN = "This screen"


def _scope_key(participant_id: str, trial_id: str) -> str:
    """The editor's *Annotation scope* radio for a trial with screens."""
    return f"{WIDGET_PREFIX}scope_{widget_slug(participant_id, trial_id)}"


def annotation_screen(
    participant_id: str, trial_id: str, screen_id: object
) -> str | None:
    """The screen the trial's annotations are written for: ``screen_id`` when
    the editor's scope is *This screen*, else ``None`` (the whole trial)."""
    if screen_id is None:
        return None
    scope = st.session_state.get(_scope_key(participant_id, trial_id))
    return str(screen_id) if scope == _SCOPE_SCREEN else None


def toggle_star(
    participant_id: str, trial_id: str, screen_id: str | None = None
) -> bool:
    """Star the trial (or only its ``screen_id``), or unstar it, keeping its
    tags and note. Returns the new state. The editor's checkbox is re-seeded
    from the store on its next run."""
    entry = get_entry(participant_id, trial_id, screen_id)
    starred = not entry["star"]
    set_entry(
        participant_id,
        trial_id,
        star=starred,
        tags=list(entry["tags"]),
        note=entry["note"],
        screen_id=screen_id,
    )
    slug = widget_slug(participant_id, trial_id, screen_id)
    st.session_state.pop(f"{WIDGET_PREFIX}star_{slug}", None)
    return starred


#: The right-click menu of the Scanpath view's trial picker.
TRIAL_MENU_KEY = "context_menu_trial"


def render_trial_menu(
    host: DeltaGenerator,
    picker_key: str,
    participant: object,
    trial: object,
    *,
    text: object = None,
    steps: Sequence[Any] = (),
) -> None:
    """The right-click menu of the trial picker keyed ``picker_key``, for the
    reading it shows: star it, tag it, copy its ids. ``steps`` are its ◀ ▶
    buttons' menus. Drawn every run (empty with no reading), so it keeps its
    place on the page."""
    from ..shared.constants import SUBTAB_ANNOTATIONS
    from . import context_menu

    menus: list[context_menu.Menu] = list(steps)
    if participant not in (None, "") and trial not in (None, ""):
        pid, tid = str(participant), str(trial)
        starred = bool(get_entry(pid, tid)["star"])
        menus.append(
            context_menu.Menu(
                picker_key,
                f"Trial {tid}",
                [
                    context_menu.Item(
                        "star",
                        "Unstar this trial" if starred else "Star this trial",
                        partial(toggle_star, pid, tid),
                    ),
                    context_menu.Item(
                        "annotations",
                        "Add a tag or note…",
                        partial(context_menu.open_subtab, SUBTAB_ANNOTATIONS),
                    ),
                    *_tag_items(pid, tid),
                    None,
                    *_narrow_items(pid, text),
                    None,
                    context_menu.copy_item("copy_trial", "Copy trial ID", tid),
                    context_menu.copy_item(
                        "copy_participant", "Copy participant ID", pid
                    ),
                ],
            )
        )
    context_menu.render(host, menus, key=TRIAL_MENU_KEY)


#: How many of a trial's tags its menu lists.
_MENU_TAGS = 4


def _tag_items(participant: str, trial: str) -> list[Any]:
    """Per tag of the trial (its first few): show only the trials with that
    tag, or take it off this trial."""
    from . import context_menu
    from .trial_filters_ui import keep_only

    items: list[Any] = []
    for tag in get_entry(participant, trial)["tags"][:_MENU_TAGS]:
        items.append(None)
        items.append(
            context_menu.Item(
                f"only_tag_{tag}",
                f"Show only trials tagged “{tag}”",
                partial(keep_only, "filter_req_tags", tag),
            )
        )
        items.append(
            context_menu.Item(
                f"untag_{tag}",
                f"Remove “{tag}” from this trial",
                partial(remove_tag, participant, trial, tag),
            )
        )
    return items


def remove_tag(participant_id: str, trial_id: str, tag: str) -> None:
    """Take ``tag`` off the trial, keeping its star, other tags and note. The
    editor's tag picker is re-seeded from the store on its next run."""
    entry = get_entry(participant_id, trial_id)
    set_entry(
        participant_id,
        trial_id,
        star=entry["star"],
        tags=[t for t in entry["tags"] if t != tag],
        note=entry["note"],
    )
    slug = widget_slug(participant_id, trial_id, None)
    st.session_state.pop(f"{WIDGET_PREFIX}tags_{slug}", None)


def _narrow_items(participant: str, text: object) -> list[Any]:
    """*Show only this participant's / this text's trials*, unless the pool
    already keeps only that one, or the list holds one participant only."""
    from ..dataio.readings import split_reading_key
    from . import context_menu
    from .trial_filters_ui import narrow_to, narrowed_to
    from .trial_picker import trial_options_snapshot_key

    options = st.session_state.get(trial_options_snapshot_key("single")) or []
    readers = {split_reading_key(option)[0] for option in options}
    if len(readers) < 2 and not narrowed_to("participant"):
        participant = ""
    items = []
    for what, value, label in (
        ("participant", participant, "Show only this participant’s trials"),
        ("text", text, "Show only this text’s trials"),
    ):
        if value in (None, "") or narrowed_to(what) == [str(value)]:
            continue
        items.append(
            context_menu.Item(
                f"only_{what}", label, partial(narrow_to, what, str(value))
            )
        )
    return items


def render_trial_annotations(
    participant_id: str,
    trial_id: str,
    *,
    screen_id: str | None = None,
    bare: bool = False,
) -> None:
    """Render the per-trial annotations (star / tags / notes).

    ``bare=True`` drops the expander wrapper so it can sit inside a subtab."""
    scoped_screen = None
    if screen_id is not None:
        scope_key = _scope_key(participant_id, trial_id)
        scope = panel_field(
            st,
            "radio",
            "Annotation scope",
            options=["Whole trial", _SCOPE_SCREEN],
            key=scope_key,
            horizontal=True,
            help=(
                "Whole-trial and screen annotations are separate. Switch scope "
                "to see or edit the other set."
            ),
        )
        if scope == _SCOPE_SCREEN:
            scoped_screen = str(screen_id)
    unit = "screen" if scoped_screen is not None else "trial"
    entry = get_entry(participant_id, trial_id, scoped_screen)
    slug = widget_slug(participant_id, trial_id, scoped_screen)
    star_key = f"{WIDGET_PREFIX}star_{slug}"
    tags_key = f"{WIDGET_PREFIX}tags_{slug}"
    note_key = f"{WIDGET_PREFIX}note_{slug}"
    newtag_key = f"{WIDGET_PREFIX}newtag_{slug}"
    save_args = (
        (participant_id, trial_id, scoped_screen),
        (star_key, tags_key, note_key),
    )

    # Seed widget state once from the store (re-seeds after a JSON import, which
    # clears these keys).
    st.session_state.setdefault(star_key, entry["star"])
    st.session_state.setdefault(tags_key, _tags(entry))
    st.session_state.setdefault(note_key, entry["note"])

    label = f"{ICONS['annotations']} Annotations" + (
        f" {ICONS['favorite']}" if entry["star"] else ""
    )
    if _tags(entry):
        label += f" · {', '.join(_tags(entry))}"
    container = st.container() if bare else st.expander(label, expanded=False)
    with container:
        # Said in the editor of the reading it is about, until another
        # reading's editor (or another scope's) is the one on screen.
        receipt = st.session_state.get(RECEIPT_KEY)
        reading = _receipt_reading(participant_id, trial_id, scoped_screen)
        if receipt and tuple(receipt[:2]) == (
            st.session_state.get(OWNER_KEY),
            reading,
        ):
            st.html(
                f'<p role="status" aria-live="polite">{html.escape(receipt[2])}</p>'
            )
        else:
            st.session_state.pop(RECEIPT_KEY, None)
            target = f"Participant **{md_literal(participant_id)}** · Trial **{md_literal(trial_id)}**"
            if scoped_screen is not None:
                st.caption(
                    f"{target} · Screen **{md_literal(scoped_screen)}** only. "
                    "Trial filters ignore screen annotations."
                )
            else:
                st.caption(
                    f"{target} · Changes apply to the whole trial in this session."
                )
        # `label | field` rows, so the five stacked controls fit under the
        # plot without scrolling. Unlike most of the rail's checkboxes, this one
        # is split too: here the label column is the row spine every other
        # field lines up on, and a native checkbox would put its box — not its
        # title — at that edge.
        star = panel_field(
            st,
            "checkbox",
            f"{ICONS['favorite']} Star this {unit}",
            display=f"{ICONS['favorite']} Star",
            key=star_key,
            help="Find it again with **Starred trials only** in the trial filter."
            if scoped_screen is None
            else "Marks this screen only. The trial filter uses whole-trial stars.",
            on_change=_save_entry_callback,
            args=save_args,
        )
        # Options must include every currently-selected tag (incl. ones added
        # via the input) or st.multiselect raises.
        options = sorted(
            set(known_tags())
            | set(_tags(entry))
            | set(st.session_state.get(tags_key, []))
        )
        tags_help = "Reuse a tag from this dataset or type a new one and press Enter. Remove a tag with its ×."
        label_col, tags_col, add_col = st.columns(
            [PANEL_LABEL_W, 0.48, 0.32],
            gap="xsmall",
            vertical_alignment="center",
        )
        row_label(label_col, "Tags", tags_help)
        # Built directly in a column, so it does not go through
        # `fields.labeled` and needs its own `wrap` — a trial's tags are the
        # thing this row exists to show, and Streamlit would otherwise
        # scroll all but the first one or two out of sight.
        tags = tags_col.multiselect(
            "Tags",
            options=options,
            key=tags_key,
            help=tags_help,
            placeholder="Choose existing tags",
            label_visibility="collapsed",
            wrap=True,
            on_change=_save_entry_callback,
            args=save_args,
        )
        add_col.text_input(
            "Add a tag",
            key=newtag_key,
            placeholder="Type a tag and press Enter",
            on_change=_add_tag_callback,
            args=(tags_key, newtag_key, save_args),
            label_visibility="collapsed",
        )
        # Top-aligned: the box is ~100px tall, and a centred title would float
        # opposite the middle of an empty note rather than beside its first line.
        note = panel_field(
            st,
            "text_area",
            "Notes",
            align="top",
            key=note_key,
            placeholder=f"Researcher notes for this {unit}…",
            height=100,
            on_change=_save_entry_callback,
            args=save_args,
        )
        set_entry(
            participant_id,
            trial_id,
            star=star,
            tags=tags,
            note=note,
            screen_id=scoped_screen,
        )
        # The destination is a content-width button on the caption's row, not
        # a full-width one, so the sentence leads into it.
        from .app import open_dataset_panel

        pointer = st.container(
            key="annotation_data_pointer",
            horizontal=True,
            vertical_alignment="center",
            gap="xsmall",
        )
        pointer.caption(
            "Review, export or import annotations for this dataset",
            width="content",
        )
        pointer.button(
            "Data Management → Annotations",
            icon=ICONS["view_data"],
            key="annotation_open_data_annotations",
            help="Review annotated trials and screens, download a copy, import annotations or delete them.",
            on_click=open_dataset_panel,
            args=("Annotations",),
        )


# ---------------------------------------------------------------------------
# 🗂️ Data → Annotations
# ---------------------------------------------------------------------------

#: The dataset tab's widget keys. The nonce is bumped after an import or a
#: delete, which gives the uploader and the table fresh keys: an uploader keeps
#: its file (and would import it again on every rerun), and a table's row
#: selection is by position, so it would point at other rows once some are gone.
_DATASET_NONCE_KEY = "_dataset_annotations_nonce"
_DATASET_NOTE_KEY = "_dataset_annotations_note"


def _dataset_widget_key(name: str) -> str:
    return f"dataset_annotations_{name}_{st.session_state.get(_DATASET_NONCE_KEY, 0)}"


def _refresh_dataset_widgets(note: str) -> None:
    st.session_state[_DATASET_NONCE_KEY] = (
        int(st.session_state.get(_DATASET_NONCE_KEY, 0)) + 1
    )
    st.session_state[_DATASET_NOTE_KEY] = note
    reseed_editors(st.session_state)


def _plural(count: int, noun: str) -> str:
    return f"{count:,} {noun}{'' if count == 1 else 's'}"


def _uploaded_store(upload: BytesIO, notes: list[str]) -> tuple[dict[Key, Entry], Any]:
    """The annotations an uploaded file holds, and the dataset it names: the
    exported JSON, or a CSV of trials, fixations or words."""
    if str(getattr(upload, "name", "")).lower().endswith(".csv"):
        return apply_entries({}, frame_entries(read_csv(upload))), None
    text = upload.getvalue()
    return deserialize(text, notes=notes), file_dataset(text)


def _import_dataset_annotations(
    uploader_key: str,
    trials: frozenset[tuple[str, str]],
    dataset_name: str = "",
    frames: tuple[pd.DataFrame | None, pd.DataFrame | None] = (None, None),
) -> None:
    """Read the uploaded file for `_review_import`. ``frames`` are the
    dataset's words and fixations."""
    st.session_state.pop("_annotation_import_preview", None)
    st.session_state.pop("_open_annotation_dispute", None)
    st.session_state["_annotation_import_revision"] = (
        st.session_state.get("_annotation_import_revision", 0) + 1
    )
    upload = st.session_state.get(uploader_key)
    if upload is None:
        return
    try:
        notes: list[str] = []
        store, source = _uploaded_store(upload, notes)
        words, fixations = frames
        incoming, skipped = dataset_units(
            store, trials, words=words, fixations=fixations
        )
    except (UnicodeDecodeError, ValueError) as exc:
        # Nothing was merged yet, so the dataset's annotations are untouched,
        # and the fresh uploader key below lets another file be chosen.
        reason = f" ({exc})" if isinstance(exc, AnnotationsFileError) else ""
        st.session_state[_DATASET_NOTE_KEY] = (
            f"error:That file is not an annotations file{reason}. Nothing was imported."
        )
        st.session_state[_DATASET_NONCE_KEY] = (
            int(st.session_state.get(_DATASET_NONCE_KEY, 0)) + 1
        )
        return
    st.session_state["_annotation_import_preview"] = (
        st.session_state.get(OWNER_KEY, dataset_name),
        incoming,
        skipped,
        source,
        *notes,
    )


def _open_disputed_reading(reading: Key) -> None:
    from .url_state import request_trial

    st.session_state["_open_annotation_dispute"] = reading
    request_trial(*reading[:2], screen_id=reading[2] if len(reading) == 3 else None)


def _differing(
    incoming: Mapping[Unit, Entry | Mark], current: Mapping[Unit, Entry | Mark]
) -> list[Unit]:
    return [u for u in incoming if u in current and current[u] != incoming[u]]


def _unit_name(unit: Unit) -> str:
    """What an annotation is on, within its reading."""
    if unit.item is None:
        return "Whole trial" if len(unit.key) == 2 else f"Screen {unit.key[2]}"
    noun = "Fixation" if unit.part == FIXATIONS else "Word"
    eye = f" ({unit.item.eye})" if unit.item.eye else ""
    return f"{noun} {unit.item.id}{eye}"


def render_disputed_note(
    host: DeltaGenerator, participant: object, trial: object, screen: object
) -> None:
    """Both reviewers' entries for a reading explicitly opened from the import."""
    preview = st.session_state.get("_annotation_import_preview")
    key = st.session_state.get("_open_annotation_dispute")
    if not preview or preview[0] != st.session_state.get(OWNER_KEY) or not key:
        return
    if key[:2] != (str(participant), str(trial)) or (
        len(key) == 3 and key[2] != str(screen)
    ):
        return
    incoming = preview[1]
    current = store_units({key: entry} if (entry := live_store().get(key)) else {})
    differing = [u for u in _differing(incoming, current) if u.key == key]
    if not differing:
        return
    for unit in differing:
        host.markdown(f"**{md_literal(_unit_name(unit))} · differing annotations**")
        host.table(
            pd.DataFrame([current[unit], incoming[unit]], index=["Current", "Incoming"])
        )
    from .app import open_dataset_panel

    host.button(
        "Return to annotation import",
        on_click=open_dataset_panel,
        args=("Annotations",),
        key="annotation_return_to_import",
    )


def _dispute_row(
    unit: Unit, current: Entry | Mark, incoming: Entry | Mark
) -> dict[str, object]:
    pid, tid, *part = unit.key
    return {
        "participant_id": pid,
        "trial_id": tid,
        "screen_id": part[0] if part else None,
        "annotation": _unit_name(unit),
        "current": current,
        "incoming": incoming,
    }


def _review_import(dataset_name: str, open_trials: frozenset[tuple[str, str]]) -> None:
    preview = st.session_state.get("_annotation_import_preview")
    if not preview or preview[0] != st.session_state.get(OWNER_KEY, dataset_name):
        return
    _, incoming, skipped, source, *notes = preview
    current = store_units(live_store())
    disagreements = _differing(incoming, current)
    new = sum(unit not in current for unit in incoming)
    same = len(incoming) - len(disagreements) - new
    st.markdown("**Review annotation import**")
    for note in notes:
        st.warning(note, icon=ICONS["warning"])
    if source:
        st.caption(f"File exported from **{md_literal(source)}**.")
    st.caption(
        f"{new} new · {same} identical · {len(disagreements)} differing · {skipped} outside this dataset"
    )
    if disagreements:
        rows = [_dispute_row(u, current[u], incoming[u]) for u in disagreements]
        st.dataframe(pd.DataFrame(rows), hide_index=True)
        st.download_button(
            "Download disagreements",
            json.dumps(rows, ensure_ascii=False, indent=2),
            file_name="annotation_disagreements.json",
            mime="application/json",
        )
        available = [
            key
            for key in dict.fromkeys(unit.key for unit in disagreements)
            if key[:2] in open_trials
        ]
        if available:
            reading = st.selectbox(
                "Reading to inspect", available, format_func=lambda k: " / ".join(k)
            )
            st.button(
                "Open disputed reading",
                on_click=_open_disputed_reading,
                args=(reading,),
            )
        elif open_trials is not None:
            st.caption("The current trial filters hide these readings.")
    replace = bool(disagreements) and st.checkbox(
        "Replace differing annotations with the file's entries",
        key=_dataset_widget_key(
            f"replace_{st.session_state.get('_annotation_import_revision', 0)}"
        ),
    )
    apply, cancel = st.columns(2)
    if apply.button("Apply import", key=_dataset_widget_key("apply"), type="primary"):
        accepted = {
            unit: value
            for unit, value in incoming.items()
            if unit not in current or (replace and unit in disagreements)
        }
        write_units(live_store(), accepted)
        st.session_state.pop("_annotation_import_preview", None)
        _refresh_dataset_widgets(f"Imported {_plural(len(accepted), 'annotation')}.")
        st.rerun()
    if cancel.button("Cancel import", key=_dataset_widget_key("cancel")):
        st.session_state.pop("_annotation_import_preview", None)
        _refresh_dataset_widgets("Import canceled.")
        st.rerun()


#: Cell text of a row's **Open** button — `ButtonColumn` takes its label from
#: the cell value, as `corpus_tab._OPEN_TRIAL_LABEL` does.
_OPEN_LABEL = f"{ICONS['open']} Open"


def _open_annotation(
    click_key: str,
    records: list[dict[str, object]],
    trials: frozenset[tuple[str, str]],
    open_trials: frozenset[tuple[str, str]],
) -> None:
    """A row's **Open**: show its reading (and screen) in the Scanpath view.

    The click is a callback, so it parks the request with
    ``url_state.request_trial`` — the Corpus Analysis tables' hop. It opens
    only that exact reading: one the dataset hasn't loaded, or one the trial
    filters hide, is explained here instead, since the picker would otherwise
    land on another reader's trial of the same id or stay where it was.
    """
    click = st.session_state.get(click_key)
    row = click.get("row") if isinstance(click, dict) else None
    if row is None or not 0 <= row < len(records):
        return
    record = records[row]
    pid, tid = str(record["participant_id"]), str(record["trial_id"])
    where = f"participant **{pid}**, trial **{tid}**"
    if (pid, tid) not in trials:
        st.session_state[_DATASET_NOTE_KEY] = (
            f"error:Can't open {where}: this dataset hasn't loaded that trial."
        )
        return
    if (pid, tid) not in open_trials:
        st.session_state[_DATASET_NOTE_KEY] = (
            f"error:Can't open {where}: the trial filters hide it. Clear or "
            f"change the filters on {ICONS['view_scanpath']} **Scanpath View**, "
            "then open it again."
        )
        return
    # Imported at call time: `url_state` imports the controls, which import
    # this module.
    from .url_state import request_trial

    request_trial(pid, tid, screen_id=record.get("screen_id"))


def _delete_dataset_annotations(part: str, records: list[dict[str, Any]]) -> None:
    """Delete the picked rows' annotations: a reading's star, tags and note,
    or a fixation's or word's flag and tags."""
    for record in records:
        key = reading_key(
            record["participant_id"], record["trial_id"], record.get("screen_id")
        )
        if part == TRIALS:
            write_units(live_store(), {Unit(key): None})
        else:
            item = Item(record[ID_COLUMNS[part]], record.get("eye") or "")
            clear = Change(flagged=False, remove=tuple(record["tags"]))
            annotate_items(part, key, [item], clear)
    _refresh_dataset_widgets(f"Deleted {_plural(len(records), 'annotation')}.")


def _annotations_frame(
    records: list[dict[str, object]],
    trials: frozenset[tuple[str, str]],
    trial_labels: Mapping[str, str] | None = None,
) -> pd.DataFrame:
    """The Annotations table. ``trial_labels`` maps a trial id to the trial
    picker's label for it (one trial label everywhere)."""
    shown = trial_labels or {}
    frame = pd.DataFrame(
        {
            "Participant": [r["participant_id"] for r in records],
            "Trial": [
                shown.get(str(r["trial_id"]), str(r["trial_id"])) for r in records
            ],
            "Screen": [r.get("screen_id", "") for r in records],
            "Star": [r["star"] for r in records],
            "Tags": [r["tags"] for r in records],
            "Note": [r["note"] for r in records],
            "In dataset": [
                (str(r["participant_id"]), str(r["trial_id"])) in trials
                for r in records
            ],
        }
    )
    if not frame["Screen"].astype(bool).any():
        frame = frame.drop(columns="Screen")
    if frame["In dataset"].all():
        frame = frame.drop(columns="In dataset")
    return frame


#: An item table's columns by their heading on the Data page.
_ITEM_HEADINGS = {
    "fixation_id": "Fixation ID",
    "eye": "Eye",
    "word_id": "Word ID",
    "text": "Word",
    "flagged": "Flagged",
    "tags": "Tags",
    "order_in_trial": "#",
    "timestamp_ms": "Recorded timestamp (ms)",
    "duration_ms": "Duration (ms)",
    "x": "X",
    "y": "Y",
    "text_id": "Text",
}


def _items_frame(
    table: pd.DataFrame,
    trials: frozenset[tuple[str, str]],
    trial_labels: Mapping[str, str] | None = None,
) -> pd.DataFrame:
    """The Fixations or Words table, from `item_annotations.item_table`'s."""
    shown = trial_labels or {}
    trial_ids = table["trial_id"].astype(str)
    frame = pd.DataFrame(
        {
            "Participant": table["participant_id"],
            "Trial": [shown.get(trial, trial) for trial in trial_ids],
        }
    )
    if "screen_id" in table.columns:
        frame["Screen"] = table["screen_id"]
    for column, heading in _ITEM_HEADINGS.items():
        if column in table.columns and not table[column].isna().all():
            frame[heading] = table[column]
    inside = [p in trials for p in zip(table["participant_id"].astype(str), trial_ids)]
    if not all(inside):
        frame["In dataset"] = inside
    return frame


@st.cache_data(show_spinner=False, max_entries=PER_TRIAL_CACHE_ENTRIES)
def _c_item_table(
    kind: str,
    records: str,  # noqa: ARG001 — the store, in the cache key
    frames_key: object,  # noqa: ARG001 — the frames, in the cache key
    _store: dict[Key, Entry],
    _words: pd.DataFrame | None,
    _fixations: pd.DataFrame | None,
) -> pd.DataFrame:
    return item_table(_store, kind, words=_words, fixations=_fixations)


def _dataset_item_table(
    kind: str, words: pd.DataFrame | None, fixations: pd.DataFrame | None
) -> pd.DataFrame:
    """The open dataset's annotated fixations or words, one row each, with
    what its tables say about them; built once per edit."""
    frames = [None if f is None else frame_fingerprint(f) for f in (words, fixations)]
    store = live_store()
    records = json.dumps(store_to_records(store))
    return _c_item_table(kind, records, frames, store, words, fixations)


def _open_scanpath_annotations() -> None:
    """Request the Scanpath view on its Annotations subtab (an ``on_click``).

    Writes ``main_nav`` for `menu.render_nav` to reconcile, as
    `url_state.go_scanpath` does; a callback may not switch pages itself.
    """
    from ..shared.constants import SUBTAB_ANNOTATIONS, VIEW_SCANPATH
    from .context_menu import open_subtab

    st.session_state["main_nav"] = VIEW_SCANPATH
    open_subtab(SUBTAB_ANNOTATIONS)


def _render_export(
    host: DeltaGenerator,
    dataset_name: str,
    counts: Mapping[str, int],
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
) -> None:
    """**Export**: everything as the JSON file the app reads back, or one
    table as CSV, written when its button is pressed."""
    slug = _file_slug(dataset_name)
    # Read here: a download's callable runs outside the script run, where the
    # session's store is out of reach.
    store = dict(live_store())

    def table_csv(part: str) -> str:
        if part == TRIALS:
            screened = any(
                f is not None and "screen_id" in f.columns for f in (words, fixations)
            )
            return frame_csv(store_to_frame(store, screens=screened))
        return frame_csv(item_table(store, part, words=words, fixations=fixations))

    with host.popover("Export", icon=ICONS["download"]):
        st.download_button(
            "All annotations (JSON)",
            icon=ICONS["download"],
            data=serialize(live_store(), dataset=dataset_name),
            file_name=f"{slug}_annotations.json",
            mime="application/json",
            key="dataset_annotations_export",
            width="stretch",
            help="Every annotation of this dataset in one file.",
        )
        for part in PARTS:
            st.download_button(
                f"{part.capitalize()} (CSV)",
                icon=ICONS["download"],
                data=partial(table_csv, part),
                file_name=f"{slug}_{part}_annotations.csv",
                mime="text/csv",
                key=f"dataset_annotations_export_{part}",
                on_click="ignore",
                disabled=not counts[part],
                width="stretch",
                help=_CSV_HELP[part],
            )
        st.caption("**Import** reads each of these files back.")


_CSV_HELP = {
    TRIALS: "One row per trial with a star, tags or a note.",
    FIXATIONS: "One row per annotated fixation, with its IDs, flag and tags, and "
    "its position, onset, duration and word.",
    WORDS: "One row per annotated word, with its IDs, flag, tags and text.",
}


_NONE_YET = {
    TRIALS: "No trial has a star, tag or note yet.",
    FIXATIONS: "No fixation is annotated yet. Right-click one in the figure to "
    "flag or tag it.",
    WORDS: "No word is annotated yet. Right-click one in the figure to flag or tag it.",
}


def _render_import(
    host: DeltaGenerator,
    trials: frozenset[tuple[str, str]],
    dataset_name: str,
    frames: tuple[pd.DataFrame | None, pd.DataFrame | None],
) -> None:
    with host.popover("Import", icon=ICONS["upload"]):
        uploader_key = _dataset_widget_key("import")
        st.file_uploader(
            "Annotations file (JSON or CSV)",
            type=["json", "csv"],
            key=uploader_key,
            on_change=_import_dataset_annotations,
            args=(uploader_key, trials, dataset_name, frames),
            max_upload_size=upload_limit_mb(),
        )
        st.caption(
            "Choose a JSON or CSV file. You can review the matches before applying "
            "changes. A CSV needs participant_id and trial_id. For fixations or "
            "words, also include fixation_id or word_id."
        )


def _annotation_guidance(*, annotated: bool, filtered_out: bool) -> None:
    if annotated:
        st.caption(
            "Export all annotations as JSON or one table as CSV. "
            "Delete removes only the selected rows."
        )
    elif filtered_out:
        st.caption(
            "The current filters hide every trial. Clear them to choose a trial, "
            "or import an annotations file."
        )
    else:
        st.caption(
            "Star a trial, add a tag or write a note in Scanpath View. "
            "To flag or tag a fixation or word, right-click it in the figure."
        )


def _annotate_trial_button(host: DeltaGenerator) -> None:
    from .ui_mode import is_simple

    simple = is_simple()
    host.button(
        "Switch to Full and annotate a trial" if simple else "Annotate a trial",
        icon=ICONS["view_scanpath"],
        key="annotations_empty_open",
        help=(
            "Open the trial’s annotation editor in Scanpath View. "
            "You can switch back to Essentials there."
            if simple
            else None
        ),
        on_click=_open_scanpath_annotations,
    )


def render_dataset_annotations(
    trials: Iterable[tuple[object, object]],
    *,
    dataset_name: str,
    open_trials: Iterable[tuple[object, object]] | None = None,
    trial_labels: Mapping[str, str] | None = None,
    words: pd.DataFrame | None = None,
    fixations: pd.DataFrame | None = None,
) -> None:
    """🗂️ Data → **Annotations**: every annotation the open dataset holds.

    A table each for the annotated trials (star, tags, note), fixations
    and words (flag, tags), with **Export** (all of them as JSON, or a table
    as CSV), **Import** (any of those files, or the ``annotations.json`` of an
    Export bundle: entries on trials, fixations and words the dataset has are
    added, the rest are skipped)
    and **Delete**, for the rows ticked in the table. Annotations are still made
    on the Scanpath view; this is where they are seen whole.

    The session store *is* the dataset's, so the table lists all of it —
    including any entry on a trial the dataset has not loaded: one made under
    another selection of a corpus' parts, or one an older recovery cache (from
    before annotations were per dataset) assigned here (:func:`restore_payload`).
    Those are flagged rather than hidden, so an entry is never out of reach:
    exported from here, it imports into the dataset it belongs to.

    ``open_trials`` — the trials the Scanpath picker can show, after the trial
    filters — gives each row an **Open** button (:func:`_open_annotation`);
    without it the table has none. ``trial_labels`` writes each trial as
    the trial picker does. ``words`` and ``fixations`` are the dataset's whole
    tables, which describe each annotated item and check an imported one.
    """
    trials = trial_set(trials)
    store = live_store()
    units = store_units(store)
    counts = {part: sum(unit.part == part for unit in units) for part in PARTS}
    note = st.session_state.pop(_DATASET_NOTE_KEY, None)
    if note and note.startswith("error:"):
        st.error(note.removeprefix("error:"), icon=ICONS["error"])
    elif note:
        st.success(note, icon=ICONS["confirm"])

    available = trials if open_trials is None else trial_set(open_trials)
    _annotation_guidance(
        annotated=bool(units), filtered_out=bool(trials) and not available
    )
    toolbar = st.container(
        key="dataset_annotations_toolbar",
        horizontal=True,
        vertical_alignment="center",
        gap="small",
    )
    if units:
        _render_export(toolbar, dataset_name, counts, words, fixations)
    elif available:
        _annotate_trial_button(toolbar)
    _render_import(toolbar, trials, dataset_name, (words, fixations))
    _review_import(dataset_name, available)

    if not units:
        return
    delete_slot = toolbar.container(width="content")
    elsewhere = sum(unit.key[:2] not in trials for unit in units)
    if elsewhere:
        st.caption(
            f"{_plural(elsewhere, 'annotation')} here "
            f"{'is' if elsewhere == 1 else 'are'} on trials this dataset hasn't "
            "loaded (*In dataset* unticked). To move "
            f"{'it' if elsewhere == 1 else 'them'} to another dataset, "
            "**Export** here and **Import** there."
        )
    part = _part_field(counts)
    if not counts[part]:
        st.caption(_NONE_YET[part])
        return
    if part == TRIALS:
        own = {key: entry for key, entry in store.items() if has_trial_part(entry)}
        records = store_to_records(own)
        records, subset = _starred_screens(records)
        frame = _annotations_frame(records, trials, trial_labels)
    else:
        table = _dataset_item_table(part, words, fixations)
        records = _item_records(table)
        frame, subset = _items_frame(table, trials, trial_labels), f"_{part}"
    _render_annotations_table(
        frame,
        records,
        delete_slot,
        part=part,
        subset=subset,
        trials=trials,
        open_trials=available if open_trials is not None else None,
    )


def _item_records(table: pd.DataFrame) -> list[dict[str, Any]]:
    """An item table's rows, for the buttons that act on them."""
    known = table.astype(object).where(table.notna(), None)
    return [
        {str(column): value for column, value in row.items()}
        for row in known.to_dict("records")
    ]


#: The Data page's choice of annotations table.
_PART_KEY = "dataset_annotations_part"


def _part_field(counts: Mapping[str, int]) -> str:
    """Trials, Fixations or Words: the table shown, at first the first one
    with an annotation."""
    st.session_state.setdefault(_PART_KEY, next(part for part in PARTS if counts[part]))
    chosen = st.segmented_control(
        "Annotations on",
        options=PARTS,
        format_func=lambda part: f"{part.capitalize()} ({counts[part]:,})",
        key=_PART_KEY,
        required=True,
        label_visibility="collapsed",
    )
    return str(chosen)


def _starred_screens(
    records: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], str]:
    """The trials table's records, narrowed to starred screens on request, and
    the suffix of the table's key."""
    starred = [r for r in records if r.get("screen_id") is not None and r["star"]]
    if starred and st.checkbox(
        f"Starred screens only ({len(starred)})",
        key="annotation_starred_screens",
        help="Show screen stars in this table. Export still includes all annotations.",
    ):
        return starred, "_screens"
    return records, ""


def _render_annotations_table(
    frame: pd.DataFrame,
    records: list[dict[str, Any]],
    delete_slot: DeltaGenerator,
    *,
    part: str,
    subset: str,
    trials: frozenset[tuple[str, str]],
    open_trials: frozenset[tuple[str, str]] | None,
) -> None:
    """One annotations table, with its rows' **Open** and **Delete**."""
    column_config = {}
    if open_trials is not None:
        frame.insert(0, "Open", _OPEN_LABEL)
        open_key = _dataset_widget_key("open" + subset)
        column_config["Open"] = st.column_config.ButtonColumn(
            "",
            type="tertiary",
            width="small",
            help="Open this trial in the Scanpath View, on its screen for a "
            "screen annotation.",
            on_click=_open_annotation,
            args=(open_key, records, trials, open_trials),
            key=open_key,
        )
    event = st.dataframe(
        frame,
        hide_index=True,
        width="stretch",
        on_select="rerun",
        selection_mode="multi-row",
        key=_dataset_widget_key("table" + subset),
        column_config={
            **column_config,
            "Star": st.column_config.CheckboxColumn("Star", width="small"),
            "Flagged": st.column_config.CheckboxColumn("Flagged", width="small"),
            "Tags": st.column_config.ListColumn("Tags"),
            "Note": st.column_config.TextColumn("Note", width="large"),
            "In dataset": st.column_config.CheckboxColumn(
                "In dataset",
                width="small",
                help="Whether this dataset has the annotated trial.",
            ),
        },
    )
    picked = [records[i] for i in event.selection.rows if i < len(records)]
    with delete_slot.popover(
        f"Delete ({len(picked)})" if picked else "Delete",
        icon=ICONS["delete"],
        disabled=not picked,
        help="Tick rows in the table to delete them.",
        # A fresh one after each delete, so it does not stay open on no rows.
        key=_dataset_widget_key("delete"),
    ):
        st.write(
            f"Delete {_plural(len(picked), 'annotation')}? This cannot be undone. "
            "**Export** first to keep a copy."
        )
        st.button(
            "Delete",
            icon=ICONS["delete"],
            key="dataset_annotations_delete",
            type="primary",
            on_click=_delete_dataset_annotations,
            args=(part, picked),
        )


def _file_slug(name: str) -> str:
    slug = "".join(ch if ch.isalnum() else "_" for ch in str(name)).strip("_")
    return slug.lower() or "dataset"
