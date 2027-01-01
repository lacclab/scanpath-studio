"""Command-line interface for scanpath-studio.

Subcommands:
    scanpath-studio                 # launch the Streamlit app (default)
    scanpath-studio run [args…]     # same, forwarding extra args to streamlit
    scanpath-studio render …        # headless: render one trial to a file

``scanpath-studio --help`` lists every command. An argument starting with
``-`` (or a ``.py`` path) is forwarded to ``streamlit run``, so invocations
like ``scanpath-studio --server.port 8502`` work; an unknown command word is
an error.
"""

from __future__ import annotations

import argparse
import functools
import json
import os
import re
import shlex
import sys
import warnings
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from importlib import resources
from pathlib import Path
from typing import (
    TYPE_CHECKING,
    Any,
    NoReturn,
    TypeVar,
    assert_never,
    cast,
    overload,
)
from urllib.parse import unquote

import pandas as pd

from . import __version__
from .dataio import column_names as _cn
from .dataio.corpora import CORPORA
from .dataio.corpus_spec import NamedReadings, PublicCorpus
from .dataio.data_fields import column_fields
from .dataio.experimental_setup import Provenance
from .dataio.multipart import DatasetCanvas
from .dataio.selection import read_names
from .figures.code_snippet import (
    FIELD_FLAGS,
    SOURCE_DEMO,
    SOURCE_MULTIPLEYE,
    SnippetSource,
    field_flag,
    option_flags,
    source_canvas,
    source_screen_provenance,
)
from .figures.compared_readings import (
    ComparedReading,
    ReadingFiles,
    parse_compare_value,
)
from .figures.export_formats import (
    FORMAT_FIELDS,
    TABLE_FIELDS,
    TABLE_FORMATS,
    VIDEO_SCALE_BOUNDS,
)
from .figures.figure_defaults import expand_palette, figure_options, resolve_palette
from .figures.figure_fields import BY_NAME as FIELDS_BY_NAME
from .figures.figure_fields import (
    REPLAY,
    Choice,
    Color,
    Column,
    ComparisonWindow,
    Composite,
    Context,
    Many,
    Number,
    Pair,
    Switch,
    Text,
    cli_choice,
    fixation_window,
)
from .figures.figure_fields import choice as field_choice
from .figures.figure_fields import help_text as field_help
from .figures.figure_fields import parse as parse_field
from .figures.figure_fields import parse_text as parse_field_text
from .figures.figure_mode import Mode
from .figures.figure_output import (
    FigureOutput,
    Interactive,
    PanelProof,
    Publication,
    Sizes,
    Video,
    figure_output,
)
from .figures.figure_style import (
    DEFAULT_FIXATION_COLOR,
    FIXATION_FLAG_CATEGORIES,
    FIXATION_FLAG_MARKERS,
    FIXATION_FLAG_MODES,
    FONT_FAMILY,
    NO_SACCADE_TYPES,
    SACCADE_CLASS_COLORS,
    SACCADE_CLASS_EDITABLE,
    SACCADE_CLASS_ORDER,
    SACCADE_DASH_OPTIONS,
    palette_settings,
)
from .figures.settings_kinds import HEX_COLOR
from .shared.constants import (
    DEFAULT_STIMULUS_IMAGE_PATTERN,
    SAMPLE_DATA_NAME,
    drift_correction_enabled,
    eyelink_import_enabled,
    multipleye_format_enabled,
    parse_switch,
)
from .shared.link_names import (
    RENAMED_KEYWORDS,
    RENAMED_STYLE_KEYS,
    with_current_columns,
)
from .shared.session_keys import SELECTION_STATE_KEYS

if TYPE_CHECKING:
    from types import ModuleType

    import plotly.graph_objects as go

    from .api import ScanpathData
    from .dataio.data_health import HealthFinding
    from .dataio.experimental_setup import SetupSnapshot
    from .dataio.eyelink import StudyReport
    from .dataio.metadata import JoinReport
    from .dataio.setup_file import ImportSetup
    from .figures.code_snippet import ReproductionCode
    from .figures.compared_readings import CompareScanpath
    from .figures.export import ExportOptions
    from .figures.saved_view import SavedView
    from .figures.view_request import Comparison


def _spell_color(argv: list[str]) -> list[str]:
    """Every ``--…colour…`` flag as its ``--…color…`` name, so the British
    spelling works too."""
    out = []
    for token in argv:
        if isinstance(token, str) and token.startswith("--") and "colour" in token:
            flag, sep, value = token.partition("=")
            token = flag.replace("colour", "color") + sep + value
        out.append(token)
    return out


#: Flags the CLI no longer takes, with what replaces each, so an old script is
#: told the replacement instead of the nearest spelling.
_REMOVED_FLAGS = {
    "--compare-with": "use --compare-participant ID --compare-trial ID",
    "--colorbars": "the colour bars show without it",
    **{
        f"--colorbar-{setting}": (
            f"use --fixation-colorbar-{setting} and --heatmap-colorbar-{setting}"
        )
        for setting in ("orientation", "tickangle", "tickfont-size")
    },
}


#: Former flags that are no figure keyword's, spelled as their options.
_RENAMED_FLAG_WORDS = {
    "saccade_classes_c": "saccade_types_c",
    "saccade_classes_d": "saccade_types_d",
    "compare_saccade_classes": "compare_saccade_types",
    "compare_fix_index_range": "compare_fixation_index_range",
    "fix_schema": "fixation_schema",
    "compare_fix_schema": "compare_fixation_schema",
    "compare_fix_schema_c": "compare_fixation_schema_c",
    "compare_fix_schema_d": "compare_fixation_schema_d",
    "trial_parts_manifest": "trial_screens_manifest",
    "list_parts": "list_screens",
}
#: Former flags, and the flag each is read as.
_RENAMED_FLAGS = {
    f"{prefix}{old.replace('_', '-')}": f"{prefix}{name.replace('_', '-')}"
    for old, name in {**RENAMED_KEYWORDS, **_RENAMED_FLAG_WORDS}.items()
    for prefix in ("--", "--no-")
}


def _current_flags(argv: list[str]) -> list[str]:
    """Every former flag as its current one, so a saved command still runs."""
    out = []
    for token in argv:
        if isinstance(token, str) and token.startswith("--"):
            flag, sep, value = token.partition("=")
            token = _RENAMED_FLAGS.get(flag, flag) + sep + value
        out.append(token)
    return out


_N = TypeVar("_N")


class _ShortErrorParser(argparse.ArgumentParser):
    """A parser whose error is a few lines — the error, what replaces each
    removed flag, a "did you mean" for a misspelled one, and where every option
    is listed — instead of the usage block (``render``'s alone runs to ~125
    lines). The "did you mean" is our own difflib pass, so it works on
    3.11–3.13 too."""

    @overload
    def parse_known_args(
        self, args: Iterable[str] | None = None, namespace: None = None
    ) -> tuple[argparse.Namespace, list[str]]: ...
    @overload
    def parse_known_args(
        self, args: Iterable[str] | None, namespace: _N
    ) -> tuple[_N, list[str]]: ...
    @overload
    def parse_known_args(self, *, namespace: _N) -> tuple[_N, list[str]]: ...
    def parse_known_args(
        self, args: Iterable[str] | None = None, namespace: object = None
    ) -> tuple[object, list[str]]:
        args = sys.argv[1:] if args is None else list(args)
        return super().parse_known_args(_current_flags(_spell_color(args)), namespace)

    def _suggestions(self, message: str) -> str:
        import difflib

        match = re.match(r"unrecognized arguments: (.*)", message)
        if not match:
            return ""
        known = [
            flag
            for action in self._actions
            for flag in action.option_strings
            if flag.startswith("--")
        ]
        hints, replaced = [], []
        for token in match.group(1).split():
            flag = token.split("=")[0]
            if flag in _REMOVED_FLAGS:
                replaced.append(f"{flag} is gone; {_REMOVED_FLAGS[flag]}.")
            elif flag.startswith("--"):
                hints.extend(difflib.get_close_matches(flag, known, n=1))
        did_you_mean = [f"Did you mean {', '.join(hints)}?"] if hints else []
        return "\n".join([*replaced, *did_you_mean])

    def error(self, message: str) -> NoReturn:
        lines = [f"{self.prog}: error: {message}"]
        hint = self._suggestions(message)
        if hint:
            lines.append(hint)
        lines.append(f"`{self.prog} --help` lists every option.")
        self.exit(2, "\n".join(lines) + "\n")


def _drift_algorithm(value: str) -> str:
    """Validate ``--drift-correction`` against :data:`alignment.ALGORITHMS`.

    Used as an argparse ``type=`` callable so the alignment import (which pulls
    in scipy, ~0.7 s) is paid only when the flag is actually passed — plain
    ``render`` and ``render --help`` stay instant. An unknown name raises
    ``ArgumentTypeError``, so argparse exits non-zero listing the valid ones
    instead of forwarding the string to the API.
    """
    from .analysis.alignment import ALGORITHMS

    name = str(value).strip().lower()
    if name not in ALGORITHMS:
        raise argparse.ArgumentTypeError(
            f"unknown algorithm {value!r}; choose one of {', '.join(ALGORITHMS)}."
        )
    return name


def _palette_name(value: str) -> str:
    """``--palette``: a short name (``print``) or the app's."""
    try:
        return resolve_palette(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


def _colorscale_name(value: str) -> str:
    """Validate ``--heatmap-colorscale`` / ``--fixation-colorscale``.

    An argparse ``type=`` like :func:`_drift_algorithm`: a name Plotly doesn't
    know would otherwise surface as a ``PlotlyError`` traceback from deep inside
    the builder, after the data had already loaded."""
    import difflib

    from plotly.colors import get_colorscale, named_colorscales
    from plotly.exceptions import PlotlyError

    try:
        get_colorscale(str(value))
    except PlotlyError:
        names = named_colorscales()
        close = difflib.get_close_matches(str(value).lower(), names, n=3, cutoff=0.6)
        hint = f" Closest: {', '.join(close)}." if close else ""
        raise argparse.ArgumentTypeError(
            f"unknown colorscale {value!r}.{hint} Any Plotly named colorscale "
            "works, e.g. Viridis, Greens, Blues, Cividis; append _r to reverse one."
        )
    return str(value)


def _field_type(name: str) -> Callable[[str], object]:
    """An argparse ``type`` reading a figure field's value as the API does."""

    def read(value: str) -> object:
        try:
            return parse_field_text(name, value)
        except ValueError as exc:
            raise argparse.ArgumentTypeError(str(exc)) from None

    return read


def _choice_type(name: str) -> Callable[[str], str]:
    """An argparse ``type`` reading the choice option ``name`` in any spelling
    or alias, as its command-line spelling. A value it does not know is left
    as it is, for the flag's ``choices`` to refuse with the spellings."""

    def read(value: str) -> str:
        try:
            return cli_choice(parse_field(name, value))
        except ValueError:
            return value

    return read


def _cli_choices(name: str) -> list[str]:
    """The choice option ``name``'s values as a command line spells them."""
    return [cli_choice(value) for value in field_choice(name).values]


#: A help string's "(default: …)": a figure option's default is given on its
#: own, so its description leaves it out.
_DEFAULT_NOTE = re.compile(r"\s*\(default: [^()]*\)")


@functools.cache
def _render_flag_help() -> dict[str, str]:
    """Each ``render`` flag's help as ``--help`` prints it, on one line and
    without its "(default: …)"."""
    parser = _render_parser()
    formatter = parser._get_formatter()
    return {
        flag: " ".join(_DEFAULT_NOTE.sub("", formatter._expand_help(action)).split())
        for action in parser._actions
        if action.help and action.help != argparse.SUPPRESS
        for flag in action.option_strings
    }


def _describing_flag(flags: tuple[str, ...], default: object) -> str | None:
    """The flag whose help describes the option: the one that changes its
    default (``--heatmap`` for an option that is off, ``--no-heatmap`` for
    one that is on)."""
    if len(flags) > 1 and isinstance(default, bool):
        preferred = [flag for flag in flags if flag.startswith("--no-") == default]
        if preferred:
            return preferred[0]
    return flags[0] if flags else None


def option_description(name: str, default: object) -> str:
    """What the figure option ``name`` does: the help of the ``render`` flag
    that changes its ``default``, or its `figure_fields` entry's own words
    for an option no flag sets."""
    flag = _describing_flag(option_flags(name), default)
    if not flag:
        return field_help(name)
    helps = _render_flag_help()
    if flag not in helps:
        raise RuntimeError(
            f"The Code snippet sets {name} with {flag}, which is not a render "
            "flag with help."
        )
    return helps[flag]


def _json_field_list(value: str) -> list[str]:
    try:
        return _cn.json_field_list(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"Expected a JSON array of column names ({exc})."
        ) from None


def _fill_color(value: str) -> str:
    """Validate ``--word-box-fill-color`` — an argparse ``type=`` like
    :func:`_colorscale_name`. The fill is drawn at its own opacity, so it needs
    a color with RGB channels to put that alpha on; a name such as ``red``
    would otherwise fail only once the figure was being built."""
    from .figures.plots import color_with_alpha

    try:
        color_with_alpha(value, 1.0)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc))
    return str(value).strip()


#: The checks a generated flag's value gets beyond its field's own: a colour
#: scale Plotly knows, a fill colour with RGB channels to put an alpha on.
_FLAG_TYPES: Mapping[str, Callable[[str], str]] = {
    "fixation_colorscale": _colorscale_name,
    "heatmap_colorscale": _colorscale_name,
    "word_box_fill_color": _fill_color,
}


class _SaccadeColorShortcut(argparse.Action):
    """The two released shortcuts give the five-way coloring priority over the two-way fold."""

    def __call__(
        self,
        parser: argparse.ArgumentParser,  # noqa: ARG002 - argparse action signature
        namespace: argparse.Namespace,
        values: object,  # noqa: ARG002
        option_string: str | None = None,  # noqa: ARG002
    ) -> None:
        # The canonical choice action stores 'by-type'. Only the old shortcut
        # stores 'type', so a later explicit choice can always replace it.
        if getattr(namespace, self.dest, None) != "type":
            setattr(namespace, self.dest, self.const)


# Released switches that turn the corresponding field on or off.
_SWITCH_ON = {
    "show_word_boxes": ("--word-boxes",),
    "show_fixation_index": ("--fixation-index",),
    "show_saccade_arrows": ("--saccade-arrows",),
    "show_heatmap": ("--heatmap",),
    "show_coordinate_grid": ("--coordinate-grid",),
    "fixation_snap_to_line": ("--snap-fixations",),
    "reverse_x_axis": ("--reverse-x",),
    "reverse_y_axis": ("--reverse-y",),
    "show_credit": ("--credit",),
    "show_legend": ("--compare-legend",),
}
_SWITCH_OFF = {
    "show_word_boxes": ("--no-words",),
    "show_fixation_index": ("--no-order",),
    "show_text": ("--no-text", "--no-labels"),
    "show_fixations": ("--no-fixations",),
    "show_saccades": ("--no-saccades",),
    "show_raw_gaze": ("--no-raw-gaze",),
    "show_fixation_colorbar": ("--no-fixation-colorbar",),
    "show_heatmap_colorbar": ("--no-heatmap-colorbar",),
    "show_raw_gaze_colorbar": ("--no-raw-gaze-colorbar",),
    "show_plot_frame": ("--no-plot-frame",),
    "fit_to_monitor": ("--crop-to-data", "--no-full-monitor"),
    "show_color_legend": ("--no-color-legend",),
    "show_highlight_legend": ("--no-highlight-legend",),
}


def _add_switch(
    group: argparse._ArgumentGroup,
    name: str,
    help_text: str,
    *,
    default: bool | None = None,
) -> None:
    flag = field_flag(name)
    group.add_argument(
        flag,
        *_SWITCH_ON.get(name, ()),
        dest=name,
        action=argparse.BooleanOptionalAction,
        default=default,
        help=help_text,
    )
    if legacy := _SWITCH_OFF.get(name):
        group.add_argument(
            *legacy,
            dest=name,
            action="store_false",
            default=argparse.SUPPRESS,
            help=f"Alias for --no-{flag[2:]}.",
        )


def _add_field_flag(group: argparse._ArgumentGroup, name: str) -> None:
    """The flag generated from the option ``name``'s `figure_fields` entry
    (`code_snippet.field_flag`): a switch accepts either polarity, a
    choice takes its values' command-line spellings, a number is read as a
    finite one (whole for an ``integer`` entry) and held to the entry's
    ``bounds`` when it has them; a valued flag also takes the entry's
    released ``flags``. `_field_flag_values` hands its value to the
    builder."""
    option = FIELDS_BY_NAME[name]
    flags = (*option.flags, field_flag(name))
    match option:
        case Switch():
            _add_switch(group, name, option.help)
        case Choice():
            group.add_argument(
                *flags,
                dest=name,
                type=_choice_type(name),
                choices=_cli_choices(name),
                help=option.help,
            )
        case Pair():
            group.add_argument(
                *flags,
                dest=name,
                nargs=2,
                type=_field_type(name),
                metavar=option.metavar,
                help=option.help,
            )
        case Number():
            group.add_argument(
                *flags,
                dest=name,
                type=_field_type(name),
                metavar=option.metavar,
                help=option.help,
            )
        case Color() | Column() | Text():
            group.add_argument(
                *flags,
                dest=name,
                type=_FLAG_TYPES.get(name, str),
                metavar=option.metavar,
                help=option.help,
            )
        case Many() | Composite() | Context():
            raise TypeError(
                f"No flag is generated for {name}, a {type(option).__name__}."
            )
        case _:
            assert_never(option)


def _add_field_flags(group: argparse._ArgumentGroup, *names: str) -> None:
    for name in names:
        _add_field_flag(group, name)


#: The API keyword each schema flag stands for.
_SCHEMA_FLAGS = {
    "word_schema": "--word-schema",
    "fixation_schema": "--fixation-schema",
    "raw_gaze_schema": "--raw-gaze-schema",
}
#: The same, for the second comparison dataset's tables (B's).
_COMPARE_SCHEMA_FLAGS = {
    "word_schema": "--compare-word-schema",
    "fixation_schema": "--compare-fixation-schema",
    "raw_gaze_schema": "--compare-raw-gaze-schema",
}


def _add_schema_flags(
    group: argparse._ActionsContainer,
    *,
    screen_size: bool = True,
    setup_file: bool = True,
) -> None:
    """``--word-schema`` / ``--fixation-schema`` / ``--keep-columns`` (and
    ``--screen-size``, which ``add`` spells ``--canvas``) on ``render`` and
    ``analyze`` — the loader's own options."""
    for flag, table in (
        ("--word-schema", "--words"),
        ("--fixation-schema", "--fixations"),
    ):
        group.add_argument(
            flag,
            metavar="JSON",
            help=f"Column mapping for the {table} table, replacing auto-detection. "
            "A JSON object from each field to a column name, or the path of a "
            'JSON file holding one, e.g. \'{"trial": "TRIAL_INDEX", '
            '"word_id": "IA_ID", ...}\'. It is the dict '
            "api.load_scanpath_data takes. Needed only when a column isn't "
            "recognized, and the error then prints a mapping to start from.",
        )
    group.add_argument(
        "--keep-columns",
        nargs="+",
        metavar="COLUMN",
        default=None,
        help="More columns to keep through loading, under the names they have "
        "in your files (e.g. a pupil size), from whichever table has them. "
        "Without it, loading keeps only the mapped and recognized fields. A "
        "kept fixation column can be used by --color-by, an axis or a hover. "
        "Same as keep_columns= in api.load_scanpath_data.",
    )
    group.add_argument(
        "--derive",
        action="append",
        type=_derive_flag,
        metavar="REGEX",
        default=None,
        help="Make columns from each file's name before the columns are mapped, "
        "for IDs that are only in the file names: a regex whose named groups "
        "become columns, e.g. '(?P<participant>[^_]+)_fixations', read from "
        "the file names of the fixations and raw gaze you load (not the "
        "--compare-* ones), skipping a table it matches none of; or a JSON "
        "rule such as "
        '\'{"table": "words", "pattern": "...", "lower": true}\' (keys: '
        "pattern or split, table, column, lower; only a rule naming the words "
        "table reads its file names). Repeat it to apply several, "
        "in order. A derived column named like an ID (participant, trial, "
        "stimulus, text_id) fills that ID when the mapping leaves it empty. "
        "Same as derive= in api.load_scanpath_data and the app's Derive "
        "columns from text.",
    )
    group.add_argument(
        "--derive-split",
        dest="derive",
        action="append",
        type=_derive_split_flag,
        metavar="DELIMITER",
        help="Split each file's name on DELIMITER into columns source_file_1, "
        "source_file_2, … that the mapping can name. Applied in order with "
        "--derive. Same as derive={'split': DELIMITER}.",
    )
    if screen_size:
        group.add_argument(
            "--screen-size",
            metavar="WxH",
            help="The screen in px, e.g. 1920x1080, that gaze positions recorded "
            "as fractions of the screen (Gazepoint's FPOGX, Pupil Labs' "
            "normalized positions) are scaled to, unless the column mapping "
            "gives a screen_size. Default: --canvas where the command has it, "
            "else 2560x1440. Pixel positions are read as they are. Same as "
            "screen_size= in api.load_scanpath_data.",
        )
    if setup_file:
        _add_file_format_flags(group)
        _add_setup_file_flags(group)


def _add_file_format_flags(group: argparse._ActionsContainer) -> None:
    """How your own files are written and cleaned before their columns are
    read. Not on ``recipe``, whose mappings hold their own, and not for the
    ``--compare-*`` tables, whose mappings take the same settings."""
    group.add_argument(
        "--missing-code",
        dest="missing_codes",
        action="append",
        type=float,
        metavar="NUMBER",
        default=None,
        help="A number your tables write for a missing value, e.g. -99: every "
        "cell of a number column holding it is read as missing. Repeat it for "
        "several. Word text and participant, trial, text and screen IDs are "
        'left alone. For one table only, put "missing_codes": [-99] in its '
        "--word-schema, --fixation-schema or --raw-gaze-schema. Same as "
        "missing_codes= in api.load_scanpath_data and the app's Missing-value "
        "codes.",
    )
    group.add_argument(
        "--drop-repeated-rows",
        action="store_true",
        default=False,
        help="Leave out each row that repeats an earlier one of its table in "
        "every column loaded. Fixations need a Timestamp or Fixation ID column "
        "to tell a copy from an alike fixation. For scanpath B's "
        "tables, --compare-word-schema and --compare-fixation-schema take these "
        'settings, e.g. {"drop_repeated_rows": true}. '
        "Same as drop_repeated_rows=True "
        "in api.load_scanpath_data and the app's Remove repeated rows.",
    )
    group.add_argument(
        "--encoding",
        metavar="NAME",
        default=None,
        help="The encoding of your text files, when they are not UTF-8, e.g. "
        "cp1255 (Hebrew) or cp1251 (Cyrillic). Without it such a file is read "
        "as Western European. Same as encoding= in api.load_scanpath_data.",
    )
    group.add_argument(
        "--delimiter",
        metavar="CHARACTER",
        default=None,
        help="What separates the columns of your text files, when it is not "
        "found: a character, or one of comma, tab, semicolon, pipe and space "
        "(any run of spaces). Same as delimiter= in api.load_scanpath_data.",
    )
    group.add_argument(
        "--no-header",
        action="store_true",
        default=False,
        help="The first row of your text files holds data, not column names. "
        "The columns are named column_1, column_2, …, for --word-schema and "
        "--fixation-schema to map. Same as header=False in api.load_scanpath_data.",
    )


def _file_format_options(args: argparse.Namespace) -> dict[str, Any]:
    """`_add_file_format_flags`'s flags as the loaders' keywords."""
    return {
        "missing_codes": args.missing_codes,
        "drop_repeated_rows": args.drop_repeated_rows,
        "encoding": args.encoding,
        "delimiter": args.delimiter,
        "header": not args.no_header,
    }


def _screen_size(args: argparse.Namespace) -> tuple[int, int] | None:
    """The screen ``--screen-size`` gives, else ``--canvas``: what positions
    recorded as fractions of the screen are scaled to."""
    for dest, flag in (("screen_size", "--screen-size"), ("canvas", "--canvas")):
        if size := _parse_canvas(getattr(args, dest, None), flag):
            return int(size[0]), int(size[1])
    return None


def _compare_screen_size(args: argparse.Namespace) -> tuple[int, int] | None:
    """The second dataset's screen: ``--compare-canvas``, else
    :func:`_screen_size`'s."""
    size = _parse_canvas(getattr(args, "compare_canvas", None), "--compare-canvas")
    return (int(size[0]), int(size[1])) if size else _screen_size(args)


def _add_setup_file_flags(group: argparse._ActionsContainer) -> None:
    """``--merge-character-boxes`` and ``--setup-file``: what an import did
    beyond its mapping. Not on ``recipe``, which holds its own."""
    group.add_argument(
        "--merge-character-boxes",
        action="store_true",
        default=False,
        help="Merge a --words table of one box per character (Chinese, "
        "Japanese) into one box per word: the boxes of each word ID become the "
        "box around them. Same as merge_character_boxes=True in "
        "api.load_scanpath_data and the app's Merge character boxes into word "
        "boxes.",
    )
    group.add_argument(
        "--setup-file",
        metavar="PATH",
        type=_setup_file_flag,
        default=None,
        help="A setup saved with the import screen's Download setup file: load "
        "your --words, --fixations and --raw-gaze (not the --compare-* ones) "
        "as that import did, with its column mapping (where --word-schema, "
        "--fixation-schema or --raw-gaze-schema is not given; fields it leaves out "
        "are auto-detected), its Extract IDs from file names or columns lines (before "
        "--derive), its kept fields (with --keep-columns), its character-box "
        "merge and, where --canvas is not given, its screen. Same as "
        "setup_file= in api.load_scanpath_data.",
    )


def _setup_file_flag(value: str) -> ImportSetup:
    """``--setup-file``: the setup it names, read once."""
    from .dataio.setup_file import read_setup_file

    try:
        return read_setup_file(value)
    except (ValueError, OSError) as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


#: The loader flags that read your own files, by their `args` destination.
_OWN_FILE_FLAGS = (
    ("derive", "--derive"),
    ("setup_file", "--setup-file"),
    ("merge_character_boxes", "--merge-character-boxes"),
    ("missing_codes", "--missing-code"),
    ("drop_repeated_rows", "--drop-repeated-rows"),
    ("encoding", "--encoding"),
    ("delimiter", "--delimiter"),
    ("no_header", "--no-header"),
)


def _own_file_flag(args: argparse.Namespace) -> str | None:
    """The first loader flag given that reads your own files, or ``None``."""
    return next(
        (flag for dest, flag in _OWN_FILE_FLAGS if getattr(args, dest, None)), None
    )


def _refuse_sample_derive(args: argparse.Namespace) -> None:
    """Refuse a flag that reads your own files beside the sample data, and
    ``--merge-character-boxes`` without ``--words``: either would change
    nothing, silently. ``--derive`` and ``--setup-file`` still serve your own
    ``--raw-gaze``."""
    flag = _own_file_flag(args)
    if flag is None:
        return
    if getattr(args, "sample", False) and (
        not args.raw_gaze or flag == "--merge-character-boxes"
    ):
        raise SystemExit(f"--sample has no files of your own for {flag} to read.")
    if args.merge_character_boxes and not args.words:
        raise SystemExit(
            "--merge-character-boxes merges the boxes of the --words table; "
            "pass --words too."
        )


def _setup_canvas(args: argparse.Namespace) -> tuple[int, int] | None:
    """The screen ``--setup-file``'s recording setup states, for ``--canvas``
    with your own ``--words`` or ``--fixations``: a bundled dataset keeps its
    own screen."""
    if not (args.words or args.fixations):
        return None
    recording = args.setup_file.recording if args.setup_file else None
    if recording is None:
        return None
    return (int(recording.canvas_width), int(recording.canvas_height))


def _derive_flag(value: str) -> str | dict[str, object]:
    """One ``--derive``: a bare regex, or a JSON rule."""
    from .dataio.derive_rules import parse_derive

    rule: object = value
    if value.lstrip().startswith("{"):
        try:
            rule = json.loads(value)
        except json.JSONDecodeError as exc:
            raise argparse.ArgumentTypeError(f"not a JSON rule: {exc}") from exc
    try:
        parse_derive(rule)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc
    return cast("str | dict[str, object]", rule)


def _derive_split_flag(value: str) -> dict[str, object]:
    """One ``--derive-split``: the rule splitting the file names on it."""
    if not value:
        raise argparse.ArgumentTypeError("give a delimiter, such as _")
    return {"split": value}


def _add_eye_flag(group: argparse._ActionsContainer) -> None:
    """``--eye``: one eye of a recording whose rows name their eye."""
    group.add_argument(
        "--eye",
        metavar="EYE",
        default=None,
        help="Keep the fixations and samples of one eye, L or R, of a recording "
        "that names each row's eye (a binocular EDF, SMI BeGaze's Eye L/R, an "
        "EYE_USED column); its fixations are numbered again 1, 2, … per "
        "reading. Both keeps every eye, as leaving it out does; left and right "
        "read as L and R. Same as eye= in "
        "api.load_scanpath_data and api.load_raw_gaze, and the app's Eye filter.",
    )


def _chosen_eye(args: argparse.Namespace, *frames: pd.DataFrame | None) -> str | None:
    """``--eye`` as ``L`` / ``R``, or ``None`` when it keeps every eye; an eye
    that no table records ends the run."""
    from .dataio.data import eyes_in

    eye = _named_eye(cast("str | None", getattr(args, "eye", None)))
    if eye is not None and not any(eye in eyes_in(frame) for frame in frames):
        raise SystemExit(
            f"--eye {args.eye}: the data records no such eye (its rows name "
            f"{', '.join(sorted({e for f in frames for e in eyes_in(f)})) or 'none'}). "
            "Leave --eye out to keep every row."
        )
    return eye


def _named_eye(eye: str | None) -> str | None:
    """``--eye`` as ``L`` / ``R``, or ``None`` for every eye (``data.eye_named``)."""
    from .dataio.data import eye_named

    try:
        return eye_named(eye)
    except ValueError as exc:
        raise SystemExit(f"--eye: {exc}") from None


def _of_eye(frame: pd.DataFrame, eye: str) -> pd.DataFrame:
    """``frame``'s rows of ``eye``, or all of them when it records no such
    eye (one table can hold an eye the other lacks)."""
    from .dataio.data import choose_eye

    return choose_eye(frame, eye)


def _eye_tables(
    args: argparse.Namespace,
    fixations: pd.DataFrame | None,
    raw_gaze: pd.DataFrame | None,
) -> tuple[pd.DataFrame | None, pd.DataFrame | None]:
    """The fixations and samples of ``--eye`` (:func:`_of_eye`)."""
    if eye := _chosen_eye(args, fixations, raw_gaze):
        fixations = None if fixations is None else _of_eye(fixations, eye)
        raw_gaze = None if raw_gaze is None else _of_eye(raw_gaze, eye)
    return fixations, raw_gaze


def _trial_screens_manifest(path: str | None) -> dict[str, Any] | None:
    if path is None:
        return None
    try:
        return json.loads(Path(path).read_bytes())
    except (OSError, ValueError) as exc:
        raise SystemExit(
            f"Could not read trial-screens manifest {path!r}: {exc}"
        ) from None


def _parse_schema_arg(value: str | None, flag: str) -> dict[str, Any] | None:
    """``--word-schema`` / ``--fixation-schema`` → the mapping dict.

    Inline JSON when it starts with ``{``, a path to a ``.json`` file otherwise,
    so a mapping too long for a shell line can live next to the data."""
    if value is None:
        return None
    text = str(value).strip()
    source: str | bytes = text
    location = flag
    if not text.startswith("{"):
        location = f"{flag} ({text})"
        try:
            source = Path(text).expanduser().read_bytes()
        except OSError as exc:
            raise SystemExit(
                f"{flag}: {value!r} is neither a JSON object nor a readable file "
                f"({exc.strerror or exc})."
            )
    try:
        mapping = json.loads(source)
    except UnicodeDecodeError:
        raise SystemExit(
            f"{location}: the file has an invalid text encoding. Save the mapping "
            "as UTF-8, UTF-16 or UTF-32 JSON."
        ) from None
    except json.JSONDecodeError as exc:
        raise SystemExit(
            f"{location}: not valid JSON ({exc.msg}, line {exc.lineno} column "
            f'{exc.colno}). Expected an object such as \'{{"trial": "TRIAL_INDEX"}}\'.'
        )

    def is_column(item: object) -> bool:
        return item is None or isinstance(item, str)

    # A unit or the screen size is checked with the rest of the mapping.
    if not isinstance(mapping, dict) or not all(
        isinstance(key, str)
        and (
            is_column(column)
            or (isinstance(column, list) and all(isinstance(c, str) for c in column))
        )
        for key, column in column_fields(mapping).items()
    ):
        raise SystemExit(
            f"{flag} expects a JSON object from each field to a column name (a "
            "list of names for a composite id, or null to leave a field unmapped)."
        )
    return mapping


def _load_error_message(
    exc: Exception, *, schema_flags: Mapping[str, str] = _SCHEMA_FLAGS
) -> str:
    """A load failure as the command line should say it.

    A :class:`api.SchemaError` ends with the API's "pass ``word_schema={…}``"
    hint, which a shell user has no way to act on; this swaps it for the
    ``--word-schema`` / ``--fixation-schema`` form. ``schema_flags`` names the flags
    of the tables that failed: :data:`_COMPARE_SCHEMA_FLAGS` for the second
    comparison dataset's."""
    from .api import SchemaError
    from .dataio.data import StimulusJoinError, UnplacedFixationsError

    if isinstance(exc, UnplacedFixationsError):
        # The fix is the fixations' mapping — X and Y, on this command line.
        message = str(exc).replace("`", "'")
        return (
            f"{message}\nOn the command line, map them with "
            f"{schema_flags['fixation_schema']}: the fixations' full mapping as JSON (or "
            'a path to a .json file), with "x" and "y" naming its columns.'
        )
    if isinstance(exc, StimulusJoinError):
        # The fix is a mapping, and here a mapping is a flag.
        message = str(exc).replace("`", "'")
        return (
            f"{message}\nOn the command line, map it with "
            f"{schema_flags['word_schema']} and {schema_flags['fixation_schema']}: each "
            "takes that table's full mapping as JSON (or a path to a .json file), "
            'with "text_id" naming its text column.'
        )
    if not isinstance(exc, SchemaError):
        return str(exc)
    flag = schema_flags.get(exc.param)
    if flag is None:
        return (
            f"{exc.detail}\nThis table's columns have to be auto-detected here — "
            "rename them, or build the figure in Python, where "
            f"api.load_scanpath_data takes {exc.param}=."
        )
    detail = exc.detail.replace(exc.param, flag)
    if exc.mapping is None:
        return f"{detail}\nCorrect the column names in {flag}, or drop it to use auto-detection."
    example = json.dumps(exc.mapping)
    return (
        f"{detail}\nTo map the columns yourself, pass the full mapping as JSON — it "
        "replaces auto-detection, so it needs every required key:\n"
        f"  {flag} {shlex.quote(example)}\n(or a path to a .json file holding it)."
    )


def _theme_cli_flags() -> list[str]:
    """The branded theme as ``--theme.*`` CLI flags.

    Streamlit resolves ``.streamlit/config.toml`` relative to the launch
    directory, so ``python -m scanpath_studio`` from outside ``app/`` (or a
    ``pip``-installed console script) misses the bundled config and renders the
    default red accent. Passing the theme explicitly makes every launch path
    match. Values live in ``styles`` (kept in sync with the config file)."""
    from .ui.styles import APP_THEME, APP_THEME_DARK

    flags = [f"--theme.{key}={value}" for key, value in APP_THEME.items()]
    flags += [f"--theme.dark.{key}={value}" for key, value in APP_THEME_DARK.items()]
    return flags


def _max_upload_cli_flags(extra_args: list[str]) -> list[str]:
    """Raise the per-file upload cap past Streamlit's 200 MB default.

    Same reason as the theme above: ``.streamlit/config.toml`` is resolved
    against the *launch* directory, so a pip-installed ``scanpath-studio`` run
    from anywhere but the repo root would never see the bundled
    ``server.maxUploadSize`` and would reject any table over 200 MB — which is a
    normal size for a real fixation report. An explicit ``--server.*`` flag from
    the caller still wins.

    A deployment's own ``SCANPATH_MAX_UPLOAD_MB``, when lower, is
    passed to the server as well, so the cap the upload boxes show is one the
    server enforces rather than only the browser.
    """
    from .shared.constants import UPLOAD_MAX_SIZE_MB, configured_upload_limit_mb

    if any(str(arg).startswith("--server.maxUploadSize") for arg in extra_args):
        return []
    limit = min(configured_upload_limit_mb() or UPLOAD_MAX_SIZE_MB, UPLOAD_MAX_SIZE_MB)
    return [f"--server.maxUploadSize={limit}"]


#: Where ``scanpath-studio`` listens unless told otherwise.
LOOPBACK_ADDRESS = "127.0.0.1"


def _configured_server_address() -> str | None:
    """``server.address`` from a ``config.toml`` that ``streamlit run`` reads.

    Read here with ``tomllib`` rather than through ``streamlit.config``, whose
    parse is cached: parsing once now and again (with the flags) at launch makes
    Streamlit log that the ``[server]`` section changed and must be restarted."""
    import tomllib

    from streamlit import config as st_config

    for path in st_config.get_config_files("config.toml"):
        try:
            with open(path, "rb") as handle:
                address = (tomllib.load(handle).get("server") or {}).get("address")
        except (OSError, tomllib.TOMLDecodeError):
            continue
        if address:
            return str(address)
    return None


