"""The trial annotations' screens: the per-trial editor on 🗺️ Scanpath →
Annotations, and 🗂️ Data → **Annotations** (the dataset's table, its export,
import review and delete).

The annotations themselves — the store, its swap between datasets and the file
format — live in :mod:`scanpath_studio.annotations`; this module only draws
them and writes edits back through it.
"""

from __future__ import annotations

import html
import json
from collections.abc import Iterable, Mapping, Sequence
from functools import partial
from typing import TYPE_CHECKING, Any, cast

import pandas as pd
import streamlit as st

from .annotations import (
    FLAGS_FIELD,
    OWNER_KEY,
    RECEIPT_KEY,
    WIDGET_PREFIX,
    AnnotationsFileError,
    Entry,
    Key,
    deserialize,
    drop_records,
    file_dataset,
    get_entry,
    known_tags,
    live_store,
    merge_records,
    records_in,
    records_to_store,
    reseed_editors,
    serialize,
    set_entry,
    store_to_records,
    trial_set,
)
from .constants import upload_limit_mb
from .fields import PANEL_LABEL_W, panel_field, row_label
from .icons import ICONS, md_literal

if TYPE_CHECKING:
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
    from . import context_menu
    from .constants import SUBTAB_ANNOTATIONS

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
    from . import context_menu
    from .readings import split_reading_key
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
                "**Whole trial** applies the annotation to every screen of this trial. "
                "**This screen** applies it only to the screen you are viewing."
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
        elif receipt:
            st.session_state.pop(RECEIPT_KEY, None)
        # `label | field` rows, so the five stacked controls fit under the
        # plot without scrolling. Unlike most of the rail's checkboxes, this one
        # is split too: here the label column is the row spine every other
        # field lines up on, and a native checkbox would put its box — not its
        # title — at that edge.
        star = panel_field(
            st,
            "checkbox",
            f"{ICONS['favorite']} Favorite (star this {unit})",
            display=f"{ICONS['favorite']} Favorite",
            key=star_key,
            help="Star this trial (with scope *This screen*, this screen only).",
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
        tags_help = "Select tags or add one."
        label_col, tags_col, add_col = st.columns(
            [PANEL_LABEL_W, 0.52, 0.28],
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
            label_visibility="collapsed",
            wrap=True,
            on_change=_save_entry_callback,
            args=save_args,
        )
        add_col.text_input(
            "Add a tag",
            key=newtag_key,
            placeholder="Add a new tag",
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
            "To export, import or delete this dataset's annotations, go to",
            width="content",
        )
        pointer.button(
            "Data Management → Annotations",
            icon=ICONS["view_data"],
            key="annotation_open_data_annotations",
            help="Open the Data Management page on its Annotations panel.",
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


def _import_dataset_annotations(
    uploader_key: str, trials: frozenset[tuple[str, str]], dataset_name: str = ""
) -> None:
    st.session_state.pop("_annotation_import_preview", None)
    st.session_state.pop("_open_annotation_dispute", None)
    st.session_state["_annotation_import_revision"] = (
        st.session_state.get("_annotation_import_revision", 0) + 1
    )
    upload = st.session_state.get(uploader_key)
    if upload is None:
        return
    try:
        text = upload.getvalue()
        notes: list[str] = []
        records = store_to_records(deserialize(text, notes=notes))
        incoming = {}
        _, skipped = merge_records(incoming, records, trials)
    except (UnicodeDecodeError, ValueError) as exc:
        # Nothing was merged yet, so the dataset's annotations are untouched,
        # and the fresh uploader key below lets another file be chosen.
        reason = f" ({exc})" if isinstance(exc, AnnotationsFileError) else ""
        st.session_state[_DATASET_NOTE_KEY] = (
            f"error:That file is not an annotations JSON file{reason}. "
            "Nothing was imported."
        )
        st.session_state[_DATASET_NONCE_KEY] = (
            int(st.session_state.get(_DATASET_NONCE_KEY, 0)) + 1
        )
        return
    st.session_state["_annotation_import_preview"] = (
        st.session_state.get(OWNER_KEY, dataset_name),
        incoming,
        skipped,
        file_dataset(text),
        *notes,
    )


def _open_disputed_reading(reading: Key) -> None:
    from .url_state import request_trial

    st.session_state["_open_annotation_dispute"] = reading
    request_trial(*reading[:2], screen_id=reading[2] if len(reading) == 3 else None)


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
    current, incoming = live_store().get(key), preview[1].get(key)
    if not current or not incoming or current == incoming:
        return
    scope = "Whole trial" if len(key) == 2 else f"Screen {key[2]}"
    host.markdown(f"**{md_literal(scope)} · differing annotations**")
    host.table(pd.DataFrame([current, incoming], index=["Current", "Incoming"]))
    from .app import open_dataset_panel

    host.button(
        "Return to annotation import",
        on_click=open_dataset_panel,
        args=("Annotations",),
        key="annotation_return_to_import",
    )


def _review_import(dataset_name: str, open_trials: frozenset[tuple[str, str]]) -> None:
    preview = st.session_state.get("_annotation_import_preview")
    if not preview or preview[0] != st.session_state.get(OWNER_KEY, dataset_name):
        return
    _, incoming, skipped, source, *notes = preview
    current = live_store()
    disagreements = [k for k in incoming if k in current and current[k] != incoming[k]]
    new = sum(k not in current for k in incoming)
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
        rows = []
        for k in disagreements:
            pid, tid, *part = k
            rows.append(
                dict(
                    participant_id=pid,
                    trial_id=tid,
                    screen_id=part[0] if part else None,
                    current=current[k],
                    incoming=incoming[k],
                )
            )
        st.dataframe(pd.DataFrame(rows), hide_index=True)
        st.download_button(
            "Download disagreements",
            json.dumps(rows, ensure_ascii=False, indent=2),
            file_name="annotation_disagreements.json",
            mime="application/json",
        )
        available = [k for k in disagreements if k[:2] in open_trials]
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
            key: value
            for key, value in incoming.items()
            if key not in current or (replace and key in disagreements)
        }
        current.update(accepted)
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


def _delete_dataset_annotations(records: list[dict[str, object]]) -> None:
    removed = drop_records(live_store(), records)
    _refresh_dataset_widgets(f"Deleted {_plural(removed, 'annotation')}.")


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
            "Favorite": [r["star"] for r in records],
            "Tags": [r["tags"] for r in records],
            "Note": [r["note"] for r in records],
            "Flagged fixations": [
                list(cast("list[str]", r.get(FLAGS_FIELD) or [])) for r in records
            ],
            "In dataset": [
                (str(r["participant_id"]), str(r["trial_id"])) in trials
                for r in records
            ],
        }
    )
    if not frame["Screen"].astype(bool).any():
        frame = frame.drop(columns="Screen")
    if not frame["Flagged fixations"].astype(bool).any():
        frame = frame.drop(columns="Flagged fixations")
    if frame["In dataset"].all():
        frame = frame.drop(columns="In dataset")
    return frame


