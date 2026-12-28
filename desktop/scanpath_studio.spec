# PyInstaller spec for the standalone desktop build.
#
# Build (from the repo root, in an env with the package + pyinstaller installed):
#   pyinstaller --clean --noconfirm desktop/scanpath_studio.spec
# Output: dist/ScanpathStudio/ on Linux/Windows; dist/ScanpathStudio.app on macOS
# (onedir either way: it starts in seconds instead of unpacking a huge archive
# on every launch, and trips antivirus heuristics far less than onefile).
# Verify with desktop/smoke_test.py.
#
# Signing (macOS): set SCANPATH_CODESIGN_IDENTITY to a "Developer ID
# Application: …" identity and PyInstaller signs every collected binary
# inside-out with the hardened runtime, a secure timestamp and the entitlements.
# Leave it unset — a fork, or any local build — and PyInstaller ad-hoc signs the
# bundle instead, which still yields a deep, valid signature but no notarization.
# Either way PyInstaller does the signing; there is no separate codesign step in
# CI. That is not a stylistic choice: PyInstaller rewrites Mach-O load paths as
# it assembles the bundle, which invalidates anything signed earlier, so the
# moment it signs is the only one a signature survives.

import os
import re
import sys
import tempfile
from pathlib import Path

from PyInstaller.utils.hooks import (
    collect_data_files,
    collect_submodules,
    copy_metadata,
)

from scanpath_studio import __release__
from scanpath_studio.shared.build_info import STAMP_NAME, read_checkout, write_stamp
from scanpath_studio.dataio.sample_store import REPOSITORY_ONLY

datas = []
hiddenimports = []

# The whole scanpath_studio package must ship as on-disk *source*, not only as
# compiled modules in the archive: Streamlit re-execs app.py from its file
# path, and sample_data/'s small examples ride along as package data. Its
# OneStop subset is left out, as from the wheel, even when the package is
# installed from a checkout that has it: the app downloads it on first use.
datas += collect_data_files(
    "scanpath_studio",
    include_py_files=True,
    excludes=[f"sample_data/{pattern}" for pattern in REPOSITORY_ONLY],
)
hiddenimports += collect_submodules("scanpath_studio")

# The desktop app's own updater is not in the PyPI package: it is the
# top-level module desktop_update.py beside this spec. It is named here, and
# its folder put on `pathex` below, so the bundle keeps it whatever the
# launcher's and the app's imports look like; `launcher.selfcheck` imports it.
hiddenimports += ["desktop_update"]

# Streamlit serves its frontend from package data, resolves its own version
# via importlib.metadata, and imports many of its modules dynamically.
datas += collect_data_files("streamlit")
datas += copy_metadata("streamlit")
hiddenimports += collect_submodules("streamlit")

# Asset-heavy deps whose data files the import analysis alone won't collect:
# plotly (plotly.min.js + validation json), the streamlit-sortables custom
# component frontend, kaleido's runtime support files, and the bundled ffmpeg
# used for MP4 animation export.
for pkg in ("plotly", "streamlit_sortables", "kaleido", "imageio_ffmpeg"):
    datas += collect_data_files(pkg)
# pandas imports its Excel engine by name at call time, which the analysis
# cannot see: calamine reads .xlsx and legacy .xls.
hiddenimports += ["streamlit_sortables", "imageio_ffmpeg", "python_calamine"]

# The bundle reports the exact build it was made from. The spec runs in
# the repository (CI checks it out with fetch-depth 0, so the tag is visible)
# while `scanpath_studio` is imported from site-packages, so describe the
# checkout explicitly and ship the answer as _build.json, which build_info
# reads ahead of the release literal. A build from an exact tag stamps the
# release itself; no checkout (an sdist build) stamps nothing.
_build = read_checkout(Path(SPECPATH).parent)  # noqa: F821
if _build is not None:
    _stamp = Path(tempfile.mkdtemp(prefix="scanpath-build-")) / STAMP_NAME
    write_stamp(_build, _stamp)
    datas.append((str(_stamp), "scanpath_studio"))

# The GPL asks that every copy come with its text; NOTICE holds the
# attributions. The texts of the libraries follow the analysis below.
datas += [
    (str(Path(SPECPATH).parent / name), ".")  # noqa: F821
    for name in ("LICENSE", "NOTICE")
]

is_macos = sys.platform == "darwin"

if is_macos:
    icon_path = os.path.join(SPECPATH, "icons", "icon.icns")  # noqa: F821