def _bind_cli_flags(extra_args: list[str]) -> list[str]:
    """Bind to loopback unless the caller chose an address.

    Streamlit's own default is every interface (``0.0.0.0``), and the app has
    no login: a local run on a campus or café network would serve the loaded
    corpus — and the on-device recovery cache — to anyone who could reach the
    port. The desktop launcher binds loopback too. An address the user set anywhere Streamlit reads one — a
    ``--server.address`` flag, ``STREAMLIT_SERVER_ADDRESS``, or a
    ``config.toml`` — wins, so serving on a network stays one flag away."""
    if any(str(arg).startswith("--server.address") for arg in extra_args):
        return []
    if os.environ.get("STREAMLIT_SERVER_ADDRESS"):
        return []
    if _configured_server_address() is not None:
        return []
    return [f"--server.address={LOOPBACK_ADDRESS}"]


def _consume_download_dir(extra_args: list[str]) -> list[str]:
    """Strip ``--download-dir DIR`` / ``--download-dir=DIR`` into its env var."""
    from .shared.constants import DOWNLOAD_DIR_ENV

    rest: list[str] = []
    args = iter(extra_args)
    for arg in args:
        if arg == "--download-dir":
            value = next(args, None)
            if value is None:
                raise SystemExit("--download-dir needs a folder")
            os.environ[DOWNLOAD_DIR_ENV] = value
        elif str(arg).startswith("--download-dir="):
            os.environ[DOWNLOAD_DIR_ENV] = str(arg).split("=", 1)[1]
        else:
            rest.append(arg)
    return rest


def launch_app(extra_args: list[str]) -> None:
    """Launch the Streamlit app via ``streamlit run``, forwarding extra args."""
    from streamlit.web import cli as stcli

    # `--no-persist` is ours, not Streamlit's — consume it here (it would
    # otherwise reach `streamlit run` as an unknown flag) and set the env var the
    # app reads, so one launch runs without the on-device recovery cache.
    if "--no-persist" in extra_args:
        from .dataio.persistence import PERSIST_ENV_VAR

        extra_args = [arg for arg in extra_args if arg != "--no-persist"]
        os.environ[PERSIST_ENV_VAR] = "0"

    # `--download-dir DIR` (or `=DIR`) is ours too — where ⬇ Download
    # saves the public corpora when the Data Management page's Download folder is blank.
    extra_args = _consume_download_dir(extra_args)

    # Inject the branded theme unless the caller passes their own ``--theme.*``
    # (explicit flags win), so the app looks the same regardless of where it was
    # launched from.
    theme_args = (
        []
        if any(str(arg).startswith("--theme") for arg in extra_args)
        else _theme_cli_flags()
    )
    # Streamlit's usage stats default to ON, and `.streamlit/config.toml` is
    # resolved against the *launch* directory — which for a pip-installed
    # `scanpath-studio` is wherever the user happened to be. Opt out explicitly,
    # same override rule as the theme: an explicit flag from the caller wins.
    # The desktop launcher passes this too.
    stats_args = (
        []
        if any(str(arg).startswith("--browser.gatherUsageStats") for arg in extra_args)
        else ["--browser.gatherUsageStats=false"]
    )
    # On a machine with no `~/.streamlit/credentials.toml`, `streamlit run`
    # stops at a terminal prompt asking for an email address for Streamlit's
    # newsletter before it serves anything. `server.showEmailPrompt=false` skips
    # it, and keeps the browser tab Streamlit opens; `server.headless=true`
    # would skip it as well but also stop that tab. Same override rule.
    email_prompt_args = (
        []
        if any(str(arg).startswith("--server.showEmailPrompt") for arg in extra_args)
        else ["--server.showEmailPrompt=false"]
    )
    # Streamlit's toolbar resolves to "developer" on localhost, which
    # puts a Deploy button (to Streamlit Community Cloud) in the header. The
    # "viewer" toolbar drops it and the other developer-only items but keeps
    # the ⋮ menu with its System / Light / Dark switch. Same override
    # rule: `--client.toolbarMode=developer` brings the full toolbar back.
    toolbar_args = (
        []
        if any(str(arg).startswith("--client.toolbarMode") for arg in extra_args)
        else ["--client.toolbarMode=viewer"]
    )
    # The entry shim, not app.py itself: it runs the app inside crash_report's
    # guard, which an import-time error in app.py would otherwise escape.
    app_resource = resources.files(cast("str", __package__)).joinpath(
        "streamlit_entry.py"
    )
    with resources.as_file(app_resource) as app_path:
        sys.argv = [
            "streamlit",
            "run",
            str(app_path),
            *theme_args,
            *stats_args,
            *email_prompt_args,
            *toolbar_args,
            *_max_upload_cli_flags(extra_args),
            *_bind_cli_flags(extra_args),
            *extra_args,
        ]
        sys.exit(stcli.main())


def _render_parser() -> argparse.ArgumentParser:
    parser = _ShortErrorParser(
        prog="scanpath-studio render",
        description=(
            "Write one trial's scanpath to a file without opening the app. "
            "HTML output needs nothing else. PNG, SVG, PDF, GIF and MP4 need "
            "Chrome, Chromium or Edge, or run `plotly_get_chrome -y` once."
        ),
    )
    parser.add_argument(
        "--settings",
        metavar="FILE",
        help="Draw the view saved by Share → Settings file or plot_config.json in an export bundle. Explicit flags override the saved view.",
    )
    src = parser.add_argument_group(
        "input (your own tables, the sample data, or a public dataset)"
    )
    _add_input_flags(src)
    _add_experimental_input_flags(src)
    _add_metadata_flags(src)
    _add_reading_flags(parser)

    viz = parser.add_argument_group(
        "visualization (the app's Scanpath design; add --word-boxes, --heatmap "
        "or --fixation-index, or hide a layer with its --no-* flag)"
    )
    _add_layer_flags(viz)
    _add_filter_flags(viz)
    _add_drift_flags(viz)
    _add_color_flags(viz)
    _add_screen_flags(viz)
    _add_design_flags(viz)
    _add_raw_gaze_flags(viz)
    _add_size_flags(viz)
    _add_text_flags(viz)
    viz.add_argument(
        "--separable-layers",
        action="store_true",
        help="Also write one file per layer (word boxes, fixations, saccades, "
        "heatmap, labels, stimulus image) to a `<output>_layers/` folder, to "
        "restyle each in Illustrator or Inkscape. The layers line up when "
        "stacked. Static image output only: .svg, .pdf or .png.",
    )
    _add_replay_flags(viz)
    # A generated option not placed above still gets its flag, here.
    placed = {action.dest for action in parser._actions}
    _add_field_flags(viz, *(name for name in FIELD_FLAGS if name not in placed))
    _add_print_code_flags(viz)
    _add_comparison_flags(parser)
    return parser


def _add_input_flags(src: argparse._ArgumentGroup) -> None:
    """`render`'s inputs: the built-in datasets, your own tables and the
    public corpora."""
    src.add_argument(
        "--sample",
        action="store_true",
        help="Use the sample data, from OneStop: 36 trials by 4 participants, "
        "every screen of a trial from title to feedback (--list-trials shows "
        "them; --screen picks one). The first use downloads it (about 13 MB).",
    )
    src.add_argument(
        "--authoring",
        metavar="PATH",
        help="A draft file from the app's Draw a scanpath screen, or from "
        "`scanpath-studio draft`.",
    )
    src.add_argument(
        "--words",
        metavar="PATH",
        nargs="+",
        help="The Words table: CSV, TSV, TXT, TAB, Parquet, Feather, XLSX, XLS "
        "or R data (.rda, .RData, .rds), or a .zip of them. Columns are auto-detected from EyeLink, Gazepoint, "
        "Tobii, SMI, Pupil Labs, popEye and snake_case names. Several paths, or "
        "a quoted glob, are stacked into one table.",
    )
    src.add_argument(
        "--fixations",
        metavar="PATH",
        nargs="+",
        help="The Fixations table, in the formats --words reads and "
        "auto-detected the same way. Several paths, or a quoted glob, are "
        "stacked into one table (e.g. one file per participant).",
    )
    src.add_argument(
        "--image-root",
        metavar="DIR",
        help="A folder of stimulus images. Each row's image is found with "
        "--image-pattern and stored in its image_path column. Add "
        "--show-stimulus-image to draw them. Works with every input, including "
        "--sample and the public datasets.",
    )
    src.add_argument(
        "--image-pattern",
        default=DEFAULT_STIMULUS_IMAGE_PATTERN,
        metavar="PATTERN",
        help="File name pattern inside --image-root, with column placeholders, "
        "e.g. '{text_id}.png' or '{participant_id}/{trial_id}.png'.",
    )
    src.add_argument(
        "--trial-screens-manifest",
        metavar="PATH",
        help="A JSON manifest that assigns source rows to the screens of each "
        "trial, in order. Use it with --words / --fixations when the tables "
        "have no screen column.",
    )
    src.add_argument(
        "--annotations",
        metavar="FILE",
        default=None,
        help="The dataset's flags and tags, as exported from the app's Data → "
        "Annotations (JSON, or a CSV of fixations or words), for "
        "--fixation-flags flagged=…, tagged=… and --highlight-column "
        "annotation_flagged or annotation_tags to read. Scanpaths from another "
        "dataset get none. Same as api.add_annotations.",
    )
    _add_schema_flags(src)
    _add_eye_flag(src)
    for corpus in CORPORA:
        _add_corpus_flags(src, corpus)


def _add_corpus_flags(src: argparse._ArgumentGroup, corpus: PublicCorpus) -> None:
    """A public corpus' ``--<key> DIR`` and its loader's options."""
    src.add_argument(f"--{corpus.key}", metavar="DIR", help=corpus.cli_help)
    for option in corpus.options:
        kind: dict[str, Any] = (
            {"action": "append"} if option.repeatable else {"default": option.default}
        )
        src.add_argument(
            f"--{corpus.key}-{option.flag}",
            metavar=option.flag.upper(),
            choices=option.choices or None,
            help=option.help,
            **kind,
        )


def _add_experimental_input_flags(src: argparse._ArgumentGroup) -> None:
    """The experimental inputs, ``--multipleye`` and ``--eyelink-study``,
    when they are on."""
    # Experimental, like --drift-correction: not added while gated off, so
    # `--help` doesn't list it and passing it is an unrecognized argument.
    if multipleye_format_enabled():
        src.add_argument(
            "--multipleye",
            metavar="DIR",
            help="Load a MultiplEYE session set from DIR, the folder holding its "
            "scanpaths/ or fixations/ folder and its stimuli_*/ folder. A "
            "participant is a session (e.g. 001_ZH_CH_1_ET1) and a trial is one "
            "reading of one stimulus (e.g. 001_ZH_CH_1_ET1_Lit_Alchemist_4), with "
            "its pages and comprehension questions as screens. The screen comes "
            "from the session set's own config; set the font with --font-size "
            "and --font-family.",
        )
    else:
        src.set_defaults(multipleye=None)
    # Experimental, hidden like --multipleye.
    if eyelink_import_enabled():
        src.add_argument(
            "--eyelink-study",
            metavar="DIR",
            help="Render from a study folder `scanpath-studio import-eyelink` "
            "wrote. A participant is a recording, a trial one reading, and "
            "--screen picks one of its screens by screen ID. The screen is the "
            "tracker's own display.",
        )
    else:
        src.set_defaults(eyelink_study=None)


def _add_metadata_flags(src: argparse._ArgumentGroup) -> None:
    """The participant, trial and text metadata tables."""
    src.add_argument(
        "--participant-metadata",
        metavar="FILE",
        nargs="+",
        help="A participant metadata table: one row per participant, with a "
        "participant ID column and any other fields. Several files, or a glob, "
        "are stacked into one table. Its rows are checked against the loaded "
        "participants and reported, and its fields are added to the "
        "--list-trials output.",
    )

    src.add_argument(
        "--trial-metadata",
        metavar="FILE",
        nargs="+",
        help="A trial metadata table: one row per trial, with a trial ID "
        "column and any other fields. Several files, or a glob, are stacked "
        "into one table. It is checked and reported the same way, and its "
        "fields are added to the --list-trials output.",
    )
    src.add_argument(
        "--trial-metadata-participant-column",
        "--trial-metadata-reader-column",
        dest="trial_metadata_reader_column",
        metavar="COLUMN",
        help="Key the --trial-metadata table by participant and trial, with "
        "this column as the participant ID. Without it, the table is keyed by "
        "trial ID alone, and each row applies to every participant's reading "
        "of that trial. This is never guessed from the file.",
    )
    src.add_argument(
        "--text-metadata",
        metavar="FILE",
        nargs="+",
        help="A text metadata table: one row per text, with a text ID column "
        "and any other fields. Several files, or a glob, are stacked into one "
        "table. It is checked and reported the same way, and its fields are "
        "added to the --list-trials output. It is keyed by text alone, never "
        "by participant.",
    )


def _add_reading_flags(parser: argparse.ArgumentParser) -> None:
    """Which reading and screens to draw, the output file and ``--animate``."""
    parser.add_argument(
        "-p", "--participant", help="Participant ID (default: the first)."
    )
    parser.add_argument(
        "-t", "--trial", help="Trial ID (default: the participant's first)."
    )
    parser.add_argument(
        "--screen",
        help="Screen ID within a multipart trial (default: the first screen).",
    )
    parser.add_argument(
        "--list-trials",
        action="store_true",
        help="Print every trial with its participant, trial and text IDs, then "
        "exit. Pass a trial ID to -t.",
    )
    parser.add_argument(
        "--list-screens",
        action="store_true",
        help="Print the screens of each multipart trial in order, then exit. "
        "-p and -t narrow the list.",
    )
    parser.add_argument(
        "--all-screens",
        action="store_true",
        help="Render every screen of the selected trial, one file each. The "
        "screen ID goes before the output's extension.",
    )
    parser.add_argument(
        "--screens",
        metavar="ID[,ID...]",
        help="Like --all-screens, for only these screens: comma-separated "
        "screen IDs, e.g. Title,Paragraph. See --list-screens.",
    )
    parser.add_argument(
        "--screen-transition",
        choices=["instant", "recorded"],
        default="instant",
        help="With --all-screens --animate: record no delay between screens "
        "(instant) or the recorded one (recorded) in each file's metadata "
        "(default: instant).",
    )
    parser.add_argument(
        "-o",
        "--output",
        metavar="PATH",
        help="Output file. Its extension sets the format: .html, .png, .svg or "
        ".pdf, or .gif or .mp4 for an --animate replay.",
    )
    parser.add_argument(
        "--animate",
        action="store_true",
        help="Create a replay: interactive HTML, a GIF or MP4, or an editable "
        "publication project.",
    )


def _add_layer_flags(viz: argparse._ArgumentGroup) -> None:
    """The layer switches, the hover fields, the saccade colors and the
    legend switches."""
    # Every layer switch defaults to None — "not given" — so only a
    # flag on the line overrides the API's default (the app's Scanpath design).
    _add_field_flags(
        viz, "show_word_boxes", "show_text", "show_fixations", "show_fixation_index"
    )
    for table in ("word", "fixation"):
        hover = viz.add_mutually_exclusive_group()
        flag = f"--{table}-hover-fields"
        hover.add_argument(
            flag,
            metavar="FIELDS",
            type=_cn.split_field_list,
            help=f"Comma-separated {table} columns to show on hover, in order.",
        )
        hover.add_argument(
            f"{flag}-json",
            dest=f"{table}_hover_fields",
            metavar="JSON",
            type=_json_field_list,
            help=f"Ordered JSON array of {table} column names. Use this for names "
            "containing commas, or pass '[]' to leave the tooltip empty.",
        )
    _add_field_flags(viz, "show_saccades", "show_heatmap", "show_saccade_arrows")
    _add_field_flags(
        viz, "saccade_color", "saccade_style", "saccade_width", "saccade_arrow_size"
    )
    _add_field_flag(viz, "saccade_arrow_position")
    _add_field_flag(viz, "saccade_color_mode")
    viz.add_argument(
        "--saccade-color-by-type",
        dest="saccade_color_mode",
        action=_SaccadeColorShortcut,
        nargs=0,
        const="type",
        help="Color each saccade by its type: forward, skip, refixation, return "
        "sweep or regression (the app's By type).",
    )
    viz.add_argument(
        "--saccade-color-by-direction",
        dest="saccade_color_mode",
        action=_SaccadeColorShortcut,
        nargs=0,
        const="direction",
        help="Color each saccade as forward or regression (the app's Forward / "
        "regression).",
    )
    viz.add_argument(
        "--saccade-type-color",
        "--saccade-type-colors",
        dest="saccade_type_colors",
        metavar="CLASS=COLOR",
        action="append",
        help="Set one saccade type's color, e.g. --saccade-type-color "
        "regression=#000000. Repeatable. Types: forward, skip, refixation, "
        "return_sweep, regression. Implies --saccade-color-by-type. With "
        "--saccade-color-by-direction, it sets the forward and regression "
        "colors instead.",
    )
    _add_field_flag(viz, "show_highlight_legend")
    _add_field_flag(viz, "show_color_legend")
    _add_field_flag(viz, "show_saccade_type_legend")


def _add_filter_flags(viz: argparse._ArgumentGroup) -> None:
    """The fixation window, the highlighted words, the fixation and saccade
    filters, the saccade shape, line snapping and the Illustration design."""
    viz.add_argument(
        "--fixation-index-range",
        dest="fixation_index_range",
        metavar="START:END",
        help="Draw only fixations START to END, counting from 1, both "
        "included, e.g. --fixation-index-range 1:40. --animate then replays only "
        "that range. A saved comparison keeps B’s own window. In a new "
        "comparison this range also applies to B unless you set --compare-fixation-index-range.",
    )
    viz.add_argument(
        "--highlight-column",
        dest="highlight_column",
        metavar="COLUMN",
        help="Boolean Words table column that marks the words to highlight "
        "(e.g. is_in_aspan, OneStop's answer span, or total_skip_flag, the "
        "words never fixated; default: none). "
        "--highlight-style sets how they are drawn.",
    )
    viz.add_argument(
        "--highlight-tags",
        dest="highlight_tags",
        metavar="LIST",
        type=read_names,
        help=FIELDS_BY_NAME["highlight_tags"].help,
    )
    _add_field_flag(viz, "highlight_style")
    for name in SELECTION_STATE_KEYS:
        viz.add_argument(
            field_flag(name),
            dest=name,
            metavar="LIST",
            type=read_names,
            help=FIELDS_BY_NAME[name].help,
        )
    viz.add_argument(
        "--fixation-flag",
        "--fixation-flags",
        dest="fixation_flags",
        action="append",
        metavar="SPEC",
        help="Highlight or hide one kind of fixation, like the app's Filters & "
        "highlights. Repeatable. SPEC is "
        "CATEGORY=MODE[,threshold_ms=N][,tags=A|B][,symbol=S][,color=#RRGGBB]. "
        "CATEGORY is short, long, oob (outside every word box), blink, or, with "
        "--annotations, flagged or tagged. MODE is off, highlight or hide. "
        "threshold_ms applies to short and long only, and tags, which keeps to "
        "the fixations with one of them, to tagged only. hide "
        "removes the fixations from the figure only; measures and exports keep "
        "them. E.g. --fixation-flag short=hide,threshold_ms=80.",
    )
    viz.add_argument(
        "--legend",
        "--legend-layout",
        dest="legend_layout",
        action="append",
        metavar="SPEC",
        help="Place one legend. Repeatable. SPEC is "
        "KIND=POSITION[,ARRANGEMENT][,SIZE]. KIND is compare (Compare (A/B)), "
        "saccades (Saccade types), colors (Fixation colors), size-key "
        "(Fixation sizes) or highlight (Text highlight). POSITION is auto, or "
        "SPOT-outside or SPOT-inside, with SPOT one of top-left, top-center, "
        "top-right, left, right, bottom-left, bottom-center, bottom-right. "
        "Outside grows the figure, and left and right run down the side. "
        "ARRANGEMENT is stacked or side-by-side, and SIZE the text size in px. "
        "E.g. --legend saccades=right-outside,stacked,14. Each legend's switch "
        "still decides whether it is drawn.",
    )
    viz.add_argument(
        "--saccade-types",
        dest="saccade_types",
        metavar="CLASSES",
        help="Draw only these saccade types, comma-separated, e.g. "
        "--saccade-types regression,return_sweep. Types: forward, skip, "
        "refixation, return_sweep, regression, other (off the text). A hidden "
        "type loses its line and its arrow. Use none to hide every type. Default: all.",
    )
    _add_field_flag(viz, "saccade_render_mode")
    viz.add_argument(
        "--saccade-arcs",
        dest="saccade_render_mode",
        action="store_const",
        const="Arc",
        help="Draw saccades as upward arcs instead of straight lines (the "
        "app's Shape: Arc).",
    )
    _add_field_flag(viz, "saccade_source")
    _add_field_flags(viz, "fixation_snap_to_line", "fixation_snap_position")
    viz.add_argument(
        "--illustration",
        action="store_true",
        help="Apply the app's Illustration design: fixations snapped to their "
        "lines, arced saccades, one color for each, and no word boxes, "
        "heatmap, fixation index, arrows or raw gaze (kept when the data has "
        "no fixations). A flag you give still wins.",
    )
    viz.add_argument(
        "--illustration-label",
        choices=["auto", "show", "hide"],
        default="auto",
        help="The Illustration label: auto adds it when the figure changes what "
        "the data shows (e.g. snapped fixations or arced saccades), show "
        "always adds it, and hide leaves it out (default: auto).",
    )
    _add_field_flag(viz, "illustration_text")


def _add_drift_flags(viz: argparse._ArgumentGroup) -> None:
    """``--drift-correction`` and ``--drift-connectors``, when drift
    correction is on."""
    # Vertical drift correction. The algorithm list below is spelled out
    # for `--help`; `alignment.ALGORITHMS` stays the source of truth (the flag
    # validates against it via _drift_algorithm, and a test pins the two lists
    # together).
    #
    # The flags are not *added* while the feature is gated off, so
    # `--help` doesn't advertise something that would then refuse, and passing
    # one is an ordinary argparse "unrecognized arguments" error. `args` still
    # carries the attributes below via `set_defaults`, so no downstream branch
    # needs to know whether the flag exists.
    if drift_correction_enabled():
        from .analysis.alignment import ALGORITHMS

        viz.add_argument(
            "--drift-correction",
            metavar="ALGORITHM",
            type=_drift_algorithm,
            default=None,
            help="Correct vertical drift before plotting: snap each "
            "fixation to its assigned text line and color the fixations by "
            "line, exactly like the app's 👁️ Fixations ▾ → Drift correction. "
            f"ALGORITHM is one of: {', '.join(ALGORITHMS)} "
            "(default: no correction). Static figures only — not honored with "
            "--animate.",
        )
        viz.add_argument(
            "--drift-connectors",
            dest="drift_connectors",
            action="store_true",
            help="With --drift-correction: draw a faint line from each "
            "fixation's original y to its corrected one, so the size of the "
            "shift stays visible.",
        )
    else:
        viz.set_defaults(drift_correction=None, drift_connectors=False)


def _add_color_flags(viz: argparse._ArgumentGroup) -> None:
    """The palette, the fixation colors, the heatmap and the marker sizes."""
    viz.add_argument(
        "--palette",
        type=_palette_name,
        metavar="{default,print,high-contrast}",
        help="Color palette (the app's Palette): default (colorblind-safe, "
        "Okabe–Ito), print (grayscale, for black-and-white printing) or "
        "high-contrast. The app's palette names work too. Each --*-color flag "
        "overrides it.",
    )
    _add_field_flags(viz, "color_by", "fixation_color", "fixation_symbol")
    viz.add_argument(
        "--heatmap-metric",
        metavar="COLUMN",
        help="What the heatmap colors by (the app's Color → By): the fixation "
        "duration column, under your file's name or as duration_ms, or counts "
        "for the fixation count. Default: duration_ms.",
    )
    _add_field_flags(
        viz,
        "heatmap_style",
        "heatmap_sigma_px",
        "heatmap_colorscale",
        "heatmap_norm",
        "heatmap_opacity",
        "fixation_colorscale",
        "marker_size_range",
        "marker_size_scale",
        "marker_duration_range",
    )
    _add_field_flag(viz, "show_duration_size_legend")


def _add_screen_flags(viz: argparse._ArgumentGroup) -> None:
    """The canvas, the coordinate grid and the stimulus image."""
    viz.add_argument(
        "--canvas",
        metavar="WxH",
        help="Screen size in px, e.g. 2560x1440 (default: the dataset's own "
        "screen size for --sample, --authoring and the public "
        "datasets, "
        + (
            "the session set's own monitor for --multipleye, "
            if multipleye_format_enabled()
            else ""
        )
        + (
            "the tracker's display for --eyelink-study, "
            if eyelink_import_enabled()
            else ""
        )
        + "otherwise estimated from the data).",
    )
    _add_field_flag(viz, "show_coordinate_grid")
    _add_field_flags(viz, "coordinate_grid_spacing", "coordinate_grid_font_size")
    # Overlay an image stimulus (a screenshot of the reading screen) under the
    # scanpath: the API's stimulus_image* options on the CLI. Works with
    # --animate too.
    viz.add_argument(
        "--stimulus-image",
        metavar="PATH",
        help="Draw an image (PNG or JPG) under the scanpath as the stimulus. It "
        "is sized to the PNG's pixel size, else to the canvas. Use "
        "--stimulus-image-size and --stimulus-image-origin to place a cropped "
        "image in fixation coordinates.",
    )
    viz.add_argument(
        "--stimulus-image-size",
        metavar="WxH",
        help="Stimulus image size in px, e.g. 1310x991 (default: the PNG's "
        "pixel size, else the canvas). Use with --stimulus-image.",
    )
    viz.add_argument(
        "--stimulus-image-origin",
        metavar="X,Y",
        help="Top-left corner of the stimulus image in screen px, e.g. 305,44 "
        "(default: 0,0). Use with --stimulus-image to line a centered crop up "
        "with the fixations.",
    )
    _add_field_flag(viz, "stimulus_image_opacity")
    # The trial's own page, which `--image-root` (or a dataset that
    # ships its pages, like --sample) put on its rows as `image_path`.
    _add_field_flag(viz, "show_stimulus_image")


def _add_design_flags(viz: argparse._ArgumentGroup) -> None:
    """The finer design choices: opacities, outlines, text, frame, axes and
    colour bars."""
    # Every figure option has a flag, so the command the Share subtab prints
    # (`code_snippet._CLI_EMITTERS`) draws the figure rather than naming what
    # it left out. Those in `code_snippet.FIELD_FLAGS` are generated from
    # `figure_fields` (`_add_field_flag`) and handed to the builder by
    # `_field_flag_values`. The rest are written by hand — the flags not
    # spelled after their option, the composites and the few whose value
    # needs its own spelling — and handed on by `_figure_overrides`. The
    # comparison's and
    # the replay's own call arguments are passed by name where the builders
    # are called.
    _add_field_flags(
        viz,
        "fixation_opacity",
        "saccade_opacity",
        "fixation_outline_width",
        "fixation_outline_color",
        "hollow_fixations",
        "color_by_line",
        "fixation_color_range",
        "heatmap_color_range",
        "fixation_index_font_size",
        "fixation_index_font_color",
        "fixation_index_position",
        "text_color",
        "redact_text",
        "highlight_text_color",
        "highlight_border_color",
        "selected_fixation_symbol",
        "selected_fixation_color",
        "selected_word_style",
        "selected_word_color",
        "background_color",
        "font_color",
    )
    _add_field_flag(viz, "show_plot_frame")
    _add_field_flags(
        viz,
        "plot_frame_color",
        "line_spacing",
        "scale_text_to_boxes",
        "word_hover_measure",
        "heatmap_column",
        "heatmap_title",
        "x_field",
        "y_field",
    )
    _add_field_flag(viz, "reverse_x_axis")
    _add_field_flag(viz, "reverse_y_axis")
    _add_field_flags(
        viz,
        "x_axis_title",
        "y_axis_title",
        "y_axis_title_position",
        "x_tick_step",
        "y_tick_step",
        "x_tick_suffix",
        "y_tick_suffix",
        "chart_x_range",
        "chart_y_range",
    )
    _add_field_flag(viz, "fit_to_monitor")
    _add_field_flag(viz, "crop_margin")
    _add_field_flags(viz, "x_range", "y_range")
    _add_field_flag(viz, "show_fixation_colorbar")
    _add_field_flags(
        viz,
        "fixation_colorbar_orientation",
        "fixation_colorbar_tickangle",
        "fixation_colorbar_tickfont_size",
        "fixation_colorbar_thickness",
        "fixation_colorbar_length",
    )
    _add_field_flag(viz, "show_heatmap_colorbar")
    _add_field_flags(
        viz,
        "heatmap_colorbar_orientation",
        "heatmap_colorbar_tickangle",
        "heatmap_colorbar_tickfont_size",
        "heatmap_colorbar_thickness",
        "heatmap_colorbar_length",
    )


def _add_raw_gaze_flags(viz: argparse._ArgumentGroup) -> None:
    """The raw-gaze table, its switch and its look, and the word-box colors."""
    viz.add_argument(
        "--raw-gaze",
        metavar="PATH",
        nargs="+",
        help="The Raw gaze table to draw under the fixations, in the formats "
        "--fixations reads and auto-detected the same way. Several paths, or a "
        "quoted glob, are stacked into one table. Drawn on static figures and "
        "comparisons. With --animate, samples with recorded timestamps play on "
        "the reading clock. As the only input it is the dataset: "
        "its trials are listed and drawn as recorded, and no fixations are "
        "detected from the samples.",
    )
    _add_switch(
        viz,
        "show_raw_gaze",
        "Draw the raw gaze samples supplied with --raw-gaze or --sample-raw-gaze.",
    )
    viz.add_argument(
        "--sample-raw-gaze",
        action="store_true",
        help="With --sample, draw the recorded EyeLink gaze samples for the selected reading.",
    )
    viz.add_argument(
        "--raw-gaze-schema",
        metavar="JSON",
        help="Column mapping for the --raw-gaze table, replacing "
        "auto-detection, in the form --fixation-schema takes. Needed only when a "
        "column isn't recognized.",
    )
    _add_field_flags(
        viz,
        "word_box_color",
        "word_box_line_opacity",
        "word_box_fill_color",
        "word_box_fill_opacity",
        "raw_gaze_color_mode",
        "raw_gaze_color",
        "raw_gaze_marker_size",
        "raw_gaze_opacity",
        "show_raw_gaze_legend",
    )
    _add_field_flag(viz, "show_raw_gaze_colorbar")
    _add_field_flags(
        viz,
        "raw_gaze_colorbar_orientation",
        "raw_gaze_colorbar_tickangle",
        "raw_gaze_colorbar_tickfont_size",
        "raw_gaze_colorbar_thickness",
        "raw_gaze_colorbar_length",
    )


def _add_size_flags(viz: argparse._ArgumentGroup) -> None:
    """The output's size: pixels, scale, print width, DPI, PNG compression
    and the replay's frame cap."""
    viz.add_argument(
        "--width",
        type=int,
        metavar="PX",
        help="Image width in px for PNG, SVG and PDF: the whole figure is enlarged or "
        "shrunk to it, text included (default: the figure's size times --scale). The "
        "height follows unless --height is given.",
    )
    viz.add_argument(
        "--height",
        type=int,
        metavar="PX",
        help="Image height in px for PNG, SVG and PDF, likewise. With a --width that "
        "makes another shape than the figure's, room is left around the scanpath.",
    )
    viz.add_argument(
        "--scale",
        type=float,
        metavar="X",
        help="Render scale: the pixel-density multiplier for PNG, SVG and PDF "
        "(default: 2, or 1 with --width or --height), and the size of a GIF or MP4 "
        "against the screen (default: 1).",
    )
    # The app's Export → Current figure Width + DPI.
    print_width = viz.add_mutually_exclusive_group()
    print_width.add_argument(
        "--width-mm",
        type=float,
        metavar="MM",
        help="Width in mm for a PNG or a publication project.",
    )
    print_width.add_argument(
        "--width-in",
        type=float,
        metavar="IN",
        help="Width in inches for a PNG or a publication project.",
    )
    print_width.add_argument(
        "--proof-width-mm",
        type=float,
        metavar="MM",
        help="Total manuscript width of a side-by-side or stacked comparison SVG in mm.",
    )
    viz.add_argument(
        "--dpi",
        type=int,
        metavar="N",
        help="Resolution of --width-mm / --width-in (default: 300).",
    )
    # The app's Export bundle → Smaller PNG files.
    viz.add_argument(
        "--compact-png",
        action="store_true",
        help="Compress a .png output, and its --separable-layers, losslessly: the "
        "same pixels and metadata in a smaller file, for a little more time.",
    )
    # The app's Export → Current figure → Frame cap.
    viz.add_argument(
        "--frame-cap",
        type=int,
        metavar="N",
        help="Render a .gif or .mp4 replay from at most N images, for a faster "
        "render; the clip lasts as long.",
    )


def _add_text_flags(viz: argparse._ArgumentGroup) -> None:
    """The figure's font, title, caption and credit."""
    viz.add_argument(
        "--font-size",
        "--base-font-size",
        type=int,
        default=16,
        metavar="PX",
        help="Base figure font size (default: 16).",
    )
    viz.add_argument(
        "--font-family",
        default=None,
        metavar="NAME",
        help=(
            "Font for all figure text (default: the font the data declares for "
            f"its stimulus, else {FONT_FAMILY})."
        ),
    )
    viz.add_argument(
        "--title",
        default=None,
        metavar="TEXT",
        help="A title on the figure. The figure grows to fit it, so the plot "
        "keeps its size.",
    )
    viz.add_argument(
        "--caption",
        default=None,
        metavar="TEXT",
        help="A caption on the figure.",
    )
    _add_field_flags(viz, "title_font_size", "caption_font_size", "caption_color")
    _add_field_flag(viz, "show_credit")


def _add_replay_flags(viz: argparse._ArgumentGroup) -> None:
    """The ``--animate`` replay's speed, autoplay and gaze trail."""
    viz.add_argument(
        "--playback-speed",
        type=_field_type("playback_speed"),
        default=1.0,
        metavar="X",
        help="The replay's speed multiplier (default: 1.0 = real time).",
    )
    _add_switch(
        viz, "autoplay", "Start the replay when its HTML file opens.", default=True
    )
    _add_field_flags(
        viz,
        "gaze_history",
        "gaze_trail_ms",
        "gaze_hold",
        "gaze_fade",
        "highlight_current_word",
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
        "anim_grid_step_ms",
        "anim_max_frames",
    )


def _add_print_code_flags(viz: argparse._ArgumentGroup) -> None:
    """``--print-code`` and ``--print-code-explicit``."""
    # The same reproduction snippet the app's 🔗 Share subtab shows,
    # for the invocation you just typed. Chiefly a *translation*: "I have this
    # render command, give me the Python for my notebook."
    viz.add_argument(
        "--print-code",
        choices=["python", "cli", "both"],
        default=None,
        metavar="FLAVOR",
        help="Print the Python or CLI code that reproduces this figure "
        "(python, cli or both), then render as usual. The code sets only the "
        "options that differ from the defaults.",
    )
    viz.add_argument(
        "--print-code-explicit",
        action="store_true",
        help="With --print-code: write every figure option, including the "
        "ones at their defaults.",
    )


def _add_comparison_flags(parser: argparse.ArgumentParser) -> None:
    """The comparison group: scanpath B, and C and D."""
    # Compare mode's CLI surface. B comes either from the dataset
    # already loaded (--compare-participant / --compare-trial alone) or from a
    # second pair of tables.
    # Deliberately files-only for the second dataset: twinning every source flag
    # (--compare-potec, --compare-onestop + its regime/part/variant, …) would
    # roughly double this parser for a narrow case, and `api.compare_scanpaths`
    # takes B's frames directly, so a Python caller has no such limit.
    cmp_group = parser.add_argument_group(
        "comparison (draw a second scanpath beside or over the first)"
    )
    _add_compare_reading_flags(cmp_group)
    _add_compare_filter_flags(cmp_group)
    _add_compare_dataset_flags(cmp_group)


