# Desktop build

Standalone per-OS bundles of the app (PyInstaller onedir + a Chromium app
window, or the default browser without one).

```bash
pip install . pyinstaller                             # non-editable install
pyinstaller --clean --noconfirm desktop/scanpath_studio.spec
python desktop/smoke_test.py                          # selfcheck + boot test
```

Output is `dist/ScanpathStudio.app` on macOS and `dist/ScanpathStudio/`
elsewhere. Note that on macOS PyInstaller leaves the onedir folder in place
*beside* the bundle — the smoke test deliberately targets the `.app`, because a
path-based default that picked the folder would test an artifact that is never
released.

- `launcher.py` — frozen entry point: Streamlit server on a free port, branded
  theme, opens the app after the health check — `--app=<url>` in Chrome / Edge /
  Brave / Chromium when installed, else `webbrowser.open`
  (`SCANPATH_DESKTOP_BROWSER=default` forces the tab); `--selfcheck` for CI. In the
  macOS `.app` it also redirects output to `~/Library/Logs/Scanpath Studio/` and
  quits once the last app window or tab has been closed for `IDLE_EXIT_GRACE_S`
  (150s — just past Streamlit's own two-minute session-retention window), since
  a bundle with no Cocoa run loop cannot answer Cmd-Q. `--update` runs About's
  *Update & restart* headless.
- Launch environment variables: `SCANPATH_DESKTOP_PORT` pins the server port
  (default: a free one), `SCANPATH_DESKTOP_NO_BROWSER=1` opens nothing,
  `SCANPATH_DESKTOP_BROWSER=default` uses a default-browser tab,
  `SCANPATH_DESKTOP_IDLE_EXIT_S` sets the quit delay after the last window
  closes (`0` keeps it running), and `SCANPATH_DESKTOP_NO_LOG_FILE=1` keeps the
  macOS app's output on stdout. `SCANPATH_UPDATE_FEED` (a local JSON release in
  GitHub's shape, honoured only by `--update`) is what CI's end-to-end run
  offers the fresh build through.
- `desktop_update.py` — the in-app updater behind About's *Update & restart*
  and `--update`. Only the bundle ships it, as a top-level module the spec
  names. The PyPI package leaves it out, and the app runs without it there.
- `update_e2e.py` — CI's end-to-end check of the in-app updater: offers the
  fresh build back as a newer release and requires the swap, the relaunch and
  the boot report.
- `scanpath_studio.spec` — the PyInstaller build definition.
- `bundle_licenses.py` — collects the license texts of the libraries inside the
  bundle into its `licenses/` folder, with an index.
- `entitlements.plist` — hardened-runtime entitlements: one key, `allow-jit`,
  as insurance against a libffi built without static trampolines. The keys
  Python-bundle guides usually add (`allow-unsigned-executable-memory`,
  `disable-library-validation`, `network.*`) are left out on purpose: signing
  every nested binary is what satisfies library validation. No XML comments in
  it: `codesign` rejects a `--` inside one.
- `smoke_test.py` — verifies a built bundle (used by CI and locally).
- `make_icons.py` → `icons/` — generates the committed app icons.
- `windows_installer.iss` — the Inno Setup script CI compiles into
  `ScanpathStudio-windows-x86_64-setup.exe`: a per-user install (no admin) of the
  same onedir folder into `%LOCALAPPDATA%\Programs\Scanpath Studio`, with a
  Start-menu entry and an uninstaller. Its `AppId` must never change — it is how
  a newer installer upgrades an older one. Build it locally on Windows with
  `ISCC.exe /DAppVersion=<v> /DNumericVersion=<x.y.z> /DSourceDir=<abs path to dist\ScanpathStudio> desktop\windows_installer.iss`.

CI builds all three OSes on `v*` tags / manual dispatch and attaches the
archives — plus the Windows installer, which it installs, boots and uninstalls
first — to the GitHub release (`.github/workflows/desktop.yml`).

**Signing.** One-time credential setup — enrolment, certificate, API key and the
seven repository secrets — is in [`SIGNING.md`](SIGNING.md).

Set `SCANPATH_CODESIGN_IDENTITY` to a `Developer ID Application:`
identity and PyInstaller signs every collected binary inside-out with the
hardened runtime, a secure timestamp and the entitlements; CI then notarizes and
staples the `.app` and the `.dmg`. Leave it unset — as a fork, or any local build
— and PyInstaller ad-hoc signs the bundle instead, which still produces a
deep, valid signature but no notarization. Every signing step in the workflow is
gated on the secrets being present, so an unsigned build never fails.
