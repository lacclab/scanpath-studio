"""The API / CLI code that reproduces the figure currently on screen.

The hand-off from *exploring* to *scripting*: someone tunes a figure in the app
for a paper, then wants that exact figure rebuilt headlessly for a batch of
trials without reverse-engineering which of the ~dozens of options they actually
changed.

This is the **third** rendering of one state, after the deep link
(``url_state._build_share_query``) and the settings file (🔗 Share → Settings file) —
so it is deliberately *not* a fourth reading of ``session_state``. All three
take the same input: the settings dict the figure was built from
(``controls._collect_viz_settings`` → ``rail_settings.build_figure_settings``). The app
publishes that dict, plus the trial identity and the render context, as a
:class:`ViewRequest` at the point the figure is built (``_snippet_state``), and
this module is a pure serializer over it with two back ends. Nothing here knows
about Streamlit, and nothing here decides plot semantics.

"Only the non-defaults" is answered by :func:`figure_defaults.figure_options`, which already
returns every figure keyword → its *effective* default. :func:`figure_kwargs`
diffs the live settings against it; ``explicit=True`` emits the full form
instead.

The two back ends are not symmetric: the Python API takes every figure keyword
as itself, while the CLI spells each one as a flag. :data:`_CLI_EMITTERS` is
that mapping: generated from `figure_fields` for the options in
:data:`FIELD_FLAGS` (which `cli` builds the same flags from), written by hand
for the rest — the flags not spelled after their option, the composites, the
few whose value needs its own spelling, and the comparison's own call
arguments. The replay's speed and autoplay and the comparison's layout have no
emitter: `cli_snippet` writes them itself. Anything a snippet needs but the CLI
cannot say comes back in :attr:`ReproductionCode.cli_unsupported` — a live
audit of the four-surface rule rather than a silent drop. Every figure
option has a flag, so the list is empty unless an option is added without one,
which `tests/test_render_every_option.py` refuses.
"""

from __future__ import annotations

import json
import shlex
from collections.abc import (
    Callable,
    Collection,
    Iterable,
    Iterator,
    Mapping,
    Sequence,
)
from dataclasses import dataclass, field, replace
from functools import partial
from types import CodeType
from typing import Any, SupportsFloat, SupportsInt, assert_never, cast, overload
from urllib.parse import quote

from ..dataio.column_names import COMPUTED_COLUMNS, ROLE_LABELS, encode_field_list
from ..dataio.corpora import CORPORA, find_corpus
from ..dataio.corpus_spec import LoaderOption, PublicCorpus
from ..dataio.data_fields import HEADER_KEY
from ..dataio.experimental_setup import Provenance
from ..dataio.item_annotations import ANNOTATED_COLUMNS, TAGS_COLUMN, highlighted_kinds
from ..dataio.multipart import COMBINED_SCREEN, SCREEN_INDEX
from ..dataio.selection import write_names
from ..shared.link_names import RENAMED_LOADER_OPTIONS
from .compared_readings import ComparedReading
from .figure_defaults import REPLAY_ONLY_PARAMS, expand_palette, figure_options
from .figure_fields import (
    BY_NAME,
    FIELDS,
    INDEX_LABEL_OPTIONS,
    STATIC_COMPARISON_LAYER_STYLES,
    STYLE_KEYS_FOR_TWO_SCANPATHS,
    Choice,
    Color,
    Column,
    Composite,
    Context,
    Field,
    Many,
    Number,
    Pair,
    Switch,
    Text,
    cli_choice,
    drawn_in,
    parse,
    second_scanpath_only,
)
from .figure_mode import Mode
from .figure_style import FIXATION_DURATION_FLAGS
from .view_request import Comparison, ViewRequest

#: Where ``tabs._publish_snippet_state`` parks the :class:`ViewRequest` the
#: Share subtab writes its snippet from. Session-local and never serialized —
#: it is derived from state that *is* on the wire, so it carries no contract of
#: its own and is deliberately absent from ``session_keys``.
SNIPPET_STATE_KEY = "_snippet_state"

#: How to get the package the snippets import. Shown *above* both flavours in
#: the app (`url_state._render_code_snippet_body`) rather than baked into
#: :func:`python_snippet` / :func:`cli_snippet`: a snippet pulled through
#: ``api.figure_code`` is being composed by something that already has the
#: package installed, so the line is presentation for the reader who is about to
#: paste this into a fresh notebook or shell, not part of the recipe.
INSTALL_COMMAND = "pip install scanpath-studio"


def cite_comment(*, python: bool) -> str:
    """The comment heading a snippet in Share → Code: what to cite, and the call
    or command that prints the full entry."""
    from ..shared.citation import package_release
    from ..shared.constants import CITATION

    how = "sps.cite()" if python else "scanpath-studio cite"
    return (
        f"# Made with {CITATION['title']} {package_release()}. Please cite "
        f"https://doi.org/{CITATION['doi']} (BibTeX: {how})"
    )


#: The figure kinds a snippet can reproduce, matching ``figure_defaults.figure_options``.
KINDS = ("static", "animation", "comparison")

#: The API entry point each kind is reproduced with.
_API_FUNCTION = {
    "static": "plot_scanpath",
    "animation": "animate_scanpath",
    "comparison": "compare_scanpaths",
}

# ---------------------------------------------------------------------------
# The data half
# ---------------------------------------------------------------------------
#: Source kinds. Each one knows how to write *both* halves of its loader — the
#: Python call and the CLI flags — so a new data source is one entry in
#: `SOURCE_WRITERS` rather than a branch in each emitter. A public corpus is a
#: kind too, named by its `corpora.CORPORA` key.
SOURCE_DEMO = "demo"
SOURCE_SYNTHETIC = "synthetic"
SOURCE_FILES = "files"
SOURCE_AUTHOR = "author"
SOURCE_ONESTOP = "onestop"
SOURCE_MULTIPLEYE = "multipleye"
#: A dataset recorded as raw gaze alone — no words or fixations table,
#: so its data half is the samples (``options["raw_gaze"]``, the paths) and the
#: builder is handed ``None`` for the other two.
SOURCE_RAW_GAZE = "raw_gaze"
#: A dataset added through the app: its files are placeholders, but the column
#: mapping it was added with is written out, table by table (see
#: :func:`upload_source`).
SOURCE_UPLOAD = "upload"
SOURCE_UNKNOWN = "unknown"

#: What a snippet says when it cannot name the data. An uploaded table lives in
#: the browser session, not at a path the server can quote back — writing a
#: guessed path would produce a snippet that runs and loads the wrong thing.
UNKNOWN_SOURCE_NOTE = (
    "Replace the placeholder file paths in this code with paths to your source tables."
)


@dataclass(frozen=True)
class SnippetSource:
    """How the snippet's data half is written.

    ``kind`` is one of the ``SOURCE_*`` constants; ``options`` carries whatever
    that kind's writer needs (a corpus root, a regime, a list of paths).
    ``note`` is a human-readable caveat shown beside the snippet when the code
    can't fully name the data — the same honesty the Share link's caveats give.
    """

    kind: str = SOURCE_UNKNOWN
    label: str = ""
    options: dict[str, Any] = field(default_factory=dict)
    note: str = ""
    #: Loader options this source needs that ``render`` has no flag for, folded
    #: into :attr:`ReproductionCode.cli_unsupported` beside the figure ones.
    cli_unsupported: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        # An option no writer reads would leave the recipe without a word.
        for old, name in RENAMED_LOADER_OPTIONS.items():
            if old in self.options:
                raise ValueError(f"source_options: {old!r} is now {name!r}.")


#: The default files for a script or an app session with no export choice yet.
DEFAULT_OUTPUT = {
    "static": "scanpath.png",
    "comparison": "comparison.png",
    "animation": "scanpath.html",
}


def source_screen_provenance(kind: str, canvas: tuple[int, int] | None) -> Provenance:
    """An explicit size overrides the corpus's default screen."""
    if canvas is None and (corpus := find_corpus(kind)) and corpus.screen_assumed:
        return Provenance.ASSUMED
    return Provenance.MEASURED


def source_canvas(kind: str) -> tuple[int, int] | None:
    """The screen ``render`` assumes for a source when ``--canvas`` is omitted.

    One table for both surfaces, so the two flavors of one recipe frame a
    source on the same screen: `render --sample` draws the demo at its real
    2560×1440 monitor, and the Python snippet ``api.figure_code`` writes must
    too, rather than estimate a screen from the data extents. ``None`` means
    the screen is read off the data."""
    if kind == SOURCE_DEMO:
        # The demo is a subset of OneStop, so it shares OneStop's monitor.
        kind = SOURCE_ONESTOP
    if (corpus := find_corpus(kind)) is not None:
        return corpus.screen
    # MultiplEYE stamps each session set's own monitor on its fixations, so it
    # is read off the data like any other dataset's.
    return None


def _root(source: SnippetSource, fallback: str) -> str:
    return str(source.options.get("root") or fallback)


#: The sources whose tables go through ``load_scanpath_data`` — the loader that
#: keeps only the mapped and recognised columns unless told otherwise.
_KEEPING_SOURCES = frozenset({SOURCE_FILES, SOURCE_UPLOAD, SOURCE_UNKNOWN})

#: Figure options that name word or fixation columns the loader must retain.
_FIGURE_COLUMN_OPTIONS = (
    "color_by",
    "x_field",
    "y_field",
    "fixation_hover_fields",
    "word_hover_fields",
    "word_hover_measure",
    "heatmap_column",
    "highlight_column",
)


def _loader_columns() -> frozenset[Any]:
    """Every column ``load_scanpath_data`` hands back without being asked — the
    canonical ones, the recognized optional ones, and the per-fixation fields
    the builders compute — plus the two non-column ``color_by`` values."""
    from ..dataio.data import (
        FIX_OPTIONAL_FIELDS,
        WORD_OPTIONAL_FIELDS,
        empty_fixations_frame,
        empty_words_frame,
    )
    from .chart_axes import ELAPSED
    from .figure_style import UNIFORM_COLOR_FIELD

    return frozenset(
        {
            *empty_fixations_frame().columns,
            *empty_words_frame().columns,
            ELAPSED,
            *(entry[1] for entry in (*FIX_OPTIONAL_FIELDS, *WORD_OPTIONAL_FIELDS)),
            "order_in_trial",
            "pass_index",
            "progression",
            "is_regression",
            "saccade_amplitude",
            UNIFORM_COLOR_FIELD,
            "line",
        }
    )


def kept_columns(settings: dict[str, Any]) -> list[str]:
    """The dataset's own columns a figure names (a retained pupil size as
    ``color_by``, say), which the loader has to be told to keep."""
    named: list[str] = []
    for option in _FIGURE_COLUMN_OPTIONS:
        value = settings.get(option)
        values = value if isinstance(value, (list, tuple)) else [value]
        named += [str(v) for v in values if isinstance(v, str) and v]
    known = _loader_columns() | set(ANNOTATED_COLUMNS.values())
    return list(dict.fromkeys(c for c in named if c not in known))


def own_columns(names: Iterable[object]) -> list[str]:
    """Those of a stored table's column ``names`` that are the dataset's own:
    neither a field the loader maps nor a column the app made."""
    known = _loader_columns() | COMPUTED_COLUMNS | ROLE_LABELS.keys()
    return [
        name
        for name in dict.fromkeys(map(str, names))
        if name not in known
        and not name.startswith("_")
        and name not in (SCREEN_INDEX, COMBINED_SCREEN)
    ]


def with_kept_columns(source: SnippetSource, state: ViewRequest) -> SnippetSource:
    """``source`` told to keep the columns ``state``'s figure names, when its
    loader would otherwise drop them."""
    if source.kind not in _KEEPING_SOURCES:
        return source
    named = kept_columns(state.settings)
    if not named:
        return source
    keep = list(dict.fromkeys([*source.options.get("keep_columns", ()), *named]))
    return replace(source, options={**source.options, "keep_columns": keep})


def _keep_python(source: SnippetSource) -> list[str]:
    keep = source.options.get("keep_columns")
    return [f"    keep_columns={python_literal(list(keep))},"] if keep else []


def _keep_cli(source: SnippetSource) -> list[str]:
    keep = source.options.get("keep_columns")
    return ["--keep-columns", *[str(c) for c in keep]] if keep else []


def _demo_python(_source: SnippetSource) -> list[str]:
    return ["words, fixations = sps.load_sample_data()"]


def _synthetic_python(_source: SnippetSource) -> list[str]:
    return ["words, fixations = sps.load_synthetic_data()"]


def _file_tables(source: SnippetSource) -> tuple[list[Any], list[Any]]:
    if "words" not in source.options and "fixations" not in source.options:
        return ["words.csv"], ["fixations.csv"]
    return source.options.get("words") or [], source.options.get("fixations") or []


#: How a source's own files are read beside their mapping (its ``reading``
#: option): each loader keyword and the flag that sets it.
READING_FLAGS = {
    "setup_file": "--setup-file",
    "merge_character_boxes": "--merge-character-boxes",
    "missing_codes": "--missing-code",
    "drop_repeated_rows": "--drop-repeated-rows",
    "encoding": "--encoding",
    "delimiter": "--delimiter",
    "header": "--no-header",
    "screen_size": "--screen-size",
}


def _reading_arguments(source: SnippetSource, *, samples: bool = False) -> list[str]:
    """``source``'s ``reading`` as loader arguments; those of the raw gaze's
    loader, which merges no boxes, for ``samples``."""
    return [
        f"{name}={python_literal(value)}"
        for name, value in source.options.get("reading", {}).items()
        if not (samples and name == "merge_character_boxes")
    ]


def _reading_cli(source: SnippetSource) -> list[str]:
    argv: list[str] = []
    for name, value in source.options.get("reading", {}).items():
        flag = READING_FLAGS[name]
        if isinstance(value, bool):
            argv.append(flag)
        elif name == "missing_codes":
            # Joined with `=`, so a negative code is not read as a flag.
            argv += [f"{flag}={code:.17g}" for code in value]
        elif name == "screen_size":
            argv += [flag, "x".join(map(str, value))]
        else:
            argv += id_argument(flag, str(value))
    return argv


def _files_python(source: SnippetSource) -> list[str]:
    words, fixations = _file_tables(source)
    return [
        "words, fixations = sps.load_scanpath_data(",
        f"    {python_literal(one_or_list(words) if words else None)},",
        f"    {python_literal(one_or_list(fixations) if fixations else None)},",
        *_schema_python(source.options),
        *_derive_python(source.options),
        *_keep_python(source),
        *(f"    {argument}," for argument in _reading_arguments(source)),
        ")",
    ]


def _schema_python(options: Mapping[str, Any]) -> list[str]:
    """The ``word_schema=`` / ``fixation_schema=`` arguments a file or upload source
    (or a second dataset, B) was loaded with, one field per line."""
    lines: list[str] = []
    for option in ("word_schema", "fixation_schema"):
        schema = options.get(option)
        if schema:
            lines.append(f"    {option}={{")
            lines += [
                f"        {python_literal(k)}: {python_literal(v)},"
                for k, v in schema.items()
            ]
            lines.append("    },")
    return lines


def _author_python(source: SnippetSource) -> list[str]:
    path = source.options.get("path") or "scanpath.json"
    return [
        f"words, fixations = sps.load_authored_scanpath({python_literal(str(path))})"
    ]


def _corpus_options(
    corpus: PublicCorpus, source: SnippetSource
) -> list[tuple[LoaderOption, str | list[str]]]:
    """The loader options a public corpus' snippet states: the ones chosen, and
    the default of each other one that has one."""
    stated: list[tuple[LoaderOption, str | list[str]]] = []
    for option in corpus.options:
        if value := source.options.get(option.keyword) or option.default:
            stated.append(
                (option, list(map(str, value)) if option.repeatable else str(value))
            )
    return stated


def _corpus_python(corpus: PublicCorpus, source: SnippetSource) -> list[str]:
    options = _corpus_options(corpus, source)
    arguments = [
        python_literal(_root(source, corpus.folder)),
        *(f"{option.keyword}={python_literal(value)}" for option, value in options),
    ]
    if corpus.downloads(source.options):
        arguments.append("download=True")
    return [
        f"words, fixations = sps.load_{corpus.key}(",
        *(f"    {argument}," for argument in arguments),
        ")",
    ]


def _corpus_cli(corpus: PublicCorpus, source: SnippetSource) -> list[str]:
    argv: list[str] = [f"--{corpus.key}", _root(source, corpus.folder)]
    for option, value in _corpus_options(corpus, source):
        for one in value if isinstance(value, list) else [value]:
            argv += [f"--{corpus.key}-{option.flag}", one]
    return argv


#: The folder a MultiplEYE snippet loads when the dataset was uploaded, and so
#: has no folder the server could quote.
MULTIPLEYE_ROOT_PLACEHOLDER = "path/to/MultiplEYE_session_set"


