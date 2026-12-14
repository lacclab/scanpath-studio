# REVIEW.md — what to check, triggered by the diff

The reviewer's checklist for this repo. Each item has a **trigger** you can read
off a diff, the **check** to make when it fires, and **why** — the bug or PR it
came from. Check only the items whose trigger matches; a typical change fires
a handful. The `diff-reviewer` agent reads this file **from `origin/main`**, so a
change can't weaken the checks that judge it. Edit it in a PR of its own.

Report each finding as **Important** (breaks something a user has or does),
**Nit**, or **Pre-existing** (it was there before this diff, so it isn't the
author's to fix here). Say which item fired and why it matters.

## Adding an item

An item earns its place when the same mistake shows up in **two or more PRs**
(review comments, reverts, fix commits) **and** its trigger can be read off a
diff. Cite them. Delete an item when its check moves into a test — a test is
cheaper than a reviewer and never forgets.

## State and the wire format

1. **Trigger:** a `global_*` / `single_*` / `filter_*` / `cmp*` key, a URL param
   or a settings-file key is renamed or removed.
   **Check:** old links and saved files still restore — an alias, a migration,
   or a `changed`/`removed` changelog fragment that says what breaks.
   `tests/test_session_key_contract.py` updated on purpose, not to make it pass.
   **Why:** released share links and settings files are in users' hands.
2. **Trigger:** the settings file's shape changes (`plot_config.py`, a section
   or key in `url_state._restore_plot_config`).
   **Check:** `PLOT_CONFIG_SCHEMA_VERSION` bumped, a migration registered, and the
   migration leaves an annotations-only file without plot sections.
   **Why:** BUG-73 (an annotations backup reset the figure); v6→v7, v7→v8.
3. **Trigger:** code writes a widget key that lives inside a popover, or a
   popover widget gains an `on_change` while its key is also written
   elsewhere.
   **Check:** the widget edits a plain session value (`widget_model.edit_model`)
   or derives its display with `controls.shadow_widget_key`. Check that delayed
   input from its previous widget cannot change the restored value. `tests/test_popover_writes.py` catches
   plain assignments whose key the source names. Writes through a helper
   (`url_state._RestoreContext.put`), loops over keys, and callbacks are
   still this item's.
   **Why:** #485 / #522 (a layer switch flipped back after a design preset).
4. **Trigger:** a new `st.*` element drawn *conditionally* above `sps_view`
   (a warning, markdown, an iframe).
   **Check:** it sits inside a container drawn every run.
   **Why:** an element more or fewer shifts every later element's position, and
   Streamlit redraws the whole view from nothing.
5. **Trigger:** a widget is skipped by `ui_mode` (an `if mode == …:` around a
   widget).
   **Check:** it renders in both modes and is hidden by CSS
   (`advanced_only` / `simple_only`) instead.
   **Why:** a widget not drawn loses its value.
6. **Trigger:** a new `st.select_slider`.
   **Check:** guarded against a single option.
   **Why:** the browser slider throws and blanks the tab; AppTest can't see it.

## Data

7. **Trigger:** a `merge`, `.map(dict)` or lookup keyed on `word_id` or another
   id that can be missing.
   **Check:** missing keys are dropped first.
   **Why:** pandas joins NaN to NaN; #416, #523.
8. **Trigger:** a string column built from mixed values, a `None` sentinel, or
   `astype(str)` on an id.
   **Check:** correct under pandas 3 (string inference turns `None` into NaN);
   ids go through `data.stable_id`.
   **Why:** BUG-36, BUG-53, BUG-60, #524 — each passed locally on pandas 2.
9. **Trigger:** a trial filter or condition applied to one table's rows.
   **Check:** it decides readings `(participant_id, trial_id)` and applies to
   every table, raw gaze included.
10. **Trigger:** code that rewrites a `_datasets[name]` entry.
    **Check:** `column_names` is carried along.
    **Why:** the user's own column names vanish from every surface otherwise.
11. **Trigger:** a metadata table touched outside `metadata.py`.
    **Check:** it is never broadcast onto the word/fixation frames; it stays with
    its dataset (`metadata.activate_dataset`).
    **Why:** DATA-47, #380.

## Performance

12. **Trigger:** a new fingerprint, or a new large frame built every rerun.
    **Check:** the frame is hashed in full or named by its source
    (`data.frame_fingerprint`, `data.stamp_source`), never sampled.
    **Why:** BUG-103 / #314 (sampled keys served stale results); #342.
13. **Trigger:** a step that narrows a pool every rerun: a filter on the
    app's trial pool (`app._AppRun._filter`, `app._annotation_scoped`) or
    B's (`tabs._narrow_secondary`).
    **Check:** its result is kept in a `frame_cache` slot (as
    `data.select_trials_cached` and `data.filter_to_keys_cached` keep theirs),
    the slot is emptied once the filter is off, and a
    `tests/test_rerun_work.py` case turns that filter on.
    **Why:** #586 — the annotation filter, the trial-metadata filter and B's
    annotation filter each re-filtered the whole dataset on every click.
14. **Trigger:** a new slow step (a loop over trials, a file read, a build).
    **Check:** a `loading.card` with `progress.report()`, not `st.spinner`.

## Figures and export

15. **Trigger:** a new figure option (a parameter on a `make_*` builder or
    `FigureSettings`).
    **Check:** all four surfaces — UI, link / settings file, `render` flag,
    `api.py` keyword, with a `CANONICAL_FIGURE_DEFAULTS` entry when the
    app's default differs from the builder's — plus a `code_snippet` emitter,
    the right `views` on its `figure_fields.FIELDS` entry, and a note in
    `RENDER_PATHS.md` when a builder treats it specially.
    **Why:** `tests/test_render_every_option.py`; the `surface-parity-reviewer`.
