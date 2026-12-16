"""A release report cannot borrow a green check from another build."""

from scripts.release_evidence import compare, plan, report

WORKFLOW = {
    "name": "CI",
    "jobs": {
        "windows-export": {"name": "Windows"},
        "docs": {"name": "Docs"},
        "versions": {
            "name": "Python ${{ matrix.python-version }}",
            "strategy": {"matrix": {"python-version": ["3.12", "3.13"]}},
        },
        "tests": {
            "name": "Tests ${{ matrix.shard }}/${{ strategy.job-total }}",
            "strategy": {"matrix": {"shard": [1, 2]}},
        },
    },
}


def _job(name, sha, conclusion="success", run=1, attempt=1):
    return dict(
        workflow_name="CI",
        name=name,
        head_sha=sha,
        status="completed",
        conclusion=conclusion,
        run_id=run,
        run_attempt=attempt,
        html_url=f"https://example.org/{run}",
    )


def test_missing_docs_and_stale_windows_are_both_outstanding():
    jobs = [
        _job("Windows", "old"),
        dict(_job("Docs", "new"), workflow_name="Unrelated"),
    ]
    rows = compare(WORKFLOW, "new", jobs, "release")
    assert [r.status for r in rows[:2]] == ["stale", "missing"]
    text = report(rows, "new", "release", ["Keep old replays unchanged"])
    assert "Keep old replays unchanged" in text and "6 outstanding" in text
    assert "old · success" in text


def test_rerun_only_replaces_evidence_from_the_same_run():
    jobs = [_job("Windows", "new", "failure"), _job("Windows", "new", attempt=2)]
    assert compare(WORKFLOW, "new", jobs, "release")[0].status == "success"
    jobs.append(_job("Windows", "new", "failure", run=2))
    assert compare(WORKFLOW, "new", jobs, "release")[0].status == "conflicting"
    assert compare(WORKFLOW, "different", jobs, "release")[0].status == "stale"


def test_scope_expands_shards_and_only_requires_python_matrix_for_release():
    assert all(plan(WORKFLOW, "release").values())
    assert plan(WORKFLOW, "docs") == {
        "Windows": False,
        "Docs": True,
        "Python 3.12": False,
        "Python 3.13": False,
        "Tests 1/2": True,
        "Tests 2/2": False,
    }
    assert plan(WORKFLOW, "pr")["Windows"] and not plan(WORKFLOW, "pr")["Python 3.13"]
