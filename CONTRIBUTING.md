# Contributing

Issues and pull requests are welcome. Please follow the
[Code of Conduct](CODE_OF_CONDUCT.md); report security problems through
[SECURITY.md](SECURITY.md), not a public issue.

## Setup

```bash
git clone https://github.com/lacclab/scanpath-studio.git
cd scanpath-studio
uv sync --extra test --extra lint     # or: pip install -e ".[test,lint]"
uv run streamlit run streamlit_app.py --server.address 127.0.0.1
```

Python 3.11–3.15. Bind to `127.0.0.1`: the on-device recovery cache is off on a
server other machines can reach.

The architecture map and conventions are in [AGENTS.md](AGENTS.md), the
gotchas one file per area in [`.claude/rules/`](.claude/rules/), and the
workflow rules in [CLAUDE.md](CLAUDE.md). AI coding assistants pick these up
automatically.

### If a code change doesn't show up

Streamlit doesn't reload imported modules on rerun, and `@st.cache_data`
doesn't hash the helpers a cached function calls. **Restart the server** — a
rerun or "Clear cache" isn't enough. If a fresh launch still shows the old app,
an old server holds the port (`lsof -nP -iTCP:8501 -sTCP:LISTEN`).

## Before you open a PR

```bash
uv run --extra test pytest -n auto tests/test_<module>.py   # the tests for what you changed
uv run --extra lint ruff check .
uv run --extra lint ruff format .
uv run --extra lint ty check
uv run --python 3.12 --extra lint python scripts/lint_debt.py check --base origin/main
```

- **Run the tests for what you changed**, not the whole suite: CI runs the
  whole suite on every PR, split over four jobs. A PR that changes nothing
  but Markdown outside the package and `.github/` runs only the tests that
  read Markdown (`scripts/ci_scope.py`); main runs everything after the
  merge. Pick `tests/test_<module>.py` for each module you touched and every
  test file that names a function you changed. Run the full suite
  (`pytest -n auto`) yourself only when a change reaches machinery most tests
  go through, such as `tests/conftest.py` or normalization.

- **New code meets the lint and type limits.** No source module needs a
  per-file lint allowance, and the type baseline (`ty-baseline.json`) is empty.
  `scripts/lint_debt.py` rejects these changes.

  - An allowance a branch adds, or a Ruff or ty setting it changes that the
    script cannot tell only tightens.
  - A stale baseline entry anywhere, or a stale Ruff entry in a file the
    branch changes.
  - A new finding in a debt-listed file that the debt entry alone hides.
    Findings are matched by function, code and message, so code that only
    moves, or a function only renamed, is not new; a copy is, and so is a
    function renamed and edited at once — touch it, fix it.
  - An added file-wide `# ruff: noqa`, a bare `# noqa`, or a `# noqa` for a
    debt rule, `# ty: ignore` or `# type: ignore` with no reason beside it.

  A ty upgrade or a dependency release may change what ty reports. Only a
  branch that changes no Python file can add findings to the baseline.
  Regenerate it with `uv run --upgrade --python 3.12 --extra lint --extra edf
  ty check --update-baseline` using the same versions as CI. Never edit it
  by hand. After fixing any findings, rerun the command to remove them.

- **Use the project's toolchain** (`uv run`), not a bare `python`/`ruff` on
  `PATH`: CI resolves the newest pandas the bounds allow and pins ruff exactly,
  so another interpreter can pass what CI rejects.
- **Add a changelog fragment**, never edit `CHANGELOG.md`: one line of plain
  text in `changelog.d/<issue>.<group>.md` (or `<slug>.<group>.md` with no
  issue) — see [changelog.d/README.md](changelog.d/README.md).
- **Expose a user-facing feature on every surface** — the UI, the deep link /
  Share, the CLI and the headless API (AGENTS.md → *Exposing a feature on every
  surface*).

### Checking a setting across the app and exports

```bash
uv run --extra test python scripts/verify_change.py --prove-option highlight_current_word --out-dir /tmp/word-proof
```

