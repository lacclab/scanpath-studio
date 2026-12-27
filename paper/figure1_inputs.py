"""Write the data and settings files Figure 1's panels are drawn from.

Figure 1 (``paper_fig_workflow.py``) draws every panel from files a reader can
open in Scanpath Studio, so each one can be made again in the app:

- ``figure1/sentence/``: a made-up sentence and two made-up readings of it
  (Words and Fixations tables), and one settings file per Scanpath View panel.
  Load the two tables as a dataset, then open a panel's settings file with
  **Share → Settings file** (or ``scanpath-studio render --settings``, or
  ``figure_from_settings``).
- ``figure1/texts/``: a made-up study's passage screens only (its tables are in
  ``tests/fixtures/made_up_study``), with its texts named Text 1 to Text 4 (by
  mean reading time per word, highest first) and its reader groups named Native
  and Non-native. Its ``recipes/`` are the analysis recipes the two Corpus
  Analysis views downloaded in the app, with their chart layout; this script
  leaves them as they are.

The readings are made up so each view shows its point; their words sit in the
sample data's monospace layout (its left edge, character width and line box).
Run this once after changing them, from the repo root:
  uv run python paper/figure1_inputs.py
"""

from __future__ import annotations

import json
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any

import pandas as pd

import scanpath_studio as sps
from scanpath_studio.analysis import aggregation
from scanpath_studio.figures import figure_style
from scanpath_studio.figures.export import ExportOptions

sys.path.insert(0, str(Path(__file__).resolve().parent))
from paper_figs import paragraph_demo

HERE = Path(__file__).resolve().parent / "figure1"
SENTENCE_DIR = HERE / "sentence"
TEXTS_DIR = HERE / "texts"
STUDY_DIR = HERE.parents[1] / "tests" / "fixtures" / "made_up_study"

# The made-up text, one string per line.
SENTENCE = ("The farmers built a new fence", "to keep the wolves out.")
TEXT_ID = "fence"
# Each reading as (participant, trial) and its fixations as (word number, where
# in the word from its left edge, duration in ms): a careful reader who
# refixates and regresses, and a fast one who skips and regresses once.
# Words: The 1, farmers 2, built 3, a 4, new 5, fence 6 / to 7, keep 8, the 9,
# wolves 10, out. 11.
READINGS: dict[tuple[str, str], tuple[tuple[int, float, int], ...]] = {
    ("P1", "Trial 1"): (
        (1, 0.5, 120), (2, 0.35, 260), (3, 0.2, 340), (5, 0.45, 180),
        (3, 0.85, 220), (6, 0.5, 300),
        (8, 0.4, 280), (10, 0.35, 380), (10, 0.75, 160), (11, 0.4, 240),
    ),
    ("P2", "Trial 2"): (
        (2, 0.4, 160), (3, 0.5, 230), (6, 0.4, 300), (2, 0.6, 130),
        (6, 0.5, 190), (8, 0.5, 250), (10, 0.4, 320), (11, 0.3, 170),
    ),
}  # fmt: skip
SACCADE_MS = 30
LINE_BOX = 64  # px of each word box kept, of the study's 111
# px, so a line isn't ruler-straight
Y_JITTER = (-6, 4, -2, 7, 0, -5, 3, -3, 6, -1, 2, -4)
LAYOUT_TEXT = "2_2_4_Ele"  # the sample paragraph whose layout the sentence takes

# The made-up study's texts, as Figure 1 names them, and its reader groups.
TEXT_NAMES = {
    "fisherman": "Text 1",
    "maps": "Text 2",
    "bees": "Text 3",
    "ferry": "Text 4",
}
GROUP_NAMES = {"L1": "Native", "L2": "Non-native"}

