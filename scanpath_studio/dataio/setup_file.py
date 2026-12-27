"""A setup file saved with the import screen's ⬇️ Download setup file, read
for a script or the command line.

The file replays an import: each table's column mapping, the *Extract IDs
from file names or columns* lines, the kept fields, *Merge character boxes into word boxes* and
the recording setup. ``api.load_scanpath_data(setup_file=…)``,
``load_raw_gaze``, ``add_dataset`` and the CLI's ``--setup-file`` read it here,
as the import screen's *Start from → A setup file* does, so the same file
loads the same tables on every surface.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..shared.documents import loads
from .data import propose_table_schema
from .data_fields import ALTERNATIVES, TableKind
from .experimental_setup import SetupSnapshot
from .mapping_document import BOX_FORMAT_EDGES, BOX_FORMAT_ORIGIN, MappingDocument
from .source_tables import AGGREGATE_STEP

if TYPE_CHECKING:
    import pandas as pd

#: The sections a setup file can hold; a JSON object with none is not one.
_SECTIONS = (
    "column_mapping",
    "experimental_setup",
    "filename_derive",
    "keep_and_filter",
    "steps",
)
#: Mapping fields the import screen picks several columns for, kept as a list
#: only when they name more than one.
_PICKED = ("participant", "text_id", "trial")
#: The Words mapping's choice of box columns: the form's, not a field.
_BOX_FORMAT = "box_format"


@dataclass(frozen=True)
class ImportSetup:
    """What a setup file says about loading the tables."""

    #: Each table's saved mapping, as the import screen's form holds it.
    schemas: Mapping[TableKind, Mapping[str, Any]] = field(default_factory=dict)
    #: The applied *Extract IDs* lines, as the screen records them.
    derive: tuple[dict[str, object], ...] = ()
    #: Every table's kept fields in one list, as ``keep_columns=`` takes them.
    keep_columns: tuple[str, ...] = ()
    merge_character_boxes: bool = False
    #: The recording setup, when the file states its screen.
    recording: SetupSnapshot | None = None
    #: The file it was read from, when it was read by path.
    path: str | None = field(default=None, compare=False)

    def saved(self, kind: TableKind) -> dict[str, Any] | None:
        """The fields the file maps for ``kind``, or ``None`` when it maps
        none of them."""
        found = self.schemas.get(kind)
        if not found:
            return None
        return {k: v for k, v in found.items() if k != _BOX_FORMAT}

    def mapped(self, kind: TableKind, frame: pd.DataFrame) -> dict[str, Any] | None:
        """``kind``'s mapping for ``frame``, as the import screen fills its form
        from the file: the saved fields over what auto-detection proposes for
        the rest, and only the saved box format's coordinates. ``None`` when
        the file maps none of the table."""
        saved = self.saved(kind)
        if saved is None:
            return None
        schema = {**propose_table_schema(frame, kind), **saved}
        box = self.schemas[kind].get(_BOX_FORMAT)
        if kind is TableKind.WORDS and box in (BOX_FORMAT_EDGES, BOX_FORMAT_ORIGIN):
            groups = ALTERNATIVES[TableKind.WORDS].groups
            for key in groups["origin" if box == BOX_FORMAT_EDGES else "edges"]:
                schema[key] = None
        return schema


#: What ``setup_file=`` takes: a path, the file's contents, or a setup read.
SetupFileLike = str | Path | Mapping[str, object] | ImportSetup


def read_setup_file(source: SetupFileLike) -> ImportSetup:
    """The setup in ``source``: a file's path, or its contents already parsed.

    Read leniently, as *Start from → A setup file* reads it: a section that is
    not what it should be is passed over. Raises ``ValueError`` for a file
    that is not JSON or holds no setup at all, and ``FileNotFoundError`` for a
    path that is not there."""
    if isinstance(source, ImportSetup):
        return source
    if isinstance(source, Mapping):
        config: object = source
        name = "the setup"
    else:
        path = Path(source).expanduser()
        try:
            config = loads(path.read_bytes())
        except (ValueError, UnicodeDecodeError, RecursionError) as exc:
            raise ValueError(f"{path} is not a setup file (not JSON): {exc}") from exc
        name = str(path)
    if not isinstance(config, Mapping) or not any(s in config for s in _SECTIONS):
        raise ValueError(
            f"No saved setup was found in {name}. Use a file saved with the "
            "import screen's Download setup file."
        )
    return ImportSetup(
        schemas=_schemas(config.get("column_mapping")),
        derive=_derive_lines(config.get("filename_derive")),
        keep_columns=_kept(config.get("keep_and_filter")),
        merge_character_boxes=_merges(config.get("steps")),
        recording=_recording(config),
        path=None if isinstance(source, Mapping) else str(source),
    )


def _schemas(mapping: object) -> dict[TableKind, dict[str, Any]]:
    if not isinstance(mapping, Mapping):
        return {}
    out: dict[TableKind, dict[str, Any]] = {}
    for kind, schema in MappingDocument.read(mapping).tables.items():
        schema = dict(schema)
        for key in _PICKED:
            value = schema.get(key)
            if isinstance(value, list):
                schema[key] = value[0] if len(value) == 1 else (value or None)
        out[kind] = schema
    return out


def _derive_lines(section: object) -> tuple[dict[str, object], ...]:
    """The applied lines, unless the screen's *Extract IDs*
    switch was saved off."""
    if not isinstance(section, Mapping):
        return ()
    widgets = section.get("widgets")
    if isinstance(widgets, Mapping) and widgets.get("wizard_filename_split") is False:
        return ()
    applied = section.get("applied")
    if not isinstance(applied, list):
        return ()
    return tuple(dict(line) for line in applied if isinstance(line, Mapping))


def _kept(section: object) -> tuple[str, ...]:
    if not isinstance(section, Mapping):
        return ()
    by_table = section.get("wizard_keep_by_table")
    columns = [
        *(section.get("wizard_keep_extra") or ()),
        *(
            column
            for picks in (by_table.values() if isinstance(by_table, Mapping) else ())
            if isinstance(picks, list)
            for column in picks
        ),
    ]
    return tuple(dict.fromkeys(str(c) for c in columns if isinstance(c, str) and c))


def _merges(steps: object) -> bool:
    return isinstance(steps, list) and AGGREGATE_STEP in steps


def _recording(config: Mapping[str, object]) -> SetupSnapshot | None:
    """The recording setup, with the screen of a settings file's sibling
    ``canvas_px`` section when the setup leaves it out; ``None`` when the file
    states no screen. The import screen then leaves the screen unanswered
    rather than take the default one, and so does a script: the screen the
    data records, or one estimated from it, is used."""
    section = config.get("experimental_setup")
    if not isinstance(section, Mapping):
        return None
    restored = dict(section)
    canvas = config.get("canvas_px")
    if isinstance(canvas, Mapping):
        for key, src in (("canvas_width", "width"), ("canvas_height", "height")):
            if canvas.get(src) is not None:
                restored.setdefault(key, canvas[src])
    if restored.get("canvas_width") is None or restored.get("canvas_height") is None:
        return None
    return SetupSnapshot.from_dict(restored)
