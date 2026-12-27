---
name: release
description: Cut a Scanpath Studio release — roll the changelog, bump __release__ and CITATION.cff in lockstep, verify parity, land the bump through a PR (main is protected), then tag v<version> on main and push the tag.
disable-model-invocation: true
---

# Release checklist

Cut a release of scanpath-studio. Argument (optional): the target version
(e.g. `1.4.0`). If omitted, propose the next version from the current
`__release__` and the nature of the unreleased entries in `changelog.d/`
(semver: features → minor, fixes only → patch), and confirm with the user
before proceeding.

Work from the repository root (the directory containing `pyproject.toml`), in
the project's own environment — `uv run --extra test --extra lint …`, or a venv
with `pip install -e ".[test,lint]"`; never a bare `pytest` / `ruff` from `PATH`.

**`main` is protected** (a ruleset: no deletion, no force-push, and changes land
through pull requests). The version bump therefore goes through a branch + PR
like any other change, and the tag is cut on `main` *after* that PR merges.

## Pre-flight (abort if any fails)

1. `git status` — the working tree must be clean. `git fetch origin` and start
   from an up-to-date `origin/main`. Stop and report if not.
2. `uv run --extra lint ruff check .` and `uv run --extra lint ruff format --check .`
   must pass (CI's Lint job gates on both).
3. `python scripts/changelog_fragments.py check` passes and `changelog.d/`
   holds fragments — a release with none is almost always a mistake; confirm
   with the user if empty.
4. **The sample data archive this release pins is published.** An installed
   copy downloads the demo's sample data on first use from
   `sample_store.ARCHIVE_URL`, which is not part of the
   release: `curl -fsIL "$(uv run python -c 'from scanpath_studio.dataio.sample_store import ARCHIVE_URL; print(ARCHIVE_URL)')"`
   must answer 200. If it does not, stop: CONTRIBUTING.md → *The sample data
   archive* has the one-time step, which needs the maintainer.
5. **The app's media show this release.** List what changed in the UI since
   the media were last captured:
   `git log --oneline $(git log -1 --format=%H -- docs/assets/screenshots)..origin/main -- scanpath_studio/ ':!scanpath_studio/api.py' ':!scanpath_studio/cli.py'`.
   If any of it is visible in the app (a control, a label, a header element,
   a layout change), stop and refresh the media first: run
   `sh scripts/refresh_docs_media.sh` on a branch from `origin/main`, look
   through every changed image, and land it as its own PR before cutting the
   release. Name the commits you judged invisible when you skip this.

## Steps

1. **Branch** — `git switch -c release-v<version> origin/main`.
2. **Changelog** — `python scripts/changelog_fragments.py release <version>`
   writes the `changelog.d/` fragments into a `## [<version>] - <today>`
   section of `CHANGELOG.md` and deletes them. A fragment named by a
   slug is cited by the PR whose squash-merge added it, read from `git log`; if
   the script refuses one ("no merged PR found"), it did not land through a
   PR — rename it to the issue or PR it belongs to. Read the section it wrote;
   tidy wording there if needed.

   **Feature highlights.** Start every release section in `CHANGELOG.md` with
   `### Feature highlights`. Pick the changes a reader is most likely to use.
   Describe what they can do and where to find it, in a short paragraph per
   highlight. For a visible change, show it with a screenshot from this build
   and descriptive alt text. Link to the image at the merged media commit so
   it stays available as the UI changes. Keep the detailed groups below.
   Preview `python scripts/changelog_notes.py <version> --format markdown` and
   run `pytest tests/test_changelog_notes.py` in the project environment.
   GitHub and the docs' *What's new* page both use this section.
3. **Version bump** — set `__release__` in `scanpath_studio/__init__.py`. This
   is the single source of truth; `pyproject.toml` reads it dynamically — do
   NOT edit a version in `pyproject.toml`.
4. **Citation** — set `version` and `date-released` (today, ISO format) in
   `CITATION.cff` to match. If the year changed, set `CITATION["year"]` in
   `scanpath_studio/shared/constants.py` to it as well.
5. **Verify parity** — run `uv run --extra test pytest tests/test_citation.py` (it enforces
   version and release-year parity between the package and `CITATION.cff`).
6. **Golden captures** — `uv run --extra test python scripts/capture_golden.py`
   writes `tests/fixtures/golden/v<version>/` (this release's share links,
   settings files and recovery cache), captures any file format version not
   captured yet under `formats/`, and refreshes the figure digests and the
   CLI's output (`outputs.json`).
   `tests/test_wire_golden.py` then keeps every release's captures restoring,
   which is how a later refactor learns it broke a link users hold.
7. **Commit + PR** — commit the changes (the three files, the golden captures and the deleted fragments) with message `Release v<version>`
   (no AI co-author trailer — repo rule), push the branch, and open a PR to
   `main`, and turn on auto-merge so it lands once CI is green. Do not tag the
   branch.
8. **Every supported Python** — on the pushed release branch, so it tests the
   release commit: `gh workflow run ci.yml --ref <branch>`. It prints no run
   id; find the run with
   `gh run list --workflow ci.yml --branch <branch> --event workflow_dispatch -L1`.
   PRs test one Python only, so this is where 3.11–3.15 are checked before
   anything is published.
9. **Wait for both** — the merge and that run. Tagging is part of `/release`,
   so don't hand off here. Wait in the background (Bash `run_in_background`,
   which re-invokes you when it exits) rather than polling in the foreground:
   `gh run watch <run-id> --exit-status` for the run, and
   `until [ "$(gh pr view <n> --json state -q .state)" = MERGED ]; do
   [ "$(gh pr view <n> --json state -q .state)" = CLOSED ] && exit 1; sleep 60; done`
   for the merge. If either fails, the PR closes, or the wait times out, stop
   and report — do not tag.
10. **Tag on main** — once merged: `git fetch origin`, check that
   `origin/main`'s `scanpath_studio/__init__.py` holds the new version, then
   `git tag v<version> origin/main` and `git push origin v<version>`. Running
   `/release` is the go-ahead for this push — no separate confirmation.
   Pushing a `v*` tag triggers the `Publish to PyPI` workflow
   (`.github/workflows/publish.yml`, Trusted Publishing) and the
   `Desktop builds` workflow (`.github/workflows/desktop.yml`), which
   attaches per-OS bundles to the GitHub release. `publish.yml` refuses a tag
   that does not match `__release__` — which is why the tag goes on
   the merged commit, not on a commit from before the bump.

## After

Report the tag pushed and link the GitHub Actions runs to watch
(`Publish to PyPI`, `Desktop builds`).
