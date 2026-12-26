"""Check the drawn figure against made-up trials whose true values are known.

Reproduces the independent check in the manuscript's Technical Validation
section. The script

1. makes up trials: where each word box is, and where, when and for how long the
   reader looked;
2. draws every trial with the `scanpath-studio render` command and saves it as
   SVG, a text file that lists every drawn shape;
3. reads the shapes back from the SVG and compares them with the made-up values.

Nothing here imports Scanpath Studio: the expected values are calculated below
from the made-up tables, and the drawn ones are read from the saved file. The
words' text, and the colors of the circles and lines, are not compared.

The heatmap is half transparent, as it is by default in the app. A word's color is
therefore taken as it looks on the white background. The word boxes are drawn as
outlines, because their fill would lie over the heatmap's colors.

Run from the repo root:

    uv run python paper/paper_made_up_trials.py

Pass a folder to also keep the made-up tables, the SVG files and one table per
comparison:

    uv run python paper/paper_made_up_trials.py paper/figures/made_up_trials/
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import NamedTuple

import numpy as np
import pandas as pd

SCREENS = [(1280, 1024), (1920, 1080), (2560, 1440)]  # in pixels
PARTICIPANTS = 4
TRIALS = 5  # per participant; participants share the trial names
LINES, WORDS_PER_LINE = 5, 6
FIXATIONS = 30  # per trial
TRIAL = ["participant_id", "trial_id"]
EDGES = ["left", "top", "right", "bottom"]
ENDS = ["from_x", "from_y", "to_x", "to_y"]

# A circle's diameter grows with the square root of the fixation's duration,
# from 8 px at 50 ms or less to 24 px at 600 ms or more, in pixels of the figure.
DURATIONS = (50, 600)
DIAMETERS = (8, 24)
RENDER = [
    *("--word-boxes", "--fixation-index", "--heatmap", "--no-plot-frame"),
    *("--heatmap-style", "word-boxes", "--heatmap-metric", "duration_ms"),
    *("--heatmap-opacity", "0.5", "--word-box-fill-opacity", "0"),
    *("--marker-size-scale", "sqrt"),
    *("--marker-duration-range", *map(str, DURATIONS)),
    *("--marker-size-range", *map(str, DIAMETERS)),
]

# How each part of the figure is written in the SVG.
NUMBER = r"(-?[\d.]+(?:e-?\d+)?)"
PLOT = re.compile(rf'class="plotclip"><rect width="{NUMBER}" height="{NUMBER}"')
# The plot can start a fraction of a pixel below the figure's top left corner. Its
# circles, lines and numbers are placed from the plot's corner, and its rectangles
# from the figure's.
CORNER = re.compile(rf'<g class="xy" transform="(?:translate\({NUMBER},{NUMBER}\))?"')
CIRCLE = re.compile(
    rf'<path class="point[^>]*?translate\({NUMBER},{NUMBER}\)" d="M{NUMBER},0A'
)
SACCADE = re.compile(rf'<path class="js-line" d="M{NUMBER},{NUMBER}L{NUMBER},{NUMBER}"')
LABEL = re.compile(
    rf'translate\({NUMBER},{NUMBER}\)"><text x="{NUMBER}" y="{NUMBER}"[^>]*>(\d+)</text>'
)
RECTANGLE = re.compile(
    rf' d="M{NUMBER},{NUMBER}H{NUMBER}V{NUMBER}H[^"]*Z" style="([^"]*)"'
)
FILL = re.compile(r"fill: rgb\((\d+), (\d+), (\d+)\)")
OPACITY = re.compile(r"(?<![-\w])opacity: ([\d.]+)")
# The color bar: its colors from bottom to top, its box, and its tick labels.
STOP = re.compile(r'<stop offset="([\d.]+)%" stop-color="rgb\((\d+), (\d+), (\d+)\)"')
BAR = re.compile(rf'class="cboutline" x="{NUMBER}" y="{NUMBER}"[^>]*height="{NUMBER}"')
TICK = re.compile(
    r'tick"><text[^>]*transform="translate\(0,([\d.]+)\)"[^>]*>([\d.]+)</text>'
)


def make_up_trials(seed: int = 0) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The words and fixations tables, with their rows in a random order."""
    random = np.random.default_rng(seed)
    words, fixations = [], []
    for number in range(PARTICIPANTS * TRIALS):
        width, height = SCREENS[number % len(SCREENS)]
        trial = {
            "participant_id": f"reader{number // TRIALS + 1}",
            "trial_id": f"trial{number % TRIALS + 1}",
        }
        screen = {"screen_width": width, "screen_height": height}
        boxes = made_up_boxes(random, width, height)
        words.append(boxes.assign(**trial, **screen))
        fixations.append(
            made_up_fixations(random, boxes, width, height).assign(**trial)
        )
    return (
        pd.concat(words).sample(frac=1, random_state=seed),
        pd.concat(fixations).sample(frac=1, random_state=seed),
    )


