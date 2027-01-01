"""The code that writes an export bundle: many trials' figures and videos in one
ZIP.

`code_snippet` writes the code of the one figure on screen. This is its
counterpart for **Export** → **Export bundle**, `api.bundle_code` and
``scanpath-studio export --print-code``: the same data half and the same figure
options, handed to ``export_bundle`` (``scanpath-studio export``) with the
bundle's own choices, an `ExportOptions`.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field, fields, replace
from typing import TYPE_CHECKING

from ..dataio.item_annotations import highlighted_kinds
from ..dataio.metadata import Grain
from ..shared.session_keys import SELECTION_STATE_KEYS
from . import code_snippet as cs
from .compared_readings import compare_value
from .export import (
    AllTrials,
    ExportOptions,
    OneParticipant,
    OneText,
    OneTrial,
    SomeTrials,
)
from .export_formats import FORMAT_FIELDS, TABLE_FIELDS

if TYPE_CHECKING:
    from .export import Scope
    from .view_request import ViewRequest

#: What the computed measures need set.
_EXPERIMENTAL = "SCANPATH_EXPERIMENTAL"

#: The ZIP the code writes when none is named.
DEFAULT_BUNDLE = "scanpath_export.zip"

#: The data ``scanpath-studio export`` has flags for. The others load in Python
#: alone.
_CLI_SOURCES = frozenset(
    {
        cs.SOURCE_DEMO,
        cs.SOURCE_FILES,
        cs.SOURCE_UPLOAD,
        cs.SOURCE_UNKNOWN,
        cs.SOURCE_RAW_GAZE,
    }
)

#: `ExportOptions` fields as ``export``'s flags: those that take a value, …
_VALUE_FLAGS = {
    "table_format": "--table-format",
    "png_scale": "--png-scale",
    "path_pattern": "--path-pattern",
    "title_pattern": "--title-pattern",
    "caption_pattern": "--caption-pattern",
    "dpi": "--dpi",
    "video_scale": "--video-scale",
}
#: … those that switch something on, …
_SWITCH_FLAGS = {
    "combine_trials": "--combine-trials",
    "separable_layers": "--separable-layers",
    "compact_png": "--compact-png",
    "html_self_contained": "--html-self-contained",
}
#: … and those that take a list.
_LIST_FLAGS = {
    "screens": "--screens",
    "metadata_fields": "--participant-metadata-fields",
    "trial_metadata_fields": "--trial-metadata-fields",
    "text_metadata_fields": "--text-metadata-fields",
}

_METADATA_FIELDS = {
    Grain.PARTICIPANT: "metadata_fields",
    Grain.TRIAL: "trial_metadata_fields",
    Grain.TEXT: "text_metadata_fields",
}

#: The longest command written. Windows refuses one over 32,767 characters.
COMMAND_LIMIT = 30_000

#: Figure options that describe one reading, which ``export_bundle`` refuses.
_ONE_READING_OPTIONS = frozenset(
    {"show_connectors", "connector_y", *SELECTION_STATE_KEYS}
)


@dataclass(frozen=True)
class MetadataFile:
    """A metadata table the bundle carries, as the code reads it back."""

    paths: tuple[str, ...]
    #: The table's ID column, one or several, when the loader would not find it
    #: by its name.
    id_column: tuple[str, ...] | None = None
    #: The participant column of a trial table keyed by participant and trial.
    participant_column: str | None = None


@dataclass(frozen=True)
class BundleFiles:
    """The files a bundle reads beside its dataset: the metadata tables, and
    the annotations its figures highlight or it writes."""

    metadata: Mapping[Grain, MetadataFile] = field(default_factory=dict)
    #: ``None`` when the code can't name the file, and writes a placeholder.
    annotations: str | None = None
    #: The bundle reads the raw gaze though nothing in it draws or lists the
    #: samples: some of its trials have no other table.
    samples: bool = False

    @property
    def annotations_path(self) -> str:
        return self.annotations or cs.ANNOTATIONS_PLACEHOLDER


def bundle_code(
    source: cs.SnippetSource,
    state: ViewRequest,
    options: ExportOptions,
    files: BundleFiles | None = None,
    *,
    explicit: bool = False,
    output: str = DEFAULT_BUNDLE,
    extra_caveats: tuple[str, ...] = (),
) -> cs.ReproductionCode:
    """The Python and the command that write the bundle ``options`` asks for,
    each figure drawn as ``state`` says.

    ``cli`` is empty for a dataset the ``export`` command can't load, which
    ``cli_unsupported`` then names."""
    files = files or BundleFiles()
    state = replace(
        state,
        participant="",
        trial="",
        screen=None,
        title="",
        caption="",
        fixation_index_range=None,
        drift_correction=None,
        settings={
            name: value
            for name, value in state.settings.items()
            if name not in _ONE_READING_OPTIONS
        },
    )
    source = cs.with_kept_columns(source, state)
    # With no table of its kind to read, picking none of its fields says nothing.
    options = replace(
        options,
        **{
            name: None
            for grain, name in _METADATA_FIELDS.items()
            if grain not in files.metadata and options.metadata_fields_for(grain) == ()
        },
    )
    # A built-in dataset goes by its own name, as ``export`` gives it.
    options = replace(
        options, dataset_name=options.dataset_name or _named_by_input(source)
    )
    python = _python(source, state, options, files, explicit=explicit, output=output)
    command, unsupported = _command(
        source, state, options, files, explicit=explicit, output=output
    )
    return cs.ReproductionCode(
        python=python,
        cli=command,
        cli_unsupported=tuple(dict.fromkeys(unsupported)),
        caveats=(*_caveats(source, state, options, files), *extra_caveats),
    )


def _loads_samples(
    state: ViewRequest, options: ExportOptions, files: BundleFiles
) -> bool:
    """Whether the bundle needs the raw gaze: drawn, written as a table, or
    all that some trials have."""
    return cs.draws_raw_gaze(state) or options.include_raw_gaze or files.samples


def _reads_annotations(state: ViewRequest, options: ExportOptions) -> bool:
    return options.include_annotations or bool(highlighted_kinds(state.settings))


def _caveats(
    source: cs.SnippetSource,
    state: ViewRequest,
    options: ExportOptions,
    files: BundleFiles,
) -> Iterator[str]:
    """What the code can't name or do, in the user's terms."""
    if source.note:
        yield source.note
    if _loads_samples(state, options, files) and not cs.raw_gaze_named(source):
        yield (
            "The raw gaze was loaded in the app, so the code can't name its file "
            f"and loads `{cs.RAW_GAZE_PLACEHOLDER}` instead. Point it at your own "
            "table."
        )
    if options.include_analysis_family:
        yield (
            "The computed measures are experimental. Set the environment variable "
            f"`{_EXPERIMENTAL}=1` before you start Python."
        )
    if not _reads_annotations(state, options):
        return
    if files.annotations is None:
        yield (
            f"The annotations are read from `{files.annotations_path}`. Save that "
            "file from **Data → Annotations → Export**."
        )
    if not options.include_annotations:
        yield "On the command line, the ZIP also holds `annotations.json`."


# ---------------------------------------------------------------------------
# Python
# ---------------------------------------------------------------------------
def _python(
    source: cs.SnippetSource,
    state: ViewRequest,
    options: ExportOptions,
    files: BundleFiles,
    *,
    explicit: bool,
    output: str,
) -> str:
    """The ``export_bundle`` call and the lines that load what it takes."""
    samples_only = source.kind == cs.SOURCE_RAW_GAZE
    samples = _loads_samples(state, options, files)
    lines = [
        "import scanpath_studio as sps",
        "",
        *_data_python(source, state, samples=samples),
    ]
    for grain, file in files.metadata.items():
        lines.append(_metadata_python(grain, file))
    lines += [
        "",
        "sps.export_bundle(",
        "    words,",
        "    fixations,",
        f"    {cs.python_literal(output)},",
        *_options_python(options, explicit=explicit),
    ]
    if samples or samples_only:
        lines.append("    raw_gaze=raw_gaze,")
        if not cs.draws_raw_gaze(state):
            lines.append("    show_raw_gaze=False,")
    if files.metadata:
        lines.append(f"    metadata=[{', '.join(f'{g}s' for g in files.metadata)}],")
    if _reads_annotations(state, options):
        lines.append(f"    annotations={cs.python_literal(files.annotations_path)},")
    for name, value in state.call_arguments(explicit=explicit):
        lines.append(f"    {name}={cs.python_literal(value)},")
    lines += cs.python_option_lines(source, state, explicit=explicit)
    if options.video_formats():
        lines += cs.replay_only_python(state, explicit=explicit)
    lines.append(")")
    if source.note:
        lines = [*cs.comment_lines(source.note), "", *lines]
    return "\n".join(lines)


def _data_python(
    source: cs.SnippetSource, state: ViewRequest, *, samples: bool
) -> list[str]:
    """The lines that load the dataset: its tables, its stimulus images, its
    raw gaze when the bundle has ``samples``, and the one eye read from them."""
    loader, _ = cs.SOURCE_WRITERS.get(source.kind, cs.SOURCE_WRITERS[cs.SOURCE_UNKNOWN])
    lines: list[str] = [*loader(source)]
    if cs.writes_image_folder(source, state):
        lines += cs.image_folder_python(source)
    if samples and source.kind != cs.SOURCE_RAW_GAZE:
        lines.append(cs.raw_gaze_python(source))
    return lines + cs.eye_python(source, state.eye, samples=samples)


def _metadata_python(grain: Grain, file: MetadataFile) -> str:
    args = [cs.python_literal(cs.one_or_list(file.paths))]
    if file.id_column:
        args.append(f"id_column={cs.python_literal(cs.one_or_list(file.id_column))}")
    if file.participant_column:
        args.append(f"participant_column={cs.python_literal(file.participant_column)}")
    return f"{grain}s = sps.load_{grain}_metadata({', '.join(args)})"


def _options_python(options: ExportOptions, *, explicit: bool) -> list[str]:
    """``options=`` with the fields that differ from `ExportOptions`' own
    defaults (all of them when ``explicit``)."""
    defaults = ExportOptions()
    lines: list[str] = []
    for entry in fields(ExportOptions):
        value = getattr(options, entry.name)
        if entry.name == "scope":
            if explicit or not isinstance(value, AllTrials):
                lines += _scope_python(value)
        elif explicit or value != getattr(defaults, entry.name):
            lines.append(f"{entry.name}={cs.python_literal(value)},")
    if not lines:
        return []
    return [
        "    options=sps.ExportOptions(",
        *(f"        {line}" for line in lines),
        "    ),",
    ]


def _scope_python(scope: Scope) -> list[str]:
    match scope:
        case SomeTrials(trials=trials):
            return [
                "scope=sps.SomeTrials(",
                "    [",
                *(f"        {cs.python_literal(pair)}," for pair in trials),
                "    ]",
                "),",
            ]
        case OneTrial(participant=participant, trial=trial):
            ids = f"{cs.python_literal(participant)}, {cs.python_literal(trial)}"
            return [f"scope=sps.OneTrial({ids}),"]
        case OneParticipant(participant=participant):
            return [f"scope=sps.OneParticipant({cs.python_literal(participant)}),"]
        case OneText(text=text):
            return [f"scope=sps.OneText({cs.python_literal(text)}),"]
        case _:
            return ["scope=sps.AllTrials(),"]


# ---------------------------------------------------------------------------
# The command line
# ---------------------------------------------------------------------------
def _command(
    source: cs.SnippetSource,
    state: ViewRequest,
    options: ExportOptions,
    files: BundleFiles,
    *,
    explicit: bool,
    output: str,
) -> tuple[str, list[str]]:
    """The ``scanpath-studio export`` command, and what it has no flag for."""
    if source.kind not in _CLI_SOURCES:
        return "", [f"the {source.label or source.kind} dataset"]
    unsupported = list(source.cli_unsupported)
    argv = ["scanpath-studio", "export"]
    argv += _data_cli(source, state, samples=_loads_samples(state, options, files))
    if (
        _loads_samples(state, options, files) or source.kind == cs.SOURCE_RAW_GAZE
    ) and not cs.draws_raw_gaze(state):
        argv.append("--no-show-raw-gaze")
    for grain, file in files.metadata.items():
        argv += [f"--{grain}-metadata", *file.paths]
        if file.id_column:
            unsupported.append(f"the ID column of `{file.paths[0]}`")
        if file.participant_column:
            argv += ["--trial-metadata-participant-column", file.participant_column]
    if _reads_annotations(state, options):
        argv += ["--annotations", files.annotations_path]
    argv += _scope_cli(options.scope)
    argv += _options_cli(source, options, unsupported, explicit=explicit)
    argv += cs.cli_frame_args(state, explicit=explicit)
    if state.settings.get("stimulus_image"):
        unsupported.append("stimulus_image")  # `render`'s, for one figure
    figure = {k: v for k, v in state.settings.items() if k not in cs.IMAGE_SLOT}
    argv += cs.cli_option_args(
        source, replace(state, settings=figure), unsupported, explicit=explicit
    )
    if options.video_formats():
        argv += cs.replay_only_cli(state, unsupported, explicit=explicit)
    argv += ["-o", output]
    env = f"{_EXPERIMENTAL}=1" if options.include_analysis_family else ""
    command = cs.wrap_command(argv, env_prefix=env)
    if isinstance(options.scope, SomeTrials) and len(command) > COMMAND_LIMIT:
        return "", [f"a list of {len(options.scope.trials):,} trials"]
    return command, unsupported


def _data_cli(
    source: cs.SnippetSource, state: ViewRequest, *, samples: bool
) -> list[str]:
    """`_data_python` as `export`'s input flags."""
    _, writer = cs.SOURCE_WRITERS[source.kind]
    argv: list[str] = [*writer(source)]
    if cs.writes_image_folder(source, state):
        argv += cs.image_folder_cli(source)
    if samples and source.kind != cs.SOURCE_RAW_GAZE:
        argv += cs.raw_gaze_cli(source)
    if state.eye:
        argv += ["--eye", state.eye]
    return argv


