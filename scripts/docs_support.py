"""What the docs build generates instead of restating.

The pages call these from ``exec="true"`` fences (markdown-exec), and
``scripts/mkdocs_hooks.py`` puts this folder on ``sys.path`` for them. Each
function returns the Markdown or HTML for one block, read from the thing it
describes — the package's citation, ``CHANGELOG.md``, the ``render`` parser, the
figure option registry, a built figure — so none of it can drift from the code
the way a hand-maintained copy does.
"""

from __future__ import annotations

import argparse
import html
import inspect
import json
import os
import re
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from packaging.version import Version

from scanpath_studio import __release__
from scanpath_studio.figures.code_snippet import option_flags
from scanpath_studio.figures.figure_fields import (
    INDEX_LABEL_OPTIONS,
    STYLE_KEYS_FOR_TWO_SCANPATHS,
    drawn_in,
)
from scanpath_studio.figures.figure_mode import Mode
from scanpath_studio.shared.build_info import Channel
from scanpath_studio.ui.dataset_table import CatalogueEntry

if TYPE_CHECKING:
    import plotly.graph_objects as go

    from scanpath_studio.dataio.data_fields import Field

ROOT = Path(__file__).resolve().parent.parent
REPO_URL = "https://github.com/lacclab/scanpath-studio"


# ---------------------------------------------------------------------------
# Cite
# ---------------------------------------------------------------------------


def software_citation() -> str:
    """The software citation, as BibTeX and APA tabs.

    Built by ``scanpath_studio.shared.citation``, the same code ❓ Help → About shows,
    so the site and the app print one entry; ``tests/test_citation.py`` keeps
    its metadata equal to ``CITATION.cff``, which feeds GitHub's *Cite this
    repository* button and the Zenodo record.
    """
    from scanpath_studio.shared.citation import software_apa, software_bibtex

    return "\n".join(
        [
            '=== "BibTeX"',
            "",
            "    ```bibtex",
            *(f"    {line}" for line in software_bibtex().splitlines()),
            "    ```",
            "",
            '=== "APA"',
            "",
            f"    {software_apa()}",
            "",
        ]
    )


# ---------------------------------------------------------------------------
# Public datasets
# ---------------------------------------------------------------------------

#: The *Public datasets* table's columns, filled by `_public_dataset_row`.
_PUBLIC_DATASET_COLUMNS = (
    "Dataset",
    "Language",
    "Readers",
    "Texts",
    "Size",
    "Screen",
    "What it provides",
    "License",
    "Home page",
)


def _public_dataset_row(entry: CatalogueEntry) -> list[str]:
    def count(field: str) -> str:
        value = entry.counts.get(field)
        return f"{value:,}" if value is not None else "Not reported"

    host = re.sub(r"^https?://(www\.)?", "", entry.link).rstrip("/")
    return [
        f"**{_cell(entry.name)}**",
        _cell(entry.language),
        count("Participants"),
        count("Texts"),
        _cell(entry.download_size),
        "{} × {} px".format(*entry.screen) if entry.screen else "Not reported",
        _cell(entry.provides),
        _cell(entry.license or "Not stated; see its home page"),
        f"[{html.escape(host)}]({entry.link})" if entry.link else "",
    ]


