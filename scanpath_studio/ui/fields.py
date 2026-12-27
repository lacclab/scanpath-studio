"""The ``label | field`` row — one primitive, shared by every panel that has one.

The Scanpath rail's plot controls, the add-dataset wizard and the Scanpath
subtabs all draw this row, and :mod:`controls` cannot supply it to the subtabs:
it already imports :mod:`annotations` and :mod:`export`, so those two — which
render three of the subtabs between them — would import it back in a cycle.
Hence a module *below* all of them, holding nothing but the row.

The row is two columns: the field's name on the left, the control itself on the
right, vertically centered against each other. That buys back the line every
Streamlit widget spends on its label, which is what makes a panel of a dozen
fields fit on one screen — and it lines the controls up on a common left edge,
so a column of them reads as a form rather than as a ragged stack.

``help`` folds into the *title's* own hover tooltip rather than getting a `?`
icon beside it (see :func:`row_label`); the widget keeps its real label and
``help``, only ``label_visibility="collapsed"`` hides where Streamlit would
have drawn them.
"""

from __future__ import annotations

import html
import re
from collections.abc import Sequence
from functools import partial
from typing import TYPE_CHECKING, Any, Literal, cast

if TYPE_CHECKING:
    from types import ModuleType

    from streamlit.delta_generator import DeltaGenerator

    from .widget_model import ModelMenu

#: A row's ``vertical_alignment``.
Align = Literal["top", "center", "bottom"]

#: The label column's share of a ``label | field`` row in a **full-width** panel
#: — a Scanpath subtab body, which is 4/5 of the page. About 180px at a
#: typical window: enough for "Participant fields to include" to survive, while
#: leaving the control the room a pills row or a path pattern wants.
PANEL_LABEL_W = 0.2

#: The same share in a **narrow** column: the rail's ~28rem popover (`styles.
#: get_app_css` pins `stPopoverBody`), or a subtab's side column. ~160px of
#: label — about 23 characters at the rail's 0.92rem — while leaving the field
#: wide enough for a multiselect's chips, or for a slider plus the box you
#: type an exact value into.
NARROW_LABEL_W = 0.36

#: Tighter than the 1rem default: these rows are dense and the width is scarce.
LABEL_GAP = "xsmall"

#: Markdown emphasis, which a plain-text tooltip would show as literal
#: punctuation.
_MD_MARKS = re.compile(r"\*\*|`")
_WHITESPACE_RUN = re.compile(r"\s+")
#: An `icons.ICONS` shortcode — in the label, or in a gate reason
#: folded into the help: drawn as the glyph in the visible title, but a
#: tooltip is plain text and would spell it out.
_ICON_CODE = re.compile(r":material/[a-z0-9_]+:\s*")


def plain(text: str) -> str:
    """``text`` with markdown emphasis stripped, for a plain-text tooltip.

    Newlines collapse to spaces along with every other run of whitespace, and
    that is not cosmetic: :func:`row_label` interpolates the result into
    an HTML attribute inside an ``st.markdown`` string, and a **blank line** ends
    a raw HTML block in markdown — so a two-paragraph help text (every
    ``rail_form.gated_help`` result is one) would split the opening ``<span …>``
    and render the rest of the tag as visible page text. A tooltip is one line
    anyway; the paragraph break has nothing to do there.
    """
    return _WHITESPACE_RUN.sub(" ", _MD_MARKS.sub("", text)).strip()


def tooltip(*parts: str | None) -> str:
    """A CSS tooltip's text: ``parts`` joined with " — ", plain, no icon codes.

    Escaped for an HTML attribute. Every ``data-tip`` goes through this: an icon
    shortcode left in one would print as text.
    """
    text = " — ".join(plain(part) for part in parts if part)
    return html.escape(_ICON_CODE.sub("", text).strip(), quote=True)


