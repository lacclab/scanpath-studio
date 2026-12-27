"""Compare what Scanpath Studio draws with what EyeLink Data Viewer reports.

Reproduces the position check in the manuscript's Technical Validation section.
The sample data has 36 OneStop trials: 18 paragraphs, each read by two of the four
participants, who then answered a question about it. For every screen of these trials
(such as the paragraph and the question), the script saves the figure as SVG (a text
file that lists every drawn shape), reads the coordinates back and compares them with
Data Viewer's fixation and interest area reports. All distances are in screen pixels.

The sample data also has a QA screen in every trial, which shows the question and its
answers together. It repeats the positions of the fixations and areas of interest on
the separate question and answers screens, so it is left out here.

Seventeen of the fixations were recorded outside the screen. The SVG lists their
positions, so they are compared too, but the edge of the figure hides them.

The reports are the two files that ship in `scanpath_studio/sample_data`. The
script reads them directly, not through Scanpath Studio.

Run from the repo root:

    uv run python paper/paper_positions.py

Pass a folder to also keep the SVG files and one table per comparison:

    uv run python paper/paper_positions.py paper/figures/positions/
"""

from __future__ import annotations

import re
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

import scanpath_studio as sps

MONITOR = (2560, 1440)  # the size of the display, in pixels
REPORTS = Path(sps.__file__).parent / "sample_data"
SCREEN = ["participant_id", "unique_trial_id", "part"]
POSITION = ["CURRENT_FIX_X", "CURRENT_FIX_Y"]
EDGES = ["IA_LEFT", "IA_TOP", "IA_RIGHT", "IA_BOTTOM"]

# A fixation is a circle moved to translate(x,y). An area of interest is a
# rectangle drawn as M<left>,<top>H<right>V<bottom>H<left>Z.
CIRCLE = re.compile(r'<path class="point[^>]*?translate\(([\d.-]+),([\d.-]+)\)')
RECTANGLE = re.compile(r' d="M([\d.-]+),([\d.-]+)H([\d.-]+)V([\d.-]+)H[\d.-]+Z"')
# The figure has no margins, so the plot starts at the SVG's top left corner.
PLOT_AT_ORIGIN = '<g class="xy" transform=""'
WIDTH = re.compile(r'viewBox="0 0 ([\d.]+)')


def read_report(name: str, order: str) -> pd.DataFrame:
    """Data Viewer's rows for every screen but the QA ones, in the order drawn."""
    report = pd.read_csv(REPORTS / name)
    return report[~report["combined_screen"]].sort_values([*SCREEN, order])


def drawn_positions(svg: str, shape: re.Pattern[str]) -> np.ndarray:
    """The coordinates of every `shape` in the SVG, in screen pixels."""
    width = WIDTH.search(svg)
    if width is None or PLOT_AT_ORIGIN not in svg:
        raise ValueError("The plot must fill the SVG for its coordinates to be read.")
    return np.array(shape.findall(svg), dtype=float) * MONITOR[0] / float(width[1])


def compare(
    report: pd.DataFrame, columns: list[str], svgs: dict[tuple[str, str, str], str]
) -> pd.DataFrame:
    """The reported and drawn coordinates of every row, side by side."""
    shape = CIRCLE if columns == POSITION else RECTANGLE
    tables = []
    for screen, rows in report.groupby(SCREEN):
        drawn = drawn_positions(svgs[screen], shape)
        if len(drawn) != len(rows):
            raise ValueError(f"{screen}: {len(rows)} reported, {len(drawn)} drawn")
        table = rows[[*SCREEN, *columns]].reset_index(drop=True)
        table[[f"drawn_{column}" for column in columns]] = drawn
        tables.append(table)
    return pd.concat(tables, ignore_index=True)


def differences(table: pd.DataFrame, columns: list[str]) -> np.ndarray:
    """Drawn minus reported, one row per shape and one column per coordinate."""
    drawn = table[[f"drawn_{column}" for column in columns]].to_numpy()
    return drawn - table[columns].to_numpy()


def draw(
    screens: list[tuple[str, str, str]], out: Path
) -> dict[tuple[str, str, str], str]:
    """Save each screen's figure as SVG and return the SVG text."""
    data = sps.load_sample_data()
    svgs = {}
    for participant, trial, part in screens:
        figure = sps.plot_scanpath(
            data.words,
            data.fixations,
            participant=participant,
            trial=trial,
            screen=part,
            canvas_size=MONITOR,
            show_words=True,
            show_saccades=False,
            show_plot_frame=False,
        )
        path = out / f"{trial}_{part}.svg"
        sps.save_figure(figure, path)
        svgs[participant, trial, part] = path.read_text(encoding="utf-8")
    return svgs


def validate(out: Path, screens: int | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Each fixation's distance and each area's largest edge difference."""
    fixations = read_report("fixations.csv", "CURRENT_FIX_INDEX")
    areas = read_report("ia.csv", "IA_ID")
    keys = list(fixations.groupby(SCREEN).groups)[:screens]
    svgs = draw(keys, out)
    fixations, areas = (
        report[pd.MultiIndex.from_frame(report[SCREEN]).isin(keys)]
        for report in (fixations, areas)
    )
    fixation_table = compare(fixations, POSITION, svgs)
    area_table = compare(areas, EDGES, svgs)
    fixation_table.to_csv(out / "fixations.csv", index=False)
    area_table.to_csv(out / "areas_of_interest.csv", index=False)
    distance = np.hypot(*differences(fixation_table, POSITION).T)
    return distance, np.abs(differences(area_table, EDGES)).max(axis=1)


def main() -> None:
    with tempfile.TemporaryDirectory() as scratch:
        out = Path(sys.argv[1] if len(sys.argv) > 1 else scratch)
        out.mkdir(parents=True, exist_ok=True)
        distance, edge = validate(out)
    print(f"{len(distance):,} fixations: at most {distance.max():.3f} px apart")
    print(
        f"{len(edge):,} areas of interest: no edge off by more than {edge.max():.3f} px"
    )


if __name__ == "__main__":
    main()