Choose `highlight_current_word` or `fixation_opacity`. The check changes the
control in the app, opens its Share link in a fresh session, then compares
the figure with the same view rendered by the CLI and Python. Inspect
`proof.json` alongside the saved outputs. This checks the named property
on a single reading. Check playback timing in a browser separately.

### Reviewing CI evidence for a candidate

Save the jobs from the candidate's CI run. Use the exact commit that ran.

```bash
gh api --paginate --slurp "repos/lacclab/scanpath-studio/actions/runs/$RUN_ID/jobs" > /tmp/ci-jobs.json
uv run --extra docs python scripts/release_evidence.py HEAD --jobs /tmp/ci-jobs.json --scope pr
```

The script reads the workflow at the named revision and checks the supplied
results offline. Local edits are excluded. Repeat `--jobs` to include more
runs. Choose `docs` for a Markdown-only PR, `pr` for a code PR, or `release`
(the default) to include the Python version matrix. Missing, conflicting,
unlinked or stale results remain outstanding and cause a nonzero exit.
Use `--decision "…"` for each question the maintainer should consider.
The report covers CI only. Follow the release checklist for builds, manual
checks and publication.

## Mutation testing

Mutation testing changes the code one small edit at a time and reruns its
tests. An edit no test notices shows a check the tests are missing. The
`[tool.mutmut]` section of `pyproject.toml` limits it to these:

- the versioned-file reader (`documents.py`);
- the word and line assignment in `measures.py`;
- `data.compose_id`;
- the share-link and stored-setting readers in `settings_kinds.py` and
  `url_state.py`.

Run it by hand when you change one of them, not on every PR. Pass only the
functions you changed: a run over one function takes about six minutes, most
of it the first pass that maps each test to the functions it calls. The full
set:

```bash
uv run --python 3.12 --extra test --with "mutmut>=3.10" mutmut run \
  "scanpath_studio.shared.documents.*" \
  "scanpath_studio.analysis.measures.x_word_box_contains*" \
  "scanpath_studio.analysis.measures.x_assign_fixations_to_words*" \
  "scanpath_studio.analysis.measures.x__assign_word_ids_single*" \
  "scanpath_studio.analysis.measures.x_assign_fixation_lines*" \
  "scanpath_studio.dataio.data.x_compose_id*" \
  "scanpath_studio.ui.url_state.x_compare_value*" \
  "scanpath_studio.ui.url_state.x_parse_compare_value*" \
  "scanpath_studio.figures.settings_kinds.x_read_link_value*" \
  "scanpath_studio.figures.settings_kinds.x_clamp*" \
  "scanpath_studio.figures.settings_kinds.x__pair*" \
  "scanpath_studio.figures.settings_kinds.x__check_pair*" \
  "scanpath_studio.figures.settings_kinds.x__bounded_number*"
uv run --python 3.12 --extra test --with "mutmut>=3.10" mutmut results
uv run --python 3.12 --extra test --with "mutmut>=3.10" mutmut show <mutant>
```

mutmut mutates whole files, and the names you pass pick which functions'
mutants it runs. It works in `mutants/`, which is ignored by git.

For each mutant that survives, either write the smallest test that would have
caught it, or decide it changes nothing a caller can see. Examples are a
`dtype=` the value already has, or an error message no one is shown.

## Working together

