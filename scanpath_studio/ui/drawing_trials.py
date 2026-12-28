"""Trials in the drawing editor. Only one trial owns the live editor at a time."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

import streamlit as st

from ..figures.authored_trials import AuthoredTrial
from ..figures.authoring import WORD_BOXES, default_events, unusable_event_rows
from ..shared.icons import ICONS, md_literal
from .crash_report import guarded

if TYPE_CHECKING:
    from streamlit.delta_generator import DeltaGenerator

BOOKS = "_author_trial_books"
#: Held while a draft changes. A click's run starts on its own thread before the
#: last one has stopped, and the two would write over each other's edits. Never
#: hold it across drawing or a session access of a run that can be stopped.
DRAFT_LOCK = threading.RLock()
_SAME = "Same passage, empty path"
_NEW = "New passage"
_COPY = "Copy passage and fixations"


@dataclass
class _Page:
    """The drawing and the local edits to restore when revisiting it."""

    trial: AuthoredTrial
    history: tuple[list[Any], list[Any]] = field(default_factory=lambda: ([], []))
    shared_passages: dict[str, str] = field(default_factory=dict)
    incomplete: bool | None = None

    def needs_position(self) -> bool:
        # Only a restored trial that hasn't been opened yet needs a layout.
        if self.incomplete is None:
            self.incomplete = self.trial.events.empty or bool(
                unusable_event_rows(self.trial.words(), self.trial.events)
            )
        return self.incomplete


@dataclass
class Drawing:
    """All the readings in one dataset, including unfinished ones."""

    pages: list[_Page]
    index: int = 0
    original_keys: set[tuple[str, str]] = field(default_factory=set)

    @classmethod
    def open(
        cls, source: str, trials: list[AuthoredTrial], *, saved: bool = False
    ) -> Drawing:
        drawing = cls([_Page(t) for t in trials])
        books = st.session_state.get(BOOKS, {})
        if saved:
            drawing.original_keys = {(t.participant_id, t.trial_id) for t in trials}
        elif source in books:
            drawing.original_keys = books[source].original_keys
        return drawing

    def changed_identity(self) -> bool:
        return not self.original_keys.issubset(
            {(t.participant_id, t.trial_id) for t in self.trials}
        )

    @property
    def current(self) -> AuthoredTrial:
        return self.pages[self.index].trial

    @property
    def trials(self) -> list[AuthoredTrial]:
        return [p.trial for p in self.pages]

    def update(self, source: str) -> None:
        """Capture the draft on screen, including edits submitted with a switch."""
        ss = st.session_state
        drafts = ss["_manual_scanpath_drafts"]
        histories = ss.setdefault("_author_history", {})
        with DRAFT_LOCK:
            page = self.pages[self.index]
            text, layout, events = drafts[source]
            trial = page.trial
            page.trial = replace(
                trial,
                text=text,
                layout=layout,
                events=events,
                text_id=self._text_id(page, text),
            )
            page.history = histories.setdefault(source, ([], []))
            page.incomplete = None

    def _text_id(self, page: _Page, text: str) -> str:
        """The text ID of ``page`` once its text is ``text``. An edit splits a
        passage it shares with other trials, and undoing it joins them again.
        Independently named texts can have identical wording."""
        trial = page.trial
        if text == trial.text:
            return trial.text_id
        others = {p.trial.text_id: p.trial.text for p in self.pages if p is not page}
        if trial.text_id in others:
            page.shared_passages[trial.text] = trial.text_id
        old_id = page.shared_passages.get(text)
        if old_id and others.get(old_id, text) == text:
            return old_id
        if trial.text_id in others:
            return self._new_id("authored-text-", set(others))
        return trial.text_id

    def activate(
        self, source: str, index: int, pages: list[_Page] | None = None
    ) -> None:
        """Install this drawing, open at a trial, before mounting fresh text, grid and canvas widgets.

        ``pages`` are the trials there are from now on, if one was added or
        removed. Every session access comes first: a click can cut the run short
        at one, and a half-made switch would save one trial's draft as another's."""
        ss = st.session_state
        drafts = ss.setdefault("_manual_scanpath_drafts", {})
        histories = ss.setdefault("_author_history", {})
        books = ss.setdefault(BOOKS, {})
        canvas = ss.get("_author_canvas")
        ss.pop("_author_editor_source", None)
        with DRAFT_LOCK:
            books[source] = self
            self.pages = pages or self.pages
            self.index = index
            page = self.pages[index]
            drafts[source] = (page.trial.text, page.trial.layout, page.trial.events)
            histories[source] = page.history
            if canvas is not None:
                # An edit still on its way is for the trial that was open.
                canvas.document += 1
                canvas.applied = 0

    def _new_id(self, prefix: str, used: set[str]) -> str:
        n = len(self.pages) + 1
        while f"{prefix}{n}" in used:
            n += 1
        return f"{prefix}{n}"

    def add(self, source: str, start: str, text: str, **details: str) -> None:
        """Open a new trial after the others, with ``details`` as its fields.

        A reused passage shares its text ID, never its mutable rows or history."""
        trial = self.current
        if start == _NEW:
            trial = replace(
                trial,
                text=text,
                layout={k: v for k, v in trial.layout.items() if k != WORD_BOXES},
                text_id=self._new_id(
                    "authored-text-", {t.text_id for t in self.trials}
                ),
            )
        trial = replace(
            trial,
            layout=dict(trial.layout),
            trial_id=self._new_id(
                "authored-",
                {t.trial_id for t in self.trials} | {k[1] for k in self.original_keys},
            ),
            events=trial.events.copy() if start == _COPY else default_events(),
            **details,
        )
        self.activate(source, len(self.pages), [*self.pages, _Page(trial)])

    def incomplete(self) -> list[str]:
        return [
            f"Trial {n}"
            for n, page in enumerate(self.pages, 1)
            if page.needs_position()
        ]

    def change(self, field_name: str, value: str) -> None:
        """Set one of the current trial's details, or raise ``ValueError`` with
        why it can't be that."""
        with DRAFT_LOCK:
            trial = replace(self.current, **{field_name: value})
            others = [p.trial for i, p in enumerate(self.pages) if i != self.index]
            if any(
                (t.participant_id, t.trial_id) == (trial.participant_id, trial.trial_id)
                for t in others
            ):
                raise ValueError("This participant already has a trial with that ID.")
            if any(t.text_id == trial.text_id and t.text != trial.text for t in others):
                raise ValueError(
                    f"Another trial's text already has the ID {trial.text_id}."
                )
            self.pages[self.index].trial = trial

    def label(self, index: int) -> str:
        t = self.pages[index].trial
        return " · ".join(
            filter(
                None,
                (
                    f"Trial {index + 1}",
                    t.trial_name,
                    t.participant_id
                    if t.participant_id != AuthoredTrial.participant_id
                    else "",
                    t.condition,
                ),
            )
        )


