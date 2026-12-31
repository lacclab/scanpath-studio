"""The icon vocabulary, and how a label is drawn in Streamlit markdown or HTML.

`ICONS` names one Material Symbols icon per concept the app draws as
chrome; `icon_html` and `icons_to_html` draw one inside raw HTML;
`md_literal` keeps a user's own words literal in markdown; `spoken` names an
icon-only button for a screen reader.
"""

from __future__ import annotations

import re

# --- The icon vocabulary -------------------------------------------------------
# One Material Symbols (Rounded) icon per *concept* the app draws as chrome — a
# nav entry, a rail section, a subtab, a button, an alert — so the same idea
# looks the same everywhere and swapping one is a one-line change. Streamlit
# renders the shortcode in markdown and in every ``icon=`` parameter.
#
# Keyed by meaning, not by glyph: the Scanpath preset, the Fixations layer and
# a data preview are three entries here. Prose keeps its emoji — help text, tour bodies, docstrings,
# ``cli.py`` and ``docs/`` still write "the 🗂️ **Data** page" — and so do the
# places a shortcode cannot reach: selectbox options and dataframe cells are
# plain text (the trial-picker ★ 🏷️ 📝 markers, the dataset-kind tags), and
# Plotly text is baked into every export (▶ Play, the marker-shape previews).
# The typographic glyphs on buttons (◀ ▶ ⇅ ✕ ⬇ ↗) are kept too.
ICONS: dict[str, str] = {
    # Navigation and dialogs. The favicon is set separately in
    # `app.set_page_config`.
    "app": ":material/visibility:",
    "view_scanpath": ":material/route:",
    "view_corpus": ":material/bar_chart:",
    "view_data": ":material/database:",
    "data_tables": ":material/table:",
    "help": ":material/help:",
    "tutorials": ":material/explore:",
    "faq": ":material/quiz:",
    "about": ":material/info:",
    "keyboard": ":material/keyboard:",
    "course": ":material/school:",
    "question": ":material/forum:",
    "bug": ":material/bug_report:",
    "feedback": ":material/feedback:",
    "feature_request": ":material/lightbulb:",
    "comment": ":material/chat:",
    "desktop": ":material/computer:",
    # Plot rail: design presets, layer sections and figure groups.
    "preset_scanpath": ":material/timeline:",
    "gaze_over_time": ":material/show_chart:",
    "preset_custom": ":material/build:",
    "illustration": ":material/draw:",
    "fixations": ":material/blur_on:",
    "layers": ":material/layers:",
    "saccades": ":material/arrow_outward:",
    "stimulus": ":material/article:",
    "word_boxes": ":material/crop_square:",
    "heatmap": ":material/local_fire_department:",
    "raw_gaze": ":material/grain:",
    "plot_filter": ":material/filter_list:",
    "figure": ":material/aspect_ratio:",
    "screen": ":material/desktop_windows:",
    "axes": ":material/grid_on:",
    "labels": ":material/title:",
    "hover": ":material/ads_click:",
    "legend": ":material/legend_toggle:",
    "designs": ":material/palette:",
    "plot_controls": ":material/tune:",
    "animate": ":material/movie:",
    "compare": ":material/compare:",
    # Scanpath subtabs and the trial row.
    "annotations": ":material/edit_note:",
    "comparisons": ":material/difference:",
    "line_assignment": ":material/format_line_spacing:",
    "export": ":material/file_export:",
    "share": ":material/share:",
    "favorite": ":material/star:",
    "trial_filter": ":material/filter_alt:",
    "sort_list": ":material/swap_vert:",
    "trial_slider": ":material/linear_scale:",
    "pick_trial": ":material/my_location:",
    "chips": ":material/label:",
    "panels": ":material/tab:",
    "data_panel_open": ":material/left_panel_open:",
    "selection_style": ":material/format_paint:",
    "data_panel_close": ":material/left_panel_close:",
    # The chevron Streamlit draws on every popover button, for prose that names
    # an icon-only button by its appearance.
    "menu_arrow": ":material/expand_more:",
    "menu_arrow_up": ":material/expand_less:",
    "views": ":material/dashboard:",
    "nav": ":material/explore:",
    "preview": ":material/visibility:",
    "python": ":material/code:",
    "cli": ":material/terminal:",
    # Generic actions.
    "save": ":material/save:",
    "download": ":material/download:",
    "upload": ":material/upload:",
    "delete": ":material/delete:",
    "reset": ":material/restart_alt:",
    "undo": ":material/undo:",
    "redo": ":material/redo:",
    "edit": ":material/edit:",
    "add": ":material/add:",
    "confirm": ":material/check:",
    "settings": ":material/settings:",
    "search": ":material/search:",
    "refresh": ":material/refresh:",
    "rename": ":material/drive_file_rename_outline:",
    "close": ":material/close:",
    # A jump to another view inside the app (an external link gets ↗).
    "open": ":material/arrow_forward:",
    "mute": ":material/notifications_off:",
    # Data Management → Dataset library, and the Debug drawer.
    "recovery": ":material/history:",
    "debug": ":material/bug_report:",
    # Data page and the add-dataset wizard.
    "datasets": ":material/folder_open:",
    "folder": ":material/folder_open:",
    "demo": ":material/science:",
    "author": ":material/draw:",
    # The dataset table: the two kinds without an icon of their own,
    # the open dataset's badge, the row menu and the sort arrows.
    "private": ":material/lock:",
    "public": ":material/public:",
    "current": ":material/check_circle:",
    "more": ":material/more_horiz:",
    "sort_asc": ":material/arrow_upward:",
    "sort_desc": ":material/arrow_downward:",
    "data_mapping": ":material/assignment:",
    "docs": ":material/menu_book:",
    "auto_detected": ":material/auto_awesome:",
    "stats": ":material/query_stats:",
    "derived_tables": ":material/calculate:",
    # Dataset and reader metrics (the `st.metric` rows).
    "participants": ":material/group:",
    "texts": ":material/article:",
    "trials": ":material/list_alt:",
    "words": ":material/abc:",
    "gaze_points": ":material/scatter_plot:",
    "screens": ":material/view_carousel:",
    "reading_speed": ":material/speed:",
    "fixation_duration": ":material/timer:",
    "regressions": ":material/keyboard_backspace:",
    "skip_rate": ":material/fast_forward:",
    "saccade_amplitude": ":material/arrow_range:",
    # Setup-step badges (`wizard_shell.StepStatus`).
    "step_done": ":material/check_circle:",
    "step_action": ":material/error:",
    "step_todo": ":material/radio_button_unchecked:",
    "step_optional": ":material/remove:",
    # Alerts, toasts and inline status.
    "warning": ":material/warning:",
    "error": ":material/block:",
    "success": ":material/check_circle:",
    "info": ":material/info:",
    "tip": ":material/lightbulb:",
    "participant": ":material/person:",
    "trial_metadata": ":material/table:",
    "text_metadata": ":material/article:",
    # About dialog.
    "code": ":material/code:",
    "doi": ":material/bookmark:",
    # The Cite button under every download.
    "cite": ":material/format_quote:",
    "ai": ":material/smart_toy:",
    "update": ":material/update:",
    "missing_bundle": ":material/inventory_2:",
}

