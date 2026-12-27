"""Which build of Scanpath Studio this is.

Releases are cut by hand: ``scanpath_studio.__release__`` is the number
``/release`` bumps and ``publish.yml`` checks a tag against. Between releases
every merge to ``main`` is a different program, so ``__version__`` — and
everything that shows it (About, ``--version``, crash reports, export READMEs,
saved configs) — reports the exact build, worked out from the first source that
knows:

1. a git checkout of this repository (``git describe``);
2. a ``_build.json`` stamp beside the package, which the desktop spec writes;
3. the commit pip recorded for a ``pip install git+…`` (PEP 610);
4. otherwise the release itself. A checkout without tags can still identify
   its branch and commit.

The result is a PEP 440 version, so builds sort between releases:
``0.35.0 < 0.35.0.post3+g8f18219 < 0.35.1``. Standard library and
``packaging`` only; nothing here touches the network.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, replace
from functools import cache
from pathlib import Path
from typing import Any, Literal

from packaging.version import InvalidVersion, Version

DOCS_ROOT = "https://lacclab.github.io/scanpath-studio/"
STABLE_APP_URL = "https://scanpath-studio.streamlit.app"
DEV_APP_URL = "https://scanpath-studio-dev.streamlit.app"
Channel = Literal["stable", "dev"]


def docs_site(channel: Channel) -> str:
    """The published documentation root for an app channel."""
    return DOCS_ROOT if channel == "stable" else DOCS_ROOT + "dev/"


DIST_NAME = "scanpath-studio"
STAMP_NAME = "_build.json"
GIT_TIMEOUT_S = 2.0
_PACKAGE_DIR = Path(__file__).resolve().parents[1]
# `git describe --tags --long --dirty`: v<release>-<distance>-g<hash>[-dirty]
_DESCRIBE = re.compile(
    r"^v(?P<release>.+)-(?P<distance>\d+)-g(?P<commit>[0-9a-f]+)(?P<dirty>-dirty)?$"
)

#: How each kind of install is named to people (``scanpath-studio version``).
INSTALL_KINDS = {
    "desktop": "the desktop app",
    "checkout": "a git checkout",
    "vcs": "pip, from git",
    "uv-tool": "uv tool",
    "pipx": "pipx",
    "uv": "uv pip",
    "pip": "pip",
    "unknown": "installer unknown",
}


@dataclass(frozen=True)
class BuildInfo:
    """One build: its PEP 440 ``version`` and how that was worked out.

    ``release`` is the release it descends from, ``distance`` the commits since
    (``None`` when unknown), ``commit`` the abbreviated hash, ``dirty`` whether
    tracked files had uncommitted changes, and ``source`` one of
    ``"checkout"``, ``"stamp"``, ``"vcs"`` or ``"release"``. ``vcs_url`` is the
    repository a ``pip install git+…`` came from. ``ref`` is the checkout branch
    or the revision requested from pip when available. For VCS installs,
    ``subdirectory`` locates the package inside that repository and
    ``commit_pinned`` records a revision that names the installed commit itself.
    """

    version: str
    release: str
    distance: int | None = 0
    commit: str = ""
    dirty: bool = False
    source: str = "release"
    vcs_url: str = ""
    ref: str = ""
    subdirectory: str = ""
    commit_pinned: bool = False

    @property
    def channel(self) -> Channel:
        """The release channel used for Help and documentation links."""
        if self.dirty or Version(self.release).is_prerelease:
            return "dev"
        if self.ref in {"stable", f"v{self.release}"}:
            return "stable"
        if self.ref in {"dev", "main"} or self.distance != 0:
            return "dev"
        return "stable"

    @property
    def docs_url(self) -> str:
        return docs_site(self.channel)

    def describe(self) -> str:
        """The build in a sentence, relative to its release."""
        if self.source == "vcs":
            build = f"Installed from git at {self.commit}, based on v{self.release}"
            if self.ref:
                build += (
                    f" (pinned commit {self.ref})"
                    if self.commit_pinned
                    else f" (ref {self.ref})"
                )
            if self.subdirectory:
                build += f", package in {self.subdirectory}"
            return build
        if self.distance is None:
            return f"Git build at {self.commit}, based on v{self.release}"
        if self.channel == "stable" and self.distance:
            return f"Stable deployment of v{self.release}, at {self.commit}"
        if self.distance:
            commits = "commit" if self.distance == 1 else "commits"
            text = (
                f"Development build — {self.distance} {commits} after "
                f"v{self.release}, at {self.commit}"
            )
        elif self.dirty:
            text = f"v{self.release} at {self.commit}"
        else:
            return f"Release v{self.release}"
        return text + (", with uncommitted changes" if self.dirty else "")


def _compose(release: str, distance: int, commit: str, *, dirty: bool) -> str:
    version = f"{release}.post{distance}" if distance else release
    local = [f"g{commit}"] if (distance or dirty) else []
    if dirty:
        local.append("dirty")
    return version + ("+" + ".".join(local) if local else "")


def from_describe(output: str, source: str = "checkout") -> BuildInfo | None:
    """Read one ``git describe --tags --long --dirty`` line; ``None`` if it isn't one."""
    match = _DESCRIBE.match(output.strip())
    if not match:
        return None
    release, commit = match["release"], match["commit"]
    distance, dirty = int(match["distance"]), bool(match["dirty"])
    version = _compose(release, distance, commit, dirty=dirty)
    try:
        Version(version)
    except InvalidVersion:
        return None
    return BuildInfo(version, release, distance, commit, dirty, source)