TRIAL_COLORS = ("#1f77b4", "#e45756")  # Compare's first and second reading
INK = "#111111"  # Figure 1's text
FONT_FAMILY = "Carlito, Calibri, DejaVu Sans"  # Figure 1's font, Calibri's metrics
SCREEN = {"canvas_size": figure_style.DEFAULT_FIGURE_SIZE, "fit_to_monitor": False}
TRIAL_1 = {
    "fixation_color": TRIAL_COLORS[0],
    "saccade_color": TRIAL_COLORS[0],
    "show_fixation_colorbar": False,
    "show_heatmap_colorbar": False,
}
# Fixation size by duration: 100 to 400 ms drawn 8 to 40 px, linearly, so the
# made-up durations' spread shows at thumbnail size.
SIZE_BY_DURATION = {
    "marker_size_range": (8, 40),
    "marker_size_scale": "linear",
    "marker_duration_range": (100, 400),
}
# Each Scanpath View panel's figure options, as plot_scanpath takes them.
PANELS: dict[str, dict[str, Any]] = {
    "scanpath": {"show_word_boxes": False, **SIZE_BY_DURATION, **SCREEN, **TRIAL_1},
    # Two overlaid readings: the words become light blocks, so the two
    # scanpaths drawn over them carry the comparison.
    "compare": {
        "show_word_boxes": False,
        "redact_text": True,
        "text_color": "#d9d9d9",
        "saccade_opacity": 0.8,
        "fixation_opacity": 1.0,
        **SIZE_BY_DURATION,
        **SCREEN,
    },
    "heatmap": {
        "show_heatmap": True,
        "show_fixations": False,
        "show_saccades": False,
        "show_word_boxes": False,
        **SCREEN,
        **TRIAL_1,
    },
    # Drawn about as wide for its height as the two lines, so it sits in the
    # grid; whole seconds up to 3 s, past the last fixation, so the axis ends
    # on a tick; the y title on one line over the plot, as a short panel has
    # no height for it beside the axis.
    "time": {
        "x_field": "@elapsed_seconds",
        "y_field": "x",
        "canvas_size": (1600, 440),
        "marker_size_range": (6, 6),
        "x_axis_title": "",
        "x_tick_step": 1,
        "x_tick_suffix": " s",
        "chart_x_range": (-0.05, 3.05),
        "y_axis_title": "Position (px)",
        "y_axis_title_position": "above",
        "y_tick_step": 200,
        "base_font_size": 84,
        "font_family": FONT_FAMILY,
        "font_color": INK,
        **TRIAL_1,
    },
    "illustration": {
        "illustration": True,
        "illustration_label": "hide",
        "fixation_snap_position": -0.3,
        "show_fixation_index": True,
        "fixation_index_font_size": 44,
        "show_saccade_arrows": True,
        "saccade_arrow_size": 18,
        # The panel's own frame stands in for the plot's border.
        "show_plot_frame": False,
        # Room above the text for the return sweep's arc.
        "x_range": (329.5, 956.5),
        "y_range": (89.7, 324.5),
        **SCREEN,
    },
}
COMPARE_LABELS = ("Trial 1", "Trial 2")


def made_up_sentence() -> tuple[pd.DataFrame, pd.DataFrame]:
    """``SENTENCE`` in the sample paragraph's layout, and ``READINGS`` of it,
    as Words and Fixations tables."""
    words, _ = paragraph_demo()
    text = words[words["text_id"].eq(LAYOUT_TEXT)]
    first = text[text["word_id"].eq(text["word_id"].min())].iloc[0]
    char_w = float(first["width"] / (len(first["text"]) + 1))
    left = float(first["x"])
    top = float(first["y"] + (first["height"] - LINE_BOX) / 2)
    font = {
        k: first[k]
        for k in ("stimulus_font_px", "stimulus_font_family", "stimulus_font_weight")
    }
    boxes = []
    word_id = 0
    for line, line_text in enumerate(SENTENCE):
        x = left
        for token in line_text.split():
            word_id += 1
            width = (len(token) + 1) * char_w
            boxes.append({
                "word_id": word_id, "text": token, "line_idx": line + 1,
                "x": x, "y": top + line * LINE_BOX, "width": width,
                "height": LINE_BOX, **font,
            })  # fmt: skip
            x += width
    box = pd.DataFrame(boxes).set_index("word_id")
    word_rows, fixation_rows = [], []
    for (participant, trial), reading in READINGS.items():
        ids = {"participant_id": participant, "trial_id": trial, "text_id": TEXT_ID}
        word_rows += [ids | {"word_id": k} | row.to_dict() for k, row in box.iterrows()]
        start = 0
        for k, (word, where, duration) in enumerate(reading):
            fixation_rows.append(ids | {
                "fixation_id": k + 1,
                "x": box.at[word, "x"] + where * box.at[word, "width"],
                "y": box.at[word, "y"] + 0.5 * LINE_BOX + Y_JITTER[k % len(Y_JITTER)],
                "duration_ms": duration, "timestamp_ms": start, "word_id": word,
            })  # fmt: skip
            start += duration + SACCADE_MS
    return pd.DataFrame(word_rows), pd.DataFrame(fixation_rows)


