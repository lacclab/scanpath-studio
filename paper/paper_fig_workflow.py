"""Draw the manuscript's workflow figure: data → Scanpath View → export and reuse.

Produces ``fig_scanpath_studio_workflow.pdf`` (into paper/figures, or
$PAPER_FIGURES_DIR). The Scanpath View panel overlays the recorded fixations of
two demo readers on the title screen of *On the Trail of the Wolf*, at their
recorded screen coordinates.

Run from the repo root:  uv run python paper/paper_fig_workflow.py
"""

from __future__ import annotations

import os
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import FancyArrowPatch, Rectangle

import scanpath_studio as sps
from scanpath_studio.api import ScanpathData

INK = "#1f2d3a"
MUTED = "#5b6770"
RULE = "#b9c2c8"
TEAL = "#0f7466"
PURPLE = "#6b4577"
FILL = "#eef4f2"
CODE_FILL = "#f4f0f5"
READERS = (
    # label, participant, trial index of the title screen, colour
    ("Reader 1", "l37_273", 36, "#c2611b"),
    ("Reader 2", "l7_183", 14, TEAL),
)
Point = tuple[float, float]


def _figures_dir() -> Path:
    env = os.environ.get("PAPER_FIGURES_DIR")
    out = Path(env) if env else Path(__file__).resolve().parent / "figures"
    out.mkdir(parents=True, exist_ok=True)
    return out