16. **Trigger:** a spatial figure rendered outside the Scanpath view's plot
    (Corpus Analysis, a dialog).
    **Check:** through `tabs.render_true_scale_chart`, never `st.plotly_chart`.
17. **Trigger:** a new code path that writes a file for the user.
    **Check:** the citation is stamped into it (`file_citation`).
18. **Trigger:** a use of Kaleido.
    **Check:** under `animation_export.KALEIDO_LOCK`.
    **Why:** #440 (export hung on macOS).

## Compare

19. **Trigger:** code that reads `participant_id` or `dataset` from a frame
    `readings.qualify_for_compare` returned (`compare_meta["words"]`,
    `["fixations"]`, `["raw_gaze"]`, the merged `cmp_*` frames), or passes one
    to a writer or a table.
    **Check:** B's namespaced id (`"<dataset> · <participant>"`) is a label
    inside a figure only — legend and panel names, hover values. Anything that
    names B as an identifier (share link, settings file, snippet, filename,
    chip, title placeholder) takes the raw id: `compare_meta["raw_participant"]`
    in the app, the API's `trial_b`. No table or file is written from those
    frames.
20. **Trigger:** a counterpart for a compared reading (B, C or D) of
    something A has: a `cmp*` key, a `--compare-*` flag, a `ComparedReading`
    or `ReadingFiles` field, a `*_b` / `*_c` / `*_d` keyword.
    **Check:** the compared side carries everything A's does for it — saving
    and restoring, options, mappings and the warnings that go with them. When
    C/D gain what B has, every read of B's version (a gate, a warning, the
    Share → Code recipe) reads C's and D's too.
    **Why:** #428 (B lost on a refresh), #429 (an option only A had), #588 (B's
    filters not cached), #592 (B's mapping and its caveats missing from
    Share → Code), #912 (the snippet's raw-gaze and `--keep-columns` gates
    read only B's tables when C/D came from another dataset).

## Tests and docs

21. **Trigger:** a test changed by adding a `sleep`, a retry, a `skip`, or a
    looser assertion.
    **Check:** the flake's cause is fixed instead — or the test is deleted with
    the reason in the commit message.
22. **Trigger:** a test that checks a rule by scanning the code (an AST walk,
    a spy) or by running every case of something (a matrix, a registry).
    **Check:** a mutation written in the code's most common style fails it, not
    only a hand-picked example; and its expected values come from the inputs or
    stated constants, never from what the code under test produced.
    **Why:** #588 (the `persist_state` scan skipped widgets drawn by helpers),
    #591 (the cache check skipped unannotated parameters), #592 (the shape
    matrix read its expected counts back from the loaded frames).
23. **Trigger:** a comment or docstring added or edited.
    **Check:** it describes the code as it is now — no issue numbers, dates or
    "used to" history.
24. **Trigger:** a user-visible change.
    **Check:** a `changelog.d/` fragment; `CHANGELOG.md` untouched; a
    `feature-map.md` row in `.claude/skills/verify/` when a feature was added.
25. **Trigger:** a function's named parameters folded into
    `**kwargs: Unpack[...]` (or otherwise renamed or removed).
    **Check:** nothing still reads them by name: grep `tests/`, `scripts/` and
    `benchmarks/` for `signature(<function>)` and `.parameters[`; such a probe
    reads the TypedDict's annotations, or calls the function and expects the
    `TypeError` instead.
    **Why:** #925 (`test_column_names` probed `column_mapping_ui`'s
    signature), #929 (`test_apptest` probed `render_trial_filters`' `host`).
26. **Trigger:** code moved out of one `scanpath_studio` module into another.
    **Check:** hand-written module lists in tests name the new module where
    the code now lives (`test_tour`'s `TOUR_SOURCES`, `test_architecture`'s
    one-way lists, `wire_golden`'s faked modules), and patches around the
    moved code (`patch.object(<old>, …)`, `setattr(<old>.st, …)`, spy tuples)
    name the new module, not one the code no longer looks names up in.
    **Why:** the Corpus Analysis move (`TOUR_SOURCES` and `tabs.partial`
    patches went silent), and the trial-filter move (`TOUR_SOURCES`,
    `controls.st` patches).

## Checked by tests, not here

Rules that used to be items, now enforced by a test; no need to check them by
hand.

- A saved setting has its own model key independent of the visible control:
  `tests/test_widget_value_sync.py`.
- A cached function takes its DataFrames `_`-prefixed and draws nothing:
  `tests/test_cache_conventions.py`.
- The Scanpath view draws its figures at true scale: `tests/test_true_scale_path.py`.
- Shapes go into a figure in one assignment: `tests/test_smoke.py`
  (`test_layout_shapes_are_validated_about_once`).
- Every trace of a scanpath or comparison figure is filed under its layer:
  `tests/test_trace_layers.py`.
- A rail control holds the range a link or settings file is held to, and a
  link reads back every value a menu offers: `tests/test_widget_bounds.py`,
  `tests/test_url_garbage.py`.
- ✏️ Edit dataset gives what ➕ Add dataset gives from the same files and
  mapping: `tests/test_properties.py`.
- What a link carries, a settings file carries, and the recovery cache keeps:
  `tests/test_saved_state_contract.py`.
- Released links, settings files and caches still restore:
  `tests/test_wire_golden.py`.