def _settings_file(
    words: pd.DataFrame, fixations: pd.DataFrame, options: dict[str, Any]
) -> dict[str, Any]:
    """The settings file the app writes for the first reading drawn with
    ``options``: the export bundle's ``plot_config.json``."""
    first = words["participant_id"].eq("P1")
    bundle_options = ExportOptions(
        include_png=False,
        include_svg=False,
        include_plot_config=True,
        include_fixations=False,
        include_measures=False,
    )
    with tempfile.TemporaryDirectory() as tmp:
        path = sps.export_bundle(
            words[first],
            fixations[fixations["participant_id"].eq("P1")],
            Path(tmp) / "bundle.zip",
            options=bundle_options,
            **options,
        )
        with zipfile.ZipFile(path) as bundle:
            (name,) = (n for n in bundle.namelist() if n.endswith("plot_config.json"))
            document = json.loads(bundle.read(name))
    # The release, not the build, so the files change only when a setting does.
    document.pop("exported_at", None)
    document["app"]["version"] = sps.__release__
    return document


def _compare_file(document: dict[str, Any]) -> dict[str, Any]:
    """``document`` as the Compare view of the two readings, Trial 1 over Trial 2."""
    document["mode"] = "comparison"
    document["selection"]["compared"] = [
        {
            "participant_id": "P2",
            "trial_id": "Trial 2",
            "fixation_window": None,
            "source": None,
        }
    ]
    document["figure_text"]["labels"] = list(COMPARE_LABELS)
    # Figure 1 names the two trials in a key beside the panel's label.
    document["settings"]["show_legend"] = False
    return document


def write_sentence() -> None:
    words, fixations = made_up_sentence()
    SENTENCE_DIR.mkdir(parents=True, exist_ok=True)
    words.to_csv(SENTENCE_DIR / "words.csv", index=False, lineterminator="\n")
    fixations.to_csv(SENTENCE_DIR / "fixations.csv", index=False, lineterminator="\n")
    words, fixations = sps.load_scanpath_data(
        SENTENCE_DIR / "words.csv", SENTENCE_DIR / "fixations.csv"
    )
    settings = SENTENCE_DIR / "settings"
    settings.mkdir(exist_ok=True)
    for name, options in PANELS.items():
        document = _settings_file(words, fixations, options)
        if name == "compare":
            document = _compare_file(document)
        (settings / f"{name}.json").write_text(
            json.dumps(document, indent=1, sort_keys=True) + "\n", encoding="utf-8"
        )


def write_texts() -> None:
    TEXTS_DIR.mkdir(parents=True, exist_ok=True)
    for name in ("words", "fixations"):
        table = pd.read_parquet(STUDY_DIR / f"{name}.parquet")
        table = table.loc[table["screen_id"].eq("passage")]
        table = table.assign(
            text_id=table["text_id"].map(TEXT_NAMES),
            text_title=table["text_id"].map(TEXT_NAMES),
            reader_group=table["reader_group"].map(GROUP_NAMES),
        )
        table.to_csv(TEXTS_DIR / f"{name}.csv", index=False, lineterminator="\n")


def check_text_order() -> None:
    """Text 1 to Text 4 run from the highest mean reading time per word down."""
    words, _ = sps.load_scanpath_data(
        STUDY_DIR / "words.parquet", STUDY_DIR / "fixations.parquet", names="canonical"
    )
    words = words.loc[words["screen_id"].eq("passage")]
    overview = aggregation.corpus_overview(words, aggregation.MEASURES["tfd"], "text")
    order = [TEXT_NAMES[t] for t in overview[overview.columns[0]]]
    if order != sorted(order):
        raise SystemExit(
            f"The texts' order changed: {order}. Rename them in TEXT_NAMES."
        )


if __name__ == "__main__":
    check_text_order()
    write_sentence()
    write_texts()
    print(f"Wrote {HERE}")