def made_up_boxes(random: np.random.Generator, width: int, height: int) -> pd.DataFrame:
    """Lines of word boxes of random widths, with a random gap after each."""
    rows = []
    for line in range(LINES):
        left = random.uniform(0.05, 0.15) * width
        top = (line + 0.8) * height / (LINES + 1)
        for _ in range(WORDS_PER_LINE):
            box_width = random.uniform(0.04, 0.12) * width
            letters = random.choice(list("abcdefghij"), random.integers(1, 10))
            rows.append((left, top, box_width, height / 12, "".join(letters)))
            left += box_width + random.uniform(0.002, 0.01) * width
    boxes = pd.DataFrame(rows, columns=["x", "y", "width", "height", "text"]).round(2)
    return boxes.assign(word_id=range(1, len(boxes) + 1))


def made_up_fixations(
    random: np.random.Generator, boxes: pd.DataFrame, width: int, height: int
) -> pd.DataFrame:
    """Four in five fixations land on a random word, the others anywhere."""
    word = boxes.sample(FIXATIONS, replace=True, random_state=random)
    on_word = random.random(FIXATIONS) < 0.8
    across, down = random.random((2, FIXATIONS))
    duration = random.integers(20, 900, FIXATIONS)
    start = np.cumsum(duration + random.integers(15, 80, FIXATIONS)) - duration
    return pd.DataFrame(
        {
            "x": np.where(on_word, word["x"] + across * word["width"], across * width),
            "y": np.where(on_word, word["y"] + down * word["height"], down * height),
            "duration_ms": duration,
            "timestamp_ms": start,
        }
    ).round(2)


def draw(trial: tuple[str, str], screen: tuple[int, int], out: Path) -> str:
    """Draw one trial of the saved tables with the app, and return the SVG text."""
    path = out / f"{trial[0]}_{trial[1]}.svg"
    tables = ["--words", out / "words.csv", "--fixations", out / "fixations.csv"]
    choice = ["-p", trial[0], "-t", trial[1], "--canvas", f"{screen[0]}x{screen[1]}"]
    command = [sys.executable, "-m", "scanpath_studio", "render"]
    command += [*map(str, tables), *choice, *RENDER, "-o", str(path)]
    done = subprocess.run(command, check=False, capture_output=True, text=True)
    if done.returncode:
        raise RuntimeError(f"The app could not draw {trial}:\n{done.stderr}")
    return path.read_text(encoding="utf-8")


def numbers(found: list[tuple[str, ...]]) -> np.ndarray:
    return np.array(found, dtype=float)


def expected_diameters(duration: pd.Series) -> np.ndarray:
    """The circle diameter for each duration, in pixels of the figure."""
    shortest, longest = np.sqrt(DURATIONS)
    share = (np.sqrt(duration.clip(*DURATIONS)) - shortest) / (longest - shortest)
    return (DIAMETERS[0] + share * (DIAMETERS[1] - DIAMETERS[0])).to_numpy()


def dwell_times(words: pd.DataFrame, fixations: pd.DataFrame) -> np.ndarray:
    """The summed duration of the fixations inside each word's box, in ms."""
    x, y = fixations["x"].to_numpy(), fixations["y"].to_numpy()
    duration = fixations["duration_ms"].to_numpy()
    return np.array(
        [
            duration[(left <= x) & (x < right) & (top <= y) & (y < bottom)].sum()
            for left, top, right, bottom in words[EDGES].to_numpy()
        ]
    )


def read_color_bar(svg: str, colors: np.ndarray) -> np.ndarray:
    """The value of each color, read off the color bar drawn in the figure."""
    stops = numbers(STOP.findall(svg))
    share = np.linspace(0, 1, 10_001)
    bar = np.column_stack(
        [np.interp(share, stops[:, 0] / 100, stops[:, i]) for i in (1, 2, 3)]
    )
    nearest = [np.abs(bar - color).sum(axis=1).argmin() for color in colors]
    _, top, height = numbers(BAR.findall(svg))[0]
    ticks = numbers(TICK.findall(svg))
    slope, zero = np.polyfit(ticks[:, 0], ticks[:, 1], 1)
    return zero + slope * (top + height * (1 - share[nearest]))


