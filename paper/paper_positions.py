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

# The columns of the reports that hold the coordinates.
CENTER = ["CURRENT_FIX_X", "CURRENT_FIX_Y"]
EDGES = ["IA_LEFT", "IA_TOP", "IA_RIGHT", "IA_BOTTOM"]

# The SVG file is text, with one <path ...> per drawn shape. Each pattern below finds
# all shapes of one kind and picks out their coordinates.
NUMBER = r"([\d.-]+)"

# A fixation is a circle, moved to its center. With its center at x = 384.9, y = 211.4:
#     <path class="point plotly-customdata" transform="translate(384.9,211.4)" ...
FIXATION = rf'<path class="point[^>]*translate\({NUMBER},{NUMBER}\)'

# An area of interest is a rectangle, drawn as if with a pen. With its left edge at 358,
# top at 154, right at 491 and bottom at 264:
#     <path ... d="M358,154H491V264H358Z" ...
#   M358,154  start at the top left corner
#   H491      draw across to the right edge
#   V264      draw down to the bottom edge
#   H358Z     draw back to the left edge and close the rectangle
AREA = rf' d="M{NUMBER},{NUMBER}H{NUMBER}V{NUMBER}H'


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
        show_word_boxes=True,
        show_saccades=False,
        show_plot_frame=False,
    )
    path = OUTPUT / f"{trial}.svg"
    # Laid out at the screen's own size, one unit in the SVG is one pixel on the screen.
    figure.update_layout(width=WIDTH, height=HEIGHT)
    sps.save_figure(figure, path)
    svg = path.read_text(encoding="utf-8")
    assert f'viewBox="0 0 {WIDTH} {HEIGHT}"' in svg, "the figure has the screen's size"
    assert '<g class="xy" transform=""' in svg, "the plot fills the figure"
    return svg


def compare(
    svg: str, shape: str, report: pd.DataFrame, columns: list[str]
) -> np.ndarray:
    """The absolute difference between every drawn and reported coordinate."""
    drawn = np.array(re.findall(shape, svg), dtype=float)
    reported = report[columns].to_numpy()
    assert len(drawn) == len(reported), "every row of the report is drawn once"
    return np.abs(drawn - reported)


def main() -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    data = sps.load_sample_data()
    trial_columns = ["participant_id", "unique_trial_id"]
    fixations = load_report("fixations.csv", "CURRENT_FIX_INDEX").groupby(trial_columns)
    areas = load_report("ia.csv", "IA_ID").groupby(trial_columns)

    fixation_differences, area_differences = [], []
    for trial, trial_fixations in fixations:
        svg = draw(data, *trial)
        trial_areas = areas.get_group(trial)
        fixation_differences.extend(compare(svg, FIXATION, trial_fixations, CENTER))
        area_differences.extend(compare(svg, AREA, trial_areas, EDGES))

    print(f"{len(fixations)} paragraph screens")
    print(f"{len(fixation_differences):,} fixations")
    print(f"  largest difference in x or y: {np.max(fixation_differences)} pixels")
    print(f"{len(area_differences):,} areas of interest")
    print(f"  largest difference in any edge: {np.max(area_differences)} pixels")


if __name__ == "__main__":
    main()