#: Characters Streamlit's markdown acts on anywhere in a line: emphasis, code,
#: links, raw HTML and entities, tables, strikethrough, ``$…$`` math and the
#: ``:red[…]`` / ``:material/…:`` / ``:smile:`` shortcodes.
_MARKDOWN_ACTIVE = re.compile(r"[\\`*_\[\]<>#|~$:&]")
#: A list or heading marker that only acts at the start of a block: ``- ``,
#: ``+ ``, ``1. ``, ``1) ``.
_MARKDOWN_LEADING = re.compile(r"^(\s*\d*)([-+.)])")


def _char_ref(match: re.Match[str]) -> str:
    return f"&#{ord(match.group(match.lastindex or 0))};"


def md_literal(text: object) -> str:
    """``text`` drawn exactly as written wherever Streamlit renders markdown.

    For a user's own words — a dataset name, a filter value — inside a
    ``st.markdown`` / caption / alert / toast / button label / ``help=``
    string. Each character markdown would act on becomes a numeric character
    reference (``*`` → ``&#42;``), which markdown shows as the character and
    never parses. A backslash is not enough: Streamlit expands
    ``:material/…:`` even after ``\\:``. The result is HTML-safe as element
    text too (``<``, ``>`` and ``&`` are among the characters replaced), so it
    can sit inside a ``<span>`` drawn with ``unsafe_allow_html``.

    Not for a widget's *options* (a selectbox draws them as plain text) or a
    plain-text surface such as a file name: the references would show.
    """
    escaped = _MARKDOWN_ACTIVE.sub(_char_ref, str(text))
    return _MARKDOWN_LEADING.sub(lambda m: m.group(1) + _char_ref(m), escaped, 1)


def spoken(name: str) -> str:
    """``name`` as an icon-only button's accessible name.

    A button whose face is a glyph (◀, ⇅) or an icon reads, to a screen reader,
    as the glyph's own name ("black left-pointing triangle") or the icon's
    ligature ("folder_open"). Append this to its label — ``f"◀ {spoken('Previous
    trial')}"``, or on its own beside ``icon=`` — and the button is named for
    what it does. The text is an ``<em>`` that ``styles.py`` clips to nothing,
    the ``.sps-sr-only`` way, so the face stays the glyph alone; markdown in
    ``name`` is escaped so a design called ``*draft*`` stays text.

    Buttons only. A popover passes its raw label to its dialog's
    ``aria-label`` as well, asterisks and all, so a popover is named with a
    plain label clipped by key instead (`styles.py`).
    """
    return f"*{md_literal(name)}*"


def icon_html(concept: str) -> str:
    """``ICONS[concept]`` for raw HTML, where a ``:material/…:`` shortcode is inert.

    A ``<span>`` in the Material Symbols font Streamlit already ships, so the
    ligature — the icon's snake-case name — draws as the same glyph the
    shortcode renders. Styled by ``.sps-icon`` in ``styles.py``.
    """
    return icons_to_html(ICONS[concept])


_SHORTCODE = re.compile(r":material/([a-z0-9_]+):")


def icons_to_html(text: str) -> str:
    """``text`` with every ``:material/…:`` shortcode drawn as :func:`icon_html` does.

    For a label that arrives as markdown (``ICONS[…]`` and all) but is written
    into a raw HTML block — a line starting ``<div`` — where Streamlit leaves
    the shortcode as literal text.
    """
    return _SHORTCODE.sub(r'<span class="sps-icon" aria-hidden="true">\1</span>', text)
