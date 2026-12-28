"""Time ordinary actions in one Scanpath Studio session, and what they cost.

Run in a fresh process:

    python benchmarks/interaction_benchmark.py --json interactions.json
    python benchmarks/interaction_benchmark.py --scale 300 --gaze-scale 10

The default run uses the bundled demo. ``--scale`` copies the demo's words and
fixations that many times, and ``--gaze-scale`` its raw gaze, renaming each
copy's participants and trials. The scaled tables receive the same stable
identities as an added dataset. Import and normalization precede the timer.

Each interaction records the elapsed time of Streamlit's Python rerun (a
browser's layout and paint are outside it), the stage counts (real work inside
the app), and the frames hashed in full to key a cache
(``data._compute_frame_fingerprint``) — a large frame there on every rerun is a
frame the app should have named instead. ``new_sessions`` records the resident
memory each further session adds to the process, which a shared server such as
the hosted demo pays for every visitor.
"""

from __future__ import annotations

import argparse
import gc
import json
import os
import time
import traceback
from collections import Counter
from contextlib import ExitStack
from functools import wraps
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, ParamSpec, TypeVar
from unittest.mock import patch

import pandas as pd
import psutil

if TYPE_CHECKING:
    from collections.abc import Callable

    from streamlit.testing.v1 import AppTest

    from scanpath_studio.dataio.data import Hashed

_P = ParamSpec("_P")
_R = TypeVar("_R")

INTERACTIONS = (
    "open_first_trial",
    "switch_trial",
    "change_marker_color",
    "filter_participants",
)
SCALED_DATASET = "Scaled demo"
#: A frame at least this long that is hashed gets its call site recorded.
HASH_SITE_MIN_ROWS = 1000


def scaled_corpus(copies: int, gaze_copies: int) -> dict[str, pd.DataFrame]:
    """The bundled demo copied ``copies`` times (raw gaze ``gaze_copies``),
    each copy under its own participant and trial ids, normalized."""
    from scanpath_studio import api
    from scanpath_studio.dataio import data

    words, fixations = data.read_sample_tables()
    samples = data.read_sample_raw_gaze()

    def copied(frame: pd.DataFrame, count: int) -> pd.DataFrame:
        parts = []
        for index in range(count):
            part = frame.drop(columns=["image_path"], errors="ignore").copy()
            for column in ("participant_id", "unique_trial_id"):
                part[column] = part[column].astype(str) + f"_{index}"
            parts.append(part)
        return pd.concat(parts, ignore_index=True)

    words, fixations = api.load_scanpath_data(
        copied(words, copies), copied(fixations, copies), names="canonical"
    )
    gaze = (
        api.load_raw_gaze(copied(samples, gaze_copies), names="canonical")
        if gaze_copies
        else pd.DataFrame()
    )
    # Like Add dataset, keep these normalized tables unchanged across reruns.
    # Register only our own fixtures. A caller's frames may still change.
    data.assign_new((words, fixations, gaze), "added")
    return {"words": words, "fixations": fixations, "raw_gaze": gaze}


def _rss_mb() -> float:
    gc.collect()
    return psutil.Process().memory_info().rss / 1e6


def _counted(
    counts: Counter[str], name: str, original: Callable[_P, _R]
) -> Callable[_P, _R]:
    """`original`, counting each call under `name` in `counts`."""

    @wraps(original)
    def wrapped(*args: _P.args, **kwargs: _P.kwargs) -> _R:
        counts[name] += 1
        return original(*args, **kwargs)

    return wrapped


def _timed_hash(
    full_hash: Callable[[pd.DataFrame], Hashed],
    hashed: list[tuple[int, float, str]],
) -> Callable[[pd.DataFrame], Hashed]:
    """`full_hash`, adding each frame's rows, seconds and (for a large frame)
    call site to `hashed`."""

    @wraps(full_hash)
    def timed_hash(frame: pd.DataFrame) -> Hashed:
        start = time.perf_counter()
        value = full_hash(frame)
        elapsed = time.perf_counter() - start
        site = ""
        if len(frame) >= HASH_SITE_MIN_ROWS:
            site = " <- ".join(
                f"{Path(f.filename).name}:{f.lineno}:{f.name}"
                for f in reversed(traceback.extract_stack(limit=8)[:-1])
                if "scanpath_studio" in f.filename and "data.py" not in f.filename
            )
        hashed.append((len(frame), elapsed, site))
        return value

    return timed_hash


