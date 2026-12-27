"""Exercise a change on every surface the app has, in about a minute.

The smoke harness behind the ``/verify`` skill: it boots the app headless,
renders through the CLI and through the Python API, and reports one line per
check, so a change is seen *working*, not only compiling. A feature option is
checked on all four surfaces by passing its spelling on each:

    uv run --extra test python scripts/verify_change.py \\
        --check-option fixation_index_position=below \\
        --render-args "--fixation-index-position below" \\
        --api-kwargs '{"fixation_index_position": "below"}'

Without options it checks the defaults: the three views draw without an
exception, ``render --sample`` writes a figure, and ``plot_scanpath`` builds
one. Exit status is non-zero when any check fails. Nothing is written to the
recovery cache or the user's state directory.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = str(ROOT / "streamlit_app.py")


def _isolate_state(state_dir: Path) -> None:
    """Keep every check off the user's recovery cache and saved settings."""
    os.environ["SCANPATH_STUDIO_PERSIST"] = "0"
    os.environ["SCANPATH_STUDIO_STATE_DIR"] = str(state_dir)


def _check_app(
    query: dict[str, str], ui: str, options: dict[str, str] | None = None
) -> list[tuple[str, bool, str]]:
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.figures.settings_kinds import read_link_value
    from scanpath_studio.shared.constants import VIEW_CORPUS, VIEW_DATA, VIEW_SCANPATH

    results = []
    for view in (VIEW_SCANPATH, VIEW_CORPUS, VIEW_DATA):
        at = AppTest.from_file(APP, default_timeout=180)
        at.query_params["ui"] = ui
        for key, value in query.items():
            at.query_params[key] = value
        if view != VIEW_SCANPATH:
            at.session_state["main_nav"] = view
        start = time.perf_counter()
        at.run()
        took = time.perf_counter() - start
        errors = [e.value for e in at.exception]
        # A link value the app refused is reported as a warning naming it.
        refused = [w.value for w in at.warning if "Ignored the link" in str(w.value)]
        ok = not errors and not refused
        detail = f"{took:.1f}s"
        if errors:
            detail += f" — exception: {str(errors[0])[:300]}"
        if refused:
            detail += f" — {refused[0][:200]}"
        results.append((f"app: {view}", ok, detail))
        if view == VIEW_SCANPATH:
            for param, raw in (options or {}).items():
                try:
                    key, _value, expected = read_link_value(param, raw)
                except (TypeError, ValueError, OverflowError) as exc:
                    results.append((f"app option: {param}", False, str(exc)))
                    continue
                try:
                    actual = at.session_state[key]
                except KeyError:
                    actual = "<unset>"
                results.append(
                    (
                        f"app option: {param}",
                        actual == expected,
                        f"{key} = {actual!r}, expected {expected!r}",
                    )
                )
    return results


def _check_cli(render_args: str, out_dir: Path) -> tuple[str, bool, str]:
    out = out_dir / "cli.html"
    start = time.perf_counter()
    with tempfile.TemporaryDirectory(dir=out_dir) as scratch:
        candidate = Path(scratch) / out.name
        cmd = [
            sys.executable,
            "-m",
            "scanpath_studio.cli",
            "render",
            "--sample",
            *shlex.split(render_args),
            "-o",
            str(candidate),
        ]
        proc = subprocess.run(
            cmd, check=False, capture_output=True, text=True, cwd=ROOT
        )
        took = time.perf_counter() - start
        if proc.returncode:
            ok, detail = (
                False,
                f"exit {proc.returncode}: {(proc.stderr or proc.stdout)[-400:]}",
            )
        elif not candidate.is_file() or not candidate.stat().st_size:
            ok, detail = False, "This invocation produced no figure."
        else:
            candidate.replace(out)
            ok, detail = True, f"{took:.1f}s → {out}"
    return ("cli: render --sample " + render_args).strip(), ok, detail


def _check_api(
    api_kwargs: dict, out_dir: Path, *, animate: bool = False
) -> tuple[str, bool, str]:
    import scanpath_studio as sps

    builder = sps.animate_scanpath if animate else sps.plot_scanpath
    start = time.perf_counter()
    try:
        words, fixations = sps.load_sample_data()
        first = sps.list_trials(words, fixations).iloc[0]
        kwargs = {
            "participant": first["participant_id"],
            "trial": first.get("unique_trial_id", first.get("trial_id")),
            **api_kwargs,
        }
        fig = builder(words, fixations, **kwargs)
        out = out_dir / "api.html"
        with tempfile.TemporaryDirectory(dir=out_dir) as scratch:
            candidate = Path(scratch) / out.name
            sps.save_figure(fig, candidate)
            if not candidate.is_file() or not candidate.stat().st_size:
                raise ValueError("This invocation produced no figure.")
            candidate.replace(out)
    except Exception as exc:  # the report is the point; never hide the cause
        return (f"api: {builder.__name__}", False, f"{type(exc).__name__}: {exc}")
    took = time.perf_counter() - start
    return (
        f"api: {builder.__name__}" + (f"(**{api_kwargs})" if api_kwargs else ""),
        True,
        f"{took:.1f}s, {len(fig.data)} traces → {out}",
    )


