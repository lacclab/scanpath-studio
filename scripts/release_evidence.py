"""Read-only CI evidence for a candidate revision. See CONTRIBUTING.md."""

from __future__ import annotations

import argparse
import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Check:
    name: str
    status: str
    evidence: str


def plan(workflow: dict, scope: str) -> dict[str, bool]:
    """Read the candidate's CI job names and both matrix dimensions."""
    required = {}
    for key, spec in workflow["jobs"].items():
        title = spec.get("name", key)
        matrix = spec.get("strategy", {}).get("matrix", {})
        if key == "tests":
            shards = matrix["shard"]
            for n in shards:
                name = title.replace("${{ matrix.shard }}", str(n)).replace(
                    "${{ strategy.job-total }}", str(len(shards))
                )
                required[name] = scope != "docs" or n == 1
        elif key == "versions":
            for version in matrix["python-version"]:
                required[
                    title.replace("${{ matrix.python-version }}", str(version))
                ] = scope == "release"
        elif matrix:
            raise ValueError(
                f"Review the new CI matrix for {key} before using this report."
            )
        else:
            required[title] = scope != "docs" or key not in {
                "coverage",
                "windows-export",
                "browser",
            }
    if not required or any("${{" in name for name in required):
        raise ValueError("CI jobs could not be resolved.")
    return required


def read_jobs(path: Path) -> list[dict[str, Any]]:
    """One Actions jobs response or the pages returned by gh api --paginate --slurp."""
    data = json.loads(path.read_text(encoding="utf-8"))
    pages = data if isinstance(data, list) else [data]
    return [job for page in pages for job in page["jobs"]]


def _outcome(job: dict) -> str:
    if job.get("status") != "completed":
        return "pending"
    return job.get("conclusion") or "unknown"


def _source(job: dict) -> str:
    return f"{job.get('head_sha', 'unknown')} · {_outcome(job)} · {job.get('html_url') or 'no run link'}"


def _check(name: str, candidates: list[dict], sha: str) -> Check:
    matched = [j for j in candidates if j.get("head_sha") == sha]
    if not matched:
        if candidates:
            return Check(name, "stale", " | ".join(map(_source, candidates)))
        return Check(name, "missing", "No evidence supplied for this check.")
    # Only the most recent attempt of the same run can supersede an earlier
    # result. Two separate runs that disagree require a look at both.
    latest: dict[object, int] = {}
    for job in matched:
        key = job.get("run_id")
        latest[key] = max(latest.get(key, 0), int(job.get("run_attempt") or 1))
    current = [
        j for j in matched if int(j.get("run_attempt") or 1) == latest[j.get("run_id")]
    ]
    states = {_outcome(j) for j in current}
    state = states.pop() if len(states) == 1 else "conflicting"
    if state == "success" and any(not j.get("html_url") for j in current):
        state = "unlinked"
    return Check(name, state, " | ".join(map(_source, current)))


def compare(workflow: dict, sha: str, jobs: list[dict], scope: str) -> list[Check]:
    """A successful job for a different workflow or revision cannot count."""
    rows = []
    for name, needed in plan(workflow, scope).items():
        if not needed:
            rows.append(Check(name, "out of scope", scope))
            continue
        candidates = [
            j
            for j in jobs
            if j.get("workflow_name") == workflow["name"] and j.get("name") == name
        ]
        rows.append(_check(name, candidates, sha))
    return rows


def report(rows: list[Check], sha: str, scope: str, decisions: list[str]) -> str:
    missing = [r for r in rows if r.status not in {"success", "out of scope"}]
    lines = [
        f"# CI evidence for {sha}",
        "",
        f"Scope · {scope} · {len(missing)} outstanding checks",
        "",
        "## Check next",
    ]
    for row in missing:
        action = (
            "Inspect the linked runs"
            if row.status in {"failure", "conflicting", "pending"}
            else "Collect a completed job for this commit"
        )
        lines.append(f"- {row.name} · {row.status} · {action}")
    if not missing:
        lines.append("All required jobs in the supplied evidence passed.")
    lines += [
        "",
        "## Product decisions",
        *(f"- {d}" for d in decisions or ["None supplied."]),
        "",
        "## Job evidence",
        "",
        "These results cover CI only. Check the release checklist separately for the sample archive, build versions, compatibility fixtures and release approval.",
        "",
    ]
    lines += [f"- {r.name} · {r.status} · {r.evidence}" for r in rows]
    return "\n".join(lines)


def main() -> int:
    import yaml

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "revision", help="Candidate commit, e.g. HEAD. Uncommitted edits are excluded."
    )
    parser.add_argument("--jobs", type=Path, action="append", default=[])
    parser.add_argument("--decision", action="append", default=[])
    parser.add_argument("--scope", choices=("release", "pr", "docs"), default="release")
    args = parser.parse_args()
    sha = subprocess.check_output(
        [
            "git",
            "rev-parse",
            "--verify",
            "--end-of-options",
            args.revision + "^{commit}",
        ],
        cwd=ROOT,
        text=True,
    ).strip()
    raw = subprocess.check_output(
        ["git", "show", f"{sha}:.github/workflows/ci.yml"], cwd=ROOT, text=True
    )
    workflow = yaml.safe_load(raw)
    jobs = [job for path in args.jobs for job in read_jobs(path)]
    rows = compare(workflow, sha, jobs, args.scope)
    print(report(rows, sha, args.scope, args.decision))
    return int(any(r.status not in {"success", "out of scope"} for r in rows))


if __name__ == "__main__":
    raise SystemExit(main())