def row_label(
    host: DeltaGenerator | ModuleType,
    label: str,
    help: str | None = None,
    *,
    emphasis: bool = False,
    muted: bool = False,
    subtitle: str | None = None,
) -> None:
    """Render one row's title into its own (left) column.

    ``help`` folds into the title's own hover tooltip rather than getting a `?`
    icon beside it, and the title text is repeated at the head of that tooltip so
    a label the column had to truncate is still readable in full.

    The tooltip is CSS (``data-tip`` + ``styles.py``'s ``.sps-fhelp::after``),
    not the browser's native ``title=``. Native ``title`` waits about a second
    before it appears — fine for an occasional "what is this file", far too slow
    for a form whose every row hides its description there. The CSS one opens in
    ~120 ms, matching the `?` icons Streamlit draws elsewhere. ``aria-label``
    keeps the text reachable, since no ``title`` carries it.

    ``emphasis`` adds ``.sps-flabel-emph`` — bolder and a touch
    larger than the ordinary field title, for a row that should stand out
    among plainer ones on the same screen (the upload wizard's own table
    titles among their neighbouring mapping fields). ``muted`` adds
    ``.sps-fsub`` — quieter, for a row's caption under its group's title, or a
    unit beside a box. ``subtitle`` goes on a smaller line of its own under the
    title (`.sps-flabel-sub`), for a name too long for its column in one line.
    """
    text = plain(label)
    emph = (" sps-flabel-emph" if emphasis else "") + (" sps-fsub" if muted else "")
    sub = (
        f'<span class="sps-flabel-sub">{html.escape(plain(subtitle))}</span>'
        if subtitle
        else ""
    )
    if not help:
        host.markdown(
            f'<span class="sps-flabel{emph}">{html.escape(text)}</span>{sub}',
            unsafe_allow_html=True,
        )
        return
    tip = tooltip(f"{text} {subtitle}" if subtitle else text, help)
    host.markdown(
        f'<span class="sps-fhelp" data-tip="{tip}" aria-label="{tip}">'
        f'<span class="sps-flabel sps-flabel-help{emph}">{html.escape(text)}</span>'
        f"{sub}</span>",
        unsafe_allow_html=True,
    )


def title_parts(label: str) -> tuple[str, str | None]:
    """A table name and its parenthetical, apart — ``"Words (interest
    areas)"`` is ``("Words", "(interest areas)")`` — for `row_label`'s
    ``subtitle``; a name with none is itself and ``None``."""
    name, sep, rest = label.partition(" (")
    if not sep or not rest.endswith(")"):
        return label, None
    return name, f"({rest}"


#: Widget kinds that take a ``wrap=`` argument. Streamlit resolves ``wrap=None``
#: to **no** wrapping for a control "directly placed in a column" — which is
#: exactly what :func:`labeled` does — so every multiselect, segmented control
#: and pill row in the app would be a strip that scrolls sideways rather than a
#: block that grows taller. That is a reasonable default for a wide page and a
#: poor one here: the rail is ~28rem with a title column in front of the field,
#: and these particular controls are read at a glance (*which* participants the
#: pool is filtered to, *which* layout is selected), so a selection that scrolls
#: out of sight is worse than a row that grows. Wrapping is therefore set
#: **explicitly** at this one chokepoint rather than inherited — a caller that
#: wants the strip passes ``wrap=False`` itself, and dropping this set adopts it
#: everywhere.
WRAPPING_KINDS = frozenset({"multiselect", "segmented_control", "pills"})


def row(
    host: DeltaGenerator | ModuleType,
    title: str,
    help: str | None = None,
    *,
    label_width: float = NARROW_LABEL_W,
    split: Sequence[float] = (1.0,),
    align: Align = "center",
) -> list[DeltaGenerator]:
    """Draw ``title`` in a row's label column; return the row's field columns.

    The label column takes ``label_width`` of the row and the fields share the
    rest by the relative weights in ``split`` — one field by default, or a
    ``slider | box`` pair, a ``☑ | rest`` pair, … — so their left edge lines up
    with every other row's at the same width. ``label_width`` picks the split:
    :data:`PANEL_LABEL_W` in a full-width panel, :data:`NARROW_LABEL_W` (the
    default) in the rail or a side column. ``align`` is the columns'
    ``vertical_alignment``; ``"top"`` suits a control that is many lines tall (a
    text area), where a centered title would float opposite the middle of an
    empty box.
    """
    rest, total = 1.0 - label_width, sum(split)
    title_col, *fields = host.columns(
        [label_width, *(rest * weight / total for weight in split)],
        gap=LABEL_GAP,
        vertical_alignment=align,
    )
    row_label(title_col, title, help)
    return cast("list[DeltaGenerator]", fields)


