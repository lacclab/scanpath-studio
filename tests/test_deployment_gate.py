"""The corpus **Data directory** box, and when it is offered.

It takes a free-text path from the browser, stats it, reports the result back
into the page, and — via ⬇ Download — writes into it. On a local run that is a
file picker. On any deployment someone else can reach it is a path-existence
oracle plus an arbitrary-directory write, and the app has no authentication on
any deployment.

Unset, the gate follows the server's bind address — on for a server
listening on loopback only (``scanpath-studio run``, the desktop app), off for
one other machines can reach — and ``SCANPATH_LOCAL_FS`` overrides it either
way. ``SCANPATH_DATA_ROOT`` confines paths to a subtree and is useful either way.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from scanpath_studio.shared.constants import (
    UPLOAD_LIMIT_ENV,
    UPLOAD_MAX_SIZE_MB,
    upload_limit_label,
    upload_limit_mb,
)
from scanpath_studio.ui import app as app_module
from scanpath_studio.ui import dataset_registry
from scanpath_studio.ui.dataset_registry import (
    DATA_ROOT_ENV,
    LOCAL_FS_ENV,
    data_root,
    local_filesystem_enabled,
    pick_directory_dialog,
    resolve_data_dir,
)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv(LOCAL_FS_ENV, raising=False)
    monkeypatch.delenv(DATA_ROOT_ENV, raising=False)


def _gate_app():
    import streamlit as st

    from scanpath_studio.ui.dataset_registry import local_filesystem_enabled

    st.session_state["answer"] = local_filesystem_enabled()


def _serving(monkeypatch, *, loopback: bool) -> None:
    """Pretend to run inside a Streamlit server bound to loopback, or not."""
    monkeypatch.setattr(dataset_registry.runtime, "exists", lambda: True)
    monkeypatch.setattr(dataset_registry, "server_bound_to_loopback", lambda: loopback)


class TestTheGate:
    def test_on_for_a_server_on_loopback(self, monkeypatch):
        """``scanpath-studio run`` and the desktop app keep their path box."""
        _serving(monkeypatch, loopback=True)
        assert local_filesystem_enabled() is True

    def test_off_for_a_server_other_machines_can_reach(self, monkeypatch):
        """A hosted demo is safe without remembering to set anything."""
        _serving(monkeypatch, loopback=False)
        assert local_filesystem_enabled() is False

    def test_on_outside_a_server(self, monkeypatch):
        """The API and the CLI read the user's own paths."""
        monkeypatch.setattr(dataset_registry.runtime, "exists", lambda: False)
        assert local_filesystem_enabled() is True

    @pytest.mark.parametrize("value", ["0", "false", "FALSE", "no", " No ", "off"])
    def test_a_deployment_can_turn_it_off(self, monkeypatch, value):
        _serving(monkeypatch, loopback=True)
        monkeypatch.setenv(LOCAL_FS_ENV, value)
        assert local_filesystem_enabled() is False

    @pytest.mark.parametrize("value", ["1", "true", "yes", " ON "])
    def test_a_trusted_lab_server_can_turn_it_on(self, monkeypatch, value):
        _serving(monkeypatch, loopback=False)
        monkeypatch.setenv(LOCAL_FS_ENV, value)
        assert local_filesystem_enabled() is True

    @pytest.mark.parametrize("value", ["", "anything"])
    def test_anything_else_follows_the_bind_address(self, monkeypatch, value):
        _serving(monkeypatch, loopback=False)
        monkeypatch.setenv(LOCAL_FS_ENV, value)
        assert local_filesystem_enabled() is False

    def test_a_real_server_on_every_interface_is_off(self):
        """End to end, unpatched: an AppTest's ``server.address`` is unset, which
        is Streamlit's every-interface default — a hosted demo's setting."""
        from streamlit.testing.v1 import AppTest

        at = AppTest.from_function(_gate_app)
        at.run()
        assert not at.exception, at.exception
        assert at.session_state["answer"] is False

    def test_the_folder_picker_refuses_on_a_shared_deployment(self, monkeypatch):
        """Degrading to None on a *headless* host is not the guarantee: on a
        host that has a display, a remote click pops a modal dialog on the
        server's own desktop and blocks the thread until someone dismisses it."""
        monkeypatch.setenv(LOCAL_FS_ENV, "0")
        assert pick_directory_dialog() is None