def check_count(part: str, drawn: int, known: int) -> None:
    if drawn != known:
        raise ValueError(f"{part}: {known} made up, {drawn} drawn")


class Drawn(NamedTuple):
    """The shapes in the saved figure, one row per shape.

    Positions are in screen pixels; `diameters` and `gaps` are in pixels of the
    figure.
    """

    centers: np.ndarray  # of the circles: x, y
    diameters: np.ndarray
    saccades: np.ndarray  # from x, from y, to x, to y
    numbers: np.ndarray
    number_x: np.ndarray
    gaps: np.ndarray  # from each circle's top edge up to its number
    boxes: np.ndarray  # left, top, right, bottom
    tints: np.ndarray  # the heatmap's rectangles: left, top, right, bottom
    tint_values: np.ndarray  # read off the color bar


def read_figure(svg: str, screen_width: int) -> Drawn:
    """Read every shape of a saved figure."""
    plot_width, _ = numbers(PLOT.findall(svg))[0]
    scale = screen_width / plot_width
    left, top = (float(offset or 0) for offset in CORNER.findall(svg)[0])

    circles = numbers(CIRCLE.findall(svg))
    labels = numbers(LABEL.findall(svg))
    if len(labels) != len(circles):
        raise ValueError(f"{len(circles)} fixations but {len(labels)} numbers drawn")
    circle_top = circles[:, 1] - circles[:, 2]

    # The heatmap's rectangles have no outline; the word boxes have one.
    rectangles = RECTANGLE.findall(svg)
    is_tint = np.array(["stroke-width: 0px" in style for *_, style in rectangles])
    edges = numbers([edge for *edge, _ in rectangles]) - [left, top, left, top]
    colors = numbers([FILL.findall(style)[0] for *_, style in rectangles])
    # A word box is seen by its outline, and the heatmap by its fill.
    unseen = [
        ("fill-opacity: 0;" if tint else "stroke-opacity: 0;") in style
        for tint, (*_, style) in zip(is_tint, rectangles, strict=True)
    ]
    if any(unseen) or min(map(float, OPACITY.findall(svg))) == 0:
        raise ValueError("The figure has an invisible shape.")
    opacity = numbers([OPACITY.findall(style)[:1] for *_, style in rectangles])
    colors_on_white = opacity * colors + (1 - opacity) * 255
    return Drawn(
        centers=circles[:, :2] * scale,
        diameters=2 * circles[:, 2],
        saccades=numbers(SACCADE.findall(svg)) * scale,
        numbers=labels[:, 4].astype(int),
        number_x=(labels[:, 0] + labels[:, 2]) * scale,
        gaps=circle_top - (labels[:, 1] + labels[:, 3]),
        boxes=edges[~is_tint] * scale,
        tints=edges[is_tint] * scale,
        tint_values=read_color_bar(svg, colors_on_white[is_tint]),
    )


def match_boxes(part: str, words: pd.DataFrame, drawn: np.ndarray) -> pd.DataFrame:
    """The made-up box closest to each drawn one, and the drawn edges beside it."""
    check_count(part, len(drawn), len(words))
    apart = np.abs(drawn[:, None] - words[EDGES].to_numpy()[None]).max(axis=2)
    known = words.iloc[apart.argmin(axis=1)].reset_index(drop=True)
    check_count(f"Different {part.lower()}", known["word_id"].nunique(), len(words))
    known[[f"drawn_{edge}" for edge in EDGES]] = drawn
    return known