def labeled(
    host: DeltaGenerator | ModuleType,
    kind: str,
    label: str,
    *,
    display: str | None = None,
    help: str | None = None,
    label_width: float = NARROW_LABEL_W,
    align: Align = "center",
    editor: ModelMenu | None = None,
    model_key: str | None = None,
    **kwargs: Any,  # noqa: ANN401 — the widget's own arguments, passed through
) -> Any:  # noqa: ANN401 — whatever the widget returns
    """Render one control as a ``label | field`` row; return the widget's value.

    ``kind`` names the Streamlit method to call (``"selectbox"``,
    ``"multiselect"``, ``"color_picker"``, …) and every other argument is
    forwarded untouched, so converting a call site is a matter of *naming* the
    widget instead of calling it. The widget still receives the real ``label``
    and ``help`` — only where they are drawn changes.

    ``display`` overrides the *visible* text without touching the widget's own
    label. Use it where the accessible name has to stay unique but would be far
    too long for the column — the per-scanpath comparison styling, whose rows are
    already captioned with the scanpath they belong to, or a checkbox whose label
    is a whole sentence (the title column is one ellipsized line, so the sentence
    belongs in ``help``, on the hover).

    ``label_width`` and ``align`` are :func:`row`'s.
    """
    (field_col,) = row(
        host,
        display if display is not None else label,
        help,
        label_width=label_width,
        align=align,
    )
    if kind in WRAPPING_KINDS:
        kwargs.setdefault("wrap", True)
    # The collapsed label is only the accessible name, which a
    # screen reader reads verbatim — so no icon shortcode or `**` in it.
    if model_key is not None:
        from .widget_model import ModelMenu

        editor = editor or ModelMenu()
        kwargs["key"] = model_key
    widget = getattr(field_col, kind)
    draw = partial(editor.draw, widget) if editor else widget
    return draw(
        accessible_name(label), help=help, label_visibility="collapsed", **kwargs
    )


def switch(
    host: DeltaGenerator | ModuleType,
    kind: str,
    label: str,
    *,
    help: str | None = None,
    editor: ModelMenu | None = None,
    **kwargs: Any,  # noqa: ANN401 — the widget's own arguments, passed through
) -> Any:  # noqa: ANN401 — whatever the widget returns
    """A toggle or checkbox titled like a field: its help on the title's hover.

    Streamlit draws a switch's ``help`` as a ``?`` icon after its label. Here
    the switch keeps its real label and ``help`` but collapses them, and the
    title is drawn beside it by :func:`row_label` — the dotted underline every
    other field on the add and edit screens carries. Returns the value.
    """
    row = host.container(horizontal=True, vertical_alignment="center", gap="xsmall")
    widget = getattr(row, kind)
    draw = partial(editor.draw, widget) if editor else widget
    value = draw(
        accessible_name(label), help=help, label_visibility="collapsed", **kwargs
    )
    row_label(row, label, help)
    return value


def accessible_name(label: str) -> str:
    """``label`` as words: icon shortcodes and markdown bold removed.

    Streamlit sets a widget's ``aria-label`` to its label string as written."""
    return " ".join(re.sub(r":material/\w+:|\*\*", " ", label).split())


def panel_field(
    host: DeltaGenerator | ModuleType,
    kind: str,
    label: str,
    **kwargs: Any,  # noqa: ANN401 — the widget's own arguments, passed through
) -> Any:  # noqa: ANN401 — whatever the widget returns
    """:func:`labeled` at :data:`PANEL_LABEL_W` — the full-width-panel default."""
    kwargs.setdefault("label_width", PANEL_LABEL_W)
    return labeled(host, kind, label, **kwargs)