@st.dialog("Add trial")
@guarded()
def _add_trial(source: str, drawing: Drawing) -> None:
    start = st.selectbox("Starting point", [_SAME, _NEW, _COPY])
    text = (
        st.text_area("New passage", placeholder="Leave blank to draw without words.")
        if start == _NEW
        else ""
    )
    name = st.text_input(
        "Trial name", placeholder="Optional", max_chars=100, help=_NAME_HELP
    )
    left, right = st.columns(2)
    participant = left.text_input(
        "Participant ID",
        drawing.current.participant_id,
        required=True,
        help=_PARTICIPANT_HELP,
    )
    condition = right.text_input(
        "Condition", placeholder="Optional", help=_CONDITION_HELP
    )
    if st.button("Create trial", type="primary", disabled=not participant.strip()):
        drawing.add(
            source,
            start,
            text,
            participant_id=participant.strip(),
            trial_name=name.strip(),
            condition=condition.strip(),
        )
        st.rerun()


_PARTICIPANT_HELP = (
    "Who reads this trial. Give two trials the same ID when one reader reads both."
)
_NAME_HELP = (
    "A title to recognize this trial by. After saving, you can filter trials by it."
)
_CONDITION_HELP = (
    "The experimental condition, such as *Control*. After saving, you can filter "
    "and compare trials by it."
)
#: The fields beside the trial's text, two to a row:
#: ``(name, label, required, help)``.
_FIELDS = (
    (
        ("participant_id", "Participant ID", True, _PARTICIPANT_HELP),
        ("trial_name", "Trial name", False, _NAME_HELP),
    ),
    (
        (
            "text_id",
            "Text ID",
            True,
            "Names the text. Trials with the same ID show different readings of one "
            "text.",
        ),
        ("condition", "Condition", False, _CONDITION_HELP),
    ),
)


