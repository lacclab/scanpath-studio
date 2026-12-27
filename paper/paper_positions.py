"""Compare what Scanpath Studio draws with what EyeLink Data Viewer reports.

Reproduces the position check in the manuscript's Technical Validation section, on
the 36 OneStop trials of the sample data. For the paragraph screen of every trial,
the script

1. draws the screen with Scanpath Studio and saves the figure as SVG, a text file
   that lists every drawn shape with its coordinates,
2. reads the coordinates of the fixations and areas of interest back from the SVG,
3. compares them with the coordinates in Data Viewer's reports, in screen pixels.

The reports are the two files in `scanpath_studio/sample_data`. The script reads them
directly, not through Scanpath Studio. Nine of the fixations were recorded outside the
screen: they are in the SVG and compared too, but the figure's edge hides them.

Run from the repo root (about a minute). The SVG files stay in OUTPUT:

    uv run python paper/paper_positions.py
"""

import re
from pathlib import Path

import numpy as np
import pandas as pd

import scanpath_studio as sps

REPORTS = Path(sps.__file__).parent / "sample_data"
OUTPUT = Path("paper/figures/positions")
WIDTH, HEIGHT = 2560, 1440  # the participants' screen, in pixels

# How the two shapes look in the SVG file. The parentheses mark the numbers to read.
# A fixation is a circle, placed by its center (x, y):
#     <path class="point plotly-customdata" transform="translate(144.34,79.28)" ...
FIXATION = r'<path class="point[^>]*translate\(([\d.-]+),([\d.-]+)\)'
# An area of interest is a rectangle, drawn from its left, top, right and bottom edge:
#     <path ... d="M134.25,57.75H184.13V99H134.25Z" ...
AREA = r' d="M([\d.-]+),([\d.-]+)H([\d.-]+)V([\d.-]+)H[\d.-]+Z"'


def load_report(name: str, order: str) -> pd.DataFrame:
    """The paragraph rows of a Data Viewer report, in the order they are drawn."""
    report = pd.read_csv(REPORTS / name)
    return report[report["part"] == "Paragraph"].sort_values(order)


def draw(data: sps.ScanpathData, participant: str, trial: str) -> str:
    """Draw a trial's paragraph with Scanpath Studio and return the SVG's text."""
    figure = sps.plot_scanpath(
        data.words,
        data.fixations,
        participant=participant,
        trial=trial,
        screen="Paragraph",
        canvas_size=(WIDTH, HEIGHT),
        show_words=True,
        show_saccades=False,
        show_plot_frame=False,
    )
    path = OUTPUT / f"{trial}.svg"
    # At the screen's own size, one unit in the SVG is one pixel on the screen.
    sps.save_figure(figure, path, width=WIDTH, height=HEIGHT)
    svg = path.read_text(encoding="utf-8")
    assert f'viewBox="0 0 {WIDTH} {HEIGHT}"' in svg, "the figure has the screen's size"
    assert '<g class="xy" transform=""' in svg, "the plot fills the figure"
    return svg


def read_svg(svg: str, shape: str) -> np.ndarray:
    """The coordinates of every `shape` in the SVG, one row per shape."""
    return np.array(re.findall(shape, svg), dtype=float)


def compare(
    svg: str, fixations: pd.DataFrame, areas: pd.DataFrame
) -> tuple[np.ndarray, np.ndarray]:
    """How far one trial's shapes are drawn from where the reports put them."""
    reported = fixations[["CURRENT_FIX_X", "CURRENT_FIX_Y"]].to_numpy()
    drawn = read_svg(svg, FIXATION)
    assert len(drawn) == len(reported), "every fixation is drawn once"
    x_difference, y_difference = (drawn - reported).T
    distances = np.sqrt(x_difference**2 + y_difference**2)

    reported = areas[["IA_LEFT", "IA_TOP", "IA_RIGHT", "IA_BOTTOM"]].to_numpy()
    drawn = read_svg(svg, AREA)
    assert len(drawn) == len(reported), "every area of interest is drawn once"
    edge_differences = np.abs(drawn - reported)

    return distances, edge_differences


def main() -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    data = sps.load_sample_data()
    trial_columns = ["participant_id", "unique_trial_id"]
    fixations = load_report("fixations.csv", "CURRENT_FIX_INDEX").groupby(trial_columns)
    areas = load_report("ia.csv", "IA_ID").groupby(trial_columns)

    distances, edge_differences = [], []
    for (participant, trial), trial_fixations in fixations:
        svg = draw(data, participant, trial)
        trial_areas = areas.get_group((participant, trial))
        distance, edge_difference = compare(svg, trial_fixations, trial_areas)
        distances.extend(distance)
        edge_differences.extend(edge_difference)

    print(f"{len(fixations)} paragraph screens")
    print(f"{len(distances):,} fixations, at most {np.max(distances):.3f} px off")
    print(
        f"{len(edge_differences):,} areas of interest, "
        f"no edge more than {np.max(edge_differences):.3f} px off"
    )


if __name__ == "__main__":
    main()
