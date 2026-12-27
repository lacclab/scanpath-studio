"""Descriptive statistics + measure validation for the manuscript (Section: Case studies).

Computes, over the bundled two-participant OneStop demo subset that ships with
scanpath-studio:

1. Dataset counts (participants, texts, trials, word tokens, fixations).
2. Descriptive reading statistics (skipping rate, regression rates, FFD, FPRT).
   The reported regression rates are the tool's canonical `regression_in_flag` /
   `regression_out_flag` over the words fixated in first pass; the raw EyeLink
   columns are also summarized as a cross-check (they carry '.' sentinels, which
   the loader reads as "not applicable").
3. Spearman correlations between word-level linguistic features (GPT-2
   surprisal, wordfreq frequency, length) and first-pass measures, over
   fixated words.
4. Measure validation: canonical measures recomputed by scanpath-studio from
   raw fixation coordinates alone (pre-computed IA columns dropped from the
   words table and the fixation report's own word ids reassigned, so the tool's
   geometric fixation->word assignment is exercised end to end) vs. the
   EyeLink Data Viewer interest-area values shipped with the corpus.

   Both pipelines read the same rectangles. Interest areas are defined by the
   *experiment*, not by the tracker, and this corpus defines them so that the
   rectangles tile the line: each box is one character cell wider than its
   word and starts at the word's first glyph, so it carries the following
   inter-word space as trailing padding. (Verified against the corpus's own
   stimulus images: per line, the ink starts within 3 px of the first box's
   left edge and stops ~1 cell short of the last box's right edge.) Scanpath
   Studio uses those boxes exactly as given (`measures.word_box_bounds`), so
   the comparison isolates the measure definitions from any boundary choice.

Run from the repo root so the package + its environment resolve:

    SCANPATH_EXPERIMENTAL=1 uv run python paper/paper_stats.py
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

import scanpath_studio as sps
from scanpath_studio.analysis import measures as _measures
from scanpath_studio.dataio import data as _data

# Word-level columns that arrive pre-computed from the EyeLink IA report; these
# are dropped before recomputation so compute_word_metrics derives everything
# from raw fixations (pre-computed values otherwise take precedence).
PRECOMPUTED = [
    "first_fixation_duration_ms",
    "first_pass_gaze_duration_ms",
    "regression_path_duration_ms",
    "total_fixation_duration_ms",
    "higher_pass_fixation_duration_ms",
    "last_run_dwell_time_ms",
    "n_fixations",
    "first_pass_skip_flag",
    "regression_in_flag",
    "regression_out_flag",
    "regression_in_count",
    "regression_out_count",
    "trial_dwell_time_ms",
    "trial_fixation_count",
    "trial_ia_count",
]

KEY = ["participant_id", "trial_id", "word_id"]

DURATION_MEASURES = [
    ("first_fixation_duration_ms", "FFD"),
    ("first_pass_gaze_duration_ms", "FPRT"),
    ("regression_path_duration_ms", "RPD"),
    ("total_fixation_duration_ms", "TFD"),
    ("n_fixations", "fixation count"),
]


def eyelink_flag(raw: pd.DataFrame, col: str) -> pd.Series:
    """Parse an EyeLink 0/1 flag column that may carry '.' string sentinels."""
    return pd.to_numeric(raw[col], errors="coerce")


def validate(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    eyelink: pd.DataFrame,
    raw: pd.DataFrame,
    label: str,
) -> dict[str, object]:
    """Recompute every measure from geometry alone, score it against EyeLink,
    print the scores, and return them: each duration measure's and each
    flag's ``(share that agree exactly, n)``, plus the ``KEY`` of every word
    whose regression-in or regression-out flag disagrees."""
    stripped = words.drop(columns=[c for c in PRECOMPUTED if c in words.columns])
    fx_geo = _measures.assign_fixations_to_words(fixations, stripped, overwrite=True)
    computed = sps.compute_word_metrics(stripped, fx_geo)
    both = computed.merge(
        eyelink, on=KEY, suffixes=("_sps", "_el"), validate="one_to_one"
    )
    assert len(both) == len(words), "merge must stay one-to-one"

    # EyeLink regression flags re-parsed from raw ('.' sentinels).
    raw_flags = raw[["participant_id", "unique_trial_id", "IA_ID"]].copy()
    raw_flags.columns = KEY
    raw_flags["reg_in_el"] = eyelink_flag(raw, "IA_REGRESSION_IN").fillna(0)
    raw_flags["reg_out_el"] = eyelink_flag(raw, "IA_REGRESSION_OUT").fillna(0)
    raw_flags["word_id"] = raw_flags["word_id"].astype(both["word_id"].dtype)
    both = both.merge(raw_flags, on=KEY, validate="one_to_one")

    read = both[
        (both["first_pass_skip_flag_sps"].astype(float) == 0)
        & (both["first_pass_skip_flag_el"].astype(float) == 0)
    ]
    if read.empty:
        raise ValueError(
            "No word was fixated under both assignments. Check the geometry and trial IDs."
        )
    print(f"\n-- {label} --")
    scores: dict[str, object] = {}
    for meas, name in DURATION_MEASURES:
        sub = read[[f"{meas}_sps", f"{meas}_el"]].dropna().astype(float)
        a, b = sub[f"{meas}_sps"], sub[f"{meas}_el"]
        r = np.corrcoef(a, b)[0, 1]
        exact = (a == b).mean()
        mad = (a - b).abs().median()
        print(
            f"{name:15s} r={r:.4f}  exact match={exact:.4f}  "
            f"median |diff|={mad:.1f}  n={len(sub)}"
        )
        scores[name] = (float(exact), len(sub))
    skip_sps = both["first_pass_skip_flag_sps"].astype(float)
    skip_el = both["first_pass_skip_flag_el"].astype(float)
    scores["skip"] = (float((skip_sps == skip_el).mean()), len(both))
    print(f"{'skip':15s} agreement={(skip_sps == skip_el).mean():.4f}  n={len(both)}")
    print(
        f"{'':15s} confusion: both read={int(((skip_sps == 0) & (skip_el == 0)).sum())}, "
        f"tool reads / EyeLink skips={int(((skip_sps == 0) & (skip_el == 1)).sum())}, "
        f"tool skips / EyeLink reads={int(((skip_sps == 1) & (skip_el == 0)).sum())}, "
        f"both skip={int(((skip_sps == 1) & (skip_el == 1)).sum())}"
    )
    for sps_col, el_col, name in [
        ("regression_in_flag_sps", "reg_in_el", "regression in"),
        ("regression_out_flag_sps", "reg_out_el", "regression out"),
    ]:
        agree = (both[sps_col].astype(float) == both[el_col].astype(float)).mean()
        print(f"{name:15s} agreement={agree:.4f}  n={len(both)}")
        scores[name] = (float(agree), len(both))
        differ = both[sps_col].astype(float) != both[el_col]
        scores[f"{name} differs"] = sorted(
            tuple(row) for row in both.loc[differ, KEY].itertuples(index=False)
        )
    print(f"{'':15s} (durations compared over n={len(read)} words fixated per both)")
    return scores


def paragraph_demo() -> sps.ScanpathData:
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


def eyelink_reference() -> tuple[
    pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame
]:
    """The demo's paragraph screens and EyeLink's own values for them: the
    words and fixations as loaded, the word measures as the IA report gives
    them (its values win over recomputed ones), and the report's raw rows."""
    words, fixations = paragraph_demo()
    eyelink = sps.compute_word_metrics(words, fixations)  # IA values win
    raw = pd.read_csv(
        Path(_data.__file__).parents[1] / "sample_data" / "ia.csv", low_memory=False
    )
    return words, fixations, eyelink, raw.loc[raw["part"].eq("Paragraph")]


