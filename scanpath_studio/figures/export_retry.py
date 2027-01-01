"""Repair a bundle's failed figure and video files: draw only those again, copy
the rest."""

from __future__ import annotations

import csv
import io
import zipfile
from collections.abc import Iterable
from contextlib import nullcontext
from dataclasses import dataclass, replace
from tempfile import TemporaryFile
from time import perf_counter
from typing import TYPE_CHECKING

import pandas as pd

from ..shared.progress import report
from .export import (
    ExportOptions,
    ExportProgress,
    ExportRequest,
    PreviousBundle,
    bundle_member_names,
    write_bundle,
    write_inventory,
)
from .export_archive import open_bundle
from .export_status import (
    REPLAY_ARTIFACT,
    ExportStage,
    ExportStatus,
    FigureArtifact,
    StatusCallback,
    emit_status,
)

if TYPE_CHECKING:
    from .export_archive import DiskBundle

#: One row of a bundle's ``index.csv``.
Row = dict[str, str]
#: A reading's screen: ``(participant_id, trial_id, screen_id)``, as text.
UnitKey = tuple[str, str, str]


def _index(archive: zipfile.ZipFile) -> list[Row]:
    with (
        archive.open("index.csv") as member,
        io.TextIOWrapper(member, encoding="utf-8", newline="") as text,
    ):
        return list(csv.DictReader(text))


def _unit_key(row: Row) -> UnitKey:
    return row["participant_id"], row["trial_id"], row["screen_id"]


def _figure_row(row: Row) -> bool:
    artifact = row["artifact"]
    return artifact == "layers" or FigureArtifact.from_inventory(artifact) is not None


def _count(inventory: list[Row], status: str, *, videos: bool) -> int:
    """How many figure files, or else videos, ``inventory`` lists as ``status``."""
    return sum(
        row["status"] == status
        and _figure_row(row)
        and (row["artifact"] == REPLAY_ARTIFACT) == videos
        for row in inventory
    )


def _failed_figure(row: Row) -> bool:
    return row["status"] == "failed" and _figure_row(row)


class UnitRetry:
    """Which named files of one screen to retry, and which layers are still
    undiscovered."""

    def __init__(self, rows: Iterable[Row]) -> None:
        self.rows: dict[tuple[FigureArtifact, str], Row] = {}
        self.paths: dict[tuple[str, str], str] = {}
        self.layer_failures: list[tuple[str, str, str]] = []
        self.needs_split = False
        for row in rows:
            artifact, fmt, path = row["artifact"], row["format"], row["path"]
            output = FigureArtifact.from_inventory(artifact)
            if output is not None:
                self.rows[output, fmt] = row
                if path:
                    self.paths[output.path_key, fmt] = path
            of_a_layer = output is None or output.layer is not None
            if row["status"] == "failed" and of_a_layer:
                self.layer_failures.append((artifact, fmt, path))
                self.needs_split |= artifact == "layers"

    @property
    def layer_names(self) -> set[str] | None:
        if self.needs_split:
            return None
        return {
            output.layer
            for (output, _), row in self.rows.items()
            if output.layer is not None and row["status"] == "failed"
        }

    def wants(self, artifact: FigureArtifact, fmt: str) -> bool:
        row = self.rows.get((artifact, fmt))
        if row is not None:
            return row["status"] == "failed"
        # An earlier split failed before finding every layer. Older inventories
        # can also have successful named layers beside that failure.
        return artifact.layer is not None and self.needs_split


@dataclass(frozen=True)
class RetryPlan:
    """The screens with failed figure files, and every name the bundle has
    given out already, which the repaired files must not take."""

    units: dict[UnitKey, UnitRetry]
    reserved: set[str]

    def needs_kaleido(self) -> bool:
        return any(
            unit.needs_split
            or any(
                row["status"] == "failed" and fmt != "html"
                for (_, fmt), row in unit.rows.items()
            )
            for unit in self.units.values()
        )

    def needs_figure(self) -> bool:
        """Whether a still figure or a layer failed, not only videos."""
        return any(
            unit.needs_split
            or any(
                row["status"] == "failed" and not output.replay
                for (output, _), row in unit.rows.items()
            )
            for unit in self.units.values()
        )

    def select_units(self, units: pd.DataFrame) -> pd.DataFrame:
        keys = [
            (str(p), str(t), str(s) if pd.notna(s) else "")
            for p, t, s in units.reindex(
                columns=["participant_id", "trial_id", "screen_id"]
            ).itertuples(index=False, name=None)
        ]
        if self.units.keys() - set(keys):
            raise ValueError(
                "A reading or screen from the failed export is missing. Build a new bundle."
            )
        return units.take([row for row, key in enumerate(keys) if key in self.units])


def _copy_member(
    source: zipfile.ZipFile, destination: zipfile.ZipFile, info: zipfile.ZipInfo
) -> None:
    # A fresh header, not a copy of the source's: its extra field holds the
    # source's own Zip64 sizes and offset, which zipfile would write beside the
    # field it adds, leaving a local header extractors reject. The known size
    # still decides whether this member needs Zip64.
    target = zipfile.ZipInfo(info.filename, info.date_time)
    target.compress_type = info.compress_type
    target.external_attr = info.external_attr
    target.file_size = info.file_size
    with source.open(info) as src, destination.open(target, "w") as dest:
        while chunk := src.read(1024 * 1024):
            report()
            dest.write(chunk)


