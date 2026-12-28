"""Render the OneStop case-study figures for the manuscript, headless via the app pipeline.

Produces (into paper/figures, or $PAPER_FIGURES_DIR):
  fig_scanpath.png   — one clean layered scanpath, fixations numbered + sized/coloured by duration
  fig_comparison.png — two readers of the same paragraph, overlaid on one canvas (blue/red)
  fig_replay.png     — three replay frames (a montage) at increasing reading time

Run from the repo root:  uv run python paper/paper_figs.py
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

import scanpath_studio as sps
from scanpath_studio.api import save_figure
from scanpath_studio.dataio import data as _data
from scanpath_studio.figures import figure_style, plots

if TYPE_CHECKING:
    import pandas as pd

    from scanpath_studio.api import ScanpathData


def _figures_dir() -> Path:
    """Where rendered figures land.

    Defaults to ``paper/figures/`` inside the software repo so an archived
    release is self-contained; set ``PAPER_FIGURES_DIR`` to write straight into
    the manuscript tree (e.g. ``PAPER_FIGURES_DIR=../overleaf/figures``).
    """
    env = os.environ.get("PAPER_FIGURES_DIR")
    out = Path(env) if env else Path(__file__).resolve().parent / "figures"
    out.mkdir(parents=True, exist_ok=True)
    return out


FIGS = _figures_dir()

SCAN_TRIAL = ("l7_183", "l7_183_2_2_4_Ele")
CMP_TEXT = "2_1_1_Ele"  # read by two demo participants


def _trial_fix(fixations: pd.DataFrame, pid: str, tid: str) -> pd.DataFrame:
    return fixations[(fixations.participant_id == pid) & (fixations.trial_id == tid)]


def scanpath_fig(words: pd.DataFrame, fixations: pd.DataFrame) -> None:
    pid, tid = SCAN_TRIAL
    fig = sps.plot_scanpath(
        words,
        fixations,
        pid,
        tid,
        canvas_size=figure_style.DEFAULT_FIGURE_SIZE,
        fit_to_monitor=False,
        show_fixation_index=True,
        show_heatmap=False,
        show_word_boxes=False,  # no AOI grid; keep just text + fixations + saccades
        color_by="duration_ms",
    )
    save_figure(fig, str(FIGS / "fig_scanpath.png"))
    print(f"fig_scanpath: {pid} / {tid} ({len(_trial_fix(fixations, pid, tid))} fix)")


def comparison_fig(words: pd.DataFrame, fixations: pd.DataFrame) -> None:
    combos = sps.list_trials(words, fixations)
    tx = words[["participant_id", "trial_id", "text_id"]].drop_duplicates()
    combos = combos.merge(tx, on=["participant_id", "trial_id"])
    pair = combos[combos.text_id == CMP_TEXT].drop_duplicates("participant_id").head(2)
    (pa, ta), (pb, tb) = (
        (pair.iloc[0].participant_id, pair.iloc[0].trial_id),
        (pair.iloc[1].participant_id, pair.iloc[1].trial_id),
    )
    fig = plots.make_comparison_figure(
        words,
        fixations,
        (pa, ta),
        (pb, tb),
        canvas_width=figure_style.DEFAULT_FIGURE_SIZE[0],
        canvas_height=figure_style.DEFAULT_FIGURE_SIZE[1],
        font_family=figure_style.FONT_FAMILY,
        base_font_size=16,
        show_word_boxes=False,
        show_text=True,
        show_fixation_index=False,
        color_by=None,
        layout="overlay",
        show_legend=True,
        trial_labels=(f"Reader {pa}", f"Reader {pb}"),
    )
    save_figure(fig, str(FIGS / "fig_comparison.png"))
    print(f"fig_comparison: {pa}/{ta} vs {pb}/{tb} on text {CMP_TEXT}")


def replay_fig(words: pd.DataFrame, fixations: pd.DataFrame) -> None:
    """Three frames of the scanpath at increasing reading time, montaged."""
    from PIL import Image, ImageDraw

    pid, tid = SCAN_TRIAL
    tf = _trial_fix(fixations, pid, tid).sort_values("order_in_trial")
    n = len(tf)
    t0 = tf["timestamp_ms"].iloc[0]
    frames = []
    for frac in (0.33, 0.66, 1.0):
        k = max(2, round(n * frac))
        keep = set(tf["order_in_trial"].iloc[:k])
        sub = fixations[
            ~((fixations.participant_id == pid) & (fixations.trial_id == tid))
            | (fixations["order_in_trial"].isin(keep))
        ]
        fig = sps.plot_scanpath(
            words,
            sub,
            pid,
            tid,
            canvas_size=figure_style.DEFAULT_FIGURE_SIZE,
            fit_to_monitor=False,
            show_fixation_index=True,
            show_heatmap=False,
            show_word_boxes=False,
            color_by="duration_ms",
        )
        png = FIGS / f"_replay_{k}.png"
        save_figure(fig, str(png))
        elapsed = (tf["timestamp_ms"].iloc[k - 1] - t0) / 1000.0
        frames.append((png, elapsed))

    imgs = [Image.open(p).convert("RGBA") for p, _ in frames]
    w = max(i.width for i in imgs)
    gap, label_height = 18, 26
    height = sum(im.height + label_height for im in imgs) + gap * (len(imgs) - 1)
    montage = Image.new("RGBA", (w, height), "white")
    draw = ImageDraw.Draw(montage)
    y = 0
    for (p, elapsed), im in zip(frames, imgs):
        draw.text((10, y + 4), f"{elapsed:.1f} s", fill="black")
        montage.paste(im, (0, y + label_height), im)
        y += im.height + gap + label_height
    montage.convert("RGB").save(FIGS / "fig_replay.png")
    for p, _ in frames:
        p.unlink(missing_ok=True)
    print(f"fig_replay: 3 frames of {pid} / {tid}")


def paragraph_demo() -> ScanpathData:
    """The bundled demo's paragraph screens, canonical, as the manuscript shows them.

    The demo keeps every screen of a reading, and a multi-screen reading numbers
    its fixations across all of them. The manuscript's figures and numbers are on
    the paragraphs alone, each counted from its own first fixation, so the other
    screens are left out before the tables are read."""
    tables = (
        frame.loc[frame["part"].eq("Paragraph")].drop(columns=["part", "screen_index"])
        for frame in _data.read_sample_tables()
    )
    return sps.load_scanpath_data(*tables, names="canonical")


def main() -> None:
    words, fixations = paragraph_demo()
    scanpath_fig(words, fixations)
    comparison_fig(words, fixations)
    replay_fig(words, fixations)


if __name__ == "__main__":
    main()