def _add_compare_reading_flags(cmp_group: argparse._ArgumentGroup) -> None:
    """B's, C's and D's readings, the layout, the stimulus, the labels, the
    legend and the styles."""
    cmp_group.add_argument(
        "--compare-participant",
        metavar="ID",
        help="The second scanpath, B: its participant ID, paired with "
        "--compare-trial. B comes from the loaded dataset unless "
        "--compare-words / --compare-fixations load a second one.",
    )
    cmp_group.add_argument(
        "--compare-trial",
        metavar="ID",
        help="B's trial ID, paired with --compare-participant.",
    )
    cmp_group.add_argument(
        "--compare-screen",
        metavar="SCREEN_ID",
        help="B's screen in a multipart trial, looked up in B's trial "
        "(default: its first screen). --screen picks A's. Each scanpath is "
        "drawn from one screen.",
    )
    cmp_group.add_argument(
        "--compare-extra",
        metavar="PARTICIPANT:TRIAL",
        action="append",
        help="A third scanpath, C, from the loaded dataset, as "
        "PARTICIPANT:TRIAL (a colon inside the participant written \\:); "
        "repeat it for a fourth, D. Needs --compare-participant/--compare-trial. "
        "Every layout and --animate draw it.",
    )
    cmp_group.add_argument(
        "--compare-extra-screen",
        metavar="SCREEN_ID",
        action="append",
        help="C's screen in a multipart trial, then D's, in --compare-extra's "
        "order; an empty one, or none, keeps that reading's first screen.",
    )
    cmp_group.add_argument(
        "--compare-extra-label",
        metavar="LABEL",
        action="append",
        help="C's name in the legend, then D's, in --compare-extra's order; an "
        "empty one, or none, keeps that reading's default name.",
    )
    cmp_group.add_argument(
        "--compare-layout",
        "--layout",
        type=_choice_type("layout"),
        choices=_cli_choices("layout"),
        default="overlay",
        help="How A and B are arranged (default: overlay). Across two datasets, "
        "an overlay with a screen-position axis (x or y) needs canvases of the "
        "same size; other --x-field/--y-field charts overlay on any. On those axes, different canvases are "
        "refused, so use side-by-side or stacked for them. Matching canvases "
        "that a dataset did not record still overlay, with a warning.",
    )
    cmp_group.add_argument(
        "--compare-stimulus",
        type=_choice_type("compare_stimulus"),
        choices=_cli_choices("compare_stimulus"),
        default="both",
        help="On an overlay, whose word boxes and text to draw (default: both). "
        "Two datasets' word boxes line up only when the text is the same. "
        "A two-scanpath replay shows B's text for 'b' and A's text for 'a' or 'both'.",
    )
    # Named `-a` / `-b` after the `style_a` / `style_b` pair rather
    # than `--label`, which would read as a sibling of `--no-labels` (the word
    # labels on the stimulus) and mean something else entirely.
    cmp_group.add_argument(
        "--label-a",
        metavar="TEXT",
        help=(
            "Name of scanpath A in the legend and tooltips. Requires a comparison "
            "(--compare-participant/--compare-trial) and --label-b."
        ),
    )
    cmp_group.add_argument(
        "--label-b",
        metavar="TEXT",
        help=("Name of scanpath B in the legend and tooltips. Requires --label-a."),
    )
    _add_switch(
        cmp_group,
        "show_legend",
        "Draw the legend naming scanpaths A and B in a comparison or replay.",
    )
    # Named after `compare_scanpaths`'s `style_a` / `style_b`, like the
    # `--label-a` / `--label-b` pair above; C and D after their letters.
    for side, which in (("a", "A"), ("b", "B"), ("c", "C"), ("d", "D")):
        cmp_group.add_argument(
            f"--style-{side}",
            dest=f"style_{side}",
            action="append",
            metavar="SPEC",
            help=f"Style for scanpath {which}, repeatable: KEY=VALUE[,...]. "
            "Colors (#RRGGBB): fixation_color, saccade_color, word_box_color (word-box "
            "outline; default fixation_color), word_box_fill_color (default "
            "--word-box-fill-color), raw_gaze_color (default fixation_color). Also "
            "heatmap_colorscale (default --heatmap-colorscale, on the shared "
            f"range), saccade_style ({'|'.join(SACCADE_DASH_OPTIONS.values())}), "
            "saccade_width (px), marker_size_range (MIN:MAX), fixation_opacity (0–1), "
            "word_box_line_opacity / word_box_fill_opacity (0–1; default "
            "--word-box-line-opacity / --word-box-fill-opacity), "
            f"hollow_fixations (on|off). E.g. --style-{side} fixation_color=#D55E00,fixation_opacity=0.5. "
            "A replay uses the fixation and saccade styles."
            + (f" Needs a scanpath {which} (--compare-extra)." if side in "cd" else ""),
        )


def _add_compare_filter_flags(cmp_group: argparse._ArgumentGroup) -> None:
    """B's, C's and D's own fixation flags, saccade classes and windows."""
    # Scanpath B's own filters — the app's "· B" blocks under 🧹 Filter.
    # A's are the ordinary --fixation-flag / --saccade-types /
    # --fixation-index-range, which on their own filter both scanpaths.
    cmp_group.add_argument(
        "--compare-fixation-flag",
        "--fixation-flags-b",
        dest="compare_fixation_flags",
        action="append",
        metavar="SPEC",
        help="Filters & highlights for scanpath B only. Repeatable. Same SPEC "
        "as --fixation-flag, e.g. --compare-fixation-flag "
        "short=hide,threshold_ms=80. Replaces --fixation-flag for B.",
    )
    cmp_group.add_argument(
        "--compare-saccade-types",
        dest="compare_saccade_types",
        metavar="CLASSES",
        help="The saccade types scanpath B draws, comma-separated, named as in "
        "--saccade-types. Replaces --saccade-types for B. Not with "
        "--animate, which draws every type.",
    )
    cmp_group.add_argument(
        "--compare-fixation-index-range",
        "--fixation-index-range-b",
        dest="compare_fixation_index_range",
        metavar="START:END|all",
        help="Draw only fixations START to END of scanpath B, counting from 1, "
        "both included. Use all to keep B’s full reading when A has a window.",
    )
    # C's and D's own filters and window, named after their letters as B's
    # `--fixation-flags-b` / `--fixation-index-range-b` aliases are.
    for letter in ("c", "d"):
        which = letter.upper()
        cmp_group.add_argument(
            f"--fixation-flags-{letter}",
            dest=f"fixation_flags_{letter}",
            action="append",
            metavar="SPEC",
            help=f"Filters & highlights for scanpath {which} only. Repeatable. "
            "Same SPEC as --fixation-flag. Replaces --fixation-flag for "
            f"{which}. Needs a scanpath {which} (--compare-extra).",
        )
        cmp_group.add_argument(
            f"--saccade-types-{letter}",
            dest=f"saccade_types_{letter}",
            metavar="CLASSES",
            help=f"The saccade types scanpath {which} draws, comma-separated, "
            f"named as in --saccade-types. Replaces --saccade-types for "
            f"{which}. Not with --animate. Needs a scanpath {which} "
            "(--compare-extra).",
        )
        cmp_group.add_argument(
            f"--fixation-index-range-{letter}",
            dest=f"fixation_index_range_{letter}",
            metavar="START:END",
            help=f"Draw only fixations START to END of scanpath {which}, "
            "counting from 1, both included. Without it, every fixation of "
            f"{which} is drawn, whatever window A and B have; with --settings, "
            f"its saved window. 'all' draws every fixation of {which}.",
        )


def _add_compare_dataset_flags(cmp_group: argparse._ArgumentGroup) -> None:
    """B's stimulus image, and B's, C's and D's own datasets."""
    cmp_group.add_argument(
        "--stimulus-image-b",
        metavar="PATH",
        help="Scanpath B's stimulus image, for a side-by-side or stacked "
        "comparison across two datasets, where each panel draws its image. "
        "Sized and placed like --stimulus-image.",
    )
    cmp_group.add_argument(
        "--stimulus-image-size-b",
        metavar="WxH",
        help="Size of --stimulus-image-b in px (default: the PNG's pixel size, "
        "else --compare-canvas, else --canvas).",
    )
    cmp_group.add_argument(
        "--stimulus-image-origin-b",
        metavar="X,Y",
        help="Top-left corner of --stimulus-image-b in B's screen px (default: 0,0).",
    )
    cmp_group.add_argument(
        "--compare-words",
        metavar="PATH",
        nargs="+",
        help="The Words table for a second dataset, B's. Same formats and "
        "globbing as --words.",
    )
    cmp_group.add_argument(
        "--compare-fixations",
        metavar="PATH",
        nargs="+",
        help="The Fixations table for a second dataset, B's. Same formats and "
        "globbing as --fixations.",
    )
    cmp_group.add_argument(
        "--compare-raw-gaze",
        metavar="PATH",
        nargs="+",
        help="The Raw gaze table for the second dataset, drawn under B's "
        "scanpath. Same formats as --raw-gaze. Alone, it is a samples-only "
        "second dataset; with no second dataset, --raw-gaze already covers "
        "both scanpaths.",
    )
    for flag, table, mirrors in (
        ("--compare-word-schema", "--compare-words", "--word-schema"),
        ("--compare-fixation-schema", "--compare-fixations", "--fixation-schema"),
        ("--compare-raw-gaze-schema", "--compare-raw-gaze", "--raw-gaze-schema"),
    ):
        cmp_group.add_argument(
            flag,
            metavar="JSON",
            help=f"Column mapping for the {table} table, replacing auto-detection. "
            f"Same form as {mirrors}.",
        )
    _add_compare_derive_flags(cmp_group)
    cmp_group.add_argument(
        "--compare-dataset-name",
        metavar="NAME",
        default="Dataset B",
        help="Name of the second dataset, used in the trace names (default: "
        "'Dataset B').",
    )
    cmp_group.add_argument(
        "--compare-canvas",
        "--canvas-b",
        metavar="WxH",
        help="The second dataset's screen size in px, e.g. 1680x1050. Estimated "
        "from its data when left out. An overlay, or --animate with both "
        "scanpaths, checks it against --canvas.",
    )
    _add_extra_dataset_flags(cmp_group)
    # There is no --monitor-mm / --viewing-distance (or --compare-* twin): the
    # cross-dataset overlay gate compares pixels and rescales nothing, so no
    # figure would read them.


def _add_compare_derive_flags(
    cmp_group: argparse._ArgumentGroup, letter: str = ""
) -> None:
    """``--compare-derive`` and ``--compare-derive-split``: ``--derive`` for
    the second dataset's tables (``letter`` ``"c"`` / ``"d"``: C's or D's own)."""
    suffix = f"-{letter}" if letter else ""
    dest = f"compare_derive{'_' + letter if letter else ''}"
    which = (
        f"scanpath {letter.upper()}'s own dataset" if letter else "the second dataset"
    )
    cmp_group.add_argument(
        f"--compare-derive{suffix}",
        dest=dest,
        action="append",
        type=_derive_flag,
        metavar="REGEX",
        default=None,
        help=f"Like --derive, for {which}: made from the file names of its "
        f"--compare-*{suffix} tables before their columns are mapped. Repeat it "
        "to apply several, in order.",
    )
    cmp_group.add_argument(
        f"--compare-derive-split{suffix}",
        dest=dest,
        action="append",
        type=_derive_split_flag,
        metavar="DELIMITER",
        help=f"Like --derive-split, for {which}.",
    )


#: The flags that load scanpath C's own dataset (``-d`` for D), each the
#: counterpart of B's flag without the letter.
_EXTRA_DATASET_OPTIONS = (
    "compare_words",
    "compare_fixations",
    "compare_raw_gaze",
    "compare_word_schema",
    "compare_fixation_schema",
    "compare_raw_gaze_schema",
    "compare_derive",
    "compare_dataset_name",
    "compare_canvas",
)


def _add_extra_dataset_flags(cmp_group: argparse._ArgumentGroup) -> None:
    """``--compare-words-c`` and the rest: C's and D's own datasets, each flag
    read as B's counterpart is. Without them C and D are A's dataset's."""
    for letter in ("c", "d"):
        which = letter.upper()
        for table in ("words", "fixations", "raw-gaze"):
            cmp_group.add_argument(
                f"--compare-{table}-{letter}",
                metavar="PATH",
                nargs="+",
                help=f"Like --compare-{table}, for scanpath {which}'s dataset "
                "when it is not A's.",
            )
        for table in ("word", "fixation", "raw-gaze"):
            cmp_group.add_argument(
                f"--compare-{table}-schema-{letter}",
                metavar="JSON",
                help=f"Like --compare-{table}-schema, for scanpath {which}'s tables.",
            )
        _add_compare_derive_flags(cmp_group, letter)
        cmp_group.add_argument(
            f"--compare-dataset-name-{letter}",
            metavar="NAME",
            help=f"Name of scanpath {which}'s dataset, used in the trace names "
            f"(default: 'Dataset {which}').",
        )
        cmp_group.add_argument(
            f"--compare-canvas-{letter}",
            metavar="WxH",
            help=f"Scanpath {which}'s screen size in px, like --compare-canvas.",
        )


#: The options whose ``None`` is a choice, written ``''`` on the command line.
_NONE_WHEN_EMPTY = frozenset({"heatmap_column", "heatmap_title"})

#: The generated options a blank value leaves at their default rather than
#: hands to the builder.
_DEFAULT_WHEN_EMPTY = frozenset({"color_by", "fixation_color", "saccade_color"})


def _field_flag_values(
    args: argparse.Namespace, *, replay_only: bool
) -> dict[str, object]:
    """The values of the flags `_add_field_flag` generated, as builder
    keywords: only the flags given, a choice in the builder's spelling.

    ``replay_only`` picks the options only a replay takes, which
    `animate_scanpath` is handed beside the overrides (`plot_scanpath` and
    `compare_scanpaths` refuse them); otherwise, the rest."""
    values: dict[str, object] = {}
    for name in FIELD_FLAGS:
        option = FIELDS_BY_NAME[name]
        value = getattr(args, name)
        if (option.views <= REPLAY) != replay_only or value is None:
            continue
        if value == "" and name in _DEFAULT_WHEN_EMPTY:
            continue
        if isinstance(option, Choice):
            value = parse_field(name, value)
        elif isinstance(option, Pair):
            value = tuple(value)
        elif value == "" and name in _NONE_WHEN_EMPTY:
            value = None
        values[name] = value
    return values


def _animation_only(args: argparse.Namespace) -> dict[str, object]:
    """The replay-only options a command line sets, as `animate_scanpath`
    keywords."""
    return _field_flag_values(args, replay_only=True)


#: The keys `--style-a` / `--style-b` take, each with its value parser.
_STYLE_KEYS = (
    "fixation_color",
    "saccade_color",
    "word_box_color",
    "word_box_fill_color",
    "raw_gaze_color",
    "heatmap_colorscale",
    "saccade_style",
    "saccade_width",
    "marker_size_range",
    "fixation_opacity",
    "word_box_line_opacity",
    "word_box_fill_opacity",
    "hollow_fixations",
)


#: The ``--style-*`` keys whose value is a ``#RRGGBB`` color.
_STYLE_COLOR_KEYS = frozenset(
    {
        "fixation_color",
        "saccade_color",
        "word_box_color",
        "word_box_fill_color",
        "raw_gaze_color",
    }
)


def _style_color(raw: str) -> str:
    if not HEX_COLOR.fullmatch(raw):
        raise ValueError
    return raw


def _style_colorscale(raw: str) -> str:
    try:
        return _colorscale_name(raw)
    except argparse.ArgumentTypeError:
        raise ValueError from None


def _style_dash(raw: str) -> str:
    if raw not in SACCADE_DASH_OPTIONS.values():
        raise ValueError
    return raw


def _style_size_range(raw: str) -> tuple[int, int]:
    """``MIN:MAX`` in either order, as ``(smaller, larger)``."""
    lo, hi = (int(part) for part in raw.split(":"))
    return (min(lo, hi), max(lo, hi))


def _style_switch(raw: str) -> bool:
    if (hollow := parse_switch(raw)) is None:
        raise ValueError
    return hollow


#: The ``--style-*`` keys read by their own parser rather than as a figure field.
_STYLE_PARSERS: dict[str, Callable[[str], object]] = {
    "heatmap_colorscale": _style_colorscale,
    "saccade_style": _style_dash,
    "marker_size_range": _style_size_range,
    "hollow_fixations": _style_switch,
}


def _style_value(name: str, raw: str) -> object:
    """One ``--style-*`` value as its key takes it; `ValueError` when it can't be
    read."""
    if name in _STYLE_COLOR_KEYS:
        return _style_color(raw)
    if (parse := _STYLE_PARSERS.get(name)) is not None:
        return parse(raw)
    if name.endswith("_opacity"):
        return parse_field(name, raw)
    return float(raw)  # saccade_width


def _parse_style_spec(specs: list[str] | None, flag: str) -> dict[str, Any] | None:
    """``["fixation_color=#aa0000,fixation_opacity=0.5"]`` → ``compare_scanpaths``'s style dict.

    The inverse of `code_snippet._style_spec`. Colors are ``#RRGGBB`` only —
    the value is split on commas, so a CSS ``rgb(…)`` could never arrive whole —
    and every value is checked here rather than left to fail inside the builder.
    """
    if not specs:
        return None
    dashes = tuple(SACCADE_DASH_OPTIONS.values())
    style: dict[str, Any] = {}
    for spec in specs:
        for option in (part.strip() for part in spec.split(",") if part.strip()):
            name, sep, raw = option.partition("=")
            name, raw = name.strip(), raw.strip()
            name = RENAMED_STYLE_KEYS.get(name, name)
            try:
                if not sep or name not in _STYLE_KEYS:
                    raise ValueError
                style[name] = _style_value(name, raw)
            except ValueError:
                raise SystemExit(
                    f"{flag}: can't read {option!r}. Expected KEY=VALUE with KEY "
                    f"one of {', '.join(_STYLE_KEYS)} — colors as #RRGGBB, "
                    "heatmap_colorscale a Plotly color scale, "
                    f"saccade_style one of {', '.join(dashes)}, marker_size_range "
                    "as MIN:MAX, hollow_fixations as on/off (or true/false)."
                )
    return style


def _compare_labels(args: argparse.Namespace) -> tuple[str, str] | None:
    """The `--label-a` / `--label-b` pair, or None for the composed default.

    Validated both-or-neither in `render`'s argument checks, so by the time
    this runs, one flag being set means both are.
    """
    if args.label_a is None or args.label_b is None:
        return None
    return str(args.label_a), str(args.label_b)


def _replay_label_overrides(args: argparse.Namespace) -> dict[str, str]:
    return {
        key: value
        for key in ("label_a", "label_b")
        if (value := getattr(args, key)) is not None
    }


def _comparison_ids(args: argparse.Namespace) -> tuple[str, str] | None:
    """Resolve B once for rendering, diagnostics, and printed reproductions."""
    if args.compare_participant is None and args.compare_trial is None:
        return None
    if not args.compare_participant or not args.compare_trial:
        raise SystemExit("--compare-participant and --compare-trial require both IDs.")
    return cast("tuple[str, str]", (args.compare_participant, args.compare_trial))


#: The options C and D each have a flag for, ``--style-c`` / ``--style-d``.
_EXTRA_OPTIONS = (
    "style",
    "fixation_flags",
    "saccade_types",
    "fixation_index_range",
    *_EXTRA_DATASET_OPTIONS,
)


def _refuse_orphan_extra_flags(args: argparse.Namespace, count: int) -> None:
    """Stop on a C or D flag (``--style-c``, ``--fixation-index-range-d``, …) whose
    scanpath ``--compare-extra`` does not add."""
    for position, letter in enumerate("cd"):
        if count > position:
            continue
        for option in _EXTRA_OPTIONS:
            if getattr(args, f"{option}_{letter}", None):
                flag = f"--{option.replace('_', '-')}-{letter}"
                needed = (
                    "a --compare-extra"
                    if position == 0
                    else "two --compare-extra (C, then D)"
                )
                raise SystemExit(
                    f"{flag} sets scanpath {letter.upper()}, so it needs {needed}."
                )


def _comparison_extras(args: argparse.Namespace) -> tuple[ComparedReading, ...]:
    """Scanpaths C and D, from ``--compare-extra`` and the flags that go with
    it, else from the settings file (``args.saved_extras``), whose readings
    the C and D flags restyle."""
    values = list(getattr(args, "compare_extra", None) or ())
    screens = list(getattr(args, "compare_extra_screen", None) or ())
    saved = tuple(getattr(args, "saved_extras", None) or ())
    if not values and saved and args.compare_ids is not None:
        _check_saved_extra_flags(args, saved)
        readings = (_with_extra_dataset(args, reading) for reading in saved)
        return tuple(
            _with_extra_flags(args, reading)
            for reading in readings
            if _has_its_tables(args, reading)
        )
    if not _check_extra_flags(args, values, screens):
        return ()

    extras: list[ComparedReading] = []
    for position, value in enumerate(values):
        ids = parse_compare_value(value)
        if ids is None:
            raise SystemExit(
                f"--compare-extra {value!r}: expected PARTICIPANT:TRIAL, "
                "e.g. --compare-extra l37_273:l37_273_2_1_1_Ele."
            )
        screen = str(screens[position]) if position < len(screens) else ""
        reading = ComparedReading(
            participant=ids[0], trial=ids[1], screen=screen or None, slot=position + 2
        )
        extras.append(_with_extra_flags(args, _with_extra_dataset(args, reading)))
    return tuple(extras)


def _check_extra_flags(
    args: argparse.Namespace, values: Sequence[object], screens: Sequence[object]
) -> bool:
    """Stop on ``--compare-extra`` flags that do not fit together; ``False``
    when none adds a scanpath."""
    from .figures.figure_style import MAX_COMPARE_SCANPATHS

    _refuse_orphan_extra_flags(args, len(values))
    if not values:
        for flag in ("screen", "label"):
            if getattr(args, f"compare_extra_{flag}", None):
                raise SystemExit(f"--compare-extra-{flag} needs --compare-extra.")
        return False
    if args.compare_ids is None:
        raise SystemExit(
            "--compare-extra adds a scanpath after B, so it needs "
            "--compare-participant and --compare-trial too."
        )
    if len(values) > MAX_COMPARE_SCANPATHS - 2:
        raise SystemExit(
            f"A comparison draws at most {MAX_COMPARE_SCANPATHS} scanpaths, so "
            f"--compare-extra takes at most {MAX_COMPARE_SCANPATHS - 2}."
        )
    if len(screens) > len(values):
        raise SystemExit(
            "--compare-extra-screen is given more often than --compare-extra."
        )
    if len(getattr(args, "compare_extra_label", None) or ()) > len(values):
        raise SystemExit(
            "--compare-extra-label is given more often than --compare-extra."
        )
    return True


def _check_saved_extra_flags(
    args: argparse.Namespace, saved: Sequence[ComparedReading]
) -> None:
    """Stop on a C or D flag for a letter the settings file draws no reading
    for, and on ``--compare-extra`` companions that need ``--compare-extra``."""
    letters = {reading.letter.lower() for reading in saved}
    for letter in "cd":
        if letter in letters:
            continue
        for option in _EXTRA_OPTIONS:
            if getattr(args, f"{option}_{letter}", None):
                raise SystemExit(
                    f"--{option.replace('_', '-')}-{letter} sets scanpath "
                    f"{letter.upper()}, which the settings file does not draw."
                )
    for flag in ("screen", "label"):
        if getattr(args, f"compare_extra_{flag}", None):
            raise SystemExit(f"--compare-extra-{flag} needs --compare-extra.")


def _extras_raw_gaze(args: argparse.Namespace) -> bool:
    """Whether scanpath C or D brings samples of its own dataset."""
    return any(
        reading.files.raw_gaze for reading in getattr(args, "compare_extras", ())
    )


def _has_its_tables(args: argparse.Namespace, reading: ComparedReading) -> bool:
    """Whether ``render`` can draw a saved C or D: one of A's dataset, or one
    whose own dataset's tables its flags give. Warn about any other, and stop
    on a flag that sets it."""
    files = reading.files
    if not reading.dataset or files.words or files.fixations or files.raw_gaze:
        return True
    letter = reading.letter.lower()
    load = (
        f"give its tables with --compare-words-{letter} / "
        f"--compare-fixations-{letter} to draw it"
    )
    for option in _EXTRA_OPTIONS:
        if getattr(args, f"{option}_{letter}", None):
            raise SystemExit(
                f"--{option.replace('_', '-')}-{letter} sets scanpath "
                f"{reading.letter}, which this run does not draw: it comes from "
                f"another dataset ({reading.dataset}); {load}."
            )
    warnings.warn(
        f"Scanpath {reading.letter} comes from another dataset "
        f"({reading.dataset}), so it is left out; {load}.",
        UserWarning,
        stacklevel=2,
    )
    return False


def _with_extra_flags(
    args: argparse.Namespace, reading: ComparedReading
) -> ComparedReading:
    """``reading`` with the label, style, filters and window its own letter's
    flags (``--style-c`` for C, …) give it over what it already has.
    ``--fixation-index-range-c all`` draws every fixation of a saved C."""
    from dataclasses import replace

    letter = reading.letter.lower()
    labels = _extra_labels(args)
    position = reading.slot - 2
    style = _extra_style(args, letter)
    window = _parse_compare_window(
        getattr(args, f"fixation_index_range_{letter}", None)
    )
    if window is None:
        window = reading.window
    return replace(
        reading,
        label=labels[position] if position < len(labels) else reading.label,
        style={**(reading.style or {}), **style} if style else reading.style,
        window=None if window == "all" else window,
    )


def _with_extra_dataset(
    args: argparse.Namespace, reading: ComparedReading
) -> ComparedReading:
    """``reading`` as a reading of the dataset its letter's
    ``--compare-words-c`` … flags load, named and sized as they say over
    what it already has. Unchanged when they give no table."""
    letter = reading.letter.lower()
    words, fixations, samples = (
        tuple(getattr(args, f"compare_{table}_{letter}", None) or ())
        for table in ("words", "fixations", "raw_gaze")
    )
    tables = {
        "word_schema": words,
        "fixation_schema": fixations,
        "raw_gaze_schema": samples,
    }
    schemas = {}
    for option, given in tables.items():
        flag = f"--compare-{option.replace('_', '-')}-{letter}"
        mapping = _parse_schema_arg(
            getattr(args, f"compare_{option}_{letter}", None), flag
        )
        if mapping is None:
            continue
        if not given:
            raise SystemExit(f"{flag} maps a table no --compare-*-{letter} flag loads.")
        schemas[option] = mapping
    name = getattr(args, f"compare_dataset_name_{letter}", None)
    canvas = getattr(args, f"compare_canvas_{letter}", None)
    derive = tuple(getattr(args, f"compare_derive_{letter}", None) or ())
    if not (words or fixations or samples):
        if derive:
            raise SystemExit(
                f"--compare-derive-{letter} reads the file names of scanpath "
                f"{reading.letter}'s own tables; pass --compare-words-{letter} / "
                f"--compare-fixations-{letter} / --compare-raw-gaze-{letter} too."
            )
        if (name or canvas) and not reading.dataset:
            raise SystemExit(
                f"--compare-dataset-name-{letter} and --compare-canvas-{letter} "
                f"describe scanpath {reading.letter}'s own dataset, so they need "
                f"its tables: --compare-words-{letter} / "
                f"--compare-fixations-{letter}."
            )
        return reading
    screen = _parse_canvas(canvas, f"--compare-canvas-{letter}") or reading.canvas
    return replace(
        reading,
        dataset=name or reading.dataset or f"Dataset {reading.letter}",
        canvas=screen,
        files=ReadingFiles(
            words=words,
            fixations=fixations,
            raw_gaze=samples or None,
            schemas=schemas,
            derive=derive,
            samples_only=bool(samples and not (words or fixations)),
            screen_size=screen or _screen_size(args),
        ),
    )


def _extra_scanpaths(args: argparse.Namespace) -> list[CompareScanpath]:
    """`extra_scanpaths` for `compare_scanpaths` / `animate_scanpath`, each
    of C and D of another dataset with that dataset's tables."""
    from .figures.saved_view import extra_scanpaths

    readings = args.compare_extras
    scanpaths = extra_scanpaths(
        readings, animates=bool(getattr(args, "animate", False))
    )
    return [
        _with_own_tables(args, reading, scanpath)
        for reading, scanpath in zip(readings, scanpaths, strict=True)
    ]


def _with_own_tables(
    args: argparse.Namespace, reading: ComparedReading, scanpath: CompareScanpath
) -> CompareScanpath:
    """``scanpath`` with the tables, name and screen of ``reading``'s own
    dataset, when it has one (`_with_extra_dataset`)."""
    files = reading.files
    if not (files.words or files.fixations or files.raw_gaze):
        return scanpath
    from . import api

    letter = reading.letter.lower()
    schema_flags = {
        option: f"{flag}-{letter}" for option, flag in _COMPARE_SCHEMA_FLAGS.items()
    }
    words = fixations = None
    try:
        if files.words or files.fixations:
            words, fixations = api.load_scanpath_data(
                list(files.words) or None,
                list(files.fixations) or None,
                word_schema=files.schemas.get("word_schema"),
                fixation_schema=files.schemas.get("fixation_schema"),
                keep_columns=args.keep_columns,
                derive=list(files.derive) or None,
                screen_size=reading.canvas or _screen_size(args),
                names="canonical",
            )
        samples = (
            api.load_raw_gaze(
                list(files.raw_gaze),
                raw_gaze_schema=files.schemas.get("raw_gaze_schema"),
                derive=list(files.derive) or None,
                screen_size=reading.canvas or _screen_size(args),
                names="canonical",
            )
            if files.raw_gaze
            else None
        )
    except (ValueError, FileNotFoundError, OSError) as exc:
        raise SystemExit(
            f"Scanpath {reading.letter}'s dataset: "
            + _load_error_message(exc, schema_flags=schema_flags)
        )
    return replace(
        scanpath,
        words=words,
        fixations=fixations,
        raw_gaze=samples,
        dataset=reading.dataset,
        setup=_compare_setup_snapshot(reading.canvas),
    )


def _extra_style(args: argparse.Namespace, letter: str) -> dict[str, Any]:
    """C's style (``letter`` ``"c"``) or D's: ``--style-c``, with
    ``--fixation-flags-c`` / ``--saccade-types-c`` as its
    ``fixation_flags`` / ``saccade_types``."""
    style = dict(
        _parse_style_spec(getattr(args, f"style_{letter}", None), f"--style-{letter}")
        or {}
    )
    flags = getattr(args, f"fixation_flags_{letter}", None)
    if flags:
        style["fixation_flags"] = _parse_fixation_flags(flags)
    classes = getattr(args, f"saccade_types_{letter}", None)
    if classes:
        if getattr(args, "animate", False):
            raise SystemExit(
                f"--saccade-types-{letter} filters a comparison figure; "
                "the --animate co-animation has no saccade-class filter."
            )
        style["saccade_types"] = _parse_saccade_types_arg(
            classes, f"--saccade-types-{letter}"
        )
    return style


def _extra_labels(args: argparse.Namespace) -> tuple[str | None, ...]:
    """``--compare-extra-label``'s names, C's first; an empty one is none."""
    return tuple(
        str(label) or None for label in getattr(args, "compare_extra_label", None) or ()
    )


def _compare_schemas(args: argparse.Namespace) -> dict[str, dict[str, Any]]:
    """The second dataset's column mappings, keyed as the loaders take them
    (``word_schema`` / ``fixation_schema`` / ``raw_gaze_schema``); only those given.

    Parsed once, when ``render`` checks its flags before loading anything, and
    kept on ``args``: a mapping can be a file, read once."""
    cached = getattr(args, "_compare_schema_maps", None)
    if cached is not None:
        return cached
    schemas = {}
    for option, flag in _COMPARE_SCHEMA_FLAGS.items():
        mapping = _parse_schema_arg(getattr(args, f"compare_{option}", None), flag)
        if mapping is not None:
            schemas[option] = mapping
    args._compare_schema_maps = schemas
    return schemas


def _compare_second_dataset(
    api: ModuleType,
    args: argparse.Namespace,
    words: pd.DataFrame,
    fixations: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame, bool]:
    """``(words_b, fixations_b)`` for the comparison — A's frames unless given.

    Returns the *whole* second dataset, not one trial; both callers slice it.
    """
    if not (args.compare_words or args.compare_fixations):
        return words, fixations, False
    schemas = _compare_schemas(args)
    try:
        return (
            *cast(
                "tuple[pd.DataFrame, pd.DataFrame]",
                api.load_scanpath_data(
                    args.compare_words,
                    args.compare_fixations,
                    word_schema=schemas.get("word_schema"),
                    fixation_schema=schemas.get("fixation_schema"),
                    keep_columns=args.keep_columns,
                    derive=args.compare_derive,
                    screen_size=_compare_screen_size(args),
                    names="canonical",
                ),
            ),
            True,
        )
    except (ValueError, FileNotFoundError, OSError) as exc:
        raise SystemExit(
            "--compare-words/--compare-fixations: "
            + _load_error_message(exc, schema_flags=_COMPARE_SCHEMA_FLAGS)
        )


def _report_render_metadata(
    args: argparse.Namespace,
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    raw_gaze: pd.DataFrame | None,
    column_names: dict[str, Any],
) -> None:
    """Check metadata against all loaded readings and print the requested trial list."""
    from . import api
    from .dataio import metadata as _metadata

    Grain = _metadata.Grain
    readings = _metadata.recording_keys(fixations, words, raw_gaze)
    reader_column = args.trial_metadata_reader_column
    if reader_column and not args.trial_metadata:
        raise SystemExit(
            "--trial-metadata-participant-column needs --trial-metadata: it names a "
            "column in that table."
        )
    loaders = {
        Grain.PARTICIPANT: lambda path: api.load_participant_metadata(
            path, participants=readings
        ),
        Grain.TRIAL: lambda path: api.load_trial_metadata(
            path, participant_column=reader_column, trials=readings
        ),
        Grain.TEXT: lambda path: api.load_text_metadata(path, texts=readings),
    }
    attached = {}
    for grain, load in loaders.items():
        path = getattr(args, f"{grain}_metadata")
        if not path:
            continue
        try:
            table = attached[grain] = load(path)
        except (ValueError, FileNotFoundError, OSError) as exc:
            raise SystemExit(str(exc))
        report = table.report
        keyed = ""
        if grain is Grain.TRIAL:
            by = "participant + trial" if table.keyed_by_participant else "trial id"
            keyed = f", keyed by {by}"
        print(
            f"{grain.capitalize()} metadata: {_count(len(table.fields), 'field')} "
            f"({', '.join(table.names)}) for "
            f"{_count(len(report.matched), str(grain))}{keyed}.",
            file=sys.stderr,
        )
        _print_join_details(report, limit=20 if grain is Grain.TRIAL else None)

    if not args.list_trials:
        return

    identity = ["participant_id", "trial_id"]
    combos = _metadata.unambiguous_readings(readings).sort_values(identity)
    for grain in Grain:
        if grain is Grain.TEXT:
            # Keep the listing's column order: reader/trial fields, then text ID
            # and fields.
            combos["text_id"] = combos.pop("text_id")
        combos = _metadata.project(attached.get(grain), combos)
    if sys.stderr.isatty():
        print(
            f"{len(combos)} trial{'' if len(combos) == 1 else 's'}. Pass the "
            "participant as -p and the trial as -t.",
            file=sys.stderr,
        )
    # The ids under the dataset's own names.
    print(_listed(combos, column_names).to_string(index=False))


def _listed(table: pd.DataFrame, column_names: dict[str, Any]) -> pd.DataFrame:
    """A trial or screen listing with its ids under the dataset's own names —
    what ``--list-trials`` / ``--list-screens`` print."""
    if not column_names:
        return table
    return _cn.as_written(table, _cn.across_tables(column_names).identity())


def _load_compare_samples(
    api: ModuleType, args: argparse.Namespace, *, cross_dataset: bool
) -> pd.DataFrame | None:
    raw_gaze_b = None
    if args.compare_raw_gaze:
        if not cross_dataset:
            raise SystemExit(
                "--compare-raw-gaze is the second dataset's raw gaze; pass "
                "--compare-words/--compare-fixations too, or use "
                "--raw-gaze, which covers both scanpaths of one dataset."
            )
        try:
            raw_gaze_b = cast(
                "pd.DataFrame",
                api.load_raw_gaze(
                    args.compare_raw_gaze,
                    raw_gaze_schema=_compare_schemas(args).get("raw_gaze_schema"),
                    derive=args.compare_derive,
                    screen_size=_compare_screen_size(args),
                    names="canonical",
                ),
            )
        except (ValueError, FileNotFoundError, OSError) as exc:
            raise SystemExit(
                "--compare-raw-gaze: "
                + _load_error_message(exc, schema_flags=_COMPARE_SCHEMA_FLAGS)
            )
    return raw_gaze_b


def _compare_animation_frames(
    api: ModuleType,
    args: argparse.Namespace,
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    setup: SetupSnapshot | None,
) -> dict[str, Any]:
    """`animate_scanpath`'s keywords for scanpath B of a dual co-animation.

    B's single-trial frames and, when they come from a second dataset, that
    dataset's name and whatever screens the flags state. A co-animation draws
    both readings on one clock in one coordinate space — an overlay — so the API
    refuses two different screens on exactly the terms `compare_scanpaths`
    refuses ``layout="overlay"``, reading a screen the flags don't state off its
    data.
    """
    participant_b, trial_b = args.compare_ids
    words_b, fixations_b, cross_dataset = _compare_second_dataset(
        api, args, words, fixations
    )
    if args.compare_raw_gaze and not cross_dataset:
        # A separate samples-only recording can supply B on its own.
        words_b, fixations_b = words.iloc[:0], fixations.iloc[:0]
        cross_dataset = True
    samples_b = _load_compare_samples(api, args, cross_dataset=cross_dataset)
    frames = {"trial_b": (participant_b, trial_b)}
    if cross_dataset:
        frames.update(words_b=words_b, fixations_b=fixations_b, raw_gaze_b=samples_b)
    if args.compare_screen is not None:
        frames["screen_b"] = args.compare_screen
    if cross_dataset:
        frames.update(
            dataset_b=args.compare_dataset_name,
            setup=setup,
            setup_b=_compare_setup_snapshot(
                _parse_canvas(args.compare_canvas, "--compare-canvas")
            ),
        )
    return frames


def _inferred_screen_hint(
    args: argparse.Namespace, canvas: tuple[Any, ...] | None
) -> str:
    """The flag that states a screen a refusal only read off the data.

    `setups_comparable` says the readings were *recorded* on different screens,
    but a screen no flag gives is the extent of that trial's data — rarely the
    whole display — so `render` names the flag that states it.
    """
    hint = _ab_screen_hint(args, canvas)
    unstated = [
        reading.letter
        for reading in getattr(args, "compare_extras", ())
        if reading.dataset and reading.canvas is None
    ]
    if unstated:
        flags = " / ".join(f"--compare-canvas-{letter.lower()}" for letter in unstated)
        whose = " and ".join(unstated)
        hint += (
            f" Scanpath {whose}'s screen was read off its data too; state it "
            f"with {flags}."
            if hint
            else f" Scanpath {whose}'s screen was read off its data, which "
            "rarely spans the whole screen; if it was shown on A's, state it "
            f"with {flags}."
        )
    return hint


def _ab_screen_hint(args: argparse.Namespace, canvas: tuple[Any, ...] | None) -> str:
    """`_inferred_screen_hint` for A and B: B's screen is its own only when it
    comes from a second dataset."""
    b_own = bool(args.compare_words or args.compare_fixations or args.compare_raw_gaze)
    a_inferred = canvas is None
    b_inferred = b_own and args.compare_canvas is None
    if a_inferred and b_inferred:
        return (
            " Neither screen was stated, so both were read off the data, which "
            "rarely spans the whole screen; if they were shown on one, state it "
            "with --canvas and --compare-canvas."
        )
    if b_inferred:
        return (
            " The second dataset's screen was read off its data, which rarely "
            "spans the whole screen; if both were shown on one, state it with "
            "--compare-canvas."
        )
    if a_inferred:
        return (
            " The first dataset's screen was read off its data, which rarely "
            "spans the whole screen; if both were shown on one, state it with "
            "--canvas."
        )
    return ""