- Work is tracked in [GitHub Issues](https://github.com/lacclab/scanpath-studio/issues)
  and cited by `#N`. Claim an issue (`gh issue edit <n> --add-assignee @me`)
  before starting it; closing it is the maintainer's sign-off, not yours.
  Conventions: CLAUDE.md → *Tracking work*.
- `main` is protected: land work as a branch + PR, one commit per feature or
  fix, with the issue in the subject (`Keep the legend inside the export (#341)`).
- Comments and docs describe the code as it is now; the history of a change
  belongs in its commit message, PR and issue.

## Docs site

User docs live in `docs/` (MkDocs Material), with two editions.
Stable lives at the existing site root and builds from the latest release tag.
Dev lives under `/dev/` and builds from `main`. The Docs workflow can rebuild
either edition. What’s new reads the matching section in `CHANGELOG.md` and
includes `changelog.d/` entries on Dev.

The two Streamlit Community Cloud deployments both run `streamlit_app.py`.
The Stable app follows `stable`, which advances on release. The Dev app follows
`dev`, which the Update Dev app workflow fast-forwards to `main` after a merge.
Make changes through a PR to `main`.

```bash
uv run --extra docs mkdocs serve           # Dev
SCANPATH_DOCS_CHANNEL=stable uv run --extra docs mkdocs serve
uv run --extra docs mkdocs build --strict   # the CI gate
```

New pages need a `mkdocs.yml` nav entry. Generated parts (gallery, references)
come from `scripts/docs_support.py` at build time; the API
reference comes from the `api.py` docstrings, so keep those current.

## The sample data archive

The bundled demo's OneStop subset (`scanpath_studio/sample_data/`: the tables,
the raw gaze and `images/`) is in the repository, where the tests, the docs
build and the hosted app read it, but not in the wheel or the desktop bundles.
An installed copy downloads it on first use from a GitHub release of its own,
pinned in `scanpath_studio/dataio/sample_store.py` (`ARCHIVE_TAG`, `ARCHIVE_SHA256`,
`ARCHIVE_SIZE`). That release is made once per version of the sample data, not
with each app release, and its asset is never replaced: every installed
version checks the download against its pin.

A maintainer with write access to the repository publishes it from a
checkout of the branch that sets the pin, **before that branch merges**: CI's
*Render the bundled sample from the installed wheel* step downloads the asset,
and fails with a 404 until it is there. From the repository root:

```bash
uv run python scripts/build_sample_data_archive.py --check
# → dist/scanpath-studio-sample-data-v2.zip, its sha256 and size; exits 1
#   unless it is the archive sample_store pins
gh release create sample-data-v2 dist/scanpath-studio-sample-data-v2.zip \
  --repo lacclab/scanpath-studio --target main --prerelease --latest=false \
  --title "Sample data v2" \
  --notes "The bundled demo's sample data, which Scanpath Studio downloads on first use. A subset of OneStop Eye Movements (Berzak et al. 2025, https://doi.org/10.1038/s41597-025-06272-2): the eye-tracking data under CC BY 4.0, the texts and screen images from OneStopQA under CC BY-SA 4.0. See NOTICE."
curl -fsSL https://github.com/lacclab/scanpath-studio/releases/download/sample-data-v2/scanpath-studio-sample-data-v2.zip | sha256sum
```

The release is a pre-release so that GitHub's *latest release*, which the
update check and the desktop download links read, never points at it, and its
tag does not start with `v`, so no release workflow runs for it. The archive is
the same byte for byte wherever it is built, so the last line prints the pinned
`ARCHIVE_SHA256`. Then re-run the branch's CI.

Regenerating the sample data (`python -m scanpath_studio.dataio.update_sample_data`)
changes the files, and `tests/test_sample_data_download.py` fails until they
are published: move `ARCHIVE_TAG` to the next `sample-data-v<N>`, run the
script, pin the SHA-256 and size it prints, and publish that release as above.

## More

- **Adding a public dataset:** [docs/contributing-a-dataset.md](docs/contributing-a-dataset.md).
- **Dependencies** are declared only in `pyproject.toml`. The hosted apps
  install from `requirements.txt`, which holds only `-e .`. Don't commit a
  `uv.lock`, `Pipfile` or `environment.yml` at the root: Streamlit Community
  Cloud would silently switch onto it.
- **Releasing:** AGENTS.md → *Releasing* (or the `/release` skill).
- **Reviewing a change:** [REVIEW.md](REVIEW.md) — what to check, by what the
  diff touches.
- **Which figure settings reach which view** (static, Animate, Compare):
  each field's `views` in `scanpath_studio/figures/figure_fields.py`, published as the
  docs' figure options reference; the builders and how each setting reaches
  them are in [RENDER_PATHS.md](RENDER_PATHS.md).

By contributing, you agree your contributions are licensed under the
[GNU General Public License](LICENSE), version 3 only
(`GPL-3.0-only`), with the additional permission for exported files in
[NOTICE](NOTICE).