def _multipleye_python(source: SnippetSource) -> list[str]:
    return [
        "words, fixations = sps.load_multipleye(",
        f"    {python_literal(_root(source, MULTIPLEYE_ROOT_PLACEHOLDER))},",
        ")",
    ]


def _unknown_python(source: SnippetSource) -> list[str]:
    if source.options.get("keep_columns"):
        return [
            "# Point these at your own tables. The app can't name an uploaded file.",
            "words, fixations = sps.load_scanpath_data(",
            '    "words.csv",',
            '    "fixations.csv",',
            *_keep_python(source),
            ")",
        ]
    return [
        "# Point these at your own tables — the app can't name an uploaded file.",
        'words, fixations = sps.load_scanpath_data("words.csv", "fixations.csv")',
    ]


def _demo_cli(_source: SnippetSource) -> list[str]:
    return ["--sample"]


def _files_cli(source: SnippetSource) -> list[str]:
    words, fixations = _file_tables(source)
    argv = ["--words", *map(str, words)] if words else []
    if schema := source.options.get("word_schema"):
        argv += ["--word-schema", json.dumps(schema, separators=(",", ":"))]
    if fixations:
        argv += ["--fixations", *map(str, fixations)]
    if schema := source.options.get("fixation_schema"):
        argv += ["--fixation-schema", json.dumps(schema, separators=(",", ":"))]
    return argv + _derive_cli(source.options) + _keep_cli(source) + _reading_cli(source)


def _author_cli(source: SnippetSource) -> list[str]:
    return ["--authoring", str(source.options.get("path") or "scanpath.json")]


def _multipleye_cli(source: SnippetSource) -> list[str]:
    return ["--multipleye", _root(source, MULTIPLEYE_ROOT_PLACEHOLDER)]


def _unknown_cli(source: SnippetSource) -> list[str]:
    return ["--words", "words.csv", "--fixations", "fixations.csv", *_keep_cli(source)]


#: The placeholder paths an uploaded dataset's snippet loads its tables from.
UPLOAD_WORDS_PLACEHOLDER = "words.csv"
UPLOAD_FIXATIONS_PLACEHOLDER = "fixations.csv"

#: What an added dataset did on its way in that a snippet does not replay —
#: step code (``source_recipe["steps"]``) → the caveat naming it.
UPLOAD_STEP_NOTES = {
    "aggregate_char_boxes": (
        "The app merged character boxes into word boxes for this dataset. In "
        "Python, pass merge_character_boxes=True when loading its Words table; "
        "on the command line, --merge-character-boxes merges only the --words "
        "table, so merge this one's boxes before running the command."
    ),
    "trial_screens_manifest": (
        "This dataset was added with a trial-screens manifest, which splits its "
        "trials into screens. Pass the same manifest as trial_screens_manifest= "
        "(--trial-screens-manifest); the snippet does not include it."
    ),
}


def upload_source(
    label: str,
    recipe: dict[str, Any] | None,
    *,
    words: bool,
    fixations: bool,
    samples_only: bool = False,
) -> SnippetSource:
    """The data half for a dataset added through the app (Share → Code).

    ``recipe`` is the dataset's ``source_recipe`` — ``schemas`` (each table's
    mapping in its own files' column names), ``steps`` (what the add did that
    the loader cannot, :data:`UPLOAD_STEP_NOTES`), ``derived`` (columns made
    from the file names) and ``unresolved`` (fields an edit left untraceable).
    ``words`` / ``fixations`` say which tables the dataset has, so an AOI-only
    or fixation-only dataset loads only that one. The files themselves stay
    placeholders: an upload has no path the server could quote.
    """
    recipe = recipe if isinstance(recipe, dict) else {}
    if isinstance(multipleye := recipe.get("multipleye"), dict):
        return multipleye_source(label, multipleye, edited=bool(recipe.get("schemas")))
    given_schemas = recipe.get("schemas")
    schemas = given_schemas if isinstance(given_schemas, dict) else {}
    notes: list[str] = [
        "This dataset was added in the app, so the snippet can't name its files. "
        "Replace "
        + " and ".join(
            f"`{p}`"
            for p, present in (
                (UPLOAD_WORDS_PLACEHOLDER, words),
                (UPLOAD_FIXATIONS_PLACEHOLDER, fixations),
                (RAW_GAZE_PLACEHOLDER, samples_only),
            )
            if present
        )
        + " with your files (or a list of files, if you added several)."
    ]
    if any(schemas.values()):
        notes.append("The snippet includes the dataset's column mapping.")
    from ..dataio.source_tables import AGGREGATE_STEP

    derive = replayed_derive(recipe)
    merge = words and AGGREGATE_STEP in (recipe.get("steps") or ())
    notes += upload_caveats(
        recipe,
        derive_replayed=bool(derive),
        merge_replayed=merge,
        keep_replayed=True,
    )
    options: dict[str, Any] = {
        "words": UPLOAD_WORDS_PLACEHOLDER if words else None,
        "fixations": UPLOAD_FIXATIONS_PLACEHOLDER if fixations else None,
    }
    if derive:
        options["derive"] = derive
    if merge:
        options["merge_character_boxes"] = True
    if keep := recipe.get("keep"):
        options["keep_columns"] = [str(c) for c in keep]
    if samples_only:
        options["raw_gaze"] = [RAW_GAZE_PLACEHOLDER]
    for table, option in (
        ("words", "word_schema"),
        ("fixations", "fixation_schema"),
        ("raw_gaze", "raw_gaze_schema"),
    ):
        schema = schemas.get(table)
        if isinstance(schema, dict) and schema:
            options[option] = _compact_schema(schema)
    return SnippetSource(
        kind=SOURCE_RAW_GAZE if samples_only else SOURCE_UPLOAD,
        label=label,
        options=options,
        note=" ".join(n.strip() for n in notes if n.strip()),
    )


def replayed_derive(recipe: dict[str, Any] | None) -> list[dict[str, object]]:
    """The ``derive=`` rules that make the columns a dataset's mapping names
    from its file names (``source_recipe["derive"]``, the import screen's
    lines), as a script writes them; none when the mapping names no derived
    column."""
    from ..dataio.derive_rules import api_rule

    recipe = recipe if isinstance(recipe, dict) else {}
    lines = recipe.get("derive") or []
    lines = [lines] if isinstance(lines, dict) else lines
    if not recipe.get("derived") or not isinstance(lines, list):
        return []
    try:
        rules = [api_rule(line) for line in lines if isinstance(line, dict)]
    except ValueError:
        return []
    return [rule for rule in rules if rule is not None]


def upload_caveats(
    recipe: dict[str, Any] | None,
    *,
    derive_replayed: bool = False,
    merge_replayed: bool = False,
    keep_replayed: bool = False,
) -> list[str]:
    """What adding a dataset did that loading its files with its mapping does
    not repeat: the add's own ``steps`` (but the character-box merge when the
    snippet's ``merge_character_boxes=`` does it, ``merge_replayed``), columns
    ``derived`` from the file names unless the snippet's ``derive=`` makes
    them (``derive_replayed``), columns its repeated rows are told by unless
    the snippet keeps them (``keep_replayed``), and fields an edit left ``unresolved``. Said
    of "this dataset", for A's snippet and, prefixed, for a second dataset's
    B."""
    from ..dataio.source_tables import AGGREGATE_STEP

    recipe = recipe if isinstance(recipe, dict) else {}
    steps = [
        str(s)
        for s in recipe.get("steps") or ()
        if not (merge_replayed and s == AGGREGATE_STEP)
    ]
    notes = [
        UPLOAD_STEP_NOTES.get(
            RENAMED_LOADER_OPTIONS.get(step, step),
            f"Repeat the import step `{step}` before running this code.",
        )
        for step in steps
    ]
    if (keep := recipe.get("keep")) and not keep_replayed:
        notes.append(
            f"Pass keep_columns={python_literal([str(c) for c in keep])} when loading it, so that "
            "the same repeated rows are left out."
        )
    derived = [str(c) for c in recipe.get("derived") or ()]
    if derived and not derive_replayed:
        fields = ", ".join(f"`{c}`" for c in derived)
        rules = recipe.get("derive") or []
        lines = [rules] if isinstance(rules, dict) else rules
        instructions = [
            _derive_instruction(line) for line in lines if isinstance(line, dict)
        ]
        notes.append(
            f"Before loading the tables, recreate {fields}. " + " ".join(instructions)
            if instructions
            else f"Before loading the tables, recreate {fields}, made from the file names or other source text."
        )
    tables = {"words": "Words", "fixations": "fixations", "raw_gaze": "raw gaze"}
    unresolved = [
        f"`{field}` ({tables.get(table, table)} table)"
        for table, fields in dict(recipe.get("unresolved") or {}).items()
        for field in fields or ()
    ]
    if unresolved:
        notes.append(
            "Its mapping was edited after it was added, and "
            + ", ".join(unresolved)
            + " could not be traced back to your files' columns. Check "
            + ("those fields" if len(unresolved) > 1 else "that field")
            + " before running it."
        )
    return notes


def _derive_instruction(line: dict[str, Any]) -> str:
    """The applied transformation that produced a mapped column."""
    from ..dataio.source_tables import REGEX_MODE, SPLIT_MODE

    column = line.get("column", "source_file")
    target = line.get("table") or "the original table"
    source = "file names" if column == "source_file" else f"`{column}`"
    if line.get("mode") == SPLIT_MODE:
        return f"Split {source} in {target} on `{line.get('delimiter') or '_'!r}`."
    if line.get("mode") == REGEX_MODE and line.get("pattern"):
        lower = " and lowercase the results" if line.get("lower") else ""
        return f"Match {source} in {target} with `{line['pattern']}`{lower}."
    return f"Repeat the derivation from {source} in {target}."


def multipleye_source(
    label: str, recipe: dict[str, Any], *, edited: bool = False
) -> SnippetSource:
    """The data half for a MultiplEYE session set added through the app.

    ``recipe`` is the dataset's ``source_recipe["multipleye"]``: the ``root``
    folder it was read from, ``None`` for an upload. ``load_multipleye`` reads
    the same files the app did, so a folder-added dataset's snippet runs as it
    is; an uploaded
    one names a placeholder folder instead, and the whole session set there may
    hold more than the files uploaded. ``edited`` says ✏️ Edit dataset changed
    the mapping since, which the loader does not replay."""
    root = recipe.get("root")
    notes = []
    if not root:
        notes.append(
            "This dataset was added from uploaded files, so the snippet can't "
            f"name their folder. Replace `{MULTIPLEYE_ROOT_PLACEHOLDER}` with the "
            "MultiplEYE session set they came from. The loader reads the whole "
            "session set, so it can include trials, question screens, reading "
            "measures and page images that the upload left out."
        )
    if edited:
        notes.append(
            "Its mapping was changed in Edit dataset after it was added. The "
            "loader reads the session set as it was added, so make the same "
            "change in your script."
        )
    return SnippetSource(
        kind=SOURCE_MULTIPLEYE,
        label=label,
        options={"root": str(root) if root else None},
        note=" ".join(notes),
    )


def _compact_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """A mapping without its unmapped fields, so the snippet stays readable.

    An absent field and an unmapped one load the same — except a reading
    measure, where naming the key with nothing in it means *absent* while
    leaving it out lets a column under its usual name through, so a cleared
    measure is kept."""
    return {
        str(key): value
        for key, value in schema.items()
        if value
        or str(key).startswith("measure_")
        or (key == HEADER_KEY and value is False)
    }


def _upload_python(source: SnippetSource) -> list[str]:
    lines = ["words, fixations = sps.load_scanpath_data("]
    for name in ("words", "fixations"):
        if source.options.get(name):
            lines.append(f"    {name}={python_literal(source.options[name])},")
    lines += _schema_python(source.options)
    lines += _derive_python(source.options)
    if source.options.get("merge_character_boxes"):
        lines.append("    merge_character_boxes=True,")
    lines += _keep_python(source)
    lines.append(")")
    return lines


def _derive_python(options: Mapping[str, Any]) -> list[str]:
    """The ``derive=`` argument that makes the columns the mapping names from
    the file names, one rule per line."""
    rules = options.get("derive")
    if not rules:
        return []
    return [
        "    derive=[",
        *(f"        {python_literal(rule)}," for rule in rules),
        "    ],",
    ]


def _derive_cli(
    options: Mapping[str, Any], flag: str = "--derive", letter: str = ""
) -> list[str]:
    """``render --derive`` for each rule: a bare pattern or delimiter when that
    is all the rule says, else the rule as JSON. ``flag`` and ``letter`` name
    another dataset's twin (``--compare-derive``, ``--compare-derive-c``)."""
    suffix = f"-{letter}" if letter else ""
    argv: list[str] = []
    for given in options.get("derive") or ():
        rule = {"pattern": given} if isinstance(given, str) else given
        # Joined with `=`, so a value starting with "-" is not read as a flag.
        if set(rule) == {"pattern"}:
            argv.append(f"{flag}{suffix}={rule['pattern']}")
        elif set(rule) == {"split"}:
            argv.append(f"{flag}-split{suffix}={rule['split']}")
        else:
            argv += [f"{flag}{suffix}", json.dumps(rule, separators=(",", ":"))]
    return argv


def _upload_cli(source: SnippetSource) -> list[str]:
    argv: list[str] = []
    for name, flag, option, schema_flag in (
        ("words", "--words", "word_schema", "--word-schema"),
        ("fixations", "--fixations", "fixation_schema", "--fixation-schema"),
    ):
        if not source.options.get(name):
            continue
        argv += [flag, str(source.options[name])]
        if schema := source.options.get(option):
            argv += [schema_flag, json.dumps(schema, separators=(",", ":"))]
    if source.options.get("merge_character_boxes"):
        argv.append("--merge-character-boxes")
    return argv + _derive_cli(source.options) + _keep_cli(source)


def _raw_gaze_only_python(source: SnippetSource) -> list[str]:
    return [raw_gaze_python(source), "words, fixations = None, None"]


def _raw_gaze_only_cli(source: SnippetSource) -> list[str]:
    return raw_gaze_cli(source)


def _image_folder(source: SnippetSource) -> tuple[str, str | None] | None:
    """``(folder, pattern)`` when the data half matched stimulus pages to its
    rows (``render --image-root``), else ``None``; the pattern is ``None`` when
    it is the default one, which a snippet leaves out. Raw gaze alone
    has no rows to match a page to."""
    from ..shared.constants import DEFAULT_STIMULUS_IMAGE_PATTERN

    root = source.options.get("image_root")
    if not root or source.kind == SOURCE_RAW_GAZE:
        return None
    pattern = str(source.options.get("image_pattern") or "")
    return str(root), (
        None if pattern in ("", DEFAULT_STIMULUS_IMAGE_PATTERN) else pattern
    )


def image_folder_python(source: SnippetSource) -> list[str]:
    folder = _image_folder(source)
    if folder is None:
        return []
    root, pattern = folder
    args = ["words", "fixations", python_literal(root)]
    if pattern is not None:
        args.append(python_literal(pattern))
    return [
        "words, fixations = sps.attach_stimulus_images(",
        *(f"    {arg}," for arg in args),
        ")",
    ]


def image_folder_cli(source: SnippetSource) -> list[str]:
    folder = _image_folder(source)
    if folder is None:
        return []
    root, pattern = folder
    argv = ["--image-root", root]
    if pattern is not None:
        argv += ["--image-pattern", pattern]
    return argv


#: kind → (Python loader lines, CLI input flags). A source whose CLI writer is
#: ``None`` has no ``render`` flags at all, and the CLI snippet says so rather
#: than inventing one.
SOURCE_WRITERS: dict[str, tuple[Any, Any]] = {
    SOURCE_DEMO: (_demo_python, _demo_cli),
    SOURCE_SYNTHETIC: (_synthetic_python, None),
    SOURCE_FILES: (_files_python, _files_cli),
    SOURCE_AUTHOR: (_author_python, _author_cli),
    **{
        corpus.key: (partial(_corpus_python, corpus), partial(_corpus_cli, corpus))
        for corpus in CORPORA
    },
    SOURCE_MULTIPLEYE: (_multipleye_python, _multipleye_cli),
    SOURCE_RAW_GAZE: (_raw_gaze_only_python, _raw_gaze_only_cli),
    SOURCE_UPLOAD: (_upload_python, _upload_cli),
    SOURCE_UNKNOWN: (_unknown_python, _unknown_cli),
}


# ---------------------------------------------------------------------------
# The figure half
# ---------------------------------------------------------------------------
#: The three settings that place one stimulus image slot.
IMAGE_SLOT = ("stimulus_image", "stimulus_image_size", "stimulus_image_origin")