def _compare_setup_snapshot(
    canvas: tuple[Any, ...] | None, provenance: Provenance = Provenance.MEASURED
) -> SetupSnapshot | None:
    """The caller's stated screen or a corpus default with its provenance.

    ``None`` lets `api.compare_scanpaths` and `api.animate_scanpath` infer the
    screen from the data when neither states it.
    """
    from .dataio.experimental_setup import SetupSnapshot

    if canvas is None or isinstance(canvas, DatasetCanvas):
        return None
    return SetupSnapshot(
        canvas_width=canvas[0], canvas_height=canvas[1], screen_provenance=provenance
    )


def _print_join_details(report: JoinReport, *, limit: int | None = None) -> None:
    """Print unmatched IDs, conflicts and compatible duplicates for any metadata table."""
    for label, keys in (
        ("in the data, not the table", report.only_in_data),
        ("in the table, not the data", report.only_in_table),
        ("rows that disagree (left empty)", report.conflicting),
    ):
        if keys:
            shown = ", ".join(_format_trial_key(key) for key in keys[:limit])
            remaining = len(keys) - len(keys[:limit])
            suffix = f", ... (+{remaining})" if remaining else ""
            print(f"  {len(keys)} {label}: {shown}{suffix}", file=sys.stderr)
    combined = int(getattr(report, "combined_rows", 0) or 0)
    if combined:
        print(
            f"  combined {combined} compatible duplicate row"
            f"{'s' if combined != 1 else ''} (each field keeps the one value "
            "they hold)",
            file=sys.stderr,
        )


def _format_trial_key(key: object) -> str:
    """One trial-metadata report key as text.

    A table keyed by reader *and* trial reports ``(participant, trial)`` pairs
    while one keyed by trial alone reports bare ids, so the two shapes are
    printed by the same helper rather than by two branches at each call site.
    """
    if isinstance(key, tuple):
        return "/".join(str(part) for part in key)
    return str(key)


def _parse_canvas(value: str | None, flag: str = "--canvas") -> tuple[Any, ...] | None:
    if not value:
        return None
    try:
        w, h = (int(part) for part in value.lower().split("x"))
    except ValueError:
        raise SystemExit(f"{flag} expects WxH (e.g. 2560x1440), got {value!r}")
    if w <= 0 or h <= 0:
        raise SystemExit(f"{flag} dimensions must be positive, got {value!r}")
    return (w, h)


# Flags that imply a figure option without sharing its argparse destination.
_IMPLIED_FLAGS = {
    "saccade_color_mode": ("--saccade-type-colors", "--saccade-type-color"),
    "show_connectors": ("--drift-connectors",),
    "connector_y": ("--drift-connectors",),
    "illustration_reasons": ("--illustration",),
    "raw_gaze": ("--sample-raw-gaze",),
}


def _flags_for(
    keys: list[str], parser: argparse.ArgumentParser, argv: list[str]
) -> list[str]:
    """Name the spelling the user supplied in a warning about an ignored setting."""
    from .api import ILLUSTRATION_PRESET

    supplied = [
        word.partition("=")[0] for word in _current_flags(argv) if word.startswith("--")
    ]
    flags = parser._option_string_actions
    names = []
    for key in keys:
        canonical = "--" + key.replace("_", "-")
        action = flags.get(canonical)
        dest = action.dest if action else key
        related = {
            flag
            for entry in parser._actions
            if entry.dest == dest
            for flag in entry.option_strings
        } | set(_IMPLIED_FLAGS.get(key, ()))
        if key in ILLUSTRATION_PRESET:
            related.add("--illustration")
        names.append(
            next((flag for flag in reversed(supplied) if flag in related), key)
        )
    return sorted(set(names))


def _require_image(path: str, flag: str) -> None:
    """Refuse a missing image file: a mistyped path would draw the figure
    without its stimulus."""
    if not str(path).startswith("data:") and not Path(path).is_file():
        raise SystemExit(f"{flag}: image not found: {path}. Nothing was written.")


def _parse_saccade_types_arg(value: str, flag: str) -> list[str]:
    """A ``--saccade-types``-style list → the classes in canonical order."""
    names = [p.strip() for p in value.split(",") if p.strip()]
    if names == [NO_SACCADE_TYPES]:
        return []
    unknown = [n for n in names if n not in SACCADE_CLASS_ORDER]
    if unknown or not names:
        raise SystemExit(
            f"{flag} expects a comma-separated subset of "
            f"{', '.join(SACCADE_CLASS_ORDER)}; got {value!r}."
        )
    return [cls for cls in SACCADE_CLASS_ORDER if cls in set(names)]


def _parse_fixation_index_range(value: str | None) -> tuple[int, int] | None:
    """``"1:40"`` → ``(1, 40)`` — the fixation-index window (both inclusive)."""
    if not value:
        return None
    try:
        return fixation_window(value.split(":" if ":" in value else "-"))
    except ValueError as exc:
        raise SystemExit(
            f"--fixation-index-range expects START:END (1-based, both inclusive): {exc}"
        ) from exc


def _parse_compare_window(value: str | None) -> ComparisonWindow | None:
    return "all" if value == "all" else _parse_fixation_index_range(value)


def _parse_legend_layout(specs: list[str]) -> dict[str, Any]:
    """``["saccades=right,stacked,14"]`` → the ``legend_layout`` dict.

    One ``KIND=SPEC`` per flag; SPEC is ``plots.parse_legend_spec``'s spelling,
    the one the ``legend_<kind>`` link parameters use too.
    """
    from .figures.plots import normalize_legend_layout, parse_legend_spec

    layout: dict[str, Any] = {}
    for spec in specs:
        kind, _, text = spec.partition("=")
        kind = kind.strip().lower().replace("-", "_")
        try:
            layout[kind] = parse_legend_spec(text)
            normalize_legend_layout(layout)
        except ValueError as exc:
            raise SystemExit(f"--legend {spec!r}: {exc}") from None
    return layout


def _parse_fixation_flags(specs: list[str]) -> dict[str, Any]:
    """``["short=hide,threshold_ms=80"]`` → the ``fixation_flags`` dict.

    The app builds the same dict from its ``global_fixclass_*`` keys
    (``controls._collect_fixation_flags``) and a saved config carries it whole,
    so the CLI's job is only to spell one category per flag. Unspecified
    categories are left out entirely, which the builder reads as *Off*.
    """
    modes: dict[str, str] = {mode.lower(): mode for mode in FIXATION_FLAG_MODES}
    flags: dict[str, Any] = {}
    for spec in specs:
        head, _, rest = spec.partition(",")
        category, _, mode = head.partition("=")
        category, mode = category.strip().lower(), mode.strip().lower()
        if category not in FIXATION_FLAG_CATEGORIES or mode not in modes:
            raise SystemExit(
                f"--fixation-flag expects CATEGORY=MODE with CATEGORY one of "
                f"{', '.join(FIXATION_FLAG_CATEGORIES)} and MODE one of "
                f"{', '.join(modes)}; got {spec!r}."
            )
        entry: dict[str, Any] = {"mode": modes[mode]}
        for option in (part.strip() for part in rest.split(",") if part.strip()):
            name, _, raw = option.partition("=")
            name, raw = name.strip(), raw.strip()
            if (
                name == "threshold_ms"
                and FIXATION_FLAG_CATEGORIES[category].has_threshold
            ):
                try:
                    entry["threshold_ms"] = float(raw)
                except ValueError:
                    raise SystemExit(
                        f"--fixation-flag threshold_ms expects a number, got {raw!r}."
                    )
            elif name == "symbol" and raw in FIXATION_FLAG_MARKERS:
                entry["symbol"] = raw
            elif name == "color" and HEX_COLOR.fullmatch(raw):
                entry["color"] = raw
            elif name == "tags" and category == "tagged" and raw:
                entry["tags"] = [unquote(tag) for tag in raw.split("|")]
            else:
                raise SystemExit(
                    f"--fixation-flag: unknown or invalid option {option!r} for "
                    f"category {category!r}. Valid: "
                    + (
                        "threshold_ms=N, "
                        if FIXATION_FLAG_CATEGORIES[category].has_threshold
                        else "tags=A|B, "
                        if category == "tagged"
                        else ""
                    )
                    + f"symbol=<{'|'.join(FIXATION_FLAG_MARKERS)}>, color=#RRGGBB."
                )
        flags[category] = entry
    return flags


def _snippet_source_from_args(args: argparse.Namespace) -> SnippetSource:
    """Which ``SnippetSource`` the render command's own input flags describe.

    The inverse of the ``--sample`` / ``--words`` / ``--potec`` / … group, so
    ``--print-code python`` hands back a loader call that reads the same corpus
    this invocation just read — and, with ``--image-root``, matches the same
    stimulus pages to its rows."""
    source = _snippet_data_source(args)
    image_root = getattr(args, "image_root", None)
    if image_root:
        source = replace(
            source,
            options={
                **source.options,
                "image_root": image_root,
                "image_pattern": getattr(args, "image_pattern", None),
            },
        )
    return source


def _snippet_data_source(args: argparse.Namespace) -> SnippetSource:
    """`_snippet_source_from_args` before the stimulus-image folder."""
    from .figures import code_snippet as cs

    if (source := _corpus_snippet_source(args)) is not None:
        return source
    if args.words or args.fixations:
        return _files_snippet_source(args)
    if args.raw_gaze and not args.sample:
        # --raw-gaze as the only input — the samples are the dataset.
        return cs.SnippetSource(
            kind=cs.SOURCE_RAW_GAZE,
            label="raw gaze",
            options={
                "raw_gaze": list(args.raw_gaze),
                **({"derive": list(derive)} if (derive := args.derive) else {}),
                "reading": _files_reading(args),
            },
        )
    return cs.SnippetSource(kind=cs.SOURCE_DEMO, label=SAMPLE_DATA_NAME)


def _corpus_flags(args: argparse.Namespace, corpus: PublicCorpus) -> dict[str, Any]:
    """The loader options ``corpus``' flags give, by the loader's keyword."""
    given = {
        option.keyword: getattr(args, f"{corpus.key}_{option.flag}".replace("-", "_"))
        for option in corpus.options
    }
    return {keyword: value for keyword, value in given.items() if value}


def _corpus_snippet_source(args: argparse.Namespace) -> SnippetSource | None:
    """The snippet source for a draft or a public corpus, or ``None`` for the
    other inputs. ``--eyelink-study`` has no loader a snippet reads."""
    from .figures import code_snippet as cs

    if args.authoring:
        return cs.SnippetSource(
            kind=cs.SOURCE_AUTHOR, label="authored", options={"path": args.authoring}
        )
    for corpus in CORPORA:
        if root := getattr(args, corpus.key):
            return cs.SnippetSource(
                kind=corpus.key,
                label=corpus.short,
                options={"root": root, **_corpus_flags(args, corpus)},
            )
    if getattr(args, "eyelink_study", None):
        raise SystemExit(
            "--print-code does not cover --eyelink-study: its tables are read "
            "with `load_eyelink(study_dir)`, which no printed figure code reads."
        )
    if args.multipleye:
        return cs.SnippetSource(
            kind=cs.SOURCE_MULTIPLEYE,
            label="MultiplEYE",
            options={"root": args.multipleye},
        )
    return None


def _files_snippet_source(args: argparse.Namespace) -> SnippetSource:
    """The snippet source for ``--words`` / ``--fixations`` files."""
    from .figures import code_snippet as cs

    options: dict[str, object] = {
        "words": list(args.words or []),
        "fixations": list(args.fixations or []),
    }
    # The mapping the files were read with, or the snippet's loader
    # auto-detects columns this command was told to read otherwise.
    for option, flag in (
        ("word_schema", "--word-schema"),
        ("fixation_schema", "--fixation-schema"),
    ):
        schema = _parse_schema_arg(getattr(args, option, None), flag)
        if schema:
            options[option] = schema
    if derive := getattr(args, "derive", None):
        options["derive"] = list(derive)
    if args.keep_columns:
        options["keep_columns"] = list(args.keep_columns)
    options["reading"] = _files_reading(args)
    return cs.SnippetSource(kind=cs.SOURCE_FILES, label="files", options=options)


def _files_reading(args: argparse.Namespace) -> dict[str, object]:
    """How ``--print-code``'s code reads your own files, as the loaders'
    keywords: what this invocation asked for, the defaults aside."""
    reading = {
        "setup_file": args.setup_file and args.setup_file.path,
        "merge_character_boxes": args.merge_character_boxes,
        **_file_format_options(args),
        "screen_size": _screen_size(args),
    }
    # ``header`` is on unless its flag turns it off.
    return {
        name: value
        for name, value in reading.items()
        if (value is False if name == "header" else value)
    }


def _print_reproduction_code(
    args: argparse.Namespace,
    mode: Mode,
    overrides: dict[str, Any],
    *,
    canvas: tuple[Any, ...] | None,
    screen_provenance: Provenance,
    participant: str,
    trial: str,
    raw_gaze: bool = False,
) -> None:
    """Print the snippet that rebuilds the figure this invocation renders.

    Built from ``overrides`` — the very dict handed to the builder a few lines
    below — merged onto the kind's effective defaults, so the printed recipe is
    a serializer over the figure's own input rather than a second reading of
    ``args``. ``--palette`` is expanded first, exactly as ``api`` expands it, or
    the snippet would name a preset the figure had already resolved away.
    """
    from .figures import code_snippet as cs

    settings = _snippet_settings(args, mode, overrides, raw_gaze=raw_gaze)
    compare = _snippet_comparison(args, raw_gaze=raw_gaze) if mode.compares else None
    if compare:
        compare = replace(compare, primary_screen_provenance=screen_provenance)
    state = cs.ViewRequest(
        mode=mode,
        settings=settings,
        participant=str(participant),
        trial=str(trial),
        screen=args.screen,
        canvas=None if isinstance(canvas, DatasetCanvas) else canvas,
        base_font_size=args.font_size,
        font_family=args.font_family or "",
        # A font named on the command line is a choice: written even when it
        # is the default.
        font_named=args.font_family is not None,
        title=args.title or "",
        caption=args.caption or "",
        illustration_label=str(args.illustration_label or "auto").lower(),
        eye=_named_eye(args.eye),
        drift_correction=args.drift_correction,
        drift_connectors=bool(args.drift_connectors),
        # A builder *parameter* rather than a figure keyword, like the drift
        # pair above — so it has to be named here or the printed recipe would
        # silently widen the window back to the whole trial.
        fixation_index_range=_parse_fixation_index_range(args.fixation_index_range),
        # B's own window, which both builders that draw a B take.
        fixation_index_range_b=_parse_compare_window(args.compare_fixation_index_range)
        if compare is not None
        else None,
        playback_speed=args.playback_speed,
        autoplay=args.autoplay,
        compare=compare,
    )
    save_kwargs = _snippet_save_kwargs(args)
    caveats = _snippet_caveats(args)
    code = cs.reproduction_code(
        _snippet_source_with_inputs(args),
        state,
        explicit=bool(args.print_code_explicit),
        output=args.output or "scanpath.png",
        save_kwargs=save_kwargs,
        extra_caveats=tuple(caveats),
    )
    _print_code_blocks(args.print_code, code)


def _snippet_settings(
    args: argparse.Namespace,
    mode: Mode,
    overrides: dict[str, Any],
    *,
    raw_gaze: bool,
) -> dict[str, Any]:
    """The figure options the printed snippet sets: the builder's effective
    defaults under this invocation's overrides."""
    settings = {
        **figure_options(mode.builder),
        **expand_palette(overrides, comparing=mode.compares),
    }
    # `plot_scanpath` turns the raw-gaze layer on for the frame it is handed,
    # so `overrides` holds the layer only when it is off (`--no-raw-gaze`, or
    # `--illustration` over fixations). So does `compare_scanpaths` — whose
    # samples may all be B's, C's or D's.
    settings["show_raw_gaze"] = bool(
        raw_gaze or args.compare_raw_gaze or _extras_raw_gaze(args)
    ) and (overrides.get("show_raw_gaze") is not False)
    # The replay-only options are passed to `animate_scanpath` beside the
    # overrides rather than through them, so they never reach `settings` on
    # their own — without this, a silent drop of real
    # `figure_options("animation")` keys.
    if mode.animates:
        settings.update(_animation_only(args))
        # The co-animation's B-side keywords ride `anim_kwargs`, not
        # `overrides`, for the same reason — without this a printed recipe for
        # `--animate --compare-participant … --label-a …` would lose its labels and
        # stimulus.
        if mode.compares:
            settings["compare_stimulus"] = args.compare_stimulus
            if args.settings:
                # The file resolves an unnamed side from the reading it draws.
                settings.pop("label_a", None)
                settings.pop("label_b", None)
            settings.update(_replay_label_overrides(args))
    return settings


def _snippet_comparison(args: argparse.Namespace, *, raw_gaze: bool) -> Comparison:
    """The comparison the printed snippet draws: B as this invocation read it,
    and C and D."""
    from .figures import code_snippet as cs

    compare_participant, compare_trial = args.compare_ids
    second = bool(args.compare_words or args.compare_fixations or args.compare_raw_gaze)
    return cs.Comparison(
        b=ComparedReading(
            participant=compare_participant,
            trial=compare_trial,
            screen=args.compare_screen,
            # B came from a second corpus exactly when its own frames
            # were given, so B's ids are that corpus's — the same caveat
            # the app's Share panel raises.
            dataset=str(args.compare_dataset_name or "Dataset B") if second else None,
            # The tables and screen this invocation read B from, so the
            # printed recipe loads the same B rather than placeholders.
            canvas=_parse_canvas(args.compare_canvas, "--compare-canvas")
            if second
            else None,
            files=_snippet_b_files(args) if second else ReadingFiles(),
        ),
        layout=args.compare_layout,
        compare_stimulus=args.compare_stimulus,
        labels=_compare_labels(args),
        primary_raw_gaze=raw_gaze,
        extras=args.compare_extras,
        palette=args.palette if args.compare_extras else None,
    )


def _snippet_b_files(args: argparse.Namespace) -> ReadingFiles:
    """The tables this invocation read a second dataset's B from."""
    return ReadingFiles(
        words=tuple(args.compare_words or ()),
        fixations=tuple(args.compare_fixations or ()),
        # B's own samples, drawn only when this run loads them.
        raw_gaze=tuple(args.compare_raw_gaze) if args.compare_raw_gaze else None,
        samples_only=bool(
            args.compare_raw_gaze and not (args.compare_words or args.compare_fixations)
        ),
        # The mappings and derive rules this run read B's tables with.
        schemas=_compare_schemas(args),
        derive=tuple(args.compare_derive or ()),
        screen_size=_compare_screen_size(args),
    )


def _snippet_save_kwargs(args: argparse.Namespace) -> dict[str, Any]:
    """`save_figure`'s keywords this invocation sets.

    Its own defaults are left out, so a plain invocation writes a plain save
    line and only a deliberate `--width` / `--scale` shows up."""
    save_kwargs = {
        name: value for name, value in _save_kwargs(args).items() if value is not None
    }
    if "width_mm" in save_kwargs or "width_in" in save_kwargs:
        save_kwargs.pop("scale", None)  # the print width replaces it
    return save_kwargs


def _snippet_caveats(args: argparse.Namespace) -> list[str]:
    """What the single-figure snippet leaves out of this invocation.

    A `render` input that changes the figure but has no `ViewRequest` field is
    named, never dropped — the same rule `cli_unsupported` applies in the other
    direction. Translating a command into a notebook cell has to be honest
    about the parts of the command that didn't come along."""
    caveats = []
    if args.screens:
        caveats.append(
            "--screens renders the screens named; the snippet rebuilds one "
            "screen. Use api.render_trial_screens(..., screens=[...]) for the set."
        )
    elif args.all_screens:
        caveats.append(
            "--all-screens renders every screen of the parent trial; the "
            "snippet rebuilds one screen. Use api.render_trial_screens(...) for "
            "the whole set."
        )
    if args.all_screens and args.screen_transition != "instant":
        caveats.append(
            f"--screen-transition {args.screen_transition} only affects the "
            "--all-screens / --screens metadata, which the single-figure "
            "snippet omits."
        )
    return caveats


def _snippet_source_with_inputs(args: argparse.Namespace) -> SnippetSource:
    """The snippet's data half: the input flags' source, with the settings
    file and the raw-gaze table this invocation also read."""
    source = _snippet_source_from_args(args)
    if args.settings:
        source = replace(
            source, options={**source.options, "settings_file": args.settings}
        )
    if args.raw_gaze:
        # The raw-gaze table is part of the data half — the snippet's
        # loader reads it beside the corpus, under the same mapping.
        extra = {"raw_gaze": list(args.raw_gaze)}
        schema = _parse_schema_arg(args.raw_gaze_schema, "--raw-gaze-schema")
        if schema is not None:
            extra["raw_gaze_schema"] = schema
        source = replace(source, options={**source.options, **extra})
    return source


def _print_code_blocks(
    flavor: str, code: ReproductionCode, command: str = "render"
) -> None:
    """Print the ``--print-code`` flavor's blocks, and the snippet's caveats."""
    blocks = []
    if flavor in ("python", "both"):
        blocks.append(code.python)
    if flavor in ("cli", "both"):
        cli = code.cli
        if code.cli_unsupported:
            cli += f"\n# No `{command}` flag for: " + ", ".join(code.cli_unsupported)
        blocks.append(cli)
    # stdout, not stderr: this is the requested output, and it has to survive a
    # `> recipe.py` redirect while the progress lines stay on the terminal.
    print("\n\n".join(blocks))
    for note in code.caveats:
        print(f"Note: {note}", file=sys.stderr)


def _parse_xy(
    value: str | None, flag: str = "--stimulus-image-origin"
) -> tuple[Any, ...] | None:
    """Parse an ``X,Y`` origin (--stimulus-image-origin) to two finite floats."""
    if not value:
        return None
    try:
        x, y = (
            parse_field_text("stimulus_image_origin", part) for part in value.split(",")
        )
    except ValueError:
        raise SystemExit(f"{flag} expects X,Y (e.g. 305,44), got {value!r}")
    return (x, y)


def _load_multipleye_render(
    root: str, participant: str | None
) -> tuple[ScanpathData, str | None]:
    """`render --multipleye`: the session set, normalized like the app's.

    ``participant`` is a session id, matched case-insensitively; given one, only
    that session is read. Returns ``(data, participant)`` — the loaded frames
    and the session id as the export spells it.
    """
    from .dataio.datasets import load_multipleye, multipleye_inventory

    sessions, _ = multipleye_inventory(root)
    if not sessions:
        raise FileNotFoundError(
            f"No MultiplEYE sessions under {root}: expected a scanpaths/ or "
            "fixations/ folder holding one folder per session."
        )
    session = None
    if participant is not None:
        want = str(participant).strip().lower()
        session = next((s for s in sessions if s.lower() == want), None)
        if session is None:
            raise ValueError(
                f"No MultiplEYE session {participant!r} under {root} "
                f"(sessions: {', '.join(sessions)})."
            )
    data = load_multipleye(
        root, sessions=[session] if session else None, names="canonical"
    )
    return data, session


def _load_eyelink_render(
    study_dir: str, participant: str | None, trial: str | None = None
) -> tuple[pd.DataFrame, pd.DataFrame, tuple[int, int] | None]:
    """`render --eyelink-study`: one participant's tables from the study
    folder -- the one named, else the study's first (with ``trial``, the first
    that has it) -- normalized like a dataset added to the app.

    A screen only one table has (a question screen with fixations and no word
    boxes) is left out, as `api.add_eyelink_dataset` leaves it out. Returns
    ``(words, fixations, display)``."""
    from . import api
    from .dataio.eyelink import load_eyelink, shared_screens, study_participants

    if participant is None:
        # One reading is drawn, so one participant is loaded: the first, or
        # with -t the first whose fixations have that trial.
        participant = next(iter(study_participants(study_dir, trial=trial)), None)
    data = load_eyelink(
        study_dir, participants=None if participant is None else [participant]
    )
    kept = shared_screens(data.words, data.fixations)
    display = data.display
    del data
    words, fixations = api.load_scanpath_data(
        kept.words, kept.fixations, names="canonical"
    )
    return words, fixations, display


def _save_kwargs(args: argparse.Namespace) -> dict[str, Any]:
    """`api.save_figure`'s size keywords from the render flags; the print
    width and proof width only when one was given."""
    kwargs = {"scale": args.scale, "width": args.width, "height": args.height}
    if args.proof_width_mm is not None:
        kwargs["proof_width_mm"] = args.proof_width_mm
    if args.width_mm is not None:
        kwargs["width_mm"] = args.width_mm
    if args.width_in is not None:
        kwargs["width_in"] = args.width_in
    if args.dpi is not None:
        kwargs["dpi"] = args.dpi
    if args.compact_png:
        kwargs["compact_png"] = True
    if args.frame_cap is not None:
        kwargs["frame_cap"] = args.frame_cap
    return kwargs


def _render_output(
    parser: argparse.ArgumentParser, args: argparse.Namespace, mode: Mode
) -> FigureOutput | None:
    """The file `render -o` writes, once the size flags agree with it; ``None``
    when only listing."""
    if not args.output:
        return None
    try:
        output = figure_output(
            args.output,
            Sizes(**_save_kwargs(args)),
            spell=lambda name: "--" + name.replace("_", "-"),
        )
    except ValueError as exc:
        parser.error(str(exc))
    if isinstance(output, PanelProof) and (
        mode is not Mode.COMPARISON or args.compare_layout == "overlay"
    ):
        parser.error(
            "--proof-width-mm requires a static side-by-side or stacked comparison."
        )
    if isinstance(output, PanelProof) and args.separable_layers:
        parser.error(
            "--proof-width-mm sets both panel dimensions; omit --separable-layers."
        )
    return output


def _parse_screen_list(value: str | None) -> tuple[str, ...] | None:
    """``--screens``' comma-separated ids, or ``None`` when not given."""
    if value is None:
        return None
    screens = tuple(part.strip() for part in value.split(",") if part.strip())
    if not screens:
        raise SystemExit("--screens names no screen; pass e.g. --screens Paragraph.")
    return screens


def _figure_overrides(args: argparse.Namespace) -> dict[str, Any]:
    """The figure options `render`'s flags ask for, in the API's vocabulary.

    Only what a flag on the line sets, so a bare command keeps the builder's
    own defaults. Shared with `open`, so a flag means the same in a link as in
    a rendered file. The stimulus-image file and the comparison are `render`'s
    own and are added there.
    """
    overrides: dict[str, Any] = {}
    _add_layer_overrides(args, overrides)
    _add_saccade_color_overrides(args, overrides)
    _add_filter_overrides(args, overrides)
    # Linear-reading mode.
    if args.illustration:
        from .api import ILLUSTRATION_PRESET

        # An explicit flag wins over the preset, as it does over
        # `plot_scanpath(illustration=True, …)`, so the preset must not
        # overwrite `--no-labels`, `--saccade-arcs` and the rest set above. A
        # layer switch is in `overrides` only when its flag was given.
        overrides = {**ILLUSTRATION_PRESET, **overrides}
    # The rest of the figure options. After `--illustration` on purpose,
    # so an explicit flag wins over the preset — the order `plot_scanpath`'s own
    # `illustration=True` applies them in.
    overrides.update(_field_flag_values(args, replay_only=False))
    if (measure := args.word_hover_measure) is not None:
        # `--word-hover-measure ''` is the real request "no measure on
        # hover", the option's own `None` — the `--highlight-column ''` rule.
        overrides["word_hover_measure"] = measure or None
    if args.crop_margin is not None and args.fit_to_monitor is None:
        # A margin is only drawn around a cropped view.
        overrides["fit_to_monitor"] = False
    return with_current_columns(overrides)


def _add_layer_overrides(args: argparse.Namespace, overrides: dict[str, Any]) -> None:
    """The raw-gaze and grid layers, the hover fields, the palette and the
    heatmap metric, into ``overrides``."""
    if args.show_raw_gaze is not None:
        overrides["show_raw_gaze"] = args.show_raw_gaze
    if args.show_coordinate_grid or args.coordinate_grid_spacing is not None:
        overrides["show_coordinate_grid"] = True
        # The grid switch alone requests automatic spacing, including when
        # overriding a file saved with a manual interval.
        overrides["coordinate_grid_spacing"] = args.coordinate_grid_spacing
    for key in ("word_hover_fields", "fixation_hover_fields", *SELECTION_STATE_KEYS):
        if (fields := getattr(args, key)) is not None:
            overrides[key] = fields
    # The palette rides along as an override; `expand_palette` turns it into
    # colour kwargs and lets any explicit --*-color below win.
    if args.palette:
        overrides["palette"] = args.palette
    if args.heatmap_metric:
        overrides["heatmap_metric"] = args.heatmap_metric


def _add_saccade_color_overrides(
    args: argparse.Namespace, overrides: dict[str, Any]
) -> None:
    """``--saccade-type-color``'s class colors into ``overrides``, selecting By
    type unless the command names a mode."""
    if not args.saccade_type_colors:
        return
    if args.saccade_color_mode is None:
        overrides["saccade_color_mode"] = "By type"
    # Over the palette's class colours when one is named: the explicit dict
    # wins over `--palette` wholesale in `expand_palette`, so starting
    # from the stock set would put back every class the flags left alone —
    # and a printed recipe restates only the classes the palette got wrong.
    class_colors = dict(
        palette_settings(args.palette)["saccade_type_colors"]
        if args.palette
        else SACCADE_CLASS_COLORS
    )
    for pair in args.saccade_type_colors:
        cls_name, _, color = pair.partition("=")
        cls_name = cls_name.strip()
        if not color or cls_name not in SACCADE_CLASS_EDITABLE:
            raise SystemExit(
                f"--saccade-type-color expects CLASS=COLOR with CLASS one of "
                f"{', '.join(SACCADE_CLASS_EDITABLE)}; got {pair!r}."
            )
        class_colors[cls_name] = color.strip()
    overrides["saccade_type_colors"] = class_colors


def _add_filter_overrides(args: argparse.Namespace, overrides: dict[str, Any]) -> None:
    """The highlighted words, the fixation flags, the legend layout and the
    saccade classes into ``overrides``."""
    # `--highlight-column ''` is a real request (mark nothing) and must survive
    # the truthiness test the other options use, so it is compared against None.
    if args.highlight_column is not None:
        overrides["highlight_column"] = args.highlight_column or None
    if args.highlight_tags is not None:
        overrides["highlight_tags"] = args.highlight_tags
    if args.fixation_flags:
        overrides["fixation_flags"] = _parse_fixation_flags(args.fixation_flags)
    if args.legend_layout:
        overrides["legend_layout"] = _parse_legend_layout(args.legend_layout)
    # The reading-class filter. Independent of the colour mode above —
    # "only the regressions, in one colour" is as valid as "all of them, coloured
    # by type" — so it is its own flag rather than a mode.
    if args.saccade_types:
        overrides["saccade_types"] = _parse_saccade_types_arg(
            args.saccade_types, "--saccade-types"
        )


def _saved_render_args(
    parser: argparse.ArgumentParser, argv: list[str]
) -> tuple[argparse.Namespace, SavedView | None]:
    """``argv`` parsed over the ``--settings`` file's view, and that view;
    ``None`` without one. A flag on the line wins over the file."""
    from .figures.code_snippet import kept_columns
    from .figures.saved_view import read_view

    args = parser.parse_args(argv)
    if args.settings is None:
        return args, None
    try:
        view = read_view(args.settings, animate=args.animate)
    except (OSError, TypeError, ValueError) as exc:
        parser.error(f"--settings: {exc}")
    parser.set_defaults(**_saved_view_defaults(parser, args, view))
    args = parser.parse_args(argv)
    if args.illustration_label is None:
        args.illustration_label = view.illustration_label
    else:
        view = replace(
            view,
            settings={
                k: v for k, v in view.settings.items() if k != "illustration_reasons"
            },
        )
    if (
        view.requested_comparison
        and not view.mode.compares
        and _comparison_ids(args) is None
    ):
        # A hidden or empty B leaves an A-only replay. B's, C's or D's input
        # can still accompany the saved settings, as it did in the app.
        _drop_compared_datasets(args)
    args.keep_columns = list(
        dict.fromkeys([*(args.keep_columns or ()), *kept_columns(view.settings)])
    )
    return args, view


def _saved_view_defaults(
    parser: argparse.ArgumentParser, args: argparse.Namespace, view: SavedView
) -> dict[str, object]:
    """The flag defaults a saved view sets: its reading, its figure's text and
    replay, its windows and its comparison."""
    defaults: dict[str, object] = dict(
        participant=view.participant or None,
        trial=view.trial or None,
        screen=None if args.screens or args.all_screens else view.screen,
        animate=view.mode.animates,
        font_size=view.base_font_size,
        font_family=view.font_family or None,
        illustration_label=None,
        playback_speed=view.playback_speed,
        autoplay=view.autoplay,
        drift_correction=view.drift_correction,
        drift_connectors=view.drift_connectors,
    )
    defaults.update(_saved_sample_defaults(args, view))
    for name, window in (
        ("fixation_index_range", view.fixation_index_range),
        ("compare_fixation_index_range", view.fixation_index_range_b),
    ):
        if window:
            defaults[name] = "all" if window == "all" else f"{window[0]}:{window[1]}"
    if other := view.compare:
        defaults.update(_saved_compare_defaults(parser, args, view, other))
    return defaults


def _saved_compare_defaults(
    parser: argparse.ArgumentParser,
    args: argparse.Namespace,
    view: SavedView,
    other: Comparison,
) -> dict[str, object]:
    """The flag defaults ``view``'s comparison ``other`` sets: B's reading, the
    layout, the labels, C and D, and B's screen and dataset."""
    defaults: dict[str, object] = dict(
        compare_participant=other.b.participant,
        compare_trial=other.b.trial,
        compare_screen=other.b.screen,
        compare_layout=cli_choice(other.layout),
        compare_stimulus=other.compare_stimulus,
    )
    if other.labels and view.mode is Mode.COMPARISON:
        defaults.update(label_a=other.labels[0], label_b=other.labels[1])
    defaults["saved_extras"] = other.extras
    if other.b.canvas and (
        args.compare_participant or other.b.participant,
        args.compare_trial or other.b.trial,
        args.compare_screen or other.b.screen,
    ) == (other.b.participant, other.b.trial, other.b.screen):
        defaults["compare_canvas"] = f"{other.b.canvas[0]}x{other.b.canvas[1]}"
    if other.b.dataset:
        if not (
            args.compare_words
            or args.compare_fixations
            or (view.mode.animates and args.compare_raw_gaze)
        ):
            parser.error(
                f"--settings: supply the tables for scanpath B's dataset {other.b.dataset!r}."
            )
        defaults["compare_dataset_name"] = other.b.dataset
    return defaults


def _drop_compared_datasets(args: argparse.Namespace) -> None:
    """Forget the tables given for B, C and D, which an A-only run draws
    none of."""
    for option in _EXTRA_DATASET_OPTIONS:
        for suffix in ("", "_c", "_d"):
            setattr(args, f"{option}{suffix}", None)


def _saved_sample_defaults(
    args: argparse.Namespace, view: SavedView
) -> dict[str, bool]:
    """The ``--sample`` a settings file saved on the sample data implies, when
    no other input is given, and its raw gaze when the saved view draws it."""
    given = (
        args.words,
        args.fixations,
        args.raw_gaze,
        args.authoring,
        *_corpus_folders(args),
        args.multipleye,
        args.eyelink_study,
        args.sample,
    )
    defaults: dict[str, bool] = {}
    if view.sample and not any(given):
        defaults["sample"] = True
    if (
        (args.sample or defaults.get("sample"))
        and view.settings.get("show_raw_gaze")
        and not args.raw_gaze
        and args.show_raw_gaze is not False
    ):
        defaults["sample_raw_gaze"] = True
    return defaults


#: What a ``render`` input loads: words, fixations, the loader's map of the
#: dataset's own column names, and the screen the source fixes, if any.
_RenderTables = tuple[
    pd.DataFrame, pd.DataFrame, dict[str, Any], tuple[int, int] | None
]


def _render_sample(_args: argparse.Namespace) -> _RenderTables:
    from . import api

    try:
        # The first use downloads the sample data, reporting on stderr.
        data = api.load_sample_data(names="canonical")
    except OSError as exc:
        raise SystemExit(str(exc)) from None
    words, fixations = data
    return words, fixations, dict(data.column_names), source_canvas(SOURCE_DEMO)


def _render_authoring(args: argparse.Namespace) -> _RenderTables:
    from . import api

    try:
        words, fixations = api.load_authored_scanpath(args.authoring)
    except FileNotFoundError:
        raise SystemExit(f"--authoring: file not found: {args.authoring}") from None
    except (ValueError, OSError) as exc:
        raise SystemExit(str(exc)) from exc
    return words, fixations, {}, api._recorded_screen(words, fixations)


def _named_readings(args: argparse.Namespace) -> NamedReadings:
    """The readings the run draws from its main input: A's, and the compared
    ones (B, C, D) that have no tables of their own. Participants are left out
    without ``-p``, and trials without ``-t``: A's could then be any."""
    own_b = args.compare_words or args.compare_fixations or args.compare_raw_gaze
    others = [args.compare_ids] if args.compare_ids and not own_b else []
    others += [reading.ids for reading in args.compare_extras if not reading.dataset]

    def named(first: str | None, rest: Iterable[str]) -> tuple[str, ...]:
        return tuple(dict.fromkeys(map(str, (first, *rest)))) if first else ()

    return NamedReadings(
        participants=named(args.participant, (pid for pid, _ in others)),
        trials=named(args.trial, (trial for _, trial in others)),
    )