def _title_screen(
    data: ScanpathData, pid: str, trial: int
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """One reader's title words and the fixations that landed on them."""
    fix = data.fixations[
        (data.fixations.participant_id == pid) & (data.fixations.TRIAL_INDEX == trial)
    ]
    fix = fix[fix.screen_index == fix.screen_index.iloc[0]]
    words = data.words[
        (data.words.participant_id == pid)
        & (data.words.unique_trial_id == fix.unique_trial_id.iloc[0])
        & (data.words.screen_index == fix.screen_index.iloc[0])
    ].sort_values("IA_ID")
    # The first fixation is on the fixation-check point, off the title.
    on_text = fix.CURRENT_FIX_INTEREST_AREA_ID.notna() & (fix.CURRENT_FIX_INDEX > 1)
    return words, fix[on_text].sort_values("CURRENT_FIX_INDEX")


def _panel_title(fig: Figure, at: Point, letter: str, text: str, color: str) -> None:
    x, y = at
    badge = {"boxstyle": "square,pad=0.15", "fc": color, "ec": "none"}
    fig.text(
        x,
        y,
        f" {letter} ",
        color="white",
        weight="bold",
        fontsize=10,
        va="center",
        bbox=badge,
    )
    fig.text(x + 0.045, y, text, color=color, weight="bold", fontsize=12, va="center")


def _rule(fig: Figure, x0: float, x1: float, y: float) -> None:
    fig.add_artist(Line2D([x0, x1], [y, y], color=RULE, lw=0.8))


def _arrow(fig: Figure, start: Point, end: Point, connection: str = "arc3") -> None:
    fig.add_artist(
        FancyArrowPatch(
            start,
            end,
            transform=fig.transFigure,
            arrowstyle="-|>",
            mutation_scale=8,
            lw=0.9,
            color=MUTED,
            connectionstyle=connection,
        )
    )


def _table_icon(fig: Figure, at: Point) -> None:
    x, y = at
    w = h = 0.026
    common = {"transform": fig.transFigure, "ec": MUTED, "lw": 0.7}
    fig.add_artist(Rectangle((x, y - h / 2), w, h, fc="white", **common))
    fig.add_artist(Rectangle((x, y + h / 6), w, h / 3, fc=MUTED, **common))
    row = y - h / 6
    fig.add_artist(Line2D([x, x + w], [row, row], color=MUTED, lw=0.5))


def _box(fig: Figure, corner: Point, size: Point, text: str) -> None:
    (x, y), (w, h) = corner, size
    fig.add_artist(
        Rectangle((x, y), w, h, transform=fig.transFigure, fc=FILL, ec=RULE, lw=0.8)
    )
    fig.text(
        x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=9, color=INK
    )


def _radio(fig: Figure, at: Point, *, checked: bool) -> None:
    style = (
        {"boxstyle": "circle,pad=0.2", "fc": TEAL, "ec": "none"}
        if checked
        else {"boxstyle": "circle,pad=0.2", "fc": "white", "ec": RULE}
    )
    mark = "✓" if checked else " "
    fig.text(
        *at,
        mark,
        ha="center",
        va="center",
        fontsize=7,
        color="white",
        weight="bold",
        bbox=style,
    )


def _heading(fig: Figure, at: Point, text: str) -> None:
    fig.text(*at, text, weight="bold", fontsize=9.5, color=INK, va="center")


def _data_panel(fig: Figure, top: float) -> float:
    """Draw panel A and return the y of its lowest element."""
    _panel_title(fig, (0.01, top), "A", "Data Management", INK)
    _rule(fig, 0.01, 0.99, top - 0.04)
    y = top - 0.1
    _heading(fig, (0.01, y), "Load tables")
    for k, name in enumerate(("Words", "Fixations", "Raw gaze")):
        row = y - 0.065 - k * 0.055
        _table_icon(fig, (0.015, row))
        fig.text(0.055, row, name, fontsize=9, color=INK, va="center")

    _heading(fig, (0.33, y), "Map and match fields")
    fig.text(0.33, y - 0.055, "Fixation", fontsize=8.5, color=MUTED, va="center")
    fig.text(0.47, y - 0.055, "Word", fontsize=8.5, color=MUTED, va="center")
    mid = y - 0.12
    _box(fig, (0.33, mid - 0.032), (0.09, 0.064), "ID 2")
    _box(fig, (0.47, mid - 0.032), (0.10, 0.064), "2  the")
    _arrow(fig, (0.225, mid), (0.31, mid))
    _arrow(fig, (0.42, mid), (0.467, mid))
    _arrow(fig, (0.585, mid), (0.665, mid))

    _heading(fig, (0.69, y), "Select readings")
    fig.text(
        0.845, y - 0.055, "Title", fontsize=8.5, color=MUTED, va="center", ha="center"
    )
    fig.text(
        0.94, y - 0.055, "Passage", fontsize=8.5, color=MUTED, va="center", ha="center"
    )
    fig.add_artist(
        Rectangle(
            (0.82, y - 0.19), 0.05, 0.115, transform=fig.transFigure, fc=FILL, ec="none"
        )
    )
    for k, (label, *_rest) in enumerate(READERS):
        row = y - 0.105 - k * 0.055
        fig.text(0.69, row, label, fontsize=8.5, color=INK, va="center")
        _radio(fig, (0.845, row), checked=True)
        _radio(fig, (0.94, row), checked=False)
    return y - 0.19


def _draw_title(ax: plt.Axes, words: pd.DataFrame) -> None:
    for row in words.itertuples():
        ax.add_patch(
            Rectangle(
                (row.IA_LEFT, row.IA_TOP),
                row.width,
                row.height,
                fc=FILL,
                ec=RULE,
                lw=0.7,
                zorder=0,
            )
        )
        ax.text(
            row.IA_LEFT + row.width / 2,
            row.IA_TOP + row.height * 0.24,
            row.IA_LABEL,
            ha="center",
            va="center",
            fontsize=9,
            family="serif",
            color=INK,
            zorder=0.5,
        )
    ax.set_xlim(words.IA_LEFT.min() - 4, (words.IA_LEFT + words.width).max() + 4)
    ax.set_ylim((words.IA_TOP + words.height).max() + 2, words.IA_TOP.min() - 2)
    ax.set_aspect("equal")
    ax.axis("off")


def _scanpath_panel(fig: Figure, data: ScanpathData, top: float) -> None:
    x0, x1 = 0.01, 0.55
    _panel_title(fig, (x0, top), "B", "Scanpath View", TEAL)
    _rule(fig, x0, x1, top - 0.04)
    tabs = (
        ("Scanpath", 0.0),
        ("Heatmap", 0.115),
        ("Position over time", 0.225),
        ("Replay", 0.43),
    )
    for k, (tab, offset) in enumerate(tabs):
        current = k == 0
        fig.text(
            x0 + offset,
            top - 0.085,
            tab,
            fontsize=8,
            va="center",
            color=TEAL if current else MUTED,
            weight="bold" if current else "normal",
        )
    fig.add_artist(Line2D([x0, x0 + 0.085], [top - 0.108] * 2, color=TEAL, lw=1.2))

    ax = fig.add_axes((x0, top - 0.4, x1 - x0, 0.27))
    words = pd.DataFrame()
    for label, pid, trial, color in READERS:
        words, fix = _title_screen(data, pid, trial)
        ax.plot(
            fix.CURRENT_FIX_X,
            fix.CURRENT_FIX_Y,
            "-o",
            color=color,
            lw=1.0,
            ms=4.5,
            mec="white",
            mew=0.6,
            label=label,
        )
    _draw_title(ax, words)
    ax.legend(
        loc="upper center",
        bbox_to_anchor=(0.5, 0.02),
        ncol=2,
        frameon=False,
        fontsize=8,
        handlelength=1.8,
        columnspacing=1.5,
    )
    _rule(fig, x0, x1, 0.085)
    fig.text(
        x0,
        0.045,
        "Compare  /  Replay together  /  Style every layer",
        fontsize=8.5,
        color=TEAL,
    )


def _export_panel(fig: Figure, top: float) -> None:
    x0, x1 = 0.6, 0.99
    _panel_title(fig, (x0, top), "C", "Export and Reuse", PURPLE)
    _rule(fig, x0, x1, top - 0.04)
    rows = (
        ("Figure", "PNG · SVG · PDF · HTML"),
        ("Replay", "GIF · MP4"),
        ("Bundle", "figures, settings, data"),
        ("Link", "reopens the same view"),
    )
    y = top - 0.09
    for name, detail in rows:
        fig.text(x0, y, name, fontsize=9, weight="bold", color=INK, va="center")
        fig.text(x0 + 0.095, y, detail, fontsize=8.5, color=MUTED, va="center")
        y -= 0.052
    fig.text(x0, y, "Code", fontsize=9, weight="bold", color=INK, va="center")
    code_box = {"boxstyle": "square,pad=0.45", "fc": CODE_FILL, "ec": RULE, "lw": 0.7}
    fig.text(
        x0 + 0.1,
        y,
        "scanpath-studio render\n  --settings view.json",
        fontsize=7.3,
        family="monospace",
        color=INK,
        va="top",
        bbox=code_box,
    )
    _rule(fig, x0, x1, 0.085)
    fig.text(x0, 0.045, "GUI  /  Python API  /  CLI", fontsize=8.5, color=PURPLE)


def workflow_fig(data: ScanpathData, out: Path) -> None:
    plt.rcParams["font.family"] = "DejaVu Sans"
    fig = plt.figure(figsize=(6.27, 4.1))
    bottom_a = _data_panel(fig, top=0.955)
    top_bc = bottom_a - 0.1
    _arrow(
        fig,
        (0.845, bottom_a),
        (0.2, top_bc + 0.04),
        connection="angle,angleA=-90,angleB=0",
    )
    _scanpath_panel(fig, data, top_bc)
    _arrow(fig, (0.545, top_bc - 0.2), (0.59, top_bc - 0.2))
    _export_panel(fig, top_bc)
    fig.savefig(out, metadata={"CreationDate": None})
    plt.close(fig)


def main() -> None:
    out = _figures_dir() / "fig_scanpath_studio_workflow.pdf"
    workflow_fig(sps.load_sample_data(), out)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