def _readers(dataset: dict[str, pd.DataFrame] | None) -> list[str]:
    """The participants of `dataset` (the bundled demo's when None), sorted."""
    from scanpath_studio.dataio import data

    if dataset is None:
        readers = data.read_sample_tables()[1]["participant_id"]
    else:
        readers = dataset["fixations"]["participant_id"]
    return sorted(readers.dropna().astype(str).unique())


def _open_session(dataset: dict[str, pd.DataFrame] | None) -> AppTest:
    """A new app session in Full mode, on `dataset` when one is given."""
    from streamlit.testing.v1 import AppTest

    study = AppTest.from_file(
        str(Path(__file__).resolve().parents[1] / "streamlit_app.py"),
        default_timeout=900,
    )
    study.query_params["ui"] = "full"
    if dataset is not None:
        study.query_params["dataset"] = SCALED_DATASET
        study.session_state["_datasets"] = {SCALED_DATASET: dict(dataset)}
        study.session_state["tour_seen"] = True
    return study


def _run(study: AppTest, label: str) -> float:
    """Rerun `study`; the seconds it took. Raises when the app failed."""
    start = time.perf_counter()
    study.run()
    elapsed = time.perf_counter() - start
    if study.exception or study.error:
        raise RuntimeError(
            f"{label}: {[e.value for e in [*study.exception, *study.error]]}"
        )
    return elapsed