def _render_corpus(args: argparse.Namespace, *, corpus: PublicCorpus) -> _RenderTables:
    options = _corpus_flags(args, corpus)
    if corpus.downloads(options):
        options["download"] = True
    narrowed = corpus.narrow(_named_readings(args)) if corpus.narrow else {}
    try:
        data = corpus.load(
            getattr(args, corpus.key),
            **{**narrowed, **options},
            names="canonical",
        )
    except (ValueError, FileNotFoundError, OSError) as exc:
        raise SystemExit(str(exc)) from exc
    words, fixations = data
    return words, fixations, dict(data.column_names), corpus.screen


def _render_multipleye(args: argparse.Namespace) -> _RenderTables:
    try:
        data, args.participant = _load_multipleye_render(
            args.multipleye, args.participant
        )
    except (ValueError, FileNotFoundError, OSError) as exc:
        raise SystemExit(str(exc))
    words, fixations = data
    # Each fixation carries the session set's monitor (`canvas_width`), so
    # the screen is read off the data.
    return (
        words,
        fixations,
        dict(data.column_names),
        source_canvas(SOURCE_MULTIPLEYE),
    )


def _render_eyelink(args: argparse.Namespace) -> _RenderTables:
    from . import api

    try:
        words, fixations, display = _load_eyelink_render(
            args.eyelink_study, args.participant, args.trial
        )
    except (ValueError, ImportError, FileNotFoundError, OSError) as exc:
        raise SystemExit(str(exc))
    return words, fixations, {}, display or api._recorded_screen(words, fixations)


def _render_own_tables(
    args: argparse.Namespace,
    word_schema: dict[str, Any] | None,
    fixation_schema: dict[str, Any] | None,
) -> _RenderTables:
    from . import api

    manifest = _trial_screens_manifest(args.trial_screens_manifest)
    # Guarded like every other input source: otherwise a missing file or an
    # unrecognised column ends the run in a traceback whose hint names a
    # `word_schema=` argument the command line cannot pass.
    if not (args.words or args.fixations):
        # Raw gaze alone. The two frames are the empty canonical
        # ones `load_scanpath_data` returns for a table it is not given;
        # `render` loads the samples with every other raw-gaze input.
        from .dataio.data import empty_fixations_frame, empty_words_frame

        return empty_words_frame(), empty_fixations_frame(), {}, None
    try:
        data = api.load_scanpath_data(
            args.words,
            args.fixations,
            word_schema=word_schema,
            fixation_schema=fixation_schema,
            image_root=args.image_root,
            image_pattern=args.image_pattern,
            trial_screens_manifest=manifest,
            keep_columns=args.keep_columns,
            derive=args.derive,
            screen_size=_screen_size(args),
            merge_character_boxes=args.merge_character_boxes,
            setup_file=args.setup_file,
            **_file_format_options(args),
            names="canonical",
        )
    except (ValueError, OSError) as exc:
        raise SystemExit(_load_error_message(exc)) from exc
    words, fixations = data
    return words, fixations, dict(data.column_names), None


#: ``render``'s built-in sources, in the order their flags are checked; the
#: first one set wins, else the user's own tables.
_RENDER_SOURCES = (
    ("sample", _render_sample),
    ("authoring", _render_authoring),
    *(
        (corpus.key, functools.partial(_render_corpus, corpus=corpus))
        for corpus in CORPORA
    ),
    ("multipleye", _render_multipleye),
    ("eyelink_study", _render_eyelink),
)


def _load_render_tables(
    run: _RenderRun,
    word_schema: dict[str, Any] | None,
    fixation_schema: dict[str, Any] | None,
) -> _RenderTables:
    """``render``'s words and fixations from whichever input it was given.

    `render` works in the internal names, which the metadata joins, the trial
    checks and every option below are written against, and keeps each
    loader's map of the dataset's own names (`ScanpathData.column_names`) for
    what it prints, writes and draws. Each fixed-screen source's monitor is
    `code_snippet.source_canvas`, the table `api.figure_code` reads too, so
    both flavours of a recipe agree. Every loader failure ends the run with a
    message, never a traceback.
    """
    for flag, load in _RENDER_SOURCES:
        if getattr(run.args, flag):
            run.screen_provenance = source_screen_provenance(flag, run.canvas)
            return load(run.args)
    return _render_own_tables(run.args, word_schema, fixation_schema)


@dataclass(kw_only=True)
class _RenderRun:
    """One `render` invocation as it goes: its parsed command line, then the
    tables it loaded and the reading it draws.

    Each step of `render` reads what the steps before it settled and fills in
    its own part, in the order `render` runs them."""

    parser: argparse.ArgumentParser
    argv: list[str]
    args: argparse.Namespace
    #: The ``--settings`` file's view; once the reading is known, resolved to it.
    saved_view: SavedView | None
    mode: Mode
    output: FigureOutput | None
    #: ``--screens``' ids, or ``None``.
    chosen_screens: tuple[str, ...] | None = None
    #: The screen the figure is drawn on: ``--canvas``, else the source's, else
    #: the saved view's.
    canvas: tuple[Any, ...] | None = None
    screen_provenance: Provenance = Provenance.MEASURED
    words: pd.DataFrame = field(default_factory=pd.DataFrame)
    fixations: pd.DataFrame = field(default_factory=pd.DataFrame)
    raw_gaze: pd.DataFrame | None = None
    #: The loader's map of the dataset's own column names.
    column_names: dict[str, Any] = field(default_factory=dict)
    participant: str = ""
    trial: str = ""
    #: The saved view's preprocessing report for the reading, if any.
    report: Any = None


def render(argv: list[str]) -> None:
    """``scanpath-studio render``: draw one reading to a file, or list the
    trials or screens of the input."""
    run = _parse_render(argv)
    word_schema, fixation_schema, raw_gaze_schema = _check_render_flags(run)
    _load_render_input(run, word_schema, fixation_schema, raw_gaze_schema)
    if _list_render_input(run):
        return
    _resolve_render_reading(run)
    _apply_saved_view(run)
    overrides = _render_overrides(run)
    common = _common_render_options(run)
    if run.args.print_code:
        _print_reproduction_code(
            run.args,
            run.mode,
            overrides,
            canvas=run.canvas,
            screen_provenance=run.screen_provenance,
            participant=run.participant,
            trial=run.trial,
            raw_gaze=run.raw_gaze is not None,
        )
    _draw_and_write(run, overrides, common)


def _parse_render(argv: list[str]) -> _RenderRun:
    """``argv`` parsed (over a ``--settings`` file's view), with the mode and
    the output it asks for."""
    parser = _render_parser()
    args, saved_view = _saved_render_args(parser, argv)
    args.sample_raw_gaze = _use_sample_gaze(args)
    args.compare_ids = _comparison_ids(args)
    args.compare_extras = _comparison_extras(args)
    mode = Mode.from_flags(animate=args.animate, compare=args.compare_ids is not None)
    # Reject an output the flags can't size before loading the dataset.
    output = _render_output(parser, args, mode)
    return _RenderRun(
        parser=parser,
        argv=argv,
        args=args,
        saved_view=saved_view,
        mode=mode,
        output=output,
    )


def _check_render_flags(
    run: _RenderRun,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, dict[str, Any] | None]:
    """Validate everything derivable from argv before the (possibly
    minutes-long on full corpora) data load.

    Returns the words, fixations and raw-gaze column mappings, and settles the
    run's ``--screens`` and ``--canvas``."""
    args = run.args
    _check_render_input_choice(args)
    word_schema = _parse_schema_arg(args.word_schema, "--word-schema")
    fixation_schema = _parse_schema_arg(args.fixation_schema, "--fixation-schema")
    # Raw gaze is a third table, from a file or, for the sample data, its own
    # one. Checked before the load, like the two schemas above.
    _check_bundled_raw_gaze(args)
    _warn_unused_raw_gaze_switch(args, run.saved_view)
    _check_compare_tables(args, run.mode)
    raw_gaze_schema = _parse_schema_arg(args.raw_gaze_schema, "--raw-gaze-schema")
    _check_compare_only_flags(args, run.mode)
    run.chosen_screens = _render_screen_choice(args, run.mode)
    _check_render_labels(run)
    run.canvas = _parse_canvas(args.canvas) or _setup_canvas(args)
    _check_render_drawing(args, run.mode, run.output)
    return word_schema, fixation_schema, raw_gaze_schema


def _corpus_folders(args: argparse.Namespace) -> list[str | None]:
    """What each public corpus' flag was given, in `CORPORA`'s order."""
    return [getattr(args, corpus.key) for corpus in CORPORA]


def _check_render_input_choice(args: argparse.Namespace) -> None:
    """Exactly one input, an output unless only listing, and each mapping and
    manifest beside the table it describes."""
    corpus_inputs = [
        args.sample,
        bool(args.authoring),
        *map(bool, _corpus_folders(args)),
        bool(args.multipleye),
        bool(args.eyelink_study),
    ]
    # Your own tables are words and/or fixations — or raw gaze alone, for a
    # dataset recorded as samples only. Beside any other input, --raw-gaze is
    # a layer drawn over that input.
    own_tables = bool(args.words or args.fixations) or (
        bool(args.raw_gaze) and not any(corpus_inputs)
    )
    if sum([*corpus_inputs, own_tables]) != 1:
        inputs = [
            "--sample",
            "--authoring PATH",
            *(f"--{corpus.key} DIR" for corpus in CORPORA),
            *(["--multipleye DIR"] if multipleye_format_enabled() else []),
            *(["--eyelink-study DIR"] if eyelink_import_enabled() else []),
        ]
        raise SystemExit(
            "Provide exactly one input: your own tables (--words and/or "
            "--fixations; one of them is enough for single-report datasets; "
            f"--raw-gaze alone for raw gaze only), or {', '.join(inputs)}."
        )
    if not (args.list_trials or args.list_screens) and not args.output:
        raise SystemExit("Missing -o/--output (or use --list-trials/--list-screens).")
    if args.trial_screens_manifest and not (args.words or args.fixations):
        raise SystemExit(
            "--trial-screens-manifest requires --words and/or --fixations."
        )
    # A mapping describes one of *your* tables, so it needs that table.
    if args.word_schema is not None and not args.words:
        raise SystemExit("--word-schema maps the --words table; pass --words too.")
    if args.fixation_schema is not None and not args.fixations:
        raise SystemExit(
            "--fixation-schema maps the --fixations table; pass --fixations too."
        )
    flag = _own_file_flag(args)
    if flag and not (args.words or args.fixations or args.raw_gaze):
        raise SystemExit(
            f"{flag} reads your own tables; pass --words, --fixations or "
            "--raw-gaze too."
        )
    if args.merge_character_boxes and not args.words:
        raise SystemExit(
            "--merge-character-boxes merges the boxes of the --words table; "
            "pass --words too."
        )


def _warn_unused_raw_gaze_switch(
    args: argparse.Namespace, saved_view: SavedView | None
) -> None:
    """Say so when ``--no-raw-gaze`` has no raw gaze to hide."""
    if args.show_raw_gaze is False and not (
        _any_raw_gaze(args)
        or args.compare_raw_gaze
        or _extras_raw_gaze(args)
        or saved_view
    ):
        print(
            "Warning: --no-raw-gaze hides the raw-gaze layer, and no --raw-gaze "
            "table was given; ignoring it.",
            file=sys.stderr,
        )


def _check_compare_tables(args: argparse.Namespace, mode: Mode) -> None:
    """Refuse scanpath B's tables without a comparison, and each mapping
    without its table; a malformed mapping is said before anything loads."""
    if args.compare_raw_gaze and not mode.compares:
        raise SystemExit(
            "--compare-raw-gaze is scanpath B's raw gaze; pass "
            "--compare-participant and --compare-trial too."
        )
    second_dataset_flags = [
        flag
        for flag, given in (
            ("--compare-words", args.compare_words),
            ("--compare-fixations", args.compare_fixations),
            *(
                (flag, getattr(args, f"compare_{option}") is not None)
                for option, flag in _COMPARE_SCHEMA_FLAGS.items()
            ),
        )
        if given
    ]
    if second_dataset_flags and not mode.compares:
        raise SystemExit(
            f"{', '.join(second_dataset_flags)} load scanpath B's dataset; pass "
            "--compare-participant and --compare-trial too."
        )
    if args.raw_gaze_schema is not None and not args.raw_gaze:
        raise SystemExit(
            "--raw-gaze-schema maps the --raw-gaze table; pass --raw-gaze too."
        )
    if args.compare_derive and not (
        args.compare_words or args.compare_fixations or args.compare_raw_gaze
    ):
        raise SystemExit(
            "--compare-derive reads the file names of the second dataset's "
            "tables; pass --compare-words / --compare-fixations / "
            "--compare-raw-gaze too."
        )
    for option, table, table_flag in (
        ("word_schema", args.compare_words, "--compare-words"),
        ("fixation_schema", args.compare_fixations, "--compare-fixations"),
        ("raw_gaze_schema", args.compare_raw_gaze, "--compare-raw-gaze"),
    ):
        if getattr(args, f"compare_{option}") is not None and not table:
            raise SystemExit(
                f"{_COMPARE_SCHEMA_FLAGS[option]} maps the {table_flag} table; "
                f"pass {table_flag} too."
            )
    _compare_schemas(args)  # a malformed mapping is said before anything loads


def _check_compare_only_flags(args: argparse.Namespace, mode: Mode) -> None:
    """Refuse the flags that describe the second scanpath of a comparison when
    there is none: on their own there is nothing for them to style —
    refused, like a lone --label-a."""
    compare_only = [
        flag
        for flag, given in (
            ("--compare-legend", args.show_legend is not None),
            ("--style-a", args.style_a),
            ("--style-b", args.style_b),
            ("--stimulus-image-b", args.stimulus_image_b),
            ("--stimulus-image-size-b", args.stimulus_image_size_b),
            ("--stimulus-image-origin-b", args.stimulus_image_origin_b),
            ("--compare-fixation-flag", args.compare_fixation_flags),
            ("--compare-saccade-types", args.compare_saccade_types),
            ("--compare-fixation-index-range", args.compare_fixation_index_range),
            ("--compare-screen", args.compare_screen),
        )
        if given
    ]
    if compare_only and not mode.compares:
        raise SystemExit(
            f"{', '.join(compare_only)} style a comparison of two scanpaths; "
            "pass --compare-participant and --compare-trial too."
        )


def _render_screen_choice(
    args: argparse.Namespace, mode: Mode
) -> tuple[str, ...] | None:
    """``--screens``' ids, which turn ``--all-screens`` on; ``None`` without it.

    A comparison is one figure of two readings; --all-screens writes one figure
    per child screen of a multipart trial. There is no defined pairing between
    the two, and without this guard a static comparison would quietly ignore
    --all-screens. --screens is
    --all-screens cut to the screens named."""
    chosen_screens = _parse_screen_list(args.screens)
    if chosen_screens is not None:
        if args.screen is not None:
            raise SystemExit(
                "--screen renders one screen and --screens several; pass one of them."
            )
        args.all_screens = True
    if mode.compares and args.all_screens:
        raise SystemExit(
            "A comparison cannot be combined with --all-screens or --screens: it "
            "is a single figure of two trials. Render one screen at a time with "
            "--screen SCREEN_ID."
        )
    if args.all_screens and (args.selected_fixations or args.selected_words):
        raise SystemExit(
            "--selected-fixations and --selected-words name the items of one "
            "screen. Render that screen with --screen SCREEN_ID instead of "
            "--all-screens or --screens."
        )
    return chosen_screens


def _check_render_labels(run: _RenderRun) -> None:
    """``--label-a`` / ``--label-b`` as a pair, and on a comparison; warns
    about a ``--compare-stimulus`` the layout ignores."""
    args, mode, saved_view = run.args, run.mode, run.saved_view
    # `compare_scanpaths` takes `labels` as a pair or not at all — there is no
    # way to name one side and leave the builder to compose the other — so a
    # lone flag is refused rather than silently dropped.
    if (args.label_a is None) != (args.label_b is None) and not (
        mode is Mode.CO_REPLAY and saved_view and saved_view.replay_labels
    ):
        raise SystemExit(
            "--label-a and --label-b go together: name both scanpaths, or neither."
        )
    _warn_ignored_compare_stimulus(args, mode)
    if args.label_a is not None and not mode.compares:
        raise SystemExit(
            "--label-a/--label-b label the two scanpaths of a comparison or of "
            "an --animate co-animation; both need --compare-participant and "
            "--compare-trial."
        )


def _warn_ignored_compare_stimulus(args: argparse.Namespace, mode: Mode) -> None:
    """Say so when ``--compare-stimulus`` picks word boxes the layout won't draw.

    Each panel of a split layout draws its own reading's stimulus, and a
    reading chart draws none, so there is no shared set of word boxes to pick
    from — the builder ignores the choice there. Say so, rather than quietly
    drawing both."""
    reading_chart = (args.x_field or "x", args.y_field or "y") != ("x", "y")
    if (
        mode.compares
        and not mode.animates
        and (args.compare_layout != "overlay" or reading_chart)
        and args.compare_stimulus != "both"
    ):
        print(
            f"Warning: --compare-stimulus {args.compare_stimulus} only applies to "
            + (
                "a screen overlay; a --x-field/--y-field chart draws no word boxes. "
                if reading_chart
                else f"--compare-layout overlay; each {args.compare_layout} panel "
                "draws its own trial's stimulus. "
            )
            + "Ignoring it.",
            file=sys.stderr,
        )


def _check_render_drawing(
    args: argparse.Namespace, mode: Mode, output: FigureOutput | None
) -> None:
    """Refuse a grid, crop or replay the flags can't draw, and warn about
    drift connectors with nothing to connect."""
    if args.coordinate_grid_spacing is not None and args.coordinate_grid_spacing <= 0:
        raise SystemExit("--coordinate-grid-spacing must be a positive number.")
    if args.crop_margin is not None and args.crop_margin < 0:
        raise SystemExit("--crop-margin must be zero or more pixels.")
    if mode.animates and not (
        output is None or isinstance(output, Interactive | Video | Publication)
    ):
        raise SystemExit(
            "--animate writes an interactive .html page, a .gif or .mp4, or a "
            ".publication.json / .publication.html project."
        )
    if isinstance(output, Video) and not mode.animates:
        raise SystemExit("A .gif or .mp4 is a replay: add --animate.")
    if (
        mode.animates
        and args.show_fixations is False
        and args.show_saccades is False
        and not (args.gaze_spotlight or args.highlight_current_word)
        and not (
            args.show_raw_gaze is not False
            and (_any_raw_gaze(args) or args.compare_raw_gaze)
        )
    ):
        raise SystemExit(
            "--animate with --no-fixations and --no-saccades leaves nothing to "
            "replay: the replay draws the fixations and the saccades between "
            "them. Supply timestamped raw gaze, drop one of the two flags, or drop "
            "--animate for a static figure."
        )
    # The connectors draw *between* the original and corrected y, so on
    # their own there is nothing to connect. Warn rather than fail — the render
    # is still valid, just uncorrected.
    if args.drift_connectors and not args.drift_correction:
        print(
            "Warning: --drift-connectors has no effect without "
            "--drift-correction ALGORITHM; ignoring it.",
            file=sys.stderr,
        )


def _load_render_input(
    run: _RenderRun,
    word_schema: dict[str, Any] | None,
    fixation_schema: dict[str, Any] | None,
    raw_gaze_schema: dict[str, Any] | None,
) -> None:
    """Load the input's tables into ``run``, with the stimulus pages
    ``--image-root`` matches and the raw gaze."""
    from . import api

    args = run.args
    words, fixations, column_names, source_screen = _load_render_tables(
        run, word_schema, fixation_schema
    )
    run.canvas = run.canvas or source_screen

    if args.image_root and not (args.words or args.fixations):
        # --sample and the corpora take the folder the way a script
        # does, through `attach_stimulus_images` (frames stay canonical here).
        try:
            words, fixations = api.attach_stimulus_images(
                words, fixations, args.image_root, args.image_pattern
            )
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc

    # Raw gaze is a third table. Loaded before the metadata joins and
    # --list-trials, so a raw-gaze-only input joins and lists its own trials.
    raw_gaze = None
    if _any_raw_gaze(args):
        raw_gaze = _load_raw_gaze_input(args, raw_gaze_schema)
        # Its own names kept beside it, the frame itself canonical.
        if (found := _cn.frame_names(raw_gaze)) is not None:
            column_names[found[0]] = found[1]
        raw_gaze = _cn.to_canonical_frame(raw_gaze)
    if eye := _chosen_eye(args, fixations, raw_gaze):
        fixations = _of_eye(fixations, eye)
        raw_gaze = None if raw_gaze is None else _of_eye(raw_gaze, eye)
    if args.annotations:
        try:
            words, fixations = api.add_annotations(words, fixations, args.annotations)
        except (OSError, ValueError) as exc:
            raise SystemExit(f"--annotations: {exc}") from exc
    run.words, run.fixations, run.raw_gaze = words, fixations, raw_gaze
    run.column_names = column_names


def _list_render_input(run: _RenderRun) -> bool:
    """Report the metadata joins, and print ``--list-trials`` /
    ``--list-screens``; whether that was all the command asked for."""
    args = run.args
    if (
        args.list_trials
        or args.participant_metadata
        or args.trial_metadata
        or args.text_metadata
        or args.trial_metadata_reader_column
    ):
        _report_render_metadata(
            args, run.words, run.fixations, run.raw_gaze, run.column_names
        )
    if args.list_trials:
        return True
    if args.list_screens:
        _print_render_parts(run)
        return True
    return False


def _print_render_parts(run: _RenderRun) -> None:
    """``--list-screens``: each multipart trial's screens, in order."""
    from . import api
    from .dataio import caller_frames

    args = run.args
    parts = api.list_screens(
        run.words, run.fixations, args.participant, args.trial, raw_gaze=run.raw_gaze
    )
    if parts.empty:
        if args.participant is not None or args.trial is not None:
            combos = api.list_trials(run.words, run.fixations, raw_gaze=run.raw_gaze)
            try:
                caller_frames.matching_trials(
                    _cn.to_canonical_frame(combos), args.participant, args.trial
                )
            except ValueError as exc:
                raise SystemExit(
                    f"{exc} Use --list-trials to see the available readings."
                ) from None
        print("No multipart screens (the selected data is single-screen).")
    else:
        print(_listed(parts, run.column_names).to_string(index=False))


def _resolve_render_reading(run: _RenderRun) -> None:
    """The participant and trial to draw, into ``run``, and say which."""
    from .dataio import caller_frames

    args, fixations = run.args, run.fixations
    try:
        # A given -p/-t must match exactly (mistyped ids are errors, never
        # silently swapped for another trial); only genuinely unspecified
        # parts default to the first available combo, like the app. A trial
        # only the raw gaze has is one of them.
        participant, trial = caller_frames.resolve_trial(
            run.words,
            fixations,
            args.participant,
            args.trial,
            default_first=True,
            raw_gaze=run.raw_gaze,
        )
    except ValueError as exc:
        raise SystemExit(str(exc))
    trial_fixations_missing = run.raw_gaze is not None and (
        fixations.empty
        or not (
            (fixations["participant_id"].astype(str) == str(participant))
            & (fixations["trial_id"].astype(str) == str(trial))
        ).any()
    )
    if trial_fixations_missing and run.mode is Mode.COMPARISON:
        raise SystemExit(
            "--compare-participant and --compare-trial draw fixations, and this trial "
            "has only raw gaze samples, which Scanpath Studio does not turn into fixations. "
            "Use --animate to replay the samples."
        )
    against = (
        f", compared with participant={args.compare_ids[0]!r} trial={args.compare_ids[1]!r}"
        if args.compare_ids
        else ""
    )
    for reading in args.compare_extras:
        against += f" and participant={reading.participant!r} trial={reading.trial!r}"
    print(
        f"Rendering participant={participant} trial={trial}{against}",
        file=sys.stderr,
    )
    run.participant, run.trial = participant, trial


def _apply_saved_view(run: _RenderRun) -> None:
    """Resolve the ``--settings`` view to the reading drawn: its fixations
    prepared as the app prepares them, its report, canvas, title and caption."""
    saved_view = run.saved_view
    if saved_view is None:
        return
    from .analysis.preprocessing import report_row

    args = run.args
    saved_view = replace(
        saved_view, participant=run.participant, trial=run.trial, screen=args.screen
    )
    try:
        run.fixations, reports = saved_view.prepare_fixations(run.words, run.fixations)
        if not args.all_screens:
            saved_view = saved_view.resolve(run.words, run.fixations, run.raw_gaze)
            if args.canvas is None and saved_view.canvas:
                run.canvas = saved_view.canvas
                run.screen_provenance = Provenance.MEASURED
    except (ValueError, TypeError, KeyError) as exc:
        run.parser.error(f"--settings: {exc}")
    run.saved_view = saved_view
    run.report = report_row(reports, run.participant, run.trial)
    if args.title is None:
        args.title = saved_view.title
    if args.caption is None:
        args.caption = saved_view.caption


def _render_overrides(run: _RenderRun) -> dict[str, Any]:
    """The figure options to draw with: the flags' (over the saved view's),
    the stimulus images and the comparison's styles and filters."""
    from . import api

    args, mode, saved_view = run.args, run.mode, run.saved_view
    explicit = _figure_overrides(args)
    overrides = saved_view.figure_options(explicit, mode) if saved_view else explicit
    if (
        args.illustration
        and args.show_raw_gaze is None
        and not mode.animates
        and not api.illustration_shows_raw_gaze(run.fixations)
    ):
        overrides["show_raw_gaze"] = False
    if args.stimulus_image:
        overrides.update(_stimulus_image_overrides(args, run.canvas))
    if args.image_root and not (args.show_stimulus_image or args.stimulus_image):
        # The folder only fills `image_path`; drawing it is its own flag,
        # as in the API, so a printed command names both.
        print(
            "Note: --image-root matches each trial's stimulus page; add "
            "--show-stimulus-image to draw it.",
            file=sys.stderr,
        )
    if mode.compares:
        _add_comparison_overrides(run, overrides)
    return overrides


def _stimulus_image_overrides(
    args: argparse.Namespace, canvas: tuple[Any, ...] | None
) -> dict[str, Any]:
    """``--stimulus-image`` as the background-image options.

    Image stimulus background. make_scanpath_figure only draws the image when
    a size is known, so default to the PNG's own pixel size, then the canvas."""
    from .figures.plots import png_pixel_size

    _require_image(args.stimulus_image, "--stimulus-image")
    overrides: dict[str, Any] = {"stimulus_image": args.stimulus_image}
    overrides["stimulus_image_size"] = (
        _parse_canvas(args.stimulus_image_size, "--stimulus-image-size")
        or png_pixel_size(args.stimulus_image)
        or canvas
    )
    overrides["stimulus_image_origin"] = _parse_xy(args.stimulus_image_origin) or (
        0.0,
        0.0,
    )
    return overrides


def _add_comparison_overrides(run: _RenderRun, overrides: dict[str, Any]) -> None:
    """The comparison's legend, the ``--style-a`` / ``--style-b`` styles, B's
    own filters and B's stimulus image, into ``overrides``."""
    args = run.args
    if args.show_legend is not None:
        overrides["show_legend"] = args.show_legend
    for side in ("a", "b"):
        style = _parse_style_spec(getattr(args, f"style_{side}"), f"--style-{side}")
        if style:
            overrides[f"style_{side}"] = {
                **overrides.get(f"style_{side}", {}),
                **style,
            }
    _add_b_filter_overrides(args, run.mode, overrides)
    if args.stimulus_image_b:
        overrides.update(_stimulus_image_b_overrides(args, run.canvas))


def _add_b_filter_overrides(
    args: argparse.Namespace, mode: Mode, overrides: dict[str, Any]
) -> None:
    """B's own filters. A comparison reads them off B's style; the
    co-animation takes B's flags as a setting and draws every class."""
    b_flags = (
        _parse_fixation_flags(args.compare_fixation_flags)
        if args.compare_fixation_flags
        else None
    )
    b_classes = (
        _parse_saccade_types_arg(args.compare_saccade_types, "--compare-saccade-types")
        if args.compare_saccade_types
        else None
    )
    if mode.animates:
        if b_classes is not None:
            raise SystemExit(
                "--compare-saccade-types filters a comparison figure; the "
                "--animate co-animation has no saccade-class filter."
            )
        if b_flags is not None:
            overrides["fixation_flags_b"] = b_flags
    elif b_flags is not None or b_classes is not None:
        style_b = dict(overrides.get("style_b") or {})
        if b_flags is not None:
            style_b["fixation_flags"] = b_flags
        if b_classes is not None:
            style_b["saccade_types"] = b_classes
        overrides["style_b"] = style_b


def _stimulus_image_b_overrides(
    args: argparse.Namespace, canvas: tuple[Any, ...] | None
) -> dict[str, Any]:
    """``--stimulus-image-b`` as B's background-image options, sized like
    ``--stimulus-image`` (then by ``--compare-canvas``)."""
    from .figures.plots import png_pixel_size

    _require_image(args.stimulus_image_b, "--stimulus-image-b")
    overrides: dict[str, Any] = {"stimulus_image_b": args.stimulus_image_b}
    overrides["stimulus_image_size_b"] = (
        _parse_canvas(args.stimulus_image_size_b, "--stimulus-image-size-b")
        or png_pixel_size(args.stimulus_image_b)
        or _parse_canvas(args.compare_canvas, "--compare-canvas")
        or canvas
    )
    overrides["stimulus_image_origin_b"] = _parse_xy(
        args.stimulus_image_origin_b, "--stimulus-image-origin-b"
    ) or (0.0, 0.0)
    return overrides


def _common_render_options(run: _RenderRun) -> dict[str, Any]:
    """The options every builder takes: the canvas, the fonts, the title and
    caption, and the dataset's own column names."""
    args, saved_view = run.args, run.saved_view
    common: dict[str, Any] = dict(
        canvas_size=run.canvas,
        base_font_size=args.font_size,
        font_family=args.font_family,
        title=args.title or "",
        caption=args.caption or "",
        # The figure's text and the column flags in the dataset's own
        # names — the frames themselves stay canonical.
        column_names=run.column_names or None,
    )
    if (
        run.mode.compares
        and saved_view
        and saved_view.editor_canvas
        and not (args.compare_words or args.compare_fixations or args.compare_raw_gaze)
    ):
        common["canvas_size"] = saved_view.editor_canvas
    return common


def _draw_and_write(
    run: _RenderRun, overrides: dict[str, Any], common: dict[str, Any]
) -> None:
    """Build the figure (or one per screen) and write it, with its layers
    when asked."""
    from . import api

    args = run.args
    try:
        fig, figures = _build_render_figure(run, overrides, common)
        if run.report is not None:
            from .analysis.preprocessing import annotate_report

            for target_figure in figures.values() if figures is not None else (fig,):
                annotate_report(target_figure, run.report)
        if figures is not None:
            _write_screen_figures(run, figures)
            return
        out = api.save_figure(fig, args.output, **_save_kwargs(args))
        # Also drop a per-layer breakdown next to the output.
        layer_paths = _write_separable_layers(run, fig)
    except (TypeError, KeyError) as exc:
        if run.saved_view is not None:
            run.parser.error(f"--settings: {exc}")
        raise
    except (ValueError, RuntimeError, OSError) as exc:
        raise SystemExit(str(exc))
    print(f"Wrote {out}", file=sys.stderr)
    if layer_paths:
        print(
            f"Wrote {len(layer_paths)} layer files to {os.path.splitext(args.output)[0]}"
            "_layers/",
            file=sys.stderr,
        )


def _build_render_figure(
    run: _RenderRun, overrides: dict[str, Any], common: dict[str, Any]
) -> tuple[go.Figure, dict[str, go.Figure] | None]:
    """The figure the mode builds, and every screen's figure with
    ``--all-screens`` (``None`` without)."""
    if run.mode.animates:
        return _render_replay(run, overrides, common)
    if run.mode.compares:
        # Compare owns the whole figure, so it is a peer of the
        # animate/static branches rather than an option on one of them: the
        # comparison builder takes neither `--animate`'s playback settings
        # nor the static path's per-layer extras.
        return _render_comparison(run, overrides, common), None
    return _render_static(run, overrides, common)


def _render_screens(run: _RenderRun, options: dict[str, Any]) -> dict[str, go.Figure]:
    """Every screen of the reading's trial (or ``--screens``'), drawn with
    ``options``, each under the saved view when there is one."""
    from . import api

    def screen_options(screen: str | None) -> dict[str, Any]:
        return _saved_screen_options(run, screen)

    return api._render_trial_screens(
        run.words,
        run.fixations,
        run.participant,
        run.trial,
        animate=run.mode.animates,
        transition_mode=run.args.screen_transition,
        screens=run.chosen_screens,
        options=options,
        screen_options=screen_options if run.saved_view is not None else None,
    )


def _saved_screen_options(run: _RenderRun, screen: str | None) -> dict[str, Any]:
    """What the saved view, resolved to ``screen``, changes in the options:
    its stimulus image, canvas, title and caption, where no flag set them."""
    args, saved_view = run.args, run.saved_view
    assert saved_view is not None
    resolved = replace(saved_view, screen=screen).resolve(
        run.words, run.fixations, run.raw_gaze
    )
    changes = {
        key: value
        for key, value in resolved.settings.items()
        if key.startswith("stimulus_image")
        and key not in saved_view.settings
        and not args.stimulus_image
    }
    changes.update(
        {
            name: None
            for name in SELECTION_STATE_KEYS
            if name in saved_view.settings
            and name not in resolved.settings
            and getattr(args, name) is None
        }
    )
    if args.canvas is None and resolved.canvas:
        changes["canvas_size"] = resolved.canvas
    if args.title == saved_view.title:
        changes["title"] = resolved.title
    if args.caption == saved_view.caption:
        changes["caption"] = resolved.caption
    return changes


def _render_replay(
    run: _RenderRun, overrides: dict[str, Any], common: dict[str, Any]
) -> tuple[go.Figure, dict[str, go.Figure] | None]:
    """The ``--animate`` replay, or one per screen with ``--all-screens``."""
    from . import api

    args = run.args
    animation_options = _replay_options(run, overrides, common)
    from .dataio.experimental_setup import IncomparableScreensError
    from .figures.plots import MissingOnsetsError

    try:
        if args.all_screens:
            figures = _render_screens(run, animation_options)
            return next(iter(figures.values())), figures
        fig = api.animate_scanpath(
            run.words,
            run.fixations,
            run.participant,
            run.trial,
            screen=args.screen,
            **animation_options,
        )
    except IncomparableScreensError as exc:
        # The API's way out is Python. Dropping --animate alone lands
        # on the default overlay, refused on the same terms — so
        # this names the layout flag too.
        raise SystemExit(
            f"{exc.reason} An animated comparison replays both "
            "scanpaths on one clock in one coordinate space, so it "
            "needs one screen too. Drop --animate and pass "
            "--compare-layout side-by-side (or stacked) to compare "
            "them in separate panels." + _inferred_screen_hint(args, run.canvas)
        ) from None
    except MissingOnsetsError as exc:
        raise SystemExit(
            f"{exc.reason} Pass --estimate-onsets to replay them at start times "
            "estimated from the durations and the recorded start times, or drop "
            "--animate."
        ) from None
    return fig, None


def _replay_options(
    run: _RenderRun, overrides: dict[str, Any], common: dict[str, Any]
) -> dict[str, Any]:
    """`animate_scanpath`'s keywords: the replay's own settings, the options
    it can draw and, in a co-animation, B's."""
    args = run.args
    anim_kwargs = _replay_kwargs(run, overrides)
    # `--animate` with a comparison is the *dual* co-animation
    # the app renders when both modes are on — both readings on one clock.
    # That is an overlay, so it needs one coordinate space, and it is gated
    # on the same `setups_comparable` predicate the static overlay uses.
    if run.mode.compares:
        _add_co_replay_kwargs(run, anim_kwargs, common)
    animation_options: dict[str, Any] = dict(
        playback_speed=args.playback_speed,
        autoplay=args.autoplay,
        # The fixation-index window replays too — same parameter, same
        # semantics.
        fixation_index_range=_parse_fixation_index_range(args.fixation_index_range),
        illustration_label=args.illustration_label,
        **(anim_kwargs | _animation_only(args)),
        **common,
    )
    if run.saved_view is not None and run.mode.compares:
        for key, label in zip(
            ("label_a", "label_b"), run.saved_view.replay_labels, strict=False
        ):
            animation_options.setdefault(key, label)
    return animation_options


def _replay_kwargs(run: _RenderRun, overrides: dict[str, Any]) -> dict[str, Any]:
    """The overrides the replay can draw, and its raw gaze; warns about the
    ones it can't."""
    args = run.args
    # Which options the replay takes is `figure_options("animation")` —
    # the set `animate_scanpath` validates against and the snippet
    # serializer diffs against — never a hand-kept list here, which
    # would drift from it (dropping flags the builder honours without a
    # word, or refusing them), so an animation snippet copied from the
    # app would draw a different figure. `palette` is not an option but
    # `animate_scanpath` expands it, keeping only the colours the replay
    # can draw.
    replay_keys = figure_options("animation")
    anim_kwargs = {
        key: value
        for key, value in overrides.items()
        if key in replay_keys or key == "palette"
    }
    # A key the replay can't take is only worth a warning when it moves
    # the static figure off its default — `--heatmap`, not the bare run.
    static_defaults = figure_options("static")
    ignored = [
        key
        for key, value in overrides.items()
        if key not in anim_kwargs and value != static_defaults.get(key)
    ]
    # Drift correction is a plot_scanpath-only parameter (the
    # animation builder has no line-snapping path), so name it here too.
    if args.drift_correction:
        ignored.append("drift_correction")
    if args.drift_connectors:
        ignored.append("drift_connectors")
    if run.raw_gaze is not None:
        anim_kwargs["raw_gaze"] = run.raw_gaze
    if ignored:
        print(
            f"Warning: --animate cannot draw these, ignoring them: "
            f"{', '.join(_flags_for(ignored, run.parser, run.argv))}",
            file=sys.stderr,
        )
    return anim_kwargs