class TestTheAllowRoot:
    def test_unset_means_no_confinement(self, tmp_path):
        assert data_root() is None
        assert resolve_data_dir(str(tmp_path / "anywhere")) == str(
            tmp_path / "anywhere"
        )

    def test_an_absolute_path_is_not_rewritten_when_unconfined(self):
        """`/tmp` is a symlink on macOS; resolving it would show the user
        `/private/tmp/...` in the "Found in `…`" line instead of what they typed."""
        assert resolve_data_dir("/tmp/OneStop") == "/tmp/OneStop"

    def test_a_path_inside_the_root_passes_through(self, monkeypatch, tmp_path):
        monkeypatch.setenv(DATA_ROOT_ENV, str(tmp_path))
        inside = tmp_path / "OneStop"
        assert resolve_data_dir(str(inside)) == str(inside)

    def test_a_path_outside_the_root_collapses_to_it(self, monkeypatch, tmp_path):
        monkeypatch.setenv(DATA_ROOT_ENV, str(tmp_path / "corpora"))
        (tmp_path / "corpora").mkdir()
        assert resolve_data_dir("/etc") == str(tmp_path / "corpora")

    def test_dot_dot_cannot_escape(self, monkeypatch, tmp_path):
        """The comparison is on the *resolved* path, so traversal is caught
        rather than string-matched."""
        root = tmp_path / "corpora"
        root.mkdir()
        monkeypatch.setenv(DATA_ROOT_ENV, str(root))
        assert resolve_data_dir(f"{root}/../../etc") == str(root)

    def test_a_symlink_out_of_the_root_cannot_escape(self, monkeypatch, tmp_path):
        root = tmp_path / "corpora"
        root.mkdir()
        outside = tmp_path / "secrets"
        outside.mkdir()
        (root / "link").symlink_to(outside)
        monkeypatch.setenv(DATA_ROOT_ENV, str(root))
        assert resolve_data_dir(str(root / "link")) == str(root)

    def test_the_root_itself_is_allowed(self, monkeypatch, tmp_path):
        monkeypatch.setenv(DATA_ROOT_ENV, str(tmp_path))
        assert resolve_data_dir(str(tmp_path)) == str(tmp_path)

    def test_a_blank_path_stays_blank(self, monkeypatch, tmp_path):
        """The loader's own missing-data note handles it; don't invent a root."""
        monkeypatch.setenv(DATA_ROOT_ENV, str(tmp_path))
        assert resolve_data_dir("") == ""
        assert resolve_data_dir("   ") == ""

    def test_a_relative_path_still_anchors_to_the_project_root(self):
        """Without an allow-root too, the server may run from anywhere, so
        `data/OneStop` must not depend on cwd."""
        resolved = resolve_data_dir("data/OneStop")
        assert resolved.endswith("/data/OneStop")
        assert resolved.startswith("/")


def _servable_app():
    import streamlit as st

    from scanpath_studio.ui.tabs import _servable_image_path

    st.session_state["_datasets"] = {"my upload": {}}
    st.session_state["answer"] = _servable_image_path(st.session_state["probe_path"])


def _folder_sources_app():
    import pandas as pd
    import streamlit as st

    from scanpath_studio.ui import app, dataset_registry

    st.session_state["corpus_folder"] = dataset_registry._dataset_dir_input(
        st, default_dir="data/PoTeC", dir_help="", structure_md="", key_prefix="potec"
    )
    words = pd.DataFrame({"text_id": ["page"]})
    folder = st.session_state["image_folder"]
    pattern = "{text_id}.png"
    app.set_dataset_stimulus_images("Mine", folder, pattern)
    st.session_state["images_found"] = app.with_dataset_stimulus_images(
        "Mine", words, None
    ).found
    app.render_stimulus_images_preview(st, folder, pattern, (words, None))


@pytest.mark.parametrize("local", [True, False])
def test_only_a_local_editor_controls_corpus_and_image_paths(
    monkeypatch, tmp_path, local
):
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv(LOCAL_FS_ENV, "1" if local else "0")
    monkeypatch.setenv(DATA_ROOT_ENV, str(tmp_path))
    selected = tmp_path / "study"
    selected.mkdir()
    (selected / "page.png").touch()
    at = AppTest.from_function(_folder_sources_app)
    at.session_state["potec_dir"] = str(selected)
    at.session_state["image_folder"] = str(selected)
    at.run()
    assert not at.exception
    assert at.session_state["corpus_folder"] == str(selected if local else tmp_path)
    assert any(w.label == "Data directory" for w in at.text_input) == local
    assert at.session_state["images_found"] == int(local)
    assert any("Found an image" in c.value for c in at.caption) == local