def _is_this_project(root: Path) -> bool:
    try:
        with (root / "pyproject.toml").open("rb") as handle:
            project = tomllib.load(handle).get("project")
    except (OSError, ValueError):  # unreadable, not UTF-8, or not TOML
        return False
    return isinstance(project, dict) and bool(project.get("name") == DIST_NAME)


def is_checkout(root: Path = _PACKAGE_DIR.parent) -> bool:
    """Whether ``root`` is this repository's own root (a ``.git`` and our pyproject)."""
    return (root / ".git").exists() and _is_this_project(root)


def _git_env() -> dict[str, str]:
    """``os.environ`` without ``GIT_*`` (a hook's ``GIT_DIR`` would redirect git
    to another repository), and with optional locks off so reading the version
    never takes ``.git/index.lock``."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_OPTIONAL_LOCKS"] = "0"
    return env


def _short_head(
    root: Path, run: Callable[..., Any], options: Mapping[str, Any]
) -> str | None:
    """The abbreviated ``HEAD`` commit of ``root``; ``None`` if git can't say."""
    try:
        head = run(["git", "-C", str(root), "rev-parse", "--short", "HEAD"], **options)
    except (OSError, subprocess.SubprocessError):
        return None
    commit = str(head.stdout).strip()
    if head.returncode or not re.fullmatch("[a-f0-9]+", commit):
        return None
    return commit


def read_checkout(
    root: Path = _PACKAGE_DIR.parent,
    *,
    run: Callable[..., Any] = subprocess.run,
    release: str | None = None,
) -> BuildInfo | None:
    """``git describe`` the checkout at ``root``, when it is this project's.

    Only this repository's own root counts — a ``.git`` there and a
    ``pyproject.toml`` naming ``scanpath-studio`` — so an install in a venv that
    happens to sit inside some other repository is never described by it.
    """
    if not is_checkout(root):
        return None
    env = _git_env()
    options = {
        "capture_output": True,
        "text": True,
        "timeout": GIT_TIMEOUT_S,
        "check": False,
        "env": env,
    }
    try:
        done = run(
            [
                "git",
                "-C",
                str(root),
                "describe",
                "--tags",
                "--long",
                "--match",
                "v[0-9]*",
            ],
            **options,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    # `describe --dirty` would refresh and rewrite .git/index, which can make
    # a concurrent `git commit` fail; `status` with optional locks off does
    # not.
    try:
        status = run(
            [
                "git",
                "-C",
                str(root),
                "status",
                "--porcelain",
                "--branch",
                "--untracked-files=no",
            ],
            **options,
        )
        changes = status.stdout.splitlines() if status.returncode == 0 else []
        branch = (
            changes.pop(0)[3:].split("...")[0]
            if changes and changes[0].startswith("## ")
            else ""
        )
        dirty = bool(changes)
    except (OSError, subprocess.SubprocessError):
        branch, dirty = "", False
    line = done.stdout.strip()
    match = _DESCRIBE.match(line)
    if done.returncode != 0 or not match:
        # Community Cloud can clone only the branch tip, without release tags.
        commit = _short_head(root, run, options) if release else None
        if not release or commit is None:
            return None
        version = f"{release}+g{commit}" + (".dirty" if dirty else "")
        return BuildInfo(version, release, None, commit, dirty, "checkout", ref=branch)
    # describe counts every commit the tag lacks, merges included. The demo's
    # `stable` branch takes each release as a merge commit, so there that
    # count grows by one per release ever merged; count only the commits that
    # brought changes of their own.
    try:
        counted = run(
            ["git", "-C", str(root), "rev-list", "--count", "--no-merges"]
            + [f"v{match['release']}..HEAD"],
            **options,
        )
        distance = int(counted.stdout) if counted.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError):
        distance = None
    if distance is not None:
        line = f"v{match['release']}-{distance}-g{match['commit']}"
    info = from_describe(line + "-dirty" if dirty else line)
    return replace(info, ref=branch) if info else None