def compare(
    words: pd.DataFrame, fixations: pd.DataFrame, drawn: Drawn
) -> dict[str, pd.DataFrame]:
    """One trial's made-up and drawn values side by side, one table per part."""
    fixations = fixations.sort_values("timestamp_ms").reset_index(drop=True)
    center = fixations[["x", "y"]].to_numpy()

    check_count("Fixations", len(drawn.centers), len(fixations))
    circles = fixations[["x", "y", "duration_ms"]].copy()
    circles["diameter"] = expected_diameters(fixations["duration_ms"])
    circles[["drawn_x", "drawn_y"]] = drawn.centers
    circles["drawn_diameter"] = drawn.diameters

    check_count("Saccades", len(drawn.saccades), len(fixations) - 1)
    saccades = pd.DataFrame(np.hstack([center[:-1], center[1:]]), columns=ENDS)
    saccades[[f"drawn_{end}" for end in ENDS]] = drawn.saccades

    labels = pd.DataFrame({"number": range(1, len(fixations) + 1), "x": center[:, 0]})
    labels["drawn_number"] = drawn.numbers
    labels["drawn_x"] = drawn.number_x
    labels["gap_above_circle"] = drawn.gaps

    words = words.assign(
        left=words["x"],
        top=words["y"],
        right=words["x"] + words["width"],
        bottom=words["y"] + words["height"],
    )
    words["dwell_ms"] = dwell_times(words, fixations)
    looked_at = words[words["dwell_ms"] > 0]
    heatmap = match_boxes("Colored words", looked_at, drawn.tints)
    heatmap["drawn_dwell_ms"] = drawn.tint_values
    heatmap["color_bar_top_ms"] = looked_at["dwell_ms"].max()

    return {
        "fixations": circles,
        "saccades": saccades,
        "fixation_numbers": labels,
        "word_boxes": match_boxes("Word boxes", words, drawn.boxes),
        "heatmap": heatmap,
    }


def validate(out: Path, trials: int | None = None) -> dict[str, pd.DataFrame]:
    """Draw the made-up trials and compare each one, one table per part."""
    words, fixations = make_up_trials()
    words.to_csv(out / "words.csv", index=False)
    fixations.to_csv(out / "fixations.csv", index=False)
    fixations_of = fixations.groupby(TRIAL)
    compared: dict[str, list[pd.DataFrame]] = {}
    for trial, boxes in list(words.groupby(TRIAL))[:trials]:
        screen = boxes[["screen_width", "screen_height"]].iloc[0]
        drawn = read_figure(draw(trial, tuple(screen), out), screen.iloc[0])
        parts = compare(boxes, fixations_of.get_group(trial), drawn)
        for part, table in parts.items():
            named = table.assign(participant_id=trial[0], trial_id=trial[1])
            compared.setdefault(part, []).append(named)
    tables = {part: pd.concat(each) for part, each in compared.items()}
    for part, table in tables.items():
        table.to_csv(out / f"compared_{part}.csv", index=False)
    return tables


def largest_difference(table: pd.DataFrame, columns: list[str]) -> float:
    """The largest difference between the made-up and the drawn `columns`."""
    drawn = table[[f"drawn_{column}" for column in columns]].to_numpy()
    return float(np.abs(drawn - table[columns].to_numpy()).max())


def report(tables: dict[str, pd.DataFrame]) -> str:
    """One line per part of the figure: how many, and the largest difference."""
    fixations, saccades, labels, boxes, heatmap = tables.values()
    wrong = int((labels["number"] != labels["drawn_number"]).sum())
    gap = labels["gap_above_circle"]
    dwell = largest_difference(heatmap, ["dwell_ms"])
    share = (heatmap["drawn_dwell_ms"] - heatmap["dwell_ms"]).abs()
    share = (share / heatmap["color_bar_top_ms"]).max()
    return "\n".join(
        [
            f"{len(fixations):,} fixations: centers at most "
            f"{largest_difference(fixations, ['x', 'y']):.3f} px off, diameters at "
            f"most {largest_difference(fixations, ['diameter']):.3f} px off",
            f"{len(saccades):,} saccades: ends at most "
            f"{largest_difference(saccades, ENDS):.3f} px off",
            f"{len(labels):,} fixation numbers: {wrong} wrong, at most "
            f"{largest_difference(labels, ['x']):.3f} px off sideways, "
            f"{gap.min():.1f} to {gap.max():.1f} px above their circle",
            f"{len(boxes):,} word boxes: edges at most "
            f"{largest_difference(boxes, EDGES):.3f} px off",
            f"{len(heatmap):,} colored words: edges at most "
            f"{largest_difference(heatmap, EDGES):.3f} px off, dwell times read off "
            f"the color bar at most {dwell:.1f} ms off ({share:.2%} of the bar)",
        ]
    )


def main() -> None:
    with tempfile.TemporaryDirectory() as scratch:
        out = Path(sys.argv[1] if len(sys.argv) > 1 else scratch)
        out.mkdir(parents=True, exist_ok=True)
        tables = validate(out)
    print(report(tables))


if __name__ == "__main__":
    main()
