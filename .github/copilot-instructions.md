# Copilot Instructions — Scanpath Studio

This file is deliberately short: a second copy of the house rules drifts. The
sources of truth are

- [`AGENTS.md`](../AGENTS.md) — the architecture map: modules, pipeline,
  canonical columns, code style, the "adding a new …" recipes, releasing;
- [`.claude/rules/`](../.claude/rules/) — the gotchas, one file per area (state
  and the wire format, data, figures, loading, Compare);
- [`CLAUDE.md`](../CLAUDE.md) — the working agreements: commits, changelog,
  tracking work, the approval gate;
- [`CONTRIBUTING.md`](../CONTRIBUTING.md) — setup and the checks CI gates on.

Read them before changing code. The rules most worth repeating:

- **Use the project's toolchain**, not whatever is on `PATH`:
  `pip install -e ".[test,lint]"` or `uv sync --extra test --extra lint`. CI
  runs pandas 3 and ruff pinned in the `lint` extra.
- **Run the app on loopback**: `scanpath-studio`, or
  `streamlit run streamlit_app.py --server.address 127.0.0.1`.
- **Before every commit**: `ruff check .`, `ruff format .` and `ty check` (CI
  gates on all three), and the tests for what you changed
  (`pytest -n auto tests/test_<module>.py …`).
  CI runs the whole suite on every PR (one that changes only Markdown outside
  the package and `.github/` runs the tests that read Markdown).
- **A user-facing feature reaches every surface** — the UI, the deep link /
  Share, the CLI and the headless API (`AGENTS.md` → *Exposing a feature on
  every surface*).
- **Never rename the `global_*` / `single_*` / `filter_*` widget keys** — deep
  links and saved configs depend on them — and keep the spatial plot on
  `tabs.render_true_scale_chart`, never `st.plotly_chart`.
- **Cite the issue's `#N`** in the commit subject, and add a changelog
  fragment, `changelog.d/<issue>.<group>.md` — or `<slug>.<group>.md` with no
  issue, which the release resolves to the PR (never an edit to
  `CHANGELOG.md`). Comments describe the code as it is now — no issue
  numbers, dates or history (`CLAUDE.md` → *Building features*).
- **`main` is protected** — land work through a branch and a pull request. No AI
  co-author trailers in commit messages.
- **Don't edit** `uv.lock`, `site/` or `*.egg-info`.