def public_datasets_table() -> str:
    """Every public corpus the app opens, one row each and the same columns.

    Read from the app's own catalogue (`dataset_registry.public_catalogue`), the list the
    Dataset library draws its rows from, so a corpus added there is listed here.
    """
    from scanpath_studio.ui.dataset_registry import public_catalogue

    lines = [
        "| " + " | ".join(_PUBLIC_DATASET_COLUMNS) + " |",
        "|" + " --- |" * len(_PUBLIC_DATASET_COLUMNS),
    ]
    lines += [
        "| " + " | ".join(_public_dataset_row(entry)) + " |"
        for entry in public_catalogue()
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Recognized column names
# ---------------------------------------------------------------------------

#: What each fixation column the import offers under *Extra fields to keep*
#: holds, by the name the app reads it under (`data.FIX_OPTIONAL_FIELDS`).
_EXTRA_FIXATION_FIELDS = {
    "pass_index": "Reading pass",
    "saccade_type": "Saccade type",
    "saccade_amplitude": "Saccade amplitude (px)",
    "next_saccade_amplitude_deg": "Outgoing saccade: amplitude (°)",
    "prev_saccade_amplitude_deg": "Incoming saccade: amplitude (°)",
    "next_saccade_start_x": "Outgoing saccade: start X (px)",
    "next_saccade_start_y": "Outgoing saccade: start Y (px)",
    "next_saccade_end_x": "Outgoing saccade: end X (px)",
    "next_saccade_end_y": "Outgoing saccade: end Y (px)",
    "next_saccade_duration_ms": "Outgoing saccade: duration (ms)",
    "next_saccade_peak_velocity_deg_s": "Outgoing saccade: peak velocity (°/s)",
    "eye": "Tracked eye",
    "is_blink": "Blink (true/false)",
    "is_fixation_adjusted": "The study corrected which word or character the fixation counts for (true/false)",
    "blink_before": "Fixation right before a blink (true/false)",
    "blink_after": "Fixation right after a blink (true/false)",
    "blink_around": "Blink next to the fixation (`BEFORE`, `AFTER`, `BOTH` or `NONE`)",
}


def _code_list(names: Iterable[str]) -> str:
    return ", ".join(f"`{name}`" for name in names)


def _shared_field_keys() -> list[str]:
    """The fields all three tables detect from the same column names."""
    from scanpath_studio.dataio.data_fields import FIELD, FIELDS, TableKind

    return [
        field.key
        for field in FIELDS[TableKind.RAW_GAZE]
        if all(
            (table, field.key) in FIELD
            and FIELD[table, field.key].candidates == field.candidates
            and not FIELD[table, field.key].word_key
            for table in TableKind
        )
    ]


def _form_position(field: Field) -> int:
    """Where the import screen lists ``field``; last when it is not on it."""
    from scanpath_studio.dataio.data_fields import ALTERNATIVES, BOX_ROW, FORM_ORDER

    order = FORM_ORDER[field.table]
    if field.key in order:
        return order.index(field.key)
    either = ALTERNATIVES.get(field.table)
    if either and any(field.key in keys for keys in either.groups.values()):
        return order.index(BOX_ROW)
    return len(order)


def _detected_names(field: Field) -> str:
    """Every column name auto-detection takes for ``field``, in its order."""
    from scanpath_studio.dataio.data import _EXACT_ONLY_CANDIDATES
    from scanpath_studio.shared.constants import WORD_KEY

    names = _code_list(((WORD_KEY,) if field.word_key else ()) + field.candidates)
    exact = _EXACT_ONLY_CANDIDATES.get(field.table, {}).get(field.key)
    if exact is not None:
        names += f", `{exact.name}`"
        if exact.beside:
            names += f" (beside {_code_list(exact.beside)})"
    return names or "None: choose the column yourself"


def _where_mapped(field: Field, *, shared: bool) -> str:
    """A note for a field the import screen has no row for, else nothing."""
    from scanpath_studio.dataio.data_fields import FIELD, Place, TableKind

    if field.place is Place.RESOLVED:
        return "<br>*Filled in automatically, not on the import screen*"
    if field.place is Place.OFF:
        return "<br>*In Python and on the command line only*"
    if shared and any(FIELD[t, field.key].place is Place.OFF for t in TableKind):
        return (
            "<br>*On the import screen for Raw gaze only; for the other tables, "
            "in Python and on the command line*"
        )
    return ""


def _field_row(field: Field, *, shared: bool = False) -> str:
    from scanpath_studio.dataio.data_fields import ALTERNATIVES, MEASURES, Place

    if field.place is Place.MEASURE:
        label = MEASURES[field.key.removeprefix("measure_")].name
    else:
        label = field.label or field.key.replace("_", " ").capitalize()
    either = ALTERNATIVES.get(field.table)
    if field.required:
        needed = "Yes"
    elif either and any(field.key in keys for keys in either.groups.values()):
        needed = "One set"
    else:
        needed = "No"
    names = _detected_names(field) + _where_mapped(field, shared=shared)
    return f"| {_cell(label)}<br>`{field.key}` | {needed} | {names} |"


def _metadata_rows() -> list[str]:
    from scanpath_studio.dataio.metadata import ID_CANDIDATES

    return [
        f"| {grain.plural.capitalize()} table: {grain.capitalize()} ID "
        f"| Yes | {_code_list(names)} |"
        for grain, names in ID_CANDIDATES.items()
    ]


def _extra_fixation_rows() -> list[str]:
    """The optional fixation columns, the name that wins first: normalization
    lets a later registry entry overwrite an earlier one."""
    from scanpath_studio.dataio.data import FIX_OPTIONAL_FIELDS

    sources: dict[str, list[str]] = {}
    for source, name, _kind, category in FIX_OPTIONAL_FIELDS:
        if category == "fixation":
            sources.setdefault(name, []).append(source)
    return [
        f"| {_EXTRA_FIXATION_FIELDS[name]} | No | {_code_list(reversed(columns))} |"
        for name, columns in sources.items()
    ]


def column_names_table(group: str) -> str:
    """The columns the import recognizes, one row per field.

    ``group`` is a table (``"fixations"``, ``"words"`` or ``"raw_gaze"``: the
    fields only it has), ``"shared"`` (the fields every table has),
    ``"metadata"``, ``"measures"`` or ``"extra_fixations"``. Read from what
    auto-detection itself tries (`data_fields.FIELDS`), so a name it learns is
    listed here; a new extra fixation column without a description fails the
    build.
    """
    from scanpath_studio.dataio.data_fields import FIELD, FIELDS, Place, TableKind

    shared = _shared_field_keys()
    if group == "metadata":
        rows = _metadata_rows()
    elif group == "extra_fixations":
        rows = _extra_fixation_rows()
    else:
        if group == "shared":
            fields = [FIELD[TableKind.RAW_GAZE, key] for key in shared]
        elif group == "measures":
            fields = [f for f in FIELDS[TableKind.WORDS] if f.place is Place.MEASURE]
        else:
            fields = [
                f
                for f in FIELDS[TableKind(group)]
                if f.key not in shared and f.place is not Place.MEASURE
            ]
            fields.sort(key=_form_position)
        rows = [_field_row(field, shared=group == "shared") for field in fields]
    return "\n".join(
        [
            '<div class="sps-reference-table sps-option-table sps-column-table" markdown>',
            "",
            "| Field | Required | Recognized column names |",
            "| --- | --- | --- |",
            *rows,
            "",
            "</div>",
        ]
    )


# ---------------------------------------------------------------------------
# Changelog
# ---------------------------------------------------------------------------

_RELATIVE_LINK = re.compile(r"\]\((?!https?://|mailto:|#)([^)\s]+)\)")


def docs_channel() -> Channel:
    """The edition selected by the docs build."""
    channel = os.environ.get("SCANPATH_DOCS_CHANNEL", "dev")
    if channel not in {"stable", "dev"}:
        raise ValueError(f"Unknown docs channel {channel!r}. Use stable or dev.")
    return channel


def whats_new() -> str:
    """Use the release section and, on Dev, the changes waiting for release."""
    from changelog_fragments import load, render
    from changelog_notes import extract

    sections = []
    if docs_channel() == "dev":
        fragments, errors = load()
        if errors:
            raise ValueError("\n".join(errors))
        sections.extend(
            [
                "## In development",
                render(fragments) or "There are no unreleased changes listed.",
            ]
        )
    notes = extract(
        (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), __release__, "markdown"
    )
    if not notes:
        raise ValueError(f"Missing release notes for v{__release__}")
    tag_url = f"{REPO_URL}/blob/v{__release__}/"
    label = "Prerelease" if Version(__release__).is_prerelease else "Release"
    sections.extend(
        [
            f"## {label} v{__release__}",
            _RELATIVE_LINK.sub(lambda m: f"]({tag_url}{m[1]})", notes),
        ]
    )
    # The release archive keeps the issue links. In the app docs each entry
    # ends with the change itself.
    return re.sub(
        r" \(\[#\d+\]\(https://github\.com/[^\n]+\)\)$",
        "",
        "\n\n".join(sections),
        flags=re.MULTILINE,
    )


# ---------------------------------------------------------------------------
# CLI reference
# ---------------------------------------------------------------------------


def _parsers() -> dict:
    from scanpath_studio import cli

    return {
        "render": cli._render_parser,
        "export": cli._export_parser,
        "analyze": cli._analyze_parser,
        "corpus": cli._corpus_parser,
        "recipe": cli._recipe_parser,
        "draft": cli._draft_parser,
        "texts": cli._texts_parser,
        "check": cli._check_parser,
        "add": cli._add_parser,
        "remove": cli._remove_parser,
        "annotations export": lambda: cli._annotations_action_parser("export"),
        "annotations import": lambda: cli._annotations_action_parser("import"),
        "open": cli._open_parser,
        "cache": cli._cache_parser,
        "version": cli._version_parser,
        "cite": cli._cite_parser,
    }


#: A tracker-style id as a CLI help string may cite one — ``(ABC-8)``, a
#: leading ``ABC-7:`` or ``ABC-2 `` — which a reader of the reference has no
#: use for.
_ID = r"[A-Z]{2,5}-\d+"
_ID_PARENTHETICAL = re.compile(rf"\s*\((?:{_ID}(?:,\s*)?)+\)")
_ID_LEAD = re.compile(rf"^{_ID}:?\s+")


def _without_ids(text: str) -> str:
    text = _ID_LEAD.sub("", _ID_PARENTHETICAL.sub("", text))
    return text[:1].upper() + text[1:]


def _cell(text: str) -> str:
    """One table cell: HTML-safe, single-line, pipes escaped, flags as code."""
    text = html.escape(_without_ids(" ".join(text.split())), quote=False)
    # `[,symbol=S]` would otherwise read as a reference-style link, which
    # mkdocs-autorefs then fails to resolve.
    for char in "|*[]":
        text = text.replace(char, "\\" + char)
    return re.sub(r"(?<![`\w-])(--[a-z][a-z0-9-]*)", r"`\1`", text)


# ---------------------------------------------------------------------------
# API reference
# ---------------------------------------------------------------------------


def expand_corpus_loaders(markdown: str) -> str:
    """Give mkdocstrings and the API index the same public dataset loaders."""
    marker = "<!-- public-corpus-loaders -->"
    if marker not in markdown:
        return markdown

    from scanpath_studio.dataio.corpus_keys import LOADER_MODULES

    entries = (
        f"::: scanpath_studio.{module}.{name}"
        for name, module in LOADER_MODULES.items()
    )
    return markdown.replace(marker, "\n\n".join(entries))


def api_index(page: str = "api.md") -> str:
    """The Python API page's at-a-glance table: every function it documents,
    under its section, with the first line of its docstring.

    Read off the page's own ``::: path`` lines, so the table lists exactly what
    the page documents, in its order.
    """
    import importlib

    out = ["| Function | What it does |", "| --- | --- |"]
    section = None
    markdown = (ROOT / "docs" / page).read_text(encoding="utf-8")
    for line in expand_corpus_loaders(markdown).splitlines():
        if line.startswith("## "):
            section = line[3:].strip()
        elif line.startswith("::: "):
            if section is not None:
                # The section's own row, heading the functions under it.
                out.append(f"| **{section}** | |")
                section = None
            path = line[4:].strip()
            module, _, name = path.rpartition(".")
            obj = getattr(importlib.import_module(module), name)
            summary = (inspect.getdoc(obj) or "").split("\n\n")[0]
            summary = " ".join(summary.split()).replace("|", "\\|")
            out.append(f"| [`{name}`][{path}] | {summary} |")
    return '<div class="sps-reference-table sps-api-index" markdown>\n\n' + (
        "\n".join(out) + "\n\n</div>"
    )


def _flag_rows(
    actions: Iterable[argparse.Action], formatter: argparse.HelpFormatter
) -> list[str]:
    """One reference table: a row per flag, its value, default and help."""
    out = [
        "| Option | Value | Default | Description |",
        "| --- | --- | --- | --- |",
    ]
    for action in actions:
        # One alias a line: the column stays as narrow as the longest flag.
        flags = "<br>".join(f"`{flag}`" for flag in action.option_strings)
        if action.nargs == 0:
            value = "switch"
        elif action.choices and action.nargs in (None, "?"):
            # One code span per choice, so a long set can wrap between them.
            value = ", ".join(f"`{choice}`" for choice in action.choices)
        else:
            metavar = formatter._get_default_metavar_for_optional(action)
            value = f"`{formatter._format_args(action, metavar)}`"
        if action.required:
            default = "required"
        elif action.nargs == 0 or action.default in (None, argparse.SUPPRESS):
            # A switch's default is simply not being given; printing the
            # value it stores (`--no-words` → True) would read as "on".
            default = "—"
        else:
            default = f"`{action.default}`"
        description = _cell(formatter._expand_help(action)) if action.help else ""
        out.append(f"| {flags} | {value} | {default} | {description} |")
    return ['<div class="sps-reference-table sps-flag-table" markdown>', "", *out]


def _visible_actions(group: argparse._ArgumentGroup) -> list[argparse.Action]:
    return [
        action
        for action in group._group_actions
        if action.help != argparse.SUPPRESS
        and not isinstance(action, argparse._HelpAction)
    ]


def _reference_heading(level: str, topic: str) -> str:
    """Keep published reference anchors when a plot control changes its name."""
    anchor = {"Screen & framing": "figure-canvas", "Hover fields": "hover"}.get(topic)
    return f"{level} {topic}" + (f" {{ #{anchor} }}" if anchor else "")


def cli_reference(command: str, *, heading: str = "") -> str:
    """Every flag of one subcommand, one table per argument group.

    Walks the parser the command itself parses with, so a flag cannot exist
    without appearing here, and its default and help are the ones ``--help``
    prints. ``render`` is split by topic instead (`_render_flag_topics`), under
    ``heading``-level headings (``"###"``), since its figure group alone holds
    over a hundred flags.
    """
    parser = _parsers()[command]()
    formatter = parser._get_formatter()
    if command == "render":
        out = []
        for topic, actions in _render_flag_topics(parser).items():
            out += [
                _reference_heading(heading, topic),
                "",
                *_flag_rows(actions, formatter),
            ]
            out += ["", "</div>", ""]
        return "\n".join(out)
    groups = [(g.title, _visible_actions(g)) for g in parser._action_groups]
    # `open`'s and `export`'s figure flags are `render`'s own, listed under
    # render flags.
    groups = [
        (title, actions)
        for title, actions in groups
        if actions
        and not (command in ("open", "export") and title.startswith("figure ("))
    ]
    out = []
    for title, actions in groups:
        if len(groups) > 1:
            out += [f"**{_cell(title)}**", ""]
        out += [*_flag_rows(actions, formatter), "", "</div>", ""]
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Figure options
# ---------------------------------------------------------------------------

#: The figure-option sections, named and ordered like the sections of the
#: app's Plot controls; the ``render`` flags are listed under the same
#: headings. Every figure option belongs to exactly one: `_option_topics`
#: refuses an option none of them names, so a new option fails the docs build
#: until it has a place.
OPTION_TOPICS: dict[str, tuple[str, ...]] = {
    "Fixations": (
        "show_fixations",
        "fixation_color",
        "color_by",
        "color_by_line",
        "fixation_colorscale",
        "fixation_color_range",
        "fixation_opacity",
        "fixation_symbol",
        "hollow_fixations",
        "fixation_outline_color",
        "fixation_outline_width",
        "marker_size_scale",
        "marker_size_range",
        "marker_duration_range",
        "show_fixation_colorbar",
        "fixation_colorbar_orientation",
        "fixation_colorbar_length",
        "fixation_colorbar_thickness",
        "fixation_colorbar_tickangle",
        "fixation_colorbar_tickfont_size",
        "show_fixation_index",
        *INDEX_LABEL_OPTIONS,
        "fixation_snap_to_line",
        "fixation_snap_position",
    ),
    "Saccades": (
        "show_saccades",
        "saccade_color",
        "saccade_style",
        "saccade_width",
        "saccade_opacity",
        "show_saccade_arrows",
        "saccade_arrow_size",
        "saccade_arrow_position",
        "saccade_render_mode",
        "saccade_source",
        "saccade_color_mode",
        "saccade_type_colors",
    ),
    "Stimulus": (
        "show_text",
        "redact_text",
        "line_spacing",
        "scale_text_to_boxes",
        "text_color",
        "font_color",
        "highlight_column",
        "highlight_tags",
        "highlight_text_color",
        "highlight_style",
        "highlight_border_color",
        "selected_words",
        "selected_word_style",
        "selected_word_color",
        "show_stimulus_image",
        "stimulus_image",
        "stimulus_image_size",
        "stimulus_image_origin",
        "stimulus_image_opacity",
    ),
    "Word boxes": (
        "show_word_boxes",
        "word_box_color",
        "word_box_line_opacity",
        "word_box_fill_color",
        "word_box_fill_opacity",
    ),
    "Heatmap": (
        "show_heatmap",
        "heatmap_style",
        "heatmap_metric",
        "heatmap_colorscale",
        "heatmap_norm",
        "heatmap_color_range",
        "heatmap_opacity",
        "heatmap_sigma_px",
        "heatmap_column",
        "heatmap_title",
        "show_heatmap_colorbar",
        "heatmap_colorbar_orientation",
        "heatmap_colorbar_length",
        "heatmap_colorbar_thickness",
        "heatmap_colorbar_tickangle",
        "heatmap_colorbar_tickfont_size",
    ),
    "Raw gaze": (
        "show_raw_gaze",
        "raw_gaze_color_mode",
        "raw_gaze_color",
        "raw_gaze_marker_size",
        "raw_gaze_opacity",
        "show_raw_gaze_legend",
        "show_raw_gaze_colorbar",
        "raw_gaze_colorbar_orientation",
        "raw_gaze_colorbar_length",
        "raw_gaze_colorbar_thickness",
        "raw_gaze_colorbar_tickangle",
        "raw_gaze_colorbar_tickfont_size",
    ),
    "Filters & highlights": (
        "fixation_flags",
        "selected_fixations",
        "selected_fixation_symbol",
        "selected_fixation_color",
        "saccade_types",
    ),
    "Screen & framing": (
        "background_color",
        "fit_to_monitor",
        "crop_margin",
        "x_range",
        "y_range",
        "show_plot_frame",
        "plot_frame_color",
    ),
    "Axes": (
        "show_coordinate_grid",
        "coordinate_grid_spacing",
        "coordinate_grid_font_size",
        "x_field",
        "y_field",
        "reverse_x_axis",
        "reverse_y_axis",
        "x_axis_title",
        "x_tick_step",
        "x_tick_suffix",
        "chart_x_range",
        "y_axis_title",
        "y_axis_title_position",
        "y_tick_step",
        "y_tick_suffix",
        "chart_y_range",
    ),
    "Title & labels": (
        "illustration_text",
        "illustration_reasons",
        "title_font_size",
        "caption_font_size",
        "caption_color",
        "show_credit",
    ),
    "Hover fields": (
        "word_hover_fields",
        "word_hover_measure",
        "fixation_hover_fields",
    ),
    "Legends": (
        "legend_layout",
        "show_color_legend",
        "show_highlight_legend",
        "show_saccade_type_legend",
        "show_duration_size_legend",
    ),
    "Replay": (
        "highlight_current_word",
        "anim_grid_step_ms",
        "anim_max_frames",
        "gaze_history",
        "gaze_trail_ms",
        "gaze_hold",
        "gaze_fade",
        "grow_fixations",
        "fade_fixations",
        "grow_start",
        "fade_opacity",
        "trail_fixations",
        "trail_length",
        "gaze_spotlight",
        "spotlight_size",
        "spotlight_shade",
        "estimate_onsets",
        "fixation_gap_ms",
    ),
    "Compare": (
        "label_a",
        "label_b",
        "style_a",
        "style_b",
        "show_legend",
        "compare_stimulus",
        "words_b",
        "fixations_b",
        "fixation_flags_b",
        "stimulus_image_b",
        "stimulus_image_size_b",
        "stimulus_image_origin_b",
    ),
    "Drift correction": ("show_connectors", "connector_y"),
}

#: The ``render`` flags that set no single figure option, by the topic they
#: are listed under. The rest are placed through the option they set.
_FLAG_TOPICS = {
    "--word-hover-fields-json": "Hover fields",
    "--fixation-hover-fields-json": "Hover fields",
    "--palette": "Fixations",
    "--fixation-index-range": "Filters & highlights",
    "--illustration": "Title & labels",
    "--illustration-label": "Title & labels",
    "--canvas": "Screen & framing",
    "--crop-to-data": "Screen & framing",
    "--font-size": "Stimulus",
    "--font-family": "Stimulus",
    "--sample-raw-gaze": "Raw gaze",
    "--raw-gaze-schema": "Raw gaze",
    "--title": "Title & labels",
    "--caption": "Title & labels",
    "--playback-speed": "Replay",
    "--no-autoplay": "Replay",
    "--width": "Size and export",
    "--height": "Size and export",
    "--scale": "Size and export",
    "--width-mm": "Size and export",
    "--proof-width-mm": "Size and export",
    "--width-in": "Size and export",
    "--dpi": "Size and export",
    "--separable-layers": "Size and export",
    "--compact-png": "Size and export",
    "--frame-cap": "Size and export",
    "--print-code": "Size and export",
    "--print-code-explicit": "Size and export",
    # Only with SCANPATH_EXPERIMENTAL=1, which the published site is built
    # without; the test suite runs with it.
    "--drift-correction": "Drift correction",
    "--drift-connectors": "Drift correction",
}

#: `render`'s argument groups other than the figure one, by the heading they
#: are listed under (matched on the title's first word).
_RENDER_GROUP_TOPICS = {
    "options": "Trial and output",
    "input": "Input",
    "comparison": "Compare",
}


def _figure_kinds() -> dict:
    """Each builder's options, by name: default, choices, flags, description."""
    from scanpath_studio import api

    return {
        "plot": api.figure_options("static", choices=True),
        "animate": api.figure_options("animation", choices=True),
        "compare": api.figure_options("comparison", choices=True),
    }


def _figure_views(kinds: dict[str, Any]) -> dict[str, set[str]]:
    """Include the named Python and CLI comparison arguments in the reference."""
    from scanpath_studio import api

    animation = kinds["animate"]
    compare = set(kinds["compare"]) | (
        set(inspect.signature(api.compare_scanpaths).parameters) & animation.keys()
    )
    # The CLI sends both labels through labels= and B's filters through style_b,
    # so a still comparison draws them though its builder takes neither.
    routed = {"label_a", "label_b", "fixation_flags_b"}
    return {
        "Single plot": drawn_in(kinds["plot"], Mode.STATIC),
        "Single replay": drawn_in(animation, Mode.REPLAY),
        "Compare": drawn_in(compare, Mode.COMPARISON) | routed,
        "Compare + Replay": drawn_in(animation, Mode.CO_REPLAY),
    }


def _option_topics(names: Iterable[str]) -> dict[str, str]:
    """Option name → its section, refusing one no section (or two) names."""
    topic_of: dict[str, str] = {}
    for topic, members in OPTION_TOPICS.items():
        for name in members:
            if name in topic_of:
                raise RuntimeError(f"{name} is under {topic_of[name]} and {topic}")
            topic_of[name] = topic
    unplaced = sorted(set(names) - set(topic_of))
    stale = sorted(set(topic_of) - set(names))
    if unplaced or stale:
        raise RuntimeError(
            f"OPTION_TOPICS is out of date: unplaced {unplaced}, unknown {stale}"
        )
    return topic_of


def _render_flag_topics(
    parser: argparse.ArgumentParser,
) -> dict[str, list[argparse.Action]]:
    """``render``'s flags by topic: trial and input first, then the figure
    sections in `OPTION_TOPICS` order, then size and export, then comparison."""
    kinds = _figure_kinds()
    topic_of = _option_topics(set().union(*kinds.values()))
    flag_topic = {
        flag: topic_of[name] for name in topic_of for flag in option_flags(name)
    } | _FLAG_TOPICS
    order = [
        "Trial and output",
        "Input",
        *OPTION_TOPICS,
        "Size and export",
    ]
    # Compare's flags stay together after everything they style.
    order.remove("Compare")
    order.append("Compare")
    topics: dict[str, list[argparse.Action]] = {topic: [] for topic in order}
    for group in parser._action_groups:
        group_topic = _RENDER_GROUP_TOPICS.get(group.title.split()[0].rstrip(":"))
        for action in _visible_actions(group):
            if group_topic is not None and group_topic != "Compare":
                topic = group_topic
            else:
                topic = next(
                    (flag_topic[f] for f in action.option_strings if f in flag_topic),
                    topic_of.get(action.dest, group_topic),
                )
            if topic is None:
                raise RuntimeError(
                    f"{action.option_strings} has no topic: add it to _FLAG_TOPICS"
                )
            topics[topic].append(action)
    return {topic: actions for topic, actions in topics.items() if actions}


def _default_cell(value: object) -> str:
    text = repr(value)
    if len(text) > 40:
        return f"`{type(value).__name__}`, see `figure_options()`"
    return f"`{text}`"


_TWO_SCANPATH_NOTES = {
    "marker_size_range": " Each scanpath uses this range unless its style supplies one.",
    "raw_gaze_color": " In Compare, set `raw_gaze_color` in `style_a` or `style_b`.",
    "label_a": " In Python, pass `labels=(a, b)` to `compare_scanpaths`.",
    "label_b": " In Python, pass `labels=(a, b)` to `compare_scanpaths`.",
    "fixation_flags_b": (
        " In Python, pass `style_b={'fixation_flags': flags}` to `compare_scanpaths`."
    ),
}


def _two_scanpath_note(name: str) -> str:
    """How an option is set for each scanpath of two, or ``""``."""
    if name in STYLE_KEYS_FOR_TWO_SCANPATHS:
        key = STYLE_KEYS_FOR_TWO_SCANPATHS[name]
        return f" For two scanpaths, set `{key}` in `style_a` or `style_b`."
    return _TWO_SCANPATH_NOTES.get(name, "")


def figure_options_reference(*, heading: str = "##") -> str:
    """Every figure keyword, by section: its default, its ``render`` flag, what
    it does, the values it takes, and the views where it affects the figure.

    Built from ``api.figure_options(choices=True)``: the defaults the builders
    render with, the flags the Share tab's Code writes, and the description of
    the flag that changes each default. A flag the ``render`` parser does not
    have fails the docs build rather than being printed.
    """
    from scanpath_studio import cli
    from scanpath_studio.shared.constants import drift_correction_enabled

    kinds = _figure_kinds()
    views = _figure_views(kinds)
    render_flags = {
        flag
        for action in cli._render_parser()._actions
        for flag in action.option_strings
    }
    topic_of = _option_topics(set().union(*kinds.values()))
    out = []
    for topic, names in OPTION_TOPICS.items():
        if topic == "Drift correction" and not drift_correction_enabled():
            # Set by an experimental feature: the published site leaves it out.
            continue
        out += [
            _reference_heading(heading, topic),
            "",
            '<div class="sps-reference-table sps-option-table" markdown>',
            "",
            "| Option and `render` flag | Default | Description |",
            "| --- | --- | --- |",
        ]
        for name in names:
            assert topic_of[name] == topic
            option = next(k[name] for k in kinds.values() if name in k)
            default, flags = option["default"], option["flags"]
            unknown = [flag for flag in flags if flag not in render_flags]
            if unknown:
                raise RuntimeError(f"{name}: {unknown} is not a `render` flag")
            description = _cell(option["description"])
            values_of = option["choices"]
            if values_of:
                values = ", ".join(f"`{c!r}`" for c in values_of)
                description += f" One of {values}."
            description += _two_scanpath_note(name)
            active = [view for view, options in views.items() if name in options]
            if not active:
                raise RuntimeError(f"{name} has no render view")
            if len(active) < len(views):
                description += f"<br>*{', '.join(active)}.*"
            # The flags go under the name, so the description keeps the width.
            names_cell = "<br>".join([f"`{name}`", *(f"`{f}`" for f in flags)])
            out.append(f"| {names_cell} | {_default_cell(default)} | {description} |")
        out += ["", "</div>", ""]
    return "\n".join(out)


def option_views_reference(*, heading: str = "##") -> str:
    """The options that change fewer than all four views, grouped by the views
    they change: each field's views in `figure_fields.FIELDS`, as the option
    tables name them row by row."""
    from scanpath_studio.shared.constants import drift_correction_enabled

    views = _figure_views(_figure_kinds())
    view_order = list(views)
    unpublished = (
        set() if drift_correction_enabled() else set(OPTION_TOPICS["Drift correction"])
    )
    groups: dict[tuple[str, ...], list[str]] = {}
    for names in OPTION_TOPICS.values():
        for name in names:
            active = tuple(view for view, options in views.items() if name in options)
            if name not in unpublished and len(active) < len(views):
                groups.setdefault(active, []).append(name)
    out = [
        _reference_heading(heading, "Options for fewer than four views"),
        "",
        "Every option not listed here changes all four views.",
        "",
        '<div class="sps-reference-table" markdown>',
        "",
        "| Views | Options |",
        "| --- | --- |",
    ]
    for active in sorted(
        groups, key=lambda a: (-len(a), [view_order.index(v) for v in a])
    ):
        options = ", ".join(f"`{name}`" for name in groups[active])
        out.append(f"| {', '.join(active)} | {options} |")
    out += ["", "</div>", ""]
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Figures
# ---------------------------------------------------------------------------

#: The app's own figure config (`tabs.render_true_scale_chart`): Plotly's zoom
#: re-lays-out the axes and leaves markers and text at their pixel sizes, which
#: is exactly what the true-scale embed exists to avoid. No "Share chart…"
#: upload to Plotly Cloud, as in the app (`figure_style.PLOTLY_CONFIG`).
_PLOT_CONFIG = {
    "showSendToCloud": False,
    "displaylogo": False,
    "responsive": False,
    "modeBarButtonsToRemove": [
        "zoom2d",
        "pan2d",
        "select2d",
        "lasso2d",
        "zoomIn2d",
        "zoomOut2d",
        "autoScale2d",
        "resetScale2d",
    ],
}


def saccade_class_legend() -> list[tuple[str, str]]:
    """The reading classes' labels and colours, as the app draws them."""
    from scanpath_studio.figures.figure_style import (
        SACCADE_CLASS_COLORS,
        SACCADE_CLASS_LABELS,
        SACCADE_CLASS_ORDER,
    )

    return [
        (SACCADE_CLASS_LABELS[c], SACCADE_CLASS_COLORS[c]) for c in SACCADE_CLASS_ORDER
    ]


def first_sentence_replay() -> str:
    """Show just the first sentence of a Sample data paragraph on the home page."""
    from scanpath_studio import api

    reader, trial = "l37_273", "l37_273_2_2_6_Ele"
    # The sentence's part of the screen, in pixels, moved to the origin.
    left, top, width, height = 330, 130, 1042, 160
    words, fixations = (
        frame[(frame["trial_id"] == trial) & (frame["screen_id"] == "Paragraph")]
        for frame in api.load_sample_data(names="canonical")
    )
    sentence = words[words["word_id"] <= 8]
    path = fixations.nsmallest(9, "order_in_trial")
    fig = api.animate_scanpath(
        sentence.assign(x=sentence["x"] - left, y=sentence["y"] - top),
        path.assign(x=path["x"] - left, y=path["y"] - top),
        reader,
        trial,
        # A replay sizes its text for a figure 960 px wide, and this one is 660.
        canvas_size=(round(width * 960 / 660), height),
        highlight_current_word=True,
        show_plot_frame=False,
        autoplay=False,
    )
    fig.update_layout(
        width=660,
        height=240,
        xaxis_range=(0, width),
        yaxis_range=(height, 0),
        dragmode=False,
        xaxis_fixedrange=True,
        yaxis_fixedrange=True,
    )
    return embed(fig)


def embed(
    fig: go.Figure,
    *,
    caption: str | None = None,
    legend: Sequence[tuple[str, str]] | None = None,
    preview: bool = False,
) -> str:
    """A figure for a docs page, drawn the way the app draws it.

    The figure's own JSON rides in the page, in its ``data-figure`` attribute,
    and ``javascripts/figures.js`` renders it at its exact pixel size and scales
    the whole block uniformly to the column — the app's true-to-scale rule, so
    word labels keep the size they were fitted to. Plotly itself is loaded only
    on a page that has a figure, from the site's own copy (``mkdocs_hooks.on_post_build``), never a CDN.
    ``legend`` is ``[(label, colour), …]``, drawn as swatches under the figure.
    ``preview`` disables interaction for gallery thumbnails; replays loop while visible.
    A replay also carries the app's player, so its ▶ Play keeps real time, and
    its frames packed, as the app's page does.
    """
    from plotly.io.json import to_json_plotly

    from scanpath_studio.figures.plots import replay_page

    width = int(fig.layout.width or 900)
    height = int(fig.layout.height or 600)
    # A replay keeps time on the app's own wall-clock player, not on
    # Plotly's frame queue; figures.js runs it once the plot is drawn — and the
    # script reads frames from the packed data on demand. It waits for ▶
    # on detail pages; gallery previews instead loop while visible. The docs
    # keep the figure's own controls, which `figures.js` drives.
    page = replay_page(fig, toolbar=False)
    if page is None:
        spec = json.loads(fig.to_json())
    else:
        figure_dict, player = page
        spec = json.loads(to_json_plotly(figure_dict))
        spec["player"] = player
        spec["layout"]["meta"]["scanpath_autoplay"] = preview
        if preview:
            spec["layout"]["meta"]["sps_preview_loop"] = True
            spec["layout"]["updatemenus"] = []
            spec["layout"]["sliders"] = []
    spec["config"] = {**_PLOT_CONFIG, "staticPlot": True} if preview else _PLOT_CONFIG
    # An attribute, not a `<script type="application/json">`: Material's instant
    # navigation re-creates every inline script in the new page from its text
    # alone, dropping the type, so the JSON would run as JavaScript and the
    # figure would be gone after a click from another page or a heading link.
    payload = html.escape(json.dumps(spec, separators=(",", ":")))
    # A <div>, not a <figure>: Material sizes figures to fit their content, and
    # the plot's content is positioned absolutely, so a figure collapses to 0.
    extra = ""
    if legend:
        items = "".join(
            f'<span class="sps-legend-item"><span class="sps-swatch" '
            f'style="background:{html.escape(color)}"></span>{html.escape(label)}</span>'
            for label, color in legend
        )
        extra += f'<p class="sps-legend">{items}</p>'
    if caption:
        extra += f'<p class="sps-caption">{html.escape(caption)}</p>'
    return (
        '<div class="sps-figure">'
        f'<div class="sps-plot" data-width="{width}" data-height="{height}" '
        f'style="aspect-ratio: {width} / {height}; max-width: {width}px" '
        f'data-figure="{payload}"></div>'
        f"{extra}</div>"
    )