def _open_scanpath_annotations() -> None:
    """Request the Scanpath view on its Annotations subtab (an ``on_click``).

    Writes ``main_nav`` for `menu.render_nav` to reconcile, as
    `url_state.go_scanpath` does; a callback may not switch pages itself.
    """
    from .constants import SUBTAB_ANNOTATIONS, VIEW_SCANPATH

    st.session_state["main_nav"] = VIEW_SCANPATH
    st.session_state["single_subtab"] = SUBTAB_ANNOTATIONS


def render_dataset_annotations(
    trials: Iterable[tuple[object, object]],
    *,
    dataset_name: str,
    open_trials: Iterable[tuple[object, object]] | None = None,
    trial_labels: Mapping[str, str] | None = None,
) -> None:
    """🗂️ Data → **Annotations**: every annotation the open dataset holds.

    One table — participant, trial, favorite, tags, note — with **Export** (this
    dataset's annotations as JSON), **Import** (the same file, or the
    ``annotations.json`` of an Export bundle: entries on trials the dataset has
    are added, the rest are skipped)
    and **Delete**, for the rows ticked in the table. Annotations are still made
    per trial, on 🗺️ Scanpath → Annotations; this is where they are seen whole.

    The session store *is* the dataset's, so the table lists all of it —
    including any entry on a trial the dataset has not loaded: one made under
    another selection of a corpus' parts, or one an older recovery cache (from
    before annotations were per dataset) assigned here (:func:`restore_payload`).
    Those are flagged rather than hidden, so an entry is never out of reach:
    exported from here, it imports into the dataset it belongs to.

    ``open_trials`` — the trials the Scanpath picker can show, after the trial
    filters — gives each row an **Open** button (:func:`_open_annotation`);
    without it the table has none. ``trial_labels`` writes each trial as
    the trial picker does.
    """
    trials = trial_set(trials)
    records = store_to_records(live_store())
    note = st.session_state.pop(_DATASET_NOTE_KEY, None)
    if note and note.startswith("error:"):
        st.error(note.removeprefix("error:"), icon=ICONS["error"])
    elif note:
        st.success(note, icon=ICONS["confirm"])

    toolbar = st.container(
        key="dataset_annotations_toolbar",
        horizontal=True,
        vertical_alignment="center",
        gap="small",
    )
    toolbar.download_button(
        "Export",
        icon=ICONS["download"],
        data=serialize(records_to_store(records), dataset=dataset_name),
        file_name=f"{_file_slug(dataset_name)}_annotations.json",
        mime="application/json",
        key="dataset_annotations_export",
        disabled=not records,
        help="Download this dataset's annotations as a JSON file.",
    )
    with toolbar.popover("Import", icon=ICONS["upload"]):
        uploader_key = _dataset_widget_key("import")
        st.file_uploader(
            "Annotations file (JSON)",
            type=["json"],
            key=uploader_key,
            on_change=_import_dataset_annotations,
            args=(uploader_key, trials, dataset_name),
            max_upload_size=upload_limit_mb(),
        )
        st.caption(
            "Choose an annotations JSON file to compare its entries with this dataset."
        )
    _review_import(
        dataset_name, trials if open_trials is None else trial_set(open_trials)
    )
    delete_slot = toolbar.container(width="content")

    if not records:
        from scanpath_studio import ui_mode

        note = "No annotations on this dataset yet. Star a trial, add a tag or write a note."
        if ui_mode.is_simple():
            note += " Open **Scanpath View**, switch to **Full**, then choose **Annotations**."
        st.caption(note)
        # Full only: Essentials has no Annotations subtab to open.
        # `st`'s own container functions are its main DeltaGenerator's.
        main = cast("DeltaGenerator", st)
        ui_mode.advanced_only(main, "annotations_empty_open").button(
            "Open Scanpath → Annotations",
            icon=ICONS["view_scanpath"],
            key="annotations_empty_open",
            on_click=_open_scanpath_annotations,
        )
        return
    elsewhere = len(records) - len(records_in(live_store(), trials))
    if elsewhere:
        st.caption(
            f"{_plural(elsewhere, 'annotation')} here "
            f"{'is' if elsewhere == 1 else 'are'} on trials this dataset hasn't "
            "loaded (*In dataset* unticked). To move "
            f"{'it' if elsewhere == 1 else 'them'} to another dataset, "
            "**Export** here and **Import** there."
        )
    starred = [r for r in records if r.get("screen_id") is not None and r["star"]]
    subset = ""
    if starred and st.checkbox(
        f"Starred screens only ({len(starred)})",
        key="annotation_starred_screens",
        help="Show screen stars in this table. Export still includes all annotations.",
    ):
        records = starred
        subset = "_screens"
    frame = _annotations_frame(records, trials, trial_labels)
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
            args=(open_key, records, trials, trial_set(open_trials)),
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
            "Favorite": st.column_config.CheckboxColumn("Favorite", width="small"),
            "Tags": st.column_config.ListColumn("Tags"),
            "Flagged fixations": st.column_config.ListColumn(
                "Flagged fixations",
                help="Fixations flagged for review, by fixation ID.",
            ),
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
            args=(picked,),
        )


def _file_slug(name: str) -> str:
    slug = "".join(ch if ch.isalnum() else "_" for ch in str(name)).strip("_")
    return slug.lower() or "dataset"