def _scope_cli(scope: Scope) -> list[str]:
    match scope:
        case SomeTrials(trials=trials):
            argv: list[str] = []
            for participant, trial in trials:
                argv += cs.id_argument("--trials", compare_value(participant, trial))
            return argv
        case OneTrial(participant=participant, trial=trial):
            return [
                *cs.id_argument("-p", str(participant)),
                *cs.id_argument("-t", str(trial)),
            ]
        case OneParticipant(participant=participant):
            return cs.id_argument("-p", str(participant))
        case OneText(text=text):
            return cs.id_argument("--text", str(text))
        case _:
            return []


def _options_cli(
    source: cs.SnippetSource,
    options: ExportOptions,
    unsupported: list[str],
    *,
    explicit: bool,
) -> list[str]:
    """The bundle's own flags: `cli._export_options` read backwards."""
    defaults = ExportOptions()

    def differs(name: str) -> bool:
        return explicit or bool(getattr(options, name) != getattr(defaults, name))

    argv: list[str] = []
    if any(map(differs, FORMAT_FIELDS.values())):
        argv += ["--formats", _words(options, FORMAT_FIELDS) or "none"]
    if tables := _words(options, TABLE_FIELDS):
        argv += ["--tables", tables]
    for name, flag in _VALUE_FLAGS.items():
        if differs(name):
            argv += cs.id_argument(flag, str(getattr(options, name)))
    if options.width_mm is not None:
        argv += ["--width-mm", str(options.width_mm)]
    if options.video_frame_cap is not None:
        argv += ["--frame-cap", str(options.video_frame_cap)]
    if not options.include_plot_config:
        argv.append("--no-settings-file")
    argv += [flag for name, flag in _SWITCH_FLAGS.items() if getattr(options, name)]
    if options.dataset_name != _named_by_input(source):
        argv += cs.id_argument("--dataset-name", options.dataset_name)
    return argv + _lists_cli(options, unsupported)


def _lists_cli(options: ExportOptions, unsupported: list[str]) -> list[str]:
    """The flags that take a comma-separated list of names. One the flag would
    read as other names goes to ``unsupported``: a name that holds a comma, a
    blank one, or no screen at all."""
    argv: list[str] = []
    for (name, flag), names in zip(
        _LIST_FLAGS.items(),
        (
            options.screens,
            options.metadata_fields,
            options.trial_metadata_fields,
            options.text_metadata_fields,
        ),
        strict=True,
    ):
        if names is None:
            continue
        misread = any("," in n or not n or n != n.strip() for n in names)
        if misread or (name == "screens" and not names):
            unsupported.append(name)
        else:
            argv += cs.id_argument(flag, ",".join(names))
    return argv


def _words(options: ExportOptions, fields_by_word: Mapping[str, str]) -> str:
    return ",".join(w for w, name in fields_by_word.items() if getattr(options, name))


def _named_by_input(source: cs.SnippetSource) -> str:
    """The dataset name ``export`` gives a bundle of ``source`` unasked."""
    from ..shared.constants import SAMPLE_DATA_NAME

    return {
        cs.SOURCE_DEMO: SAMPLE_DATA_NAME,
    }.get(source.kind, "")