def _change_detail(drawing: Drawing, name: str, key: str) -> None:
    value = str(st.session_state[key]).strip()
    st.session_state.pop("_author_detail_error", None)
    try:
        drawing.change(name, value)
    except ValueError as exc:
        st.session_state["_author_detail_error"] = str(exc)


def trial_details(drawing: Drawing) -> None:
    """The current trial's details, each saved as it is typed."""
    ss = st.session_state
    trial = drawing.current
    for row in _FIELDS:
        for (name, label, required, about), column in zip(
            row, st.columns(2), strict=True
        ):
            key = f"author_{name}_{ss['_author_canvas_document']}"
            # A text edit can give the trial another text ID, and a refused
            # change goes back to the ID the trial has.
            ss[key] = getattr(trial, name)
            column.text_input(
                label,
                key=key,
                required=required,
                placeholder=None if required else "Optional",
                max_chars=100,
                help=about,
                on_change=_change_detail,
                args=(drawing, name, key),
            )
    if error := ss.pop("_author_detail_error", None):
        st.error(error)


def _remove_trial(source: str, drawing: Drawing) -> None:
    pages = [page for i, page in enumerate(drawing.pages) if i != drawing.index]
    drawing.activate(source, min(drawing.index, len(pages) - 1), pages)


def trial_bar(host: DeltaGenerator, source: str, drawing: Drawing) -> None:
    """Process a picker change after the outgoing trial's editor has been read."""
    several = len(drawing.pages) > 1
    if not several:
        host.markdown("**Trial**", width="content")
    else:
        picker = f"author_trial_picker_{st.session_state['_author_canvas_document']}"
        st.session_state.setdefault(picker, drawing.index)
        index = host.selectbox(
            "Current trial",
            range(len(drawing.pages)),
            format_func=drawing.label,
            key=picker,
            label_visibility="collapsed",
            width=320,
        )
        if index != drawing.index:
            drawing.activate(source, index)
            st.rerun()
    if host.button(
        "Add trial",
        icon=ICONS["add"],
        help="Draw another trial in this dataset: the same text for another reader, "
        "or a new text.",
    ):
        _add_trial(source, drawing)
    if several:
        with host.popover("Remove trial", icon=ICONS["delete"]):
            st.caption("Removing this trial also removes its drawing history.")
            st.button(
                "Remove this trial",
                on_click=_remove_trial,
                args=(source, drawing),
            )
        review_trials(host, drawing)


def review_trials(host: DeltaGenerator, drawing: Drawing) -> None:
    """Summarize what the whole dataset will contain before saving it."""
    with host.popover(f"Review {len(drawing.pages)} trials"):
        for index, trial in enumerate(drawing.trials):
            count = len(trial.events)
            st.markdown(f"**{md_literal(drawing.label(index))}**")
            st.caption(
                f"Text ID {md_literal(trial.text_id)} · {count} fixation{'s' if count != 1 else ''}"
            )
