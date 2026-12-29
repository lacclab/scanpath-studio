"""The rail's ``label | field`` grid, and the widget-state helpers its controls share.

Every control in the Scanpath rail puts its title in a column to the LEFT of
its field rather than above it: a row is one line instead of two, and a
section reads as a compact form rather than a long scroll.

Built from per-row `st.columns` (`fields.row`), not CSS on Streamlit's own
widget-label DOM, so the split cannot leak outside the rows we build and does
not ride on internal test ids a Streamlit re-skin can move. The widget keeps
its real `label` and `help`, merely collapsed, so the accessible name,
`AppTest` lookups and the wire format are untouched; the title column shows
the label, with the help on its hover tooltip rather than a `?` icon.

ONE label width for a whole section rather than a width per row: titles
lining up down a section — and across sections — is most of what makes it
read as a form. A title too long for the column truncates, and shows in full
on hover. `st.checkbox` and `st.toggle`, whose label already sits beside the
box, keep their native one-line shape.

The rail, the trial filters and the tabs draw on :class:`Form` through
:func:`current_form`; :func:`drop_stale` and :func:`drop_stale_multi` clear a
stored value the current options no longer offer.
"""

from __future__ import annotations

from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from functools import partial
from typing import TYPE_CHECKING, Any, Literal, Required, TypedDict, Unpack, cast

import streamlit as st

from ..dataio import column_names as cn
from .fields import LABEL_GAP, NARROW_LABEL_W, labeled, row, row_label
from .widget_model import ModelMenu

if TYPE_CHECKING:
    from streamlit.delta_generator import DeltaGenerator


#: `st`'s own functions are its main DeltaGenerator's, which draw into the
#: container of the innermost `with` block.
_HERE = cast("DeltaGenerator", st)


#: A slider's line and a range's: the slider keeps a 5 : 1.5 proportion against
#: each box you type an exact value into.
SLIDER_W = (5.0, 1.5)
RANGE_W = (5.0, 1.5, 1.5)


class _CheckboxArgs(TypedDict, total=False):
    """What `Form.check` hands its checkbox besides its label and greying.

    A model editor supplies the value for a saved setting. A derived checkbox
    supplies its displayed value and commits the choice through its callback.
    """

    key: Required[str]
    on_change: Callable[[], None]
    value: bool


#: How far `Form.indented` sets a caption in, as a share of the title column.
INDENT_SHARE = 0.12


@dataclass(frozen=True)
class Form:
    """The rail's ``label | field`` grid: the title column's share of a row,
    and the reason every control in it is greyed while a layer is off.

    One form is current at a time (:func:`current_form`): :func:`popover_rows`
    narrows the title column for a popover's rows and :func:`controls._layer_off` sets
    ``gate``. Every row says why on its title's or caption's tooltip; `field`,
    `check` and the slider helpers also grey their widget, while a widget drawn
    into a column `row` or `sub` returns takes ``disabled=form.grey(...)[0]``.
    Greying never rewrites a stored value, since a disabled widget keeps its key.
    """

    #: Tuned for the ~28rem popover body (`styles.get_app_css` pins
    #: `stPopoverBody`), where these rows live: ~160px of title at the
    #: default — about 23 characters at the rail's 0.92rem — and the field
    #: wide enough for a multiselect's chips, or a slider and its box.
    label_w: float = NARROW_LABEL_W
    gate: str | None = None

    def grey(
        self,
        disabled: bool,  # noqa: FBT001 — a widget's own `disabled`, passed through
        help: str | None,
    ) -> tuple[bool, str | None]:
        """Fold the gate into one control's ``disabled`` and ``help``."""
        if self.gate is None:
            return disabled, help
        return True, gated_help(help, self.gate)

    def row(
        self, title: str, help: str | None = None, *, split: Sequence[float] = (1.0,)
    ) -> list[DeltaGenerator]:
        """``title | field…``: the field columns, sharing the line by ``split``."""
        return row(
            _HERE,
            title,
            self.grey(False, help)[1],
            label_width=self.label_w,
            split=split,
        )

    def sub(
        self,
        caption: str | None,
        help: str | None = None,
        *,
        section: str | None = None,
        section_help: str | None = None,
        section_share: float = 0.45,
    ) -> DeltaGenerator:
        """One row of a titled group of rows; return the column for its field.

        The title column is split in two: the group's title (``section``, on its
        first row only) and this row's short, quieter caption, so a run of
        related controls reads as one setting without a full title per row; the
        fields still line up with the plain rows around them. ``section_share``
        is the group title's part of the column. A ``None`` caption leaves its
        cell empty. A title too long to share the column goes on its own line
        instead (`heading`).
        """
        section_w = self.label_w * section_share
        section_col, caption_col, field = _HERE.columns(
            [section_w, self.label_w - section_w, 1.0 - self.label_w],
            gap=LABEL_GAP,
            vertical_alignment="center",
        )
        if section is not None:
            row_label(section_col, section, self.grey(False, section_help)[1])
        if caption:
            row_label(caption_col, caption, self.grey(False, help)[1], muted=True)
        return field

    def heading(self, title: str, help: str | None = None) -> Form:
        """A group's title on a line of its own, above rows drawn with `sub`.

        For a title too long to share the label column with its first row's
        caption ("Scanpath B" beside "Color" would be cut to "Scanpat…").
        Returns the form, so ``form.heading(title).sub(caption)`` reads as the
        group's first row.
        """
        row_label(_HERE, title, self.grey(False, help)[1])
        return self

    def group(self, title: str, slug: str) -> None:
        """The title of a popover's group of rows, under a line that sets the
        group apart from the rows above it."""
        row_label(st.container(key=f"rail_group_{slug}"), title, emphasis=True)

    def indented(self, caption: str, help: str | None = None) -> DeltaGenerator:
        """The field of a setting that belongs to the row above it, drawn only
        while that row is on. Its caption is set in a little and quieter."""
        return self.sub(caption, help, section_share=INDENT_SHARE)

    def check(
        self,
        title: str,
        help: str | None = None,
        *,
        label: str = "Show",
        split: Sequence[float] = (0.26, 0.74),
        disabled: bool = False,
        editor: ModelMenu | None = None,
        **checkbox: Unpack[_CheckboxArgs],
    ) -> tuple[bool, *tuple[DeltaGenerator, ...]]:
        """``title | ☑ label | rest…``: the box's value, then the rest's columns.

        A checkbox that says what it does, and the rest of the line for what it
        governs — which the caller greys while it is off rather than hiding it.
        The help goes on the title, so the row carries no ``?`` icon.
        """
        box, *rest = self.row(title, help, split=split)
        draw = partial(editor.draw, box.checkbox) if editor else box.checkbox
        on = draw(label, disabled=self.grey(disabled, None)[0], **checkbox)
        return on, *rest

    def field(
        self,
        kind: str,
        label: str,
        *,
        host: DeltaGenerator = _HERE,
        help: str | None = None,
        disabled: bool = False,
        **widget: Any,  # noqa: ANN401 — the drawn widget's own keywords
    ) -> Any:  # noqa: ANN401 — a widget's value, of whatever kind it draws
        """One widget as a ``title | widget`` row (`fields.labeled`); its value."""
        disabled, help = self.grey(disabled, help)
        return labeled(
            host,
            kind,
            label,
            help=help,
            disabled=disabled,
            label_width=self.label_w,
            **widget,
        )


