"""Draw the manuscript's workflow figure: data → Scanpath View → export and reuse.

Produces ``fig_scanpath_studio_workflow.pdf`` (into paper/figures, or
$PAPER_FIGURES_DIR) from the bundled demo: two readers of the title screen of
*On the Trail of the Wolf*. Every value in the figure is read from the demo
tables. Panel A shows the fixation and word rows that the word ID joins, panel B
the recorded fixations at their screen coordinates and the fixated word by
fixation number (the app's ``x_field="order_in_trial"``, ``y_field="word_id"``
chart), and panel C a command that renders the trial.

Run from the repo root:  uv run python paper/paper_fig_workflow.py
"""

from __future__ import annotations

import os
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import FancyArrowPatch, Rectangle

import scanpath_studio as sps
from scanpath_studio.api import ScanpathData

INK = "#1f2d3a"
MUTED = "#5b6770"
RULE = "#b9c2c8"
TEAL = "#0f7466"
ORANGE = "#c2611b"
PURPLE = "#6b4577"
FILL = "#eef4f2"
HIGHLIGHT = "#d9ece8"
CODE_FILL = "#f4f0f5"
# label, participant, trial index of the title screen, colour
READERS = (
    ("Reader 1", "l37_273", 36, ORANGE),
    ("Reader 2", "l7_183", 14, TEAL),
)
FOCUS = 1  # the reader whose scanpath panel B draws and panel A's rows come from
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


# ---------------------------------------------------------------- primitives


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
    fig.text(x + 0.042, y, text, color=color, weight="bold", fontsize=11.5, va="center")


def _rule(fig: Figure, x0: float, x1: float, y: float) -> None:
    fig.add_artist(Line2D([x0, x1], [y, y], color=RULE, lw=0.8))


def _arrow(fig: Figure, start: Point, end: Point, connection: str = "arc3") -> None:
    fig.add_artist(
        FancyArrowPatch(
            start,
            end,
            transform=fig.transFigure,
            arrowstyle="-|>",
            mutation_scale=9,
            lw=1.0,
            color=MUTED,
            connectionstyle=connection,
        )
    )


def _step(fig: Figure, at: Point, number: int, text: str) -> None:
    fig.text(
        *at, f"{number}  {text}", weight="bold", fontsize=9, color=INK, va="center"
    )


def _mini_table(
    fig: Figure,
    at: Point,
    header: tuple[str, ...],
    rows: list[tuple[str, ...]],
    key: int,
) -> list[float]:
    """Draw a small report table; shade column ``key``. Returns each row's y."""
    x, y = at
    col_w, row_h = 0.052, 0.036
    width = col_w * len(header)
    fig.add_artist(
        Rectangle(
            (x + key * col_w, y - row_h * (len(rows) + 0.5)),
            col_w,
            row_h * (len(rows) + 1),
            transform=fig.transFigure,
            fc=HIGHLIGHT,
            ec="none",
        )
    )
    for c, name in enumerate(header):
        fig.text(
            x + (c + 0.5) * col_w,
            y,
            name,
            fontsize=7.3,
            color=MUTED,
            ha="center",
            va="center",
        )
    _rule(fig, x, x + width, y - row_h / 2)
    ys = []
    for r, row in enumerate(rows):
        ry = y - (r + 1) * row_h
        ys.append(ry)
        for c, value in enumerate(row):
            fig.text(
                x + (c + 0.5) * col_w,
                ry,
                value,
                fontsize=7.8,
                color=INK,
                ha="center",
                va="center",
                family="serif" if c == key + 1 and header[c] == "word" else None,
            )
    _rule(fig, x, x + width, y - row_h * (len(rows) + 0.5))
    return ys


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


# ---------------------------------------------------------------- panel A