def _add_co_replay_kwargs(
    run: _RenderRun, anim_kwargs: dict[str, Any], common: dict[str, Any]
) -> None:
    """The co-animation's B (and C and D) into ``anim_kwargs``: their frames,
    the screen they share, the stimulus, the labels and B's window."""
    from . import api

    args = run.args
    setup = _compare_setup_snapshot(run.canvas, run.screen_provenance)
    anim_kwargs.update(
        _compare_animation_frames(api, args, run.words, run.fixations, setup)
    )
    if (
        isinstance(common["canvas_size"], DatasetCanvas)
        or run.screen_provenance is Provenance.ASSUMED
    ):
        anim_kwargs.setdefault("setup", setup)
    anim_kwargs["compare_stimulus"] = args.compare_stimulus
    if args.compare_extras:
        anim_kwargs["extra_scanpaths"] = _extra_scanpaths(args)
    # `animate_scanpath` names the co-animation's two trace labels
    # `label_a` / `label_b` where `compare_scanpaths` takes one
    # `labels=` pair, but to the user they are the same thing, so
    # one flag pair serves both.
    anim_kwargs.update(_replay_label_overrides(args))
    # B's own window.
    if args.compare_fixation_index_range:
        anim_kwargs["fixation_index_range_b"] = _parse_compare_window(
            args.compare_fixation_index_range
        )


def _render_comparison(
    run: _RenderRun, overrides: dict[str, Any], common: dict[str, Any]
) -> go.Figure:
    """The comparison of A with B (and C and D) as one static figure."""
    from . import api
    from .dataio.experimental_setup import IncomparableScreensError

    args = run.args
    compare_participant, compare_trial = args.compare_ids
    words_b, fixations_b, raw_gaze_b = _comparison_b_tables(run)
    try:
        return api.compare_scanpaths(
            run.words,
            run.fixations,
            (run.participant, run.trial),
            (compare_participant, compare_trial),
            # One screen per scanpath, each picked in its own trial.
            screen=args.screen,
            screen_b=args.compare_screen,
            words_b=words_b,
            fixations_b=fixations_b,
            dataset_b=args.compare_dataset_name,
            layout=args.compare_layout,
            illustration_label=args.illustration_label,
            compare_stimulus=args.compare_stimulus,
            labels=_compare_labels(args),
            setup=_compare_setup_snapshot(run.canvas, run.screen_provenance),
            setup_b=_compare_setup_snapshot(
                _parse_canvas(args.compare_canvas, "--compare-canvas")
            ),
            drift_correction=args.drift_correction,
            # A builder parameter, like the drift correction beside it,
            # so it has to be named here — it is not in `overrides`.
            # Left out, a windowed comparison would draw both whole
            # trials while the `--print-code` recipe said otherwise.
            fixation_index_range=_parse_fixation_index_range(args.fixation_index_range),
            # B's own window, when given.
            fixation_index_range_b=_parse_compare_window(
                args.compare_fixation_index_range
            ),
            # Each reading's samples under its scanpath.
            raw_gaze=run.raw_gaze,
            raw_gaze_b=raw_gaze_b,
            extra_scanpaths=_extra_scanpaths(args),
            **overrides,
            **common,  # carries canvas_size / fonts / title / caption
        )
    except IncomparableScreensError as exc:
        # The API's way out is Python (`layout='side_by_side'`), which
        # means nothing at a shell, so name the flag instead.
        raise SystemExit(
            f"{exc.reason} So no overlay was drawn; pass --compare-layout "
            "side-by-side (or stacked) to compare them in separate panels, "
            "each drawn to its own screen." + _inferred_screen_hint(args, run.canvas)
        ) from None


def _comparison_b_tables(
    run: _RenderRun,
) -> tuple[pd.DataFrame | None, pd.DataFrame | None, pd.DataFrame | None]:
    """B's words, fixations and raw gaze from a second dataset; ``None`` for
    the words and fixations when B is in A's."""
    from . import api

    args = run.args
    loaded_b, loaded_fix_b, cross_dataset = _compare_second_dataset(
        api, args, run.words, run.fixations
    )
    if args.compare_raw_gaze and not cross_dataset:
        # A separate samples-only recording supplies B on its own, as
        # in the co-animation: B is drawn without a scanpath.
        loaded_b, loaded_fix_b = run.words.iloc[:0], run.fixations.iloc[:0]
        cross_dataset = True
    raw_gaze_b = _load_compare_samples(api, args, cross_dataset=cross_dataset)
    # None keeps `compare_scanpaths` on its same-dataset path, which is
    # what skips the namespacing.
    words_b = loaded_b if cross_dataset else None
    fixations_b = loaded_fix_b if cross_dataset else None
    return words_b, fixations_b, raw_gaze_b


def _render_static(
    run: _RenderRun, overrides: dict[str, Any], common: dict[str, Any]
) -> tuple[go.Figure, dict[str, go.Figure] | None]:
    """The static figure, or one per screen with ``--all-screens``."""
    from . import api

    args = run.args
    static_options: dict[str, Any] = dict(
        raw_gaze=run.raw_gaze,
        drift_correction=args.drift_correction,
        drift_connectors=args.drift_connectors,
        # The fixation-index window is a `plot_scanpath` parameter
        # rather than a figure keyword, so it is named here alongside
        # drift correction rather than folded into `overrides`.
        fixation_index_range=_parse_fixation_index_range(args.fixation_index_range),
        illustration_label=args.illustration_label,
        **overrides,
        **common,
    )
    if args.all_screens:
        figures = _render_screens(run, static_options)
        return next(iter(figures.values())), figures
    fig = api.plot_scanpath(
        run.words,
        run.fixations,
        run.participant,
        run.trial,
        screen=args.screen,
        **static_options,
    )
    return fig, None


def _write_screen_figures(run: _RenderRun, figures: dict[str, go.Figure]) -> None:
    """Write each screen's figure beside the output, its screen in the name."""
    from . import api

    args = run.args
    target = Path(args.output)
    stem, suffix = target.stem, target.suffix
    if isinstance(run.output, Publication):
        stem, marker = stem.rsplit(".", 1)
        suffix = f".{marker}{suffix}"
    written = []
    for position, (screen_id, screen_figure) in enumerate(figures.items(), start=1):
        # The screen's place in its trial, which --screens can skip past.
        meta = screen_figure.layout.meta
        place = position
        if isinstance(meta, dict) and meta.get("screen_index"):
            place = int(meta["screen_index"])
        safe_screen = "".join(
            char if char.isalnum() or char in "-_" else "_" for char in str(screen_id)
        )
        screen_path = target.with_name(
            f"{stem}__screen-{place:03d}-{safe_screen}{suffix}"
        )
        written.append(
            api.save_figure(screen_figure, screen_path, **_save_kwargs(args))
        )
    print(
        f"Wrote {_count(len(written), 'screen figure')}: "
        + ", ".join(str(path) for path in written),
        file=sys.stderr,
    )


def _write_separable_layers(run: _RenderRun, fig: go.Figure) -> dict[str, Path] | None:
    """``--separable-layers``: one file per layer in ``<output>_layers/``, for
    a static image output; ``None`` when none was written."""
    from . import api

    args = run.args
    if not args.separable_layers:
        return None
    suffix = os.path.splitext(args.output)[1].lower().lstrip(".")
    if run.mode.animates or suffix not in ("svg", "pdf", "png"):
        print(
            "Warning: --separable-layers needs a static image output "
            "(.svg/.pdf/.png) and no --animate; skipping the layer split.",
            file=sys.stderr,
        )
        return None
    layer_dir = f"{os.path.splitext(args.output)[0]}_layers"
    return api.save_figure_layers(
        fig,
        layer_dir,
        fmt=suffix,
        **_save_kwargs(args),
    )


def _analyze_parser() -> argparse.ArgumentParser:
    """The `analyze` parser — its own function so the docs' CLI reference is
    generated from it rather than restated."""
    parser = _ShortErrorParser(
        prog="scanpath-studio analyze",
        description="Write fixation, saccade, word, sentence, trial, participant, "
        "character, and cleaning-QA tables without launching the app.",
    )
    parser.add_argument(
        "--words", nargs="+", required=True, help="Words table(s), as for render."
    )
    parser.add_argument(
        "--fixations",
        nargs="+",
        required=True,
        help="Fixations table(s), as for render.",
    )
    parser.add_argument(
        "--trial-screens-manifest",
        help="JSON manifest assigning source rows to ordered screens.",
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        help="Folder for the CSV tables and run_config.json (created if missing).",
    )
    parser.add_argument(
        "--short-policy",
        choices=["off", "merge", "merge-then-discard", "discard"],
        default="off",
        help="Fixations shorter than --short-threshold-ms: merge folds each "
        "into its nearer neighbour within --merge-distance-chars (a short last "
        "fixation that cannot merge is excluded); merge-then-discard also "
        "excludes every other one that cannot merge; discard excludes them "
        "all. Excluded rows are marked, never dropped (default: off).",
    )
    parser.add_argument(
        "--short-threshold-ms",
        type=float,
        default=80.0,
        help="What counts as a short fixation, in ms (default: 80).",
    )
    parser.add_argument(
        "--merge-distance-chars",
        type=float,
        default=1.0,
        help="How close, in character widths, a neighbour must be for a short "
        "fixation to merge into it (default: 1.0).",
    )
    parser.add_argument(
        "--discard-blink-adjacent",
        action="store_true",
        help="Exclude blinks and the fixations either side of one.",
    )
    parser.add_argument(
        "--pixels-per-degree",
        type=float,
        help="Screen pixels per degree of visual angle; adds degree-valued "
        "amplitudes to the saccade table.",
    )
    _add_eye_flag(parser)
    _add_schema_flags(parser)
    return parser


def analyze(argv: list[str]) -> None:
    """Preprocess data and export the complete analysis family."""
    args = _analyze_parser().parse_args(argv)
    word_schema = _parse_schema_arg(args.word_schema, "--word-schema")
    fixation_schema = _parse_schema_arg(args.fixation_schema, "--fixation-schema")

    from . import api

    _refuse_sample_derive(args)
    manifest = _trial_screens_manifest(args.trial_screens_manifest)
    try:
        words, fixations = api.load_scanpath_data(
            args.words,
            args.fixations,
            word_schema=word_schema,
            fixation_schema=fixation_schema,
            trial_screens_manifest=manifest,
            keep_columns=args.keep_columns,
            eye=args.eye,
            derive=args.derive,
            screen_size=_screen_size(args),
            merge_character_boxes=args.merge_character_boxes,
            setup_file=args.setup_file,
            **_file_format_options(args),
        )
    except (ValueError, OSError) as exc:
        raise SystemExit(_load_error_message(exc)) from exc
    policy = {
        "off": "Off",
        "merge": "Merge",
        "merge-then-discard": "Merge then discard",
        "discard": "Discard",
    }[args.short_policy]
    words, fixations, qa = api.preprocess_data(
        words,
        fixations,
        enabled=policy != "Off" or args.discard_blink_adjacent,
        short_policy=policy,
        short_threshold_ms=args.short_threshold_ms,
        merge_distance_chars=args.merge_distance_chars,
        discard_blink_adjacent=args.discard_blink_adjacent,
    )
    tables = api.analysis_tables(
        words, fixations, pixels_per_degree=args.pixels_per_degree
    )
    # With preprocessing off `preprocess_data` returns an empty report, and
    # writing it over the family's own one would leave `cleaning_qa.csv` a single
    # newline that `pd.read_csv` refuses. The family's report is the per-trial
    # "nothing excluded, policy Off" table the export bundle writes, so it
    # stands unless preprocessing actually ran.
    if not qa.empty:
        tables["cleaning_qa"] = qa
    from .dataio.data import shareable_frame
    from .figures.export import strip_local_paths

    destination = Path(args.output_dir)
    destination.mkdir(parents=True, exist_ok=True)
    # The tables come back under the dataset's own names (the loader's
    # default); `columns.json` maps the two that are the dataset's own tables
    # back to the internal names, as an export bundle's does.
    written: dict[str, list[Any]] = {}
    for name, table in tables.items():
        found = _cn.frame_names(table)
        names = found[1] if found is not None else None
        # Mask unmeasured onsets and local image paths under the canonical names
        # where they are recognized, then restore this lab's output headers.
        public = strip_local_paths(
            shareable_frame(_cn.to_canonical_frame(table), table=name)
        )
        if names is not None and name in ("fixations", "word_measures"):
            written[name] = _cn.written_columns(public, names)
        _cn.as_written(public, names).to_csv(destination / f"{name}.csv", index=False)
    if any(written.values()):
        (destination / "columns.json").write_text(
            json.dumps(_cn.columns_manifest(written), indent=2), encoding="utf-8"
        )
    config = {
        "short_policy": policy,
        "short_threshold_ms": args.short_threshold_ms,
        "merge_distance_chars": args.merge_distance_chars,
        "discard_blink_adjacent": args.discard_blink_adjacent,
        "pixels_per_degree": args.pixels_per_degree,
        "eye": _named_eye(args.eye),
    }
    (destination / "run_config.json").write_text(
        json.dumps(config, indent=2), encoding="utf-8"
    )
    extras = (
        "columns.json + run_config.json"
        if any(written.values())
        else ("run_config.json")
    )
    print(f"Wrote {len(tables)} tables + {extras} to {destination}")
    if "word_measures" not in tables:
        # Measures are the dataset's own; none are computed.
        print(
            "No word_measures.csv: the words table brings no reading measures, "
            "and none are computed. EyeLink IA_* columns are found on their own; "
            "map others with --word-schema's measure_* keys, e.g. "
            '\'{"measure_tfd": "dwell_ms"}\'.'
        )