#: The rail's own rows: the default title column, nothing greyed. Frozen, so
#: sharing it as the context default is safe.
_RAIL_FORM = Form()


#: Not a module global: Streamlit runs each session's script on its own thread,
#: and a rebound global would reach another session's rail.
_FORM: ContextVar[Form] = ContextVar("rail_form", default=_RAIL_FORM)


#: The rail popovers' title column: with titles kept short, this much of the
#: ~28rem body holds the longest of them ("Fixation index", "Direction arrows")
#: and brings every field closer to its title than the default split does.
POPOVER_LABEL_W = 0.3


def current_form() -> Form:
    """The form the row being drawn now belongs to."""
    return _FORM.get()


@contextmanager
def using_form(form: Form) -> Generator[Form]:
    """Draw the rows inside on ``form``."""
    token = _FORM.set(form)
    try:
        yield form
    finally:
        _FORM.reset(token)


def split_row(host: DeltaGenerator, *weights: float) -> list[DeltaGenerator]:
    """A row's field split into columns by relative weight."""
    return host.columns(weights, gap=LABEL_GAP, vertical_alignment="center")


@contextmanager
def popover_rows(slug: str) -> Generator[Form]:
    """Lay a rail popover's rows out as a form.

    The popovers' title column (`POPOVER_LABEL_W`) and a keyed container,
    ``rail_rows_<slug>``, that `styles.py` spaces the rows of apart — the same
    for every popover.
    """
    with (
        using_form(replace(current_form(), label_w=POPOVER_LABEL_W)) as form,
        st.container(key=f"rail_rows_{slug}"),
    ):
        yield form


def plot_popover_on_change() -> Literal["ignore", "rerun"]:
    """Track open menus when a search or a history action needs to update them."""
    return (
        "rerun"
        if st.session_state.get("_plot_history_used")
        or st.session_state.get("_plot_finder_used")
        else "ignore"
    )


def rail_column_names() -> cn.ColumnNames:
    """The open dataset's own column names, for the rail's column pickers.

    The fixations table's, then the words table's for the word-level fields
    (surprisal, frequency …) carried onto fixations. The pickers' values stay
    canonical — only what they show changes."""
    return cn.active_all(st.session_state)


def gated_help(base: str | None, reason: str | None) -> str | None:
    """Prefix ``reason`` (from :func:`controls._mode_gate`) onto a control's help text."""
    if not reason:
        return base
    return f"{reason}\n\n{base}" if base else reason


def drop_stale(state_key: str, options: list[Any]) -> None:
    """Clear a persisted selectbox value that isn't valid for the current
    ``options`` (e.g. after switching datasets, or restoring a config built on
    different data) so ``st.selectbox`` falls back to its ``index=`` default
    instead of raising."""
    if state_key in st.session_state and st.session_state[state_key] not in options:
        del st.session_state[state_key]


def drop_stale_multi(state_key: str, options: list[Any]) -> None:
    """Keep only still-valid values in a persisted multiselect list."""
    value = st.session_state.get(state_key)
    if isinstance(value, (list, tuple)):
        allowed = set(options)
        filtered = [item for item in value if item in allowed]
        if list(value) != filtered:
            st.session_state[state_key] = filtered
    elif value is not None:
        st.session_state.pop(state_key, None)