def _requested_links(
    parser: argparse.ArgumentParser, args: argparse.Namespace
) -> tuple[dict[str, str], dict[str, str]]:
    """The deep link to open, and the figure settings it should land on."""
    from scanpath_studio.figures.view_request import LINK_ALIASES, link_params
    from scanpath_studio.shared import session_keys as sk

    known = (
        sk.URL_PRESET_PARAMS
        | sk.URL_SELECTION_PARAMS
        | sk.URL_OPTIONAL_PARAMS
        | sk.URL_BOUND_WIDGET_KEYS
        | {sk.PARAM_UI, "v", *LINK_ALIASES.values()}
    )
    query: dict[str, str] = {}
    options: dict[str, str] = {}
    for flag, items in (("--query", args.query), ("--check-option", args.check_option)):
        for item in items:
            key, sep, value = item.partition("=")
            if not sep or key not in known:
                parser.error(
                    f"{flag} expects a published deep-link PARAM=VALUE, got {item!r}."
                )
            if key in query and query[key] != value:
                parser.error(f"Two different values were supplied for {key!r}.")
            query[key] = value
            if flag == "--check-option":
                if args.skip_app or key not in sk.URL_PRESET_PARAMS | set(
                    LINK_ALIASES.values()
                ):
                    parser.error(
                        "--check-option needs the app check and a figure-setting parameter."
                    )
                options[key] = value
    if options:
        # Check the same vocabulary the app will use to read these URL parameters.
        options = {
            k: v
            for k, v in link_params({**options, "v": query.get("v", "")}).items()
            if k != "v"
        }
        if options.keys() - sk.URL_PRESET_PARAMS:
            parser.error("Use --query v=2 when checking current figure option names.")
    return query, options


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--query",
        action="append",
        default=[],
        metavar="PARAM=VALUE",
        help="A deep-link parameter to open the app with (repeatable).",
    )
    parser.add_argument(
        "--check-option",
        action="append",
        default=[],
        metavar="PARAM=VALUE",
        help="Open a figure-setting deep link and check the resulting Scanpath session value (repeatable).",
    )
    parser.add_argument(
        "--ui",
        choices=("full", "essentials"),
        default="full",
        help="The interface mode to boot (default: full).",
    )
    parser.add_argument(
        "--render-args", default="", help="Extra `render` flags, one string."
    )
    parser.add_argument(
        "--api-kwargs",
        default="{}",
        help="Figure keywords in JSON. With --animate in --render-args, use animate_scanpath.",
    )
    parser.add_argument("--skip-app", action="store_true")
    parser.add_argument("--skip-cli", action="store_true")
    parser.add_argument("--skip-api", action="store_true")
    parser.add_argument(
        "--prove-option",
        choices=["fixation_opacity", "highlight_current_word"],
        help="Run a controlled edit, reopen Share, and compare the same rendered property in all four outputs.",
    )
    parser.add_argument(
        "--out-dir", type=Path, help="Where to write the figures (default: a temp dir)."
    )
    args = parser.parse_args(argv)

    query, options = _requested_links(parser, args)
    out_dir = args.out_dir or Path(tempfile.mkdtemp(prefix="sps-verify-"))
    out_dir.mkdir(parents=True, exist_ok=True)
    _isolate_state(out_dir / "state")
    if args.prove_option:
        if (
            query
            or args.render_args
            or args.api_kwargs != "{}"
            or args.skip_app
            or args.skip_api
            or args.skip_cli
        ):
            parser.error(
                "--prove-option supplies its own sample, inputs and four checks."
            )
        if __package__:
            from .setting_proof import prove
        else:
            from setting_proof import prove
        return prove(args.prove_option, out_dir, _check_cli, _check_api)

    results: list[tuple[str, bool, str]] = []
    if not args.skip_app:
        results += _check_app(query, args.ui, options)
    if not args.skip_cli:
        results.append(_check_cli(args.render_args, out_dir))
    if not args.skip_api:
        results.append(
            _check_api(
                json.loads(args.api_kwargs),
                out_dir,
                animate="--animate" in shlex.split(args.render_args),
            )
        )

    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'}  {name}  ({detail})")
    failed = sum(not ok for _, ok, _ in results)
    print(f"\n{len(results) - failed}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
