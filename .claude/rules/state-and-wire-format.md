---
paths:
  - "scanpath_studio/app.py"
  - "scanpath_studio/dataset_setup.py"
  - "scanpath_studio/dataset_registry.py"
  - "scanpath_studio/controls.py"
  - "scanpath_studio/trial_filters_ui.py"
  - "scanpath_studio/rail_form.py"
  - "scanpath_studio/widget_model.py"
  - "scanpath_studio/url_state.py"
  - "scanpath_studio/session_keys.py"
  - "scanpath_studio/plot_config.py"
  - "scanpath_studio/settings_document.py"
  - "scanpath_studio/view_links.py"
  - "scanpath_studio/link_names.py"
  - "scanpath_studio/link_defaults.py"
  - "scanpath_studio/link_defaults.json"
  - "scanpath_studio/settings_kinds.py"
  - "scanpath_studio/persistence.py"
  - "scanpath_studio/presets.py"
  - "scanpath_studio/comparisons_tab.py"
  - "scanpath_studio/corpus_tab.py"
  - "scanpath_studio/analysis_pool.py"
  - "scanpath_studio/tabs.py"
  - "scanpath_studio/rail_settings.py"
  - "scanpath_studio/data_page.py"
  - "scanpath_studio/dataset_editor.py"
  - "scanpath_studio/ui_mode.py"
  - "scanpath_studio/menu.py"
  - "scanpath_studio/fields.py"
  - "scanpath_studio/wizard.py"
  - "scanpath_studio/uploads.py"
  - "scanpath_studio/mapping_ui.py"
  - "scanpath_studio/wizard_shell.py"
  - "scanpath_studio/metadata_editor.py"
  - "scanpath_studio/corpus_overview.py"
  - "scanpath_studio/corpus_navigation.py"
  - "scanpath_studio/publication_ui.py"
  - "scanpath_studio/panel_proof_ui.py"
  - "scanpath_studio/tour.py"
  - "scanpath_studio/widget_model.py"
  - "scanpath_studio/viz_history.py"
  - "tests/test_session_key_contract.py"
  - "tests/test_widget_value_sync.py"
  - "tests/test_wire_golden.py"
  - "scanpath_studio/trial_picker.py"
  - "scanpath_studio/readings.py"
  - "scanpath_studio/export.py"
  - "scanpath_studio/dataset_credit.py"
  - "scanpath_studio/annotations.py"
  - "scanpath_studio/annotations_ui.py"
  - "scanpath_studio/loading.py"
  - "scanpath_studio/styles.py"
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
