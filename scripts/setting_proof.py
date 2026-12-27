"""Compare the property actually drawn by a control, its Share link and two exports."""

from __future__ import annotations

import json
import shlex
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import patch
from urllib.parse import parse_qsl

ROOT = Path(__file__).resolve().parents[1]


def _property(traces: list[dict], name: str) -> bool | float:
    if name == "highlight_current_word":
        return any(
            t.get("name") == "Current word" and t.get("fill") == "toself"
            for t in traces
        )
    trace = next(t for t in traces if t.get("name") == "Fixations")
    return trace["marker"]["opacity"]


def _html_property(path: Path, name: str) -> bool | float:
    # Decode the JSON argument from the exported page. Never execute the HTML.
    text = path.read_text(encoding="utf-8")
    start = text.rindex("Plotly.newPlot(")
    traces, _ = json.JSONDecoder().raw_decode(text[start:].split(",", 1)[1].lstrip())
    return _property(traces, name)


def _app_values(name: str, *, value: bool | float, results: dict) -> dict[str, str]:
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.ui import tabs, url_state

    figures = []
    queries = []
    draw, share = tabs._draw_view_figure, url_state._build_share_query

    def capture(
        ctx: tabs._ViewContext, rail: tabs._RailResult, figure: tabs._FigurePlan
    ) -> tabs._DrawnFigure:
        view = draw(ctx, rail, figure)
        if view.fig is None and view.replay is None:
            raise ValueError("The plot stage drew no figure.")
        data = (
            view.replay.figure_dict() if view.replay is not None else view.fig.to_dict()
        )
        figures.append(_property(data["data"], name))
        return view

    def capture_query(data_choice: str, **kwargs: bool) -> tuple[str, list[Any]]:
        result = share(data_choice, **kwargs)
        queries.append(dict(parse_qsl(result[0], keep_blank_values=True)))
        return result

    def fresh(query: dict[str, str]) -> AppTest:
        figures.clear()
        queries.clear()
        at = AppTest.from_file(str(ROOT / "streamlit_app.py"), default_timeout=120)
        at.query_params.update(query)
        at.run()
        if at.exception:
            raise RuntimeError(at.exception[0].value)
        return at

    with (
        patch.object(tabs, "_draw_view_figure", capture),
        patch.object(url_state, "_build_share_query", capture_query),
    ):
        replay = name == "highlight_current_word"
        at = fresh(
            {
                "source": "demo",
                "ui": "full",
                "v": "2",
                **({"tab": "animation"} if replay else {}),
            }
        )
        key = ("global_" + name, "")
        editors = at.session_state["_active_model_widgets"].values()
        (widget,) = [menu[key] for menu in editors if key in menu]
        control = (at.checkbox if replay else at.slider)(key=widget.key)
        figures.clear()
        queries.clear()
        control.set_value(value).run()
        if at.exception:
            raise RuntimeError(at.exception[0].value)
        results["app"] = figures[-1]
        query = queries[-1]
        fresh(query)
        results["share"] = figures[-1]
        return query


def _revision() -> str:
    def git(*args: str) -> str:
        return subprocess.check_output(["git", *args], text=True, cwd=ROOT).strip()

    try:
        return git("rev-parse", "HEAD") + (
            " + working changes" if git("status", "--porcelain") else ""
        )
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


_Check = Callable[..., tuple[str, bool, str]]


def prove(name: str, out_dir: Path, cli: _Check, api: _Check) -> int:
    """Run an independent four-way proof using the sample trial the UI selected."""
    replay = name == "highlight_current_word"
    value = True if replay else 0.55
    results: dict[str, Any] = dict.fromkeys(["app", "share", "cli", "api"])
    report: dict[str, Any] = dict(
        revision=_revision(),
        option=name,
        expected=value,
        observed=results,
        rerun=f"uv run --extra test python scripts/verify_change.py --prove-option {name}",
    )
    errors = {}
    try:
        query = _app_values(name, value=value, results=results)
        reading = {"participant": query["participant"], "trial": query["trial_id"]}
        if query.get("screen"):
            reading["screen"] = query["screen"]
        report["reading"] = reading
        report["link_value"] = query.get(name)
    except Exception as exc:
        errors["app or share"] = repr(exc)
        reading = {}
    if reading:
        args = [item for k, v in reading.items() for item in ("--" + k, v)]
        args.extend(
            ["--animate", "--highlight-current-word"]
            if replay
            else ["--fixation-opacity", str(value)]
        )
        for route, run in (
            ("cli", lambda: cli(shlex.join(args), out_dir)),
            ("api", lambda: api({**reading, name: value}, out_dir, animate=replay)),
        ):
            try:
                _, ok, detail = run()
                if not ok:
                    raise RuntimeError(detail)
                results[route] = _html_property(out_dir / f"{route}.html", name)
            except Exception as exc:
                errors[route] = repr(exc)
    report["errors"] = errors
    report["passed"] = not errors and all(v == value for v in results.values())
    text = json.dumps(report, ensure_ascii=False, indent=2)
    (out_dir / "proof.json").write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if report["passed"] else 1
