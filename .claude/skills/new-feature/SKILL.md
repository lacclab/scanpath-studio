---
name: new-feature
description: Scaffold a user-facing Scanpath Studio feature the house way — walk the matching AGENTS.md recipe (measure / figure / column / option) and enforce the "every surface" rule (UI + deep link + CLI + headless API) plus tests, docs, and changelog.
---

# New feature — every-surface scaffold

Argument: what's being added, e.g. `measure go-past time`,
`figure heatmap`, `column pupil size`, or `option saccade opacity`.

A user-facing feature is only **done** when it reaches every surface — not
just the UI. Follow the matching recipe, then close out with the checklist.

## Recipes (from AGENTS.md)

**New reading measure**
1. Compute it per trial in `measures._trial_word_measures` (a walk-order
   measure in `measures._TrialWalk`), with its unfixated value in
   `measures._UNFIXATED_DEFAULTS` and its column in `measures._CANONICAL_NAMES`.
2. Add it to `WORD_OPTIONAL_FIELDS` in `data.py` if it can come
   pre-computed from EyeLink IA columns.
3. Add a `computations.py` register entry — formula, unit, grouping keys,
   missing behaviour and precedence. A `MEASURES` entry with no register row
   fails `tests/test_computations.py`.
4. Surface it in `controls.color_field_options` (if useful for coloring)
   and register it in `data_fields.MEASURES` (feeds the measure pickers via
   `aggregation.available_measures`); one a dataset can bring also goes in
   `data_fields.BROUGHT_MEASURES`, which makes it an optional Words field.
5. Add a test under `tests/test_measures.py`.

**New figure type**
1. Add a `make_*_figure` function in `plots.py` using the helpers
   `compute_axis_ranges`, `compute_marker_sizes`, `_saccade_segments`,
   `_add_word_labels` — or, for a Corpus Analysis chart over many
   readings, in `corpus_figures.py`.
2. Wire it into a view via `tabs.py`, or `corpus_tab.py` for Corpus
   Analysis (spatial figures through `tabs.render_true_scale_chart`).
3. Add a smoke test in `tests/test_smoke.py` building it against the bundled
   sample.

**New column convention**
Add the name to the field's `candidates` in `data_fields.py`;
`pick_column` picks the first existing column.
Optional passthrough columns go through the `WORD_OPTIONAL_FIELDS` /
`FIX_OPTIONAL_FIELDS` tables instead.

**New toggle / option / parameter** — go straight to the surface checklist.

## The four surfaces (all mandatory for user-facing features)

1. **Visual UI** — `controls.py` widget with a `global_*` / `single_*` /
   `filter_*` session key, read by `_collect_viz_settings`. Never rename
   existing widget keys — deep-link restore depends on them.
2. **Deep link / Share** — the control's `Setting` in
   `settings_kinds.SETTINGS` (a figure option's derives from
   `figure_fields.FIELDS`; a `Bounded` or `Range` is clamped), read by
   `url_state.apply_url_preset` and written by `_build_share_query`. Without this the Share widget won't
   round-trip it. A plot setting also goes into the settings file
   (🔗 Share → Settings file).
3. **CLI** — a `render` flag in `cli.py` (follow the per-layer `--no-*`
   pattern).
4. **Headless API** — a parameter on the relevant `api.py` builder
   (`plot_scanpath` / `animate_scanpath` / `compare_scanpaths`).
   `figure_defaults.CANONICAL_FIGURE_DEFAULTS` gives every figure option its builders'
   default; add an entry there only when the app opens on another, so
   headless output matches the app.

Every figure option also needs a `code_snippet` emitter, so Share → Code can
reproduce it; `tests/test_render_every_option.py` fails on one it cannot. An
option whose flag is spelled after it and whose value is simple (a switch,
number, colour, choice, column, text or pair of numbers) gets both its `render`
flag and its emitter generated from its `figure_fields` entry: give the entry
its `help` (and `metavar` / `integer`), and place it in the `cli.py` parser
with `_add_field_flag` where its `--help` line belongs (one left out is added
at the end of the visualization group). For a colour, column or text option,
decide what a blank value (`--name ''`) means: the builder gets `''` unless
the option is in `cli._NONE_WHEN_EMPTY` (the option's `None`) or
`cli._DEFAULT_WHEN_EMPTY` (its default); one that needs a check beyond its
field's (a Plotly colour scale, an RGB fill colour) gets its argparse `type`
in `cli._FLAG_TYPES`.

## Close-out checklist (verify each, report each)

- [ ] All four surfaces wired (or explicitly agreed out of scope with the user)
- [ ] Tests added (`tests/`); the tests for what changed pass (`/preflight`
      check 3), and CI runs the whole suite on the PR
- [ ] Seen working on all four surfaces: `/verify` with the option's spelling
      on each (`scripts/verify_change.py --query … --render-args … --api-kwargs …`),
      and a screenshot when it is visible
- [ ] A row in `.claude/skills/verify/feature-map.md`
- [ ] `diff-reviewer` run (`REVIEW.md` from `origin/main`); Important findings fixed
- [ ] `uv run --extra lint ruff check .` + `uv run --extra lint ruff format .`
- [ ] A changelog fragment, `changelog.d/<issue>.<group>.md` (or
      `<slug>.<group>.md` with no issue), one line of plain text — never an edit to `CHANGELOG.md` (`changelog.d/README.md`)
- [ ] Docs page updated if user-visible behavior changed (`docs/`)
- [ ] Issue updated → `Review` (use the `track` skill)

## Gotchas

- The spatial plot must stay on `tabs.render_true_scale_chart` (the cached
  replay on its two halves, `_true_scale_plot_html` + `_render_true_scale_plot`)
  — never switch it to `st.plotly_chart`.
- Verify behavior headlessly with
  `AppTest.from_file("streamlit_app.py")`; the live preview is slow. If a
  code change doesn't show in a running server, restart it — Streamlit
  doesn't reload imported modules, and `st.cache_data` doesn't hash
  transitively-called helpers.
