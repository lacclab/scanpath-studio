"""The build version: which build of Scanpath Studio this is."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest
from packaging.version import Version

from scanpath_studio.shared import build_info as bi


def _project(root: Path, name: str = "scanpath-studio") -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / ".git").mkdir()
    (root / "pyproject.toml").write_text(
        f'[project]\nname = "{name}"\n', encoding="utf-8"
    )
    return root


def _git(
    stdout: str = "",
    returncode: int = 0,
    *,
    status: str = "",
    status_returncode: int = 0,
    count: str | None = None,
    head: str = "",
):
    """A fake ``subprocess.run`` answering ``describe``, ``status`` and the
    ``rev-list`` count separately; without ``count`` the count fails."""
    calls = []
    envs = []

    def run(cmd, **kwargs):
        calls.append(cmd)
        envs.append(kwargs.get("env"))
        if cmd[3] == "rev-parse":
            return subprocess.CompletedProcess(cmd, 0 if head else 128, stdout=head)
        if cmd[3] == "status":
            return subprocess.CompletedProcess(
                cmd, status_returncode, stdout=status, stderr=""
            )
        if cmd[3] == "rev-list":
            return subprocess.CompletedProcess(
                cmd, 0 if count is not None else 128, stdout=count or "", stderr=""
            )
        return subprocess.CompletedProcess(cmd, returncode, stdout=stdout, stderr="")

    run.calls = calls
    run.envs = envs
    return run


def _dist(files: dict[str, str]):
    return lambda name: files.get(name)


@pytest.mark.parametrize(
    ("described", "expected"),
    [
        ("v0.35.0-0-g8f18219", "0.35.0"),
        ("v0.35.0-3-g8f18219", "0.35.0.post3+g8f18219"),
        ("v0.35.0-3-g8f18219-dirty", "0.35.0.post3+g8f18219.dirty"),
        ("v0.35.0-0-g8f18219-dirty", "0.35.0+g8f18219.dirty"),
        ("v0.36.0b1-2-gabcdef12", "0.36.0b1.post2+gabcdef12"),
    ],
)
def test_a_describe_line_becomes_a_pep440_build(described, expected):
    info = bi.from_describe(described + "\n")
    assert info.version == expected
    assert str(Version(expected)) == expected  # valid, and already normal form
    assert info.source == "checkout"


def test_a_describe_line_keeps_its_parts():
    info = bi.from_describe("v0.35.0-3-g8f18219-dirty")
    assert (info.release, info.distance, info.commit, info.dirty) == (
        "0.35.0",
        3,
        "8f18219",
        True,
    )


@pytest.mark.parametrize(
    "junk", ["", "8f18219", "release-1-gabc1234", "v0.35.0", "vnope-1-gabc1234"]
)
def test_anything_else_is_not_a_describe_line(junk):
    assert bi.from_describe(junk) is None


def test_builds_sort_between_releases():
    assert Version("0.35.0") < Version("0.35.0.post3+g8f18219") < Version("0.35.1")


def test_a_checkout_is_described_by_git(tmp_path):
    run = _git("v0.35.0-3-g8f18219\n")
    info = bi.read_checkout(_project(tmp_path), run=run)
    assert info.version == "0.35.0.post3+g8f18219"
    assert run.calls[0][:4] == ["git", "-C", str(tmp_path), "describe"]
    assert run.calls[0][-2:] == ["--match", "v[0-9]*"]


def test_merge_commits_are_not_counted_as_commits_after_the_release(tmp_path):
    # the demo's branch takes each release as a merge: describe counts those
    run = _git("v0.40.0-7-gcab46ec\n", count="1\n")
    info = bi.read_checkout(_project(tmp_path), run=run)
    assert (info.distance, info.version) == (1, "0.40.0.post1+gcab46ec")
    counted = next(cmd for cmd in run.calls if cmd[3] == "rev-list")
    assert counted[4:] == ["--count", "--no-merges", "v0.40.0..HEAD"]


def test_a_release_merged_into_another_branch_is_the_release(tmp_path):
    run = _git("v0.40.0-6-gcab46ec\n", count="0\n")
    info = bi.read_checkout(_project(tmp_path), run=run)
    assert info.version == "0.40.0"
    assert info.describe() == "Release v0.40.0"


def test_a_failed_count_keeps_describes_own(tmp_path):
    info = bi.read_checkout(_project(tmp_path), run=_git("v0.35.0-3-g8f18219\n"))
    assert info.distance == 3


def test_describe_is_not_asked_to_check_for_changes(tmp_path):
    # `describe --dirty` rewrites .git/index (and takes index.lock)
    run = _git("v0.35.0-3-g8f18219\n")
    bi.read_checkout(_project(tmp_path), run=run)
    describe = next(cmd for cmd in run.calls if cmd[3] == "describe")
    assert "--dirty" not in describe


def test_uncommitted_changes_make_the_build_dirty(tmp_path):
    run = _git("v0.35.0-3-g8f18219\n", status=" M scanpath_studio/ui/app.py\n")
    info = bi.read_checkout(_project(tmp_path), run=run)
    assert info.dirty
    assert info.version == "0.35.0.post3+g8f18219.dirty"
    status = next(cmd for cmd in run.calls if cmd[3] == "status")
    assert status[4:] == ["--porcelain", "--branch", "--untracked-files=no"]


def test_a_clean_tree_is_not_dirty(tmp_path):
    info = bi.read_checkout(_project(tmp_path), run=_git("v0.35.0-3-g8f18219\n"))
    assert not info.dirty


@pytest.mark.parametrize(
    "failure", [FileNotFoundError("git"), subprocess.TimeoutExpired("git", 2), 128]
)
def test_a_failed_status_counts_as_clean(tmp_path, failure):
    def run(cmd, **kwargs):
        if cmd[3] == "describe":
            return subprocess.CompletedProcess(
                cmd, 0, stdout="v0.35.0-3-g8f18219\n", stderr=""
            )
        if isinstance(failure, int):
            return subprocess.CompletedProcess(
                cmd, failure, stdout=" M changed.py\n", stderr=""
            )
        raise failure

    info = bi.read_checkout(_project(tmp_path), run=run)
    assert info is not None
    assert not info.dirty


def test_git_runs_without_the_callers_git_variables(tmp_path, monkeypatch):
    # a hook's GIT_DIR would otherwise describe the wrong repository
    monkeypatch.setenv("GIT_DIR", "/elsewhere/.git")
    run = _git("v0.35.0-3-g8f18219\n")
    bi.read_checkout(_project(tmp_path), run=run)
    assert len(run.envs) == 3
    for env in run.envs:
        assert "GIT_DIR" not in env
        assert env["GIT_OPTIONAL_LOCKS"] == "0"


def test_a_pyproject_that_is_not_utf8_is_not_this_project(tmp_path):
    root = _project(tmp_path)
    (root / "pyproject.toml").write_bytes(b"\xff\xfe\x00name")
    run = _git("v0.35.0-0-gabc1234")
    assert bi.read_checkout(root, run=run) is None
    assert run.calls == []


def test_a_venv_inside_someone_elses_repo_is_not_described(tmp_path):
    run = _git("v9.9.9-1-gabc1234\n")
    assert bi.read_checkout(_project(tmp_path, name="their-project"), run=run) is None
    assert run.calls == []


def test_without_a_git_dir_git_is_not_run(tmp_path):
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "scanpath-studio"\n')
    run = _git("v0.35.0-0-gabc1234")
    assert bi.read_checkout(tmp_path, run=run) is None
    assert run.calls == []


@pytest.mark.parametrize(
    "failure", [FileNotFoundError("git"), subprocess.TimeoutExpired("git", 2)]
)
def test_git_missing_or_hung_falls_through(tmp_path, failure):
    def run(cmd, **kwargs):
        raise failure

    assert bi.read_checkout(_project(tmp_path), run=run) is None


def test_a_clone_without_tags_falls_through(tmp_path):
    assert bi.read_checkout(_project(tmp_path), run=_git("", returncode=128)) is None


@pytest.mark.parametrize(
    ("branch", "distance", "dirty", "expected"),
    [
        ("stable", 3, False, "stable"),
        ("stable", 3, True, "dev"),
        ("dev", 0, False, "dev"),
        ("main", 0, False, "dev"),
        ("HEAD (no branch)", 0, False, "stable"),
        ("feature", 3, False, "dev"),
    ],
)
def test_checkout_channel_selects_matching_help(
    tmp_path, branch, distance, dirty, expected
):
    status = f"## {branch}\n" + (" M app.py\n" if dirty else "")
    run = _git(f"v1.2.3-{distance}-gabc1234", status=status)
    info = bi.read_checkout(_project(tmp_path), run=run)
    assert info.channel == expected
    assert info.docs_url == bi.DOCS_ROOT + ("dev/" if expected == "dev" else "")


@pytest.mark.parametrize("branch", ["stable", "dev"])
def test_a_shallow_deployment_keeps_its_channel(tmp_path, branch):
    run = _git(
        returncode=128, status=f"## {branch}...origin/{branch}\n", head="abc1234"
    )
    info = bi.resolve("1.2.3", root=_project(tmp_path), run=run)
    assert info.channel == branch
    assert info.version == "1.2.3+gabc1234"
    assert info.distance is None


def test_a_stamp_round_trips(tmp_path):
    path = tmp_path / "_build.json"
    bi.write_stamp(bi.from_describe("v0.35.0-3-g8f18219"), path)
    stamped = bi.read_stamp(path)
    assert stamped.version == "0.35.0.post3+g8f18219"
    assert stamped.source == "stamp"


@pytest.mark.parametrize(
    "content",
    [
        None,
        "not json",
        json.dumps([1]),
        json.dumps({"version": "1"}),
        json.dumps({"version": "not a version", "release": "0.35.0"}),
        json.dumps({"version": "1.0", "release": "oops"}),
        json.dumps({"version": "1.0", "release": "1.0", "ref": []}),
    ],
)
def test_a_missing_or_broken_stamp_is_ignored(tmp_path, content):
    path = tmp_path / "_build.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    assert bi.read_stamp(path) is None


def test_a_pip_install_from_git_names_its_commit():
    direct_url = json.dumps(
        {
            "url": "https://github.com/lacclab/scanpath-studio",
            "vcs_info": {"vcs": "git", "commit_id": "8f182193aa11bb22cc33dd44ee55ff66"},
        }
    )
    info = bi.read_vcs_install(
        "0.35.0", read_text=_dist({"direct_url.json": direct_url})
    )
    assert info.version == "0.35.0+g8f18219"
    assert (info.source, info.distance, info.commit, info.vcs_url) == (
        "vcs",
        None,
        "8f18219",
        "https://github.com/lacclab/scanpath-studio",
    )


def test_a_commit_that_makes_no_version_is_not_vcs():
    direct_url = json.dumps(
        {"url": "u", "vcs_info": {"vcs": "git", "commit_id": "not/hex!"}}
    )
    assert (
        bi.read_vcs_install("0.35.0", read_text=_dist({"direct_url.json": direct_url}))
        is None
    )


@pytest.mark.parametrize(
    "direct_url",
    [
        None,
        "{",
        json.dumps({"url": "file:///src", "dir_info": {"editable": True}}),
        json.dumps({"url": "x", "vcs_info": {"vcs": "hg", "commit_id": "abc"}}),
    ],
)
def test_other_installs_are_not_vcs(direct_url):
    files = {} if direct_url is None else {"direct_url.json": direct_url}
    assert bi.read_vcs_install("0.35.0", read_text=_dist(files)) is None


def test_resolve_takes_the_first_source_that_knows(tmp_path):
    root = _project(tmp_path / "repo")
    elsewhere = tmp_path / "elsewhere"
    stamp = tmp_path / "_build.json"
    bi.write_stamp(bi.from_describe("v0.34.0-5-gabcdef1"), stamp)
    no_stamp = tmp_path / "none.json"
    direct = _dist(
        {
            "direct_url.json": json.dumps(
                {"url": "u", "vcs_info": {"vcs": "git", "commit_id": "1234567890"}}
            )
        }
    )
    git = _git("v0.35.0-3-g8f18219")

    def source(**kwargs):
        args = {"root": root, "stamp": stamp, "run": git, "read_text": direct}
        return bi.resolve("0.35.0", **{**args, **kwargs}).source

    assert source() == "checkout"
    assert source(root=elsewhere) == "stamp"
    assert source(root=elsewhere, stamp=no_stamp) == "vcs"
    plain = bi.resolve(
        "0.35.0", root=elsewhere, stamp=no_stamp, run=git, read_text=_dist({})
    )
    assert plain == bi.BuildInfo("0.35.0", "0.35.0")


@pytest.mark.parametrize(
    ("info", "text"),
    [
        (bi.BuildInfo("0.35.0", "0.35.0"), "Release v0.35.0"),
        (
            bi.from_describe("v0.35.0-1-g8f18219"),
            "Development build — 1 commit after v0.35.0, at 8f18219",
        ),
        (
            bi.from_describe("v0.35.0-3-g8f18219-dirty"),
            "Development build — 3 commits after v0.35.0, at 8f18219, "
            "with uncommitted changes",
        ),
        (
            bi.from_describe("v0.35.0-0-g8f18219-dirty"),
            "v0.35.0 at 8f18219, with uncommitted changes",
        ),
        (
            bi.BuildInfo("0.35.0+g8f18219", "0.35.0", None, "8f18219", source="vcs"),
            "Installed from git at 8f18219, based on v0.35.0",
        ),
    ],
)
def test_describe_says_it_in_a_sentence(info, text):
    assert info.describe() == text


_RELEASE = bi.BuildInfo("0.35.0", "0.35.0")


@pytest.mark.parametrize(
    ("overrides", "kind"),
    [
        ({"frozen": True}, "desktop"),
        ({"info": bi.from_describe("v0.35.0-3-g8f18219")}, "checkout"),
        (
            {
                "info": bi.BuildInfo(
                    "0.35.0+gabc1234", "0.35.0", None, "abc1234", source="vcs"
                )
            },
            "vcs",
        ),
        (
            {"checkout": True},
            "checkout",
        ),  # a checkout without tags reads as the release
        ({"prefix": "/home/r/.local/share/uv/tools/scanpath-studio"}, "uv-tool"),
        ({"prefix": "/home/r/.local/share/pipx/venvs/scanpath-studio"}, "pipx"),
        ({"prefix": "/home/r/project/.venv", "installer": "uv\n"}, "uv"),
        ({"prefix": "/home/r/project/.venv", "installer": "pip"}, "pip"),
        ({"prefix": "/opt/conda/envs/eye", "installer": ""}, "unknown"),
    ],
)
def test_install_kind(overrides, kind):
    args = {
        "info": _RELEASE,
        "frozen": False,
        "prefix": "/usr",
        "installer": "pip",
        "checkout": False,
    }
    assert bi.install_kind(**{**args, **overrides}) == kind


def test_every_install_kind_has_a_name():
    assert set(bi.INSTALL_KINDS) == {
        "desktop",
        "checkout",
        "vcs",
        "uv-tool",
        "pipx",
        "uv",
        "pip",
        "unknown",
    }


ROOT = Path(__file__).resolve().parents[1]


def test_dunder_version_is_the_build():
    import scanpath_studio

    assert scanpath_studio.__version__ == bi.build_info().version
    assert Version(scanpath_studio.__version__)  # always PEP 440


def test_the_release_literal_is_what_builds_and_gates_read():
    init = (ROOT / "scanpath_studio" / "__init__.py").read_text(encoding="utf-8")
    assert re.search(r'^__release__ = "[^"]+"$', init, re.MULTILINE)
    assert not re.search(r"^__version__ = ", init, re.MULTILINE)
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'attr = "scanpath_studio.__release__"' in pyproject
    publish = (ROOT / ".github" / "workflows" / "publish.yml").read_text(
        encoding="utf-8"
    )
    assert "s/^__release__ = " in publish