def write_stamp(info: BuildInfo, path: Path) -> None:
    """Write ``info`` where :func:`read_stamp` finds it (the desktop spec's step)."""
    path.write_text(json.dumps(asdict(info)), encoding="utf-8")


def read_stamp(path: Path = _PACKAGE_DIR / STAMP_NAME) -> BuildInfo | None:
    """The build a desktop bundle was made from, as its spec stamped it."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        fields: dict[str, Any] = {**data, "source": "stamp"}
        info = BuildInfo(**fields)
        Version(info.version)
        Version(info.release)
        if not isinstance(info.ref, str):
            return None
    except (OSError, ValueError, TypeError):
        return None
    return info


def _dist_text(name: str) -> str | None:
    """A file from this distribution's installed metadata, or ``None``."""
    from importlib import metadata

    try:
        return metadata.distribution(DIST_NAME).read_text(name)
    except metadata.PackageNotFoundError:
        return None


def read_vcs_install(
    release: str, *, read_text: Callable[[str], str | None] = _dist_text
) -> BuildInfo | None:
    """The commit pip recorded for ``pip install git+…`` (``direct_url.json``)."""
    try:
        data = json.loads(read_text("direct_url.json") or "")
    except ValueError:
        return None
    vcs = data.get("vcs_info") if isinstance(data, dict) else None
    if not isinstance(vcs, dict) or vcs.get("vcs") != "git" or not vcs.get("commit_id"):
        return None
    commit_id = str(vcs["commit_id"])
    commit = commit_id[:7]
    ref = str(vcs.get("requested_revision") or "")
    version = f"{release}+g{commit}"
    try:
        Version(version)
    except InvalidVersion:
        return None
    return BuildInfo(
        version,
        release,
        None,
        commit,
        False,
        "vcs",
        str(data.get("url") or ""),
        ref=ref,
        subdirectory=str(data.get("subdirectory") or ""),
        commit_pinned=bool(
            re.fullmatch("[0-9a-fA-F]{4,}", ref)
            and commit_id.lower().startswith(ref.lower())
        ),
    )


def resolve(
    release: str,
    *,
    root: Path = _PACKAGE_DIR.parent,
    stamp: Path = _PACKAGE_DIR / STAMP_NAME,
    run: Callable[..., Any] = subprocess.run,
    read_text: Callable[[str], str | None] = _dist_text,
) -> BuildInfo:
    """The first source that knows this build; the release itself otherwise."""
    return (
        read_checkout(root, run=run, release=release)
        or read_stamp(stamp)
        or read_vcs_install(release, read_text=read_text)
        or BuildInfo(release, release)
    )


@cache
def build_info() -> BuildInfo:
    """This process's build, worked out once — ``scanpath_studio.__version__``."""
    from scanpath_studio import __release__

    return resolve(__release__)


def version_report() -> str:
    """The offline build details printed by the version command."""
    info = build_info()
    return "\n".join(
        (
            f"scanpath-studio {info.version}",
            f"Channel:    {info.channel.title()}",
            f"Build:      {info.describe()}",
            f"Installed:  {INSTALL_KINDS[install_kind(info)]}",
        )
    )


def install_kind(
    info: BuildInfo | None = None,
    *,
    frozen: bool | None = None,
    prefix: str | None = None,
    installer: str | None = None,
    checkout: bool | None = None,
) -> str:
    """How this copy was installed — a key of :data:`INSTALL_KINDS`.

    It decides the update instruction (``updates.update_command``). The desktop
    bundle is frozen; a ``pip install git+…`` says so through ``info``; a
    checkout, even one without tags, is :func:`is_checkout`; ``uv tool`` and
    pipx are recognised by where their environments live; uv by the
    ``INSTALLER`` file it records. Without that evidence the installer is unknown.
    """
    if getattr(sys, "frozen", False) if frozen is None else frozen:
        return "desktop"
    info = build_info() if info is None else info
    if info.source == "vcs":
        return "vcs"
    if info.source == "checkout" or (is_checkout() if checkout is None else checkout):
        return "checkout"
    where = Path(sys.prefix if prefix is None else prefix).as_posix().lower()
    if "/uv/tools/" in where:
        return "uv-tool"
    if "/pipx/venvs/" in where:
        return "pipx"
    if installer is None:
        installer = _dist_text("INSTALLER") or ""
    name = installer.strip().lower()
    return name if name in {"uv", "pip"} else "unknown"