def _same_page(
    settings: dict[str, Any], suffix: str, page: Sequence[Any] | None
) -> bool:
    """Whether ``settings`` draws ``page`` — ``(path, size, origin)`` — in the
    image slot ``suffix``, unmoved and unscaled."""
    path, size, origin = (settings.get(f"{key}{suffix}") for key in IMAGE_SLOT)
    if not path or page is None or size is None:
        return False
    own_path, own_size, own_origin = page
    return (
        str(path) == str(own_path)
        and _floats(size) == _floats(own_size)
        and _floats(origin or (0.0, 0.0)) == _floats(own_origin)
    )


def _floats(pair: Iterable[SupportsFloat]) -> tuple[float, ...]:
    return tuple(float(value) for value in pair)


def name_own_pages(
    settings: dict[str, Any],
    own_pages: Mapping[str, Any],
    slots: tuple[str, ...] = ("",),
) -> dict[str, Any]:
    """``settings`` with every image slot that draws its reading's own page
    written as ``show_stimulus_image=True`` instead of a path.

    The path is the server's (the bundled demo's lives in the installed
    package), while the option asks the reader's data for its page, so the
    snippet runs anywhere the data loads. A slot drawing anything else — an
    upload, or a page the manual offset or scale moved — keeps its path, which
    the builders let win over the option.

    ``slots`` are the image slots the figure's builder fills under the option
    (a split comparison's ``"_b"`` beside ``""``). The option fills every one
    left empty, so nothing is named while one of them draws no page: the app
    may have drawn none there on purpose (`tabs._servable_image_path`'s
    veto), and the snippet must not draw one the app did not."""
    if any(not settings.get(f"stimulus_image{suffix}") for suffix in slots):
        return settings
    named = [
        suffix
        for suffix, page in (own_pages or {}).items()
        if suffix in slots and _same_page(settings, suffix, page)
    ]
    if not named:
        return settings
    dropped = {f"{slot}{suffix}" for slot in IMAGE_SLOT for suffix in named}
    out = {key: value for key, value in settings.items() if key not in dropped}
    out["show_stimulus_image"] = True
    return out


def _image_slots(state: ViewRequest) -> tuple[str, ...]:
    """The image slots ``state``'s builder fills: B's own only in a split
    comparison (an overlay and a co-animation draw one page)."""
    split = (
        state.compare is not None and parse("layout", state.compare.layout) != "overlay"
    )
    return ("", "_b") if state.mode is Mode.COMPARISON and split else ("",)


def _with_own_pages(state: ViewRequest) -> ViewRequest:
    settings = name_own_pages(state.settings, state.own_pages, _image_slots(state))
    return state if settings is state.settings else replace(state, settings=settings)


def writes_image_folder(source: SnippetSource, state: ViewRequest) -> bool:
    """Whether the snippet loads the source's image folder: only when a
    page it names by ``show_stimulus_image`` lies in that folder. A folder the
    app matched nothing from — missing, empty, or a pattern it refused — is
    never quoted, since `attach_stimulus_images` would raise on it. ``render
    --print-code`` records no pages; its own ``--image-root`` already loaded."""
    import os
    from pathlib import Path

    folder = _image_folder(source)
    if folder is None or not state.settings.get("show_stimulus_image"):
        return False
    if not state.own_pages:
        return True
    root = Path(folder[0]).expanduser().resolve()
    return any(
        page is not None and Path(os.path.normpath(str(page[0]))).is_relative_to(root)
        for page in state.own_pages.values()
    )


def _comparable(value: object) -> object:
    """Normalize a setting for equality against its default.

    A tuple and a list of the same numbers are the same figure — the rail
    produces one and the builder's signature the other — so a naive ``!=``
    would report half the marker-size ranges in the app as non-default."""
    if isinstance(value, (list, tuple)):
        return tuple(_comparable(item) for item in value)
    if isinstance(value, dict):
        return tuple(sorted((str(k), _comparable(v)) for k, v in value.items()))
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return float(value)
    return value


#: Figure keywords that are *derived*, not chosen — the app fills them in from
#: something else it already decided, so re-emitting them would be noise at best
#: and wrong at worst. ``connector_y`` is the extreme case: a tuple with one
#: float per fixation, which would bury a snippet in numbers that
#: ``drift_connectors=True`` recomputes anyway.
_DERIVED_SETTINGS = frozenset(
    {
        # Named by the data-loading part of a two-reading recipe.
        "words_b",
        "fixations_b",
        "connector_y",
        "show_connectors",
        "illustration_reasons",
        # Needs a third frame (`raw_gaze=`), not a keyword: the layer is drawn
        # for the frame it is handed, so both snippets load that table instead
        # (`draws_raw_gaze`) — `show_raw_gaze=True` alone would draw nothing.
        "show_raw_gaze",
    }
)

#: Of the derived settings above, the ones whose *value* scales with
#: the trial rather than being a scalar choice. ``_DERIVED_SETTINGS`` keeps them
#: out of the snippet's text; this keeps them out of the published
#: :class:`ViewRequest` as well, because `tabs._amend_snippet_settings` merges
#: every builder keyword it recognizes and would otherwise park one float per
#: fixation in session state on every rerun — for a key that is guaranteed
#: never to be emitted. The rest of ``_DERIVED_SETTINGS`` stays in the state:
#: `show_raw_gaze` is read by :func:`state_caveats`, and the others are scalars.
UNPUBLISHED_SETTINGS = frozenset({"connector_y"})

#: A stimulus image the user uploaded lives in the figure as a ``data:`` URI —
#: a megabyte of base64 that would swamp the snippet and mean nothing on
#: another machine. It becomes a placeholder path plus a caveat.
_IMAGE_PLACEHOLDER = "stimulus.png"
ANNOTATIONS_PLACEHOLDER = "annotations.json"


def _is_data_uri(value: object) -> bool:
    return isinstance(value, str) and value.startswith("data:")


