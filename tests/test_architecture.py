"""Dependency-boundary tests for the package's modules.

The checks read the source rather than the running interpreter, so they are
fast and name the chain of imports behind a failure: an import statement is
an edge, and what a module loads is the closure of its edges. That is an
approximation — a module-level call into a function that imports, say, is
invisible to it — so one subprocess confirms it for the Streamlit-free
modules against a real import.
"""

from __future__ import annotations

import ast
import functools
import subprocess
import sys
from collections import deque
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parents[1] / "scanpath_studio"
MODULES = frozenset(path.stem for path in PACKAGE.glob("*.py"))

#: The edge to Streamlit, in the graphs below.
STREAMLIT = "<streamlit>"


def _imported_names(node: ast.Import | ast.ImportFrom) -> list[str]:
    """The dotted names an import statement binds, package-relative ones
    spelled in full."""
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    base = node.module or ""
    if node.level == 1:
        base = f"scanpath_studio.{base}".rstrip(".")
    return [base, *(f"{base}.{alias.name}" for alias in node.names)]


@functools.cache
def _lazy_package_names() -> dict[str, frozenset[str]]:
    """The modules the package's ``__getattr__`` imports to serve a name:
    ``from scanpath_studio import ExportOptions`` loads `api` and `export`."""
    import scanpath_studio as package

    served = {"__version__": frozenset({"build_info"})}
    for names, modules in (
        (package._API_EXPORTS, {"api"}),
        (package._DATASET_EXPORTS, {"datasets"}),
        (package._BUNDLE_EXPORTS, {"api", "export"}),
    ):
        served.update(dict.fromkeys(names, frozenset(modules)))
    return served


def _edges(names: list[str]) -> set[str]:
    modules = set()
    for name in names:
        parts = name.split(".")
        if parts[0] == "scanpath_studio" and len(parts) > 1:
            if parts[1] in MODULES:
                modules.add(parts[1])
            else:
                modules |= _lazy_package_names().get(parts[1], frozenset())
        elif parts[0] == "streamlit" or parts[0].startswith("streamlit_"):
            modules.add(STREAMLIT)
    return modules


def _package_imports(source: str) -> set[str]:
    """Direct imports of this package's modules, including function-local imports."""
    return {
        module
        for node in ast.walk(ast.parse(source))
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for module in _edges(_imported_names(node))
    } - {STREAMLIT}


def _is_type_checking(test: ast.expr) -> bool:
    """``TYPE_CHECKING`` or ``typing.TYPE_CHECKING``: a block only a type
    checker runs."""
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
        isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
    )


def _blocks(node: ast.stmt) -> list[list[ast.stmt]]:
    """The statement blocks nested in a statement: an `if`'s or `try`'s
    branches, a `with`'s or class's body, each `match` case."""
    blocks = [
        inner
        for name in ("body", "orelse", "finalbody")
        if isinstance(inner := getattr(node, name, None), list)
    ]
    blocks += [handler.body for handler in getattr(node, "handlers", ())]
    if isinstance(node, ast.Match):
        blocks += [case.body for case in node.cases]
    return blocks


def _import_time_imports(source: str) -> set[str]:
    """The package modules and Streamlit a module loads when it is imported:
    its body's imports, including those under `if`, `try`, `with`, `match`
    and in class bodies, but not those inside a function or under
    `if TYPE_CHECKING`."""
    found: set[str] = set()

    def visit(statements: list[ast.stmt]) -> None:
        for node in statements:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if isinstance(node, ast.If) and _is_type_checking(node.test):
                visit(node.orelse)
                continue
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                found.update(_edges(_imported_names(node)))
            for block in _blocks(node):
                visit(block)

    visit(ast.parse(source).body)
    return found