def _texts_parser() -> argparse.ArgumentParser:
    """Options for writing the Texts table."""
    parser = _ShortErrorParser(
        prog="scanpath-studio texts",
        description="Write the Data Management Texts table as CSV: one row per "
        "text, with its readers, its words, the mean of each word feature over "
        "them (word length in letters, counted from the words, and any feature "
        "the words bring) and the text itself.",
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--sample", action="store_true", help="Use the sample data.")
    source.add_argument("--words", nargs="+", help="Words table(s), as for render.")
    parser.add_argument(
        "--fixations", nargs="+", help="Fixations table(s), as for render."
    )
    parser.add_argument(
        "--raw-gaze",
        metavar="PATH",
        nargs="+",
        help="Raw gaze table(s), as for render: the texts and readers only "
        "they name get a row too, as in the app.",
    )
    parser.add_argument(
        "--trial-screens-manifest",
        help="JSON manifest assigning source rows to ordered screens.",
    )
    parser.add_argument(
        "--screen",
        metavar="SCREEN",
        help="Count and average one screen of each text, such as its passage "
        "(e.g. passage), as the table's Screen picker does.",
    )
    parser.add_argument(
        "-o", "--output", help="Where to write the CSV (default: print it)."
    )
    _add_eye_flag(parser)
    _add_schema_flags(parser)
    return parser


def texts(argv: list[str]) -> None:
    """Write the Texts table (`api.list_texts`)."""
    args = _texts_parser().parse_args(argv)
    from . import api

    _refuse_sample_derive(args)
    if args.sample and args.fixations:
        raise SystemExit("--sample uses the bundled tables. Pass --words instead.")
    if args.words and not args.fixations:
        raise SystemExit("--words needs --fixations too.")
    try:
        if args.sample:
            words, fixations = api.load_sample_data()
        else:
            words, fixations = api.load_scanpath_data(
                args.words,
                args.fixations,
                word_schema=_parse_schema_arg(args.word_schema, "--word-schema"),
                fixation_schema=_parse_schema_arg(
                    args.fixation_schema, "--fixation-schema"
                ),
                trial_screens_manifest=_trial_screens_manifest(
                    args.trial_screens_manifest
                ),
                keep_columns=args.keep_columns,
                eye=args.eye,
                derive=args.derive,
                screen_size=_screen_size(args),
                merge_character_boxes=args.merge_character_boxes,
                setup_file=args.setup_file,
                **_file_format_options(args),
            )
        raw_gaze = (
            api.load_raw_gaze(
                args.raw_gaze,
                derive=args.derive,
                screen_size=_screen_size(args),
                setup_file=args.setup_file,
                **_file_format_options(args),
            )
            if args.raw_gaze
            else None
        )
        table = api.list_texts(words, fixations, raw_gaze=raw_gaze, screen=args.screen)
    except (ValueError, OSError) as exc:
        raise SystemExit(_load_error_message(exc)) from exc
    if args.output:
        table.to_csv(args.output, index=False, lineterminator="\n")
        print(f"Wrote {len(table)} texts to {args.output}", file=sys.stderr)
    else:
        table.to_csv(sys.stdout, index=False, lineterminator="\n")


def _recipe_parser() -> argparse.ArgumentParser:
    """Options for reproducing a downloaded Corpus Analysis table."""
    parser = _ShortErrorParser(
        prog="scanpath-studio recipe",
        description="Rerun a corpus overview, text characteristics, cohort "
        "profile, measure vs feature "
        "table or two-group word profile on its source tables.",
    )
    parser.add_argument(
        "recipe",
        metavar="RECIPE.json",
        help="Analysis recipe downloaded from Corpus Analysis.",
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--sample", action="store_true", help="Use the sample data.")
    source.add_argument("--words", nargs="+", help="Original Words table(s).")
    parser.add_argument("--fixations", nargs="+", help="Original Fixations table(s).")
    parser.add_argument(
        "--raw-gaze",
        nargs="+",
        help="Original raw gaze table(s) when a text metadata filter uses their IDs.",
    )
    parser.add_argument(
        "--trial-screens-manifest", help="Multipart trial manifest used at import."
    )
    _add_schema_flags(parser, setup_file=False)
    for grain in ("participant", "trial", "text"):
        parser.add_argument(
            f"--{grain}-metadata",
            help=f"The {grain} metadata table used by the recipe's filters.",
        )
    parser.add_argument(
        "--annotations", help="Annotations JSON used for star or tag filters."
    )
    parser.add_argument(
        "-o", "--output", required=True, help="Where to write the reproduced CSV."
    )
    parser.add_argument(
        "--figure",
        metavar="PATH",
        help="Also draw the recipe's figure from the reproduced CSV, as Corpus "
        "Analysis drew it: .html, .png, .svg or .pdf.",
    )
    _add_recipe_compare_flags(parser)
    return parser


def _add_recipe_compare_flags(parser: argparse.ArgumentParser) -> None:
    """The other dataset of a recipe whose groups compared two datasets
    (Groups → Compare with datasets)."""
    other = parser.add_argument_group(
        "compared dataset",
        "For a recipe whose groups came from two datasets: the other one, read "
        "with the column mapping the recipe records for it and the same "
        "--screen-size. One other dataset; for more, use "
        "api.run_analysis_recipe(compared_datasets=…).",
    )
    source = other.add_mutually_exclusive_group()
    source.add_argument(
        "--compare-sample", action="store_true", help="It is the sample data."
    )
    source.add_argument(
        "--compare-words", nargs="+", metavar="FILE", help="Its Words table(s)."
    )
    other.add_argument(
        "--compare-fixations",
        nargs="+",
        metavar="FILE",
        help="Its Fixations table(s), with --compare-words.",
    )
    for flag, table in (
        ("--compare-word-schema", "--compare-words"),
        ("--compare-fixation-schema", "--compare-fixations"),
    ):
        other.add_argument(
            flag,
            metavar="JSON",
            help=f"Column mapping for the {table} table, replacing the one the "
            "recipe records (a JSON object or the path of a JSON file).",
        )


def _input_tables(args: argparse.Namespace) -> tuple[Any, Any, Any]:
    """The Words, Fixations and raw gaze a command reads: the sample data's
    own tables (``--sample``), or the paths given.
    ``--sample`` downloads the sample data on first use."""
    from .dataio import data

    if args.sample:
        from .dataio.datasets import download_sample_data

        try:
            sample = download_sample_data()
        except OSError as exc:
            raise SystemExit(str(exc)) from None
        return (*data.read_sample_tables(sample), data.read_sample_raw_gaze(sample))
    return args.words, args.fixations, args.raw_gaze


def _draft_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="scanpath-studio draft",
        description="Write a drawing draft: a Sample data reading's paragraph "
        "and fixations, as the app's Draw a scanpath editor saves it. Edit it, "
        "render it with `render --authoring`, or open it in the app with Load a "
        "saved draft.",
    )
    parser.add_argument(
        "--sample",
        nargs=2,
        metavar=("PARTICIPANT", "TRIAL"),
        required=True,
        help="The Sample data reading, as `render --sample --list-trials` names "
        "it. The first use downloads the data (about 13 MB).",
    )
    parser.add_argument(
        "-o",
        "--output",
        metavar="FILE",
        help="Write the draft to FILE instead of printing it.",
    )
    return parser


def draft(argv: list[str]) -> None:
    """Write a Sample data reading's drawing draft (`api.sample_reading_draft`)."""
    args = _draft_parser().parse_args(argv)
    from . import api

    try:
        document = api.sample_reading_draft(*args.sample)
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from None
    if args.output:
        Path(args.output).write_text(document + "\n", encoding="utf-8")
        print(f"Wrote {args.output}", file=sys.stderr)
    else:
        print(document)


def recipe(argv: list[str]) -> None:
    """Rerun a cohort profile using the same inputs as its author."""
    args = _recipe_parser().parse_args(argv)
    if args.sample and any(
        (
            args.fixations,
            args.raw_gaze,
            args.word_schema,
            args.fixation_schema,
            args.trial_screens_manifest,
            args.keep_columns,
            _own_file_flag(args),
        )
    ):
        raise SystemExit(
            "--sample uses the bundled tables and their mappings. Pass --words "
            "to use your own."
        )
    from . import api
    from .analysis.analysis_recipe import load_recipe_sources

    try:
        saved = json.loads(Path(args.recipe).read_bytes())
        words, fixations, raw_gaze = _input_tables(args)
        manifest = _trial_screens_manifest(args.trial_screens_manifest)
        tables, raw_gaze = load_recipe_sources(
            saved,
            words,
            fixations,
            raw_gaze,
            word_schema=_parse_schema_arg(args.word_schema, "--word-schema"),
            fixation_schema=_parse_schema_arg(
                args.fixation_schema, "--fixation-schema"
            ),
            keep_columns=args.keep_columns,
            trial_screens_manifest=manifest,
            derive=args.derive,
            screen_size=_screen_size(args),
        )
        result = api.run_analysis_recipe(
            saved,
            *tables,
            raw_gaze=raw_gaze,
            participant_metadata=args.participant_metadata,
            trial_metadata=args.trial_metadata,
            text_metadata=args.text_metadata,
            annotations=args.annotations,
            compared_datasets=_recipe_compared_dataset(saved, args),
        )
        result.to_csv(args.output, index=False, lineterminator="\n")
        if args.figure:
            fig = api.plot_analysis_recipe(saved, result)
            print(f"Wrote {api.save_figure(fig, args.figure)}")
    except (ValueError, OSError, RuntimeError) as exc:
        raise SystemExit(str(exc)) from exc


def _recipe_compared_dataset(
    saved: dict[str, Any], args: argparse.Namespace
) -> dict[str, Any] | None:
    """The other dataset a recipe's groups were drawn from, read from the
    ``--compare-*`` flags, or ``None`` for a recipe that compares none."""
    from .analysis.analysis_recipe import compared_dataset_names, load_recipe_sources

    given = args.compare_sample or args.compare_words
    if not given:
        for flag in (
            "compare_fixations",
            "compare_word_schema",
            "compare_fixation_schema",
        ):
            if getattr(args, flag):
                raise SystemExit(
                    f"--{flag.replace('_', '-')} needs --compare-words or "
                    "--compare-sample."
                )
    if args.compare_sample and (
        args.compare_fixations
        or args.compare_word_schema
        or args.compare_fixation_schema
    ):
        raise SystemExit(
            "--compare-sample uses the bundled tables and their mappings. "
            "Pass --compare-words to use your own."
        )
    try:
        names = compared_dataset_names(saved)
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    if not names:
        if given:
            raise SystemExit(
                "This recipe compares no other dataset. Leave out the --compare-* flags."
            )
        return None
    if len(names) > 1:
        raise SystemExit(
            f"This recipe compares {len(names)} other datasets, and the --compare-* "
            "flags give one. Use api.run_analysis_recipe(compared_datasets=…) instead."
        )
    if not given:
        raise SystemExit(
            f"This recipe compares the dataset {names[0]!r} too. Give its tables "
            "with --compare-words and --compare-fixations, or "
            "--compare-sample."
        )
    entry = next(iter(saved.get("compared_datasets") or []), {})
    words, fixations, _raw = _input_tables(
        argparse.Namespace(
            sample=args.compare_sample,
            words=args.compare_words,
            fixations=args.compare_fixations,
            raw_gaze=None,
        )
    )
    tables, _samples = load_recipe_sources(
        {"inputs": entry.get("inputs") or {}},
        words,
        fixations,
        word_schema=_parse_schema_arg(
            args.compare_word_schema, "--compare-word-schema"
        ),
        fixation_schema=_parse_schema_arg(
            args.compare_fixation_schema, "--compare-fixation-schema"
        ),
        screen_size=_screen_size(args),
    )
    return {names[0]: tuple(tables)}


def _corpus_parser() -> argparse.ArgumentParser:
    """The `corpus` parser (see `_analyze_parser`)."""
    from .figures.corpus_figures import CORPUS_COLUMNS, FEATURE_LINES

    parser = _ShortErrorParser(
        prog="scanpath-studio corpus",
        description="Render a styled corpus figure from a tidy CSV or Parquet table you already "
        "have (api.plot_corpus_figure). With --recipe, redraw the figure a "
        "Corpus Analysis recipe was saved beside from its CSV "
        "(api.plot_analysis_recipe); any other flag given changes that figure.",
    )
    parser.add_argument(
        "--input",
        required=True,
        metavar="PATH",
        help="The CSV or Parquet table. trend reads trial_index, value and optional sem. profile reads word_id and the value column, plus "
        "optional lo and hi; distribution reads the value column; difference "
        "reads word_id and diff. Overview reads the group column (--series-col), "
        "the mean (--value-col) and either lo and hi or sd (neither with "
        "--overview-spread none), and so does ranked. means reads the group column, "
        "the mean and optional error. feature reads the "
        "feature column and the value column, plus optional word_text.",
    )
    parser.add_argument(
        "--recipe",
        metavar="RECIPE.json",
        help="The analysis recipe downloaded beside the CSV: draw its figure, "
        "with its kind, colors, fonts and chart layout.",
    )
    parser.add_argument(
        "--kind",
        choices=list(CORPUS_COLUMNS),
        help="Chart to draw. Required without --recipe.",
    )
    parser.add_argument(
        "--overview-spread",
        choices=["range", "sd", "none"],
        help="Draw the observed range (lo and hi), mean ± one standard deviation "
        "(sd), or the values alone (none), such as means without their spread or "
        "each text's number of words.",
    )
    parser.add_argument(
        "-o",
        "--output",
        required=True,
        metavar="PATH",
        help="Output file: .html, .png, .svg or .pdf.",
    )
    parser.add_argument(
        "--measure-label",
        help="Axis and legend label for the value (default: Value).",
    )
    parser.add_argument(
        "--series-col",
        help="Group ID for an overview, ranked or means chart, or column naming the overlaid series (default: series).",
    )
    parser.add_argument(
        "--value-col",
        help="The value column (default: value).",
    )
    parser.add_argument(
        "--percent",
        action="store_true",
        default=None,
        help="Show overview, ranked or means values and bounds stored as proportions (0–1) as percentages.",
    )
    parser.add_argument(
        "--primary-color",
        help=f"First series color (overview and ranked: {DEFAULT_FIXATION_COLOR}, other figures: #1f77b4).",
    )
    parser.add_argument(
        "--secondary-color",
        help="Second series color (default: #e45756).",
    )
    labels = parser.add_mutually_exclusive_group()
    labels.add_argument(
        "--group-label",
        action="append",
        dest="group_labels",
        metavar="LABEL",
        help="One group name at a time, e.g. --group-label=-A --group-label=-B.",
    )
    labels.add_argument(
        "--group-labels",
        nargs=2,
        metavar=("A", "B"),
        help="A difference's two groups, as its color bar names them.",
    )
    parser.add_argument(
        "--feature-label",
        help="A feature chart's feature, as its x axis names it (default: Feature).",
    )
    parser.add_argument(
        "--categorical",
        action="store_true",
        default=None,
        help="Draw a feature chart's feature as categories, a box per category.",
    )
    parser.add_argument(
        "--feature-line",
        choices=FEATURE_LINES,
        help="What a feature chart draws over its dots: a straight trend line "
        "with Pearson r (default), the mean of the words at each value or step "
        "of the feature, or nothing.",
    )
    parser.add_argument(
        "--feature-jitter",
        action="store_true",
        default=None,
        help="Spread the dots of a whole-number feature up to 0.3 to either side, "
        "so that they hide each other less.",
    )
    parser.add_argument(
        "--highlight-rank",
        type=int,
        help="Overview or ranked chart's rank to mark, counting from 1, the highest. Use 0 for no selection with toolbar space.",
    )
    parser.add_argument("--subject", help="Name of the text or screen above a profile.")
    parser.add_argument(
        "--spread-label",
        help="Name of the band around a profile, or of a group mean's error bar.",
    )
    parser.add_argument(
        "--aggregate",
        choices=["mean", "median", "sum"],
        help="Statistic named in profiles or group bars.",
    )
    parser.add_argument(
        "--distribution-kind",
        choices=["violin", "box"],
        help="Shape of a distribution.",
    )
    parser.add_argument(
        "--row-label",
        help="Title of a word matrix's row axis, or what a ranked chart's groups "
        "are, such as Texts.",
    )
    parser.add_argument("--colorscale", help="Color scale of a word matrix.")
    parser.add_argument(
        "--stimulus-settings",
        type=json.loads,
        metavar="JSON",
        help="Display settings for a stimulus heatmap.",
    )
    _add_corpus_style_flags(parser)
    return parser


def _add_corpus_style_flags(parser: argparse.ArgumentParser) -> None:
    """The figure's size, fonts and Chart layout flags: each named after its
    ``plot_corpus_figure`` keyword, but ``--width`` (``canvas_width``) and
    ``--font-size`` (``base_font_size``)."""
    style = parser.add_argument_group(
        "chart layout", "Corpus Analysis's Chart layout. Left out, the figure's own."
    )
    style.add_argument(
        "--width",
        type=int,
        dest="canvas_width",
        metavar="PX",
        help="Figure width in px (default: 1000).",
    )
    style.add_argument("--height", type=int, metavar="PX", help="Figure height in px.")
    style.add_argument(
        "--font-size",
        type=int,
        dest="base_font_size",
        metavar="PX",
        help="Base font size in px (default: 14).",
    )
    style.add_argument(
        "--font-family",
        help=(
            "Font family, as CSS names it (default: the app's font, Source Sans, "
            "where installed, else sans-serif)."
        ),
    )
    style.add_argument(
        "--font-color",
        metavar="#RRGGBB",
        help="Color of every title, tick label and legend.",
    )
    style.add_argument(
        "--chart-title", metavar="TEXT", help="Title above the chart; '' hides it."
    )
    for axis in ("x", "y"):
        style.add_argument(
            f"--{axis}-axis-title",
            metavar="TEXT",
            help=f"The {axis} axis's title; '' hides it.",
        )
        style.add_argument(
            f"--{axis}-tick-count",
            type=int,
            metavar="N",
            help=f"At most N {axis} ticks.",
        )
        style.add_argument(
            f"--{axis}-tick-step",
            type=float,
            metavar="STEP",
            help=f"Distance between {axis} ticks, in the axis's units.",
        )
        style.add_argument(
            f"--{axis}-tick-suffix",
            metavar="TEXT",
            help=f"Text after each {axis} tick label, such as ' ms'.",
        )
    style.add_argument(
        "--y-axis-title-position",
        choices=["side", "above"],
        help="side: rotated beside the axis (default); above: one line above the plot.",
    )
    style.add_argument(
        "--x-range",
        nargs=2,
        type=float,
        metavar=("LOW", "HIGH"),
        help="On a profile or a difference, the first and last word drawn; "
        "otherwise the x axis's limits.",
    )
    style.add_argument(
        "--y-range",
        nargs=2,
        type=float,
        metavar=("LOW", "HIGH"),
        help="The y axis's limits.",
    )
    style.add_argument(
        "--legend",
        metavar="SPEC",
        help="Where the legend goes, as render --legend spells it: a position "
        "(top-right-inside, bottom-center-outside, …), then an arrangement "
        "(stacked, side-by-side) and a text size in px, e.g. "
        "top-right-inside,stacked,14.",
    )
    style.add_argument(
        "--legend-names-colored",
        action="store_true",
        default=None,
        help="Draw the legend as each series' name in its own color, with no sample line.",
    )
    style.add_argument(
        "--marker-size", type=float, metavar="PX", help="Size of each dot."
    )
    style.add_argument(
        "--marker-opacity",
        type=float,
        metavar="0-1",
        help="Opacity of the dots, above 0 and at most 1.",
    )
    style.add_argument(
        "--trend-line-width",
        type=float,
        metavar="PX",
        help="Width of a feature chart's trend line or line of means.",
    )
    style.add_argument(
        "--axis-lines",
        action="store_true",
        default=None,
        help="Draw both axes as lines, with their ticks outside.",
    )
    style.add_argument(
        "--error-bar-thickness",
        type=float,
        metavar="PX",
        help="Line width of the error bars of an overview, ranked or means chart.",
    )
    style.add_argument(
        "--error-bar-width",
        type=float,
        metavar="PX",
        help="Width of the caps on those error bars.",
    )


#: The `corpus` flags that are `plot_corpus_figure` keywords of the same name.
_CORPUS_KEYWORDS = (
    "highlight_rank",
    "subject",
    "spread_label",
    "aggregate",
    "distribution_kind",
    "row_label",
    "colorscale",
    "stimulus_settings",
    "kind",
    "overview_spread",
    "measure_label",
    "series_col",
    "value_col",
    "canvas_width",
    "base_font_size",
    "font_family",
    "group_labels",
    "feature_label",
    "categorical",
    "feature_line",
    "feature_jitter",
    "height",
    "chart_title",
    "x_axis_title",
    "y_axis_title",
    "y_axis_title_position",
    "x_tick_count",
    "y_tick_count",
    "x_tick_step",
    "y_tick_step",
    "x_tick_suffix",
    "y_tick_suffix",
    "x_range",
    "y_range",
    "legend",
    "legend_names_colored",
    "font_color",
    "marker_size",
    "marker_opacity",
    "trend_line_width",
    "error_bar_thickness",
    "error_bar_width",
    "axis_lines",
)


def _corpus_keywords(args: argparse.Namespace) -> dict[str, Any]:
    """The ``plot_corpus_figure`` keywords the flags given set."""
    kwargs: dict[str, Any] = {
        name: getattr(args, name)
        for name in _CORPUS_KEYWORDS
        if getattr(args, name) is not None
    }
    if args.percent is not None:
        kwargs["as_percent"] = args.percent
    # A recipe's figure keeps its colors; `corpus` changes the ones flagged.
    if not args.recipe:
        kind = kwargs.get("kind")
        kwargs["colors"] = (
            args.primary_color
            or (
                DEFAULT_FIXATION_COLOR if kind in ("overview", "ranked") else "#1f77b4"
            ),
            args.secondary_color or "#e45756",
        )
    return kwargs


def _flagged_colors(args: argparse.Namespace, saved: object) -> list[str] | None:
    """A recipe's series colors with ``--primary-color`` /
    ``--secondary-color`` in place of its first and second."""
    colors = [str(c) for c in saved] if isinstance(saved, list) else []
    for index, flag in enumerate((args.primary_color, args.secondary_color)):
        if flag:
            colors[index : index + 1] = [flag]
    return colors or None


def _corpus_table(path: str, kind: str, series_col: str) -> pd.DataFrame:
    """Keep literal IDs such as 001 and NA distinct from blank summary cells."""
    from .dataio.data import ReadPlan, read_table

    try:
        if Path(path).suffix.lower() == ".parquet":
            return pd.read_parquet(path)
        identity = {
            "overview": (series_col,),
            "ranked": (series_col,),
            "means": (series_col,),
            "profile": (series_col,),
            "distribution": (series_col,),
            "matrix": (series_col,),
            "trend": ("participant_id",),
            "readers": ("participant_id",),
            "progression": ("trial_id",),
            "bars": ("group", "measure"),
            "stimulus": ("participant_id", "trial_id"),
        }
        return read_table(
            path,
            plan=ReadPlan(
                identity=identity.get(kind, ()), verbatim=("text", "word_text")
            ),
        )
    except (OSError, ValueError) as exc:
        raise SystemExit(f"--input: could not read {path!r}: {exc}") from exc


def corpus(argv: list[str]) -> None:
    """Render a corpus figure from CSV or Parquet, or a recipe's figure."""
    parser = _corpus_parser()
    args = parser.parse_args(argv)
    if not (args.kind or args.recipe):
        parser.error("--kind is required without --recipe.")
    from . import api

    kwargs = _corpus_keywords(args)
    # Each of these would otherwise end in a traceback — a missing or
    # unparseable --input or --recipe, a table without the columns its kind
    # reads, an output extension save_figure doesn't write.
    try:
        if args.recipe:
            from .analysis.analysis_recipe import read_recipe_table, recipe_figure

            saved = json.loads(Path(args.recipe).read_bytes())
            table, figure = recipe_figure(saved, read_recipe_table(saved, args.input))
            # The flags given change the recipe's figure.
            for name, value in figure.items():
                kwargs.setdefault(name, value)
            kwargs["colors"] = _flagged_colors(args, figure.get("colors"))
        else:
            table = _corpus_table(args.input, args.kind, args.series_col or "series")
        fig = api.plot_corpus_figure(table, **kwargs)
        out = api.save_figure(fig, args.output)
    except (ValueError, RuntimeError, OSError) as exc:
        raise SystemExit(str(exc)) from exc
    print(f"Wrote {out}")


def _add_parser() -> argparse.ArgumentParser:
    """The `add` parser (see `_analyze_parser`)."""
    parser = _ShortErrorParser(
        prog="scanpath-studio add",
        description="Add a dataset to the app's dataset list from your tables, "
        "as the app's Add dataset does, without opening the app. It is saved "
        "where a local run keeps its added datasets (see `cache`); the next "
        "`scanpath-studio` opens on it, and an app already open shows it once "
        "its browser tab is reloaded. A compressed copy of the files is saved "
        "with it, so Edit dataset can read them again under another mapping; "
        "it takes space in the cache and never leaves the app. Same as "
        "api.add_dataset.",
    )
    parser.add_argument("name", help="The name the dataset list shows.")
    parser.add_argument(
        "--words", nargs="+", metavar="PATH", help="Words table(s), as for render."
    )
    parser.add_argument(
        "--fixations",
        nargs="+",
        metavar="PATH",
        help="Fixations table(s), as for render.",
    )
    parser.add_argument(
        "--raw-gaze",
        nargs="+",
        metavar="PATH",
        help="The Raw gaze table, as for render.",
    )
    parser.add_argument(
        "--raw-gaze-schema",
        metavar="JSON",
        help="Column mapping for the --raw-gaze table, replacing "
        "auto-detection, in the form --fixation-schema takes.",
    )
    parser.add_argument(
        "--trial-screens-manifest",
        metavar="PATH",
        help="JSON manifest assigning source rows to ordered screens. The "
        "dataset then keeps no copy of its files.",
    )
    parser.add_argument(
        "--canvas",
        metavar="WxH",
        help="The recording's screen in px, e.g. 1920x1080. Without it, a "
        "screen the data records is used, else one estimated from the extent "
        "of the data; with --replace, the saved dataset's setup is kept.",
    )
    parser.add_argument(
        "--description",
        metavar="TEXT",
        help="The sentence the Data Management page shows under its name.",
    )
    parser.add_argument(
        "--replace",
        action="store_true",
        help="Replace the tables of the saved dataset with this name, keeping "
        "its annotations, metadata tables, share links, and its description and "
        "recording setup unless --description or --canvas gives new ones. "
        "Without it, a name already saved is an error.",
    )
    parser.add_argument(
        "--no-select",
        action="store_true",
        help="Add it to the list without opening the app on it next time.",
    )
    _add_schema_flags(parser, screen_size=False)
    return parser


def add(argv: list[str]) -> None:
    """Add a dataset to the app's saved datasets (`api.add_dataset`)."""
    args = _add_parser().parse_args(argv)
    if not (args.words or args.fixations or args.raw_gaze):
        raise SystemExit(
            "Nothing to add: pass --words and/or --fixations (and/or --raw-gaze)."
        )
    if args.raw_gaze_schema and not args.raw_gaze:
        raise SystemExit(
            "--raw-gaze-schema maps the --raw-gaze table; pass --raw-gaze too."
        )
    word_schema = _parse_schema_arg(args.word_schema, "--word-schema")
    fixation_schema = _parse_schema_arg(args.fixation_schema, "--fixation-schema")
    raw_gaze_schema = _parse_schema_arg(args.raw_gaze_schema, "--raw-gaze-schema")
    canvas = _parse_canvas(args.canvas)
    _refuse_sample_derive(args)

    from . import api

    saved = {
        str(row["name"]).casefold()
        for key in ("datasets", "damaged")
        for row in api.cache_status().get(key) or ()
    }
    replacing = args.replace and args.name.strip().casefold() in saved
    try:
        name = api.add_dataset(
            args.name,
            args.words,
            args.fixations,
            raw_gaze=args.raw_gaze,
            word_schema=word_schema,
            fixation_schema=fixation_schema,
            raw_gaze_schema=raw_gaze_schema,
            trial_screens_manifest=_trial_screens_manifest(args.trial_screens_manifest),
            keep_columns=args.keep_columns,
            derive=args.derive,
            merge_character_boxes=args.merge_character_boxes,
            setup_file=args.setup_file,
            **_file_format_options(args),
            canvas_size=canvas,
            description=args.description,
            select=not args.no_select,
            replace=args.replace,
        )
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from exc
    except (ValueError, OSError) as exc:
        message = str(exc)
        if not isinstance(exc, api.StoredDatasetExistsError):
            message = _load_error_message(exc)
        raise SystemExit(message.replace("replace=True (--replace)", "--replace"))
    print(f"{'Replaced' if replacing else 'Added'} {name!r}.")
    if args.no_select:
        print("Run `scanpath-studio` to open the app; it is in the dataset list.")
    else:
        print("Run `scanpath-studio` to open the app on it.")
    print(
        "If the app is already open, reload its browser tab now: changes made "
        "in it from here on are not saved until you do."
    )


def _import_eyelink_parser() -> argparse.ArgumentParser:
    """The `import-eyelink` parser (see `_analyze_parser`)."""
    parser = _ShortErrorParser(
        prog="scanpath-studio import-eyelink",
        description="Experimental. Read EyeLink recordings (.edf, or .asc already "
        "converted) into a study folder: fixations, word boxes, stimulus screens "
        "and trial variables, one session per participant. Needs the optional "
        "`edf` extra and SR Research's edf2asc. A session unchanged since it was "
        "read is skipped, so a re-run redoes only what changed. Same as "
        "api.import_eyelink.",
    )
    parser.add_argument(
        "paths",
        nargs="+",
        metavar="PATH",
        help="An .edf / .asc file, or a folder searched for them.",
    )
    parser.add_argument(
        "--study-dir",
        required=True,
        metavar="DIR",
        help="The study folder to write (and to re-run into).",
    )
    parser.add_argument(
        "--session-dir",
        metavar="DIR",
        help="The experiment's session folder, for a single recording.",
    )
    parser.add_argument(
        "--experiment-dir",
        metavar="DIR",
        help="The experiment folder; each recording's session folder is found "
        "in results/<participant>/.",
    )
    parser.add_argument(
        "--raw-gaze", action="store_true", help="Also keep the recorded gaze samples."
    )
    parser.add_argument(
        "--workers",
        type=int,
        metavar="N",
        help="Sessions read at once (default: one fewer than the CPUs, and at "
        "most 2 with --raw-gaze; 1 reads them in this process).",
    )
    parser.add_argument(
        "--rebuild", action="store_true", help="Read every session again."
    )
    parser.add_argument(
        "--keep-asc",
        action="store_true",
        help="Keep the ASC files converted from the EDFs.",
    )
    parser.add_argument(
        "--add",
        metavar="NAME",
        help="Then add the study to the app's dataset list under NAME, as `add` "
        "does. The study is added even when some sessions failed (without them), "
        "and the command still exits 1.",
    )
    parser.add_argument(
        "--raw-gaze-participants",
        nargs="+",
        metavar="P",
        help="With --add: the participants whose raw gaze the dataset carries.",
    )
    return parser


def import_eyelink(argv: list[str]) -> None:
    """Import EyeLink recordings into a study folder (`api.import_eyelink`)."""
    parser = _import_eyelink_parser()
    args = parser.parse_args(argv)
    if args.raw_gaze_participants and not args.add:
        parser.error("--raw-gaze-participants goes with --add NAME.")
    from . import api

    def _progress(done: int, total: int, pid: str) -> None:
        print(f"[{done}/{total}] {pid}", file=sys.stderr)

    if args.raw_gaze and args.workers is None:
        from .dataio.eyelink import default_workers

        workers = default_workers(raw_gaze=True)
        print(
            f"Reading {workers} session{'s' if workers != 1 else ''} at a time, "
            "since raw gaze takes much memory; --workers N changes it.",
            file=sys.stderr,
        )
    try:
        report = api.import_eyelink(
            args.paths,
            args.study_dir,
            session_dir=args.session_dir,
            experiment_dir=args.experiment_dir,
            raw_gaze=args.raw_gaze,
            workers=args.workers,
            rebuild=args.rebuild,
            keep_asc=args.keep_asc,
            progress=_progress,
        )
    except (ValueError, ImportError, FileNotFoundError) as exc:
        parser.error(str(exc))
    except (RuntimeError, OSError) as exc:
        raise SystemExit(str(exc)) from exc
    _print_import_report(report)
    if args.add:
        _add_imported_study(parser, args, report.study_dir)
    if report.failed:
        raise SystemExit(1)


def _print_import_report(report: StudyReport) -> None:
    """Each session's outcome, the totals and the notes, on stdout."""
    lines = [(pid, "ok") for pid in report.imported]
    lines += [(pid, "skipped") for pid in report.skipped]
    lines += [(pid, f"failed: {why}") for pid, why in report.failed.items()]
    for number, (pid, status) in enumerate(lines, 1):
        print(f"[{number}/{len(lines)}] {pid} {status}")
    print(
        f"Imported {len(report.imported)}, skipped {len(report.skipped)}, "
        f"failed {len(report.failed)} \u2192 {report.study_dir}"
    )
    for pid, notes in report.notes.items():
        for note in notes:
            print(f"  {pid}: {note}")


def _add_imported_study(
    parser: argparse.ArgumentParser, args: argparse.Namespace, study_dir: Path
) -> None:
    """``--add NAME``: the imported study into the app's dataset list."""
    from . import api

    try:
        name = api.add_eyelink_dataset(
            args.add,
            study_dir,
            raw_gaze_participants=args.raw_gaze_participants,
        )
    except (ValueError, FileNotFoundError) as exc:
        parser.error(str(exc))
    except (RuntimeError, OSError) as exc:
        raise SystemExit(str(exc)) from exc
    print(f"Added {name!r}.")
    print("Run `scanpath-studio` to open the app on it.")


def _remove_parser() -> argparse.ArgumentParser:
    """The `remove` parser (see `_analyze_parser`)."""
    parser = _ShortErrorParser(
        prog="scanpath-studio remove",
        description="Remove a dataset you added (in the app or with `add`) from "
        "the app's dataset list, with its annotations, metadata tables and "
        "description, as its Remove on the Data Management page does. Built-in "
        "and public datasets can't be removed. Same as api.remove_dataset.",
    )
    parser.add_argument(
        "name", help="The name the dataset list shows (case does not matter)."
    )
    parser.add_argument(
        "--missing-ok",
        action="store_true",
        help="Exit quietly when no dataset has the name, instead of with an error.",
    )
    return parser


def remove(argv: list[str]) -> None:
    """Remove a saved dataset (`api.remove_dataset`)."""
    args = _remove_parser().parse_args(argv)

    from . import api

    wanted = args.name.strip()
    shown = next(
        (
            str(row["name"])
            for key in ("datasets", "damaged")
            for row in api.cache_status().get(key) or ()
            if str(row["name"]).casefold() == wanted.casefold()
        ),
        wanted,
    )
    try:
        removed = api.remove_dataset(wanted, missing_ok=args.missing_ok)
    except (RuntimeError, LookupError, ValueError, OSError) as exc:
        raise SystemExit(str(exc)) from exc
    if not removed:
        print(f"No dataset named {wanted!r} is saved; nothing removed.")
        return
    print(f"Removed {shown!r}.")
    print(
        "If the app is already open, reload its browser tab now: changes made "
        "in it from here on are not saved until you do."
    )


#: `render`'s visualization flags that `open` leaves out: the output file's
#: (size, format, code), the input's (raw gaze, an image file), and the settings
#: that are no figure option a link takes from a script.
_OPEN_SKIPPED_FLAGS = frozenset(
    {
        "canvas",
        "caption",
        "compact_png",
        "dpi",
        "font_family",
        "font_size",
        "height",
        "frame_cap",
        "print_code",
        "print_code_explicit",
        "proof_width_mm",
        "raw_gaze",
        "raw_gaze_schema",
        "sample_raw_gaze",
        "scale",
        "separable_layers",
        "stimulus_image",
        "stimulus_image_origin",
        "stimulus_image_size",
        "title",
        "width",
        "width_in",
        "width_mm",
    }
)


def _link_param(value: str) -> tuple[str, str]:
    """One Share parameter, with any further equals signs in its value."""
    name, sep, text = value.partition("=")
    if not sep or not name:
        raise argparse.ArgumentTypeError("expected NAME=VALUE")
    return name, text


def _open_parser() -> argparse.ArgumentParser:
    """The `open` parser: the reading, and `render`'s figure flags as they are.

    The figure flags are `render`'s own argparse actions, so each is spelled,
    parsed and validated exactly as `render` does it."""
    parser = _ShortErrorParser(
        prog="scanpath-studio open",
        # `--stimulus-image` must not pass for `--stimulus-image-opacity`.
        allow_abbrev=False,
        description="Open the app on a dataset you added, or one the app has "
        "itself (the sample data, a public corpus), at one reading, with "
        "the figure set by the same flags render takes. If the app is running "
        "on this computer the link opens in its browser; otherwise the app is "
        "started first. Same as api.app_link.",
    )
    parser.add_argument("name", help="The dataset's name in the app's list.")
    parser.add_argument("-p", "--participant", help="Participant ID.")
    parser.add_argument(
        "-t",
        "--trial",
        help="Trial ID (without it, the participant's first trial).",
    )
    parser.add_argument(
        "--screen", help="Screen ID within a trial recorded over several screens."
    )
    parser.add_argument(
        "--animate", action="store_true", help="Open the replay of the reading."
    )
    parser.add_argument(
        "--link-param",
        metavar="NAME=VALUE",
        type=_link_param,
        action="append",
        help="An additional Share link parameter, e.g. --link-param compare=p08:t12 "
        "for a second scanpath. Repeat for other parameters. Use plain text "
        "without URL encoding.",
    )
    parser.add_argument(
        "--match",
        metavar="FIELD",
        help="Open the Comparisons subtab with this Match field: a column as the "
        "dataset names it, or same_text / same_participant (when the dataset "
        "maps a Text ID). Opens in Full.",
    )
    parser.add_argument(
        "--match-view",
        choices=("grid", "overlay"),
        help="The Comparisons subtab's View for --match: one panel per match "
        "(grid, the default) or every match on one figure (overlay).",
    )
    parser.add_argument(
        "--match-columns",
        type=int,
        metavar="N",
        help="Panels per row in the Comparisons grid for --match, 1 to 4.",
    )
    parser.add_argument(
        "--match-selected",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Draw the selected trial as the first panel of the Comparisons grid "
        "for --match, before the trials that match it (off by default).",
    )
    summary = parser.add_mutually_exclusive_group()
    summary.add_argument(
        "--trial-summary-fields",
        metavar="FIELDS",
        type=_cn.split_field_list,
        help="The fields the trial summary above the plot shows, in order, "
        "comma-separated, by the app's field names: canonical columns such as "
        "participant_id, other columns as the dataset names them, and summary "
        "fields such as @fixation_count.",
    )
    summary.add_argument(
        "--trial-summary-fields-json",
        dest="trial_summary_fields",
        metavar="JSON",
        type=_json_field_list,
        help="Ordered JSON array of the trial summary's fields. Use this for "
        "names containing commas, or pass '[]' to hide the summary.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8501,
        help="The port the app listens on, or is started on (default: 8501).",
    )
    parser.add_argument(
        "--print",
        dest="print_only",
        action="store_true",
        help="Print the link and exit, without opening or starting anything.",
    )
    _add_eye_flag(parser)
    render = _render_parser()
    (viz,) = (
        g for g in render._action_groups if (g.title or "").startswith("visualization")
    )
    figure = parser.add_argument_group(
        "figure (the flags render takes, spelled the same; see `scanpath-studio "
        "render --help`)"
    )
    for action in viz._group_actions:
        if action.dest not in _OPEN_SKIPPED_FLAGS:
            figure._add_action(action)
    taken = {flag for action in parser._actions for flag in action.option_strings}
    parser.set_defaults(
        # `None` is a flag not given, which leaves the app its own value.
        autoplay=None,
        illustration_label=None,
        playback_speed=None,
        _render_only=sorted(
            flag
            for action in render._actions
            for flag in action.option_strings
            if flag not in taken
        ),
    )
    return parser


def _app_running(port: int, timeout: float = 1.0) -> bool:
    """Whether a Streamlit server answers on this computer's ``port``."""
    from http.client import HTTPException
    from urllib.error import URLError
    from urllib.request import urlopen

    try:
        with urlopen(
            f"http://{LOOPBACK_ADDRESS}:{port}/_stcore/health", timeout=timeout
        ) as reply:
            return cast("bool", reply.status == 200 and reply.read(3) == b"ok")
    except (HTTPException, URLError, OSError, ValueError):
        return False


def _open_when_ready(url: str, port: int, wait_s: float = 120.0) -> None:
    """Open ``url`` in the browser once the app on ``port`` answers."""
    import time
    import webbrowser

    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        if _app_running(port):
            webbrowser.open(url)
            return
        time.sleep(0.5)
    print(
        f"The app did not answer within {wait_s:.0f} s. Open {url} once it is up.",
        file=sys.stderr,
    )


def open_link(argv: list[str]) -> None:
    """Open the app on a dataset, a reading and a figure (`api.app_link`)."""
    parser = _open_parser()
    _refuse_open_flags(parser, argv)
    args = parser.parse_args(argv)

    from . import api

    options = _open_link_options(parser, args)
    try:
        url = api.app_link(
            args.name,
            args.participant,
            args.trial,
            screen=args.screen,
            port=args.port,
            animate=args.animate,
            match=args.match,
            match_view=args.match_view,
            match_columns=args.match_columns,
            match_selected=args.match_selected,
            trial_summary_fields=args.trial_summary_fields,
            link_params=dict(args.link_param) if args.link_param else None,
            eye=args.eye,
            **options,
        )
    except (TypeError, ValueError) as exc:
        parser.error(str(exc))
    if args.print_only:
        print(url)
        return
    _warn_unsaved_dataset(args.name)
    print(url)
    if _app_running(args.port):
        import webbrowser

        webbrowser.open(url)
        return
    import threading

    print(f"Starting the app on port {args.port}…", file=sys.stderr)
    threading.Thread(
        target=_open_when_ready, args=(url, args.port), daemon=True
    ).start()
    # Headless: the tab to open is the link's, which the thread opens, not
    # the app's front page.
    launch_app([f"--server.port={args.port}", "--server.headless=true"])


def _refuse_open_flags(parser: argparse.ArgumentParser, argv: list[str]) -> None:
    """Refuse the flags a link has no use for: the removed ``--compare-with``
    and `render`'s own."""
    options = argv[: argv.index("--")] if "--" in argv else argv
    given = [word.split("=")[0] for word in options if word.startswith("-")]
    if "--compare-with" in given:
        parser.error(
            "--compare-with is gone. Use --link-param compare=PARTICIPANT:TRIAL "
            "for scanpath B."
        )
    render_only = parser.get_default("_render_only")
    refused = [flag for flag in given if flag in render_only]
    if refused:
        parser.error(
            f"{', '.join(refused)}: render's, not open's. A link names a dataset "
            "the app already has and carries figure settings: no input or output "
            "file, and no image."
        )


def _open_link_options(
    parser: argparse.ArgumentParser, args: argparse.Namespace
) -> dict[str, Any]:
    """The figure and replay options `open`'s flags set, as `api.app_link`
    keywords."""
    # An empty value is `render`'s "none", which a link has no spelling for:
    # it would keep the app's own instead.
    for flag, key in (
        ("--highlight-column", "highlight_column"),
        ("--word-hover-measure", "word_hover_measure"),
    ):
        if getattr(args, key) == "":
            parser.error(
                f"{flag} '': a link can't say none, so the app would keep its "
                "own. Choose it in the app."
            )
    options = _figure_overrides(args)
    options.update(_animation_only(args))
    if args.fixation_index_range:
        options["fixation_index_range"] = _parse_fixation_index_range(
            args.fixation_index_range
        )
    for name in ("illustration_label", "playback_speed", "autoplay"):
        if (value := getattr(args, name)) is not None:
            options[name] = value
    return options


def _warn_unsaved_dataset(name: str) -> None:
    """Say so when no dataset saved on this computer is called ``name`` and the
    app has none itself: it would open on a missing one."""
    from . import api
    from .dataio import persistence
    from .figures.view_links import builtin_source_params

    if builtin_source_params(name.strip(), persistence.stored_dataset_aliases()):
        return
    wanted = name.strip().casefold()
    try:
        saved = {str(row["name"]).casefold() for row in api.cache_status()["datasets"]}
    except (OSError, ValueError, KeyError):
        saved = None
    if saved is not None and wanted not in saved:
        print(
            f"No dataset named {name.strip()!r} is saved on this computer, so "
            "the app will say it is missing. Add it with `scanpath-studio add` "
            "(`scanpath-studio cache` lists the saved ones).",
            file=sys.stderr,
        )


#: render's figure flags `export` takes in its input group, as render spells them.
_EXPORT_INPUT_FLAGS = (
    "raw_gaze",
    "raw_gaze_schema",
    "sample_raw_gaze",
    "canvas",
    "font_size",
    "font_family",
)
#: render's figure flags `export` has no use for: an HTML replay's autoplay, one
#: file's size and text (a bundle has its own), the stimulus image given as a
#: file, and the experimental drift correction, which the bundle takes from the
#: app's panel alone.
_EXPORT_SKIPPED_FLAGS = frozenset(
    {
        "autoplay",
        "caption",
        "compact_png",
        "dpi",
        "drift_connectors",
        "drift_correction",
        "fixation_index_range",
        *SELECTION_STATE_KEYS,
        "height",
        "print_code",
        "print_code_explicit",
        "proof_width_mm",
        "scale",
        "separable_layers",
        "stimulus_image",
        "stimulus_image_origin",
        "stimulus_image_size",
        "title",
        "width",
        "width_in",
        "width_mm",
    }
)
#: render's flags whose job a bundle flag does under another name.
_EXPORT_RENAMED_FLAGS = {
    "--title": "--title-pattern",
    "--caption": "--caption-pattern",
    "--screen": "--screens",
    "--scale": "--png-scale",
    "--width-in": "--width-mm",
}


def _export_tables() -> dict[str, str]:
    """``--tables``' words, as `ExportOptions` fields: the app's computed
    measures only while they are enabled."""
    return {
        word: field
        for word, field in TABLE_FIELDS.items()
        if word != "computed-measures" or _computed_measures_on()
    }


def _export_parser() -> argparse.ArgumentParser:
    """The `export` parser: its input and bundle flags, and `render`'s figure
    flags as they are (its own argparse actions, as `open` takes them)."""
    parser = _ShortErrorParser(
        prog="scanpath-studio export",
        allow_abbrev=False,
        description="Write many trials' figures, replay videos and tables into "
        "one ZIP, the bundle the app's Export → Export bundle builds. Same as "
        "api.export_bundle. HTML figures need nothing else; PNG, SVG, PDF, TIFF, "
        "MP4 and GIF need Chrome, Chromium or Edge, or run `plotly_get_chrome -y` "
        "once.",
    )
    _export_bundle_flags(parser)
    src = parser.add_argument_group(
        "input (the sample data or your own tables, as for render)"
    )
    src.add_argument("--sample", action="store_true", help="Use the sample data.")
    src.add_argument(
        "--words", metavar="PATH", nargs="+", help="The Words table(s), as for render."
    )
    src.add_argument(
        "--fixations",
        metavar="PATH",
        nargs="+",
        help="The Fixations table(s), as for render.",
    )
    _add_schema_flags(src)
    _export_metadata_flags(src)
    render = _render_parser()
    by_dest = {action.dest: action for action in render._actions}
    for dest in ("image_root", "image_pattern", "eye"):
        src._add_action(by_dest[dest])
    (viz,) = (
        g for g in render._action_groups if (g.title or "").startswith("visualization")
    )
    figure = parser.add_argument_group(
        "figure (the flags render takes, spelled the same; see `scanpath-studio "
        "render --help`)"
    )
    for action in viz._group_actions:
        if action.dest in _EXPORT_INPUT_FLAGS:
            src._add_action(action)
        elif action.dest not in _EXPORT_SKIPPED_FLAGS:
            figure._add_action(action)
    taken = {flag for action in parser._actions for flag in action.option_strings}
    bundle_dests = {action.dest for action in parser._actions}
    parser.set_defaults(
        # The skipped flags stay in the namespace at render's defaults, so
        # `_figure_overrides` reads them as not given. A bundle flag of the same
        # name (`--dpi`) keeps the bundle's own default.
        **{
            action.dest: action.default
            for action in viz._group_actions
            if action.dest in _EXPORT_SKIPPED_FLAGS - bundle_dests
        },
        # render's other inputs, which `_snippet_source_with_inputs` reads.
        **dict.fromkeys(
            ("authoring", "multipleye", "settings", *(c.key for c in CORPORA))
        ),
        _render_only=sorted(
            flag
            for action in render._actions
            for flag in action.option_strings
            if flag not in taken
        ),
    )
    return parser


def _export_bundle_flags(parser: argparse.ArgumentParser) -> None:
    """`export`'s bundle flags: the choices of the app's Export bundle."""
    # Through `api`, which quiets Streamlit's warnings for a script with no app.
    from .api import ExportOptions

    defaults = ExportOptions()
    default_pattern, default_dpi = defaults.path_pattern, defaults.dpi

    parser.add_argument(
        "-o", "--output", required=True, metavar="PATH", help="The .zip to write."
    )
    parser.add_argument(
        "--formats",
        default="png,svg",
        metavar="LIST",
        help="The file formats of each trial's figure (png, tiff, svg, pdf, html) "
        "and of a video of its replay (mp4, gif), comma-separated, or none "
        "(default: png,svg). The replay takes render's --animate flags, such as "
        "--playback-speed and --trail-fixations.",
    )
    parser.add_argument(
        "--tables",
        metavar="LIST",
        help=f"The tables, comma-separated: {', '.join(_export_tables())} "
        "(default: none).",
    )
    parser.add_argument(
        "--table-format",
        choices=TABLE_FORMATS,
        default="csv",
        help="The tables' file format (default: csv).",
    )
    parser.add_argument(
        "--combine-trials",
        action="store_true",
        help="Write each table once under aggregate/, every trial in it, instead "
        "of one file per trial.",
    )
    parser.add_argument(
        "--separable-layers",
        action="store_true",
        help="Also write each figure's layers as separate files under layers/.",
    )
    parser.add_argument(
        "--no-settings-file",
        dest="include_plot_config",
        action="store_false",
        help="Leave out each figure's settings file, plot_config.json.",
    )
    parser.add_argument(
        "--annotations",
        metavar="FILE",
        help="An annotations.json (or CSV) to write into the bundle, for the "
        "exported trials. The fixations and word-measures tables then say which "
        "of their rows are flagged and tagged, and the figures can highlight "
        "them (--fixation-flags flagged=…, --highlight-column annotation_tags).",
    )
    scope = parser.add_argument_group(
        "trials (every trial by default; the app's Trials to include)"
    )
    scope.add_argument("-p", "--participant", help="Only this participant's trials.")
    scope.add_argument(
        "-t", "--trial", help="Only this trial of the participant -p names."
    )
    scope.add_argument("--text", help="Only the readings of this text.")
    scope.add_argument(
        "--trials",
        action="extend",
        nargs="+",
        metavar="PARTICIPANT:TRIAL",
        help="Only these trials, each its participant and trial IDs with a colon "
        "between them (a colon inside the participant ID is written '\\:').",
    )
    scope.add_argument(
        "--screens",
        metavar="LIST",
        help="Only these screens of a multipart trial, comma-separated screen "
        "IDs (e.g. Paragraph).",
    )
    names = parser.add_argument_group("file names, title and caption")
    names.add_argument(
        "--path-pattern",
        default=default_pattern,
        help="Where each file goes in the ZIP, with {artifact}.{ext} and the "
        f"trial's fields (default: {default_pattern}).",
    )
    names.add_argument(
        "--title-pattern",
        default="",
        help="A title drawn on each figure, e.g. '{participant_id} · {trial_id}'.",
    )
    names.add_argument("--caption-pattern", default="", help="A caption, likewise.")
    names.add_argument(
        "--dataset-name",
        help="What {dataset_name} stands for, and the dataset README.md names "
        f"(default: with --sample, {SAMPLE_DATA_NAME!r}, which also "
        "cites its corpus).",
    )
    size = parser.add_argument_group("image files")
    size.add_argument(
        "--png-scale",
        type=int,
        choices=range(1, 5),
        default=defaults.png_scale,
        metavar="N",
        help=f"The PNG and TIFF scale factor, 1 to 4 (default: {defaults.png_scale}).",
    )
    size.add_argument(
        "--width-mm",
        dest="width_mm",
        type=_bounded(float, 1, 1000),
        metavar="MM",
        help="Size every figure to this print width, in place of --png-scale.",
    )
    size.add_argument(
        "--dpi",
        dest="dpi",
        type=_bounded(int, 50, 1200),
        default=default_dpi,
        metavar="N",
        help=f"The PNG and TIFF resolution at --width-mm (default: {default_dpi}).",
    )
    size.add_argument(
        "--compact-png",
        action="store_true",
        help="Compress PNG files losslessly: smaller files, a slower build.",
    )
    size.add_argument(
        "--html-self-contained",
        action="store_true",
        help="Embed the plotting library in each HTML figure, so it opens "
        "offline (about 4.8 MB more each).",
    )
    size.add_argument(
        "--video-scale",
        type=_bounded(float, *VIDEO_SCALE_BOUNDS),
        default=defaults.video_scale,
        metavar="X",
        help="The MP4 and GIF size against the replay's size on screen, "
        f"{VIDEO_SCALE_BOUNDS[0]:g} to {VIDEO_SCALE_BOUNDS[1]:g} "
        f"(default: {defaults.video_scale:g}).",
    )
    code = parser.add_argument_group("code")
    code.add_argument(
        "--print-code",
        choices=["python", "cli", "both"],
        metavar="FLAVOR",
        help="Print the Python or CLI code that writes this bundle (python, cli "
        "or both), then write it as usual.",
    )
    code.add_argument(
        "--print-code-explicit",
        action="store_true",
        help="With --print-code: write every option, including the ones at their "
        "defaults.",
    )


def _bounded(
    kind: type[int | float], low: float, high: float
) -> Callable[[str], float]:
    """An argparse ``type=`` for a number of ``kind`` from ``low`` to ``high``,
    the bounds the app's Export bundle panel sets."""

    def read(value: str) -> float:
        try:
            number = kind(value)
        except ValueError:
            raise argparse.ArgumentTypeError(
                f"expected a number, got {value!r}"
            ) from None
        if not low <= number <= high:
            raise argparse.ArgumentTypeError(f"{value} is not {low:g} to {high:g}")
        return number

    return read


def _export_metadata_flags(group: argparse._ArgumentGroup) -> None:
    """`export`'s metadata tables, and the fields of each the bundle keeps."""
    for grain, row in (
        ("participant", "one row per participant"),
        ("trial", "one row per trial"),
        ("text", "one row per text"),
    ):
        group.add_argument(
            f"--{grain}-metadata",
            metavar="FILE",
            nargs="+",
            help=f"A {grain} metadata table, {row}, written under metadata/. Its "
            f"fields can be named in the patterns, as {{{grain}s.FIELD}}.",
        )
        group.add_argument(
            f"--{grain}-metadata-fields",
            metavar="LIST",
            help=f"The --{grain}-metadata fields to write, comma-separated "
            "(default: all of them; '' for none).",
        )
    group.add_argument(
        "--trial-metadata-participant-column",
        "--trial-metadata-reader-column",
        dest="trial_metadata_reader_column",
        metavar="COLUMN",
        help="Key the --trial-metadata table by participant and trial, with this "
        "column as the participant ID, as for render.",
    )


def _export_options(args: argparse.Namespace) -> ExportOptions:
    """The bundle `export`'s flags ask for."""
    from .figures.export import (
        AllTrials,
        ExportOptions,
        OneParticipant,
        OneText,
        OneTrial,
        SomeTrials,
    )

    if args.trial and not args.participant:
        raise SystemExit("-t/--trial names a trial of one participant: pass -p too.")
    if args.text and args.participant:
        raise SystemExit("--text and -p/--participant pick trials two ways: pass one.")
    if args.trials and (args.text or args.participant):
        raise SystemExit("--trials picks the trials alone: leave out -p and --text.")
    scope = (
        SomeTrials(_listed_trials(args.trials))
        if args.trials
        else OneText(args.text)
        if args.text
        else OneTrial(args.participant, args.trial)
        if args.trial
        else OneParticipant(args.participant)
        if args.participant
        else AllTrials()
    )
    return ExportOptions(
        **_export_choices(args.formats, FORMAT_FIELDS, "--formats"),
        **_export_choices(args.tables or "", _export_tables(), "--tables"),
        include_annotations=args.annotations is not None,
        include_plot_config=args.include_plot_config,
        combine_trials=args.combine_trials,
        separable_layers=args.separable_layers,
        table_format=args.table_format,
        png_scale=args.png_scale,
        path_pattern=args.path_pattern,
        title_pattern=args.title_pattern,
        caption_pattern=args.caption_pattern,
        dataset_name=(
            args.dataset_name
            if args.dataset_name is not None
            else SAMPLE_DATA_NAME
            if args.sample
            else ""
        ),
        metadata_fields=_field_list(args.participant_metadata_fields),
        trial_metadata_fields=_field_list(args.trial_metadata_fields),
        text_metadata_fields=_field_list(args.text_metadata_fields),
        html_self_contained=args.html_self_contained,
        scope=scope,
        screens=_parse_screen_list(args.screens),
        compact_png=args.compact_png,
        width_mm=args.width_mm,
        dpi=args.dpi,
        video_scale=args.video_scale,
        video_frame_cap=args.frame_cap,
    )


def _listed_trials(values: list[str]) -> tuple[tuple[str, str], ...]:
    """``--trials``' ``PARTICIPANT:TRIAL`` values as id pairs."""
    pairs = []
    for value in values:
        pair = parse_compare_value(value)
        if pair is None:
            raise SystemExit(f"--trials expects PARTICIPANT:TRIAL, got {value!r}.")
        pairs.append(pair)
    return tuple(pairs)


def _export_choices(value: str, fields: Mapping[str, str], flag: str) -> dict[str, Any]:
    """A comma-separated ``--formats`` / ``--tables`` as `ExportOptions`
    switches, every one of ``fields`` on or off."""
    words = {part.strip().lower() for part in value.split(",") if part.strip()}
    words.discard("none")
    unknown = sorted(words - set(fields))
    if unknown:
        raise SystemExit(
            f"{flag}: unknown {', '.join(unknown)}; choose from {', '.join(fields)}."
        )
    return {field: word in words for word, field in fields.items()}


def _field_list(value: str | None) -> tuple[str, ...] | None:
    """A ``--*-metadata-fields`` list: ``None`` (every field) when not given."""
    if value is None:
        return None
    return tuple(part.strip() for part in value.split(",") if part.strip())


def _use_sample_gaze(args: argparse.Namespace) -> bool:
    """The explicit demo table, or the demo samples requested by a visible raw-gaze layer."""
    return cast("bool", args.sample_raw_gaze) or bool(
        args.sample and args.show_raw_gaze and not args.raw_gaze
    )


def _any_raw_gaze(args: argparse.Namespace) -> bool:
    """Whether the input has raw gaze to draw: a table, or the sample data's own."""
    return bool(args.raw_gaze or args.sample_raw_gaze)


def _check_bundled_raw_gaze(args: argparse.Namespace) -> None:
    """``--sample-raw-gaze`` needs the sample data as the input, and no other
    raw gaze table."""
    if not args.sample_raw_gaze:
        return
    if not args.sample:
        raise SystemExit(
            "--sample-raw-gaze draws the raw gaze that comes with --sample; it "
            "needs --sample. Pass your own table with --raw-gaze PATH."
        )
    if args.raw_gaze:
        raise SystemExit("Pass --raw-gaze PATH or --sample-raw-gaze, not both.")


def _load_raw_gaze_input(
    args: argparse.Namespace, schema: dict[str, object] | None
) -> pd.DataFrame:
    """The raw gaze `_any_raw_gaze` found: the sample data's own, or the table."""
    from . import api

    try:
        if args.sample_raw_gaze:
            return api.load_sample_raw_gaze()
        return api.load_raw_gaze(
            args.raw_gaze,
            raw_gaze_schema=schema,
            derive=args.derive,
            screen_size=_screen_size(args),
            setup_file=args.setup_file,
            **_file_format_options(args),
        )
    except (ValueError, OSError) as exc:
        raise SystemExit("--raw-gaze: " + _load_error_message(exc)) from exc


def _export_frames(
    args: argparse.Namespace,
) -> tuple[pd.DataFrame | None, pd.DataFrame | None, pd.DataFrame | None]:
    """``(words, fixations, raw_gaze)`` as `export`'s input flags load them."""
    from . import api

    own_tables = bool(args.words or args.fixations)
    if args.sample == own_tables and (args.sample or not args.raw_gaze):
        raise SystemExit(
            "Provide one input: --sample, or your own tables (--words "
            "and/or --fixations; --raw-gaze alone for raw gaze only)."
        )
    if args.sample_raw_gaze and not args.sample:
        raise SystemExit("--sample-raw-gaze needs --sample.")
    _refuse_sample_derive(args)
    words = fixations = None
    try:
        if args.sample:
            words, fixations = api.load_sample_data()
        elif args.words or args.fixations:
            words, fixations = api.load_scanpath_data(
                args.words,
                args.fixations,
                word_schema=_parse_schema_arg(args.word_schema, "--word-schema"),
                fixation_schema=_parse_schema_arg(
                    args.fixation_schema, "--fixation-schema"
                ),
                image_root=args.image_root,
                image_pattern=args.image_pattern,
                keep_columns=args.keep_columns,
                derive=args.derive,
                screen_size=_screen_size(args),
                merge_character_boxes=args.merge_character_boxes,
                setup_file=args.setup_file,
                **_file_format_options(args),
            )
        if args.image_root and args.sample:
            words, fixations = api.attach_stimulus_images(
                words, fixations, args.image_root, args.image_pattern
            )
    except (ValueError, OSError) as exc:
        raise SystemExit(_load_error_message(exc)) from exc
    raw_gaze = None
    if _any_raw_gaze(args):
        schema = _parse_schema_arg(args.raw_gaze_schema, "--raw-gaze-schema")
        raw_gaze = _load_raw_gaze_input(args, schema)
    return (words, *_eye_tables(args, fixations, raw_gaze))


def _export_metadata(
    args: argparse.Namespace, *frames: pd.DataFrame | None
) -> list[Any]:
    """The metadata tables `export`'s flags name, checked against every
    reading the tables hold."""
    from . import api
    from .dataio import metadata as _metadata

    readings = _metadata.recording_keys(
        *(None if frame is None else _cn.to_canonical_frame(frame) for frame in frames)
    )
    if args.trial_metadata_reader_column and not args.trial_metadata:
        raise SystemExit(
            "--trial-metadata-participant-column needs --trial-metadata: it names "
            "a column in that table."
        )
    for grain in ("participant", "trial", "text"):
        if getattr(args, f"{grain}_metadata_fields") is not None and not getattr(
            args, f"{grain}_metadata"
        ):
            raise SystemExit(
                f"--{grain}-metadata-fields needs --{grain}-metadata: it names "
                "fields of that table."
            )
    loaders = {
        "participant": lambda path: api.load_participant_metadata(
            path, participants=readings
        ),
        "trial": lambda path: api.load_trial_metadata(
            path,
            participant_column=args.trial_metadata_reader_column,
            trials=readings,
        ),
        "text": lambda path: api.load_text_metadata(path, texts=readings),
    }
    tables = []
    for grain, load in loaders.items():
        path = getattr(args, f"{grain}_metadata")
        if path:
            try:
                tables.append(load(path))
            except (ValueError, OSError) as exc:
                raise SystemExit(f"--{grain}-metadata: {exc}") from exc
    return tables


def export(argv: list[str]) -> None:
    """Write an export bundle (`api.export_bundle`)."""
    import warnings

    parser = _export_parser()
    given = [word.split("=")[0] for word in argv if word.startswith("-")]
    render_only = parser.get_default("_render_only")
    refused = [flag for flag in given if flag in render_only]
    if refused:
        hints = [
            f"{_EXPORT_RENAMED_FLAGS[flag]} for {flag}"
            for flag in refused
            if flag in _EXPORT_RENAMED_FLAGS
        ]
        parser.error(
            f"{', '.join(refused)}: render's, not export's. A bundle draws one "
            "trial at a time and names its own files, titles and sizes"
            + (f"; use {', '.join(hints)}." if hints else ".")
        )
    args = parser.parse_args(argv)
    if not args.output.lower().endswith(".zip"):
        parser.error("-o/--output is the bundle's .zip file.")
    options = _export_options(args)
    args.sample_raw_gaze = _use_sample_gaze(args)
    words, fixations, raw_gaze = _export_frames(args)
    metadata = _export_metadata(args, words, fixations, raw_gaze)

    from . import api

    if args.print_code:
        described = options
        if raw_gaze is None and options.include_raw_gaze:
            # The table asked for has nothing to list. A bundle of it alone
            # still names it, as `export_bundle` refuses to write nothing.
            without = replace(options, include_raw_gaze=False)
            if without.writes_anything():
                described = without
        shows_samples = raw_gaze is not None and (
            not args.illustration or api.illustration_shows_raw_gaze(fixations)
        )
        _print_bundle_code(
            args,
            described,
            loads_samples=raw_gaze is not None,
            shows_samples=shows_samples,
        )
    with warnings.catch_warnings():
        # Failed figures end the command with an error, once the bundle that
        # lists them is written.
        warnings.simplefilter("error", api._BundleFailureWarning)
        try:
            path = api.export_bundle(
                words,
                fixations,
                args.output,
                options=options,
                raw_gaze=raw_gaze,
                canvas_size=_parse_canvas(args.canvas) or _setup_canvas(args),
                base_font_size=args.font_size or 16,
                font_family=args.font_family,
                metadata=metadata,
                annotations=args.annotations,
                illustration=args.illustration,
                illustration_label=str(args.illustration_label or "auto").lower(),
                playback_speed=args.playback_speed,
                **_figure_overrides(args),
                **_animation_only(args),
            )
        except (TypeError, ValueError, OSError, api._BundleFailureWarning) as exc:
            raise SystemExit(str(exc)) from exc
    print(f"Wrote {path}", file=sys.stderr)


def _print_bundle_code(
    args: argparse.Namespace,
    options: ExportOptions,
    *,
    loads_samples: bool,
    shows_samples: bool,
) -> None:
    """Print the code that writes the bundle this invocation writes, from the
    options and the figure settings it hands to `api.export_bundle`.

    ``loads_samples`` says whether it read a raw-gaze table, and
    ``shows_samples`` whether the figures draw it when no flag says so."""
    from .dataio.metadata import Grain
    from .figures import bundle_snippet
    from .figures import code_snippet as cs

    settings = {
        **figure_options("static"),
        "show_raw_gaze": shows_samples,
        **expand_palette(_figure_overrides(args)),
        **_animation_only(args),
    }
    state = cs.ViewRequest(
        settings=settings,
        playback_speed=args.playback_speed,
        canvas=_parse_canvas(args.canvas) or _setup_canvas(args),
        base_font_size=args.font_size or 16,
        font_family=args.font_family or "",
        font_named=args.font_family is not None,
        eye=_named_eye(args.eye),
        illustration_label=str(args.illustration_label or "auto").lower(),
    )
    files = bundle_snippet.BundleFiles(
        metadata={
            grain: bundle_snippet.MetadataFile(
                tuple(paths),
                participant_column=args.trial_metadata_reader_column
                if grain is Grain.TRIAL
                else None,
            )
            for grain in Grain
            if (paths := getattr(args, f"{grain}_metadata"))
        },
        annotations=args.annotations,
        samples=loads_samples,
    )
    code = bundle_snippet.bundle_code(
        _snippet_source_with_inputs(args),
        state,
        options,
        files,
        explicit=args.print_code_explicit,
        output=args.output,
    )
    _print_code_blocks(args.print_code, code, command="export")


def _annotations_parser() -> argparse.ArgumentParser:
    """The `annotations` parser (see `_analyze_parser`)."""
    parser = _ShortErrorParser(
        prog="scanpath-studio annotations",
        description="Read or write the stars, tags, notes and flagged "
        "fixations and words saved on a "
        "dataset, one you added or a built-in or public one such as 'Sample "
        "data', without opening the app. Same as "
        "api.read_annotations and api.write_annotations.",
    )
    commands = parser.add_subparsers(dest="action", metavar="{export,import}")
    commands.required = True
    export = commands.add_parser(
        "export",
        prog="scanpath-studio annotations export",
        help="write a dataset's annotations to a file",
        description="Write a dataset's annotations to a file: .json is the "
        "file the app's Data Management → Annotations → Export saves, with "
        "every annotation; .csv the table --table names, with one row per "
        "annotated trial, fixation or word (tags separated by ';').",
    )
    export.add_argument(
        "name", help="The name the dataset list shows (case does not matter)."
    )
    export.add_argument(
        "-o",
        "--output",
        required=True,
        type=Path,
        metavar="FILE",
        help="The file to write, .json or .csv.",
    )
    export.add_argument(
        "--table",
        choices=("trials", "fixations", "words"),
        help="What a .csv lists: the annotated trials (the default), or the "
        "flagged and tagged fixations or words. A .json always holds all three.",
    )
    import_ = commands.add_parser(
        "import",
        prog="scanpath-studio annotations import",
        help="save annotations from a file on a dataset",
        description="Save annotations from a file on a dataset: the app's "
        "exported .json, or a .csv with participant_id, trial_id, optional "
        "screen_id, and any of star, tags (separated by ';') and note. A "
        ".csv with a fixation_id column (and optional eye), or else a word_id "
        "one, annotates those fixations or words, with flagged and tags. Tags are "
        "added to the ones already there, and a star, note or flag given "
        "replaces its own. What the dataset does not have is listed and "
        "left out. An app already open shows them once its tab is reloaded.",
    )
    import_.add_argument(
        "name", help="The name the dataset list shows (case does not matter)."
    )
    import_.add_argument("file", type=Path, help="The .json or .csv file to read.")
    import_.add_argument(
        "--replace",
        action="store_true",
        help="Make the dataset's annotations exactly the file's, instead of "
        "adding the file's to them; a .csv replaces only its own kind (trials, "
        "fixations or words). Refused when nothing the file names "
        "is in the dataset, so a file made for another dataset deletes nothing.",
    )
    return parser


def _annotations_action_parser(action: str) -> argparse.ArgumentParser:
    """The parser of one `annotations` action, ``export`` or ``import``."""
    commands = next(
        a
        for a in _annotations_parser()._actions
        if isinstance(a, argparse._SubParsersAction)
    )
    return cast("argparse.ArgumentParser", commands.choices[action])


def _write_annotations_file(
    name: str, path: Path, table: str | None
) -> tuple[str, str]:
    """Write ``name``'s annotations to ``path``: ``(what was written, the
    dataset's shown name)``."""
    import scanpath_studio.dataio.annotations as annotations_mod

    from . import api
    from .dataio import persistence

    shown, store, multipart = persistence.stored_annotations(name)
    if path.suffix.lower() == ".json":
        if table is not None:
            raise ValueError("--table is for a .csv file; a .json holds every table.")
        text = annotations_mod.serialize(store, dataset=shown)
        count, noun = len(store), "reading"
    else:
        table = table or annotations_mod.TRIALS
        frame = (
            annotations_mod.store_to_frame(store, screens=multipart)
            if table == annotations_mod.TRIALS
            else api.read_annotations(name, table)
        )
        text = annotations_mod.frame_csv(frame)
        count = len(frame)
        noun = "reading" if table == annotations_mod.TRIALS else table.removesuffix("s")
    path.write_text(text, encoding="utf-8")
    return f"{count} annotated {noun}{'' if count == 1 else 's'}", shown


def _print_left_out(items: pd.DataFrame) -> None:
    """List the fixations and words a file annotates that the dataset lacks."""
    if items.empty:
        return
    one = len(items) == 1
    print(
        f"{len(items)} fixation{'' if one else 's'} or word{'' if one else 's'} "
        f"{'is' if one else 'are'} not in the dataset and "
        f"{'was' if one else 'were'} left out:"
    )
    for row in items.head(10).itertuples(index=False):
        screen = f" / screen {row.screen_id}" if isinstance(row.screen_id, str) else ""
        what = (
            f"fixation {row.fixation_id}"
            if isinstance(row.fixation_id, str)
            else f"word {row.word_id}"
        )
        print(f"  {row.participant_id} / {row.trial_id}{screen} / {what}")
    if len(items) > 10:
        print(f"  … and {len(items) - 10} more")


def annotations(argv: list[str]) -> None:
    """Export or import a saved dataset's annotations (`api.read_annotations`,
    `api.write_annotations`)."""
    args = _annotations_parser().parse_args(argv)

    from . import api

    if args.action == "export":
        suffix = args.output.suffix.lower()
        if suffix not in (".json", ".csv"):
            raise SystemExit(
                f"Can't write {args.output.name!r}: name a .json or .csv file."
            )
        try:
            written, shown = _write_annotations_file(args.name, args.output, args.table)
        except (LookupError, ValueError, OSError) as exc:
            raise SystemExit(str(exc)) from exc
        print(f"Wrote {written} of {shown!r} to {args.output}.")
        return

    try:
        result = api.write_annotations(
            args.name, args.file, mode="replace" if args.replace else "merge"
        )
    except (RuntimeError, LookupError, ValueError, OSError) as exc:
        raise SystemExit(f"Nothing imported: {exc}") from exc
    print(
        f"Saved annotations on {result.written} "
        f"reading{'' if result.written == 1 else 's'} of {result.dataset!r}; "
        f"{result.annotated} {'is' if result.annotated == 1 else 'are'} annotated now."
    )
    if len(result.unknown):
        shown_rows = result.unknown.head(10)
        one = len(result.unknown) == 1
        print(
            f"{len(result.unknown)} reading{' is' if one else 's are'} not in the "
            f"dataset and {'was' if one else 'were'} left out:"
        )
        for row in shown_rows.itertuples(index=False):
            screen = (
                f" / screen {row.screen_id}" if isinstance(row.screen_id, str) else ""
            )
            print(f"  {row.participant_id} / {row.trial_id}{screen}")
        if len(result.unknown) > len(shown_rows):
            print(f"  … and {len(result.unknown) - len(shown_rows)} more")
    _print_left_out(result.unknown_items)
    print("If the app is already open, reload its browser tab to see them.")


def _cache_parser() -> argparse.ArgumentParser:
    """The `cache` parser (see `_analyze_parser`)."""
    parser = _ShortErrorParser(
        prog="scanpath-studio cache",
        description="Show what a local run has saved on this computer "
        "(uploaded datasets, with a compressed copy of the files a dataset was "
        "added from where it keeps one, column mappings, view settings, saved "
        "designs, metadata tables and annotations) and where, or delete it. A hosted "
        "app saves nothing by default. Set SCANPATH_STUDIO_STATE_DIR to keep "
        "it in another folder.",
    )
    parser.add_argument(
        "--path", action="store_true", help="Print the cache folder and exit."
    )
    parser.add_argument("--json", action="store_true", help="Print the status as JSON.")
    parser.add_argument(
        "--clear", action="store_true", help="Delete the recovery cache."
    )
    return parser


def _count(n: int, noun: str) -> str:
    """``"1 setting"``, ``"205 settings"``, ``"no settings"``."""
    if not n:
        return f"no {noun}s"
    return f"{n:,} {noun}" + ("" if n == 1 else "s")


def cache(argv: list[str]) -> None:
    """Inspect or clear the on-device recovery cache.

    The terminal counterpart of the app's 🗂️ Data Management → *Dataset library*
    section, so the storage a local run creates can be found, measured and deleted without
    launching the app (or after closing it).
    """
    args = _cache_parser().parse_args(argv)
    # `api` quiets Streamlit's bare-mode "No runtime found" cache warnings at
    # import, and must be imported before `persistence` pulls in `data`, whose
    # decorators fire them.
    from . import api  # noqa: F401
    from .dataio.persistence import PERSIST_ENV_VAR, cache_status, clear_local_state
    from .dataio.persistence import human_size as _human_size

    # A local run is what this cache belongs to, so report enablement for one
    # (the env override still wins) rather than for the CLI process itself.
    status = cache_status(url="http://localhost")
    if args.path:
        print(status["directory"])
        return
    if args.clear:
        existed = status["exists"]
        clear_local_state()
        print(
            f"Cleared {status['directory']}"
            if existed
            else f"Nothing stored in {status['directory']}"
        )
        return
    if args.json:
        print(json.dumps(status, indent=2))
        return

    print(f"Folder:  {status['directory']}")
    print(
        "Saving:  "
        + ("enabled" if status["enabled"] else "disabled")
        + (f" ({PERSIST_ENV_VAR}={status['override']})" if status["override"] else "")
        + " for local runs"
    )
    if not status["exists"]:
        print("Stored:  nothing")
        return
    if not status["readable"]:
        print(
            "Stored:  unreadable (wrong schema or incomplete) — the app opens "
            "without it and leaves it as it is"
        )
        print(f"Size:    {_human_size(status['bytes'])}")
        return
    datasets = [entry["name"] for entry in status["datasets"]]
    print(
        f"Stored:  {_count(len(datasets), 'dataset')}: {', '.join(datasets)}"
        if datasets
        else "Stored:  no datasets"
    )
    # rows is None for a cache written before the manifest carried row counts
    # (the app backfills it on its next save) — don't print a false 0.
    rows = (
        _count(status["rows"], "row") if status["rows"] is not None else "rows unknown"
    )
    print(
        f"         {rows} · {_count(status['annotations'], 'annotated trial')} · "
        f"{_count(status['designs'], 'saved design')} · "
        # The attached metadata tables, the panel's own count.
        f"{_count(status.get('metadata', 0), 'metadata table')} · "
        f"{_count(status['settings'], 'setting')}"
    )
    # A stored dataset the app cannot restore (a file gone, an entry damaged):
    # the app holds it back, restores the rest, and keeps it in the cache.
    for entry in status.get("damaged") or []:
        print(f"Damaged: {entry['name']} — {entry['reason']} (kept; not restored)")
    if status.get("damaged_metadata"):
        print(
            f"Damaged: metadata tables — {status['damaged_metadata']} "
            "(kept; not restored)"
        )
    print(f"Size:    {_human_size(status['bytes'])}")
    print(f"Written: {status['saved_at']}")
    print("Delete with `scanpath-studio cache --clear`.")


def _version_parser() -> argparse.ArgumentParser:
    """The `version` parser (see `_analyze_parser`)."""
    parser = _ShortErrorParser(
        prog="scanpath-studio version",
        description="Show which build of Scanpath Studio this is and how it was "
        "installed. With --check, also ask GitHub whether a newer release is out "
        "and how to update. Only --check uses the network.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Ask GitHub for the latest release and say how to update this install.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=5.0,
        metavar="SECONDS",
        help="How long to wait for GitHub, in seconds (default: 5).",
    )
    return parser


def version(argv: list[str]) -> None:
    """Print which build this is, and with ``--check`` whether a newer release is out.

    The terminal counterpart of Help → About & citation and ``api.check_for_updates``.
    Exits 1 only when the check itself could not be made.
    """
    args = _version_parser().parse_args(argv)
    from .shared.build_info import version_report

    print(version_report())
    if not args.check:
        return
    from .shared.updates import check_for_updates

    result = check_for_updates(args.timeout)
    if result.status == "error":
        print(result.message, file=sys.stderr)
        raise SystemExit(1)
    print()
    print(result.message)
    if result.command:
        print(f"Update:     {result.command}")
    if result.download is not None:
        print(f"Download:   {result.download.url}")
    if result.status == "update_available" and result.latest is not None:
        print(f"What's new: {result.latest.url}")


def _cite_parser() -> argparse.ArgumentParser:
    """The `cite` parser (see `_analyze_parser`)."""
    from .dataio.corpora import CITATIONS
    from .shared.citation import FORMATS

    parser = _ShortErrorParser(
        prog="scanpath-studio cite",
        description="Print how to cite Scanpath Studio, and with --corpus the "
        "corpus you used too. Every figure `render` writes also carries the "
        "citation in its file metadata.",
    )
    parser.add_argument(
        "--format",
        choices=FORMATS,
        default="bibtex",
        help="bibtex (default), apa, ris (Zotero, Mendeley, EndNote), csl-json, "
        "or credit: one sentence to paste into a figure caption.",
    )
    parser.add_argument(
        "--corpus",
        choices=tuple(CITATIONS),
        help="Add this public corpus's citation after the software's.",
    )
    return parser


def cite(argv: list[str]) -> None:
    """Print the citation (``api.cite``) in the format asked for."""
    args = _cite_parser().parse_args(argv)
    from .shared.citation import cite as _cite

    print(_cite(args.format, args.corpus))


def _check_parser() -> argparse.ArgumentParser:
    """The `check` parser (see `_analyze_parser`)."""
    parser = _ShortErrorParser(
        prog="scanpath-studio check",
        description="Run the Data Management page's Data checks on your tables "
        "without opening the app. It looks for fixations lasting 0 ms or less "
        "or with an infinite duration or onset, fixations and raw gaze samples "
        "with no finite position, word boxes with no area or no finite "
        "position, and screen sizes that are not finite and positive. It "
        "reports what it finds and changes nothing. The exit status is 0 "
        "whatever it finds; a table that cannot be read is an error.",
    )
    parser.add_argument(
        "--sample",
        action="store_true",
        help="Check the sample data instead of your own tables.",
    )
    parser.add_argument(
        "--words", nargs="+", metavar="PATH", help="Words table(s), as for render."
    )
    parser.add_argument(
        "--fixations",
        nargs="+",
        metavar="PATH",
        help="Fixations table(s), as for render.",
    )
    parser.add_argument(
        "--raw-gaze",
        nargs="+",
        metavar="PATH",
        help="The Raw gaze table, as for render.",
    )
    parser.add_argument(
        "--raw-gaze-schema",
        metavar="JSON",
        help="Column mapping for the --raw-gaze table, replacing "
        "auto-detection, in the form --fixation-schema takes.",
    )
    parser.add_argument(
        "--trial-screens-manifest",
        metavar="PATH",
        help="JSON manifest assigning source rows to ordered screens.",
    )
    output = parser.add_mutually_exclusive_group()
    output.add_argument(
        "--json",
        action="store_true",
        help="Print the findings as JSON (the rows api.check_data_health returns).",
    )
    output.add_argument(
        "--json-report",
        action="store_true",
        help="Include input, eligible and checked row counts beside the findings as JSON.",
    )
    _add_schema_flags(parser)
    return parser


def _row_count_lines(name: str, row: dict[str, Any]) -> list[str]:
    """How many rows of table ``name`` were read, usable and left out, and why."""
    lines: list[str] = []
    label = name.replace("_", " ").capitalize()
    lines.append(
        f"{label}: {row['read']:,} rows read, {row['eligible']:,} eligible, "
        f"{row['checked']:,} checked."
    )
    if not row["read"]:
        lines.append("  The table contained a header and no data rows.")
    if row["blank"]:
        lines.append(f"  Empty rows: {row['blank']:,}.")
    if row["missing_identity"]:
        columns = ", ".join(row["missing_id_columns"])
        lines.append(
            f"  Rows left out for a missing ID in {columns}: {row['missing_identity']:,}."
        )
    if row.get("not_fixations"):
        lines.append(
            f"  Rows left out as not fixations by Event type: {row['not_fixations']:,}."
        )
    if row.get("repeated_samples"):
        lines.append(
            "  Rows left out as further gaze samples of one fixation: "
            f"{row['repeated_samples']:,}."
        )
    if row.get("repeated_rows"):
        lines.append(
            f"  Rows left out as copies of an earlier row: {row['repeated_rows']:,}."
        )
    return lines


def _health_report(
    findings: Sequence[HealthFinding], counts: dict[str, dict[str, Any]]
) -> str:
    """The data-check findings as plain text for a terminal."""
    checked = ", ".join(
        f"{name} {row['checked']:,} rows" for name, row in counts.items()
    )
    if findings:
        lines = [f"Data checks: {_count(len(findings), 'finding')} ({checked})."]
    elif not any(row["checked"] for row in counts.values()):
        lines = ["Data checks: no rows were checked."]
    else:
        lines = [f"Data checks: every check passed ({checked})."]
    for name, row in counts.items():
        lines += _row_count_lines(name, row)
    for f in findings:
        trials = f" in {_count(f.trials, 'trial')}" if f.trials else ""
        label = "note" if f.severity == "note" else "warning"
        lines += [
            "",
            f"[{label}] {f.title} — {f.table}.{'/'.join(f.columns)}: "
            f"{f.rows:,} of {f.total_rows:,} rows{trials}",
        ]
        if f.breakdown:
            kinds = ", ".join(f"{n:,} {k}" for k, n in f.breakdown.items())
            lines.append(f"  by kind: {kinds}")
        for example in f.examples:
            row = ", ".join(f"{k}={v}" for k, v in example.items())
            lines.append(f"  e.g. {row}")
        lines.append(f"  in the app: {f.consequence}")
    return "\n".join(lines)


def check(argv: list[str]) -> None:
    """Run the data-health checks on loaded tables (the Data page's *Data checks*).

    Loads the tables the way ``render`` / ``analyze`` do and prints
    ``api.check_data_health``'s findings. Findings are information, not a
    failure: nothing is dropped from the tables, so the exit status stays 0.
    """
    args = _check_parser().parse_args(argv)
    if args.sample and (args.words or args.fixations or args.raw_gaze):
        raise SystemExit("Pass --sample or your own tables, not both.")
    _refuse_sample_derive(args)
    if not (args.sample or args.words or args.fixations or args.raw_gaze):
        raise SystemExit(
            "Nothing to check: pass --words and/or --fixations (and/or "
            "--raw-gaze), or --sample."
        )
    if args.raw_gaze_schema and not args.raw_gaze:
        raise SystemExit(
            "--raw-gaze-schema maps the --raw-gaze table; pass --raw-gaze too."
        )
    word_schema = _parse_schema_arg(args.word_schema, "--word-schema")
    fixation_schema = _parse_schema_arg(args.fixation_schema, "--fixation-schema")
    raw_gaze_schema = _parse_schema_arg(args.raw_gaze_schema, "--raw-gaze-schema")

    from . import api

    # The findings-only JSON response keeps its established list shape.
    counts = None if args.json else {}
    words, fixations, raw_gaze = _checked_tables(
        args, word_schema, fixation_schema, counts=counts
    )
    if args.raw_gaze:
        try:
            raw_gaze = api.load_raw_gaze(
                args.raw_gaze,
                raw_gaze_schema=raw_gaze_schema,
                derive=args.derive,
                screen_size=_screen_size(args),
                setup_file=args.setup_file,
                **_file_format_options(args),
                _row_counts=counts,
            )
        except (ValueError, OSError) as exc:
            raise SystemExit("--raw-gaze: " + _load_error_message(exc)) from exc

    findings = api._health_findings(words, fixations, raw_gaze)
    if counts is not None:
        for name, frame in (
            ("words", words),
            ("fixations", fixations),
            ("raw_gaze", raw_gaze),
        ):
            if frame is not None:
                counts[name]["checked"] = len(frame)
    _print_check_findings(args, findings, counts)


def _checked_tables(
    args: argparse.Namespace,
    word_schema: dict[str, Any] | None,
    fixation_schema: dict[str, Any] | None,
    *,
    counts: dict[str, dict[str, Any]] | None,
) -> tuple[pd.DataFrame | None, pd.DataFrame | None, pd.DataFrame | None]:
    """The built-in dataset's tables, or the ``--words`` / ``--fixations``
    given, loaded for `check`; ``None`` for a table that was not given.

    ``counts`` collects each table's row counts as it loads."""
    from . import api

    words = fixations = raw_gaze = None
    if args.sample:
        words, fixations, raw_gaze = _input_tables(args)
        words, fixations = api.load_scanpath_data(words, fixations, _row_counts=counts)
        raw_gaze = api.load_raw_gaze(raw_gaze, _row_counts=counts)
    elif args.words or args.fixations:
        manifest = _trial_screens_manifest(args.trial_screens_manifest)
        try:
            words, fixations = api.load_scanpath_data(
                args.words,
                args.fixations,
                word_schema=word_schema,
                fixation_schema=fixation_schema,
                trial_screens_manifest=manifest,
                keep_columns=args.keep_columns,
                derive=args.derive,
                screen_size=_screen_size(args),
                merge_character_boxes=args.merge_character_boxes,
                setup_file=args.setup_file,
                **_file_format_options(args),
                _row_counts=counts,
            )
        except (ValueError, OSError) as exc:
            raise SystemExit(_load_error_message(exc)) from exc
        # A table that was not given loads as an empty canonical frame; it was
        # not checked, so it is not reported as checked.
        if not args.words:
            words = None
        if not args.fixations:
            fixations = None
    return words, fixations, raw_gaze


def _print_check_findings(
    args: argparse.Namespace,
    findings: Sequence[HealthFinding],
    counts: dict[str, dict[str, Any]] | None,
) -> None:
    """The findings as ``--json`` / ``--json-report`` asks, else as text."""
    if args.json or args.json_report:
        records = [finding.to_json_record() for finding in findings]
        report = (
            {"tables": counts, "findings": records} if args.json_report else records
        )
        print(json.dumps(report, indent=2, allow_nan=False, default=str))
        return
    assert counts is not None  # only --json leaves the row counts out
    print(_health_report(findings, counts))


def _publication(argv: list[str]) -> None:
    """``scanpath-studio publication RECIPE -o OUT``: render a figure project
    saved in Prepare figure."""
    from .api import save_publication

    parser = argparse.ArgumentParser(
        prog="scanpath-studio publication",
        description="Render a figure project saved in Prepare figure.",
    )
    parser.add_argument("recipe", type=Path)
    parser.add_argument("-o", "--output", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        save_publication(
            json.loads(args.recipe.read_text(encoding="utf-8")), args.output
        )
    except (ValueError, RuntimeError, OSError) as exc:
        parser.error(str(exc))


def _analyze_command(argv: list[str]) -> None:
    from .shared.constants import EXPERIMENTAL_ENV_VAR

    if not _computed_measures_on():
        raise SystemExit(
            "scanpath-studio: `analyze` is experimental and off by default: the "
            "tables it writes are computed by Scanpath Studio and have not "
            f"been validated yet. Set {EXPERIMENTAL_ENV_VAR}=1 to use it anyway."
        )
    analyze(argv)


def _check_command(argv: list[str]) -> None:
    from .shared.constants import EXPERIMENTAL_ENV_VAR

    if not _data_checks_on():
        raise SystemExit(
            "scanpath-studio: `check` is experimental and off by default. "
            f"Set {EXPERIMENTAL_ENV_VAR}=1 to use it anyway."
        )
    check(argv)


def _import_eyelink_command(argv: list[str]) -> None:
    from .dataio import eyelink

    try:
        eyelink.require_enabled("`import-eyelink`")
    except ValueError as exc:
        print(f"scanpath-studio: {exc}", file=sys.stderr)
        raise SystemExit(2) from None
    import_eyelink(argv)


def _always() -> bool:
    return True


def _computed_measures_on() -> bool:
    # Looked up on each call, so a test that switches the gate is seen.
    from .shared.constants import computed_measures_enabled

    return computed_measures_enabled()


def _data_checks_on() -> bool:
    from .shared.constants import data_checks_enabled

    return data_checks_enabled()


@dataclass(frozen=True, kw_only=True)
class _Command:
    """One subcommand: the word, what runs it, its lines in ``--help``, and
    whether this build offers it (the experimental ones are listed and
    suggested only when they are on)."""

    name: str
    run: Callable[[list[str]], None]
    usage: str
    offered: Callable[[], bool] = _always


#: Every subcommand, in ``--help`` order. `main` dispatches from it, ``--help``
#: is written from it, and a mistyped word is matched against it. Each ``run``
#: looks its function up when called, so a test that replaces one is obeyed.
_COMMANDS: tuple[_Command, ...] = (
    _Command(
        name="run",
        run=lambda argv: launch_app(argv),
        usage="""\
  scanpath-studio run [args…]      same, forwarding args to `streamlit run`
                                   (its --help lists Streamlit's options only)
  scanpath-studio [run] --no-persist
                                   launch without the on-device recovery cache
                                   (this run only; see `cache` below)
  scanpath-studio [run] --download-dir DIR
                                   where Download saves public datasets when
                                   the Data Management page's Download folder is blank""",
    ),
    _Command(
        name="render",
        run=lambda argv: render(argv),
        usage="""\
  scanpath-studio render …         render one trial to .html/.png/.svg/.pdf,
                                   or its replay to .gif/.mp4
                                   (see `scanpath-studio render --help`)""",
    ),
    _Command(
        name="export",
        run=lambda argv: export(argv),
        usage="""\
  scanpath-studio export …         write many trials' figures and tables to one
                                   ZIP, as the app's Export bundle""",
    ),
    _Command(
        name="analyze",
        run=_analyze_command,
        usage="  scanpath-studio analyze …        export preprocessing + the full "
        "measure family",
        offered=_computed_measures_on,
    ),
    _Command(
        name="draft",
        run=lambda argv: draft(argv),
        usage="""\
  scanpath-studio draft --sample PARTICIPANT TRIAL
                                   write a Sample data reading as a drawing
                                   draft, for `render --authoring` or the app""",
    ),
    _Command(
        name="texts",
        run=lambda argv: texts(argv),
        usage="""\
  scanpath-studio texts …          write the Texts table: words and mean word
                                   features per text (--screen: one screen)""",
    ),
    _Command(
        name="corpus",
        run=lambda argv: corpus(argv),
        usage="  scanpath-studio corpus …         render a corpus figure from a tidy CSV",
    ),
    _Command(
        name="recipe",
        run=lambda argv: recipe(argv),
        usage="  scanpath-studio recipe …         reproduce a cohort or difference "
        "profile CSV from its recipe",
    ),
    _Command(
        name="publication",
        run=_publication,
        usage="  scanpath-studio publication …    render a publication figure recipe",
    ),
    _Command(
        name="check",
        run=_check_command,
        usage="  scanpath-studio check …          run the Data checks on your tables",
        offered=_data_checks_on,
    ),
    _Command(
        name="add",
        run=lambda argv: add(argv),
        usage="  scanpath-studio add NAME …       add your tables to the app's dataset list",
    ),
    _Command(
        name="import-eyelink",
        run=_import_eyelink_command,
        usage="""\
  scanpath-studio import-eyelink PATH… --study-dir DIR
                                   read EyeLink recordings into a study folder""",
        offered=lambda: eyelink_import_enabled(),
    ),
    _Command(
        name="remove",
        run=lambda argv: remove(argv),
        usage="  scanpath-studio remove NAME      remove a dataset you added from that list",
    ),
    _Command(
        name="annotations",
        run=lambda argv: annotations(argv),
        usage="""\
  scanpath-studio annotations export|import NAME …
                                   read or write a dataset's stars, tags
                                   and notes""",
    ),
    _Command(
        name="open",
        run=lambda argv: open_link(argv),
        usage="""\
  scanpath-studio open NAME …      open the app on one of them, at a reading,
                                   with render's figure flags (--print: the link)""",
    ),
    _Command(
        name="cache",
        run=lambda argv: cache(argv),
        usage="  scanpath-studio cache …          show / clear the on-device recovery cache",
    ),
    _Command(
        name="version",
        run=lambda argv: version(argv),
        usage="""\
  scanpath-studio version [--check]
                                   show this build and how it was installed;
                                   --check asks GitHub whether a newer
                                   release is out""",
    ),
    _Command(
        name="cite",
        run=lambda argv: cite(argv),
        usage="""\
  scanpath-studio cite [--format F] [--corpus C]
                                   print how to cite Scanpath Studio (BibTeX,
                                   APA, RIS, CSL-JSON or a figure credit)""",
    ),
)


_COMMANDS_BY_NAME: Mapping[str, _Command] = {
    command.name: command for command in _COMMANDS
}


def _offered() -> dict[str, _Command]:
    """The commands this build offers, by name."""
    return {command.name: command for command in _COMMANDS if command.offered()}


def _commands() -> tuple[str, ...]:
    return tuple(_offered())


def _help_text() -> str:
    lines = "\n".join(command.usage for command in _offered().values())
    return f"""scanpath-studio {__version__} — visualize eye-tracking-while-reading scanpaths

usage:
  scanpath-studio                  launch the interactive app (Streamlit)
{lines}
  scanpath-studio --version        print the version

Other flags are passed to `streamlit run` (e.g.
`scanpath-studio --server.port 8502`). An unknown command word is an error.
The app listens on this computer only. `--server.address 0.0.0.0` serves it
on your network, with no login, and turns local folder access off unless
SCANPATH_LOCAL_FS=1."""


def _refuse_unknown_command(word: str) -> None:
    """A mistyped subcommand is an error, not a Streamlit argument.

    Everything unrecognized is forwarded to ``streamlit run`` so bare Streamlit
    flags keep working — but a forwarded bare *word*, as in ``scanpath-studio
    rendr --sample``, would reach Streamlit as a script argument and die on "No
    such option: --sample" (or, with no flags, quietly launch the app). Only a
    word is refused: a leading ``-`` is a Streamlit flag, and a ``.py`` path is
    left to Streamlit."""
    import difflib

    close = difflib.get_close_matches(word, _commands(), n=1, cutoff=0.6)
    hint = f" — did you mean {close[0]!r}?" if close else "."
    raise SystemExit(
        f"scanpath-studio: unknown command {word!r}{hint} Commands: "
        f"{', '.join(_commands())}; `scanpath-studio --help` lists them. "
        "Streamlit flags (starting with --) still launch the app."
    )


#: Flags of ours that `launch_app` takes before the Streamlit ones.
_LAUNCH_FLAGS = ("--no-persist", "--download-dir")


def _refuse_misplaced_options(argv: list[str]) -> None:
    """Say where the options go when they come before the command.

    ``scanpath-studio --sample render …`` (or a ``render`` flag with no command)
    would otherwise reach Streamlit and die on "No such option: --sample". A
    Streamlit flag (``--server.port``) or one of ours is left alone."""
    command = next((word for word in argv if word in _commands()), None)
    if command is None:
        flag = argv[0].split("=")[0]
        if "." in flag or flag in _LAUNCH_FLAGS:
            return
        known = {
            option
            for action in _render_parser()._actions
            for option in action.option_strings
        }
        if flag not in known:
            return
        command = "render"
    rest = [word for word in argv if word != command]
    raise SystemExit(
        "scanpath-studio: put options after the command: "
        f"scanpath-studio {command} {shlex.join(rest)}"
    )


def main(argv: list[str] | None = None) -> None:
    argv = list(argv) if argv is not None else sys.argv[1:]
    if (
        argv
        and argv[0].startswith("-")
        and argv[0]
        not in (
            "-h",
            "--help",
            "-V",
            "--version",
        )
    ):
        _refuse_misplaced_options(argv)
    # An experimental command that is off still runs, to say so.
    command = _COMMANDS_BY_NAME.get(argv[0]) if argv else None
    if not argv:
        launch_app([])
    elif command is not None:
        command.run(argv[1:])
    elif argv[0] in ("-h", "--help"):
        print(_help_text())
    elif argv[0] in ("-V", "--version"):
        print(__version__)
    elif not argv[0].startswith("-") and not argv[0].endswith(".py"):
        _refuse_unknown_command(argv[0])
    else:
        # Bare streamlit flags launch the app with them.
        launch_app(argv)


if __name__ == "__main__":
    main()