def _plan(
    options: ExportOptions, previous: zipfile.ZipFile, inventory: list[Row]
) -> RetryPlan | None:
    """The retry of ``inventory``'s failed figure files, or ``None`` when none
    failed."""
    rows_by_unit: dict[UnitKey, list[Row]] = {
        _unit_key(row): [] for row in inventory if _failed_figure(row)
    }
    if not rows_by_unit:
        return None
    for row in inventory:
        if _figure_row(row) and _unit_key(row) in rows_by_unit:
            rows_by_unit[_unit_key(row)].append(row)
    return RetryPlan(
        {key: UnitRetry(rows) for key, rows in rows_by_unit.items()},
        set(bundle_member_names(options))
        | set(previous.namelist())
        | {row["path"] for row in inventory if row["path"]},
    )


def _redraw(
    request: ExportRequest,
    options: ExportOptions,
    plan: RetryPlan,
    repair_archive: zipfile.ZipFile,
    status_callback: StatusCallback | None,
) -> ExportProgress:
    """Draw the failed files again into ``repair_archive``, with only the
    figure files on: the tables, configs and metadata are already in the
    bundle. One renderer draws every selected screen and format, and the naming
    and title patterns stay the user's, so an earlier split that could not name
    its layers names them as the bundle would have."""

    def on_render_status(status: ExportStatus) -> None:
        if status_callback and status.stage != ExportStage.READY:
            status_callback(status)

    renderer_options = replace(
        options,
        include_plot_config=False,
        include_annotations=False,
        include_fixations=False,
        include_measures=False,
        include_raw_gaze=False,
        include_analysis_family=False,
        metadata_fields=(),
        trial_metadata_fields=(),
        text_metadata_fields=(),
    )
    readings = {(p, t) for p, t, _ in plan.units}
    combos = request.combos
    selected = [
        (str(p), str(t)) in readings
        for p, t in combos[["participant_id", "trial_id"]].itertuples(
            index=False, name=None
        )
    ]
    _, rerun = write_bundle(
        replace(request, combos=combos.loc[selected]),
        renderer_options,
        sink=repair_archive,
        retry=plan,
        status_callback=on_render_status,
    )
    return rerun


def _merge(
    previous: zipfile.ZipFile,
    rebuilt: zipfile.ZipFile,
    archive: zipfile.ZipFile,
    inventory: list[Row],
) -> tuple[list[Row], int]:
    """Copy ``previous`` and ``rebuilt``'s new files into ``archive``; return
    its inventory and how many of the old failures this run did not reach.

    Each failed reading's old rows give way to the actual named outcomes. A
    previously named layer stays failed if a later split cannot find it, so its
    absence cannot count as a successful retry."""
    for info in previous.infolist():
        if info.filename != "index.csv":
            _copy_member(previous, archive, info)
    new_rows = [row for row in _index(rebuilt) if _figure_row(row)]

    def file_key(row: Row) -> tuple[UnitKey, str, str]:
        return _unit_key(row), row["artifact"], row["format"]

    updated = {file_key(row) for row in new_rows}
    inventory = [
        row
        for row in inventory
        if not _failed_figure(row)
        or (row["artifact"] != "layers" and file_key(row) not in updated)
    ]
    still_failed = sum(map(_failed_figure, inventory))
    for row in new_rows:
        if row["status"] == "written":
            _copy_member(rebuilt, archive, rebuilt.getinfo(row["path"]))
    inventory.extend(new_rows)
    report()
    write_inventory(archive, inventory)
    return inventory, still_failed


def retry_failed_figures(
    request: ExportRequest,
    options: ExportOptions,
    previous: PreviousBundle,
    *,
    sink: zipfile.ZipFile | None = None,
    status_callback: StatusCallback | None = None,
) -> tuple[bytes | DiskBundle | None, ExportProgress]:
    """Keep ``previous``'s files and draw only its failed figures, figure
    layers and videos again: :func:`export.bulk_export` with ``resume``."""
    started = perf_counter()
    with (
        open_bundle(previous.data) as original,
        zipfile.ZipFile(original) as bundle,
        TemporaryFile() as repaired,
    ):
        inventory = _index(bundle)
        plan = _plan(options, bundle, inventory)
        if plan is None:
            return previous.data, previous.progress
        with zipfile.ZipFile(repaired, "w", zipfile.ZIP_DEFLATED) as repair_archive:
            rerun = _redraw(request, options, plan, repair_archive, status_callback)
        emit_status(
            status_callback,
            ExportStage.FINALIZING,
            "Combining the repaired figures with the original files…",
            started_at=started,
        )
        output = io.BytesIO()
        with (
            zipfile.ZipFile(repaired) as rebuilt,
            nullcontext(sink)
            if sink is not None
            else zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive,
        ):
            inventory, still_failed = _merge(bundle, rebuilt, archive, inventory)
            progress = replace(
                previous.progress,
                files_written=len(archive.namelist()),
                figures_written=_count(inventory, "written", videos=False),
                figures_failed=_count(inventory, "failed", videos=False),
                videos_written=_count(inventory, "written", videos=True),
                videos_failed=_count(inventory, "failed", videos=True),
                # A file this run failed on counts when the failure can pass on
                # another try; one it did not reach again counts as before.
                retryable_figures=rerun.retryable_figures + still_failed,
                errors=[
                    f"{row['participant_id']}/{row['trial_id']}: {row['note']}"
                    for row in inventory
                    if row["status"] in {"failed", "skipped"}
                ],
            )
    emit_status(
        status_callback,
        ExportStage.READY,
        "Export archive is ready.",
        started_at=started,
        completed=progress.finished_trials,
        total=progress.total_trials,
    )
    return output.getvalue() if sink is None else None, progress