@functools.cache
def _import_graph() -> dict[str, frozenset[str]]:
    """Each module's import-time edges. Importing any module runs the
    package's `__init__` first, so every module also has that edge."""
    return {
        module: frozenset(
            _import_time_imports((PACKAGE / f"{module}.py").read_text("utf-8"))
            | {"__init__"}
        )
        - {module}
        for module in MODULES
    }


def _path(start: str, goal: str) -> list[str] | None:
    """The shortest chain of import-time edges from one module to another."""
    previous: dict[str, str | None] = {start: None}
    queue = deque([start])
    graph = _import_graph()
    while queue:
        here = queue.popleft()
        if here == goal:
            chain: list[str] = []
            step: str | None = here
            while step is not None:
                chain.append(step)
                step = previous[step]
            return chain[::-1]
        for there in graph.get(here, ()):
            if there not in previous:
                previous[there] = here
                queue.append(there)
    return None


@pytest.mark.parametrize(
    "source",
    [
        "from .datasets import load_potec",
        "from . import datasets as ds",
        "from scanpath_studio import datasets",
        "import scanpath_studio.datasets as ds",
        "from scanpath_studio.datasets import load_potec",
    ],
)
def test_package_import_spellings(source):
    assert _package_imports(source) == {"datasets"}


@pytest.mark.parametrize(
    ("module", "forbidden"),
    [
        ("caller_frames", {"api", "app", "cli", "controls", "tabs"}),
        ("code_snippet", {"api", "app", "controls", "tabs"}),
        ("compared_readings", {"api", "app", "cli", "controls", "tabs"}),
        ("data", {"datasets"}),
        ("measures", {"preprocessing"}),
        ("dataset_overview", {"controls", "tabs"}),
        ("dataset_registry", {"app", "controls", "tabs", "url_state", "wizard"}),
        (
            "dataset_setup",
            {"app", "controls", "dataset_editor", "tabs", "url_state", "wizard"},
        ),
        ("figure_defaults", {"api", "app", "controls", "tabs"}),
        (
            "mapping_ui",
            {"app", "controls", "dataset_editor", "tabs", "url_state", "wizard"},
        ),
        ("metadata_editor", {"app", "tabs", "wizard"}),
        ("rail_settings", {"app", "controls", "tabs"}),
        ("rail_form", {"app", "controls", "mapping_ui", "tabs", "url_state", "wizard"}),
        ("readings", {"trial_picker"}),
        ("saved_view", {"api", "app", "controls", "tabs"}),
        ("settings_kinds", {"tabs", "controls"}),
        ("uploads", {"app", "controls", "dataset_editor", "tabs", "wizard"}),
        (
            "trial_filters_ui",
            {"app", "controls", "corpus_tab", "tabs", "url_state", "wizard"},
        ),
        ("view_links", {"app"}),
        ("wizard", {"tabs"}),
    ],
)
def test_module_dependencies_are_one_way(module, forbidden):
    imports = _package_imports((PACKAGE / f"{module}.py").read_text(encoding="utf-8"))
    assert imports.isdisjoint(forbidden), f"{module} imports {imports & forbidden}"


# The same edges through any chain of modules, when the module is imported.
# `wizard` is held to the direct edge alone: it imports `app`, which imports
# `tabs`.
@pytest.mark.parametrize(
    ("module", "forbidden"),
    [
        ("caller_frames", {"api", "app", "cli", "controls", "tabs"}),
        ("code_snippet", {"api", "app", "cli", "controls", "tabs"}),
        ("compared_readings", {"api", "app", "cli", "controls", "tabs"}),
        ("data", {"datasets"}),
        ("measures", {"preprocessing"}),
        ("dataset_overview", {"controls", "tabs"}),
        ("dataset_registry", {"app", "controls", "tabs", "url_state", "wizard"}),
        (
            "dataset_setup",
            {"app", "controls", "dataset_editor", "tabs", "url_state", "wizard"},
        ),
        ("figure_defaults", {"api", "app", "cli", "controls", "plots", "tabs"}),
        (
            "mapping_ui",
            {"app", "controls", "dataset_editor", "tabs", "url_state", "wizard"},
        ),
        ("metadata_editor", {"app", "tabs", "wizard"}),
        ("rail_settings", {"app", "controls", "tabs"}),
        ("rail_form", {"app", "controls", "mapping_ui", "tabs", "url_state", "wizard"}),
        ("saved_view", {"api", "app", "cli", "controls", "tabs"}),
        ("settings_kinds", {"tabs", "controls"}),
        ("uploads", {"app", "controls", "dataset_editor", "tabs", "wizard"}),
        (
            "trial_filters_ui",
            {"app", "controls", "corpus_tab", "tabs", "url_state", "wizard"},
        ),
    ],
)
def test_module_dependencies_stay_one_way_through_other_modules(module, forbidden):
    chains = [chain for target in forbidden if (chain := _path(module, target))]
    assert not chains, "importing it loads: " + "; ".join(
        " → ".join(chain) for chain in chains
    )