class TestUploadedImagePaths:
    """The stimulus layer reads ``image_path`` off the server's disk and sends
    it to the browser. With local access off, an uploaded table's ``image_path``
    must not reach that read — or an upload could exfiltrate any PNG on the
    server (a real file with a secret appended would come back base64-encoded)."""

    def _answer(self, source, path="/srv/secret.png"):
        from streamlit.testing.v1 import AppTest

        at = AppTest.from_function(_servable_app)
        at.session_state["data_source_choice"] = source
        at.session_state["probe_path"] = path
        at.run()
        assert not at.exception, at.exception
        return at.session_state["answer"]

    def test_an_upload_on_a_shared_deployment_reads_nothing(self, monkeypatch):
        monkeypatch.setenv(LOCAL_FS_ENV, "0")
        assert self._answer("my upload") is None

    def test_an_upload_in_progress_reads_nothing_either(self, monkeypatch):
        from scanpath_studio.shared.constants import UPLOAD_CHOICE

        monkeypatch.setenv(LOCAL_FS_ENV, "0")
        assert self._answer(UPLOAD_CHOICE) is None

    def test_a_server_side_source_keeps_its_images(self, monkeypatch):
        monkeypatch.setenv(LOCAL_FS_ENV, "0")
        assert self._answer("Bundled demo") == "/srv/secret.png"

    def test_a_server_nobody_configured_reads_nothing(self):
        """The demo's case — no variable set, every interface."""
        assert self._answer("my upload") is None

    def test_a_local_run_keeps_an_uploads_images(self, monkeypatch):
        monkeypatch.setenv(LOCAL_FS_ENV, "1")
        assert self._answer("my upload") == "/srv/secret.png"


class TestTheUploadCap:
    """A deployment's own per-file cap, set on the hosted demo only."""

    @pytest.fixture(autouse=True)
    def _unset(self, monkeypatch):
        monkeypatch.delenv(UPLOAD_LIMIT_ENV, raising=False)

    def test_unset_leaves_the_servers_limit(self):
        assert upload_limit_mb() is None

    def test_a_deployment_sets_it_in_mb(self, monkeypatch):
        monkeypatch.setenv(UPLOAD_LIMIT_ENV, " 200 ")
        assert upload_limit_mb() == 200

    @pytest.mark.parametrize("value", ["", "0", "-5", "200MB", "1.5", "lots"])
    def test_anything_but_a_positive_whole_number_is_ignored(self, monkeypatch, value):
        monkeypatch.setenv(UPLOAD_LIMIT_ENV, value)
        assert upload_limit_mb() is None

    def test_every_upload_box_passes_it(self):
        """One uncapped box is the whole server limit again — so every
        ``file_uploader`` call in the package has to pass the cap."""
        package = Path(app_module.__file__).parents[1]
        missing = []
        for path in sorted(package.rglob("*.py")):
            for node in ast.walk(ast.parse(path.read_text())):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "file_uploader"
                    and not any(k.arg == "max_upload_size" for k in node.keywords)
                ):
                    missing.append(f"{path.name}:{node.lineno}")
        assert not missing, f"file_uploader without max_upload_size: {missing}"
        uploaders = sum(
            path.read_text().count("file_uploader(") for path in package.rglob("*.py")
        )
        assert uploaders >= 3

    def test_it_never_exceeds_the_servers_own_limit(self, monkeypatch):
        """A browser that accepts a file the server then refuses is a 413."""
        import streamlit as st

        monkeypatch.setenv(UPLOAD_LIMIT_ENV, "999999")
        assert upload_limit_mb() == int(st.get_option("server.maxUploadSize"))

    def test_the_wizard_names_the_limit_in_force(self, monkeypatch):
        """Streamlit's own size line is hidden, so this label is the only one."""
        assert upload_limit_label() == f"{UPLOAD_MAX_SIZE_MB // 1000}GB"
        monkeypatch.setenv(UPLOAD_LIMIT_ENV, "200")
        assert upload_limit_label() == "200MB"

    @pytest.mark.parametrize(
        ("value", "expected"),
        [(None, UPLOAD_MAX_SIZE_MB), ("200", 200), ("999999", UPLOAD_MAX_SIZE_MB)],
    )
    def test_scanpath_studio_run_hands_it_to_the_server(
        self, monkeypatch, value, expected
    ):
        """The one launch path where the server itself can enforce it."""
        from scanpath_studio.cli import _max_upload_cli_flags

        if value is not None:
            monkeypatch.setenv(UPLOAD_LIMIT_ENV, value)
        assert _max_upload_cli_flags([]) == [f"--server.maxUploadSize={expected}"]
        assert _max_upload_cli_flags(["--server.maxUploadSize=10"]) == []

    def test_every_table_upload_box_takes_xls(self):
        """The loader reads legacy .xls workbooks; a picker that greys them out
        hides that."""
        package = Path(app_module.__file__).parents[1]
        narrow = []
        for path in sorted(package.rglob("*.py")):
            for node in ast.walk(ast.parse(path.read_text())):
                if not (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "file_uploader"
                ):
                    continue
                for kw in node.keywords:
                    if kw.arg == "type" and isinstance(kw.value, ast.List):
                        kinds = {getattr(e, "value", None) for e in kw.value.elts}
                        if "xlsx" in kinds and "xls" not in kinds:
                            narrow.append(f"{path.name}:{node.lineno}")
        assert not narrow, f"table upload box without .xls: {narrow}"
