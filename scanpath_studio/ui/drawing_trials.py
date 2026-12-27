"""Trials in the drawing editor. Only one trial owns the live editor at a time."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

import pandas as pd
import streamlit as st

from ..figures.authored_trials import AuthoredTrial
from ..figures.authoring import default_events, unusable_event_rows
from ..shared.icons import ICONS, md_literal
from .crash_report import guarded

if TYPE_CHECKING:
    from streamlit.delta_generator import DeltaGenerator

BOOKS = "_author_trial_books"
_SAME = "Same passage, empty path"
_NEW = "New passage"
_COPY = "Copy passage and fixations"


@dataclass
class _Page:
    """The drawing and the local edits to restore when revisiting it."""

    trial: AuthoredTrial
    history: tuple[list[Any], list[Any]] = field(default_factory=lambda: ([], []))
    flags: dict[int, tuple[int, str]] = field(default_factory=dict)
    selected: int | None = None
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
        books = st.session_state.setdefault(BOOKS, {})
        if saved:
            drawing.original_keys = {(t.participant_id, t.trial_id) for t in trials}
        elif source in books:
            drawing.original_keys = books[source].original_keys
        books[source] = drawing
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

    def update(self, source: str, *, dropped: bool) -> None:
        """Capture the reconciled rows, including edits submitted with a switch."""
        ss = st.session_state
        page = self.pages[self.index]
        text, layout, events = ss["_manual_scanpath_drafts"][source]
        trial = page.trial
        text_id = trial.text_id
        if text != trial.text:
            # Split a shared passage on edit, and restore that association
            # on undo. Independently named texts can have identical wording.
            others = {
                p.trial.text_id: p.trial.text for p in self.pages if p is not page
            }
            if text_id in others:
                page.shared_passages[trial.text] = text_id
            old_id = page.shared_passages.get(text)
            if old_id and others.get(old_id, text) == text:
                text_id = old_id
            elif text_id in others:
                text_id = self._new_id("authored-text-", set(others))
        page.trial = replace(
            trial, text=text, layout=layout, events=events, text_id=text_id
        )
        page.history = ss["_author_history"][source]
        page.flags = ss["_author_draft_flags"][source]
        page.selected = ss.get("_author_selected_fixation")
        page.incomplete = dropped or events.empty

    def activate(self, source: str, index: int) -> None:
        """Install the new trial before mounting fresh text, grid and canvas widgets."""
        self.index = index
        page = self.pages[index]
        trial = page.trial
        ss = st.session_state
        ss.setdefault("_manual_scanpath_drafts", {})[source] = (
            trial.text,
            trial.layout,
            trial.events,
        )
        ss.setdefault("_author_history", {})[source] = page.history
        ss.setdefault("_author_draft_flags", {})[source] = page.flags
        ss.pop("_author_editor_source", None)

    def _new_id(self, prefix: str, used: set[str]) -> str:
        n = len(self.pages) + 1
        while f"{prefix}{n}" in used:
            n += 1
        return f"{prefix}{n}"

    def add(self, start: str, text: str) -> None:
        """A reused passage shares its text ID, never its mutable rows or history."""
        trial = self.current
        if start == _NEW:
            trial = replace(
                trial,
                text=text,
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
            events=trial.events.copy()
            if start == _COPY
            else default_events(pd.DataFrame()),
        )
        page = _Page(trial)
        if start == _COPY:
            page.flags = dict(self.pages[self.index].flags)
        self.pages.append(page)
        self.index = len(self.pages) - 1

    def incomplete(self) -> list[str]:
        return [
            f"Trial {n}"
            for n, page in enumerate(self.pages, 1)
            if page.needs_position()
        ]

    def review_assignments(self) -> list[str]:
        return [
            f"Trial {index + 1}"
            for index, page in enumerate(self.pages)
            if index != self.index and page.flags
        ]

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


def _metadata(trial: AuthoredTrial, *, adding: bool) -> tuple[str, str, str]:
    name = st.text_input(
        "Trial name",
        "" if adding else trial.trial_name,
        placeholder="Optional",
        max_chars=100,
    )
    left, right = st.columns(2)
    participant = left.text_input("Participant ID", trial.participant_id, required=True)
    condition = right.text_input(
        "Condition", "" if adding else trial.condition, placeholder="Optional"
    )
    return name.strip(), participant.strip(), condition.strip()


@st.dialog("Add trial")
@guarded()
def _add_trial(source: str, drawing: Drawing) -> None:
    start = st.selectbox("Starting point", [_SAME, _NEW, _COPY])
    text = (
        st.text_area("New passage", placeholder="Leave blank to draw without words.")
        if start == _NEW
        else ""
    )
    name, participant, condition = _metadata(drawing.current, adding=True)
    if st.button("Create trial", type="primary", disabled=not participant):
        drawing.add(start, text)
        drawing.pages[drawing.index].trial = replace(
            drawing.current,
            participant_id=participant,
            trial_name=name,
            condition=condition,
        )
        drawing.activate(source, drawing.index)
        st.rerun()


@st.dialog("Trial details")
@guarded()
def _details(source: str, drawing: Drawing) -> None:
    trial = drawing.current
    st.caption(
        f"Trial ID **{md_literal(trial.trial_id)}** · Text ID **{md_literal(trial.text_id)}**"
    )
    name, participant, condition = _metadata(trial, adding=False)
    if st.button("Apply changes", type="primary", disabled=not participant):
        if any(
            i != drawing.index
            and (t.participant_id, t.trial_id) == (participant, trial.trial_id)
            for i, t in enumerate(drawing.trials)
        ):
            st.error("This participant already has a trial with that ID.")
            return
        drawing.pages[drawing.index].trial = replace(
            trial, participant_id=participant, trial_name=name, condition=condition
        )
        st.rerun()
    if len(drawing.pages) > 1:
        with st.expander("Remove this trial"):
            st.caption("Removing this trial also removes its drawing history.")
            if st.button("Remove trial", icon=ICONS["delete"]):
                drawing.pages.pop(drawing.index)
                drawing.activate(source, min(drawing.index, len(drawing.pages) - 1))
                st.rerun()


def trial_bar(
    host: DeltaGenerator, source: str, drawing: Drawing, *, valid: bool
) -> None:
    """Process a picker change after the outgoing trial's editor has been read."""
    if len(drawing.pages) == 1:
        host.markdown(f"**{md_literal(drawing.label(0))}**", width="stretch")
    else:
        picker = f"author_trial_picker_{st.session_state['_author_canvas_revision']}"
        st.session_state.setdefault(picker, drawing.index)
        index = host.selectbox(
            "Current trial",
            range(len(drawing.pages)),
            format_func=drawing.label,
            key=picker,
            disabled=not valid,
            label_visibility="collapsed",
        )
        if valid and index != drawing.index:
            drawing.activate(source, index)
            st.rerun()
    if host.button("Trial details", disabled=not valid):
        _details(source, drawing)
    if host.button("Add trial", icon=ICONS["add"], disabled=not valid):
        _add_trial(source, drawing)


def review_trials(host: DeltaGenerator, drawing: Drawing) -> None:
    """Summarize what the whole dataset will contain before saving it."""
    if len(drawing.pages) == 1:
        return
    with host.popover(f"Review {len(drawing.pages)} trials"):
        for index, trial in enumerate(drawing.trials):
            count = len(trial.events)
            st.markdown(f"**{md_literal(drawing.label(index))}**")
            st.caption(
                f"Text ID {md_literal(trial.text_id)} · {count} fixation{'s' if count != 1 else ''}"
            )