#: The modules that import without Streamlit, so the CLI, the API's pure
#: parts, scripts and tests can use them with no UI runtime. A module joins
#: the list when it gets there and leaves it only by decision.
STREAMLIT_FREE = frozenset(
    {
        "__main__",
        "aggregation",
        "alignment",
        "analysis_recipe",
        "animation_export",
        "annotations",
        "api",
        "atomic_write",
        "authoring",
        "build_info",
        "bulk_renderer",
        "caller_frames",
        "chart_axes",
        "citation",
        "cli",
        "code_snippet",
        "cohort_audit",
        "column_names",
        "compared_readings",
        "computations",
        "constants",
        "corpus_figures",
        "data",
        "data_fields",
        "data_health",
        "dataset_credit",
        "dataset_identity",
        "dataset_overview",
        "dataset_store",
        "dataset_table",
        "datasets",
        "documents",
        "experimental_setup",
        "export",
        "export_archive",
        "export_dictionary",
        "export_formats",
        "export_png",
        "export_retry",
        "export_status",
        "example_study",
        "eyelink",
        "fields",
        "figure_defaults",
        "figure_fields",
        "figure_mode",
        "figure_output",
        "figure_style",
        "file_citation",
        "file_lock",
        "fixation_source",
        "icons",
        "illustration",
        "js_assets",
        "keyword_check",
        "lazy_streamlit",
        "link_names",
        "measures",
        "metadata",
        "model_scanpaths",
        "multipart",
        "onestop_shard",
        "panel_proof",
        "persistence",
        "plot_config",
        "plots",
        "preprocessing",
        "presets",
        "progress",
        "publication",
        "rail_settings",
        "readings",
        "replay_frames",
        "sample_store",
        "saved_view",
        "session_keys",
        "settings_document",
        "settings_kinds",
        "similarity",
        "source_tables",
        "study_checks",
        "styles",
        "synthetic",
        "trial_filters",
        "ui_mode",
        "update_sample_data",
        "updates",
        "upload_ui",
        "view_links",
        "view_request",
        "viz_history",
        "wizard_shell",
    }
)


def test_streamlit_free_modules_import_no_streamlit():
    assert STREAMLIT_FREE <= MODULES, f"no such module: {STREAMLIT_FREE - MODULES}"
    chains = {
        module: chain
        for module in sorted(STREAMLIT_FREE)
        if (chain := _path(module, STREAMLIT))
    }
    assert not chains, "\n".join(
        f"{module} now loads Streamlit: {' → '.join(chain)}"
        for module, chain in chains.items()
    )


def test_every_streamlit_free_module_is_listed():
    free = {
        module for module in MODULES - {"__init__"} if _path(module, STREAMLIT) is None
    }
    assert free - STREAMLIT_FREE == set(), (
        "these import without Streamlit; add them to STREAMLIT_FREE"
    )