def _snippet_options(
    settings: dict[str, Any],
    mode: Mode,
    compare: Comparison | None,
    *,
    explicit: bool,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Current values and defaults for the same view, for either emitter."""
    defaults = figure_options(mode.builder)
    if explicit or mode is Mode.STATIC:
        return settings, defaults
    names = drawn_in(defaults, mode)
    if mode is Mode.CO_REPLAY and compare is not None:
        # If a Hide filter removes one reading, the remaining trail uses the
        # single-replay style. B's selected screen can also hold only words.
        flags_b = settings.get("fixation_flags_b")
        if flags_b is None:
            flags_b = (settings.get("style_b") or {}).get("fixation_flags")
        # Caller-supplied frames can omit a screen present in the Words table,
        # including the implicit first screen. File loaders require matching parts.
        supplied_frames = any(
            settings.get(key) is not None for key in ("words_b", "fixations_b")
        )
        if (
            compare.b.screen is not None
            or supplied_frames
            or any(
                isinstance(rule, dict) and rule.get("mode") == "Hide"
                for flags in (settings.get("fixation_flags"), flags_b)
                for rule in (flags or {}).values()
            )
        ):
            names.update(STYLE_KEYS_FOR_TWO_SCANPATHS)
    return (
        {name: value for name, value in settings.items() if name in names},
        {name: value for name, value in defaults.items() if name in names},
    )


def _file_label_overrides(source: SnippetSource, state: ViewRequest) -> dict[str, Any]:
    """An explicit label overrides a file even if it spells the builder's default."""
    if source.options.get("settings_file") and state.mode is Mode.CO_REPLAY:
        return {
            k: state.settings[k] for k in ("label_a", "label_b") if k in state.settings
        }
    return {}


def figure_kwargs(
    settings: dict[str, Any],
    mode: Mode = Mode.STATIC,
    *,
    explicit: bool = False,
    compare: Comparison | None = None,
) -> dict[str, Any]:
    """The figure keywords a snippet has to pass, in ``api`` vocabulary.

    Keys the chosen builder doesn't accept are dropped (the rail's dict carries
    a few, e.g. ``title_pattern``, that are not figure keywords at all), and so
    are keys already at their effective default — unless ``explicit``, which
    emits the full form. Ordered as ``figure_options`` lists them, so two
    snippets from neighbouring states read as neighbours."""
    settings, defaults = _snippet_options(settings, mode, compare, explicit=explicit)
    return _figure_kwargs(settings, mode, defaults, explicit=explicit)


def _figure_kwargs(
    settings: dict[str, Any],
    mode: Mode,
    defaults: dict[str, Any],
    *,
    explicit: bool,
) -> dict[str, Any]:
    out = {}
    for key, default in defaults.items():
        if _left_out(key, settings, explicit=explicit):
            continue
        value = settings[key]
        if key == "fixation_flags_b" and _same_flags(
            value, settings.get("fixation_flags")
        ):
            continue  # B inheriting A's flags is the builder's default
        if key in _COMPARE_STYLE_SIDES:
            value = _style_side_value(
                key,
                value,
                settings,
                defaults,
                lean=not explicit and mode.animates,
            )
        # A frame-valued option (`words_b`) is data, not a setting: its repr is
        # meaningless in another process. `state_caveats` names it instead.
        if hasattr(value, "to_dict") and hasattr(value, "columns"):
            continue
        if _is_data_uri(value):
            value = _IMAGE_PLACEHOLDER
        if explicit or _comparable(value) != _comparable(default):
            out[key] = value
    return out


def _left_out(key: str, settings: dict[str, Any], *, explicit: bool) -> bool:
    """Whether the figure option ``key`` is not written at all: unset,
    derived, or styling nothing drawn."""
    if key not in settings or key in _DERIVED_SETTINGS:
        return True
    return not explicit and _inert(key, settings)


def _style_side_value(
    key: str,
    value: object,
    settings: dict[str, Any],
    defaults: dict[str, Any],
    *,
    lean: bool,
) -> object:
    """A scanpath's style (``style_a`` / ``style_b``) as what it changes;
    ``lean`` (a replay, not written in full) drops the static layers' keys."""
    if lean and isinstance(value, dict):
        value = {
            k: v
            for k, v in value.items()
            if k not in STATIC_COMPARISON_LAYER_STYLES
            and not (key == "style_a" and k == "fixation_flags")
        }
    value = _drop_inherited_filters(value, settings)
    # The rail always builds a complete style dict, so the one an
    # untouched Compare carries is not a choice anyone made — only
    # what it changes is.
    return compare_style_delta(
        value,
        _COMPARE_STYLE_SIDES[key],
        settings.get("marker_size_range", defaults.get("marker_size_range")),
    )


#: Options that style one layer → the switch that draws it. With
#: the layer off they change nothing, so a snippet leaves them out.
_LAYER_OPTIONS = {
    "show_word_boxes": (
        "word_box_color",
        "word_box_line_opacity",
        "word_box_fill_color",
        "word_box_fill_opacity",
    ),
    "show_fixation_index": INDEX_LABEL_OPTIONS,
    "show_heatmap": (
        "heatmap_metric",
        "heatmap_style",
        "heatmap_norm",
        "heatmap_sigma_px",
        "heatmap_color_range",
        "heatmap_colorscale",
        "show_heatmap_colorbar",
        "heatmap_colorbar_orientation",
        "heatmap_colorbar_tickangle",
        "heatmap_colorbar_tickfont_size",
        "heatmap_colorbar_thickness",
        "heatmap_colorbar_length",
        "heatmap_opacity",
    ),
    "show_saccades": (
        "saccade_color",
        "saccade_style",
        "saccade_width",
        "saccade_opacity",
        "saccade_color_mode",
        "saccade_type_colors",
        "show_saccade_type_legend",
        "show_saccade_arrows",
        # The arcs bend the saccade lines, and nothing else.
        "saccade_render_mode",
        "saccade_source",
        "saccade_arrow_size",
        "saccade_arrow_position",
    ),
    # The snap moves the fixations, and only while they are drawn; the
    # outline is the markers'.
    "show_fixations": (
        "fixation_snap_to_line",
        "fixation_outline_width",
        "fixation_outline_color",
    ),
}
_STYLED_BY = {
    option: layer for layer, opts in _LAYER_OPTIONS.items() for option in opts
}
_FIXATION_SCALE_OPTIONS = frozenset(
    {
        "fixation_colorscale",
        "fixation_color_range",
        "show_fixation_colorbar",
        "fixation_colorbar_orientation",
        "fixation_colorbar_tickangle",
        "fixation_colorbar_tickfont_size",
        "fixation_colorbar_thickness",
        "fixation_colorbar_length",
    }
)

#: An option that styles something only drawn while a switch is on →
#: that switch, so the snippet leaves the option out while it is off.
_DRAWN_WITH = {
    "saccade_arrow_size": "show_saccade_arrows",
    "saccade_arrow_position": "show_saccade_arrows",
    "plot_frame_color": "show_plot_frame",
    "coordinate_grid_font_size": "show_coordinate_grid",
}


def _inert(key: str, settings: dict[str, Any]) -> bool:
    """Whether ``key`` changes nothing on this figure: it styles a layer that
    is off, a highlight with no highlight column, class colors in *One color*,
    or a color scale on uniformly colored fixations."""
    layer = _STYLED_BY.get(key)
    if layer is not None and settings.get(layer, True) is False:
        return True
    if key in _DRAWN_WITH and not settings.get(_DRAWN_WITH[key], True):
        return True
    rule = _INERT_WHEN.get(key)
    if rule is not None:
        return rule(settings)
    return key in _FIXATION_SCALE_OPTIONS and _uniform_fixations(settings)


def _snap_position_inert(settings: dict[str, Any]) -> bool:
    """Where a snapped fixation sits says nothing while nothing snaps."""
    return not settings.get("fixation_snap_to_line") or _inert(
        "fixation_snap_to_line", settings
    )


#: The critical span style each span colour is drawn with.
_SPAN_COLOR_STYLES = {
    "highlight_text_color": "Mark text",
    "highlight_border_color": "Mark border",
}


def _span_option_inert(key: str, settings: dict[str, Any]) -> bool:
    """A critical span option with no highlight column, or a span colour
    under a style that does not draw it."""
    if not settings.get("highlight_column", "x"):
        return True
    style = _SPAN_COLOR_STYLES.get(key)
    return style is not None and settings.get("highlight_style") not in (
        None,
        style,
    )


def _nothing_picked(option: str, settings: dict[str, Any]) -> bool:
    """Whether the figure marks no fixation or word picked by hand."""
    return not settings.get(option)


def _uniform_fixations(settings: dict[str, Any]) -> bool:
    """Whether the fixations are one colour, so a colour scale draws nothing."""
    from .figure_style import UNIFORM_COLOR_FIELD

    return settings.get("color_by", "x") in (
        None,
        "",
        UNIFORM_COLOR_FIELD,
    ) and not settings.get("color_by_line")


#: Options whose being inert depends on other settings than their layer's.
_INERT_WHEN: dict[str, Callable[[dict[str, Any]], bool]] = {
    "saccade_type_colors": lambda settings: not _classes_coloured(settings),
    "highlight_tags": lambda settings: settings.get("highlight_column") != TAGS_COLUMN,
    "fixation_snap_position": _snap_position_inert,
    **{
        f"selected_{item}_{part}": partial(_nothing_picked, f"selected_{item}s")
        for item, parts in (
            ("fixation", ("symbol", "color")),
            ("word", ("style", "color")),
        )
        for part in parts
    },
    **{
        key: partial(_span_option_inert, key)
        for key in ("highlight_style", "highlight_text_color", "highlight_border_color")
    },
}


#: The per-scanpath style options → which scanpath each styles.
_COMPARE_STYLE_SIDES = {"style_a": 0, "style_b": 1}


def _active_flags(flags: Mapping[str, Any] | None) -> dict[str, Any]:
    """The part of a fixation-flags dict that draws anything: each category not
    *Off*, with the threshold short/long use. Two dicts with the same active
    part filter identically."""
    out = {}
    for category, spec in (flags or {}).items():
        if not isinstance(spec, dict) or str(spec.get("mode") or "Off") == "Off":
            continue
        entry = {"mode": spec.get("mode")}
        if category in FIXATION_DURATION_FLAGS and spec.get("threshold_ms") is not None:
            entry["threshold_ms"] = float(spec["threshold_ms"])
        out[category] = entry
    return out


def _same_flags(a: Mapping[str, Any] | None, b: Mapping[str, Any] | None) -> bool:
    return _active_flags(a) == _active_flags(b)


def _visible_classes(classes: Collection[str] | None) -> frozenset[Any] | None:
    from .figure_style import SACCADE_CLASS_ORDER

    if classes is None or set(classes) >= set(SACCADE_CLASS_ORDER):
        return None
    return frozenset(classes)


@overload
def _drop_inherited_filters(
    style: dict[str, Any], settings: dict[str, Any]
) -> dict[str, Any]: ...
@overload
def _drop_inherited_filters(style: object, settings: dict[str, Any]) -> object: ...
def _drop_inherited_filters(style: object, settings: dict[str, Any]) -> object:
    """A per-scanpath style without the filters it merely repeats.

    The rail hands B its whole filter set every run; where it equals the
    figure's own ``fixation_flags`` / ``saccade_types`` the builder draws B the
    same without it, so a snippet should not restate it."""
    if not isinstance(style, dict):
        return style
    style = dict(style)
    for name, normalized in (
        ("fixation_flags", _active_flags),
        ("saccade_types", _visible_classes),
    ):
        if name in style and (
            style[name] is None
            or normalized(style[name]) == normalized(settings.get(name))
        ):
            del style[name]
    return style


def compare_style_delta(
    style: object, idx: int, marker_size_range: Iterable[int] | None
) -> dict[str, Any] | None:
    """What a per-scanpath style changes, or ``None`` when it changes nothing.

    Measured against the style the comparison builder would draw *without* it
    (`plots.comparison_scanpath_style`), whose marker range is the figure's own
    ``marker_size_range`` — so a scanpath at the stock range under a changed
    global one still says so. Values the builder drops (``None`` / ``""`` /
    ``False``) are dropped here too, which is what keeps the reduced dict
    drawing exactly the same figure as the full one."""
    if not isinstance(style, dict) or not style:
        return None
    from .plots import comparison_scanpath_style

    msr = (
        cast("tuple[int, int]", tuple(marker_size_range)) if marker_size_range else None
    )
    kwargs = {} if msr is None else {"default_marker_size_range": msr}
    base = comparison_scanpath_style(idx, None, **kwargs)
    drawn = comparison_scanpath_style(idx, style, **kwargs)
    delta = {
        key: drawn[key]
        for key in drawn
        if _comparable(drawn[key]) != _comparable(base.get(key))
    }
    return delta or None


# ---------------------------------------------------------------------------
# CLI flag emitters — the `render` subset of the figure keywords
# ---------------------------------------------------------------------------
def _switch(on: str, off: str) -> _Emit:
    """A layer with a flag each way: ``on`` when drawn, ``off`` when not."""

    def emit(value: object) -> list[str]:
        return [] if value is None else [on if value else off]

    return emit


def _valued(flag: str) -> _Emit:
    def emit(value: object) -> list[str]:
        return [] if value is None else [flag, str(value)]

    return emit


def _int_valued(flag: str) -> _Emit:
    """A whole-number flag, written as one (``12``, not the settings dict's
    ``12.0``)."""

    def emit(value: SupportsInt | str | None) -> list[str]:
        return [] if value is None else [flag, str(int(value))]

    return emit


def _optional_valued(flag: str) -> _Emit:
    """A flag whose ``None`` is a real choice, spelled as an empty value — the
    ``--highlight-column ''`` rule, not the absence of the flag."""

    def emit(value: object) -> list[str]:
        return [flag, "" if value is None else str(value)]

    return emit


#: An emitter: a setting's value → the argv that sets it.
_Emit = Callable[[Any], list[str]]


def _choice(flag: str) -> _Emit:
    """A choice in its command-line spelling (``Word boxes`` → ``word-boxes``)."""

    def emit(value: object) -> list[str]:
        return [] if value is None else [flag, cli_choice(value)]

    return emit


def _saccade_class_list(flag: str) -> _Emit:
    from .figure_style import NO_SACCADE_TYPES

    def emit(value: Iterable[str] | None) -> list[str]:
        return [] if value is None else [flag, ",".join(value) or NO_SACCADE_TYPES]

    return emit


def _hover_fields(flag: str) -> _Emit:
    def emit(fields: Iterable[str] | None) -> list[str]:
        if fields is None:
            return []
        value, as_json = encode_field_list(fields)
        return [f"{flag}-json" if as_json else flag, value]

    return emit


def _picked_items(flag: str) -> _Emit:
    def emit(names: Iterable[str] | None) -> list[str]:
        text = write_names(names or ())
        if not names:
            return []
        # A leading minus would read as a flag of its own.
        return [f"{flag}={text}"] if text.startswith("-") else [flag, text]

    return emit


def _highlight_column(value: object) -> list[str]:
    """``--highlight-column``. ``None`` is the real request "highlight nothing",
    which the flag spells as an empty string — not the absence of the flag,
    which would leave the default in place."""
    return ["--highlight-column", "" if value is None else str(value)]


def _fixation_flags(
    value: Mapping[str, Any] | None, flag: str = "--fixation-flags"
) -> list[str]:
    """The fixation-classification dict → one ``--fixation-flags`` per category.

    Only categories that are actually doing something are written: an *Off*
    category is the default, and the builder reads a missing one the same way.
    ``flag`` is ``--fixation-flags-b`` for scanpath B's own.
    """
    argv: list[str] = []
    for category, spec in (value or {}).items():
        if not isinstance(spec, dict):
            continue
        mode = str(spec.get("mode") or "Off")
        if mode == "Off":
            continue
        parts = [f"{category}={mode.lower()}"]
        # Only for the two categories that have one — `oob` / `blink` carry a
        # stale default threshold in the app's dict that the CLI would reject.
        if category in FIXATION_DURATION_FLAGS and spec.get("threshold_ms") is not None:
            parts.append(f"threshold_ms={_num(spec['threshold_ms'])}")
        if spec.get("symbol"):
            parts.append(f"symbol={spec['symbol']}")
        if spec.get("color"):
            parts.append(f"color={spec['color']}")
        if category == "tagged" and spec.get("tags"):
            tags = "|".join(quote(tag, safe=" ") for tag in spec["tags"])
            parts.append(f"tags={tags}")
        argv += [flag, ",".join(parts)]
    return argv


def _legend_layout(value: Mapping[str, Any] | None) -> list[str]:
    """The legend placements → one ``--legend-layout`` per legend that was moved.

    A legend left on *auto* throughout is the default and is not written.
    """
    from .plots import legend_is_moved, legend_spec_text, normalize_legend_layout

    argv: list[str] = []
    for kind, spec in normalize_legend_layout(value).items():
        if legend_is_moved(spec):
            argv += [
                "--legend-layout",
                f"{kind.replace('_', '-')}={legend_spec_text(spec)}",
            ]
    return argv


def _compare_fixation_flags(value: Mapping[str, Any] | None) -> list[str]:
    """B's flags. An all-*Off* set still has to be said when A's are
    on, or B would inherit them — so it is spelled as one explicit *off*."""
    argv = _fixation_flags(value, "--fixation-flags-b")
    return argv or ["--fixation-flags-b", "short=off"]


def _heatmap_metric(value: object) -> list[str]:
    # The figure level spells "counts" as None (`build_figure_settings` and
    # `api._figure_kwargs` both translate), so the CLI word has to be put back.
    return ["--heatmap-metric", "counts" if value is None else str(value)]


def _saccade_type_colors(
    value: object, baseline: dict[str, Any] | None = None
) -> list[str]:
    """One ``--saccade-type-colors`` per class color that differs from
    ``baseline`` — the stock classes, or the colors a named ``--palette`` has
    just written (so a stock color it moved is moved back)."""
    if not isinstance(value, dict):
        return []
    from .figure_style import SACCADE_CLASS_COLORS, SACCADE_CLASS_EDITABLE

    reference = baseline if isinstance(baseline, dict) else SACCADE_CLASS_COLORS
    argv: list[str] = []
    for name in SACCADE_CLASS_EDITABLE:
        color = value.get(name)
        if color and str(color).lower() != str(reference.get(name, "")).lower():
            argv += ["--saccade-type-colors", f"{name}={color}"]
    return argv


def _effective_color(key: str, value: object) -> object:
    """``saccade_type_colors=None`` means the stock class colors, so compare
    it as those — otherwise the default palette would read as a change."""
    if key == "saccade_type_colors" and value is None:
        from .figure_style import SACCADE_CLASS_COLORS

        return dict(SACCADE_CLASS_COLORS)
    return value


def _palette_colors(name: str) -> dict[str, Any]:
    """The figure keywords palette ``name`` writes, as `api` expands them."""
    return expand_palette({"palette": name})


def _classes_coloured(settings: dict[str, Any]) -> bool:
    """Whether the reading-class colors are drawn at all. In *One color* they are
    not, so they can be neither a reason to name a palette nor a flag to emit."""
    return settings.get("saccade_color_mode") in ("By type", "Forward / regression")


def _matching_palette(
    settings: dict[str, Any], defaults: dict[str, Any]
) -> tuple[str | None, dict[str, Any]]:
    """The ``--palette`` a CLI snippet can name instead of spelling it out.

    A palette writes eight colors at once, so naming it saves flags. A
    palette matches when every color it writes that the figure draws equals
    the figure's (one whose colors later flags take back would read as if the
    screen used it, while its Palette box said *Custom*); one that explains
    none (the default palette on a stock figure) is not named at all. Of
    those, the one that saves the most flags is named.

    Returns ``(name, colors)`` — the colors the named palette supplies — or
    ``(None, {})``."""
    from .figure_style import PALETTES

    best: tuple[str | None, dict[str, Any]] = (None, {})
    best_score = 0
    for name in PALETTES:
        colors = {k: v for k, v in _palette_colors(name).items() if k in defaults}
        score = 0
        for key, value in colors.items():
            if _inert(key, settings):
                continue
            current = _effective_color(key, settings.get(key, defaults[key]))
            default = _effective_color(key, defaults[key])
            if _comparable(current) == _comparable(value):
                score += int(_comparable(current) != _comparable(default))
            else:
                # A palette is named only when it is the figure's — never
                # one whose colours a later flag has to take back.
                break
        else:
            if score > best_score:
                best, best_score = (name, colors), score
    return best


def _extras_palette(
    state: ViewRequest, defaults: dict[str, Any]
) -> tuple[str | None, dict[str, Any]]:
    """The palette a comparison with C or D names, and the colors it supplies.

    A comparison spells A's and B's styles out, but C's and D's come from the
    palette alone, so a recipe drawing them names it; ``(None, {})`` when it
    draws neither or the palette is the default."""
    compare = state.compare
    if not (state.mode.compares and compare and compare.extras and compare.palette):
        return None, {}
    from .figure_style import DEFAULT_PALETTE

    if compare.palette == DEFAULT_PALETTE:
        return None, {}
    colors = {
        k: v for k, v in _palette_colors(compare.palette).items() if k in defaults
    }
    return compare.palette, colors


def _restate_against_palette(
    kwargs: dict[str, Any],
    settings: dict[str, Any],
    defaults: dict[str, Any],
    palette_colors: dict[str, Any],
) -> dict[str, Any]:
    """The figure keywords to write after ``--palette``: the colors it got right
    dropped, and every one it got wrong restated — a color still at its default
    included, which `figure_kwargs` would not otherwise write."""
    out = dict(kwargs)
    for key, value in palette_colors.items():
        if _inert(key, settings):
            continue
        current = _effective_color(key, settings.get(key, defaults.get(key)))
        if _comparable(current) == _comparable(value):
            out.pop(key, None)
        else:
            out[key] = current
    return out


def _pair(flag: str, sep: str) -> _Emit:
    def emit(value: Sequence[SupportsFloat | str] | None) -> list[str]:
        if not value:
            return []
        first, second = value
        text = f"{_num(first)}{sep}{_num(second)}"
        # A leading minus reads to argparse as another flag (`-5,3` is not a
        # negative *number*), so a negative origin is glued to its flag.
        return [f"{flag}={text}"] if text.startswith("-") else [flag, text]

    return emit


def _two_numbers(flag: str, *, whole: bool = False) -> _Emit:
    """A ``nargs=2`` flag (`--fixation-color-range LO HI`); ``whole`` writes
    each as a whole number, for a flag that takes only those."""
    number = (lambda x: str(int(x))) if whole else _num

    def emit(value: Sequence[SupportsFloat | str] | None) -> list[str]:
        if not value:
            return []
        lo, hi = value
        return [flag, number(lo), number(hi)]

    return emit


def _lowercase(flag: str) -> _Emit:
    """A choice the CLI spells in lower case (`--compare-stimulus b`)."""

    def emit(value: object) -> list[str]:
        return [] if value is None else [flag, str(value).lower()]

    return emit


#: The order `--style-a` / `--style-b` write their keys in — `cli._STYLE_KEYS`.
_STYLE_SPEC_KEYS = (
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


def _style_spec(flag: str) -> _Emit:
    """A per-scanpath style (already reduced to what it changes) → one
    ``--style-a KEY=VALUE,…`` — the spec `cli._parse_style_spec` reads back."""

    def emit(value: object) -> list[str]:
        if not isinstance(value, dict) or not value:
            return []
        # B's filters have flags of their own, not style keys.
        filters = _style_b_filters(value) if flag == "--style-b" else []
        parts = [
            f"{key}={_style_spec_text(key, value[key])}"
            for key in _STYLE_SPEC_KEYS
            if key in value
        ]
        return ([flag, ",".join(parts)] if parts else []) + filters

    return emit


def _style_b_filters(value: dict[str, Any]) -> list[str]:
    """Scanpath B's fixation flags and saccade classes, as their own flags."""
    filters: list[str] = []
    if "fixation_flags" in value:
        filters += _compare_fixation_flags(value["fixation_flags"])
    if "saccade_types" in value:
        filters += _saccade_class_list("--compare-saccade-types")(
            value["saccade_types"]
        )
    return filters


def _style_spec_text(key: str, item: object) -> str:
    """One style value as a ``--style-a`` spec spells it."""
    if key == "marker_size_range":
        lo, hi = cast("Sequence[SupportsInt]", item)
        return f"{int(lo)}:{int(hi)}"
    if key == "hollow_fixations":
        return "true" if item else "false"
    if isinstance(item, (int, float)):
        return _num(item)
    return str(item)


def _num(value: SupportsFloat | str) -> str:
    """Render a number without a pointless trailing ``.0`` (``1310`` not ``1310.0``)."""
    number = float(value)
    return str(int(number)) if number.is_integer() else str(number)


#: figure-setting key → the ``render`` argv it becomes, for the options whose
#: flag is written by hand: the flags not spelled after their option, the
#: composites, the few whose value needs its own spelling on a command line,
#: and the comparison's own call arguments. Every other option's emitter is
#: generated from its `figure_fields` entry (:data:`FIELD_FLAGS`), except the
#: few in :data:`_FLAGLESS` that `cli_snippet` writes itself.
_EMITTERS_BY_HAND: dict[str, Any] = {
    # The co-animation names its two trace labels as loose keywords, so
    # the animation half rides the table; the comparison half is
    # written by hand in `cli_snippet`, because `compare_scanpaths` takes them
    # as one `labels=` pair rather than as figure options. Same two flags.
    "label_a": _valued("--label-a"),
    "label_b": _valued("--label-b"),
    "word_hover_fields": _hover_fields("--word-hover-fields"),
    "fixation_hover_fields": _hover_fields("--fixation-hover-fields"),
    "selected_fixations": _picked_items("--selected-fixations"),
    "selected_words": _picked_items("--selected-words"),
    "highlight_tags": _picked_items("--highlight-tags"),
    "heatmap_metric": _heatmap_metric,
    "highlight_column": _highlight_column,
    "fixation_flags": _fixation_flags,
    "legend_layout": _legend_layout,
    "saccade_type_colors": _saccade_type_colors,
    "saccade_types": _saccade_class_list("--saccade-types"),
    "stimulus_image": _valued("--stimulus-image"),
    "stimulus_image_size": _pair("--stimulus-image-size", "x"),
    "stimulus_image_origin": _pair("--stimulus-image-origin", ","),
    "word_hover_measure": _optional_valued("--word-hover-measure"),
    # A flag of its own, not implied by `--canvas`: a figure cropped to its
    # data rather than framed on the full monitor has to say so, or it
    # reproduces framed on the monitor.
    # The comparison's (and the co-animation's) own options.
    "show_legend": _switch("--show-legend", "--no-show-legend"),
    "compare_stimulus": _lowercase("--compare-stimulus"),
    "style_a": _style_spec("--style-a"),
    "style_b": _style_spec("--style-b"),
    # The co-animation's B flags.
    "fixation_flags_b": _compare_fixation_flags,
    "stimulus_image_b": _valued("--stimulus-image-b"),
    "stimulus_image_size_b": _pair("--stimulus-image-size-b", "x"),
    "stimulus_image_origin_b": _pair("--stimulus-image-origin-b", ","),
}

#: Options a snippet never writes as a flag but `render` still sets: the
#: raw-gaze layer follows the table `--raw-gaze` loads.
_UNEMITTED_FLAGS: Mapping[str, tuple[str, ...]] = {
    "autoplay": ("--autoplay", "--no-autoplay"),
    "playback_speed": ("--playback-speed",),
    "layout": ("--layout",),
    "show_raw_gaze": ("--show-raw-gaze", "--no-show-raw-gaze", "--raw-gaze"),
}

#: Options of a kind a flag could be generated for that the table leaves
#: alone: the replay's speed and autoplay and the comparison's layout are
#: call arguments, the drift connectors ride ``--drift-connectors``.
_FLAGLESS = frozenset({"show_connectors", *_UNEMITTED_FLAGS})

#: The kinds of option whose flag and emitter are generated: one value, or two
#: numbers, each spelled as itself.
_GENERATED_KINDS = (Switch, Number, Color, Choice, Column, Text, Pair)

#: The options whose ``render`` flag (`cli._add_field_flag`) and snippet
#: emitter are both generated from their `figure_fields` entry, in its order.
FIELD_FLAGS: tuple[str, ...] = tuple(
    option.name
    for option in FIELDS
    if isinstance(option, _GENERATED_KINDS)
    and option.name not in _EMITTERS_BY_HAND
    and option.name not in _FLAGLESS
)


def field_flag(name: str) -> str:
    """The canonical command-line spelling of a figure field."""
    return "--" + name.replace("_", "-")


def _field_emitter(option: Field) -> _Emit:
    """The argv a generated flag writes for its option's value."""
    flag = field_flag(option.name)
    match option:
        case Switch():
            return _switch(flag, "--no-" + flag[2:])
        case Number(integer=True):
            return _int_valued(flag)
        case Choice():
            return _choice(flag)
        case Pair(integer=whole):
            return _two_numbers(flag, whole=whole)
        case Number() | Color() | Column() | Text():
            return _valued(flag)
        case Many() | Composite() | Context():
            raise TypeError(
                f"No flag is generated for {option.name}, a {type(option).__name__}."
            )
        case _:
            assert_never(option)


#: figure-setting key → the ``render`` argv it becomes. A key **absent** from
#: this table has no CLI flag; :func:`cli_snippet` reports those rather than
#: dropping them, which is what keeps the four-surface rule honest here.
_CLI_EMITTERS: dict[str, Any] = {
    **_EMITTERS_BY_HAND,
    **{name: _field_emitter(BY_NAME[name]) for name in FIELD_FLAGS},
}


def _flag_constants(code: CodeType) -> Iterator[str]:
    """The ``--flag`` strings a function's code (and the code nested in it)
    spells."""
    for constant in code.co_consts:
        if isinstance(constant, str) and constant.startswith("--"):
            yield constant
        elif isinstance(constant, CodeType):
            yield from _flag_constants(constant)


def option_flags(name: str) -> tuple[str, ...]:
    """The ``render`` flags that set the figure option ``name``, in the order
    the snippet's emitter names them; empty for an option no flag sets.

    Most emitters are closures over their flags (``_valued("--x")``); the
    rest spell theirs in their code or as a default argument. Read from the
    compiled function, so it needs no source file."""
    emitter = _CLI_EMITTERS.get(name)
    if emitter is None:
        return _UNEMITTED_FLAGS.get(name, ())
    held = [
        *(cell.cell_contents for cell in emitter.__closure__ or ()),
        *(emitter.__defaults__ or ()),
    ]
    flags = [v for v in held if isinstance(v, str) and v.startswith("--")]
    if not flags:
        flags = list(_flag_constants(emitter.__code__))
    return tuple(dict.fromkeys(flags))


# ---------------------------------------------------------------------------
# Emitters
# ---------------------------------------------------------------------------
def python_literal(value: object) -> str:
    """A Python literal for a settings value.

    ``repr`` is right for everything the settings dict holds (strings, numbers,
    bools, tuples, lists, dicts of those) — the one thing worth normalizing is a
    tuple, which reads better than a list for a fixed-arity pair."""
    if isinstance(value, tuple):
        inner = ", ".join(python_literal(item) for item in value)
        return f"({inner})" if len(value) != 1 else f"({inner},)"
    if isinstance(value, list):
        return "[" + ", ".join(python_literal(item) for item in value) + "]"
    if isinstance(value, dict):
        return (
            "{"
            + ", ".join(
                f"{python_literal(k)}: {python_literal(v)}" for k, v in value.items()
            )
            + "}"
        )
    return repr(value)


def one_or_list(paths: Iterable[object]) -> str | list[str]:
    """One path stays a string; several stay a list — both are accepted."""
    items = [str(p) for p in paths]
    return items[0] if len(items) == 1 else items


#: What a snippet names for a raw-gaze table it can't name — one that was
#: uploaded into the app, like `_IMAGE_PLACEHOLDER` for an uploaded image.
RAW_GAZE_PLACEHOLDER = "raw_gaze.csv"


def draws_raw_gaze(state: ViewRequest) -> bool:
    """Whether the figure on screen draws a raw-gaze layer."""
    return bool(state.settings.get("show_raw_gaze"))


def _draws_primary_raw_gaze(state: ViewRequest) -> bool:
    """Whether A's dataset's samples are loaded — every drawn layer except a
    comparison whose samples all come from B's dataset."""
    return draws_raw_gaze(state) and (
        state.compare is None or state.compare.primary_raw_gaze
    )


#: What a snippet names for B's raw gaze when it can't name the file.
B_RAW_GAZE_PLACEHOLDER = "B_RAW_GAZE"


def _second_raw_gaze(state: ViewRequest) -> list[str] | None:
    """B's raw-gaze paths when the comparison draws a second dataset's samples,
    or B has nothing else (as `_extra_sources` passes C's and D's), or its
    placeholder when they can't be named, else ``None``."""
    other = second_dataset(state)
    if other is None or other.files.raw_gaze is None:
        return None
    if not (other.files.samples_only or draws_raw_gaze(state)):
        return None
    return list(other.files.raw_gaze) or [B_RAW_GAZE_PLACEHOLDER]


def _finds_b_in_samples(state: ViewRequest, source: SnippetSource) -> bool:
    """A comparison whose B may be one only A's dataset's samples have: they
    are what B is looked up in, so they are loaded whether or not the layer
    is drawn. Known when the app says so; a source that names its samples'
    files (`render --print-code`, `figure_code`) loads them for any B of
    its own dataset, since it does not know which tables B is in."""
    return (
        state.mode.compares
        and state.compare is not None
        and not second_dataset(state)
        and (state.compare.b.found_in_samples or _raw_gaze_paths(source) is not None)
    )


def _reads_annotations(source: SnippetSource, state: ViewRequest) -> bool:
    """Whether the figure marks flagged or tagged items, which the snippet reads
    from an exported file."""
    extras = state.compare.extras if state.compare is not None else ()
    settings = [state.settings, *(reading.style or {} for reading in extras)]
    return source.kind != SOURCE_RAW_GAZE and any(map(highlighted_kinds, settings))


def _loads_primary_raw_gaze(state: ViewRequest, source: SnippetSource) -> bool:
    """Whether the recipe loads A's dataset's samples: to draw them, or to
    find a B only they have."""
    return _draws_primary_raw_gaze(state) or _finds_b_in_samples(state, source)


def _passes_raw_gaze(source: SnippetSource, state: ViewRequest) -> bool:
    """Whether the builder call names ``raw_gaze=raw_gaze``.

    Wherever the layer is drawn — and always for a raw-gaze-only source,
    whose samples are the data the trial is looked up in, or a B only the
    samples have."""
    return _loads_primary_raw_gaze(state, source) or (
        source.kind == SOURCE_RAW_GAZE and state.mode is Mode.STATIC
    )


def _raw_gaze_layer_off(source: SnippetSource, state: ViewRequest) -> bool:
    """A raw-gaze-only figure with the layer switched off.

    `plot_scanpath` turns the layer on for the frame it is handed, and on a
    samples-only source the frame is always handed (it is the data), so *off*
    has to be written out — ``show_raw_gaze=False`` / ``--no-show-raw-gaze`` — or
    the recipe would draw the samples the figure on screen does not. So for
    a B only A's samples have, and a C or D of a dataset of samples alone."""
    if not draws_raw_gaze(state) and (
        _finds_b_in_samples(state, source)
        or any(loaded and loaded.raw_gaze for loaded in _extra_sources(state))
    ):
        return True
    return (
        source.kind == SOURCE_RAW_GAZE
        and state.mode is Mode.STATIC
        and not state.settings.get("show_raw_gaze", True)
    )


def _raw_gaze_paths(source: SnippetSource) -> list[str] | None:
    paths = source.options.get("raw_gaze")
    if not paths:
        return None
    return [str(paths)] if isinstance(paths, str) else [str(p) for p in paths]


#: The built-in sources that ship their own raw gaze: how a snippet loads it
#: in Python and on the command line.
_BUNDLED_RAW_GAZE = {
    SOURCE_DEMO: ("sps.load_sample_raw_gaze()", "--sample-raw-gaze"),
}


def raw_gaze_named(source: SnippetSource) -> bool:
    """A table the snippet can name: given as a path, or a built-in's own."""
    return _raw_gaze_paths(source) is not None or source.kind in _BUNDLED_RAW_GAZE


def raw_gaze_python(source: SnippetSource) -> str:
    paths = _raw_gaze_paths(source)
    if paths is None and source.kind in _BUNDLED_RAW_GAZE:
        return f"raw_gaze = {_BUNDLED_RAW_GAZE[source.kind][0]}"
    target = python_literal(one_or_list(paths or [RAW_GAZE_PLACEHOLDER]))
    schema = source.options.get("raw_gaze_schema")
    extra = f", raw_gaze_schema={python_literal(schema)}" if schema else ""
    if derive := source.options.get("derive"):
        extra += f", derive={python_literal(derive)}"
    extra += "".join(f", {a}" for a in _reading_arguments(source, samples=True))
    return f"raw_gaze = sps.load_raw_gaze({target}{extra})"


def raw_gaze_cli(source: SnippetSource) -> list[str]:
    paths = _raw_gaze_paths(source)
    if paths is None and source.kind in _BUNDLED_RAW_GAZE:
        return [_BUNDLED_RAW_GAZE[source.kind][1]]
    argv = ["--raw-gaze", *(paths or [RAW_GAZE_PLACEHOLDER])]
    schema = source.options.get("raw_gaze_schema")
    if schema:
        argv += ["--raw-gaze-schema", json.dumps(schema, separators=(",", ":"))]
    # `--derive` and the reading flags serve every table, so the words' and
    # fixations' flags already carry them when they are loaded too.
    if source.kind == SOURCE_RAW_GAZE:
        argv += _derive_cli(source.options) + _reading_cli(source)
    return argv


#: What a snippet loads scanpath B from when it comes from a second
#: dataset whose files it cannot name (an upload, a corpus the app opened).
B_WORDS_PLACEHOLDER = "B_WORDS"
B_FIXATIONS_PLACEHOLDER = "B_FIXATIONS"
#: `render`'s own default for `--compare-dataset-name` (and `compare_scanpaths`'
#: for `dataset_b=`), so the CLI half writes the flag only when it differs.
DEFAULT_DATASET_B = "Dataset B"


def second_dataset(state: ViewRequest) -> ComparedReading | None:
    """Scanpath B when it comes from a second dataset, else ``None``.

    B's ids then belong to *that* corpus, so both halves load its
    tables and name B in them — ``words_b=`` / ``fixations_b=`` in Python,
    ``--compare-words`` / ``--compare-fixations`` beside ``--compare-participant`` on
    the CLI — rather than looking B's reader up in A's corpus.
    """
    compare = state.compare
    if not state.mode.compares or compare is None or not compare.b.dataset:
        return None
    return compare.b


def _other_datasets(state: ViewRequest) -> tuple[ComparedReading, ...]:
    """B, C and D, those of them from another dataset than A's."""
    if not state.mode.compares or state.compare is None:
        return ()
    readings = (state.compare.b, *state.compare.extras)
    return tuple(reading for reading in readings if reading.dataset)


@dataclass(frozen=True)
class _ExtraSource:
    """Where a recipe takes scanpath C or D of another dataset from."""

    #: The letter of the ``words_<letter>`` / ``fixations_<letter>`` it is
    #: looked up in: its own, or that of an earlier reading of the same
    #: tables, which the recipe does not load twice.
    tables: str
    #: The variable holding its samples, when the recipe passes them.
    raw_gaze: str | None
    #: The samples' paths, or the placeholder of the reading they are loaded
    #: for, when the recipe passes them.
    raw_gaze_paths: list[str]
    #: The letter of its ``render`` flags (``--compare-words-c``): by
    #: position, as ``--compare-extra`` adds C, then D.
    flag_letter: str

    def owns(self, letter: str) -> bool:
        """Whether this reading's own variables hold its tables."""
        return self.tables == letter.lower()

    def owns_raw_gaze(self, letter: str) -> bool:
        """Whether this reading's own variable holds its samples."""
        return self.raw_gaze == f"raw_gaze_{letter.lower()}"


def _tables_key(reading: ComparedReading) -> tuple[object, ...]:
    """What makes two readings' tables the same load."""
    files = reading.files
    return (
        reading.dataset,
        files.words,
        files.fixations,
        files.samples_only,
        files.loader,
        json.dumps(dict(files.loader_options), sort_keys=True, default=str),
        json.dumps(dict(files.schemas), sort_keys=True, default=str),
        json.dumps(list(files.derive), sort_keys=True, default=str),
    )


def _extra_sources(state: ViewRequest) -> tuple[_ExtraSource | None, ...]:
    """`_ExtraSource` for each of C and D from another dataset, ``None`` for
    one of A's dataset. A co-animation does not replay C's or D's samples,
    so the recipe passes them only to a comparison that draws raw gaze, or
    for a reading that has nothing else."""
    compare = state.compare if state.mode.compares else None
    if compare is None:
        return ()
    loaded: dict[tuple[object, ...], str] = {}
    loaded_gaze: dict[tuple[object, ...], str] = {}
    if (other := second_dataset(state)) is not None:
        loaded[_tables_key(other)] = "b"
        if _second_raw_gaze(state) is not None:
            loaded_gaze[(*_tables_key(other), other.files.raw_gaze)] = "raw_gaze_b"
    sources: list[_ExtraSource | None] = []
    for position, reading in enumerate(compare.extras):
        if not reading.dataset:
            sources.append(None)
            continue
        letter = reading.letter.lower()
        files = reading.files
        tables = loaded.setdefault(_tables_key(reading), letter)
        gaze, paths = None, []
        if files.raw_gaze is not None and (
            files.samples_only or (draws_raw_gaze(state) and not state.mode.animates)
        ):
            gaze = loaded_gaze.setdefault(
                (*_tables_key(reading), files.raw_gaze), f"raw_gaze_{letter}"
            )
            owner = gaze.removeprefix("raw_gaze_").upper()
            paths = list(files.raw_gaze) or [f"{owner}_RAW_GAZE"]
        sources.append(_ExtraSource(tables, gaze, paths, "cd"[position]))
    return tuple(sources)


def _extra_datasets_python(state: ViewRequest) -> list[str]:
    """The lines loading C's and D's own datasets, each set of tables once."""
    compare = state.compare if state.mode.compares else None
    if compare is None:
        return []
    keep = kept_columns(state.settings)
    lines: list[str] = []
    for reading, loaded in zip(compare.extras, _extra_sources(state), strict=True):
        if loaded is None:
            continue
        if loaded.owns(reading.letter):
            lines += _dataset_python(reading, keep)
        else:
            lines += _setup_python(reading)
        if loaded.raw_gaze is not None and loaded.owns_raw_gaze(reading.letter):
            lines.append(
                _raw_gaze_load_python(loaded.raw_gaze, loaded.raw_gaze_paths, reading)
            )
    return lines


def _raw_gaze_load_python(name: str, paths: list[str], reading: ComparedReading) -> str:
    """``name = sps.load_raw_gaze(…)`` for a reading of another dataset, or a
    built-in dataset's own samples."""
    if _bundles_raw_gaze(reading):
        return f"{name} = {_BUNDLED_RAW_GAZE[reading.files.loader][0]}"
    schema = reading.files.schemas.get("raw_gaze_schema")
    extra = f", raw_gaze_schema={python_literal(schema)}" if schema else ""
    if derive := reading.files.derive:
        extra += f", derive={python_literal(list(derive))}"
    if size := reading.files.screen_size:
        extra += f", screen_size={size}"
    return f"{name} = sps.load_raw_gaze({python_literal(one_or_list(paths))}{extra})"


def dataset_loaders() -> dict[str, tuple[str, ...]]:
    """The options of each loader that reads a dataset by name: the built-in
    ones take none, a public corpus its folder and its own."""
    return {
        SOURCE_DEMO: (),
        SOURCE_SYNTHETIC: (),
        **{
            corpus.key: ("root", *(option.keyword for option in corpus.options))
            for corpus in CORPORA
        },
    }


def _bundles_raw_gaze(reading: ComparedReading) -> bool:
    """Whether a script loads a reading's samples from its built-in dataset."""
    return not reading.files.raw_gaze and reading.files.loader in _BUNDLED_RAW_GAZE


def _names_its_tables(reading: ComparedReading) -> bool:
    """Whether the recipe reads another dataset's reading from tables it can
    name, or from samples alone, rather than from placeholders."""
    files = reading.files
    return bool(files.samples_only or files.words or files.fixations)


def _loader_python(reading: ComparedReading) -> list[str]:
    """The loader call of a built-in or public dataset, into a reading's own
    ``words_b`` / ``fixations_b`` (``_c`` for C, …)."""
    files, suffix = reading.files, reading.letter.lower()
    write, _ = SOURCE_WRITERS[files.loader]
    source = SnippetSource(files.loader, options=dict(files.loader_options))
    call = "words, fixations = "
    return [
        f"words_{suffix}, fixations_{suffix} = {line.removeprefix(call)}"
        if line.startswith(call)
        else line
        for line in write(source)
        if line
    ]


def _dataset_tables(
    reading: ComparedReading, owner: str | None = None
) -> tuple[list[Any], list[Any]]:
    """The words / fixations paths of a reading of another dataset than A's:
    the ones it was read from, when there are any (either may be absent, as
    `render` allows), else both placeholders (``B_WORDS`` / ``B_FIXATIONS``
    for B, ``C_WORDS`` / … for C). ``owner`` is the letter of the reading
    whose placeholders name the same tables, when an earlier one does."""
    files = reading.files
    if _names_its_tables(reading):
        return list(files.words), list(files.fixations)
    letter = (owner or reading.letter).upper()
    return [f"{letter}_WORDS"], [f"{letter}_FIXATIONS"]


def _dataset_python(reading: ComparedReading, keep: list[str]) -> list[str]:
    """The lines loading a reading of another dataset than A's into
    ``words_b`` / ``fixations_b`` (``_c`` for C, …), and its screen into
    ``setup_b``."""
    suffix = reading.letter.lower()
    which = "a second" if reading.letter == "B" else "another"
    lines = [f"# Scanpath {reading.letter} is from {which} dataset, {reading.dataset}."]
    if reading.files.samples_only:
        lines.append(f"words_{suffix}, fixations_{suffix} = None, None")
    elif reading.files.loader:
        lines += _loader_python(reading)
    else:
        words, fixations = _dataset_tables(reading)
        lines += [
            f"words_{suffix}, fixations_{suffix} = sps.load_scanpath_data(",
            f"    {python_literal(one_or_list(words) if words else None)},",
            f"    {python_literal(one_or_list(fixations) if fixations else None)},",
            *_schema_python(reading.files.schemas),
            *_derive_python({"derive": reading.files.derive}),
            *(
                [f"    screen_size={size},"]
                if (size := reading.files.screen_size)
                else []
            ),
            *([f"    keep_columns={python_literal(keep)},"] if keep else []),
            ")",
        ]
    return lines + _setup_python(reading)


def _screen_arguments(
    canvas: tuple[int, int], provenance: Provenance, indent: str
) -> list[str]:
    """The screen snapshot the overlay and co-animation checks read."""
    return [
        f"{indent}canvas_width={int(canvas[0])},",
        f"{indent}canvas_height={int(canvas[1])},",
        f"{indent}screen_provenance=sps.Provenance.{provenance.name},",
    ]


def _setup_python(reading: ComparedReading) -> list[str]:
    """``setup_b = sps.SetupSnapshot(…)`` (``setup_c`` for C, …) for a reading
    whose screen is stated, else nothing."""
    if not reading.canvas:
        return []
    return [
        f"setup_{reading.letter.lower()} = sps.SetupSnapshot(",
        *_screen_arguments(reading.canvas, reading.files.screen_provenance, "    "),
        ")",
    ]


def _second_dataset_kwargs(reading: ComparedReading) -> list[str]:
    kwargs = [
        "words_b=words_b",
        "fixations_b=fixations_b",
        f"dataset_b={python_literal(reading.dataset)}",
    ]
    if reading.canvas:
        kwargs.append("setup_b=setup_b")
    return kwargs


def _second_dataset_cli(reading: ComparedReading, *, explicit: bool) -> list[str]:
    words, fixations = _dataset_tables(reading)
    argv: list[str] = []
    for flag, paths, schema_flag, option in (
        ("--compare-words", words, "--compare-word-schema", "word_schema"),
        (
            "--compare-fixations",
            fixations,
            "--compare-fixation-schema",
            "fixation_schema",
        ),
    ):
        if not paths:
            continue
        argv += [flag, *paths]
        if schema := reading.files.schemas.get(option):
            argv += [schema_flag, json.dumps(schema, separators=(",", ":"))]
    # One set of rules for every table of B's, its samples included.
    argv += _derive_cli({"derive": reading.files.derive}, "--compare-derive")
    if explicit or reading.dataset != DEFAULT_DATASET_B:
        argv += ["--compare-dataset-name", str(reading.dataset)]
    if reading.canvas:
        width, height = (int(v) for v in reading.canvas)
        argv += ["--canvas-b", f"{width}x{height}"]
    return argv


def python_snippet(
    source: SnippetSource,
    state: ViewRequest,
    *,
    explicit: bool = False,
    output: str = "",
    save_kwargs: dict[str, Any] | None = None,
) -> str:
    """The ``scanpath_studio.api`` code that rebuilds ``state``'s figure.

    ``output``, when given, appends the save line for that path — the same
    ``api.save_figure`` the CLI would call, with ``save_kwargs`` carrying any
    non-default raster geometry (``--width`` / ``--height`` / ``--scale``) so a
    translated invocation writes the same-sized file, not just the same
    picture.

    The code is written in parts, each its own function below: loading the
    data, picking the trial, and the builder call's readings, data, layout,
    named arguments and figure options."""
    state = _with_own_pages(state)
    loader, _ = SOURCE_WRITERS.get(source.kind, SOURCE_WRITERS[SOURCE_UNKNOWN])
    source = with_kept_columns(source, state)
    other = second_dataset(state)
    raw_gaze_b = _second_raw_gaze(state)
    lines = _python_loading_lines(source, state, loader(source), raw_gaze_b)

    participant, trial = python_literal(state.participant), python_literal(state.trial)
    if not (state.participant and state.trial):
        lines += _python_first_trial_lines(source, state)
        participant, trial = "participant", "trial"
    settings_file = source.options.get("settings_file")
    func, args = _python_reading_args(state, settings_file, (participant, trial))
    if other is not None:
        args += _second_dataset_kwargs(other)
    args += _python_data_args(source, state, raw_gaze_b)

    call = [f"fig = sps.{func}("]
    call += [f"    {arg}," for arg in args]
    if state.mode is Mode.COMPARISON:
        call += _python_layout_lines(
            state.compare or Comparison(), named=bool(settings_file or explicit)
        )
    call += _python_named_arguments(state, explicit=explicit)
    call += python_option_lines(source, state, explicit=explicit)
    call.append(")")
    lines += call

    if output:
        extra = "".join(
            f", {name}={python_literal(value)}"
            for name, value in (save_kwargs or {}).items()
        )
        lines += ["", f"sps.save_figure(fig, {python_literal(output)}{extra})"]
    if source.note:
        lines = [*comment_lines(source.note), ""] + lines
    return "\n".join(lines)


def _python_named_arguments(state: ViewRequest, *, explicit: bool) -> list[str]:
    """A bare canvas would tell the comparison that A's screen was measured."""
    compare = state.compare if state.mode.compares else None
    lines: list[str] = []
    for name, value in state.call_arguments(explicit=explicit):
        if (
            name == "canvas_size"
            and state.canvas
            and compare
            and compare.primary_screen_provenance != Provenance.MEASURED
        ):
            lines += [
                "    setup=sps.SetupSnapshot(",
                *_screen_arguments(
                    state.canvas, compare.primary_screen_provenance, "        "
                ),
                "    ),",
            ]
        else:
            lines.append(f"    {name}={python_literal(value)},")
    return lines


def _python_loading_lines(
    source: SnippetSource,
    state: ViewRequest,
    loaded: list[str],
    raw_gaze_b: list[str] | None,
) -> list[str]:
    """The imports and the lines that load every table the figure draws:
    ``loaded`` (the source's own loader lines), its images and raw gaze, and
    each other dataset's."""
    other = second_dataset(state)
    lines = ["import scanpath_studio as sps", ""]
    lines += loaded
    if writes_image_folder(source, state):
        lines += image_folder_python(source)
    # A raw-gaze-only source loaded its samples as its data half already.
    if _loads_primary_raw_gaze(state, source) and source.kind != SOURCE_RAW_GAZE:
        lines.append(raw_gaze_python(source))
    if _reads_annotations(source, state):
        lines.append(
            "words, fixations = sps.add_annotations("
            f"words, fixations, {python_literal(ANNOTATIONS_PLACEHOLDER)})"
        )
    lines += eye_python(
        source, state.eye, samples=_loads_primary_raw_gaze(state, source)
    )
    if other is not None:
        lines += _dataset_python(other, kept_columns(state.settings))
    if raw_gaze_b is not None:
        # Only a second dataset brings B's own samples, so `other` is set.
        assert other is not None
        lines.append(_raw_gaze_load_python("raw_gaze_b", raw_gaze_b, other))
    lines += _extra_datasets_python(state)
    lines.append("")
    return lines


def eye_python(source: SnippetSource, eye: str | None, *, samples: bool) -> list[str]:
    """Keep only ``eye``'s rows of each loaded table that has an eye."""
    if not eye:
        return []
    samples_only = source.kind == SOURCE_RAW_GAZE
    lines = []
    if not samples_only:
        lines.append(f"fixations = sps.choose_eye(fixations, {python_literal(eye)})")
    if samples_only or samples:
        lines.append(f"raw_gaze = sps.choose_eye(raw_gaze, {python_literal(eye)})")
    return lines


def _python_first_trial_lines(source: SnippetSource, state: ViewRequest) -> list[str]:
    """Pick the first trial that matches what ``state`` names of it.

    An unnamed trial is `render`'s "first available", so the Python half
    picks that same one rather than quoting `participant=''`, which matches
    no trial and would raise on the snippet's first run."""
    lines = [
        "trials = sps.list_trials(words, fixations, raw_gaze=raw_gaze)"
        if _passes_raw_gaze(source, state)
        else "trials = sps.list_trials(words, fixations)"
    ]
    # `list_trials` names its two columns as the dataset does
    # (participant, then trial), so they are picked by position.
    for position, value in ((0, state.participant), (1, state.trial)):
        if value:
            lines.append(
                f"trials = trials[trials.iloc[:, {position}] == {python_literal(value)}]"
            )
    return [*lines, "participant, trial = trials.iloc[0]", ""]


def _python_reading_args(
    state: ViewRequest, settings_file: object, ids: tuple[str, str]
) -> tuple[str, list[str]]:
    """The builder to call and the arguments naming its readings: A's
    ``ids`` (as written in the code) and B's."""
    participant, trial = ids
    args = ["words", "fixations"]
    if settings_file:
        args += [
            python_literal(settings_file),
            f"participant={participant}",
            f"trial={trial}",
            f"mode={python_literal(state.mode.value)}",
        ]
        if state.mode.compares:
            args.append(f"trial_b={python_literal(state.second_ids)}")
        return "figure_from_settings", args
    if state.mode is Mode.COMPARISON:
        args.append(f"({participant}, {trial})")
        args.append(python_literal(state.second_ids))
    else:
        args.append(f"participant={participant}")
        args.append(f"trial={trial}")
        # A co-animation names B the way `compare_scanpaths` does — in B's
        # own frames when it comes from a second dataset, which `trial_b=`
        # alone would look up in this corpus.
        if state.mode is Mode.CO_REPLAY:
            args.append(f"trial_b={python_literal(state.second_ids)}")
    return _API_FUNCTION[state.mode.builder], args


def _python_data_args(
    source: SnippetSource, state: ViewRequest, raw_gaze_b: list[str] | None
) -> list[str]:
    """The builder call's C and D and its raw gaze."""
    args = []
    if state.mode.compares and state.compare is not None and state.compare.extras:
        args.append(f"extra_scanpaths={_extra_scanpaths_py(state)}")
    if _passes_raw_gaze(source, state):
        args.append("raw_gaze=raw_gaze")
    if raw_gaze_b is not None:
        args.append("raw_gaze_b=raw_gaze_b")
    if _raw_gaze_layer_off(source, state):
        args.append("show_raw_gaze=False")
    return args


def _python_layout_lines(compare: Comparison, *, named: bool) -> list[str]:
    """A comparison's layout, stimulus and labels; ``named`` writes the first
    two even at their defaults."""
    lines = []
    if named or compare.layout != "overlay":
        lines.append(f"    layout={python_literal(compare.layout)},")
    if named or compare.compare_stimulus != "both":
        lines.append(
            f"    compare_stimulus={python_literal(compare.compare_stimulus)},"
        )
    # Emitted only when set, `explicit` included: the default is `None`,
    # and the labels it stands for are composed by the builder from the
    # trial ids. Writing `labels=None` would be accurate but useless, and
    # writing the auto pair would freeze a derived value into the recipe.
    if compare.labels:
        lines.append(f"    labels={python_literal(tuple(compare.labels))},")
    return lines


def python_option_lines(
    source: SnippetSource, state: ViewRequest, *, explicit: bool
) -> list[str]:
    """The figure options the call passes: those that differ from the
    builder's defaults (all of them when ``explicit``), restated against a
    palette when one is named."""
    settings, defaults = _snippet_options(
        state.settings, state.mode, state.compare, explicit=explicit
    )
    kwargs = _figure_kwargs(settings, state.mode, defaults, explicit=explicit)
    palette, palette_colors = _extras_palette(state, defaults)
    if palette:
        kwargs = {
            "palette": palette,
            **_restate_against_palette(kwargs, settings, defaults, palette_colors),
        }
    kwargs.update(_file_label_overrides(source, state))
    lines = []
    for name, value in kwargs.items():
        if name == "highlight_style" and value == "None":
            value = None  # no marking is Python's None, not 'None'
        lines.append(f"    {name}={python_literal(value)},")
    return lines


def comment_lines(note: str, width: int = 79) -> list[str]:
    """``note`` as wrapped ``#`` lines, without the Markdown the app renders it
    with — in a ``.py`` file ``**`` and backticks would show literally."""
    import textwrap

    plain = note.replace("**", "").replace("`", "")
    return [f"# {line}" for line in textwrap.wrap(plain, width - 2)]


def _extra_scanpaths_py(state: ViewRequest) -> str:
    """``extra_scanpaths=``'s value: a bare pair for a single-screen reading
    of A's dataset under its default name, look, filters and window, else a
    `CompareScanpath` naming its own dataset's tables and what differs."""
    compare = state.compare or Comparison()
    items = []
    for reading, recipe, loaded in zip(
        compare.extras, _extra_recipes(state), _extra_sources(state), strict=True
    ):
        fields = [python_literal(reading.ids)]
        if loaded is not None:
            fields += [
                f"words=words_{loaded.tables}",
                f"fixations=fixations_{loaded.tables}",
                f"dataset={python_literal(reading.dataset)}",
            ]
            if loaded.raw_gaze is not None:
                fields.append(f"raw_gaze={loaded.raw_gaze}")
            if reading.canvas:
                fields.append(f"setup=setup_{reading.letter.lower()}")
        for name, value in (
            ("screen", reading.screen),
            ("label", reading.label),
            ("style", recipe.style),
            ("fixation_index_range", recipe.window),
            ("fixation_flags", recipe.fixation_flags),
        ):
            if value is not None:
                fields.append(f"{name}={python_literal(value)}")
        items.append(
            fields[0]
            if len(fields) == 1
            else f"sps.CompareScanpath({', '.join(fields)})"
        )
    return f"[{', '.join(items)}]"


@dataclass(frozen=True)
class _ExtraRecipe:
    """What a recipe says of scanpath C or D beyond its reading."""

    #: What its style changes, its filters among them in a comparison.
    style: dict[str, Any] | None
    #: Its own fixation window.
    window: tuple[int, int] | None
    #: Its own fixation flags in a replay, which takes them apart from its
    #: look (``CompareScanpath.fixation_flags``).
    fixation_flags: dict[str, Any] | None


def _extra_recipes(state: ViewRequest) -> tuple[_ExtraRecipe, ...]:
    """`_ExtraRecipe` for each of ``compare.extras``.

    A style is measured, as `compare_style_delta` measures A's and B's,
    against what the recipe would draw without it: the reading's palette
    colours for the letter it takes in the recipe. Filters equal to the
    figure's are left out, as the reading draws under the figure's without
    its own. A replay takes only the fixation and saccade looks, and its
    flags apart."""
    compare = state.compare or Comparison()
    recipes = []
    for position, reading in enumerate(compare.extras):
        style = _drop_inherited_filters(dict(reading.style or {}), state.settings)
        flags = None
        if state.mode.animates:
            flags = style.pop("fixation_flags", None)
            style = {
                k: v
                for k, v in style.items()
                if k not in STATIC_COMPARISON_LAYER_STYLES and k != "saccade_types"
            }
        window = reading.window
        recipes.append(
            _ExtraRecipe(
                style=_extra_style_delta(state, style, position + 2),
                window=(int(window[0]), int(window[1])) if window else None,
                fixation_flags=flags,
            )
        )
    return tuple(recipes)


def _extra_style_delta(
    state: ViewRequest, style: dict[str, Any], idx: int
) -> dict[str, Any] | None:
    """What ``style`` changes for the reading the recipe draws as scanpath
    ``idx``, against its palette colours there, which it keeps where it names
    none of its own."""
    if not style:
        return None
    from .figure_style import DEFAULT_PALETTE, comparison_palette_style
    from .plots import comparison_scanpath_style, normalize_palette

    compare = state.compare or Comparison()
    palette = (
        normalize_palette(compare.palette)
        if compare.palette and compare.palette != DEFAULT_PALETTE
        else None
    )
    msr = state.settings.get("marker_size_range")
    kwargs = {"default_marker_size_range": tuple(msr)} if msr else {}
    baseline = comparison_palette_style(palette, idx) if palette else None
    base = comparison_scanpath_style(idx, baseline, **kwargs)
    drawn = comparison_scanpath_style(idx, {**(baseline or {}), **style}, **kwargs)
    delta = {
        key: drawn[key]
        for key in drawn
        if _comparable(drawn[key]) != _comparable(base.get(key))
    }
    return delta or None


def _extra_scanpaths_cli(state: ViewRequest) -> list[str]:
    """``--compare-extra`` for each of C and D, then ``--compare-extra-screen``
    and ``--compare-extra-label`` up to the last one given (an empty one keeps
    a reading's first screen, or its default name), then ``--style-c`` /
    ``--style-d`` for each whose style changes anything."""
    from .compared_readings import compare_value

    compare = state.compare or Comparison()
    argv: list[str] = []
    extras = compare.extras
    for reading in extras:
        argv += id_argument("--compare-extra", compare_value(*reading.ids))
    for flag, values in (
        ("--compare-extra-screen", [reading.screen for reading in extras]),
        ("--compare-extra-label", [reading.label for reading in extras]),
    ):
        given = [value or "" for value in values]
        while given and not given[-1]:
            given.pop()
        for value in given:
            argv += id_argument(flag, value)
    for letter, recipe in zip("cd", _extra_recipes(state), strict=False):
        argv += _extra_recipe_cli(letter, recipe)
    for reading, loaded in zip(extras, _extra_sources(state), strict=True):
        if loaded is not None:
            argv += _extra_dataset_cli(reading, loaded)
    return argv


def _extra_dataset_cli(reading: ComparedReading, loaded: _ExtraSource) -> list[str]:
    """``--compare-words-c`` and the rest of C's own dataset (``-d`` for D):
    its tables, their mappings, its samples, its name and its screen."""
    letter = loaded.flag_letter
    words, fixations = _dataset_tables(reading, loaded.tables)
    schemas = reading.files.schemas
    argv: list[str] = []
    for flag, paths, option in (
        ("words", words, "word_schema"),
        ("fixations", fixations, "fixation_schema"),
        ("raw-gaze", loaded.raw_gaze_paths, "raw_gaze_schema"),
    ):
        if not paths:
            continue
        argv += [f"--compare-{flag}-{letter}", *paths]
        if schema := schemas.get(option):
            argv += [
                f"--compare-{option.replace('_', '-')}-{letter}",
                json.dumps(schema, separators=(",", ":")),
            ]
    argv += _derive_cli({"derive": reading.files.derive}, "--compare-derive", letter)
    if reading.dataset != f"Dataset {letter.upper()}":
        argv += [f"--compare-dataset-name-{letter}", str(reading.dataset)]
    if reading.canvas:
        width, height = (int(v) for v in reading.canvas)
        argv += [f"--compare-canvas-{letter}", f"{width}x{height}"]
    return argv


def _extra_recipe_cli(letter: str, recipe: _ExtraRecipe) -> list[str]:
    """``--style-c`` and C's own filter and window flags (``-d`` for D)."""
    style = recipe.style or {}
    argv: list[str] = list(_style_spec(f"--style-{letter}")(style))
    flags = style.get("fixation_flags", recipe.fixation_flags)
    if flags is not None:
        # An all-*Off* set is still said, or the reading would take A's.
        flag = f"--fixation-flags-{letter}"
        argv += _fixation_flags(flags, flag) or [flag, "short=off"]
    argv += _saccade_class_list(f"--saccade-types-{letter}")(style.get("saccade_types"))
    if recipe.window is not None:
        lo, hi = recipe.window
        argv += [f"--fixation-index-range-{letter}", f"{lo}:{hi}"]
    return argv


def id_argument(flag: str, value: str) -> list[str]:
    """Keep an ID beginning with a hyphen attached to its argparse option."""
    value = str(value)
    return [f"{flag}={value}"] if value.startswith("-") else [flag, value]


def _cli_comparison_filters(settings: dict[str, Any]) -> dict[str, Any]:
    """The CLI sets A's filters on the figure and overrides them for B."""
    from .figure_style import SACCADE_CLASS_ORDER

    style_a = settings.get("style_a")
    if not isinstance(style_a, dict) or not {
        "saccade_types",
        "fixation_flags",
    }.intersection(style_a):
        return settings
    a = style_a.copy()
    b = dict(settings.get("style_b") or {})
    result = {**settings, "style_a": a, "style_b": b}
    for name, unfiltered in (
        ("saccade_types", SACCADE_CLASS_ORDER),
        ("fixation_flags", {}),
    ):
        if (value := a.pop(name, None)) is not None:
            # Resolve B's old inheritance before promoting A's own filter.
            previous = b.get(name)
            if previous is None:
                previous = settings.get(name)
            b[name] = unfiltered if previous is None else previous
            result[name] = value
    return result


def cli_snippet(
    source: SnippetSource,
    state: ViewRequest,
    *,
    explicit: bool = False,
    output: str = "scanpath.png",
    save_kwargs: dict[str, Any] | None = None,
) -> tuple[str, list[str]]:
    """The ``scanpath-studio render`` invocation that rebuilds ``state``'s figure.

    Returns ``(command, unsupported)``. ``unsupported`` names the settings this
    figure needs that ``render`` has no flag for — reported, never dropped, so a
    snippet can't quietly promise a figure the CLI won't produce.

    The flags are written in groups, each its own function below: the data,
    the readings and the figure's frame, the replay or drift correction, the
    windows and raw gaze, the comparison, the figure options and the saved
    file's size.
    """
    state = _with_own_pages(state)
    _, source_cli = SOURCE_WRITERS.get(source.kind, SOURCE_WRITERS[SOURCE_UNKNOWN])
    source = with_kept_columns(source, state)
    argv: list[str] = ["scanpath-studio", "render"]
    argv += _cli_data_args(source, state, source_cli)
    argv += _cli_reading_args(source, state, explicit=explicit)
    mode_args, env_prefix = _cli_mode_args(state, explicit=explicit)
    argv += mode_args
    argv += _cli_window_and_gaze_args(source, state)
    if state.mode is Mode.COMPARISON:
        argv += _cli_comparison_args(
            state,
            state.compare or Comparison(),
            named=bool(source.options.get("settings_file") or explicit),
            explicit=explicit,
        )
    unsupported: list[str] = []
    argv += cli_option_args(source, state, unsupported, explicit=explicit)
    argv += _cli_save_args(save_kwargs or {})
    argv += ["-o", output]
    unsupported.extend(source.cli_unsupported)
    if source_cli is None:
        unsupported.append(f"the {source.label or source.kind} dataset")
    return wrap_command(argv, env_prefix=env_prefix), sorted(dict.fromkeys(unsupported))


def _cli_data_args(
    source: SnippetSource,
    state: ViewRequest,
    source_cli: Callable[[SnippetSource], list[str]] | None,
) -> list[str]:
    """The settings file, the source's own flags (``source_cli``), the
    columns another dataset needs kept, and the stimulus images."""
    argv: list[str] = []
    if settings_file := source.options.get("settings_file"):
        argv += ["--settings", str(settings_file)]
    argv += _unknown_cli(source) if source_cli is None else source_cli(source)
    if _other_datasets(state) and "--keep-columns" not in argv:
        keep = kept_columns(state.settings)
        if keep:
            argv += ["--keep-columns", *keep]
    if writes_image_folder(source, state):
        argv += image_folder_cli(source)
    if _reads_annotations(source, state):
        argv += ["--annotations", ANNOTATIONS_PLACEHOLDER]
    return argv


def _cli_reading_args(
    source: SnippetSource, state: ViewRequest, *, explicit: bool
) -> list[str]:
    """The readings, their screens and the figure's frame: canvas, font,
    illustration label, title and caption."""
    argv: list[str] = []
    if state.participant:
        argv += id_argument("-p", state.participant)
    if state.trial:
        argv += id_argument("-t", state.trial)
    if state.mode.compares:
        participant_b, trial_b = state.second_ids
        argv += id_argument("--compare-participant", participant_b)
        argv += id_argument("--compare-trial", trial_b)
    if state.screen:
        argv += id_argument("--screen", state.screen)
    if state.names_screen_b and state.compare is not None and state.compare.b.screen:
        argv += id_argument("--compare-screen", state.compare.b.screen)
    if state.mode.compares and state.compare is not None:
        argv += _extra_scanpaths_cli(state)
        # Leave the corpus' own default implicit. Passing it as --canvas
        # would tell render that the user confirmed the recording screen.
        if (
            state.compare.primary_screen_provenance == Provenance.ASSUMED
            and (corpus := find_corpus(source.kind)) is not None
            and corpus.screen_assumed
            and state.canvas == corpus.screen
            and not source.options.get("settings_file")
        ):
            state = replace(state, canvas=None)
    return argv + cli_frame_args(state, explicit=explicit)


def cli_frame_args(state: ViewRequest, *, explicit: bool) -> list[str]:
    """The canvas, font, illustration label, title and caption."""
    argv: list[str] = []
    if state.canvas:
        argv += ["--canvas", f"{int(state.canvas[0])}x{int(state.canvas[1])}"]
    if explicit or state.base_font_size != 16:
        argv += ["--base-font-size", str(int(state.base_font_size))]
    if state.font_family and (explicit or state.non_default_font):
        argv += ["--font-family", str(state.font_family)]
    if explicit or str(state.illustration_label).lower() != "auto":
        argv += ["--illustration-label", str(state.illustration_label).lower()]
    if state.title:
        argv += ["--title", str(state.title)]
    if state.caption:
        argv += ["--caption", str(state.caption)]
    return argv


def _cli_mode_args(state: ViewRequest, *, explicit: bool) -> tuple[list[str], str]:
    """A replay's flags, or a static figure's drift correction, and the
    environment the command needs for them."""
    argv: list[str] = []
    if state.mode.animates:
        argv.append("--animate")
        if explicit or state.playback_speed != 1.0:
            argv += ["--playback-speed", _num(state.playback_speed)]
        if not state.autoplay:
            argv.append("--no-autoplay")
        # The two-reading replay. `render --animate --compare-participant …` draws
        # it, and the replay's B-side options (`--compare-stimulus`, the
        # labels, the legend) are refused without it. A second dataset's B is
        # named in that dataset's own tables, as in Python.
        other = second_dataset(state)
        if other is not None:
            argv += _second_dataset_cli(other, explicit=explicit)
        return argv, ""
    if not state.drift_correction:
        return argv, ""
    # Both flags exist only behind SCANPATH_EXPERIMENTAL=1, so
    # `_render_parser` only grows them when it is set. Checking the gate
    # *here* would be no check at all — `_collect_viz_settings` already
    # forces `align_algorithm` to "Off" unless it is open, so a state
    # that carries a correction can only have come from a process where
    # it was. The command is copied into *another* terminal, though, so
    # it has to carry the variable with it or die on `unrecognized
    # arguments` there.
    argv += ["--drift-correction", str(state.drift_correction).lower()]
    # Static-only, exactly as `ViewRequest.call_arguments` has it: `render`'s compare
    # branch never forwards it, so emitting it here would be the two
    # flavours of one recipe disagreeing.
    if state.drift_connectors and state.mode is Mode.STATIC:
        argv.append("--drift-connectors")
    return argv, "SCANPATH_EXPERIMENTAL=1"


def _cli_window_and_gaze_args(source: SnippetSource, state: ViewRequest) -> list[str]:
    """The fixation-index windows, and A's and B's raw gaze.

    The window is a `plot_scanpath` / `animate_scanpath` parameter rather
    than a figure keyword, so it is written by hand like the drift pair
    rather than through `_CLI_EMITTERS`. Both builders take it, so it sits
    outside the static/animation split."""
    argv: list[str] = []
    if state.eye:
        argv += ["--eye", state.eye]
    if state.fixation_index_range:
        lo, hi = state.fixation_index_range
        argv += ["--fixation-index-range", f"{int(lo)}:{int(hi)}"]
    if (
        state.fixation_index_range_b
        and state.mode.compares
        and state.compare is not None
    ):
        window = state.fixation_index_range_b
        value = "all" if window == "all" else f"{window[0]}:{window[1]}"
        argv += ["--fixation-index-range-b", value]
    # A raw-gaze-only source's input flags *are* its --raw-gaze.
    if _loads_primary_raw_gaze(state, source) and source.kind != SOURCE_RAW_GAZE:
        argv += raw_gaze_cli(source)
    if _raw_gaze_layer_off(source, state):
        argv.append("--no-show-raw-gaze")
    raw_gaze_b = _second_raw_gaze(state)
    if raw_gaze_b is not None:
        argv += ["--compare-raw-gaze", *raw_gaze_b]
        other = second_dataset(state)
        assert other is not None  # only a second dataset brings B's own samples
        if schema := other.files.schemas.get("raw_gaze_schema"):
            argv += [
                "--compare-raw-gaze-schema",
                json.dumps(schema, separators=(",", ":")),
            ]
    return argv


def _cli_comparison_args(
    state: ViewRequest, compare: Comparison, *, named: bool, explicit: bool
) -> list[str]:
    """A comparison's second dataset, layout, stimulus and labels; ``named``
    writes the stimulus even at its default."""
    argv: list[str] = []
    other = second_dataset(state)
    if other is not None:
        argv += _second_dataset_cli(other, explicit=explicit)
    argv += ["--layout", cli_choice(parse("layout", compare.layout))]
    if named or compare.compare_stimulus != "both":
        argv += ["--compare-stimulus", str(compare.compare_stimulus).lower()]
    # Both or neither, matching `render`'s own rule: a lone label would
    # leave the other side to the builder's auto composition, which is not
    # a pair `compare_scanpaths` can be given.
    if compare.labels:
        label_a, label_b = compare.labels
        argv += ["--label-a", str(label_a), "--label-b", str(label_b)]
    return argv


def cli_option_args(
    source: SnippetSource,
    state: ViewRequest,
    unsupported: list[str],
    *,
    explicit: bool,
) -> list[str]:
    """The figure options' flags: those that differ from the builder's
    defaults (all of them when ``explicit``), restated against a palette
    when one is named. An option ``render`` has no flag for is added to
    ``unsupported``."""
    argv: list[str] = []
    settings, defaults = _snippet_options(
        _cli_comparison_filters(state.settings)
        if state.mode is Mode.COMPARISON
        else state.settings,
        state.mode,
        state.compare,
        explicit=explicit,
    )
    # A two-reading palette changes the individual markers and lines too.
    # Spell those styles out so an explicit override survives copying the command.
    palette, palette_colors = (
        _extras_palette(state, defaults)
        if state.mode is Mode.COMPARISON or state.compare
        else _matching_palette(settings, defaults)
    )
    kwargs = _figure_kwargs(settings, state.mode, defaults, explicit=explicit)
    kwargs.update(_file_label_overrides(source, state))
    if palette:
        from .plots import palette_slug

        argv += ["--palette", palette_slug(palette)]  # no shell quotes
        kwargs = _restate_against_palette(kwargs, settings, defaults, palette_colors)
    for key, value in kwargs.items():
        # Never emit class colours the figure isn't drawing —
        # `--saccade-type-colors` implies By type, so emitting them into a
        # One-color figure would switch its saccades to the five-way split.
        if key == "saccade_type_colors":
            if _classes_coloured(state.settings):
                argv += _saccade_type_colors(
                    value, palette_colors.get("saccade_type_colors")
                )
            continue
        if second_scanpath_only(key) and (state.mode is Mode.REPLAY):
            continue  # a single replay takes these and draws nothing with them
        argv += _flag_args(key, value, unsupported)
    return argv


def _flag_args(key: str, value: object, unsupported: list[str]) -> list[str]:
    """One option's flags. One ``render`` has no flag for goes to
    ``unsupported``."""
    emit = _CLI_EMITTERS.get(key)
    if emit is None:
        unsupported.append(key)
        return []
    return cast("list[str]", emit(value))


def replay_only_options(state: ViewRequest, *, explicit: bool) -> dict[str, Any]:
    """The options that change one reading's replay and no still figure, which
    ``state`` sets: those that differ from the builder's defaults (all of them
    when ``explicit``)."""
    kwargs = figure_kwargs(state.settings, Mode.REPLAY, explicit=explicit)
    return {k: v for k, v in kwargs.items() if k in REPLAY_ONLY_PARAMS}


def replay_only_python(state: ViewRequest, *, explicit: bool) -> list[str]:
    """The replay's speed and `replay_only_options`, as a call's arguments."""
    options = replay_only_options(state, explicit=explicit)
    if explicit or state.playback_speed != 1.0:
        options = {"playback_speed": state.playback_speed, **options}
    return [f"    {k}={python_literal(v)}," for k, v in options.items()]


def replay_only_cli(
    state: ViewRequest, unsupported: list[str], *, explicit: bool
) -> list[str]:
    """`replay_only_python` as flags."""
    argv: list[str] = []
    if explicit or state.playback_speed != 1.0:
        argv += ["--playback-speed", _num(state.playback_speed)]
    for name, value in replay_only_options(state, explicit=explicit).items():
        argv += _flag_args(name, value, unsupported)
    return argv


#: The `save_figure` keywords `render` takes as flags of the same names.
_SAVE_FLAGS = (
    "width",
    "height",
    "scale",
    "width_mm",
    "width_in",
    "dpi",
    "proof_width_mm",
    "frame_cap",
)


def _cli_save_args(save_kwargs: Mapping[str, Any]) -> list[str]:
    """What `save_figure` would be given: the raster geometry, the print
    width and dpi, and the replay's frame cap. `render` takes each as a flag
    of the same name, so a translated invocation has to carry them or write a
    differently-sized file than the Python form beside it."""
    argv: list[str] = []
    for name in _SAVE_FLAGS:
        value = save_kwargs.get(name)
        if value is not None:
            argv += [f"--{name.replace('_', '-')}", _num(value)]
    if save_kwargs.get("compact_png"):
        argv.append("--compact-png")
    return argv


def wrap_command(argv: list[str], width: int = 76, *, env_prefix: str = "") -> str:
    """One shell command, wrapped with backslash continuations.

    Wrapped on flag boundaries (a token starting ``-`` opens a new group) so a
    flag never ends up on a different line from its value — that is the one way
    a wrapped command can be pasted and silently mean something else.

    ``env_prefix`` is prepended verbatim (already shell-safe, never user text):
    a flag the parser only grows under an environment variable has to be pasted
    together with it."""
    groups: list[list[str]] = []
    for token in argv:
        if token.startswith("-") or not groups:
            groups.append([token])
        else:
            groups[-1].append(token)
    if env_prefix and groups:
        groups[0].insert(0, env_prefix)
    lines: list[str] = []
    current = ""
    for group in groups:
        # `env_prefix and` matters: without it an *empty* token compares equal to
        # the empty default prefix and is emitted verbatim — so
        # `--highlight-column ''` (mark nothing) printed as a flag with no value,
        # which the parser would then read as taking the next flag as its value.
        piece = " ".join(
            token if (env_prefix and token == env_prefix) else shlex.quote(token)
            for token in group
        )
        if not current:
            current = piece
        elif len(current) + len(piece) + 1 <= width:
            current = f"{current} {piece}"
        else:
            lines.append(current)
            current = f"  {piece}"
    if current:
        lines.append(current)
    return " \\\n".join(lines)


@dataclass(frozen=True)
class ReproductionCode:
    """Both flavors of one figure's recipe, plus what neither can promise.

    ``cli_unsupported`` names settings the ``render`` parser has no flag for;
    ``caveats`` are the human-readable notes that apply to **both** snippets —
    data the code can't name, a layer that needs a frame rather than a keyword.
    """

    python: str
    cli: str
    cli_unsupported: tuple[str, ...] = ()
    caveats: tuple[str, ...] = ()


def state_caveats(source: SnippetSource, state: ViewRequest) -> list[str]:
    """What the snippets can't promise about ``state``, in the user's terms."""
    notes = []
    if source.note:
        notes.append(source.note)
    if _loads_primary_raw_gaze(state, source) and not raw_gaze_named(source):
        notes.append(
            "The raw gaze was loaded in the app, so the snippet can't name its "
            f"file and loads `{RAW_GAZE_PLACEHOLDER}` instead. Point it at your "
            "own table."
        )
    other = second_dataset(state)
    if other is not None and _second_raw_gaze(state) == [B_RAW_GAZE_PLACEHOLDER]:
        notes.append(
            "On the command line, scanpath B's raw gaze is loaded from "
            f"`{B_RAW_GAZE_PLACEHOLDER}`. Point it at a table of its samples."
            if _bundles_raw_gaze(other)
            else "Scanpath B's raw gaze was loaded in the app, so the snippet can't "
            f"name its file and loads `{B_RAW_GAZE_PLACEHOLDER}` instead. Point "
            "it at your own table."
        )
    if _reads_annotations(source, state):
        notes.append(
            "The flags and tags are read from "
            f"`{ANNOTATIONS_PLACEHOLDER}`. Save that file from **Data → "
            "Annotations → Export**."
        )
    if any(
        _is_data_uri(state.settings.get(key))
        for key in ("stimulus_image", "stimulus_image_b")
    ):
        notes.append(
            "The stimulus image was uploaded in the app, so the snippet "
            f"uses `{_IMAGE_PLACEHOLDER}` instead. Point it at your own file."
        )
    # Scanpath B can come from a *second* dataset, and its participant id
    # is that corpus's own. Both halves load B's tables and name
    # B in them (`words_b=` / `--compare-words`); when the snippet can't name
    # those tables it writes placeholders, and this says whose they are.
    if state.mode.compares and (
        state.compare is None
        or not state.compare.b.participant
        or not state.compare.b.trial
    ):
        notes.append(
            "Fill in the missing participant or trial ID for scanpath B before running the code."
        )
    if note := _second_dataset_note(state):
        notes.append(note)
    notes += _extra_dataset_notes(state)
    if note := _assumed_screen_note(state):
        notes.append(note)
    return notes


def _assumed_screen_note(state: ViewRequest) -> str:
    """CLI canvas flags carry dimensions only, so flag unconfirmed screens here."""
    compare = state.compare if state.mode.compares else None
    if compare is None:
        return ""
    assumed = [
        reading.letter
        for reading in _other_datasets(state)
        if reading.canvas and reading.files.screen_provenance == Provenance.ASSUMED
    ]
    if state.canvas and compare.primary_screen_provenance == Provenance.ASSUMED:
        assumed.insert(0, "A")
    if not assumed:
        return ""
    return (
        f"The screen size is assumed for {', '.join(assumed)}. The command-line "
        "canvas flags specify dimensions only. Check the recording screens before comparing positions."
    )


def _second_dataset_note(state: ViewRequest) -> str:
    """Whose participant scanpath B is when it comes from a second dataset,
    and what the snippets need from that dataset; empty otherwise."""
    other = second_dataset(state)
    if other is None:
        return ""
    note = (
        f"Scanpath B comes from a second dataset (`{other.dataset}`), so "
        f"`{other.participant}` is a participant in that dataset, not this one."
    )
    if _names_its_tables(other):
        pass
    elif other.files.loader:
        note += (
            " The Python code calls that dataset's own loader. The command line reads it from "
            f"`{B_WORDS_PLACEHOLDER}` / `{B_FIXATIONS_PLACEHOLDER}` "
            "(`--compare-words` / `--compare-fixations`). Point those at its tables."
        )
    else:
        note += (
            f" The snippet loads it from `{B_WORDS_PLACEHOLDER}` / "
            f"`{B_FIXATIONS_PLACEHOLDER}` (`--compare-words` / "
            "`--compare-fixations` on the CLI). Point those at its tables."
        )
    if state.mode.animates and other.canvas is None:
        # With `dataset_b=`, `animate_scanpath` checks the two screens as
        # the app did before drawing this — and a screen nobody states is
        # read off that trial's data, which rarely matches, so the note asks
        # for B's.
        note += (
            " A co-animation needs both scanpaths on the same screen, so also "
            "give B's screen, as `setup_b=` (`--canvas-b` on the CLI). "
            "Without it, B's screen is read from its data and may not match."
        )
    if other.files.caveats:
        note += f" About `{other.dataset}`: " + " ".join(other.files.caveats)
    return note


def _extra_dataset_notes(state: ViewRequest) -> list[str]:
    """For each of C and D from another dataset: whose participant it is,
    and what the snippets need from that dataset."""
    compare = state.compare if state.mode.compares else None
    if compare is None:
        return []
    notes = []
    for reading, loaded in zip(compare.extras, _extra_sources(state), strict=True):
        if loaded is None:
            continue
        letter = reading.letter
        note = (
            f"Scanpath {letter} comes from another dataset (`{reading.dataset}`), "
            f"so `{reading.participant}` is a participant in that dataset, not "
            "this one."
        )
        files = reading.files
        loads = loaded.owns(letter)
        flag = loaded.flag_letter
        if loads and files.loader and not _names_its_tables(reading):
            note += (
                " The Python code calls that dataset's own loader. The command line reads it from "
                f"`{letter}_WORDS` / `{letter}_FIXATIONS` (`--compare-words-{flag}` "
                f"/ `--compare-fixations-{flag}`). Point those at its tables."
            )
        elif loads and not _names_its_tables(reading):
            note += (
                f" The snippet loads it from `{letter}_WORDS` / "
                f"`{letter}_FIXATIONS` (`--compare-words-{flag}` / "
                f"`--compare-fixations-{flag}` on the CLI). Point "
                "those at its tables."
            )
        if loaded.owns_raw_gaze(letter) and loaded.raw_gaze_paths == [
            f"{letter}_RAW_GAZE"
        ]:
            note += (
                f" On the command line, its raw gaze is loaded from "
                f"`{letter}_RAW_GAZE`. Point it at a table of its samples."
                if _bundles_raw_gaze(reading)
                else f" Its raw gaze was loaded in the app, so the snippet loads "
                f"`{letter}_RAW_GAZE` instead. Point it at your own table."
            )
        if state.mode.animates and reading.canvas is None and not files.samples_only:
            note += (
                " A co-animation needs every scanpath on the same screen, so "
                f"also give {letter}'s screen, as its `setup=` "
                f"(`--compare-canvas-{flag}` on the CLI). Without it, "
                f"{letter}'s screen is read from its data and may not match."
            )
        if loads and files.caveats:
            note += f" About `{reading.dataset}`: " + " ".join(files.caveats)
        notes.append(note)
    return notes


def reproduction_code(
    source: SnippetSource,
    state: ViewRequest,
    *,
    explicit: bool = False,
    output: str = "scanpath.png",
    save_kwargs: dict[str, Any] | None = None,
    extra_caveats: tuple[str, ...] = (),
) -> ReproductionCode:
    """Both snippets for one figure — the pair the Share subtab shows."""
    command, unsupported = cli_snippet(
        source, state, explicit=explicit, output=output, save_kwargs=save_kwargs
    )
    return ReproductionCode(
        python=python_snippet(
            source,
            state,
            explicit=explicit,
            output=output,
            save_kwargs=save_kwargs,
        ),
        cli=command,
        cli_unsupported=tuple(unsupported),
        caveats=tuple(state_caveats(source, state)) + tuple(extra_caveats),
    )


# ---------------------------------------------------------------------------
# The code that opens the app
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class AppCode:
    """The Python and CLI commands that open the same local view."""

    python: str
    cli: str


def app_code(
    dataset: str,
    view: ViewRequest,
    page: Mapping[str, object] | None = None,
    *,
    shared: Mapping[str, str] | None = None,
) -> AppCode:
    """The code that opens the app on ``view`` of the dataset it lists as
    ``dataset``.

    ``view.settings`` holds the keywords `api.app_link` takes
    (`view_links.state_options`), not a figure's. ``page`` holds the ones for
    the page around the figure: ``trial_summary_fields``, and ``match``,
    ``match_view``, ``match_columns`` and ``match_selected`` for the
    Comparisons subtab. When supplied, ``shared`` is Share's own set of
    parameters, including its decisions about what can travel."""
    from .link_defaults import expand
    from .view_links import EXTRA_LINK_PARAMS, option_params

    named: dict[str, object] = {
        "screen": view.screen if view.trial else None,
        "eye": view.eye,
        **(page or {}),
    }
    named = {name: value for name, value in named.items() if value is not None}
    full = expand(shared) if shared is not None else None
    python_params = {
        key: text
        for key, text in (shared or {}).items()
        if key in EXTRA_LINK_PARAMS and key.removesuffix("_json") not in named
    }
    cli_params = python_params.copy()
    settings = {}
    flags = []
    for name, value in view.settings.items():
        # A keyword can set several controls (showing the words also switches
        # on the stimulus). Only use it if it agrees with the whole link,
        # including Share's decision to omit a selection.
        params = option_params(name, value)
        if full is not None and (not params or not params.items() <= full.items()):
            continue
        settings[name] = value
        for key in params:
            python_params.pop(key, None)
        if emitted := _app_flags(name, value, view.settings):
            flags.extend(emitted)
            for key in params:
                cli_params.pop(key, None)
        elif shared is None:
            cli_params.update(params)

    return AppCode(
        python=_app_code_python(
            dataset, replace(view, settings=settings), named, python_params
        ),
        cli=_app_code_cli(dataset, view, named, flags, cli_params),
    )


def _app_code_python(
    dataset: str,
    view: ViewRequest,
    named: Mapping[str, object],
    params: Mapping[str, str],
) -> str:
    args = [python_literal(dataset)]
    args += [
        f"{name}={python_literal(value)}"
        for name, value in (("participant", view.participant), ("trial", view.trial))
        if value
    ]
    if view.mode.animates:
        args.append("animate=True")
    args += [
        f"{name}={python_literal(value)}"
        for name, value in {**named, **view.settings}.items()
    ]
    if params:
        args.append(
            "link_params={\n"
            + "".join(f"        {key!r}: {text!r},\n" for key, text in params.items())
            + "    }"
        )
    return "\n".join(
        [
            "import webbrowser",
            "",
            "import scanpath_studio as sps",
            "",
            "# The app must be running on port 8501: start it with `scanpath-studio`.",
            "url = sps.app_link(",
            *(f"    {arg}," for arg in args),
            ")",
            "webbrowser.open(url)",
        ]
    )


def _app_code_cli(
    dataset: str,
    view: ViewRequest,
    named: Mapping[str, object],
    flags: list[str],
    params: Mapping[str, str],
) -> str:
    # `--` keeps a name that starts with a hyphen from reading as a flag, and
    # everything after it is positional, so the name then goes last.
    dashed = dataset.startswith("-")
    argv = ["scanpath-studio", "open", *([] if dashed else [dataset])]
    if view.participant:
        argv += id_argument("-p", view.participant)
    if view.trial:
        argv += id_argument("-t", view.trial)
    if view.mode.animates:
        argv.append("--animate")
    for name, value in named.items():
        if name == "trial_summary_fields":
            # One word, so a field that starts with a hyphen is no flag.
            argv.append("=".join(_hover_fields(field_flag(name))(value)))
        elif isinstance(value, bool):
            flag = field_flag(name)
            argv.append(flag if value else f"--no-{flag[2:]}")
        else:
            argv += id_argument(field_flag(name), str(value))
    argv += flags
    for key, text in params.items():
        argv += ["--link-param", f"{key}={text}"]
    return wrap_command([*argv, "--", dataset] if dashed else argv)


def _app_flags(name: str, value: Any, options: Mapping[str, Any]) -> list[str]:  # noqa: ANN401 — an option's value has the option's own type
    """One keyword's flags."""
    flag = field_flag(name)
    flags: list[str]
    match name:
        case "palette":
            from .plots import palette_slug

            flags = [flag, palette_slug(value)]
        case "fixation_index_range":
            flags = [flag, f"{value[0]}:{value[1]}"]
        case "illustration_label":
            flags = [flag, str(value)]
        case "playback_speed":
            flags = [flag, _num(value)]
        case "autoplay" | "show_raw_gaze":
            flags = [flag if value else f"--no-{flag[2:]}"]
        case "fixation_flags" if not value:
            # Naming one category switches the others off.
            flags = [flag, "short=off"]
        case "saccade_type_colors":
            palette = options.get("palette")
            stock = _palette_colors(palette).get(name) if palette else None
            # The flag switches the colours by class on.
            coloured = _classes_coloured(dict(options))
            flags = _saccade_type_colors(value, stock) if coloured else []
        case _:
            emit: _Emit = _CLI_EMITTERS[name]
            flags = emit(value)
    if len(flags) == 2 and flags[1].startswith("-"):
        # Text, suffixes and column names can look like another flag.
        return id_argument(flags[0], flags[1])
    return flags