elif sys.platform.startswith("win"):
    icon_path = os.path.join(SPECPATH, "icons", "icon.ico")  # noqa: F821
else:
    icon_path = None  # Linux: no embedded exe icon

# EXE takes the list form; BUNDLE does not (it calls os.path.isabs on the value
# and raises TypeError on a list), so the bare string is kept for it.
icon = [icon_path] if icon_path else None

codesign_identity = os.environ.get("SCANPATH_CODESIGN_IDENTITY") or None
# One key, com.apple.security.cs.allow-jit (desktop/README.md says why the usual
# others are omitted). The plist carries no XML comment on purpose: codesign
# parses it with AMFI's strict XML reader, which rejects a "--" inside a comment
# that plutil accepts. Only a real identity passes the file, so an unsigned
# build never exercises it.
entitlements_file = (
    os.path.join(SPECPATH, "entitlements.plist")  # noqa: F821
    if codesign_identity
    else None
)

a = Analysis(
    [os.path.join(SPECPATH, "launcher.py")],  # noqa: F821
    pathex=[SPECPATH],  # noqa: F821
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    # The app reads no terminal input, so GNU Readline has no use here.
    excludes=["tkinter", "readline"],
    noarchive=False,
)

# licenses/: the text of every library the analysis collected a file of.
sys.path.insert(0, SPECPATH)  # noqa: F821
from bundle_licenses import write_licenses  # noqa: E402

_licenses = write_licenses(
    Path(tempfile.mkdtemp(prefix="scanpath-licenses-")),
    [
        src
        for toc in (a.pure, a.binaries, a.datas, a.scripts)
        for _, src, kind in toc
        if src and kind != "SYMLINK"  # its target is in the list too
    ],
)
a.datas += Tree(str(_licenses), prefix="licenses")  # noqa: F821

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ScanpathStudio",
    debug=False,
    strip=False,
    upx=False,
    # Linux/Windows keep the console: server logs + errors stay visible.
    # macOS cannot — inside a .app, Launch Services wires
    # stdout/stderr to /dev/null in *both* modes, and console=True additionally
    # sets LSBackgroundOnly, which costs the Dock icon and Cmd-Tab and makes a
    # double-click look like nothing happened. So the .app is windowed and the
    # launcher redirects its own output to ~/Library/Logs instead.
    console=not is_macos,
    icon=icon,
    codesign_identity=codesign_identity,
    entitlements_file=entitlements_file,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="ScanpathStudio",
)

if is_macos:
    # CFBundleShortVersionString takes at most three period-separated integers,
    # so a PEP 440 pre-release ("0.31.0rc1", "0.31.0.dev0") has to be trimmed to
    # its numeric prefix — Apple's validation can reject the raw string, and a
    # tag build is the wrong place to discover that.
    bundle_version = re.match(r"\d+(?:\.\d+){0,2}", __release__)
    bundle_version = bundle_version.group(0) if bundle_version else "0"

    app = BUNDLE(
        # The COLLECT, never the EXE: onedir + BUNDLE is the only supported
        # combination (onefile + BUNDLE is deprecated and becomes an error in
        # PyInstaller 7.0).
        coll,
        name="ScanpathStudio.app",
        icon=icon_path,
        # codesign requires a bundle identifier, and PyInstaller's default is the
        # bare app name — neither unique nor reverse-DNS.
        bundle_identifier="io.github.lacclab.scanpath-studio",
        version=bundle_version,  # -> CFBundleShortVersionString; must be a str
        info_plist={
            # PyInstaller writes CFBundleShortVersionString but not CFBundleVersion.
            "CFBundleVersion": bundle_version,
            "CFBundleDisplayName": "Scanpath Studio",
            "NSHighResolutionCapable": True,
            # Launch Services enforces this, so an old-macOS user gets a clean
            # dialog instead of a dyld crash — but only if it is honest. The
            # floor is set by the bundled wheels, not by our code: scipy and
            # numpy ship arm64 binaries with `minos 14.0` (98 of them in a
            # current build), so 12.0 here would let the app start on macOS 12
            # and die in dyld, which is exactly what this key exists to prevent.
            # orjson is built for 15.0 but is optional — plotly imports it in a
            # try/except and falls back — so it does not raise the floor.
            # Re-check with `otool -l` after any scipy/numpy bump.
            "LSMinimumSystemVersion": "14.0",
        },
    )