def _data_panel(fig: Figure, data: ScanpathData, top: float) -> float:
    """Draw panel A and return the y of its lowest element."""
    _panel_title(fig, (0.01, top), "A", "Data Management", INK)
    _rule(fig, 0.01, 0.99, top - 0.035)
    y = top - 0.085
    words, fix = _title_screen(data, *READERS[FOCUS][1:3])
    shown = fix.head(2)

    _step(fig, (0.01, y), 1, "Load fixation and word reports")
    fix_rows = [
        (
            f"{r.CURRENT_FIX_INDEX:.0f}",
            f"{r.CURRENT_FIX_X:.0f}",
            f"{r.CURRENT_FIX_Y:.0f}",
            f"{r.CURRENT_FIX_DURATION:.0f}",
            f"{r.CURRENT_FIX_INTEREST_AREA_ID:.0f}",
        )
        for r in shown.itertuples()
    ]
    t_top = y - 0.09
    fig.text(0.01, t_top + 0.04, "Fixations", fontsize=7.8, color=INK, style="italic")
    fix_ys = _mini_table(
        fig, (0.01, t_top), ("fix", "x", "y", "ms", "word"), fix_rows, key=4
    )
    ids = shown.CURRENT_FIX_INTEREST_AREA_ID.astype(int).tolist()
    word_rows = []
    for wid in sorted(set(ids)):
        w = words[words.IA_ID == wid].iloc[0]
        word_rows.append(
            (
                str(wid),
                str(w.IA_LABEL),
                f"{w.IA_LEFT:.0f}",
                f"{w.IA_LEFT + w.width:.0f}",
            )
        )
    wx = 0.33
    fig.text(wx, t_top + 0.04, "Words", fontsize=7.8, color=INK, style="italic")
    word_ys = _mini_table(
        fig, (wx, t_top), ("ID", "word", "left", "right"), word_rows, key=0
    )

    # Join lines: each fixation row's word ID to the word row it names.
    order = sorted(set(ids))
    for fy, wid in zip(fix_ys, ids, strict=True):
        _arrow(
            fig, (0.01 + 5 * 0.052 + 0.003, fy), (wx - 0.003, word_ys[order.index(wid)])
        )
    fig.text(
        0.01,
        t_top - 0.125,
        "2  Map the columns; join each fixation to its word by ID",
        weight="bold",
        fontsize=9,
        color=INK,
        va="center",
    )

    sx = 0.70
    _step(fig, (sx, y), 3, "Select readings")
    fig.text(
        sx + 0.16, y - 0.05, "Title", fontsize=8, color=MUTED, va="center", ha="center"
    )
    fig.text(
        sx + 0.245,
        y - 0.05,
        "Passage",
        fontsize=8,
        color=MUTED,
        va="center",
        ha="center",
    )
    fig.add_artist(
        Rectangle(
            (sx + 0.137, y - 0.175),
            0.046,
            0.105,
            transform=fig.transFigure,
            fc=FILL,
            ec="none",
        )
    )
    for k, (label, *_rest) in enumerate(READERS):
        row = y - 0.095 - k * 0.05
        fig.text(sx, row, label, fontsize=8.5, color=INK, va="center")
        _radio(fig, (sx + 0.16, row), checked=True)
        _radio(fig, (sx + 0.245, row), checked=False)
    _arrow(fig, (0.555, t_top - 0.03), (sx - 0.02, t_top - 0.03))
    return t_top - 0.15


# ---------------------------------------------------------------- panel B


def _draw_title(ax: Axes, words: pd.DataFrame) -> None:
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
            row.IA_TOP + row.height * 0.22,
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


def _scanpath_axes(
    fig: Figure, rect: tuple[float, float, float, float], data: ScanpathData
) -> None:
    label, pid, trial, color = READERS[FOCUS]
    words, fix = _title_screen(data, pid, trial)
    ax = fig.add_axes(rect)
    ax.plot(fix.CURRENT_FIX_X, fix.CURRENT_FIX_Y, "-", color=color, lw=0.9, zorder=2)
    ax.scatter(
        fix.CURRENT_FIX_X,
        fix.CURRENT_FIX_Y,
        s=fix.CURRENT_FIX_DURATION / 6,
        color=color,
        alpha=0.85,
        edgecolor="white",
        linewidth=0.5,
        zorder=3,
    )
    # Fixations close on screen get their numbers on opposite sides.
    below = set()
    xs = fix.CURRENT_FIX_X.to_numpy()
    for i in range(len(xs)):
        if any(abs(xs[i] - xs[j]) < 30 and j not in below for j in range(i)):
            below.add(i)
    for i, r in enumerate(fix.itertuples()):
        dy = 13 if i in below else -12
        ax.text(
            r.CURRENT_FIX_X,
            r.CURRENT_FIX_Y + dy,
            f"{r.CURRENT_FIX_INDEX:.0f}",
            ha="center",
            va="center",
            fontsize=7,
            color=color,
            weight="bold",
            zorder=4,
        )
    _draw_title(ax, words)
    ax.set_title(
        f"Scanpath: {label}, numbered fixations sized by duration",
        fontsize=8,
        color=INK,
        loc="left",
        pad=3,
    )