def _perform(study: AppTest, interaction: str, readers: list[str]) -> list[str]:
    """Set up `interaction` in `study` for its next run; the participants a
    participant filter keeps (empty for any other interaction)."""
    from scanpath_studio.dataio.readings import split_reading_key

    kept_readers: list[str] = []
    if interaction == "switch_trial":
        study.button(key="single_next_trial").click()
    elif interaction == "change_marker_color":
        next(
            box for box in study.selectbox if box.label == "Color fixations by"
        ).set_value("line")
    elif interaction == "filter_participants":
        # The current reader and a sixth of the others: the reading
        # stays, the pool every picker and filter reads shrinks.
        current, _ = split_reading_key(study.session_state["single_trial_id"])
        others = [r for r in readers if r != current]
        kept_readers = [current, *others[: len(readers) // 6]]
        next(m for m in study.multiselect if m.label == "Participant").set_value(
            kept_readers
        )
    return kept_readers


def _hash_summary(hashed: list[tuple[int, float, str]]) -> dict:
    """The frames hashed in full during one run: count, rows, time and the
    five most frequent large-frame call sites."""
    sites = Counter()
    for rows, _, site in hashed:
        if site:
            sites[f"{rows} rows: {site}"] += 1
    return {
        "frames": len(hashed),
        "rows": sum(rows for rows, _, _ in hashed),
        "largest_rows": max((rows for rows, _, _ in hashed), default=0),
        "ms": round(sum(t for _, t, _ in hashed) * 1000, 2),
        "sites": dict(sites.most_common(5)),
    }


def _interaction_result(
    study: AppTest,
    interaction: str,
    elapsed: float,
    stage_counts: dict[str, int],
    hashed: list[tuple[int, float, str]],
) -> dict:
    """One interaction's record: its time, reading, color and work done."""
    from scanpath_studio.dataio.readings import split_reading_key

    participant, trial = split_reading_key(study.session_state["single_trial_id"])
    return {
        "interaction": interaction,
        "elapsed_s": round(elapsed, 4),
        "reading": {"participant": participant, "trial": trial},
        "color_by": study.session_state["global_color_by"],
        "stages": stage_counts,
        "hashed": _hash_summary(hashed),
    }


def _measure_interactions(
    study: AppTest,
    readers: list[str],
    counts: Counter[str],
    hashed: list[tuple[int, float, str]],
    stages: dict,
) -> list[dict]:
    """Perform each of `INTERACTIONS` in `study`, one record each."""
    results = []
    for interaction in INTERACTIONS:
        if interaction == "change_marker_color":
            study.session_state["plot_menu_fix"] = True
            _run(study, "open_fixation_menu")
        counts.clear()
        hashed.clear()
        kept_readers = _perform(study, interaction, readers)
        elapsed = _run(study, interaction)
        if interaction == "filter_participants" and sorted(
            study.session_state["_trial_filters"].select_params()[0] or ()
        ) != sorted(kept_readers):
            raise RuntimeError("The participant filter was not applied.")
        results.append(
            _interaction_result(
                study,
                interaction,
                elapsed,
                {name: counts[name] for name in stages},
                hashed,
            )
        )
        if interaction == "change_marker_color":
            study.session_state["plot_menu_fix"] = False
            _run(study, "close_fixation_menu")
    return results


def _open_further_sessions(
    study: AppTest, dataset: dict[str, pd.DataFrame] | None, sessions: int
) -> list[dict]:
    """Open `sessions` more sessions beside `study`, keeping each open; each
    one's first-run time and the resident memory it added."""
    # Each further session holds what the server keeps per visitor; the
    # earlier ones stay open, as they would on a shared server.
    new_sessions = []
    held = [study]
    for index in range(sessions):
        before = _rss_mb()
        other = _open_session(dataset)
        elapsed = _run(other, f"new session {index + 1}")
        held.append(other)
        new_sessions.append(
            {
                "first_run_s": round(elapsed, 4),
                "rss_growth_mb": round(_rss_mb() - before, 1),
            }
        )
    return new_sessions


def _check_results(results: list[dict]) -> None:
    """Raise when the trial switch or the marker color did not take."""
    if (
        results[0]["reading"] == results[1]["reading"]
        or results[1]["reading"] != results[2]["reading"]
        or results[2]["reading"] != results[3]["reading"]
    ):
        raise RuntimeError("The trial switch did not select and keep a second reading.")
    if (
        results[1]["color_by"] == results[2]["color_by"]
        or results[2]["color_by"] != "line"
    ):
        raise RuntimeError("The marker color control did not change.")


def profile_interactions(
    dataset: dict[str, pd.DataFrame] | None = None, *, sessions: int = 2
) -> dict:
    from scanpath_studio.dataio import data
    from scanpath_studio.ui import tabs, uploads

    stages = {
        "read_demo": (data, "read_sample_tables"),
        "normalize": (uploads, "_convert_pair_logged"),
        "select_trial_rows": (tabs, "extract_trial"),
        "build_figure": (tabs, "make_scanpath_figure"),
    }
    counts: Counter[str] = Counter()
    hashed: list[tuple[int, float, str]] = []
    timed_hash = _timed_hash(data._compute_frame_fingerprint, hashed)
    readers = _readers(dataset)

    with ExitStack() as hooks:
        for name, (module, attr) in stages.items():
            hooks.enter_context(
                patch.object(
                    module, attr, _counted(counts, name, getattr(module, attr))
                )
            )
        hooks.enter_context(
            patch.object(data, "_compute_frame_fingerprint", timed_hash)
        )
        study = _open_session(dataset)
        results = _measure_interactions(study, readers, counts, hashed, stages)
        new_sessions = _open_further_sessions(study, dataset, sessions)
    _check_results(results)
    return {"interactions": results, "new_sessions": new_sessions}


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--json", type=Path, help="Write the results to this file.")
    parser.add_argument(
        "--scale",
        type=int,
        default=0,
        help="Open the demo's words and fixations copied this many times.",
    )
    parser.add_argument(
        "--gaze-scale",
        type=int,
        default=None,
        help="Copies of the demo's raw gaze with --scale (default: --scale).",
    )
    parser.add_argument(
        "--sessions",
        type=int,
        default=2,
        help="Further sessions to open after the interactions, for memory.",
    )
    args = parser.parse_args()
    with TemporaryDirectory() as state:
        os.environ["SCANPATH_STUDIO_PERSIST"] = "0"
        os.environ["SCANPATH_STUDIO_STATE_DIR"] = state
        dataset = None
        label = "bundled demo"
        if args.scale:
            gaze_copies = args.scale if args.gaze_scale is None else args.gaze_scale
            dataset = scaled_corpus(args.scale, gaze_copies)
            label = f"bundled demo x{args.scale} (raw gaze x{gaze_copies})"
        results = profile_interactions(dataset, sessions=args.sessions)
    payload = {"dataset": label}
    if dataset is not None:
        payload["rows"] = {table: len(frame) for table, frame in dataset.items()}
    payload.update(results)
    text = json.dumps(payload, indent=2)
    if args.json:
        args.json.write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
