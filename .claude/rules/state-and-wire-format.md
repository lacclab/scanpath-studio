---
paths:
  - "scanpath_studio/ui/app.py"
  - "scanpath_studio/ui/dataset_setup.py"
  - "scanpath_studio/ui/dataset_registry.py"
  - "scanpath_studio/ui/controls.py"
  - "scanpath_studio/ui/trial_filters_ui.py"
  - "scanpath_studio/ui/rail_form.py"
  - "scanpath_studio/ui/widget_model.py"
  - "scanpath_studio/ui/url_state.py"
  - "scanpath_studio/shared/session_keys.py"
  - "scanpath_studio/figures/plot_config.py"
  - "scanpath_studio/figures/settings_document.py"
  - "scanpath_studio/figures/view_links.py"
  - "scanpath_studio/shared/link_names.py"
  - "scanpath_studio/figures/link_defaults.py"
  - "scanpath_studio/figures/link_defaults.json"
  - "scanpath_studio/figures/settings_kinds.py"
  - "scanpath_studio/dataio/persistence.py"
  - "scanpath_studio/figures/presets.py"
  - "scanpath_studio/ui/comparisons_tab.py"
  - "scanpath_studio/ui/corpus_tab.py"
  - "scanpath_studio/ui/analysis_pool.py"
  - "scanpath_studio/ui/tabs.py"
  - "scanpath_studio/figures/rail_settings.py"
  - "scanpath_studio/ui/data_page.py"
  - "scanpath_studio/ui/dataset_editor.py"
  - "scanpath_studio/ui/ui_mode.py"
  - "scanpath_studio/ui/menu.py"
  - "scanpath_studio/ui/fields.py"
  - "scanpath_studio/ui/wizard.py"
  - "scanpath_studio/ui/uploads.py"
  - "scanpath_studio/ui/mapping_ui.py"
  - "scanpath_studio/ui/wizard_shell.py"
  - "scanpath_studio/ui/metadata_editor.py"
  - "scanpath_studio/ui/corpus_overview.py"
  - "scanpath_studio/ui/corpus_navigation.py"
  - "scanpath_studio/ui/publication_ui.py"
  - "scanpath_studio/ui/panel_proof_ui.py"
  - "scanpath_studio/ui/tour.py"
  - "scanpath_studio/ui/widget_model.py"
  - "scanpath_studio/ui/viz_history.py"
  - "tests/test_session_key_contract.py"
  - "tests/test_widget_value_sync.py"
  - "tests/test_wire_golden.py"
  - "scanpath_studio/ui/trial_picker.py"
  - "scanpath_studio/dataio/readings.py"
  - "scanpath_studio/figures/export.py"
  - "scanpath_studio/dataio/dataset_credit.py"
  - "scanpath_studio/dataio/annotations.py"
  - "scanpath_studio/ui/annotations_ui.py"
  - "scanpath_studio/ui/loading.py"
  - "scanpath_studio/ui/styles.py"
---

# State and the wire format

- **Widget keys, URL params and settings keys are a wire format.** Deep-link
  presets are applied before widgets render (`app.py`); renaming one breaks
  links and files already in users' hands (`tests/test_session_key_contract.py`).
  Links and settings files decode by their released names; a renamed session
  key also goes in `session_keys.LEGACY_SESSION_KEYS`, which the recovery cache
  (`persistence._restorable_session`) and design import (`presets.read_designs`)
  apply.
  A settings-file shape change bumps `session_keys.PLOT_CONFIG_SCHEMA_VERSION`
  and registers a migration in `settings_document.MIGRATIONS`.
- **Changing a default setting adds a version of the link defaults.** Share
  leaves out settings at their default and writes `defaults=N`; the reader fills
  them in from version N in `link_defaults.json`. That covers the palettes, a
  comparison's styles, the assumed setup and the trial summary's fields. Run
  `scripts/capture_golden.py --link-defaults` after changing one, and never edit
  a version that is on main (`tests/test_link_defaults.py`).
- A plain model key survives while its control is unmounted. Seed the control
  from the model and commit edits in its callback, whether it is drawn every
  run or only while its menu is open. `widget_model.ModelMenu` keeps delayed
  input from a previous selection or column vocabulary out of the model. See
  `tests/test_popover_echo.py`.
- **A rail menu opens with its rows already drawn.** In Full, a layer or
  figure menu draws its first rows on every run (`controls._menu_drawn`). Its
  heavy detail sections, built with `detail_section(track=True)`, draw while
  the menu is open or the section is expanded (`controls._details_drawn`).
  Gate a menu's first rows on whether it is open and the menu fills in a
  rerun after it opens.
- **Keep saved settings in plain session keys.** Use `widget_model.edit_model` or
  `ModelMenu.draw` for their controls. A panel can close and reopen with its saved
  value, and late browser input cannot overwrite a restored setting
  (`tests/test_widget_value_sync.py`).
- **Never pass `value=` / `index=` to a gated (disabled) widget**; disabling
  must not rewrite what a link or saved file carries.
- **Grey a setting that has no effect right now, never leave it out**, so a
  reader sees every option before turning anything on. Its help says why it is
  grey, unless it shares the row of the tick box it hangs on, as such a setting
  should (`Form.check(split=…)`). Folding rare settings into a disclosure is fine.
- **Anything drawn only sometimes above a view goes in a container drawn every
  run.** Streamlit matches elements by position, so one more or fewer above
  `sps_view` redraws the whole view. `st.dialog`, a bare `st.toast` and
  `@st.fragment` are safe; a bare `st.warning`, `st.markdown` or iframe is not.
- **Essentials and Full draw the same widgets.** Essentials is `SIMPLE` /
  `simple_only` in code, Full is `ADVANCED` / `advanced_only`. Mode-only UI
  goes in a `ui_mode.advanced_only(host, name)` (or `simple_only`) container,
  one per item, hidden by `ui_mode.mode_css`; never skip rendering a widget by
  mode. The subtab list is one structural difference. The other is a closed
  rail menu, which Full draws and Essentials (where the editor is hidden) does
  not: its controls are `ModelMenu` / `edit_model` ones, so their values live
  in model keys either way. `?ui=` is read on a session's first run; Share
  never writes it.
- **Never give `st.select_slider` a single option** — the browser throws and
  blanks the tab, invisibly to AppTest.
- **Code changes not showing? Restart the server** (CONTRIBUTING → *If a code
  change doesn't show up*).

The checklist form of these rules — the diff that triggers each, the check, and
the bug behind it — is in [`REVIEW.md`](../../REVIEW.md).