def _order_axes(
    fig: Figure, rect: tuple[float, float, float, float], data: ScanpathData
) -> None:
    ax = fig.add_axes(rect)
    words = pd.DataFrame()
    for label, pid, trial, color in READERS:
        words, fix = _title_screen(data, pid, trial)
        ax.plot(
            fix.CURRENT_FIX_INDEX,
            fix.CURRENT_FIX_INTEREST_AREA_ID,
            "-o",
            color=color,
            lw=1.0,
            ms=3.5,
            label=label,
        )
    ax.set_yticks(
        words.IA_ID,
        [f"{i} {w}" for i, w in zip(words.IA_ID, words.IA_LABEL, strict=True)],
        family="serif",
        fontsize=7.5,
    )
    ax.set_xticks(range(2, 9))
    ax.tick_params(axis="x", labelsize=7, length=2, colors=MUTED)
    ax.tick_params(axis="y", length=0, colors=INK)
    ax.set_xlabel("Fixation number", fontsize=7.5, color=MUTED, labelpad=1)
    ax.grid(axis="y", color=RULE, lw=0.5, alpha=0.6)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(RULE)
    ax.set_title(
        "Fixated word by fixation number: both readers",
        fontsize=8,
        color=INK,
        loc="left",
        pad=3,
    )
    ax.legend(
        loc="lower right",
        frameon=False,
        fontsize=7,
        handlelength=1.5,
        borderaxespad=0.1,
    )


def _scanpath_panel(fig: Figure, data: ScanpathData, top: float) -> None:
    x0, x1 = 0.01, 0.56
    _panel_title(fig, (x0, top), "B", "Scanpath View", TEAL)
    _rule(fig, x0, x1, top - 0.035)
    _scanpath_axes(fig, (x0, top - 0.27, x1 - x0, 0.2), data)
    _order_axes(fig, (x0 + 0.075, 0.075, x1 - x0 - 0.08, top - 0.38), data)


# ---------------------------------------------------------------- panel C


def _export_panel(fig: Figure, data: ScanpathData, top: float) -> None:
    x0, x1 = 0.62, 0.99
    _panel_title(fig, (x0, top), "C", "Export and Reuse", PURPLE)
    _rule(fig, x0, x1, top - 0.035)
    rows = (
        ("Figure", "PNG, SVG, PDF, HTML"),
        ("Replay", "GIF, MP4"),
        ("Bundle", "figures, settings, data"),
        ("Link", "reopens the same view"),
        ("Settings", "a file that restores it"),
    )
    y = top - 0.08
    for name, detail in rows:
        fig.text(x0, y, name, fontsize=8.5, weight="bold", color=INK, va="center")
        fig.text(x0 + 0.1, y, detail, fontsize=8.5, color=MUTED, va="center")
        y -= 0.045
    fig.text(
        x0,
        y - 0.01,
        "Redraw it from the command line",
        fontsize=8.5,
        weight="bold",
        color=INK,
        va="center",
    )
    _label, pid, trial, _color = READERS[FOCUS]
    trial_id = _title_screen(data, pid, trial)[1].unique_trial_id.iloc[0]
    command = f"scanpath-studio render --sample \\\n  -p {pid} \\\n  -t {trial_id} \\\n  -o title.pdf"
    code_box = {"boxstyle": "square,pad=0.5", "fc": CODE_FILL, "ec": RULE, "lw": 0.7}
    fig.text(
        x0 + 0.008,
        y - 0.05,
        command,
        fontsize=7,
        family="monospace",
        color=INK,
        va="top",
        linespacing=1.35,
        bbox=code_box,
    )
    fig.text(
        x0,
        y - 0.215,
        "or in Python with sps.plot_scanpath()",
        fontsize=7.5,
        family="monospace",
        color=MUTED,
        va="center",
    )


def workflow_fig(data: ScanpathData, out: Path) -> None:
    plt.rcParams["font.family"] = "DejaVu Sans"
    fig = plt.figure(figsize=(6.27, 5.2))
    bottom_a = _data_panel(fig, data, top=0.965)
    top_bc = bottom_a - 0.07
    _arrow(
        fig,
        (0.86, bottom_a + 0.03),
        (0.3, top_bc + 0.035),
        connection="angle,angleA=-90,angleB=0",
    )
    _scanpath_panel(fig, data, top_bc)
    _arrow(fig, (0.565, top_bc - 0.16), (0.61, top_bc - 0.16))
    _export_panel(fig, data, top_bc)
    fig.savefig(out, metadata={"CreationDate": None})
    plt.close(fig)


def main() -> None:
    out = _figures_dir() / "fig_scanpath_studio_workflow.pdf"
    workflow_fig(sps.load_sample_data(), out)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
