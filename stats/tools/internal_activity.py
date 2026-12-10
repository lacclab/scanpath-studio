"""Estimate how much of the repo's clone traffic comes from its own automation.

GitHub counts every ``actions/checkout`` in a workflow job as a clone, so on a
busy development day CI alone accounts for most of the clone count. This script
lines the clone traffic up against the Actions runs of the same UTC days and
estimates the clones CI made, so the report can show what is left over.

Method, per UTC day in GitHub's 14-day traffic window:

* list every workflow run created that day (``actions/runs?created=<day>``);
* for each workflow (keyed by name, with the per-PR "PR #N" runs and the
  dependency-graph runs folded into one key each), fetch the jobs of up to
  ``SAMPLE`` runs and take the mean number of non-skipped jobs that have a
  checkout step: that is the clones one run of that workflow makes;
* estimated CI clones = sum over runs of that mean;
* other clones = max(0, clones - estimated CI clones). That remainder still
  mixes Claude cloud sessions, local ``git clone``/``fetch`` by maintainers,
  and outside users; GitHub's traffic API gives no way to split it further.

It also counts pull requests opened per day, as a measure of how busy
development was. Needs an authenticated ``gh`` with push access (the traffic
endpoint requires it). Standard library only.

Usage: ``python stats/tools/internal_activity.py`` from the branch root. It
updates ``stats/internal_daily.csv`` (date-keyed, newer numbers win) and prints
a JSON summary of the window on stdout.
"""

from __future__ import annotations

import csv
import json
import re
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path

REPO = "lacclab/scanpath-studio"
SAMPLE = 12
CSV_PATH = Path("stats/internal_daily.csv")
FIELDS = [
    "date",
    "clones",
    "unique_clones",
    "actions_runs",
    "ci_clones_est",
    "other_clones",
    "prs_opened",
]


def gh(path: str, **params: str | int) -> dict:
    args = ["gh", "api", "-X", "GET", path]
    for key, value in params.items():
        args += ["-f", f"{key}={value}"]
    for attempt in range(4):
        proc = subprocess.run(args, capture_output=True, text=True, check=False)
        if proc.returncode == 0:
            return json.loads(proc.stdout)
        time.sleep(2**attempt)
    raise RuntimeError(f"gh api {path} failed: {proc.stderr.strip()}")


def workflow_key(name: str) -> str:
    if re.fullmatch(r"PR #\d+", name):
        return "PR (dynamic)"
    if name.startswith("Graph Update"):
        return "Dependency graph"
    return name


def runs_on(day: str) -> list[dict]:
    runs: list[dict] = []
    page = 1
    while True:
        data = gh(
            f"repos/{REPO}/actions/runs", created=day, per_page=100, page=page
        )
        batch = data.get("workflow_runs", [])
        runs += batch
        if len(batch) < 100 or len(runs) >= data.get("total_count", 0):
            return runs
        page += 1


def checkout_jobs(run_id: int) -> int:
    jobs = gh(f"repos/{REPO}/actions/runs/{run_id}/jobs", per_page=100)["jobs"]
    return sum(
        1
        for job in jobs
        if job.get("conclusion") != "skipped"
        and any("checkout" in (s.get("name") or "").lower() for s in job.get("steps") or [])
    )


def prs_opened(day: str) -> int:
    time.sleep(2.5)  # the search API allows 30 requests a minute
    data = gh("search/issues", q=f"repo:{REPO} is:pr created:{day}", per_page=1)
    return int(data["total_count"])


def main() -> None:
    clones = gh(f"repos/{REPO}/traffic/clones")["clones"]
    days = [(c["timestamp"][:10], c["count"], c["uniques"]) for c in clones]

    runs_by_day: dict[str, list[dict]] = {d: runs_on(d) for d, _, _ in days}

    by_key: dict[str, list[int]] = defaultdict(list)
    for runs in runs_by_day.values():
        for run in runs:
            by_key[workflow_key(run["name"])].append(run["id"])
    per_run: dict[str, float] = {}
    for key, ids in by_key.items():
        step = max(1, len(ids) // SAMPLE)
        sample = ids[::step][:SAMPLE]
        per_run[key] = sum(checkout_jobs(i) for i in sample) / len(sample)

    rows = []
    for day, count, uniques in days:
        runs = runs_by_day[day]
        ci = round(sum(per_run[workflow_key(r["name"])] for r in runs))
        rows.append(
            {
                "date": day,
                "clones": count,
                "unique_clones": uniques,
                "actions_runs": len(runs),
                "ci_clones_est": ci,
                "other_clones": max(0, count - ci),
                "prs_opened": prs_opened(day),
            }
        )

    existing: dict[str, dict] = {}
    if CSV_PATH.exists():
        with CSV_PATH.open(newline="") as fh:
            existing = {r["date"]: r for r in csv.DictReader(fh)}
    for row in rows:
        existing[row["date"]] = row
    with CSV_PATH.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        for day in sorted(existing):
            writer.writerow(existing[day])

    total = {k: sum(int(r[k]) for r in rows) for k in FIELDS[1:]}
    json.dump(
        {
            "window": [rows[0]["date"], rows[-1]["date"]] if rows else [],
            "totals": total,
            "checkout_jobs_per_run": {k: round(v, 2) for k, v in sorted(per_run.items())},
            "days": rows,
        },
        sys.stdout,
        indent=1,
    )
    print()


if __name__ == "__main__":
    main()