def test_the_listed_modules_import_without_streamlit_for_real():
    """The source graph's verdict, confirmed by importing them one after
    another in one interpreter: the first after which Streamlit is loaded is
    the one that loads it."""
    script = (
        "import importlib, sys\n"
        f"for name in {sorted(STREAMLIT_FREE & MODULES)!r}:\n"
        "    importlib.import_module(f'scanpath_studio.{name}')\n"
        "    if any(m.partition('.')[0].startswith('streamlit') for m in sys.modules):\n"
        "        print(name)\n"
        "        break\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        check=False,
        cwd=PACKAGE.parent,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    culprit = result.stdout.strip()
    assert not culprit, f"importing {culprit} loads Streamlit"


def test_a_script_draws_a_scanpath_without_streamlit():
    """The public API's everyday path loads no Streamlit at all, so a script
    pays nothing for it. A lazy import inside a call would pass the import
    checks above, and a caller that catches the failed import would hide it
    from the exit code: every attempt is printed."""
    script = (
        "import sys\n"
        "class NoStreamlit:\n"
        "    def find_spec(self, name, path=None, target=None):\n"
        "        if name.partition('.')[0] == 'streamlit':\n"
        "            print(name)\n"
        "            raise ImportError(name)\n"
        "sys.meta_path.insert(0, NoStreamlit())\n"
        "import scanpath_studio as sps\n"
        "words, fixations = sps.load_sample_data()\n"
        "first = sps.list_trials(words, fixations).iloc[0]\n"
        "participant, trial = first.iloc[0], first.iloc[1]\n"
        "sps.plot_scanpath(words, fixations, participant=participant, trial=trial,"
        " show_heatmap=True)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        check=False,
        cwd=PACKAGE.parent,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    assert not result.stdout.strip(), f"the call tried to import {result.stdout}"


def _is_private(name: str) -> bool:
    return name.startswith("_") and not name.startswith("__")


def _module_aliases(tree: ast.Module) -> dict[str, str]:
    """The names a module binds to the package or one of its modules, and
    the dotted name each stands for: ``a`` → ``scanpath_studio.app``."""
    aliases: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] != "scanpath_studio":
                    continue
                if alias.asname:
                    aliases[alias.asname] = alias.name
                else:
                    aliases["scanpath_studio"] = "scanpath_studio"
        elif (
            isinstance(node, ast.ImportFrom)
            and _imported_names(node)[0] == "scanpath_studio"
        ):
            for alias in node.names:
                if alias.name in MODULES:
                    aliases[alias.asname or alias.name] = (
                        f"scanpath_studio.{alias.name}"
                    )
    return aliases


def _dotted(node: ast.expr) -> list[str] | None:
    """``a.b.c`` as its parts, or None for anything but a chain of names."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    return [node.id, *reversed(parts)]


def _private_owner(dotted: list[str]) -> tuple[str, str] | None:
    """``(owner, name)`` when a resolved ``scanpath_studio…`` name is a
    module's underscore name — the package's own counts as ``__init__``."""
    if dotted[0] != "scanpath_studio" or len(dotted) < 2:
        return None
    if dotted[1] in MODULES:
        if len(dotted) > 2 and _is_private(dotted[2]):
            return dotted[1], dotted[2]
        return None
    return ("__init__", dotted[1]) if _is_private(dotted[1]) else None


def _resolved(node: ast.expr, aliases: dict[str, str]) -> list[str] | None:
    parts = _dotted(node)
    if parts is None or parts[0] not in aliases:
        return None
    return [*aliases[parts[0]].split("."), *parts[1:]]


def _private_references(source: str) -> set[tuple[str, str]]:
    """The other package modules' underscore names a module uses, as
    ``(owner, name)``: imported by name, read off an imported module or the
    package, or fetched with ``getattr`` and a literal name."""
    tree = ast.parse(source)
    aliases = _module_aliases(tree)
    found: set[tuple[str, str]] = set()
    for node in ast.walk(tree):
        reached: list[str] | None = None
        if isinstance(node, ast.ImportFrom):
            base = _imported_names(node)[0].split(".")
            for alias in node.names:
                if owner := _private_owner([*base, alias.name]):
                    found.add(owner)
        elif isinstance(node, ast.Attribute):
            reached = _resolved(node, aliases)
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "getattr"
            and len(node.args) >= 2
            and isinstance(name := node.args[1], ast.Constant)
            and isinstance(name.value, str)
            and (target := _resolved(node.args[0], aliases))
        ):
            reached = [*target, name.value]
        if reached and (owner := _private_owner(reached)):
            found.add(owner)
    return found


#: Underscore names one module reaches into another for, by ``(user, owner)``.
#: Debt: a name used across modules is that module's interface, so it either
#: loses its underscore or the caller stops needing it. The list only shrinks,
#: except that renaming a listed name renames its entry.
PRIVATE_REFERENCES: dict[tuple[str, str], set[str]] = {
    ("alignment", "model_scanpaths"): {"_ordered_word_rows"},
    ("analysis_recipe", "api"): {"_as_dataframe"},
    ("animation_export", "plots"): {"_CONTROLS_MARGIN_PX"},
    ("annotations_ui", "constants"): {"_VIEW_SCANPATH"},
    ("api", "annotations"): {"_json_document"},
    ("api", "eyelink"): {"_require_enabled"},
    ("api", "plots"): {"_resolve_trial_display_name"},
    ("app", "constants"): {"_VIEW_CORPUS", "_VIEW_SCANPATH"},
    ("app", "controls"): {"_pin", "_shadow_key_missing"},
    ("app", "debug_log"): {"_debug_dialog"},
    ("app", "feedback"): {"_feedback_dialog"},
    ("app", "dataset_editor"): {
        "_EDITOR_KEY_NOISE",
        "_REMAP_DIRTY_KEY",
        "_TABLE_LABELS",
        "_render_column_mapping_section",
    },
    ("app", "url_state"): {
        "_apply_pending_trial_selection",
        "_apply_uploaded_plot_config",
        "_apply_url_preset",
        "_apply_url_trial_selection",
        "_go_data",
        "_go_scanpath",
        "_render_share_body",
    },
    ("app", "wizard"): {
        "_FOOTER_ROW_W",
        "_META_ROW_W",
        "_new_dataset_token",
        "_remove_dataset",
        "_safe_dataset_name",
    },
    ("authoring_component", "plots"): {"_compute_marker_sizes"},
    ("cli", "api"): {
        "_BundleFailureWarning",
        "_health_findings",
        "_recorded_screen",
        "_render_parent_trial",
    },
    ("cli", "eyelink"): {"_require_enabled"},
    ("cli", "plots"): {"_png_pixel_size"},
    ("code_snippet", "citation"): {"_release"},
    ("code_snippet", "plots"): {"_comparison_scanpath_style", "_legend_is_moved"},
    ("comparisons_tab", "alignment"): {"_line_centers"},
    ("comparisons_tab", "tabs"): {"_figure_alt"},
    ("comparisons_tab", "url_state"): {"_warn_invalid_link_param"},
    ("corpus_tab", "app"): {"_open_mapping_editor"},
    ("corpus_tab", "dataset_editor"): {"_active_stored_dataset"},
    ("corpus_tab", "tabs"): {"_figure_alt"},
    ("corpus_tab", "url_state"): {"_go_data"},
    ("controls", "plots"): {"_compute_axis_ranges"},
    ("data_source", "app"): {"_render_authoring_source"},
    ("data_source", "datasets"): {"_normalize_potec"},
    ("data_source", "wizard"): {"_UploadResult", "_render_data_setup"},
    ("dataset_editor", "mapping_ui"): {"_HIDDEN_MAPPING_KEYS"},
    ("dataset_editor", "wizard"): {
        "_FIX_GEOMETRY_FIELDS",
        "_FOOTER_ROW_W",
        "_MAP_ROW_W",
        "_META_ROW_W",
        "_WORD_GEOMETRY_FIELDS",
        "_c_estimate_canvas",
        "_geometry_key",
        "_wizard_setup_step",
    },
    ("dataset_registry", "datasets"): {"_onestop_report_path"},
    ("export", "plots"): {"_plotly_literal"},
    ("export_retry", "export"): {"_write_inventory"},
    ("loading", "plots"): {"_fit_display_size"},
    ("menu", "constants"): {"_VIEW_CORPUS", "_VIEW_SCANPATH"},
    ("similarity", "measures"): {"_assign_word_ids_single"},
    ("tabs", "controls"): {"_collect_compare_styles", "_numeric_slider"},
    ("tabs", "plots"): {"_discard_flagged_fixations", "_maybe_add_duration_key"},
    ("tour", "constants"): {"_VIEW_CORPUS", "_VIEW_SCANPATH"},
    ("update_sample_data", "datasets"): {"_ONESTOP_PARTS", "_onestop_parts_as_screens"},
    ("url_state", "constants"): {"_VIEW_SCANPATH"},
    ("url_state", "plots"): {"_legend_is_moved"},
    ("view_links", "plots"): {"_legend_is_moved"},
    ("view_links", "url_state"): {
        "_SHAREABLE_SOURCES",
        "_legend_state",
        "_shown_link_value",
    },
    ("wizard", "app"): {"_EDITOR_SNAPSHOT_KEY", "_close_dataset_editor"},
    ("wizard", "url_state"): {"_seed_column_mapping"},
    ("wizard_watch", "wizard"): {"_default_dataset_name"},
}


@functools.cache
def _private_reference_table() -> dict[tuple[str, str], set[str]]:
    table: dict[tuple[str, str], set[str]] = {}
    for module in sorted(MODULES):
        source = (PACKAGE / f"{module}.py").read_text("utf-8")
        for owner, name in _private_references(source):
            if owner != module:
                table.setdefault((module, owner), set()).add(name)
    return table


def test_no_new_reach_into_another_modules_private_names():
    found = _private_reference_table()
    new = {
        pair: sorted(names - PRIVATE_REFERENCES.get(pair, set()))
        for pair, names in found.items()
        if names - PRIVATE_REFERENCES.get(pair, set())
    }
    assert not new, (
        "uses another module's underscore name (make it public, or don't "
        f"reach for it): {new}"
    )


def test_the_private_reference_list_only_names_what_is_still_used():
    found = _private_reference_table()
    stale = {
        pair: sorted(names - found.get(pair, set()))
        for pair, names in PRIVATE_REFERENCES.items()
        if names - found.get(pair, set())
    }
    assert not stale, f"no longer used; delete from PRIVATE_REFERENCES: {stale}"


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("from .app import _x", {("app", "_x")}),
        ("from . import app as a\na._y", {("app", "_y")}),
        ("import scanpath_studio.app as a\na._y", {("app", "_y")}),
        ("from . import app\napp.__name__", set()),
        ("from .app import x", set()),
        ("import scanpath_studio.app\nscanpath_studio.app._y", {("app", "_y")}),
        ("import scanpath_studio as sps\nsps.app._y", {("app", "_y")}),
        ("import scanpath_studio as sps\nsps._HELD", {("__init__", "_HELD")}),
        ("from scanpath_studio import _HELD", {("__init__", "_HELD")}),
        ("from . import app\ngetattr(app, '_y')", {("app", "_y")}),
        ("from . import app\ngetattr(app, 'y')", set()),
    ],
)
def test_private_reference_spellings(source, expected):
    assert _private_references(source) == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("import streamlit as st", {STREAMLIT}),
        ("def f():\n    import streamlit", set()),
        (
            "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from .app import x",
            set(),
        ),
        ("try:\n    from .app import x\nexcept ImportError:\n    pass", {"app"}),
        ("class C:\n    from .data import y", {"data"}),
        ("if not TYPE_CHECKING:\n    from .app import x", {"app"}),
        ("match x:\n    case 1:\n        from .app import y", {"app"}),
        ("import streamlit_sortables", {STREAMLIT}),
        ("from . import ExportOptions", {"api", "export"}),
        ("from . import __version__", {"build_info"}),
    ],
)
def test_import_time_spellings(source, expected):
    assert _import_time_imports(source) == expected


def test_every_lazy_package_name_is_mapped_to_its_module():
    """A name the package serves through ``__getattr__`` is an edge to the
    module that serves it, so each must be in `_lazy_package_names`."""
    import scanpath_studio as package

    defined = set(vars(package))
    assert set(package.__all__) - defined <= _lazy_package_names().keys()


def test_offscreen_page_twins_are_actually_hidden():
    """Every off-screen page copy carries its own `display: none` rule.

    The 🗂️ Data page renders on *every* run and is hidden by key when it is not
    the active view — the widgets inside are gates whose keys Streamlit drops if
    they do not render. That makes the hiding load-bearing and its failure
    silent: a stylesheet does not raise, so a selector that stops matching —
    say, one left dangling on a comma and folded into the next rule's selector
    list — just puts a whole page on top of every screen.

    Data is the only such page: ❓ Help's entries open dialogs, and a popover
    needs no twin because a popover body executes every run by itself.
    """
    import re

    from scanpath_studio.constants import DATA_PAGE_OFFSCREEN_KEY

    css = (PACKAGE / "styles.py").read_text(encoding="utf-8")
    for key in (DATA_PAGE_OFFSCREEN_KEY,):
        pattern = rf"\.st-key-{re.escape(key)}\s*\{{[^}}]*display:\s*none"
        assert re.search(pattern, css), (
            f"`.st-key-{key}` has no `display: none` rule of its own — the "
            "hidden page copy will render on every view."
        )


#: Modules that read true/false *data cells* (a column of a user's table, an
#: annotations CSV), whose spellings are the data's, not the switch
#: vocabulary's, and Streamlit's own ``embed`` param.
_OWN_TRUE_FALSE_SPELLINGS = {
    "aggregation.py",
    "annotations.py",
    "data.py",
    "easter_egg.py",
    "tabs.py",
}


def test_every_on_off_switch_reads_the_one_vocabulary():
    """An environment variable, link param or CLI value that is on or off is
    read through `constants.parse_switch`, so a literal set of on/off
    spellings anywhere else is a second vocabulary in the making."""
    found = []
    for path in sorted(PACKAGE.rglob("*.py")):
        if path.name == "constants.py" or path.name in _OWN_TRUE_FALSE_SPELLINGS:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, (ast.Set, ast.Tuple, ast.List)):
                continue
            words = {
                e.value.strip().lower()
                for e in node.elts
                if isinstance(e, ast.Constant) and isinstance(e.value, str)
            }
            if words & {"true", "false", "yes", "no"} and words & {
                "1",
                "0",
                "on",
                "off",
            }:
                found.append(f"{path.relative_to(PACKAGE)}:{node.lineno}")
    assert not found, f"use constants.parse_switch / env_switch instead: {found}"


def test_the_desktop_launcher_reads_the_apps_on_spellings(monkeypatch):
    """The launcher keeps its own copy of the on spellings (it imports only
    the standard library before it starts the app); the copy must match."""
    from desktop import launcher
    from scanpath_studio.constants import SWITCH_OFF, SWITCH_ON

    for word in sorted(SWITCH_ON | SWITCH_OFF | {"", "maybe"}):
        monkeypatch.setenv("SCANPATH_DESKTOP_NO_BROWSER", f" {word.upper()} ")
        assert launcher._env_flag("SCANPATH_DESKTOP_NO_BROWSER") is (
            word in SWITCH_ON
        ), word