def main() -> None:
    words, fixations, eyelink, raw = eyelink_reference()

    print("== Dataset counts ==")
    print(f"participants: {words['participant_id'].nunique()}")
    print(f"texts:        {words['text_id'].nunique()}")
    print(f"trials:       {words.groupby(['participant_id', 'trial_id']).ngroups}")
    print(f"word tokens:  {len(words)}")
    print(f"fixations:    {len(fixations)}")

    print("\n== Descriptives ==")
    skip = eyelink["first_pass_skip_flag"].astype(float)
    fixated = eyelink[skip == 0]
    ffd = fixated["first_fixation_duration_ms"].astype(float)
    fprt = fixated["first_pass_gaze_duration_ms"].astype(float)
    print(f"skipping rate:        {skip.mean():.3f}  (n={len(eyelink)} words)")
    print(
        f"FFD  mean (SD) ms:    {ffd.mean():.1f} ({ffd.std():.1f})  n={ffd.notna().sum()}"
    )
    print(f"FPRT mean (SD) ms:    {fprt.mean():.1f} ({fprt.std():.1f})")
    # The rates the manuscript reports: over the words fixated in first pass.
    for col, name in [
        ("regression_in_flag", "regression-in rate"),
        ("regression_out_flag", "regression-out rate"),
    ]:
        among = fixated[col].astype(float)
        allw = eyelink[col].astype(float)
        print(
            f"{name:21s} {among.mean():.3f} among fixated (n={among.notna().sum()})"
            f"  [{allw.mean():.3f} over all words]"
        )
    # Cross-check straight off the raw EyeLink columns, whose '.' sentinels mark
    # rows the tracker left undefined (all of which are skipped words).
    reg_in = eyelink_flag(raw, "IA_REGRESSION_IN")
    dot = raw["IA_REGRESSION_IN"].astype(str) == "."
    print(
        f"raw IA_REGRESSION_IN: {reg_in.mean():.3f} over defined n={reg_in.notna().sum()}"
        f"; '.'-sentinel rows also skipped: {(raw.loc[dot, 'IA_SKIP'] == 1).mean():.3f}"
    )

    print("\n== Feature correlations (Spearman, fixated words) ==")
    for feat in ("gpt2_surprisal", "wordfreq_frequency", "word_length"):
        for meas in ("first_fixation_duration_ms", "first_pass_gaze_duration_ms"):
            sub = fixated[[feat, meas]].dropna().astype(float)
            rho, p = stats.spearmanr(sub[feat], sub[meas])
            print(f"{feat:20s} vs {meas:28s} rho={rho:+.3f}  p={p:.2g}  n={len(sub)}")

    print("\n== Measure validation: recomputed-from-raw vs EyeLink IA ==")
    # Both read the corpus' own IA rectangles (see the module docstring).
    space = _measures.word_box_space_px(words)
    print(f"inter-word padding baked into the IA boxes: {space:.1f} px")
    validate(words, fixations, eyelink, raw, "the experiment's own IA rectangles")


if __name__ == "__main__":
    main()
